"""候选解释接口在正常尺寸的合成图上（T26）：21 个站、8 条水线的船型，把型值表里的表头文字全换成没见过的写法，
图正着画、转过 90 度、斜着画、表转置着画、表不画格线——自动读法出不了原表的模型；照 table-evidence.json 里的模板填对候选解释，
出的 hull.glb 和原表逐字节相同，核验记录是 verified。

“智能体读懂了表头”在这里用原表自动读出的含义做替身：候选解释全部从外部经接口给进去，流程里不含任何船型、尺寸或表头关键词
（这些合成图的表头本来就不是关键词表里的写法）。只用合成船型（随意取的圆整数），不读任何真实图纸。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import ezdxf

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
import lines_plan as cli                                              # noqa: E402
from synth_lines_plan import CASES, build                             # noqa: E402
from linesplan.dxfio import Drawing                                   # noqa: E402
from linesplan.table import _sensible, find_tables, parse_offset_table, read_offset_table, transposed   # noqa: E402
from test_table_interpretation import run_cli                         # noqa: E402

FAST = []                                     # 缺省的圈数：圈数少了网格粗，正确的解释也会到不了交付门槛（核验如实判它没核住）
STYLES = dict(plain={}, rot90=dict(rot=90), tilt37=dict(rot=37), transposed=dict(table_transposed=True), borderless=dict(table_lines=False), words={})
OTHER_WORDS = {"BL": "底宽", "主甲板边线": "舷宽", "船底": "龙骨", "甲板边线": "舷高", "半宽值": "宽", "高度值": "高"}


def other_words(s):
    """意思还在、说法换了的说法（T27 真实宿主实证用的那一张）：人读得懂，工具的词表里没有（认出了就把这一组换掉——考的是词表外的说法）。"""
    s = s.strip()
    if s in OTHER_WORDS:
        return OTHER_WORDS[s]
    return "水位" + s[:-2] if s.endswith("WL") else "纵线" + s[:-1] if s.endswith("剖") else None


def original_table(src):
    """原表（工具自动读出的那一张、那个方向）和它读出的含义。"""
    for t in find_tables(Drawing(src))[:4]:
        for cand in ([t] if t.borderless else [t, transposed(t)]):
            ot = parse_offset_table(cand)
            if _sensible(ot):
                return cand, ot
    raise AssertionError("原表自动读不出来，测试的前提不成立")


def scramble_headers(src, dst, table, ot, reword=None):
    """只把表头那一块格子的文字换成生词（位置精确到格子，图上别处同名的标注不动）。不给 reword 时换成 H01、H02…；给了就按它换。"""
    cells = sorted(k for k in table.texts if k[0] in ot.header_rows)
    spots = [(tx.x, tx.y, f"H{i + 1:02d}" if reword is None else reword(tx.text)) for i, k in enumerate(cells) for tx in table.texts[k]]
    spots = [spot for spot in spots if spot[2]]
    doc = ezdxf.readfile(src)
    n = 0
    for e in doc.modelspace():
        if e.dxftype() != "TEXT":
            continue
        p = e.dxf.insert
        for x, y, new in spots:
            if abs(p[0] - x) <= 0.05 and abs(p[1] - y) <= 0.05:
                e.dxf.text, n = new, n + 1
                break
    doc.saveas(dst)
    return n


class FullSizeDrawings(unittest.TestCase):
    def recover(self, style, reword=None):
        src, _ = build(CASES["boxy"], STYLES[style], out=self.root / f"gen-{style}", name="boxy")
        code, line, base = run_cli(src, self.root / f"base-{style}", FAST)
        self.assertIn(base["status"], ("partial", "complete"), base.get("blocked"))
        want = (self.root / f"base-{style}" / "hull.glb").read_bytes()
        table, ot = original_table(src)
        odd = self.root / f"odd-{style}.dxf"
        self.assertGreaterEqual(scramble_headers(src, odd, table, ot, reword), 10)
        code, line, auto = run_cli(odd, self.root / f"auto-{style}", FAST)                # 自动读法：出不了原表的模型
        hull = self.root / f"auto-{style}" / "hull.glb"
        self.assertTrue(auto["status"] == "blocked" or not hull.is_file() or hull.read_bytes() != want, style)
        said = [b.split(":")[0] for b in auto.get("blocked") or []] + [w.split(":")[0] for w in auto.get("weak") or []]
        self.assertIn("table_columns_unknown", said, (style, said))                     # 回执点明根因：有数字的含义没定下来
        self.assertTrue((self.root / f"auto-{style}" / "table-evidence.json").is_file(), style)   # 中间识别结果自动交回
        code, line, rec = run_cli(odd, self.root / f"evidence-{style}", ["--table-evidence-only"])     # 中间识别结果 + 模板
        self.assertEqual((code, rec["status"]), (4, "blocked"), line)
        entries = json.loads((self.root / f"evidence-{style}" / "table-evidence.json").read_text(encoding="utf-8"))
        entry = next(e for e in entries if e["转置"] == bool(table.transposed))
        template = entry["候选解释模板"]
        self.assertEqual(template.get("transposed", False), bool(table.transposed))
        self.assertEqual(set(template["columns"]), {str(c.index + 1) for c in ot.columns if c.role != "station"})     # 模板的列覆盖除站号列以外的全部列
        agent = dict(template)                                                            # “智能体读懂了表头”：逐列说出含义
        agent["columns"] = {k: cli._role_word(ot.columns[int(k) - 1]) for k in template["columns"]}
        code, line, rec = run_cli(odd, self.root / f"given-{style}", FAST + ["--table-interpretation", json.dumps(agent)])
        self.assertIn(rec["status"], ("partial", "complete"), (style, rec.get("blocked")))
        self.assertEqual(rec["table_interpretation_check"]["status"], "verified",
                         (style, json.dumps(rec["table_interpretation_check"]["checks"], ensure_ascii=False)))
        self.assertEqual([w.split(":")[0] for w in rec["weak"]], [w.split(":")[0] for w in base["weak"]], style)
        self.assertEqual((self.root / f"given-{style}" / "hull.glb").read_bytes(), want, style)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_plain(self):
        self.recover("plain")

    def test_rotated_90(self):
        self.recover("rot90")

    def test_tilted_37(self):
        self.recover("tilt37")

    def test_transposed_table(self):
        self.recover("transposed")

    def test_borderless_table(self):
        self.recover("borderless")

    def test_headers_in_words_a_person_understands_but_the_tool_does_not(self):
        """表头换成意思还在的说法：自动读法读不出，回执点明根因并交回中间识别结果；填对候选解释后模型和原表逐字节相同。"""
        self.recover("words", reword=other_words)

    def test_a_wrong_waterline_height_is_not_verified(self):
        """含义给错但套得上表（一条水线说高 1.5 倍）：模型出得来，核验判它没核住，带着没过的数字。"""
        src, _ = build(CASES["boxy"], {}, out=self.root / "gen-wl", name="boxy")
        code, line, base = run_cli(src, self.root / "base-wl")
        self.assertIn(base["status"], ("partial", "complete"), base.get("blocked"))
        table, ot = original_table(src)
        spec = dict(schema="offset-interpretation/1", table=1, station_column=ot.station_col + 1,
                    columns={str(c.index + 1): cli._role_word(c) for c in ot.columns if c.role != "station"})
        col = next(int(k) for k, v in spec["columns"].items() if v == "wl 1500")
        wrong = dict(spec, columns=dict(spec["columns"], **{str(col): "wl 2250"}))
        code, line, rec = run_cli(src, self.root / "wrong-wl", ["--table-interpretation", json.dumps(wrong)])
        self.assertIn(rec["status"], ("partial", "complete"), rec.get("blocked"))
        self.assertEqual(rec["table_interpretation_check"]["status"], "not_verified")
        self.assertIn("table_interpretation_unverified", [w.split(":")[0] for w in rec["weak"]])
        self.assertNotEqual((self.root / "wrong-wl" / "hull.glb").read_bytes(), (self.root / "base-wl" / "hull.glb").read_bytes())


if __name__ == "__main__":
    unittest.main()
