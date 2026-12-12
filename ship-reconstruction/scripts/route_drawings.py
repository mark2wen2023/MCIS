#!/usr/bin/env python3
"""按图纸类型分流：一套原图里每张图是哪一类、凭什么认出来的、接下来该走哪条路径、那条路径出来的是什么范围。
只判图种、给路径，不建模、不改图；程序里不带船名、句柄、坐标或肋距常数。

判图种先看图纸自己的结构，再看文字里的图种词，两头都记下来：
  型线图（lines）              图上有“行线＋列线”围出来、认得出站号列和表头含义的型值表（型线图路径自己找表的头几步）
  带肋位刻度尺的图            图上有两头标着 BL 或 CL 的肋位刻度尺，读图工具读得出肋位表。总布置图、基本结构图这一类：
                              文字说得出是哪一种就记 arrangement（总布置图）或 structure（基本结构图），说不出就记 framed
  剖面图（section）           没有型值表、没有肋位刻度尺，文字里有剖面一类的图种词
  认不出（unknown）           以上都不是

用法：
  python scripts/route_drawings.py <原图（文件或目录）> --out <新目录> [--task classify|hull|arrangement|local] [--oda <转换器>]

  --task   用户要做的事，决定推荐哪条路径：classify（缺省）只判图种；hull 要整船船壳；arrangement 要甲板、舱壁、舱室、设备这些构件；
           local 要带证据的局部片体

输出（--out 目录里）：
  routing.json   drawings（每张图：kind、agreement（结构和文字对不对得上）、evidence（型值表、刻度尺、视图、图种词和句柄）、notes）；
                 paths（按任务给的路径，每条带 command、scope、read_first、reference）；cannot（这套图做不了的事）；weak
  receipt.json   状态、输入和转换的指纹、每张图的图种、weak、退出码

退出码：0 每张图都认出了图种，要做的任务在这套图上有路径；10 有的图认不出图种，或要做的任务在这套图上没有路径；
        4 一张图都读不了；1 失败（异常）。"""
import argparse
import json
import sys
import traceback
from collections import Counter
from pathlib import Path

from ezdxf import DXFError

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from arrangelib import extract                                              # noqa: E402
from cad_input import convert                                               # noqa: E402
from core.drawing_parser import fingerprint                                 # noqa: E402
from linesplan.dxfio import Drawing                                         # noqa: E402
from linesplan.table import (P_BUT, P_BOTTOM, P_HALF, P_HEIGHT, P_WL, UNKNOWN, _find_borderless,   # noqa: E402
                             _find_in_frame, frame_fn, frames_of, read_offset_table)

EXIT = dict(complete=0, partial=10, blocked=4, failed=1)
# 文字里的图种词。lines、arrangement、structure 三组和 section 的头三个，与原证据链 cad_input.classify 是同一组；后面的是这次补的同义说法。
KEYWORDS = {
    "lines": ("型线", "型值", "lines plan", "offset table", "table of offsets"),
    "arrangement": ("总布置", "general arrangement"),
    "structure": ("基本结构", "结构图", "structural plan", "framing plan"),
    "section": ("典型横剖", "中横剖面", "midship section", "典型剖面", "横剖面", "横剖图", "剖面图", "section plan", "typical section", "cross section"),
}
KIND_NAME = dict(lines="型线图", arrangement="总布置图", structure="基本结构图", framed="带肋位刻度尺的图（分不清总布置还是基本结构）",
                 section="剖面图", unknown="认不出图种")
