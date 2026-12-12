"""交付手册里的命令（T38，Issue #107 评论 7650806792、7651250149、7651758840、7653670877、7653925739、7654435798；
续：7655219411、7655256697、7656098376、7655759885）。

独立验收在真实宿主的交付里碰到三件事：成果被铺平、总清单写成绝对路径，分级清单里的路径对不上；重试成功以后成功件在 hull2/，
按目录名核对会撞到首次失败的 hull/；核对的几步没有用 && 连着，前一步失败被后一步的成功盖住。
说明里现在给了交付根怎么摆、从交付根怎么核（packaging/offline-install-guide.md 和 references/use-classes.md 里是同一份命令）。
这里守的是：说明里的命令原样拿出来，在真跑出来的合成交付上能过；指错目录、改过一个字节、缺文件时不过；
分级没过而说明过了时整个脚本不过；定级清单里有装配或读图的行时那条单船壳的命令不用；总清单的覆盖范围能核；
名单外的宿主登记器确实不收，cmp 的退出码和说明写的一样。

续做的三件事：总清单的覆盖检查从只比行数换成整份清单逐行比（重复一条真实摘要顶掉漏列的那一行，行数不变）；
总清单的生成先放进变量、算成了才写文件（摘要程序出错或本机没有 shasum 时不截断原来的清单）；没有 shasum 的机器上
把 shasum -a 256 换成 sha256sum（带 -c 的保留 -c），命令的行为一样。只用合成图。

再续（T38 续，Issue #107 评论 7657508359、7659463222、7661634943、7661683810）：核以前先分清两种结果——有模型或重试成功过的，
按实际成功的目录核三步和覆盖，不因为 grade 缺了或首次回执是 blocked 就改走阻塞那一条；只有最终回执 blocked、没有模型、
也没有成功过的，不造空的 grade，用本次要报告的那次失败运行出说明，核说明依据里引的回执就是那一次（重试过取最后一次，
按实际调用记录定位），再核三步的后两步和覆盖。这里守的是：说明里的两条新命令原样拿出来能跑；指到首次失败的那次、
依据里没有这一项、这一项引了两遍、回执改过一个字节都不过；分流回执按说明换三处照样核；重试成功而缺 grade 的交付，
常规三步不过、补上定级目录就过；没有 shasum 的机器上后两步照旧能核。只用合成图。"""
import contextlib
import hashlib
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
sys.path.insert(0, str(SKILL / "packaging"))
sys.path.insert(0, str(SKILL / "tests"))
import grade_by_use                                                              # noqa: E402
import delivery_note                                                             # noqa: E402
import register_agent                                                            # noqa: E402
from synth_lines_plan import build                                               # noqa: E402
from test_table_interpretation import GIBBERISH, HEADERS, TINY, columns_spec, retitle_texts, run_cli, spec   # noqa: E402

GUIDE = (SKILL / "packaging/offline-install-guide.md").read_text(encoding="utf-8")
USE = (SKILL / "references/use-classes.md").read_text(encoding="utf-8")


