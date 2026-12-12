"""左右舷的证据和非对称保护（T33，Issue #109 的 QA-08C）。

两条建模路径都是左舷按右舷的镜像。核的是：
  ① 图上写明两舷不一样的注记，或者半宽水线图另一侧画了船体线而和这一侧对不上——高精度路径、备用路径都如实阻塞 asymmetric_hull，不出模型，证据带着文字和图元句柄；
  ② 注记和对不上线各留一样、去掉另一样，照样拦；两样都去掉只是一句对称假设，不是对称的证明；
  ③ 另一侧画了线、可是镜像以后和这一侧逐条对得上：照常建模，模型和不画另一侧时逐字节相同，回执里写成“有旁证，不是证明”；
  ④ 只写了舷别的文字（“右舷”）：记下来，不判非对称，模型不变；
  ⑤ 调用方核过图纸以后用 --assume-symmetric 声明：照常建模，记成弱项，证据留着；
  ⑥ 另一侧的短线、离船体线很远的线（图框、标题栏一类的）不当作非对称证据；
  ⑦ 另一侧画不画线，配准都一样；只画一侧的图，回执和以前一样。
只用合成的小船型（随意取的圆整数），不读任何真实图纸。"""
import contextlib
import hashlib
import io
import json
import shutil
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
from linesplan import lines as L                                     # noqa: E402
from linesplan.dxfio import Drawing                                  # noqa: E402
from linesplan.table import find_tables, read_offset_table           # noqa: E402
from synth_lines_plan import CASES, build                            # noqa: E402

DROP = dict(plan_drop=1.0)                                           # 半宽水线图往下挪，给另一侧让地方
STYLES = dict(std={}, drop=DROP, mirror=dict(DROP, port="mirror"), asym=dict(DROP, port="asym"), note=dict(asym_note=True), side=dict(side_note=True),
              asym_note=dict(DROP, port="asym", asym_note=True))
ONLY_ONE_SIDE = "左舷按右舷的镜像：半宽水线图、横剖线图只画了一侧（通行画法），没有另外取证。"
STANDARD_SHA = "662a75a3c0b9d31d"


def strict_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def registered(path):
    d = Drawing(path)
    ot, _ = read_offset_table(find_tables(d))
    return L.analyze(ot, d, snap=L.provisional_units(d, ot))


