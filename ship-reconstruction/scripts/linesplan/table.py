"""在图上自动找表格、分格、读出每个格子里的文字和斜线；再把“型值表”的表头解释成有含义的列。不含任何船名、句柄或坐标常数。

思路：
1. 横线按“x 起止范围”分组；成员多的一组可能是一张表的行线。
2. 竖线里，贯穿这组行线的 y 范围、且 x 落在行的 x 范围内的，是这张表的列线；两头的列线必须存在。
3. 落在这个矩形里的数字文字越多，越像一张数据表（用来在多张表里挑型值表）。
4. 文字按锚点归格；斜线按“线段实际穿过哪些格”归格（一笔跨过格角的斜线会穿过好几格）。
"""
import bisect
import re
from dataclasses import dataclass, field

import numpy as np

from .dxfio import Text, cluster

NUM = re.compile(r"^[+-]?\d+(?:\.\d+)?$")


def is_number(s):
    return bool(NUM.match(s.replace(" ", "")))


@dataclass
class Table:
    cols: list            # 列线 x，自左向右
    rows: list            # 行线 y，自下而上
    texts: dict = field(default_factory=dict)      # (行号, 列号) -> [Text]；行号 0 是最下面一行
    slashes: dict = field(default_factory=dict)    # (行号, 列号) -> [LINE 句柄]
    hlines: list = field(default_factory=list)     # (y, 句柄)
    vlines: list = field(default_factory=list)     # (x, 句柄)
    frame: int = 0                               # 找表时把图纸转了多少度（0/90/180/270）
    f: object = None                             # 图纸坐标 → 找表坐标架
    tol: float = 2.0                             # 列线归到哪一列的容差（图纸单位）；找表时按列距设成相对值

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


def _find_in_frame(d, f, frame, min_rows, min_cols):
    """在一个转了 0/90/180/270 度的坐标架里找表。所有容差都按图纸的尺度单位 d.scale 取相对值。"""
    u = d.scale
    # 把每条线段的两端点换到这个坐标架，再按“在这个坐标架里横还是竖”重新分类
    H, V, D = [], [], []
    segs = [((xa, y), (xb, y), h) for y, xa, xb, h in d.hlines] + [((x, ya), (x, yb), h) for x, ya, yb, h in d.vlines]
    for a, b, h in segs:
        p, q = f(*a), f(*b)
        if abs(p[1] - q[1]) <= 1e-3 * abs(p[0] - q[0]) and p[0] != q[0]:
            H.append((p[1], min(p[0], q[0]), max(p[0], q[0]), h))
        elif abs(p[0] - q[0]) <= 1e-3 * abs(p[1] - q[1]) and p[1] != q[1]:
            V.append((p[0], min(p[1], q[1]), max(p[1], q[1]), h))
    D = [(f(*a), f(*b), h) for a, b, h in d.dlines]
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
        t = Table(xs, ys); t.frame = frame; t.f = f
        t.tol = 0.2 * float(min(np.diff(xs)))     # 相邻列线间距的两成：远小于列距，远大于列线的归并容差
        t._v = [(x, y0, y1, h) for x, y0, y1, h in V if xs[0] - 0.01 * u <= x <= xs[-1] + 0.01 * u]
        t.hlines = [(y, h) for y, x0, x1, h in H if ya - 0.01 * u <= y <= yb + 0.01 * u and min(x1, xb) - max(x0, xa) >= 0.5 * (xb - xa)]
        t.vlines = [(x, h) for x, y0, y1, h in t._v]
        for tx in d.texts:
            c = t.cell(tx.x, tx.y)
            if c is not None and tx.h <= 1.2 * u:                     # 比表里常见字高还高的字（图名等）不算
                t.texts.setdefault(c, []).append(tx)
        def in_frame(x, y):                  # a、b 已经在找表的坐标架里，不能再转一次
            ci, ri = bisect.bisect_right(xs, x) - 1, bisect.bisect_right(ys, y) - 1
            return (ri, ci) if 0 <= ci < len(xs) - 1 and 0 <= ri < len(ys) - 1 else None
        for a, b, h in D:                     # 斜线：线段实际穿过的每一格都记上
            if in_frame(*a) is None and in_frame(*b) is None:
                continue
            n = 4000; last = None
            for t0, t1 in zip(np.linspace(0, 1, n)[:-1], np.linspace(0, 1, n)[1:]):
                tm = (t0 + t1) / 2
                c = in_frame(a[0] + tm * (b[0] - a[0]), a[1] + tm * (b[1] - a[1]))
                if c is not None and c != last:
                    t.slashes.setdefault(c, []).append(h); last = c
        tables.append(t)
    return tables


