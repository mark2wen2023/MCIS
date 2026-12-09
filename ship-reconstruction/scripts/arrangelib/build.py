"""布置表里的构件怎么搭成网格（船体坐标系，米）。每种构件只回答“长什么样”，来源、假设、被否定文字拦住这些都不在这里。
搭出来的都是闭合的实体：甲板板随船壳顶面、外边贴着甲板边缘线、开舱口；平板（平台、内底板）外边贴那一高度的船壳；
舱壁是船壳在那一处的剖面去掉不要的部分，沿法向有厚度；加强筋是剖面上贴着船壳往里一定宽度的一圈；舱口围板是圆角矩形的一圈墙；
上层建筑是按水平外轮廓拉伸的棱柱；舱室只算体积、不出网格。构件之间不做布尔合并，各自是一个实体。"""
import numpy as np
import trimesh
from shapely.geometry import LinearRing, Polygon, box

DIGITS = 7                                               # 板的顶点按 1e-7 米取整以后认作同一个点
SIMPLIFY = 2e-5                                          # 米：轮廓里离前后两点连线不到这个距离的点去掉（0.02 毫米）
ON_EDGE = 2e-6                                           # 米：别的点离一个耳朵的边不到这个距离，这个耳朵就不切
FLAT = 1e-3                                              # 米：三角化卡住时，先去掉高度不到这个数的那个最扁的点（1 毫米以内，几何上看不出）


def _area2(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _signed_area(ring):
    p = np.asarray(ring, float)
    return 0.5 * float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1]))


def _polygons(geom):
    """shapely 的几何对象里的各个面（多面、集合都摊开），空的去掉。"""
    if geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    if geom.geom_type in ("MultiPolygon", "GeometryCollection"):
        return [p for g in geom.geoms for p in _polygons(g)]
    return []


def _ccw(ring):
    """去掉挨着的重复点和收尾重复的点，排成逆时针。"""
    p = np.asarray(ring, float)
    p = p[np.concatenate([[True], np.linalg.norm(np.diff(p, axis=0), axis=1) > 1e-9])]
    if len(p) > 1 and np.linalg.norm(p[0] - p[-1]) < 1e-9:
        p = p[:-1]
    if len(p) >= 3 and _signed_area(p) < 0:
        p = p[::-1]
    return [tuple(q) for q in p]


def _key(p):
    return (round(float(p[0]), DIGITS), round(float(p[1]), DIGITS))


def _keys(ring):
    """一圈点 → 去重、逆时针、取整后的键。"""
    ks = [_key(p) for p in _ccw(ring)]
    return [k for i, k in enumerate(ks) if i == 0 or k != ks[i - 1]]


def triangulate(ring, tol=ON_EDGE):
    """简单多边形（不带孔）的耳切三角化：ring 是逆时针的一圈 (x, y)，返回三角形下标（每个点都用到）；做不出来返回 None。
    别的点落在一个耳朵里、或者压在它的边上（离边不到 tol 米），这个耳朵就不能切——不然剩下的点连不上，网格围不拢。"""
    pts = np.asarray(ring, float)
    n = len(pts)
    if n < 3:
        return None
    idx, tris = list(range(n)), []
    while len(idx) > 3:
        ear = None
        for k in range(len(idx)):
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            a, b, c = pts[i0], pts[i1], pts[i2]
            if _area2(a, b, c) <= 1e-14:                 # 凹点，或三点共线
                continue
            rest = pts[[j for j in idx if j not in (i0, i1, i2)]]
            if len(rest):
                e = np.column_stack([(b[0] - a[0]) * (rest[:, 1] - a[1]) - (b[1] - a[1]) * (rest[:, 0] - a[0]),
                                     (c[0] - b[0]) * (rest[:, 1] - b[1]) - (c[1] - b[1]) * (rest[:, 0] - b[0]),
                                     (a[0] - c[0]) * (rest[:, 1] - c[1]) - (a[1] - c[1]) * (rest[:, 0] - c[0])])
                lengths = np.array([np.hypot(*(b - a)), np.hypot(*(c - b)), np.hypot(*(a - c))])
                if bool((e >= -tol * lengths).all(axis=1).any()):
                    continue                             # 别的点落在这个耳朵里，或者压在它的边上
            ear = k
            break
        if ear is None:
            return None
        tris.append((idx[ear - 1], idx[ear], idx[(ear + 1) % len(idx)]))
        idx.pop(ear)
    if _area2(pts[idx[0]], pts[idx[1]], pts[idx[2]]) <= 1e-14:                 # 最后剩的是一条线：整个多边形是扁的
        return None
    tris.append(tuple(idx))
    return tris


