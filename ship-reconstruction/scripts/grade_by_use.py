#!/usr/bin/env python3
"""按用途定级（研究模型交付前用）：一个研究模型能交给谁用——视觉展示、科学几何、结构功能，三类各有一道门禁，
逐项量、逐项记，过就是过、不过就是不过；三类用的是不是同一个船壳、同一套坐标、同一批图纸，也在这里核。

只读别的工具已经写出的文件，不改任何模型；证据要和模型对得上号才读：回执把证据文件绑到这一次运行（evidence 里的指纹），
模型文件的网格拓扑由这个工具从文件字节独立重测一遍，和运行自己写的质量报告对不上就阻塞：
  python scripts/grade_by_use.py --hull <型线图路径的运行目录> [--assembly <布置表路径的运行目录>] [--read <读布置图的运行目录> …]
                            --out <新目录> [--require display|scientific|structure|none] [--gates '<JSON>']

三类模型和它们的门禁（门槛在 GATES 里，版本 use-class-gates/1；这是交付分级的门槛，不是独立验收的标准）：
  视觉展示   拿来看、来演示：船壳封闭、无自交、一整块、没有坏面，带着坐标契约；装配文件读得回，装上的构件个个封闭；
             给了装配时，装配用的船壳、坐标、主尺度和要定级的这个船壳是同一个
  科学几何   拿来做研究级的几何对照：在视觉展示之上——船壳：型值表对网格、画了的剖面对模型、留一法、排水体积对图上写的数
             都在门槛以内，弱项里只有允许带着假设的那几种；装配：装上的构件个个来自图纸（句柄核对无误，或个别数是假设）、
             个个和图纸互核过，给了读图的运行目录时读图时图和船壳也对得上。
             数字都是流程自己量自己的，说明的是“和图纸上的证据一致”，不是和真船一致
  结构功能   拿去做结构强度计算：在科学几何之上，结构件（甲板、板、舱壁、加强筋）个个来自图纸且句柄核对无误、没有假设项
             （板厚不是假设）、个个和图纸互核过，读图用的船壳和图纸就是装配用的、读图时图和船壳对得上，没有说不清拦谁的说明；
             另外要有独立验收记录和工程批准。后两样这个 Skill 现在不出、这个工具也读不到，所以这一道现在过不了，输出里写明卡在哪几项

输出（--out 目录里）：
  grading.json      三类各自过没过、每一项的实测值和门槛、只报不卡的数字、共用的基准、能交付到哪一级；
                    船壳和装配各能到哪一级单独写（assets 里的 level），整套取最低的那级——装配里的构件没到科学几何，
                    船壳自己到了也不把整套说成科学几何
  grading.md        同样内容的表
  assumptions.json  研究模型的假设清单：船壳的假设和弱项、读图的弱项、每个构件的来源状态和假设项、说不清拦谁的说明
  SHA256SUMS        读了哪些文件、它们的指纹，和输出文件自己的指纹

退出码：0 定级做完了，--require 要的那一类过了（缺省要求科学几何）；10 定级做完了，要的那一类没过；4 输入读不了（缺文件；文件和回执记的指纹对不上；
       回执没有把证据文件绑到这一次运行；模型文件从字节独立重测的网格和运行自报的对不上；JSON 里有 NaN/Infinity）；
       2 命令行参数写错；1 失败（异常）。"""
import argparse
import hashlib
import json
import math
import struct
import sys
import traceback
from collections import defaultdict
from pathlib import Path

from core.mesh_validation import validate_mesh

EXIT = dict(complete=0, partial=10, blocked=4, failed=1)
CLASS_NAME = dict(display="视觉展示", scientific="科学几何", structure="结构功能")
LEVEL_NAME = dict(structure="结构功能", scientific="科学几何（研究级）", display="视觉展示（研究模型）", none="不放行")
# 结构功能要看的构件类别：承重的板和骨架。舱室只算体积，箱体、上层建筑、围板、设备是简化的形状，不在这个门禁里
STRUCTURAL = ("deck", "plate", "bulkhead", "frame")
# 读布置图时说明“图和船壳对不上”的弱项
HULL_DISAGREE = ("hull_scale_mismatch", "hull_extent_mismatch")
ITEM_NAME = dict(hull_mesh_closed="船壳网格封闭", hull_mesh_clean="船壳网格没有坏面", hull_has_contract="船壳带坐标契约",
                 assembly_readback="装配文件读得回", components_mesh_closed="装上的构件网格封闭",
                 components_from_drawings="装上的构件都来自图纸", components_cross_checked="装上的构件都互核过",
                 same_hull="同一个船壳", same_coordinates="同一套坐标", same_size="同一副主尺度",
                 table_vs_mesh_mean="型值表对网格，平均", table_vs_mesh_max="型值表对网格，最大", body_sections_mean="画了的剖面对模型，平均",
                 loo_mean="留一法，平均", displacement_vs_drawing="排水体积对图上的数", no_blocking_weak="没有卡住的弱项",
                 reads_agree_with_hull="读图时图和船壳对得上",
                 scientific_gate_passed="科学几何的门禁先过", shared_basis_passed="共用基准一致", structural_members_present="有结构件",
                 structural_members_all_built="结构件都建出来了", structural_members_traced="结构件个个来自图纸", thickness_from_drawing="板厚不是假设",
                 structural_members_cross_checked="结构件个个互核过", no_unresolved_notes="没有说不清拦谁的说明", reads_on_same_basis="读图目录在这一套里",
                 independent_acceptance_on_record="有独立验收记录", engineering_approved="工程批准")
