"""从 CAD 读出安装命题、作用对象和工程状态。只为有据的合成研究装配提供准入信息。"""
from collections import defaultdict
import math
import re

from ezdxf.math import Matrix44
from ezdxf.lldxf.encoding import decode_dxf_unicode, decode_mif_to_unicode

from s2lib import cad
from s4lib.annotations import LayoutIndex
from s4lib.notes import normalized
from s4_structure import PART, views

# 正向资格只来自明确指明构件与船轴、经审核引用的装配命题。
KEY = r"[A-Za-z][A-Za-z0-9_.-]*"
GLOBAL_INSTALL = re.compile(rf"INSTALL ({KEY}) IN VESSEL FRAME", re.I)
CHINESE_INSTALL = re.compile(rf"(?:确认|允许|应)?(?:将)?\s*({KEY})\s*(?:安装|装配)(?:于|到|在)\s*(?:统一)?(?:船体|全船)坐标系(?:中)?", re.I)
DRAWING_REVISION = re.compile(r"(?:DRAWING\s+)?REV(?:ISION)?\.?\s*[:=：]?\s*([A-Z0-9_.-]+)|(?:图纸版本|版次|修订号?|版本号?)\s*[:=：]?\s*([A-Z0-9_.-]+)", re.I)
ID_TOKEN = re.compile(r"(?<![A-Za-z0-9_.-])([A-Za-z][A-Za-z0-9_.-]*[0-9][A-Za-z0-9_.-]*)(?![A-Za-z0-9_.-])")
INSTALL_ACTION = re.compile(r"\b(?:install\w*|mount(?:ed|ing)?|assembl(?:e|ed|y|ing)|fit(?:ted|ting)?)\b|安装|装配|装船|装设|装上", re.I)
NEG = re.compile(r"\b(?:not|no|never|without|prohibit\w*|forbid\w*|forbidden|exclude\w*)\b|禁止|不得|不应|不予|不允许|取消|严禁|不能|切勿|勿装|不装|不安装|未安装|不参与", re.I)
REMOVE = re.compile(r"\b(?:remove[ds]?|removal|dismantl\w*|demol\w*|decommission\w*)\b|待拆|拆卸|拆除|拆掉|已拆|移除|拆去", re.I)
ALTERNATIVE = re.compile(r"\b(?:alternat(?:e|ive)s?|optional|option(?:s)?|superseded|obsolete|proposed|tentative|provisional)\b|备选|替代|可选|候选|废弃|作废|另案|暂定|待定|预留|备用", re.I)
LOCAL = re.compile(r"\b(?:local|detail|inset|section)\b|局部|详图|仅限.*?视图|剖面", re.I)
GLOBAL = re.compile(r"\b(?:global|vessel frame|shipwide|all (?:parts|components|structures)|entire ship)\b|全船|船体坐标系|统一坐标|所有构件|全部构件", re.I)
# 说明和尺寸属于不同命题类型；必须完整匹配，句中另有工程约束时不能凭前缀忽略。
WORKMANSHIP = re.compile(r"(?:REMOVE (?:ALL )?(?:BURRS|DUST|DIRT|PROTECTIVE FILM)|(?:去除|清除|移除)毛刺)(?:\s+(?:BEFORE|AFTER) INSTALLATION|，?安装前)?[.!。]?", re.I)
METRIC_NOTE = re.compile(r"(?:INSTALLATION|MOUNTING|安装)(?:\s*(?:CLEARANCE|HEIGHT|TORQUE|TOLERANCE|间隙|高度|扭矩|公差))\s*[:=：]?\s*[-+.\d]+\s*(?:mm|m|Nm|毫米|米)?[.。]?", re.I)
DOCUMENT_REFERENCE = re.compile(r"(?:DRAWING ID|REF|图号|参见|详见)\s*[:=：]?\s*([A-Za-z0-9_.-]+)(?:\s+(?:REV\.?|版次)\s*[:=]?\s*([A-Za-z0-9_.-]+))?",re.I)


# An explicit denial of a prohibition is a neutral statement. Conditions, extra clauses,
# and ambiguous negations never gain a positive installation disposition here.
NO_RESTRICTION = re.compile(
    rf"(?:installation of {KEY} is not (?:forbidden|prohibited)|"
    rf"(?:并未|没有)禁止(?:安装|装配)\s*{KEY})[.。]?", re.I)
