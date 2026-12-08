"""正投影共点检验。原图的名称与箭尖建立身份；文字位置不参与坐标计算。"""
from collections import Counter, defaultdict
import re

import numpy as np
from mda import FRAME, POLICY, compare_points
from . import alignment

AXES = "XYZ"
SCALE = {"M": (6, 1.0), "MM": (4, 0.001)}
LIMIT = POLICY["max_residual_m"]
KEY = r"[\w.-]+"
FIELDS = {
    "set": (r"DRAWING SET\s*:", rf"DRAWING SET\s*:\s*({KEY})"),
    "revision": (r"(?:REVISION|版次)\s*[:：]", rf"(?:REVISION|版次)\s*[:：]\s*({KEY})"),
    "frame": (r"FRAME\s*:", FRAME.pattern),
    "projection": (r"PROJECTION\s*:", r"PROJECTION\s*:\s*U=([+-][XYZ])\s+V=([+-][XYZ])"),
    "unit": (r"PAPER UNIT\s*:", r"PAPER UNIT\s*:\s*(M|MM)"),
    "scale": (r"PLOT SCALE\s*:", r"PLOT SCALE\s*:\s*(1\s*:\s*1)"),
}
MARK = re.compile(rf"(?:LANDMARK|同名控制特征)\s+({KEY})", re.I)


def observations(doc, inventory, data):
    """显式的单投影模型空间契约；其他图纸仍由自然标注和刻线提取器处理。"""
    layout = doc.modelspace()
    texts = [t for t in data["texts"] if t["layout"] == layout.name]
    sheet = dict(source_sha256=inventory["source_sha256"], dxf_sha256=inventory["dxf_sha256"],
                 layout=layout.name, fields={}, anchors=[], issues=[])
    if not any(MARK.fullmatch(t["text"].strip()) or t["text"].upper().startswith("PROJECTION:") for t in texts):
        sheet["issues"].append("no_explicitly_identified_projected_landmarks")
        return sheet
    for name, (prefix, pattern) in FIELDS.items():
        hits = [t for t in texts if re.match(prefix,t["text"].strip(),re.I)]
        match = re.fullmatch(pattern, hits[0]["text"].strip().upper()) if len(hits)==1 else None
        if not match or hits[0]["instance"] != hits[0]["handle"]:
            sheet["issues"].append("missing_ambiguous_or_unsupported_"+name)
            continue
        sheet["fields"][name] = dict(value=list(match.groups()), handle=hits[0]["handle"], text=hits[0]["text"])
    fields = sheet["fields"]
    if "unit" in fields and SCALE[fields["unit"]["value"][0]][0] != doc.units:
        sheet["issues"].append("paper_unit_header_disagreement")
    other_units = alignment.unit_declarations(texts)
    if "unit" in fields:
        conflicts = [u for u in other_units if u["unit"].upper() != fields["unit"]["value"][0]]
        if conflicts:
            sheet["unit_conflicts"] = conflicts
            sheet["issues"].append("conflicting_printed_units")
    scales = [item for item in alignment.dimension_annotations(texts)
              if item["kind"] == "paper_scale" and item["denominator"] != 1]
    if scales:
        sheet["scale_conflicts"] = scales
        sheet["issues"].append("conflicting_printed_scales")
    if "projection" in fields and len({a[1] for a in fields["projection"]["value"]}) != 2:
        sheet["issues"].append("duplicate_projection_axis")
    points = [(p.dxf.handle, np.array(p.dxf.location)) for p in layout.query("POINT")]
    leaders = defaultdict(list)
    for leader in data["leaders"]:
        if leader["layout"] == layout.name and leader["instance"] == leader["handle"]:
            leaders[leader.get("annotation")].append(leader)
    unit = SCALE[fields["unit"]["value"][0]][1] if "unit" in fields else None
    for label in texts:
        text = label["text"].strip()
        origin = text.upper()=="DATUM O"
        mark = MARK.fullmatch(text)
        if not origin and not mark:
            continue
        row = dict(id="O" if origin else mark[1].upper(), role="origin" if origin else "landmark",
                   label_handle=label["handle"],instance=label["instance"],status="unresolved")
        connected = leaders[label["instance"]]
        if (unit and len(connected) == 1 and connected[0].get("vertices")
                and label["instance"] == label["handle"]):
            tip = np.asarray(connected[0]["vertices"][0])
            matches = [(h,p) for h,p in points if np.linalg.norm(tip-p)*unit <= LIMIT]
            if len(matches)==1 and abs(matches[0][1][2])*unit<=LIMIT:
                h,p = matches[0]
                row.update(point_handle=h, leader_handle=connected[0]["handle"], paper_xy=p[:2].tolist(),
                           attachment_error_m=float(np.linalg.norm(tip-p)*unit),status="located")
        if row["status"]=="unresolved":
            sheet["issues"].append("missing_or_ambiguous_native_target:"+row["id"])
        sheet["anchors"].append(row)
    origins = [a for a in sheet["anchors"] if a["role"]=="origin"]
    if len(origins)!=1 or origins[0]["status"]!="located":
        sheet["issues"].append("missing_or_ambiguous_origin")
    marks=[a for a in sheet["anchors"] if a["role"]=="landmark"]
    if not marks:
        sheet["issues"].append("no_landmark_observations")
    for key in ("id","point_handle"):
        if any(n>1 for n in Counter(m[key] for m in marks if key in m).values()):
            sheet["issues"].append("duplicate_landmark_"+key)
    if len(origins) == 1 and origins[0].get("point_handle"):
        if any(m.get("point_handle") == origins[0]["point_handle"] for m in marks):
            sheet["issues"].append("landmark_reuses_origin_target")
    fatal = [issue for issue in sheet["issues"] if not issue.startswith("missing_or_ambiguous_native_target:")]
    if fatal:
        return sheet
    offset=np.asarray(origins[0]["paper_xy"])
    projection=fields["projection"]["value"]
    sheet["axes"]=[a[1] for a in projection]
    matrix=np.diag([unit*(1 if a[0]=="+" else -1) for a in projection])
    sheet["paper_to_axes_m"]=np.column_stack((matrix,-matrix@offset)).tolist()
    for m in marks:
        if m["status"] != "located":
            continue
        xy=matrix@(np.asarray(m["paper_xy"])-offset)
        m["coordinates_m"]=dict(zip(sheet["axes"],xy.tolist()))
    return sheet


