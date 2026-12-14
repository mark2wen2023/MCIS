"""离线安装包的安装程序（解压以后在包根目录运行）。

  python3.13 install.py --venv /绝对路径/新环境 [--expect-fingerprint <包指纹>]
                        [--agent-project /项目目录 [--agents codex,claude,zcode] [--agent-skills-dir 相对目录 …] [--user-scope]]
                        [--selftest-out /绝对路径/新目录] [--log /日志文件]

依次做，任何一步不过就停，退出码是那一处的；最后总打出一段 JSON（做成了什么、卡在哪、日志在哪）：
  0 参数    先把参数核一遍——环境目录、自检的输出目录都不能已经存在，要登记的项目必须已经存在。这时候什么都还没建
  1 完整性  包里每个文件和 SHA256SUMS 比；dist/ 里的轮包，名字和指纹要和 PACKAGE.json 记的一样；给了 --expect-fingerprint 时，
            清单外的文件（缓存文件也算）是包不对；给了 --expect-fingerprint 时，还要和从另外的渠道拿到的“包指纹”对得上（见 verify_package.py）
  2 平台    已锁定的 macOS arm64 或 Linux x86_64 CPython 3.13
  3 安装    建全新环境，从包内的 wheelhouse 离线安装（逐个核对指纹、pip check、预检）；装上去的是哪一份候选（源码提交、包指纹、轮包指纹）记在
            环境旁边的 <环境目录>.install-identity.json，装好的工具用 `ship-reconstruction identity` 报出来
  4 自检    只用合成图，每一步和已知答案比
  5 登记    在指定的项目里给智能体写登记入口——自检通过以后才登记；每个宿主里同名的技能按文件系统上的登记谁排在前面，一并列出

日志：每一步的说明、命令、标准输出、标准错误都写进日志文件（缺省是环境目录旁边的 <环境目录>.install.log）。装不上、自检不过，都看它。
日志在安装包核过以后才建。核的是没改动过的解压件：环境目录、日志放在包目录外面最稳妥——放在包目录里面也行，可装过以后那个目录里多了文件，就不再是原包了。
日志不能指到包里已有的文件上（清单上的文件和清单自己，比如安装程序自己）：包核过以后再往里写，刚验过的文件就变了。指到了就停，退出码 2，原件没有动、什么都没有建；换成包目录外面的路径，或者包目录里的新文件名。
也不能是环境旁边那份身份记录的路径（<环境目录>.install-identity.json）：装好以后要原样写它。
包还没核过、日志路径还没核过的时候出了错，安装程序不去补开日志；错误和调用栈打在标准错误里。
装不上时已经建出来的目录和日志都保留；重试要换一个新的环境路径。不需要联网，不改动这个包以外的任何已有安装；
登记只写新文件，那个位置上已经有内容不同的文件就不动它。

登记给谁（--agents，缺省 codex,claude,zcode）：每个宿主读哪几个技能目录、同名的技能谁排在前面，按各家的文档写在 register_agent.py 的开头
（codex、zcode 读项目里的 .agents/skills、.zcode/skills；claude 读 .claude/skills，用户级的排在项目级的前面；hermes 读 .hermes/skills、.agents/skills，
项目级的要在项目被信任过以后才读；qoder-ide 和 qoder-cli 都读 .qoder/skills，两级谁在前正好相反；qoder 是 qoder-cli 的别名）。
缺省都写在项目里；要写进用户目录得再加 --user-scope。
登记写在文件系统上，不等于宿主加载了它：信任、策略、配置文件、启用状态这里都核不了，所以只说“按文件系统上的登记谁排在前面”。
排在前面的不是这一次的登记（或者像 codex、zcode 两级并存、文档没写明先后的），退出码 3，已有的不同内容不覆盖。

退出码：0 装好、自检全过、登记的都排在前面；2 参数写错或安装包不对（什么都还没建）；3 登记没有完成，或者排在前面的不是这一次的登记（环境已经装好）；
        其他是自检、安装那一步自己的退出码。"""
