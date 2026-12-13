#!/usr/bin/env python3
"""型线图整船路径（研究级）：从一张型线图出发，自动找型值表、定三个视图的坐标架、给曲线认身份、搭整船船壳、量质量，
并把每一步的证据写成文件。不带船名、图元句柄、坐标或站距常数。

用法：
  python scripts/lines_plan.py <型线图.dxf|.dwg> --out <新目录> [--opts '<JSON>'] [--dx 0.1] [--oda <转换器>] [--bigfont <编码>] [--units-per-m 每米图纸单位]
                                [--table-interpretation <候选解释>] [--fallback] [--assume-symmetric]

输出（都在 --out 目录里；目录必须是输入目录以外的新目录）：
  receipt.json          状态、输入与转换的指纹、模型文件摘要、各项门槛的结论；units（图纸比例取自哪里、每条证据算出多少）、weak（弱项）、blocked（阻塞的原因）
  identification.json   型值表摘要、三个视图的坐标架、每条线的身份、另外定身份的线、图上文字、船尾外飘的依据、备注
  quality.json          型值表对模型、空格与斜线的含义、画了的剖面对模型、排水体积、网格与拓扑、图线落在模型上、留一法
  hull.glb              船壳网格（glTF，Y 向上；asset.extras 里有坐标契约，formal_calculation_authorized=false）；网格没有通过封闭核验时不导出
  plot-lines.json       给出图用的站线、水线、甲板边线、设计水线
  section-sources.json  每个站号的剖面点和每个点的来源
  table-vs-model.csv    型值表每个数与模型上的数逐格对照
  offset-observations.json  核过的型值表换成标准化的数（米）：每格的站号、纵向位置、高度或半宽、原文、图元句柄、来源；
                        其中 waterlines 一段是历史链（cad_input.extract → geometry.build_shell）用的行格式。不是成果文件

图纸的比例：优先用图上带单位的文字（站距、船宽、船长），其次标题栏的“比例 1:N”（要和型值表的数对图上曲线的比例核得上）；
都没有时才只凭 DXF 头的单位（按模型空间 1:1 画理解，列为弱项 scale_from_header_only），而且先要和型值表的数对图上曲线的比例核得上——
核不上就是图按比例缩着画的，不猜：阻塞 scale_conflict（退出码 4），说清两头的数各是多少。这时由人核对图纸，用 --units-per-m 把比例告诉工具。

--assume-symmetric：两条路径都是左舷按右舷的镜像。图上有明确的非对称证据（写明两舷不一样的注记，或者另一侧也画了船体线而和这一侧对不上）时
  如实阻塞 asymmetric_hull，不自动镜像。遇到这一条，智能体报告冲突、停止建模：不自行加这个参数继续，也不改走备用路径绕过。它只带着人的确认用——认为是误检的，由用户提供能解决
  这一具体冲突的图纸证据、按已有的人工确认流程确认了，调用方才转达这个声明：照常建模，记成弱项 symmetry_given_by_caller，证据留在回执的 asymmetry 里。
  只画了一侧的图不用它（那本来就是对称假设）。

--fallback：备用几何建模路径（T32）；安装以后就是子命令 ship-reconstruction fallback（参数同 hull）。高精度路径走不完时用（例如型值表没有甲板边线两列，高精度路径停在 no_deck_edge）：读图、配准、单位、
  纵向位置的核对和高精度路径是同一套，然后拿历史链现成的 geometry.read_curves、build_shell、quality 和坐标契约搭一个“表域模型”——
  型值表印着数的每一格落在网格的格点上，格点之间是直线，上下两头、首尾两端按表域封平。它不是型表面：甲板边线、梁拱、舷弧、首尾的形状、
  表里没有数的部分都没有建，最多定到视觉展示。格子齐全的最大一块才是表域，其余如实报成“没有建”；图上的水线、剖面、纵剖线和带单位的尺寸
  只拿来对（模型离它们多远、覆盖到哪儿），不拿来补数、改数。多写出 registration.json（配准的依据、候选、冲突，带图元句柄）、
  table-rows.json（表域的每一格和来源）；quality.json 里没有“型值表对网格”“留一法”这些科学几何要的数——表域模型的格点就是型值表的数，
  没有独立于它的网格可核，所以它定不到科学几何。状态是 partial（退出码 10），弱项以 fallback_ 开头。

图上的证据互相矛盾时（QA-08C）：带单位的尺寸文字逐条核，对不上的那条和“型值表的数对图上曲线的比例”不符、其余相符的，判成印错了——弱项
  labelled_dimension_outlier，不拿来定比例，搭法也不读它；分不出哪一条对的（差十的整数倍、两条证据都不符、对不上的就是仅有的几条），两条建模路径都阻塞
  labelled_dimensions_conflict，这时用 --units-per-m 给出和其中任意一条相差不到 2% 的比例才往下走（弱项 labelled_dimensions_resolved_by_caller）。
  站线旁的站号文字对站线格：整排错开一站阻塞 station_labels_conflict，少数错位只记在回执 station_labels 里。表头的水线数在纵剖面图里没有同一高度的长横线时
  记弱项 wl_header_unmatched；贴着水线画的标注挪了位只记在回执 wl_labels 里。没有这些问题的图，回执里不多出任何一项。

三个视图对不上型值表时（no_view_registration）：阻塞话的后半段和 registration.json 的 failure 里写明查到了哪一步——各个坐标架里站线格找到几个
  （是不是型值表自己的格线）、贯穿它的长横线几条、收进来的线几条、半宽水线图的候选几个、纵剖面图按共同的比例试了几次，每条候选基准线、每个方向
  被拒绝的原因；句柄和比例都在。只记录已经算出来的候选，不改判断。这时一定写 registration.json（有甲板边线两列的图也写）。

--bigfont：有的 DWG→DXF 转换器把大字体（SHX 中文大字体）的字原样写成转义 \\M+nXXXX（XXXX 是这个字在大字体里的编码），
  不解开的话带中文的行表头、组表头认不出来。不给这个参数时按 gb18030、big5、cp932、cp949 依次试，取第一个能全部解开的，结果记在 receipt.json。

退出码：0 完成；10 部分（模型已出，但有写明的假设或证据偏弱）；4 阻塞（没有模型，原因在 receipt.json 的 blocked：图读不了、拿不出比例、
        搭出来的网格没有通过“封闭、顶点流形、无自交”的核验……）；1 失败（程序自己出错）。
研究用途：所有输出的 engineering_approved、formal_calculation_authorized 都是 false。

--opts 是搭法的开关（JSON）：
  bilge_keel  船底不在基线上（抬高了）的站也补舭部圆角
  use_body    横剖线图里画了的剖面用进来
  ring_n      每一圈上半剖面的点数
  dense       剖面折线先按直线加密再顺成曲线
  stern       补船尾上部外飘
  camber      "const" 每个剖面的梁拱一样大；"law" 梁拱曲线全船同一条
  fair_mm     纵向光顺（任何一点离光顺前不超过这么多毫米）
不写 --opts 时用 {"bilge_keel":true,"dense":true,"ring_n":128,"use_body":true,"stern":true,"camber":"law"}。
"""
import argparse
import csv
import hashlib
import json
import math
import sys
import traceback
from pathlib import Path

import numpy as np
import trimesh
from ezdxf import DXFError

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cad_input import convert                                   # noqa: E402
from coordinate_contract import contract, export_mesh           # noqa: E402
from core.drawing_parser import fingerprint                     # noqa: E402
from core.table_semantics import read_label                      # noqa: E402
from geometry import hydro, quality                             # noqa: E402
from linesplan import fallback as table_domain                                  # noqa: E402
from linesplan.dxfio import Drawing                             # noqa: E402
from linesplan.hull import COARSE_REL, Model, SectionGap, build          # noqa: E402
from linesplan.lines import _witnesses, analyze, asymmetry_evidence, label_conflicts, provisional_units, registration_evidence, registration_failure_text, scale_conflict_text, station_labels, strength, strong, unit_evidence, wl_header_lines, wl_labels   # noqa: E402
from linesplan.metrics import MeshAccess, table_check           # noqa: E402
from linesplan.report import ModelAccess, drawing_lines, dump, measure   # noqa: E402
from linesplan.table import INTERPRETATION_SCHEMA, UNKNOWN, X, _sensible, apply_interpretation, find_tables, is_number, parse_offset_table, read_offset_table, station_positions_of, transposed   # noqa: E402

DEFAULT_OPTS = {"bilge_keel": True, "dense": True, "ring_n": 128, "use_body": True, "stern": True, "camber": "law"}
EXIT = {"complete": 0, "partial": 10, "blocked": 4, "failed": 1}


def version():
    root = Path(__file__).resolve().parents[1]
    return (root / "VERSION").read_text().strip() if (root / "VERSION").is_file() else None


def positive(text):
    """命令行里的正数。"""
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"要写成一个正数，给的是 {text!r}") from None
    if not value > 0 or value != value or value == float("inf"):
        raise argparse.ArgumentTypeError(f"要写成一个正数，给的是 {text!r}")
    return value


ROLE_WORD = {("bl", None): "bl", ("bottom", None): "bottom", ("deck_y", None): "deck half", ("deck_z", None): "deck height", ("unknown", None): "unknown"}


def _role_word(c):
    """一列（含义, 参数）在候选解释里的写法：“bl”“wl 300”“buttock 500”“bottom”“deck half”“deck height”“unknown”。"""
    if c.role in ("wl", "buttock") and c.param is not None:
        return f"{c.role} {c.param:g}"
    if c.role == X:
        return "x " + c.param if c.param else "x"
    return ROLE_WORD.get((c.role, None), "unknown")