FRAMED = ("arrangement", "structure", "framed")
# 每条路径：怎么调用、出来的是什么范围、先读什么、做法写在哪。scope 一栏是给“这条路径出来的到底是不是整船”一个明确的回答。
PATHS = {
    "lines": dict(path="型线图整船路径", command="python scripts/lines_plan.py <型线图.dxf|.dwg> --out <新目录>",
                  scope="整船船壳（研究级）。只有船壳，不含甲板、舱壁、舱室、设备",
                  read_first="receipt.json 的 status、weak、assumptions；partial（10）时回执里列的假设都当假设，blocked（4）时读原因",
                  reference="references/lines-plan.md"),
    "read": dict(path="读布置图", command="python scripts/arrangement_read.py <图纸.dxf> --out <新目录> --name <图名> --hull <船壳.glb>",
                 scope="候选布置表：肋位表、各视图的坐标架、高度线、横向边界线、舱室名（带句柄），横舱壁和舱室的候选。不是模型",
                 read_first="receipt.json 的 status、weak；weak 里列的肋位和假设的比例都要当假设",
                 reference="references/arrangement.md 的“读布置图”一节"),
    "hand": dict(path="人工读定坐标架后按位置找图元",
                 command="python scripts/arrangement_find.py --drawing <图.dxf> --hand-view <视图名> --origin x y --units-per-m n --axes xz|xy|yz [--at x] --vline x …",
                 scope="在人工读定的坐标架里按位置找线、找字，给布置表的 source 用。坐标架是假设；剖面图自己读不出坐标架",
                 read_first="退出码 10 是有没找到的（empty 里列着），不能编一个句柄", reference="references/arrangement.md 的“按位置找图元”一节"),
    "assemble": dict(path="布置表 → 装配",
                     command="python scripts/arrangement_find.py --candidates <读图目录>/candidates.json --view <视图名> --drawing <图.dxf> …（把人定的位置换成句柄，写成布置表）→ "
                             "python scripts/arrangement.py <船壳.glb> --plan <布置表.json> --out <新目录> --drawing 图名=文件.dxf …",
                     scope="研究级装配：船壳加上布置表里的构件。构件的位置要人定，来源逐个标记（来自图纸／假设）；不是从图上自动提取整船",
                     read_first="receipt.json 的 status、weak、assumptions；assembly-report.json 里每类构件“来自图纸／假设”的数字",
                     reference="references/arrangement.md"),
    "local": dict(path="原证据链（S2–S6）的局部路径", command="python scripts/research_workflow.py <原图目录> --out <新目录>；"
                                                              "严格子集：python scripts/independent_cli.py preflight / seal / run / verify",
                  scope="带证据的局部船体片体和局部构件。不是整船；证据不足的地方不出模型",
                  read_first="receipt.json 的 status、assets；review-needed.json", reference="references/capabilities.md、references/s2.md、references/s6.md"),
}


def _labels(d):
    """图上像型值表表头的标注有几种：水线（800WL、WL1500）、半宽值、高度值、纵剖线、船底。"""
    return sum(1 for ps in (P_WL, P_HALF, P_HEIGHT, P_BUT, P_BOTTOM)
               if any(p.search(t.text.strip()) for t in d.texts for p in (ps if isinstance(ps, list) else [ps])))


def _tables(d, borderless):
    """图上的表，数字多的排前。和 linesplan.table.find_tables 是同一套找法，只是“找不到有线条的表时去找没有画线的表”这一步由 borderless 决定：
    那一步在大图上要两三分钟，只在文字像型值表的表头、或者图种词说这是型线图时才做。"""
    scored = []
    for frame in frames_of(d):
        ts = _find_in_frame(d, frame_fn(frame), frame, 3, 2)
        if borderless and not max((t.n_numeric() for t in ts), default=0):
            for swap in (False, True):
                ts += _find_borderless(d, frame_fn(frame), frame, 3, 2, swap)
        richest = max(ts, key=lambda t: t.n_numeric()) if ts else None
        horiz = sum(1 for cell in richest.texts.values() for x in cell if abs((x.rot + frame) % 180) <= 5.0) if richest else 0
        scored.append((max((t.n_numeric() for t in ts), default=0), horiz, ts))
    best = max(scored, key=lambda r: r[:2])[2]
    return sorted(best, key=lambda t: -t.n_numeric())


