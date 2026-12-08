"""Read back registered local patches and repeat their existing builder once at half station spacing."""
import argparse
from collections import Counter, defaultdict
from itertools import combinations
import json
from pathlib import Path
import sys

import ezdxf
import numpy as np
from shapely import Polygon, Point, STRtree, union_all
import trimesh

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from cad_input import fingerprint
from coordinate_contract import read_meta, convert
from curve_patch import deliver
from geometry import read_curves, quality
from reconstruct import save, write_asset


from holdout_quality import footprint, width, residuals, stats, score


def read(path):
    return json.loads(path.read_bytes())


def read_mesh(path):
    meta=read_meta(path)
    if meta.get("domain")!="open_unsigned_halfbreadth" or meta.get("mode")!="strict" or meta.get("formal_calculation_authorized") is not False:
        raise ValueError("不是经明确声明的严格局部半宽模型")
    co=meta["coordinates"]
    if co["reference_frame"]!="local_hull":raise ValueError("局部坐标声明缺失")
    m=trimesh.load_scene(path, process=False).to_geometry()
    m.vertices=convert(m.vertices, "gltf_y_up","local_hull",co)
    return m, co


def segment_distances(a, b):
    """Exact pairwise 3-D segment distance, including skew interior minima."""
    p,u=a[:,None,0],a[:,None,1]-a[:,None,0]
    q,v=b[None,:,0],b[None,:,1]-b[None,:,0]
    w=p-q
    dot=lambda x,y: np.einsum("...i,...i->...",x,y)
    aa,bb,cc=dot(u,u),dot(u,v),dot(v,v)
    if np.any(aa==0) or np.any(cc==0):raise ValueError("零长度边界")
    def point_segment(d,vec,norm2):
        return np.linalg.norm(d-np.clip(dot(d,vec)/norm2,0,1)[...,None]*vec,axis=-1)
    best=np.minimum.reduce([point_segment(w,v,cc),point_segment(w+u,v,cc),point_segment(-w,u,aa),point_segment(v-w,u,aa)])
    det=aa*cc-bb*bb
    valid=det>np.finfo(float).eps*aa*cc
    safe=np.where(valid,det,1.0)
    d,e=dot(u,w),dot(v,w)
    s,t=(bb*e-cc*d)/safe,(aa*e-bb*d)/safe
    inside=valid & (s>=0)&(s<=1)&(t>=0)&(t<=1)
    return np.minimum(best,np.where(inside,np.linalg.norm(w+s[...,None]*u-t[...,None]*v,axis=-1),np.inf))


def boundaries(m, faces):
    occurrences=defaultdict(list)
    for i, f in enumerate(m.faces):
        for start,end in zip(f,np.roll(f,-1)):
            occurrences[tuple(sorted([int(start),int(end)]))].append((int(start),int(end),i))
    edges=[rows[0] for rows in occurrences.values() if len(rows)==1]
    degree=Counter(v for a,b,_ in edges for v in (a,b))
    return np.asarray([m.vertices[[a,b]] for a,b,_ in edges]), [set(faces[i]["handles"]) for _,_,i in edges],dict(Counter(degree.values()))


