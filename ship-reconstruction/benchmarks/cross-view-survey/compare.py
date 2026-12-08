"""Compare a sealed local candidate to historical open meshes without fitting to the reference."""

import argparse
from pathlib import Path
import importlib.util
import json
from shapely import union_all
import numpy as np
import ezdxf
from survey import save, digest
from geometry import read_curves, quality

spec = importlib.util.spec_from_file_location(
    "previous_patch_audit", Path(__file__).resolve().parents[1] / "patch-audit/run.py"
)
qa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qa)


def compare(actual, ref):
    polygons, tree, footprint = qa.footprint(actual)
    rp, _, _ = qa.footprint(ref)
    total = square = absolute_max = 0.0
    for j, polygon in enumerate(rp):
        for i in tree.query(polygon, predicate="intersects"):
            piece = polygon.intersection(polygons[i])
            if piece.area <= 0:
                continue
            ring = np.array(piece.exterior.coords)[:-1]
            errors = [
                qa.width(actual.triangles[i], p) - qa.width(ref.triangles[j], p) for p in ring
            ]
            absolute_max = max(absolute_max, max(map(abs, errors)))
            for k in range(1, len(ring) - 1):
                a, b = ring[k] - ring[0], ring[k + 1] - ring[0]
                area = abs(a[0] * b[1] - b[0] * a[1]) / 2
                v = np.array([errors[0], errors[k], errors[k + 1]])
                total += area
                square += area * (v.sum() ** 2 + v @ v) / 12
    return total, square, absolute_max


def main(patch_dir, reference_dir, out, cad):
    receipt = qa.read(patch_dir / "patch-report.json")
    profile = qa.read(patch_dir / "registration.json")
    index = qa.read(reference_dir / "selection-index.json")
    result = []
    receipts = json.loads((cad / "conversion.json").read_bytes())
    sources = {r["dxf_sha256"]: cad / (r["source_sha256"] + ".dxf") for r in receipts}
    for region in profile["regions"]:
        name = region["id"]
        record = receipt["assets"].get(name)
        if not record:
            continue
        path = patch_dir / record["path"]
        actual, frame = qa.read_mesh(path)
        if digest(path) != record["sha256"]:
            raise ValueError("新资产指纹不符")
        if frame["reference_frame"] != "local_hull":
            raise ValueError("输入不是局部半宽资产")
        held = []
        for s in region["curves"]:
            if s["use"] != "holdout":
                continue
            dxf = sources[s["source_sha256"]]
            if digest(dxf) != s["source_sha256"]:
                raise ValueError("留出曲线未链接到实际持有的DXF")
            (c,) = read_curves(ezdxf.readfile(dxf), [s])
            c["handle"] = s["source_sha256"] + ":" + s["handle"]
            held.append(c)
        _, tree, fp = qa.footprint(actual)
        rs, ambiguity = qa.residuals((actual, tree), held, receipt["vertex_budget_m"])
        holdout = {}
        for c in held:
            vals = [v for (h, _), v in rs.items() if h == c["handle"]]
            holdout[c["handle"]] = {
                "kind": c["kind"],
                "total": len(vals),
                **qa.stats([v for v in vals if v is not None]),
            }
        comparisons = []
        overlaps = []
        for item in index["regions"]:
            asset = reference_dir / item["glb"]
            if digest(asset) != item["sha256"]:
                raise ValueError("参考资产指纹不符")
            ref, co = qa.read_mesh(asset)
            if co != frame:
                raise ValueError("参考帧不匹配")
            _, _, reference_footprint = qa.footprint(ref)
            overlaps.append(fp.intersection(reference_footprint))
            area, square, max_abs = compare(actual, ref)
            comparisons.append(
                {
                    "reference_region": item["region"],
                    "reference_sha256": item["sha256"],
                    "matched_xz_area_m2": area,
                    "integrated_squared_error_m4": square,
                    "max_halfbreadth_difference_m": max_abs if area else None,
                }
            )
        area = sum(i["matched_xz_area_m2"] for i in comparisons)
        if not np.isclose(area, union_all(overlaps).area, rtol=1e-9, atol=1e-12):
            raise ValueError("参考片体或当前片体存在多重覆盖，不能累加重叠面积")
        result.append(
            {
                "region": name,
                "model_sha256": digest(path),
                "quality": quality(actual),
                "holdout": holdout,
                "ambiguous_points": ambiguity,
                "reference_type": "historical open unsigned same-source research patches; not independent design truth",
                "total_xz_area_m2": float(fp.area),
                "overlap_xz_area_m2": area,
                "overlap_fraction": area / fp.area,
                "area_weighted_rmse_m": (
                    sum(i["integrated_squared_error_m4"] for i in comparisons) / area
                )
                ** 0.5
                if area
                else None,
                "max_difference_m": max(
                    (
                        i["max_halfbreadth_difference_m"]
                        for i in comparisons
                        if i["matched_xz_area_m2"]
                    ),
                    default=None,
                ),
                "reference_pairs": comparisons,
            }
        )
    save(out, result)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("patch_dir", "reference_dir", "out", "cad"):
        p.add_argument(k, type=Path)
    a = p.parse_args()
    main(a.patch_dir, a.reference_dir, a.out, a.cad)