BAD_MESH = ("invalid_faces", "degenerate_faces", "boundary_edges", "nonmanifold_edges", "inconsistent_winding_edges")
# 门槛。研发侧按合成套件 39 个变体和一张真实图纸标的（记录在研发目录的证据里）：型值表印着毫米级的数、画了的剖面是按比例画的，
# 取正常变体的数再留几倍余量——折角船型（留一法平均 3.7 毫米以上）、型值表取整到分米的图、认出的线不够多的图落在门槛以外。
# 这是交付分级的门槛，不是独立验收的标准；独立验收的条件由独立方冻结。
GATES = dict(
    schema="use-class-gates/1",
    scientific=dict(
        table_mean_mm=2.0, table_max_mm=10.0,          # 型值表印着的数对模型（合成图正常变体 0.24–0.35 / 1.0–3.9）
        section_mean_mm=2.0,                            # 横剖线图里画了的剖面对模型，平均（0.32–0.80）
        loo_mean_mm=3.0,                                # 留一法的平均（0.72–1.32）；最大值只报不卡，船端本来就大
        displacement_pct=1.0,                           # 各载重情况的排水体积对图上写的数（合成图 0.04 以内）
        allowed_weak=["bilge_assumed", "stern_flat", "no_camber"],   # 允许带着的弱项（都列为假设）；其余的弱项、没见过的弱项都卡
    ),
)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load(d, name, what):
    p = d / name
    if not p.is_file():
        raise ValueError(f"{what}的运行目录里没有 {name}")
    try:
        return json.loads(p.read_text(encoding="utf-8"), parse_constant=_no_nan)
    except ValueError as exc:
        raise ValueError(f"{what}的 {name} 不是合法的 JSON：{exc}") from exc


def _no_nan(literal):
    raise ValueError(f"JSON 里有 {literal}：证据文件必须是合乎标准的 JSON，不写 NaN/Infinity")


def is_count(v):
    """一个“多少个”的计数：真整数。布尔、小数都不算——True==1、False==0、1.0==1，不能冒充计数。"""
    return isinstance(v, int) and not isinstance(v, bool)


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def item(name, passed, actual, limit, note=""):
    return dict(name=name, passed=bool(passed), actual=actual, limit=limit, note=note)


def within(x, limit):
    """一项误差在门槛以内：数要是非负的有限数（负的“误差”是证据坏了，不是精度高）。"""
    return is_number(x) and 0 <= x <= limit


# 一份完整的坐标契约应有的字段（和 coordinate_contract.contract 写出的一样）
CONTRACT_KEYS = ("version", "reference_frame", "storage", "unit", "origin_in_reference_m", "reference_to_storage_rotation")


def contract_problem(c):
    """坐标契约缺什么、坏什么：完整返回 None。只查结构和数，不查它和哪条坐标约定对应。"""
    if not isinstance(c, dict):
        return "没有坐标契约"
    missing = [k for k in CONTRACT_KEYS if c.get(k) is None]
    if missing:
        return "缺 " + "、".join(missing)
    for k in ("version", "reference_frame", "storage"):
        if not isinstance(c[k], str) or not c[k]:
            return f"{k} 不是一个名字"
    if c["unit"] != "m":
        return f"单位是 {c['unit']!r}，不是 m"
    o = c["origin_in_reference_m"]
    if not (isinstance(o, list) and len(o) == 3 and all(is_number(x) for x in o)):
        return "origin_in_reference_m 不是三个数"
    r = c["reference_to_storage_rotation"]
    if not (isinstance(r, list) and len(r) == 3 and all(isinstance(row, list) and len(row) == 3 and all(is_number(x) for x in row) for row in r)):
        return "reference_to_storage_rotation 不是 3×3 的数"
    return None


# ---- 从模型文件的字节里独立读网格（GLB 2.0：JSON 块 + BIN 块；只取顶点和三角形，拓扑与节点变换无关） ----
_GLTF_COMPONENT = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("i", 4), 5126: ("f", 4)}
_GLTF_NCOMP = dict(SCALAR=1, VEC2=2, VEC3=3, VEC4=4, MAT2=4, MAT3=9, MAT4=16)


def glb_parts(path):
    """GLB 的 (glTF JSON, BIN 字节)。BIN 可能没有（数据全在 JSON 里的写法）；JSON 必须有。"""
    data = Path(path).read_bytes()
    if len(data) < 12 or data[:4] != b"glTF":
        raise ValueError(f"{path.name} 不是 GLB 文件（magic 不对）")
    version, total = struct.unpack_from("<II", data, 4)
    if version != 2 or total != len(data):
        raise ValueError(f"{path.name} 不是有效的 GLB 2.0（版本 {version}，长度字段 {total}，文件 {len(data)}）")
    js, blob, at = None, None, 12
    while at + 8 <= len(data):
        n, typ = struct.unpack_from("<I4s", data, at)
        at += 8
        if n > len(data) - at:
            raise ValueError(f"{path.name} 的 GLB 分块越界（说 {n} 字节，剩 {len(data) - at}）")
        chunk = data[at:at + n]
        if typ == b"JSON":
            try:
                js = json.loads(chunk.decode("utf-8"), parse_constant=_no_nan)
            except (UnicodeDecodeError, ValueError) as exc:
                raise ValueError(f"{path.name} 的 GLB JSON 块解不开：{exc}") from exc
        elif typ == b"BIN\x00":
            blob = chunk
        at += n
    if js is None:
        raise ValueError(f"{path.name} 的 GLB 里没有 JSON 块")
    return js, blob


def _read_accessor(js, blob, path, index):
    acc = (js.get("accessors") or [])[index] if isinstance(index, int) and 0 <= index < len(js.get("accessors") or []) else None
    if acc is None:
        raise ValueError(f"{path.name} 的 GLB 里没有第 {index} 个 accessor")
    try:
        fmt, csize = _GLTF_COMPONENT[acc["componentType"]]
        ncomp = _GLTF_NCOMP[acc["type"]]
        view = js["bufferViews"][acc["bufferView"]]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"{path.name} 的 GLB accessor 写得不完整：{exc}") from exc
    if view.get("buffer", 0) != 0:
        raise ValueError(f"{path.name} 的 GLB 用了内嵌以外的 buffer，读不了")
    base = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = view.get("byteStride") or ncomp * csize
    need = base + (acc["count"] - 1) * stride + ncomp * csize
    if acc["count"] < 0 or need > len(blob):
        raise ValueError(f"{path.name} 的 GLB accessor 越界（要读到 {need}，BIN 块 {len(blob)} 字节）")
    return [list(struct.unpack_from(f"<{ncomp}{fmt}", blob, base + i * stride)) for i in range(acc["count"])]


