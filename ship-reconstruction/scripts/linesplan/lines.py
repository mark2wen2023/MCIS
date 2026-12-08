"""型线图理解：定三个视图的坐标架、给曲线认身份、反算图纸与型值表的比例。不含船名、句柄、坐标或站距常数。

做法是“先从图线的规律里提出假设，再拿型值表去核”：
1. 站线格：一组等间距的长竖线。用型值表的站号去套：x = x0 + d × 站号，套上的站号越多越可信。
2. 半宽水线图的中线、纵剖面图的基线：候选是贯穿全图的长横线。对每个候选线，把各条曲线在站号处的读数逐条、逐列
   与型值表比；“能认出多少条曲线”最多的那条就是。只看最外面那条曲线不够——把中线错认成旁边的纵剖线时，
   差的是一个常数，而甲板边线各站几乎一样宽，光靠它分辨不出来。
3. 横剖线图的中线、基线：候选是长竖线、长横线。把候选区域里的曲线在各水线高度处的半宽逐条与型值表各行比，
   对上站号最多的一组就是；左右两半各自对出站号，也就知道哪半是船尾、哪半是船首。
4. 比例：型值表数字与图纸单位的比值 s_t 在第 2 步里拟合出来；图纸单位与米的比值另找证据（见 unit_evidence）。
图可能整体转了 90 度的整数倍，所以先在四个坐标架里各试一遍，取第一个三个视图都通过核验的。
"""
import re
from dataclasses import dataclass

import numpy as np

from .dxfio import cluster
from .table import FRAMES, is_number

MATCH_TOL = 0.006          # “认出来了”的门槛：残差（相对这一列的最大值）不到 0.6%
MATCH_MARGIN = 1.8         # 第二像的残差至少是最像的 1.8 倍，才算认得有把握


@dataclass
class Framed:
    """把整张图的线、曲线、文字换到某个坐标架里以后的样子（只含后面算法要用的几类）。"""
    frame: int
    hlines: list          # (y, x起, x止, 句柄)
    vlines: list          # (x, y起, y止, 句柄)
    dlines: list          # (a, b, 句柄)
    curves: list          # dict(pts, handle, type)
    texts: list           # dict(x, y, h, rot, text, handle)
    scale: float


def framed(d, frame):
    f = FRAMES[frame]
    if frame == 0:
        return Framed(0, list(d.hlines), list(d.vlines), list(d.dlines), d.curves,
                      [dict(x=t.x, y=t.y, h=t.h, rot=t.rot, text=t.text, handle=t.handle) for t in d.texts], d.scale)
    segs = [((xa, y), (xb, y), h) for y, xa, xb, h in d.hlines] + [((x, ya), (x, yb), h) for x, ya, yb, h in d.vlines]
    H, V, D = [], [], []
    for a, b, h in segs:                      # 换了坐标架以后，原来的横线可能变成竖线，按新方向重新分
        p, q = f(*a), f(*b)
        if abs(p[1] - q[1]) <= 1e-3 * abs(p[0] - q[0]) and p[0] != q[0]:
            H.append((p[1], min(p[0], q[0]), max(p[0], q[0]), h))
        elif abs(p[0] - q[0]) <= 1e-3 * abs(p[1] - q[1]) and p[1] != q[1]:
            V.append((p[0], min(p[1], q[1]), max(p[1], q[1]), h))
        else:
            D.append((p, q, h))
    return Framed(frame, H, V, D,
                  [dict(pts=np.array([f(*p) for p in c["pts"]]), handle=c["handle"], type=c["type"]) for c in d.curves],
                  [dict(x=f(t.x, t.y)[0], y=f(t.x, t.y)[1], h=t.h, rot=(t.rot - frame) % 360, text=t.text, handle=t.handle) for t in d.texts],
                  d.scale)


