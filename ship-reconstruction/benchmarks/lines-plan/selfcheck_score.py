"""评分器自检：拿真值解析面直接织一张网格（不经过被检验的型线图流程），写成带同样坐标契约的 hull.glb，再让 score.py 评它。

一张“应当几乎零误差”的网格：评分器若在它身上量出明显的误差，那是评分器自己的底噪（真值折线怎么取、怎么切、怎么量），
不能算到被检验的流程头上。再用两张故意弄歪的网格看评分器量不量得出来：半宽放大 1%（型宽、体积都该变），
船长放大 0.1%（总长该多出千分之一）。
织网格的圈是“折点都在的真值折线按围长等分取点”，相邻两圈直着连过去，所以首柱头前剖面变得快的那一段会有几毫米到十几毫米的离散误差，
这是这张网格自己的，不是评分器的。

用法：
  python -I benchmarks/lines-plan/selfcheck_score.py --out <目录> [--case boxy,knuckle,round] [--dx 0.2] [--n 600]
写出：<目录>/<船型>/<exact|y+1%|x+0.1%>/（hull.glb、receipt.json、score.json、score.log）和 <目录>/<船型>.log、<目录>/selfcheck.json。
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import trimesh

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
sys.path.insert(0, str(HERE))
from coordinate_contract import contract, export_mesh          # noqa: E402
from linesplan.hull import cap_tris                            # noqa: E402  端盖剖分：与流程同一个函数（任何正确的剖分得到的面都一样）
import score as S                                             # noqa: E402
from synth_lines_plan import CASES, Hull, build               # noqa: E402

VARIANTS = (("exact", {}), ("y+1%", dict(yscale=1.01)), ("x+0.1%", dict(xscale=1.001)))


def exact_section(hull, x, n_half):
    """x 处整个横剖面的真值折线 (y, z)：y 为正一侧的半剖面按围长等分取 n_half 个点（折点都在的真值折线先加密到 1 毫米再取，取到的点都落在真值上），
    平底边线、折角这两个折点用离它最近的那个取样点放上去（不这样的话连起来会把折角切掉一截）。各圈点数相同，才能逐点连成侧面。
    首端退化成一点时返回 None。"""
    P, _, (zk, zd, yd, yb, rc, hk) = hull._pieces(x, 240)
    if len(P) < 2 or (yd <= 1e-9 and abs(zd - zk) <= 1e-9):
        return None
    P = np.column_stack([P[:, 0], zk + P[:, 1]])
    Q = np.vstack([np.linspace(a, b, max(2, int(math.hypot(*(b - a)) / 0.001) + 2))[:-1] for a, b in zip(P, P[1:])] + [P[-1:]])
    u = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(Q, axis=0).T))])
    t = np.linspace(0.0, 1.0, n_half)
    half = np.column_stack([np.interp(t, u / u[-1], Q[:, 0]), np.interp(t, u / u[-1], Q[:, 1])])
    uP = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(P, axis=0).T))])      # 折点各自在围长上的位置
    for v in (np.array([yb, zk]) if yb > 1e-9 else None,
              np.array([yd, zk + hk]) if (hk is not None and hk < zd - zk - 1e-9) else None):
        if v is not None:
            k = int(np.argmin(np.hypot(*(P - v).T)))
            assert np.hypot(*(P[k] - v)) < 1e-9, "折点不在真值折线上"
            half[int(np.argmin(np.abs(t - uP[k] / uP[-1])))] = v
    n = len(half)
    ys = np.linspace(yd, -yd, 81)[1:]                              # 最后一个点就是 y 为负一侧的甲板边线
    port = half[::-1].copy()
    port[:, 0] *= -1
    ring = np.vstack([half, np.column_stack([ys, [hull.deck_z(x, y) for y in ys]]), port[1:-1]])
    for v in (np.array([yd, zd]), np.array([-yd, zd])):           # 左右两舷的甲板边线也是直角折点
        ring[int(np.argmin(np.hypot(*(ring - v).T)))] = v
    return ring


def build_mesh(hull, dx, n_half, yscale=1.0, xscale=1.0):
    """真值面织网格：每隔 dx 米一圈，相邻两圈逐点连成侧面，两端用端盖封上（首端退化成一点就从最后一圈收到顶点）。"""
    xs = np.r_[np.arange(0.0, hull.x_tip, dx), hull.x_tip]
    secs = [exact_section(hull, x, n_half) for x in xs]
    apex = secs[-1] is None
    rings = [r for r in secs if r is not None]
    n = len(rings[0])
    xr = [x for x, r in zip(xs, secs) if r is not None]
    V = np.vstack([np.column_stack([np.full(n, x), r]) for x, r in zip(xr, rings)])
    F = []
    for k in range(len(rings) - 1):
        a, b = k * n, (k + 1) * n
        i = np.arange(n)
        F += np.column_stack([a + i, b + (i + 1) % n, b + i]).tolist()        # 法线朝外（+y 一侧）
        F += np.column_stack([a + i, a + (i + 1) % n, b + (i + 1) % n]).tolist()
    if apex:                                                       # 从最后一圈收到顶点
        zk, zd = hull.params(hull.x_tip)[0], hull.params(hull.x_tip)[1]
        off = len(V)
        V = np.vstack([V, [[hull.x_tip, 0.0, 0.5 * (zk + zd)]]])
        a = (len(rings) - 1) * n
        F += np.column_stack([a + np.arange(n), a + (np.arange(n) + 1) % n, np.full(n, off)]).tolist()
    else:                                                          # 首端还有剖面：封一块平的端面（用最后一圈的顶点；逆时针，法线朝 +x）
        F += (np.array(cap_tris(rings[-1])) + (len(rings) - 1) * n).tolist()
    F += np.array(cap_tris(rings[0]))[:, ::-1].tolist()            # 船尾端盖：用第一圈的顶点；顺时针，法线朝 -x
    m = trimesh.Trimesh(V, np.array(F), process=False)
    if not m.is_winding_consistent:
        raise SystemExit("侧面与端盖方向对不上")
    if m.volume < 0:
        m.invert()
    V = m.vertices.copy()
    V[:, 1] *= yscale
    V[:, 0] *= xscale
    m = trimesh.Trimesh(V, m.faces.copy(), process=False)
    if m.volume < 0:
        m.invert()
    return m


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--case", default="boxy,knuckle,round")
    p.add_argument("--dx", type=float, default=0.2, help="圈的间距（米）")
    p.add_argument("--n", type=int, default=600, help="每圈半剖面的点数")
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    res = {}
    for case in [c.strip() for c in a.case.split(",") if c.strip()]:
        root = a.out / case
        gen = root / "gen"
        _, t = build(CASES[case], None, gen)
        truth = gen / f"{case}.truth.json"
        hull = Hull(CASES[case])
        res[case] = {}
        for name, kw in VARIANTS:
            d = root / name
            d.mkdir(parents=True, exist_ok=True)
            m = build_mesh(hull, a.dx, a.n, **kw)
            export_mesh(d / "hull.glb", m, contract("vessel", [0.0, 0.0, 0.0]), mode="research")
            (d / "receipt.json").write_text(json.dumps(dict(status="selfcheck", weak=[], assumptions=[])), encoding="utf-8")
            s = S.score(d, truth, None, 0.2)
            (d / "score.json").write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
            (d / "score.log").write_text(S.report(s) + "\n", encoding="utf-8")
            c = s["剖面"]
            res[case][name] = dict(
                网格={k: s["网格"][k] for k in ("closed_verified", "self_intersection_pairs", "vertex_manifold", "components", "退化三角形")},
                主尺度=s["主尺度"], 各圈最大误差=c["每圈最大误差"], 最差的圈=c["最差的圈"],
                分区={k: v["每圈最大误差"]["最大毫米"] for k, v in c["分区"].items()},
                面积差百分比=c["面积差百分比"], 半宽=s["半宽"]["差毫米"], 排水体积=s["排水体积"],
                曲面=s["曲面"]["全部"], 曲面分组={k: [v["最大毫米"], v["平均毫米"]] for k, v in s["曲面"]["分组"].items()})
        lines = [f"== {case}"]
        for name, r in res[case].items():
            lines.append(f"  {name}: 封闭 {r['网格']['closed_verified']}，自交 {r['网格']['self_intersection_pairs']} 对；各圈最大误差 最大 {r['各圈最大误差']['最大毫米']}、平均 {r['各圈最大误差']['平均毫米']} 毫米"
                         f"（最差的一圈 x={r['最差的圈']['x']}，{r['最差的圈']['区域']}）；半宽最大 {r['半宽']['最大绝对值']} 毫米；"
                         f"型宽差 {r['主尺度']['型宽']['差毫米']} 毫米，总长差 {r['主尺度']['总长']['差毫米']} 毫米；排水差 "
                         + "，".join(f"{k.split(' 吃水')[0]} {v['差百分比']}%" for k, v in r["排水体积"].items())
                         + f"；曲面 最大 {r['曲面']['最大毫米']}、平均 {r['曲面']['平均毫米']} 毫米")
        text = "\n".join(lines) + "\n"
        (a.out / f"{case}.log").write_text(text, encoding="utf-8")
        print(text, end="")
    (a.out / "selfcheck.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