def look(dxf, name):
    """一张图的图种和依据。"""
    d = Drawing(str(dxf))
    words = {kind: sorted({t.handle for t in d.texts if t.handle and any(w in t.text.lower() for w in terms)}) for kind, terms in KEYWORDS.items()}
    tables = _tables(d, borderless=bool(words["lines"]) or _labels(d) >= 2)
    stations = known = columns = 0
    if tables:
        try:
            ot, _ = read_offset_table(tables)
            stations, columns = len(ot.station_of_row or {}), len(ot.columns)
            known = sum(1 for c in ot.columns if c.role != UNKNOWN)               # 认得出含义的列：水线、基线、甲板边线……
        except Exception:                                                        # noqa: BLE001 —— 读不出型值表就当没有，原因不猜
            stations = known = 0
    try:
        out = extract.read(dxf, name, None)
    except Exception as exc:                                                     # noqa: BLE001
        out = dict(weak=[f"read_failed: {type(exc).__name__}: {exc}"])
    frames = out.get("frames")
    views = Counter(v.get("kind") for v in (out.get("views") or {}).values())
    is_lines = stations >= 3 and known >= 3 and 2 * known >= columns
    notes = []
    if is_lines:
        kind, agreement = "lines", "both" if words["lines"] else "structure_only"
    elif frames:
        said = [k for k in ("arrangement", "structure") if words[k]]
        kind = said[0] if len(said) == 1 else "framed"
        agreement = "both" if said else "structure_only"
        if words["lines"]:
            notes.append("文字里有型线图一类的词，但没有认得出站号列和表头含义的型值表：按带肋位刻度尺的图处理")
    elif words["section"]:
        kind, agreement = "section", "keyword_only"
    else:
        kind, agreement = "unknown", "none"
        if any(words.values()):
            notes.append("文字里有图种词，但图上既没有认得出的型值表，也没有两头标着 BL 或 CL 的肋位刻度尺")
    return dict(kind=kind, kind_name=KIND_NAME[kind], agreement=agreement, notes=notes,
                evidence=dict(offset_tables=len(tables), table_stations=stations, table_columns_known=known, table_columns=columns,
                              frame_rulers=len(out.get("rulers") or []), frames_read=bool(frames), frame_ranges=(frames or {}).get("ranges"),
                              views=dict(profile=views.get("profile", 0), plan=views.get("plan", 0), unknown=views.get(None, 0)),
                              keywords=words), read_weak=list(out.get("weak") or []))


def routes(kinds, task):
    """按用户要做的事给路径。返回 (路径, 做不了的事, weak)。kinds 是 [(文件名, 图种, 这张图的备注)]；直接喂数时第三项可以没有。"""
    out, cannot, weak = [], [], []
    have = {row[1] for row in kinds}

    def unknown_ones():
        for name, kind, *notes in kinds:
            if kind == "unknown":
                # 原因和这张图自己的备注（look 写的）说同一件事：文字里有图种词就说有，不说“文字里也没有图种词”（T40）
                said = "；".join(notes[0]) if notes and notes[0] else "没有认得出的型值表，没有肋位刻度尺，文字里也没有图种词"
                cannot.append(dict(drawing=name, why=f"认不出图种：{said}。先看图；或者走原证据链的调查"))
                weak.append(f"kind_unknown: {name} 认不出图种")
    if task == "classify":
        unknown_ones()
        for name, kind, *_ in kinds:
            key = "lines" if kind == "lines" else "read" if kind in FRAMED else "hand" if kind == "section" else None
            if key:
                out.append(dict(drawing=name, **PATHS[key]))
    elif task == "hull":
        unknown_ones()
        out += [dict(drawing=name, **PATHS["lines"]) for name, kind, *_ in kinds if kind == "lines"]
        if "lines" not in have:
            cannot.append(dict(drawing=None, why="这套图里没有认得出的型线图，走不了型线图整船路径。原证据链的自动路径只出带证据的局部片体，不是整船"))
            weak.append("no_lines_drawing: 没有型线图，出不了整船船壳")
    elif task == "arrangement":
        unknown_ones()
        out += [dict(drawing=name, **PATHS["lines"], why="装配要先有封闭船壳：型线图先走这一步，出的 hull.glb 给装配用（只有船壳）")
                for name, kind, *_ in kinds if kind == "lines"]                      # 先出船壳，再读布置图，最后装配：按这个顺序列
        for name, kind, *_ in kinds:
            key = "read" if kind in FRAMED else "hand" if kind == "section" else None
            if key:
                out.append(dict(drawing=name, **PATHS[key]))
        if have & set(FRAMED + ("section",)):
            out.append(dict(drawing=None, **PATHS["assemble"]))
            if "lines" not in have:
                cannot.append(dict(drawing=None, why="装配要先有封闭船壳（型线图路径出的 hull.glb）。这套图里没有认得出的型线图，装配这一步做不了，只能读出候选"))
                weak.append("no_hull: 没有型线图，出不了船壳，装配做不了")
        else:
            weak.append("no_arrangement_drawing: 没有带肋位刻度尺的图，也没有认得出的剖面图")
    elif task == "local":
        out.append(dict(drawing=None, **PATHS["local"]))
    return out, cannot, weak


