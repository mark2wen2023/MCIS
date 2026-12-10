"""给各个智能体登记实际安装的离线 Skill 命令，避免依赖登录 shell 的 PATH；登记的时候查一遍同名的技能谁生效。
登记入口不替手册另写一套做法：它的说明（name、description、when_to_use）从安装里的 SKILL.md 原样抄过来，
选路径、权限、回执怎么读都以那份手册为准。

宿主和它找技能的目录。同名的技能先找到的生效：用户级的排在项目级的前面。
  codex    项目 .agents/skills；用户 ~/.agents/skills
  claude   项目 .claude/skills（这个目录没被信任过时，项目级的技能不加载）；用户 ~/.claude/skills
  zcode    项目 .zcode/skills、.agents/skills；用户 ~/.zcode/skills、~/.agents/skills
  hermes   只认用户级 ~/.hermes/skills
  qoder    只认用户级 ~/.qoder/skills（它的命令行和 IDE 还认不认项目级的目录、叫什么，没有核实）
codex 和 zcode 都读项目里的 .agents/skills：给 codex 登记的那一份，zcode 也读得到。
别的宿主用 --skills-dir 自己指定目录。登记只写新文件：同一个位置上已经有内容不同的文件，不覆盖，报出来。"""
import argparse
import json
from pathlib import Path, PurePosixPath
import shlex
import subprocess

# 登记入口里列出的子命令 → scripts/ 下的脚本（和 entrypoint.py 的 COMMANDS 一致）
COMMANDS = ("route → route_drawings.py（判图种、分流）", "hull → lines_plan.py（型线图整船）", "arrangement-read → arrangement_read.py（读布置图）",
            "arrangement-find → arrangement_find.py（按位置找图元）", "arrangement → arrangement.py（布置表 → 装配）", "grade → grade_by_use.py（按用途定级）",
            "note → delivery_note.py（交付说明：给评审人的一页）",
            "reconstruct → research_workflow.py（只给原图的自动路径：出局部片体）", "plan → plan_drawings.py", "workflow → agent_workflow.py",
            "preflight / seal / run / verify → independent_cli.py")
# 宿主 → 它找技能的目录：project 是项目级的（相对项目根，前面的优先），user 是用户级的（相对用户主目录，前面的优先）
HOSTS = {"codex": dict(project=(".agents/skills",), user=(".agents/skills",)),
         "claude": dict(project=(".claude/skills",), user=(".claude/skills",), note="项目级的技能只在这个项目被信任过以后才加载"),
         "zcode": dict(project=(".zcode/skills", ".agents/skills"), user=(".zcode/skills", ".agents/skills",)),
         "hermes": dict(project=(), user=(".hermes/skills",), note="只认用户级的目录，不读项目里的", always=True),
         "qoder": dict(project=(), user=(".qoder/skills",), note="只认用户级的目录，不读项目里的（这一条没有核实）", always=True)}
CLIENTS = {name: dirs["project"][0] for name, dirs in HOSTS.items() if dirs["project"]}     # 兼容以前的写法：宿主名 → 它找技能的第一个项目级目录
PROJECT_HOSTS = ("codex", "claude", "zcode")                                                 # 不指定宿主时登记给这几个（都读项目里的目录）
NAME = "ship-reconstruction"


class Kept(FileExistsError):
    """那个位置上已经有内容不同的登记：保留原文件，没有写。"""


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


def skill_text(command, manual):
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
`{manual / "SKILL.md"}`（它引用的说明在同目录 `references/`，请求包的格式在 `{manual / "schemas"}`）。不要修改安装里的代码。

启动命令：`{command}`。子命令和手册里 `python scripts/<脚本>` 的对应（参数相同）：{"；".join(COMMANDS)}；`selftest` 是自检（只用合成图）。

