"""原图尺度、肋位及投影的证据图；保存候选作用范围及未观测方向。"""
import argparse
from itertools import combinations
import json
from pathlib import Path
import numpy as np

from evidence_axes import chainage


def scope_rulers(records, evidence):
    out=[]
    for sheet in records:
        doc=next(d for d in evidence["documents"] if d["source_sha256"]==sheet["source"])
        regions={r["region_id"]:r for l in doc["layouts"] for r in l["regions"]}
        for bar in sheet["graphic_scales"]:
            for r in regions.values():
                e=r.get("evidence",{})
                if not e.get("section_witnesses") or r["view_type_candidates"][0]["view"]!="XY":
                    continue
                x0,y0,x1,y1=r["bounds"]
                spans=np.array([x1-x0,y1-y0])*bar["scale_m_per_unit"]
                comparisons=[]
                for m in sheet["printed_size_pairs"]:
                    expected=np.asarray(m["measure"]["values_m"])
                    comparisons.append(dict(label=m["note"]["handle"],printed_m=expected.tolist(),
                            projected_extent_m=spans.tolist(),delta_m=(spans-expected).tolist(),
                            scope="same_sheet_without_attachment"))
                out.append(dict(source=sheet["source"],ruler=bar,plan_region=r["region_id"],
                         profile_region=e["profile_region_id"],size_checks=comparisons,
                         station_candidates=[dict(paper_x=s["x"],relative_x_m=(s["x"]-x0)*bar["scale_m_per_unit"],
                           half_width_m=s["half_width"]*bar["scale_m_per_unit"],section=s["section_endpoints"],
                           profile_handles=s["profile_handles"],plan_handles=s["plan_handles"]) for s in e["section_witnesses"]],
                         qualified=False,unknown=["scale_bar_scope_to_target_views","independent_transverse_scale",
                                                 "physical_origin","positive_vessel_directions"]))
    return out


def frame_graph(records,geo,external):
    sheets={v["source_sha256"]:v for v in geo["alignment"]}
    texts={v["dxf_sha256"]:v for v in external["drawing_text_review"]}
    nodes=[]
    for sheet in records:
        for law in sheet["rules"]:
            for axis in law["axes"]:
                node=dict(original=sheet["original"],dxf=sheet["source"],law=law["law"],refs=law["references"],
                          scope=axis["tick_row_y"],marks=axis["marks"],gain=axis["paper_units_per_m"],
                          origin=axis["origin_x"],holdout_max_m=axis["holdout_max_m"],station_plane_checks=[])
                for f in sheets[sheet["source"]]["frames"]:
                    if "X" not in f["axes"]:
                        continue
                    v=np.asarray(f["axes"]["X"]);errors=[]
                    for mark in axis["marks"]:
                        x_ref=chainage(mark["frame"],law["law"])
                        errors.append(float(v @ [mark["x"],axis["tick_row_y"],1]-x_ref))
                    node["station_plane_checks"].append(dict(view=f["view"],axis=v.tolist(),tick_sources=f["ticks"],
                                                             max_difference_m=max(map(abs,errors))))
                nodes.append(node)
    links=[]
    for a,b in combinations(nodes,2):
        if a["original"]==b["original"] or a["law"]!=b["law"]:
            continue
        ma={s["frame"]:s for s in a["marks"]}; mb={s["frame"]:s for s in b["marks"]}
        common=sorted(ma.keys() & mb.keys())
        if len(common)<4:
            continue
        # 观测方程只有纵向分量。即使固定旋转，横/高两个平移仍不可观测。
        J=np.tile([1.,0.,0.],(len(common),1))
        rank=int(np.linalg.matrix_rank(J))
        links.append(dict(first=[a["dxf"],a["scope"]],second=[b["dxf"],b["scope"]],
                          frame_numbers=common,scalar_pairs=[dict(frame=k,first=ma[k],second=mb[k]) for k in common],
                          max_longitudinal_delta_m=max(abs((ma[k]["x"]-a["origin"])/a["gain"]-
                               (mb[k]["x"]-b["origin"])/b["gain"]) for k in common),
                          translation_rank_with_fixed_rotation=rank,null_directions=["Y","Z"],
                          side_identified=False,physical_landmark_identified=False,revision_agreement="unknown"))
    return dict(nodes=nodes,links=links,sheets=[dict(original=s["original"],dxf=s["source"],datum_labels=s["datum_labels"],
                   revision_notes=s["revision_notes"],named_features=texts[s["source"]]["observations"]) for s in records],
                qualification="numbered_longitudinal_grids_only",signed_3d_points=0,authorized_common_datums=0,
                required=["scope revision and drawing zone","locate same physical feature at known frame",
                          "bind intersecting BL/CL lines to projections and observe out-of-plane coordinate",
                          "asymmetric port/starboard mark on corresponding geometry"])


def transfer_longitudes(graph, geometry, evidence):
    """只转移已观测的 X 分量，保留其他视图的层别及左右解。"""
    results=[]
    for a in graph["nodes"]:
        checks=a["station_plane_checks"]
        if not checks or any(c["max_difference_m"]>.001 for c in checks):
            continue
        cells={h for table in geometry["tables"] if table["source_sha256"]==a["dxf"]
               for c in table["cells"] for h in c["handles"]}
        for anchor in evidence["anchors"]:
            refs=anchor["typed_original_cells"]
            if not all(refs[k]["handles"] and set(refs[k]["handles"])<=cells for k in ("y","z")):
                continue
            for b in graph["nodes"]:
                if b["original"]==a["original"] or b["law"]!=a["law"]:
                    continue
                ordered=sorted(b["marks"],key=lambda m:m["frame"])
                for left,right in zip(ordered,ordered[1:]):
                    l,r=(chainage(v["frame"],b["law"]) for v in (left,right))
                    x=anchor["x"]
                    if l<=x<r:
                        results.append(dict(anchor=anchor["id"],input_dxf=a["dxf"],cell_evidence=refs,
                          target_dxf=b["dxf"],target_tick_row=b["scope"],bracketing_ticks=[left,right],
                          x_from_frame_zero_m=x,predicted_paper_x=b["origin"]+b["gain"]*x,
                          target_geometry_handle=None,target_y_m=None,target_z_m=None,status="longitudinal_search_locus"))
                        break
    return results


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("kind",choices=["ruler","frames"])
    for k in ("axes","context","out"):p.add_argument(k,type=Path)
    p.add_argument("--external",type=Path)
    p.add_argument("--anchors",type=Path)
    a=p.parse_args()
    data=json.loads(a.axes.read_bytes()); context=json.loads(a.context.read_bytes())
    result=scope_rulers(data,context) if a.kind=="ruler" else frame_graph(data,context,json.loads(a.external.read_bytes()))
    if a.kind=="frames" and a.anchors:
        result["longitudinal_search_loci"]=transfer_longitudes(result,context,json.loads(a.anchors.read_bytes()))
    a.out.write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
