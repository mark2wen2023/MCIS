"""Rank drawing-based view hypotheses without loading vessel profiles or assigning installation frames."""
from collections import Counter, defaultdict
import hashlib
import itertools
import math
import re
import numpy as np

NUMBER = r'(-?\d+(?:\.\d+)?)'
FAMILIES = {
    'waterline': rf'(?:wl|waterline){NUMBER}|{NUMBER}(?:wl|水线)',
    'buttock': rf'(?:b|buttock){NUMBER}|{NUMBER}剖',
    'frame': rf'(?:fr\.?|frame|肋位|肋号){NUMBER}',
    'station': rf'(?:(?:sta\.?|station|站号|站位))?{NUMBER}',
}
TITLE = {'XY': r'half.?breadth(plan)?|半宽水线图|半宽平面图',
         'XZ': r'profileview|sheerplan|纵剖线图|纵剖面图',
         'YZ': r'bodyplan|横剖线图|横剖面图'}
UNITS = {1:'inch', 2:'foot', 4:'mm', 5:'cm', 6:'m'}
COORDINATE_NOTE = re.compile(
    r"\bX\s*=\s*(-?\d+(?:\.\d+)?)\s*[,; ]+Y\s*=\s*(-?\d+(?:\.\d+)?)\s*(mm|cm|m|in(?:ch(?:es)?)?|ft|feet|')?\b",
    re.I,
)


def coordinate_controls(texts, bounds, region_id, leaders=(), segments=()):
    """Use only leader targets on CAD geometry as coordinate controls.

    Text insertion anchors are annotation placement, never geometric controls.
    """
    rows=[];annotation_notes=[]
    factors={'mm':.001,'cm':.01,'m':1.,'in':.0254,'inch':.0254,'inches':.0254,
             'ft':.3048,'feet':.3048,"'":.3048}
    for t in texts:
        if t.get('layout') is None or not COORDINATE_NOTE.search(t.get('text','')):continue
        match=COORDINATE_NOTE.search(t['text'])
        unit=(match[3] or '').lower()
        if not unit:continue
        unit={'inches':'in','inch':'in'}.get(unit,unit)
        factor=factors.get(unit)
        if factor is None:continue
        annotation_notes.append(t['instance'])
        linked=[l for l in leaders if l.get('annotation')==t['instance'] and len(l.get('vertices',[]))>=2]
        geometric=[]
        for leader in linked:
            for vertex in leader['vertices']:
                p=np.asarray(vertex[:2],dtype=float)
                for seg in segments:
                    a=np.asarray(seg['a'][:2],dtype=float);b=np.asarray(seg['b'][:2],dtype=float);d=b-a
                    den=float(d@d)
                    if den<=1e-18:continue
                    u=float(np.clip((p-a)@d/den,0,1));q=a+u*d
                    if np.linalg.norm(p-q)<=max(1e-7,.01*float(t.get('height',0))):
                        geometric.append((p,leader['instance'],seg['instance']))
        unique={tuple(np.round(row[0],8)):row for row in geometric}
        for p,leader_id,geometry_id in unique.values():
            if not (bounds[0]<=p[0]<=bounds[2] and bounds[1]<=p[1]<=bounds[3]):continue
            rows.append(dict(handle=t['instance'],leader_handle=leader_id,geometry_handle=geometry_id,
                paper_xy=p.tolist(),printed_xy_m=[float(match[1])*factor,float(match[2])*factor],unit=unit,
                control_source='leader_target_on_geometry'))
    if not rows:
        return ([dict(region_id=region_id,status='annotation_only_unverified',paper_to_printed_xy_m=None,
                      annotation_handles=annotation_notes,
                      note='text insertion anchors are not geometric controls',
                      unknown=['leader_or_geometric_control_link_missing','no_coordinate_transform'])]
                if annotation_notes else [])
    if len(rows)<4:return [dict(region_id=region_id,status='insufficient_geometric_controls',controls=rows,
                                ignored_text_anchors=sum(1 for t in texts if COORDINATE_NOTE.search(t.get('text',''))),
                                unknown=['at_least_four_noncollinear_leader_targets_on_geometry_required'])]
    p=np.asarray([r['paper_xy'] for r in rows]);q=np.asarray([r['printed_xy_m'] for r in rows])
    scale=max(float(np.median([np.linalg.norm(p[i]-p[j]) for i,j in itertools.combinations(range(len(p)),2)])),1e-9)
    tol=max(2e-5,scale*2e-4)
    # Fit and score every non-collinear three-note hypothesis. A robust consensus
    # keeps one misplaced label from steering an otherwise coherent candidate.
    best=None
    for ids in itertools.combinations(range(len(p)),3):
        x=np.column_stack((p[list(ids)],np.ones(3)))
        if np.linalg.matrix_rank(x)<3:continue
        fit=np.linalg.solve(x,q[list(ids)])
        pred=np.column_stack((p,np.ones(len(p))))@fit
        err=np.linalg.norm(pred-q,axis=1)
        good=err<=tol
        if good.sum()<4:continue
        key=(int(good.sum()),-float(np.median(err[good])),-float(np.max(err[good])))
        if best is None or key>best[0]:best=(key,good,err)
    if best is None:return [dict(region_id=region_id,status='insufficient_consensus',controls=rows,unknown=['coordinate_note_semantics','vessel_axis_orientation'])]
    _,good,err=best
    pg=p[good];qg=q[good];design=np.column_stack((pg,np.ones(len(pg))))
    fit=np.linalg.lstsq(design,qg,rcond=None)[0].T
    held=[]
    if len(pg)>=4:
        for i in range(len(pg)):
            mask=np.arange(len(pg))!=i
            h=np.linalg.lstsq(design[mask],qg[mask],rcond=None)[0]
            held.append(float(np.linalg.norm(design[i]@h-qg[i])))
    linear=fit[:,:2]
    max_holdout=max(held) if held else None
    inlier_ratio=float(good.sum()/len(rows))
    accepted_candidate=(len(held)>=4 and inlier_ratio>=.7 and max_holdout<=max(.002,2*tol))
    return [dict(region_id=region_id,status='candidate' if accepted_candidate else 'low_confidence_candidate',
                 confidence='candidate_only' if accepted_candidate else 'low',paper_to_printed_xy_m=fit.tolist(),
                 parity='mirrored' if np.linalg.det(linear)<0 else 'unmirrored',
                 control_handles=[rows[i]['handle'] for i in np.flatnonzero(good)],
                 rejected_handles=[rows[i]['handle'] for i in np.flatnonzero(~good)],
                 inlier_count=int(good.sum()),candidate_count=len(rows),
                 max_consensus_residual_m=float(np.max(err[good])),
                 leave_one_out_errors_m=held, max_holdout_residual_m=max_holdout,
                 inlier_ratio=inlier_ratio,
                 tolerance_m=tol, units=sorted({rows[i]['unit'] for i in np.flatnonzero(good)}),
                 unknown=['coordinate_note_semantics','vessel_axis_orientation','datum_and_origin_confirmation'])]


