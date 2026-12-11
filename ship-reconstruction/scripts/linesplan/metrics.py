"""模型质量的几项核对。冻结的 v0 和以后的每个版本都用这里同一套函数量，才能前后比。
长度是米，误差是毫米。“访问器”（acc）把一个版本取值的方法统一成几个同名函数：
  wl(z, x) 半宽、bl(x) 平底边线半宽、keel(x) 船底高、buttock(yb, x) 纵剖线高、deck(x) -> (半宽, 高)、section(x, skip=()) 半剖面折线。"""
import numpy as np
import trimesh

from .hull import densify, resample
from .table import STATION, UNKNOWN, is_number


def item_name(role, p):
    return {"wl": lambda: f"{p:.4g}WL 半宽", "bl": lambda: "BL 半宽", "bottom": lambda: "船底高", "buttock": lambda: f"{p:.4g}剖高",
            "deck_y": lambda: "甲板边线半宽", "deck_z": lambda: "甲板边线高"}.get(role, lambda: f"{role} {p}")()


def dist_to_polyline(P, poly):
    """P 里每个点到折线 poly 的最近距离（米）。"""
    A, B = np.asarray(poly)[:-1], np.asarray(poly)[1:]
    AB = B - A
    den = np.maximum((AB * AB).sum(1), 1e-12)
    t = np.clip(((np.asarray(P)[:, None, :] - A[None]) * AB[None]).sum(2) / den[None], 0, 1)
    return np.sqrt(((A[None] + t[:, :, None] * AB[None] - np.asarray(P)[:, None, :]) ** 2).sum(2)).min(axis=1)


def table_check(acc, M, bl=True):
    """型值表里的每个数，与模型上对应位置比。比法与 v0 的“表 vs 曲线”相同，但用的是更正以后的表（201 个数）。
    空格和斜线不是数，不在这里比；空格的含义另见 blank_check。
    原文是空格、读表时按图上的线核过补成“同上 / 同左”的格另算一项（“按同上同左补的格”），不混进上面的数字里——
    这样表里原本印着的数那部分的平均、最大还能与补格以前逐项比。"""
    filled = getattr(M, "filled", {})
    rows, n_all, n_bl, fill = [], 0, 0, []
    for (st, r, p), tv in sorted(M.table.items()):
        if r == "bl" and not bl:
            n_all += (st, r, p) not in filled
            n_bl += 1                                                # 平底边线是平底与舭部圆弧的切点，网格的折线上没有这个点，量不准
            continue
        if hasattr(acc, "last_ill"):
            acc.last_ill = False
        mv = _value(acc, r, M._m(p) if r in ("wl", "buttock") else p, st * M.spacing)   # 水线的高度、纵剖线的半宽换成米
        how = filled.get((st, r, p))
        if how is None:
            n_all += 1
            rows.append((st, item_name(r, p), tv, mv, bool(getattr(acc, "last_ill", False)), r))
        else:                                                        # 补成“同上 / 同左”的格另算
            fill.append((st, item_name(r, p) + f"（{how}）", tv, mv, bool(getattr(acc, "last_ill", False)), r))
    own = _table_stats(rows)
    own[0]["表里的数字"], own[0]["没比的平底边线格数"] = n_all, n_bl
    got = _table_stats(fill)
    bad = [f"{st:g} 号站 {n}：补成 {tv / M._u:g}，" + ("模型上没有这个点" if mv is None else f"模型上 {mv:.4f}（差 {(mv - tv) * 1000:+.1f} 毫米）")
           for st, n, tv, mv, ill, r in fill if mv is None or abs((mv - tv) * 1000) > 5.0]
    own[0]["按同上同左补的格数"] = len(fill)
    own[0]["按同上同左补的格"] = dict(与模型相差不到5毫米=len(fill) - len(bad), 对不上的=len(bad), 平均毫米=got[0]["平均毫米"], 最大毫米=got[0]["最大毫米"],
                              没法判断的格=got[0]["没有对应的"], 对不上的明细=bad)
    return own[0], own[1] + got[1]


