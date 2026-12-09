"""读布置图的测试用的合成东西（随意取的圆整数，不读任何真实图纸、不带任何真实船舶的数）：
一条合成船的船壳（出成 hull.glb）、一张照总布置图的样子画的合成图（DXF，带真值）。

合成船：肋位 0 到 79，前 20 格肋距 0.6 米、后 60 格 0.5 米；船体从肋位 0 以后 1 米到首尖 43.5 米，平行中体半宽 4.8 米，
船底平（基线），甲板中段高 4.2 米、两端升到 4.8 米，舷侧直立。图上：上面是侧视图（标 BL），下面是俯视图（标 CL），
各有肋位刻度（每肋一根刻度线、每隔几肋一个数字）、肋距文字；侧视图里有内底线、甲板线、上层建筑、几道横向边界线和舱室名；
俯视图里有船体轮廓、货舱和几道横线。另有标题栏和几处不相干的文字。"""
import sys
from pathlib import Path

import ezdxf
import numpy as np

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from arrangelib import build as B                                             # noqa: E402
from coordinate_contract import contract, export_mesh                         # noqa: E402

FRAME_END = 79                               # 最后一个肋位号
SPACING = ((0, 20, 0.6), (20, 80, 0.5))      # 各段肋距：(起始肋位, 终止肋位（不含）, 米)
AFT, FORE = -1.0, 43.5                       # 船体在肋位 0 以后、以外的范围
HALF, B0, B1 = 4.8, 10.0, 38.0               # 平行中体的半宽和范围
STERN_HALF, BOW_HALF = 1.6, 0.3              # 尾端面、首尖的半宽
DECK, DECK_END, DECK_FLAT = 4.2, 4.8, (6.0, 36.0)   # 甲板高度：中段、两端、中段范围
INNER_BOTTOM = (0.9, 12.0, 40.0)             # 内底：(高度, x 起, x 止)
HOUSE = ((2.0, 8.0, 7.2, "住舱甲板"), (8.0, 11.0, 9.6, "驾驶甲板"))     # 上层建筑：(x 起, x 止, 顶高, 名称)
WALLS = (0, 4, 12, 23, 67, 79)               # 侧视图里从基线通到甲板的横向边界线（肋位）
NAMES = (("尾尖舱", 0, 4, 2.0), ("空舱", 4, 12, 1.5), ("机舱", 12, 23, 2.5), ("货舱", 23, 67, 3.0), ("首尖舱", 67, 79, 2.5),
         ("压载水舱\n(左.右)", 23, 67, 2.0))                            # (名称（可以有几行）, 左边的边界线, 右边的边界线, 第一行文字的高度)
HOLD = (14.0, 38.0, 3.2)                     # 货舱：(x 起, x 止, 半宽)
PLAN_WALLS = (12, 23, 67)                    # 俯视图里跨过整个船宽的横线（肋位）
HOLD_WALLS = (31, 41, 51, 61)                # 俯视图里只在货舱范围内的横线（肋位）
TEXT_H = 380.0                               # 字高（图纸单位；比例是每米 1000 个单位时）
GAP = 18.0                                   # 俯视图的中线在侧视图基线上方多少米


def frame_x(frame):
    """肋位 → x（米）：各段肋距沿肋位累加，头一段以前按头一段的肋距往外推。"""
    if frame < SPACING[0][0]:
        return SPACING[0][2] * (frame - SPACING[0][0])
    return sum(s * (min(frame, b) - a) for a, b, s in SPACING if frame > a)


def half_width(x):
    if x < B0:
        return STERN_HALF + (HALF - STERN_HALF) * max(0.0, min(1.0, (x - AFT) / (B0 - AFT)))
    if x > B1:
        return BOW_HALF + (HALF - BOW_HALF) * max(0.0, min(1.0, (FORE - x) / (FORE - B1)))
    return HALF


def deck_z(x):
    if DECK_FLAT[0] <= x <= DECK_FLAT[1]:
        return DECK
    if x < DECK_FLAT[0]:
        return DECK + (DECK_END - DECK) * (DECK_FLAT[0] - x) / (DECK_FLAT[0] - AFT)
    return DECK + (DECK_END - DECK) * (x - DECK_FLAT[1]) / (FORE - DECK_FLAT[1])


