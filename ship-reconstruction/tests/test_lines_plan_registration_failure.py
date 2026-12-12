"""三个视图对不上型值表时（no_view_registration），失败的回执要说清查到了哪一步（T36，Issue #109 评论 7647871956）。

以前只留一句“没有找到站线格”或者“找到了站线格，但没有一对长横线……”，分不出是站线格找到了、基准线不够，是半宽水线图的候选是空的，
还是半宽水线图的候选都找不到和它比例相同的纵剖面基准线。现在 registration.json 的 failure 里逐个坐标架、逐个站线格假设记着：
站线（句柄）、长横线（句柄）、收进来的线（句柄）、半宽水线图的候选（基准线、方向、比例、认出的线）、按共同比例试纵剖面图的每一次，
以及每条候选基准线、每个方向被拒绝的原因。只记录已经算出来的候选，不改任何一条判断；配准成立的图，输出和以前一样。
只有表、没画视图的图，型值表自己的格线会被当成“站线格”，诊断里要标出来。只用人工数据的合成图。
T36 第二阶段（Issue #109 评论 7648892662、7649054182、7649642302、7649800925）：
  ⑤ 没有参照列时，带单位的文字和站线格给出的比例排在一对候选都没有的判断前面（以前在它后面，永远轮不到）；给出的候选照样要过“和半宽水线图的比例相近”
     和“认出的曲线不少于两条”，比例本身不算配准成立；有参照列的那条路一步不变；
  ⑥ 一对候选都没有时，记下三个必要条件各过了多少——整条落在这一侧的曲线、和某一列在三个以上的站上都有非零的数、列里各站的数不全相同；
  ⑦ 型值表只有各条水线的半宽、没有任何高度值时，纵剖面图配不起来是证据不足，话里直说，不出模型。
T41（Issue #109 评论 7652777630）：两类提示分开，结论的记号写在 failure.conclusion 里。配准门槛一条没有改，两类都照旧阻塞、不出模型——
  ⑧ 纵剖面图的检查做了、留下了逐条的记录，每一条都是表里没有可比的高度列（不再要求每一条都有整侧曲线）：开头就说“当前识读结果缺少可比高度值”；
  ⑨ 纵剖面图的检查一条记录都没有（各坐标架里都没有找到站线格，或者半宽水线图没有留下候选）：开头说“纵剖面图的检查没有开始”，
     不下“图上没有高度值”的结论，提示先查分列、表头和站号方向。
T41 续（Issue #109 评论 7656086385）：第一类提示的后半句只说纵剖比对用的高度列——“按当前读法，用于纵剖比对的高度列中，没有一列在至少三个站上有非零值”，
  不再说成整张型值表没有这样的列（水线半宽列另有非零值，两者并不矛盾）。配准门槛照旧没有改。"""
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
from linesplan.dxfio import Drawing                                                # noqa: E402
from linesplan.table import find_tables, parse_offset_table                          # noqa: E402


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


S5 = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
A5, B5, C5 = (np.array(v) for v in ([2.7, 2.9, 3.0, 2.8, 2.6], [2.4, 2.7, 2.8, 2.6, 2.3], [2.0, 2.4, 2.5, 2.2, 1.8]))     # 纵剖面图里三条曲线在五个站上的高度（米）
NO_REF = np.full(5, np.nan)                                                            # 型值表里没有参照列（没有甲板边线那一列）
NO_HEIGHT = [("bottom", None, np.full(5, np.nan)), ("deck_z", None, np.full(5, np.nan))]              # 型值表里没有高度值：这两列一个数都没有


def profile_trial(Y, cols, **kw):
    """纵剖面图按一个半宽水线图的候选试过一次留下的记录，按 registration.json 里的样子包好。Y 是各条曲线在五个站上的高度（图纸单位）。
    判断本身没有变，这里只取 frame_candidates 留下的逐条记录。"""
    trace = []
    Y = np.array(Y, float)
    curves = [SimpleNamespace(handle=f"H{i}", xmin=0.0, xmax=1000.0) for i in range(len(Y))]         # 认线时只用到句柄和前后的范围
    L.frame_candidates(Y, curves, [0.0], NO_REF, cols, S5, res=0.001, trace=trace, **kw)
    return dict(plan=[dict(y=0.0, sign=1, s_t=1000.0)], profile=[dict(profile_trace=trace, profile=[])],
                stopped="纵剖面图没有候选：半宽水线图的候选各试了一次，都找不到和它比例相同的纵剖面基准线（逐条的原因在 profile_trace）")


