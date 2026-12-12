"""语义中间层接到整船路径上（正常尺寸的合成图，23 个站）：型值表多一列“纵向位置(m)”、水线表头写成“WL1 0.500m”、表转置着画、整张图转过 90 度——
自动读法出的 hull.glb 要和原表的逐字节相同；表里印的纵向位置要和站号、图上的站线格核得上，核不上就如实说（不成等距是阻塞，单位对不上是弱项）；
核过的型值表导出的标准化数据（offset-observations.json）历史链的船壳算法（geometry.build_shell）能直接用。

只用合成船型（随意取的圆整数），不读任何真实图纸。"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
from geometry import build_shell                                                # noqa: E402  历史链的船壳算法，原样调用
from synth_lines_plan import CASES, Hull, build                                # noqa: E402
from test_table_interpretation import run_cli                                  # noqa: E402

SAME_AS_STANDARD = dict(x_compound=dict(table_x=True, wl_headers="compound"),
                        tr_x_compound=dict(table_transposed=True, table_x=True, wl_headers="compound"))


class SemanticLayerOnTheWholeShipPath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.dx = Hull(CASES["boxy"]).dx
        src, _ = build(CASES["boxy"], {}, out=cls.root / "gen-std", name="std")
        cls.code, cls.line, cls.std = run_cli(src, cls.root / "run-std")
        cls.hull = (cls.root / "run-std" / "hull.glb").read_bytes()
        cls.stations = len(json.loads((cls.root / "run-std" / "offset-observations.json").read_text(encoding="utf-8"))["stations"])

    def build(self, name, style):
        src, _ = build(CASES["boxy"], style, out=self.root / f"gen-{name}", name=name)
        out = self.root / f"run-{name}"
        code, line, rec = run_cli(src, out)
        return code, line, rec, out

    def test_tables_written_the_new_ways_give_the_standard_hull(self):
        self.assertIn(self.std["status"], ("partial", "complete"), self.line)
        for name, style in SAME_AS_STANDARD.items():
            with self.subTest(variant=name):
                code, line, rec, out = self.build(name, style)
                self.assertIn(rec["status"], ("partial", "complete"), line)
                self.assertEqual((out / "hull.glb").read_bytes(), self.hull)
                pos = rec["station_positions"]                       # 表里印的纵向位置：和站号成等距，站距就是站距
                self.assertEqual((pos["n"], pos["ok"], round(pos["spacing_m"] / self.dx, 9), pos["max_dev_mm"]), (self.stations, True, 1.0, 0.0))
                self.assertFalse([w for w in rec["weak"] if w.startswith(("station_positions_", "table_fields_conflict"))], rec["weak"])

    def test_a_rotated_drawing_reads_the_same_way(self):
        code, line, plain, out = self.build("rot90", dict(rot=90))
        self.assertIn(plain["status"], ("partial", "complete"), line)
        code, line, rec, out2 = self.build("x_rot90", dict(rot=90, table_x=True, wl_headers="compound"))
        self.assertIn(rec["status"], ("partial", "complete"), line)
        self.assertEqual((out2 / "hull.glb").read_bytes(), (out / "hull.glb").read_bytes())   # 和同一张转过的图的原表逐字节相同
        self.assertTrue(rec["station_positions"]["ok"])

    def test_longitudinal_positions_that_do_not_fit_the_stations_block(self):
        """10 号站的纵向位置印错了 1 米：和站号不成等距。搭法按等站距，对不上就不建模。"""
        code, line, rec, out = self.build("nonuniform", dict(table_x="nonuniform"))
        self.assertEqual((code, rec["status"]), (4, "blocked"), line)
        self.assertTrue(rec["blocked"] and rec["blocked"][0].startswith("station_positions_nonuniform"), rec.get("blocked"))
        self.assertGreater(rec["station_positions"]["max_dev_mm"], 900)        # 按“位置 = 原点 + 站距 × 站号”拟合的直线量，约 956 毫米
        self.assertFalse((out / "hull.glb").exists())
        self.assertEqual(rec["station_positions"]["ok"], False)

    def test_longitudinal_positions_in_another_unit_are_a_weak_point(self):
        """纵向位置写成了毫米数，表头还写着 (m)：和图上的站线格、说明文字里的站距都对不上，照实记弱项；模型用的是图上站线格的站距。"""
        code, line, rec, out = self.build("mm_in_m", dict(table_x=1000.0))
        self.assertIn(rec["status"], ("partial", "complete"), line)
        weak = [w for w in rec["weak"] if w.startswith("station_positions_mismatch")]
        self.assertEqual(len(weak), 1, rec.get("weak"))
        self.assertIn(f"每站 {self.dx * 1000:g} 米", weak[0])
        self.assertIn(f"每站 {self.dx:g} 米", weak[0])
        self.assertNotIn("labelled_dimensions", rec, "纵向位置一列另有判定（弱项 station_positions_mismatch），不再按带单位的文字互相矛盾阻塞")

    def test_the_standardized_offsets_feed_the_historical_hull_builder(self):
        """两条路径共用一份数据：整船路径核过的型值表导出的 offset-observations.json，历史链的船壳算法直接拿去搭。"""
        path = self.root / "run-std" / "offset-observations.json"
        obs = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(self.std["standardized"], dict(file="offset-observations.json", sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                                                        schema="offset-observations/1", rows=len(obs["rows"]), waterlines=len(obs["waterlines"])))
        self.assertEqual((obs["engineering_approved"], obs["formal_calculation_authorized"]), (False, False))
        self.assertEqual(obs["verification"]["sha256"], hashlib.sha256((self.root / "run-std" / "quality.json").read_bytes()).hexdigest())
        printed = [r for r in obs["waterlines"] if r["provenance"] == "drawing"]
        self.assertEqual(len(printed), sum(1 for r in obs["rows"] if r["role"] == "wl" and r["provenance"] == "drawing"))
        self.assertTrue(printed and all(r["handle"] and r["raw"] is not None for r in printed))
        self.assertTrue(all(r["breadth_m"] is None and r["raw"] is None for r in obs["waterlines"] if r["provenance"] != "drawing"))   # 没印的不编数
        self.assertTrue(all(r["value_m"] is None for r in obs["rows"] if r["provenance"] in ("blank", "slash", "conflict", "unreadable")))
        self.assertTrue(all(r["raw"] in ("同上", "同左") and r["inferred_m"] is not None for r in obs["rows"] if r["provenance"] == "inferred_from_lines"))
        mesh, faces, construction = build_shell(obs["waterlines"], [], True, True, 1)
        v = np.asarray(mesh.vertices)
        self.assertGreater(len(mesh.faces), 100)
        for r in printed:                                           # 历史链的网格节点就是表里印的数，一个没改
            hit = (np.abs(v[:, 0] - r["x_m"]) < 1e-6) & (np.abs(v[:, 2] - r["z_m"]) < 1e-6) & (np.abs(np.abs(v[:, 1]) - r["breadth_m"]) < 1e-6)
            self.assertTrue(hit.any(), r)
        self.assertEqual(construction["grid_shape"], [self.stations, len({r["z_m"] for r in obs["waterlines"]})])
        self.assertEqual(construction["complete_grid"], all(r["provenance"] == "drawing" for r in obs["waterlines"]))   # 斜线格没有数：历史链如实报网格不全


if __name__ == "__main__":
    unittest.main()
