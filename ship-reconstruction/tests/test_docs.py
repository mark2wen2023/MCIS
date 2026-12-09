"""说明文档本身的测试（SKILL.md、README.md、references/、packaging/ 里的说明）。守三类实际出过的缺陷：同一行加了两遍、
表格行加在空行后面脱开了表头、相对链接指向的文件不存在。不读任何图纸。"""
import re
import tomllib
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
DOCS = sorted({SKILL / "SKILL.md", SKILL / "README.md", *SKILL.glob("references/**/*.md"), *SKILL.glob("packaging/*.md")})


def prose(name):
    """一份说明去掉代码块以后的行。"""
    out, fence = [], False
    for i, line in enumerate((SKILL / name).read_text(encoding="utf-8").splitlines()):
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        out.append((i + 1, "" if fence else line))
    return out


def tables(name):
    """每张表：起始行号和它的各行。"""
    out, t = [], []
    for i, line in prose(name) + [(0, "")]:
        if line.startswith("|"):
            t.append((i, line))
        elif t:
            out.append(t)
            t = []
    return out


class DocsTests(unittest.TestCase):
    def test_docs_are_found(self):
        self.assertGreaterEqual(len(DOCS), 25)
        self.assertTrue(all(p.is_file() for p in DOCS))

    def test_no_line_is_repeated_right_below_itself(self):
        bad = []
        for p in DOCS:
            rows = prose(p.relative_to(SKILL))
            for (a, x), (b, y) in zip(rows, rows[1:]):
                if x.strip() and x.strip() == y.strip() and not set(x) <= set("|-: "):
                    bad.append((p.relative_to(SKILL), a, x[:60]))
        self.assertEqual(bad, [], "紧挨着的重复行（多半是加行时加了两遍）")

    def test_every_table_has_a_header_row(self):
        bad = []
        for p in DOCS:
            for t in tables(p.relative_to(SKILL)):
                if len(t) < 2 or not set(t[1][1]) <= set("|-: "):
                    bad.append((p.relative_to(SKILL), t[0][0], t[0][1][:60]))
        self.assertEqual(bad, [], "表格行前面没有表头（多半是加在空行后面，脱开了表）")

    def test_relative_links_point_to_files_that_ship_with_the_wheel(self):
        """随轮包发的说明（SKILL.md、references/ 顶层的）里的相对链接，目标也得随轮包发——不然装好的环境里跟不到。"""
        cfg = tomllib.loads((SKILL / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]
        shipped = {p.relative_to(SKILL).as_posix() for pat in cfg["package-data"]["ship_reconstruction_skill"] for p in SKILL.glob(pat)}
        for pkg in cfg["packages"]:
            shipped |= {f.relative_to(SKILL).as_posix() for f in (SKILL / pkg.removeprefix("ship_reconstruction_skill")).glob("*.py")}
        bad = []
        for p in DOCS:
            if p.name != "SKILL.md" and p.parent != SKILL / "references":
                continue                                   # 只看随轮包发的
            for m in re.finditer(r"\]\(([^)\s]+)\)", p.read_text(encoding="utf-8")):
                t = m.group(1)
                if t.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                r = (p.parent / t.split("#")[0]).resolve()
                if not r.is_relative_to(SKILL) or r.relative_to(SKILL).as_posix() not in shipped:
                    bad.append((p.relative_to(SKILL).as_posix(), t))
        self.assertEqual(bad, [], "说明里的相对链接指向没有随轮包发的文件")

    def test_relative_links_point_to_files_that_exist(self):
        bad = []
        for p in DOCS:
            s = p.read_text(encoding="utf-8")
            for m in re.finditer(r"\]\(([^)\s]+)\)", s):
                t = m.group(1)
                if t.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                if not (p.parent / t.split("#")[0]).resolve().exists():
                    bad.append((p.relative_to(SKILL), s.count("\n", 0, m.start()) + 1, t))
        self.assertEqual(bad, [], "相对链接指向的文件不存在")


if __name__ == "__main__":
    unittest.main()
