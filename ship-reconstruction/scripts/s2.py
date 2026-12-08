#!/usr/bin/env python3
"""由离线 CAD 直接生成供后续曲面重建读取的几何观测。"""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import tempfile
import time

import ezdxf
import numpy as np
from jsonschema import Draft202012Validator

from cad_input import convert
from core.drawing_parser import fingerprint
from s2lib import alignment, cad, curves, tables, contract, corroboration, landmarks

TOOLS = {
    "drawing_inventory": "inventory",
    "offset_table_extract": "tables",
    "hull_curve_extract": "curves",
    "drawing_alignment": "alignment",
    "geometry_data_validate": "validation",
}


def one_value(items, kind):
    values = {v["value_m"] for v in items if v["kind"] == kind}
    return next(iter(values)) if len(values) == 1 else None


def table_unit(doc, table, dims):
    # Header insertion units alone cannot establish printed offset units.
    for c in table["cells"]:
        c["value_basis"] = "original_text" if c["value"] is not None else "unknown"
    half = [
        c
        for c in table["cells"]
        if re.search(r"半宽|halfbreadth", cad.norm(c["group"] or "")) and c["value"] is not None
    ]
    if table["unit_status"] != "unknown" or not half:
        return
    beam = one_value(dims, "beam")
    if beam is None or beam <= 0:
        return
    peak = max(c["value"] for c in half)
    possible = [
        u
        for u in ("mm", "m")
        if abs(2 * tables.metre(peak, u) - beam) <= max(0.001, abs(beam) * 1e-5)
    ]
    # The comparison applies to half-breadths. Height columns without their
    # own declaration retain a separately marked same-table hypothesis.
    if len(possible) != 1:
        return
    unit = possible[0]
    table["unit_candidate"] = {
        "unit": unit,
        "basis": "half_breadth_max_vs_declared_beam",
        "handles": [c["instances"] for c in half if c["value"] == peak],
        "dimensions": [d for d in dims if d["kind"] == "beam"],
    }
    for c in table["cells"]:
        if c in half or re.search(r"半宽|halfbreadth", cad.norm(c["group"] or "")):
            c.update(
                unit=unit,
                unit_basis="cross_checked_half_breadth",
                value_m=tables.metre(c["value"], unit),
                level_m=tables.axis_value(c["field_label"], "field", unit, None),
            )
        else:
            c["unit_candidate"] = unit


def unit_inference(table, dims, curve_rows):
    """图上没有写明单位时：表里数字的单位是从哪些证据对出来的、互相一致不一致；对不出来时缺的是什么。
    只写说明，不改 unit_status（那是图上写明的单位）和各格已经绑好的 value_m。写明了单位的表不记这一项。"""
    half = [c for c in table["cells"] if c["value"] is not None and re.search(r"半宽|halfbreadth", cad.norm(c["group"] or ""))]
    cand = table.get("unit_candidate")
    check = table.get("height_unit_check")
    beam = one_value(dims, "beam")
    located = sum(1 for c in curve_rows if c["kind"] == "section" and c["ship_coordinate_candidates"])
    missing = []
    if not cand:
        if not half:
            missing.append("表里没有归在“半宽”下的数字（跨格的表头没认出来，或者这张表不是型值表）")
        elif beam is None:
            missing.append("图上没有写船宽，半宽的单位没法从“半宽最大值×2 等于船宽”对出来")
        else:
            missing.append("半宽的最大值乘 2 与图上写的船宽对不上（毫米、米都不是）")
    if not check:
        if not located:
            missing.append("没有与型值表对上站号的剖面，高度的单位没法从剖面的上端点和船底去核")
        elif cand is None:
            missing.append("半宽的单位没定下来，高度的单位要等它定了才能核")
        else:
            missing.append("拿剖面的上端点、船底去核高度的单位时，三种单位里符合的不是一个（观测的站不足，或者互相矛盾）")
    a = dict(unit=cand["unit"], basis=cand["basis"]) if cand else None
    b = (dict(unit=check["unit"], basis="cross_checked_section_heights",
              median_abs_error_m={k: float(v) for k, v in check["median_abs_error_m"].items()}, observations=len(check["observations"]))
         if check else None)
    return dict(half_breadths=a, heights=b,
                agree=(a["unit"] == b["unit"]) if a and b else None, missing=missing,
                note="图上没有写明单位；这里的单位是从图上的数对出来的，两方面的证据一致时才算定下来")


