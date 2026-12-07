"""Independent synthetic full-CLI controls. Writes every request, model and refusal."""
import argparse, json, shutil, subprocess, sys, time
from pathlib import Path
import ezdxf
import numpy as np
import trimesh

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
import independent_cli as cli


def fixture(folder, variant):
    inputs=folder/"inputs";inputs.mkdir(parents=True)
    d=ezdxf.new("R2018",units=6);m=d.modelspace()
    unit=m.add_text("UNITS: m").dxf.handle
    frame=m.add_text("Vessel local axes X forward Y port Z up; datum (0,0,0)").dxf.handle
    station=m.add_text("Section planes X = 0, 1.5, 3 m").dxf.handle
    lines=[m.add_line((0,1,z),(3,2+(0.25 if variant=="changed-admitted" else 0),z)).dxf.handle for z in (0,1)]
    bad=m.add_line((0,1,0),(3,7 if variant=="changed-excluded" else 5,0)).dxf.handle
    block=d.blocks.new("SECTION_ALT"); member=block.add_line((0,0),(3,3)).dxf.handle
    ref=m.add_blockref("SECTION_ALT",(0,0)).dxf.handle
    leader=m.add_leader([(0,0),(1,1)]).dxf.handle
    dim=m.add_linear_dim(base=(0,2),p1=(0,0),p2=(3,0)).dimension.dxf.handle
    path=inputs/"sheet.dxf";d.saveas(path);sha=cli.sha256(path)
    req=json.loads((ROOT/"examples/rc1-synthetic/request.json").read_bytes())
    rows=[dict(path=path.name,sha256=sha)];bundle=cli.digest_json(rows)
    req["inputs"]=dict(drawings_dir="inputs",files=rows,bundle_sha256=bundle)
    r=req["review"];r.update(bound_bundle_sha256=bundle,approval_sha256="0"*64,reviewer="Independent synthetic fixture")
    r["unit_confirmations"]=[dict(file=path.name,drawing_unit="m",engineering_unit="m",scale_to_m=1,evidence_ids=["unit"])]
    r["coordinate_frame"].update(evidence_ids=["frame"],origin_description="Printed local synthetic datum")
    r["views"]=[dict(file=path.name,view_type="lines_plan",drawing_to_vessel_4x4=list(cli.IDENTITY),evidence_ids=["frame"])]
    r["evidence_refs"]=[dict(evidence_id=k,file=path.name,source_sha256=sha,locator=k,handles=[h]) for k,h in [('unit',unit),('frame',frame),('stations',station)]]
    allowed=[unit,frame,station,*lines]
    r["evidence_subset"]=[dict(file=path.name,admit=allowed,disputed=[dict(handle=bad,reason="independent alternative contour")],dependencies=[dict(handle=h,requires=[unit,frame,station]) for h in lines])]
    curves=[dict(handle=h,source_sha256=sha,source="Native local WCS section",kind="waterline",use="constraint",matrix=np.eye(4).tolist()) for h in lines]
    prof=dict(regions=[dict(id="panel",curves=curves,stations_m=[0,1.5,3],frame_evidence="Printed local metre datum")])
    pp=folder/"profile.json";cli.write_json(pp,prof)
    r["confirmed_parameters"]=[dict(name="curve_profile_sha256",value=cli.sha256(pp),unit="SHA-256",evidence_ids=["frame","stations","unit"])]
    req["execution"]=dict(mode="strict",assumptions=[],synthetic_common_datum=False,curve_profile=dict(path=pp.name,sha256=cli.sha256(pp)))
    cli.write_json(folder/"request.json",req)
    return dict(curves=lines,excluded=bad,block=ref,child=member,leader=leader,dimension=dim,unit=unit,stations=station)