DEFER_PLACEMENT = re.compile(
    r"暂缓(?:就位|安装|装配)|缓装|暂停吊装|\b(?:withhold|defer|postpone)\s+(?:placement|fitting|installation)\b",
    re.I)


def explicit_install(text):
    literal = normalized(text).strip().rstrip("。.")
    return GLOBAL_INSTALL.fullmatch(literal) or CHINESE_INSTALL.fullmatch(literal)


def role_of(text):
    if explicit_install(text):
        return "positive"
    if WORKMANSHIP.fullmatch(text) or METRIC_NOTE.fullmatch(text) or NO_RESTRICTION.fullmatch(text):
        return "informative"
    if DEFER_PLACEMENT.search(text):
        return "pending_installation"
    if REMOVE.search(text):
        return "removal"
    if ALTERNATIVE.search(text):
        return "alternative"
    if INSTALL_ACTION.search(text):
        if re.search(r"\b(?:is|was|currently) not (?:installed|mounted)\b|尚未安装|未安装|未装配", text, re.I):
            return "not_installed"
        if NEG.search(text):
            return "prohibited"
        if LOCAL.search(text):
            return "local_only"
        return "unresolved_installation"
    if NEG.search(text) and (LOCAL.search(text) or GLOBAL.search(text)):
        return "restricted_scope"
    if LOCAL.search(text) and re.search(r"\bonly\b|仅|只限",text,re.I):
        return "local_only"
    return None


def target_names(text, known):
    identifiers = re.sub(r"(?:\b(?:REV(?:ISION)?|SHEET)|版次|图号)\s*[:=#]?\s*[A-Za-z0-9_.-]+", "", text, flags=re.I)
    names = set(ID_TOKEN.findall(identifiers))
    names.update(key for key in known if re.search(r"(?<![a-zA-Z0-9_.-])" + re.escape(key)
                                                  + r"(?![a-zA-Z0-9_.-])", identifiers, re.I))
    return {key.casefold() for key in names}


def is_geometry_fact(text):
    # Component declarations consumed by the legacy readers, never installation permission.
    return bool(PART.fullmatch(text) or re.fullmatch(r"EQUIPMENT\s+\S+(?:\s+\w+(?:\s+[A-Za-z_]+=[-+.\d]+)+)?", text)
                or text.upper() in {"FULL MOULDED HULL", "FLAT CLOSURES"}
                or DOCUMENT_REFERENCE.fullmatch(text) or DRAWING_REVISION.fullmatch(text))


def instance_attributes(doc):
    """Yield attached ATTRIB values from reachable INSERTs, retaining native handles.

    ezdxf stores an ATTRIB insertion point in its owner's layout coordinates.
    Apply outer block transforms only; the owning INSERT transform was already
    applied when the attribute was written. Virtual MINSERT copies lose handles.
    """
    def walk(layout, layout_name, outer, path, ancestry):
        for ref in layout.query("INSERT"):
            block = ref.block()
            if block is None or ref.dxf.name in ancestry or len(ancestry) >= 32:
                raise ValueError("块实例未完整解析，安装约束需人工核查")
            instances = ref.multi_insert() if ref.mcount > 1 else (ref,)
            for i, instance in enumerate(instances):
                token = f"{ref.dxf.handle}[{i}]" if ref.mcount > 1 else ref.dxf.handle
                prefix = (*path, token)
                for original, attribute in zip(ref.attribs, instance.attribs, strict=True):
                    if attribute.has_embedded_mtext_entity:
                        text_entity = attribute.virtual_mtext_entity()
                        anchor = text_entity.dxf.insert
                        height = text_entity.dxf.char_height
                        angle = text_entity.get_rotation()
                    else:
                        text_entity = attribute
                        _, point, _ = attribute.get_placement()
                        anchor = attribute.ocs().to_wcs(point)
                        height = attribute.dxf.height
                        angle = attribute.dxf.get("rotation", 0)
                    raw = decode_mif_to_unicode(decode_dxf_unicode(text_entity.plain_text()))
                    radians = math.radians(angle)
                    yield dict(text=raw, handle=original.dxf.handle,
                               instance="/".join((*prefix, original.dxf.handle)), layout=layout_name,
                               p=cad.xyz(outer.transform(anchor)),
                               baseline=cad.xyz(outer.transform_direction((math.cos(radians), math.sin(radians), 0))),
                               height=height * outer.transform_direction((0, 1, 0)).magnitude,
                               attribute_tag=original.dxf.tag)
                yield from walk(block, layout_name, instance.matrix44() @ outer,
                                prefix, ancestry | {ref.dxf.name})

    for layout in doc.layouts:
        yield from walk(layout, layout.name, Matrix44(), (), set())


