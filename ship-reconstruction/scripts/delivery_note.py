#!/usr/bin/env python3
"""交付说明：把各条路径已经写出的回执和定级结果读回来，写成给评审人先看的一页——出了什么、依据是什么、哪里弱、哪里要人看。
只读文件，不重新量几何，不改任何模型；每一个数都是从文件里读回来的（读了哪些文件、各自的指纹记在 说明依据.json），读不到的写“没给”。
给了定级目录时，定级结果里记的证据指纹要逐份对上交给评审人的这些运行目录里的文件——对不上（换了文件、混了别的运行的证据）就不写这份说明。

  python scripts/delivery_note.py --out <新目录> [--route <分流目录>] [--hull <型线图路径的运行目录>] [--read <读布置图的运行目录> …]
                                  [--assembly <布置表路径的运行目录>] [--grade <定级目录>] [--run <原证据链分步运行的输出目录>]

先定级（grade_by_use.py），再写这份说明：给了定级目录时，这一页的结论和定级一致。
只有阻塞回执、没有模型时不用定级：只给了阻塞的船壳回执（可附同图的分流），没有给装配、读图、原证据链的目录时，这一页直接写
“本次提供的船壳运行未交出可定级模型”。它不从这一份回执推断整个任务没有成功过——重试成功过的，要拿实际成功的那个目录去定级、出说明，不拿失败的回执代替。
只给船壳定级（没有装配）时结构功能不评：这一页写“没评”，不写成没过，更不写成都过了。
输出：交付说明.md、说明依据.json、SHA256SUMS。
退出码：0 写出来了；2 参数写错（一份成果都没给、输出目录已存在）；4 要读的文件缺了或读不了、不是合法的 JSON（含 NaN/Infinity），
       或者定级结果和要交付的文件对不上号（原因打在标准输出和标准错误里）。"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import grade_by_use as G

LIMIT = 8                      # 每一类假设、弱项在这一页上最多列几条，其余的指出在哪个文件里
DIRS = ("route", "hull", "read", "assembly", "grade", "run")
SOURCE = dict(total="共", traced="来自图纸", partial="来自图纸但有假设项", assumed="全是假设", unverified="没核上",
              withheld="被拦住", not_built="没搭出来", volume_only="只算体积")
SCALE = dict(notes="按图纸上的文字", geometry="按图上量的几何", hull="按船壳", assumed="假设", unknown="没写明")
REPORT = dict(body_sections_max_mm="画了的剖面对模型，最大（毫米）", body_sections_within_10mm="画了的剖面在 10 毫米以内",
              body_sections_drawn="画了的剖面数", loo_max_mm="留一法，最大（毫米）", loo_within_10mm="留一法在 10 毫米以内",
              curves_on_model="图线落在模型上", allowed_weak_present="带着的允许弱项")


class Problem(Exception):
    """要读的文件缺了或读不了。"""


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cell(v):
    """文件里的一个值写成表里、句子里的一格：是/否、JSON、原样，没有的写“—”。"""
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return "—" if v is None or v == "" else str(v)


def limit_of(x):
    """门禁项的门槛：数字或文字；没有的写这一项的说明。"""
    return cell(x["limit"]) if x.get("limit") not in (None, "", [], {}) else cell(x.get("note"))


NOT_EVALUATED = "没评（没有给装配的运行目录）"        # 定级结果里这一类是空值：没有装配就不评，不等于过，也不等于没过


def failed_items(classes):
    """每一类的用途没过的门禁项：评了的给清单（空清单是全过），没评的给 None，定级结果里没有的这一类不给。"""
    return {k: (None if its is None else [x for x in its if not x["passed"]]) for k, its in classes.items()}


def short(d):
    return f"{str(d)[:12]}…" if d else "没记"


def meters(v):
    return f"{v:g} 米" if isinstance(v, (int, float)) else cell(v)


def per_m(v):
    return f"{v:g} 个图纸单位/米" if isinstance(v, (int, float)) else "比例没记"


def listed(title, items, where, text=lambda x: x):
    """一组条目：最多列 LIMIT 条，其余的指出在哪个文件里。"""
    items = list(items)
    if not items:
        return [f"- {title}：没有。"]
    L = [f"- {title}（{len(items)} 条{'，全文见 ' + where if len(items) > LIMIT else ''}）："]
    L += [f"  - {text(x)}" for x in items[:LIMIT]]
    if len(items) > LIMIT:
        L.append(f"  - ……其余 {len(items) - LIMIT} 条见 {where}。")
    return L


class Note:
    def __init__(self):
        self.basis = []          # 读了哪些文件、各自的指纹
        self.identity = []       # 定级结果记的证据指纹和交付的文件对上号了的，逐份记在这里

    def json(self, folder, name, role):
        path = Path(folder) / name
        if not path.is_file():
            raise Problem(f"{role}的目录里找不到 {name}")
        try:
            value = json.loads(path.read_text(encoding="utf-8"), parse_constant=G._no_nan)
        except ValueError as exc:
            raise Problem(f"{role}的 {name} 不是合法的 JSON") from exc
        self.basis.append(dict(role=role, file=name, sha256=sha256(path)))
        return value

    def same_set(self, folder, evidence, what):
        """定级结果里记的证据指纹，逐份对上交付的这一份运行目录里的文件：对不上就不写这份说明。"""
        if not isinstance(evidence, dict) or not evidence:
            raise Problem(f"定级结果里没有记{what}的证据指纹：定级和交付说明说的得是同一套文件")
        for name in sorted(evidence):
            path = Path(folder) / name
            if not path.is_file():
                raise Problem(f"{what}的运行目录里没有 {name}：定级结果说的不是这一份")
            if sha256(path) != evidence[name]:
                raise Problem(f"{what}的 {name} 和定级时不一样（定级 {str(evidence[name])[:12]}，现在 {sha256(path)[:12]}）："
                              "定级结果和要交付的文件不是同一套，不能写成交付说明")
            self.identity.append(dict(role=what, file=name, sha256=evidence[name]))


def verdict(cls, failed):
    """结论那一句里说一类用途过没过。只有评了、而且一项没过的都没有，才说门禁项都过了。"""
    if cls not in failed:
        return f"{G.CLASS_NAME[cls]}这一类在定级结果里没有。"
    its = failed[cls]
    if its is None:
        return f"{G.CLASS_NAME[cls]}{NOT_EVALUATED}。"
    return f"{G.CLASS_NAME[cls]}没过。" if its else f"{G.CLASS_NAME[cls]}的门禁项都过了（独立验收记录和工程批准仍以人的为准）。"


def interpretation_check(hull, g):
    """船壳的型值表按候选解释读时的核验记录；没按候选解释读、或者没有逐项记录时返回 None。
    船壳回执和定级结果哪边有核验记录用哪边（只给定级目录时回执不在手上）。"""
    chk = (hull or {}).get("table_interpretation_check") if (hull or {}).get("table_interpretation") is not None else None
    if chk is None and isinstance((g or {}).get("report"), dict) and isinstance(g["report"].get("table_interpretation"), dict):
        chk = g["report"]["table_interpretation"]
    return chk if isinstance(chk, dict) and chk.get("checks") and chk.get("status") in ("verified", "not_verified") else None


def interpretation_basis(hull, g):
    """船壳的型值表按候选解释读时，依据那一节要说的一句话；没按候选解释读返回 None。"""
    chk = interpretation_check(hull, g)
    if chk is None:
        return None
    c = chk["checks"]
    numbers = f"型值表对网格平均 {cell((c.get('table_vs_mesh_mean') or {}).get('value'))}、最大 {cell((c.get('table_vs_mesh_max') or {}).get('value'))} 毫米"
    if chk["status"] == "verified":
        return f"- 型值表各列的含义来自调用方（智能体）的候选解释，**已拿图纸核住**（{numbers}，都在交付分级的门槛以内；逐项在船壳回执的 `table_interpretation_check`）。"
    return f"- 型值表各列的含义来自调用方（智能体）的候选解释，**没有通过图纸证据的核验**（{numbers}）：模型只在这种读法下成立，不能当作和图纸一致。"


def route_item(x):
    """分流回执里的一条。分流给整套图说的话没有文件名（`drawing` 是空的）：写“整套图纸”，不印 None（T40）。"""
    if not isinstance(x, dict):
        return x
    return f"`{x['drawing']}`：{x.get('why')}" if x.get("drawing") else f"整套图纸：{x.get('why')}"


def same_drawing_rows(route, hull):
    """分流回执的 `drawings` 里和这份船壳是同一张原图的那几行：原图指纹（转换前原件的摘要，分流行记在 `sha256`、船壳回执记在 `source.sha256`）相同。
    不凭文件名：两张不同的图可以同名（都是 `input.dxf`），同一个名字也可能是另一套图里的。哪一边没有原图指纹，就是 None（T40 续）。"""
    want = (hull.get("source") or {}).get("sha256") if isinstance(hull, dict) else None
    if not route or not (isinstance(want, str) and want):
        return None
    return [d for d in route.get("drawings") or [] if isinstance(d, dict) and isinstance(d.get("sha256"), str) and d["sha256"] == want]


def screened_out(route, hull):
    """初筛时分流对船壳所依据的那张图说过做不了：把它判成认不出图种，或者说这套图里没有认得出的型线图。
    先按原图指纹对上是哪张图（见 same_drawing_rows），对上了才看分流对它说过什么。
    None 是未关联：没有分流回执或船壳回执、哪一边缺原图指纹、没有指纹相同的那一行、对上的那几行图种互相矛盾。
    True 是对上了、分流说过做不了：对上的那几行里有一行认不出图种，或者（对上了行以后）分流说这套图里没有认得出的型线图。False 是对上了、分流没这么说（T40、T40 续）。"""
    hit = same_drawing_rows(route, hull)
    if not hit:
        return None
    kinds = {d.get("kind") for d in hit}
    if len(kinds) != 1:
        return None
    if "unknown" in kinds:
        return True
    return any(isinstance(w, str) and w.startswith("no_lines_drawing") for w in route.get("weak") or [])


def after_screening(hull, g):
    """初筛认不出这张图、船壳回执记录的这一路还是跑了：“哪里弱”里接在分流回执后面的一条——交付的船壳出自哪一次运行，候选解释核没核住。
    只说回执里写着的；两份回执谁先谁后，回执里没有记，这里不断言（T40、T40 续）。"""
    if hull.get("asset") is None:
        return "- **本次提供的船壳回执记录的结果**：这一份船壳回执记录的是阻塞、没有交出模型（原因见“出了什么”）；初筛的结论和这份回执都留着。"
    chk = interpretation_check(hull, g)
    if chk is None:
        return "- **本次提供的船壳回执记录的结果**：交付的船壳出自这份船壳回执记录的那次型线图路径运行，没有用候选解释；上面初筛的结论是按自动读法下的。"
    if chk["status"] == "verified":
        return ("- **本次提供的船壳回执记录的解释核验**：交付的船壳出自这份船壳回执记录的那次重跑，带着调用方（智能体）的候选解释，`table_interpretation_check.status` 是 `verified`——已拿图纸核住；"
                "上面初筛认不出这张图，是按自动读法、没有候选解释时下的结论。")
    return ("- **本次提供的船壳回执记录的解释核验**：交付的船壳出自这份船壳回执记录的那次重跑，带着调用方（智能体）的候选解释，`table_interpretation_check.status` 是 `not_verified`——"
            "没有通过图纸证据的核验，模型只在这种读法下成立，不能当作和图纸一致。")


def build(a):
    n = Note()
    g = inv = None
    if a.grade:
        g = n.json(a.grade, "grading.json", "定级")
        if (a.grade / "assumptions.json").is_file():
            inv = n.json(a.grade, "assumptions.json", "定级")
    hull = n.json(a.hull, "receipt.json", "船壳") if a.hull else None
    asm = n.json(a.assembly, "receipt.json", "装配") if a.assembly else None
    reads = [n.json(d, "receipt.json", "读布置图") for d in a.read]
    route = n.json(a.route, "routing.json", "分流") if a.route else None
    run = n.json(a.run, "result.json", "原证据链") if a.run else None
    if g:                                                                                     # 定级结果说的就是手上这份：证据逐份按指纹对
        ev = (g.get("evidence") or {})
        if a.hull:
            n.same_set(a.hull, ev.get("hull"), "船壳")
        if a.assembly:
            n.same_set(a.assembly, ev.get("assembly"), "装配")
        ev_reads = ev.get("reads") or []
        if len(ev_reads) == len(a.read):
            for i, d in enumerate(a.read, 1):
                n.same_set(d, ev_reads[i - 1], f"读布置图（第 {i} 份）" if i > 1 else "读布置图")
    for i, r in enumerate(reads, 1):                                                          # 交付的读图回执说了用船壳/读图，就得是这一套
        said = (r.get("hull") or {}).get("sha256")
        if hull and (hull.get("asset") or {}).get("sha256") and said is not None and said != hull["asset"]["sha256"]:
            raise Problem(f"第 {i} 份读图回执用的船壳（{str(said)[:12]}）不是交付的这个（{str(hull['asset']['sha256'])[:12]}）：不是同一套，不写这份说明")
        shas = {v.get("sha256") for v in ((asm or {}).get("drawings") or {}).values() if isinstance(v, dict)}
        if shas and (r.get("drawing") or {}).get("sha256") not in shas:
            raise Problem(f"第 {i} 份读图回执读的图（{(r.get('drawing') or {}).get('file')}）不是装配时打开的那一套：不是同一套")
    graded = (g or {}).get("assets") or {}
    classes = (g or {}).get("classes") or {}
    failed = failed_items(classes)

    L = ["# 交付说明（研究模型）", "",
         "这一页只把各条路径的回执和定级结果读回来重述一遍，不重新量几何。数字都来自文件（读了哪些文件、各自的指纹见 `说明依据.json`）。",
         "研究模型不是工程模型：所有成果的 `engineering_approved`、`formal_calculation_authorized` 都是 false。", ""]

    L += ["## 结论：定到哪一级", ""]
    if g:
        said = [f"**这套成果定到：{g['level_name']}。**"]
        said += [f"{label}：{graded[key]['level_name']}。" for key, label in (("hull", "船壳"), ("assembly", "船壳＋装配")) if graded.get(key)]   # 只给船壳定级时装配是空值
        said.append(verdict("structure", failed))
        L += [" ".join(said), "", f"定级的退出码是 {cell(g.get('exit'))}（缺省要求科学几何；10 是没达到，不是程序失败）。", ""]
    elif hull and hull.get("status") == "blocked" and hull.get("asset") is None and not (a.assembly or a.read or a.run or a.grade):
        # 只有阻塞的船壳回执（可附分流）：没有可定级的模型，不叫人去跑必然退出 4 的定级；别的回执混在一起给时不走这一支（T38 续，Issue #107 评论 7660378544、7660818833）
        L += ["**本次提供的船壳运行未交出可定级模型，不作模型定级。**保留阻塞回执和本说明；缺失证据见下文“出了什么”。", ""]
    else:
        L += ["**这一页不说能交付到哪一级：没有给定级目录。**交付以前先跑 `python scripts/grade_by_use.py`（安装后 `ship-reconstruction grade`），"
              "再带着定级目录重写这份说明。", ""]

    L += ["## 出了什么", "", "| 部分 | 文件 | 状态 | 范围 | 指纹前 12 位 |", "|---|---|---|---|---|"]
    if hull:
        asset, size = hull.get("asset") or {}, (hull.get("summary") or {}).get("size_m") or {}
        extent = " × ".join(f"{name} {meters(size[k])}" for name, k in (("长", "length"), ("宽", "breadth"), ("高", "height")) if k in size) or "—"
        if hull.get("asset") is None:                                   # 阻塞的运行：回执在、模型没有——不能写成出了模型
            L.append(f"| 船壳 | 没有交出模型 | {cell(hull.get('status'))} | — | — |")
        else:
            L.append(f"| 船壳 | {cell(asset.get('file'))} | {cell(hull.get('status'))} | {extent} | {short(asset.get('sha256'))} |")
    elif graded.get("hull"):
        L.append(f"| 船壳 | {graded['hull']['file']} | {graded['hull']['level_name']} | {cell(graded['hull'].get('size_m'))} | {short(graded['hull'].get('sha256'))} |")
    if asm:
        asset, totals = asm.get("asset") or {}, (asm.get("summary") or {}).get("totals") or {}
        L.append(f"| 装配 | {cell(asset.get('file'))} | {cell(asm.get('status'))} | 构件 {totals.get('total', '—')} 个，装上 {len(asset.get('installed') or [])} 个 | {short(asset.get('sha256'))} |")
    elif graded.get("assembly"):
        L.append(f"| 装配 | {graded['assembly']['file']} | {graded['assembly']['level_name']} | {cell(graded['assembly'].get('nodes'))} 个节点 | {short(graded['assembly'].get('sha256'))} |")
    for row in (run or {}).get("assets") or []:
        L.append(f"| 原证据链 | {row.get('path')} | {cell(run.get('status'))} | {cell(row.get('role'))} / {cell(row.get('stage'))} | {short(row.get('sha256'))} |")
    if run:
        L.append(f"| 原证据链整体 | result.json | {cell(run.get('status'))} | 退出码 {cell(run.get('exit_code'))}；模式 {cell(run.get('mode'))} | — |")
    L.append("")
    if hull and hull.get("asset") is None:
        L += listed("船壳没有交出模型，原因", hull.get("blocked") or ["回执里没有写原因"], "船壳回执 `receipt.json` 的 `blocked`")
        L.append("")

    L += ["## 依据是什么", ""]
    if n.identity:
        L.append(f"- 定级结果记的证据指纹逐份对过（{len(n.identity)} 个文件）：定级说的就是交付的这一套文件，核对记录在 `说明依据.json` 的 `identity`。")
    drawing = (g or {}).get("hull_drawing") or (hull or {}).get("source")
    if drawing:
        L.append(f"- 船壳所依据的图纸：`{cell(drawing.get('file'))}`，指纹 `{short(drawing.get('sha256'))}`。")
    contract = ((hull or {}).get("asset") or {}).get("coordinates") or (graded.get("hull") or {}).get("coordinates")     # 船壳没交出模型时回执里没有 asset
    if contract:
        L.append(f"- 坐标：契约 `{cell(contract.get('version'))}`，{cell(contract.get('reference_frame'))}，单位 {cell(contract.get('unit'))}（GLB 按 {cell(contract.get('storage'))} 存）。")
    said = interpretation_basis(hull, g)
    if said:
        L.append(said)
    if asm and hull:
        same = (asm.get("hull") or {}).get("sha256") == (hull.get("asset") or {}).get("sha256")
        L.append("- 装配用的船壳就是这一个（指纹相同）。" if same else "- **装配用的船壳和这个船壳不是同一个（指纹不同）。**")
    for i, r in enumerate(reads):
        d, frames = r.get("drawing") or {}, (r.get("frames") or {}).get("ranges") or []
        L.append(f"- 读过的布置图{f'（第 {i + 1} 份）' if i else ''}：`{cell(d.get('file'))}`，指纹 `{short(d.get('sha256'))}`；"
                 f"{per_m(r.get('units_per_m'))}（{SCALE.get(r.get('scale_basis'), cell(r.get('scale_basis')))}）；肋位 {len(frames)} 段。")
    for d in (route or {}).get("drawings") or []:
        L.append(f"- 图种：`{cell(d.get('file'))}`——{cell(d.get('kind_name'))}。")
    if asm:
        totals = (asm.get("summary") or {}).get("totals") or {}
        L.append("- 构件的来源：" + "，".join(f"{SOURCE.get(k, k)} {v}" for k, v in totals.items()) + "。")
    if run:
        L.append(f"- 原证据链：整套图纸的指纹 `{short(run.get('input_bundle_sha256'))}`，审批指纹 `{short(run.get('review_binding_sha256'))}`，Skill 版本 {cell(run.get('skill_version'))}。")
    L.append("")

    L += ["## 哪里弱", ""]
    if g:
        for cls in ("display", "scientific", "structure"):
            if cls not in failed:
                continue
            if failed[cls] is None:
                L.append(f"- **{G.CLASS_NAME[cls]}**：{NOT_EVALUATED}。")
                continue
            if not failed[cls]:
                L.append(f"- **{G.CLASS_NAME[cls]}**：门禁项全过。")
                continue
            L.append(f"- **{G.CLASS_NAME[cls]}**：{len(failed[cls])} 项没过——")
            L += [f"  - {G.ITEM_NAME.get(x['name'], x['name'])}（`{x['name']}`）：实测 {G.shown(x.get('actual'), base=cell)}；门槛 {limit_of(x)}。"
                  for x in failed[cls]]
        rep = {k: v for k, v in ((g or {}).get("report") or {}).items() if k != "table_interpretation"}     # 候选解释的核验在“依据是什么”里单说
        if rep:
            L.append("- 只报不卡的数字：" + "；".join(f"{REPORT.get(k, k)} {G.shown(v, base=cell)}" for k, v in rep.items()) + "。")
    else:
        L.append("- 没有定级结果：这一节只列各条回执里的弱项和假设。")
    if hull:
        L += listed("船壳的弱项", hull.get("weak") or [], "船壳回执 `receipt.json` 的 `weak`")
        L += listed("船壳的假设", hull.get("assumptions") or [], "船壳回执 `receipt.json` 的 `assumptions`")
    for i, r in enumerate(reads):
        L += listed(f"读布置图{f'（第 {i + 1} 份）' if i else ''}的弱项", r.get("weak") or [], "读图回执 `receipt.json` 的 `weak`")
    if asm:
        L += listed("装配的弱项", asm.get("weak") or [], "装配回执 `receipt.json` 的 `weak`")
        L += listed("装配的假设", asm.get("assumptions") or [], "装配回执 `receipt.json` 的 `assumptions`")
        L += listed("说不清拦谁的安装文字", asm.get("unresolved_notes") or [], "装配回执 `receipt.json` 的 `unresolved_notes`",
                    text=lambda x: f"“{x.get('clause')}”（{x.get('kind_name')}）说不到具体构件" if isinstance(x, dict) else x)
    if route:
        # 分流是初筛。先按原图指纹看这份分流回执和这份船壳对不对得上：对不上就不拿它当这份船壳的恢复依据，只把分流事项原样列出（T40 续）；
        # 对上了、它认不出这张图而船壳回执记录的这一路还是跑了的时候，原分流回执原样留着，另外写明船壳回执的结果（T40）
        screened = screened_out(route, hull)
        if screened is None and hull:
            hit = same_drawing_rows(route, hull)
            why = ("船壳回执里没有记原图指纹" if hit is None else "分流回执里没有原图指纹和它相同的行（不按文件名认）" if not hit
                   else "原图指纹相同的那几行图种互相矛盾")
            L.append(f"- **分流记录未能与此船壳原图指纹关联，不作为其恢复依据**：{why}。下面的分流事项原样保留，不用来解释这份船壳是怎么来的。")
        L += listed("初筛受阻时分流报的事（原分流回执，原样保留）" if screened else "分流时报的事",
                    [route_item(x) for x in (route.get("weak") or []) + (route.get("cannot") or [])], "分流回执 `routing.json` 的 `weak` 和 `cannot`")
        if screened:
            L.append(after_screening(hull, g))
    L.append("")

    L += ["## 哪里要人看", "", "下面这些工具核不了，要人看图、判断；判断的结果写回布置表或请求包，再重跑。做法见 `references/review-guide.md`。", ""]
    comps = ((inv or {}).get("assembly") or {}).get("components") or []
    if comps:
        assumed = [c for c in comps if c.get("status") == "assumed"]
        partial = [c for c in comps if c.get("assumed_fields") and c.get("status") != "assumed"]
        withheld = [c for c in comps if c.get("withheld_by")]
        L.append(f"- 构件 {len(comps)} 个里：**整条是假设的 {len(assumed)} 个**，带假设项的 {len(partial)} 个，被拦住没装的 {len(withheld)} 个。")
        L += [f"  - 整条是假设：`{c['id']}`——{cell(c.get('assumed'))}" for c in assumed[:LIMIT]]
        L += [f"  - `{c['id']}`：{'、'.join(f'`{f}`' for f in c['assumed_fields'])} 是假设（{next(iter(c['assumed_fields'].values()))}）" for c in partial[:LIMIT]]
        if len(assumed) + len(partial) > LIMIT:
            L.append(f"  - ……其余见 `assumptions.json`。")
        L += [f"  - 被拦住没装：`{c['id']}`（{'；'.join(c['withheld_by'])}）" for c in withheld[:LIMIT]]
    elif asm:
        L.append("- 装配回执里记着每个构件的来源；带假设项的构件和说不清拦谁的说明见 `assembly-report.json`。")
    if hull:
        L.append("- 船壳：和图上印的、画的证据对得上，不等于和真船一致；站点之间的形状偏差多半看不出来，首尾两端尤其要看假设条。")
        if hull.get("table_interpretation") is not None:
            L.append("- **型值表各列的含义**：不是表头文字认出来的，是调用方（智能体）的候选解释。几何上和图纸对得上，不等于表头就是这个意思——"
                     "请人看图确认（候选解释全文在船壳回执的 `table_interpretation`）。")
    L += ["- **“这条线就是那道构件”、位置定得对不对**：工具核的是句柄在不在、原文对不对、图元落点对不对，核不了选得对不对。",
          "- **板厚**：图上标注的数和布置表里写的板厚一致不一致，工具不比；核过的人在布置表里把 `thickness` 从 `assumed_fields` 里去掉、写上标注的句柄。",
          "- **认不出图种的图**：先由人看图认定是什么，再决定走哪条路。",
          "- **带审核记录的路径**：审批是谁、什么时候批的，由人写在请求包里；封存以前要人确认；智能体不替人填，不自行封存。"]
    if run and run.get("review_binding_sha256"):
        L.append("- 原证据链这份成果记着一个审批指纹；它是不是有权批的人批的，程序核不了。")
    L.append("")

    L += ["## 不能用来做什么", "",
          "- 不能用于正式的结构计算、事故的力学定量、实船的物理计算，不能当作工程批准的模型。",
          "- 不能把成果说成比定到的更高的那一级：" + (f"定到的是 {g['level_name']}。" if g else "没有定级结果，哪一级都不能说。"),
          "- 科学几何的数字（如果有）是流程自己量自己的，不是独立验收，也不是对真值的误差。",
          "- 带假设项的构件、假设出来的板厚和位置，不能说成“来自图纸”或“已核实”。", ""]
    return "\n".join(L), n


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, required=True, help="输出目录（必须是新目录）")
    p.add_argument("--route", type=Path, help="判图种、分流的运行目录（里面有 routing.json）")
    p.add_argument("--hull", type=Path, help="型线图路径的运行目录（里面有 receipt.json）")
    p.add_argument("--read", type=Path, action="append", default=[], help="读布置图的运行目录（里面有 receipt.json），可以给多个")
    p.add_argument("--assembly", type=Path, help="布置表路径的运行目录（里面有 receipt.json）")
    p.add_argument("--grade", type=Path, help="定级目录（里面有 grading.json、assumptions.json）")
    p.add_argument("--run", type=Path, help="原证据链分步运行的输出目录（里面有 result.json）")
    a = p.parse_args(argv)
    if not any(getattr(a, k) for k in DIRS):
        p.error("至少给一份成果的目录（--route、--hull、--read、--assembly、--grade、--run）")
    out = a.out.resolve()
    if out.exists():
        p.error("输出目录必须是新的")
    try:
        text, note = build(a)
    except Problem as exc:
        print(json.dumps(dict(output=None, status="blocked", exit=4, reason=str(exc)), ensure_ascii=False))
        return 4
    out.mkdir(parents=True)
    (out / "交付说明.md").write_text(text, encoding="utf-8")
    basis = dict(schema="ship-reconstruction-delivery-note-basis/1", files=note.basis,
                 identity=dict(checked=bool(note.identity), files=note.identity),
                 research_only=True, engineering_approved=False, formal_calculation_authorized=False)
    (out / "说明依据.json").write_text(json.dumps(basis, ensure_ascii=False, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    (out / "SHA256SUMS").write_text("".join(f"{sha256(f)}  {f.name}\n" for f in sorted(out.iterdir())), encoding="utf-8")
    print(json.dumps(dict(output="交付说明.md", status="complete", exit=0, files=len(note.basis)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
