"""Hide the queried deck coordinates until projected curve candidates have been selected."""

import argparse
import json
from pathlib import Path

import ezdxf
import numpy as np

from survey import frame_curves, hits, save, digest


def project_without_target(rows, hidden, paths, ordinate, tolerance):
    target_station = hidden["station_m"]
    out = []
    for handle, (_, points) in paths.items():
        values = hits(target_station, points)
        if len(values) != 1:
            continue
        supported = []
        for row in rows:
            if row["station_m"] == target_station:
                continue
            expected = row[ordinate]["m"]
            v = hits(row["station_m"], points)
            if ordinate == "y":
                v = abs(v)
            if len(v) == 1 and abs(v[0] - expected) <= tolerance:
                supported.append(expected)
        if len(supported) >= 3 and np.ptp(supported) > 2 * tolerance:
            prediction = abs(values[0]) if ordinate == "y" else values[0]
            out.append(
                {"handle": handle, "predicted_m": float(prediction), "other_rows": len(supported)}
            )
    return out


def run(plan, survey, cad, evidence, out):
    g = json.loads((plan / "geometry.json").read_bytes())
    slots = json.loads(evidence.read_bytes())
    observations = json.loads(survey.read_bytes())["records"]
    if len(observations) != 1:
        raise ValueError("每次留出试验应选择一个原图")
    (rec,) = observations
    r = rec["conversion"]
    dx = cad / (r["source_sha256"] + ".dxf")
    if digest(dx) != rec["source_sha256"] or digest(dx) != r["dxf_sha256"]:
        raise ValueError("转换件指纹不符")
    doc = ezdxf.readfile(dx)
    planes = next(a["frames"] for a in g["alignment"] if a["source_sha256"] == digest(dx))
    family = {k: frame_curves(doc, planes[i]) for k, i in slots["selected_frame_ids"].items()}
    rows = rec["table_rows"]
    results = []
    for a in slots["anchors"]:
        row = next(v for v in rows if v["station_m"] == a["x"])
        preds = {
            v: project_without_target(rows, row, family[v], field, 0.001)
            for v, field in [("XY", "y"), ("XZ", "z")]
        }
        sections = []
        for c in g["curves"]:
            if (
                c["source_sha256"] != rec["source_sha256"]
                or c["kind"] != "section"
                or c["confidence"] != "cross_checked_candidate"
            ):
                continue
            matches = c.get("offset_matches", [])
            if not matches:
                continue
            m = matches[0]
            if (
                m["fixed_m"] != row["station_m"]
                or m["n"] != m["expected"]
                or m["n"] < 3
                or m["rms_m"] > 0.001
                or c["handle"] not in family["YZ"]
            ):
                continue
            points = family["YZ"][c["handle"]][1]
            endpoint = max([points[0], points[-1]], key=lambda p: p[1])
            sections.append(
                {
                    "handle": c["handle"],
                    "predicted_unsigned_y_m": abs(endpoint[0]),
                    "predicted_z_m": endpoint[1],
                    "other_ordinates": m["n"],
                }
            )
        # Target values become visible only for scoring, after all three candidate lists have been constructed.
        for v, field in [("XY", "y"), ("XZ", "z")]:
            for p in preds[v]:
                p["absolute_error_m"] = abs(p["predicted_m"] - row[field]["m"])
        for s in sections:
            s["endpoint_error_m"] = float(
                np.hypot(
                    s["predicted_unsigned_y_m"] - row["y"]["m"], s["predicted_z_m"] - row["z"]["m"]
                )
            )
        results.append(
            {
                "station_m": row["station_m"],
                "candidates": {**preds, "YZ": sections},
                "unique_three_projections": all(len(x) == 1 for x in [*preds.values(), sections]),
            }
        )
    save(
        out,
        {
            "scope": "Known candidate stations, both deck ordinates masked during per-view prediction. Not a blind-trial sample.",
            "measurements": results,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("plan", "survey", "cad", "evidence", "out"):
        parser.add_argument(name, type=Path)
    a = parser.parse_args()
    run(a.plan, a.survey, a.cad, a.evidence, a.out)
