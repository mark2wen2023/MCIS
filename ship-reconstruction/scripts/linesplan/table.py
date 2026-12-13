"""在图上自动找表格、分格、读出每个格子里的文字和斜线；再把“型值表”的表头解释成有含义的列。不含任何船名、句柄或坐标常数。

思路：
1. 横线按“x 起止范围”分组；成员多的一组可能是一张表的行线。
2. 竖线里，贯穿这组行线的 y 范围、且 x 落在行的 x 范围内的，是这张表的列线；两头的列线必须存在。
3. 落在这个矩形里的数字文字越多，越像一张数据表（用来在多张表里挑型值表）。
4. 文字按锚点归格；斜线按“线段实际穿过哪些格”归格（一笔跨过格角的斜线会穿过好几格）。
"""
import bisect
import math
import re
from dataclasses import dataclass, field

import numpy as np

from core.table_semantics import axis_kind, metres, read_label, read_number, station_positions   # 表头、数字的语义：和历史链（s2lib/tables.py）共用同一处解释
from .dxfio import Text, cluster

NUM = re.compile(r"^[+-]?\d+(?:\.\d+)?$")


def number(s):
    """格子里的文字是不是一个数：是就返回数值，不是返回 None（隔着空白的两个数字不拼成一个数，见 core/table_semantics.read_number）。"""
    return read_number(s)[0]


def is_number(s):
    return number(s) is not None


@dataclass
class Table:
    cols: list            # 列线 x，自左向右
    rows: list            # 行线 y，自下而上
    texts: dict = field(default_factory=dict)      # (行号, 列号) -> [Text]；行号 0 是最下面一行
    slashes: dict = field(default_factory=dict)    # (行号, 列号) -> [LINE 句柄]
    hlines: list = field(default_factory=list)     # (y, 句柄)
    vlines: list = field(default_factory=list)     # (x, 句柄)
    frame: float = 0                             # 找表时把图纸转了多少度（0/90/180/270，或者图斜着画时量出来的角度）
    f: object = None                             # 图纸坐标 → 找表坐标架
    tol: float = 2.0                             # 列线归到哪一列的容差（图纸单位）；找表时按列距设成相对值
    transposed: bool = False                     # 这张表是按行列互换读的（见 transposed）
    borderless: bool = False                     # 这张表没有行线、列线，是按格里的文字排成的阵列找出来的（见 _find_borderless）
    through: tuple = (0, 0)                      # 从表外横穿表格、没有当格线用的线（横线数, 竖线数）（见 _without_through）

    def to(self, frame):
        """表坐标架里的点 → 转了 frame 度的坐标架。按行列互换读的表先把行列换回去。"""
        rot = frame_fn((frame - self.frame) % 360)
        return (lambda x, y: rot(y, x)) if self.transposed else rot

    @property
    def n_rows(self):
        return len(self.rows) - 1

    @property
    def n_cols(self):
        return len(self.cols) - 1

    def cell(self, x, y):
        """图纸坐标落在哪一格；落在表外返回 None。"""
        x, y = self.f(x, y)                 # 先换到找表时用的坐标架
        ci = bisect.bisect_right(self.cols, x) - 1
        ri = bisect.bisect_right(self.rows, y) - 1
        if not (0 <= ci < self.n_cols and 0 <= ri < self.n_rows):
            return None
        return ri, ci

    def value(self, ri, ci):
        """格子里的内容：有斜线记“/”，否则是格内文字（多段文字用空格接起来），空格记空串。"""
        if (ri, ci) in self.slashes and not self.texts.get((ri, ci)):
            return "/"
        return " ".join(t.text for t in self.texts.get((ri, ci), []))

    def values(self):
        """自上而下的二维表。"""
        return [[self.value(ri, ci) for ci in range(self.n_cols)] for ri in range(self.n_rows - 1, -1, -1)]

    def handles(self, ri, ci):
        return [t.handle for t in self.texts.get((ri, ci), [])] + self.slashes.get((ri, ci), [])

    def spans(self, ri):
        """这一行里被合并的列：两列之间的列线没有伸进这一行，就算同一格。返回 [(列号起, 列号止), …]。"""
        y0, y1 = self.rows[ri], self.rows[ri + 1]
        out, start = [], 0
        for ci in range(1, self.n_cols):
            x = self.cols[ci]
            reaches = any(min(yb, y1) - max(ya, y0) >= 0.5 * (y1 - y0) for ya, yb, _ in self.vlines_at(x))   # 列线盖住这一行一半以上高度，才算把两列隔开
            if reaches:
                out.append((start, ci - 1)); start = ci
        out.append((start, self.n_cols - 1))
        return out

    def vlines_at(self, x):
        return [(ya, yb, h) for xx, ya, yb, h in self._v if abs(xx - x) <= self.tol]     # 容差按列距取相对值：图纸单位是米时列线只隔着一两

    def rebuild_rows_from_texts(self, texts, keep=(), tol=None):
        """行线不全时，用表内数字文字的行来重建行界：文字按 y 聚成一行一行，相邻两行的中点当行线；表的外框和 keep 里的行线保留。
        重建后把文字、斜线重新归格。"""
        u = np.median([t.h for t in texts])
        ys = [g["v"] for g in cluster(sorted(self.f(t.x, t.y)[1] for t in texts), tol or 0.6 * u)]
        if len(ys) < 2:
            return
        edges = [self.rows[0]] + [round((a + b) / 2, 3) for a, b in zip(ys, ys[1:])] + [self.rows[-1]]
        edges = sorted(set(edges) | {y for y in keep if self.rows[0] < y < self.rows[-1]})
        old_texts, old_slash = self.texts, self.slashes
        self.rows, self.texts, self.slashes = edges, {}, {}
        for k, ts in old_texts.items():
            for t in ts:
                c = self.cell(t.x, t.y)
                if c is not None:
                    self.texts.setdefault(c, []).append(t)
        for k, hs in old_slash.items():
            for h in hs:
                self.slashes.setdefault(k, []).append(h)
        self.rebuilt_rows = True

    def n_numeric(self):
        return sum(1 for k, ts in self.texts.items() for t in ts if is_number(t.text))


FRAMES = {0: lambda x, y: (x, y), 90: lambda x, y: (-y, x), 180: lambda x, y: (-x, -y), 270: lambda x, y: (y, -x)}


def frame_fn(frame):
    """图纸坐标 → 转了 frame 度的坐标架（逆时针转 frame 度）。0、90、180、270 用现成的；其他角度是整张图斜着画时量出来的（见 tilted_frames）。"""
    if frame in FRAMES:
        return FRAMES[frame]
    c, s = math.cos(math.radians(frame)), math.sin(math.radians(frame))
    return lambda x, y: (x * c - y * s, x * s + y * c)


