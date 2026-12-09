"""互核：布置表里号称来自图纸的构件，把它引用的图元按视图的坐标架换算到船体坐标，量它落不落在搭出来的构件上。
视图是布置表 views 里的一项（读图工具给的，或人工读定的）：
    {drawing, origin: [x, y], units_per_m, axes: "xz"（侧视图）| "xy"（俯视图）| "yz"（横剖面），flip?, frame? 或 x?, source?}
构件的 source 里写 view: 视图名，才互核。量法：构件的网格投到视图平面（三角面和它们的边），图元的取样点换算到同一个平面，
量点到投影的最短距离。线、曲线、尺寸标注量到的两点按落在容差以内的部分占多长算（只算落在构件范围里的一截）；文字只要求离构件不远
（容差放宽到四个字高）。
只做图纸坐标和船体坐标之间的换算，不带任何图纸常数。"""
import numpy as np
import ezdxf
import ezdxf.path
import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree

AXES = {"xz": (0, 2), "xy": (0, 1), "yz": (1, 2)}
CURVES = ("LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE")
MAX_POINTS = 60


def to_vessel(pts, view):
    """图纸上的点 [(x, y), …] → 船体坐标 [(x, y, z), …]（米）。侧视图给 x、z；俯视图给 x、y（左舷为正）；
    横剖面给 y、z，x 取这个剖面的位置（view["x"]）。"""
    p = np.asarray(pts, float).reshape(-1, 2)
    S, s = float(view["units_per_m"]), -1.0 if view.get("flip") else 1.0
    ox, oy = view["origin"]
    n = len(p)
    if view["axes"] == "xz":
        return np.c_[(p[:, 0] - ox) * s / S, np.zeros(n), (p[:, 1] - oy) / S]
    if view["axes"] == "xy":
        return np.c_[(p[:, 0] - ox) * s / S, (p[:, 1] - oy) * s / S, np.zeros(n)]
    return np.c_[np.full(n, float(view["x"])), (p[:, 0] - ox) * s / S, (p[:, 1] - oy) / S]


def _thin(pts):
    """取样点太多时按弧长均匀抽稀到 MAX_POINTS 个以内。"""
    if len(pts) <= MAX_POINTS:
        return pts
    seg = np.concatenate([[0.0], np.cumsum(np.sqrt(((pts[1:] - pts[:-1]) ** 2).sum(axis=1)))])
    at = np.linspace(0.0, seg[-1], MAX_POINTS)
    return np.c_[np.interp(at, seg, pts[:, 0]), np.interp(at, seg, pts[:, 1])]


def entity_points(doc, handle, units):
    """图上的一个实体 → (类别, 取样点（图纸坐标）, 字高)。类别：line（线、曲线）、points（尺寸标注量到的两个点）、text（文字、块的插入点）；
    量不了的实体返回 None。曲线按 1 厘米（乘上比例）的弦高拉平；units 是每米多少图纸单位。"""
    try:
        e = doc.entitydb.get(handle)
    except Exception:
        return None
    if e is None:
        return None
    t = e.dxftype()
    try:
        if t == "LINE":
            a, b = np.array(e.dxf.start)[:2], np.array(e.dxf.end)[:2]
            return "line", np.array([a, 0.5 * (a + b), b]), None
        if t in CURVES:
            pts = np.array([(p[0], p[1]) for p in ezdxf.path.make_path(e).flattening(0.01 * units)])
            if len(pts) > 2 and np.allclose(pts[0], pts[-1]):
                pts = pts[:-1]
            return "line", _thin(np.vstack([pts, pts[:1]])) if len(pts) > 1 else None, None
        if t == "DIMENSION":                                            # 尺寸标注：量的是哪两个点
            p2, p3 = e.dxf.get("defpoint2"), e.dxf.get("defpoint3")
            if p2 is not None and p3 is not None:
                return "points", np.array([[p2.x, p2.y], [p3.x, p3.y]]), None
            p = e.dxf.get("defpoint")
            return ("points", np.array([[p.x, p.y]]), None) if p is not None else None
        if t in ("TEXT", "ATTRIB", "ATTDEF"):
            p = e.ocs().to_wcs(e.dxf.insert)
            return "text", np.array([[p.x, p.y]]), float(e.dxf.height)
        if t == "MTEXT":
            p = e.ocs().to_wcs(e.dxf.insert)
            return "text", np.array([[p.x, p.y]]), float(e.dxf.char_height)
        if t == "INSERT":
            p = e.ocs().to_wcs(e.dxf.insert)
            return "text", np.array([[p.x, p.y]]), None
    except Exception:
        return None
    return None


