"""合成型线图的独立评分：拿建出来的船壳网格对解析真值量误差，不看被检验流程自己写的质量报告。

用法：python -I benchmarks/lines-plan/score.py <运行目录> <图纸.truth.json> --dxf <图纸.dxf> [--out 评分.json] [--step 0.2]
只读三样东西：网格（运行目录里的 hull.glb，按文件里的坐标契约换回船体坐标）、真值文件（船型参数、排水体积、画了哪些站的剖面）、
图纸 DXF（量图本身的误差）。网格的封闭、流形、自交用 Skill 统一的 geometry.quality（CGAL 精确判定），这里不另写一套。

量什么（长度都是毫米，体积是相对误差）：
  主尺度   总长、船尾端位置、型宽、最大高度、中站甲板边线高度对真值
  剖面     沿船长每隔 step 米切一圈（站号两侧、首柱头前另外加），真值剖面与模型剖面之间的距离，两个方向都量，
           按“离画了的剖面多远”分区汇总；每圈的面积差
  半宽     各站号、各条水线高度上的半宽对真值（型值表的数在模型上还在不在）
  排水体积 各吃水以下、整个封闭体积（含梁拱）
  曲面     真值曲面上取点（各条水线、纵剖线、船底线、平底边线、甲板边线、甲板面、画的剖面、船尾端面），到模型曲面的距离
  图的误差 真值曲面上的点到图上最近的线的距离：读图读得再好也只能做到这一步
"""
import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import cKDTree

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from coordinate_contract import convert, read_meta        # noqa: E402
from geometry import quality                              # noqa: E402

sys.path.insert(0, str(HERE))
from synth_lines_plan import Form, Hull, _pieces_of          # noqa: E402

SCHEMA = "synthetic-lines-plan-score/1"
CURVE_TYPES = ("SPLINE", "LWPOLYLINE", "POLYLINE", "LINE", "ARC", "CIRCLE")
REGIONS = ("画了剖面的站上", "离画了的剖面半站以内", "离画了的剖面半站到一站", "离画了的剖面一站以上", "最后一站到首柱头", "0 号站以后（船尾）", "没有画剖面")


def mm(v):
    return None if v is None or not np.isfinite(v) else round(float(v) * 1000.0, 3)


def stats(d):
    """一段距离（米）的汇总：最大、平均、均方根、95% 分位，都是毫米。"""
    d = np.asarray(d, float).ravel()
    if not len(d):
        return dict(n=0, 最大毫米=None, 平均毫米=None, 均方根毫米=None, 百分之九十五以内毫米=None)
    return dict(n=int(len(d)), 最大毫米=mm(d.max()), 平均毫米=mm(d.mean()), 均方根毫米=mm(np.sqrt((d ** 2).mean())),
                百分之九十五以内毫米=mm(np.percentile(d, 95)))


def rel(a, b):
    return None if not (np.isfinite(a) and np.isfinite(b) and b) else round(float(a / b - 1) * 100, 4)


def load_mesh(path):
    meta = read_meta(Path(path)).get("coordinates")
    if not meta:
        raise ValueError("网格文件里没有坐标契约")
    m = trimesh.load(path, force="mesh", process=False)
    m.vertices = convert(m.vertices, "gltf_y_up", meta["reference_frame"], meta)
    return m


def dist_points_segments(P, A, B):
    """点 P（m, 2）到线段 A→B（n, 2）的最短距离（m,）。"""
    P, A, B = np.asarray(P, float), np.asarray(A, float), np.asarray(B, float)
    ab = B - A
    den = np.maximum((ab * ab).sum(1), 1e-30)
    out = np.empty(len(P))
    for i in range(0, len(P), 256):
        Q = P[i:i + 256]
        t = np.clip(((Q[:, None, :] - A[None]) * ab[None]).sum(-1) / den[None], 0.0, 1.0)
        out[i:i + 256] = np.linalg.norm(Q[:, None, :] - (A[None] + t[..., None] * ab[None]), axis=-1).min(1)
    return out


