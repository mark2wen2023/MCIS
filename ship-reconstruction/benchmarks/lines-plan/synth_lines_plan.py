"""合成型线图发生器：参数化的船型 → 型值表＋三个视图的 DXF，外加解析真值。

用途：检验型线图整船路径（scripts/lines_plan.py）在没见过的船型、画法、单位、比例、旋转、镜像下对不对。
真值是解析的：每个横剖面的半宽随高度的变化写成“平底 → 舭部圆弧 → 直舷（或斜舷）→（折角）→ 甲板边线”，
各参数沿船长用幂函数从平行中体过渡到首尾；排水体积等真值由这些解析式直接积分，不经过被检验的流程。
不带任何真实船舶的尺度：各船型的参数都是随意取的圆整数。

坐标：x 自 0 号站（船尾垂线）向船首，y 自中线向舷侧，z 自基线向上，单位米；与船轴约定（右手系，Y 向左舷）一致。船体左右对称，半剖面的真值取在 y 为正的一侧。
用法：
  python benchmarks/lines-plan/synth_lines_plan.py --out <目录> [--case <名字>] [--style '<JSON>']
写出 <名字>.dxf 和 <名字>.truth.json（船型参数、画法和几项真值）。
"""
import argparse
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

import ezdxf
import numpy as np
from ezdxf.enums import TextEntityAlignment
from ezdxf.math import fit_points_to_cad_cv

SCHEMA = "synthetic-lines-plan/1"


@dataclass
class Form:
    """一条合成船型（米）。"""
    name: str
    L: float                                   # 垂线间长（0 号站到最后一站）
    B: float                                   # 型宽
    D: float                                   # 型深（平行中体处甲板边线的高度）
    n: int = 20                                # 站数（0…n）
    stations: list = field(default_factory=lambda: [0, 0.5, 1, 1.5, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20])
    wls: list = field(default_factory=lambda: [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0])        # 水线高度
    buttocks: list = field(default_factory=lambda: [1.0, 2.0, 3.0, 4.0])                        # 纵剖线半宽
    aft_body: float = 5.0                      # 平行中体后端所在站号
    fore_body: float = 15.0                    # 平行中体前端所在站号
    bow_overhang: float = 2.0                  # 首柱头在最后一站以前伸出多少米
    bilge: float = 0.5                         # 平行中体舭部半径
    camber: float = 0.2                        # 最大梁拱
    camber_law: bool = True                    # True：梁拱曲线全船同一条；False：每个剖面的梁拱一样大
    sheer_aft: float = 0.3                     # 0 号站处甲板边线比型深高出多少
    sheer_fwd: float = 0.5                     # 首柱头处甲板边线比型深高出多少
    stern_rise: float = 0.0                    # 0 号站处船底的抬高
    stern_bottom: float = 1.0                  # 0 号站处平底半宽占“型宽一半减舭部半径”的比例
    stern_deck: float = 1.0                    # 0 号站处甲板边线半宽占型宽一半的比例（1 = 方尾）
    stern_exp: float = 2.0                     # 船尾收窄的幂
    bow_bottom_exp: float = 2.0                # 首部平底收到中线的幂（越大收得越晚）
    bow_deck: float = 0.0                      # 首柱头处甲板边线半宽占型宽一半的比例（0 = 尖首）
    bow_deck_exp: float = 2.0                  # 首部甲板边线收窄的幂
    stem_head: float = 1.0                     # 首柱头顶点的高度占该处甲板边线高度的比例
    keel_exp: float = 2.0                      # 首柱抬升的幂
    knuckle_from: float = None                 # 从哪个站号起有折角（None：没有折角）；折角线从甲板边线处长出来
    knuckle_frac: float = 0.6                  # 折角高度占“甲板边线高减船底高”的比例（首柱头处）
    drafts: dict = field(default_factory=lambda: {"A": 2.6, "B": 2.8})
    density: float = 1.0                       # 密度（吨每立方米），只用来把体积换算成排水量；内河船的排水量通常按 1.000 算