def measure_series(notes, segments):
    """Pair tags with nearby parallel lines and fit a scalar tick axis in native label units."""
    if len({v for _,v in notes}) < 3 or not segments:
        return None
    # Use actual straight CAD lines; tessellated contours do not define graticules.
    a = np.array([s['a'][:2] for s in segments])
    b = np.array([s['b'][:2] for s in segments])
    d = b-a
    length = np.linalg.norm(d,axis=1)
    angles = np.round(np.mod(np.arctan2(d[:,1],d[:,0]), np.pi), 4)
    best = None
    for angle, count in Counter(angles[length>0]).most_common(6):
        if count < 3:
            continue
        tangent = np.array([math.cos(angle),math.sin(angle)])
        u = np.array([-tangent[1],tangent[0]])
        indices = np.flatnonzero((angles==angle)&(length>0))
        lo, hi = np.minimum(a@tangent,b@tangent), np.maximum(a@tangent,b@tangent)
        pos = .5*(a+b)@u
        obs = []
        for t,val in notes:
            h = max(t['height'],1e-8)
            p = np.array(t['p'][:2])
            gap = np.maximum(np.maximum(lo-p@tangent,p@tangent-hi),0)
            off = abs(pos-p@u)
            near = indices[(off[indices]<2.6*h)&(gap[indices]<9*h)&(length[indices]>2*h)]
            if len(near):
                j = near[np.argmin((off+.2*gap)[near])]
                obs.append((val,pos[j],t['instance'],segments[j]['instance']))
        if len(set(v[0] for v in obs)) < 3:
            continue
        # Bound proposal count on crowded sheets, score against all observations.
        probes = obs[::max(1,math.ceil(len(obs)/40))]
        val,pos1 = np.array([x[:2] for x in obs]).T
        increment = np.median(np.diff(np.unique(val)))
        budget = max(1e-6,.015*increment)
        for first,second in itertools.combinations(probes,2):
            dv,dp=second[0]-first[0],second[1]-first[1]
            if not dv or abs(dp)<1e-8:
                continue
            slope = dv/dp
            intercept = first[0]-slope*first[1]
            good = abs(val-slope*pos1-intercept)<=budget
            levels = len(set(val[good]))
            if levels<3 or levels < .65*len(set(val)):
                continue
            score=(levels,-float(np.max(abs(val[good]-slope*pos1[good]-intercept))))
            if best is None or score>best[0]:
                best=(score,dict(paper_to_label=[*(slope*u),intercept],distinct_ticks=levels,
                      ticks=[dict(value=v,label=h,line=l) for (v,_,h,l),ok in zip(obs,good) if ok],
                      max_residual_in_label_units=-score[1]))
    return best[1] if best else None


def _inspect_registration(data, inv, frames, axis_records):
    by_layout=defaultdict(list)
    for t in data['texts']:
        by_layout[t['layout']].append(t)
    results=[]
    line_ids={c['instance'] for c in data['curves'] if c.get('type')=='LINE'}
    for layout, texts in by_layout.items():
        families=defaultdict(list); labels=defaultdict(list); unit_notes=[]
        for t in texts:
            s=t['n']
            for key,pat in FAMILIES.items():
                match=re.fullmatch(pat,s)
                if match:
                    families[key].append((t,float(next(x for x in match.groups() if x is not None))))
                    break
            if s in ('cl','centerline','centreline','中心线','中线'): labels['centerline'].append(t['instance'])
            if s in ('bl','baseline','基线'): labels['baseline'].append(t['instance'])
            if re.fullmatch(r'sheer|舷弧线',s): labels['sheer'].append(t['instance'])
            if re.match(r'diag(?:onal)?\.?[a-z]$',s): labels['diagonal'].append(t['instance'])
            for view,pat in TITLE.items():
                if re.fullmatch(pat,s): labels[view].append(t['instance'])
            unit=re.fullmatch(r'(?:units?[:=]?|dimensionsin|单位[:：]?)(mm|cm|m|inches|inch|ft|米|毫米)',s)
            if unit:
                unit_notes.append(dict(unit={'米':'m','毫米':'mm','inches':'inch','ft':'foot'}.get(unit[1],unit[1]),label=t['instance']))
        native=UNITS.get(inv['insertion_units_code'])
        metric_notes=sorted({u['unit'] for u in unit_notes})
        unit_state='conflict' if len(set(metric_notes+([native] if native else [])))>1 else 'printed' if metric_notes else 'header_only' if native else 'unknown'
        segments=[x for x in data['segments'] if x['layout']==layout and x['instance'] in line_ids]
        measured=[f for f in frames if f.get('method')=='measured_grid' and f['layout']==layout]
        series={}
        for family,notes in families.items():
            if family=='station' and not (measured or any(families.get(k) for k in ('waterline','buttock')) or labels.get('diagonal')):
                continue
            axis=measure_series(notes,segments) if not measured else None
            if axis:
                series[family]=axis
        ranked=[]
        for f in measured:
            # Duplicate fits using the same projected axes are a single candidate, not corroboration.
            if any(r['view']==f['view'] and all(np.allclose(a,r['axes_m'][k],rtol=0,atol=1e-7) for k,a in f['axes'].items()) for r in ranked):continue
            rulers={}
            for axis,coef in f['axes'].items():
                matches=[a for a in axis_records if a['layout']==layout and a['axis']==axis and
                         np.allclose(a['coef'],coef,atol=1e-7,rtol=0)]
                if matches:
                    a=max(matches,key=lambda candidate:len(candidate['ticks']))
                    rulers[axis]=dict(scale_basis=a['scale_basis'],ticks=a['ticks'])
            ranked.append(dict(view=f['view'],rulers=rulers,points=6,basis='two_perpendicular_equal_scale_rulers',
                         axes_m=f['axes'],ticks=f['ticks'],bounds=f['paper_bounds'],residual_m=f['max_grid_residual_m'],
                         unknown=f['unresolved']+['confirm_printed_unit_and_datum']))
        def supports(key):return len({v for _,v in families.get(key,[])})>=2
        for view in TITLE:
            if any(r['view']==view for r in ranked):continue
            cues=list(labels.get(view,[]))
            basis=[]
            if cues:basis.append('printed_view_name')
            related={'XY':['waterline'],'XZ':['buttock'],'YZ':['waterline','buttock']}[view]
            if view=='XY':valid='station' in series and supports('waterline') and bool(labels.get('sheer'))
            elif view=='XZ':valid='station' in series and supports('buttock') and not supports('waterline')
            else:valid=supports('waterline') and supports('buttock') and bool(labels.get('centerline'))
            if valid:
                basis.append('station_ruler_and_curve_labels' if view!='YZ' else 'waterline_buttock_and_centerline')
                for k in related:cues.extend(t['instance'] for t,_ in families[k])
                cues.extend(labels.get('sheer' if view=='XY' else 'centerline',[]))
            if basis:
                ranked.append(dict(view=view,points=(3 if valid else 0)+(2 if labels.get(view) else 0),
                                   basis=basis,handles=sorted(set(cues)),axes_m=None,
                                   unknown=['metric_transform','out_of_plane_coordinate','vessel_orientation']))
        ranked.sort(key=lambda r:-r['points'])
        views={c['view'] for c in ranked}
        if 'YZ' not in views:
            # In plan/profile drawings WL/B notes may name hull curves, not scalar rulers.
            for key in ('waterline','buttock'):
                series.pop(key,None)
        elif not measured and 'waterline' in series and 'buttock' in series:
            first,second=(np.array(series[k]['paper_to_label'][:2]) for k in ('waterline','buttock'))
            cosine=abs(first@second)/(np.linalg.norm(first)*np.linalg.norm(second))
            if cosine<.01:
                for candidate in ranked:
                    if candidate['view']=='YZ':
                        candidate['native_axes']={k:series[v]['paper_to_label'] for k,v in [('Y','buttock'),('Z','waterline')]}
                        candidate['points']+=1
                ranked.sort(key=lambda r:-r['points'])
        for r in ranked:
            r['score_kind']='ordinal_evidence_only'
            if unit_state=='conflict':
                r['unknown'].append('conflicting_units')
        results.append(dict(layout=layout,ranked=ranked,series=series,datum_labels=dict(labels),
                      families={k:[dict(label=t['instance'],value=v) for t,v in vs] for k,vs in families.items() if vs},
                      unit=dict(state=unit_state,header=native,printed=unit_notes)))
    return dict(source_sha256=inv['source_sha256'],layouts=results,origin='automatic_cad_only',installation_authorized=False)


