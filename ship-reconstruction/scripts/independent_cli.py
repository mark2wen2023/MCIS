"""Portable request wrapper for the frozen S6 ship-reconstruction pipeline.

This file validates and binds inputs/review evidence, then delegates geometry
work to scripts/s6.py. It intentionally contains no reconstruction algorithm.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import re
import subprocess
import sys
import time
import traceback
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SCHEMAS = ROOT / "schemas"
sys.path.insert(0, str(SCRIPTS))

try:
    VERSION_TEXT = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
except OSError:
    VERSION_TEXT = "1.0.0-mvp-rc2"

UNIT_TO_METRES = {"mm": 0.001, "cm": 0.01, "m": 1.0, "inch": 0.0254, "foot": 0.3048}
EXIT = {"complete": 0, "partial": 10, "blocked": 4, "failed": 1}


class BlockedInput(RuntimeError):
    """Request/evidence/environment validation stopped execution before S6."""


def canonical_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def digest_json(value) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def safe_relative(root: Path, value: str) -> Path:
    rel = PurePosixPath(value)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts or "\\" in value:
        raise ValueError(f"路径必须是安全相对路径：{value}")
    dest = root.joinpath(*rel.parts)
    if dest.is_symlink():
        raise ValueError(f"不接受符号链接：{value}")
    resolved_root = root.resolve()
    resolved_dest = dest.resolve(strict=True)
    if resolved_root != resolved_dest and resolved_root not in resolved_dest.parents:
        raise ValueError(f"路径越出输入根目录：{value}")
    return resolved_dest


def select_lock():
    key = (sys.platform, platform.machine().lower(), sys.version_info[:2])
    names = {
        ("darwin", "arm64", (3, 13)): "macos-arm64-cp313.lock",
        ("linux", "x86_64", (3, 13)): "linux-amd64-cp313.lock",
    }
    name = names.get(key)
    if not name:
        raise RuntimeError(f"无已冻结依赖锁的平台：{sys.platform}/{platform.machine()}/Python {sys.version_info.major}.{sys.version_info.minor}")
    lock = ROOT / "references" / name
    if not lock.is_file():
        raise RuntimeError(f"依赖锁缺失：{name}")
    return lock


def preflight():
    lock = select_lock()
    expected = {}
    for line in lock.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+)==([^ ]+)(?:\s|$)", line.strip())
        if match:
            expected[re.sub(r"[-_.]+", "-", match.group(1)).lower()] = match.group(2)
    mismatches = []
    installed = {}
    for name, wanted in expected.items():
        try:
            actual = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            mismatches.append({"package": name, "expected": wanted, "actual": None})
            continue
        installed[name] = actual
        if actual != wanted:
            mismatches.append({"package": name, "expected": wanted, "actual": actual})
    probe = subprocess.run([sys.executable, str(SCRIPTS / "preflight.py")], capture_output=True, text=True, timeout=120)
    try:
        geometry = json.loads(probe.stdout)
    except json.JSONDecodeError:
        geometry = {"status": "environment_blocked", "stdout": probe.stdout, "stderr": probe.stderr}
    ready = probe.returncode == 0 and geometry.get("status") == "ready" and not mismatches
    return {
        "status": "ready" if ready else "blocked",
        "executable": sys.executable,
        "prefix": sys.prefix,
        "base_prefix": sys.base_prefix,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "lock_file": lock.name,
        "lock_sha256": sha256(lock),
        "installed_versions": installed,
        "version_mismatches": mismatches,
        "geometry_preflight": geometry,
        "preflight_exit_code": probe.returncode,
    }


def validate_schema(payload):
    from jsonschema import Draft202012Validator, FormatChecker
    errors = sorted(Draft202012Validator(
        json.loads((SCHEMAS / "request.schema.json").read_text(encoding="utf-8")), format_checker=FormatChecker()
    ).iter_errors(payload), key=lambda e: list(e.path))
    if errors:
        raise ValueError("请求不符合 request.schema.json：" + "; ".join(f"/{'/'.join(map(str, e.path))}: {e.message}" for e in errors[:8]))


IDENTITY = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
EXECUTION_FIELDS = ("mode", "synthetic_common_datum", "assumptions", "curve_profile", "local_reference")


def review_execution(request):
    return {key: request["execution"].get(key) for key in EXECUTION_FIELDS}


def check_registration(views):
    import numpy as np

    transforms = set()
    for view in views:
        matrix = view["drawing_to_vessel_4x4"]
        if (len(matrix) != 16 or any(type(x) not in (int, float) or not math.isfinite(x) for x in matrix)
                or matrix[12:] != [0, 0, 0, 1]):
            raise ValueError(f"坐标矩阵不符合仿射契约：{view['file']}")
        rotation = np.array(matrix).reshape(4, 4)[:3, :3]
        if (not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-10, rtol=0)
                or not math.isclose(np.linalg.det(rotation), 1., abs_tol=1e-10, rel_tol=0)):
            raise ValueError(f"仅接受保向刚体变换，缩放、剪切、镜像或退化均无效：{view['file']}")
        transforms.add(tuple(matrix))
    if transforms == {IDENTITY}:
        return "identity"
    if len(transforms) > 1 and len({view["file"] for view in views}) > 1:
        return "different_frames_local_only"
    raise ValueError("非恒等配准尚未支持，矩阵未应用")


def check_source_units(doc, unit, evidence):
    from s2lib import cad, alignment, tables

    name = unit["file"]
    refs = [evidence.get(key) for key in unit["evidence_ids"]]
    if not refs or any(not ref or ref["file"] != name for ref in refs):
        raise ValueError(f"请补充本图单位证据：{name}")
    observations = set()
    aliases = {"in": "inch", "ft": "foot"}
    for note in cad.read(doc)["texts"]:
        for clause in re.split(r"[;；\n]", note["text"]):
            # Normalise long unit spellings before using the existing S2 readers.
            clause = re.sub(r"\bmet(?:er|re)s?\b", "m", clause, flags=re.I)
            clause = re.sub(r"\bcentimet(?:er|re)s?\b", "cm", clause, flags=re.I)
            row = {**note, "text": clause, "n": cad.norm(clause)}
            for hit in alignment.unit_declarations([row]):
                observations.add((aliases.get(hit["unit"], hit["unit"]), hit["handle"]))
            observations.update(tables.units([row]))
            if re.fullmatch(r"met(?:er|re)s?", note["text"].strip(), flags=re.I) or (
                    clause.strip() == "m" and re.search(r"(?:^|;)\s*met(?:er|re)s?\s*(?:;|$)", note["text"], re.I)):
                observations.add(("m", note["instance"]))
    expected = unit["drawing_unit"]
    header = {1: "inch", 2: "foot", 4: "mm", 5: "cm", 6: "m"}.get(doc.units)
    if (doc.units and header != expected) or any(u != expected for u, _ in observations):
        raise ValueError(f"原图单位与确认冲突，请重新确认：{name}，表头码={doc.units}，标注={sorted(observations)}，确认={expected}")
    cited = {h for ref in refs for h in ref["handles"]}
    if not any(handle.split("/")[-1] in cited for _, handle in observations):
        raise ValueError(f"请补充有明确单位标注的原图句柄：{name}")


def inspect_inputs(request_path: Path, request: dict, *, require_approval=True):
    req_root = request_path.parent.resolve()
    drawings = safe_relative(req_root, request["inputs"]["drawings_dir"])
    if not drawings.is_dir():
        raise ValueError("图纸目录不存在")
    listed = {}
    for item in request["inputs"]["files"]:
        rel = PurePosixPath(item["path"])
        if rel.is_absolute() or ".." in rel.parts or "\\" in item["path"]:
            raise ValueError("图纸清单含不安全路径")
        file_path = safe_relative(drawings, item["path"])
        if file_path.suffix.lower() not in (".dxf", ".dwg") or not file_path.is_file():
            raise ValueError(f"输入必须是已有 DWG/DXF：{item['path']}")
        actual = sha256(file_path)
        if actual != item["sha256"]:
            raise ValueError(f"原件指纹不一致：{item['path']}")
        listed[item["path"]] = actual
    actual_names = sorted(p.relative_to(drawings).as_posix() for p in drawings.rglob("*") if p.is_file() and p.suffix.lower() in (".dxf", ".dwg"))
    if set(actual_names) != set(listed):
        raise ValueError("图纸目录与清单不一致，存在未登记或缺失的 DWG/DXF")
    rows = [{"path": key, "sha256": listed[key]} for key in sorted(listed)]
    bundle_sha = digest_json(rows)
    if bundle_sha != request["inputs"]["bundle_sha256"]:
        raise ValueError("整套图纸 SHA-256 绑定不一致")
    review = request["review"]
    if review["bound_bundle_sha256"] != bundle_sha:
        raise ValueError("人工确认未绑定当前图纸包；旧复核已失效")
    frame = review["coordinate_frame"]
    if (frame["handedness"] != "right" or frame["frame_id"] != "vessel"
            or (frame["x_axis"], frame["y_axis"], frame["z_axis"]) != ("forward", "port", "up")):
        raise ValueError("坐标确认与冻结 S6 船轴契约不一致（要求 vessel: X forward, Y port, Z up，右手系）")
    evidence = {item["evidence_id"]: item for item in review["evidence_refs"]}
    if len(evidence) != len(review["evidence_refs"]):
        raise ValueError("证据引用 ID 重复")
    parsed_docs = {}
    for item in evidence.values():
        if item["file"] not in listed or listed[item["file"]] != item["source_sha256"]:
            raise ValueError(f"证据引用未绑定本次原图：{item['evidence_id']}")
        if not item["locator"].strip():
            raise ValueError(f"证据定位为空：{item['evidence_id']}")
        if item["handles"] and item["file"].lower().endswith(".dxf"):
            import ezdxf
            if item["file"] not in parsed_docs:
                parsed_docs[item["file"]] = ezdxf.readfile(drawings / item["file"])
            source_doc = parsed_docs[item["file"]]
            missing = [h for h in item["handles"] if source_doc.entitydb.get(h) is None]
            if missing:
                raise ValueError(f"证据句柄不在原始 DXF 中：{item['evidence_id']} {missing}")
    required_evidence_ids = set(review["coordinate_frame"]["evidence_ids"])
    if len(review["unit_confirmations"]) != len(listed):
        raise ValueError("每份原图应有唯一的单位确认")
    for unit in review["unit_confirmations"]:
        if unit["file"] not in listed or not math.isclose(unit["scale_to_m"], UNIT_TO_METRES[unit["drawing_unit"]], rel_tol=1e-12, abs_tol=0):
            raise ValueError(f"工程单位或换算系数不匹配：{unit['file']}")
        name = unit["file"]
        if name not in parsed_docs:
            import ezdxf
            from cad_input import convert
            with TemporaryDirectory() as tmp:
                dxf, _ = convert(drawings / name, Path(tmp))
                parsed_docs[name] = ezdxf.readfile(dxf)
        check_source_units(parsed_docs[name], unit, evidence)
        required_evidence_ids.update(unit["evidence_ids"])
    if {unit["file"] for unit in review["unit_confirmations"]} != set(listed):
        raise ValueError("并非每份原图都具有已确认工程单位")
    for view in review["views"]:
        if view["file"] not in listed:
            raise ValueError(f"视图指向未登记原图：{view['file']}")
        required_evidence_ids.update(view["evidence_ids"])
    if {view["file"] for view in review["views"]} != set(listed):
        raise ValueError("并非每份原图都具有已确认视图")
    check_registration(review["views"])
    for parameter in review["confirmed_parameters"]:
        required_evidence_ids.update(parameter["evidence_ids"])
    if required_evidence_ids - evidence.keys():
        raise ValueError("确认记录引用了不存在的证据 ID")
    if "evidence_subset" in review:
        from evidence_subset import validate
        validate(request, parsed_docs)
    review_payload = dict(review)
    approved_review_sha = review_payload.pop("approval_sha256", None)
    binding = {"bundle_sha256": bundle_sha, "review": review_payload, "execution": review_execution(request)}
    optional = {}
    if (len(rows) > 1 and request["execution"]["mode"] == "demo"
            and request["execution"]["synthetic_common_datum"]):
        from installation_constraints import collect
        from mda import approval_material, qualify
        try:
            graph = collect(request, parsed_docs, evidence)
            optional["installation_constraints"] = graph
            binding["installation_constraints_sha256"] = digest_json(graph)
            proof = qualify(request, parsed_docs, evidence, graph)
        except ValueError as exc:
            optional["mda_refusal"] = str(exc)
        else:
            binding["multi_drawing_registration"] = approval_material(proof)
            optional["mda_proof"] = proof
    review_binding = digest_json(binding)
    if require_approval and approved_review_sha != review_binding:
        raise ValueError("人工确认内容在封存后改变，approval_sha256 不匹配")
    for key in ("local_reference", "curve_profile"):
        ref = request["execution"].get(key)
        if ref:
            p = safe_relative(req_root, ref["path"])
            if not p.is_file() or sha256(p) != ref["sha256"]:
                raise ValueError(f"{key} 文件缺失或指纹错误")
            optional[key] = p
    return drawings, rows, bundle_sha, review_binding, optional


def seal_request(request_path: Path):
    request_path = request_path.resolve(strict=True)
    original = request_path.read_bytes()               # 人确认时看的那一份
    request = json.loads(original.decode("utf-8"))
    validate_schema(request)
    _, _, bundle_sha, review_binding, _ = inspect_inputs(request_path, request, require_approval=False)
    request["review"]["bound_bundle_sha256"] = bundle_sha
    request["review"]["approval_sha256"] = review_binding
    validate_schema(request)
    keep = keep_before_seal(request_path, original, request)
    write_json(request_path, request)
    return {"request_id": request.get("request_id"), "bundle_sha256": bundle_sha,
            "approval_sha256": request["review"]["approval_sha256"], "sealed": True, "pre_seal": keep}


def keep_before_seal(request_path: Path, original: bytes, sealed: dict):
    """封存会改写请求文件。改写以前把原来那一份另存一份、记下指纹，事后分得清“人确认时看的那一份”和“封存后的那一份”。
    另存的文件名是请求文件名加 .before-seal-<原来那份指纹的前 12 位>：内容变了就是另一个名字，以前的不会被覆盖；
    请求文件已经就是封存后的样子（再封存一次）就不另存。"""
    if json.loads(original.decode("utf-8")) == sealed:
        return None
    digest = hashlib.sha256(original).hexdigest()
    copy = request_path.with_name(request_path.name + ".before-seal-" + digest[:12])
    if copy.exists():
        if copy.read_bytes() != original:
            raise ValueError(f"封存前的请求另存文件已经存在且内容不同，保留原文件：{copy.name}")
    else:
        copy.write_bytes(original)
    return {"file": copy.name, "sha256": digest}


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8") + b"\n")
    os.replace(tmp, path)


def inventory(path: Path, root: Path, role: str, stage: str, mode: str):
    return {"path": path.relative_to(root).as_posix(), "sha256": sha256(path), "bytes": path.stat().st_size,
            "role": role, "stage": stage, "mode": mode}


def write_sums(out: Path):
    rows = []
    for path in sorted(p for p in out.rglob("*") if p.is_file() and p.name != "SHA256SUMS"):
        rows.append(f"{sha256(path)}  {path.relative_to(out).as_posix()}")
    (out / "SHA256SUMS").write_text("\n".join(rows) + "\n", encoding="utf-8")


def run_request(request_path: Path, out: Path):
    if out.exists():
        raise FileExistsError("输出目录已存在；禁止覆盖已有运行")
    out.mkdir(parents=True)
    started = datetime.now(timezone.utc)
    wall = time.monotonic()
    request = None
    request_id = run_id = None
    mode = "unknown"
    inputs_sha = review_sha = None
    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
        request_id = request.get("request_id")
        run_id = request.get("run_id")
        mode = request.get("execution", {}).get("mode", "unknown")
        try:
            validate_schema(request)
        except ValueError as exc:
            raise BlockedInput(str(exc)) from exc
        try:
            env = preflight()
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            raise BlockedInput(f"ENVIRONMENT_BLOCKED: {exc}") from exc
        if env["status"] != "ready":
            raise BlockedInput("ENVIRONMENT_BLOCKED: " + json.dumps(env, ensure_ascii=False))
        try:
            drawings, rows, inputs_sha, review_sha, optional = inspect_inputs(request_path.resolve(), request)
        except (OSError, ValueError, RuntimeError) as exc:
            raise BlockedInput(str(exc)) from exc
        registration = check_registration(request["review"]["views"])
        common_datum = request["execution"]["synthetic_common_datum"] and registration == "identity"
        review_receipt = {
            "request_id": request_id, "run_id": run_id, "skill_version": VERSION_TEXT,
            "input_files": rows, "input_bundle_sha256": inputs_sha,
            "review_binding_sha256": review_sha, "review": request["review"],
            "review_application": {
                "bundle_integrity": "enforced",
                "execution_approved": review_execution(request),
                "registration": registration, "external_transform_applied": False,
                "multi_drawing_registration": optional.get("mda_proof"),
                "multi_drawing_refusal": optional.get("mda_refusal"),
                "installation_constraints": optional.get("installation_constraints"),
                "synthetic_common_datum_effective": common_datum,
                "curve_profile": "passed_to_frozen_s6" if "curve_profile" in optional else "not_supplied",
                "coordinate_and_view_confirmations": "preserved_and_bound; S6 re-parses and retains its own geometry admission; confirmations are not used to override extraction",
            },
            "mode": mode, "engineering_approved": False, "formal_calculation_authorized": False,
        }
        write_json(out / "input-review.json", review_receipt)
        if "evidence_subset" in request["review"]:
            from evidence_subset import execute
            return execute(request_path, request, drawings, out, started, wall, inputs_sha, review_sha, optional)
        s6_out = out / "s6"
        command = [sys.executable, str(SCRIPTS / "s6.py"), str(drawings), "--out", str(s6_out), "--mode", mode]
        if common_datum:
            command.append("--synthetic-common-datum")
        for note in request["execution"]["assumptions"]:
            command.extend(["--assumption", note])
        if "local_reference" in optional:
            command.extend(["--local-reference", str(optional["local_reference"])])
        if "curve_profile" in optional:
            command.extend(["--curve-profile", str(optional["curve_profile"])])
        timeout = request["execution"].get("timeout_seconds", 1800)
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        (out / "s6-cli.log").write_text("COMMAND: " + json.dumps(command, ensure_ascii=False) + "\nEXIT: " + str(proc.returncode) + "\nSTDOUT:\n" + proc.stdout + "\nSTDERR:\n" + proc.stderr, encoding="utf-8")
        manifest_path = s6_out / "manifest.json"
        if not manifest_path.is_file():
            status = "failed" if proc.returncode == 1 else "blocked"
            raise RuntimeError(f"S6 未生成 manifest；exit={proc.returncode}; stderr={proc.stderr[-2000:]}; status={status}")
        from s6 import verify as verify_s6
        manifest = verify_s6(s6_out)
        if proc.returncode not in (0, 4):
            raise RuntimeError(f"S6 执行退出 {proc.returncode}：{proc.stderr[-2000:]}")
        # Re-read every source after S6; changed inputs invalidate the review/run.
        try:
            current_request = json.loads(request_path.read_text(encoding="utf-8"))
            validate_schema(current_request)
            _, rows_after, bundle_after, review_after, _ = inspect_inputs(request_path.resolve(), current_request)
        except (OSError, ValueError, RuntimeError) as exc:
            raise BlockedInput(f"原件或复核在运行期间失效：{exc}") from exc
        if rows_after != rows or bundle_after != inputs_sha or review_after != review_sha:
            raise BlockedInput("原件或复核内容在运行期间改变，结果不得发布")
        stage_status = {key: {"status": manifest[key]["status"], "reason": manifest[key].get("reason")}
                        for key in ("hull", "structure", "equipment")}
        mapped = {"exported": "complete", "partial": "partial", "blocked": "blocked", "failed": "failed"}
        status = mapped[manifest["status"]]
        assembly_info = None
        proof = optional.get("mda_proof")
        if len(rows) > 1 and (not proof or manifest["hull"]["status"] != "exported" or manifest["equipment"]["status"] != "exported"):
            assembly_info = {"status": "blocked", "reason": optional.get("mda_refusal", "多图缺少共同基准或完整的研究装配资产"),
                             "engineering_approved": False, "formal_calculation_authorized": False}
            if status == "complete":
                status = "partial"
        if registration == "different_frames_local_only":
            assembly_info = {"status": "blocked", "reason": "多图配准不一致，仅交付 S6 局部研究结果",
                             "engineering_approved": False, "formal_calculation_authorized": False}
            if status == "complete":
                status = "partial"
        # S6 equipment intake already attaches the hull using its explicit common
        # datum. This block audits and indexes that existing unified GLB; it does
        # not merge geometry a second time or implement a parallel assembler.
        if (mode == "demo" and common_datum and (len(rows) == 1 or proof)
                and manifest["hull"]["status"] == "exported" and manifest["equipment"]["status"] == "exported"):
            equipment_json = next((s6_out / item["path"] for item in manifest["files"] if item["stage"] == "equipment" and item["path"].endswith(".json") and "equipment" in item["path"]), None)
            hull_glb = s6_out / manifest["hull"]["asset"]["file"]
            if equipment_json and hull_glb.is_file():
                try:
                    import numpy as np
                    from s6_equipment.intake import read_articulation
                    from s6_equipment.runtime import Runtime
                    asset_entry = next((a for a in manifest["equipment"]["assets"] if a.get("json") == equipment_json.name), None)
                    if asset_entry is None:
                        raise ValueError("设备输出缺少可绑定的模型记录")
                    equipment_glb = s6_out / asset_entry["file"]
                    articulation = json.loads(equipment_json.read_text(encoding="utf-8"))
                    hull_coordinates = manifest["hull"]["asset"].get("coordinates", {})
                    proof_index = None
                    if proof:
                        from mda import assemble
                        equipment_glb, equipment_json, articulation, proof_index = assemble(
                            out, s6_out, manifest, proof, review_sha)
                        # Registration applies to the new assembly only. S6's local GLB and contract stay sealed.
                        hull_coordinates = articulation["coordinates"]
                    equipment_coordinates = articulation.get("coordinates", {})
                    shared_keys = ("version", "reference_frame", "storage", "unit", "reference_to_storage_rotation")
                    if any(equipment_coordinates.get(k) != hull_coordinates.get(k) for k in shared_keys):
                        raise ValueError("设备与船体坐标系、单位或交换旋转不一致")
                    hull_sha = manifest["hull"]["asset"]["sha256"]
                    installed_hull = [s for s in articulation.get("structures", []) if s.get("id") == "hull"]
                    if len(installed_hull) != 1 or installed_hull[0].get("asset_sha256") != hull_sha or installed_hull[0].get("registration") != "synthetic_common_datum":
                        raise ValueError("统一设备 GLB 未证明包含当前船体资产")
                    scene = read_articulation(equipment_glb, articulation)
                    joint_results = []
                    enabled = []
                    for joint in articulation.get("joints", []):
                        axis = joint.get("axis_local")
                        pivot = joint.get("pivot_parent_m")
                        axis_valid = isinstance(axis, list) and len(axis) == 3 and all(math.isfinite(v) for v in axis) and math.isclose(math.sqrt(sum(v*v for v in axis)), 1.0, rel_tol=1e-8, abs_tol=1e-8)
                        pivot_valid = isinstance(pivot, list) and len(pivot) == 3 and all(math.isfinite(v) for v in pivot)
                        limits = joint.get("limits_deg")
                        limits_valid = (joint.get("type") == "continuous" or
                                        (isinstance(limits, list) and len(limits) == 2 and all(math.isfinite(v) for v in limits) and limits[0] < limits[1]))
                        basis = joint.get("evidence", {}).get("axis_basis")
                        demo_basis_valid = mode == "demo" and basis == "synthetic_contract_default"
                        strict_basis_valid = mode == "strict" and all(joint.get("evidence", {}).get(k) for k in ("installation", "axis", "limits"))
                        allowed = bool(joint.get("control_enabled")) and axis_valid and pivot_valid and limits_valid and (demo_basis_valid or strict_basis_valid)
                        if joint.get("control_enabled") and not allowed:
                            raise ValueError(f"关节 {joint.get('id')} 缺轴线、枢轴、限位或有效安装证据，不能开放运动")
                        joint_results.append({"id": joint["id"], "node": joint["node"], "parent": joint["parent"],
                                              "control_enabled": allowed, "axis_valid": axis_valid,
                                              "pivot_valid": pivot_valid, "limits_valid": limits_valid,
                                              "evidence_basis": basis, "engineering_approved": False})
                        if allowed:
                            enabled.append(joint)
                        else:
                            try:
                                Runtime(scene.copy(), articulation).step(joint["id"], 1.0, 1.0)
                            except (ValueError, KeyError):
                                joint_results[-1]["disabled_command_rejected"] = True
                            else:
                                raise ValueError(f"被禁用关节 {joint['id']} 仍接受运动命令")
                    motion = {"status": "not_proven", "independent_joint_count": 0, "tests": []}
                    if len(enabled) >= 2:
                        motion["tests"] = []
                        for target in enabled:
                            probe_scene = scene.copy()
                            runtime = Runtime(probe_scene, articulation)
                            before = {j["id"]: probe_scene.graph.get(j["node"], j["parent"])[0].copy() for j in articulation["joints"]}
                            command_value = 10.0 if target["type"] == "continuous" else sum(target["limits_deg"]) / 2
                            runtime.step(target["id"], command_value, 1.0 if target["type"] == "continuous" else 0.0)
                            after = {j["id"]: probe_scene.graph.get(j["node"], j["parent"])[0] for j in articulation["joints"]}
                            moved = not np.allclose(before[target["id"]], after[target["id"]], atol=1e-10, rtol=0)
                            isolated = all(j["id"] == target["id"] or np.allclose(before[j["id"]], after[j["id"]], atol=1e-10, rtol=0) for j in articulation["joints"])
                            motion["tests"].append({"target_joint": target["id"], "target_moved": bool(moved), "other_joints_static": bool(isolated)})
                        motion["independent_joint_count"] = sum(t["target_moved"] and t["other_joints_static"] for t in motion["tests"])
                        motion["status"] = "passed" if motion["independent_joint_count"] == len(enabled) else "failed"
                        if motion["status"] == "failed":
                            raise ValueError("合成设备关节独立运动隔离测试失败")
                    # Reuse the existing asset auditor on a review copy. The source
                    # S6 sidecar remains byte-identical and keeps its original hash.
                    audit_dir = out / "qa"
                    audit_dir.mkdir()
                    audit_input = json.loads(json.dumps(articulation))
                    audit_input["joints"] = [{**j, "mode": mode, "actual_limits_deg": None, "actual_rpm": None} for j in audit_input.get("joints", [])]
                    audit_path = audit_dir / "equipment-audit-input.json"
                    write_json(audit_path, audit_input)
                    import importlib.util
                    audit_file = ROOT / "benchmarks" / "s6" / "research_asset_audit.py"
                    spec = importlib.util.spec_from_file_location("ship_skill_asset_auditor", audit_file)
                    auditor = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(auditor)
                    audit = auditor.audit_equipment(audit_path, equipment_glb)
                    write_json(audit_dir / "equipment-audit.json", audit)
                    if not audit["integrity_passed"]:
                        raise ValueError("设备资产审计未通过：" + "; ".join(audit["errors"]))
                    assembly_info = {"status": "research_demo", "glb": equipment_glb.relative_to(out).as_posix(),
                                     "glb_sha256": sha256(equipment_glb), "articulation": equipment_json.relative_to(out).as_posix(),
                                     "asset_audit": "qa/equipment-audit.json", "asset_audit_passed": True,
                                     "coordinates": articulation["coordinates"], "motion_test": motion,
                                     "joints": joint_results, "engineering_approved": False,
                                     "formal_calculation_authorized": False}
                    if proof_index:
                        assembly_info.update(registration_proof="mda/registration.json", protocol=proof["policy"]["version"],
                                             review_binding_sha256=review_sha)
                    if proof_index and proof_index["withheld"] and status == "complete":
                        status = "partial"
                    write_json(out / "assembly-index.json", {
                        "schema_version": "1.0", "root": "Ship_Root", "mode": "demo",
                        "coordinates": articulation["coordinates"],
                        "model_asset": assembly_info["glb"], "model_sha256": assembly_info["glb_sha256"],
                        "nodes": [{"id": "hull", "parent": "Ship_Root", "node": installed_hull[0].get("node"),
                                   "role": "hull", "asset": assembly_info["glb"], "asset_sha256": assembly_info["glb_sha256"],
                                   "installed": True, "status": "synthetic_common_datum"},
                                  *[{"id": entry["id"], "parent": "Ship_Root", "role": entry["role"],
                                     "node": "structure_" + entry["id"], "asset": assembly_info["glb"],
                                     "asset_sha256": assembly_info["glb_sha256"], "installed": True,
                                     "status": "synthetic_common_datum", "local_sha256": entry["sha256"],
                                     "transform": entry["transform"]} for entry in
                                     (proof_index["fixed_assets"][1:] if proof_index else [])],
                                  *[{"id": j["id"], "parent": j["parent"], "role": "equipment", "node": j["node"],
                                     "asset": assembly_info["glb"], "asset_sha256": assembly_info["glb_sha256"],
                                     "installed": True, "status": "synthetic_common_datum", "joint_control_enabled": j["control_enabled"]} for j in joint_results]],
                        **({"registration_proof": "mda/registration.json", "review_binding_sha256": review_sha,
                            "withheld_components": proof_index["withheld"]} if proof_index else {}),
                        "withheld_structure": ({"components": proof_index["withheld"],
                                                "partial_placements": [r["model_id"] for r in manifest["structure"].get("partial_placements", [])],
                                                "unknown_installs": manifest["structure"].get("unknown_installs", []),
                                                "reason": manifest["structure"].get("reason"), "installed": False}
                                               if proof_index else {"status": manifest["structure"]["status"],
                                                                    "reason": manifest["structure"].get("reason"), "installed": False}),
                        "motion_test": motion, "asset_audit_passed": audit["integrity_passed"],
                        "engineering_approved": False, "formal_calculation_authorized": False,
                    })
                except Exception as exc:
                    if proof and (out / "mda").is_dir():
                        # This directory was just created inside the caller's new output directory.
                        import shutil
                        shutil.rmtree(out / "mda")
                    assembly_info = {"status": "blocked", "reason": f"{type(exc).__name__}: {exc}",
                                     "engineering_approved": False, "formal_calculation_authorized": False}
                    if status == "complete":
                        status = "partial"
        assets = []
        for item in manifest["files"]:
            p = s6_out / item["path"]
            assets.append({"path": "s6/" + item["path"], "sha256": sha256(p), "bytes": p.stat().st_size,
                           "role": item["role"], "stage": item["stage"], "mode": item["mode"]})
        if assembly_info and assembly_info.get("status") == "research_demo":
            if assembly_info.get("registration_proof"):
                for name, role in (("assembly.glb", "research_demo"), ("articulation.json", "intermediate_evidence"),
                                   ("registration.json", "intermediate_evidence")):
                    assets.append(inventory(out / "mda" / name, out, role, "assembly", "demo"))
            assets.append(inventory(out / "assembly-index.json", out, "intermediate_evidence", "assembly", "demo"))
            assets.extend(inventory(p, out, "intermediate_evidence", "asset_audit", "demo") for p in (out / "qa").glob("*.json"))
        quality_path = s6_out / (mode + "-quality.json")
        evidence_path = s6_out / "structure" / "evidence-graph.json"
        result = {
            "schema_version": "1.0", "request_id": request_id, "run_id": run_id,
            "skill_version": VERSION_TEXT, "status": status,
            "started_at": started.isoformat(), "finished_at": datetime.now(timezone.utc).isoformat(),
            "duration_seconds": round(time.monotonic() - wall, 6),
            "input_bundle_sha256": inputs_sha, "review_binding_sha256": review_sha,
            "skill_commit": "34d9b4070d6491fdb135951ab58ada0b055df321",
            "mode": mode, "engineering_approved": False, "formal_calculation_authorized": False,
            "exit_code": EXIT[status],
            "s6_manifest": {"path": "s6/manifest.json", "sha256": sha256(manifest_path), "s6_status": manifest["status"]},
            "quality_report": {"path": "s6/" + quality_path.name, "sha256": sha256(quality_path), "status": status} if quality_path.is_file() else None,
            "evidence_map": {"path": "s6/structure/evidence-graph.json", "sha256": sha256(evidence_path)} if evidence_path.is_file() else None,
            "assembly": assembly_info, "assets": assets, "stage_status": stage_status,
            "diagnostic": None if status in ("complete", "partial") else {"category": status, "message": manifest.get("status")},
        }
        from jsonschema import Draft202012Validator
        result_schema = json.loads((SCHEMAS / "result.schema.json").read_text(encoding="utf-8"))
        Draft202012Validator(result_schema).validate(result)
        write_json(out / "result.json", result)
        write_sums(out)
        return result
    except subprocess.TimeoutExpired as exc:
        diagnostic = {"category": "timeout", "message": f"执行超过 {exc.timeout} 秒；子进程已终止"}
        status = "failed"
    except BlockedInput as exc:
        message = str(exc)
        status = "blocked"
        diagnostic = {"category": "environment" if "ENVIRONMENT_BLOCKED" in message else "input_or_evidence",
                      "message": message, "traceback": traceback.format_exc()[-6000:]}
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, json.JSONDecodeError) as exc:
        message = str(exc)
        status = "blocked" if ("ENVIRONMENT_BLOCKED" in message or "原件" in message or "未绑定" in message or "未确认为" in message or "不符合 request.schema" in message or "路径" in message or "图纸" in message) else "failed"
        diagnostic = {"category": "environment" if "ENVIRONMENT_BLOCKED" in message else "input_or_execution", "message": message,
                      "traceback": traceback.format_exc()[-6000:]}
    result = {
        "schema_version": "1.0", "request_id": request_id, "run_id": run_id,
        "skill_version": VERSION_TEXT, "status": status,
        "started_at": started.isoformat(), "finished_at": datetime.now(timezone.utc).isoformat(),
        "duration_seconds": round(time.monotonic() - wall, 6), "input_bundle_sha256": inputs_sha,
        "review_binding_sha256": review_sha, "skill_commit": "34d9b4070d6491fdb135951ab58ada0b055df321",
        "mode": mode if mode in ("strict", "demo") else "unknown",
        "engineering_approved": False, "formal_calculation_authorized": False,
        "exit_code": EXIT[status], "s6_manifest": None, "quality_report": None, "evidence_map": None,
        "assembly": None, "assets": [], "stage_status": {}, "diagnostic": diagnostic,
    }
    try:
        from jsonschema import Draft202012Validator
        Draft202012Validator(json.loads((SCHEMAS / "result.schema.json").read_text(encoding="utf-8"))).validate(result)
    except Exception:
        pass
    write_json(out / "result.json", result)
    write_sums(out)
    return result


def verify_output(out: Path):
    result_path = out / "result.json"
    sums_path = out / "SHA256SUMS"
    if not result_path.is_file() or not sums_path.is_file():
        raise ValueError("缺少 result.json 或 SHA256SUMS")
    result = json.loads(result_path.read_text(encoding="utf-8"))
    from jsonschema import Draft202012Validator
    try:
        Draft202012Validator(json.loads((SCHEMAS / "result.schema.json").read_text(encoding="utf-8"))).validate(result)
    except Exception as exc:
        raise ValueError(f"result.json Schema 校验失败：{exc.message if hasattr(exc, 'message') else exc}") from exc
    listed = {}
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        digest, rel = line.split("  ", 1)
        if rel in listed or PurePosixPath(rel).is_absolute() or ".." in PurePosixPath(rel).parts:
            raise ValueError("SHA256SUMS 路径重复或越界")
        p = out / rel
        if p.is_symlink() or not p.is_file() or sha256(p) != digest:
            raise ValueError(f"输出文件缺失或指纹不符：{rel}")
        listed[rel] = digest
    actual = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file() and p.name != "SHA256SUMS"}
    if actual != set(listed):
        raise ValueError("输出目录与 SHA256SUMS 不一致")
    for item in result["assets"]:
        if listed.get(item["path"]) != item["sha256"]:
            raise ValueError(f"结果资产指纹不一致：{item['path']}")
    if result.get("s6_manifest"):
        s6_out = out / "s6"
        from s6 import verify as verify_s6
        verify_s6(s6_out)
    return {"verified": True, "status": result["status"], "files": len(listed), "run_id": result["run_id"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("preflight", help="验证平台、锁定版本和实际几何依赖")
    sealp = sub.add_parser("seal", help="在人工确认完成后封存原件和复核指纹")
    sealp.add_argument("--request", type=Path, required=True)
    runp = sub.add_parser("run", help="校验 request.json 并调用冻结 S6 入口")
    runp.add_argument("--request", type=Path, required=True)
    runp.add_argument("--out", type=Path, required=True)
    ver = sub.add_parser("verify", help="校验结果Schema、完整输出指纹和S6封存清单")
    ver.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "preflight":
            result = preflight()
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["status"] == "ready" else 4
        if args.command == "seal":
            result = seal_request(args.request)
            print(json.dumps(result, ensure_ascii=False))
            return 0
        if args.command == "verify":
            result = verify_output(args.out.resolve())
            print(json.dumps(result, ensure_ascii=False))
            return 0
        result = run_request(args.request.resolve(), args.out.resolve())
        print(json.dumps({"request_id": result["request_id"], "run_id": result["run_id"],
                          "status": result["status"], "exit_code": result["exit_code"],
                          "result": str((args.out.resolve() / "result.json"))}, ensure_ascii=False))
        return result["exit_code"]
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.modules.setdefault("independent_cli", sys.modules[__name__])
    raise SystemExit(main())