class Curve:
    """一条待认的线：可以是样条、圆弧，也可以是一段直线。按 x 或按 y 取值时都要求它大体上是个函数。"""
    __slots__ = ("pts", "handle", "type", "_x", "_y", "xmin", "xmax", "ymin", "ymax", "len")

    def __init__(self, pts, handle, type_):
        self.pts, self.handle, self.type = np.asarray(pts, float), handle, type_
        self.xmin, self.xmax = float(self.pts[:, 0].min()), float(self.pts[:, 0].max())
        self.ymin, self.ymax = float(self.pts[:, 1].min()), float(self.pts[:, 1].max())
        self.len = float(np.sum(np.hypot(*np.diff(self.pts, axis=0).T)))
        self._x = self._y = None

    def _tab(self, ax):
        if ax == 0:
            if self._x is None:
                p = self.pts[np.argsort(self.pts[:, 0], kind="stable")]
                x, idx = np.unique(p[:, 0], return_index=True)
                self._x = (x, p[idx, 1])
            return self._x
        if self._y is None:
            p = self.pts[np.argsort(self.pts[:, 1], kind="stable")]
            y, idx = np.unique(p[:, 1], return_index=True)
            self._y = (y, p[idx, 0])
        return self._y

    def at_x(self, xs, margin=1e-3):
        x, y = self._tab(0)
        xs = np.asarray(xs, float)
        out = np.interp(xs, x, y)
        m = margin * (x[-1] - x[0])
        out[(xs < x[0] - 1e-9 + m) | (xs > x[-1] + 1e-9 - m)] = np.nan
        return out

    def at_y(self, ys, margin=1e-3):
        y, x = self._tab(1)
        ys = np.asarray(ys, float)
        out = np.interp(ys, y, x)
        m = margin * (y[-1] - y[0])
        out[(ys < y[0] - 1e-9 + m) | (ys > y[-1] + 1e-9 - m)] = np.nan
        return out


class Lattice:
    def __init__(self, x0, d, matched):
        self.x0, self.d, self.matched = x0, d, matched     # matched: 站号 -> 竖线 x

    def x(self, s):
        return self.x0 + self.d * np.asarray(s, float)


def find_lattices(fd, stations, top=4):
    """站线格假设：所有长竖线两两之间的距离，除以“站号表里出现过的站号差”，得到一批候选间距；
    对每个候选间距再找“以哪条线当 0 号站能套上最多站号”。按套上的站号数从多到少给前几名。"""
    S = np.array(sorted(stations))
    X = np.array(sorted(g["v"] for g in cluster([x for x, ya, yb, h in fd.vlines if yb - ya > 2 * fd.scale], 0.01 * fd.scale)))
    gaps = np.array(sorted({round(b - a, 6) for a in S for b in S if b > a}))
    if len(X) < 3:
        return []
    cand = np.concatenate([((X[j] - X[i]) / gaps) for i in range(len(X)) for j in range(i + 1, len(X))])
    cand = np.log(cand[np.isfinite(cand) & (cand > 0)])
    ds = [float(np.exp(g["v"])) for g in cluster(cand.tolist(), 0.002)]          # 相对 0.2% 以内算同一个间距
    out = []
    for d in ds:
        tol = 0.01 * d
        pred = X[:, None] + d * S[None, :]
        pos = np.searchsorted(X, pred)
        lo = np.clip(pos - 1, 0, len(X) - 1); hi = np.clip(pos, 0, len(X) - 1)
        dist = np.minimum(np.abs(X[lo] - pred), np.abs(X[hi] - pred))
        hit = dist < tol
        cnt = hit.sum(axis=1)
        i = int(cnt.argmax())
        if cnt[i] >= 4:
            actual = np.where(np.abs(X[lo[i]] - pred[i]) <= np.abs(X[hi[i]] - pred[i]), X[lo[i]], X[hi[i]])
            out.append((int(cnt[i]), float(X[i]), float(d), hit[i], actual))
    out.sort(key=lambda r: -r[0])
    res, seen = [], set()
    for cnt, x0, d, hit, actual in out:
        key = (round(x0 / (0.05 * d)), round(d / (0.05 * d)))
        if key in seen:
            continue
        seen.add(key)
        ss, xx = S[hit], actual[hit]
        A = np.column_stack([np.ones_like(ss), ss])                  # 最小二乘：x = x0 + d × 站号
        (x0_, d_), *_ = np.linalg.lstsq(A, xx, rcond=None)
        res.append(Lattice(float(x0_), float(d_), {float(a): float(b) for a, b in zip(ss, xx)}))
        if len(res) >= top:
            break
    return res


