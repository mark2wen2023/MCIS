"""交付手册里的命令（T38，Issue #107 评论 7650806792、7651250149、7651758840、7653670877、7653925739、7654435798）。

独立验收在真实宿主的交付里碰到三件事：成果被铺平、总清单写成绝对路径，分级清单里的路径对不上；重试成功以后成功件在 hull2/，
按目录名核对会撞到首次失败的 hull/；核对的几步没有用 && 连着，前一步失败被后一步的成功盖住。
说明里现在给了交付根怎么摆、从交付根怎么核（packaging/offline-install-guide.md 和 references/use-classes.md 里是同一份命令）。
这里守的是：说明里的命令原样拿出来，在真跑出来的合成交付上能过；指错目录、改过一个字节、缺文件时不过；
分级没过而说明过了时整个脚本不过；定级清单里有装配或读图的行时那条单船壳的命令不用；总清单的覆盖范围能核；
名单外的宿主登记器确实不收，cmp 的退出码和说明写的一样。只用合成图。"""
import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
sys.path.insert(0, str(SKILL / "packaging"))
sys.path.insert(0, str(SKILL / "tests"))
import grade_by_use                                                              # noqa: E402
import delivery_note                                                             # noqa: E402
import register_agent                                                            # noqa: E402
from synth_lines_plan import build                                               # noqa: E402
from test_table_interpretation import GIBBERISH, HEADERS, TINY, retitle_texts, run_cli, spec   # noqa: E402

GUIDE = (SKILL / "packaging/offline-install-guide.md").read_text(encoding="utf-8")
USE = (SKILL / "references/use-classes.md").read_text(encoding="utf-8")