def tilted_frames(d):
    """整张图斜着画时（扫描件、任意的旋转角：图上没有横线竖线，全是斜线），从斜线的方向量出图转了多少度，
    给出把它转正的四个坐标架（角度不是 90 的整数倍）。斜线不是图上线段的主体（图本来就是正的）时返回 []。
    横线、竖线转的是同一个角度：方向按 90 度折起来做直方图找主方向，再把离主方向 2 度以内的线平均，细化一次。"""
    hv = sum(xb - xa for y, xa, xb, h in d.hlines) + sum(yb - ya for x, ya, yb, h in d.vlines)
    angs, w = [], []
    for a, b, h in d.dlines:
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L >= 0.5 * d.scale:
            angs.append(math.atan2(b[1] - a[1], b[0] - a[0]))
            w.append(L)
    if not w or sum(w) < 0.5 * (hv + sum(w)):
        return []
    bins = {}                                   # 直方图找主方向（半度一格；90 度处首尾相接）：图上的斜线（表格里的斜杠等）是另一个方向，不能一起平均
    for t, wi in zip(angs, w):
        k = int((math.degrees(t) % 90.0) / 0.5) % 180
        bins[k] = bins.get(k, 0.0) + wi
    a0 = (max(bins, key=bins.get) + 0.5) * 0.5
    dev = [(math.degrees(t) - a0 + 45.0) % 90.0 - 45.0 for t in angs]
    near = [(e, wi) for e, wi in zip(dev, w) if abs(e) <= 2.0]
    if sum(wi for e, wi in near) < 0.6 * sum(w):   # 主方向上的线不到六成：不是一个角度转出来的
        return []
    a = (a0 + sum(e * wi for e, wi in near) / sum(wi for e, wi in near)) % 90.0
    return sorted({round((-a + 90.0 * k) % 360.0, 4) for k in range(4)})


def frames_of(d):
    """找表、认视图要试的坐标架：0/90/180/270，图斜着画时再加上量出来的四个。"""
    return list(FRAMES) + tilted_frames(d)


def _cell_of(xs, ys, x, y):
    """(x, y) 在格线 xs、ys 围成的表里落在哪一格；不在表里返回 None。"""
    ci, ri = bisect.bisect_right(xs, x) - 1, bisect.bisect_right(ys, y) - 1
    return (ri, ci) if 0 <= ci < len(xs) - 1 and 0 <= ri < len(ys) - 1 else None


def _mark_slashes(t, D):
    """斜线按“线段实际穿过哪些格”归格（一笔跨过格角的斜线会穿过好几格）。a、b 已经在表的坐标架里，不能再转一次。"""
    in_frame = lambda x, y: _cell_of(t.cols, t.rows, x, y)
    for a, b, h in D:
        if in_frame(*a) is None and in_frame(*b) is None:
            continue
        n = 4000; last = None
        for t0, t1 in zip(np.linspace(0, 1, n)[:-1], np.linspace(0, 1, n)[1:]):
            tm = (t0 + t1) / 2
            c = in_frame(a[0] + tm * (b[0] - a[0]), a[1] + tm * (b[1] - a[1]))
            if c is not None and c != last:
                t.slashes.setdefault(c, []).append(h); last = c


def _find_in_frame(d, f, frame, min_rows, min_cols):
    """在一个转了 frame 度的坐标架里找表（0/90/180/270，或者图斜着画时量出来的角度）。所有容差都按图纸的尺度单位 d.scale 取相对值。"""
    u = d.scale
    # 把每条线段的两端点换到这个坐标架，再按“在这个坐标架里横还是竖”重新分类
    H, V, D = [], [], []
    segs = [((xa, y), (xb, y), h) for y, xa, xb, h in d.hlines] + [((x, ya), (x, yb), h) for x, ya, yb, h in d.vlines]
    diag = list(d.dlines)
    if frame not in FRAMES:                      # 图整体斜着画的：原来按“斜线”记下的那些才是它的横线、竖线
        segs += diag
        diag = []
    for a, b, h in segs:
        p, q = f(*a), f(*b)
        if abs(p[1] - q[1]) <= 1e-3 * abs(p[0] - q[0]) and p[0] != q[0]:
            H.append((p[1], min(p[0], q[0]), max(p[0], q[0]), h))
        elif abs(p[0] - q[0]) <= 1e-3 * abs(p[1] - q[1]) and p[1] != q[1]:
            V.append((p[0], min(p[1], q[1]), max(p[1], q[1]), h))
        else:
            D.append((p, q, h))                     # 换了坐标架还是斜的线（图斜着画时，表格里的斜线原来就记在“斜线”里）
    D += [(f(*a), f(*b), h) for a, b, h in diag]
    groups = {}
    for y, xa, xb, h in H:
        if xb - xa < u:
            continue
        key = (round(xa / (0.02 * u)) * 0.02 * u, round(xb / (0.02 * u)) * 0.02 * u)
        groups.setdefault(key, []).append((y, xa, xb, h))
    tables = []
    for (gxa, gxb), mem in groups.items():
        if len(mem) < min_rows:
            continue
        xa = min(m[1] for m in mem); xb = max(m[2] for m in mem)
        ya, yb = min(m[0] for m in mem), max(m[0] for m in mem)
        if yb - ya < u:
            continue
        vx = [x for x, y0, y1, h in V if xa - 0.1 * u <= x <= xb + 0.1 * u and min(y1, yb) - max(y0, ya) >= 0.5 * (yb - ya)]
        if len(vx) < min_cols + 1:
            continue
        xs = [g["v"] for g in cluster(vx, 0.01 * u)]
        if abs(xs[0] - xa) > 0.1 * u or abs(xs[-1] - xb) > 0.1 * u:       # 两头的边框线要在
            continue
        hy = [y for y, x0, x1, h in H if ya - 0.01 * u <= y <= yb + 0.01 * u and min(x1, xb) - max(x0, xa) >= 0.5 * (xb - xa)]
        ys = [g["v"] for g in cluster(hy, 0.01 * u)]
        if len(ys) < min_rows + 1:
            continue
        xs_, ys_ = _without_through(V, xs, (xa, xb), (ya, yb), 0.01 * u), _without_through(H, ys, (ya, yb), (xa, xb), 0.01 * u)   # 从表外横穿表格的线不是格线
        t = Table(xs_, ys_); t.frame = frame; t.f = f
        t.through = (len(ys) - len(ys_), len(xs) - len(xs_))              # 没当格线用的横线、竖线各几根：回执里说明
        t.tol = 0.2 * float(min(np.diff(xs)))     # 相邻列线间距的两成：远小于列距，远大于列线的归并容差
        t._v = [(x, y0, y1, h) for x, y0, y1, h in V if xs[0] - 0.01 * u <= x <= xs[-1] + 0.01 * u]
        t._h = [(y, x0, x1, h) for y, x0, x1, h in H if ys[0] - 0.01 * u <= y <= ys[-1] + 0.01 * u]   # 行线连同起止范围：表按行列互换读时用
        t._ct = 0.01 * u                          # 归并格线的容差
        t.hlines = [(y, h) for y, x0, x1, h in H if ya - 0.01 * u <= y <= yb + 0.01 * u and min(x1, xb) - max(x0, xa) >= 0.5 * (xb - xa)]
        t.vlines = [(x, h) for x, y0, y1, h in t._v]
        for tx in d.texts:
            c = t.cell(tx.x, tx.y)
            if c is not None and tx.h <= 1.2 * u:                     # 比表里常见字高还高的字（图名等）不算
                t.texts.setdefault(c, []).append(tx)
        t._d = [(a, b, h) for a, b, h in D if _cell_of(xs, ys, *a) is not None or _cell_of(xs, ys, *b) is not None]   # 穿过表的斜线：表按行列互换读时重新归格
        _mark_slashes(t, t._d)
        tables.append(t)
    return tables


