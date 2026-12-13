"""候选解释接口（T26）：表头认不出、站号文字不成数时，调用方（智能体）把“每列是什么、站号是哪列哪行、表里的数乘多少是图纸单位”
作为候选解释交给流程（--table-interpretation，offset-interpretation/1）。流程不替调用方猜，但每一条候选解释都要被图纸证据核验
（回执的 table_interpretation_check）：在这次读法下，图上印的数、画的剖面、出的模型三者一致到交付门槛，图上带单位的尺寸文字也一致。
核住了才不算弱项（含义来自调用方这件事照记在假设里）；核不住记弱项 table_interpretation_unverified，科学几何过不了；
和图纸对不上的（两个甲板边线列对调）在视图登记就阻塞。读不通时 table-evidence.json 把中间识别结果和照着填的模板交回去。
只用合成的小船型（随意取的圆整数），不读任何真实图纸。"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ezdxf

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
import lines_plan as cli                                              # noqa: E402
import grade_by_use                                                   # noqa: E402
from synth_lines_plan import Form, build                              # noqa: E402
from linesplan.dxfio import Drawing                                   # noqa: E402
from linesplan.table import apply_interpretation, find_tables, parse_offset_table   # noqa: E402

TINY = Form(name="tiny", L=8.0, B=2.4, D=1.0, n=4, stations=[0, 1, 2, 3, 4], wls=[0.3, 0.6, 0.9], buttocks=[0.5, 1.0],
            aft_body=1.0, fore_body=3.0, bow_overhang=0.4, bilge=0.15, camber=0.03, sheer_aft=0.02, sheer_fwd=0.04,
            drafts={"A": 0.5, "B": 0.6})
# TINY 的各列（第 1 列站号）：BL｜三条水线｜主甲板边线半宽｜船底｜两条纵剖｜甲板边线高度
ITEMS = (("bl", None), ("wl", 0.3), ("wl", 0.6), ("wl", 0.9), ("deck_y", None), ("bottom", None), ("buttock", 0.5), ("buttock", 1.0), ("deck_z", None))
HEADERS = ("BL", "300WL", "600WL", "900WL", "主甲板边线", "船底", "500剖", "1000剖", "甲板边线")
GIBBERISH = ("甲一", "甲二", "甲三", "甲四", "甲五", "甲六", "甲七", "甲八", "甲九")
WORDS = {"bl": "bl", "deck_y": "deck half", "bottom": "bottom", "deck_z": "deck height"}


def columns_spec():
    out = {}
    for i, (role, p) in enumerate(ITEMS, 2):                    # 第 1 列是站号
        out[str(i)] = WORDS.get(role) or (f"wl {p * 1000:g}" if role == "wl" else f"buttock {p * 1000:g}")
    return out


def retitle_texts(src, dst, mapping):
    """把图里的文字按原文换成别的写法（模拟没见过的图纸表头），另存。返回换了几处。"""
    doc = ezdxf.readfile(src)
    n = 0
    for e in doc.modelspace():
        old = e.dxf.text if e.dxftype() == "TEXT" else (e.text if e.dxftype() == "MTEXT" else None)
        if old in mapping:
            new = mapping[old]
            (setattr(e.dxf, "text", new) if e.dxftype() == "TEXT" else setattr(e, "text", new))
            n += 1
    doc.saveas(dst)
    return n


def retitle_at(src, dst, spots, tol=0.05):
    """把给定坐标上的文字换掉（ spots = [(x, y, 新文字)] ）：只动这几处，不按原文猜。"""
    doc = ezdxf.readfile(src)
    n = 0
    for e in doc.modelspace():
        if e.dxftype() != "TEXT":
            continue
        p = e.dxf.insert
        for x, y, new in spots:
            if abs(p[0] - x) <= tol and abs(p[1] - y) <= tol:
                e.dxf.text, n = new, n + 1
                break
    doc.saveas(dst)
    return n


def run_cli(src, out, extra=()):
    argv = ["lines_plan.py", str(src), "--out", str(out), *extra]
    buf = io.StringIO()
    with patch.object(sys, "argv", argv), contextlib.redirect_stdout(buf):
        code = cli.main()
    return code, json.loads(buf.getvalue()), json.loads((Path(out) / "receipt.json").read_text(encoding="utf-8"))


def spec(**over):
    s = dict(schema="offset-interpretation/1", station_column=1, columns=columns_spec())
    s.update(over)
    return s


def grade_run(hull, out):
    """用定级工具读一个真实的运行目录（不是现场搭的回执）。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = grade_by_use.main(["--hull", str(hull), "--out", str(out)])
    return code, json.loads(buf.getvalue()), json.loads((Path(out) / "grading.json").read_text(encoding="utf-8"))


