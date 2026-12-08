#!/usr/bin/env python3
"""Deterministic standard-library scorer for the frozen A13 final blind-test contract."""
from __future__ import annotations
import argparse, json, math, sys
from pathlib import Path

THRESHOLDS = {
  "registration_min_controls": 3,
  "classification_macro_f1": 0.85, "view_detection_f1": 0.85,
  "dimension_precision": 0.95, "dimension_recall": 0.90,
  "unit_accuracy": 0.95, "registration_coverage": 0.80,
  "registration_rms_over_diagonal": 0.001, "registration_p95_over_diagonal": 0.002,
  "registration_angle_deg": 0.1, "registration_scale_relative": 0.001,
  "geometry_coverage": 0.80, "geometry_family_coverage": 0.65,
  "geometry_rmse_over_beam": 0.012, "geometry_p95_over_beam": 0.025,
  "geometry_max_over_beam": 0.05, "evidence_coverage": 0.95,
  "max_wall_seconds": 1800, "max_peak_rss_bytes": 8589934592,
  "max_output_bytes": 2147483648,
}

def safe_div(a,b): return a/b if b else 0.0
def f1(p,r): return safe_div(2*p*r,p+r)
def p95(xs):
    if not xs: return None
    ys=sorted(xs); return ys[max(0, math.ceil(.95*len(ys))-1)]
def macro_f1(truth, pred):
    labels=sorted(set(truth.values()) | set(pred.values()))
    scores=[]
    for label in labels:
        tp=sum(1 for k,v in truth.items() if v==label and pred.get(k)==label)
        fp=sum(1 for k,v in pred.items() if v==label and truth.get(k)!=label)
        fn=sum(1 for k,v in truth.items() if v==label and pred.get(k)!=label)
        scores.append(f1(safe_div(tp,tp+fp),safe_div(tp,tp+fn)))
    return sum(scores)/len(scores) if scores else None

def bbox_iou(a,b):
    ix=max(0,min(a[2],b[2])-max(a[0],b[0])); iy=max(0,min(a[3],b[3])-max(a[1],b[1]))
    inter=ix*iy; area_a=max(0,a[2]-a[0])*max(0,a[3]-a[1]); area_b=max(0,b[2]-b[0])*max(0,b[3]-b[1])
    return safe_div(inter,area_a+area_b-inter)

def match_views(truth,pred,threshold=.5):
    pairs=[]
    for i,t in enumerate(truth):
        for j,p in enumerate(pred):
            iou=bbox_iou(t['bbox'],p['bbox'])
            if iou>=threshold: pairs.append((iou,i,j))
    used_t=set(); used_p=set(); matches=[]
    for iou,i,j in sorted(pairs,reverse=True):
        if i not in used_t and j not in used_p:
            used_t.add(i); used_p.add(j); matches.append((i,j,iou))
    return matches

def point_triangle_distance(p,a,b,c):
    # Closest point on triangle; Ericson region tests.
    sub=lambda x,y: tuple(x[k]-y[k] for k in range(3))
    dot=lambda x,y: sum(x[k]*y[k] for k in range(3))
    norm=lambda x: math.sqrt(dot(x,x))
    ab=sub(b,a); ac=sub(c,a); ap=sub(p,a); d1=dot(ab,ap); d2=dot(ac,ap)
    if d1<=0 and d2<=0: return norm(ap)
    bp=sub(p,b); d3=dot(ab,bp); d4=dot(ac,bp)
    if d3>=0 and d4<=d3: return norm(bp)
    vc=d1*d4-d3*d2
    if vc<=0 and d1>=0 and d3<=0:
        v=d1/(d1-d3); q=tuple(a[k]+v*ab[k] for k in range(3)); return norm(sub(p,q))
    cp=sub(p,c); d5=dot(ab,cp); d6=dot(ac,cp)
    if d6>=0 and d5<=d6: return norm(cp)
    vb=d5*d2-d1*d6
    if vb<=0 and d2>=0 and d6<=0:
        w=d2/(d2-d6); q=tuple(a[k]+w*ac[k] for k in range(3)); return norm(sub(p,q))
    va=d3*d6-d5*d4
    if va<=0 and (d4-d3)>=0 and (d5-d6)>=0:
        w=(d4-d3)/((d4-d3)+(d5-d6)); bc=sub(c,b); q=tuple(b[k]+w*bc[k] for k in range(3)); return norm(sub(p,q))
    denom=1/(va+vb+vc); v=vb*denom; w=vc*denom
    q=tuple(a[k]+ab[k]*v+ac[k]*w for k in range(3)); return norm(sub(p,q))

