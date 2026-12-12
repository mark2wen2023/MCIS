"""备用几何建模路径（T32）：高精度路径走不完时，拿历史链现成的船壳算法出一个“表域模型”。

用的是原证据链的 geometry.read_curves（曲线按配准换到船体坐标）、build_shell（型值表的数搭半宽曲面，两头封盖）、quality（封闭、自交、一整块）
和 coordinate_contract.export_mesh（坐标契约、回读核对），一个都不改，也不另写一套船体重建算法。

表域模型是什么：型值表印着数的每一格（站 × 层）落在网格的格点上，格点之间沿船长、沿高度都是直线（每一条水线是一道折角），
上下两头、首尾两端按表域封平。它不是型表面：甲板边线、梁拱、舷弧、首尾的形状、表里没有数的部分都没有建。所以最多定到视觉展示。

表里的格有斜线、空格时表域不是完整的矩形，而 build_shell 只搭四角都有数的格子、格子齐全才封得上盖。所以只取格子齐全的一块
（连续的站 × 连续的层，按覆盖的船体体积选，见 complete_block），其余部分如实报成“没有建”。每一格的来源分开记：图上印的数（drawing）、空格按图上的线核过补的（inferred_from_lines，派生）、没有的（斜线、空格、矛盾、读不出）。
图上的曲线不拿来补数、不拿来改数：只用来对——模型在覆盖范围里离图上的水线、剖面、纵剖线多远，覆盖不到的有多少。

左右按型值表的半宽镜像（对称假设）；有明确非对称证据的船不做（T33）。读图、配准、单位都来自高精度路径的前半段（lines_plan.run），这里不另读图。
所有输出的 engineering_approved、formal_calculation_authorized 都是 false。"""
import math

import numpy as np

from coordinate_contract import contract, export_mesh
from geometry import build_shell, quality, read_curves
from linesplan.lines import strong, strength

KIND_NAME = dict(drawing="图上印了的数", inferred_from_lines="空格，按图上的线核过补的（派生）", blank="空格", slash="斜线（这个位置没有点）",
                 conflict="重复的表头、数矛盾，没有取数", unreadable="有文字，读不出数")
ROLE_NAME = {"wl": "水线半宽", "buttock": "纵剖线高度", "bl": "平底边线半宽", "bottom": "船底高度", "deck_y": "甲板边线半宽", "deck_z": "甲板边线高度"}
DRAWN_ONLY = ("drawing", "inferred_from_lines")


class Blocked(Exception):
    """备用路径也做不了：原因和已经查到的东西交给调用方写进回执。"""

    def __init__(self, reason, **extra):
        super().__init__(reason)
        self.reason, self.extra = reason, extra


def _label_m(p, lf, k):
    """表头里的数（水线的高度）→ 米。水线是按整毫米画的格子线：差不到半毫米就取整毫米（同 hull.Model._m）。"""
    v = p * lf / k
    return round(v, 3) if abs(v - round(v, 3)) < 5e-4 else round(v, 4)