def blocks(text):
    """一份说明里的代码块（去掉围栏和行首缩进），按出现顺序。"""
    out, cur, fence = [], [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            if fence:
                out.append("\n".join(cur))
                cur = []
            fence = not fence
            continue
        if fence:
            cur.append(line.strip())
    return out


def one(text, first_line=None, contains=None):
    hit = [b for b in blocks(text) if (first_line is None or b.startswith(first_line)) and (contains is None or contains in b)]
    assert len(hit) == 1, (first_line, contains, len(hit))
    return hit[0]


def documented():
    """说明里的四条命令；两处说明里的要一模一样。"""
    out = {}
    for name, kw in (("generate", dict(contains="xargs -0 shasum -a 256 > SHA256SUMS")),
                     ("check", dict(first_line='set -o pipefail\nawk \'{if ($2=="grading.json"')),
                     ("retry", dict(first_line="set -o pipefail\nHULL=hull2 awk '{p=substr($0,67)")),
                     ("cover", dict(contains="总清单覆盖齐全"))):
        g, u = one(GUIDE, **kw), one(USE, **kw)
        assert g == u, name
        out[name] = g
    return out


class DeliveryHandbookCommands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="handbook-"))
        cls.addClassCleanup(shutil.rmtree, cls.root, ignore_errors=True)
        cls.cmd = documented()
        work = cls.root / "runs"
        src, _ = build(TINY, {}, out=cls.root / "gen", name="tiny")
        run_cli(src, work / "hull")                                              # 一次成功的船壳运行
        # 重试的情形：表头认不出，第一次阻塞；带候选解释换目录重跑，核住了
        odd = cls.root / "odd.dxf"
        assert retitle_texts(src, odd, dict(zip(HEADERS, GIBBERISH))) > 0
        code, _, rec = run_cli(odd, work / "hull-failed")
        assert code == 4 and "table_columns_unknown" in [b.split(":")[0] for b in rec["blocked"]]
        code, _, rec = run_cli(odd, work / "hull-retried", ["--table-interpretation", json.dumps(spec())])
        assert code == 10 and rec["table_interpretation_check"]["status"] == "verified", rec.get("blocked")
        for tag, hull in (("plain", "hull"), ("retry", "hull-retried")):
            with contextlib.redirect_stdout(io.StringIO()):
                grade_by_use.main(["--hull", str(work / hull), "--out", str(work / f"grade-{tag}")])
                delivery_note.main(["--out", str(work / f"note-{tag}"), "--grade", str(work / f"grade-{tag}"), "--hull", str(work / hull)])
        cls.work = work

    def delivery(self, name, folders):
        """照说明摆一个交付根：各次运行的目录原样放进去。"""
        root = self.root / name
        for folder, source in folders.items():
            shutil.copytree(self.work / source, root / folder)
        return root

    def sh(self, script, cwd):
        p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, cwd=str(cwd))
        return p.returncode, p.stdout + p.stderr

    def generate(self, root):
        """说明里的第一条命令带着“cd <交付根>”这一行（人照着换路径）；这里直接在交付根里跑其余的行。"""
        script = "\n".join(l for l in self.cmd["generate"].split("\n") if not l.startswith("cd <交付根>"))
        return self.sh(script, root)

    def retry_command(self, hull):
        assert "HULL=hull2 " in self.cmd["retry"]
        return self.cmd["retry"].replace("HULL=hull2 ", f"HULL={hull} ", 1)

    def test_the_commands_are_the_same_in_both_documents_and_say_what_must_not_be_skipped(self):
        for name in ("retry", "check"):
            self.assertEqual(len(re.findall(r"(?m)^\s*&&", self.cmd[name])), 2, "三步用 && 连着")
            self.assertIn("set -o pipefail", self.cmd[name])
        self.assertTrue(self.cmd["generate"].startswith("cd <交付根>"))
        for said in ("只有退出 0 才算入口相同", "原生加载和端到端交付是两回事", "只适用于**只有船壳**的交付", "不按目录名猜", "原样留在交付里", "不写绝对路径"):
            self.assertIn(said, GUIDE)
        self.assertIn("交付目录怎么摆、怎么核", (SKILL / "SKILL.md").read_text(encoding="utf-8"))

    def test_a_delivery_whose_directory_is_the_role_passes(self):
        root = self.delivery("plain", {"hull": "hull", "grade": "grade-plain", "note": "note-plain"})
        self.assertEqual(self.generate(root)[0], 0)
        self.assertEqual(self.sh(self.cmd["check"], root)[0], 0)
        code, out = self.sh(self.cmd["cover"], root)
        self.assertEqual((code, out.strip()), (0, "总清单覆盖齐全"))
        self.assertEqual(self.sh(self.retry_command("hull"), root)[0], 0, "角色目录就是 hull 时两条命令一样")

    def test_a_retried_delivery_passes_only_with_the_directory_that_was_actually_graded(self):
        root = self.delivery("retry", {"hull": "hull-failed", "hull2": "hull-retried", "grade": "grade-retry", "note": "note-retry"})
        self.assertEqual(self.generate(root)[0], 0)
        self.assertEqual(self.sh(self.retry_command("hull2"), root)[0], 0, "按实际用于定级的目录")
        self.assertNotEqual(self.sh(self.retry_command("hull"), root)[0], 0, "指到首次失败的那个目录")
        self.assertNotEqual(self.sh(self.cmd["check"], root)[0], 0, "按目录名核对会撞到首次失败的 hull/")
        self.assertEqual((root / "hull" / "receipt.json").is_file() and not (root / "hull" / "hull.glb").exists(), True, "首次失败的目录原样留着")

    def test_a_flat_delivery_passes_with_HULL_dot(self):
        root = self.delivery("flat", {"grade": "grade-plain", "note": "note-plain"})
        for f in (self.work / "hull").iterdir():
            shutil.copyfile(f, root / f.name)
        self.assertEqual(self.generate(root)[0], 0)
        self.assertEqual(self.sh(self.retry_command("."), root)[0], 0)

    def test_a_changed_byte_a_missing_file_and_an_unlisted_file_are_caught(self):
        root = self.delivery("tamper", {"hull": "hull", "grade": "grade-plain", "note": "note-plain"})
        self.assertEqual(self.generate(root)[0], 0)
        receipt = root / "hull" / "receipt.json"
        original = receipt.read_bytes()
        receipt.write_bytes(original + b"\n")
        self.assertNotEqual(self.sh(self.cmd["check"], root)[0], 0, "改过成功回执一个字节")
        self.assertEqual(self.sh("cd note && shasum -a 256 -c SHA256SUMS", root)[0], 0, "这时说明清单自己是过的")
        receipt.write_bytes(original)
        self.assertEqual(self.sh(self.cmd["check"], root)[0], 0, "恢复原件")
        quality = root / "hull" / "quality.json"
        kept = quality.read_bytes()
        quality.unlink()
        self.assertNotEqual(self.sh(self.cmd["check"], root)[0], 0, "缺质量文件")
        quality.write_bytes(kept)
        (root / "hull" / "extra.txt").write_text("多出来的文件", encoding="utf-8")
        self.assertEqual(self.sh(self.cmd["check"], root)[0], 0, "总清单核的是清单上有的文件")
        self.assertNotEqual(self.sh(self.cmd["cover"], root)[0], 0, "多出来、没列进总清单的文件由覆盖范围那一查拦住")
        self.assertEqual(self.generate(root)[0], 0)
        self.assertEqual(self.sh(self.cmd["cover"], root)[0], 0)

    def test_a_failed_grading_check_is_not_hidden_by_a_passing_note_check(self):
        root = self.delivery("joined", {"hull": "hull-failed", "hull2": "hull-retried", "grade": "grade-retry", "note": "note-retry"})
        self.assertEqual(self.generate(root)[0], 0)
        receipt = root / "hull2" / "receipt.json"
        original = receipt.read_bytes()
        receipt.write_bytes(original + b"\n")
        code, _ = self.sh(self.retry_command("hull2"), root)                     # 整段照说明执行：分级不过、说明过
        self.assertNotEqual(code, 0)
        self.assertEqual(self.sh("cd note && shasum -a 256 -c SHA256SUMS", root)[0], 0)
        receipt.write_bytes(original)
        self.assertEqual(self.sh(self.retry_command("hull2"), root)[0], 0)

    def test_the_single_hull_command_refuses_a_manifest_that_lists_assembly_or_read_roles(self):
        root = self.delivery("roles", {"hull": "hull", "grade": "grade-plain", "note": "note-plain"})
        self.assertEqual(self.generate(root)[0], 0)
        sums = root / "grade" / "SHA256SUMS"
        plain = sums.read_bytes()
        sums.write_bytes(plain + b"0" * 64 + b"  read_1/receipt.json\n")
        self.assertNotEqual(self.sh(self.retry_command("hull"), root)[0], 0, "有读图目录时不套用这一条")
        sums.write_bytes(plain)
        self.assertEqual(self.sh(self.retry_command("hull"), root)[0], 0)

    def test_a_host_outside_the_list_is_refused_by_the_registrar_and_the_entry_check_matches_the_text(self):
        with self.assertRaises(ValueError):
            register_agent.pair("opencode=/somewhere/SKILL.md")
        with self.assertRaises(ValueError):
            register_agent.pair("opencode=1.1.31")
        project, home = self.root / "project", self.root / "home"
        (project / ".custom" / "skills" / register_agent.NAME).mkdir(parents=True)
        (project / ".custom" / "skills" / register_agent.NAME / "SKILL.md").write_text("entry", encoding="utf-8")
        spec = register_agent.target(None, ".custom/skills", "project", project, home)
        self.assertEqual(spec, project / ".custom" / "skills" / "ship-reconstruction" / "SKILL.md")
        rows = register_agent.survey(project, home=home)
        self.assertFalse(any(".custom" in json.dumps(r) for r in rows), "清点里没有自己指定的目录")
        self.assertEqual([r["host"] for r in rows], list(register_agent.HOSTS))
        same, other, missing = self.root / "a.md", self.root / "b.md", self.root / "none.md"
        same.write_text("entry", encoding="utf-8")
        other.write_text("other", encoding="utf-8")
        cmp = lambda *fs: subprocess.run(["cmp", "-s", *map(str, fs)], capture_output=True).returncode
        self.assertEqual((cmp(same, spec), cmp(same, other), cmp(same, missing)), (0, 1, 2))


if __name__ == "__main__":
    unittest.main()
