"""Independently check that an RC2 approval never authorises the new assembly."""
import json
import shutil
import subprocess
import sys
from pathlib import Path


def main(rc2_run, candidate, target):
    target.mkdir(exist_ok=False)
    shutil.copytree(rc2_run/"inputs",target/"inputs")
    shutil.copyfile(rc2_run/"request.json",target/"request.json")
    run=subprocess.run([sys.executable,str(candidate/"scripts/independent_cli.py"),"run",
                        "--request",str(target/"request.json"),"--out",str(target/"out")],
                       capture_output=True,text=True,timeout=120)
    result=json.loads((target/"out/result.json").read_bytes())
    record=dict(command=run.args,exit=run.returncode,stdout=run.stdout,stderr=run.stderr,
                status=result["status"],diagnostic=result["diagnostic"],asset_count=len(result["assets"]),
                s6_invoked=result["s6_manifest"] is not None)
    (target/"check.json").write_text(json.dumps(record,indent=2,ensure_ascii=False))
    assert run.returncode==4 and record["status"]=="blocked" and not record["asset_count"]
    assert not record["s6_invoked"] and "approval_sha256" in str(record["diagnostic"])


if __name__=="__main__":
    main(*[Path(x).resolve() for x in sys.argv[1:]])