def _find_borderless(d, f, frame, min_rows, min_cols, swap=False):
    """没有画行线、列线的表（格子里只有文字和斜线）：把数字文字按行归拢，找出一大块“各行的数字落在同一套列位上”的，当表。
    格线取相邻两列（两行）文字的中点，外面一圈离边上那一列（一行）半格；紧挨着数字区、只有文字的行是表头，也圈进来。
    只在线条围不出表的时候才这么找（见 find_tables）。返回最多一张表。
    swap：按行列互换找（站号沿一行、项目沿一列的表）；这时坐标架里的行列也互换（t.to 负责换回去）。"""
    if swap:
        f0 = f
        f = lambda x, y: (lambda p: (p[1], p[0]))(f0(x, y))
    u = d.scale
    hs = [t.h for t in d.texts]
    th = float(np.median(hs)) if hs else u                     # 常见字高
    tx = []
    for t in d.texts:
        if t.h <= 1.2 * u and abs(((t.rot + frame) % 180)) <= 5.0:     # 这个坐标架里横着写的、表里常见字高的文字
            x, y = f(t.x, t.y)
            tx.append((x, y, t))
    nums = [(x, y, t) for x, y, t in tx if is_number(t.text)]
    if len(nums) < min_rows * (min_cols + 1):
        return []
    rows = cluster([y for x, y, t in nums], 0.6 * th)
    in_row = lambda yv: [(x, t) for x, y, t in nums if abs(y - yv) <= 0.6 * th]
    best = None
    for r in rows:                                             # 从数字最多的那一行出发定列位（列宽 = 这一行相邻数字间距的中值）
        mem = in_row(r["v"])
        if len(mem) < min_cols + 1 or (best is not None and len(mem) <= len(in_row(best[2]))):
            continue
        xs = sorted(x for x, t in mem)
        gaps = [b - a for a, b in zip(xs, xs[1:]) if b - a > 0.25 * th]
        if not gaps:
            continue
        cw = float(np.median(gaps))
        lat = [g["v"] for g in cluster([x for x, y, t in nums], 0.4 * cw)]
        keep = []
        for q in rows:
            m = in_row(q["v"])
            if len(m) >= min_cols + 1 and sum(1 for x, t in m if any(abs(x - c) <= 0.4 * cw for c in lat)) >= 0.6 * len(m):
                keep.append((q["v"], m))
        if len(keep) >= min_rows and (best is None or len(keep) > len(best[1])):
            best = (cw, keep, r["v"])
    if best is None:
        return []
    cw, keep = best[0], best[1]
    cols = [g["v"] for g in cluster([x for yv, m in keep for x, t in m], 0.4 * cw)]
    ys_ = sorted(yv for yv, m in keep)
    rh = float(np.median(np.diff(ys_))) if len(ys_) > 1 else 1.5 * th
    on_lat = lambda x: any(abs(x - c) <= 0.4 * cw for c in cols)
    others = cluster([y for x, y, t in tx if not is_number(t.text) and cols[0] - 0.6 * cw <= x <= cols[-1] + 0.6 * cw], 0.6 * th)
    heads = []                                                 # 表头：紧挨着数字区上、下，文字大多落在列位上的只有文字的行
    for side in (1, -1):
        edge = ys_[-1] if side > 0 else ys_[0]
        for _ in range(3):
            nxt = [g["v"] for g in others if 0.45 * rh <= side * (g["v"] - edge) <= 1.7 * rh]
            if not nxt:
                break
            edge = max(nxt) if side > 0 else min(nxt)
            m = [(x, t) for x, y, t in tx if not is_number(t.text) and abs(y - edge) <= 0.6 * th and cols[0] - 0.6 * cw <= x <= cols[-1] + 0.6 * cw]
            if len(m) >= 2 and sum(1 for x, t in m if on_lat(x)) * 2 >= len(m):
                heads.append(edge)
    ry = sorted(ys_ + heads)
    xs = [cols[0] - 0.5 * cw] + [(a + b) / 2 for a, b in zip(cols, cols[1:])] + [cols[-1] + 0.5 * cw]
    ys = [ry[0] - 0.5 * rh] + [(a + b) / 2 for a, b in zip(ry, ry[1:])] + [ry[-1] + 0.5 * rh]
    t = Table(xs, ys); t.frame = frame; t.f = f; t.borderless = True; t.transposed = swap
    t.tol, t._ct = 0.2 * cw, 0.01 * u
    t._v, t._h = [], []
    for x, y, x_ in tx:
        c = t.cell(x_.x, x_.y)
        if c is not None:
            t.texts.setdefault(c, []).append(x_)
    D = [(f(*a), f(*b), h) for a, b, h in d.dlines]
    t._d = [(a, b, h) for a, b, h in D if _cell_of(xs, ys, *a) is not None or _cell_of(xs, ys, *b) is not None]
    _mark_slashes(t, t._d)
    return [t]


def find_tables(d, min_rows=3, min_cols=2):
    """在一整张图里找所有“行线 + 列线”围成的表，按格内数字个数从多到少排。
    图纸可能整体转了 90 度的整数倍，或者斜着画了一个任意的角度：各坐标架里各找一遍，取“数字多、而且文字在这个坐标架里是横着写”的那个。
    线条围不出表的坐标架里，再按格里的文字排成的阵列找没有画线的表（见 _find_borderless）。"""
    scored = []
    for frame in frames_of(d):
        ts = _find_in_frame(d, frame_fn(frame), frame, min_rows, min_cols)
        if not max((t.n_numeric() for t in ts), default=0):       # 线条围不出表：按格里的文字排成的阵列找，平常的方向、行列互换的方向各找一次
            for swap in (False, True):
                ts += _find_borderless(d, frame_fn(frame), frame, min_rows, min_cols, swap)
        num = max((t.n_numeric() for t in ts), default=0)
        horiz = 0
        if ts:
            best = max(ts, key=lambda t: t.n_numeric())
            horiz = sum(1 for ts_ in best.texts.values() for x in ts_ if abs(((x.rot + frame) % 180)) <= 5.0)   # 坐标架是把图逆时针转 frame 度：文字的方向也加上这个角度
        scored.append((num, horiz, frame, ts))
    scored.sort(key=lambda r: (r[0], r[1]), reverse=True)
    tables = scored[0][3]
    tables.sort(key=lambda t: -t.n_numeric())
    return tables


# ---------------- 型值表的语义 ----------------

P_WL = [re.compile(p) for p in (r"^(\d+(?:\.\d+)?)\s*(?:WL|W\.?L\.?|水线|载重水线)$", r"^(?:WL|水线)\s*(\d+(?:\.\d+)?)$")]
P_BL = re.compile(r"^(?:BL|B\.?L\.?|基线|底线|船底线|龙骨线)$")
P_DECK = re.compile(r"甲板|DECK|deck|Deck|舷顶")
P_BOTTOM = re.compile(r"^(?:船\s*底|底|底\s*线|KEEL|Keel|keel|中\s*线\s*高|基线高)$")
P_BUT = [re.compile(p) for p in (r"^(\d+(?:\.\d+)?)\s*剖$", r"^纵剖.*?(\d+(?:\.\d+)?)$", r"^(?:B|b|Buttock|buttock)\s*(\d+(?:\.\d+)?)$", r"^(\d+(?:\.\d+)?)\s*(?:纵剖|剖线|BUT|But|but)$")]
P_HALF = re.compile(r"半\s*宽|宽\s*值|(?i:half|breadth)")
P_HEIGHT = re.compile(r"高\s*度|高\s*值|(?i:height)")
P_GROUP = re.compile(r"(?i)^(?:半宽值?|宽值|半宽值?/?高度值?|half(?:\s*breadth)?/?height|half(?:\s*breadth)?|breadth|高度值?|高值|height)$")


def _is_group_title(s):
    """这一格表头是不是只有“半宽值 / 高度值”这样的分块标题。没有列线说明它跨哪几列时，它不算哪一位列的表头。"""
    return bool(P_GROUP.fullmatch(s.replace(" ", "")))

