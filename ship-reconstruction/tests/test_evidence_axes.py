from pathlib import Path
import sys
import unittest
import ezdxf

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from evidence_axes import primitives,ruler_candidates,frame_axes,chainage


class NativeScale(unittest.TestCase):
    def make(self, labels, native=True):
        doc=ezdxf.new();m=doc.modelspace()
        for y in (3,4):m.add_line((10,y),(70,y))
        if native:
            for x in (10,12,14,16,30,50,70):m.add_line((x,3),(x,4))
        for x,text in labels:m.add_text(text,dxfattribs={"insert":(x,4.1),"height":1})
        return ruler_candidates(*primitives(doc))

    def test_native_printed_scale(self):
        items=self.make([(30,"1ft"),(50,"2ft"),(70,"3ft")])
        self.assertEqual(len(items),1)
        self.assertAlmostEqual(items[0]["scale_m_per_unit"],.3048/20)
        self.assertEqual(items[0]['authority'],'scale_bar_only')

    def test_subdivided_interval_and_different_unit(self):
        doc=ezdxf.new()
        layout=doc.modelspace()
        for y in (0,1):
            layout.add_line((0,y),(48,y))
        for x in [*range(13),24,36,48]:
            layout.add_line((x,0),(x,1))
        for x,label in [(12,"12in"),(24,"1ft"),(36,"2ft"),(48,"3ft")]:
            layout.add_text(label,dxfattribs={"insert":(x,1.1),"height":1})
        bar,=ruler_candidates(*primitives(doc))
        self.assertEqual(bar["interval_checks"][0]["interval_count"],12)
        self.assertAlmostEqual(bar["scale_m_per_unit"],.0254)

    def test_bad_intermediate_or_no_ticks(self):
        self.assertFalse(self.make([(30,"1ft"),(50,"2.5ft"),(70,"3ft")]))
        self.assertFalse(self.make([(30,"1ft"),(50,"2ft"),(70,"3ft")],False))

    def test_piecewise_grid_independent_marks(self):
        law=(3,7,.8,.4)
        nums=list(range(11))
        notes=[dict(text=str(n),x=10+100*chainage(n,law)-1,y=0,height=2,handle=f"t{n}") for n in nums]
        ticks={(3,5):[(10+100*chainage(n,law),f"l{n}") for n in nums]}
        good,=frame_axes(notes,ticks,law)
        self.assertAlmostEqual(good["paper_units_per_m"],100)
        ticks[(3,5)][5]=(ticks[(3,5)][5][0]+1,"moved")
        self.assertFalse(frame_axes(notes,ticks,law))


if __name__=="__main__":unittest.main()
