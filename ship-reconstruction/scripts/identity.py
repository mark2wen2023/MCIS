"""报出这次安装的身份，给验收对账用：宿主实际加载的入口、实际运行的工具、安装的候选是不是同一个。
版本取自安装里的 VERSION；源码提交、包指纹、轮包指纹、自检结果取自安装程序写在环境旁边的 <环境目录>.install-identity.json，没有这个文件就如实写没有
（直接从源码目录运行、或者不是经安装程序装的，都没有）；手册、脚本、启动器的指纹是现算的。只读，不写任何文件。"""
import hashlib
import json
import sys
from pathlib import Path

SCHEMA = "skill-identity/1"


def _sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tree_sha(root):
    """一个目录里所有文件的 (相对路径, 指纹)，按路径排好以后整体的指纹；目录不在时是 None。源码目录里的 __pycache__ 不算（装好的包里没有它）。"""
    root = Path(root)
    if not root.is_dir():
        return None
    rows = sorted((p.relative_to(root).as_posix(), _sha(p)) for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    return hashlib.sha256("".join(f"{name}\n{digest}\n" for name, digest in rows).encode("utf-8")).hexdigest()


def record_path(prefix):
    """安装程序写的身份记录：<环境目录>.install-identity.json（和 <环境目录>.install.log 并排）。"""
    prefix = Path(prefix)
    return prefix.with_name(prefix.name + ".install-identity.json")


def identity(record=None):
    """record 不给就是当前环境旁边的那一份（经启动命令运行时）。"""
    root = Path(__file__).resolve().parents[1]            # 安装里的 ship_reconstruction_skill 包根
    record = Path(record) if record is not None else record_path(sys.prefix)
    try:
        install = json.loads(record.read_text(encoding="utf-8")) if record.is_file() else None
    except (OSError, ValueError):
        install = None
    version = (root / "VERSION").read_text(encoding="utf-8").strip() if (root / "VERSION").is_file() else None
    return dict(schema=SCHEMA, skill_version=version, install=install,
                manual_sha256=_sha(root / "SKILL.md") if (root / "SKILL.md").is_file() else None,
                scripts_sha256=tree_sha(root / "scripts"), entrypoint_sha256=_sha(root / "entrypoint.py") if (root / "entrypoint.py").is_file() else None,
                python=sys.version.split()[0])


def main():
    print(json.dumps(identity(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