def cut(mesh, x):
    """网格被 x 处的竖直面切出的线段（n, 2, 2），后两维是 (y, z)；切不到返回 None。
    同一个四边形剖成的两个三角形各给出一条重合的线段，去掉重复的。"""
    seg = trimesh.intersections.mesh_plane(mesh, np.array([1.0, 0.0, 0.0]), np.array([x, 0.0, 0.0]))
    if seg is None or len(seg) < 3:
        return None
    seg = seg[:, :, 1:]
    s = np.sort(seg, axis=1)                                      # 两个端点按字典序排好，方向相反的重复线段也算同一条
    _, idx = np.unique(s.reshape(len(seg), 4), axis=0, return_index=True)
    return seg[np.sort(idx)]


def half_breadth(seg, z):
    """这一圈在高度 z 处 y 为正一侧最外面的半宽（米）；到不了这个高度返回 nan。"""
    a, b = seg[:, 0], seg[:, 1]
    hit = ((a[:, 1] - z) * (b[:, 1] - z) <= 0) & (np.abs(a[:, 1] - b[:, 1]) > 1e-12) & (np.maximum(a[:, 0], b[:, 0]) > 0)
    if not hit.any():
        return np.nan
    t = (z - a[hit, 1]) / (b[hit, 1] - a[hit, 1])
    return float(np.max(a[hit, 0] + t * (b[hit, 0] - a[hit, 0])))


def loops_area(seg):
    """把这一圈上的线段首尾接成闭合的环（正常是一个环；不管线段的方向），算围出的面积（平方米）：最大的环减去落在它里面的别的环。
    接不上（有开口）返回 (nan, 环数)。"""
    from shapely.geometry import Point, Polygon
    key = lambda p: (round(float(p[0]), 5), round(float(p[1]), 5))
    adj, where = defaultdict(list), {}
    for i, (a, b) in enumerate(seg):
        ka, kb = key(a), key(b)
        adj[ka].append((i, kb))
        adj[kb].append((i, ka))
        where.setdefault(ka, np.asarray(a, float))
        where.setdefault(kb, np.asarray(b, float))
    used, loops, open_loops = np.zeros(len(seg), bool), [], 0
    for s in range(len(seg)):
        if used[s]:
            continue
        used[s] = True
        start, cur = key(seg[s][0]), key(seg[s][1])
        pts, closed = [where[start]], False
        while True:
            pts.append(where[cur])
            if cur == start:
                closed = True
                break
            nxt = [(i, k) for i, k in adj[cur] if not used[i]]
            if not nxt:
                break
            used[nxt[0][0]] = True
            cur = nxt[0][1]
        if not closed:
            open_loops += 1
        elif len(pts) >= 4:
            loops.append(np.array(pts[:-1]))
    if not loops:
        return np.nan, open_loops
    areas = [poly_area(P) for P in loops]
    outer = Polygon(loops[int(np.argmax(areas))])
    inside = [a for P, a in zip(loops, areas) if a < max(areas) and outer.contains(Point(P[0]))]
    return float(max(areas) - sum(inside)), len(loops) + open_loops


def poly_area(P):
    P = np.asarray(P, float)
    return float(abs((P[:, 0] * np.roll(P[:, 1], -1) - np.roll(P[:, 0], -1) * P[:, 1]).sum() / 2))


def exact_half(hull, x, n_arc=120):
    """x 处 y 为正一侧半剖面的真值折线（船体坐标 (y, z)）：折点（平底边线、圆弧终点、折角、甲板边线）都在，圆弧上每 0.75 度一个点。
    不按围长等分取点：那样取到的点不在折点上，连起来会把折角切掉一截（尖的折角能切掉一两厘米），真值自己就不真了。"""
    P, _, (zk, zd, yd, yb, rc, hk) = hull._pieces(x, n_arc)
    if len(P) < 2:
        return np.array([[0.0, zk]])
    return np.column_stack([P[:, 0], zk + P[:, 1]])


