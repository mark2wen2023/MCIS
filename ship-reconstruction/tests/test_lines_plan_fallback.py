"""备用几何建模路径（T32）。

高精度路径走不完时（型值表没有甲板边线两列，停在 no_deck_edge），拿历史链现成的 geometry.read_curves、build_shell、quality 和坐标契约搭一个“表域模型”。核的是：
  ① 没有甲板两列的图出得了封闭、无自交的模型；回执、质量文件、模型两两按指纹对得上；定级工具最多给它视觉展示；放行依据里核过的表域、图上的边界证据和水密分开写，说清是局部几何；
  ② 模型的格点就是型值表印着的数（逐格带句柄和来源），表域外的格如实列成“没有建”；甲板、梁拱、首尾、船底以下都没有冒出来；
  ③ 图上的线只拿来对：只比落在模型覆盖范围里的点；身份没定的线只当留出，不进建模；
  ④ 有甲板两列的图也能走这条路，出的模型和不带甲板两列时逐字节相同（表域模型本来就不建甲板）；
  ⑤ 复用的是历史链的四个工具，一个都不另写；没有完整表域时如实阻塞，不出模型；候选解释在这条路上 never 记 verified。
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

import numpy as np

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
import coordinate_contract                                           # noqa: E402
import geometry                                                      # noqa: E402
import lines_plan as cli                                             # noqa: E402
from linesplan import fallback as F                                  # noqa: E402
from linesplan import lines as L                                     # noqa: E402
from linesplan.dxfio import Drawing                                  # noqa: E402
from linesplan.table import find_tables, parse_offset_table, read_offset_table   # noqa: E402
from synth_lines_plan import CASES, build                            # noqa: E402

FILES = {"hull.glb", "quality.json", "receipt.json", "registration.json", "table-rows.json"}


def strict_json(path):
    """证据文件必须是合乎标准的 JSON（定级工具遇到 NaN/Infinity 就不收）。"""
    return json.loads(Path(path).read_text(encoding="utf-8"), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def kinds(weak):
    return {w.split(":")[0] for w in weak}


class FallbackPath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        warnings.simplefilter("ignore")
        cls.root = Path(tempfile.mkdtemp(prefix="fallback-"))
        cls.addClassCleanup(shutil.rmtree, cls.root, ignore_errors=True)
        cls.src, _ = build(CASES["boxy"], dict(table_deck=False), cls.root, "nodeck")
        cls.deck_src, _ = build(CASES["boxy"], {}, cls.root, "deck")
        cls.nodeck, cls.deck, cls.interp = cls.root / "nodeck", cls.root / "deck", cls.root / "interp"

    @classmethod
    def run_cli(cls, src, out, extra=()):
        with patch.object(sys, "argv", ["lines_plan.py", str(src), "--out", str(out), "--fallback", *extra]), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        return code, strict_json(out / "receipt.json"), out

    @classmethod
    def run_once(cls):
        """三次命令行运行各跑一遍，后面的测试都用这一份（整个类只跑一次）。"""
        if "rec" in cls.__dict__:
            return
        cls.code, cls.rec, out = cls.run_cli(cls.src, cls.nodeck)
        cls.q = strict_json(out / "quality.json")
        cls.code_deck, cls.rec_deck, cls.out_deck = cls.run_cli(cls.deck_src, cls.deck)
        cls.q_deck = strict_json(cls.deck / "quality.json")

    def test_1_builds_a_closed_model_from_a_table_without_deck_columns(self):
        type(self).run_once()
        out = self.nodeck
        self.assertEqual((self.code, self.rec["status"]), (cli.EXIT["partial"], "partial"))
        self.assertEqual(self.rec["path"], "fallback")
        self.assertEqual(sorted(p.name for p in out.iterdir()), sorted(FILES))
        self.assertEqual(self.rec["asset"]["sha256"], sha(out / "hull.glb"), "回执里的模型指纹要等于文件指纹")
        self.assertTrue(all(self.rec["evidence"][n] == sha(out / n) for n in ("quality.json", "registration.json", "table-rows.json")), "证据文件要绑到这一次运行")
        self.assertEqual(self.rec["registration"]["sha256"], sha(out / "registration.json"))
        m = self.q["网格与拓扑"]
        self.assertIs(m["closed_verified"], True)
        self.assertEqual(m["self_intersection_pairs"], 0)
        self.assertEqual(m["components"], 1)
        self.assertNotIn("型值表_对网格", self.q, "表域模型的格点就是型值表的数：没有独立于它的网格可核，不能写这一栏冒充核过")
        self.assertNotIn("留一法", self.q)
        self.assertLessEqual({"fallback_table_domain", "fallback_domain_cut"}, kinds(self.rec["weak"]))
        for doc in (self.rec, self.q):
            self.assertIs(doc["engineering_approved"], False)
            self.assertIs(doc["formal_calculation_authorized"], False)
        size = self.rec["summary"]["size_m"]
        self.assertAlmostEqual(size["breadth"], 10.982, places=2)          # 型值表最大半宽的两倍
        self.assertTrue(0 < size["length"] < 56.0 and 0 < size["height"] < 4.0, "首尾、甲板边线、梁拱都没有建：表域模型比船小")

    def test_2_grades_at_most_display(self):
        type(self).run_once()
        out = self.root / "grade"
        p = subprocess.run([sys.executable, str(SKILL / "entrypoint.py"), "grade", "--hull", str(self.nodeck), "--out", str(out)], capture_output=True, text=True)
        g = json.loads(p.stdout)
        self.assertEqual((g["level"], g["passed"]["display"], g["passed"]["scientific"]), ("display", True, False))
        # 表域模型不量排水体积：这一项记未比较，原因只说质量报告里没有可用的比较结果，不断言图上没写排水量
        self.assertNotIn("排水体积", self.q)
        item = next(x for x in json.loads((out / "grading.json").read_text(encoding="utf-8"))["classes"]["scientific"] if x["name"] == "displacement_vs_drawing")
        self.assertEqual((item["passed"], item["actual"], item["note"]), (True, None, "本次质量报告没有可用的排水量对图比较结果，未比较"))

    def test_3_every_node_is_a_printed_cell_and_the_rest_is_reported_missing(self):
        type(self).run_once()
        out = self.nodeck
        rows = strict_json(out / "table-rows.json")["rows"]
        reg = strict_json(out / "registration.json")
        ot = parse_offset_table(find_tables(Drawing(self.src))[0])
        u = reg["reference"]["scale_drawing_units_per_table_number"] / self.rec["units"]["units_per_m"]     # 型值表的数 → 米
        printed = {(st, r, p) for (st, r, p), v in ot.cells.items() if r in ("wl", "bl") and (v[0] is not None or v[1] in ("同上", "同左"))}    # 等高的层：水线、平底边线
        missing = {(c["station"], *c["level"][:2]) for c in self.q["表域"]["没建的部分"] if c["provenance"] in ("图上印了的数", "空格，按图上的线核过补的（派生）")}
        used = set()
        for r in rows:
            key = (r["station"], r["role"], r["param"])
            self.assertIn(key, printed)
            self.assertIn(r["provenance"], ("drawing", "inferred_from_lines"))
            self.assertTrue(r["handle"], "每一格带着那一格文字的图元句柄")
            if r["provenance"] == "drawing":
                self.assertAlmostEqual(r["breadth_m"], ot.cells[key][0] * u, places=9, msg="格点上的半宽就是表里印的数，没有被图上的线改过")
            used.add(key)
        self.assertEqual(len(used), len(rows))
        self.assertEqual(used | missing, printed, "模型用的格＋没有建的格＝表里印了数的格（等高的层）")
        self.assertFalse(used & missing)
        self.assertEqual(self.q["历史链的记录"]["补的格条数"], 0, "完整表域里没有空格可补：图上的线没有补过数")
        self.assertTrue(all(w.startswith("fallback_") for w in self.rec["weak"]), "没有别的弱项：这条路自己的弱项都说完了")
        gaps = self.rec["summary"]["domain"]["表域两头各差多少"]
        self.assertIsNone(gaps["甲板边线对最高一层_m"], "表里没有甲板边线高度这一列：不猜上面差多少")
        # 放行依据（QA-08B）：不只因为水密——核过的表域、图上的边界证据分开写；说清是局部几何、不是完整的整船船壳
        adm = self.rec["admission"]
        self.assertIn("不是完整的整船船壳", adm["scope"])
        self.assertIn("只说明这一块表域是水密", adm["封闭核验"])
        self.assertEqual((adm["表域"]["建了的格"], adm["表域"]["全表的格"], adm["表域"]["没建的格"]), (144, 184, 40))
        self.assertAlmostEqual(adm["覆盖率_按型值表"]["船长"], 42.0 / 56.0, places=4)          # 表域到 15 号站为止，船长 56 米里取 42 米
        self.assertAlmostEqual(adm["覆盖率_按型值表"]["高度"], 1.0, places=6)
        self.assertIn("细分", adm["没有做的"])
        self.assertEqual(self.q["准入依据"], adm, "质量文件里也有一份")
        self.assertTrue(any("不是完整的整船船壳" in w for w in self.rec["weak"] if w.startswith("fallback_domain_cut")))
        self.assertTrue(all(isinstance(v["inside"], int) for v in adm["边界证据"]["图上的线"].values()))

    def test_4_curves_are_only_compared_and_ambiguous_ones_stay_out_of_the_build(self):
        type(self).run_once()
        cv = self.q["图上的线_对模型"]
        flagged = {r["handle"] for group in ("waterlines", "buttocks", "sections") for r in cv[group] if r["flagged"]}
        self.assertTrue(flagged, "boxy 的甲板轮廓挨着最高水线：身份没定的线要标出来")
        for group in ("waterlines", "buttocks", "sections"):
            for r in cv[group]:
                self.assertEqual(r["inside"] + r["outside"], r["points"])
                self.assertTrue(r["max_mm"] is None or r["max_mm"] >= 0)
        self.assertTrue(all(h not in self.q["表域"]["约束曲线"]["进了建模的"] for h in flagged), "身份没定的线不进建模")
        self.assertTrue(flagged <= set(self.q["表域"]["约束曲线"]["只当留出的"]))
        self.assertLessEqual(cv["totals"]["waterlines"]["n"], sum(r["inside"] for r in cv["waterlines"] if not r["flagged"]), "合计里没有身份没定的线")
        self.assertTrue(all("施工冲突" in k or k in ("补的格条数", "补的格", "退化的三角形", "格网", "带来源的面", "说明") for k in self.q["历史链的记录"]))

    def test_5_with_deck_columns_the_model_is_the_same_and_the_deck_is_reported_missing(self):
        type(self).run_once()
        self.assertEqual((self.code_deck, self.rec_deck["status"]), (cli.EXIT["partial"], "partial"))
        self.assertEqual(sha(self.deck / "hull.glb"), sha(self.nodeck / "hull.glb"), "表域模型不建甲板：带不带甲板两列，出的模型逐字节相同")
        self.assertIn("fallback_columns_unused", kinds(self.rec_deck["weak"]))
        top = self.rec_deck["summary"]["domain"]["表域两头各差多少"]["甲板边线对最高一层_m"]
        self.assertTrue(top and min(top) > 0.0, "有甲板边线高度这一列时写明甲板比最高一层高出多少")
        self.assertIn("甲板边线", self.q_deck["表域"]["columns_unused"][0])

    def test_6_reuses_the_historical_tools_and_blocks_without_a_complete_domain(self):
        self.assertIs(F.read_curves, geometry.read_curves)
        self.assertIs(F.build_shell, geometry.build_shell)
        self.assertIs(F.quality, geometry.quality)
        self.assertIs(F.export_mesh, coordinate_contract.export_mesh)
        warnings.simplefilter("ignore")
        d = Drawing(self.src)
        ot, _ = read_offset_table(find_tables(d))
        lp = L.analyze(ot, d, snap=L.provisional_units(d, ot))
        ue = L.unit_evidence(d, lp)
        calls = []
        wrap = lambda fn, name: lambda *a, **k: (calls.append(name), fn(*a, **k))[1]
        with patch.object(F, "read_curves", wrap(geometry.read_curves, "read")), patch.object(F, "build_shell", wrap(geometry.build_shell, "build")), \
                patch.object(F, "quality", wrap(geometry.quality, "quality")), patch.object(F, "export_mesh", wrap(coordinate_contract.export_mesh, "export")):
            res = F.model(d.doc, ot, lp, ue, self.src.name)
            (self.root / "reuse").mkdir()
            info = F.export(self.root / "reuse", res)
        self.assertEqual(calls[0], "read")
        self.assertEqual(calls.count("build"), 1)
        self.assertEqual(calls[-2:], ["quality", "export"])
        self.assertEqual(calls.count("read"), len(res["curves"]) + len(res["failed"]))
        self.assertEqual(info["vertex_max_error_m"] <= 1e-5, True)
        # 没有一块“至少两站、至少两层都印着数”的完整表域：如实阻塞
        checker = np.array([[1, np.nan, 1, np.nan], [np.nan, 1, np.nan, 1], [1, np.nan, 1, np.nan]])
        self.assertEqual(F.complete_block(dict(xs=[0.0, 1.0, 2.0], levels=[dict(z=0.0), dict(z=1.0), dict(z=2.0), dict(z=3.0)], breadth=checker)), (None, {}))
        with patch.object(F, "complete_block", return_value=(None, None)), self.assertRaises(F.Blocked) as caught:
            F.model(d.doc, ot, lp, ue, self.src.name)
        self.assertTrue(caught.exception.reason.startswith("fallback_no_complete_domain: "))
        # 选表域按覆盖的体积，不按格子数：格子数相同的一长条很浅的和一短截很深的，取后者
        g = dict(xs=[0.0, 1.0, 2.0, 3.0, 4.0, 5.0], levels=[dict(z=0.0), dict(z=0.5), dict(z=1.0), dict(z=1.5)],
                 breadth=np.array([[1.0, 1.0, np.nan, np.nan]] * 3 + [[5.0, 5.0, 5.0, 5.0]] * 3))      # 前三站只有下面两层（窄），后三站四层都有（宽）
        best, _ = F.complete_block(g)
        self.assertEqual((best["i0"], best["i1"], best["k0"], best["k1"]), (3, 5, 0, 3))
        self.assertAlmostEqual(best["volume_m3"], 2.0 * 2.0 * 1.5 * 5.0, places=6)       # 两舷 × 两段站距（2 米）× 层高 1.5 米 × 半宽 5 米

    def test_7_an_interpretation_is_never_verified_on_this_path(self):
        type(self).run_once()
        ot = parse_offset_table(find_tables(Drawing(self.src))[0])
        columns = {str(c.index + 1): cli._role_word(c) for c in ot.columns}
        code, rec, out = self.run_cli(self.src, self.interp, ["--table-interpretation", json.dumps(dict(schema=cli.INTERPRETATION_SCHEMA, table=1, station_column=1, columns=columns))])
        self.assertEqual((code, rec["status"]), (cli.EXIT["partial"], "partial"))
        self.assertEqual(rec["table_interpretation_check"]["status"], "not_verified")
        self.assertIn("table_interpretation_unverified", kinds(rec["weak"]))
        self.assertEqual(sha(out / "hull.glb"), sha(self.nodeck / "hull.glb"), "候选解释和工具自己读的一样：模型相同")
        self.assertIsNone(rec["table_interpretation_check"]["checks"]["table_vs_mesh"]["passed"])

    def test_8_the_launcher_subcommand_is_this_path(self):
        p = subprocess.run([sys.executable, str(SKILL / "scripts" / "fallback.py"), "--help"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)
        self.assertIn("--fallback", p.stdout)


if __name__ == "__main__":
    unittest.main()
