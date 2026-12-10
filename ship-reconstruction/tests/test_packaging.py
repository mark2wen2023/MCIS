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
INDEPENDENT = ("preflight", "seal", "run", "verify")
SELFTEST_STEPS = set(INDEPENDENT) | {"plan", "workflow_unapproved", *(sub for sub in NEW if sub != "selftest"), "unknown_subcommand",
                                     "grade-hull-only", "note-hull-only", "hull-scale-conflict", "note-no-model", "hull-scale-given"}


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


EP = module("launcher", SKILL / "entrypoint.py")


class LauncherTests(unittest.TestCase):
    def test_every_subcommand_goes_to_its_script_with_the_rest_of_the_arguments(self):
        for sub, script in {**OLD, **NEW}.items():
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
        for sub in NEW:
            self.assertIn(sub, line)

    def test_every_mapped_script_and_its_library_exist(self):
        for script in {*OLD.values(), *NEW.values(), "independent_cli.py"}:
            self.assertTrue((SKILL / "scripts" / script).is_file(), script)
        for lib in ("arrangelib", "linesplan"):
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

    def launchers(self, status):
        for name, body in (("ship-reconstruction", f"echo '{{\"status\": \"{status}\"}}'"), ("python", f"echo {self.manual}")):
            f = self.root / name
            f.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
            f.chmod(f.stat().st_mode | stat.S_IXUSR)

    def test_the_registered_entry_copies_the_manual_description_points_to_the_manual_and_lists_the_new_paths(self):
        project = self.root / "project"
        spec = RA.register(project, self.root / "ship-reconstruction", "codex")
        text = spec.read_text(encoding="utf-8")
        self.assertEqual(spec, project / ".agents" / "skills" / "ship-reconstruction" / "SKILL.md")
        self.assertTrue(text.startswith("---\n" + self.HEAD + "---\n"), "说明要和安装里的手册一字不差")     # 以前各写一套，对不上
        self.assertIn(str(self.manual / "SKILL.md"), text)
        self.assertIn(str(self.root / "ship-reconstruction"), text)
        for sub in (*OLD, *NEW, *INDEPENDENT):
            self.assertIn(sub, text)
        self.assertIn("不要直接跑默认的 `reconstruct`", text)
        self.assertIn("不可自填审批，不可自行封存", text)
        RA.register(project, self.root / "ship-reconstruction", "codex")      # 同样的内容再登记一次不报错
        RA.register(project, self.root / "ship-reconstruction", "claude")
        self.assertTrue((project / ".claude" / "skills" / "ship-reconstruction" / "SKILL.md").is_file())
        spec.write_text("别的登记", encoding="utf-8")
        with self.assertRaises(FileExistsError):                          # 已有的不同内容不覆盖
            RA.register(project, self.root / "ship-reconstruction", "codex")
        self.assertEqual(spec.read_text(encoding="utf-8"), "别的登记")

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

    def test_each_host_is_registered_where_it_looks_and_a_user_level_skill_shadows_the_project_one(self):
        """五个宿主各登记到它找技能的目录；hermes、qoder 只认用户级；查“谁生效”时用户级的另一份遮住项目里这一份要如实说。"""
        project, home, launcher = self.root / "project", self.root / "home", self.root / "ship-reconstruction"
        reg = lambda client, **kw: RA.register(project, launcher, client, home=home, **kw)          # noqa: E731
        self.assertEqual(reg("codex"), project / ".agents" / "skills" / "ship-reconstruction" / "SKILL.md")
        self.assertEqual(reg("claude"), project / ".claude" / "skills" / "ship-reconstruction" / "SKILL.md")
        self.assertEqual(reg("zcode"), project / ".zcode" / "skills" / "ship-reconstruction" / "SKILL.md")
        self.assertFalse((project / ".agents" / "skills" / "ship-reconstruction").exists() is False)   # codex 的那一份 zcode 也读得到
        for host in ("hermes", "qoder"):
            with self.assertRaisesRegex(ValueError, "只认用户级"):
                reg(host)
        self.assertEqual(reg("hermes", scope="user"), home / ".hermes" / "skills" / "ship-reconstruction" / "SKILL.md")
        self.assertEqual(reg("qoder", scope="user"), home / ".qoder" / "skills" / "ship-reconstruction" / "SKILL.md")
        self.assertFalse(home.joinpath(".hermes/skills/ship-reconstruction/SKILL.md").read_text(encoding="utf-8").startswith("x"))   # 内容是登记入口，不是占位
        text = RA.entry(launcher)[1]
        rows = {r["host"]: r for r in RA.survey(project, home, text)}
        self.assertEqual({h: rows[h]["ours"] for h in RA.HOSTS}, dict(codex=True, claude=True, zcode=True, hermes=True, qoder=True))
        self.assertIn("信任过", rows["claude"]["said"])
        self.assertIn("没有核实", rows["qoder"]["said"])
        self.assertEqual(rows["zcode"]["effective"], str(project / ".zcode" / "skills" / "ship-reconstruction" / "SKILL.md"))
        other = home / ".zcode" / "skills" / "ship-reconstruction" / "SKILL.md"             # 用户级已经装着另一份同名的技能
        other.parent.mkdir(parents=True)
        other.write_text("别的安装的登记", encoding="utf-8")
        rows = {r["host"]: r for r in RA.survey(project, home, text)}
        self.assertFalse(rows["zcode"]["ours"])
        self.assertEqual((rows["zcode"]["scope"], rows["zcode"]["where"]), ("user", "~/.zcode/skills"))
        self.assertIn("不是本次安装的", rows["zcode"]["said"])
        self.assertIn("不生效", rows["zcode"]["said"])
        self.assertTrue(rows["codex"]["ours"])                                            # 同一个 .agents/skills，codex 没有被遮住

    def test_checking_reports_who_wins_without_writing_and_fails_when_the_new_entry_is_shadowed(self):
        project, home, launcher = self.root / "project", self.root / "home2", self.root / "ship-reconstruction"
        env = {**os.environ, "HOME": str(home)}
        cmd = [sys.executable, str(SKILL / "packaging" / "register_agent.py"), "--launcher", str(launcher)]
        p = subprocess.run(cmd + ["--project", str(self.root / "no-such-project")], env=env, capture_output=True, text=True)
        self.assertEqual((p.returncode, self.root.joinpath("no-such-project").exists()), (2, False), p.stdout + p.stderr)      # 项目目录不存在：参数写错，不悄悄建出来
        self.assertIn("项目目录不存在", p.stderr)
        project.mkdir()
        cmd += ["--project", str(project)]
        p = subprocess.run(cmd + ["--check"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)                                  # 只查不写
        self.assertEqual(sorted(x.name for x in project.iterdir()), [])
        self.assertIn("没有同名的技能", p.stdout)
        p = subprocess.run(cmd + ["--client", "zcode"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("zcode   生效的是本次安装的（项目级 .zcode/skills）", p.stdout)
        other = home / ".zcode" / "skills" / "ship-reconstruction" / "SKILL.md"
        other.parent.mkdir(parents=True)
        other.write_text("别的安装的登记", encoding="utf-8")
        p = subprocess.run(cmd + ["--client", "zcode", "--check"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIn("不是本次安装的", p.stdout)
        self.assertEqual(other.read_text(encoding="utf-8"), "别的安装的登记")                   # 别人的登记不动
        p = subprocess.run(cmd, env=env, capture_output=True, text=True)                        # 不指定宿主：登记给读项目级目录的那三个
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)                                 # zcode 被用户级的另一份遮住
        self.assertEqual(sorted(str(x.relative_to(project)) for x in project.rglob("SKILL.md")),
                         [".agents/skills/ship-reconstruction/SKILL.md", ".claude/skills/ship-reconstruction/SKILL.md", ".zcode/skills/ship-reconstruction/SKILL.md"])
        p = subprocess.run(cmd + ["--client", "hermes"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("只认用户级", p.stderr)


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
