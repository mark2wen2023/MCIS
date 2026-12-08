"""从“已经认出身份的型线图”搭船壳。不含船名、句柄、坐标、站距常数；船体坐标一律是米。

与 v0 试做相比，这里每一条线都按“身份”取（LinesPlan 的识别结果），不按句柄取：
  半宽水线图：各条水线、平底边线、甲板边线的半宽；纵剖面图：船底线、各条纵剖线、甲板边线高度、折角线、首柱一带、船尾一带。
  同一身份分成几段的（例如一条水线的船尾半段和船首半段），两段之间没有画线的地方按两端的值线性接上。
版本开关（opts）：
  bilge_keel 船底不在基线上（抬高了）的站也补舭部圆角。v0、v1 只在船底正好在基线上时才补，其余站用直线连过去（v1b 起改掉）
  use_body  横剖线图里画了的剖面用进来：拼出的剖面在一组“特征高度”上按“画了的剖面与它的差”修正，差沿站号不过冲地插值（v2 起）；
            画了的剖面停在折角线上的，拼的剖面就截到折角线为止，折角线以上那段照拼的剖面
  ring_n    每一圈上半剖面的点数（v0、v1 是 48；v2 起加倍，舭部圆弧在网格上才量得准）
  fair_mm   光顺（v3）：每一圈同一位置上的点沿船长连成纵向线，做局部平滑（左右相邻各 1/4、自己 1/2，反复做），
            任何一点离光顺前的位置都不超过这么多毫米（硬限）；两端的圈不动
  dense     剖面折线先按直线加密再顺成曲线。不加密时，折角处（折角线、舭部起点）的三次曲线会向外鼓出几厘米到十几厘米（v0、v1 的做法，v2 起改掉）
  stern     补船尾上部外飘：0 号站分界线以上的部分向船尾伸到端线（v2 起）
  camber    "const" 每个剖面的梁拱一样大（v0、v1）；"law" 梁拱曲线全船同一条，剖面越窄梁拱越小（v2 起）
"""
import math
import re
from collections import defaultdict

import numpy as np
import trimesh
from scipy.interpolate import PchipInterpolator
from shapely import constrained_delaunay_triangles
from shapely.geometry import Polygon

from .lines import TO_M, pair_labels
from .table import FRAMES

P_RADIUS = re.compile(r"^[Rr](\d+(?:\.\d+)?)$")
P_KNUCKLE = re.compile(r"折角|[Kk]nuckle")
P_DISP = re.compile(r"([A-Za-z])\s*级\s*[:：]?\s*Vk\s*=\s*(\d+(?:\.\d+)?)\s*[tT]")
P_DRAFT = re.compile(r"([A-Za-z])\s*级\s*[:：]?\s*d\s*=\s*(\d+(?:\.\d+)?)\s*m", re.I)
ROLE_NAME = {("plan", "wl"): "水线（半宽水线图）", ("plan", "bl"): "平底边线（半宽水线图）", ("plan", "deck_y"): "甲板边线半宽（半宽水线图）",
             ("prof", "bottom"): "船底线（纵剖面图）", ("prof", "buttock"): "纵剖线（纵剖面图）", ("prof", "deck_z"): "甲板边线高度（纵剖面图）"}
NT = 200                                                 # 比较两条剖面曲线时各取多少个点


class Fn:
    """图上一条线：自变量 a（x 或 z）、因变量 b，按单调的 a 插值，不过冲。"""
    def __init__(self, a, b, handle="", name=""):
        a, b = np.asarray(a, float), np.asarray(b, float)
        o = np.argsort(a, kind="stable"); a, b = a[o], b[o]
        a, idx = np.unique(np.round(a, 6), return_index=True); b = b[idx]
        self.a, self.b, self.handle, self.name = a, b, handle, name
        self.lo, self.hi = float(a[0]), float(a[-1])
        self.f = PchipInterpolator(a, b) if len(a) >= 3 else (lambda q, a=a, b=b: np.interp(q, a, b))

    def has(self, q, eps=1e-9):
        return self.lo - eps <= q <= self.hi + eps

    def __call__(self, q):
        return float(self.f(min(max(q, self.lo), self.hi)))

    @property
    def flat(self):
        return self.hi - self.lo < 1e-6

    def __repr__(self):
        return f"Fn({self.name} {self.handle} x {self.lo:.3f}–{self.hi:.3f})"


class Pieces:
    """同一个身份的几段线。段与段之间若没有线，按两端的值线性接上；两头以外没有。"""
    def __init__(self, fns=()):
        self.fns = sorted([f for f in fns if not f.flat], key=lambda f: f.lo)

    def raw(self, x):
        """图上正好有一段画到了 x：返回 (值, 那一段)；没有就返回 (None, None)。"""
        for f in self.fns:
            if f.has(x, 1e-3):                               # 端点差 1 毫米以内也算画到了
                return f(x), f
        return None, None

    def __call__(self, x):
        for f in self.fns:
            if f.has(x, 1e-3):
                return f(x), f"{f.name}（图上画的线 {f.handle}）"
        for f, g in zip(self.fns, self.fns[1:]):
            if f.hi < x < g.lo:
                t = (x - f.hi) / (g.lo - f.hi)
                return f(f.hi) + t * (g(g.lo) - f(f.hi)), f"{f.name}（两段之间按两端的值线性接上）"
        return None, None

    @property
    def lo(self):
        return self.fns[0].lo if self.fns else None

    @property
    def hi(self):
        return self.fns[-1].hi if self.fns else None


EMPTY = Pieces()


