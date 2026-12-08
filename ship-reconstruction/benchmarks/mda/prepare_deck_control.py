"""Extend the frozen D case with the two existing independently annotated C deck views."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

import ezdxf


def prepare(source, target):
    shutil.copytree(source/"D-common-three", target)
    req = json.loads((target/"submitted.json").read_bytes())
    prototype = source/"M02-explicit-synthetic"
    base = json.loads((prototype/"submitted.json").read_bytes())
    witness = json.loads((target/"control-fit.json").read_bytes())["hull_anchors"]
    # Register actual S4 views plus a 3-D survey register on each sheet.
    # The 2-D projected outlines are still located by S4's own four CONTROL notes.
    for name in ("plan.dxf","side.dxf"):
        doc=ezdxf.readfile(prototype/"inputs"/name)
        model=doc.modelspace()
        frame="FRAME: X FORWARD, Y PORT, Z UP. ORIGIN: AFT TRANSOM / CENTERLINE / BASELINE."
        texts=[(frame,(100,50,0)), ("INSTALL DECK7 IN VESSEL FRAME",(110,50,0))]
        texts.extend((f"PIVOT REGISTER {key}", point) for key,point in witness.items())
        handles=[]
        for text, point in texts:
            ent=model.add_text(text,dxfattribs={"insert":point,"layer":"SYNTHETIC_SURVEY"})
            handles.append(ent.dxf.handle)
        path=target/"inputs"/name
        doc.saveas(path)
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        req["inputs"]["files"].append(dict(path=name,sha256=digest))
        rev=req["review"]
        unit=next(x for x in base["review"]["unit_confirmations"] if x["file"]==name)
        rev["unit_confirmations"].append(unit)
        unit_ref=next(x for x in base["review"]["evidence_refs"] if x["evidence_id"] in unit["evidence_ids"])
        rev["evidence_refs"].append(dict(unit_ref,source_sha256=digest))
        ident="survey-"+name
        rev["evidence_refs"].append(dict(evidence_id=ident,file=name,source_sha256=digest,handles=handles,
                                        locator="Synthetic vessel survey register and explicit deck installation"))
        rev["coordinate_frame"]["evidence_ids"].append(ident)
        rev["views"].append(dict(rev["views"][0],file=name,evidence_ids=[ident]))
    req["execution"]["assumptions"].append("Deck control: drawing-authorised synthetic installation only; weld unknown.")
    canonical=json.dumps(sorted(req["inputs"]["files"],key=lambda r:r["path"]),separators=(",",":"),sort_keys=True)
    req["review"]["bound_bundle_sha256"]=req["inputs"]["bundle_sha256"]=hashlib.sha256(canonical.encode()).hexdigest()
    (target/"submitted.json").write_text(json.dumps(req,indent=2)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("frozen_source",type=Path)
    parser.add_argument("new_target",type=Path)
    args=parser.parse_args()
    prepare(args.frozen_source,args.new_target)