def truth_section(hull, x, n=400):
    """x 处整个横剖面的真值折线（船体坐标 (y, z)）：中线的船底点 → y 为正一侧 → 甲板边线 → 带梁拱的甲板 → y 为负一侧的甲板边线 → y 为负一侧 → 回到船底；首尾不重复。"""
    half = exact_half(hull, x)
    if len(half) < 2:
        return np.array([[0.0, half[0, 1]], [0.0, half[0, 1]]])
    yd = half[-1, 0]
    ys = np.linspace(yd, -yd, 81)[1:]                              # 最后一个点就是 y 为负一侧的甲板边线
    port = half[::-1].copy()
    port[:, 0] *= -1
    return np.vstack([half, np.column_stack([ys, [hull.deck_z(x, y) for y in ys]]), port[1:-1]])


def densify(P, step=0.02):
    """闭合折线按弧长加密到间隔不超过 step（首尾不重复）。"""
    Q = np.vstack([P, P[:1]])
    return np.vstack([np.linspace(a, b, max(2, int(math.hypot(*(b - a)) / step) + 2))[:-1] for a, b in zip(Q, Q[1:])])


def region(x, hull, drawn):
    f = hull.f
    if x > f.n * hull.dx + 1e-9:
        return "最后一站到首柱头"
    if x < -1e-9:
        return "0 号站以后（船尾）"
    if not drawn:
        return "没有画剖面"
    d = min(abs(x - s * hull.dx) for s in drawn) / hull.dx
    return "画了剖面的站上" if d < 0.02 else "离画了的剖面半站以内" if d < 0.5 else "离画了的剖面半站到一站" if d < 1.0 else "离画了的剖面一站以上"


def compare_sections(mesh, hull, drawn, step):
    f = hull.f
    x_lo, x_hi = float(mesh.vertices[:, 0].min()), float(mesh.vertices[:, 0].max())
    xs = set(np.arange(0.0, hull.x_tip, step).tolist()) | set((hull.x_tip - np.arange(0.0, hull.x_tip, step)).tolist())
    for s in f.stations:                                           # 每个站号两侧各两圈（站号处网格上正好有一圈顶点，不好切）
        for d in (0.013, 0.037, 0.12 * hull.dx, 0.5 * hull.dx):
            xs |= {s * hull.dx - d, s * hull.dx + d}
    xs |= {hull.x_tip - d for d in (0.3, 0.15, 0.08, 0.04, 0.02, 0.01)}
    xs = sorted({round(x, 9) for x in xs if -1e-9 <= x < hull.x_tip - 1e-4 and x_lo - 1e-6 <= x <= x_hi + 1e-6})   # 同一个位置从两条途径算出来会差最后一位，取整合并
    by = {k: dict(t=[], m=[], mt=[], mm=[]) for k in REGIONS}
    rows, missing, open_loops, multi, areas = [], 0, 0, 0, []
    a_ref = poly_area(truth_section(hull, f.n / 2 * hull.dx))
    for x in xs:
        k = region(x, hull, drawn)
        seg, T = cut(mesh, x), truth_section(hull, x)
        if seg is None:
            missing += 1
            rows.append(dict(x=round(x, 4), 区域=k, 模型有剖面=False))
            continue
        A, B, U = seg[:, 0], seg[:, 1], np.unique(seg.reshape(-1, 2), axis=0)
        D = densify(T)
        d_t = dist_points_segments(D, A, B)                        # 真值 → 模型
        d_m = dist_points_segments(U, D, np.roll(D, -1, axis=0))   # 模型 → 真值
        a_t, (a_m, n_loops) = poly_area(T), loops_area(seg)
        if not np.isfinite(a_m):
            open_loops += 1
        elif n_loops > 1:
            multi += 1
        if np.isfinite(a_m) and a_t >= 0.01 * a_ref:                 # 首柱头前那一圈圈细成缝的剖面（面积不到中站的百分之一）不算相对差：分母趋近零，比值没有意义
            areas.append((a_m - a_t) / a_t * 100)
        for key, v in (("t", d_t), ("m", d_m)):
            by[k][key] += [float(q) for q in v]
            by[k]["m" + key].append(float(v.max()))
        rows.append(dict(x=round(x, 4), 区域=k, 环数=n_loops, 真值到模型毫米=mm(d_t.max()), 模型到真值毫米=mm(d_m.max()), 面积真值平方米=round(a_t, 5),
                         面积模型平方米=None if not np.isfinite(a_m) else round(a_m, 5), 面积差百分比=rel(a_m, a_t)))
    every = [r for r in rows if "真值到模型毫米" in r]
    per_loop = np.array([max(r["真值到模型毫米"], r["模型到真值毫米"]) for r in every])
    worst = max(every, key=lambda r: max(r["真值到模型毫米"], r["模型到真值毫米"]))
    return dict(圈数=len(rows), 没有模型剖面的圈=missing, 接不上的圈=open_loops, 不止一个环的圈=multi, 每圈最大误差=stats(per_loop / 1000.0), 最差的圈=worst,
                面积差百分比=dict(最大绝对值=round(float(np.abs(areas).max()), 4) if areas else None, 平均=round(float(np.mean(areas)), 4) if areas else None),
                分区={k: dict(圈数=len(v["mt"]), 真值到模型=stats(v["t"]), 模型到真值=stats(v["m"]),
                              每圈最大误差=stats(np.maximum(v["mt"], v["mm"]))) for k, v in by.items() if v["mt"]},
                逐圈=rows)


