"""布置表里的每个构件、每条说明是哪来的：来自图纸（图名、句柄、原文——能对着打开的图纸核），还是假设（写明理由）。
另外把图纸和表里的安装文字分一遍类：否定、待定、拆除、备选的安装文字要拦住它说到的构件。判文字用原证据链里现成的判法
（installation_constraints 的 role_of、target_names），不另写一套；只有原判法归不了类的句子，再看是不是不带动作词的那类否定句
（kind_of）。"""
import re

import ezdxf

from installation_constraints import role_of, target_names
from linesplan.dxfio import clean_text, pick_bigfont
from s4lib.notes import normalized

BLOCKING = ("prohibited", "removal", "alternative", "pending_installation", "not_installed", "unresolved_installation", "restricted_scope")
KIND_NAME = dict(prohibited="禁止安装", removal="拆除", alternative="备选或替代", pending_installation="暂缓就位", not_installed="尚未安装",
                 unresolved_installation="说不清的安装文字", restricted_scope="限定范围的否定", positive="明确要求安装", informative="说明",
                 local_only="只在局部视图里", unclassified="与安装无关的文字")
STATUS_NAME = dict(traced="来自图纸（句柄核对无误）", traced_unchecked="号称来自图纸（图纸没打开，句柄没核）", partial="来自图纸（个别数是假设）",
                   assumed="假设", handles_not_found="号称来自图纸（句柄在图上找不到）", text_mismatch="号称来自图纸（原文对不上）")
# 原判法认的是带着“安装”一类动作词的句子（禁止安装 WINCH2、DO NOT INSTALL …）。布置说明里还有一类不带：否定的是一类构件，
# 不是哪个编号（“No transverse bulkheads are to be added in the hold”“敞舱内不得增设横舱壁”）。否定词、构件名、设置的动作三样都有才算；
# 技术要求一类的句子（“舱壁设计不得小于…”，没有设置的动作）不算。
_NEGATION = re.compile(r"禁止|不得|不应|不许|不允许|严禁|不能|不设|不装|不加|不增|无需|勿|\b(?:no|not|never|without|none|nor|forbid\w*|prohibit\w*)\b", re.I)
_MEMBER = re.compile(r"\b(?:bulkhead|deck|coaming|plate|platform|floor|girder|frame|stiffener|stringer|pillar|tank|compartment)s?\b"
                     r"|舱壁|甲板|围板|平台|内底|肋板|桁材|加强筋|纵骨|横梁|支柱|舱口|舱室", re.I)
_PUT_IN = re.compile(r"\b(?:add\w*|install\w*|mount\w*|provid\w*|erect\w*)\b|不设|不装|不加|不增|增设|加设|另设|新设|设置|加装|安装|装设|装配|配置|添设", re.I)


def _walk_texts(container, seen, blocks):
    """(句柄, 原始文字)：TEXT、MTEXT、块的属性文字；布局里插着的块，连块定义里的文字一起收（按句柄去重）。"""
    for e in container:
        t = e.dxftype()
        if t in ("TEXT", "MTEXT"):
            if e.dxf.handle not in seen:
                seen.add(e.dxf.handle)
                yield e.dxf.handle, e.dxf.text
        elif t == "INSERT":
            for a in e.attribs:
                if a.dxf.handle not in seen:
                    seen.add(a.dxf.handle)
                    yield a.dxf.handle, a.dxf.text
            blk = e.block()
            if blk is not None and blk.name not in blocks:
                yield from _walk_texts(blk, seen, blocks | {blk.name})


