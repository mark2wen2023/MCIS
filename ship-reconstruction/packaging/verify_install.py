"""Replay a packaged synthetic drawing through the installed console in a fresh directory."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.absolute()
    out.mkdir(parents=True, exist_ok=False)
    python = args.python.absolute()
    cli = python.parent/"ship-reconstruction"
    fixture = out/"fixture"
    shutil.copytree(args.fixture, fixture)
    records = []
    def run(name, command, expected):
        started = time.monotonic()
        proc = subprocess.run(command, cwd=out, capture_output=True)
        (out/(name+".stdout")).write_bytes(proc.stdout)
        (out/(name+".stderr")).write_bytes(proc.stderr)
        records.append({"step":name, "argv":list(map(str,command)), "exit":proc.returncode,
                        "seconds":round(time.monotonic()-started,3)})
        (out/"commands.json").write_text(json.dumps(records,indent=2))
        if proc.returncode not in expected:
            raise SystemExit(f"{name} returned {proc.returncode}; see {out}")
        return proc
    run("environment", [python, "-c", "import json,sys,platform,shutil;from importlib import metadata;import igl.copyleft.cgal as cgal;print(json.dumps(dict(executable=sys.executable,prefix=sys.prefix,base_prefix=sys.base_prefix,python=sys.version,platform=platform.platform(),machine=platform.machine(),packages={d.metadata['Name']:d.version for d in metadata.distributions()},cgal=cgal.__file__,dwg2dxf=shutil.which('dwg2dxf'),oda=shutil.which('ODAFileConverter')),indent=2))"], {0})
    run("preflight",[cli,"preflight"],{0})
    run("plan",[cli,"plan",fixture/"inputs","--out",out/"plan"],{0})
    review_dir=out/"workflow"
    run("workflow_unapproved",[cli,"workflow",fixture/"inputs","--out",review_dir],{4})
    assert json.loads((review_dir/"receipt.json").read_bytes())["status"]=="needs_confirmation"
    run("seal",[cli,"seal","--request",fixture/"request.json"],{0})
    result_dir=out/"result"
    actual=run("run",[cli,"run","--request",fixture/"request.json","--out",result_dir],{0,10})
    run("verify",[cli,"verify","--out",result_dir],{0})
    result=json.loads((result_dir/"result.json").read_bytes())
    assert result["status"] in ("complete","partial") and result["exit_code"]==actual.returncode
    assert result["engineering_approved"] is False and result["formal_calculation_authorized"] is False
    glbs={}
    for row in result["assets"]:
        if row["path"].endswith(".glb"):
            data=(result_dir/row["path"]).read_bytes()
            assert data[:4]==b"glTF" and len(data)==int.from_bytes(data[8:12],"little")
            h=hashlib.sha256(data).hexdigest()
            assert h==row["sha256"]
            glbs[row["path"]]=h
    assert glbs
    (out/"summary.json").write_text(json.dumps({"status":result["status"],"research_only":True,"models":glbs},indent=2))


if __name__=="__main__":
    main()