class Model:
    def __init__(self, lp, d, units_per_m, opts=None):
        self.lp, self.d, self.opts, self.notes = lp, d, dict(opts or {}), []
        self.k = float(units_per_m)
        self.lf = float(getattr(lp, "lab_f", None) or lp.s_t)       # 表头里水线、纵剖线数字一个单位的图纸长度（没定出来时与型值表数字相同）
        by = {c.handle: c for c in lp.curves}
        R = defaultdict(list)
        for h, m in lp.matches.items():
            x, v = self._ship(by[h], m["view"])
            for role, param in (m.get("names") or [(m["role"], m["param"])]):
                R[(m["view"], role, self._m(param) if role in ("wl", "buttock") else param)].append(Fn(x, v, h, ROLE_NAME.get((m["view"], role), role)))
        self.R = {k: Pieces(v) for k, v in R.items()}
        ot = lp.ot
        self.S = np.array(sorted(ot.stations()), float)
        self.spacing = abs(lp.lattice.d) / self.k
        u = lp.s_t / self.k                                   # 型值表的数字 → 米
        self.table = {(st, r, p): v[0] * u for (st, r, p), v in ot.cells.items() if v[0] is not None}
        self.filled = {(st, r, p): v[1] for (st, r, p), v in ot.cells.items() if v[0] is not None and v[1] in ("同上", "同左")}   # 原文是空格、读表时拿图上认出的线核过补上的格
        self._u = u
        self.buttocks = sorted({self._m(p) for (st, r, p) in self.table if r == "buttock"})   # 纵剖线的半宽、水线的高度（米）
        self._tcol = {}                                                                   # 型值表的列 → 沿站号线性插值的函数（米）；只用在图上没有画线的地方
        for role, param in {(r, self._m(p) if r in ("wl", "buttock") else p) for (st, r, p) in self.table}:
            sts = sorted(st for st in self.S if self.table.get((st, role, param if role not in ("wl", "buttock") else self._raw(param))) is not None)
            if len(sts) >= 2:
                self._tcol[(role, param)] = Fn(sts, [self.table[(st, role, param if role not in ("wl", "buttock") else self._raw(param))] for st in sts], "", "型值表")
        self.wls = sorted({self._m(p) for (st, r, p) in self.table if r == "wl"})
        self.pairs = {n: (v, un) for n, v, un, _ in pair_labels(lp.fd.texts)}
        self.camber = self._length("最大梁拱", "梁拱")
        self.breadth = self._length("船宽", "型宽")
        self.depth = self._length("型深")
        self.sheer = dict(fwd=self._length("艏舷弧"), aft=self._length("艉舷弧"))
        self.bmax = max(v for (st, r, p), v in self.table.items() if r == "deck_y")
        self.body = self._body_sections(by)
        for g in sorted({tuple(g) for b in (lp.body or {}).values() for g in b.get("分不开的站号", [])}):   # 分不开的一组（两半各记一遍，只说一次）
            if True:
                self.notes.append(f"{len(g)} 个站号（{'、'.join(f'{s:g}' for s in g)}）的型值表行差不到取整精度，画了的剖面跟哪一个都对得上："
                                  f"哪根是哪个站号按差最小的组合分配，对船体形状的影响不到这个精度。")
        self.bilge_r, self.bilge_src = self._bilge_radius(d)
        self._classify_extras(d)
        self._set_ends()
        self._attach_stern_deck()
        tips = [f.hi for (v, r, p), ps in self.R.items() for f in ps.fns if v == "plan" and r == "deck_y"]
        ends_ = tips + [f.hi for f in self.bow_chain] + [f.hi for f in self.bow_plan] + [e["x"] for e in self.edges_plan]
        if not ends_:                                            # 连甲板边线都没认出来：最前端只能按最后一站算（调用的一方会因此阻塞）
            self.notes.append("半宽水线图里没有认出甲板边线，纵剖面图里也没有首柱一带的线：最前端只能按最后一站算。")
            ends_ = [max(self.S) * self.spacing]
        self.x_tip = max(ends_)
        self.disp = {m.group(1): float(m.group(2)) for t in lp.fd.texts for m in P_DISP.finditer(t["text"].replace(" ", ""))}
        self.drafts = {m.group(1).upper(): float(m.group(2)) for t in lp.fd.texts for m in P_DRAFT.finditer(t["text"].replace(" ", ""))}
        self.stern = self._stern()
        self.x_aft = self.stern["x_aft"] if self.stern else 0.0
        self._fuse, self._resid, self._flat_cache = {}, {}, {}
        self._wl_clipped = False

    def _raw(self, pm):
        """_m 的逆运算：米 → 表头里的数字。"""
        v = pm / self.lf * self.k
        return round(v, 3) if abs(v - round(v, 3)) < 5e-4 else round(v, 4)

    def _m(self, p):
        """表头里的一个数（纵剖线的半宽、水线的高度，例如“1000剖”“500WL”里的 1000、500）→ 米。
        表头数字的单位可能与型值表数字的单位不一样（表里的数写成厘米、分米，水线、纵剖线仍按毫米写），换算用的是 lines.label_units 定出来的那个。"""
        v = p * self.lf / self.k
        return round(v, 3) if abs(v - round(v, 3)) < 5e-4 else round(v, 4)      # 水线、纵剖线是按整毫米画的格子线：差不到半毫米就取整毫米

    def _ship(self, c, view):
        lp = self.lp
        x = (c.pts[:, 0] - lp.lattice.x0) / self.k
        base = lp.plan if view == "plan" else lp.prof
        return x, base["sign"] * (c.pts[:, 1] - base["y"]) / self.k

    def _notes_unit(self):
        """说明文字里没写单位的数乘多少是米。不按数值大小猜：把船宽、型宽、站距、船长、型深分别与型值表、站线格给出的同一个量比，
        十进单位（米、分米、厘米、毫米……）里对得上的那个就是；几处各自定出来的、连同写了单位的，必须是同一个，否则返回 None。
        梁拱、舷弧这些没有可对的数，就用这样定出来的单位。"""
        if not hasattr(self, "_nu"):
            b2 = 2 * max(v for (st, r, p), v in self.table.items() if r == "deck_y")
            lpp = self.spacing * (max(self.S) - min(self.S))
            dz = max(v for (st, r, p), v in self.table.items() if r == "deck_z")
            refs = {"船宽": (b2, 0.05), "型宽": (b2, 0.05), "站距": (self.spacing, 0.05), "船长": (lpp, 0.05), "两柱间长": (lpp, 0.05),
                    "垂线间长": (lpp, 0.05), "型深": (dz, 0.15), "总长": (lpp, 0.2), "最大船长": (lpp, 0.2)}
            found = []
            for n, (v, un) in self.pairs.items():
                if un:
                    if n in refs:
                        found.append((n, TO_M[un]))
                    continue
                if n not in refs or not v:
                    continue
                ref, tol = refs[n]
                for j in range(-3, 4):
                    q = v * 10.0 ** j / ref
                    if (abs(q - 1) <= tol) if n not in ("总长", "最大船长") else (0.98 <= q <= 1 + tol):
                        found.append((n, 10.0 ** j))
                        break
            units = sorted({round(k, 9) for _, k in found})
            if len(units) == 1:
                self._nu = units[0]
                if any(un is None for n, (v, un) in self.pairs.items() if n in refs):
                    self.notes.append(f"说明文字里有没写单位的数：按船宽、站距、船长、型深与型值表、站线格对出来，这里的数乘 {units[0]:g} 是米。")
            else:
                self._nu = None
                if len(units) > 1:
                    self.notes.append("说明文字里的长度单位不一致：" + "、".join(f"{n}×{k:g} 米" for n, k in found))
        return self._nu

    def _length(self, *names):
        """图上“项目: 数值单位”写的长度，换成米。没写单位的数不按数值大小猜：同一组说明文字里的单位由 _notes_unit 按图上别的数对出来，
        对不出来这个数就不用（返回 None，并写备注）。"""
        for n in names:
            if n in self.pairs:
                v, un = self.pairs[n]
                if un:
                    return v * TO_M[un]
                k = self._notes_unit()
                if k is None:
                    self.notes.append(f"图上“{n}”写的是 {v:g}，没写单位；同一组说明文字里的单位定不出来（没有能与型值表、站线格对照的数），这个数没有用。")
                    return None
                return v * k
        return None

    def _body_sections(self, by):
        out = {}
        if not self.lp.body:
            return out
        for sg, b in self.lp.body.items():
            for st, h, resid in b["rows"]:
                c = by.get(h)
                if c is None:
                    continue
                z = b["zsign"] * (c.pts[:, 1] - b["y"]) / self.k
                y = np.abs(sg * (c.pts[:, 0] - b["x"])) / self.k
                P = np.column_stack([y, z])                        # 按曲线原来的走向：从船中线一路向外到上端点
                if abs(P[0, 0]) > abs(P[-1, 0]):
                    P = P[::-1]
                out[st] = dict(P=P, handle=h, side=sg, resid=resid, station=float(st), zmin=float(z.min()), zmax=float(P[-1, 1]), ymax=float(y.max()))
        return out

    def _bilge_radius(self, d):
        """舭部圆弧半径（米）。依据按可靠程度排：① 图上的半径标注（文字是“R 数字”，圆心落在横剖线图里）；
        ② 横剖线图里画的圆弧；③ 对画出来的剖面靠近船底的一段拟合圆。都没有就返回 None（按四分之一椭圆弧假设）。"""
        if not self.lp.body:
            self.bilge_evidence = []
            return None, "没有认出横剖线图"
        vals = defaultdict(list)
        ev = []                                                 # 每一处依据在哪个站、圆心在哪（平底宽度和船底高度）
        f = FRAMES[self.lp.frame]
        def in_body(x, dz):                                   # 图纸坐标换到当前坐标架后，是否落在横剖线图的基线附近
            return abs(x - b["x"]) / self.k <= 1.05 * self.bmax and -0.3 <= dz <= 1.6
        for dm in d.dims:
            if dm["dimtype"] == 4 and dm["p1"] and dm["measurement"] and P_RADIUS.match((dm["text"] or "").replace(" ", "")):
                for b in self.lp.body.values():
                    x, y = f(*dm["p1"])
                    if in_body(x, b["zsign"] * (y - b["y"]) / self.k):
                        vals["图上半径标注 " + dm["text"].replace(" ", "")].append(float(dm["measurement"]) / self.k)
                        ev.append((b, x, y, float(dm["measurement"]) / self.k))
                        break
        if not vals:
            raw = {c["handle"]: c["entity"] for c in d.curves}
            for c in self.lp.fd.curves:
                e = raw.get(c["handle"])
                if c["type"] != "ARC" or e is None:
                    continue
                p = c["pts"]
                for b in self.lp.body.values():
                    if all(in_body(x, b["zsign"] * (y - b["y"]) / self.k) for x, y in zip(p[:, 0], p[:, 1])):
                        vals["横剖线图里画的圆弧 " + c["handle"]].append(float(e.dxf.radius) / self.k)
                        cx, cy = f(e.dxf.center.x, e.dxf.center.y)
                        ev.append((b, cx, cy, float(e.dxf.radius) / self.k))
                        break
        self.bilge_evidence = []
        if vals:
            how, v = max(vals.items(), key=lambda kv: len(kv[1]))
            if max(max(vv) for vv in vals.values()) - min(min(vv) for vv in vals.values()) > 0.02 * np.median(v):
                self.notes.append(f"舭部半径的几处依据不一致：{ {k: sorted(set(round(x, 4) for x in vv)) for k, vv in vals.items()} }")
            for b, x, y, r_ in ev:                            # 圆心：在平底边线的正上方、离船底一个半径
                self.bilge_evidence.append(dict(station=abs(x - b["x"]) / self.k / self.spacing, bl=abs(x - b["x"]) / self.k,
                                                z0=b["zsign"] * (y - b["y"]) / self.k - r_, r=r_))
            return float(np.median(v)), how
        self.notes.append("图上没有找到舭部半径的依据（没有半径标注、没有圆弧）：舭部按四分之一椭圆弧假设。")
        return None, None

    def _classify_extras(self, d):
        """给没对上型值表任何一列、但属于船体的线定身份：折角线、首柱一带、船尾一带、首尾端的横线。"""
        lp = self.lp
        self.knuckle, self.bow_chain, self.stern_lines, self.stern_plan, self.bow_plan = [], [], [], [], []
        self.deck_center, self.camber_kind = [], None            # 纵剖面图里的甲板中线（画了才有）；它与哪一种梁拱分布对得上
        self.edges_prof, self.edges_plan, self.extra_log = [], [], []
        known = set(lp.matches) | ({h for b in lp.body.values() for h in b["handles"]} if lp.body else set())
        texts = lp.fd.texts
        u = lp.fd.scale
        def nearest_to_text(pat):
            """写着 pat 的文字，离它最近的待定的曲线是哪一条：{句柄: 文字锚点到线上的点的距离}。
            几条线都在文字附近时，最近的才是它说的那条；按到线上的点量，不按到外接框中心的距离量（线是弯的、长的，外接框中心可以离线很远）。"""
            out = {}
            for t in texts:
                if not pat.search(t["text"]):
                    continue
                best = None
                for c in lp.curves:
                    if c.handle in known or c.len < 0.08 * abs(dl) or is_leader(c) or in_body_plan(c) or not (in_prof(c) or in_plan(c)):
                        continue
                    dd = float(np.min(np.hypot(c.pts[:, 0] - t["x"], c.pts[:, 1] - t["y"])))
                    if best is None or dd < best[0]:
                        best = (dd, c)
                if best:
                    out[best[1].handle] = min(out.get(best[1].handle), best[0]) if best[1].handle in out else best[0]
            return out
        def by_leader(c, pat):
            """有一条引线：一端在写着 pat 的文字旁边，另一端落在这条线上。"""
            for t in texts:
                if not pat.search(t["text"]):
                    continue
                for a, b, h in lp.fd.dlines:
                    if math.hypot(t["x"] - a[0], t["y"] - a[1]) < 1.5 * u and np.min(np.hypot(c.pts[:, 0] - b[0], c.pts[:, 1] - b[1])) < 1.5 * u:
                        return True
                    if math.hypot(t["x"] - b[0], t["y"] - b[1]) < 1.5 * u and np.min(np.hypot(c.pts[:, 0] - a[0], c.pts[:, 1] - a[1])) < 1.5 * u:
                        return True
            return False
        def is_leader(c):
            return c.type == "LINE" and any(math.hypot(t["x"] - p[0], t["y"] - p[1]) < 1.2 * u for p in (c.pts[0], c.pts[-1]) for t in texts)
        pl, pr = lp.plan, lp.prof
        Bm, Hm = self.bmax * self.k, max(v for (st, r, p), v in self.table.items() if r == "deck_z") * self.k      # 图纸单位
        flat = lambda c: c.xmax - c.xmin < 1e-6 * max(1.0, Bm) or c.ymax - c.ymin < 1e-6 * max(1.0, Bm)      # 横平竖直的直线
        in_prof = lambda c: (lambda lo, hi: c.ymin >= lo - 1e-6 and c.ymax <= hi + 1e-6)(*sorted((pr["y"], pr["y"] + pr["sign"] * Hm * 1.15)))
        in_plan = lambda c: (lambda lo, hi: c.ymin >= lo - 1e-6 and c.ymax <= hi + 1e-6)(*sorted((pl["y"], pl["y"] + pl["sign"] * Bm * 1.15)))
        x0, dl = lp.lattice.x0, lp.lattice.d
        s_last = max(self.S)
        def in_body_plan(c):
            """整条线落在横剖面图的范围内（中线两侧一个型宽、基线上下一个型深）：横剖面图里没对上站号的剖面和圆弧不算船体的线。"""
            return any(abs((c.xmin + c.xmax) / 2 - b["x"]) <= 1.1 * self.bmax * self.k and abs((c.ymin + c.ymax) / 2 - b["y"]) <= 1.1 * Hm
                       for b in (lp.body.values() if lp.body else []))
        kn_txt = nearest_to_text(P_KNUCKLE)                 # 文字离线多远才算在旁边：7 倍字高以内（1:1 的图上约 2 米）；再远就不凭文字认
        for c in lp.curves:
            if c.handle in known or c.len < 0.08 * abs(dl) or is_leader(c) or in_body_plan(c):   # 引线（一端连着说明文字的短线）不是船体的线
                continue
            if in_prof(c):
                xx, zz = self._ship(c, "prof")
                if flat(c):
                    if c.xmax <= x0 + 0.01 * abs(dl) and not is_leader(c):
                        self._add(self.edges_prof, dict(x=float(xx[0]), z0=float(zz.min()), z1=float(zz.max()), handle=c.handle), c, "位置", "船尾端线（纵剖面图里 0 号站以后的竖线）")
                elif self._is_deck_center(xx, zz):
                    self._add(self.deck_center, Fn(xx, zz, c.handle, "甲板中线"), c, "位置", "甲板中线（纵剖面图里在甲板边线上方，高出的量与“最大梁拱”对得上）")
                elif c.handle in kn_txt and kn_txt[c.handle] <= 7.0 * u:
                    self._add(self.knuckle, Fn(xx, zz, c.handle, "折角线"), c, "文字",
                              f"折角线（写着“折角线”的文字离这条线最近，{kn_txt[c.handle] / u:.1f} 倍字高）")
                elif by_leader(c, P_KNUCKLE):
                    self._add(self.knuckle, Fn(xx, zz, c.handle, "折角线"), c, "文字", "折角线（有引线从“折角线”几个字指过来）")
                elif self._on_knuckle(xx, zz) >= 2:
                    self._add(self.knuckle, Fn(xx, zz, c.handle, "折角线"), c, "几何", "折角线（船首几个剖面的上端点都落在它上面）")
                elif c.xmin >= lp.lattice.x(s_last - 4) and not is_leader(c):
                    self._add(self.bow_chain, Fn(xx, zz, c.handle, "首柱一带"), c, "位置", "首柱一带（纵剖面图里最靠前的线）")
                elif c.xmax <= x0 + 0.01 * abs(dl) and not is_leader(c):
                    self._add(self.stern_lines, Fn(xx, zz, c.handle, "船尾"), c, "位置", "船尾（纵剖面图里 0 号站以后的线）")
            elif in_plan(c) and not is_leader(c):
                xx, yy = self._ship(c, "plan")
                if flat(c):
                    if abs(min(abs(yy))) <= 0.02 * self.bmax and c.len >= 0.5 * Bm:
                        self._add(self.edges_plan, dict(x=float(xx[0]), y0=float(yy.min()), y1=float(yy.max()), handle=c.handle), c, "位置", "首尾端的横线（半宽水线图里从船中线画到甲板边线的竖线）")
                elif c.xmax <= x0 + 0.01 * abs(dl):
                    self._add(self.stern_plan, Fn(xx, yy, c.handle, "船尾"), c, "位置", "船尾（半宽水线图里 0 号站以后的线）")
                elif c.xmin >= lp.lattice.x(s_last) - 0.01 * abs(dl):
                    self._add(self.bow_plan, Fn(xx, yy, c.handle, "船首"), c, "位置", "船首（半宽水线图里最靠前的线）")
        if self.deck_center:                                     # 几条都像时取覆盖船长最长的
            f = max(self.deck_center, key=lambda q: q.hi - q.lo)
            self.deck_center, self.camber_kind = [f], self._camber_kind(f)
        if not self.knuckle and any(P_KNUCKLE.search(t["text"]) for t in texts):
            self.notes.append("图上写着“折角线”，但没能认出是哪条线（文字离哪条线都不在 7 倍字高以内；船首几个剖面的折角也不在同一条线上）：折角线没有用，折角以上那段按没有折角的剖面拼。")

    def _deck_rise(self, a, b):
        """甲板中线的候选线在船长范围里的各点：(x, 比甲板边线高多少, 那里的甲板边线半宽)。"""
        L = max(self.S) * self.spacing
        m = (a >= 0.0) & (a <= L)
        dk = [self.deck(float(x)) for x in a[m]]
        return a[m], np.array([z - q[1] for z, q in zip(b[m], dk)]), np.array([q[0] for q in dk])

    def _camber_kind(self, f):
        """这条甲板中线与哪一种梁拱分布对得上（均方根偏差小的那种）："law" 梁拱曲线全船同一条（剖面越窄拱高越小，按 (半宽 / 型宽一半)² 缩），"const" 每个剖面一样大。"""
        b = self.breadth / 2 if self.breadth else self.bmax
        _, d, yd = self._deck_rise(f.a, f.b)
        law = self.camber * (yd / b) ** 2 if b > 0 else np.full(len(d), np.nan)
        return "law" if np.isfinite(law).all() and float(np.mean((d - law) ** 2)) < float(np.mean((d - self.camber) ** 2)) else "const"

    def _is_deck_center(self, xx, zz):
        """纵剖面图里的一条线是不是甲板中线：在甲板边线上方，高出的量处处为正、不超过最大梁拱的 1.3 倍，并且与两种梁拱分布里的一种对得上
        （均方根偏差不到最大梁拱的 15%）；覆盖船长的一半以上。说明文字里没有“最大梁拱”时不认——光凭位置分不出甲板中线和甲板上的围壁、舱口围板等线。"""
        if self.camber is None:
            return False
        x, d, yd = self._deck_rise(np.asarray(xx, float), np.asarray(zz, float))
        L = max(self.S) * self.spacing
        if len(x) < 4 or x.max() - x.min() < 0.5 * L:
            return False
        ok = np.isfinite(d) & (d > 1e-4) & (d <= 1.3 * self.camber)
        if ok.mean() < 0.9:
            return False
        b = self.breadth / 2 if self.breadth else self.bmax
        law = self.camber * (yd / b) ** 2 if b > 0 else np.full(len(d), np.inf)
        return min(float(np.sqrt(np.mean((d[ok] - self.camber) ** 2))), float(np.sqrt(np.mean((d[ok] - law[ok]) ** 2)))) <= 0.15 * self.camber

    def camber_rise(self, x):
        """中线处的梁拱拱高（米）。图上有甲板中线时取自那条线（夹在 0 到 1.3 倍最大梁拱之间）；那条线没画到的地方按对得上的那一种分布算。"""
        f = self.deck_center[0]
        if f.has(x):
            return float(np.clip(f(x) - self.deck(x)[1], 0.0, 1.3 * self.camber))
        b = self.breadth / 2 if self.breadth else self.bmax
        return self.camber * ((self.deck(x)[0] / b) ** 2 if (self.camber_kind == "law" and b > 0) else 1.0)

    def camber_note(self):
        """回执里关于梁拱的说明：取自图上的甲板中线时说取自哪里；没画时说明分布是假设。"""
        if self.camber is None:
            return None
        if self.deck_center:
            return "梁拱沿船长怎么变，取自纵剖面图里的甲板中线（见 identification.json 的“另外定身份的线”）；梁拱曲线本身按抛物线（图上没有画它的形状）。"
        return ('梁拱的分布是假设：开关 camber="law" 时梁拱曲线全船同一条、剖面越窄梁拱越小；"const" 时每个剖面的梁拱一样大。'
                "图上只给了最大梁拱，纵剖面图里没有画甲板中线，没有从图上取证。")

    def _set_ends(self):
        """首尾两端的横线：所有与型值表对上了的半宽水线图曲线都没有伸到它外面的那种。船中间也会有不伸出去的横线，不算。"""
        lo = min([f.lo for (v, r, p), ps in self.R.items() for f in ps.fns if v == "plan"] or [0.0])
        hi = max([f.hi for (v, r, p), ps in self.R.items() for f in ps.fns if v == "plan"] or [0.0])
        self.ends = dict(aft=[e for e in self.edges_plan if e["x"] < lo - 1e-3], fore=[e for e in self.edges_plan if e["x"] > hi - 1e-3])
        for e in self.edges_plan:
            if lo - 1e-3 <= e["x"] <= hi - 1e-3:
                self.notes.append(f"半宽水线图里 x={e['x']:.2f} 米处有一条从船中线画出去的横线，不在首尾两端，没有当作端线用。")

    def _attach_stern_deck(self):
        """半宽水线图里 0 号站以后的线，如果它在 0 号站处的半宽与甲板边线相同，就是甲板边线的船尾一段。"""
        ps = self.R.get(("plan", "deck_y", None))
        y0 = ps(0.0)[0] if ps else None
        for f in self.stern_plan:
            if y0 is not None and f.has(0.0, 1e-3) and abs(f(0.0) - y0) < 0.01 * self.bmax:
                f.name = "甲板边线半宽（船尾一段）"
                self.R[("plan", "deck_y", None)] = Pieces(ps.fns + [f])
                self.notes.append(f"半宽水线图里 0 号站以后的线 {f.handle}：在 0 号站处半宽 {f(0.0):.3f} 米，与甲板边线相同，按甲板边线的船尾一段用。")
                ps = self.R[("plan", "deck_y", None)]

    def _add(self, lst, item, c, how, what):
        lst.append(item)
        self.extra_log.append(dict(handle=c.handle, type=c.type, what=what, how=how))

    def _on_knuckle(self, xx, zz):
        """船首一侧画了的剖面，有几个的上端点、或者剖面上的折角（折线在这里转了向），落在这条线上。"""
        f = Fn(xx, zz)
        n = 0
        for st, b in self.body.items():
            x = st * self.spacing
            if st > max(self.S) - 4 and f.has(x, 1e-6) and (abs(f(x) - b["zmax"]) < 0.03 or any(abs(f(x) - z) < 0.03 for _, z in corners(b["P"]))):
                n += 1
        return n

    def _stern(self):
        """船尾上部外飘的依据（都是图上画的线）：
        半宽水线图里 0 号站以后的端部横线 → 船尾端线的位置 x_aft、半宽；
        纵剖面图里从 0 号站斜向船尾、落在端线上的线 → 0 号站的分界线高度 zc0、端线上的高度 zcT；
        纵剖面图里甲板边线在 x_aft 处的高度 zdT；半宽水线图里甲板边线在 x_aft 处的半宽 ydT。"""
        aft = self.ends["aft"]
        if not aft:
            self.notes.append("半宽水线图里 0 号站以后没有端部横线：船尾按 0 号站封平。")
            return None
        x_aft = min(e["x"] for e in aft)
        y_end = max(e["y1"] for e in aft if abs(e["x"] - x_aft) < 1e-3)
        eps = 1e-3
        rake = [f for f in self.stern_lines if f.has(0.0, eps) and f.has(x_aft, eps)]
        if not rake:
            self.notes.append("纵剖面图里没有从 0 号站斜向船尾端线的线：不知道船尾上部从哪里开始外飘，船尾按 0 号站封平。")
            return None
        ydT, zdT = self.deck(x_aft)
        if ydT is None:
            for f in self.stern_plan:
                if f.has(x_aft, eps):
                    ydT = f(x_aft)
        if ydT is None or zdT is None:
            self.notes.append("船尾端线处的甲板边线（半宽或高度）图上没有画到：船尾按 0 号站封平。")
            return None
        return dict(x_aft=x_aft, zc0=rake[0](0.0), zcT=rake[0](x_aft), ydT=ydT, zdT=zdT, y_end=y_end,
                    rake=rake[0].handle, edge=[e["handle"] for e in aft if abs(e["x"] - x_aft) < 1e-3])

    # ---- 各条线在 x 处的值（米） ----
    def _stem_chain(self):
        """首柱一带的线里，从船底线的前端往前一条条接得上的那些（首柱、首柱头）。接得上 = 端点相接，或者起点与前一端的
        高度相同、位置更靠前（中间是平的船底，图上没有另外画线）。接不上的可能是没认出来的别的线（例如没认出文字的折角线），不当船底用。
        没有认出船底线时只能把首柱一带全都当候选，并在备注里说明。"""
        if getattr(self, "_stem", None) is None:
            bot = self.R.get(("prof", "bottom", None), EMPTY).fns
            chain = []
            if bot:
                tol = 0.01 * self.spacing
                end = (bot[-1].hi, float(bot[-1](bot[-1].hi)))          # 最靠前的一段船底线的前端
                rest = list(self.bow_chain)
                while True:
                    hit = nxt = None
                    for f in sorted(rest, key=lambda f: f.lo):            # 先试最靠后的那条
                        e0, e1 = (f.lo, float(f(f.lo))), (f.hi, float(f(f.hi)))
                        for e, other in ((e0, e1), (e1, e0)):
                            if math.hypot(e[0] - end[0], e[1] - end[1]) < tol or (abs(e[1] - end[1]) < tol and e[0] >= end[0] - tol):
                                hit, nxt = f, other
                                break
                        if hit is not None:
                            break
                    if hit is None:
                        break
                    chain.append(hit)
                    rest.remove(hit)
                    end = nxt
            else:
                chain = list(self.bow_chain)
                if chain:
                    self.notes.append("没有认出纵剖面图里的船底线：首柱一带的线全部当作船底的候选。")
            self._stem = chain
        return self._stem

    def keel(self, x):
        """船底线在 x 处的高度（米）。认成船底线的线有几段都画到 x 时以最长的那一段为准：与船底线重合的一段纵剖线也会被认成船底线，
        它离开船底以前样条会上下摆几厘米，取最低值就把船底拉低了。首柱一带的线只在船底线没画到的地方用。"""
        bot = sorted(self.R.get(("prof", "bottom", None), EMPTY).fns, key=lambda f: f.hi - f.lo, reverse=True)
        c = [f(x) for f in bot if f.has(x, 1e-3)][:1]
        c += [f(x) for f in self._stem_chain() if f.has(x, 1e-3)]
        return max(0.0, min(c)) if c else 0.0

    def beyond(self, x):
        """x 是否在最后一个站号以外（首柱头那一段）。"""
        return x > self.S[-1] * self.spacing + 1e-9

    def buttock(self, yb, x):
        """纵剖线 y=yb 在 x 处的高度。图上画了的那一段用图上的值；两段之间平底还延伸到这个宽度的地方就是船底；
        画的范围以外没有这个点（例如首柱前面）。最后一个站号以外不抬高到船底线：首柱头端面上，各条纵剖线的端点比船中线上的首柱顶点低。"""
        ps = self.R.get(("prof", "buttock", yb))
        if ps is None:
            return None
        v, _ = ps.raw(x)
        if v is not None:
            return v if self.beyond(x) else max(v, self.keel(x))
        bl = self.bl(x)[0]
        if bl is not None and bl >= yb - 1e-6:
            return self.keel(x)
        t = self._tcol.get(("buttock", yb))
        if t is not None and t.has(x / self.spacing, 1e-3):
            v = t(x / self.spacing)                    # 图上这里没有画线：用型值表里这一列的数（斜线的格子没有数，不会补到这里）
            return v if self.beyond(x) else max(v, self.keel(x))
        before = [f for f in ps.fns if f.hi < x]
        after = [f for f in ps.fns if f.lo > x]
        if before and after:
            a, b = before[-1], after[0]
            x1 = a.hi
            while x1 < b.lo and (self.bl(x1)[0] or 0.0) >= yb - 1e-6:      # 平底边线收到这个宽度以内的位置
                x1 += 0.01 * self.spacing
            x1 = min(x1, b.lo)
            t = (x - x1) / max(b.lo - x1, 1e-9)
            return self.keel(x1) + t * (b(b.lo) - self.keel(x1))
        return None

    def wl(self, z, x):
        v = self.R.get(("plan", "wl", z), EMPTY)(x)[0]
        if v is None:
            t = self._tcol.get(("wl", z))
            v = t(x / self.spacing) if t is not None and t.has(x / self.spacing, 1e-3) else None     # 图上这里没有画线：用型值表
        return v

    def deck(self, x):
        return self.R.get(("plan", "deck_y", None), EMPTY)(x)[0], self.R.get(("prof", "deck_z", None), EMPTY)(x)[0]

    def bl(self, x):
        v, src = self.R.get(("plan", "bl", None), EMPTY)(x)
        if v is not None:
            return v, src
        t = self._tcol.get(("bl", None))                                 # 图上这里没有画线：用型值表（只有船底在基线上的站才有数）
        return (t(x / self.spacing), "型值表里的平底边线（图上这里没有画线）") if t is not None and t.has(x / self.spacing, 1e-3) else (None, None)

    def knuckle_z(self, x):
        for f in self.knuckle:
            if f.has(x, 1e-3):
                return f(x)
        return None

    # ---- 剖面 ----
    def _flat_of(self, b, r=None):
        """横剖面图里画了的剖面的平底宽度（米）：剖面离开船底线 1 毫米处的半宽，减去舭部圆弧在 1 毫米高度上已经伸出去的那一截。
        圆弧半径先用这一站自己的依据（横剖线图里这一站旁画的圆弧或半径标注），没有就用给定的 r，再没有用全船的那个；量不出来返回 None。"""
        P = np.asarray(b["P"], float)
        z0 = P[0, 1]
        zz = np.maximum.accumulate(P[:, 1])
        tol = 1e-3
        k = int(np.argmax(zz > z0 + tol))
        if zz[k] <= z0 + tol:
            return None
        y = float(P[k, 0] if zz[k] <= zz[k - 1] + 1e-12 else P[k - 1, 0] + (z0 + tol - zz[k - 1]) / (zz[k] - zz[k - 1]) * (P[k, 0] - P[k - 1, 0]))
        r = self.bilge_r if r is None else r
        for e in self.bilge_evidence:
            if abs(e["station"] - b["station"]) < 0.3 and abs(e["z0"] - z0) < 0.02 and abs(e["bl"] - y) < 0.05:
                r = e["r"]
                break
        if r:
            y -= math.sqrt(max(2 * r * tol - tol * tol, 0.0))
        return max(y, 0.0)

    def _bl_ends(self):
        """平底边线哪一头是收到中线附近断掉的：图上这条线常画到中线附近为止，它断的地方就是平底消失的地方。
        按末端一段的走向延到中线，返回 [(站号位置, 半宽)]：断点本身、延伸到中线的那个点（半宽 0）都算依据。延伸不到两站以内不算。"""
        out = []
        for f in self.R.get(("plan", "bl", None), EMPTY).fns:
            L = min(1.0, 0.5 * (f.hi - f.lo))
            if L <= 1e-9:
                continue
            for end, far in ((f.hi, f.hi - L), (f.lo, f.lo + L)):
                v, s = f(end), (f(end) - f(far)) / L              # 末端的半宽、往末端方向每米的变化
                out.append((float(end) / self.spacing, float(v)))
                if v > 1e-6 and s < -1e-9 and -v / s <= 2.0 * self.spacing:
                    out.append((float(end + (-v / s if end == f.hi else v / s)) / self.spacing, 0.0))
        return out

    def flat(self, x, skip=()):
        """这里平底的半宽（米）。依据按可靠程度：平底边线（图上画的线；没有线的地方用型值表）——船底抬高的站也可能有平底，只要有这条线就用；
        平底边线收到中线断掉的地方，按末端的走向延到中线，那以后没有平底；没有平底边线的站只有横剖面图里画的剖面能量出平底宽度，就用它。
        沿站号不过冲地插值。船尾一端（最靠后的依据站以后）按最靠边的一站不变；首端（最靠前的依据站到首柱头）按到首柱头的距离线性收到零，
        画到这里的纵剖线给出范围：落在船底线上的纵剖线以内一定还是平底，已经离开船底线的纵剖线以外已经不是平底；
        再宽不能超过这里甲板边线半宽的九成。两头这些都是假设。
        一种依据都没有返回 (None, None)。"""
        key = tuple(sorted(skip))
        if key not in self._flat_cache:
            pts = {}
            for st, b in self.body.items():
                if st in skip:
                    continue
                xs_ = st * self.spacing
                w = self._flat_of(b)
                if w is not None and self.bilge_r:               # 量的那一下该减多少与这一站的舭部半径有关：先按全船的半径量，再按这一站放得下的半径重量一次
                    r_ = self._arc_radius(w, self.bilge_r, xs_, self.keel(xs_))
                    if r_ is not None and r_ > 1e-6:
                        w = self._flat_of(b, r_)
                if w is not None:
                    pts[float(st)] = (w, "横剖面图里画的剖面的平底宽度")
            for st in self.S:
                v = self.bl(st * self.spacing)[0]
                if v is not None and v > 1e-6:
                    pts[float(st)] = (float(v), "平底边线（图上的线；没有线的地方用型值表）")
            for q, v in self._bl_ends():
                pts.setdefault(q, (v, "平底边线的断点（按末端的走向延到中线）"))
            ss = sorted(pts)
            self._flat_cache[key] = (Fn(ss, [pts[q][0] for q in ss], "", "平底宽度"), ss) if len(ss) >= 2 else (None, [])
        f, ss = self._flat_cache[key]
        if f is None:
            return None, None
        st = float(x) / self.spacing
        if ss[0] - 1e-9 <= st <= ss[-1] + 1e-9:
            return f(st), "平底边线"
        if st < ss[0]:
            return f(ss[0]), f"最靠后的依据是 {ss[0]:g} 号站：再往船尾平底宽度按这一站不变（假设）"
        x_e = ss[-1] * self.spacing
        w = f(ss[-1]) * max(0.0, (self.x_tip - x) / max(self.x_tip - x_e, 1e-9))       # 到首柱头的距离线性收到零
        zk = self.keel(x)
        how = f"{ss[-1]:g} 号站的平底宽度到首柱头按距离线性收到零（假设）"
        on = [yb for yb in self.buttocks if (v := self.buttock(yb, x)) is not None and abs(v - zk) <= 1e-3]
        if on and max(on) > w:
            w, how = max(on), f"{ss[-1]:g} 号站的平底宽度向首柱头收窄，至少到还落在船底线上的 {max(on) * 1000:.4g} 毫米纵剖线（假设）"
        off = [yb for yb in self.buttocks if (v := self.buttock(yb, x)) is not None and v > zk + 1e-3]
        if off and min(off) < w:
            w, how = min(off), f"{ss[-1]:g} 号站的平底宽度向首柱头收窄，到已经离开船底线的 {min(off) * 1000:.4g} 毫米纵剖线为止（假设）"
        yd = self.deck(x)[0]
        if yd is not None and w > 0.9 * yd:
            w, how = 0.9 * yd, f"{ss[-1]:g} 号站的平底宽度向首柱头收窄，不超过这里甲板边线半宽的九成（假设）"
        return w, how

    def _arc_radius(self, bl, r, x, z0):
        """这一圈剖面放得下的舭部圆弧半径（米）：从图上的半径 r 起步，不超过甲板边线到平底边线的水平距离和到船底的高度，
        并且圆弧不超出任何一条依据线在 x 处的半宽（各条水线、纵剖线、甲板边线）。圆心高度以下的依据点：圆弧在那个高度上不超过它；
        圆心高度以上的依据点：弧顶不超过它。依据点落在圆弧里面，说明这里的舭部比图上注的那个半径瘦（图上的半径通常只注在平行中体），
        半径收到它为止。
        离船底不到半径十分之一的依据点不用：贴近平底的一个点，读数差半毫米高度，折成半径就差几十厘米（落在平底上的纵剖线就常这样）。
        图上没有甲板边线返回 None。"""
        yd, zd = self.deck(x)
        if yd is None or zd is None:
            return None
        hmin = max(0.1 * r, 5e-3)
        pts = [(yd, zd - z0)]
        pts += [(y, z - z0) for z in self.wls if (y := self.wl(z, x)) is not None and z > z0 + hmin]
        pts += [(yb, v - z0) for yb in self.buttocks if yb > bl + 1e-6 and (v := self.buttock(yb, x)) is not None and v > z0 + hmin]
        for _ in range(8):
            r2 = min(r, max(yd - bl, 0.0), max(zd - z0, 0.0))
            for y, h in pts:
                if y <= bl + 1e-9 or h <= 1e-9:
                    continue
                r2 = min(r2, max(y - bl, 0.0) if h >= r2 else max(((y - bl) ** 2 + h * h) / (2 * h), 0.0))
            if abs(r2 - r) <= 1e-9:
                break
            r = r2
        return r

    def _tangent_arc(self, bl, r, x, z0, src):
        """与平底相切、半径 r 的舭部圆弧（圆心在平底边线正上方；r 先按这一站放得下多大定好，见 _arc_radius）。
        弧走到与“切点 → 上方第一个圆外的点”那条直线相切为止。只比圆外面一点点（不到半径的百分之五，也不到 5 毫米）的点不算圆外：
        它本来就该在圆弧上，差的那一点是画图误差，拿它当终点的话弧只走一小段就停下，剖面会被挖空。
        上面的点都还在圆里或只差一点点（例如水线正好切在圆弧上）就是四分之一圆。
        返回 dict(r=半径, q=第一个圆外的点 (半宽, 高出船底的高度) 或 None, theta=圆弧到的圆心角, pts=弧上的点（不含两个端点）)；做不出来返回 None。"""
        yd, zd = self.deck(x)
        if r is None or r <= 1e-6:
            return None
        C = np.array([bl, r])
        q = None
        for z in list(self.wls) + [None]:
            if z is None:
                y, zz = (yd, zd) if (yd is not None and zd is not None) else (None, None)
            else:
                y, zz = self.wl(z, x), z
            if y is None or zz is None or zz <= z0 + 1e-6:
                continue
            p = np.array([y, zz - z0])
            if math.hypot(*(p - C)) >= r + max(0.05 * r, 5e-3):
                q = p
                break
        theta = math.pi / 2
        if q is not None:
            v = q - C
            d = math.hypot(*v)
            a, base = math.acos(min(r / d, 1.0)), math.atan2(v[1], v[0])
            cands = [t for t in (base + a, base - a) if -math.pi / 2 - 1e-12 <= t <= math.pi / 2 + 1e-12]
            if not cands:
                return None
            theta = min(cands) + math.pi / 2                               # 取靠下的那个切点
        if theta <= 1e-9:
            return None
        ts = np.linspace(-math.pi / 2, -math.pi / 2 + theta, 26)[1:-1]
        return dict(r=r, q=None if q is None else (float(q[0]), float(q[1])), theta=theta,
                    pts=[(bl + r * math.cos(t), z0 + r + r * math.sin(t), f"舭部圆弧 R{r * 1000:g}（{src}）") for t in ts])

    def _on_arc(self, y, z):
        """(y, z) 是不是落在刚加的舭部圆弧上（圆弧已经经过它，不单独当水线点加）。"""
        if getattr(self, "_arc", None) is None:
            return False
        bl, r, z0, theta = self._arc
        dy, dh = y - bl, z - z0 - r
        return math.hypot(dy, dh) <= r * 1.02 and -math.pi / 2 - 1e-9 <= math.atan2(dh, dy) <= -math.pi / 2 + theta + 1e-9

    def _bilge(self, pts, x, bl):
        """平底与船侧之间的圆角（平底边线 → 最低一条水线）。只在没有别的点覆盖这一段时加。
        v0、v1（bilge_keel 关着）：最靠外的纵剖线落在平底边线以外就不加；而且只有船底正好在基线上才认得出平底。
        bilge_keel 打开：只要有平底边线就加（船底抬高了几厘米的站也加）。有半径依据时画圆弧：最低一条水线正好切在圆弧顶上的是四分之一圆；
        否则是与平底相切、走到与舷侧相切的圆弧。没有半径依据才按四分之一椭圆弧假设。"""
        self._arc = None
        r = self.bilge_r
        if not self.wls:
            return
        z1 = self.wls[0]
        y1 = self.wl(z1, x)
        z0 = self.keel(x) if self.opts.get("bilge_keel") else 0.0
        if not self.opts.get("bilge_keel"):
            if y1 is None or y1 <= bl + 1e-6 or z1 <= z0 + 1e-6:
                return
            tol = 1e-6
            flat = all(self.buttock(yb, x) is not None and abs(self.buttock(yb, x)) <= tol for yb in self.buttocks)
            if not flat or any(yb >= bl - 1e-6 for yb in self.buttocks):
                return
            if r is not None and abs((y1 - bl) - r) < 0.06 * r and z1 >= r - 0.06 * r:
                for t in np.linspace(0, 1, 9)[1:-1]:
                    pts.append((y1 - r + r * math.sin(t * math.pi / 2), r * (1 - math.cos(t * math.pi / 2)), f"舭部圆弧 R{r * 1000:g}（{self.bilge_src}）"))
            else:
                for t in np.linspace(0, 1, 8)[1:-1]:
                    pts.append((bl + (y1 - bl) * math.sin(t * math.pi / 2), z1 * (1 - math.cos(t * math.pi / 2)), "假设：舭部是四分之一椭圆弧"))
            return
        if r is not None and y1 is not None and y1 > bl + 1e-6 and abs((y1 - bl) - r) < 0.06 * r and z1 - z0 >= r - 0.06 * r:
            for t in np.linspace(0, 1, 9)[1:-1]:
                pts.append((y1 - r + r * math.sin(t * math.pi / 2), z0 + r * (1 - math.cos(t * math.pi / 2)), f"舭部圆弧 R{r * 1000:g}（{self.bilge_src}）"))
            return
        if r is not None and r > 1e-6:
            r_ = self._arc_radius(bl, r, x, z0)                 # 这一站放得下的半径：通常比图上注的小（越靠近首尾舭部越瘦）
            fit = self._tangent_arc(bl, r_, x, z0, self.bilge_src) if r_ is not None else None
            if fit:
                q = fit["q"]
                if q is not None and q[0] > bl + 1e-6 and (q[0] - bl) ** 2 / q[1] > r_ * (1 + 1e-9):
                    # 从平底边线到上方第一个圆外的点（半宽差 a、高度差 b）：按四分之一椭圆走，在平底边线处的等效半径是 a²/b，比圆弧的大，
                    # 说明这一段的船底是缓慢抬起的（首尾两端常这样），不是图上注的那个舭部圆角。两种做法里取丰满的那种。
                    for t in np.linspace(0, 1, 8)[1:-1]:
                        pts.append((bl + (q[0] - bl) * math.sin(t * math.pi / 2), z0 + q[1] * (1 - math.cos(t * math.pi / 2)), "假设：平底边线到上方第一个依据点之间是四分之一椭圆弧"))
                    return
                pts.extend(fit["pts"])
                self._arc = (bl, r_, z0, fit["theta"])
                return
        if y1 is None or y1 <= bl + 1e-6 or z1 <= z0 + 1e-6:
            return
        for t in np.linspace(0, 1, 8)[1:-1]:
            pts.append((bl + (y1 - bl) * math.sin(t * math.pi / 2), z0 + (z1 - z0) * (1 - math.cos(t * math.pi / 2)), "假设：舭部是四分之一椭圆弧"))

    @staticmethod
    def _flat_mask(low, zb, bl):
        """拼的剖面里哪些点是平底上的点：高出船底不到 1 毫米（纵剖线、船底线各自读出来差零点几毫米），并且在平底边线以内
        （平底边线以外、只高出船底不到一毫米的纵剖线点不算：那是读数误差，不是平底到这里）。没有平底边线的依据时只看高度。"""
        near = low[:, 1] <= zb + 1e-3
        return near & (low[:, 0] <= bl + 1e-6) if bl is not None else near

    def half_section(self, x, skip=()):
        """x 处的右舷半剖面：从船中线的船底点到甲板边线的折线，每点带来源。只用半宽水线图、纵剖面图和型值表（补图上没有画的线）；
        平底宽度还用横剖面图里画的剖面。skip 里的站号当作没画（留一法）。
        平底范围以内的纵剖线点不比船底低；水线的半宽比甲板边线宽出来很少（不超过甲板边线半宽的百分之二，也不超过 2 毫米）的按甲板边线截齐。"""
        self._arc = None
        zb = self.keel(x)
        yd, zd = self.deck(x)
        pts = [(0.0, zb, "船底线")]
        bl, src = self.flat(x, skip)
        for yb in self.buttocks:
            if yd is not None and yb > yd + 1e-6:        # 这条纵剖线的半宽超出了这里的甲板边线：这一站没有这个点（船底线同时被认成纵剖线时会发生）
                continue
            z = self.buttock(yb, x)
            if z is None:
                continue
            tag = ""
            if bl is not None and bl > 1e-6 and yb <= bl + 1e-6 and z < zb - 1e-9:
                z, tag = zb, "（平底范围以内，高度取船底线）"
            pts.append((yb, z, f"{yb * 1000:.4g} 毫米纵剖线{tag}"))
        if bl is not None and bl > 1e-6:
            pts.append((bl, zb, src))
            self._bilge(pts, x, bl)
        for z in self.wls:
            y = self.wl(z, x)
            if y is None or z <= zb + 1e-6 or self._on_arc(y, z):
                continue
            tag = ""
            if yd is not None and yd > 1e-6 and yd < y <= yd + max(0.02 * yd, 2e-3):
                y, tag, self._wl_clipped = yd, "（比甲板边线宽，按甲板边线截齐）", True
            pts.append((y, z, f"{z * 1000:.4g} 毫米水线{tag}"))
        if yd is None or zd is None:
            return None
        end = self.beyond(x)
        zk = self.knuckle_z(x)
        if zk is not None and zk < zd - 1e-4 and (end or zk > zb):
            pts.append((yd, zk, "折角线"))
        pts.append((yd, zd, "主甲板边线"))
        pts.sort(key=lambda p: (round(p[0], 6), p[1]))
        out = []
        for p in pts:
            if out and abs(p[0] - out[-1][0]) < 1e-4 and abs(p[1] - out[-1][1]) < 1e-4:
                continue
            if not end and out and p[1] < out[-1][1] - 1e-9:   # 从船底向外走，高度应该不降低；数据小矛盾处取不降低（首柱头那一段除外）
                p = (p[0], out[-1][1], p[2] + "（高度取不降低）")
            out.append(p)
        return out

    # ---- 把横剖线图里画的剖面用进来 ----
    def _feats(self, x, ztop=None, skip=()):
        """x 处剖面的一组“特征高度”（米）：船底、舭部（船底到最低一条水线）十六等分、各条水线、上部（最高一条水线到上端点）十六等分、上端点。
        每个特征高度在各站都有同样的含义，画了的剖面与拼出的剖面在这些高度上的半宽之差才能沿站号传递。"""
        zb = self.keel(x)
        if ztop is None:
            sec = self.half_section(x, skip)
            if sec is None:
                return None
            ztop = sec[-1][1]
        wl = [z for z in self.wls if zb + 1e-3 < z < ztop - 1e-3]
        low = wl[0] if wl else zb + 0.25 * (ztop - zb)
        high = wl[-1] if wl else ztop - 0.25 * (ztop - zb)
        f8 = np.linspace(0, 1, 17)[1:-1]
        return zb, ztop, np.concatenate([[zb], zb + f8 * (low - zb), self.wls, high + f8 * (ztop - high), [ztop]])

    def _top_kind(self, st):
        """画了的剖面截到哪儿为止：上端点落在折角线上的是 "knuckle"，落在甲板边线上的是 "deck"。"""
        b = self.body[st]
        x = st * self.spacing
        zk, zd = self.knuckle_z(x), self.deck(x)[1]
        return "knuckle" if (zk is not None and zd is not None and zk < zd - 0.01 and abs(b["zmax"] - zk) < 0.02) else "deck"

    def _top_z(self, x, kind):
        """拼出的剖面上与画的上端点相对应的高度：甲板边线的高度，或者折角线的高度（这里没有折角线就用甲板边线）。"""
        zk = self.knuckle_z(x) if kind == "knuckle" else None
        return zk if zk is not None else self.deck(x)[1]

    def _delta(self, st):
        """画了的剖面与拼出的剖面（截到画的上端点所在的那条线为止）在各特征高度上的半宽之差。
        上端点的高度取图上的甲板边线或折角线（不拿各站画的上端点高度去插值：船首几个剖面停在折角线上、比甲板边线低 0.25 米，
        插出来的高度会鼓到甲板边线以上）。"""
        if st not in self._resid:
            b = self.body[st]
            x = st * self.spacing
            ztop = self._top_z(x, self._top_kind(st))
            zb, ztop, zs = self._feats(x, ztop)
            base = np.array([[p[0], p[1]] for p in self.half_section(x)], float)      # 拼的剖面的折线（段与段之间是直线）
            cut = split_at_z(base, ztop)
            low = cut[1] if cut else base
            yd, yb = _y_at(b["P"], zs), _y_at(low, zs)
            with np.errstate(invalid="ignore"):
                d = yd - yb
            d[~(np.isfinite(yd) & np.isfinite(yb))] = np.nan
            # 船底这个特征高度上的差是平底宽度之差。平底是一段水平线，“这个高度上的半宽”取哪个点都行（图上的样条在平底上有不到一微米的起伏，
            # 取到的可能是平底中间的任一点），不能拿它当差。平底上的点按“高出船底不到 1 毫米”认（纵剖线、船底线各自读出来差零点几毫米）。
            w, flat0 = self._flat_of(b), self._flat_mask(low, zb, self.flat(x)[0])
            if flat0.any() and self.bl(x)[0] is not None:
                d[0] = 0.0                     # 这一站有平底边线（图上专门画的线）：画了的剖面在这里与它差几厘米，是量的办法带来的
            else:                              # （量的时候减的是图上注的那个圆弧伸出去的一截，这里的舭部未必是那个圆弧），不拿它改平底边线
                d[0] = (w if w is not None else 0.0) - (float(low[flat0, 0].max()) if flat0.any() else 0.0)
            self._resid[st] = (d, ztop)
        return self._resid[st]

    def _fusion(self, skip=()):
        """各特征高度上的差沿站号的插值函数（不过冲的曲线）；画的范围以外 0.1 个站内减到零。某个特征在哪个站没有数，那个站就不参与。
        画了的两个剖面隔得远（超过 2 个站距）时，中间没有画剖面，只信拼出来的剖面：差在两头各一个站距内减到零（假设）。
        返回 (各特征的插值函数, 各特征的“站号—差”数据)。"""
        key = tuple(sorted(skip))
        if key not in self._fuse:
            ss = [s for s in sorted(self.body) if s not in skip]
            if not ss:
                self._fuse[key] = None
            else:
                D = np.array([self._delta(s)[0] for s in ss])
                pad_lo, pad_hi = ss[0] - 1 >= self.S[0], ss[-1] + 1 <= self.S[-1]
                fs, cols = [], []
                for j in range(D.shape[1]):
                    ok = np.isfinite(D[:, j])
                    st_j = ([ss[0] - 1] if pad_lo else []) + [s for s, o in zip(ss, ok) if o] + ([ss[-1] + 1] if pad_hi else [])
                    v = ([0.0] if pad_lo else []) + list(D[ok, j]) + ([0.0] if pad_hi else [])
                    st_k, v_k = [], []
                    for k in range(len(st_j)):
                        if k > 0 and st_j[k] - st_j[k - 1] > 2.0 + 1e-9:
                            st_k += [st_j[k - 1] + 1.0, st_j[k] - 1.0]
                            v_k += [0.0, 0.0]
                        st_k.append(st_j[k])
                        v_k.append(v[k])
                    st_j, v = st_k, v_k
                    cols.append((np.array(st_j, float), np.array(v, float)))
                    fs.append(PchipInterpolator(cols[-1][0], cols[-1][1]) if len(st_j) >= 2 else None)
                self._fuse[key] = (fs, cols)
        return self._fuse[key]

    def section_gaps(self):
        """型值表的站号里拼不出剖面的：{站号: 原因}。拼不出是因为这一站取不到甲板边线的半宽或高度（图上没画到、型值表里也没有）。"""
        out = {}
        for st in self.S:
            x = float(st * self.spacing)
            if self.section_points(x) is None:
                yd, zd = self.deck(x)
                out[f"{st:g}"] = "、".join(w for w, bad in (("甲板边线的半宽", yd is None), ("甲板边线的高度", zd is None)) if bad) or "原因见备注"
        return out

    def section_points(self, x, skip=()):
        """最终用于建网的半剖面折线（含来源）。use_body 打开时：拼出的剖面在各特征高度上按“画了的剖面与它的差”修正，
        差沿站号不过冲地插值，画的范围以外 0.1 个站内减到零；折角线以上那段舷侧跟着上端点平移。
        skip：假装这几个剖面没画（检验剖面之间过渡得准不准）。"""
        sec = self.half_section(x, skip)
        if sec is None or not (self.opts.get("use_body") and self.body):
            return sec
        fz = self._fusion(skip)
        if fz is None:
            return sec
        st_raw = float(x / self.spacing)
        st = float(min(max(st_raw, self.S[0]), self.S[-1]))
        zk = self.knuckle_z(x)
        knuckle = [s for s in self.body if s not in skip and self._top_kind(s) == "knuckle"]
        zb = self.keel(x)
        ztop = zk if (knuckle and zk is not None and zb + 1e-6 < zk < sec[-1][1] - 1e-4) else sec[-1][1]     # 截到折角线（画了停在折角线上的剖面、而且这里的剖面够得到折角线），否则截到甲板边线
        _, _, zs = self._feats(x, ztop, skip)
        d = np.array([float(f(st)) if f is not None else np.nan for f in fz[0]])
        drawn = sorted(s for s in self.body if s not in skip)
        outside = max(drawn[0] - st_raw, st_raw - drawn[-1], 0.0)
        if outside:                                              # 画的范围以外（首柱头那一段）：差在 0.1 个站内减到零
            d = d * max(0.0, 1.0 - outside / 0.1)
        if float(np.nanmax(np.abs(d))) <= 1e-3 and abs(ztop - sec[-1][1]) <= 1e-3:
            return sec
        d = np.where(np.isfinite(d), d, 0.0)
        poly = np.array([[p[0], p[1]] for p in sec], float)
        cut = split_at_z(poly, ztop)
        low = cut[1] if cut else poly
        flat = self._flat_mask(low, zb, self.flat(x, skip)[0])     # 平底上的点：高度一律取船底
        low = low.copy()
        low[flat, 1] = zb
        # 融合后的剖面 = “半宽随高度变化”的曲线：过平底边线、各特征高度（拼的剖面在这处的半宽 + 差）、上端点，
        # 拼的剖面自己的折点（水线点、舭部圆弧点……）也留着，高度不变、半宽加上那个高度上的差
        inner = (zs > zb + 1e-6) & (zs < ztop - 1e-6)
        keep = np.concatenate([[True], np.diff(zs[inner]) > 1e-9]) if inner.any() else np.ones(0, bool)   # 特征高度重复的只留一个
        zn = list(zs[inner][keep]) + [float(ztop)]
        yn = list((_y_at(low, zs[inner]) + d[inner])[keep]) + [float(low[-1, 0]) + d[-1]]
        dd = PchipInterpolator(zs[inner][keep], d[inner][keep]) if keep.sum() >= 2 else None
        for y_, z_ in low[~flat]:
            if zn[0] + 1e-6 < z_ < ztop - 1e-6:
                zn.append(float(z_)); yn.append(float(y_) + (float(dd(z_)) if dd is not None else 0.0))
        if flat.any():
            zn.insert(0, zb); yn.insert(0, float(low[flat, 0].max()) + d[0])
        elif zb < ztop - 1e-6:
            zn.insert(0, zb); yn.insert(0, float(_y_at(low, [zb])[0]) + d[0])
        zn, yn = np.array(zn, float), np.array(yn, float)
        o = np.argsort(zn, kind="stable"); zn, yn = zn[o], yn[o]
        keep = np.concatenate([[True], np.diff(zn) > 1e-6]); zn, yn = zn[keep], yn[keep]
        yn = np.maximum.accumulate(yn)
        zq = np.linspace(zn[0], ztop, 1500)                    # 先按高度取密，再按围长等分取 400 个点：各条水线、甲板边线上的节点都留在这条曲线上
        yq = PchipInterpolator(zn, yn)(zq) if len(zn) >= 3 else np.interp(zq, zn, yn)
        new = by_girth(np.column_stack([yq, zq]), np.linspace(0.0, 1.0, 400))
        if flat.any():
            new = np.vstack([low[flat], new[1:]])
        if cut:
            up = cut[2][1:].copy()
            up[:, 0] += d[-1]                                     # 折角线以上那段舷侧跟着上端点左右平移
            up[:, 1] += ztop - cut[0][1]                          # ……和上下平移
            new = np.vstack([new, up])
        new = _dedupe(new)
        out = [(float(y), float(z), "横剖线图里画的剖面（修正拼出的剖面）") for y, z in new]
        out[0] = (out[0][0], out[0][1], sec[0][2])
        out[-1] = (out[-1][0], out[-1][1], sec[-1][2])
        return out

    # ---- 给报告用的摘要 ----
    def report(self):
        lp = self.lp
        _how = {h: m.get("how") for h, m in lp.matches.items()}
        return dict(
            版本开关=self.opts,
            坐标架=lp.frame, 站线格=dict(零号站x=lp.lattice.x0, 每站图纸单位=lp.lattice.d, 站号=list(self.S), 站距米=self.spacing),
            每米图纸单位=self.k, 型值表数字每米=lp.s_t / self.k,
            认出身份的线=[dict(视图=v, 身份=r, 参数=p, 句柄=f.handle, 起止米=[round(f.lo, 3), round(f.hi, 3)], 怎么认的=_how.get(f.handle) or "整条线对型值表那一列")
                         for (v, r, p), ps in sorted(self.R.items(), key=str) for f in ps.fns],
            画的剖面={f"{s:g}": dict(句柄=b["handle"], 高度范围米=[b["zmin"], b["zmax"]], 最大半宽米=b["ymax"], 与型值表行的平均相对残差=b["resid"]) for s, b in sorted(self.body.items())},
            分不清站号的剖面=sorted({tuple(g) for b in (lp.body or {}).values() for g in b.get("分不开的站号", [])}),
            舭部半径=dict(米=self.bilge_r, 依据=self.bilge_src),
            折角线=[dict(句柄=f.handle, 起止米=[round(f.lo, 3), round(f.hi, 3)], 中点米=[round((f.lo + f.hi) / 2, 4), round(f((f.lo + f.hi) / 2), 4)]) for f in self.knuckle],
            梁拱=dict(米=self.camber, 依据=("纵剖面图里的甲板中线" if self.deck_center else "假设（图上只有最大梁拱一个数）"),
                   分布=(self.camber_kind if self.deck_center else self.opts.get("camber", "const"))),
            图上文字={n: dict(数值=v, 单位=un) for n, (v, un) in self.pairs.items()}, 排水量吨=self.disp, 吃水米=self.drafts,
            另外定身份的线=self.extra_log, 船尾外飘=self.stern,
            范围米=dict(船尾端=self.x_aft, 最前端=self.x_tip, 首垂线=max(self.S) * self.spacing),
            备注=self.notes + (["有的地方水线的半宽比甲板边线宽出来很少：按甲板边线截齐了。"] if self._wl_clipped else []) + lp.notes)