def projected(mesh, axes):
    """构件的网格投到视图平面：三角面（还有面积的）和所有的边。返回 (查最近用的树, 几何的数组)。"""
    v = np.asarray(mesh.vertices, float)[:, AXES[axes]]
    f = np.asarray(mesh.faces, int)
    tris = v[f]
    u, w = tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    shapes = [Polygon(t) for t in tris[u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0] > 1e-12]]
    shapes += [LineString([v[i], v[j]]) for tri in f for i, j in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0]))]
    return _tree(shapes)


def _tree(shapes):
    geoms = np.array(shapes, dtype=object)                       # 一组对象，不是数值数组
    return STRtree(geoms), geoms


def _along(p, step=0.25):
    """折线上的点按船体坐标（米）每隔 step 再取一遍（最多 240 个），端点保留。"""
    if len(p) < 2:
        return p
    seg = np.concatenate([[0.0], np.cumsum(_lengths(p))])
    if seg[-1] <= step:
        return p
    at = np.linspace(0.0, seg[-1], min(240, int(np.ceil(seg[-1] / step)) + 1))
    return np.c_[np.interp(at, seg, p[:, 0]), np.interp(at, seg, p[:, 1])]


def rectangle(x0, x1, a0, a1):
    """没有网格的构件（舱室）在视图平面上的范围。线按范围的边框量（引用的线应当是它的一条边线）；文字落在范围里就算。
    返回 (查最近用的树, 几何的数组, 边框围的面)。"""
    box = Polygon([(x0, a0), (x1, a0), (x1, a1), (x0, a1)])
    return _tree([box.exterior]) + (box,)


def _bounds(geoms):
    b = shapely.bounds(geoms)
    return float(b[:, 0].min()), float(b[:, 1].min()), float(b[:, 2].max()), float(b[:, 3].max())


def _lengths(p):
    """折线每一小段的长度（船体坐标，米）。"""
    return np.sqrt(((p[1:] - p[:-1]) ** 2).sum(axis=1))


def _outline(x0, a0, x1, a1, step=0.25):
    """外接框的边线上的点（每隔 step 米一个，最多 480 个）。"""
    ring = Polygon([(x0, a0), (x1, a0), (x1, a1), (x0, a1)]).exterior
    at = np.linspace(0.0, ring.length, min(480, max(4, int(np.ceil(ring.length / step)))))
    return shapely.points(np.array([ring.interpolate(t).coords[0] for t in at]))


def _crossings(p, x0, a0, x1, a1):
    """折线落在矩形范围 [x0, x1] × [a0, a1] 里的那几截的端点（船体坐标，米）。板、杆这类很薄的构件，采样点常常一个都落不进它的范围。"""
    if len(p) < 2:
        return np.zeros((0, 2))
    inner = shapely.intersection(shapely.linestrings(p), shapely.box(x0, a0, x1, a1))
    pts = []
    for g in shapely.get_parts(inner):
        c = shapely.get_coordinates(g)
        if len(c) and g.geom_type == "LineString":
            pts += [c[0], c[-1]]
        elif len(c) and g.geom_type == "Point":
            pts.append(c[0])
    return np.array(pts, float) if pts else np.zeros((0, 2))