def grid_of(ot, lp, ue):
    """型值表 → 表域的格子。返回 dict：stations（站号）、xs（各站的纵向位置，米）、levels（各层：含义、参数、高度米）、
    breadth（站 × 层的半宽，米；nan = 这一格没有数）、cells（每一格的来源和句柄）、notes（哪些列用上了、哪些用不上）、units。"""
    k = float(ue["units_per_m"])
    u = lp.s_t / k                                                   # 型值表的数 → 米
    lf = float(getattr(lp, "lab_f", None) or lp.s_t)                 # 表头数字一个单位的图纸长度
    spacing = abs(lp.lattice.d) / k
    t = ot.t
    S = sorted(ot.stations())
    notes = []
    cell_m = lambda st, role: (lambda c: float(c[0]) * u if c and c[0] is not None else None)(ot.get(st, role))
    bottom = {st: cell_m(st, "bottom") for st in S}
    deck_m = {st: cell_m(st, "deck_z") for st in S} if lp.col("deck_z") else {}
    levels = [dict(role="wl", param=float(p), z=_label_m(p, lf, k)) for p in sorted({p for (st, r, p) in ot.cells if r == "wl" and p is not None})]
    flat = [st for st in S if (c := ot.get(st, "bl")) and c[0] is not None]
    if flat:
        zs = [bottom[st] for st in flat]                                 # 平底边线所在的层：平底那些站的船底高度。没有印、或者各站不一样，就不是等高的一层
        if all(z is not None for z in zs) and max(zs) - min(zs) <= 1e-6:
            z = round(zs[0], 6)
            if any(abs(l["z"] - z) <= 1e-6 for l in levels):
                notes.append(f"平底边线和高度 {z:g} 米的水线是同一层：这一层用水线那一列的数")
            else:
                levels.append(dict(role="bl", param=None, z=z))
        else:
            notes.append("平底边线：船底高度各站不同（或者有的站没有印），平底边线不在同一个高度上，表域模型用不上这一列")
    deck_y, deck_col = lp.col("deck_y"), lp.col("deck_z")
    if deck_y and deck_col:
        zs = [deck_m[st] for st in deck_y if deck_m.get(st) is not None]
        if zs and max(zs) - min(zs) <= 1e-3:
            levels.append(dict(role="deck_y", param=None, z=round(zs[0], 6)))
        else:
            notes.append("甲板边线：高度沿船长变化（舷弧），不是等高的一层，表域模型到不了甲板")
    elif deck_y or deck_col:
        notes.append("甲板边线：两列里只有一列，表域模型用不上")
    levels.sort(key=lambda l: l["z"])
    breadth = np.full((len(S), len(levels)), np.nan)
    cells = {}
    for i, st in enumerate(S):
        for j, l in enumerate(levels):
            c = ot.cells.get((st, l["role"], l["param"]))
            v, raw = (c[0], c[1]) if c else (None, "")
            kind = ("inferred_from_lines" if raw in ("同上", "同左") else "unreadable" if v is None and "|" not in raw and raw.strip() not in ("", "/")
                    else "conflict" if v is None and "|" in raw else "drawing" if v is not None else "slash" if raw.strip() == "/" else "blank")
            hs = t.handles(c[2], c[3]) if c else []
            if kind == "inferred_from_lines":
                hs = t.handles(c[2], ot.station_col) or hs       # 补的格自己没有文字：句柄是这一行站号的
            if kind in DRAWN_ONLY:
                breadth[i, j] = float(v) * u
            cells[(i, j)] = dict(provenance=kind, handles=hs or None, raw=(raw or None), cell=[t.n_rows - c[2], c[3] + 1] if c else None)
    return dict(stations=[float(s) for s in S], xs=[float(st) * spacing for st in S], levels=levels, breadth=breadth, cells=cells, notes=notes, bottom_m=bottom, deck_z_m=deck_m,
                units=dict(table_number_to_m=u, label_number_to_m=lf / k, station_spacing_m=spacing, units_per_m=k))


def block_volume(xs, zs, B):
    """一块表域覆盖的船体体积的粗估（立方米，两舷）：相邻两站、相邻两层围成的每一格，四个角的半宽取平均，乘站距、乘层高。只用型值表印着的半宽。"""
    A = (B[:-1, :-1] + B[1:, :-1] + B[:-1, 1:] + B[1:, 1:]) / 4.0
    return float(2.0 * (np.diff(xs)[:, None] * np.diff(zs)[None, :] * A).sum())


def complete_block(g):
    """格子齐全的连续站 × 连续层里选哪一块：按它覆盖的船体体积取最大的一块（见 block_volume——按格子数取会选出一长条很浅的、或者很短很深的一块）；
    体积相同再比格子数、层数，再取靠船尾的那一块。不足两站或两层的不算。
    返回 (选中的, 备选)。备选按“去掉最低一层”“去掉最高一层”“站数最多”各给最大的那一块（和选中的相同就不给），给人看还能怎么取舍。"""
    xs = np.array(g["xs"]); zs = np.array([l["z"] for l in g["levels"]])
    ok = np.isfinite(np.asarray(g["breadth"], float))
    n, m = ok.shape
    cands = []
    for k0 in range(m):
        for k1 in range(k0 + 1, m):
            rows = ok[:, k0:k1 + 1].all(axis=1)
            i = 0
            while i < n:
                if not rows[i]:
                    i += 1
                    continue
                j = i
                while j + 1 < n and rows[j + 1]:
                    j += 1
                if j - i + 1 >= 2 and k1 - k0 + 1 >= 2:               # 不足两站、两层搭不出体（FB-03、FB-04）
                    cands.append(dict(i0=int(i), i1=int(j), k0=int(k0), k1=int(k1), length=int(j - i + 1), levels=int(k1 - k0 + 1), cells=int((j - i + 1) * (k1 - k0 + 1)),
                                      volume_m3=round(block_volume(xs[i:j + 1], zs[k0:k1 + 1], g["breadth"][i:j + 1, k0:k1 + 1]), 4)))
                i = j + 1
    if not cands:
        return None, {}
    key = lambda c: (c["volume_m3"], c["cells"], c["levels"], -c["i0"])
    pick = lambda pool, k: max(pool, key=k) if pool else None
    best = pick(cands, key)

    def said(c):
        if c is None or c == best:
            return None
        return dict(stations=c["length"], levels=c["levels"], cells=c["cells"], volume_estimate_m3=c["volume_m3"], x_range_m=[float(xs[c["i0"]]), float(xs[c["i1"]])],
                    z_range_m=[g["levels"][c["k0"]]["z"], g["levels"][c["k1"]]["z"]])
    alt = dict(去掉最低一层=said(pick([c for c in cands if c["k0"] >= 1], key)), 去掉最高一层=said(pick([c for c in cands if c["k1"] <= m - 2], key)),
               站数最多的一块=said(pick(cands, lambda c: (c["length"], c["levels"], -c["i0"]))),
               说明="另有哪几块可以取：去掉最低一层、去掉最高一层、站数最多，各取覆盖体积（站数最多的那块按站数）最大的一块；和选中的相同就不列。选中哪一块按覆盖的船体体积")
    return best, alt


