#!/usr/bin/env python3
"""在图纸上按位置找图元（写布置表用）。读图工具（scripts/arrangement_read.py）读出的视图里，或者人工读定的坐标架里，
按位置找和轴线平行的直线、按字样找文字，给出句柄、它在船体坐标里的位置、长度和图层；也能说明几个句柄指的是什么。
找出来的写进布置表的 source，再交给装配工具（scripts/arrangement.py）互核。只读图、不改图。

用法：
  python scripts/arrangement_find.py --candidates <读图目录>/candidates.json --view <视图名> --drawing <图.dxf>
      [--vline x …] [--hline y …] [--range 起 止] [--tol 米] [--min-length 米] [--text 字样 …] [--anywhere] [--handles 句柄 …]
  python scripts/arrangement_find.py --drawing <图.dxf> --hand-view <视图名> --origin x y --units-per-m n --axes xz|xy|yz [--at x] [--flip]
      （后面各项同上）

  --vline x        第一个坐标是 x（米）的线：侧视图、俯视图里是竖线（横舱壁、舱壁、船首尾端面这一类），横剖面里是 y 处的纵线
  --hline y        第二个坐标是 y（米）的线：俯视图里是纵线（船侧、纵舱壁、舱口围板的纵边），侧视图、横剖面里是横线（高度线）
  --range 起 止    这些线在另一个坐标上的范围要落在这里（米）；不给就不限
  --tol            位置差多少米以内算同一处（缺省 0.05）
  --min-length     线至少多长（米，缺省 0.3；刻度线一类的短线这样就排除了）
  --text 字样      文字里含这个字样的（可以给几个，任中一个就算）；缺省只要落在这个视图里的，--anywhere 时全图都找
  --handles 句柄   说明这几个句柄指的是什么（类型、图层、文字、位置）
没有 --candidates 时用 --hand-view、--origin、--units-per-m、--axes（横剖面再给 --at）人工读定一个视图；
它的 source 记成假设，理由里要写明是人工读的、拿什么核过。

输出（JSON，写在标准输出上）：drawing、view（坐标架）、lines、texts、entities（--handles 的说明）、
cites（可以直接抄进布置表：视图名、线的句柄、字的句柄）、empty（哪一项什么都没找到）。
退出码：0 每项都找到了；10 有的项没找到（看 empty）；4 阻塞（图纸或读图结果读不了、视图名不对、参数矛盾）；1 失败（异常）。"""
import argparse
import json
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from arrangelib import crosscheck, find                                                # noqa: E402

EXIT = dict(complete=0, partial=10, blocked=4, failed=1)


def _num(v, what):
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what} 要写一个数") from None


def _pair(v, what):
    if not (isinstance(v, list) and len(v) == 2):
        raise ValueError(f"{what} 要写两个数")
    return [_num(t, what) for t in v]


def run(candidates, name, view_name, drawing, hand, vlines, hlines, span, tol, minlen, words, anywhere, handles):
    """返回 (状态, 结果字典)。参数不合规矩抛 ValueError（阻塞）。"""
    if (candidates is None) == (hand is None):
        raise ValueError("读图结果（--candidates）和人工读定的视图（--hand-view）要给一个，只给一个")
    if not (vlines or hlines or words or handles):
        raise ValueError("要找什么：--vline、--hline、--text、--handles 至少给一项")
    if vlines and hlines:
        raise ValueError("--vline 和 --hline 分两次找（它们在 --range 里的意思不一样）")
    if not tol > 0 or not minlen >= 0:
        raise ValueError("--tol 要大于零，--min-length 不能是负的")
    lo = hi = None
    if span is not None:
        lo, hi = sorted((_num(span[0], "--range"), _num(span[1], "--range")))
        if not hi >= lo:
            raise ValueError("--range 的止不能比起小")
    if candidates is not None:
        try:
            c = json.loads(Path(candidates).read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"读图结果不是合法的 JSON：{exc}") from None
        v = (c.get("views") or {}).get(view_name)
        if not isinstance(v, dict) or v.get("axes") not in crosscheck.AXES:
            raise ValueError(f"读图结果里没有视图 {view_name!r}（有的视图：{', '.join((c.get('views') or {})) or '无'}）")
        if v.get("drawing") and name and v["drawing"] != name:
            raise ValueError(f"视图 {view_name!r} 在图 {v['drawing']!r} 上，不是 {name!r}")
        view = dict(drawing=v["drawing"], origin=v["origin"], units_per_m=v["units_per_m"], axes=v["axes"], flip=bool(v.get("flip")),
                    band=v.get("band"), x_range=v.get("x_range"), source="reader")
    else:
        view = dict(drawing=name, origin=hand["origin"], units_per_m=hand["units_per_m"], axes=hand["axes"], flip=hand["flip"], band=None, x_range=None,
                    source="hand")
    if view["axes"] == "yz" and view.get("x") is None:
        if hand is None or hand.get("at") is None:
            raise ValueError("横剖面要给位置（--at x，米）")
        view["x"] = hand["at"]
    sheet = find.Sheet(drawing)
    want = [dict(first=_num(t, "--vline")) for t in vlines] + [dict(second=_num(t, "--hline")) for t in hlines]
    found, empty = [], []
    for q in want:
        got = find.lines(sheet, view, tol=tol, lo=lo, hi=hi, minlen=minlen, **q)
        if got:
            found.append(dict(query=q, lines=got))
        else:
            empty.append(q)
    rows = find.texts(sheet, view, words, in_view=not anywhere)
    if words and not rows:
        empty.append(dict(text=words))
    out = dict(drawing=view["drawing"], view={k: view[k] for k in ("drawing", "origin", "units_per_m", "axes", "flip", "x", "source") if view.get(k) is not None},
               range=[lo, hi] if lo is not None else None, tolerance_m=tol, min_length_m=minlen,
               lines=found, texts=rows, entities=[], empty=empty)
    def place(p):                                                   # 图纸坐标 → 船体坐标（这个视图的第一个、第二个坐标，米）
        return [round(find.first_m(view, p[0]), 6), round(find.second_m(view, p[1]), 6)]

    for h in handles:
        d = sheet.describe(h)
        if d is None:
            empty.append(dict(handle=h))
            continue
        if d.get("insert") is not None:
            d["at"] = place(d["insert"])
        for key in ("start", "end", "center"):
            if d.get(key) is not None:
                d[key + "_m"] = place(d[key])
        if d.get("points"):
            d["points_m"] = [place(p) for p in d["points"]]
        if d.get("radius") is not None:
            d["radius_m"] = round(d["radius"] / float(view["units_per_m"]), 6)
        out["entities"].append(d)
    out["cites"] = dict(view=view_name, lines=sorted({r["handle"] for g in found for r in g["lines"]}), texts=[r["handle"] for r in rows])
    return ("partial" if empty else "complete"), out