def hull_mesh(step=0.5):
    """封闭的合成船壳（船体坐标，米）：直壁、平底、甲板带首尾舷升，两端封平。"""
    xs = np.unique(np.concatenate([np.arange(AFT, FORE, step), [FORE]]))
    rings = [[(-half_width(float(x)), 0.0), (half_width(float(x)), 0.0), (half_width(float(x)), deck_z(float(x))), (-half_width(float(x)), deck_z(float(x)))] for x in xs]
    m = len(rings[0])
    v = [(float(x), p[0], p[1]) for x, r in zip(xs, rings) for p in r]
    f = []
    for i in range(len(xs) - 1):
        for j in range(m):
            a, b, c, d = i * m + j, i * m + (j + 1) % m, (i + 1) * m + (j + 1) % m, (i + 1) * m + j
            f += [(a, b, c), (a, c, d)]
    for j in range(1, m - 1):
        f.append((0, j + 1, j))
        f.append(((len(xs) - 1) * m, (len(xs) - 1) * m + j, (len(xs) - 1) * m + j + 1))
    mesh = B._solid(v, f)
    if mesh is None:
        raise RuntimeError("合成的船壳不闭合")
    return mesh


def write_hull(path):
    return export_mesh(Path(path), hull_mesh(), contract("vessel", [0.0, 0.0, 0.0]), mode="research")


def truth(scale=1000.0, origin=(0.0, 0.0), first_frame=0, mirror=False, gap=GAP, ticks="up", label_step=5):
    """真值：肋位表、各视图的坐标架（图纸坐标）、高度线、横向边界线、舱室名。"""
    sx = -1.0 if mirror else 1.0

    def X(x):                                                      # 船体坐标 x → 图纸坐标
        return origin[0] + sx * x * scale

    levels = [(INNER_BOTTOM[0], INNER_BOTTOM[1], INNER_BOTTOM[2], "内底板"), (DECK, DECK_FLAT[0], DECK_FLAT[1], "主甲板")]
    last = FRAME_END if ticks != "none" else FRAME_END - FRAME_END % label_step            # 没有刻度线时，最后一个标了数字的肋位以外没有位置
    return dict(scale=scale, frames=[[first_frame, 20, SPACING[0][2]], [20, last, SPACING[1][2]]], flip=mirror,
                views=dict(profile=[X(0.0), origin[1]], plan=[X(0.0), origin[1] + sx * gap * scale]),
                levels=sorted(levels + [(z, a, b, n) for a, b, z, n in HOUSE]),
                wall_frames=list(WALLS), names=[n[0] for n in NAMES], x0=-frame_x(first_frame) if first_frame < 0 else 0.0)


