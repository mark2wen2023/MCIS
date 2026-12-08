"""原证据链（S2）在带标注的型线图上的读图。图是合成的 boxy / knuckle 船型（随意取的圆整数），三个视图的格子线都画出来并标注，
甲板边线的半宽、高度两列同名，有折角的站剖面画到折角线为止——真实型线图常见的画法。考的是：
跨格的表头压在列线上也认得出；停在折角线上的剖面不算表与图矛盾；单位从哪对出来、缺什么写清楚；
平行中体里同样过甲板边线这一点的几根剖面按站号认；同图一致性门槛与跨图共同基准分开写。不读任何真实图纸。"""
import copy
import json
import re
import shutil
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "benchmarks" / "lines-plan"))
import local_controls  # noqa: E402
import projection_survey  # noqa: E402
import s2  # noqa: E402
from s2lib import contract  # noqa: E402
from synth_lines_plan import CASES, Hull, build  # noqa: E402

LABELLED = dict(grid=True, deck_same=True, stop_at_knuckle=True)


class LinesDrawingsThroughTheOriginalChain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.gen = cls.root / "gen"
        cls.plans = {}
        for case in ("boxy", "knuckle"):
            src, _ = build(CASES[case], LABELLED, out=cls.gen, name=case + "-labelled")
            cls.plans[case] = (src, s2.process(src, cls.root / ("run-" + case), None))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def table(self, case):
        return self.plans[case][1]["tables"][0]

    def test_group_headers_over_a_column_line_still_name_their_columns(self):
        """跨偶数格、居中书写的表头正好压在列线上。以前当压线文字丢掉，半边表没有表头，单位也定不出来。"""
        for case, counts in (("boxy", {"半宽值": 207, "高度值": 138}), ("knuckle", {"半宽值": 152, "高度值": 95})):
            with self.subTest(case=case):
                cells = self.table(case)["cells"]
                self.assertEqual(dict(Counter(c["group"] for c in cells)), counts)
                half = [c for c in cells if c["group"] == "半宽值" and c["value"] is not None]
                self.assertTrue(all(c["value_m"] is not None for c in half))
                check = self.table(case)["height_unit_check"]
                self.assertEqual(check["unit"], "mm")
                self.assertLess(check["median_abs_error_m"]["mm"], 0.001)

    def test_sections_stopping_at_a_knuckle_are_not_a_deck_conflict(self):
        """有折角的站，剖面画到折角线为止，上端点比甲板边线低。依据：三个以上站的上端点落在同一条纵剖面图的曲线上。"""
        g = self.plans["knuckle"][1]
        self.assertEqual(g["conflicts"], [])
        stops = [u for u in g["uncertainties"] if u["kind"] == "section_stops_below_deck_edge"]
        self.assertGreaterEqual(len(stops), 3)
        hull = Hull(CASES["knuckle"])
        for u in stops:
            self.assertGreater(u["station_m"], CASES["knuckle"].knuckle_from * hull.dx)
            self.assertGreater(u["gap_m"], 0.025)
            self.assertGreater(u["deck_height_m"], u["section_endpoint_m"])
            self.assertEqual(len(u["profile_lines"]), 1)
            self.assertGreaterEqual(len(u["profile_lines"][0]["stations_m"]), 3)
            self.assertEqual(u["profile_lines"][0]["method"], "section_endpoints_on_one_profile_curve")
        chine = [f for f in g["topology_features"] if f["confidence"] == "section_endpoints_on_one_profile_curve"]
        self.assertEqual(len(chine), 1)
        self.assertTrue({u["station_m"] for u in stops} <= set(chine[0]["stations_m"]))
        self.assertEqual(g["modeling_admission"]["state"], "blocked")    # 准入不因此放开：这张图没有写明建模范围的说明

    def test_deck_conflict_still_reported_without_knuckle_evidence_or_when_the_deck_is_misprinted(self):
        stops = [u for u in self.plans["knuckle"][1]["uncertainties"] if u["kind"] == "section_stops_below_deck_edge"]
        g = copy.deepcopy(self.plans["knuckle"][1])
        for obs in g["tables"][0]["height_unit_check"]["observations"]:
            obs["knuckle_lines"] = []                              # 没有折角线的依据：上端点低于甲板边线就是矛盾
        kinds = Counter(c["kind"] for c in contract.fields(g)["conflicts"])
        self.assertEqual(kinds["deck_note_vs_section_endpoint"], len(stops))
        g = copy.deepcopy(self.plans["boxy"][1])                   # 没有折角的船：表里的甲板高度印错了，照样报矛盾
        station = 8.4
        cell = next(c for c in g["tables"][0]["cells"] if c["field_label"] == "主甲板边线" and c["group"] == "高度值" and abs(c["station_m"] - station) < 1e-6)
        cell["value_m"] += 0.25
        conflicts = [c for c in contract.fields(g)["conflicts"] if c["kind"] == "deck_note_vs_section_endpoint"]
        self.assertEqual([round(c["station_m"], 3) for c in conflicts], [station])   # 别的站不报
        self.assertAlmostEqual(conflicts[0]["residual_m"], -0.25, places=5)

    def test_unit_inference_says_where_the_unit_came_from_and_what_is_missing(self):
        ui = self.table("boxy")["unit_inference"]
        self.assertEqual((ui["half_breadths"]["unit"], ui["heights"]["unit"], ui["agree"]), ("mm", "mm", True))
        self.assertEqual(ui["missing"], [])
        self.assertEqual(ui["heights"]["basis"], "cross_checked_section_heights")
        self.assertGreaterEqual(ui["heights"]["observations"], 20)
        src, _ = build(CASES["boxy"], None, out=self.gen, name="boxy-plain")    # 没有标注格子线：找不到视图，高度的单位核不了
        g = s2.process(src, self.root / "run-boxy-plain", None)
        ui = g["tables"][0]["unit_inference"]
        self.assertEqual(ui["half_breadths"]["unit"], "mm")
        self.assertIsNone(ui["heights"])
        self.assertTrue(any("没有与型值表对上站号的剖面" in m for m in ui["missing"]), ui["missing"])
        declared = json.loads((ROOT / "examples/s21/A/geometry.json").read_bytes())   # 图上写明了单位的表不记这一项
        self.assertNotIn("unit_inference", declared["tables"][0])

    def test_sections_of_a_parallel_body_are_matched_to_stations_one_to_one(self):
        """平行中体各站的型值表行一样，一根剖面与好几个站号对得一样好。一一对应以后认得出站号，依据和同样对得上的站号都记着。"""
        for case, least in (("boxy", 12), ("knuckle", 10)):
            with self.subTest(case=case):
                g = self.plans[case][1]
                sections = [c for c in g["curves"] if c["kind"] == "section" and c["confidence"] == "cross_checked_candidate"]
                self.assertGreaterEqual(len(sections), least)
                stations = [c["offset_matches"][0]["fixed_m"] for c in sections]
                self.assertEqual(len(stations), len(set(stations)))              # 一根曲线一个站号
                self.assertTrue(all(c["ship_coordinate_candidates"] for c in sections))
                self.assertTrue(all(abs(c["offset_matches"][0]["rms_m"]) < 0.001 for c in sections))
                tied = [u for u in g["uncertainties"] if u["kind"] == "section_station_by_one_to_one"]
                self.assertEqual(len(tied), 1)
                self.assertTrue(all(s["also_fits_stations_m"] for s in tied[0]["sections"]))
                self.assertTrue(all(c["offset_matches"][0]["station_basis"] == "one_to_one_among_indistinguishable_rows" for c in sections
                                    if c["instance"] in {s["curve"] for s in tied[0]["sections"]}))
                self.assertEqual(g["conflicts"], [])
                self.assertTrue(g["validation"]["valid"])

    def test_local_controls_take_the_section_of_that_station_and_separate_the_two_kinds_of_alignment(self):
        src, g = self.plans["boxy"]
        root = self.root / "survey"
        (root / "originals").mkdir(parents=True)
        shutil.copy(src, root / "originals" / src.name)
        cad = root / "cad"
        cad.mkdir()
        sha = projection_survey.digest(src)
        shutil.copy(src, cad / (sha + ".dxf"))
        projection_survey.save(cad / "conversion.json", [dict(file=src.name, source_sha256=sha, dxf_sha256=sha, tool=None)])
        plan = root / "plan"
        plan.mkdir()
        projection_survey.save(plan / "geometry.json", g)
        projection_survey.run(plan, cad, root / "originals", root / "survey")
        record = json.loads((root / "survey" / "actual-survey.json").read_bytes())["records"][0]
        station = record["frame_combinations"][0]["stations"]
        many = [s for s in station if len(s["candidates"]["YZ"]) > 1]
        self.assertTrue(many)                                       # 这张图里确实有“同样过这一点的剖面不止一根”的站
        profile, anchors = local_controls.select(ezdxf.readfile(src), sha, record, g)
        got = [round(a["x"], 3) for a in anchors["anchors"]]
        self.assertGreaterEqual(len(got), 12)                      # 以前只有船首 4 个站（剖面各不相同的那几个）
        at_many = [a for a in anchors["anchors"] if any(abs(a["x"] - s["station_m"]) < 1e-6 for s in many)]
        self.assertGreaterEqual(len(at_many), 2)                  # 平行中体里画了剖面的站；没画剖面的站照样不当锚点
        for a in at_many:
            n = len(next(s for s in many if abs(s["station_m"] - a["x"]) < 1e-6)["candidates"]["YZ"])
            self.assertEqual(len(a["same_point_sections_not_used"]), n - 1)
            self.assertTrue(all(r["checked_station_m"] is None or r["checked_station_m"] != a["x"] for r in a["same_point_sections_not_used"]))
        self.assertIn("same_view_frame_consistency_limit_m", anchors)
        self.assertIn("不是量出来的对齐精度", anchors["same_view_frame_consistency_meaning"])
        self.assertIn("待人工确认", anchors["cross_sheet_common_frame"])
        self.assertNotIn("view_matrix_comparison_m", anchors)       # 旧名字容易被读成“对齐到 1 微米”
        self.assertTrue(profile["regions"])
        self.assertTrue(all(r["use"] in ("constraint", "holdout") for region in profile["regions"] for r in region["curves"]))


if __name__ == "__main__":
    unittest.main()