def find_tables(d, min_rows=3, min_cols=2):
    """在一整张图里找所有“行线 + 列线”围成的表，按格内数字个数从多到少排。
    图纸可能整体转了 90 度的整数倍：四个坐标架里各找一遍，取“数字多、而且文字在这个坐标架里是横着写”的那个。"""
    scored = []
    for frame, f in FRAMES.items():
        ts = _find_in_frame(d, f, frame, min_rows, min_cols)
        num = max((t.n_numeric() for t in ts), default=0)
        horiz = 0
        if ts:
            best = max(ts, key=lambda t: t.n_numeric())
            horiz = sum(1 for ts_ in best.texts.values() for x in ts_ if abs(((x.rot - frame) % 180)) <= 5.0)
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
P_HALF = re.compile(r"半\s*宽|宽\s*值|HALF|BREADTH|Breadth")
P_HEIGHT = re.compile(r"高\s*度|高\s*值|HEIGHT|Height|高度值")

# 列的含义
STATION, BL, DECK_Y, BOTTOM, DECK_Z, UNKNOWN = "station", "bl", "deck_y", "bottom", "deck_z", "unknown"


@dataclass
class Column:
    index: int
    label: str
    role: str = UNKNOWN            # station / bl / wl / deck_y / bottom / buttock / deck_z / unknown
    param: float = None            # 水线的高度、纵剖线的半宽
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

    # ---- 读法 ----
    def get(self, station, role, param=None):
        return self.cells.get((station, role, param))

    def stations(self):
        return sorted(self.station_of_row.values())

    def summary(self):
        cells = [(ri, ci) for ri in self.station_of_row for ci in range(self.t.n_cols) if ci != self.station_col]
        num = sum(1 for k in cells if is_number(self.t.value(*k)))
        sl = sum(1 for k in cells if k in self.t.slashes)
        return dict(行数=self.t.n_rows, 列数=self.t.n_cols, 表头行=len(self.header_rows), 站号行=len(self.station_of_row),
                    数据区格数=len(cells), 数字格=num, 斜线格=sl, 空白格=len(cells) - num - sl,
                    含义未定的列=[c.index + 1 for c in self.columns if c.role == UNKNOWN])


def _role_of(label, block):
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
        return ("deck_z" if block == "height" else "deck_y"), None
    return UNKNOWN, None


