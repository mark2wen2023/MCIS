"""型线图整船路径的读图回归（T03）：图上写得少（留空＝与上一行相同、没有的格留空不画斜线）、写得粗（厘米整数的型值表）、
整张图转了 90 度又左右镜像、纵剖面图里画了甲板中线、折角线的文字离线较远——该认出来的线一条不少，不该补的格一格不补，
阻塞和失败都带原因。只用合成的 boxy / knuckle 船型（随意取的圆整数），不读任何真实图纸；圈数取小，只考读图，不考网格精度。"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
import lines_plan as cli                                              # noqa: E402
from synth_lines_plan import CASES, Hull, build                       # noqa: E402

OPTS = dict(cli.DEFAULT_OPTS, ring_n=24)                             # 圈上的点少一些：读图与它无关，网格搭得快


def lines_of(rep):
    """认出身份的线，去掉句柄和认法以后的样子（句柄每次生成都不一样）。"""
    return sorted((x["视图"], x["身份"], x["参数"], [round(v, 3) for v in x["起止米"]]) for x in rep["认出身份的线"])


def flags(rec):
    return [w.split(":")[0] for w in rec.get("weak", [])]


class ReadingRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)

    def pipeline(self, case, style=None, tag=None, opts=None):
        tag = tag or (case + ("-" + "-".join(f"{k}={v}" for k, v in sorted((style or {}).items())) if style else ""))
        src, truth = build(CASES[case], style, out=self.root / "gen", name=tag)
        out = self.root / "run" / tag
        out.mkdir(parents=True, exist_ok=True)                          # run() 不管建目录（main() 管）
        with contextlib.redirect_stdout(io.StringIO()):
            status, rec, extra = cli.run(src, out, dict(OPTS, **(opts or {})), 0.4, None)
        return status, rec, extra, out, truth

    def test_blank_cells_are_filled_only_where_the_drawn_line_agrees(self):
        status, rec, extra, out, _ = self.pipeline("boxy", dict(blank="above"), "boxy-blank")
        self.assertIn(status, ("partial", "complete"), rec.get("blocked"))
        q = extra["q"]
        ev = q["型值表空格"]["判定"]
        self.assertGreaterEqual(ev["同上"] + ev["同左"], 190, ev)      # 平行中体那一段的空格都是“同上”
        self.assertEqual(ev["对不上"], 0)
        self.assertTrue(ev["明细"], "每一列补了哪些站、依据是什么都要写出来")
        self.assertTrue(all("这条线" in x or "没有补" in x for x in ev["明细"]))
        t = q["型值表_对网格"]
        self.assertGreaterEqual(t["按同上同左补的格数"], 180)
        self.assertGreaterEqual(t["按同上同左补的格"]["与模型相差不到5毫米"], t["按同上同左补的格数"] - 25)   # 圈上的点少，网格粗一些
        csv = (out / "table-vs-model.csv").read_text(encoding="utf-8")
        self.assertIn("（同上）", csv)
        self.assertNotIn("coarse_table", flags(rec))

    def test_ambiguous_blanks_are_not_filled(self):
        status, rec, extra, out, _ = self.pipeline("boxy", dict(slash=False), "boxy-noslash")
        self.assertIn(status, ("partial", "complete"), rec.get("blocked"))
        ev = extra["q"]["型值表空格"]["判定"]
        self.assertEqual(ev["同上"] + ev["同左"], 0, "没有的格留空、又不画斜线：分不清是“同上”还是“没有这个点”，一格都不能补")
        self.assertGreaterEqual(ev["线只在一侧有"], 15, ev)

    def test_centimetre_table_reads_the_same_lines(self):
        _, _, plain, _, _ = self.pipeline("boxy", None, "boxy-plain")
        status, rec, coarse, _, _ = self.pipeline("boxy", dict(table_quantum=0.01), "boxy-cm")
        self.assertIn(status, ("partial", "complete"), rec.get("blocked"))
        self.assertEqual(lines_of(coarse["rep"]), lines_of(plain["rep"]), "厘米整数的型值表：相邻两列的数分不开，但哪条线是哪一列不能认错")
        self.assertEqual(len(coarse["rep"]["画的剖面"]), 18)
        self.assertEqual(lines_of(plain["rep"]), lines_of(coarse["rep"]))
        self.assertTrue(any("的型值表行差不到取整精度" in a for a in rec["assumptions"]), "厘米整数的表里好几个站的行一样：哪根剖面是哪个站号分不清，要写出来")
        self.assertTrue(any(x.get("怎么认的") == "一一对应" for x in coarse["rep"]["认出身份的线"]), "有几条要放在一起一一对应才认得出")
        self.assertNotIn("coarse_table", flags(rec))

    def test_rotated_mirrored_drawing_reads_the_same(self):
        _, rec_plain, plain, _, _ = self.pipeline("knuckle", None, "knuckle-plain")
        status, rec, turned, _, _ = self.pipeline("knuckle", dict(rot=90, mirror=True, units_per_m=20.0), "knuckle-rot")
        self.assertIn(status, ("partial", "complete"), rec.get("blocked"))
        self.assertEqual(lines_of(turned["rep"]), lines_of(plain["rep"]))
        self.assertEqual(sorted(turned["rep"]["画的剖面"]), sorted(plain["rep"]["画的剖面"]))
        self.assertEqual(flags(rec), flags(rec_plain))                 # 转过、镜像过的图不该多出弱项

    def test_knuckle_line_is_found_from_its_label_and_matches_the_truth(self):
        h = Hull(CASES["knuckle"])
        status, rec, extra, _, _ = self.pipeline("knuckle", None, "knuckle-plain")
        self.assertIn(status, ("partial", "complete"), rec.get("blocked"))
        found = [e for e in extra["rep"]["另外定身份的线"] if e["what"].startswith("折角线")]
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0]["how"], "文字")
        kn = extra["rep"]["折角线"]                                     # 折角线不在“认出身份的线”里，单列
        self.assertEqual(len(kn), 1)
        x, z = kn[0]["中点米"]
        self.assertAlmostEqual(z, h.knuckle_z(x), delta=0.01)                          # 与真值差不到 10 毫米
        self.assertGreater(x, CASES["knuckle"].knuckle_from * h.dx)                   # 折角线只在首部

    def test_every_drawn_section_is_identified(self):
        """平行中体里各站的型值表行一样，一根剖面同时像好几个站号：画了的剖面一根不能丢，分得清的站号不能认错。"""
        for case in ("boxy", "knuckle", "round"):
            with self.subTest(case=case):
                _, rec, extra, _, truth = self.pipeline(case, None, case + "-plain" if case != "boxy" else "boxy-plain")
                rep = extra["rep"]
                ident = sorted(float(s) for s in rep["画的剖面"])
                drawn = sorted(float(s) for s in truth["layout"]["drawn_stations"])
                self.assertEqual(len(ident), len(drawn), (ident, drawn))
                alike = {s for g in rep["分不清站号的剖面"] for s in g}
                self.assertEqual([s for s in ident if s not in alike], [s for s in drawn if s not in alike])
                self.assertTrue(rep["分不清站号的剖面"], "分不清的那一组站号要写出来")
                self.assertTrue(all(a.endswith("对船体形状的影响不到这个精度。") for a in rec["assumptions"] if "取整精度" in a))

    def test_camber_distribution_comes_from_a_drawn_deck_centreline(self):
        _, rec0, plain, _, _ = self.pipeline("boxy", None, "boxy-plain")
        self.assertTrue(plain["rep"]["梁拱"]["依据"].startswith("假设"))
        self.assertTrue(any(a.startswith("梁拱的分布是假设") for a in rec0["assumptions"]))
        _, rec1, with_line, _, _ = self.pipeline("boxy", dict(deck_center=True), "boxy-deckcenter")
        self.assertEqual(with_line["rep"]["梁拱"]["依据"], "纵剖面图里的甲板中线")
        self.assertEqual(with_line["rep"]["梁拱"]["分布"], "law")                      # boxy 船型的真值是“梁拱曲线全船同一条”
        self.assertFalse(any(a.startswith("梁拱的分布是假设") for a in rec1["assumptions"]))
        _, _, with_line2, _, _ = self.pipeline("knuckle", dict(deck_center=True), "knuckle-deckcenter")
        self.assertEqual(with_line2["rep"]["梁拱"]["分布"], "const")                  # knuckle 船型的真值是“每个剖面一样大”

    def test_labelled_grid_and_same_named_deck_columns_read_like_the_plain_drawing(self):
        """格子线都画出来并标注、甲板边线的半宽和高度两列都叫“主甲板边线”（靠跨格表头区分）：与不加这些的同一张图认出一样的线。"""
        _, _, plain, _, _ = self.pipeline("boxy", None, "boxy-plain")
        status, rec, labelled, _, _ = self.pipeline("boxy", dict(grid=True, deck_same=True), "boxy-labelled")
        self.assertIn(status, ("partial", "complete"), rec.get("blocked"))
        self.assertEqual(lines_of(labelled["rep"]), lines_of(plain["rep"]))
        self.assertEqual(len(labelled["rep"]["画的剖面"]), 18)
        for key in ("型值表_对网格", "横剖线图剖面"):
            a_, b_ = plain["q"][key], labelled["q"][key]
            for k in ("平均毫米", "最大毫米"):
                self.assertAlmostEqual(a_[k], b_[k], delta=0.05, msg=key + k)

    def test_sections_drawn_only_up_to_the_knuckle_are_still_used(self):
        """有折角的站，剖面画到折角线为止（真实图纸的画法）：剖面照认、照用，上端点停在折角线上。"""
        h = Hull(CASES["knuckle"])
        status, rec, extra, _, _ = self.pipeline("knuckle", dict(grid=True, deck_same=True, stop_at_knuckle=True), "knuckle-labelled")
        self.assertIn(status, ("partial", "complete"), rec.get("blocked"))
        rep = extra["rep"]
        self.assertEqual(len(rep["画的剖面"]), 18)
        for st in (13.0, 14.0, 15.0):
            top = rep["画的剖面"][f"{st:g}"]["高度范围米"][1]
            self.assertLess(top, h.deck_z(st * h.dx, h.f.B / 2) - 0.2)                  # 没画到甲板边线
            self.assertAlmostEqual(top, h.knuckle_z(st * h.dx), delta=0.01)            # 停在折角线上
        self.assertEqual(len(rep["折角线"]), 1)
        self.assertEqual(extra["q"]["横剖线图剖面"]["剖面条数"], 18)               # 18 根都与模型比过（圈数取小时网格粗，不在这里卡 10 毫米）

    def test_station_without_section_is_blocked_with_its_name(self):
        src, _ = build(CASES["boxy"], None, out=self.root / "gen", name="boxy-plain")
        out = self.root / "run" / "blocked-gap"
        out.mkdir(parents=True)
        with patch.object(cli.Model, "section_gaps", return_value={"3": "甲板边线的半宽"}), contextlib.redirect_stdout(io.StringIO()):
            status, rec, _ = cli.run(src, out, dict(OPTS), 0.4, None)
        self.assertEqual(status, "blocked")
        self.assertTrue(rec["blocked"][0].startswith("station_without_section"), rec["blocked"])
        self.assertIn("3 号站取不到甲板边线的半宽", rec["blocked"][0])
        self.assertEqual(rec["stations_without_section"], {"3": "甲板边线的半宽"})

    def test_mesh_failure_is_reported_with_the_cause(self):
        src, _ = build(CASES["boxy"], None, out=self.root / "gen", name="boxy-plain")
        out = self.root / "run" / "failed-mesh"
        out.mkdir(parents=True)
        with patch.object(cli, "build", side_effect=ValueError("cap_triangulation_failed: 这一圈不是简单多边形")), contextlib.redirect_stdout(io.StringIO()):
            status, rec, _ = cli.run(src, out, dict(OPTS), 0.4, None)
        self.assertEqual(status, "failed")
        self.assertTrue(rec["blocked"][-1].startswith("mesh_failed"), rec["blocked"])
        self.assertIn("cap_triangulation_failed", rec["blocked"][-1])
        self.assertEqual(rec["error"]["type"], "ValueError")
        self.assertIn("Traceback", (out / "error.log").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
