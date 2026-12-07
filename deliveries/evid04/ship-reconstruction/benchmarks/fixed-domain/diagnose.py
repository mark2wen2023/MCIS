"""读回原水线，对比曲线保护、站间误差和穷尽采样覆盖。"""
import argparse
from pathlib import Path
import json
import numpy as np
import ezdxf
from compare_surfaces import read, sha, audit, read_curves, read_exchange


def run(args):
    scores=read(args.results/"scores.json")
    profile=read(args.run/"local/derived-profile.json")["regions"][0]
    paths={r["dxf_sha256"]:args.cad/(r["source_sha256"]+".dxf") for r in read(args.cad/"conversion.json")}
    curves=[]
    for s in profile["curves"]:
        p=paths[s["source_sha256"]]
        if sha(p)!=s["source_sha256"]:
            raise ValueError("转换指纹不符")
        c,=read_curves(ezdxf.readfile(p),[s]);c["handle"]=s["source_sha256"]+":"+s["handle"];curves.append(c)
    guide=[dict(c,use="holdout") for c in curves if c["use"]=="constraint"]
    counts=dict(frozen_station_count=len(profile["stations_m"]),constraint_waterlines=len(guide),
                held_curve_count=sum(c['use']=='holdout' for c in curves),constraint_samples_full=sum(len(c["points_m"]) for c in guide))
    diagnoses={}
    for tag in scores:
        p=args.run/"model/strict-surfaces"/(profile["id"]+".glb") if tag=="baseline" else args.results/(tag+".glb")
        if sha(p)!=scores[tag]["sha256"]:
            raise ValueError("模型变化")
        mesh=read_exchange(p)
        _,tree,_=audit.footprint(mesh)
        fit,_=audit.residuals((mesh,tree),guide,1e-5)
        hold,amb=audit.residuals((mesh,tree),curves,1e-5)
        in_values=[v for v in fit.values() if v is not None]
        items=[(k,v) for k,v in hold.items() if v is not None]
        worst,val=max(items,key=lambda pair:abs(pair[1]))
        c=next(c for c in curves if c['handle']==worst[0])
        nx,ny,nz=c['points_m'][worst[1]]
        # 全部候选比较同一批原始水线折线采样；训练误差单列。
        diagnoses[tag]=dict(guide_samples_compared=len(in_values),guide_error=audit.stats(in_values),
                worst_held=dict(handle=worst[0],sample=worst[1],kind=c['kind'],x=nx,z=nz,dy_m=val,
                               distance_to_nearest_control_station_m=min(abs(nx-i) for i in profile['stations_m'])),
                extrapolated=0,ambiguous_samples=amb)
    args.out.write_text(json.dumps(dict(inputs=counts,models=diagnoses),indent=2,allow_nan=False))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("run","cad","results","out"):p.add_argument("--"+k,type=Path,required=True)
    run(p.parse_args())
