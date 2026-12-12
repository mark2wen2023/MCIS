"""按图纸类型分流（scripts/route_drawings.py）的测试。只用现场生成的图：型线图用 benchmarks/lines-plan 的发生器，带肋位刻度尺的布置图用
tests/synth_ga.py，剖面图和认不出图种的图在这里临时画。不读任何真实图纸。

图种是按图纸的结构认的（型值表、肋位刻度尺），文字里的图种词只是佐证；每条路径写明出来的是什么范围（整船船壳、候选布置表、局部片体）；
按用户要做的事给路径，做不了的照实说；命令行的退出码；连跑两遍输出逐字节一样。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import ezdxf

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
import route_drawings as R                                              # noqa: E402
import synth_ga as G                                                     # noqa: E402
from synth_lines_plan import Form, build                                 # noqa: E402

PY = sys.executable
# 小船型：只有 5 个站，画起来快
TINY = Form(name="tiny", L=8.0, B=2.4, D=1.0, n=4, stations=[0, 1, 2, 3, 4], wls=[0.3, 0.6, 0.9], buttocks=[0.5, 1.0],
            aft_body=1.0, fore_body=3.0, bow_overhang=0.4, bilge=0.15, camber=0.03, sheer_aft=0.02, sheer_fwd=0.04,
            drafts={"A": 0.5, "B": 0.6})


def plain_drawing(path, texts, lines=(((0, 0), (4000, 0)), ((0, 0), (0, 3000)))):
    """一张只有几根线、几行字的图。"""
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for a, b in lines:
        msp.add_line(a, b)
    for k, (t, at) in enumerate(texts):
        msp.add_text(t, dxfattribs={"height": 250}).set_placement(at)
    msp.add_linear_dim(base=(2000, -800), p1=(0, 0), p2=(4000, 0)).render()
    doc.saveas(str(path))


class RouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.lines, _ = build(TINY, out=cls.dir)                                   # 有线条的型值表
        cls.lines_plain, _ = build(TINY, dict(table_lines=False), out=cls.dir, name="plain")      # 没有画行线、列线的型值表
        made = G.write_drawing(cls.dir / "ga.dxf")
        cls.ga_handles = made["handles"]
        doc = ezdxf.readfile(str(cls.dir / "ga.dxf"))
        cls.ga_title = doc.modelspace().add_text("总布置图", dxfattribs={"height": 300}).set_placement((0, -9000)).dxf.handle
        doc.saveas(str(cls.dir / "ga_named.dxf"))
        plain_drawing(cls.dir / "section.dxf", [("典型剖面结构图", (0, 4000)), ("BL", (-900, -100)), ("中内龙骨", (300, 1200))])
        plain_drawing(cls.dir / "section_en.dxf", [("MIDSHIP SECTION", (0, 4000))])
        plain_drawing(cls.dir / "nothing.dxf", [("说明", (0, 4000)), ("A1", (500, 500))])
        plain_drawing(cls.dir / "words_only.dxf", [("型线图", (0, 4000)), ("说明", (300, 500))])        # 文字里有图种词，图上没有型值表、没有刻度尺
        (cls.dir / "set").mkdir()                                                  # 一套原图：四类各一张
        for name in ("tiny.dxf", "ga.dxf", "section.dxf", "nothing.dxf"):
            (cls.dir / "set" / name).write_bytes((cls.dir / name).read_bytes())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def look(self, name, task="classify"):
        out = self.dir / f"out_{name.replace('.', '_')}_{task}"
        status, rec, routing = R.run(self.dir / name, out, task)
        return status, routing

    def test_offsets_table_makes_a_lines_plan(self):
        for name in ("tiny.dxf", "plain.dxf"):
            status, routing = self.look(name)
            row = routing["drawings"][0]
            self.assertEqual((status, row["kind"], row["agreement"]), ("complete", "lines", "both"), name)
            self.assertGreaterEqual(row["evidence"]["table_stations"], 3)
            self.assertGreaterEqual(row["evidence"]["table_columns_known"], 3)
            self.assertEqual([p["path"] for p in routing["paths"]], ["型线图整船路径"])
            self.assertIn("整船船壳", routing["paths"][0]["scope"])

    def test_lines_plan_variants(self):
        """斜着画的、转置的、英文表头的、大字体转义的、没有画线又转置的型值表：都按结构认成型线图，不靠文字里的图种词。"""
        for k, style in enumerate((dict(rot=17.3), dict(table_transposed=True), dict(headers="en"), dict(bigfont_escape=True),
                                   dict(table_lines=False, table_transposed=True))):
            build(TINY, style, out=self.dir, name=f"v{k}")
            status, routing = self.look(f"v{k}.dxf")
            self.assertEqual((status, routing["drawings"][0]["kind"]), ("complete", "lines"), (style, routing["drawings"][0]["evidence"]))

    def test_frame_rulers_make_a_framed_drawing(self):
        status, routing = self.look("ga.dxf")
        row = routing["drawings"][0]
        self.assertEqual((status, row["kind"], row["agreement"]), ("complete", "framed", "structure_only"))   # 有刻度尺，文字里没有图种词
        self.assertEqual((row["evidence"]["frame_rulers"], row["evidence"]["views"]), (2, dict(profile=1, plan=1, unknown=0)))
        self.assertEqual([p["path"] for p in routing["paths"]], ["读布置图"])
        self.assertIn("不是模型", routing["paths"][0]["scope"])
        status, routing = self.look("ga_named.dxf")
        self.assertEqual((routing["drawings"][0]["kind"], routing["drawings"][0]["agreement"]), ("arrangement", "both"))
        self.assertEqual(routing["drawings"][0]["evidence"]["keywords"]["arrangement"], [self.ga_title])

    def test_section_and_unknown(self):
        for name in ("section.dxf", "section_en.dxf"):
            status, routing = self.look(name)
            row = routing["drawings"][0]
            self.assertEqual((row["kind"], row["agreement"], row["evidence"]["frames_read"], row["evidence"]["table_stations"]), ("section", "keyword_only", False, 0), name)
            self.assertEqual(routing["paths"][0]["path"], "人工读定坐标架后按位置找图元")
            self.assertIn("剖面图自己读不出坐标架", routing["paths"][0]["scope"])
        status, routing = self.look("nothing.dxf")
        self.assertEqual((status, routing["drawings"][0]["kind"], routing["drawings"][0]["agreement"]), ("partial", "unknown", "none"))
        self.assertEqual((routing["paths"], len(routing["cannot"])), ([], 1))
        self.assertTrue(routing["weak"][0].startswith("kind_unknown: nothing.dxf"))

    def test_an_unknown_drawing_with_kind_words_says_so_in_both_places(self):
        """T40（Issue #109 评论 7654244959、7657415273）：文字里有图种词、图上却认不出型值表和肋位刻度尺的图，备注说“文字里有图种词”，
        做不了的事那一栏以前却写“文字里也没有图种词”。现在两处说同一件事；没有图种词的图，说法和以前一样。"""
        status, routing = self.look("words_only.dxf", "hull")
        row = routing["drawings"][0]
        said = "文字里有图种词，但图上既没有认得出的型值表，也没有两头标着 BL 或 CL 的肋位刻度尺"
        self.assertEqual((status, row["kind"], row["notes"]), ("partial", "unknown", [said]))
        self.assertTrue(row["evidence"]["keywords"]["lines"])
        self.assertEqual(routing["cannot"][0], dict(drawing="words_only.dxf", why=f"认不出图种：{said}。先看图；或者走原证据链的调查"))
        self.assertIn("没有认得出的型线图", routing["cannot"][1]["why"])                 # 整套图里没有型线图的那一条照旧
        self.assertEqual(routing["weak"], ["kind_unknown: words_only.dxf 认不出图种", "no_lines_drawing: 没有型线图，出不了整船船壳"])
        status, routing = self.look("nothing.dxf", "hull")
        row = routing["drawings"][0]
        self.assertEqual((row["kind"], row["notes"]), ("unknown", []))
        self.assertEqual(routing["cannot"][0]["why"], "认不出图种：没有认得出的型值表，没有肋位刻度尺，文字里也没有图种词。先看图；或者走原证据链的调查")
        for row in routing["drawings"]:                                               # 每张认不出的图：两处说法一致
            if row["kind"] == "unknown":
                why = next(c["why"] for c in routing["cannot"] if c["drawing"] == row["file"])
                self.assertEqual("文字里也没有图种词" in why, not any(row["evidence"]["keywords"].values()), row["file"])

    def test_task_hull(self):
        status, routing = self.look("ga.dxf", "hull")
        self.assertEqual((status, routing["paths"], routing["weak"]), ("partial", [], ["no_lines_drawing: 没有型线图，出不了整船船壳"]))
        self.assertIn("不是整船", routing["cannot"][0]["why"])
        status, routing = self.look("tiny.dxf", "hull")
        self.assertEqual((status, len(routing["paths"]), routing["cannot"]), ("complete", 1, []))

    def test_task_arrangement(self):
        status, rec, routing = R.run(self.dir / "set", self.dir / "out_set", "arrangement")
        self.assertEqual(status, "partial")
        self.assertEqual(rec["kinds"], {"ga.dxf": "framed", "nothing.dxf": "unknown", "section.dxf": "section", "tiny.dxf": "lines"})
        self.assertEqual([(p["drawing"], p["path"]) for p in routing["paths"]],                 # 先出船壳，再读布置图，最后装配
                         [("tiny.dxf", "型线图整船路径"), ("ga.dxf", "读布置图"), ("section.dxf", "人工读定坐标架后按位置找图元"), (None, "布置表 → 装配")])
        self.assertIn("先有封闭船壳", routing["paths"][0]["why"])
        self.assertIn("scripts/arrangement.py", routing["paths"][-1]["command"])              # 装配那条带着前后两步的命令
        self.assertEqual([c["drawing"] for c in routing["cannot"]], ["nothing.dxf"])          # 型线图在，装配做得了；认不出的那一张做不了
        status, routing = self.look("ga.dxf", "arrangement")
        self.assertEqual((status, [p["path"] for p in routing["paths"]], routing["weak"]), ("partial", ["读布置图", "布置表 → 装配"],
                                                                                            ["no_hull: 没有型线图，出不了船壳，装配做不了"]))
        status, routing = self.look("nothing.dxf", "arrangement")
        self.assertTrue(any(w.startswith("no_arrangement_drawing") for w in routing["weak"]))

    def test_task_local(self):
        status, routing = self.look("nothing.dxf", "local")
        self.assertEqual((status, len(routing["paths"]), routing["cannot"]), ("complete", 1, []))     # 局部路径不挑图种，自己去调查
        self.assertIn("不是整船", routing["paths"][0]["scope"])
        self.assertIn("independent_cli.py", routing["paths"][0]["command"])

    def test_command_line(self):
        def cli(*args):
            r = subprocess.run([PY, "-I", str(SKILL / "scripts" / "route_drawings.py"), *[str(a) for a in args]], capture_output=True, text=True)
            return r.returncode, json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}, r.stderr
        code, rec, err = cli(self.dir / "ga.dxf", "--out", self.dir / "cli1", "--task", "hull")
        self.assertEqual((code, rec["status"], rec["kinds"]), (10, "partial", {"ga.dxf": "framed"}), err)
        routing = json.loads((self.dir / "cli1" / "routing.json").read_text(encoding="utf-8"))
        self.assertEqual((routing["task"], routing["cannot"][0]["drawing"]), ("hull", None))
        self.assertEqual(sorted(p.name for p in (self.dir / "cli1").iterdir()), ["cad", "receipt.json", "routing.json"])
        code, rec, err = cli(self.dir / "nothing.dxf", "--out", self.dir / "cli2")
        self.assertEqual((code, rec["status"]), (10, "partial"), err)
        empty = self.dir / "empty"
        empty.mkdir()
        code, rec, err = cli(empty, "--out", self.dir / "cli3")
        self.assertEqual((code, rec["status"], rec["error"]["type"]), (4, "blocked", "ValueError"), err)
        code, rec, err = cli(self.dir / "ga.dxf", "--out", self.dir / "cli1")
        self.assertEqual(code, 2, err)                                                    # 输出目录必须是新的
        code, rec, err = cli(self.dir / "set", "--out", self.dir / "cli4")
        code2, rec2, err2 = cli(self.dir / "set", "--out", self.dir / "cli5")
        self.assertEqual((code, code2, rec["kinds"]["nothing.dxf"]), (10, 10, "unknown"), (err, err2))   # 四张图里有一张认不出：部分
        for name in ("routing.json", "receipt.json"):
            a = (self.dir / "cli4" / name).read_bytes()
            self.assertEqual(a, (self.dir / "cli5" / name).read_bytes())                   # 连跑两遍逐字节一样

    def test_bad_paths_and_unreadable_files_are_reported_not_crashed(self):
        """T09：输入的路径不存在、--oda 不存在是参数写错（退出码 2）——以前路径不存在时打出崩溃栈；
        读不进来的 DXF 记成“读不了”，一套图都读不了时报阻塞（退出码 4）——以前报成程序失败。"""
        def cli(*args):
            r = subprocess.run([PY, "-I", str(SKILL / "scripts" / "route_drawings.py"), *[str(a) for a in args]], capture_output=True, text=True)
            return r.returncode, json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}, r.stderr
        code, rec, err = cli(self.dir / "no_such_dir", "--out", self.dir / "cli_missing")
        self.assertEqual((code, rec), (2, {}), err)
        self.assertNotIn("Traceback", err)
        self.assertFalse((self.dir / "cli_missing").exists())
        code, rec, err = cli(self.dir / "ga.dxf", "--out", self.dir / "cli_oda", "--oda", self.dir / "no_such_converter")
        self.assertEqual((code, rec), (2, {}), err)
        self.assertNotIn("Traceback", err)
        self.assertFalse((self.dir / "cli_oda").exists())
        (self.dir / "junk").mkdir()
        (self.dir / "junk" / "text.dxf").write_text("这不是图纸\n" * 20, encoding="utf-8")
        whole = (self.dir / "tiny.dxf").read_bytes()
        (self.dir / "junk" / "cut.dxf").write_bytes(whole[: len(whole) // 2])
        code, rec, err = cli(self.dir / "junk", "--out", self.dir / "cli_junk")
        self.assertEqual((code, rec["status"]), (4, "blocked"), err)
        self.assertEqual(rec["kinds"], {"cut.dxf": "unreadable", "text.dxf": "unreadable"})
        routing = json.loads((self.dir / "cli_junk" / "routing.json").read_text(encoding="utf-8"))
        self.assertEqual(routing["paths"], [])
        self.assertEqual([r["kind"] for r in routing["drawings"]], ["unreadable", "unreadable"])


if __name__ == "__main__":
    unittest.main()