def rows_of(g, block):
    """交给 build_shell 的行：块里的每一格一行，带着那一格文字的句柄和来源。"""
    out = []
    for i in range(block["i0"], block["i1"] + 1):
        for j in range(block["k0"], block["k1"] + 1):
            c, l = g["cells"][(i, j)], g["levels"][j]
            out.append(dict(x_m=g["xs"][i], z_m=l["z"], breadth_m=float(g["breadth"][i, j]), handle=c["handles"][0], provenance=c["provenance"],
                            role=l["role"], param=l["param"], station=g["stations"][i], cell=c["cell"]))
    return out


def _matrix(rows, t):
    """四行四列的仿射变换（行向量约定，同 geometry.transform）：前三行是 [对图纸 x 的系数, 对图纸 y 的系数, 对图纸 z 的系数, 平移]。"""
    return [[float(v) for v in rows[i]] + [float(t[i])] for i in range(3)] + [[0.0, 0.0, 0.0, 1.0]]


def curve_specs(lp, ue, levels, source, flagged=()):
    """认出身份的线各写一条 geometry.read_curves 的规格：图纸坐标 → 船体坐标（米）的仿射变换。
    半宽水线图里的水线是 waterline（约束：build_shell 拿它核格子点上的数），横剖线图里的剖面是 section（约束），
    纵剖面图里的纵剖线、船底线是 buttock（留出：只拿来对，不进建模）。变换由配准给出：站线格（x0、站距）、基准线、方向、每米图纸单位；
    图纸坐标先转到配准所在的坐标架（整张图可能转了角度），再换到船体坐标。图纸是平面图（z = 0），变换的第三列只用来让矩阵满秩。
    高度定不下来的水线（平底边线、甲板边线的高度各站不同，表里没有等高的一层）不写规格，返回在 dropped 里。
    flagged 是同一列里有读数分得开的线的句柄（配准证据里的冲突）：它的身份没定，不当约束，只当留出（只拿来对）。"""
    k = float(ue["units_per_m"])
    c, s = math.cos(math.radians(lp.frame or 0.0)), math.sin(math.radians(lp.frame or 0.0))
    sx = 1.0 if lp.lattice.d > 0 else -1.0
    sp, sq = float(lp.plan["sign"]), float(lp.prof["sign"])
    xrow, xoff = [sx * c / k, sx * s / k, 0.0], -sx * lp.lattice.x0 / k      # 纵向：(Xf - x0) × 方向 ÷ 每米图纸单位
    specs, dropped = [], []
    for h, m in lp.matches.items():
        if "#" in h:
            continue                                                 # 多段线里的段没有自己的图元
        what = f"{ROLE_NAME.get(m['role'], m['role'])} {m['param']:g}" if m["param"] is not None else ROLE_NAME.get(m["role"], m["role"])
        if m["view"] == "plan" and m["role"] in ("wl", "bl", "deck_y"):
            z = next((l["z"] for l in levels if l["role"] == m["role"] and l["param"] == m["param"]), None)
            if z is None:
                dropped.append(dict(handle=h, why=f"“{what}”所在的层高度定不下来，表域里没有这一层"))
                continue
            specs.append(dict(handle=h, source=f"{source} 图元 {h}：半宽水线图里认成“{what}”的线", kind="waterline", use="holdout" if h in flagged else "constraint", role=m["role"], param=m["param"],
                              matrix=_matrix([xrow, [-sp * s / k, sp * c / k, 0.0], [0.0, 0.0, 1.0]], [xoff, -sp * lp.plan["y"] / k, z])))
        elif m["view"] == "prof" and m["role"] in ("buttock", "bottom"):
            yb = _label_m(m["param"], float(getattr(lp, "lab_f", None) or lp.s_t), k) if m["param"] is not None else 0.0
            specs.append(dict(handle=h, source=f"{source} 图元 {h}：纵剖面图里认成“{what}”的线", kind="buttock", use="holdout", role=m["role"], param=m["param"],
                              matrix=_matrix([xrow, [0.0, 0.0, 1.0], [-sq * s / k, sq * c / k, 0.0]], [xoff, yb, -sq * lp.prof["y"] / k])))
    for sg, b in (lp.body or {}).items():
        sz, spacing = float(b["zsign"]), abs(lp.lattice.d) / k
        for station, h, err in b["rows"]:
            if "#" not in h:
                specs.append(dict(handle=h, source=f"{source} 图元 {h}：横剖线图里 {station:g} 号站的剖面", kind="section", use="constraint", role="section", param=float(station),
                                  matrix=_matrix([[0.0, 0.0, 1.0], [sg * c / k, sg * s / k, 0.0], [-sz * s / k, sz * c / k, 0.0]],
                                                 [float(station) * spacing, -sg * b["x"] / k, -sz * b["y"] / k])))
    return specs, dropped