# 列的含义
STATION, X, BL, DECK_Y, BOTTOM, DECK_Z, UNKNOWN = "station", "x", "bl", "deck_y", "bottom", "deck_z", "unknown"


@dataclass
class Column:
    index: int
    label: str
    role: str = UNKNOWN            # station / x（每站的纵向坐标，不当站号、不当型值用）/ bl / wl / deck_y / bottom / buttock / deck_z / unknown
    param: float = None            # 水线的高度、纵剖线的半宽；x 列是它的单位（m、mm……）
    block: str = None              # half（半宽值）/ height（高度值）
    how: str = ""                  # 这个含义是怎么来的：表头文字 / 表头跨格 / 等差递推 / 未定


class OffsetTable:
    """一张已经解释过的型值表。所有数值都还是图上的原数（没有乘单位）。"""

    def __init__(self, table: Table):
        self.t = table
        self.cols, self.rows = table.cols, table.rows
        self.header_rows, self.station_col, self.station_of_row = [], None, {}
        self.columns = []
        self.cells = {}             # (站号, 含义, 参数) -> (数值 或 None, 原文, 行号, 列号)
        self.resolution = 1.0       # 数字的末一位（毫米表是 1，写成米的表是 0.001）：认曲线时留出取整的余量
        self.notes = []
        self.station_axis = None    # 站号列的表头读成了什么（station / station_x / blank……），见 core/table_semantics.read_label
        self.station_x_unit = None  # 纵向坐标的单位（表里写了“纵向位置(m)”时是 m）
        self.station_x_of_row = {}  # {行号: 这一站的纵向位置（米）}：表里另有一列/一行的纵向坐标时才有
        self.station_x_handles = [] # 纵向坐标那一列表头的图元句柄（证据）
        self.rejected_axes = []     # 没有当站号列用的候选列，各带表头和原因
        self.duplicates = []        # 几列是同一个含义、各格的数又一致的：(含义, 参数, 列号)
        self.conflicts = []         # 几列是同一个含义、同一格的数却不一样的：逐格列出，这些格没有取数

    # ---- 读法 ----
    def get(self, station, role, param=None):
        return self.cells.get((station, role, param))

    def stations(self):
        return sorted(self.station_of_row.values())

    def fill_cells(self):
        """逐格取数（含义定了的列才取）：(站号, 含义, 参数) -> (数值或 None, 原文, 行号, 列号)。数还是图上的原数。
        几列是同一个含义（重复的表头）时，不让后一列盖住前一列：各格印的数一样、或者只有一列印了数，就用那个数，记进 duplicates；
        同一格各列印的数不一样就是冲突——这一格不取数（值是 None，原文写各列印的数），记进 conflicts。"""
        self.cells, self.duplicates, self.conflicts = {}, [], []
        got = {}
        for ri, st in self.station_of_row.items():          # 先行后列：cells 的先后次序和以前一样
            for c in self.columns:
                if c.role in (STATION, X, UNKNOWN):
                    continue
                raw = self.t.value(ri, c.index)
                got.setdefault((st, c.role, c.param), []).append((number(raw), raw, ri, c.index))
        for key, items in got.items():
            st, role, param = key
            printed = [it for it in items if it[0] is not None]
            if len({it[0] for it in printed}) > 1:
                self.conflicts.append(dict(station=st, role=role, param=param, columns=[it[3] + 1 for it in printed],
                                           values=[it[0] for it in printed], raw=[it[1] for it in printed]))
                first = printed[0]
                self.cells[key] = (None, "|".join(it[1] for it in printed), first[2], first[3])
                continue
            if len(items) > 1:
                self.duplicates.append(dict(role=role, param=param, columns=[it[3] + 1 for it in items]))
            cell = printed[0] if printed else next((it for it in items if it[1].strip()), items[0])
            self.cells[key] = cell
            if cell[0] is not None and "." in cell[1]:      # 数字写到小数点后第几位
                self.resolution = min(self.resolution, 10.0 ** -len(cell[1].replace(" ", "").split(".", 1)[1]))

    def summary(self):
        cells = [(ri, ci) for ri in self.station_of_row for ci in range(self.t.n_cols) if ci != self.station_col]
        num = sum(1 for k in cells if is_number(self.t.value(*k)))
        sl = sum(1 for k in cells if k in self.t.slashes)
        return dict(行数=self.t.n_rows, 列数=self.t.n_cols, 表头行=len(self.header_rows), 站号行=len(self.station_of_row),
                    数据区格数=len(cells), 数字格=num, 斜线格=sl, 空白格=len(cells) - num - sl,
                    含义未定的列=[c.index + 1 for c in self.columns if c.role == UNKNOWN])


def _param_mm(r):
    """表头里带单位的水线高度、纵剖半宽（“WL1 0.750m”）换成毫米计：表头数字一律按毫米记（“300WL”的 300），和别的列一个单位。"""
    return metres(r["value"], r["unit"]) * 1000.0 if r["value"] is not None and r["unit"] else r["id"]


def _role_of(label, block):
    r = read_label(label)
    if len(r["numbers"]) >= 2:                             # 文字里有两个以上的数：不去掉空白再套下面的写法（“WL1 750”不是 1750 号水线），只按共用的表头语义读
        if r["kind"] in ("wl", "buttock") and r["id"] is not None:
            return r["kind"], _param_mm(r)
        return UNKNOWN, None
    s = label.replace(" ", "")
    if P_BL.match(s):
        return "bl", None
    for p in P_WL:
        m = p.match(s)
        if m:
            return "wl", float(m.group(1))
    if P_BOTTOM.match(s):
        return "bottom", None
    for p in P_BUT:
        m = p.match(s)
        if m:
            return "buttock", float(m.group(1))
    if P_DECK.search(s):
        if block is None:                                   # 跨格的分块没认出来，可表头自己说了是半宽还是高度（“甲板边线高度”）
            k = read_label(label)["kind"]
            if k in ("deck_y", "deck_z"):
                return k, None
        return ("deck_z" if block == "height" else "deck_y"), None
    # 上面的写法都对不上时，看共用的表头语义（core/table_semantics.py）：编号和带单位的高度写在一起的（“WL 1 0.750m”）、
    # 写法各异的基线、船底、甲板
    k = r["kind"]
    if k in ("wl", "buttock") and r["id"] is not None:
        return k, _param_mm(r)
    if k == "deck":                                       # 只说了是甲板边线，没说半宽还是高度：和上面一样先当半宽
        return "deck_y", None
    if k in ("bl", "bottom", "deck_y", "deck_z"):
        return k, None
    return UNKNOWN, None