def half_breadths(mesh, hull):
    """各站号、各条水线高度上的半宽对真值（毫米）。站号两侧 1.3 厘米各切一圈，按位置线性插回站号；0 号站只能切内侧两圈，外推回去。"""
    f = hull.f
    rows = []
    for s in f.stations:
        x = s * hull.dx
        a, b = cut(mesh, x - 0.013), cut(mesh, x + 0.013)
        back = False
        if a is None:
            a, b, back = cut(mesh, x + 0.013), cut(mesh, x + 0.037), True
        if a is None or b is None:
            continue
        for z in f.wls:
            y = hull.y_of(x, z)
            if not np.isfinite(y):
                continue
            ya, yb = half_breadth(a, z), half_breadth(b, z)
            ym = ya - (yb - ya) * (0.013 / 0.024) if back else (ya + yb) / 2
            if np.isfinite(ym):
                rows.append(dict(站号=s, 水线=z, 真值米=round(float(y), 5), 模型米=round(float(ym), 5), 差毫米=mm(ym - y)))
    d = np.array([r["差毫米"] for r in rows]) if rows else np.array([])
    return dict(格数=len(rows), 差毫米=dict(最大绝对值=round(float(np.abs(d).max()), 3) if len(d) else None, 平均绝对值=round(float(np.abs(d).mean()), 3) if len(d) else None,
                                           不到5毫米=int((np.abs(d) < 5).sum()), 不到20毫米=int((np.abs(d) < 20).sum())), 逐格=rows)


def volume_below(mesh, h):
    """网格在高度 h 以下的那一部分的体积（立方米）：把每个三角形按平面 z=h 裁开，对原点取在这个平面上的四面体求有向体积和。不依赖别的剖分库。"""
    T = mesh.vertices[mesh.faces] - np.array([0.0, 0.0, h])
    ins = T[:, :, 2] <= 0.0
    n = ins.sum(1)

    def tet(P):
        return np.einsum("ij,ij->i", P[:, 0], np.cross(P[:, 1], P[:, 2])) / 6.0

    def on(A, B):                                                 # 线段 A→B 与平面的交点
        return A + ((0.0 - A[:, 2]) / (B[:, 2] - A[:, 2]))[:, None] * (B - A)

    v = float(tet(T[n == 3]).sum()) if (n == 3).any() else 0.0
    one = np.flatnonzero(n == 1)
    if len(one):                                                  # 一个顶点在平面以下：剩下一个小三角形
        k = np.argmax(ins[one], axis=1)
        A, B, C = T[one, k], T[one, (k + 1) % 3], T[one, (k + 2) % 3]
        v += float(tet(np.stack([A, on(A, B), on(A, C)], 1)).sum())
    two = np.flatnonzero(n == 2)
    if len(two):                                                  # 两个顶点在平面以下：剩下一个梯形，切成两个三角形
        k = np.argmin(ins[two], axis=1)
        A, B, C = T[two, (k + 1) % 3], T[two, (k + 2) % 3], T[two, k]
        P, Q = on(A, C), on(B, C)
        v += float(tet(np.stack([A, B, Q], 1)).sum() + tet(np.stack([A, Q, P], 1)).sum())
    return v


