"""Scale and semantics regression for fragmented CAD layout partitioning.

The limits are deliberately generous for CI; record quantitative timings
separately rather than treating a synthetic benchmark as the Gunnerus result.
"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from s2lib import view_registration


def sparse_fixture(n):
    # Each LINE instance is distinct, despite identical record structure.
    # A real CAD title fixes text height so scene span does not inflate radius.
    return {
        "curves": [
            {"layout": "Model", "instance": f"L{i:05d}", "type": "LINE",
             "samples": [[50.0 * i, 0.0, 0.0], [50.0 * i + 10, 0.0, 0.0]]}
            for i in range(n)
        ],
        "texts": [{"layout": "Model", "instance": "T", "p": [0, 50, 0],
                   "height": 1.0, "baseline": [1, 0, 0], "n": "misc", "text": "misc"}],
        "leaders": [], "arrowheads": [], "native": [],
    }


class PartitionPerformance(unittest.TestCase):
    def test_large_disjoint_bbox_index_returns_all_components(self):
        boxes = [[i * 10.0, 0.0, i * 10.0 + 1.0, 1.0] for i in range(15000)]
        start = time.monotonic()
        components = view_registration._bbox_components(boxes, 0.01)
        elapsed = time.monotonic() - start
        self.assertEqual(len(components), len(boxes))
        self.assertEqual(components[0], [0])
        self.assertEqual(components[-1], [len(boxes) - 1])
        self.assertLess(elapsed, 5.0, f"sparse bbox indexing took {elapsed:.2f}s")

    def test_many_exactly_parallel_rulings_are_deduplicated(self):
        # A DXF drawing may encode hundreds of equal-direction station lines.
        # Recomputing the same family once per line is unnecessary and costly.
        n = 350
        rows = []
        for i in range(n):
            y = 0.5 * i
            rows.append({"instance": f"s{i}", "types": ["LINE"],
                         "records": [{"samples": [[0, y, 0], [20, y, 0]]}],
                         "bounds": [0, y, 20, y]})
        start = time.monotonic()
        families = view_registration._parallel_line_families(
            rows, cutoff=1, height=1, layout_bounds=[0, 0, 100, n * .8])
        elapsed = time.monotonic() - start
        self.assertEqual(len(families), 1)
        self.assertEqual(len(families[0][0]), n)
        self.assertLess(elapsed, 5.0, f"350 parallel rulings took {elapsed:.2f}s")

    def test_bbox_components_keep_overlaps_but_separate_distant_boxes(self):
        boxes = [[0, 0, 1, 1], [1.01, 0, 2, 1], [50, 0, 51, 1],
                 [51.03, 0, 52, 1], [100, 0, 101, 1]]
        result = view_registration._bbox_components(boxes, .05)
        self.assertEqual(result, [[0, 1], [2, 3], [4]])

    def test_mixed_entity_membership_preserves_unassigned_handles(self):
        data = sparse_fixture(400)
        result = view_registration.partition(data, {"source_sha256": "perf-fixture"})[0]
        self.assertEqual(result["layout"], "Model")
        # No local view is trustworthy: rejecting the candidate is intentional.
        self.assertEqual(result["regions"], [])
        self.assertEqual(result["unassigned_handles"], ["T"])
        self.assertFalse(result["drawing_frame_handles"])

    def test_sparse_6000_line_layout_has_bounded_runtime(self):
        start = time.monotonic()
        result = view_registration.partition(sparse_fixture(6000), {"source_sha256": "perf-fixture"})
        elapsed = time.monotonic() - start
        self.assertEqual(len(result), 1)
        self.assertFalse(result[0]["regions"])
        self.assertLess(elapsed, 8.0, f"6000-line layout took {elapsed:.2f}s")


if __name__ == "__main__":
    unittest.main()
