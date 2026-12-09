"""转换器说了什么要留下（FB-10）。DWG 转 DXF 时，转换器打到标准输出、标准错误里的话以前全丢，失败时只报一个退出码。
这里用一个假的 DWG（内容随意）和假的转换器脚本试；仓库里不放任何真实图纸。"""
import hashlib
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import cad_input                                                           # noqa: E402
import ezdxf                                                               # noqa: E402


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class ConverterOutputTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dwg = self.root / "fake.dwg"                                   # 不是真的 DWG：转换器只是被调用
        self.dwg.write_bytes(b"not a drawing; only here so that a converter gets called")
        good = self.root / "good.dxf"                                       # 假的转换器“转出来”的 DXF
        doc = ezdxf.new("R2010")
        doc.modelspace().add_line((0, 0), (10, 0))
        doc.saveas(good)
        env = patch.dict(os.environ, {"FAKE_DXF": str(good)})
        env.start()
        self.addCleanup(env.stop)
        self.out = self.root / "out"
        self.out.mkdir()

    def fake(self, name, body):
        f = self.root / name
        f.write_text("#!/bin/sh\n" + body + "\n")
        f.chmod(f.stat().st_mode | stat.S_IXUSR)
        return f

    def test_the_converters_output_goes_into_the_conversion_record(self):
        exe = self.fake("ok.sh", 'echo "converting $1 -> $2"; echo "Warning: 12 proxy objects could not be converted" >&2; cp "$FAKE_DXF" "$2/source.dxf"')
        dest, record = cad_input.convert(self.dwg, self.out, exe)
        self.assertEqual(sorted(record), ["converter_output", "dxf_sha256", "source_sha256", "tool", "tool_sha256"])
        self.assertEqual((record["tool"], record["tool_sha256"], record["source_sha256"], record["dxf_sha256"]), ("ok.sh", sha(exe), sha(self.dwg), sha(dest)))
        said = record["converter_output"]
        self.assertEqual(said["stderr"], "Warning: 12 proxy objects could not be converted")
        self.assertEqual(said["stderr_bytes"], len(b"Warning: 12 proxy objects could not be converted\n"))      # 字节数是原始的，末尾的换行算在内
        self.assertEqual(said["stdout"], "converting <tmp>/in -> <tmp>/out")   # 本机的临时目录不外带
        self.assertGreater(said["stdout_bytes"], len(said["stdout"]))
        self.assertNotIn(str(self.root), dest.name)

    def test_a_failed_conversion_carries_the_converters_last_lines(self):
        exe = self.fake("fail.sh", 'echo "first line" >&2; echo "error: invalid DWG magic number" >&2; exit 3')
        with self.assertRaisesRegex(ValueError, "退出码 3.*first line\\nerror: invalid DWG magic number"):
            cad_input.convert(self.dwg, self.out, exe)
        self.assertEqual(list(self.out.iterdir()), [])                      # 失败了就不留下半成品

    def test_a_converter_that_exits_zero_without_a_file_is_reported_with_what_it_said(self):
        exe = self.fake("empty.sh", 'echo "Conversion started"; echo "Conversion failed: unknown version" >&2')
        with self.assertRaisesRegex(ValueError, "退出码 0.*Conversion failed: unknown version"):
            cad_input.convert(self.dwg, self.out, exe)

    def test_a_converter_with_nothing_to_say_is_recorded_as_saying_nothing(self):
        exe = self.fake("quiet.sh", 'cp "$FAKE_DXF" "$2/source.dxf"')
        _, record = cad_input.convert(self.dwg, self.out, exe)
        self.assertEqual(record["converter_output"], dict(stdout="", stderr="", stdout_bytes=0, stderr_bytes=0))
        self.fake("mute_fail.sh", "exit 7")
        with self.assertRaisesRegex(ValueError, "退出码 7.*（没有输出）"):
            cad_input.convert(self.dwg, self.out, self.root / "mute_fail.sh")

    def test_only_the_tail_is_kept(self):
        exe = self.fake("long.sh", 'i=0; while [ $i -lt 400 ]; do echo "warning line $i" >&2; i=$((i+1)); done; cp "$FAKE_DXF" "$2/source.dxf"')
        _, record = cad_input.convert(self.dwg, self.out, exe)
        said = record["converter_output"]
        self.assertLessEqual(len(said["stderr"]), 2000)
        self.assertTrue(said["stderr"].endswith("warning line 399"))
        self.assertGreater(said["stderr_bytes"], 5000)

    def test_a_dxf_input_never_calls_a_converter(self):
        path = self.root / "a.dxf"
        path.write_bytes(b"x")
        with patch.object(subprocess, "run", side_effect=AssertionError("不该调用转换器")):
            self.assertEqual(cad_input.convert(path, self.out, self.root / "never.sh"), (path, None))


if __name__ == "__main__":
    unittest.main()
