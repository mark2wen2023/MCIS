"""三个视图对不上型值表时（no_view_registration），失败的回执要说清查到了哪一步（T36，Issue #109 评论 7647871956）。

以前只留一句“没有找到站线格”或者“找到了站线格，但没有一对长横线……”，分不出是站线格找到了、基准线不够，是半宽水线图的候选是空的，
还是半宽水线图的候选都找不到和它比例相同的纵剖面基准线。现在 registration.json 的 failure 里逐个坐标架、逐个站线格假设记着：
站线（句柄）、长横线（句柄）、收进来的线（句柄）、半宽水线图的候选（基准线、方向、比例、认出的线）、按共同比例试纵剖面图的每一次，
以及每条候选基准线、每个方向被拒绝的原因。只记录已经算出来的候选，不改任何一条判断；配准成立的图，输出和以前一样。
只有表、没画视图的图，型值表自己的格线会被当成“站线格”，诊断里要标出来。只用人工数据的合成图。"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import ezdxf
import numpy as np
from ezdxf.enums import TextEntityAlignment

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
import lines_plan as cli                                                          # noqa: E402
from linesplan import lines as L                                                  # noqa: E402
from synth_lines_plan import CASES, build                                         # noqa: E402


def strict_json(path):
    """证据文件必须是合乎标准的 JSON（定级工具遇到 NaN/Infinity 就不收）。"""
    return json.loads(Path(path).read_text(encoding="utf-8"), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))


def grid_dxf(path, rows):
    """一张只有表的图：画全格线，TEXT 居中，图纸单位毫米（Issue #109 描述的那一类，人工数据）。"""
    doc = ezdxf.new("R2013"); doc.header["$INSUNITS"] = 4
    msp = doc.modelspace(); n, m = len(rows), max(len(r) for r in rows)
    for i in range(n + 1):
        msp.add_line((0, -i * 12.0), (m * 60.0, -i * 12.0))
    for j in range(m + 1):
        msp.add_line((j * 60.0, 0), (j * 60.0, -n * 12.0))
    for i, row in enumerate(rows):
        for j, s in enumerate(row):
            if s:
                msp.add_text(s, dxfattribs={"height": 3.5}).set_placement(((j + 0.5) * 60.0, -(i + 0.5) * 12.0), align=TextEntityAlignment.MIDDLE_CENTER)
    doc.saveas(path)


ST = ["0", "1", "2", "3", "4"]
TABLE = {"站号": ST, "纵向位置(m)": ["0.000", "2.500", "5.000", "7.500", "10.000"], "WL0 0.000m": [".400", ".900", "1.100", ".800", ".300"],
         "WL1 0.750m": [".600", "1.200", "1.500", "1.100", ".500"], "WL2 1.500m": [".800", "1.400", "1.700", "1.300", ".700"]}
WITH_DECK = dict(TABLE, **{"主甲板边线": ["2.700", "2.700", "2.700", "2.600", "2.100"], "甲板边线": ["4.000", "4.000", "4.000", "3.900", "3.200"],
                           "船底": ["0.000", "0.000", "0.000", "0.200", "1.100"]})