def _bounds(points):
    a=np.asarray(points,dtype=float)
    if a.ndim!=2 or len(a)==0:return None
    a=a[:,:2]
    return [float(a[:,0].min()),float(a[:,1].min()),float(a[:,0].max()),float(a[:,1].max())]


def _gap(a,b):
    return math.hypot(max(0.0,a[0]-b[2],b[0]-a[2]),max(0.0,a[1]-b[3],b[1]-a[3]))


def _overlap(a,b):
    return a[0]<=b[2] and b[0]<=a[2] and a[1]<=b[3] and b[1]<=a[3]


def _fragment_chains(entities, tolerance, max_turn_deg=25.0):
    """Recover candidate chains from fragmented straight CAD entities."""
    segments=[];endpoint_rows=[]
    for e in entities:
        if 'LINE' not in e['types'] or len(e['records'])!=1:continue
        pts=np.asarray(e['records'][0].get('samples',[]),dtype=float)
        if pts.ndim!=2 or len(pts)<2:continue
        a,b=pts[0,:2],pts[-1,:2];d=b-a;length=float(np.linalg.norm(d))
        if length<=1e-10:continue
        i=len(segments);segments.append((e,a,b,length))
        endpoint_rows.extend([(i,0,a,(b-a)/length),(i,1,b,(a-b)/length)])
    candidates=defaultdict(list);buckets=defaultdict(list);cell=max(tolerance,1e-9)
    for i,(si,ei,pi,ui) in enumerate(endpoint_rows):
        ix,iy=math.floor(pi[0]/cell),math.floor(pi[1]/cell)
        for x in range(ix-1,ix+2):
            for y in range(iy-1,iy+2):
                for j in buckets[(x,y)]:
                    sj,ej,pj,uj=endpoint_rows[j]
                    if si==sj:continue
                    gap=float(np.linalg.norm(pi-pj))
                    if gap>tolerance:continue
                    turn=math.degrees(math.acos(float(np.clip(-np.dot(ui,uj),-1,1))))
                    if turn<=max_turn_deg:
                        candidates[(si,ei)].append((gap,turn,sj,ej))
                        candidates[(sj,ej)].append((gap,turn,si,ei))
        buckets[(ix,iy)].append(i)
    links=set()
    for (i,ei),rows in candidates.items():
        gap,turn,j,ej=min(rows,key=lambda r:(r[0],r[1],r[2],r[3]))
        reverse=candidates.get((j,ej),[])
        if reverse and min(reverse,key=lambda r:(r[0],r[1],r[2],r[3]))[2:]==(i,ei):
            links.add(tuple(sorted((i,j))))
    graph=defaultdict(set)
    for i,j in links:graph[i].add(j);graph[j].add(i)
    visited=set();paths=[]
    for start in sorted(i for i in graph if len(graph[i])!=2):
        for nxt in sorted(graph[start]):
            edge=tuple(sorted((start,nxt)))
            if edge in visited:continue
            path=[start];prev=start;cur=nxt;visited.add(edge)
            while True:
                path.append(cur)
                options=[k for k in graph[cur] if k!=prev and tuple(sorted((cur,k))) not in visited]
                if len(graph[cur])!=2 or not options:break
                follow=min(options);visited.add(tuple(sorted((cur,follow))));prev,cur=cur,follow
            paths.append(path)
    for i in sorted(graph):
        for j in sorted(graph[i]):
            edge=tuple(sorted((i,j)))
            if edge in visited:continue
            path=[i];prev=i;cur=j;visited.add(edge)
            while cur!=i:
                path.append(cur);options=[k for k in graph[cur] if k!=prev and tuple(sorted((cur,k))) not in visited]
                if not options:break
                follow=min(options);visited.add(tuple(sorted((cur,follow))));prev,cur=cur,follow
            paths.append(path)
    output=[]
    for path in paths:
        if len(path)<3:continue
        rows=[segments[i] for i in path];points=np.asarray([p for _,a,b,_ in rows for p in (a,b)])
        lengths=[r[3] for r in rows];turns=[]
        for left,right in zip(rows,rows[1:]):
            da=(left[2]-left[1])/left[3];db=(right[2]-right[1])/right[3]
            turns.append(math.degrees(math.acos(float(np.clip(abs(np.dot(da,db)),-1,1)))))
        span=points.max(0)-points.min(0);total=float(sum(lengths))
        centered=points-points.mean(0);vals,vecs=np.linalg.eigh(centered.T@centered/max(1,len(points)))
        major=vecs[:,int(np.argmax(vals))];aspect_pca=float(math.sqrt(max(vals)/max(min(vals),1e-12)))
        output.append(dict(handles=[r[0]['instance'] for r in rows],bounds=_bounds(points),
            total_length=total,segment_count=len(rows),span=[float(span[0]),float(span[1])],
            aspect_ratio=aspect_pca,major_axis=[float(major[0]),float(major[1])],
            max_tangent_turn_deg=max(turns,default=0.0),
            curvature_proxy_deg_per_unit=max(turns,default=0.0)/max(float(np.median(lengths)),1e-12),
            points=points.tolist()))
    return output


