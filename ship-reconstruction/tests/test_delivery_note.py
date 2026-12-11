"""交付说明（FB-12）：给评审人先看的一页。它只把回执和定级结果读回来重述——结论和定级一致，数字能拿指纹回查，读不到的写明；不下新的结论。
夹具是自检在一套很小的合成图上留下的输出（只用现场生成的合成图）。"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import grade_by_use as G                                              # noqa: E402

FULL = (("--route", "route"), ("--hull", "hull"), ("--read", "read"), ("--assembly", "assembly"), ("--grade", "grade"), ("--run", "result"))
SECTIONS = ("## 结论：定到哪一级", "## 出了什么", "## 依据是什么", "## 哪里弱", "## 哪里要人看", "## 不能用来做什么")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class DeliveryNoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.work = cls.root / "selftest"
        p = subprocess.run([sys.executable, str(SKILL / "entrypoint.py"), "selftest", "--out", str(cls.work)], capture_output=True, text=True)
        assert p.returncode == 0, p.stdout[-500:] + p.stderr[-500:]

    def note(self, name, *args):
        out = self.root / name
        p = subprocess.run([sys.executable, str(SKILL / "scripts" / "delivery_note.py"), "--out", str(out), *map(str, args)], capture_output=True, text=True)
        return p, out

    def full(self):
        return [x for pair in FULL for x in (pair[0], self.work / pair[1])]

    def page(self, name="note"):
        return (self.root / name / "交付说明.md").read_text(encoding="utf-8")

    def test_the_page_agrees_with_the_grading_and_names_every_file_it_read(self):
        p, out = self.note("note", *self.full())
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(json.loads(p.stdout)["status"], "complete")
        self.assertEqual(sorted(x.name for x in out.iterdir()), ["SHA256SUMS", "交付说明.md", "说明依据.json"])
        page = self.page()
        grading = json.loads((self.work / "grade" / "grading.json").read_text(encoding="utf-8"))
        self.assertIn(f"**这套成果定到：{grading['level_name']}。**", page)
        for heading in SECTIONS:
            self.assertIn(heading, page)
        self.assertNotIn(str(self.root), page)                           # 说明里不带本机路径
        basis = json.loads((out / "说明依据.json").read_text(encoding="utf-8"))
        self.assertIs(basis["engineering_approved"], False)
        self.assertEqual(len(basis["files"]), 7)
        for row in basis["files"]:
            self.assertEqual(len(row["sha256"]), 64, row)
        self.assertEqual({r["file"]: r["sha256"] for r in basis["files"]}["grading.json"], sha(self.work / "grade" / "grading.json"))
        self.assertEqual({r["role"] for r in basis["files"]}, {"分流", "船壳", "读布置图", "装配", "定级", "原证据链"})
        for line in (out / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ", 1)
            self.assertEqual(sha(out / name), digest)

    def test_the_numbers_are_the_ones_in_the_receipts(self):
        self.note("numbers", *self.full())
        page = self.page("numbers")
        hull = json.loads((self.work / "hull" / "receipt.json").read_text(encoding="utf-8"))
        asm = json.loads((self.work / "assembly" / "receipt.json").read_text(encoding="utf-8"))
        grading = json.loads((self.work / "grade" / "grading.json").read_text(encoding="utf-8"))
        self.assertIn(hull["asset"]["sha256"][:12], page)
        self.assertIn(asm["asset"]["sha256"][:12], page)
        self.assertIn(f"装配用的船壳就是这一个", page)
        for cls in ("scientific", "structure"):
            for item in grading["classes"][cls]:
                if not item["passed"]:
                    self.assertIn(G.ITEM_NAME[item["name"]], page)
            self.assertIn(f"{G.CLASS_NAME[cls]}**", page)
        self.assertIn("整条是假设的 2 个", page)                           # 自检的两个构件都是纯假设的
        for component in ("DECK_SELFTEST", "BH_SELFTEST"):
            self.assertIn(component, page)
        self.assertIn("视觉展示（研究模型）", page)                        # 自检的小船只到视觉展示
        self.assertNotIn('{"count"', page)                                # T09（F-1）：带清单的实测值写成人话
        self.assertNotIn('{"ok"', page)
        self.assertNotIn('{"线数"', page)

    def test_two_runs_write_the_same_page(self):
        self.note("a", *self.full())
        self.note("b", *self.full())
        for name in ("交付说明.md", "说明依据.json", "SHA256SUMS"):
            self.assertEqual((self.root / "a" / name).read_bytes(), (self.root / "b" / name).read_bytes(), name)

    def test_without_a_grading_directory_it_refuses_to_claim_a_level(self):
        p, _ = self.note("nograde", "--hull", self.work / "hull")
        self.assertEqual(p.returncode, 0, p.stderr)
        page = self.page("nograde")
        self.assertIn("这一页不说能交付到哪一级", page)
        self.assertNotIn("这套成果定到", page)
        self.assertIn("没有定级结果，哪一级都不能说", page)
        self.assertIn("weak_registration", page)                          # 回执里的弱项照列

    def test_grading_the_hull_alone_says_the_structure_class_was_not_evaluated(self):
        """只给船壳定级（没有装配）：结构功能在定级结果里是“没评”。这一页要写得出来，写的也是没评——不是没过，更不是都过了。"""
        grade = self.root / "grade-hull-only"
        p = subprocess.run([sys.executable, str(SKILL / "entrypoint.py"), "grade", "--hull", str(self.work / "hull"), "--out", str(grade)], capture_output=True, text=True)
        assert p.returncode == 10, p.stdout[-500:] + p.stderr[-500:]
        grading = json.loads((grade / "grading.json").read_text(encoding="utf-8"))
        self.assertIsNone(grading["classes"]["structure"])
        p, out = self.note("hull-only", "--hull", self.work / "hull", "--grade", grade)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        page = self.page("hull-only")
        self.assertIn(f"**这套成果定到：{grading['level_name']}。**", page)
        self.assertIn("结构功能没评（没有给装配的运行目录）", page)
        for said in ("结构功能的门禁项都过了", "结构功能没过。", "**结构功能**：门禁项全过", "**结构功能**：0 项没过"):
            self.assertNotIn(said, page)
        self.assertIn(f"**{G.CLASS_NAME['scientific']}**", page)            # 评了的那两类照常列没过的项
        self.assertIn(f"**{G.CLASS_NAME['display']}**：门禁项全过", page)
        self.assertNotIn("| 装配 |", page)
        self.assertNotIn("整条是假设", page)
        basis = json.loads((out / "说明依据.json").read_text(encoding="utf-8"))
        self.assertEqual({r["role"] for r in basis["files"]}, {"船壳", "定级"})

    def test_a_hull_run_that_produced_no_model_is_said_so(self):
        """阻塞的整船路径：回执在、模型没有。这一页写“没有交出模型”和原因，不写成出了模型。"""
        hull = self.root / "hull-no-model"
        hull.mkdir()
        rec = json.loads((self.work / "hull" / "receipt.json").read_text(encoding="utf-8"))
        rec.update(status="blocked", asset=None, blocked=["scale_conflict: 图上没有带单位的文字。"], weak=[])
        (hull / "receipt.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        p, _ = self.note("no-model", "--hull", hull)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        page = self.page("no-model")
        self.assertIn("| 船壳 | 没有交出模型 | blocked | — | — |", page)
        self.assertIn("scale_conflict: 图上没有带单位的文字。", page)
        self.assertNotIn("hull.glb", page)
        self.assertNotIn("坐标：契约", page)

    def test_only_the_original_chain(self):
        p, _ = self.note("chain", "--run", self.work / "result")
        self.assertEqual(p.returncode, 0, p.stderr)
        page = self.page("chain")
        self.assertIn("| 原证据链 | s6/demo-hull.glb |", page)
        self.assertIn("审批指纹", page)
        self.assertNotIn("| 船壳 |", page)

    def test_a_missing_file_blocks_and_says_which(self):
        empty = self.root / "empty"
        empty.mkdir()
        p, out = self.note("blocked", "--hull", empty)
        self.assertEqual(p.returncode, 4)
        self.assertIn("receipt.json", json.loads(p.stdout)["reason"])
        self.assertFalse(out.exists())

    def test_the_grading_must_refer_to_exactly_these_files(self):
        """T28（Issue #108）：定级结果和交付的文件要是一套。换了质量报告，就不写这份说明（退出码 4）。"""
        good, _ = self.note("same", "--hull", self.work / "hull", "--grade", self.work / "grade")
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertIn("定级结果记的证据指纹逐份对过", self.page("same"))
        basis = json.loads((self.root / "same" / "说明依据.json").read_text(encoding="utf-8"))
        self.assertIs(basis["identity"]["checked"], True)
        self.assertIn("hull.glb", {r["file"] for r in basis["identity"]["files"]})
        other = self.root / "hull-swapped"
        shutil.copytree(self.work / "hull", other)
        (other / "quality.json").write_text((self.work / "hull" / "quality.json").read_text(encoding="utf-8").replace("0.", "1."), encoding="utf-8")
        p, out = self.note("swapped", "--hull", other, "--grade", self.work / "grade")
        self.assertEqual(p.returncode, 4)
        self.assertIn("quality.json", json.loads(p.stdout)["reason"])
        self.assertFalse(out.exists())

    def test_nothing_given_or_an_existing_output_directory_is_a_usage_error(self):
        p, _ = self.note("nothing")
        self.assertEqual(p.returncode, 2)
        p, _ = self.note("selftest", "--hull", self.work / "hull")
        self.assertEqual(p.returncode, 2)

    def test_long_lists_name_the_file_that_has_them_all(self):
        many = self.root / "many"
        (many / "hull").mkdir(parents=True)
        receipt = json.loads((self.work / "hull" / "receipt.json").read_text(encoding="utf-8"))
        receipt["weak"] = [f"weak_{i}: 第 {i} 条写明的弱项" for i in range(10)]
        (many / "hull" / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
        self.note("manyout", "--hull", many / "hull")
        page = self.page("manyout")
        self.assertIn("船壳的弱项（10 条，全文见 船壳回执 `receipt.json` 的 `weak`）", page)
        self.assertIn("……其余 2 条见", page)
        self.assertNotIn("weak_9", page)
        self.assertIn("weak_7", page)


if __name__ == "__main__":
    unittest.main()