def mesh_facts(path):
    """从模型文件字节里独立重测网格拓扑，口径和运行自己量的一致（core/mesh_validation）：
    无效面、退化面、重复面、边界边、非流形边、绕向不一致边、连通块数。这不是对质量报告的复述，是重新数一遍。"""
    js, blob = glb_parts(path)
    if blob is None:
        raise ValueError(f"{path.name} 的 GLB 里没有 BIN 块，顶点读不了")
    vertices, faces = [], []
    for mesh in js.get("meshes") or []:
        for prim in mesh.get("primitives") or []:
            attrs = prim.get("attributes") or {}
            if "POSITION" not in attrs:
                raise ValueError(f"{path.name} 的 GLB 里有不带顶点的网格")
            pos = _read_accessor(js, blob, path, attrs["POSITION"])
            if not pos or any(len(row) != 3 for row in pos):
                raise ValueError(f"{path.name} 的 GLB 顶点不是三维坐标")
            base = len(vertices)
            vertices.extend(pos)
            if prim.get("indices") is None:
                faces += [[base + i, base + i + 1, base + i + 2] for i in range(0, len(pos) - 2, 3)]
            else:
                ix = [v[0] for v in _read_accessor(js, blob, path, prim["indices"])]
                faces += [[base + ix[i], base + ix[i + 1], base + ix[i + 2]] for i in range(0, len(ix) - 2, 3)]
    if not faces:
        raise ValueError(f"{path.name} 的 GLB 里没有三角形")
    try:
        check = validate_mesh(vertices, faces)
    except ValueError as exc:
        raise ValueError(f"{path.name} 的网格重测不了：{exc}") from exc
    parent = list(range(len(faces)))                                    # 连通块：按共享边的面合并

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    shared = defaultdict(list)
    for t, f in enumerate(faces):
        if all(isinstance(j, int) and 0 <= j < len(vertices) for j in f):
            for p, q in zip(f, (*f[1:], f[0])):
                shared[tuple(sorted((p, q)))].append(t)
    for ts in shared.values():
        for other in ts[1:]:
            parent[find(ts[0])] = find(other)
    return dict(vertices=len(vertices), triangles=len(faces), components=len({find(t) for t in range(len(faces))}),
                **{k: len(check[k]) for k in ("invalid_faces", "degenerate_faces", "duplicate_faces", "boundary_edges", "nonmanifold_edges", "inconsistent_winding_edges")})


def weak_kinds(weak):
    return sorted({str(w).split(":")[0] for w in weak or []})


class Run:
    """一个出了模型文件的运行目录：回执、模型文件，以及文件和回执记的指纹对不对得上；
    证据文件（质量报告、装配清单）也要由回执绑到这一次运行——回执没记指纹的证据不收，防止把别的运行的东西混进来定级。"""

    def __init__(self, d, what, glb, names):
        self.dir, self.what = Path(d), what
        self.rec = self.load("receipt.json")
        if self.rec.get("status") not in ("complete", "partial"):
            raise ValueError(f"{what}的回执是 {self.rec.get('status')}：没有可定级的成果")
        for n in (glb, *names):
            if not (self.dir / n).is_file():
                raise ValueError(f"{what}的运行目录里没有 {n}")
        for n in names:
            self.load(n)
        self.file = self.dir / glb
        self.sha = sha256(self.file)
        said = (self.rec.get("asset") or {}).get("sha256")
        if said != self.sha:
            raise ValueError(f"{what}的 {glb} 和回执记的指纹对不上（回执 {str(said)[:12]}，文件 {self.sha[:12]}）："
                             "文件在运行以后改过，或者回执不是这一次的；不对的成果不能定级")
        self.files = {n: sha256(self.dir / n) for n in ("receipt.json", glb, *names)}
        evidence = self.rec.get("evidence")
        for n in names:
            said = evidence.get(n) if isinstance(evidence, dict) else None
            if said != self.files[n]:
                raise ValueError(f"{what}的回执没有把 {n} 绑到这一次运行（回执记的指纹 {str(said)[:12]}，文件算出来 {self.files[n][:12]}）："
                                 "这份证据不是这一次运行写的那一份——旧版的回执、手工拼的回执，或者文件在运行以后换过，都不能定级")

    def load(self, name):
        return load(self.dir, name, self.what)


class Hull(Run):
    def __init__(self, d):
        super().__init__(d, "型线图路径", "hull.glb", ("quality.json",))
        self.q = self.load("quality.json")
        self.contract = (self.rec.get("asset") or {}).get("coordinates")
        self.interpretation = self.check_interpretation()
        self.facts = mesh_facts(self.file)                             # 从 hull.glb 字节独立重测的网格拓扑
        m = self.q.get("网格与拓扑") or {}
        if m.get("closed_verified") is True:                           # 运行自己说封闭、干净、一整块：重测必须也说一样
            bad = {k: v for k, v in self.facts.items() if k in ("invalid_faces", "degenerate_faces", "duplicate_faces", "boundary_edges",
                                                                "nonmanifold_edges", "inconsistent_winding_edges", "components") and v not in (0, 1)}
            if bad:
                raise ValueError("船壳的 hull.glb 独立重测（从模型文件字节重新数的网格拓扑）和 quality.json 说的对不上："
                                 f"quality.json 说封闭、干净、一整块，重测出来 {'、'.join(f'{k}={v}' for k, v in sorted(bad.items()))}。"
                                 "模型文件和它的质量证据不是同一份东西，不能定级")

    def check_interpretation(self):
        """回执说型值表按调用方给的候选解释读时，核验记录要齐全、和弱项对得上，记的数字要和这一次的 quality.json 一样。
        返回核验状态的摘要（写进定级结果）；没有候选解释返回 None。对不上号是证据不一致：阻塞。"""
        if self.rec.get("table_interpretation") is None:
            return None
        chk = self.rec.get("table_interpretation_check")
        if not isinstance(chk, dict) or chk.get("status") not in ("verified", "not_verified"):
            raise ValueError("型线图路径的回执说型值表按候选解释读，可没有合格的核验记录（table_interpretation_check 的 status 要是 verified 或 not_verified，"
                             f"回执里是 {str(chk.get('status') if isinstance(chk, dict) else chk)[:40]!r}）：候选解释有没有被图纸证据核住无从知道，不能定级")
        flagged = "table_interpretation_unverified" in weak_kinds(self.rec.get("weak"))
        if flagged != (chk["status"] == "not_verified"):
            raise ValueError("型线图路径回执里的候选解释核验记录和弱项对不上："
                             + ("核验记录说是 verified，弱项里却有 table_interpretation_unverified" if flagged
                                else "核验记录说是 not_verified，弱项里却没有 table_interpretation_unverified"))
        checks = chk.get("checks") if isinstance(chk.get("checks"), dict) else None
        if chk["status"] == "verified":
            if not checks:
                raise ValueError("型线图路径回执里的候选解释核验记录说是 verified，可没有逐项的数：不能定级")
            q = self.q

            def same(name, section, key):                             # 核验记录里的数要和这一次 quality.json 里的一栏一样（没法核的那几项除外）
                if name not in checks or not isinstance(checks[name], dict):
                    return False
                c = checks[name]
                sec = q.get(section)
                v = sec.get(key) if isinstance(sec, dict) else None
                if c.get("passed") is None and not (isinstance(sec, dict) and sec.get("剖面条数")):
                    return True                                        # 两边都记着“没有可比的”
                return c.get("passed") is True and is_number(c.get("value")) and is_number(v) and abs(c["value"] - v) <= 1e-9
            if not (same("table_vs_mesh_mean", "型值表_对网格", "平均毫米") and same("table_vs_mesh_max", "型值表_对网格", "最大毫米")
                    and same("body_sections_mean", "横剖线图剖面", "平均毫米") and same("loo_mean", "留一法", "平均毫米")):
                raise ValueError("型线图路径回执里候选解释的核验记录和这一次的 quality.json 对不上：核验记录不是这一次运行的，不能定级")
        return dict(status=chk["status"], standard=chk.get("standard"), checks=checks,
                    units=(chk.get("units") or {}).get("basis"))


