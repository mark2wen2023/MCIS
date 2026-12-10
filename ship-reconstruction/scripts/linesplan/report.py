"""把搭好的模型整理成各项核对和报告文件。长度是米，误差是毫米。不含船名、句柄、坐标或站距常数。

来源：ZCode 独立实验（研究目录 ZC-001）的 run_hull.py 里的函数，搬入时去掉了与冻结 v0 对照的实验代码。
搬入后改了一处：每一圈最宽处的连线，等宽并列（折角线和甲板边线）时固定取 y 为正一侧的甲板边线，不随末位的浮点噪声变。
"""
import numpy as np

from .hull import build
from .metrics import MeshAccess, body_check, cell_semantics, curve_coverage, displacement, dist_to_polyline, fairness, mesh_stats, rings_of, table_check


class ModelAccess:
    """本流程的模型：按 metrics 约定的几个同名函数取值。"""
    def __init__(self, M):
        self.M = M

    def wl(self, z, x):
        return self.M.wl(z, x)

    def bl(self, x):
        if self.M.keel(x) >= 1e-6:
            return None                                             # 平底边线按“基线上的半宽”理解；船底不在基线上的站没有这个点
        if self.M.opts.get("use_body") and self.M.body:              # 用了画了的剖面的版本：平底边线就是最终剖面里平底那一段的边
            sec = self.M.section_points(x)
            ys = [p[0] for p in sec if p[1] <= sec[0][1] + 1e-6 and p[0] > 1e-6]
            return max(ys) if ys else None
        return self.M.bl(x)[0]

    def keel(self, x):
        return self.M.keel(x)

    def buttock(self, yb, x):
        return self.M.buttock(yb, x)

    def deck(self, x):
        return self.M.deck(x)

    def section(self, x, skip=()):
        return self.M.section_points(x, skip=skip)


def js(o):
    import json
    from pathlib import Path
    if isinstance(o, (np.floating, np.integer)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, Path):
        return str(o)
    return str(o)


def dump(obj, path):
    import json
    from pathlib import Path
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=js), encoding="utf-8")


def half_breadth(poly, z):
    """一圈剖面在高度 z 处的最大半宽；这一圈够不到这个高度就返回 None。"""
    y = None
    for a, b in zip(poly, np.roll(poly, -1, axis=0)):
        if (a[1] - z) * (b[1] - z) <= 0 and a[1] != b[1]:
            yy = abs(a[0] + (z - a[1]) / (b[1] - a[1]) * (b[0] - a[0]))
            y = yy if y is None else max(y, yy)
    return y


def drawing_lines(rings, wls, draft, N=48, stations=()):
    """给出图用的线（船体坐标，米，两侧各给一条），全部从网格的剖面上取。
    stations：各站号的 x（米）；每个站号从一侧的甲板边线经船底到另一侧的甲板边线连成一条线。
    waterlines 里最后两条是每一圈最宽处的连线（甲板边线）。"""
    xs = np.array([x for x, _ in rings])
    iso = {"stations": [], "waterlines": [], "design": []}
    for st in stations:
        k = int(np.argmin(np.abs(xs - st)))
        if abs(xs[k] - st) < 1e-6:
            iso["stations"].append([[round(float(st), 4), round(float(y), 4), round(float(z), 4)] for y, z in rings[k][1][:2 * N - 1]])
    for z in list(wls) + ([draft] if draft is not None else []):
        for side in (1, -1):
            poly = [[round(float(x), 4), round(float(side * y), 4), round(float(z), 4)] for x, p in rings if (y := half_breadth(p, z)) is not None]
            if len(poly) > 1:
                iso["waterlines"].append(poly)
    edge = []
    for x, p in rings:
        w = np.abs(p[:, 0])
        i = int(np.flatnonzero(w >= w.max() - 1e-9)[-1])          # 最宽的点；一样宽的有好几个时（折角线和甲板边线）取 y 为正一侧的甲板边线，不随末位的浮点噪声变
        edge.append([round(float(x), 4), round(float(w[i]), 4), round(float(p[i, 1]), 4)])
    for side in (1, -1):
        iso["waterlines"].append([[a, side * b, c] for a, b, c in edge])
    if draft is not None:
        dw = [[round(float(x), 4), round(y, 4), round(float(draft), 4)] for x, p in rings if (y := half_breadth(p, draft)) is not None]
        if len(dw) > 1:                                              # 没有一圈够得到设计吃水（或只有一圈）时不画这条线
            iso["design"] = [dw + [[a, -b, c] for a, b, c in dw[::-1]] + [list(dw[0])]]
    return iso


