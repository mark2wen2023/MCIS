"""对已导出网格按原图留出曲线独立读回。"""
import numpy as np
from shapely import Polygon, Point, STRtree, union_all

def footprint(m):
    polygons=[Polygon(t[:,[0,2]]) for t in m.triangles]
    return polygons,STRtree(polygons),union_all(polygons)


def width(tri, point):
    a,b,c=tri
    normal=np.cross(b-a,c-a)
    if abs(normal[1])<1e-15:raise ValueError("投影退化，无法反算半宽")
    return float(a[1]-(normal[0]*(point[0]-a[0])+normal[2]*(point[1]-a[2]))/normal[1])


def residuals(data, curves, budget):
    m,tree=data
    results={}
    ambiguity=0
    for curve in curves:
        if curve["use"]!="holdout":continue
        for i,(x,y,z) in enumerate(curve["points_m"]):
            indices=tree.query(Point(x,z),predicate="intersects")
            candidates=[width(m.triangles[int(j)],(x,z))-y for j in indices]
            if candidates and max(candidates)-min(candidates)>budget:
                ambiguity+=1;value=None
            else:value=float(np.mean(candidates)) if candidates else None
            results[(curve["handle"],i)]=value
    return results,ambiguity


def stats(values):
    arr=np.abs(np.asarray(values,dtype=float))
    if not len(arr):return {"n":0}
    return {"n":len(arr),"mae_m":float(arr.mean()),"rmse_m":float(np.sqrt(np.mean(arr**2))),
            "p95_m":float(np.quantile(arr,.95)),"max_m":float(arr.max())}


def score(before,after,budget):
    if set(before)!=set(after):raise ValueError("留出样本身份变动")
    covered={k for k,v in before.items() if v is not None}
    valid={k for k,v in after.items() if v is not None}
    paired=sorted(covered&valid)
    handles=sorted({k[0] for k in before})
    parts={}
    for name,group in [("development",handles[::2]),("confirmation",handles[1::2]),("all",handles)]:
        keys=[k for k in paired if k[0] in group]
        old,new=stats([before[k] for k in keys]),stats([after[k] for k in keys])
        passed=(len(keys)>=3 and old["rmse_m"]-new["rmse_m"]>budget and
                new["p95_m"]<=old["p95_m"]+budget and new["max_m"]<=old["max_m"]+budget)
        parts[name]={"handles":group,"baseline":old,"candidate":new,"passes":bool(passed)}
    return {"sample_total":len(before),"baseline_covered":len(covered),"candidate_covered":len(valid),
            "lost":len(covered-valid),"gained":len(valid-covered),"paired":parts,
            "research_candidate_improvement":bool(not(covered-valid) and all(parts[k]["passes"] for k in ["development","confirmation"]))}


