"""SKILL.md 路径 B 里的导航命令（T37，Issue #109 评论 7650149656、7650406801、7651508984、7652067383）。

独立验收让真实宿主走路径 B：两次都停在“读整份 table-evidence.json”（46 KB，数字矩阵和每格句柄都在里面），没有走到提交候选解释那一步。
说明里现在给了两条可以照抄的只读命令：把证据文件压成一张索引（表号、方向、图纸窗口、各列的原表头和自动认出的含义、照着填的模板），
以及按表号和方向读取各列自上而下的数、按列号取需要的值（T39，Issue #109 评论 7653605622：它返回这一读法的全部列，以前说明写的是“只读那一列”）。这里守的是：说明里写的命令原样拿出来真能跑，跑出来的和证据文件里的逐项一致；
说明里写明了不能跳过的几件事（只填一个模板对象、不自动填表、只有 verified 算核住）。只用合成图。"""
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
sys.path.insert(0, str(SKILL / "tests"))
from test_table_interpretation import GIBBERISH, HEADERS, TINY, retitle_texts, run_cli   # noqa: E402
from synth_lines_plan import build                                                     # noqa: E402
import preview                                                                        # noqa: E402

DOC = (SKILL / "SKILL.md").read_text(encoding="utf-8")


def documented(prefix):
    """SKILL.md 里以这段开头的命令行（原样）。"""
    hits = [l for l in DOC.split("\n") if l.startswith(prefix)]
    assert len(hits) == 1, (prefix, len(hits))
    return hits[0]


def shell(command, run_dir, cwd):
    """照说明里的写法在 shell 里跑：`RUN` 是那次运行的输出目录，`python` 按说明换成本机解释器（本机的 sh 里没有叫 python 的命令）。"""
    assert command.startswith("python "), command[:20]
    p = subprocess.run(["sh", "-c", shlex.quote(sys.executable) + command[len("python"):]], capture_output=True, text=True, cwd=cwd,
                       env=dict(os.environ, RUN=str(run_dir), PYTHONDONTWRITEBYTECODE="1"))
    return p.returncode, p.stdout, p.stderr


