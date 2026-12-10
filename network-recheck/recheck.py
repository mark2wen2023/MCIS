import json,re,collections,sys
net=json.load(open(sys.argv[1]))
detail=re.compile(r'^/api/v\d+/cases/[^/?#]+')   # per-case endpoint (case detail and everything under /cases/<id>)
lst=re.compile(r'^/api/v\d+/cases/?(\?.*)?$')     # case list: not counted
ph=collections.OrderedDict()
for e in net:
    d=ph.setdefault(e['phase'],{'total_requests':0,'api_requests':0,'case_list':0,'case_detail':0,'case_detail_no_response':0,'all_no_response':0})
    d['total_requests']+=1
    p=e['path']
    if '/api/' in p:d['api_requests']+=1
    if lst.match(p):d['case_list']+=1
    if detail.match(p):
        d['case_detail']+=1
        if e.get('status') is None:d['case_detail_no_response']+=1
    if e.get('status') is None:d['all_no_response']+=1
print(json.dumps(ph,ensure_ascii=False,indent=1))