def traces_of(step):
    """一个坐标架、一个站线格假设的 registration.json failure.frames。"""
    return [dict(frame=0, steps=[dict(stations=list(S5), long_lines=[dict(y=0.0, handles=["H9"])], curves=["H0"], **step)])]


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
        self.assertEqual(ev["failure"]["conclusion"], "table_lattice_only", "结论的记号")
        self.assertTrue(text.startswith("图上只找到型值表自己的格线，没有收进任何船体曲线"), "结论写在最前面")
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

    def go(self, Y, cols=None, ref=None, **kw):
        tr = []
        Y = np.array(Y, float)
        curves = [SimpleNamespace(handle=f"H{i}", xmin=0.0, xmax=1000.0) for i in range(len(Y))]      # 认线时只用到句柄和前后的范围
        out = L.frame_candidates(Y, curves, [0.0], self.REF if ref is None else ref, self.COLS if cols is None else cols, self.S, res=0.001, trace=tr, **kw)
        return out, tr

    NO_HEIGHT = [("bottom", None, np.full(5, np.nan)), ("deck_z", None, np.full(5, np.nan))]      # 型值表里没有高度值：这两列一个数都没有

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
        self.assertTrue(all(t["rows_check"]["whole_side"] == 0 for t in tr), "三个必要条件里第一条就没过：没有一条曲线整条落在这一侧")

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

    def test_unit_seeds_come_before_the_empty_check_and_still_need_two_matched_curves(self):
        """型值表里没有参照列、一对比例候选都没有（拿来比的列里没有一列在三个以上的站上印着非零的数）：带单位的文字和站线格给出的比例照样拿去试。
        以前在这一步之前就返回了，这些比例根本没有试过（T36 第二阶段）。试了也没有线认得出——表里没有数可对，照旧不留候选。"""
        Y = np.array([self.A, self.B, self.C]) * 1000.0
        out, tr = self.go(Y, cols=self.NO_HEIGHT, snap=1000.0)
        self.assertEqual(out, [])
        self.assertEqual(len(tr), 1)
        self.assertEqual((tr[0]["scales"], tr[0]["n_matched"]), ([1000.0, 100.0, 10.0, 1.0], [0, 0, 0, 0]), "四个比例都试了，各认出 0 条")
        self.assertIn("认出的曲线都不到两条", tr[0]["reason"])
        self.assertEqual(tr[0]["rows_check"], dict(curves=3, whole_side=3, cols=1, cols_with_3_nonzero=0, pairs_ge3=0, pairs_varying=0))      # 两个空列并成一列
        self.assertEqual((tr[0]["n_scale_rows"], tr[0]["rows_check"]["pairs_varying"]), (0, 0), "留下的候选对数就是第三个条件过了的对数")
        out, tr = self.go(Y, cols=self.NO_HEIGHT, snap=1000.0, s_fixed=1000.0)
        self.assertEqual((out, tr[0]["scales"], tr[0]["n_matched"]), ([], [1000.0], [0]), "共同的比例过了，按它认，一条线都对不上：不留候选")

    def test_rounding_the_scale_uses_the_unit_evidence_the_caller_names(self):
        """比例的候选按一份单位证据给，回归出来的比例取整按调用方指定的那一份（可以不是同一个）。表里的数比曲线差千分之四，回归出来的比例是 996 上下：
        取整的那一份是 750 时它不是 750 的整数次方，不取整；是 1000 时取整成 1000。以前配准成立的图走的是前一种以前的取法，比例一步不差。"""
        Y = np.array([self.A, self.B, self.C]) * 1000.0
        cols = [("wl", 500.0, self.A * 1.004), ("wl", 1000.0, self.B * 1.004), ("wl", 1500.0, self.C * 1.004)]
        out, _ = self.go(Y, cols=cols, snap=1000.0, snap_to=750.0)
        out2, _ = self.go(Y, cols=cols, snap=1000.0, snap_to=1000.0)
        out3, _ = self.go(Y, cols=cols, snap=1000.0)
        self.assertEqual((len(out), len(out2), len(out3)), (1, 1, 1))
        self.assertNotAlmostEqual(out[0]["s_t"], 1000.0, places=3, msg="按 750 取整：996 不是它的整数次方，留着回归出来的比例")
        self.assertAlmostEqual(out[0]["s_t"] * 1.004 / 1000.0, 1.0, places=9)
        self.assertAlmostEqual(out2[0]["s_t"], 1000.0, places=9, msg="按 1000 取整：离 1000 不到 1.5%，取整成 1000")
        self.assertEqual(out3[0]["s_t"], out2[0]["s_t"], "不指定时取整也按 snap")

    def test_zero_rows_with_unit_seeds_that_do_not_match_the_plan(self):
        """没有参照列、一对候选都没有，带单位的文字给出的比例又都和半宽水线图的比例不相近：记下试过哪些比例，原因是两个视图没有共同的比例。"""
        out, tr = self.go(np.array([self.A, self.B, self.C]) * 1000.0, cols=self.NO_HEIGHT, snap=1000.0, s_fixed=730.0)
        self.assertEqual(out, [])
        self.assertIn("两个视图没有共同的比例", tr[0]["reason"])
        self.assertEqual(tr[0]["scales"], [1000.0, 100.0, 10.0, 1.0], "比较过的比例要记下来")
        self.assertEqual(tr[0]["n_matched"], [], "不相近，一个都没有拿去认")
        self.assertTrue(tr[0]["rows_check"]["whole_side"] and not tr[0]["rows_check"]["cols_with_3_nonzero"])

    def test_no_curve_wholly_on_that_side_stops_before_the_unit_seeds(self):
        """基准线这一侧一条整条落在这一侧的曲线都没有：比例再对也没有线能按它认，和以前一样到此为止，不拿比例去试。"""
        out, tr = self.go([[-100.0, 2900.0, 3000.0, 2800.0, 2600.0]], cols=self.NO_HEIGHT, snap=1000.0, s_fixed=1000.0)
        self.assertEqual(out, [])
        self.assertEqual((tr[0]["scales"], tr[0]["n_matched"]), ([], []))
        self.assertEqual(tr[0]["rows_check"]["whole_side"], 0)

    def test_with_a_reference_column_the_unit_seeds_are_not_consulted(self):
        """有参照列的那条路一步不变：参照列只在两个站上有数（凑不满三个），一对候选都没有时就返回，带单位的文字不参与。"""
        out, tr = self.go(np.array([self.A, self.B, self.C]) * 1000.0, cols=self.NO_HEIGHT, ref=np.array([np.nan, np.nan, 2.9, np.nan, np.nan]), snap=1000.0)
        self.assertEqual(out, [])
        self.assertEqual((tr[0]["scales"], tr[0]["n_matched"]), ([], []))
        self.assertNotIn("rows_check", tr[0])
        self.assertIn("没有一条整条落在这一侧", tr[0]["reason"])


