import sys
from pathlib import Path
import unittest
from unittest.mock import patch
import trimesh
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from geometry import quality

class QualityStatusTest(unittest.TestCase):
    def test_executed(self):
        q=quality(trimesh.creation.box())
        self.assertTrue(q['closed_verified'])
        self.assertTrue(q['topology']['vertex_manifold_checked'])
        self.assertTrue(q['topology']['self_intersection_checked'])
    def test_missing_dependency(self):
        with patch.dict(sys.modules,{'igl':None}):
            q=quality(trimesh.creation.box())
        self.assertEqual(q['verification_status'],'environment_blocked')
        self.assertFalse(q['closed_verified'])
        self.assertFalse(q['topology']['vertex_manifold_checked'])
        self.assertFalse(q['topology']['self_intersection_checked'])
    def test_partial_execution(self):
        from igl.copyleft import cgal
        with patch.object(cgal,'remesh_self_intersections',side_effect=RuntimeError('injected')):
            q=quality(trimesh.creation.box())
        self.assertEqual(q['verification_status'],'environment_blocked')
        self.assertTrue(q['topology']['vertex_manifold_checked'])
        self.assertFalse(q['topology']['self_intersection_checked'])
        self.assertFalse(q['closed_verified'])
