"""型值表读法的回归（T06-a）：
转置着画的表按平常的方向读时，某一列的数碰巧沿行单调递增，不能就这样当成站号列定下来；表头认不出的表照旧交回去，不丢；
从表外横穿表格的线（图框、别的视图伸过来的）不是格线，不能把表头的合并格切开，回执里要说明；
站少、项目多的转置表，合成图发生器的图框要包住表。
只用合成的小船型（随意取的圆整数），不读任何真实图纸。"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import ezdxf
import numpy as np

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
import lines_plan as cli                                              # noqa: E402
from synth_lines_plan import Form, build                              # noqa: E402
from linesplan.dxfio import Drawing                                   # noqa: E402
from linesplan.table import Table, find_tables, parse_offset_table, read_offset_table  # noqa: E402
from test_lines_plan_layouts import flags, lines_of                    # noqa: E402

TINY = Form(name="tiny", L=8.0, B=2.4, D=1.0, n=4, stations=[0, 1, 2, 3, 4], wls=[0.3, 0.6, 0.9], buttocks=[0.5, 1.0], aft_body=1.0, fore_body=3.0,
            bow_overhang=0.4, bilge=0.15, camber=0.03, sheer_aft=0.02, sheer_fwd=0.04, drafts={"A": 0.5, "B": 0.6})   # 5 个站、9 个项目：站比项目少
TRANSPOSED = dict(table_transposed=True)


def read(src):
    """找表、读表：返回 (找到的头一张表, 型值表, 读法)。"""
    ts = find_tables(Drawing(src))
    ot, layout = read_offset_table(ts)
    return ts[0], ot, layout


def roles(ot):
    return [(c.label, c.role, c.param, c.block) for c in ot.columns]


def with_line(src, dst, a, b):
    """在合成图里加一根线（图纸坐标），另存。"""
    doc = ezdxf.readfile(src)
    doc.modelspace().add_line(a, b)
    doc.saveas(dst)
    return dst


def mentions(ot):
    return [n for n in ot.notes if "从表外横穿表格" in n]


class TransposedTableReading(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_a_monotonic_item_column_is_not_taken_for_the_station_column(self):
        src, _ = build(TINY, TRANSPOSED, out=self.root, name="tiny-t")
        t, ot, layout = read(src)
        plain = parse_offset_table(t)                        # 按平常的方向读：有一列的数碰巧沿行单调递增，被当成了站号列
        self.assertTrue(plain.station_of_row)
        self.assertNotEqual(sorted(plain.station_of_row.values()), [0, 1, 2, 3, 4])
        self.assertEqual(layout, "transposed")
        self.assertEqual(ot.stations(), [0, 1, 2, 3, 4])
        self.assertEqual(ot.summary()["含义未定的列"], [])
        self.assertEqual([(c.label, c.role) for c in ot.columns].count(("甲板边线", "deck_z")), 1)
        self.assertEqual([(c.label, c.role) for c in ot.columns].count(("主甲板边线", "deck_y")), 1)

    def test_borderless_transposed_table_is_read_swapped(self):
        src, _ = build(TINY, dict(table_transposed=True, table_lines=False), out=self.root, name="tiny-t-bl")
        _, ot, layout = read(src)
        self.assertEqual(layout, "transposed")
        self.assertEqual(ot.stations(), [0, 1, 2, 3, 4])
        self.assertEqual(ot.summary()["含义未定的列"], [])

    def test_a_table_whose_headers_are_not_recognised_is_still_returned(self):
        """表头认不出（认得出含义的列不到 3 列）的表，照旧交回按平常方向读的结果，不因为“不像型值表”就丢掉。"""
        t = Table([0.0, 10.0, 20.0, 30.0, 40.0], [0.0, 10.0, 20.0, 30.0, 40.0])
        t.f = lambda x, y: (x, y)
        t._ct = 0.1
        t._v = [(x, 0.0, 40.0, f"v{x}") for x in (0.0, 10.0, 20.0, 30.0, 40.0)]
        t._h = [(y, 0.0, 40.0, f"h{y}") for y in (0.0, 10.0, 20.0, 30.0, 40.0)]
        t.vlines, t.hlines, t._d = [(x, h) for x, y0, y1, h in t._v], [(y, h) for y, x0, x1, h in t._h], []
        num = lambda s, x, y: SimpleNamespace(text=s, x=x, y=y, h=1, rot=0, handle=s + str(x))
        t.texts = {(3, ci): [num(s, 5.0 + 10.0 * ci, 35.0)] for ci, s in enumerate(("", "BL", "甲", "乙"))}
        for ri, row in enumerate([(0, 0, 5, 9), (1, 0, 4, 7), (2, 0, 6, 3)]):
            for ci, v in enumerate(row):
                t.texts[(ri, ci)] = [num(str(v), 5.0 + 10.0 * ci, 5.0 + 10.0 * ri)]
        ot, layout = read_offset_table([t])
        self.assertEqual(layout, "")
        self.assertEqual(ot.stations(), [0, 1, 2])
        self.assertEqual([c.role for c in ot.columns], ["station", "bl", "unknown", "unknown"])


class LinesThroughTheTable(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def drawn(self, name, style):
        src, _ = build(TINY, style, out=self.root / "gen", name=name)
        return src, read(src)

    def test_a_line_through_the_header_row_is_not_a_grid_line(self):
        src, (t0, ot0, _) = self.drawn("plain", {})
        self.assertEqual(t0.through, (0, 0))
        cw, to_drawing = float(min(np.diff(t0.cols))), t0.to(0)            # 表坐标架里的点 → 图纸坐标
        y = (t0.rows[-2] + t0.rows[-1]) / 2                                 # 最上面一行（跨格的“半宽值 / 高度值”）的中间
        a, b = to_drawing(t0.cols[0] - 3 * cw, y), to_drawing(t0.cols[-1] + 3 * cw, y)
        t, ot, layout = read(with_line(src, self.root / "through.dxf", a, b))
        self.assertEqual(t.through, (1, 0))
        self.assertEqual(([round(v, 6) for v in t.rows], [round(v, 6) for v in t.cols]), ([round(v, 6) for v in t0.rows], [round(v, 6) for v in t0.cols]))
        self.assertEqual(roles(ot), roles(ot0))
        self.assertEqual(len(mentions(ot)), 1, ot.notes)
        self.assertEqual(mentions(ot0), [])

    def test_a_line_through_the_merged_header_of_a_transposed_table(self):
        """转置的表：图上横着的一根线穿过“高度值”这一块的中间（“半宽值 / 高度值”两个合并格里高度值那一个的中间）。
        行列互换读的时候它成了列线：合并的表头被切开，高度值那一列“甲板边线”会认成半宽。"""
        src, (t0, ot0, layout0) = self.drawn("tiny-t", TRANSPOSED)
        self.assertEqual(layout0, "transposed")
        cw, to_drawing = float(min(np.diff(t0.cols))), t0.to(0)
        y = (t0.rows[1] + t0.rows[2]) / 2                                 # 最下面那行是跨格表头，紧挨着它的一块是高度值：取这一块头一行（高度值那列“甲板边线”）的中间
        a, b = to_drawing(t0.cols[0] - 3 * cw, y), to_drawing(t0.cols[-1] + 3 * cw, y)
        t, ot, layout = read(with_line(src, self.root / "through-t.dxf", a, b))
        self.assertEqual(t.through, (1, 0))
        self.assertEqual(layout, "transposed")
        self.assertEqual(ot.stations(), [0, 1, 2, 3, 4])
        self.assertEqual(roles(ot), roles(ot0))
        self.assertEqual([(c.label, c.role) for c in ot.columns].count(("甲板边线", "deck_z")), 1)
        self.assertEqual(len(mentions(ot)), 1, ot.notes)

    def test_a_table_line_shared_with_a_longer_line_is_kept(self):
        """表格自己的行线同时是外面一根长线的一段（表画在别的格子里面）：两头出头的长线和它重合，这根行线照旧是格线。"""
        src, (t0, ot0, _) = self.drawn("plain", {})
        cw, to_drawing = float(min(np.diff(t0.cols))), t0.to(0)
        y = t0.rows[len(t0.rows) - 2]                                       # 表头下面那条行线
        a, b = to_drawing(t0.cols[0] - 3 * cw, y), to_drawing(t0.cols[-1] + 3 * cw, y)
        t, ot, _ = read(with_line(src, self.root / "shared.dxf", a, b))
        self.assertEqual(t.through, (0, 0))
        self.assertEqual(([round(v, 6) for v in t.rows], [round(v, 6) for v in t.cols]), ([round(v, 6) for v in t0.rows], [round(v, 6) for v in t0.cols]))
        self.assertEqual(roles(ot), roles(ot0))
        self.assertEqual(mentions(ot), [])


class FewStationsManyItems(unittest.TestCase):
    """站少、项目多的转置表：合成图发生器以前按站数算图框的底边，图框横穿表格（读图现在能扛住，但图本身画错了）。"""

    def test_transposed_table_of_a_small_ship_reads_like_the_plain_one(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        opts = dict(cli.DEFAULT_OPTS, ring_n=24)
        rep, rec = {}, {}
        for name, style in (("plain", {}), ("transposed", TRANSPOSED)):
            src, _ = build(TINY, style, out=root / "gen", name="tiny-" + name)
            msp = ezdxf.readfile(src).modelspace()
            box = lambda e: (lambda xs_, ys_: (max(xs_) - min(xs_)) * (max(ys_) - min(ys_)))(*zip(*[(p[0], p[1]) for p in e.get_points("xy")]))
            frame = max((e for e in msp.query("LWPOLYLINE") if e.closed and len(e) == 4), key=box)   # 图框：最大的那个闭合四边形
            frame_bottom = min(p[1] for p in frame.get_points("xy"))
            table = find_tables(Drawing(src))[0]
            to_drawing = table.to(0)
            table_bottom = min(to_drawing(table.cols[0], table.rows[0])[1], to_drawing(table.cols[-1], table.rows[-1])[1])
            self.assertLess(frame_bottom, table_bottom, name + "：图框的底边要在表以下")
            out = root / "run" / name
            out.mkdir(parents=True)
            with contextlib.redirect_stdout(io.StringIO()):
                status, rec[name], extra = cli.run(src, out, opts, 0.1, None)
            self.assertIn(status, ("partial", "complete"), rec[name].get("blocked"))
            rep[name] = extra["rep"]
        self.assertEqual(lines_of(rep["transposed"]), lines_of(rep["plain"]))
        self.assertEqual(flags(rec["transposed"]), flags(rec["plain"]))
        self.assertEqual(rec["transposed"].get("table_layout"), "transposed")


if __name__ == "__main__":
    unittest.main()
