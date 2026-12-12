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
import math
import re
from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from .dxfio import cluster
from .table import STATION, UNKNOWN, frame_fn, frames_of, is_number, station_positions_of

MATCH_TOL = 0.006          # “认出来了”的门槛：残差（相对这一列的最大值）不到 0.6%
MATCH_MARGIN = 1.8         # 第二像的残差至少是最像的 1.8 倍，才算认得有把握
MATCH_GAP = 0.004          # 或者第二像比最像的至少远这么多（相对型值表数字的最大值）
SEED_MERGE = 0.01          # 型值表里没有参照列时：两条线（或尺寸证据）给出的比例相差不到这么多，并成一个候选
SEED_CAP = 16              # 同上：每个候选基准线至多试这么多比例候选
OUTER_OVERLAP = 0.5        # 侧视图里“最外面一条线”：前后与站线格至少重叠它自己长度的这么多，才算这个视图里的线
OUTER_LIMIT = 1.5          # 它离基准线不超过型值表这个视图里最大数的这么多倍；更远的多半是别的视图
ASYM_TOL = 0.005           # 两舷的线对不对得上（T33）：另一侧的线镜像以后，离这一侧的线不超过型宽最大值（半宽）的这么多
ASYM_SHARE = 0.9           # 同上：一条线上至少这么多比例的点对得上才算两舷一致；对得上的不到这么多，是明确的非对称证据
ASYM_PAIR = 5              # 另一侧的线像不像船体线：至少 ASYM_PAIR_SHARE 的点离这一侧的线不超过 ASYM_TOL 的这么多倍，才拿它判两舷；更远的多半是图框、标题栏
ASYM_PAIR_SHARE = 0.5      # 同上：至少这么多比例
ASYM_BAND = 1.03           # 另一侧的线离中线不超过型宽最大值的这么多倍；更远的不看（图框、标题栏多半在外面）
ASYM_SPAN = 3              # 另一侧的线像不像船体线（不靠对得上的另一种情形）：前后至少跨这么多倍站距，并且往首（尾）收向中线
ASYM_CONVERGE = 0.3        # 同上“收向中线”：近端离中线不超过远端的这么多倍，远端又至少离中线型宽最大值的这么多倍
ASYM_XTOL = 0.1             # 同上（第三种情形）：前后两端的纵向位置都和这一侧某条船体线相差不到这么多倍站距——是同一条线的另一舷那一段
ASYM_SAMPLES = 400         # 判两舷时每条线上最多取这么多点（分辨率，不是门槛）


@dataclass
class Framed:
    """把整张图的线、曲线、文字换到某个坐标架里以后的样子（只含后面算法要用的几类）。"""
    frame: float          # 把图纸转了多少度（0/90/180/270，或者图斜着画时量出来的角度）
    hlines: list          # (y, x起, x止, 句柄)
    vlines: list          # (x, y起, y止, 句柄)
    dlines: list          # (a, b, 句柄)
    curves: list          # dict(pts, handle, type)
    texts: list           # dict(x, y, h, rot, text, handle)
    scale: float


def framed(d, frame):
    f = frame_fn(frame)
    if frame == 0:
        return Framed(0, list(d.hlines), list(d.vlines), list(d.dlines), d.curves,
                      [dict(x=t.x, y=t.y, h=t.h, rot=t.rot, text=t.text, handle=t.handle) for t in d.texts], d.scale)
    segs = [((xa, y), (xb, y), h) for y, xa, xb, h in d.hlines] + [((x, ya), (x, yb), h) for x, ya, yb, h in d.vlines]
    if frame not in (0, 90, 180, 270):        # 图整体斜着画的：原来按“斜线”记下的那些才是它的横线、竖线
        segs += [(a, b, h) for a, b, h in d.dlines]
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
                  [dict(x=f(t.x, t.y)[0], y=f(t.x, t.y)[1], h=t.h, rot=(t.rot + frame) % 360, text=t.text, handle=t.handle) for t in d.texts],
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
        xs = np.atleast_1d(np.asarray(xs, float))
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
    # 多段线里横平竖直的段（记号里带 #）不再单独收：整条多段线已经收进来了；再收一小段的话，按句柄查曲线时查到的是那一小段
    piece = lambda h: isinstance(h, str) and "#" in h          # 没有句柄的线（表格的行线、列线是读表时补的）记号是空的
    cs += [Curve([[x, ya], [x, yb]], h, "LINE") for x, ya, yb, h in fd.vlines if not piece(h) and all(abs(x - g) > 0.01 * fd.scale for g in grid_x)]
    cs += [Curve([[x0, y], [x1, y]], h, "LINE") for y, x0, x1, h in fd.hlines if not piece(h) and not any(abs(y - g) < 1e-6 for g in grid_y)]
    cs += [Curve([a, b], h, "LINE") for a, b, h in fd.dlines]
    return [c for c in cs if c.xmax >= xa and c.xmin <= xb and not in_excl(c) and c.len > 0.3 * fd.scale]


def _largest_number(cols):
    """各列型值表数字里绝对值最大的一个（型值表的单位）；一列可用的数都没有时是 nan。"""
    every = np.concatenate([np.asarray(c[2], float) for c in cols]) if cols else np.array([np.nan])
    return float(np.nanmax(np.abs(every))) if np.isfinite(every).any() else float("nan")


def _prepare(cols, ref, res):
    """把“沿站号的型值表数字”整理成比较用的列。数值完全相同的列并成一列（认出后几个名字都算）。
    返回 (各列, 列的字典, 分母, 型值表数字的最大值, 容差)。"""
    ref = np.asarray(ref, float)
    good_ref = np.isfinite(ref) & (ref != 0)
    refmax = float(np.nanmax(np.abs(np.where(good_ref, ref, np.nan)))) if good_ref.any() else _largest_number(cols)   # 型值表数字的最大值（型值表的单位）
    tol = MATCH_TOL + 0.5 * res / refmax                                   # 表里的数取整到末一位，多留半个末位；各列都没有可用的数时是 nan：谁都对不上
    merged, seen = [], {}
    for role, param, col in cols:
        k = tuple(np.round(np.nan_to_num(np.asarray(col, float), nan=-1e9), 3))
        if k in seen:
            seen[k][2].append((role, param))
        else:
            seen[k] = [np.asarray(col, float), None, [(role, param)]]
            merged.append(seen[k])
    cols = [(names[0][0], names[0][1], arr, names) for arr, _, names in merged]
    colmap = {(role, param): np.asarray(col, float) for role, param, col, names in cols}
    return cols, colmap, good_ref, refmax, tol


def match_curves(Vn, has, curves, cols, colmap, refmax, tol, res=1.0, prec=0.0):
    """按一个比例把每条曲线与每一列比。Vn[曲线, 站] 是各曲线在各站号处的读数除以比例（已经是型值表的单位）；res 是型值表数字的末一位；
    prec 是一个图纸单位等于型值表的多少个数（图纸的精度换到表里的数）。
    每条曲线给出最像的一列、残差（相对型值表数字的最大值）、数值相同的那几个名字、第二像，以及认没认出。"""
    best = []
    for ci in range(len(curves)):
        res_ = []
        for role, param, col, names in cols:
            m = has[ci] & np.isfinite(col)
            if m.sum() < 2:
                continue
            # 用平均残差而不是中位数：两条线大半站号重合、只有两三个站号差二三十毫米时，中位数是 0，分不出来
            e = float(np.mean(np.abs(Vn[ci][m] - col[m]))) / refmax
            res_.append((e, role, param, int(m.sum()), names, m))
        if res_:
            res_.sort(key=lambda r: r[0])
            best.append((ci, res_))
    prim = {}                                   # 各列分别是哪些曲线最像的列（残差在门槛以内的才算，对不上任何一列的线不占列）：{(含义, 参数): [(曲线, 经过的站)]}

    def apart(ci, m0, key):
        """把 key 当最像的列的别的曲线，与这条线在共同经过的站上分得开（读数差到 3 个图纸单位以外）。
        分得开，说明 key 是那一条线的（表里的数取整到厘米、分米时两列的数可以一样，图上却是两条线），不并给这一条。"""
        return any(cj != ci and (m0 & mj).sum() >= 2 and float(np.nanmax(np.abs(Vn[ci][m0 & mj] - Vn[cj][m0 & mj]))) > 3.0 * prec
                   for cj, mj in prim.get(key, ()))

    for ci, res_ in best:
        if res_[0][0] < tol:                    # 哪一列都对不上的线（残差比门槛大几百倍）最像的那一列只是碰巧：它不占这一列，不然会把别的线并进同一身份的路堵死
            for r2, p2 in res_[0][4]:
                prim.setdefault((r2, p2), []).append((ci, res_[0][5]))
    matches = []
    for ci, res_ in best:
        e, role, param, k, names, m0 = res_[0]
        col0 = colmap[(role, param)]
        names, second, far = list(names), None, False
        for e2, role2, param2, k2, names2, m2 in res_[1:]:
            # 在这条线经过的站号上，数值与最像的那列相同（或只差表里数字的末一位）的列也算同一个身份
            # （例如船尾的船底线和最靠中线的纵剖线是同一条线，两列在那里数值一样）；数值不同的列里最像的才是“第二像”。
            # 但这条线离那一列的数不能超过半个末位加图纸的精度，而且那一列如果另有一条与它分得开的线，就不算
            both = m0 & m2
            # 这里比的是型值表的数字（型值表的单位），容差也要按型值表的数字取；按图纸单位取的话，表里的数是厘米时容差就大了十倍
            if both.sum() >= 2 and np.all(np.abs(colmap[(role2, param2)][both] - col0[both]) <= max(0.001 * refmax, res)) \
               and np.all(np.abs(Vn[ci][both] - colmap[(role2, param2)][both]) <= 0.5 * res + 3.0 * prec) \
               and not any(apart(ci, m0, key) for key in names2):
                names += names2
            else:
                second = e2
                # 第二像那一列解释不了这条线：有的站上读数离它的数超过半个末位加图纸的精度（最像的那列每个站都在半个末位加图纸的精度以内）
                far = bool(np.any(np.abs(Vn[ci][m2] - colmap[(role2, param2)][m2]) > 0.5 * res + 5.0 * prec)) and \
                    bool(np.all(np.abs(Vn[ci][m0] - col0[m0]) <= 0.5 * res + 3.0 * prec))
                break
        # 第二像只比最像的差一点点（两列本来就近乎同一条线）时，比值分不出高下，改看差出的绝对量；
        # 表里的数取整到厘米、分米时最像的那列自己也有取整带来的残差，比值和差量都小，这时看两列的残差在图上差得到 5 个图纸单位以外
        ok = e < tol and (second is None or second / max(e, 1e-12) >= MATCH_MARGIN or second - e >= max(MATCH_GAP, 5.0 * prec / refmax)
                          or (second is not None and far))
        matches.append(dict(ci=ci, role=role, param=param, resid=e, second=second, ok=bool(ok), n=k, names=names, mask=m0))
    _reassign(matches, Vn, has, curves, cols, colmap, refmax, tol, res, prec)
    return matches


def _reassign(matches, Vn, has, curves, cols, colmap, refmax, tol, res, prec):
    """同一类的线（各条水线、各条纵剖线）放在一起一一对应，再看哪些线其实认得出。
    表里的数取整到厘米、分米时，相邻两列的数在多数站上一样，单看一条线，它对两列的残差差不多，分不出是哪一列；
    但同一范围内同一类的线各占一列，把总残差最小的那个对应找出来：一条线对的正是它原来最像的那一列、它第二像的那一列另有一条线对上了，才算认出。
    只确认、不改派：对应的结果要是别的列，说明这张表粗得分不出这几条线，不硬认。互相不重叠的线（一条水线的前后两段）可以同占一列。"""
    try:
        from scipy.optimize import linear_sum_assignment
    except ImportError:
        return
    for role in ("wl", "buttock"):
        role_cols = [(r, p_) for r, p_, col, names in cols if r == role]
        cand = [m for m in matches if m["role"] == role and m["resid"] < tol]
        if not any(not m["ok"] for m in cand):
            continue
        groups = []                                             # 互相重叠的线才会抢同一列
        for m in cand:
            c = curves[m["ci"]]
            for g in groups:
                if any(not (c.xmax < curves[q["ci"]].xmin or c.xmin > curves[q["ci"]].xmax) for q in g):
                    g.append(m)
                    break
            else:
                groups.append([m])
        for g in groups:
            if all(m["ok"] for m in g):
                continue
            cost = np.full((len(g), len(role_cols)), 1.0)
            for i, m in enumerate(g):
                ci = m["ci"]
                for j, (r, p_) in enumerate(role_cols):
                    col = colmap[(r, p_)]
                    mm = has[ci] & np.isfinite(col)
                    if mm.sum() >= 2:
                        cost[i, j] = float(np.mean(np.abs(Vn[ci][mm] - col[mm]))) / refmax
                if m["ok"]:                                     # 已经认出的线占定它那一列
                    cost[i, :] = 1.0
                    cost[i, role_cols.index((m["role"], m["param"]))] = 0.0
            for i, j in zip(*linear_sum_assignment(cost)):
                m = g[i]
                # 只确认、不改派：一一对应的结果正是这条线原来最像的那一列（别的线占了它第二像的那一列）时才算认出；
                # 结果要是别的列，说明这张表粗得分不出这几条线，不硬认
                if not m["ok"] and cost[i, j] < tol and role_cols[j] == (m["role"], m["param"]):
                    m["ok"], m["second"], m["how"] = True, None, "一一对应"


def _regress(Vn, okm, colmap, refmax):
    """按已经认出的线和表里的数回归比例：返回“现在的比例该乘多少”。只用数值不小于最大值十分之一的点（表里的数取整到末一位，小数受取整的影响大）。"""
    num = den = 0.0
    for m in okm:
        col = colmap[(m["role"], m["param"])]
        mm = m["mask"] & np.isfinite(col) & (np.abs(col) >= 0.1 * refmax)
        if mm.any():
            num += float(np.sum(Vn[m["ci"]][mm] * col[mm]))
            den += float(np.sum(col[mm] ** 2))
    return num / den if den > 0 else None