def simplify(ring, tol=SIMPLIFY):
    """去掉落在直线段中间的点（离前后两点连的线不到 tol 米）：舱壁剖面、船壳上切出来的轮廓带着许多这样的点。"""
    r = LinearRing(ring).simplify(tol)
    pts = _ccw(list(r.coords))
    return pts if len(pts) >= 3 else _ccw(ring)


def _solid(v, f):
    """把顶点和面收成一个朝向一致的闭合网格；不闭合、绕向不一致、不是一整块或者体积不是正的，返回 None。"""
    m = trimesh.Trimesh(np.asarray(v, float), np.asarray(f, int), process=True)
    keep = (m.faces[:, 0] != m.faces[:, 1]) & (m.faces[:, 1] != m.faces[:, 2]) & (m.faces[:, 2] != m.faces[:, 0])
    if not keep.all():
        m.update_faces(keep)
        m.remove_unreferenced_vertices()
    if len(m.faces) and m.volume < 0:
        m.invert()
    return m if len(m.faces) and m.volume > 0 and m.is_watertight and m.is_winding_consistent and m.body_count == 1 else None


def _flattest(ring, limit=FLAT):
    """最扁的那个点：它离前后两点连线的距离是全圈里最小的；这个距离超过 limit 就不认为有扁点（返回 None）。"""
    p = np.asarray(ring, float)
    a, b = p - np.roll(p, 1, axis=0), np.roll(p, -1, axis=0) - p
    height = np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) / np.maximum(np.hypot(b[:, 0], b[:, 1]), 1e-300)
    k = int(height.argmin())
    return k if height[k] <= limit else None


def _extrude(ring, lo, hi, to3d, clean=True):
    """把一圈点（逆时针）沿第三个方向从 lo 拉到 hi（lo、hi 可以是每个点各不相同的数）；to3d(点, 拉伸方向的值) 给出空间坐标。
    clean：先把轮廓里落在直线段中间的点去掉（lo、hi 按原来的点一个个给的时候不能去）。三角化卡住时去掉最扁的点再试。"""
    ring = simplify(ring) if clean else _ccw(ring)
    n = len(ring)
    lo, hi = np.broadcast_to(np.asarray(lo, float), (n,)), np.broadcast_to(np.asarray(hi, float), (n,))
    cap = triangulate(ring)
    while cap is None and n > 3:
        k = _flattest(ring)
        if k is None:
            return None
        ring = ring[:k] + ring[k + 1:]
        lo, hi, n = np.delete(lo, k), np.delete(hi, k), n - 1
        cap = triangulate(ring)
    if cap is None:
        return None
    v = [to3d(p, w) for p, w in zip(ring, lo)] + [to3d(p, w) for p, w in zip(ring, hi)]
    f = [(c, b, a) for a, b, c in cap] + [(a + n, b + n, c + n) for a, b, c in cap]
    f += [(i, (i + 1) % n, (i + 1) % n + n) for i in range(n)] + [(i, (i + 1) % n + n, i + n) for i in range(n)]
    return _solid(v, f)


def roundrect(xa, xb, ya, yb, r, steps=8):
    """圆角矩形（逆时针，(x, y)），四个圆角各取 steps 段，直边从圆角的切点连到下一个圆角的切点；
    半径比边的一半还大时收到边的一半（这时直边的长度是零，重合的切点只留一个）。"""
    xa, xb, ya, yb, r = float(xa), float(xb), float(ya), float(yb), float(r)
    if not (xb > xa and yb > ya):
        raise ValueError("圆角矩形的止要大于起")
    r = max(0.0, min(r, 0.5 * (xb - xa), 0.5 * (yb - ya)))
    if r < 1e-9:
        return [(xa, ya), (xb, ya), (xb, yb), (xa, yb)]
    out = []
    for cx, cy, t0 in ((xb - r, ya + r, -np.pi / 2), (xb - r, yb - r, 0.0), (xa + r, yb - r, np.pi / 2), (xa + r, ya + r, np.pi)):
        for t in np.linspace(t0, t0 + np.pi / 2, steps + 1):
            p = (cx + r * np.cos(t), cy + r * np.sin(t))
            if not out or np.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 1e-9:
                out.append(p)
    return out


