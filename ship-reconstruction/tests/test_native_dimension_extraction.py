import sys
import unittest
from pathlib import Path

import ezdxf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from s2lib.cad import read


class NativeDimensionExtraction(unittest.TestCase):
    def test_linear_dimension_preserves_measurement_points_and_unknown_units(self):
        doc = ezdxf.new()
        dim = doc.modelspace().add_linear_dim(
            base=(0, 5), p1=(0, 0), p2=(3, 0), angle=0, text="<>"
        )
        dim.render()

        data = read(doc)
        self.assertEqual(len(data["dimensions"]), 1)
        row = data["dimensions"][0]
        self.assertEqual(row["dimension_kind"], "rotated_linear")
        self.assertEqual(row["measurement"]["state"], "available")
        self.assertAlmostEqual(row["measurement"]["value"], 3.0)
        self.assertEqual(row["measurement"]["shape"], "scalar")
        self.assertIn("defpoint2", row["points"])
        self.assertIn("wcs", row["points"]["defpoint2"])
        self.assertEqual(row["unit_state"], "unknown")
        self.assertEqual(row["value_basis"], "cad_measurement_unscaled")
        self.assertTrue(row["rendered_geometry"])
        self.assertEqual(row["rendered_geometry_state"], "derived_from_dimension_block")

    def test_linear_and_radius_dimensions_are_typed(self):
        doc = ezdxf.new()
        m = doc.modelspace()
        m.add_aligned_dim(p1=(0, 0), p2=(3, 4), distance=2).render()
        m.add_radius_dim(center=(5, 5), radius=2, angle=45, text="R<> ").render()
        rows = read(doc)["dimensions"]
        self.assertEqual([row["dimension_kind"] for row in rows], ["rotated_linear", "radius"])
        self.assertAlmostEqual(rows[0]["measurement"]["value"], 5.0)
        self.assertAlmostEqual(rows[1]["measurement"]["value"], 2.0)
        self.assertTrue(rows[1]["text_override_raw"].startswith("R"))
        self.assertTrue(all(row["unit_state"] == "unknown" for row in rows))

    def test_unrendered_dimension_retains_native_evidence(self):
        doc = ezdxf.new()
        entity = doc.modelspace().add_linear_dim(
            base=(0, 5), p1=(0, 0), p2=(3, 0), angle=0, text="3 ft"
        ).dimension
        row = read(doc)["dimensions"][0]
        self.assertEqual(row["handle"], entity.dxf.handle)
        self.assertEqual(row["text_override_raw"], "3 ft")
        self.assertEqual(row["measurement"]["value"], 3.0)
        self.assertEqual(row["rendered_geometry_state"], "unavailable")

    def test_block_dimension_keeps_instance_path_and_transforms_wcs_points(self):
        doc = ezdxf.new()
        block = doc.blocks.new("DIM_BLOCK")
        block.add_linear_dim(base=(0, 5), p1=(0, 0), p2=(3, 0), angle=0).render()
        doc.modelspace().add_blockref("DIM_BLOCK", (10, 20), dxfattribs={"xscale": 2, "yscale": 2, "rotation": 90})

        rows = read(doc)["dimensions"]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertIn("/", row["instance"])
        self.assertAlmostEqual(row["measurement"]["value"], 3.0)
        self.assertEqual(row["unit_state"], "unknown")
        self.assertEqual(row["points"]["defpoint2"]["raw_ocs"], [0.0, 0.0, 0.0])
        self.assertAlmostEqual(row["points"]["defpoint2"]["wcs"][0], 10.0, places=8)
        self.assertAlmostEqual(row["points"]["defpoint2"]["wcs"][1], 20.0, places=8)


if __name__ == "__main__":
    unittest.main()
