"""布置表 → 装配的测试用的合成东西（随意取的圆整数，不读任何真实图纸、不带任何真实船舶的数）：
一条带梁拱的封闭船壳（出成 hull.glb）、一张合成图（DXF，带已知句柄）。"""
import sys
from pathlib import Path

import ezdxf
import numpy as np

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from arrangelib import build as B                                             # noqa: E402
from coordinate_contract import contract, export_mesh                         # noqa: E402

L, BEAM, DEPTH, CAMBER = 40.0, 8.0, 3.2, 0.16           # 长、宽、型深、梁拱（米）
A_STERN, A_BOW, T_STERN, T_BOW = 0.25, 0.3, 0.7, 0.05    # 首尾收窄段占船长的比例、两端面的宽度比
N_ST = 121                                               # 船壳网格的站数
DECK_U = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)                  # 甲板横向取点：从中心线到边缘按半宽的比例
DECK_F = (1.0, 0.96, 0.84, 0.64, 0.36, 0.0)              # 各点上梁拱占梁拱的比例（抛物线）


def factor(x):
    """x 处的半宽占最大半宽的比例：中段是 1，向首尾按椭圆收到端面的宽度比。"""
    u = x / L
    if u < A_STERN:
        v = (A_STERN - u) / A_STERN
        return float(np.sqrt(T_STERN ** 2 + (1 - T_STERN ** 2) * (1 - v * v)))
    if u > 1 - A_BOW:
        v = (u - (1 - A_BOW)) / A_BOW                   # 0 是收窄的起点，1 是首端面
        return float(np.sqrt(T_BOW ** 2 + (1 - T_BOW ** 2) * (1 - v * v)))
    return 1.0


def bilge(x):
    """(舭部起点高度上的半宽, 舭部半径)。"""
    b = 0.5 * BEAM * factor(x)
    return b, min(0.8, 0.5 * b)


def half_breadth(x, lean=0.0):
    """x 处甲板边缘线的半宽（米）。lean 是舷侧每升高一米向内收多少（0 是直舷）。"""
    b, r = bilge(x)
    return b - lean * (DEPTH - r)


def mesh_half_breadth(x, lean=0.0):
    """按网格实际的样子（各站之间直线相连）取 x 处甲板边缘线的半宽（米）。"""
    xs = np.linspace(0.0, L, N_ST)
    return float(np.interp(x, xs, [half_breadth(float(v), lean) for v in xs]))


def station_top(x, y, lean=0.0):
    """x 是一个站时，(x, y) 上方甲板面的高度（米）：这一站剖面圈上甲板那一段折线（按 y 插值）。"""
    pts = ring(x, lean)
    ys = [pts[10][0]] + [pts[k][0] for k in range(11, 20)] + [pts[20][0]]
    zs = [pts[10][1]] + [pts[k][1] for k in range(11, 20)] + [pts[20][1]]
    return float(np.interp(y, ys, zs)) if ys[0] <= y <= ys[-1] else float("nan")


def bilge_half_breadth(x, z, lean=0.0):
    """x 是一个站时，这一站剖面折线上高度 z 处的半宽（米；z 在平底到舭部起点之间）。"""
    pts = ring(x, lean)[1:7]
    return float(np.interp(z, [p[1] for p in pts], [-p[0] for p in pts]))


def mesh_bilge(x, z, lean=0.0):
    """按网格实际的样子（各站之间直线相连）取 (x, z) 处的半宽（米）；只在舭部半径各站相同的范围里准。"""
    xs = np.linspace(0.0, L, N_ST)
    return float(np.interp(x, xs, [bilge_half_breadth(float(v), z, lean) for v in xs]))


def mesh_top(x, y, lean=0.0):
    """按网格实际的样子取 (x, y) 上方甲板面的高度（米）；在甲板范围以外是 nan。"""
    e = mesh_half_breadth(x, lean)
    u = abs(y) / e
    return DEPTH + CAMBER * float(np.interp(u, DECK_U, DECK_F)) if u <= 1.0 else float("nan")


