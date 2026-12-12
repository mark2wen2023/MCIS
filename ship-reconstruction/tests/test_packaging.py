"""安装与打包（T08）。轮包安装的环境里，启动命令 ship-reconstruction <子命令> 要能走到每一条路径；打包清单不能漏掉安装和自检要用的文件；
登记给智能体的入口要指向手册、列出新的子命令，不再让智能体一上来就跑默认入口；自检经启动命令把原证据链和新增的各条路径各走一遍、和已知答案比；
打离线包以前先核轮包和依赖。只用现场生成或包里自带的合成图，不读任何真实图纸，也不真的安装。"""
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
from fnmatch import fnmatch
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "packaging"))
import build_package as PK                                             # noqa: E402
import register_agent as RA                                             # noqa: E402

P = "ship_reconstruction_skill/"
OLD = {"plan": "plan_drawings.py", "reconstruct": "research_workflow.py", "workflow": "agent_workflow.py"}
NEW = {"route": "route_drawings.py", "hull": "lines_plan.py", "arrangement-read": "arrangement_read.py", "arrangement-find": "arrangement_find.py",
       "arrangement": "arrangement.py", "grade": "grade_by_use.py", "note": "delivery_note.py", "selftest": "selftest.py"}
LATE = {"preview": "preview.py", "identity": "identity.py", "fallback": "fallback.py"}   # 后来加的子命令（自检里没有单列这一步）
INDEPENDENT = ("preflight", "seal", "run", "verify")
SELFTEST_STEPS = set(INDEPENDENT) | {"plan", "workflow_unapproved", *(sub for sub in NEW if sub != "selftest"), "unknown_subcommand",
                                     "grade-hull-only", "note-hull-only", "hull-scale-conflict", "note-no-model", "hull-scale-given"}
ALL = {"codex": True, "claude": True, "zcode": True, "hermes": True, "qoder-ide": True, "qoder-cli": True}


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


EP = module("launcher", SKILL / "entrypoint.py")


class LauncherTests(unittest.TestCase):
    def test_every_subcommand_goes_to_its_script_with_the_rest_of_the_arguments(self):
        for sub, script in {**OLD, **NEW, **LATE}.items():
            with self.subTest(sub=sub):
                self.assertEqual(EP.target([sub, "a.dxf", "--out", "o"]), (script, ["a.dxf", "--out", "o"]))
        for sub in INDEPENDENT:                                          # 原证据链的独立入口：子命令原样带过去
            self.assertEqual(EP.target([sub, "--request", "r.json"]), ("independent_cli.py", [sub, "--request", "r.json"]))
        self.assertEqual(EP.target(["no-such-subcommand"]), ("independent_cli.py", ["no-such-subcommand"]))
        self.assertEqual(EP.target([]), (None, []))
        self.assertEqual(EP.target(["--help"]), (None, ["--help"]))

    def test_the_launcher_execs_the_script_with_the_same_interpreter(self):
        calls = []
        with patch.object(sys, "argv", ["ship-reconstruction", "hull", "x.dxf", "--out", "o"]), patch.object(os, "execv", lambda exe, argv: calls.append((exe, argv))):
            EP.main()
        self.assertEqual(calls, [(sys.executable, [sys.executable, str(SKILL / "scripts" / "lines_plan.py"), "x.dxf", "--out", "o"])])

    def test_help_lists_the_original_subcommands_first_and_the_new_ones_after(self):
        buf = io.StringIO()
        with patch.object(sys, "argv", ["ship-reconstruction"]), patch("sys.stdout", buf):
            self.assertEqual(EP.main(), 0)
        line = buf.getvalue().splitlines()[0]
        self.assertTrue(line.startswith("ship-reconstruction {preflight,plan,reconstruct,workflow,seal,run,verify,route,"), line)
        for sub in (*NEW, *LATE):
            self.assertIn(sub, line)

    def test_every_mapped_script_and_its_library_exist(self):
        for script in {*OLD.values(), *NEW.values(), *LATE.values(), "independent_cli.py"}:
            self.assertTrue((SKILL / "scripts" / script).is_file(), script)
        for lib in ("arrangelib", "linesplan", "core"):
            self.assertTrue((SKILL / "scripts" / lib / "__init__.py").is_file(), lib)


