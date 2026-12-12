"""把构建好的 wheel、各平台的依赖轮包、安装程序和手册打成一个离线安装包，并写出 SHA256SUMS。

  python packaging/build_package.py --wheel <轮包> --wheelhouse macos-arm64-cp313=<依赖轮包目录> [--wheelhouse linux-amd64-cp313=<依赖轮包目录> …]
                              --out <新目录> [--source-commit <提交号>]

打包以前先核三件事：轮包的名字对；每个平台的依赖轮包和 references 里那份带哈希的锁逐个对得上（不多、不少、指纹相同）；
轮包里有安装和自检要用的文件（装配工具的 arrangelib、自检脚本、自检用的合成样例和合成图发生器），轮包里的手册和说明与源码逐字节相同。
轮包要在干净的源码快照上按 packaging/README.md 的命令构建。

输出目录的结构：
  SHA256SUMS、使用说明.md、install.py、verify_package.py、PACKAGE.json
  dist/<轮包>
  wheelhouse/<平台>/*.whl
  SKILL.md、references/、schemas/、templates/README.md、benchmarks/fixed-domain/*.md     手册和它引用的说明（给人和智能体读；和轮包里的相同）
  ship-reconstruction/packaging/、ship-reconstruction/references/*.lock    安装程序要用的脚本和锁
另外在输出目录旁边写一个 <包名>.fingerprint：包指纹（SHA256SUMS 文件自己的 SHA-256）。包里的清单没有签名，连清单一起换掉就发现不了；
拿到包的人要用从别的渠道拿到的这个指纹核（verify_package.py、install.py 的 --expect-fingerprint）。"""
import argparse
import hashlib
import json
from email.parser import BytesParser
from pathlib import Path
import re
import shutil
import sys
import zipfile

SOURCE = Path(__file__).resolve().parents[1]
P = "ship_reconstruction_skill/"
# 轮包里必须有、缺了就装不上或者自检跑不了的文件
MUST_SHIP = (P + "entrypoint.py", P + "SKILL.md", P + "scripts/selftest.py", P + "scripts/independent_cli.py", P + "scripts/arrangement.py", P + "scripts/fallback.py",
             P + "scripts/arrangelib/__init__.py", P + "scripts/linesplan/__init__.py", P + "examples/rc1-synthetic/request.json",
             P + "examples/rc1-synthetic/inputs/synthetic-vessel.dxf", P + "tests/synth_arrangement.py", P + "benchmarks/lines-plan/synth_lines_plan.py", P + "references/review-guide.md")
SAME_AS_SOURCE = ("SKILL.md", "entrypoint.py", "scripts/selftest.py", "scripts/delivery_note.py", "scripts/grade_by_use.py", "scripts/arrangement.py", "scripts/lines_plan.py", "scripts/fallback.py", "scripts/route_drawings.py")
PACKAGING = ("install_wheel.py", "register_agent.py", "verify_install.py", "stage_offline.py", "offline-install-guide.md", "build_package.py",
             "Dockerfile", "build-tools.lock", "dependency-roles.md", "README.md")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_wheel(wheel, source):
    with zipfile.ZipFile(wheel) as z:
        names = set(z.namelist())
        meta = BytesParser().parsebytes(z.read(next(n for n in names if n.endswith(".dist-info/METADATA"))))
        if meta["Name"] != "ship-reconstruction-skill":
            raise ValueError("这个 wheel 不是 ship-reconstruction-skill")
        missing = [n for n in sorted(set(MUST_SHIP) | {P + name for name in SAME_AS_SOURCE}) if n not in names]     # 手册和几个入口脚本缺了也不行
        if missing:
            raise ValueError("轮包里缺文件（打包清单 pyproject.toml 没列进去？）：" + ", ".join(missing))
        stale = [n for n in SAME_AS_SOURCE if not (source / n).is_file() or z.read(P + n) != (source / n).read_bytes()]
        refs = sorted(n for n in names if n.startswith(P + "references/") and n.endswith(".md"))
        stale += [n[len(P):] for n in refs if not (source / n[len(P):]).is_file() or z.read(n) != (source / n[len(P):]).read_bytes()]
        if stale:
            raise ValueError("轮包里的这些文件和源码不一样，轮包不是从这份源码构建的：" + ", ".join(stale))
        return meta["Version"], len(names)