def check(doc, view, handles, shape, tol, overlap=0.6):
    """一个构件的互核。shape 是 projected 或 rectangle 的结果；tol 是线、尺寸标注离构件多远（米）算落在上面；
    overlap 是一条线落在构件范围里的那一截要有几成在容差以内。量法：图元换算到船体坐标，构件投到同一个平面；
    线只在构件的范围（外接框加容差）以内是有效的证据，范围以外伸出去的部分不算——甲板边线通长画，构件只是其中一段。
    尺寸标注量到的两个点都要落在构件上。舱室没有网格：线按范围的边框量，文字落在范围里就算。
    另报 outline_covered：构件的边线有几成离某个引用的线不远（只报告，不判）。
    返回 {status: ok | mismatch | not_checkable, entities: 逐个图元的结果, max_distance_m, outline_covered, failed}。"""
    tree, geoms, fill = shape[0], shape[1], shape[2] if len(shape) > 2 else None
    x0, a0, x1, a1 = _bounds(geoms)
    ring, rows, worst = _outline(x0, a0, x1, a1), [], None
    cover = np.full(len(ring), np.inf)
    for h in handles:
        got = entity_points(doc, h, float(view["units_per_m"]))
        if got is None:
            rows.append(dict(handle=h, checkable=False))
            continue
        kind, pts, height = got
        limit = max(tol, 4.0 * height / float(view["units_per_m"])) if kind == "text" and height else tol
        p2 = to_vessel(pts, view)[:, AXES[view["axes"]]]
        if kind == "line":
            p2 = _along(p2)
        pts_geom = shapely.points(p2)
        dist = shapely.distance(pts_geom, fill) if kind == "text" and fill is not None else shapely.distance(pts_geom, geoms[tree.nearest(pts_geom)])
        hit = dist <= limit + 1e-9                                     # 和下面“范围加容差”用的是同一个界，留一点浮点的余量
        length, in_range, far = 0.0, 1.0, float(dist.max())
        if kind == "line":
            inside = (p2[:, 0] >= x0 - limit) & (p2[:, 0] <= x1 + limit) & (p2[:, 1] >= a0 - limit) & (p2[:, 1] <= a1 + limit)   # 构件范围加容差以内的点
            core = (p2[:, 0] >= x0) & (p2[:, 0] <= x1) & (p2[:, 1] >= a0) & (p2[:, 1] <= a1)                     # 真正落在构件范围里的点
            seg = _lengths(p2)
            length = float(seg.sum())
            in_range = float((seg * (inside[:-1] & inside[1:])).sum())
            inside_length = float((seg * (hit[:-1] & hit[1:])).sum())
            within = [float(v) for v in dist[core]] if core.any() else []       # 范围以内的最远距离：落在范围里的采样点，加上线进出范围的地方
            cross = shapely.points(_crossings(p2, x0, a0, x1, a1))
            if len(cross):
                within += [float(v) for v in shapely.distance(cross, geoms[tree.nearest(cross)])]
            far = max(within) if within else float(dist[inside].max()) if inside.any() else float(dist.min())   # 一点都没到范围里，就记已经到容差边上的那部分
            if len(p2) > 1:
                cover = np.minimum(cover, shapely.distance(ring, LineString(p2)))
        frac = inside_length / in_range if kind == "line" and in_range > 0 else float(hit.mean())
        ok = bool(frac >= overlap) if kind == "line" else bool(hit.all())
        worst = far if worst is None else max(worst, far)
        rows.append(dict(handle=h, checkable=True, kind=kind, points_m=[[round(float(c), 3) for c in q] for q in p2[:12]], limit_m=round(limit, 3),
                         length_m=round(length, 3), in_range_m=round(in_range, 3), share_inside=round(frac, 3), max_distance_m=round(far, 3), ok=ok))
    ok = [r for r in rows if r["checkable"]]
    if not ok:
        return dict(status="not_checkable", entities=rows, tolerance_m=tol)
    return dict(status="ok" if all(r["ok"] for r in ok) else "mismatch", axes=view["axes"], entities=rows, tolerance_m=tol, overlap=overlap,
                max_distance_m=round(worst, 3), outline_covered=round(float((cover <= tol).mean()), 3) if np.isfinite(cover).any() else None,
                failed=[r["handle"] for r in ok if not r["ok"]])
