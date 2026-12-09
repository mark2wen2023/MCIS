"""离线安装包的安装程序（解压以后在包根目录运行）。

  python3.13 install.py --venv /绝对路径/新环境 [--agent-project /项目目录] [--no-selftest] [--selftest-out /绝对路径/新目录]

  依次做：核包内每个文件的摘要 → 查平台和 Python 版本 → 建全新环境，从包内的 wheelhouse 离线安装（逐个核对指纹、pip check、预检）
  → 自检（只用合成图）→（可选）在指定的项目里给智能体登记。任何一步不过就停，退出码是那一处的；安装失败时保留日志和已经建的目录，
  重试要换一个新的环境路径。不需要联网，不改动这个包以外的任何已有安装。"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys

PLATFORMS = {("darwin", "arm64"): "macos-arm64-cp313", ("linux", "x86_64"): "linux-amd64-cp313"}


def run(argv, capture=False):
    """跑一个子进程，返回 (退出码, 标准输出)。不过时把它自己的退出码往上交，不另报一层错。"""
    proc = subprocess.run([str(x) for x in argv], capture_output=capture, text=capture)
    return proc.returncode, proc.stdout


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--venv", type=Path, required=True, help="新的环境目录（还不能存在）")
    p.add_argument("--agent-project", type=Path, help="顺带在这个项目里给智能体登记（codex 和 claude 两种位置）；自检通过以后才登记")
    p.add_argument("--agent-skills-dir", action="append", default=[], metavar="相对目录", help="再多登记到一个自己指定的目录（相对项目根，可给多个），例如 .zcode/skills")
    p.add_argument("--no-selftest", action="store_true", help="装完不跑自检")
    p.add_argument("--selftest-out", type=Path, help="自检的输出目录（还不能存在）；不给就是环境目录旁边的 <环境目录>-selftest")
    a = p.parse_args()
    root = Path(__file__).resolve().parent
    bad = []
    try:
        lines = (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        bad = [name for expected, name in (line.split("  ", 1) for line in lines)
               if not (root / name).is_file() or hashlib.sha256((root / name).read_bytes()).hexdigest() != expected]
    except (OSError, ValueError):
        lines = []
    if not lines:
        p.error("安装包的 SHA256SUMS 缺失、是空的或格式不对")
    if bad:
        p.error("安装包文件摘要不符：" + "、".join(bad[:5]))
    key = PLATFORMS.get((sys.platform, platform.machine()))
    if not key or sys.version_info[:2] != (3, 13) or sys.implementation.name != "cpython":
        p.error("需要已锁定的 macOS arm64 或 Linux x86_64 CPython 3.13")
    if not (root / "wheelhouse" / key).is_dir():
        p.error("这个包里没有本平台的依赖轮包：" + key)
    venv = a.venv.absolute()
    if venv.exists():
        p.error(f"环境目录已经存在，要换一个新的：{venv}")
    wheels = list((root / "dist").glob("*.whl"))
    if len(wheels) != 1:
        p.error("这个包的 dist/ 里应当正好有一个 Skill 轮包")
    wheel = wheels[0]
    setup = root / "ship-reconstruction" / "packaging"
    print(f"1/3 从包内离线安装到 {venv} …", flush=True)
    code, _ = run([sys.executable, setup / "install_wheel.py", "--venv", venv, "--wheel", wheel,
                   "--sha256", hashlib.sha256(wheel.read_bytes()).hexdigest(), "--wheelhouse", root / "wheelhouse" / key])
    if code:
        print(f"安装没有完成（退出码 {code}）。日志和已经建出来的目录都保留着；重试请换一个新的环境路径。", file=sys.stderr)
        return code
    launcher = venv / "bin" / "ship-reconstruction"
    code, where = run([venv / "bin" / "python", "-c", "import ship_reconstruction_skill; print(list(ship_reconstruction_skill.__path__)[0])"], capture=True)
    if code:
        return code
    result = dict(venv=str(venv), launcher=str(launcher), manual=str(Path(where.strip()) / "SKILL.md"), platform=key, wheel=wheel.name,
                  research_only=True, engineering_approved=False)
    if a.no_selftest:
        result["selftest"] = "没有跑（--no-selftest）"
    else:
        out = (a.selftest_out or venv.with_name(venv.name + "-selftest")).absolute()
        print(f"2/3 自检（只用合成图）→ {out} …", flush=True)
        code, report = run([launcher, "selftest", "--out", out], capture=True)
        print(report.strip())
        result["selftest"] = str(out / "selftest.json")
        result["selftest_exit"] = code
        if code:
            print(f"自检没有全部和已知答案一致（退出码 {code}）：看 {out / 'selftest.md'} 里结果为“不一致”的项。", file=sys.stderr)
            print(json.dumps(result, ensure_ascii=False, indent=1))
            return code
    if a.agent_project:
        print(f"3/3 在项目里登记：{a.agent_project.resolve()} …", flush=True)
        places = [("--client", client) for client in ("codex", "claude")] + [("--skills-dir", d) for d in a.agent_skills_dir]
        for flag, value in places:
            code, _ = run([sys.executable, setup / "register_agent.py", "--project", a.agent_project.resolve(), flag, value, "--launcher", launcher])
            if code:
                print("给智能体登记没有完成：已有的不同内容不会被覆盖。", file=sys.stderr)
                return code
        result["agent_project"] = str(a.agent_project.resolve())
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
