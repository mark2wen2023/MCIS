"""合成型线图的发生器和独立评分器的自检。

发生器：真值不随画法变（旋转、镜像、单位、型值表写法只改图，不改船型）；解析体积对得上可以直接算出来的数；画出来的图读得回来。
评分器：各个量距离、切剖面、算面积、算体积的小函数对已知几何给已知的数；拿真值自己织一张网格去评，误差应当几乎为零——
评分器若在这张网格上量出明显的误差，那是它自己的底噪，不能算到被检验的流程头上。
只用现场生成的合成船型（随意取的圆整数），不读任何真实图纸。"""
import atexit
import json
import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import ezdxf
import numpy as np
import trimesh
from shapely.geometry import Polygon, box as shapely_box

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
import score as S                                             # noqa: E402
from linesplan.dxfio import Drawing                          # noqa: E402
from linesplan.hull import cap_tris                          # noqa: E402
from synth_lines_plan import CASES, DEFAULT_STYLE, Form, Hull, build   # noqa: E402

# 小船型：只有 5 个站，织网格、切剖面都快
TINY = Form(name="tiny", L=8.0, B=2.4, D=1.0, n=4, stations=[0, 1, 2, 3, 4], wls=[0.3, 0.6, 0.9], buttocks=[0.5, 1.0],
            aft_body=1.0, fore_body=3.0, bow_overhang=0.4, bilge=0.15, camber=0.03, sheer_aft=0.02, sheer_fwd=0.04,
            drafts={"A": 0.5, "B": 0.6})


def by_girth(P, n):
    """闭合折线 P 按围长等分取 n 个点（首尾不重复）。"""
    Q = np.vstack([P, P[:1]])
    u = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(Q, axis=0).T))])
    t = np.linspace(0.0, u[-1], n, endpoint=False)
    return np.column_stack([np.interp(t, u, Q[:, 0]), np.interp(t, u, Q[:, 1])])


def exact_mesh(hull, dx=0.05, n=400):
    """拿真值剖面织一张封闭网格（船体坐标）：每隔 dx 一圈（首柱头前一小段一圈比一圈密），相邻两圈逐点连成侧面，两端用端盖封上。
    每圈是闭合真值折线按围长等分取的点（都在真值上）；甲板边线那个直角折点用离它最近的取样点放上去，不然角会被切掉。
    不经过被检验的流程。"""
    r0 = dx / 0.3                                                 # 这一段到首柱头的距离每圈缩三成：第一圈的间距正好是 dx
    xs = [x for x in np.arange(0.0, hull.x_tip, dx) if x < hull.x_tip - r0 - 1e-9]
    x = hull.x_tip - r0
    while x < hull.x_tip - 0.004:
        xs.append(float(x))
        x = hull.x_tip - 0.7 * (hull.x_tip - x)
    xs = np.r_[xs, hull.x_tip]
    secs = [S.truth_section(hull, x) for x in xs]
    apex = len(secs[-1]) < 3 or np.ptp(secs[-1][:, 0]) <= 1e-9
    rings = []
    for x, s in zip(xs[:-1] if apex else xs, secs[:-1] if apex else secs):
        r = by_girth(s, n)
        _, zd, yd, _, _, _ = hull.params(x)
        for v in (np.array([yd, zd]), np.array([-yd, zd])):      # 左右两舷的甲板边线
            r[int(np.argmin(np.hypot(*(r - v).T)))] = v
        rings.append(r)
    xr = xs[:-1] if apex else xs
    V = np.vstack([np.column_stack([np.full(n, x), r]) for x, r in zip(xr, rings)])
    F = []
    for k in range(len(rings) - 1):
        a, b = k * n, (k + 1) * n
        i = np.arange(n)
        F += np.column_stack([a + i, b + (i + 1) % n, b + i]).tolist()
        F += np.column_stack([a + i, a + (i + 1) % n, b + (i + 1) % n]).tolist()
    if apex:
        off = len(V)
        V = np.vstack([V, [[hull.x_tip, 0.0, float(secs[-1][0, 1])]]])
        a = (len(rings) - 1) * n
        F += np.column_stack([a + np.arange(n), a + (np.arange(n) + 1) % n, np.full(n, off)]).tolist()
    else:
        F += (np.array(cap_tris(rings[-1])) + (len(rings) - 1) * n).tolist()
    F += np.array(cap_tris(rings[0]))[:, ::-1].tolist()
    m = trimesh.Trimesh(V, np.array(F), process=False)
    if m.volume < 0:
        m.invert()
    return m