def _table_stats(rows):
    got = [o for o in rows if o[3] is not None]
    cmp_ = [(st, n, tv, mv, (mv - tv) * 1000) for st, n, tv, mv, ill, r in got if not ill]
    weak = [(st, n, tv, (mv - tv) * 1000, "剖面在这里太平缓" if r == "wl" else "剖面在这里是直舷") for st, n, tv, mv, ill, r in got if ill]
    d = np.array([abs(c[4]) for c in cmp_]) if cmp_ else np.array([0.0])
    worst = sorted(cmp_, key=lambda c: -abs(c[4]))[:8]
    return dict(比了的格数=len(cmp_), 条件差照量但不计入的格数=len(weak), 模型上没有对应的格数=len(rows) - len(got),
                平均毫米=round(float(d.mean()), 2), 最大毫米=round(float(d.max()), 1), 超过20毫米的格数=int((d > 20).sum()),
                最差=[f"{st:g} 号站 {n}：差 {dd:+.1f} 毫米" for st, n, tv, mv, dd in worst],
                条件差的格=[f"{st:g} 号站 {n}：差 {dd:+.1f} 毫米（{why}，折线上量不准，不计入）" for st, n, tv, dd, why in weak],
                没有对应的=[f"{st:g} 号站 {n}" for st, n, tv, mv, ill, r in rows if mv is None]), \
        [(st, n, tv, mv, (mv - tv) * 1000) for st, n, tv, mv, ill, r in got] + [(st, n, tv, None, None) for st, n, tv, mv, ill, r in rows if mv is None]


def cell_semantics(acc, M, tol_mm=5.0, acc_bl=None):
    """型值表里的空格和斜线各是什么意思，拿模型去核。
    空格：按“与同一个分块（半宽值、高度值）里左边最近的有数字的格相同，左边没有数字就看上面”理解，与模型上对应位置的数比。
    不能跨分块：高度值分块最左边一列（船底）的空格，左边是半宽值分块的甲板边线半宽，与它无关。
    斜线：按“这个位置上没有这个点”理解，看模型上是不是也没有。核不上的如实列出。
    acc_bl：平底边线的格用它量（网格的点不够密时，平底边线在网格折线上量不准）。"""
    ot, t = M.lp.ot, M.lp.ot.t
    B_ok, B_bad, S_ok, S_bad, unknown = [], [], [], [], []
    for ri, st in sorted(ot.station_of_row.items()):
        for c in ot.columns:
            if c.role in (STATION, "x", UNKNOWN):           # 纵向坐标列（x）不是型值
                continue
            raw = t.value(ri, c.index).strip()
            x = st * M.spacing
            mv = _value(acc_bl if (c.role == "bl" and acc_bl is not None) else acc, c.role, M._m(c.param) if c.role in ("wl", "buttock") else c.param, x)
            tag = f"{st:g} 号站 {item_name(c.role, c.param)}"
            if raw == "/":
                (S_ok if mv is None else S_bad).append(tag + ("" if mv is None else f"：模型上这一点是 {mv:.4f}"))
                continue
            if is_number(raw):
                continue
            hv = None
            left = sorted((cc.index for cc in ot.columns if cc.block == c.block and cc.index < c.index and cc.role not in (STATION, UNKNOWN)), reverse=True)
            for cj in left:                                                # 先看同一个分块里左边
                v = t.value(ri, cj).strip()
                if is_number(v):
                    hv = float(v.replace(" ", "")); how = f"同左（{item_name(ot.columns[cj].role, ot.columns[cj].param)}）"; break
            if hv is None:
                for rj in range(ri - 1, -1, -1):                          # 再看上面
                    v = t.value(rj, c.index).strip()
                    if is_number(v):
                        hv = float(v.replace(" ", "")); how = f"同上（{ot.station_of_row[rj]:g} 号站）"; break
            if hv is None:
                unknown.append(tag + "：左边、上面都没有数字，没法按“同”理解")
                continue
            if mv is None:
                B_bad.append(f"{tag}：按{how}应是 {hv:g}，但模型上没有这个点")
            else:
                dd = (mv - hv * M._u) * 1000
                (B_ok if abs(dd) <= tol_mm else B_bad).append(f"{tag}：按{how}应是 {hv:g}，模型上 {mv:.4f}（差 {dd:+.1f} 毫米）")
    return dict(空格=dict(按同左或同上理解且与模型相差不到5毫米=len(B_ok), 对不上的=len(B_bad), 没法判断的=len(unknown), 对不上的明细=B_bad, 没法判断的明细=unknown),
                斜线=dict(模型上也没有这个点的=len(S_ok), 模型上有这个点的=len(S_bad), 对不上的明细=S_bad))


def _value(acc, role, p, x):
    return {"wl": lambda: acc.wl(p, x), "bl": lambda: acc.bl(x), "bottom": lambda: acc.keel(x), "buttock": lambda: acc.buttock(p, x),
            "deck_y": lambda: acc.deck(x)[0], "deck_z": lambda: acc.deck(x)[1]}.get(role, lambda: None)()


