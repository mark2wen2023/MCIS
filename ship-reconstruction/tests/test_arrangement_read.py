"""读布置图（arrangelib/extract.py、scripts/arrangement_read.py）的测试：只用现场生成的合成图（tests/synth_ga.py）和合成船壳。"""
import json
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

import ezdxf
import numpy as np

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))
import synth_ga as G                                                           # noqa: E402
from arrangelib import crosscheck                                              # noqa: E402
from arrangelib.extract import read                                            # noqa: E402
from arrangelib.hullq import Hull                                              # noqa: E402
from arrangement import check_plan, check_views                                # noqa: E402
import arrangement_find as F                                             # noqa: E402

PY = sys.executable


def weak_kinds(out):
    return [w.split(":")[0] for w in out["weak"]]


class ReadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        G.write_hull(self.dir / "hull.glb")
        self.hull = Hull(self.dir / "hull.glb")

    def tearDown(self):
        self.tmp.cleanup()

    def drawing(self, **kw):
        path = self.dir / "ga.dxf"
        if path.exists():
            path.unlink()
        made = G.write_drawing(path, **kw)
        self.handles = made["handles"]
        return path, made["truth"]

    def check(self, truth, out, copies=1, levels=True, walls=True, upto=999):
        """读出来的对真值：肋位表、比例、各视图的坐标架、高度线、横向边界线、舱室名。"""
        S, sx = truth["scale"], -1.0 if truth["flip"] else 1.0
        want = truth["frames"]
        for got, w in zip(out["frames"]["ranges"], want):
            for g, e in zip(got, w):
                self.assertAlmostEqual(g, e, places=3)
        self.assertEqual(len(out["frames"]["ranges"]), len(want))
        self.assertAlmostEqual(out["frames"]["x0"], truth["x0"], places=3)           # 船体坐标的原点在 0 号肋位
        self.assertAlmostEqual(out["units_per_m"], S, delta=0.01 * S)
        profiles = [v for v in out["views"].values() if v["axes"] == "xz"]
        plans = [v for v in out["views"].values() if v["axes"] == "xy"]
        self.assertEqual((len(profiles), len(plans)), (copies, copies))
        for views, key in ((profiles, "profile"), (plans, "plan")):
            for k, v in enumerate(views):
                ox, oy = truth["views"][key]
                dy = sx * k * 30.0 * S
                self.assertAlmostEqual(v["origin"][0], ox, delta=0.05 * S)
                self.assertAlmostEqual(v["origin"][1] - dy, oy, delta=0.05 * S)
                self.assertIs(v["flip"], truth["flip"])
        levels = [(l["z"], l["x_m"], [n["text"] for n in l["names"]]) for l in out["candidates"]["levels"]]
        for z, x0, x1, name in (truth["levels"] if levels else []):
            hit = [l for l in levels if abs(l[0] - z) < 0.01 and abs(l[1][0] - x0) < 0.05 and abs(l[1][1] - x1) < 0.05]
            self.assertTrue(hit, (z, x0, x1, name, levels))
            self.assertIn(name, [n for l in hit for n in l[2]])
        walls = sorted({w["frame"] for w in out["candidates"]["transverses"] if "z_m" in w} - {None})   # 尾端面那一道没有肋位号，不算
        if walls:                                                  # 没有船壳时不读横向边界线
            self.assertEqual(walls, [w for w in truth["wall_frames"] if w <= upto])   # 只有数字处有位置时，最后一个数字以外的边界线归不了肋位
        plan_walls = {w["frame"] for w in out["candidates"]["transverses"] if "y_m" in w}
        if plan_walls:
            self.assertTrue(set(G.PLAN_WALLS + G.HOLD_WALLS) <= plan_walls, plan_walls)
        names = [n for n in out["candidates"]["names"] if "x_range" in n]
        self.assertNotIn("HP200x10", [n["text"] for n in names])                 # 型材的规格不当舱室名
        for text, a, b, _ in (n for n in G.NAMES if walls and n[2] <= upto):   # 右边的边界线归不了肋位的舱室没有范围
            hit = [n for n in names if n["text"] == text and abs(n["x_range"][0] - G.frame_x(a)) < 0.05 and abs(n["x_range"][1] - G.frame_x(b)) < 0.05]
            self.assertTrue(hit, (text, [(n["text"], n.get("x_range")) for n in names]))
        for k in ("ruler_not_found", "scale_not_found", "ruler_inconsistent", "view_kind_unknown"):
            self.assertNotIn(k, weak_kinds(out))

    def test_plain(self):
        path, truth = self.drawing()
        self.check(truth, read(path, "ga", self.hull))

    def test_scale_and_offset(self):
        path, truth = self.drawing(scale=500.0, origin=(412760.4, 960315.6))
        self.check(truth, read(path, "ga", self.hull))

    def test_two_copies(self):
        path, truth = self.drawing(copies=2)
        self.check(truth, read(path, "ga", self.hull), copies=2)

    def test_ticks_on_label_side(self):
        path, truth = self.drawing(ticks="down")
        self.check(truth, read(path, "ga", self.hull))

    def test_labels_only(self):
        path, truth = self.drawing(ticks="none")
        out = read(path, "ga", self.hull)
        self.check(truth, out, upto=75)
        self.assertIn("ruler_ticks_missing", weak_kinds(out))
        self.assertEqual(out["views"]["profile_1"]["frame_range"][1], 75)      # 最后一个数字以外的肋位没有位置

    def test_no_spacing_notes(self):
        path, truth = self.drawing(notes=False)
        out = read(path, "ga", self.hull)
        self.check(truth, out)
        self.assertEqual(out["scale_basis"], "hull")
        self.assertIn("scale_assumed_from_hull", weak_kinds(out))

    def test_centered_labels(self):
        path, truth = self.drawing(align="center")
        self.check(truth, read(path, "ga", self.hull))

    def test_bow_to_left(self):
        path, truth = self.drawing(mirror=True)
        self.check(truth, read(path, "ga", self.hull))

    def test_frames_before_zero(self):
        path, truth = self.drawing(first_frame=-5)
        self.check(truth, read(path, "ga", self.hull))

    def test_ticks_drawn_twice(self):
        path, truth = self.drawing(dup_ticks=True)
        self.check(truth, read(path, "ga", self.hull))

    def test_ticks_missing_in_the_middle_of_a_ruler(self):
        # 俯视图那把尺：三个数字（15、20、25）旁边的刻度线都没有，中间又隔一根缺一根，肋距还在这段里变了（20 号起 0.6 变 0.5）。
        # 只按两个数字之间等分来编号会错开一格（位置是对的，号错了），有的刻度线还认领不到：要按合并后的肋位表重新对号、把没认领的认回来
        path, truth = self.drawing(drop_ticks=(11, 13, 15, 17, 19, 20, 22, 24, 25, 26, 28))
        out = read(path, "ga", self.hull)
        self.check(truth, out)
        self.assertNotIn("ruler_local_mismatch", weak_kinds(out))
        plan = next(r for r in out["rulers"] if r["kind"] == "plan")
        got = {t["frame"]: (t["x"] - truth["views"]["plan"][0]) / truth["scale"] for t in plan["ticks"]}
        self.assertEqual([f for f in sorted(got) if 10 <= f <= 30], [10, 12, 14, 16, 18, 21, 23, 27, 29, 30])
        for f in (12, 14, 16, 18, 21, 23, 27, 29):
            self.assertAlmostEqual(got[f], G.frame_x(f), places=3)
        self.assertEqual({t["handle"] for t in plan["ticks"] if t["frame"] in (16, 18, 21, 23)},
                         {self.handles[f"c0_p{f}"] for f in (16, 18, 21, 23)})                        # 对上的还是图上那几根刻度线
        guessed = [w for w in out["weak"] if w.startswith("frames_interpolated")]
        self.assertEqual(len(guessed), 1)
        for f in (11, 13, 20, 25):                                                     # 缺的照旧报成推出来的
            self.assertIn(f"{f}（", guessed[0])

    def test_labels_every_ten(self):
        path, truth = self.drawing(label_step=10)
        self.check(truth, read(path, "ga", self.hull))

    def test_drawing_in_meters(self):
        path, truth = self.drawing(scale=1.0)
        self.check(truth, read(path, "ga", self.hull))

    def test_cited_handles_exist(self):
        path, truth = self.drawing()
        out = read(path, "ga", self.hull)
        doc = ezdxf.readfile(str(path))
        cited = list(out["frames"]["source"]["handles"])
        for v in out["views"].values():
            cited += v["source"]["handles"]
        for key in ("levels", "transverses", "names"):
            for row in out["candidates"][key]:
                cited += [row["handle"]] if "handle" in row else []
                cited += row.get("text_handles", [])
                cited += [h for g in row.get("handles", []) for h in (g if isinstance(g, list) else [g])]
        missing = sorted({h for h in cited if doc.entitydb.get(h) is None})
        self.assertEqual(missing, [])
        shown = [doc.entitydb.get(h) for h in out["frames"]["source"]["handles"]]
        self.assertTrue(all(e is not None for e in shown))
        self.assertIn("肋距s=600mm", [getattr(e.dxf, "text", None) for e in shown])

    def test_cell_bounds_only_from_spanning_lines(self):
        path, truth = self.drawing()
        names = {n["text"]: n for n in read(path, "ga", self.hull)["candidates"]["names"] if "x_range" in n}
        self.assertEqual(names["货舱"]["z_range"], [0.9, 4.2])               # 内底线、甲板线都横贯货舱这个格子
        self.assertEqual(names["货舱"]["z_from"], ["line", "line"])
        self.assertEqual(names["机舱"]["z_from"], ["baseline", "line"])       # 内底线没有伸到机舱这个格子下面：下界不是图上的线
        self.assertAlmostEqual(names["尾尖舱"]["z_range"][0], 0.0, places=4)         # 取船壳的底和顶
        self.assertAlmostEqual(names["尾尖舱"]["z_range"][1], float(self.hull.hi[2]), places=4)
        self.assertEqual(names["尾尖舱"]["z_from"], ["baseline", "hull_top"])
        self.assertEqual(sum(len(g) for g in names["尾尖舱"]["handles"]), 2)          # 只引用两道边界线，擦不到这个格子的高度线不引用

    def test_without_hull(self):
        path, truth = self.drawing()
        out = read(path, "ga")
        self.check(truth, out, levels=False, walls=False)                       # 没有船壳时侧视图的上界只是按最稀的一带划的，高度线、横向边界线、舱室范围都不保证
        self.assertIn("hull_not_given", weak_kinds(out))

    def test_table_numbers_are_not_a_ruler(self):
        path, truth = self.drawing(distractors=True)
        out = read(path, "ga", self.hull)
        self.check(truth, out)
        self.assertEqual(sorted(v["axes"] for v in out["views"].values()), ["xy", "xz"])

    def test_mirrored_texts(self):
        path, truth = self.drawing(mirror_text=True)
        out = read(path, "ga", self.hull)
        self.check(truth, out)
        self.assertGreater(out["unmirrored_texts"], 20)

    def test_no_axis_labels(self):
        path, truth = self.drawing(axis_labels=False)
        out = read(path, "ga", self.hull)
        self.assertIn("ruler_not_found", weak_kinds(out))
        self.assertIsNone(out["frames"])
        self.assertEqual(out["views"], {})

    def test_no_ruler(self):
        doc = ezdxf.new("R2010")
        doc.modelspace().add_text("没有刻度的图", dxfattribs={"height": 50})
        doc.saveas(str(self.dir / "empty.dxf"))
        out = read(self.dir / "empty.dxf", "ga", self.hull)
        self.assertIn("ruler_not_found", weak_kinds(out))
        self.assertIsNone(out["frames"])


