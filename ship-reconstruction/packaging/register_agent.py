"""给各个智能体登记实际安装的离线 Skill 命令，避免依赖登录 shell 的 PATH；登记的时候查一遍同名的技能按文件系统上的登记谁排在前面。
登记入口不替手册另写一套做法：它的说明（name、description、when_to_use）从安装里的 SKILL.md 原样抄过来，
选路径、权限、回执怎么读都以那份手册为准；里面写着这次安装的身份（版本、源码提交、包指纹、指纹），拿它对“宿主加载的是不是这一份”。

宿主、它找技能的目录、同名的技能谁排在前面（2026-12-11 按各家文档核对；文档地址见 packaging/offline-install-guide.md 的“宿主读哪里、依据什么”）：
  codex       项目 .agents/skills（从当前目录往上到仓库根）；用户 ~/.agents/skills。同名的两个不合并、都可能列出来，哪一个被调用文档没有写明
  claude      企业管理策略 > 用户 ~/.claude/skills > 项目 .claude/skills（“Enterprise over personal, and personal over project”）；策略目录这里不查
  zcode       用户 ~/.zcode/skills、~/.agents/skills 排在项目 .zcode/skills、.agents/skills 的前面。先后取自 ZCode 自带的配置指南（用户级优先，同一级里 .zcode 在 .agents 之前）；
              公开文档只说同名的只加载一个、没说是哪一个。排在最前的“显式配置的技能根”和插件自带的技能这里不查
  hermes      项目 .hermes/skills、.agents/skills > 用户 ~/.hermes/skills > external_dirs；项目级的目录只在项目被信任过（hermes skills trust）以后才读，
              项目根是有 .git 的最近一层目录；每个配置文件（profile）有自己的技能目录
  qoder-ide   项目 .qoder/skills 排在用户 ~/.qoder/skills 的前面（改了要重启 IDE 才刷新）
  qoder-cli   用户 ~/.qoder/skills 排在项目 .qoder/skills 的前面（运行中要 /skills reload；qoder 是它的别名）
codex 和 zcode 都读项目里的 .agents/skills：给 codex 登记的那一份，zcode 也读得到。

这里查的只是文件系统：哪个位置上有哪一份登记。宿主在运行的时候是不是真的加载了它，取决于信任、策略、配置文件、启用状态，
这个脚本核不了——每一行都这么写着；文档没写明先后的宿主（codex）两处各有一份、只有一部分是这次安装的时只说“说不清”，不猜。要核“实际加载的是哪一份”，
用 --loaded 把宿主自己报告的入口路径交给它比内容和指纹。别的宿主用 --skills-dir 自己指定目录。登记只写新文件：同一个位置上已经有内容不同的文件，不覆盖，报出来。"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shlex
import subprocess

# 登记入口里列出的子命令 → scripts/ 下的脚本（和 entrypoint.py 的 COMMANDS 一致）
COMMANDS = ("route → route_drawings.py（判图种、分流）", "hull → lines_plan.py（型线图整船）", "fallback → fallback.py（高精度路径走不完时的备用几何建模，最多定到视觉展示）", "arrangement-read → arrangement_read.py（读布置图）",
            "arrangement-find → arrangement_find.py（按位置找图元）", "arrangement → arrangement.py（布置表 → 装配）", "grade → grade_by_use.py（按用途定级）",
            "note → delivery_note.py（交付说明：给评审人的一页）", "preview → preview.py（图纸预览）", "identity → identity.py（报出这次安装的身份）",
            "reconstruct → research_workflow.py（只给原图的自动路径：出局部片体）", "plan → plan_drawings.py", "workflow → agent_workflow.py",
            "preflight / seal / run / verify → independent_cli.py")
# 宿主 → 它找技能的目录和先后的依据。project 是项目级的（相对项目根，前面的优先），user 是用户级的（相对用户主目录，前面的优先）；
# first 是文档说的哪一级排在前面（None 是文档没有写明）；unverified 是这里核不了、要说清楚的（claude 的企业管理策略比两级都靠前，列在那里，这里不查）；
# git_root 是“项目根 = 往上第一层带 .git 的目录”（hermes 的文档），没有 .git 的目录不是项目根、项目级的目录不读
HOSTS = {"codex": dict(project=(".agents/skills",), user=(".agents/skills",), first=None,
                       unverified="同名的两个技能不合并、都可能列出来，哪一个被调用文档没有写明；从当前目录往上每一层都扫，这里只看了项目目录这一层；"
                                  "启用和隐式调用（config.toml 的 [[skills.config]]）、管理员级 /etc/codex/skills 没有查"),
         "claude": dict(project=(".claude/skills",), user=(".claude/skills",), first="user",
                        unverified="企业管理策略里的同名技能排在最前面，这里不查；--add-dir 加进来的目录、账号里和同步来的技能没有查"),
         "zcode": dict(project=(".zcode/skills", ".agents/skills"), user=(".zcode/skills", ".agents/skills"), first="user",
                       unverified="工作区里从当前目录往上每一层都扫（深的优先），这里只看了项目目录这一层；显式配置的技能根、插件自带的技能、"
                                  "按路径停用（config.json 里的 enable）和技能总开关（skills.enabled），这里都没有查"),
         "hermes": dict(project=(".hermes/skills", ".agents/skills"), user=(".hermes/skills",), first="project", git_root=True,
                        unverified="项目级的目录只在项目被信任过（hermes skills trust）以后才读；skills.project_discovery 关掉时整个不读；"
                                   "每个配置文件（profile）有自己的技能目录；external_dirs 没有查"),
         "qoder-ide": dict(project=(".qoder/skills",), user=(".qoder/skills",), first="project", unverified="改了技能要重启 IDE 才刷新；启用状态文档没有写"),
         "qoder-cli": dict(project=(".qoder/skills",), user=(".qoder/skills",), first="user",
                           unverified="新会话启动时才发现（运行中要 /skills reload）；/skills 要有管理员权限并打开技能支持才用得上；状态（on、name-only、off）可能被策略或 --settings 锁住，没有核实")}
ALIASES = {"qoder": "qoder-cli"}
PROJECT_HOSTS = ("codex", "claude", "zcode")                                                 # 不指定宿主时登记给这几个
NAME = "ship-reconstruction"


def canonical(host):
    return ALIASES.get(host, host)


class Kept(FileExistsError):
    """那个位置上已经有内容不同的登记：保留原文件，没有写。"""


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def manual_dir(python):
    """安装好的包根：手册 SKILL.md 和它引用的 references/ 在它下面。"""
    out = subprocess.run([str(python), "-c", "import ship_reconstruction_skill; print(list(ship_reconstruction_skill.__path__)[0])"], check=True, capture_output=True, text=True)
    return Path(out.stdout.strip())


def front_matter(text):
    """手册开头 --- 之间的那几行 key: value。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    head = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep and not key[:1].isspace():
            head[key.strip()] = value.strip()
    return head