# ---------------- 剖面处理 ----------------

def corners(P, min_turn_deg=20.0):
    """剖面折线上的折角 [(y, z)]。折点前后常常各有几个挨得很近的点，所以不看相邻两点的方向，而看每个点前后各隔一段弧长
    （剖面包络盒边长的 2%）的两个方向：转过的角大于 min_turn_deg 的地方是一个折角，连着的一段里取转得最大的那个点。圆弧上转角很小，不算。"""
    P = np.asarray(P, float)
    if len(P) < 3:
        return []
    s_ = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(P, axis=0).T))])
    L0 = 0.02 * max(float(np.ptp(P[:, 0])), float(np.ptp(P[:, 1])), 1e-9)
    if s_[-1] < 3 * L0:
        return []
    turn = np.zeros(len(P))
    for i in range(1, len(P) - 1):
        j = max(int(np.searchsorted(s_, s_[i] - L0, side="right")) - 1, 0)
        k = min(int(np.searchsorted(s_, s_[i] + L0, side="left")), len(P) - 1)
        a, b = P[i] - P[j], P[k] - P[i]
        turn[i] = math.degrees(math.acos(np.clip(float(a @ b) / max(float(np.hypot(*a) * np.hypot(*b)), 1e-12), -1.0, 1.0)))
    out, i = [], 1
    while i < len(P) - 1:                                   # 连着超过门槛的一段取转角最大的点
        if turn[i] > min_turn_deg:
            k = i
            while k + 1 < len(P) - 1 and turn[k + 1] > min_turn_deg:
                k += 1
            m = i + int(np.argmax(turn[i:k + 1]))
            out.append((float(P[m, 0]), float(P[m, 1])))
            i = k + 1
        else:
            i += 1
    return out


