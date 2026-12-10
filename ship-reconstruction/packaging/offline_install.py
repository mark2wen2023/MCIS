"""离线安装包的安装程序（解压以后在包根目录运行）。

  python3.13 install.py --venv /绝对路径/新环境 [--expect-fingerprint <包指纹>]
                        [--agent-project /项目目录 [--agents codex,claude,zcode] [--agent-skills-dir 相对目录 …] [--user-scope]]
                        [--selftest-out /绝对路径/新目录] [--log /日志文件]

依次做，任何一步不过就停，退出码是那一处的；最后总打出一段 JSON（做成了什么、卡在哪、日志在哪）：
  0 参数    先把参数核一遍——环境目录、自检的输出目录都不能已经存在，要登记的项目必须已经存在。这时候什么都还没建
  1 完整性  包里每个文件和 SHA256SUMS 比；dist/ 里的轮包，名字和指纹要和 PACKAGE.json 记的一样；给了 --expect-fingerprint 时，
            还要和从另外的渠道拿到的“包指纹”对得上（见 verify_package.py）
  2 平台    已锁定的 macOS arm64 或 Linux x86_64 CPython 3.13
  3 安装    建全新环境，从包内的 wheelhouse 离线安装（逐个核对指纹、pip check、预检）
  4 自检    只用合成图，每一步和已知答案比
  5 登记    在指定的项目里给智能体写登记入口——自检通过以后才登记；每个宿主里同名的技能谁生效，一并列出

日志：每一步的说明、命令、标准输出、标准错误都写进日志文件（缺省是环境目录旁边的 <环境目录>.install.log）。装不上、自检不过，都看它。
装不上时已经建出来的目录和日志都保留；重试要换一个新的环境路径。不需要联网，不改动这个包以外的任何已有安装；
登记只写新文件，那个位置上已经有内容不同的文件就不动它。

登记给谁（--agents，缺省 codex,claude,zcode）：codex 写 .agents/skills，claude 写 .claude/skills，zcode 写 .zcode/skills。
hermes、qoder 只认用户目录里的技能目录（~/.hermes/skills、~/.qoder/skills），要登记给它们得再加 --user-scope——这会写进用户目录。
用户目录里已经装着同名的技能时它优先，项目里这一份在那个宿主里不生效：安装程序会指出来（退出码 3），不覆盖那一份。

退出码：0 装好、自检全过、登记的都生效；2 参数写错或安装包不对（什么都还没建）；3 登记没有完成或被遮住（环境已经装好）；
        其他是自检、安装那一步自己的退出码。"""
import argparse
import importlib.util
import json
import os
import platform
import subprocess
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import verify_package as VP                                       # noqa: E402 —— 和安装程序放在包根目录的同一个目录里

PLATFORMS = {("darwin", "arm64"): "macos-arm64-cp313", ("linux", "x86_64"): "linux-amd64-cp313"}
HOSTS = ("codex", "claude", "zcode", "hermes", "qoder")
USER_ONLY = ("hermes", "qoder")                                   # 只认用户目录里的技能目录的宿主


class Stop(Exception):
    """某一步没有完成：code 是它的退出码，said 是给人和智能体看的一句话。"""
    def __init__(self, code, said):
        super().__init__(said)
        self.code, self.said = code, said


class Log:
    """日志文件：每一步的说明、命令、标准输出、标准错误都追加进去。"""
    def __init__(self, path):
        self.path = Path(path)
        self.file = self.path.open("a", encoding="utf-8")

    def note(self, text, show=False):
        line = f"[{time.strftime('%H:%M:%S')}] {text}"
        self.file.write(line + "\n")
        self.file.flush()
        if show:
            print(line, flush=True)

    def command(self, argv):
        self.file.write("$ " + " ".join(map(str, argv)) + "\n")

    def output(self, name, text):
        if text:
            self.file.write(f"--- {name} ---\n{text if text.endswith(chr(10)) else text + chr(10)}")

    def run(self, argv):
        """跑一个子进程：命令和输出记进日志。返回 (退出码, 标准输出)。"""
        self.command(argv)
        proc = subprocess.run([str(x) for x in argv], capture_output=True, text=True)
        self.output("标准输出", proc.stdout)
        self.output("标准错误", proc.stderr)
        self.note(f"退出码 {proc.returncode}")
        return proc.returncode, proc.stdout


