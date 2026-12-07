"""后验复核历史人工标出的对照剖面。保留双帧解释，不参与拟合或模型选择。"""
import argparse
import json
import re

from compare_surfaces import audit, read_exchange, ezdxf, Path, read, sha, np
from shapely import Point
from evidence_axes import chainage


def run(a):
    recipe=read(a.historical);receipt,=[r for r in read(a.cad/"conversion.json") if r["source_sha256"]==recipe["SHA256"]]
    source=a.cad/(receipt["source_sha256"]+".dxf")
    if sha(source)!=receipt["dxf_sha256"]:
        raise ValueError("转换件变化")
    doc=ezdxf.readfile(source)
    laws={tuple(n["law"]) for n in read(a.graph)["nodes"]}
    if len(laws)!=1:
        raise ValueError("原图肋距解释尚未一致")
    law,=laws
    models={}
    for p in a.meshes:
        mesh=read_exchange(p);_,tree,_=audit.footprint(mesh)
        models[p.stem]=(mesh,tree)
    records=[]
    for item in recipe["定位"]:
        spline=doc.entitydb[item["handle"]]
        cl=doc.entitydb[item["CL_handle"]];bl=doc.entitydb[item["BL_handle"]]
        if spline.dxftype()!="SPLINE" or cl.dxftype()!="LINE" or bl.dxftype()!="LINE":
            raise ValueError("原剖面引用的图元类型变化")
        if max(abs(p.x-item["CLx"]) for p in [cl.dxf.start,cl.dxf.end])>.001 or max(abs(p.y-item["BLy"]) for p in [bl.dxf.start,bl.dxf.end])>.001:
            raise ValueError("原图实体坐标不支持历史基准线")
        measurements=[]
        for label in ("A","B"):
            t=doc.entitydb[item["frame_label_"+label]];f=item["frame_"+label]
            if not re.fullmatch(r"FR\.?\s*"+str(f),t.plain_text().strip(),re.I):
                raise ValueError("原图肋号与历史记录不符")
            x=chainage(f,law)
            if abs(x-item["X_"+label])>.001:
                raise ValueError("原图分段肋距与历史解释不一致")
            for i,v in enumerate(spline.fit_points):
                offsets=[abs(float(v[0])-item["CLx"]),float(v[1])-item["BLy"]]
                if doc.units!=4:
                    measurements.append(dict(option=label,frame=f,fit_point=i,x_m=x,offsets_source_units=offsets,
                         status="needs_view_unit_evidence",residuals=None))
                    continue
                y,z=np.array(offsets)*.001
                errors={}
                for k,(m,tree) in models.items():
                    ids=tree.query(Point(x,z),predicate="intersects")
                    hits=[audit.width(m.triangles[j],(x,z))-y for j in ids]
                    if hits and np.ptp(hits)>1e-5:
                        raise ValueError("局部面在该剖面处多值")
                    errors[k]=None if not hits else float(np.mean(hits))
                measurements.append(dict(option=label,frame=f,fit_point=i,xyz_m=[x,y,z],residuals=errors))
        records.append(dict(spline=item["handle"],cl=item["CL_handle"],bl=item["BL_handle"],observations=measurements))
    result=dict(historical_recipe_sha256=sha(a.historical),source=receipt,sections=records,insertion_unit_code=doc.units,
        scope="posthoc_human_referenced_alternatives",approved_option=None,
        caveats=["two_frame_labels","unsigned_halfbreadth","structural_edge_vs_moulded_line","revision_unresolved"])
    a.out.write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("historical","cad","graph","out"):p.add_argument(k,type=Path)
    p.add_argument("meshes",nargs="+",type=Path)
    run(p.parse_args())