def summarize(rows):
    """把逐条的剖面核对汇总成一行（与 body_check 的汇总同一个算法）。"""
    good = [o for o in rows if "最大毫米" in o]
    return dict(剖面条数=len(good), 站号=[o["站"] for o in good], 平均毫米=round(float(np.mean([o["平均毫米"] for o in good])), 2) if good else None,
                最大毫米=round(max(o["最大毫米"] for o in good), 1) if good else None,
                模型到图最大毫米=round(max(o["模型到图最大毫米"] for o in good), 1) if good else None,
                不到10毫米的剖面=f"{sum(o['最大毫米'] < 10 for o in good)}/{len(good)}",
                逐条=[f"{o['站']:g} 号站 句柄 {o['句柄']}：比了 {o['比点数']} 点，最大差 {o['最大毫米']:.1f} 毫米，平均 {o['平均毫米']:.1f} 毫米，"
                      f"95% 以内在 {o['百分之九十五以内毫米']:.1f} 毫米；模型到图最大 {o['模型到图最大毫米']:.1f} 毫米；最差点离中线 {o['最差点'][0]:.2f} 米、高 {o['最差点'][1]:.2f} 米" for o in good])


def loo_check(M):
    """留一法：每次假装一个画了的剖面没画，重新搭一遍，看搭出来的剖面离那个画了的剖面多远——检验画了的剖面之间过渡得准不准。"""
    rows = []
    for st in sorted(M.body):
        r = build(M, skip=(st,))
        acc = MeshAccess([(float(q[0, 0]), np.asarray(q)[:, 1:]) for q in r["rings"]], N=r["N"])
        sec = acc.section(st * M.spacing)
        b = M.body[st]
        if sec is None:                                                 # 重新搭的网格在这一站没有剖面：如实记下，不量
            rows.append(dict(站=st, 句柄=b["handle"], 备注="这个站号上模型没有剖面"))
            continue
        model = sec
        P = b["P"]
        pts = P[(P[:, 0] > 0.02) & (P[:, 1] <= model[-1, 1] + 1e-3)]
        d1 = dist_to_polyline(pts, model) * 1000
        mp = model[(model[:, 1] >= b["zmin"] - 1e-3) & (model[:, 1] <= b["zmax"] + 1e-3) & (model[:, 0] <= b["ymax"] + 0.05)]
        d2 = dist_to_polyline(mp, P) * 1000
        w = pts[int(d1.argmax())]
        rows.append(dict(站=st, 句柄=b["handle"], 比点数=int(len(d1)), 最大毫米=round(float(d1.max()), 1), 平均毫米=round(float(d1.mean()), 2),
                         百分之九十五以内毫米=round(float(np.percentile(d1, 95)), 1), 模型到图最大毫米=round(float(d2.max()), 1),
                         最差点=[round(float(w[0]), 3), round(float(w[1]), 3)]))
    out = summarize(rows)
    mid = [o for o in rows if o["站"] not in (min(M.body), max(M.body))]             # 两头的站号旁边只有一侧有画了的剖面
    out["其中中间的站号"] = dict(站号=[o["站"] for o in mid], 平均毫米=round(float(np.mean([o["平均毫米"] for o in mid])), 2) if mid else None,
                              最大毫米=round(max(o["最大毫米"] for o in mid), 1) if mid else None)
    return out


def measure(acc, mesh, M, loo=False, acc_fn=None, acc_bl=None, N=None, rings=None):
    """各项核对。acc 从网格的剖面上取值（模型里实际有的几何）；acc_bl 量平底边线的格；N 是每圈半剖面的点数。
    acc_fn：没有用横剖线图修正的版本，网格就是这些曲线放的样；给了就再对一次取值曲线。"""
    rings = rings if isinstance(rings, list) else rings_of(mesh, N)
    out = dict(型值表_对网格=table_check(acc, M, bl=False)[0], 空格与斜线=cell_semantics(acc, M, acc_bl=acc_bl), 横剖线图剖面=body_check(acc, M)[0],
               排水体积=displacement(rings, M.drafts, M.disp), 网格=mesh_stats(mesh),
               图线落在模型上=curve_coverage(mesh, M)[0], 光顺=fairness(rings, M.spacing, max(M.S) * M.spacing - M.spacing),
               剖面逐条=body_check(acc, M)[1])
    if loo and M.body:
        out["留一法"] = loo_check(M)
    if acc_fn is not None:
        out["型值表_对曲线"] = table_check(acc_fn, M)[0]
    return out
