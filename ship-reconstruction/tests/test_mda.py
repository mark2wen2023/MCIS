"""GEOM-11 的门禁正负对照。不读取后验夹具或历史验收结果。"""
from pathlib import Path
import sys
import unittest

import ezdxf
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mda


class DatumTests(unittest.TestCase):
    def setUp(self):
        self.points = np.array([[0., 0., 0.], [2., 0., 1.], [0., 3., 1.], [1., 1., 3.]])

    def test_asymmetric_three_dimensional_witness(self):
        result = mda.compare_points(self.points, self.points.copy())
        self.assertEqual(result["distributions"][0]["rank"], 3)
        self.assertEqual(max(result["residuals_m"]), 0.0)
        np.testing.assert_equal(result["approved_matrix"], np.eye(4))

    def test_rank_density_and_missing_correspondences(self):
        flat = self.points.copy()
        flat[:, 2] = 0
        for points in (flat, self.points * 0.0001, self.points[:3], self.points[[0, 1, 2, 1]],
                       self.points * [10000., 1., 1.]):
            with self.subTest(points=points.tolist()), self.assertRaises(ValueError):
                mda.compare_points(points, points)

    def test_mirror_scale_and_shear(self):
        for mat in (np.diag([-1., 1., 1.]), np.eye(3) * 0.99,
                    np.array([[1., 0.05, 0.], [0., 1., 0.], [0., 0., 1.]])):
            with self.subTest(matrix=mat.tolist()), self.assertRaisesRegex(ValueError, "镜像、缩放或剪切"):
                mda.compare_points(self.points, self.points @ mat)

    def test_small_rigid_fit_cannot_override_declared_registration(self):
        for shift, ok in ((0.9e-5, True), (1.1e-5, False)):
            target = self.points + [shift, 0, 0]
            if ok:
                self.assertLess(max(mda.compare_points(self.points, target)["residuals_m"]), 1e-5)
            else:
                with self.assertRaisesRegex(ValueError, "偏离"):
                    mda.compare_points(self.points, target)

    def make_review(self):
        docs, evidence, units, views = {}, {}, [], []
        frame_text = "FRAME: X FORWARD, Y PORT, Z UP. ORIGIN: AFT TRANSOM / CENTERLINE / BASELINE."
        doc = ezdxf.new("R2018")
        m = doc.modelspace()
        ref = m.add_text(frame_text, dxfattribs={"insert": [50, 60, 70]})
        pivot = m.add_text(mda.PIVOT)
        anchor = [m.add_text("EQUIPMENT sample" + str(i), dxfattribs={"insert": xyz.tolist()})
                  for i, xyz in enumerate(self.points[1:])]
        for i, name in enumerate(("source.dxf", "details.dxf", "archive.dxf")):
            key = f"e{i}"
            if i == 0:
                docs[name] = doc
                entities = [ref, pivot, *anchor]
            else:
                sheet = ezdxf.new("R2018")
                model = sheet.modelspace()
                entities = [model.add_text(frame_text)]
                for j, label in enumerate(["O", *[e.dxf.handle for e in anchor]]):
                    entities.append(model.add_text("PIVOT REGISTER " + label,
                                                   dxfattribs={"insert": self.points[j].tolist()}))
                docs[name] = sheet
            evidence[key] = dict(file=name, source_sha256=str(i)*64, handles=[e.dxf.handle for e in entities])
            units.append(dict(file=name, drawing_unit="m", evidence_ids=[key]))
            views.append(dict(file=name,evidence_ids=[key], drawing_to_vessel_4x4=np.eye(4).ravel().tolist()))
        return ({"review": dict(unit_confirmations=units, views=views,
                                coordinate_frame=dict(evidence_ids=list(evidence),
                                    origin_description="Aft transom / centerline / baseline"))}, docs, evidence)

    def test_installed_origin_is_not_text_position(self):
        req, docs, evidence = self.make_review()
        proof = mda.qualify(req, docs, evidence)
        self.assertEqual(proof["files"][proof["reference"]]["points"]["O"]["point_m"], [0, 0, 0])
        bound = mda.approval_material(proof)
        self.assertEqual(bound["policy"]["max_residual_m"], 1e-5)
        self.assertEqual(bound["files"][proof["reference"]]["frame_handle"], evidence["e0"]["handles"][0])

    def test_reject_ambiguous_or_uncited_control(self):
        for action in ("duplicate", "missing", "uncited", "unknown", "reflected", "wrong_origin", "contrary", "contrary_frame", "cited_contrary"):
            with self.subTest(action=action):
                req, docs, ev = self.make_review()
                panel = docs["details.dxf"]
                point = panel.entitydb[ev["e1"]["handles"][-1]]
                if action == "duplicate":
                    item = panel.modelspace().add_text(point.dxf.text)
                    ev["e1"]["handles"].append(item.dxf.handle)
                elif action == "missing":
                    panel.modelspace().delete_entity(point)
                elif action == "uncited":
                    panel.modelspace().add_mtext("FRAME: X AFT, Y PORT, Z UP.")
                elif action in ("contrary", "cited_contrary", "contrary_frame"):
                    message = ("FRAME: X AFT, Y STARBOARD, Z UP" if action == "contrary_frame"
                               else "DO NOT INSTALL plate IN VESSEL FRAME")
                    item = panel.modelspace().add_text(message)
                    if action == "cited_contrary":
                        ev["e1"]["handles"].append(item.dxf.handle)
                elif action == "unknown":
                    point.dxf.text = "PIVOT REGISTER AAAAAA"
                elif action == "reflected":
                    req["review"]["views"][1]["drawing_to_vessel_4x4"][0] = -1
                else:
                    req["review"]["coordinate_frame"]["origin_description"] = "Bow / centerline / baseline"
                with self.assertRaises(ValueError):
                    mda.qualify(req, docs, ev)

    def test_structural_mount_requires_all_source_sheets(self):
        witness = dict(files={"a": dict(sha256="1", installation={"plate":"AA"}),
                              "b": dict(sha256="2", installation={})})
        component = dict(id="plate", type="deck", asset="plate.ply", asset_sha256="3", issues=[],
                         geometry_status="research_geometry_verified", quality=dict(closed_verified=True),
                         sources=[dict(source_sha256=key, matrix=np.eye(4).tolist()) for key in ("1", "2")],
                         second_view_error_m=0.0, face_source={})
        manifest = dict(structure=dict(registered_components=[component]))
        entries, refused = mda.structural_entries(Path("."), manifest, witness, "vessel")
        self.assertFalse(entries)
        self.assertEqual(refused[0]["id"], "plate")
        witness["files"]["b"]["installation"]["plate"] = "BC"
        entries, refused = mda.structural_entries(Path("."), manifest, witness, "vessel")
        self.assertFalse(refused)
        self.assertEqual(entries[0]["evidence"]["installation_handles"], {"1":"AA", "2":"BC"})
        component["sources"][1]["matrix"][1][1] = -1
        entries, refused = mda.structural_entries(Path("."), manifest, witness, "vessel")
        self.assertFalse(entries)
        self.assertEqual(refused[0]["id"], "plate")