class MeshAccess:
    """从网格的剖面上取值——模型里实际有的几何。rings 是 build() 返回的 rings（或 rings_of(mesh)）；N 是每一圈上半剖面的点数。
    一圈的点序是：y 为负一侧的甲板边线 → 向下 → 船中线 → y 为正一侧向上 → 甲板边线 → 甲板，所以 y 为正一侧的半剖面是第 N-1…2N-2 个点。"""
    def __init__(self, rings, N=48):
        self.r = {round(float(x), 5): np.asarray(p, float) for x, p in rings}
        self.N = N
        self.last_ill = False                     # 最近一次取值的地方是不是太平缓或太陡（在折线上量不准）

    def _half(self, x):
        p = self.r.get(round(float(x), 5))
        return None if p is None else p[self.N - 1: 2 * self.N - 1]

    def section(self, x, skip=()):
        return self._half(x)

    def keel(self, x):
        h = self._half(x)
        return None if h is None else float(h[0, 1])

    def wl(self, z, x):
        h = self._half(x)
        if h is None or z < h[0, 1] - 1e-9 or z > h[-1, 1] + 1e-9:
            return None
        y, slope = _outer(h, z)
        self.last_ill = slope is not None and slope < 0.3     # 剖面在这个高度上太平缓（高度差一点、半宽差很多）：照量，但不计入平均
        return y

    def bl(self, x):
        h = self._half(x)
        if h is None or h[0, 1] > 1e-6:
            return None
        n = int(np.sum(h[:, 1] <= h[0, 1] + 1e-6))                    # 平底上有几个点
        if n < 2:
            return None
        if n < len(h) - 1 and h[n, 1] < h[n + 1, 1]:                    # 平底边线一般不是网格上的点：沿圆弧起始处的切线延长到底
            return float(h[n, 0] - (h[n, 1] - h[0, 1]) * (h[n + 1, 0] - h[n, 0]) / (h[n + 1, 1] - h[n, 1]))
        return float(h[n - 1, 0])

    def buttock(self, yb, x):
        h = self._half(x)
        if h is None or yb > h[-1, 0] + 1e-9:
            return None
        ys, zs = h[:, 0], h[:, 1]
        j = int(np.searchsorted(ys, yb))                   # 第一个半宽不小于 yb 的点
        if j >= len(ys) or abs(ys[j] - yb) < 1e-12:
            return float(zs[min(j, len(ys) - 1)])
        dz = zs[j] - zs[j - 1]
        self.last_ill = dz != 0 and abs((ys[j] - ys[j - 1]) / dz) < 0.3     # 这里是直舷（半宽差一点、高度差很多）：照量，但不计入平均
        return float(zs[j - 1] + (yb - ys[j - 1]) / (ys[j] - ys[j - 1]) * (zs[j] - zs[j - 1]))

    def deck(self, x):
        h = self._half(x)
        return (None, None) if h is None else (float(h[-1, 0]), float(h[-1, 1]))     # 半剖面的最后一个点就是甲板边线；这个位置没有圈就都没有


def _outer(poly, z):
    """半剖面折线（从船底到甲板边线，不闭合）在高度 z 处最靠外的半宽，和穿过处的坡度（高度每变化 1 米半宽变化多少米）。
    这一圈够不到这个高度返回 (None, None)。"""
    y, s = None, None
    for a, b in zip(poly[:-1], poly[1:]):
        if (a[1] - z) * (b[1] - z) <= 0 and a[1] != b[1]:
            dy = abs(b[0] - a[0])
            yy = abs(a[0] + (z - a[1]) / (b[1] - a[1]) * (b[0] - a[0]))
            if y is None or yy > y:
                y, s = yy, (float("inf") if dy < 1e-12 else abs(b[1] - a[1]) / dy)
    return y, s