- 先按手册“先选路径”判断该走哪条路。要整船船壳、或者图纸里有完整型值表时，不要直接跑默认的 `reconstruct`——它出的是带证据的局部片体，不是整船。
- 跑完先读回执：0 完成，10 部分（有写明的弱项或假设），4 缺证、阻塞或待确认（没有模型：原因在回执的 `blocked` 里），1 失败。
- 人工审核记录只能由人审批；不可自填审批，不可自行封存。不要读取其他项目或查找参考模型答案。
- 交付以前按用途定级（`grade`），按定到的那一级说。
- 研究成果不是工程模型：不能用于正式的结构计算、事故定量或实船物理计算。
"""


def checked_dir(value):
    """自己指定的目录：相对项目根（或用户主目录），不往上走。"""
    p = PurePosixPath(str(value).replace("\\", "/"))
    if p.is_absolute() or not p.parts or any(part in ("", ".", "..") for part in p.parts):
        raise ValueError("登记目录要写成相对项目根的目录，例如 .cursor/skills 或 .zcode/skills")
    return Path(*p.parts)


def places(host, project=None, home=None):
    """某个宿主找技能的全部位置，按生效的先后排（先找到的同名技能生效）：[(SKILL.md 的路径, 级别, 在哪个目录)]。"""
    home = Path(home or Path.home())
    out = [(home / d / NAME / "SKILL.md", "user", f"~/{d}") for d in HOSTS[host]["user"]]
    return out + [(Path(project) / d / NAME / "SKILL.md", "project", d) for d in HOSTS[host]["project"]] if project else out


def survey(project=None, home=None, text=None):
    """每个宿主里同名的技能哪一份生效：第一份找得到的。text 是这次安装的登记内容——生效的那一份和它逐字相同，才算这次安装的生效。
    没有登记、登记了却被用户级的另一份遮住，都如实说。只读，不写任何文件。"""
    rows = []
    for host, dirs in HOSTS.items():
        found = next((place for place in places(host, project, home) if place[0].is_file()), None)
        level = {None: None, "user": "用户级", "project": "项目级"}
        note = dirs.get("note")
        if found is None:
            said = "没有同名的技能" + (f"；{note}" if note and dirs.get("always") else "")
        elif text is not None and found[0].read_text(encoding="utf-8") == text:
            said = f"生效的是本次安装的（{level[found[1]]} {found[2]}）" + (f"；{note}" if note and (dirs.get("always") or found[1] == "project") else "")
        else:
            said = (f"生效的是{level[found[1]]}的另一份（{found[2]}），不是本次安装的" +
                    ("——项目里登记的那一份排在它后面，不生效" if found[1] == "user" else "") + (f"；{note}" if note and dirs.get("always") else ""))
        rows.append(dict(host=host, effective=None if not found else str(found[0]), scope=found[1] if found else None, where=found[2] if found else None,
                         ours=bool(found and text is not None and found[0].read_text(encoding="utf-8") == text), said=said))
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
    return binary, skill_text(shlex.quote(str(binary)), manual)


def target(client, skills_dir, scope, project, home):
    """登记入口该写到哪：返回 (SKILL.md 的路径)。"""
    if client is not None:
        dirs = HOSTS[client]["user"] if scope == "user" else HOSTS[client]["project"]
        if not dirs:
            raise ValueError(f"{client} 只认用户级的技能目录：登记要用 --scope user（它不读项目里的目录）")
        return (home if scope == "user" else Path(project)) / dirs[0] / NAME / "SKILL.md"
    return (home if scope == "user" else Path(project)) / checked_dir(skills_dir) / NAME / "SKILL.md"


def register(project, launcher, client=None, skills_dir=None, scope="project", home=None):
    """写一份登记入口，返回它的路径。client 是宿主名（见 HOSTS），skills_dir 是自己指定的目录（相对项目根或用户主目录）；两个只能给一个。
    scope：project 写在项目里（缺省）；user 写在用户目录里（只认用户级的宿主必须用它）。已有的同样内容不重写；内容不同抛 Kept，原文件不动。"""
    if (client is None) == (skills_dir is None):
        raise ValueError("登记要么给宿主名（" + "、".join(HOSTS) + "），要么给目录")
    if client is not None and client not in HOSTS:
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
    return "\n".join(f"{r['host']:<7} {r['said']}" + (f"：{r['effective']}" if r["effective"] else "") for r in rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--project", required=True, type=Path, help="项目目录（必须已经存在）")
    p.add_argument("--launcher", required=True, type=Path)
    p.add_argument("--client", action="append", default=[], choices=sorted(HOSTS), help=f"给哪个宿主登记（可以给多个）；不给就是读项目级目录的那几个：{'、'.join(PROJECT_HOSTS)}")
    p.add_argument("--skills-dir", help="自己指定放登记入口的目录，例如 .cursor/skills、.zcode/skills")
    p.add_argument("--scope", default="project", choices=("project", "user"), help="写在项目里（缺省）还是用户目录里；hermes、qoder 只认用户级")
    p.add_argument("--check", action="store_true", help="只查不写：列出每个宿主里同名的技能哪一份生效")
    a = p.parse_args()
    project = a.project.resolve()
    if not project.is_dir():
        p.error(f"项目目录不存在：{project}")
    if a.skills_dir and a.client:
        p.error("--client 和 --skills-dir 只能给一个")
    try:
        if not a.check:
            for client in a.client or PROJECT_HOSTS:
                print(f"{client}: {register(project, a.launcher, client=None if a.skills_dir else client, skills_dir=a.skills_dir, scope=a.scope)}")
        rows = survey(None if a.scope == "user" else project, text=entry(a.launcher)[1])
    except (ValueError, Kept, RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"登记没有完成：{exc}")
    print("同名技能谁生效：")
    print(show(rows))
    wanted = a.client or (PROJECT_HOSTS if not a.skills_dir else [])
    shadowed = [r["host"] for r in rows if r["host"] in wanted and not r["ours"]]
    if shadowed:                                                     # 要登记给它的宿主里，生效的不是这一份：退出码 3，话已经列在上面
        raise SystemExit(3)
