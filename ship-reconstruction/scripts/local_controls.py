"""Derive an unsigned local research profile from fresh, uniquely corroborated sectional anchors."""

import argparse
from itertools import product
from pathlib import Path
import json
import re
import numpy as np
import ezdxf
from projection_survey import digest, save, hits, frame_curves, physical_rows, cad_read, witnesses


def matrix(frame, fixed):
    # The drawing lies in CAD Z=0. Its third CAD dimension contributes no claimed vessel measurement.
    axes = frame["axes"]
    scale = np.linalg.norm(list(axes.values())[0][:2])
    m = np.eye(4)
    for i, k in enumerate("XYZ"):
        m[i] = [*axes[k][:2], 0, axes[k][2]] if k in axes else [0, 0, scale, fixed]
    return m.tolist()


def select(doc, source, record, geometry):
    texts = {t["handle"]: t["text"] for t in cad_read(doc)["texts"] if t["layout"] == "Model"}
    candidates = record["frame_evidence"]

    def has_datum(c):
        return any(
            re.sub(r"\s+", "", texts.get(t["label"], "")).upper() in {"CL", "BL", "基线", "中心线"}
            for t in c["ticks"]
        )

    grouped = {v: [c for c in candidates if c["view"] == v] for v in ["XY", "XZ", "YZ"]}
    if any(not fs for fs in grouped.values()):
        raise ValueError("缺少可测量的正交视图")
    frames = {v: next((f for f in fs if has_datum(f)), None) for v, fs in grouped.items()}
    if any(f is None for f in frames.values()):
        raise ValueError("有视图缺少实测中心线或基线刻度")
    for v, fs in grouped.items():
        for f in fs:
            # Bound affine differences at all four corners of the original paper extent.
            orig = next(a for a in geometry["alignment"] if a["source_sha256"] == source)["frames"][
                f["i"]
            ]
            (x0, y0), (x1, y1) = orig["paper_bounds"]
            xy = np.array([[x0, y0, 1], [x0, y1, 1], [x1, y0, 1], [x1, y1, 1]])
            if (
                max(
                    np.linalg.norm(
                        xy
                        @ (
                            np.array([f["axes"][k] for k in v])
                            - np.array([frames[v]["axes"][k] for k in v])
                        ).T,
                        axis=1,
                    )
                )
                > 1e-6
            ):
                raise ValueError("同一视图存在相互冲突的度量解释")
    # The survey records the same deterministic XY,XZ,YZ Cartesian product.
    combo = list(product(*(grouped[v] for v in ("XY", "XZ", "YZ")))).index(
        tuple(frames[v] for v in ("XY", "XZ", "YZ"))
    )
    selected = record["frame_combinations"][combo]
    curves = {c["handle"]: c for c in geometry["curves"] if c["source_sha256"] == source}
    table = next(t for t in geometry["tables"] if t["source_sha256"] == source)
    rows = physical_rows(table, doc.entitydb)
    src_frames = next(a["frames"] for a in geometry["alignment"] if a["source_sha256"] == source)
    signals = witnesses(
        rows, {k: frame_curves(doc, src_frames[f["i"]]) for k, f in frames.items()}, 0.001
    )
    anchors = []
    for target, observations, signal in zip(rows, selected["stations"], signals):
        ids = observations["candidates"]
        if not all(ids[k] for k in ("XY", "XZ", "YZ")) or len(ids["XY"]) != 1 or len(ids["XZ"]) != 1:
            continue
        # Several body-plan curves can pass through the same deck-edge point (the sections of a
        # parallel middle body are identical). The section of this station is the one whose checked
        # offsets are this station's; it has to be exactly one curve.
        def qualifies(h):
            c = curves.get(h)
            if not c or c["kind"] != "section" or c["confidence"] != "cross_checked_candidate" or not c["offset_matches"]:
                return False
            m = c["offset_matches"][0]
            return m["fixed_m"] == target["station_m"] and m["n"] == m["expected"] and m["n"] >= 3 and m["rms_m"] <= 0.001
        chosen = [h for h in ids["YZ"] if qualifies(h)]
        same_point = [
            dict(handle=h, checked_station_m=(curves[h]["offset_matches"][0]["fixed_m"] if curves.get(h, {}).get("offset_matches") else None))
            for h in ids["YZ"] if h not in chosen
        ]
        if len(chosen) != 1:
            continue
        section = curves[chosen[0]]
        opts = section["offset_matches"]
        assoc = {}
        for role in ("y", "z"):
            cell = target[role]
            if not all(texts.get(h) == s for h, s in zip(cell["handles"], cell["raw"])):
                raise ValueError("原文与型值数字不一致")
            if texts[cell["header"]] != target["feature"] or texts[cell["row"]] != cell["station"]:
                raise ValueError("行列原文不一致")
            assoc[role] = cell
        anchors.append(
            {
                "id": target["feature"] + "@" + target["y"]["station"],
                "x": target["station_m"],
                "unsigned_y": target["y"]["m"],
                "z": target["z"]["m"],
                "typed_original_cells": assoc,
                "curve_handles": {v: ids[v][0] for v in ids},
                "section_other_ordinate_fit": opts[0],
                "all_view_witnesses": signal["view_matches"],
                "same_point_sections_not_used": same_point,
                "side_status": "unknown_physical_side",
            }
        )
    if len(anchors) < 3:
        raise ValueError("缺少有独立横剖测量支持的相邻物点")
    # Split at missing printed stations. Never cross an unsupported intervening station.
    by_x = {q["x"]: q for q in anchors}
    groups = [[]]
    all_stations = sorted({c["station_m"] for c in table["cells"] if c["station_m"] is not None})
    for station in all_stations:
        if station in by_x:
            groups[-1].append(by_x[station])
        elif groups[-1]:
            groups.append([])
    sourceframes = next(a["frames"] for a in geometry["alignment"] if a["source_sha256"] == source)
    xyframe = sourceframes[frames["XY"]["i"]]
    raw_xy = frame_curves(doc, xyframe)
    cells = {
        (s["station_m"], s["level_m"]): s
        for s in table["cells"]
        if s["level_m"] is not None
        and s["value_m"] is not None
        and s.get("station_m") is not None
        and "半" in s["group"]
    }
    regions = []
    evidence = []
    for seq, group in enumerate(groups):
        if len(group) < 3:
            continue
        levels = []
        for level in sorted({z for _, z in cells}):
            qualified = []
            for h, (typ, poly) in raw_xy.items():
                c = curves.get(h, {})
                matches = c.get("offset_matches", [])
                if (
                    c.get("kind") != "waterline"
                    or c["confidence"] != "cross_checked_candidate"
                    or not matches
                    or matches[0]["fixed_m"] != level
                    or matches[0]["n"] < 3
                    or matches[0]["rms_m"] > 0.001
                ):
                    continue
                rows_checked = []
                for a in group:
                    cell = cells.get((a["x"], level))
                    vv = hits(a["x"], poly)
                    if not cell or len(vv) != 1:
                        continue
                    err = abs(abs(vv[0]) - cell["value_m"])
                    if err <= 0.001:
                        rows_checked.append(
                            {
                                "station_m": a["x"],
                                "value_handles": cell["handles"],
                                "residual_m": err,
                            }
                        )
                if len(rows_checked) == len(group):
                    qualified.append((h, rows_checked))
            if len(qualified) == 1:
                levels.append((level, *qualified[0]))
        if len(levels) < 3:
            continue
        spec = []
        partition = []
        for i, (level, h, checked) in enumerate(levels):
            use = "holdout" if i % 2 == 1 and i != len(levels) - 1 else "constraint"
            spec.append(
                {
                    "source_sha256": source,
                    "handle": h,
                    "kind": "waterline",
                    "use": use,
                    "matrix": matrix(frames["XY"], level),
                    "source": "Original waterline–table intersections across all corroborated section anchors",
                    "fold_halfbreadth": True,
                }
            )
            partition.append({"level": level, "handle": h, "use": use, "retained_points": checked})
        # The full section curve at an interior station is withheld from fitting.
        for a in group[1:-1]:
            spec.append(
                {
                    "source_sha256": source,
                    "handle": a["curve_handles"]["YZ"],
                    "kind": "section",
                    "use": "holdout",
                    "matrix": matrix(frames["YZ"], a["x"]),
                    "source": "Deck endpoint and independent station offsets; measured section reserved",
                    "fold_halfbreadth": True,
                }
            )
        region = {
            "id": "unsigned" + str(seq + 1),
            "stations_m": [a["x"] for a in group],
            "curves": spec,
            "frame_evidence": "Raw same-station named deck offsets, three projected source curves and checked original plane ticks. Positive halfbreadth only; port/starboard and installation unknown.",
        }
        regions.append(region)
        evidence.append(
            {
                "region": region["id"],
                "stations": [a["id"] for a in group],
                "qualifying_levels": partition,
            }
        )
    return dict(regions=regions), dict(
        anchors=anchors,
        group_evidence=evidence,
        selected_frame_ids={v: f["i"] for v, f in frames.items()},
        same_view_frame_consistency_limit_m=1e-6,
        same_view_frame_consistency_meaning="门槛：同一视图里几种度量解释（坐标架）换算到图纸四角时允许的最大差别；不是量出来的对齐精度",
        cross_sheet_common_frame="未定：各图之间的共同基准待人工确认，这一项与上一行无关",
        qualification="unsigned_local_research_only",
        signed_vessel_registration=False,
        waterline_third_view_limitation="XZ grid crossing is not an independent physical hull landmark",
        independent_verification_scope="Curves held out from fitting; all local drawing evidence belongs to a known development ship",
    )


