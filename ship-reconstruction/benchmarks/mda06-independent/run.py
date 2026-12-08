"""Freeze inputs, then exercise a separately supplied Skill CLI. Never import production code."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

import ezdxf
import numpy as np
import trimesh

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("historical_test", HERE.parent / "mda06" / "run.py")
historical = importlib.util.module_from_spec(spec)
spec.loader.exec_module(historical)
read, save, sha = historical.read, historical.put, historical.digest


def prepare(first, folder):
    folder.mkdir(parents=True, exist_ok=False)
    protocol = read(HERE / "protocol.json")
    for group in ["semantic", "historical"]:
        (folder / group).mkdir()
    for test in protocol["cases"]:
        target = folder / "semantic" / test["id"]
        target.mkdir()
        if test["id"] in ["CN", "EN"]:
            language = {"CN":"chinese", "EN":"english"}[test["id"]]
            source = HERE / f"J-{language}-input-only.zip"
            with ZipFile(source) as archive:
                for filename in ["request.json", *["inputs/"+f.name for f in (first/"J-control/inputs").glob("*.dxf")]]:
                    path = target / filename
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(archive.read(filename))
            save(target/"derivation.json", {"archived_original":source.name, "sha256":sha(source)})
            continue
        shutil.copytree(first/"J-control/inputs",target/"inputs")
        request = read(first/"J-control/request.json")
        changes = []
        for note in test["notes"]:
            path = target/"inputs"/(note["file"]+".dxf")
            doc = ezdxf.readfile(path)
            model = doc.modelspace()
            kind, text = note["entity"], note["text"]
            xyz = (19,41,0)
            if kind == "TEXT":
                entity = model.add_text(text,dxfattribs={"insert":xyz})
            elif kind == "MTEXT":
                entity = model.add_mtext(text,dxfattribs={"insert":xyz})
            else:
                block = doc.blocks.new("REVIEW_BLOCK")
                insert = model.add_blockref(block.name,xyz)
                entity = (block.add_text(text) if kind == "INSERT_TEXT"
                          else insert.add_attrib("NOTE",text,xyz))
            changes.append({**note,"handle":entity.dxf.handle})
            doc.saveas(path)
        historical.derive(target,request,"no-other-changes")
        save(target/"request.json",request)
        save(target/"derivation.json",{"base":"archived J-control","changes":changes})
    cases = read(HERE.parent/"mda06/protocol.json")["cases"]
    for name,*_ in cases:
        target=folder/"historical"/name
        shutil.copytree(first/name/"inputs",target/"inputs")
        shutil.copyfile(first/name/"request.json",target/"request.json")
    hashes={p.relative_to(folder).as_posix():sha(p) for p in sorted(folder.rglob("*")) if p.is_file()}
    save(folder/"input-sha256.json",hashes)


def meshes(output):
    records={}
    for path in sorted(output.rglob("*.glb")):
        scene=trimesh.load_scene(path,process=False)
        geometry={}
        for name in sorted(scene.graph.nodes_geometry):
            matrix, primitive=scene.graph[name]
            mesh=scene.geometry[primitive]
            vertices=trimesh.transform_points(mesh.vertices,matrix)
            if len(mesh.faces)==0 or not np.isfinite(vertices).all():
                raise ValueError(f"empty or non-finite geometry {path} {name}")
            rounded=np.round(vertices,8)
            rounded[rounded==0]=0
            triangles=sorted(tuple(sorted(map(tuple,rounded[face]))) for face in mesh.faces)
            geometry[name]={"faces":len(mesh.faces),"mesh_sha256":hashlib.sha256(repr(triangles).encode()).hexdigest(),
                            "bounds":[vertices.min(0).tolist(),vertices.max(0).tolist()]}
        records[path.relative_to(output).as_posix()]={"sha256":sha(path),"geometry":geometry}
    return records


def assess(case, target, codes, reference_digest):
    out=target/"out"; result=read(out/"result.json")
    matrix=read(out/"assembly-index.json") if (out/"assembly-index.json").exists() else {}
    assets=meshes(out)
    deck_nodes=[(f,k,v) for f,m in assets.items() for k,v in m["geometry"].items() if k=="structure_DECK7"]
    matching_meshes=[{"file":filename,"node":node} for filename,model in assets.items()
                     if "structure_hull" in model["geometry"]
                     for node,mesh in model["geometry"].items() if mesh["mesh_sha256"]==reference_digest]
    deck_index=[x for x in matrix.get("nodes",[]) if x["id"]=="DECK7" and x.get("installed")]
    application=(read(out/"input-review.json").get("review_application") or {}) if (out/"input-review.json").exists() else {}
    constraints=application.get("installation_constraints")
    assembly=result.get("assembly") or {}
    reason=(assembly.get("reason") or (result.get("diagnostic") or {}).get("message") or "")
    derivation=read(target/"derivation.json")
    expected_refs={(n["file"]+".dxf",n["handle"]) for n in derivation.get("changes",[])}
    if "archived_original" in derivation:
        expected_refs={("plan.dxf","42")}
    bound_reasons=[]
    if isinstance(constraints,dict):
        for row in constraints.get("blocking",[]):
            for item in [row,*row.get("sources",[])]:
                filename,handle=item.get("file"),item.get("handle")
                if (filename,handle) in expected_refs and item.get("source_sha256")==sha(target/"inputs"/filename):
                    bound_reasons.append({"file":filename,"handle":handle,"kind":row["kind"],"resolution":row["resolution"]})
    base=(codes[0]==0 and codes[2]==0 and result["engineering_approved"] is False and
          result["formal_calculation_authorized"] is False)
    if case["expected"]=="keep":
        ok=(base and codes[1]==0 and result["status"]=="complete" and len(deck_nodes)==len(deck_index)==len(matching_meshes)==1 and
            deck_nodes[0][2]["mesh_sha256"]==reference_digest and
            deck_index[0]["asset_sha256"]==assets[deck_nodes[0][0]]["sha256"])
    else:
        explained=any(word in reason for word in ["安装","禁","拆除","约束","冲突","qualification"]) 
        if isinstance(constraints,dict): explained=bool(bound_reasons)
        ok=base and codes[1] in [4,10] and result["status"] in ["partial","blocked"] and not deck_nodes and not deck_index and not matching_meshes and explained
    return dict(id=case["id"], expected=case["expected"],passed=bool(ok),codes=codes,
                status=result["status"],reason=reason,constraints=constraints, independently_matched_blocking_references=bound_reasons,
                models=assets,matching_deck_meshes=matching_meshes,installed_deck=bool(deck_nodes or matching_meshes),index_nodes=matrix.get("nodes",[]))


def execute(skill, frozen, out, jobs, first):
    hashes=read(frozen/"input-sha256.json")
    for path,digest in hashes.items():
        if sha(frozen/path)!=digest: raise ValueError("frozen input changed: "+path)
    out.mkdir(parents=True,exist_ok=False)
    reference=meshes(first/"J-control/out")["mda/assembly.glb"]["geometry"]["structure_DECK7"]["mesh_sha256"]
    cases=read(HERE/"protocol.json")["cases"]
    older=read(HERE.parent/"mda06/protocol.json")["cases"]
    workload=[("semantic",c["id"],c) for c in cases]+[("historical",row[0],row) for row in older]
    def single(job):
        group,name,definition=job
        dst=out/group/name
        try:
            shutil.copytree(frozen/group/name,dst)
            codes=[]
            for cmd in ("seal","run","verify"):
                opts=[] if cmd=="verify" else ["--request",str(dst/"request.json")]
                if cmd!="seal":opts+=["--out",str(dst/"out")]
                codes.append(historical.run_cmd([sys.executable,str(skill/"scripts/independent_cli.py"),cmd,*opts],skill,dst/cmd))
            report=(assess(definition,dst,codes,reference) if group=="semantic"
                    else historical.check(dst,definition,codes))
        except Exception as exc:
            import traceback
            report={"passed":False,"error":str(exc),"traceback":traceback.format_exc()}
        save(dst/"independent-assessment.json",report)
        return {**report,"suite":group,"case":name}
    with ThreadPoolExecutor(jobs) as workers: rows=list(workers.map(single,workload))
    git=subprocess.check_output(["git","-C",str(skill),"rev-parse","HEAD"],text=True).strip()
    save(out/"results.json",{"checkout":git,"skill_entry_sha256":sha(skill/"scripts/independent_cli.py"),
          "protocol_sha256":sha(HERE/"protocol.json"),"input_manifest_sha256":sha(frozen/"input-sha256.json"),
          "results":rows})
    return int(any(not r["passed"] for r in rows))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase",choices=["prepare","execute"])
    parser.add_argument("--first",required=True,type=Path)
    parser.add_argument("--frozen",required=True,type=Path)
    parser.add_argument("--out",type=Path); parser.add_argument("--skill",type=Path)
    parser.add_argument("--jobs",type=int,default=3)
    a=parser.parse_args(); first=a.first.resolve(); frozen=a.frozen.resolve()
    if a.phase=="prepare":
        prepare(first,frozen)
    else:
        sys.exit(execute(a.skill.resolve(),frozen,a.out.resolve(),a.jobs,first))