def _reading(label):
    """一段表头文字按共用的表头语义（core/table_semantics.py）读出来是什么：编号、带单位的数、依据、否决的读法。写进 table-evidence.json。"""
    r = read_label(label)
    return dict(含义=r["kind"], 编号=r["id"], 带单位的数=r["value"], 单位=r["unit"], 括号里的单位=r["free_unit"], 怎么读的=r["how"],
                文字里的数=[q[:2] for q in r["numbers"]], 否决的读法=r["rejected"])


def table_evidence_of(t, index=1):
    """T26/T27：一张表的中间识别结果——布局、表格文字（数字矩阵和表头都在其中）、斜线格、每列的数字、自动认出的含义，
    外加一份照着填的候选解释模板。行号从上往下数（阅读顺序）、列号自左向右，和候选解释（--table-interpretation）用的是同一套编号。
    自动读不通时把它写出去，调用方（智能体）据此提候选解释；它不是成果文件。"""
    ot = parse_offset_table(t)
    nr, nc = t.n_rows, t.n_cols
    rows = [dict(行=nr - ri, 格=[(t.value(ri, ci) or "").strip() for ci in range(nc)]) for ri in reversed(range(nr))]     # 内部第 0 行在最下面；对外的行号从上往下数
    columns = []
    for c in ot.columns:
        nums = [float(v) for v in (t.value(ri, c.index) for ri in reversed(range(nr))) if is_number(v)]
        columns.append(dict(列=c.index + 1, 表头文字=c.label or None, 数字格数=len(nums), 数字自上而下=nums,
                            自动认出的含义=None if c.role == "station" else c.role, 参数=c.param, 怎么认的=c.how or None))
    station_rows = {str(nr - ri): st for ri, st in ot.station_of_row.items()}
    pos = station_positions_of(ot)
    same = {}
    for d in ot.duplicates:
        same.setdefault((d["role"], d["param"], tuple(d["columns"])), 0)
        same[(d["role"], d["param"], tuple(d["columns"]))] += 1
    template = dict(schema=INTERPRETATION_SCHEMA, table=index, **({"transposed": True} if t.transposed else {}))
    if ot.station_col is not None and len(ot.station_of_row) >= 3 and all(is_number(t.value(ri, ot.station_col)) for ri in ot.station_of_row):
        template["station_column"] = ot.station_col + 1
    else:
        template["stations"] = station_rows          # 站号不是（或不全是）格子里的数字文字：逐行给
    template["columns"] = {str(c.index + 1): _role_word(c) for c in ot.columns if c.role != "station"}
    back = t.to(0)                                                   # 表坐标架 → 图纸坐标：这张表在图上的位置，给出放大预览的窗口用
    corner = [back(x, y) for x in (t.cols[0], t.cols[-1]) for y in (t.rows[0], t.rows[-1])]
    where = [float(min(c[0] for c in corner)), float(min(c[1] for c in corner)), float(max(c[0] for c in corner)), float(max(c[1] for c in corner))]
    return dict(表序号=index, 转置=bool(t.transposed), 行数=nr, 列数=nc, 无框表=bool(t.borderless), 找表时转的角度=float(t.frame or 0),
                图纸坐标范围=[round(v, 3) for v in where],
                放大预览="python scripts/preview.py <图> --out <新目录> --window x0 y0 x1 y1（图纸坐标范围，四周各放宽一列、一行的宽度）",
                行号列号怎么数="行号从上往下数（第 1 行最上面），列号自左向右（第 1 列最左边）",
                表格文字=rows, 斜线格=sorted(f"行{nr - ri}列{ci + 1}" for ri, ci in t.slashes), 各列=columns,
                每格句柄=[[t.handles(ri, ci) for ci in range(nc)] for ri in reversed(range(nr))],
                表头读法={str(c.index + 1): _reading(c.label) for c in ot.columns},
                没当站号列用的=ot.rejected_axes,
                纵向坐标=(dict(单位=pos["unit"], **{k: pos[k] for k in ("n", "ok", "reason", "spacing_m", "origin_m", "max_dev_mm")},
                              各站={str(nr - ri): [ot.station_of_row.get(ri), ot.station_x_of_row[ri]] for ri in ot.station_x_of_row}) if ot.station_x_of_row else None),
                重复而数一致的列=[dict(含义=k[0], 参数=k[1], 列=list(k[2]), 格数=n) for k, n in same.items()],
                重复而数矛盾的格=ot.conflicts,
                自动读法=dict(站号列=None if ot.station_col is None else ot.station_col + 1, 站号行数=len(ot.station_of_row),
                              表头行=[nr - r for r in ot.header_rows], 说明=list(ot.notes)),
                候选解释怎么写="照“候选解释模板”填：各列的含义写 bl（平底边线半宽）、wl 高度（水线，高度按表头的数）、buttock 半宽（纵剖线，按表头的数）、"
                              "bottom（船底高度）、deck half（甲板边线半宽）、deck height（甲板边线高度）、x m（每站的纵向坐标，不当站号、不当型值）、unknown；"
                              "站号列写 station_column；站号文字不是数字时再给 stations（行号 → 站号），它只定每一行的站号值、不定站号列——"
                              "图上有站号列（格子是文字也算）就同时写 station_column，没有站号列时 stations 不能和 columns 并用；"
                              "表里的数不是十进的米制时给 cell_scale。用 --table-interpretation 交给流程核验",
                候选解释模板=template)


def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


INTERPRETATION_ITEM = dict(table_vs_mesh_mean="型值表对网格，平均", table_vs_mesh_max="型值表对网格，最大", cells_without_model="印了数可模型上没有对应的点的格数",
                           body_sections_mean="画了的剖面对模型，平均", loo_mean="留一法，平均", labelled_dimensions_agree="图上带单位的尺寸文字")


def interpretation_check(q, lp, ue):
    """调用方（智能体）给的候选解释有没有被图纸证据核住（T26）：在这次读法下，图上印的数、画的剖面、出的模型三者一致到交付门槛，
    图上带单位的尺寸文字也和它一致。门槛就是交付分级（grade_by_use.GATES，use-class-gates/1）里科学几何的数字，不另立标准；
    图上没有的证据（没画剖面、没写带单位的尺寸）如实记成“没有可比的”，不算过也不算不过。曲线一栏只报不卡（每列在图上的见证线）。"""
    from grade_by_use import GATES
    g = GATES["scientific"]
    t = q["型值表_对网格"]
    b, l = q.get("横剖线图剖面") or {}, q.get("留一法") or {}
    checks = {}

    def add(name, value, limit, ok, note):
        checks[name] = dict(value=value, limit=limit, passed=None if ok is None else bool(ok), note=note)

    add("table_vs_mesh_mean", t.get("平均毫米"), g["table_mean_mm"], _finite(t.get("平均毫米")) and 0 <= t["平均毫米"] <= g["table_mean_mm"], "毫米")
    add("table_vs_mesh_max", t.get("最大毫米"), g["table_max_mm"], _finite(t.get("最大毫米")) and 0 <= t["最大毫米"] <= g["table_max_mm"], "毫米")
    lost = t.get("模型上没有对应的格数")
    add("cells_without_model", lost, 0, isinstance(lost, int) and not isinstance(lost, bool) and lost == 0, "应当是 0：印着的每个数都要在模型上对得上")
    for name, sec, limit, what in (("body_sections_mean", b, g["section_mean_mm"], "画了的剖面"), ("loo_mean", l, g["loo_mean_mm"], "留一法")):
        if sec.get("剖面条数"):
            add(name, sec.get("平均毫米"), limit, _finite(sec.get("平均毫米")) and 0 <= sec["平均毫米"] <= limit, "毫米")
        else:
            add(name, None, limit, None, f"图上没有{what}可比：这一项没法核")
    k = ue.get("units_per_m")
    dims = [e for e in ue.get("evidence") or [] if e.get("units_per_m") and str(e.get("source", "")).startswith("图上文字“") and "旁证" not in e["source"]]
    off = [e["source"] for e in dims if k and abs(e["units_per_m"] / k - 1) >= 0.01]
    add("labelled_dimensions_agree", f"{len(dims) - len(off)}/{len(dims)}", "全部一致（1% 以内）", not off if dims else None,
        "图上带单位的尺寸文字（站距、船宽、船长、比例）各自算出的比例要和采用的一致" + ("；不一致的：" + "、".join(off) if off else ""))
    tol, wit = _witnesses(lp, lp.rest)                                      # 每一列在图上的见证线：读数和这一列印的数对得上的曲线
    body = getattr(lp, "body", None) or {}
    curves = dict(plan_lines_identified=lp.plan.get("n"), profile_lines_identified=lp.prof.get("n"),
                  stations_on_lattice=f"{len(lp.lattice.matched)}/{len(lp.ot.stations())}",
                  body_sections_matched={str(s): v.get("n") for s, v in body.items()},
                  label_unit_evidence={k2: v for k2, v in (getattr(lp, "label_evidence", None) or {}).items() if k2 != "各候选"},
                  witness_tolerance_table_units=tol,
                  columns=[dict(column=c.index + 1, header=c.label or None, role=c.role, param=c.param,
                                numeric_cells=sum(1 for (st, r, p), v in lp.ot.cells.items() if r == c.role and p == c.param and v[0] is not None),
                                witness_curves=len(wit.get((c.role, c.param), [])) if c.role not in ("station", "unknown", "x") else None)
                           for c in lp.ot.columns])
    status = "verified" if all(c["passed"] is not False for c in checks.values()) else "not_verified"
    return dict(status=status, schema="offset-interpretation-check/1",
                standard="交付分级 use-class-gates/1 里科学几何的数字门槛（型值表对网格、画了的剖面对模型、留一法），图上带单位的尺寸文字一致（1% 以内）；不另立标准",
                checks=checks, curves=curves, units=dict(units_per_m=k, basis=ue.get("basis")))