def _view_feature_scores(chains, texts, bounds):
    """Return ordinal geometry cues; scores are not probabilities or approvals."""
    if not chains:return []
    long=[c for c in chains if c['segment_count']>=3]
    baseline=sum(1 for t in texts if re.fullmatch(r'(?:bl|baseline|基线|cl|centerline|centreline|中心线)',t.get('n','')))
    stations=[]
    for t in texts:
        if any(re.fullmatch(FAMILIES[k],t.get('n','')) for k in ('frame','station')):
            if bounds[0]<=t['p'][0]<=bounds[2] and bounds[1]<=t['p'][1]<=bounds[3]:stations.append(t)
    panel_notes=sum(bool(COORDINATE_NOTE.search(t.get('text',''))) for t in texts)
    panel_penalty=min(1.0,panel_notes/5)
    elong=max((min(1.0,math.log1p(c['aspect_ratio'])/math.log(10)) for c in long),default=0.0)
    smooth=sum(1 for c in long if c['max_tangent_turn_deg']<=18)/max(1,len(long))
    paired=0.0
    for a,b in itertools.combinations(long,2):
        ua=np.asarray(a['major_axis']);ub=np.asarray(b['major_axis'])
        if abs(float(ua@ub))<.9:continue
        axis=ua if ua[0]>=0 else -ua
        pa=np.asarray(a['points'])@axis;pb=np.asarray(b['points'])@axis
        overlap=max(0,min(pa.max(),pb.max())-max(pa.min(),pb.min()))
        denom=max(1e-9,min(pa.max()-pa.min(),pb.max()-pb.min()))
        align=min(1.0,overlap/denom)
        if align>=.65:
            normal=np.array([-axis[1],axis[0]])
            grid=np.linspace(max(pa.min(),pb.min()),min(pa.max(),pb.max()),16)
            def offsets(chain):
                xy=np.asarray(chain['points']);along=xy@axis;across=xy@normal
                order=np.argsort(along);return np.interp(grid,along[order],across[order])
            va,vb=offsets(a),offsets(b);width=max(float(np.median(np.abs(va-vb))),1e-9)
            centerline=(va+vb)/2;stability=max(0.0,1-float(np.std(centerline))/width)
            balance=min(1.0,float(np.median(np.abs(va-vb)))/max(float(np.median(np.abs(va))+np.median(np.abs(vb))),1e-9))
            paired=max(paired,align*min(1.0,min(a['total_length'],b['total_length'])/max(a['total_length'],b['total_length']))*stability*balance)
    station_values={t.get('n','') for t in stations}
    station_score=min(1.0,len(station_values)/5);baseline_score=min(1.0,baseline)
    compactness=max(0.0,1-abs(float(np.median([c['aspect_ratio'] for c in long]))-1.5)/1.5) if long else 0.0
    raw={'XY':1.5*paired+.8*station_score+.3*smooth-.9*panel_penalty,
         'XZ':1.2*elong+1.4*baseline_score+.8*station_score+.3*smooth-.9*panel_penalty,
         'YZ':1.2*compactness+.8*station_score+.3*smooth-.5*panel_penalty}
    features=dict(long_chain_count=len(long),paired_outline_score=float(paired),
        station_label_count=len(stations),station_score=float(station_score),
        baseline_label_count=baseline,baseline_score=float(baseline_score),
        panel_coordinate_note_count=panel_notes,panel_note_penalty=float(panel_penalty),
        outline_pair_symmetry_score=float(paired),
        elongation_score=float(elong),compactness_score=float(compactness),
        smooth_chain_fraction=float(smooth),
        scores={k:float(v) for k,v in raw.items()})
    ranking=sorted(raw.items(),key=lambda x:(-x[1],x[0]))
    margin=float(ranking[0][1]-ranking[1][1]) if len(ranking)>1 else 0.0
    return [dict(view=k,score=float(v),score_kind='ordinal_geometry_evidence',
                 status='ambiguous_candidate' if margin<.5 else 'weak_ranked_candidate',
                 confidence='low',ranking_margin=margin,features=features,
                 unknown=['view_projection_semantics','vessel_axis_orientation','unit_scale'])
            for k,v in ranking]


def _spatial_entities(data):
    """Build deterministic per-instance boxes from S2's existing CAD extraction."""
    rows={}
    def row(layout,instance,kind,points,record):
        box=_bounds(points)
        if box is None:return
        key=(layout,instance)
        if key not in rows:
            rows[key]=dict(layout=layout,instance=instance,types=set(),boxes=[],records=[])
        rows[key]['types'].add(kind);rows[key]['boxes'].append(box);rows[key]['records'].append(record)
    for c in data.get('curves',[]):
        row(c['layout'],c['instance'],c.get('type','curve'),c.get('samples',[]),c)
    for t in data.get('texts',[]):
        h=max(float(t.get('height',0)),1e-9);p=np.asarray(t['p'][:2],dtype=float)
        u=np.asarray(t.get('baseline',[1,0,0])[:2],dtype=float);n=np.linalg.norm(u)
        u=u/n if n else np.array([1.,0.]);v=np.array([-u[1],u[0]])
        # Text width is not exposed by the read adapter (and MTEXT can be long).
        # Index the insertion anchor only, so a title cannot inflate a view box.
        w=.35*h
        pts=[p+u*x*h+v*y*h for x,y in ((-.2,-.2),(w,-.2),(w,.35),(-.2,.35))]
        row(t['layout'],t['instance'],'TEXT',pts,t)
    for leader in data.get('leaders',[]):
        row(leader['layout'],leader['instance'],'LEADER',leader.get('vertices',[]),leader)
    for arrow in data.get('arrowheads',[]):
        row(arrow['layout'],arrow['instance'],'ARROW',arrow.get('vertices',[]),arrow)
    for table in data.get('native',[]):
        row(table['layout'],table['instance'],'TABLE',[table.get('insertion_wcs',[0,0,0])],table)
    for r in rows.values():
        r['bounds']=[min(b[0] for b in r['boxes']),min(b[1] for b in r['boxes']),
                     max(b[2] for b in r['boxes']),max(b[3] for b in r['boxes'])]
        r['types']=sorted(r['types'])
    return rows


def _components(points, radius):
    """Spatial-hash connected components; no optional spatial-index package."""
    if not points:return []
    cell=max(radius,1e-12); buckets=defaultdict(list);parent=list(range(len(points)))
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]];i=parent[i]
        return i
    for i,p in enumerate(points):
        ix,iy=math.floor(p[0]/cell),math.floor(p[1]/cell)
        for x in range(ix-1,ix+2):
            for y in range(iy-1,iy+2):
                for j in buckets[(x,y)]:
                    q=points[j]
                    if math.hypot(p[0]-q[0],p[1]-q[1])<=radius:
                        a,b=find(i),find(j)
                        if a!=b:parent[a]=b
        buckets[(ix,iy)].append(i)
    groups=defaultdict(list)
    for i in range(len(points)):groups[find(i)].append(i)
    return list(groups.values())


def _bbox_components_reference(boxes, radius, stats=None):
    """Frozen sweep implementation retained as a correctness oracle."""
    parent=list(range(len(boxes)))
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]];i=parent[i]
        return i
    order=sorted(range(len(boxes)),key=lambda i:boxes[i][0])
    counters=stats if stats is not None else {}
    counters.clear()
    counters.update(backend="sweep_reference",input_boxes=len(boxes),candidate_pairs_returned=0,candidate_comparisons=0,gap_predicate_evaluations=0,
                    actual_intersections=0,gap_matches=0,union_merges=0)
    for oi,i in enumerate(order):
        a=boxes[i]
        pos=oi+1
        while pos<len(order):
            j=order[pos]
            b=boxes[j]
            if b[0]>a[2]+radius:break
            counters["candidate_pairs_returned"]+=1
            counters["candidate_comparisons"]+=1
            counters["gap_predicate_evaluations"]+=1
            if _overlap(a,b):counters["actual_intersections"]+=1
            if _gap(a,b)<=radius:
                counters["gap_matches"]+=1
                x,y=find(i),find(j)
                if x!=y:
                    parent[x]=y;counters["union_merges"]+=1
            pos+=1
    groups=defaultdict(list)
    for i in range(len(boxes)):groups[find(i)].append(i)
    counters["component_count"]=len(groups)
    return list(groups.values())


