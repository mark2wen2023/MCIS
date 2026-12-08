"""Use freshly parsed layout ticks and original CAD curves to test repeated deck feature identities."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys

import ezdxf
from ezdxf.path import make_path
import numpy as np
from shapely import LineString, Point


from s2lib.cad import read as cad_read
from s2lib.curves import hits
from s4lib.annotations import LayoutIndex


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def physical_rows(table, entities):
    paired = defaultdict(dict)
    for c in table["cells"]:
        if not re.search("甲板.*边线|deck.*(?:edge|line)", c["field_label"], re.I):
            continue
        if (
            c["status"] not in ("numeric", "explicit_zero")
            or c["value_m"] is None
            or c["station_m"] is None
        ):
            continue
        group = re.sub(r"\s+", "", c["group"]).lower()
        kind = (
            "y"
            if re.search("半宽|halfbreadth", group)
            else "z"
            if re.search("高度|height", group)
            else None
        )
        if not kind:
            continue
        if any(
            h not in entities
            for h in [*c["handles"], c["row_header"]["handle"], c["field_header"]["handle"]]
        ):
            raise ValueError("表内原文、站位或字段缺少原图来源")
        pair = paired[(c["station_m"], c["field_label"])]
        if kind in pair:
            raise ValueError("同一站和字段存在多个原值")
        pair[kind] = dict(
            m=c["value_m"],
            handles=c["handles"],
            station=c["station_label"],
            header=c["field_header"]["handle"],
            row=c["row_header"]["handle"],
            raw=c["raw_texts"],
            unit=c["unit"],
            unit_basis=c.get("unit_basis"),
        )
    return [
        dict(station_m=x, feature=label, **raw)
        for (x, label), raw in sorted(paired.items())
        if set(raw) == {"y", "z"}
    ]


def frame_curves(doc, f):
    ids = {i[k] for i in f["ticks"] for k in ("line", "label")}
    lo, hi = np.asarray(f["paper_bounds"])
    ext = hi - lo
    view = f["view"]
    matrix = np.array([f["axes"][k] for k in view])
    curves = {}
    for e in doc.modelspace():
        if (
            e.dxftype() not in {"SPLINE", "POLYLINE", "LWPOLYLINE", "ARC", "LINE"}
            or e.dxf.handle in ids
        ):
            continue
        if e.dxftype() == "POLYLINE" and not e.is_2d_polyline:
            continue
        points = np.asarray([list(v)[:2] for v in make_path(e).flattening(0.025)])
        if (
            len(points) < 2
            or np.any(points.mean(axis=0) < lo - 0.36 * ext)
            or np.any(points.mean(axis=0) > hi + 0.36 * ext)
        ):
            continue
        model = np.column_stack([points, np.ones(len(points))]) @ matrix.T
        curves[e.dxf.handle] = (e.dxftype(), model)
    return curves


def witnesses(rows, family, tolerance):
    records = []
    for index, target in enumerate(rows):
        x, y, z = target["station_m"], target["y"]["m"], target["z"]["m"]
        matches = {}
        for view, curves in family.items():
            found = []
            for h, (kind, xy) in curves.items():
                path = LineString(xy)
                if view == "YZ":
                    points = [(sg * y, z) for sg in (-1, 1)]
                    ds = [path.distance(Point(t)) for t in points]
                    err = min(ds)
                    if err > tolerance:
                        continue
                    best = points[ds.index(err)]
                    endpoint = float(np.linalg.norm(xy[[0, -1]] - best, axis=1).min())
                    found.append(
                        dict(
                            handle=h,
                            type=kind,
                            error_m=err,
                            at_endpoint=endpoint <= tolerance,
                            endpoint_error_m=endpoint,
                            drawn_side=int(np.sign(best[0])),
                        )
                    )
                    continue
                target_m = y if view == "XY" else z
                values = hits(x, xy)
                if not len(values):
                    continue
                residues = abs((abs(values) if view == "XY" else values) - target_m)
                best = int(residues.argmin())
                err = float(residues[best])
                if err > tolerance:
                    continue
                # The queried row is never evidence for the repeated-feature checks.
                other = []
                for j, row in enumerate(rows):
                    if j == index:
                        continue
                    vv = hits(row["station_m"], xy)
                    expected = row["y" if view == "XY" else "z"]["m"]
                    if (
                        len(vv)
                        and min(abs((abs(vv) if view == "XY" else vv) - expected)) <= tolerance
                    ):
                        other.append(dict(station_m=row["station_m"], ordinate_m=expected))
                found.append(
                    dict(
                        handle=h,
                        type=kind,
                        error_m=err,
                        crossings=len(values),
                        drawn_side=int(np.sign(values[best])) if view == "XY" else None,
                        other_matching_stations=other,
                        nonconstant_holdout_support=bool(
                            len(other) >= 3
                            and np.ptp([a["ordinate_m"] for a in other]) > 2 * tolerance
                        ),
                    )
                )
            matches[view] = sorted(found, key=lambda r: r["error_m"])
        records.append(dict(target=target, view_matches=matches))
    return records


def run(plan, cad, originals, out):
    out.mkdir(parents=True, exist_ok=False)
    raw = plan / "geometry.json"
    g = json.loads(raw.read_bytes())
    conversions = json.loads((cad / "conversion.json").read_bytes())
    receipts = {r["dxf_sha256"]: r for r in conversions}
    results = []
    if len(receipts) != len(conversions) or {i["source_sha256"] for i in g["inventory"]} != set(
        receipts
    ):
        raise ValueError("必须用保留的确切DXF运行计划，全部输入指纹应与转换回执一一对应")
    for row in conversions:
        if (
            digest(originals / row["file"]) != row["source_sha256"]
            or digest(cad / (row["source_sha256"] + ".dxf")) != row["dxf_sha256"]
        ):
            raise ValueError("DWG或保留的DXF与回执不一致")
    for a in g["alignment"]:
        if not a["frames"]:
            continue
        source = a["source_sha256"]
        receipt = receipts[source]
        dxf = cad / (receipt["source_sha256"] + ".dxf")
        if digest(dxf) != source:
            raise ValueError("实际图纸与计划源文件不一致")
        doc = ezdxf.readfile(dxf)
        data = cad_read(doc)
        frames = {}
        frows = []
        for i, frame in enumerate(a["frames"]):
            if frame.get("method") != "measured_grid":
                continue
            ticks = frame["ticks"]
            if not all(q[k] in doc.entitydb for q in ticks for k in ("line", "label")):
                raise ValueError("标注不存在")
            view = frame["view"]
            frames.setdefault(view, []).append(frame)
            frows.append(
                dict(
                    i=i, view=view, ticks=ticks, axes=frame["axes"], unresolved=frame["unresolved"]
                )
            )
        tables = [t for t in g["tables"] if t["source_sha256"] == source]
        index = LayoutIndex(
            *[
                [v for v in data[k] if v["layout"] == "Model"]
                for k in ("curves", "leaders", "arrowheads")
            ]
        )
        labels = [
            dict(handle=t["handle"], text=t["text"], layout=t["layout"], links=index.trace(t))
            for t in data["texts"]
            if re.search("甲板.*边线|deck.*edge", t["text"], re.I)
        ]
        direct = {h for l in labels for lk in l["links"] for h in lk["target_instances"]}
        side_terms = [
            {"handle": t["handle"], "text": t["text"]}
            for t in data["texts"]
            if re.search(r"(左|右)舷|\bport\b|\bstarboard\b", t["text"], re.I)
        ]
        for table in tables:
            rows = physical_rows(table, doc.entitydb)
            from itertools import product

            distinct = []
            for i, combo in enumerate(product(*(frames.get(k, []) for k in ("XY", "XZ", "YZ")))):
                paths = {f["view"]: frame_curves(doc, f) for f in combo}
                signals = witnesses(rows, paths, 0.001)
                # Repeated frame fits from the same paper view are not independent drawings.
                if i == 0:
                    save(out / "primary-numerical-witnesses.json", signals)
                adequate = []
                for s in signals:
                    mm = s["view_matches"]
                    candidates = {
                        k: [
                            q
                            for q in mm[k]
                            if q["handle"] in direct
                            or (q.get("nonconstant_holdout_support") and q["crossings"] == 1)
                            or (k == "YZ" and q["at_endpoint"])
                        ]
                        for k in mm
                    }
                    adequate.append(
                        {
                            "station_m": s["target"]["station_m"],
                            "all_three_near_geometry": all(mm.values()),
                            "candidates": {
                                k: [q["handle"] for q in v] for k, v in candidates.items()
                            },
                            "direct_feature_targets": {
                                k: [q["handle"] for q in m if q["handle"] in direct]
                                for k, m in mm.items()
                            },
                        }
                    )
                distinct.append(
                    dict(
                        id=i, curve_counts={k: len(v) for k, v in paths.items()}, stations=adequate
                    )
                )
            results.append(
                dict(
                    source_sha256=source,
                    conversion=receipt,
                    dxf_document_unit_code=doc.header.get("$INSUNITS"),
                    actual_modelspace_types=dict(Counter(e.dxftype() for e in doc.modelspace())),
                    table_unit_status=table["unit_status"],
                    table_rows=rows,
                    frame_evidence=frows,
                    labelled_features=labels,
                    port_starboard_annotations=side_terms,
                    frame_combinations=distinct,
                )
            )
    save(
        out / "actual-survey.json",
        dict(
            plan_geometry_sha256=digest(raw), historical_registration_input=False, records=results
        ),
    )