def densify(ring, step=0.5):
    """长边中间插点，使每段不超过 step（底面要随甲板起伏时用）。"""
    out = []
    for a, b in zip(ring, ring[1:] + ring[:1]):
        n = max(1, int(np.ceil(np.hypot(b[0] - a[0], b[1] - a[1]) / step)))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n)]
    return out


def plate(hull, x0, x1, thickness, z=None, openings=(), inset=0.01, sink=0.001, dx=0.4, dy=0.2, edge_slope=0.8):
    """一块板，x0 到 x1，厚 thickness（向下）。z 不给是甲板：随船壳顶面起伏，外边贴甲板边缘线；z 给了是那一高度的平板，外边贴船壳。
    都内缩 inset 米、上表面下沉 sink 米（不和贴着的面重合），开着若干矩形开口 [[x 起, x 止], [y 起, y 止]]。
    做法：按 x、y 网格切成小格，每格与外轮廓求交、去掉开口，各自三角化；只出现一次的边是边框，砌一圈侧壁。
    返回 (网格, 说明)；搭不出来返回 (None, 原因)。"""
    x0, x1, thickness = float(x0), float(x1), float(thickness)
    if not x1 > x0:
        return None, "x 范围是空的"
    if not thickness > 0:
        return None, "板厚要大于零"
    holes = []
    for o in openings:
        if not (isinstance(o, (list, tuple)) and len(o) == 2 and all(isinstance(q, (list, tuple)) and len(q) == 2 for q in o)):
            return None, "开口要写成 [[x 起, x 止], [y 起, y 止]]"
        h = box(float(o[0][0]), float(o[1][0]), float(o[0][1]), float(o[1][1]))
        if h.is_empty or not h.is_valid:
            return None, "开口要写成 [[x 起, x 止], [y 起, y 止]]，止大于起"
        holes.append(h)
    flat = None if z is None else float(z)
    tries = 0
    while True:
        xs = np.linspace(x0, x1, max(4, int(np.ceil((x1 - x0) / dx)) + 1))
        for h in holes:
            xs = np.union1d(xs, [min(max(h.bounds[0], x0), x1), min(max(h.bounds[2], x0), x1)])
        if flat is None:
            ye = hull.deck_edge(xs, slope=edge_slope)[0] - inset
        else:
            ye = hull.half_breadth(xs, flat - thickness / 2) - inset
        spacing = float(np.diff(xs).max())
        ok = np.isfinite(ye) & (ye > 0.0)
        if ok.sum() < 2:
            return None, "船壳到不了这里"
        if np.any(np.diff(xs[ok]) > 1.5 * spacing + 1e-9):
            return None, "船壳在中间断开，板没法连成一整块"
        xs, ye = xs[ok], ye[ok]

        def edge(x):
            return hull.deck_edge(np.array([x]), slope=edge_slope)[0][0] if flat is None else hull.half_breadth(x, flat - thickness / 2)

        def pull(x_out, x_in):                                         # x_out 问不到船壳、x_in 问得到：对分找出最靠外还问得到的位置
            for _ in range(12):
                mid = 0.5 * (x_out + x_in)
                y = edge(mid)
                x_out, x_in = (x_out, mid) if np.isfinite(y) and y > 0.0 else (mid, x_in)
            return x_in
        if xs[0] > x0 + 1e-9:                                          # 头一个站位正好压在船壳端点上，或者伸到了外面：不留一格宽的缺口
            x = pull(x0, xs[0])
            xs, ye = np.r_[x, xs], np.r_[edge(x), ye]
        if xs[-1] < x1 - 1e-9:
            x = pull(x1, xs[-1])
            xs, ye = np.r_[xs, x], np.r_[ye, edge(x)]
        outline = Polygon([(x, y) for x, y in zip(xs, ye)] + [(x, -y) for x, y in zip(xs[::-1], ye[::-1])])
        if not outline.is_valid:
            outline = outline.buffer(0)
            if outline.geom_type != "Polygon" or outline.is_empty:
                return None, "板的外轮廓不自洽"
        ys = np.unique(np.concatenate([np.arange(-ye.max(), ye.max(), dy), [ye.max()]]))     # 最后一段不到一个格距也要有，不然边上漏一条
        for h in holes:
            ys = np.union1d(ys, [h.bounds[1], h.bounds[3]])
        ys = ys[(ys >= -ye.max() - 1e-9) & (ys <= ye.max() + 1e-9)]
        pos, rings, lost, bad = {}, [], 0.0, 0
        for i in range(len(xs) - 1):
            for j in range(len(ys) - 1):
                c = Polygon([(xs[i], ys[j]), (xs[i + 1], ys[j]), (xs[i + 1], ys[j + 1]), (xs[i], ys[j + 1])]).intersection(outline)
                for h in holes:
                    c = c.difference(h)
                for g in _polygons(c):
                    if g.area < 1e-9:
                        continue
                    if g.interiors:
                        lost += g.area
                        continue
                    ks = _keys(list(g.exterior.coords))
                    if len(ks) >= 3:
                        rings.append(ks)
                        for k in ks:
                            pos.setdefault(k, k)
        if not rings:
            return None, "板在船壳里没有可画的范围"
        if flat is None:
            zs = hull.top_z([k[0] for k in pos], [k[1] for k in pos])
            if not np.isfinite(zs).all():
                tries += 1
                if tries < 4 and inset > 0.0:
                    inset *= 2.0
                    continue
                return None, "板的外轮廓有点落到船壳顶面以外（甲板边缘在这里弯得很厉害）"
            top = dict(zip(pos, (float(v) for v in zs)))
        else:
            top = dict.fromkeys(pos, flat)
        break
    V, index, F, edges = [], {}, [], {}

    def vid(k, lower):
        if (k, lower) not in index:
            index[(k, lower)] = len(V)
            V.append((k[0], k[1], top[k] - sink - (thickness if lower else 0.0)))
        return index[(k, lower)]

    for ks in rings:
        cap = triangulate(ks)
        if cap is None:
            bad += 1
            continue
        F += [(vid(ks[a], False), vid(ks[b], False), vid(ks[c], False)) for a, b, c in cap]
        F += [(vid(ks[c], True), vid(ks[b], True), vid(ks[a], True)) for a, b, c in cap]
        for a, b in zip(ks, ks[1:] + ks[:1]):
            edges.setdefault(tuple(sorted((a, b))), []).append((a, b))
    for lst in edges.values():
        if len(lst) == 1:                                  # 边框：顺着这块板的外圈方向砌侧壁（外法线朝外）
            a, b = lst[0]
            F += [(vid(a, False), vid(a, True), vid(b, True)), (vid(a, False), vid(b, True), vid(b, False))]
    m = _solid(V, F)
    if m is None:
        return None, "板围不拢（外轮廓在这里有断口或自相交）"
    note = (f"{'随船壳顶面，外边贴甲板边缘线' if flat is None else f'高 {flat:g} 米的平板，外边贴船壳'}；x {xs[0]:g}–{xs[-1]:g}，{len(xs)} 个站位，内缩 {inset:g} 米；"
            f"{len(holes)} 个矩形开口；x 网格最大 {np.diff(xs).max():.2f} 米、y 网格 {dy:g} 米")
    if flat is None:
        note += f"；甲板边缘按“顶面往外每米下降不到 {edge_slope:g} 米”认，比这还平的外飘会被当成甲板"
    if xs[0] > x0 + 1e-9 or xs[-1] < x1 - 1e-9:
        note += f"；船壳在这里只到 x {xs[0]:g}–{xs[-1]:g}"
    if tries:
        note += f"；内缩加大到 {inset:g} 米外轮廓才落进顶面"
    if lost or bad:
        note += f"；有 {lost:.3f} 平方米带孔的小块、{bad} 块三角化不了的小块没画"
    return m, note