class Drawings:
    """打开过的图纸（DXF 文件）：{图名: 文档}。只用来核句柄、读文字；大字体转义按型线图读取器同一套办法解码。"""

    def __init__(self, pairs=()):
        self.docs, self.files, self.text, self.undecoded = {}, {}, {}, {}
        for pair in pairs or ():
            name, _, path = pair.partition("=")
            if not (name and path):
                raise ValueError("--drawing 要写成 图名=文件.dxf")
            if name in self.docs:
                raise ValueError(f"图纸名重复：{name}")
            try:
                doc = ezdxf.readfile(path)
            except (IOError, OSError) as exc:
                raise ValueError(f"{name}：图纸打不开（{exc}）") from None
            except ezdxf.DXFError as exc:
                raise ValueError(f"{name}：DXF 读不了（{exc}）") from None
            raw = {}
            for layout in doc.layouts:
                for handle, text in _walk_texts(layout, set(), set()):
                    raw[handle] = text
            bigfont = pick_bigfont(raw.values())
            self.docs[name], self.files[name] = doc, path
            self.text[name] = {h: clean_text(t, bigfont) for h, t in raw.items()}
            self.undecoded[name] = sum(1 for t in self.text[name].values() if "\\M+" in t)

    def entity(self, name, handle):
        """图上的一个实体：{"found": …}；找不到（或者指到的不是图上的实体）返回 None。文字实体带 text；尺寸标注带图上显示的文字和量得的数。"""
        doc = self.docs.get(name)
        if doc is None or not isinstance(handle, str) or not re.fullmatch(r"[0-9A-Fa-f]+", handle):
            return None
        e = doc.entitydb.get(handle)
        if e is None or not ezdxf.entities.is_graphic_entity(e):   # 图纸数据库里还有图层、线型、字典这些不是图上实体的东西，句柄指到它们不算
            return None
        out = dict(type=e.dxftype(), text=None)
        if e.dxftype() == "DIMENSION":
            blk = doc.blocks.get(e.dxf.get("geometry"))
            shown = [ve.plain_text() for ve in (blk if blk is not None else []) if ve.dxftype() in ("TEXT", "MTEXT")]
            try:
                meas = e.get_measurement()
            except Exception:
                meas = None
            out.update(text=" ".join(shown) or e.dxf.get("text", "") or (f"{meas:g}" if isinstance(meas, (int, float)) else None), measurement=meas)
        elif handle in self.text.get(name, {}):
            out["text"] = self.text[name][handle]
        return out

    def texts(self, name):
        """(句柄, 文字)。"""
        return self.text[name].items()


def _wanted(text):
    return [str(w) for w in (text if isinstance(text, list) else [text])] if text else []


def _checked(drawings, name, handles, want):
    """一张图上的句柄核对：在不在、是什么实体、文字对不对得上。status 是 ok，或者 traced_unchecked、handles_not_found、text_mismatch。"""
    checked = []
    for h in handles:
        e = drawings.entity(name, h)
        checked.append(dict(handle=h, **({"found": False} if e is None else dict(found=True, **e))))
    shown = [c["text"] or "" for c in checked if c["found"]] + [f"{c['measurement']:g}" for c in checked if c.get("measurement") is not None]
    mismatch = [w for w in want if not any(normalized(w) in normalized(t) for t in shown)]
    status = ("traced_unchecked" if name not in drawings.docs else "handles_not_found" if not all(c["found"] for c in checked)
              else "text_mismatch" if mismatch else "ok")
    return dict(drawing=name, entities=checked, text=want or None, text_not_found=mismatch or None, status=status)


def _handles(ident, where, name, handles):
    if not isinstance(name, str) or not name or not isinstance(handles, list) or not handles or not all(isinstance(h, str) for h in handles):
        raise ValueError(f"{ident}：{where}要写图名（drawing）和句柄（handles，字符串的列表）")


def provenance(item, drawings):
    """构件或说明的来源。source = {"drawing": 图名, "handles": [句柄…], "text"?: 原文（字符串或列表）} 是来自图纸；
    source = {"assumed": 理由} 是假设。另有 assumed_fields = {字段: 理由} 时，这个构件只有这几项是假设。
    source.more = [{drawing, handles, text?}] 是同一构件在别的图上的证据，照样核；source.text_only = [句柄…] 是只核文字、
    不量位置的句柄（引线标注一类），它们也要写在 handles 里。图纸打开了就逐个核句柄（在不在、是什么实体、文字对不对得上）；
    没打开的图只能记“没核”。写得不合规矩抛 ValueError。"""
    ident = str(item.get("id") or item.get("text", "")[:20])
    src = item.get("source")
    fields = item.get("assumed_fields") or {}
    if not isinstance(fields, dict) or not all(str(k).strip() and str(v).strip() for k, v in fields.items()):
        raise ValueError(f"{ident}：assumed_fields 要写成 {{字段: 理由}}，理由不能是空的")
    if not isinstance(src, dict) or not src:
        raise ValueError(f"{ident}：没写来源（来自图纸要写 drawing、handles；假设要写 assumed 和理由）")
    if "assumed" in src:
        if not str(src["assumed"]).strip():
            raise ValueError(f"{ident}：假设要写明理由")
        return dict(status="assumed", status_name=STATUS_NAME["assumed"], assumed=str(src["assumed"]), assumed_fields=fields,
                    drawing=None, entities=[], text=None, text_not_found=None, more=[], text_only=[])
    name, handles = src.get("drawing"), src.get("handles")
    _handles(ident, "来自图纸要写", name, handles)
    more = src.get("more")
    if more is not None and not isinstance(more, list):
        raise ValueError(f"{ident}：source.more 要写成列表，每一项是另一张图上的 {{drawing, handles, text?}}")
    checked = [_checked(drawings, name, handles, _wanted(src.get("text")))]
    for m in more or []:
        if not isinstance(m, dict) or m.get("drawing") == name:
            raise ValueError(f"{ident}：source.more 的每一项要写另一张图的图名（drawing）和句柄（handles）")
        _handles(ident, "source.more 里", m.get("drawing"), m.get("handles"))
        checked.append(_checked(drawings, m["drawing"], m["handles"], _wanted(m.get("text"))))
    text_only = src.get("text_only") or []
    if not isinstance(text_only, list) or not all(isinstance(h, str) and h in handles for h in text_only):
        raise ValueError(f"{ident}：source.text_only 要写成 handles 里有过的句柄的列表")
    rank = dict(ok=0, traced_unchecked=1, text_mismatch=2, handles_not_found=3)      # 哪张图上出的问题最重，整体就是那个状态
    worst = max(checked, key=lambda c: rank[c["status"]])
    status = worst["status"]
    if status == "ok":
        status = "partial" if fields else "traced"
    first = checked[0]
    return dict(status=status, status_name=STATUS_NAME[status], assumed=None, assumed_fields=fields, drawing=name, entities=first["entities"],
                text=first["text"], text_not_found=first["text_not_found"], more=checked[1:], text_only=text_only)


