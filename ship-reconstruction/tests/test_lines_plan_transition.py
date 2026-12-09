"""型线图整船路径里平底与船侧之间过渡的做法（T04）。

过渡曲线 (dy/a)^n = v·(1 + k(1 − v))（与平底相切、过上方第一个点）的几条性质，按画的剖面找它的两个参数；小船型上：图上注的半径对得上时照注写的画，
注的不对时按画了的剖面改过来，剖面沿位置不出台阶，网格闭合；图上别的依据点离曲线远时剖面弯过去经过它；裁决只管到邻站；
注写圆角对得上的范围尽头上有参数节点。图上没有注舭部半径、也没有画的圆弧时，半径从画了的剖面靠近船底的一段量出来，量不出来才按椭圆弧假设并列进弱项。
只用现场生成的合成船型（随意取的圆整数），不读任何真实图纸。"""
import dataclasses
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lines_plan as cli                                              # noqa: E402
import score as S                                                     # noqa: E402
from synth_lines_plan import CASES, Hull, build                      # noqa: E402
from test_lines_plan_synth import TINY                                # noqa: E402
from linesplan import hull as H                                       # noqa: E402
from linesplan import lines as L                                      # noqa: E402
from linesplan.dxfio import Drawing                                   # noqa: E402
from linesplan.lines import analyze, provisional_units, unit_evidence  # noqa: E402
from linesplan.report import build as build_mesh                      # noqa: E402
from linesplan.table import find_tables, parse_offset_table           # noqa: E402

HEIGHTS = (0.02, 0.04, 0.07, 0.1, 0.15, 0.2, 0.3)                       # 船底以上这些高度上的半宽（米）


def hb_at(M, x, hs):
    """x 处剖面在船底以上 hs 各高度上的半宽（米）；到不了的高度是 nan。"""
    sec = np.array([[p[0], p[1]] for p in M.section_points(x)])
    z0 = M.keel(x)
    return np.array([float(np.interp(z0 + h, sec[:, 1], sec[:, 0])) if z0 + h < sec[-1, 1] - 1e-9 else np.nan for h in hs])


def worst_err(hull, M, stations=(0.5, 1.0, 1.5, 2.0, 2.5, 3.0)):
    """各站剖面在 HEIGHTS 上与真值差得最多多少（米）。"""
    worst = 0.0
    for st in stations:
        T = S.exact_half(hull, st * M.spacing)
        ok = np.array([h < T[-1, 1] for h in HEIGHTS])                      # 真值也从船底量起（这里的船底在基线上）
        worst = max(worst, float(np.abs(hb_at(M, st * M.spacing, HEIGHTS)[ok] - np.interp(np.array(HEIGHTS)[ok], T[:, 1], T[:, 0])).max()))
    return worst


