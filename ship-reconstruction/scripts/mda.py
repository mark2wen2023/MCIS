"""Evidence-limited synthetic multi-drawing assembly; all distances in metres."""
import json
import math
import re
from pathlib import Path

import numpy as np

FRAME = re.compile(r"FRAME: X FORWARD, Y PORT, Z UP\. ORIGIN: (AFT TRANSOM|AFT PERPENDICULAR) / CENTERLINE / BASELINE\.?")
REGISTER = re.compile(r"(?:[A-Z]+[0-9]+ )?(?:COMMON DATUM|PIVOT REGISTER) (O|[0-9A-F]+)")
PIVOT = "FRAME X FORWARD Y PORT Z UP; METRES; INSERT IS PIVOT"
SENSITIVE_DATUM = re.compile(r"(?:^|[;\n]\s*)(?:(?:[A-Z]+[0-9]+ )?(?:COMMON DATUM|PIVOT REGISTER)|"
                             r"FRAME(?:\s*[:=]|\s+[XYZ]\b)|ORIGIN\s*[:=])", re.I)
POLICY = dict(version="mda/1", max_residual_m=1e-5, min_singular_m=1e-3,
              max_condition=1000, max_relative_strain=1e-5)


def compare_points(source, target):
    a, b = np.asarray(source, dtype=float), np.asarray(target, dtype=float)
    if a.shape != b.shape or a.ndim != 2 or a.shape[1] != 3 or len(a) < 4:
        raise ValueError("至少需要四个三维对应点")
    diagnostics = []
    for points in (a, b):
        if not np.isfinite(points).all() or len(np.unique(points, axis=0)) != len(points):
            raise ValueError("无效或重复控制点")
        centered = points - points.mean(axis=0)
        s = np.linalg.svd(centered, compute_uv=False)
        if s[-1] < POLICY["min_singular_m"] or s[0] / s[-1] > POLICY["max_condition"]:
            raise ValueError("控制点分布秩或几何条件不足")
        diagnostics.append(dict(rank=int(np.linalg.matrix_rank(centered)), singular_m=s.tolist(),
                                condition=float(s[0] / s[-1])))
    affine = np.linalg.lstsq(a-a.mean(0), b-b.mean(0), rcond=None)[0]
    stretch = np.linalg.svd(affine, compute_uv=False)
    if np.linalg.det(affine) <= 0 or max(abs(stretch-1)) > POLICY["max_relative_strain"]:
        raise ValueError("对应点显示镜像、缩放或剪切")
    residual = np.linalg.norm(a-b, axis=1)
    if max(residual) > POLICY["max_residual_m"]:
        raise ValueError("控制点偏离已批准恒等配准")
    return dict(distributions=diagnostics, residuals_m=residual.tolist(),
                fitted_determinant=float(np.linalg.det(affine)), fitted_stretch=stretch.tolist(),
                approved_matrix=np.eye(4).tolist())


def read_sheet(doc, handles):
    from installation_constraints import explicit_install

    model = doc.modelspace()
    frames, anchors, registers, mount = [], {}, {}, {}
    convention = []
    for entity in model.query("TEXT MTEXT"):
        h, text = entity.dxf.handle, entity.plain_text().strip()
        upper = text.upper()
        frame = FRAME.fullmatch(upper)
        marker = REGISTER.fullmatch(upper)
        installer = explicit_install(text)
        if SENSITIVE_DATUM.search(upper):
            if h not in handles:
                raise ValueError("图面存在未审核的基准或安装声明")
            if entity.dxftype() != "TEXT" or not (frame or marker or text == PIVOT or installer):
                raise ValueError("图面存在不支持或相互矛盾的基准或安装声明")
        if entity.dxftype() != "TEXT":
            continue
        if h not in handles:
            continue
        if entity.dxf.extrusion != (0, 0, 1):
            raise ValueError("控制点使用未支持的实体坐标")
        pos = list(entity.dxf.insert)
        if frame:
            frames.append((frame.group(1), h))
        elif text == PIVOT:
            convention.append(h)
        elif text.startswith("EQUIPMENT "):
            anchors[h] = dict(handle=h, point_m=pos)
        elif marker:
            key = marker.group(1)
            if key in registers:
                raise ValueError("控制点对应名称重复")
            registers[key] = dict(handle=h, point_m=pos)
        elif installer:
            key = installer.group(1)
            if key in mount:
                raise ValueError("安装声明重复")
            mount[key] = h
        elif text.upper().startswith("FRAME"):
            raise ValueError("存在不一致的坐标系声明")
    if len(frames) != 1 or len(convention) > 1:
        raise ValueError("缺少唯一原点和船轴证据")
    if anchors:
        if len(convention) != 1 or registers:
            raise ValueError("枢轴来源或对应关系不唯一")
        anchors["O"] = dict(handle=frames[0][1], point_m=[0, 0, 0])
    elif not registers or convention:
        raise ValueError("缺少明确对应点")
    return dict(origin=frames[0][0], frame_handle=frames[0][1], pivot_convention=convention,
                source_sheet=bool(anchors), points=anchors or registers, installation=mount)


