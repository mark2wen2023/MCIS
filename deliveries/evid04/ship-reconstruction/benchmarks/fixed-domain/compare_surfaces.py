"""同源开放片体的固定域生成与独立 GLB 读回。仅供后验实验。"""
import argparse
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time

import ezdxf
import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from geometry import intersect, quality, read_curves, read_exchange
from reconstruct import write_asset
from coordinate_contract import read_meta


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


audit = module("audit", ROOT / "benchmarks/patch-audit/run.py")
read = audit.read


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


from waterline_grid import mesh_grid, knots

def run(args):
    for name, expected in read(args.lock).items():
        if sha(Path(name)) != expected:
            raise ValueError("实验输入变动："+name)
    allowed = set(read(args.lock))
    def locked(p):
        if str(p.resolve()) not in allowed:
            raise ValueError("未封存输入："+str(p))
        return p
    args.out.mkdir(parents=True, exist_ok=False)
    core = module("surface_core",locked(args.core))
    profile = read(locked(args.run / "local/derived-profile.json"))
    region, = profile["regions"]
    patch = args.run/"model/strict-surfaces"
    name = region["id"]
    original = locked(patch/(name+".glb"))
    receipt = read(locked(patch/"patch-report.json"))
    roots = {r["dxf_sha256"]:locked(args.cad/(r["source_sha256"]+".dxf"))
             for r in read(locked(args.cad/"conversion.json"))}
    def load_specs(role):
        selected=[]
        for spec in region["curves"]:
            if spec["use"]!=role:
                continue
            path=roots[spec["source_sha256"]]
            if sha(path)!=spec["source_sha256"]:
                raise ValueError("曲线与转换件摘要不匹配")
            c,=read_curves(ezdxf.readfile(path),[spec])
            c["handle"]=spec["source_sha256"]+":"+c["handle"]
            selected.append(c)
        return selected
    rows=sorted(load_specs("constraint"),key=lambda c:c["points_m"][0][2])
    if any(c["kind"]!="waterline" for c in rows):
        raise ValueError("只支持已核验的水线约束")
    points=[np.array(c["points_m"]) for c in rows]
    levels=[p[0,2] for p in points]
    stations=region["stations_m"]
    initial,frame=audit.read_mesh(original)
    outpaths={"baseline":original}
    timings={}
    report=dict(domain="registered_halfbreadth_patches",mode="research",vertex_budget_m=receipt["vertex_budget_m"],assets={})
    for tag in ["refine_only"]+[f"{sampling}_{m}" for sampling in ("stations","waterlines")
                                for m in ("bilinear","pchip","natural_cubic","regularized_bspline")]:
        start=time.monotonic()
        if tag=="refine_only":
            mesh=initial
            for _ in range(3):
                mesh=mesh.subdivide()
        else:
            sampling,method=tag.split("_",1)
            n=1 if sampling=="stations" else 8
            mesh=mesh_grid(core,knots(stations,n),levels,points,method,8//n,8)
        write_asset(args.out,tag,tag+".glb",mesh,report)
        timings[tag]=time.monotonic()-start
        outpaths[tag]=args.out/(tag+".glb")
    seals={k:sha(p) for k,p in outpaths.items()}
    (args.out/"predictions.json").write_text(json.dumps(seals,indent=2))
    # 逐点身份、域和指标只在模型全部封存后核对。
    curves=load_specs("holdout")
    frozen=read(locked(patch/(name+"-evidence.json")))["holdout"]
    mask={(p["source"],p["sample"]) for p in frozen if p["dy_m"] is not None}
    all_ids={(p["source"],p["sample"]) for p in frozen}
    _,_,domain=audit.footprint(initial)
    results={}
    with (args.out/"holdout.csv").open("w") as stream:
        table=csv.writer(stream);table.writerow(["model","source_and_handle","sample","eligible","dy_m"])
        for tag,p in outpaths.items():
            m=read_exchange(p)
            if read_meta(p)["coordinates"]!=frame or sha(p)!=seals[tag]:
                raise ValueError("模型封存或坐标错误")
            _,tree,shape=audit.footprint(m)
            residual,amb=audit.residuals((m,tree),curves,report["vertex_budget_m"])
            valid={k for k,v in residual.items() if v is not None}
            delta=shape.symmetric_difference(domain).area
            if set(residual)!=all_ids or valid!=mask or delta>1e-8 or amb:
                raise ValueError(f"{tag} 评价域或采样身份变化 {delta} {len(valid)}")
            samples=[v for v in residual.values() if v is not None]
            if tag=="baseline" and any(abs(residual[(s["source"],s["sample"])]-s["dy_m"])>1e-8
                                       for s in frozen if s["dy_m"] is not None):
                raise ValueError("基线残差未复现")
            for (h,i),v in residual.items():
                table.writerow([tag,h,i,v is not None,v])
            angles=np.rad2deg(m.face_adjacency_angles)
            results[tag]=dict(**audit.stats(samples),mean_signed_m=float(np.mean(samples)),
                count_all=len(residual),footprint_difference_m2=delta,faces=len(m.faces),
                normal_jump_p95_deg=float(np.percentile(angles,95)),normal_jump_max_deg=float(max(angles)),
                boundary_edges=int(np.count_nonzero(np.bincount(m.edges_unique_inverse)==1)),
                quality=quality(m),duration_s=timings.get(tag),sha256=seals[tag],
                by_curve={c["handle"]:audit.stats([v for (h,i),v in residual.items()
                          if h==c["handle"] and v is not None]) for c in curves if c["use"]=="holdout"})
    (args.out/"scores.json").write_text(json.dumps(results,indent=2,allow_nan=False))
    for k,r in results.items():
        print(k,r["n"],*[round(r[key]*1000,3) for key in ("rmse_m","p95_m","max_m")],r["quality"]["self_intersection_pairs"])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("run","cad","core","lock","out"):
        p.add_argument("--"+key,required=True,type=Path)
    run(p.parse_args())
