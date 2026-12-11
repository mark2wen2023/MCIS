#!/usr/bin/env python3
"""布置表 → 装配（研究级）：拿一个封闭的船壳（型线图路径出的 hull.glb）和一张布置表，把表里的构件搭成网格装到船壳上，
逐个构件记清来源，出装配 GLB、构件索引和报告。程序里不带船名、图元句柄、坐标或肋距常数——这些都在布置表里。

用法：
  python scripts/arrangement.py <hull.glb> --plan <布置表.json> --out <新目录> [--drawing 图名=文件.dxf …]
                         [--geometry-tolerance 米] [--geometry-overlap 成]

布置表（JSON，长度都是米，schema = "arrangement/1"）：
  frames        肋位表（可选）：{"ranges": [[起始肋位, 终止肋位, 肋距], …]（首尾相接）, "x0": 起始肋位的 x（缺省 0）, "source": …}
  components    构件，每个有 id、class、geometry、source：
                  deck        甲板板（随船壳顶面，外边贴甲板边缘线）：geometry {x: [起, 止], thickness, openings?, inset?}
                  plate       平板（平台、内底板）：geometry {x: [起, 止], z: 高度, thickness, openings?, inset?}
                  bulkhead    横舱壁：geometry {x 或 frame: 位置, thickness, z?: [起, 止], y?: [起, 止]}
                              纵舱壁：geometry {axis: "y", y: 位置, x: [起, 止], thickness, z?: [起, 止]}；范围的两头都可以是 null（这一头到船壳）
                  frame       贴着船壳的加强筋（肋骨、纵骨、舷侧纵桁）：geometry {axis?: "x"（缺省）| "y" | "z", 位置（x 或 frame / y / z）,
                              breadth: 面板宽, thickness, 范围：axis 为 x 时 y?、z?；为 y 时 x、z?；为 z 时 x、y?}
                  coaming     舱口围板：geometry {outline: [x 起, x 止, y 起, y 止, 圆角], z: [底, 顶], thickness}，底可以写 "deck"（随船壳顶面）
                  prism       上层建筑、甲板室：geometry {outline_xy: [[x, y], …] 或 hull_sides: {x: [起, 止], inset}, z: [底, 顶], follow?}，
                              底可以写 "deck"（或 follow 为 true）：底边随船壳顶面起伏
                  box         盒：geometry {center: [x, y, z], size: [长, 宽, 高]}
                  cylinder    圆柱：geometry {a: [x, y, z], b: [x, y, z], radius}
                  compartment 舱室（只算体积，不出网格）：geometry {x: [起, 止], z: [起, 止], y?: [起, 止]}
                位置写 x 的地方都可以写成 {"frame": 肋位}（按肋位表换算）。
                source = {"drawing": 图名, "handles": [句柄…], "text"?: 原文, "view"?: 视图名, "views"?: {视图名: [句柄…]},
                          "more"?: [{drawing, handles, text?}], "text_only"?: [句柄…]} 是来自图纸；{"assumed": 理由} 是假设；
                另可写 assumed_fields = {字段: 理由}（只有这几项是假设）
                source 里写了 view（布置表 views 里的视图名）的构件，打开图纸以后会互核：它引用的图元按视图的坐标架换算到船体坐标，
                量落不落在搭出来的构件上（线、尺寸标注只看落在构件范围里的那一截，要有几成在容差以内；文字只要求离构件不远）。
                一个构件在几张视图里都有证据时，用 source.views 把句柄分给各自的视图（这些句柄也要写在 handles 里），
                没分的归 source.view；每一份都对上了才算对上。
                同一个构件在别的图上也有证据时写 source.more（各张图分开核，哪张图上出了问题，整体就是那个状态）；
                视图可以在这些图里的任何一张上。只核文字、不量位置的句柄（引线标注）写进 text_only
  views         视图（可选）：{视图名: {drawing, origin: [x, y], units_per_m, axes: "xz"（侧视图）| "xy"（俯视图）| "yz"（横剖面），
                flip?, frame? 或 x?（横剖面的位置）, source?}}。读图工具（scripts/arrangement_read.py）给的，或人工读定的
                openings 是矩形开口的列表 [[x 起, x 止], [y 起, y 止]]
  notes         安装说明（可选）：{"text": …} 或 {"source": {drawing, handles}}，可带 targets: [构件 id]
--drawing 把布置表引用的图纸打开（图名=DXF 文件）：核句柄在不在、原文对不对，并把图上否定、待定、拆除、备选的安装句子找出来；
              写了 source.view 的构件还做互核（--geometry-tolerance 线、尺寸标注离构件多远算落在上面，缺省 0.15 米；
              --geometry-overlap 一条线落在构件范围里的那一截要有几成在容差以内，缺省 0.6）。

输出（都在 --out 目录里）：
  assembly.glb          船壳 + 装上的构件（glTF，Y 向上；节点名是 hull 和“类别__id”；asset.extras 里有坐标契约、
                        formal_calculation_authorized=false；每个构件的节点和网格的 extras 里记着它的来源状态）
  assembly-index.json   逐个构件：类别、位置尺寸、来源（图纸句柄核对的结果，或假设的理由）、网格核对、互核的结果、被哪条说明拦住
  assembly-report.json  每类构件多少来自图纸、多少部分假设、多少假设、多少没核上、多少被拦、多少没搭出来；说明的归类；
                        图上扫到的否定安装文字；说不到具体构件的说明；问题清单
  receipt.json          状态、输入指纹、肋位表来源、装配文件摘要和读回核对、各项结论

否定、待定、拆除、备选的安装文字说到的构件不装（拦住，在索引和报告里写明是哪一句拦的）；说不到具体构件的这类文字列出来，状态记“部分”。
退出码：0 完成；10 部分（有假设的构件、没核上的构件、没搭出来的构件、被拦的构件、互核不过的构件，或有说不清说到谁的说明）；
        4 阻塞（船壳或布置表读不了、布置表不合法）；1 失败（异常）。
研究用途：所有输出的 engineering_approved、formal_calculation_authorized 都是 false；构件之间不做布尔合并。
"""
import argparse
import json
import struct
import sys
import traceback
from pathlib import Path