def frame_candidates(Y, curves, ys_cand, ref, cols, S, s_fixed=None, res=1.0, snap=None, trace=None, snap_to=None):
    """对每条候选基准线、每个方向：先拿最外面的一列（甲板边线）拟合比例 s_t，再逐条曲线、逐列与型值表比。
    Y[曲线, 站] 是各曲线在各站号处的图纸纵坐标；ref、cols 都是“沿 S 的型值表数字”数组；res 是型值表数字的末一位（毫米表是 1，写成米的表是 0.001）。
    返回的假设按“认出的曲线解释了型值表里多少变化”从多到少排，其次才是认出的条数：
    平行中体里各条线都是直的，随便哪个比例都能对上某一条常数列，光数条数会被这种线骗过去；跟着表里的数一起变的线才是硬证据。
    snap：已经知道“每米多少图纸单位”时传进来，带单位的文字和站线格由此给出比例的候选（见 _seed_from_units）。
    snap_to：回归出来的比例取整时按“每米多少图纸单位”是谁——型值表的数的单位总是米的十分之一、百分之一……，回归出来的比例离 10 的整数次方不到 1.5% 时就取那个整数次方
    （表里的数取整到分米、厘米时，回归出来的比例会偏半个百分点）。不给时就是 snap。
    配准里这两个可以不是同一个（T36）：比例的候选按这个站线格假设自己换的单位给（_analyze_in_frame），取整仍按调用方给的全局那一个——
    以前配准成立的图，取整前后的比例和以前一步不差。
    trace：给一个列表时，每条候选基准线、每个方向各记一条——试了哪些比例、各认出几条、没留下候选的原因（配准失败时的诊断，不改这里的判断）。"""
    cols, colmap, good_ref, refmax, tol = _prepare(cols, ref, res)

    def score(matches):
        okm = [m for m in matches if m["ok"]]
        shape = 0.0                                             # 认出的曲线跟着表里的数变了多少（相对型值表数字的最大值）
        for m in okm:
            col = colmap[(m["role"], m["param"])][m["mask"]]
            if np.sum(np.isfinite(col)) >= 2:
                shape += float(np.ptp(col)) / refmax
        resid = float(np.mean([m["resid"] for m in okm])) if okm else None
        return okm, shape, resid

    def keep(y, sign, why, rows_, scales_, found, check=None):
        if trace is not None:
            rec = dict(y=float(y), sign=sign, reason=why, n_scale_rows=len(rows_), scales=[float(s) for s, *_ in scales_], n_matched=found)
            if check is not None:
                rec["rows_check"] = check                            # 一对候选都没有留下时，三个必要条件各过了多少（见 _row_counts）
            trace.append(rec)

    out = []
    for yc in ys_cand:
        for sign in (1, -1):
            V = sign * (Y - yc)                               # (曲线, 站)，图纸单位
            has = np.isfinite(V)
            if not np.any(has & (V >= -1e-6)):
                continue
            rows = []
            if good_ref.any():
                for ci in range(len(curves)):
                    m = has[ci] & good_ref & (V[ci] >= -1e-6)
                    if m.sum() >= 3 and np.all(V[ci][has[ci]] >= -1e-6):          # 整条线都在基准线的这一侧
                        r = V[ci][m] / ref[m]
                        with np.errstate(invalid="ignore", divide="ignore"):
                            rows.append((float(np.ptp(r) / np.median(r)), float(np.median(r)), int(m.sum())))
            else:
                rows = _seed_from_every_column(V, has, curves, cols)            # 型值表里没有参照列（没有甲板边线那一列）：每一条线、每一列都给出比例的候选
            check = _row_counts(V, has, cols) if (trace is not None and not rows and not good_ref.any()) else None
            if check is not None and not check["whole_side"]:
                # 这一面一条整条落在这一侧的曲线都没有：带单位的文字给出的比例再对，也没有线能按它认出来（和以前一样到此为止）
                keep(yc, sign, "基准线的这一侧有曲线，但没有一条整条落在这一侧、并且和型值表里印着数的一列对得上；带单位的文字和站线格也没给出比例", rows, [], [], check)
                continue
            rows.sort()
            scales = []                                             # 比例的候选：离散度小的线各自给出的比例，相近的（差不到 1%）并成一个
            for spread_, s_, n_ in rows:
                if np.isfinite(spread_) and spread_ <= 0.05 and s_ > 0 and not any(abs(s_ / c - 1) < 0.01 for c, *_ in scales):
                    scales.append((s_, spread_))                      # 离散度算不出（比例是 0 或 nan）的线不给出候选
            if not good_ref.any():                                     # 没有参照列：尺寸和单位的证据排在前面给出候选，至多试 SEED_CAP 个
                scales = _merge_scales(_seed_from_units(snap), scales)[:SEED_CAP]
                # 这一步排在“一对候选都没有”前面（T36）：带单位的文字和站线格是独立的比例来源，各条线自己对各列给不出比例时它照样给出候选。
                # 给出的候选和原来一样要过下面的关——纵剖面图要和半宽水线图的比例相近，按比例认出的曲线不少于两条；比例本身不算配准成立
            if not scales:
                why = ("基准线的这一侧有曲线，但没有一条整条落在这一侧、并且和型值表里印着数的一列对得上" if not rows
                       else "各条线给出的比例离散都超过门槛，或者比例是 0、算不出") + "；带单位的文字和站线格也没给出比例"
                keep(yc, sign, why, rows, [], [], check)
                continue
            tried = list(scales)                                     # 诊断：这一条基准线、这个方向考虑过的全部比例候选
            if s_fixed is not None:
                scales = [(s_fixed, scales[0][1])] if any(abs(s_fixed / c - 1) <= 0.05 for c, *_ in scales) else []
                if not scales:
                    keep(yc, sign, "没有一条线、也没有带单位的文字给出的比例和半宽水线图定下的比例相近（两个视图没有共同的比例）", rows, tried, [], check)
                    continue
            best = None
            found = []                                              # 诊断：每个候选比例各认出几条
            for s0, spread in scales:
                # 不能只信离散度最小的那一条线：平行中体里与甲板边线等比变化的线（例如平底边线）离散度是 0，给出的比例却是错的。
                # 每个候选比例都算一遍；认出以后再按“认出的线对表里的数”回归一次比例（表里的数取整到分米、厘米时，
                # 直线给出的比例会偏百分之一上下），最多回归两回，每回都按新比例重新认一遍。
                s_t = float(s0)
                for _ in range(3):
                    matches = match_curves(V / s_t, has, curves, cols, colmap, refmax, tol, res, prec=1.0 / s_t)
                    okm, _, _ = score(matches)
                    ratio = None if (s_fixed is not None or len(okm) < 2) else _regress(V / s_t, okm, colmap, refmax)
                    if ratio is None or abs(ratio - 1) < 1e-3 or abs(ratio - 1) > 0.05:
                        break
                    s_t = float(s_t * ratio)
                snap_to = snap if snap_to is None else snap_to
                if snap_to and s_t > 0:                            # 取整到十的整数次方，再按取整后的比例重新认一遍
                    e10 = round(math.log10(s_t / snap_to))
                    if abs(s_t / (snap_to * 10.0 ** e10) - 1) <= 0.015:
                        s_t = float(snap_to * 10.0 ** e10)
                        matches = match_curves(V / s_t, has, curves, cols, colmap, refmax, tol, res, prec=1.0 / s_t)
                okm, shape, resid = score(matches)
                found.append(len(okm))
                if len(okm) >= 2 and (best is None or (shape, len(okm), -resid) > (best["shape"], best["n"], -best["resid"])):
                    best = dict(y=float(yc), sign=sign, s_t=s_t, n=len(okm), shape=shape, spread=spread, resid=resid, matches=matches)
            if best is not None:
                out.append(best)
            else:
                keep(yc, sign, "按每个候选比例认，认出的曲线都不到两条", rows, scales, found, check)
    out.sort(key=lambda h: (-h["shape"], -h["n"], h["resid"]))
    return out


def _row_counts(V, has, cols):
    """诊断用：型值表里没有参照列、一对比例候选都没有留下时，_seed_from_every_column 的三个必要条件各过了多少——
    整条落在基准线这一侧的曲线有几条；这样的曲线和某一列在三个以上的站上都有非零的数的有几对；配对里这一列各站的数不全相同的有几对；
    另外记下拿来比的列有几列、其中在三个以上的站上印着非零的数的有几列。只数一遍已经算出来的东西，不参与任何判断。"""
    side = [ci for ci in range(len(V)) if np.all(V[ci][has[ci]] >= -1e-6)]
    nz = [np.isfinite(col) & (col != 0) for role, param, col, names in cols]
    common = [(ci, j) for ci in side for j in range(len(cols)) if int((has[ci] & nz[j]).sum()) >= 3]
    return dict(curves=len(V), whole_side=len(side), cols=len(cols), cols_with_3_nonzero=sum(int(c.sum()) >= 3 for c in nz),
                pairs_ge3=len(common), pairs_varying=sum(1 for ci, j in common if np.ptp(cols[j][2][has[ci] & nz[j]]) > 0))


def _seed_from_every_column(V, has, curves, cols):
    """型值表里没有参照列（没有甲板边线那一列）时，比例的候选从哪里来：每一条曲线、每一列都可以给出——
    曲线整条在基准线的这一侧、在至少 3 个站上这一列印着数、各站“读数 ÷ 这一列的数”几乎不变时，这个比值就是一个候选
    （离散不到 5%，和有参照列时一样，在 frame_candidates 里筛）。这一列各站的数必须不全相同：常数列对上任何一条平行线，给出的比例是任意的。
    候选对不对不由这里判断：每个候选都回到 frame_candidates 里逐条曲线对全部列核，对上的多、跟着表里的数变的才留。"""
    rows = []
    for ci in range(len(curves)):
        if not np.all(V[ci][has[ci]] >= -1e-6):
            continue
        for role, param, col, names in cols:
            m = has[ci] & np.isfinite(col) & (col != 0) & (V[ci] >= -1e-6)
            if m.sum() >= 3 and np.ptp(col[m]) > 0:
                r = V[ci][m] / col[m]
                with np.errstate(invalid="ignore", divide="ignore"):
                    rows.append((float(np.ptp(r) / np.median(r)), float(np.median(r)), int(m.sum())))
    return rows


def _seed_from_units(snap):
    """图上带单位的尺寸文字（站距、纵向位置）和站线格给出的“每米多少图纸单位”（见 provisional_units）换出的比例候选：
    型值表的数按米、分米、厘米、毫米算各一个。拿不到时是空列表。"""
    return [(float(snap * 10.0 ** -j), None) for j in range(4)] if snap else []


def _merge_scales(first, second):
    """把两组比例候选并在一起（前面的在前），相差不到 SEED_MERGE 的不重复加。"""
    out = []
    for s_, spread in list(first) + list(second):
        if s_ > 0 and np.isfinite(s_) and not any(abs(s_ / c - 1) < SEED_MERGE for c, *_ in out):
            out.append((s_, spread))
    return out


def view_height(lp, S, view, s_t):
    """一个侧视图从基准线量起有多高（图纸单位）。有甲板边线那一列时就是它：半宽水线图是甲板边线半宽的最大值，纵剖面图是甲板边线高度的最大值。
    没有这一列时取这个视图里其余各列（水线、平底边线；船底、纵剖线）数字的最大值——这只是型值表已经给出数的范围：
    图上画到哪儿（甲板边线在不在、在多高）不由它定，最高的水线也不当作甲板边线。"""
    deck = lp.along(S, "deck_y" if view == "plan" else "deck_z")
    with np.errstate(invalid="ignore"):
        if np.isfinite(deck).any():
            return float(s_t * np.nanmax(deck))
    roles = ("wl", "bl") if view == "plan" else ("buttock", "bottom")
    nums = [v[0] for (st, r, p), v in lp.ot.cells.items() if r in roles and v[0] is not None]
    return float(s_t * max(nums)) if nums else float("nan")


def _outer_line(lp, S, view="plan"):
    """一个侧视图里“最外面一条线”离基准线多远（图纸单位）：只看前后与站线格重叠（不到它自己长度的 OUTER_OVERLAP 的不算，那是别的视图）、
    整个落在基准线正侧的曲线；离基准线比型值表这个视图里最大的数（换成图纸单位）还远的，只收到它的 OUTER_LIMIT 倍为止。
    量不出来返回 None。认出身份的线和没认出的都算：没认出的那条是不是甲板边线，这里不判断。"""
    base = lp.plan if view == "plan" else lp.prof
    if base is None or getattr(lp, "lattice", None) is None or not len(S):
        return None
    limit = view_height(lp, S, view, lp.s_t) * OUTER_LIMIT
    best = None
    for c in lp.curves:
        over = min(c.xmax, lp.lattice.x(S[-1])) - max(c.xmin, lp.lattice.x(S[0]))
        if c.xmax <= c.xmin or over < OUTER_OVERLAP * (c.xmax - c.xmin):
            continue
        near = base["sign"] * ((c.ymin if base["sign"] > 0 else c.ymax) - base["y"])
        far = base["sign"] * ((c.ymax if base["sign"] > 0 else c.ymin) - base["y"])
        if near < -1e-6 or far <= 0 or (np.isfinite(limit) and far > limit):
            continue
        best = far if best is None else max(best, far)
    return best


def plan_breadth_drawn(lp):
    """半宽水线图里最外面一条线的宽度（图纸单位，离中线的距离 × 2）；量不出来返回 None。见 _outer_line。"""
    far = _outer_line(lp, np.array(lp.ot.stations()), "plan")
    return None if far is None else 2.0 * far


def _breadth_corroboration(name, val, unit, m, drawn, ev, h):
    """型值表里没有甲板边线半宽这一列时，图上带单位的“船宽／型宽”怎么用：半宽水线图里最外面一条线的宽度 ÷ 这个数只是一个下限——
    最外面的线未必到型宽（只画了水线、没有画甲板边线时就不够宽）。所以它不单独定单位：和已经有的带单位的证据（站距、纵向位置、文件头）
    相符才算一条旁证；不相符的记下来，不算冲突（同 unit_evidence 里没写单位的数的处理）。"""
    if not drawn or not m:
        return [dict(source=f"图上文字“{name}”", raw=f"{name} {val}{unit}；型值表里没有甲板边线半宽这一列，半宽水线图里最外面一条线也量不出来，这个数没有用", units_per_m=None, handle=h)]
    k = drawn / m
    known = [e["units_per_m"] for e in ev if e.get("units_per_m")]
    if known and any(abs(k / kk - 1) < 0.01 for kk in known):
        return [dict(source=f"图上文字“{name}” 对 半宽水线图里最外面一条线的宽度（旁证）", handle=h, units_per_m=k,
                     raw=f"{name} {val}{unit}；图上最外面一条线离中线 {drawn / 2:.2f} 图纸单位，按它算每米 {k:.4g} 个图纸单位，和已有的带单位的证据相符")]
    return [dict(source=f"图上文字“{name}” 对 半宽水线图里最外面一条线的宽度", handle=h, units_per_m=None,
                 raw=f"{name} {val}{unit}；图上最外面一条线离中线 {drawn / 2:.2f} 图纸单位，按它算每米 {k:.4g} 个图纸单位"
                     + ("，和已有的证据不相符：最外面的线多半不到型宽（例如只画了水线），不采用" if known else "；没有别的带单位的证据可核，不单独采用"))]


def _drawn_body_height(lp, S, body_curves):
    """横剖线图里画出来的剖面有多高（图纸单位）。型值表里没有甲板边线高度一列时用它：候选曲线里前后宽度不超过型值表半宽最大数的 OUTER_LIMIT 倍的
    （剖面再宽也宽不过船宽：图框、贯全图的线不算），并且不是竖线的（横剖线图的中线也是竖线），取它们高度里“有伴”的最大值——
    至少有两条的高度不比它的一半矮。孤零零一条特别高的线（别的线上掉下来的一段）撑不起“型深”。没有这样的曲线时是 nan。"""
    limit = view_height(lp, S, "plan", lp.s_t) * OUTER_LIMIT
    hs = sorted((float(c.ymax - c.ymin) for c in body_curves if 0.0 < c.xmax - c.xmin <= limit), reverse=True)
    return next((e for e in hs if sum(1 for v in hs if v >= 0.5 * e) >= 2), float("nan"))


def _line_handles(lp, y):
    """某个坐标架里落在高度 y 上（聚成一簇的容差以内）的长横线的句柄。"""
    return sorted({h for yy, x0, x1, h in lp.fd.hlines if h and abs(yy - y) <= 0.01 * lp.fd.scale})


NO_ROWS_KIND = dict(no_side="基准线这一侧没有整条落在这一侧的曲线", no_obs="型值表里没有这个视图能对的观测（没有一列在三个以上的站上印着非零的数）",
                    no_pairs="曲线和带数的列不在相同的三个站上重合", constant="对得上的列各站的数都相同")


def _no_candidate_text(tr):
    """诊断用：一个视图一条候选都没留下时，一对比例候选都没有的那些记录各是哪一类（见 _row_counts）。tr 是这个视图逐条的原因记录。"""
    kinds = {}
    for r in tr:
        c = r.get("rows_check")
        if c:
            k = "no_side" if c["whole_side"] == 0 else "no_obs" if c["cols_with_3_nonzero"] == 0 else "no_pairs" if c["pairs_ge3"] == 0 else "constant"
            kinds[k] = kinds.get(k, 0) + 1
    said = "；".join(f"{NO_ROWS_KIND[k]}（{n} 条）" for k, n in kinds.items())
    if "no_obs" in kinds:
        said += "——这是证据不足，不是把线认错了"
    return said


def _step_text(i, st):
    """诊断用：一个站线格假设各走到哪一步（人话）。"""
    said = f"站线格假设 {i + 1}（对上 {len(st['stations'])} 个站" + ("，它的竖线就是型值表自己的列线" if st.get("lattice_in_table") else "") + "）"
    said += f"：贯穿它的长横线 {len(st['long_lines'])} 条"
    if st.get("long_lines_in_table"):
        said += f"（其中 {st['long_lines_in_table']} 条是表自己的行线）"
    if "curves" in st:
        said += f"，收进来的线 {len(st['curves'])} 条"
    ue = st.get("unit_evidence") or {}
    if ue.get("snap") is not None and not ue.get("from_this_lattice"):
        said += "；单位证据不是这个站线格自己换的，用的是全局那一个站线格的"
    if ue.get("plan_scale_within_5pct_of_a_seed") is not None and st.get("plan") and not any(ue["plan_scale_within_5pct_of_a_seed"]):
        said += "；带单位的文字和站线格给出的比例，和半宽水线图的候选拟合出来的比例都不相近（相差超过 5%）"
    if "plan" in st:
        said += f"，半宽水线图的候选 {len(st['plan'])} 个"
    if "profile" in st:
        said += f"，纵剖面图按共同的比例试了 {len(st['profile'])} 次、候选 {sum(len(t['profile']) for t in st['profile'])} 个"
    said += "。" + st.get("stopped", "没有记下停在哪一步")
    for key, name in (("plan_trace", "半宽水线图"), ("profile_trace", "纵剖面图")):
        tr = st.get(key) if key in st else [r for t in st.get("profile", []) for r in t.get(key, [])]
        if tr and (key == "plan_trace" and not st.get("plan") or key == "profile_trace" and not any(t.get("profile") for t in st.get("profile", []))):
            tally = {}
            for r in tr:
                tally[r["reason"]] = tally.get(r["reason"], 0) + 1
            why = _no_candidate_text(tr)
            said += "。" + name + "没有留下候选" + ("，其中" + why if why else "") + "。逐条试过的原因：" + "；".join(f"{why_}（{n} 次）" for why_, n in tally.items())
    return said


TABLE_LATTICE_ONLY = "table_lattice_only"              # 图上只找到型值表自己的格线
NO_COMPARABLE_HEIGHT = "no_comparable_height_column"   # 纵剖面图的检查做了，可是按现在的读法表里没有可比的高度列
NO_PROFILE_CHECK = "profile_check_not_started"         # 纵剖面图的检查没有开始：不能据此说图上没有高度值


