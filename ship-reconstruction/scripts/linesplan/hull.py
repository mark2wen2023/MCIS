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
from .table import frame_fn

P_RADIUS = re.compile(r"^[Rr](\d+(?:\.\d+)?)$")
P_KNUCKLE = re.compile(r"折角|[Kk]nuckle")
P_DISP = re.compile(r"([A-Za-z])\s*级\s*[:：]?\s*Vk\s*=\s*(\d+(?:\.\d+)?)\s*[tT]")
P_DRAFT = re.compile(r"([A-Za-z])\s*级\s*[:：]?\s*d\s*=\s*(\d+(?:\.\d+)?)\s*m", re.I)
ROLE_NAME = {("plan", "wl"): "水线（半宽水线图）", ("plan", "bl"): "平底边线（半宽水线图）", ("plan", "deck_y"): "甲板边线半宽（半宽水线图）",
             ("prof", "bottom"): "船底线（纵剖面图）", ("prof", "buttock"): "纵剖线（纵剖面图）", ("prof", "deck_z"): "甲板边线高度（纵剖面图）"}
NT = 200                                                 # 比较两条剖面曲线时各取多少个点
T_KEEL = 5e-3                                            # 纵剖线读数高出船底不到这么多，当作还在船底上（样条刚离开船底时贴不住，差几毫米）
RHO_OK, RHO_OFF = 1.15, 1.6                              # 过第一个依据点并与平底相切的圆，半径是图上注的（或从画了的剖面量的）半径的多少倍以内算对得上、多少倍以上算对不上（见 Model._verdicts）
K_MIN, K_MAX = 0.0, 4.0                                   # 平底边线到上方第一个点之间的过渡曲线 (dy/a)^n = v·(1 + k(1 − v))，两个参数各在这范围里找（见 Model._shape_s、_verdicts、_fit_shape）
N_MIN, N_MAX = 1.2, 6.0                                   # n = 2、k = (b/a)²（a 不比 b 小）时就是过这个点并与平底相切的圆；k = 0 时是幂律 h = b·(dy/a)^n；k > 1 时见 Model._shape_v
SHAPE_LAM = 5e-4                                          # 找参数时，离“圆”每相对偏一个单位给偏差加这么多米（k 按圆自己的 k 算偏离；这一段短、画点少的时候参数定不下来，取靠近圆的）
KNOT_TOL = 1e-2                                           # 过渡曲线离图上别的依据点不到这么多就照曲线画；超过两倍就改成只画到最低的依据点、之上直线经过各依据点；中间加权（见 Model._two_ways）
COARSE_REL = 0.005         # 型值表的数取整到表里最大数的这个比例以上（例如分米整数）算取整很粗（回执里弱项 coarse_table 的判据）
EXP_LO = 0.01                                             # 量“离画的剖面多远”、找参数时，离船底这么近的一段不算（贴着平底的点读数差一点，折成斜率差很多）
LOW_H = 0.05                                               # 离船底不到这么高的依据点要核一下与船底线、平底边线对不对得上（见 Model._off_flat）
LOW_TOL = 0.02                                             # 比“最多能宽出多少”再多出这么多（米）才算对不上
LOW_SLOPE = 100.0                                           # 船底离开平底边线时最平的斜率（宽出多少 ÷ 高出多少）：实船的舭部不是圆弧，贴着平底的那一段抬得很缓（首柱头前不到 1 度）
LOW_EDGE = 0.12                                             # 平底边线自己的误差：贴着船底的纵剖线比平底边线宽出不到这么多（米）不算对不上（实船图上船尾有这样一段）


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
                xs_, vs_ = x, v
                if (role, param) in (m.get("clip") or {}):   # 只在某一站以前当作这个名字（见 lines._prune_names）
                    use = xs_ <= m["clip"][(role, param)] * (abs(lp.lattice.d) / self.k) + 1e-6   # 站号 → 米（self.spacing 要到下面才定）
                    if use.sum() < 2:
                        continue
                    xs_, vs_ = xs_[use], vs_[use]
                R[(m["view"], role, self._m(param) if role in ("wl", "buttock") else param)].append(Fn(xs_, vs_, h, ROLE_NAME.get((m["view"], role), role)))
        self.R = {k: Pieces(v) for k, v in R.items()}
        self._yb_of = defaultdict(set)                              # 每条线被认成的各条纵剖线的半宽（米）；几条线叠在一起时全靠它分
        for h, m in lp.matches.items():
            for role, param in (m.get("names") or [(m["role"], m["param"])]):
                if m["view"] == "prof" and role == "buttock":
                    self._yb_of[h].add(self._m(param))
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
        self.pair_raw = {}                                    # 各个项目在图上的写法（英文图上与回执里的中文名不同）
        # 和其余带单位的文字对不上、又和型值表的数对图上曲线的比例不符的那几处文字（弱项 labelled_dimension_outlier）：不让搭法用到它们
        # （印着的船宽、站距、型深在这里是有用的，例如梁拱怎么沿船宽分布）；没有这种文字时和原来一样
        bad = getattr(lp, "label_outliers", ())
        self.pairs = {n: (v, un) for n, v, un, _ in pair_labels([t for t in lp.fd.texts if t["handle"] not in bad] if bad else lp.fd.texts, raw=self.pair_raw)}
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
        self._bilge_fit, self._skip_now, self._ell_used, self._noise = {}, (), [], None   # 从画了的剖面量的各站舭部半径（没有标注和圆弧时才有）；按四分之一椭圆弧假设画了舭部的位置
        self._dropped, self._prism = [], set()             # 与船底线、平底边线对不上、没用的依据点 [(x 米, 哪条线)]；平底边线按“与相邻的站相同”取的站（见 flat）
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
        self._flat0_cache, self._skip_now = {}, ()         # 画的剖面上量的平底宽度（按留一法跳过的站分开存）；正在拼的剖面跳过了哪些站
        self._verdict_cache, self._trans_used = {}, []    # 各站对底部过渡做法的裁决（按留一法跳过的站分开存）；拼剖面时没按半径画的位置
        self._fit_cache = {}                               # 过渡曲线参数的拟合，按（站、平底边线、船底、上方第一个点）存：留一法重算裁决时输入没变的站不用重找
        self._wl_clipped = False

    def coarse_table(self):
        """型值表的数是不是取整得很粗（末一位超过表里最大数的 COARSE_REL，例如分米整数）。这种表里相邻水线、纵剖线的数分不开，
        紧靠船底的那条水线的半宽能偏出舭部圆弧几十毫米。"""
        if getattr(self, "_coarse", None) is None:
            nums = [abs(v[0]) for v in self.lp.ot.cells.values() if v[0] is not None]
            self._coarse = bool(nums) and self.lp.ot.resolution / max(nums) > COARSE_REL
        return self._coarse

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
        ② 横剖线图里画的圆弧；③ 从画出来的剖面靠近船底的一段量的（见 _bilge_from_body）。都没有就返回 None（按四分之一椭圆弧假设）。"""
        if not self.lp.body:
            self.bilge_evidence = []
            return None, "没有认出横剖线图"
        vals = defaultdict(list)
        ev = []                                                 # 每一处依据在哪个站、圆心在哪（平底宽度和船底高度）
        f = frame_fn(self.lp.frame)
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
        per = self._bilge_from_body()
        if per:
            self._bilge_fit = per                                   # 先记下各站量的：下面读 bilge_r，按的就是它
            r = self.bilge_r
            self.notes.append(f"图上没有舭部半径的标注、横剖线图里也没有画的圆弧：半径是从画了的剖面靠近船底的一段量的，{len(per)} 个站量得 "
                              f"{min(per.values()) * 1000:g}~{max(per.values()) * 1000:g} 毫米（全船按各站里偏大的一半的中位数算是 {r * 1000:g} 毫米）。"
                              "拼的时候各站的半径沿位置插值，再按各站放得下的半径收；画了的剖面与它对不上的位置按画了的剖面改（见 identification.json 的“底部过渡”）。")
            return float(r), f"从画了的剖面量的（{len(per)} 个站）"
        self.notes.append("图上没有找到舭部半径的依据（没有半径标注、没有圆弧，也没有量得出半径的画了的剖面）：舭部按四分之一椭圆弧假设。")
        return None, None

    @property
    def bilge_r(self):
        """全船的舭部半径（米）：图上注的、或横剖线图里画的圆弧给出的那一个；从画了的剖面量的（没有标注和圆弧时）是各站量的半径里偏大的一半的中位数
        （图上注的半径是平行中体的，首尾的舭部变瘦），留一法跳过的站不参与。没有依据是 None。"""
        per = self.__dict__.get("_bilge_fit")
        if not per:
            return self.__dict__.get("_bilge_r")
        vals = [v for st, v in per.items() if st not in self.__dict__.get("_skip_now", ())]
        return _upper_median(vals) if vals else None

    @bilge_r.setter
    def bilge_r(self, v):
        self._bilge_r = v
        if self.__dict__.get("_bilge_fit") and (v is None or abs(v - _upper_median(list(self._bilge_fit.values()))) > 1e-6):
            self._bilge_fit = {}                # 另外给定的半径，不是从各站量的那些里来的：以后就用给定的这个

    def _r_at(self, x):
        """x 处的舭部半径（米）：图上注的、或横剖线图里画的圆弧给出的就是全船那一个；从画了的剖面量的（见 _bilge_from_body）是各站量的半径沿位置线性插值，
        两头以外不变，留一法跳过的站不参与。没有依据返回 None。"""
        per = self._bilge_fit
        if not per:
            return self._bilge_r
        st = [(s_, v) for s_, v in sorted(per.items()) if s_ not in self._skip_now]
        if not st:
            return None
        if len(st) == 1:
            return float(st[0][1])
        return float(np.interp(x, [s_ * self.spacing for s_, _ in st], [v for _, v in st]))

    @staticmethod
    def _flat_edge_y(P):
        """剖面离开船底 1 毫米处的半宽（米）：圆弧在 1 毫米高度上已经伸出平底边线的那一点（见 _flat_of）。剖面不离开船底返回 None。"""
        P = np.asarray(P, float)
        z0 = P[0, 1]
        zz = np.maximum.accumulate(P[:, 1])
        tol = 1e-3
        k = int(np.argmax(zz > z0 + tol))
        if zz[k] <= z0 + tol:
            return None
        return float(P[k, 0] if zz[k] <= zz[k - 1] + 1e-12 else P[k - 1, 0] + (z0 + tol - zz[k - 1]) / (zz[k] - zz[k - 1]) * (P[k, 0] - P[k - 1, 0]))

    def _bilge_from_body(self):
        """图上没有舭部半径的标注、也没有画的圆弧时，从画了的剖面靠近船底的一段量半径，返回 {站号: 半径（米）}。
        舭部圆弧与平底相切、切点在平底边线上。平底边线取型值表的；船底抬离了基线的站型值表里没有（画斜线），就从剖面上量：剖面离开船底 1 毫米处的半宽
        减去圆弧在这 1 毫米高度上伸出去的那一截，与半径一起迭代着定（见 _flat_of）。
        剖面上已离开平底、已在平底边线以外的每个点，各给出一个过它、与平底相切的圆的半径（半宽差的平方加高度的平方，除以两倍高度）；圆弧上的点给的都是这一站的半径，
        圆弧以上（直的舷侧）给的偏大。取离船底四分之一到四分之三个半径高的点，半径的中位数当这一站的；范围先拿最低 10 厘米里的点粗估，再迭代。
        圆弧外面的点太少、量出来不到 2 厘米的站不算；剖面有抖动时从剖面上量不了平底边线，这样的站也不算。"""
        per = {}

        def measure(P, bl):
            h, a = P[:, 1] - P[0, 1], P[:, 0] - bl
            ok = (h > 1e-3) & (a > 1e-3)                 # 已离开平底、到了平底边线以外的点：圆弧上的点都在其中
            if ok.sum() < 6:
                return None
            h, a = h[ok], a[ok]
            r_i = (a ** 2 + h ** 2) / (2 * h)
            r = float(np.median(r_i[h <= 0.1])) if (h <= 0.1).sum() >= 3 else None
            for _ in range(4):
                if r is None:
                    return None
                band = (h >= 0.25 * r) & (h <= 0.75 * r)
                if band.sum() < 4:
                    return None
                r2 = float(np.median(r_i[band]))
                if abs(r2 - r) <= 1e-3:
                    return r2
                r = r2
            return None
        noisy = self.body_noise() >= 0.25e-3
        for st, b in self.body.items():
            P = np.asarray(b["P"], float)
            if len(P) < 8:
                continue
            bl = self.bl(st * self.spacing)[0]
            if bl is not None and bl > 1e-6:
                r = measure(P, bl)
            elif noisy:
                continue
            else:
                y1 = self._flat_edge_y(P)                 # 型值表里没有平底边线（船底抬离了基线的站）：平底边线也从剖面上量
                if y1 is None or y1 <= 1e-6:
                    continue
                bl, r = y1, None
                for _ in range(4):
                    r2 = measure(P, bl)
                    if r2 is None:
                        break
                    bl2 = y1 - math.sqrt(max(2 * r2 * 1e-3 - 1e-6, 0.0))
                    r, same = r2, abs(bl2 - bl) <= 1e-4
                    bl = bl2
                    if same:
                        break
            if r is not None and r > 0.02:
                per[float(st)] = r
        return per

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
        return self._keel_src(x)[0]

    def _keel_src(self, x):
        """船底线在 x 处的 (高度, 取自哪条线)；船底线没有画到这里时高度按首柱一带的线算、线是 None，哪里都没有是 (0, None)。"""
        bot = sorted(self.R.get(("prof", "bottom", None), EMPTY).fns, key=lambda f: f.hi - f.lo, reverse=True)
        f0 = next((f for f in bot if f.has(x, 1e-3)), None)
        c = [float(f0(x))] if f0 is not None else []
        c += [float(f(x)) for f in self._stem_chain() if f.has(x, 1e-3)]
        return (max(0.0, min(c)) if c else 0.0), f0

    def beyond(self, x):
        """x 是否在最后一个站号以外（首柱头那一段）。"""
        return x > self.S[-1] * self.spacing + 1e-9

    def buttock(self, yb, x):
        """纵剖线 y=yb 在 x 处的高度。图上画了的那一段用图上的值；两段之间平底还延伸到这个宽度的地方就是船底；
        画的范围以外没有这个点（例如首柱前面）。最后一个站号以外不抬高到船底线：首柱头端面上，各条纵剖线的端点比船中线上的首柱顶点低。"""
        ps = self.R.get(("prof", "buttock", yb))
        if ps is None:
            return None
        cov = [f for f in ps.fns if f.has(x, 1e-3)]
        if cov:
            zk, kf = self._keel_src(x)
            on = [v for f in cov if (v := float(f(x))) <= zk + T_KEEL]       # 还落在船底线上的
            up = sorted(v for f in cov if (v := float(f(x))) > zk + T_KEEL)  # 已经离开船底线的，自下而上
            cand = sorted({q for f in cov for q in self._yb_of.get(f.handle, ())} | {yb})
            if len(cand) > 1:
                # 几条线在这里叠在一起，又被认成同一组纵剖线（型值表里这几列的数相同，分不出哪条是哪条；与它们重合的船底线也带着这组身份）。
                # 还落在船底线上的是比这里平底窄的那几条；离开船底线的，越高的越宽。
                i = cand.index(yb)
                f0, ss0 = self._flat0()
                st = x / self.spacing
                w = float(f0(st)) if f0 is not None and ss0[0] - 1e-9 <= st <= ss0[-1] + 1e-9 else None
                if w is not None and w > 1e-6:
                    # 横剖面图里画的剖面量得出这里平底的半宽：平底以内的纵剖线就是船底；平底以外的，离开船底线的自下而上依次是它们（画到这里的才有）。
                    # 不数叠在一起的线有几条：折线画的图上会有一条因为折线误差并进不了同一身份，数出来的次序就错了。
                    if yb <= w + 1e-6:
                        v = zk
                    else:
                        k = [q for q in cand if q > w + 1e-6].index(yb)
                        if k >= len(up):
                            return None                  # 比它窄的纵剖线已经离开船底线，它却还没有：这里的剖面比它窄，没有这个点
                        v = up[k]
                else:
                    # 量不出平底的半宽时按次序数：船底线也在这一叠里时，落在船底上的多出一条
                    n_on = max(len(on) - (1 if kf is not None and any(f.handle == kf.handle for f in cov) else 0), 0)   # 同一条图线在这里是另建的 Fn，按句柄比
                    if i < n_on:
                        v = min(on)
                    elif i - n_on < len(up):
                        v = up[i - n_on]
                    else:
                        return None                      # 比它窄的纵剖线已经离开船底线，它却还叠在船底上：这里的剖面比它窄，没有这个点
            else:
                v = min(on) if on else min(up)
            return v if self.beyond(x) else max(v, zk)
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
        圆弧半径先用这一站自己的依据（横剖线图里这一站旁画的圆弧或半径标注），没有就用给定的 r，再没有用全船的那个；量不出来返回 None。剖面上有抖动（0.25 毫米以上）时不逐点量，见 _flat_of_noisy。"""
        P = np.asarray(b["P"], float)
        z0, tol = P[0, 1], 1e-3
        y = self._flat_edge_y(P)
        if y is None:
            return None
        r = self._r_at(b["station"] * self.spacing) if r is None else r
        for e in self.bilge_evidence:
            if abs(e["station"] - b["station"]) < 0.3 and abs(e["z0"] - z0) < 0.02 and abs(e["bl"] - y) < 0.05:
                r = e["r"]
                break
        if r:
            y -= math.sqrt(max(2 * r * tol - tol * tol, 0.0))
        noise = self.body_noise()
        if noise < 0.25 * tol:
            return max(y, 0.0)                   # 剖面上没有抖动：逐点量的结果就是它
        w = self._flat_of_noisy(P, r, noise)
        return max(y, 0.0) if w is None else w

    def body_noise(self):
        """横剖线图里画的剖面上的抖动（米）：各站剖面靠船底的那一段（前 40 个点）离“不下降的最近折线”的稳健散布，取各站的中值。
        没有抖动的剖面从船底往外高度不下降，这个数是 0；扫描、手描的图上剖面一高一低，这个数就是抖动的大小（比均方根小一些，七成到九成）。"""
        if self._noise is None:
            vals = []
            for b in self.body.values():
                z = np.asarray(b["P"], float)[:40, 1]
                if len(z) >= 6:
                    e = z - _isotonic(z)
                    vals.append(1.4826 * float(np.median(np.abs(e - np.median(e)))))
            self._noise = float(np.median(vals)) if vals else 0.0
        return self._noise

    def _flat_of_noisy(self, P, r, noise):
        """有抖动的剖面上量的平底宽度（米）。一个点偏高就会被当成“离开了船底”，逐点量能差出几米，所以：
        平底的高度取靠中线那一段的中值；剖面最后一次落回平底（高出不到 2 倍抖动）以后才算离开平底——离开平底往上高度不再下降，落回来了就是平底上的抖动；
        再往上（最多到 12 倍抖动、或半径的百分之二）的点按“圆弧：半宽随高出高度的平方根走”归成一条直线（半宽 = 平底宽度 + c·√h），
        截距就是平底宽度，半径由这条线自己定；这一带里点不够 3 个（点稀的图）才在离开平底的两点之间插值（高出 4 倍抖动处），
        再按给定的半径减去圆弧伸出去的那一截。做不出来返回 None。"""
        tol = 1e-3
        lv = self._flat_line(P, noise, tol)
        h = max(tol, 4.0 * noise)
        z, Y = P[:, 1], P[:, 0]
        top = max(6.0 * h, 0.05 * r if r else 0.0)
        q = -1
        for _ in range(2):
            reach = np.flatnonzero(z >= lv + top)
            back = np.flatnonzero(z[:int(reach[0]) if reach.size else len(z)] <= lv + 0.5 * h)
            if not back.size:
                return None
            q = int(back[-1])
            same = z[:q + 1]
            same = same[np.abs(same - lv) <= max(3.0 * noise, 1.5 * tol)]      # 平底上的点：重新定平底的高度
            if len(same) < 3:
                break
            lv = float(np.median(same))
        m = np.flatnonzero((np.arange(len(z)) > q) & (z >= lv + 0.5 * h) & (z <= lv + top))
        if len(m) >= 3:
            w, yy, W = np.sqrt(z[m] - lv), Y[m], z[m] - lv         # 权重取高度：刚离开平底的点，开方以后受抖动的影响大
            hi = W >= 0.5 * top
            c = _slope(w[hi], yy[hi], W[hi]) if hi.sum() >= 3 else (math.sqrt(2.0 * r) if r else _slope(w, yy, W))
            if c:
                v = yy - c * w                                      # 每个点各自说的平底宽度；取加权中值，平底上被抖高的点说小了，压不过圆弧上的点
                a = _wmedian(v, W)
                keep = v >= a - 2.5 * max(tol, 1.4826 * float(np.median(np.abs(v - a))))
                if not keep.all() and keep.sum() >= 3:
                    a = _wmedian(v[keep], W[keep])
                return max(a, 0.0)
        if q + 1 >= len(z) or z[q + 1] <= z[q]:
            return None
        y = float(Y[q] + (lv + h - z[q]) / (z[q + 1] - z[q]) * (Y[q + 1] - Y[q]))
        if r:
            y -= math.sqrt(max(2 * r * h - h * h, 0.0))
        return max(y, 0.0)

    @staticmethod
    def _flat_line(P, noise, tol):
        """剖面靠中线那一段当一条平线看：高度（中值）。从船底点起，把与这条平线差不到 max(3 倍抖动, 1.5 毫米) 的连续的点都算进来，
        算进来以后重量高度，量完再往外找，直到找不动。"""
        z = P[:, 1]
        n = len(z)
        j = min(4, n)
        band_ = max(3.0 * noise, 1.5 * tol)
        while True:
            lv = float(np.median(z[:j]))
            j2 = j
            while j2 < n and abs(z[j2] - lv) <= band_:
                j2 += 1
            if j2 == j:
                return lv
            j = j2

    def _flat0(self):
        """横剖面图里画的剖面上量的平底宽度沿站号的折线 (Fn, 依据站号)。不靠纵剖线的读数：几条纵剖线叠在一起、要分谁落在船底上谁已离开时用它
        （见 buttock）。只按 _flat_of 量一次，不按这一站放得下的半径重量（那一步要用纵剖线的读数）。量不出两个站返回 (None, [])。"""
        key = self._skip_now
        if key not in self._flat0_cache:
            pts = {float(st): w for st, b in self.body.items() if st not in key and (w := self._flat_of(b)) is not None and w > 1e-6}
            ss = sorted(pts)
            self._flat0_cache[key] = (Fn(ss, [pts[q] for q in ss], "", "画的剖面上量的平底宽度"), ss) if len(ss) >= 2 else (None, [])
        return self._flat0_cache[key]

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
        甲板边线在首柱头收到中线的（尖首）按甲板边线半宽的比例收窄（这一段各剖面的形状相近），
        画到这里的纵剖线给出范围：落在船底线上的纵剖线以内一定还是平底，已经离开船底线的纵剖线以外已经不是平底；
        再宽不能超过这里甲板边线半宽的九成。两头这些都是假设。
        型值表里平底边线的格空着没补上的站（“留空＝同上”，图上没有线可核）：这一站的各条水线、甲板边线读数与相邻的有平底边线的站相同、船底在基线上，
        就按剖面相同处理，平底边线取那一站的（假设，回执的 assumptions 里有）。
        一种依据都没有返回 (None, None)。"""
        key = tuple(sorted(skip))
        if key not in self._flat_cache:
            pts = {}
            for st, b in self.body.items():
                if st in skip:
                    continue
                xs_ = st * self.spacing
                w = self._flat_of(b)
                r0 = self._r_at(xs_) if w is not None else None   # 量的那一下该减多少与这一站的舭部半径有关：先按这里的半径量，再按这一站放得下的半径重量一次
                if r0:
                    r_ = self._arc_radius(w, r0, xs_, self.keel(xs_))
                    if r_ is not None and r_ > 1e-6:
                        w = self._flat_of(b, r_)
                if w is not None:
                    pts[float(st)] = (w, "横剖面图里画的剖面的平底宽度")
            for st in self.S:
                v = self.bl(st * self.spacing)[0]
                if v is not None and v > 1e-6:
                    pts[float(st)] = (float(v), "平底边线（图上的线；没有线的地方用型值表）")
            tol = max(1e-3, 0.6 * self.lp.ot.resolution * self._u)       # 表里的数取整到这么大（米）以内，算相同

            def same_section(st, st0):
                for z in self.wls:
                    a, b = self.wl(z, st * self.spacing), self.wl(z, st0 * self.spacing)
                    if (a is None) != (b is None) or (a is not None and abs(a - b) > tol):
                        return False
                da, db = self.deck(st * self.spacing), self.deck(st0 * self.spacing)
                return all(v is not None for v in da + db) and abs(da[0] - db[0]) <= tol and abs(da[1] - db[1]) <= tol
            cells = self.lp.ot.cells
            for order in (sorted(self.S), sorted(self.S, reverse=True)):
                last = None
                for st in order:
                    if float(st) in pts:
                        last = float(st)
                        continue
                    c = cells.get((float(st), "bl", None))
                    if last is not None and c is not None and c[0] is None and not (c[1] or "").strip() and self.keel(st * self.spacing) <= 1e-9 and same_section(st, last):
                        pts[float(st)] = (pts[last][0], f"平底边线与 {last:g} 号站的相同（这一站的各条水线、甲板边线读数与它相同，船底在基线上；型值表里平底边线的格空着没补上）——假设")
                        self._prism.add(float(st))
                        last = float(st)
            if self._prism and not any("平底边线的格空着没补上" in n for n in self.notes):
                self.notes.append(f"{len(self._prism)} 个站（{'、'.join(f'{v:g}' for v in sorted(self._prism))}）型值表里平底边线的格空着没补上：这些站的各条水线、甲板边线读数与相邻的"
                                  "有平底边线的站相同、船底在基线上，按剖面相同处理，平底边线取那一站的（假设）。")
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
        yd_e, yd_t, yd_ = self.deck(x_e)[0], self.deck(self.x_tip)[0], self.deck(x)[0]
        if yd_e is not None and yd_e > 1e-6 and yd_t is not None and yd_t <= 0.02 * yd_e and yd_ is not None and yd_ > 1e-9:
            w2 = f(ss[-1]) * yd_ / yd_e                      # 尖首：甲板边线在首柱头收到中线，平底宽度跟着甲板边线半宽的比例收
            if w2 > w:
                w, how = w2, f"{ss[-1]:g} 号站的平底宽度向首柱头按甲板边线半宽的比例收窄（假设：这一段各剖面的形状相近）"
        on = [yb for yb in self.buttocks if (v := self.buttock(yb, x)) is not None and abs(v - zk) <= T_KEEL]
        if on and max(on) > w:
            w, how = max(on), f"{ss[-1]:g} 号站的平底宽度向首柱头收窄，至少到还落在船底线上的 {max(on) * 1000:.4g} 毫米纵剖线（假设）"
        off = [yb for yb in self.buttocks if (v := self.buttock(yb, x)) is not None and v > zk + T_KEEL]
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
            if y is None or zz is None or zz <= z0 + 1e-6 or self._bad(y, zz, x, bl, z0):
                continue                                   # 与船底线、平底边线对不上的点不当圆外的第一个点（见 _half_section）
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

    def _knots(self, x, bl, z0, top):
        """平底边线与高出船底 top 之间（不到 top）的依据点 [(半宽, 高出船底的高度)]，自下而上：已离开船底的纵剖线点、这一段里的水线点。
        离船底不到 hmin 的不算（见 _arc_radius）。"""
        hmin = max(0.1 * (self._r_at(x) or 0.0), 5e-3)
        pts = [(y, z - z0) for z in self.wls if z0 + hmin < z < z0 + top - 1e-6 and (y := self.wl(z, x)) is not None and not self._bad(y, z, x, bl, z0)]
        pts += [(yb, v - z0) for yb in self.buttocks if yb > bl + 1e-6 and (v := self.buttock(yb, x)) is not None and z0 + hmin < v < z0 + top - 1e-6
                and not self._bad(yb, v, x, bl, z0)]
        return sorted(pts)

    @staticmethod
    def _mean_gap(P, Q):
        """点集 P（米）到折线 Q 的平均距离（米）。"""
        a, b = Q[:-1], Q[1:]
        ab = b - a
        L2 = np.maximum((ab ** 2).sum(axis=1), 1e-18)
        out = np.full(len(P), np.inf)
        for i in range(len(a)):
            t = np.clip(((P - a[i]) * ab[i]).sum(axis=1) / L2[i], 0.0, 1.0)
            out = np.minimum(out, np.hypot(*(P - (a[i] + t[:, None] * ab[i])).T))
        return float(out.mean())

    @staticmethod
    def _shape_s(k, n, v):
        """过渡曲线在高度比 v = h/b 处的半宽比 dy/a：(dy/a)^n = v·(1 + k(1 − v))。a 是平底边线到依据点的半宽，b 是依据点高出船底的高度。
        过 (1, 1)；n > 1 时在平底边线处与平底相切；n = 2、k = (b/a)² 且 a 不比 b 小时就是过这个点并与平底相切的圆；k = 0 时是幂律 h = b·(dy/a)^n。
        k > 1 时只用 v 不超过 b/k 的一段（见 _shape_v）。"""
        return (v * (1.0 + k * (1.0 - v))) ** (1.0 / n)

    @staticmethod
    def _shape_v(k, n, s):
        """过渡曲线上半宽比为 s = dy/a 的高度比 v = h/b：k·v² − (1 + k)·v + s^n = 0 取靠船底的那个根。
        k > 1 时（包括又高又窄的一段按圆取参数）：半宽在高度 b/k 处就到了 a，之上是直线上升到依据点——“舭部圆角加直舷”的剖面就是这样的。"""
        sn = s ** n
        if k <= 1e-9:
            return sn
        return ((1.0 + k) - np.sqrt(np.maximum((1.0 + k) ** 2 - 4.0 * k * sn, 0.0))) / (2.0 * k)

    @classmethod
    def _shape_pts(cls, a, b, k, n, N=30):
        """平底边线 (半宽差 0, 高 0) 到依据点 (a, b) 之间的过渡曲线上的中间点 [(dy, h)]，不含两端，半宽等间隔取。"""
        s = np.arange(1, N + 1) / (N + 1.0)
        v = cls._shape_v(k, n, s)
        return [(float(a * s_), float(b * v_)) for s_, v_ in zip(s, v)]

    @staticmethod
    def _par_of(E, x):
        """过渡曲线的两个参数 (k, n) 沿位置：各节点的参数线性插值，两头以外不变。一处都没有时返回 None（用圆）。"""
        if not E:
            return None
        if len(E) == 1:
            return float(E[0][1][0]), float(E[0][1][1])
        return (float(np.interp(x, [e[0] for e in E], [e[1][0] for e in E])), float(np.interp(x, [e[0] for e in E], [e[1][1] for e in E])))

    @staticmethod
    def _blend(A, B, w, n=30):
        """两条折线 A、B（点 (半宽, 高出船底的高度)，自下而上，两端相同）按高度取点加权得到的折线（含两端）：A 占 w、B 占 1 − w。
        中间点的高度从船底起按平方取密：贴着平底的地方弯得最急。"""
        A, B = np.asarray(A, float), np.asarray(B, float)
        hs = A[-1][1] * (np.arange(1, n + 1) / (n + 1.0)) ** 2
        ya, yb = np.interp(hs, A[:, 1], A[:, 0]), np.interp(hs, B[:, 1], B[:, 0])
        return ([(float(A[0][0]), float(A[0][1]))] + [(float(w * a_ + (1.0 - w) * b_), float(h)) for a_, b_, h in zip(ya, yb, hs)]
                + [(float(A[-1][0]), float(A[-1][1]))])

    def _qc_arc(self, x, bl):
        """最低一条水线上的点是不是落在舭部圆弧顶上：它高出船底不少于半径的百分之九十四，离圆心（平底边线正上方、一个半径高处）的距离
        与半径相差不到百分之六。是的话返回 (半宽差, 高度)，否则 None（水线比圆弧顶高得多时不算：那时圆弧到顶、舷侧直线往上，见 _tangent_arc）。
        见 _bilge、_qc_nodes。"""
        r, z1 = self._r_at(x), (self.wls[0] if self.wls else None)
        z0 = self.keel(x)
        y1 = self.wl(z1, x) if z1 is not None else None
        if r is None or r <= 0 or bl is None or bl <= 1e-6 or y1 is None or y1 <= bl + 1e-6 or z1 <= z0 + 1e-6 or self._bad(y1, z1, x, bl, z0):
            return None
        a, b = y1 - bl, z1 - z0
        return (a, b) if (b >= r - 0.06 * r and abs(math.hypot(a, b - r) - r) < 0.06 * r) else None

    def _qc_nodes(self, skip):
        """注写圆角对得上的范围（最低一条水线切在圆弧顶上，见 _qc_arc；范围里按注写的圆弧画）两头以外，过渡曲线的参数节点 [(x 米, (k, n), 说明, None)]：
        就是过这个位置上最低一条水线点、与平底相切的圆。范围外面过渡曲线的参数从这里起往有画了的剖面的站插值，两种画法在范围尽头才接得上。"""
        if not self.wls:
            return []

        def ok(x):
            bl, _ = self.flat(x, skip)
            return bl is not None and bl > 1e-6 and self._qc_arc(x, bl) is not None
        xs = [s * self.spacing for s in sorted(set(float(s) for s in self.S) | set(float(s) for s in self.body))]
        out = []
        for i in range(len(xs) - 1):
            if ok(xs[i]) == ok(xs[i + 1]):
                continue
            lo, hi, first = xs[i], xs[i + 1], ok(xs[i])
            for _ in range(40):                              # 二分找范围尽头：lo、hi 里一直有一个在范围内
                mid = 0.5 * (lo + hi)
                if ok(mid) == first:
                    lo = mid
                else:
                    hi = mid
            x_in = lo if first else hi                       # 已知在范围里的那一端（紧挨着尽头）
            bl, _ = self.flat(x_in, skip)
            qc = self._qc_arc(x_in, bl) if bl is not None else None
            if qc is None or qc[1] <= 1e-6:
                continue
            out.append((x_in, (min((qc[1] / qc[0]) ** 2, K_MAX), 2.0), "注写圆角对得上的范围尽头（最低一条水线切在注写圆弧顶上）：过这个水线点并与平底相切的圆", None))
        return out

    def _two_ways(self, x, bl, z0, par=None):
        """x 处平底边线 (bl, z0) 到上方第一个圆外的点 q 之间的两种做法（q 是水线或甲板边线上的点，见 _tangent_arc）。折线都是 (半宽, 高出船底的高度)，含两端、自下而上。
        prior 按图上注的半径：与平底相切的圆弧走到切点，再经过中间的依据点（见 _knots）到 q。
        chain 与平底相切的过渡曲线，从平底边线画到 q，参数 par (k, n) 见 _shape_s（没给时取 n = 2、k = (b/a)²：q 不比这段高时就是过 q 并与平底相切的圆）。
        图上有别的依据点时看曲线离它们多远（miss，米）：都在 KNOT_TOL 以内就照曲线画；超过 2 倍就改成只画到最低的依据点、之上直线经过各依据点到 q；
        中间按 chord_w 加权。head_r、head_c 是两种做法在平底边线到 q 之间的中间点（不含两端）；R1 是过第一个依据点并与平底相切的圆的半径（见 _verdicts）。
        上方没有圆外的点、没有半径依据或这一站放不下圆弧时返回 None（只有四分之一圆一种做法）。"""
        r = self._r_at(x)
        if r is None or r <= 1e-6:
            return None
        r_ = self._arc_radius(bl, r, x, z0)
        fit = self._tangent_arc(bl, r_, x, z0, self.bilge_src) if r_ is not None else None
        if not fit or fit["q"] is None or fit["q"][0] <= bl + 1e-6:
            return None
        q = fit["q"]
        end = (bl + r_ * math.sin(fit["theta"]), r_ * (1.0 - math.cos(fit["theta"])))
        knots = sorted(self._knots(x, bl, z0, q[1]), key=lambda k: k[1])
        prior = [(bl, 0.0)] + [(u[0], u[1] - z0) for u in fit["pts"]] + [end] + [k for k in knots if k[1] > end[1] + 1e-9] + [q]
        a_, b_ = q[0] - bl, q[1]
        k_, n_ = par or (min((b_ / a_) ** 2, K_MAX), 2.0)
        curve = [(bl, 0.0)] + ([(bl + dy, h) for dy, h in self._shape_pts(a_, b_, k_, n_)] if a_ > 1e-6 else []) + [q]
        chain, chord_w, miss = curve, 0.0, 0.0
        if knots:
            miss = max(self._mean_gap(np.array([k]), np.array(curve)) for k in knots)
            chord_w = float(np.clip((miss - KNOT_TOL) / KNOT_TOL, 0.0, 1.0))   # 偏离不到 KNOT_TOL 全是曲线，超过 2 倍全是折线，中间加权
            if chord_w > 0:
                a0, b0 = knots[0][0] - bl, knots[0][1]
                chord = [(bl, 0.0)] + ([(bl + dy, h) for dy, h in self._shape_pts(a0, b0, k_, n_)] if a0 > 1e-6 else []) + knots + [q]
                chain = self._blend(chord, curve, chord_w) if chord_w < 1 else chord
        return dict(fit=fit, q=q, r_=r_, knots=knots, prior=prior, chain=chain, head_r=[u for u in prior[1:-1]], head_c=[tuple(p) for p in chain[1:-1]],
                    par=(k_, n_), miss=miss, chord_w=chord_w,
                    R1=((knots[0][0] - bl) ** 2 + knots[0][1] ** 2) / (2.0 * knots[0][1]) if knots and knots[0][0] > bl + 1e-6 else None)

    def _fit_shape(self, bl, z0, e, P):
        """画的剖面 P 在平底边线 (bl, z0) 到依据点 e ((半宽, 高出船底的高度)) 之间最贴的过渡曲线参数 (k, n)，在 K_MIN~K_MAX、N_MIN~N_MAX 之间找。
        离“圆”（n = 2、k = (b/a)²）每相对偏一个单位，给偏差加上 SHAPE_LAM 米（k 的偏离按圆自己的 k 折算，不到 1 的按 1 算）：这一段短、画点少的时候参数定不下来，取靠近圆的。
        这一段太短、画点太少返回 None。"""
        lo, hi, a_, b_ = z0 + EXP_LO, z0 + e[1] - 2e-3, e[0] - bl, e[1]
        ev = _clip_z(np.asarray(P, float), lo, hi)
        if ev is None or a_ <= 1e-3 or hi - lo < 0.01:
            return None
        ev = by_girth(ev, np.linspace(0.0, 1.0, 60))
        beta = min((b_ / a_) ** 2, K_MAX)

        def cost(k, n):
            pts = np.array([(bl + dy, z0 + h) for dy, h in self._shape_pts(a_, b_, k, n, 120)])
            return self._mean_gap(pts[pts[:, 1] >= lo], ev) + SHAPE_LAM * (((k - beta) / max(beta, 1.0)) ** 2 + (n - 2.0) ** 2)
        best = min(((cost(k, n), float(k), float(n)) for k in np.arange(K_MIN, K_MAX + 1e-9, 0.25) for n in np.arange(N_MIN, N_MAX + 1e-9, 0.25)))
        for k in np.arange(max(best[1] - 0.25, K_MIN), min(best[1] + 0.25, K_MAX) + 1e-9, 0.05):
            for n in np.arange(max(best[2] * 0.875, N_MIN), min(best[2] * 1.125, N_MAX) + 1e-9, 0.125):
                c = cost(k, n)
                if c < best[0]:
                    best = (c, float(k), float(n))
        return best[1], best[2]

    def _verdicts(self, skip):
        """各站对“按半径的做法”（图上注的半径，或从画了的剖面量的半径，见 _bilge_radius）的裁决和过渡曲线的参数节点，都按留一法跳过的站分开存。返回 (裁决, 参数节点)。
        裁决 [(x 米, 权重 w, 依据的说明, 站号)]：w = 1 全按它，w = 0 全按过渡曲线。
        画了剖面的站（跳过的除外）看远近：按半径的圆弧、过渡曲线、两种按十等分加权，各离画的剖面多远，取最近的一档当权重；比按半径的圆弧近不出 2 毫米的不裁。
        没画剖面、有依据点的站看倍数：过第一个依据点并与平底相切的圆，半径是这里放得下的半径（见 _arc_radius）的多少倍。不到 RHO_OFF 倍不裁（不到 RHO_OK 倍说明第一个依据点
        落在注写圆角上或里面，按注写的画；RHO_OK~RHO_OFF 倍之间权重按倍数从 1 降到 0）；RHO_OFF 倍以上说明平底边线往上是缓缓抬起的船底，不是那个圆角，权重 0。
        第一个依据点不比平底边线宽的（水线比平底还窄，数据自相矛盾）不裁决。
        都不是的站不裁决，权重沿位置从有裁决的站插值（见 _w_prior）。
        参数节点 [(x 米, (k, n), 依据的说明, 站号)]：画了剖面的站（跳过的除外）取平底边线到上方第一个点一段与画的剖面最贴的参数，另有注写圆角对得上的范围尽头的节点
        （见 _qc_nodes）；沿位置线性插值给别的位置用（见 _par_of）。"""
        key = tuple(sorted(skip))
        if key not in self._verdict_cache:
            outer, self._skip_now = self._skip_now, key    # 算这一组的时候处处按“跳过这些站”来：从画了的剖面量的舭部半径、叠在一起的纵剖线都不用跳过的站
            try:
                ways = []
                for st in sorted(set(float(s) for s in self.S) | set(float(s) for s in self.body)):
                    x = st * self.spacing
                    bl, _ = self.flat(x, skip)
                    if bl is None or bl <= 1e-6:
                        continue
                    z0 = self.keel(x)
                    two = self._two_ways(x, bl, z0)
                    if two is None:
                        continue
                    par, how = None, ""
                    if st in self.body and st not in skip:
                        key2 = (st, round(bl, 9), round(z0, 9), round(two["q"][0], 9), round(two["q"][1], 9))
                        if key2 not in self._fit_cache:
                            self._fit_cache[key2] = self._fit_shape(bl, z0, two["q"], self.body[st]["P"])
                        par, how = self._fit_cache[key2], "平底边线到上方第一个点一段，与画的剖面最贴的参数"
                    ways.append((st, x, bl, z0, two, par, how))
                nodes = [(x, par, how, st) for st, x, bl, z0, two, par, how in ways if par is not None]
                E = sorted(nodes + [n for n in self._qc_nodes(skip) if all(abs(n[0] - o[0]) > 1e-6 * self.spacing for o in nodes)], key=lambda t: t[0])
                V = []
                for st, x, bl, z0, two0, par, how_e in ways:
                    two = self._two_ways(x, bl, z0, self._par_of(E, x))
                    if st in self.body and st not in skip:
                        top = z0 + two["q"][1] - 2e-3
                        ev = _clip_z(self.body[st]["P"], z0 + EXP_LO, top)
                        if ev is None:
                            continue

                        def inside(poly, z0=z0, top=top):
                            Pq = by_girth(np.array([(p_[0], p_[1] + z0) for p_ in poly], float), np.linspace(0.0, 1.0, 80))
                            return Pq[(Pq[:, 1] >= z0 + EXP_LO) & (Pq[:, 1] <= top)]
                        dR, dC = self._mean_gap(inside(two["prior"]), ev), self._mean_gap(inside(two["chain"]), ev)
                        grid = [i / 10.0 for i in range(11)]
                        gaps = [dC if w_ <= 0.0 else (dR if w_ >= 1.0 else self._mean_gap(inside(self._blend(two["prior"], two["chain"], w_, 60)), ev)) for w_ in grid]
                        i = max(k for k, g in enumerate(gaps) if g <= min(gaps) + 0.5e-3)   # 差不到半毫米的几档里取最靠近按半径的圆弧的那一档
                        w = grid[i]
                        if dR - gaps[i] < 2e-3:
                            continue
                        how = (f"离画的剖面：按半径的圆弧 {dR * 1000:.1f} 毫米，过渡曲线（k {two['par'][0]:.2f}、n {two['par'][1]:.2f}）{dC * 1000:.1f} 毫米"
                               + (f"，按 {w:.1f}∶{1.0 - w:.1f} 加权 {gaps[i] * 1000:.1f} 毫米" if 0 < i < 10 else ""))
                    elif two["knots"] and two["R1"]:
                        rho = two["R1"] / two["r_"]
                        if rho < RHO_OK:
                            continue                        # 第一个依据点落在注写圆角上或里面：按注写的画，不裁决
                        w = float(np.clip((RHO_OFF - rho) / (RHO_OFF - RHO_OK), 0.0, 1.0))
                        how = f"过第一个依据点并与平底相切的圆，半径 {two['R1']:.3g} 米，是这里放得下的半径 {two['r_']:.3g} 米的 {rho:.2f} 倍"
                    else:
                        continue
                    V.append((x, w, how, st))
                self._verdict_cache[key] = (V, E)
            finally:
                self._skip_now = outer
        return self._verdict_cache[key]

    def _w_prior(self, x):
        """x 处“按半径的做法”的权重 (权重, 最近一个有裁决的站的说明)：各站的裁决沿位置线性插值；离最近一个有裁决的站一个站距以内不变，
        再往外一个站距内回到 1（裁决管不到的地方按注写的画）；一处裁决都没有时是 1（图上注的半径就是依据）。"""
        V = self._verdicts(self._skip_now)[0]
        if not V:
            return 1.0, ""
        xs, ws, d = [v[0] for v in V], [v[1] for v in V], self.spacing
        if x < xs[0] - 2 * d or x > xs[-1] + 2 * d:      # 离最近一个有裁决的站超过两个站距：裁决管不到这里
            return 1.0, ""
        if x < xs[0]:                                     # 两头以外：一个站距以内不变，再往外一个站距内回到 1
            w = ws[0] + (1.0 - ws[0]) * max(xs[0] - d - x, 0.0) / d
        elif x > xs[-1]:
            w = ws[-1] + (1.0 - ws[-1]) * max(x - xs[-1] - d, 0.0) / d
        else:
            w = float(np.interp(x, xs, ws))
        return w, min(V, key=lambda v: abs(v[0] - x))[2]

    def _shape_at(self, x):
        """x 处过渡曲线的参数 (k, n)，见 _verdicts；None 是一处参数节点都没有（用圆）。"""
        return self._par_of(self._verdicts(self._skip_now)[1], x)

    def _transition_pts(self, x, bl, z0, w):
        """平底边线到上方第一个点之间，“按半径的做法”占 w 时加进剖面的点（不含两端），带来源。w = 0 是过渡曲线（离别的依据点远时是经过各依据点的折线，或两者加权，
        见 _two_ways）；0 < w < 1 时两种做法按高度取点后加权。"""
        two = self._two_ways(x, bl, z0, self._shape_at(x))
        q, c = two["q"], two["chord_w"]
        k_, n_ = two["par"]
        if c <= 0:
            name = f"与平底相切的过渡曲线（k {k_:.2f}、n {n_:.2f}）"
        elif c >= 1:
            name = f"到最低的依据点为止是与平底相切的过渡曲线（k {k_:.2f}、n {n_:.2f}），之上直线经过各依据点"
        else:
            name = f"经过各依据点的折线与过渡曲线（k {k_:.2f}、n {n_:.2f}）按 {c:.2f}∶{1.0 - c:.2f} 加权"
        if w <= 1e-9:
            src, pts = f"平底边线到上方第一个点：{name}" if two["head_c"] or two["knots"] else "平底边线到上方第一个点：直线", two["head_c"]
        else:
            A, B = [(bl, 0.0)] + two["head_r"] + [q], [(bl, 0.0)] + two["head_c"] + [q]
            src = f"平底边线到上方第一个点：按半径的圆弧与{name}按 {w:.2f}∶{1.0 - w:.2f} 加权"
            pts = self._blend(A, B, w)[1:-1]
        return [(float(p[0]), float(p[1]) + z0, src) for p in pts]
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
        否则是与平底相切、走到与舷侧相切的圆弧，再经过上方的依据点到第一个圆外的依据点。注写的圆角与这一站的依据点对不上时（见 _verdicts），
        平底边线到上方第一个点之间按与平底相切的过渡曲线（图上别的依据点离它远时改成经过各依据点的折线，见 _two_ways），或与按半径的做法加权。
        没有半径依据才按四分之一椭圆弧假设。"""
        self._arc = None
        r = self._r_at(x)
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
                self._ell_used.append(x)
                for t in np.linspace(0, 1, 8)[1:-1]:
                    pts.append((bl + (y1 - bl) * math.sin(t * math.pi / 2), z1 * (1 - math.cos(t * math.pi / 2)), "假设：舭部是四分之一椭圆弧"))
            return
        qc = self._qc_arc(x, bl)
        if qc:
            a, R = qc[0], (qc[0] ** 2 + qc[1] ** 2) / (2.0 * qc[1])    # 过最低一条水线上的点、与平底相切的圆：水线点正好切在注写圆弧顶上时就是注写的那个圆
            for t in np.linspace(0, 1, 9)[1:-1]:
                pts.append((bl + R * math.sin(t * math.pi / 2), z0 + R * (1 - math.cos(t * math.pi / 2)), f"舭部圆弧 R{r * 1000:g}（{self.bilge_src}）"))
            return
        if r is not None and r > 1e-6:
            r_ = self._arc_radius(bl, r, x, z0)                 # 这一站放得下的半径：通常比图上注的小（越靠近首尾舭部越瘦）
            fit = self._tangent_arc(bl, r_, x, z0, self.bilge_src) if r_ is not None else None
            if fit:
                q = fit["q"]
                if q is not None and q[0] > bl + 1e-6:
                    w = self._w_prior(x)[0]                 # 按半径的做法占多少（见 _verdicts；没有别的裁决时就是它）
                    if w < 1 - 1e-9:
                        pts.extend(self._transition_pts(x, bl, z0, w))
                        self._trans_used.append((x, w))
                        return                              # self._arc 留着 None：这些点就是折线上的点，水线点照常加
                pts.extend(fit["pts"])
                self._arc = (bl, r_, z0, fit["theta"])
                return
        if y1 is None or y1 <= bl + 1e-6 or z1 <= z0 + 1e-6:
            return
        self._ell_used.append(x)
        for t in np.linspace(0, 1, 8)[1:-1]:
            pts.append((bl + (y1 - bl) * math.sin(t * math.pi / 2), z0 + (z1 - z0) * (1 - math.cos(t * math.pi / 2)), "假设：舭部是四分之一椭圆弧"))

    @staticmethod
    def _off_flat(y, h, bl, r_max):
        """离船底 h 的一个依据点（半宽 y）与船底线、平底边线对不上吗：平底边线是平底在半宽水线图里的轮廓，离船底不到 LOW_H 的地方最多只能宽出
        “与平底相切、半径不超过 r_max 的圆”在这个高度上伸出去的那一截，或者按最平的斜率 LOW_SLOPE 抬起来能宽出的那一截（实船舭部不是圆弧，贴着平底的一段抬得很缓），
        或者平底边线自己的误差 LOW_EDGE，三个里取大的；再多出 LOW_TOL 以上就对不上（是哪一条线认错了身份这里不管，只是不用它，见 _drop）。"""
        if bl is None or bl <= 1e-6 or r_max is None or h >= LOW_H:
            return False
        return y - bl > max(math.sqrt(max(2.0 * r_max * h - h * h, 0.0)), LOW_SLOPE * h, LOW_EDGE) + LOW_TOL

    def _r_max(self, x, bl, z0):
        """这一站舭部圆弧最多多大（米）：不超过这里最宽的读数（甲板边线、各条水线）到平底边线的距离，也不超过甲板边线的高度。定不出来返回 None（见 _off_flat）。"""
        yd, zd = self.deck(x)
        if bl is None or bl <= 1e-6 or yd is None or zd is None:
            return None
        return max(min(max([yd] + [y for z in self.wls if (y := self.wl(z, x)) is not None]) - bl, zd - z0), 0.0)

    def _bad(self, y, z, x, bl, z0):
        """x 处的一个依据点（半宽 y、高 z）与船底线、平底边线对不上（见 _off_flat）。对不上的点哪里都不用：拼剖面、找上方第一个圆外的点、找依据点、判四分之一圆。"""
        if bl is None or bl <= 1e-6 or z - z0 >= LOW_H:
            return False
        return self._off_flat(y, z - z0, bl, self._r_max(x, bl, z0))

    def _drop(self, x, name, y, z):
        key = (round(float(x), 3), name)
        if all(k != key for k, _ in self._dropped) and len(self._dropped) < 400:
            self._dropped.append((key, (float(y), float(z))))
            if len(self._dropped) == 1:
                self.notes.append("有的依据点与船底线、平底边线对不上（离船底不到 5 厘米，却比平底边线宽出不可能的那一截；多半是相邻的几条线认错了身份，型值表的数取整很粗时会有）："
                                  "这些点没有用，逐个列在 identification.json 的“对不上、没用的点”里。")

    @staticmethod
    def _flat_mask(low, zb, bl):
        """拼的剖面里哪些点是平底上的点：高出船底不到 1 毫米（纵剖线、船底线各自读出来差零点几毫米），并且在平底边线以内
        （平底边线以外、只高出船底不到一毫米的纵剖线点不算：那是读数误差，不是平底到这里）。没有平底边线的依据时只看高度。"""
        near = low[:, 1] <= zb + 1e-3
        return near & (low[:, 0] <= bl + 1e-6) if bl is not None else near

    def half_section(self, x, skip=()):
        """见 _half_section。拼的期间记着跳过了哪些站：读纵剖线时要分叠在一起的几条线，不能用到跳过的站上量的平底宽度。"""
        self._skip_now = tuple(sorted(skip))
        try:
            return self._half_section(x, skip)
        finally:
            self._skip_now = ()

    def _half_section(self, x, skip=()):
        """x 处的半剖面（y 为正的一侧；另一侧是它的镜像）：从船中线的船底点到甲板边线的折线，每点带来源。只用半宽水线图、纵剖面图和型值表（补图上没有画的线）；
        平底宽度还用横剖面图里画的剖面。skip 里的站号当作没画（留一法）。
        平底范围以内的纵剖线点不比船底低；水线的半宽比甲板边线宽出来很少（不超过甲板边线半宽的百分之二，也不超过 2 毫米）的按甲板边线截齐。
        离船底不到 LOW_H、却比平底边线宽出不可能的那一截的点不用（见 _off_flat）。"""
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
            if bl is not None and bl > 1e-6 and yb <= bl + 1e-6 and z <= zb + T_KEEL:
                z, tag = zb, "（平底范围以内，高度取船底线）"
            elif self._bad(yb, z, x, bl, zb):
                self._drop(x, f"{yb * 1000:.4g} 毫米纵剖线", yb, z)
                continue                                   # 离船底很近、却在平底边线以外不可能那么宽：与船底线、平底边线对不上，不用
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
            if self._bad(y, z, x, bl, zb):
                self._drop(x, f"{z * 1000:.4g} 毫米水线", y, z)
                continue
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
        每个特征高度在各站都有同样的含义，画了的剖面与拼出的剖面在这些高度上的半宽之差才能沿站号传递。
        型值表的数取整得很粗时（见 coarse_table）最低一条水线到再高一条水线之间再加 5 个等分点（只高出船底一条水线的站取到上端点，个数在各站相同）：最低一条水线紧靠船底的站（船底抬高的首部），
        舭部圆弧顶落在这一段里，那一条水线的半宽在表里偏出圆弧二十几毫米，中间没有修正点的话圆弧顶附近会留下三十几毫米。
        取整不粗的表不加：画了的剖面自己有画图误差，修正点太密会把它们带进模型，纵向线不顺。"""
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
        nxt = wl[1] if len(wl) > 1 else ztop                  # 再高一条水线（没有就是上端点）：修正点的个数在各站要一样多，差才能按次序对上
        mid = low + np.linspace(0, 1, 7)[1:-1] * (nxt - low) if self.coarse_table() else []
        return zb, ztop, np.concatenate([[zb], zb + f8 * (low - zb), mid, self.wls, high + f8 * (ztop - high), [ztop]])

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
        有数的站两头以外差按最靠边那一站的值不变（以外没有依据，不外推）。某个特征在紧挨着的画了的站上没有数（这条水线在那里已在船底以下，
        或者剖面没画到那么高）：差在两站之间的一半处减到零（靠船底的那一段由“船底到最低一条水线”那些特征管）。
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
                    gone = [s for s, o in zip(ss, ok) if not o]
                    g0 = [g for g in gone if min(st_j) - 1.0 - 1e-9 <= g <= min(st_j) + 1e-9]
                    g1 = [g for g in gone if max(st_j) - 1e-9 <= g <= max(st_j) + 1.0 + 1e-9]
                    if not pad_lo and min(st_j) > ss[0] + 1e-9 and g0:
                        st_j.insert(0, 0.5 * (max(g0) + min(st_j))); v.insert(0, 0.0)      # 紧挨着的上一站没有这个特征：一半处减到零
                    if not pad_hi and max(st_j) < ss[-1] - 1e-9 and g1:
                        st_j.append(0.5 * (min(g1) + max(st_j))); v.append(0.0)           # 紧挨着的下一站没有这个特征：一半处减到零
                    st_k, v_k = [], []
                    for k in range(len(st_j)):
                        if k > 0 and st_j[k] - st_j[k - 1] > 2.0 + 1e-9:
                            st_k += [st_j[k - 1] + 1.0, st_j[k] - 1.0]
                            v_k += [0.0, 0.0]
                        st_k.append(st_j[k])
                        v_k.append(v[k])
                    st_j, v = st_k, v_k
                    cols.append((np.array(st_j, float), np.array(v, float)))
                    if len(st_j) >= 2:
                        g = PchipInterpolator(cols[-1][0], cols[-1][1])
                        lo_, hi_ = cols[-1][0][0], cols[-1][0][-1]
                        fs.append(lambda t, g=g, lo_=lo_, hi_=hi_: float(g(min(max(float(t), lo_), hi_))))   # 两头以外不变
                    else:
                        fs.append(None)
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
        o = np.argsort(zs[inner], kind="stable")              # 特征高度按高低排好：船底高于几条水线的站，船底到最低一条水线的等分点比那几条水线高，差沿高度插值得按高低来
        zi, di = zs[inner][o], d[inner][o]
        keep = np.concatenate([[True], np.diff(zi) > 1e-9]) if inner.any() else np.ones(0, bool)   # 特征高度重复的只留一个
        zn = list(zi[keep]) + [float(ztop)]
        yn = list((_y_at(low, zs[inner])[o] + di)[keep]) + [float(low[-1, 0]) + d[-1]]
        dd = PchipInterpolator(zi[keep], di[keep]) if keep.sum() >= 2 else None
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
        if self._trans_used and not any("平底边线到上方第一个点之间，有的位置没有按舭部半径" in n for n in self.notes):
            self.notes.append("平底边线到上方第一个点之间，有的位置没有按舭部半径（图上注的，或从画了的剖面量的）画：过第一个依据点并与平底相切的圆比这个半径大得多，"
                              "或者这里画了剖面、加权以后离它更近。这些位置平底边线到上方第一个点之间按与平底相切的过渡曲线（两个参数取自各站画了的剖面、沿位置插值；"
                              "图上别的依据点离它远时改成经过各依据点的折线），见 identification.json 的“底部过渡”。"
                              "过渡曲线的形状是搭法：图上只给了依据点，没有给这一段的曲线。")
        _how = {h: m.get("how") for h, m in lp.matches.items()}
        return dict(
            版本开关=self.opts,
            坐标架=lp.frame, 站线格=dict(零号站x=lp.lattice.x0, 每站图纸单位=lp.lattice.d, 站号=list(self.S), 站距米=self.spacing),
            每米图纸单位=self.k, 型值表数字每米=lp.s_t / self.k,
            认出身份的线=[dict(视图=v, 身份=r, 参数=p, 句柄=f.handle, 起止米=[round(f.lo, 3), round(f.hi, 3)], 怎么认的=_how.get(f.handle) or "整条线对型值表那一列")
                         for (v, r, p), ps in sorted(self.R.items(), key=str) for f in ps.fns],
            画的剖面={f"{s:g}": dict(句柄=b["handle"], 高度范围米=[b["zmin"], b["zmax"]], 最大半宽米=b["ymax"], 与型值表行的平均相对残差=b["resid"]) for s, b in sorted(self.body.items())},
            分不清站号的剖面=sorted({tuple(g) for b in (lp.body or {}).values() for g in b.get("分不开的站号", [])}),
            舭部半径=dict(米=self.bilge_r, 依据=self.bilge_src, **({"各站量的米": {f"{s:g}": round(v, 4) for s, v in sorted(self._bilge_fit.items())}} if self._bilge_fit else {})),
            折角线=[dict(句柄=f.handle, 起止米=[round(f.lo, 3), round(f.hi, 3)], 中点米=[round((f.lo + f.hi) / 2, 4), round(f((f.lo + f.hi) / 2), 4)]) for f in self.knuckle],
            梁拱=dict(米=self.camber, 依据=("纵剖面图里的甲板中线" if self.deck_center else "假设（图上只有最大梁拱一个数）"),
                   分布=(self.camber_kind if self.deck_center else self.opts.get("camber", "const"))),
            图上文字={n: dict(数值=v, 单位=un, **({"图上写法": self.pair_raw[n]} if self.pair_raw.get(n) != n else {})) for n, (v, un) in self.pairs.items()},
            排水量吨=self.disp, 吃水米=self.drafts,
            底部过渡=dict(各站的裁决=[dict(站号=st, 位置米=round(x, 3), 按半径画的权重=round(w, 3), 依据=how) for x, w, how, st in self._verdicts(())[0]],
                          过渡曲线参数=[dict(站号=st, 位置米=round(x, 3), k=round(k, 3), n=round(n, 3), 依据=how) for x, (k, n), how, st in self._verdicts(())[1]],
                          没按半径画的位置米=(dict(起=round(min(u[0] for u in self._trans_used), 3), 止=round(max(u[0] for u in self._trans_used), 3),
                                                 处数=len(self._trans_used)) if self._trans_used else None),
                          按椭圆弧假设画的位置米=(dict(起=round(min(self._ell_used), 3), 止=round(max(self._ell_used), 3), 处数=len(self._ell_used)) if self._ell_used else None)),
            对不上没用的点=[dict(位置米=x, 线=name, 读到的半宽米=round(y, 4), 读到的高度米=round(z, 4)) for (x, name), (y, z) in self._dropped],
            按相邻站取的平底边线站号=sorted(self._prism),
            另外定身份的线=self.extra_log, 船尾外飘=self.stern,
            范围米=dict(船尾端=self.x_aft, 最前端=self.x_tip, 首垂线=max(self.S) * self.spacing),
            备注=self.notes + (["有的地方水线的半宽比甲板边线宽出来很少：按甲板边线截齐了。"] if self._wl_clipped else []) + lp.notes)


def _upper_median(vals):
    """各站量的舭部半径里偏大的一半的中位数：偶数个时是上四分位，奇数个时是连中位数在内的上半段的中位数。"""
    v = sorted(vals)
    return float(np.median(v[len(v) // 2:]))


def _clip_z(P, zlo, zhi):
    """剖面折线 P 限制在高度 [zlo, zhi] 里的一段（从下往上），两头按高度插值；这一段里不足两个点返回 None。"""
    P = np.asarray(P, float)
    k = np.flatnonzero((P[:, 1] >= zlo - 1e-9) & (P[:, 1] <= zhi + 1e-9))
    if k.size < 2:
        return None
    ends = []
    for zq, side, j in ((zlo, k[0], k[0] - 1), (zhi, k[-1], k[-1] + 1)):
        v = None
        if 0 <= j < len(P) and abs(P[j, 1] - P[side, 1]) > 1e-12 and abs(P[side, 1] - zq) > 1e-9:
            v = [P[side, 0] + (zq - P[side, 1]) / (P[j, 1] - P[side, 1]) * (P[j, 0] - P[side, 0]), zq]
        ends.append(v)
    return np.vstack([[e] for e in ends[:1] if e is not None] + [[p] for p in P[k]] + [[e] for e in ends[1:] if e is not None])


def _slope(w, y, W):
    """加权最小二乘 y = a + c·w 的斜率 c（权重 W）；w 都一样时返回 None。"""
    Sw, Sw2, Sw3 = W.sum(), (W * w).sum(), (W * w * w).sum()
    Sy, Syw = (W * y).sum(), (W * y * w).sum()
    den = Sw * Sw3 - Sw2 * Sw2
    return float((Sw * Syw - Sw2 * Sy) / den) if abs(den) > 1e-15 else None


def _wmedian(v, W):
    """加权中值。"""
    o = np.argsort(v, kind="stable")
    cw = np.cumsum(W[o])
    return float(v[o][int(np.argmax(cw >= 0.5 * cw[-1]))])


def _isotonic(z):
    """不下降的最近均方折线：相邻的违例（前一个比后一个高）合并成一段、取平均，合并以后前面又比它高就接着合并。"""
    v, w = [], []
    for x in z:
        v.append(float(x))
        w.append(1.0)
        while len(v) > 1 and v[-2] > v[-1]:
            m = (v[-2] * w[-2] + v[-1] * w[-1]) / (w[-2] + w[-1])
            v[-2:] = [m]
            w[-2:] = [w[-2] + w[-1]]
    return np.concatenate([np.full(int(n), m) for m, n in zip(v, w)])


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
    """一圈：y 为负一侧的甲板边线 → 向下 → 船中线 → y 为正一侧向上 → 甲板边线 → 甲板（横到 y 为负一侧）。half 是 y 为正一侧的半剖面（船中线 → 甲板边线）。"""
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


class SectionGap(ValueError):
    """站号自己都拼得出剖面，可是站号之间、或者最后一站到首端之间有位置拼不出（所以 section_gaps 查不到它）。
    带着拼不出的位置（米，从小到大）和站号的位置。"""

    def __init__(self, xs, stations):
        self.xs = sorted(float(x) for x in xs)
        self.stations = [float(s) for s in stations]
        super().__init__(self.message())

    def message(self):
        a, b, last = self.xs[0], self.xs[-1], max(self.stations) if self.stations else None
        where = f"最后一站（x = {last:g} 米）到首端" if last is not None and a > last + 1e-9 else "站号之间"
        return (f"ring_without_section: {where}有 {len(self.xs)} 个位置拼不出剖面（x = {a:.3g} 到 {b:.3g} 米）。"
                "原因要看图：常见的是首柱头认错了（离最后一站很远），或者这一段的线对不上")


class SectionGap(ValueError):
    """站号自己都拼得出剖面，可是站号之间、或者最后一站到首端之间有位置拼不出（所以 section_gaps 查不到它）。
    带着拼不出的位置（米，从小到大）和站号的位置。"""

    def __init__(self, xs, stations):
        self.xs = sorted(float(x) for x in xs)
        self.stations = [float(s) for s in stations]
        super().__init__(self.message())

    def message(self):
        a, b, last = self.xs[0], self.xs[-1], max(self.stations) if self.stations else None
        where = f"最后一站（x = {last:g} 米）到首端" if last is not None and a > last + 1e-9 else "站号之间"
        return (f"ring_without_section: {where}有 {len(self.xs)} 个位置拼不出剖面（x = {a:.3g} 到 {b:.3g} 米）。"
                "原因要看图：常见的是首柱头认错了（离最后一站很远），或者这一段的线对不上")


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
    missing = [x for x, s in zip(xs, secs) if s is None]
    if missing:                                    # 站号自己拼得出（section_gaps 查过），可是站号之间、或最后一站到首端之间有拼不出的：说清在哪一段
        raise SectionGap(missing, stations)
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
