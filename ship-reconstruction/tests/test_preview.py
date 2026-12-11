"""图纸预览（scripts/preview.py）：把合成型线图画成 PNG，给智能体和人看图用。
不依赖绘图库；同一张图、同一个窗口两次画出来逐字节一样；--window 放大看表格时字都画得出来、每个像素合的图纸单位变小；
中文画成蓝框加编号，内容列在 preview.json 的 texts 里；图读不了如实阻塞；输出目录必须是新的、在输入目录以外。只用合成图。"""
import contextlib
import io
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
import preview                                                   # noqa: E402
from synth_lines_plan import Form, build                         # noqa: E402


def ihdr(png):
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and png[12:16] == b"IHDR"
    return struct.unpack(">II", png[16:24])                      # 宽、高


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        tiny = Form(name="tiny", L=8.0, B=2.4, D=1.0, n=4, stations=[0, 1, 2, 3, 4], wls=[0.3, 0.6, 0.9], buttocks=[0.5, 1.0],
                    aft_body=1.0, fore_body=3.0, bow_overhang=0.4, bilge=0.15, camber=0.03, sheer_aft=0.02, sheer_fwd=0.04, drafts={"A": 0.5})
        cls.src, _ = build(tiny, {}, out=cls.root / "gen", name="tiny")

    def run_preview(self, name, *args):
        out = self.root / name
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = preview.main([str(self.src), "--out", str(out), *map(str, args)])
        return code, json.loads(buf.getvalue()), out

    def usage_error(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as cm:
            preview.main([str(self.src), *map(str, args)])
        return cm.exception.code

    def test_a_png_and_its_record_are_written(self):
        code, line, out = self.run_preview("full", "--width", "1200")
        self.assertEqual((code, line["status"], line["exit"]), (0, "complete", 0))
        png, rec = (out / "preview.png").read_bytes(), json.loads((out / "preview.json").read_text(encoding="utf-8"))
        self.assertEqual(ihdr(png), (rec["image"]["width"], rec["image"]["height"]))
        self.assertEqual((rec["schema"], rec["status"], rec["engineering_approved"]), ("drawing-preview/1", "complete", False))
        self.assertEqual(rec["drawing"]["file"], self.src.name)
        self.assertGreater(rec["image"]["segments"], 100)
        self.assertGreater(rec["image"]["texts_total"], 40)
        self.assertEqual(len(rec["image"]["texts"]), rec["image"]["texts_listed"])
        self.assertIn("不是成果", rec["note"])

    def test_two_runs_are_byte_identical(self):
        self.run_preview("a", "--width", "800")
        self.run_preview("b", "--width", "800")
        for name in ("preview.png", "preview.json"):
            self.assertEqual((self.root / "a" / name).read_bytes(), (self.root / "b" / name).read_bytes(), name)

    def test_a_window_zooms_in_and_draws_the_small_texts(self):
        """照 table-evidence.json 里表格的图纸坐标范围放大：字都画得出来，表头的英文写法和站号在图上、中文表头是蓝框。"""
        code, _, full = self.run_preview("whole", "--width", "1200")
        import lines_plan as cli
        from linesplan.dxfio import Drawing
        from linesplan.table import find_tables
        x0, y0, x1, y1 = cli.table_evidence_of(find_tables(Drawing(self.src))[0])["图纸坐标范围"]
        w, h = x1 - x0, y1 - y0
        code, line, zoom = self.run_preview("zoom", "--width", "1200", "--window", x0 - 0.2 * w, y0 - 0.1 * h, x1 + 0.2 * w, y1 + 0.3 * h)
        self.assertEqual(code, 0)
        a, b = (json.loads((d / "preview.json").read_text(encoding="utf-8"))["image"] for d in (full, zoom))
        self.assertLess(b["units_per_px"], a["units_per_px"])
        self.assertEqual(b["texts_too_small"], 0)                                       # 放大以后字都画得出来
        shown = [t["text"] for t in b["texts"] if t["drawn"] == "ascii"]
        self.assertTrue({"BL", "300WL", "600WL", "900WL", "0", "1", "2", "3", "4"} <= set(shown), shown)
        self.assertTrue(all(x0 <= t["px"][0] and t["px"][0] <= b["width"] for t in b["texts"]))
        kinds = {t["drawn"] for t in b["texts"]}
        self.assertTrue(kinds <= {"ascii", "box"} and "ascii" in kinds, kinds)
        self.assertTrue(any(t["drawn"] == "box" and len(t["box_px"]) == 4 for t in b["texts"]))

    def test_a_drawing_that_cannot_be_read_is_blocked(self):
        bad = self.root / "bad" / "bad.dxf"
        bad.parent.mkdir()
        bad.write_text("这不是图纸", encoding="utf-8")
        out = self.root / "bad-out"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = preview.main([str(bad), "--out", str(out)])
        self.assertEqual((code, json.loads(buf.getvalue())["status"]), (4, "blocked"))
        self.assertEqual(json.loads((out / "preview.json").read_text(encoding="utf-8"))["status"], "blocked")
        self.assertFalse((out / "preview.png").exists())

    def test_usage_errors_leave_nothing_behind(self):
        self.assertEqual(self.usage_error("--out", self.root / "u1", "--width", "10"), 2)
        self.assertEqual(self.usage_error("--out", self.root / "u2", "--window", "1", "1", "0", "5"), 2)
        self.assertEqual(self.usage_error("--out", self.root / "gen" / "inside"), 2)        # 输出目录不能在输入目录里
        self.run_preview("u3")
        self.assertEqual(self.usage_error("--out", self.root / "u3"), 2)                   # 输出目录必须是新的
        self.assertFalse((self.root / "u1").exists() or (self.root / "u2").exists() or (self.root / "gen" / "inside").exists())

    def test_the_bitmap_font_covers_what_the_tables_use(self):
        cv = preview.Canvas(60, 12, (0.0, 0.0, 60.0, 12.0))
        cv.text("500WL", 0, 0)
        on = int((cv.img[:, : 6 * 5 - 1] != preview.PAPER).any(axis=2).sum())
        self.assertGreater(on, 40)                                                        # 画上了点
        cv.text("汉字", 0, 0)                                                              # 字库里没有的字符不报错，画成空
        self.assertTrue(all(ch in preview.FONT for ch in "0123456789BLWLAZ." ))


if __name__ == "__main__":
    unittest.main()