def collect_curves(fd, lat, grid_y, exclude):
    """把可能属于船体的线都收进来：样条和圆弧、斜线、不长不短的横线竖线。站线、贯穿全图的格子线、表格里的线不算。"""
    grid_x = set(np.round(list(lat.matched.values()), 3))
    S = sorted(lat.matched)
    lo, hi = sorted((float(lat.x(S[0])), float(lat.x(S[-1]))))
    span = hi - lo
    xa, xb = lo - 0.3 * span, hi + 0.3 * span
    in_excl = lambda c: any(e[0] - 1e-6 <= c.xmin and c.xmax <= e[1] + 1e-6 and e[2] - 1e-6 <= c.ymin and c.ymax <= e[3] + 1e-6 for e in exclude)
    cs = [Curve(c["pts"], c["handle"], c["type"]) for c in fd.curves]
    cs += [Curve([[x, ya], [x, yb]], h, "LINE") for x, ya, yb, h in fd.vlines if all(abs(x - g) > 0.01 * fd.scale for g in grid_x)]
    cs += [Curve([[x0, y], [x1, y]], h, "LINE") for y, x0, x1, h in fd.hlines if not any(abs(y - g) < 1e-6 for g in grid_y)]
    cs += [Curve([a, b], h, "LINE") for a, b, h in fd.dlines]
    return [c for c in cs if c.xmax >= xa and c.xmin <= xb and not in_excl(c) and c.len > 0.3 * fd.scale]


def frame_candidates(Y, curves, ys_cand, ref, cols, S, s_fixed=None):
    """对每条候选基准线、每个方向：先拿最外面的一列（甲板边线）拟合比例 s_t，再逐条曲线、逐列与型值表比。
    Y[曲线, 站] 是各曲线在各站号处的图纸纵坐标；ref、cols 都是“沿 S 的型值表数字”数组。
    返回按“认出的曲线数”从多到少排的假设。"""
    ref = np.asarray(ref, float)
    good_ref = np.isfinite(ref) & (ref != 0)
    merged, seen = [], {}                                      # 数值完全相同的列并成一列（认出后两个名字都算）
    for role, param, col in cols:
        k = tuple(np.round(np.nan_to_num(np.asarray(col, float), nan=-1e9), 3))
        if k in seen:
            seen[k][2].append((role, param))
        else:
            seen[k] = [np.asarray(col, float), None, [(role, param)]]
            merged.append(seen[k])
    cols = [(names[0][0], names[0][1], arr, names) for arr, _, names in merged]
    colmap = {(role, param): np.asarray(col, float) for role, param, col, names in cols}
    out = []
    for yc in ys_cand:
        for sign in (1, -1):
            V = sign * (Y - yc)                               # (曲线, 站)
            has = np.isfinite(V)
            if not np.any(has & (V >= -1e-6)):
                continue
            rows = []
            for ci in range(len(curves)):
                m = has[ci] & good_ref & (V[ci] >= -1e-6)
                if m.sum() >= 3 and np.all(V[ci][has[ci]] >= -1e-6):          # 整条线都在基准线的这一侧
                    r = V[ci][m] / ref[m]
                    with np.errstate(invalid="ignore", divide="ignore"):
                        rows.append((float(np.ptp(r) / np.median(r)), float(np.median(r)), int(m.sum())))
            if not rows:
                continue
            rows.sort()
            scales = []                                             # 比例的候选：离散度小的线各自给出的比例，相近的（差不到 1%）并成一个
            for spread_, s_, n_ in rows:
                if np.isfinite(spread_) and spread_ <= 0.05 and s_ > 0 and not any(abs(s_ / c - 1) < 0.01 for c, *_ in scales):
                    scales.append((s_, spread_))                      # 离散度算不出（比例是 0 或 nan）的线不给出候选
            if s_fixed is not None:
                scales = [(s_fixed, scales[0][1])] if any(abs(s_fixed / c - 1) <= 0.05 for c, *_ in scales) else []
            best = None
            for s_t, spread in scales:
                # 不能只信离散度最小的那一条线：平行中体里与甲板边线等比变化的线（例如平底边线）离散度是 0，给出的比例却是错的。
                # 每个候选比例都算一遍能认出多少条线，取认出最多的。
                scale = s_t * np.nanmax(np.abs(np.where(good_ref, ref, np.nan)))
                matches = []
                for ci in range(len(curves)):
                    res = []
                    for role, param, col, names in cols:
                        m = has[ci] & np.isfinite(col)
                        if m.sum() < 2:
                            continue
                        # 用平均残差而不是中位数：两条线大半站号重合、只有两三个站号差二三十毫米时，中位数是 0，分不出来
                        e = float(np.mean(np.abs(V[ci][m] - s_t * col[m]))) / scale
                        res.append((e, role, param, int(m.sum()), names, m))
                    if not res:
                        continue
                    res.sort(key=lambda r: r[0])
                    e, role, param, k, names, m0 = res[0]
                    col0 = colmap[(role, param)]
                    names, second = list(names), None
                    for e2, role2, param2, k2, names2, m2 in res[1:]:
                        # 在这条线经过的站号上，数值与最像的那列相同的列也算同一个身份（例如船尾的船底线和最靠中线的纵剖线是同一条线，
                        # 两列在那里数值一样）；数值不同的列里最像的才是“第二像”
                        both = m0 & m2
                        if both.sum() >= 2 and np.all(np.abs(colmap[(role2, param2)][both] - col0[both]) <= 0.001 * scale):
                            names += names2
                        else:
                            second = e2
                            break
                    ok = e < MATCH_TOL and (second is None or second / max(e, 1e-12) >= MATCH_MARGIN)
                    matches.append(dict(ci=ci, role=role, param=param, resid=e, second=second, ok=bool(ok), n=k, names=names))
                n_ok = sum(m["ok"] for m in matches)
                if n_ok >= 2 and (best is None or (n_ok, -float(np.mean([m["resid"] for m in matches if m["ok"]]))) > (best["n"], -best["resid"])):
                    best = dict(y=float(yc), sign=sign, s_t=s_t, n=n_ok, spread=spread,
                                resid=float(np.mean([m["resid"] for m in matches if m["ok"]])), matches=matches)
            if best is not None:
                out.append(best)
    out.sort(key=lambda h: (-h["n"], h["resid"]))
    return out