class MultiDrawingInterfaceTests(unittest.TestCase):
    def test_live_packet_requires_new_seal_and_publishes_only_verified_assembly(self):
        import json
        import shutil
        import tempfile
        import independent_cli as cli

        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "packet"
            shutil.copytree(root / "examples/rc1-synthetic", base)
            request_path = base / "request.json"
            packet = json.loads(request_path.read_bytes())
            review = packet["review"]
            ref_name = packet["inputs"]["files"][0]["path"]
            source = ezdxf.readfile(base / "inputs" / ref_name)
            annotations = list(source.modelspace().query("TEXT"))
            frame = next(e for e in annotations if mda.FRAME.fullmatch(e.dxf.text))
            pivot = next(e for e in annotations if e.dxf.text == mda.PIVOT)
            devices = [e for e in annotations if e.dxf.text.startswith("EQUIPMENT ")]
            ref_evidence = next(e for e in review["evidence_refs"] if frame.dxf.handle in e["handles"])
            ref_evidence["handles"] = [frame.dxf.handle, pivot.dxf.handle, *[e.dxf.handle for e in devices]]
            register = ezdxf.new("R2018")
            register.units = 6
            model = register.modelspace()
            unit = model.add_text("UNIT: m")
            axes = model.add_text(frame.dxf.text, dxfattribs={"insert": (100, 11, 12)})
            features = [model.add_text("COMMON DATUM O")]
            for device in devices:
                features.append(model.add_text("COMMON DATUM " + device.dxf.handle,
                                               dxfattribs={"insert": device.dxf.insert}))
            name = "independent-features.dxf"
            path = base / "inputs" / name
            register.saveas(path)
            row = {"path": name, "sha256": cli.sha256(path)}
            rows = packet["inputs"]["files"]
            rows.append(row)
            digest = cli.digest_json(sorted(rows, key=lambda r: r["path"]))
            packet["inputs"]["bundle_sha256"] = review["bound_bundle_sha256"] = digest
            review["evidence_refs"].extend([
                dict(file=name, evidence_id="sheet-frame", source_sha256=row["sha256"],
                     locator="frame and named controls", handles=[axes.dxf.handle, *[e.dxf.handle for e in features]]),
                dict(file=name, evidence_id="sheet-unit", source_sha256=row["sha256"], locator="units",
                     handles=[unit.dxf.handle])])
            review["views"].append(dict(review["views"][0], file=name, evidence_ids=["sheet-frame"]))
            review["unit_confirmations"].append(dict(review["unit_confirmations"][0], file=name,
                                                     evidence_ids=["sheet-unit"]))
            review["coordinate_frame"]["evidence_ids"].append("sheet-frame")
            # A correctly computed legacy approval of these exact inputs cannot enable GEOM-11.
            legacy_review = {k: v for k, v in review.items() if k != "approval_sha256"}
            review["approval_sha256"] = cli.digest_json(dict(bundle_sha256=digest, review=legacy_review,
                                                             execution=cli.review_execution(packet)))
            cli.write_json(request_path, packet)
            with self.assertRaisesRegex(ValueError, "approval_sha256"):
                cli.inspect_inputs(request_path, packet)
            seal = cli.seal_request(request_path)
            out = Path(tmp) / "first"
            result = cli.run_request(request_path, out)
            self.assertEqual(result["assembly"]["status"], "research_demo", result)
            self.assertFalse(result["formal_calculation_authorized"])
            self.assertTrue(cli.verify_output(out)["verified"])
            index = json.loads((out / "mda/registration.json").read_bytes())
            self.assertEqual(index["approval_sha256"], seal["approval_sha256"])
            self.assertEqual(index["registration"]["files"][name]["fit"]["distributions"][0]["rank"], 3)
            local = json.loads((out / "s6/manifest.json").read_bytes())["hull"]["asset"]
            self.assertEqual(local["coordinates"]["reference_frame"], "local_hull")
            self.assertEqual(local["sha256"], index["fixed_assets"][0]["sha256"])
            self.assertEqual({r["path"] for r in result["assets"] if r["path"].startswith("mda/")},
                             {"mda/assembly.glb", "mda/articulation.json", "mda/registration.json"})
            (out / "mda/assembly.glb").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "指纹"):
                cli.verify_output(out)