def existing_ancestor(path):
    """path 往上第一层已经存在的目录：它写不进去，path 就建不了。"""
    p = Path(path)
    while not p.exists() and p.parent != p:
        p = p.parent
    return p


def check_args(a):
    """第 0 步：参数先核一遍，这时候什么都还没建。有问题抛 Stop(2)。
    返回 (环境目录, 自检的输出目录, 项目目录或 None, 要登记的宿主, 日志路径)。"""
    said = []
    venv = a.venv.absolute()
    out = (a.selftest_out or venv.with_name(venv.name + "-selftest")).absolute()
    project = a.agent_project.resolve() if a.agent_project else None
    agents = [x.strip() for x in a.agents.split(",") if x.strip()] if a.agents else list(HOSTS[:3])
    if venv.exists():
        said.append(f"环境目录已经存在，要换一个新的：{venv}")
    ancestor = existing_ancestor(venv)
    if not ancestor.is_dir():
        said.append(f"环境目录放的地方不是一个目录：{ancestor}")
    elif not os.access(ancestor, os.W_OK):
        said.append(f"环境目录建不了：{ancestor} 写不进去（换个放得了的位置）")
    if not a.no_selftest and out.exists():
        said.append(f"自检的输出目录已经存在，要换一个新的：{out}")
    if a.agent_skills_dir and not a.agent_project:
        said.append("--agent-skills-dir 要和 --agent-project 一起给（它是相对项目根的目录）")
    for d in a.agent_skills_dir:
        if not d or d.startswith(("/", "~")) or any(x in ("", ".", "..") for x in d.replace("\\", "/").split("/")):
            said.append(f"--agent-skills-dir 要写成相对项目根的目录，例如 .zcode/skills：给的是 {d}")
    if project is not None:
        if not project.is_dir():
            said.append(f"--agent-project 给的项目目录不存在：{project}（先把项目建好，再登记）")
        if a.no_selftest:
            said.append("自检通过以后才给智能体登记：--agent-project 不能和 --no-selftest 一起用。先装（--no-selftest），"
                        "事后再用 python3.13 ship-reconstruction/packaging/register_agent.py 登记")
    bad = [x for x in agents if x not in HOSTS]
    if bad:
        said.append(f"--agents 里有不认识的宿主：{'、'.join(bad)}（认识的是 {'、'.join(HOSTS)}）")
    if not a.agent_project and (a.agents or a.agent_skills_dir or a.user_scope):
        said.append("--agents、--agent-skills-dir、--user-scope 要和 --agent-project 一起给")
    if any(x in USER_ONLY for x in agents) and not a.user_scope:
        said.append(f"{'、'.join(x for x in agents if x in USER_ONLY)} 只认用户目录里的技能目录：要登记给它，再加 --user-scope（这会写进用户目录）")
    if said:
        raise Stop(2, "参数不对，什么都还没做：\n- " + "\n- ".join(said))
    log = Path(a.log).absolute() if a.log else venv.with_name(venv.name + ".install.log")
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8"):
            pass
    except OSError as exc:
        raise Stop(2, f"日志写不了：{log}（{exc}）") from exc
    return venv, out, project, agents, log


def integrity(root, a):
    """第 1、2 步：包对不对、平台对不对。包不对是输入的问题（退出码 2），不是程序失败。"""
    try:
        info = VP.verify(root, a.expect_fingerprint)
    except VP.Bad as exc:
        raise Stop(2, str(exc)) from exc
    key = PLATFORMS.get((sys.platform, platform.machine()))
    if not key or sys.version_info[:2] != (3, 13) or sys.implementation.name != "cpython":
        raise Stop(2, "需要已锁定的 macOS arm64 或 Linux x86_64 CPython 3.13"
                     f"（这里是 {sys.platform} {platform.machine()} {sys.implementation.name} {sys.version.split()[0]}）")
    if not (root / "wheelhouse" / key).is_dir():
        raise Stop(2, f"这个包里没有本平台的依赖轮包：wheelhouse/{key}")
    return info, key


