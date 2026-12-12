"""图纸上的证据互相矛盾时的收敛测试（Issue #109 的 QA-08C 提的五类）。

带单位的尺寸文字（站距、船宽、船长）以前只拿中位数定比例、报一句“几条里几条一致”，对不上的被多数压掉，不留痕迹；
站线格旁边的站号文字、贴着水线画的标注工具不读；表头里单个水线数写错位也分不出来。核的是：
  ① 印的船宽、站距和图对不上，船长印了两遍数不一样：对不上的那条和“型值表的数对图上曲线的比例”不符、其余几条相符——记弱项、留着句柄，不拿来定比例、搭法也不读它，模型不变；科学几何过不了；
  ② 图上只有两条带单位的文字、互相矛盾（分不出哪一条对）：两条建模路径都不建模，证据留着；调用方核过以后用 --units-per-m 给出和其中一条一致的比例
     才往下走，记弱项；给的和哪一条都对不上，照旧 scale_conflict；
  ③ 图上格子线旁边的站号文字对调了两个：记下来（模型不用这些文字，模型不变）；一整排站号都错开一站：站线格的编号多半错了，两条路径都阻塞；
     型值表里两行站号对调：读表如实阻塞；
  ④ 表头一个水线数写错位（纵剖面图里没有同一高度的长横线）：记弱项；贴着水线画的标注挪到别的线上：记下来，模型不变；
  ⑤ 没有这些问题的图，回执里不多出任何一项，模型和以前逐字节相同。
只用合成的小船型（随意取的圆整数），不读任何真实图纸。"""
import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch

import ezdxf

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
import lines_plan as cli                                             # noqa: E402
from linesplan.dxfio import Drawing                                  # noqa: E402
from linesplan.table import find_tables                              # noqa: E402
from synth_lines_plan import CASES, build                            # noqa: E402

RECORDS = ("labelled_dimensions", "station_labels", "wl_header_lines", "wl_labels")
STANDARD_SHA = "662a75a3c0b9d31d"                                    # 这张方驳形图一直出的模型
GRID = dict(grid=True, deck_same=True)                               # 三个视图的格子线都画出来并标注的画法


def strict_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def kinds(items):
    return {w.split(":")[0] for w in items}


def where(e):
    """文字实际放的位置（对齐着放的是对齐点）。"""
    return e.get_placement()[1]


def place(e, pt):
    e.set_placement(pt, align=e.get_placement()[0])


class Pen:
    """在一张合成图上改文字。"""

    def __init__(self, src):
        self.doc = ezdxf.readfile(src)
        self.msp = self.doc.modelspace()
        self.tab = {tx.handle for t in find_tables(Drawing(src)) for v in t.texts.values() for tx in v}     # 表格里的文字

    def text(self, value, inside=None):
        hit = self.texts(value, inside)
        assert len(hit) == 1, (value, len(hit))
        return hit[0]

    def texts(self, value, inside=None):
        return [e for e in self.msp.query("TEXT") if e.dxf.text.strip() == value and (inside is None or (e.dxf.handle in self.tab) == inside)]

    def pair_right(self, label, value, new):
        """同一行、这一对右边再写一对，数换成 new。"""
        gap = where(value).x - where(label).x + 6 * label.dxf.height
        for e in (label, value):
            n = e.copy()
            self.msp.add_entity(n)
            place(n, (where(e).x + gap, where(e).y))
            n.dxf.text = new if e is value else e.dxf.text

    def save(self, dst):
        self.doc.saveas(dst)
        return dst


