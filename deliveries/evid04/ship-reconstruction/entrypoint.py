"""Installed launcher. Keep production script paths, interpreter and exit statuses intact."""
import os
from pathlib import Path
import sys


def main():
    root = Path(__file__).resolve().parent
    args = sys.argv[1:]
    if args[:1] in (["-h"], ["--help"]) or not args:
        print("ship-reconstruction {preflight,plan,reconstruct,workflow,seal,run,verify} [options]")
        print("Use COMMAND --help for the exact drawing and review contract.")
        return 0
    commands = {"reconstruct": "research_workflow.py", "plan": "plan_drawings.py", "workflow": "agent_workflow.py"}
    if args[0] in commands:
        target = root / "scripts" / commands[args[0]]
        args = args[1:]
    else:
        target = root / "scripts" / "independent_cli.py"
    os.execv(sys.executable, [sys.executable, str(target), *args])
