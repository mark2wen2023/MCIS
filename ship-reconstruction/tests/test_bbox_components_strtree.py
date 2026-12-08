import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from s2lib.view_registration import _bbox_components, _bbox_components_reference


class BBoxSTRtreeEquivalence(unittest.TestCase):
    def assert_same_components(self, boxes, radius):
        ref_stats, tree_stats = {}, {}
        expected = _bbox_components_reference(boxes, radius, ref_stats)
        actual = _bbox_components(boxes, radius, tree_stats)
        self.assertEqual(actual, expected)
        self.assertEqual(tree_stats["actual_intersections"], ref_stats["actual_intersections"])
        self.assertEqual(tree_stats["union_merges"], ref_stats["union_merges"])
        self.assertEqual(tree_stats["component_count"], ref_stats["component_count"])
        self.assertLessEqual(tree_stats["candidate_comparisons"], ref_stats["candidate_comparisons"])
        self.assertLessEqual(tree_stats["gap_predicate_evaluations"], tree_stats["candidate_comparisons"])
        self.assertEqual(tree_stats["candidate_pairs_returned"], tree_stats["candidate_comparisons"])
        self.assertEqual(tree_stats["input_boxes"], len(boxes))
        return tree_stats

    def test_seeded_random_box_sets_match_reference(self):
        for seed in range(6):
            rng = random.Random(seed + 20261128)
            boxes = []
            for _ in range(300):
                x, y = rng.uniform(-50, 50), rng.uniform(-50, 50)
                boxes.append([x, y, x + rng.random() * 4, y + rng.random() * 4])
            with self.subTest(seed=seed):
                self.assert_same_components(boxes, 1.25)

    def test_dense_boxes_match_reference_and_count_merges(self):
        rng = random.Random(44)
        boxes = []
        for _ in range(240):
            x, y = rng.uniform(0, 12), rng.uniform(0, 12)
            boxes.append([x, y, x + rng.uniform(1, 4), y + rng.uniform(1, 4)])
        stats = self.assert_same_components(boxes, 1.0)
        self.assertGreater(stats["actual_intersections"], 0)
        self.assertEqual(stats["union_merges"], len(boxes) - stats["component_count"])

    def test_sparse_boxes_match_reference_and_prune_comparisons(self):
        boxes = [[i * 20.0, (i % 7) * 13.0, i * 20.0 + 1, (i % 7) * 13.0 + 1]
                 for i in range(2500)]
        stats = self.assert_same_components(boxes, 0.25)
        self.assertEqual(stats["candidate_comparisons"], 0)

    def test_long_thin_boxes_match_reference_and_prune_x_sweep(self):
        boxes = [[0.0, i * 0.25, 10000.0, i * 0.25 + 0.05] for i in range(1200)]
        ref_stats = {}
        _bbox_components_reference(boxes, 0.2, ref_stats)
        stats = self.assert_same_components(boxes, 0.2)
        self.assertLess(stats["candidate_comparisons"], ref_stats["candidate_comparisons"] / 100)

    def test_nested_boxes_match_reference(self):
        boxes = [[i * 0.1, i * 0.1, 100.0 - i * 0.1, 100.0 - i * 0.1]
                 for i in range(300)]
        stats = self.assert_same_components(boxes, 0.0)
        self.assertEqual(stats["component_count"], 1)
        self.assertEqual(stats["actual_intersections"], len(boxes) * (len(boxes) - 1) // 2)

    def test_degenerate_touching_and_exact_radius_pairs(self):
        boxes = [[0, 0, 0, 5], [0, 5, 0, 8], [1, 0, 1, 8],
                 [3, 0, 3, 8], [8, 0, 8, 1], [8.5, 0, 9, 1]]
        self.assert_same_components(boxes, 0.0)
        stats = self.assert_same_components(boxes, 0.5)
        self.assertGreaterEqual(stats["gap_matches"], stats["actual_intersections"])

    def test_empty_and_fallback_inputs_keep_reference_semantics(self):
        stats = {}
        self.assertEqual(_bbox_components([], 1.0, stats), [])
        self.assertEqual(stats["component_count"], 0)
        boxes = [[0, 0, 1, 1], [2, 2, 3, 3]]
        stats = {}
        self.assertEqual(_bbox_components(boxes, float("inf"), stats),
                         _bbox_components_reference(boxes, float("inf")))
        self.assertEqual(stats["backend"], "sweep_reference_fallback")


if __name__ == "__main__":
    unittest.main()
