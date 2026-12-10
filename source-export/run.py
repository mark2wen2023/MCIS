"""Report-audit readback, browser only, fixed product 94d5e38 (Dot #106 comment 7591724914).
DB = fresh byte copy of the working DB left by the formal restored-DOCX export run 88b4b84 (/tmp/rdocx-ay4zczeu/db). The original dir is
hashed (all files incl. -wal/-shm) before and after and is never opened by a service. Real sandboxed Chrome -> existing Vite UI -> real
loopback FastAPI. No page/context routing or interception, no API doubles, no direct API calls or DB writes in place of UI steps.
Request/response listeners only. Read-only: no ZIP generation, no import, no report regeneration. Between steps the copy is read with
mode=ro (SQLite file). Exit: 0 all steps done and all checks true; 1 all steps done but a check failed (incl. UI did not show the 3rd
entry); 2 stopped at a step (exception / no UI / formal DB missing)."""
import datetime,hashlib,json,os,re,shutil,socket,sqlite3,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).parent
OUT=Path(os.environ['AR_OUT']);OUT.mkdir(parents=True,exist_ok=True)
PY=os.environ['AR_SERVICE_PYTHON'];SEED=Path(os.environ['AR_SOURCE_DB']);CHROME=os.environ.get('MCIS_BROWSER_BIN','/opt/google/chrome/google-chrome')
CID='SYN-W102-UI-001';TITLE='Synthetic W10.2 first track UI recheck'
RID='RPT-fed4483300944b529989';VLABEL='IMO 格式 · 中英双语 · v1 · Draft · RPT-fed4483300944b529989'
DOCX_SHA='50c72c9f70adb3de1a2b4896533a54ea3c56c2a9441e42931987e2d9b0956111'
REPORT_DOC_SHA='00f9f73e670ae7d6eff2eff873db0b8cb0313e410b2f7d8581dc495baaaacf1f'
SEQ16_LINE_SHA='98758b0aa4227fbbf27b81dc38ff10b8b2f15d172f4920750a6d6594da4016bf'
R={'chrome':CHROME,'sandbox':'chromium_sandbox=True, no --no-sandbox','routing':'none (no page.route/context.route)','apiDoubles':False,'steps':[],'checks':{},'failed':[],'observed':{},'pageerrors':[],'externalRequests':[],'stoppedAt':None}
def check(v,label):
 R['checks'][label]=bool(v)
 if not v:R['failed'].append(label)
def now():return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]+'Z'
def sha(b):return hashlib.sha256(b).hexdigest()
def tree(p):return {str(f.relative_to(p)):sha(f.read_bytes()) for f in sorted(Path(p).rglob('*')) if f.is_file()}
def free():
 s=socket.socket();s.bind(('127.0.0.1',0));p=s.getsockname()[1];s.close();return p
tmp=Path(tempfile.mkdtemp(prefix='auditread-'));R['tempRoot']=str(tmp);D=tmp/'db'
log=open(OUT/'services.log','w');procs=[]
def wait(url,p):
 for _ in range(600):
  if p.poll() is not None:raise RuntimeError(f'owned process exited {p.returncode}')
  try:urllib.request.urlopen(url,timeout=1);return
  except Exception:time.sleep(.1)
 raise RuntimeError('owned server unavailable: '+url)
def start(data):
 api,web=free(),free()
 env={**os.environ,'PYTHONPATH':str(ROOT/'service'),'AR_DATA':str(data),'AR_PORT':str(api),'DOTNET_CLI_HOME':str(tmp/'dotnet-home'),'MCIS_API':f'http://127.0.0.1:{api}'}
 a=subprocess.Popen([PY,'-B',str(HERE/'server.py')],env=env,stdout=log,stderr=subprocess.STDOUT);procs.append(a);wait(f'http://127.0.0.1:{api}/api/v1/health',a)
 w=subprocess.Popen(['node','node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',str(web),'--strictPort'],cwd=ROOT/'web',env=env,stdout=log,stderr=subprocess.STDOUT);procs.append(w);wait(f'http://127.0.0.1:{web}/',w)
 R['observed']['ports']={'api':api,'web':web,'dataDir':str(data)}
 return f'http://127.0.0.1:{web}'