def ring(x, lean=0.0):
    """x 处的一圈剖面点 (y, z)：中线船底 → 右舷平底 → 舭部 → 舷侧 → 甲板（抛物线梁拱）→ 左舷回来。各站点数相同。"""
    b, r = bilge(x)
    e = half_breadth(x, lean)
    pts = [(0.0, 0.0), (-(b - r), 0.0)]
    pts += [(-(b - r) - r * np.sin(t), r - r * np.cos(t)) for t in np.linspace(0, np.pi / 2, 6)[1:]]
    pts += [(-(b - lean * (DEPTH - r) * k / 4), r + (DEPTH - r) * k / 4) for k in range(1, 5)]
    pts += [(-e + 2 * e * k / 10, DEPTH + CAMBER * (1 - (1 - k / 5) ** 2)) for k in range(1, 10)]
    pts += [(b - lean * (DEPTH - r) * (1 - k / 4), DEPTH - (DEPTH - r) * k / 4) for k in range(0, 5)]      # 左舷舷侧，从甲板边缘往下
    pts += [(b - r + r * np.sin(t), r - r * np.cos(t)) for t in np.linspace(np.pi / 2, 0, 6)[1:]]           # 左舷舭部，最后一点是平底的边
    return pts


def hull_mesh(lean=0.0, n_st=N_ST):
    """封闭的船壳网格（船体坐标，米）：各站剖面圈顺次连面，两端封平。"""
    xs = np.linspace(0.0, L, n_st)
    rings = [ring(float(x), lean) for x in xs]
    m = len(rings[0])
    assert all(len(r) == m for r in rings)
    v = [(x, p[0], p[1]) for x, r in zip(xs, rings) for p in r]
    f = []
    for i in range(n_st - 1):
        for j in range(m):
            a, b, c, d = i * m + j, i * m + (j + 1) % m, (i + 1) * m + (j + 1) % m, (i + 1) * m + j
            f += [(a, b, c), (a, c, d)]
    for j in range(1, m - 1):                       # 两端封平
        f.append((0, j + 1, j))
        f.append(((n_st - 1) * m, (n_st - 1) * m + j, (n_st - 1) * m + j + 1))
    mesh = B._solid(v, f)
    if mesh is None:
        raise RuntimeError("合成的船壳不闭合")
    return mesh


def write_hull(path, lean=0.0):
    """把合成船壳写成 hull.glb（和型线图路径同一个坐标契约）。"""
    return export_mesh(Path(path), hull_mesh(lean), contract("vessel", [0.0, 0.0, 0.0]), mode="research")


TEXTS = dict(deck="主甲板", spacing="肋距500/625", winch="EQUIPMENT WINCH1", block="测试块", attrib="TEST-01",
             note="禁止安装 WINCH2", loose="WINCH9 暂缓就位")


def write_drawing(path, blocking=True):
    """一张合成图（毫米）：一行甲板名称、一行肋距、一个尺寸标注、一圈舱口围板的矩形、一个带属性的块、一行设备；
    blocking 为真时再加两行否定的安装文字。返回各个实体的句柄。"""
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    h = {}
    for key in ("deck", "spacing", "winch"):
        h[key] = msp.add_text(TEXTS[key], dxfattribs={"height": 50}).dxf.handle
    dim = msp.add_linear_dim(base=(0, 600), p1=(0, 0), p2=(2500, 0), dimstyle="EZDXF")
    dim.render()
    h["bulkhead"] = dim.dimension.dxf.handle
    h["coaming"] = msp.add_lwpolyline([(1200, -250), (2000, -250), (2000, 250), (1200, 250)], close=True).dxf.handle
    blk = doc.blocks.new("TITLE")
    h["block"] = blk.add_text(TEXTS["block"], dxfattribs={"height": 30}).dxf.handle
    ref = msp.add_blockref("TITLE", (3000, 3000))
    h["attrib"] = ref.add_attrib("DWGNO", TEXTS["attrib"], insert=(0, 0)).dxf.handle
    if blocking:
        for key in ("note", "loose"):
            h[key] = msp.add_text(TEXTS[key], dxfattribs={"height": 35}).dxf.handle
    doc.saveas(str(path))
    return h