class Assembly(Run):
    def __init__(self, d):
        super().__init__(d, "布置表路径", "assembly.glb", ("assembly-report.json", "assembly-index.json"))
        self.index = self.load("assembly-index.json")
        if not isinstance(self.index, list):
            raise ValueError("布置表路径的 assembly-index.json 应是一个列表")
        self.contract = (self.rec.get("hull") or {}).get("coordinates")
        glb, _ = glb_parts(self.file)                                  # 回执说装上了的构件，装配文件里要有它们
        named = {i.get("name") for coll in ("meshes", "nodes") for i in (glb.get(coll) or []) if isinstance(i, dict)}
        installed = (self.rec.get("asset") or {}).get("installed")
        missing = [n for n in (installed or []) if n not in named] if isinstance(installed, list) else []
        if missing:
            raise ValueError(f"布置表路径的回执说装上了 {len(installed)} 个构件，可 assembly.glb 里找不到 "
                             f"{len(missing)} 个（{'、'.join(str(n) for n in missing[:10])}）：装配文件和它的回执不是同一份东西，不能定级")


class Read:
    """读布置图的运行目录：没有模型文件，只有回执。"""

    def __init__(self, d):
        self.dir, self.what = Path(d), "读布置图"
        self.rec = self.load("receipt.json")
        if self.rec.get("status") not in ("complete", "partial"):
            raise ValueError(f"读布置图的回执是 {self.rec.get('status')}：没有读出东西")
        self.drawing = self.rec.get("drawing") or {}
        self.hull_sha = (self.rec.get("hull") or {}).get("sha256")
        self.files = {"receipt.json": sha256(self.dir / "receipt.json")}

    def load(self, name):
        return load(self.dir, name, self.what)


def source(x):
    return x.get("source") or {}


def component(x):
    s = source(x)
    return dict(id=x.get("id"), cls=x.get("class"), label=x.get("label"), status=s.get("status"), status_name=s.get("status_name"),
                assumed=s.get("assumed"), assumed_fields=dict(s.get("assumed_fields") or {}), built=x.get("built"), installed=x.get("installed"),
                withheld_by=list(x.get("withheld_by") or []))


def assumptions(hull, reads, asm):
    """研究模型里的假设，逐条列出来：船壳的假设和弱项；读图的弱项；构件的来源状态和假设项；说不清拦谁的说明。"""
    out = dict(schema="research-assumptions/1",
               notice="研究模型的假设和弱项，逐条随模型交付；有这些项在，成果就不能写成“已核实”。",
               hull=dict(status=hull.rec.get("status"), assumptions=list(hull.rec.get("assumptions") or []), weak=list(hull.rec.get("weak") or [])),
               reads=[dict(drawing=r.drawing.get("file"), sha256=r.drawing.get("sha256"), status=r.rec.get("status"), weak=list(r.rec.get("weak") or []))
                      for r in reads],
               assembly=None)
    if asm is not None:
        out["assembly"] = dict(status=asm.rec.get("status"), assumptions=list(asm.rec.get("assumptions") or []), weak=list(asm.rec.get("weak") or []),
                               unresolved_notes=[dict(clause=n.get("clause"), kind_name=n.get("kind_name")) for n in asm.rec.get("unresolved_notes") or []],
                               components=[component(x) for x in asm.index])
    return out


def gate_display(hull):
    m = hull.q.get("网格与拓扑") or {}
    top = m.get("topology") or {}
    f = hull.facts
    closed = (m.get("closed_verified") is True and is_count(m.get("self_intersection_pairs")) and m.get("self_intersection_pairs") == 0
              and is_count(m.get("components")) and m.get("components") == 1
              and f["boundary_edges"] == 0 and f["nonmanifold_edges"] == 0 and f["inconsistent_winding_edges"] == 0 and f["components"] == 1)
    bad = {k: top.get(k) for k in BAD_MESH if not (is_count(top.get(k)) and top.get(k) == 0)}          # 布尔、小数不算 0
    bad.update({k: f[k] for k in ("invalid_faces", "degenerate_faces", "boundary_edges", "nonmanifold_edges", "inconsistent_winding_edges") if f[k]})
    problem = contract_problem(hull.contract)
    items = [item("hull_mesh_closed", closed,
                  dict(closed_verified=m.get("closed_verified"), self_intersection_pairs=m.get("self_intersection_pairs"), components=m.get("components"),
                       重测_边界边=f["boundary_edges"], 重测_非流形边=f["nonmanifold_edges"], 重测_绕向不一致边=f["inconsistent_winding_edges"], 重测_连通块=f["components"]),
                  "封闭已核、自交 0 对、一整块", "型线图路径自己量的网格与拓扑，加上定级工具从 hull.glb 字节独立重测的；两边都要过，没核上也算不过"),
             item("hull_mesh_clean", not bad, bad or "都是 0", "都是 0", "坏面、退化面、边界边、非流形边、绕向不一致的边；自报的计数和独立重测的都算"),
             item("hull_has_contract", problem is None, problem or "完整（单位 m）", "完整",
                  "船壳带着完整的坐标契约：版本、坐标系、存储方式、单位 m、原点（三个数）、3×3 旋转；缺一样都不能交付")]
    return items