def dbstate():
 c=sqlite3.connect(f'file:{D/"mcis.db"}?mode=ro',uri=True)
 try:
  rep=[(r[0],r[1]) for r in c.execute('select key,doc from investigation_reports')]
  ras=[]
  for k,d in c.execute('select key,doc from report_operation_snapshots'):
   j=json.loads(d);ras.append({'key':k,'auditSeq':j.get('auditSeq'),'reportId':j.get('reportId'),'summary':j.get('summary')})
  lines=[]
  for seq,utc,op,role,act,ph,line in c.execute('select seq,utc,operator,role,action,prev_hash,line from audit_events where seq in (6,7,16) order by seq'):
   lines.append({'seq':seq,'utc':utc,'operator':op,'role':role,'action':act,'prevHash':ph,'lineSha256':sha(line.encode()),'line':line})
  return {'reports':len(rep),'reportVersion':{k:json.loads(d).get('version') for k,d in rep},
          'reportAuditSnapshots':sorted(ras,key=lambda x:x['auditSeq'] or 0),'reportAudit':len(ras),
          'audit':[list(r) for r in c.execute('select seq,utc,action,entity_type,entity_id from audit_events order by seq')],'reportLines':lines}
 finally:c.close()
net=[];bodies=[];phase=['setup'];code=2;page=None;pw=None;S={}
pre={'servicePython':PY,'viteEntry':str(ROOT/'web/node_modules/vite/bin/vite.js'),'chrome':CHROME,'sourceFormalDb':str(SEED/'mcis.db')}
R['preflight']={k:{'path':v,'exists':bool(v) and os.path.exists(v)} for k,v in pre.items()}
class Stop(Exception):pass
def step(name,fn):
 phase[0]=name;t=now();rec={'step':name,'start':t};before=set(R['checks'])
 try:
  rec['detail']=fn();rec['checks']={k:R['checks'][k] for k in R['checks'] if k not in before};rec['result']='browser-passed' if all(rec['checks'].values()) else 'failed'
 except Exception as e:
  rec['checks']={k:R['checks'][k] for k in R['checks'] if k not in before};rec['result']='stopped';rec['error']=repr(e)[:2000];R['stoppedAt']=name
  try:
   if page:page.screenshot(path=str(OUT/f'99-stop-{len(R["steps"])+1:02d}.png'),full_page=True);rec['stopUrl']=page.url;rec['stopVisibleText']=page.locator('body').inner_text()[:6000]
  except Exception as e2:rec['failureCapture']=repr(e2)
  R['steps'].append(rec);raise Stop(name)
 rec['end']=now();R['steps'].append(rec)
def make_page(ctx,origin):
 pg=ctx.new_page();pg.set_default_timeout(30000);reqmap={}
 def on_req(r):
  if not(r.url.startswith(origin+'/') or r.url.startswith('blob:') or r.url.startswith('data:')):R['externalRequests'].append(r.url[:300])
  e={'t':now(),'phase':phase[0],'method':r.method,'path':r.url.split(origin)[-1] if r.url.startswith(origin) else r.url[:200],'status':None};net.append(e);reqmap[r]=e
 def on_resp(r):
  e=reqmap.get(r.request)
  if e is not None:
   e['status']=r.status
   p=e['path']
   if re.search(r'/api/v1/cases/[^/]+/reports/'+re.escape(RID)+r'/audit(\?|$)',p) and e['method']=='GET':
    try:
     b=r.body();bodies.append({'t':now(),'path':p,'status':r.status,'bytes':len(b),'sha256':sha(b),'json':json.loads(b)})
    except Exception as ex:bodies.append({'t':now(),'path':p,'status':r.status,'bodyError':repr(ex)})
 pg.on('request',on_req);pg.on('response',on_resp);pg.on('requestfailed',lambda r:reqmap.get(r,{}).update(failure=str(r.failure)))
 pg.on('pageerror',lambda e:R['pageerrors'].append(str(e)))
 return pg
def shot(name):page.screenshot(path=str(OUT/name),full_page=True)
def nav(pg,label):pg.locator('nav.nav a',has_text=label).first.click()
def ui_role(pg):pg.locator('select[title="X-MCIS-Role"]').select_option('LeadInvestigator');pg.wait_for_timeout(500)
def report_ready(pg):
 pg.wait_for_function("()=>!document.body.innerText.includes('正在载入报告数据…')",timeout=30000);pg.wait_for_timeout(800)