def main(out):
    out.mkdir(exist_ok=False,parents=True); records=[]
    def run(label,args,expected):
        start=time.monotonic()
        # entrypoint.py is a console-script function, not a __main__ script.
        cmd=[sys.executable,'-c','import entrypoint;entrypoint.main()',*map(str,args)]
        proc=subprocess.run(cmd,cwd=ROOT,capture_output=True,timeout=180)
        (out/(label+'.stdout')).write_bytes(proc.stdout);(out/(label+'.stderr')).write_bytes(proc.stderr)
        records.append(dict(case=label,command=cmd,exit=proc.returncode,seconds=time.monotonic()-start))
        cli.write_json(out/'runs.json',records)
        assert proc.returncode==expected,(label,proc.returncode,proc.stdout[-500:],proc.stderr[-500:])
    base=out/'base';hh=fixture(base,'initial');req=base/'request.json'
    run('seal-A',['seal','--request',req],0)
    run('A',['reconstruct',base/'inputs','--review',req,'--out',base/'workflow'],10)
    first=base/'workflow/execution';run('verify-A',['verify','--out',first],0)
    result=json.loads((first/'result.json').read_bytes())
    model=first/result['assets'][0]['path']
    mesh=trimesh.load(model,force='mesh')
    index=json.loads((first/'subset-index.json').read_bytes())
    used={k.split(':')[-1] for f in index['models'][0]['face_sources'] for k in f}
    assert used==set(hh['curves']) and len(mesh.faces)==4 and not mesh.is_watertight
    def clone(label):
        sub=out/label;sub.mkdir();shutil.copytree(base/'inputs',sub/'inputs')
        for f in ('request.json','profile.json'):shutil.copyfile(base/f,sub/f)
        return sub, json.loads((sub/'request.json').read_bytes())
    def refused(label,mutate,reason):
        sub,r=clone(label);mutate(r,sub);cli.write_json(sub/'request.json',r)
        run(label,['run','--request',sub/'request.json','--out',sub/'result'],4)
        res=json.loads((sub/'result/result.json').read_bytes())
        assert reason in res['diagnostic']['message'] and not res['assets'] and not list((sub/'result').rglob('*.glb')),(label,res)
    def change_drawing(r,sub):
        p=sub/'inputs/sheet.dxf';d=ezdxf.readfile(p)
        d.entitydb[hh['curves'][0]].dxf.end=(3,2.25,0);d.saveas(p)
    refused('D-approved-file-change',change_drawing,'原件指纹')
    refused('D-selection-change',lambda r,s:r['review']['evidence_subset'][0]['disputed'][0].update(reason='reclassified'),'approval_sha256')
    for k in ['block','child','leader','dimension']:
        refused('E-'+k,lambda r,s,k=k:r['review']['evidence_subset'][0]['admit'].append(hh[k]),'间接依赖')
    refused('E-indirect',lambda r,s:r['review']['evidence_subset'][0]['dependencies'][0]['requires'].append(hh['excluded']),'关联依赖')
    refused('F-coordinate',lambda r,s:r['review']['evidence_subset'][0]['admit'].remove(hh['stations']),'证据引用')
    alt,r=clone('changed-excluded')
    dx=alt/'inputs/sheet.dxf';doc=ezdxf.readfile(dx);doc.entitydb[hh['excluded']].dxf.end=(3,7,0);doc.saveas(dx)
    # Rebind this same DXF following one unapproved geometry change.
    r['inputs']['files'][0]['sha256']=cli.sha256(dx)
    bundle=cli.digest_json(r['inputs']['files']);r['inputs']['bundle_sha256']=bundle;r['review']['bound_bundle_sha256']=bundle
    for ref in r['review']['evidence_refs']:ref['source_sha256']=cli.sha256(dx)
    pf=alt/'profile.json';pr=json.loads(pf.read_bytes())
    for c in pr['regions'][0]['curves']:c['source_sha256']=cli.sha256(dx)
    cli.write_json(pf,pr);r['execution']['curve_profile']['sha256']=cli.sha256(pf)
    r['review']['confirmed_parameters'][0]['value']=cli.sha256(pf)
    cli.write_json(alt/'request.json',r)
    run('seal-C',['seal','--request',alt/'request.json'],0)
    run('C',['run','--request',alt/'request.json','--out',alt/'result'],10)
    cmp=alt/'result'/json.loads((alt/'result/result.json').read_bytes())['assets'][0]['path']
    m2=trimesh.load(cmp,force='mesh')
    assert np.array_equal(mesh.faces,m2.faces) and np.array_equal(mesh.vertices,m2.vertices)
    sub,r=clone('F-only-one');spec=r['review']['evidence_subset'][0];spec['admit'].remove(hh['curves'][1]);spec['dependencies'].pop()
    cli.write_json(sub/'request.json',r);run('seal-F',['seal','--request',sub/'request.json'],0)
    run('F-missing-curve',['run','--request',sub/'request.json','--out',sub/'result'],4)
    assert '曲线配置引用未准入' in json.loads((sub/'result/result.json').read_bytes())['diagnostic']['message']
    sub,r=clone('no-profile');del r['execution']['curve_profile']
    cli.write_json(sub/'request.json',r);run('seal-unprofiled',['seal','--request',sub/'request.json'],0)
    run('unprofiled-no-observable-views',['run','--request',sub/'request.json','--out',sub/'result'],4)
    assert not json.loads((sub/'result/result.json').read_bytes())['assets']
    pos=out/'reapproved-positive';fixture(pos,'changed-admitted')
    run('seal-positive',['seal','--request',pos/'request.json'],0)
    run('new-positive',['run','--request',pos/'request.json','--out',pos/'result'],10)
    pr=json.loads((pos/'result/result.json').read_bytes());pm=trimesh.load(pos/'result'/pr['assets'][0]['path'],force='mesh')
    assert not np.array_equal(mesh.vertices,pm.vertices)
    cli.write_json(out/'geometry.json',dict(faces=len(mesh.faces),vertices=len(mesh.vertices),used=sorted(used),
        excluded=hh['excluded'],A_sha256=cli.sha256(model),C_sha256=cli.sha256(cmp),exact_vertices_and_faces=True))
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--out',required=True,type=Path);main(ap.parse_args().out)