def gate_assembly_display(asm):
    """装上的实体构件（舱室只算体积，不算网格）个个要带着自己的网格证据：封闭已核、自交 0 对、一整块。
    自交对数、块数得是真整数——布尔、小数不冒充；没有网格证据的实体构件算没过，不当作“只算体积”。"""
    expected = [x for x in asm.index if x.get("built") and x.get("installed") and x.get("class") != "compartment"]
    open_ = []
    for x in expected:
        msh = x.get("mesh")
        ok = isinstance(msh, dict) and msh.get("closed_verified") is True and not msh.get("verification_error") \
            and is_count(msh.get("self_intersection_pairs")) and msh.get("self_intersection_pairs") == 0 \
            and is_count(msh.get("pieces")) and msh.get("pieces") == 1
        if not ok:
            open_.append(x.get("id"))
    return [item("assembly_readback", (asm.rec.get("asset") or {}).get("readback_ok") is True, (asm.rec.get("asset") or {}).get("readback_ok"), True,
                 "装配文件读得回：各个节点和搭出来的一样"),
            item("components_mesh_closed", not open_, f"{len(expected) - len(open_)}/{len(expected)}", "个个封闭、无自交、一整块",
                 "装上的实体构件（舱室只算体积，不算网格）；个个要有自己的网格证据，没有证据的算没过")]


def gate_assembly_scientific(hull, asm, reads):
    """装配这一部分的“和图纸证据一致”：装上的构件个个来自图纸、个个互核过；给了读图目录时，读图目录说的得是这一套船壳、这一套图。"""
    live = [x for x in asm.index if x.get("built") and x.get("installed")]
    assumed = [x.get("id") for x in live if source(x).get("status") not in ("traced", "partial")]
    unchecked = [x.get("id") for x in live if (x.get("geometry_check") or {}).get("status") != "ok"]
    items = [item("components_from_drawings", not assumed, dict(count=len(assumed), ids=assumed[:20]) if assumed else f"{len(live)} 个都来自图纸", [],
                  "装上的构件个个来自图纸（句柄核对无误，或个别数是假设）；纯假设的、句柄没核上的构件不能放进这一级"),
             item("components_cross_checked", bool(live) and not unchecked, dict(count=len(unchecked), ids=unchecked[:20]) if unchecked else f"{len(live)} 个都互核过", [],
                  "装上的构件个个和图纸互核过（打开图纸、量图元的落点）")]
    if reads:                                       # 给了读图目录：它说的就得是定级的这个船壳、装配打开的那套图；对不上就是混了别的运行的证据
        shas = {v.get("sha256") for v in (asm.rec.get("drawings") or {}).values() if isinstance(v, dict)}
        off = [r.drawing.get("file") for r in reads if r.hull_sha != hull.sha or r.drawing.get("sha256") not in shas]
        items.append(item("reads_on_same_basis", not off, off or f"{len(reads)} 个读图目录都在", "给了就要在",
                          "给了读图目录时，个个用的船壳就是定级的这个（按指纹）、读的图就是装配时打开的那一张：对不上说明混了别的运行的证据"))
    if reads:                                       # 给了读图目录：读图时图和船壳对不上，装配就不算“和图纸证据一致”
        off_hull = [r.drawing.get("file") for r in reads if set(weak_kinds(r.rec.get("weak"))) & set(HULL_DISAGREE)]
        items.append(item("reads_agree_with_hull", not off_hull, off_hull or f"{len(reads)} 个读图目录都对得上", [],
                          "读布置图时按肋距文字算的比例、俯视图的长度和船壳对得上（相差 3% 以内）；差多少写在这份读图回执的 weak 里"))
    return items


def shared_basis(hull, asm):
    """三类共用的是不是同一个船壳、同一套坐标、同一副主尺度。返回（各项，证据）。"""
    h = asm.rec.get("hull") or {}
    s = (hull.rec.get("summary") or {}).get("size_m") or {}
    mine, theirs = [s.get("length"), s.get("breadth"), s.get("height")], h.get("size_m") or []
    same_size = len(theirs) == 3 and all(is_number(a) and is_number(b) and abs(a - b) <= 1e-3 for a, b in zip(theirs, mine))
    items = [item("same_hull", h.get("sha256") == hull.sha, str(h.get("sha256"))[:12], hull.sha[:12], "装配用的船壳就是要定级的这个 hull.glb"),
             item("same_coordinates", isinstance(hull.contract, dict) and hull.contract == h.get("coordinates"),
                  "同一套坐标契约" if hull.contract == h.get("coordinates") else "两边的坐标契约不一样", "同一套坐标契约",
                  "船体坐标：x 向首、y 向左舷、z 自基线向上，米"),
             item("same_size", same_size, theirs, [round(v, 4) if isinstance(v, (int, float)) else v for v in mine], "装配回执里船壳的主尺度和型线图路径量的一样")]
    evidence = dict(drawings={k: dict(file=v.get("file"), sha256=v.get("sha256")) for k, v in (asm.rec.get("drawings") or {}).items() if isinstance(v, dict)},
                    plan=dict(file=(asm.rec.get("plan") or {}).get("file"), sha256=(asm.rec.get("plan") or {}).get("sha256")))
    return items, evidence


def measured(q, section, key):
    """质量报告里一项本该是“非负有限数”的误差：返回（状态, 值）。状态 ok / missing_section / missing / malformed。
    没写参考数据（整节没有、这一项没写）和写了可不成数（NaN/Infinity/负数/布尔/别的类型）分开说，两种都不过。"""
    sec = q.get(section)
    if not isinstance(sec, dict):
        return "missing_section", None
    if key not in sec:
        return "missing", None
    v = sec.get(key)
    return ("ok", v) if is_number(v) and v >= 0 else ("malformed", v)


def measured_item(name, q, section, key, limit, base_note):
    status, v = measured(q, section, key)
    note = base_note + {"missing_section": "；quality.json 里没有这一节：没有可比的数，不能算过",
                        "missing": "；quality.json 里没写这个数，不能算过",
                        "malformed": "；给的数不是非负的有限数（NaN/Infinity、负数、布尔、别的类型都不行），不能算过",
                        "ok": ""}[status]
    return item(name, status == "ok" and within(v, limit), v, limit, note)