def bulkhead(hull, axis, pos, thickness, z=None, span=None):
    """舱壁：axis=0 是 x=pos 处的横舱壁，axis=1 是 y=pos 处的纵舱壁。船壳在那一处的剖面，只留 z [起, 止]（止不给就是到甲板）、
    横向范围 span（不给就是整个宽度／长度；哪一头不给就到船壳）里的部分，沿法向厚 thickness。返回 (网格, 说明) 或 (None, 原因)。"""
    pos, thickness = float(pos), float(thickness)
    if not thickness > 0:
        return None, "舱壁厚度要大于零"
    z = list(z or [0.0, None])
    edge = ((float(hull.lo[1]), float(hull.hi[1])) if axis == 0 else (float(hull.lo[0]), float(hull.hi[0])))
    lo_u, hi_u = edge if span is None else (edge[0] if span[0] is None else float(span[0]), edge[1] if span[1] is None else float(span[1]))
    window = box(lo_u, float(z[0]), hi_u, float(hull.hi[2] + 1.0) if z[1] is None else float(z[1]))
    if window.is_empty:
        return None, "舱壁的高度或横向范围是空的"
    to3d = (lambda q, w: (w, q[0], q[1])) if axis == 0 else (lambda q, w: (q[0], w, q[1]))
    parts = []
    for p in hull._section(axis, pos):
        for g in _polygons(p.intersection(window)):
            if g.area > 1e-9 and not g.interiors:
                m = _extrude(_ccw(list(g.exterior.coords)), pos - thickness / 2, pos + thickness / 2, to3d)
                if m is not None:
                    parts.append(m)
    if not parts:
        return None, "这一处没有可画的舱壁"
    m = parts[0] if len(parts) == 1 else trimesh.util.concatenate(parts)
    where = f"x={pos:g}" if axis == 0 else f"y={pos:g}"
    note = (f"船壳在 {where} 的剖面，z {float(z[0]):g}" + (" 到甲板" if z[1] is None else f"–{float(z[1]):g}")
            + ("" if span is None else f"，{'y' if axis == 0 else 'x'} {'' if span[0] is None else f'{lo_u:g}'}–{'' if span[1] is None else f'{hi_u:g}'}")
            + f"，厚 {thickness:g}；{len(parts)} 块")
    return m, note


