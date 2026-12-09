#!/usr/bin/env python3
"""读布置图（研究级）：从总布置图、基本结构图这一类自然图纸上读出肋位表、各视图的坐标架、高度线、横向边界线、舱室名，
每项带着它来自哪些图元（句柄），写成一张候选布置表（可以直接交给 scripts/arrangement.py，或并进已有的布置表）。
程序里不带船名、句柄、坐标或肋距常数；只认图面上的规律（见 arrangelib/extract.py）。

用法：
  python scripts/arrangement_read.py <图纸.dxf> --out <新目录> [--name 图名] [--hull 船壳.glb] [--plan 布置表.json] [--bulkhead-thickness 米]

  --hull              船壳（型线图路径出的 hull.glb）：给了才读横向边界线和舱室范围，也拿俯视图对船壳的长宽核比例
  --plan              已有的布置表：把读出来的东西并进去，另出 merged.json
  --bulkhead-thickness 横向边界线当作横舱壁时的板厚（米）。不给就不出横舱壁，只列横向边界线

输出（都在 --out 目录里）：
  candidates.json   读出来的全部候选：肋位表、各视图的坐标架（图纸坐标、比例、轴线、刻度、分段）、高度线、横向边界线、舱室名，
                    各项的句柄；比例的依据；weak（拿不准的地方）
  plan.json         候选布置表（schema = arrangement/1）：肋位表、视图（views，给 arrangement.py 核图元位置用）、构件
                    （横舱壁、舱室；没有能出的构件时 components 是空的）
  merged.json       给了 --plan 时：已有布置表 + 读出来的东西（构件 id 前面加图名）
  receipt.json      状态、输入指纹、各项数字、weak

退出码：0 读到了肋位表、没有拿不准的地方；10 部分（有 weak，或者没读到肋位表）；4 阻塞（文件读不了、布置表不合法）；1 失败（异常）。
研究用途：读出来的都是候选，要人看过布置表再往下走；所有输出的 formal_calculation_authorized 都是 false。
"""
import argparse
import json
import sys
import traceback
from pathlib import Path

from ezdxf import DXFError

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from arrangement import CLASSES, EXIT, check_plan, check_views, dump, version                      # noqa: E402
from arrangelib.extract import read                                                             # noqa: E402
from arrangelib.hullq import Hull                                                               # noqa: E402
from core.drawing_parser import fingerprint                                                     # noqa: E402

SCHEMA = "arrangement-candidates/1"
VIEW_KEYS = ("drawing", "origin", "units_per_m", "axes", "flip", "source")


def components_from(out, thickness=None):
    """候选 → 布置表里的构件。只取一个侧视图（舱室名最多的那个；一张图常有两份），免得同一个构件出两遍：
    从基线往上够长的横向边界线 → 横舱壁（给了板厚才出）；舱室名归出来的格子 → 舱室（毛范围）。"""
    C = out["candidates"]
    views = sorted({n["view"] for n in C["names"]} | {w["view"] for w in C["transverses"] if "z_m" in w},
                   key=lambda v: (-sum(1 for n in C["names"] if n["view"] == v), v))
    if not views or out.get("hull") is None:
        return []
    view, tag, height, comps = views[0], out["drawing"], out["hull"]["height_m"], []
    for k, w in enumerate(sorted((w for w in C["transverses"] if w["view"] == view), key=lambda w: w["x_m"]), 1):
        if thickness is None:
            break
        z0, z1 = w["z_m"]
        comps.append(dict(id=f"BH{k:02d}", label="侧视图里从基线往上够长的横向边界线" + (f"（{w['frame']} 号肋位）" if w["frame"] is not None else ""),
                          **{"class": "bulkhead"}, geometry=dict(x=w["x_m"], thickness=thickness, z=[max(z0, 0.0), None if z1 >= 0.7 * height else z1]),
                          assumed_fields={"thickness": "图上没有读出这道横向边界线的板厚，按 --bulkhead-thickness 给的值"},
                          source=dict(drawing=tag, handles=list(w["handles"]), view=view)))
    for k, n in enumerate((n for n in C["names"] if n["view"] == view and "x_range" in n and n.get("z_range") and n["z_range"][1] is not None), 1):
        lo, hi = n.get("z_from", ["line", "line"])
        fields = {"extent": "毛范围：左右取相邻的横向边界线，上下取横贯这个格子的高度线"}
        miss = [b for b, f in (("下界", lo), ("上界", hi)) if f != "line"]
        if miss:
            fields["z"] = "格子的{}处图上没有横贯它的高度线，取船壳的{}".format("、".join(miss), "、".join("底部" if b == "下界" else "顶部" for b in miss))
        comps.append(dict(id=f"CMP{k:02d}", label=n["text"], **{"class": "compartment"}, geometry=dict(x=n["x_range"], z=n["z_range"]), assumed_fields=fields,
                          source=dict(drawing=tag, handles=n.get("text_handles", [n["handle"]]) + [h for g in n["handles"] for h in g], view=view)))
    return comps


def merge(base, plan, tag):
    """把读出来的东西并进已有布置表：肋位表只在原来没有时才加；视图重名的加序号（构件里引用的视图名跟着改）；
    构件加在后面，id 前面加图名。返回 (合并后的布置表, 改名的视图 {原名: 新名})。"""
    m = json.loads(json.dumps(base))
    if m.get("frames") is None and plan.get("frames"):
        m["frames"] = plan["frames"]
    views, renamed = m.setdefault("views", {}), {}
    for name, v in (plan.get("views") or {}).items():
        new, k = name, 2
        while new in views:
            new, k = f"{name}{k}", k + 1
        views[new], renamed[name] = v, new
    for c in plan.get("components") or []:
        c = json.loads(json.dumps(c))
        c["id"] = f"{tag}_{c['id']}"
        if c["source"].get("view") in renamed:
            c["source"]["view"] = renamed[c["source"]["view"]]
        m["components"].append(c)
    return m, renamed


