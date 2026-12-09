"""型线图整船路径的读图回归（T03-d）：图纸的另几种画法——整张图斜着画了一个任意的角度、型值表转置着画（站号沿一行）、
型值表不画行线列线、表头和说明文字用英文，以及四样凑在一起——读出来的线、剖面、质量数字都要与正着画的同一张图一样；
认不出的情形要照实说。另有两处读图内部的小回归：对不上任何一列的线不占列；英文项目名换成中文名并留下图上的写法。
只用合成的 boxy 船型（随意取的圆整数），不读任何真实图纸；圈数取小，只考读图，不考网格精度。"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import trimesh

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
import lines_plan as cli                                              # noqa: E402
from synth_lines_plan import CASES, build                             # noqa: E402
from linesplan import lines as L                                      # noqa: E402
from linesplan.dxfio import Drawing                                   # noqa: E402
from linesplan.table import FRAMES, Column, Table, _infer_blocks, _is_group_title, frame_fn, tilted_frames, transposed  # noqa: E402

OPTS = dict(cli.DEFAULT_OPTS, ring_n=24)                             # 圈上的点少一些：读图与它无关，网格搭得快
LAYOUTS = {                                                           # 名字：画法的覆盖项
    "tilted": dict(rot=37),                                           # 整张图斜着画了一个任意的角度
    "transposed": dict(table_transposed=True),                        # 型值表转置着画：站号沿一行、项目沿一列
    "borderless": dict(table_lines=False),                            # 型值表不画行线、列线
    "english": dict(headers="en"),                                    # 表头、说明文字用英文
    "all_four": dict(headers="en", table_transposed=True, table_lines=False),
}


def lines_of(rep):
    """认出身份的线，去掉句柄和认法以后的样子（句柄每次生成都不一样）。"""
    return sorted((x["视图"], x["身份"], x["参数"], [round(v, 3) for v in x["起止米"]]) for x in rep["认出身份的线"])


def flags(rec):
    return [w.split(":")[0] for w in rec.get("weak", [])]


def scalars(o, pre=""):
    """质量报告里的数和短列表，摊平成 {路径: 值}。"""
    out = {}
    if isinstance(o, dict):
        for k, v in o.items():
            out.update(scalars(v, pre + "/" + str(k)))
    elif isinstance(o, list) and len(o) <= 60 and all(isinstance(x, (int, float, str, bool)) or x is None for x in o):
        out[pre] = tuple(o)
    elif not isinstance(o, list):
        out[pre] = o
    return out


class LayoutRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        with contextlib.redirect_stdout(io.StringIO()):
            status, cls.plain_rec, cls.plain, cls.plain_out = cls._run("boxy-plain", None)
        assert status in ("partial", "complete"), cls.plain_rec.get("blocked")

    @classmethod
    def _run(cls, tag, style):
        src, _ = build(CASES["boxy"], style, out=cls.root / "gen", name=tag)
        out = cls.root / "run" / tag
        out.mkdir(parents=True)
        status, rec, extra = cli.run(src, out, OPTS, 0.4, None)
        return status, rec, extra, out

    def pipeline(self, name):
        with contextlib.redirect_stdout(io.StringIO()):
            return self._run("boxy-" + name, LAYOUTS[name])

    def table_notes(self, extra):
        return extra["rep"]["型值表摘要"]["读表的说明"]

    def assert_reads_like_plain(self, name, status, rec, extra, out):
        self.assertIn(status, ("partial", "complete"), rec.get("blocked"))
        self.assertEqual(lines_of(extra["rep"]), lines_of(self.plain["rep"]), name)
        self.assertEqual(len(extra["rep"]["画的剖面"]), 18, name)
        self.assertEqual(flags(rec), flags(self.plain_rec), name)                 # 换一种画法不该多出弱项
        a_, b_ = scalars(extra["q"]), scalars(self.plain["q"])
        self.assertEqual(set(a_), set(b_), name)
        for k in a_:                                                              # 质量数字逐项一样（整张图斜着画时有浮点误差）
            x, y = a_[k], b_[k]
            same = (abs(x - y) <= 1e-6 * max(1.0, abs(x)) if isinstance(x, (int, float)) and not isinstance(x, bool) else x == y)
            self.assertTrue(same, f"{name}: {k} {x!r} ≠ {y!r}")
        va = trimesh.load(self.plain_out / "hull.glb", force="mesh").vertices
        vb = trimesh.load(out / "hull.glb", force="mesh").vertices
        self.assertEqual(va.shape, vb.shape, name)
        self.assertLess(float(np.abs(va - vb).max()), 1e-6, name + "：两次读出的网格应当重合")

    def test_tilted_drawing_reads_like_the_plain_one(self):
        status, rec, extra, out = self.pipeline("tilted")
        self.assert_reads_like_plain("tilted", status, rec, extra, out)
        self.assertAlmostEqual(extra["rep"]["坐标架"], 323.0, places=3)            # 把转了 37 度的图转正：-37 度

    def test_transposed_table_reads_like_the_plain_one(self):
        status, rec, extra, out = self.pipeline("transposed")
        self.assert_reads_like_plain("transposed", status, rec, extra, out)
        self.assertEqual(rec.get("table_layout"), "transposed")
        self.assertTrue(any("转置着画" in x for x in self.table_notes(extra)), self.table_notes(extra))

    def test_borderless_table_is_found_from_the_text_grid(self):
        status, rec, extra, out = self.pipeline("borderless")
        self.assert_reads_like_plain("borderless", status, rec, extra, out)
        self.assertTrue(any("没有画行线、列线" in x for x in self.table_notes(extra)), self.table_notes(extra))
        self.assertEqual(extra["rep"]["型值表摘要"]["斜线格"], self.plain["rep"]["型值表摘要"]["斜线格"], "没有列线，斜线也要照常归格")
        self.assertEqual(extra["rep"]["型值表摘要"]["含义未定的列"], [])

    def test_english_labels_are_paired_with_their_chinese_names(self):
        status, rec, extra, out = self.pipeline("english")
        self.assert_reads_like_plain("english", status, rec, extra, out)
        words = extra["rep"]["图上文字"]
        for name, how, value in (("站距", "Framespacing", 2.8), ("型宽", "Breadth", 11.0), ("型深", "Depth", 4.0), ("最大梁拱", "Camber", 0.18)):
            self.assertEqual(words[name]["数值"], value, name)
            self.assertEqual(words[name]["单位"], "m", name)
            self.assertEqual(words[name]["图上写法"], how, name)                 # 回执里用中文名，图上的写法另记
        self.assertNotIn("scale_from_header_only", flags(rec))
        self.assertNotIn("no_camber", flags(rec))

    def test_all_four_layout_changes_together(self):
        status, rec, extra, out = self.pipeline("all_four")
        self.assert_reads_like_plain("all_four", status, rec, extra, out)
        self.assertEqual(rec.get("table_layout"), "transposed")
        notes = self.table_notes(extra)
        self.assertTrue(any("转置着画" in x for x in notes), notes)
        self.assertTrue(any("没有画行线、列线" in x for x in notes), notes)

    def test_plain_drawing_is_not_treated_as_tilted(self):
        d = Drawing(next((self.root / "gen").rglob("boxy-plain*.dxf")))
        self.assertEqual(tilted_frames(d), [])
        src, _ = build(CASES["boxy"], LAYOUTS["tilted"], out=self.root / "gen", name="boxy-tilted")
        d = Drawing(src)
        self.assertEqual(sorted(round(x, 3) for x in tilted_frames(d)), [53.0, 143.0, 233.0, 323.0])
        self.assertIs(frame_fn(90), FRAMES[90])
        x, y = frame_fn(323.0)(np.cos(np.radians(37.0)), np.sin(np.radians(37.0)))
        self.assertAlmostEqual(y, 0.0, places=6)                                # 斜 37 度的线转正成水平
        self.assertAlmostEqual(x, 1.0, places=6)


class ReaderInternals(unittest.TestCase):
    def test_a_curve_matching_no_column_does_not_block_other_curves_names(self):
        """一条线对哪一列都对不上（残差比门槛大几十倍）时，它“最像”的那一列只是碰巧：不能让它占着这一列，把别的线并进同一身份的路堵死。"""
        cols = [("buttock", 1000.0, np.array([0.0, 0.0, 0.0, 0.0, 5.0]), [("buttock", 1000.0)]),
                ("bottom", None, np.array([0.0, 0.0, 0.0, 0.0, 4.0]), [("bottom", None)])]
        colmap = {(r, p): a for r, p, a, n in cols}
        Vn = np.array([[0.0, 0.0, 0.0, 0.0, np.nan], [3.5, 3.5, 3.5, 3.5, 3.5]])
        has = np.array([[True] * 4 + [False], [True] * 5])
        curves = [SimpleNamespace(xmin=0.0, xmax=3.0), SimpleNamespace(xmin=0.0, xmax=5.0)]
        m = L.match_curves(Vn, has, curves, cols, colmap, 5.0, 0.006, 1.0, 1.0)
        self.assertEqual(m[0]["names"], [("buttock", 1000.0), ("bottom", None)])
        self.assertTrue(m[0]["ok"])
        self.assertFalse(m[1]["ok"])

    def test_english_label_names_map_to_the_chinese_ones(self):
        texts = [dict(text="Frame spacing:", x=0, y=0, h=1, rot=0, handle="a"), dict(text="2.8m", x=5, y=0, h=1, rot=0, handle="b"),
                 dict(text="DEPTH=4m", x=0, y=10, h=1, rot=0, handle="c"), dict(text="LBP:56m", x=0, y=20, h=1, rot=0, handle="d"),
                 dict(text="Sheer fwd:", x=0, y=30, h=1, rot=0, handle="e"), dict(text="0.7 m", x=5, y=30, h=1, rot=0, handle="f")]
        raw = {}
        out = dict((n, (v, u)) for n, v, u, _ in L.pair_labels(texts, raw=raw))
        self.assertEqual(out, {"站距": (2.8, "m"), "型深": (4.0, "m"), "两柱间长": (56.0, "m"), "艏舷弧": (0.7, "m")})
        self.assertEqual(raw["站距"], "Framespacing")
        self.assertEqual(raw["两柱间长"], "LBP")

    def test_transposed_table_swaps_grid_and_cells(self):
        t = Table([0.0, 10.0, 20.0], [0.0, 5.0, 10.0])
        t.f = lambda x, y: (x, y)
        t._ct = 0.1
        t._v = [(0.0, 0.0, 10.0, "v0"), (10.0, 0.0, 10.0, "v1"), (20.0, 0.0, 10.0, "v2")]      # 列线连同两头的边框
        t._h = [(0.0, 0.0, 20.0, "h0"), (5.0, 0.0, 20.0, "h1"), (10.0, 0.0, 20.0, "h2")]
        t.vlines = [(0.0, "v0"), (10.0, "v1"), (20.0, "v2")]
        t.hlines = [(0.0, "h0"), (5.0, "h1"), (10.0, "h2")]
        t.texts = {(1, 0): [SimpleNamespace(text="A", x=5.0, y=7.5)], (0, 1): [SimpleNamespace(text="B", x=15.0, y=2.5)]}
        t._d = []
        tt = transposed(t)
        self.assertTrue(tt.transposed)
        self.assertEqual((tt.rows, tt.cols), ([0.0, 10.0, 20.0], [0.0, 5.0, 10.0]))
        self.assertEqual(sorted((k, v[0].text) for k, v in tt.texts.items()), [((0, 1), "A"), ((1, 0), "B")])
        self.assertEqual([(round(a), round(b), round(c), h) for a, b, c, h in tt._v], [(0, 0, 20, "h0"), (5, 0, 20, "h1"), (10, 0, 20, "h2")])   # 原来的行线成了列线，范围照搬
        x, y = tt.to(0)(3.0, 7.0)
        self.assertEqual((x, y), (7.0, 3.0))                                     # 表坐标架里的点换回去时行列互换

    def test_blocks_are_inferred_from_neighbours_when_no_spanning_header(self):
        cols = [Column(0, "", "station"), Column(1, "500WL", "wl", 500.0), Column(2, "主甲板边线", "deck_y"), Column(3, "船底", "bottom"),
                Column(4, "甲板边线", "deck_y")]
        self.assertTrue(_infer_blocks(cols))
        self.assertEqual([c.block for c in cols], [None, None, "half", None, "height"])
        self.assertEqual(_infer_blocks([Column(0, "", "station"), Column(1, "x", "deck_y")]), False)   # 只有一列甲板边线：定不出来
        self.assertTrue(_is_group_title("半宽值"))
        self.assertTrue(_is_group_title("Half breadth"))
        self.assertTrue(_is_group_title("Height"))
        self.assertFalse(_is_group_title("500WL"))
        self.assertFalse(_is_group_title(""))


if __name__ == "__main__":
    unittest.main()
