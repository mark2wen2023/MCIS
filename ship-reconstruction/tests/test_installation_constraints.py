"""基于简单合成 CAD，直接核对多图安装资格的证据图。"""
from pathlib import Path
import sys
import unittest

import ezdxf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from installation_constraints import collect


class EngineeringConstraintTests(unittest.TestCase):
    def fixture(self):
        docs, refs, views = {}, {}, []
        for number, name in enumerate(("plan.dxf", "profile.dxf")):
            doc = ezdxf.new("R2018")
            doc.units = 6
            model = doc.modelspace()
            for i, (x,y) in enumerate(((-1,-1),(4,-1),(4,3),(-1,3))):
                model.add_text(f"CONTROL C{i} X={x} Y={y} Z=0 m",dxfattribs={"insert":(x,y)})
            model.add_lwpolyline([(0,0),(3,0),(3,2),(0,2)],close=True)
            model.add_text("PART TEST12 deck",dxfattribs={"insert":(1,1)})
            positive = model.add_text("INSTALL TEST12 IN VESSEL FRAME",dxfattribs={"insert":(5,5)})
            key = f"view{number}"
            refs[key] = dict(file=name,source_sha256=str(number)*64,handles=[positive.dxf.handle])
            views.append(dict(file=name,evidence_ids=[key]))
            docs[name]=doc
        return dict(review=dict(views=views,coordinate_frame=dict(evidence_ids=list(refs)))),docs,refs

    def test_source_edges_and_explicit_target_conflicts(self):
        for message in ("TEST12 must not be mounted", "禁止安装 TEST12", "TEST12 待拆除",
                        "OPTIONAL: TEST12", "TEST12 FOR LOCAL DETAIL ONLY"):
            with self.subTest(message=message):
                req,docs,refs=self.fixture()
                note=docs["plan.dxf"].modelspace().add_mtext(message)
                graph=collect(req,docs,refs)
                row=next(n for n in graph["blocking"] if n["instance"]==note.dxf.handle)
                self.assertEqual(row["targets"],["test12"])
                self.assertEqual(row["file"], "plan.dxf")
                self.assertEqual(row["source_sha256"],"0"*64)
                self.assertFalse(row["reviewed"])
                self.assertEqual(graph["component_constraint_decisions"]["test12"]["status"],"hold")

    def test_other_id_and_procurement_note_do_not_withhold_named_asset(self):
        req,docs,refs=self.fixture()
        docs["plan.dxf"].modelspace().add_text("EXTRA17 SHALL NOT BE INSTALLED")
        docs["plan.dxf"].modelspace().add_text("REMOVE ALL BURRS BEFORE INSTALLATION")
        graph=collect(req,docs,refs)
        self.assertFalse(graph["blocking"])
        self.assertTrue(any(n["resolution"]=="other_component" and n["targets"]==["extra17"]
                            for n in graph["notes"]))

    def test_revision_disagreement_on_shared_part(self):
        req,docs,refs=self.fixture()
        for name,rev in (("plan.dxf","REV B"),("profile.dxf","REV C")):
            docs[name].modelspace().add_text(rev)
        graph=collect(req,docs,refs)
        decision=next(n for n in graph["blocking"] if n["kind"]=="revision_conflict")
        self.assertEqual({r["file"] for r in decision["sources"]},set(docs))
        self.assertEqual(decision["targets"],["test12"])

    def test_explicit_handle_link_to_boundary_without_component_name(self):
        req,docs,refs=self.fixture()
        model=docs["plan.dxf"].modelspace()
        note=model.add_mtext("TO BE DISMANTLED",dxfattribs={"insert":(10,12)})
        leader=model.add_leader([(0,1),(8,12),(10,12)])
        leader.dxf.annotation_handle=note.dxf.handle
        graph=collect(req,docs,refs)
        item=next(n for n in graph["blocking"] if n.get("handle")==note.dxf.handle)
        self.assertEqual(item["targets"],["test12"])
        self.assertEqual(item["leaders"][0]["handles"],[leader.dxf.handle])
        self.assertEqual(item["leaders"][0]["method"],"native_leader")

    def test_unresolved_target_cannot_authorize_component(self):
        req,docs,refs=self.fixture()
        docs["profile.dxf"].modelspace().add_text("此处禁止安装")
        graph=collect(req,docs,refs)
        self.assertTrue(any(n["resolution"]=="unresolved_scope" for n in graph["blocking"]))

    def test_unknown_disposition_with_note_label_requires_review(self):
        for content in ("NOTE TEST12", "TEST12 图示待研究", "NOTE: isolate TEST12 for review"):
            with self.subTest(content=content):
                req,docs,refs=self.fixture()
                docs["plan.dxf"].modelspace().add_text(content)
                graph=collect(req,docs,refs)
                self.assertTrue(any(n["text"]==content and n["kind"]=="unresolved_component_note"
                                    for n in graph["blocking"]))

    def test_standalone_component_label_and_dimension_are_informative(self):
        req,docs,refs=self.fixture()
        for content in ("TEST12", "COMPONENT ID: TEST12", "TEST12 THICKNESS 6 mm", "TEST12 标注高度采用米；图幅为 A4", "TEST12 ELEVATION SHOWN IN METRES"):
            docs["plan.dxf"].modelspace().add_text(content)
        self.assertFalse(collect(req,docs,refs)["blocking"])

    def test_nested_insert_attribute_is_an_instance_source(self):
        req,docs,refs=self.fixture()
        doc=docs["plan.dxf"]
        doc.blocks.new("NOTES")
        layer=doc.blocks.new("DETAILS")
        child=layer.add_blockref("NOTES",(2,3))
        attribute=child.add_attrib("INSTALL_STATUS","禁止安装 TEST12",(2,3))
        parent=doc.modelspace().add_blockref("DETAILS",(20,30))
        graph=collect(req,docs,refs)
        item=next(n for n in graph["blocking"] if n.get("handle")==attribute.dxf.handle)
        self.assertEqual(item["instance"],"/".join((parent.dxf.handle,child.dxf.handle,attribute.dxf.handle)))
        self.assertEqual(item["attribute_tag"],"INSTALL_STATUS")
        self.assertEqual(item["resolution"],"conflict_with_assembly")