def _bbox_components(boxes, radius, stats=None):
    """Build gap-connected components with an STRtree broad phase.

    The Euclidean AABB gap formula is vectorized for different components;
    pairs within one already-connected component are redundant. The original
    scalar `_gap` function resolves floating-point boundary cases exactly.
    """
    counters=stats if stats is not None else {}
    counters.clear()
    counters.update(backend="strtree",input_boxes=len(boxes),candidate_pairs_returned=0,candidate_comparisons=0,gap_predicate_evaluations=0,
                    actual_intersections=0,gap_matches=0,union_merges=0)
    if not boxes:
        counters["component_count"]=0
        return []
    if (not math.isfinite(radius) or radius<0 or
        any(len(b)!=4 or not all(math.isfinite(v) for v in b) or b[0]>b[2] or b[1]>b[3]
            for b in boxes)):
        result=_bbox_components_reference(boxes,radius,counters)
        counters["backend"]="sweep_reference_fallback"
        return result
    from shapely import STRtree, box as shapely_box
    tree=STRtree([shapely_box(*b) for b in boxes])
    box_array=np.asarray(boxes,dtype=float)
    parent=np.arange(len(boxes),dtype=np.intp)
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]];i=parent[i]
        return i
    def roots(indices):
        out=indices.astype(np.intp,copy=True)
        while True:
            nxt=parent[out]
            if np.array_equal(nxt,out):
                parent[indices]=out
                return out
            out=nxt
    for i,a in enumerate(boxes):
        # Expand by one ULP so exact-radius/touching pairs remain candidates;
        # `_gap` decides whether they actually connect.
        bounds=(math.nextafter(a[0]-radius,-math.inf),
                math.nextafter(a[1]-radius,-math.inf),
                math.nextafter(a[2]+radius,math.inf),
                math.nextafter(a[3]+radius,math.inf))
        if not all(math.isfinite(v) for v in bounds):
            result=_bbox_components_reference(boxes,radius,counters)
            counters["backend"]="sweep_reference_fallback"
            return result
        candidates=tree.query(shapely_box(*bounds))
        candidates=candidates[candidates>i]
        counters["candidate_pairs_returned"]+=int(len(candidates))
        if not len(candidates):
            continue
        all_left=np.broadcast_to(box_array[i],(len(candidates),4))
        all_right=box_array[candidates]
        all_intersects=((all_left[:,0]<=all_right[:,2]) & (all_right[:,0]<=all_left[:,2]) &
                        (all_left[:,1]<=all_right[:,3]) & (all_right[:,1]<=all_left[:,3]))
        counters["candidate_comparisons"]+=int(len(candidates))
        counters["actual_intersections"]+=int(np.count_nonzero(all_intersects))
        root_i=find(i)
        candidate_roots=roots(candidates)
        active=candidate_roots!=root_i
        # Edges inside an already connected component cannot change the
        # connected-component result, so avoid repeating the exact predicate.
        candidates=candidates[active]
        candidate_roots=candidate_roots[active]
        if not len(candidates):
            continue
        counters["gap_predicate_evaluations"]+=int(len(candidates))
        left=np.broadcast_to(box_array[i],(len(candidates),4))
        right=box_array[candidates]
        dx=np.maximum(0.0,np.maximum(left[:,0]-right[:,2],right[:,0]-left[:,2]))
        dy=np.maximum(0.0,np.maximum(left[:,1]-right[:,3],right[:,1]-left[:,3]))
        gaps=np.hypot(dx,dy)
        matches=gaps<=radius
        lo,hi=math.nextafter(radius,-math.inf),math.nextafter(radius,math.inf)
        boundary=np.flatnonzero((gaps>=lo)&(gaps<=hi))
        for k in boundary:
            matches[k]=_gap(boxes[i],boxes[int(candidates[k])])<=radius
        counters["gap_matches"]+=int(np.count_nonzero(matches))
        # One representative edge per target component is sufficient to
        # preserve connectivity and avoids merging millions of redundant pairs.
        matched_roots=candidate_roots[matches]
        matched_candidates=candidates[matches]
        if not len(matched_roots):
            continue
        _,first=np.unique(matched_roots,return_index=True)
        for k in first:
            x,y=find(i),find(int(matched_candidates[k]))
            if x!=y:
                parent[x]=y;counters["union_merges"]+=1
    groups=defaultdict(list)
    for i in range(len(boxes)):groups[find(i)].append(i)
    counters["component_count"]=len(groups)
    return list(groups.values())


def _parallel_line_families(rows, cutoff, height, layout_bounds):
    """Find repeated long straight strokes by orientation and projected overlap."""
    candidates=[]
    for e in rows:
        if 'LINE' not in e['types']:continue
        rec=e['records'][0];pts=np.asarray(rec.get('samples',[]),dtype=float)
        if len(pts)<2:continue
        a,b=pts[0,:2],pts[-1,:2];d=b-a;length=float(np.linalg.norm(d))
        if length<=cutoff:continue
        angle=math.atan2(d[1],d[0])%math.pi
        candidates.append((e,angle,a,b,length))
    # Angular bins are only a candidate index; pair checks use a 3 degree tolerance.
    groups=defaultdict(list)
    for item in candidates:groups[round(item[1]/math.radians(3))].append(item)
    families=[];diag=math.hypot(layout_bounds[2]-layout_bounds[0],layout_bounds[3]-layout_bounds[1])
    for group in groups.values():
        if len(group)<4:continue
        # Equal angles generate identical projections and identical families.
        # Process each unique direction once; CAD station lines often number in
        # the thousands and are exactly parallel.
        for theta in dict.fromkeys(item[1] for item in group):
            u=np.array([math.cos(theta),math.sin(theta)]);n=np.array([-u[1],u[0]])
            projected=[]
            for e,angle,a,b,length in group:
                delta=abs((angle-theta+math.pi/2)%math.pi-math.pi/2)
                if delta>math.radians(3):continue
                along=sorted([float(a@u),float(b@u)])
                across=float(.5*(a+b)@n)
                projected.append((e,along,across))
            # Connected runs of overlapping projected spans form line families.
            spans=sorted(range(len(projected)),key=lambda i:projected[i][1][0]);par=list(range(len(projected)))
            def find(i):
                while par[i]!=i:par[i]=par[par[i]];i=par[i]
                return i
            for pos,i in enumerate(spans):
                ai=projected[i][1]
                next_pos=pos+1
                while next_pos<len(spans):
                    j=spans[next_pos]
                    bj=projected[j][1]
                    if bj[0]>ai[1]+2*height:break
                    overlap=max(0.0,min(ai[1],bj[1])-max(ai[0],bj[0]))
                    shorter=max(1e-9,min(ai[1]-ai[0],bj[1]-bj[0]))
                    if overlap/shorter>=.55 or _gap([ai[0],0,ai[1],0],[bj[0],0,bj[1],0])<=.15*height:
                        x,y=find(i),find(j)
                        if x!=y:par[x]=y
                    next_pos+=1
            parts=defaultdict(list)
            for i in range(len(projected)):parts[find(i)].append(i)
            for inds in parts.values():
                family=[projected[i][0] for i in inds]
                if len(family)<4:continue
                b=[min(e['bounds'][0] for e in family),min(e['bounds'][1] for e in family),max(e['bounds'][2] for e in family),max(e['bounds'][3] for e in family)]
                if b[2]-b[0]>.7*(layout_bounds[2]-layout_bounds[0]) or b[3]-b[1]>.7*(layout_bounds[3]-layout_bounds[1]):continue
                if max(0,b[2]-b[0])*max(0,b[3]-b[1])<.015*(layout_bounds[2]-layout_bounds[0])*(layout_bounds[3]-layout_bounds[1]):continue
                offsets=sorted(projected[i][2] for i in inds)
                gaps=np.diff(offsets);gaps=gaps[gaps>1e-8]
                if len(gaps)>1 and float(np.max(gaps))>2.2*float(np.median(gaps)):continue
                families.append((family,b))
    # Deduplicate the same family discovered from multiple angular roots.
    unique={tuple(sorted(e['instance'] for e in family)):(family,b) for family,b in families}
    return list(unique.values())