def pair_summary(left,right,tolerance):
    a,ah,_,_, _,af=left; b,bh,_,_, _,bf=right
    edge_dist=segment_distances(a,b)
    forward=np.linalg.norm(a[:,None]-b[None,:],axis=3).max(axis=2)
    reverse=np.linalg.norm(a[:,None]-b[None,:,::-1],axis=3).max(axis=2)
    match=np.argwhere(np.minimum(forward,reverse)<=tolerance)
    shared=[{"a_edge":int(i),"b_edge":int(j),"opposite_direction":bool(reverse[i,j]<forward[i,j]),
             "shared_face_sources":sorted(ah[i]&bh[j])} for i,j in match]
    # Nonconforming tessellations can share physical segments even when endpoints differ.
    overlaps=[]
    for i,j in np.argwhere(edge_dist<=tolerance):
        start,end=a[i];axis=end-start;length=np.linalg.norm(axis);axis=axis/length
        delta=b[j]-start;proj=delta@axis
        cross=np.linalg.norm(delta-proj[:,None]*axis,axis=1)
        shared_length=min(length,max(proj))-max(0.,min(proj))
        if max(cross)<=tolerance and shared_length>tolerance:
            overlaps.append({"a_edge":int(i),"b_edge":int(j),"length_m":float(shared_length),
                             "same_endpoints":bool(min(forward[i,j],reverse[i,j])<=tolerance),
                             "shared_face_sources":sorted(ah[i]&bh[j])})
    nearest=np.unravel_index(edge_dist.argmin(),edge_dist.shape)
    return {"minimum_3d_edge_gap_m":float(edge_dist[nearest]),"closest_edges":[int(i) for i in nearest],
            "coincident_edge_pairs":shared,"coincident_edge_count":len(shared),
            "collinear_edge_intervals":overlaps,"overlap_xz_area_m2":float(af.intersection(bf).area),"footprint_gap_xz_m":float(af.distance(bf)),
            "physical_seam_approved":False}


