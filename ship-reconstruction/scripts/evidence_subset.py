"""EVID-04: materialize approved model-space evidence before any geometry worker runs."""
from pathlib import Path
import hashlib
import json
import sys

import ezdxf
import numpy as np

import independent_cli as cli
import stable_dxf

# Only self-contained WCS/OCS primitives. In particular do not expand a block,
# associative dimension or leader, even when its top-level handle was approved.
PRIMITIVES = {"LINE", "ARC", "CIRCLE", "ELLIPSE", "POINT", "SPLINE", "LWPOLYLINE", "TEXT", "MTEXT", "POLYLINE"}


def validate(request, docs):
    review = request["review"]
    specs = review["evidence_subset"]
    execution = request["execution"]
    if execution["mode"] != "strict" or execution["assumptions"] or execution["synthetic_common_datum"] or execution.get("local_reference"):
        raise ValueError("证据子集仅支持严格模式的独立局部船体")
    names = [s["file"] for s in specs]
    if len(set(names)) != len(names) or set(names) != {i["path"] for i in request["inputs"]["files"]}:
        raise ValueError("每份原图必须有独立的子集声明")
    for spec in specs:
        name = spec["file"]
        if not name.lower().endswith(".dxf") or name not in docs:
            raise ValueError("证据子集需要可核对原始句柄的 DXF")
        doc = docs[name]
        admitted = set(spec["admit"])
        disputed = {r["handle"] for r in spec["disputed"]}
        if admitted & disputed or any(h not in doc.entitydb for h in admitted | disputed):
            raise ValueError("准入与争议句柄重叠或缺失")
        for ref in review["evidence_refs"]:
            if ref["file"] == name and (not ref["handles"] or not set(ref["handles"]) <= admitted):
                raise ValueError("单位、坐标、视图或参数证据引用未获子集批准")
        for edge in spec["dependencies"]:
            if edge["handle"] not in admitted or not set(edge["requires"]) <= admitted:
                raise ValueError("子集缺少已声明的关联依赖")
        children = set()
        for h in admitted:
            ent = doc.entitydb[h]
            if ent.dxftype() == "POLYLINE":
                required = {c.dxf.handle for c in ent.all_sub_entities()}
                if not required <= admitted:
                    raise ValueError("多段线的顶点或序列结束句柄缺少批准")
                children.update(required)
        # An associative annotation can point TO a curve instead of the curve
        # carrying the pointer. Do not detach such geometry from its context.
        from ezdxf.lldxf.tagwriter import TagCollector
        for other in doc.entitydb.values():
            if other.dxftype() not in {"LEADER","DIMENSION","MULTILEADER","MLEADER","DIMASSOC","ACDBASSOCDEPENDENCY","GROUP"}:
                continue
            for code, value in TagCollector.dxftags(other):
                if 330 <= code <= 369 and value in admitted and value != other.dxf.owner:
                    raise ValueError(f"关联实体 {other.dxf.handle} 引用了准入图元 {value}，需完整关联证据")
        for h in admitted:
            ent = doc.entitydb[h]
            attrs = ent.dxf.all_existing_dxf_attribs()
            if (ent.has_extension_dict or ent.reactors or ent.xdata or ent.appdata
                    or any(k.endswith('_handle') for k in attrs)):
                raise ValueError(f"实体 {h} 含未支持的外部关联")
            if h in children:
                continue
            layer = doc.layers.get(ent.dxf.layer) if ent.dxf.layer in doc.layers else None
            if not layer or layer.is_off() or layer.is_frozen() or ent.dxf.get("invisible",0):
                raise ValueError(f"隐藏或未确定图层状态的图元不得提升为投影依据：{h}")
            if ent.dxf.owner != doc.modelspace().block_record_handle or ent.dxftype() not in PRIMITIVES:
                raise ValueError(f"仅支持独立模型空间图元，块、尺寸、引线及其间接依赖暂缓：{h}")
            if ent.dxftype() in {"MTEXT","TEXT"} and "%<" in ent.dxf.get("text",""):
                raise ValueError("不支持依赖其他实体的文字域")
            if ent.dxftype() == "MTEXT" and ent.has_columns:
                raise ValueError("不支持复合多列文字")