def partition(data, inv):
    """Partition mixed CAD layouts into view candidates with handle-level evidence."""
    entities=_spatial_entities(data);by_layout=defaultdict(list)
    for (layout,_),r in entities.items():by_layout[layout].append(r)
    result=[]
    title_patterns={k:re.compile(v) for k,v in TITLE.items()}
    explicit={
        'XY':re.compile(r'(?:plan\s*view|top\s*view|half.?breadth|水线图|半宽|俯视图)',re.I),
        'XZ':re.compile(r'(?:profile\s*view|side\s*view|sheer\s*plan|纵剖|侧视图)',re.I),
        'YZ':re.compile(r'(?:body\s*plan|cross\s*section|transverse\s*section|横剖|横截面)',re.I),
        'detail':re.compile(r'(?:typical\s*frame|frame\s*construction|detail\s*view|typical\s*detail|fore\s*deck|aft\s*deck|deck\s*plan|甲板|舱口|典型.*剖面|构造详图)',re.I),
    }
    for layout,items in sorted(by_layout.items()):
        curves=[e for e in items if any(t not in ('TEXT','LEADER','ARROW','TABLE') for t in e['types'])]
        degenerate={e['instance'] for e in curves if 'LINE' in e['types'] and
                    math.hypot(e['bounds'][2]-e['bounds'][0],e['bounds'][3]-e['bounds'][1])<=1e-12}
        curves=[e for e in curves if e['instance'] not in degenerate]
        texts=[e for e in items if 'TEXT' in e['types']]
        hs=[float(x.get('height',0)) for x in data.get('texts',[]) if x['layout']==layout and x.get('height',0)>0]
        h=float(np.median(hs)) if hs else max(1e-6, .002*max(max(e['bounds'][2] for e in items)-min(e['bounds'][0] for e in items),max(e['bounds'][3] for e in items)-min(e['bounds'][1] for e in items)))
        allbox=[min(e['bounds'][0] for e in items),min(e['bounds'][1] for e in items),max(e['bounds'][2] for e in items),max(e['bounds'][3] for e in items)]
        diagonal=math.hypot(allbox[2]-allbox[0],allbox[3]-allbox[1])
        sizes=[];line_sizes=[]
        for e in curves:
            b=e['bounds'];sizes.append(math.hypot(b[2]-b[0],b[3]-b[1]))
            if 'LINE' in e['types'] and sizes[-1]>1e-12:line_sizes.append(sizes[-1])
        if line_sizes:
            med=float(np.median(line_sizes));mad=float(np.median(np.abs(np.asarray(line_sizes)-med)))
            # Fragmented hull outlines contain a real upper tail. Use its
            # 90th percentile as the segment scale; isolated longer rails are
            # still kept out of the seed graph. Zero-length CAD artifacts were
            # excluded above so they cannot collapse this distribution.
            cutoff=max(6*h,med+6*mad,float(np.quantile(line_sizes,.90)))
        else:cutoff=6*h
        recovered=_fragment_chains(curves,max(.05*h,1e-8))
        recovered=[c for c in recovered if c['total_length']>=max(10*h,.02*diagonal)]
        for c in recovered:
            token=f"{inv.get('source_sha256','')}/{layout}/{','.join(sorted(c['handles']))}"
            c['candidate_id']='C-'+hashlib.sha256(token.encode()).hexdigest()[:12]
        core=[]
        for e in curves:
            b=e['bounds'];d=math.hypot(b[2]-b[0],b[3]-b[1])
            # Long straight strokes can be dimension rails or sheet borders.
            # Continuous curves and polylines remain seed geometry: they often
            # encode an entire hull contour in a single CAD entity.
            if d<=cutoff or not any(t=='LINE' for t in e['types']):core.append(e)
        # CAD linework may be encoded as evenly spaced isolated rulings (for
        # example station ticks). Use local stroke scale as a second estimate;
        # keep it bounded by text height so widely spaced views stay separate.
        stroke=float(np.median(sizes)) if sizes else h
        cluster_radius=max(2.0*h,.75*stroke,1e-9)
        bbox_stats={}
        comps=_bbox_components([e['bounds'] for e in core],cluster_radius,bbox_stats)
        comp_rows=[]
        for comp in comps:
            members=[core[i] for i in comp]
            b=[min(e['bounds'][0] for e in members),min(e['bounds'][1] for e in members),max(e['bounds'][2] for e in members),max(e['bounds'][3] for e in members)]
            comp_rows.append((members,b))
        largest=max((len(m) for m,_ in comp_rows),default=0)
        minimum=max(8,math.ceil(largest*.12))
        layout_area=max(1e-12,(allbox[2]-allbox[0])*(allbox[3]-allbox[1]))
        seeds=[]
        for members,b in comp_rows:
            curves_count=sum(any(t not in ('TEXT','LEADER','ARROW','TABLE','LINE') for t in e['types']) for e in members)
            area=max(0,b[2]-b[0])*max(0,b[3]-b[1])
            width,height=b[2]-b[0],b[3]-b[1]
            aspect=max(width,height)/max(min(width,height),1e-9)
            nearby_title=False
            for t in texts:
                rec=next((x for x in t['records'] if 'n' in x),{})
                if any(p.search(str(rec.get('n',''))) for p in explicit.values()) and _gap(t['bounds'],b)<=max(14*h,.1*diagonal):
                    nearby_title=True;break
            sparse_contour_view=(curves_count>=2 and len(members)>=4 and aspect>=2.2 and
                                 max(width,height)>=10*h and area>=.001*layout_area)
            sparse_compound_view=(curves_count>=3 and len(members)>=4 and max(width,height)>=10*h and
                                  area>=.0005*layout_area)
            if (len(members)>=minimum or (curves_count>=3 and len(members)>=5 and area>=.005*layout_area) or
                sparse_contour_view or sparse_compound_view or (nearby_title and len(members)>=3)):
                seeds.append((members,b))
        family_seeds=_parallel_line_families(curves,cutoff,h,allbox)
        family_shared=[];seed_instances={e['instance'] for members,_ in seeds for e in members}
        for members,b in family_seeds:
            ids={e['instance'] for e in members}
            if ids & seed_instances:continue
            area=max(1e-12,(b[2]-b[0])*(b[3]-b[1]))
            overlaps=[]
            for i,(_,sb) in enumerate(seeds):
                ix=max(0.0,min(b[2],sb[2])-max(b[0],sb[0]));iy=max(0.0,min(b[3],sb[3])-max(b[1],sb[1]))
                if ix*iy/min(area,max(1e-12,(sb[2]-sb[0])*(sb[3]-sb[1])))>=.2:overlaps.append(i)
            if len(overlaps)==1:
                i=overlaps[0];seeds[i]=(seeds[i][0]+members,seeds[i][1]);seed_instances.update(ids)
            elif len(overlaps)>1:
                family_shared.append((members,overlaps));seed_instances.update(ids)
            elif area>=.015*layout_area:
                seeds.append((members,b));seed_instances.update(ids)
        if not seeds and core:
            # Sparse drawings may have no dense linework; retain one bounded candidate
            # only when text/geometry are sufficiently local rather than guessing globally.
            best=max(comp_rows,key=lambda x:len(x[0]))
            if len(best[0])>=3:seeds=[best]
        seeds.sort(key=lambda x:(x[1][0],-x[1][3]))
        assigned=[dict(seed=m,bounds=list(b),entities={e['instance']:e for e in m},shared=set()) for m,b in seeds]
        for members,indices in family_shared:
            for i in indices:
                assigned[i]['shared'].update(e['instance'] for e in members)
        frame=set();cross=set();unassigned=list(degenerate)
        # Instances are unique keys in _spatial_entities. Object-equality list
        # membership here used to compare each dict against thousands of others.
        # Constant-time membership preserves identity and the original ordering.
        core_instances={e['instance'] for e in core}
        curve_instances={e['instance'] for e in curves}
        # Long lines are evidence but never allowed to bridge otherwise separate views.
        for e in curves:
            if e['instance'] in core_instances:continue
            b=e['bounds'];d=math.hypot(b[2]-b[0],b[3]-b[1])
            if d>cutoff and (b[2]-b[0]>.7*(allbox[2]-allbox[0]) or b[3]-b[1]>.7*(allbox[3]-allbox[1])):
                frame.add(e['instance']);continue
            gaps=[_gap(b,s['bounds']) for s in assigned]
            hit=[i for i,s in enumerate(assigned) if _overlap(b,s['bounds']) and d>2*h]
            if len(hit)>1:
                cross.add(e['instance'])
                for i in hit:assigned[i]['shared'].add(e['instance'])
                continue
            if gaps and min(gaps)<=max(4*h,.035*diagonal):
                i=int(np.argmin(gaps));assigned[i]['entities'][e['instance']]=e
            else:unassigned.append(e['instance'])
        # Text, leaders and native tables attach to the nearest view. A label is
        # never used to merge two geometry regions; ambiguous associations remain explicit.
        loose=[e for e in items if e['instance'] not in curve_instances]
        for e in loose:
            b=e['bounds'];gaps=[_gap(b,s['bounds']) for s in assigned]
            margin=max(14*h,.10*diagonal) if 'TEXT' in e['types'] else max(5*h,.04*diagonal)
            near=[i for i,g in enumerate(gaps) if g<=margin]
            if not near:
                unassigned.append(e['instance']);continue
            near.sort(key=lambda i:gaps[i])
            if len(near)>1 and gaps[near[1]]-gaps[near[0]]<max(h,.01*diagonal):
                cross.add(e['instance'])
                for i in near[:2]:assigned[i]['shared'].add(e['instance'])
            else:assigned[near[0]]['entities'][e['instance']]=e
        regions=[]
        for index,s in enumerate(assigned,1):
            owned=list(s['entities'].values());boxes=[e['bounds'] for e in owned]
            if not boxes:continue
            # The region boundary is the clustered source geometry envelope.
            # Attached labels and cross-region dimensions must not enlarge it.
            b=list(s['bounds'])
            handles=sorted(s['entities'])
            seed_handles=sorted(e['instance'] for e in s['seed'])
            title_evidence=[]
            for t in texts:
                if t['instance'] not in s['entities']:continue
                txt=next((str(r.get('n','')) for r in t['records'] if 'n' in r),'')
                if any(p.search(txt) for p in explicit.values()) or any(p.search(txt) for p in title_patterns.values()):
                    title_evidence.append(dict(handle=t['instance'],text=txt))
            view_candidates=[]
            for view,pattern in explicit.items():
                matches=[x for x in title_evidence if pattern.search(x['text'])]
                if matches:view_candidates.append(dict(view=view,confidence=.95,basis='nearby_explicit_title',handles=[x['handle'] for x in matches]))
            if not view_candidates:
                view_candidates=[dict(view=v,confidence=.2,basis='geometry_only_ambiguous',handles=[]) for v in ('XY','XZ','YZ')]
            token=f"{inv.get('source_sha256','')}/{layout}/{','.join(handles)}"
            rid='R-'+hashlib.sha256(token.encode()).hexdigest()[:12]
            orientations=Counter()
            for entity in owned:
                for record in entity['records']:
                    pts=np.asarray(record.get('samples',[]),dtype=float)
                    if len(pts)<2:continue
                    d=pts[-1,:2]-pts[0,:2]
                    if np.linalg.norm(d)>1e-9:
                        angle=math.degrees(math.atan2(d[1],d[0])%math.pi)
                        orientations[int(round(angle/5)*5)%180]+=1
            regions.append(dict(region_id=rid,layout=layout,bounds=b,coordinate_space='source_layout_xy',
                handles=handles,seed_handles=seed_handles,shared_handles=sorted(s['shared']),
                view_type_candidates=view_candidates,evidence=dict(seed_entity_count=len(seed_handles),
                    assigned_entity_count=len(handles),median_text_height=h,cluster_radius=cluster_radius,
                    long_geometry_cutoff=cutoff,title_matches=title_evidence,
                    line_direction_families=[dict(angle_deg=k,count=v) for k,v in orientations.most_common(8)],
                    geometry_types=dict(Counter(t for e in owned for t in e['types']))),
                overlap_status='multiple_view_titles_same_region' if len(title_evidence)>1 else 'not_observed',
                uncertainty=['view_type_requires_cross_view_or_title_confirmation'] if len(view_candidates)>1 else []))
        for region in regions:
            rh=set(region['handles'])
            local_chains=[c for c in recovered if len(rh & set(c['handles']))>=3]
            region['curve_chain_candidates']=[{k:v for k,v in c.items() if k!='points'} for c in local_chains]
            region_texts=[x for x in data.get('texts',[]) if x['layout']==layout and x['instance'] in rh]
            region['view_geometry_scores']=_view_feature_scores(local_chains,
                region_texts,region['bounds'])
            if not region['evidence']['title_matches'] and region['view_geometry_scores']:
                region['view_type_candidates']=[dict(view=x['view'],confidence='low',
                    score=x['score'],basis='ordinal_geometry_evidence',features=x['features'],
                    handles=sorted({h for c in local_chains for h in c['handles']}))
                    for x in region['view_geometry_scores']]
        for i,a in enumerate(regions):
            overlaps=[]
            for j,b in enumerate(regions):
                if i==j or not _overlap(a['bounds'],b['bounds']):continue
                ix=max(0.0,min(a['bounds'][2],b['bounds'][2])-max(a['bounds'][0],b['bounds'][0]))
                iy=max(0.0,min(a['bounds'][3],b['bounds'][3])-max(a['bounds'][1],b['bounds'][1]))
                if ix>1e-9 and iy>1e-9:overlaps.append(b['region_id'])
            if overlaps:
                a['overlap_status']='overlaps_other_candidate_regions'
                a['overlapping_region_ids']=sorted(overlaps)
                a['uncertainty']=sorted(set(a['uncertainty']+['candidate_region_bounds_overlap; split_or_shared_view_needs_review']))
        result.append(dict(layout=layout,bounds=allbox,regions=regions,
                           curve_chain_candidates=[{k:v for k,v in c.items() if k!='points'} for c in recovered],
                           drawing_frame_handles=sorted(frame),
                           cross_region_handles=sorted(cross),unassigned_handles=sorted(set(unassigned)),
                           bbox_component_stats=bbox_stats,
                           partition_parameters=dict(median_text_height=h,cluster_radius=cluster_radius,
                               long_geometry_cutoff=cutoff,minimum_seed_entities=minimum)))
    return result


