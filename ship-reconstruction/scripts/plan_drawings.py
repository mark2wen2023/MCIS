"""从只读原图提取区域、视图和配准证据，登记独立的建模准入结果。"""
import argparse
import hashlib
import json
from pathlib import Path

import s2
from s2lib import view_registration, orthographic_intake, projection_evidence


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    return {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def summarize_regions(documents):
    regions = []
    for document in documents:
        for layout in document["layouts"]:
            for region in layout["regions"]:
                regions.append(dict(
                    source_sha256=document["source_sha256"],
                    layout=layout["layout"], region_id=region["region_id"],
                    bounds=region["bounds"], coordinate_space=region["coordinate_space"],
                    discovery_state="located_in_drawing",
                    classification_state="candidate" if region["view_type_candidates"] else "unknown",
                    geometric_state=("corroborated_paper_projection"
                                     if "section_witnesses" in region.get("evidence", {}) else "unreviewed"),
                    coordinate_state="requires_separate_frame_evidence",
                    view_type_candidates=region["view_type_candidates"],
                    evidence_handles=region["handles"], shared_handles=region["shared_handles"],
                    unit_evidence=region["unit_evidence"],
                    coordinate_registration_candidates=region["coordinate_registration_candidates"],
                    ranked_registration_candidates=region["registration"]["ranked"],
                    unknown=region["uncertainty"], overlap_status=region["overlap_status"],
                ))
    return regions


def dimension_region_candidates(dim, regions, member_ids):
    if member_ids:
        return sorted(set(member_ids)), "original_instance_membership"
    if dim["dimension_kind"] not in {"rotated_linear", "aligned_linear"}:
        return [], "unscoped_dimension_type"
    endpoints = [dim["points"].get(k, {}).get("wcs") for k in ("defpoint2", "defpoint3")]
    if not all(endpoints):
        return [], "missing_dimension_endpoints"
    touched, contained = [], []
    for region in regions:
        if region["layout"] != dim["layout"]:
            continue
        xmin, ymin, xmax, ymax = region["bounds"]
        matches = [xmin <= p[0] <= xmax and ymin <= p[1] <= ymax for p in endpoints]
        if any(matches):
            touched.append(region["region_id"])
        if all(matches):
            contained.append(region["region_id"])
    if len(touched) == len(contained) == 1:
        return contained, "both_definition_endpoints_in_single_region"
    return touched, "shared_or_incomplete_endpoint_coverage" if touched else "outside_candidate_regions"


def drawing_controls(geometry, documents):
    """Link evidence to its original scope without giving it joint or assembly authority."""
    regions_by_source = {
        doc["source_sha256"]: [region for layout in doc["layouts"] for region in layout["regions"]]
        for doc in documents
    }
    alignments = {record["source_sha256"]: record for record in geometry["alignment"]}
    results = []
    for doc in geometry["inventory"]:
        source = doc["source_sha256"]
        frame = alignments.get(source, {})
        regions = regions_by_source.get(source, [])
        membership = {}
        for region in regions:
            for handle in region["handles"]:
                membership.setdefault((region["layout"], handle), []).append(region["region_id"])
        dimensions = []
        for dim in doc["native_dimensions"]:
            ids = membership.get((dim["layout"], dim["instance"]), [])
            owners, basis = dimension_region_candidates(dim, regions, ids)
            dimensions.append({
                key: dim[key] for key in ("handle", "instance", "layout", "dimension_kind", "unit_state", "measurement", "value_basis")
            } | {
                "region_candidates": owners,
                "scope": ("single_region" if len(owners) == 1 and basis in {
                    "original_instance_membership", "both_definition_endpoints_in_single_region"
                } else "shared_or_ambiguous" if owners else "unassigned"),
                "scope_basis": basis,
                "point_roles": sorted(dim["points"]),
                "geometry_reference": "geometry.json#/inventory",
                "geometric_control_approved": False,
            })
        results.append({
            "source_sha256": source, "alignment_state": frame.get("status", "unknown"),
            "frame_candidates": frame.get("frames", []), "axis_candidates": frame.get("axis_candidates", []),
            "drawing_header_unit_code": doc["insertion_units_code"],
            "dimension_entities": dimensions,
            "unit_conflict_regions": [r["region_id"] for r in regions if r["unit_evidence"]["state"] == "conflict"],
            "registration_approved_by_plan": False,
        })
    return results


def build_plan(source, out, oda=None):
    view_documents = []
    geometry = s2.process(source, out, oda, view_records=view_documents)
    # S2 can collect view evidence before finishing the original-file integrity check.
    # Keep only records belonging to the final verified inventory.
    completed = {doc["source_sha256"] for doc in geometry["inventory"]}
    view_documents = [doc for doc in view_documents if doc["source_sha256"] in completed]
    geometry_ref = write_json(out / "geometry.json", geometry)
    correspondences, additions = orthographic_intake.evaluate(
        source, geometry, view_documents, oda, projection_evidence.supplement
    )
    detail_ref = write_json(out / "view-evidence.json", {
        "documents": view_documents,
        "orthographic_correspondence": correspondences,
        "projection_evidence": additions,
        "drawing_controls": drawing_controls(geometry, view_documents),
        "cross_view_checks": view_registration.crosscheck(view_documents),
        "metric_authorization": False,
    })
    admission = geometry["modeling_admission"]
    valid = geometry["validation"]["valid"] and not geometry["issues"]
    return {
        "plan_version": "2",
        "cross_view_control_counts": {
            "named_candidates": len(correspondences["points"]),
            "verified_3d": sum(p["status"] == "verified_3d" for p in correspondences["points"]),
            "common_research_datums": sum(d["status"] == "verified_research_candidate" for d in correspondences["datums"]),
        },
        "phase": "evidence_review" if valid else "needs_evidence",
        "source_documents": [
            {key: doc[key] for key in ("file", "source_sha256", "dxf_sha256", "classes", "coverage_warnings")}
            for doc in geometry["inventory"]
        ],
        "geometry_file": geometry_ref["path"],
        "geometry_sha256": geometry_ref["sha256"],
        "view_evidence": detail_ref,
        "region_candidates": summarize_regions(view_documents),
        "modeling_admission": admission,
        "withheld_regions": admission["blocked_regions"],
        "s2_admission": admission["state"],
        "issues": geometry["issues"] + geometry["validation"]["issues"],
        "unresolved_conflicts": geometry["conflicts"],
        "uncertainties": geometry["uncertainties"],
        "engineering_approved": False,
        "next_action": "review_sources_units_axes_and_scopes" if valid else "resolve_intake_issues",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("drawings", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--oda")
    args = parser.parse_args()
    source = args.drawings.resolve(strict=True)
    out = args.out.resolve()
    if out.exists() or out.is_relative_to(source):
        parser.error("输出应为原图目录以外的新目录")
    out.mkdir(parents=True)
    plan = build_plan(source, out, args.oda)
    write_json(out / "plan.json", plan)
    print(json.dumps({"phase": plan["phase"], "documents": len(plan["source_documents"]),
                      "region_candidates": len(plan["region_candidates"]), "s2_admission": plan["s2_admission"],
                      "plan": str(out/"plan.json")},ensure_ascii=False))
    return 0 if plan["phase"] == "evidence_review" else 4


if __name__ == "__main__":
    raise SystemExit(main())
