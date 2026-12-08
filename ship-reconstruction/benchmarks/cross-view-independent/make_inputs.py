"""Create fictional orthographic originals and separate analytic truth. No production imports."""
from pathlib import Path
import hashlib
import json

import ezdxf

HERE = Path(__file__).resolve().parent
AXES = ["X", "Y", "Z"]
PLANES = {"A": ("X","Y"), "B": ("X","Z"), "C": ("Y","Z")}
ORIGINS = {"A": (2400.,-3200.), "B": (-11000.,5200.), "C": (4500.,7800.)}
POINTS = {"O": (0.,0.,0.), "P1": (1.,1.4,.6), "P2": (1.,2.1,1.4),
          "P3": (4.,1.7,.6), "P4": (4.,2.4,1.4), "P5": (2.2,.7,2.2), "P6": (3.2,2.5,3.1)}
CASES = ["positive", "raise_upper", "two_views", "inconsistent", "coplanar", "missing_leader", "mirror_declared"]

def put(doc, s, point):
    return doc.add_text(s, dxfattribs={"insert":(*point,0.),"height":28})

def generate(base):
    ezdxf.options.write_fixed_meta_data_for_testing = True
    for case in CASES:
        path=base/"sources"/case
        path.mkdir(parents=True,exist_ok=False)
        points=dict(POINTS)
        if case=="raise_upper":
            for key in ("P2","P4"):
                x,y,z=points[key];points[key]=(x,y,z+0.2)
        if case=="coplanar":
            points={k:(x,y,.5*x+.4*y) for k,(x,y,z) in points.items()}
        truths={}; handles={}
        for sheet,(u,v) in PLANES.items():
            if case=="two_views" and sheet=="C":continue
            sx=-1 if case=="mirror_declared" and sheet=="C" else 1
            dx,dy=ORIGINS[sheet]
            def project(p):return (dx+sx*1000*p[AXES.index(u)],dy+1000*p[AXES.index(v)])
            doc=ezdxf.new("R2010");doc.units=4
            page=doc.modelspace(); marks={}; annotation={}
            for i,line in enumerate(["DRAWING SET: XYZ","REVISION: A","FRAME: X FORWARD, Y PORT, Z UP. ORIGIN: AFT PERPENDICULAR / CENTERLINE / BASELINE.",
                    "PROJECTION: U="+("-" if sx<0 else "+")+u+" V=+"+v,"PAPER UNIT: mm","PLOT SCALE: 1:1"]):
                put(page,line,(dx+100*i,dy-700-80*i))
            for i,(key,p) in enumerate(points.items()):
                raw=list(project(p))
                if case=="inconsistent" and sheet=="C" and key=="P4":
                    raw[0]+=135.  # Only the repeated Y observation disagrees.
                anchor=page.add_point((*raw,0.))
                delta=(173.,191.); pos=(raw[0]+delta[0],raw[1]+delta[1]); text=put(page,"DATUM O" if key=="O" else "LANDMARK "+key,pos)
                marks[key]=anchor.dxf.handle
                if case=="missing_leader" and sheet=="C" and key=="P4":continue
                leader=page.add_leader([tuple(raw),(raw[0]+95.,pos[1]),pos],
                         dxfattribs={"annotation_type":0,"annotation_handle":text.dxf.handle})
                annotation[key]={"point":anchor.dxf.handle,"text":text.dxf.handle,"leader":leader.dxf.handle}
            features={}
            if sheet=="A":
                # Two real LINE entities in the plan view. Height is intentionally absent.
                for role,i,j in (("lower","P1","P3"),("upper","P2","P4")):
                    e=page.add_line(project(points[i]),project(points[j])); features[role]=e.dxf.handle
            source=path/(sheet+".dxf");doc.saveas(source)
            truths[sheet]={"axes":[u,v],"signs":[sx,1],"origin_paper_mm":[dx,dy],"sha256":hashlib.sha256(source.read_bytes()).hexdigest()}
            handles[sheet]={"points":marks,"links":annotation,"geometry":features}
        check=[]
        for t in (.23,.61,.83):
            for s in (.13,.52,.87):
                lo,hi=points["P1"],points["P2"]
                check.append([1+3*t,lo[1]+.3*t+s*(hi[1]-lo[1]),lo[2]+s*(hi[2]-lo[2])])
        truth={"fixture":case,"vessel_m":points,"papers":truths,"independent_holdout_surface_m":check,
               "notes":"Holdout samples are analytic surface-interior points; they are not input DXF entities or fitted correspondences."}
        (base/"truth").mkdir(exist_ok=True); (base/"truth"/(case+".json")).write_text(json.dumps(truth,indent=2)+"\n")
        (base/"custody").mkdir(exist_ok=True); (base/"custody"/(case+".json")).write_text(json.dumps(handles,indent=2)+"\n")
    assert (base/"sources/positive/A.dxf").read_bytes()==(base/"sources/raise_upper/A.dxf").read_bytes()


if __name__=="__main__":
    generate(HERE)
