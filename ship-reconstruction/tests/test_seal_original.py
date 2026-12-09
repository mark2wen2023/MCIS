"""封存不改丢人确认时看的那一份请求（FB-13）。seal 会把整套图纸的指纹和审批指纹写进请求文件，以前是直接改写；
事后分不清“人确认时看的那一份”和“封存后的那一份”。现在改写以前另存一份、记下指纹。只用合成图。"""
import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import independent_cli as cli                                             # noqa: E402


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def changed(a, b, path=""):
    out = []
    for k in sorted(set(a) | set(b)):
        if isinstance(a.get(k), dict) and isinstance(b.get(k), dict):
            out += changed(a[k], b[k], path + k + ".")
        elif a.get(k) != b.get(k):
            out.append(path + k)
    return out


class SealKeepsTheOriginalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = self.root / "base"
        module("evid04_replay", SKILL / "benchmarks" / "evid04" / "replay.py").fixture(self.base, "initial")
        self.req = self.base / "request.json"

    def read(self):
        return json.loads(self.req.read_text(encoding="utf-8"))

    def test_sealing_keeps_a_copy_of_what_the_human_confirmed(self):
        before = self.req.read_bytes()
        result = cli.seal_request(self.req)
        keep = result["pre_seal"]
        copy = self.base / keep["file"]
        self.assertEqual(keep["sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual(copy.read_bytes(), before)                                  # 人确认时看的那一份，一字不差
        self.assertEqual(keep["file"], "request.json.before-seal-" + keep["sha256"][:12])
        self.assertNotEqual(self.req.read_bytes(), before)                           # 请求文件改成了封存后的样子
        self.assertEqual(changed(json.loads(before), self.read()), ["review.approval_sha256"])                   # 这份夹具里图纸指纹本来就带着；封存换上的是审批指纹
        sealed = self.req.read_bytes()
        out = self.root / "run"                                                      # 封存后的请求照常能运行、能校验
        cli.run_request(self.req, out)
        self.assertTrue(cli.verify_output(out)["verified"])
        self.assertEqual(self.req.read_bytes(), sealed)                              # 运行不改请求文件

    def test_sealing_again_adds_nothing(self):
        cli.seal_request(self.req)
        names = sorted(p.name for p in self.base.iterdir())
        sealed = self.req.read_bytes()
        result = cli.seal_request(self.req)
        self.assertIsNone(result["pre_seal"])
        self.assertEqual(self.req.read_bytes(), sealed)
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), names)

    def test_a_request_confirmed_again_keeps_both_versions(self):
        first = cli.seal_request(self.req)["pre_seal"]
        request = self.read()
        request["review"]["unknowns"] = request["review"]["unknowns"] + ["人重新确认时补的一条"]
        cli.write_json(self.req, request)                                            # 人改了审核记录，重新确认
        second_bytes = self.req.read_bytes()
        second = cli.seal_request(self.req)["pre_seal"]
        self.assertNotEqual(first["file"], second["file"])
        self.assertEqual(changed(json.loads(second_bytes), self.read()), ["review.approval_sha256"])   # 上一次封存留下的审批指纹被换掉；图纸指纹没变
        self.assertEqual(sorted(p.name for p in self.base.iterdir()),
                         sorted(["inputs", "profile.json", "request.json", first["file"], second["file"]]))
        self.assertEqual(hashlib.sha256(second_bytes).hexdigest(), second["sha256"])

    def test_an_existing_copy_with_other_content_is_never_overwritten(self):
        digest = hashlib.sha256(self.req.read_bytes()).hexdigest()
        stray = self.base / ("request.json.before-seal-" + digest[:12])
        stray.write_bytes(b"something else already here")
        with self.assertRaisesRegex(ValueError, "另存文件已经存在"):
            cli.seal_request(self.req)
        self.assertEqual(stray.read_bytes(), b"something else already here")


if __name__ == "__main__":
    unittest.main()