class CurveFamilyTests(unittest.TestCase):
    """过渡曲线的几条性质，以及按画的剖面找两个参数。"""

    def setUp(self):
        self.m = H.Model.__new__(H.Model)                             # 只用到不碰实例状态的方法

    def test_passes_the_point_and_is_tangent_to_the_flat(self):
        for k, n in ((0.0, 2.0), (0.6, 2.4), (1.0, 1.5), (3.1, 1.8), (4.0, 6.0)):
            s = lambda v: H.Model._shape_s(k, n, v)                   # noqa: E731
            self.assertAlmostEqual(float(s(1.0)), 1.0, places=12, msg=(k, n))
            self.assertAlmostEqual(float(s(1e-9) / (1e-9) ** (1.0 / n)), (1.0 + k) ** (1.0 / n), places=5, msg=(k, n))   # 贴着平底：dy ∝ h^(1/n)，n > 1 时相切
            v = np.linspace(0.0, min(1.0, 0.99 / k) if k > 0 else 1.0, 2001)[1:]
            self.assertTrue(bool((np.diff(s(v)) > 0).all()), msg=(k, n))

    def test_large_k_reaches_the_half_breadth_early_then_goes_straight_up(self):
        """k > 1（舭部圆角加直舷的剖面）：半宽在高度 b/k 处就到了依据点的半宽，之上直线上升到依据点。"""
        a, b = 0.5, 0.8
        pts = np.array(H.Model._shape_pts(a, b, 3.1, 2.0, 60))
        self.assertLess(float(pts[:, 1].max()), b / 3.1)
        self.assertLess(b / 3.1 - float(pts[-1, 1]), b / 60)
        self.assertAlmostEqual(float(pts[-1, 0]), a * 60 / 61)

    def test_two_parameters_give_the_circle_through_the_point(self):
        a, b = 0.6, 0.5
        R = (a * a + b * b) / (2 * b)
        pts = np.array(H.Model._shape_pts(a, b, (b / a) ** 2, 2.0, 400))
        self.assertLess(float(np.abs(np.hypot(pts[:, 0], pts[:, 1] - R) - R).max()), 1e-9)

    def test_zero_k_gives_the_power_law(self):
        a, b, n = 0.7, 0.4, 2.6
        pts = np.array(H.Model._shape_pts(a, b, 0.0, n, 50))
        self.assertLess(float(np.abs(pts[:, 1] - b * (pts[:, 0] / a) ** n).max()), 1e-12)

    def test_height_follows_half_breadth_and_back(self):
        for k, n in ((0.3, 2.0), (1.0, 2.0), (2.5, 3.3)):
            v = np.linspace(0.02, 0.98 * min(1.0, 1.0 / k), 97)
            back = H.Model._shape_v(k, n, H.Model._shape_s(k, n, v))
            self.assertLess(float(np.abs(back - v).max()), 1e-9, msg=(k, n))

    def test_parameters_are_interpolated_along_the_ship(self):
        E = [(0.0, (0.2, 2.0), "", 0.0), (10.0, (0.6, 2.4), "", 2.0), (20.0, (1.4, 2.0), "", 4.0)]
        self.assertIsNone(H.Model._par_of([], 5.0))
        self.assertEqual(H.Model._par_of(E[:1], 100.0), (0.2, 2.0))
        self.assertAlmostEqual(H.Model._par_of(E, 5.0)[0], 0.4)
        self.assertAlmostEqual(H.Model._par_of(E, 5.0)[1], 2.2)
        self.assertEqual(H.Model._par_of(E, -3.0), (0.2, 2.0))
        self.assertEqual(H.Model._par_of(E, 30.0), (1.4, 2.0))

    def test_blend_keeps_both_ends_and_moves_between_the_two(self):
        A = [(4.0, 0.0), (4.2, 0.1), (4.5, 0.3), (4.6, 0.5)]
        B = [(4.0, 0.0), (4.45, 0.1), (4.58, 0.3), (4.6, 0.5)]
        ya = lambda h: float(np.interp(h, [p[1] for p in A], [p[0] for p in A]))   # noqa: E731
        yb = lambda h: float(np.interp(h, [p[1] for p in B], [p[0] for p in B]))   # noqa: E731
        half = H.Model._blend(A, B, 0.5, 40)
        self.assertEqual((half[0], half[-1]), (A[0], A[-1]))
        self.assertTrue(all(abs(p[0] - 0.5 * (ya(p[1]) + yb(p[1]))) < 1e-12 for p in half[1:-1]))
        self.assertTrue(all(abs(p[0] - ya(p[1])) < 1e-12 for p in H.Model._blend(A, B, 1.0, 40)[1:-1]))

    def test_gap_is_the_mean_distance_to_the_polyline(self):
        Q = np.array([[0.0, 0.0], [2.0, 0.0]])
        self.assertAlmostEqual(H.Model._mean_gap(np.array([[1.0, 1.0], [0.0, 2.0]]), Q), 1.5)
        self.assertAlmostEqual(H.Model._mean_gap(np.array([[1.0, 0.0], [1.5, 0.0]]), Q), 0.0)

    def test_parameters_are_found_from_a_drawn_section(self):
        a, b, bl, z0 = 0.6, 0.5, 4.0, 0.1
        v = np.linspace(0.0, 1.0, 241)
        for k, n in ((0.8, 2.6), (0.1, 1.6), (3.2, 2.2)):
            P = np.column_stack([bl + a * H.Model._shape_s(k, n, v), z0 + b * v])
            fit = self.m._fit_shape(bl, z0, (bl + a, b), P)
            self.assertLess(abs(fit[0] - k), 0.15, msg=(k, n, fit))
            self.assertLess(abs(fit[1] - n), 0.2, msg=(k, n, fit))
        self.assertIsNone(self.m._fit_shape(bl, z0, (bl + a, 0.004), P))       # 这一段太短，定不下来