class LinesPlan:
    def __init__(self, ot):
        self.ot = ot
        self.notes = []
        self.plan = self.prof = self.body = None
        self.matches = {}          # 线的句柄 -> 认定的身份
        self.s_t = None
        self.frame = None

    def col(self, role, param=None):
        return {st: v[0] for (st, r, p), v in self.ot.cells.items() if r == role and p == param and v[0] is not None}

    def along(self, S, role, param=None):
        col = self.col(role, param)
        return np.array([col[s] if s in col else np.nan for s in S], float)

    def ship(self, view, X, Y):
        """图纸坐标（当前坐标架）→ 船体坐标（以型值表的数字为单位）：x 自 0 号站向船首，y 半宽，z 自基线向上。view 取 plan、prof。"""
        X, Y = np.asarray(X, float), np.asarray(Y, float)
        x = (X - self.lattice.x0) / self.lattice.d
        base = self.plan if view == "plan" else self.prof
        return x, base["sign"] * (Y - base["y"]) / self.s_t


def strength(lp):
    """一个坐标架里的结果有多可信：三个视图里一共认出了多少条线、对上了多少个剖面。"""
    n = (lp.plan["n"] if lp.plan else 0) + (lp.prof["n"] if lp.prof else 0)
    n += sum(b["n"] for b in lp.body.values()) if lp.body else 0
    return n


def strong(lp):
    """结果够不够硬：半宽水线图至少认出 6 条线、纵剖面图至少 2 条、横剖线图左右两半各至少对上 3 个站号。"""
    return (lp.plan is not None and lp.prof is not None and lp.body is not None and len(lp.body) == 2
            and lp.plan["n"] >= 6 and lp.prof["n"] >= 2 and min(b["n"] for b in lp.body.values()) >= 3)