DISPLACEMENT_ASSUMPTION = "排水量对图比较按水密度 1.000 t/m³ 将模型浸没体积换算为质量；比较结果仅在此假设下成立。"


def displacement_compared(q):
    """排水体积和图上写的吨数比过没有（T42）：有一个载重情况的差百分比不是空就算比过（恰为 0% 也算）；图上没写、或者这一项不成形，就是没比。"""
    d = q.get("排水体积") if isinstance(q, dict) else None
    return isinstance(d, dict) and any(isinstance(v, dict) and v.get("差百分比") is not None for v in d.values())


def run(src, out, opts, dx, oda, bigfont=None, units_per_m=None, interpretation=None, evidence_only=False, fallback=False, assume_symmetric=False):
    """主流程。返回 (状态, 回执字典)。阻塞时回执里写原因。bigfont：图上大字体转义文字用的编码；不给就自己挑。
    units_per_m：调用方核对过图纸以后给的“每米多少图纸单位”（图上没有带单位的文字时用）；照样拿图核，记成调用方给的。
    interpretation：调用方（智能体）对型值表的候选解释（offset-interpretation/1）：站号列/逐行站号、各列含义、数字倍数。
    只替“表头认不出”的语义；对不对照样由图纸曲线、尺寸、单位证据核，核不过就阻塞。
    evidence_only：只导出型值表的中间识别结果（table-evidence.json）就走，不建模——读不通表的时候先看这个。
    fallback：走备用几何建模路径（见文件头的 --fallback），接在配准、单位、纵向位置核对以后。
    assume_symmetric：调用方核过图纸以后声明两舷对称（--assume-symmetric）；有明确的非对称证据时才起作用。"""
    rec = dict(schema="lines-plan/1", skill_version=version(), engineering_approved=False, formal_calculation_authorized=False,
               source=dict(file=src.name, sha256=fingerprint(src)), opts=opts, dx_m=dx)
    blocked = []
    unknown_cols = []                   # 有数字、可含义没定下来的列 [(列号, 表头)]：模型用不上这些列，要如实说

    def stop(**extra):
        """阻塞：原因和已经查到的东西都写进回执。表里有含义没定下来的列时，说清这多半是根因，并把中间识别结果交回去。"""
        if unknown_cols:
            if not (out / "table-evidence.json").exists():
                table_evidence()
            blocked.append(unknown_columns_text(unknown_cols, blocked))
        rec.update(blocked=list(blocked), assumptions=[n for n in extra.pop("notes", [])], **extra)
        return "blocked", rec, dict(blocked=list(blocked), **extra)

    try:
        dxf, adapter = convert(src, out, oda)
        d = Drawing(dxf, bigfont=bigfont)
    except (OSError, ValueError, DXFError) as exc:   # 图读不了（不是 DXF、截断了、DWG 转不出）：是输入的问题，写明原因、不出模型，不算程序失败
        blocked.append(f"drawing_unreadable: {src.name} 读不了（{exc}）")
        return stop()
    rec["dxf"] = dict(sha256=fingerprint(dxf), conversion=adapter)
    rec["text_encoding"] = d.text_encoding
    tabs = find_tables(d)
    rec["tables_found"] = len(tabs)

    def table_evidence():
        """把找到的表和读出的中间结果写成 table-evidence.json：读不通时智能体拿它提候选解释（T26/T27），不是成果文件。
        正着读不像型值表的表，转置着读的那一份也交出去（各带一份照着填的模板）。"""
        ev = []
        for i, t in enumerate(tabs[:6]):
            ev.append(table_evidence_of(t, i + 1))
            if not t.borderless and not t.transposed and not _sensible(parse_offset_table(t)):
                ev.append(table_evidence_of(transposed(t), i + 1))
        dump(ev, out / "table-evidence.json")

    if not tabs:
        blocked.append("no_offset_table: 图上没有找到“行线＋列线”围成的表")
        return stop()                         # 没有表就没有中间识别结果可交：不写空的 table-evidence.json
    if evidence_only:
        table_evidence()
        blocked.append("table_evidence_only: 只导出了型值表的中间识别结果（table-evidence.json，--table-evidence-only），没有建模")
        return stop()
    if interpretation is not None:
        rec["table_interpretation"] = interpretation
        rec["table_interpretation_check"] = dict(status="not_verified", schema="offset-interpretation-check/1", checks={},
                                                 note="流程在量质量数字以前就停了，候选解释的核验没有做成")
        which = interpretation.get("table", 1)
        if not (isinstance(which, int) and not isinstance(which, bool) and 1 <= which <= len(tabs[:4])):
            blocked.append(f"table_interpretation_rejected: 候选解释里 table 要写 1 到 {len(tabs[:4])} 的表序号，给的是 {which!r}")
            table_evidence()
            return stop()
        t = tabs[which - 1]
        try:
            if interpretation.get("transposed") and not t.transposed:
                t = transposed(t)
            ot = parse_offset_table(t)
            ot = apply_interpretation(ot, interpretation)
            layout = "transposed" if t.transposed else ""
        except ValueError as exc:
            blocked.append(f"table_interpretation_rejected: 候选解释套不上这张表——{exc}")
            table_evidence()
            return stop()
    else:
        ot, layout = read_offset_table(tabs)
    if layout:
        rec["table_layout"] = layout
    unknown_cols = [(c.index + 1, c.label) for c in ot.columns
                    if c.role == UNKNOWN and any(is_number(ot.t.value(ri, c.index)) for ri in ot.station_of_row)]
    if not ot.station_of_row:
        blocked.append("no_station_column: 找到的表里没有“沿行单调递增的数字列”，定不了站号列")
        table_evidence()
        return stop(table_summary=ot.summary(), table_notes=ot.notes)
    if ot.station_of_row and len(ot.station_of_row) < 3:
        blocked.append("too_few_stations: 型值表里的站号不足 3 个")
        table_evidence()
        return stop(table_summary=ot.summary(), table_notes=ot.notes)
    snap = provisional_units(d, ot)
    lp = analyze(ot, d, snap=snap)
    lp.asymmetry = asym = asymmetry_evidence(lp)               # 左右舷的证据（T33）：注记、另一侧的线、两侧都画的剖面。两条路径都是按镜像搭的，动手以前先看
    if assume_symmetric:
        lp.symmetry_declared = True
    reg = None
    if fallback or not (lp.col("deck_y") and lp.col("deck_z")):   # 备用路径，或者型值表里没有甲板边线的两列（或缺一列）：配准的依据另存一份
        reg = registration_evidence(lp, snap=snap)
        dump(reg, out / "registration.json")
        if asymmetry_record(asym):
            reg["asymmetry"] = asym
        rec["registration"] = dict(file="registration.json", sha256=fingerprint(out / "registration.json"), schema=reg["schema"],
                                   table_has_deck_columns=reg["table_has_deck_columns"])
    if lp.plan is None or lp.prof is None:
        if reg is None:                       # 有甲板边线两列的图配准也没有成立：各阶段查到了哪一步同样另存一份（失败时没有 identification.json）
            reg = registration_evidence(lp, snap=snap)
            dump(reg, out / "registration.json")
            rec["registration"] = dict(file="registration.json", sha256=fingerprint(out / "registration.json"), schema=reg["schema"],
                                       table_has_deck_columns=reg["table_has_deck_columns"])
        # 阻塞话里说清查到了哪一步：站线格、长横线、收进来的线、半宽水线图的候选、按共同比例试纵剖面图，各有多少、停在哪一步。
        # 只记录已经算出来的候选，不改任何一条判断；句柄、比例和逐条的拒绝原因在 registration.json 的 failure 里
        blocked.append("no_view_registration: 没有一对基准线能让半宽水线图、纵剖面图的曲线同时对上型值表。"
                       + registration_failure_text(reg["failure"]["frames"] if "failure" in reg else []))
        return stop(table_summary=ot.summary(), notes=lp.notes)
    if asym["explicit"] and not assume_symmetric:
        blocked.append(asymmetric_text(asym))
        return stop(table_summary=ot.summary(), notes=lp.notes, asymmetry=asym)
    ue = unit_evidence(d, lp, given=units_per_m)
    if ue["units_per_m"] is None:
        blocked.append(("scale_conflict: " + scale_conflict_text(ue["conflict"])) if ue.get("problem") == "scale_conflict"
                       else "no_unit_evidence: 拿不出“图纸单位是多少米”的证据")
        return stop(table_summary=ot.summary(), units=ue, notes=lp.notes)
    pos = station_positions_of(ot)                         # 型值表里印的纵向位置（“纵向位置(m)”那一列）和站号对不对得上
    if pos:
        rec["station_positions"] = {k: pos[k] for k in ("n", "ok", "reason", "spacing_m", "origin_m", "max_dev_mm", "unit")}
        if pos["ok"] is False:                             # 搭法按等站距（位置 = 站号 × 站距）：表里的位置不成等距就对不上，不建模
            blocked.append("station_positions_nonuniform: " + pos["reason"] + "。现在的搭法按等站距（位置 = 站号 × 站距），和表里印的纵向位置对不上，没有建模。"
                           "这一列要不是每站的纵向位置，用 --table-interpretation 把它写成 unknown")
            return stop(table_summary=ot.summary(), notes=lp.notes + list(ot.notes))
    handles = {tx.handle for t in tabs for v in t.texts.values() for tx in v}
    lc = label_conflicts(ue, lp, given=units_per_m)             # 图上带单位的文字逐条对（QA-08C）：分不出哪一条对的矛盾，两条建模路径都不建模
    sl = station_labels(lp, handles)                            # 印在站线旁边的站号文字对站线格
    wl = wl_header_lines(lp)                                    # 表头的水线数对纵剖面图里的长横线
    wl_lab = wl_labels(lp, handles)                             # 贴着水线画的标注对它贴着的那条线（只记，模型不用这些标注）
    if lc:
        rec["labelled_dimensions"] = lc
        if lc["status"] == "conflict":
            blocked.append(labelled_dimensions_text(lc))
            return stop(table_summary=ot.summary(), units=ue, notes=lp.notes)
        lp.label_outliers = {h for r in lc["off"] for h in (r["handle"] if isinstance(r["handle"], (list, tuple)) else [r["handle"]]) if h}   # 高精度路径的搭法不用这几处文字
    if sl:
        rec["station_labels"] = sl
        if sl["status"] == "conflict":
            blocked.append(station_labels_text(sl))
            return stop(table_summary=ot.summary(), units=ue, notes=lp.notes)
    if wl:
        rec["wl_header_lines"] = wl
    if wl_lab:
        rec["wl_labels"] = wl_lab
    extra_weak = ([labelled_dimensions_text(lc)] if lc and lc["status"] != "conflict" else []) + ([wl_header_text(wl)] if wl else [])
    if fallback:                                                 # 备用几何建模路径（T32）：高精度路径走不完时，拿历史链现成的船壳算法出表域模型
        try:
            weak, assumed, summary = fallback_run(d, ot, lp, ue, src, out, rec, reg, interpretation, unknown_cols)
        except table_domain.Blocked as exc:
            extra = {k: v for k, v in exc.extra.items() if k != "table_summary"}
            blocked.append(exc.reason)
            return stop(table_summary=ot.summary(), units=ue, notes=lp.notes, fallback=extra)
        weak = weak + extra_weak
        rec["units"] = dict(units_per_m=ue["units_per_m"], basis=ue["basis"], agree=ue["agree"],
                            evidence=[dict(source=e["source"], raw=e["raw"], units_per_m=e["units_per_m"]) for e in ue["evidence"]])
        rec["evidence"] = {n: fingerprint(out / n) for n in ("quality.json", "registration.json", "table-rows.json")}   # 证据文件绑到这一次运行
        assumed.append(f"--dx、--opts 是高精度路径的搭法开关，备用路径没有用它们（这次给的是 --dx {dx:g}、{opts}）；表域模型的格点就是型值表的数，没有别的搭法")
        rec.update(path="fallback", weak=weak, assumptions=assumed, summary=summary)
        return "partial", rec, dict(path="fallback")
    if not (lp.col("deck_y") and lp.col("deck_z")):               # 表里就没有甲板边线两列：高精度路径的剖面要从船底拼到甲板边线，拼不出来。不拿最高的水线顶替
        blocked.append(no_deck_columns_text(lp))
        return stop(table_summary=ot.summary(), units=ue, notes=lp.notes)
    M = Model(lp, d, ue["units_per_m"], opts)
    if any(k not in M.R for k in (("plan", "deck_y", None), ("prof", "deck_z", None))):
        blocked.append("no_deck_edge: " + ("半宽水线图里" if ("plan", "deck_y", None) not in M.R else "") + ("纵剖面图里" if ("prof", "deck_z", None) not in M.R else "")
                       + "没有认出甲板边线，拼不出剖面")
        return stop(table_summary=ot.summary(), notes=lp.notes + M.notes)
    gaps = M.section_gaps()                          # 哪个站号拼不出剖面，在这里就写明；不然要到搭网格时才以异常退出，看不出是哪一站、缺什么
    if gaps:
        blocked.append(f"station_without_section: 有 {len(gaps)} 个站号拼不出剖面：" + "；".join(f"{s} 号站取不到{w}" for s, w in gaps.items()))
        return stop(table_summary=ot.summary(), notes=lp.notes, stations_without_section=gaps)
    try:
        res = build(M, dx=dx)
    except SectionGap as exc:                        # 站号之间、最后一站到首端之间有位置拼不出剖面：是图的问题，写明在哪一段
        blocked.append(exc.message())
        return stop(table_summary=ot.summary(), notes=lp.notes + M.notes, rings_without_section=[round(x, 4) for x in exc.xs])
    except Exception as exc:                         # 搭网格失败：留下原因和现场，不让它以一句异常退出
        rec.update(error=dict(type=type(exc).__name__, message=str(exc), traceback=traceback.format_exc()),
                   blocked=list(blocked) + [f"mesh_failed: 搭网格时出错（{type(exc).__name__}）：{exc}"], assumptions=list(lp.notes + M.notes))
        (out / "error.log").write_text(rec["error"]["traceback"], encoding="utf-8")
        return "failed", rec, {}
    mesh = res["mesh"]
    rings = [(float(r[0, 0]), np.asarray(r)[:, 1:]) for r in res["rings"]]          # 搭网格时的一圈圈剖面（合并顶点以后的网格里分不出圈）
    if res.get("dropped"):
        rings = rings[:len(rings) - len(res["dropped"])]                            # 截掉的圈不参与量度
    acc = MeshAccess(rings, res["N"])
    q = measure(acc, mesh, M, loo=bool(opts.get("use_body")), acc_fn=None if opts.get("use_body") else ModelAccess(M),
                acc_bl=ModelAccess(M), N=res["N"], rings=rings)
    q["名称"], q["版本开关"] = "lines-plan", opts
    if res.get("fair"):
        q["光顺参数"] = res["fair"]
    q["单位证据"] = dict(每米图纸单位=ue["units_per_m"], 是否一致=ue["agree"], 证据=ue["evidence"],
                       表头数字每图纸单位=ue.get("label_per_drawing"), 表头数字的单位=ue.get("label_evidence"))
    q["型值表空格"] = dict(判定=getattr(lp, "blank_evidence", None), 补上的格数=len(getattr(M, "filled", {})),
                       斜线=getattr(lp, "slash_evidence", None))
    qa = quality(mesh)                                   # 网格拓扑、自交（独立于上面按圈积分的量法）
    problem = mesh_problem(qa)                           # 没过核验时是哪一项、多少：不印整张检查表
    q["网格与拓扑"] = dict(qa, 没过的原因=problem)
    drafts = sorted(M.drafts.values()) if M.drafts else []
    q["排水体积_切网格"] = hydro(mesh, drafts)              # 用水平面切闭合网格算浸没体积，与按圈积分的排水体积互相独立
    rep = M.report()
    rep["型值表摘要"] = ot.summary()
    rep["型值表摘要"]["读表的说明"] = list(ot.notes)           # 表是怎么找到、怎么读的（没有画线的表、转置着画的表、按相邻关系定的分块……）
    draft0 = min(M.drafts.values()) if M.drafts else (max(M.wls) if M.wls else None)
    dump(rep, out / "identification.json")
    dump(q, out / "quality.json")
    obs = observations(ot, lp, M, src, rec, ue, q, fingerprint(out / "quality.json"))   # 核过的型值表 → 标准化的数（历史链和新整船工具共用的一份数据）
    dump(obs, out / "offset-observations.json")
    rec["standardized"] = dict(file="offset-observations.json", sha256=fingerprint(out / "offset-observations.json"), schema=obs["schema"],
                               rows=len(obs["rows"]), waterlines=len(obs["waterlines"]))
    dump(drawing_lines(rings, M.wls, draft0, res["N"], [float(x) for x in M.S * M.spacing]), out / "plot-lines.json")
    dump({f"{s:g}": [[round(p[0], 5), round(p[1], 5), p[2]] for p in (M.section_points(float(x)) or [])] for s, x in zip(M.S, M.S * M.spacing)},
         out / "section-sources.json")
    with open(out / "table-vs-model.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["station", "item", "table_m", "model_m", "diff_mm"])
        for st, n, tv, mv, dd in table_check(acc, M, bl=False)[1]:
            w.writerow([st, n, f"{tv:.4f}", "" if mv is None else f"{mv:.4f}", "" if mv is None else f"{dd:+.1f}"])
    # ---- 门槛 ----
    weak, camber_note = list(extra_weak), None
    if not strong(lp):
        weak.append(f"weak_registration: 三个视图认出的线不够多（共 {strength(lp)} 条），或横剖线图没对上")
    nums = [abs(v[0]) for v in ot.cells.values() if v[0] is not None]
    if nums and ot.resolution / max(nums) > COARSE_REL:   # 取整到最大数的 0.5% 以上（例如分米整数）：相邻水线、纵剖线的数分不开
        weak.append(f"coarse_table: 型值表的数取整到 {ot.resolution:g}（表里最大的数的 {100 * ot.resolution / max(nums):.1f}%），相邻水线、纵剖线的数分不开，"
                    "有几条线只凭一一对应才认出来（identification.json 里“怎么认的”写着“一一对应”）；残差和误差都比毫米表大")
    if (ue.get("basis") or "").startswith("只凭"):
        weak.append("scale_from_header_only: 图纸的绝对比例只凭 DXF 头的单位（按模型空间 1:1 画理解）：图上没有写单位的站距、船宽、船长文字。"
                    "如果图是按比例缩着画的，整船会按同样的倍数缩放；请用 --dx 以外的办法核对主尺度，或补一份带比例的说明")
    if (ue.get("basis") or "").startswith("调用方给定"):
        weak.append(f"scale_given_by_caller: 每米 {ue['units_per_m']:g} 个图纸单位是调用方核对图纸以后用 --units-per-m 给的，不是从图上读出来的"
                    + ("（图上没有带单位的文字）" if "图上没有带单位的文字" in ue["basis"] else "（图上带单位的文字互相矛盾）")
                    + "。已核过它和型值表的数对图上曲线的比例相符；这个数对不对，要人看图纸确认")
    if ue.get("mismatch"):
        weak.append(f"scale_table_mismatch: 图上带单位的文字给出每米 {ue['mismatch']['units_per_m']:g} 个图纸单位，可型值表的数对图上曲线是每个数 "
                    f"{ue['mismatch']['table_per_drawing']:g} 个图纸单位，不是十进的米制关系（型值表的数是毫米、厘米、米时应当是）："
                    "型值表的数要是别的单位，半宽就差那个倍数；请核对型值表的单位")
    narrow = tumblehome(M)
    if narrow:
        weak.append(f"tumblehome_sections: 型值表里有 {len(narrow)} 个站号（{'、'.join(f'{s:g}' for s in narrow)}）的甲板边线比它下面的水线窄——剖面越往上越往里收（内倾）。"
                    "现在的搭法只搭得出越往上越宽或等宽的剖面（标注了折角线的除外），这些站号的剖面和型值表对不上，差多少见 table-vs-model.csv")
    if not M.body:
        weak.append("no_body_sections: 横剖线图里没有对上型值表的剖面，船壳只由半宽水线图和纵剖面图拼出，没有做留一法")
    elif not opts.get("use_body"):
        weak.append("body_sections_not_used: 开关里没有打开 use_body")
    if not_closed := mesh_problem(qa):
        # 没有通过“封闭、顶点流形、无自交”的核验：不出模型。这是阻塞（退出码 4），不是“模型已出、有弱项”
        weak.append("not_closed_verified: 网格没有通过“封闭、顶点流形、无自交”的核验（" + not_closed + "）")
    if M._ell_used:
        weak.append(f"bilge_assumed: 图上没有可用的舭部半径依据，{len(M._ell_used)} 处位置（x = {min(M._ell_used):.2f}~{max(M._ell_used):.2f} 米）也没有画了的剖面可依据，"
                    "舭部按四分之一椭圆弧假设")
    if opts.get("stern") and M.stern is None:
        weak.append("stern_flat: 没有找到船尾外飘的依据，船尾按 0 号站封平")
    if M.camber is None:
        weak.append("no_camber: 图上没有梁拱的数值，甲板按平的")
    else:
        # 图上只有“最大梁拱”一个数；它沿船宽、沿船长怎么分布是搭法里的假设（两种分布差出来的甲板中线高度，在首尾可以有几十毫米），目前没有从图上取证
        camber_note = M.camber_note()
    if d.text_encoding["没解开的文字数"]:
        weak.append(f"bigfont_text_undecoded: 图上有 {d.text_encoding['没解开的文字数']} 处大字体转义文字按候选编码都解不开（{d.text_encoding['大字体转义的文字数']} 处带转义），"
                    "带中文的行表头、组表头可能没认出来；可以用 --bigfont 指定编码")
    fixed_notes = []
    if asymmetry_record(asym):                                # 图上有话说（调用方声明的、两侧都画了又对得上的、写了舷别的）：镜像这件事按实际情况说
        rec["asymmetry"] = asym
        more_weak, more_assumed = symmetry_notes(asym, assume_symmetric)
        weak += more_weak
        fixed_notes += more_assumed
    else:
        fixed_notes.append("左舷按右舷的镜像：半宽水线图、横剖线图只画了一侧（通行画法），没有另外取证。")
        if assume_symmetric:
            fixed_notes.append("调用方用 --assume-symmetric 声明了两舷对称：图上没有非对称的证据，这个声明没有改变任何处理（本来就是对称假设）。")
    if M.stern:
        fixed_notes.append("船尾上部外飘的形状是假设：两端的剖面按围长一一对应、中间直着连过去；分界线以下的船底是一块斜平面。图上只画了甲板边线、端线和一条斜线。")
    if M.body:
        fixed_notes.append("没画剖面的位置：画了的剖面与拼的剖面之差沿站号不过冲地插值；画的范围两头以外 0.1 个站内减到零；画了的剖面隔得超过 2 个站距时，中间只信拼的剖面。")
    interpretation_notes = []
    if interpretation is not None:
        chk = rec["table_interpretation_check"] = interpretation_check(q, lp, ue)
        c = chk["checks"]
        if chk["status"] == "verified":
            interpretation_notes.append(
                "型值表各列的含义不是从表头文字认出来的，是调用方（智能体）给的候选解释；已拿图纸核住：型值表对网格平均 "
                f"{c['table_vs_mesh_mean']['value']} 毫米、最大 {c['table_vs_mesh_max']['value']} 毫米"
                + (f"，画了的剖面对模型 {c['body_sections_mean']['value']} 毫米" if c['body_sections_mean']['passed'] else "")
                + (f"，留一法 {c['loo_mean']['value']} 毫米" if c['loo_mean']['passed'] else "")
                + "，都在交付分级的门槛以内（记录在回执的 table_interpretation_check）。表头文字到底是不是这个意思，要人看图确认。")
        else:
            failed = "；".join(f"{INTERPRETATION_ITEM.get(k, k)} {v['value']}（门槛 {v['limit']}）" for k, v in c.items() if v["passed"] is False)
            unwitnessed = [f"第 {x['column']} 列" + (f"（{x['role']} {x['param']:g}）" if x["param"] is not None else f"（{x['role']}）")
                           for x in chk["curves"]["columns"] if x["witness_curves"] == 0]
            weak.append(f"table_interpretation_unverified: 候选解释没有通过图纸证据的核验——{failed}"
                        + (f"；图上没有见证线的列：{'、'.join(unwitnessed)}" if unwitnessed else "")
                        + "。换一个候选解释再试（读 table-evidence.json 和 table-vs-model.csv）；实在定不下来就如实阻塞，请人看图确认")
            interpretation_notes.append("型值表各列的含义来自调用方（智能体）给的候选解释，没有通过图纸证据的核验（见弱项 table_interpretation_unverified）："
                                        "模型只在这种读法下成立，不能当作和图纸一致。")
    if unknown_cols:
        weak.append(unknown_columns_text(unknown_cols, []))
    if pos and pos["ok"]:                                  # 纵向位置成等距：站距要和图上站线格（按采用的比例）一致；原点不在 0 号站时说明模型的坐标原点
        lattice_m = abs(lp.lattice.d) / ue["units_per_m"]
        if abs(pos["spacing_m"] / lattice_m - 1) >= 0.02:
            weak.append(f"station_positions_mismatch: 型值表印的站距是每站 {pos['spacing_m']:g} 米（“纵向位置”那一列），图上站线格按采用的比例是每站 {lattice_m:g} 米，"
                        "两者不一致；模型用的是图上站线格的站距。请核对型值表的纵向位置和图纸的比例")
        if abs(pos["origin_m"]) > pos["tolerance_m"]:
            fixed_notes.append(f"型值表纵向位置的原点不在 0 号站：按表，0 号站在 {pos['origin_m']:g} 米；模型的纵向坐标以 0 号站为原点（x = 站号 × 站距），"
                               f"和表里印的纵向位置差 {pos['origin_m']:g} 米")
    if ot.conflicts:                                       # 重复的表头、数却矛盾：这些格没有取数，模型没有用它们
        groups = {}
        for c in ot.conflicts:
            groups.setdefault((c["role"], c["param"], tuple(c["columns"])), []).append(c)
        said = "；".join(f"第 {'、'.join(map(str, k[2]))} 列都是“{name_of(k[0], k[1])}”，{len(cs)} 格（例如 {cs[0]['station']:g} 号站 {' 和 '.join(cs[0]['raw'])}）"
                        for k, cs in groups.items())
        weak.append(f"table_fields_conflict: 型值表里有 {len(ot.conflicts)} 格重复的表头、数却互相矛盾——{said}。这些格没有取数（不让后一列盖住前一列），"
                    "模型没有用它们；看 table-evidence.json 的“重复而数矛盾的格”和图，哪一列是对的用 --table-interpretation 写明")
    if ot.duplicates:
        same = {}
        for d in ot.duplicates:
            same.setdefault((d["role"], d["param"], tuple(d["columns"])), 0)
            same[(d["role"], d["param"], tuple(d["columns"]))] += 1
        fixed_notes.append("重复的表头、各格的数一致，合成了一列：" + "；".join(f"第 {'、'.join(map(str, k[2]))} 列都是“{name_of(k[0], k[1])}”（{n} 格）" for k, n in same.items()))
    rec.update(assumptions=[n for n in (M.notes + lp.notes)] + fixed_notes + interpretation_notes + ([camber_note] if camber_note else []), weak=weak)
    if displacement_compared(q):
        # 比过排水体积和图上写的吨数：体积是按水密度换算成质量再比的，这个前提随成果写进假设；放首条是不被交付说明的条数上限截掉
        rec["assumptions"].insert(0, DISPLACEMENT_ASSUMPTION)
    rec["summary"] = dict(
        table_vs_mesh=dict(mean_mm=q["型值表_对网格"]["平均毫米"], max_mm=q["型值表_对网格"]["最大毫米"], cells=q["型值表_对网格"]["比了的格数"]),
        body_sections=dict(mean_mm=q["横剖线图剖面"]["平均毫米"], max_mm=q["横剖线图剖面"]["最大毫米"], within_10mm=q["横剖线图剖面"]["不到10毫米的剖面"]),
        curves_on_model=dict(lines=q["图线落在模型上"]["线数"], within_20mm=q["图线落在模型上"]["最远不到20毫米的线"], within_50mm=q["图线落在模型上"]["最远不到50毫米的线"]),
        mesh=dict(closed=qa.get("closed_verified"), self_intersection_pairs=qa.get("self_intersection_pairs"), vertices=int(len(mesh.vertices))),
        size_m=dict(length=q["网格"]["长"], breadth=q["网格"]["宽"], height=q["网格"]["高"]),
        displacement=q["排水体积"])
    if qa.get("closed_verified") is True:
        info = export_mesh(out / "hull.glb", mesh, contract("vessel", [0.0, 0.0, 0.0]), mode="research")
        rec["asset"] = dict(file="hull.glb", sha256=info["sha256"], coordinates=info["coordinates"], vertex_max_error_m=info["vertex_max_error_m"])
    else:
        rec["asset"] = None
        rec["assumptions"].append("网格没有通过封闭核验（" + not_closed + "），没有导出 GLB。")
    if res.get("dropped"):
        weak.append("degenerate_bow_truncated: 最前端有几圈退化成一条竖线（首柱处左右两舷重合），截到最后一个还是多边形的圈，最前端少了 "
                    f"{max(res['dropped']) - min(res['dropped']):.3f} 米")
    if res.get("apex"):
        rec["assumptions"].append("首端缩成一个点（尖首），用顶点收口。")
    rec["units"] = dict(units_per_m=ue["units_per_m"], basis=ue["basis"], agree=ue["agree"],
                        evidence=[dict(source=e["source"], raw=e["raw"], units_per_m=e["units_per_m"]) for e in ue["evidence"]])
    rec["evidence"] = {"quality.json": fingerprint(out / "quality.json")}     # 证据文件绑到这一次运行：定级/交付说明按指纹核对，防止混用别的运行的证据
    if rec["asset"] is None:
        t = q["型值表_对网格"]
        blocked.append("mesh_not_verified: 搭出来的网格没有通过封闭核验（" + not_closed + "），没有导出 GLB。"
                       f"型值表对模型：平均 {t['平均毫米']} 毫米，最大 {t['最大毫米']} 毫米"
                       + (f"（{t['超过20毫米的格数']} 格超过 20 毫米，最差的一格：{t['最差'][0]}）" if t["超过20毫米的格数"] else "")
                       + "。哪里和图对不上见 table-vs-model.csv 和 quality.json；原因逐条列在 weak 里")
        rec["blocked"] = blocked
        return "blocked", rec, dict(q=q, rep=rep)
    return ("partial" if weak else "complete"), rec, dict(q=q, rep=rep)


ROLE_NAME = {"wl": "水线半宽", "buttock": "纵剖线高度", "bl": "平底边线半宽", "bottom": "船底高度", "deck_y": "甲板边线半宽", "deck_z": "甲板边线高度"}


def name_of(role, param):
    return ROLE_NAME.get(role, role) + (f" {param:g}" if param is not None else "")


def observations(ot, lp, M, src, rec, ue, q, quality_sha):
    """标准化型值：整船路径核过的型值表（图纸单位、表头数字）换成米，逐格带上原文、图元句柄、行列表头的句柄和来源。
    rows 是每一格（各列含义都在）；waterlines 是历史链（cad_input.extract → geometry.build_shell）用的行格式，键名相同：
    站的纵向位置 x_m、水线高度 z_m、半宽 breadth_m（米），只有图上印了的数才算数（provenance 是 drawing），
    空格、斜线、按图上的线补的格、矛盾的格一律 breadth_m = None、provenance = unknown——派生的数不混进印着的数里。不是成果文件。"""
    t, u = ot.t, M._u
    rows, waterlines = [], []
    heads = lambda ci: [h for ri in ot.header_rows for h in t.handles(ri, ci)]
    bottom = {st: M.table.get((st, "bottom", None)) or 0.0 for st in M.S}      # 船底高度处处相同（平底船）时，平底边线也是一条等高的“水线”
    flat = len(set(bottom.values())) == 1
    for (st, role, param), (v, raw, ri, ci) in ot.cells.items():
        value = None if v is None else v * u
        kind = ("inferred_from_lines" if raw in ("同上", "同左") else "unreadable" if v is None and "|" not in raw and raw.strip() not in ("", "/")
                else "conflict" if v is None and "|" in raw else "drawing" if v is not None else "slash" if raw.strip() == "/" else "blank")
        hs = t.handles(ri, ci)
        row = dict(station=float(st), x_m=float(st * M.spacing), role=role, role_name=ROLE_NAME[role],
                   label_m=float(M._m(param)) if role in ("wl", "buttock") and param is not None else None,
                   cell=[t.n_rows - ri, ci + 1], raw=raw or None, value_m=value, provenance=kind, handles=hs,
                   row_header=t.handles(ri, ot.station_col), column_header=heads(ci),
                   **({"inferred_m": value} if kind == "inferred_from_lines" else {}))
        rows.append(row)
        if role in ("bl", "wl", "deck_y"):
            row["height_m"] = M._m(param) if role == "wl" else float(bottom[st]) if role == "bl" else M.table.get((st, "deck_z", None))
        if role == "wl" or (role == "bl" and flat):                 # waterlines 只收等高的：各条水线，和平底船的平底边线；甲板边线的高度沿船长变，放在 rows 里
            printed = kind == "drawing"
            waterlines.append(dict(x_m=row["x_m"], z_m=row["height_m"], breadth_m=value if printed else None,
                                   raw=(raw or None) if printed else None, handle=hs[0] if printed and hs else None,
                                   row_header=(row["row_header"] or [None])[0], column_header=(row["column_header"] or [None])[0],
                                   provenance="drawing" if printed else "unknown", **({"role": "bl"} if role == "bl" else {})))
    tv = q["型值表_对网格"]
    return dict(schema="offset-observations/1", skill_version=version(), engineering_approved=False, formal_calculation_authorized=False,
                source=dict(file=src.name, sha256=rec["source"]["sha256"]), dxf_sha256=rec["dxf"]["sha256"],
                units=dict(per_metre_drawing_units=ue["units_per_m"], basis=ue["basis"], table_number_to_m=u,
                           station_spacing_m=M.spacing, coordinate_frame="x 以 0 号站为原点、向船首；表里的纵向位置原点不同时见 station_positions"),
                stations=[dict(station=float(s), x_m=float(s * M.spacing)) for s in M.S], station_positions=rec.get("station_positions"),
                verification=dict(file="quality.json", sha256=quality_sha,
                                  table_vs_mesh=dict(mean_mm=tv["平均毫米"], max_mm=tv["最大毫米"], cells=tv["比了的格数"], cells_without_model=tv["模型上没有对应的格数"]),
                                  table_interpretation=(rec.get("table_interpretation_check") or {}).get("status")),
                provenance_kinds=dict(drawing="图上印了的数", blank="空格", slash="斜线（这个位置没有点）", inferred_from_lines="空格，按图上认出的线核过、按同上或同左补的（派生，见 inferred_m）",
                                      conflict="重复的表头、数互相矛盾，没有取数", unreadable="有文字，读不出数"),
                not_in_waterlines=dict(deck_edge="甲板边线的高度沿船长变化，不是等高的一层：在 rows 里（role 是 deck_y、deck_z）",
                                       **({} if flat else {"bl": "船底高度各站不同，平底边线不在同一个高度上：在 rows 里（role 是 bl）"}),
                                       buttock="纵剖线给的是某个半宽处的高度，不是 (站, 高度) → 半宽：在 rows 里（role 是 buttock）"),
                note="型值表的数按单位证据换成米；对不对以 quality.json 的“型值表对网格”为准。不是成果文件。",
                rows=rows, waterlines=waterlines)


def fallback_interpretation_check(lp, ue):
    """备用路径里候选解释核得了的那一部分：图上带单位的尺寸文字和采用的比例一致不一致（门槛同高精度路径），每一列在图上有几条见证线（只报不卡）。
    核不了的那一部分如实列出：没有独立于型值表的网格。所以 status 一律是 not_verified，弱项里照例有 table_interpretation_unverified。"""
    k = ue.get("units_per_m")
    dims = [e for e in ue.get("evidence") or [] if e.get("units_per_m") and str(e.get("source", "")).startswith("图上文字“") and "旁证" not in e["source"]]
    off = [e["source"] for e in dims if k and abs(e["units_per_m"] / k - 1) >= 0.01]
    tol, wit = _witnesses(lp, lp.rest)
    cols = lp.ot.columns
    named = [c for c in cols if c.role not in ("station", "unknown", X)]
    no_wit = [f"第 {c.index + 1} 列（{_role_word(c)}）" for c in named if not wit.get((c.role, c.param))]
    checks = dict(
        labelled_dimensions_agree=dict(value=f"{len(dims) - len(off)}/{len(dims)}", limit="全部一致（1% 以内）", passed=(not off) if dims else None,
                                       note="图上带单位的尺寸文字（站距、船宽、船长、比例）各自算出的比例要和采用的一致" + ("；不一致的：" + "、".join(off) if off else "")),
        columns_have_witness=dict(value=f"{len(named) - len(no_wit)}/{len(named)}", limit="只报不卡", passed=None,
                                  note="型值表每一列在图上的见证线：读数和这一列印的数对得上的曲线" + ("；没有见证线的列：" + "、".join(no_wit) if no_wit else "")),
        table_vs_mesh=dict(value=None, limit="型值表对网格的平均、最大毫米（交付分级科学几何的门槛）", passed=None,
                           note="备用路径核不了：表域模型的格点就是型值表的数，没有独立于它的网格"),
        loo=dict(value=None, limit="留一法的平均毫米", passed=None, note="备用路径核不了：表域模型不拿曲线建面，没有留一法"),
        body_sections_mean=dict(value=None, limit="画了的剖面对模型的平均毫米", passed=None, note="备用路径不按剖面建面：画了的剖面只拿来对（quality.json 的“图上的线·对模型”）"))
    return dict(status="not_verified", schema="offset-interpretation-check/1",
                standard="交付分级 use-class-gates/1 里科学几何的数字门槛；备用路径只能核其中的图上带单位的尺寸文字，其余几项核不了，所以不记 verified",
                checks=checks, units=dict(units_per_m=k, basis=ue.get("basis")),
                note="候选解释在备用路径里没有通过完整的图纸证据核验：模型只在这种读法下成立，不能当作和图纸一致")


def fallback_run(d, ot, lp, ue, src, out, rec, reg, interpretation, unknown_cols):
    """备用几何建模路径（T32）的一次运行：接在高精度路径的前半段（读图、配准、单位、纵向位置的核对）后面，搭表域模型、对图上的线和带单位的尺寸、
    写证据、按坐标契约导出。返回 (弱项, 假设, 摘要)；做不了时抛 table_domain.Blocked（原因带着已经查到的东西）。
    reg 是已经写出去的配准证据：同一列里有读数分得开的线（身份没定）只当留出，不进建模。含义没定的列、重复而矛盾的格，照高精度路径的写法列为弱项。"""
    flagged = {m["handle"] for v in ("plan", "prof") for m in (reg or {}).get("views", {}).get(v, {}).get("identified", []) if m["apart_sharers"]}
    res = table_domain.model(d.doc, ot, lp, ue, src.name, flagged)
    info = table_domain.export(out, res)
    dump(table_domain.quality_report(res, rec), out / "quality.json")
    dump(dict(schema="fallback-table-rows/1", engineering_approved=False, formal_calculation_authorized=False,
              note="表域模型用的每一格：站号、层、半宽（米）、来源、图元句柄。不是成果文件。", rows=res["rows"]), out / "table-rows.json")
    weak, assumed = table_domain.notes_and_weak(res, lp)
    if asymmetry_record(lp.asymmetry):                        # 图上有话说：镜像这件事按实际情况说（同高精度路径）
        rec["asymmetry"] = lp.asymmetry
        more_weak, more_assumed = symmetry_notes(lp.asymmetry, getattr(lp, "symmetry_declared", False))
        weak += more_weak
        assumed = [a for a in assumed if a != "左右按型值表的半宽镜像（对称假设）。"] + more_assumed
    elif getattr(lp, "symmetry_declared", False):
        assumed.append("调用方用 --assume-symmetric 声明了两舷对称：图上没有非对称的证据，这个声明没有改变任何处理（本来就是对称假设）。")
    if unknown_cols:
        weak.append(unknown_columns_text(unknown_cols, []))
    if ot.conflicts:
        groups = {}
        for c in ot.conflicts:
            groups.setdefault((c["role"], c["param"], tuple(c["columns"])), []).append(c)
        said = "；".join(f"第 {'、'.join(map(str, k[2]))} 列都是“{name_of(k[0], k[1])}”，{len(cs)} 格（例如 {cs[0]['station']:g} 号站 {' 和 '.join(cs[0]['raw'])}）" for k, cs in groups.items())
        weak.append(f"table_fields_conflict: 型值表里有 {len(ot.conflicts)} 格重复的表头、数却互相矛盾——{said}。这些格没有取数，表域也就缺这几个格；"
                    "哪一列是对的用 --table-interpretation 写明")
    if ot.duplicates:
        same = {}
        for d_ in ot.duplicates:
            same[(d_["role"], d_["param"], tuple(d_["columns"]))] = same.get((d_["role"], d_["param"], tuple(d_["columns"])), 0) + 1
        assumed.append("重复的表头、各格的数一致，合成了一列：" + "；".join(f"第 {'、'.join(map(str, k[2]))} 列都是“{name_of(k[0], k[1])}”（{n} 格）" for k, n in same.items()))
    if interpretation is not None:
        rec["table_interpretation_check"] = fallback_interpretation_check(lp, ue)
        c = rec["table_interpretation_check"]["checks"]
        weak.append("table_interpretation_unverified: 候选解释在备用路径里没有通过完整的图纸证据核验——核得了的：图上带单位的尺寸文字 "
                    f"{c['labelled_dimensions_agree']['value']} 一致、{c['columns_have_witness']['value']} 的列有见证线；核不了的：型值表对网格、留一法、画了的剖面对模型"
                    "（表域模型没有独立于型值表的网格）。表头文字到底是不是这个意思，要人看图确认")
        assumed.append("型值表各列的含义来自调用方（智能体）给的候选解释，在备用路径里没有通过完整的图纸证据核验（见弱项 table_interpretation_unverified）：模型只在这种读法下成立。")
    rec["asset"] = dict(file="hull.glb", sha256=info["sha256"], coordinates=info["coordinates"], vertex_max_error_m=info["vertex_max_error_m"])
    rec["admission"] = res["admission"]                      # 放行依据（QA-08B）：局部几何，按核过的表域和图上的边界证据放行，不只因为水密
    dm, cv = res["domain"], res["curves_vs_model"]
    summary = dict(path="fallback", size_m={k: round(v, 4) for k, v in res["size_m"].items()},
                   domain=dict(x_range_m=dm["x_range_m"], z_range_m=dm["z_range_m"], n_stations=dm["n_stations"], n_levels=dm["n_levels"], cells=dm["cells"],
                               whole_table_cells=dm["whole_table"]["cells"], 表域两头各差多少=dm["没建的高度"], 另有哪几块=dm["另有哪几块"]),
                   curves_vs_model=cv["totals"], dimensions_vs_model=res["dimensions_vs_model"],
                   mesh=dict(closed=res["qa"].get("closed_verified"), self_intersection_pairs=res["qa"].get("self_intersection_pairs"), vertices=int(len(res["mesh"].vertices))),
                   volume_m3=round(float(res["qa"]["signed_volume_m3"]), 3))
    return weak, assumed, summary


def mesh_problem(qa):
    """网格为什么没通过“封闭、顶点流形、无自交”的核验：一句话，只说没过的那一项和数量（quality() 的结果）；通过了返回 None。"""
    if qa.get("closed_verified") is True:
        return None
    said = []
    if qa.get("verification_status") == "environment_blocked" or qa.get("verification_error"):
        said.append(f"封闭核验没有做成（{qa.get('verification_error')}）")
    top = qa.get("topology") or {}
    count = lambda v: len(v) if isinstance(v, (list, tuple)) else int(v)          # quality() 里记的是个数；核对的原始结果里是清单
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


def tumblehome(M, tol=5e-3):
    """型值表里哪些站号的甲板边线比它下面的水线窄（剖面越往上越往里收，内倾）。现在的搭法只搭得出越往上越宽或等宽的剖面，
    这种站号的剖面和型值表对不上；先从表里认出来，报成弱项，不等到网格自交才发现。"""
    out = []
    for st in M.S:
        deck = M.table.get((st, "deck_y", None))
        below = [v for (s, role, _), v in M.table.items() if s == st and role == "wl"]
        if deck is not None and below and max(below) > deck + tol:
            out.append(float(st))
    return out


def labelled_dimensions_text(lc):
    """带单位的文字互相矛盾时的话：阻塞（conflict）和弱项（outlier／resolved_by_caller）共用，照 status 说清楚。"""
    said = "；".join(f"“{r['name']}” {r['raw'].split('；')[0]}——按它算每米 {r['units_per_m']:g} 个图纸单位"
                    + (f"（文字的句柄 {'、'.join(r['handle'])}）" if isinstance(r.get("handle"), (tuple, list)) and len(r["handle"]) > 1 else "")
                    for r in lc["off"])
    rest = lc["n"] - len(lc["off"])
    if lc["status"] == "conflict":
        return (f"labelled_dimensions_conflict: 图上带单位的文字互相矛盾，分不出哪一条对——{said}。"
                + (f"其余 {rest} 条给出同一个比例，可是对不上的这几条和型值表的数对图上曲线的比例也相符（或者它对谁都不符），没有独立的证据判哪一条对。" if rest
                   else "图上只有这几条带单位的文字，没有别的证据可判。")
                + "没有建模。请核对图纸：改正写错的文字，或者核过以后用 --units-per-m 给出每米多少图纸单位")
    if lc["status"] == "resolved_by_caller":
        return (f"labelled_dimensions_resolved_by_caller: 图上带单位的文字互相矛盾——{said}；每米 {lc['adopted_units_per_m']:g} 个图纸单位是调用方核过图纸以后用 --units-per-m 给的，"
                "不是从图上读出来的。对不上的文字留着（回执 labelled_dimensions），请核对")
    return (f"labelled_dimension_outlier: 图上带单位的文字有 {len(lc['off'])} 条和其余的对不上——{said}；采用每米 {lc['adopted_units_per_m']:g} 个图纸单位"
            f"（其余 {rest} 条一致，型值表的数对图上曲线的比例也和它相符、和对不上的这几条不符）。对不上的文字没有用来定比例，高精度路径的搭法也不读它们（模型按其余几条搭）；请核对图纸上的这一处")


def station_labels_text(sl):
    r = sl["off"][0]
    return (f"station_labels_conflict: 图上印在站线旁边的站号文字有 {len(sl['off'])} 个都挨着别的站的线（例如写着 {r['label']:g} 的挨着 {r['beside_station']:g} 号站的线，"
            f"句柄 {r['handle']}），对得上的只有 {sl['on']} 个——多半是站线格的编号错了位，或者型值表和图用的是两套站号。没有建模。"
            "请对照图纸核对站号；型值表读得不对时用 --table-interpretation 写明")


def wl_header_text(wl):
    said = "、".join(f"{r['header'] or format(r['number'], 'g') + 'WL'}（句柄 {r['handle'][0] if r['handle'] else None}）" for r in wl["unmatched"])
    return (f"wl_header_unmatched: 表头有 {len(wl['unmatched'])} 个水线数在纵剖面图里没有同一高度的长横线（{said}；表头的数里 {wl['drawn']} 个有）。"
            "可能是表头的数写错了位，也可能这条水线没有画成贯通线，分不出；这一列的数在模型里按表头的高度放，没有别的核对。请对照图纸")


def no_deck_columns_text(lp):
    """型值表里没有甲板边线的两列（或缺一列）时的高精度路径阻塞：三个视图已经对上型值表，可是剖面要从船底拼到甲板边线，表里没有这两列的数。
    说清缺的是哪一列、为什么不拿最高的水线顶替、接下来可以走哪条路（备用路径，T32）。"""
    missing = [w for r, w in (("deck_y", "甲板边线半宽"), ("deck_z", "甲板边线高度")) if not lp.col(r)]
    return ("no_deck_edge: 型值表里没有" + "、".join(missing) + ("这两列" if len(missing) == 2 else "这一列") + "。"
            "三个视图的坐标架已经对上型值表（配准成立，依据和图元句柄在 registration.json），可是高精度路径的剖面要从船底拼到甲板边线，"
            "表里没有" + ("这两列" if len(missing) == 2 else "这一列") + "的数，拼不出剖面，没有建模。不把最高的水线当甲板边线，也不拿图上的线量出来的数顶替型值。"
            "要一个研究级的降级模型（只到型值表给出数的范围，上下两头封平），用备用路径：ship-reconstruction fallback <型线图> --out <新目录>（参数同 hull）；它最多定到视觉展示。")


def asymmetry_record(asym):
    """回执里要不要写左右舷的证据：图上有话说时才写（明确的证据、两舷一致的旁证、写了舷别的文字）。只画了一侧、也没有注记的图不写，回执和以前一样。"""
    return asym if asym["explicit"] or asym["both_sides_agree"] or asym["side_words"] else None


def asymmetric_text(asym):
    """有明确的非对称证据时的阻塞：证据是什么（文字、图元句柄）、为什么不建模、声明对称怎么办。"""
    return ("asymmetric_hull: 图上有明确的非对称证据——" + asym["text"] + "。两条建模路径都是左舷按右舷的镜像，做不了非对称船体，没有建模，不自动镜像。"
            "遇到这一条：报告冲突，停止建模，不要自行加 --assume-symmetric 继续，也不要改走备用路径绕过。认为是误检的，要由用户提供能解决这一具体冲突的图纸证据、"
            "按已有的人工确认流程确认了，才带着人的确认用 --assume-symmetric 重跑（照常建模并记成弱项）；证据（文字和图元的句柄）在回执的 asymmetry 里")


def symmetry_notes(asym, declared):
    """左右按镜像这件事在回执里怎么说：返回 (弱项, 假设)。声明过就是调用方给的；没声明时，另一侧的线对得上、两侧都画了剖面只是旁证，不是证明。"""
    weak, assumed = [], []
    if declared:
        weak.append("symmetry_given_by_caller: 调用方核过图纸，用 --assume-symmetric 声明两舷对称"
                    + ("；图上有被当作非对称证据的东西（" + asym["text"] + "），没有采用，证据留在回执的 asymmetry 里" if asym["explicit"] else "")
                    + "。这个声明不是从图上取证的，对不对要人看图确认")
        assumed.append("左右按镜像（对称假设）：是调用方核过图纸以后用 --assume-symmetric 声明的，不是从图上取证的。")
        return weak, assumed
    agree, both = len(asym["opposite_lines"]["agree"]), len(asym["body_sections_on_both_sides"])
    if agree or both:
        assumed.append("左舷按右舷的镜像（对称假设）：半宽水线图另一侧也画了线，" + (f"{agree} 条镜像到这一侧以后都对得上" if agree else "没有对得上的线")
                       + (f"；横剖线图有 {both} 个站号两侧都画了剖面、都对上了型值表" if both else "") + "。对称假设有图上的旁证，不是证明")
    if asym["side_words"]:
        assumed.append("左舷按右舷的镜像（对称假设）：图上写了舷别的文字（" + "、".join(f"“{w['text']}”" for w in asym["side_words"][:3]) + "），没有说两边不一样；没有据此判非对称")
    return weak, assumed


def unknown_columns_text(cols, blocked):
    """型值表里有数字、可含义没定下来的列：说清是哪几列、表头写的什么、怎么办。blocked 是已有的阻塞原因（没有就是空列表）。"""
    named = "、".join(f"第 {i} 列" + (f"（{label}）" if label else "") for i, label in cols[:12]) + ("等" if len(cols) > 12 else "")
    why = f"——表头的写法没有认出，模型没有用这些列，上面那条阻塞（{blocked[-1].split(':')[0]}）多半由此而来" if blocked else \
          "——表头的写法没有认出，模型没有用这些列，和图纸一致的程度因此要打折扣"
    return (f"table_columns_unknown: 型值表有 {len(cols)} 列数字的含义没有定下来（{named}）{why}。"
            "table-evidence.json 里有表格文字和照着填的候选解释模板：由调用方提出候选解释，用 --table-interpretation 交给流程核验")


def interpretation_arg(text):
    """--table-interpretation：offset-interpretation/1 的 JSON，或者存它的文件路径。"""
    s, path = text, Path(text)
    if path.is_file():
        s = path.read_text(encoding="utf-8")
    try:
        v = json.loads(s)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"要写成 offset-interpretation/1 的 JSON（或存它的文件路径）：{exc}") from None
    if not isinstance(v, dict):
        raise argparse.ArgumentTypeError("要写成一个 JSON 对象")
    if v.get("schema") != INTERPRETATION_SCHEMA:
        raise argparse.ArgumentTypeError(f'对象里的 schema 要写 "{INTERPRETATION_SCHEMA}"')
    return v


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("drawing", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--opts", default=None, help="搭法的开关（JSON 对象）；不给就用默认")
    p.add_argument("--dx", type=float, default=0.1, help="沿船长方向的圈间距（米）")
    p.add_argument("--oda", help="DWG 转换器（ODA File Converter 可执行文件）；不给就用本机 dwg2dxf")
    p.add_argument("--bigfont", help="图上大字体转义文字（\\M+nXXXX）用的编码，例如 gb18030、big5；不给就按 gb18030、big5、cp932、cp949 依次试")
    p.add_argument("--units-per-m", type=positive, default=None,
                   help="每米多少图纸单位（你核对过图纸标题栏的比例或主尺度以后给，例如 1:25 的毫米图是 40）。图上没有带单位的文字时用它；照样拿图核，和图对不上就阻塞")
    p.add_argument("--table-interpretation", type=interpretation_arg, default=None,
                   help="型值表的候选解释（offset-interpretation/1 的 JSON 或存它的文件）：表头认不出时给 station_column（站号列，1 起）或 stations"
                        "（逐行站号）、columns（各列含义：\"bl\"、\"wl 300\"、\"buttock 500\"、\"bottom\"、\"deck half\"、\"deck height\"）、"
                        "cell_scale（表里的数字乘上它＝图纸单位）。照常拿图纸曲线、尺寸、单位证据核，核不过记弱项；解释用上了会核验并记录")
    p.add_argument("--fallback", action="store_true",
                   help="备用几何建模路径（T32）：高精度路径走不完时（例如停在 no_deck_edge）用历史链现成的船壳算法搭表域模型，最多定到视觉展示")
    p.add_argument("--assume-symmetric", action="store_true",
                   help="调用方核过图纸、确认两舷对称：图上有明确的非对称证据（asymmetric_hull）时声明了才建模，记成弱项 symmetry_given_by_caller")
    p.add_argument("--table-evidence-only", action="store_true",
                   help="只把型值表的中间识别结果导出来（table-evidence.json：表格文字、每列的数字、自动认出的含义、照着填的候选解释模板），不建模；退出码 4")
    a = p.parse_args(argv)                                     # argv：备用路径的入口（scripts/fallback.py）在前面加上 --fallback 以后原样转过来
    if a.oda and not Path(a.oda).expanduser().is_file():
        p.error(f"--oda 给的转换器不存在：{a.oda}")
    try:
        given = json.loads(a.opts or "{}")
    except ValueError as exc:
        p.error(f"--opts 要写成一个 JSON 对象（{{\"开关\": 值}}）：{exc}")
    if not isinstance(given, dict):
        p.error("--opts 要写成一个 JSON 对象（{\"开关\": 值}），不是列表或单个值")
    try:
        src = a.drawing.resolve(strict=True)
        out = a.out.resolve()
        if not src.is_file() or src.suffix.lower() not in (".dxf", ".dwg"):
            raise ValueError("输入必须是一个 DXF 或 DWG 文件")
        if out.exists():
            raise ValueError("输出目录必须是新的：请使用输入目录之外的新目录")
        out.mkdir(parents=True)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    opts = dict(DEFAULT_OPTS, **given)
    rec = dict(schema="lines-plan/1", engineering_approved=False, formal_calculation_authorized=False, opts=opts)
    try:
        status, rec, extra = run(src, out, opts, a.dx, a.oda, a.bigfont, units_per_m=a.units_per_m,
                                 interpretation=a.table_interpretation, evidence_only=a.table_evidence_only, fallback=a.fallback,
                                 assume_symmetric=a.assume_symmetric)
    except Exception as exc:                      # 失败也留下回执
        status = "failed"
        rec.update(status=status, error=dict(type=type(exc).__name__, message=str(exc), traceback=traceback.format_exc()))
        (out / "error.log").write_text(rec["error"]["traceback"], encoding="utf-8")
    rec["status"] = status
    dump(rec, out / "receipt.json")
    print(json.dumps(dict(output=str(out / "receipt.json"), status=status, exit=EXIT[status],
                          **({k: rec[k] for k in ("blocked", "weak", "summary") if k in rec})), ensure_ascii=False, default=str))
    return EXIT[status]


if __name__ == "__main__":
    raise SystemExit(main())