def read_curves_safely(doc, specs):
    """逐条调历史链的 geometry.read_curves；读不了的（图元不是曲线、配准和所标注的基准面不一致）记下来，不让一条坏线拖垮整次。"""
    out, failed = [], []
    for sp in specs:
        try:
            rec, = read_curves(doc, [dict(handle=sp["handle"], source=sp["source"], kind=sp["kind"], use=sp["use"], matrix=sp["matrix"])])
        except (ValueError, KeyError, TypeError) as exc:
            failed.append(dict(handle=sp["handle"], why=str(exc)))
            continue
        out.append(dict(rec, role=sp["role"], param=sp["param"]))
    return out, failed


def height_at(g, block, x, yb):
    """表域模型在纵向位置 x、半宽 yb 处的高度（米）：剖面（各层的半宽沿高度直线相连）自下而上第一次达到 yb 的高度；够不到 yb 是 nan。
    纵剖线说的是这个半宽处船面的高度（平行中体里靠中线的纵剖线落在船底上，高度就是船底）。x、yb 是同样长度的数组（或者 yb 是一个数）。"""
    xs = np.array(g["xs"][block["i0"]:block["i1"] + 1])
    zs = np.array([l["z"] for l in g["levels"][block["k0"]:block["k1"] + 1]])
    B = g["breadth"][block["i0"]:block["i1"] + 1, block["k0"]:block["k1"] + 1]
    x = np.atleast_1d(np.asarray(x, float))
    yb = np.broadcast_to(np.asarray(yb, float), x.shape)
    out = np.full(len(x), np.nan)
    for i, xi in enumerate(x):
        if not xs[0] <= xi <= xs[-1]:
            continue
        b = np.array([np.interp(xi, xs, B[:, j]) for j in range(B.shape[1])])
        if b[0] >= yb[i]:
            out[i] = zs[0]
            continue
        hit = next((j for j in range(len(zs) - 1) if b[j] < yb[i] <= b[j + 1]), None)
        if hit is not None:
            out[i] = zs[hit] + (zs[hit + 1] - zs[hit]) * (yb[i] - b[hit]) / (b[hit + 1] - b[hit])
    return out


def _stats(diffs_mm):
    d = np.asarray([v for v in diffs_mm if v is not None and np.isfinite(v)], float)
    return dict(n=int(len(d)), mean_mm=(float(np.mean(np.abs(d))) if len(d) else None), max_mm=(float(np.max(np.abs(d))) if len(d) else None))


def compare_with_curves(curves, mesh, g, block, ot, lp, ue, flagged):
    """模型对图上的线（已换到船体坐标）：每条线上的点到模型表面的距离（毫米）——同高精度路径“图线落在模型上”的量法（trimesh.proximity.closest_point）。
    只算落在模型覆盖范围（表域的站和层以内）的点；曲线落在模型没有的部分——首尾表里没有数的站、最低一层以下、最高一层以上——的点单列成 outside，不算模型的偏差。
    同一列有读数分得开的线的（flagged：见 registration_evidence 的冲突）只逐条列出来，不计入合计。另把表里印的纵剖线的数对一遍模型。"""
    import trimesh
    xs = np.array(g["xs"][block["i0"]:block["i1"] + 1])
    zs = np.array([l["z"] for l in g["levels"][block["k0"]:block["k1"] + 1]])
    res = dict(waterlines=[], sections=[], buttocks=[],
               note="每条线上的点到模型表面的距离（毫米），只算落在模型覆盖范围里的点；落在模型没有的部分（首尾表里没有数的站、最低一层以下、最高一层以上）的点记成 outside，不算模型的偏差。"
                    "量法同高精度路径的“图线落在模型上”")
    tot = dict(waterlines=[], sections=[], buttocks=[])
    for c in curves:
        p = np.asarray(c["points_m"], float)
        kind = c["kind"]
        group = "sections" if kind == "section" else kind + "s"
        row = dict(handle=c["handle"], what=(f"{ROLE_NAME.get(c['role'], c['role'])} {c['param']:g}" if c["param"] is not None else ROLE_NAME.get(c["role"], "横剖线")),
                   points=int(len(p)), used=("进了建模的约束" if c["use"] == "constraint" else "只当留出"), flagged=c["handle"] in flagged)
        covered = (xs[0] <= p[:, 0]) & (p[:, 0] <= xs[-1]) & (zs[0] <= p[:, 2]) & (p[:, 2] <= zs[-1])
        if kind == "waterline":
            j = next((j for j, l in enumerate(g["levels"]) if l["role"] == c["role"] and l["param"] == c["param"]), None)
            if j is None or not block["k0"] <= j <= block["k1"]:
                covered[:] = False
                row["note"] = "这一层不在模型里"
        if covered.any():
            _, dist, _ = trimesh.proximity.closest_point(mesh, p[covered])
            d = dist * 1000.0
        else:
            d = np.zeros(0)
        row.update(inside=int(len(d)), outside=int(len(p) - len(d)), **_stats(d))
        res[group].append(row)
        if len(d) and not row["flagged"]:
            tot[group].extend(d.tolist())
    res["totals"] = {k: _stats(v) for k, v in tot.items()}
    res["totals"]["note"] = "各条线合计（不含只当留出的里身份没定的那些线）；outside 的点不在里面"
    k, lf = float(ue["units_per_m"]), float(getattr(lp, "lab_f", None) or lp.s_t)
    diffs, compared = [], 0
    for i in range(block["i0"], block["i1"] + 1):
        for yb in sorted({p for (s, r, p) in ot.cells if r == "buttock" and p is not None}):
            c = ot.get(g["stations"][i], "buttock", yb)
            if c and c[0] is not None and c[1] not in ("同上", "同左"):
                compared += 1
                printed = float(c[0]) * lp.s_t / k
                h = height_at(g, block, [g["xs"][i]], _label_m(yb, lf, k))[0]
                if np.isfinite(h) and zs[0] <= printed <= zs[-1]:
                    diffs.append((printed - h) * 1000.0)
    res["printed_buttocks"] = dict(**_stats(diffs), printed_cells=compared, note="型值表纵剖线各格印着的高度对模型在同一半宽处的高度：只比模型够得到、又在模型高度范围里的格")
    return res