class Hull:
    """Form 的解析表面：半宽 y(x, z)、纵剖高 z(x, y)、剖面折线、甲板面、排水体积、型值表。"""

    def __init__(self, f: Form):
        self.f = f
        self.dx = f.L / f.n
        self.x_tip = f.L + f.bow_overhang
        self.x_a, self.x_fo = f.aft_body * self.dx, f.fore_body * self.dx

    def _t(self, x):
        """x 处归一化的首、尾过渡参数（0 在平行中体里，1 在首柱头 / 0 号站）。"""
        # 过渡段长度为零时（平行中体一直通到首柱头或 0 号站）分母是零：按“没有过渡”处理，不出 nan
        tb = min(max((x - self.x_fo) / (self.x_tip - self.x_fo), 0.0), 1.0) if self.x_tip > self.x_fo else 0.0
        ts = min(max((self.x_a - x) / self.x_a, 0.0), 1.0) if self.x_a > 0 else 0.0
        return ts, tb

    def params(self, x):
        """x 处剖面的参数：船底高 zk、甲板边线高 zd、甲板边线半宽 yd、平底半宽 yb、舭部半径 rc、折角高度 hk（自船底量；没有折角是 None）。"""
        f = self.f
        ts, tb = self._t(x)
        zd = f.D + f.sheer_aft * ts ** 2 + f.sheer_fwd * tb ** 2
        zk = f.stern_rise * ts ** f.stern_exp + f.stem_head * zd * tb ** f.keel_exp
        half = f.B / 2
        yd = half * (1 - (1 - f.stern_deck) * ts ** f.stern_exp) * (1 - (1 - f.bow_deck) * tb ** f.bow_deck_exp)
        yb = (half - f.bilge) * (1 - (1 - f.stern_bottom) * ts ** f.stern_exp) * (1 - tb ** f.bow_bottom_exp)
        H = max(zd - zk, 0.0)
        rc = min(f.bilge, max(0.9 * (yd - yb), 0.0), 0.45 * H)
        hk = None
        if f.knuckle_from is not None and x > f.knuckle_from * self.dx:
            s = min((x - f.knuckle_from * self.dx) / (self.x_tip - f.knuckle_from * self.dx), 1.0)
            hk = H * (1 - (1 - f.knuckle_frac) * (3 * s ** 2 - 2 * s ** 3))       # 从甲板边线处平滑降到设计高度
        return zk, zd, yd, yb, rc, hk

    @staticmethod
    def _tangent(C, r, P):
        """从 P 向圆（圆心 C、半径 r）作切线，取靠下（离船底近）的那个切点。P 在圆里时返回 None。"""
        v = np.asarray(P, float) - C
        d = float(np.hypot(*v))
        if d <= r or r <= 0:
            return None
        a = math.acos(min(r / d, 1.0))
        base = math.atan2(v[1], v[0])
        cands = [C + r * np.array([math.cos(base + s * a), math.sin(base + s * a)]) for s in (1, -1)]
        return min(cands, key=lambda q: q[1])

    def _pieces(self, x, n_arc=41):
        """x 处半剖面的折线（局部坐标：y 自中线向外，h 自船底），自中线经平底、舭部到甲板边线。
    舭部是圆心在平底边线正上方、与平底相切的圆弧，一直走到与“切点 → 下一折点”那条直线相切为止。返回 (点, 圆弧的圆心角弧度, 参数)。"""
        zk, zd, yd, yb, rc, hk = self.params(x)
        H = zd - zk
        pr = (zk, zd, yd, yb, rc, hk)
        if H <= 1e-12:
            return np.array([[0.0, 0.0]]), None, pr
        knuckle = hk is not None and hk < H - 1e-9
        target = np.array([yd, hk]) if knuckle else np.array([yd, H])
        pts = [np.array([0.0, 0.0])]
        theta = None
        if yb > 1e-12:
            pts.append(np.array([yb, 0.0]))
        C = np.array([yb, rc])
        T = self._tangent(C, rc, target)
        if T is not None and T[1] > 1e-9:
            theta = math.atan2(T[1] - rc, T[0] - yb) + math.pi / 2          # 从船底切点（圆心正下方）转到切点 T 的圆心角
            a = np.linspace(-math.pi / 2, -math.pi / 2 + theta, n_arc)
            pts += [np.array([C[0] + rc * math.cos(t), C[1] + rc * math.sin(t)]) for t in a[1:]]
        pts.append(target)
        if knuckle:
            pts.append(np.array([yd, H]))
        return np.array(pts), theta, pr

    def section(self, x, n=600):
        """x 处 y 为正一侧的半剖面（船体坐标 (y, z)），自中线的船底点到甲板边线，按围长等分取样。首柱头处剖面退化成一个点。"""
        P, _, (zk, zd, yd, yb, rc, hk) = self._pieces(x)
        if len(P) < 2:
            return np.array([[0.0, zk]])
        seg = np.vstack([P[:1], P[1:][np.hypot(*np.diff(P, axis=0).T) > 1e-12]])
        u = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(seg, axis=0).T))])
        t = np.linspace(0, u[-1], n)
        return np.column_stack([np.interp(t, u, seg[:, 0]), zk + np.interp(t, u, seg[:, 1])])

    def y_of(self, x, z):
        """半宽 y(x, z)；z 不在这一站的剖面上返回 nan。"""
        P, _, (zk, zd, yd, yb, rc, hk) = self._pieces(x, 81)
        if len(P) < 2:
            return np.nan
        return float(np.interp(np.asarray(z, float) - zk, P[:, 1], P[:, 0], left=np.nan, right=np.nan))

    def z_of(self, x, y):
        """纵剖高 z(x, y)；这个半宽超出甲板边线返回 nan。"""
        P, _, (zk, zd, yd, yb, rc, hk) = self._pieces(x, 81)
        if len(P) < 2 or y > P[:, 0].max() + 1e-12:
            return np.nan
        return zk + float(np.interp(y, P[:, 0], P[:, 1]))

    def knuckle_z(self, x):
        zk, zd, yd, yb, rc, hk = self.params(x)
        return None if hk is None else zk + hk

    def deck_z(self, x, y):
        """甲板面在 (x, y) 处的高度（含梁拱）。"""
        f = self.f
        zk, zd, yd, yb, rc, hk = self.params(x)
        if yd <= 1e-12:
            return zd
        c = f.camber * (yd / (f.B / 2)) ** 2 if f.camber_law else f.camber
        return zd + c * (1 - (min(abs(y), yd) / yd) ** 2)

    def volume(self, draft=None, camber=False, nx=3000, nz=200):
        """排水体积（立方米）、水线面面积、浮心纵向和垂向位置（船体坐标，米）。对 y(x, z) 数值积分，不经过被检验的流程。
        draft 是吃水；None 表示一直积到甲板边线。camber 打开时再加上甲板边线以上梁拱那一层（算整个封闭体积用）。"""
        f = self.f
        xs = np.linspace(0.0, self.x_tip, nx)
        rows = []
        for x in xs:
            zk, zd, yd, yb, rc, hk = self.params(x)
            top = zd if draft is None else min(draft, zd)
            P, _, _ = self._pieces(x, 81)
            if top - zk <= 1e-9 or len(P) < 2:
                rows.append((x, 0.0, 0.0, 0.0, 0.0))
                continue
            zs = np.linspace(zk, top, nz)
            ys = np.interp(zs - zk, P[:, 1], P[:, 0], left=np.nan, right=np.nan)
            if not np.isfinite(ys).any():
                rows.append((x, 0.0, 0.0, 0.0, 0.0))
                continue
            ys[~np.isfinite(ys)] = 0.0
            a = 2 * float(np.trapezoid(ys, zs))
            m1 = 2 * float(np.trapezoid(ys * zs, zs))
            if camber and draft is None:                       # 梁拱是抛物线：这一层的面积是 (4/3)·梁拱·半宽
                c = f.camber * (yd / (f.B / 2)) ** 2 if f.camber_law else f.camber
                a += 4.0 / 3.0 * c * yd
                m1 += 4.0 / 3.0 * c * yd * zd
            rows.append((x, a, m1, 2 * float(ys[-1]), 1.0))
        R = np.array(rows)
        vol = float(np.trapezoid(R[:, 1], xs))
        return dict(volume_m3=vol, waterplane_m2=float(np.trapezoid(R[:, 3], xs)) if draft is not None else None,
                    lcb_m=float(np.trapezoid(R[:, 1] * xs, xs) / vol), vcb_m=float(np.trapezoid(R[:, 2], xs) / vol))

    def table(self):
        """型值表的真值：每个站号一行。None 表示这一站没有这个点（图上画斜线）。"""
        rows = []
        for s in self.f.stations:
            x = s * self.dx
            zk, zd, yd, yb, rc, hk = self.params(x)
            row = dict(station=s, bl=(yb if zk <= 1e-9 and yb > 1e-9 else None), deck_y=yd, bottom=zk, deck_z=zd, wl={}, buttock={})
            for z in self.f.wls:
                y = self.y_of(x, z)
                row["wl"][z] = y if np.isfinite(y) and y > 1e-9 else None
            for y in self.f.buttocks:
                z = self.z_of(x, y)
                row["buttock"][y] = z if np.isfinite(z) else None
            rows.append(row)
        return rows


# ---------------- 画图 ----------------