class PathBNavigationCommands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="pathb-nav-"))
        cls.addClassCleanup(shutil.rmtree, cls.root, ignore_errors=True)
        src, _ = build(TINY, {}, out=cls.root / "gen", name="tiny")
        cls.src = cls.root / "gibberish.dxf"
        cls.retitled = retitle_texts(src, cls.src, dict(zip(HEADERS, GIBBERISH)))        # 表头换成没见过的写法
        cls.out_dir = cls.root / "run"
        code, _, rec = run_cli(cls.src, cls.out_dir)
        cls.code, cls.rec = code, rec
        cls.evidence = json.loads((cls.out_dir / "table-evidence.json").read_text(encoding="utf-8"))

    def test_the_evidence_file_is_the_real_thing_and_the_headers_are_not_recognised(self):
        self.assertGreater(self.retitled, 0)
        self.assertEqual(self.code, 4)
        self.assertIn("table_columns_unknown", [b.split(":")[0] for b in self.rec["blocked"]])
        self.assertIsInstance(self.evidence, list)
        self.assertGreater((self.out_dir / "table-evidence.json").stat().st_size, 5000, "整份文件带着数字矩阵和句柄，不小")

    def test_navigation_command_runs_as_written_and_matches_the_file(self):
        command = documented("python -c 'import json,sys; e=json.load(open(sys.argv[1],encoding=\"utf-8\")); keys=")
        before = (self.out_dir / "table-evidence.json").read_bytes()
        code, out, err = shell(command, self.out_dir, self.root)
        self.assertEqual((code, err), (0, ""), err)
        got = json.loads(out)
        want = [x for x in self.evidence if 1 <= x["表序号"] <= 4]
        self.assertEqual(len(got), len(want))
        keys = ("列", "表头文字", "数字格数", "自动认出的含义", "参数")
        for g, x in zip(got, want):
            self.assertEqual((g["table"], g["transposed"], g["window"], g["template"]), (x["表序号"], x["转置"], x["图纸坐标范围"], x["候选解释模板"]))
            self.assertEqual(g["columns"], [{k: c[k] for k in keys} for c in x["各列"]])
        self.assertEqual((self.out_dir / "table-evidence.json").read_bytes(), before, "导航只读，不改证据文件")

    def test_the_index_keeps_the_original_headers_and_shows_what_was_not_recognised(self):
        command = documented("python -c 'import json,sys; e=json.load(open(sys.argv[1],encoding=\"utf-8\")); keys=")
        code, out, err = shell(command, self.out_dir, self.root)
        self.assertEqual(code, 0, err)
        first = json.loads(out)[0]
        headers = [c["表头文字"] for c in first["columns"] if c["表头文字"] in GIBBERISH]
        self.assertEqual(sorted(headers), sorted(GIBBERISH), "索引里留着原表头")
        self.assertTrue(all(c["自动认出的含义"] == "unknown" for c in first["columns"] if c["表头文字"] in GIBBERISH))
        self.assertLess(len(out), 0.2 * (self.out_dir / "table-evidence.json").stat().st_size, "索引是一条紧凑的 JSON，比整份文件小得多")

    def test_the_index_leaves_out_tables_the_interface_does_not_accept(self):
        run = self.root / "run5"
        run.mkdir()
        padded = self.evidence + [dict(self.evidence[0], 表序号=5)]
        (run / "table-evidence.json").write_text(json.dumps(padded, ensure_ascii=False), encoding="utf-8")
        command = documented("python -c 'import json,sys; e=json.load(open(sys.argv[1],encoding=\"utf-8\")); keys=")
        code, out, err = shell(command, run, self.root)
        self.assertEqual(code, 0, err)
        self.assertTrue(all(1 <= g["table"] <= 4 for g in json.loads(out)))
        self.assertEqual(len(json.loads(out)), len(self.evidence))

    def test_column_numbers_command_reads_every_column_and_refuses_a_missing_table(self):
        """第二条命令按表号和方向返回这一读法的全部列（以列号为键），要哪一列照列号取；不是只读一列（T39）。"""
        command = documented("python -c 'import json,sys; e=json.load(open(sys.argv[1],encoding=\"utf-8\")); t=int(sys.argv[2]);")
        self.assertIn("<表序号> <true|false>", command)
        for x in self.evidence:
            code, out, err = shell(command.replace("<表序号> <true|false>", f"{x['表序号']} {str(x['转置']).lower()}"), self.out_dir, self.root)
            self.assertEqual((code, err), (0, ""), (x["表序号"], x["转置"], err))
            got = json.loads(out)
            self.assertEqual(got, {str(c["列"]): c["数字自上而下"] for c in x["各列"]}, "这一读法的每一列都在，自上而下")
            self.assertEqual(list(got), [str(c["列"]) for c in x["各列"]], "以列号为键")
        self.assertTrue(any(len(x["各列"]) > 1 for x in self.evidence), "对照里有多列的读法：返回的确实不止一列")
        code, out, err = shell(command.replace("<表序号> <true|false>", "9 false"), self.out_dir, self.root)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("没有表序号", err)

    def test_the_text_keeps_the_gates(self):
        text = DOC[DOC.index("**`table-evidence.json` 先看导航，不读整份。**"):DOC.index("读表有两条路径：")]
        for said in ("顶层是按表排列的数组", "不是数组下标", "`候选解释模板`", "候选解释接口只收第 1—4 张表", "只填一个模板对象", "不要把索引本身交给接口，也不要自动填表",
                     "和失败那次一样的 `hull` 参数", "新的 `--out`", "`table_interpretation_check.status`", "只有 `verified` 算候选解释核住了",
                     "`not_verified`、`table_interpretation_rejected` 都不算", "就如实阻塞", "表头占两行时", "两处是同一列",
                     "按表号和方向读取各列自上而下的数，按列号取需要的值", "以列号为键"):
            self.assertIn(said, text)
        self.assertNotIn("只读那一列", text, "第二条命令返回这一读法的全部列（T39）")
        self.assertEqual(text.count("```sh"), 2, "两条命令都在代码块里，可以照抄")
        step1 = next(l for l in DOC.split("\n") if l.startswith("1. **拿到具体的失败原因和中间结果。**"))
        self.assertIn("**不要读整份**", step1)
        # 试运行的子智能体报过“几条阻塞原因一起出现时不知道听哪条”：说明里要指着被指成根因的那一条
        self.assertIn("先处理被指成根因的那一条", step1)
        self.assertIn("别拿 C 去绕开还在的那一条", step1)

    def test_the_preview_keys_named_in_the_text_are_what_the_tool_writes(self):
        # 恢复第 2 步写着 preview.json 的 image.texts 每条的键和坐标原点；这里拿工具实际写出来的核
        step2 = next(l for l in DOC.split("\n") if l.startswith("2. **看原始的东西，不看结论。**"))
        self.assertIn("原点在图的左上角", step2)
        named = re.findall(r"`(id|text|handle|px|box_px)`", step2)
        self.assertEqual(named, ["id", "text", "handle", "px", "box_px"])
        outside = Path(tempfile.mkdtemp(prefix="pathb-nav-prev-"))        # 输出目录要在输入文件的目录以外
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        out = outside / "preview"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = preview.main([str(self.src), "--out", str(out), "--width", "1200"])
        self.assertEqual(code, 0, buf.getvalue()[-300:])
        image = json.loads((out / "preview.json").read_text(encoding="utf-8"))["image"]
        self.assertTrue(image["texts"])
        for t in image["texts"]:
            self.assertTrue({"id", "text", "handle", "px"} <= set(t), t)
            self.assertEqual(len(t["px"]), 2, t)
        self.assertTrue(any("box_px" in t for t in image["texts"]), "画成框的文字带着包围盒")
        self.assertTrue(all(len(t["box_px"]) == 4 for t in image["texts"] if "box_px" in t))
        # 原点在左上角、y 向下：编号自上而下，像素的 y 只会不减
        self.assertEqual([t["id"] for t in image["texts"]], sorted(t["id"] for t in image["texts"]))
        ys = [t["px"][1] for t in image["texts"]]
        self.assertEqual(ys, sorted(ys), ys[:20])
        self.assertLessEqual(max(ys), image["height"])
        self.assertGreaterEqual(min(t["px"][0] for t in image["texts"]), 0)


if __name__ == "__main__":
    unittest.main()