def compare_with_dimensions(lp, bounds, gaps):
    """图上带单位的尺寸文字对模型：型宽、型深、船长各差多少、够不到多少。没写单位的数不比（单位定不下来，不猜）。"""
    from linesplan.lines import TO_M, pair_labels
    labels = {name: (val, unit) for name, val, unit, h in pair_labels(lp.fd.texts) if unit}
    lo, hi = bounds
    model = dict(breadth=float(hi[1] - lo[1]), height=float(hi[2] - lo[2]), length=float(hi[0] - lo[0]))
    out = {}
    low = gaps.get("船底对最低一层_m")
    depth = "甲板边线、梁拱没有建：模型只到型值表最高的一层" + ("；船底到最低一层之间也没有建" if low and max(low) > 1e-6 else "") + ("；船底往上翘的地方模型比船体多出一块" if low and min(low) < -1e-6 else "")
    for name, key, why in (("型宽", "breadth", "两侧都是型值表的半宽"), ("船宽", "breadth", "两侧都是型值表的半宽"), ("型深", "height", depth),
                           ("船长", "length", "首尾表里没有数的部分没有建"), ("两柱间长", "length", "首尾表里没有数的部分没有建"),
                           ("垂线间长", "length", "首尾表里没有数的部分没有建"), ("总长", "length", "首柱、船尾封板都没有建"), ("最大船长", "length", "首柱、船尾封板都没有建")):
        if name in labels:
            val, unit = labels[name]
            out[name] = dict(drawing_m=val * TO_M[unit], model_m=round(model[key], 4), short_by_m=round(val * TO_M[unit] - model[key], 4),
                             covered=round(model[key] / (val * TO_M[unit]), 4), note=why)
    for name in ("最大梁拱", "梁拱", "艏舷弧", "艉舷弧"):
        if name in labels:
            out[name] = dict(drawing_m=labels[name][0] * TO_M[labels[name][1]], model_m=None, note="表域模型是平的顶盖：没有建")
    return out, model


def mesh_problem(qa):
    """网格为什么没通过“封闭、顶点流形、无自交”的核验（同 lines_plan.mesh_problem 的口径）。"""
    if qa.get("closed_verified") is True:
        return None
    said = []
    if qa.get("verification_status") == "environment_blocked" or qa.get("verification_error"):
        said.append(f"封闭核验没有做成（{qa.get('verification_error')}）")
    top = qa.get("topology") or {}
    count = lambda v: len(v) if isinstance(v, (list, tuple)) else int(v)
    bad = [(name, count(top[key])) for key, name in (("boundary_edges", "开口的边"), ("nonmanifold_edges", "非流形边"), ("inconsistent_winding_edges", "绕向不一致的边"),
                                                     ("invalid_faces", "坏面"), ("degenerate_faces", "退化面"), ("duplicate_faces", "重复面")) if top.get(key)]
    if bad:
        said.append("不封闭（" + "、".join(f"{name} {n} {'条' if '边' in name else '个'}" for name, n in bad) + "）")
    if qa.get("components") not in (None, 1):
        said.append(f"分成 {qa['components']} 块")
    if qa.get("vertex_manifold") is False:
        said.append("顶点不是流形")
    if qa.get("self_intersection_pairs"):
        said.append(f"自交 {qa['self_intersection_pairs']} 对")
    return "；".join(said) or "没有通过封闭核验"