class InstallationConflict(ValueError):
    def __init__(self, graph):
        self.graph = graph
        row = graph["blocking"][0]
        detail = "未审核的基准或安装声明" if not row.get("reviewed") else "不支持或相互矛盾的基准或安装声明"
        super().__init__(f"{detail}：安装证据冲突或作用域待审，{row.get('file','跨图')} {row.get('handle','')} {row['resolution']}")


def qualify(request, documents, evidence, graph=None):
    from installation_constraints import collect
    if graph is None:
        graph = collect(request, documents, evidence)
    if graph["blocking"]:
        raise InstallationConflict(graph)
    review = request["review"]
    units = review["unit_confirmations"]
    if len(units) < 2 or any(u["drawing_unit"] != "m" for u in units):
        raise ValueError("当前多图登记要求逐图米制")
    files = {}
    for u in units:
        name = u["file"]
        if Path(name).suffix.lower() != ".dxf":
            raise ValueError("共同基准仅接受直接 DXF 证据")
        views = [v for v in review["views"] if v["file"] == name]
        if len(views) != 1 or not np.array_equal(np.array(views[0]["drawing_to_vessel_4x4"]).reshape(4,4), np.eye(4)):
            raise ValueError("视图未唯一确认恒等船轴")
        ids = set(views[0]["evidence_ids"]) & set(review["coordinate_frame"]["evidence_ids"])
        if not ids or any(evidence[k]["file"] != name for k in ids) or name not in documents:
            raise ValueError("本图视图和船轴未绑定同一原件证据")
        handles = {h for k in ids for h in evidence[k]["handles"]}
        files[name] = dict(**read_sheet(documents[name], handles), evidence_ids=sorted(ids),
                           unit_evidence_ids=u["evidence_ids"], sha256=evidence[sorted(ids)[0]]["source_sha256"])
    refs = [name for name, f in files.items() if f["source_sheet"]]
    if len(refs) != 1:
        raise ValueError("需要唯一的船轴枢轴来源")
    ref = files[refs[0]]
    description = review["coordinate_frame"]["origin_description"].upper().strip().removesuffix(" (SYNTHETIC ONLY)")
    if description.rstrip(".") != ref["origin"] + " / CENTERLINE / BASELINE":
        raise ValueError("审核原点描述与来源图面不一致")
    keys = sorted(ref["points"])
    for f in files.values():
        if f["origin"] != ref["origin"] or sorted(f["points"]) != keys:
            raise ValueError("跨图原点或对应点集合不一致")
        try:
            with np.errstate(over="raise", invalid="raise", divide="raise"):
                f["fit"] = compare_points([f["points"][k]["point_m"] for k in keys],
                                          [ref["points"][k]["point_m"] for k in keys])
        except (np.linalg.LinAlgError, FloatingPointError) as exc:
            raise ValueError("控制点条件超出数值范围") from exc
    return dict(policy=POLICY, reference=refs[0], point_order=keys, files=files, installation_constraints=graph)


def approval_material(proof):
    """Bind observations and budgets rather than platform-specific LAPACK rounding."""
    return dict(policy=proof["policy"], reference=proof["reference"], point_order=proof["point_order"],
                installation_constraints=proof["installation_constraints"],
                files={name: {k: v for k, v in sheet.items() if k != "fit"}
                       for name, sheet in proof["files"].items()})