def body_check(acc, M, skip=(), dense=False):
    """横剖线图里画了的剖面 vs 模型在同一站号处的剖面。与 v0 相同的比法：图上的点（只取半宽、甲板边线以下）到模型剖面折线的距离；
    另加一个反方向：模型的点到图上剖面的距离（v0 没量这个，模型鼓出去的地方 v0 的量法看不出来）。
    skip 里的站号当作没画（检验画了的剖面之间过渡得准不准）。"""
    out = []
    for st, b in sorted(M.body.items()):
        sec = acc.section(st * M.spacing, skip=(st,) if st in skip else ())
        if sec is None:
            out.append(dict(站=st, 句柄=b["handle"], 备注="这个站号上模型没有剖面")); continue
        model = sec if isinstance(acc, MeshAccess) else resample(densify(sec) if dense else sec, 800)      # 与建网时同样的剖面
        P = b["P"]
        pts = P[(P[:, 0] > 0.02) & (P[:, 1] <= model[-1, 1] + 1e-3)]
        d1 = dist_to_polyline(pts, model) * 1000
        mp = model[(model[:, 1] >= b["zmin"] - 1e-3) & (model[:, 1] <= b["zmax"] + 1e-3) & (model[:, 0] <= b["ymax"] + 0.05)]
        d2 = dist_to_polyline(mp, P) * 1000
        w = pts[int(d1.argmax())]
        out.append(dict(站=st, 句柄=b["handle"], 比点数=int(len(d1)), 最大毫米=round(float(d1.max()), 1), 平均毫米=round(float(d1.mean()), 2),
                        百分之九十五以内毫米=round(float(np.percentile(d1, 95)), 1), 模型到图最大毫米=round(float(d2.max()), 1),
                        最差点=[round(float(w[0]), 3), round(float(w[1]), 3)]))
    good = [o for o in out if "最大毫米" in o]
    return dict(剖面条数=len(good), 站号=[o["站"] for o in good], 平均毫米=round(float(np.mean([o["平均毫米"] for o in good])), 2) if good else None,
                最大毫米=round(max(o["最大毫米"] for o in good), 1) if good else None,
                模型到图最大毫米=round(max(o["模型到图最大毫米"] for o in good), 1) if good else None,
                不到10毫米的剖面=f"{sum(o['最大毫米'] < 10 for o in good)}/{len(good)}",
                逐条=[f"{o['站']:g} 号站 句柄 {o['句柄']}：比了 {o['比点数']} 点，最大差 {o['最大毫米']:.1f} 毫米，平均 {o['平均毫米']:.1f} 毫米，"
                      f"95% 以内在 {o['百分之九十五以内毫米']:.1f} 毫米；模型到图最大 {o['模型到图最大毫米']:.1f} 毫米；最差点离中线 {o['最差点'][0]:.2f} 米、高 {o['最差点'][1]:.2f} 米" for o in good]
                + [f"{o['站']:g} 号站：{o['备注']}" for o in out if "备注" in o]), out


# ---------------- 从网格量 ----------------

def rings_of(mesh, N=None):
    """网格里每一圈的 (x, 这一圈的 (y, z) 点)。只适用于顶点正好是一圈圈顺次排下来的网格（build() 搭的、没有合并过顶点的；
    端盖不添顶点）。带船尾外飘的网格合并过顶点，分不出圈，用 build() 返回的 rings。
    给了每圈半剖面的点数 N 时按点数切圈（船尾外飘那一圈和 0 号站那一圈在同一个 x 上，不能按 x 分）；不给时按 x 分。"""
    body = np.asarray(mesh.vertices, float)
    if N is None:
        xb = np.round(body[:, 0], 5)
        return [(float(x), body[xb == x][:, 1:]) for x in np.unique(xb)]
    per = 2 * N + 8
    assert len(body) % per == 0, f"顶点数 {len(body)} 不是每圈 {per} 个的整数倍"
    R = body.reshape(-1, per, 3)
    return [(float(R[i, 0, 0]), R[i, :, 1:]) for i in range(len(R))]


def _clip_below(poly, d):
    out = []
    for a, b in zip(poly, np.roll(poly, -1, axis=0)):
        ina, inb = a[1] <= d, b[1] <= d
        if ina:
            out.append(a)
        if ina != inb:
            out.append(a + (d - a[1]) / (b[1] - a[1]) * (b - a))
    return np.array(out) if out else np.zeros((0, 2))


def displacement(rings, drafts, printed):
    """排水体积：每一圈在吃水以下的面积，沿 x 积分。内河船按 1 吨 = 1 立方米与图上写的满载排水量比。"""
    xs = np.array([x for x, _ in rings])
    out = {}
    for g, d in sorted(drafts.items()):
        a = np.array([_area(_clip_below(p, d)) for _, p in rings])
        v = float(np.trapezoid(a, xs))
        p = printed.get(g)
        out[f"{g}级 吃水{d:g}米"] = dict(模型立方米=round(v, 1), 图上吨=p, 差百分比=None if p is None else round((v / p - 1) * 100, 2))
    return out


def _area(poly):
    if len(poly) < 3:
        return 0.0
    return 0.5 * abs(float(np.dot(poly[:, 0], np.roll(poly[:, 1], -1)) - np.dot(poly[:, 1], np.roll(poly[:, 0], -1))))


def mesh_stats(mesh):
    lo, hi = mesh.bounds
    return dict(封闭=bool(mesh.is_watertight), 面方向一致=bool(mesh.is_winding_consistent), 顶点=int(len(mesh.vertices)), 三角形=int(len(mesh.faces)),
                体积立方米=round(float(mesh.volume), 1), 长=round(float(hi[0] - lo[0]), 3), 宽=round(float(hi[1] - lo[1]), 3), 高=round(float(hi[2] - lo[2]), 3),
                x范围=[round(float(lo[0]), 3), round(float(hi[0]), 3)], z范围=[round(float(lo[2]), 3), round(float(hi[2]), 3)])


