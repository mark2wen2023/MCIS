"""用封存病例核对实际 GLB 三角网格、原图句柄及装配索引。"""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import sys

import ezdxf
import run as qa


def prepare(first, dest):
    dest.mkdir(exist_ok=False, parents=True)
    for name, expected, kind, text, sheet in qa.read(Path(__file__).with_suffix(".json")):
        target = dest / name
        shutil.copytree(first / "J-control/inputs", target / "inputs")
        request = qa.read(first / "J-control/request.json")
        changes = []
        notes = [(sheet, text)]
        if kind == "revision":
            notes.append(("plan", "版次 A：DECK7 已批准安装"))
        for filename, message in notes:
            path = target / "inputs" / (filename + ".dxf")
            doc = ezdxf.readfile(path)
            layout = doc.modelspace()
            if kind == "nested":
                outer = doc.blocks.new("CONSTRAINT_CONTAINER")
                inner = doc.blocks.new("NOTE_CONTAINER")
                ref = outer.add_blockref(inner.name, (0, 0))
                entity = ref.add_attrib("REMARK", message, (0, 0))
                layout.add_blockref(outer.name, (22, 31))
            else:
                pos = (19, 41)
                entity = layout.add_text(message, dxfattribs={"insert": pos, "height": .12})
                if kind == "leader":
                    contour = next(iter(layout.query("LWPOLYLINE")))
                    tip = tuple(contour.vertices())[0]
                    leader = layout.add_leader([tip, pos], dxfattribs={"annotation_type": 3})
                    leader.dxf.annotation_handle = entity.dxf.handle
            changes.append({"file":filename,"handle":entity.dxf.handle,"text":message})
            doc.saveas(path)
        qa.historical.derive(target,request,"no-other-changes")
        qa.save(target/"request.json",request)
        qa.save(target/"derivation.json",{"changes":changes, "expected":expected})
    qa.save(dest/"sha.json",{p.relative_to(dest).as_posix():qa.sha(p) for p in sorted(dest.rglob("*")) if p.is_file()})


def execute(skill, first, frozen, out):
    out.mkdir(exist_ok=False, parents=True)
    for name, digest in qa.read(frozen/"sha.json").items():
        if qa.sha(frozen/name) != digest:
            raise ValueError("封存输入发生变化")
    reference = qa.meshes(first/"J-control/out")["mda/assembly.glb"]["geometry"]["structure_DECK7"]["mesh_sha256"]
    def trial(row):
        name, expected, *_ = row
        dst = out/name
        shutil.copytree(frozen/name,dst)
        codes = []
        for cmd in ("seal","run","verify"):
            args = [] if cmd=="verify" else ["--request",str(dst/"request.json")]
            if cmd!="seal":
                args += ["--out",str(dst/"out")]
            codes.append(qa.historical.run_cmd([sys.executable,str(skill/"scripts/independent_cli.py"),cmd,*args],skill,dst/cmd))
        report = qa.assess({"id":name,"expected":expected},dst,codes,reference)
        qa.save(dst/"readback.json",report)
        return {"case":name,"expected":expected,"codes":codes,"passed":report["passed"],"deck":report["installed_deck"]}
    with ThreadPoolExecutor(3) as pool: rows=list(pool.map(trial,qa.read(Path(__file__).with_suffix(".json"))))
    qa.save(out/"results.json",rows)
    return int(any(not row["passed"] for row in rows))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("prepare","execute"))
    p.add_argument("--first",required=True,type=Path)
    p.add_argument("--frozen",required=True,type=Path)
    p.add_argument("--out",type=Path)
    a=p.parse_args()
    if a.action=="prepare":
        prepare(a.first.resolve(),a.frozen.resolve())
    else:
        sys.exit(execute(Path(__file__).resolve().parents[2],a.first.resolve(),a.frozen.resolve(),a.out.resolve()))