DEFAULT_STYLE = dict(
    units_per_m=1000.0,        # 每米多少图纸单位（1000 = 1:1 的毫米图；20 = 1:50 的毫米图）
    insunits=4,                # DXF 头 $INSUNITS：4 毫米、6 米、0 无
    rot=0,                     # 整张图转多少度
    mirror=False,              # 左右镜像
    shift=(5000.0, 5000.0),    # 整张图平移多少图纸单位
    text_m=0.35,               # 文字高（按 1:1 的米）
    curve="spline",            # spline（带控制点的样条）/ fit_only（只有拟合点的样，LibreDWG 那一种转换件）/ polyline
    fit_points=14,             # 每条曲线用多少个点
    split=True,                # 水线、平底边线分船尾、船首两段画，平行中体那一段不画
    table_quantum=0.001,       # 型值表数字的最小单位（米）：0.001 毫米整数，0.01 厘米整数，0.1 分米整数
    table_decimals=None,       # None：数字写成多少个最小单位；3：写成带三位小数的米
    blank=None,                 # 留空的含义："above" 与上一行相同（“同上”）/ None 不留空
    deck_center=False,          # 纵剖面图里画甲板中线（甲板在中线处的高度，含梁拱）
    slash=True,                # 没有这个点的格画斜线；False 时留空（留空的含义就乱了，是一种异常画法）
    drop_row_lines=(),         # 抽掉哪几根行线（行线不全的画法；行线自上而下编号，0 是顶边）
    one_text=False,            # “站距:3.5m” 写成一个文字；False 时项目和数值是两个文字
    label_units=True,          # 说明文字里写单位
    bigfont_escape=False,      # 汉字写成大字体转义（ODA 那一种转换件）
    text_style=None,           # 文字的字样（DXF 的文字样式）：None 用缺省样式；"narrow" 窄体（宽度因子 0.6）加 20 度倾斜
    text_entity="text",        # 文字用什么实体写："text" 单行文字（TEXT）；"mtext" 多行文字（MTEXT），说明文字和表格里都是
    cell_align="MIDDLE_CENTER",  # 表格里文字的对齐方式（真实图纸常见居中，也有左下对齐的）；说明文字照旧左下对齐
    body_stations="default",   # 横剖线图里画哪些站号的剖面："default" / "all" / 站号列表
    bilge_evidence="arc",      # 舭部半径的依据：arc（横剖面图里另画的圆弧）/ rdim（半径标注）/ none（没有依据）
    noise_mm=0.0,              # 曲线取样点上的随机偏差（毫米，1:1），模拟画图误差
    seed=1,
    dxfversion="R2013",
    grid=False,                 # 三个视图的格子线都画出来并标注（站号、水线、纵剖线、中线、基线），甲板边线贴着标注
    deck_same=False,            # 型值表里甲板边线的半宽、高度两列都叫“主甲板边线”（真实图纸的写法），靠跨格表头区分
    stop_at_knuckle=False,      # 有折角的站，剖面画到折角线为止（真实图纸的画法），折角到甲板边线那一段不画
    table_transposed=False,     # 转置的型值表：站号沿一行（每列一个站号），项目沿一列，跨行的表头在左边的合并格里
    headers="zh",               # 型值表表头和说明文字的语言："zh" 中文；"en" 英文
    table_lines=True,           # 型值表画不画行线、列线（False：无框表，只有文字和斜线）
    table_x=False,              # 型值表里另有一列（转置的表是站号行下面的一行）“纵向位置(m)”：每站的纵向位置。站号和纵向坐标并存，纵向坐标不当站号。
                                #   True 按米写；"nonuniform" 把 10 号站的数改掉 1 米（和站号不成等距）；数字是把米数乘上它（1000：写成了毫米数，表头还写 (m)）
    wl_headers="number",        # 水线表头的写法："number" 是“500WL”；"compound" 是“WL1 0.500m”（水线编号和带单位的高度写在一起）
    table_deck=True,            # 型值表里写不写甲板边线的两列（半宽、高度）。False：只给各条水线、平底边线、船底和纵剖线（Issue #109 那一类表）
    plan_drop=0.0,            # 半宽水线图的中线再往下挪这么多倍型宽（另一侧也要画线时给它让地方；平面图和纵剖面图挤在一起时另一侧的线会压到纵剖面图上）
    port=None,                # 半宽水线图另一侧（左舷）画不画线：None 不画（通行的半宽画法）；"mirror" 画，和这一侧逐点镜像；"asym" 画，可是从舯往首越走越窄（最窄处窄 12%，船尾一半完全相同）
    asym_note=False,          # 图上写一句“左右舷线型不同”（明确的非对称注记）
    side_note=False,          # 图上只写了舷别（“右舷”），没有说两边不一样
)


def _esc(s):
    """汉字写成大字体转义：\\M+5 加这个字的 GBK 编码（四位十六进制）。"""
    out = []
    for ch in s:
        try:
            out.append(ch if ch.isascii() else "\\M+5" + ch.encode("gbk").hex().upper())
        except UnicodeEncodeError:
            out.append(ch)
    return "".join(out)


class Sheet:
    """一张图的 DXF：先在“米”里摆图面，再按比例、镜像、旋转、平移变成图纸坐标。"""

    def __init__(self, style):
        self.st = style
        self.doc = ezdxf.new(style["dxfversion"])
        self.doc.units = style["insunits"] or 0
        self.doc.header["$INSUNITS"] = style["insunits"] or 0
        self.msp = self.doc.modelspace()
        self.u = style["units_per_m"]
        self.h = style["text_m"] * self.u
        if style.get("text_style") == "narrow":
            narrow = self.doc.styles.add("NARROW", font="arial.ttf")
            narrow.dxf.width, narrow.dxf.oblique = 0.6, 20.0

    def P(self, x, y):
        s = self.st
        x = -x if s["mirror"] else x
        a = math.radians(s["rot"])
        return ((x * math.cos(a) - y * math.sin(a)) * self.u + s["shift"][0], (x * math.sin(a) + y * math.cos(a)) * self.u + s["shift"][1])

    def _ang(self, a):
        return (180.0 - a if self.st["mirror"] else a) + self.st["rot"]

    def line(self, a, b):
        self.msp.add_line(self.P(*a), self.P(*b))

    def polyline(self, pts, closed=False):
        self.msp.add_lwpolyline([self.P(*p) for p in pts], close=closed)

    def curve(self, pts):
        """一条平面曲线：样条（带控制点）、只有拟合点的样条，或多段线。"""
        q = [self.P(*p) for p in pts]
        if self.st["curve"] == "polyline":
            self.msp.add_lwpolyline(q)
            return
        sp = self.msp.add_spline()
        sp.dxf.degree = 3
        if self.st["curve"] == "spline":                      # 带控制点：过这些点的插值样条（ODA 那一种转换件）
            sp.apply_construction_tool(fit_points_to_cad_cv(q))      # 与常见 CAD 软件一致的全局插值
        else:                                                # 只有拟合点，没有控制点
                sp.fit_points = q                                      # 拟合点是实体上的属性，不在 dxf 命名空间里

    def arc(self, center_m, r_m, a0, a1):
        a0, a1 = self._ang(a0), self._ang(a1)
        if self.st["mirror"]:
            a0, a1 = a1, a0
        self.msp.add_arc(center=self.P(*center_m), radius=r_m * self.u, start_angle=a0, end_angle=a1)

    def text(self, s, at, h=None, align="LEFT"):
        """写一个文字。表格子里的文字按画法的 cell_align 对齐：位置给的是格子的中心，换成锚点在左下（或左上）时往左下（左上）挪到格子里面。"""
        h = h or self.h
        if align == "MIDDLE_CENTER":                           # 表格子里的文字（给的位置是格子中心）
            align = self.st.get("cell_align") or "MIDDLE_CENTER"
            if align == "LEFT":
                at = (at[0] - 0.6, at[1] - 0.3)                # 格子宽 1.5、高 0.9 米：左下角留 0.15 米
        s = _esc(s) if self.st["bigfont_escape"] else s
        attribs = {"rotation": self.st["rot"]}
        if self.st.get("text_style") == "narrow":
            attribs["style"] = "NARROW"
        if self.st.get("text_entity") == "mtext":
            if align == "LEFT" and at is not None and self.st.get("cell_align") == "LEFT":
                at = (at[0], at[1] + 0.3 + 0.3 * h / max(self.h, 1e-9))   # 多行文字的锚点在左上：左下对齐的格子再挪回上面一点
            m = self.msp.add_mtext(s, dxfattribs=dict(attribs, char_height=h))
            m.set_location(self.P(*at), rotation=self.st["rot"])
            return
        self.msp.add_text(s, dxfattribs=dict(attribs, height=h)).set_placement(self.P(*at), align=TextEntityAlignment[align])

    def radius_dim(self, center_m, r_m, text):
        d = self.msp.add_radius_dim(center=self.P(*center_m), radius=r_m * self.u, angle=45 + self.st["rot"],
                                    location=self.P(center_m[0] + r_m * 0.8, center_m[1] + r_m * 0.8), text=text, dimstyle="EZDXF")
        d.render()


