"""合成型线图套件：一组“船型 × 画法”的变体，各自 生成图纸 → 型线图整船路径 → 独立评分，汇总成一张表。

用途：看型线图整船路径在没见过的船型、画法、单位、比例、旋转、镜像、样条种类、型值表写法下对不对；每改一次流程都跑一遍，逐项与上一次比。
只含合成船型（随意取的圆整数），不含任何真实船舶的数据。

用法：
  python -I benchmarks/lines-plan/run_suite.py --out <目录> [--only <名字>,…] [--skip-score] [--skip-run]
写出：<目录>/<名字>/<名字>.dxf、<名字>.truth.json、run/（流程的输出）、score.json；以及 <目录>/suite.json、REPORT.md。
--skip-run：目录里已经有 run/ 的不再跑流程，只重新评分（改了评分器时用）。
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parents[1]
sys.path.insert(0, str(HERE))
import score as S                                             # noqa: E402
from synth_lines_plan import CASES                            # noqa: E402

SCHEMA = "synthetic-lines-plan-suite/1"

# 名字：(船型, 画法的覆盖项)。前面的三行是三种船型按默认画法画的，是基线；后面每个变体只改一两样东西。
VARIANTS = [
    ("boxy", "boxy", {}),
    ("knuckle", "knuckle", {}),
    ("round", "round", {}),
    ("boxy_mm50", "boxy", dict(units_per_m=20.0)),                                  # 1:50 的毫米图
    ("boxy_m", "boxy", dict(units_per_m=1.0, insunits=6)),                          # 图纸单位是米
    ("boxy_cm", "boxy", dict(units_per_m=100.0, insunits=5)),                       # 图纸单位是厘米
    ("boxy_nounits", "boxy", dict(insunits=0)),                                     # 头里不写单位
    ("boxy_rot90", "boxy", dict(rot=90)),
    ("boxy_rot180", "boxy", dict(rot=180)),
    ("boxy_rot270", "boxy", dict(rot=270)),
    ("boxy_mirror", "boxy", dict(mirror=True)),
    ("boxy_fit_only", "boxy", dict(curve="fit_only")),                              # 只有拟合点的样条
    ("boxy_polyline", "boxy", dict(curve="polyline")),
    ("boxy_fit8", "boxy", dict(fit_points=8)),                                       # 每条曲线只用 8 个点
    ("boxy_table_cm", "boxy", dict(table_quantum=0.01)),                            # 型值表数字是厘米整数
    ("boxy_table_dm", "boxy", dict(table_quantum=0.1)),                             # 分米整数
    ("boxy_table_dec", "boxy", dict(table_decimals=3)),                             # 带三位小数的米
    ("boxy_blank_above", "boxy", dict(blank="above")),                              # 留空 = 同上
    ("boxy_no_slash", "boxy", dict(slash=False)),                                   # 没有的格留空（异常画法）
    ("boxy_rowlines", "boxy", dict(drop_row_lines=(3, 9, 15))),                     # 抽掉几根行线
    ("boxy_one_text", "boxy", dict(one_text=True, label_units=False)),
    ("boxy_bigfont", "boxy", dict(bigfont_escape=True)),
    ("boxy_body_all", "boxy", dict(body_stations="all")),
    ("boxy_body_few", "boxy", dict(body_stations=[0, 4, 10, 16, 20])),
    ("boxy_rdim", "boxy", dict(bilge_evidence="rdim")),
    ("boxy_no_bilge", "boxy", dict(bilge_evidence="none")),
    ("boxy_noise", "boxy", dict(noise_mm=0.5, seed=7)),
    ("boxy_shift", "boxy", dict(shift=(-20000.0, 30000.0))),
    ("knuckle_rot_mirror", "knuckle", dict(rot=90, mirror=True, units_per_m=20.0)),
    ("boxy_deck_center", "boxy", dict(deck_center=True)),                           # 纵剖面图里画了甲板中线：梁拱的分布可以从图上取
    ("knuckle_deck_center", "knuckle", dict(deck_center=True)),
    ("boxy_labelled", "boxy", dict(grid=True, deck_same=True)),                       # 格子线都标注、甲板边线两列同名（真实图纸的画法）
    ("knuckle_labelled", "knuckle", dict(grid=True, deck_same=True, stop_at_knuckle=True)),   # 同上，另有折角的站剖面画到折角线为止
    ("round_mm25", "round", dict(units_per_m=40.0, curve="fit_only")),
    ("round_noise", "round", dict(noise_mm=1.0, seed=3, table_quantum=0.01)),
    ("boxy_rot37", "boxy", dict(rot=37)),                                         # 整张图斜着画了一个任意的角度（扫描件常见）
    ("boxy_transposed", "boxy", dict(table_transposed=True)),                      # 型值表转置着画：站号沿一行、项目沿一列
    ("boxy_en", "boxy", dict(headers="en")),                                       # 表头、说明文字用英文
    ("boxy_borderless", "boxy", dict(table_lines=False)),                          # 型值表不画行线、列线
    ("boxy_table_x", "boxy", dict(table_x=True)),                                   # 型值表多一列“纵向位置(m)”：站号和纵向坐标并存，纵向坐标不当站号（Issue #109）
    ("boxy_wl_compound", "boxy", dict(wl_headers="compound")),                      # 水线表头把编号和带单位的高度写在一起：“WL1 0.500m”
    ("boxy_tr_x_compound", "boxy", dict(table_transposed=True, table_x=True, wl_headers="compound")),   # 转置、纵向位置、复合表头三样叠加
    ("boxy_text_small", "boxy", dict(text_m=0.2)),                                 # 字高只有平常的一半多：字和站距、线长的比例都变了
    ("boxy_text_big", "boxy", dict(text_m=0.6)),                                   # 字高比平常大七成
    ("boxy_text_narrow", "boxy", dict(text_style="narrow")),                       # 窄体（宽度因子 0.6）加 20 度倾斜的字样
    ("boxy_mtext", "boxy", dict(text_entity="mtext")),                             # 说明文字和表格里都用多行文字写
    ("boxy_cell_left", "boxy", dict(cell_align="LEFT")),                           # 表格子里的文字左下对齐（平常是居中）
]


def run(cmd, log):
    t = time.time()
    with open(log, "w", encoding="utf-8") as f:
        r = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT)
    return r.returncode, time.time() - t


def pick(d, *keys):
    for k in keys:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def summarize(score, run_dir):
    """一行汇总：流程自己的数字（回执、quality.json）和独立评分器的数字分开列。"""
    rec, q = {}, {}
    try:
        rec = json.loads((run_dir / "receipt.json").read_text(encoding="utf-8"))
        q = json.loads((run_dir / "quality.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    s = score or {}
    row = dict(
        回执状态=rec.get("status"), 回执退出码=rec.get("exit"), 弱项=rec.get("weak") or [], 假设条数=len(rec.get("assumptions") or []),
        认出的剖面站号=pick(q, "横剖线图剖面", "站号"),
        流程_型值表对网格_平均毫米=pick(q, "型值表_对网格", "平均毫米"), 流程_型值表对网格_最大毫米=pick(q, "型值表_对网格", "最大毫米"),
        流程_剖面_平均毫米=pick(q, "横剖线图剖面", "平均毫米"), 流程_剖面_最大毫米=pick(q, "横剖线图剖面", "最大毫米"), 流程_剖面_不到10毫米=pick(q, "横剖线图剖面", "不到10毫米的剖面"),
        流程_排水差百分比={k: v.get("差百分比") for k, v in (q.get("排水体积") or {}).items() if isinstance(v, dict)},
        流程_网格=pick(q, "网格"),
        评分_有网格=("error" not in s), 评分_错误=s.get("error"),
    )
    if "error" not in s:
        c = s["剖面"]
        row.update(
            评分_封闭=s["网格"]["closed_verified"], 评分_自交对=s["网格"]["self_intersection_pairs"], 评分_顶点=s["网格"]["顶点"],
            评分_各圈_最大毫米=c["每圈最大误差"]["最大毫米"], 评分_各圈_平均毫米=c["每圈最大误差"]["平均毫米"], 评分_最差圈x=c["最差的圈"]["x"],
            评分_画了剖面的站_最大毫米=pick(c, "分区", "画了剖面的站上", "每圈最大误差", "最大毫米"), 评分_画了剖面的站_平均毫米=pick(c, "分区", "画了剖面的站上", "每圈最大误差", "平均毫米"),
            评分_最后一站到首柱头_最大毫米=pick(c, "分区", "最后一站到首柱头", "每圈最大误差", "最大毫米"), 评分_最后一站到首柱头_平均毫米=pick(c, "分区", "最后一站到首柱头", "每圈最大误差", "平均毫米"),
            评分_面积差_最大百分比=c["面积差百分比"]["最大绝对值"],
            评分_半宽_最大毫米=s["半宽"]["差毫米"]["最大绝对值"], 评分_半宽_平均毫米=s["半宽"]["差毫米"]["平均绝对值"],
            评分_半宽_不到5毫米=s["半宽"]["差毫米"]["不到5毫米"], 评分_半宽_格数=s["半宽"]["格数"],
            评分_排水差百分比={k: v["差百分比"] for k, v in s["排水体积"].items()},
            评分_主尺度差毫米={k: v["差毫米"] for k, v in s["主尺度"].items()},
            评分_曲面_最大毫米=s["曲面"]["全部"]["最大毫米"], 评分_曲面_平均毫米=s["曲面"]["全部"]["平均毫米"],
            评分_图的误差_最大毫米=pick(s, "图的误差", "全部", "最大毫米"),
        )
    return row


def fmt(v):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.3g}"
    return str(v)


def report(rows):
    L = ["# 合成型线图套件结果", "",
         "由 `benchmarks/lines-plan/run_suite.py` 生成。每个变体：合成图纸 → `scripts/lines_plan.py` → `benchmarks/lines-plan/score.py`（对解析真值）。", "",
         "长度是毫米，体积是相对误差（%）。评分器的数是对真值的；流程自己的数是它自检的，两者分开看。", ""]
    cols = [("回执状态", "回执状态"), ("各圈最大", "评分_各圈_最大毫米"), ("各圈平均", "评分_各圈_平均毫米"), ("画了的站 最大", "评分_画了剖面的站_最大毫米"),
            ("最后一站到首柱头 平均", "评分_最后一站到首柱头_平均毫米"), ("半宽 最大", "评分_半宽_最大毫米"), ("半宽 不到5毫米", "评分_半宽_不到5毫米"), ("半宽 格数", "评分_半宽_格数"),
            ("曲面 最大", "评分_曲面_最大毫米"), ("曲面 平均", "评分_曲面_平均毫米"), ("型宽差", "评分_主尺度差毫米"), ("排水差%", "评分_排水差百分比"),
            ("图自身的误差", "评分_图的误差_最大毫米"), ("封闭", "评分_封闭"), ("自交对", "评分_自交对"),
            ("流程 型值表对网格", "流程_型值表对网格_最大毫米"), ("流程 剖面最大", "流程_剖面_最大毫米"), ("流程 认出的剖面", "认出的剖面站号"), ("弱项", "弱项")]
    L.append("| 变体 | " + " | ".join(c[0] for c in cols) + " |")
    L.append("|" + "---|" * (len(cols) + 1))
    for name, r in rows.items():
        cells = []
        for _, k in cols:
            v = r.get(k)
            if k == "评分_主尺度差毫米" and isinstance(v, dict):
                v = v.get("型宽")
            if k in ("评分_排水差百分比", "流程_排水差百分比") and isinstance(v, dict):
                v = "; ".join(f"{kk.split(' 吃水')[0]} {fmt(vv)}" for kk, vv in v.items())
            if k == "认出的剖面站号" and isinstance(v, list):
                v = f"{len(v)} 个" + ("" if "评分_画了剖面的站_最大毫米" in r else "")
            if k == "弱项" and isinstance(v, list):
                v = "; ".join(str(x) for x in v) or "无"
            cells.append(fmt(v).replace("|", "/"))
        L.append(f"| {name} | " + " | ".join(cells) + " |")
    bad = [n for n, r in rows.items() if not r.get("评分_有网格")]
    if bad:
        L += ["", "没有网格可评的变体：" + "、".join(f"{n}（{rows[n]['评分_错误'] or rows[n]['回执状态']}）" for n in bad)]
    return "\n".join(L) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--only", default="", help="只跑这些变体（逗号分隔）")
    p.add_argument("--skip-run", action="store_true", help="已经有 run/ 的不再跑流程")
    p.add_argument("--skip-score", action="store_true", help="只跑流程，不评分")
    a = p.parse_args()
    only = {s.strip() for s in a.only.split(",") if s.strip()}
    py = [sys.executable, "-I"]
    rows, detail = {}, {}
    for name, case, style in VARIANTS:
        if only and name not in only:
            continue
        d = a.out / name
        d.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        dxf, truth = d / f"{case}.dxf", d / f"{case}.truth.json"          # 发生器按船型起名；每个变体一个目录，不会混
        gen_rc, gen_s = run(py + [str(HERE / "synth_lines_plan.py"), "--case", case, "--out", str(d), "--style", json.dumps(style)], d / "gen.log")
        run_rc, run_s = (None, 0.0)
        if gen_rc == 0 and not (a.skip_run and (d / "run" / "receipt.json").is_file()):
            run_rc, run_s = run(py + [str(SKILL / "scripts" / "lines_plan.py"), str(dxf), "--out", str(d / "run")], d / "run.log")
        sc = None
        if gen_rc == 0 and not a.skip_score:
            try:
                sc = S.score(d / "run", truth, dxf, 0.2)
            except Exception as e:                                  # 评分器自己出错也记下来，不让整个套件停下来
                sc = dict(error=f"评分器出错：{type(e).__name__}: {e}")
            (d / "score.json").write_text(json.dumps(sc, ensure_ascii=False, indent=1), encoding="utf-8")
            (d / "score.log").write_text(S.report(sc) + "\n", encoding="utf-8")
        rows[name] = dict(船型=case, 画法=style, 生成退出码=gen_rc, 流程退出码=run_rc, 用时秒=dict(生成=round(gen_s, 1), 流程=round(run_s, 1), 合计=round(time.time() - t0, 1)),
                          **summarize(sc, d / "run"))
        detail[name] = sc
        print(f"{name}: 生成 {gen_rc}，流程 {run_rc}，" + (f"各圈最大 {rows[name].get('评分_各圈_最大毫米')} 毫米" if sc and "error" not in sc else f"评分 {rows[name].get('评分_错误') or '跳过'}"), flush=True)
    old = {}
    if (a.out / "suite.json").is_file():
        try:
            old = json.loads((a.out / "suite.json").read_text(encoding="utf-8")).get("rows", {})
        except ValueError:
            old = {}
    old.update(rows)
    (a.out / "suite.json").write_text(json.dumps(dict(schema=SCHEMA, rows=old), ensure_ascii=False, indent=1), encoding="utf-8")
    (a.out / "REPORT.md").write_text(report(old), encoding="utf-8")


if __name__ == "__main__":
    main()