def analyze(ot, d, frames=(0, 90, 180, 270)):
    """主入口：给一张已解释的型值表和一整张图，找出三个视图的坐标架并给曲线认身份。
    四个坐标架里依次试；哪个的结果够硬就用它，否则四个都试完取认出线最多的。"""
    best, best_n = None, -1
    for frame in frames:
        lp = _analyze_in_frame(ot, d, frame)
        if strong(lp):
            return lp
        if strength(lp) > best_n:
            best, best_n = lp, strength(lp)
    if best is not None:
        best.notes.append(f"四个坐标架里最好的是 {best.frame} 度，但结果不够硬（认出 {best_n} 条）。")
    return best


def _analyze_in_frame(ot, d, frame):
    fd = framed(d, frame)
    lp = LinesPlan(ot); lp.frame = frame; lp.fd = fd
    S = np.array(ot.stations())
    lats = find_lattices(fd, S)
    if not lats:
        lp.notes.append(f"[坐标架 {frame} 度] 没有找到等间距的站线格。")
        return lp
    # 型值表的矩形，换到当前坐标架里（表和视图可能转得不一样）
    tf = ot.t.frame
    rot = FRAMES[(frame - tf) % 360]
    corners = [rot(x, y) for x in (ot.t.cols[0], ot.t.cols[-1]) for y in (ot.t.rows[0], ot.t.rows[-1])]     # cols、rows 本来就在找表的坐标架里
    exclude = [(min(c[0] for c in corners), max(c[0] for c in corners), min(c[1] for c in corners), max(c[1] for c in corners))]
    best = None
    for lat in lats:
        S0 = sorted(lat.matched)
        lo, hi = sorted((float(lat.x(S0[0])), float(lat.x(S0[-1]))))
        span = hi - lo
        grid_y = [y for y, x0, x1, h in fd.hlines if min(x1, hi + 0.05 * span) - max(x0, lo - 0.05 * span) >= 0.9 * (span * 1.1)]
        grid_y = [g["v"] for g in cluster(grid_y, 0.01 * fd.scale)]
        curves = collect_curves(fd, lat, grid_y, exclude)
        sx = lat.x(S)
        Y = np.array([c.at_x(sx) for c in curves])
        plan_cols = [("bl", None, lp.along(S, "bl"))] + [("wl", z, lp.along(S, "wl", z)) for z in sorted({p for (st, r, p) in ot.cells if r == "wl" and p is not None})] + [("deck_y", None, lp.along(S, "deck_y"))]
        deck_y, deck_z = lp.along(S, "deck_y"), lp.along(S, "deck_z")
        ph = frame_candidates(Y, curves, grid_y, deck_y, plan_cols, S)
        for h in ph[:3]:                                   # 半宽水线图的前三名各试一次纵剖面图，取两者合计认出最多的
            plan = h
            Bmax = plan["s_t"] * np.nanmax(deck_y)
            lo_p, hi_p = sorted((plan["y"], plan["y"] + plan["sign"] * Bmax * 1.05))
            rest = [i for i, c in enumerate(curves) if not (c.ymin >= lo_p - 1e-6 and c.ymax <= hi_p + 1e-6)]
            prof_cols = [("bottom", None, lp.along(S, "bottom"))] + [("buttock", b, lp.along(S, "buttock", b)) for b in sorted({p for (st, r, p) in ot.cells if r == "buttock" and p is not None})] + [("deck_z", None, deck_z)]
            prh = frame_candidates(Y[rest], [curves[i] for i in rest], [y for y in grid_y if y != plan["y"]], deck_z, prof_cols, S, s_fixed=plan["s_t"])
            if not prh:
                continue
            prof = prh[0]
            score = plan["n"] + prof["n"]
            if best is None or score > best[0]:
                best = (score, lat, grid_y, curves, plan, prof, rest, ph, prh)
    if best is None:
        lp.notes.append(f"[坐标架 {frame} 度] 找到了站线格，但没有一对长横线能让半宽水线图、纵剖面图的曲线同时对上型值表。")
        return lp
    _, lp.lattice, lp.grid_y, lp.curves, lp.plan, lp.prof, rest, lp.plan_all, lp.prof_all = best
    lp.s_t = lp.plan["s_t"]
    for m in lp.plan["matches"]:
        if m["ok"]:
            lp.matches[lp.curves[m["ci"]].handle] = dict(view="plan", role=m["role"], param=m["param"], resid=m["resid"], n=m["n"], names=m["names"])
    for m in lp.prof["matches"]:
        if m["ok"]:
            lp.matches[lp.curves[rest[m["ci"]]].handle] = dict(view="prof", role=m["role"], param=m["param"], resid=m["resid"], n=m["n"], names=m["names"])
    # ---------- 横剖线图 ----------
    plan, prof = lp.plan, lp.prof
    Bmax = lp.s_t * np.nanmax(lp.along(S, "deck_y")); Hmax = lp.s_t * np.nanmax(deck_z)
    in_band = lambda c, y0, dy: (lambda lo_, hi_: c.ymin >= lo_ - 1e-6 and c.ymax <= hi_ + 1e-6)(*sorted((y0, y0 + dy)))
    side = [c for c in lp.curves if c.handle in lp.matches]                 # 已经认出的半宽水线图、纵剖面图的线
    sx_min = min([c.xmin for c in side] + [float(lp.lattice.x(S[0]))])
    sx_max = max([c.xmax for c in side] + [float(lp.lattice.x(S[-1]))])
    # 候选的剖面：两条带（半宽水线图、纵剖面图的高度范围）都不在的曲线；或者在带里、但整个落在侧视图已认出的那些线的前后之外的
    # （横剖面图紧挨着纵剖面图画的时候，它的高度范围和纵剖面图重合，光看高度分不出来）
    body_curves = [c for c in lp.curves if c.handle not in lp.matches
                   and (c.xmin > sx_max + 1e-6 or c.xmax < sx_min - 1e-6
                        or (not in_band(c, plan["y"], plan["sign"] * Bmax * 1.15) and not in_band(c, prof["y"], prof["sign"] * Hmax * 1.15)))]
    wl = sorted({p for (st, r, p) in ot.cells if r == "wl" and p is not None})
    def tv(s, z):
        c = ot.get(s, "wl", z)
        return c[0] if c and c[0] is not None else np.nan
    tbl = np.array([[tv(s, z) for z in wl] for s in S]) * lp.s_t
    xs_all = [g["v"] for g in cluster([x for x, ya, yb, h in fd.vlines if yb - ya > 2 * fd.scale], 0.01 * fd.scale)]
    ys_all = sorted(set(lp.grid_y) | {y for y, x0, x1, h in fd.hlines if x1 - x0 > 2 * fd.scale})
    best = {}
    for sg in (1, -1):                                          # 半宽在中线的哪一侧
        for sz in (1, -1):                                      # 高度朝图纸的哪个方向涨（图可能上下颠倒）
            scored = []
            for ybb in ys_all:
                hbs = []
                for c in body_curves:
                    lo_z, hi_z = sorted((ybb - 0.1 * Hmax * sz, ybb + 1.25 * Hmax * sz))
                    if c.ymin < lo_z or c.ymax > hi_z:
                        continue
                    xs = c.at_y(ybb + sz * lp.s_t * np.array(wl))
                    if np.sum(np.isfinite(xs)) >= 2:
                        hbs.append((c, xs))
                if not hbs:
                    continue
                for xc in xs_all:
                    rows = []
                    for c, xs in hbs:
                        v = sg * (xs - xc)[None, :] - tbl
                        fin = np.sum(np.isfinite(v), axis=1)
                        err = np.full(len(v), np.inf)
                        if np.any(fin >= 2):
                            with np.errstate(all="ignore"):
                                # 用平均残差而不是中位数：剖面大半是直舷（各条水线的半宽相同），中位数几乎总是 0，分不出相邻的站
                                err[fin >= 2] = np.nanmean(np.abs(v[fin >= 2]), axis=1)
                        k = int(np.argmin(err))
                        if err[k] < 0.006 * Bmax:
                            rows.append((float(err[k]), k, c.handle))
                    if rows:                                            # 一个站号只留对得最好的一条曲线
                        keep = {}
                        for e, k, h in sorted(rows):
                            keep.setdefault(k, (e, k, h))
                        rows = list(keep.values())
                        hit = {k for _, k, _ in rows}
                        scored.append((len(hit), -sum(e for e, _, _ in rows), xc, ybb, sz, rows))
            if scored:
                scored.sort(reverse=True)
                cnt, neg, xc, ybb, sz, rows = scored[0]
                if cnt >= 2 and (sg not in best or (cnt, neg) > (best[sg]["n"], -best[sg]["resid"] * Bmax * len(best[sg]["rows"]))):   # 两个高度方向里取对上站号多的
                    best[sg] = dict(x=float(xc), y=float(ybb), zsign=sz, n=cnt, stations=sorted({float(S[k]) for _, k, _ in rows}),
                                    handles=sorted({h for _, _, h in rows}), resid=float(-neg / len(rows)) / Bmax,
                                    rows=[(float(S[k]), h, round(float(e) / Bmax, 5)) for e, k, h in rows])
    lp.body = best or None
    lp.body_curves = body_curves
    if not best:
        lp.notes.append("横剖线图：没有找到能让剖面曲线与型值表行对上的中线、基线。")
    return lp