def registration_failure_conclusion(traces):
    """配准没有成立时先说的那一句结论，和它的记号（写进 registration.json 的 failure.conclusion）。三类，互不相同（T41，Issue #109 评论 7652777630）：
    table_lattice_only：图上只找到型值表自己的格线；
    no_comparable_height_column：纵剖面图的检查做了、留下了逐条的记录，每一条都是拿来和纵剖曲线比的高度列里没有一列在至少三个站上有非零值——当前识读结果缺少可比高度值。
      只说纵剖比对用的这些列，不说成整张型值表的结论：水线半宽列另有非零值，和这里并不矛盾（T41 续，Issue #109 评论 7656086385）。
      以前还要求每一条记录这一侧都有整条落在这一侧的曲线，所以分米数的那类图（有的基准线这一侧一条整曲线都没有）不出这句结论；现在只看有没有可比的列；
    profile_check_not_started：纵剖面图的检查一条记录都没有——各坐标架里都没有找到站线格，或者半宽水线图没有留下候选。这时不下“图上没有高度值”的结论
      （空集合说明不了图上有什么），先提示该查什么。
    只看已经记下的东西，不改任何一条配准门槛。"""
    if not traces:
        return None, "没有留下各阶段的记录。"
    first = traces[0]["steps"]
    if first and all(st.get("lattice_in_table") and st.get("long_lines_in_table") == len(st["long_lines"]) and st.get("curves") == [] for st in first):
        return TABLE_LATTICE_ONLY, "图上只找到型值表自己的格线，没有收进任何船体曲线——这张图没有画出三个视图（或者视图不是用线、样条画的），配准无从谈起。"
    reached = [t for tr in traces for st in tr["steps"] if st.get("plan") for t in st["profile"]]      # 半宽水线图有候选的站线格假设里，试过的纵剖面图
    records = [r for t in reached for r in t.get("profile_trace", [])]
    if reached and not any(t["profile"] for t in reached) and records and all(r.get("rows_check") and not r["rows_check"]["cols_with_3_nonzero"] for r in records):
        return NO_COMPARABLE_HEIGHT, (f"当前识读结果缺少可比高度值：型值表和站号读出来了，半宽水线图有候选，纵剖面图的候选基准线都试过了（{len(records)} 条记录）、一条都没留下"
                                      "——按当前读法，用于纵剖比对的高度列中，没有一列在至少三个站上有非零值，纵剖面图的曲线没有数可对。"
                                      "这是证据不足，配准不成立，不出模型；不是把线认错了。"
                                      "请先核对型值表的表头和分列（哪几列是高度、是不是拆开或者并在一起了），或者补充可核验的纵剖高度观测。")
    if not records:
        if all(not tr["steps"] for tr in traces):
            why, ask = "各坐标架里都没有找到等间距的站线格", "请先检查型值表是怎么分列的、表头写的是什么、站号沿哪个方向；表头认不出时走候选解释接口（`--table-evidence-only` 导出证据，`--table-interpretation` 交解释）。"
        elif not any(st.get("plan") for tr in traces for st in tr["steps"]):
            why, ask = "半宽水线图没有留下候选", "先看下面半宽水线图为什么没有留下候选。"
        else:
            why, ask = "纵剖面图这一步没有留下逐条的记录", ""
        return NO_PROFILE_CHECK, f"纵剖面图的检查没有开始（{why}），所以这里不下“图上没有高度值”的结论。{ask}"
    return None, ""


def registration_failure_text(traces):
    """配准失败时查到了哪一步（写成人话）：各个坐标架里站线格找到几个（是不是型值表自己的格线）、贯穿它的长横线几条、收进来的线几条、
    半宽水线图的候选几个、纵剖面图按共同的比例试了几次，停在哪一步、被拒绝的原因各有几次。各个坐标架结论相同时并成一句。
    开头先说结论（见 registration_failure_conclusion）：图上只有型值表自己的格线；当前识读结果缺少可比高度值（证据不足）；
    或者纵剖面图的检查没有开始——这时不下“图上没有高度值”的结论。
    数字来自各坐标架的 registration_trace；句柄、比例和逐条的原因在 registration.json 的 failure 里。"""
    if not traces:
        return "没有留下各阶段的记录。"
    _, headline = registration_failure_conclusion(traces)
    per_frame = [(tr["frame"], "；".join(_step_text(i, st) for i, st in enumerate(tr["steps"])) or "没有找到等间距的站线格（长竖线里套不上型值表的站号差），后面各步没有开始")
                 for tr in traces]
    if len({t for _, t in per_frame}) == 1:
        said = f"{len(per_frame)} 个坐标架（" + "、".join(f"{f:g}" for f, _ in per_frame) + " 度）结论相同：" + per_frame[0][1]
    else:
        said = "；".join(f"坐标架 {f:g} 度：{t}" for f, t in per_frame)
    return headline + said + "。各阶段的句柄、比例和逐条的拒绝原因见 registration.json 的 failure"


def registration_evidence(lp, snap=None):
    """三个视图的坐标架是怎么定下来的——依据、候选、冲突，逐条带着图元句柄。型值表里没有甲板边线的两列时整船路径把它写成
    registration.json（这时没有 identification.json）：智能体和人要从这里看配准立不立得住、哪条线是什么身份、哪条线没有解释。
    从曲线上量出来的数（换成型值表的单位）都是推导的：各项都标着 derived，不当型值表印着的数用。不是成果文件。"""
    ot = lp.ot
    S = np.array(ot.stations())
    f_ = lambda v: None if v is None or not np.isfinite(v) else float(v)
    has_deck = {r: bool(lp.col(r)) for r in ("deck_y", "deck_z")}
    out = dict(schema="view-registration/1", engineering_approved=False, formal_calculation_authorized=False,
               note="三个视图的坐标架是怎么定下来的：依据、候选、冲突，逐条带图元句柄。曲线上量出来的数都是推导的（derived），不是型值表印着的数。不是成果文件。",
               table_has_deck_columns=dict(deck_y=has_deck["deck_y"], deck_z=has_deck["deck_z"], note="型值表里有没有甲板边线半宽、甲板边线高度这两列（印着数的）"),
               reference="三个视图没有对上型值表（见 notes）", station_lattice=None, views=None, body=[], label_units=getattr(lp, "label_evidence", None),
               strength=dict(lines=strength(lp), strong=bool(strong(lp))), unexplained_lines=[], conflicts=[], notes=list(lp.notes))
    if getattr(lp, "lattice", None) is None or lp.plan is None or lp.prof is None:
        # 配准没有成立：各坐标架里查到了哪一步留在这里——每个站线格假设找到的站线（句柄）、长横线（句柄）、收进来的线（句柄）、
        # 半宽水线图的候选（基准线、方向、比例、认出的线）、按共同比例试纵剖面图的每一次，以及每条候选基准线被拒绝的原因。只记录，不改判断
        traces = getattr(lp, "registration_traces", None) or []
        out["failure"] = dict(text=registration_failure_text(traces), conclusion=registration_failure_conclusion(traces)[0], frames=traces)
        return out
    lat = lp.lattice
    snapped = None
    if snap and lp.s_t:
        e = round(math.log10(lp.s_t / snap))
        snapped = dict(units_per_m=float(snap), scale_over_units_per_m=float(lp.s_t / snap), nearest_power_of_ten=e,
                       offset_from_it=float(lp.s_t / (snap * 10.0 ** e) - 1))
    out["reference"] = dict(
        plan="型值表的甲板边线半宽一列（deck_y）" if has_deck["deck_y"] else "没有参照列：每一条线、每一列都给出比例的候选，逐个对全部列核（_seed_from_every_column）；图上带单位的尺寸文字也给出候选",
        prof="型值表的甲板边线高度一列（deck_z）" if has_deck["deck_z"] else "没有参照列：同半宽水线图，比例沿用半宽水线图定出的那个",
        body="横剖线图里剖面曲线在各水线高度处的半宽对型值表的水线格、最低点对船底一列"
             + ("，上端点对甲板边线两格" if has_deck["deck_y"] and has_deck["deck_z"] else "；型值表里没有甲板边线两列，上端点没有可比的数"),
        scale_drawing_units_per_table_number=f_(lp.s_t), scale_and_unit_evidence=snapped, frame_deg=float(lp.frame or 0.0),
        profile_height_drawing_units=dict(from_table=f_(view_height(lp, S, "prof", lp.s_t)), from_body_sections=f_(getattr(lp, "body_height", None)),
                                          note="纵剖面图从基线量起多高：有甲板边线高度一列时是表里的数；没有时表里的数只是下限（平行中体里纵剖线和龙骨重合），另取横剖线图里画出来的剖面的高度"))
    st_rows = []
    for s_, xa in sorted(lat.matched.items()):
        xx = float(xa)
        st_rows.append(dict(station=float(s_), x=xx, handles=sorted({h for hx, ya, yb, h in lp.fd.vlines if h and abs(hx - xx) <= 1e-6 * max(1.0, abs(xx))})))
    out["station_lattice"] = dict(x0=f_(lat.x0), d=f_(lat.d), note="各站号对上的站线（当前坐标架里的图纸单位）；x = x0 + d × 站号是它的最小二乘拟合", stations=st_rows)

    def side(view, idx, hypos):
        base = lp.plan if view == "plan" else lp.prof
        mine = [lp.curves[i] for i in idx]
        named = [c for c in mine if lp.matches.get(c.handle, {}).get("view") == view]
        far = lambda c: base["sign"] * ((c.ymax if base["sign"] > 0 else c.ymin) - base["y"])
        ident = [dict(handle=c.handle, role=m["role"], param=m["param"], names=[list(n) for n in (m.get("names") or [])], stations=int(m["n"]),
                      residual=f_(m["resid"]), how=m.get("how"), **({"clip": {f"{r} {pp:g}": float(v) for (r, pp), v in m["clip"].items()}} if m.get("clip") else {}))
                 for c in mine for m in [lp.matches.get(c.handle)] if m and m["view"] == view]
        # 同一列有两根（或几根）线都对得上，读数却分得开（共同经过的站上差到 3 个图纸单位以外，同 match_curves 里分得开的规矩）：两根都照认（有参照列时也是这样），
        # 可是逐根记下来。型值表没有甲板边线两列时，甲板边线和最高的一条水线挨得很近（直舷的船），会对得上那一列——从这里看得出来，不藏着。
        sx = lat.x(S)
        by = {c.handle: c for c in mine}
        rd = {m["handle"]: base["sign"] * (by[m["handle"]].at_x(sx) - base["y"]) / lp.s_t for m in ident}
        for m in ident:
            m["apart_sharers"] = []
            for o in ident:
                if o is m or not {tuple(n[:2]) for n in o["names"]} & {tuple(n[:2]) for n in m["names"]}:
                    continue
                both = np.isfinite(rd[m["handle"]]) & np.isfinite(rd[o["handle"]])
                if both.sum() >= 2 and float(np.nanmax(np.abs(rd[m["handle"]][both] - rd[o["handle"]][both]))) > 3.0 / lp.s_t:
                    m["apart_sharers"].append(dict(handle=o["handle"], max_diff_drawing_units=round(float(np.nanmax(np.abs(rd[m["handle"]][both] - rd[o["handle"]][both]))), 3)))
            m["apart_sharers"].sort(key=lambda d: d["handle"])
        cands = [dict(baseline_y=f_(h_["y"]), sign=int(h_["sign"]), scale=f_(h_["s_t"]), lines=int(h_["n"]), shape=f_(h_["shape"]), residual=f_(h_["resid"]),
                      baseline_handles=_line_handles(lp, h_["y"]), adopted=(h_ is base)) for h_ in hypos[:6]]
        return dict(baseline_y=f_(base["y"]), sign=int(base["sign"]), baseline_handles=_line_handles(lp, base["y"]),
                    scale_drawing_units_per_table_number=f_(lp.s_t), lines_identified=len(named),
                    height_from_table_drawing_units=f_(view_height(lp, S, view, lp.s_t)),
                    extent_of_identified_lines_drawing_units=(f_(max(far(c) for c in named)) if named else None),
                    identified=sorted(ident, key=lambda r: (r["role"], -1 if r["param"] is None else r["param"], r["handle"])),
                    unidentified=[c.handle for c in mine if c.handle not in lp.matches], candidates=cands)

    out["views"] = dict(plan=side("plan", range(len(lp.curves)), lp.plan_all), prof=side("prof", lp.rest, lp.prof_all))
    out["body"] = [dict(side_of_centerline=int(sg), centerline_x=f_(b["x"]), baseline_y=f_(b["y"]), up_sign=int(b["zsign"]), stations=int(b["n"]), residual=f_(b["resid"]),
                        rows=[dict(station=float(r[0]), handle=r[1], err=float(r[2])) for r in b["rows"]], indistinguishable_station_groups=b.get("分不开的站号", []))
               for sg, b in (lp.body or {}).items()]
    # 没解释的线：在侧视图的前后范围里、基准线正侧、离基准线比型值表这个视图里最大的数还远（可是没有远到别的视图去）的没认出身份的曲线。
    # 可能是甲板边线，也可能是别的线：没有依据定身份，没有当型值用；各站的读数是从曲线上量的，derived。
    for view, idx in (("plan", range(len(lp.curves))), ("prof", lp.rest)):
        base = lp.plan if view == "plan" else lp.prof
        top = view_height(lp, S, view, lp.s_t) * 1.05
        limit = view_height(lp, S, view, lp.s_t) * OUTER_LIMIT
        xlo, xhi = float(lat.x(S[0])), float(lat.x(S[-1]))
        for c in [lp.curves[i] for i in idx]:
            if c.handle in lp.matches or c.xmax <= c.xmin:
                continue
            if view == "plan" and (lambda lo_, hi_: c.ymin >= lo_ - 1e-6 and c.ymax <= hi_ + 1e-6)(*sorted((lp.prof["y"], lp.prof["y"] + lp.prof["sign"] * view_height(lp, S, "prof", lp.s_t) * 1.15))):
                continue                                             # 在纵剖面图的高度带里：那是纵剖面图的线
            near = base["sign"] * ((c.ymin if base["sign"] > 0 else c.ymax) - base["y"])
            far = base["sign"] * ((c.ymax if base["sign"] > 0 else c.ymin) - base["y"])
            if not (np.isfinite(top) and near >= -1e-6 and far > top and far <= limit and min(c.xmax, xhi) - max(c.xmin, xlo) >= OUTER_OVERLAP * (c.xmax - c.xmin)):
                continue
            read = {f"{s_:g}": f_(base["sign"] * (_at_station(c, float(xa)) - base["y"]) / lp.s_t) for s_, xa in sorted(lat.matched.items()) if np.isfinite(_at_station(c, float(xa)))}
            out["unexplained_lines"].append(dict(view=view, handle=c.handle, derived=True, above_table_max_by_drawing_units=f_(far - top),
                                                 max_from_baseline_table_units=f_(far / lp.s_t), readings_table_units=read,
                                                 note="没有认出身份：在型值表这个视图里最大的数以外。可能是甲板边线，也可能是别的线——没有依据定身份，没有当型值用"))
    # 冲突：① 另有一个基准线的解释和采用的不相上下；② 同一条线残差在门槛以内、第二像的列却分不开；③ 同一列有两根读数分得开的线
    for view in ("plan", "prof"):
        for m in out["views"][view]["identified"]:
            if m["apart_sharers"]:
                out["conflicts"].append(dict(kind="column_shared_apart", view=view, handle=m["handle"], column=[m["role"], m["param"]],
                                             residual=m["residual"], apart_from=m["apart_sharers"], note="这根线对得上这一列（残差在门槛以内），可是同一列还有读数分得开的线：不可能都是这一条线。哪根是，表里的数分不出，要人看图"))
    for view in ("plan", "prof"):
        hyps = lp.plan_all if view == "plan" else lp.prof_all
        if len(hyps) > 1 and (hyps[1]["n"], round(hyps[1]["shape"], 6)) == (hyps[0]["n"], round(hyps[0]["shape"], 6)):
            out["conflicts"].append(dict(kind="baseline_tied", view=view, adopted=dict(baseline_y=f_(hyps[0]["y"]), sign=int(hyps[0]["sign"]), scale=f_(hyps[0]["s_t"])),
                                         tied=dict(baseline_y=f_(hyps[1]["y"]), sign=int(hyps[1]["sign"]), scale=f_(hyps[1]["s_t"])), baseline_handles=_line_handles(lp, hyps[1]["y"])))
        mine = lp.curves if view == "plan" else [lp.curves[i] for i in lp.rest]
        for m in (lp.plan if view == "plan" else lp.prof)["matches"]:
            if not m["ok"] and m["second"] is not None and m["resid"] < MATCH_TOL and m["second"] / max(m["resid"], 1e-12) < MATCH_MARGIN:
                out["conflicts"].append(dict(kind="identity_ambiguous", view=view, handle=mine[m["ci"]].handle,
                                             best=[m["role"], m["param"]], residual_best=f_(m["resid"]), residual_second_best_column=f_(m["second"]),
                                             note="这条线最像的那一列和第二像的那一列残差分不开，没有认出"))
    return out


P_ASYM = re.compile(r"非对称|不对称|asymmetr|not\s+symmetric|non[-\s]?symmetric"
                     r"|(?:左右舷|两舷)(?:的)?(?:线型|型线|船体|船壳|船首|船尾|首部|尾部|形状|轮廓)?(?:.{0,6})(?:不同|不一样|不一致|差别|各异|有差别)"
                     r"|(?:线型|型线|船体|船壳|船首|船尾|首部|尾部)(?:.{0,6})(?:左右|两舷)(?:.{0,6})(?:不同|不一样|不一致|差别|各异)"
                     r"|(?:port|starboard).{0,30}(?:differ|not\s+(?:the\s+same|identical|mirror))", re.I)      # 写明两舷不一样的文字