def long_curves(hull, layout=None, style=None):
    """真值上沿船长的几条线。给了 layout（半宽水线图的中线位置）就给视图平面上的 (a, b) 点（量图的误差用），否则给船体坐标 (x, y, z)。
    量图的误差时水线、平底边线、纵剖线只取图上画了的那些段（发生器可能不画平行中体那一段）。"""
    f = hull.f
    xs = np.linspace(0.0, hull.x_tip, 600)
    par = [hull.params(x) for x in xs]
    zk, zd, yd, yb = (np.array([p[i] for p in par]) for i in range(4))
    out = []
    on = (zk <= 1e-9) & (yb > 1e-9)
    if layout is None:
        out += [("船底线", np.column_stack([xs, np.zeros(len(xs)), zk])),
                ("甲板边线", np.vstack([np.column_stack([xs, yd, zd]), np.column_stack([xs, -yd, zd])])),
                ("平底边线", np.column_stack([xs[on], yb[on], zk[on]]))]
    else:
        yc = layout["plan_centerline_y"]
        out += [("船底线", np.column_stack([xs, zk])), ("甲板边线高度", np.column_stack([xs, zd])), ("甲板边线半宽", np.column_stack([xs, yc - yd]))]

        def drawn_xs(fn):
            pieces = _pieces_of(hull, fn, style) if style else []
            return np.concatenate([np.linspace(a + 0.01, b - 0.01, max(2, int((b - a) / 0.1))) for a, b in pieces]) if pieces else np.array([])
        xb = drawn_xs(lambda x: hull.params(x)[3] if hull.params(x)[0] <= 1e-9 else np.nan)
        out.append(("平底边线", np.column_stack([xb, yc - np.array([hull.params(x)[3] for x in xb])])))
    for z in f.wls:
        if layout is None:
            y = np.array([hull.y_of(x, z) for x in xs])
            ok = np.isfinite(y)
            if ok.any():
                out.append((f"水线 {z:g}", np.vstack([np.column_stack([xs[ok], y[ok], np.full(int(ok.sum()), z)]), np.column_stack([xs[ok], -y[ok], np.full(int(ok.sum()), z)])])))
        else:
            xz = drawn_xs(lambda x, z=z: hull.y_of(x, z))
            if len(xz):
                out.append((f"水线 {z:g}", np.column_stack([xz, layout["plan_centerline_y"] - np.array([hull.y_of(x, z) for x in xz])])))
    for b in f.buttocks:
        if layout is None:
            zz = np.array([hull.z_of(x, b) for x in xs])
            ok = np.isfinite(zz)
            if ok.any():
                out.append((f"纵剖线 {b:g}", np.vstack([np.column_stack([xs[ok], np.full(int(ok.sum()), b), zz[ok]]), np.column_stack([xs[ok], np.full(int(ok.sum()), -b), zz[ok]])])))
        else:
            xz = drawn_xs(lambda x, b=b: hull.z_of(x, b))
            if len(xz):
                out.append((f"纵剖线 {b:g}", np.column_stack([xz, np.array([hull.z_of(x, b) for x in xz])])))
    if f.knuckle_from is not None:
        kx = xs[xs > f.knuckle_from * hull.dx]
        kz = np.array([hull.knuckle_z(x) for x in kx])
        ky = np.array([hull.params(x)[2] for x in kx])
        out.append(("折角线", np.column_stack([kx, ky, kz]) if layout is None else np.column_stack([kx, kz])))
    return out


