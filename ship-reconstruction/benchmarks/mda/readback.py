"""Fixture witness: read glTF chunks/accessors and CAD directly without the assembly library."""
import hashlib
import json
import struct
import sys
from pathlib import Path

import ezdxf
import numpy as np
from scipy.spatial import cKDTree


def load(path):
    raw=path.read_bytes()
    assert struct.unpack_from("<4sII",raw)==(b"glTF",2,len(raw))
    n,kind=struct.unpack_from("<I4s",raw,12)
    assert kind==b"JSON"
    doc=json.loads(raw[20:20+n])
    size,kind=struct.unpack_from("<I4s",raw,20+n)
    buf=raw[28+n:]
    assert kind==b"BIN\0" and len(buf)==size
    return doc,buf


def positions(doc,buf,node):
    primitive=doc["meshes"][node["mesh"]]["primitives"][0]
    accessor=doc["accessors"][primitive["attributes"]["POSITION"]]
    assert accessor["componentType"]==5126 and accessor["type"]=="VEC3"
    view=doc["bufferViews"][accessor["bufferView"]]
    offset=view.get("byteOffset",0)+accessor.get("byteOffset",0)
    return np.ndarray((accessor["count"],3),np.dtype("<f4"),buf,offset=offset,
                      strides=(view.get("byteStride",12),4)).astype(float)


def nodes(doc):
    visited={}
    def descend(i,parent,parent_matrix):
        n=doc["nodes"][i]
        assert not any(k in n for k in ("translation","rotation","scale")),"本夹具预期矩阵编码"
        m=parent_matrix@np.array(n.get("matrix",np.eye(4).flatten()),float).reshape(4,4).T
        assert n["name"] not in visited
        visited[n["name"]]=(parent,m,n)
        for child in n.get("children",[]):
            descend(child,n["name"],m)
    for i in doc["scenes"][doc.get("scene",0)]["nodes"]:
        descend(i,None,np.eye(4))
    return visited


def inspect(folder):
    out=folder/"out"
    req=json.loads((folder/"request.json").read_bytes())
    result=json.loads((out/"result.json").read_bytes())
    manifest=json.loads((out/"s6/manifest.json").read_bytes())
    assembly=result["assembly"]
    assert result["engineering_approved"] is False and result["formal_calculation_authorized"] is False
    report=dict(status=result["status"],assembly=assembly["status"],checks={},nodes={})
    if folder.name.startswith("C-"):
        assert result["status"]=="partial" and assembly["status"]=="blocked"
        assert not (out/"assembly-index.json").exists() and not (out/"mda/assembly.glb").exists()
        doc,_=load(out/"s6"/manifest["hull"]["asset"]["file"])
        assert doc["asset"]["extras"]["coordinates"]["reference_frame"]=="local_hull"
        assert (out/"s6/structure/DECK7.ply").exists()
        report["checks"]["local_only"]=True
        return report
    model=out/assembly["glb"]
    d,buf=load(model)
    graph=nodes(d)
    hashes=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
    assert hashes(model)==assembly["glb_sha256"]
    assert d["asset"]["extras"]["coordinates"]["reference_frame"]=="vessel"
    reg=json.loads((out/"mda/registration.json").read_bytes())
    assert reg["approval_sha256"]==req["review"]["approval_sha256"]==result["review_binding_sha256"]
    checked_sources={r["path"]:r["sha256"] for r in req["inputs"]["files"]}
    for source,digest in checked_sources.items():
        assert hashes(folder/"inputs"/source)==digest
        assert reg["registration"]["files"][source]["sha256"]==digest
    doc=ezdxf.readfile(folder/"inputs/hull.dxf")
    for ent in doc.modelspace().query("TEXT"):
        tokens=ent.dxf.text.split()
        if not tokens or tokens[0]!="EQUIPMENT":
            continue
        key=tokens[1]+"_joint"
        parent,m,node=graph[key]
        x,y,z=ent.dxf.insert
        expected=np.eye(4)
        expected[:3,3]=[x,z,-y]
        error=float(np.max(np.abs(m-expected)))
        assert parent=="Ship_Root" and error<1e-5
        report["nodes"][key]=dict(parent=parent,handle=ent.dxf.handle,max_matrix_error=error,
                                  world_matrix=m.tolist())
    parent,m,n=graph["structure_hull"]
    assert parent=="Ship_Root"
    vertices=positions(d,buf,n)@m[:3,:3].T+m[:3,3]
    world=vertices[:,[0,2,1]]*np.array([1,-1,1])
    # Independently known box from the sealed synthetic offset table: 12 x 5 x 3 m.
    bounds=np.array([world.min(0),world.max(0)])
    assert np.max(np.abs(bounds-[[0,-2.5,0],[12,2.5,3]]))<1e-5
    assert np.max(np.abs(m[:3,3]-[6,1.5,0]))<1e-5
    local_doc,local_buf=load(out/"s6"/manifest["hull"]["asset"]["file"])
    local_node=next(n for n in local_doc["nodes"] if "mesh" in n)
    local=positions(local_doc,local_buf,local_node)
    remapped=local+np.array([6,1.5,0])
    delta=max(cKDTree(remapped).query(vertices)[0].max(),cKDTree(vertices).query(remapped)[0].max())
    assert delta < 1e-5
    report["nodes"]["structure_hull"]=dict(parent=parent,bounds_vessel_m=bounds.tolist(),exchange_matrix=m.tolist(),max_set_error_m=float(delta))
    if folder.name=="positive-deck":
        parent,m,n=graph["structure_DECK7"]
        vertices=positions(d,buf,n)@m[:3,:3].T+m[:3,3]
        vessel=vertices[:,[0,2,1]]*np.array([1,-1,1])
        plan=ezdxf.readfile(folder/"inputs/plan.dxf").modelspace()
        contour=np.asarray(list(next(iter(plan.query("LWPOLYLINE"))).get_points("xy")))
        thickness=next(float(e.dxf.text.split("=")[1].split()[0]) for e in plan.query("TEXT") if e.dxf.text.startswith("THICKNESS="))
        expected=np.vstack([np.column_stack((contour,np.full(len(contour),height))) for height in (0,thickness)])
        error=max(cKDTree(expected).query(vessel)[0].max(),cKDTree(vessel).query(expected)[0].max())
        assert parent=="Ship_Root" and error<1e-5
        assert np.allclose(m[:3,:3],[[1,0,0],[0,0,1],[0,-1,0]])
        report["nodes"]["structure_DECK7"]=dict(parent=parent,world_matrix=m.tolist(),max_cad_error_m=float(error))
    else:
        assert result["status"]=="partial" and "structure_DECK7" not in graph
    index=json.loads((out/"assembly-index.json").read_bytes())
    assert {n["node"] for n in index["nodes"]}==set(report["nodes"])
    report.update(glb_sha256=hashes(model),approved_sources=checked_sources)
    report["checks"]={"hash_match":True,"local_hull_to_vessel":True,"unified_nodes_and_units":True}
    return report


if __name__=="__main__":
    root,dest=map(Path,sys.argv[1:])
    result={k:inspect(root/k) for k in ("C-shifted-three","D-common-three","positive-deck")}
    dest.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n")
