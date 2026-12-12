"""`blocked` 里 `no_view_registration` 和 `table_columns_unknown` 一起来时怎么选路（T41 续，Issue #109 评论 7657017716、7657415273）。

独立验收查到：配准不成立时回执先写 `no_view_registration`，再写 `table_columns_unknown`（后一条的话里写着“上面那条阻塞……多半由此而来”）；
算法选择指南的阻塞原因表把前者归成“都做不了”、后者归 B，却没有说两条一起来时怎么办——只看第一条就停，会把能靠 B 恢复的图误判成终止。
真实宿主在一张两码并存、没有证明能恢复的图上还试了一次 `--fallback`。

说明里加了两段（算法选择指南阻塞原因表的前面、SKILL.md 三条路的表后面），这里守三件事：
  ① 两段都在、各在它该在的位置，关键的话都在：读全部条目；并存时先按 B 查原图和 table-evidence.json；只有存在可核验的候选解释才在新目录重跑 A；
     未配准不是允许 C 的条件；仍未配准、解释没核住或另有硬阻断时保持阻塞；两段指向 SKILL.md 的那几处确实在、还说着同一件事；
  ② 说明说的是工具的真实行为：一张表头全是没见过的写法、三个视图因此对不上的合成图，首次运行就是这两条、这个顺序、这句话，
     运行目录里有 table-evidence.json，没有模型；
  ③ 同一张图带上核得住的候选解释、在新目录重跑，核验是 verified、出模型，首次失败的目录原样还在；备用路径（C）在同一张图上照旧是这两条、不出模型。
只用合成图，不改任何一条判断。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
sys.path.insert(0, str(SKILL / "tests"))
from synth_lines_plan import build                                                                    # noqa: E402
from test_table_interpretation import GIBBERISH, HEADERS, TINY, retitle_texts, run_cli, spec                # noqa: E402

GUIDE = (SKILL / "references" / "tool-selection.md").read_text(encoding="utf-8")
MANUAL = (SKILL / "SKILL.md").read_text(encoding="utf-8")
GUIDE_LEAD = "**先读 `blocked` 的全部条目，不以第一条决定终止。**"
MANUAL_LEAD = "**`blocked` 的全部条目都要读，不以第一条决定终止。**"
TABLE_HEAD = "| 阻塞原因（`blocked` 的记号） | 走哪条 | 怎么做 |"
PATH_C = "| C 备用几何工具，研究级降级 |"
ROOT_CAUSE_SENTENCE = "上面那条阻塞（no_view_registration）多半由此而来"


def paragraph(text, lead):
    """以 lead 开头的那一段（前后都是空行）。只有一段才算。"""
    paras = [p for p in text.split("\n\n") if p.startswith(lead)]
    assert len(paras) == 1, (lead, len(paras))
    return paras[0]


class TheTwoTexts(unittest.TestCase):
    def test_the_guide_says_it_right_before_the_blocking_reason_table(self):
        p = paragraph(GUIDE, GUIDE_LEAD)
        self.assertLess(GUIDE.index(p), GUIDE.index(TABLE_HEAD), "写在阻塞原因表的前面：查表以前先读到它")
        self.assertGreater(GUIDE.index(p), GUIDE.index(PATH_C), "写在三条路那张表的后面")
        for said in ("先读 `blocked` 的全部条目，不以第一条决定终止",                                     # 验收方给的句子（Issue #109 评论 7657017716）
                     "若 `no_view_registration` 与 `table_columns_unknown` 并存，可先按 B 查阅原图与 `table-evidence.json`，"
                     "只有存在可核验的候选解释才在新目录重跑 A；不能将未配准当作允许 C 的条件。",
                     "若仍未配准、解释未 `verified` 或另有未解决的硬阻断，则保持阻塞，不交付成功模型；已知非对称冲突仍按原人工确认规定处理。",
                     ROOT_CAUSE_SENTENCE, "“自动读图失败时：自己恢复的七步”", "“没有交出模型（阻塞）时也写交付说明”", "用工具生成阻塞说明"):
            self.assertIn(said, p)
        self.assertNotIn("可恢复", p, "并存不等于能恢复：能不能恢复看有没有核得住的候选解释")

    def test_the_manual_repeats_it_after_the_three_paths_and_points_back(self):
        p = paragraph(MANUAL, MANUAL_LEAD)
        at = MANUAL.index(p)
        self.assertGreater(at, MANUAL.index(PATH_C), "写在三条路那张表（B 在里面）的后面")
        self.assertGreater(at, MANUAL.index("**`asymmetric_hull` 不在 B 里。**"), "写在 asymmetric_hull 那一段的后面")
        self.assertLess(at, MANUAL.index("**`table-evidence.json` 先看导航，不读整份。**"), "还在“三条路怎么选”这一节里、路径 B 的做法以前")
        for said in ("不以第一条决定终止", "`no_view_registration` 写在前面、后面跟着 `table_columns_unknown`", ROOT_CAUSE_SENTENCE,
                     "可先按 B 查阅原图与 `table-evidence.json`，只有存在可核验的候选解释才在新目录重跑 A", "未配准不是允许 C 的条件",
                     "若仍未配准、解释没核住（`verified`）或另有没解决的硬阻断，就保持阻塞、不交出模型", "保留失败的回执",
                     "“没有交出模型（阻塞）时也写交付说明”", "[算法选择指南](references/tool-selection.md)"):
            self.assertIn(said, p)

    def test_the_places_both_texts_point_to_are_in_the_manual_and_say_the_same(self):
        self.assertIn("\n## 自动读图失败时：自己恢复的七步\n", MANUAL)
        self.assertIn("\n## 交付以前：按用途定级\n", MANUAL)
        step1 = [l for l in MANUAL.split("\n") if l.startswith("1. **拿到具体的失败原因和中间结果。**")]
        self.assertEqual(len(step1), 1)
        for said in ("先处理被指成根因的那一条", "`no_view_registration` 和 `table_columns_unknown` 一起来", "`table_columns_unknown`，走 B", "别拿 C 去绕开还在的那一条"):
            self.assertIn(said, step1[0])
        notes = [l for l in MANUAL.split("\n") if l.startswith("- 没有交出模型（阻塞）时也写交付说明：")]
        self.assertEqual(len(notes), 1)
        self.assertIn("delivery_note.py", notes[0])


class TheToolBehindTheTexts(unittest.TestCase):
    """仓库里的小合成图：表头全部换成没见过的写法（和 test_skill_path_b_navigation 用的是同一张），三个视图因此对不上型值表。"""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="two-codes-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        src, _ = build(TINY, {}, out=cls.root / "gen", name="tiny")
        cls.odd = cls.root / "odd.dxf"
        cls.renamed = retitle_texts(src, cls.odd, dict(zip(HEADERS, GIBBERISH)))
        cls.first = cls.root / "first"
        cls.code, _, cls.rec = run_cli(cls.odd, cls.first)

    def keys(self, rec):
        return [b.split(":")[0] for b in rec["blocked"]]

    def test_the_first_run_blocks_with_the_two_in_this_order_and_this_sentence(self):
        self.assertGreater(self.renamed, 0)
        self.assertEqual((self.code, self.rec["status"]), (4, "blocked"))
        self.assertEqual(self.keys(self.rec), ["no_view_registration", "table_columns_unknown"], "第一条照表是“都做不了”，根因写在第二条")
        self.assertIn(ROOT_CAUSE_SENTENCE, self.rec["blocked"][1])
        self.assertIn("--table-interpretation", self.rec["blocked"][1])
        self.assertTrue((self.first / "table-evidence.json").is_file(), "按 B 查的证据在运行目录里")
        self.assertFalse((self.first / "hull.glb").exists(), "不出模型")

    def test_b_with_a_verified_interpretation_recovers_in_a_new_directory(self):
        before = {p.name: p.read_bytes() for p in self.first.iterdir() if p.is_file()}
        given = self.root / "given.json"
        given.write_text(json.dumps(spec(), ensure_ascii=False), encoding="utf-8")
        code, _, rec = run_cli(self.odd, self.root / "b", ["--table-interpretation", str(given)])
        self.assertIn(code, (0, 10), rec.get("blocked"))
        self.assertEqual(rec["table_interpretation_check"]["status"], "verified")
        self.assertTrue((self.root / "b" / "hull.glb").is_file())
        self.assertEqual({p.name: p.read_bytes() for p in self.first.iterdir() if p.is_file()}, before, "首次失败的目录原样还在")

    def test_the_fallback_path_still_blocks_on_the_same_drawing(self):
        out = self.root / "c"
        p = subprocess.run([sys.executable, str(SKILL / "scripts" / "fallback.py"), str(self.odd), "--out", str(out)], capture_output=True, text=True,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(p.returncode, 4, p.stderr[-300:])
        rec = json.loads((out / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual((rec["status"], self.keys(rec)), ("blocked", ["no_view_registration", "table_columns_unknown"]), "未配准不是允许 C 的条件：备用路径一样阻塞")
        self.assertFalse((out / "hull.glb").exists())


if __name__ == "__main__":
    unittest.main()