def surface_points(hull, drawn):
    """真值曲面上的点（船体坐标，米），按组。"""
    pts = dict(long_curves(hull))
    deck = []
    for x in np.linspace(0.0, hull.x_tip, 120):
        yd = hull.params(x)[2]
        ys = np.linspace(-yd, yd, 61)
        deck.append(np.column_stack([np.full(len(ys), x), ys, [hull.deck_z(x, y) for y in ys]]))
    pts["甲板面"] = np.vstack(deck)
    T = truth_section(hull, 0.0)
    pts["船尾端面"] = np.column_stack([np.zeros(len(T)), T])
    sec = []
    for s in drawn:
        T = truth_section(hull, s * hull.dx)
        sec.append(np.column_stack([np.full(len(T), s * hull.dx), T]))
    if sec:
        pts["画的剖面"] = np.vstack(sec)
    return pts


def drawing_tree(dxf, st):
    """图上所有曲线（折线化）换回视图平面上的 (a, b) 米坐标：各点的 KD 树、每个点属于哪条曲线、各条曲线的线段。"""
    import ezdxf
    from ezdxf.path import make_path
    a = math.radians(st["rot"])
    doc = ezdxf.readfile(dxf)
    pts, owner, segs = [], [], []
    for e in doc.modelspace():
        if e.dxftype() not in CURVE_TYPES:
            continue
        try:
            q = np.array([(p.x, p.y) for p in make_path(e).flattening(0.0002 * st["units_per_m"])])
        except Exception:                                         # 画不出路径的图元不算曲线
            continue
        if len(q) < 2:
            continue
        q = (q - np.array(st["shift"])) / st["units_per_m"]
        ab = np.column_stack([q[:, 0] * math.cos(a) + q[:, 1] * math.sin(a), -q[:, 0] * math.sin(a) + q[:, 1] * math.cos(a)])
        if st["mirror"]:
            ab[:, 0] *= -1
        k = len(segs)
        segs.append((ab[:-1], ab[1:]))
        step = np.linalg.norm(np.diff(ab, axis=0), axis=1)
        dense = np.vstack([p0 + (p1 - p0) * t for p0, p1, L in zip(ab[:-1], ab[1:], step) for t in np.linspace(0.0, 1.0, max(1, int(L / 0.02)) + 1)[:-1]] + [ab[-1:]])
        owner += [k] * len(dense)                                   # 直线段上折线化的顶点隔得很远，按 2 厘米加密，找最近的线才找得到它
        pts.append(dense)
    return cKDTree(np.vstack(pts)), np.array(owner), segs


def drawing_floor(tree, g, drawn_m=0.05):
    """真值曲线上的点到图上最近的线的距离（米）。离最近的线超过 drawn_m 的点算“图上没有画这一段”，不进统计（水线、平底边线常常只画首尾两段）。"""
    kd, owner, segs = tree
    _, idx = kd.query(g, k=6)
    out = np.empty(len(g))
    for i, ids in enumerate(idx):
        out[i] = min(float(dist_points_segments(g[i:i + 1], *segs[k])[0]) for k in sorted({int(owner[j]) for j in ids}))
    return out, out <= drawn_m


def floor_groups(hull, drawn, layout, style=None):
    """真值曲线在各视图平面上的 (a, b) 点（米）。横剖线图里船尾的站画在左半（镜像），船首的站画在右半。"""
    f = hull.f
    g = dict(long_curves(hull, layout, style))
    body = []
    for s in drawn:
        sg = -1 if s <= f.n / 2 else 1
        H = exact_half(hull, s * hull.dx)
        body.append(np.column_stack([layout["body_centerline_x"] + sg * H[:, 0], H[:, 1]]))
    if body:
        g["横剖面"] = np.vstack(body)
    return g


