"""布置表 → 装配（T05）。只用现场生成的合成船壳（带梁拱）和合成图，不读任何真实图纸。

问船壳的三件事（顶面高度、半宽、甲板边缘）和按定义算的对得上；每类构件搭出来是封闭的一整块，位置、厚度、范围和定义对得上；
来源核对（来自图纸、部分假设、假设、句柄找不到、原文对不上、图纸没打开）；否定、待定、拆除的安装文字拦得住构件，说不到谁的列出来；
装配 GLB 读回一致，带着坐标契约和来源标记；肋位换算；布置表不合法是阻塞、程序出错是失败；连跑两遍逐字节一样。"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ezdxf
import numpy as np
import trimesh

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import arrangement as A                                              # noqa: E402
import synth_arrangement as S                                        # noqa: E402
from arrangelib import build as B                                    # noqa: E402
from arrangelib.evidence import Drawings, notes_of, provenance, scan, scan_drawings   # noqa: E402
from arrangelib.hullq import Hull                                    # noqa: E402
from coordinate_contract import convert, contract, read_meta         # noqa: E402
from geometry import quality                                         # noqa: E402

FRAMES = dict(ranges=[[0, 40, 0.5], [40, 66, 0.625]], x0=0.0)
OPENING = [[12.0, 20.0], [-2.5, 2.5]]
STATIONS = np.linspace(0.0, S.L, S.N_ST)


def component(cid, cls, geometry, source, **extra):
    return dict(id=cid, **{"class": cls}, geometry=geometry, source=source, **extra)


def traced(h, key, cid, cls, geometry, text=None, **extra):
    src = dict(drawing="GA", handles=[h[key]])
    if text is not None:
        src["text"] = text
    return component(cid, cls, geometry, src, **extra)


def complete_plan(h):
    """每个构件都来自图纸、句柄和原文都对得上的布置表。"""
    return dict(schema="arrangement/1",
                frames=dict(FRAMES, source=dict(drawing="GA", handles=[h["spacing"]], text="肋距500/625")),
                components=[traced(h, "deck", "DECK1", "deck", dict(x=[0.0, 40.0], thickness=0.008, openings=[OPENING]), "主甲板"),
                            traced(h, "deck", "TANKTOP1", "plate", dict(x=[2.0, 38.0], z=0.8, thickness=0.006)),
                            traced(h, "bulkhead", "BH1", "bulkhead", dict(frame=10, thickness=0.006, z=[0.0, None]), "2500"),
                            traced(h, "coaming", "COM1", "coaming", dict(outline=[12.0, 20.0, -2.5, 2.5, 0.3], z=["deck", 4.4], thickness=0.006)),
                            traced(h, "coaming", "HOUSE1", "prism", dict(outline_xy=[[22.0, -3.4], [27.0, -3.4], [27.0, 3.4], [22.0, 3.4]], z=["deck", 6.0])),
                            traced(h, "winch", "WINCH1", "box", dict(center=[30.0, 0.0, 3.4], size=[1.0, 0.8, 0.6]), "EQUIPMENT WINCH1"),
                            traced(h, "deck", "PIPE1", "cylinder", dict(a=[5.0, -1.0, 0.9], b=[35.0, -1.0, 0.9], radius=0.1)),
                            traced(h, "coaming", "FR30", "frame", dict(axis="x", frame=30, breadth=0.1, thickness=0.008, y=[0.0, 7.0], z=[0.0, 2.0])),
                            traced(h, "deck", "HOLD1", "compartment", dict(x=[2.0, 38.0], z=[0.8, 3.2]))])


def partial_plan(h):
    """各种来源状态都有、有假设、有被拦的构件的布置表。"""
    return dict(schema="arrangement/1",
                frames=dict(FRAMES, source={"assumed": "测试：肋位表是随手写的"}),
                components=[traced(h, "deck", "DECK1", "deck", dict(x=[0.0, 40.0], thickness=0.008, openings=[OPENING]), "主甲板"),
                            traced(h, "deck", "TANKTOP1", "plate", dict(x=[2.0, 38.0], z=0.8, thickness=0.006), assumed_fields={"thickness": "图上没注板厚"}),
                            traced(h, "bulkhead", "BH1", "bulkhead", dict(frame=10, thickness=0.006, z=[0.0, None]), "2500"),
                            component("BH7", "bulkhead", dict(x=7.0, thickness=0.006), {"assumed": "测试：位置是猜的"}),
                            component("LB1", "bulkhead", dict(axis="y", y=0.0, x=[3.0, 30.0], thickness=0.006, z=[0.8, None]), {"assumed": "测试：纵舱壁"}),
                            component("BH07_W", "bulkhead", dict(x=7.0, thickness=0.006, y=[None, -2.5], z=[1.0, None]), {"assumed": "测试：翼舱里的一道"}),
                            component("LNG1", "frame", dict(axis="y", y=0.5, x=[5.0, 35.0], z=[None, 0.5], breadth=0.1, thickness=0.008), {"assumed": "测试：一根纵骨"}),
                            traced(h, "coaming", "COM1", "coaming", dict(outline=[12.0, 20.0, -2.5, 2.5, 0.3], z=["deck", 4.4], thickness=0.006)),
                            component("HOUSE1", "prism", dict(outline_xy=[[22.0, -3.4], [27.0, -3.4], [27.0, 3.4], [22.0, 3.4]], z=["deck", 6.0]),
                                      dict(drawing="XX", handles=["A1"])),
                            component("HOUSE2", "prism", dict(hull_sides={"x": [10.0, 20.0], "inset": 0.05}, z=["deck", 5.0]), {"assumed": "测试：假设的甲板室"}),
                            component("WINCH1", "box", dict(center=[30.0, 0.0, 3.4], size=[1.0, 0.8, 0.6]), dict(drawing="GA", handles=["DEAD"], text="EQUIPMENT WINCH1")),
                            traced(h, "winch", "WINCH2", "box", dict(center=[31.5, 0.0, 3.4], size=[1.0, 0.8, 0.6]), "EQUIPMENT WINCH1"),
                            traced(h, "winch", "WINCH9", "box", dict(center=[33.0, 0.0, 3.4], size=[1.0, 0.8, 0.6]), "EQUIPMENT WINCH9"),
                            traced(h, "deck", "PIPE1", "cylinder", dict(a=[5.0, -1.0, 0.9], b=[35.0, -1.0, 0.9], radius=0.1)),
                            traced(h, "deck", "HOLD1", "compartment", dict(x=[2.0, 38.0], z=[0.8, 3.2]))],
                notes=[dict(text="拆除 HOUSE2", targets=["HOUSE2"])])


def run_cli(hull, plan, out, drawings=()):
    argv = ["arrangement.py", str(hull), "--plan", str(plan), "--out", str(out)] + [f"--drawing={d}" for d in drawings]
    with patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()) as buf:
        code = A.main()
    return code, json.loads(buf.getvalue()), json.loads((out / "receipt.json").read_text(encoding="utf-8"))


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


class Fixtures:
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        S.write_hull(cls.dir / "hull.glb")
        cls.h = S.write_drawing(cls.dir / "ga.dxf", blocking=False)
        cls.hb = S.write_drawing(cls.dir / "ga_notes.dxf")
        cls.hull = Hull(cls.dir / "hull.glb")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class HullQueryTests(Fixtures, unittest.TestCase):
    def test_synthetic_hull_is_closed_with_cambered_deck(self):
        self.assertTrue(self.hull.closed)
        np.testing.assert_allclose(self.hull.lo, [0.0, -4.0, 0.0], atol=1e-5)
        np.testing.assert_allclose(self.hull.hi, [S.L, 4.0, S.DEPTH + S.CAMBER], atol=1e-5)
        self.assertTrue(np.isnan(self.hull.top_z([20.0], [4.5])[0]))                     # 船壳以外

    def test_top_surface_at_stations(self):
        for x in STATIONS[3:-3:4]:
            e = S.half_breadth(float(x))
            ys = np.linspace(-0.97 * e, 0.97 * e, 25)
            np.testing.assert_allclose(self.hull.top_z(np.full(len(ys), x), ys), [S.station_top(float(x), float(y)) for y in ys], atol=1e-6)

    def test_top_surface_between_stations(self):
        xs = np.linspace(10.3, 27.6, 40)                                       # 平行中段：各站剖面一样，面就是折线梁拱
        X, Y = np.meshgrid(xs, [-3.3, -1.7, -0.4, 0.0, 0.9, 2.6, 3.1], indexing="ij")
        np.testing.assert_allclose(self.hull.top_z(X.ravel(), Y.ravel()), [S.mesh_top(x, y) for x, y in zip(X.ravel(), Y.ravel())], atol=1e-6)
        xs = np.linspace(0.4, 9.6, 40) + 0.0                                   # 首尾收窄段、两站之间：三角形面和“按半宽插值再取梁拱”差不到 1 毫米
        X, Y = np.meshgrid(xs, [-2.2, -0.7, 0.3, 1.5], indexing="ij")
        keep = np.array([abs(y) < 0.9 * S.mesh_half_breadth(x) for x, y in zip(X.ravel(), Y.ravel())])
        X, Y = X.ravel()[keep], Y.ravel()[keep]
        self.assertLess(np.abs(self.hull.top_z(X, Y) - np.array([S.mesh_top(x, y) for x, y in zip(X, Y)])).max(), 1.5e-3)

    def test_half_breadth_on_the_side_and_on_the_bilge(self):
        xs = np.linspace(10.3, 27.6, 23)                                       # 平行中段的直舷段：就是甲板边缘线的半宽
        for z in (1.2, 2.0, 3.0):
            np.testing.assert_allclose(self.hull.half_breadth(xs, z), [S.mesh_half_breadth(x) for x in xs], atol=1e-6)
        for x in STATIONS[36:85:7]:                                            # 站上：就是剖面折线
            for z in (0.2, 0.5, 0.7):
                self.assertAlmostEqual(self.hull.half_breadth(x, z), S.bilge_half_breadth(float(x), z), delta=1e-6)
            self.assertAlmostEqual(self.hull.half_breadth(x, 2.0), S.half_breadth(float(x)), delta=1e-6)
        for x in np.linspace(12.11, 26.77, 19):                                # 两站之间（舭部半径相同的范围）：直线相连
            for z in (0.2, 0.5, 0.7):
                self.assertAlmostEqual(self.hull.half_breadth(x, z), S.mesh_bilge(x, z), delta=1e-6)
        self.assertTrue(np.isnan(self.hull.half_breadth([20.0, 20.0], [-0.5, 3.5])).all())        # 龙骨以下、梁拱最高点以上

    def test_deck_edge_is_the_edge_of_the_top_surface(self):
        xs = np.linspace(0.4, S.L - 0.4, 197)
        ye, ze = self.hull.deck_edge(xs)
        np.testing.assert_allclose(ye, [S.mesh_half_breadth(x) for x in xs], atol=1e-4)
        np.testing.assert_allclose(ze, S.DEPTH, atol=1e-4)

    def test_deck_edge_on_a_hull_whose_sides_lean_in(self):
        S.write_hull(self.dir / "hull_lean.glb", lean=0.05)                   # 舷侧每升高一米向内收 5 厘米：甲板边缘比最宽处窄 12 厘米
        lean = Hull(self.dir / "hull_lean.glb")
        self.assertTrue(lean.closed)
        xs = np.linspace(0.4, S.L - 0.4, 197)
        ye, ze = lean.deck_edge(xs)
        truth = np.array([S.mesh_half_breadth(x, 0.05) for x in xs])
        self.assertTrue(((ye <= truth + 1e-4) & (ye > truth - 1e-4)).all())     # 甲板边缘不是影子轮廓，而是顶面的边（0.1 毫米以内）
        np.testing.assert_allclose(ze, S.DEPTH, atol=1e-4)
        self.assertTrue((ye < np.array([S.bilge(x)[0] for x in xs]) - 0.05).all())

    def test_sections_have_the_shape_of_the_rings(self):
        p = self.hull.section(10.0)[0]
        b, r = S.bilge(10.0)
        self.assertAlmostEqual(p.bounds[1], 0.0, places=6)
        self.assertAlmostEqual(p.bounds[3], S.DEPTH + S.CAMBER, places=5)
        full = 2 * b * S.DEPTH + 4 * b * S.CAMBER / 3 - 2 * (1 - np.pi / 4) * r * r    # 直舷、抛物线梁拱、圆弧舭部的面积；折线舭部略小
        self.assertLess(p.area, full)
        self.assertGreater(p.area, full - 0.1)
        self.assertEqual(self.hull.section(S.L + 5.0), [])
        self.assertAlmostEqual(self.hull.long_section(0.0)[0].area, S.L * (S.DEPTH + S.CAMBER), places=3)


class BuilderTests(Fixtures, unittest.TestCase):
    def assert_closed(self, m):
        self.assertTrue(quality(m)["closed_verified"], quality(m)["topology"])
        self.assertEqual(m.body_count, 1)

    def test_deck_follows_the_hull_top_and_stops_at_the_deck_edge(self):
        m, note = B.plate(self.hull, 0.0, S.L, 0.008, None, openings=[OPENING])
        self.assert_closed(m)
        v = m.vertices
        self.assertFalse(((v[:, 0] > 12.0 + 1e-9) & (v[:, 0] < 20.0 - 1e-9) & (np.abs(v[:, 1]) < 2.5 - 1e-9)).any())   # 开口里没有点
        self.assertTrue(np.isclose(v[:, 0], 12.0).any() and np.isclose(v[:, 0], 20.0).any())                             # 开口四边都有点
        self.assertTrue((np.abs(v[:, 1]) <= np.array([S.mesh_half_breadth(x) for x in v[:, 0]]) - 0.01 + 1e-9).all())
        zs = self.hull.top_z(v[:, 0], v[:, 1])                                  # 每个顶点不是上表面（下沉 1 毫米）就是下表面（再往下一个板厚）
        self.assertTrue(((np.abs(v[:, 2] - (zs - 0.001)) < 1e-6) | (np.abs(v[:, 2] - (zs - 0.009)) < 1e-6)).all())
        on_station = v[np.isin(np.round(v[:, 0], 6), np.round(STATIONS[24:97:24], 6))]      # 落在站上的顶点：高度就是这一站剖面的梁拱
        self.assertGreater(len(on_station), 200)
        truth = np.array([S.station_top(float(x), float(y)) for x, y in on_station[:, :2]])
        self.assertTrue(((np.abs(on_station[:, 2] - (truth - 0.001)) < 1e-6) | (np.abs(on_station[:, 2] - (truth - 0.009)) < 1e-6)).all())
        xf = np.linspace(0.0, S.L, 40001)
        area = np.trapezoid([2 * (S.mesh_half_breadth(x) - 0.01) for x in xf], xf) - 40.0
        self.assertAlmostEqual(m.volume / 0.008, area, delta=area * 0.002)
        self.assertIn("随船壳顶面", note)

    def test_deck_reaches_the_ends_of_the_hull(self):
        # 板的范围正好压在船壳首尾端点上（或者略伸出去一点）：端点上问不到顶面，原来会整整让掉一格（一个站距），首尾缺一条
        m, note = B.plate(self.hull, -0.37, S.L + 0.23, 0.008)
        self.assert_closed(m)
        self.assertTrue(-1e-3 < m.vertices[:, 0].min() < 0.01, m.vertices[:, 0].min())
        self.assertTrue(S.L - 0.01 < m.vertices[:, 0].max() < S.L + 1e-3, m.vertices[:, 0].max())
        self.assertIn("船壳在这里只到", note)

    def test_flat_plate_sits_at_its_height_inside_the_hull(self):
        m, note = B.plate(self.hull, 2.0, 38.0, 0.006, 0.8)
        self.assert_closed(m)
        zs = np.unique(np.round(m.vertices[:, 2], 6))
        np.testing.assert_allclose(zs, [0.793, 0.799], atol=1e-6)
        self.assertTrue((np.abs(m.vertices[:, 1]) <= np.array([S.bilge(x)[0] for x in m.vertices[:, 0]]) - 0.01 + 1e-9).all())
        self.assertTrue((m.vertices[:, 0] >= 2.0 - 1e-9).all() and (m.vertices[:, 0] <= 38.0 + 1e-9).all())
        self.assertIn("高 0.8 米", note)

    def test_plates_that_cannot_be_built_say_why(self):
        self.assertIsNone(B.plate(self.hull, 45.0, 60.0, 0.006, 0.8)[0])        # 船壳到不了
        self.assertIsNone(B.plate(self.hull, 2.0, 38.0, 0.0, 0.8)[0])           # 板厚不是正的
        self.assertIsNone(B.plate(self.hull, 2.0, 38.0, 0.006, 9.0)[0])         # 高过船壳
        self.assertIn("开口", B.plate(self.hull, 2.0, 38.0, 0.006, 0.8, openings=[[20.0, 10.0, 0, 1]])[1])

    def test_transverse_bulkhead_is_the_section_with_thickness(self):
        sec = self.hull.section(7.0)[0]
        m, note = B.bulkhead(self.hull, 0, 7.0, 0.006, [0.0, None], None)
        self.assert_closed(m)
        self.assertTrue(((m.vertices[:, 0] >= 7.0 - 0.003 - 1e-9) & (m.vertices[:, 0] <= 7.0 + 0.003 + 1e-9)).all())
        from shapely.geometry import Point
        self.assertTrue(all(sec.buffer(1e-6).covers(Point(y, z)) for y, z in m.vertices[:, 1:]))
        self.assertAlmostEqual(m.volume, sec.area * 0.006, delta=sec.area * 0.006 * 1e-3)
        m2, _ = B.bulkhead(self.hull, 0, 8.0, 0.006, [0.0, 1.0], [2.0, 3.5])
        self.assert_closed(m2)
        self.assertTrue(((m2.vertices[:, 1] >= 2.0 - 1e-9) & (m2.vertices[:, 1] <= 3.5 + 1e-9) & (m2.vertices[:, 2] <= 1.0 + 1e-9)).all())
        m3, note3 = B.bulkhead(self.hull, 0, 8.0, 0.006, [0.8, None], [2.0, None])       # 翼舱里的那一道：从 2 米到船壳、从内底到甲板
        self.assert_closed(m3)
        self.assertTrue(((m3.vertices[:, 1] >= 2.0 - 1e-9) & (m3.vertices[:, 2] >= 0.8 - 1e-9)).all())
        wing = self.hull.section(8.0)[0].intersection(__import__("shapely.geometry", fromlist=["box"]).box(2.0, 0.8, 20.0, 20.0))
        self.assertAlmostEqual(m3.volume, wing.area * 0.006, delta=wing.area * 0.006 * 1e-3)
        self.assertIn("y 2–", note3)
        self.assertIsNone(B.bulkhead(self.hull, 0, S.L + 5.0, 0.006)[0])
        self.assertIsNone(B.bulkhead(self.hull, 0, 8.0, 0.0)[0])

    def test_longitudinal_bulkhead_is_the_long_section_with_thickness(self):
        m, note = B.bulkhead(self.hull, 1, 0.0, 0.006, [0.8, None], [3.0, 30.0])
        self.assert_closed(m)
        self.assertTrue((np.abs(m.vertices[:, 1]) <= 0.003 + 1e-9).all())
        self.assertAlmostEqual(m.volume, 27.0 * (S.DEPTH + S.CAMBER - 0.8) * 0.006, delta=1e-4)

    def test_coaming_is_a_closed_ring(self):
        m, note = B.coaming([12.0, 20.0, -2.5, 2.5, 0.3], 3.2, 4.4, 0.006)
        self.assert_closed(m)
        self.assertAlmostEqual(m.volume, (2 * (8 + 5) - 8 * 0.3 + 2 * np.pi * 0.3) * 0.006 * 1.2, delta=0.002)   # 周长 × 板厚 × 高（折线圆角略短）
        m2, _ = B.coaming([12.0, 20.0, -2.5, 2.5, 0.3], None, 4.4, 0.006, self.hull.top_z)
        self.assert_closed(m2)
        bottom = m2.vertices[np.abs(m2.vertices[:, 2] - 4.4) > 1e-6]
        np.testing.assert_allclose(bottom[:, 2], self.hull.top_z(bottom[:, 0], bottom[:, 1]) - 0.001, atol=1e-6)
        self.assertIsNone(B.coaming([12.0, 20.0, -2.5, 2.5, 0.3], 4.4, 3.2, 0.006)[0])
        self.assertIsNone(B.coaming([12.0, 20.0, -2.5, 2.5, 0.3], None, 4.4, 0.4, self.hull.top_z)[0])

    def test_coaming_bottom_follows_a_deck_with_sheer_along_the_long_sides(self):
        # 甲板沿船长有脊弧（中段低、两头高）：长边的中段也要贴着甲板，不能只在四个角上取高度、中间连成直线
        sheer = lambda x, y: 4.0 + 0.01 * (np.asarray(x, float) - 16.0) ** 2
        m, note = B.coaming([12.0, 20.0, -2.5, 2.5, 0.3], None, 5.0, 0.006, sheer)
        self.assert_closed(m)
        bottom = m.vertices[np.abs(m.vertices[:, 2] - 5.0) > 1e-6]
        self.assertGreater(len(bottom), 100)
        np.testing.assert_allclose(bottom[:, 2], sheer(bottom[:, 0], bottom[:, 1]) - 0.001, atol=1e-6)
        outer, inner = B.matched_rings(B.roundrect(12.0, 20.0, -2.5, 2.5, 0.3), B.roundrect(12.006, 19.994, -2.494, 2.494, 0.294))
        lo = np.concatenate([sheer([p[0] for p in outer], [p[1] for p in outer]), sheer([p[0] for p in inner], [p[1] for p in inner])]) - 0.001
        n, expected = len(outer), 0.0
        for i in range(n):                                               # 一段一段的棱柱：底面四边形在平面上的面积 × 顶到四个底点平均高度
            j = (i + 1) % n
            q = np.array([outer[i], outer[j], inner[j], inner[i]])
            area = 0.5 * abs(np.dot(q[:, 0], np.roll(q[:, 1], -1)) - np.dot(q[:, 1], np.roll(q[:, 0], -1)))
            expected += area * (5.0 - 0.25 * (lo[i] + lo[j] + lo[n + i] + lo[n + j]))
        self.assertAlmostEqual(m.volume, expected, delta=1e-6)
        self.assertGreater(m.volume, 0.138)                              # 只在四个角上取高度的旧做法是 0.129
        self.assertIn("底边随甲板", note)

    def test_rounded_rectangle_has_tangent_points_and_straight_sides(self):
        from shapely.geometry import Polygon
        for ring, n, area in ((B.roundrect(12.0, 20.0, -2.5, 2.5, 0.3), 36, 40.0 - (4 - np.pi) * 0.09),      # 圆角 0.3：每个圆角 8 段，加 4 个切点
                              (B.roundrect(12.0, 20.0, -2.5, 2.5, 0.0), 4, 40.0),                              # 没有圆角：4 个角
                              (B.roundrect(12.0, 14.0, -1.0, 1.0, 1.0), 33, np.pi)):                           # 圆角收满（成了圆）：重合的切点只留一个
            self.assertEqual(len(ring), n)
            for a, b in zip(ring, ring[1:] + ring[:1]):                  # 直边都和坐标轴平行
                self.assertTrue(np.hypot(b[0] - a[0], b[1] - a[1]) < 0.5 or abs(a[0] - b[0]) < 1e-9 or abs(a[1] - b[1]) < 1e-9, (a, b))
            self.assertAlmostEqual(Polygon(ring).area, area, delta=0.03)         # 只是圆弧用弦代替的差（成了圆时最大，约 0.02）

    def test_prism_flat_following_and_bad_outlines(self):
        m, note = B.prism(self.hull, [[29.0, -2.0], [31.0, -2.0], [31.0, 2.0], [29.0, 2.0]], 3.2, 6.0)
        self.assert_closed(m)
        self.assertAlmostEqual(m.volume, 2.0 * 4.0 * 2.8, places=6)
        l_shape = [[22.0, -3.0], [27.0, -3.0], [27.0, 0.0], [24.0, 0.0], [24.0, 3.0], [22.0, 3.0]]
        m2, _ = B.prism(self.hull, l_shape, 3.2, 6.0)
        self.assert_closed(m2)
        self.assertAlmostEqual(m2.volume, (5.0 * 3.0 + 2.0 * 3.0) * 2.8, places=6)
        m3, note3 = B.prism(self.hull, [[22.0, -3.0], [27.0, -3.0], [27.0, 3.0], [22.0, 3.0]], None, 6.0, follow=True)
        self.assert_closed(m3)
        lower = m3.vertices[m3.vertices[:, 2] < 3.3]
        np.testing.assert_allclose(lower[:, 2], self.hull.top_z(lower[:, 0], lower[:, 1]) - 0.001, atol=1e-6)
        self.assertTrue((m3.vertices[:, 2] <= 6.0 + 1e-9).all() and (m3.vertices[:, 2] >= S.DEPTH - 0.002).all())
        self.assertIn("底边随船壳顶面", note3)
        self.assertIsNone(B.prism(self.hull, [[22.0, -3.0], [27.0, 3.0]], 3.2, 6.0)[0])
        self.assertIsNone(B.prism(self.hull, [[22.0, -3.0], [27.0, -3.0], [22.0, 3.0], [27.0, 3.0]], 3.2, 6.0)[0])       # 自相交
        self.assertIsNone(B.prism(self.hull, [[22.0, -3.0], [27.0, -3.0], [27.0, 3.0], [22.0, 3.0]], 6.0, 3.2)[0])          # 顶比底低
        self.assertIsNone(B.prism(self.hull, [[30.0, -3.5], [34.0, -3.5], [34.0, 3.5], [30.0, 3.5]], None, 6.0, follow=True)[0])   # 伸到船壳顶面以外

    def test_box_and_cylinder(self):
        m, _ = B.box_mesh([30.0, 0.0, 3.4], [1.0, 0.8, 0.6])
        self.assert_closed(m)
        np.testing.assert_allclose(m.bounds, [[29.5, -0.4, 3.1], [30.5, 0.4, 3.7]], atol=1e-9)
        c, _ = B.cylinder([5.0, -1.0, 0.9], [35.0, -1.0, 0.9], 0.1)
        self.assert_closed(c)
        self.assertAlmostEqual(c.volume, 12 * 0.1 ** 2 * np.sin(2 * np.pi / 24) * 30.0, delta=1e-9)    # 内接 24 边形的柱体

    def test_compartment_volume_against_point_sampling(self):
        vol, note = B.compartment_volume(self.hull, 2.0, 38.0, 0.8, 3.2)
        rng = np.random.default_rng(20261209)
        pts = np.column_stack([rng.uniform(2.0, 38.0, 60000), rng.uniform(-4.0, 4.0, 60000), rng.uniform(0.8, 3.2, 60000)])
        estimate = float(self.hull.mesh.contains(pts).mean()) * 36.0 * 8.0 * 2.4
        self.assertLess(abs(vol - estimate) / estimate, 0.015)
        half, _ = B.compartment_volume(self.hull, 2.0, 38.0, 0.8, 3.2, [0.0, 4.0])     # 船壳左右对称：半边正好是一半
        self.assertAlmostEqual(half, vol / 2, delta=vol / 2 * 1e-6)
        with self.assertRaises(ValueError):
            B.compartment_volume(self.hull, 10.0, 5.0, 0.8, 3.2)

    def test_ear_clipping_uses_every_point_and_covers_the_polygon(self):
        def covered(ring):
            """三角化结果：每个点都用到、每个三角形面积是正的；返回三角形面积之和（做不出来是 None）。"""
            tris = B.triangulate(ring)
            if tris is None:
                return None
            p = np.asarray(ring, float)
            areas = [B._area2(p[a], p[b], p[c]) / 2 for a, b, c in tris]
            assert sorted({i for t in tris for i in t}) == list(range(len(p))) and min(areas) > 0, tris
            return sum(areas)
        rect = B._ccw([(3.0, 3.36), (3.0, 0.8), (30.0, 0.8), (30.0, 3.36)] + [(29.667 - k / 3.0, 3.36) for k in range(80)])   # 一条边上有 80 个共线点
        self.assertAlmostEqual(covered(rect), 27.0 * 2.56, places=9)
        l_shape = B._ccw([[22.0, -3.0], [27.0, -3.0], [27.0, 0.0], [24.0, 0.0], [24.0, 3.0], [22.0, 3.0]])
        self.assertAlmostEqual(covered(l_shape), 5.0 * 3.0 + 2.0 * 3.0, places=9)
        self.assertEqual(covered(B._ccw([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)])), 1.0)
        self.assertIsNone(B.triangulate([(0.0, 0.0), (1.0, 0.0), (2.0, 0.0)]))                 # 一条直线
        self.assertIsNone(B.triangulate([(0.0, 0.0), (1.0, 0.0), (0.0, 0.0), (0.0, 1.0)]))     # 带一个尖刺

    def test_stiffeners_hug_the_hull(self):
        from shapely.geometry import Point
        m, note = B.stiffener(self.hull, 0, 7.0, 0.1, 0.008, None, [0.0, 2.0])             # 横向：平底加两舷，到 2 米高为止（上面开着口）
        self.assert_closed(m)
        sec = self.hull.section(7.0)[0]
        self.assertTrue(all(sec.buffer(1e-6).covers(Point(y, z)) and sec.exterior.distance(Point(y, z)) <= 0.1 + 1e-6 for y, z in m.vertices[:, 1:]))
        self.assertAlmostEqual(m.volume, 11.12 * 0.1 * 0.008, delta=11.12 * 0.1 * 0.008 * 0.03)
        self.assertTrue(((m.vertices[:, 0] >= 6.996) & (m.vertices[:, 0] <= 7.004)).all() and (m.vertices[:, 2] <= 2.0 + 1e-9).all())
        m2, _ = B.stiffener(self.hull, 0, 7.0, 0.1, 0.008, [2.0, 6.0], [1.0, None])           # 只留左舷一段：从 1 米高到甲板，连甲板顶上那一条
        self.assert_closed(m2)
        self.assertTrue(((m2.vertices[:, 1] >= 2.0 - 1e-9) & (m2.vertices[:, 1] <= S.half_breadth(7.0) + 1e-9) & (m2.vertices[:, 2] >= 1.0 - 1e-9)).all())
        m3, _ = B.stiffener(self.hull, 1, 0.5, 0.1, 0.008, [5.0, 35.0], [None, 0.5])          # 纵向：贴着龙骨的一根
        self.assert_closed(m3)
        self.assertAlmostEqual(m3.volume, 30.0 * 0.1 * 0.008, delta=1e-9)
        m4, _ = B.stiffener(self.hull, 2, 2.0, 0.1, 0.008, [12.0, 27.0], [0.0, 7.0])          # 水平：平行中段左舷 2 米高的一根
        self.assert_closed(m4)
        self.assertAlmostEqual(m4.volume, 15.0 * 0.1 * 0.008, delta=1e-9)
        off = np.array([S.mesh_half_breadth(x) for x in m4.vertices[:, 0]]) - m4.vertices[:, 1]
        self.assertTrue(((off >= -1e-6) & (off <= 0.1 + 1e-6)).all())
        m5, why = B.stiffener(self.hull, 0, 7.0, 0.1, 0.008)                                  # 整圈围死：带孔，画不了
        self.assertIsNone(m5)
        self.assertIn("带孔", why)
        self.assertIsNone(B.stiffener(self.hull, 0, 7.0, 0.0, 0.008, None, [0.0, 2.0])[0])
        self.assertIsNone(B.stiffener(self.hull, 0, S.L + 5.0, 0.1, 0.008, None, [0.0, 2.0])[0])

    def test_frame_positions(self):
        self.assertEqual([A.frame_x(FRAMES, f) for f in (0, 10, 20, 40, 53, 66, 80, -4)], [0.0, 5.0, 10.0, 20.0, 28.125, 36.25, 45.0, -2.0])   # 两头以外按最靠边那一段的肋距
        shifted = dict(FRAMES, x0=-3.0)
        self.assertEqual([A.frame_x(shifted, f) for f in (0, 40, 66, 80, -4)], [-3.0, 17.0, 33.25, 42.0, -5.0])
        self.assertEqual(A.frame_x({"ranges": [[3, 9, 0.5]], "x0": 1.0}, 0), -0.5)


class EvidenceTests(Fixtures, unittest.TestCase):
    def setUp(self):
        self.d = Drawings([f"GA={self.dir / 'ga.dxf'}"])
        self.h = self.__class__.h

    def item(self, source, **extra):
        return provenance(dict(id="X", source=source, **extra), self.d)

    def test_provenance_statuses(self):
        h = self.h
        self.assertEqual(self.item(dict(drawing="GA", handles=[h["deck"]], text="主甲板"))["status"], "traced")
        self.assertEqual(self.item(dict(drawing="GA", handles=[h["coaming"]]))["status"], "traced")
        self.assertEqual(self.item(dict(drawing="GA", handles=[h["deck"]], text="主甲板"), assumed_fields={"thickness": "图上没注"})["status"], "partial")
        self.assertEqual(self.item({"assumed": "测试"})["status"], "assumed")
        self.assertEqual(self.item(dict(drawing="GA", handles=[h["deck"], "FF"]))["status"], "handles_not_found")
        layer = self.d.docs["GA"].layers.get("0").dxf.handle
        self.assertEqual(self.item(dict(drawing="GA", handles=[h["deck"], layer]))["status"], "handles_not_found")   # 图层的句柄不是图上的实体
        other = Drawings([f"GA={self.dir / 'ga.dxf'}", f"ST={self.dir / 'ga.dxf'}"])          # 同一个构件在另一张图上的证据：各张图分开核
        both = lambda source: provenance(dict(id="X", source=source), other)
        two = both(dict(drawing="GA", handles=[h["deck"], h["coaming"]], text="主甲板", text_only=[h["coaming"]],
                        more=[dict(drawing="ST", handles=[h["deck"]], text="主甲板")]))
        self.assertEqual((two["status"], [m["status"] for m in two["more"]], two["text_only"]), ("traced", ["ok"], [h["coaming"]]))
        self.assertEqual(both(dict(drawing="GA", handles=[h["deck"]], more=[dict(drawing="ST", handles=["FF"])]))["status"], "handles_not_found")
        self.assertEqual(both(dict(drawing="GA", handles=[h["deck"]], more=[dict(drawing="ST", handles=[h["deck"]], text="不是图上的话")]))["status"], "text_mismatch")
        self.assertEqual(both(dict(drawing="GA", handles=[h["deck"]], more=[dict(drawing="XX", handles=[h["deck"]])]))["status"], "traced_unchecked")
        for bad in (dict(drawing="GA", handles=[h["deck"]], more=[dict(drawing="GA", handles=[h["coaming"]])]),
                    dict(drawing="GA", handles=[h["deck"]], more=[dict(drawing="ST", handles="A1")]),
                    dict(drawing="GA", handles=[h["deck"]], text_only=["FFFF"]), dict(drawing="GA", handles=[h["deck"]], text_only="A1")):
            with self.subTest(source=bad), self.assertRaises(ValueError):
                self.item(bad)
        self.assertEqual(self.item(dict(drawing="GA", handles=[h["deck"]], text="不是图上的话"))["status"], "text_mismatch")
        self.assertEqual(self.item(dict(drawing="NOPE", handles=["A1"]))["status"], "traced_unchecked")
        dim = self.item(dict(drawing="GA", handles=[h["bulkhead"]], text="2500"))
        self.assertEqual((dim["status"], dim["entities"][0]["type"], dim["entities"][0]["measurement"]), ("traced", "DIMENSION", 2500.0))
        self.assertEqual(self.item(dict(drawing="GA", handles=[h["block"]], text="测试块"))["status"], "traced")        # 块里的文字
        self.assertEqual(self.item(dict(drawing="GA", handles=[h["attrib"]], text="TEST-01"))["status"], "traced")      # 块的属性
        for bad in ({}, dict(drawing="GA"), dict(drawing="GA", handles=[]), dict(drawing="GA", handles="2F"), dict(drawing="GA", handles=[7]),
                    {"assumed": "  "}):
            with self.subTest(source=bad), self.assertRaises(ValueError):
                self.item(bad)
        with self.assertRaises(ValueError):
            self.item({"assumed": "x"}, assumed_fields={"thickness": " "})

    def test_notes_are_classified_and_block_their_targets(self):
        rows = [dict(id="HOUSE2"), dict(id="WINCH2"), dict(id="WINCH9")]
        notes = notes_of([dict(text="拆除 HOUSE2; EQUIPMENT WINCH1", targets=[])], self.d)
        self.assertEqual([(n["clause"], n["kind"]) for n in notes], [("拆除 HOUSE2", "removal"), ("EQUIPMENT WINCH1", "unclassified")])
        hit, unresolved = scan(notes, rows)
        self.assertEqual(sorted(hit), ["HOUSE2"])
        self.assertEqual(unresolved, [])
        notes2 = notes_of([dict(source=dict(drawing="GA", handles=[self.__class__.hb["note"]]))], Drawings([f"GA={self.dir / 'ga_notes.dxf'}"]))
        self.assertEqual(notes2[0]["clause"], "禁止安装 WINCH2")
        self.assertEqual(scan(notes2, rows)[0]["WINCH2"][0]["kind"], "prohibited")
        loose = notes_of([dict(text="暂缓就位")], self.d)
        hit, unresolved = scan(loose, rows)
        self.assertEqual((hit, unresolved[0]["clause"]), ({}, "暂缓就位"))

    def test_negative_notes_that_name_a_kind_of_member(self):
        """不带“安装”这类动作词的否定句，否定的是一类构件：原判法归不了类，认成禁止安装。对不到哪个编号的列出来、不拦；
        表里写明了 targets 的拦。技术要求一类的句子（没有设置的动作）不算。"""
        rows = [dict(id="BH2"), dict(id="WINCH2")]
        for clause in ("No transverse bulkheads are to be added in the open hold.", "敞舱内不得增设横舱壁", "货舱区域不设横舱壁"):
            notes = notes_of([dict(text=clause)], self.d)
            self.assertEqual((notes[0]["clause"], notes[0]["kind"], notes[0]["kind_name"]), (clause, "prohibited", "禁止安装"), clause)
            hit, unresolved = scan(notes, rows)
            self.assertEqual((hit, [u["clause"] for u in unresolved]), ({}, [clause]), clause)
        hit, unresolved = scan(notes_of([dict(text="No transverse bulkheads must be added", targets=["BH2"])], self.d), rows)
        self.assertEqual((sorted(hit), unresolved), (["BH2"], []))
        rows.append(dict(id="HOLD"))
        clause = "No transverse bulkheads are to be added in the open cargo hold at any frame."
        hit, unresolved = scan(notes_of([dict(text=clause)], self.d), rows)
        self.assertEqual((sorted(hit), hit["HOLD"][0]["plain_word_targets"], unresolved), (["HOLD"], ["HOLD"], []))    # id 是个普通的词：照拦，记下来要人核对
        hit, unresolved = scan(notes_of([dict(text=clause, targets=["HOLD"])], self.d), rows)
        self.assertEqual((sorted(hit), "plain_word_targets" in hit["HOLD"][0], unresolved), (["HOLD"], False, []))      # 表里写明了是它的，不用再核
        for clause in ("Deck load shall not exceed 5 t/m2", "舱壁设计不得小于规范要求", "No smoking on deck", "甲板以上不得焊接"):
            self.assertEqual(notes_of([dict(text=clause)], self.d)[0]["kind"], "unclassified", clause)
        doc = ezdxf.new("R2010")
        doc.modelspace().add_text("No pillars may be added inside the tank.")
        doc.saveas(str(self.dir / "ga_more.dxf"))
        found = scan_drawings(Drawings([f"GA={self.dir / 'ga_more.dxf'}"]))
        self.assertEqual([(n["clause"], n["kind"]) for n in found], [("No pillars may be added inside the tank.", "prohibited")])

    def test_drawing_scan_finds_negative_installation_notes(self):
        self.assertEqual(scan_drawings(self.d), [])
        kinds = {n["clause"]: n["kind"] for n in scan_drawings(Drawings([f"GA={self.dir / 'ga_notes.dxf'}"]))}
        self.assertEqual(kinds, {S.TEXTS["note"]: "prohibited", S.TEXTS["loose"]: "pending_installation"})


class CliTests(Fixtures, unittest.TestCase):
    def test_everything_traced_is_complete(self):
        plan = self.dir / "plan_complete.json"
        write_json(plan, complete_plan(self.h))
        out = self.dir / "out_complete"
        code, line, rec = run_cli(self.dir / "hull.glb", plan, out, [f"GA={self.dir / 'ga.dxf'}"])
        self.assertEqual(code, 0)
        self.assertEqual((rec["status"], rec["weak"], rec["issues"], rec["assumptions"]), ("complete", [], [], []))
        self.assertEqual(rec["frames"]["source"]["status"], "traced")
        self.assertEqual(rec["summary"]["totals"], dict(total=9, traced=9, partial=0, assumed=0, unverified=0, withheld=0, not_built=0, volume_only=1))
        self.assertEqual(sorted(rec["asset"]["installed"]), sorted(["deck__DECK1", "plate__TANKTOP1", "bulkhead__BH1", "coaming__COM1", "prism__HOUSE1",
                                                                      "box__WINCH1", "cylinder__PIPE1", "frame__FR30"]))
        self.assertTrue(rec["asset"]["readback_ok"])
        self.assertEqual(rec["hull"]["x_range_m"], [0.0, round(S.L, 4)])        # 船壳首尾的 x（原来两头加到了一起，只剩一个数）
        rows = {r["id"]: r for r in json.loads((out / "assembly-index.json").read_text(encoding="utf-8"))}
        self.assertEqual([r for r in rows if not rows[r]["installed"]], [])
        self.assertAlmostEqual(rows["HOLD1"]["volume_m3"], B.compartment_volume(self.hull, 2.0, 38.0, 0.8, 3.2)[0], delta=1e-3)
        np.testing.assert_allclose(rows["BH1"]["mesh"]["bounds_m"][0], [5.0 - 0.003, -S.half_breadth(5.0), 0.0], atol=2e-3)
        self.assertIsNone(rows["HOLD1"]["mesh"])
        report = json.loads((out / "assembly-report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["totals"]["traced"], 9)
        self.assertFalse(report["formal_calculation_authorized"])

    def test_assembly_glb_carries_contract_and_provenance(self):
        plan = self.dir / "plan_complete.json"
        write_json(plan, complete_plan(self.h))
        out = self.dir / "out_glb"
        self.assertEqual(run_cli(self.dir / "hull.glb", plan, out, [f"GA={self.dir / 'ga.dxf'}"])[0], 0)
        target = out / "assembly.glb"
        tree = A.glb_json(target)
        self.assertIs(tree["asset"]["extras"]["formal_calculation_authorized"], False)
        self.assertIs(tree["asset"]["extras"]["engineering_approved"], False)
        self.assertEqual(tree["asset"]["extras"]["coordinates"], contract("vessel", [0.0, 0.0, 0.0]))
        self.assertEqual(read_meta(target)["coordinates"], contract("vessel", [0.0, 0.0, 0.0]))
        scene = trimesh.load_scene(str(target), process=False)
        self.assertEqual(set(scene.geometry), {"hull"} | {f"{c}__{i}" for c, i in (("deck", "DECK1"), ("plate", "TANKTOP1"), ("bulkhead", "BH1"), ("coaming", "COM1"),
                                                                                 ("prism", "HOUSE1"), ("box", "WINCH1"), ("cylinder", "PIPE1"), ("frame", "FR30"))})
        back = convert(np.asarray(scene.geometry["hull"].vertices, float), "gltf_y_up", "vessel", contract("vessel", [0.0, 0.0, 0.0]))
        self.assertEqual(len(back), len(self.hull.mesh.vertices))
        a, b = back[np.lexsort(back.T[::-1])], self.hull.mesh.vertices[np.lexsort(self.hull.mesh.vertices.T[::-1])]
        self.assertTrue((np.abs(a - b)).max() < 2e-5)                           # 装配文件里的船壳就是拿进来的那个船壳（单精度存盘的误差以内）
        marks = {m["name"]: m["extras"]["arrangement"] for m in tree["meshes"] if m.get("name") != "hull"}
        self.assertEqual(sorted(marks), sorted(n for n in scene.geometry if n != "hull"))
        self.assertTrue(all(v["source_status"] == "traced" for v in marks.values()))
        self.assertTrue(all("arrangement" not in m.get("extras", {}) for m in tree["meshes"] if m.get("name") == "hull"))

    def test_assumptions_unverified_and_negative_notes_make_it_partial(self):
        plan = self.dir / "plan_partial.json"
        write_json(plan, partial_plan(self.h))
        out = self.dir / "out_partial"
        code, line, rec = run_cli(self.dir / "hull.glb", plan, out, [f"GA={self.dir / 'ga_notes.dxf'}"])
        self.assertEqual(code, 10)
        self.assertEqual(rec["status"], "partial")
        self.assertEqual(rec["summary"]["withheld"], ["HOUSE2", "WINCH2", "WINCH9"])
        t = rec["summary"]["totals"]
        self.assertEqual((t["total"], t["traced"], t["partial"], t["assumed"], t["unverified"], t["withheld"], t["not_built"]), (15, 6, 1, 5, 3, 3, 0))
        self.assertEqual(rec["summary"]["unresolved_notes"], 0)
        rows = {r["id"]: r for r in json.loads((out / "assembly-index.json").read_text(encoding="utf-8"))}
        self.assertEqual({i: [w["clause"] for w in r["withheld_by"]] for i, r in rows.items() if r["withheld_by"]},
                         {"HOUSE2": ["拆除 HOUSE2"], "WINCH2": ["禁止安装 WINCH2"], "WINCH9": ["WINCH9 暂缓就位"]})
        self.assertEqual({i: r["source"]["status"] for i, r in rows.items() if r["source"]["status"] != "traced"},
                         {"TANKTOP1": "partial", "BH7": "assumed", "LB1": "assumed", "LNG1": "assumed", "BH07_W": "assumed", "HOUSE1": "traced_unchecked", "HOUSE2": "assumed",
                          "WINCH1": "handles_not_found", "WINCH9": "text_mismatch"})
        scene = trimesh.load_scene(str(out / "assembly.glb"), process=False)
        self.assertEqual(set(scene.geometry), {"hull", "deck__DECK1", "plate__TANKTOP1", "bulkhead__BH1", "bulkhead__BH7", "bulkhead__LB1", "bulkhead__BH07_W", "frame__LNG1",
                                              "coaming__COM1", "prism__HOUSE1", "box__WINCH1", "cylinder__PIPE1"})
        np.testing.assert_allclose(rows["BH1"]["mesh"]["bounds_m"][0][:2], [5.0 - 0.003, -S.half_breadth(5.0)], atol=2e-3)    # 10 号肋位在 x=5
        weak = {w.split(":")[0] for w in rec["weak"]}
        self.assertEqual(weak, {"frames_assumed", "components_not_all_traced", "components_withheld"})
        self.assertTrue(any(a.startswith("TANKTOP1：thickness 按假设") for a in rec["assumptions"]))
        self.assertTrue(any(a.startswith("被拦住、没有装：WINCH2") for a in rec["assumptions"]))

    def test_negative_notes_that_name_nothing_are_listed(self):
        plan = self.dir / "plan_complete.json"
        write_json(plan, complete_plan(self.h))
        code, line, rec = run_cli(self.dir / "hull.glb", plan, self.dir / "out_loose", [f"GA={self.dir / 'ga_notes.dxf'}"])
        self.assertEqual(code, 10)
        self.assertEqual(sorted(n["clause"] for n in rec["unresolved_notes"]), sorted([S.TEXTS["note"], S.TEXTS["loose"]]))
        self.assertIn("unresolved_notes: 2 条否定、待定、拆除、备选的安装文字说不到具体构件", rec["weak"])
        self.assertEqual(rec["summary"]["installed"], 8)

    def test_a_plain_word_id_hit_by_a_note_is_flagged(self):
        """构件的 id 是个普通的英文词（HOLD），说明里正好有这个词：拦住了，回执里单列一项说明是怎么对上的，要人核对。"""
        plan = self.dir / "plan_plain.json"
        p = complete_plan(self.h)
        next(c for c in p["components"] if c["id"] == "HOLD1")["id"] = "HOLD"
        p["notes"] = [dict(text="No pillars may be added inside the cargo hold at any frame.")]
        write_json(plan, p)
        code, line, rec = run_cli(self.dir / "hull.glb", plan, self.dir / "out_plain", [f"GA={self.dir / 'ga.dxf'}"])
        self.assertEqual((code, rec["summary"]["withheld"], rec["summary"]["installed"], rec["summary"]["unresolved_notes"]), (10, ["HOLD"], 8, 0))
        self.assertIn("components_withheld: 1 个构件被否定、待定、拆除、备选的安装文字拦住，没有装", rec["weak"])
        self.assertIn("note_target_plain_word: ['HOLD'] 的 id 是个普通的英文词，说明里的同一个词对上了它——核对它是不是真的被说到了（表里写明 targets，或者 id 带上编号）",
                      rec["weak"])
        self.assertEqual([(n["clause"], n["kind"]) for n in rec["notes"]], [("No pillars may be added inside the cargo hold at any frame.", "prohibited")])

    def test_a_component_without_the_drawing_open_is_unverified(self):
        plan = self.dir / "plan_complete.json"
        write_json(plan, complete_plan(self.h))
        code, line, rec = run_cli(self.dir / "hull.glb", plan, self.dir / "out_unchecked")
        self.assertEqual(code, 10)
        self.assertEqual(rec["summary"]["totals"]["unverified"], 9)
        self.assertTrue(any(w.startswith("components_not_all_traced: 9 个构件不是“来自图纸且句柄核对无误”（部分假设 0，假设 0，没核上 9）") for w in rec["weak"]), rec["weak"])
        self.assertIn("没核上 9）；没核上的是 DECK1、TANKTOP1、BH1、COM1、HOUSE1、WINCH1、PIPE1、FR30、HOLD1", " ".join(rec["weak"]))

    def test_a_hull_without_coordinate_contract_is_blocked_with_a_reason(self):
        """来源不明的船壳 GLB（没有坐标契约）：是输入的问题，报阻塞并说清缺什么、怎么办，不报成程序失败。"""
        trimesh.creation.box(extents=[10.0, 2.0, 1.0]).export(self.dir / "bare_hull.glb")     # 封闭的一整块，但没有 asset.extras.coordinates
        write_json(self.dir / "plan_for_bare.json", complete_plan(self.h))
        code, line, rec = run_cli(self.dir / "bare_hull.glb", self.dir / "plan_for_bare.json", self.dir / "out_bare_hull")
        self.assertEqual((code, rec["status"]), (4, "blocked"))
        self.assertIn("坐标契约", rec["error"]["message"])
        self.assertFalse((self.dir / "out_bare_hull" / "assembly.glb").exists())

    def test_invalid_inputs_are_blocked(self):
        hull = self.dir / "hull.glb"
        (self.dir / "not_a_glb.glb").write_text("这不是船壳", encoding="utf-8")
        cases = {}
        base = complete_plan(self.h)
        cases["no_schema"] = dict(components=base["components"])
        cases["no_components"] = dict(schema="arrangement/1", components=[])
        c = json.loads(json.dumps(base)); del c["components"][0]["source"]; cases["no_source"] = c
        c = json.loads(json.dumps(base)); del c["frames"]; cases["frame_without_table"] = c
        c = json.loads(json.dumps(base)); c["frames"]["ranges"] = [[0, 40, 0.5], [41, 66, 0.6]]; cases["frames_gap"] = c
        c = json.loads(json.dumps(base)); c["components"][1]["class"] = "star"; cases["unknown_class"] = c
        c = json.loads(json.dumps(base)); c["components"][1]["id"] = "DECK1"; cases["duplicate_id"] = c
        c = json.loads(json.dumps(base)); c["components"][1]["geometry"]["thickness"] = "厚"; cases["text_number"] = c
        c = json.loads(json.dumps(base)); c["components"][2]["geometry"]["z"] = 3.0; cases["z_not_pair"] = c
        c = json.loads(json.dumps(base)); c["components"][1]["source"] = {"assumed": " "}; cases["empty_reason"] = c
        c = json.loads(json.dumps(base)); c["components"][1]["geometry"] = [1, 2]; cases["geometry_not_object"] = c
        c = json.loads(json.dumps(base)); c["components"][1]["geometry"]["openings"] = [[[5, 9, 0, 1]]]; cases["bad_opening"] = c
        c = json.loads(json.dumps(base)); c["notes"] = {"text": "x"}; cases["notes_not_list"] = c
        for name, plan in cases.items():
            with self.subTest(case=name):
                path = self.dir / f"plan_{name}.json"
                write_json(path, plan)
                out = self.dir / f"out_{name}"
                code, line, rec = run_cli(hull, path, out, [f"GA={self.dir / 'ga.dxf'}"])
                self.assertEqual(code, 4)
                self.assertEqual((rec["status"], rec["error"]["type"]), ("blocked", "ValueError"))
                self.assertFalse((out / "assembly.glb").exists())
        code, line, rec = run_cli(self.dir / "not_a_glb.glb", self.dir / "plan_no_schema.json", self.dir / "out_bad_hull")
        self.assertEqual((code, rec["status"]), (4, "blocked"))
        self.assertIn("船壳读不了", rec["error"]["message"])
        (self.dir / "plan_broken.json").write_text("{这不是", encoding="utf-8")
        code, line, rec = run_cli(hull, self.dir / "plan_broken.json", self.dir / "out_broken")
        self.assertEqual((code, rec["status"]), (4, "blocked"))
        good = self.dir / "plan_complete.json"
        write_json(good, base)
        with self.assertRaises(SystemExit) as ctx:
            run_cli(hull, good, self.dir / "out_no_schema")
        self.assertEqual(ctx.exception.code, 2)                                  # 输出目录已经存在
        with self.assertRaises(SystemExit) as ctx:
            run_cli(self.dir / "missing.glb", good, self.dir / "out_missing")
        self.assertEqual(ctx.exception.code, 2)                                  # 输入文件不存在

    def test_a_program_error_is_a_failure_with_a_receipt(self):
        good = self.dir / "plan_complete.json"
        write_json(good, complete_plan(self.h))
        with patch.object(A, "check_mesh", side_effect=RuntimeError("模拟程序出错")):
            code, line, rec = run_cli(self.dir / "hull.glb", good, self.dir / "out_failed", [f"GA={self.dir / 'ga.dxf'}"])
        self.assertEqual((code, rec["status"], rec["error"]["type"]), (1, "failed", "RuntimeError"))
        self.assertIn("模拟程序出错", (self.dir / "out_failed" / "error.log").read_text(encoding="utf-8"))
        self.assertFalse((self.dir / "out_failed" / "assembly.glb").exists())

    def test_thickness_that_is_not_positive_is_said_plainly(self):
        """T09：板厚是负数或零，当面说“板厚要大于零”；以前到后面才以一句不相干的“x 要写成 2 个数的列表”报出来。"""
        for k, bad in enumerate((-0.006, 0.0)):
            plan = json.loads(json.dumps(complete_plan(self.h)))
            plan["components"][1]["geometry"]["thickness"] = bad
            path = self.dir / f"plan_thickness_{k}.json"
            write_json(path, plan)
            code, line, rec = run_cli(self.dir / "hull.glb", path, self.dir / f"out_thickness_{k}", [f"GA={self.dir / 'ga.dxf'}"])
            self.assertEqual((code, rec["status"]), (4, "blocked"))
            self.assertIn("TANKTOP1 的 geometry.thickness 要大于零", rec["error"]["message"])
            self.assertFalse((self.dir / f"out_thickness_{k}" / "assembly.glb").exists())

    def test_a_component_outside_the_hull_is_not_built_and_said_by_name(self):
        """T09：构件放在船壳范围以外：这一个搭不出来，别的照搭；回执的弱项和索引里都点名说清，不报成程序出错。"""
        plan = json.loads(json.dumps(complete_plan(self.h)))
        plan["views"] = {"profile": dict(drawing="GA", origin=[0.0, 0.0], units_per_m=100.0, axes="xz")}
        plan["components"][2]["geometry"] = dict(x=500.0, thickness=0.006, z=[0.0, None])          # BH1：从按肋位改成放在 x = 500 米
        plan["components"][2]["source"]["view"] = "profile"                                      # 它带着要互核的图元
        path = self.dir / "plan_outside.json"
        write_json(path, plan)
        code, line, rec = run_cli(self.dir / "hull.glb", path, self.dir / "out_outside", [f"GA={self.dir / 'ga.dxf'}"])
        self.assertEqual((code, rec["status"]), (10, "partial"))
        self.assertTrue(any(w.startswith("components_not_built: 1 个构件在这条船壳上搭不出来：BH1") for w in rec["weak"]), rec["weak"])
        rows = json.loads((self.dir / "out_outside" / "assembly-index.json").read_text(encoding="utf-8"))
        row = next(r for r in rows if r["id"] == "BH1")
        self.assertEqual((row["built"], row["geometry_check"]["status"]), (False, "not_checked"))
        self.assertTrue(row["geometry_note"])
        self.assertTrue((self.dir / "out_outside" / "assembly.glb").is_file())

    def test_the_weak_entry_names_the_components_whose_handles_were_not_found(self):
        """T09：布置表里的句柄在图上找不到：那个构件记成“句柄在图上找不到”、不算来自图纸，弱项里点名（以前只有个数）。"""
        plan = json.loads(json.dumps(complete_plan(self.h)))
        plan["components"][0]["source"]["handles"] = ["DEAD"]
        path = self.dir / "plan_lost_handle.json"
        write_json(path, plan)
        code, line, rec = run_cli(self.dir / "hull.glb", path, self.dir / "out_lost", [f"GA={self.dir / 'ga.dxf'}"])
        self.assertEqual((code, rec["status"]), (10, "partial"))
        entry = next(w for w in rec["weak"] if w.startswith("components_not_all_traced"))
        self.assertTrue(entry.endswith("没核上 1）；没核上的是 DECK1"), entry)

    def test_an_unreadable_drawing_blocks_with_its_name(self):
        """T09：布置表引用的图纸读不进来（截断的 DXF）：报阻塞、说出是哪张图，不报成程序失败。"""
        whole = (self.dir / "ga.dxf").read_bytes()
        (self.dir / "cut.dxf").write_bytes(whole[: len(whole) // 2])
        write_json(self.dir / "plan_cut.json", complete_plan(self.h))
        code, line, rec = run_cli(self.dir / "hull.glb", self.dir / "plan_cut.json", self.dir / "out_cut", [f"GA={self.dir / 'cut.dxf'}"])
        self.assertEqual((code, rec["status"]), (4, "blocked"))
        self.assertTrue(rec["error"]["message"].startswith("GA"), rec["error"]["message"])
        self.assertIn("DXF 读不了", rec["error"]["message"])
        self.assertFalse((self.dir / "out_cut" / "assembly.glb").exists())

    def test_two_runs_are_byte_identical(self):
        good = self.dir / "plan_complete.json"
        write_json(good, complete_plan(self.h))
        outs = []
        for name in ("out_det1", "out_det2"):
            self.assertEqual(run_cli(self.dir / "hull.glb", good, self.dir / name, [f"GA={self.dir / 'ga.dxf'}"])[0], 0)
            outs.append({f.name: f.read_bytes() for f in (self.dir / name).iterdir()})
        self.assertEqual(outs[0], outs[1])


if __name__ == "__main__":
    unittest.main()
