"""Recover a set of mutually corroborating orthographic views in original CAD space."""
import hashlib

import numpy as np
from scipy.spatial import cKDTree

from . import alignment
from .view_registration import UNITS


def cad_strokes(data, layout):
    """Native linear edges, including lines too long for the original density graph."""
    rows = []
    for curve in data.get("curves", []):
        if curve["layout"] != layout or curve["type"] != "LINE" or len(curve.get("samples", [])) < 2:
            continue
        a, b = (np.array(curve["samples"][i][:2]) for i in (0, -1))
        if np.isfinite([a, b]).all() and np.linalg.norm(b-a) > 0:
            rows.append((curve["instance"], a, b))
    return rows


def section_rulings(strokes, left, right, tolerance):
    vertical = sorted(((a[0]+b[0])/2, min(a[1], b[1]), max(a[1], b[1]), handle)
                      for handle, a, b in strokes if abs(a[0]-b[0]) <= tolerance
                      and abs(a[1]-b[1]) > tolerance and left-tolerance <= a[0] <= right+tolerance)
    groups = []
    for x, low, high, handle in vertical:
        if not groups or x-groups[-1][0]>tolerance:
            groups.append((x, []))
        groups[-1][1].append((low,high,handle))
    result = []
    for x, intervals in groups:
        merged = []
        for low, high, handle in sorted(intervals):
            if merged and low <= merged[-1][1]+tolerance:
                merged[-1][1] = max(high,merged[-1][1])
                merged[-1][2].append(handle)
            else:
                merged.append([low,high,[handle]])
        result.append((x,merged))
    return result


def within(a, box, tolerance):
    return box[0]-tolerance <= a[0] <= box[2]+tolerance and box[1]-tolerance <= a[1] <= box[3]+tolerance