class GeneratorTruthTests(unittest.TestCase):
    """真值是解析的，要经得起独立的算法。"""

    def test_box_form_volume_is_exact(self):
        """平行中体贯通全船、没有舭部圆角、没有梁拱和舷弧：体积就是 长 × 宽 × 吃水。"""
        f = Form(name="box", L=20.0, B=10.0, D=4.0, n=10, aft_body=0.0, fore_body=10.0, bow_overhang=0.0, bilge=0.0, camber=0.0,
                 sheer_aft=0.0, sheer_fwd=0.0, stern_rise=0.0, stern_bottom=1.0, stern_deck=1.0, bow_deck=1.0, bow_bottom_exp=50.0)
        hull = Hull(f)
        for draft in (1.0, 2.5, 4.0):
            v = hull.volume(draft)["volume_m3"]
            self.assertAlmostEqual(v / (f.L * f.B * draft), 1.0, places=5)
        self.assertAlmostEqual(hull.volume(camber=True)["volume_m3"] / (f.L * f.B * f.D), 1.0, places=6)
        self.assertAlmostEqual(hull.volume(2.0)["waterplane_m2"], f.L * f.B, places=6)
        self.assertAlmostEqual(hull.volume(2.0)["lcb_m"], f.L / 2, places=6)

    def test_volume_converges(self):
        """默认的积分分辨率（沿船长 3000、沿高度 200）与再细四倍的积分差不到万分之三：真值自身的截断误差有多大，心里要有数。"""
        for case in ("boxy", "knuckle", "round"):
            hull = Hull(CASES[case])
            a = hull.volume()["volume_m3"]
            b = hull.volume(nx=12000, nz=800)["volume_m3"]
            self.assertLess(abs(a / b - 1.0), 3e-4, case)

    def test_section_area_integrates_to_volume(self):
        """排水体积 = 各站剖面在吃水以下那一块的面积沿船长的积分（另一种算法：多边形裁剪求面积，再沿船长积分）。"""
        hull = Hull(CASES["round"])
        draft = 3.0
        xs = np.linspace(0.0, hull.x_tip, 1501)
        areas = []
        for x in xs:
            T = S.truth_section(hull, x)
            areas.append(Polygon(T).intersection(shapely_box(-1e3, -1e3, 1e3, draft)).area if len(T) >= 3 else 0.0)
        v = float(np.trapezoid(areas, xs))
        self.assertLess(abs(v / hull.volume(draft)["volume_m3"] - 1.0), 2e-3)

    def test_sections_are_monotone_and_reach_the_designed_ends(self):
        """剖面自船底向外走，高度不降低、半宽不减小；平行中体里就是设计的平底、舭部半径、甲板边线。"""
        for case in ("boxy", "knuckle", "round"):
            f = CASES[case]
            hull = Hull(f)
            for x in np.linspace(0.0, hull.x_tip, 121):
                P = S.exact_half(hull, x)
                if len(P) < 3:
                    continue
                self.assertTrue(bool((np.diff(P[:, 1]) >= -1e-9).all()), f"{case} x={x:.2f} 高度降低")
                self.assertTrue(bool((np.diff(P[:, 0]) >= -1e-9).all()), f"{case} x={x:.2f} 半宽减小")
            x = f.n / 2 * hull.dx
            zk, zd, yd, yb, rc, hk = hull.params(x)
            self.assertAlmostEqual(zk, 0.0, places=9)
            self.assertAlmostEqual(yd, f.B / 2, places=9)
            self.assertAlmostEqual(yb, f.B / 2 - f.bilge, places=9)
            self.assertAlmostEqual(rc, min(f.bilge, 0.9 * (yd - yb), 0.45 * (zd - zk)), places=9)   # 放得下的半径：不超过宽度的九成
            self.assertAlmostEqual(zd, f.D, places=9)
            self.assertIsNone(hk, "平行中体里不该有折角")

    def test_table_cells_match_section_functions(self):
        """型值表每一格的数 = 剖面在那个高度上的半宽、在那个半宽上的高度；没有这个点的格是空的。"""
        hull = Hull(CASES["knuckle"])
        for row in hull.table():
            x = row["station"] * hull.dx
            for z, y in row["wl"].items():
                yy = hull.y_of(x, z)
                self.assertEqual(y is None, not np.isfinite(yy) or yy <= 1e-9)
                if y is not None:
                    self.assertAlmostEqual(y, yy, places=12)
            for y, z in row["buttock"].items():
                zz = hull.z_of(x, y)
                self.assertEqual(z is None, not np.isfinite(zz))
                if z is not None:
                    self.assertAlmostEqual(z, zz, places=12)
            self.assertEqual(row["bl"] is not None, row["bottom"] <= 1e-9 and row["bl"] is not None)

    def test_knuckle_only_forward_of_its_start(self):
        f = CASES["knuckle"]
        hull = Hull(f)
        self.assertIsNone(hull.knuckle_z(f.knuckle_from * hull.dx - 1e-6))
        self.assertIsNotNone(hull.knuckle_z(f.knuckle_from * hull.dx + 1e-6))
        x = hull.x_tip
        zk, zd, _, _, _, hk = hull.params(x)
        self.assertAlmostEqual(hk / (zd - zk), f.knuckle_frac, places=6)   # 首柱头处折角在设计高度上