def parse_offset_table(table: Table, log=None):
    """把一张 Table 解释成型值表：找站号列、表头行，给每一列定含义。解释不了的地方如实记在 notes 里。"""
    ot = OffsetTable(table)
    nr, nc = table.n_rows, table.n_cols
    # 1) 站号列：按文字找——这一列的数字文字沿 y 单调、而且最多
    best = None
    for ci in range(nc):
        fy = lambda t: table.f(t.x, t.y)[1]                 # 行的先后按找表坐标架里的 y，不按图纸 y
        ts = sorted((t for (ri, c), v in table.texts.items() if c == ci for t in v), key=fy)
        nums = [t for t in ts if is_number(t.text)]
        if len(nums) < 3:
            continue
        for sign in (1, -1):
            seq = [float(t.text) for t in nums[::sign]]
            if all(b > a for a, b in zip(seq, seq[1:])):
                if best is None or len(nums) > len(best[1]):
                    best = (ci, nums)
    if best is None:
        ot.notes.append("没有找到“沿行单调递增的数字列”，无法确定站号列。")
        return ot
    ot.station_col = best[0]
    stacked = {}                                   # 同一格里挤了几个站号 → 行线不全
    for t in best[1]:
        stacked.setdefault(table.cell(t.x, t.y), []).append(t)
    multi = [k for k, v in table.texts.items() if len(v) > 1 and all(is_number(t.text) for t in v)]
    if any(len(v) > 1 for v in stacked.values()) or multi:      # 站号挤在一格，或别的格子里挤了两个数字，都说明行线不全
        hdr = [y for y in table.rows[1:-1] if all(table.f(t.x, t.y)[1] < y for t in best[1])]   # 比所有站号文字都高的行线（表头和数据区的分界）保留
        y0 = max(hdr) if hdr else None
        rows_txt = [t for ts in table.texts.values() for t in ts if is_number(t.text) and (y0 is None or table.f(t.x, t.y)[1] < y0)]       # 只取表头线以下（数据区）的数字
        ys_s = sorted(fy(t) for t in best[1])
        spacing = float(min(np.diff(ys_s))) if len(ys_s) > 1 else 0.05 * (table.rows[-1] - table.rows[0])
        table.rebuild_rows_from_texts(rows_txt, keep=hdr, tol=0.3 * spacing)
        ot.notes.append(f"表格的行线不全（有的格里挤了两个站号）：已按站号文字的行重建行界，共 {table.n_rows} 行。")
        nr = table.n_rows
    ot.station_of_row = {table.cell(t.x, t.y)[0]: float(t.text) for t in best[1]}
    # 2) 表头行：站号行以外、含文字的行
    ot.header_rows = [ri for ri in range(nr) if ri not in ot.station_of_row and any(k[0] == ri for k in table.texts)]
    # 3) 跨格的表头（“半宽值 / 高度值”）：定每个跨格的范围
    half_spans, height_spans = [], []
    for ri in ot.header_rows:
        for a, b in table.spans(ri):
            labels = " ".join(table.value(ri, ci) for ci in range(a, b + 1)).replace(" ", "")
            if P_HALF.search(labels):
                half_spans.append((a, b))
            if P_HEIGHT.search(labels):
                height_spans.append((a, b))
    # 跨了好几列的标题（“半宽值”“高度值”）不算某一位列的表头
    spanning = {(ri, ci) for ri in ot.header_rows for a, b in table.spans(ri) if b > a for ci in range(a, b + 1)}
    for ci in range(nc):
        label = " ".join(table.value(ri, ci) for ri in ot.header_rows if (ri, ci) not in spanning).strip()
        col = Column(ci, label)
        if ci == ot.station_col:
            col.role, col.how = STATION, "单调递增的数字列"
            ot.columns.append(col); continue
        if any(a <= ci <= b for a, b in half_spans):
            col.block = "half"
        elif any(a <= ci <= b for a, b in height_spans):
            col.block = "height"
        col.role, col.param = _role_of(label, col.block)
        if col.role != UNKNOWN:
            col.how = "表头文字" + ("＋跨格表头" if (col.role in ("deck_y", "deck_z")) else "")
        ot.columns.append(col)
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
    for ri, st in ot.station_of_row.items():
        for c in ot.columns:
            if c.role in (STATION, UNKNOWN):
                continue
            raw = table.value(ri, c.index)
            v = float(raw) if is_number(raw) else None
            ot.cells[(st, c.role, c.param)] = (v, raw, ri, c.index)
            if v is not None and "." in raw:                  # 数字写到小数点后第几位
                ot.resolution = min(ot.resolution, 10.0 ** -len(raw.replace(" ", "").split(".", 1)[1]))
    if any(c.role == UNKNOWN for c in ot.columns):
        ot.notes.append("这些列的含义没有定下来：" + "、".join(f"第 {c.index + 1} 列“{c.label or '（无文字）'}”" for c in ot.columns if c.role == UNKNOWN))
    if not half_spans and not height_spans:
        ot.notes.append("表头里没有找到“半宽值 / 高度值”的跨格标题，两个“甲板边线”列谁半宽谁高度未区分。")
    return ot
