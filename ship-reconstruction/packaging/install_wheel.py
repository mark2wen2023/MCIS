"""Install the independently fingerprinted Skill and platform wheels in a fresh environment."""
import argparse
import hashlib
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
import venv


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--venv", required=True, type=Path)
    p.add_argument("--wheelhouse", required=True, type=Path)
    p.add_argument("--wheel", required=True, type=Path)
    p.add_argument("--sha256", required=True, help="Approved Skill wheel SHA-256")
    args = p.parse_args()
    lock_key = {("darwin", "arm64"): "macos-arm64", ("linux", "x86_64"): "linux-amd64"}.get((sys.platform, platform.machine()))
    if not lock_key or sys.version_info[:2] != (3, 13) or sys.implementation.name != "cpython":
        p.error("需要已锁定的 macOS arm64 或 Linux x86_64 CPython 3.13")
    if args.venv.exists() or not args.wheelhouse.is_dir() or not args.wheel.is_file():
        p.error("需要新环境路径、完整本地依赖目录及实际 Skill wheel")
    if hashlib.sha256(args.wheel.read_bytes()).hexdigest() != args.sha256:
        p.error("Skill wheel 指纹与独立批准值不符")
    lock = Path(__file__).resolve().parents[1]/"references"/(lock_key+"-cp313.lock")
    venv.create(args.venv, with_pip=True)
    python = args.venv.absolute()/"bin"/"python"
    with TemporaryDirectory() as tmp:
        project = Path(tmp)/"project.lock"
        project.write_text(f"ship-reconstruction-skill @ {args.wheel.resolve().as_uri()} --hash=sha256:{args.sha256}\n")
        subprocess.run([python,"-m","pip","--isolated","--disable-pip-version-check","install","--no-index","--no-cache-dir","--require-hashes","--only-binary=:all:",
                        "--find-links",str(args.wheelhouse.resolve()),"-r",str(lock),"-r",str(project)],check=True)
    subprocess.run([python,"-m","pip","check"],check=True)
    return subprocess.run([python.parent/"ship-reconstruction","preflight"]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