def score(run, truth_path, dxf=None, step=0.2):
    T = json.loads(Path(truth_path).read_text(encoding="utf-8"))
    hull = Hull(Form(**T["form"]))
    run = Path(run)
    rec = json.loads((run / "receipt.json").read_text(encoding="utf-8")) if (run / "receipt.json").is_file() else {}
    out = dict(schema=SCHEMA, run=run.name, truth=Path(truth_path).name, style={k: T["style"].get(k) for k in ("units_per_m", "rot", "mirror", "curve", "fit_points", "noise_mm", "bigfont_escape")},
               receipt=dict(status=rec.get("status"), weak=rec.get("weak"), assumptions=len(rec.get("assumptions", []))))
    glb = run / "hull.glb"
    if not glb.is_file():
        out["error"] = "运行目录里没有 hull.glb（流程没有给出通过封闭核验的网格）"
        return out
    mesh = load_mesh(glb)
    tr, layout = T["truth"], T["layout"]
    drawn = [float(s) for s in layout["drawn_stations"]]
    qa = quality(mesh)
    out["网格"] = dict(顶点=int(len(mesh.vertices)), 三角形=int(len(mesh.faces)), closed_verified=bool(qa["closed_verified"]), self_intersection_pairs=qa["self_intersection_pairs"],
                    vertex_manifold=bool(qa["vertex_manifold"]), components=int(qa["components"]), 退化三角形=int((~mesh.nondegenerate_faces(height=1e-9)).sum()),
                    最小角度度=None if not np.isfinite(qa["min_angle_deg"]) else round(float(qa["min_angle_deg"]), 4), verification_status=qa["verification_status"],
                    verification_error=qa["verification_error"])
    lo, hi = mesh.bounds
    x_mid = hull.f.n / 2 * hull.dx
    mid = cut(mesh, x_mid)
    zd_mid = hull.deck_z(x_mid, 0.0)                               # 中站甲板在中线处的高度（含梁拱）
    z_mid = float(mid[:, :, 1].max()) if mid is not None else np.nan
    out["主尺度"] = dict(
        总长=dict(模型米=round(float(hi[0] - lo[0]), 4), 真值米=round(tr["length_overall"], 4), 差毫米=mm(hi[0] - lo[0] - tr["length_overall"])),
        最前端=dict(模型米=round(float(hi[0]), 4), 真值米=round(tr["x_tip"], 4), 差毫米=mm(hi[0] - tr["x_tip"])),
        船尾端=dict(模型米=round(float(lo[0]), 4), 真值米=0.0, 差毫米=mm(lo[0])),
        型宽=dict(模型米=round(float(hi[1] - lo[1]), 4), 真值米=tr["breadth"], 差毫米=mm(hi[1] - lo[1] - tr["breadth"])),
        最大高度=dict(模型米=round(float(hi[2]), 4), 真值米=round(tr["height_m"], 4), 差毫米=mm(hi[2] - tr["height_m"])),
        中站甲板中线高度=dict(模型米=round(z_mid, 4) if np.isfinite(z_mid) else None, 真值米=round(zd_mid, 4), 差毫米=mm(z_mid - zd_mid)))
    out["剖面"] = compare_sections(mesh, hull, drawn, step)
    out["半宽"] = half_breadths(mesh, hull)
    vol = {}
    for g, d in tr["drafts"].items():
        v = volume_below(mesh, d["draft_m"])
        vol[f"{g}级 吃水 {d['draft_m']:g} 米以下"] = dict(模型立方米=round(v, 3), 真值立方米=round(d["volume_m3"], 3), 差百分比=rel(v, d["volume_m3"]))
    env = float(mesh.volume)
    vol["整个封闭体积（含梁拱）"] = dict(模型立方米=round(env, 3), 真值立方米=round(tr["envelope_m3"], 3), 差百分比=rel(env, tr["envelope_m3"]))
    out["排水体积"] = vol
    groups = surface_points(hull, drawn)
    surf = {}
    for name, P in groups.items():
        surf[name] = stats(trimesh.proximity.closest_point(mesh, P)[1])
    out["曲面"] = dict(点数=int(sum(len(P) for P in groups.values())), 全部=stats(np.concatenate([trimesh.proximity.closest_point(mesh, P)[1] for P in groups.values()])), 分组=surf)
    if dxf:
        tree = drawing_tree(dxf, T["style"])
        fl = {name: drawing_floor(tree, v) for name, v in floor_groups(hull, drawn, layout, T["style"]).items()}
        d_all = np.concatenate([d[m] for d, m in fl.values()])
        out["图的误差"] = dict(点数=int(sum(len(d) for d, _ in fl.values())), 没画的点=int(sum(int((~m).sum()) for _, m in fl.values())), 全部=stats(d_all),
                         分组={name: dict(stats(d[m]), 没画的点=int((~m).sum())) for name, (d, m) in fl.items()})
    return out