# ---------------- 比例与单位的证据 ----------------

P_INSUNITS = {1: "inch", 2: "feet", 4: "mm", 5: "cm", 6: "m"}
P_LABEL_NAMES = ("站距", "船宽", "型宽", "总长", "最大船长", "船长", "型深", "两柱间长", "垂线间长", "最大梁拱", "梁拱", "艏舷弧", "艉舷弧")
P_VALUE = re.compile(r"^(\d+(?:\.\d+)?)\s*(mm|cm|m|米|毫米|厘米)?$", re.I)
TO_M = {"mm": 0.001, "毫米": 0.001, "cm": 0.01, "厘米": 0.01, "m": 1.0, "米": 1.0, "inch": 0.0254, "feet": 0.3048}


def _g(t, k):
    return t[k] if isinstance(t, dict) else getattr(t, k)


def pair_labels(texts, labels=P_LABEL_NAMES):
    """“项目:”文字与同一行里的“数值”文字配对。返回 [(项目, 数值, 单位或 None, (项目的句柄, 数值的句柄))]。
    项目和数值通常是分开的两个文字，数值紧跟在项目右边；整张图左右镜像过以后数值在项目左边，所以两种读法各配一遍，取配得多的一种。
    写在同一个文字里的（“型深:4.68m”）也能认。"""
    names = sorted(labels, key=len, reverse=True)
    alt = "|".join(re.escape(n) for n in names)
    one = re.compile(r"^(" + alt + r")[:：=]*(\d+(?:\.\d+)?)\s*(mm|cm|m|米|毫米|厘米)?$", re.I)
    lab = re.compile(r"^(?:" + alt + r")[:：]?$")
    out, labs, vals = [], [], []
    for t in texts:
        s = _g(t, "text").replace(" ", "")
        m = one.match(s)
        if m:
            unit = m.group(3).lower() if m.group(3) else None
            out.append((m.group(1), float(m.group(2)), {"米": "m", "毫米": "mm", "厘米": "cm"}.get(unit, unit), (_g(t, "handle"),) * 2))
        elif lab.match(s):
            labs.append(t)
        elif P_VALUE.match(s):
            vals.append(t)
    rows = []
    for a in sorted(labs, key=lambda t: _g(t, "y")):                 # 同一行：上下相差不到一个字高
        if rows and abs(_g(a, "y") - rows[-1][0]) <= 0.8 * max(_g(a, "h"), rows[-1][1]):
            rows[-1][2].append(a); rows[-1][0] = np.mean([_g(t, "y") for t in rows[-1][2]]); rows[-1][1] = max(rows[-1][1], _g(a, "h"))
        else:
            rows.append([_g(a, "y"), _g(a, "h"), [a]])
    pairs = {1: [], -1: []}
    for y0, h, members in rows:
        cand = [v for v in vals if abs(_g(v, "y") - y0) <= 0.8 * h]
        order = sorted(members, key=lambda t: _g(t, "x"))
        for i, a in enumerate(order):
            for sgn in (1, -1):                                       # 1：数值在项目右边；-1：数值在项目左边（镜像图）
                xa = _g(a, "x")
                bound = _g(order[i + sgn], "x") if 0 <= i + sgn < len(order) else sgn * np.inf
                hit = [v for v in cand if (xa < _g(v, "x") < bound if sgn > 0 else bound < _g(v, "x") < xa)]
                if hit:
                    key = (lambda v: _g(v, "x")) if sgn > 0 else (lambda v: -_g(v, "x"))
                    pairs[sgn].append((a, min(hit, key=key)))
    sgn = 1 if len(pairs[1]) >= len(pairs[-1]) else -1
    for a, b in pairs[sgn]:
        mv = P_VALUE.match(_g(b, "text").replace(" ", ""))
        unit = mv.group(2).lower() if mv.group(2) else None
        out.append((lab.match(_g(a, "text").replace(" ", "")).group(0).rstrip(":："), float(mv.group(1)),
                    {"米": "m", "毫米": "mm", "厘米": "cm"}.get(unit, unit), (_g(a, "handle"), _g(b, "handle"))))
    return out