def write_drawing(path, scale=1000.0, origin=(0.0, 0.0), copies=1, ticks="up", notes=True, align="LEFT", first_frame=0, mirror=False,
                  distractors=True, dup_ticks=False, label_step=5, gap=GAP, mirror_text=False, axis_labels=True, drop_ticks=()):
    """画一张合成布置图。返回 {"truth": 真值（见 truth）, "handles": 关键实体的句柄}。各个开关是画法上的变体：
    scale 每米多少图纸单位；origin 侧视图基线上肋位 0 的图纸坐标；copies 整张图上下画几份；ticks 刻度线在轴线哪一侧（up 在视图里、
    down 在数字那一侧、none 不画）；notes 写不写肋距文字；align 数字文字的对齐；first_frame 数字从几号开始（负数是肋位 0 以后）；
    mirror 首朝左（整张图转 180 度）；distractors 标题栏和不相干的文字；dup_ticks 每根刻度线画两遍；label_step 每隔几肋标一个数字；
    mirror_text 文字都是镜像过的（插入点存在它自己的坐标系里，x 反号、拉伸方向朝下）；axis_labels 写不写 BL、CL；
    drop_ticks 俯视图那把尺上不画的刻度线（肋位号）。"""
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    h = TEXT_H * scale / 1000.0
    sx = -1.0 if mirror else 1.0
    handles = {}

    def P(x, y, plan=False):                                       # 船体坐标（米）→ 图纸坐标。首朝左时侧视图只是左右反过来（高度仍然向上），
        yd = origin[1] + dy + (sx * (gap + y) * scale if plan else y * scale)     # 俯视图是转了 180 度（中线在侧视图基线的另一侧）
        return (origin[0] + sx * x * scale, yd)

    def line(a, b, key=None):
        e = msp.add_line(a, b)
        if key:
            handles[key] = e.dxf.handle
        return e

    def text(t, at, key=None, anchor="left"):
        e = msp.add_text(t, dxfattribs={"height": h}).set_placement(at, align={"left": ezdxf.enums.TextEntityAlignment.LEFT,
                                                                               "center": ezdxf.enums.TextEntityAlignment.BOTTOM_CENTER}[anchor])
        if mirror_text:                                             # 镜像文字：文件里存的是它自己坐标系里的插入点（x 反号），拉伸方向朝下
            wid = len(t) * h * 0.62 if anchor == "left" else 0.0             # 镜像以后字从插入点往左伸：插入点放到原来那块字的右端，字还占原来的地方
            for attr in ("insert", "align_point"):
                if e.dxf.hasattr(attr):
                    setattr(e.dxf, attr, (-(at[0] + wid), at[1], 0.0))
            e.dxf.extrusion = (0.0, 0.0, -1.0)
        if key:
            handles[key] = e.dxf.handle
        return e

    def xshift(cx, n):                                              # 数字文字的插入点：写在它那一格刻度线的近旁（左对齐时字的中心在刻度线上，略偏一点）
        return cx if align == "center" else cx - 0.5 * len(str(n)) * 0.62 * h + 0.05 * h

    for copy in range(copies):
        dy = sx * copy * 30.0 * scale
        oy = origin[1] + dy
        x0, x1 = P(AFT - 5.0, 0)[0], P(FORE + 5.0, 0)[0]
        xa, xb = min(x0, x1), max(x0, x1)
        # ---- 侧视图：基线、肋位刻度、肋距文字
        line((xa, oy), (xb, oy), f"c{copy}_BL")
        if axis_labels:
            text("BL", (xa - 3 * h, oy + 0.2 * h), f"c{copy}_BLt")
            text("BL", (xb + 0.5 * h, oy + 0.2 * h))
        last = FRAME_END
        for n in range(first_frame, last + 1):
            cx = P(frame_x(n), 0)[0]
            if ticks != "none":
                d = 0.26 * h if ticks == "up" else -0.26 * h
                line((cx, oy), (cx, oy + d), f"c{copy}_t{n}")
                if dup_ticks:
                    line((cx, oy), (cx, oy + d))
            if n % label_step == 0:
                text(str(n), (xshift(cx, n), oy - 0.9 * h), f"c{copy}_n{n}", anchor="center" if align == "center" else "left")
        if notes:
            text("肋距s=600mm", (P(6.0, 0)[0], oy - 2.4 * h), f"c{copy}_s1")
            text("肋距s=500mm", (P(30.0, 0)[0], oy - 2.4 * h), f"c{copy}_s2")
        # ---- 侧视图：船体轮廓、内底线、甲板线、上层建筑、横向边界线、舱室名
        for a, b in ((AFT, DECK_FLAT[0]), (DECK_FLAT[1], FORE)):
            line(P(a, deck_z(a)), P(b, deck_z(b)), f"c{copy}_sheer{a}")   # 首尾的舷升
        line(P(DECK_FLAT[0], DECK), P(DECK_FLAT[1], DECK), f"c{copy}_deck")
        line(P(AFT, 0.0), P(AFT, deck_z(AFT)), f"c{copy}_stern")
        line(P(INNER_BOTTOM[1], INNER_BOTTOM[0]), P(INNER_BOTTOM[2], INNER_BOTTOM[0]), f"c{copy}_ib")
        text("内底板", P(25.0, INNER_BOTTOM[0] + 0.6 * h / scale), f"c{copy}_ibt")
        text("主甲板", P(20.0, DECK + 0.6 * h / scale), f"c{copy}_deckt")
        for k, (a, b, z, name) in enumerate(HOUSE):
            line(P(a, DECK), P(a, z), f"c{copy}_hw{k}a")
            line(P(b, DECK), P(b, z), f"c{copy}_hw{k}b")
            line(P(a, z), P(b, z), f"c{copy}_hr{k}")
            text(name, P(0.5 * (a + b), z + 0.6 * h / scale), f"c{copy}_ht{k}")
        for w in WALLS:
            line(P(frame_x(w), 0.0), P(frame_x(w), DECK), f"c{copy}_w{w}")
        for k, (name, a, b, z) in enumerate(NAMES):
            for j, part in enumerate(name.split("\n")):               # 多行的名字：下一行隔 1.3 个字高
                text(part, P(0.5 * (frame_x(a) + frame_x(b)), z - j * 1.3 * h / scale), f"c{copy}_name{k}" if j == 0 else f"c{copy}_name{k}_{j}")
        text("HP200x10", P(10.0, 1.0), f"c{copy}_mark")                         # 型材的规格：不是舱室名
        # ---- 俯视图：中线、肋位刻度、船体轮廓、货舱、横线
        cy = oy + sx * gap * scale
        line((xa, cy), (xb, cy), f"c{copy}_CL")
        if axis_labels:
            text("CL", (xa - 3 * h, cy + 0.2 * h), f"c{copy}_CLt")
            text("CL", (xb + 0.5 * h, cy + 0.2 * h))
        for n in range(first_frame, last + 1):
            cx = P(frame_x(n), 0)[0]
            if ticks != "none" and n not in drop_ticks:
                d = 0.26 * h if ticks == "up" else -0.26 * h
                line((cx, cy), (cx, cy + d), f"c{copy}_p{n}")
            if n % label_step == 0:
                text(str(n), (xshift(cx, n), cy - 0.9 * h), f"c{copy}_pn{n}", anchor="center" if align == "center" else "left")
        line(P(AFT, -STERN_HALF, True), P(AFT, STERN_HALF, True), f"c{copy}_transom")
        for side in (-1, 1):
            line(P(AFT, side * STERN_HALF, True), P(B0, side * HALF, True), f"c{copy}_st{side}")
            line(P(B0, side * HALF, True), P(B1, side * HALF, True), f"c{copy}_side{side}")
            line(P(B1, side * HALF, True), P(FORE, side * BOW_HALF, True), f"c{copy}_bow{side}")
        hx0, hx1, hh = HOLD
        line(P(hx0, -hh, True), P(hx1, -hh, True), f"c{copy}_h1")
        line(P(hx0, hh, True), P(hx1, hh, True), f"c{copy}_h2")
        line(P(hx0, -hh, True), P(hx0, hh, True), f"c{copy}_h3")
        line(P(hx1, -hh, True), P(hx1, hh, True), f"c{copy}_h4")
        text("货舱", P(0.5 * (hx0 + hx1), 0.0), f"c{copy}_holdt")
        for w in PLAN_WALLS:
            line(P(frame_x(w), -HALF, True), P(frame_x(w), HALF, True), f"c{copy}_pw{w}")
        for w in HOLD_WALLS:
            line(P(frame_x(w), -hh, True), P(frame_x(w), hh, True), f"c{copy}_hw{w}")
        text("锚机", P(41.0, 0.0, True), f"c{copy}_wind")
        text("舵机", P(-0.5, 0.0, True), f"c{copy}_steer")
    if distractors:                                                # 标题栏和不相干的文字
        cx, cy = xa + 2 * h, oy + (gap + 6.0 * sx) * scale
        for a, b in (((cx, cy), (cx + 30 * h, cy)), ((cx, cy), (cx, cy - 12 * h * sx)), ((cx + 30 * h, cy), (cx + 30 * h, cy - 12 * h * sx))):
            line(a, b)
        for k, t in enumerate(("总长 44.50m", "型宽 9.60m", "设计吃水 3.50m", "比例 1:100")):
            text(t, (cx + h, cy - (2.5 + 2.2 * k) * h * sx))
        for k, t in enumerate(("5", "10", "15")):                   # 表格里挨着写的三个数：不是肋位刻度
            text(t, (cx + 20 * h + k * 2.2 * h, cy - 2.5 * h * sx))
        text("禁止安装 WINCH2", (cx + h, cy - 12.5 * h * sx))
    doc.saveas(str(path))
    return dict(truth=truth(scale, origin, first_frame, mirror, gap, ticks, label_step), handles=handles)
