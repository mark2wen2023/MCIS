"""Execute the seven frozen originals. No ground truth is available to the profile builder or production CLI."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import time

import ezdxf
import numpy as np

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+"\n")


def call(root, name, cmd, valid):
    t=time.monotonic()
    p=subprocess.run(cmd,capture_output=True,env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1","PYTHONNOUSERSITE":"1"})
    (root/(name+".stdout")).write_bytes(p.stdout)
    (root/(name+".stderr")).write_bytes(p.stderr)
    save(root/(name+".execution.json"),dict(argv=list(map(str,cmd)),exit=p.returncode,seconds=time.monotonic()-t))
    if p.returncode not in valid:
        raise ValueError(f"{name} failed, exit={p.returncode}")


def profile_from_observations(source,evidence,output):
    """Test adapter: two explicitly designated plan-view lines. No reference geometry or expected coordinates."""
    doc=json.loads(evidence.read_bytes())["orthographic_correspondence"]
    eligible=[d for d in doc["datums"] if d["status"]=="verified_research_candidate"]
    if len(eligible)!=1 or doc["conflicts"] or doc["engineering_approved"] or doc["assembly_authorized"]:
        return None
    (plan,)=[v for v in eligible[0]["views"] if v["axes"]==["X","Y"]]
    (file,)=[f for f in source.glob("*.dxf") if sha(f)==plan["source_sha256"]]
    transform=np.asarray(plan["paper_to_axes_m"])
    cad=ezdxf.readfile(file)
    curves=[];end_x=[];links=[]
    valid={}
    for p in doc["points"]:
        if p["status"]!="verified_3d":continue
        (obs,)=[r for r in p["observations"] if r["source_sha256"]==plan["source_sha256"]]
        native=cad.entitydb[obs["point_handle"]]
        if native.dxftype()!="POINT":raise ValueError("expected native plan POINT")
        valid[tuple(native.dxf.location.xy)]=(p["id"],p["xyz_m"],obs["point_handle"])
    for line in cad.modelspace().query("LINE"):
        a,b=(valid.get(tuple(coord.xy)) for coord in (line.dxf.start,line.dxf.end))
        if a is None or b is None or abs(a[1][2]-b[1][2])>1e-7:continue
        # The two waterline endpoint elevations come independently from the other two DXFs.
        matrix=np.zeros((4,4));matrix[:2,:2]=transform[:,:2];matrix[:2,3]=transform[:,2]
        matrix[2,2]=np.linalg.norm(transform[0,:2]);matrix[2,3]=a[1][2];matrix[3,3]=1.
        curves.append(dict(source_sha256=sha(file),handle=line.dxf.handle,kind="waterline",use="constraint",
            source=f"{evidence.name}#{a[0]},{b[0]}",matrix=matrix.tolist()))
        end_x.append(sorted([a[1][0],b[1][0]]))
        links.append(dict(line=line.dxf.handle,endpoints=[a,b],evidence_sha256=sha(evidence),source_sha256=sha(file)))
    if len(curves)!=2 or not np.allclose(end_x[0],end_x[1],atol=1e-7,rtol=0):
        return None
    product=dict(regions=[dict(id="bounded",frame_evidence="Three redundant orthographic projections "+sha(evidence),
                              curves=curves,stations_m=end_x[0])])
    save(output/"curve-profile.json",product);save(output/"line-to-evidence.json",links)
    return output/"curve-profile.json"


def read_mesh(file):
    b=file.read_bytes();magic,ver,size=struct.unpack_from("<4sII",b)
    assert magic==b"glTF" and ver==2 and size==len(b)
    n,t=struct.unpack_from("<II",b,12);assert t==0x4E4F534A
    gltf=json.loads(b[20:20+n])
    length,typ=struct.unpack_from("<II",b,20+n);assert typ==0x004e4942
    data=memoryview(b)[28+n:28+n+length]; node_transforms=("matrix","rotation","scale","translation")
    assert all(not any(k in node for k in node_transforms) for node in gltf["nodes"])
    def values(i,components):
        a=gltf["accessors"][i];v=gltf["bufferViews"][a["bufferView"]]
        dt=np.dtype({5126:"<f4",5125:"<u4",5123:"<u2",5121:"u1"}[a["componentType"]]);sz=dt.itemsize
        return np.ndarray((a["count"],components),dtype=dt,buffer=data,offset=v.get("byteOffset",0)+a.get("byteOffset",0),
                          strides=(v.get("byteStride",components*sz),sz)).copy()
    (mesh,)=gltf["meshes"];(prim,)=mesh["primitives"]
    a=values(prim["attributes"]["POSITION"],3).astype(float)
    # ISO glTF, metres Y-up. Frozen exporter fixes X to bow and +Z to starboard.
    verts=a[:,[0,2,1]].copy();verts[:,1]*=-1
    extra=gltf["asset"]["extras"]; coords=extra["coordinates"]
    assert coords["unit"]=="m" and coords["reference_frame"]=="local_hull" and not extra["engineering_approved"]
    assert np.allclose(coords["origin_in_reference_m"],[0.,0.,0.])
    return verts,values(prim["indices"],1).reshape(-1,3),extra


def holdout_dist(point,triangles):
    distances=[]
    for a,b,c in triangles:
        basis=np.array([b-a,c-a]).T
        uv,_,rank,_=np.linalg.lstsq(basis,point-a,rcond=None)
        if rank!=2:continue
        if min(uv)>=-1e-10 and sum(uv)<=1+1e-10:distances.append(np.linalg.norm(point-a-basis@uv))
        for x,y in ((a,b),(b,c),(c,a)):
            t=np.clip(np.dot(point-x,y-x)/np.dot(y-x,y-x),0,1)
            distances.append(np.linalg.norm(point-x-t*(y-x)))
    return float(min(distances))


def score(name,out,positive,protocol):
    # Ground truth opened after CAD parsing, profile creation and S6 have finished.
    truth=json.loads((HERE/"truth"/(name+".json")).read_text())
    ev=json.loads((out/"plan/view-evidence.json").read_bytes())["orthographic_correspondence"]
    datum=[d for d in ev["datums"] if d["status"]=="verified_research_candidate"]
    points={p["id"]:p for p in ev["points"] if p["status"]=="verified_3d"}
    r={"verified_datum":bool(datum),"verified_points":sorted(points),"notes":ev["conflicts"],"models":[]}
    view_probes=[]
    for d in datum:
        for view in d["views"]:
            (paper,)=[v for v in truth["papers"].values() if v["sha256"]==view["source_sha256"]]
            reference=np.array([[.37,-.83,.97],[4.3,2.6,.75]])
            axes=["XYZ".index(k) for k in paper["axes"]]
            raw=reference[:,axes]*np.array(paper["signs"])*1000+paper["origin_paper_mm"]
            recovered=np.column_stack((raw,np.ones(len(raw))))@np.asarray(view["paper_to_axes_m"]).T
            view_probes.append({"source_sha256":view["source_sha256"],"axes":paper["axes"],
                                "diagnostic_holdout_errors_m":np.linalg.norm(recovered-reference[:,axes],axis=1).tolist()})
    r["view_probe_errors"]=view_probes
    errors=[];mismatches=[]
    custody=json.loads((HERE/"custody"/(name+".json")).read_text())
    for key,p in points.items():
        errors.append(float(np.linalg.norm(np.asarray(p["xyz_m"])-truth["vessel_m"][key])))
        for obs in p["observations"]:
            (sheet,)=[n for n,v in truth["papers"].items() if v["sha256"]==obs["source_sha256"]]
            refs=custody[sheet]["links"][key]
            if (obs["point_handle"],obs["leader_handle"],obs["label_handle"])!=(refs["point"],refs["leader"],refs["text"]):
                mismatches.append([sheet,key])
    r.update(max_control_error_m=max(errors,default=None),unmatched_source_handles=mismatches,positive_expected=positive)
    glbs=list((out/"s6").rglob("*.glb"))
    if positive:
        assert len(points)==6 and len(datum)==1 and not mismatches and max(errors)<protocol["point_error_max_m"],r
        manifest=json.loads((out/"s6/manifest.json").read_bytes())
        assert manifest["hull"]["status"]=="partial" and manifest["hull"]["whole_hull"]["status"]=="blocked"
        (patch,)=manifest["hull"]["patches"];mesh=out/"s6"/patch["file"];assert sha(mesh)==patch["sha256"] and len(glbs)==1
        verts,faces,extra=read_mesh(mesh);assert len(verts)==4 and len(faces)==2
        values=[holdout_dist(np.array(point),verts[faces]) for point in truth["independent_holdout_surface_m"]]
        assert max(values)<=protocol["surface_holdout_max_m"],values
        expected_edges=[truth["vessel_m"][k] for k in ("P1","P2","P3","P4")]
        match=[int(np.argmin(np.linalg.norm(verts-v,axis=1))) for v in expected_edges]
        residuals=np.linalg.norm(verts[match]-expected_edges,axis=1)
        assert len(set(match))==4 and max(residuals)<protocol["surface_holdout_max_m"]
        r.update(models=[{"path":str(mesh.relative_to(out)),"sha256":sha(mesh),"frame":extra["coordinates"],
                          "vertices_m_in_P1_P2_P3_P4_order":verts[match].tolist(),"faces":faces.tolist()}],
                 holdout_distances_m=values,holdout_max_m=max(values),holdout_rmse_m=float(np.sqrt(np.mean(np.square(values)))))
    else:
        assert not datum and not glbs,r
        if name in ("inconsistent","missing_leader"):assert "P4" not in points
        if name=="two_views":assert not points
    return r


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",required=True,type=Path);args=parser.parse_args()
    out=args.out.absolute();out.mkdir(parents=True,exist_ok=False)
    for line in (HERE/"FROZEN.sha256").read_text().splitlines():
        h,rel=line.split("  ",1)
        if h!=sha(HERE/rel):raise ValueError("Frozen fixture has changed: "+rel)
    protocol=json.loads((HERE/"protocol.json").read_bytes())
    scores={}
    for name in protocol["expected"]:
        loc=out/name;loc.mkdir();src=HERE/"sources"/name
        try:
            call(loc,"plan",[sys.executable,ROOT/"scripts/plan_drawings.py",src,"--out",loc/"plan"],{0,4})
            profile=profile_from_observations(src,loc/"plan/view-evidence.json",loc)
            if profile:
                call(loc,"s6",[sys.executable,ROOT/"scripts/s6.py",src,"--out",loc/"s6","--mode","strict","--curve-profile",profile],{0})
                call(loc,"verify",[sys.executable,ROOT/"scripts/s6.py","--verify","--out",loc/"s6"],{0})
            scores[name]=score(name,loc,name in ("positive","raise_upper","mirror_declared"),protocol)
            scores[name]["pass"]=True
        except Exception as exc:
            import traceback
            (loc/"failure.txt").write_text(traceback.format_exc())
            scores[name]={"pass":False,"detail":f"{type(exc).__name__}: {exc}"}
        save(out/"results.json",scores)
    if scores["positive"]["pass"] and scores["raise_upper"]["pass"]:
        a,b=(np.array(scores[k]["models"][0]["vertices_m_in_P1_P2_P3_P4_order"]) for k in ("positive","raise_upper"))
        delta=b-a
        check={"delta_xyz_m":delta.tolist(),"identical_source_plan":sha(HERE/"sources/positive/A.dxf")==sha(HERE/"sources/raise_upper/A.dxf"),
               "lower_nodes_stationary":bool(np.max(np.abs(delta[[0,2]]))<protocol["counterfactual_lower_displacement_max_m"]),
               "upper_nodes_expected":bool(np.max(np.abs(delta[[1,3]]-[0,0,protocol["counterfactual_delta_upper_m"]]))<protocol["counterfactual_upper_z_error_max_m"])}
        check["pass"]=all(check[k] for k in ("identical_source_plan","lower_nodes_stationary","upper_nodes_expected"))
        scores["counterfactual"]=check
    save(out/"results.json",scores)
    return int(not all(r["pass"] for r in scores.values()) or "counterfactual" not in scores)


if __name__=="__main__":
    raise SystemExit(main())
