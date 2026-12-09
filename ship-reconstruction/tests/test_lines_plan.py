"""型线图整船路径（lines_plan.py 及 linesplan 包）的回归测试。

只用现场生成的合成图元和合成多边形：不读任何真实图纸，不带船名、句柄、坐标或站距常数。"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ezdxf
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import lines_plan as cli                                              # noqa: E402
from linesplan.dxfio import BIGFONTS, Drawing, clean_text, pick_bigfont, unescape_bigfont   # noqa: E402
from linesplan.hull import _turn, cap_tris                             # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks" / "lines-plan"))
from synth_lines_plan import CASES, build                                # noqa: E402


def hull_section_ring():
    """船体截面形状的圈：平底 60 个共线点、舭部、直舷、梁拱甲板。"""
    th = np.linspace(0, np.pi / 2, 12)[1:]
    half = np.stack([np.concatenate([np.linspace(0, 5, 60), 5 + 0.8 * np.sin(th), np.full(9, 5.8)]),
                     np.concatenate([np.zeros(60), 0.8 * (1 - np.cos(th)), np.linspace(1.0, 4.0, 9)])], axis=1)
    dd = np.linspace(5.8, -5.8, 11)[1:-1]
    deck = np.stack([dd, 4.0 + 0.2 * (1 - (dd / 5.8) ** 2)], axis=1)
    return np.vstack([half[::-1][:-1] * np.array([-1, 1]), half[1:], deck])


def bow_tip_ring():
    """首柱头形状的圈（不凸）：中线高、往两边低，两头各竖一小段到甲板边线，上面是带梁拱的甲板。"""
    b, zd, zk, c = 5.0, 4.6, 4.36, 0.13                                       # 半宽、甲板边线高、折角高、中线比折角高出的量（随意取的数）
    lip = np.stack([np.linspace(b, 0, 80), zk + c * (1 - np.linspace(b, 0, 80) / b) ** 2], axis=1)
    half = np.vstack([[b, zd], lip])
    dd = np.linspace(-b, b, 11)[1:-1]
    deck = np.stack([dd, zd + 0.02 * (1 - (dd / b) ** 2)], axis=1)
    return np.vstack([half, half[::-1][1:] * np.array([-1, 1]), deck])


def _decodable(hex_code, enc):
    try:
        bytes.fromhex(hex_code).decode(enc)
        return True
    except UnicodeDecodeError:
        return False


def star_polygon(n, seed):
    rng = np.random.default_rng(seed)
    ang = np.sort(rng.uniform(0, 2 * np.pi, n))
    rad = rng.uniform(0.2, 1.0, n)
    P = np.stack([rad * np.cos(ang), rad * np.sin(ang)], axis=1)
    return P[np.linalg.norm(P - np.roll(P, 1, axis=0), axis=1) > 1e-9]


class CapTriangulationTests(unittest.TestCase):
    """端盖剖分：三角形个数、面积和、方向、互不包含；非法的圈要报错，不能悄悄给出穿来穿去的端盖。"""

    def assert_valid(self, P):
        P = np.asarray(P, float)
        T = np.array(cap_tris(P))
        poly = (P[:, 0] * np.roll(P[:, 1], -1) - np.roll(P[:, 0], -1) * P[:, 1]).sum() / 2
        tri = _turn(P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]) / 2
        self.assertEqual(len(T), len(P) - 2)
        self.assertAlmostEqual(float(abs(tri.sum())), float(abs(poly)), places=9)
        self.assertTrue(bool((tri > 0).all()), "三角形都该是逆时针")
        self.assertEqual(sorted({i for t in T for i in t}), list(range(len(P))), "圈上的每个点都要用到")
        for i0, i1, i2 in T:
            O = np.delete(P, [i0, i1, i2], axis=0)
            inside = (_turn(P[i0], P[i1], O) > 1e-12) & (_turn(P[i1], P[i2], O) > 1e-12) & (_turn(P[i2], P[i0], O) > 1e-12)
            self.assertFalse(bool(inside.any()), "有别的顶点落在三角形里")

    def test_square_with_midpoints_both_ways(self):
        square = [(0, 0), (1, 0), (2, 0), (2, 1), (2, 2), (1, 2), (0, 2), (0, 1)]
        self.assert_valid(square)
        self.assert_valid(square[::-1])

    def test_hull_section_ring(self):
        ring = hull_section_ring()
        self.assert_valid(ring)
        self.assert_valid(ring[::-1].copy())
        T = np.array(cap_tris(ring))
        self.assertTrue(bool((_turn(ring[T[:, 0]], ring[T[:, 1]], ring[T[:, 2]]) > 1e-9).all()), "不留零面积的三角形")

    def test_bow_tip_ring_is_not_convex(self):
        ring = bow_tip_ring()
        turns = _turn(np.roll(ring, 1, axis=0), ring, np.roll(ring, -1, axis=0))
        self.assertTrue(bool((turns > 0).any() and (turns < 0).any()), "这个圈既有左转又有右转，是不凸的")
        self.assert_valid(ring)
        self.assert_valid(ring[::-1].copy())

    def test_u_and_comb(self):
        u = [(0, 0), (6, 0), (6, 5), (4, 5), (4, 2), (2, 2), (2, 5), (0, 5)]
        comb = [(0, 0), (11, 0), (11, 1)]
        for i in range(4, -1, -1):
            comb += [(2 + 2 * i, 1), (2 + 2 * i, 4), (1 + 2 * i, 4), (1 + 2 * i, 1)]
        comb += [(0, 1)]
        for P in (u, comb):
            self.assert_valid(P)
            self.assert_valid(P[::-1])

    def test_random_star_polygons(self):
        for k in range(12):
            P = star_polygon(int(5 + k * 37), seed=k)
            self.assert_valid(P[::-1].copy() if k % 2 else P)

    def test_rejects_rings_that_are_not_simple_polygons(self):
        self_intersecting = [(0, 0), (2, 2), (2, 0), (0, 2)]
        touching = [(0, 0), (1, 0), (1, 4), (2, 4), (2, 0), (3, 0), (3, 4), (4, 4), (4, 0)]
        zero_width_spike = [(0, 0), (1, 0), (2, 0), (2, 1), (0, 1), (0.5, 0), (1.5, 0)]
        duplicated = [(0, 0), (2, 0), (2, 0), (2, 2), (0, 2)]
        for P in (self_intersecting, touching, zero_width_spike, duplicated):
            with self.assertRaises(ValueError, msg="不是简单多边形的圈应该报错"):
                cap_tris(P)


class BigfontEscapeTests(unittest.TestCase):
    """大字体转义：有的 DWG→DXF 转换器把汉字写成 \\M+nXXXX。不解开的话行表头、组表头认不出来。"""

    DECK = "\\M+5D6F7\\M+5BCD7\\M+5B0E5\\M+5B1DF\\M+5CFDF"

    def test_unescape(self):
        self.assertEqual(unescape_bigfont(self.DECK, "gb18030"), "主甲板边线")
        self.assertEqual(unescape_bigfont("A\\M+5BCB6:d=2.50m", "gb18030"), "A级:d=2.50m")

    def test_undecodable_escape_is_kept_as_is(self):
        raw = "\\M+5FFFE"
        self.assertIsNone(unescape_bigfont(raw, "gb18030"))
        self.assertEqual(clean_text(raw, "gb18030"), raw)

    def test_pick_encoding(self):
        self.assertEqual(pick_bigfont(["\\M+5D6F7\\M+5BCD7", "0.5"]), "gb18030")
        self.assertEqual(pick_bigfont(["0.5", "1234"]), None)
        undecodable = next("\\M+5" + h for h in (f"{i:04X}" for i in range(0x8000, 0x10000))               # 找一个哪种候选编码都解不开的码
                             if all(not _decodable(h, enc) for enc in BIGFONTS))
        self.assertIsNone(pick_bigfont([undecodable]))
        self.assertIsNone(pick_bigfont([undecodable, "\\M+5D6F7\\M+5BCD7"]))                      # 有一个解不开就不算全部解开
        self.assertEqual(BIGFONTS[0], "gb18030")

    def test_clean_text_without_bigfont_leaves_escapes(self):
        self.assertEqual(clean_text(self.DECK), self.DECK)

    def test_drawing_decodes_model_space_and_block_texts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.dxf"
            doc = ezdxf.new("R2018")
            doc.modelspace().add_text(self.DECK, dxfattribs={"height": 50}).set_placement((100, 100))
            doc.modelspace().add_text("1234", dxfattribs={"height": 50}).set_placement((300, 100))
            blk = doc.blocks.new(name="NOTE")
            blk.add_text("\\M+5D5DB\\M+5BDC7\\M+5CFDF", dxfattribs={"height": 50}).set_placement((0, 0))
            doc.modelspace().add_blockref("NOTE", (500, 500))
            doc.saveas(path)
            d = Drawing(path)
            texts = {t.text for t in d.texts}
            self.assertIn("主甲板边线", texts)
            self.assertIn("折角线", texts)
            self.assertIn("1234", texts)
            self.assertFalse(any("\\M+" in t for t in texts))
            self.assertEqual(d.text_encoding, {"大字体转义的文字数": 2, "解码用的编码": "gb18030", "没解开的文字数": 0})

    def test_drawing_without_escapes_does_not_assume_an_encoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.dxf"
            doc = ezdxf.new("R2018")
            doc.modelspace().add_text("1234", dxfattribs={"height": 50}).set_placement((300, 100))
            doc.saveas(path)
            d = Drawing(path)
            self.assertIsNone(d.bigfont)
            self.assertEqual(d.text_encoding, {"大字体转义的文字数": 0, "解码用的编码": None, "没解开的文字数": 0})


class LinesPlanCliTests(unittest.TestCase):
    """入口的阻塞、失败两条路径：退出码对，原因写进回执，研究用途的授权标记都是 false。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.opts = dict(cli.DEFAULT_OPTS)

    def run_cli(self, src, name="out", extra=()):
        out = self.root / name
        with patch.object(sys, "argv", ["lines_plan.py", str(src), "--out", str(out), *extra]), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        return code, json.loads((out / "receipt.json").read_text(encoding="utf-8")), out

    def test_drawing_without_offset_table_is_blocked(self):
        src = self.root / "plain.dxf"
        doc = ezdxf.new("R2018")
        doc.modelspace().add_line((0, 0), (1000, 0))
        doc.modelspace().add_text("1234", dxfattribs={"height": 50}).set_placement((300, 100))
        doc.saveas(src)
        code, rec, out = self.run_cli(src)
        self.assertEqual(code, cli.EXIT["blocked"])
        self.assertEqual(rec["status"], "blocked")
        self.assertTrue(rec["blocked"][0].startswith("no_offset_table"))
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["receipt.json"])
        self.assertFalse(rec["engineering_approved"])
        self.assertFalse(rec["formal_calculation_authorized"])
        self.assertNotIn("asset", rec)

    def test_table_without_station_column_is_blocked(self):
        src = self.root / "table.dxf"
        doc = ezdxf.new("R2018")
        for y in (0, 100, 200, 300):
            doc.modelspace().add_line((0, y), (500, y))
        for x in (0, 100, 200, 300, 400, 500):
            doc.modelspace().add_line((x, 0), (x, 300))
        rows = ([10, 47, 84, 30, 67], [90, 22, 15, 83, 40], [45, 66, 91, 12, 75])                # 每一列沿行都不单调：定不了站号列
        cells = [(x, y) for y in (50, 150, 250) for x in (50, 150, 250, 350, 450)]
        for (x, y), v in zip(cells, [v for r in rows for v in r]):
            doc.modelspace().add_text(str(v), dxfattribs={"height": 20}).set_placement((x, y))
        doc.saveas(src)
        (self.root / "out").mkdir()
        with contextlib.redirect_stdout(io.StringIO()):
            status, rec, _ = cli.run(src, self.root / "out", self.opts, 0.1, None)
        self.assertEqual(status, "blocked")
        self.assertTrue(rec["blocked"][0].startswith("no_station_column"), rec["blocked"])
        self.assertGreaterEqual(rec["tables_found"], 1)

    def test_an_unreadable_file_is_blocked_with_the_reason(self):
        """读不进来的图（不是 DXF、截断了、随机字节）是输入的问题：报阻塞、原因写进回执、不出模型。
        T09 改：以前报成程序失败、在盘上留崩溃栈。"""
        doc = ezdxf.new("R2018")
        doc.modelspace().add_line((0, 0), (1000, 0))
        doc.saveas(self.root / "ok.dxf")
        good = (self.root / "ok.dxf").read_bytes()
        files = (("text.dxf", b"not a dxf at all\n" * 50), ("cut.dxf", good[: len(good) // 2]), ("junk.dxf", bytes(range(256)) * 40))
        for k, (name, data) in enumerate(files):
            (self.root / name).write_bytes(data)
            code, rec, out = self.run_cli(self.root / name, name=f"o{k}")
            self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"), name)
            self.assertTrue(rec["blocked"][0].startswith("drawing_unreadable"), rec["blocked"])
            self.assertEqual([p.name for p in out.iterdir()], ["receipt.json"])
            self.assertNotIn("asset", rec)
            self.assertFalse(rec["engineering_approved"])

    def test_opts_must_be_a_json_object(self):
        """T09：--opts 不是 JSON、或者不是对象（列表、单个值）是参数写错（退出码 2），不是程序崩溃。"""
        src = self.root / "plain.dxf"
        doc = ezdxf.new("R2018")
        doc.modelspace().add_line((0, 0), (1000, 0))
        doc.saveas(src)
        for k, bad in enumerate(("{not json", "[1, 2]", "3", '"text"')):
            with self.subTest(opts=bad), patch.object(sys, "argv", ["lines_plan.py", str(src), "--out", str(self.root / f"o{k}"), "--opts", bad]), \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    cli.main()
            self.assertEqual(cm.exception.code, 2)
            self.assertFalse((self.root / f"o{k}").exists())

    def test_a_missing_converter_is_a_usage_error(self):
        """T09：--oda 给的转换器不存在是参数写错（退出码 2）；以前带着一句不相干的 FileNotFoundError 报成程序失败。"""
        src = self.root / "plain.dxf"
        doc = ezdxf.new("R2018")
        doc.modelspace().add_line((0, 0), (1000, 0))
        doc.saveas(src)
        with patch.object(sys, "argv", ["lines_plan.py", str(src), "--out", str(self.root / "o"), "--oda", str(self.root / "no_such_converter")]), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                cli.main()
        self.assertEqual(cm.exception.code, 2)
        self.assertFalse((self.root / "o").exists())

    def test_a_dwg_the_converter_cannot_read_is_blocked_with_what_it_said(self):
        """T09：DWG 转不出 DXF 是输入的问题：报阻塞、把转换器说的话带上，不报成程序失败。"""
        src = self.root / "fake.dwg"                                   # 不是真的 DWG：只是让转换器被调用
        src.write_bytes(b"not a drawing; only here so that the converter gets called")
        exe = self.root / "fail.sh"
        exe.write_text("#!/bin/sh\necho 'error: invalid DWG magic number' >&2\nexit 3\n")
        exe.chmod(exe.stat().st_mode | 0o100)
        code, rec, out = self.run_cli(src, extra=["--oda", str(exe)])
        self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
        self.assertTrue(rec["blocked"][0].startswith("drawing_unreadable"), rec["blocked"])
        self.assertIn("退出码 3", rec["blocked"][0])
        self.assertIn("error: invalid DWG magic number", rec["blocked"][0])
        self.assertEqual([p.name for p in out.iterdir()], ["receipt.json"])

    def test_sections_missing_between_the_last_station_and_the_bow_are_blocked_with_the_range(self):
        """T09：图线抖动得厉害的合成图——站号自己都拼得出剖面，可是最后一站到首端之间都拼不出。
        以前搭网格时以 TypeError 失败；现在报阻塞，说清是哪一段。"""
        src, _ = build(CASES["boxy"], dict(noise_mm=100.0, seed=5), out=self.root, name="noisy")
        code, rec, out = self.run_cli(src)
        self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
        self.assertTrue(rec["blocked"][0].startswith("ring_without_section: 最后一站"), rec["blocked"])
        self.assertIn("个位置拼不出剖面（x = 58.9 到 77.8 米）", rec["blocked"][0])
        self.assertGreater(len(rec["rings_without_section"]), 100)
        self.assertEqual([p.name for p in out.iterdir()], ["receipt.json"])

    def test_existing_output_directory_is_refused(self):
        src = self.root / "plain.dxf"
        doc = ezdxf.new("R2018")
        doc.modelspace().add_line((0, 0), (1000, 0))
        doc.saveas(src)
        (self.root / "exists").mkdir()
        with patch.object(sys, "argv", ["lines_plan.py", str(src), "--out", str(self.root / "exists")]), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                cli.main()
        self.assertEqual(cm.exception.code, 2)
        self.assertEqual(sorted(p.name for p in (self.root / "exists").iterdir()), [])

    def test_opts_override_keeps_other_defaults(self):
        src = self.root / "plain.dxf"
        doc = ezdxf.new("R2018")
        doc.modelspace().add_line((0, 0), (1000, 0))
        doc.saveas(src)
        code, rec, _ = self.run_cli(src, extra=["--opts", '{"ring_n": 48}'])
        self.assertEqual(code, cli.EXIT["blocked"])
        self.assertEqual(rec["opts"], dict(cli.DEFAULT_OPTS, ring_n=48))
        self.assertEqual(rec["schema"], "lines-plan/1")


if __name__ == "__main__":
    unittest.main()
