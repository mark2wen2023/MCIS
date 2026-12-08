"""在目标曲线所在局部详图重新寻找 Fr.0、原生肋位刻线和 CL 线段。"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

import ezdxf
from ezdxf.path import make_path
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
from evidence_axes import primitives,chainage,fingerprint
from s2lib.curves import hits


def scoped_rows(notes,vertical,node,gain):
    by_y=defaultdict(list)
    for t in notes:
        if t["text"].isdigit() and len(t["text"])<=3:
            by_y[round(t["y"],1)].append(t)
    by_base=defaultdict(list)
    for (lo,hi),pts in vertical.items():
        by_base[lo].extend(pts)
        by_base[hi].extend(pts)
    for y,row in by_y.items():
        row.sort(key=lambda t:t["x"])
        starts=[i for i,t in enumerate(row) if t["text"]=="0"]
        for first,end in zip(starts,starts[1:]+[len(row)]):
            sub=row[first:end]
            nums=[int(t["text"]) for t in sub]
            if len(sub)<5 or np.any(np.diff(nums)<=0):
                continue
            for base,pts in by_base.items():
                if not 0<=base-y<=5*sub[0]["height"]:
                    continue
                x_values=np.array([p[0] for p in pts])
                zero_dist=abs(x_values-sub[0]["x"])
                first_positive=np.flatnonzero(zero_dist<=zero_dist.min()+.001)
                if zero_dist.min()>1.6*sub[0]["height"] or np.ptp(x_values[first_positive])>.001:
                    continue
                offset=x_values[first_positive[0]]
                ticks=[];missing=[]
                for t in sub:
                    frame=int(t["text"])
                    predicted=offset+gain*chainage(frame,node["law"])
                    ix=np.flatnonzero((abs(x_values-predicted)<=.001*abs(gain)) &
                                      (abs(x_values-t["x"])<=1.6*t["height"]))
                    if not len(ix) or np.ptp(x_values[ix])>.001:
                        missing.append(dict(frame=frame,label=t["handle"]))
                        continue
                    ticks.append(dict(frame=frame,x=float(x_values[ix[0]]),
                                 text=t["handle"],lines=[pts[j][1] for j in ix]))
                if len(ticks)<4:
                    continue
                err=max(abs((t["x"]-offset)/gain-chainage(t["frame"],node["law"])) for t in ticks)
                yield base,offset,ticks,missing,err


def run(a):
    graph=json.loads(a.graph.read_bytes()); traces=json.loads(a.features.read_bytes())
    geometry=json.loads(a.geometry.read_bytes()); anchors=json.loads(a.anchors.read_bytes())["anchors"]
    rows=[]
    for rec in traces:
        digest=rec["target_dxf"]
        targets=[(label,link,h) for label in rec["deck_edge_labels"] for link in label["links"]
                 for h in link["target_instances"] if len(link["target_instances"])==1]
        if not targets:
            continue
        nodes=[n for n in graph["nodes"] if n["dxf"]==digest]
        if not nodes or len({tuple(n["law"]) for n in nodes})!=1:
            continue
        gain=np.median([n["gain"] for n in nodes])
        if max(abs(n["gain"]/gain-1) for n in nodes)>1e-5:
            continue
        p=a.cad/(nodes[0]["original"]+".dxf")
        if fingerprint(p)!=digest:
            raise ValueError("转换件变动")
        doc=ezdxf.readfile(p); notes,hor,vert=primitives(doc)
        dims=next(i["dimensions"] for i in geometry["inventory"] if i["source_sha256"]==digest)
        beams=[v for v in dims if v["kind"]=="beam"]
        if len({v["value_m"] for v in beams})!=1:
            continue
        for label,link,h in targets:
            if h not in doc.entitydb:
                continue
            poly=np.array([tuple(v)[:2] for v in make_path(doc.entitydb[h]).flattening(.025)])
            for base,offset,ticks,missing,err in scoped_rows(notes,vert,nodes[0],gain):
                cls=[t for t in notes if t["text"].strip().upper() in ("CL","中心线") and abs(t["y"]-base)<t["height"]]
                for t in anchors:
                    x=offset+t["x"]*gain
                    if x<min(ticks[0]["x"],ticks[-1]["x"]) or x>max(ticks[0]["x"],ticks[-1]["x"]):
                        continue
                    yy=hits(x,poly)
                    if len(yy)!=1:
                        continue
                    rails=[(y,l) for (left,right),ss in hor.items() if left<=x<=right
                           for y,l in ss if abs(y-base)<.1]
                    if not rails or np.ptp([v for v,_ in rails])>.001:
                        continue
                    centerline=rails[0][0]
                    delta=abs((yy[0]-centerline)/gain)
                    if not rails or not (any(q["x"]<x for q in cls) and any(q["x"]>x for q in cls)):
                        continue
                    if delta>beams[0]["value_m"]*.5+.001:
                        continue
                    rows.append(dict(anchor=t["id"],reference_half_width=t["unsigned_y"],target_half_width_m=delta,
                        difference_m=delta-t["unsigned_y"],paper_xy=[x,float(yy[0])],frame_zero_paper_x=offset,
                        tick_row_y=base,axis_max_delta_m=err,ticks=ticks,unattached_number_labels=missing,cl_notes=cls,cl_rails=[l for _,l in rails],native_centerline_y=centerline,
                        target_dxf=digest,target_curve=h,annotation=label["label"],leader=link,
                        beam_screen=beams,status="candidate_unsigned_planar_measurement",
                        missing=["orthographic_view_identity","side","out_of_plane_height","compatible_revision"]))
    a.out.write_text(json.dumps(rows,indent=2,ensure_ascii=False,allow_nan=False))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("graph","features","cad","geometry","anchors","out"):p.add_argument(k,type=Path)
    run(p.parse_args())