def model(doc, ot, lp, ue, source, flagged=()):
    """搭表域模型并对图。doc 是图纸的 ezdxf 文档；flagged 是同一列里读数分得开的线的句柄（只列不计）。做不了时抛 Blocked（原因带数字）。"""
    asym = getattr(lp, "asymmetry", None)                                 # 左右舷的证据（lines.asymmetry_evidence，由调用方算好挂在 lp 上）
    if asym and asym.get("explicit") and not getattr(lp, "symmetry_declared", False):
        raise Blocked("asymmetric_hull: 图上有明确的非对称证据——" + asym["text"] + "。表域模型是左舷按右舷的镜像，做不了非对称船体，没有建模",
                      table_summary=ot.summary(), asymmetry=asym)
    g = grid_of(ot, lp, ue)
    block, alternatives = complete_block(g)
    kinds = {}
    for c in g["cells"].values():
        kinds[c["provenance"]] = kinds.get(c["provenance"], 0) + 1
    summary = dict(table_summary=ot.summary(), table_cells=kinds, columns_unused=g["notes"])
    if block is None:
        raise Blocked("fallback_no_complete_domain: 型值表的格子里找不出一块“至少两站、至少两层都印着数”的完整表域（各格的情况："
                      + "、".join(f"{KIND_NAME[k]} {n} 格" for k, n in sorted(kinds.items())) + "）。历史链的船壳算法（geometry.build_shell）只搭四角都有数的格子、"
                      "格子齐全才封得上盖，所以搭不出封闭的模型。", **summary)
    rows = rows_of(g, block)
    specs, dropped = curve_specs(lp, ue, g["levels"], source, flagged)
    curves, failed = read_curves_safely(doc, specs)
    mesh, evidence, detail = build_shell(rows, curves, True, True)
    qa = quality(mesh)
    problem = mesh_problem(qa)
    if qa.get("closed_verified") is not True:
        raise Blocked("fallback_mesh_not_verified: 备用路径搭出来的网格没有通过封闭核验（" + problem + "），没有导出 GLB。", mesh=qa, **summary)
    xs = np.array(g["xs"][block["i0"]:block["i1"] + 1])
    zs = np.array([l["z"] for l in g["levels"][block["k0"]:block["k1"] + 1]])
    inside = [g["stations"][i] for i in range(block["i0"], block["i1"] + 1)]
    low = [g["bottom_m"][s] - zs[0] for s in inside if g["bottom_m"].get(s) is not None]          # 各站船底离最低一层多高（负数：船底在最低一层之上，模型比船体多出一块）
    high = [g["deck_z_m"][s] - zs[-1] for s in inside if g["deck_z_m"].get(s) is not None]
    gaps = dict(船底对最低一层_m=[round(min(low), 4), round(max(low), 4)] if low else None, 甲板边线对最高一层_m=[round(min(high), 4), round(max(high), 4)] if high else None,
                note="表域两头各差多少（米，表域内各站的最小、最大）。船底对最低一层：表里的船底高度减最低一层的高度——正数是船底在最低一层下面，这一段没有建；"
                     "负数是船底比最低一层高，模型在这里比船体多出一块（表域只能一层层等高，搭不出往上翘的船底）。甲板边线对最高一层同理。表里没有这一列时是 None，不猜")
    outside = [dict(station=g["stations"][i], level=[l["role"], l["param"], l["z"]], **g["cells"][(i, j)])
               for i in range(len(g["stations"])) for j, l in enumerate(g["levels"]) if not (block["i0"] <= i <= block["i1"] and block["k0"] <= j <= block["k1"])]
    dims, size = compare_with_dimensions(lp, mesh.bounds, gaps)
    cmp_ = compare_with_curves(curves, mesh, g, block, ot, lp, ue, set(flagged))
    # 放行依据（QA-08B）：封闭核验只说明这一块表域是水密的。放行的是“核过的表域＋图上的边界证据”支撑的局部几何，三样分开写，不把水密当成覆盖了整船
    x_all = np.array(g["xs"], float)
    tops = [v for v in g["deck_z_m"].values() if v is not None]
    bots = [v for v in g["bottom_m"].values() if v is not None]
    spans = dict(船长=[float(xs[-1] - xs[0]), float(x_all[-1] - x_all[0])],
                 高度=[float(zs[-1] - zs[0]), float((max(tops) if tops else zs[-1]) - (min(bots) if bots else zs[0]))])
    line_ev = {k: dict(cmp_["totals"][k], inside=int(sum(r["inside"] for r in cmp_[k] if not r["flagged"])),
                       outside=int(sum(r["outside"] for r in cmp_[k] if not r["flagged"]))) for k in ("waterlines", "sections", "buttocks")}
    admission = dict(
        scope="局部几何（表域模型），不是完整的整船船壳",
        basis="三样都成立才导出：① 封闭核验（历史链 geometry.quality）通过——它只说明这一块表域是水密的，不说明覆盖了整船；"
              "② 表域核过——每一格都是型值表印着数的格（逐格带句柄），取格子齐全的一块；"
              "③ 物理边界证据对过——图上的水线、剖面、纵剖线落在表域范围内的点，和带单位的尺寸文字，都和模型比过，差多少照实列在下面（只报，不卡数值）",
        封闭核验="通过；只说明这一块表域是水密的",
        表域=dict(建了的格=int(block["cells"]), 全表的格=int(g["breadth"].size), 没建的格=len(outside),
                 派生补的格=sum(1 for r in rows if r["provenance"] == "inferred_from_lines"),
                 x_range_m=[float(xs[0]), float(xs[-1])], z_range_m=[float(zs[0]), float(zs[-1])],
                 note="覆盖率_按型值表：表域的长度比型值表全部站号的长度、表域的高度比（表里印的甲板边线高度的最高值到船底高度的最低值；没有这两列时比到最高一层和最低一层）"),
        覆盖率_按型值表={k: (round(v[0] / v[1], 4) if v[1] > 0 else None) for k, v in spans.items()},
        覆盖率_按尺寸文字={k: v["covered"] for k, v in dims.items() if v.get("covered") is not None},
        边界证据=dict(图上的线=line_ev,
                      印着的纵剖线={kk: cmp_["printed_buttocks"].get(kk) for kk in ("n", "mean_mm", "max_mm")},
                      带单位的尺寸={k: dict(差多少_m=v.get("short_by_m"), 覆盖=v.get("covered")) for k, v in dims.items()}),
        没有做的="不在格子之间加密细分去顶替缺的证据：表里没有数的格、表域以外的站和层就是没有建；图上的线只拿来对，不拿来补数、改数")
    return dict(admission=admission, grid=g, block=block, rows=rows, curves=curves, dropped=dropped, failed=failed, mesh=mesh, evidence=evidence, detail=detail, qa=qa, problem=problem,
                kinds=kinds, inferred=sum(1 for r in rows if r["provenance"] == "inferred_from_lines"), outside=outside,
                domain=dict(stations=[g["stations"][i] for i in range(block["i0"], block["i1"] + 1)], x_range_m=[float(xs[0]), float(xs[-1])], n_stations=int(block["length"]),
                            levels=[[l["role"], l["param"], l["z"]] for l in g["levels"][block["k0"]:block["k1"] + 1]], z_range_m=[float(zs[0]), float(zs[-1])], n_levels=int(block["levels"]),
                            cells=int(block["cells"]), volume_estimate_m3=block["volume_m3"], selection_rule="格子齐全的连续站 × 连续层里，覆盖的船体体积（按型值表的半宽粗估，两舷）最大的一块；体积相同再比格子数、层数",
                            inferred_cells=sum(1 for r in rows if r["provenance"] == "inferred_from_lines"),
                            whole_table=dict(cells=int(g["breadth"].size), stations=len(g["stations"]), levels=len(g["levels"]), by_provenance=kinds),
                            另有哪几块=alternatives, columns_unused=g["notes"], 没建的高度=gaps),
                curves_vs_model=cmp_, dimensions_vs_model=dims, size_m=size)