def report(s):
    L = []
    if "error" in s:
        return f"没有网格可评：{s['error']}（回执 status={s['receipt']['status']}，weak={s['receipt']['weak']}）"
    g = s["网格"]
    L.append(f"网格：{'封闭、顶点流形、无自交' if g['closed_verified'] else '没有通过封闭核验'}；自交 {g['self_intersection_pairs']} 对；顶点 {g['顶点']}，三角形 {g['三角形']}，退化 {g['退化三角形']}；最小角 {g['最小角度度']}°")
    for k, v in s["主尺度"].items():
        L.append(f"{k}：模型 {v['模型米']}，真值 {v['真值米']}，差 {v['差毫米']} 毫米")
    c = s["剖面"]
    L.append(f"剖面：{c['圈数']} 圈（没有模型剖面的 {c['没有模型剖面的圈']}，接不上的 {c['接不上的圈']}，不止一个环的 {c['不止一个环的圈']}）；每圈最大误差 最大 {c['每圈最大误差']['最大毫米']}、平均 {c['每圈最大误差']['平均毫米']}、95% 以内 "
             f"{c['每圈最大误差']['百分之九十五以内毫米']} 毫米；最差的一圈 x={c['最差的圈']['x']}（{c['最差的圈']['区域']}）；面积差最大 {c['面积差百分比']['最大绝对值']}%")
    for k in REGIONS:
        if k in c["分区"]:
            v = c["分区"][k]
            L.append(f"  {k}：{v['圈数']} 圈，每圈最大误差 最大 {v['每圈最大误差']['最大毫米']}、平均 {v['每圈最大误差']['平均毫米']} 毫米")
    h = s["半宽"]["差毫米"]
    L.append(f"半宽（各站号、各水线）：{s['半宽']['格数']} 格，最大 {h['最大绝对值']}、平均 {h['平均绝对值']} 毫米，5 毫米内 {h['不到5毫米']}，20 毫米内 {h['不到20毫米']}")
    for k, v in s["排水体积"].items():
        L.append(f"体积 {k}：模型 {v['模型立方米']}，真值 {v['真值立方米']}，差 {v['差百分比']}%")
    c = s["曲面"]
    L.append(f"曲面（真值上的点到模型）：{c['点数']} 点，最大 {c['全部']['最大毫米']}、平均 {c['全部']['平均毫米']}、95% 以内 {c['全部']['百分之九十五以内毫米']} 毫米")
    for k, v in c["分组"].items():
        L.append(f"  {k}：最大 {v['最大毫米']}，平均 {v['平均毫米']} 毫米")
    if "图的误差" in s:
        c = s["图的误差"]
        L.append(f"图的误差（真值上的点到图上最近的线；只统计图上画了的点，没画的 {c['没画的点']} 点不计）：最大 {c['全部']['最大毫米']}，平均 {c['全部']['平均毫米']} 毫米")
        for k, v in c["分组"].items():
            L.append(f"  {k}：最大 {v['最大毫米']}，平均 {v['平均毫米']} 毫米")
    return "\n".join(L)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run", type=Path)
    p.add_argument("truth", type=Path)
    p.add_argument("--dxf", type=Path, default=None)
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--step", type=float, default=0.2, help="沿船长每隔多少米切一圈")
    a = p.parse_args()
    s = score(a.run, a.truth, a.dxf, a.step)
    if a.out:
        a.out.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    print(report(s))
    return 1 if "error" in s else 0


if __name__ == "__main__":
    sys.exit(main())