import numpy as np
import trimesh

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from arrangelib import build as B, crosscheck                                                # noqa: E402
from arrangelib.evidence import Drawings, notes_of, provenance, scan, scan_drawings           # noqa: E402
from arrangelib.hullq import Hull                                                           # noqa: E402
from coordinate_contract import convert, contract                                           # noqa: E402
from core.drawing_parser import fingerprint                                                 # noqa: E402
from geometry import quality                                                                # noqa: E402

EXIT = {"complete": 0, "partial": 10, "blocked": 4, "failed": 1}
CLASSES = ("deck", "plate", "bulkhead", "frame", "coaming", "prism", "box", "cylinder", "compartment")
BUCKET = {"traced": "traced", "partial": "partial", "assumed": "assumed"}                   # 其余（没核上、找不到、对不上）都算 unverified


def version():
    root = Path(__file__).resolve().parents[1]
    return (root / "VERSION").read_text().strip() if (root / "VERSION").is_file() else None


def dump(obj, path):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")


def glb_json(path):
    b = Path(path).read_bytes()
    if len(b) < 20 or struct.unpack_from("<4sII", b) != (b"glTF", 2, len(b)):
        raise ValueError("GLB 头部无效")
    n, typ = struct.unpack_from("<I4s", b, 12)
    if typ != b"JSON" or n > len(b) - 20:
        raise ValueError("GLB 描述截断")
    return json.loads(b[20:20 + n])


def frame_x(frames, frame):
    """肋位 → x（米）。x0 是头一段起始肋位的 x（缺省 0）；各段肋距沿肋位累加，两头以外按最靠边那一段的肋距往外推。"""
    ranges = sorted(frames["ranges"])
    f, x = float(frame), float(frames.get("x0", 0.0))
    if not ranges:
        return x
    if f < ranges[0][0]:
        return x - ranges[0][2] * (ranges[0][0] - f)
    for a, b, s in ranges:
        x += s * (min(f, b) - a)                                    # f 在这一段里走过的肋位数（不在就是 0）
        if f <= b:
            break
    return x + (ranges[-1][2] * (f - ranges[-1][1]) if f > ranges[-1][1] else 0.0)


def _pos(v, frames, what):
    """一个位置：米（数），或 {"frame": 肋位}（按肋位表换算成米）。"""
    if isinstance(v, dict) and set(v) == {"frame"}:
        return frame_x(frames, v["frame"])
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    raise ValueError(f"{what} 要写米（数）或 {{\"frame\": 肋位}}")


def _vec(v, frames, what, n):
    if not isinstance(v, list) or len(v) != n:
        raise ValueError(f"{what} 要写成 {n} 个数的列表")
    return [_pos(t, frames, what) for t in v]


