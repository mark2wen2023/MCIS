"""核对跨图纵向搜索位置能否命中同名特征的实际引线对象。"""
import argparse
import json
from pathlib import Path
import re
import sys

import ezdxf
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
from cad_input import fingerprint
from s2lib.cad import read
from s2lib.curves import hits
from s4lib.annotations import LayoutIndex


def evaluate(graph,cad):
    result=[]
    for receipt in json.loads((cad/"conversion.json").read_bytes()):
        source=receipt["dxf_sha256"]
        loci=[s for s in graph["longitudinal_search_loci"] if s["target_dxf"]==source]
        if not loci:
            continue
        path=cad/(receipt["source_sha256"]+".dxf")
        if fingerprint(path)!=source:
            raise ValueError("转换件指纹变化")
        data=read(ezdxf.readfile(path))
        idx=LayoutIndex(*[[e for e in data[k] if e["layout"]=="Model"] for k in ("curves","leaders","arrowheads")])
        curves={c["instance"]:c for c in data["curves"] if c["layout"]=="Model"}
        rows=[]
        for label in data["texts"]:
            if label["layout"]!="Model" or not re.fullmatch(r"(?:主)?甲板边线|(?:main)?deckedge",label["n"],re.I):
                continue
            associations=idx.trace(label)
            crossings=[]
            for link in associations:
                for h in link["target_instances"]:
                    c=curves.get(h)
                    if c is None:
                        continue
                    for l in loci:
                        values=hits(l["predicted_paper_x"],np.asarray(c["samples"])[:,:2])
                        if len(values):
                            crossings.append(dict(anchor=l["anchor"],tick_row=l["target_tick_row"],
                                                  curve=h,paper_y=values.tolist()))
            rows.append(dict(label=label["instance"],text=label["text"],links=associations,
                            finite_curve_intersections=crossings))
        result.append(dict(target_dxf=source,search_loci=len(loci),deck_edge_labels=rows,
                           scope="crossings in CAD paper coordinates; view and revision require separate evidence"))
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("graph","cad","out"):p.add_argument(k,type=Path)
    a=p.parse_args()
    a.out.write_text(json.dumps(evaluate(json.loads(a.graph.read_bytes()),a.cad),indent=2,ensure_ascii=False))