def kinds(rec):
    return [w.split(":")[0] for w in rec["weak"]]


class CandidateInterpretation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src, _ = build(TINY, {}, out=self.root / "gen", name="tiny")
        code, line, rec = run_cli(self.src, self.root / "base")
        assert code in (0, 10), rec.get("blocked")
        self.base_hull = (self.root / "base" / "hull.glb").read_bytes()

    def station_texts(self, src):
        """原表里站号文字的位置和值：[(x, y, 站号)]，和候选解释要的 {行号(从上往下数): 站号}。"""
        t0 = find_tables(Drawing(src))[0]
        ot = parse_offset_table(t0)
        texts = [t for (ri, ci), ts in t0.texts.items() if ci == ot.station_col for t in ts]
        return [(t.x, t.y, t.text) for t in texts], {str(t0.n_rows - ri): st for ri, st in ot.station_of_row.items()}

    def assert_verified(self, rec):
        chk = rec["table_interpretation_check"]
        self.assertEqual(chk["status"], "verified", json.dumps(chk["checks"], ensure_ascii=False))
        self.assertNotIn("table_interpretation_unverified", kinds(rec))
        self.assertTrue(any("候选解释" in a and "已拿图纸核住" in a for a in rec["assumptions"]), rec["assumptions"])

    def test_unrecognized_headers_are_recovered_by_a_candidate_interpretation(self):
        """表头全部换成没见过的写法：自动读法出不了和原表相同的模型；候选解释对了，模型和原表逐字节相同，
        核验记录是 verified，含义来自调用方这件事照记在假设里。"""
        n = retitle_texts(self.src, self.root / "odd.dxf", dict(zip(HEADERS, GIBBERISH)))
        self.assertEqual(n, len(HEADERS))
        code, line, rec = run_cli(self.root / "odd.dxf", self.root / "auto")
        hull = self.root / "auto" / "hull.glb"
        self.assertTrue(rec["status"] == "blocked" or not hull.is_file() or hull.read_bytes() != self.base_hull)
        code, line, rec = run_cli(self.root / "odd.dxf", self.root / "given", ["--table-interpretation", json.dumps(spec())])
        self.assertIn(rec["status"], ("partial", "complete"), rec.get("blocked"))
        self.assertEqual((self.root / "given" / "hull.glb").read_bytes(), self.base_hull)
        self.assertEqual(rec["table_interpretation"], spec())
        self.assert_verified(rec)
        self.assertIn("要人看图确认", next(a for a in rec["assumptions"] if "候选解释" in a))

    def test_non_numeric_station_labels_are_recovered_row_by_row(self):
        """站号写成“0号、1号…”（不是数字）：自动读法定不了站号列，阻塞并交出 table-evidence.json（带照着填的模板）；
        候选解释逐行给站号，模型和原表逐字节相同。"""
        spots, rows = self.station_texts(self.src)
        self.assertEqual(sorted(rows.values()), [0, 1, 2, 3, 4])
        n = retitle_at(self.src, self.root / "sta.dxf", [(x, y, f"{v}号") for x, y, v in spots])
        self.assertEqual(n, 5)
        code, line, rec = run_cli(self.root / "sta.dxf", self.root / "auto")
        self.assertEqual((code, rec["status"]), (4, "blocked"))
        self.assertTrue(any(b.startswith("no_station_column") for b in rec["blocked"]))
        ev = json.loads((self.root / "auto" / "table-evidence.json").read_text(encoding="utf-8"))[0]
        self.assertIsNone(ev["自动读法"]["站号列"])
        self.assertEqual([r["行"] for r in ev["表格文字"]], list(range(1, ev["行数"] + 1)))                   # 行号从上往下数：第 1 行最上面
        self.assertTrue(any("半宽值" in c for c in ev["表格文字"][0]["格"]), ev["表格文字"][0])             # 最上面一行是表头
        self.assertEqual([r["格"][0] for r in ev["表格文字"][-5:]], [f"{s}号" for s in range(5)])            # 往下依次是 0、1、2、3、4 号站（阅读顺序）
        self.assertIn("stations", ev["候选解释模板"])                                                     # 站号文字不是数字：模板里改成逐行给
        cells = [c for r in ev["表格文字"] for c in r["格"]]
        self.assertEqual(sum("号" in c for c in cells), 5)
        self.assertEqual(ev["候选解释模板"]["schema"], "offset-interpretation/1")
        self.assertIn("stations", ev["候选解释模板"])
        given = spec(stations=rows)
        code, line, rec = run_cli(self.root / "sta.dxf", self.root / "given", ["--table-interpretation", json.dumps(given)])
        self.assertIn(rec["status"], ("partial", "complete"), rec.get("blocked"))
        self.assertEqual((self.root / "given" / "hull.glb").read_bytes(), self.base_hull)
        self.assert_verified(rec)

    def test_row_by_row_stations_do_not_stand_in_for_the_station_column(self):
        """逐行给了 stations、也给了各列的含义，可没说站号是哪一列（T41 续三）：照旧拒绝，话里不再要一个已经给了的 stations，
        说清 stations 只定逐行的站号值、不定站号列——图上有站号列（格子是文字也算）就同时给 station_column，没有就不支持、不要猜列号。
        判断和门槛没有变：加上站号列号就是上一条的用法，核得住；站号格子里是数字、自动读法自己认得出站号列的图，不给 station_column 照收
        （拒绝只发生在站号列定不下来的时候）。"""
        spots, rows = self.station_texts(self.src)
        retitle_at(self.src, self.root / "sta.dxf", [(x, y, f"{v}号") for x, y, v in spots])
        given = spec(stations=rows)
        del given["station_column"]
        code, line, rec = run_cli(self.root / "sta.dxf", self.root / "nocol", ["--table-interpretation", json.dumps(given)])
        self.assertEqual((code, rec["status"]), (4, "blocked"))
        said = [b for b in rec["blocked"] if b.startswith("table_interpretation_rejected")]
        self.assertEqual(len(said), 1, rec["blocked"])
        for text in ("columns 非空时必须确定实际站号列", "已给 stations 只确定逐行站号值，不确定站号列", "请同时给 station_column",
                     "当前接口不支持逐行 stations 与非空 columns 并用", "不要猜列号"):
            self.assertIn(text, said[0])
        self.assertNotIn("或 stations", said[0])
        self.assertFalse((self.root / "nocol" / "hull.glb").exists())
        code, line, rec = run_cli(self.root / "sta.dxf", self.root / "withcol", ["--table-interpretation", json.dumps(spec(stations=rows))])
        self.assertIn(rec["status"], ("partial", "complete"), rec.get("blocked"))
        self.assert_verified(rec)
        _, numeric = self.station_texts(self.src)
        known = spec(stations=numeric)
        del known["station_column"]
        code, line, rec = run_cli(self.src, self.root / "known", ["--table-interpretation", json.dumps(known)])
        self.assertIn(rec["status"], ("partial", "complete"), rec.get("blocked"))
        self.assert_verified(rec)

    def test_a_wrong_interpretation_is_not_verified_and_says_why(self):
        """站号反着给（0 号站说成 4 号）：核验记录是 not_verified，弱项 table_interpretation_unverified 带着没过的数字；
        出的模型和原表不同；各列的见证线照记。核不住的解释不能悄悄当成核住了。"""
        _, rows = self.station_texts(self.src)
        flipped = {k: float(max(rows.values()) - v) for k, v in rows.items()}
        code, line, rec = run_cli(self.src, self.root / "wrong", ["--table-interpretation", json.dumps(spec(stations=flipped))])
        self.assertNotEqual(rec["status"], "failed", rec.get("error"))
        chk = rec["table_interpretation_check"]
        self.assertEqual(chk["status"], "not_verified")
        self.assertFalse(chk["checks"]["table_vs_mesh_mean"]["passed"])
        self.assertIn("table_interpretation_unverified", kinds(rec))
        item = next(w for w in rec["weak"] if w.startswith("table_interpretation_unverified"))
        self.assertIn("型值表对网格，平均", item)
        self.assertIn(str(chk["checks"]["table_vs_mesh_mean"]["value"]), item)
        hull = self.root / "wrong" / "hull.glb"
        self.assertTrue(rec["status"] == "blocked" or not hull.is_file() or hull.read_bytes() != self.base_hull)
        self.assertFalse(any("已拿图纸核住" in a for a in rec["assumptions"]))

    def test_columns_that_do_not_fit_the_drawing_block_at_registration(self):
        """半宽的甲板边线和高度的甲板边线对调：没有一对基准线能让两个侧视图同时对上，阻塞，核验记成没有做成。"""
        code, line, rec = run_cli(self.src, self.root / "swap",
                                  ["--table-interpretation", json.dumps(spec(columns={**columns_spec(), "6": "deck height", "10": "deck half"}))])
        self.assertEqual((code, rec["status"]), (4, "blocked"))
        self.assertTrue(rec["blocked"])
        self.assertEqual(rec["table_interpretation_check"]["status"], "not_verified")

    def test_specs_that_do_not_fit_the_table_are_rejected_with_a_reason(self):
        t = find_tables(Drawing(self.src))[0]
        for bad in (dict(schema="nope"), spec(station_column=99), spec(columns={"2": "左边一列"}),
                    spec(stations={"0": 1}), dict(schema="offset-interpretation/1", cell_scale=0.001),
                    dict(schema="offset-interpretation/1", cell_scale=-1), spec(extra_key=1), spec(stations={"1": "三"}),
                    spec(columns={**columns_spec(), "3": "wl 600"})):            # 两列同一个含义：后一列会盖住前一列的格子
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as cm:
                    apply_interpretation(parse_offset_table(t), bad)
                self.assertTrue(str(cm.exception))
        for text in ("{}", "[]", "not json"):
            argv = ["lines_plan.py", str(self.src), "--out", str(self.root / "x"), "--table-interpretation", text]
            with patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as cm:
                cli.main()
            self.assertEqual(cm.exception.code, 2)
        self.assertFalse((self.root / "x").exists())

    def test_cell_scale_rescales_the_printed_numbers(self):
        """表里的数据数字放大 1000 倍写（毫米数、图纸按米画）：cell_scale 0.001 换算回图纸单位，模型和原表相同。"""
        spots, _ = self.station_texts(self.src)
        keep = {(round(x, 3), round(y, 3)) for x, y, _ in spots}
        doc = ezdxf.readfile(self.src)
        n = 0
        for e in doc.modelspace():                              # 只动数据区里的整数数字文字（站号、表头不在其中）
            if e.dxftype() != "TEXT" or "." in e.dxf.text or not e.dxf.text.isdigit() or float(e.dxf.text) <= 4:
                continue
            p = e.dxf.insert
            if (round(p[0], 3), round(p[1], 3)) in keep:
                continue
            e.dxf.text, n = str(int(float(e.dxf.text) * 1000)), n + 1
        doc.saveas(self.root / "mm.dxf")
        self.assertGreater(n, 20)
        code, line, rec = run_cli(self.root / "mm.dxf", self.root / "scaled",
                                  ["--table-interpretation", json.dumps(spec(cell_scale=0.001))])
        self.assertIn(rec["status"], ("partial", "complete"), rec.get("blocked"))
        self.assertEqual((self.root / "scaled" / "hull.glb").read_bytes(), self.base_hull)
        self.assert_verified(rec)

    def test_label_numbers_are_normalized_by_the_drawing(self):
        """水线高度差十倍（300 写成 3000）：流程拿横剖线图里画的剖面定表头数字的单位，把它归一化，核验记录里如实记着依据。"""
        code, line, rec = run_cli(self.src, self.root / "wl10",
                                  ["--table-interpretation", json.dumps(spec(columns={**columns_spec(), "3": "wl 3000", "4": "wl 6000", "5": "wl 9000"}))])
        self.assertIn(rec["status"], ("partial", "complete"), rec.get("blocked"))
        self.assert_verified(rec)
        self.assertAlmostEqual(rec["table_interpretation_check"]["curves"]["label_unit_evidence"]["相对型值表的数"], 0.1, places=6)
        size = json.loads((self.root / "wl10" / "quality.json").read_text(encoding="utf-8"))["网格"]
        self.assertEqual([size["长"], size["宽"], size["高"]], [8.4, 2.4, 1.05])

    def test_the_grader_reads_a_real_run_that_used_an_interpretation(self):
        """真实运行目录（不是现场搭的回执）：定级工具读得到核验记录，核住了的和没核住的都不阻塞，各按各的弱项定级。"""
        for name, over, status in (("right", {}, "verified"), ("wrong", dict(stations={"3": 4.0, "4": 3.0, "5": 2.0, "6": 1.0, "7": 0.0}), "not_verified")):
            with self.subTest(name=name):
                code, line, rec = run_cli(self.src, self.root / name, ["--table-interpretation", json.dumps(spec(**over))])
                self.assertIn(rec["status"], ("partial", "complete"), rec.get("blocked"))
                code, line, res = grade_run(self.root / name, self.root / f"grade-{name}")
                self.assertEqual((code, line["status"]), (10, "partial"), line)
                self.assertEqual(res["report"]["table_interpretation"]["status"], status)
                self.assertEqual(res["level"], "display")                    # 这张小图认出的线不够多：只到视觉展示
        weak = json.loads((self.root / "grade-wrong" / "assumptions.json").read_text(encoding="utf-8"))["hull"]["weak"]
        self.assertIn("table_interpretation_unverified", [w.split(":")[0] for w in weak])


if __name__ == "__main__":
    unittest.main()