def unit_evidence(d, lp):
    """收集“图纸单位是多少米”的证据，每条给出由它算出的“每米有多少图纸单位”；并说明这些证据是否一致。"""
    ev = []
    ins = d.doc.header.get("$INSUNITS")
    if P_INSUNITS.get(ins):
        ev.append(dict(source="DXF 头 $INSUNITS", raw=f"{ins}（{P_INSUNITS[ins]}）", units_per_m=1 / TO_M[P_INSUNITS[ins]], handle=None))
    S = lp.ot.stations()
    deck = lp.col("deck_y")
    for name, val, unit, h in pair_labels(d.texts):
        if not unit:
            ev.append(dict(source=f"图上文字“{name}”", raw=f"{val}（没写单位，不能单独定单位）", units_per_m=None, handle=h)); continue
        m = val * TO_M[unit]
        if name == "站距":
            ev.append(dict(source="图上文字“站距” 对 站线格间距", raw=f"{name} {val}{unit}；站线格每站 {abs(lp.lattice.d):.2f} 图纸单位", units_per_m=abs(lp.lattice.d) / m, handle=h))
        elif name in ("船宽", "型宽"):
            ev.append(dict(source=f"图上文字“{name}” 对 型值表最大甲板半宽 × 2", raw=f"{name} {val}{unit}；型值表最大半宽 {max(deck.values()):g}", units_per_m=2 * lp.s_t * max(deck.values()) / m, handle=h))
        elif name in ("船长", "两柱间长", "垂线间长"):
            ev.append(dict(source=f"图上文字“{name}” 对 站线格总长", raw=f"{name} {val}{unit}；站线格 0–{max(S):g} 号站", units_per_m=abs(lp.lattice.d) * max(S) / m, handle=h))
    pairs = [(float(dm["text"]), dm["measurement"]) for dm in d.dims if dm["text"] and is_number(dm["text"]) and dm["measurement"]]
    if pairs:
        r = np.array([a / b for a, b in pairs if b])
        ev.append(dict(source="尺寸标注：标注写的数 ÷ 图上量的数", raw=f"{len(r)} 个，中位数 {np.median(r):.4f}，{int(np.sum(np.abs(r / np.median(r) - 1) < 0.01))} 个与中位数相差不到 1%（只说明标注写的就是图纸单位，不说明是多少米）", units_per_m=None, handle=None))
    vals = [e["units_per_m"] for e in ev if e.get("units_per_m")]
    k = float(np.median(vals)) if vals else None
    agree = sum(1 for v in vals if abs(v / k - 1) < 0.01) if vals else 0
    return dict(units_per_m=k, agree=f"{agree}/{len(vals)} 条带单位的证据一致", table_per_drawing=lp.s_t, evidence=ev)
