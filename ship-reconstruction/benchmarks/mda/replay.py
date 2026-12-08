"""Run the frozen CLI regressions and actual C/D assembly cases, retaining all receipts."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def run_all(skill, evidence, attempt):
    run = evidence / attempt
    run.mkdir(exist_ok=False)
    def invoke(label, args, env=None):
        start = time.monotonic()
        proc = subprocess.run([sys.executable, *map(str,args)], cwd=skill, text=True, capture_output=True,
                              timeout=900, env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1",**(env or {})})
        row = dict(argv=proc.args, cwd=str(skill), seconds=time.monotonic()-start, exit=proc.returncode,
                   stdout=proc.stdout, stderr=proc.stderr)
        (run/(label+".json")).write_text(json.dumps(row,ensure_ascii=False,indent=2))
        return proc.returncode

    def scenario(name):
        case=run/name
        shutil.copytree(evidence/"inputs"/name,case)
        req=case/"request.json"
        shutil.copyfile(case/"submitted.json",req)
        cli=skill/"scripts/independent_cli.py"
        return [invoke(name+"-"+verb,[cli,verb,*args]) for verb,args in
                [("seal",["--request",req]),("run",["--request",req,"--out",case/"out"]),("verify",["--out",case/"out"])]]
    tasks = {name:(lambda n=name:scenario(n)) for name in ["C-shifted-three","D-common-three","positive-deck"]}
    tasks.update(core=lambda:invoke("core",["-m","unittest","discover","-s","tests","-v"]),
                 audit=lambda:invoke("audit",["-m","unittest","-v","test_research_asset_audit"],{"PYTHONPATH":"benchmarks/s6"}),
                 scorer=lambda:invoke("scorer",["scripts/run_assertion_tests.py","protocol/test_score_a13.py"]),
                 blackbox=lambda:invoke("blackbox",[evidence/"external-kit/recheck.py","--skill",skill,"--out",run/"blackbox","--jobs","2"]))
    with ThreadPoolExecutor(4) as pool:
        futures={name:pool.submit(fn) for name,fn in tasks.items()}
        result={name:f.result() for name,f in futures.items()}
    (run/"exits.json").write_text(json.dumps(result,indent=2))
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("evidence",type=Path)
    p.add_argument("attempt")
    args=p.parse_args()
    print(run_all(Path(__file__).resolve().parents[2],args.evidence.resolve(),args.attempt))