def neutral_component_fact(text, names):
    """Accept a standalone component label or a complete, bounded dimension statement."""
    number = r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)"
    for name in names:
        identifier = re.escape(name)
        quantity = r"(?:高度|标高|长度|宽度|厚度|尺寸|ELEVATION|HEIGHT|LENGTH|WIDTH|THICKNESS|DIMENSIONS?)"
        unit = r"(?:毫米|厘米|米|mm|cm|m|metres?|meters?|millimet(?:er|re)s?)"
        if re.fullmatch(rf"{identifier}\s*(?:(?:标注|所示)?{quantity}\s*(?:采用|单位(?:为)?|以)\s*{unit}(?:计)?|{quantity}\s+(?:IN|SHOWN IN|UNITS?\s*[:=])\s*{unit})", text, re.I):
            return True
        if re.fullmatch(rf"(?:{identifier}|(?:PART ID|COMPONENT ID|构件编号)\s*[:=：]\s*{identifier})", text, re.I):
            return True
        if re.fullmatch(rf"{identifier}\s+(?:THICKNESS|LENGTH|WIDTH|HEIGHT|厚度|长度|宽度|高度)\s*[:=：]?\s*{number}\s*(?:mm|cm|m|毫米|米)", text, re.I):
            return True
    return False


def collect(request, docs, refs):
    review = request["review"]
    sheets = {}
    declared = {"hull"}
    requested = {"hull"}
    outline_owners = defaultdict(set)
    declarations = []
    for filename, doc in docs.items():
        source_refs = [dict(r, evidence_id=k) for k,r in refs.items() if r["file"] == filename]
        if not source_refs or len({r["source_sha256"] for r in source_refs}) != 1:
            raise ValueError("安装证据的原件摘要不完整")
        source = source_refs[0]["source_sha256"]
        data = cad.read(doc)
        data["texts"].extend(instance_attributes(doc))
        rows = views([dict(cad=doc, data=data, sha256=source)])
        for row in rows:
            key = row["id"].casefold()
            declared.add(key)
            declarations.append(dict(file=filename, source_sha256=source, id=row["id"],
                                     handle=row["part_handle"], outline=row.get("outline_handle")))
            if row.get("outline_handle"):
                outline_owners[filename,row["outline_handle"]].add(key)
        for t in data["texts"]:
            words = t["text"].split()
            if t["layout"] == "Model" and len(words)>=2 and words[0]=="EQUIPMENT":
                declared.add(words[1].casefold())
                requested.add(words[1].casefold())
            m = explicit_install(t["text"])
            if m:
                declared.add(m[1].casefold())
                requested.add(m[1].casefold())
        cite_ids = set(review["coordinate_frame"]["evidence_ids"])
        view_ids = {k for v in review["views"] if v["file"]==filename for k in v["evidence_ids"]}
        reviewed_handles = {h for r in source_refs if r["evidence_id"] in cite_ids & view_ids for h in r["handles"]}
        sheets[filename] = (source,data,reviewed_handles)
    notes, blocking, revisions = [], [], defaultdict(list)
    for filename, (source,data,reviewed_handles) in sheets.items():
        indices = {}
        annotated_instances = {leader["annotation"] for leader in data["leaders"] if leader.get("annotation")}
        for t in data["texts"]:
            text = normalized(t["text"]).strip()
            if not text:
                continue
            # 单独登记每行，约束不因标题或同一 MTEXT 中的普通说明而丢失。
            for clause in re.split(r"[;；\n]+",text):
                clause=clause.strip()
                if not clause:
                    continue
                rev = DRAWING_REVISION.fullmatch(clause)
                doc_link = DOCUMENT_REFERENCE.fullmatch(clause)
                if not rev and not doc_link:
                    rev = re.match(r"^(?:REV(?:ISION)?|版次|修订号?)\.?\s*[:=]?\s*([A-Za-z0-9_.-]+)\s*[:：]", clause, re.I)
                if rev or doc_link and doc_link[2]:
                    revision = next(x for x in rev.groups() if x) if rev else doc_link[2]
                    revisions[filename].append(dict(file=filename, source_sha256=source,
                        handle=t["handle"], text=clause, revision=revision.casefold(),
                        document=doc_link[1].casefold() if doc_link else None))
                semantic=role_of(clause)
                named=target_names(clause,declared)
                if not semantic:
                    named &= declared
                if not semantic:
                    if is_geometry_fact(clause) or (not named and t["instance"] not in annotated_instances):
                        continue
                    # Unknown disposition concerning a proposed component needs evidence even
                    # if a new wording isn't in the supported action vocabulary.
                    if neutral_component_fact(clause, named):
                        semantic="informative"
                    else:
                        semantic="unresolved_component_note"
                if semantic=="informative":
                    linked=[]
                else:
                    layout=t["layout"]
                    if layout not in indices:
                        indices[layout]=LayoutIndex([c for c in data["curves"] if c["layout"]==layout],
                            [l for l in data["leaders"] if l["layout"]==layout],
                            [a for a in data["arrowheads"] if a["layout"]==layout])
                    linked=indices[layout].trace(t)
                leader_targets={k for link in linked for h in link["target_instances"] for k in outline_owners[filename,h]}
                own=explicit_install(clause)
                if own: named={own[1].casefold()}
                actual=named | leader_targets
                mismatch=bool(named and leader_targets and named!=leader_targets)
                linked_unresolved=any(not link["target_instances"] or
                                      any(not outline_owners[filename,h] for h in link["target_instances"])
                                      for link in linked if link["method"] in {"native_leader","polyline_with_arrowhead"})
                scope="local" if LOCAL.search(clause) else "global" if GLOBAL.search(clause) else "component"
                reviewed=t["instance"] in reviewed_handles
                note=dict(file=filename, source_sha256=source, handle=t["handle"],instance=t["instance"],
                          layout=t["layout"],text=clause,kind=semantic,scope=scope,targets=sorted(actual),
                          name_targets=sorted(named),leader_targets=sorted(leader_targets),leaders=linked,
                          reviewed=reviewed, resolution="informative")
                if "attribute_tag" in t:
                    note["attribute_tag"] = t["attribute_tag"]
                touches=bool(actual & requested)
                if mismatch or linked_unresolved or len(leader_targets)>1:
                    note["resolution"]="ambiguous_target"
                elif semantic=="positive":
                    note["resolution"]="approved_positive" if reviewed and t["layout"]=="Model" and "/" not in t["instance"] else "unreviewed_positive"
                elif semantic!="informative":
                    if not actual or (linked and not leader_targets and not named):
                        note["resolution"]="unresolved_scope"
                    elif touches:
                        note["resolution"]="conflict_with_assembly"
                    else:
                        note["resolution"]="other_component"
                if note["resolution"] in {"ambiguous_target","unreviewed_positive","unresolved_scope","conflict_with_assembly"}:
                    blocking.append(note)
                notes.append(note)
    # Distinct revision labels alone on different drawings need a shared component or
    # a referenced drawing ID. Independent documents may legitimately have different revisions.
    for key in sorted(requested):
        owners={r["file"] for r in declarations if r["id"].casefold()==key}
        history=[v for name in sorted(owners) for v in revisions[name]]
        if len({r["revision"] for r in history})>1:
            note=dict(kind="revision_conflict",targets=[key],resolution="unresolved_revision",sources=history)
            notes.append(note)
            blocking.append(note)
    decisions = {}
    for key in sorted(requested):
        relevant = [n for n in notes if key in n.get("targets", []) or n["resolution"] in {"ambiguous_target","unresolved_scope"}]
        decisions[key] = dict(
            status="hold" if any(n in blocking for n in relevant) else "no_objection_from_notes",
            notes=[{k:n[k] for k in ("file","source_sha256","handle","instance","kind","resolution","sources") if k in n}
                   for n in relevant])
    return dict(protocol="mda-installation/2",component_constraint_decisions=decisions,proposed_components=sorted(requested),
                component_declarations=declarations,notes=notes,revisions=dict(revisions),
                blocking=blocking,decision="retain_local" if blocking else "eligible_for_datum_check")
