"""既有严格片体的单次、有固定评价域的研究修正。"""

import numpy as np

from geometry import read_curves, read_exchange, quality
from coordinate_contract import read_meta
from holdout_quality import footprint, residuals, stats, score
from independent_cli import sha256, write_json
from reconstruct import write_asset
import surface_core
from waterline_grid import knots, mesh_grid


def evaluate(path, curves, budget):
    mesh = read_exchange(path)
    _, tree, domain = footprint(mesh)
    values, ambiguous = residuals((mesh, tree), curves, budget)
    if ambiguous:
        raise ValueError("留出位置半宽多解")
    return values, domain, quality(mesh)


def repair(folder, baseline, region, documents, budget, evidence):
    source = read_meta(baseline)
    if source.get("domain") != "open_unsigned_halfbreadth" or source.get("formal_calculation_authorized") is not False:
        raise ValueError("仅处理明确的研究级无符号半宽片体")
    originals = set()
    def load(role):
        result = []
        for spec in region["curves"]:
            if spec["use"] != role:
                continue
            key = spec["source_sha256"] + ":" + spec["handle"]
            if key in originals:
                raise ValueError("拟合与留出曲线必须独立且唯一")
            originals.add(key)
            curve, = read_curves(documents[spec["source_sha256"]], [spec])
            result.append(dict(curve, handle=key))
        return result

    train = load("constraint")
    if len({(c["source_sha256"],c["handle"]) for c in region["curves"] if c["use"]=="holdout"}) < 2:
        return {"decision": "retain_baseline", "reason": "独立留出曲线不足", "attempts": 0}
    if len(train) < 3 or any(c["kind"] != "waterline" for c in train):
        return {"decision": "retain_baseline", "reason": "缺少三条分层的独立约束水线", "attempts": 0}
    points = sorted((np.array(c["points_m"]) for c in train), key=lambda p:p[0,2])
    levels = [p[0,2] for p in points]
    if any(np.ptp(p[:,2]) > budget for p in points) or min(np.diff(levels)) <= budget:
        raise ValueError("水线高度不恒定或层间不独立")
    mesh = mesh_grid(surface_core, knots(region["stations_m"],8), levels, points, "pchip", 1, 8)
    folder.mkdir()
    report = dict(domain="registered_halfbreadth_patches", mode="research", vertex_budget_m=budget, assets={})
    path = folder/"waterlines_pchip.glb"
    write_asset(folder, "waterlines_pchip", path.name, mesh, report)
    seals = {"before":sha256(baseline), "after":sha256(path)}
    write_json(folder/"predictions.json", seals)
    held = load("holdout")
    before, area, prior_quality = evaluate(baseline, held, budget)
    after, new_area, qa = evaluate(path, held, budget)
    frozen = {(i["source"],i["sample"]):i["dy_m"] for i in evidence["holdout"]}
    def eligible(values):
        return {k for k,v in values.items() if v is not None}
    if set(before)!=set(frozen) or eligible(before)!=eligible(frozen) or any(
            abs(before[k]-frozen[k])>1e-8 for k in eligible(before)):
        raise ValueError("原模型与封存的留出身份或残差不符")
    if set(after)!=set(before) or eligible(after)!=eligible(before) or area.symmetric_difference(new_area).area>1e-8:
        raise ValueError("修正改变评价范围")
    if read_meta(path)["coordinates"] != source["coordinates"] or seals!={"before":sha256(baseline),"after":sha256(path)}:
        raise ValueError("模型坐标或封存指纹不一致")
    verdict = score(before, after, budget)
    topo = qa["topology"]
    good_mesh = (qa["verification_status"]=="executed" and qa["self_intersection_pairs"]==0
                 and qa["vertex_manifold"] and qa["components"]==prior_quality["components"]
                 and not any(topo[k] for k in ("nonmanifold_edges","inconsistent_winding_edges","duplicate_faces","degenerate_faces","invalid_faces")))
    guides = [dict(c, use="holdout") for c in train]
    left,_,_ = evaluate(baseline,guides,budget)
    right,_,_ = evaluate(path,guides,budget)
    support_ok = eligible(left)==eligible(right) and bool(eligible(left))
    guidescores = [stats([x for x in v.values() if x is not None]) for v in (left,right)]
    keep = (good_mesh and verdict["research_candidate_improvement"] and support_ok
            and guidescores[1]["max_m"]<=guidescores[0]["max_m"]+budget)
    # 每个面依赖已选水线和其间单调插值，保守登记完整约束集合，分开列出直测线。
    levels_to_handles = sorted((c["points_m"][0][2], c["handle"]) for c in train)
    zones = np.searchsorted(levels, mesh.triangles_center[:,2], side="right") - 1
    write_json(folder/"face-evidence.json", dict(asset_sha256=seals["after"], profile_sha256=evidence["profile"],
        support=levels_to_handles, interpretation="由相邻约束层插值；导数还使用相邻层的样点",
        faces=[dict(face=i, between=[levels_to_handles[k][1],levels_to_handles[k+1][1]]) for i,k in enumerate(zones)],
        direct_surface_measurement=False, formal_calculation_authorized=False))
    write_json(folder/"holdout.json", [dict(source=k[0],sample=k[1],before=before[k],after=after[k]) for k in sorted(before)])
    return dict(decision="accept_local" if keep else "retain_baseline", attempts=1, maximum_attempts=1,
                reason="固定覆盖与独立分组的精度、原水线保护及拓扑联合评价", hashes=seals,
                quality=qa, comparison=verdict, guide_scores=guidescores, source_curves=region["curves"],
                engineering_approved=False)
