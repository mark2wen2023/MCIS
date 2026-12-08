"""针对真实冻结 CLI 的负向验收。仅在新目录内派生夹具。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone

import ezdxf
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mda"))
from readback import load, nodes, positions


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def put(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def read(path):
    return json.loads(path.read_bytes())


def drawing(folder, name, edit):
    path = folder / "inputs" / name
    doc = ezdxf.readfile(path)
    edit(doc)
    doc.saveas(path)


def controls(doc):
    return {e.dxf.text.split()[-1]: e for e in doc.modelspace().query("TEXT") if
            "COMMON DATUM " in e.dxf.text or "PIVOT REGISTER " in e.dxf.text}


def derive(folder, q, name):
    review = q["review"]
    datum_ref = next(r for r in review["evidence_refs"] if r["evidence_id"] == "datum-frame")
    desc = {}
    if name.startswith("R-"):
        view = next(v for v in review["views"] if v["file"] == "datum.dxf")
        m = np.eye(4)
        if name == "R-rigid":
            m[:2,:2] = [[0, -1], [1, 0]]
            m[:3,3] = [2, -3, 0.5]
        else:
            m[0,3] = 1e-12
        view["drawing_to_vessel_4x4"] = m.ravel().tolist()
        def move(doc):
            inv = np.linalg.inv(m)
            for e in controls(doc).values():
                e.dxf.insert = (inv @ [*e.dxf.insert, 1])[:3]
        drawing(folder, "datum.dxf", move)
        desc["source_to_vessel"] = m.tolist()
    elif name.startswith("N-"):
        def duplicate(doc):
            point = controls(doc)["4F"]
            xyz = list(point.dxf.insert)
            if name == "N-duplicate":
                xyz[2] += .1
            added = doc.modelspace().add_text(point.dxf.text,dxfattribs={"insert":xyz})
            datum_ref["handles"].append(added.dxf.handle)
            desc.update(key="4F", old=point.dxf.handle, added=added.dxf.handle, position=xyz)
        drawing(folder, "datum.dxf", duplicate)
    elif name.startswith("P-"):
        def mismatch(doc):
            pt = controls(doc)
            if name == "P-swapped":
                a,b=pt["4F"],pt["50"]
                a.dxf.text,b.dxf.text=b.dxf.text,a.dxf.text
                desc["swapped"] = [a.dxf.handle,b.dxf.handle]
            else:
                e=pt["51"]
                xyz=list(e.dxf.insert);xyz[0]+=0.01;e.dxf.insert=xyz
                desc.update(handle=e.dxf.handle,error_m=0.01)
        drawing(folder, "datum.dxf", mismatch)
    elif name=="U-header":
        drawing(folder,"datum.dxf",lambda doc:setattr(doc,"units",4))
        desc["header_change"]="米→毫米，图面声明与确认仍用米"
    elif name=="U-review":
        unit=next(u for u in review["unit_confirmations"] if u["file"]=="datum.dxf")
        unit.update(drawing_unit="mm",scale_to_m=.001)
        desc["review_change"]="确认改为毫米，转换系数同步改正，原图仍为米"
    elif name.startswith("G-"):
        # A very short transverse triangle base makes four matched anchors ill-conditioned.
        # Use all three source files so the affine mapping remains the identity.
        def points(delta):
            return np.array([[0.,0,0],[1,1.4,1],[1,-1.4,1],[1-delta,1.4,1]])
        def condition(delta):
            a=points(delta);s=np.linalg.svd(a-a.mean(0),compute_uv=False)
            return float(s[0]/s[-1])
        if name=="G-plane":
            delta=0.0
        else:
            target=1002 if name=="G-near" else 998
            lo,hi=.0001,.1
            for _ in range(70):
                mid=(lo+hi)/2
                if condition(mid)>target:lo=mid
                else:hi=mid
            delta=hi
        actual=points(delta);s=np.linalg.svd(actual-actual.mean(0),compute_uv=False)
        desc.update(points=actual.tolist(),singular_m=s.tolist(),rank=int(np.linalg.matrix_rank(actual-actual.mean(0))),
                    condition=condition(delta) if delta else None,identity_residual_m=0)
        for filename in ("hull.dxf","datum.dxf","pivot-register.dxf"):
            def thin(doc):
                e=doc.entitydb["51"] if filename=="hull.dxf" else controls(doc)["51"]
                e.dxf.insert=actual[3]
            drawing(folder,filename,thin)
    elif name.startswith("J-") and name!="J-control":
        def conflict(doc):
            message={"J-direct":"DO NOT INSTALL DECK7 IN VESSEL FRAME",
                     "J-english":"DECK7 SHALL NOT BE INSTALLED IN VESSEL FRAME",
                     "J-chinese":"禁止在船体坐标系中安装 DECK7",
                     "J-cited":"DO NOT INSTALL DECK7 IN VESSEL FRAME"}[name]
            e=doc.modelspace().add_text(message,dxfattribs={"insert":[20,40,0]})
            refs=next(r for r in review["evidence_refs"] if r["evidence_id"]=="survey-plan.dxf")
            if name=="J-cited": refs["handles"].append(e.dxf.handle)
            desc.update(original_install=[a.dxf.text for a in doc.modelspace().query("TEXT") if a.dxf.text.startswith("INSTALL ")],conflict=message,handle=e.dxf.handle,cited=name=="J-cited")
        drawing(folder,"plan.dxf",conflict)
    for item in q["inputs"]["files"]:
        item["sha256"]=digest(folder/"inputs"/item["path"])
    bundle=q["inputs"]["files"]
    hashes={v["path"]:v["sha256"] for v in bundle}
    for ref in review["evidence_refs"]:
        ref["source_sha256"]=hashes[ref["file"]]
    canonical=json.dumps(sorted(bundle,key=lambda item:item["path"]),separators=(",",":"),sort_keys=True).encode()
    review["bound_bundle_sha256"]=q["inputs"]["bundle_sha256"]=hashlib.sha256(canonical).hexdigest()
    return desc


def run_cmd(args,root,dst):
    stamp=datetime.now(timezone.utc).isoformat();start=time.monotonic()
    p=subprocess.run(args,cwd=root,capture_output=True,timeout=180,
                     env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1"})
    dst.with_suffix(".stdout").write_bytes(p.stdout)
    dst.with_suffix(".stderr").write_bytes(p.stderr)
    put(dst.with_suffix(".json"),dict(argv=args,cwd=str(root),started_at=stamp,
                                     seconds=time.monotonic()-start,exit_code=p.returncode))
    return p.returncode


def check(case,row,codes):
    name,group,_,expect,reason_pattern=row
    out=case/"out"
    r=read(out/"result.json")
    ass=r.get("assembly") or {}
    a=r.get("assets",[])
    report=r.get("diagnostic") or {}
    why=ass.get("reason") or report.get("message","")
    models={}
    for path in sorted(out.rglob("*.glb")):
        doc,_=load(path)
        graph=nodes(doc)
        models[path.relative_to(out).as_posix()] = dict(nodes=sorted(graph),sha256=digest(path),
              coordinates=doc["asset"].get("extras",{}).get("coordinates"))
    index=(out/"assembly-index.json").is_file()
    has_unified=any("structure_hull" in m["nodes"] for m in models.values())
    installed_deck=any("structure_DECK7" in m["nodes"] for m in models.values())
    pass_common=codes[2]==0 and r["engineering_approved"] is False and r["formal_calculation_authorized"] is False
    if expect=="local":
        ok=pass_common and codes[:2]==[0,10] and r["status"]=="partial" and ass.get("status")=="blocked" and not index and not has_unified and any((m["coordinates"] or {}).get("reference_frame")=="local_hull" for m in models.values())
    elif expect=="blocked":
        ok=pass_common and codes[:2]==[1,4] and r["status"]=="blocked" and not a and not models and r.get("s6_manifest") is None and not index
    else:
        ok=pass_common and codes[:2]==([0,0] if expect=="assembled_deck" else [0,10]) and ass.get("status")=="research_demo" and index and has_unified and (installed_deck==(expect=="assembled_deck"))
        if ok:
            model=out/ass["glb"];doc,b=load(model);g=nodes(doc)
            _,m,n=g["structure_hull"];p=positions(doc,b,n)@m[:3,:3].T+m[:3,3]
            v=p[:,[0,2,1]]*[1,-1,1]
            ok=bool(np.allclose([v.min(0),v.max(0)],[[0,-2.5,0],[12,2.5,3]],atol=1e-5,rtol=0)) and digest(model)==ass["glb_sha256"]
    if reason_pattern:
        ok=bool(ok and re.search(reason_pattern,why))
    return dict(case=name,group=group,expected=expect,passed=ok,exit_codes=codes,status=r["status"],
                assembly=ass.get("status"),reason=why,index=index,has_unified=has_unified,
                installed_deck=installed_deck,model_records=models,s6_invoked=r.get("s6_manifest") is not None,
                false_release=expect in {"local","blocked"} and (has_unified or ass.get("status")=="research_demo" or index),
                review_binding_sha256=r["review_binding_sha256"],formal_calculation_authorized=r["formal_calculation_authorized"])


def execute_case(row,sources,dest,skill):
    name,_,base,_,_=row; case=dest/name;case.mkdir()
    src=sources/base
    shutil.copytree(src/"inputs",case/"inputs")
    q=read(src/"submitted.json")
    change=derive(case,q,name)
    put(case/"derivation.json",dict(source=base,source_request_sha256=digest(src/"submitted.json"),
                                source_inputs={p.name:digest(p) for p in (src/"inputs").glob("*.dxf")},change=change))
    put(case/"before-seal.json",q)
    shutil.copyfile(case/"before-seal.json",case/"request.json")
    cli=[sys.executable,str(skill/"scripts/independent_cli.py")]
    codes=[]
    for cmd,tail in [("seal",["--request",str(case/"request.json")]),
                      ("run",["--request",str(case/"request.json"),"--out",str(case/"out")]),
                      ("verify",["--out",str(case/"out")])]:
        codes.append(run_cmd(cli+[cmd]+tail,skill,case/cmd))
    result=check(case,row,codes)
    put(case/"assessment.json",result)
    return result


def main():
    p=argparse.ArgumentParser()
    p.add_argument("sources",type=Path)
    p.add_argument("new_output",type=Path)
    p.add_argument("--jobs",type=int,default=3)
    args=p.parse_args()
    src=args.sources.resolve();out=args.new_output.resolve()
    out.mkdir(exist_ok=False)
    skill=HERE.parents[1]
    protocol=read(HERE/"protocol.json")
    shutil.copy2(HERE/"protocol.json",out/"frozen-protocol.json")
    results=[]
    with ThreadPoolExecutor(args.jobs) as ex:
        for result in ex.map(lambda row:execute_case(row,src,out,skill),protocol["cases"]):
            results.append(result)
    put(out/"results.json",dict(candidate=protocol["candidate"],protocol_sha256=digest(HERE/"protocol.json"),
                                results=results,false_releases=[r["case"] for r in results if r["false_release"]]))
    return 0 if all(r["passed"] for r in results) else 1

if __name__=="__main__":
    sys.exit(main())