def run(source, out, task, oda=None):
    """返回 (状态, 回执字典, 分流字典)。输入读不了抛 ValueError（阻塞）。"""
    source = Path(source)
    files = [source] if source.is_file() else sorted(p for p in source.rglob("*") if p.is_file() and p.suffix.lower() in (".dwg", ".dxf"))
    if not files:
        raise ValueError(f"{source} 里没有 DWG 或 DXF")
    cad = out / "cad"
    cad.mkdir(parents=True, exist_ok=True)
    drawings, rows, weak = [], [], []
    for src in files:
        sha = fingerprint(src)
        try:
            dxf, adapter = convert(src, cad, oda)
        except (OSError, ValueError) as exc:
            weak.append(f"drawing_unreadable: {src.name} 读不了（{exc}）")
            rows.append(dict(file=src.name, sha256=sha, kind="unreadable", kind_name="读不了", why=str(exc)))
            continue
        try:
            found = look(dxf, src.stem)
        except (OSError, ValueError, DXFError) as exc:     # DXF 读不进来（不是 DXF、截断了、是随机字节）：和转不出 DXF 一样记成读不了
            weak.append(f"drawing_unreadable: {src.name} 读不了（{exc}）")
            rows.append(dict(file=src.name, sha256=sha, dxf_sha256=fingerprint(dxf), kind="unreadable", kind_name="读不了", why=str(exc)))
            continue
        rows.append(dict(file=src.name, sha256=sha, dxf_sha256=fingerprint(dxf), **found))
    kinds = [(r["file"], r["kind"], list(r.get("notes") or [])) for r in rows]
    for name, kind, *_ in kinds:
        if kind == "unreadable":
            weak.append(f"drawing_unreadable: {name}")
    paths, cannot, more = routes(kinds, task)
    weak += more
    routing = dict(schema="drawing-routes/1", task=task, drawings=rows, paths=paths, cannot=cannot, weak=weak)
    status = "partial" if weak else "complete"
    if all(row[1] == "unreadable" for row in kinds):
        status = "blocked"
    return status, dict(task=task, inputs=[dict(file=r["file"], sha256=r["sha256"]) for r in rows], kinds={r["file"]: r["kind"] for r in rows},
                        weak=weak), routing


def main(argv=None):
    p = argparse.ArgumentParser(description="按图纸类型分流：判图种、给路径、写明每条路径的输出范围")
    p.add_argument("drawings", type=Path, help="原图（一份 DWG/DXF，或放着整套原图的目录）")
    p.add_argument("--out", type=Path, required=True, help="输出目录（必须是输入以外的新目录）")
    p.add_argument("--task", choices=("classify", "hull", "arrangement", "local"), default="classify")
    p.add_argument("--oda", help="本机 ODAFileConverter 可执行路径（DWG 要转换时用）")
    a = p.parse_args(argv)
    if a.oda and not Path(a.oda).expanduser().is_file():
        p.error(f"--oda 给的转换器不存在：{a.oda}")
    out = a.out.resolve()
    try:
        src = a.drawings.resolve(strict=True)
    except OSError as exc:
        p.error(f"输入的图纸或目录不存在：{exc}")
    if out.is_relative_to(src) or src.is_relative_to(out):
        p.error("输入与输出目录须分离")
    try:
        out.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        p.error(f"输出目录必须是新的：{exc}")
    try:
        status, rec, routing = run(src, out, a.task, a.oda)
    except ValueError as exc:
        print(json.dumps(dict(status="blocked", exit=EXIT["blocked"], error=dict(type="ValueError", message=str(exc))), ensure_ascii=False))
        return EXIT["blocked"]
    except Exception as exc:                                                     # noqa: BLE001
        (out / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        print(json.dumps(dict(status="failed", exit=EXIT["failed"], error=dict(type=type(exc).__name__, message=str(exc))), ensure_ascii=False))
        return EXIT["failed"]
    for name, obj in (("routing.json", routing), ("receipt.json", dict(schema="drawing-routes/1", status=status, exit=EXIT[status], **rec))):
        (out / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(dict(output=str(out / "receipt.json"), status=status, exit=EXIT[status], kinds=rec["kinds"], weak=rec["weak"]), ensure_ascii=False))
    return EXIT[status]


if __name__ == "__main__":
    sys.exit(main())
