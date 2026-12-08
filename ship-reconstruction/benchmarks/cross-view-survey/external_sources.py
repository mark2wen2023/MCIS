"""Inventory independent source evidence, printed coordinate roles and declared buttock–waterline ties."""

import argparse
import json
from pathlib import Path
import re
import ezdxf
from survey import cad_read, digest, save


def main(plan, cad, survey_file, out):
    geo = json.loads((plan / "geometry.json").read_bytes())
    receipts = json.loads((cad / "conversion.json").read_bytes())
    survey = json.loads(survey_file.read_bytes())["records"][0]
    specs = {
        "named_deck_edge": r"(主甲板边线|deckedge|maindeckedge)",
        "deck": r"(主甲板|main.?deck)",
        "station_or_frame": r"(站号|第?[0-9.]+站|\bsta\.?\s*\d|\bfr\.?\s*[0-9]|肋位|肋距)",
        "waterline": r"((?:\d+(?:\.\d+)?)wl|水线|waterline)",
        "side": r"(左舷|右舷|starboard|\bport\b)",
        "other_drawing_reference": r"(见型线图|详见型线图|见基本结构图|见总布置图|see.*(?:linesplan|drawing))",
    }
    reports = []
    named_cutting_planes = {}
    for item in receipts:
        source = item["dxf_sha256"]
        p = cad / (item["source_sha256"] + ".dxf")
        if digest(p) != item["dxf_sha256"]:
            raise ValueError("原图转换指纹不符")
        data = cad_read(ezdxf.readfile(p))
        obs = {key: [] for key in specs}
        for t in data["texts"]:
            txt = t["text"]
            normal = re.sub(r"\s+", "", txt).lower()
            for k, pattern in specs.items():
                if re.search(pattern, normal, re.I):
                    obs[k].append(
                        {
                            "layout": t["layout"],
                            "handle": t["handle"],
                            "instance": t["instance"],
                            "text": txt,
                        }
                    )
        inv = next(i for i in geo["inventory"] if i["source_sha256"] == source)
        alignment = next(a for a in geo["alignment"] if a["source_sha256"] == source)
        if source == survey["source_sha256"]:
            texts = {
                t["handle"]: re.sub(r"\s+", "", t["text"])
                for t in data["texts"]
                if t["layout"] == "Model"
            }
            for frame in alignment["frames"]:
                if frame["view"] != "YZ":
                    continue
                for tick in frame["ticks"]:
                    name = texts.get(tick["label"], "")
                    if re.fullmatch(r"\d+(?:\.\d+)?剖", name):
                        named_cutting_planes.setdefault(name, {}).setdefault(
                            tick["value_m"], set()
                        ).add(tick["label"])
        reports.append(
            {
                "source_sha256": item["source_sha256"],
                "dxf_sha256": digest(p),
                "text_instances": len(data["texts"]),
                "measured_frames": len(alignment["frames"]),
                "classes": inv["classes"],
                "physical_landmarks": inv["landmarks"],
                "observations": obs,
                "counts": {k: len(x) for k, x in obs.items()},
            }
        )
    table = next(t for t in geo["tables"] if t["source_sha256"] == survey["source_sha256"])
    numeric = [c for c in table["cells"] if c["station_m"] is not None and c["value_m"] is not None]
    breadths = [c for c in numeric if "半" in c["group"] and c["level_m"] is not None]
    pairs = []
    tested = 0
    for row in breadths:
        for ht in numeric:
            if row["station_m"] != ht["station_m"] or "高" not in ht["group"]:
                continue
            # Use the actual section grid label and its inferred metric coordinate.
            field = re.sub(r"\s+", "", ht["field_label"])
            buttock = re.fullmatch(r"(\d+(?:\.\d+)?)剖", field)
            if not buttock:
                continue
            matches = named_cutting_planes.get(field, {})
            if len(matches) != 1:
                continue
            transverse = next(iter(matches))
            tested += 1
            dy = abs(transverse - row["value_m"])
            dz = abs(row["level_m"] - ht["value_m"])
            if dy <= 0.001 and dz <= 0.001:
                pairs.append(
                    {
                        "station_m": row["station_m"],
                        "level_m": row["level_m"],
                        "transverse_m": transverse,
                        "breadth_handles": row["handles"],
                        "height_handles": ht["handles"],
                        "max_difference_m": max(dy, dz),
                    }
                )
    output = {
        "drawing_text_review": reports,
        "regular_waterline_rows_with_measurement": len(breadths),
        "same_station_numeric_named_buttock_comparisons": tested,
        "waterline_and_fixed_buttock_matches": pairs,
        "cutting_plane_evidence": {
            k: [
                {"metric_ordinate": v, "original_grid_labels": sorted(handles)}
                for v, handles in values.items()
            ]
            for k, values in named_cutting_planes.items()
        },
        "explicit_cross_file_links": sum(len(r["explicit_refs"]) for r in geo["relationships"]),
        "cross_file_certified_triplets": 0
        if not any(i["physical_landmarks"] for i in reports)
        and not any(r["explicit_refs"] for r in geo["relationships"])
        else None,
        "reason": "Cross-file title words or frame numbers are not landmark identities; a validated source-to-source station map, signed reference or named matching curve is required.",
    }
    save(out, output)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("plan", "cad", "survey", "out"):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    if args.out.exists():
        raise SystemExit("输出已存在")
    main(args.plan, args.cad, args.survey, args.out)