def transposed(t):
    """同一张表按行列互换再读一遍：转置着画的型值表（站号沿一行、项目沿一列，每列一个站号）。
    格线按几何重新定：转置以后的行线是原来的列线、列线是原来的行线。只跨一两格的短线（合并格之间那一小段，例如把“半宽值”“高度值”
    与项目名隔开的那一小截）只要两端接在格线上，也算格线；图上别处伸进来不到半格的不算。文字、斜线按位置重新归格。
    坐标架里点的行列也互换（t.to 负责换回去）。"""
    f0 = t.f
    swap = lambda p: (p[1], p[0])
    rh, cw = float(min(np.diff(t.rows))), float(min(np.diff(t.cols)))
    ya, yb, xa, xb = t.rows[0], t.rows[-1], t.cols[0], t.cols[-1]
    rows_ = [g["v"] for g in cluster([x for x, y0, y1, h in t._v if min(y1, yb) - max(y0, ya) >= 0.5 * rh], t._ct)]
    cols_ = [g["v"] for g in cluster([y for y, x0, x1, h in t._h if min(x1, xb) - max(x0, xa) >= 0.5 * cw], t._ct)]
    rows_, cols_ = _without_through(t._v, rows_, (xa, xb), (ya, yb), t._ct), _without_through(t._h, cols_, (ya, yb), (xa, xb), t._ct)   # 从表外横穿表格的线同样不是格线
    tt = Table(cols_, rows_)
    tt.through = t.through
    tt.frame, tt.transposed = t.frame, True
    tt.f = lambda x, y: swap(f0(x, y))
    tt.tol, tt._ct = 0.2 * rh, t._ct
    tt._v = [(y, x0, x1, h) for y, x0, x1, h in t._h]
    tt.hlines, tt.vlines = list(t.vlines), list(t.hlines)
    for ts in t.texts.values():
        for tx in ts:
            c = tt.cell(tx.x, tx.y)
            if c is not None:
                tt.texts.setdefault(c, []).append(tx)
    _mark_slashes(tt, [(swap(a), swap(b), h) for a, b, h in t._d])
    return tt


def _without_through(segs, pos, along, across, ct):
    """格线位置里去掉“从表外横穿表格的线”：位置在表的中间（不在两头的外框上），两头都伸到 across 以外（出头超过四分之一格），
    而且同一位置上没有一根不出头的线（表格自己的线）和它重合。这样的线是图框、别的视图伸过来的，不是格线；当成格线会把表头的合并格、
    某一站的格切开（合并的表头被切开时，“甲板边线”这一列会认错是半宽还是高度）。
    segs 的每一项是 (位置, 起, 止, 句柄)；along 是位置方向的两头表框，across 是线长方向的两头表框。"""
    if len(pos) < 3:
        return pos
    cell = float(min(np.diff(pos)))
    far = lambda s: s[1] < across[0] - 0.25 * cell and s[2] > across[-1] + 0.25 * cell       # 两头都伸到表框以外
    bad = []
    for p in pos:
        if not along[0] + ct < p < along[-1] - ct:                                          # 两头的外框上的线不动
            continue
        at = [s for s in segs if abs(s[0] - p) <= ct]                                       # 这个位置上的全部线段
        if at and all(far(s) for s in at):
            bad.append(p)
    return [p for p in pos if not any(abs(p - b) <= ct for b in bad)]


def _known(ot):
    """表头认得出含义的列数（不算站号列、纵向坐标列和认不出的列）。"""
    return sum(1 for c in ot.columns if c.role not in (STATION, X, UNKNOWN))


def _sensible(ot):
    """这样读像不像一张型值表：读得出站号列，而且表头认得出含义的列占多数（至少 3 列）。
    转置着画的表按平常的方向读时，某一列的数（同一个项目沿各站变化）碰巧沿行单调递增，也会被当成站号列；
    这时认得出含义的列很少，不该就这样定下来。"""
    known = _known(ot)
    return bool(ot.station_of_row) and known >= 3 and 2 * known >= sum(1 for c in ot.columns if c.role != X)   # 纵向坐标列不是型值，不算在“占多数”的分母里


def _spans(ot):
    """站号列的数字占这张表全部行的比例：真正的站号轴贯穿这张表的大多数行（表头只占几行）；另一个方向上碰巧单调的一列只占几行。
    不拿“去掉表头以后的行”当分母——站号列定错时，它上面的行都会被当成表头，比例就成了 1。读不出站号列是 0。"""
    return len(ot.station_of_row) / ot.t.n_rows if ot.t.n_rows > 0 and ot.station_of_row else 0.0


def read_offset_table(tables):
    """从找到的表里读型值表，返回 (型值表, 读法)。每张表先按平常的方向读（站号沿一列），要读得出站号列、表头也认得出来才算；
    认不出时、或有线条围着的表读不出站号列时，再按行列互换读（见 transposed），同样要求表头认得出来，而且比平常的方向读认出的列多
    （不是数字列碰巧单调递增）。没有线条的表，行列互换的那一张是找表时另找的。
    都不行时返回头一张读得出站号列的按平常方向读的结果（哪怕它的表头认不出）；平常的方向都读不出站号列时，才退而用行列互换的那一张——
    也得读得出站号列、而且数字贯穿至少一半的数据行（表头认不出时根因在表头，交回去的中间识别结果和候选解释模板得是读得出站号的那一张；
    站号文字不是数字时，另一个方向碰巧单调的几格不算站号列，还是如实报没有站号列）。一张都读不出站号列时返回第一张的结果。
    读法不是行列互换时是空串。"""
    first = plain = None
    for t in tables[:4]:
        ot = parse_offset_table(t)
        if _sensible(ot):
            return _note_layout(ot, t), ("transposed" if t.transposed else "")
        if first is None:
            first = ot
        if plain is None and ot.station_of_row:
            plain = ot
        if not t.borderless:
            ot2 = parse_offset_table(transposed(t))
            if _sensible(ot2) and _known(ot2) > _known(ot):
                return _note_layout(ot2, ot2.t), "transposed"
            if plain is None and _spans(ot2) >= 0.5:
                plain = ot2
    chosen = plain or first
    if chosen is not None:
        _note_layout(chosen, chosen.t)
    return chosen, ("transposed" if chosen is not None and chosen.t.transposed else "")


def _note_layout(ot, t):
    """回执里写明这张表是怎么找到、怎么读的：没有画行线、列线的（按格里的文字排成的阵列找出来的），转置着画的。"""
    if t.borderless:
        ot.notes.append("这张表没有画行线、列线：是按格里的文字排成的阵列找出来的，格线取相邻文字的中点。")
    if t.transposed:
        ot.notes.append("这张表是转置着画的（站号沿一行、项目沿一列）：按行列互换读。")
    return ot


