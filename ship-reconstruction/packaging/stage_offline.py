"""Build an offline install context from already approved, hash-locked wheel files."""
import argparse
from email.parser import BytesParser
import hashlib
from pathlib import Path
import re
import shutil
import zipfile


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--platform",choices=["linux-amd64-cp313","macos-arm64-cp313"],required=True)
    p.add_argument("--wheelhouse",type=Path,required=True)
    p.add_argument("--wheel",type=Path,required=True)
    p.add_argument("--sha256",required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    script=Path(__file__).resolve()
    lock=script.parents[1]/"references"/(a.platform+".lock")
    expected=set(re.findall(r"--hash=sha256:([a-f0-9]{64})",lock.read_text()))
    candidates=list(a.wheelhouse.glob("*.whl"))
    selected=[path for path in candidates if sha(path) in expected]
    if not expected or len(selected)!=len(expected) or {sha(f) for f in selected}!=expected:
        p.error("当前平台依赖轮包缺失、重复或指纹不符")
    if sha(a.wheel)!=a.sha256:
        p.error("Skill wheel 与预先指定的指纹不符")
    with zipfile.ZipFile(a.wheel) as z:
        meta=BytesParser().parsebytes(z.read(next(name for name in z.namelist() if name.endswith(".dist-info/METADATA"))))
    if meta["Name"]!="ship-reconstruction-skill":
        p.error("指定 wheel 不属于船舶重建 Skill")
    a.out.mkdir(parents=True,exist_ok=False)
    wheels=a.out/"wheels"
    wheels.mkdir()
    for path in [*selected,a.wheel]:
        shutil.copyfile(path,wheels/path.name)
    shutil.copyfile(lock,a.out/"runtime.lock")
    (a.out/"project.lock").write_text(f"{meta['Name']}=={meta['Version']} --hash=sha256:{a.sha256}\n")
    if a.platform=="linux-amd64-cp313":
        shutil.copyfile(script.with_name("Dockerfile"),a.out/"Dockerfile")
    files=sorted(f for f in a.out.rglob("*") if f.is_file())
    (a.out/"SHA256SUMS").write_text("".join(f"{sha(f)}  {f.relative_to(a.out)}\n" for f in files))


if __name__=="__main__":
    main()
