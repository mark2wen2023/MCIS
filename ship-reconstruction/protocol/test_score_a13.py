import importlib.util, json
from pathlib import Path
p=Path(__file__).with_name('score_a13.py')
spec=importlib.util.spec_from_file_location('score_a13',p); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
base=Path(__file__).with_name('smoke')
def read(n): return json.loads((base/n).read_text())
def test_perfect_synthetic_case_passes():
    r=mod.score(read('truth.json'),read('prediction.json'),read('run-meta.json'))
    assert r['overall_pass'] is True
    assert all(r['gates'].values())
    assert r['metrics']['geometry_rmse_over_scale']==0

def test_unlabeled_unit_and_false_release_are_rejected():
    t=read('truth.json'); p=read('prediction.json'); m=read('run-meta.json')
    t['units'].append({'id':'unknown','unit':None})
    p['units']['unknown']='mm'
    p['released_items']=[{'id':'part1','mode':'strict','asset_role':'formal'}]
    r=mod.score(t,p,m)
    assert r['metrics']['false_confident_unknown_units']==1
    assert r['metrics']['false_strict_releases']==1
    assert r['gates']['units'] is False and r['gates']['evidence'] is False

def test_timeout_is_distinct_and_fails():
    r=mod.score(read('truth.json'),read('prediction.json'),{'timed_out':True,'exit_code':124,'wall_seconds':1800,'peak_rss_bytes':0,'output_bytes':0})
    assert r['run_status']=='timeout' and r['overall_pass'] is False

def test_no_measurable_unit_truth_cannot_vacuously_pass():
    t=read('truth.json'); p=read('prediction.json'); m=read('run-meta.json')
    t['units']=[{'id':'u','unit':None,'status':'evidence_insufficient'}]
    p['units']={'u':'unknown'}
    r=mod.score(t,p,m)
    assert r['metrics']['unit_accuracy'] is None
    assert r['gates']['units'] is False


def test_partial_registration_cannot_pass():
    t=read('truth.json'); p=read('prediction.json'); m=read('run-meta.json')
    p['registrations']['v1']['controls']={'c1':[0,0,0]}
    r=mod.score(t,p,m)
    assert r['metrics']['registration_coverage']==0
    assert not r['overall_pass']

def test_wrong_view_class_cannot_pass():
    t=read('truth.json'); p=read('prediction.json'); m=read('run-meta.json')
    p['views'][0]['label']='wrong'
    r=mod.score(t,p,m)
    assert r['gates']['view_detection']
    assert not r['gates']['view_classification']
    assert not r['overall_pass']

def test_missing_registration_controls_cannot_pass():
    t=read('truth.json'); p=read('prediction.json'); m=read('run-meta.json')
    p['registrations']['v1']['controls']={}
    assert not mod.score(t,p,m)['overall_pass']