def hull_entry(s6, manifest, proof, frame):
    from cad_input import declarations, fingerprint
    from coordinate_contract import TO_GLTF, contract, read_meta

    geometry = json.loads((s6 / "geometry.json").read_bytes())
    reference = proof["files"][proof["reference"]]
    source = reference["sha256"]
    admission = geometry["modeling_admission"]
    if (admission["state"] != "local_symmetric" or geometry["issues"] or geometry["conflicts"]
            or len(geometry["tables"]) != 1 or geometry["tables"][0]["source_sha256"] != source
            or {r["scope"] for r in admission["blocked_regions"]} != {"absolute_frame_and_signed_components"}
            or any(r["kind"] == "transverse_sign" and r["scope"] != "table_half_breadth_sign"
                   for r in geometry["uncertainties"])):
        raise ValueError("船体存在共同基准以外的建模阻塞")
    table = geometry["tables"][0]
    inv = next(i for i in geometry["inventory"] if i["source_sha256"] == source)
    notes = [n for n in inv["registration_notes"] if n["layout"] == table["layout"]]
    declarations_found = declarations([dict(handle=n["instance"], type="TEXT", text=n["text"]) for n in notes])
    if (not declarations_found["frame"] or not declarations_found["symmetric"]
            or reference["frame_handle"] not in {n["instance"] for n in notes}):
        raise ValueError("船体型值表缺少同布局船轴、对称性和原点依据")
    hull = manifest["hull"]["asset"]
    path = s6 / hull["file"]
    coord = hull["coordinates"]
    origin = coord["origin_in_reference_m"]
    if (hull["quality"]["closed_verified"] is not True or fingerprint(path) != hull["sha256"]
            or coord != contract("local_hull", origin) or read_meta(path)["coordinates"] != coord):
        raise ValueError("局部船体质量、指纹或坐标校验失败")
    transform = np.eye(4)
    transform[:3, 3] = TO_GLTF @ np.asarray(origin)
    return dict(id="hull", role="hull", frame=frame, asset=path, sha256=hull["sha256"],
                transform=transform.tolist(), registration="synthetic_common_datum",
                evidence={"source_sha256": source, "frame_handle": reference["frame_handle"],
                          "face_evidence_path": "s6/manifest.json#/hull/evidence/face_evidence",
                          "source_coordinates": coord})


def structural_entries(s6, manifest, proof, frame):
    from coordinate_contract import TO_GLTF

    sheets = {item["sha256"]: item for item in proof["files"].values()}
    entries, withheld = [], []
    for component in manifest["structure"].get("registered_components", []):
        key = component["id"]
        sources = component.get("sources", [])
        valid_frames = True
        for source in sources:
            matrix = np.asarray(source.get("matrix"), dtype=float)
            if (matrix.shape != (4, 4) or not np.isfinite(matrix).all()
                    or not np.array_equal(matrix[3], [0, 0, 0, 1])
                    or not np.allclose(matrix[:3, :3].T @ matrix[:3, :3], np.eye(3), atol=1e-8, rtol=0)
                    or abs(np.linalg.det(matrix[:3, :3]) - 1) > 1e-8):
                valid_frames = False
        second_error = component.get("second_view_error_m")
        if (not valid_frames or type(second_error) not in (int, float)
                or not 0 <= second_error <= POLICY["max_residual_m"]
                or component.get("geometry_status") != "research_geometry_verified"
                or not component.get("quality", {}).get("closed_verified")
                or component.get("issues") or len({s["source_sha256"] for s in sources}) < 2
                or not all(key in sheets[s["source_sha256"]]["installation"] for s in sources)):
            withheld.append(dict(id=key, reason="缺少双视图几何或逐来源安装声明"))
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]+", key) or component["asset"] != key + ".ply":
            raise ValueError("构件身份与 S4 产物不匹配")
        transform = np.eye(4)
        transform[:3, :3] = TO_GLTF
        entries.append(dict(id=key, role=component["type"], frame=frame,
                            asset=s6 / "structure" / component["asset"], sha256=component["asset_sha256"],
                            registration="synthetic_common_datum", transform=transform.tolist(),
                            evidence=dict(sources=sources, face_source=component["face_source"],
                                          installation_handles={s["source_sha256"]: sheets[s["source_sha256"]]["installation"][key]
                                                                for s in sources},
                                          material_and_connection="unverified")))
    return entries, withheld


