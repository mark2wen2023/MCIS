"""从总布置图、基本结构图这一类自然图纸上读出带句柄的候选：肋位表、各视图的坐标架、高度线、横向边界线、舱室名。
不认船名、不认句柄、不带坐标常数；容差都按图纸的尺度单位 u（数字文字字高的中位数）取相对值。

做法（容差都按图的尺度相对取，不带任何一张图的常数）：
1. 肋位刻度尺：一排整数文字（0、5、10……），x 随肋位号单调变化。每个字旁边、离它同一个偏移上最近的短竖线是这一肋位的刻度线；
   先拿相邻的字互相对照（刻度线要一根挨一根地顺下去），把字锚到刻度线上，再把两个字之间的刻度线对到各自的肋位号上，对不上的不记号。
   字旁边没有刻度线的尺只按数字定位置（记 ruler_ticks_missing）。
2. 视图：刻度线另一头共用的那条长横线是轴线（断成几段画的先接起来）。它的两头标着 BL 的是侧视图（基线，z=0），标着 CL 的是
   俯视图（中线，y=0），都没标的不猜，记 unknown。一张图常把同一个视图画两份，各算各的。
3. 比例（图纸单位／米）：各把尺量出的每格长度，除以图上注的肋距（“肋距s=600mm”“其余s=0.5m”一类文字），取能解释最多段的那个；
   图上没有肋距文字时，拿俯视图里几何的范围对船壳的宽度和长度取（记为假设）。有肋距文字时也拿船壳对一遍。
4. 肋位表：每把尺逐格量肋距，各尺表决——相差不到 2% 的归一簇，取票最多的一簇的中位数；肋距相同的连续格并成一段。
   一把尺上缺刻度线的格子，位置按两边的刻度线推（凑两侧的肋距，凑不上就等分），记 frames_interpolated。
   各把尺合出肋位表以后，每把尺上的真刻度线再按表对一遍号（_renumber）：按等分编错的改正，没认领的认回来。
5. 高度线：侧视图里够长的横线，同一高度上的并成一组（断成几段画的算一条），旁边写着名字（甲板、平台……）的记下名字。
6. 横向边界线：侧视图里从基线往上够长的竖线；俯视图里跨过中线够长的竖线。落在肋位上的记肋位号。
7. 舱室名：侧视图里其它的文字（上下摞着、左右对齐的几行并成一个名字；数字、型材规格、高度线的名字不算），归到左右最近的
   横向边界线、上下紧挨着并且横贯这个格子的高度线围成的格子里（毛范围）。哪一面没有这样的高度线，就取船壳的底或顶，记明不是图上的线。
镜像过的文字（文件里的插入点存在它自己的坐标系里）先按句柄把位置和对齐订正过来；块里炸出来的图元没有句柄，不参与。
读出来的都是候选：每项带着它来自哪些图元（句柄），交给布置表；拿不准的列在 weak 里。"""
import math
import re

import numpy as np

from linesplan.dxfio import Drawing

P_INT = re.compile(r"^([-+]?\d{1,3})\s*[#＃号]?$")
P_SPACING = re.compile(r"(?:肋距|[sS]\s*=\s*|@)\s*(\d+(?:\.\d+)?)")
AXIS = {"BL": "profile", "CL": "plan", "基线": "profile", "中线": "plan"}
GEOMETRIC = ("LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE")


def _norm(text):
    return re.sub(r"[\s.。,，、_*]", "", text).upper()


def _center(t):
    """数字文字中心的 x：左对齐的在插入点右边半个字宽，右对齐的在左边，其余就在对齐点上。字宽按每个字 0.62 倍字高估。"""
    a = (t.align or "").upper()
    w = len(t.text) * t.h * 0.62
    if a == "MTEXT" or a.endswith("LEFT") or "ALIGNED" in a or "FIT" in a:
        return t.x + w / 2
    return t.x - w / 2 if a.endswith("RIGHT") else t.x


def _side(t, sign):
    """字的那一头（sign 是 -1 行首、+1 行尾）的 x。字宽同样按每个字 0.62 倍字高估。"""
    return _center(t) + sign * 0.5 * len(t.text) * t.h * 0.62


class _Tag:
    """一个名字（可能有好几行字摞在一起）：text 用换行隔开各行（从上到下），x、y 是这几行字合起来的中心。"""

    def __init__(self, lines):
        self.lines, self.text, self.handle, self.handles = lines, "\n".join(t.text for t in lines), lines[0].handle, [t.handle for t in lines]
        self.x = sum(_center(t) for t in lines) / len(lines)
        self.y = 0.5 * (max(t.y + t.h for t in lines) + min(t.y for t in lines))


def _stacked(texts):
    """上下摞在一起、左右基本对齐的几行字并成一个名字（多行的舱室名）：下面一行，它的上沿离上面一行的下沿不到 0.8 个字高，
    而且两行的中心、行首或行尾至少有一处相差不到 0.75 个字高。转了角度的字不并，各自算一个名字。"""
    straight = sorted((t for t in texts if abs(t.rot) < 1e-6), key=lambda t: (-t.y, _center(t)))
    used, groups = set(), []
    for t in straight:                                              # t 是最上面一行，往下找紧挨着的一行
        if t.handle in used:
            continue
        group, top = [t], t
        used.add(t.handle)
        while True:
            below = [s for s in straight if s.handle not in used and s.y + s.h <= top.y + 0.5 * top.h and top.y - (s.y + s.h) <= 0.8 * max(top.h, s.h)
                     and min(abs(_center(s) - _center(top)), abs(_side(s, -1) - _side(top, -1)), abs(_side(s, 1) - _side(top, 1))) <= 0.75 * top.h]
            if not below:
                break
            top = max(below, key=lambda s: s.y)
            group.append(top)
            used.add(top.handle)
        groups.append(_Tag(group))
    return groups


def _unmirror(d):
    """镜像过的文字（拉伸方向不是朝上的）在文件里的插入点是它自己坐标系里的数，要换算才是图纸坐标，左右对齐也对调了。
    dxfio 不做这一步，这里按句柄订正 d.texts 里的位置和对齐。返回订正的个数。"""
    try:
        odd = {e.dxf.handle: e for e in d.doc.modelspace().query("TEXT MTEXT") if tuple(e.dxf.extrusion) != (0.0, 0.0, 1.0)}
    except Exception:
        return 0
    n = 0
    for t in d.texts:
        e = odd.get(t.handle)
        if e is None:
            continue
        ocs, a = e.ocs(), (t.align or "").upper()
        if e.dxftype() == "MTEXT":
            p = ocs.to_wcs(e.dxf.insert)
        else:
            align, ap, ins = e.get_placement()
            p = ocs.to_wcs(ins if (ap is None or align == "LEFT") else ap)
        ux, uy = ocs.ux, ocs.uy
        if ux.x * uy.y - ux.y * uy.x < 0:                           # 这套坐标轴和图纸的左右是反的：左对齐成了右对齐
            a = a.replace("LEFT", "RIGHT") if "LEFT" in a else a.replace("RIGHT", "LEFT") if "RIGHT" in a else a
        t.x, t.y, t.align = float(p.x), float(p.y), a
        n += 1
    return n


def _monotonic(items):
    """按 x 排好的一排 (文字, 肋位号, 中心 x)，切成肋位号随 x 严格单调的几段（每段至少 3 个字）。"""
    runs, cur, sign = [], [], 0
    for it in items:
        if cur:
            s = (it[1] > cur[-1][1]) - (it[1] < cur[-1][1])
            if s == 0 or (sign and s != sign):
                runs.append(cur)
                cur, sign = [], 0
            else:
                sign = s
        cur.append(it)
    if cur:
        runs.append(cur)
    return [r for r in runs if len(r) >= 3]


