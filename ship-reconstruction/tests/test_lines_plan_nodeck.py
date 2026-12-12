"""型值表里没有甲板边线两列时的替代配准（T31，Issue #109）。

以前配准拿型值表的甲板边线两列（半宽、高度）当参照：表里没有这两列，三个视图就对不上型值表，阻塞在 no_view_registration。
现在没有这两列（或缺一列）时走另一条路：比例的候选由每一条线、每一列和图上带单位的尺寸文字给出，逐个对全部列核；
两个视图的范围、横剖线图的容差改由表里其余各列和图上画出来的剖面定。核的是：
  ① 同一张合成图去掉甲板两列以后，配准的结果和带着这两列时逐项相同（坐标架、站线格、两个视图的基准线、比例、每条线的身份、横剖线图）；
  ② 高精度路径如实停在 no_deck_edge（缺的就是甲板边线本身），依据写进 registration.json，带着图元句柄；
  ③ 不把最高的水线当甲板边线，不从图上的线推数顶替型值：表里没有这两列就是没有；
  ④ 有这两列的图不走这条路，一步不变；
  ⑤ 型值表自己的列线被当成全局的站线格、单位证据换错时（等距站号、转置的表），配准照常成立（T36 第二阶段）。
只用合成的小船型（随意取的圆整数），不读任何真实图纸。"""
import contextlib
import dataclasses
import hashlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
import lines_plan as cli                                                          # noqa: E402
from linesplan import lines as L                                                  # noqa: E402
from linesplan.dxfio import Drawing                                               # noqa: E402
from linesplan.table import apply_interpretation, find_tables, parse_offset_table, read_offset_table  # noqa: E402
from synth_lines_plan import CASES, build                                         # noqa: E402

SCHEMA = "offset-interpretation/1"


def registered(path):
    """一张图的配准结果（LinesPlan）和它的型值表。"""
    d = Drawing(path)
    from linesplan.table import read_offset_table
    ot, _ = read_offset_table(find_tables(d))
    lp = L.analyze(ot, d, snap=L.provisional_units(d, ot))
    return ot, lp


def close(x, y):
    return (x is None and y is None) or (x is not None and y is not None and abs(x - y) <= 1e-6 * max(1.0, abs(x), abs(y)))


def identities(lp, view):
    return {h: (m["role"], m["param"], frozenset(m.get("names") or ())) for h, m in lp.matches.items() if m["view"] == view}


def strict_json(path):
    """证据文件必须是合乎标准的 JSON（定级工具遇到 NaN/Infinity 就不收）。"""
    return json.loads(Path(path).read_text(encoding="utf-8"), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))