def install(root, venv, key, log):
    """第 3 步：建环境、离线安装、预检。没有完成时指明日志在哪，日志和已经建出来的目录都保留。"""
    wheel = next((root / "dist").glob("*.whl"))
    setup = root / "ship-reconstruction" / "packaging"
    print(f"3/5 从包内离线安装到 {venv} …（pip 的输出写在 {log.path}）", flush=True)
    log.note(f"从包内离线安装到 {venv}")
    code, _ = log.run([sys.executable, setup / "install_wheel.py", "--venv", venv, "--wheel", wheel, "--sha256", VP.sha(wheel), "--wheelhouse", root / "wheelhouse" / key])
    if code:
        raise Stop(code, f"安装没有完成（退出码 {code}）。pip 说了什么在日志里：{log.path}；日志和已经建出来的目录都保留着，重试请换一个新的环境路径")
    launcher = venv / "bin" / "ship-reconstruction"
    code, where = log.run([venv / "bin" / "python", "-c", "import ship_reconstruction_skill; print(list(ship_reconstruction_skill.__path__)[0])"])
    if code:
        raise Stop(code, f"装好了，可是导不进 Skill 的包（退出码 {code}）。看日志：{log.path}")
    return launcher, Path(where.strip())


def selftest(launcher, out, log):
    """第 4 步：自检。没有全过时按退出码说原因——不都是“和已知答案不一致”。"""
    print(f"4/5 自检（只用合成图）→ {out} …", flush=True)
    code, report = log.run([launcher, "selftest", "--out", out])
    print(report.strip(), flush=True)
    if not code:
        return
    why = {10: "有核对和已知答案不一致", 4: "预检没过", 1: "自检中途出错", 2: "自检的参数不对"}.get(code, "自检没有全部通过")
    where = f"{out / 'selftest.md'} 里结果为“不一致”的行" if code == 10 else f"{out / 'selftest.md'} 的末尾和 {out / 'logs' / 'error.log'}"
    raise Stop(code, f"自检没有全部和已知答案一致（退出码 {code}）：{why}。看 {where}")


def register(root, launcher, project, agents, skills_dirs, user_scope, log):
    """第 5 步：登记。一个宿主没登记上不影响别的；已有的不同内容不覆盖。返回 (每个宿主的结果, 每个宿主里谁生效)。"""
    RA = load_register(root)
    done = []
    for host, where in [(h, dict(client=h, scope="user" if user_scope and h in USER_ONLY else "project")) for h in agents] + \
                      [(f"目录 {d}", dict(skills_dir=d)) for d in skills_dirs]:
        try:
            spec = RA.register(project, launcher, **where)
            done.append(dict(host=host, path=str(spec), status="written", said="登记好了"))
        except RA.Kept as exc:
            done.append(dict(host=host, path=None, status="kept_other", said=str(exc)))
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            done.append(dict(host=host, path=None, status="failed", said=str(exc)))
        log.note(f"登记 {host}：{done[-1]['status']} {done[-1]['said']}")
    found = []
    try:
        found = RA.survey(project, text=RA.entry(launcher)[1])
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as exc:
        log.note(f"查“谁生效”没有做成：{exc}")
    return done, found


