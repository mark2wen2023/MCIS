import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ezdxf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import independent_cli as cli


class IndependentCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        self.drawing = self.inputs / "plan.dxf"
        doc = ezdxf.new("R2018")
        doc.units = 6
        text = doc.modelspace().add_text("FRAME: X FORWARD Y PORT Z UP; METRES")
        self.handle = text.dxf.handle
        doc.modelspace().add_line((0, 0), (100, 0))
        doc.saveas(self.drawing)
        sha = self.sha(self.drawing)
        rows = [{"path": "plan.dxf", "sha256": sha}]
        bundle = cli.digest_json(rows)
        self.request_path = self.root / "request.json"
        self.request = {
            "schema_version": "1.0", "request_id": "synthetic-001", "run_id": "run-001",
            "skill_version": "1.0.0-mvp-rc2",
            "inputs": {"drawings_dir": "inputs", "files": rows, "bundle_sha256": bundle},
            "review": {
                "confirmation_id": "review-1", "reviewer": "Synthetic reviewer",
                "confirmed_at": "2026-11-30T12:00:00Z", "bound_bundle_sha256": bundle,
                "approval_sha256": "0" * 64,
                "unit_confirmations": [{"file": "plan.dxf", "drawing_unit": "m", "engineering_unit": "m", "scale_to_m": 1.0, "evidence_ids": ["ev-frame"]}],
                "coordinate_frame": {"frame_id": "vessel", "x_axis": "forward", "y_axis": "port", "z_axis": "up", "origin_description": "synthetic origin", "handedness": "right", "evidence_ids": ["ev-frame"]},
                "views": [{"file": "plan.dxf", "view_type": "other", "drawing_to_vessel_4x4": [1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1], "evidence_ids": ["ev-frame"]}],
                "evidence_refs": [{"evidence_id": "ev-frame", "file": "plan.dxf", "source_sha256": sha, "locator": "FRAME note", "handles": [self.handle]}],
                "confirmed_parameters": [], "unknowns": [],
            },
            "execution": {"mode": "demo", "assumptions": ["synthetic demo only"], "synthetic_common_datum": True},
        }
        cli.write_json(self.request_path, self.request)
        cli.seal_request(self.request_path)
        self.request = json.loads(self.request_path.read_text())

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def sha(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def test_sealed_request_binds_drawing_bundle_and_review(self):
        drawing_root, rows, bundle, review, optional = cli.inspect_inputs(self.request_path, self.request)
        self.assertEqual(drawing_root, self.inputs.resolve())
        self.assertEqual(len(rows), 1)
        self.assertEqual(bundle, self.request["inputs"]["bundle_sha256"])
        self.assertEqual(review, self.request["review"]["approval_sha256"])
        self.assertEqual(optional, {})

    def test_changed_review_after_seal_is_rejected(self):
        self.request["review"]["coordinate_frame"]["z_axis"] = "down"
        with self.assertRaisesRegex(ValueError, "坐标确认|approval_sha256"):
            cli.inspect_inputs(self.request_path, self.request)

    def test_changed_original_after_seal_is_rejected(self):
        self.drawing.write_bytes(self.drawing.read_bytes() + b"\nchanged\n")
        with self.assertRaisesRegex(ValueError, "原件指纹不一致"):
            cli.inspect_inputs(self.request_path, self.request)

    def test_unlisted_drawing_is_rejected(self):
        (self.inputs / "extra.dxf").write_text("not registered")
        with self.assertRaisesRegex(ValueError, "图纸目录与清单不一致"):
            cli.inspect_inputs(self.request_path, self.request)

    def test_bad_unit_conversion_is_rejected(self):
        self.request["review"]["unit_confirmations"][0]["scale_to_m"] = 1000.0
        with self.assertRaisesRegex(ValueError, "单位或换算系数"):
            cli.inspect_inputs(self.request_path, self.request, require_approval=False)

    def test_unknown_or_left_handed_frame_is_rejected(self):
        self.request["review"]["coordinate_frame"]["handedness"] = "left"
        with self.assertRaisesRegex(ValueError, "坐标确认"):
            cli.inspect_inputs(self.request_path, self.request, require_approval=False)

    def test_unknown_coordinate_creates_blocked_run_receipt(self):
        self.request["review"]["coordinate_frame"]["x_axis"] = "unknown"
        cli.write_json(self.request_path, self.request)
        out = self.root / "unknown-coordinate-run"
        with patch.object(cli, "preflight", return_value={"status": "ready"}):
            result = cli.run_request(self.request_path, out)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["exit_code"], 4)
        self.assertIn("坐标确认", result["diagnostic"]["message"])

    def test_missing_evidence_reference_is_rejected(self):
        self.request["review"]["coordinate_frame"]["evidence_ids"] = ["absent"]
        with self.assertRaisesRegex(ValueError, "不存在的证据 ID"):
            cli.inspect_inputs(self.request_path, self.request, require_approval=False)

    def test_missing_evidence_creates_blocked_run_receipt(self):
        self.request["review"]["coordinate_frame"]["evidence_ids"] = ["absent"]
        cli.write_json(self.request_path, self.request)
        out = self.root / "missing-evidence-run"
        with patch.object(cli, "preflight", return_value={"status": "ready"}):
            result = cli.run_request(self.request_path, out)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["exit_code"], 4)
        self.assertIn("不存在的证据 ID", result["diagnostic"]["message"])

    def test_unknown_dxf_entity_handle_is_rejected(self):
        self.request["review"]["evidence_refs"][0]["handles"] = ["DEADBEEF"]
        with self.assertRaisesRegex(ValueError, "证据句柄不在原始 DXF"):
            cli.inspect_inputs(self.request_path, self.request, require_approval=False)

    def test_invalid_schema_is_rejected(self):
        self.request["review"].pop("approval_sha256")
        with self.assertRaisesRegex(ValueError, "request.schema.json"):
            cli.validate_schema(self.request)

    def test_environment_missing_returns_blocked_result_not_success(self):
        out = self.root / "blocked-run"
        with patch.object(cli, "preflight", return_value={"status": "blocked", "error": "synthetic missing dependency"}):
            result = cli.run_request(self.request_path, out)
        self.assertEqual(result["status"], "blocked")
        self.assertFalse(result["engineering_approved"])
        self.assertFalse(result["formal_calculation_authorized"])
        self.assertTrue(cli.verify_output(out)["verified"])

    def test_timeout_returns_failed_result(self):
        out = self.root / "timeout-run"
        with patch.object(cli, "preflight", return_value={"status": "ready"}), \
             patch.object(cli.subprocess, "run", side_effect=subprocess.TimeoutExpired(["s6"], 1)):
            result = cli.run_request(self.request_path, out)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual(result["diagnostic"]["category"], "timeout")
        self.assertTrue(cli.verify_output(out)["verified"])

    def test_output_tamper_is_detected(self):
        out = self.root / "blocked-tamper"
        with patch.object(cli, "preflight", return_value={"status": "blocked", "error": "synthetic missing dependency"}):
            cli.run_request(self.request_path, out)
        (out / "result.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "SHA-256|指纹|Schema"):
            cli.verify_output(out)

    def test_existing_output_is_never_overwritten(self):
        out = self.root / "existing"
        out.mkdir()
        marker = out / "keep.txt"
        marker.write_text("preserve")
        with self.assertRaises(FileExistsError):
            cli.run_request(self.request_path, out)
        self.assertEqual(marker.read_text(), "preserve")


if __name__ == "__main__":
    unittest.main()
