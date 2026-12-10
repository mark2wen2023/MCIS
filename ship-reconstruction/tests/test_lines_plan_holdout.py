"""T17 的样本转成回归样本：一只事先定好的、研发里没有用过的合成样本（船型以一种船型为底逐项随机改动，画法的每个选项各抽一次；
参数原样取自当时定下来的样本参数，不改）。它在冻结的候选 4c8d1b5 上的结果是程序崩溃（退出码 1），没有交出模型。
现在事先写明可以接受的结果只有两种：
  甲 交出模型：退出码 0 或 10，网格封闭、自交 0 对；
  乙 没有模型：退出码 4，原因写明——比例拿不出来（图按比例缩着画、说明不写单位），或者搭出来的网格没有通过封闭核验（话里有自交多少对）；
    运行目录里没有 hull.glb。
崩溃（退出码 1）、退出码 10 却没有模型、带着自交的模型被交出来，都不行。"""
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
from synth_lines_plan import Form, build                              # noqa: E402

FORM = dict(L=58.0, B=13.0, D=4.4, n=20, stations=[0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0, 20.0],
            wls=[0.5, 1.5, 2.5, 3.5], buttocks=[1.0, 2.0, 3.0, 4.0, 5.0, 6.0], aft_body=5.0, fore_body=14.0, bow_overhang=2.6, bilge=0.78, camber=0.23, camber_law=True,
            sheer_aft=0.16, sheer_fwd=0.4, stern_rise=0.0, stern_bottom=1.0, stern_deck=1.0, stern_exp=2.68, bow_bottom_exp=2.14, bow_deck=0.0, bow_deck_exp=1.51,
            stem_head=0.976, keel_exp=2.34, knuckle_from=None, knuckle_frac=0.6, drafts={"A": 2.9, "B": 3.1}, density=1.0)
STYLE = dict(units_per_m=40.0, insunits=4, rot=90, mirror=False, shift=[-479, -18166], text_m=0.39, curve="spline", fit_points=14, table_quantum=0.001, table_decimals=3,
             blank="above", deck_center=True, drop_row_lines=[], one_text=False, label_units=False, bigfont_escape=False, text_style="narrow", text_entity="text",
             cell_align="LEFT", body_stations=[0, 5, 10, 15, 20], bilge_evidence="rdim", noise_mm=0.0, seed=905761, grid=False, deck_same=False, stop_at_knuckle=False,
             table_transposed=True, headers="zh", table_lines=True, split=True)
TRUTH = dict(length=60.6, breadth=13.0, height=4.8)                    # 发生器按解析式算的总长、型宽、最大高度（米）


class TheHoldoutSampleIsARegressionSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.src, _ = build(Form(name="holdout", **FORM), dict(STYLE), out=cls.root / "drawing")
        cls.as_drawn = cls.run_cli("as_drawn")
        cls.scale_given = cls.run_cli("scale_given", ["--units-per-m", "40"])      # 图是 1:25 的毫米图，这一遍把核对过的比例告诉工具

    @classmethod
    def run_cli(cls, name, extra=()):
        out = cls.root / name
        with patch.object(sys, "argv", ["lines_plan.py", str(cls.src), "--out", str(out), *extra]), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        return code, json.loads((out / "receipt.json").read_text(encoding="utf-8")), out

    def outcome(self, code, rec, out):
        """按事先写的两种结果核：要么交出核验过的模型，要么如实阻塞；别的都不行。返回 'model' 或 'blocked'。"""
        self.assertNotEqual(code, 1, (out / "error.log").read_text() if (out / "error.log").exists() else rec)
        self.assertFalse((out / "error.log").exists())
        self.assertFalse(rec["engineering_approved"] or rec["formal_calculation_authorized"])
        self.assertEqual((out / "hull.glb").exists(), rec.get("asset") is not None)
        if code in (0, 10):
            self.assertEqual(rec["status"], "partial" if code == 10 else "complete")
            mesh = json.loads((out / "quality.json").read_text(encoding="utf-8"))["网格与拓扑"]
            self.assertTrue(mesh["closed_verified"] is True and mesh["self_intersection_pairs"] == 0, mesh)
            return "model"
        self.assertEqual((code, rec["status"]), (4, "blocked"))
        self.assertIsNone(rec.get("asset"))
        self.assertTrue(rec["blocked"], rec)
        return "blocked"

    def test_as_drawn_it_never_crashes(self):
        code, rec, out = self.as_drawn
        if self.outcome(code, rec, out) == "blocked":
            self.assertTrue(rec["blocked"][0].startswith("scale_conflict"), rec["blocked"])     # 图按比例缩着画、说明不写单位
            self.assertNotIn("{", rec["blocked"][0])

    def test_with_the_checked_scale_it_hands_over_a_verified_model_or_says_why_not(self):
        code, rec, out = self.scale_given
        if self.outcome(code, rec, out) == "model":
            size = rec["summary"]["size_m"]
            for key, truth in TRUTH.items():
                self.assertAlmostEqual(size[key], truth, delta=0.01, msg=key)
            return
        self.assertTrue(rec["blocked"][0].startswith("mesh_not_verified"), rec["blocked"])
        self.assertIn("自交", rec["blocked"][0])
        self.assertNotIn("{'", rec["blocked"][0])
        self.assertIn("tumblehome_sections", {w.split(":")[0] for w in rec["weak"]})           # 根子：首部的剖面往内倾，现在的搭法搭不了


if __name__ == "__main__":
    unittest.main()
