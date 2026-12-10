"""图上标的几个长度定义不同（船长、两柱间长、垂线间长是站线格的总长；总长、最大船长各是各的定义）。

本路径只拿“船长”“两柱间长”“垂线间长”和站线格的总长对一对，当定比例的单位证据；“总长”“最大船长”读出来记在 identification.json 的“图上文字”里，
不拿来定比例，也不拿任何一个标注的长度去改模型的尺度（几个定义未决时由人向图纸方问清，不改比例去凑）。
只用现场生成的合成船型：在图上另写两组“总长:”“最大船长:”，数值故意和站线格的总长对不上。"""
import sys
import tempfile
import unittest
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lines_plan as cli                                                             # noqa: E402
from synth_lines_plan import build                                                   # noqa: E402
from test_lines_plan_synth import TINY                                               # noqa: E402
from linesplan import hull as H                                                      # noqa: E402
from linesplan.dxfio import Drawing                                                  # noqa: E402
from linesplan.lines import analyze, provisional_units, unit_evidence                # noqa: E402
from linesplan.table import find_tables, parse_offset_table                          # noqa: E402

BOGUS = {"总长": 999.0, "最大船长": 888.0}            # 故意写得比站线格的总长（TINY 是 8 米）大得多


def add_length_labels(src, dest, labels):
    """在图的右边空处另写几组“项目:”“数值m”。字高取图上数字文字的字高。"""
    d = Drawing(src)
    h = sorted(t.h for t in d.texts)[len(d.texts) // 2]
    x0 = max(t.x for t in d.texts) + 20 * h
    y0 = max(t.y for t in d.texts)
    doc = ezdxf.readfile(str(src))
    for k, (name, v) in enumerate(labels.items()):
        y = y0 - k * 1.2 * h
        doc.modelspace().add_text(f"{name}:", dxfattribs={"height": h}).set_placement((x0, y), align=TextEntityAlignment.LEFT)
        doc.modelspace().add_text(f"{v:g}m", dxfattribs={"height": h}).set_placement((x0 + 5.5 * h, y), align=TextEntityAlignment.LEFT)
    doc.saveas(str(dest))
    return dest


class LengthLabelsDoNotSetTheScale(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        out = Path(cls.temp.name)
        cls.src, _ = build(TINY, None, out=out / "plain")
        cls.src2 = add_length_labels(cls.src, out / "labelled.dxf", BOGUS)

    @staticmethod
    def read(src):
        d = Drawing(src)
        ot = parse_offset_table(find_tables(d)[0])
        lp = analyze(ot, d, snap=provisional_units(d, ot))
        return d, ot, lp, unit_evidence(d, lp)

    def model(self, src):
        d, ot, lp, ue = self.read(src)
        return H.Model(lp, d, ue["units_per_m"], dict(cli.DEFAULT_OPTS, ring_n=24)), ue

    def test_labels_are_read_and_recorded(self):
        M, _ = self.model(self.src2)
        for name, v in BOGUS.items():
            self.assertEqual(M.pairs.get(name), (v, "m"))

    def test_overall_lengths_are_not_unit_evidence(self):
        _, ue1 = self.model(self.src)
        _, ue2 = self.model(self.src2)
        self.assertAlmostEqual(ue2["units_per_m"], ue1["units_per_m"], delta=1e-6 * ue1["units_per_m"])
        self.assertEqual(ue2["agree"], ue1["agree"])
        sources = [e["source"] for e in ue2["evidence"] if e.get("units_per_m")]
        self.assertTrue(any(s.startswith("图上文字“船长”") for s in sources), sources)          # 船长还是对站线格总长的
        self.assertFalse([s for s in sources if s.startswith("图上文字“总长”") or s.startswith("图上文字“最大船长”")], sources)

    def test_model_length_follows_the_drawing_not_the_label(self):
        a = H.build(self.model(self.src)[0], dx=0.1)["mesh"]
        b = H.build(self.model(self.src2)[0], dx=0.1)["mesh"]
        self.assertAlmostEqual(float(b.extents[0]), float(a.extents[0]), delta=1e-9)
        self.assertLess(float(b.extents[0]), 100.0)                                               # 不是标着的 999 米


if __name__ == "__main__":
    unittest.main()