def stiffener(hull, axis, pos, breadth, thickness, u=None, v=None):
    """贴着船壳的一道加强筋（肋骨、纵骨、舷侧纵桁）：船壳在 axis=pos 处的剖面里，从船壳往里宽 breadth 的一圈，只留 u、v 范围里的部分
    （不给就是整个剖面），沿法向厚 thickness。剖面的两个坐标：axis=0（x=pos 的横剖面）是 (y, z)，axis=1（y=pos 的纵剖面）是 (x, z)，
    axis=2（z=pos 的水平剖面）是 (x, y)。返回 (网格, 说明) 或 (None, 原因)；围成一圈带着孔的那部分画不了。"""
    pos, breadth, thickness = float(pos), float(breadth), float(thickness)
    if not (breadth > 0.0 and thickness > 0.0):
        return None, "加强筋的面板宽度和厚度要大于零"
    lo = [float(v) for v in ((hull.lo[1], hull.lo[2]), (hull.lo[0], hull.lo[2]), (hull.lo[0], hull.lo[1]))[axis]]
    hi = [float(v) for v in ((hull.hi[1], hull.hi[2]), (hull.hi[0], hull.hi[2]), (hull.hi[0], hull.hi[1]))[axis]]
    if u is not None:
        lo[0], hi[0] = (lo[0] if u[0] is None else float(u[0])), (hi[0] if u[1] is None else float(u[1]))
    if v is not None:
        lo[1], hi[1] = (lo[1] if v[0] is None else float(v[0])), (hi[1] if v[1] is None else float(v[1]))
    window = box(lo[0], lo[1], hi[0], hi[1])
    if window.is_empty:
        return None, "加强筋的范围是空的"
    to3d = ((lambda q, w: (w, q[0], q[1])), (lambda q, w: (q[0], w, q[1])), (lambda q, w: (q[0], q[1], w)))[axis]
    parts, holes = [], 0.0
    for p in hull._section(axis, pos):
        for g in _polygons(p.difference(p.buffer(-breadth)).intersection(window)):
            if g.area < 1e-9:
                continue
            if g.interiors:
                holes += g.area
                continue
            m = _extrude(list(g.exterior.coords), pos - thickness / 2, pos + thickness / 2, to3d)
            if m is not None:
                parts.append(m)
    if not parts:
        return None, ("加强筋在这一圈上围成了带孔的环，画不了；给它一个范围，让它在某处断开" if holes else "这一处没有可画的加强筋")
    m = parts[0] if len(parts) == 1 else trimesh.util.concatenate(parts)
    where = ("x", "y", "z")[axis]
    note = (f"船壳在 {where}={pos:g} 的剖面上贴着船壳的一圈，面板宽 {breadth:g}，厚 {thickness:g}" + ("" if u is None else f"，{('y', 'x', 'x')[axis]} {lo[0]:g}–{hi[0]:g}")
            + ("" if v is None else f"，{('z', 'z', 'y')[axis]} {lo[1]:g}–{hi[1]:g}") + f"；{len(parts)} 块" + (f"；有 {holes:.3f} 平方米围成一圈带孔的部分没画" if holes else ""))
    return m, note