P_SIDE = re.compile(r"左舷|右舷|port\s*side|starboard|stbd", re.I)                                                 # 写了舷别、可没说两边不一样的文字


def _dists(points, q):
    """一组点到一条折线（Curve.pts）的最短距离，逐点。"""
    A, B = q.pts[:-1], q.pts[1:]
    AB = B - A
    t = np.clip(((points[:, None, :] - A[None, :, :]) * AB[None, :, :]).sum(2) / np.maximum((AB * AB).sum(1), 1e-18)[None, :], 0.0, 1.0)
    return np.sqrt(((points[:, None, :] - (A[None, :, :] + t[:, :, None] * AB[None, :, :])) ** 2).sum(2)).min(1)


def asymmetry_evidence(lp):
    """左右舷的证据（T33）。两条建模路径都是左舷按右舷的镜像，所以动手以前先看图上有没有说两边不一样、或者两边各画了线而对不上：
      ① 文字：写明两舷不一样的注记（P_ASYM，例如“左右舷线型不同”“不对称”“asymmetric”）。只认得出这几种写法。
      ② 半宽水线图另一侧的线：把它们镜像到这一侧，和这一侧的船体线比。像船体线的（至少 ASYM_PAIR_SHARE 的点和这一侧某条线挨在 ASYM_TOL 的 ASYM_PAIR 倍以内；
         或者不挨着、可是前后跨过 ASYM_SPAN 倍站距、又往首尾收向中线——水线、甲板边线的样子；或者前后两端和这一侧某条线的两端对得上——同一条线的另一舷那一段）里，
         有 ASYM_SHARE 以上的点对不上——明确的非对称证据；
         都对得上——两舷一致的旁证（不是证明）。不像船体线的（图框、标题栏一类的短线、离船体线很远的线）记下句柄，不下结论。
      ③ 横剖线图里同一个站号两侧都画了剖面、又都对上了型值表：两舷一致的旁证。
    只写了舷别的文字（“右舷”）记下来，不据此判非对称。明确的证据是 ① 或 ② 里的“对不上”；调用方核过图纸以后可以用 --assume-symmetric 声明对称。
    什么都没有时只是一句对称假设。认不出的注记、只画了一侧的图，这里都判不出来——那是这条路的已知局限，不是对称的证明。"""
    out = dict(schema="hull-symmetry-evidence/1", engineering_approved=False, formal_calculation_authorized=False, explicit=False, text="", notes=[], side_words=[],
               opposite_lines=dict(tolerance_drawing_units=None, agree=[], differ=[], not_hull_lines=[], note="半宽水线图另一侧的线镜像到这一侧以后，和这一侧的船体线比"),
               body_sections_on_both_sides=[], both_sides_agree=False, hypothesis="左舷按右舷的镜像（对称假设）：图上只画了一侧，没有另外取证。")
    texts = [t for t in getattr(lp.fd, "texts", []) if isinstance(_g(t, "text"), str)]
    hit = lambda t, pat: bool(pat.search(_g(t, "text").replace(" ", "")))
    out["notes"] = [dict(handle=_g(t, "handle"), text=_g(t, "text")) for t in texts if hit(t, P_ASYM)]
    out["side_words"] = [dict(handle=_g(t, "handle"), text=_g(t, "text")) for t in texts if hit(t, P_SIDE) and not hit(t, P_ASYM)]
    body = getattr(lp, "body", None) or {}
    if getattr(lp, "lattice", None) is None or lp.plan is None or lp.prof is None:
        return out
    if len(body) == 2:
        out["body_sections_on_both_sides"] = sorted({r[0] for r in body[-1]["rows"]} & {r[0] for r in body[1]["rows"]})
    S = np.array(lp.ot.stations())
    plan, prof = lp.plan, lp.prof
    yc, sg = plan["y"], plan["sign"]
    with np.errstate(invalid="ignore"):
        bmax = float(view_height(lp, S, "plan", lp.s_t))                 # 型宽最大值（半宽）、纵剖面图的高度：都是离中线的距离，不带方向
    hmax = float(view_height(lp, S, "prof", lp.s_t))
    if not (np.isfinite(bmax) and bmax > 0 and np.isfinite(hmax)):
        return out
    outer = _outer_line(lp, S, "plan")
    if outer and np.isfinite(outer):
        bmax = max(bmax, float(outer))                                  # 型值表没有甲板边线半宽一列时，画出来的最外面一条线可以比表里最大的数宽
    tol, band, span = ASYM_TOL * bmax, ASYM_BAND * bmax, abs(float(lp.lattice.d))
    near = lambda c: sg * ((c.ymin if sg > 0 else c.ymax) - yc)          # 离中线：近端、远端（正数在这一侧，负数在另一侧）
    far = lambda c: sg * ((c.ymax if sg > 0 else c.ymin) - yc)
    x0, x1 = float(lp.lattice.x(S[0])), float(lp.lattice.x(S[-1]))
    slack = 0.01 * bmax
    in_profile = lambda c: (lambda lo_, hi_: c.ymin >= lo_ - slack and c.ymax <= hi_ + slack)(*sorted((prof["y"], prof["y"] + prof["sign"] * hmax)))
    ours, theirs = [], []
    for c in lp.curves:
        if c.xmax <= c.xmin:
            continue
        over = min(c.xmax, x1) - max(c.xmin, x0)
        if over < OUTER_OVERLAP * (c.xmax - c.xmin):
            continue                                                     # 前后和站线格搭不上的：不是这个视图里的船体线
        if near(c) >= -slack and far(c) <= band:
            ours.append(c)
        elif far(c) <= -slack and near(c) >= -band and c.handle and (lp.matches.get(c.handle) or {}).get("view") != "prof" and not in_profile(c):
            theirs.append(c)
    out["opposite_lines"]["tolerance_drawing_units"] = tol
    for c in theirs:
        m = c.pts[np.linspace(0, len(c.pts) - 1, min(len(c.pts), ASYM_SAMPLES)).astype(int)].copy()
        m[:, 1] = 2.0 * yc - m[:, 1]
        d = np.full(len(m), np.inf)
        for q in ours:
            if q.xmax < m[:, 0].min() - ASYM_PAIR * tol or q.xmin > m[:, 0].max() + ASYM_PAIR * tol:
                continue
            d = np.minimum(d, _dists(m, q))
        row = dict(handle=c.handle, type=c.type, x=[float(c.xmin), float(c.xmax)], from_centerline_drawing_units=[float(-far(c)), float(-near(c))],
                   share_within=float((d <= tol).mean()), max_dist_drawing_units=float(d.max()))
        near_d, far_d = -far(c), -near(c)                                # 离中线：近端、远端
        by = ("和这一侧的线挨着" if (d <= ASYM_PAIR * tol).mean() >= ASYM_PAIR_SHARE else
              "跨得长、收向中线" if c.xmax - c.xmin >= ASYM_SPAN * span and far_d >= ASYM_CONVERGE * bmax and near_d <= ASYM_CONVERGE * far_d else
              "两端和这一侧某条线的两端对得上" if any(abs(c.xmin - q.xmin) <= ASYM_XTOL * span and abs(c.xmax - q.xmax) <= ASYM_XTOL * span for q in ours) else None)
        hull_like = by is not None
        row["hull_like_by"] = by
        if not hull_like:
            out["opposite_lines"]["not_hull_lines"].append(c.handle)
        elif row["share_within"] >= ASYM_SHARE:
            out["opposite_lines"]["agree"].append(row)
        else:
            out["opposite_lines"]["differ"].append(row)
    said = []
    if out["notes"]:
        said.append("图上有写明两舷不一样的文字：" + "、".join(f"“{n['text']}”（图元 {n['handle']}）" for n in out["notes"][:4]))
    if out["opposite_lines"]["differ"]:
        worst = max(out["opposite_lines"]["differ"], key=lambda r: r["max_dist_drawing_units"])
        hs = [r["handle"] for r in out["opposite_lines"]["differ"]]
        said.append(f"半宽水线图另一侧还画了船体线，镜像到这一侧以后对不上：{len(hs)} 条（图元 " + "、".join(hs[:6])
                    + (f" 等 {len(hs)} 个，全部列在回执的 asymmetry 里" if len(hs) > 6 else "")
                    + f"），最远的一条差 {worst['max_dist_drawing_units']:.0f} 图纸单位、约型宽的 {100 * worst['max_dist_drawing_units'] / (2 * bmax):.1f}%")
    out["explicit"] = bool(said)
    out["text"] = "；".join(said)
    out["both_sides_agree"] = bool(out["opposite_lines"]["agree"] or out["body_sections_on_both_sides"]) and not out["opposite_lines"]["differ"] and not out["notes"]
    return out


class LinesPlan:
    def __init__(self, ot):
        self.ot = ot
        self.notes = []
        self.plan = self.prof = self.body = None
        self.matches = {}          # 线的句柄 -> 认定的身份
        self.s_t = None
        self.lab_f = None         # 水线、纵剖线表头数字一个单位的图纸长度（可能与型值表数字的单位不同，见 label_units）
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


def analyze(ot, d, frames=None, snap=None):
    """主入口：给一张已解释的型值表和一整张图，找出三个视图的坐标架并给曲线认身份。
    各坐标架里依次试（0/90/180/270，图斜着画时再加上量出来的角度，见 table.frames_of；也可以由 frames 指定）；
    哪个的结果够硬就用它，否则都试完取认出线最多的。snap：已经知道的“每米多少图纸单位”（见 provisional_units）。
    定下坐标架以后，半宽水线图里的线带着的水线名字再拿型值表的船底一行核一遍（见 _prune_names）。"""
    lp = _best_frame(ot, d, frames, snap)
    if lp is not None:
        _prune_names(lp)
    return lp


def _best_frame(ot, d, frames, snap):
    """依次试各个坐标架，取结果够硬的（见 strong），都不够硬取认出线最多的。"""
    best, best_n = None, -1
    traces = []                                                  # 诊断：各个坐标架里配准各走到了哪一步（失败时留在 registration.json）
    for frame in (frames if frames is not None else frames_of(d)):
        saved = dict(ot.cells)
        lp = _analyze_in_frame(ot, d, frame, snap)
        traces.append(lp.registration_trace)
        if strong(lp):
            return lp
        ot.cells = saved                                   # 这个坐标架里按“同上”补的格不保留：它可能不是图正着放的那个坐标架
        if strength(lp) > best_n:
            best, best_n = lp, strength(lp)
    if best is not None:
        best.notes.append(f"各坐标架里最好的是 {best.frame:g} 度，但结果不够硬（认出 {best_n} 条）。")
        best.registration_traces = traces
    return best


def _prune_names(lp):
    """认出的半宽水线图里的线，带着的几个名字里去掉与型值表自己的船底一行对不上的水线名，返回 [(线的句柄, 去掉的名字, 站号)]。
    这条线在某个站画着（离中线有可量的半宽），而型值表里这一站的船底比这条水线高：这条水线在船底以下，那里没有这个点，这条线在那一站不会是它。
    表里的数取整很粗时，相邻几条水线、甲板边线的数分不开，一条线会同时领到几个名字（见 match_curves）；整条线对不上某个名字的，不领那个名字。
    例外：这条线同时还领着别的身份（例如甲板边线）的，平行中体里它与那条水线本来就说的是同一条线——那个水线名只在另一列的数不变的范围里算数
    （范围的最后一站记在 m["clip"]，船壳端建线的时候截到那里，见 hull.Model）。
    没有可对的站（线的单位没定出来、表里没有数）就不核。名字都去掉了的线不算认出。"""
    ot = lp.ot
    if not getattr(lp, "lab_f", None) or not getattr(lp, "plan", None):
        return []
    nums = [v[0] for v in ot.cells.values() if v[0] is not None]
    if not nums:
        return []
    tol = MATCH_TOL * float(np.max(np.abs(nums))) + 0.5 * ot.resolution
    k = lp.lab_f / lp.s_t                                   # 表头数字 → 型值表的单位
    lab = {(c.role, c.param): c.label for c in ot.columns}
    out = []
    for m in lp.plan["matches"]:
        if not m["ok"] or not m.get("names"):
            continue
        c = lp.curves[m["ci"]]
        read = {}
        for s, x in sorted(lp.lattice.matched.items()):
            v = _at_station(c, float(x))
            read[float(s)] = lp.plan["sign"] * (v - lp.plan["y"]) / lp.s_t if np.isfinite(v) else np.nan
        keep, clip = [], {}
        others = [(r2, p2) for r2, p2 in m["names"] if r2 != "wl"]
        for role, param in m["names"]:
            bad = None
            if role == "wl" and param is not None:
                z = param * k
                bad = next(((s, v, b[0]) for s, v in read.items() if np.isfinite(v) and abs(v) > tol
                            and (b := ot.get(s, "bottom")) is not None and b[0] is not None and z < b[0] - tol), None)
            if bad is None:
                keep.append((role, param))
                continue
            out.append((c.handle, (role, param), bad[0]))
            name = lab.get((role, param), f"{param:g}WL")
            upto = None
            if others:                                         # 这条线还是别的身份：那个名字那一列的数从第一站起不变到哪一站
                col = [(s2, ot.get(s2, *others[0])) for s2 in sorted(lp.lattice.matched)]
                col = [(s2, u[0]) for s2, u in col if u is not None and u[0] is not None]
                same = [s2 for s2, a in col if abs(a - col[0][1]) <= tol] if col else []
                if same and max(same) < bad[0] and max(same) > min(same):
                    upto = max(same)
            if upto is None:
                lp.notes.append(f"线 {c.handle} 在半宽水线图里不当作“{name}”：它在 {bad[0]:g} 号站画着（半宽 {bad[1]:g}），"
                                f"型值表里这一站的船底高 {bad[2]:g}，这条水线在船底以下。")
            else:
                keep.append((role, param))
                clip[(role, param)] = float(upto)
                lp.notes.append(f"线 {c.handle} 在半宽水线图里只在 {upto:g} 号站以前当作“{name}”（“{lab.get(others[0], others[0][0])}”的数在那里以前不变）："
                                f"它在 {bad[0]:g} 号站画着（半宽 {bad[1]:g}），型值表里这一站的船底高 {bad[2]:g}，这条水线在船底以下。")
        if len(keep) != len(m["names"]) or clip:
            m["names"] = keep
            if clip:
                m["clip"] = clip
            if keep:
                m["role"], m["param"] = keep[0]
            else:
                m["ok"], m["how"] = False, "水线在船底以下"
    if out:
        _set_matches(lp, lp.rest)
    return out


def _assign_sections(rows, tie):
    """横剖线图的曲线与型值表的站号一一对应。rows 的每一项是（站号下标, 可比处数, 平均相对差, 总差, 是不是整条剖面, 曲线句柄），总差是图纸单位。
    整条剖面先挑（其中可比处多的先挑），各自按总差从小到大挑，两头来都没被占的才算。不是整条剖面的短线（单画的舭部圆弧、只画到第一条水线的一小段）：
    这个站号另有整条剖面对得上，或者它跟别的站号对得一样好，就不算这个站号的剖面（它多半是跟着别的剖面画的）。
    “对得一样好”：总差按可比处数平均以后，两处差不到 tie（图纸单位）。
    返回（留下的候选, 分不开的站号组）：同一根曲线跟哪几个站号都对得一样好，哪根是哪个站号就是任意的。"""
    by_c = defaultdict(list)
    for r in rows:
        by_c[r[5]].append(r)
    keep, used_c, used_k = {}, set(), set()
    has_full = {r[0] for r in rows if r[4]}
    for k, nk, e, c, full, h in sorted(rows, key=lambda r: (not r[4], -min(r[1], 3), r[3])):
        if k in used_k or h in used_c:
            continue
        alike = [k2 for k2, n2, _, c2, _, _ in by_c[h] if k2 != k and abs(c2 / n2 - c / nk) < tie]
        if not full and (k in has_full or alike):
            used_c.add(h)
            continue
        used_k.add(k)
        used_c.add(h)
        keep[k] = (nk, e, k, h, alike)
    groups = []
    for k, r in keep.items():                               # 分不开的站号并成组
        m_ = {k, *r[4]}
        hitg = [g for g in groups if g & m_]
        groups = [g for g in groups if not (g & m_)]
        groups.append(m_.union(*hitg))
    return [(nk, e, k, h) for k, (nk, e, k, h, _) in keep.items()], [sorted(g) for g in groups if len(g) > 1]