class TransitionOnSyntheticHullTests(unittest.TestCase):
    """小船型上：注写的半径对不对、剖面沿位置连不连续、依据点、裁决的管辖范围、网格。"""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        src, _ = build(TINY, {}, out=Path(cls.temp.name))
        cls.d = Drawing(src)
        ot = parse_offset_table(find_tables(cls.d)[0])
        cls.lp = analyze(ot, cls.d, snap=provisional_units(cls.d, ot))
        cls.units = unit_evidence(cls.d, cls.lp)["units_per_m"]
        cls.hull = Hull(TINY)

    def model(self, radius_factor=None, force_w=None):
        M = H.Model(self.lp, self.d, self.units, dict(cli.DEFAULT_OPTS, ring_n=24))
        if radius_factor is not None:
            M.bilge_r = M.bilge_r * radius_factor                 # 图上注的半径不对
        if force_w is not None:
            M._w_prior = lambda x: (force_w, "")                   # 不看裁决：一律按（或一律不按）注写半径画
        return M

    def half_breadths(self, M, x, hs):
        return hb_at(M, x, hs)

    def worst_error(self, M):
        return worst_err(self.hull, M)

    def test_right_annotation_is_followed_as_annotated(self):
        M = self.model()
        V, _ = M._verdicts(())
        self.assertTrue(all(w == 1 for _, w, _, _ in V), V)
        for st in np.arange(0.5, 3.6, 0.5):
            sec = M.section_points(float(st * M.spacing))
            self.assertFalse(any("过渡曲线" in p[2] for p in sec), st)
        self.assertEqual(M._trans_used, [])

    def test_wrong_radius_is_overruled_by_the_drawn_sections(self):
        M = self.model(radius_factor=0.5)
        V, _ = M._verdicts(())
        self.assertEqual([st for _, w, _, st in V if w < 1], [0.0, 1.0, 2.0], V)
        self.assertLess(self.worst_error(M) * 1000, 8.0)                       # 按画了的剖面改过来：与真值差 3 毫米多
        self.assertGreater(self.worst_error(self.model(radius_factor=0.5, force_w=1.0)) * 1000, 20.0)   # 硬按注错的半径画：差 50 毫米

    def test_sections_do_not_step_along_the_ship(self):
        """同一对站线之间相邻几圈的半宽该是渐变的：相邻两圈之差不该是前一对的两倍以上（另加 5 毫米）。"""
        for label, M in (("注写对", self.model()), ("注写 ×0.5", self.model(0.5)), ("全按过渡曲线", self.model(None, 0.0)), ("全按注写", self.model(0.5, 1.0))):
            sp = M.spacing
            xs = np.arange(0.5 * sp + 0.025, 3.5 * sp, 0.05)
            for h in (0.02, 0.03, 0.05, 0.08, 0.12, 0.18, 0.25):
                ys = np.array([self.half_breadths(M, float(x), (h,))[0] for x in xs])
                ok = np.isfinite(ys)
                d, xo = np.diff(ys[ok]), xs[ok]
                for i in range(1, len(d)):
                    if int(xo[i - 1] / sp + 1e-9) == int(xo[i + 1] / sp + 1e-9) and xo[i + 1] - xo[i - 1] < 0.11:   # 相邻的三圈在同一对站线之间
                        self.assertLess(abs(d[i]), 2.0 * abs(d[i - 1]) + 5e-3, f"{label}：高度 {h}、位置 {xo[i]:.2f}")

    def test_mesh_is_closed_whatever_the_annotation_says(self):
        for M in (self.model(), self.model(0.5), self.model(None, 0.0)):
            mesh = build_mesh(M, skip=())["mesh"]
            self.assertTrue(mesh.is_watertight)
            self.assertTrue(mesh.is_winding_consistent)
            self.assertGreater(mesh.volume, 0.0)

    def test_evidence_point_far_from_the_curve_bends_the_section_through_it(self):
        M = self.model(None, 0.0)                                       # 全按过渡曲线，才看得到对依据点的校核
        x = M.spacing
        bl, _ = M.flat(x)
        z0 = M.keel(x)
        with patch.object(H.Model, "_knots", return_value=[]):
            free = M._two_ways(x, bl, z0, M._shape_at(x))
        self.assertEqual(free["chord_w"], 0.0)
        self.assertEqual(free["chain"][0], (bl, 0.0))
        q = free["q"]
        on = tuple(free["chain"][len(free["chain"]) // 2])              # 曲线正中间的一个点，当作依据点
        with patch.object(H.Model, "_knots", return_value=[on]):
            self.assertEqual(M._two_ways(x, bl, z0, M._shape_at(x))["chord_w"], 0.0)
        far = (bl + 0.5 * (q[0] - bl), 0.8 * q[1])                      # 离曲线远的一个依据点
        with patch.object(H.Model, "_knots", return_value=[far]):
            bent = M._two_ways(x, bl, z0, M._shape_at(x))
            pts = M._transition_pts(x, bl, z0, 0.0)                    # 加进剖面的就是这条折线：到这个依据点为止
        self.assertEqual(bent["chord_w"], 1.0)
        self.assertEqual((bent["chain"][0], bent["chain"][-1]), ((bl, 0.0), q))
        self.assertIn(far, bent["chain"])
        self.assertEqual((bent["prior"][0], bent["prior"][-1]), ((bl, 0.0), q))   # 按注写半径的做法也经过它
        self.assertIn(far, bent["prior"])
        self.assertAlmostEqual(pts[-1][0], far[0])
        self.assertAlmostEqual(pts[-1][1] - z0, far[1])
        self.assertTrue(all(p[1] - z0 < far[1] for p in pts[:-1]))

    def test_verdict_reaches_one_station_either_way_then_the_annotation_takes_over(self):
        M = self.model()
        sp, x0 = M.spacing, M.spacing
        self.assertEqual(M._w_prior(x0), (1.0, ""))                    # 一处裁决都没有：按注写的画
        with patch.object(H.Model, "_verdicts", return_value=([(x0, 0.0, "说明", 1.0)], [])):
            for dx, want in ((-2.5, 1.0), (-2.0, 1.0), (-1.5, 0.5), (-1.0, 0.0), (0.0, 0.0), (1.0, 0.0), (1.5, 0.5), (2.0, 1.0), (2.5, 1.0)):
                self.assertAlmostEqual(M._w_prior(x0 + dx * sp)[0], want, places=6, msg=dx)
            self.assertEqual(M._w_prior(x0 + 9 * sp), (1.0, ""))

    def test_leaving_a_station_out_drops_its_own_evidence(self):
        M = self.model()
        self.assertIn(0.0, [st for _, _, _, st in M._verdicts(())[1]])
        self.assertNotIn(0.0, [st for _, _, _, st in M._verdicts((0.0,))[1]])
        self.assertNotIn(0.0, [st for _, w, _, st in M._verdicts((0.0,))[0] if w < 1])

    def test_annotated_arc_range_gets_a_node_just_past_each_end(self):
        M = self.model()
        with patch.object(H.Model, "_qc_arc", lambda self_, x, bl: (0.15, 0.15) if 2.0 <= x <= 5.0 else None):
            E = M._verdicts(())[1]
        xs = [n[0] for n in E]
        self.assertEqual(xs, sorted(xs))
        self.assertTrue(all(b - a > 1e-6 for a, b in zip(xs, xs[1:])), xs)   # 没有重在一起的两个节点：另一头正好落在 1 号站上，那一站自己的节点已经在那儿
        ends = [n for n in E if n[3] is None]
        self.assertEqual(len(ends), 1, E)
        self.assertAlmostEqual(ends[0][0], 5.0, places=5)
        self.assertEqual(ends[0][1], (1.0, 2.0))                      # 过尽头上的水线点、与平底相切的圆
        self.assertIn("范围尽头", ends[0][2])


class RadiusFromDrawnSectionsTests(unittest.TestCase):
    """图上没有舭部半径的标注、横剖线图里也没有画的圆弧：半径从画了的剖面靠近船底的一段量出来，拼出来的剖面与画了圆弧的图相同；
    连半径都量不出来（没有画了的剖面、舭部是尖角）才按四分之一椭圆弧假设，回执里列进弱项并写明位置；留一法跳过的站不参与量。"""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.src, cls.parts = {}, {}
        items = (("none", TINY, dict(bilge_evidence="none")), ("none_nobody", TINY, dict(bilge_evidence="none", body_stations=[])),
                 ("sharp", dataclasses.replace(TINY, bilge=0.0), dict(bilge_evidence="none")))
        for key, form, style in items:
            src, _ = build(form, style, out=Path(cls.temp.name) / key)
            d = Drawing(src)
            ot = parse_offset_table(find_tables(d)[0])
            lp = analyze(ot, d, snap=provisional_units(d, ot))
            cls.src[key], cls.parts[key] = src, (lp, d, unit_evidence(d, lp)["units_per_m"])
        cls.hull = Hull(TINY)

    def model(self, key="none"):
        lp, d, units = self.parts[key]
        return H.Model(lp, d, units, dict(cli.DEFAULT_OPTS, ring_n=24))

    def run_cli(self, key):
        out = Path(self.temp.name) / f"run_{key}"
        out.mkdir()
        return cli.run(self.src[key], out, dict(cli.DEFAULT_OPTS), 0.1, None)

    def test_upper_half_median(self):
        self.assertEqual(H._upper_median([0.5]), 0.5)
        self.assertEqual(H._upper_median([0.1, 0.2, 0.3, 0.4]), 0.35)       # 偶数个：上四分位
        self.assertEqual(H._upper_median([0.1, 0.2, 0.3, 0.4, 0.5]), 0.4)   # 奇数个：连中位数在内的上半段的中位数

    def test_radius_is_measured_from_the_drawn_sections(self):
        M = self.model()
        rc = self.hull.params(2 * self.hull.dx)[4]                        # 平行中体里的真值半径
        self.assertIsNotNone(M.bilge_r)
        self.assertLess(abs(M.bilge_r - rc), 0.002, (M.bilge_r, rc))
        self.assertIn("从画了的剖面量的", M.bilge_src)
        self.assertEqual(sorted(M._bilge_fit), [0.0, 1.0, 2.0])             # 只认出这三个站的剖面（另一半只画了两个站，不算够硬，见 strong）
        for st in (0.5, 1.5, 2.5, 3.5):
            M.section_points(float(st * M.spacing))
        self.assertEqual(M._ell_used, [])
        self.assertEqual(M._trans_used, [])                               # 量的半径与各站画的剖面都对得上：一律按它画
        self.assertLess(worst_err(self.hull, M), 0.002)                   # 与画了圆弧的图拼出来的剖面一样（差零点几毫米）
        rep = M.report()
        self.assertEqual(rep["舭部半径"]["各站量的米"]["1"], round(M._bilge_fit[1.0], 4))
        self.assertIsNone(rep["底部过渡"]["按椭圆弧假设画的位置米"])

    def test_waterline_far_above_the_arc_top_does_not_round_the_bilge(self):
        """最低一条水线比注写的圆弧顶高得多时（这里高 0.3 米、半径 0.135 米），圆弧照注写的半径画到顶、舷侧直线往上，
        不改成过水线点、与平底相切的那个更大的圆。"""
        M = self.model()
        x = 2.5 * M.spacing
        bl, _ = M.flat(x)
        self.assertGreater(M.wls[0] - M.keel(x), 1.5 * M.bilge_r)
        self.assertIsNone(M._qc_arc(x, bl))
        two = M._two_ways(x, bl, M.keel(x))
        self.assertLess(abs(two["fit"]["r"] - M.bilge_r), 1e-9)
        self.assertGreater(two["fit"]["theta"], 1.4)                      # 弧差不多走了四分之一
        self.assertLess(worst_err(self.hull, M), 0.002)

    def test_receipt_lists_the_bilge_as_assumed_only_when_the_ellipse_was_used(self):
        status, rec, _ = self.run_cli("none")
        self.assertEqual(status, "partial")                                # 船尾按 0 号站封平等别的弱项还在
        self.assertFalse([w for w in rec["weak"] if w.startswith("bilge_assumed")], rec["weak"])
        self.assertTrue(any("半径是从画了的剖面靠近船底的一段量的" in n for n in rec["assumptions"]), rec["assumptions"])
        M = self.model("sharp")                                           # 舭部是尖角：量不出半径
        self.assertIsNone(M.bilge_r)
        self.assertEqual(M._bilge_fit, {})
        self.assertTrue(any("也没有量得出半径的画了的剖面" in n for n in M.notes), M.notes)
        for key in ("sharp", "none_nobody"):
            M = self.model(key)
            self.assertIsNone(M.bilge_r)
            for st in (0.5, 1.5, 2.5):
                M.section_points(float(st * M.spacing))
            self.assertTrue(M._ell_used, key)
            status, rec, _ = self.run_cli(key)
            flagged = [w for w in rec["weak"] if w.startswith("bilge_assumed:")]
            self.assertEqual(len(flagged), 1, rec["weak"])
            self.assertRegex(flagged[0], r"\d+ 处位置（x = [-\d.]+~[-\d.]+ 米）")

    def test_leaving_a_station_out_drops_its_own_measurement(self):
        M = self.model()
        keep = (dict(M._bilge_fit), M._skip_now)
        try:
            M._bilge_fit = {0.0: 0.10, 1.0: 0.14, 2.0: 0.20}
            M._skip_now = ()
            self.assertAlmostEqual(M._r_at(0.5 * M.spacing), 0.12, places=12)   # 各站的半径沿位置线性插值
            self.assertAlmostEqual(M._r_at(1.5 * M.spacing), 0.17, places=12)
            self.assertAlmostEqual(M._r_at(9.0 * M.spacing), 0.20, places=12)   # 两头以外不变
            self.assertAlmostEqual(M.bilge_r, 0.17, places=12)                 # 全船的数：偏大的一半（0.14、0.20）的中位数
            M._skip_now = (1.0,)
            self.assertAlmostEqual(M._r_at(1.5 * M.spacing), 0.175, places=12)    # 只剩 0 号站（0.10）、2 号站（0.20）之间插值
            self.assertAlmostEqual(M.bilge_r, 0.20, places=12)
        finally:
            M._bilge_fit, M._skip_now = keep
        M._bilge_fit[1.0] = 9.0                                           # 这一站量歪了：抽掉它重搭时不能用上它
        M._verdict_cache.clear()
        try:
            self.assertNotIn(1.0, [n[3] for n in M._verdicts((1.0,))[1]])
            self.assertEqual(M._skip_now, ())                             # 算完恢复原状
        finally:
            M._bilge_fit, M._skip_now = keep


class CoarseTableAndEndsTests(unittest.TestCase):
    """型值表取整到分米、型值表留空、首柱头以前、船底高于几条水线的站（T04 后半段的几处修正）。
    表里的数取整很粗时甲板边线会同时领到两条水线的名字：船底抬到那两条水线以上的站上它不是水线，那里的名字不算（它同时还领着别的身份的，水线名只算到平行中体为止）；
    与船底线、平底边线对不上的依据点哪里都不用，而实船那种贴着平底缓缓抬起的船底、平底边线自己的几厘米误差不算对不上；
    型值表里平底边线的格空着没补上、各条水线读数又与邻站相同的，平底边线取邻站的；画了的剖面修正拼出的剖面时，差沿高度插值、两头以外不外推；
    尖首首柱头以前平底宽度跟着甲板边线半宽的比例收窄。只用现场生成的合成船型。"""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.src, cls.parts, cls.hulls = {}, {}, {}
        items = (("dm", "boxy", dict(table_quantum=0.1)), ("blank", "boxy", dict(blank="above")), ("boxy", "boxy", {}), ("knuckle", "knuckle", {}))
        for key, case, style in items:
            form = CASES[case]
            src, _ = build(form, style, out=Path(cls.temp.name) / key)
            cls.src[key], cls.parts[key], cls.hulls[key] = src, cls.read(src), Hull(form)

    @staticmethod
    def read(src):
        d = Drawing(src)
        ot = parse_offset_table(find_tables(d)[0])
        lp = analyze(ot, d, snap=provisional_units(d, ot))
        return d, ot, lp, unit_evidence(d, lp)["units_per_m"]

    def model(self, key):
        d, ot, lp, units = self.parts[key]
        return H.Model(lp, d, units, dict(cli.DEFAULT_OPTS, ring_n=24))

    def err_at(self, key, x):
        """x 处真值剖面到模型剖面的最大差（米）。"""
        M = self.model(key)
        T = S.exact_half(self.hulls[key], x)
        sec = np.array([[p[0], p[1]] for p in M.section_points(x)])
        return float(S.dist_points_segments(T, sec[:-1], sec[1:]).max())

    def test_a_line_is_not_a_waterline_where_that_waterline_is_below_the_keel(self):
        d, ot, lp, units = self.parts["dm"]
        names = lambda m: [tuple(n) for n in m["names"]]                 # noqa: E731
        deck = next(h for h, m in lp.matches.items() if m["view"] == "plan" and ("deck_y", None) in names(m))
        self.assertEqual(names(lp.matches[deck]), [("wl", 2000.0), ("wl", 2500.0), ("deck_y", None)])
        self.assertEqual(lp.matches[deck]["clip"], {("wl", 2000.0): 15.0, ("wl", 2500.0): 15.0})   # 水线名只算到主甲板边线的数不变的范围为止
        self.assertTrue(any("只在 15 号站以前当作“2000WL”" in n for n in lp.notes), lp.notes)
        M = self.model("dm")
        self.assertEqual([(f.handle, round(f.hi, 3)) for f in M.R[("plan", "deck_y", None)].fns], [(deck, 58.8)])
        for z in (2.0, 2.5):
            self.assertEqual([(f.handle, round(f.hi, 3)) for f in M.R[("plan", "wl", z)].fns], [(deck, 42.0)])
        lp0 = L._best_frame(parse_offset_table(find_tables(d)[0]), d, L.frames_of(d), L.provisional_units(d, ot))
        other = next(h for h, m in lp0.matches.items() if m["view"] == "plan" and ("wl", 2000.0) in names(m) and ("wl", 3500.0) in names(m))
        self.assertNotEqual(other, deck)
        self.assertEqual(sorted(L._prune_names(lp0)), sorted([(other, ("wl", 2000.0), 20.0), (other, ("wl", 2500.0), 20.0),
                                                             (deck, ("wl", 2000.0), 20.0), (deck, ("wl", 2500.0), 20.0)]))
        self.assertEqual(names(lp0.matches[other]), [("wl", 3500.0)])    # 不带别的身份的线：对不上的名字整条去掉
        self.assertNotIn("clip", lp0.matches[other])
        for h, m in lp.matches.items():                                 # 领了水线名的线，在型值表里船底高于那条水线的站上都不画着
            c = next(c for c in lp.curves if c.handle == h)
            for role, param in names(m):
                if role != "wl":
                    continue
                for st, x in lp.lattice.matched.items():
                    b = lp.ot.get(float(st), "bottom")
                    if b is None or b[0] is None or b[0] <= param * lp.lab_f / lp.s_t:
                        continue
                    v = L._at_station(c, float(x))
                    drawn = np.isfinite(v) and abs(lp.plan["sign"] * (v - lp.plan["y"]) / lp.s_t) > 0.1
                    self.assertTrue(not drawn or (m.get("clip") and (role, param) in m["clip"] and float(st) > m["clip"][(role, param)]), (h, param, st))

    def test_a_point_that_cannot_be_right_is_not_used_anywhere(self):
        M = self.model("boxy")
        x = 19.142857 * M.spacing                                    # 2000 毫米水线只剩离船底 2 毫米高的一点
        bl, _ = M.flat(x)
        zb = M.keel(x)
        self.assertLess(2.0 - zb, 0.005)
        orig = M.wl
        M.wl = lambda z, x_, o=orig: 2.8778 if z == 2.0 and abs(x_ - x) < 1e-6 else o(z, x_)   # 这一条水线错读成甲板边线的半宽
        self.assertTrue(M._bad(2.8778, 2.0, x, bl, zb))              # 离船底 2 毫米却比平底边线宽 31 厘米
        fit = M._tangent_arc(bl, M._arc_radius(bl, M._r_at(x), x, zb), x, zb, "试")
        self.assertGreater(fit["q"][1], 0.1)                         # 不拿它当“上方第一个圆外的点”（原来舭部圆弧到这里就停，剖面成了一堵墙）
        self.assertEqual([p for p in M.half_section(x) if abs(p[1] - 2.0) < 1e-9], [])
        self.assertEqual([k for k in M._knots(x, bl, zb, 2.5) if abs(k[1] - (2.0 - zb)) < 1e-6], [])
        self.assertLess(self.err_at("boxy", x), 0.005)

    def test_what_counts_as_inconsistent_with_the_keel_and_the_flat_edge(self):
        off = H.Model._off_flat
        self.assertTrue(off(2.88, 0.002, 2.56, 0.32))                # 离船底 2 毫米却比平底边线宽 32 厘米
        self.assertFalse(off(2.66, 0.002, 2.56, 0.32))               # 平底边线自己差得出这么多
        self.assertFalse(off(2.56 + math.sqrt(2 * 0.3 * 0.01), 0.01, 2.56, 0.32))   # 与平底相切的圆弧上的点
        self.assertFalse(off(4.46, 0.028, 2.56, 1.75))               # 船底离开平底边线不到 1 度、缓缓抬起
        self.assertFalse(off(9.0, 0.06, 2.56, 0.32))                 # 离船底 5 厘米以上的不判
        self.assertFalse(off(9.0, 0.002, None, 0.32))                # 没有平底边线

    def test_no_evidence_point_is_discarded_when_the_drawing_is_right(self):
        for key in ("boxy", "knuckle", "dm"):
            M = self.model(key)
            for st in M.S:
                M.section_points(float(st * M.spacing), (float(st),))
            for i in range(0, 121):
                M.half_section(-0.05 * M.spacing + i * (M.x_tip + 0.05 * M.spacing) / 120)
            self.assertEqual(M._dropped, [], key)
            self.assertEqual(M.report()["对不上没用的点"], [])

    def test_blank_flat_edge_cells_with_an_unchanged_section_take_the_neighbouring_width(self):
        M = self.model("blank")
        for st in (11.0, 13.0, 14.0, 15.0):                          # 型值表里平底边线的格空着、图上这一段也没有线可核
            self.assertIsNone(M.lp.ot.cells[(st, "bl", None)][0])
        for x in (25.2, 30.8, 36.4, 41.0):
            M.section_points(x)
        self.assertTrue({11.0, 13.0, 14.0, 15.0} <= set(M._prism), sorted(M._prism))
        self.assertEqual(M.report()["按相邻站取的平底边线站号"], sorted(M._prism))
        self.assertTrue(any("型值表里平底边线的格空着没补上" in n for n in M.notes), M.notes)
        for st in (11.0, 13.0, 14.0, 15.0):
            self.assertLess(abs(M.flat(st * M.spacing)[0] - self.hulls["blank"].params(st * M.spacing)[3]), 0.003, st)
        for x in (25.2, 30.8, 36.4):
            self.assertLess(self.err_at("blank", x), 0.01, x)        # 原来这一段每圈差到 77 毫米

    def test_corrections_are_interpolated_by_height_and_held_beyond_the_last_station(self):
        M = self.model("dm")
        x = 19.428571 * M.spacing                                   # 船底（2.30 米）高于 2000、2500 两条水线；2500 在上一站（19 号）离船底 0.14 米
        zs = [round(float(v), 6) for v in M._feats(x, M.deck(x)[1])[2]]
        self.assertTrue(all(M.keel(x) < z < 2.5 for z in zs[1:16]))   # 特征高度的次序不是从低到高：下标 1~15 是船底到最低一条水线（2500）的等分点，
        self.assertEqual(zs[21], 0.5)                                   # 取整很粗的表接着是 2500 到 3000 的 5 个等分点（下标 16~20），然后才轮到各条水线（船底以下的排在前面）
        self.assertLess(self.err_at("dm", x), 0.02)                  # 原来差 48 毫米（剖面比甲板边线还宽）
        fs, cols = M._fusion(())
        node = dict(zip(cols[zs.index(2.5)][0], cols[zs.index(2.5)][1]))
        self.assertAlmostEqual(node[19.5], 0.0, places=12)           # 紧挨着的下一站（20 号）这条水线已在船底以下：差在两站之间的一半处减到零
        self.assertLess(fs[zs.index(2.5)](19.428571), 0.5 * fs[zs.index(2.5)](19.0))
        self.assertEqual(fs[zs.index(2.5)](20.7), 0.0)
        self.assertEqual(fs[zs.index(3.0)](20.7), fs[zs.index(3.0)](20.0))   # 两头以外按最靠边那一站的值不变，不外推
        self.assertEqual(fs[zs.index(3.0)](-0.5), fs[zs.index(3.0)](0.0))

    def test_a_coarse_table_gets_correction_heights_up_to_the_next_waterline(self):
        """型值表取整到分米：紧靠船底的那条水线（2000）的半宽在表里偏出舭部圆弧二十几毫米，圆弧顶落在它和再高一条水线（2500）之间。
        取整很粗时这一段也取修正点，模型才对得上画了的剖面；取整不粗的表不取（多取了会把画图的抖动带进模型，纵向线不顺）。"""
        M = self.model("dm")
        self.assertTrue(M.coarse_table())
        x = 19.0 * M.spacing
        zs = np.array(M._feats(x, M.deck(x)[1])[2])
        above = [z for z in M.wls if z > M.keel(x) + 1e-3]
        between = [round(float(z), 6) for z in zs[(zs > above[0] + 1e-9) & (zs < above[1] - 1e-9)]]
        self.assertEqual(between, [round(above[0] + i * (above[1] - above[0]) / 6.0, 6) for i in range(1, 6)])
        self.assertLess(self.err_at("dm", x), 0.012)                 # 原来 35.7 毫米
        n0 = len(M._feats(x, M.deck(x)[1])[2])
        for st in M.S:                                            # 修正点的个数在各站一样多（首柱头那一站只高出船底一条水线，取到上端点），不然搭网格时对不上
            xt = float(st) * M.spacing
            self.assertEqual(len(M._feats(xt, M.deck(xt)[1])[2]), n0, st)
        mesh = build_mesh(self.model("dm"), skip=())["mesh"]     # 原来在这里异常退出（IndexError：44 对 39）
        self.assertGreater(abs(float(mesh.volume)), 1.0)
        M0 = self.model("boxy")
        self.assertFalse(M0.coarse_table())
        zs0 = np.array(M0._feats(x, M0.deck(x)[1])[2])
        above0 = [z for z in M0.wls if z > M0.keel(x) + 1e-3]
        self.assertEqual(list(zs0[(zs0 > above0[0] + 1e-9) & (zs0 < above0[1] - 1e-9)]), [])

    def test_flat_width_follows_the_deck_edge_into_a_pointed_bow(self):
        M = self.model("boxy")
        for x in (56.7, 57.4, 58.0):                                # 20 号站（x = 56 米）到首柱头（58.8 米）之间
            w, how = M.flat(x)
            self.assertLess(abs(w - self.hulls["boxy"].params(x)[3]), 0.005, (x, w, how))
            self.assertIn("按甲板边线半宽的比例收窄", how)
        self.assertLess(self.err_at("boxy", 57.4), 0.01)             # 按距离线性收到零时差 12 毫米
        M = self.model("knuckle")                                   # 甲板边线到首柱头收不到中线：不按比例收
        x = 0.5 * (M.S[-1] * M.spacing + M.x_tip)
        self.assertNotIn("按甲板边线半宽的比例收窄", M.flat(x)[1])


if __name__ == "__main__":
    unittest.main()