import argparse
import contextlib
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
sys.dont_write_bytecode = True                                   # 核的是没改动过的解压件：导入包里的模块不能在包里留下缓存文件（缓存也是清单外的文件）
sys.path.insert(0, str(HERE))
import verify_package as VP                                       # noqa: E402 —— 和安装程序放在包根目录的同一个目录里

PLATFORMS = {("darwin", "arm64"): "macos-arm64-cp313", ("linux", "x86_64"): "linux-amd64-cp313"}
HOSTS = ("codex", "claude", "zcode", "hermes", "qoder-ide", "qoder-cli")
ALIASES = {"qoder": "qoder-cli"}                                   # 以前的写法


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


def same_file_path(a, b):
    """两个（也许还不存在的）路径算不算同一个：按解析以后的写法比，.. 和符号链接都算进去。"""
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def check_args(a):
    """第 0 步：参数先核一遍，这时候什么都还没建。有问题抛 Stop(2)。
    返回 (环境目录, 自检的输出目录, 项目目录或 None, 要登记的宿主, 日志路径)。这里只算出日志路径、不建它：日志等包核过以后才建（open_log）。"""
    said = []
    venv = a.venv.absolute()
    out = (a.selftest_out or venv.with_name(venv.name + "-selftest")).absolute()
    project = a.agent_project.resolve() if a.agent_project else None
    agents = [ALIASES.get(x.strip(), x.strip()) for x in a.agents.split(",") if x.strip()] if a.agents else list(HOSTS[:3])
    if venv.exists():
        said.append(f"环境目录已经存在，要换一个新的：{venv}")
    if identity_path(venv).exists():
        said.append(f"身份记录已经存在，要换一个新的环境路径：{identity_path(venv)}")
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
    log = Path(a.log).absolute() if a.log else venv.with_name(venv.name + ".install.log")
    if a.log and same_file_path(log, identity_path(venv)):              # 装好以后身份记录要原样写在这个路径上：日志先占了它，那一步就写不成
        said.append(f"--log 不能是身份记录的路径（装好以后要写它）：{identity_path(venv)}；换一个日志文件名")
    if said:
        raise Stop(2, "参数不对，什么都还没做：\n- " + "\n- ".join(said))
    return venv, out, project, agents, log


def log_is_a_package_file(root, log):
    """--log 指到包里已有的文件上了吗：清单上的每个文件和清单自己都算。按解析以后的路径比（.. 和符号链接都算进去）；
    日志已经存在的，再比一比是不是同一个文件（硬链接、大小写写得不一样的写法）。日志还不存在，也不是哪个文件的别名，就是没撞上。"""
    try:
        target = log.resolve()                                   # 还不存在的这一段按字面折叠（.. 算进去）；已经存在的跟着符号链接走
    except OSError:                                              # 符号链接成环这一类：留给 open_log 去报“日志写不了”
        return False
    try:
        mine = log.stat()
    except OSError:
        mine = None                                              # 日志还不存在：只比路径
    for path in [root / "SHA256SUMS"] + [root / name for _, name in VP.read_sums(root)]:
        try:
            theirs = path.stat()
        except OSError:
            continue
        if target == path.resolve() or (mine is not None and (mine.st_dev, mine.st_ino) == (theirs.st_dev, theirs.st_ino)):
            return True
    return False


def open_log(log):
    """包核过以后才建日志：环境目录或 --log 可以指到包目录里面，先建日志，包里就多出一个清单外的文件。写不了是参数的问题（退出码 2）。"""
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8"):
            pass
    except OSError as exc:
        raise Stop(2, f"日志写不了：{log}（{exc}）") from exc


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


def identity_path(venv):
    """装上去的是哪一份候选，记在环境旁边（和 <环境目录>.install.log 并排）；装好的工具 `ship-reconstruction identity` 读的就是它。"""
    return Path(venv).with_name(Path(venv).name + ".install-identity.json")


