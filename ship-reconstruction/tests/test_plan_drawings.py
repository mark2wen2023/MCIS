import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import ezdxf

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "plan_drawings.py"


class PlanDrawings(unittest.TestCase):
    def run_plan(self, draws, root):
        self.out = root / "plan"
        report = subprocess.run([sys.executable, str(SCRIPT), str(draws), "--out", str(self.out)],
                                capture_output=True, text=True)
        self.assertTrue((self.out / "plan.json").is_file(), report.stderr)
        return report.returncode, json.loads((self.out / "plan.json").read_bytes())

    def test_regions_survive_blocked_modeling_and_unconfirmed_measurements(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            source = home / "unnamed.dxf"
            doc = ezdxf.new()
            doc.units = 0
            layout = doc.modelspace()
            for x in range(0, 15, 2):
                layout.add_line((x,0),(x,10))
            title = layout.add_text("BODY PLAN", dxfattribs={"insert":(0,10),"height":1})
            unit = layout.add_text("Units: mm", dxfattribs={"insert":(1,12),"height":1})
            coord = layout.add_text("X=10, Y=12 mm",dxfattribs={"insert":(2,14),"height":1})
            measure = layout.add_linear_dim(base=(5,4),p1=(0,0),p2=(10,0))
            measure.render()
            doc.saveas(source)
            status, result = self.run_plan(source, home)
            self.assertEqual(status,0)
            self.assertFalse(result["modeling_admission"]["allowed_regions"])
            region = next(r for r in result["region_candidates"] if title.dxf.handle in r["evidence_handles"])
            self.assertIn("YZ", {x["view"] for x in region["view_type_candidates"]})
            self.assertTrue(any(x["handle"] == unit.dxf.handle for x in region["unit_evidence"]["declarations"]))
            note = next(r for r in region["coordinate_registration_candidates"] if coord.dxf.handle in r["annotation_handles"])
            self.assertEqual(note["status"],"annotation_only_unverified")
            data = (self.out / result["view_evidence"]["path"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(),result["view_evidence"]["sha256"])
            controls = json.loads(data)["drawing_controls"][0]
            self.assertEqual(controls["source_sha256"],hashlib.sha256(source.read_bytes()).hexdigest())
            dim = next(d for d in controls["dimension_entities"] if d["handle"] == measure.dimension.dxf.handle)
            self.assertEqual(dim["scope"],"single_region")
            self.assertFalse(dim["geometric_control_approved"])
            self.assertIn("text_midpoint",dim["point_roles"])
            self.assertFalse(controls["registration_approved_by_plan"])

    def test_empty_drawing_set_has_no_candidate_or_admission(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "inputs"
            source.mkdir()
            status, result = self.run_plan(source, root)
            self.assertEqual(status,4)
            self.assertEqual(result["region_candidates"],[])
            self.assertEqual(result["phase"],"needs_evidence")
            self.assertFalse(result["engineering_approved"])

    def test_dimension_across_regions_and_text_anchor_do_not_establish_a_single_view(self):
        sys.path.insert(0, str(SCRIPT.parent))
        from plan_drawings import dimension_region_candidates
        regions = [dict(layout="Model", region_id=key, bounds=bounds)
                   for key,bounds in (("A",(0,0,4,4)),("B",(6,0,10,4)))]
        dim = dict(layout="Model", dimension_kind="rotated_linear", points={
            "defpoint2": {"wcs":[2,2,0]}, "defpoint3":{"wcs":[8,2,0]},
            "text_midpoint":{"wcs":[2,2,0]},
        })
        ids, basis = dimension_region_candidates(dim, regions, [])
        self.assertEqual(ids,["A","B"])
        self.assertEqual(basis,"shared_or_incomplete_endpoint_coverage")
        del dim["points"]["defpoint3"]
        self.assertEqual(dimension_region_candidates(dim, regions, []),([], "missing_dimension_endpoints"))