def materialize(request, drawings, target, profile):
    """Start with an empty document: omitted blocks/resources never reach the worker."""
    target.mkdir()
    rows = []
    by_source = {}
    for spec in request["review"]["evidence_subset"]:
        name = spec["file"]
        source = cli.safe_relative(drawings, name)
        expected = next(v["sha256"] for v in request["inputs"]["files"] if v["path"] == name)
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("原件在采集时改变")
        # Parse exactly the bytes that were hashed (binary DXF is also supported).
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            snapshot = Path(tmp)/"source.dxf"
            snapshot.write_bytes(data)
            doc = ezdxf.readfile(snapshot)
        derived = stable_dxf.new("R2018", units=doc.units)      # 时间、GUID 取固定值：同一份证据每次写出同一串字节
        derived.header["$INSBASE"] = doc.header["$INSBASE"]
        allowed = set(spec["admit"])
        mapping = {}
        layout = derived.modelspace()
        for ent in doc.modelspace():
            h = ent.dxf.handle
            if h not in allowed:
                continue
            layout.add_foreign_entity(ent)
            copied = layout[-1]
            mapping[h] = copied.dxf.handle
            if ent.dxftype() == "POLYLINE":
                mapping.update((a.dxf.handle,b.dxf.handle) for a,b in
                               zip(ent.all_sub_entities(),copied.all_sub_entities(),strict=True))
        if set(mapping) != allowed:
            raise ValueError("实际派生实体与准入清单不一致")
        dest = target / name
        dest.parent.mkdir(parents=True,exist_ok=True)
        stable_dxf.saveas(derived, dest)
        derivative = cli.sha256(dest)
        row = dict(file=name,source_sha256=expected,derived_sha256=derivative,source_to_derived=mapping,
                   declared_dependencies=spec["dependencies"],disputed=spec["disputed"],
                   excluded_modelspace=[e.dxf.handle for e in doc.modelspace() if e.dxf.handle not in allowed],
                   default_exclusion="not approved; no source block definitions or other layouts imported")
        rows.append(row)
        by_source[expected] = row
    if profile is not None:
        if set(profile) != {"regions"}:
            raise ValueError("子集配置仅支持既有区域契约，不接受额外误差策略")
        scales = {v["file"]:v["scale_to_m"] for v in request["review"]["unit_confirmations"]}
        for region in profile["regions"]:
            for c in region["curves"]:
                row = by_source.get(c["source_sha256"])
                if row is None or c["handle"] not in row["source_to_derived"]:
                    raise ValueError("曲线配置引用未准入的原图句柄")
                a = np.asarray(c["matrix"],dtype=object)
                if a.shape != (4,4) or any(type(x) not in (int,float) for x in a.flat):
                    raise ValueError("局部曲线配准矩阵类型错误")
                a = a.astype(float)
                rot = a[:3,:3] / scales[row["file"]]
                if (not np.isfinite(a).all() or not np.array_equal(a[3],[0,0,0,1])
                        or not np.allclose(rot.T @ rot,np.eye(3),atol=1e-8,rtol=0)
                        or not np.isclose(np.linalg.det(rot),1.,atol=1e-8,rtol=0)):
                    raise ValueError("局部曲线坐标变换与刚体或单位证据冲突")
                c["handle"] = row["source_to_derived"][c["handle"]]
                c["source_sha256"] = row["derived_sha256"]
    return rows


def worker(src, out, profile):
    # This process is only passed the derived DXFs. No whole-ship or equipment route.
    if profile is None:
        from research_workflow import reconstruct
        return reconstruct(src,out,None,None)
    from s6 import local_curve_fallback
    report = local_curve_fallback({"status":"blocked"}, sorted(src.rglob("*.dxf")),src,out,None,
                                  "strict",profile,cli.sha256(profile))
    folder = out/"strict-surfaces"
    patches = json.loads((folder/"patch-report.json").read_bytes())
    assets = []
    for region in patches["regions"]:
        item = patches["assets"].get(region["id"])
        if item:
            assets.append(dict(path="strict-surfaces/"+item["path"],sha256=item["sha256"],
                               face_evidence="strict-surfaces/"+region["evidence"]))
    cli.write_json(out/"receipt.json",dict(status=report["status"],assets=assets,regions=patches["regions"]))
    return 10 if assets else 4