def gate_scientific(hull, g):
    b = hull.q.get("横剖线图剖面") or {}
    l = hull.q.get("留一法") or {}
    c = hull.q.get("图线落在模型上") or {}
    values, malformed = [], []                        # 排水体积：没有可用的比较值是“未比较”（过；图上没写或质量报告里没有这一项都算），写了可不成数是证据坏（不过）
    if isinstance(hull.q.get("排水体积"), dict):
        for k, v in hull.q["排水体积"].items():
            if not isinstance(v, dict):
                malformed.append(k)
                continue
            x = v.get("差百分比")
            if x is None:
                continue
            values.append(abs(x)) if is_number(x) else malformed.append(k)
    worst = max(values, default=None)
    kinds = weak_kinds(hull.rec.get("weak"))
    blocking = [k for k in kinds if k not in g["allowed_weak"]]
    items = [
        measured_item("table_vs_mesh_mean", hull.q, "型值表_对网格", "平均毫米", g["table_mean_mm"], "毫米；型值表印着的数对模型，平均"),
        measured_item("table_vs_mesh_max", hull.q, "型值表_对网格", "最大毫米", g["table_max_mm"], "毫米；同上，最大"),
        measured_item("body_sections_mean", hull.q, "横剖线图剖面", "平均毫米", g["section_mean_mm"],
                      "毫米；横剖线图里画了的剖面对模型，平均（没有画了的剖面可比也算不过）"),
        measured_item("loo_mean", hull.q, "留一法", "平均毫米", g["loo_mean_mm"], "毫米；留一法的平均：去掉一个剖面、拿其余的拼出它，对画的那条"),
        item("displacement_vs_drawing", not malformed and (worst is None or worst <= g["displacement_pct"]),
             dict(count=len(malformed), ids=malformed[:20]) if malformed else None if worst is None else round(worst, 4), g["displacement_pct"],
             "图上写了排水量，可质量报告里这些载重情况的差百分比不成数（NaN/Infinity、布尔、别的类型都不行），不能装作没写" if malformed
             else "本次质量报告没有可用的排水量对图比较结果，未比较" if worst is None else "%；各载重情况的排水体积对图上写的数，取最差的一个（按水密度 1.000 t/m³ 将模型浸没体积换算为质量再比，比较结果仅在此假设下成立）"),
        item("no_blocking_weak", not blocking, blocking, [], "弱项里只能有允许带着假设的那几种；没见过的弱项也算卡"),
    ]
    report = dict(body_sections_max_mm=b.get("最大毫米"), body_sections_within_10mm=b.get("不到10毫米的剖面"), body_sections_drawn=b.get("剖面条数"),
                  loo_max_mm=l.get("最大毫米"), loo_within_10mm=l.get("不到10毫米的剖面"),
                  curves_on_model={k: c.get(k) for k in ("线数", "最远不到20毫米的线", "全部线里最远毫米")},
                  allowed_weak_present=[k for k in kinds if k in g["allowed_weak"]])
    return items, report


def gate_structure(hull, asm, reads, sci_passed, basis_passed):
    members = [x for x in asm.index if x.get("class") in STRUCTURAL]
    live = [x for x in members if x.get("built") and x.get("installed")]
    not_built = [x.get("id") for x in members if not x.get("built")]
    traced = [x for x in live if source(x).get("status") == "traced" and not source(x).get("assumed_fields")]
    thick = [x.get("id") for x in live if "thickness" in (source(x).get("assumed_fields") or {})]
    checked = [x for x in live if (x.get("geometry_check") or {}).get("status") == "ok"]
    unresolved = asm.rec.get("unresolved_notes") or []
    shas = {v.get("sha256") for v in (asm.rec.get("drawings") or {}).values() if isinstance(v, dict)}
    off_basis = [r.drawing.get("file") for r in reads if r.hull_sha != hull.sha or r.drawing.get("sha256") not in shas]
    approved = hull.rec.get("engineering_approved") is True and asm.rec.get("engineering_approved") is True
    return [
        item("scientific_gate_passed", sci_passed, "过" if sci_passed else "没过", "要过", "结构功能建立在科学几何之上"),
        item("shared_basis_passed", basis_passed, "过" if basis_passed else "没过", "要过", "装配和船壳是同一个船壳、同一套坐标"),
        item("structural_members_present", bool(live), len(live), "至少 1 个", "甲板、板、舱壁、加强筋：建出来并且装上的"),
        item("structural_members_all_built", not not_built, dict(count=len(not_built), ids=not_built[:20]) if not_built else "都建了", [], "布置表里的结构件没有建不出来的"),
        item("structural_members_traced", bool(live) and len(traced) == len(live),
             f"{len(traced)}/{len(live)}" if len(traced) == len(live) else dict(ok=len(traced), total=len(live), not_traced=[x.get("id") for x in live if x not in traced][:20]),
             "全部", "个个来自图纸、句柄核对无误，没有假设项；没过的列出前 20 个"),
        item("thickness_from_drawing", not thick, dict(count=len(thick), ids=thick[:20]) if thick else "没有假设的板厚", [],
             "板厚不能是假设：图上有标注、人看过，并把 thickness 从 assumed_fields 里去掉。工具不比标注里的数和板厚是不是一致，这个数要人核"),
        item("structural_members_cross_checked", bool(live) and len(checked) == len(live),
             f"{len(checked)}/{len(live)}" if len(checked) == len(live) else dict(ok=len(checked), total=len(live), unchecked=[x.get("id") for x in live if x not in checked][:20]),
             "全部", "个个和图纸互核过（打开图纸、量图元的落点）；没过的列出前 20 个"),
        item("no_unresolved_notes", not unresolved, len(unresolved), 0, "没有说不清拦谁的安装文字"),
        item("reads_on_same_basis", bool(reads) and not off_basis, off_basis or f"{len(reads)} 个读图目录都在",
             "给了读图目录，而且个个都在", "每个读图目录用的船壳就是定级的这个，读的那张图就是装配时打开的那一张（按指纹）"),
        item("independent_acceptance_on_record", False, "没有", "要有", "这个工具不读、也不代替独立验收；独立验收由独立方冻结条件后进行，记录不在这里"),
        item("engineering_approved", approved, approved, True, "所有输出的 engineering_approved 都是 false：工程计算、事故定量、实船物理计算的权限现在不放行"),
    ]


def level_of(display_items, scientific_items):
    """视觉展示的各项都过是“视觉展示”，科学几何的各项也都过是“科学几何”；视觉展示都不过是不放行。"""
    if not all(x["passed"] for x in display_items):
        return "none"
    return "scientific" if all(x["passed"] for x in scientific_items) else "display"


