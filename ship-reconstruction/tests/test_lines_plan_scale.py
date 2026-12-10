"""图纸的尺度和单位（两处崩溃的根子）：图按比例缩着画、说明文字里又不写单位时，不崩、不猜，也不闷头按 1:1 做。
图上没有带单位的文字、只有文件头可用时，要先拿型值表的数对图上曲线的比例核一下：核不上就阻塞，说清两头的数各是多少。
调用方核对过图纸以后可以用 --units-per-m 把比例告诉工具，工具照样拿图核一遍，并把它记成调用方给的。
还有：网格没有通过封闭核验就没有模型，退出码是 4，话里写的是哪一项没过、数量是多少。只用现场生成的合成图。"""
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

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lines_plan as cli                                              # noqa: E402
from synth_lines_plan import CASES, build                             # noqa: E402
from test_lines_plan_synth import TINY                                # noqa: E402
from linesplan.dxfio import Drawing                                   # noqa: E402
from linesplan.metrics import MeshAccess, _value                      # noqa: E402
from linesplan.report import drawing_lines                            # noqa: E402

REDUCED = dict(units_per_m=40.0, insunits=4)         # 1:25 的毫米图
CLEAN = dict(invalid_faces=0, degenerate_faces=0, duplicate_faces=0, boundary_edges=0, nonmanifold_edges=0, inconsistent_winding_edges=0,
             duplicate_vertex_count=0, edge_closed_candidate=True, self_intersection_checked=True, vertex_manifold_checked=True)