def densify(sec, n=400):
    """剖面折线按围长等间隔加密（段内仍是直线），再顺成曲线时折角处就不会鼓出去。"""
    return by_girth(np.array([[p[0], p[1]] for p in sec], float), np.linspace(0.0, 1.0, n))


def _dedupe(P):
    """去掉紧挨着的重复点（距离不到 1e-9 米），否则按围长取样时自变量不单调。"""
    if len(P) < 2:
        return P
    return P[np.concatenate([[True], np.hypot(*np.diff(P, axis=0).T) > 1e-9])]


def resample(P, n):
    """把剖面折线顺成曲线再等分取样：每个点都经过，点与点之间用不过冲的三次曲线连接。"""
    P = _dedupe(np.array([[p[0], p[1]] for p in P], float))
    u = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(P, axis=0).T))])
    q = np.linspace(0, u[-1], n)
    if len(P) < 3:
        return np.column_stack([np.interp(q, u, P[:, 0]), np.interp(q, u, P[:, 1])])
    return np.column_stack([PchipInterpolator(u, P[:, 0])(q), PchipInterpolator(u, P[:, 1])(q)])


def by_girth(P, t):
    """把剖面折线 P（自船底点到甲板边线）按“走过的围长占全长的比例” t 取点。整个剖面缩成一个点（尖首的顶点）时就都是这个点。"""
    P = _dedupe(np.asarray(P, float))
    u = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(P, axis=0).T))])
    if u[-1] <= 0.0:
        return np.repeat(P[:1], len(t), axis=0)
    return np.column_stack([np.interp(t, u / u[-1], P[:, 0]), np.interp(t, u / u[-1], P[:, 1])])