def sheet_regions(data, record):
    # Closed borders can be four independent lines. Use coincident endpoints
    # and right angles; never infer an authoritative boundary from text boxes.
    by = defaultdict(list)
    for s in data["segments"]:
        a, b = (tuple(round(v, 4) for v in s[k][:2]) for k in ("a", "b"))
        if a != b:
            by[s["layout"], a].append((b, s["instance"]))
            by[s["layout"], b].append((a, s["instance"]))
    rectangles = defaultdict(list)
    seen = set()
    for (layout, a), neighbors in by.items():
        if len(neighbors) > 16:
            continue
        for i, (b, h) in enumerate(neighbors):
            u = np.subtract(b, a)
            l = np.linalg.norm(u)
            for c, k in neighbors[i + 1 :]:
                v = np.subtract(c, a)
                w = np.linalg.norm(v)
                if abs(u @ v) > 1e-6 * l * w:
                    continue
                expected = np.array(b) + v
                for d, h2 in by[layout, b]:
                    if max(abs(d - expected)) > 0.001:
                        continue
                    other = next((h3 for pt, h3 in by[layout, c] if pt == d), None)
                    signature = tuple(sorted([h, k, h2, other or ""]))
                    if not other or signature in seen:
                        continue
                    seen.add(signature)
                    rectangles[layout].append((np.array(a), u, v, l, w, signature))
    for item in record["regions"]:
        t = item["anchor"]
        loc = np.array(t["p"][:2])
        found = []
        for a, u, v, l, w, e in rectangles[item["layout"]]:
            if min(l, w) < 18 * t["height"]:
                continue
            p = loc - a
            if 0 <= p @ u <= l * l and 0 <= p @ v <= w * w:
                found.append(
                    (
                        l * w,
                        e,
                        [a.tolist(), (a + u).tolist(), (a + u + v).tolist(), (a + v).tolist()],
                    )
                )
        if found:
            _, e, poly = min(found, key=lambda x: x[0])
            item.update(
                border_handles=e, bounds_wcs=poly, bounds_status="enclosing_border_candidate"
            )
        else:
            item["bounds_status"] = "anchor_only"


def links(docs):
    result = []
    for i, a in enumerate(docs):
        for b in docs[i + 1 :]:
            if a["source_sha256"] == b["source_sha256"]:
                continue
            shared = [
                dict(kind=x["kind"], value_m=x["value_m"], handles=[x["handles"], y["handles"]])
                for x in a.get("dimensions", [])
                for y in b.get("dimensions", [])
                if x["kind"] == y["kind"] and abs(x["value_m"] - y["value_m"]) < 1e-7
            ]
            references = [
                (x, y)
                for x in a.get("document_ids", [])
                for y in b.get("document_ids", [])
                if x["id"] == y["id"] and "ref" in (x["role"], y["role"]) and x["role"] != y["role"]
            ]
            if shared or references:
                result.append(
                    dict(
                        sources=[a["source_sha256"], b["source_sha256"]],
                        shared_dimensions=shared,
                        explicit_refs=references,
                        status="referenced" if references else "candidate",
                    )
                )
    return result