def plate(v):
    """一个构件的网格：只要顶点和面。"""
    f = np.array([[0, 1, 2], [0, 2, 3]])
    return types.SimpleNamespace(vertices=np.array(v, float), faces=f)


class CrossCheckTests(unittest.TestCase):
    """互核的量法本身（不经过命令行）：图元按视图的坐标架换算到船体坐标，量它落不落在构件上。"""

    def setUp(self):
        self.doc = ezdxf.new("R2010")
        self.msp = self.doc.modelspace()
        self.view = dict(origin=[0.0, 0.0], units_per_m=1000.0, axes="xz", flip=False)   # 比例 1:1000，原点在基线上 0 号肋位
        self.deck = crosscheck.projected(plate([[6.0, 0.0, 4.2], [36.0, 0.0, 4.2], [36.0, 0.0, 4.208], [6.0, 0.0, 4.208]]), "xz")

    def line(self, a, b):
        return self.msp.add_line(a, b).dxf.handle

    def run_check(self, handles, shape=None, **kw):
        return crosscheck.check(self.doc, self.view, handles, shape if shape is not None else self.deck, 0.15, **kw)

    def test_line_on_plate(self):
        res = self.run_check([self.line((6000, 4200), (36000, 4200))])
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["entities"][0]["share_inside"], 1.0)

    def test_line_extending_beyond_plate(self):
        res = self.run_check([self.line((6000, 4200), (90000, 4200))])       # 甲板边线通长画，板只是其中一段：范围以外的部分不算
        self.assertEqual(res["status"], "ok")
        self.assertAlmostEqual(res["entities"][0]["in_range_m"], 30.0, delta=0.5)
        self.assertEqual(res["entities"][0]["length_m"], 84.0)
        self.assertEqual(res["outline_covered"], 1.0)                        # 板的边线全长都有这条线对着

    def test_line_displaced(self):
        res = self.run_check([self.line((6000, 4700), (36000, 4700))])       # 偏了半米
        self.assertEqual(res["status"], "mismatch")
        self.assertEqual(res["entities"][0]["share_inside"], 0.0)

    def test_line_far_away(self):
        res = self.run_check([self.line((60000, 9000), (70000, 9000))])
        self.assertEqual(res["status"], "mismatch")
        self.assertEqual(res["entities"][0]["in_range_m"], 0.0)
        self.assertAlmostEqual(res["entities"][0]["max_distance_m"], 24.47, places=2)   # 离板最近有多远
        self.assertEqual(res["outline_covered"], 0.0)

    def test_line_across_a_thin_member(self):
        # 很薄的构件（一根杆在侧视图里只有 0.1 米宽）：横穿它的线一个采样点都落不进它的范围，线进出范围的那两处也要量
        bar = crosscheck.projected(plate([[12.0, 0.0, 8.0], [12.1, 0.0, 8.0], [12.1, 0.0, 8.008], [12.0, 0.0, 8.008]]), "xz")
        res = self.run_check([self.line((8000, 8000), (17000, 8000))], bar)
        self.assertEqual(res["status"], "ok")
        self.assertTrue(0.2 < res["entities"][0]["in_range_m"] <= 0.4, res["entities"][0]["in_range_m"])   # 杆宽加两头各一个容差，按采样段计
        self.assertLess(res["entities"][0]["max_distance_m"], 0.01)             # 进出范围的地方就在杆上（原来只量得到容差边上的点，报 0.15）

    def test_outline_coverage_is_reported(self):
        res = self.run_check([self.line((6000, 4200), (20000, 4200))])       # 线只对到板的前半段：照判通过，但边线只有一半有线对着
        self.assertEqual(res["status"], "ok")
        self.assertTrue(0.4 < res["outline_covered"] < 0.55, res["outline_covered"])

    def test_text_and_dimension(self):
        text = self.msp.add_text("主甲板", dxfattribs={"height": 250, "insert": (20000, 4300)}).dxf.handle
        dim = self.msp.add_linear_dim(base=(20000, 9000), p1=(6000, 4200), p2=(36000, 4200))
        dim.render()
        res = self.run_check([text, dim.dimension.dxf.handle])
        self.assertEqual(res["status"], "ok")
        dim2 = self.msp.add_linear_dim(base=(20000, 9000), p1=(6000, 4200), p2=(36000, 4700))   # 量到的一点偏了半米：只落地一半，不过
        dim2.render()
        res = self.run_check([dim2.dimension.dxf.handle])
        self.assertEqual(res["status"], "mismatch")
        self.assertAlmostEqual(res["entities"][0]["share_inside"], 0.5, places=2)

    def test_plan_view_with_flip(self):
        self.view = dict(origin=[10000.0, 5000.0], units_per_m=1000.0, axes="xy", flip=True)
        deck = crosscheck.projected(plate([[0.0, 0.0, 0.0], [6.0, 0.0, 0.0], [6.0, 3.0, 0.0], [0.0, 3.0, 0.0]]), "xy")
        res = self.run_check([self.line((10000, 2000), (4000, 2000))], deck)    # 图上 x 10～4、y 2（米）→ 船体坐标 x 0～6、y 3（首朝左的俯视图转了 180 度）
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["entities"][0]["points_m"][0], [0.0, 3.0])
        self.assertEqual(res["entities"][0]["length_m"], 6.0)

    def test_section_view_needs_x(self):
        self.view = dict(origin=[0.0, 0.0], units_per_m=1000.0, axes="yz", x=30.0, flip=False)
        bulk = crosscheck.projected(plate([[30.0, 0.0, 0.0], [30.0, 12.6, 0.0], [30.0, 12.6, 4.2], [30.0, 0.0, 4.2]]), "yz")
        res = self.run_check([self.line((0, 0), (12600, 4200))], bulk)
        self.assertEqual(res["status"], "ok")

    def test_compartment_uses_its_outline(self):
        box = crosscheck.rectangle(2.0, 7.0, 0.9, 4.2)
        self.line((2000, 0), (2000, 6000))                                   # 左边的边界线：从基线通到甲板，穿过格子的这一段在边框上
        self.line((0, 900), (40000, 900))                                    # 下面的高度线：通长画
        self.msp.add_text("空舱", dxfattribs={"height": 300, "insert": (4000, 2000)})
        self.line((2500, 1500), (6500, 2000))                                # 格子当中的一条斜线：不在边框上
        self.line((7500, 0), (7500, 6000))                                   # 偏了半米的边界线
        res = self.run_check([e.dxf.handle for e in self.msp], box)
        self.assertEqual(res["status"], "mismatch")
        self.assertEqual([e["ok"] for e in res["entities"]], [True, True, True, False, False])
        far = {e["handle"]: e["max_distance_m"] for e in res["entities"]}
        self.assertEqual((far[self.msp[0].dxf.handle], far[self.msp[1].dxf.handle]), (0.0, 0.0))   # 边界线伸出格子以外的部分不计入最远距离

    def test_unmeasurable_entity(self):
        point = self.msp.add_point((6000, 4200)).dxf.handle
        res = self.run_check([point])
        self.assertEqual(res["status"], "not_checkable")
        self.assertEqual(res["entities"][0], dict(handle=point, checkable=False))


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        G.write_hull(self.dir / "hull.glb")
        G.write_drawing(self.dir / "ga.dxf")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args, script="arrangement_read.py"):
        r = subprocess.run([PY, "-I", str(SKILL / "scripts" / script)] + [str(a) for a in args], capture_output=True, text=True)
        return r.returncode, (json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}), r.stderr

    def test_read_and_merge(self):
        code, rec, err = self.run_cli(self.dir / "ga.dxf", "--out", self.dir / "out", "--name", "ga", "--hull", self.dir / "hull.glb", "--bulkhead-thickness", "0.01")
        self.assertEqual(code, 0, err)                                          # 干净的图没有拿不准的地方；有 weak 才是部分（10）
        self.assertEqual(rec["status"], "complete")
        self.assertEqual(set(rec), {"output", "status", "exit", "weak", "counts", "units_per_m"})
        plan = json.loads((self.dir / "out" / "plan.json").read_text(encoding="utf-8"))
        check_plan(plan)
        self.assertEqual(sorted(c["class"] for c in plan["components"]), ["bulkhead"] * len(G.WALLS) + ["compartment"] * len(G.NAMES))   # 多的一道是尾端面
        self.assertEqual(plan["frames"]["ranges"], [[0, 20, 0.6], [20, 79, 0.5]])
        self.assertTrue(all(v["source"]["drawing"] == "ga" for v in plan["views"].values()))
        # 并进一张只有假设构件的布置表，再拿装配工具跑通
        base = dict(schema="arrangement/1", components=[dict(id="DECK", **{"class": "deck"}, geometry=dict(x=[0.6, 40.0], thickness=0.008), source=dict(assumed="测试用的假设"))])
        (self.dir / "base.json").write_text(json.dumps(base), encoding="utf-8")
        code, rec, err = self.run_cli(self.dir / "ga.dxf", "--out", self.dir / "out2", "--name", "ga", "--hull", self.dir / "hull.glb", "--bulkhead-thickness", "0.01",
                                      "--plan", self.dir / "base.json")
        self.assertEqual(code, 0, err)
        merged = json.loads((self.dir / "out2" / "merged.json").read_text(encoding="utf-8"))
        check_plan(merged)
        self.assertEqual(merged["components"][0]["id"], "DECK")
        self.assertEqual([c["id"] for c in merged["components"][1:3]], ["ga_BH01", "ga_BH02"])
        self.assertEqual(merged["frames"]["ranges"], [[0, 20, 0.6], [20, 79, 0.5]])
        r = subprocess.run([PY, "-I", str(SKILL / "scripts" / "arrangement.py"), str(self.dir / "hull.glb"), "--plan", str(self.dir / "out2" / "merged.json"),
                            "--out", str(self.dir / "asm"), "--drawing", f"ga={self.dir / 'ga.dxf'}"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 10, r.stderr + r.stdout)
        report = json.loads((self.dir / "asm" / "assembly-report.json").read_text(encoding="utf-8"))
        t = report["totals"]
        self.assertEqual(t["total"], 1 + len(G.WALLS) + len(G.NAMES))
        self.assertEqual(t["assumed"], 1)
        self.assertEqual(t["partial"], len(G.WALLS) + len(G.NAMES))                        # 读出来的构件：句柄核对无误，板厚／范围是假设
        self.assertEqual(t["not_built"], 0)
        # 读出来的构件都写了视图：互核一遍，引用的图元都落在搭出来的构件上；假设的那块甲板不互核
        self.assertEqual(report["geometry_checked"], len(G.WALLS) + len(G.NAMES))
        self.assertEqual(report["geometry_mismatched"], {})
        self.assertEqual(set(report["views"]), {"profile_1", "plan_2"})
        index = json.loads((self.dir / "asm" / "assembly-index.json").read_text(encoding="utf-8"))
        self.assertIsNone(index[0]["geometry_check"])
        self.assertEqual([r["geometry_check"]["status"] for r in index[1:]], ["ok"] * (len(G.WALLS) + len(G.NAMES)))
        self.assertTrue(all(e["found"] and e["type"] in ("LINE", "TEXT") for r in index[1:] for e in r["source"]["entities"]),   # 引用的都是图上画着的线、字
                        [(r["id"], r["source"]["entities"]) for r in index[1:]])
        self.assertTrue(all(r["source"]["status"] == "partial" for r in index[1:]))
        assumed = {c["id"]: c.get("assumed_fields", {}) for c in merged["components"] if c["class"] == "compartment"}
        self.assertEqual(sorted(k for k, f in assumed.items() if "z" in f), ["ga_CMP01", "ga_CMP02", "ga_CMP03", "ga_CMP06"])   # 四个格子的上下界有一面不是图上的高度线
        self.assertEqual([c["label"] for c in merged["components"] if c["class"] == "compartment"],
                         ["尾尖舱", "空舱", "机舱", "货舱", "压载水舱\n(左.右)", "首尖舱"])                        # 两行字的名字并成了一个舱室
        self.assertNotIn("z", assumed["ga_CMP04"])

    def assemble(self, plan, *extra, name="asm", drawing=True):
        r = subprocess.run([PY, "-I", str(SKILL / "scripts" / "arrangement.py"), str(self.dir / "hull.glb"), "--plan", str(plan), "--out", str(self.dir / name)]
                           + ([ "--drawing", f"ga={self.dir / 'ga.dxf'}"] if drawing else []) + list(extra), capture_output=True, text=True)
        return r.returncode, (json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}), r.stderr

    def read_plan(self):
        code, rec, err = self.run_cli(self.dir / "ga.dxf", "--out", self.dir / "out", "--name", "ga", "--hull", self.dir / "hull.glb", "--bulkhead-thickness", "0.01")
        self.assertEqual(code, 0, err)                                      # 图名要和装配时 --drawing 给的一致，不然图纸对不上号，互核做不了
        return json.loads((self.dir / "out" / "plan.json").read_text(encoding="utf-8"))

    def report(self, name="asm"):
        return json.loads((self.dir / name / "assembly-report.json").read_text(encoding="utf-8"))

    def test_geometry_mismatch_is_reported(self):
        plan = self.read_plan()
        for v in plan["views"].values():
            v["origin"][0] += 500.0                                          # 视图的原点偏了半米：引用的图元就都落不到搭出来的构件上
        (self.dir / "shifted.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        code, rec, err = self.assemble(self.dir / "shifted.json")
        self.assertEqual(code, 10, err)
        report = self.report()
        self.assertEqual(len(report["geometry_mismatched"]), len(G.WALLS) + len(G.NAMES))
        self.assertEqual((rec["summary"]["geometry_checked"], rec["summary"]["geometry_mismatched"]), (len(G.WALLS) + len(G.NAMES), len(G.WALLS) + len(G.NAMES)))
        self.assertTrue(any(w.startswith(f"components_geometry_mismatch: {len(G.WALLS) + len(G.NAMES)} 个构件") for w in report["weak"]), report["weak"])
        self.assertAlmostEqual(report["geometry_mismatched"]["BH01"]["max_distance_m"], 0.495, places=3)   # 板厚 0.01：线离板面半米减板厚的一半
        code, rec, err = self.assemble(self.dir / "out" / "plan.json", "--geometry-tolerance", "0", name="asm2")
        self.assertEqual(code, 2)

    def test_evidence_in_several_views(self):
        plan = self.read_plan()
        h = G.write_drawing(self.dir / "ga2.dxf")["handles"]                    # 同样的画法，句柄一样
        hold = next(c for c in plan["components"] if c.get("label") == "货舱")
        hold["source"]["handles"].append(h["c0_pw23"])                         # 俯视图里 23 号肋位上跨过船宽的横线：在这个舱室的左边线上
        hold["source"]["views"] = {"plan_2": [h["c0_pw23"]]}
        (self.dir / "views.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        code, rec, err = self.assemble(self.dir / "views.json")
        self.assertEqual(code, 10, err)
        index = json.loads((self.dir / "asm" / "assembly-index.json").read_text(encoding="utf-8"))
        row = next(r for r in index if r["id"] == hold["id"])
        self.assertEqual((row["geometry_check"]["status"], set(row["geometry_check"]["also"])), ("ok", {"plan_2"}))   # 侧视图、俯视图两份证据都对上
        self.assertEqual(rec["summary"]["geometry_mismatched"], 0)
        hold["source"]["views"] = {"plan_2": [h["c0_pw12"]]}                    # 换成 12 号肋位上的横线：够不着这个舱室
        hold["source"]["handles"][-1] = h["c0_pw12"]
        (self.dir / "views2.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        code, rec, err = self.assemble(self.dir / "views2.json", name="asm2")
        self.assertEqual(code, 10, err)
        report = self.report("asm2")
        self.assertEqual(list(report["geometry_mismatched"]), [hold["id"]])
        self.assertEqual(report["geometry_mismatched"][hold["id"]]["failed"], [h["c0_pw12"]])
        # 同一个舱室在另一张图上也有证据（这里拿同一份 DXF 换个图名充数）：各张图分开核
        hold["source"]["handles"] = [x for x in hold["source"]["handles"] if x != h["c0_pw12"]]   # 去掉上一步那条够不着的线
        plan["views"]["plan_copy"] = dict(plan["views"]["plan_2"], drawing="copy")
        hold["source"]["views"] = {"plan_copy": [h["c0_pw23"]]}
        hold["source"]["more"] = [dict(drawing="copy", handles=[h["c0_pw23"]])]
        name_handles = hold["source"]["handles"][:1]                      # 舱室名的句柄排在最前面
        hold["source"]["text_only"] = name_handles                       # 舱室名只核文字，不量位置
        (self.dir / "views4.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        copy = f"--drawing=copy={self.dir / 'ga.dxf'}"
        code, rec, err = self.assemble(self.dir / "views4.json", copy, name="asm4")
        self.assertEqual(code, 10, err)
        row = next(r for r in json.loads((self.dir / "asm4" / "assembly-index.json").read_text(encoding="utf-8")) if r["id"] == hold["id"])
        self.assertEqual((row["source"]["status"], row["source"]["more"][0]["drawing"], row["geometry_check"]["status"]), ("partial", "copy", "ok"))
        self.assertFalse(any(e["handle"] in name_handles for g in [row["geometry_check"]] + list(row["geometry_check"]["also"].values()) for e in g["entities"]))
        hold["source"]["more"] = [dict(drawing="copy", handles=["FFFF"])]  # 另一张图上的句柄找不到：整体按“句柄找不到”记
        hold["source"]["views"] = {"plan_copy": ["FFFF"]}
        (self.dir / "views5.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        code, rec, err = self.assemble(self.dir / "views5.json", copy, name="asm5")
        self.assertEqual(code, 10, err)
        row = next(r for r in json.loads((self.dir / "asm5" / "assembly-index.json").read_text(encoding="utf-8")) if r["id"] == hold["id"])
        self.assertEqual((row["source"]["status"], row["source"]["more"][0]["status"]), ("handles_not_found", "handles_not_found"))
        hold["source"]["more"], hold["source"]["text_only"] = [], []
        hold["source"]["views"] = {"plan_copy": [h["c0_pw23"]]}              # 视图在 copy 图上，可 copy 不再是它的来源图：阻塞
        (self.dir / "views6.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        code, rec, err = self.assemble(self.dir / "views6.json", copy, name="asm6")
        self.assertEqual(code, 4, err)
        self.assertIn("不是它的来源", err + json.dumps(rec, ensure_ascii=False))
        hold["source"]["views"] = {"plan_2": ["FFFF"]}                         # 分给视图的句柄没写在 handles 里：布置表不合法
        (self.dir / "views3.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        code, rec, err = self.assemble(self.dir / "views3.json", name="asm3")
        self.assertEqual(code, 4, err)
        self.assertIn("source.views 里", err + json.dumps(rec, ensure_ascii=False))

    def test_geometry_not_checked_without_drawing(self):
        self.read_plan()
        code, rec, err = self.assemble(self.dir / "out" / "plan.json", drawing=False)
        self.assertEqual(code, 10, err)                                      # 图纸没打开：互核做不了，如实记下，不算通过
        self.assertEqual((self.report()["geometry_checked"], self.report()["geometry_mismatched"]), (0, {}))
        index = json.loads((self.dir / "asm" / "assembly-index.json").read_text(encoding="utf-8"))
        self.assertEqual([r["geometry_check"]["status"] for r in index], ["not_checked"] * (len(G.WALLS) + len(G.NAMES)))

    def test_bad_views_block(self):
        plan = self.read_plan()
        for k, (mutate, msg) in enumerate((
                (lambda p: p["views"]["profile_1"].__setitem__("axes", "abz"), "axes 只能是"),
                (lambda p: p["views"].__setitem__("side", p["views"].pop("profile_1")), "不在布置表的 views 里"),
                (lambda p: p["views"]["profile_1"].__setitem__("drawing", "another"), "不是它的来源"),
                (lambda p: p["views"]["plan_2"].__setitem__("origin", [0.0]), "origin 要写 [x, y]"))):
            bad = json.loads(json.dumps(plan))
            mutate(bad)
            (self.dir / f"bad{k}.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            code, rec, err = self.assemble(self.dir / f"bad{k}.json", name=f"bad{k}")
            self.assertEqual(code, 4, err)
            self.assertIn(msg, err + json.dumps(rec, ensure_ascii=False))
            code, rec, err = self.run_cli(self.dir / "ga.dxf", "--out", self.dir / f"merge{k}", "--hull", self.dir / "hull.glb", "--plan", self.dir / f"bad{k}.json")
            self.assertEqual(code, 4, err)                                   # 并进别人的布置表时也要过这一关
            self.assertIn(msg, err + json.dumps(rec, ensure_ascii=False))

    def test_without_bulkhead_thickness(self):
        code, rec, err = self.run_cli(self.dir / "ga.dxf", "--out", self.dir / "out", "--hull", self.dir / "hull.glb")
        self.assertEqual(code, 0, err)
        plan = json.loads((self.dir / "out" / "plan.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted({c["class"] for c in plan["components"]}), ["compartment"])

    def test_determinism(self):
        outs = []
        for k in (1, 2):
            self.run_cli(self.dir / "ga.dxf", "--out", self.dir / f"out{k}", "--hull", self.dir / "hull.glb", "--bulkhead-thickness", "0.01")
            outs.append([(p.name, p.read_bytes()) for p in sorted((self.dir / f"out{k}").iterdir())])
        self.assertEqual(outs[0], outs[1])

    def test_argument_errors(self):
        (self.dir / "x").mkdir()
        for args in ((self.dir / "ga.dxf", "--out", self.dir / "x"), (self.dir / "ga.dxf", "--out", self.dir / "o1", "--hull", self.dir / "nope.glb"),
                     (self.dir / "hull.glb", "--out", self.dir / "o2"), (self.dir / "ga.dxf", "--out", self.dir / "o3", "--bulkhead-thickness", "2")):
            code, rec, err = self.run_cli(*args)
            self.assertEqual(code, 2, err)

    def test_an_unreadable_drawing_is_blocked(self):
        """T09：读不进来的 DXF（不是 DXF、截断了）报阻塞（退出码 4），和说明里写的一样；以前报成程序失败。"""
        (self.dir / "text.dxf").write_text("这不是图纸\n" * 20, encoding="utf-8")
        whole = (self.dir / "ga.dxf").read_bytes()
        (self.dir / "cut.dxf").write_bytes(whole[: len(whole) // 2])
        for k, name in enumerate(("text.dxf", "cut.dxf")):
            code, rec, err = self.run_cli(self.dir / name, "--out", self.dir / f"o{k}", "--name", "x", "--hull", self.dir / "hull.glb")
            self.assertEqual((code, rec["status"]), (4, "blocked"), err)
            self.assertIn("error", rec)
            self.assertFalse((self.dir / f"o{k}" / "plan.json").exists())

    def test_bad_base_plan_blocks(self):
        (self.dir / "bad.json").write_text("{}", encoding="utf-8")
        code, rec, err = self.run_cli(self.dir / "ga.dxf", "--out", self.dir / "out", "--hull", self.dir / "hull.glb", "--plan", self.dir / "bad.json")
        self.assertEqual(code, 4, err)
        self.assertTrue((self.dir / "out" / "receipt.json").is_file())
        self.assertIn("error", rec)


class FindToolTests(unittest.TestCase):
    """按位置找图元（scripts/arrangement_find.py、arrangelib/find.py）：合成图先读一遍，再在读出的视图里找。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        G.write_hull(self.dir / "hull.glb")
        made = G.write_drawing(self.dir / "ga.dxf")
        self.h = made["handles"]
        self.dxf = self.dir / "ga.dxf"
        self.cand = self.dir / "candidates.json"
        self.read()

    def tearDown(self):
        self.tmp.cleanup()

    def read(self):
        out = read(self.dxf, "ga", Hull(self.dir / "hull.glb"))
        self.cand.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        self.plan = next(n for n, v in out["views"].items() if v["axes"] == "xy")
        self.profile = next(n for n, v in out["views"].items() if v["axes"] == "xz")

    def run_find(self, view, *a, **kw):
        return F.run(self.cand, "ga", view, self.dxf, None, *a, **kw)

    def test_lines_by_position_in_a_view(self):
        status, out = self.run_find(self.plan, [7.2, 13.5], [], None, 0.05, 0.3, [], False, [])
        self.assertEqual(status, "complete")
        self.assertEqual([(g["query"], [r["handle"] for r in g["lines"]]) for g in out["lines"]],
                         [(dict(first=7.2), [self.h["c0_pw12"]]), (dict(first=13.5), [self.h["c0_pw23"]])])
        row = out["lines"][0]["lines"][0]
        self.assertEqual((row["first"], row["second"], row["length"], row["layer"]), (7.2, [-4.8, 4.8], 9.6, "0"))
        self.assertEqual(row["drawing"], [[7200.0, 13200.0], [7200.0, 22800.0]])
        self.assertEqual(out["cites"], dict(view=self.plan, lines=[self.h["c0_pw12"], self.h["c0_pw23"]], texts=[]))
        self.assertEqual((out["view"]["drawing"], out["view"]["source"]), ("ga", "reader"))

    def test_range_min_length_and_nothing_found(self):
        status, out = self.run_find(self.plan, [], [3.2, -3.2], [14.0, 38.0], 0.05, 10.0, [], False, [])
        self.assertEqual(status, "complete")
        self.assertEqual([r["handle"] for g in out["lines"] for r in g["lines"]], [self.h["c0_h2"], self.h["c0_h1"]])
        self.assertEqual((out["lines"][0]["lines"][0]["first"], out["lines"][0]["lines"][0]["second"]), ([14.0, 38.0], 3.2))
        status, out = self.run_find(self.plan, [], [3.2], [20.0, 38.0], 0.05, 0.3, [], False, [])          # 线伸到范围以外：不算
        self.assertEqual((status, out["empty"]), ("partial", [dict(second=3.2)]))
        status, out = self.run_find(self.profile, [7.2], [], None, 0.05, 0.0, [], False, [])                 # 不限长度时，这一处还有刻度线
        self.assertEqual([r["handle"] for r in out["lines"][0]["lines"]], sorted([self.h["c0_w12"], self.h["c0_t12"]]))
        status, out = self.run_find(self.profile, [7.2], [], None, 0.05, 0.3, [], False, [])
        self.assertEqual([r["handle"] for r in out["lines"][0]["lines"]], [self.h["c0_w12"]])                 # 缺省的长度下限把刻度线筛掉

    def test_texts_and_handles(self):
        status, out = self.run_find(self.profile, [], [], None, 0.05, 0.3, ["货舱"], False,
                                    [self.h["c0_deck"], self.h["c0_w12"], self.h["c0_name3"], "FFFF"])
        self.assertEqual(status, "partial")
        self.assertEqual(out["empty"], [dict(handle="FFFF")])                                                # 图上没有的句柄
        deck, wall, name = out["entities"]
        self.assertEqual((deck["type"], deck["layer"], deck["start_m"], deck["end_m"]), ("LINE", "0", [6.0, 4.2], [36.0, 4.2]))
        self.assertEqual((wall["start_m"], wall["end_m"]), ([7.2, 0.0], [7.2, 4.2]))
        self.assertEqual((name["type"], name["text"], name["at"]), ("TEXT", "货舱", [24.5, 3.0]))
        self.assertEqual([(t["handle"], t["at"]) for t in out["texts"]], [(self.h["c0_holdt"], [26.0, 0.0]), (self.h["c0_name3"], [24.5, 3.0])])
        status, out = self.run_find(self.plan, [], [], None, 0.05, 0.3, ["货舱"], False, [])                   # 这两个字都在侧视图里
        self.assertEqual((status, out["texts"], out["empty"]), ("partial", [], [dict(text=["货舱"])]))
        status, out = self.run_find(self.plan, [], [], None, 0.05, 0.3, ["没有这个字"], False, [])
        self.assertEqual((status, out["empty"]), ("partial", [dict(text=["没有这个字"])]))

    def test_mirrored_drawing(self):
        self.h = G.write_drawing(self.dxf, mirror=True)["handles"]
        self.read()
        status, out = self.run_find(self.plan, [7.2], [3.2] if False else [], None, 0.05, 0.3, [], False, [])
        self.assertEqual((status, [(r["handle"], r["first"], r["second"]) for r in out["lines"][0]["lines"]]), ("complete", [(self.h["c0_pw12"], 7.2, [-4.8, 4.8])]))
        status, out = self.run_find(self.plan, [], [3.2], None, 0.05, 0.3, [], False, [])
        self.assertEqual((status, [(r["handle"], r["first"], r["second"]) for r in out["lines"][0]["lines"]]), ("complete", [(self.h["c0_h2"], [14.0, 38.0], 3.2)]))

    def test_hand_view_and_blocks(self):
        hand = dict(origin=[0.0, 0.0], units_per_m=1000.0, axes="xz", flip=False, at=None)
        status, out = F.run(None, "ga", "sec", self.dxf, hand, [7.2], [], None, 0.05, 0.3, [], False, [])
        self.assertEqual((status, out["view"]["source"], [r["handle"] for r in out["lines"][0]["lines"]]), ("complete", "hand", [self.h["c0_w12"], self.h["c0_pw12"]]))
        status, out = F.run(None, "ga", "sec", self.dxf, hand, [7.2], [], [0.0, 5.0], 0.05, 0.3, [], False, [])   # 人工读的视图没有带，范围自己给
        self.assertEqual([r["handle"] for r in out["lines"][0]["lines"]], [self.h["c0_w12"]])
        status, out = F.run(None, "ga", "sec", self.dxf, dict(hand, axes="yz", at=7.2), [], [4.2], None, 0.05, 0.3, [], False, [])
        self.assertEqual((status, out["view"]["x"], out["cites"]["lines"]), ("complete", 7.2, [self.h["c0_deck"]]))
        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        doc.blocks.new(name="EQ").add_line((0, 0), (2000, 0))
        block = msp.add_blockref("EQ", (12000, 2500), dxfattribs={"layer": "EQUIP"})
        attr = block.add_attrib("NAME", "主机", (12000, 2500))
        circle = msp.add_circle((30000, 4000), radius=500)
        msp.add_lwpolyline([(0, 0), (1000, 1000)])
        doc.saveas(str(self.dir / "eq.dxf"))
        status, out = F.run(None, "eq", "side", self.dir / "eq.dxf", hand, [], [], None, 0.05, 0.3, ["主机"], False, [block.dxf.handle, attr.dxf.handle, circle.dxf.handle])
        self.assertEqual((status, out["cites"]["texts"]), ("complete", [attr.dxf.handle]))                     # 块的属性也是字；块里炸出来的线没有句柄，不收
        ins, att, ring = out["entities"]
        self.assertEqual((ins["type"], ins["layer"], ins["at"]), ("INSERT", "EQUIP", [12.0, 2.5]))
        self.assertEqual((att["type"], att["text"]), ("ATTRIB", "主机"))
        self.assertEqual((ring["type"], ring["center"], ring["center_m"], ring["radius_m"]), ("CIRCLE", [30000.0, 4000.0], [30.0, 4.0], 0.5))

    def test_blocked(self):
        hand = dict(origin=[0.0, 0.0], units_per_m=1000.0, axes="xz", flip=False, at=None)
        for hand_view, args, message in (
                (hand, ([7.2], [], None), "只给一个"),
                (None, ([7.2], [3.2], None), "分两次找"),
                (None, ([], [], None), "要找什么"),
                (None, ([7.2], [], None), "没有视图")):
            with self.assertRaisesRegex(ValueError, message):
                F.run(self.cand if hand_view is None else self.cand, "ga", "nope" if message == "没有视图" else self.plan, self.dxf, hand_view, *args, 0.05, 0.3, [], False, [])
        with self.assertRaisesRegex(ValueError, "横剖面要给位置"):
            F.run(None, "ga", "sec", self.dxf, dict(hand, axes="yz"), [], [4.2], None, 0.05, 0.3, [], False, [])
        with self.assertRaisesRegex(ValueError, "不是 'structure'"):
            F.run(self.cand, "structure", self.plan, self.dxf, None, [7.2], [], None, 0.05, 0.3, [], False, [])

    def test_command_line(self):
        script = str(SKILL / "scripts" / "arrangement_find.py")
        dxf = str(self.dir / "ga.dxf")

        def cli(*args):
            r = subprocess.run([PY, "-I", script, "--drawing", dxf, "--candidates", str(self.cand), *args], capture_output=True, text=True)
            return r.returncode, json.loads(r.stdout), r.stderr

        code, out, err = cli("--view", self.profile, "--vline", "7.2", "99", "--text", "货舱")
        self.assertEqual((code, out["status"], out["exit"]), (10, "partial", 10), err)
        self.assertEqual((out["cites"], out["empty"]), (dict(view=self.profile, lines=[self.h["c0_w12"]], texts=[self.h["c0_holdt"], self.h["c0_name3"]]), [dict(first=99.0)]))
        code, out, err = cli("--view", self.plan, "--hline", "3.2", "--range", "14", "38", "--min-length", "10", "--tol", "0.02")
        self.assertEqual((code, out["cites"]["lines"], out["range"], out["tolerance_m"], out["min_length_m"]), (0, [self.h["c0_h2"]], [14.0, 38.0], 0.02, 10.0), err)
        code, out, err = cli("--view", "nope", "--vline", "7.2")
        self.assertEqual((code, out["status"]), (4, "blocked"), err)
        self.assertIn(f"没有视图 'nope'", out["error"]["message"])
        code, out, err = cli("--view", self.plan, "--vline", "7.2", "--hline", "3.2")
        self.assertEqual((code, out["status"]), (4, "blocked"), err)
        r = subprocess.run([PY, "-I", script, "--drawing", dxf, "--hand-view", "side", "--origin", "0", "0", "--units-per-m", "1000", "--axes", "xz",
                            "--range", "0", "5", "--vline", "7.2", "--handles", self.h["c0_deck"]], capture_output=True, text=True)
        out = json.loads(r.stdout)
        self.assertEqual((r.returncode, out["view"]["source"], out["cites"], out["entities"][0]["end_m"]),
                         (0, "hand", dict(view="side", lines=[self.h["c0_w12"]], texts=[]), [36.0, 4.2]), r.stderr)


if __name__ == "__main__":
    unittest.main()