def trial(originals,source_dir,out):
    out.mkdir(parents=True,exist_ok=False)
    report=read(source_dir/"patch-report.json")
    budget=report["vertex_budget_m"]
    reg=source_dir/"registration.json"
    if fingerprint(reg)!=report["profile_sha256"]: raise ValueError("配准指纹不符")
    profile=read(reg); by_region={s["id"]:s for s in profile["regions"]}
    docs={};entries=[]
    for source in report["sources"]:
        original=originals/source["file"]
        dxf=source_dir/"converted"/(source["sha256"]+".dxf")
        if fingerprint(original)!=source["sha256"] or fingerprint(dxf)!=source["dxf_sha256"]:
            raise ValueError("原始图或 DXF 指纹不符")
        docs[source["sha256"]]=ezdxf.readfile(dxf)
        entries.append({**source,"cad":docs[source["sha256"]]})
    candidate=out/"candidate";candidate.mkdir()
    regions=[]
    for region in profile["regions"]:
        if region["id"] not in report["assets"]:continue
        xs=region["stations_m"]
        regions.append({**region,"stations_m":sorted(xs+[(a+b)/2 for a,b in zip(xs,xs[1:])])})
    refined={**profile,"regions":regions}
    save(candidate/"registration.json",refined)
    alt={"assets":{},"vertex_budget_m":budget,"profile_sha256":fingerprint(candidate/"registration.json"),
         "engineering_approved":False,"mode":"strict"}
    deliver(entries,refined,candidate,alt,write_asset,save)
    save(candidate/"patch-report.json",alt)
    audit={};datasets={};selected_data={};comparisons={};holdout_rows=[]
    for region in report["regions"]:
        name=region["id"]
        if name not in report["assets"]:continue
        evfile=source_dir/region["evidence"]
        if fingerprint(evfile)!=region["evidence_sha256"]:raise ValueError("逐面证据指纹不符")
        e=read(evfile);asset=report["assets"][name];path=source_dir/asset["path"];m,co=read_mesh(path)
        if fingerprint(path)!=asset["sha256"] or e["asset"]!=asset["sha256"] or e["profile"]!=report["profile_sha256"]:
            raise ValueError("证据与模型或配准未绑定")
        conf=by_region[name]; curves=[];guides=set()
        for spec in conf["curves"]:
            src=spec["source_sha256"];c,=read_curves(docs[src],[spec]);c["handle"]=src+":"+spec["handle"];curves.append(c)
            if c["use"]=="constraint":guides.add(c["handle"])
        faces=e["faces"]
        if len(faces)!=len(m.faces) or any(not f["handles"] or not set(f["handles"])<=guides for f in faces):
            raise ValueError("面证据缺失或非拟合图元被误用")
        edges,refs,degree=boundaries(m,faces)
        polygons,tree,fp=footprint(m)
        datasets[name]=(edges,refs,m,polygons,tree,fp)
        selected_data[name]=datasets[name]
        before,ambig=residuals((m,tree),curves,budget)
        archived={(s["source"],s["sample"]):s["dy_m"] for s in e["holdout"]}
        errors=[abs(before[k]-v) for k,v in archived.items() if v is not None and before[k] is not None]
        audit[name]={"model_sha256":asset["sha256"],"face_evidence_sha256":region["evidence_sha256"],"frame":co,
                     "reviewed_frame_evidence":conf["frame_evidence"],"fit_handles":sorted(guides),
                     "verified_face_sources":len(faces),"bounds_m":m.bounds.tolist(),"boundary_edges":len(edges),
                     "boundary_vertex_degrees":degree,"boundary_length_m":float(np.linalg.norm(edges[:,1]-edges[:,0],axis=1).sum()),
                     "self_overlap_xz_m2":max(0.,float(sum(poly.area for poly in polygons)-fp.area)),
                     "quality":quality(m),"holdout_numeric_disagreement_m":max(errors,default=None),
                     "holdout_coverage_disagreement":sum((before.get(k) is None)!=(v is None) for k,v in archived.items()),
                     "ambiguous_holdout_points":ambig}
        if name not in alt["assets"]:
            comparisons[name]={"research_candidate_improvement":False,"blocked":True};continue
        other,_=read_mesh(candidate/alt["assets"][name]["path"])
        after,ambig2=residuals((other,footprint(other)[1]),curves,budget)
        comparisons[name]=score(before,after,budget)
        comparisons[name]["ambiguous_candidate_samples"]=ambig2
        if ambig or ambig2:comparisons[name]["research_candidate_improvement"]=False
        if comparisons[name]["research_candidate_improvement"]:
            cf=read(candidate/(name+"-evidence.json"))["faces"]
            if len(cf)!=len(other.faces) or any(not f["handles"] or not set(f["handles"])<=guides for f in cf):
                raise ValueError("细化片体的逐面证据不符")
            ee,rr,_=boundaries(other,cf)
            polys,index,poly=footprint(other)
            selected_data[name]=(ee,rr,other,polys,index,poly)
        for k,v in before.items():
            holdout_rows.append([name,*k,v,after[k]])
    pairs=[{"left":a,"right":b,**pair_summary(datasets[a],datasets[b],2*budget)} for a,b in combinations(datasets,2)]
    selected_pairs=[{"left":a,"right":b,**pair_summary(selected_data[a],selected_data[b],2*budget)} for a,b in combinations(datasets,2)]
    save(out/"selected-boundary-pairs.json",selected_pairs)
    inventory=[]
    for name,row in comparisons.items():
        use_trial=row["research_candidate_improvement"]
        location=(candidate if use_trial else source_dir)
        descriptor=alt if use_trial else report
        asset=descriptor["assets"][name]
        sidecar=location/(name+"-evidence.json")
        inventory.append({"region":name,"version":"midpoint-trial" if use_trial else "baseline",
                          "glb":str((location/asset["path"]).resolve()),"sha256":asset["sha256"],
                          "face_evidence":str(sidecar.resolve()),"face_evidence_sha256":fingerprint(sidecar),
                          "scope":"individual_open_unsigned_halfbreadth","engineering_approved":False})
    save(out/"research-selection.json",{"assembled":False,"comparison_only":True,"regions":inventory})
    save(out/"baseline-audit.json",audit)
    save(out/"boundary-pairs.json",pairs)
    save(out/"paired-holdouts.json",holdout_rows)
    save(out/"comparison.json",comparisons)
    save(out/"decision.json",{"input_profile":fingerprint(reg),"coordinate_budget_m":budget,
         "physical_seam_tolerance_m":None,"seam_approval":False,"formal_calculation_authorized":False,
         "exported_regions":list(audit),"previously_blocked":[r for r in report["regions"] if r["status"]=="blocked"],
         "candidate_eligible_for_review":[k for k,row in comparisons.items() if row["research_candidate_improvement"]]})

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--originals",required=True,type=Path);p.add_argument("--surfaces",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    a=p.parse_args();trial(a.originals,a.surfaces,a.out)