def recover(strokes, profile):
    """Match section widths/heights at shared stations using only LINE endpoints.

    Limited to parallel source-layout axes, a nearly level sheer line in profile,
    a full symmetric plan and sections laid out at the same vertical paper datum.
    """
    left, bottom, right, top = profile["bounds"]
    length, depth = right-left, top-bottom
    if length <= 0 or depth <= 0 or length / depth < 2:
        return []
    # A drawing-space matching tolerance, never an engineering residual or budget.
    tol = length * 0.0005
    rulers = section_rulings(strokes,left,right,tol)
    stations = []
    for x, intervals in rulers:
        hits = [(lo,hi,ids) for lo,hi,ids in intervals if bottom-tol<=lo<hi<=top+tol and abs(hi-top)<=tol]
        if len(hits)==1:
            stations.append((x,*hits[0],intervals))
    if len(stations)<4 or stations[-1][0]-stations[0][0] < .95*length:
        return []
    if np.ptp([s[1] for s in stations]) < .15*depth:
        return []
    # Seek one shared longitudinal centreline whose widths change with station.
    sets = []
    for x, keel, deck, ids, intervals in stations:
        others = [(lo,hi,h) for lo,hi,h in intervals if hi<bottom-tol or lo>top+tol]
        sets.append(others)
    if not all(sets):
        return []
    endpoints = np.array([p for _,a,b in strokes for p in (a,b)])
    tree = cKDTree(endpoints)
    def vertex_source(point):
        distance,index = tree.query(point,k=1)
        if distance > tol:
            return None
        return dict(handle=strokes[int(index)//2][0], gap_in_source_units=float(distance))
    solutions = []
    for first in sets[0]:
        axis = (first[0]+first[1])/2
        sections = []
        for (x,keel,deck,ids,_), choices in zip(stations,sets):
            matching = [c for c in choices if abs((c[0]+c[1])/2-axis)<=tol]
            if len(matching)!=1:
                break
            lo,hi,h = matching[0]
            sections.append(dict(x=float(x),keel=float(keel),deck=float(deck),
                                 half_width=float((hi-lo)/2),profile_handles=sorted(ids),plan_handles=sorted(h)))
        if len(sections)!=len(stations):
            continue
        widths=[s["half_width"] for s in sections]
        if min(widths)<=tol or np.ptp(widths)<.1*max(widths) or max(widths)*2>=length:
            continue
        # Upper and lower outlines must have off-ruling geometry at the recorded widths.
        upper, lower = set(), set()
        for _,a,b in strokes:
            if not (left-tol <= min(a[0],b[0]) and max(a[0],b[0]) <= right+tol and
                    abs(a[0]-b[0])>tol and abs(a[1]-b[1])>tol):
                continue
            for s in sections:
                for point in (a, b):
                    if abs(point[0]-s["x"]) <= tol:
                        if abs(point[1]-axis-s["half_width"]) <= tol:
                            upper.add(s["x"])
                        if abs(point[1]-axis+s["half_width"]) <= tol:
                            lower.add(s["x"])
        if len(upper & lower) < max(3, .6*len(sections)):
            continue
        if len(set(round(s["keel"]/tol) for s in sections))<3:
            continue
        all_x=sorted({float(p[0]) for p in endpoints if abs(p[1]-sections[0]["keel"])<=tol})
        centres=[]
        for cx in all_x:
            if left-tol<=cx<=right+tol:
                continue
            witnesses=[]
            for s in sections:
                b=s["half_width"]
                evidence = {
                    "keel": vertex_source((cx,s["keel"])),
                    "port_or_starboard_1": vertex_source((cx-b,s["deck"])),
                    "port_or_starboard_2": vertex_source((cx+b,s["deck"])),
                }
                if all(evidence.values()):
                    witnesses.append(dict(**s, section_endpoints=evidence))
            widths_seen={round(w["half_width"]/tol) for w in witnesses}
            if len(widths_seen)>=3 and len(witnesses)/len(sections)>=.6:
                if not centres or abs(cx-centres[-1][0])>tol:
                    centres.append((cx,witnesses))
                elif len(witnesses)>len(centres[-1][1]):
                    centres[-1]=(cx,witnesses)
        if len(centres)!=1:
            continue
        cx,witnesses=centres[0]
        breadth=max(widths)
        solutions.append(dict(
            XY=[left,axis-breadth,right,axis+breadth],
            YZ=[cx-breadth,bottom,cx+breadth,top],
            stations=sections,section_witnesses=witnesses,sections_matched=len(witnesses),source_match_tolerance=tol))
    return solutions if len(solutions)==1 else []


def supplement(data, inventory, view_document):
    """Append cross-checked local candidates; return counts. Never authorize registration."""
    if inventory["source_sha256"]!=view_document["source_sha256"]:
        raise ValueError("投影补充证据未绑定同一原图")
    matches=[]
    for layout in view_document["layouts"]:
        name=layout["layout"]
        strokes=cad_strokes(data,name)
        if not strokes:
            continue
        proposed=[]
        for region in layout["regions"]:
            candidates=region["view_type_candidates"]
            if not candidates or candidates[0]["view"]!="XZ":
                continue
            if any(c.get("basis")=="orthographic_station_and_outline_agreement" for c in candidates):
                continue
            for solution in recover(strokes,region):
                proposed.append((region,solution))
        for profile,solution in proposed:
            for kind in ("XY","YZ"):
                box=solution[kind]
                tol=solution["source_match_tolerance"]
                centre=[(box[0]+box[2])/2,(box[1]+box[3])/2]
                competing = any(other is not solution and within(centre, other[kind], tol)
                                for _, other in proposed)
                if competing or any(within(centre,r["bounds"],tol) for r in layout["regions"]):
                    continue
                handles=sorted({h for h,a,b in strokes if within(a,box,tol) and within(b,box,tol)})
                if not handles:
                    continue
                token="|".join((inventory["source_sha256"],name,kind,*handles))
                rid="R-"+hashlib.sha256(token.encode()).hexdigest()[:12]
                evidence=dict(profile_region_id=profile["region_id"],common_station_pairs=solution["stations"],
                              section_witnesses=solution["section_witnesses"], matched_sections=solution["sections_matched"],
                              tolerance_in_source_layout=tol,coordinate_state="unregistered_source_layout")
                candidate=dict(view=kind,confidence="candidate",basis="orthographic_station_and_outline_agreement",
                               handles=handles)
                notes=[t for t in data["texts"] if t["layout"]==name and within(t["p"],box,tol)]
                dimensions=alignment.dimension_annotations(notes)
                declarations=alignment.unit_declarations(notes)
                units=sorted({d["unit"] for d in declarations})
                printed = sorted({d["unit"] for d in dimensions if d["kind"] != "paper_scale"})
                conflicting = len(units) > 1 or (units and printed and any(u not in units for u in printed))
                unit_state = "conflict" if conflicting else "evidenced" if units or printed else "unknown"
                limits=["paper_positions_only","unconfirmed_vessel_origin_and_axes","independent_metric_control_required"]
                layout["regions"].append(dict(region_id=rid,layout=name,bounds=box,coordinate_space="source_layout_xy",
                    handles=sorted(set(handles)|{t["instance"] for t in notes}),seed_handles=handles,shared_handles=[],
                    view_type_candidates=[candidate],evidence=evidence,overlap_status="unverified_projection_boundary",
                    uncertainty=limits,curve_chain_candidates=[],view_geometry_scores=[],dimensions=dimensions,
                    unit_evidence=dict(state=unit_state,
                        declarations=declarations,declared_units=units,printed_units=printed,
                        paper_scales=[d for d in dimensions if d["kind"]=="paper_scale"],
                        cad_header=dict(code=inventory.get("insertion_units_code"),
                                        unit=UNITS.get(inventory.get("insertion_units_code")),scope="drawing_header_only"),
                        unknown=["dimension_annotations_require_scope_review"]),
                    coordinate_registration_candidates=[],
                    registration=dict(layout=name,ranked=[],series={},datum_labels={},families={},
                                      unit=dict(state="unknown",header=None,printed=[]))))
                matches.append(dict(region_id=rid,view=kind,source_region=profile["region_id"]))
    return dict(recovered=matches,metric_authorization=False)