class EvidenceConflicts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        warnings.simplefilter("ignore")
        cls.root = Path(tempfile.mkdtemp(prefix="conflicts-"))
        cls.addClassCleanup(shutil.rmtree, cls.root, ignore_errors=True)
        cls.base, _ = build(CASES["boxy"], {}, cls.root, "base")
        cls.grid, _ = build(CASES["boxy"], GRID, cls.root, "grid")
        cls.src = {"base": cls.base, "grid": cls.grid}
        for name, old, new in (("a", "11m", "12.5m"), ("b", "2.8m", "3m")):           # 印的船宽、站距和图对不上
            p = Pen(cls.base)
            p.text(old).dxf.text = new
            cls.src[name] = p.save(cls.root / f"{name}.dxf")
        p = Pen(cls.base)                                                            # 船长印了两遍，数不一样
        p.pair_right(p.text("船长:"), p.text("56m"), "60m")
        cls.src["c"] = p.save(cls.root / "c.dxf")
        p = Pen(cls.base)                                                            # 只剩两条船宽，互相矛盾
        for t in ("站距:", "2.8m", "船长:", "56m", "型深:", "4m", "最大梁拱:", "0.18m"):
            p.msp.delete_entity(p.text(t))
        p.pair_right(p.text("船宽:"), p.text("11m"), "12.5m")
        cls.src["two"] = p.save(cls.root / "two.dxf")
        p = Pen(cls.grid)                                                            # 站号文字对调两个
        a, b = p.text("10", False), p.text("15", False)
        pa, pb = where(a), where(b)
        place(a, pb)
        place(b, pa)
        cls.src["d1"] = p.save(cls.root / "d1.dxf")
        p = Pen(cls.grid)                                                            # 型值表里两行站号对调
        a, b = p.text("10", True), p.text("15", True)
        a.dxf.text, b.dxf.text = "15", "10"
        cls.src["d2"] = p.save(cls.root / "d2.dxf")
        p = Pen(cls.grid)                                                            # 一整排站号往船首错开一站
        ten, eleven = p.text("10", False), p.text("11", False)
        d = where(eleven).x - where(ten).x
        for e in [e for e in p.msp.query("TEXT") if e.dxf.handle not in p.tab and abs(where(e).y - where(ten).y) < 1e-6]:
            place(e, (where(e).x + d, where(e).y))
        cls.src["d3"] = p.save(cls.root / "d3.dxf")
        p = Pen(cls.grid)                                                            # 表头一个水线数写错位
        p.text("1500WL", True).dxf.text = "1600WL"
        cls.src["e1"] = p.save(cls.root / "e1.dxf")
        p = Pen(cls.grid)                                                            # 贴着水线画的标注挪到上一条线上
        y1500 = {where(e).y for e in p.texts("1500WL", False)}
        y2000 = {where(e).y for e in p.texts("2000WL", False)}
        assert len(y1500) == 1 and len(y2000) == 1
        step = y2000.pop() - y1500.pop()
        for e in p.texts("1500WL", False):
            place(e, (where(e).x, where(e).y + step))
        cls.src["e2"] = p.save(cls.root / "e2.dxf")

    @classmethod
    def run_cli(cls, name, extra=()):
        out = cls.root / ("run-" + "-".join((name, *extra)) if extra else "run-" + name)
        with patch.object(sys, "argv", ["lines_plan.py", str(cls.src[name]), "--out", str(out), *extra]), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        return code, strict_json(out / "receipt.json"), out

    @classmethod
    def run_once(cls):
        """二十次命令行运行各跑一遍，后面的测试都用这一份（整个类只跑一次）。"""
        if "runs" in cls.__dict__:
            return
        cls.runs = {}
        for name in cls.src:
            cls.runs[name] = cls.run_cli(name)
        for name in ("base", "grid", "a", "two", "d1", "d3", "e1"):
            cls.runs[name + "-fb"] = cls.run_cli(name, ("--fallback",))

    def test_1_a_printed_dimension_that_disagrees_with_the_rest_is_a_weak_item_and_the_model_is_unchanged(self):
        type(self).run_once()
        base_sha = sha(self.runs["base"][2] / "hull.glb")
        self.assertEqual(base_sha[:16], STANDARD_SHA)
        for name, label in (("a", "船宽"), ("b", "站距"), ("c", "船长")):
            with self.subTest(drawing=name):
                code, rec, out = self.runs[name]
                self.assertEqual((code, rec["status"]), (cli.EXIT["partial"], "partial"))
                self.assertIn("labelled_dimension_outlier", kinds(rec["weak"]))
                lc = rec["labelled_dimensions"]
                self.assertEqual((lc["status"], lc["n"], lc["table_agrees_with_adopted"]), ("outlier", 4 if name == "c" else 3, True), "带单位的文字各是三张（船长印两遍时四张），对不上的是其中一张")
                self.assertEqual([r["name"] for r in lc["off"]], [label])
                self.assertEqual(len(lc["off"][0]["handle"]), 2, "对不上的那一对文字（项目、数值）各带着句柄")
                self.assertIs(lc["off"][0]["agrees_with_table"], False, "它和型值表的数对图上曲线的比例不符")
                if name == "b":          # 站距文字还用来把回归出来的比例取整（provisional_units）：写错了只差浮点末位
                    for k2 in ("length", "breadth", "height"):
                        self.assertAlmostEqual(rec["summary"]["size_m"][k2], self.runs["base"][1]["summary"]["size_m"][k2], places=6)
                    self.assertEqual((rec["summary"]["mesh"], rec["summary"]["displacement"], rec["summary"]["table_vs_mesh"]),
                                     tuple(self.runs["base"][1]["summary"][k2] for k2 in ("mesh", "displacement", "table_vs_mesh")))
                else:
                    self.assertEqual(sha(out / "hull.glb"), base_sha, "对不上的文字没有用来定比例，搭法也不读它：模型不变（以前印的船宽会改梁拱的分布，排水体积差 0.6%）")
        code, rec, out = self.runs["a-fb"]
        self.assertEqual((code, rec["status"], rec["path"]), (cli.EXIT["partial"], "partial", "fallback"))
        self.assertIn("labelled_dimension_outlier", kinds(rec["weak"]))
        self.assertEqual(sha(out / "hull.glb"), sha(self.runs["base-fb"][2] / "hull.glb"))
        g = json.loads(subprocess.run([sys.executable, str(SKILL / "entrypoint.py"), "grade", "--hull", str(self.runs["a"][2]), "--out", str(self.root / "grade")],
                                       capture_output=True, text=True).stdout)
        self.assertEqual((g["level"], g["passed"]["display"], g["passed"]["scientific"]), ("display", True, False), "带着对不上的尺寸文字，科学几何过不了")

    def test_2_a_conflict_nobody_can_settle_blocks_both_paths_until_the_caller_takes_a_side(self):
        type(self).run_once()
        for name in ("two", "two-fb"):
            with self.subTest(run=name):
                code, rec, out = self.runs[name]
                self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
                self.assertTrue(rec["blocked"][0].startswith("labelled_dimensions_conflict: "))
                self.assertIn("--units-per-m", rec["blocked"][0])
                self.assertFalse((out / "hull.glb").exists(), "分不出哪一条对：不出模型")
                lc = rec["labelled_dimensions"]
                self.assertEqual((lc["status"], lc["n"], len(lc["off"])), ("conflict", 2, 2))
                self.assertEqual([r["name"] for r in lc["off"]], ["船宽", "船宽"])
                self.assertTrue(all(len(r["handle"]) == 2 for r in lc["off"]), "两条都留着句柄")
                self.assertIs(lc["table_agrees_with_adopted"], False, "两条的平均值连型值表的比例都不符")
        k = self.runs["base"][1]["units"]["units_per_m"]
        code, rec, out = self.runs["two"]
        given = "run-two-given"
        with patch.object(sys, "argv", ["lines_plan.py", str(self.src["two"]), "--out", str(self.root / given), "--units-per-m", repr(k)]), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        rec = strict_json(self.root / given / "receipt.json")
        self.assertEqual((code, rec["status"]), (cli.EXIT["partial"], "partial"))
        self.assertEqual(rec["units"]["units_per_m"], k)
        self.assertLessEqual({"scale_given_by_caller", "labelled_dimensions_resolved_by_caller"}, kinds(rec["weak"]))
        self.assertEqual(rec["labelled_dimensions"]["status"], "resolved_by_caller")
        self.assertEqual(len(rec["labelled_dimensions"]["off"]), 1, "声明不抹掉证据：对不上的那一条还列着")
        with patch.object(sys, "argv", ["lines_plan.py", str(self.src["two"]), "--out", str(self.root / "run-two-wrong"), "--units-per-m", repr(1.5 * k)]), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        rec = strict_json(self.root / "run-two-wrong" / "receipt.json")
        self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
        self.assertTrue(rec["blocked"][0].startswith("scale_conflict: "), "给的比例和哪一条文字都对不上：照旧不采用")

    def test_3_station_number_labels_are_checked_against_the_lattice(self):
        type(self).run_once()
        for name in ("d1", "d1-fb"):
            with self.subTest(run=name):
                code, rec, out = self.runs[name]
                self.assertEqual(rec["status"], "partial")
                sl = rec["station_labels"]
                self.assertEqual((sl["status"], sl["n"], sl["on"]), ("misplaced", 23, 21))
                self.assertEqual(sorted(r["label"] for r in sl["off"]), [10, 15])
                self.assertTrue(all(r["handle"] and r["beside_station"] != r["label"] for r in sl["off"]), "错位的两个各带着句柄、写着挨着哪一站的线")
                self.assertEqual(sha(out / "hull.glb"), sha(self.runs[name.replace("d1", "grid")][2] / "hull.glb"), "模型不用站号文字：模型不变")
        for name in ("d3", "d3-fb"):
            with self.subTest(run=name):
                code, rec, out = self.runs[name]
                self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
                self.assertTrue(rec["blocked"][0].startswith("station_labels_conflict: "))
                self.assertFalse((out / "hull.glb").exists())
                sl = rec["station_labels"]
                self.assertEqual(sl["status"], "conflict")
                self.assertTrue(len(sl["off"]) >= 19 and sl["on"] == 0)
        code, rec, out = self.runs["d2"]
        self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
        self.assertEqual(kinds(rec["blocked"]), {"no_station_column"}, "型值表里的站号列不再单调：读表如实阻塞")

    def test_4_a_misplaced_waterline_height_is_recorded(self):
        type(self).run_once()
        grid_sha = sha(self.runs["grid"][2] / "hull.glb")
        worse = self.runs["grid"][1]["summary"]["body_sections"]["mean_mm"]
        for name in ("e1", "e1-fb"):
            with self.subTest(run=name):
                code, rec, out = self.runs[name]
                self.assertEqual(rec["status"], "partial")
                self.assertIn("wl_header_unmatched", kinds(rec["weak"]))
                wl = rec["wl_header_lines"]
                self.assertEqual((wl["drawn"], wl["of"]), (6, 7))
                self.assertEqual([(r["header"], r["number"]) for r in wl["unmatched"]], [("1600WL", 1600)])
                self.assertTrue(wl["unmatched"][0]["handle"], "表头这一格带着句柄")
                self.assertNotEqual(sha(out / "hull.glb"), grid_sha, "这一列的数按错的高度放进了模型：模型和原来的不同")
                if name == "e1":
                    self.assertGreater(rec["summary"]["body_sections"]["mean_mm"], worse, "画了的剖面对不上，可是以前什么都不报")
        code, rec, out = self.runs["e2"]
        self.assertEqual((code, rec["status"]), (cli.EXIT["partial"], "partial"))
        self.assertNotIn("wl_header_lines", rec)
        self.assertNotIn("wl_header_unmatched", kinds(rec["weak"]), "表头没错：这不是模型的问题")
        self.assertTrue(rec["wl_labels"]["misplaced"])
        for r in rec["wl_labels"]["misplaced"]:
            self.assertEqual((r["text"], r["number"]), ("1500WL", 1500))
            self.assertAlmostEqual(r["line_number"], 2000, places=3)
            self.assertTrue(r["handle"])
        self.assertEqual(sha(out / "hull.glb"), grid_sha, "贴着线画的标注不进模型：模型不变")

    def test_5_drawings_without_these_problems_are_untouched(self):
        type(self).run_once()
        for name in ("base", "base-fb", "grid", "grid-fb"):
            if name not in self.runs:
                continue
            with self.subTest(run=name):
                code, rec, out = self.runs[name]
                self.assertEqual(rec["status"], "partial")
                self.assertFalse(any(k in rec for k in RECORDS), "没有这些问题的图，回执里不多出任何一项")
        self.assertEqual(kinds(self.runs["base"][1]["weak"]), {"stern_flat"})
        self.assertEqual(sha(self.runs["grid-fb"][2] / "hull.glb"), sha(self.runs["base-fb"][2] / "hull.glb"), "格子线画不画出来并标注，两条路径的模型都不变")
        self.assertEqual(sha(self.runs["grid"][2] / "hull.glb")[:16], STANDARD_SHA, "格子线画不画出来并标注，高精度路径的模型不变")


if __name__ == "__main__":
    unittest.main()