def write_identity(path, info, launcher):
    """装好以后马上写，只写一次（这个文件已经存在时，参数那一步就停了）。源码提交、包指纹、轮包指纹取自核对过的安装包，不是谁自己报的。"""
    data = dict(schema="skill-install-identity/1", installed_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"), launcher=str(launcher),
                package={k: info[k] for k in ("version", "source_commit", "fingerprint", "fingerprint_checked", "wheel", "wheel_sha256")})
    with Path(path).open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    return data


def note_selftest(path, said):
    """把自检的结果补记进身份记录：过了、没过（退出码多少）、没有跑，都照实记。"""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["selftest"] = said
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def selftest(launcher, out, log, record=None):
    """第 4 步：自检。没有全过时按退出码说原因——不都是“和已知答案不一致”。"""
    print(f"4/5 自检（只用合成图）→ {out} …", flush=True)
    code, report = log.run([launcher, "selftest", "--out", out])
    print(report.strip(), flush=True)
    if not code:
        if record is not None:
            note_selftest(record, dict(exit=0, report=str(out / "selftest.json")))
        return
    if record is not None:
        note_selftest(record, dict(exit=code, report=str(out / "selftest.json")))
    why = {10: "有核对和已知答案不一致", 4: "预检没过", 1: "自检中途出错", 2: "自检的参数不对"}.get(code, "自检没有全部通过")
    where = f"{out / 'selftest.md'} 里结果为“不一致”的行" if code == 10 else f"{out / 'selftest.md'} 的末尾和 {out / 'logs' / 'error.log'}"
    raise Stop(code, f"自检没有全部和已知答案一致（退出码 {code}）：{why}。看 {where}")