def _tick(d, cx, y, h):
    """离 (cx, y) 这个字最近的一根短竖线：x 在字中心 1.5h 以内，整个落在字上下 4h 以内，长度不超过 3h。"""
    best = None
    for x, y0, y1, hd in d.vlines:
        if abs(x - cx) <= 1.5 * h and y1 - y0 <= 3 * h and y0 >= y - 4 * h and y1 <= y + h + 4 * h:
            if best is None or abs(x - cx) < best[0]:
                best = (abs(x - cx), x, y0, y1, hd)
    return None if best is None else dict(x=best[1], y0=best[2], y1=best[3], handle=best[4])


def _segments(frames, h):
    """frames：按肋位号排好的 [(肋位号, x, 句柄)]。相邻两个之间算每格的长度，相同的连续格并成一段。"""
    segs = []
    for (n0, x0, _), (n1, x1, _) in zip(frames, frames[1:]):
        step = n1 - n0
        if step <= 0:
            continue
        s = abs(x1 - x0) / step
        if segs and abs(segs[-1]["spacing"] - s) <= max(0.02 * s, 0.15 * h):
            segs[-1].update(frame1=n1, x1=x1)
        else:
            segs.append(dict(frame0=n0, frame1=n1, x0=x0, x1=x1, spacing=s))
    return segs


def x_of_frame(segs, n):
    """肋位号 → x：落在哪一段里就按那一段的肋距算，两头以外按最靠边那一段。没有分段返回 None。"""
    if not segs:
        return None
    for s in segs:
        if s["frame0"] <= n <= s["frame1"]:
            return s["x0"] + (n - s["frame0"]) * (s["x1"] - s["x0"]) / (s["frame1"] - s["frame0"])
    s = segs[0] if n < segs[0]["frame0"] else segs[-1]
    return s["x0"] + (n - s["frame0"]) * (s["x1"] - s["x0"]) / (s["frame1"] - s["frame0"])


def frame_of_x(segs, x, tol):
    """x → 最近的整数肋位号（每一段都按它自己的肋距往外推，取离得最近的那段）；离任何肋位都超过 tol 时返回 None。"""
    best = None
    for g in segs:
        n = int(round(g["frame0"] + (x - g["x0"]) * (g["frame1"] - g["frame0"]) / (g["x1"] - g["x0"])))
        res = abs(x - x_of_frame(segs, n))
        if best is None or res < best[0]:
            best = (res, n)
    return None if best is None or best[0] > tol else best[1]


def _count_ticks(labels, xs, exact, h):
    """按数字认刻度线。xs 是排好序的刻度线位置。前提是每个数字写在它自己那一格刻度线的近旁（离刻度线超过小半格的不认，免得吸到隔壁那一格）：
    离数字最近的刻度线是这一肋位的（锚点）。两个锚点之间应有的那几根，按等分的位置各认离得最近的一根——多出来的短线不认，
    缺的留空（位置按等分补，没有句柄）。锚点认错一根（比如三位数的字写到了刻度线右边，吸到了下一根）表现为相邻两段
    一段多一根、一段少一根，把它挪回来。两头以外，和里面隔得一样远的刻度线顺次记下去。
    认不到两个锚点返回 []。返回 [(肋位号, x, [句柄…]), …]。"""
    if len(xs) < 3:
        return []
    m = float(np.median([b - a for a, b in zip(xs, xs[1:]) if b - a > 0.02 * h]))
    reach = min(1.5 * h, 0.4 * m)                                    # 数字离它那一格刻度线不该超过小半格；再远多半是这一格没有刻度线，不能吸到隔壁去
    near = [min(range(len(xs)), key=lambda j: abs(xs[j] - L["x_text"])) for L in labels]
    offs = sorted(xs[i] - L["x_text"] for L, i in zip(labels, near) if abs(xs[i] - L["x_text"]) <= reach)
    off = float(np.median(offs)) if offs else 0.0                     # 数字写在刻度线哪一边、偏多少，各处大体一样：取居中的那个偏移
    A, last = [], -1                                                  # 锚点 [(肋位号, 刻度线的序号)]：数字沿 x 排，序号也必须一个比一个大
    for L, i0 in zip(labels, near):
        i = min((j for j in range(len(xs)) if abs(xs[j] - L["x_text"]) <= reach), key=lambda j: abs(xs[j] - L["x_text"] - off), default=i0)   # 近旁有好几根时取偏移合群的
        if abs(xs[i] - L["x_text"]) <= reach and i > last:
            A.append((L["frame"], i))
            last = i
    if len(A) < 2:
        return []
    for k in range(1, len(A) - 1):                                    # 锚点认错的挪回来
        (f0, i0), (f1, i1), (f2, i2) = A[k - 1], A[k], A[k + 1]
        e0, e1 = i1 - i0 - abs(f1 - f0), i2 - i1 - abs(f2 - f1)
        if (e0, e1) == (1, -1) and i1 - 1 > i0:
            A[k] = (f1, i1 - 1)
        elif (e0, e1) == (-1, 1) and i1 + 1 < i2:
            A[k] = (f1, i1 + 1)
    way = 1 if A[-1][0] > A[0][0] else -1                             # 肋位号随 x 增大（首朝右）还是减小（首朝左）
    at, gaps = {}, []
    for (f0, i0), (f1, i1) in zip(A, A[1:]):
        step, sign, length = abs(f1 - f0), 1 if f1 > f0 else -1, xs[i1] - xs[i0]
        at[f0], at[f1] = (xs[i0], exact[xs[i0]]), (xs[i1], exact[xs[i1]])
        ideal = lambda k: xs[i0] + k * length / step
        want = sorted((abs(xs[j] - ideal(k)), k, j) for k in range(1, step) for j in range(i0 + 1, i1) if abs(xs[j] - ideal(k)) <= 0.45 * length / step)
        used = set()
        for _, k, j in want:                                          # 离等分点最近的先认；一根刻度线只给一格
            if k not in used:
                used.add(k)
                at[f0 + sign * k] = (xs[j], exact[xs[j]])
        gaps.append((f0, f1, sign, used))
    for side in (-1, 1):                                              # 两头以外：相邻间隔和里面差不多的顺次记下去
        f, i, nxt = (A[0][0], A[0][1], A[1]) if side < 0 else (A[-1][0], A[-1][1], A[-2])
        ref = abs(xs[nxt[1]] - xs[i]) / abs(nxt[0] - f)
        f += way * side
        while 0 <= i + side < len(xs) and 0.6 * ref <= abs(xs[i + side] - xs[i]) <= 1.4 * ref and f not in at:
            i += side
            ref = abs(xs[i] - xs[i - side])
            at[f] = (xs[i], exact[xs[i]])
            f += way * side
    for f0, f1, sign, used in gaps:                                   # 第二遍：缺刻度线的格子
        step, xa, xb = abs(f1 - f0), at[f0][0], at[f1][0]
        known = sorted([(0, xa)] + [(k, at[f0 + sign * k][0]) for k in used] + [(step, xb)])
        for q, ((ka, xa), (kb, xb)) in enumerate(zip(known, known[1:])):
            gap, total = kb - ka - 1, xb - xa                         # 先试着用左边的肋距接右边的肋距拼出来（肋距常在某一格变；缺的不多才试），
            def run(f, dirn):                                         # 从肋位 f 往 dirn 这个方向找最近的一个有真刻度线的肋位，返回中间每格的平均长度
                for j in range(1, 5):
                    g = f + sign * dirn * j
                    if g in at and at[g][1]:
                        return (at[g][0] - at[f][0]) * sign / (dirn * j)
                return None
            sL, sR = (run(f0 + sign * ka, -1) if at[f0 + sign * ka][1] else None), (run(f0 + sign * kb, 1) if at[f0 + sign * kb][1] else None)   # 拼不上（4% 以内）按等分内插
            fit = None
            if 1 <= gap <= 4 and sL and sR:
                fit = min(((abs(c * sL + (gap + 1 - c) * sR - total), c) for c in range(gap + 2)), key=lambda t: t[0])   # 前 c 段用左边的肋距，其余用右边的
                fit = fit[1] if fit[0] <= 0.04 * abs(total) else None
            for k in range(1, gap + 1):
                at[f0 + sign * (ka + k)] = ((xa + sign * (min(k, fit) * sL + max(0, k - fit) * sR)) if fit is not None else (xa + total * k / (gap + 1)), [])
    return sorted((n, x, hs) for n, (x, hs) in at.items())