def _body_search(lp, body_curves, wl, tbl, S, xs_all, ys_all, f, slack=0.0):
    """找横剖线图的中线、基线。对每条候选基线、每个高度方向：把候选的剖面曲线与型值表逐行比——
    ① 曲线在各水线高度处的半宽对型值表的水线格；② 曲线最低点的高度对“船底”那一列（这一格是斜线的站不比）；
    ③ 曲线的上端点落在甲板边线高度上时，它的半宽、高度对“甲板边线”两格（停在折角线上的剖面不比这一项）。
    每一项是一个差（图纸单位）；至少有两处可比、平均差不到型宽的 0.6%（再加上型值表数字取整的余量 slack），算这一站对得上。
    一条曲线只跨过一条水线（船底抬得高的站）也还能靠 ② ③ 对上站号。从船底画到一半型高以上的算整条剖面（停在折角线上的也算）。
    排先后用的是总差：表里有数、曲线却够不着去比的格（上端点够不着这一行的甲板边线）按容差计，够得着又对得上的行排前面。
    一条曲线对得上的站号全都先留着，再一一对应（_assign_sections）。平行中体各站的型值表行一样（表里的数取整后更是如此），
    一根曲线同时像好几个站号——只按“最像的那一个站号”记，相邻两站的剖面会互相占掉站号，画了的剖面被丢掉（合成图 boxy 画了 18 个只剩 11 个）。
    分不开的站号记成一组。左右两半各自找中线和基线；站号是同一套，最后放在一起再对应一次（两半画了同一个站的剖面时只留一根）。"""
    dy, dz = lp.along(S, "deck_y"), lp.along(S, "deck_z")
    bot = lp.along(S, "bottom") * lp.s_t
    if np.isfinite(dy).any() and np.isfinite(dz).any():
        dy, dz = dy * lp.s_t, dz * lp.s_t
        Bmax = float(np.nanmax(dy)); Hmax = float(np.nanmax(dz))
    else:                                               # 型值表里没有甲板边线的两列（或缺一列）：③ 没有可比的数；范围按其余各列定（见 view_height）
        dy, dz = np.full_like(dy, np.nan), np.full_like(dz, np.nan)
        Bmax, Hmax = view_height(lp, S, "plan", lp.s_t), view_height(lp, S, "prof", lp.s_t)
        hb = getattr(lp, "body_height", None)                   # 纵剖线的数在平行中体里和龙骨重合（高度是 0），表里最大的数比型深小得多：纵剖面图画到多高，看横剖线图里画得最高的剖面
        if hb is not None and np.isfinite(hb):
            Hmax = max(Hmax, float(hb))
    L = max(Bmax, Hmax)
    tol = 0.006 + slack / L
    lam = tol * L                                                 # 对不上的可比格按它计（图纸单位）
    zs = f * np.array(wl, float)

    def tie_of(rows):                                             # 对得一样好的界：取整余量，或整条剖面的平均差的两倍（画图误差量级）
        es = [r[2] for r in rows if r[4]]
        return max(slack, 2.0 * float(np.median(es)) * L) if es else max(slack, 1e-9)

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
                    xs = c.at_y(ybb + sz * zs)
                    if np.sum(np.isfinite(xs)) >= 1:
                        hbs.append((c, xs))
                if not hbs:
                    continue
                for xc in xs_all:
                    rows = []
                    for c, xs in hbs:
                        y = sg * (c.pts[:, 0] - xc)
                        z = sz * (c.pts[:, 1] - ybb)
                        j_lo, j_hi = int(np.argmin(z)), int(np.argmax(z))
                        top = abs(z[j_hi] - dz) <= 0.02 * Hmax                      # 上端点正好在甲板边线的高度上
                        d_y, d_z = np.where(top, np.abs(y[j_hi] - dy), np.nan), np.where(top, np.abs(z[j_hi] - dz), np.nan)
                        parts = [np.abs(sg * (xs - xc)[None, :] - tbl),              # (站, 水线)
                                 np.abs(z[j_lo] - bot)[:, None],                      # 船底高度
                                 d_y[:, None], d_z[:, None]]                         # 甲板边线半宽、高度（平行中体各站只有它们可能不同）
                        R = np.concatenate(parts, axis=1)
                        n = np.sum(np.isfinite(R), axis=1)
                        err = np.full(len(S), np.inf)
                        okk = n >= 2
                        if np.any(okk):
                            err[okk] = np.nansum(R[okk], axis=1) / n[okk] / L
                        full = (z[j_hi] - z[j_lo]) >= 0.5 * Hmax                    # 从船底画到一半型高以上：整条剖面（停在折角线上的也算）
                        for k in np.flatnonzero(okk & (err < tol)):             # 这条曲线对得上的每一个站号都先留着
                            miss = int(np.isfinite(dy[k]) != np.isfinite(d_y[k])) + int(np.isfinite(dz[k]) != np.isfinite(d_z[k]))
                            rows.append((int(k), int(n[k]), float(err[k]), float(np.nansum(R[k])) + lam * miss, bool(full), c.handle))
                    if rows:
                        kept, _ = _assign_sections(rows, tie_of(rows))
                        scored.append((len(kept), -sum(r[2] for r in kept), xc, ybb, sz, kept, rows))
            if scored:
                scored.sort(key=lambda s: s[:5], reverse=True)
                cnt, neg, xc, ybb, sz, rows, pool = scored[0]
                if cnt >= 2 and (sg not in best or (cnt, neg) > (best[sg]["n"], -best[sg]["resid"] * len(best[sg]["rows"]))):   # 两个高度方向里取对上站号多的
                    best[sg] = dict(x=float(xc), y=float(ybb), zsign=sz, n=cnt, pool=pool, handles=sorted({r[3] for r in rows}),
                                    resid=float(-neg / len(rows)), rows=[(float(S[r[2]]), r[3], round(float(r[1]), 5)) for r in rows])
    if not best:
        return None
    side = {h: sg for sg, b in best.items() for h in b["handles"]}
    pool = [r for b in best.values() for r in b.pop("pool")]
    kept, groups = _assign_sections(pool, tie_of(pool))
    for sg, b in best.items():
        rows = [(float(S[r[2]]), r[3], round(float(r[1]), 5)) for r in kept if side[r[3]] == sg]
        b.update(resid=float(sum(r[2] for r in rows) / max(len(rows), 1)), rows=rows,
                 stations=sorted({r[0] for r in rows}), 分不开的站号=[[float(S[k]) for k in g] for g in groups])
    return best


def _set_matches(lp, rest):
    """把两个侧视图的认定结果记到线上（按句柄），并更新各自认出的条数。"""
    lp.matches = {}
    for m in lp.plan["matches"]:
        if m["ok"]:
            lp.matches[lp.curves[m["ci"]].handle] = dict(view="plan", role=m["role"], param=m["param"], resid=m["resid"], n=m["n"], names=m["names"], how=m.get("how"),
                                                         **({"clip": dict(m["clip"])} if m.get("clip") else {}))   # 只在某一站以前算数的名字（见 _prune_names）
    for m in lp.prof["matches"]:
        if m["ok"]:
            lp.matches[lp.curves[rest[m["ci"]]].handle] = dict(view="prof", role=m["role"], param=m["param"], resid=m["resid"], n=m["n"], names=m["names"], how=m.get("how"))
    lp.plan["n"] = sum(1 for m in lp.plan["matches"] if m["ok"])
    lp.prof["n"] = sum(1 for m in lp.prof["matches"] if m["ok"])


def _view_curves(lp, rest, view):
    """某个侧视图里全部待认的线（rest：纵剖面图的线在 lp.curves 里的下标）。"""
    return lp.curves if view == "plan" else [lp.curves[i] for i in rest]


def _identity_curves(lp):
    """已经认出来的线，按身份归拢：{(视图, 含义, 参数): [曲线]}。几个名字并成一个身份的（数值相同的列），每个名字都记。"""
    by = {c.handle: c for c in lp.curves}
    out = {}
    for h, m in lp.matches.items():
        c = by.get(h)
        if c is not None:
            for role, param in (m.get("names") or [(m["role"], m["param"])]):
                out.setdefault((m["view"], role, param), []).append(c)
    return out


def _at_station(c, x):
    """线在 x 处的读数。x 是这条线的端头时也取（紧靠端头内侧的读数）；线没到 x 返回 nan。"""
    v = c.at_x(x)[0]
    if np.isfinite(v):
        return float(v)
    m = 1e-3 * (c.xmax - c.xmin)
    eps = 1e-6 * max(1.0, abs(c.xmin), abs(c.xmax))
    if c.xmax - c.xmin <= 2 * m or not (c.xmin - eps <= x <= c.xmax + eps):
        return float("nan")
    return float(c.at_x(min(max(x, c.xmin + m), c.xmax - m))[0])


def _read_pairs(lp, curves, view, s):
    """某些线在站号 s 处的读数 [(线, 读数)]（型值表的单位）；这个站没画的线不在里面。"""
    base = lp.plan if view == "plan" else lp.prof
    out = []
    x = float(lp.lattice.x(s))
    for c in curves:
        v = _at_station(c, x)
        if np.isfinite(v):
            out.append((c, float(base["sign"] * (v - base["y"]) / lp.s_t)))
    return out


def _readings(lp, curves, view, s):
    """某些线在站号 s 处的读数（型值表的单位）；这个站没画就是空列表。"""
    return [v for _, v in _read_pairs(lp, curves, view, s)]


def _view_of(role):
    return "plan" if role in ("wl", "bl", "deck_y") else "prof"


def _printed(ot):
    """站号 -> [(含义, 参数, 数)]：型值表这一行印着的数。"""
    rows = {}
    for (st, r, p), v in ot.cells.items():
        if v[0] is not None:
            rows.setdefault(st, []).append((r, p, v[0]))
    return rows


def _witnesses(lp, rest):
    """型值表每一列在图上的见证线：这一列印着的数字格，凡是线画到的地方，读数都要与数字对得上（差不到容差），
    而且不比同一行别的列的数远（几条水线挨得很近时，线是哪一条的要看它离哪个数近）；至少对上一格。
    只印着一个数字的列，要求这样的线只有一条——过一个点的线可以有很多条，独一无二时才算认出这条线。
    返回 (容差, {(含义, 参数): [线]})，参数是表头里的数，容差是型值表的单位。"""
    ot = lp.ot
    nums = [v[0] for v in ot.cells.values() if v[0] is not None]
    tol = MATCH_TOL * float(np.max(np.abs(nums))) + 0.5 * ot.resolution
    rows = _printed(ot)
    cols = {}
    for (st, r, p), v in ot.cells.items():
        if v[0] is not None and r not in (STATION, UNKNOWN):
            cols.setdefault((r, p), []).append((st, v[0]))
    out = {}
    for (r, p), cells in cols.items():
        view = _view_of(r)
        base = lp.plan if view == "plan" else lp.prof
        xs = lp.lattice.x(np.array([st for st, _ in cells], float))
        val = np.array([a for _, a in cells], float)
        others = [np.array([b for r2, p2, b in rows.get(st, []) if (r2, p2) != (r, p) and _view_of(r2) == view], float) for st, _ in cells]
        good = []
        for c in _view_curves(lp, rest, view):
            v = base["sign"] * (np.array([_at_station(c, x) for x in xs]) - base["y"]) / lp.s_t
            drawn = np.isfinite(v)
            if not drawn.any():
                continue
            d0 = np.abs(v - val)
            if np.any(d0[drawn] > tol):
                continue
            if any(len(bs) and np.any(np.abs(v[k] - bs) < d0[k] - 1e-9) for k in np.where(drawn)[0] for bs in [others[k]]):
                continue
            good.append(c)
        if good and (len(cells) > 1 or len(good) == 1):
            out[(r, p)] = good
    return tol, out


def _lines_of(lp, rest, wit, cur, view, role, param):
    """某一列在图上的线：见证线，加上按整条线认出来的线。"""
    return list(dict.fromkeys(wit.get((role, param), []) + cur.get((view, role, param), [])))


def fill_blanks(lp, rest):
    """型值表里的空格。同一列上面（越过连续的空格）或同一个分块里左边一格是数字、这一格空着，常见的意思是“同上”“同左”；
    但空格也可能是“这里没有这个点”。不凭惯例补：拿图上这一列的线来核——
      这条线画到了这一站，读数与上面或左边那个数相同的，补成那个数；
      这条线在这一站没画（平行中体那一段常常不画）、前后两头都画着、两头读数都与那个数相同，也补成那个数；
      这条线只在这一站的一侧有，核不了，不补；
      线画到了但读数对不上、或者图上没有这条线可核的，不补。都如实记数。
    与别的列重合的线，在那一列印着数的地方算那一列的（两条水线只在两头分开，重合的那一段分不出是谁的），不拿来核这一列；
    读数与同一行别的列印着的数更近的也是。
    补上的格在原文一栏记“同上”或“同左”。返回各项的格数；“补的格”按 (列名, 怎么补的, 补成的数, 依据) 列出站号，“未补”按 (列名, 原因) 列出站号。"""
    ot = lp.ot
    res = dict(同上=0, 同左=0, 线只在一侧有=0, 对不上=0, 没法核=0, 补的格={}, 未补={}, 明细=[])
    if not any(v[0] is not None for v in ot.cells.values()):
        return res
    tol, wit = _witnesses(lp, rest)
    cur = _identity_curves(lp)
    stations = sorted(ot.station_of_row.values())
    rows = _printed(ot)
    owner = {}                                                 # 线 -> 它可以作为见证线的那些列 {(含义, 参数)}：与别的列重合的线，在别的列印着数的地方算别的列的
    for (r, p), lines in wit.items():
        for c in lines:
            owner.setdefault(id(c), set()).add((r, p))
    for (view_, r, p), lines in cur.items():
        for c in lines:
            owner.setdefault(id(c), set()).add((r, p))
    unfilled = lambda label, why_, st_: res["未补"].setdefault((label, why_), []).append(st_)
    blk = lambda col: col.block or _view_of(col.role)
    for ri in sorted(ot.station_of_row):
        st = ot.station_of_row[ri]
        for c in ot.columns:
            if c.role in (STATION, "x", UNKNOWN):           # 纵向坐标列（x）不是型值
                continue
            cell = ot.cells.get((st, c.role, c.param))
            if cell is None or cell[0] is not None or cell[1].strip():
                continue                                        # 只管空格（斜线记成“/”，数字记成原文）
            key = (c.role, c.param)
            cands, r2 = [], ri + 1
            while r2 in ot.station_of_row:                      # 同一列往上，越过空格，头一个不是空格的格
                u = ot.cells.get((ot.station_of_row[r2], c.role, c.param))
                if u is None or (u[0] is None and u[1].strip()):
                    break
                if u[0] is not None:
                    cands.append(("同上", u[0]))
                    break
                r2 += 1
            left = sorted((cc for cc in ot.columns if blk(cc) == blk(c) and cc.index < c.index and cc.role not in (STATION, UNKNOWN)), key=lambda cc: cc.index, reverse=True)
            for cc in left:                                     # 同一个分块里左边最近的有数字的格
                u = ot.cells.get((st, cc.role, cc.param))
                if u and u[0] is not None:
                    cands.append(("同左", u[0]))
                    break
            if not cands:
                res["没法核"] += 1
                unfilled(c.label, "没法核：表里没有可以同上、同左的数", st)
                continue
            view = _view_of(c.role)
            base = lp.plan if view == "plan" else lp.prof
            cs = _lines_of(lp, rest, wit, cur, view, c.role, c.param)
            x_st = float(lp.lattice.x(st))

            def own(st_, pairs):
                """这一列自己的线在这一站的读数：与别的列重合的线，在那一列印着数的地方是那一列的，去掉。"""
                out = []
                for c2, v in pairs:
                    others = [(r2_, p2_) for r2_, p2_, b in rows.get(st_, []) if (r2_, p2_) != key and _view_of(r2_) == view and abs(v - b) <= tol]
                    if not any(o in owner.get(id(c2), ()) for o in others):
                        out.append(v)
                return out

            def ok(st_, v, a):                                  # 读数 v 佐证“这一格是 a”：差不到容差，而且不比同一行别的列的数离得远
                if abs(v - a) > tol:
                    return False
                return all(abs(v - a) <= abs(v - b) + 1e-9 for r2_, p2_, b in rows.get(st_, []) if (r2_, p2_) != key and _view_of(r2_) == view)

            def side(a, before):
                """这一站以前（以后）离它最近、有读数佐证 a 的位置：返回 (位置的站号坐标, 读数)。整条线在这一站另一侧的线段，取它靠这一站的端头。"""
                cand = [(s2, [v for v in own(s2, _read_pairs(lp, cs, view, s2)) if ok(s2, v, a)]) for s2 in stations if (s2 < st if before else s2 > st)]
                for c2 in cs:
                    if (c2.xmax < x_st - 1e-6) if before else (c2.xmin > x_st + 1e-6):
                        xe = c2.xmax if before else c2.xmin
                        v = _at_station(c2, xe)
                        if np.isfinite(v):
                            s2, val = (xe - lp.lattice.x0) / lp.lattice.d, float(base["sign"] * (v - base["y"]) / lp.s_t)
                            cand.append((s2, own(s2, [(c2, val)]) if ok(s2, val, a) else []))
                cand = [(s2, vs) for s2, vs in cand if vs]
                return min(cand, key=lambda t: abs(t[0] - st)) if cand else (None, [])

            here = own(st, _read_pairs(lp, cs, view, st))
            hit = next(((how, a) for how, a in cands if any(ok(st, v, a) for v in here)), None)
            why = "这条线画到了这一站，读数相同"
            if hit is None and not here:                         # 这一站没画：前后两头都有、读数相同的才算
                sides = [((how, a),) + side(a, True) + side(a, False) for how, a in cands]
                both = next((s_ for s_ in sides if s_[2] and s_[4]), None)
                if both:
                    hit, why = both[0], "这条线在这里没画，前后两头都画着，读数相同"
                elif any(s_[2] or s_[4] for s_ in sides):
                    res["线只在一侧有"] += 1
                    unfilled(c.label, "核不了：这一列的线只在这一站的一侧有", st)
                    continue
                else:
                    res["没法核"] += 1                           # 图上没有这一列的线可核
                    unfilled(c.label, "没法核：图上没有这一列的线可核", st)
                    continue
            if hit:
                ot.cells[(st, c.role, c.param)] = (hit[1], hit[0], cell[2], cell[3])
                res[hit[0]] += 1
                res["补的格"].setdefault((c.label, hit[0], hit[1], why), []).append(st)
            else:
                res["对不上"] += 1
                unfilled(c.label, "对不上：线画到了这里，读数与同上、同左的数都不同", st)
                res["明细"].append(f"{st:g} 号站“{c.label}”：空格；图上这一列的线在这里读 {[round(v, 1) for v in here]}，与{'、'.join(how for how, _ in cands)}的数 {[a for _, a in cands]} 都不同")
    return res