def identity_of(launcher):
    """问安装的工具它的身份（`<启动命令> identity`）。这个安装没有这个命令、或者答的不是 skill-identity/1，返回 None。"""
    try:
        run = subprocess.run([str(launcher), "identity"], capture_output=True, text=True, timeout=120)
        data = json.loads(run.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return data if run.returncode == 0 and isinstance(data, dict) and data.get("schema") == "skill-identity/1" else None


def identity_text(identity):
    """登记入口里写的身份：版本、源码提交、包指纹、轮包指纹、手册和脚本的指纹、安装时的自检。哪一样没有就写“没有记录”。"""
    if not identity:
        return "这个安装没有 identity 命令，身份没有记录"
    install = identity.get("install") or {}
    package = install.get("package") or {}
    said = lambda what, value: f"{what} {value}" if value else f"{what}没有记录"      # noqa: E731
    test = install.get("selftest")
    tested = ("自检没有记录" if not test else "自检没有跑" if isinstance(test, str) else
              f"安装时自检退出码 {test['exit']}" if isinstance(test, dict) and "exit" in test else "自检没有记录")
    return "；".join([said("版本", identity.get("skill_version")), said("源码提交", package.get("source_commit")), said("包指纹", package.get("fingerprint")),
                      said("轮包指纹", package.get("wheel_sha256")), said("手册指纹", identity.get("manual_sha256")),
                      said("脚本指纹", identity.get("scripts_sha256")), tested])


def skill_text(command, manual, identity=None):
    head = front_matter((manual / "SKILL.md").read_text(encoding="utf-8"))
    missing = [key for key in ("name", "description") if not head.get(key)]
    if missing:
        raise RuntimeError(f"安装里的手册开头缺少 {'、'.join(missing)}")
    when = f"\nwhen_to_use: {head['when_to_use']}" if head.get("when_to_use") else ""
    return f"""---
name: {head['name']}
description: {head['description']}{when}
---

本文件是登记入口，安装时生成，只指向本机的实际安装。选路径的做法、各工具的说明和全部约束以安装包里的手册为准，先读它：
`{manual / "SKILL.md"}`（它引用的说明在同目录 `references/`，请求包的格式在 `{manual / "schemas"}`）。不要修改安装里的代码。手册较长，先定位当前任务的小节，读取截断时按需分段，不要反复整篇加载。

本次安装的身份：{identity_text(identity)}（`{command} identity` 随时可以再报一遍）。验收对账时拿它核“宿主加载的入口、实际运行的工具、安装的候选是不是同一个”；登记在文件系统上不等于宿主加载了它。

启动命令：`{command}`。子命令和手册里 `python scripts/<脚本>` 的对应（参数相同）：{"；".join(COMMANDS)}；`selftest` 是自检（只用合成图）。

- 先按手册“先选路径”判断该走哪条路。要整船船壳、或者图纸里有完整型值表时，不要直接跑默认的 `reconstruct`——它出的是带证据的局部片体，不是整船。
- 跑完先读回执：0 完成，10 部分（有写明的弱项或假设），4 缺证、阻塞或待确认（没有模型：原因在回执的 `blocked` 里），1 失败。
- 人工审核记录只能由人审批；不可自填审批，不可自行封存。不要读取其他项目或查找参考模型答案。
- 有模型时交付以前按用途定级（`grade`），按定到的那一级说；最终阻塞且无模型、无成功运行时按手册生成阻塞说明（`note`），不造空定级、不计建模成功。
- 交付前按 `{manual / "references" / "use-classes.md"}` 的“交付目录怎么摆、怎么核”从交付根核验，保留工具生成的原分项清单，不自行重写。
- 研究成果不是工程模型：不能用于正式的结构计算、事故定量或实船物理计算。
"""


def checked_dir(value):
    """自己指定的目录：相对项目根（或用户主目录），不往上走。"""
    p = PurePosixPath(str(value).replace("\\", "/"))
    if p.is_absolute() or not p.parts or any(part in ("", ".", "..") for part in p.parts):
        raise ValueError("登记目录要写成相对项目根的目录，例如 .cursor/skills 或 .zcode/skills")
    return Path(*p.parts)


def git_root(path):
    """往上第一层带 .git 的目录（worktree 的 .git 是文件，也算）；没有就是 None。"""
    p = Path(path).resolve()
    for q in (p, *p.parents):
        if (q / ".git").exists():
            return q
    return None


def places(host, project=None, home=None):
    """某个宿主找技能的全部位置：[(SKILL.md 的路径, 级别, 在哪个目录)]。文档写明先后的按先后排；没有写明的（codex）用户级写在前面，只是列出，不代表先后。
    项目级的位置以项目根为准：hermes 只认有 .git 的最近一层目录当项目根，这个目录往上没有 .git 时它的项目级位置一个都不算。"""
    dirs = HOSTS[canonical(host)]
    home = Path(home or Path.home())
    user = [(home / d / NAME / "SKILL.md", "user", f"~/{d}") for d in dirs["user"]]
    base = (git_root(project) if dirs.get("git_root") else Path(project)) if project else None
    proj = [(base / d / NAME / "SKILL.md", "project", d) for d in dirs["project"]] if base else []
    return proj + user if dirs["first"] == "project" else user + proj


def survey(project=None, home=None, text=None, loaded=None, versions=None):
    """每个宿主里同名的技能，按文件系统上的登记谁排在前面。text 是这次安装的登记内容——哪一份和它逐字相同，哪一份才是这次安装的。
    只读，不写任何文件。loaded 是宿主自己报告“加载了”的入口路径 {宿主: 路径}，逐个比内容和指纹；versions 是记下的宿主版本 {宿主: (版本, 配置文件)}。
    ours：True 找到的都是这次安装的（文档写明先后的，排在前面的是）；False 不是（或者根本没有）；None 文档没写明先后的宿主几处各有一份、只有一部分是这次安装的——说不清，不猜。
    每一行都写明：这里查的只是文件系统，宿主实际加载了没有核不了（runtime_verified 一律 False）。"""
    rows = []
    level = {"user": "用户级", "project": "项目级"}
    for host, dirs in HOSTS.items():
        found = [place for place in places(host, project, home) if place[0].is_file()]
        same = [bool(text is not None and place[0].read_text(encoding="utf-8") == text) for place in found]
        tail = "；宿主实际加载了没有，这里核不了——" + dirs["unverified"]
        if dirs.get("git_root") and project is not None and git_root(project) is None:
            tail += "；这个目录往上没有 .git，hermes 不把它当项目根，写在它里面的登记 hermes 读不到"
        undetermined = False
        if not found:
            first, ours, said = None, False, "没有同名的技能" + tail
        else:
            first = found[0]
            listed = "、".join(f"{level[p[1]]} {p[2]}" for p in found)
            if dirs["first"] is None and len(found) > 1 and 0 < sum(same) < len(found):
                undetermined, ours = True, None
                said = f"几处各有一份同名的技能（{listed}），先后文档没有写明，其中只有一部分是本次安装的：说不清哪一份会被加载" + tail
            elif dirs["first"] is None:
                ours = same[0]
                said = (f"找到的同名技能都是本次安装的（{listed}）" if ours else f"找到的同名技能都不是本次安装的（{listed}）") + tail
            elif same[0]:
                ours, said = True, f"按文件系统上的登记，排在前面的是本次安装的（{level[first[1]]} {first[2]}）" + tail
            else:
                ours = False
                behind = first[1] == "user" and any(p[1] == "project" and s for p, s in zip(found, same))
                said = f"按文件系统上的登记，排在前面的是{level[first[1]]}的另一份（{first[2]}），不是本次安装的" + ("——项目里登记的那一份排在它后面" if behind else "") + tail
        row = dict(host=host, level="filesystem", runtime_verified=False, precedence_documented=dirs["first"] is not None,
                   first_found=None if not first else str(first[0]), scope=first[1] if first else None, where=first[2] if first else None,
                   ours=ours, undetermined=undetermined, said=said,
                   found=[dict(path=str(p[0]), scope=p[1], where=p[2], sha256=sha(p[0]), ours=s) for p, s in zip(found, same)])
        if versions and host in versions:
            row["host_version"] = list(versions[host])
        if loaded and host in loaded:
            path = Path(loaded[host])
            row["loaded"] = dict(path=str(path), exists=path.is_file(), sha256=sha(path) if path.is_file() else None,
                                 ours=bool(text is not None and path.is_file() and path.read_text(encoding="utf-8") == text))
        rows.append(row)
    return rows


def entry(launcher):
    """这次安装的登记内容：先确认启动命令能预检、安装里有手册。返回 (启动命令的绝对路径, 内容)。"""
    binary = launcher.absolute()
    test = subprocess.run([binary, "preflight"], check=True, capture_output=True, text=True)
    if json.loads(test.stdout)["status"] != "ready":
        raise RuntimeError("所选安装环境未通过预检")
    manual = manual_dir(binary.parent / "python")
    if not (manual / "SKILL.md").is_file():
        raise RuntimeError(f"安装里找不到手册：{manual / 'SKILL.md'}")
    return binary, skill_text(shlex.quote(str(binary)), manual, identity_of(binary))


def target(client, skills_dir, scope, project, home):
    """登记入口该写到哪：返回 SKILL.md 的路径。宿主名的写在它这个级别读的第一个目录里（见 HOSTS）；自己指定目录的照给。"""
    if client is not None:
        return (home if scope == "user" else Path(project)) / HOSTS[canonical(client)][scope][0] / NAME / "SKILL.md"
    return (home if scope == "user" else Path(project)) / checked_dir(skills_dir) / NAME / "SKILL.md"


def register(project, launcher, client=None, skills_dir=None, scope="project", home=None):
    """写一份登记入口，返回它的路径。client 是宿主名（见 HOSTS），skills_dir 是自己指定的目录（相对项目根或用户主目录）；两个只能给一个。
    scope：project 写在项目里（缺省）；user 写在用户目录里。已有的同样内容不重写；内容不同抛 Kept，原文件不动。"""
    if (client is None) == (skills_dir is None):
        raise ValueError("登记要么给宿主名（" + "、".join(HOSTS) + "），要么给目录")
    if client is not None and canonical(client) not in HOSTS:
        raise ValueError(f"不认识的宿主：{client}（认识的是 {', '.join(HOSTS)}；别的宿主用 --skills-dir 指定目录）")
    if scope not in ("project", "user"):
        raise ValueError("级别只有 project（写在项目里）和 user（写在用户目录里）")
    spec = target(client, skills_dir, scope, project, Path(home or Path.home()))
    content = entry(launcher)[1]
    if spec.exists():
        if spec.read_text(encoding="utf-8") != content:
            raise Kept(f"现有登记不同，保留原文件：{spec}")
    else:
        spec.parent.mkdir(parents=True, exist_ok=True)
        with spec.open("x", encoding="utf-8") as stream:
            stream.write(content)
    return spec


def show(rows):
    out = []
    for r in rows:
        v = r.get("host_version")
        version = ("［版本 " + v[0] + ("，配置文件 " + v[1] if v[1] else "") + "］") if v else ""
        line = f"{r['host']:<10}{version}{r['said']}" + (f"：{r['first_found']}" if r["first_found"] else "")
        if r.get("loaded"):
            l = r["loaded"]
            line += "；宿主自己报告加载的入口：" + (l["path"] + f"（sha256 {l['sha256'][:16]}…）" + ("，就是本次安装的登记" if l["ours"] else "，和本次安装的登记不同")
                                                   if l["exists"] else "（文件不存在）")
        out.append(line)
    return "\n".join(out)


def pair(text):
    """命令行里的 宿主=值：返回 (宿主, 值)；写法不对抛 ValueError。"""
    host, sep, value = str(text).partition("=")
    if not sep or not host or not value or canonical(host) not in HOSTS:
        raise ValueError(f"要写成 宿主=值（宿主是 {'、'.join(HOSTS)}），给的是 {text!r}")
    return canonical(host), value


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--project", required=True, type=Path, help="项目目录（必须已经存在）")
    p.add_argument("--launcher", required=True, type=Path)
    p.add_argument("--client", action="append", default=[], choices=sorted([*HOSTS, *ALIASES]), help=f"给哪个宿主登记（可以给多个）；不给就是读项目级目录的那几个：{'、'.join(PROJECT_HOSTS)}")
    p.add_argument("--skills-dir", help="自己指定放登记入口的目录，例如 .cursor/skills、.zcode/skills")
    p.add_argument("--scope", default="project", choices=("project", "user"), help="写在项目里（缺省）还是用户目录里")
    p.add_argument("--check", action="store_true", help="只查不写：列出每个宿主里同名的技能按文件系统上的登记谁排在前面")
    p.add_argument("--loaded", action="append", default=[], metavar="宿主=路径",
                   help="宿主自己报告加载了的入口（SKILL.md 的路径）：逐个比内容和指纹。写法 宿主=路径，可以给多个")
    p.add_argument("--host-version", action="append", default=[], metavar="宿主=版本[:配置文件]",
                   help="记下宿主的版本（和配置文件名）：写法 宿主=版本[:配置文件]，可以给多个。只记录，不替你查")
    p.add_argument("--json", action="store_true", help="结果写成 JSON（给验收记录用）")
    a = p.parse_args()
    project = a.project.resolve()
    if not project.is_dir():
        p.error(f"项目目录不存在：{project}")
    if a.skills_dir and a.client:
        p.error("--client 和 --skills-dir 只能给一个")
    try:
        loaded = dict(pair(x) for x in a.loaded)
        versions = {h: (v.partition(":")[0], v.partition(":")[2]) for h, v in (pair(x) for x in a.host_version)}
        missing = [x for x in loaded.items() if not Path(x[1]).is_file()]
        if missing:
            raise ValueError("宿主报告加载的入口文件不存在：" + "、".join(f"{h} → {v}" for h, v in missing))
        if not a.check:
            for client in a.client or PROJECT_HOSTS:
                print(f"{client}: {register(project, a.launcher, client=None if a.skills_dir else client, skills_dir=a.skills_dir, scope=a.scope)}")
        rows = survey(project, text=entry(a.launcher)[1], loaded=loaded, versions=versions)
    except (ValueError, Kept, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"登记没有完成：{exc}")
    if a.json:
        print(json.dumps(dict(level="filesystem", runtime_verified=False, note="只查了文件系统上的登记；宿主实际加载了没有核不了。loaded 是宿主自己报告的入口（--loaded），这里只比了内容和指纹",
                              loaded_reported=sorted(loaded), rows=rows), ensure_ascii=False, indent=1))
    else:
        print("同名技能按文件系统上的登记谁排在前面（宿主实际加载了没有，每一行都写着核不了）：")
        print(show(rows))
    wanted = [canonical(c) for c in a.client] or (PROJECT_HOSTS if not a.skills_dir else [])
    not_ours = [r["host"] for r in rows if r["host"] in wanted and r["ours"] is not True]      # 排在前面的不是这一份，或者说不清
    loaded_other = [r["host"] for r in rows if r.get("loaded") and not r["loaded"]["ours"]]
    if not_ours or loaded_other:                                                  # 退出码 3，话已经列在上面
        raise SystemExit(3)
