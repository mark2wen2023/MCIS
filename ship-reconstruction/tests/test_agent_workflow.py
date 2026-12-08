import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import agent_workflow


class AgentWorkflowTests(unittest.TestCase):
    def test_resume_with_separate_approval_and_verify_on_every_read(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            p = Path(tmp)
            source = ROOT / "examples/rc1-synthetic"
            shutil.copytree(source/"inputs", p/"incoming")
            out = p/"run"
            out.mkdir()
            run = lambda review: agent_workflow.workflow(p/"incoming", out, review, None)
            self.assertEqual(run(None), 4)
            self.assertEqual(json.loads((out/"receipt.json").read_text())["status"], "needs_confirmation")
            self.assertFalse((out/"execution").exists())
            review = source / "request.json"
            self.assertEqual(run(review), 10)
            model = next((out/"execution").rglob("*.glb"))
            before = model.stat().st_mtime_ns
            self.assertEqual(run(review), 10)
            self.assertEqual(before, model.stat().st_mtime_ns)
            with model.open("ab") as stream:
                stream.write(b"changed")
            with self.assertRaisesRegex(ValueError, "指纹"):
                run(review)
            with next((p/"incoming").glob("*.dxf")).open("ab") as stream:
                stream.write(b"new version")
            with self.assertRaisesRegex(ValueError, "原图"):
                run(review)