def _check_slashes(lp, rest):
    """斜线格按“这里没有这个点”理解，拿图上这一列的线核：线没画到这一站（或画到这里收到了中线）就相符；画到了就记下来。
    读数与同一行别的列印着的数相同的，是那一条线的（两条线在这个站重合成一条），不算。
    平底边线的斜线另有惯例：船底不是平的站上不写平底边线，半宽水线图里船底与舭部的交线却照画——这一类单独计数，不算对不上。"""
    ot = lp.ot
    res = dict(斜线格数=0, 线没画到这一站=0, 不是平底=0, 线画到了这一站=0, 没法核=0, 明细=[])
    lab = {(c.role, c.param): c.label for c in ot.columns}
    sl = [(st, r, p) for (st, r, p), v in ot.cells.items() if v[0] is None and v[1].strip() == "/"]
    if not sl:
        return res
    tol, wit = _witnesses(lp, rest)
    cur = _identity_curves(lp)
    rows = _printed(ot)
    for st, r, p in sl:
        res["斜线格数"] += 1
        view = _view_of(r)
        bottom = [b for r2, p2, b in rows.get(st, []) if r2 == "bottom"]
        if r == "bl" and bottom and bottom[0] > tol:
            res["不是平底"] += 1                                # 型值表的惯例：平底边线只写在船底是平的站上；半宽水线图里那条线是船底与舭部的交线，照画
            continue
        cs = _lines_of(lp, rest, wit, cur, view, r, p)
        others = [b for r2, p2, b in rows.get(st, []) if (r2, p2) != (r, p) and _view_of(r2) == view]
        here = [v for v in _readings(lp, cs, view, st) if abs(v) > tol and all(abs(v - b) > tol for b in others)]
        if not cs:
            res["没法核"] += 1
        elif here:
            res["线画到了这一站"] += 1
            res["明细"].append(f"{st:g} 号站“{lab.get((r, p), r)}”：斜线；图上这一列的线画到了这一站，读 {[round(v, 1) for v in here]}")
        else:
            res["线没画到这一站"] += 1
    return res


def slash_reasons(lp):
    """斜线格（和补不上的空格）“这里没有这个点”的依据，从同一行的别的列看：水线低于这一站的船底，或高于甲板边线；平底边线在船底不是平的站上没有。
    只对查得到的格给依据；查不到的不硬给。表头里的数（水线高度）按 label_units 定的单位换成型值表的单位。"""
    ot = lp.ot
    res = dict(水线低于船底=0, 水线高于甲板=0, 船底不是平的=0, 明细=[])
    if not getattr(lp, "lab_f", None):
        return res
    k = lp.lab_f / lp.s_t                                   # 表头数字 → 型值表的单位
    nums = [v[0] for v in ot.cells.values() if v[0] is not None]
    tol = MATCH_TOL * float(np.max(np.abs(nums))) + 0.5 * ot.resolution if nums else 0.0
    lab = {(c.role, c.param): c.label for c in ot.columns}
    for (st, r, p), v in sorted(ot.cells.items()):
        if v[0] is not None or v[1].strip() not in ("", "/"):
            continue
        bottom, deck = ot.get(st, "bottom"), ot.get(st, "deck_z")
        if bottom is None or bottom[0] is None:
            continue
        tag = f"{st:g} 号站“{lab.get((r, p), r)}”" + ("：斜线；" if v[1].strip() == "/" else "：空格；")
        if r == "wl" and p is not None:
            z = p * k
            if z < bottom[0] - tol:
                res["水线低于船底"] += 1
                res["明细"].append(tag + f"这一站船底高 {bottom[0]:g}，这条水线在船底以下，没有这个点")
            elif deck and deck[0] is not None and z > deck[0] + tol:
                res["水线高于甲板"] += 1
                res["明细"].append(tag + f"这一站甲板边线高 {deck[0]:g}，这条水线在甲板以上，没有这个点")
        elif r == "bl" and bottom[0] > tol:
            res["船底不是平的"] += 1
            res["明细"].append(tag + f"这一站船底高 {bottom[0]:g}，不是平底，没有平底边线")
    return res


def _rematch(lp, rest, S):
    """表里补了数以后，按已经定下的基准线、方向、比例把两个侧视图的线重新认一遍。"""
    ot = lp.ot
    Y = np.array([c.at_x(lp.lattice.x(S)) for c in lp.curves])
    plan_cols = [("bl", None, lp.along(S, "bl"))] + [("wl", z, lp.along(S, "wl", z)) for z in sorted({p for (st, r, p) in ot.cells if r == "wl" and p is not None})] + [("deck_y", None, lp.along(S, "deck_y"))]
    prof_cols = [("bottom", None, lp.along(S, "bottom"))] + [("buttock", b, lp.along(S, "buttock", b)) for b in sorted({p for (st, r, p) in ot.cells if r == "buttock" and p is not None})] + [("deck_z", None, lp.along(S, "deck_z"))]
    cols, colmap, _, refmax, tol = _prepare(plan_cols, lp.along(S, "deck_y"), ot.resolution)
    V = lp.plan["sign"] * (Y - lp.plan["y"]) / lp.s_t
    lp.plan["matches"] = match_curves(V, np.isfinite(V), lp.curves, cols, colmap, refmax, tol, ot.resolution, prec=1.0 / lp.s_t)
    cols, colmap, _, refmax, tol = _prepare(prof_cols, lp.along(S, "deck_z"), ot.resolution)
    V = lp.prof["sign"] * (Y[rest] - lp.prof["y"]) / lp.s_t
    lp.prof["matches"] = match_curves(V, np.isfinite(V), [lp.curves[i] for i in rest], cols, colmap, refmax, tol, ot.resolution, prec=1.0 / lp.s_t)
    _set_matches(lp, rest)


def label_units(lp, body_curves, wl, tbl, S, xs_all, ys_all):
    """水线、纵剖线表头里的数字（“500WL”“1000剖”）一个单位是多少图纸单位。
    它和型值表数字的单位可能差十的整数倍：表里的数写成厘米、分米时，水线、纵剖线一般仍按毫米写。候选是 s_t × 10 的整数次方。证据有两条：
    ① 图上横贯全图的长横线——半宽水线图里的纵剖线、纵剖面图里的水线画成长横线时，它们的位置 = 基准线 + 方向 × f × 数字；
    ② 横剖线图里的剖面曲线与型值表对不对得上。按 ① ② 合计对得最多的定（并列时取离 s_t 近的）；两条证据都没有时取 s_t。
    返回 (f, 证据字典, 按 f 找到的横剖线图)。"""
    nums = {"buttock": sorted({p for (st, r, p) in lp.ot.cells if r == "buttock" and p is not None}),
            "wl": sorted({p for (st, r, p) in lp.ot.cells if r == "wl" and p is not None})}
    lines = np.array(sorted(set(round(g, 6) for g in lp.grid_y)))

    def line_hits(f):
        n = 0
        for key, base in (("buttock", lp.plan), ("wl", lp.prof)):
            v = np.array(nums[key], float)
            if len(v) < 2 or not len(lines):
                continue
            step = float(np.median(np.diff(v)))
            for x in v:
                if np.min(np.abs(lines - (base["y"] + base["sign"] * f * x))) <= 0.02 * f * step:
                    n += 1
        return n
    cands = []
    for j in (0, -1, 1, -2, 2, -3, 3):
        f = float(lp.s_t * 10.0 ** j)
        hits = line_hits(f)
        body = _body_search(lp, body_curves, wl, tbl, S, xs_all, ys_all, f, slack=0.5 * lp.ot.resolution * lp.s_t)
        n = sum(b["n"] for b in body.values()) if body else 0
        cands.append(dict(j=j, f=f, lines=hits, body=body, n=n,
                          resid=(sum(b["resid"] * b["n"] for b in body.values()) / n) if n else 1.0))
    cands.sort(key=lambda c: (c["lines"], c["n"], -c["resid"], -abs(c["j"])), reverse=True)
    top = cands[0]
    if top["n"] >= 2 or top["lines"] >= 2:
        how = (f"横剖线图里的剖面按它对上了 {top['n']} 个站号" if top["n"] >= 2 else "") \
            + ("；" if top["n"] >= 2 and top["lines"] >= 2 else "") \
            + (f"图上 {top['lines']} 条长横线的位置与它相符" if top["lines"] >= 2 else "")
    else:
        how = "没有证据：按与型值表数字相同的单位理解"
    ev = dict(f=top["f"], 相对型值表的数=top["f"] / lp.s_t, 依据=how, 对上的站号=top["n"], 相符的长横线=top["lines"],
              各候选=[dict(倍数=c["f"] / lp.s_t, 对上的站号=c["n"], 相符的长横线=c["lines"]) for c in sorted(cands, key=lambda c: c["j"])])
    return top["f"], ev, top["body"]


def _vline_handles(fd, x):
    """诊断用：离 x 最近的那条竖线（和它画在同一个 x 上的）的句柄和长度（图纸单位，从长到短）。站线格的站号位置就是套在这条线上的。"""
    nearest = min((vx for vx, ya, yb, h in fd.vlines), key=lambda vx: abs(vx - x))
    return [dict(handle=h, length=float(yb - ya)) for vx, ya, yb, h in sorted(fd.vlines, key=lambda v: v[1] - v[2]) if vx == nearest and h]


def _cand_record(c, curves):
    """诊断用：一个视图的候选——基准线、方向、比例、认出的曲线有几条，以及每条认出的线的句柄和身份。"""
    return dict(y=c["y"], sign=c["sign"], s_t=c["s_t"], n=c["n"], shape=c["shape"], spread=c["spread"], resid=c["resid"],
                matched=[dict(handle=curves[m["ci"]].handle, role=m["role"], param=m["param"], stations=m["n"]) for m in c["matches"] if m["ok"]])


def _analyze_in_frame(ot, d, frame, snap=None):
    fd = framed(d, frame)
    lp = LinesPlan(ot); lp.frame = frame; lp.fd = fd
    S = np.array(ot.stations())
    lats = find_lattices(fd, S)
    if not lats:
        lp.notes.append(f"[坐标架 {frame} 度] 没有找到等间距的站线格。")
        lp.registration_trace = dict(frame=frame, steps=[])          # 诊断：没有站线格，后面的步骤都没有开始
        return lp
    # 型值表的矩形，换到当前坐标架里（表和视图可能转得不一样）
    rot = ot.t.to(frame)
    corners = [rot(x, y) for x in (ot.t.cols[0], ot.t.cols[-1]) for y in (ot.t.rows[0], ot.t.rows[-1])]     # cols、rows 本来就在找表的坐标架里
    exclude = [(min(c[0] for c in corners), max(c[0] for c in corners), min(c[1] for c in corners), max(c[1] for c in corners))]
    deck_y, deck_z = lp.along(S, "deck_y"), lp.along(S, "deck_z")
    best = None
    steps = []                                                   # 诊断：每个站线格假设各走到了哪一步。配准失败时写进 registration.json（见 registration_evidence）
    seed = _seed_lattice(d, ot)                                  # 诊断：全局的单位证据（传进来的 snap）是从哪个站线格换出来的
    for lat in lats:
        S0 = sorted(lat.matched)
        lo, hi = sorted((float(lat.x(S0[0])), float(lat.x(S0[-1]))))
        span = hi - lo
        grid_y = [y for y, x0, x1, h in fd.hlines if min(x1, hi + 0.05 * span) - max(x0, lo - 0.05 * span) >= 0.9 * (span * 1.1)]
        grid_y = [g["v"] for g in cluster(grid_y, 0.01 * fd.scale)]
        # 单位证据按这个站线格自己的间距换（T36）：传进来的 snap 是从全局那一个站线格换的，型值表自己的列线被当成它时换得不对，
        # 型值表的数又取得粗（各条线自己对各列给不出比例）时，这个站线格假设就因为没有可用的比例候选而被整个否掉。
        # 这个站线格自己换不出来（没有带单位的站距、套上的站不到六成）时，仍用传进来的那一个。换法、门槛和以前一样（provisional_units）。
        # 只有比例的候选用这份；回归出来的比例取整时仍按传进来的全局那一个（frame_candidates 的 snap_to）：按自己换的取整，自检用的那张型线图的比例
        # 会从 0.99999984 取整成 1.0，首柱那一段就拼不出剖面（ring_without_section）——拼船壳在这一点上有个临界，没有查，这次不碰拼船壳的代码
        own = provisional_units(d, ot, lat)
        here = own if own is not None else snap
        step = dict(x0=float(lat.x0), step=float(lat.d), stations=sorted(lat.matched),
                    station_lines={f"{s:g}": _vline_handles(fd, x) for s, x in sorted(lat.matched.items())},
                    long_lines=[dict(y=float(y), handles=_line_handles(lp, y)) for y in grid_y],
                    # 诊断：套上的“站线格”是不是型值表自己的列线（只有表、没有画视图的图会这样）；贯穿它的长横线里有几条是表自己的行线。
                    # 这里的 1% 只用于这句诊断，不参与任何判断
                    lattice_in_table=bool([e for e in exclude if e[0] - 0.01 * lat.d <= lo and hi <= e[1] + 0.01 * lat.d]),
                    long_lines_in_table=sum(1 for y in grid_y if any(e[2] <= y <= e[3] for e in exclude)),
                    # 诊断：这一步用的单位证据是自己换的还是全局的；全局那个站线格是不是这一个（不是的时候，它是不是型值表自己的格）
                    unit_evidence=dict(snap=None if here is None else float(here), own=None if own is None else float(own), from_this_lattice=own is not None,
                                       global_seed_lattice_is_this=_same_lattice(seed[1], lat) if seed is not None else None))
        steps.append(step)
        if not grid_y:
            step["stopped"] = "站线格找到了，但没有贯穿它的长横线：基准线的候选是空的"
            continue
        curves = collect_curves(fd, lat, grid_y, exclude)
        step["curves"] = [c.handle for c in curves]
        sx = lat.x(S)
        Y = np.array([c.at_x(sx) for c in curves])
        plan_cols = [("bl", None, lp.along(S, "bl"))] + [("wl", z, lp.along(S, "wl", z)) for z in sorted({p for (st, r, p) in ot.cells if r == "wl" and p is not None})] + [("deck_y", None, deck_y)]
        step["plan_trace"] = []                                  # 诊断：每条候选基准线、每个方向为什么没有留下候选
        ph = frame_candidates(Y, curves, grid_y, deck_y, plan_cols, S, res=ot.resolution, snap=here, trace=step["plan_trace"], snap_to=snap)
        step["plan"] = [_cand_record(c, curves) for c in ph]
        if ph:
            # 诊断：带单位的文字和站线格给出的比例（自己换的这一份）和留下的半宽水线图候选拟合出来的比例相不相容（相差不到 5% 才算相近）
            step["unit_evidence"]["seeds"] = [float(s) for s, *_ in _seed_from_units(here)]
            step["unit_evidence"]["plan_scale_within_5pct_of_a_seed"] = [bool(any(abs(c["s_t"] / s - 1) <= 0.05 for s in step["unit_evidence"]["seeds"])) for c in ph]
        if not ph:
            step["stopped"] = "半宽水线图没有候选：每条长横线、每个方向都试过，都没有留下候选（逐条的原因在 plan_trace）"
            continue
        step["profile"] = []
        for plan in ph[:3]:                                   # 半宽水线图的前三名各试一次纵剖面图，取两者合计认出最多的
            Bmax = view_height(lp, S, "plan", plan["s_t"])
            lo_p, hi_p = sorted((plan["y"], plan["y"] + plan["sign"] * Bmax * 1.05))
            rest = [i for i, c in enumerate(curves) if not (c.ymin >= lo_p - 1e-6 and c.ymax <= hi_p + 1e-6)]
            prof_cols = [("bottom", None, lp.along(S, "bottom"))] + [("buttock", b, lp.along(S, "buttock", b)) for b in sorted({p for (st, r, p) in ot.cells if r == "buttock" and p is not None})] + [("deck_z", None, deck_z)]
            tried = dict(plan=_cand_record(plan, curves), rest=[curves[i].handle for i in rest], band=[float(lo_p), float(hi_p)],
                         baselines=[dict(y=float(y), handles=_line_handles(lp, y)) for y in grid_y if y != plan["y"]], profile_trace=[])
            step["profile"].append(tried)
            # snap 和半宽水线图那一步一样传进来（T36）：型值表没有参照列、数又取得粗（分米整数）时，各条线自己给出的比例离散都过不了门槛，
            # 纵剖面图的比例候选只能来自带单位的文字和站线格。漏了它，这种图两个视图就对不上。共同的比例（s_fixed）这一条判断没有变
            prh = frame_candidates(Y[rest], [curves[i] for i in rest], [y for y in grid_y if y != plan["y"]], deck_z, prof_cols, S, s_fixed=plan["s_t"], res=ot.resolution, snap=here, trace=tried["profile_trace"], snap_to=snap)
            tried["profile"] = [_cand_record(c, [curves[i] for i in rest]) for c in prh]
            if not prh:
                continue
            prof = prh[0]
            score = (plan["shape"] + prof["shape"], plan["n"] + prof["n"])
            if best is None or score > best[0]:
                best = (score, lat, grid_y, curves, plan, prof, rest, ph, prh)
        if not any(t["profile"] for t in step["profile"]):
            step["stopped"] = "纵剖面图没有候选：半宽水线图的候选各试了一次，都找不到和它比例相同的纵剖面基准线（逐条的原因在 profile_trace）"
    lp.registration_trace = dict(frame=frame, steps=steps)
    if best is None:
        lp.notes.append(f"[坐标架 {frame} 度] 找到了站线格，但没有一对长横线能让半宽水线图、纵剖面图的曲线同时对上型值表。")
        return lp
    _, lp.lattice, lp.grid_y, lp.curves, lp.plan, lp.prof, rest, lp.plan_all, lp.prof_all = best
    lp.rest = rest                                              # 纵剖面图的线在 lp.curves 里的下标
    lp.s_t = lp.plan["s_t"]
    _set_matches(lp, rest)
    # ---------- 型值表里的空格：拿已经认出来的线核“同上 / 同左 / 这里没有这个点”，补上以后把两个侧视图再认一遍 ----------
    # 补上一格，这一列的数字就多一格，原来认不出的线这会儿认得出，又能多核几格：所以补一回、重认一回，直到不再增加
    ev, fills = None, {}
    for _ in range(4):
        ev = fill_blanks(lp, rest)
        for k, v in ev["补的格"].items():
            fills.setdefault(k, []).extend(v)
        if not ev["同上"] + ev["同左"]:
            break
        _rematch(lp, rest, S)
    lp.blank_evidence = {k: sum(len(v) for (lab, how, a, why), v in fills.items() if how == k) for k in ("同上", "同左")}
    lp.blank_evidence.update({k: ev[k] for k in ("线只在一侧有", "对不上", "没法核")})
    unfilled = [f"“{lab}”列空格没有补（{why}）：站 {', '.join(f'{s:g}' for s in sorted(sts))}" for (lab, why), sts in sorted(ev["未补"].items())]
    lp.blank_evidence["明细"] = [f"“{lab}”列按“{how}”补成 {a:g}：站 {', '.join(f'{s:g}' for s in sorted(sts))}；{why}"
                                 for (lab, how, a, why), sts in sorted(fills.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2]))] + unfilled + ev["明细"]
    lp.slash_evidence = _check_slashes(lp, rest)
    # ---------- 横剖线图 ----------
    plan, prof = lp.plan, lp.prof
    Bmax = view_height(lp, S, "plan", lp.s_t); Hmax = view_height(lp, S, "prof", lp.s_t)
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
    if not (np.isfinite(deck_y).any() and np.isfinite(deck_z).any()):   # 型值表里没有甲板边线的两列：纵剖面图画到多高表里没有数，拿候选剖面里最高的一个的高度当（见 _body_search）
        lp.body_height = _drawn_body_height(lp, S, body_curves)
    lp.lab_f, lp.label_evidence, lp.body = label_units(lp, body_curves, wl, tbl, S, xs_all, ys_all)
    lp.slash_evidence["这里没有这个点的依据"] = slash_reasons(lp)
    lp.body_curves = body_curves
    if not lp.body:
        lp.notes.append("横剖线图：没有找到能让剖面曲线与型值表行对上的中线、基线。")
    return lp