class ProjectFileTests(unittest.TestCase):
    def test_every_package_under_scripts_and_every_file_the_selftest_needs_is_in_the_build_list(self):
        cfg = tomllib.loads((SKILL / "pyproject.toml").read_text(encoding="utf-8"))
        packages = set(cfg["tool"]["setuptools"]["packages"])
        for init in sorted((SKILL / "scripts").rglob("__init__.py")):
            name = ".".join(("ship_reconstruction_skill", *init.relative_to(SKILL).parent.parts))
            self.assertIn(name, packages, "scripts/ 下这个包没列进打包清单，装上以后导入它的脚本就失败")
        patterns = cfg["tool"]["setuptools"]["package-data"]["ship_reconstruction_skill"]
        for name in PK.MUST_SHIP:
            rel = name[len(P):]
            if rel == "entrypoint.py" or (rel.endswith(".py") and rel.startswith("scripts/")):
                continue                                                   # 启动器和脚本、脚本库：按“所在的包在清单里”核过了
            self.assertTrue(any(fnmatch(rel, pat) for pat in patterns), f"打包清单里没有 {rel}")
        self.assertIn("ship_reconstruction_skill", packages)              # entrypoint.py 在包根
        self.assertEqual(cfg["project"]["scripts"]["ship-reconstruction"], "ship_reconstruction_skill.entrypoint:main")


