"""在图纸上按位置找图元（写布置表用）：读图工具读出的视图里（或人工读定的坐标架里），某个位置上的线、含某个字样的字，
给出句柄和它在船体坐标里的位置，写进布置表的 source。只读图、不改图；程序里不带船名、句柄、坐标常数。
找出来的都是候选：是不是要找的那条线，要看它的位置、长度和图层，再交给装配工具互核。"""
import ezdxf

from linesplan.dxfio import clean_text, pick_bigfont

from . import crosscheck


class Sheet:
    """打开的图纸：横线、竖线（都带句柄，图纸坐标）和文字（句柄 → 解码后的原文）。块里炸出来的图元没有自己的句柄，不收。"""

    def __init__(self, path):
        self.doc = ezdxf.readfile(str(path))
        self.vlines, self.hlines, raw = [], [], {}

        def walk(items):
            for e in items:
                t = e.dxftype()
                if t == "INSERT":
                    for a in e.attribs:
                        raw[a.dxf.handle] = a.dxf.text
                elif e.dxf.handle is not None:
                    if t == "LINE":
                        p, q = e.dxf.start, e.dxf.end
                        if abs(p.x - q.x) <= 1e-6 * max(1.0, abs(p.x), abs(q.x)):
                            self.vlines.append((p.x, min(p.y, q.y), max(p.y, q.y), e.dxf.handle))
                        elif abs(p.y - q.y) <= 1e-6 * max(1.0, abs(p.y), abs(q.y)):
                            self.hlines.append((p.y, min(p.x, q.x), max(p.x, q.x), e.dxf.handle))
                    elif t in ("TEXT", "MTEXT"):
                        raw[e.dxf.handle] = e.dxf.text
        walk(self.doc.modelspace())
        bigfont = pick_bigfont(raw.values())
        self.text = {h: clean_text(t, bigfont) for h, t in raw.items()}

    def describe(self, handle):
        """一个句柄指到的图上实体：类型、图层、文字、图纸坐标里的位置。指不到图上的实体返回 None。"""
        e = self.doc.entitydb.get(handle) if isinstance(handle, str) else None
        if e is None or not ezdxf.entities.is_graphic_entity(e):
            return None
        out = dict(handle=handle, type=e.dxftype(), layer=e.dxf.layer, text=self.text.get(handle))
        p = anchor(e)
        if p is not None:
            out["insert"] = [p.x, p.y]
        if e.dxftype() == "LINE":
            out.update(start=[e.dxf.start.x, e.dxf.start.y], end=[e.dxf.end.x, e.dxf.end.y])
        elif e.dxftype() == "CIRCLE":
            out.update(center=[e.dxf.center.x, e.dxf.center.y], radius=e.dxf.radius)
        elif e.dxftype() == "ARC":
            out.update(center=[e.dxf.center.x, e.dxf.center.y], radius=e.dxf.radius, angles=[e.dxf.start_angle, e.dxf.end_angle])
        elif e.dxftype() == "DIMENSION":
            pts = [e.dxf.get(k) for k in ("defpoint", "defpoint2", "defpoint3", "defpoint4") if e.dxf.hasattr(k)]
            out["points"] = [[p.x, p.y] for p in pts]
        return out


def first_m(view, px):
    """图纸的横坐标 → 视图的第一个坐标（米）：侧视图、俯视图是 x，横剖面是 y。"""
    return (-1.0 if view.get("flip") else 1.0) * (px - view["origin"][0]) / float(view["units_per_m"])


def second_m(view, py):
    """图纸的纵坐标 → 视图的第二个坐标（米）：俯视图是 y（首朝左的视图转了 180 度，也反号），侧视图、横剖面是 z。"""
    return (-1.0 if view.get("flip") and view["axes"] == "xy" else 1.0) * (py - view["origin"][1]) / float(view["units_per_m"])