# ---------------- 比例与单位的证据 ----------------

P_INSUNITS = {1: "inch", 2: "feet", 4: "mm", 5: "cm", 6: "m"}
P_SCALE = re.compile(r"^(?:比例|scale)[:：=]?1[:：/](\d+(?:\.\d+)?)$", re.I)      # 标题栏的“比例 1:50”“SCALE 1:50”
P_LABEL_NAMES = ("站距", "船宽", "型宽", "总长", "最大船长", "船长", "型深", "两柱间长", "垂线间长", "最大梁拱", "梁拱", "艏舷弧", "艉舷弧")
P_VALUE = re.compile(r"^(\d+(?:\.\d+)?)\s*(mm|cm|m|米|毫米|厘米)?$", re.I)
LABEL_EN = {                                   # 英文图上的项目名（去掉空格、不分大小写）→ 同一个量的中文名；回执里的名字不变，图上的写法另记
    "framespacing": "站距", "stationspacing": "站距", "spacingofframes": "站距",
    "mouldedbreadth": "型宽", "moldedbreadth": "型宽", "mouldedbeam": "型宽", "breadth": "型宽", "beam": "型宽",
    "lengthb.p.": "两柱间长", "lengthbp": "两柱间长", "lbp": "两柱间长", "lengthp.p.": "垂线间长", "lpp": "垂线间长",
    "lengthoverall": "总长", "overalllength": "总长", "lengtho.a.": "总长", "lengthoa": "总长", "loa": "总长", "length": "船长",
    "mouldeddepth": "型深", "moldeddepth": "型深", "depthmoulded": "型深", "depth": "型深",
    "maximumcamber": "最大梁拱", "deckcamber": "最大梁拱", "camber": "最大梁拱",
    "forwardsheer": "艏舷弧", "sheerforward": "艏舷弧", "sheerfwd": "艏舷弧", "aftersheer": "艉舷弧", "sheerafter": "艉舷弧", "sheeraft": "艉舷弧",
}


def canon_label(name):
    """项目名换成回执用的那个（中文图上原样；英文图上的写法换成同一个量的中文名）。"""
    return LABEL_EN.get(name.lower(), name)
TO_M = {"mm": 0.001, "毫米": 0.001, "cm": 0.01, "厘米": 0.01, "m": 1.0, "米": 1.0, "inch": 0.0254, "feet": 0.3048}


def _g(t, k):
    return t[k] if isinstance(t, dict) else getattr(t, k)


def pair_labels(texts, labels=P_LABEL_NAMES, raw=None):
    """“项目:”文字与同一行里的“数值”文字配对。返回 [(项目, 数值, 单位或 None, (项目的句柄, 数值的句柄))]。
    项目和数值通常是分开的两个文字，数值紧跟在项目右边；整张图左右镜像过以后数值在项目左边，所以两种读法各配一遍，取配得多的一种。
    写在同一个文字里的（“型深:4.68m”）也能认。项目名用英文写的（Frame spacing、Breadth……见 LABEL_EN）也认，返回时换成同一个量的中文名；
    raw 是个字典时，把每个项目在图上的写法记进去（{中文名: 图上的写法}）。"""
    names = sorted(list(labels) + list(LABEL_EN), key=len, reverse=True)
    alt = "|".join(re.escape(n) for n in names)
    one = re.compile(r"^(" + alt + r")[:：=]*(\d+(?:\.\d+)?)\s*(mm|cm|m|米|毫米|厘米)?$", re.I)
    lab = re.compile(r"^(?:" + alt + r")[:：]?$", re.I)
    out, labs, vals = [], [], []
    for t in texts:
        s = _g(t, "text").replace(" ", "")
        m = one.match(s)
        if m:
            unit = m.group(3).lower() if m.group(3) else None
            if raw is not None:
                raw[canon_label(m.group(1))] = m.group(1)
            out.append((canon_label(m.group(1)), float(m.group(2)), {"米": "m", "毫米": "mm", "厘米": "cm"}.get(unit, unit), (_g(t, "handle"),) * 2))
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
        name = lab.match(_g(a, "text").replace(" ", "")).group(0).rstrip(":：")
        if raw is not None:
            raw[canon_label(name)] = name
        out.append((canon_label(name), float(mv.group(1)), {"米": "m", "毫米": "mm", "厘米": "cm"}.get(unit, unit), (_g(a, "handle"), _g(b, "handle"))))
    return out


def _label_pairs_in_frames(d):
    """图上的“项目: 数值单位”文字配对。图可能整体转了 90 度的整数倍，或者斜着画了一个角度：在各坐标架里各配一遍，取配得多的那个坐标架的结果。"""
    best = []
    for frame in frames_of(d):
        out = pair_labels(framed(d, frame).texts)
        if len(out) > len(best):
            best = out
    return best


def _seed_lattice(d, ot):
    """全局那一个站线格：各个坐标架里套上站号最多的头一个（provisional_units 不指定站线格时用它）。没有时是 None。"""
    stations = np.array(ot.stations())
    best = None                                               # 各坐标架里套上站号最多的那个站线格（图整体转过时，别的坐标架里表格的列线也会像一格站线）
    for frame in frames_of(d):
        lats = find_lattices(framed(d, frame), stations)
        if lats and (best is None or len(lats[0].matched) > len(best[1].matched)):
            best = (frame, lats[0])
    return best


def _same_lattice(a, b):
    """两个站线格假设是不是同一个：按 find_lattices 里认“同一条起点线、同一个间距”的写法比（只用于诊断）。"""
    key = lambda t: (round(t.x0 / (0.05 * t.d)), round(t.d / (0.05 * t.d)))
    return bool(a is not None and b is not None and len(a.matched) == len(b.matched) and key(a) == key(b))


def provisional_units(d, ot, lat=None):
    """认视图之前就能拿到的“每米多少图纸单位”：图上写着单位的“站距”文字对站线格的间距（站线格只按站号找，不靠比例）；
    没有这种文字时才退回 DXF 头的 $INSUNITS（按“模型空间 1:1 画”理解，只是惯例，图是按比例缩着画的时候就不对）。
    拿不到返回 None——这只用来把回归出来的比例取整到十的整数次方。
    lat：给了的时候按这一个站线格的间距换（配准时每个站线格假设各用自己换出来的，见 _analyze_in_frame）；不给时用 _seed_lattice 的全局那一个。
    全局那一个有个毛病：型值表自己的列线等距、套上的站号不比视图的站线格少时，取到的是表自己的格（T36 查出），换出来的“每米多少图纸单位”不对。"""
    stations = np.array(ot.stations())
    best = (None, lat) if lat is not None else _seed_lattice(d, ot)
    vals = []
    if best is not None and len(best[1].matched) >= 0.6 * len(stations):
        for name, val, unit, h in _label_pairs_in_frames(d):
            if name == "站距" and unit and val:
                vals.append(abs(best[1].d) / (val * TO_M[unit]))
        pos = station_positions_of(ot)                      # 型值表里另写着每站的纵向位置（“纵向位置(m)”）时，它也给出站距
        if pos and pos["ok"] and pos["spacing_m"]:
            vals.append(abs(best[1].d) / abs(pos["spacing_m"]))
    if vals:
        return float(np.median(vals))
    ins = d.doc.header.get("$INSUNITS")
    return (1 / TO_M[P_INSUNITS[ins]]) if P_INSUNITS.get(ins) else None


def table_power(units_per_m, table_per_drawing, tol=0.02):
    """图上采用的比例和“型值表的数对图上曲线的比例”对不对得上。半宽在图上的长度 = 型值表的数 × table_per_drawing；
    型值表的数是十进的米制长度（米、分米、厘米、毫米……）时，units_per_m / table_per_drawing 应当是十的整数次方。
    对得上返回那个次方（型值表的数是 10^-j 米一个），对不上返回 None——多半是图按比例缩着画，文件头的比例不能单独采用。"""
    if not units_per_m or not table_per_drawing:
        return None
    r = float(units_per_m) / float(table_per_drawing)
    j = round(math.log10(r))
    return j if abs(r / 10.0 ** j - 1) < tol else None


def unit_evidence(d, lp, given=None):
    """收集“图纸单位是多少米”的证据，每条给出由它算出的“每米有多少图纸单位”；并说明这些证据是否一致。
    定单位用图上带单位的文字（站距、船宽、船长各对站线格、型值表）；DXF 头的 $INSUNITS 只说明图纸单位叫什么，
    按“模型空间 1:1 画”理解才给出比例——图是按比例缩着画的（例如 1:50）时它与文字不符，所以只在没有文字时才单独用它，并标明。
    标题栏的“比例 1:N”和文件头的单位合起来也是一条带单位的证据；可是模型空间常常是 1:1 画的、标题栏写的是打印比例，
    所以这条证据先拿型值表的数对图上曲线的比例核一下（table_power），核不上就不采用。
    只有文件头可用时同样先核：核不上就是图按比例缩着画，文件头的比例不能单独采用——不猜是几比几，units_per_m 给 None，
    problem 给 scale_conflict，两头各是多少记在 conflict 里。
    没写单位的数不单独定单位（米、分米、厘米差十倍，光看数值分不出）；图上已经有带单位的证据时，它按十进单位里对得上的那一个
    换算出来必须与那个证据一致，算一条旁证。
    given：调用方核对过图纸以后用 --units-per-m 给的“每米多少图纸单位”。照样拿图核，图上有带单位的文字时还要和它一致；
    图上没有带单位的文字时它就是唯一的依据，basis 里写明是调用方给的。"""
    ev = []
    ins = d.doc.header.get("$INSUNITS")
    head = 1 / TO_M[P_INSUNITS[ins]] if P_INSUNITS.get(ins) else None
    if head:
        ev.append(dict(source="DXF 头 $INSUNITS", raw=f"{ins}（{P_INSUNITS[ins]}）；按模型空间 1:1 画理解才是比例，图按比例缩着画时就不符", units_per_m=head, handle=None))
    S = lp.ot.stations()
    deck = lp.col("deck_y")
    drawn = None if deck else plan_breadth_drawn(lp)       # 型值表里没有甲板边线半宽这一列：半宽水线图里最外面一条线的宽度，只作旁证（见 _breadth_corroboration）
    b2 = 2 * lp.s_t * max(deck.values()) if deck else drawn
    geo = {k: v for k, v in {"站距": abs(lp.lattice.d), "船宽": b2, "型宽": b2, "船长": abs(lp.lattice.d) * max(S), "两柱间长": abs(lp.lattice.d) * max(S),
                             "垂线间长": abs(lp.lattice.d) * max(S)}.items() if v is not None}     # 同一个量在图上的长度（图纸单位）
    unlabeled = []
    for name, val, unit, h in pair_labels(lp.fd.texts):                  # 换到图正着放的坐标架里配对（图可能整体转过）
        if not unit:
            unlabeled.append((name, val, h))
            continue
        m = val * TO_M[unit]
        if name == "站距":
            ev.append(dict(source="图上文字“站距” 对 站线格间距", raw=f"{name} {val}{unit}；站线格每站 {abs(lp.lattice.d):.2f} 图纸单位", units_per_m=abs(lp.lattice.d) / m, handle=h))
        elif name in ("船宽", "型宽") and deck:
            ev.append(dict(source=f"图上文字“{name}” 对 型值表最大甲板半宽 × 2", raw=f"{name} {val}{unit}；型值表最大半宽 {max(deck.values()):g}", units_per_m=2 * lp.s_t * max(deck.values()) / m, handle=h))
        elif name in ("船宽", "型宽"):
            ev.extend(_breadth_corroboration(name, val, unit, m, drawn, ev, h))
        elif name in ("船长", "两柱间长", "垂线间长"):
            ev.append(dict(source=f"图上文字“{name}” 对 站线格总长", raw=f"{name} {val}{unit}；站线格 0–{max(S):g} 号站", units_per_m=abs(lp.lattice.d) * max(S) / m, handle=h))
    for t in lp.fd.texts:
        m = P_SCALE.match(_g(t, "text").replace(" ", ""))
        if not (m and head):
            continue
        k, n = head / float(m.group(1)), float(m.group(1))
        agree = table_power(k, lp.s_t) is not None
        ev.append(dict(source=f"图上文字“比例 1:{n:g}” × DXF 头单位", handle=_g(t, "handle"),
                       raw=(f"比例 1:{n:g}，文件头是 {P_INSUNITS[ins]}：每米 {k:.4g} 个图纸单位；和型值表的数对图上曲线的比例（每个数 {lp.s_t:.4g} 个图纸单位）相符" if agree else
                            f"比例 1:{n:g}，文件头是 {P_INSUNITS[ins]}：每米 {k:.4g} 个图纸单位；可是型值表的数对图上曲线是每个数 {lp.s_t:.4g} 个图纸单位，"
                            "和它不是十进的米制关系——这行字多半是打印比例，模型空间是按 1:1 画的：不采用"),
                       units_per_m=k if agree else None))
    by_text = [e["units_per_m"] for e in ev if e.get("units_per_m") and e["source"].startswith("图上文字")]
    for name, val, h in unlabeled:
        known = by_text or [e["units_per_m"] for e in ev if e.get("units_per_m")]
        hit = None
        if name in geo and val and known:
            for j in range(-3, 4):                              # 米、分米、厘米、毫米……里与已有证据一致的那一个
                c = geo[name] / (val * 10.0 ** j)
                if any(abs(c / kk - 1) < 0.05 for kk in known):
                    hit = (c, j)
                    break
        if hit:
            ev.append(dict(source=f"图上文字“{name}”（没写单位，旁证）", raw=f"{name} {val:g}，没写单位；当它是 {val * 10.0 ** hit[1]:g} 米时与图上同一个量（{geo[name] / hit[0]:g} 米）相符",
                           units_per_m=hit[0], handle=h))
        else:
            ev.append(dict(source=f"图上文字“{name}”", raw=f"{val:g}（没写单位，不能单独定单位）", units_per_m=None, handle=h))
    pos = station_positions_of(lp.ot)                      # 型值表里的纵向位置（“纵向位置(m)”那一列）：每站的米数对站线格的间距
    if pos and pos["ok"]:
        ev.append(dict(source="图上文字“纵向位置” 对 站线格每站", handle=(pos["handles"] or [None])[0],
                       raw=f"型值表 {pos['n']} 个站的纵向位置：每站 {pos['spacing_m']:g} 米（{pos['unit']}）；站线格每站 {abs(lp.lattice.d):.2f} 图纸单位",
                       units_per_m=abs(lp.lattice.d) / abs(pos["spacing_m"])))
    pairs = [(float(dm["text"]), dm["measurement"]) for dm in d.dims if dm["text"] and is_number(dm["text"]) and dm["measurement"]]
    if pairs:
        r = np.array([a / b for a, b in pairs if b])
        ev.append(dict(source="尺寸标注：标注写的数 ÷ 图上量的数", raw=f"{len(r)} 个，中位数 {np.median(r):.4f}，{int(np.sum(np.abs(r / np.median(r) - 1) < 0.01))} 个与中位数相差不到 1%（只说明标注写的就是图纸单位，不说明是多少米）", units_per_m=None, handle=None))
    by_head = [e["units_per_m"] for e in ev if e.get("units_per_m") and e["source"].startswith("DXF 头")]
    by_text = [e["units_per_m"] for e in ev if e.get("units_per_m") and e["source"].startswith("图上文字") and "旁证" not in e["source"]]   # 没写单位的旁证不算带单位的文字
    notes = [e["source"] for e in ev if e.get("units_per_m") and e["source"].startswith("图上文字“比例")]
    text_k = float(np.median(by_text)) if by_text else None
    head_k = float(np.median(by_head)) if by_head else None
    given = float(given) if given else None
    k, problem = text_k, None
    if given is not None:                                             # 调用方给的：和图核；图上有带单位的文字时还要和它一致（文字互相矛盾时：和其中的一条一致就行，见 label_conflicts）
        if table_power(given, lp.s_t) is None or (text_k is not None and abs(text_k / given - 1) >= 0.02
                                                  and not any(abs(kk / given - 1) < 0.02 for kk in by_text)):
            problem = "scale_conflict"
        else:
            k = given
    elif head_k is not None and text_k is None:                        # 只有文件头：先拿型值表的数对图上曲线的比例核，核不上不采用
        if table_power(head_k, lp.s_t) is None:
            problem = "scale_conflict"
        else:
            k = head_k
    elif k is None:
        problem = "no_unit_evidence"
    if problem:
        k = None
    if k is None:
        basis = None
    elif given is not None:
        basis = (f"图上带单位的文字（调用方用 --units-per-m 给的每米 {given:g} 个图纸单位和它一致）" if text_k is not None and abs(text_k / given - 1) < 0.02 else
                 "调用方给定（图上带单位的文字互相矛盾，调用方给的和其中的一条一致；已核过它和型值表的数对图上曲线的比例相符）" if text_k is not None else
                 "调用方给定（图上没有带单位的文字；已核过它和型值表的数对图上曲线的比例相符）")
    elif text_k is not None:
        basis = notes[0] if len(notes) == len(by_text) else "图上带单位的文字"
    else:
        basis = "只凭 DXF 头的单位（按模型空间 1:1 画理解）"
    vals = [e["units_per_m"] for e in ev if e.get("units_per_m")]
    agree = sum(1 for v in vals if abs(v / k - 1) < 0.01) if (vals and k) else 0
    mismatch = dict(units_per_m=k, table_per_drawing=lp.s_t) if k and table_power(k, lp.s_t) is None else None     # 带单位的文字和型值表对不上：文字为准，列为弱项
    return dict(units_per_m=k, agree=f"{agree}/{len(vals)} 条带单位的证据一致" if k else None, basis=basis, problem=problem, mismatch=mismatch,
                conflict=None if problem != "scale_conflict" else dict(header=head_k, text=text_k, given=given, table_per_drawing=lp.s_t),
                table_per_drawing=lp.s_t, label_per_drawing=getattr(lp, "lab_f", None), label_evidence=getattr(lp, "label_evidence", None), evidence=ev)