def _num(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{what} 要写一个数")
    return float(v)


def _positive(v, what):
    t = _num(v, what)
    if not t > 0:
        raise ValueError(f"{what} 要大于零")
    return t


def _span(g, key, frames, what, open_ended=False):
    """geometry 里的一个范围 [起, 止]；open_ended 时两头都可以是 null（这一头到船壳）。"""
    if g.get(key) is None:
        return None
    return _pair(g[key], frames, f"{what} 的 {key}", f"{what} 的 {key}") if open_ended else _vec(g[key], frames, f"{what} 的 {key}", 2)


def _pair(v, frames, what, what2):
    """[起, 止]：两头都可以是 null（这一头不设限）。"""
    if not isinstance(v, list) or len(v) != 2:
        raise ValueError(f"{what} 要写 [起, 止]")
    return [None if t is None else _pos(t, frames, what2) for t in v]


def _zpair(z, frames, what):
    """[起, 止]：舱壁的止可以是 null（到甲板）。"""
    if not isinstance(z, list) or len(z) != 2:
        raise ValueError(f"{what} 的 z 要写 [起, 止]")
    return [_pos(z[0], frames, f"{what} 的 z"), None if z[1] is None else _pos(z[1], frames, f"{what} 的 z")]


def hull_sides_ring(hull, spec, frames, what):
    """两舷跟着船侧走的甲板室的外轮廓：x 从起到止，两舷贴甲板边缘线（内缩 inset），前后是直线。"""
    if not isinstance(spec, dict):
        raise ValueError(f"{what} 的 hull_sides 要写成 {{\"x\": [起, 止], \"inset\": 内缩}}")
    x0, x1 = _vec(spec.get("x"), frames, f"{what} 的 hull_sides.x", 2)
    inset = 0.05 if spec.get("inset") is None else _num(spec.get("inset"), f"{what} 的 hull_sides.inset")
    xs = np.unique(np.concatenate([np.arange(x0, x1, 0.4), [x1]]))
    ye = hull.deck_edge(xs)[0] - inset
    if not (np.isfinite(ye).all() and (ye > 0.0).all()):
        raise ValueError(f"{what} 的 hull_sides 范围伸到船壳顶面以外")
    return [(x, y) for x, y in zip(xs, ye)] + [(x, -y) for x, y in zip(xs[::-1], ye[::-1])]


def build_component(c, hull, frames):
    """按类别搭一个构件。返回 (网格 或 None, 说明)；舱室返回 (("volume", 体积), 说明)。位置写得不合规矩抛 ValueError。"""
    cid, cls, g = c["id"], c["class"], c.get("geometry")
    w = f"构件 {cid} 的 geometry"
    if cls in ("deck", "plate"):
        x0, x1 = _vec(g.get("x"), frames, f"{w}.x", 2)
        if cls == "plate" and g.get("z") is None:
            raise ValueError(f"{w}.z：平板要给高度 z")
        openings = []
        for o in g.get("openings") or []:
            if not isinstance(o, list) or len(o) != 2:
                raise ValueError(f"{w}.openings：每个开口写成 [[x 起, x 止], [y 起, y 止]]")
            openings.append([_vec(o[0], frames, f"{w}.openings 的 x", 2), _vec(o[1], frames, f"{w}.openings 的 y", 2)])
        return B.plate(hull, x0, x1, _positive(g.get("thickness"), f"{w}.thickness"), None if cls == "deck" else _pos(g["z"], frames, f"{w}.z"),
                       openings=openings, inset=0.01 if g.get("inset") is None else _num(g.get("inset"), f"{w}.inset"),
                       edge_slope=0.8 if g.get("edge_slope") is None else _num(g.get("edge_slope"), f"{w}.edge_slope"))
    if cls == "bulkhead":
        z = None if g.get("z") is None else _zpair(g["z"], frames, w)
        axis = g.get("axis", "x")
        if axis in ("x", 0):
            if g.get("x") is None and g.get("frame") is None:
                raise ValueError(f"{w}：横舱壁要给位置 x 或 frame")
            pos = _pos({"frame": g["frame"]} if g.get("x") is None else g["x"], frames, f"{w}.x")
            return B.bulkhead(hull, 0, pos, _positive(g.get("thickness"), f"{w}.thickness"), z, _span(g, "y", frames, w, True))
        if axis in ("y", 1):
            if g.get("y") is None or g.get("x") is None:
                raise ValueError(f"{w}：纵舱壁要给位置 y 和 x 范围")
            return B.bulkhead(hull, 1, _pos(g["y"], frames, f"{w}.y"), _positive(g.get("thickness"), f"{w}.thickness"), z, _span(g, "x", frames, w, True))
        raise ValueError(f"{w}.axis 只能是 x（横舱壁）或 y（纵舱壁）")
    if cls == "frame":
        axis = g.get("axis", "x")
        key, ukey, vkey = {"x": (0, "y", "z"), "y": (1, "x", "z"), "z": (2, "x", "y")}.get(axis, (None, None, None))
        if key is None:
            raise ValueError(f"{w}.axis 只能是 x、y 或 z")
        name = "x" if key == 0 else "y" if key == 1 else "z"
        if g.get(name) is None and not (key == 0 and g.get("frame") is not None):
            raise ValueError(f"{w}：加强筋要给位置 {name}" + ("（或 frame）" if key == 0 else ""))
        pos = _pos({"frame": g["frame"]} if g.get(name) is None else g[name], frames, f"{w}.{name}")
        return B.stiffener(hull, key, pos, _num(g.get("breadth"), f"{w}.breadth"), _positive(g.get("thickness"), f"{w}.thickness"),
                           None if g.get(ukey) is None else _pair(g[ukey], frames, f"{w} 的 {ukey}", f"{w} 的 {ukey}"),
                           None if g.get(vkey) is None else _pair(g[vkey], frames, f"{w} 的 {vkey}", f"{w} 的 {vkey}"))
    if cls == "coaming":
        o = g.get("outline")
        if not isinstance(o, list) or len(o) != 5:
            raise ValueError(f"{w}.outline 要写 [x 起, x 止, y 起, y 止, 圆角]")
        outline = [_pos(o[k], frames, f"{w}.outline") for k in range(4)] + [_num(o[4], f"{w}.outline 的圆角")]
        z = g.get("z")
        if not isinstance(z, list) or len(z) != 2:
            raise ValueError(f"{w}.z 要写 [底, 顶]")
        follow = z[0] == "deck"
        return B.coaming(outline, None if follow else _pos(z[0], frames, f"{w}.z"), _pos(z[1], frames, f"{w}.z"),
                         _positive(g.get("thickness"), f"{w}.thickness"), hull.top_z if follow else None)
    if cls == "prism":
        if g.get("outline_xy") is not None and g.get("hull_sides") is None:
            if not isinstance(g["outline_xy"], list):
                raise ValueError(f"{w}.outline_xy 要写成 [[x, y], …]")
            ring = [_vec(p, frames, f"{w}.outline_xy 的点", 2) for p in g["outline_xy"]]
        elif g.get("hull_sides") is not None and g.get("outline_xy") is None:
            ring = hull_sides_ring(hull, g["hull_sides"], frames, cid)
        else:
            raise ValueError(f"{w}：上层建筑要给 outline_xy（外轮廓的点）或 hull_sides（两舷跟着船侧走），只给一个")
        z = g.get("z")
        if not isinstance(z, list) or len(z) != 2:
            raise ValueError(f"{w}.z 要写 [底, 顶]")
        follow = z[0] == "deck" or g.get("follow") is True
        return B.prism(hull, ring, None if z[0] is None or z[0] == "deck" else _pos(z[0], frames, f"{w}.z"), _pos(z[1], frames, f"{w}.z"), follow)
    if cls == "box":
        return B.box_mesh(_vec(g.get("center"), frames, f"{w}.center", 3), _vec(g.get("size"), frames, f"{w}.size", 3))
    if cls == "cylinder":
        return B.cylinder(_vec(g.get("a"), frames, f"{w}.a", 3), _vec(g.get("b"), frames, f"{w}.b", 3), _num(g.get("radius"), f"{w}.radius"))
    x0, x1 = _vec(g.get("x"), frames, f"{w}.x", 2)
    z0, z1 = _vec(g.get("z"), frames, f"{w}.z", 2)
    vol, note = B.compartment_volume(hull, x0, x1, z0, z1, _span(g, "y", frames, w))
    return ("volume", vol), note


def check_mesh(m):
    q = quality(m)
    return dict(closed_verified=bool(q["closed_verified"]), watertight=bool(m.is_watertight), winding_consistent=bool(m.is_winding_consistent),
                pieces=int(m.body_count), volume_m3=round(float(m.volume), 4), vertices=int(len(m.vertices)), faces=int(len(m.faces)),
                self_intersection_pairs=q.get("self_intersection_pairs"), verification_error=q.get("verification_error"),
                bounds_m=[[round(float(v), 4) for v in lo] for lo in m.bounds])


def check_plan(plan):
    """布置表合不合规矩。不合规矩抛 ValueError（阻塞）。"""
    if not isinstance(plan, dict) or plan.get("schema") != "arrangement/1" or not isinstance(plan.get("components"), list):
        raise ValueError('布置表要是 JSON 对象，schema 写 "arrangement/1"，components 是列表')
    if not plan["components"]:
        raise ValueError("布置表里没有构件")
    if plan.get("notes") is not None and not isinstance(plan["notes"], list):
        raise ValueError("notes 要写成列表")
    frames = None
    if plan.get("frames") is not None:
        f = plan["frames"]
        if not isinstance(f, dict) or not isinstance(f.get("ranges"), list) or not f["ranges"]:
            raise ValueError('肋位表要写成 {"ranges": [[起始肋位, 终止肋位, 肋距 米], …], "x0"?: …, "source"?: …}')
        r = []
        for seg in f["ranges"]:
            if not isinstance(seg, list) or len(seg) != 3:
                raise ValueError("肋位表的每一段要写 [起始肋位, 终止肋位, 肋距]")
            r.append((_num(seg[0], "肋位"), _num(seg[1], "肋位"), _num(seg[2], "肋距")))
        if not all(b > a and s > 0 for a, b, s in r):
            raise ValueError("肋位表的每一段终止肋位要大于起始肋位，肋距要大于零")
        r.sort()
        frames = dict(ranges=[list(t) for t in r], x0=0.0 if f.get("x0") is None else _num(f.get("x0"), "frames.x0"))
        if any(abs(b - a2) > 1e-9 for (_, b, _), (a2, _, _) in zip(r, r[1:])):
            raise ValueError("肋位表的各段要首尾相接")
    seen = set()
    for c in plan["components"]:
        cid = c.get("id") if isinstance(c, dict) else None
        if not isinstance(cid, str) or not cid.strip() or cid == "hull" or "__" in cid or cid in seen:
            raise ValueError(f"构件 id 不合法或重复：{cid!r}（要是非空的字符串，互不重复，不用 hull，不含连续两个下划线）")
        seen.add(cid)
        if c.get("class") not in CLASSES:
            raise ValueError(f"构件 {cid}：不认识的构件类别 {c.get('class')!r}")
        if not isinstance(c.get("geometry"), dict):
            raise ValueError(f"构件 {cid}：geometry 要写成对象")
        if frames is None and "frame" in json.dumps(c["geometry"]):
            raise ValueError(f"构件 {cid}：按肋位定位，但布置表里没有肋位表 frames")
    return frames


def check_views(plan, frames):
    """布置表的 views（可选）合不合规矩：{视图名: {drawing, origin: [x, y], units_per_m, axes: "xz" | "xy" | "yz", flip?, frame? 或 x?, source?}}。
    写了 source.view 的构件必须指向一个视图，而且视图所在的图要和它 source.drawing 是同一张。
    返回整理好的 {视图名: {…}}（横剖面的位置已按肋位表算成 x）。不合规矩抛 ValueError（阻塞）。"""
    views = plan.get("views")
    if views is None:
        views = {}
    if not isinstance(views, dict):
        raise ValueError("views 要写成 {视图名: 视图}")
    out = {}
    for name, v in views.items():
        if not isinstance(name, str) or not name.strip() or "__" in name:
            raise ValueError(f"视图名不合法：{name!r}（非空的字符串，不含连续两个下划线）")
        if not isinstance(v, dict) or not isinstance(v.get("drawing"), str) or not v["drawing"].strip():
            raise ValueError(f"视图 {name}：要写 drawing（图名）")
        if not isinstance(v.get("origin"), list) or len(v["origin"]) != 2:
            raise ValueError(f"视图 {name}：origin 要写 [x, y]（视图原点的图纸坐标：侧视图是基线上 0 号肋位，俯视图是中线上 0 号肋位，横剖面是中线和基线的交点）")
        S = _num(v.get("units_per_m"), f"视图 {name} 的 units_per_m")
        if not S > 0:
            raise ValueError(f"视图 {name}：units_per_m（每米多少图纸单位）要大于零")
        axes = v.get("axes")
        if axes not in crosscheck.AXES:
            raise ValueError(f"视图 {name}：axes 只能是 xz（侧视图）、xy（俯视图）、yz（横剖面）")
        if not isinstance(v.get("flip", False), bool):
            raise ValueError(f"视图 {name}：flip 要写 true 或 false（图上肋位号是不是随 x 减小）")
        x = None
        if axes == "yz":
            if v.get("x") is not None:
                x = _num(v.get("x"), f"视图 {name} 的 x")
            elif v.get("frame") is not None:
                if frames is None:
                    raise ValueError(f"视图 {name}：横剖面按肋位给位置，但布置表里没有肋位表 frames")
                x = frame_x(frames, _num(v.get("frame"), f"视图 {name} 的 frame"))
            else:
                raise ValueError(f"视图 {name}：横剖面要给位置 frame（肋位）或 x（米）")
        out[name] = dict(drawing=v["drawing"], origin=[_num(t, f"视图 {name} 的 origin") for t in v["origin"]], units_per_m=S, axes=axes,
                         flip=v.get("flip", False), x=x, source=v.get("source") or {"assumed": "视图的坐标架没写来源"})
    for c in plan["components"]:
        src = c.get("source")
        if not isinstance(src, dict) or (src.get("view") is None and not src.get("views")):
            continue
        extra = src.get("views") or {}
        if not isinstance(extra, dict):
            raise ValueError(f"构件 {c['id']}：source.views 要写成 {{视图名: [句柄…]}}")
        own = {src.get("drawing"): src.get("handles")} | {m.get("drawing"): m.get("handles") for m in (src.get("more") or []) if isinstance(m, dict)}
        for name in ([src["view"]] if src.get("view") is not None else []) + list(extra):
            if name in out and out[name]["drawing"] not in own:
                raise ValueError(f"构件 {c['id']}：source.view 指的视图在图 {out[name]['drawing']!r} 上，这张图不是它的来源（source.drawing、source.more 里都没有）")
            if name not in out:
                raise ValueError(f"构件 {c['id']}：source.view 指的视图 {name!r} 不在布置表的 views 里")
        for name, hs in extra.items():
            if not isinstance(hs, list) or not hs or not all(isinstance(h, str) and h in (own.get(out[name]["drawing"] if name in out else None) or []) for h in hs):
                raise ValueError(f"构件 {c['id']}：source.views 里 {name!r} 的句柄要写成那张图的 handles 里有过的句柄的列表")
    return out


def _shape(mesh, g, view, frames, hull):
    """构件在某个视图平面上的形状：有网格的投过去，舱室按范围。"""
    if mesh is not None:
        return crosscheck.projected(mesh, view["axes"])
    x0, x1 = sorted(_vec(g["x"], frames, "x", 2))
    a0, a1 = sorted(_vec(g["z"], frames, "z", 2)) if view["axes"] != "xy" else sorted(
        _span(g, "y", frames, "舱室", True) or [float(hull.lo[1]), float(hull.hi[1])])
    return crosscheck.rectangle(x0, x1, a0, a1)


def geometry_checks(plan, rows, meshes, views, drawings, frames, hull, tol, overlap):
    """给写了 source.view（或 source.views）的构件做互核，结果记在 row["geometry_check"] 里。返回 (做了互核的个数, 不过的个数)。"""
    done, bad = 0, 0
    for c, row in zip(plan["components"], rows):
        src = c.get("source")
        row["geometry_check"] = None
        if not isinstance(src, dict) or src.get("assumed") is not None or (src.get("view") is None and not src.get("views")):
            continue
        if meshes.get(row["id"]) is None and c["class"] != "compartment":    # 没搭出来的构件没有形状可核（舱室按范围核）
            row["geometry_check"] = dict(status="not_checked", note="构件没搭出来，没有形状可核")
            continue
        by_drawing = {src["drawing"]: [e["handle"] for e in row["source"]["entities"] if e["found"]]}
        for m in row["source"].get("more", []):
            by_drawing.setdefault(m["drawing"], []).extend(e["handle"] for e in m["entities"] if e["found"])
        skip = set(row["source"].get("text_only") or [])
        if not any(d in drawings.docs for d in by_drawing):
            row["geometry_check"] = dict(status="not_checked", note="图纸没打开")
            continue
        extra = {v: [h for h in hs if h in by_drawing.get(views[v]["drawing"], []) and h not in skip] for v, hs in (src.get("views") or {}).items()}
        groups = ([(src["view"], [h for h in by_drawing.get(views[src["view"]]["drawing"], []) if not any(h in hs for hs in extra.values()) and h not in skip])]
                  if src.get("view") is not None else []) + list(extra.items())
        results = {}
        for name, hs in groups:                                     # 每个视图各量各的
            view = views[name]
            if view["drawing"] not in drawings.docs:
                res = dict(status="not_checked", note="图纸没打开", entities=[])
            else:
                res = crosscheck.check(drawings.docs[view["drawing"]], view, hs, _shape(meshes.get(row["id"]), c["geometry"], view, frames, hull), tol, overlap)
            res["view"] = name
            results[name] = res
        res = dict(next(iter(results.values())))
        if len(results) > 1:                                        # 几个视图都有证据：有一份不过就不过；有一份对上就算对上
            states = [r["status"] for r in results.values()]
            res.update(status="mismatch" if "mismatch" in states else "ok" if "ok" in states else res["status"],
                       also={k: r for k, r in results.items() if k != res["view"]},
                       failed=sorted({h for r in results.values() for h in r.get("failed", [])}),
                       max_distance_m=round(max(r["max_distance_m"] for r in results.values() if r.get("max_distance_m") is not None), 3) if any(
                           r.get("max_distance_m") is not None for r in results.values()) else None)
        row["geometry_check"] = res
        done, bad = done + 1, bad + (res["status"] == "mismatch")
    return done, bad


def run(hull_path, plan_path, out, drawing_pairs, geometry_tol=0.15, overlap=0.6):
    """主流程。返回 (状态, 回执字典)。"""
    rec = dict(schema="arrangement/1", skill_version=version(), engineering_approved=False, formal_calculation_authorized=False,
               hull=dict(file=hull_path.name, sha256=fingerprint(hull_path)), plan=dict(file=plan_path.name, sha256=fingerprint(plan_path)))
    try:
        hull = Hull(hull_path)
    except Exception as exc:
        raise ValueError(f"船壳读不了：{exc}") from None
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"布置表不是合法的 JSON：{exc}") from None
    frames = check_plan(plan)
    views = check_views(plan, frames)
    drawings = Drawings(drawing_pairs)
    rec["hull"].update(vertices=int(len(hull.mesh.vertices)), faces=int(len(hull.mesh.faces)), closed=hull.closed,
                       size_m=[round(float(v), 4) for v in (hull.hi - hull.lo)], x_range_m=[round(float(hull.lo[0]), 4), round(float(hull.hi[0]), 4)],
                       coordinates=hull.meta)
    rec["drawings"] = {n: dict(file=Path(p).name, sha256=fingerprint(Path(p)), texts=len(drawings.text[n]), undecoded_texts=drawings.undecoded[n])
                       for n, p in drawings.files.items()}
    rec["frames"] = None
    if frames is not None:
        used = any("frame" in json.dumps(c["geometry"]) for c in plan["components"])
        rec["frames"] = dict(ranges=frames["ranges"], x0=frames["x0"], used=used,
                             source=provenance(dict(id="肋位表", source=plan["frames"].get("source") or {"assumed": "布置表没写肋位表的来源"}), drawings))
    rows, meshes, issues = [], {}, []
    for c in plan["components"]:
        cid = c["id"]
        row = dict(id=cid, **{"class": c["class"]}, label=c.get("label"), source=provenance(c, drawings), geometry_spec=c["geometry"])
        built, note = build_component(c, hull, frames or {"ranges": [[0.0, 1.0, 1.0]], "x0": 0.0})
        row["geometry_note"] = note
        if c["class"] == "compartment":
            row.update(volume_m3=round(float(built[1]), 3), mesh=None)      # 舱室只算体积
        else:
            row["mesh"] = None if built is None else check_mesh(built)
            if built is not None and not row["mesh"]["closed_verified"]:
                issues.append(f"{cid}：网格没有通过“封闭、绕向一致、一整块、无自交”的核验")
            meshes[cid] = built
        rows.append(row)
    checked, mismatched = geometry_checks(plan, rows, meshes, views, drawings, frames, hull, geometry_tol, overlap)
    rec["views"] = {n: dict(drawing=v["drawing"], axes=v["axes"], source=provenance(dict(id=f"视图 {n}", source=v["source"]), drawings)) for n, v in views.items()}
    notes = notes_of(plan.get("notes"), drawings)
    scanned = scan_drawings(drawings)
    withheld, unresolved = scan(notes + scanned, rows)
    for row in rows:
        row["withheld_by"] = withheld.get(row["id"], [])
        row["built"] = row["class"] == "compartment" or meshes[row["id"]] is not None
        row["installed"] = row["built"] and not row["withheld_by"] and (row["class"] == "compartment" or row["mesh"]["closed_verified"])
    # ---- 每类构件的数字（来源的四栏互斥，加起来是总数；被拦、没搭出来另外计）
    classes = {}
    for row in rows:
        d = classes.setdefault(row["class"], dict(total=0, traced=0, partial=0, assumed=0, unverified=0, withheld=0, not_built=0, volume_only=0))
        d["total"] += 1
        d[BUCKET.get(row["source"]["status"], "unverified")] += 1
        d["withheld"] += bool(row["withheld_by"])
        d["not_built"] += not row["built"]
        d["volume_only"] += row["class"] == "compartment"
    totals = {k: sum(d[k] for d in classes.values()) for k in next(iter(classes.values()))}
    # ---- 出装配：船壳 + 装上的构件（被拦住的、没搭出来的、没通过封闭核验的不进装配文件）
    def storage(m):
        return trimesh.Trimesh(convert(np.asarray(m.vertices, float), hull.meta["reference_frame"], "gltf_y_up", hull.meta), np.asarray(m.faces, int), process=False)
    scene = trimesh.Scene({"hull": storage(hull.mesh)})
    marks = {}
    for row in rows:
        if row["class"] != "compartment" and row["installed"]:
            node = f"{row['class']}__{row['id']}"
            scene.add_geometry(storage(meshes[row["id"]]), node_name=node, geom_name=node)
            marks[node] = dict(arrangement=dict(id=row["id"], **{"class": row["class"]}, source_status=row["source"]["status"], source_name=row["source"]["status_name"]))
    extras = dict(coordinates=contract(hull.meta["reference_frame"], hull.meta["origin_in_reference_m"]), mode="research", schema="arrangement/1",
                  engineering_approved=False, formal_calculation_authorized=False)

    def tag(j):
        j["asset"]["extras"] = extras
        for coll in ("meshes", "nodes"):
            for item in j.get(coll, []):
                if item.get("name") in marks:
                    item["extras"] = marks[item["name"]]
        return j
    out.mkdir(parents=True, exist_ok=True)
    target = out / "assembly.glb"
    target.write_bytes(trimesh.exchange.gltf.export_glb(scene, tree_postprocessor=tag))
    # ---- 读回核对：每个节点的网格要和写出去的一样，来源标记要在，不能多出别的网格
    actual = trimesh.load_scene(str(target), process=False)
    tree = glb_json(target)
    marked = {i.get("name") for coll in ("meshes", "nodes") for i in tree.get(coll, []) if "arrangement" in i.get("extras", {})}
    readback = {}
    for name, g in scene.geometry.items():
        a = actual.geometry.get(name)
        readback[name] = dict(found=a is not None, faces_equal=bool(a is not None and np.array_equal(a.faces, g.faces)),
                              vertices_equal=bool(a is not None and np.allclose(a.vertices, g.vertices, atol=1e-5, rtol=0.0)),
                              provenance_marked=(name in marked) if name in marks else None)
    ok = (all(v["found"] and v["faces_equal"] and v["vertices_equal"] for v in readback.values()) and all(readback[n]["provenance_marked"] for n in marks)
          and set(actual.geometry) == set(scene.geometry) and tree["asset"].get("extras") == extras)
    if not ok:
        issues.append("装配文件读回以后与写出去的对不上")
    rec["asset"] = dict(file=target.name, sha256=fingerprint(target), nodes=len(scene.geometry), installed=list(marks),
                        vertices=int(sum(len(g.vertices) for g in scene.geometry.values())), faces=int(sum(len(g.faces) for g in scene.geometry.values())),
                        extras=extras, readback=readback, readback_ok=ok)
    weak = []
    if rec["frames"] and rec["frames"]["used"] and rec["frames"]["source"]["status"] != "traced":
        weak.append(f"frames_{rec['frames']['source']['status']}: 肋位表的来源没有核上（{rec['frames']['source']['status_name']}），按肋位定位的构件位置跟着算不准")
    if not hull.closed:
        weak.append("hull_not_closed: 船壳网格不闭合（或不是一整块），板的轮廓和剖面可能不对")
    def named(ids):                                 # 弱项里列出构件编号：最多 20 个，其余的在 assembly-index.json 里逐个有
        return "、".join(ids[:20]) + (f" 等 {len(ids)} 个" if len(ids) > 20 else "")

    if totals["traced"] != totals["total"]:
        lost = [r["id"] for r in rows if BUCKET.get(r["source"]["status"], "unverified") == "unverified"]
        weak.append(f"components_not_all_traced: {totals['total'] - totals['traced']} 个构件不是“来自图纸且句柄核对无误”"
                    f"（部分假设 {totals['partial']}，假设 {totals['assumed']}，没核上 {totals['unverified']}）"
                    + (f"；没核上的是 {named(lost)}" if lost else ""))
    if totals["withheld"]:
        weak.append(f"components_withheld: {totals['withheld']} 个构件被否定、待定、拆除、备选的安装文字拦住，没有装")
    plain = sorted({i for r in rows for w in r["withheld_by"] for i in w.get("plain_word_targets", [])})
    if plain:
        weak.append(f"note_target_plain_word: {plain} 的 id 是个普通的英文词，说明里的同一个词对上了它——核对它是不是真的被说到了（表里写明 targets，或者 id 带上编号）")
    if totals["not_built"]:
        weak.append(f"components_not_built: {totals['not_built']} 个构件在这条船壳上搭不出来：{named([r['id'] for r in rows if not r['built']])}"
                    "（各自为什么搭不出来见 assembly-index.json 的 geometry_note）")
    if unresolved:
        weak.append(f"unresolved_notes: {len(unresolved)} 条否定、待定、拆除、备选的安装文字说不到具体构件")
    if mismatched:
        weak.append(f"components_geometry_mismatch: {mismatched} 个构件引用的图元按视图的坐标架换算以后没有落在搭出来的构件上（容差 {geometry_tol} 米）")
    frame_note = [f"肋位表按假设（{rec['frames']['source']['assumed']}）"] if rec["frames"] and rec["frames"]["used"] and rec["frames"]["source"]["status"] == "assumed" else []
    rec.update(assumptions=[f"{r['id']}：{r['source']['assumed']}" for r in rows if r["source"]["status"] == "assumed"]
               + [f"{r['id']}：{k} 按假设（{v}）" for r in rows for k, v in r["source"]["assumed_fields"].items()]
               + [f"被拦住、没有装：{r['id']}（{'；'.join(w['clause'] for w in r['withheld_by'])}）" for r in rows if r["withheld_by"]] + frame_note,
               notes=[dict({k: n[k] for k in ("clause", "kind", "kind_name")}, targets=n["targets"],
                           source_status=n["source"]["status"], drawing=n["source"]["drawing"], handles=[e["handle"] for e in n["source"]["entities"]]) for n in notes],
               scanned_notes=scanned, unresolved_notes=unresolved, issues=issues, weak=weak,
               geometry_checked=checked, geometry_mismatched=[r["id"] for r in rows if r["geometry_check"] and r["geometry_check"]["status"] == "mismatch"],
               summary=dict(classes=classes, totals=totals, installed=len(marks), withheld=sorted(withheld), unresolved_notes=len(unresolved),
                            not_built=[r["id"] for r in rows if not r["built"]], readback_ok=ok, geometry_checked=checked, geometry_mismatched=mismatched))
    dump(rows, out / "assembly-index.json")
    dump(dict(schema="arrangement/1", engineering_approved=False, formal_calculation_authorized=False,
              hull=rec["hull"], frames=rec["frames"], drawings=rec["drawings"], classes=classes, totals=totals,
              components=[dict({k: r[k] for k in ("id", "class", "label", "built", "installed")}, **({"volume_m3": r["volume_m3"]} if "volume_m3" in r else {}),
                               source_status=r["source"]["status"], source_name=r["source"]["status_name"], withheld_by=[w["clause"] for w in r["withheld_by"]])
                          for r in rows],
              notes=rec["notes"], scanned_notes=scanned, unresolved_notes=unresolved, issues=issues, weak=weak, asset=rec["asset"],
              views=rec["views"], geometry_checked=checked,
              geometry_mismatched={r["id"]: dict(view=r["geometry_check"]["view"], failed=r["geometry_check"]["failed"], max_distance_m=r["geometry_check"]["max_distance_m"])
                                   for r in rows if r["geometry_check"] and r["geometry_check"]["status"] == "mismatch"}), out / "assembly-report.json")
    rec["evidence"] = {"assembly-index.json": fingerprint(out / "assembly-index.json"),
                       "assembly-report.json": fingerprint(out / "assembly-report.json")}   # 证据文件绑到这一次运行，定级按指纹核对
    return ("partial" if weak or issues else "complete"), rec