def add_note(src, dest, text):
    """在图的右边空处另写一行字。字高取图上数字文字的字高。"""
    d = Drawing(src)
    h = sorted(t.h for t in d.texts)[len(d.texts) // 2]
    doc = ezdxf.readfile(str(src))
    doc.modelspace().add_text(text, dxfattribs={"height": h}).set_placement((max(t.x for t in d.texts) + 20 * h, max(t.y for t in d.texts)))
    doc.saveas(str(dest))
    return dest


def verified(**extra):
    """quality() 的结果：各项都过；extra 换掉其中几项。"""
    q = dict(verification_status="executed", verification_error=None, vertex_manifold=True, topology=dict(CLEAN), self_intersection_pairs=0,
             components=1, closed_verified=True)
    q.update(extra)
    return q


def kinds(rec):
    return sorted({str(w).split(":")[0] for w in rec.get("weak") or []})


class DrawingScaleAndUnits(unittest.TestCase):
    """每一张图、每一种调用只跑一次，结果留给各个核对用（整船路径跑一遍要十几秒）。"""
    RUNS = dict(plain=("plain", []), plain_given=("plain", ["--units-per-m", "40"]), reduced=("reduced", []), reduced_given=("reduced", ["--units-per-m", "40"]),
                reduced_nounits=("reduced_nounits", []), given=("reduced_nounits", ["--units-per-m", "40"]), given_wrong=("reduced_nounits", ["--units-per-m", "25"]),
                reduced_note=("reduced_note", []), plain_note=("plain_note", []), full_nounits=("full_nounits", []))

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        d = cls.root / "d"
        form = CASES["boxy"]
        cls.src = dict(plain=build(form, {}, out=d / "plain")[0], reduced=build(form, REDUCED, out=d / "reduced")[0],
                       reduced_nounits=build(form, dict(REDUCED, label_units=False), out=d / "reduced_nounits")[0],
                       full_nounits=build(form, dict(one_text=True, label_units=False), out=d / "full_nounits")[0])     # “站距:3.5”写成一个字、不带单位
        cls.src["reduced_note"] = add_note(cls.src["reduced_nounits"], d / "reduced_note.dxf", "比例 1:25")
        cls.src["plain_note"] = add_note(cls.src["plain"], d / "plain_note.dxf", "比例 1:50")
        cls.ran = {}
        for name, (drawing, extra) in cls.RUNS.items():
            cls.ran[name] = cls.run_cli(cls.src[drawing], name, extra)

    @classmethod
    def run_cli(cls, src, name, extra=()):
        out = cls.root / name
        argv = ["lines_plan.py", str(src), "--out", str(out), "--opts", '{"ring_n": 24}', *extra]
        with patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        return code, json.loads((out / "receipt.json").read_text(encoding="utf-8")), out

    def test_a_reduced_scale_drawing_whose_notes_have_no_units_is_blocked_with_both_numbers(self):
        """以前：文件头按 1:1 理解，模型缩成原大的 1/25，量质量时以 TypeError 失败（退出码 1）。"""
        code, rec, out = self.ran["reduced_nounits"]
        self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"), rec)
        self.assertTrue(rec["blocked"][0].startswith("scale_conflict"), rec["blocked"])
        for said in ("每米 1000 个图纸单位", "每个数 0.04 个图纸单位", "型值表的数要是毫米，每米就是 40 个图纸单位（1:25 的图）", "--units-per-m"):
            self.assertIn(said, rec["blocked"][0])
        self.assertNotIn("asset", rec)
        self.assertFalse((out / "hull.glb").exists())
        self.assertFalse((out / "error.log").exists())
        self.assertNotIn("error", rec)
        self.assertIsNone(rec["units"]["units_per_m"])

    def test_a_full_scale_drawing_without_units_still_uses_the_header_and_says_so(self):
        code, rec, out = self.ran["full_nounits"]
        self.assertEqual(code, cli.EXIT["partial"], rec.get("blocked"))
        self.assertAlmostEqual(rec["units"]["units_per_m"], 1000.0, places=3)
        self.assertTrue(rec["units"]["basis"].startswith("只凭 DXF 头"), rec["units"])
        self.assertIn("scale_from_header_only", kinds(rec))

    def test_reduced_scale_with_units_in_the_notes_is_unchanged(self):
        code, rec, out = self.ran["reduced"]
        self.assertEqual(code, cli.EXIT["partial"], rec.get("blocked"))
        self.assertAlmostEqual(rec["units"]["units_per_m"], 40.0, places=6)
        self.assertEqual(rec["units"]["basis"], "图上带单位的文字")
        self.assertNotIn("scale_given_by_caller", kinds(rec))

    def test_a_scale_note_is_used_when_the_drawing_itself_agrees_with_it(self):
        code, rec, out = self.ran["reduced_note"]
        self.assertEqual(code, cli.EXIT["partial"], rec.get("blocked"))
        self.assertAlmostEqual(rec["units"]["units_per_m"], 40.0, places=6)
        self.assertIn("比例 1:25", rec["units"]["basis"])
        self.assertNotIn("scale_from_header_only", kinds(rec))

    def test_a_scale_note_that_the_drawing_contradicts_is_not_used(self):
        """模型空间 1:1 的图，标题栏里照样写着打印比例 1:50：这行字和图上型值表对曲线的比例不符，不能拿它当比例。"""
        code, rec, out = self.ran["plain_note"]
        self.assertEqual(code, cli.EXIT["partial"], rec.get("blocked"))
        self.assertAlmostEqual(rec["units"]["units_per_m"], 1000.0, places=3)
        self.assertEqual(rec["units"]["basis"], "图上带单位的文字")
        notes = [e for e in rec["units"]["evidence"] if e["source"].startswith("图上文字“比例")]
        self.assertEqual([n["units_per_m"] for n in notes], [None], rec["units"]["evidence"])
        self.assertIn("不采用", notes[0]["raw"])

    def test_the_caller_can_give_the_scale_it_checked_and_it_is_recorded_as_given(self):
        code, rec, out = self.ran["given"]
        self.assertEqual(code, cli.EXIT["partial"], rec.get("blocked"))
        self.assertAlmostEqual(rec["units"]["units_per_m"], 40.0, places=6)
        self.assertIn("调用方给定", rec["units"]["basis"])
        self.assertEqual(kinds(rec), ["scale_given_by_caller", "stern_flat"])
        self.assertTrue((out / "hull.glb").is_file())

    def test_a_given_scale_that_agrees_with_unit_labels_is_not_a_weak_item(self):
        code, rec, out = self.ran["reduced_given"]
        self.assertEqual(code, cli.EXIT["partial"], rec.get("blocked"))
        self.assertEqual(kinds(rec), ["stern_flat"])
        self.assertIn("调用方用 --units-per-m 给的每米 40 个图纸单位和它一致", rec["units"]["basis"])

    def test_a_scale_given_by_the_caller_is_checked_against_the_drawing(self):
        for name, said in (("given_wrong", "每米 25 个图纸单位"), ("plain_given", "图上带单位的文字说的是每米 1000 个")):
            with self.subTest(run=name):
                code, rec, out = self.ran[name]
                self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"), rec)
                self.assertTrue(rec["blocked"][0].startswith("scale_conflict"), rec["blocked"])
                self.assertIn(said, rec["blocked"][0])
                self.assertNotIn("asset", rec)
                self.assertFalse((out / "hull.glb").exists())

    def test_the_scale_must_be_a_positive_number(self):
        for k, bad in enumerate(("0", "-5", "abc")):
            with self.subTest(given=bad), patch.object(sys, "argv", ["lines_plan.py", str(self.src["plain"]), "--out", str(self.root / f"bad{k}"), "--units-per-m", bad]), \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    cli.main()
            self.assertEqual(cm.exception.code, 2)
            self.assertFalse((self.root / f"bad{k}").exists())

    def test_the_model_does_not_depend_on_how_the_drawing_is_scaled_or_labelled(self):
        """同一只船：1:1、缩着画、有没有比例文字、比例是谁给的——交出来的模型一样大，都等于真值的 58.8 × 11 × 4.4 米（取整到毫米）。"""
        for name in ("plain", "reduced", "reduced_given", "reduced_note", "given", "plain_note", "full_nounits"):
            with self.subTest(run=name):
                size = self.ran[name][1]["summary"]["size_m"]
                self.assertEqual([round(size[k], 3) for k in ("length", "breadth", "height")], [58.8, 11.0, 4.4])

    def test_the_receipt_says_where_the_scale_came_from_and_what_each_evidence_gives(self):
        rec = self.ran["plain"][1]
        self.assertEqual(rec["units"]["basis"], "图上带单位的文字")
        self.assertEqual(rec["units"]["agree"], "4/4 条带单位的证据一致")
        self.assertEqual([e["source"] for e in rec["units"]["evidence"]][:1], ["DXF 头 $INSUNITS"])    # 文件头、站距、船宽、船长各一条
        self.assertEqual(len(rec["units"]["evidence"]), 4)
        self.assertNotIn("handle", rec["units"]["evidence"][0])


class NoModelWithoutAVerifiedMesh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)

    def test_a_mesh_that_fails_verification_is_blocked_not_partial(self):
        """以前：没有模型，退出码却是 10（“模型已出”），弱项的话里印的是一张各项都是 0 的字典。"""
        src, _ = build(TINY, {}, out=self.root / "d")
        out = self.root / "out"
        argv = ["lines_plan.py", str(src), "--out", str(out), "--opts", '{"ring_n": 24}']
        with patch.object(cli, "quality", lambda mesh: verified(closed_verified=False, self_intersection_pairs=736)), \
                patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        rec = json.loads((out / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"), (out / "error.log").read_text() if (out / "error.log").exists() else "")
        self.assertIsNone(rec["asset"])
        self.assertFalse((out / "hull.glb").exists())
        self.assertTrue(rec["blocked"][0].startswith("mesh_not_verified"), rec["blocked"])
        self.assertIn("自交 736 对", rec["blocked"][0])
        self.assertNotIn("{", rec["blocked"][0])
        weak = [w for w in rec["weak"] if w.startswith("not_closed_verified")]
        self.assertEqual(len(weak), 1, rec["weak"])
        self.assertIn("自交 736 对", weak[0])
        self.assertNotIn("{'", weak[0])
        self.assertTrue(any("没有导出 GLB" in a for a in rec["assumptions"]))
        self.assertEqual((rec["summary"]["mesh"]["closed"], rec["summary"]["mesh"]["self_intersection_pairs"]), (False, 736))
        self.assertEqual(json.loads((out / "quality.json").read_text(encoding="utf-8"))["网格与拓扑"]["没过的原因"], "自交 736 对")

    def test_the_reason_names_what_failed(self):
        say = cli.mesh_problem
        self.assertIsNone(say(verified()))
        self.assertEqual(say(verified(closed_verified=False, self_intersection_pairs=736)), "自交 736 对")
        q = verified(closed_verified=False, topology=dict(CLEAN, boundary_edges=3, edge_closed_candidate=False))
        self.assertEqual(say(q), "不封闭（开口的边 3 条）")
        self.assertEqual(say(verified(closed_verified=False, components=2)), "分成 2 块")
        self.assertEqual(say(verified(closed_verified=False, vertex_manifold=False)), "顶点不是流形")
        self.assertEqual(say(verified(closed_verified=False, verification_status="environment_blocked", verification_error="ImportError: no igl", self_intersection_pairs=None)),
                         "封闭核验没有做成（ImportError: no igl）")
        q = verified(closed_verified=False, self_intersection_pairs=5, topology=dict(CLEAN, nonmanifold_edges=2, edge_closed_candidate=False))
        self.assertEqual(say(q), "不封闭（非流形边 2 条）；自交 5 对")
        self.assertEqual(say(dict(closed_verified=False)), "没有通过封闭核验")


class StationsAndHeightsTheMeshDoesNotReach(unittest.TestCase):
    """取值的几个函数防住“这个位置上没有圈、够不到这个高度”：以前以 TypeError、IndexError 失败。"""
    N = 6
    SECTION = [(-1.2, 1.0), (-1.2, 0.5), (-1.0, 0.0), (-0.6, 0.0), (-0.2, 0.0), (0.0, 0.0), (0.2, 0.0), (0.6, 0.0), (1.0, 0.0), (1.2, 0.5), (1.2, 1.0), (0.6, 1.0), (-0.6, 1.0)]
    RING = np.array([[1.0, y, z] for y, z in SECTION])[:, 1:]            # 负一舷的甲板边线向下到中线，正一舷向上到甲板边线，再经甲板回来

    def test_a_station_without_a_ring_gives_no_value(self):
        acc = MeshAccess([(1.0, self.RING)], N=self.N)
        self.assertEqual(acc.deck(1.0), (1.2, 1.0))
        self.assertEqual(acc.deck(99.0), (None, None))
        for role in ("deck_y", "deck_z", "wl", "bl", "bottom", "buttock"):
            self.assertIsNone(_value(acc, role, 1.0, 99.0), role)

    def test_a_height_no_ring_reaches_gives_no_design_waterline(self):
        rings = [(1.0, self.RING), (2.0, self.RING)]
        low = drawing_lines(rings, [0.5], 0.5, N=self.N, stations=[1.0])
        self.assertEqual(len(low["design"][0]), 5)                                   # 右舷两点、左舷两点，回到起点
        self.assertEqual(drawing_lines(rings, [], 99.0, N=self.N)["design"], [])
        self.assertEqual(drawing_lines([(1.0, self.RING)], [], 0.5, N=self.N)["design"], [])     # 只有一圈够得到：连不成线
        high = drawing_lines(rings, [99.0], None, N=self.N)["waterlines"]           # 够不到的水线不画；甲板边线照画
        self.assertEqual(len(high), 2)
        self.assertTrue(all(pt[2] != 99.0 for line in high for pt in line))


if __name__ == "__main__":
    unittest.main()