def matched_rings(outer, inner, step=0.5):
    """里外两圈逐段对应着插点，每段不超过 step 米，两圈的点数保持相等（底边要随甲板起伏时，长边的中段也要有底点）。"""
    out_o, out_i = [], []
    for k in range(len(outer)):
        a, b = outer[k], outer[(k + 1) % len(outer)]
        c, d = inner[k], inner[(k + 1) % len(inner)]
        n = max(1, int(np.ceil(np.hypot(b[0] - a[0], b[1] - a[1]) / step)))
        out_o += [(a[0] + (b[0] - a[0]) * j / n, a[1] + (b[1] - a[1]) * j / n) for j in range(n)]
        out_i += [(c[0] + (d[0] - c[0]) * j / n, c[1] + (d[1] - c[1]) * j / n) for j in range(n)]
    return out_o, out_i


def coaming(outline, z0, z1, thickness, deck_z=None, steps=8, step=0.5):
    """一圈围板（舱口围板）：外轮廓 [x 起, x 止], [y 起, y 止], 圆角半径；从 z0 到 z1，板厚 thickness。
    z0 是数时两面都是平的；deck_z 给了（取 (x, y) 的函数）时底边随它起伏（里外两圈都插到每段不超过 step 米，
    所以甲板有脊弧时长边的中段也贴着甲板）。返回 (网格, 说明) 或 (None, 原因)。"""
    xa, xb, ya, yb, r = (float(v) for v in outline)
    thickness, z1 = float(thickness), float(z1)
    if not thickness > 0:
        return None, "围板的板厚要大于零"
    if deck_z is None and not z1 > float(z0):
        return None, "围板的顶要比底高"
    outer, inner = roundrect(xa, xb, ya, yb, r, steps), roundrect(xa + thickness, xb - thickness, ya + thickness, yb - thickness, r - thickness, steps)
    if len(inner) != len(outer):
        return None, "板厚比圆角还大"
    if deck_z is not None:
        outer, inner = matched_rings(outer, inner, step)
    n = len(outer)
    if deck_z is not None:
        pts = outer + inner
        lo = np.asarray(deck_z([p[0] for p in pts], [p[1] for p in pts]), float)
        if not np.isfinite(lo).all():
            return None, "外轮廓伸到船壳顶面以外"
        lo = lo - 0.001
    else:
        lo = np.full(2 * n, float(z0))
    hi = np.full(2 * n, z1)
    V = ([(p[0], p[1], lo[i]) for i, p in enumerate(outer)] + [(p[0], p[1], lo[n + i]) for i, p in enumerate(inner)]
         + [(p[0], p[1], hi[i]) for i, p in enumerate(outer)] + [(p[0], p[1], hi[n + i]) for i, p in enumerate(inner)])
    F = []
    for i in range(n):
        j = (i + 1) % n
        F += [(i, j, j + 2 * n), (i, j + 2 * n, i + 2 * n)]                                   # 外侧壁
        F += [(n + j, n + i, n + i + 2 * n), (n + j, n + i + 2 * n, n + j + 2 * n)]             # 内侧壁
        F += [(i + 2 * n, j + 2 * n, n + j + 2 * n), (i + 2 * n, n + j + 2 * n, n + i + 2 * n)]  # 顶面一圈
        F += [(j, i, n + i), (j, n + i, n + j)]                                                 # 底面一圈
    m = _solid(V, F)
    if m is None:
        return None, "围板围不拢"
    return m, (f"圆角矩形围板 x {xa:g}–{xb:g}、y {ya:g}–{yb:g}，圆角 {r:g}；" + (f"底边随甲板（每段不超过 {step:g} 米）" if deck_z is not None else f"z {float(z0):g} 到")
               + f" {z1:g}，板厚 {thickness:g}")