def main():
    p = argparse.ArgumentParser(description="布置表 → 装配（研究级）", formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("hull", type=Path, help="封闭的船壳 GLB（型线图路径出的 hull.glb）")
    p.add_argument("--plan", type=Path, required=True, help="布置表（JSON，schema = arrangement/1）")
    p.add_argument("--out", type=Path, required=True, help="输出目录（必须是新目录）")
    p.add_argument("--drawing", action="append", default=[], help="布置表引用的图纸：图名=文件.dxf（可以给多个）")
    p.add_argument("--geometry-tolerance", type=float, default=0.15, help="互核：线、尺寸标注离构件多远（米）算落在上面（缺省 0.15）")
    p.add_argument("--geometry-overlap", type=float, default=0.6, help="互核：一条线要有几成落在容差以内才算落在构件上（缺省 0.6）")
    a = p.parse_args()
    try:
        hull, plan, out = a.hull.resolve(strict=True), a.plan.resolve(strict=True), a.out.resolve()
        if hull.suffix.lower() != ".glb":
            raise ValueError("船壳必须是一个 GLB 文件")
        if out.exists():
            raise ValueError("输出目录必须是新的")
        if not 0.0 < a.geometry_tolerance < 5.0:
            raise ValueError("--geometry-tolerance 要写在 0 到 5 米之间")
        if not 0.0 < a.geometry_overlap <= 1.0:
            raise ValueError("--geometry-overlap 要写在 0 到 1 之间")
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    rec = dict(schema="arrangement/1", skill_version=version(), engineering_approved=False, formal_calculation_authorized=False)
    try:
        status, rec = run(hull, plan, out, a.drawing, a.geometry_tolerance, a.geometry_overlap)
    except Exception as exc:                      # 阻塞或失败也留下回执
        status = "blocked" if isinstance(exc, (ValueError, FileNotFoundError)) else "failed"   # 布置表写得不对是阻塞；程序自己出错是失败，不混在一起
        rec.update(status=status, error=dict(type=type(exc).__name__, message=str(exc), traceback=traceback.format_exc()))
        out.mkdir(parents=True, exist_ok=True)
        (out / "error.log").write_text(rec["error"]["traceback"], encoding="utf-8")
    rec["status"] = status
    out.mkdir(parents=True, exist_ok=True)
    dump(rec, out / "receipt.json")
    print(json.dumps(dict(output=str(out / "receipt.json"), status=status, exit=EXIT[status],
                          **({k: rec[k] for k in ("error", "weak", "summary") if k in rec})), ensure_ascii=False, default=str))
    return EXIT[status]


if __name__ == "__main__":
    raise SystemExit(main())