class TablesWithoutDeckColumns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="nodeck-"))
        cls.addClassCleanup(shutil.rmtree, cls.root, ignore_errors=True)
        cls.files = {}
        for case in ("boxy", "knuckle", "round"):
            for style, tag in ((dict(table_deck=False), "nodeck"), ({}, "deck")):
                dxf, _ = build(CASES[case], style, cls.root, f"{case}-{tag}")
                cls.files[(case, tag)] = dxf
        cls.reg = {k: registered(p) for k, p in cls.files.items()}

    def test_registration_without_deck_columns_is_the_registration_with_them(self):
        for case in ("boxy", "knuckle", "round"):
            with self.subTest(case=case):
                _, a = self.reg[(case, "deck")]
                _, b = self.reg[(case, "nodeck")]
                self.assertTrue(L.strong(b), "去掉甲板两列以后三个视图也要认得够硬")
                self.assertEqual((a.frame, b.frame), (a.frame, a.frame))
                self.assertTrue(close(a.lattice.x0, b.lattice.x0) and close(a.lattice.d, b.lattice.d), "站线格要相同")
                self.assertEqual(sorted(a.lattice.matched), sorted(b.lattice.matched))
                for va, vb in ((a.plan, b.plan), (a.prof, b.prof)):
                    self.assertTrue(close(va["y"], vb["y"]) and va["sign"] == vb["sign"], "基准线和方向要相同")
                self.assertTrue(close(a.s_t, b.s_t) and close(a.lab_f, b.lab_f), "比例和表头数字的单位要相同")
                frames = lambda lp: sorted((sg, round(x["x"], 3), round(x["y"], 3), x["zsign"], sorted(r[0] for r in x["rows"])) for sg, x in (lp.body or {}).items())
                self.assertEqual(frames(a), frames(b), "横剖线图两侧的中线、基线、站号要相同")

    def test_every_identity_except_the_deck_edge_is_kept_and_nothing_is_invented(self):
        deckish = lambda names: any(r in ("deck_y", "deck_z") for r, _ in names)
        for case in ("boxy", "knuckle", "round"):
            with self.subTest(case=case):
                _, a = self.reg[(case, "deck")]
                _, b = self.reg[(case, "nodeck")]
                for view in ("plan", "prof"):
                    ia, ib = identities(a, view), identities(b, view)
                    deck = {h for h, m in ia.items() if m[0] in ("deck_y", "deck_z") or deckish(m[2])}
                    for h, m in ia.items():
                        if h in deck and m[0] in ("deck_y", "deck_z"):
                            continue                                       # 甲板边线自己：表里没有这一列，不认（下面单独看）
                        self.assertIn(h, ib, f"{case} {view} 线 {h} 带着甲板两列时认得出，去掉以后也该认得出")
                        self.assertEqual((ib[h][0], ib[h][1]), (m[0], m[1]))
                    self.assertFalse({(r, p) for m in ib.values() for r, p in [(m[0], m[1])] if r in ("deck_y", "deck_z")},
                                     "表里没有甲板边线两列，不能凭空认出甲板边线")
                self.assertFalse(b.col("deck_y") or b.col("deck_z"), "表里没有甲板两列就是没有：不拿别的数顶替")

    def test_a_deck_outline_next_to_the_top_waterline_is_flagged_not_hidden(self):
        """直舷的船，甲板边线和最高的一条水线只差十来个图纸单位，落在认线的容差以内：没有甲板列时它会对得上那条水线。
        不改认线的规矩（有甲板列时也是这样认的），可是配准证据里要逐根标出来，不藏着。"""
        _, b = self.reg[("boxy", "nodeck")]
        ev = L.registration_evidence(b, snap=L.provisional_units(Drawing(self.files[("boxy", "nodeck")]), b.ot))
        flagged = [m for m in ev["views"]["plan"]["identified"] if m["apart_sharers"]]
        self.assertTrue(flagged, "同一列有读数分得开的线，要标出来")
        for m in flagged:
            self.assertEqual((m["role"], m["param"]), ("wl", 3500.0))
            self.assertTrue(all(s["max_diff_drawing_units"] > 3.0 for s in m["apart_sharers"]))
        kinds = {c["kind"] for c in ev["conflicts"]}
        self.assertIn("column_shared_apart", kinds)

    def test_profile_height_comes_from_drawn_sections_not_from_the_table_alone(self):
        """平行中体里靠中线的纵剖线和龙骨重合（高度是 0），表里纵剖线一组最大的数比型深小得多：拿它当纵剖面图的高度，
        整条的剖面都进不了搜索的窗口。纵剖面图的高度要看横剖线图里画出来的剖面。"""
        _, b = self.reg[("boxy", "nodeck")]
        S = __import__("numpy").array(b.ot.stations())
        from_table = L.view_height(b, S, "prof", b.s_t)
        self.assertLess(from_table, 3000.0)
        self.assertGreater(b.body_height, 4000.0, "型深 4.0 米，画出来的剖面到甲板边线")
        self.assertLess(b.body_height, 4400.0, "可也不能被图框（四十几米高）带走")

    def test_evidence_file_is_strict_json_with_handles_and_marks_derived_values(self):
        _, b = self.reg[("round", "nodeck")]
        ev = L.registration_evidence(b, snap=L.provisional_units(Drawing(self.files[("round", "nodeck")]), b.ot))
        text = json.dumps(ev, ensure_ascii=False)
        self.assertNotIn("NaN", text)
        self.assertNotIn("Infinity", text)
        self.assertEqual((ev["table_has_deck_columns"]["deck_y"], ev["table_has_deck_columns"]["deck_z"]), (False, False))
        for view in ("plan", "prof"):
            self.assertTrue(ev["views"][view]["baseline_handles"], "基准线要带着图元句柄")
            self.assertTrue(ev["views"][view]["identified"] and all(m["handle"] for m in ev["views"][view]["identified"]))
            self.assertTrue(any(c["adopted"] for c in ev["views"][view]["candidates"]), "采用的那个假设要标出来")
        self.assertTrue(ev["station_lattice"]["stations"] and all(s["handles"] for s in ev["station_lattice"]["stations"][:3]))
        for u in ev["unexplained_lines"]:
            self.assertTrue(u["derived"], "从曲线上量出来的数都是推导的")
        self.assertFalse(ev["engineering_approved"] or ev["formal_calculation_authorized"])