T = np.linspace(0.0, 1.0, NT)


def _y_at(P, z):
    """剖面折线 P（自船中线向外）在高度 z 处的半宽（取这个高度上最靠外的点）；折线到不了这个高度返回 nan。"""
    zz = np.maximum.accumulate(np.asarray(P)[:, 1])
    out = np.full(len(z), np.nan)
    for i, q in enumerate(np.asarray(z, float)):
        if q < zz[0] - 1e-9 or q > zz[-1] + 1e-9:
            continue
        j = int(np.searchsorted(zz, q + 1e-9, side="right")) - 1
        if j < 0:
            out[i] = P[0, 0]
        elif zz[j] >= q - 1e-9 or j >= len(zz) - 1:
            out[i] = P[j, 0]
        else:
            out[i] = P[j, 0] + (q - zz[j]) / (zz[j + 1] - zz[j]) * (P[j + 1, 0] - P[j, 0])
    return out


def split_at_z(P, zc):
    """折线 P（自下而上、高度不减小）在高度 zc 处切开：返回 (切点, 以下的部分, 以上的部分)；整个折线都不到 zc 时返回 None。"""
    z = P[:, 1]
    if z[-1] < zc:
        return None
    if z[0] > zc + 1e-9:
        return None
    i = int(np.argmax(z >= zc - 1e-9))
    if z[i] <= zc + 1e-9:                                   # 正好有折点在这个高度：取这个高度上最靠外的那个点
        k = np.nonzero(z[i:] > zc + 1e-9)[0]
        j = i + int(k[0]) - 1 if len(k) else len(z) - 1
        return P[j].copy(), P[:j + 1], P[j:]
    t = (zc - z[i - 1]) / (z[i] - z[i - 1])
    q = P[i - 1] + t * (P[i] - P[i - 1])
    return q, np.vstack([P[:i], q]), np.vstack([q, P[i:]])