def parse_offset_table(table: Table, log=None):
    """把一张 Table 解释成型值表：找站号列、表头行，给每一列定含义。解释不了的地方如实记在 notes 里。"""
    ot = OffsetTable(table)
    nr, nc = table.n_rows, table.n_cols
    # 1) 站号列：按文字找——这一列的数字文字沿 y 单调、而且最多。数字一样多的有几列时看表头（core/table_semantics.py）：
    #    写着站号的优先，其次是没有表头或只写了数字的；写着纵向坐标的（“纵向位置(m)”）不当站号——它是每站的纵向位置，记下来当证据；
    #    表头写着水线、甲板……的列不是站号列。都不写表头时照旧：两头有 0 的那一列优先（站号从 0 号站排起）
    fy = lambda t: table.f(t.x, t.y)[1]                 # 行的先后按找表坐标架里的 y，不按图纸 y
    cands = []
    for ci in range(nc):
        ts = sorted((t for (ri, c), v in table.texts.items() if c == ci for t in v), key=fy)
        nums = [t for t in ts if is_number(t.text)]
        if len(nums) < 3:
            continue
        for sign in (1, -1):
            seq = [number(t.text) for t in nums[::sign]]
            if all(b > a for a, b in zip(seq, seq[1:])):
                rows_ = {table.cell(t.x, t.y)[0] for t in nums}
                label = " ".join(t.text for (ri, c), v in table.texts.items() if c == ci and ri not in rows_ for t in v).strip()
                cands.append(dict(col=ci, nums=nums, zero=seq[0] == 0 or seq[-1] == 0, label=label, kind=read_label(label)["kind"]))
    best = min(cands, key=lambda c: (-len(c["nums"]), _AXIS_RANK.get(c["kind"], 3), 0 if c["zero"] else 1, c["col"])) if cands else None
    if best is None:
        ot.notes.append("没有找到“沿行单调递增的数字列”，无法确定站号列。")
        return ot
    ot.station_col, ot.station_axis = best["col"], best["kind"]
    ot.rejected_axes = [dict(column=c["col"] + 1, header=c["label"] or None, kind=c["kind"], numbers=len(c["nums"]), why=_not_station(best, c))
                        for c in cands if c is not best]
    stacked = {}                                   # 同一格里挤了几个站号 → 行线不全
    for t in best["nums"]:
        stacked.setdefault(table.cell(t.x, t.y), []).append(t)
    multi = [k for k, v in table.texts.items() if len(v) > 1 and all(is_number(t.text) for t in v)]
    if any(len(v) > 1 for v in stacked.values()) or multi:      # 站号挤在一格，或别的格子里挤了两个数字，都说明行线不全
        hdr = [y for y in table.rows[1:-1] if all(table.f(t.x, t.y)[1] < y for t in best["nums"])]   # 比所有站号文字都高的行线（表头和数据区的分界）保留
        y0 = max(hdr) if hdr else None
        rows_txt = [t for ts in table.texts.values() for t in ts if is_number(t.text) and (y0 is None or table.f(t.x, t.y)[1] < y0)]       # 只取表头线以下（数据区）的数字
        ys_s = sorted(fy(t) for t in best["nums"])
        spacing = float(min(np.diff(ys_s))) if len(ys_s) > 1 else 0.05 * (table.rows[-1] - table.rows[0])
        table.rebuild_rows_from_texts(rows_txt, keep=hdr, tol=0.3 * spacing)
        ot.notes.append(f"表格的行线不全（有的格里挤了两个站号）：已按站号文字的行重建行界，共 {table.n_rows} 行。")
        nr = table.n_rows
    ot.station_of_row = {table.cell(t.x, t.y)[0]: number(t.text) for t in best["nums"]}
    # 2) 表头行：站号行以外、含文字的行
    ot.header_rows = [ri for ri in range(nr) if ri not in ot.station_of_row and any(k[0] == ri for k in table.texts)]
    # 3) 跨格的表头（“半宽值 / 高度值”）：定每个跨格的范围。没有画列线的表看不出它跨了几列，不从这里定（见 _infer_blocks）
    lined = bool(getattr(table, "_v", None))
    half_spans, height_spans = [], []
    for ri in ot.header_rows:
        for a, b in (table.spans(ri) if lined else []):
            labels = " ".join(table.value(ri, ci) for ci in range(a, b + 1)).replace(" ", "")
            if P_HALF.search(labels):
                half_spans.append((a, b))
            if P_HEIGHT.search(labels):
                height_spans.append((a, b))
    # 跨了好几列的标题（“半宽值”“高度值”）不算某一位列的表头；没有列线可看时，整格只是这种标题的也不算
    spanning = {(ri, ci) for ri in ot.header_rows for a, b in (table.spans(ri) if lined else []) if b > a for ci in range(a, b + 1)}
    for ci in range(nc):
        label = " ".join(table.value(ri, ci) for ri in ot.header_rows if (ri, ci) not in spanning and not _is_group_title(table.value(ri, ci))).strip()
        col = Column(ci, label)
        if ci == ot.station_col:
            col.role, col.how = STATION, "单调递增的数字列" + (f"（表头：{label}）" if label else "")
            ot.columns.append(col); continue
        read = read_label(label)
        if read["kind"] == "station_x":                     # 纵向坐标（“纵向位置(m)”）：每站的纵向位置，不当站号、不当型值（见 _station_x）
            col.role, col.param = X, read["free_unit"] or read["unit"]
            col.how = "表头文字（纵向坐标" + (f"，单位 {col.param}" if col.param else "，没写单位") + "）"
            ot.columns.append(col); continue
        if any(a <= ci <= b for a, b in half_spans):
            col.block = "half"
        elif any(a <= ci <= b for a, b in height_spans):
            col.block = "height"
        col.role, col.param = _role_of(label, col.block)
        if col.role != UNKNOWN:
            col.how = "表头文字" + ("＋跨格表头" if (col.role in ("deck_y", "deck_z")) else "")
        ot.columns.append(col)
    # 没有跨格的“半宽值 / 高度值”可认时（例如表没有画列线），按相邻关系定两个“甲板边线”列谁半宽谁高度
    inferred = bool(not half_spans and not height_spans and _infer_blocks(ot.columns))
    if inferred:
        for c in ot.columns:
            if c.role in ("deck_y", "deck_z"):
                c.role = "deck_z" if c.block == "height" else "deck_y"
                c.how = "表头文字＋分块按相邻关系定（表头里没有跨格的标题）"
        ot.notes.append("表头里没有跨格的“半宽值 / 高度值”可认：两个“甲板边线”列谁半宽谁高度按相邻关系定——"
                        "平底边线、各条水线连成的一组，紧挨着它的那一列甲板边线是半宽。")
    # 4) 表头没写的水线列：在已认出的水线列之间按等差递推
    wls = [c for c in ot.columns if c.role == "wl"]
    if len(wls) >= 2:
        known = {c.index: c.param for c in wls}
        idx = sorted(known)
        steps = [known[b] - known[a] for a, b in zip(idx, idx[1:]) if b == a + 1]
        step = float(np.median(steps)) if steps else (known[idx[-1]] - known[idx[0]]) / (idx[-1] - idx[0])
        for c in ot.columns:
            if c.role == UNKNOWN and idx[0] < c.index < idx[-1]:
                left = max(i for i in idx if i < c.index)
                c.role, c.param, c.how = "wl", known[left] + step * (c.index - left), "表头没写，按相邻水线等差递推"
        # 第一条已知名水线左边、紧挨着的连续无名列：只有当“往前递推正好推到一级水线”时才认
        first = idx[0]
        run = []
        for i in range(first - 1, ot.station_col, -1):
            if ot.columns[i].role == UNKNOWN:
                run.append(i)
            else:
                break
        k = len(run)
        if k and abs((known[first] - k * step) - step) < 1e-6:
            for i in run:
                ot.columns[i].role, ot.columns[i].param = "wl", known[first] - step * (first - i)
                ot.columns[i].how = "表头没写，按水线等差递推（推到一级水线）"
    # 5) 逐格取数
    ot.fill_cells()
    _station_x(ot)
    _note_duplicates(ot)
    if any(c.role == UNKNOWN for c in ot.columns):
        ot.notes.append("这些列的含义没有定下来：" + "、".join(f"第 {c.index + 1} 列“{c.label or '（无文字）'}”" for c in ot.columns if c.role == UNKNOWN))
    if not half_spans and not height_spans and not inferred:
        ot.notes.append("表头里没有找到“半宽值 / 高度值”的跨格标题，两个“甲板边线”列谁半宽谁高度未区分。")
    nh, nv = table.through
    if nh or nv:
        ot.notes.append(f"有 {nh + nv} 根线从表外横穿表格（两头都伸到表框以外，这个位置上又没有别的格线）：不是表格自己的线，没有当格线用。")
    return ot


_AXIS_RANK = {"station": 0, "corner": 0, "number": 1, "quantity": 1, "blank": 1, "unknown": 1, "numbers": 1, "station_x": 2}
_NAMES = {"wl": "水线", "buttock": "纵剖线", "deck_y": "甲板边线半宽", "deck_z": "甲板边线高度", "bl": "平底边线", "bottom": "船底"}