_TMP = Path(tempfile.mkdtemp(prefix="synth-lines-plan-"))
atexit.register(shutil.rmtree, _TMP, True)
_BUILT = {}


def build_once(form, style):
    """画一张合成图要几秒钟：同一张图（同一船型、同一画法）整个测试过程只画一次。返回 (DXF 路径, 真值字典)。"""
    key = (form.name, json.dumps(style, sort_keys=True, default=str))
    if key not in _BUILT:
        out = _TMP / f"d{len(_BUILT)}"
        out.mkdir()
        dxf, t = build(form, style, out)
        _BUILT[key] = (dxf, t)
    return _BUILT[key]


class GeneratorDrawingTests(unittest.TestCase):
    """画出来的图：画法只改图、不改真值；图能被流程的读图模块读回来。"""

    def build(self, style, case="tiny", form=TINY):
        dxf, t = build_once(form, style)
        return dxf, t, dxf.parent

    def test_truth_does_not_depend_on_drawing_style(self):
        styles = [{}, dict(rot=90, mirror=True), dict(units_per_m=20.0, insunits=4, table_quantum=0.01), dict(curve="fit_only", blank="above"),
                  dict(bigfont_escape=True, one_text=True, noise_mm=0.5), dict(body_stations="all", bilge_evidence="rdim")]
        truths, files = [], []
        for i, st in enumerate(styles):
            dxf, t, _ = self.build(st, case=f"v{i}")
            truths.append(t["truth"])
            files.append(dxf.read_bytes())
            self.assertEqual(t["style"], dict(DEFAULT_STYLE, **st))
        for t in truths[1:]:
            self.assertEqual(t, truths[0])
        self.assertEqual(len(set(files)), len(styles), "画法不同，图应当不同")

    def test_drawing_is_read_back_by_the_pipeline_reader(self):
        dxf, t, _ = self.build({})
        d = Drawing(dxf)
        texts = [x.text for x in d.texts]
        self.assertIn("型线图", texts)
        self.assertTrue(any(x.startswith("站距") for x in texts))
        self.assertTrue(any("主甲板边线" in x for x in texts))
        self.assertGreater(len(d.curves), 15)
        self.assertEqual(t["layout"]["drawn_stations"], [0.0, 1.0, 2.0, 3.0, 4.0])              # 小船型：首尾各几站加上中间三站，就是全部

    def test_bigfont_escape_is_decoded(self):
        dxf, _, _ = self.build(dict(bigfont_escape=True))
        doc = ezdxf.readfile(dxf)
        raw = [e.dxf.text for e in doc.modelspace() if e.dxftype() == "TEXT"]
        self.assertTrue(any("\\M+" in x for x in raw))
        self.assertTrue(all("\\M+" not in x.text for x in Drawing(dxf).texts))
        self.assertTrue(any("主甲板边线" in x.text for x in Drawing(dxf).texts))

    def test_slash_marks_missing_cells_and_can_be_omitted(self):
        for slash in (True, False):
            dxf, t, _ = self.build(dict(slash=slash))
            doc = ezdxf.readfile(dxf)
            diag = 0
            for e in doc.modelspace():
                if e.dxftype() == "LINE":
                    a, b = e.dxf.start, e.dxf.end
                    if abs(a.x - b.x) > 1e-9 and abs(a.y - b.y) > 1e-9:
                        diag += 1
            missing = sum(1 for row in t["truth"]["table"] for k in ("bl", "wl", "buttock")
                          for v in (row[k].values() if isinstance(row[k], dict) else [row[k]]) if v is None)
            self.assertEqual(diag, missing if slash else 0)

    def test_blank_means_same_as_above_leaves_fewer_numbers(self):
        def numbers(dxf):
            return sum(1 for e in ezdxf.readfile(dxf).modelspace() if e.dxftype() == "TEXT" and e.dxf.text.replace(".", "", 1).isdigit())
        full = numbers(self.build({})[0])
        blank = numbers(self.build(dict(blank="above"))[0])
        self.assertLess(blank, full)

    def test_station_lines_follow_scale_and_rotation(self):
        """站线是贯穿两个视图的一组等长、等间距的竖线：张数 = 站数，间距 = 站距 × 每米图纸单位；整张图转过 90 度后它们变成横线。
        不按“最长的竖线”找：型值表的列线可以比站线长。"""

        def station_lines(doc, vertical, step):
            groups = {}
            for e in doc.modelspace():
                if e.dxftype() != "LINE":
                    continue
                a, b = e.dxf.start, e.dxf.end
                if vertical and abs(a.x - b.x) < 1e-9:
                    groups.setdefault(round(abs(a.y - b.y), 3), set()).add(round(a.x, 3))
                if not vertical and abs(a.y - b.y) < 1e-9:
                    groups.setdefault(round(abs(a.x - b.x), 3), set()).add(round(a.y, 3))
            for pos in groups.values():
                pos = sorted(pos)
                if len(pos) == len(TINY.stations) and np.allclose(np.diff(pos), step):
                    return pos
            return []

        v = station_lines(ezdxf.readfile(self.build(dict(units_per_m=20.0))[0]), True, TINY.L / TINY.n * 20.0)
        self.assertEqual(len(v), len(TINY.stations))
        self.assertAlmostEqual(max(v) - min(v), TINY.L * 20.0, places=6)
        h = station_lines(ezdxf.readfile(self.build(dict(rot=90, units_per_m=20.0))[0]), False, TINY.L / TINY.n * 20.0)
        self.assertEqual(len(h), len(TINY.stations))
        self.assertAlmostEqual(max(h) - min(h), TINY.L * 20.0, places=6)
        self.assertEqual(station_lines(ezdxf.readfile(self.build({})[0]), False, TINY.L / TINY.n), [], "没转过的图里站线是竖的，不该在横线里找到")

    def test_body_stations_option(self):
        self.assertEqual(self.build({})[1]["layout"]["drawn_stations"], [0.0, 1.0, 2.0, 3.0, 4.0])
        self.assertEqual(self.build(dict(body_stations="all"))[1]["layout"]["drawn_stations"], [0.0, 1.0, 2.0, 3.0, 4.0])
        self.assertEqual(self.build(dict(body_stations=[1, 3]))[1]["layout"]["drawn_stations"], [1.0, 3.0])
        self.assertEqual(self.build({}, case="b", form=CASES["boxy"])[1]["layout"]["drawn_stations"],
                         [0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 9.0, 10.0, 11.0, 15.0, 16.0, 17.0, 18.0, 19.0, 20.0])