def grade(hull, asm, reads, gates):
    inv = assumptions(hull, reads, asm)
    disp, sci, report = gate_display(hull), *gate_scientific(hull, gates)
    hull_level = level_of(disp, sci)                 # 船壳自己能到哪一级：没有结构功能这一说
    classes, asm_level = dict(display=list(disp), scientific=list(sci), structure=None), None
    basis, basis_evidence, basis_passed = [], {}, None
    if asm is not None:                              # 船壳＋装配：三类都要在船壳之上再过装配的各项
        disp_a = gate_assembly_display(asm)
        basis, basis_evidence = shared_basis(hull, asm)
        basis_passed = all(x["passed"] for x in basis)
        sci_a = gate_assembly_scientific(hull, asm, reads)
        sci_passed = hull_level == "scientific" and all(x["passed"] for x in sci_a)
        st = gate_structure(hull, asm, reads, sci_passed, basis_passed)
        asm_level = "none" if hull_level == "none" or not all(x["passed"] for x in disp_a + basis) else \
            "structure" if sci_passed and all(x["passed"] for x in st) else "scientific" if sci_passed else "display"
        classes = dict(display=disp + disp_a + basis, scientific=sci + sci_a, structure=st)
    level = asm_level if asm is not None else hull_level
    passed = dict(display=level != "none", scientific=level in ("scientific", "structure"), structure=None if asm is None else level == "structure")
    report["table_interpretation"] = hull.interpretation             # 型值表按候选解释读时：核验状态和逐项的数；没按候选解释读是 None
    comps = inv["assembly"]["components"] if inv["assembly"] else []
    live = [c for c in comps if c["built"] and c["installed"]]
    res = dict(schema=GATES["schema"], gates_used=gates, level=level, level_name=LEVEL_NAME[level], passed=passed, classes=classes, report=report,
               shared_basis=dict(checked=asm is not None, passed=basis_passed if asm is not None else None, evidence=basis_evidence),
               assumptions_count=dict(hull=len(inv["hull"]["assumptions"]), hull_weak=len(inv["hull"]["weak"]), reads=len(reads),
                                      assembly=len(inv["assembly"]["assumptions"]) if inv["assembly"] else 0,
                                      components=len(comps), installed=len(live),
                                      installed_not_traced=sum(1 for c in live if c["status"] != "traced"),
                                      unresolved_notes=len(inv["assembly"]["unresolved_notes"]) if inv["assembly"] else 0),
               assets=dict(hull=dict(file=hull.file.name, sha256=hull.sha, coordinates=hull.contract, size_m=(hull.rec.get("summary") or {}).get("size_m"),
                                     level=hull_level, level_name=LEVEL_NAME[hull_level], mesh_recheck=hull.facts),
                            assembly=None if asm is None else dict(file=asm.file.name, sha256=asm.sha, coordinates=asm.contract,
                                                                  nodes=(asm.rec.get("asset") or {}).get("nodes"), level=asm_level, level_name=LEVEL_NAME[asm_level])),
               evidence=dict(hull=hull.files, assembly=asm.files if asm is not None else None, reads=[r.files for r in reads]),
               hull_drawing=hull.rec.get("source"),
               engineering_approved=False, formal_calculation_authorized=False,
               notice="研究模型。所有输出的 engineering_approved、formal_calculation_authorized 都是 false；科学几何的数字是流程自己量自己的，"
                      "不是独立验收；网格的封闭、干净、一整块由定级工具从模型文件字节独立重测过（assets.hull.mesh_recheck）；"
                      "假设逐条在 assumptions.json 里。")
    return res, inv


def cell(v):
    return json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else "—" if v is None else str(v)


SHOWN = 5                     # 表里带构件编号的实测值最多列几个编号；整份清单在 grading.json 里
LIST_NAME = dict(not_traced="不是来自图纸的", unchecked="没互核过的")


def shown(v, base=cell, ids=SHOWN):
    """一个实测值写成给人看的一句话（定级表、交付说明里用；结构化的原值仍在 grading.json 里）。
    带构件编号清单的三种写法——{"count", "ids"}、{"ok", "total", "not_traced"}、{"ok", "total", "unchecked"}——写成
    “67 个：A、B、C 等（前 20 个见 grading.json）”；别的扁平字典按“键 值”并排；空清单写“没有”；其余交给 base。"""
    if isinstance(v, dict):
        if {"count", "ids"} <= set(v) and isinstance(v["ids"], list):
            more = v["count"] > len(v["ids"])
            return f"{v['count']} 个" + (f"：{'、'.join(map(str, v['ids'][:ids]))}{' 等' if len(v['ids']) > ids else ''}" if v["ids"] else "") \
                + (f"（前 {len(v['ids'])} 个见 grading.json）" if more else "")
        lists = [k for k in v if isinstance(v[k], list)]
        if {"ok", "total"} <= set(v) and len(lists) == 1:
            xs, miss = v[lists[0]], v["total"] - v["ok"]
            tail = f"（{LIST_NAME.get(lists[0], lists[0])}共 {miss} 个，前 {len(xs)} 个见 grading.json）" if miss > len(xs) else ""
            return f"{v['ok']}/{v['total']}：{'、'.join(map(str, xs[:ids]))}{' 等' if len(xs) > ids else ''}{tail}" if xs else f"{v['ok']}/{v['total']}"
        if v and all(not isinstance(x, (dict, list)) for x in v.values()):
            return "，".join(f"{k} {base(x)}" for k, x in v.items())
    if isinstance(v, list):
        return "、".join(base(x) for x in v) if v else "没有"
    return base(v)