def run(drawing, name, out_dir, hull_path, plan_path, thickness):
    """主流程。返回 (状态, 回执字典)。"""
    rec = dict(schema=SCHEMA, skill_version=version(), engineering_approved=False, formal_calculation_authorized=False,
               drawing=dict(name=name, file=drawing.name, sha256=fingerprint(drawing)))
    hull = None
    if hull_path is not None:
        try:
            hull = Hull(hull_path)
        except Exception as exc:
            raise ValueError(f"船壳读不了：{exc}") from None
        rec["hull"] = dict(file=hull_path.name, sha256=fingerprint(hull_path))
    out = read(drawing, name, hull)
    comps = components_from(out, thickness)
    views = {k: {f: v[f] for f in VIEW_KEYS} for k, v in out["views"].items() if v["axes"]}
    plan = dict(schema="arrangement/1", frames=out["frames"], views=views, components=comps)
    if comps:
        check_plan(plan)                                             # 自己出的布置表要过得了装配工具的检查
        check_views(plan, check_plan(plan))
    merged = None
    if plan_path is not None:
        try:
            base = json.loads(plan_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"已有布置表不是合法的 JSON：{exc}") from None
        check_plan(base)
        check_views(base, check_plan(base))
        merged, renamed = merge(base, plan, name)
        check_plan(merged)
        check_views(merged, check_plan(merged))
        rec["merged"] = dict(file="merged.json", base=plan_path.name, base_sha256=fingerprint(plan_path), added_components=len(comps), renamed_views=renamed)
    weak = list(out["weak"])
    if not out["frames"]:
        weak.insert(0, "frames_not_read: 没有读到肋位表（没有肋位刻度，或者算不出比例）")
    rec.update(units_per_m=out["units_per_m"], scale_basis=out["scale_basis"], hull_check=out["hull_check"], frames=out["frames"], views=out["views"],
               counts=dict(rulers=len(out["rulers"]), levels=len(out["candidates"]["levels"]), transverses=len(out["candidates"]["transverses"]),
                           names=len(out["candidates"]["names"]), components=len(comps), unmirrored_texts=out.get("unmirrored_texts", 0)),
               components_by_class={c: sum(1 for x in comps if x["class"] == c) for c in CLASSES if any(x["class"] == c for x in comps)}, weak=weak)
    out_dir.mkdir(parents=True, exist_ok=True)
    dump(out, out_dir / "candidates.json")
    dump(plan, out_dir / "plan.json")
    if merged is not None:
        dump(merged, out_dir / "merged.json")
    return ("partial" if weak else "complete"), rec


def main():
    p = argparse.ArgumentParser(description="读布置图（研究级）：肋位表、视图坐标架、高度线、横向边界线、舱室名，都带句柄")
    p.add_argument("drawing", type=Path, help="布置图（DXF）")
    p.add_argument("--out", type=Path, required=True, help="输出目录（必须是新目录）")
    p.add_argument("--name", default="drawing", help="图名（布置表里引用图纸用的名字）")
    p.add_argument("--hull", type=Path, help="船壳 GLB（型线图路径出的 hull.glb）")
    p.add_argument("--plan", type=Path, help="已有的布置表（JSON，schema = arrangement/1）：把读出来的东西并进去")
    p.add_argument("--bulkhead-thickness", type=float, help="横向边界线当作横舱壁时的板厚（米）")
    a = p.parse_args()
    try:
        drawing, out = a.drawing.resolve(strict=True), a.out.resolve()
        if drawing.suffix.lower() != ".dxf":
            raise ValueError("图纸必须是 DXF 文件（DWG 先转成 DXF）")
        if out.exists():
            raise ValueError("输出目录必须是新的")
        if not a.name.replace("_", "").isalnum():
            raise ValueError("--name 用字母、数字、下划线")
        hull = a.hull.resolve(strict=True) if a.hull else None
        plan = a.plan.resolve(strict=True) if a.plan else None
        if a.bulkhead_thickness is not None and not 0.0 < a.bulkhead_thickness < 0.2:
            raise ValueError("--bulkhead-thickness 要写在 0 到 0.2 米之间")
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    rec = dict(schema=SCHEMA, skill_version=version(), engineering_approved=False, formal_calculation_authorized=False)
    try:
        status, rec = run(drawing, a.name, out, hull, plan, a.bulkhead_thickness)
    except Exception as exc:
        status = "blocked" if isinstance(exc, (ValueError, OSError, DXFError)) else "failed"    # 文件读不了、图读不进来是阻塞；其余是程序失败
        rec.update(status=status, error=dict(type=type(exc).__name__, message=str(exc), traceback=traceback.format_exc()))
        out.mkdir(parents=True, exist_ok=True)
        (out / "error.log").write_text(rec["error"]["traceback"], encoding="utf-8")
    rec["status"] = status
    out.mkdir(parents=True, exist_ok=True)
    dump(rec, out / "receipt.json")
    print(json.dumps(dict(output=str(out / "receipt.json"), status=status, exit=EXIT[status],
                          **({k: rec[k] for k in ("error", "weak", "counts", "units_per_m") if k in rec})), ensure_ascii=False, default=str))
    return EXIT[status]


if __name__ == "__main__":
    raise SystemExit(main())