class ScorerPrimitiveTests(unittest.TestCase):
    """评分器量几何的小函数：对已知几何给已知的数。"""

    def test_point_to_segment_distances(self):
        P = np.array([[0.0, 0.0], [1.0, 0.0], [3.0, 4.0], [0.5, 0.5]])
        A = np.array([[0.0, 1.0], [2.0, 0.0]])
        B = np.array([[2.0, 1.0], [2.0, 2.0]])
        d = S.dist_points_segments(P, A, B)
        self.assertEqual(d[0], 1.0)                                   # 正上方
        self.assertEqual(d[1], 1.0)                                   # 两条线段各距 1
        self.assertTrue(math.isclose(d[2], math.sqrt(1.0 ** 2 + 2.0 ** 2)))   # 到第二条线段的上端点
        self.assertEqual(d[3], 0.5)                                  # 到第一条线段的垂足落在线段上

    def test_loops_area(self):
        square = np.array([[[0, 0], [2, 0]], [[2, 0], [2, 2]], [[2, 2], [0, 2]], [[0, 2], [0, 0]]], float)
        self.assertAlmostEqual(S.loops_area(square)[0], 4.0)
        self.assertEqual(S.loops_area(square)[1], 1)
        hole = np.array([[[0.5, 0.5], [1.5, 0.5]], [[1.5, 0.5], [1.5, 1.5]], [[1.5, 1.5], [0.5, 1.5]], [[0.5, 1.5], [0.5, 0.5]]], float)
        a, n = S.loops_area(np.vstack([square, hole]))
        self.assertAlmostEqual(a, 3.0)
        self.assertEqual(n, 2)
        self.assertNotEqual(S.loops_area(square[:3])[0], S.loops_area(square[:3])[0])   # 缺一段：面积是 nan
        self.assertEqual(S.loops_area(square[:3])[1], 1)

    def test_half_breadth(self):
        seg = np.array([[[0, 0], [3, 0]], [[3, 0], [3, 2]], [[3, 2], [0, 2]], [[0, 2], [-3, 2]], [[-3, 2], [-3, 0]], [[-3, 0], [0, 0]]], float)
        self.assertEqual(S.half_breadth(seg, 0.0), 3.0)
        self.assertEqual(S.half_breadth(seg, 1.0), 3.0)
        self.assertEqual(S.half_breadth(seg, 2.0), 3.0)               # 正好是上边缘：到得了
        self.assertTrue(math.isnan(S.half_breadth(seg, 2.5)), "这一圈到不了的高度是 nan")
        wedge = np.array([[[0, 0], [3, 3]], [[3, 3], [-3, 3]], [[-3, 3], [0, 0]]], float)
        self.assertAlmostEqual(S.half_breadth(wedge, 1.0), 1.0)

    @staticmethod
    def box(a, b, c, x0=0.0):
        m = trimesh.creation.box(extents=[a, b, c])
        m.apply_translation([x0 + a / 2, 0.0, c / 2])
        return m

    def test_volume_below_on_a_box(self):
        m = self.box(4.0, 2.0, 3.0)
        for h in (0.0, 0.7, 1.5, 3.0, 4.0):
            self.assertAlmostEqual(S.volume_below(m, h), 4.0 * 2.0 * min(max(h, 0.0), 3.0), places=9)
        two = trimesh.util.concatenate([m, self.box(1.0, 1.0, 1.0, x0=10.0)])
        self.assertAlmostEqual(S.volume_below(two, 0.5), 4.0 + 0.5, places=9)

    def test_cut_and_region(self):
        m = self.box(4.0, 2.0, 3.0)
        seg = S.cut(m, 2.0)
        self.assertIsNotNone(seg)
        self.assertAlmostEqual(S.loops_area(seg)[0], 6.0)
        self.assertIsNone(S.cut(m, 9.0))
        hull = Hull(TINY)
        drawn = [0.0, 2.0, 4.0]
        d = hull.dx
        self.assertEqual(S.region(2 * d + 1e-6, hull, drawn), "画了剖面的站上")
        self.assertEqual(S.region(2 * d + 0.3 * d, hull, drawn), "离画了的剖面半站以内")
        self.assertEqual(S.region(2 * d + 0.7 * d, hull, drawn), "离画了的剖面半站到一站")
        self.assertEqual(S.region(2.0 * d, hull, [0.0, 4.0]), "离画了的剖面一站以上")
        self.assertEqual(S.region(hull.x_tip - 0.01, hull, drawn), "最后一站到首柱头")
        self.assertEqual(S.region(0.5 * d, hull, []), "没有画剖面")


