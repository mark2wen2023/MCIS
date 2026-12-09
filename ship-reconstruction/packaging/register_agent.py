"""在指定的新项目中登记实际安装的离线 Skill 命令，避免依赖登录 shell 的 PATH。
登记入口不替手册另写一套做法：它的说明（name、description、when_to_use）从安装里的 SKILL.md 原样抄过来，
选路径、权限、回执怎么读都以那份手册为准。目录按客户端名给（codex、claude），也可以自己指定（--skills-dir），别的宿主同样能登记。"""
import argparse
import json
from pathlib import Path, PurePosixPath
import shlex
import subprocess

# 登记入口里列出的子命令 → scripts/ 下的脚本（和 entrypoint.py 的 COMMANDS 一致）
COMMANDS = ("route → route_drawings.py（判图种、分流）", "hull → lines_plan.py（型线图整船）", "arrangement-read → arrangement_read.py（读布置图）",
            "arrangement-find → arrangement_find.py（按位置找图元）", "arrangement → arrangement.py（布置表 → 装配）", "grade → grade_by_use.py（按用途定级）", "note → delivery_note.py（交付说明：给评审人的一页）", "note → delivery_note.py（交付说明：给评审人的一页）",
            "reconstruct → research_workflow.py（只给原图的自动路径：出局部片体）", "plan → plan_drawings.py", "workflow → agent_workflow.py",
            "preflight / seal / run / verify → independent_cli.py")
CLIENTS = {"codex": ".agents/skills", "claude": ".claude/skills"}     # 客户端名 → 它找技能的目录（相对项目根）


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

本文件是项目级登记入口，安装时生成，只指向本机的实际安装。选路径的做法、各工具的说明和全部约束以安装包里的手册为准，先读它：
`{manual / "SKILL.md"}`（它引用的说明在同目录 `references/`，请求包的格式在 `{manual / "schemas"}`）。不要修改安装里的代码。

启动命令：`{command}`。子命令和手册里 `python scripts/<脚本>` 的对应（参数相同）：{"；".join(COMMANDS)}；`selftest` 是自检（只用合成图）。

- 先按手册“先选路径”判断该走哪条路。要整船船壳、或者图纸里有完整型值表时，不要直接跑默认的 `reconstruct`——它出的是带证据的局部片体，不是整船。
- 人工审核记录只能由人审批；不可自填审批，不可自行封存。不要读取其他项目或查找参考模型答案。
- 跑完先读回执：0 完成，10 部分（有写明的弱项或假设），4 缺证、阻塞或待确认，1 失败。交付以前按用途定级（`grade`），按定到的那一级说。
- 研究成果不是工程模型：不能用于正式的结构计算、事故定量或实船物理计算。
"""


def checked_dir(value):
    """自己指定的目录：相对项目根，不往上走。"""
    p = PurePosixPath(str(value).replace("\\", "/"))
    if p.is_absolute() or not p.parts or any(part in ("", ".", "..") for part in p.parts):
        raise ValueError("登记目录要写成相对项目根的目录，例如 .cursor/skills 或 .zcode/skills")
    return Path(*p.parts)


def register(project, launcher, client=None, skills_dir=None):
    binary = launcher.absolute()
    if (client is None) == (skills_dir is None):
        raise ValueError("登记要么给客户端名（codex、claude），要么给目录")
    if client is not None and client not in CLIENTS:
        raise ValueError(f"不认识的客户端：{client}（认识的是 {', '.join(sorted(CLIENTS))}；别的宿主用 --skills-dir 指定目录）")
    folder = checked_dir(skills_dir) if client is None else Path(CLIENTS[client])
    test = subprocess.run([binary, "preflight"], check=True, capture_output=True, text=True)
    if json.loads(test.stdout)["status"] != "ready":
        raise RuntimeError("所选安装环境未通过预检")
    manual = manual_dir(binary.parent / "python")
    if not (manual / "SKILL.md").is_file():
        raise RuntimeError(f"安装里找不到手册：{manual / 'SKILL.md'}")
    spec = project / folder / "ship-reconstruction" / "SKILL.md"
    content = skill_text(shlex.quote(str(binary)), manual)
    spec.parent.mkdir(parents=True, exist_ok=True)
    if spec.exists():
        if spec.read_text(encoding="utf-8") != content:
            raise FileExistsError(f"现有登记不同，保留原文件：{spec}")
    else:
        with spec.open("x", encoding="utf-8") as stream:
            stream.write(content)
    return spec


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--project", required=True, type=Path)
    p.add_argument("--launcher", required=True, type=Path)
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--client", choices=sorted(CLIENTS), help="按客户端名登记到它找技能的目录")
    where.add_argument("--skills-dir", help="自己指定放登记入口的目录（相对项目根），例如 .cursor/skills、.zcode/skills")
    a = p.parse_args()
    print(register(a.project.resolve(), a.launcher, client=a.client, skills_dir=a.skills_dir))