def check_wheelhouse(platform, house):
    lock = SOURCE / "references" / (platform + ".lock")
    expected = set(re.findall(r"--hash=sha256:([a-f0-9]{64})", lock.read_text(encoding="utf-8")))
    found = {}
    for path in sorted(house.glob("*.whl")):
        d = sha(path)
        if d in expected:
            found[d] = path
    if not expected or set(found) != expected:
        raise ValueError(f"{platform}：依赖轮包和锁对不上——锁里 {len(expected)} 个，目录里对得上的 {len(found)} 个（缺的、多的或指纹不符的都算）")
    return lock, found


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--wheel", type=Path, required=True)
    p.add_argument("--wheelhouse", action="append", default=[], metavar="平台=目录", help="例如 macos-arm64-cp313=/路径/wheelhouse；可以给多个")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--source-commit", default=None, help="轮包对应的源码提交号，记在 PACKAGE.json 里")
    a = p.parse_args(argv)
    out = a.out.resolve()
    if out.exists():
        p.error("输出目录必须是新的")
    houses = {}
    for item in a.wheelhouse:
        platform, _, path = item.partition("=")
        if not path or platform not in ("macos-arm64-cp313", "linux-amd64-cp313"):
            p.error("--wheelhouse 要写成 平台=目录，平台是 macos-arm64-cp313 或 linux-amd64-cp313")
        houses[platform] = Path(path)
    try:
        version, count = check_wheel(a.wheel, SOURCE)
        locks = {platform: check_wheelhouse(platform, house) for platform, house in houses.items()}
    except (OSError, ValueError, KeyError, StopIteration, zipfile.BadZipFile) as exc:
        p.error(str(exc))
    out.mkdir(parents=True)
    (out / "dist").mkdir()
    shutil.copyfile(a.wheel, out / "dist" / a.wheel.name)
    for platform, (_, found) in locks.items():
        (out / "wheelhouse" / platform).mkdir(parents=True)
        for d, path in found.items():
            shutil.copyfile(path, out / "wheelhouse" / platform / path.name)
    shutil.copyfile(SOURCE / "packaging" / "offline_install.py", out / "install.py")
    shutil.copyfile(SOURCE / "packaging" / "verify_package.py", out / "verify_package.py")
    shutil.copyfile(SOURCE / "packaging" / "offline-install-guide.md", out / "使用说明.md")
    shutil.copyfile(SOURCE / "SKILL.md", out / "SKILL.md")
    for name in ("references", "schemas"):
        (out / name).mkdir()
        for f in sorted((SOURCE / name).iterdir()):
            if f.is_file() and f.suffix in (".md", ".json", ".lock"):
                shutil.copyfile(f, out / name / f.name)
    (out / "templates").mkdir()
    shutil.copyfile(SOURCE / "templates" / "README.md", out / "templates" / "README.md")
    (out / "benchmarks" / "fixed-domain").mkdir(parents=True)              # SKILL.md“同域曲面与跨图取证”一节链接到的说明
    for f in sorted((SOURCE / "benchmarks" / "fixed-domain").glob("*.md")):
        shutil.copyfile(f, out / "benchmarks" / "fixed-domain" / f.name)
    (out / "ship-reconstruction" / "packaging").mkdir(parents=True)
    (out / "ship-reconstruction" / "references").mkdir()
    for name in PACKAGING:
        shutil.copyfile(SOURCE / "packaging" / name, out / "ship-reconstruction" / "packaging" / name)
    for lock in sorted((SOURCE / "references").glob("*-cp313.lock")):
        shutil.copyfile(lock, out / "ship-reconstruction" / "references" / lock.name)
    info = dict(schema="ship-reconstruction-offline-package/1", name="ship-reconstruction-skill", version=version, source_commit=a.source_commit,
                wheel=dict(file=a.wheel.name, sha256=sha(a.wheel), files=count),
                wheelhouses={platform: dict(wheels=len(found), lock_sha256=sha(lock)) for platform, (lock, found) in locks.items()},
                research_only=True, engineering_approved=False)
    (out / "PACKAGE.json").write_text(json.dumps(info, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    files = sorted(f for f in out.rglob("*") if f.is_file())
    (out / "SHA256SUMS").write_text("".join(f"{sha(f)}  {f.relative_to(out).as_posix()}\n" for f in files), encoding="utf-8")
    fingerprint = sha(out / "SHA256SUMS")                              # 包指纹：清单自己的摘要。要交给包外面的人，不放在包里
    (out.with_name(out.name + ".fingerprint")).write_text(f"{fingerprint}  {out.name}\n", encoding="utf-8")
    print(json.dumps(dict(output=out.name, fingerprint=fingerprint, fingerprint_file=out.with_name(out.name + ".fingerprint").name, **info), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