def camber_of(M, y, yd, x=None):
    """甲板面在 (x, y) 处比甲板边线高多少（抛物线，中线处高 camber_rise(x)）。
    图上画了甲板中线时，中线处的拱高沿船长取自那条线；没画时按开关：camber="law" 梁拱曲线全船同一条（剖面越窄拱高越小），"const" 每个剖面的梁拱一样大。"""
    if M.camber is None:
        return 0.0
    if M.deck_center and x is not None:
        return M.camber_rise(x) * (1 - (y / yd) ** 2) if yd > 1e-9 else 0.0
    if M.opts.get("camber", "const") == "law":
        b = M.breadth / 2 if M.breadth else M.bmax
        return M.camber * (yd ** 2 - y ** 2) / b ** 2
    return M.camber * (1 - (y / yd) ** 2)


def ring_of(x, half, M, ND=11):
    """一圈：左舷甲板边线 → 左舷向下 → 船中线 → 右舷向上 → 右舷甲板边线 → 甲板 → 回到左舷。half 是右舷半剖面（船中线 → 甲板边线）。"""
    yd, zd = half[-1]
    deck_y = np.linspace(yd, -yd, ND)[1:-1]
    deck = np.column_stack([deck_y, zd + np.array([camber_of(M, abs(y), yd, x) for y in deck_y])])
    port = np.column_stack([-half[::-1, 0], half[::-1, 1]])[:-1]
    ring = np.vstack([port, half, deck])
    return np.column_stack([np.full(len(ring), x), ring])