def main(argv=None):
    p = argparse.ArgumentParser(description="在图纸上按位置找图元，给布置表的 source 用")
    p.add_argument("--drawing", required=True, help="图纸（DXF）")
    p.add_argument("--name", help="布置表里这张图的名字（缺省用读图结果里的）")
    p.add_argument("--candidates", help="读图工具的 candidates.json")
    p.add_argument("--view", help="读图结果里的视图名")
    p.add_argument("--hand-view", help="人工读定的视图名")
    p.add_argument("--origin", nargs=2, type=float, metavar=("X", "Y"), help="视图原点的图纸坐标")
    p.add_argument("--units-per-m", type=float, help="每米多少图纸单位")
    p.add_argument("--axes", choices=sorted(crosscheck.AXES))
    p.add_argument("--at", type=float, help="横剖面的位置（x，米）")
    p.add_argument("--flip", action="store_true", help="图上肋位号随 x 减小")
    p.add_argument("--vline", nargs="+", type=float, metavar="X")
    p.add_argument("--hline", nargs="+", type=float, metavar="Y")
    p.add_argument("--range", nargs=2, type=float, metavar=("FROM", "TO"))
    p.add_argument("--tol", type=float, default=0.05)
    p.add_argument("--min-length", type=float, default=0.3)
    p.add_argument("--text", nargs="+", metavar="字样")
    p.add_argument("--anywhere", action="store_true", help="文字不限在这个视图里")
    p.add_argument("--handles", nargs="+", metavar="句柄")
    a = p.parse_args(argv)
    try:
        hand = None
        if a.hand_view:
            if not (a.origin and a.units_per_m and a.axes):
                raise ValueError("人工读定的视图要给 --origin、--units-per-m、--axes")
            hand = dict(origin=a.origin, units_per_m=a.units_per_m, axes=a.axes, flip=a.flip, at=a.at)
        elif a.origin or a.units_per_m or a.axes or a.flip or a.at:
            raise ValueError("给了 --origin、--units-per-m、--axes 这些，就要用 --hand-view 给这个视图起名")
        if a.candidates and not a.view:
            raise ValueError("用了读图结果就要给 --view（视图名）")
        status, out = run(a.candidates, a.name, a.view or a.hand_view, a.drawing, hand, a.vline or [], a.hline or [], a.range, a.tol, a.min_length, a.text or [],
                          a.anywhere, a.handles or [])
    except ValueError as exc:
        print(json.dumps(dict(status="blocked", exit=EXIT["blocked"], error={"type": "ValueError", "message": str(exc)}), ensure_ascii=False))
        return EXIT["blocked"]
    except Exception as exc:                                          # noqa: BLE001
        import traceback
        print(json.dumps(dict(status="failed", exit=EXIT["failed"], error={"type": type(exc).__name__, "message": str(exc), "traceback": traceback.format_exc()}),
                         ensure_ascii=False))
        return EXIT["failed"]
    print(json.dumps(dict(status=status, exit=EXIT[status], **out), ensure_ascii=False, indent=1))
    return EXIT[status]


if __name__ == "__main__":
    sys.exit(main())