def inspect(data, inv, frames, axis_records):
    """Partition each layout, then run existing registration logic per region."""
    from . import alignment
    all_dimensions=alignment.dimension_annotations(data.get('texts',[]))
    all_declarations=alignment.unit_declarations(data.get('texts',[]))
    partitions=partition(data,inv); output=[]
    entity_data=('texts','leaders','arrowheads','native','curves','segments','issues')
    for part in partitions:
        for region in part['regions']:
            handles=set(region['handles'])
            region_dimensions=[d for d in all_dimensions if d['layout']==part['layout'] and d['handle'] in handles]
            region_declarations=[u for u in all_declarations if u['layout']==part['layout'] and u['handle'] in handles]
            scales=[d for d in region_dimensions if d['kind']=='paper_scale']
            measures=[d for d in region_dimensions if d['kind']!='paper_scale']
            printed_units=sorted({u for d in measures for u in ((['ft','in'] if d['unit']=='ft_in' else [d['unit']]))})
            declared_units=sorted({d['unit'] for d in region_declarations})
            conflict=len(printed_units)>1 and not any(d['unit']=='ft_in' for d in measures)
            if declared_units and printed_units:
                if any(u not in printed_units and not (u in ('ft','in') and set(printed_units)>={'ft','in'}) for u in declared_units):
                    conflict=True
            header_code=inv.get('insertion_units_code')
            header_unit=UNITS.get(header_code)
            region['dimensions']=region_dimensions
            region['unit_evidence']=dict(state='conflict' if conflict else 'evidenced' if printed_units or declared_units else 'unknown',
                printed_units=printed_units,declared_units=declared_units,declarations=region_declarations,
                cad_header=dict(code=header_code,unit=header_unit,scope='drawing_header_only'),
                paper_scales=scales,unknown=['unit_or_scale_not_inferred_from_geometry'] if not printed_units and not declared_units else [])
            local_texts=[t for t in data.get('texts',[]) if t.get('layout')==part['layout'] and t.get('instance') in handles]
            region['coordinate_registration_candidates']=coordinate_controls(local_texts,region['bounds'],region['region_id'],
                leaders=[l for l in data.get('leaders',[]) if l.get('layout')==part['layout']],
                segments=[s for s in data.get('segments',[]) if s.get('layout')==part['layout']])
            sub={k:[x for x in data.get(k,[]) if x.get('layout')==part['layout'] and x.get('instance') in handles]
                 for k in entity_data}
            sub['counts']=data.get('counts',{})
            subinv=dict(inv,regions=[r for r in inv.get('regions',[]) if r.get('layout')==part['layout'] and
                                     r.get('anchor',{}).get('instance') in handles])
            rb=region['bounds'];margin=max(2*region['evidence']['median_text_height'],.01*math.hypot(rb[2]-rb[0],rb[3]-rb[1]))
            def scoped(record):
                if record.get('layout')!=part['layout']:return False
                bounds=record.get('paper_bounds',record.get('bounds'))
                if not bounds or len(bounds)!=2:return False
                try:box=[bounds[0][0],bounds[0][1],bounds[1][0],bounds[1][1]]
                except (IndexError,TypeError):return False
                return _gap(box,[rb[0]-margin,rb[1]-margin,rb[2]+margin,rb[3]+margin])==0
            local_frames=[f for f in frames if scoped(f) or (f.get('layout')==part['layout'] and
                f.get('method')=='explicit_controls' and f.get('controls') and set(f['controls'])<=handles)]
            local_axes=[a for a in axis_records if scoped(a)]
            rec=_inspect_registration(sub,subinv,local_frames,local_axes)
            local=next((x for x in rec['layouts'] if x['layout']==part['layout']),dict(layout=part['layout'],ranked=[],series={},
                datum_labels={},families={},unit=dict(state='unknown',header=None,printed=[])))
            region['registration']=local
            for candidate in local.get('ranked',[]):candidate['region_id']=region['region_id']
        if len(part['regions'])==1:
            series=part['regions'][0].get('registration',{}).get('series',{})
            datum_labels=part['regions'][0].get('registration',{}).get('datum_labels',{})
            unit=part['regions'][0].get('registration',{}).get('unit',dict(state='unknown',header=None,printed=[]))
        else:
            series={r['region_id']:r.get('registration',{}).get('series',{}) for r in part['regions']}
            datum_labels={r['region_id']:r.get('registration',{}).get('datum_labels',{}) for r in part['regions']}
            unit=dict(state='region_scoped',regions={r['region_id']:r.get('registration',{}).get('unit',{}) for r in part['regions']})
        output.append(dict(layout=part['layout'],regions=part['regions'],ranked=[c for r in part['regions'] for c in r.get('registration',{}).get('ranked',[])],
            series=series,datum_labels=datum_labels,unit=unit,
            curve_chain_candidates=part.get('curve_chain_candidates',[]),
            drawing_frame_handles=part['drawing_frame_handles'],cross_region_handles=part['cross_region_handles'],
            unassigned_handles=part['unassigned_handles'],partition_parameters=part['partition_parameters'],
            bbox_component_stats=part.get('bbox_component_stats',{})))
    return dict(source_sha256=inv['source_sha256'],layouts=output,origin='automatic_cad_only',installation_authorized=False)