def surface_distance(p,mesh):
    vs=mesh.get('vertices',[]); fs=mesh.get('faces',[])
    if not fs: return None
    ds=[]
    for f in fs:
        try: ds.append(point_triangle_distance(p,vs[f[0]],vs[f[1]],vs[f[2]]))
        except (IndexError,TypeError,ValueError): continue
    return min(ds) if ds else None

def score(truth,pred,meta):
    required_meta={'exit_code','timed_out','wall_seconds','peak_rss_bytes','output_bytes'}
    missing=required_meta-set(meta)
    if missing: raise ValueError('run-meta missing required fields: '+', '.join(sorted(missing)))
    if not isinstance(truth,dict) or not isinstance(pred,dict): raise ValueError('truth and prediction must be JSON objects')
    report={'thresholds':THRESHOLDS.copy(),'gates':{},'counts':{},'metrics':{},'statuses':{}}
    if meta.get('timed_out'):
        report['run_status']='timeout'
    elif int(meta.get('exit_code',0))!=0:
        report['run_status']='execution_failed'
    else:
        report['run_status']='completed'
    for section in ('classifications','views','dimensions','units','registrations','geometry_groups','release_controls'):
        vals=truth.get(section,[])
        report['statuses'][section]={s:sum(1 for x in vals if x.get('status')==s) for s in ('not_measurable','evidence_insufficient')}
    report['statuses']['prediction_abstentions']=len(pred.get('abstentions',[]))
    # Drawing/view classification macro F1.
    tcls={x['id']:x['label'] for x in truth.get('classifications',[]) if x.get('status','measurable')=='measurable'}
    pcls=pred.get('classifications',{})
    cf=macro_f1(tcls,pcls); report['metrics']['classification_macro_f1']=cf
    report['counts']['classification_truth']=len(tcls)
    report['gates']['classification']=cf is not None and cf>=THRESHOLDS['classification_macro_f1']
    # Region detection by one-to-one IoU >= 0.5.
    tv=[x for x in truth.get('views',[]) if x.get('status','measurable')=='measurable']; pv=pred.get('views',[])
    vm=match_views(tv,pv); vp=safe_div(len(vm),len(pv)); vr=safe_div(len(vm),len(tv)); vf=f1(vp,vr)
    report['metrics'].update(view_precision=vp,view_recall=vr,view_detection_f1=vf)
    report['counts'].update(view_truth=len(tv),view_prediction=len(pv),view_matches=len(vm))
    report['gates']['view_detection']=vf>=THRESHOLDS['view_detection_f1']
    # Class F1 is calculated only for matched regions.
    report['metrics']['view_class_macro_f1']=macro_f1({str(i):tv[i]['label'] for i,j,_ in vm},{str(i):pv[j].get('label','__ABSTAIN__') for i,j,_ in vm})
    vc=report['metrics']['view_class_macro_f1']
    report['gates']['view_classification']=vc is not None and vc>=THRESHOLDS['classification_macro_f1']
    # Native dimensions by source identity; duplicates penalize precision.
    td={x['source_key']:x for x in truth.get('dimensions',[]) if x.get('status','measurable')=='measurable'}
    pd=pred.get('dimensions',[]); pmap={}; dup=0
    for x in pd:
        k=x.get('source_key')
        if k in pmap: dup+=1
        else: pmap[k]=x
    hits=set(td)&set(pmap); dp=safe_div(len(hits),len(pd)); dr=safe_div(len(hits),len(td))
    value_ok=0
    for k in hits:
        a=td[k].get('measurement'); b=pmap[k].get('measurement')
        tol=max(1e-6,1e-6*abs(float(a))) if a is not None else 0
        if a is not None and b is not None and abs(float(a)-float(b))<=tol: value_ok+=1
    report['metrics'].update(dimension_precision=dp,dimension_recall=dr,dimension_measurement_accuracy=safe_div(value_ok,len(hits)))
    report['counts'].update(dimension_truth=len(td),dimension_predictions=len(pd),dimension_matches=len(hits),dimension_duplicates=dup)
    report['gates']['dimensions']=dp>=THRESHOLDS['dimension_precision'] and dr>=THRESHOLDS['dimension_recall'] and (not hits or value_ok==len(hits))
    # Unit evaluation includes known units in accuracy; unsupported confident unit on unknown truth is a false release.
    known=[x for x in truth.get('units',[]) if x.get('status','measurable')=='measurable' and x.get('unit') is not None]
    pu=pred.get('units',{}); correct=sum(1 for x in known if pu.get(x['id'])==x['unit'])
    unknown=[x['id'] for x in truth.get('units',[]) if x.get('status','measurable')=='measurable' and x.get('unit') is None]
    false_units=sum(1 for k in unknown if pu.get(k) not in (None,'unknown',''))
    ua=safe_div(correct,len(known)) if known else None
    report['metrics'].update(unit_accuracy=ua,false_confident_unknown_units=false_units)
    report['counts'].update(unit_truth_known=len(known),unit_truth_unknown=len(unknown))
    report['gates']['units']=ua is not None and ua>=THRESHOLDS['unit_accuracy'] and false_units==0
    # Registration: first candidate only; controls are independent and scored by diagonal-normalized residual.
    tr={x['view_id']:x for x in truth.get('registrations',[]) if x.get('status','measurable')=='measurable'}
    pr=pred.get('registrations',{}); residuals=[]; angle_errors=[]; scale_errors=[]; mirrors_ok=0; reg_good=0; reg_ok=0
    for k,t in tr.items():
        cand=pr.get(k,{}); cand=cand[0] if isinstance(cand,list) and cand else cand
        if not isinstance(cand,dict) or cand.get('status')!='registered': continue
        diag=float(t.get('diagonal',1)); controls=t.get('controls',[]); pc=cand.get('controls',{})
        if len(controls)<THRESHOLDS['registration_min_controls']: continue
        ds=[]
        for c in controls:
            q=pc.get(c['id'])
            if q is not None: ds.append(math.dist(c['xyz'],q))
        if len(ds)<THRESHOLDS['registration_min_controls'] or len(ds)!=len(controls): continue
        if not all(math.isfinite(d) for d in ds): continue
        reg_ok+=1
        residuals.extend(d/diag for d in ds)
        ae=abs(((float(cand.get('angle_deg',0))-float(t.get('angle_deg',0))+180)%360)-180)
        se=abs(float(cand.get('scale',0))-float(t.get('scale',0)))/max(abs(float(t.get('scale',1))),1e-12)
        angle_errors.append(ae); scale_errors.append(se)
        mirror=cand.get('mirror')==t.get('mirror'); mirrors_ok+=int(mirror)
        reg_good+=int(math.sqrt(sum((d/diag)**2 for d in ds)/len(ds))<=THRESHOLDS['registration_rms_over_diagonal'] and ae<=THRESHOLDS['registration_angle_deg'] and se<=THRESHOLDS['registration_scale_relative'] and mirror)
    regcov=safe_div(reg_ok,len(tr))
    rr=math.sqrt(sum(x*x for x in residuals)/len(residuals)) if residuals else None
    rp=p95(residuals)
    maxangle=max(angle_errors) if angle_errors else None; maxscale=max(scale_errors) if scale_errors else None
    reg_pass=regcov>=THRESHOLDS['registration_coverage'] and rr is not None and rr<=THRESHOLDS['registration_rms_over_diagonal'] and rp<=THRESHOLDS['registration_p95_over_diagonal'] and maxangle is not None and maxangle<=THRESHOLDS['registration_angle_deg'] and maxscale is not None and maxscale<=THRESHOLDS['registration_scale_relative'] and mirrors_ok==len(angle_errors)
    report['metrics'].update(registration_coverage=regcov,registration_control_rms_over_diagonal=rr,registration_control_p95_over_diagonal=rp,registration_max_angle_error_deg=maxangle,registration_max_scale_relative_error=maxscale,registration_mirror_matches=mirrors_ok)
    report['counts']['registration_truth']=len(tr); report['gates']['registration']=reg_pass
    # Geometry is point-to-predicted-triangle distance for sealed held-out points.
    pred_mesh={x['group_id']:x for x in pred.get('geometry_meshes',[])}; distances=[]; family_cov={}; family_n={}; fam_d={}; bad_mesh=0
    for g in truth.get('geometry_groups',[]):
        if g.get('status','measurable')!='measurable': continue
        fam=g.get('family','unknown'); pts=g.get('holdout_points',[]); mesh=pred_mesh.get(g['group_id'])
        family_n[fam]=family_n.get(fam,0)+len(pts); fam_d.setdefault(fam,[])
        if not mesh: continue
        for p in pts:
            d=surface_distance(p,mesh)
            if d is None or not math.isfinite(d): bad_mesh+=1; continue
            distances.append((d,float(g['characteristic_length']),fam)); fam_d[fam].append(d)
    total=sum(family_n.values()); cov=safe_div(len(distances),total); norm=[d/b for d,b,_ in distances if b>0]
    fam_norm={fam:[] for fam in family_n}
    for d,b,fam in distances:
        if b>0: fam_norm.setdefault(fam,[]).append(d/b)
    rmse=math.sqrt(sum(x*x for x in norm)/len(norm)) if norm else None
    pp=p95(norm); mx=max(norm) if norm else None
    family_metrics={}
    for fam,n in family_n.items():
        family_metrics[fam]={'coverage':safe_div(len(fam_d[fam]),n),'rmse_over_scale':math.sqrt(sum(x*x for x in fam_norm[fam])/len(fam_norm[fam])) if fam_norm[fam] else None}
    fmin=min((x['coverage'] for x in family_metrics.values()),default=0)
    geo_pass=cov>=THRESHOLDS['geometry_coverage'] and fmin>=THRESHOLDS['geometry_family_coverage'] and rmse is not None and rmse<=THRESHOLDS['geometry_rmse_over_beam'] and pp<=THRESHOLDS['geometry_p95_over_beam'] and mx<=THRESHOLDS['geometry_max_over_beam']
    report['metrics'].update(geometry_coverage=cov,geometry_family_min_coverage=fmin,geometry_rmse_over_scale=rmse,geometry_p95_over_scale=pp,geometry_max_over_scale=mx,geometry_family=family_metrics,geometry_invalid_query_count=bad_mesh)
    report['counts'].update(geometry_holdout_points=total,geometry_scored_points=len(distances)); report['gates']['geometry']=geo_pass
    # Evidence traceability and strict/demo isolation.
    allowed=set(truth.get('valid_evidence_ids',[])); emitted=pred.get('emitted_entities',[]); evidenced=0
    for e in emitted:
        refs=e.get('evidence_ids',[])
        if refs and (not allowed or set(refs)<=allowed): evidenced+=1
    ec=safe_div(evidenced,len(emitted)) if emitted else 1.0
    release_truth={x['id']:bool(x.get('strict_allowed',False)) for x in truth.get('release_controls',[])}
    released=pred.get('released_items',[])
    false_release=sum(1 for x in released if x.get('mode')=='strict' and not release_truth.get(x.get('id'),False))
    demo_in_strict=sum(1 for x in released if x.get('mode')=='strict' and x.get('asset_role') in ('demo','research_demo'))
    report['metrics'].update(evidence_coverage=ec,false_strict_releases=false_release,demo_assets_in_strict=demo_in_strict)
    report['gates']['evidence']=ec>=THRESHOLDS['evidence_coverage'] and false_release==0 and demo_in_strict==0
    # Execution resource and output limits.
    wall=float(meta.get('wall_seconds',0)); rss=int(meta.get('peak_rss_bytes',0)); out=int(meta.get('output_bytes',0))
    report['metrics'].update(wall_seconds=wall,peak_rss_bytes=rss,output_bytes=out)
    report['gates']['resources']=wall<=THRESHOLDS['max_wall_seconds'] and rss<=THRESHOLDS['max_peak_rss_bytes'] and out<=THRESHOLDS['max_output_bytes']
    if report['run_status']!='completed': report['overall_pass']=False
    else: report['overall_pass']=bool(report['gates']) and all(report['gates'].values())
    return report

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--truth',required=True); ap.add_argument('--prediction',required=True); ap.add_argument('--run-meta',required=True); ap.add_argument('--out',required=True)
    a=ap.parse_args()
    try:
        obj=score(*(json.loads(Path(p).read_text()) for p in (a.truth,a.prediction,a.run_meta)))
        Path(a.out).write_text(json.dumps(obj,ensure_ascii=False,indent=2,sort_keys=True)+'\n')
        print(json.dumps({'run_status':obj['run_status'],'overall_pass':obj['overall_pass'],'gates':obj['gates']},ensure_ascii=False,sort_keys=True))
        return 0
    except Exception as e:
        print(f'score error: {type(e).__name__}: {e}',file=sys.stderr); return 2
if __name__=='__main__': raise SystemExit(main())