def _not_station(best, c):
    """一列单调递增的数字没有当站号列用的原因（写进 table-evidence.json）。"""
    what = {"station_x": "表头是纵向坐标：它是每站的纵向位置，不当站号用", "wl": "表头是水线", "buttock": "表头是纵剖线",
            "bl": "表头是基线", "bottom": "表头是船底", "deck": "表头是甲板边线", "deck_y": "表头是甲板边线", "deck_z": "表头是甲板边线",
            "half": "表头是分块标题“半宽值”", "height": "表头是分块标题“高度值”"}.get(c["kind"])
    if what is None:
        what = ("数字一样多，取表头写着站号的那一列" if _AXIS_RANK.get(best["kind"], 3) < _AXIS_RANK.get(c["kind"], 3)
                else "数字一样多，取两头有 0 的那一列" if best["zero"] and not c["zero"] else "数字一样多，取靠前的那一列")
    return (f"数字少 {len(best['nums']) - len(c['nums'])} 个；" if len(c["nums"]) < len(best["nums"]) else "") + what


def _station_x(ot):
    """纵向坐标：表里另有一列（转置读时是另一行）写着每站的纵向位置、表头是“纵向位置(m)”“X(mm)”这类，就把它读成米，记在 station_x_of_row。
    站号这一列自己的表头就是纵向坐标时（表里只有纵向位置、没有站号）：位置 = 表里的数 × 表头的单位，没写单位就不知道是多少米。
    格子里的数自己带了单位（“2500mm”）的以格子为准。"""
    ot.station_x_unit, ot.station_x_of_row, ot.station_x_handles = None, {}, []
    t, cols = ot.t, [c for c in ot.columns if c.role == X]
    if len(cols) > 1:
        ot.notes.append(f"有 {len(cols)} 列的表头都是纵向坐标（第 {'、'.join(str(c.index + 1) for c in cols)} 列）：说不清哪一列是，都没有用。")
        return
    if cols:
        c = cols[0]
        ot.station_x_unit = c.param
        ot.station_x_handles = [tx.handle for (ri, ci), v in t.texts.items() if ci == c.index and ri in ot.header_rows for tx in v]
        for ri in ot.station_of_row:
            raw = t.value(ri, c.index)
            unit = read_label(raw)["unit"] or c.param
            ot.station_x_of_row[ri] = metres(number(raw), unit)
        how = f"表里第 {c.index + 1} 列是每站的纵向位置（{c.param or '没写单位'}），不当站号用"
    elif ot.station_axis == "station_x":
        head = read_label(" ".join(t.value(ri, ot.station_col) for ri in ot.header_rows).strip())
        ot.station_x_unit = head["free_unit"] or head["unit"]
        ot.station_x_of_row = {ri: metres(st, ot.station_x_unit) for ri, st in ot.station_of_row.items()}
        how = "站号这一列的表头是纵向坐标：表里的数是每站的纵向位置，不是站号"
    else:
        return
    if not any(v is not None for v in ot.station_x_of_row.values()):
        ot.station_x_of_row = {}
        how += "；没写单位，不知道是多少米"
    ot.notes.append(how + "。")


def station_positions_of(ot):
    """型值表里的纵向位置和站号对不对得上（core/table_semantics.station_positions），连同它的单位和表头的图元句柄。
    表里没有纵向坐标、或者都没写单位时返回 None。"""
    rows = [ri for ri in ot.station_x_of_row if ot.station_x_of_row[ri] is not None]
    if not rows:
        return None
    pos = station_positions([ot.station_of_row[ri] for ri in rows], [ot.station_x_of_row[ri] for ri in rows])
    pos.update(unit=ot.station_x_unit, handles=list(ot.station_x_handles))
    return pos


def _note_duplicates(ot):
    """重复的表头怎么处理的，写进 notes：数一致的合成了一列；数矛盾的格子没有取数。"""
    groups = {}
    for d in ot.duplicates:
        groups.setdefault((d["role"], d["param"], tuple(d["columns"])), []).append(d)
    for (role, param, cols), ds in groups.items():
        ot.notes.append(f"第 {'、'.join(map(str, cols))} 列都是“{_NAMES.get(role, role)}{' ' + format(param, 'g') if param is not None else ''}”、各格的数一致：合成了一列（{len(ds)} 格）。")
    groups = {}
    for c in ot.conflicts:
        groups.setdefault((c["role"], c["param"], tuple(c["columns"])), []).append(c)
    for (role, param, cols), cs in groups.items():
        c = cs[0]
        ot.notes.append(f"第 {'、'.join(map(str, cols))} 列都是“{_NAMES.get(role, role)}{' ' + format(param, 'g') if param is not None else ''}”、同一格的数却不一样："
                        f"这 {len(cs)} 格没有取数，不让后一列盖住前一列（例如 {c['station']:g} 号站：{' 和 '.join(c['raw'])}）。")


def _infer_blocks(columns):
    """表头里没有跨格的“半宽值 / 高度值”时，按相邻关系定两个“甲板边线”列谁是半宽、谁是高度：
    平底边线、各条水线连成的一组，紧挨着这一组（不隔着别的列）的那一列甲板边线是半宽，另一列是高度。定不出来不改，返回 False。"""
    half = [i for i, c in enumerate(columns) if c.role in ("bl", "wl")]
    deck = [i for i, c in enumerate(columns) if c.role in ("deck_y", "deck_z")]
    if not half or len(deck) != 2:
        return False
    lo, hi = min(half), max(half)
    near = [i for i in deck if i in (lo - 1, hi + 1)]
    if len(near) != 1:
        return False
    columns[near[0]].block = "half"
    columns[[i for i in deck if i != near[0]][0]].block = "height"
    return True


# ---- 调用方（智能体）给的候选解释（T26）：表头认不出时，允许把“每一列是什么、站号是哪列哪行、表里的数乘多少是图纸单位”作为候选交给流程，
# 由后面的图纸曲线、尺寸、单位证据核验。这里只做套用和规格检查，不替调用方猜任何一项。 ----
INTERPRETATION_SCHEMA = "offset-interpretation/1"
ROLE_WORDS = {"station": (STATION, None), "bl": ("bl", None), "bottom": ("bottom", None), "deck_y": ("deck_y", None), "deck_z": ("deck_z", None)}


def _role_word(word):
    """候选解释里一列的含义写法：“bl”“wl 300”“buttock 500”“deck half”“高度 甲板边线”“x m”（每站的纵向坐标，不当站号、不当型值）。返回 (含义, 参数) 或 None。"""
    w = str(word).strip()
    if w in ROLE_WORDS:
        return ROLE_WORDS[w]
    if w in ("unknown", "", "-"):
        return UNKNOWN, None
    m = re.match(r"^(wl|水线|buttock|纵剖|剖)\s*([+-]?\d+(?:\.\d+)?)$", w)
    if m:
        return ("wl" if m.group(1) in ("wl", "水线") else "buttock"), float(m.group(2))
    m = re.match(r"^(x|纵向位置|纵向坐标)\s*(mm|cm|dm|m|毫米|厘米|分米|米)?$", w)
    if m:
        return X, {"毫米": "mm", "厘米": "cm", "分米": "dm", "米": "m"}.get(m.group(2), m.group(2))
    if w in ("deck half", "半宽 甲板边线", "甲板边线半宽"):
        return "deck_y", None
    if w in ("deck height", "高度 甲板边线", "甲板边线高度"):
        return "deck_z", None
    return None


