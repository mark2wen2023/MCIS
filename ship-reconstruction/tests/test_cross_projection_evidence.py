import sys
import unittest
from pathlib import Path

import ezdxf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from s2lib import cad, projection_evidence


class OrthographicEvidence(unittest.TestCase):
    def drawings(self, scale=1, shift=0, section=True, second_body=False, unaligned=False):
        doc = ezdxf.new()
        model = doc.modelspace()
        def point(x,y):
            return x*scale+shift,y*scale+shift
        def stroke(a,b):
            model.add_line(point(*a),point(*b))
        stations=[0,10,20,30,40]
        breadths=[2,4,6,4.5,3]
        keels=[5,2,1,2.7,4.2]
        for i,(x,half,keel) in enumerate(zip(stations,breadths,keels)):
            stroke((x,keel),(x,10))
            stroke((x,50-half),(x,50+half))
            if i:
                previous=stations[i-1]
                for sign in (1,-1):
                    stroke((previous,50+sign*breadths[i-1]),(x,50+sign*half))
                stroke((previous,keels[i-1]),(x,keel))
            if section:
                for centre in ([80,110] if second_body else [80]):
                    deck=10 if not unaligned else 25
                    for side in (-1,1):
                        stroke((centre,keel),(centre+side*half,deck))
        data=cad.read(doc)
        l,b=point(0,min(keels));r,t=point(40,10)
        source={"source_sha256":"a"*64,"insertion_units_code":0}
        profile=dict(region_id="anonymous",bounds=[l,b,r,t],
                     view_type_candidates=[dict(view="XZ",basis="ordinal_geometry_evidence")])
        view=dict(source_sha256=source["source_sha256"],layouts=[dict(layout="Model",regions=[profile])])
        return data,source,view

    def test_station_correspondence_preserves_reference_handles_at_different_scales(self):
        for scale,shift in ((1,0),(.001,250),(25.4,-4250)):
            with self.subTest(scale=scale):
                data,inv,doc=self.drawings(scale,shift)
                run=projection_evidence.supplement(data,inv,doc)
                self.assertEqual({r["view"] for r in run["recovered"]},{"XY","YZ"})
                self.assertFalse(run["metric_authorization"])
                actual_handles={c["instance"] for c in data["curves"]}
                for region in doc["layouts"][0]["regions"][1:]:
                    self.assertLessEqual(set(region["seed_handles"]),actual_handles)
                    self.assertEqual(region["evidence"]["matched_sections"],5)
                    self.assertFalse(region["coordinate_registration_candidates"])
                self.assertFalse(projection_evidence.supplement(data,inv,doc)["recovered"])

    def test_symmetric_outlines_alone_do_not_establish_projection(self):
        data,inv,doc=self.drawings(section=False)
        self.assertFalse(projection_evidence.supplement(data,inv,doc)["recovered"])

    def test_nonunique_section_or_wrong_projection_elevation_holds(self):
        for opts in (dict(second_body=True),dict(unaligned=True)):
            with self.subTest(opts=opts):
                data,inv,doc=self.drawings(**opts)
                self.assertFalse(projection_evidence.supplement(data,inv,doc)["recovered"])

    def test_source_binding(self):
        data,inv,doc=self.drawings()
        inv["source_sha256"]="b"*64
        with self.assertRaises(ValueError):
            projection_evidence.supplement(data,inv,doc)