def _in_view(view, px, py):
    """图纸上的点是不是落在这个视图的带里（带和肋位范围都是读图工具按图纸坐标给的）。两头各放宽 0.6 米：
    读图工具认出的带是从轴线上方一点开始的，而从基线画起的舱壁线、压着轴线的中心线都是这个视图里的。"""
    lo, hi = view.get("band") or (float("-inf"), float("inf"))
    if view.get("band"):
        lo, hi = lo - 0.6 * float(view["units_per_m"]), hi + 0.6 * float(view["units_per_m"])
    span = view.get("x_range")
    return lo <= py <= hi and (span is None or span[0] - 0.2 * (span[1] - span[0]) <= px <= span[1] + 0.2 * (span[1] - span[0]))


def anchor(e):
    """文字、块在图纸上的位置：对齐过的字在它的对齐点上，其余在插入点上；没有位置的实体返回 None。"""
    if e.dxftype() == "TEXT" and (e.dxf.get("halign", 0) or e.dxf.get("valign", 0)) and e.dxf.hasattr("align_point"):
        return e.dxf.align_point
    return e.dxf.get("insert") if e.dxftype() in ("TEXT", "MTEXT", "INSERT", "ATTRIB") else None


def lines(sheet, view, first=None, second=None, tol=0.05, lo=None, hi=None, minlen=0.3):
    """视图里和轴线平行的直线。first 给了（米）：第一个坐标是它的那些线（侧视图、俯视图里是竖线，横剖面里是 y 处的纵线）；
    second 给了：第二个坐标是它的那些线（俯视图里是横线，侧视图、横剖面里是高度线）。
    线在另一个坐标上的范围要落在 [lo, hi] 里（缺省不限），长度不小于 minlen（米），整条落在这个视图的带里。
    返回 [{handle, first, second, length, layer, drawing}]，按位置排：first、second 一个是数（线所在的那个坐标），一个是 [起, 止]（另一个坐标上的范围）；
    drawing 是起点和终点的图纸坐标。"""
    out = []
    for want, store in ((first, sheet.vlines), (second, sheet.hlines)):
        if want is None:
            continue
        vertical = store is sheet.vlines
        for c, a, b, handle in store:
            if abs((first_m(view, c) if vertical else second_m(view, c)) - want) > tol:
                continue
            ends = [[c, a], [c, b]] if vertical else [[a, c], [b, c]]
            if not all(_in_view(view, *q) for q in ends):
                continue
            p, q = sorted((second_m(view, a), second_m(view, b))) if vertical else sorted((first_m(view, a), first_m(view, b)))
            if (q - p) >= minlen and (lo is None or p >= lo - 1e-9) and (hi is None or q <= hi + 1e-9):
                span = [round(p, 6), round(q, 6)]
                out.append(dict(handle=handle, length=round(q - p, 6), layer=sheet.doc.entitydb.get(handle).dxf.layer,
                                drawing=[[round(v, 6) for v in pt] for pt in ends],
                                **(dict(first=round(first_m(view, c), 6), second=span) if vertical else dict(first=span, second=round(second_m(view, c), 6)))))
    return sorted(out, key=lambda r: (r["first"] if isinstance(r["first"], float) else r["first"][0], r["second"] if isinstance(r["second"], float)
                                      else r["second"][0], r["handle"]))


def texts(sheet, view, words, in_view=True):
    """文字（TEXT、MTEXT、块的属性）里含着这些字样中任何一个的（不分大小写）。给了视图时带它（字的位置）在船体坐标里的位置
    at: [第一个坐标, 第二个坐标]；in_view 时只要落在这个视图的带里、横向在这个视图的肋位范围附近的。
    返回 [{handle, text, at, layer}]。"""
    out = []
    for handle, t in sorted(sheet.text.items()):
        if not any(str(w).casefold() in t.casefold() for w in words):
            continue
        e = sheet.doc.entitydb.get(handle)
        p = anchor(e)
        if view is not None and p is not None and in_view and not _in_view(view, p.x, p.y):
            continue
        at = [round(first_m(view, p.x), 6), round(second_m(view, p.y), 6)] if view is not None and p is not None else None
        out.append(dict(handle=handle, text=t, at=at, layer=e.dxf.layer))
    return out