def curve_pts(x0, x1, fn, n, noise=0.0, rng=None, must=(), chord=0.004):
    """x 从 x0 到 x1 取一条曲线（fn(x) → (值, 任意)）上画曲线用的点：先按 n 个点取（两端密、中间疏），must 里的位置及其前后渐近的点也取上，
    再在弯得厉害的地方加密，直到相邻两点之间的弦离曲线不超过 chord（米）。首尾两点必取；取不到（nan）的点不要。"""
    t = 0.5 - 0.5 * np.cos(np.pi * np.linspace(0, 1, n))
    xs = {float(x0), float(x1)} | {float(x0 + q * (x1 - x0)) for q in t}
    for m in must:
        xs |= {float(m)} | {float(m + s * q) for q in NEAR for s in (1, -1)}
    xs = sorted(x for x in xs if x0 <= x <= x1)
    fine = np.linspace(x0, x1, 800)
    V = np.array([fn(float(x))[0] for x in fine], float)
    val = lambda x: fn(float(x))[0]

    def dev(a, b):                                                # a、b 之间的密采样点离弦的最大距离
        m = (fine > a) & (fine < b) & np.isfinite(V)
        va, vb = val(a), val(b)
        if not m.any() or not (np.isfinite(va) and np.isfinite(vb)):
            return 0.0
        return float(np.abs(V[m] - (va + (vb - va) * (fine[m] - a) / (b - a))).max())

    stack = [(a, b) for a, b in zip(xs, xs[1:])]
    while stack:
        a, b = stack.pop()
        if b - a > 0.002 * max(x1 - x0, 1e-9) and dev(a, b) > chord:
            m = 0.5 * (a + b)
            xs.append(m)
            stack += [(a, m), (m, b)]
    pts = []
    for x in sorted(xs):
        y, z = fn(float(x))
        if np.isfinite(y) and np.isfinite(z):
            pts.append((float(x), float(y), float(z)))
    if noise and len(pts) > 2:
        P = np.array(pts)
        d = np.gradient(P[:, 1:], axis=0)
        nrm = np.column_stack([-d[:, 1], d[:, 0]])
        nrm /= np.maximum(np.linalg.norm(nrm, axis=1), 1e-12)[:, None]
        P[1:-1, 1:] += nrm[1:-1] * rng.normal(0, noise / 1000.0, len(P) - 2)[:, None]
        pts = [tuple(p) for p in P]
    return pts


def extent(fn, x_tip, n=6000):
    """fn(x) 有限且不为 0 的 x 范围：船体上一条线从哪里到哪里；哪里都没有返回 None。"""
    xs = np.linspace(0.0, x_tip, n)
    v = np.array([fn(x) for x in xs], float)
    ok = np.isfinite(v) & (np.abs(v) > 1e-9)
    return (float(xs[np.argmax(ok)]), float(xs[len(ok) - 1 - np.argmax(ok[::-1])])) if ok.any() else None


def _pieces_of(hull, fn, st):
    """一条纵向的线分几段画：split 时留出平行中体那一段不画。"""
    e = extent(fn, hull.x_tip)
    if e is None:
        return []
    out = [(e[0], hull.x_a + 0.6 * hull.dx), (hull.x_fo - 0.6 * hull.dx, e[1])] if st["split"] else [e]
    return [(a, b) for a, b in out if b - a > 0.05 * hull.dx]


def _body_stations(f, st):
    if isinstance(st["body_stations"], (list, tuple)):
        return [float(s) for s in st["body_stations"]]
    if st["body_stations"] == "all":
        return [float(s) for s in f.stations]
    mid = f.n / 2
    return [float(s) for s in f.stations if s <= 6 or s >= f.n - 5 or s in (mid - 1, mid, mid + 1)]


def _bilge_arc(sh, hull, x, xb, sg):
    """横剖面图里另画的一小段舭部圆弧（ARC 图元）：半径就是舭部半径的依据。"""
    _, theta, (zk, zd, yd, yb, rc, hk) = hull._pieces(x)
    if theta is None:
        return
    C = (xb + sg * yb, zk + rc)
    if sg > 0:
        sh.arc(C, rc, -90.0, math.degrees(theta) - 90.0)
    else:
        sh.arc(C, rc, 270.0 - math.degrees(theta), 270.0)


NEAR = (0.02, 0.06, 0.15)       # 折点前后渐近的点到折点的距离（米）


def _straight_points(S, spacing):
    """一段由几条直线段连成的折线 S（每个顶点都是折点）上画曲线用的点：每段按不超过 spacing 均匀取点，每个折点前后再各加几个渐近的点。
    样条过这些点才会在折点以前是直的、到折点才拐弯（折点以前最后一个点离得远，样条就提前弯出去，把折点切成圆角）。"""
    pts = [S[0]]
    for a, b in zip(S, S[1:]):
        L = float(np.hypot(*(b - a)))
        if L <= 1e-12:
            continue
        d = (b - a) / L
        n = max(2, int(math.ceil(L / spacing)))
        t = sorted({*(j * L / n for j in range(1, n))}                                 # 均匀
                   | {*(q for q in NEAR if q < 0.3 * L)} | {*(L - q for q in NEAR if q < 0.3 * L)})   # 两头渐近
        pts += [a + q * d for q in t]
        pts.append(b)
    return pts