def _num(x, what):
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise ValueError(f"{what}要写成一个数，给的是 {x!r}") from None
    if not math.isfinite(v):
        raise ValueError(f"{what}要写成一个有限的数，给的是 {x!r}")
    return v


def apply_interpretation(ot, spec):
    """把调用方（智能体）给的候选解释套在一张已经按平常规则解析过的表上：站号列／每行的站号值、每一列的含义、
    表里数字乘多少是图纸单位（cell_scale）。只改“含义”，格里的数不动。规格不合规矩（schema 不对、列号行号越界、
    含义写法不认识、数不成数、站号没给够、几列同一个含义）抛 ValueError，话里说清是哪一项；解释对不对不由这里判断——
    由后面的流程拿图纸曲线、尺寸、单位证据核（对不上会阻塞或量出大的残差）。
    对外的编号：列号 1 起自左向右，行号 1 起从上往下数（阅读顺序，和 table-evidence.json 一样）；表内部第 0 行在最下面。"""
    if not isinstance(spec, dict):
        raise ValueError("候选解释要写成一个 JSON 对象")
    if spec.get("schema") != INTERPRETATION_SCHEMA:
        raise ValueError(f'候选解释的 schema 要写 "{INTERPRETATION_SCHEMA}"')
    keys = set(spec) - {"schema", "table", "transposed", "station_column", "stations", "columns", "cell_scale"}
    if keys:
        raise ValueError("候选解释里没有这些键：" + "、".join(sorted(keys)))
    t, nr, nc = ot.t, ot.t.n_rows, ot.t.n_cols
    # 1) 站号列与每行的站号
    station_col = spec.get("station_column")
    if station_col is not None:
        if not (isinstance(station_col, int) and not isinstance(station_col, bool) and 1 <= station_col <= nc):
            raise ValueError(f"station_column 要写 1 到 {nc} 的列号（1 起，自左向右），给的是 {station_col!r}")
        ot.station_col = station_col - 1
    explicit = spec.get("stations") or {}
    if explicit:
        rows = {}
        for k, v in explicit.items():
            try:
                ri = int(k)
            except (TypeError, ValueError):
                raise ValueError(f'stations 的键要写行号（1 到 {nr}，从上往下数，和 table-evidence.json 的“行”一样），给的是 {k!r}') from None
            if not 1 <= ri <= nr:
                raise ValueError(f"stations 里的行号 {ri} 越界（这张表 1 到 {nr} 行）")
            rows[nr - ri] = _num(v, f"stations 里第 {ri} 行的站号")       # 表内部第 0 行在最下面；对外的行号从上往下数
        ot.station_of_row = rows
    elif station_col is not None:
        fy = lambda tx: t.f(tx.x, tx.y)[1]                 # 行的先后按找表坐标架里的 y
        nums = sorted((tx for (ri, c), v in t.texts.items() if c == ot.station_col for tx in v if is_number(tx.text)), key=fy)
        if len(nums) < 3:
            raise ValueError(f"指定的第 {station_col} 列里的数字文字不足 3 个，当不了站号列；站号值请用 stations 逐行给")
        ot.station_of_row = {t.cell(tx.x, tx.y)[0]: number(tx.text) for tx in nums}
    else:
        raise ValueError("候选解释要写明站号：station_column（站号列）或 stations（逐行的站号值）至少给一个")
    # 2) 表头行（站号行以外、含文字的行）
    ot.header_rows = [ri for ri in range(nr) if ri not in ot.station_of_row and any(k[0] == ri for k in t.texts)]
    # 3) 每一列的含义
    cols_spec = spec.get("columns") or {}
    if cols_spec:
        for k in cols_spec:
            try:
                ci = int(k)
            except (TypeError, ValueError):
                raise ValueError(f"columns 的键要写列号（1 到 {nc}，1 起自左向右），给的是 {k!r}") from None
            if not 1 <= ci <= nc:
                raise ValueError(f"columns 里的列号 {ci} 越界（这张表 1 到 {nc} 列）")
        if ot.station_col is None:
            raise ValueError('columns 非空时必须确定实际站号列；已给 stations 只确定逐行站号值，不确定站号列。若图上有可核验的站号列（文字也可以），请同时给 station_column；若没有，当前接口不支持逐行 stations 与非空 columns 并用，不要猜列号')
        ot.columns = []
        for ci in range(nc):
            label = " ".join(t.value(ri, ci) for ri in ot.header_rows if not _is_group_title(t.value(ri, ci))).strip()
            col = Column(ci, label)
            if ci == ot.station_col:
                col.role, col.how = STATION, "调用方给的站号列"
            elif str(ci + 1) in cols_spec:
                role = _role_word(cols_spec[str(ci + 1)])
                if role is None:
                    raise ValueError(f'第 {ci + 1} 列的含义写法不认识：{cols_spec[str(ci + 1)]!r}（可写 "bl"、"wl 300"、"buttock 500"、'
                                     '"bottom"、"deck half"、"deck height"、"deck_z"、"unknown"、"x m"（每站的纵向坐标）")')
                col.role, col.param = role
                if col.role not in (STATION, UNKNOWN):
                    col.how = "调用方给的候选解释（表头文字没有认出）"
            ot.columns.append(col)
        same = {}
        for col in ot.columns:                              # 两列说成同一个含义（例如都是“wl 600”）：后一列会盖住前一列的格子，不能收
            if col.role not in (STATION, UNKNOWN):
                same.setdefault((col.role, col.param), []).append(col.index + 1)
        dup = [v for v in same.values() if len(v) > 1]
        if dup:
            raise ValueError("候选解释里有几列是同一个含义（同一含义的数会互相盖住）：" + "、".join("第 " + "、".join(map(str, v)) + " 列" for v in dup)
                             + "；每一列各给一个含义，分不清的写 unknown")
    else:
        for c in ot.columns:
            if c.index == ot.station_col and c.role != STATION:
                c.role, c.how = STATION, "调用方给的站号列"
    # 4) 表里数字的倍数
    scale = spec.get("cell_scale", 1.0)
    scale = _num(scale, "cell_scale（表里的数字乘上它＝图纸单位）")
    if scale <= 0:
        raise ValueError("cell_scale 要是正数")
    ot.resolution = 1.0                                   # 数字的末一位按这张表自己的文字重新量，不沿用套用以前量到的
    ot.fill_cells()
    if scale != 1.0:
        ot.cells = {k: (None if v[0] is None else v[0] * scale, v[1], v[2], v[3]) for k, v in ot.cells.items()}
        ot.resolution *= scale                            # 数换了倍数，它的取整分辨率跟着换：它是后面认曲线时的容差
        ot.notes.append(f"表里的数字按调用方给的倍数 {scale:g} 换算成图纸单位（cell_scale）。")
    _station_x(ot)
    _note_duplicates(ot)
    unknown = [c.index + 1 for c in ot.columns if c.role == UNKNOWN and str(c.index + 1) not in cols_spec]
    ot.notes.append("这张表按调用方（智能体）给的候选解释读：站号列、每行的站号、各列的含义"
                    + (f"、数字倍数 {scale:g}" if scale != 1.0 else "")
                    + "。解释对不对由后面的图纸曲线、尺寸、单位证据核验，核不过会阻塞。")
    if unknown:
        ot.notes.append("候选解释里没提到、表头也没认出的列：" + "、".join(f"第 {i} 列" for i in unknown))
    return ot