def crosscheck(documents):
    from itertools import combinations
    checks=[]
    region_series=[]
    for doc in documents:
        for layout in doc['layouts']:
            for region in layout.get('regions',[]):
                for family,series in region.get('registration',{}).get('series',{}).items():
                    region_series.append((doc,layout,region,family,series))
    for left,right in combinations(region_series,2):
        a,la,ra,fam_a,sa=left;b,lb,rb,fam_b,sb=right
        if fam_a!=fam_b or (a is b and ra['region_id']==rb['region_id']):continue
        va={t['value'] for t in sa.get('ticks',[])};vb={t['value'] for t in sb.get('ticks',[])}
        common=sorted(va&vb)
        if len(common)<2:continue
        pa=np.linalg.norm(sa['paper_to_label'][:2]);pb=np.linalg.norm(sb['paper_to_label'][:2])
        checks.append(dict(kind='region_shared_label_scale',sources=[a['source_sha256'],b['source_sha256']],
            region_ids=[ra['region_id'],rb['region_id']],family=fam_a,common_labels=common,
            paper_scale_ratio=float(pa/pb),equal_paper_pitch=bool(abs(pa/pb-1)<.005),
            metric_authorization=False,installation_authorized=False,
            note='shared labels test relative paper scale only; they do not establish vessel axes or units'))
    for a,b in combinations(documents,2):
        for left,right in itertools.product(a['layouts'],b['layouts']):
            for family in left['series'].keys() & right['series'].keys():
                aa,bb=(x['series'][family] for x in (left,right))
                values=sorted({t['value'] for t in aa['ticks']} & {t['value'] for t in bb['ticks']})
                if len(values)<3:continue
                sa,sb=[np.linalg.norm(x['paper_to_label'][:2]) for x in (aa,bb)]
                checks.append(dict(sources=[a['source_sha256'],b['source_sha256']],layouts=[left['layout'],right['layout']],
                     family=family,common_labels=values,paper_scale_ratio=float(sa/sb),
                     equal_paper_pitch=bool(abs(sa/sb-1)<.005),metric_authorization=False))
    for doc in documents:
        for layout in doc['layouts']:
            metric=[r for r in layout['ranked'] if r.get('axes_m')]
            for a,b in combinations(metric,2):
                if a['view']==b['view']:continue
                for k in a['rulers'].keys() & b['rulers'].keys():
                    ar,br=a['rulers'][k],b['rulers'][k]
                    levels=sorted({round(t['value_m'],6) for t in ar['ticks']} & {round(t['value_m'],6) for t in br['ticks']})
                    if len(levels)<3:continue
                    shared={t['line'] for t in ar['ticks']} & {t['line'] for t in br['ticks']}
                    ratio=np.linalg.norm(a['axes_m'][k][:2])/np.linalg.norm(b['axes_m'][k][:2])
                    checks.append(dict(sources=[doc['source_sha256']],views=[a['view'],b['view']],axis=k,
                         common_values_m=levels,paper_scale_ratio=float(ratio),equal_paper_pitch=bool(abs(ratio-1)<.005),
                         reused_line_handles=sorted(shared),metric_authorization=False))
    return checks