class RegisterAgentTests(unittest.TestCase):
    HEAD = "name: ship-reconstruction\ndescription: 测试用的说明：先按船舶、图纸与任务选工具。\nwhen_to_use: 测试用的触发条件。\n"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manual = self.root / "site-packages" / "ship_reconstruction_skill"
        (self.manual / "references").mkdir(parents=True)
        (self.manual / "SKILL.md").write_text("---\n" + self.HEAD + "---\n\n# 手册\n", encoding="utf-8")
        self.launchers(status="ready")

    def launchers(self, status, identity=None):
        """假的启动命令：预检答 ready；identity 给了就答这段 JSON（没给时答的和预检一样——不是身份，登记入口里如实写“没有 identity 命令”）。"""
        if identity is not None:
            body = f"if [ \"$1\" = identity ]; then echo '{json.dumps(identity)}'; else echo '{{\"status\": \"{status}\"}}'; fi"
        else:
            body = f"echo '{{\"status\": \"{status}\"}}'"
        for name, text in (("ship-reconstruction", body), ("python", f"echo {self.manual}")):
            f = self.root / name
            f.write_text("#!/bin/sh\n" + text + "\n", encoding="utf-8")
            f.chmod(f.stat().st_mode | stat.S_IXUSR)

    def test_the_registered_entry_copies_the_manual_description_points_to_the_manual_and_lists_the_new_paths(self):
        project = self.root / "project"
        spec = RA.register(project, self.root / "ship-reconstruction", "codex")
        text = spec.read_text(encoding="utf-8")
        self.assertEqual(spec, project / ".agents" / "skills" / "ship-reconstruction" / "SKILL.md")
        self.assertTrue(text.startswith("---\n" + self.HEAD + "---\n"), "说明要和安装里的手册一字不差")     # 以前各写一套，对不上
        self.assertIn(str(self.manual / "SKILL.md"), text)
        self.assertIn(str(self.root / "ship-reconstruction"), text)
        for sub in (*OLD, *NEW, *LATE, *INDEPENDENT):
            self.assertIn(sub, text)
        self.assertIn("不要直接跑默认的 `reconstruct`", text)
        self.assertIn("不可自填审批，不可自行封存", text)
        self.assertIn("这个安装没有 identity 命令，身份没有记录", text)                  # 报不出身份就写报不出，不编
        self.assertIn("登记在文件系统上不等于宿主加载了它", text)
        RA.register(project, self.root / "ship-reconstruction", "codex")      # 同样的内容再登记一次不报错
        RA.register(project, self.root / "ship-reconstruction", "claude")
        self.assertTrue((project / ".claude" / "skills" / "ship-reconstruction" / "SKILL.md").is_file())
        spec.write_text("别的登记", encoding="utf-8")
        with self.assertRaises(FileExistsError):                          # 已有的不同内容不覆盖
            RA.register(project, self.root / "ship-reconstruction", "codex")
        self.assertEqual(spec.read_text(encoding="utf-8"), "别的登记")

    def test_the_registered_entry_names_the_identity_of_this_installation(self):
        """装好的工具报得出的身份（版本、源码提交、包指纹、轮包指纹、手册和脚本的指纹、安装时的自检）写进登记入口：验收时拿它对“加载的、运行的、装的是不是同一份”。"""
        digest = lambda c: c * 64                                                     # noqa: E731
        identity = dict(schema="skill-identity/1", skill_version="1.0.0-test", manual_sha256=digest("m"), scripts_sha256=digest("s"),
                        install=dict(package=dict(source_commit="abc123", fingerprint=digest("f"), wheel_sha256=digest("w")), selftest=dict(exit=0)))
        self.launchers("ready", identity)
        text = RA.register(self.root / "project", self.root / "ship-reconstruction", "codex").read_text(encoding="utf-8")
        for piece in ("版本 1.0.0-test", "源码提交 abc123", "包指纹 " + digest("f"), "轮包指纹 " + digest("w"), "手册指纹 " + digest("m"),
                      "脚本指纹 " + digest("s"), "安装时自检退出码 0", "ship-reconstruction identity"):
            self.assertIn(piece, text)
        bare = RA.identity_text(dict(schema="skill-identity/1", install=None))       # 不是经安装程序装的：源码提交、包指纹都如实写没有记录
        self.assertEqual(bare, "版本没有记录；源码提交没有记录；包指纹没有记录；轮包指纹没有记录；手册指纹没有记录；脚本指纹没有记录；自检没有记录")
        self.assertIn("自检没有跑", RA.identity_text(dict(schema="skill-identity/1", install=dict(selftest="没有跑（--no-selftest）"))))
        self.assertIn("安装时自检退出码 10", RA.identity_text(dict(schema="skill-identity/1", install=dict(selftest=dict(exit=10)))))

    def test_an_installed_manual_without_a_description_is_not_registered(self):
        (self.manual / "SKILL.md").write_text("# 没有开头的说明\n", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "description"):
            RA.register(self.root / "project", self.root / "ship-reconstruction", "codex")
        self.assertFalse((self.root / "project").exists())

    def test_a_launcher_that_is_not_ready_or_has_no_manual_is_refused(self):
        self.launchers(status="blocked")
        with self.assertRaises(RuntimeError):
            RA.register(self.root / "project", self.root / "ship-reconstruction", "codex")
        shutil.rmtree(self.manual)
        self.launchers(status="ready")
        with self.assertRaisesRegex(RuntimeError, "手册"):
            RA.register(self.root / "project", self.root / "ship-reconstruction", "codex")
        self.assertFalse((self.root / "project").exists())

    def test_other_hosts_can_register_into_a_directory_of_their_own(self):
        project = self.root / "project"
        spec = RA.register(project, self.root / "ship-reconstruction", skills_dir=".zcode/skills")
        self.assertEqual(spec, project / ".zcode" / "skills" / "ship-reconstruction" / "SKILL.md")
        self.assertEqual(spec.read_text(encoding="utf-8").splitlines()[:3], ("---\n" + self.HEAD).splitlines()[:3])
        p = subprocess.run([sys.executable, str(SKILL / "packaging" / "register_agent.py"), "--project", str(project), "--launcher", str(self.root / "ship-reconstruction"),
                            "--skills-dir", ".cursor/skills"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue((project / ".cursor" / "skills" / "ship-reconstruction" / "SKILL.md").is_file())
        for bad in ("/abs/skills", "../skills", ".", "skills/../.."):
            with self.subTest(skills_dir=bad), self.assertRaises(ValueError):
                RA.register(project, self.root / "ship-reconstruction", skills_dir=bad)
        with self.assertRaises(ValueError):                                # 客户端名和目录只能给一个
            RA.register(project, self.root / "ship-reconstruction", "codex", skills_dir=".zcode/skills")
        with self.assertRaises(ValueError):
            RA.register(project, self.root / "ship-reconstruction")
        with self.assertRaisesRegex(ValueError, "不认识的宿主"):
            RA.register(project, self.root / "ship-reconstruction", "cursor")
        self.assertEqual(sorted(x.name for x in project.rglob("SKILL.md")), ["SKILL.md", "SKILL.md"])

    def test_each_host_is_registered_where_it_looks_and_only_documented_precedence_is_claimed(self):
        """六个宿主各登记到它找技能的目录（缺省写在项目里，--scope user 写进用户目录）。谁排在前面只按各家的文档说：claude、zcode、qoder-cli 用户级在前，
        hermes、qoder-ide 项目级在前；codex 文档没写明——两处各有一份、只有一部分是这次安装的，就说说不清，不猜。
        每一行都写明宿主实际加载了没有核不了（文件系统上的登记不等于宿主加载了它）。"""
        project, home, launcher = self.root / "project", self.root / "home", self.root / "ship-reconstruction"
        reg = lambda client, **kw: RA.register(project, launcher, client, home=home, **kw)          # noqa: E731
        at = lambda base, where: base / where / "skills" / "ship-reconstruction" / "SKILL.md"        # noqa: E731
        (project / ".git").mkdir(parents=True)                                                                  # hermes 拿有 .git 的最近一层目录当项目根
        self.assertEqual(reg("codex"), at(project, ".agents"))
        self.assertEqual(reg("claude"), at(project, ".claude"))
        self.assertEqual(reg("zcode"), at(project, ".zcode"))
        self.assertEqual(reg("hermes"), at(project, ".hermes"))
        self.assertEqual(reg("qoder-ide"), at(project, ".qoder"))
        self.assertEqual(reg("qoder"), at(project, ".qoder"))                                          # qoder 是 qoder-cli 的别名：同一个目录
        self.assertEqual(reg("claude", scope="user"), at(home, ".claude"))
        self.assertEqual(reg("hermes", scope="user"), at(home, ".hermes"))
        self.assertEqual(reg("qoder", scope="user"), at(home, ".qoder"))
        self.assertFalse(home.joinpath(".hermes/skills/ship-reconstruction/SKILL.md").read_text(encoding="utf-8").startswith("x"))   # 内容是登记入口，不是占位
        text = RA.entry(launcher)[1]
        rows = {r["host"]: r for r in RA.survey(project, home, text)}
        self.assertEqual({h: rows[h]["ours"] for h in RA.HOSTS}, ALL)
        self.assertEqual({h: rows[h]["precedence_documented"] for h in RA.HOSTS},
                         dict(codex=False, zcode=True, claude=True, hermes=True, **{"qoder-ide": True, "qoder-cli": True}))
        self.assertTrue(all(r["runtime_verified"] is False and "宿主实际加载了没有，这里核不了" in r["said"] for r in rows.values()))
        self.assertIn("hermes skills trust", rows["hermes"]["said"])
        self.assertIn("/skills reload", rows["qoder-cli"]["said"])
        self.assertIn("重启 IDE", rows["qoder-ide"]["said"])
        self.assertEqual({h: (rows[h]["scope"], rows[h]["where"]) for h in ("claude", "qoder-cli", "hermes", "qoder-ide")},
                         {"claude": ("user", "~/.claude/skills"), "qoder-cli": ("user", "~/.qoder/skills"), "hermes": ("project", ".hermes/skills"), "qoder-ide": ("project", ".qoder/skills")})
        for host in ALL:                                                                               # 找到的每一份都带指纹
            self.assertEqual(len(rows[host]["found"][0]["sha256"]), 64, host)
        self.assertEqual([p[2] for p in RA.places("qoder-ide", project, home)], [".qoder/skills", "~/.qoder/skills"])
        self.assertEqual([p[2] for p in RA.places("qoder-cli", project, home)], ["~/.qoder/skills", ".qoder/skills"])
        self.assertEqual(RA.canonical("qoder"), "qoder-cli")

    def test_a_same_name_skill_that_the_docs_put_first_is_reported_and_hosts_with_no_documented_order_say_so(self):
        project, home, launcher = self.root / "project", self.root / "home", self.root / "ship-reconstruction"
        (project / ".git").mkdir(parents=True)
        for host in ("codex", "claude", "zcode", "hermes", "qoder-ide", "qoder"):
            RA.register(project, launcher, host, home=home)
        text = RA.entry(launcher)[1]
        other = lambda where: home.joinpath(where, "skills", "ship-reconstruction", "SKILL.md")          # noqa: E731
        for where in (".claude", ".zcode", ".agents", ".qoder"):                                     # 用户目录里已经装着别的同名技能
            other(where).parent.mkdir(parents=True)
            other(where).write_text(f"别的安装的登记（{where}）", encoding="utf-8")
        rows = {r["host"]: r for r in RA.survey(project, home, text)}
        self.assertEqual((rows["claude"]["ours"], rows["claude"]["scope"], rows["claude"]["where"], rows["claude"]["undetermined"]), (False, "user", "~/.claude/skills", False))
        self.assertIn("不是本次安装的", rows["claude"]["said"])
        self.assertIn("项目里登记的那一份排在它后面", rows["claude"]["said"])
        self.assertEqual((rows["qoder-cli"]["ours"], rows["qoder-cli"]["where"]), (False, "~/.qoder/skills"))
        self.assertEqual((rows["hermes"]["ours"], rows["hermes"]["where"]), (True, ".hermes/skills"))     # 文档：项目级在前
        self.assertEqual((rows["qoder-ide"]["ours"], rows["qoder-ide"]["where"]), (True, ".qoder/skills"))
        self.assertEqual((rows["zcode"]["ours"], rows["zcode"]["scope"], rows["zcode"]["where"]), (False, "user", "~/.zcode/skills"))   # 自带的指南：用户级优先
        self.assertIn("项目里登记的那一份排在它后面", rows["zcode"]["said"])
        host = "codex"                                                                               # 文档没写明先后：说不清，不猜
        self.assertIsNone(rows[host]["ours"], host)
        self.assertTrue(rows[host]["undetermined"], host)
        self.assertIn("说不清", rows[host]["said"], host)
        self.assertNotIn("生效", rows[host]["said"], host)
        self.assertEqual(set(f["scope"] for f in rows[host]["found"]), {"project", "user"})
        self.assertEqual([other(w).read_text(encoding="utf-8") for w in (".claude", ".zcode", ".agents", ".qoder")],
                         [f"别的安装的登记（{w}）" for w in (".claude", ".zcode", ".agents", ".qoder")])   # 别人的登记不动
        plain = {r["host"]: r for r in RA.survey(project, home)}                                       # 没说是哪一次的登记：只报找到什么
        self.assertTrue(all(r["ours"] is False for r in plain.values()))

    def test_checking_reports_who_comes_first_without_writing_and_fails_when_the_new_entry_is_not_the_one_first(self):
        project, home, launcher = self.root / "project", self.root / "home2", self.root / "ship-reconstruction"
        env = {**os.environ, "HOME": str(home)}
        cmd = [sys.executable, str(SKILL / "packaging" / "register_agent.py"), "--launcher", str(launcher)]
        p = subprocess.run(cmd + ["--project", str(self.root / "no-such-project")], env=env, capture_output=True, text=True)
        self.assertEqual((p.returncode, self.root.joinpath("no-such-project").exists()), (2, False), p.stdout + p.stderr)      # 项目目录不存在：参数写错，不悄悄建出来
        self.assertIn("项目目录不存在", p.stderr)
        project.mkdir()
        (project / ".git").mkdir(parents=True)
        cmd += ["--project", str(project)]
        p = subprocess.run(cmd + ["--check"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)                                  # 只查不写
        self.assertEqual([x.name for x in project.iterdir()], [".git"])
        self.assertIn("没有同名的技能", p.stdout)
        p = subprocess.run(cmd + ["--client", "zcode"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("zcode     按文件系统上的登记，排在前面的是本次安装的（项目级 .zcode/skills）", p.stdout)
        self.assertNotIn("生效", p.stdout)                                                        # 文件系统上的登记不叫“生效”
        self.assertIn("宿主实际加载了没有，这里核不了", p.stdout)
        mine = project / ".zcode" / "skills" / "ship-reconstruction" / "SKILL.md"
        p = subprocess.run(cmd + ["--client", "zcode", "--check", "--loaded", f"zcode={mine}", "--host-version", "zcode=1.2.3:work", "--json"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        data = json.loads(p.stdout)
        row = next(r for r in data["rows"] if r["host"] == "zcode")
        self.assertEqual((data["level"], data["runtime_verified"], data["loaded_reported"]), ("filesystem", False, ["zcode"]))
        self.assertEqual((row["loaded"]["ours"], row["loaded"]["sha256"]), (True, hashlib.sha256(mine.read_bytes()).hexdigest()))
        self.assertEqual(row["host_version"], ["1.2.3", "work"])
        p = subprocess.run(cmd + ["--client", "zcode", "--check", "--host-version", "zcode=1.2.3"], env=env, capture_output=True, text=True)
        self.assertIn("zcode     ［版本 1.2.3］", p.stdout)
        other = home / ".zcode" / "skills" / "ship-reconstruction" / "SKILL.md"
        other.parent.mkdir(parents=True)
        other.write_text("别的安装的登记", encoding="utf-8")
        p = subprocess.run(cmd + ["--client", "zcode", "--check"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)                                  # 用户级的另一份排在前面：这一份没有被确认
        self.assertIn("不是本次安装的", p.stdout)
        self.assertIn("项目里登记的那一份排在它后面", p.stdout)
        self.assertEqual(other.read_text(encoding="utf-8"), "别的安装的登记")                   # 别人的登记不动
        p = subprocess.run(cmd + ["--client", "claude", "--check", "--loaded", f"claude={other}"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)                                  # 宿主报告加载的入口不是这一份
        self.assertIn("和本次安装的登记不同", p.stdout)
        p = subprocess.run(cmd + ["--client", "claude", "--check", "--loaded", "claude=/no/such/SKILL.md"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("宿主报告加载的入口文件不存在", p.stderr)
        p = subprocess.run(cmd + ["--check", "--loaded", "cursor=/x/SKILL.md"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("要写成 宿主=值", p.stderr)
        p = subprocess.run(cmd, env=env, capture_output=True, text=True)                        # 不指定宿主：登记给读项目级目录的那三个
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)                                 # zcode 被用户级的另一份排在前面：没有确认
        self.assertIn("不是本次安装的", p.stdout)
        self.assertEqual(sorted(str(x.relative_to(project)) for x in project.rglob("SKILL.md")),
                         [".agents/skills/ship-reconstruction/SKILL.md", ".claude/skills/ship-reconstruction/SKILL.md", ".zcode/skills/ship-reconstruction/SKILL.md"])
        self.assertFalse(home.joinpath(".agents", ".claude").exists())                          # 没让写用户目录就不写
        other_agents = home / ".agents" / "skills" / "ship-reconstruction" / "SKILL.md"
        other_agents.parent.mkdir(parents=True)
        other_agents.write_text("别的安装的登记", encoding="utf-8")
        p = subprocess.run(cmd + ["--client", "codex", "--check"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)                                  # codex 文档没写明两级谁在前：说不清就是没确认
        self.assertIn("codex     几处各有一份同名的技能", p.stdout)
        self.assertIn("说不清", p.stdout)
        p = subprocess.run(cmd + ["--client", "hermes"], env=env, capture_output=True, text=True)   # hermes 缺省也写在项目里（项目被信任过以后才读，这里核不了）
        self.assertEqual((p.returncode, (project / ".hermes" / "skills" / "ship-reconstruction" / "SKILL.md").is_file()), (0, True), p.stdout + p.stderr)
        self.assertIn("hermes skills trust", p.stdout)
        plain = self.root / "plain-project"                                                     # 不是 git 仓库的目录：hermes 不把它当项目根
        plain.mkdir()
        p = subprocess.run(cmd[:4] + ["--project", str(plain), "--client", "hermes", "--host-version", "hermes=0.9"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)                                  # 写是写了，可 hermes 读不到：没有确认
        self.assertTrue((plain / ".hermes" / "skills" / "ship-reconstruction" / "SKILL.md").is_file())
        self.assertIn("往上没有 .git，hermes 不把它当项目根", p.stdout)
        self.assertIn("hermes    ［版本 0.9］", p.stdout)
        self.assertFalse(home.joinpath(".hermes").exists())


class IdentityTests(unittest.TestCase):
    def test_the_tool_reports_its_own_version_fingerprints_and_whether_an_install_record_exists(self):
        import identity as ID
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        record = ID.record_path(Path(temp.name) / "env")
        self.assertEqual(record.name, "env.install-identity.json")
        got = ID.identity(record)                                                   # 不是经安装程序装的（源码目录里直接跑）：如实写没有
        self.assertEqual((got["schema"], got["skill_version"], got["install"]), ("skill-identity/1", (SKILL / "VERSION").read_text(encoding="utf-8").strip(), None))
        self.assertEqual(got["manual_sha256"], hashlib.sha256((SKILL / "SKILL.md").read_bytes()).hexdigest())
        self.assertEqual(got["entrypoint_sha256"], hashlib.sha256((SKILL / "entrypoint.py").read_bytes()).hexdigest())
        self.assertEqual(len(got["scripts_sha256"]), 64)
        record.write_text(json.dumps(dict(schema="skill-install-identity/1", package=dict(source_commit="abc123", fingerprint="f" * 64))), encoding="utf-8")
        self.assertEqual(ID.identity(record)["install"]["package"], dict(source_commit="abc123", fingerprint="f" * 64))
        record.write_text("{ 坏了的记录", encoding="utf-8")
        self.assertIsNone(ID.identity(record)["install"])                           # 记录读不了：当没有，不编
        self.assertEqual(EP.target(["identity"]), ("identity.py", []))
        p = subprocess.run([sys.executable, str(SKILL / "entrypoint.py"), "identity"], capture_output=True, text=True)
        self.assertEqual((p.returncode, json.loads(p.stdout)["schema"], json.loads(p.stdout)["install"]), (0, "skill-identity/1", None), p.stderr)


class SelftestTests(unittest.TestCase):
    def run_selftest(self, out):
        return subprocess.run([sys.executable, str(SKILL / "entrypoint.py"), "selftest", "--out", str(out)], capture_output=True, text=True)

    def test_the_selftest_walks_every_path_through_the_launcher_and_matches_the_known_answers(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        out = Path(temp.name) / "selftest"
        p = self.run_selftest(out)
        self.assertEqual(p.returncode, 0, p.stdout[-800:] + p.stderr[-800:])
        rep = json.loads((out / "selftest.json").read_text(encoding="utf-8"))
        self.assertEqual((rep["status"], rep["failed"]), ("complete", 0))
        self.assertEqual({s["step"] for s in rep["steps"]}, SELFTEST_STEPS)
        self.assertTrue(all(s["command"].startswith("ship-reconstruction ") for s in rep["steps"]))
        self.assertTrue(all(c["ok"] for c in rep["checks"]))
        self.assertGreaterEqual(len(rep["checks"]), 20)
        self.assertIs(rep["engineering_approved"], False)
        self.assertIs(rep["formal_calculation_authorized"], False)
        self.assertEqual(json.loads(p.stdout)["exit"], 0)
        md = (out / "selftest.md").read_text(encoding="utf-8")
        self.assertIn("全部和已知答案一致", md)
        self.assertNotIn("不一致**", md)
        exits = {s["step"]: s["exit"] for s in rep["steps"]}
        self.assertEqual((exits["workflow_unapproved"], exits["hull"], exits["arrangement-read"], exits["grade"], exits["unknown_subcommand"]), (4, 10, 10, 10, 2))

    def test_a_second_run_gives_the_same_steps_and_checks(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        reps = []
        for name in ("a", "b"):
            out = Path(temp.name) / name
            self.assertEqual(self.run_selftest(out).returncode, 0)
            reps.append(json.loads((out / "selftest.json").read_text(encoding="utf-8")))
        def strip(rep):
            return [(s["step"], s["exit"]) for s in rep["steps"]], [(c["step"], c["item"], c["ok"], json.dumps(c["actual"], sort_keys=True)) for c in rep["checks"]]
        self.assertEqual(strip(reps[0]), strip(reps[1]))

    def test_the_output_directory_must_be_new(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        p = self.run_selftest(temp.name)
        self.assertEqual(p.returncode, 2)
        self.assertFalse((Path(temp.name) / "selftest.json").exists())


class PackageBuilderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    FILES = sorted({n[len(P):] for n in PK.MUST_SHIP} | set(PK.SAME_AS_SOURCE))     # 一个“齐全”的轮包要有的文件

    def wheel(self, path, names, project="ship-reconstruction-skill"):
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("ship_reconstruction_skill-9.9rc1+test.dist-info/METADATA", f"Metadata-Version: 2.1\nName: {project}\nVersion: 9.9rc1+test\n")
            for n in names:
                z.writestr(P + n, (SKILL / n).read_bytes())

    def test_a_wheel_that_is_missing_a_needed_file_or_differs_from_the_source_is_refused(self):
        files = self.FILES
        complete = self.root / "complete.whl"
        self.wheel(complete, files)
        self.assertEqual(PK.check_wheel(complete, SKILL), ("9.9rc1+test", len(files) + 1))
        missing = self.root / "missing.whl"
        self.wheel(missing, [f for f in files if "arrangelib" not in f])
        with self.assertRaisesRegex(ValueError, "arrangelib"):
            PK.check_wheel(missing, SKILL)
        other = self.root / "other.whl"
        self.wheel(other, files, project="another-skill")
        with self.assertRaisesRegex(ValueError, "不是 ship-reconstruction-skill"):
            PK.check_wheel(other, SKILL)
        stale = self.root / "stale.whl"
        with zipfile.ZipFile(complete) as zin, zipfile.ZipFile(stale, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                zout.writestr(item, "旧的手册".encode() if item.filename == P + "SKILL.md" else data)
        with self.assertRaisesRegex(ValueError, "SKILL.md"):
            PK.check_wheel(stale, SKILL)

    def test_a_wheelhouse_is_checked_against_the_lock_of_that_platform(self):
        src, house = self.root / "source" / "references", self.root / "house"
        src.mkdir(parents=True)
        house.mkdir()
        names = ["a-1.0-py3-none-any.whl", "b-2.0-py3-none-any.whl", "c-3.0-py3-none-any.whl"]
        for name in names:
            (house / name).write_bytes(name.encode())
        lock = src / "macos-arm64-cp313.lock"
        lock.write_text("".join(f"{n.split('-')[0]}==1.0 --hash=sha256:{hashlib.sha256(n.encode()).hexdigest()}\n" for n in names[:2]), encoding="utf-8")
        with patch.object(PK, "SOURCE", self.root / "source"):
            _, found = PK.check_wheelhouse("macos-arm64-cp313", house)     # 锁里没有的那一个不会被带进包
            self.assertEqual(sorted(p.name for p in found.values()), names[:2])
            (house / names[0]).write_bytes("改过的".encode())
            with self.assertRaisesRegex(ValueError, "锁里 2 个，目录里对得上的 1 个"):
                PK.check_wheelhouse("macos-arm64-cp313", house)
            with self.assertRaises(FileNotFoundError):
                PK.check_wheelhouse("windows-arm64-cp313", house)          # 没有这个平台的锁

    def test_building_stops_before_creating_the_package_when_an_input_is_wrong(self):
        wheel = self.root / "ship_reconstruction_skill-9.9rc1+test-py3-none-any.whl"
        self.wheel(wheel, self.FILES)
        other = self.root / "other.whl"
        self.wheel(other, self.FILES, project="another-skill")
        house = self.root / "house"
        house.mkdir()
        for what, whl, platform, out_dir in (("不是这个 Skill 的轮包", other, "macos-arm64-cp313", self.root / "p1"),
                                             ("依赖轮包和锁对不上", wheel, "macos-arm64-cp313", self.root / "p2"),
                                             ("平台名不对", wheel, "windows-x86_64", self.root / "p3"),
                                             ("输出目录已经存在", wheel, "macos-arm64-cp313", self.root)):
            with self.subTest(what=what), patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    PK.main(["--wheel", str(whl), "--wheelhouse", f"{platform}={house}", "--out", str(out_dir)])
                self.assertEqual(cm.exception.code, 2)
            self.assertFalse(any((self.root / f"p{i}").exists() for i in (1, 2, 3)))

    def test_a_built_package_lists_every_file_with_its_sum(self):
        wheel = self.root / "ship_reconstruction_skill-9.9rc1+test-py3-none-any.whl"
        self.wheel(wheel, self.FILES)
        house = self.root / "house"
        house.mkdir()
        (house / "dep-1.0-py3-none-any.whl").write_bytes("依赖轮包".encode())
        checked = {}                                                     # 真实的依赖轮包不在仓库里：核对那一步换成“已经核过”
        def fake(platform, h):
            checked[platform] = h
            return SKILL / "references" / (platform + ".lock"), {hashlib.sha256("依赖轮包".encode()).hexdigest(): h / "dep-1.0-py3-none-any.whl"}
        pkg = self.root / "pkg"
        with patch.object(PK, "check_wheelhouse", fake), patch("sys.stdout", io.StringIO()):
            self.assertEqual(PK.main(["--wheel", str(wheel), "--wheelhouse", f"macos-arm64-cp313={house}", "--out", str(pkg), "--source-commit", "abc123"]), 0)
        self.assertEqual(checked, {"macos-arm64-cp313": house})
        sums = [line.split("  ", 1) for line in (pkg / "SHA256SUMS").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sorted(name for _, name in sums), sorted(f.relative_to(pkg).as_posix() for f in pkg.rglob("*") if f.is_file() and f.name != "SHA256SUMS"))
        for digest, name in sums:
            self.assertEqual(hashlib.sha256((pkg / name).read_bytes()).hexdigest(), digest, name)
        info = json.loads((pkg / "PACKAGE.json").read_text(encoding="utf-8"))
        self.assertEqual((info["version"], info["source_commit"], info["wheel"]["sha256"], info["wheel"]["files"], info["wheelhouses"]["macos-arm64-cp313"]["wheels"],
                          info["research_only"], info["engineering_approved"]), ("9.9rc1+test", "abc123", hashlib.sha256(wheel.read_bytes()).hexdigest(), len(self.FILES) + 1, 1, True, False))
        for name in ("install.py", "使用说明.md", "SKILL.md", "dist/" + wheel.name, "wheelhouse/macos-arm64-cp313/dep-1.0-py3-none-any.whl", "references/use-classes.md",
                     "ship-reconstruction/packaging/install_wheel.py", "ship-reconstruction/references/macos-arm64-cp313.lock"):
            self.assertTrue((pkg / name).is_file(), name)
        self.assertEqual((pkg / "install.py").read_bytes(), (SKILL / "packaging" / "offline_install.py").read_bytes())
        self.assertEqual((pkg / "verify_package.py").read_bytes(), (SKILL / "packaging" / "verify_package.py").read_bytes())
        import verify_package as VP
        sidecar = pkg.with_name("pkg.fingerprint")                                       # 包指纹写在包的外面：包里的清单没有签名
        self.assertEqual(sidecar.read_text(encoding="utf-8"), f"{VP.fingerprint(pkg)}  pkg\n")
        self.assertTrue(VP.verify(pkg, str(sidecar))["fingerprint_checked"])
        self.assertEqual(VP.verify(pkg)["wheel_sha256"], hashlib.sha256(wheel.read_bytes()).hexdigest())

    def test_every_link_in_the_package_manuals_resolves_inside_the_package(self):
        """包顶层是“不用进环境就能读”的手册：它里面的相对链接不能指向只有装好以后才有的文件。"""
        wheel = self.root / "ship_reconstruction_skill-9.9rc1+test-py3-none-any.whl"
        self.wheel(wheel, self.FILES)
        house = self.root / "house"
        house.mkdir()
        with patch.object(PK, "check_wheelhouse", lambda platform, h: (SKILL / "references" / (platform + ".lock"), {})), patch("sys.stdout", io.StringIO()):
            self.assertEqual(PK.main(["--wheel", str(wheel), "--wheelhouse", f"macos-arm64-cp313={house}", "--out", str(self.root / "pkg"), "--source-commit", "abc123"]), 0)
        pkg = self.root / "pkg"
        docs = [pkg / "SKILL.md", pkg / "使用说明.md", *sorted((pkg / "references").glob("*.md")), pkg / "templates" / "README.md",
                *sorted((pkg / "benchmarks").rglob("*.md")), *sorted((pkg / "ship-reconstruction" / "packaging").glob("*.md"))]
        bad = [(d.relative_to(pkg).as_posix(), m.group(1)) for d in docs if d.is_file() for m in re.finditer(r"\]\(([^)\s]+)\)", d.read_text(encoding="utf-8"))
               if not m.group(1).startswith(("http://", "https://", "#", "mailto:")) and not (d.parent / m.group(1).split("#")[0]).exists()]
        self.assertGreaterEqual(len(docs), 25)
        self.assertEqual(bad, [], "包顶层手册里的相对链接指向包里没有的文件")


if __name__ == "__main__":
    unittest.main()