def md(res):
    whole = "整套" if res["assets"]["assembly"] is not None else ""
    L = ["# 按用途定级", "", f"**{whole}能交付到的一级：{res['level_name']}**", ""]
    if res["assets"]["assembly"] is not None:
        L += ["| 部分 | 能交付到的一级 |", "|---|---|",
              f"| 船壳（`{res['assets']['hull']['file']}`） | {res['assets']['hull']['level_name']} |",
              f"| 船壳＋装配（`{res['assets']['assembly']['file']}`） | {res['assets']['assembly']['level_name']} |", "",
              "船壳和装配分开说：船壳自己到了科学几何，装配里的构件没到，就不把整套说成科学几何。", ""]
    L += ["| 用途（整套） | 过没过 | 没过的项 |", "|---|---|---|"]
    for k in ("display", "scientific", "structure"):
        its = res["classes"].get(k)
        if its is None:
            L.append(f"| {CLASS_NAME[k]} | 没评 | 没有给装配的运行目录 |")
            continue
        failed = [ITEM_NAME[x["name"]] for x in its if not x["passed"]]
        L.append(f"| {CLASS_NAME[k]} | {'过' if res['passed'][k] else '没过'} | {', '.join(failed) or '—'} |")
    L += ["", res["notice"], ""]
    for k in ("display", "scientific", "structure"):
        its = res["classes"].get(k)
        if its is None:
            continue
        L += [f"## {CLASS_NAME[k]}", "", "| 项 | 过没过 | 实测 | 门槛 | 说明 |", "|---|---|---|---|---|"]
        L += [f"| {ITEM_NAME[x['name']]}（`{x['name']}`） | {'过' if x['passed'] else '**没过**'} | {shown(x['actual']).replace('|', '/')} | {cell(x['limit'])} | {x['note']} |" for x in its]
        L.append("")
    r = res["report"]
    L += ["## 只报不卡的数字（科学几何）", "",
          "| 剖面对模型，最大 | 剖面不到 10 毫米 | 留一法，最大 | 留一法不到 10 毫米 | 图线落在模型上不到 20 毫米 | 图线最远 | 允许带着的弱项 |", "|---|---|---|---|---|---|---|",
          f"| {cell(r['body_sections_max_mm'])} 毫米 | {cell(r['body_sections_within_10mm'])} | {cell(r['loo_max_mm'])} 毫米 | {cell(r['loo_within_10mm'])} | "
          f"{cell(r['curves_on_model'].get('最远不到20毫米的线'))} / {cell(r['curves_on_model'].get('线数'))} | {cell(r['curves_on_model'].get('全部线里最远毫米'))} 毫米 | {', '.join(r['allowed_weak_present']) or '—'} |", ""]
    c = res["assumptions_count"]
    L += ["## 假设清单", "",
          f"船壳的假设 {c['hull']} 条、弱项 {c['hull_weak']} 条；读图目录 {c['reads']} 个；装配的假设 {c['assembly']} 条；"
          f"装上的构件 {c['installed']} 个，其中不是“来自图纸且句柄核对无误”的 {c['installed_not_traced']} 个；说不清拦谁的说明 {c['unresolved_notes']} 条。逐条在 `assumptions.json`。", ""]
    return "\n".join(L) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description="按用途定级：视觉展示、科学几何、结构功能各过一道门禁", formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--hull", type=Path, required=True, help="型线图路径的运行目录（hull.glb、receipt.json、quality.json）")
    p.add_argument("--assembly", type=Path, help="布置表路径的运行目录（assembly.glb、receipt.json、assembly-report.json、assembly-index.json）")
    p.add_argument("--read", type=Path, action="append", default=[], help="读布置图的运行目录（receipt.json），可以给多个：结构功能的门禁要它核图和船壳对不对得上")
    p.add_argument("--out", type=Path, required=True, help="输出目录（必须是新目录，并且在输入目录以外）")
    p.add_argument("--require", default="scientific", choices=("display", "scientific", "structure", "none"),
                   help="要求达到哪一类：没达到退出码 10（缺省 scientific：只能看的结果算“部分”；structure 要给 --assembly；none 只定级不卡）")
    p.add_argument("--gates", default=None, help="科学几何那一道的门槛（JSON 对象），只换给出的那几项；用了哪一组记在输出里")
    a = p.parse_args(argv)
    if a.require == "structure" and not a.assembly:
        p.error("--require structure 要给 --assembly")
    out = a.out.resolve()
    inputs = [x.resolve() for x in (a.hull, a.assembly, *a.read) if x]
    if any(out.is_relative_to(d) or d.is_relative_to(out) for d in inputs):
        p.error("输出目录必须在输入目录以外")
    gates = dict(GATES["scientific"])
    if a.gates:
        try:
            given = json.loads(a.gates)
            unknown = sorted(set(given) - set(gates))
            if not isinstance(given, dict) or unknown:
                raise ValueError("不是 JSON 对象" if not isinstance(given, dict) else f"没有这些门槛：{', '.join(unknown)}")
            gates.update(given)
        except ValueError as exc:
            p.error(f"--gates 不合规矩：{exc}")                     # 参数的问题在建输出目录以前就报，不留空目录
    try:
        out.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        p.error(f"输出目录必须是新的：{exc}")
    try:
        hull, asm = Hull(a.hull), Assembly(a.assembly) if a.assembly else None
        reads = [Read(d) for d in a.read]
        res, inv = grade(hull, asm, reads, gates)
    except (OSError, ValueError, KeyError, TypeError) as exc:              # 输入的问题：留下回执
        rec = dict(schema=GATES["schema"], status="blocked", error=dict(type=type(exc).__name__, message=str(exc)))
        (out / "grading.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1, allow_nan=False) + "\n", encoding="utf-8")
        print(json.dumps(dict(status="blocked", exit=EXIT["blocked"], error=rec["error"]), ensure_ascii=False))
        return EXIT["blocked"]
    except Exception:                                                      # noqa: BLE001 —— 失败也留下现场
        (out / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        print(json.dumps(dict(status="failed", exit=EXIT["failed"]), ensure_ascii=False))
        return EXIT["failed"]
    status = "complete" if a.require == "none" or res["passed"][a.require] else "partial"
    res["status"], res["exit"] = status, EXIT[status]
    for name, obj in (("grading.json", res), ("assumptions.json", inv)):
        (out / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    (out / "grading.md").write_text(md(res), encoding="utf-8")
    sums = [f"{dig}  {role}/{name}" for role in ("hull", "assembly") for name, dig in (res["evidence"][role] or {}).items()]
    sums += [f"{dig}  read_{i}/{name}" for i, files in enumerate(res["evidence"]["reads"], 1) for name, dig in files.items()]
    sums += [f"{sha256(out / name)}  {name}" for name in ("grading.json", "assumptions.json", "grading.md")]
    (out / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    print(json.dumps(dict(status=status, exit=EXIT[status], level=res["level"], level_name=res["level_name"], passed=res["passed"]), ensure_ascii=False))
    return EXIT[status]


if __name__ == "__main__":
    raise SystemExit(main())