class HighPrecisionPathBlocksHonestly(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="nodeck-cli-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.src, _ = build(CASES["boxy"], dict(table_deck=False), self.root, "nodeck")

    def run_cli(self, src, name="out", extra=()):
        out = self.root / name
        with patch.object(sys, "argv", ["lines_plan.py", str(src), "--out", str(out), *extra]), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main()
        return code, strict_json(out / "receipt.json"), out

    def test_blocked_with_no_deck_edge_after_registration_and_writes_the_evidence(self):
        code, rec, out = self.run_cli(self.src)
        self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
        self.assertTrue(rec["blocked"][0].startswith("no_deck_edge: "), rec["blocked"])
        self.assertIn("甲板边线半宽、甲板边线高度这两列", rec["blocked"][0])
        self.assertIn("不把最高的水线当甲板边线", rec["blocked"][0])
        self.assertIn("ship-reconstruction fallback", rec["blocked"][0])
        self.assertNotIn("asset", rec)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["receipt.json", "registration.json"])
        said = rec["registration"]
        self.assertEqual(said["file"], "registration.json")
        self.assertEqual(said["sha256"], hashlib.sha256((out / "registration.json").read_bytes()).hexdigest())
        ev = strict_json(out / "registration.json")
        self.assertEqual(ev["schema"], "view-registration/1")
        self.assertTrue(ev["strength"]["strong"], "三个视图要对上型值表，不然就不是替代配准成立、只是换了地方阻塞")
        self.assertAlmostEqual(ev["reference"]["scale_drawing_units_per_table_number"], 1.0, places=9)      # 毫米表、1:1 的毫米图：每个数 1 个图纸单位
        self.assertAlmostEqual(rec["units"]["units_per_m"], 1000.0, places=6)
        self.assertFalse(rec["engineering_approved"] or rec["formal_calculation_authorized"])

    def test_with_both_deck_columns_the_old_path_unchanged_and_no_registration_file(self):
        src, _ = build(CASES["boxy"], {}, self.root, "deck")
        code, rec, out = self.run_cli(src, "with-deck")
        self.assertEqual(rec["status"], "partial")
        self.assertNotIn("registration", rec)
        self.assertNotIn("registration.json", [p.name for p in out.iterdir()])
        self.assertEqual(hashlib.sha256((out / "hull.glb").read_bytes()).hexdigest()[:16], "662a75a3c0b9d31d", "有甲板两列的图，船壳要和以前逐字节相同")

    def test_coarse_table_numbers_without_deck_columns_still_register(self):
        """型值表的数取整到分米、厘米，又没有甲板两列：各条线自己对各列给出的比例离散过不了门槛，比例候选只能来自带单位的文字和站线格。
        纵剖面图那一步以前没拿到这份依据（半宽水线图那一步有，T36 查出），这种图停在 no_view_registration；现在两步一样拿着它，
        该有的判断一条没少：共同的比例、认出的线不少于两条都照旧。配准成立以后高精度路径照例如实停在 no_deck_edge。"""
        for case in ("boxy", "knuckle", "round"):
            for quantum in (0.1, 0.01):
                with self.subTest(case=case, quantum=quantum):
                    src, _ = build(CASES[case], dict(table_deck=False, table_quantum=quantum), self.root, f"{case}-{quantum}")
                    self.assertTrue(L.strong(registered(src)[1]), "三个视图要认得够硬")
                    code, rec, out = self.run_cli(src, f"out-{case}-{quantum}")
                    self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
                    self.assertEqual([b.split(":")[0] for b in rec["blocked"]], ["no_deck_edge"], rec["blocked"])
                    self.assertTrue(strict_json(out / "registration.json")["strength"]["strong"])

    def test_coarse_table_numbers_take_the_fallback_path_to_a_model(self):
        src, _ = build(CASES["boxy"], dict(table_deck=False, table_quantum=0.1), self.root, "dm")
        code, rec, out = self.run_cli(src, "dm-fallback", ["--fallback"])
        self.assertEqual((code, rec["status"]), (cli.EXIT["partial"], "partial"))
        self.assertTrue((out / "hull.glb").is_file(), "备用路径按同一份配准搭表域模型")
        self.assertIn("admission", rec, "放行依据照常写进回执")
        self.assertFalse(rec["engineering_approved"] or rec["formal_calculation_authorized"])

    def test_table_grid_lines_winning_the_global_unit_lattice_do_not_break_registration(self):
        """等距站号、转置的型值表：表自己的列线也是一格“站线”，套上的站号不比视图的站线格少、间距还小——全局的单位证据取到的是它，换出来的单位不对
        （Issue #109 评论 7649800925 在独立验收方的图上查到的）。型值表的数又取整到分米、没有甲板两列时，各条线自己对各列给不出比例，
        以前这张图停在 no_view_registration。现在每个站线格假设用自己换的单位证据（换法、门槛都没有变），配准成立，高精度路径照例如实停在 no_deck_edge；
        诊断里记着全局那一个站线格不是这一个。独立的验收图不在研发侧，这里用的是公开套件的画法。"""
        form = dataclasses.replace(CASES["boxy"], n=20, stations=[float(s) for s in range(21)])
        src, _ = build(form, dict(table_deck=False, table_transposed=True, table_quantum=0.1), self.root, "transposed-dm")
        d = Drawing(src)
        ot, _ = read_offset_table(find_tables(d))
        seed = L._seed_lattice(d, ot)
        self.assertIsNotNone(seed)
        self.assertFalse(abs(L.provisional_units(d, ot) / 1000.0 - 1) < 0.05, "全局的单位证据是从型值表自己的列线换的，不对")
        lp = L.analyze(ot, d, snap=L.provisional_units(d, ot))
        self.assertTrue(L.strong(lp), "三个视图要认得够硬")
        self.assertFalse(L._same_lattice(seed[1], lp.lattice), "配准认定的站线格不是全局那一个")
        self.assertAlmostEqual(L.provisional_units(d, ot, lp.lattice) / 1000.0, 1.0, places=9, msg="配准认定的站线格自己换出来的是对的")
        step = next(st for st in lp.registration_trace["steps"] if abs(st["x0"] - lp.lattice.x0) < 1e-6 and abs(st["step"] - lp.lattice.d) < 1e-6)
        ue = step["unit_evidence"]
        self.assertEqual((ue["from_this_lattice"], ue["global_seed_lattice_is_this"]), (True, False))
        self.assertLess(abs(step["plan"][0]["s_t"] / ue["seeds"][1] - 1), 1e-9, "半宽水线图的比例就是带单位的文字和站线格给出的那一个（分米表：每个数 100 个图纸单位）")
        self.assertTrue(ue["plan_scale_within_5pct_of_a_seed"][0])
        code, rec, out = self.run_cli(src, "cli")
        self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
        self.assertEqual([b.split(":")[0] for b in rec["blocked"]], ["no_deck_edge"], rec["blocked"])
        ev = strict_json(out / "registration.json")
        self.assertTrue(ev["strength"]["strong"])
        self.assertAlmostEqual(ev["reference"]["scale_and_unit_evidence"]["units_per_m"] / 1000.0, 1.0, places=9, msg="证据里的单位按配准认定的站线格写")

    def test_a_table_with_deck_columns_and_a_transposed_grid_gives_the_same_model_as_a_plain_table(self):
        """同一个船型、同样取整到分米的数、带着甲板两列：转置的表和正着画的表以前出的结果不一样（转置的那张单位证据取错了，网格核不过）。
        现在两张图的模型逐字节相同。有参照列的认线路径没有动，变的只是比例取整时用的单位证据。"""
        form = dataclasses.replace(CASES["boxy"], n=20, stations=[float(s) for s in range(21)])
        got = {}
        for tag, style in (("transposed", dict(table_transposed=True)), ("plain", {})):
            src, _ = build(form, dict(table_quantum=0.1, **style), self.root, f"deck-dm-{tag}")
            code, rec, out = self.run_cli(src, f"cli-{tag}")
            self.assertEqual((code, rec["status"]), (cli.EXIT["partial"], "partial"), rec.get("blocked"))
            self.assertTrue((out / "hull.glb").is_file(), "网格核得过才出模型")
            got[tag] = hashlib.sha256((out / "hull.glb").read_bytes()).hexdigest()
        self.assertEqual(got["transposed"], got["plain"])

    def test_missing_only_the_deck_height_column(self):
        src, _ = build(CASES["boxy"], {}, self.root, "deck-one")
        columns = {str(c.index + 1): ("unknown" if c.role == "deck_z" else cli._role_word(c)) for c in parse_offset_table(find_tables(Drawing(src))[0]).columns}
        interp = dict(schema=SCHEMA, table=1, station_column=1, columns=columns)
        code, rec, out = self.run_cli(src, "one", ["--table-interpretation", json.dumps(interp)])
        self.assertEqual((code, rec["status"]), (cli.EXIT["blocked"], "blocked"))
        kinds = [b.split(":")[0] for b in rec["blocked"]]
        self.assertIn("no_deck_edge", kinds, rec["blocked"])
        text = next(b for b in rec["blocked"] if b.startswith("no_deck_edge"))
        self.assertIn("甲板边线高度这一列", text)
        self.assertNotIn("甲板边线半宽、甲板边线高度这两列", text)
        ev = strict_json(out / "registration.json")
        self.assertEqual((ev["table_has_deck_columns"]["deck_y"], ev["table_has_deck_columns"]["deck_z"]), (True, False))
        self.assertIn("型值表的甲板边线半宽一列", ev["reference"]["plan"])
        self.assertIn("没有参照列", ev["reference"]["prof"])


if __name__ == "__main__":
    unittest.main()