class Asymmetry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        warnings.simplefilter("ignore")
        cls.root = Path(tempfile.mkdtemp(prefix="asym-"))
        cls.addClassCleanup(shutil.rmtree, cls.root, ignore_errors=True)
        cls.src = {name: build(CASES["boxy"], st, cls.root, name)[0] for name, st in STYLES.items()}

    @classmethod
    def run_cli(cls, name, extra=()):
        out = cls.root / ("run-" + name)
        with patch.object(sys, "argv", ["lines_plan.py", str(cls.src[name.split("-", 1)[0]]), "--out", str(out), *extra]), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        return code, strict_json(out / "receipt.json"), out

    @classmethod
    def run_once(cls):
        if "runs" in cls.__dict__:
            return
        cls.runs = {}
        for name, extra in (("asym", ()), ("note", ()), ("asym_note", ()), ("mirror", ()), ("side", ()), ("std", ()), ("drop", ()), ("asym-declared", ("--assume-symmetric",)),
                            ("asym-fallback", ("--fallback",)), ("mirror-fallback", ("--fallback",))):
            cls.runs[name] = cls.run_cli(name, extra)

    def test_1_explicit_evidence_blocks_both_paths_and_keeps_the_evidence(self):
        type(self).run_once()
        for name in ("asym", "note", "asym_note", "asym-fallback"):
            with self.subTest(run=name):
                code, rec, out = self.runs[name]
                self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
                self.assertTrue(rec["blocked"][0].startswith("asymmetric_hull: "))
                self.assertIn("不自动镜像", rec["blocked"][0])
                self.assertIn("--assume-symmetric", rec["blocked"][0])
                self.assertIn("停止建模", rec["blocked"][0], "没有解决的非对称证据：话里说清报告冲突、停止建模")
                self.assertIn("不要自行加", rec["blocked"][0], "话里说清智能体不自行声明、不拿备用路径绕过")
                self.assertIn("用户提供", rec["blocked"][0], "误检要由用户提供能解决这一冲突的图纸证据")
                self.assertFalse((out / "hull.glb").exists(), "有明确的非对称证据：不出模型")
                self.assertNotIn("asset", rec)
                ev = rec["asymmetry"]
                self.assertIs(ev["explicit"], True)
                self.assertIs(ev["engineering_approved"], False)
                self.assertIs(ev["formal_calculation_authorized"], False)
                self.assertTrue(ev["text"])
        _, rec, _ = self.runs["note"]
        self.assertEqual(len(rec["asymmetry"]["notes"]), 1)
        self.assertIn("左右舷线型不同", rec["asymmetry"]["notes"][0]["text"])
        self.assertTrue(rec["asymmetry"]["notes"][0]["handle"], "注记带着它的图元句柄")
        self.assertEqual(rec["asymmetry"]["opposite_lines"]["differ"], [])
        _, rec, _ = self.runs["asym"]
        self.assertIn("等 8 个", rec["blocked"][0], "话里列不下全部句柄时说清一共有几个、在哪里")
        self.assertEqual(rec["asymmetry"]["notes"], [])
        differ = rec["asymmetry"]["opposite_lines"]["differ"]
        self.assertTrue(differ and all(r["handle"] and r["hull_like_by"] and r["max_dist_drawing_units"] > 0 for r in differ), "对不上的线逐条带着句柄")
        _, both, _ = self.runs["asym_note"]
        self.assertTrue(both["asymmetry"]["notes"] and both["asymmetry"]["opposite_lines"]["differ"], "两样都在")

    def test_2_a_caller_declaration_proceeds_and_is_recorded_as_a_weak_item(self):
        type(self).run_once()
        code, rec, out = self.runs["asym-declared"]
        self.assertEqual((code, rec["status"]), (cli.EXIT["partial"], "partial"))
        self.assertIn("symmetry_given_by_caller", {w.split(":")[0] for w in rec["weak"]})
        self.assertIs(rec["asymmetry"]["explicit"], True, "声明不抹掉证据")
        self.assertEqual(sha(out / "hull.glb"), sha(self.runs["mirror"][2] / "hull.glb"), "声明了就按镜像搭：出的模型和两舷一致的图相同")
        self.assertTrue(any("调用方核过图纸以后用 --assume-symmetric 声明的，不是从图上取证的" in a for a in rec["assumptions"]))

    def test_3_both_sides_drawn_and_agreeing_is_corroboration_not_proof(self):
        type(self).run_once()
        for name in ("mirror", "mirror-fallback"):
            with self.subTest(run=name):
                code, rec, out = self.runs[name]
                self.assertEqual(rec["status"], "partial")
                ev = rec["asymmetry"]
                self.assertIs(ev["explicit"], False)
                self.assertIs(ev["both_sides_agree"], True)
                self.assertTrue(len(ev["opposite_lines"]["agree"]) >= 10 and not ev["opposite_lines"]["differ"])
                self.assertTrue(any("对称假设有图上的旁证，不是证明" in a for a in rec["assumptions"]), "对得上只是旁证")
                self.assertFalse(any(a == ONLY_ONE_SIDE for a in rec["assumptions"]), "两侧都画了，就不能再说只画了一侧")
        self.assertEqual(sha(self.runs["mirror"][2] / "hull.glb"), sha(self.runs["drop"][2] / "hull.glb"), "另一侧的线对得上：模型和不画另一侧时逐字节相同")

    def test_4_a_side_word_alone_is_recorded_and_is_not_judged(self):
        type(self).run_once()
        code, rec, out = self.runs["side"]
        self.assertEqual((code, rec["status"]), (cli.EXIT["partial"], "partial"))
        self.assertIs(rec["asymmetry"]["explicit"], False)
        self.assertEqual([w["text"] for w in rec["asymmetry"]["side_words"]], ["右舷"])
        self.assertTrue(rec["asymmetry"]["side_words"][0]["handle"])
        self.assertTrue(any("没有据此判非对称" in a for a in rec["assumptions"]))
        self.assertEqual(sha(out / "hull.glb")[:16], STANDARD_SHA, "一句舷别不改变模型")

    def test_5_one_side_only_is_a_hypothesis_and_the_receipt_is_unchanged(self):
        type(self).run_once()
        code, rec, out = self.runs["std"]
        self.assertEqual(rec["status"], "partial")
        self.assertNotIn("asymmetry", rec, "只画了一侧、没有注记：回执里不写左右舷的证据")
        self.assertIn(ONLY_ONE_SIDE, rec["assumptions"])
        self.assertEqual(sha(out / "hull.glb")[:16], STANDARD_SHA)

    def test_6_short_lines_far_from_the_hull_lines_are_not_evidence(self):
        type(self).run_once()
        # 另一侧一条离船体线很远的短线（标题栏、图框一类的）：记下句柄，不下结论
        doc = ezdxf.readfile(self.src["drop"])
        yc = registered(self.src["drop"]).plan["y"]
        doc.modelspace().add_line((27400.0, yc + 4000.0), (34300.0, yc + 4090.0))
        far = self.root / "far-line.dxf"
        doc.saveas(far)
        ev = L.asymmetry_evidence(registered(far))
        self.assertIs(ev["explicit"], False)
        self.assertEqual((len(ev["opposite_lines"]["agree"]), len(ev["opposite_lines"]["differ"])), (0, 0))
        self.assertEqual(len(ev["opposite_lines"]["not_hull_lines"]), 1)
        self.assertEqual(ev["schema"], "hull-symmetry-evidence/1")

    def test_7_the_other_side_does_not_disturb_the_registration(self):
        type(self).run_once()
        def facts(lp):
            return (lp.frame, round(lp.lattice.x0, 6), round(lp.lattice.d, 9), sorted(lp.lattice.matched), round(lp.plan["y"], 6), lp.plan["sign"], round(lp.prof["y"], 6), lp.prof["sign"],
                    round(lp.s_t, 9), sorted((h, m["view"], m["role"], m["param"]) for h, m in lp.matches.items() if "#" not in h), L.strength(lp))
        base = facts(registered(self.src["drop"]))
        for name in ("mirror", "asym"):
            with self.subTest(drawing=name):
                self.assertEqual(facts(registered(self.src[name])), base)


if __name__ == "__main__":
    unittest.main()
