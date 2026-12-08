"""RC2 interface regressions using the shipped synthetic source drawing."""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import independent_cli as cli


class InterfaceGateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(ROOT / "examples/rc1-synthetic", self.root, dirs_exist_ok=True)
        self.path = self.root / "request.json"
        self.req = json.loads(self.path.read_bytes())
        self.doc = self.root / "inputs/synthetic-vessel.dxf"

    def inspect(self, sealed=False):
        return cli.inspect_inputs(self.path, self.req, require_approval=sealed)

    def update_sources(self):
        rows = self.req["inputs"]["files"]
        for row in rows:
            row["sha256"] = cli.sha256(self.root / "inputs" / row["path"])
        digest = cli.digest_json(sorted(rows, key=lambda r: r["path"]))
        self.req["inputs"]["bundle_sha256"] = self.req["review"]["bound_bundle_sha256"] = digest
        hashes = {row["path"]: row["sha256"] for row in rows}
        for ev in self.req["review"]["evidence_refs"]:
            ev["source_sha256"] = hashes[ev["file"]]

    def test_invalid_affine(self):
        for name, updates in {"singular":{0:0}, "degenerate":{0:1e-16}, "mirror":{0:-1},
                              "shear":{1:.1}, "embedded_units":{0:.001,5:.001,10:.001},
                              "projective":{12:.25}}.items():
            with self.subTest(name=name):
                m = list(cli.IDENTITY)
                for i, value in updates.items():
                    m[i] = value
                self.req["review"]["views"][0]["drawing_to_vessel_4x4"] = m
                with self.assertRaisesRegex(ValueError, "刚体|仿射"):
                    self.inspect()

    def test_valid_nonidentity_not_applied(self):
        for m in ([0,-1,0,0,1,0,0,0,0,0,1,0,0,0,0,1],
                  [1,0,0,1e-12,0,1,0,0,0,0,1,0,0,0,0,1]):
            self.req["review"]["views"][0]["drawing_to_vessel_4x4"] = m
            with self.assertRaisesRegex(ValueError, "未应用"):
                self.inspect()

    def test_unit_conflict_even_when_multiplier_consistent(self):
        self.req["review"]["unit_confirmations"][0].update(drawing_unit="mm", scale_to_m=.001)
        with self.assertRaisesRegex(ValueError, "重新确认"):
            self.inspect()

    def test_uncited_conflicting_printed_note(self):
        doc = ezdxf.readfile(self.doc)
        doc.modelspace().add_mtext("UNITS: mm")
        doc.saveas(self.doc)
        self.update_sources()
        with self.assertRaisesRegex(ValueError, "重新确认"):
            self.inspect()

    def test_unit_evidence_unknown(self):
        doc = ezdxf.readfile(self.doc)
        for entity in doc.modelspace().query("TEXT"):
            entity.dxf.text = "unlabelled drawing"
        doc.units = 0
        doc.saveas(self.doc)
        self.update_sources()
        with self.assertRaisesRegex(ValueError, "补充"):
            self.inspect()

    def test_execution_approval(self):
        base = copy.deepcopy(self.req["execution"])
        ref = self.root / "ref.dat"
        ref.write_bytes(b"reference")
        descriptor = {"path":ref.name, "sha256":cli.sha256(ref)}
        for key, change in (("assumptions", ["changed"]), ("synthetic_common_datum", False),
                            ("mode", "strict"), ("local_reference", descriptor), ("curve_profile", descriptor)):
            with self.subTest(key=key):
                self.req["execution"] = dict(base, **{key:change})
                with self.assertRaisesRegex(ValueError, "approval_sha256"):
                    self.inspect(True)

    def test_reference_content_after_approval(self):
        ref = self.root / "profile.json"
        ref.write_text("{}")
        self.req["execution"]["curve_profile"] = {"path":ref.name, "sha256":cli.sha256(ref)}
        cli.write_json(self.path, self.req)
        cli.seal_request(self.path)
        self.req = json.loads(self.path.read_bytes())
        ref.write_text("[]")
        with self.assertRaisesRegex(ValueError, "指纹错误"):
            self.inspect(True)

    def test_two_drawings_with_different_origins_keep_local_result(self):
        second = "second.dxf"
        doc = ezdxf.new("R2018")
        doc.units = 6
        handle = doc.modelspace().add_text("UNIT: m").dxf.handle
        doc.saveas(self.doc.parent / second)
        review = self.req["review"]
        review["unit_confirmations"].append(dict(review["unit_confirmations"][0], file=second, evidence_ids=["second"]))
        view = copy.deepcopy(review["views"][0])
        view.update(file=second, evidence_ids=["second"])
        view["drawing_to_vessel_4x4"][3] = 2
        review["views"].append(view)
        review["evidence_refs"].append(dict(review["evidence_refs"][0], file=second, evidence_id="second", handles=[handle]))
        self.req["inputs"]["files"].append({"path":second})
        self.update_sources()
        cli.write_json(self.path, self.req)
        cli.seal_request(self.path)
        out = self.root / "multi-result"
        result = cli.run_request(self.path, out)
        self.assertEqual(result["status"], "partial", result["diagnostic"])
        self.assertEqual(result["assembly"]["status"], "blocked")
        self.assertIsNone(next(out.rglob("assembly-index.json"), None))
        self.assertTrue(any(a["stage"] == "hull" and a["path"].endswith(".glb") for a in result["assets"]))
        receipt = json.loads((out / "input-review.json").read_bytes())
        self.assertFalse(receipt["review_application"]["external_transform_applied"])
        self.assertFalse(receipt["review_application"]["synthetic_common_datum_effective"])
        self.assertTrue(cli.verify_output(out)["verified"])
