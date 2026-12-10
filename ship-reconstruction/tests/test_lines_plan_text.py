"""文字写法的另几种（T15）：字高变小、变大，窄体加倾斜的字样，说明文字和表格里都用多行文字写，表格里的文字左下对齐——
读出来的线、剖面、质量数字、网格都要与平常写法的同一张图一样（和整张图斜着画、型值表转置那一组考的是同一件事：读图不依赖画法）。
只用合成的 boxy 船型（随意取的圆整数），不读任何真实图纸；圈数取小，只考读图。"""
import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_lines_plan_layouts as LR                                           # noqa: E402  —— 借它的运行和比较办法（不把它的测试再跑一遍）

TEXTS = {                                                                      # 名字：画法的覆盖项
    "text_small": dict(text_m=0.2),
    "text_big": dict(text_m=0.6),
    "text_narrow": dict(text_style="narrow"),
    "mtext": dict(text_entity="mtext"),
    "cell_left": dict(cell_align="LEFT"),
}
HANDLE = (re.compile(r"句柄 [0-9A-Fa-f]+(?![0-9A-Za-z])"), re.compile(r"） [0-9A-Fa-f]{1,6}(?=[：:，。；)） ])"))     # “句柄 5E”“半宽水线图） 5E：”两种写法


def no_handles(o):
    """文字里的句柄换成“句柄 #”：加一种字样、换一种文字实体以后，图元的句柄编号会跟着变，读出来的东西不变。"""
    if isinstance(o, dict):
        return {k: no_handles(v) for k, v in o.items()}
    if isinstance(o, list):
        return [no_handles(v) for v in o]
    if not isinstance(o, str):
        return o
    for h in HANDLE:                                                        # 只换句柄所在的位置，别的数（毫米、站号）照留
        o = h.sub(lambda m: m.group(0).split(" ")[0] + " #", o)
    return o


class TextRegressionTests(unittest.TestCase):
    _run = classmethod(LR.LayoutRegressionTests.__dict__["_run"].__func__)

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        with contextlib.redirect_stdout(io.StringIO()):
            status, cls.plain_rec, cls.plain, cls.plain_out = cls._run("boxy-plain", None)
        assert status in ("partial", "complete"), cls.plain_rec.get("blocked")
        cls.plain = no_handles(cls.plain)

    def check(self, name):
        status, rec, extra, out = self._run("boxy-" + name, TEXTS[name])
        LR.LayoutRegressionTests.assert_reads_like_plain(self, name, status, rec, no_handles(extra), out)

    def test_small_text_reads_like_the_plain_one(self):
        self.check("text_small")

    def test_big_text_reads_like_the_plain_one(self):
        self.check("text_big")

    def test_narrow_oblique_text_style_reads_like_the_plain_one(self):
        self.check("text_narrow")

    def test_mtext_reads_like_the_plain_one(self):
        self.check("mtext")

    def test_left_aligned_cell_text_reads_like_the_plain_one(self):
        self.check("cell_left")


if __name__ == "__main__":
    unittest.main()