def notes_and_weak(res, lp):
    """备用路径固定的和看情况的两拨文字：返回 (弱项, 假设)。只说表域模型自己的事；配准强弱、含义没定的列、矛盾的格由调用方照高精度路径的写法补上。"""
    dm, kinds = res["domain"], res["kinds"]
    weak = ["fallback_table_domain: 备用几何建模路径出的表域模型：型值表印着数的每一格落在网格的格点上，格点之间沿船长、沿高度都是直线，上下两头、首尾两端按表域封平。"
            "它不是型表面——甲板边线、梁拱、舷弧、首尾的形状、表里没有数的部分都没有建。它是只覆盖表域的局部几何，不是完整的整船船壳。最多定到视觉展示。"]
    assumed = ["表域模型：格点之间是直线（每一条水线是一道折角），两头封平，没有光顺；型值表印着的数就是格点，图上的曲线不拿来补数、不拿来改数。",
               "左右按型值表的半宽镜像（对称假设）。"]
    whole = dm["whole_table"]
    if dm["cells"] < whole["cells"]:
        others = "、".join(f"{KIND_NAME[k]} {n} 格" for k, n in sorted(dm["whole_table"]["by_provenance"].items()) if k not in DRAWN_ONLY)
        printed_out = whole["by_provenance"].get("drawing", 0) + whole["by_provenance"].get("inferred_from_lines", 0) - sum(1 for r in res["rows"] if r["provenance"] in DRAWN_ONLY)
        rest = "、".join(f"{KIND_NAME[k]} {n} 格" for k, n in sorted(whole["by_provenance"].items()) if k not in DRAWN_ONLY)
        weak.append(f"fallback_domain_cut: 表域只取了格子齐全、覆盖的船体体积最大的一块：{dm['x_range_m'][0]:g}–{dm['x_range_m'][1]:g} 米、{dm['z_range_m'][0]:g}–{dm['z_range_m'][1]:g} 米，"
                    f"{dm['n_stations']} 站 × {dm['n_levels']} 层共 {dm['cells']} 格；型值表一共 {whole['cells']} 格，其余 {whole['cells'] - dm['cells']} 格不在这块里，没有建"
                    f"（图上印了数的 {printed_out} 格" + (f"；{rest}" if rest else "") + "）。这是局部几何，不是完整的整船船壳：网格封闭只说明这一块表域是水密的。"
                    "完整清单见 quality.json 的“表域·没建的部分”；另有哪些块可以取见“另有哪几块”；放行依据见“准入依据”")
    if dm["inferred_cells"]:
        weak.append(f"fallback_inferred_cells: 表域里有 {dm['inferred_cells']} 格是空格按图上的线核过补的（“同上”“同左”，派生），不是图上印着的数")
    if dm["columns_unused"]:
        weak.append("fallback_columns_unused: 型值表里有列表域模型用不上：" + "；".join(dm["columns_unused"]))
    if res["dropped"]:
        weak.append(f"fallback_curves_not_used: 有 {len(res['dropped'])} 条认出身份的线所在的高度定不下来，没有拿它核格子点（见 quality.json 的“没读进来的曲线”）")
    if res["failed"]:
        weak.append(f"fallback_curves_unreadable: 有 {len(res['failed'])} 条认出身份的线读不成曲线（见 quality.json 的“没读进来的曲线”）")
    if not strong(lp):
        weak.append(f"weak_registration: 三个视图认出的线不够多（共 {strength(lp)} 条），或横剖线图没对上")
    return weak, assumed