LABEL_DEV = 0.01            # 图上带单位的文字各自算出的比例和采用值相差不到 1% 算一致（同 unit_evidence 的“一致”）
STATION_LABEL_X = 0.3       # 站号文字挨着站线：离那根线的横向距离不到站距的这么多
STATION_LABEL_Y = 0.5       # 同上：和站线上下范围相差不到站距的这么多
STATION_LABEL_MIN = 3       # 至少这么多站号文字才下结论；少数错位要到这么多个、又比对得上的多，才算站线格的编号错了
STATION_LINE_X = 0.01       # 站线格里的线：离站线的横向距离不到站距的这么多（同 collect_curves 认格子线）
WL_LABEL_TOL = 0.02         # 表头的水线数对长横线：相差不到相邻两条水线间距的 2% 算对上（同 label_units 里数长横线）
WL_LABEL_HALF = 0.5         # 贴着水线画的标注：和一条长横线差不多同高——相差不到相邻两条水线间距的这么多
WL_LABEL_XH = 3             # 同上：横向在线的两头各放宽这么多倍字高
WL_LONG_LINE = 0.9          # 长横线：盖住站线格总长（两头各放宽 WL_MARGIN）的这么多（同 _analyze_in_frame 里 grid_y 的取法）
WL_BAND = 1.05              # 贴着水线画的标注只看纵剖面图上下范围以内的：到 view_height 的这么多倍（同 registration_evidence）
WL_MARGIN = 0.05            # 站线格总长两头各放宽的比例（同 _analyze_in_frame）
P_EVIDENCE_NAME = re.compile(r"^图上文字[“\"]([^”\"]+)")


def label_conflicts(ue, lp, given=None):
    """图上带单位的文字各自算出的比例对不对得上（QA-08C：印的船宽、站距和图对不上；船长印了两遍、数不一样）。
    unit_evidence 取中位数，只报“几条里几条一致”：少数对不上的被多数压掉，不留痕迹。这里把对不上的逐条列出来，看两条独立证据分不分得出来：
      对不上的各条和“型值表的数对图上曲线的比例”（table_power）不符、采用值和它相符——是这几条文字印错了，记弱项 labelled_dimension_outlier；
      分不出来（对不上的和型值表的比例也相符，或者型值表的比例对谁都不符，或者对不上的就是仅有的几条）——两条建模路径都不建模（labelled_dimensions_conflict）；
      调用方用 --units-per-m 给了比例——按调用方给的算，记弱项 labelled_dimensions_resolved_by_caller。
    型值表里“纵向位置”那一列不在这里判：它和站线格对不上另有判定（弱项 station_positions_mismatch），不再按文字互相矛盾拦一次。
    都一致、或者拿不到比例时返回 None（回执和以前一样）。"""
    k = ue.get("units_per_m")
    items = [e for e in ue.get("evidence") or [] if e.get("units_per_m") and str(e.get("source", "")).startswith("图上文字") and "旁证" not in e["source"]
             and not e["source"].startswith("图上文字“纵向位置”")]
    off = [e for e in items if k and abs(e["units_per_m"] / k - 1) >= LABEL_DEV]
    if not k or not off:
        return None
    table_ok = table_power(k, lp.s_t) is not None
    rows = [dict(name=m.group(1) if (m := P_EVIDENCE_NAME.match(e["source"])) else e["source"], raw=e["raw"], units_per_m=e["units_per_m"], handle=e.get("handle"),
                 agrees_with_table=bool(table_power(e["units_per_m"], lp.s_t) is not None)) for e in off]
    status = "resolved_by_caller" if given is not None else "outlier" if table_ok and all(not r["agrees_with_table"] for r in rows) else "conflict"
    return dict(schema="labelled-dimension-conflicts/1", status=status, adopted_units_per_m=k, agree=ue.get("agree"),
                table_agrees_with_adopted=table_ok, n=len(items), off=rows)


def station_labels(lp, table_handles):
    """图上印在站线旁边的站号文字和站线格对不对得上（QA-08C：站号标错位）。站线格是按长竖线的间距找的，不读这些文字。
    这里只看挨着站线的数字文字（数是型值表里的站号、不在表里）：写着站号 s 的，就应当挨着 s 号站的那根线。
    错位的占到多数——多半是站线格的编号错了位（或者表和图用的是两套站号）：如实阻塞（station_labels_conflict）；
    少数几个——只是那几个字印错了位，记下来（模型不用这些文字，模型不变）。
    图上没有这种文字、不到三个、或者都对得上时返回 None（回执和以前一样）。"""
    lat, d = lp.lattice, abs(lp.lattice.d)
    st = np.array(sorted(lp.ot.stations()))
    ext = defaultdict(list)
    for x, ya, yb, h in lp.fd.vlines:
        for s_, gx in lat.matched.items():
            if abs(x - gx) <= STATION_LINE_X * d:
                ext[s_].append((min(ya, yb), max(ya, yb)))
    rows = []
    for t in lp.fd.texts:
        s_ = str(_g(t, "text")).strip()
        if _g(t, "handle") in table_handles or not is_number(s_):
            continue
        v = float(s_)
        if not np.any(np.isclose(st, v, atol=1e-9)):
            continue
        x, y = _g(t, "x"), _g(t, "y")
        near = [a for a, ex in ext.items() if abs(x - lat.x(a)) <= STATION_LABEL_X * d
                and any(ya - STATION_LABEL_Y * d <= y <= yb + STATION_LABEL_Y * d for ya, yb in ex)]
        if near:
            rows.append((v, min(near, key=lambda a: abs(x - lat.x(a))), _g(t, "handle")))
    off = [dict(label=v, beside_station=a, handle=h) for v, a, h in rows if not np.isclose(a, v, atol=1e-9)]
    if len(rows) < STATION_LABEL_MIN or not off:
        return None
    return dict(schema="station-labels/1", status="conflict" if len(off) >= STATION_LABEL_MIN and len(off) > len(rows) - len(off) else "misplaced",
                n=len(rows), on=len(rows) - len(off), off=off)


def wl_header_lines(lp):
    """表头的水线数和纵剖面图里画成贯通线的那些水线对不对得上（QA-08C：水线高度标错位）。
    label_units 只数“有几条表头的数对得上长横线”，拿来定表头数字的单位；单个数写错位，对上的条数只少一条，分不出来。
    这里逐列核：纵剖面图里至少两条水线画成了长横线时，别的表头数也应当各有一条同一高度的线；没有的记下来（弱项 wl_header_unmatched）——
    可能是表头的数写错了位，也可能这条水线没有画成贯通线，分不出；这一列的数在模型里按表头的高度放，没有别的核对。
    核不了（没有长横线、表头数字的单位没定）、都对得上时返回 None（回执和以前一样）。"""
    lab, prof, ot = getattr(lp, "lab_f", None), lp.prof, lp.ot
    v = np.array(sorted({p for (st, r, p) in ot.cells if r == "wl" and p is not None}), float)
    lines = np.array(sorted(set(round(g, 6) for g in lp.grid_y)))
    if not lab or prof is None or len(v) < 2 or not len(lines):
        return None
    step = float(np.median(np.diff(v)))
    hit = [bool(np.min(np.abs(lines - (prof["y"] + prof["sign"] * lab * x))) <= WL_LABEL_TOL * lab * step) for x in v]
    if sum(hit) < 2 or all(hit):
        return None
    off = []
    for x, ok in zip(v, hit):
        if not ok:
            col = next((c for c in ot.columns if c.role == "wl" and c.param == x), None)
            off.append(dict(header=col.label if col else None, number=x, height_in_table_units=x * lab / lp.s_t,
                            handle=[h for ri in ot.header_rows for h in (ot.t.handles(ri, col.index) if col else [])]))
    return dict(schema="wl-header-lines/1", drawn=int(sum(hit)), of=int(len(v)), unmatched=off)


P_WL_LABEL = re.compile(r"^(\d+(?:\.\d+)?)\s*WL$", re.I)


def wl_labels(lp, table_handles):
    """贴着纵剖面图里水线画的标注（“1500WL”，不是表头）和它贴着的那条线对不对得上（QA-08C：水线高度标错位）。这些标注不进模型，
    写错了位不影响模型；可这是图纸自己矛盾的地方，记下来（回执 wl_labels，不下弱项）。
    只看纵剖面图上下范围以内、贴着长横线（和线差不多同高、横向在线的范围内）、数又是表头里有的水线数的标注：它贴着的那条线，
    按纵剖面图的基准线量出来的高度应当等于它写的数。都对得上、或者核不了时返回 None（回执和以前一样）。"""
    lab, prof = getattr(lp, "lab_f", None), lp.prof
    v = np.array(sorted({p for (st, r, p) in lp.ot.cells if r == "wl" and p is not None}), float)
    if not lab or prof is None or len(v) < 2 or not len(lp.grid_y):
        return None
    step = float(np.median(np.diff(v)))
    S = sorted(lp.lattice.matched)
    lo, hi = sorted((float(lp.lattice.x(S[0])), float(lp.lattice.x(S[-1]))))
    need = WL_LONG_LINE * ((hi - lo) * 1.1)                       # 长横线：同 _analyze_in_frame 里 grid_y 的取法
    band = sorted((prof["y"], prof["y"] + prof["sign"] * view_height(lp, S, "prof", lp.s_t) * WL_BAND))
    longs = [(y, x0, x1) for y, x0, x1, h in lp.fd.hlines
             if min(x1, hi + WL_MARGIN * (hi - lo)) - max(x0, lo - WL_MARGIN * (hi - lo)) >= need]
    off = []
    for t in lp.fd.texts:
        m = P_WL_LABEL.match(str(_g(t, "text")).replace(" ", ""))
        if not m or _g(t, "handle") in table_handles or not np.any(np.isclose(v, float(m.group(1)), atol=1e-9)):
            continue
        x, y = _g(t, "x"), _g(t, "y")
        if not (band[0] - WL_LABEL_HALF * lab * step <= y <= band[1] + WL_LABEL_HALF * lab * step):
            continue
        near = [l for l in longs if abs(l[0] - y) <= WL_LABEL_HALF * lab * step and l[1] - WL_LABEL_XH * _g(t, "h") <= x <= l[2] + WL_LABEL_XH * _g(t, "h")]
        if not near:
            continue
        line = min(near, key=lambda l: abs(l[0] - y))
        if abs(line[0] - (prof["y"] + prof["sign"] * lab * float(m.group(1)))) > WL_LABEL_TOL * lab * step:
            off.append(dict(text=str(_g(t, "text")).strip(), number=float(m.group(1)), line_number=prof["sign"] * (line[0] - prof["y"]) / lab, handle=_g(t, "handle")))
    return dict(schema="wl-labels/1", misplaced=off) if off else None


def scale_conflict_text(conflict):
    """拿不出比例的原因说清楚：两头各是多少、不猜、怎么办。conflict 是 unit_evidence 返回的 conflict。"""
    if conflict is None:
        return "拿不出“图纸单位是多少米”的证据"
    table = conflict.get("table_per_drawing")
    head = conflict.get("header")
    if conflict.get("given") is not None:                              # 调用方给的比例和图对不上
        return (f"调用方用 --units-per-m 给的是每米 {conflict['given']:g} 个图纸单位" +
                (f"，图上带单位的文字说的是每米 {conflict['text']:g} 个：以图上的文字为准，去掉这个参数重跑" if conflict.get("text") else
                 f"，可是型值表的数对图上曲线是每个数 {table:.4g} 个图纸单位，和它对不上（对得上应当是十的整数倍）。请重新核对图纸上的比例"))
    said = ["图上没有带单位的文字" + ("。" if head else "，DXF 头也没有写单位。")]
    if head:
        said.append(f"DXF 头按模型空间 1:1 画理解是每米 {head:.4g} 个图纸单位；")
    said.append(f"可是型值表的数对图上曲线是每个数 {table:.4g} 个图纸单位")
    if head:
        said.append("，和它对不上（对得上应当是十的整数倍）——图多半是按比例缩着画的")
        cands = []                                                    # 型值表的数是米、是毫米时各合多少；只列“图不比实物大”的那种
        for unit_name, mult in (("米", 1.0), ("毫米", 1000.0)):
            k = table * mult
            r = head / k
            if r >= 1:
                cands.append(f"型值表的数要是{unit_name}，每米就是 {k:.4g} 个图纸单位" + (f"（1:{r:.4g} 的图）" if abs(r / round(r) - 1) < 1e-3 else ""))
        if cands:
            said.append("。" + "；".join(cands))
    said.append("。不猜：请核对图纸标题栏的比例或主尺度，确认以后用 --units-per-m <每米图纸单位> 重跑。")
    return "".join(said)
