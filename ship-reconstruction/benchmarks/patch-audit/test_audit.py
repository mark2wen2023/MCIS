import unittest
from pathlib import Path
import importlib.util

import numpy as np
from shapely import Polygon
import trimesh

spec=importlib.util.spec_from_file_location("patch_audit",Path(__file__).with_name("run.py"))
qa=importlib.util.module_from_spec(spec)
spec.loader.exec_module(qa)


def segments(*rows):
    return np.asarray(rows,dtype=float)


class BoundaryChecks(unittest.TestCase):
    def test_interiors_cross_in_projection_but_different_depth(self):
        a=segments([[-2,0,0],[2,0,0]])
        b=segments([[0,1,-2],[0,1,2]])
        self.assertEqual(qa.segment_distances(a,b).item(),1)

    def test_parallel_disjoint_and_touching(self):
        a=segments([[0,0,0],[2,0,0]])
        b=segments([[3,0,0],[4,0,0]],[[2,0,0],[3,1,0]])
        np.testing.assert_allclose(qa.segment_distances(a,b),[[1,0]])

    def test_partial_collinear_overlap_is_not_equal_endpoint_pair(self):
        def data(a):
            return segments(a),[{"doc:AA"}],None,None,None,Polygon()
        row=qa.pair_summary(data([[0,0,0],[2,0,0]]),data([[3,0,0],[1,0,0]]),2e-5)
        self.assertEqual(row["coincident_edge_count"],0)
        self.assertEqual(row["collinear_edge_intervals"][0]["length_m"],1)
        self.assertFalse(row["physical_seam_approved"])

    def test_spatially_overlapping_sheets_cannot_supply_unique_halfbreadth(self):
        mesh=trimesh.Trimesh(vertices=[[0,0,0],[1,0,0],[0,0,1],[0,1,0],[1,1,0],[0,1,1]],
                             faces=[[0,1,2],[3,4,5]],process=False)
        records,ambiguity=qa.residuals((mesh,qa.footprint(mesh)[1]),[
            {"handle":"a","use":"holdout","points_m":[[.25,0,.25]]}],1e-5)
        self.assertEqual(ambiguity,1)
        self.assertIsNone(records["a",0])

    def test_holdout_curve_partition_precedes_candidate_coverage(self):
        old={(h,n):.5 for h in ("A","B","C") for n in range(3)}
        for n in range(3):old["A",n]=None
        new={k:(.1 if v is not None else None) for k,v in old.items()}
        decision=qa.score(old,new,.001)
        self.assertTrue(decision["research_candidate_improvement"])
        self.assertEqual(decision["paired"]["confirmation"]["handles"],["B"])
        new["B",0]=None
        self.assertFalse(qa.score(old,new,.001)["research_candidate_improvement"])

if __name__=="__main__":
    unittest.main()