def assemble(out, s6, manifest, proof, approval):
    """Re-use S6 attach on original source meshes. Caller audits motion before publication."""
    import trimesh
    from cad_input import fingerprint
    from s6_equipment.intake import articulation_digest, read_articulation
    from s6_equipment.structures import attach

    equip = manifest["equipment"]["assets"]
    if len(equip) != 1 or manifest["equipment"]["rejected"]:
        raise ValueError("设备来源场景不唯一或包含未解决注记")
    local = equip[0]
    glb, sidecar = s6 / local["file"], s6 / local["json"]
    cfg = json.loads(sidecar.read_bytes())
    scene = read_articulation(glb, cfg)
    reference = proof["files"][proof["reference"]]
    if cfg.get("structures") or not cfg["joints"] or any(
            j["evidence"]["original_source_sha256"] != reference["sha256"]
            or j["evidence"]["frame"] not in reference["pivot_convention"] for j in cfg["joints"]):
        raise ValueError("设备安装来源未关联共同基准")
    from coordinate_contract import TO_GLTF
    anchors = reference["points"]
    joints_by_handle = {j["evidence"]["annotation"]: j for j in cfg["joints"]}
    for key in anchors.keys() - {"O"}:
        joint = joints_by_handle.get(key)
        if not joint or not np.allclose(joint["pivot_parent_m"], TO_GLTF @ anchors[key]["point_m"],
                                        atol=POLICY["max_residual_m"], rtol=0):
            raise ValueError("审核枢轴未与生成设备的实际轴点对应")
    hull = hull_entry(s6, manifest, proof, cfg["axes"])
    structures, withheld = structural_entries(s6, manifest, proof, cfg["axes"])
    entries = [hull, *structures]
    scene, cfg = attach(scene, cfg, entries)
    folder = out / "mda"
    folder.mkdir()
    target = folder / "assembly.glb"
    cfg.update(scope="mda/1", model_file=target.name, review_binding_sha256=approval)
    tags = dict(mode="demo", engineering_approved=False, formal_calculation_authorized=False,
                coordinates=cfg["coordinates"], articulation_sha256=articulation_digest(cfg))
    target.write_bytes(trimesh.exchange.gltf.export_glb(scene, tree_postprocessor=lambda j:j["asset"].update(extras=tags)))
    cfg["model_sha256"] = fingerprint(target)
    actual = read_articulation(target, cfg)
    if set(scene.graph.nodes_geometry) != set(actual.graph.nodes_geometry):
        raise ValueError("装配读回的节点集合发生变化")
    errors = {}
    for node in scene.graph.nodes_geometry:
        a, ka = scene.graph[node]
        b, kb = actual.graph[node]
        mesh_a, mesh_b = scene.geometry[ka], actual.geometry[kb]
        if not np.array_equal(mesh_a.faces, mesh_b.faces):
            raise ValueError("装配读回拓扑变化")
        distance = np.linalg.norm(trimesh.transform_points(mesh_a.vertices, a) -
                                  trimesh.transform_points(mesh_b.vertices, b), axis=1)
        errors[node] = float(np.max(distance))
        if not math.isfinite(errors[node]) or errors[node] > POLICY["max_residual_m"]:
            raise ValueError("装配读回坐标超出预算")
    proof_index = dict(protocol=proof["policy"]["version"], approval_sha256=approval, registration=proof,
                       local_equipment=dict(file=local["file"], sha256=local["sha256"], sidecar_sha256=fingerprint(sidecar)),
                       fixed_assets=[{**r, "asset": str(r["asset"].relative_to(out))} for r in entries],
                       withheld=withheld, readback_node_errors_m=errors)
    (folder / "registration.json").write_text(json.dumps(proof_index, ensure_ascii=False, indent=2, allow_nan=False)+"\n")
    cfg_file = folder / "articulation.json"
    cfg_file.write_text(json.dumps(cfg, ensure_ascii=False, indent=2, allow_nan=False)+"\n")
    return target, cfg_file, cfg, proof_index
