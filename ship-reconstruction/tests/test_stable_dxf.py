"""证据子集的派生 DXF 每次写出同一串字节（FB-09）。ezdxf 新建的文档带着时间、随机 GUID，CLASSES 段的次序每个进程还不一样；
同一个输入连跑两遍，文件就不同，记着它指纹的证据文件也就都不同。只用合成图。"""
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import ezdxf

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import independent_cli as cli                                            # noqa: E402
import stable_dxf                                                        # noqa: E402

WRITER = '''
import sys
import ezdxf, stable_dxf
doc = ezdxf.readfile(sys.argv[1])
derived = stable_dxf.new("R2018", units=doc.units)
derived.header["$INSBASE"] = doc.header["$INSBASE"]
layout = derived.modelspace()
for ent in doc.modelspace():
    if ent.dxftype() in ("LINE", "TEXT", "MTEXT", "LWPOLYLINE", "CIRCLE", "ARC", "POINT"):
        layout.add_foreign_entity(ent)
stable_dxf.saveas(derived, sys.argv[2])
'''
PLAIN = WRITER.replace("stable_dxf.new(", "ezdxf.new(").replace("stable_dxf.saveas(derived, ", "derived.saveas(")     # 对照：不经这个模块


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def source(path):
    """一张什么都有一点的合成图：文字、多行文字、线、圆、多段线、一个尺寸标注（它带出一个块和一个类）。"""
    doc = ezdxf.new("R2018", units=4)
    msp = doc.modelspace()
    msp.add_text("UNITS: m")
    msp.add_mtext("Vessel local axes X forward Y port Z up")
    for z in (0, 1):
        msp.add_line((0, 1, z), (3, 2, z))
    msp.add_circle((5, 5), 1)
    msp.add_lwpolyline([(0, 0), (1, 1), (2, 0)])
    msp.add_point((7, 7))
    msp.add_linear_dim(base=(0, 2), p1=(0, 0), p2=(3, 0)).render()
    doc.blocks.new("ALT")
    doc.saveas(path)
    return doc


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class StableDXFTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src_doc = source(self.root / "sheet.dxf")

    def write(self, code, name):
        p = subprocess.run([sys.executable, "-c", code, str(self.root / "sheet.dxf"), str(self.root / name)], cwd=SKILL / "scripts", capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return (self.root / name).read_bytes()

    def test_separate_processes_write_the_same_bytes(self):
        written = [self.write(WRITER, f"d{i}.dxf") for i in range(3)]
        self.assertEqual(written[0], written[1])
        self.assertEqual(written[1], written[2])
        self.assertGreater(len(written[0]), 1000)

    def test_without_this_module_every_run_writes_a_different_document(self):
        self.assertNotEqual(self.write(PLAIN, "p1.dxf"), self.write(PLAIN, "p2.dxf"))

    def test_the_written_document_reads_back_with_the_same_geometry_and_a_sorted_classes_section(self):
        path = self.root / "d.dxf"
        path.write_bytes(self.write(WRITER, "d.dxf"))
        back = ezdxf.readfile(path)
        wanted = ("LINE", "TEXT", "MTEXT", "LWPOLYLINE", "CIRCLE", "POINT")
        def lines(doc):
            return sorted((e.dxftype(), tuple(round(v, 9) for v in e.dxf.start), tuple(round(v, 9) for v in e.dxf.end)) for e in doc.modelspace() if e.dxftype() == "LINE")
        def texts(doc):
            return sorted((e.dxftype(), e.dxf.text) for e in doc.modelspace() if e.dxftype() in ("TEXT", "MTEXT"))
        self.assertEqual(lines(back), lines(self.src_doc))
        self.assertEqual(texts(back), texts(self.src_doc))
        self.assertEqual(sorted(e.dxftype() for e in back.modelspace()), sorted(e.dxftype() for e in self.src_doc.modelspace() if e.dxftype() in wanted))
        self.assertEqual(list(back.classes.classes), sorted(back.classes.classes))
        head = back.header
        self.assertEqual((head["$TDUCREATE"], head["$TDUPDATE"], head["$TDUUPDATE"]), (head["$TDUCREATE"],) * 3)                 # 修改时间是固定的那个值
        self.assertLess(abs(head["$TDUCREATE"] - 2451545.0), 1e-6)                                                            # 2000-01-01，不是存盘那一刻
        text = path.read_bytes().decode()                                                                                        # 读回时 ezdxf 会给两个 GUID 重新随机取值，所以要看文件里的原文
        guid = lambda name: text.split("$" + name + "\n", 1)[1].splitlines()[1]
        self.assertEqual(guid("VERSIONGUID"), guid("FINGERPRINTGUID"))
        self.assertEqual(guid("VERSIONGUID").count("-"), 4)

    def test_the_library_option_is_put_back_even_when_saving_fails(self):
        with self.assertRaises(AttributeError):
            stable_dxf.saveas(object(), self.root / "x.dxf")
        self.assertFalse(ezdxf.options.write_fixed_meta_data_for_testing)
        doc = stable_dxf.new("R2010")
        self.assertFalse(ezdxf.options.write_fixed_meta_data_for_testing)
        self.assertEqual(doc.dxfversion, "AC1024")

    def test_the_evidence_files_of_two_runs_on_the_same_input_are_identical(self):
        replay = module("evid04_replay", SKILL / "benchmarks" / "evid04" / "replay.py")
        base = self.root / "base"
        replay.fixture(base, "initial")
        req = base / "request.json"
        cli.seal_request(req)
        files = []
        for i in (1, 2):
            out = base / "result"                                     # 两遍用同一个路径：回执里即使写了路径也一样
            cli.run_request(req, out)
            self.assertTrue(cli.verify_output(out)["verified"])
            files.append({p.relative_to(out).as_posix(): sha(p) for p in sorted(out.rglob("*")) if p.is_file()})
            shutil.move(str(out), str(self.root / f"result{i}"))
        self.assertEqual(sorted(files[0]), sorted(files[1]))
        differing = sorted(k for k in files[0] if files[0][k] != files[1][k])
        self.assertEqual(differing, ["SHA256SUMS", "result.json"])       # 只剩运行记录：起止时间、耗时，和记着它的清单
        for name in ("subset-index.json", "model/receipt.json", "model/strict-surfaces/panel-evidence.json", "model/strict-surfaces/registration.json"):
            self.assertIn(name, files[0])
        first, second = (json.loads((self.root / f"result{i}" / "result.json").read_text(encoding="utf-8")) for i in (1, 2))
        self.assertEqual({k for k in first if first[k] != second.get(k)}, {"started_at", "finished_at", "duration_seconds"})


if __name__ == "__main__":
    unittest.main()