class ScorerOnExactMeshTests(unittest.TestCase):
    """拿真值自己织的网格去评：各处误差都应当几乎为零。"""

    @classmethod
    def setUpClass(cls):
        cls.hull = Hull(TINY)
        cls.mesh = exact_mesh(cls.hull)
        cls.drawn = [0.0, 1.0, 2.0, 3.0, 4.0]

    def test_mesh_is_closed(self):
        self.assertTrue(self.mesh.is_watertight)
        self.assertTrue(self.mesh.is_winding_consistent)
        self.assertGreater(self.mesh.volume, 0.0)

    def test_sections_match_truth(self):
        c = S.compare_sections(self.mesh, self.hull, self.drawn, 0.2)
        self.assertEqual(c["没有模型剖面的圈"], 0)
        self.assertEqual(c["接不上的圈"], 0)
        self.assertEqual(c["不止一个环的圈"], 0)
        self.assertLess(c["每圈最大误差"]["最大毫米"], 0.5)
        self.assertLess(c["面积差百分比"]["最大绝对值"], 0.3)   # 首柱头前的小剖面：逐点连成的侧面与真值差得相对多一点

    def test_half_breadths_volumes_and_surface_match_truth(self):
        h = S.half_breadths(self.mesh, self.hull)
        self.assertGreaterEqual(h["格数"], 10)
        self.assertLess(h["差毫米"]["最大绝对值"], 0.5)
        for g, d in TINY.drafts.items():
            v = S.volume_below(self.mesh, d)
            self.assertLess(abs(v / self.hull.volume(d)["volume_m3"] - 1.0), 2e-4, g)
        self.assertLess(abs(self.mesh.volume / self.hull.volume(camber=True)["volume_m3"] - 1.0), 5e-5)
        P = S.surface_points(self.hull, self.drawn)
        d = np.concatenate([trimesh.proximity.closest_point(self.mesh, Q)[1] for Q in P.values()])
        self.assertLess(float(d.max()) * 1000.0, 1.5)   # 最大的一处是首柱头前的甲板边线：这里的网格是相邻两圈直着连过去的

    def test_distortion_is_detected(self):
        """把网格的半宽放大 2%：评分器要量出型宽多 2%、体积多 2%，而不是仍然报零。"""
        V = self.mesh.vertices.copy()
        V[:, 1] *= 1.02
        m = trimesh.Trimesh(V, self.mesh.faces, process=False)
        h = S.half_breadths(m, self.hull)
        self.assertGreater(h["差毫米"]["最大绝对值"], 10.0)
        v = S.volume_below(m, TINY.drafts["A"])
        self.assertAlmostEqual(v / self.hull.volume(TINY.drafts["A"])["volume_m3"] - 1.0, 0.02, delta=2e-4)


if __name__ == "__main__":
    unittest.main()