def register(root, launcher, project, agents, skills_dirs, user_scope, log):
    """第 5 步：登记。一个宿主没登记上不影响别的；已有的不同内容不覆盖。返回 (每个宿主的结果, 每个宿主里按文件系统上的登记谁排在前面)。"""
    RA = load_register(root)
    done = []
    for host, where in [(h, dict(client=h, scope="user" if user_scope else "project")) for h in agents] + \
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
        log.note(f"查“谁排在前面”没有做成：{exc}")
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
    p.add_argument("--agents", default=None, metavar="宿主,宿主", help=f"登记给谁，缺省 codex,claude,zcode（认识的是 {'、'.join(HOSTS)}；qoder 是 qoder-cli 的别名）")
    p.add_argument("--agent-skills-dir", action="append", default=[], metavar="相对目录", help="再多登记到自己指定的目录（相对项目根，可给多个），例如 .zcode/skills；要和 --agent-project 一起给")
    p.add_argument("--user-scope", action="store_true", help="把登记入口写进用户目录（缺省写在项目里；codex、claude、qoder-cli 是用户级的排在前面）")
    p.add_argument("--no-selftest", action="store_true", help="装完不跑自检（这时不能同时登记）")
    p.add_argument("--selftest-out", type=Path, help="自检的输出目录（还不能存在）；不给就是环境目录旁边的 <环境目录>-selftest")
    p.add_argument("--log", type=Path, help="日志文件；不给就是环境目录旁边的 <环境目录>.install.log（不能是包里已有的文件，也不能是身份记录的路径）")
    a = p.parse_args(argv)
    root, log, log_ready = HERE, None, False
    result = dict(venv=str(a.venv.absolute()), research_only=True, engineering_approved=False)
    try:
        venv, out, project, agents, log_path = check_args(a)
        result.update(venv=str(venv), log=str(log_path))
        info, key = integrity(root, a)
        if log_is_a_package_file(root, log_path):               # 包核过以后才建日志；日志不能落在刚验过的文件上
            raise Stop(2, f"--log 指到了安装包里已有的文件上：{log_path}。包核过以后再往里写日志，刚验过的这个文件就变了。"
                         "换一个包目录外面的路径，或者包目录里的新文件名；原件没有动，什么都没有建，日志也没有建")
        log_ready = True                                           # 完整性和日志路径的保护都过了：从这一步起，日志这条路才是授权过的
        open_log(log_path)
        log = Log(log_path)
        log.note(f"开始：安装包 {root}；包指纹 {info['fingerprint']}" + ("；和外面给的对上了" if info["fingerprint_checked"] else "；没有给 --expect-fingerprint，只核了包内的清单"), show=True)
        result.update(package={k: info[k] for k in ("files", "wheel", "wheel_sha256", "version", "source_commit", "fingerprint", "fingerprint_checked")}, platform=key)
        print("1/5 核对安装包：包里的文件都和清单一致，轮包和 PACKAGE.json 记的一样" + ("，包指纹和外面给的对得上" if info["fingerprint_checked"] else "") + "。", flush=True)
        print(f"2/5 平台：{key}，没问题。", flush=True)
        launcher, manual = install(root, venv, key, log)
        result.update(launcher=str(launcher), manual=str(manual / "SKILL.md"), identity_file=str(identity_path(venv)))
        write_identity(identity_path(venv), info, launcher)            # 装上去的是哪一份候选：记在环境旁边，装好的工具报身份时用
        log.note(f"身份记录：{identity_path(venv)}")
        if a.no_selftest:
            result["selftest"] = "没有跑（--no-selftest）"
            note_selftest(identity_path(venv), "没有跑（--no-selftest）")
            print("4/5 自检：没有跑（--no-selftest）。", flush=True)
        else:
            selftest(launcher, out, log, identity_path(venv))
            result.update(selftest=str(out / "selftest.json"), selftest_exit=0)
        if project is not None:
            print(f"5/5 在项目里登记：{project} …", flush=True)
            log.note(f"在项目里登记：{project}")
            done, found = register(root, launcher, project, agents, a.agent_skills_dir, a.user_scope, log)
            for row in found:
                print(f"  {row['host']:<10} {row['said']}" + (f"：{row['first_found']}" if row["first_found"] else ""), flush=True)
            result.update(agent_project=str(project), registration=done,
                          registration_order=[{k: r[k] for k in ("host", "ours", "undetermined", "scope", "where", "said")} | dict(level="filesystem", runtime_verified=False)
                                              for r in found])
            if [r for r in done if r["status"] != "written"] or [r for r in found if r["host"] in agents and r["ours"] is not True]:
                result.update(status="installed_not_registered", exit=3)
                log.note("环境装好了，登记没有全部完成，或者排在前面的不是这一次的登记", show=True)
                print(json.dumps(result, ensure_ascii=False, indent=1))
                print("环境装好了，可是登记没有全部完成，或者按文件系统上的登记排在前面的不是这一次的登记（上面逐个宿主写了原因；已有的不同内容不会被覆盖）。"
                      "宿主实际加载了没有这里核不了：在宿主里确认它加载的入口以后，用 register_agent.py --check --loaded 宿主=入口路径 比对内容和指纹。"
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
        if log is None and log_ready and "log" in result:                          # 包还没核过、日志路径还没核过的时候出的错，不去补开日志：那条路径还没被授权，可能正是包里的文件
            with contextlib.suppress(OSError):                                     # 日志建不了（写不进去）时，调用栈打在标准错误里
                log = Log(result["log"])
        if log is not None:
            log.note("安装程序自己出错：\n" + traceback.format_exc())
        print(json.dumps(result, ensure_ascii=False, indent=1))
        print(f"安装程序自己出错（{type(exc).__name__}: {exc}）" + (f"，调用栈在日志里：{log.path}" if log is not None else "") + "。已经建出来的目录都保留。", file=sys.stderr)
        if log is None:                                                            # 没有合法打开的日志：调用栈打在标准错误里
            print(traceback.format_exc(), file=sys.stderr)
        if log is not None:
            log.file.close()
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=1))
    log.file.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