BASH = shutil.which("bash")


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
    """说明里的六条命令；两处说明里的要一模一样。"""
    out = {}
    for name, kw in (("generate", dict(contains="manifest=$(find .")),
                     ("check", dict(first_line='set -o pipefail\nawk \'{if ($2=="grading.json"')),
                     ("retry", dict(first_line="set -o pipefail\nHULL=hull2 awk '{p=substr($0,67)")),
                     ("cover", dict(contains="总清单覆盖齐全")),
                     ("blocked_ref", dict(first_line="LAST_FAIL=<最后一次失败运行的相对目录>")),
                     ("last_two", dict(first_line="(cd note && shasum -a 256 -c SHA256SUMS)"))):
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
        # 重试仍阻塞：把甲板两列的含义对调，核验没过，退出 4——最终阻塞、没有模型的交付（说明引的是这一次，首次失败的目录照留）
        code, _, rec = run_cli(odd, work / "hull-failed-2", ["--table-interpretation", json.dumps(spec(columns={**columns_spec(), "6": "deck height", "10": "deck half"}))])
        assert code == 4 and rec["table_interpretation_check"]["status"] == "not_verified", rec.get("blocked")
        p = subprocess.run([sys.executable, str(SKILL / "scripts" / "route_drawings.py"), str(odd), "--out", str(work / "route-odd")], capture_output=True, text=True)
        assert (work / "route-odd" / "routing.json").is_file(), p.stdout[-300:] + p.stderr[-300:]
        with contextlib.redirect_stdout(io.StringIO()):
            delivery_note.main(["--out", str(work / "note-blocked"), "--route", str(work / "route-odd"), "--hull", str(work / "hull-failed-2")])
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

    def sh(self, script, cwd, env=None):
        p = subprocess.run([BASH, "-c", script], capture_output=True, text=True, cwd=str(cwd), env=env)
        return p.returncode, p.stdout + p.stderr

    def generate(self, root, script=None, env=None):
        """说明里的第一条命令带着“cd <交付根>”这一行（人照着换路径）；这里直接在交付根里跑其余的行。"""
        script = self.cmd["generate"] if script is None else script
        script = "\n".join(l for l in script.split("\n") if not l.startswith("cd <交付根>"))
        return self.sh(script, root, env=env)

    def as_sha256sum(self, name):
        """说明里写的等价替换：没有 shasum 的机器上，shasum -a 256 换成 sha256sum；从管道读清单的那一处写成 sha256sum -c -。"""
        text, piped = re.subn(r"shasum -a 256 -c(?= \\)", "sha256sum -c -", self.cmd[name])
        self.assertIn((name, piped), (("generate", 0), ("check", 1), ("retry", 1), ("cover", 0)))
        return text.replace("shasum -a 256", "sha256sum")

    def covers(self, root):
        """整份清单比较那一条：退出码，和有没有打出“总清单覆盖齐全”。"""
        code, out = self.sh(self.cmd["cover"], root)
        return code, "总清单覆盖齐全" in out

    def blocked_ref(self, last_fail, route=False):
        """说明依据那一条命令：LAST_FAIL 换成要核的那次运行的相对目录，python 换成本机解释器；分流回执按说明里说的换三处。"""
        first, *rest = self.cmd["blocked_ref"].split("\n")
        assert first == "LAST_FAIL=<最后一次失败运行的相对目录>", first
        text = "\n".join([f"LAST_FAIL={last_fail}", *rest])
        assert text.count("python -c ") == 1
        text = text.replace("python -c ", shlex.quote(sys.executable) + " -c ", 1)
        if route:
            assert (text.count("船壳"), text.count("receipt.json")) == (1, 2), "说明：把船壳换成分流、两处 receipt.json 换成 routing.json"
            text = text.replace("船壳", "分流").replace("receipt.json", "routing.json")
        return text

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
        # 续做：生成先放进变量；覆盖检查是整份比较，不再只比行数；没有 shasum 的机器怎么换
        gen = self.cmd["generate"].split("\n")
        self.assertEqual((gen[0], gen[1], gen[2].startswith("manifest=$(find ."), gen[2].endswith("printf '%s\\n' \"$manifest\" > SHA256SUMS")), 
                         ("cd <交付根>", "set -o pipefail", True, True), gen)
        self.assertIn('[ -n "$manifest" ] && printf', gen[2])
        self.assertNotIn("xargs -0 shasum -a 256 >", self.cmd["generate"], "不再把摘要程序的输出直接重定向进清单文件")
        self.assertEqual(self.cmd["cover"].split("\n")[0], "set -o pipefail")
        self.assertIn('| LC_ALL=C sort) && recorded=$(LC_ALL=C sort SHA256SUMS) && [ "$actual" = "$recorded" ] && echo "总清单覆盖齐全"', self.cmd["cover"])
        for text in (GUIDE, USE):
            self.assertNotIn("wc -l < SHA256SUMS", text, "只比行数的检查已经拿掉")
            for said in ("不能凭“文件在”就当成功", "不要重算覆盖", "没有 `shasum` 的机器", "换成 `sha256sum`", "`sha256sum -c -`", "-c 文件", "command -v shasum || command -v sha256sum", "只比行数不够"):
                self.assertIn(said, text)
        self.assertIn('sha256sum "$EXPECTED" "$LOADED"', GUIDE, "入口指纹那条命令的等价写法")
        for said in ("不需要新的映射工具", "原件和原来的两份分项清单保留"):
            self.assertIn(said, GUIDE)
        # 再续：两种结果分开核；阻塞那一条的两条命令两处一样
        for text in (GUIDE, USE):
            for said in ("核以前先分清是哪一种结果", "有模型，或者重试成功过", "实际成功的那个运行目录", "只有最终回执是 `blocked`、没有模型、也从来没有成功过",
                         "不用造一个空的 `grade/`", "本次要报告的那次失败运行", "按实际调用记录定位，不按时间戳或目录名猜", "不算交付了模型",
                         "最终阻塞、没有模型的交付怎么核", "不代替", "证明不了几次运行的先后", "`cmp -s \"", "原件不在就不做这一比"):
                self.assertIn(said, text)
        self.assertIn("sys.exit(0 if a==[hashlib.sha256(p.read_bytes()).hexdigest()] else 1)", self.cmd["blocked_ref"])
        self.assertIn("\"$LAST_FAIL/receipt.json\" 'note/说明依据.json'", self.cmd["blocked_ref"])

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

    def test_the_coverage_check_compares_every_line_not_just_the_number_of_lines(self):
        root = self.delivery("cover", {"hull": "hull", "grade": "grade-plain", "note": "note-plain"})
        self.assertEqual(self.generate(root)[0], 0)
        sums = root / "SHA256SUMS"
        body = [l for l in sums.read_text(encoding="utf-8").split("\n") if l]
        old = '''[ "$(wc -l < SHA256SUMS | tr -d ' ')" = "$(( $(find . -type f | wc -l) - 1 ))" ] && echo "总清单覆盖齐全"'''
        self.assertEqual((self.covers(root), self.sh(old, root)[0]), ((0, True), 0))
        sums.write_text("\n".join(body[1:] + body[:1]) + "\n", encoding="utf-8")     # 清单里的行换了顺序
        self.assertEqual(self.covers(root), (0, True), "行换了顺序照样过")
        masked = [body[1] if line == body[0] else line for line in body]              # 用另一条真实的摘要顶掉一行
        sums.write_text("\n".join(masked) + "\n", encoding="utf-8")
        self.assertEqual(self.sh(old, root)[0], 0, "只比行数时这一份能过——这就是原来的漏洞")
        self.assertEqual(self.covers(root), (1, False), "重复的摘要顶掉了漏列的那一行，不过")
        sums.write_text("\n".join(body[1:]) + "\n", encoding="utf-8")               # 漏列一行
        self.assertEqual(self.covers(root), (1, False), "漏列的文件")
        sums.write_text("\n".join(body) + "\n", encoding="utf-8")
        (root / "hull" / "extra.txt").write_text("多出来的文件", encoding="utf-8")
        self.assertNotEqual(self.covers(root)[0], 0, "多出来、没列进清单的文件")
        (root / "hull" / "extra.txt").unlink()
        receipt = root / "hull" / "receipt.json"
        kept = receipt.read_bytes()
        receipt.write_bytes(kept + b"\n")
        self.assertNotEqual(self.covers(root)[0], 0, "内容改过的文件")
        receipt.write_bytes(kept)
        self.assertEqual(self.covers(root), (0, True))
        self.assertEqual(sums.read_text(encoding="utf-8"), "\n".join(body) + "\n", "这一查只重算来比，不改原清单")

    def test_a_failed_digest_run_leaves_the_manifest_as_it_was(self):
        root = self.delivery("digest", {"hull": "hull", "grade": "grade-plain", "note": "note-plain"})
        self.assertEqual(self.generate(root)[0], 0)
        sums = root / "SHA256SUMS"
        good = sums.read_bytes()
        fake = self.root / "fake-bin"                                               # 摘要程序打出半截就出错
        fake.mkdir()
        (fake / "shasum").write_text('#!/bin/sh\nprintf "abc"\nexit 1\n', encoding="utf-8")
        (fake / "shasum").chmod(0o755)
        code, _ = self.generate(root, env=dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}"))
        self.assertNotEqual(code, 0, "摘要程序出错时生成这一步不过（macOS 的 xargs 退出 1，Linux 的退出 123）")
        self.assertEqual(sums.read_bytes(), good, "摘要程序出错，原来的总清单没有被截断")
        bare = self.root / "bare-bin"                                               # PATH 里没有摘要程序
        bare.mkdir()
        for tool in ("find", "sort", "xargs"):
            (bare / tool).write_text(f'#!/bin/sh\nexec {shutil.which(tool)} "$@"\n', encoding="utf-8")
            (bare / tool).chmod(0o755)
        code, out = self.generate(root, env=dict(os.environ, PATH=str(bare)))
        self.assertEqual(code, 127, out)
        self.assertEqual(sums.read_bytes(), good, "没有摘要程序时原来的清单不变")
        sums.unlink()
        code, out = self.generate(root, env=dict(os.environ, PATH=str(bare)))
        self.assertEqual(code, 127, out)
        self.assertFalse(sums.exists(), "第一次生成就失败时不留下清单文件")

    @unittest.skipUnless(shutil.which("sha256sum"), "本机没有 sha256sum")
    def test_on_a_machine_without_shasum_the_same_commands_with_sha256sum_behave_the_same(self):
        root = self.delivery("sum256", {"hull": "hull-failed", "hull2": "hull-retried", "grade": "grade-retry", "note": "note-retry"})
        self.assertEqual(self.generate(root)[0], 0)
        self.assertEqual(self.generate(root, self.as_sha256sum("generate"))[0], 0)
        with_shasum = (root / "SHA256SUMS").read_bytes()
        self.assertEqual(self.generate(root)[0], 0)
        self.assertEqual((root / "SHA256SUMS").read_bytes(), with_shasum, "两种摘要命令生成的总清单逐字节一样")
        self.assertEqual(self.sh(self.as_sha256sum("cover"), root)[0], 0)
        retry = self.as_sha256sum("retry")
        self.assertIn("| sha256sum -c - \\", retry)
        self.assertEqual(self.sh(retry, root)[0], 0)
        self.assertNotEqual(self.sh(retry.replace("HULL=hull2 ", "HULL=hull ", 1), root)[0], 0, "指到首次失败的目录")
        receipt = root / "hull2" / "receipt.json"
        original = receipt.read_bytes()
        receipt.write_bytes(original + b"\n")
        self.assertNotEqual(self.sh(retry, root)[0], 0, "改过成功回执一个字节")
        self.assertNotEqual(self.sh(self.as_sha256sum("cover"), root)[0], 0)
        receipt.write_bytes(original)
        self.assertEqual((self.sh(retry, root)[0], self.sh(self.as_sha256sum("cover"), root)[0]), (0, 0))

    def test_the_regular_command_also_checks_a_delivery_with_assembly_and_read_roles_laid_out_by_role(self):
        """多角色的交付在副本里按角色名摆好（hull/、assembly/、read_1/、read_2/…），第一条常规命令就能核；这里只核命令认不认这些路径。"""
        root = self.delivery("roles-named", {"hull": "hull", "grade": "grade-plain", "note": "note-plain"})
        sums = root / "grade" / "SHA256SUMS"
        lines = sums.read_text(encoding="utf-8").rstrip("\n").split("\n")
        for role in ("assembly", "read_1", "read_2"):
            (root / role).mkdir()
            (root / role / "receipt.json").write_text(role, encoding="utf-8")
            lines.append(f"{hashlib.sha256((root / role / 'receipt.json').read_bytes()).hexdigest()}  {role}/receipt.json")
        sums.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertEqual(self.generate(root)[0], 0)
        self.assertEqual(self.sh(self.cmd["check"], root)[0], 0, "按角色名摆好，第一条常规命令能核")
        (root / "read_2" / "receipt.json").write_text("改过", encoding="utf-8")
        self.assertNotEqual(self.sh(self.cmd["check"], root)[0], 0, "读图目录里的文件改过也拦得住")
        self.assertNotEqual(self.sh(self.retry_command("hull"), root)[0], 0, "单船壳专用的那一条不适用于多角色的交付")

    def test_a_final_blocked_delivery_is_checked_on_the_branch_for_no_model(self):
        """最终阻塞、没有模型：没有 grade/，常规三步不过（也不该为了过它去造一个空的 grade）；按说明走阻塞那一条。"""
        root = self.delivery("blocked", {"hull": "hull-failed", "hull2": "hull-failed-2", "route": "route-odd", "note": "note-blocked"})
        self.assertFalse((root / "grade").exists())
        self.assertEqual(self.generate(root)[0], 0)
        self.assertNotEqual(self.sh(self.cmd["check"], root)[0], 0, "常规三步要先有 grade/SHA256SUMS")
        self.assertEqual(self.sh(self.blocked_ref("hull2"), root)[0], 0, "说明引的是最后一次失败的那次")
        self.assertNotEqual(self.sh(self.blocked_ref("hull"), root)[0], 0, "指到首次失败的那次")
        self.assertEqual(self.sh(self.blocked_ref("route", route=True), root)[0], 0, "分流回执同理")
        self.assertEqual(self.sh(self.cmd["last_two"], root)[0], 0, "三步的后两步：说明目录的分项清单、总清单")
        self.assertEqual(self.covers(root), (0, True))
        for d in ("hull", "hull2"):
            self.assertTrue((root / d / "receipt.json").is_file() and not (root / d / "hull.glb").exists(), "两次失败的目录原样留着，都没有模型")
        note = (root / "note" / "交付说明.md").read_text(encoding="utf-8")
        self.assertIn("本次提供的船壳运行未交出可定级模型，不作模型定级。", note)
        self.assertNotIn("交付以前先跑", note)

    def test_the_receipt_reference_check_refuses_a_missing_a_duplicated_and_a_changed_reference(self):
        root = self.delivery("blocked-ref", {"hull": "hull-failed", "hull2": "hull-failed-2", "note": "note-blocked"})
        basis = root / "note" / "说明依据.json"
        good = basis.read_text(encoding="utf-8")
        rows = json.loads(good)["files"]
        self.assertEqual([(r["role"], r["file"]) for r in rows], [("船壳", "receipt.json"), ("分流", "routing.json")])
        self.assertEqual(rows[0]["sha256"], hashlib.sha256((root / "hull2" / "receipt.json").read_bytes()).hexdigest(), "说明引的是最后一次失败的那次")
        without = rows[1:]
        for name, files in (("说明的依据里没有这一项", without), ("这一项引了两遍", rows + rows)):
            basis.write_text(json.dumps(dict(json.loads(good), files=files), ensure_ascii=False), encoding="utf-8")
            self.assertEqual(self.sh(self.blocked_ref("hull2"), root)[0], 1, name)
        basis.write_text(good, encoding="utf-8")
        receipt = root / "hull2" / "receipt.json"
        kept = receipt.read_bytes()
        receipt.write_bytes(kept + b"\n")
        self.assertEqual(self.sh(self.blocked_ref("hull2"), root)[0], 1, "回执改过一个字节")
        receipt.write_bytes(kept)
        self.assertEqual(self.sh(self.blocked_ref("hull2"), root)[0], 0)
        self.assertEqual(self.sh(self.blocked_ref("no-such-dir"), root)[0], 1, "目录不存在")
        self.assertEqual(basis.read_text(encoding="utf-8"), good, "这一条只读，不改说明的依据")

    def test_a_retried_delivery_that_succeeded_is_not_checked_on_the_blocked_branch(self):
        """重试成功的交付有可定级的模型：grade/ 缺了是还没定级，常规三步不过——不能因此改走阻塞那一条，更不能拿首次失败的回执出说明。"""
        root = self.delivery("retry-nograde", {"hull": "hull-failed", "hull2": "hull-retried", "note": "note-retry"})
        self.assertEqual(self.generate(root)[0], 0)
        self.assertNotEqual(self.sh(self.retry_command("hull2"), root)[0], 0, "没有 grade/：常规三步不过")
        shutil.copytree(self.work / "grade-retry", root / "grade")
        self.assertEqual(self.generate(root)[0], 0)
        self.assertEqual(self.sh(self.retry_command("hull2"), root)[0], 0, "补上定级目录以后照常核")

    @unittest.skipUnless(shutil.which("sha256sum"), "本机没有 sha256sum")
    def test_the_last_two_steps_also_work_with_sha256sum(self):
        root = self.delivery("blocked-sum256", {"hull": "hull-failed", "hull2": "hull-failed-2", "route": "route-odd", "note": "note-blocked"})
        self.assertEqual(self.generate(root)[0], 0)
        self.assertEqual(self.sh(self.cmd["last_two"].replace("shasum -a 256", "sha256sum"), root)[0], 0)
        receipt = root / "note" / "交付说明.md"
        kept = receipt.read_bytes()
        receipt.write_bytes(kept + b"\n")
        self.assertEqual(self.sh(self.cmd["last_two"].replace("shasum -a 256", "sha256sum"), root)[0], 1, "说明改过一个字节")
        receipt.write_bytes(kept)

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