def hull_curves(M):
    """认出身份的每一条船体线 → 模型坐标里的取样点（米）。左右对称的线两侧各出一条。"""
    out = []
    for (v, r, p), ps in sorted(M.R.items(), key=str):
        for f in ps.fns:
            xs = np.linspace(f.lo, f.hi, 150)
            val = np.asarray(f.f(xs), float)
            if v == "plan":
                z = np.full(len(xs), p) if r == "wl" else np.array([M.keel(x) if r == "bl" else M.deck(x)[1] for x in xs])
                for s in (1, -1):
                    out.append((f"{f.name} {f.handle}", np.column_stack([xs, s * val, z])))
            else:
                y = np.zeros(len(xs)) if r == "bottom" else np.full(len(xs), p) if r == "buttock" else np.array([M.deck(x)[0] for x in xs])
                for s in (1, -1):
                    out.append((f"{f.name} {f.handle}", np.column_stack([xs, s * y, val])))
    for f in M.knuckle:
        xs = np.linspace(f.lo, f.hi, 150)
        out.append(("折角线 " + f.handle, np.column_stack([xs, [M.deck(x)[0] for x in xs], f.f(xs)])))
    for f in M.bow_chain:
        xs = np.linspace(f.lo, f.hi, 150)
        out.append(("首柱一带 " + f.handle, np.column_stack([xs, np.zeros(len(xs)), f.f(xs)])))
    for f in M.stern_lines:
        xs = np.linspace(f.lo, f.hi, 60)
        out.append(("船尾斜线 " + f.handle, np.column_stack([xs, np.zeros(len(xs)), f.f(xs)])))
    for e in M.edges_prof:
        out.append(("船尾端线 " + e["handle"], np.array([[e["x"], 0.0, z] for z in np.linspace(e["z0"], e["z1"], 40)])))
    for f in M.stern_plan:
        xs = np.linspace(f.lo, f.hi, 60)
        for s in (1, -1):
            out.append(("船尾甲板边线 " + f.handle, np.column_stack([xs, s * f.f(xs), [M.deck(x)[1] for x in xs]])))
    return out


def curve_coverage(mesh, M):
    """图上认出来的每一条船体线，离模型表面最远多少（毫米）。看的是“图上画的线有多少落在模型上”。"""
    rows = []
    for name, P in hull_curves(M):
        _, dist, _ = trimesh.proximity.closest_point(mesh, P)
        rows.append((name, len(P), float(dist.max() * 1000), float(dist.mean() * 1000)))
    mx = np.array([r[2] for r in rows])
    return dict(线数=len(rows), 最远不到5毫米的线=int((mx <= 5).sum()), 最远不到20毫米的线=int((mx <= 20).sum()), 最远不到50毫米的线=int((mx <= 50).sum()),
                全部线里最远毫米=round(float(mx.max()), 1),
                超过20毫米的线=[f"{n}：最远 {a:.0f} 毫米，平均 {b:.0f} 毫米" for n, k, a, b in rows if a > 20]), rows


def fairness(rings, x_lo, x_hi):
    """不光顺程度。纵向：每一圈上同一位置的点连成的线，按 0.05 米等间隔插值后取三阶差分，除以间隔的三次方（单位 1/米²）；
    横向：每一圈的半剖面按围长等间隔取样后同样取三阶差分。都是均方根，越小越顺。只量 x_lo…x_hi 之间。"""
    sel = [(x, p) for x, p in rings if x_lo - 1e-9 <= x <= x_hi + 1e-9]
    sel.sort(key=lambda r: r[0])
    xs = np.array([x for x, _ in sel])
    P = np.array([p for _, p in sel])                                   # (圈, 圈上位置, (y, z))
    g = np.arange(x_lo, x_hi, 0.05)
    L = np.stack([np.interp(g, xs, P[:, j, 0]) for j in range(P.shape[1])] + [np.interp(g, xs, P[:, j, 1]) for j in range(P.shape[1])], axis=0)
    d3 = np.diff(L, 3, axis=1) / 0.05 ** 3
    rl = np.sqrt((d3 ** 2).mean(axis=1))
    return dict(范围米=[x_lo, x_hi], 纵向线数=int(len(rl)), 纵向均方根平均=round(float(rl.mean()), 4), 纵向均方根最大=round(float(rl.max()), 4))