def prism(hull, ring, z0, z1, follow=False):
    """按水平外轮廓 ring [(x, y), …] 拉伸的实体（上层建筑、甲板室、围壁）：从 z0 到 z1。
    follow=True 时底边随船壳顶面起伏（底边加密到 0.5 米一段），z0 不用给。返回 (网格, 说明) 或 (None, 原因)。"""
    z1 = float(z1)
    ks = _keys(ring)
    if len(ks) < 3 or not LinearRing(ks).is_simple:
        return None, "外轮廓不足三个点，或者自相交"
    if follow:
        pts = densify(ks, 0.5)
        lo = np.asarray(hull.top_z([p[0] for p in pts], [p[1] for p in pts]), float)
        if not np.isfinite(lo).all():
            return None, "外轮廓伸到船壳顶面以外"
        lo = lo - 0.001
        if not z1 > float(lo.max()):
            return None, "顶比底低"
        return _extrude(pts, lo, z1, lambda p, w: (p[0], p[1], w), clean=False), f"外轮廓 {len(pts)} 个点（长边加密过），底边随船壳顶面（最高 {lo.max():g}），到 {z1:g}"
    z0 = float(z0)
    if not z1 > z0:
        return None, "顶比底低"
    m = _extrude(ks, z0, z1, lambda p, w: (p[0], p[1], w))
    return (m, f"外轮廓 {len(ks)} 个点，z {z0:g}–{z1:g}") if m is not None else (None, "外轮廓三角化不了")


def box_mesh(center, size):
    m = trimesh.creation.box(extents=[float(s) for s in size])
    m.apply_translation([float(c) for c in center])
    return m, "盒：中心 " + "、".join(f"{float(c):g}" for c in center) + "，尺寸 " + "×".join(f"{float(s):g}" for s in size)


def cylinder(a, b, radius, sections=24):
    m = trimesh.creation.cylinder(radius=float(radius), segment=[[float(v) for v in a], [float(v) for v in b]], sections=sections)
    return m, f"圆柱：轴 ({float(a[0]):g}, {float(a[1]):g}, {float(a[2]):g}) 到 ({float(b[0]):g}, {float(b[1]):g}, {float(b[2]):g})，半径 {float(radius):g}"


def compartment_volume(hull, x0, x1, z0, z1, y=None, n=41):
    """舱室（x0—x1、z0—z1、y 范围，船壳以内）的毛体积（立方米，不扣骨架和板）：各站横剖面与这个范围的交集面积沿船长积分（辛普森）。"""
    x0, x1, z0, z1 = float(x0), float(x1), float(z0), float(z1)
    if not (x1 > x0 and z1 > z0):
        raise ValueError("舱室的范围是空的")
    half = float(hull.hi[1]) + 1.0
    window = box(-half, z0, half, z1) if y is None else box(float(min(y)), z0, float(max(y)), z1)
    if window.is_empty:
        raise ValueError("舱室的 y 范围是空的")
    xs = np.linspace(x0, x1, n)
    area = np.array([sum(p.intersection(window).area for p in polys) for polys in hull.sections(xs)], float)
    h = xs[1] - xs[0]
    return float(h / 3 * (area[0] + area[-1] + 4 * area[1:-1:2].sum() + 2 * area[2:-1:2].sum())), (
        f"x {x0:g}–{x1:g}，z {z0:g}–{z1:g}" + ("" if y is None else f"，y {float(y[0]):g}–{float(y[1]):g}") + f"；{n} 个站积分；毛体积，不扣骨架和板")