def _clauses(texts):
    for t in texts:
        for clause in re.split(r"[;；\n]+", normalized(str(t))):
            clause = clause.strip()
            if clause:
                yield clause


def kind_of(clause):
    """一句话的类别：先用原判法；归不了类的，再看是不是不带动作词的那类否定句（认成禁止安装）。"""
    return role_of(clause) or ("prohibited" if all(r.search(clause) for r in (_NEGATION, _MEMBER, _PUT_IN)) else None)


def classify(clause):
    kind = kind_of(clause) or "unclassified"
    return dict(clause=clause, kind=kind, kind_name=KIND_NAME[kind])


def notes_of(plan_notes, drawings):
    """表里的说明：文字直接给，或只给图纸句柄（文字从图上读）。逐句（按分号、换行拆）归类。"""
    out = []
    for item in plan_notes or []:
        if not isinstance(item, dict) or (item.get("targets") is not None and not (isinstance(item["targets"], list) and all(isinstance(t, str) for t in item["targets"]))):
            raise ValueError("说明要写成对象，targets 是构件 id 的列表")
        prov = provenance({**item, "id": item.get("id") or str(item.get("text") or item.get("source"))[:20],
                           "source": item.get("source") or {"assumed": "表里直接写的说明，没有对应图纸句柄"}}, drawings)
        texts = [c["text"] for c in prov["entities"] if c["found"] and c["text"]] + (prov["text"] or []) + [item["text"] for _ in [0] if item.get("text")]
        texts += [c["text"] for m in prov.get("more", []) for c in m["entities"] if c["found"] and c["text"]] + [t for m in prov.get("more", []) for t in (m["text"] or [])]
        for clause in _clauses(texts):
            out.append(dict(**classify(clause), targets=list(item.get("targets") or []), source=prov))
    return out


def scan(notes, components):
    """否定、待定、拆除、备选的安装文字说到了哪些构件：按构件 id 对（不分大小写），或说明里写明的 targets。
    返回 (每个构件被哪些说明拦住 {id: [说明]}, 说不到具体构件的这类说明)。
    构件的 id 是个普通的英文词（HOLD、DECK，没有数字也没有分隔符）时，说明里的同一个词不一定说的是它：照拦，那一行里记 plain_word_targets，要人核对。"""
    known = [c["id"] for c in components]
    hit, unresolved = {}, []
    for n in notes:
        if n["kind"] not in BLOCKING:
            continue
        explicit = {str(t).casefold() for t in n.get("targets") or []}
        names = explicit | target_names(n["clause"], known)
        ids = sorted(c["id"] for c in components if c["id"].casefold() in names)
        row = dict(clause=n["clause"], kind=n["kind"], kind_name=n["kind_name"], targets=ids, source=n.get("source"))
        plain = [i for i in ids if i.isascii() and i.isalpha() and len(i) > 1 and i.casefold() not in explicit]
        if plain:
            row["plain_word_targets"] = plain
        if ids:
            for i in ids:
                hit.setdefault(i, []).append(row)
        else:
            unresolved.append(row)
    return hit, unresolved


def scan_drawings(drawings):
    """打开的图上所有文字里，否定、待定、拆除、备选的安装句子（图名、句柄、原文、类别）。说到了哪个构件由 scan 去对。"""
    out = []
    for name in drawings.docs:
        for handle, t in drawings.texts(name):
            for clause in _clauses([t]):
                kind = kind_of(clause)
                if kind in BLOCKING:
                    out.append(dict(clause=clause, kind=kind, kind_name=KIND_NAME[kind], targets=[], source=dict(drawing=name, handles=[handle])))
    return out