def stern_parts(M, N, dx):
    """船尾上部外飘：0 号站分界线以上的部分，向船尾伸到端线。两端的剖面（0 号站、端线）按围长一一对应，中间直着连过去。
    端线上的剖面：0 号站剖面在高度上整体按“船底处抬到端线高度、甲板边线处抬到端线处的甲板高度”平移，半宽按两条甲板边线半宽之比缩放；
    分界线以下的船底是一块斜平面（从 0 号站的分界线抬到端线的船底）。"""
    st = M.stern
    sec0 = M.section_points(0.0)
    dense = resample(densify(sec0) if M.opts.get("dense") else sec0, 20 * N)
    cut = split_at_z(dense, st["zc0"])
    if cut is None:
        M.notes.append("0 号站的剖面到不了船尾分界线的高度：没有做船尾外飘。")
        return None
    q, low, high = cut
    u = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(dense, axis=0).T))])
    g_low = np.sum(np.hypot(*np.diff(low, axis=0).T))
    n1 = int(np.clip(round((N - 1) * g_low / u[-1]) + 1, N // 3, 2 * N // 3))     # 外飘那一圈在分界线以上不能只剩两三个点
    n2 = N - n1 + 1
    t1, t2 = np.linspace(0, 1, n1), np.linspace(0, 1, n2)
    below = by_girth(low, t1)
    above = by_girth(high, t2)
    rho = st["ydT"] / above[-1, 0]
    end = np.column_stack([above[:, 0] * rho, above[:, 1] + (1 - t2) * (st["zcT"] - st["zc0"]) + t2 * (st["zdT"] - above[-1, 1])])
    yc = below[-1, 0]
    n = int(math.ceil(abs(st["x_aft"]) / dx))
    over = []
    for s in np.linspace(1.0, 0.0, n + 1):
        seg = np.column_stack([np.linspace(0.0, yc * (1 + s * (rho - 1)), n1), np.full(n1, st["zc0"] + s * (st["zcT"] - st["zc0"]))])
        half = np.vstack([seg, ((1 - s) * above + s * end)[1:]])
        over.append((float(s * st["x_aft"]), half))
    return dict(below=below, above=above, end=end, over=over, n1=n1, n2=n2, rho=rho)


def fair_rings(rings, x_lo, x_hi, tol):
    """纵向光顺：把每一圈看成一行，对“同一位置上的点沿船长连成的纵向线”做局部平滑——里圈的每个点换成
    “前一圈 1/4、自己 1/2、后一圈 1/4”；反复做。任何一点离光顺前的位置都不许超过 tol（米），超了就按在 tol 上。
    做到一遍下来每个点挪不到 0.01 毫米为止（最多 3000 遍）。只动 x_lo…x_hi 之间的圈，两端的圈不动。
    返回做了几遍、离光顺前多远、有多少点顶在限上。"""
    idx = [i for i, r in enumerate(rings) if x_lo - 1e-9 <= r[0, 0] <= x_hi + 1e-9]
    P0 = np.array([rings[i][:, 1:] for i in idx])
    P, passes = P0.copy(), 0
    for _ in range(3000):
        Q = P.copy()
        Q[1:-1] = 0.25 * P[:-2] + 0.5 * P[1:-1] + 0.25 * P[2:]
        Q = np.clip(Q, P0 - tol, P0 + tol)
        moved = float(np.abs(Q - P).max())
        P, passes = Q, passes + 1
        if moved < 1e-5:
            break
    far = np.abs(P - P0).max(axis=2)
    for k, i in enumerate(idx):
        rings[i][:, 1:] = P[k]
    return dict(遍数=passes, 容差毫米=round(tol * 1000, 1), 离光顺前最远毫米=round(float(far.max() * 1000), 2),
                顶在限上的点占比=round(float(np.mean(far > tol - 1e-6)), 4), 平均毫米=round(float(far.mean() * 1000), 2))


def _turn(o, a, b):
    """(a - o) × (b - o) 在 (y, z) 平面上的值：正数是左转。三个参数可以是同形状的数组。"""
    return (a[..., 0] - o[..., 0]) * (b[..., 1] - o[..., 1]) - (a[..., 1] - o[..., 1]) * (b[..., 0] - o[..., 0])


def cap_tris(P):
    """端盖：把一圈剖面（(y, z) 平面上的简单多边形，顶点按顺序给）剖成三角形，顶点是 P 的下标，不添新顶点。
    每个三角形在 (y, z) 平面上都是逆时针，也就是法线朝 +x。用约束德劳内三角剖分（shapely）：有凹点的圈（例如首柱头那一圈：
    中线高、往两边低、再竖到甲板边线）和“两条近乎平行的点链围成的窄条”都能剖。以前不管圈的形状一律从“顶点平均位置”扇出去，
    那个位置落在圈外面时端盖自己穿过自己；改成先到先切的耳切法，又会在窄条上留下一串零面积的细三角形。"""
    P = np.asarray(P, float)
    key = [(float(p[0]), float(p[1])) for p in P]
    if len(P) < 3 or len(set(key)) != len(P):
        raise ValueError("cap_triangulation_failed: 这一圈不足 3 个点，或者有重合的点")
    poly = Polygon(P)
    if not poly.is_simple or poly.area <= 0:
        raise ValueError("cap_triangulation_failed: 这一圈不是简单多边形")
    where = {k: i for i, k in enumerate(key)}
    out = []
    for t in constrained_delaunay_triangles(poly).geoms:
        i = tuple(where[p] for p in t.exterior.coords[:3])                              # 剖分不改顶点坐标，按坐标找回下标
        out.append(i if _turn(P[i[0]], P[i[1]], P[i[2]]) > 0 else (i[0], i[2], i[1]))
    if len(out) != len(P) - 2 or sorted({i for t in out for i in t}) != list(range(len(P))) \
            or abs(sum(_turn(P[t[0]], P[t[1]], P[t[2]]) for t in out) / 2 - poly.area) > 1e-9 * max(1.0, poly.area):
        raise ValueError("cap_triangulation_failed: 剖分结果对不上这一圈（三角形的个数、用到的顶点或面积和）")
    return out


def build(M, dx=0.1, N=None, ND=11, skip=()):
    """搭网格：0 号站到最前端，每 dx 米一圈，站号处必有一圈；stern 打开时再向船尾伸到端线；fair_mm 打开时再做纵向光顺。
    两端的端盖按圈的形状剖成三角形（cap_tris）。skip：假装这几个站号的剖面没画（检验画了的剖面之间过渡得准不准）。"""
    N = N or int(M.opts.get("ring_n", 48))
    stations = M.S * M.spacing
    grid = np.arange(0.0, M.x_tip, dx)
    grid = grid[(np.min(np.abs(grid[:, None] - stations[None, :]), axis=1) > 0.03) & (np.abs(grid - M.x_tip) > 0.03)]   # 离站号、离最前端太近的等距圈不要
    xs = np.unique(np.concatenate([grid, [M.x_tip], stations]))
    xs = xs[np.concatenate([[True], np.diff(xs) > 1e-6])]      # 最前端与某个等距圈只差小数点后十几位时只留一个（否则两面一模一样的圈之间是一圈零面积的三角形）
    secs = [M.section_points(float(x), skip=skip) for x in xs]
    halves = [resample(densify(s) if M.opts.get("dense") else s, N) for s in secs]
    rings = [ring_of(float(x), h, M, ND) for x, h in zip(xs, halves)]
    cut = None
    sp = stern_parts(M, N, dx) if (M.opts.get("stern") and M.stern and not skip) else None
    if sp:
        n1 = sp["n1"]
        rings[0] = ring_of(0.0, np.vstack([sp["below"], sp["above"][1:]]), M, ND)
        pre = [ring_of(x, h, M, ND) for x, h in sp["over"]]
        rings = pre + rings
        xs = np.concatenate([[x for x, h in sp["over"]], xs])
        halves = [h for x, h in sp["over"]] + [sp["over"][-1][1]] + [np.vstack([sp["below"], sp["above"][1:]])] + halves[1:]
        cut = len(pre) - 1
        cut_range = (N - n1, N + n1 - 2)
    fair = fair_rings(rings, 1e-6, stations[-1], M.opts["fair_mm"] / 1000.0) if M.opts.get("fair_mm") else None      # 0 号站那一圈不动
    # 最前端的一圈可能是退化的：尖首的顶点缩成一个点（用顶点收口），或者首柱是一条竖线、左右两舷重合（截到最后一个还是多边形的圈）
    scale = max(1.0, abs(float(M.x_tip)))
    apex, dropped = False, []
    while len(rings) > 3:
        r = rings[-1][:, 1:]
        if max(float(np.ptp(r[:, 0])), float(np.ptp(r[:, 1]))) < 1e-6 * scale:
            apex = True
            break
        # 圈上有两个点几乎重合也不行（端盖里会有零面积的三角形）：这一圈不要
        if Polygon(r).is_simple and Polygon(r).area > 0 and float(np.min(np.hypot(*(r - np.roll(r, 1, axis=0)).T))) > 1e-9 * scale:
            break
        dropped.append(float(rings[-1][0, 0]))
        rings.pop()
    body = rings[:-1] if apex else rings                                 # 顶点收口时，缩成一点的那一圈不进网格，只留它的点当顶点
    Mm = len(rings[0])
    V = np.vstack(body + [rings[-1][:1]] if apex else body)
    tip = len(V) - 1                                                     # 顶点收口时顶点的下标；否则是最后一圈的起点下标
    F = []
    for i in range(len(rings) - 2 if apex else len(rings) - 1):
        for j in range(Mm):
            if cut is not None and i == cut and not (cut_range[0] <= j < cut_range[1]):
                continue
            a0, b0 = i * Mm + j, i * Mm + (j + 1) % Mm
            F += [[a0, a0 + Mm, b0 + Mm], [a0, b0 + Mm, b0]]
    if apex:
        last = (len(body) - 1) * Mm                                      # 最前面一个完整的圈 到 顶点
        for j in range(Mm):
            if np.hypot(*(body[-1][j, 1:] - body[-1][(j + 1) % Mm, 1:])) > 1e-12:
                F.append([last + j, tip, last + (j + 1) % Mm])
    F += [[a, b, c] for a, b, c in cap_tris(rings[0][:, 1:])]                        # 船尾端盖
    if not apex:
        off = (len(rings) - 1) * Mm
        F += [[c + off, b + off, a + off] for a, b, c in cap_tris(rings[-1][:, 1:])]  # 最前端端盖
    mesh = trimesh.Trimesh(V, np.array(F), process=False)
    if not mesh.is_winding_consistent:
        raise ValueError("mesh_winding_inconsistent: 端盖和侧面的面方向对不上")
    if cut is not None:
        mesh.merge_vertices()                               # 外飘一圈与 0 号站一圈在分界线以上是同一批点；分界线两端的点两圈共用
        mesh.update_faces(mesh.nondegenerate_faces(height=1e-9))      # 共用以后那一对圈两头各有一个三角形的两个顶点变成了同一个，去掉
        mesh.remove_unreferenced_vertices()
    if mesh.volume < 0:
        mesh.invert()
    used = sorted({p[2].split("（")[0] for s in secs if s for p in s})
    return dict(mesh=mesh, xs=list(map(float, xs)), secs=secs, halves=halves, rings=rings, used=used, stern=sp, fair=fair, N=N,
                apex=apex, dropped=dropped)
