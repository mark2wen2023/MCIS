import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from survey import physical_rows, witnesses
from withheld import project_without_target
from local_profile import matrix


class CandidateEvidenceTests(unittest.TestCase):
    def test_missing_source_rejects(self):
        c = {
            "field_label": "deck edge",
            "status": "numeric",
            "value_m": 1.0,
            "station_m": 10.0,
            "group": "half breadth",
            "handles": ["3"],
            "row_header": {"handle": "1"},
            "field_header": {"handle": "2"},
        }
        with self.assertRaisesRegex(ValueError, "原图来源"):
            physical_rows({"cells": [c]}, {"1", "2"})

    def test_target_ordinate_cannot_vote_for_its_own_curve(self):
        rows = [{"station_m": x, "y": {"m": x}, "z": {"m": x}} for x in range(3)]
        p = {"a": ("LINE", np.array([[0.0, 0.0], [3.0, 3.0]]))}
        self.assertFalse(
            witnesses(rows, {"XY": p}, 0.001)[0]["view_matches"]["XY"][0][
                "nonconstant_holdout_support"
            ]
        )

    def test_hidden_ordinate_cannot_affect_forecast(self):
        rows = [{"station_m": x, "y": {"m": x / 2}} for x in range(5)]
        paths = {"a": ("LINE", np.array([[0.0, 0.0], [4.0, 2.0]]))}
        original = project_without_target(rows, rows[2], paths, "y", 0.001)
        rows[2]["y"]["m"] = 10000.0
        self.assertEqual(original, project_without_target(rows, rows[2], paths, "y", 0.001))
        self.assertEqual(original, [{"handle": "a", "predicted_m": 1.0, "other_rows": 4}])

    def test_witness_family_retains_both_mirror_candidates(self):
        rows = [{"station_m": 1.0, "y": {"m": 0.5}, "z": {"m": 1.0}}]
        p = {
            s: ("LINE", np.array([[0.0, 0.0], [b, 1.0]]))
            for s, b in [("left", -0.5), ("right", 0.5)]
        }
        self.assertEqual(
            {r["drawn_side"] for r in witnesses(rows, {"YZ": p}, 0.001)[0]["view_matches"]["YZ"]},
            {-1, 1},
        )

    def test_fixed_ordinate_is_explicit_in_local_plane(self):
        f = {"axes": {"X": [0.001, 0.0, 0.0], "Y": [0.0, 0.001, 0.0]}}
        np.testing.assert_allclose(
            np.asarray(matrix(f, 2.0)) @ np.array([2000, 500, 0, 1]), [2, 0.5, 2, 1]
        )


if __name__ == "__main__":
    unittest.main()