def check(g):
    problems = []
    counts = Counter()
    schema_path = Path(__file__).resolve().parents[1] / "schemas" / ("geometry.schema.json" if g.get("schema_version")=="2.1" else "s2-geometry.schema.json")
    errors = list(Draft202012Validator(json.loads(schema_path.read_bytes())).iter_errors(g))
    if errors:
        return dict(
            valid=False,
            issues=[
                dict(code="schema", path=list(e.absolute_path), rule=e.validator) for e in errors
            ],
            engineering_approved=False,
            eligible_for_automatic_full_loft=False,
        )
    inventory = {r["source_sha256"]: r for r in g["inventory"]}
    for part in ("tables", "curves", "alignment"):
        if any(r["source_sha256"] not in inventory for r in g[part]):
            problems.append("unlinked_source")
    for t in g["tables"]:
        keys = set()
        for c in t["cells"]:
            counts[c["status"]] += 1
            if c["status"] in (
                "blank_unknown",
                "conflict",
                "merged_unknown",
                "non_numeric",
                "boundary_ambiguous",
            ) and (c["value"] is not None or c["value_m"] is not None):
                problems.append("unapproved_value")
            if not c["row_header"]["instance"] or not c["field_header"]["instance"]:
                problems.append("missing_cell_locator")
            if c["value"] is not None and (
                not c["raw_texts"]
                or not c["instances"]
                or len(c["raw_texts"]) != len(c["instances"])
                or any(
                    not re.fullmatch(tables.NUM, cad.norm(s)) or float(cad.norm(s)) != c["value"]
                    for s in c["raw_texts"]
                )
            ):
                problems.append("unsupported_numeric_value")
            if c["value_m"] is not None and (
                c.get("unit") not in ("mm", "cm", "m")
                or c["value"] is None
                or abs(tables.metre(c["value"], c["unit"]) - c["value_m"]) > 1e-10
            ):
                problems.append("incorrect_si_value")
            key = (c["row_header"]["instance"], c["field_header"]["instance"])
            if key in keys:
                problems.append("duplicate_cell_address")
            keys.add(key)
    for doc in g["alignment"]:
        for f in doc["frames"]:
            if f["status"] == "verified" and (
                not f.get("leave_one_out_errors_m") or max(f["leave_one_out_errors_m"]) > 1e-5
            ):
                problems.append("unverified_registration")
            if f["status"] == "verified":
                pairs = f.get("control_pairs", [])
                matrix = np.asarray(f.get("paper_to_ship_m"), dtype=float)
                if len(pairs) < 4 or matrix.shape != (3, 3) or not np.isfinite(matrix).all():
                    problems.append("invalid_control_evidence")
                    continue
                p = np.asarray([v["paper_wcs"][:2] for v in pairs])
                q = np.asarray([v["ship_m"] for v in pairs])
                if (
                    not np.isfinite(p).all()
                    or not np.isfinite(q).all()
                    or np.linalg.matrix_rank(p - p.mean(0)) != 2
                ):
                    problems.append("invalid_control_geometry")
                    continue
                errors = np.linalg.norm(
                    np.column_stack((p, np.ones(len(p)))) @ matrix.T - q, axis=1
                )
                if max(errors) > 1e-5:
                    problems.append("matrix_control_mismatch")
    # Derived admission and registration require all referenced source records.
    if g["schema_version"] == "2.1" and "unlinked_source" not in problems:
        expected_signs=landmarks.decisions(g)
        for curve in g["curves"]:
            if curve.get("registration_decision")!=expected_signs.get((curve["source_sha256"],curve["instance"])):
                problems.append("unsupported_signed_registration")
        for k,v in contract.fields(g).items():
            if g.get(k) != v:
                problems.append("derived_contract_mismatch_"+k)
    if any(
        g.get("validation", {}).get(k) is True
        for k in ("engineering_approved", "eligible_for_automatic_full_loft")
    ):
        problems.append("unsupported_authorization")
    return dict(
        valid=not problems,
        issues=sorted(set(problems)),
        cell_status_counts=dict(counts),
        engineering_approved=False,
        eligible_for_automatic_full_loft=False,
    )