class FailureOnTableOnlyDrawings(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="regfail-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def run_cli(self, path, name):
        out = self.root / name
        with patch.object(sys, "argv", ["lines_plan.py", str(path), "--out", str(out)]), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        return code, strict_json(out / "receipt.json"), out

    def check_table_only(self, path, name, deck):
        code, rec, out = self.run_cli(path, name)
        self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
        self.assertTrue(rec["blocked"][0].startswith("no_view_registration: "), rec["blocked"])
        self.assertFalse((out / "hull.glb").exists(), "三个视图没有对上型值表，不出模型")
        ev = strict_json(out / "registration.json")
        self.assertEqual(rec["registration"]["sha256"], __import__("hashlib").sha256((out / "registration.json").read_bytes()).hexdigest())
        self.assertEqual((ev["table_has_deck_columns"]["deck_y"], ev["table_has_deck_columns"]["deck_z"]), (deck, deck))
        self.assertIsNone(ev["views"], "配准没有成立，不能留下半截视图")
        self.assertTrue(rec["blocked"][0].endswith(ev["failure"]["text"]), "阻塞话的后半段就是 failure 里的人话")
        text = ev["failure"]["text"]
        self.assertIn("图上只找到型值表自己的格线，没有收进任何船体曲线", text)
        self.assertIn("收进来的线 0 条", text)
        self.assertIn("半宽水线图的候选 0 个", text)
        frames = ev["failure"]["frames"]
        self.assertEqual(sorted(tr["frame"] for tr in frames), [0, 90, 180, 270], "四个坐标架各试过一次，各留一份")
        for tr in frames:
            self.assertTrue(tr["steps"], "表自己的格线等间距，会被当成站线格假设")
            for st in tr["steps"]:
                self.assertTrue(st.get("lattice_in_table"), "套上的“站线格”就是型值表自己的列线，要标出来")
                self.assertEqual((st["long_lines_in_table"], len(st["long_lines"])), (len(st["long_lines"]), len(st["long_lines"])), "长横线都是表自己的行线")
                self.assertTrue(st["stations"] and all(v and all(line["handle"] for line in v) for v in st["station_lines"].values()), "站线和它的句柄")
                self.assertTrue(all(g["handles"] for g in st["long_lines"]), "长横线和它的句柄")
                self.assertEqual((st["curves"], st["plan"], st["plan_trace"]), ([], [], []), "没有船体曲线，后面各步都是空的")
                self.assertIn("半宽水线图没有候选", st["stopped"])
        return rec, ev

    def test_table_without_deck_columns(self):
        path = self.root / "a.dxf"
        grid_dxf(path, [["Field"] + ST] + [[k] + v for k, v in TABLE.items()])
        self.check_table_only(path, "a", False)

    def test_table_with_deck_columns_writes_the_evidence_too(self):
        """有甲板两列的图配准也没有成立时，各阶段查到了哪一步同样另存一份（以前这时不写 registration.json）。"""
        path = self.root / "deck.dxf"
        grid_dxf(path, [["项目"] + ST] + [[k] + v for k, v in WITH_DECK.items()])
        self.check_table_only(path, "deck", True)

    def test_registered_drawings_do_not_carry_a_failure_record(self):
        for case, style, name in (("boxy", dict(table_deck=False), "nodeck"), ("boxy", {}, "deck")):
            with self.subTest(name=name):
                src, _ = build(CASES[case], style, self.root, name)
                code, rec, out = self.run_cli(src, "run-" + name)
                self.assertNotIn("no_view_registration", [b.split(":")[0] for b in rec.get("blocked") or []], rec.get("blocked"))
                if (out / "registration.json").is_file():
                    self.assertNotIn("failure", strict_json(out / "registration.json"))


class RejectionReasons(unittest.TestCase):
    """每条候选基准线、每个方向为什么没有留下候选——直接喂数给 frame_candidates 核。判断本身没有变，只是把原因记下来。"""

    S = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
    A, B, C = np.array([2.7, 2.9, 3.0, 2.8, 2.6]), np.array([2.4, 2.7, 2.8, 2.6, 2.3]), np.array([2.0, 2.4, 2.5, 2.2, 1.8])
    COLS = [("wl", 500.0, A), ("wl", 1000.0, B), ("wl", 1500.0, C)]
    REF = np.full(5, np.nan)                                      # 型值表里没有参照列（没有甲板边线那一列）

    def go(self, Y, **kw):
        tr = []
        Y = np.array(Y, float)
        curves = [SimpleNamespace(handle=f"H{i}", xmin=0.0, xmax=1000.0) for i in range(len(Y))]      # 认线时只用到句柄和前后的范围
        out = L.frame_candidates(Y, curves, [0.0], self.REF, self.COLS, self.S, res=0.001, trace=tr, **kw)
        return out, tr

    def test_a_candidate_leaves_no_rejection_and_the_other_side_leaves_nothing(self):
        out, tr = self.go(np.array([self.A, self.B, self.C]) * 1000.0, snap=1000.0)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["sign"], out[0]["n"]), (1, 3))
        self.assertEqual(tr, [], "留下候选的那个方向不记拒绝；基准线另一侧没有曲线，也不记")

    def test_curves_that_cross_the_baseline_or_match_no_column(self):
        out, tr = self.go([[-100.0, 2900.0, 3000.0, 2800.0, 2600.0], [-100.0, -200.0, 500.0, 600.0, -300.0]], snap=1000.0)
        self.assertEqual(out, [])
        self.assertEqual(sorted((t["sign"], t["n_scale_rows"], t["scales"]) for t in tr), [(-1, 0, []), (1, 0, [])],
                         "基准线两侧都有曲线，可是每条都跨过基准线：两侧各记一条")
        self.assertTrue(all("没有一条整条落在这一侧" in t["reason"] for t in tr))

    def test_spread_too_large_and_no_unit_evidence(self):
        Y = np.array([[2700.0, 3100.0, 3600.0, 3000.0, 2500.0], [2400.0, 2900.0, 3300.0, 2700.0, 2200.0], [2000.0, 2600.0, 3000.0, 2300.0, 1800.0]])
        out, tr = self.go(Y, snap=None)
        self.assertEqual(out, [])
        self.assertTrue(tr[0]["n_scale_rows"] and tr[0]["scales"] == [], "有线也有列，只是各条线给出的比例离散都过不了门槛")
        self.assertIn("带单位的文字和站线格也没给出比例", tr[0]["reason"])

    def test_with_unit_evidence_every_scale_is_tried_and_counted(self):
        Y = np.array([[2700.0, 3100.0, 3600.0, 3000.0, 2500.0], [2400.0, 2900.0, 3300.0, 2700.0, 2200.0], [2000.0, 2600.0, 3000.0, 2300.0, 1800.0]])
        out, tr = self.go(Y, snap=1000.0)
        self.assertEqual(out, [])
        self.assertEqual(tr[0]["scales"], [1000.0, 100.0, 10.0, 1.0], "带单位的文字和站线格给出的四个比例都试了")
        self.assertEqual(tr[0]["n_matched"], [0, 0, 0, 0], "每个比例各认出几条")
        self.assertIn("认出的曲线都不到两条", tr[0]["reason"])

    def test_no_common_scale_with_the_plan(self):
        out, tr = self.go(np.array([self.A, self.B, self.C]) * 500.0, s_fixed=1000.0)
        self.assertEqual(out, [])
        self.assertIn("两个视图没有共同的比例", tr[0]["reason"])

    def test_common_scale_accepted_then_too_few_matches_is_still_a_rejection(self):
        """带单位的文字给出的比例里有半宽水线图那一个，共同的比例这一关过了；可是按它去认，一条线都对不上——照旧不留候选。"""
        out, tr = self.go(np.array([self.A, self.B, self.C]) * 500.0, s_fixed=1000.0, snap=1000.0)
        self.assertEqual(out, [])
        self.assertIn("认出的曲线都不到两条", tr[0]["reason"])
        self.assertEqual((tr[0]["scales"], tr[0]["n_matched"]), ([1000.0], [0]), "共同的比例定了以后只按它认一次")


if __name__ == "__main__":
    unittest.main()