def solve(sheets):
    points, datums, conflicts = [], [], []
    groups=defaultdict(list)
    for s in sheets:
        if "set" in s["fields"]:
            groups[s["fields"]["set"]["value"][0]].append(s)
    unscoped = [s["source_sha256"] for s in sheets
                if "set" not in s["fields"] and
                "no_explicitly_identified_projected_landmarks" not in s["issues"]]
    for group, views in sorted(groups.items()):
        issues = ["unscoped_projected_landmark_sheet"] if unscoped else []
        for field in ("frame","revision"):
            values = {tuple(v["fields"][field]["value"]) for v in views if field in v["fields"]}
            if len(values)!=1 or any(field not in v["fields"] for v in views):
                issues.append("unresolved_shared_"+field)
        if any(issue for v in views for issue in v["issues"]
               if not issue.startswith("missing_or_ambiguous_native_target:")):
            issues.append("unresolved_sheet_in_drawing_set")
        if len({v["source_sha256"] for v in views})!=len(views):
            issues.append("repeated_source_file")
        by_name=defaultdict(list)
        for v in views:
            for m in v["anchors"]:
                if m["role"]=="landmark":
                    by_name[m["id"]].append(dict(source_sha256=v["source_sha256"],layout=v["layout"],
                                                  projection=v.get("axes"),**m))
        first, second=[],[]
        for name, obs in sorted(by_name.items()):
            why=list(issues)
            components=defaultdict(list)
            planes=set()
            for m in obs:
                if not m.get("coordinates_m"):
                    continue
                planes.add("".join(sorted(m["projection"])))
                for axis,value in m["coordinates_m"].items():
                    components[axis].append(value)
            if planes!={"XY","XZ","YZ"} or len(obs)!=3 or len({m["source_sha256"] for m in obs})!=3:
                why.append("requires_three_independent_named_views")
            spreads={k:max(v)-min(v) for k,v in components.items()}
            if any(x>LIMIT or not np.isfinite(x) for x in spreads.values()):
                why.append("shared_coordinate_residual_exceeds_budget")
            row=dict(drawing_set=group,id=name,observations=obs,axis_spread_m=spreads,
                     issues=why,status="candidate")
            if not why:
                a=[components[k][0] for k in AXES]
                b=[components[k][1] for k in AXES]
                if np.linalg.norm(np.subtract(a,b)) > LIMIT:
                    why.append("three_axis_disagreement_exceeds_budget")
                else:
                    first.append(a)
                    second.append(b)
                    xyz = np.mean([a,b],axis=0)
                    row.update(xyz_m=xyz.tolist(), status="verified_3d",
                               reprojection_error_m=[float(np.linalg.norm([
                                   xyz[AXES.index(k)]-value for k,value in m["coordinates_m"].items()]))
                                   for m in obs])
            points.append(row)
        datum=dict(drawing_set=group,views=[{k:v[k] for k in ("source_sha256","layout","axes","paper_to_axes_m","fields") if k in v} for v in views],
                   status="needs_confirmation",issues=list(issues))
        if len(first)!=len(by_name):
            datum["issues"].append("unresolved_control_correspondence")
        if not datum["issues"]:
            try:
                check=compare_points(first,second)
            except (ValueError, np.linalg.LinAlgError) as exc:
                datum["issues"].append(str(exc))
            else:
                datum.update(status="verified_research_candidate",spacing_quality=check,
                             matching_point_ids=sorted(by_name))
        if datum["issues"]:
            conflicts.append(dict(drawing_set=group,issues=datum["issues"]))
        datums.append(datum)
    return dict(version="orthographic-research/1", limit_m=LIMIT, sheets=sheets,points=points,
                datums=datums, conflicts=conflicts, unscoped_sources=unscoped, engineering_approved=False,
                assembly_authorized=False, method="native_point_and_leader_signed_orthographic_redundancy")