def _section_points(hull, x, k):
    """剖面上画曲线用的点：折点（平底边线、圆弧终点、折角、甲板边线）都有，圆弧上每 7.5 度一个，直段上按围长大体均匀（至多 k 份）、
    折点前后各有几个渐近的点。样条过这些点才不会在舭部鼓出去、陷下去，也不会把平底边线切成圆角。"""
    zk, zd, yd, yb, rc, hk = hull.params(x)
    spans = max(1, int(math.ceil(math.degrees(hull._pieces(x, 2)[1] or 0.0) / 7.5)))
    P, theta, pr = hull._pieces(x, 4 * spans + 1)
    if len(P) < 3:
        return P
    Q = np.vstack([P[:1], P[1:][np.hypot(*np.diff(P, axis=0).T) > 1e-12]])
    g = float(np.sum(np.hypot(*np.diff(Q, axis=0).T)))
    spacing = max(g / max(k - 1, 1), 0.05)
    i0 = 1 if pr[3] > 1e-12 else 0                                    # 圆弧的起点：平底边线（没有平底就是中线的船底点）
    if theta is not None and theta > 1e-9:
        i1 = i0 + 4 * spans                                           # 圆弧的终点（切点）
        pts = _straight_points(Q[:i0 + 1], spacing) + [Q[i0 + 4 * m] for m in range(1, spans + 1)] + _straight_points(Q[i1:], spacing)
    else:
        pts = _straight_points(Q, spacing)
    pts = np.array(pts)
    keep = np.concatenate([[True], np.hypot(*np.diff(pts, axis=0).T) > 1e-4])
    return np.column_stack([pts[keep][:, 0], zk + pts[keep][:, 1]])