def export(out, res, engineering=False):
    """按坐标契约导出 GLB（历史链的 export_mesh：写完回读核对，顶点误差超过 1e-5 米或没通过封闭核验就删掉文件、报错）。"""
    return export_mesh(out / "hull.glb", res["mesh"], contract("vessel", [0.0, 0.0, 0.0]), mode="research")


def quality_report(res, rec):
    """表域模型的质量证据：网格与拓扑（给定级用）、表域的范围和没建的部分、对图上的线和尺寸、历史链自己的记录。"""
    qa, d, cmp_ = res["qa"], res["detail"], res["curves_vs_model"]
    return dict(名称="lines-plan-fallback", 路径="备用几何建模路径：历史链 geometry.build_shell 搭的表域模型", engineering_approved=False, formal_calculation_authorized=False,
                来源=dict(file=rec["source"]["file"], sha256=rec["source"]["sha256"], dxf_sha256=rec["dxf"]["sha256"], skill_version=rec.get("skill_version")),
                网格与拓扑=dict(qa, 没过的原因=res["problem"]),
                准入依据=res["admission"],
                表域=dict(res["domain"], 没建的部分=[dict(station=o["station"], level=o["level"], provenance=KIND_NAME[o["provenance"]], raw=o["raw"]) for o in res["outside"]],
                          约束曲线=dict(进了建模的=[c["handle"] for c in res["curves"] if c["use"] == "constraint"], 只当留出的=[c["handle"] for c in res["curves"] if c["use"] != "constraint"],
                                      说明="进了建模的水线和剖面是 geometry.build_shell 的约束：只拿来核格子点上的读数（差到 1 毫米以外的格记成施工冲突，只记不改）；完整表域里没有空格可补。"
                                           "身份没定（同一列里有读数分得开的线）的只当留出")),
                图上的线_对模型=cmp_, 图上的尺寸=res["dimensions_vs_model"], 没读进来的曲线=res["failed"] + res["dropped"],
                历史链的记录=dict(施工冲突=d["conflicts"][:50], 施工冲突条数=len(d["conflicts"]), 补的格=d["derived_values"][:50], 补的格条数=len(d["derived_values"]),
                                 退化的三角形=d["coincident_degenerate_candidates_removed"], 格网=d["grid_shape"], 带来源的面=len(res["evidence"]),
                                 说明="geometry.build_shell 自己记的：施工冲突是图上的线在格子点上的读数和印的数差到 1 毫米以外的格（只记不改）；补的格是拿线补上的空格（完整表域里应当是 0）"),
                主尺度_m={k: round(v, 4) for k, v in res["size_m"].items()}, 体积_表域_m3=float(qa["signed_volume_m3"]),
                说明="表域模型不是型表面：印着的数就是格点，格点之间是直线；这些数字说明它离图上的线多远、覆盖到哪儿，不是它有多准。最多定到视觉展示。")