def process(path, dest, oda, view_records=None):
    sources = (
        [path]
        if path.is_file()
        else sorted(
            p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in (".dwg", ".dxf")
        )
    )

    g = dict(schema_version="2.1", inventory=[], tables=[], curves=[], alignment=[], issues=[])
    with tempfile.TemporaryDirectory() as tmp:
        if not sources:
            g["issues"].append(dict(code="no_cad_sources"))
        for source in sources:
            if source.suffix.lower() not in (".dwg", ".dxf"):
                g["issues"].append(dict(file=source.name, code="unsupported_source_format"))
                continue
            sha = fingerprint(source)
            try:
                dx, adapter = convert(source, Path(tmp), oda)
                doc = ezdxf.readfile(dx)
                data = cad.read(doc)
                inv = cad.inventory(data)
                dims = alignment.dimensions(data["texts"])
                spacing = one_value(dims, "station_spacing")
                found = tables.extract(data, inv, spacing)
                for t in found:
                    table_unit(doc, t, dims)
                if found and "offset_table" not in inv["classes"]:
                    inv["classes"].append("offset_table")
                for t in found:
                    c = t["cells"][0]
                    inv["regions"].append(
                        dict(
                            kind="offset_table",
                            layout=t["layout"],
                            basis="grid_and_headers",
                            anchor=c["field_header"],
                            bounds_status="verified_cells",
                        )
                    )
                # Borders require located source text. A native table uses a cell address.
                regions = inv["regions"]
                inv["regions"] = [r for r in regions if "height" in r["anchor"]]
                sheet_regions(data, inv)
                inv["regions"] = regions
                refs = []
                for txt in data["texts"]:
                    m = re.fullmatch(
                        r"(drawing(?:id|no)|图号|ref|参见图|引用图)[:=：]([\w.-]+)", txt["n"]
                    )
                    if m:
                        refs.append(
                            dict(
                                role="ref" if m[1] in ("ref", "参见图", "引用图") else "id",
                                id=m[2],
                                handle=txt["instance"],
                            )
                        )
                inv.update(
                    source_sha256=sha,
                    file=source.name,
                    dxf_sha256=fingerprint(dx),
                    conversion=adapter,
                    dimensions=dims,
                    native_dimensions=data["dimensions"],
                    document_ids=refs,
                    registration_notes=contract.drawing_notes(data["texts"]),
                    landmarks=landmarks.collect(data["texts"]),
                    insertion_units_code=doc.units,
                )
                excluded = {
                    h
                    for t in found
                    for c in t["cells"]
                    for h in [
                        *c["instances"],
                        c["row_header"]["instance"],
                        c["field_header"]["instance"],
                    ]
                }
                frames = alignment.datum_controls(data)
                derived, axes = (
                    alignment.measured_frames(data, spacing, excluded)
                    if "lines" in inv["classes"] or found
                    else ([], [])
                )
                frames.extend(derived)
                if view_records is not None:
                    from s2lib.view_registration import inspect
                    view_records.append(inspect(data, inv, frames, axes))
                cr = curves.extract(data, inv, found, frames)
                warnings = []
                if not inv["classes"]:
                    warnings.append("drawing_class_unknown")
                if "offset_table" in inv["classes"] and not found:
                    warnings.append("table_title_without_extracted_cells")
                if any(
                    c["status"]
                    in ("conflict", "merged_unknown", "boundary_ambiguous", "non_numeric")
                    for t in found
                    for c in t["cells"]
                ):
                    warnings.append("table_ambiguities")
                if any(d["kind"] == "beam" for d in dims) and one_value(dims, "beam") is None:
                    warnings.append("multiple_beam_values_across_regions")
                if frames and not any(f["status"] == "verified" for f in frames):
                    warnings.append("candidate_alignment_only")
                inv["coverage_warnings"] = warnings
                curves.geometry_handoff(cr, frames, found)
                corroboration.side_profile_observations(cr,frames,found)
                corroboration.knuckle_observations(cr,frames,found)
                for t in found:
                    if t["unit_status"] == "unknown":
                        t["unit_inference"] = unit_inference(t, dims, cr)
                for record in cr:
                    record["parameter_source"] = "converted_dxf" if adapter else "source_dxf"
                if any(
                    c["value"] is not None and c["value_m"] is None
                    for t in found
                    for c in t["cells"]
                ):
                    warnings.append("printed_values_without_bound_unit")
                if fingerprint(source) != sha:
                    raise ValueError("输入在读取过程中改变")
                g["inventory"].append(inv)
                g["tables"].extend(dict(**t, source_sha256=sha) for t in found)
                g["curves"].extend(dict(**c, source_sha256=sha) for c in cr)
                g["alignment"].append(
                    dict(
                        source_sha256=sha,
                        frames=frames,
                        axis_candidates=axes,
                        status="verified"
                        if any(f["status"] == "verified" for f in frames)
                        else "candidate"
                        if frames
                        else "unknown",
                    )
                )
            except (
                ValueError,
                OSError,
                RuntimeError,
                KeyError,
                IndexError,
                AttributeError,
                ezdxf.DXFError,
            ) as exc:
                g["issues"].append(
                    dict(
                        file=source.name,
                        source_sha256=sha,
                        code=type(exc).__name__,
                        detail=str(exc),
                    )
                )
    g["relationships"] = links(g["inventory"])
    landmarks.decide(g)
    g.update(contract.fields(g))
    g["validation"] = {}
    g["validation"] = check(g)
    return g


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("tool", choices=["run", "view_candidates", *TOOLS])
    p.add_argument("input", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--oda")
    a = p.parse_args()
    src = a.input.resolve(strict=True)
    out = a.out.resolve()
    if out.exists() or (src.is_dir() and out.is_relative_to(src)):
        p.error("请使用输入目录之外的新目录")
    out.mkdir(parents=True)
    start = time.perf_counter()
    if a.tool == "geometry_data_validate" and src.suffix.lower() == ".json":
        try:
            data = json.loads(src.read_bytes())
            result = check(data)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
            result = {
                "valid": False,
                "issues": [{"code": "invalid_geometry_data", "detail": str(exc)}],
                "engineering_approved": False,
            }
        rc = 0 if result["valid"] else 4
    else:
        view_records = [] if a.tool == "view_candidates" else None
        g = process(src, out, a.oda, view_records)
        g["elapsed_s"] = time.perf_counter() - start
        if view_records is not None:
            from s2lib.view_registration import crosscheck
            result = dict(documents=view_records, issues=g["issues"], cross_checks=crosscheck(view_records),
                          provenance="automatic_cad_only", engineering_approved=False)
        else:
            result = g if a.tool == "run" else g[TOOLS[a.tool]]
        rc = 4 if g["issues"] or not g["validation"]["valid"] else 0
    file = out / ("geometry.json" if a.tool == "run" else a.tool + ".json")
    file.write_text(
        json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
    )
    print(
        json.dumps(
            dict(output=str(file), exit=rc, seconds=time.perf_counter() - start), ensure_ascii=False
        )
    )
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
