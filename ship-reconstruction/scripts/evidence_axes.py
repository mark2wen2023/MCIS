"""从原 CAD 图解比例尺和分段肋位刻线记录可观测的局部长度约束。"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re

import ezdxf
from ezdxf.lldxf.encoding import decode_dxf_unicode, decode_mif_to_unicode
import numpy as np

from cad_input import fingerprint
from s2lib.alignment import dimension_annotation


def primitives(doc):
    notes, horizontal, vertical = [], defaultdict(list), defaultdict(list)
    for e in doc.modelspace():
        h = e.dxf.handle
        if e.dxftype() in ("TEXT", "MTEXT"):
            text = decode_mif_to_unicode(decode_dxf_unicode(e.plain_text())).strip()
            pos = e.dxf.insert
            end = e.dxf.get("align_point") if e.dxftype()=="TEXT" and e.dxf.get("halign",0) in (3,5) else None
            notes.append(dict(handle=h,text=text,x=pos.x,y=pos.y,
                              end_x=end.x if end else pos.x,height=e.dxf.get("height",1) if e.dxftype()=="TEXT" else e.dxf.char_height))
        if e.dxftype()!="LINE":
            continue
        a,b=e.dxf.start,e.dxf.end
        if abs(a.z-b.z)>1e-7:
            continue
        if abs(a.y-b.y)<1e-7 and abs(a.x-b.x)>1e-7:
            horizontal[tuple(round(x,3) for x in sorted([a.x,b.x]))].append((a.y,h))
        if abs(a.y-b.y)>1e-7 and abs(a.x-b.x)<=max(1e-7,1e-5*abs(a.y-b.y)):
            lo,hi=sorted([a.y,b.y])
            vertical[(round(lo,1),round(hi,1))].append((a.x,h))
    return notes,horizontal,vertical


def ruler_candidates(notes, horizontal, vertical):
    candidates=[]
    measures=[]
    for note in notes:
        if not re.fullmatch(r"[\d. /-]+\s*(?:ft|feet|in|inch|inches|m|mm)",note["text"],re.I):
            continue
        dim=dimension_annotation(note["text"])
        if dim and len(dim["values_m"])==1:
            measures.append((note,dim))
    for (left,right), rails in horizontal.items():
        for bottom,low_handle in rails:
            for top,high_handle in rails:
                if not 0 < top-bottom < (right-left)/8:
                    continue
                ticks={round(x,3):h for x,h in vertical.get((round(bottom,1),round(top,1)),[])
                       if left-.001<=x<=right+.001}
                if len(ticks)<5 or not {left,right}<=ticks.keys():
                    continue
                series=defaultdict(list)
                for note,dim in measures:
                    size=note["height"]
                    if not -size*.25 <= note["y"]-top <= 2*size:
                        continue
                    # 文字只用于指认刻度；测量位置取自原生直线。
                    hits=[x for x in ticks if min(abs(note[k]-x) for k in ("x","end_x"))<=.20*size]
                    if len(hits)==1:
                        x=hits[0]
                        series[dim["unit"]].append(dict(x=x,tick=ticks[x],label=note["handle"],
                            text=note["text"],value_m=dim["values_m"][0]))
                for unit,rows in series.items():
                    rows.sort(key=lambda r:r["x"])
                    if len(rows)<3 or len({r["x"] for r in rows})!=len(rows):
                        continue
                    a,b=rows[0],rows[-1]
                    gain=(b["value_m"]-a["value_m"])/(b["x"]-a["x"])
                    if gain==0:
                        continue
                    err=max(abs(a["value_m"]+gain*(r["x"]-a["x"])-r["value_m"]) for r in rows)
                    if err>1e-5:
                        continue
                    # 不同单位的文字可能标记细分区间，而非同一坐标序列。
                    interval_checks=[]
                    for other,records in series.items():
                        if other==unit:
                            continue
                        for r in records:
                            for end in (left,right):
                                grid=sorted(x for x in ticks if min(end,r["x"])<=x<=max(end,r["x"]))
                                if len(grid)<4:
                                    continue
                                gaps=np.diff(grid)
                                err_m=abs(abs(end-r["x"])*abs(gain)-r["value_m"])
                                if np.ptp(gaps)<=1e-5*max(gaps) and err_m<=1e-5:
                                    interval_checks.append(dict(label=r["label"],unit=other,interval_count=len(gaps),
                                       endpoints=[end,r["x"]],ticks=[ticks[x] for x in grid],error_m=err_m,
                                       role="consistent_subdivided_interval"))
                    candidates.append(dict(interval_checks=interval_checks,rails=[low_handle,high_handle],bounds=[left,bottom,right,top],
                        scale_m_per_unit=abs(gain),signed_gain=gain,measurement_axis="paper_x",
                        observations=rows,interior_check_m=err,other_labels=[r for u,rs in series.items() if u!=unit for r in rs],
                        authority="scale_bar_only"))
    return candidates


PITCH=re.compile(r"FR\.?(-?\d+)[~～至—-](?:FR\.?)?(-?\d+)S=([.\d]+)(MM|M)其余S=([.\d]+)(MM|M)",re.I)


def pitch_notes(notes):
    rules=[]
    for n in notes:
        m=PITCH.fullmatch(re.sub(r"\s+","",n["text"]))
        if m:
            a,b=int(m[1]),int(m[2])
            inner,outer=[float(m[i])*(.001 if m[i+1].lower()=="mm" else 1.) for i in (3,5)]
            if 0<=a<b and inner>0 and outer>0 and inner!=outer:
                rules.append((a,b,inner,outer,n))
    return rules


def chainage(number,law):
    a,b,inner,outer=law
    return number*outer+min(max(0,number-a),b-a)*(inner-outer)


def frame_axes(notes, vertical, law):
    labels=defaultdict(list)
    for t in notes:
        if re.fullmatch(r"\d{1,3}",t["text"]):
            labels[round(t["y"],1)].append(t)
    found=[]
    # 标准肋位刻线和较长构造线可共用同一基线。仅将共线线脚合并。
    baselines=defaultdict(list)
    for (lo,hi),segments in vertical.items():
        baselines[lo].extend(segments)
    for y,row in labels.items():
        numbers={int(t["text"]) for t in row}
        if len(numbers)<6 or 0 not in numbers or max(numbers)<=law[1]:
            continue
        for lo,segments in baselines.items():
            if len(segments)<len(numbers) or not 0<=lo-y<=5*np.median([t["height"] for t in row]):
                continue
            xx=np.array([x for x,h in segments])
            matches=[]
            for t in row:
                delta=np.abs(xx-t["x"])
                nearest=np.flatnonzero(delta<=delta.min()+.001)
                if np.ptp(xx[nearest])>.001 or delta.min()>1.6*t["height"]:
                    continue
                k=int(np.argmin(delta))
                matches.append(dict(frame=int(t["text"]),label=t["handle"],tick=segments[k][1],coincident_ticks=[segments[j][1] for j in nearest],x=float(xx[k])))
            matches.sort(key=lambda m:m["frame"])
            if len(matches)<6 or len({q["frame"] for q in matches})!=len(matches) or matches[0]["frame"]!=0:
                continue
            f=np.array([q["frame"] for q in matches])
            if not (np.any((f>law[0])&(f<law[1])) and f[-1]>law[1]):
                continue
            distances=np.array([chainage(n,law) for n in f])
            positions=np.array([q["x"] for q in matches])
            # 标号奇偶索引留出；只拟合截距和有符号比例。
            A=np.column_stack([np.ones(len(f)),distances])
            offset,gain=np.linalg.lstsq(A[::2],positions[::2],rcond=None)[0]
            if abs(gain)<1e-10:
                continue
            errors=(positions-offset)/gain-distances
            if np.max(abs(errors))>.001:
                continue
            found.append(dict(tick_row_y=lo,origin_x=offset,paper_units_per_m=gain,
                              marks=matches,holdout_max_m=float(max(abs(errors[1::2]))),
                              state="frame_chainage_only"))
    return found


def run(paths,plan,out,receipts=None):
    inventory={d["source_sha256"]:d for d in plan["inventory"]}
    raw=[]
    for p in sorted(paths.glob("*.dxf")):
        digest=fingerprint(p)
        if digest not in inventory:
            raise ValueError("转换件或源图与 S2 登记不一致")
        notes,h,v=primitives(ezdxf.readfile(p))
        raw.append((digest,notes,h,v))
    if {d for d,*_ in raw}!=set(inventory):
        raise ValueError("图纸集合不完整")
    lineage={}
    if receipts:
        lineage={r['dxf_sha256']:r['source_sha256'] for r in receipts}
        if set(lineage)!=set(inventory):
            raise ValueError("原图回执不完整")
    laws=defaultdict(list)
    for digest,notes,h,v in raw:
        for a,b,inner,outer,n in pitch_notes(notes):
            laws[(a,b,inner,outer)].append(dict(source=digest,handle=n["handle"],text=n["text"]))
    results=[]
    for digest,notes,h,v in raw:
        rules=[]
        for law,refs in laws.items():
            local=any(ref["source"]==digest for ref in refs)
            # 借用他图的编号范围时，本图须同时有两种印刷肋距。
            spacing=[]
            for t in notes:
                m=re.fullmatch(r"肋距s=([.\d]+)(mm|m)",re.sub(r"\s+","",t["text"]),re.I)
                if m:
                    spacing.append(dict(handle=t["handle"],m=float(m[1])*(.001 if m[2].lower()=="mm" else 1)))
            if not local and not all(any(abs(s['m']-pitch)<1e-9 for s in spacing) for pitch in law[2:]):
                continue
            rules.append(dict(law=law,references=refs,local_rule=local,local_spacing=spacing,axes=frame_axes(notes,v,law)))
        direct=[t for t in notes if re.fullmatch(r'(BL|CL|AP|FP|基线|中心线|艏垂线|艉垂线)',t["text"],re.I)]
        revisions=[t for t in notes if re.search(r'修改|版次|修订|revision|supersed',t["text"],re.I)]
        pairs=[dict(note=t,measure=m) for t in notes if (m:=dimension_annotation(t["text"])) and len(m["values_m"])==2]
        results.append(dict(source=digest,original=lineage.get(digest,digest),rules=rules,datum_labels=direct,
                            revision_notes=revisions,graphic_scales=ruler_candidates(notes,h,v),printed_size_pairs=pairs))
    out.write_text(json.dumps(results,ensure_ascii=False,indent=2,allow_nan=False))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("cad","geometry","out"):
        p.add_argument("--"+arg,type=Path,required=True)
    p.add_argument("--receipts",type=Path)
    a=p.parse_args()
    run(a.cad,json.loads(a.geometry.read_bytes()),a.out,json.loads(a.receipts.read_bytes()) if a.receipts else None)
