"""Installed launcher. Keep production script paths, interpreter and exit statuses intact."""
import os
from pathlib import Path
import sys

# 子命令 → scripts/ 下的脚本，参数和脚本相同。前三条是原证据链；后面几条是判图种、型线图整船、备用几何建模、读布置图、按位置找图元、装配、按用途定级、交付说明、图纸预览、自检、报身份
COMMANDS = {"plan": "plan_drawings.py", "reconstruct": "research_workflow.py", "workflow": "agent_workflow.py",
            "route": "route_drawings.py", "hull": "lines_plan.py", "fallback": "fallback.py", "arrangement-read": "arrangement_read.py",
            "arrangement-find": "arrangement_find.py", "arrangement": "arrangement.py", "grade": "grade_by_use.py", "note": "delivery_note.py", "preview": "preview.py",
            "selftest": "selftest.py", "identity": "identity.py"}
ORIGINAL = ("preflight", "plan", "reconstruct", "workflow", "seal", "run", "verify")     # 原来的七个子命令：帮助里的次序不变


def target(args):
    """(要执行的脚本在 scripts/ 下的名字, 去掉子命令以后的参数)；只是问帮助时脚本是 None。
    preflight、seal、run、verify 和没列到的词都交给 independent_cli.py（它自己报不认识的子命令）。"""
    if args[:1] in (["-h"], ["--help"]) or not args:
        return None, args
    if args[0] in COMMANDS:
        return COMMANDS[args[0]], args[1:]
    return "independent_cli.py", args


def main():
    root = Path(__file__).resolve().parent
    script, rest = target(sys.argv[1:])
    if script is None:
        print("ship-reconstruction {" + ",".join(dict.fromkeys(ORIGINAL + tuple(COMMANDS))) + "} [options]")
        print("Use COMMAND --help for the exact drawing and review contract.")
        return 0
    os.execv(sys.executable, [sys.executable, str(root / "scripts" / script), *rest])


if __name__ == "__main__":                 # 装成命令 ship-reconstruction 以后用不到这一段；直接按脚本路径运行时（例如自检）用
    raise SystemExit(main())