try:
 missing=[k for k,v in R['preflight'].items() if not v['exists']]
 if missing:raise RuntimeError('preflight: required local file missing (no install performed): '+', '.join(missing))
 seed_before=tree(SEED);R['observed']['originalTreeBefore']=seed_before
 def s0():
  shutil.copytree(SEED,D);check(tree(D)==seed_before,'S0: working DB is a fresh byte-identical copy of the formal 88b4b84 export DB dir')
  st=dbstate();S['db0']=st
  seqs=[x['auditSeq'] for x in st['reportAuditSnapshots']]
  check(st['reports']==1 and st['reportVersion'].get(RID)==1 and seqs==[6,7,16],'S0: read-only: 1 report '+RID+' v1; report audit snapshots for audit seq 6, 7, 16 (3 rows)')
  l16=[x for x in st['reportLines'] if x['seq']==16]
  check(len(l16)==1 and l16[0]['action']=='report.export' and l16[0]['lineSha256']==SEQ16_LINE_SHA and DOCX_SHA in l16[0]['line'],'S0: read-only: audit seq 16 = report.export, line SHA-256 98758b0a…, binds DOCX 50c72c9f…')
  return {'reportAuditSeqs':seqs,'auditMaxSeq':st['audit'][-1][0] if st['audit'] else None}
 step('S0 read-only: fresh byte copy of the formal restored-DOCX export DB',s0)
 origin=start(D)
 S['dbAfterServiceStart']=dbstate()
 pw=sync_playwright().start()
 browser=pw.chromium.launch(executable_path=CHROME,headless=True,chromium_sandbox=True);R['browserVersion']=browser.version
 ctx=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=False);page=make_page(ctx,origin)
 def s1():
  page.goto(origin+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for();ui_role(page)
  shot('01-home-lobby.png')
  item=page.locator('ul.w8-cases li').filter(has_text=CID);item.first.wait_for();check(item.count()==1,'S1: lobby (from home) lists the case once')
  item.get_by_role('link',name='进入案件：'+TITLE,exact=True).click();page.wait_for_url(re.compile(r'.*#/evidence\?case='+CID));page.wait_for_timeout(1200)
  nav(page,'国际格式报告');page.wait_for_url(re.compile(r'.*#/report\?case='+CID));report_ready(page)
  sel=page.get_by_label('报告版本',exact=True);opts=sel.locator('option').all_inner_texts();R['observed']['reportOptions']=opts
  if any(RID in o for o in opts) and RID not in sel.locator('option:checked').inner_text():
   sel.select_option(RID);page.wait_for_url(re.compile(r'.*report='+re.escape(RID)));page.wait_for_timeout(1200)
  report_ready(page)
  opt=sel.locator('option:checked').inner_text();S['reportOption']=opt
  check(opt==VLABEL and len(opts)==1,'S1: report page opens the single original version '+VLABEL)
  shot('02-report-v1-opened.png')
  return {'option':opt,'options':opts,'url':page.url}
 step('S1: home -> lobby -> case -> report page, reopen original report v1',s1)
 def s2():
  panel=page.locator('section.panel').filter(has=page.locator('.panel-title',has_text=re.compile(r'^报告审计$')))
  panel.first.wait_for();check(panel.count()==1,'S2: existing panel 「报告审计」 is present once on the report page')
  items=panel.locator('details.rpt-audit');n=items.count()
  sums=[items.nth(i).locator('summary').inner_text().strip() for i in range(n)]
  S['auditListSummaries']=sums;S['auditListCount']=n
  check(any(re.match(r'#6 ·',s) for s in sums),'S2: 「报告审计」 list still shows #6')
  check(any(re.match(r'#7 ·',s) for s in sums),'S2: 「报告审计」 list still shows #7')
  i16=[i for i,s in enumerate(sums) if re.match(r'#16 ·',s)]
  check(n==3 and len(i16)==1,'S2: 「报告审计」 list shows exactly 3 entries incl. the new #16 (the 3rd report audit entry)')
  entries=[]
  for i in range(n):
   d=items.nth(i)
   if d.get_attribute('open') is None:d.locator('summary').click();page.wait_for_timeout(200)
   entries.append({'summary':sums[i],'text':d.inner_text()})
  S['auditListEntries']=entries
  t16=entries[i16[0]]['text'] if i16 else ''
  check(bool(i16) and 'report.export' in sums[i16[0]] and DOCX_SHA in t16,'S2: #16 is report.export and its expanded text shows DOCX digest 50c72c9f…')
  check(bool(i16) and REPORT_DOC_SHA in t16,'S2: #16 expanded text shows report document digest 00f9f73e…')
  if i16:items.nth(i16[0]).scroll_into_view_if_needed()
  shot('03-report-audit-list-expanded.png')
  S['auditGetResponses']=bodies
  ok=[b for b in bodies if b.get('status')==200]
  gseqs=sorted({e.get('auditEvent',{}).get('seq') for b in ok for e in (b.get('json') or []) if isinstance(e,dict)})
  S['auditGetSeqs']=gseqs
  check(len(ok)>=1 and gseqs==[6,7,16],'S2: browser GET …/reports/'+RID+'/audit responded 200 with entries seq 6, 7, 16')
  st=dbstate();S['db2']=st
  check(st['audit']==S['db0']['audit'] and st['reportAudit']==3,'S2: read-only: audit and report audit unchanged after opening the report and the list')
  return {'summaries':sums,'auditGetSeqs':gseqs}
 step('S2: read existing 「报告审计」 list: old #6/#7 and new #16 with digests',s2)
 code=0 if not R['failed'] else 1
except Stop:code=2
except Exception as e:R['exception']=repr(e);code=2
finally:
 try:
  if pw:pw.stop()
 except Exception as e:R['playwrightStopError']=repr(e)
 for p in procs:
  if p.poll() is None:
   p.terminate()
   try:p.wait(10)
   except subprocess.TimeoutExpired:p.kill()
 log.close()
 pc={}
 try:
  pc['POST-RO: original formal export DB dir unchanged after run (all files incl. -wal/-shm)']=tree(SEED)==R['observed'].get('originalTreeBefore')
  if D.exists():
   st=dbstate();R['dbReadOnlyAfter']=st
   pc['POST-RO: after services stop, copy audit = pre-run audit (no new rows)']=st['audit']==S.get('db0',{}).get('audit')
   pc['POST-RO: report audit rows = 3 (seq 6, 7, 16), still 1 report v1']=[x['auditSeq'] for x in st['reportAuditSnapshots']]==[6,7,16] and st['reports']==1
 except Exception as e:R['postRunError']=repr(e);pc['POST-RO: inspection completed']=False
 posts=[e for e in net if e['method'] not in ('GET','HEAD') and not e['path'].startswith('/src/') ]
 api_posts=[e for e in net if e['method'] in ('POST','PUT','PATCH','DELETE')]
 R['networkSummary']={'total':len(net),'byMethod':{m:sum(1 for e in net if e['method']==m) for m in sorted({e['method'] for e in net})},
  'writeMethods':[{'method':e['method'],'path':e['path'],'status':e['status']} for e in api_posts],
  'apiGets':[{'path':e['path'],'status':e['status'],'failure':e.get('failure')} for e in net if e['method']=='GET' and e['path'].startswith('/api/')],
  'noResponse':[{'method':e['method'],'path':e['path'],'failure':e.get('failure')} for e in net if e['status'] is None]}
 pc['POST-RO: zero POST/PUT/PATCH/DELETE requests in the browser']=len(api_posts)==0
 R['postRunReadOnlyChecks']=pc
 if code==0 and not all(pc.values()):code=1
 R['auditGetBodies']=bodies
 R['summary']=S;R['exitCode']=code
 (OUT/'network.json').write_text(json.dumps(net,ensure_ascii=False,indent=1))
 R['screenshots']={f.name:sha(f.read_bytes()) for f in sorted(OUT.glob('*.png'))}
 (OUT/'receipt.json').write_text(json.dumps(R,ensure_ascii=False,indent=1,default=str))
 print(json.dumps({'steps':[(s['step'],s['result']) for s in R['steps']],'stoppedAt':R['stoppedAt'],'passed':sum(R['checks'].values()),'total':len(R['checks']),'failed':R['failed'],'postRunReadOnly':pc,'auditList':S.get('auditListSummaries'),'writeMethods':R['networkSummary']['writeMethods'],'exit':code},ensure_ascii=False))
sys.exit(code)