class TableWithoutAnyHeightValue(unittest.TestCase):
    """型值表只有各条水线的半宽，没有任何高度值（船底、各纵剖线、甲板边线的高度一列都没有）：纵剖面图的曲线没有表里的数可对。
    独立验收方的五份历史合成图就停在这里（Issue #109 评论 7649800925）。这是证据不足：照实阻塞、说清楚，不出模型，也不把比例本身当配准成立。
    开头那一句结论分两类（T41，Issue #109 评论 7652777630）：检查做了、表里没有可比的高度列，是这一类；检查一条记录都没有，是另一类，不下“图上没有高度值”的结论。"""

    def wl_only(self, root):
        """只有各条水线的半宽的合成图，加上把船底、各纵剖线两列标成待定的人工解释。"""
        src, _ = build(CASES["boxy"], dict(table_deck=False), root, "wl-only")
        table = parse_offset_table(find_tables(Drawing(src))[0])
        columns = {str(c.index + 1): ("unknown" if c.role in ("bottom", "buttock") else cli._role_word(c)) for c in table.columns}
        return src, json.dumps(dict(schema="offset-interpretation/1", table=1, station_column=1, columns=columns))

    def test_profile_without_table_observations_is_insufficient_evidence(self):
        root = Path(tempfile.mkdtemp(prefix="regfail-height-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        src, _ = build(CASES["boxy"], dict(table_deck=False), root, "wl-only")
        table = parse_offset_table(find_tables(Drawing(src))[0])
        columns = {str(c.index + 1): ("unknown" if c.role in ("bottom", "buttock") else cli._role_word(c)) for c in table.columns}
        interp = dict(schema="offset-interpretation/1", table=1, station_column=1, columns=columns)
        out = root / "out"
        with patch.object(sys, "argv", ["lines_plan.py", str(src), "--out", str(out), "--table-interpretation", json.dumps(interp)]), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        rec, ev = strict_json(out / "receipt.json"), strict_json(out / "registration.json")
        self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
        self.assertIn("no_view_registration", [b.split(":")[0] for b in rec["blocked"]])
        self.assertFalse((out / "hull.glb").exists(), "证据不足，不出模型")
        text = next(b for b in rec["blocked"] if b.startswith("no_view_registration"))
        self.assertTrue(text.endswith(ev["failure"]["text"]), "阻塞话的后半段就是 failure 里的人话")
        self.assertEqual(ev["failure"]["conclusion"], "no_comparable_height_column", "结论的记号")
        self.assertTrue(ev["failure"]["text"].startswith("当前识读结果缺少可比高度值"), "结论写在最前面")
        self.assertIn("这是证据不足，配准不成立，不出模型；不是把线认错了", text)
        self.assertIn("请先核对型值表的表头和分列", text)
        self.assertIn("或者补充可核验的纵剖高度观测", text)
        self.assertNotIn("纵剖面图的检查没有开始", text, "检查做了，不是另一类")
        # T41 续：后半句只说“按当前读法”纵剖比对用的高度列。这张表的纸面上，水线半宽列有好几列在三个以上的站上印着非零的数，
        # 标成船底、纵剖的几列也印着数——是这次给的读法把它们当成了未知的列。所以说“整张表没有这样的列”不对，必须带着“按当前读法”
        self.assertIn("按当前读法，用于纵剖比对的高度列中，没有一列在至少三个站上有非零值", text)
        self.assertNotIn("型值表里没有一列在三个以上的站上印着非零的数", text)
        printed = {}
        for (_station, role, param), (value, *_rest) in table.cells.items():
            if value:                                                     # 纸面上印着非零的数的格
                printed[(role, param)] = printed.get((role, param), 0) + 1
        self.assertGreaterEqual(sum(1 for (role, _), n in printed.items() if role == "wl" and n >= 3), 2, "水线半宽列有好几列在三个以上的站上印着非零的数")
        self.assertTrue([1 for (role, _), n in printed.items() if role in ("bottom", "buttock") and n >= 3], "纸面上船底、纵剖几列也印着数；当前读法把它们当成未知的列")
        records = [r for tr in ev["failure"]["frames"] for st in tr["steps"] if st.get("plan") for t in st["profile"] for r in t["profile_trace"]]
        self.assertTrue(records)
        for r in records:
            c = r["rows_check"]
            self.assertTrue(c["whole_side"] and c["cols_with_3_nonzero"] == 0 and c["pairs_ge3"] == 0, "曲线是有的，拿来比的高度列里没有一列在三个以上的站上印着非零的数")
            self.assertEqual(r["n_scale_rows"], 0)
            if "两个视图没有共同的比例" in r["reason"]:                    # 这个半宽水线图的候选（多半是碰巧留下的）比例和带单位的文字给出的都不相近
                self.assertEqual(r["n_matched"], [])
            else:
                self.assertEqual(r["n_matched"], [0] * len(r["scales"]), "拿去认的比例，一条线都对不上")
                self.assertIn("认出的曲线都不到两条", r["reason"])
            self.assertTrue(all(n < 2 for n in r["n_matched"]), "比例本身不算配准成立：认出的曲线不到两条就不留候选")
        self.assertTrue(any(r["n_matched"] for r in records), "半宽水线图真正的那个候选，纵剖面图是按共同的比例认过、认不出")

    def test_the_step_records_whose_unit_evidence_it_used(self):
        """每个站线格假设记着：单位证据是不是自己换的、全局那一个站线格是不是它、留下的半宽水线图候选的比例和带单位的文字给出的比例相不相近。"""
        root = Path(tempfile.mkdtemp(prefix="regfail-height-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        src, _ = build(CASES["boxy"], dict(table_deck=False), root, "wl-only")
        table = parse_offset_table(find_tables(Drawing(src))[0])
        columns = {str(c.index + 1): ("unknown" if c.role in ("bottom", "buttock") else cli._role_word(c)) for c in table.columns}
        out = root / "out"
        with patch.object(sys, "argv", ["lines_plan.py", str(src), "--out", str(out), "--table-interpretation", json.dumps(dict(schema="offset-interpretation/1", table=1, station_column=1, columns=columns))]), \
                contextlib.redirect_stdout(io.StringIO()):
            cli.main()
        ev = strict_json(out / "registration.json")
        steps = [st for tr in ev["failure"]["frames"] for st in tr["steps"] if st.get("plan")]
        self.assertTrue(steps)
        true = max(steps, key=lambda st: len(st["stations"]))                  # 套上的站最多的那个：视图自己的站线格
        ue = true["unit_evidence"]
        self.assertEqual((ue["from_this_lattice"], ue["global_seed_lattice_is_this"]), (True, True), "这张图的站线格就是全局那一个")
        self.assertAlmostEqual(ue["snap"], 1000.0, places=6)
        self.assertEqual(len(ue["seeds"]), 4)
        self.assertTrue(true["plan"][0]["s_t"] / ue["seeds"][-1] - 1 < 1e-9 or abs(true["plan"][0]["s_t"] / ue["seeds"][-1] - 1) < 1e-6)
        for st in steps:
            self.assertEqual(len(st["unit_evidence"]["plan_scale_within_5pct_of_a_seed"]), len(st["plan"]))
            for c, ok in zip(st["plan"], st["unit_evidence"]["plan_scale_within_5pct_of_a_seed"]):
                self.assertEqual(ok, any(abs(c["s_t"] / s - 1) <= 0.05 for s in st["unit_evidence"]["seeds"]))

    def test_records_without_a_whole_side_curve_do_not_hide_the_conclusion(self):
        """验收方那类分米取整的水线表：97 条纵剖记录里 81 条这一侧有整条落在这一侧的曲线，16 条没有（Issue #109 评论 7652777630）。
        以前那句结论要求每一条记录都有整侧曲线，于是开头没有结论。可比的高度列有没有、整侧曲线有没有是两回事：没有可比的列，开头就说。"""
        with_side = profile_trial(np.array([A5, B5, C5]) * 1000.0, NO_HEIGHT, snap=1000.0)               # 一条记录，三条曲线都整条落在这一侧
        crossing = profile_trial([[-100.0, 2900.0, 3000.0, 2800.0, 2600.0]], NO_HEIGHT, snap=1000.0, s_fixed=1000.0)     # 两条记录，这一侧一条整曲线都没有
        self.assertEqual([r["rows_check"]["whole_side"] for t in (with_side, crossing) for r in t["profile"][0]["profile_trace"]], [3, 0, 0])
        traces = traces_of(profile_trial(np.array([A5, B5, C5]) * 1000.0, NO_HEIGHT, snap=1000.0))
        traces[0]["steps"][0]["profile"] += crossing["profile"]
        key, headline = L.registration_failure_conclusion(traces)
        self.assertEqual(key, "no_comparable_height_column")
        self.assertTrue(headline.startswith("当前识读结果缺少可比高度值"), "结论写在最前面")
        self.assertIn("（3 条记录）、一条都没留下", headline)
        self.assertIn("这是证据不足，配准不成立，不出模型；不是把线认错了", headline)
        self.assertIn("请先核对型值表的表头和分列", headline)
        self.assertIn("或者补充可核验的纵剖高度观测", headline)
        text = L.registration_failure_text(traces)
        self.assertTrue(text.startswith(headline))
        self.assertNotIn("纵剖面图的检查没有开始", text, "检查做了，不是另一类")

    def test_the_conclusion_talks_only_about_the_columns_compared_with_the_profile_curves(self):
        """T41 续（Issue #109 评论 7656086385）：第一类的后半句以前说“型值表里没有一列在三个以上的站上印着非零的数”，
        把纵剖高度列的检查结果说成了整张型值表的结论。水线半宽列在三个以上的站上有非零值、纵剖比对用的高度列一列都没有，两者并不矛盾：现在只说后者。"""
        traces = traces_of(profile_trial(np.array([A5, B5, C5]) * 1000.0, NO_HEIGHT, snap=1000.0))
        key, headline = L.registration_failure_conclusion(traces)
        self.assertEqual(key, "no_comparable_height_column")
        self.assertIn("按当前读法，用于纵剖比对的高度列中，没有一列在至少三个站上有非零值，纵剖面图的曲线没有数可对", headline)
        self.assertNotIn("型值表里没有一列在三个以上的站上印着非零的数", headline)
        self.assertIn("这是证据不足，配准不成立，不出模型；不是把线认错了", headline)
        self.assertNotIn("纵剖面图的检查没有开始", headline, "检查做了，不是另一类")
        self.assertEqual(L.registration_failure_text(traces)[:len(headline)], headline, "结论原样写在阻塞话的最前面")

    def test_without_any_profile_record_nothing_is_concluded_about_the_drawing(self):
        """验收方那类无框的水线表：四个坐标架都没有进入站线格后的比对，纵剖面图一条记录都没有（Issue #109 评论 7652777630）。
        空集合说明不了图上有没有高度值：开头说检查没有开始、不下“图上没有高度值”的结论，提示先查分列、表头和站号方向；
        不说证据不足，也不说缺少可比高度值。"""
        def check(steps, why):
            traces = [dict(frame=f, steps=steps) for f in (0, 90, 180, 270)]
            key, headline = L.registration_failure_conclusion(traces)
            self.assertEqual(key, "profile_check_not_started")
            self.assertTrue(headline.startswith(f"纵剖面图的检查没有开始（{why}），所以这里不下“图上没有高度值”的结论。"), headline)
            text = L.registration_failure_text(traces)
            self.assertTrue(text.startswith(headline), "结论写在最前面")
            self.assertNotIn("缺少可比高度值", text)
            self.assertNotIn("这是证据不足", text)
            return headline
        headline = check([], "各坐标架里都没有找到等间距的站线格")
        for ask in ("是怎么分列的", "表头写的是什么", "站号沿哪个方向"):
            self.assertIn(ask, headline)
        self.assertIn("--table-evidence-only", headline)
        no_plan = dict(plan_trace=[], stopped="半宽水线图没有候选：每条长横线、每个方向都试过，都没有留下候选（逐条的原因在 plan_trace）")
        self.assertIn("先看下面半宽水线图为什么没有留下候选", check(traces_of(no_plan)[0]["steps"], "半宽水线图没有留下候选"))
        no_profile = profile_trial(np.array([A5, B5, C5]) * 1000.0, NO_HEIGHT, snap=1000.0) | dict(profile=[])      # 半宽水线图有候选，纵剖面图一步都没有试
        check(traces_of(no_profile)[0]["steps"], "纵剖面图这一步没有留下逐条的记录")

    def test_a_table_with_a_comparable_height_column_gets_neither_of_the_two(self):
        """表里有可比的高度列、只是纵剖面图的曲线对不上（这里是两个视图没有共同的比例）：不是这两类，开头不下这两种结论，逐条的原因照旧。"""
        traces = traces_of(profile_trial(np.array([A5, B5, C5]) * 500.0, [("bottom", None, A5)], s_fixed=1000.0))
        self.assertTrue(all("rows_check" not in r for r in traces[0]["steps"][0]["profile"][0]["profile_trace"]))
        key, headline = L.registration_failure_conclusion(traces)
        self.assertEqual((key, headline), (None, ""))
        text = L.registration_failure_text(traces)
        self.assertIn("两个视图没有共同的比例", text)
        self.assertNotIn("缺少可比高度值", text)
        self.assertNotIn("纵剖面图的检查没有开始", text)

    def test_no_lattice_anywhere_says_the_profile_check_never_started(self):
        """整张图里一处等间距的站线格都套不上时（验收方那类无框的水线表就是这样），从命令行走一遍：照旧阻塞、不出模型，
        阻塞话的后半段是“纵剖面图的检查没有开始……”，记号是 profile_check_not_started。这里让站线格的查找一处都套不上，图本身还是合成小船。"""
        root = Path(tempfile.mkdtemp(prefix="regfail-nolattice-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        src, interp = self.wl_only(root)
        out = root / "out"
        with patch.object(sys, "argv", ["lines_plan.py", str(src), "--out", str(out), "--table-interpretation", interp]), \
                patch.object(L, "find_lattices", return_value=[]), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        rec, ev = strict_json(out / "receipt.json"), strict_json(out / "registration.json")
        self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
        self.assertIn("no_view_registration", [b.split(":")[0] for b in rec["blocked"]])
        self.assertFalse((out / "hull.glb").exists(), "不下“图上没有高度值”的结论，也照旧不出模型")
        self.assertEqual(ev["failure"]["conclusion"], "profile_check_not_started")
        self.assertEqual([(tr["frame"], tr["steps"]) for tr in ev["failure"]["frames"]], [(f, []) for f in (0, 90, 180, 270)])
        text = next(b for b in rec["blocked"] if b.startswith("no_view_registration"))
        self.assertTrue(text.endswith(ev["failure"]["text"]), "阻塞话的后半段就是 failure 里的人话")
        self.assertIn("纵剖面图的检查没有开始（各坐标架里都没有找到等间距的站线格），所以这里不下“图上没有高度值”的结论。"
                      "请先检查型值表是怎么分列的、表头写的是什么、站号沿哪个方向", text)
        self.assertNotIn("缺少可比高度值", text)
        self.assertNotIn("这是证据不足", text)


if __name__ == "__main__":
    unittest.main()
