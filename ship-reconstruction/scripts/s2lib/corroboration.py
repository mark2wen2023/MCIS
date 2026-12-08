"""对同一原图中的横剖端点和有文字指认的侧视甲板边作独立交叉测量；
另找各站剖面上端点共同落在上面的纵剖面图曲线（折角线一类的线）。"""
from collections import defaultdict
import numpy as np
from .curves import distance,hits


def side_profile_observations(curves, frames, tables):
    profiles = []
    for c in curves:
        labels = [r for r in c["candidates"] if r.get("kind")=="deck_edge" and r["basis"]=="near_text" and r["distance_text_heights"]<=1.25]
        if c["type"]!="SPLINE" or c["kind"]!="deck_edge" or not labels:
            continue
        pp=np.asarray(c["samples"])[:,:2]
        for f in frames:
            if f.get("view")!="XZ" or f["layout"]!=c["layout"]:
                continue
            lo,hi=np.asarray(f["paper_bounds"])
            pad=0.36*(hi-lo)
            if np.any(pp.mean(0)<lo-pad) or np.any(pp.mean(0)>hi+pad):
                continue
            xz=np.column_stack((pp,np.ones(len(pp)))) @ np.asarray([f["axes"][k] for k in "XZ"]).T
            profiles.append((c,labels,f,xz))
    for t in tables:
        values=defaultdict(list)
        for c in t["cells"]:
            if c["station_m"] is None or c["value_m"] is None or not any(word in c["field_label"].lower() for word in ("甲板","deck")):
                continue
            for curve,labels,frame,pts in profiles:
                if curve["layout"]!=t["layout"]:
                    continue
                z=hits(c["station_m"],pts)
                if len(z)==1:
                    values[tuple(c["instances"])].append(dict(curve=curve["instance"],label=labels[0]["label"],height_m=float(z[0]),method="labelled_profile_polyline_intersection",grid_handles=sorted({k["line"] for k in frame["ticks"]})))
        for obs in t.get("height_unit_check",{}).get("observations",[]):
            obs["side_profile_candidates"]=values[tuple(obs["value_instances"])]


def knuckle_observations(curves,frames,tables,tolerance=0.025,minimum=3):
    """剖面停在折角线上时上端点比甲板边线低，这不是表与图矛盾。依据只从图上找：各站剖面的上端点（站号、高度）
    落在同一条纵剖面图的曲线上，这样的站不少于 minimum 个，这条曲线记为这些剖面共同停下的线。
    写着甲板边的曲线不算（停在它上面的剖面到的就是甲板边线）。结果挂在高度核对的那一条观测上（knuckle_lines）。"""
    ends=[]
    for c in curves:
        if c["kind"]!="section" or not c["ship_coordinate_candidates"]:
            continue
        pts=np.column_stack((np.asarray(c["samples"])[:,:2],np.ones(len(c["samples"])))) @ np.asarray(c["ship_coordinate_candidates"][0]["paper_to_ship_m"]).T
        top=pts[-1] if pts[-1,2]>pts[0,2] else pts[0]
        ends.append((c,float(c["ship_coordinate_candidates"][0]["fixed_m"]),float(top[2])))
    by_section={}
    seen=set()                                                 # 同一条曲线在重复的坐标架里再量一遍时只记一次
    for c in curves:
        if c["kind"]=="deck_edge" or c["type"] not in ("SPLINE","LWPOLYLINE","POLYLINE") or c["instance"] in seen:
            continue
        pp=np.asarray(c["samples"])[:,:2]
        for f in frames:
            if f.get("view")!="XZ" or f["layout"]!=c["layout"]:
                continue
            lo,hi=np.asarray(f["paper_bounds"])
            pad=0.36*(hi-lo)
            if np.any(pp.mean(0)<lo-pad) or np.any(pp.mean(0)>hi+pad):
                continue
            xz=np.column_stack((pp,np.ones(len(pp)))) @ np.asarray([f["axes"][k] for k in "XZ"]).T
            on=[(sc,distance(np.array([x,z]),xz)) for sc,x,z in ends]
            on=[(sc,float(d)) for sc,d in on if d<=tolerance]
            if len({sc["ship_coordinate_candidates"][0]["fixed_m"] for sc,_ in on})>=minimum:
                line=dict(curve=c["instance"],method="section_endpoints_on_one_profile_curve",
                          stations_m=sorted({sc["ship_coordinate_candidates"][0]["fixed_m"] for sc,_ in on}),
                          max_distance_m=max(d for _,d in on))
                seen.add(c["instance"])
                for sc,_ in on:
                    by_section.setdefault(sc["instance"],[]).append(line)
    for t in tables:
        for obs in t.get("height_unit_check",{}).get("observations",[]):
            obs["knuckle_lines"]=by_section.get(obs["curve"],[])