def _rows(d, h):
    """高度相同的横线归成一行（挨得很近的两条平行线不并），每行里首尾相接（隔着不超过两个字高）的线段并成一段：
    [(y, x0, x1, [句柄…]), …]，按高度、再按 x 排。轴线常分成几段画，并起来才看得出它有多长。"""
    rows = []
    for y, a, b, hd in sorted(d.hlines, key=lambda g: (g[0], min(g[1], g[2]))):
        a, b = min(a, b), max(a, b)
        if rows and abs(y - rows[-1][0]) <= 1e-6 * max(1.0, abs(y)):
            rows[-1][1].append((a, b, hd))
        else:
            rows.append([y, [(a, b, hd)]])
    out = []
    for y, pieces in rows:
        spans = []
        for a, b, hd in sorted(pieces):
            if spans and a - 2 * h <= spans[-1][1]:
                spans[-1][1], spans[-1][2] = max(spans[-1][1], b), spans[-1][2] + [hd]
            else:
                spans.append([a, b, [hd]])
        out += [(y, a, b, hd) for a, b, hd in spans]
    return out


def _content_above(d, r, cap, top, above, h):
    """侧视图被截掉的那一截（cap 到 top）里，除了它上面那些视图（各按自己的横向范围）的东西以外，还有没有别的内容。"""
    xa, xb = r["x_range"]
    cover = [(v["x_range"][0] - 5 * h, v["x_range"][1] + 5 * h) for v in above]

    def free(a, b):                                                   # [a, b] 去掉上面各视图的横向范围以后还剩多长
        segs = [(a, b)]
        for c0, c1 in cover:
            segs = [t for p_, q_ in segs for t in ((p_, min(q_, c0)), (max(p_, c1), q_)) if t[1] - t[0] > 0]
        return sum(q_ - p_ for p_, q_ in segs)

    if any(cap < y < top and free(max(a, xa), min(b, xb)) >= 0.04 * (xb - xa) for y, a, b, _ in d.hlines):
        return True
    return any(cap < t.y < top and not any(c0 <= _center(t) <= c1 for c0, c1 in cover) for t in d.texts)


