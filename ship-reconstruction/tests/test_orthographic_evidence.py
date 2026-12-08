import hashlib
import io
from pathlib import Path
import sys
import unittest

import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from s2lib import cad, orthographic


class OrthographicEvidence(unittest.TestCase):
    def run_case(self, transform=None):
        sheets = []
        for path in sorted((ROOT / "benchmarks/cross-view-independent/sources/positive").glob("*.dxf")):
            doc = ezdxf.readfile(path)
            if transform is not None and not sheets:
                transform(doc.modelspace())
            stream = io.StringIO()
            doc.write(stream)
            digest = hashlib.sha256(stream.getvalue().encode()).hexdigest()
            sheets.append(orthographic.observations(doc, dict(source_sha256=digest, dxf_sha256=digest), cad.read(doc)))
        self.assertEqual(len(sheets), 3)
        return orthographic.solve(sheets)

    def test_separate_approval_and_physical_points(self):
        result = self.run_case()
        self.assertEqual([d["status"] for d in result["datums"]], ["verified_research_candidate"])
        self.assertFalse(result["assembly_authorized"])
        for point in result["points"]:
            for obs in point["observations"]:
                self.assertEqual(len({obs[key] for key in ("label_handle", "point_handle", "leader_handle")}), 3)

    def test_other_unit_and_scale_declarations(self):
        for text, issue in [("UNITS: ft", "conflicting_printed_units"), ("SCALE 1:50", "conflicting_printed_scales")]:
            with self.subTest(text=text):
                result = self.run_case(lambda layout: layout.add_text(text))
                self.assertIn(issue, result["sheets"][0]["issues"])
                self.assertFalse(any(p["status"] == "verified_3d" for p in result["points"]))

    def test_ambiguous_set_blocks_qualification(self):
        result = self.run_case(lambda layout: layout.add_text("DRAWING SET: OTHER"))
        self.assertEqual(len(result["unscoped_sources"]), 1)
        self.assertIn("unscoped_projected_landmark_sheet", result["datums"][0]["issues"])

    def test_version_conflict(self):
        def change(layout):
            next(e for e in layout.query("TEXT") if e.dxf.text.startswith("REVISION:")).dxf.text = "REVISION: B"
        result = self.run_case(change)
        self.assertIn("unresolved_shared_revision", result["datums"][0]["issues"])
        self.assertEqual(result["datums"][0]["status"], "needs_confirmation")


if __name__ == "__main__":
    unittest.main()