def load_register(root):
    """登记脚本（包里的 ship-reconstruction/packaging/register_agent.py），在安装程序里直接调用它。"""
    path = Path(root) / "ship-reconstruction" / "packaging" / "register_agent.py"
    if not path.is_file():
        raise Stop(2, f"安装包里没有登记脚本：{path}")
    spec = importlib.util.spec_from_file_location("register_agent", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--venv", type=Path, required=True, help="新的环境目录（还不能存在）")
    p.add_argument("--expect-fingerprint", help="从另外的渠道拿到的包指纹（SHA256SUMS 文件自己的 SHA-256），或者放着它的文件")
    p.add_argument("--agent-project", type=Path, help="顺带在这个项目里给智能体登记（自检通过以后才登记；项目必须已经存在）")
    p.add_argument("--agents", default=None, metavar="宿主,宿主", help=f"登记给谁，缺省 codex,claude,zcode；hermes、qoder 要再加 --user-scope（认识的是 {'、'.join(HOSTS)}）")
    p.add_argument("--agent-skills-dir", action="append", default=[], metavar="相对目录", help="再多登记到自己指定的目录（相对项目根，可给多个），例如 .zcode/skills；要和 --agent-project 一起给")
    p.add_argument("--user-scope", action="store_true", help="同意把 hermes、qoder 的登记入口写进用户目录（它们只认那里的技能目录）")
    p.add_argument("--no-selftest", action="store_true", help="装完不跑自检（这时不能同时登记）")
    p.add_argument("--selftest-out", type=Path, help="自检的输出目录（还不能存在）；不给就是环境目录旁边的 <环境目录>-selftest")
    p.add_argument("--log", type=Path, help="日志文件；不给就是环境目录旁边的 <环境目录>.install.log")
    a = p.parse_args(argv)
    root, log = HERE, None
    result = dict(venv=str(a.venv.absolute()), research_only=True, engineering_approved=False)
    try:
        venv, out, project, agents, log_path = check_args(a)
        result.update(venv=str(venv), log=str(log_path))
        info, key = integrity(root, a)
        log = Log(log_path)
        log.note(f"开始：安装包 {root}；包指纹 {info['fingerprint']}" + ("；和外面给的对上了" if info["fingerprint_checked"] else "；没有给 --expect-fingerprint，只核了包内的清单"), show=True)
        result.update(package={k: info[k] for k in ("files", "wheel", "wheel_sha256", "version", "source_commit", "fingerprint", "fingerprint_checked")}, platform=key)
        print("1/5 核对安装包：包里的文件都和清单一致，轮包和 PACKAGE.json 记的一样" + ("，包指纹和外面给的对得上" if info["fingerprint_checked"] else "") + "。", flush=True)
        print(f"2/5 平台：{key}，没问题。", flush=True)
        launcher, manual = install(root, venv, key, log)
        result.update(launcher=str(launcher), manual=str(manual / "SKILL.md"))
        if a.no_selftest:
            result["selftest"] = "没有跑（--no-selftest）"
            print("4/5 自检：没有跑（--no-selftest）。", flush=True)
        else:
            selftest(launcher, out, log)
            result.update(selftest=str(out / "selftest.json"), selftest_exit=0)
        if project is not None:
            print(f"5/5 在项目里登记：{project} …", flush=True)
            log.note(f"在项目里登记：{project}")
            done, found = register(root, launcher, project, agents, a.agent_skills_dir, a.user_scope, log)
            for row in found:
                print(f"  {row['host']:<7} {row['said']}" + (f"：{row['effective']}" if row["effective"] else ""), flush=True)
            result.update(agent_project=str(project), registration=done, discovery=[{k: r[k] for k in ("host", "ours", "scope", "where", "said")} for r in found])
            if [r for r in done if r["status"] != "written"] or [r for r in found if r["host"] in agents and not r["ours"]]:
                result.update(status="installed_not_registered", exit=3)
                log.note("环境装好了，登记没有全部完成", show=True)
                print(json.dumps(result, ensure_ascii=False, indent=1))
                print("环境装好了，可是登记没有全部完成或被遮住（上面逐个宿主写了原因；已有的不同内容不会被覆盖，用户目录里的同名技能优先）。"
                      "补登记：python3.13 ship-reconstruction/packaging/register_agent.py --project <项目> --launcher <启动命令> --client <宿主>", file=sys.stderr)
                log.file.close()
                return 3
        result.update(status="ok", exit=0)
        log.note("完成", show=True)
    except Stop as exc:
        result.update(status="stopped", exit=exc.code, reason=exc.said)
        if log is not None:
            log.note(f"没有完成：{exc.said}")
        print(json.dumps(result, ensure_ascii=False, indent=1))
        print(exc.said + (f"\n完整日志：{log.path}" if log is not None else ""), file=sys.stderr)
        if log is not None:
            log.file.close()
        return exc.code
    except Exception as exc:                                      # noqa: BLE001 —— 安装程序自己出错：不把调用栈甩给人和智能体，栈留在日志里
        result.update(status="failed", exit=1, reason=f"{type(exc).__name__}: {exc}")
        if log is None and "log" in result:
            log = Log(result["log"])
        if log is not None:
            log.note("安装程序自己出错：\n" + traceback.format_exc())
        print(json.dumps(result, ensure_ascii=False, indent=1))
        print(f"安装程序自己出错（{type(exc).__name__}: {exc}）" + (f"，调用栈在日志里：{log.path}" if log is not None else "") + "。已经建出来的目录都保留。", file=sys.stderr)
        if log is not None:
            log.file.close()
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=1))
    log.file.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