def _ruler(d, run, h, weak, rows):
    """一排肋位数字 → 一把刻度尺（标签、刻度线、分段、它所在的线）。
    数字旁边的短竖线里，两头各自对齐的那一组是刻度线；刻度线另一头上的长横线是轴线（两头都有长线时要标着 BL 或 CL 的那条）。
    有刻度线就按数字认刻度线（_count_ticks）；没有刻度线、或者认不出来，就只有标了数字的肋位有位置，中间的按等分算。"""
    labels = [dict(frame=n, text=t.text, handle=t.handle, x_text=cx, y=t.y, h=t.h, tick=None) for t, n, cx in run]
    top, bottom = max(L["y"] + L["h"] for L in labels), min(L["y"] for L in labels)
    xs0, xs1 = min(L["x_text"] for L in labels), max(L["x_text"] for L in labels)
    long_lines = [(y, a, b, hd) for y, a, b, hd in rows if min(b, xs1) - max(a, xs0) >= 0.7 * (xs1 - xs0)]     # 贯穿这排数字七成以上的横线
    axis = [t for t in d.texts if _norm(t.text) in AXIS and xs0 - 25 * h <= _center(t) <= xs1 + 25 * h]
    lost, line_y, line, tick_based, marks, loose = [], None, None, False, [], []
    near = [(L, c) for L in labels for c in d.vlines if abs(c[0] - L["x_text"]) <= 1.5 * h and c[2] - c[1] <= 3 * h
            and c[1] >= L["y"] - 4 * h and c[2] <= L["y"] + L["h"] + 4 * h]            # 数字旁边的短竖线 (x, y0, y1, 句柄)
    groups = []
    for e in sorted(near, key=lambda e: (e[1][1], e[1][2])):
        if groups and abs(e[1][1] - groups[-1][0][1][1]) <= 0.5 * h and abs(e[1][2] - groups[-1][0][1][2]) <= 0.5 * h:
            groups[-1].append(e)
        else:
            groups.append([e])
    main = max(groups, key=len, default=[])
    lo = hi = None
    if len({e[0]["handle"] for e in main}) >= max(2, len(labels) // 2):               # 多数字旁边有刻度线
        lo, hi = min(e[1][1] for e in main), max(e[1][2] for e in main)
        near_end = lo if (lo + hi) / 2 >= (top + bottom) / 2 else hi                  # 刻度线离数字近的那一头
        lines = [g for g in long_lines if abs(g[0] - lo) <= 0.3 * h or abs(g[0] - hi) <= 0.3 * h]
        if lines:
            line = min(lines, key=lambda g: (0 if any(abs(t.y - g[0]) <= 3 * h for t in axis) else 1, abs(g[0] - near_end)))
            line_y, xa, xb = line[0], line[1], line[2]
        else:
            line_y, xa, xb = near_end, xs0 - 3 * h, xs1 + 3 * h
            lost.append("没有找到刻度线所在的那条长横线，按离数字近的那一头当轴线（拿不准）")
        exact = {}
        xa, xb = min(xa, xs0 - 10 * h), max(xb, xs1 + 10 * h)        # 刻度线常比数字和轴线都画得长，两头放宽
        for x, y0, y1, hd in d.vlines:                                 # 轴线一头和刻度线对齐、另一头至少伸到刻度线的头的竖线，按位置合并（重复画的算一根）
            if xa - 0.5 * h <= x <= xb + 0.5 * h and abs(y0 - lo) <= 0.5 * h and y1 >= hi - 0.5 * h and (y1 - y0) * (1 if hi > lo else -1) <= 3 * h:
                k = next((v for v in exact if abs(v - x) <= 0.02 * h), None)
                exact.setdefault(x if k is None else k, []).append(hd)
        xs = sorted(exact)
        marks = _count_ticks(labels, xs, exact, h)
        loose = [(x, exact[x]) for x in xs if all(abs(x - mx) > 0.02 * h for _, mx, _ in marks)]      # 按等分没认领的刻度线：有了肋位表再认
        if marks:
            have = {n: hs for n, _, hs in marks}
            tick_based = sum(1 for L in labels if L["handle"] not in have.get(L["frame"], [L["handle"]])) >= max(2, len(labels) // 2)
            marks += [(L["frame"], L["x_text"], [L["handle"]]) for L in labels if L["frame"] not in have]   # 旁边没有刻度线的数字按字的中心估
        else:
            lost.append("刻度线和数字对不上（数字旁边都没有刻度线，或者够不着的太多），这一把只按数字定肋位")
    if not marks:
        marks = []
        for L in labels:                                               # 没有刻度线，或者对不上：数字就近吸到刻度线上，吸不到就用估的中心
            if lo is not None:
                c = [x for x in exact if abs(x - L["x_text"]) <= 0.6 * h]
                if c:
                    L["x_text"] = min(c, key=lambda x: abs(x - L["x_text"]))
            marks.append((L["frame"], L["x_text"], [L["handle"]]))
        if lo is None:
            weak.append(f"ruler_ticks_missing: 刻度尺（y={run[0][0].y:.4g}）的字旁边没有刻度线，肋位的位置只有标了数字的地方准，中间的按等分算")
            side = [(0.0 if bottom <= y <= top else y - top if y > top else bottom - y, y, hd) for y, a, b, hd in long_lines
                    if (0.0 if bottom <= y <= top else y - top if y > top else bottom - y) <= 4 * h]     # 离这排字最近的长横线（压着字也算）
            if side:
                _, line_y, hd = min(side)
                line = (line_y, None, None, hd)
            elif line_y is None:
                line_y = bottom
    if lost:
        weak.append(f"ruler_ticks_unassigned: 刻度尺（y={run[0][0].y:.4g}）" + "；".join(lost))
    frames = sorted((n, x, hs[0] if hs else None) for n, x, hs in marks)          # 按等分补的位置没有句柄
    frames = [f for k, f in enumerate(frames) if k == 0 or f[0] != frames[k - 1][0]]
    segs = _segments(frames, h)
    if not segs or not 0.25 * h <= float(np.median([g["spacing"] for g in segs])) <= 8 * h:
        return None                                                   # 每格太长或太短：是别处的一排数字，不是肋位刻度
    axis = [t for t in axis if line_y is not None and abs(t.y - line_y) <= 3 * h]
    kind = AXIS[_norm(axis[0].text)] if axis else "unknown"
    if kind == "unknown":
        weak.append(f"view_kind_unknown: 刻度尺（y={run[0][0].y:.4g}）两头没有找到 BL 或 CL，不知道它是侧视图还是俯视图")
    ys = [L["y"] for L in labels] + [top] + ([line_y] if line_y is not None else []) + ([lo, hi] if lo is not None else [])
    return dict(kind=kind, line_y=line_y, line=(line[3] if line else None), axis_labels=[t.handle for t in axis], axis_texts=[t.text.strip() for t in axis],
                u=h, tick_based=tick_based, labels=labels, ticks=[dict(frame=n, x=x, handle=hd) for n, x, hd in frames], segments=segs,
                direction=(frames[-1][1] > frames[0][1]) - (frames[-1][1] < frames[0][1]) or 1, low=min(ys), high=max(ys),
                x_range=sorted((x_of_frame(segs, frames[0][0]), x_of_frame(segs, frames[-1][0]))), frame_range=[frames[0][0], frames[-1][0]],
                marks=frames, loose=loose if tick_based else [])


def _distinct(vals, rel=0.015):
    out = []
    for v in sorted(vals):
        if not out or abs(v - out[-1]) > rel * v:
            out.append(v)
    return out


def _scale(units, values, rel=0.015):
    """units：各段每格的长度（图纸单位，已去重）；values：图上注的肋距（米）。返回 (比例，解释了的段数)：取能解释最多段的那个比例。"""
    votes = {}
    for su in units:
        for v in values:
            s = su / v
            key = next((k for k in votes if abs(k - s) <= rel * s), None)
            votes.setdefault(s if key is None else key, []).append((su, v))
    if not votes:
        return None, 0
    best = max(votes.items(), key=lambda kv: (len({su for su, _ in kv[1]}), len({v for _, v in kv[1]}), len(kv[1])))
    return best[0], len({su for su, _ in best[1]})


def _extents(d, box, skip_long=None):
    """整个落在这块范围里的几何的范围 (x0, y0, x1, y1)；伸出去的线（图框、一直画到图框的中线）不算。
    skip_long = (横线上限, 竖线上限)：比这还长的横线、竖线也不算（贯穿全图的中线、图框）。没有几何返回 None。"""
    x0, y0, x1, y1 = box
    lx, ly = skip_long or (float("inf"), float("inf"))
    xs, ys = [], []
    for y, a, b, _ in d.hlines:
        if y0 <= y <= y1 and x0 <= a and b <= x1 and b - a <= lx:
            xs += [a, b]
            ys.append(y)
    for x, a, b, _ in d.vlines:
        if x0 <= x <= x1 and y0 <= a and b <= y1 and b - a <= ly:
            xs.append(x)
            ys += [a, b]
    for p, q, _ in d.dlines:
        if x0 <= p[0] <= x1 and y0 <= p[1] <= y1 and x0 <= q[0] <= x1 and y0 <= q[1] <= y1:
            xs += [p[0], q[0]]
            ys += [p[1], q[1]]
    for c in d.curves:
        p = c["pts"]
        if ((p[:, 0] >= x0) & (p[:, 0] <= x1) & (p[:, 1] >= y0) & (p[:, 1] <= y1)).all():
            xs += list(p[:, 0])
            ys += list(p[:, 1])
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def _clip(p, q, box):
    """线段 p→q 落在 box 里的那一截 [a, b]；不在里面返回 None。"""
    t0, t1 = 0.0, 1.0
    for k in (0, 1):
        v = q[k] - p[k]
        if abs(v) < 1e-12:
            if not box[k] <= p[k] <= box[k + 2]:
                return None
            continue
        a, b = (box[k] - p[k]) / v, (box[k + 2] - p[k]) / v
        t0, t1 = max(t0, min(a, b)), min(t1, max(a, b))
        if t0 > t1:
            return None
    return [p[k] + t0 * (q[k] - p[k]) for k in (0, 1)], [p[k] + t1 * (q[k] - p[k]) for k in (0, 1)]


def _hull_extents(d, box, axis_y, h, skip_long=None):
    """像 _extents，再去掉不算船体几何的东西：压在轴线上的短竖线（刻度线）和贴着轴线的横线（中线）。axis_y 是这个视图的轴线高度。"""
    x0, y0, x1, y1 = box
    lx, ly = skip_long or (float("inf"), float("inf"))
    xs, ys = [], []
    for y, a, b, _ in d.hlines:
        if abs(y - axis_y) > 0.5 * h and y0 <= y <= y1 and x0 <= a and b <= x1 and b - a <= lx:
            xs += [a, b]
            ys.append(y)
    for x, a, b, _ in d.vlines:
        if not (min(abs(a - axis_y), abs(b - axis_y)) <= 0.5 * h and b - a <= 3 * h) and x0 <= x <= x1 and y0 <= a and b <= y1 and b - a <= ly:
            xs.append(x)
            ys += [a, b]
    for p, q, _ in d.dlines:                                         # 斜线段和曲线：落在范围里的那一截也算（船首尾的轮廓线常是一整根长线）
        c = _clip(p, q, box)
        if c:
            xs += [c[0][0], c[1][0]]
            ys += [c[0][1], c[1][1]]
    for c in d.curves:
        p = c["pts"]
        for u, v in zip(p, p[1:]):
            c2 = _clip(u, v, box)
            if c2:
                xs += [c2[0][0], c2[1][0]]
                ys += [c2[0][1], c2[1][1]]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def _sides(d, r, h):
    """俯视图里离中线最远、而且上下对称的一对长横线（各至少贯穿这个视图四成的长度，对称在 3% 以内）到中线的距离之和（图纸单位）。
    没有这样的一对返回 None。量的是船侧，不是舷侧的设备、舷梯、护舷。"""
    (xa, xb), (y0, y1) = r["x_range"], r["band"]
    far = sorted(((abs(y - r["line_y"]), y) for y, a, b, _ in d.hlines if b - a >= 0.4 * (xb - xa) and y0 <= y <= y1 and abs(y - r["line_y"]) > h), reverse=True)
    for dist, y in far:
        pair = [v for d2, v in far if (v - r["line_y"]) * (y - r["line_y"]) < 0 and abs(d2 - dist) <= 0.03 * dist]
        if pair:
            return dist + min(abs(v - r["line_y"]) for v in pair)
    return None


def _groups(items, key, tol):
    """把一串东西按 key 排序后，和组里第一个相差不超过 tol 的并成一组。"""
    out = []
    for it in sorted(items, key=key):
        if out and abs(key(it) - key(out[-1][0])) <= tol:
            out[-1].append(it)
        else:
            out.append([it])
    return out


KEY_LEVEL = ("甲板", "平台", "内底", "水线", "围板", "DECK", "PLATFORM", "TANKTOP")
P_PROFILE = re.compile(r"^(?:HP|L|∠|□)?\s*\d+(?:\.\d+)?\s*[x×X]\s*\d+(?:\.\d+)?(?:\s*[x×X]\s*\d+(?:\.\d+)?)?\s*(?:/\s*\d+(?:\.\d+)?)?$")   # 型材的规格：HP200x10、∠100x100x10


def _agree(votes):
    """同一格各把刻度尺量得的长度 [(长度, 是不是量出来的)] → 取多数：相差不到 2% 的归一簇，取最大的一簇的中位数；
    两簇一样大时取量出来的（有刻度线或数字的）多的那簇。推出来的位置（内插）也表决：它两边多半有真刻度线。"""
    groups = []
    for val, real in sorted(votes):
        if groups and val - groups[-1][-1][0] <= 0.02 * val:
            groups[-1].append((val, real))
        else:
            groups.append([(val, real)])
    best = max(groups, key=lambda g: (len(g), sum(r for _, r in g)))
    return float(np.median([val for val, _ in best]))


def _table(rulers, rel=0.02):
    """各把刻度尺量的肋距合到一张表 {肋位号: 从这一号到下一号的长度（图纸单位）}：同一格按多数取（_agree）。
    先用逐格都有位置的刻度尺；一把都没有时，用只有数字处有位置的刻度尺（一个数字到下一个数字的平均，摊到中间各格）。
    和表差得多的刻度尺不参与合并，返回它们的序号（有刻度线的报出来；只在数字处有位置的多半是别处的一排数字，不声不响地扔掉）。
    剔除以后一把不剩，说明这些刻度尺互相对不上、没有多数可依：都留着各用各的，另返回 True。"""
    def per_frame(rs):
        v = {}
        for r in rs:
            for (n0, x0, h0), (n1, x1, h1) in zip(r["marks"], r["marks"][1:]):
                if n1 - n0 == 1:
                    v.setdefault(n0, []).append((abs(x1 - x0), bool(h0 and h1)))
        return v
    def averaged(rs):
        v = {}
        for r in rs:
            for (n0, x0, h0), (n1, x1, h1) in zip(r["marks"], r["marks"][1:]):
                for n in range(n0, n1):
                    v.setdefault(n, []).append((abs(x1 - x0) / (n1 - n0), bool(h0 and h1)))
        return v
    med = lambda v: {n: _agree(vs) for n, vs in v.items()}
    ref = med(per_frame(rulers) or averaged(rulers))
    bad, silent = [], []
    for r in rulers:                                                # 一把尺量的一段，按表从这一号到下一号该有多长；量得差太多的段超过四成就不要
        f, dev = r["marks"], []
        for (n0, x0, _), (n1, x1, _) in zip(f, f[1:]):
            want = [ref[n] for n in range(n0, n1) if n in ref]
            if want:
                dev.append(abs(abs(x1 - x0) - sum(want)) > 5 * rel * sum(want))
        if dev and 5 * sum(dev) > 2 * len(dev):
            (bad if r["tick_based"] else silent).append(r["_k"])
    good = [r for r in rulers if r["_k"] not in bad and r["_k"] not in silent]
    if not good:                                                    # 互相对不上：都留着，各用各的
        return med(per_frame(rulers) or averaged(rulers)), [], [], True
    return med(per_frame(good) or averaged(good)), bad, silent, False


def _retable(r, table, rel=0.02):
    """按合并后的逐格肋距重排一把刻度尺的分段：起点和方向用它自己的刻度；表里有的格按表，没有的格按它自己量的
    （只有标了数字的肋位有位置的刻度尺，量的是从一个数字到下一个数字的长度）。两头以外按表推到表的两头。"""
    f = r["marks"]
    own = {n0: (n1, abs(x1 - x0)) for (n0, x0, _), (n1, x1, _) in zip(f, f[1:])}
    xs, n = {f[0][0]: f[0][1]}, f[0][0]
    m, x = f[0][0], f[0][1]                                           # 头一个肋位以前按表往外推（只画了一段船的视图，0 号肋位也得按全船的肋距找）
    while m - 1 in table:
        m, x = m - 1, x - r["direction"] * table[m - 1]
        xs[m] = x
    while n < f[-1][0]:
        if n in table:
            xs[n + 1], n = xs[n] + r["direction"] * table[n], n + 1
        elif n in own:
            xs[own[n][0]], n = xs[n] + r["direction"] * own[n][1], own[n][0]
        else:
            break
    while n in table:                                                 # 最后一个肋位以后也按表往外推
        n += 1
        xs[n] = xs[n - 1] + r["direction"] * table[n - 1]
    segs, keys = [], sorted(xs)
    for n, m in zip(keys, keys[1:]):                                 # 相邻两个有位置的肋位之间的每格长度
        sp = abs(xs[m] - xs[n]) / (m - n)
        if segs and segs[-1]["frame1"] == n and abs(segs[-1]["spacing"] - sp) <= rel * sp:
            segs[-1].update(frame1=m, x1=xs[m])
        else:
            segs.append(dict(frame0=n, frame1=m, x0=xs[n], x1=xs[m], spacing=sp))
    return segs


def _renumber(r, table, labels, loose=(), rel=0.12):
    """按合并后的肋位表给一把尺上的真刻度线重新对号，改了返回 True。
    两个数字之间肋距变过、中间又缺刻度线时，按等分编的号会错开一两格（位置是对的，号错了）：每根真刻度线认表上离它最近、
    而且差不到那一格的一成二的肋位，差得更多的不动（另报 ruler_local_mismatch）。第一遍按等分没认领的刻度线（loose）也这样认，
    那一号已经有的不给。两头上的标记是这把尺起点和方向的依据，它们要改号就不改；认完有重号的也不改。
    改了以后，中间还没有位置的肋位按两头的刻度线分摊（没有句柄，照旧记 frames_interpolated）。"""
    real = [(n, x, hd) for n, x, hd in r["marks"] if hd and hd not in labels]
    if not real or not table:
        return False
    frames = range(r["marks"][0][0] - 1, r["marks"][-1][0] + 2)
    pos = {m: x_of_frame(r["segments"], m) for m in frames}
    typical = float(np.median(list(table.values())))

    def number(x):
        m = min(frames, key=lambda k: abs(pos[k] - x))
        return m if abs(pos[m] - x) <= rel * table.get(m, typical) else None
    new = [(number(x) if number(x) is not None else n, x, hd) for n, x, hd in real]
    changed = [n for n, _, _ in new] != [n for n, _, _ in real]
    ends = [r["marks"][0], r["marks"][-1]]
    if any(hd and hd not in labels and dict((h, m) for m, _, h in new)[hd] != n for n, _, hd in ends):
        return False
    taken = {n for n, _, _ in new}
    for x, hs in loose or ():
        m = number(x)
        if m is not None and m not in taken:
            new.append((m, x, hs[0]))
            taken.add(m)
            changed = True
    if not changed:
        return False
    if len(taken) != len(new):
        return False
    old = {n: (x, hd) for n, x, hd in r["marks"] if not hd or hd in labels}       # 按数字估的位置：那一号还没有真刻度线的照旧留着
    marks = sorted(new + [(n, x, hd) for n, (x, hd) in old.items() if n not in taken])
    out = []
    for (n0, x0, hd0), (n1, x1, hd1) in zip(marks, marks[1:]):
        out.append((n0, x0, hd0))
        out += [(k, x0 + (x1 - x0) * (k - n0) / (n1 - n0), None) for k in range(n0 + 1, n1)]
    r["marks"] = out + [marks[-1]]
    return True


def _split(d, y0, y1, h):
    """相邻两条轴线之间（y0 到 y1）几何最稀的一带：数每格里线头（线的端点、曲线上的点）的个数，穿过去的长线不算数。
    有空带取最长的空带的中点，没有空带取最稀的一格的中点。"""
    if y1 - y0 <= 2 * h:
        return 0.5 * (y0 + y1)
    edges = np.arange(y0, y1 + h, h)
    cnt = np.zeros(len(edges) - 1)

    def add(y):
        i = int(np.searchsorted(edges, y, "right")) - 1
        if 0 <= i < len(cnt):
            cnt[i] += 1
    for x, a, b, _ in d.vlines:
        add(a)
        add(b)
    for y, a, b, _ in d.hlines:
        add(y)
    for p, q, _ in d.dlines:
        add(p[1])
        add(q[1])
    for c in d.curves:
        for y in c["pts"][::max(1, len(c["pts"]) // 6), 1]:
            add(float(y))
    runs, start = [], None                                          # 各段空带（起止格）
    for i, e in enumerate(cnt == 0):
        if e and start is None:
            start = i
        if not e and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(cnt)))
    runs = [r for r in runs if r[1] - r[0] >= 2]
    if runs:                                                        # 最长的空带；一样长的取离两头正中最近的
        mid = 0.5 * (y0 + y1)
        a, b = min(runs, key=lambda r: (-(r[1] - r[0]), abs(0.5 * (edges[r[0]] + edges[r[1]]) - mid)))
        return float(edges[a] + edges[b]) / 2
    a = int(np.argmin(cnt))                                         # 没有空带：最稀的一格
    return float(edges[a] + edges[a + 1]) / 2


def _bands(d, placed, whole, h, scale, hull=None):
    """每个视图在竖直方向管到哪儿。上下相邻两条轴线之间线头最稀的地方是界线；有船壳（和比例）时侧视图从船体以上才开始找界线
    （侧视图本身线很稀，不这样会把船体里当成空带），最高只到基线以上 2.1 倍船高（再往上常是别的视图），俯视图不超出船宽太多。
    返回说明（侧视图被 2.1 倍船高截掉了时的提醒）。"""
    notes = []
    depth = float(hull.hi[2] - hull.lo[2]) * scale if scale and hull is not None else None
    breadth = float(hull.hi[1] - hull.lo[1]) * scale if scale and hull is not None else None
    bounds = []                                                      # 相邻两条轴线之间的界线；轴线重合（同一中线上并排的两个视图）之间不分
    for k in range(len(placed) - 1):
        if placed[k + 1]["line_y"] - placed[k]["line_y"] > 3 * h:
            start = placed[k]["line_y"] + (1.1 * depth if depth and placed[k]["kind"] != "plan" else h)
            bounds.append((k, _split(d, min(start, placed[k + 1]["line_y"] - 2 * h), placed[k + 1]["line_y"] - h, h)))
    up = lambda k: next((y for j, y in bounds if j >= k), whole[3])             # 第 k 个视图上面最近的一条界线
    down = lambda k: next((y for j, y in reversed(bounds) if j < k), whole[1])   # 下面最近的一条
    for k, r in enumerate(placed):
        if r["kind"] != "plan":
            top = max(up(k), r["line_y"] + (1.1 * depth if depth else 0.5 * h))
            if depth and top > r["line_y"] + 2.1 * depth:
                cap = r["line_y"] + 2.1 * depth
                if _content_above(d, r, cap, top, [v for v in placed if v["line_y"] > r["line_y"] + 3 * h], h):   # 截掉的那一截里真有这个视图自己的东西才提醒
                    notes.append(f"profile_top_capped: 侧视图只读到基线以上 2.1 倍船高的地方（{2.1 * depth / scale:.4g} 米），更高的部分没有读")
                top = cap
            r["band"] = [r["line_y"] + 0.5 * h, top]
        else:
            half = 0.65 * breadth if breadth else None
            r["band"] = [max(down(k), r["line_y"] - half) if half else down(k), min(up(k), r["line_y"] + half) if half else up(k)]
        r["name"] = f"{r['kind']}_{k + 1}"
    return notes


def read(path, name="drawing", hull=None):
    """读一张图。hull 是 hullq.Hull（可以不给：不给时横向边界线和舱室的范围读不了）。返回候选的字典。"""
    d = Drawing(str(path))
    mirrored = _unmirror(d)                                                      # 镜像文字的位置换算到图纸坐标
    kept = lambda items, k: [it for it in items if it[k]]                         # 块里炸出来的图元没有句柄，引用不了，不参与
    d.texts = [t for t in d.texts if t.handle]
    d.hlines = [(y, a, b, hd.split("#")[0]) for y, a, b, hd in kept(d.hlines, 3)]
    d.vlines = [(x, a, b, hd.split("#")[0]) for x, a, b, hd in kept(d.vlines, 3)]
    d.dlines = [it for it in kept(d.dlines, 2)]
    d.curves = [c for c in d.curves if c["handle"]]
    weak, notes = [], []
    h = float(np.median([t.h for t in d.texts if t.h > 0] or [d.scale]))
    lab = []
    for t in d.texts:
        m = P_INT.match(t.text)
        if m and t.h > 0 and abs(math.sin(math.radians(t.rot))) < 0.02:
            lab.append((t, int(m.group(1)), _center(t)))
    lab.sort(key=lambda r: (r[0].y, r[2]))
    rows = []
    for item in lab:                                                # 同一排（底边一样高）的整数文字放在一起
        for r in rows:
            if abs(r[0][0].y - item[0].y) <= 0.5 * min(r[0][0].h, item[0].h):
                r.append(item)
                break
        else:
            rows.append([item])
    rulers = []
    lines = _rows(d, h)                                              # 横线归行、相接的并成段
    for r in rows:                                                  # 每把刻度尺自己的 weak 先记在它身上，被剔除的刻度尺就不留话
        for run in _monotonic(sorted(r, key=lambda i: i[2])):
            msgs = []
            ruler = _ruler(d, run, h, msgs, lines)
            if ruler is not None:
                ruler["_weak"] = msgs
                rulers.append(ruler)
    for k, r in enumerate(rulers):
        r["_k"] = k + 1
    C = dict(levels=[], transverses=[], names=[])
    out = dict(drawing=name, weak=weak)
    if not rulers:
        weak.append("ruler_not_found: 图上没有找到肋位刻度（一排随 x 单调变化的整数文字）")
        out.update(units_per_m=None, scale_basis="none", rulers=[], views={}, frames=None, candidates=C, components=[], unmirrored_texts=mirrored,
                   spacing_notes=[], hull_check=None, hull=dict(length_m=float(hull.hi[0] - hull.lo[0]), breadth_m=float(hull.hi[1] - hull.lo[1]), height_m=float(hull.hi[2] - hull.lo[2])) if hull is not None else None)
        return out
    if not any(r["kind"] != "unknown" for r in rulers):                          # 有成排的数字，但两头都没有 BL、CL（基线、中线）：不知道是什么的刻度
        weak.append(f"ruler_not_found: 图上没有找到带 BL 或 CL 的肋位刻度尺（看到 {len(rulers)} 排随 x 单调变化的整数，两头都没有轴线标注）")
        out.update(units_per_m=None, scale_basis="none", rulers=[], views={}, frames=None, candidates=C, components=[], unmirrored_texts=mirrored,
                   spacing_notes=[], hull_check=None, hull=dict(length_m=float(hull.hi[0] - hull.lo[0]), breadth_m=float(hull.hi[1] - hull.lo[1]), height_m=float(hull.hi[2] - hull.lo[2])) if hull is not None else None)
        return out
    table, bad, silent, none_agree = _table(rulers)                 # 各把刻度尺量的肋距合成一张表，每把尺按表重排分段
    rulers = [r for r in rulers if r["_k"] not in bad and r["_k"] not in silent]
    weak += [w for r in rulers for w in r.pop("_weak")]
    learn, digits = {}, {}
    for r in rulers:
        r["segments"] = _retable(r, table)
        labels = {L["handle"] for L in r["labels"]}
        if _renumber(r, table, labels, r.pop("loose", [])):            # 中间缺刻度线的尺：真刻度线按表重新对号以后再排一遍
            r["segments"] = _retable(r, table)
        digits.update({L["handle"]: len(L["text"].strip()) for L in r["labels"]})
        off = [(n, abs(x_of_frame(r["segments"], n) - x), x_of_frame(r["segments"], n) - x) for n, x, hd in r["marks"] if hd and hd not in labels]   # 只认真刻度线，数字的位置本来就是估的
        far = [o for o in off if table and o[1] > 0.12 * float(np.median(list(table.values())))]
        r["_far"] = far                                              # 这把尺的刻度线和按多数定的肋位表对不上的地方（有了比例再报）
        if r["tick_based"]:                                         # 数字写到刻度线哪一边、偏多少（按字数分）：一张图上各处大体一样
            ticked = {n: x for n, x, hd in r["marks"] if hd and hd not in labels}
            for L in r["labels"]:
                if L["frame"] in ticked:
                    learn.setdefault(digits[L["handle"]], []).append(ticked[L["frame"]] - L["x_text"])
    shift = {k: float(np.median(v)) for k, v in learn.items()}
    for r in rulers:                                                # 只有数字的刻度尺：数字的位置按学来的偏移订正，再排一遍
        if not r["tick_based"] and shift:
            r["marks"] = [(n, x + shift.get(digits.get(hd), 0.0), hd) for n, x, hd in r["marks"]]
            r["segments"] = _retable(r, table)
            r["x_range"] = sorted((x_of_frame(r["segments"], r["frame_range"][0]), x_of_frame(r["segments"], r["frame_range"][1])))
    if bad:
        weak.append(f"ruler_inconsistent: 第 {bad} 把刻度尺逐格量的肋距和其余的差得太多，没有参与合并")
    if none_agree:
        weak.append("rulers_disagree: 各把刻度尺量的肋距互相对不上，没有多数可依，每把尺按它自己量的用")
    guessed = {}
    for r in rulers:                                                # 图上没有刻度线、位置是推出来的肋位
        for n, _, hs in r["marks"]:
            if not hs:
                guessed[n] = guessed.get(n, 0) + 1
    if guessed:
        weak.append(f"frames_interpolated: 这些肋位图上没有刻度线，位置是按两边的刻度线推的（括号里是几把刻度尺都缺）："
                    + "、".join(f"{n}（{c}）" for n, c in sorted(guessed.items())))
    for t in d.texts:                                               # 图上注的肋距：肋距550 / s=0.55 / @600；大于等于 20 的按毫米
        for m in P_SPACING.finditer(t.text):
            v = float(m.group(1))
            v = v / 1000 if v >= 20 else v
            if 0.2 <= v <= 2.0:
                notes.append(dict(text=t.text, handle=t.handle, value_m=v))
    units, values = _distinct(table.values()), _distinct(n["value_m"] for n in notes)
    scale, explained = _scale(units, values)
    basis = "notes" if scale else "none"
    whole = _extents(d, (-1e300, -1e300, 1e300, 1e300)) or (0.0, 0.0, 0.0, 0.0)
    placed = sorted((r for r in rulers if r["line_y"] is not None), key=lambda r: r["line_y"])
    weak += _bands(d, placed, whole, h, scale, hull)
    span = max(r["frame_range"][1] - r["frame_range"][0] for r in rulers)
    plans = [r for r in placed if r["kind"] == "plan" and r["frame_range"][1] - r["frame_range"][0] >= 0.8 * span]   # 画了整条船的俯视图
    hull_check = None
    if hull is not None:                                            # 拿画了整条船的俯视图对船壳：船宽用离中线最远而且对称的一对长横线量，
        lx, ly = float(hull.hi[0] - hull.lo[0]), float(hull.hi[1] - hull.lo[1])   # 船长用几何的范围（不算刻度线和中线）
        sides = [(v, r) for r in plans for v in [_sides(d, r, h)] if v]
        if sides:
            mid = float(np.median([v for v, _ in sides]))
            breadth, r = min(sides, key=lambda vr: abs(vr[0] - mid))  # 几个视图量得不一样时取居中的那个
            xa, xb, m = r["x_range"][0], r["x_range"][1], 0.1 * (r["x_range"][1] - r["x_range"][0])
            box, long = (xa - m, r["band"][0], xb + m, r["band"][1]), (0.8 * (xb - xa), 0.8 * (r["band"][1] - r["band"][0]))
            tight = (max(xa - 0.2 * breadth, xa - m), r["band"][0], min(xb + 0.2 * breadth, xb + m), r["band"][1])   # 船长只量刻度尺两头各放宽五分之一船宽以内的
            e = _hull_extents(d, tight, r["line_y"], h, skip_long=long)
            length = e[2] - e[0] if e else None
            sy, sx = breadth / ly, (length / lx if length is not None else None)
            hull_check = dict(view=r["name"], length_m=lx, breadth_m=ly, sx=sx, sy=sy,
                              drawn=dict(length_m=length / scale if scale and length is not None else None, breadth_m=breadth / scale if scale else None),
                              extents=[round(v, 3) for v in _extents(d, box, skip_long=long) or []])
            if scale is None:                                       # 图上没有注肋距的文字：比例按船宽取（假设），船长只拿来对一遍
                scale, basis = sy, "hull"
                weak += _bands(d, placed, whole, h, scale, hull)
                weak.append(f"scale_assumed_from_hull: 图上没有注肋距的文字，比例是按俯视图 {r['name']} 里离中线最远、上下对称的一对长横线量的船宽对船壳取的（假设）")
            if sx is not None and abs(sx / scale - 1) > 0.03:
                weak.append(f"hull_extent_mismatch: 俯视图 {r['name']} 里几何的范围量的船长是 {length / scale:.4g} 米，船壳是 {lx:.4g} 米，相差超过 3%")
            if basis == "notes" and abs(sy / scale - 1) > 0.03:
                weak.append(f"hull_scale_mismatch: 按肋距文字算的比例是每米 {scale:.6g} 个图纸单位，按俯视图 {r['name']} 船侧线间的船宽对船壳算是 {sy:.6g}，相差超过 3%")
    if scale is None:
        weak.append("scale_not_found: 图上没有注肋距的文字，也拿不到俯视图对船壳，算不出比例；肋位表和候选里的米制数都给不了")
    S = scale or 1.0
    for r in rulers:
        far = r.pop("_far")
        if far:
            weak.append(f"ruler_local_mismatch: 刻度尺（y={r['labels'][0]['y']:.4g}）有 {len(far)} 根刻度线和按多数定的肋位表差得超过一格的一成二"
                        f"（最大差 {max(o[1] for o in far) / S:.3g} 米；肋位 {', '.join(str(o[0]) for o in far[:12])}{'…' if len(far) > 12 else ''}）")
    if scale and explained < len(units):
        weak.append(f"spacing_note_missing: {len(units) - explained} 种肋距在图上没有找到对应的肋距文字，按其余肋距文字定的比例换算")
    best = max(rulers, key=lambda r: (len(r["marks"]), -len(r["segments"])))
    first = best["segments"][0]["frame0"]
    frames = dict(ranges=[[s["frame0"], s["frame1"], round(s["spacing"] / S, 6)] for s in best["segments"]],
                  x0=round(-(x_of_frame(best["segments"], first) - x_of_frame(best["segments"], 0)) * best["direction"] / S, 6),   # 船体坐标的原点在 0 号肋位
                  source=dict(drawing=name, handles=list(dict.fromkeys([L["handle"] for L in best["labels"]] + [hd for _, _, hd in best["marks"] if hd] + [n["handle"] for n in notes])),
                              text=[L["text"] for L in best["labels"]] + [n["text"] for n in notes])) if scale else None
    views = {}
    for r in placed:
        handles = list(dict.fromkeys(r["axis_labels"] + (r["line"] or []) + [r["marks"][0][2], r["marks"][-1][2]]))
        views[r["name"]] = dict(drawing=name, origin=[x_of_frame(r["segments"], 0), r["line_y"]], units_per_m=S,
                                axes={"profile": "xz", "plan": "xy"}.get(r["kind"]), flip=r["direction"] < 0, kind=r["kind"], band=r["band"],
                                x_range=r["x_range"], frame_range=r["frame_range"], source=dict(drawing=name, handles=[hd for hd in handles if hd], text=r["axis_texts"]))
    used = [n for n in notes if scale and any(abs(u / S - n["value_m"]) <= 0.015 * n["value_m"] for u in units)]
    out.update(units_per_m=scale, scale_basis=basis, frames=frames, views=views, spacing_notes=used or notes, hull_check=hull_check, candidates=C, components=[],
               unmirrored_texts=mirrored,
               hull=dict(length_m=float(hull.hi[0] - hull.lo[0]), breadth_m=float(hull.hi[1] - hull.lo[1]), height_m=float(hull.hi[2] - hull.lo[2])) if hull is not None else None,
               rulers=[dict({k: r[k] for k in ("name", "kind", "line_y", "line", "axis_labels", "axis_texts", "u", "tick_based", "direction", "band", "frame_range")},
                            ticks=[dict(frame=n, x=x, handle=hd) for n, x, hd in r["marks"] if hd], segments=r["segments"], labels=[L["text"] for L in r["labels"]]) for r in placed])
    depth = float(hull.hi[2] - hull.lo[2]) * S if hull is not None else None
    breadth = float(hull.hi[1] - hull.lo[1]) * S if hull is not None else None
    if hull is None:
        weak.append("hull_not_given: 没给船壳，横向边界线和舱室的范围读不了")
    note_handles = {n["handle"] for n in notes}
    for r in placed:
        u, xa, xb = r["u"], r["x_range"][0], r["x_range"][1]
        ox, sign = views[r["name"]]["origin"][0], r["direction"]

        def to_vessel(x, y, ox=ox, sign=sign, r=r):                   # 图纸坐标 → 船体坐标（米）：x 向首；侧视图另一个是 z，俯视图是 y（左舷为正）
            return ((x - ox) * sign / S, (y - r["line_y"]) / S * (sign if r["kind"] == "plan" else 1))
        tol = max(0.15 * (table[min(table)] if table else u), 0.5 * u)
        if r["kind"] == "profile":
            groups = _groups([(y, a, b, hd) for y, a, b, hd in d.hlines if r["band"][0] <= y <= r["band"][1] and min(b, xb) - max(a, xa) >= 0.04 * (xb - xa)],
                             lambda g: g[0], 0.12 * u)
            levels = []
            for g in groups:                                         # 高度线：够长的横线
                y, lo, hi, handles = g[0][0], min(a for _, a, _, _ in g), max(b for _, _, b, _ in g), [hd for _, _, _, hd in g]
                named = [t for t in d.texts if any(k in _norm(t.text) for k in KEY_LEVEL) and xa - 3 * u <= _center(t) <= xb + 3 * u
                         and t.y - 0.3 * u <= y + 0.9 * u and t.y + t.h + 0.3 * u >= y - 0.9 * u]
                if levels:                                           # 一行字只给离它最近的那条高度线当名字
                    named = [t for t in named if abs(y - (t.y + t.h / 2)) <= min(abs(l["y"] - (t.y + t.h / 2)) for l in levels)]
                levels.append(dict(view=r["name"], y=y, z=round((y - r["line_y"]) / S, 5), x_m=sorted((to_vessel(lo, y)[0], to_vessel(hi, y)[0])),
                                   length_m=round((hi - lo) / S, 4), names=[dict(text=t.text, handle=t.handle) for t in named], handles=handles,
                                   pieces=sorted([sorted((to_vessel(a, y)[0], to_vessel(b, y)[0])) + [hd] for _, a, b, hd in g])))
            C["levels"] += [{k: v for k, v in l.items() if k != "y"} for l in levels]
            walls = []
            if depth:
                for g in _groups([(x, y0, y1, hd) for x, y0, y1, hd in d.vlines if xa - u <= x <= xb + u and y0 <= r["line_y"] + 0.5 * u and y1 >= r["line_y"] + 0.35 * depth],
                                 lambda c: c[0], 0.3 * u):           # 横向边界线：从基线往上够长的竖线
                    x, z0, z1 = g[0][0], min(a for _, a, _, _ in g), max(b for _, _, b, _ in g)
                    walls.append(dict(view=r["name"], x=x, x_m=round(to_vessel(x, z0)[0], 5), frame=frame_of_x(r["segments"], x, tol),
                                      z_m=[round((z0 - r["line_y"]) / S, 5), round((z1 - r["line_y"]) / S, 5)], handles=[hd for _, _, _, hd in g]))
            walls.sort(key=lambda w: w["x_m"])                           # 下面按船体坐标从尾到头找左右最近的边界线（首朝左的图里顺序是反的）
            C["transverses"] += walls
            skip = {L["handle"] for L in r["labels"]} | set(r["axis_labels"]) | note_handles | {n["handle"] for l in levels for n in l["names"]}
            tags = [t for t in d.texts if t.handle not in skip and not P_INT.match(t.text) and not P_PROFILE.match(t.text.strip())
                    and ":" not in t.text and "：" not in t.text
                    and xa - 5 * u <= _center(t) <= xb + 5 * u and r["line_y"] + 0.3 * u <= t.y <= r["band"][1] - 0.6 * u]
            for t in sorted(_stacked(tags) + [_Tag([t]) for t in tags if abs(t.rot) >= 1e-6], key=lambda t: (t.x, t.y)):   # 舱室名：归到左右最近的横向边界线、上下最近的高度线围成的格子
                xm, zm = to_vessel(t.x, t.y)
                left = [w for w in walls if w["x_m"] <= xm]
                right = [w for w in walls if w["x_m"] > xm]
                row = dict(view=r["name"], text=t.text, handle=t.handle, text_handles=t.handles, x_m=round(xm, 5), z_m=round(zm, 5))
                if left and right:
                    x0, x1 = left[-1]["x_m"], right[0]["x_m"]

                    def covers(l, x0=x0, x1=x1):                    # 紧挨着的高度线要横贯这个格子才算它的下界、上界；只擦到一段的不算（那一面是船壳的斜线）
                        return l["x_m"][0] <= x0 + tol / S and l["x_m"][1] >= x1 - tol / S

                    def over(l, x0=x0, x1=x1):                      # 高度线常断成几段画：只引用横在这个格子范围里的那几段（搭到边上的那一小截不算）
                        need = min(0.5, 0.2 * (x1 - x0))
                        return [hd for a, b, hd in l["pieces"] if min(b, x1) - max(a, x0) > need]
                    lower, upper = [l for l in levels if l["z"] <= zm], [l for l in levels if l["z"] > zm]
                    below, above = lower[-1:] if lower and covers(lower[-1]) else [], upper[:1] if upper and covers(upper[0]) else []
                    top = round(float(hull.hi[2]), 5) if hull is not None else None
                    lo, hi = max(below[-1]["z"], 0.0) if below else 0.0, above[0]["z"] if above else top
                    row.update(x_range=[x0, x1], handles=[left[-1]["handles"], right[0]["handles"]] + ([over(below[-1])] if below else []) + ([over(above[0])] if above else []))
                    if hi is not None and lo <= zm <= hi:                # 名字在船的高度范围里，上下界才说得通（图名、表头一类在船上、船下的文字不算舱室）
                        row.update(z_range=[lo, hi], z_from=["line" if below else "baseline", "line" if above else ("hull_top" if top is not None else "none")])
                C["names"].append(row)
        elif breadth:
            for g in _groups([(x, y0, y1, hd) for x, y0, y1, hd in d.vlines if xa - u <= x <= xb + u and y0 <= r["line_y"] - 0.25 * breadth and y1 >= r["line_y"] + 0.25 * breadth],
                             lambda c: c[0], 0.3 * u):               # 俯视图里的横向边界线：跨过中线够长的竖线
                x = g[0][0]
                C["transverses"].append(dict(view=r["name"], x=x, x_m=round(to_vessel(x, r["line_y"])[0], 5), frame=frame_of_x(r["segments"], x, tol),
                                             y_m=sorted((round(to_vessel(x, min(a for _, a, _, _ in g))[1], 5), round(to_vessel(x, max(b for _, _, b, _ in g))[1], 5))),
                                             handles=[hd for _, _, _, hd in g]))
    return out
