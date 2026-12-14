"""核一个离线安装包是不是原包。不用进环境、不用装，拿到包以后先跑它。

  python3.13 verify_package.py <包目录> [--expect-fingerprint <包指纹，或放着包指纹的文件>]

做三件事：
  1. 包里每个文件和 SHA256SUMS 逐个比；
  2. 清单要盖住包里的每一个文件：多出来的文件（缓存文件也算）是包不对；dist/ 里的轮包，名字和指纹要和 PACKAGE.json 记的一样；
  3. 给了 --expect-fingerprint 时，算“包指纹”（SHA256SUMS 文件自己的 SHA-256），和外面给的比。

为什么要第 3 件：SHA256SUMS 没有签名。包损坏了、有人改了包里的文件，第 1 件能发现；可是连 SHA256SUMS 一起换掉，第 1 件就发现不了。
包指纹要包外面的人从另外的渠道拿（交付记录、经手人），不能从包里读。不给它，这里的核对只能说明“包和自己带的清单一致”。

核的是刚解压、没有改动过的那一份：安装的环境目录、日志放在包目录外面，不要往包目录里放东西。
退出码：0 对得上；2 包不对（原因打在标准错误里）。"""
import argparse
import hashlib
import json
from pathlib import Path
import re


class Bad(Exception):
    """包不对。"""


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_sums(root):
    """SHA256SUMS 里的 [(摘要, 相对路径)]。格式不对抛 Bad。"""
    try:
        lines = (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise Bad(f"安装包的 SHA256SUMS 读不了：{exc}") from exc
    rows = []
    for line in lines:
        parts = re.split(r"  |\s\*", line, maxsplit=1)
        if len(parts) != 2 or not re.fullmatch(r"[a-f0-9]{64}", parts[0]) or not parts[1].strip() or parts[1].startswith(("/", "..")):
            raise Bad("安装包的 SHA256SUMS 缺失、是空的或格式不对")
        rows.append((parts[0], parts[1].strip()))
    return rows


def fingerprint(root):
    """包指纹：SHA256SUMS 文件自己的 SHA-256。"""
    return sha(root / "SHA256SUMS")


def given_fingerprint(value):
    """外面给的包指纹：直接是 64 位十六进制，或者是一个文件（第一行第一个词是指纹）。"""
    text = value.strip()
    if re.fullmatch(r"[a-fA-F0-9]{64}", text):
        return text.lower()
    try:
        first = Path(text).read_text(encoding="utf-8").split()[0]
    except (OSError, IndexError, UnicodeDecodeError) as exc:
        raise Bad(f"--expect-fingerprint 要写 64 位的十六进制指纹，或者一个放着指纹的文件：{exc}") from exc
    if not re.fullmatch(r"[a-fA-F0-9]{64}", first):
        raise Bad(f"放指纹的文件里第一个词不是 64 位的十六进制：{text}")
    return first.lower()


def verify(root, expect=None):
    """核对整个包。都对得上返回一份摘要（文件数、轮包、包指纹…）；不对抛 Bad，话说清是哪一样。"""
    root = Path(root)
    rows = read_sums(root)
    if not rows:
        raise Bad("安装包的 SHA256SUMS 缺失、是空的或格式不对")
    names = [name for _, name in rows]
    if len(set(names)) != len(names):
        raise Bad("安装包的 SHA256SUMS 里有重复的行")
    # 清单要盖住包里的每一个文件：多出来的文件（哪怕是个缓存）也是包不对。只除去清单自己——它列不了自己
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} - {"SHA256SUMS"}
    extra = sorted(actual - set(names))
    if extra:
        more = f" 等 {len(extra)} 个" if len(extra) > 5 else ""
        raise Bad("安装包里有清单没有列的文件（包被改动过，或者解压以后又往里面放了东西；缓存文件也算）：" + "、".join(extra[:5]) + more
                 + "。重新解压到一个新目录再核；环境目录、日志都放在包目录外面")
    bad = [name for want, name in rows if not (root / name).is_file() or sha(root / name) != want]
    if bad:
        more = f" 等 {len(bad)} 个" if len(bad) > 5 else ""
        raise Bad("安装包文件摘要不符（包损坏了，或者里面的文件被改过）：" + "、".join(bad[:5]) + more)
    if "PACKAGE.json" not in names:
        raise Bad("安装包里没有 PACKAGE.json，或者它不在 SHA256SUMS 里：核不了轮包")
    try:
        info = json.loads((root / "PACKAGE.json").read_text(encoding="utf-8"))
        want = dict(file=info["wheel"]["file"], sha256=info["wheel"]["sha256"])
        if not all(isinstance(want[k], str) and want[k] for k in ("file", "sha256")):     # 轮包的名和指纹要是非空的字符串：不是的话，下面拼原因的那一句自己会出错
            raise ValueError("wheel.file、wheel.sha256 要写成非空的字符串")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Bad(f"安装包的 PACKAGE.json 读不了或缺轮包的记录：{exc}") from exc
    wheels = sorted(p.name for p in (root / "dist").glob("*.whl")) if (root / "dist").is_dir() else []
    if wheels != [want["file"]]:
        raise Bad("dist/ 里的轮包和 PACKAGE.json 记的对不上：记的是 " + want["file"] + "，包里是 " + ("、".join(wheels) or "没有轮包"))
    if sha(root / "dist" / want["file"]) != want["sha256"]:
        raise Bad("dist/ 里的轮包的指纹和 PACKAGE.json 记的对不上：轮包被换过")
    fp = fingerprint(root)
    if expect:
        given = given_fingerprint(expect)
        if given != fp:
            raise Bad("包指纹和外面给的对不上：这个包被换过，或者给的是另一个包的指纹（包里算出来的是 " + fp + "）")
    return dict(package=str(root), files=len(rows), wheel=want["file"], wheel_sha256=want["sha256"], version=info.get("version"),
                source_commit=info.get("source_commit"), fingerprint=fp, fingerprint_checked=bool(expect))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("package", type=Path, help="解压出来的包目录（里面有 SHA256SUMS、install.py）")
    p.add_argument("--expect-fingerprint", help="从另外的渠道拿到的包指纹（64 位十六进制），或者放着它的文件")
    a = p.parse_args(argv)
    if not a.package.is_dir():
        p.error(f"包目录不存在：{a.package}")
    try:
        info = verify(a.package, a.expect_fingerprint)
    except Bad as exc:
        p.error(str(exc))
    print(json.dumps(info, ensure_ascii=False, indent=1))
    print("包指纹和外面给的对得上，包里的文件都和清单一致，清单也盖住了包里的每一个文件。" if info["fingerprint_checked"] else
          "包里的文件都和清单一致，清单也盖住了包里的每一个文件。没有给 --expect-fingerprint：这只说明包和自己带的清单一致，不能说明它没被整个换过（清单没有签名）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