def execute(request_path, request, drawings, out, started, wall, bundle, approval, optional):
    from datetime import datetime, timezone
    from tempfile import TemporaryDirectory
    import subprocess
    import time

    with TemporaryDirectory(prefix="approved-hull-") as tmp:
        base = Path(tmp)
        source = base/"drawings"
        profile = None
        if "curve_profile" in optional:
            raw = optional["curve_profile"].read_bytes()
            expected = request["execution"]["curve_profile"]["sha256"]
            if hashlib.sha256(raw).hexdigest() != expected:
                raise cli.BlockedInput("曲线配置在运行前改变")
            if not any(p["name"] == "curve_profile_sha256" and p["value"] == expected and p["evidence_ids"]
                       for p in request["review"]["confirmed_parameters"]):
                raise cli.BlockedInput("局部配准与站位须绑定当前曲线配置摘要及原图证据")
            profile = json.loads(raw)
        try:
            sources = materialize(request, drawings, source, profile)
        except (ValueError, KeyError, TypeError, ezdxf.DXFError) as exc:
            raise cli.BlockedInput(str(exc)) from exc
        job = base/"output"
        job.mkdir()
        cmd = [sys.executable, str(Path(__file__).resolve()), str(source), str(job)]
        if profile is not None:
            cli.write_json(base/"profile.json",profile)
            cmd.append(str(base/"profile.json"))
        proc = subprocess.run(cmd,capture_output=True,timeout=request["execution"].get("timeout_seconds",1800))
        (out/"subset.stdout").write_bytes(proc.stdout)
        (out/"subset.stderr").write_bytes(proc.stderr)
        if proc.returncode not in (4,10):
            raise RuntimeError(f"子集建模异常 exit={proc.returncode}，见 subset.stderr")
        receipt = json.loads((job/"receipt.json").read_bytes())
        reverse = {r["derived_sha256"]+":"+v:r["source_sha256"]+":"+k for r in sources for k,v in r["source_to_derived"].items()}
        models = []
        for item in receipt.get("assets",[]):
            model = cli.safe_relative(job,item["path"])
            if cli.sha256(model) != item["sha256"]:
                raise cli.BlockedInput("子集模型读回指纹不符")
            face = json.loads(cli.safe_relative(job,item["face_evidence"]).read_bytes())
            if (face.get("asset") or face.get("asset_sha256")) != item["sha256"] or not face.get("faces"):
                raise cli.BlockedInput("缺少与资产绑定的逐面证据")
            native_faces = []
            for triangle in face["faces"]:
                keys = triangle.get("handles") or triangle.get("between")
                if not keys or any(k not in reverse for k in keys):
                    raise cli.BlockedInput("模型面引用了准入集合以外的几何")
                native_faces.append([reverse[k] for k in keys])
            support = [reverse[q[1]] for q in face.get("support",[])]
            holdout = sorted({reverse[q["source"]] for q in face.get("holdout",[])})
            profile_sources = []
            # Include indirect interpolation controls and holdouts as well as
            # the handles actually cited by individual triangles.
            regions = (profile or {}).get("regions",[])
            if profile is None and "baseline_face_evidence" in item:
                sheet = cli.safe_relative(job,item["decision"]).parent
                regions = json.loads((sheet/"profile.json").read_bytes())["regions"]
            evidence_name = Path(item.get("baseline_face_evidence",item["face_evidence"])).name
            for region in regions:
                if evidence_name == region["id"]+"-evidence.json":
                    profile_sources = [dict(source=reverse[c["source_sha256"]+":"+c["handle"]],use=c["use"])
                                       for c in region["curves"]]
            if not profile_sources:
                raise cli.BlockedInput("模型缺少可回查的配准曲线集合")
            models.append(dict(path="model/"+item["path"],sha256=item["sha256"],face_sources=native_faces,
                               interpolation_support=support,holdout=holdout,registered_curves=profile_sources,face_evidence="model/"+item["face_evidence"]))
        # Check for source/review changes before publishing anything from private staging.
        current = json.loads(request_path.read_bytes())
        cli.validate_schema(current)
        try:
            _,_,end_bundle,end_approval,_ = cli.inspect_inputs(request_path,current)
        except (OSError,ValueError) as exc:
            raise cli.BlockedInput(f"子集批准在执行期间失效：{exc}") from exc
        if end_bundle != bundle or end_approval != approval:
            raise cli.BlockedInput("子集批准在执行期间改变")
        import shutil
        shutil.copytree(job,out/"model")
        cli.write_json(out/"subset-index.json",dict(review_sha256=approval,sources=sources,models=models,
                      scope="local_hull_only",registration_approved=False))
    status = "partial" if models else "blocked"
    closed = {"status":"blocked","reason":"局部船体子集未授权此分项"}
    quality = "model/strict-surfaces/patch-report.json" if profile is not None else "model/receipt.json"
    result = dict(schema_version="1.0",request_id=request["request_id"],run_id=request["run_id"],
                  skill_version=cli.VERSION_TEXT,skill_commit="34d9b4070d6491fdb135951ab58ada0b055df321",
                  mode="strict",status=status,exit_code=cli.EXIT[status],started_at=started.isoformat(),
                  finished_at=datetime.now(timezone.utc).isoformat(),duration_seconds=round(time.monotonic()-wall,6),
                  input_bundle_sha256=bundle,review_binding_sha256=approval,engineering_approved=False,
                  formal_calculation_authorized=False,s6_manifest=None,assembly=None,
                  quality_report={"path":quality,"sha256":cli.sha256(out/quality),"status":status},
                  evidence_map={"path":"subset-index.json","sha256":cli.sha256(out/"subset-index.json")},
                  assets=[cli.inventory(out/m["path"],out,"strict_delivery","hull","strict") for m in models],
                  stage_status={"hull":{"status":status},"structure":closed,"equipment":closed},
                  diagnostic=None if models else {"category":"needs_evidence","message":"见逐区域报告或模型调查记录"})
    cli.write_json(out/"result.json",result)
    cli.write_sums(out)
    return result


if __name__ == "__main__":
    raise SystemExit(worker(Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[3]) if len(sys.argv)>3 else None))