def draw(hull: Hull, style=None):
    """画一张型线图，返回 (ezdxf 文档, 图面布置, 实际用的画法)。"""
    f = hull.f
    st = dict(DEFAULT_STYLE, **(style or {}))
    rng = np.random.default_rng(st["seed"])
    sh = Sheet(st)
    st["_arc_points"] = 41
    dx, tip = hull.dx, hull.x_tip
    b2 = f.B / 2
    zmax = f.D + max(f.sheer_aft, f.sheer_fwd) + f.camber + 0.5
    yc = -(0.4 * f.D + 1.0) - st.get("plan_drop", 0.0) * f.B    # 半宽水线图的中线在基线以下这么多（另一侧也要画线时再往下挪）
    y_lo = yc - b2 - 0.25 * f.B
    x_left, x_right = -0.12 * f.L, tip + 0.08 * f.L
    xb = x_right + 0.3 * f.B + b2 + 0.6                      # 横剖线图的中线：紧挨在纵剖面图右边（船尾站在左半，船首站在右半）
    noise, nfit = st["noise_mm"], st["fit_points"]
    par = hull.params
    kinks = [hull.x_a, hull.x_fo]                                 # 平行中体两头：曲线在这里从直的变成弯的，前后要有拟合点
    # ---- 站线格：贯穿两个视图的长竖线 ----
    for s in f.stations:
        sh.line((s * dx, y_lo), (s * dx, zmax + 0.3 * f.D))
    # ---- 纵剖面图（基线 y=0） ----
    sh.line((x_left, 0.0), (x_right, 0.0))
    keel = curve_pts(0.0, tip, lambda x: (par(x)[0], 0.0), max(nfit, 24), noise, rng, must=kinks)
    sh.curve([(p[0], p[1]) for p in keel])                                                    # 船底线（含首柱）
    sh.curve([(p[0], p[1]) for p in curve_pts(0.0, tip, lambda x: (par(x)[1], 0.0), max(nfit, 18), noise, rng, must=kinks)])   # 甲板边线高度
    if st["deck_center"]:                                       # 甲板中线：比甲板边线高出梁拱（梁拱曲线全船同一条时，剖面越窄高出的越少）
        sh.curve([(p[0], p[1]) for p in curve_pts(0.0, tip, lambda x: (hull.deck_z(x, 0.0), 0.0), max(nfit, 18), noise, rng, must=kinks)])
        sh.text("甲板中线", (0.45 * tip, hull.deck_z(0.45 * tip, 0.0) + 0.6))
    for yb in f.buttocks:
        for a, b in _pieces_of(hull, lambda x, yb=yb: hull.z_of(x, yb), st):
            sh.curve([(p[0], p[1]) for p in curve_pts(a, b, lambda x, yb=yb: (hull.z_of(x, yb), 0.0), nfit, noise, rng, must=kinks)])
    sh.line((0.0, par(0.0)[0]), (0.0, par(0.0)[1]))                                          # 船尾端线（方尾）
    if f.knuckle_from is not None:
        kx0 = f.knuckle_from * dx
        kn = [(p[0], p[1]) for p in curve_pts(kx0, tip, lambda x: (hull.knuckle_z(x) if hull.knuckle_z(x) is not None else par(x)[1], 0.0), 24, noise, rng, must=kinks)]   # 折角线从甲板边线处长出来：起点处取甲板边线高度
        sh.curve(kn)
        km = kn[len(kn) // 2]
        sh.text("折角线", (km[0] - 1.2, km[1] + 0.3 * f.D))
    # ---- 半宽水线图（中线 y=yc，半宽向下画） ----
    sh.line((x_left, yc), (x_right, yc))
    for z in f.wls:
        for a, b in _pieces_of(hull, lambda x, z=z: hull.y_of(x, z), st):
            sh.curve([(p[0], yc - p[1]) for p in curve_pts(a, b, lambda x, z=z: (hull.y_of(x, z), 0.0), nfit, noise, rng, must=kinks)])
    for a, b in _pieces_of(hull, lambda x: par(x)[3] if par(x)[0] <= 1e-9 else np.nan, st):   # 平底边线
        sh.curve([(p[0], yc - p[1]) for p in curve_pts(a, b, lambda x: (par(x)[3], 0.0), nfit, noise, rng, must=kinks)])
    sh.curve([(p[0], yc - p[1]) for p in curve_pts(0.0, tip, lambda x: (par(x)[2], 0.0), max(nfit, 18), noise, rng, must=kinks)])   # 甲板边线
    sh.line((0.0, yc), (0.0, yc - par(0.0)[2]))                                              # 船尾端线
    if par(tip)[2] > 1e-9:
        sh.line((tip, yc), (tip, yc - par(tip)[2]))                                          # 首端横线（首柱头处甲板边线还有宽度）
    if st["port"]:                                                                           # 另一侧（T33 的测试图）："mirror" 逐点镜像；"asym" 从舯往首收窄，船尾一半和这一侧相同
        mid = 0.5 * tip
        port_y = lambda y, x: y if st["port"] == "mirror" else y * (1.0 - 0.12 * min(max((x - mid) / (tip - mid), 0.0), 1.0))
        for z in f.wls:
            for a, b in _pieces_of(hull, lambda x, z=z: hull.y_of(x, z), st):
                sh.curve([(p[0], yc + port_y(p[1], p[0])) for p in curve_pts(a, b, lambda x, z=z: (hull.y_of(x, z), 0.0), nfit, noise, rng, must=kinks)])
        for a, b in _pieces_of(hull, lambda x: par(x)[3] if par(x)[0] <= 1e-9 else np.nan, st):
            sh.curve([(p[0], yc + port_y(p[1], p[0])) for p in curve_pts(a, b, lambda x: (par(x)[3], 0.0), nfit, noise, rng, must=kinks)])
        sh.curve([(p[0], yc + port_y(p[1], p[0])) for p in curve_pts(0.0, tip, lambda x: (par(x)[2], 0.0), max(nfit, 18), noise, rng, must=kinks)])
    if st["asym_note"]:
        sh.text("左右舷线型不同，以图为准", (0.5 * tip, yc + 0.12 * f.B))
    if st["side_note"]:
        sh.text("右舷", (0.1 * tip, yc - 0.12 * f.B))
    # ---- 横剖线图（中线 x=xb，基线 y=0；船尾站在左半，船首站在右半） ----
    sh.line((xb, -0.25 * f.D), (xb, zmax))
    sh.line((xb - b2 - 0.3 * f.B, 0.0), (xb + b2 + 0.3 * f.B, 0.0))
    drawn = _body_stations(f, st)
    for s in drawn:
        sg = -1 if s <= f.n / 2 else 1                      # 船尾站在左半，船首站在右半
        pts = _section_points(hull, s * dx, max(nfit, 22))
        if st["stop_at_knuckle"] and f.knuckle_from is not None and s * dx > f.knuckle_from * dx:
            zk_ = hull.knuckle_z(s * dx)
            yk_ = float(np.interp(zk_, pts[:, 1], pts[:, 0]))
            pts = np.vstack([pts[pts[:, 1] < zk_ - 1e-9], [yk_, zk_]])
        if noise:                                           # 画图误差：沿剖面法向的随机偏差，两端的点不动
            d = np.gradient(pts, axis=0)
            nrm = np.column_stack([-d[:, 1], d[:, 0]])
            nrm /= np.maximum(np.linalg.norm(nrm, axis=1), 1e-12)[:, None]
            pts = pts + nrm * rng.normal(0, noise / 1000.0, len(pts))[:, None] * np.r_[0, np.ones(len(pts) - 2), 0][:, None]
        sh.curve([(xb + sg * y, z) for y, z in pts])
        if st["bilge_evidence"] == "arc" and s in (min(drawn), f.n / 2, max(drawn)):
            _bilge_arc(sh, hull, s * dx, xb, sg)
    if st["grid"]:
        _grid(sh, hull, st, x_left, x_right, xb, b2, zmax, yc)
    if st["bilge_evidence"] == "rdim":
        zk, zd, yd, yb, rc, hk = par(f.n / 2 * dx)
        sh.radius_dim((xb + yb + rc, zk + rc), rc, f"R{rc * 1000:g}")
    # ---- 型值表、说明、图名、边框 ----
    cols = 1 + 1 + len(f.wls) + 1 + 1 + len(f.buttocks) + 1
    cw, rh = 1.5, 0.9
    tx0 = min(x_left, xb - b2 - 0.3 * f.B - 1.0 - cols * cw)
    t_top = y_lo - 1.5
    _table(sh, hull, st, tx0, t_top, cw, rh)
    table_rows = len(f.stations) + 2 if not st["table_transposed"] else len(_items(st, f)) + 1   # 表的上边框到下边框占几条行距：正着画的表一行一个站号，转置的表一行一个项目
    t_bot = t_top - max(len(f.stations) + 2, table_rows) * rh                                 # 图框的底边在表以下（站少、项目多的转置表比按站数算的高）
    _notes(sh, hull, st, x=xb + b2 + 0.6 * f.B, y=zmax - 0.6)
    sh.text("型线图", (tip * 0.35, zmax + 0.6 * f.D), h=sh.h * 2.2)
    sh.polyline([(tx0 - 1.0, t_bot - 1.0), (xb + b2 + 4.5 * f.B, t_bot - 1.0), (xb + b2 + 4.5 * f.B, zmax + 1.2 * f.D), (tx0 - 1.0, zmax + 1.2 * f.D)], closed=True)
    layout = dict(station_lines=dict(y_lo=y_lo, y_hi=zmax + 0.3 * f.D), profile_baseline_y=0.0, plan_centerline_y=yc,
                  body_centerline_x=xb, body_baseline_y=0.0, drawn_stations=drawn)
    return sh.doc, layout, st


def _grid(sh, hull, st, x_left, x_right, xb, b2, zmax, yc):
    """三个视图的格子线都画出来并标注：站号写在纵剖面图基线与半宽水线图中线之间的一排上；水线（“500WL”）、基线（“BL”）、
    纵剖线（“1000剖”）、中线（“CL”）贴在各自的线上。纵剖面图的甲板边线上贴一条“主甲板边线”的标注。"""
    f = hull.f
    tm, e = st["text_m"], 0.12 * st["text_m"]
    for s in f.stations:
        sh.text(f"{s:g}", (s * hull.dx, 0.55 * yc), align="MIDDLE_CENTER")
    sh.text("BL", (x_left + 0.1, e))
    for z in f.wls:
        sh.line((x_left, z), (x_right, z))
        sh.text(f"{z * 1000:g}WL", (x_left + 0.1, z + e))
    sh.text("CL", (x_left + 0.1, yc + e))
    for yb in f.buttocks:
        sh.line((x_left, yc - yb), (x_right, yc - yb))
        sh.text(f"{yb * 1000:g}剖", (x_left + 0.1, yc - yb + e))
    xl = xb - b2 - 0.3 * f.B
    sh.text("BL", (xl + 0.1, e))
    for z in f.wls:
        sh.line((xl, z), (xb + b2 + 0.3 * f.B, z))
        sh.text(f"{z * 1000:g}WL", (xl + 0.1, z + e))
    sh.text("CL", (xb + e, zmax - 0.3))
    for yb in f.buttocks:
        for sg in (1, -1):
            sh.line((xb + sg * yb, -0.25 * f.D), (xb + sg * yb, zmax))
        sh.text(f"{yb * 1000:g}剖", (xb + yb + e, zmax - 0.3))
    x = 0.5 * hull.x_a if hull.x_a > 0 else 0.3 * hull.x_tip
    sh.text("主甲板边线", (x, hull.deck_z(x, b2) + 0.12 * tm))


def x_text(station, dx, how):
    """“纵向位置”那一列（行）里的数（见 DEFAULT_STYLE 的 table_x）。"""
    v = station * dx
    if how == "nonuniform" and station == 10:
        v += 1.0
    elif isinstance(how, (int, float)):
        v *= how
    return f"{v:.3f}"


def _items(st, f):
    """型值表的项目（含义, 参数, 表头文字）。英文表头里甲板边线的半宽、高度两列同名，靠跨格的“Half breadth / Height”区分。"""
    en = st["headers"] == "en"
    deck_z_name = "Main deck" if en else ("主甲板边线" if st["deck_same"] else "甲板边线")
    deck_y_name = "Main deck" if en else "主甲板边线"
    wl_name = (lambda i, z: f"WL{i} {z:.3f}m") if st.get("wl_headers") == "compound" else (lambda i, z: f"{z * 1000:g}WL")
    return [("bl", None, "BL")] + [("wl", z, wl_name(i, z)) for i, z in enumerate(f.wls)] + ([("deck_y", None, deck_y_name)] if st["table_deck"] else []) \
        + [("bottom", None, "Keel" if en else "船底")] + [("buttock", y, f"B{y * 1000:g}" if en else f"{y * 1000:g}剖") for y in f.buttocks] \
        + ([("deck_z", None, deck_z_name)] if st["table_deck"] else [])


def _half_breadth_items(items):
    """型值表里属于“半宽值”一组的项目数（平底边线、各条水线，有甲板边线时加上甲板边线半宽）。"""
    return sum(1 for role, _, _ in items if role in ("bl", "wl", "deck_y"))


def _table(sh, hull, st, x0, y_top, cw, rh):
    """型值表：站号沿行（每行一个站号，0 号站在最上面），项目沿列。上面两行是表头：第一行是跨格的“半宽值”“高度值”，第二行是项目名。"""
    if st["table_transposed"]:
        return _table_transposed(sh, hull, st, x0, y_top, cw, rh)
    f = hull.f
    rows = hull.table()
    items = _items(st, f)
    en = st["headers"] == "en"
    c0 = 2 if st["table_x"] else 1                                              # 第一个项目所在的列（站号列之后；有纵向位置时再往后一列）
    ncol = len(items) + c0
    n_sep = c0 + _half_breadth_items(items)                                    # “站号｜半宽值｜高度值”之间两根竖线的下标：1 和 n_sep
    xs = [x0 + i * cw for i in range(ncol + 1)]
    ys = [y_top - k * rh for k in range(len(rows) + 3)]
    if st["table_lines"]:
        for k, yy in enumerate(ys):                                               # 行线
            if k not in st["drop_row_lines"]:
                sh.line((x0, yy), (x0 + ncol * cw, yy))
        for i in range(ncol + 1):                                                 # 列线：第一行表头里只有“站号｜半宽值｜高度值”之间的三根
            if i in (0, 1, n_sep, ncol) or (st["table_x"] and i == 2):
                sh.line((xs[i], ys[-1]), (xs[i], ys[0]))
            else:
                sh.line((xs[i], ys[-1]), (xs[i], ys[1]))
    th = sh.h * 0.8
    xm = lambda i: (xs[i] + xs[i + 1]) / 2
    ym = lambda k: (ys[k] + ys[k + 1]) / 2
    sh.text("Half breadth" if en else "半宽值", (x0 + (c0 + n_sep) / 2 * cw, ym(0)), h=th, align="MIDDLE_CENTER")
    sh.text("Height" if en else "高度值", (x0 + (ncol + n_sep) / 2 * cw, ym(0)), h=th, align="MIDDLE_CENTER")
    if st["table_x"]:
        sh.text("Longitudinal position (m)" if en else "纵向位置(m)", (xm(1), ym(1)), h=th, align="MIDDLE_CENTER")
    for i, (role, p, name) in enumerate(items):
        sh.text(name, (xm(i + c0), ym(1)), h=th, align="MIDDLE_CENTER")
    fmt = (lambda v: f"{v:.3f}") if st["table_decimals"] is not None else (lambda v: f"{round(v / st['table_quantum']):d}")
    val = lambda r, role, p: r[role] if role in ("bl", "deck_y", "bottom", "deck_z") else r[role].get(p)
    same = lambda a, b: a is not None and b is not None and fmt(a) == fmt(b)
    for k, r in enumerate(rows):
        yy = ym(k + 2)
        sh.text(f"{r['station']:g}", (xm(0), yy), h=th, align="MIDDLE_CENTER")
        if st["table_x"]:
            sh.text(x_text(r["station"], hull.dx, st["table_x"]), (xm(1), yy), h=th, align="MIDDLE_CENTER")
        for i, (role, p, name) in enumerate(items):
            v = val(r, role, p)
            if v is None:
                if st["slash"]:
                    sh.line((xs[i + c0] + 0.04 * cw, yy - 0.42 * rh), (xs[i + 1 + c0] - 0.04 * cw, yy + 0.42 * rh))   # 斜线：这一格没有这个点
            elif st["blank"] == "above" and k > 0 and same(v, val(rows[k - 1], role, p)):
                pass                                                                                                 # 留空 = 同上
            else:
                sh.text(fmt(v), (xm(i + c0), yy), h=th, align="MIDDLE_CENTER")


def _table_transposed(sh, hull, st, x0, y_top, cw, rh):
    """转置的型值表：站号沿一行（最上面一行，0 号站在最左边），每列一个站号；项目沿一列；跨行的“半宽值”“高度值”在最左边的合并格里
    （合并格里的行线不画）。斜线照画；无框表（table_lines=False）一行线、列线线都不画。"""
    f = hull.f
    rows = hull.table()
    items = _items(st, f)
    en = st["headers"] == "en"
    n_half = _half_breadth_items(items)                                          # 半宽值的项目数：平底边线、各条水线、甲板边线半宽
    xrow = 1 if st["table_x"] else 0                                             # 站号行下面的一行“纵向位置(m)”
    xs = [x0 + i * cw for i in range(len(rows) + 3)]                             # 跨格表头｜项目名｜各站
    ys = [y_top - k * rh for k in range(len(items) + 2 + xrow)]                  # 站号行｜（纵向位置行）｜各项目（自上而下）
    if st["table_lines"]:
        for k, yy in enumerate(ys):                                               # 行线：上下边框、站号行（和纵向位置行）下面、两个跨格表头之间通长；同一组项目之间的从项目名列起（跨格表头是合并格）
            if k in (0, 1 + xrow, n_half + 1 + xrow, len(ys) - 1):
                sh.line((xs[0], yy), (xs[-1], yy))
            else:
                sh.line((xs[1], yy), (xs[-1], yy))
        sh.line((xs[0], ys[-1]), (xs[0], ys[0]))                                  # 列线：左边框通高；跨格表头与项目名之间只在站号行里；项目名与站号之间从站号行往下
        sh.line((xs[1], ys[1]), (xs[1], ys[0]))
        for i in range(2, len(xs)):
            sh.line((xs[i], ys[-1]), (xs[i], ys[1]))
    th = sh.h * 0.8
    xm = lambda i: (xs[i] + xs[i + 1]) / 2
    ym = lambda k: (ys[k] + ys[k + 1]) / 2
    for k, r in enumerate(rows):
        sh.text(f"{r['station']:g}", (xm(k + 2), ym(0)), h=th, align="MIDDLE_CENTER")
    if st["table_x"]:
        sh.text("Longitudinal position (m)" if en else "纵向位置(m)", (xm(1), ym(1)), h=th, align="MIDDLE_CENTER")
        for k, r in enumerate(rows):
            sh.text(x_text(r["station"], hull.dx, st["table_x"]), (xm(k + 2), ym(1)), h=th, align="MIDDLE_CENTER")
    for i, (role, p, name) in enumerate(items):
        sh.text(name, (xm(1), ym(i + 1 + xrow)), h=th, align="MIDDLE_CENTER")
    sh.text("Half breadth" if en else "半宽值", (xm(0), (ys[1 + xrow] + ys[1 + xrow + n_half]) / 2), h=th, align="MIDDLE_CENTER")
    sh.text("Height" if en else "高度值", (xm(0), (ys[1 + xrow + n_half] + ys[-1]) / 2), h=th, align="MIDDLE_CENTER")
    fmt = (lambda v: f"{v:.3f}") if st["table_decimals"] is not None else (lambda v: f"{round(v / st['table_quantum']):d}")
    val = lambda r, role, p: r[role] if role in ("bl", "deck_y", "bottom", "deck_z") else r[role].get(p)
    for k, r in enumerate(rows):
        for i, (role, p, name) in enumerate(items):
            v = val(r, role, p)
            if v is None:
                if st["slash"]:
                    sh.line((xs[k + 2] + 0.04 * cw, ym(i + 1 + xrow) - 0.42 * rh), (xs[k + 3] - 0.04 * cw, ym(i + 1 + xrow) + 0.42 * rh))
            else:
                sh.text(fmt(v), (xm(k + 2), ym(i + 1 + xrow)), h=th, align="MIDDLE_CENTER")


def _notes(sh, hull, st, x, y):
    """说明文字：站距、船宽、船长、型深、最大梁拱、各载重情况的吃水和排水量。"""
    f, dx = hull.f, hull.dx
    u = "" if not st["label_units"] else "m"
    lines = [("站距", f"{dx:g}{u}"), ("船宽", f"{f.B:g}{u}"), ("船长", f"{f.L:g}{u}"), ("型深", f"{f.D:g}{u}"), ("最大梁拱", f"{f.camber:g}{u}")]
    if st["headers"] == "en":                                                    # 英文图：项目名换成英文（数值、单位不变）
        lines = [(en, zh[1]) for en, zh in zip(("Frame spacing", "Breadth", "Length", "Depth", "Camber"), lines)]
    for k, (name, v) in enumerate(lines):
        at = (x, y - k * 1.2 * sh.h / sh.u)
        if st["one_text"]:
            sh.text(f"{name}:{v}", at)
        else:
            sh.text(f"{name}:", at)
            sh.text(v, (x + 5.5 * sh.h / sh.u, at[1]))
    for k, g in enumerate(f.drafts):                                          # 吃水和排水量各写成一个文字：“A级:d=…m”“A级:Vk=…t”
        d = f.drafts[g]
        at = (x, y - (len(lines) + k) * 1.2 * sh.h / sh.u)
        sh.text(f"{g}级:d={d:g}m", at)
        sh.text(f"{g}级:Vk={hull.volume(d)['volume_m3'] * f.density:.1f}t", (x + 9.0 * sh.h / sh.u, at[1]))


def truth(hull: Hull, st):
    """真值：船型参数、几项整体量（直接由解析式积分）、型值表每一格的值。"""
    f = hull.f
    return dict(schema=SCHEMA, form=asdict(f), style={k: v for k, v in st.items() if not k.startswith("_")}, truth=dict(
        length_overall=hull.x_tip, lpp=f.L, breadth=f.B, x_tip=hull.x_tip,
        depth_m=f.D, height_m=max(hull.deck_z(x, 0.0) for x in np.linspace(0.0, hull.x_tip, 2000)),
        envelope_m3=hull.volume(camber=True)["volume_m3"],
        drafts={g: dict(draft_m=d, **hull.volume(d), displaced_t=hull.volume(d)["volume_m3"] * f.density) for g, d in f.drafts.items()},
        midship_section_area_m2=float(abs(np.trapezoid(hull.section(f.n / 2 * hull.dx)[:, 0], hull.section(f.n / 2 * hull.dx)[:, 1]))),
        table=hull.table()))


def build(f: Form, style=None, out=None, name=None):
    """生成一张图，写出 DXF 与真值；返回 (DXF 路径, 真值字典)。"""
    hull = Hull(f)
    doc, layout, st = draw(hull, style)
    name = name or f.name
    out = Path(out) if out else Path(".")
    out.mkdir(parents=True, exist_ok=True)
    dxf = out / f"{name}.dxf"
    doc.saveas(dxf)
    t = truth(hull, st)
    t["layout"] = layout
    t["dxf"] = dxf.name
    (out / f"{name}.truth.json").write_text(json.dumps(t, ensure_ascii=False, indent=1, default=_json_default), encoding="utf-8")
    return dxf, t


def _json_default(o):
    if isinstance(o, (np.floating, np.integer)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


CASES = {
    # 方尾、尖首、平行中体很长的内河驳船形：平底、舭部圆角、直舷、没有折角
    "boxy": Form(name="boxy", L=56.0, B=11.0, D=4.0, aft_body=5.0, fore_body=15.0, bilge=0.6, camber=0.18, sheer_aft=0.2, sheer_fwd=0.4,
                 bow_overhang=2.8, bow_deck=0.0, wls=[0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5], buttocks=[1.0, 2.0, 3.0, 4.0], drafts={"A": 2.6, "B": 2.8}),
    # 船底在船尾抬高、船尾收窄、首部有折角、首柱头处甲板还有宽度的船型；梁拱按每个剖面一样大处理
    "knuckle": Form(name="knuckle", L=48.0, B=9.0, D=3.6, n=16, stations=[0, 0.5, 1, 1.5, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16],
                    wls=[0.5, 1.0, 1.5, 2.0, 2.5, 3.0], buttocks=[1.0, 2.0, 3.0], aft_body=4.0, fore_body=12.0, bow_overhang=1.6, bilge=0.45,
                    camber=0.15, camber_law=False, sheer_aft=0.15, sheer_fwd=0.3, stern_rise=0.3, stern_bottom=0.6, stern_deck=0.9,
                    bow_deck=0.7, bow_deck_exp=3.0, bow_bottom_exp=2.5, stem_head=0.93, knuckle_from=11.0, knuckle_frac=0.62, drafts={"A": 2.2, "B": 2.4}),
    # 大舭部半径、首尾都收窄抬升、尖首的海船形
    "round": Form(name="round", L=64.0, B=12.0, D=4.4, aft_body=4.0, fore_body=14.0, bow_overhang=3.5, bilge=1.2, camber=0.25, sheer_aft=0.45,
                  sheer_fwd=0.7, stern_rise=0.6, stern_bottom=0.4, stern_deck=0.85, stern_exp=1.6, bow_bottom_exp=1.6, bow_deck_exp=1.8,
                  keel_exp=2.4, wls=[0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0], buttocks=[1.0, 2.0, 3.0, 4.0, 5.0], drafts={"A": 3.0, "B": 3.2}),
}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--case", default="boxy", help="船型：" + "、".join(CASES))
    p.add_argument("--style", default=None, help="画法的覆盖项（JSON）")
    a = p.parse_args()
    style = json.loads(a.style or "{}")
    dxf, t = build(CASES[a.case], style, a.out)
    print(json.dumps(dict(dxf=str(dxf), truth=f"{a.case}.truth.json", style=t["style"]), ensure_ascii=False, default=_json_default))


if __name__ == "__main__":
    main()
