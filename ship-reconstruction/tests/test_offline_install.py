"""离线安装包的安装程序（install.py）：装不上、自检不过、登记不了的时候，话对得上原因、留得下日志、最后总有一段 JSON；
参数先核一遍，这时候什么都不建；包被换过要能发现——连清单一起换掉的，靠外面给的包指纹发现。
用一个临时拼出来的假包测：安装和自检两步换成按场景给出退出码，登记用真的登记脚本和假的启动命令。不真的安装，不读任何图纸。"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
PACKAGING = SKILL / "packaging"
sys.path.insert(0, str(PACKAGING))
import verify_package as VP                                            # noqa: E402
import register_agent as RA                                            # noqa: E402

HEAD = "name: ship-reconstruction\ndescription: 测试用的说明：先按船舶、图纸与任务选工具。\nwhen_to_use: 测试用的触发条件。\n"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sums(root):
    files = sorted(f for f in root.rglob("*") if f.is_file() and f.name != "SHA256SUMS")
    (root / "SHA256SUMS").write_text("".join(f"{sha(f)}  {f.relative_to(root).as_posix()}\n" for f in files), encoding="utf-8")


class FakePackage:
    """临时拼出来的一个离线安装包：轮包是假文件，安装程序、核包和登记脚本是源码里的那三份。"""
    def __init__(self, base, key):
        self.root = base / "package"
        (self.root / "dist").mkdir(parents=True)
        self.wheel = self.root / "dist" / "ship_reconstruction_skill-9.9rc1+test-py3-none-any.whl"
        self.wheel.write_bytes("假轮包".encode())
        (self.root / "wheelhouse" / key).mkdir(parents=True)
        (self.root / "ship-reconstruction" / "packaging").mkdir(parents=True)
        for name in ("offline_install.py", "verify_package.py"):
            shutil.copyfile(PACKAGING / name, self.root / name)
        shutil.copyfile(PACKAGING / "register_agent.py", self.root / "ship-reconstruction" / "packaging" / "register_agent.py")
        self.manual = base / "site-packages" / "ship_reconstruction_skill"
        (self.manual / "references").mkdir(parents=True)
        (self.manual / "SKILL.md").write_text("---\n" + HEAD + "---\n\n# 手册\n", encoding="utf-8")
        self.write_package_json()
        sums(self.root)
        spec = importlib.util.spec_from_file_location("offline_install_of_" + base.name, self.root / "offline_install.py")
        self.install = importlib.util.module_from_spec(spec)
        with patch.object(sys, "dont_write_bytecode", True):                                 # 在包目录里导入安装程序：不留缓存文件（缓存也是清单外的文件，会让包核不过）
            spec.loader.exec_module(self.install)

    def write_package_json(self):
        (self.root / "PACKAGE.json").write_text(json.dumps(dict(schema="ship-reconstruction-offline-package/1", version="9.9rc1+test", source_commit="abc123",
                                                                 wheel=dict(file=self.wheel.name, sha256=sha(self.wheel), files=3))), encoding="utf-8")

    def venv_bin(self, venv, ready=True):
        """假的启动命令和 python（安装成功以后“建”出来的）：预检说 ready，python -c 报手册的目录。"""
        (venv / "bin").mkdir(parents=True)
        for name, body in (("ship-reconstruction", f"echo '{{\"status\": \"{ 'ready' if ready else 'blocked' }\"}}'"),
                           ("python", f"echo {self.manual}")):
            f = venv / "bin" / name
            f.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
            f.chmod(f.stat().st_mode | stat.S_IXUSR)


class InstallerTests(unittest.TestCase):
    KEY = ("macos-arm64-cp313" if sys.platform == "darwin" else "linux-amd64-cp313")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.pkg = FakePackage(self.base, self.KEY)
        self.env = {**os.environ, "HOME": str(self.home)}
        self.venv = self.base / "envs" / "ship"
        self.project = self.base / "project"
        self.project.mkdir()
        self.steps = dict(install=0, selftest=0, pip_said="Requirement already satisfied", ready=True)      # 各场景换成别的退出码

    def run_main(self, *extra):
        """跑安装程序：安装、自检两步不出进程，按场景给出退出码（命令和输出照常记进日志）。"""
        OI = self.pkg.install
        original = OI.Log.run

        def run(log, argv):
            script = Path(str(argv[1])).name
            if script == "install_wheel.py":
                log.command(argv)
                log.output("标准输出", "Installing collected packages …\n" + self.steps["pip_said"])
                if self.steps["install"] == 0:
                    self.pkg.venv_bin(Path(argv[argv.index("--venv") + 1]), ready=self.steps["ready"])
                    return 0, ""
                log.note(f"退出码 {self.steps['install']}")
                return self.steps["install"], ""
            if script == "selftest":
                log.command(argv)
                log.output("标准输出", json.dumps(dict(status="complete" if self.steps["selftest"] == 0 else "partial", exit=self.steps["selftest"])))
                log.note(f"退出码 {self.steps['selftest']}")
                return self.steps["selftest"], json.dumps(dict(status="complete" if self.steps["selftest"] == 0 else "partial", exit=self.steps["selftest"]))
            return original(log, argv)

        out, err = io.StringIO(), io.StringIO()
        with patch.object(OI.Log, "run", run), patch.dict(os.environ, self.env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = OI.main(["--venv", str(self.venv), *extra])
        text = out.getvalue()
        start = text.find("{\n")
        return code, (json.loads(text[start:]) if start >= 0 else None), text, err.getvalue()

    def test_a_good_package_installs_selftests_and_registers_for_the_hosts_that_read_the_project(self):
        code, result, text, err = self.run_main("--agent-project", str(self.project), "--expect-fingerprint", VP.fingerprint(self.pkg.root))
        self.assertEqual((code, result["status"], result["exit"]), (0, "ok", 0), text + err)
        self.assertEqual(result["package"]["fingerprint"], VP.fingerprint(self.pkg.root))
        self.assertTrue(result["package"]["fingerprint_checked"])
        self.assertEqual([(r["host"], r["status"]) for r in result["registration"]], [("codex", "written"), ("claude", "written"), ("zcode", "written")])
        self.assertEqual({r["host"]: r["ours"] for r in result["registration_order"]}, dict(codex=True, claude=True, zcode=True, hermes=False, **{"qoder-ide": False, "qoder-cli": False}))
        self.assertTrue(all(r["runtime_verified"] is False and r["level"] == "filesystem" for r in result["registration_order"]))   # 文件系统上的登记，不叫“发现”“生效”
        self.assertNotIn("discovery", result)
        for where in (".agents/skills", ".claude/skills", ".zcode/skills"):
            entry = (self.project / where / "ship-reconstruction" / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn(str(self.pkg.manual / "SKILL.md"), entry)
            # T38 续（Issue #107 评论 7657749268、7659463222、7659814186）：长手册分段读；最终阻塞、没有模型时不要求定级；交付从交付根核验、保留原分项清单
            self.assertIn("手册较长，先定位当前任务的小节，读取截断时按需分段，不要反复整篇加载。", entry)
            self.assertIn("- 有模型时交付以前按用途定级（`grade`），按定到的那一级说；最终阻塞且无模型、无成功运行时按手册生成阻塞说明（`note`），不造空定级、不计建模成功。\n", entry)
            self.assertIn(f"- 交付前按 `{self.pkg.manual / 'references' / 'use-classes.md'}` 的“交付目录怎么摆、怎么核”从交付根核验，保留工具生成的原分项清单，不自行重写。\n", entry)
            self.assertNotIn("- 交付以前按用途定级（`grade`），按定到的那一级说。", entry, "无条件的“交付以前定级”那一条已经换掉")
        self.assertFalse(self.home.joinpath(".hermes", ".qoder").exists())
        self.assertEqual(result["selftest_exit"], 0)
        self.assertTrue(Path(result["log"]).is_file())
        record = json.loads(Path(result["identity_file"]).read_text(encoding="utf-8"))          # 装上去的是哪一份候选：记在环境旁边
        self.assertEqual(result["identity_file"], str(self.venv) + ".install-identity.json")
        self.assertEqual((record["schema"], record["package"]["source_commit"], record["package"]["version"], record["package"]["fingerprint"],
                          record["package"]["fingerprint_checked"], record["package"]["wheel_sha256"], record["selftest"]["exit"]),
                         ("skill-install-identity/1", "abc123", "9.9rc1+test", VP.fingerprint(self.pkg.root), True, sha(self.pkg.wheel), 0))
        log = Path(result["log"]).read_text(encoding="utf-8")
        self.assertIn("install_wheel.py", log)
        self.assertIn("Requirement already satisfied", log)
        self.assertIn("selftest --out", log)
        self.assertIn("[", log)
        self.assertNotIn("Traceback", err)

    def test_arguments_are_checked_before_anything_is_built(self):
        """环境目录或自检的输出目录已经存在、要登记的项目不存在、--no-selftest 还要登记、--agent-skills-dir 单独给：都是参数写错。"""
        self.venv.mkdir(parents=True)
        code, result, text, err = self.run_main()
        self.assertEqual((code, result["status"]), (2, "stopped"), err)
        self.assertIn("环境目录已经存在", err)
        self.venv.rmdir()
        out = self.base / "selftest-out"
        out.mkdir()
        code, result, text, err = self.run_main("--selftest-out", str(out))
        self.assertEqual((code, result["exit"]), (2, 2))
        self.assertIn("自检的输出目录已经存在", err)
        self.assertNotIn("不一致", err)                                                     # 以前说成“自检不一致”
        self.assertFalse(self.venv.exists())
        self.assertFalse(self.base.joinpath("envs", "ship.install.log").exists())        # 参数不对：日志都没有建
        cases = ((["--agent-project", str(self.base / "no-such-project")], "项目目录不存在"),
                 (["--agent-project", str(self.project), "--no-selftest"], "自检通过以后才给智能体登记"),
                 (["--agent-skills-dir", ".zcode/skills"], "要和 --agent-project 一起给"),
                 (["--agent-project", str(self.project), "--agent-skills-dir", "../skills"], "要写成相对项目根的目录"),   # 以前报成“登记冲突”
                 (["--agent-project", str(self.project), "--agents", "cursor"], "不认识的宿主"))
        for extra, said in cases:
            with self.subTest(extra=extra):
                code, result, text, err = self.run_main(*extra)
                self.assertEqual((code, result["status"]), (2, "stopped"), err)
                self.assertIn(said, err)
                self.assertFalse(self.venv.exists())
                self.assertEqual(sorted(p.name for p in self.project.iterdir()), [])     # 项目里什么都没写
        (self.base / "envs").mkdir(exist_ok=True)
        (self.base / "envs" / "ship.install-identity.json").write_text("{}", encoding="utf-8")
        code, result, text, err = self.run_main()                                                  # 身份记录已经在了：不能装第二次、盖掉原来那一份的身份
        self.assertEqual((code, result["status"]), (2, "stopped"), err)
        self.assertIn("身份记录已经存在", err)
        self.assertFalse(self.venv.exists())

    def test_the_install_record_says_which_candidate_was_installed_and_how_the_selftest_went(self):
        """身份记录取自核对过的安装包（不是谁自己报的）：自检没过、没有跑、没装上，各记各的。"""
        record = self.base / "envs" / "ship.install-identity.json"
        self.steps.update(selftest=10)
        code, result, text, err = self.run_main()
        self.assertEqual(code, 10, text + err)
        data = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual((data["schema"], data["package"]["source_commit"], data["package"]["version"], data["package"]["wheel_sha256"], data["selftest"]["exit"]),
                         ("skill-install-identity/1", "abc123", "9.9rc1+test", sha(self.pkg.wheel), 10))
        self.assertFalse(data["package"]["fingerprint_checked"])
        code, result, text, err = self.run_main("--no-selftest", "--venv", str(self.base / "envs" / "ship2"))
        self.assertEqual(result["status"], "ok", text + err)
        self.assertEqual(json.loads((self.base / "envs" / "ship2.install-identity.json").read_text(encoding="utf-8"))["selftest"], "没有跑（--no-selftest）")
        self.steps.update(install=1)
        code, result, text, err = self.run_main("--venv", str(self.base / "envs" / "ship3"))
        self.assertEqual(result["status"], "stopped", text + err)
        self.assertFalse((self.base / "envs" / "ship3.install-identity.json").exists())              # 没装上就没有身份可记

    def test_a_venv_that_cannot_be_created_is_a_usage_error_not_a_traceback(self):
        locked = self.base / "locked"
        locked.mkdir()
        locked.chmod(0o500)
        self.addCleanup(locked.chmod, 0o700)
        if os.access(locked, os.W_OK):                                                     # 以 root 跑的时候目录锁不住
            self.skipTest("这个目录写得进去，测不了")
        code, result, text, err = self.run_main("--venv", str(locked / "ship"))
        self.assertEqual((code, result["status"]), (2, "stopped"), err)
        self.assertIn("写不进去", err)
        self.assertNotIn("Traceback", err)

    def test_a_failed_dependency_install_leaves_a_log_and_names_it(self):
        self.steps.update(install=1, pip_said="ERROR: No matching distribution found for numpy")
        code, result, text, err = self.run_main()
        self.assertEqual((code, result["status"], result["exit"]), (1, "stopped", 1), text + err)
        self.assertIn("安装没有完成（退出码 1）", err)
        self.assertIn(".install.log", err)
        log = Path(result["log"]).read_text(encoding="utf-8")
        self.assertIn("ERROR: No matching distribution found for numpy", log)                # pip 说的话留在日志里
        self.assertIn("重试请换一个新的环境路径", err)

    def test_a_crashed_selftest_is_not_called_a_mismatch(self):
        self.steps.update(selftest=1)
        code, result, text, err = self.run_main()
        self.assertEqual((code, result["status"]), (1, "stopped"), text + err)
        self.assertIn("自检中途出错", err)
        self.assertIn("error.log", err)
        self.assertNotIn("不一致", err)
        self.steps.update(selftest=10)
        code, result, text, err = self.run_main("--venv", str(self.base / "envs" / "ship2"))
        self.assertEqual(code, 10)
        self.assertIn("有核对和已知答案不一致", err)
        self.assertIn("selftest.md", err)

    def test_no_selftest_skips_the_selftest_and_says_so(self):
        code, result, text, err = self.run_main("--no-selftest")
        self.assertEqual((code, result["status"]), (0, "ok"), text + err)
        self.assertEqual(result["selftest"], "没有跑（--no-selftest）")
        self.assertFalse(self.base.joinpath("envs", "ship-selftest").exists())

    def test_a_swapped_wheel_is_caught_even_when_the_sums_are_regenerated(self):
        """换了轮包、连 SHA256SUMS 一起重新生成：只核清单发现不了（以前的缺陷）。轮包还得和 PACKAGE.json 记的一样；全都被换得一致时，靠外面给的包指纹。"""
        original = VP.fingerprint(self.pkg.root)
        self.pkg.wheel.write_bytes("换过的轮包".encode())
        sums(self.pkg.root)
        code, result, text, err = self.run_main()
        self.assertEqual((code, result["status"]), (2, "stopped"), err)
        self.assertIn("轮包的指纹和 PACKAGE.json 记的对不上", err)
        self.pkg.write_package_json()                                                      # 连 PACKAGE.json 也改成换过的轮包：只剩包指纹能发现
        sums(self.pkg.root)
        self.assertNotEqual(VP.fingerprint(self.pkg.root), original)
        code, result, text, err = self.run_main("--no-selftest")
        self.assertEqual((code, result["status"]), (0, "ok"), text + err)                   # 没给包指纹：只说明包和自己带的清单一致
        self.assertFalse(result["package"]["fingerprint_checked"])
        code, result, text, err = self.run_main("--no-selftest", "--venv", str(self.base / "envs" / "ship2"), "--expect-fingerprint", original)
        self.assertEqual((code, result["status"]), (2, "stopped"), err)
        self.assertIn("包指纹和外面给的对不上", err)
        self.assertFalse((self.base / "envs" / "ship2").exists())
        sidecar = self.base / "原包.fingerprint"
        sidecar.write_text(original + "  原包名\n", encoding="utf-8")
        code, result, text, err = self.run_main("--no-selftest", "--venv", str(self.base / "envs" / "ship3"), "--expect-fingerprint", str(sidecar))
        self.assertEqual((code, result["status"]), (2, "stopped"), err)                      # 指纹文件里是原包的指纹，包已经换了

    def test_a_changed_file_without_a_new_sums_list_is_caught(self):
        (self.pkg.root / "wheelhouse" / self.KEY / "dep.whl").write_bytes(b"dep")
        sums(self.pkg.root)
        (self.pkg.root / "wheelhouse" / self.KEY / "dep.whl").write_bytes(b"changed")
        code, result, text, err = self.run_main()
        self.assertEqual((code, result["status"]), (2, "stopped"), err)
        self.assertIn("摘要不符", err)
        self.assertIn("dep.whl", err)

    def test_an_existing_different_registration_is_kept_and_the_others_are_still_written(self):
        other = self.project / ".claude" / "skills" / "ship-reconstruction" / "SKILL.md"
        other.parent.mkdir(parents=True)
        other.write_text("别的安装的登记", encoding="utf-8")
        code, result, text, err = self.run_main("--agent-project", str(self.project))
        self.assertEqual((code, result["status"], result["exit"]), (3, "installed_not_registered", 3), text + err)
        self.assertEqual({r["host"]: r["status"] for r in result["registration"]}, dict(codex="written", claude="kept_other", zcode="written"))
        self.assertEqual(other.read_text(encoding="utf-8"), "别的安装的登记")
        self.assertTrue((self.project / ".agents" / "skills" / "ship-reconstruction" / "SKILL.md").is_file())
        self.assertEqual({r["host"]: r["ours"] for r in result["registration_order"]}, dict(codex=True, claude=False, zcode=True, hermes=False, **{"qoder-ide": False, "qoder-cli": False}))
        self.assertTrue(self.venv.is_dir())                                                  # 环境是装好了的

    def test_a_same_name_skill_that_the_docs_put_first_is_reported_and_nothing_is_overwritten(self):
        """claude 的文档写的是用户级排在项目级的前面：用户目录里已经装着同名的另一份时，项目里这一份排在它后面。安装程序照实说、不动那一份，退出码 3。"""
        other = self.home / ".claude" / "skills" / "ship-reconstruction" / "SKILL.md"
        other.parent.mkdir(parents=True)
        other.write_text("用户已经装着的冻结版", encoding="utf-8")
        code, result, text, err = self.run_main("--agent-project", str(self.project))
        self.assertEqual((code, result["status"]), (3, "installed_not_registered"), text + err)
        row = next(r for r in result["registration_order"] if r["host"] == "claude")
        self.assertEqual((row["ours"], row["scope"], row["where"]), (False, "user", "~/.claude/skills"))
        self.assertIn("不是本次安装的", row["said"])
        self.assertIn("宿主实际加载了没有，这里核不了", row["said"])
        self.assertEqual(other.read_text(encoding="utf-8"), "用户已经装着的冻结版")
        self.assertTrue((self.project / ".claude" / "skills" / "ship-reconstruction" / "SKILL.md").is_file())
        self.assertIn("claude", text)
        self.assertIn("宿主实际加载了没有这里核不了", err)

    def test_a_host_whose_docs_do_not_say_which_level_comes_first_is_not_guessed(self):
        """codex 的文档没写明两级谁在前：项目里这一份照写；用户目录里另有一份时只说“说不清”，退出码 3（没有确认），不写成谁“生效”。"""
        other = self.home / ".agents" / "skills" / "ship-reconstruction" / "SKILL.md"
        other.parent.mkdir(parents=True)
        other.write_text("用户已经装着的冻结版", encoding="utf-8")
        code, result, text, err = self.run_main("--agent-project", str(self.project))
        self.assertEqual((code, result["status"]), (3, "installed_not_registered"), text + err)
        row = next(r for r in result["registration_order"] if r["host"] == "codex")
        self.assertIsNone(row["ours"])
        self.assertTrue(row["undetermined"])
        self.assertIn("说不清", row["said"])
        self.assertNotIn("生效", text)
        self.assertEqual(other.read_text(encoding="utf-8"), "用户已经装着的冻结版")
        self.assertTrue((self.project / ".agents" / "skills" / "ship-reconstruction" / "SKILL.md").is_file())

    def test_user_scope_writes_into_the_home_directory_only_when_asked_for(self):
        code, result, text, err = self.run_main("--agent-project", str(self.project), "--agents", "codex,hermes,qoder", "--user-scope")
        self.assertEqual((code, result["status"]), (0, "ok"), text + err)
        self.assertEqual({r["host"]: r["status"] for r in result["registration"]}, dict(codex="written", hermes="written", **{"qoder-cli": "written"}))
        self.assertEqual({r["host"]: r["path"] for r in result["registration"]},
                         dict(codex=str(self.home / ".agents" / "skills" / "ship-reconstruction" / "SKILL.md"), hermes=str(self.home / ".hermes" / "skills" / "ship-reconstruction" / "SKILL.md"),
                              **{"qoder-cli": str(self.home / ".qoder" / "skills" / "ship-reconstruction" / "SKILL.md")}))
        for where in (".hermes", ".qoder", ".agents"):
            self.assertFalse((self.project / where).exists(), where)

    def test_every_host_is_registered_in_the_project_by_default(self):
        """六个宿主缺省都写在项目里（qoder 是 qoder-cli 的别名）；登记写在文件系统上，宿主加载了没有这里核不了。
        hermes 只把有 .git 的目录当项目根：不在 git 仓库里的项目，写给它的登记读不到，安装程序照实说（退出码 3）。"""
        (self.project / ".git").mkdir()
        code, result, text, err = self.run_main("--agent-project", str(self.project), "--agents", "hermes,qoder-ide,qoder")
        self.assertEqual((code, result["status"]), (0, "ok"), text + err)
        self.assertEqual({r["host"]: r["status"] for r in result["registration"]}, dict(hermes="written", **{"qoder-ide": "written", "qoder-cli": "written"}))
        for where in (".hermes", ".qoder"):
            self.assertTrue((self.project / where / "skills" / "ship-reconstruction" / "SKILL.md").is_file(), where)
        self.assertFalse(self.home.joinpath(".hermes", ".qoder").exists())
        self.assertEqual({r["host"]: r["ours"] for r in result["registration_order"]},
                         dict(codex=False, claude=False, zcode=False, hermes=True, **{"qoder-ide": True, "qoder-cli": True}))
        self.assertTrue(all(r["runtime_verified"] is False for r in result["registration_order"]))
        lonely = self.base / "plain-project"
        lonely.mkdir()
        code, result, text, err = self.run_main("--agent-project", str(lonely), "--agents", "hermes", "--venv", str(self.base / "envs" / "ship2"))
        self.assertEqual((code, result["status"]), (3, "installed_not_registered"), text + err)
        self.assertEqual(result["registration"][0]["status"], "written")
        self.assertIn("往上没有 .git，hermes 不把它当项目根", text)

    def test_a_registration_whose_installation_is_not_ready_is_reported_per_host(self):
        self.steps.update(ready=False)
        code, result, text, err = self.run_main("--agent-project", str(self.project))
        self.assertEqual((code, result["status"]), (3, "installed_not_registered"), text + err)
        self.assertEqual({r["status"] for r in result["registration"]}, {"failed"})
        self.assertIn("未通过预检", result["registration"][0]["said"])

    def test_an_unexpected_error_inside_the_installer_gives_a_json_and_keeps_the_traceback_in_the_log(self):
        OI = self.pkg.install
        with patch.object(OI, "selftest", side_effect=KeyError("boom")):
            code, result, text, err = self.run_main()
        self.assertEqual((code, result["status"]), (1, "failed"), text + err)
        self.assertEqual(result["reason"], "KeyError: 'boom'")
        self.assertIn("KeyError: 'boom'", err)
        self.assertIn("调用栈在日志里", err)
        self.assertNotIn("Traceback", err)
        self.assertIn("Traceback", Path(result["log"]).read_text(encoding="utf-8"))

    def test_a_file_the_sums_do_not_list_is_refused_before_anything_is_built(self):
        """包里多出来一个清单上没有的文件（普通文件、依赖轮包目录里的占位轮包、缓存文件都一样）：包不对，退出码 2，什么都还没建。
        删掉多出来的文件就恢复通过。"""
        for rel in ("多出来的说明.txt", f"wheelhouse/{self.KEY}/numpy-9.9-cp313-cp313.whl", "__pycache__/verify_package.cpython-313.pyc"):
            with self.subTest(extra=rel):
                extra = self.pkg.root / rel
                made = not extra.parent.exists()
                extra.parent.mkdir(parents=True, exist_ok=True)
                extra.write_bytes(b"extra")
                code, result, text, err = self.run_main("--no-selftest")
                self.assertEqual((code, result["status"], result["exit"]), (2, "stopped", 2), text + err)
                self.assertIn("清单没有列的文件", err)
                self.assertIn(rel, err)
                self.assertFalse(self.venv.exists())
                self.assertFalse(self.base.joinpath("envs", "ship.install.log").exists())
                extra.unlink()
                if made:
                    extra.parent.rmdir()                                                      # 这个测试自己建的空目录收走；包原有的目录（依赖轮包目录）留着
                self.assertEqual(VP.verify(self.pkg.root)["files"], 5)
        code, result, text, err = self.run_main("--no-selftest")
        self.assertEqual((code, result["status"]), (0, "ok"), text + err)

    def test_the_installer_writes_nothing_into_the_package_and_opens_the_log_only_after_the_package_is_checked(self):
        """核的是没改动过的解压件，安装程序自己不能在包里多出文件：导入核包模块不留缓存（不靠环境变量，也不加 -B）；
        日志（环境目录或 --log 可以指到包目录里面）等包核过以后才建。原来允许的路径不禁止：环境目录在包里的照样装得进去，
        只是装过的那个目录里多了文件，不再是原包。"""
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        p = subprocess.run([sys.executable, str(self.pkg.root / "offline_install.py"), "--venv", str(self.venv), "--expect-fingerprint", "0" * 64],
                           capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("包指纹和外面给的对不上", p.stderr)                                     # 走到了最后一项核对：这时包里没有多出来的文件
        self.assertFalse(self.pkg.root.joinpath("__pycache__").exists())
        self.assertFalse(self.venv.exists())
        self.assertFalse(self.base.joinpath("envs", "ship.install.log").exists())
        code, result, text, err = self.run_main("--log", str(self.pkg.root / "logs" / "install.log"), "--expect-fingerprint", "0" * 64)
        self.assertEqual((code, result["status"]), (2, "stopped"), err)
        self.assertFalse(self.pkg.root.joinpath("logs").exists())                            # 包不对：日志都没有建
        inside = self.pkg.root / "venv-inside"
        code, result, text, err = self.run_main("--no-selftest", "--venv", str(inside))
        self.assertEqual((code, result["status"]), (0, "ok"), text + err)
        self.assertTrue(inside.is_dir() and Path(result["log"]).is_file() and Path(result["log"]).is_relative_to(self.pkg.root))
        with self.assertRaisesRegex(VP.Bad, "清单没有列的文件"):                               # 装过的目录里有环境、日志和身份记录：它已经不是原包
            VP.verify(self.pkg.root)

    def test_a_log_that_cannot_be_written_is_a_usage_error_and_nothing_is_built(self):
        """日志写不了（以前在核包以前就报，现在等包核过以后才建日志）：退出码 2，环境没有建；包也不对的时候先说包。"""
        locked = self.base / "locked"
        locked.mkdir()
        locked.chmod(0o500)
        self.addCleanup(locked.chmod, 0o700)
        if os.access(locked, os.W_OK):
            self.skipTest("这个目录写得进去，测不了")
        code, result, text, err = self.run_main("--log", str(locked / "install.log"))
        self.assertEqual((code, result["status"]), (2, "stopped"), err)
        self.assertIn("日志写不了", err)
        self.assertNotIn("Traceback", err)
        self.assertFalse(self.venv.parent.exists())
        self.pkg.wheel.write_bytes("换过的轮包".encode())
        code, result, text, err = self.run_main("--log", str(locked / "install.log"))
        self.assertEqual((code, result["status"]), (2, "stopped"), err)
        self.assertIn("摘要不符", err)
        self.assertFalse(self.venv.parent.exists())

    def test_a_log_that_is_an_existing_package_file_is_refused_and_nothing_changes(self):
        """--log 指到包里已有的文件上（清单上的文件、清单自己；经符号链接、硬链接、带 .. 的写法、大小写不同的写法都一样）：包核过以后再往里写日志，
        刚验过的字节就变了（指到安装用的源码上，安装还会失败）。拒绝，退出码 2；包里的文件和清单一个字节不变；环境、日志都没有建。
        包里的新日志照旧可用。（Issue #107 评论 7679481210、7681332111）"""
        def tree():
            return {f.relative_to(self.pkg.root).as_posix(): sha(f) for f in self.pkg.root.rglob("*") if f.is_file()}
        before, fingerprint = tree(), VP.fingerprint(self.pkg.root)
        outside = self.base / "outside"
        outside.mkdir()
        link = outside / "looks-new.log"
        link.symlink_to(self.pkg.root / "verify_package.py")
        hard = outside / "hard-link.log"                                                         # 包外的一个硬链接：和核包器是同一个文件，解析以后的路径却不同
        os.link(self.pkg.root / "verify_package.py", hard)
        cases = [self.pkg.root / "verify_package.py", self.pkg.root / "SHA256SUMS", self.pkg.root / "offline_install.py",
                 self.pkg.root / "ship-reconstruction" / "packaging" / "register_agent.py", self.pkg.wheel,
                 link, hard, self.pkg.root / "logs" / ".." / "verify_package.py"]
        odd_case = self.pkg.root / "VERIFY_PACKAGE.PY"
        if odd_case.exists():                                    # 大小写不敏感的文件系统上，这是同一个文件的另一种写法
            cases.append(odd_case)
        for log in cases:
            with self.subTest(log=str(log)):
                code, result, text, err = self.run_main("--no-selftest", "--log", str(log), "--expect-fingerprint", fingerprint)
                self.assertEqual((code, result["status"], result["exit"]), (2, "stopped", 2), text + err)
                self.assertIn("--log 指到了安装包里已有的文件上", err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(tree(), before)                 # 包里的文件和清单一个字节没变，也没有多出文件
                self.assertEqual(VP.verify(self.pkg.root)["fingerprint"], fingerprint)
                self.assertFalse(self.venv.parent.exists())      # 环境没有建
        self.assertTrue(link.is_symlink())                       # 符号链接没有被当成日志写过，也没有被换成别的
        self.assertEqual(os.readlink(link), str(self.pkg.root / "verify_package.py"))
        self.assertTrue(hard.samefile(self.pkg.root / "verify_package.py"))                 # 硬链接没有被当成日志写过：还是核包器那一个文件（内容见上面逐文件的比较）
        code, result, text, err = self.run_main("--no-selftest", "--log", str(self.pkg.root / "logs" / "install.log"))     # 包里的新日志照旧可用
        self.assertEqual((code, result["status"]), (0, "ok"), text + err)
        after = tree()
        self.assertEqual({k: v for k, v in after.items() if k in before}, before)
        self.assertEqual(sorted(set(after) - set(before)), ["logs/install.log"])

    def test_a_log_on_the_identity_record_path_is_refused_before_anything_is_built(self):
        """--log 是环境旁边那份身份记录的路径（装好以后要原样写它）：参数那一步就拒绝，退出码 2，什么都没有建；经符号链接、带 .. 的写法一样。
        换一个名字就照常装，装完身份记录和日志都在。（Issue #107 评论 7681332111）"""
        record = Path(str(self.venv) + ".install-identity.json")
        outside = self.base / "outside"
        outside.mkdir()
        alias = outside / "alias.log"
        alias.symlink_to(record)                                                            # 指向还不存在的身份记录：解析以后的路径就是它
        for log in (record, alias, self.base / "envs" / ".." / "envs" / "ship.install-identity.json"):
            with self.subTest(log=str(log)):
                code, result, text, err = self.run_main("--no-selftest", "--log", str(log))
                self.assertEqual((code, result["status"], result["exit"]), (2, "stopped", 2), text + err)
                self.assertIn("--log 不能是身份记录的路径", err)
                self.assertNotIn("Traceback", err)
                self.assertFalse(self.venv.parent.exists())                                # 环境、日志、身份记录都没有建
        self.assertTrue(alias.is_symlink())
        code, result, text, err = self.run_main("--no-selftest", "--log", str(outside / "install.log"))
        self.assertEqual((code, result["status"]), (0, "ok"), text + err)
        self.assertTrue(record.is_file() and Path(result["log"]).is_file())

    def test_an_error_before_the_package_is_checked_does_not_open_the_log(self):
        """包还没核过、日志路径还没核过的时候，安装程序自己出了错（不是核包器报的“包不对”）：不去补开日志——那条路径还没被授权，
        可能正是包里的文件。调用栈打在标准错误里；包里的文件和清单一个字节不变；环境、日志都没有建。
        验收方复现的那一种（轮包名写成整数，核包器拼原因时自己出错）现在由核包器按原格式拒绝：退出码 2，清单不变。（Issue #107 评论 7680322691）"""
        def tree():
            return {f.relative_to(self.pkg.root).as_posix(): sha(f) for f in self.pkg.root.rglob("*") if f.is_file()}
        OI = self.pkg.install
        before, fingerprint = tree(), VP.fingerprint(self.pkg.root)
        with patch.object(OI.VP, "verify", side_effect=TypeError("模拟的意外错误")):
            for log in (self.pkg.root / "SHA256SUMS", self.base / "envs" / "ship.install.log"):
                with self.subTest(log=str(log)):
                    code, result, text, err = self.run_main("--no-selftest", "--log", str(log))
                    self.assertEqual((code, result["status"], result["exit"]), (1, "failed", 1), text + err)
                    self.assertEqual(result["reason"], "TypeError: 模拟的意外错误")
                    self.assertIn("Traceback", err)                                         # 没有合法打开的日志：调用栈在标准错误里
                    self.assertNotIn("调用栈在日志里", err)
                    self.assertFalse(self.venv.parent.exists())                            # 环境没有建；包外那条日志在环境目录旁边，也跟着没有建
                    self.assertEqual(tree(), before)                                       # 包里的文件（第一条的日志正是清单自己）一个字节没变
                    self.assertEqual(VP.fingerprint(self.pkg.root), fingerprint)
        info = json.loads((self.pkg.root / "PACKAGE.json").read_text(encoding="utf-8"))
        info["wheel"]["file"] = 7
        (self.pkg.root / "PACKAGE.json").write_text(json.dumps(info), encoding="utf-8")
        sums(self.pkg.root)
        before, fingerprint = tree(), VP.fingerprint(self.pkg.root)
        code, result, text, err = self.run_main("--no-selftest", "--log", str(self.pkg.root / "SHA256SUMS"))
        self.assertEqual((code, result["status"], result["exit"]), (2, "stopped", 2), text + err)
        self.assertIn("缺轮包的记录", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(tree(), before)                                                     # 清单（它正是日志要去的地方）一个字节没变
        self.assertEqual(VP.fingerprint(self.pkg.root), fingerprint)
        self.assertFalse(self.venv.parent.exists())

    def test_the_package_verifier_standalone(self):
        p = subprocess.run([sys.executable, str(self.pkg.root / "verify_package.py"), str(self.pkg.root)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("清单没有签名", p.stdout)
        p = subprocess.run([sys.executable, str(self.pkg.root / "verify_package.py"), str(self.pkg.root), "--expect-fingerprint", "0" * 64], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("包指纹和外面给的对不上", p.stderr)
        self.assertEqual(VP.verify(self.pkg.root)["files"], 5)


class StandaloneVerifierTests(unittest.TestCase):
    def test_bad_shapes_are_refused_with_a_reason(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for text, said in (("", "缺失、是空的或格式不对"), ("zz  a.txt\n", "缺失、是空的或格式不对"), (f"{'0' * 64}  /etc/passwd\n", "缺失、是空的或格式不对")):
            (root / "SHA256SUMS").write_text(text, encoding="utf-8")
            with self.subTest(text=text), self.assertRaisesRegex(VP.Bad, said):
                VP.verify(root)
        (root / "a.txt").write_text("a", encoding="utf-8")
        sums(root)
        with self.assertRaisesRegex(VP.Bad, "没有 PACKAGE.json"):
            VP.verify(root)
        (root / "PACKAGE.json").write_text(json.dumps(dict(wheel=dict(file=7, sha256="0" * 64))), encoding="utf-8")
        sums(root)
        with self.assertRaisesRegex(VP.Bad, "缺轮包的记录"):                              # 轮包的名不是字符串：按原格式拒绝，不让自己拼原因的那一句出错
            VP.verify(root)
        self.assertIsNone(VP.verify(root, expect=None) if False else None)

    def test_files_the_sums_do_not_list_are_refused_even_cache_files(self):
        """清单要盖住目录里的每一个文件：多出来的普通文件、子目录里的占位轮包、缓存文件都拒绝（缓存不放宽）；删掉就恢复通过。
        这一项排在“没有 PACKAGE.json”前面。"""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "a.txt").write_text("a", encoding="utf-8")
        sums(root)
        for rel in ("多出来的.txt", "dist/extra.whl", "__pycache__/verify_package.cpython-313.pyc"):
            with self.subTest(extra=rel):
                extra = root / rel
                extra.parent.mkdir(parents=True, exist_ok=True)
                extra.write_bytes(b"extra")
                with self.assertRaisesRegex(VP.Bad, "清单没有列的文件"):
                    VP.verify(root)
                p = subprocess.run([sys.executable, str(PACKAGING / "verify_package.py"), str(root)], capture_output=True, text=True)
                self.assertEqual(p.returncode, 2)
                self.assertIn("清单没有列的文件", p.stderr)
                self.assertIn(rel, p.stderr)
                extra.unlink()
        with self.assertRaisesRegex(VP.Bad, "没有 PACKAGE.json"):                            # 多出来的文件删掉以后，往下走到原来那一项
            VP.verify(root)

    def test_the_fingerprint_may_come_from_a_file_or_be_malformed(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "a.txt").write_text("a", encoding="utf-8")
        (root / "SHA256SUMS").write_text("", encoding="utf-8")
        with self.assertRaisesRegex(VP.Bad, "64 位的十六进制"):
            VP.given_fingerprint("not-a-fingerprint")
        with self.assertRaisesRegex(VP.Bad, "第一个词不是"):
            VP.given_fingerprint(str(root / "a.txt"))
        (root / "a.txt").write_text("f" * 64 + "  pkg\n", encoding="utf-8")
        self.assertEqual(VP.given_fingerprint(str(root / "a.txt")), "f" * 64)


if __name__ == "__main__":
    unittest.main()
