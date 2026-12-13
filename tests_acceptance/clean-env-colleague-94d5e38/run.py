"""Clean-environment colleague re-verification, browser only, fixed product 94d5e38 (Dot #106 comment 7597293767).
ONLY input: the archived synthetic package input/db1-reexport.mcase (evidence b634a0d accept-out/db1-reexport.mcase).
Its SHA-256 is checked once as an INPUT-integrity check (the input is fixed). Every other expectation is derived at runtime from
that input package or from THIS run's own outputs/records (UI text, response headers, read-only DB). No historical generated
DOCX/ZIP SHA and no historical audit seq is hard-coded.
Flow: new empty DB dir (created here, seed_demo=False) -> UI import of the input package (preview + confirm) -> UI generates ONE
Chinese DOCX ZIP from 「当次可追溯下载包」 -> close page, reopen from home -> read 「报告审计」 list.
Real sandboxed Chrome -> existing Vite UI -> real loopback FastAPI. No page/context routing, no API doubles, no direct API calls or
DB writes in place of UI. SQLite is opened strictly read-only (mode=ro) between steps.
Exit: 0 all steps done and all checks true; 1 all steps done but a check failed; 2 stopped at a step."""
import datetime,hashlib,io,json,os,platform,re,shutil,socket,sqlite3,subprocess,sys,tempfile,time,urllib.request,zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).parent
OUT=Path(os.environ['CE_OUT'])
if OUT.exists() and any(OUT.iterdir()):sys.exit('CE_OUT must be a new empty directory: '+str(OUT))
OUT.mkdir(parents=True,exist_ok=True)
PY=os.environ.get('CE_SERVICE_PYTHON',str(ROOT/'service/.venv/bin/python'));CHROME=os.environ.get('MCIS_BROWSER_BIN','/opt/google/chrome/google-chrome')
INPUT=Path(os.environ.get('CE_INPUT_PACKAGE',str(HERE/'input/db1-reexport.mcase')))
INPUT_SHA='fc410abffb3b48733dc1218e53c10d4be5268c3bec3867dc364cfb1466eaa9b6'  # fixed archived input (evidence b634a0d)
PRODUCT='94d5e38c926fda232bb987b60fa9145e4bcf01a7'
MEMBERS=['report.docx','report.json','audit.json','manifest.json']
DOCX_MIME='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
R={'product':PRODUCT,'chrome':CHROME,'sandbox':'chromium_sandbox=True, no --no-sandbox','routing':'none (no page.route/context.route)','apiDoubles':False,'steps':[],'checks':{},'failed':[],'observed':{},'pageerrors':[],'externalRequests':[],'stoppedAt':None}
def check(v,label):
 R['checks'][label]=bool(v)
 if not v:R['failed'].append(label)
def now():return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]+'Z'
def sha(b):return hashlib.sha256(b).hexdigest()
def jload(x):return json.loads(x) if isinstance(x,(str,bytes)) else x
def free():
 s=socket.socket();s.bind(('127.0.0.1',0));p=s.getsockname()[1];s.close();return p
def git(*a):
 try:return subprocess.run(['git','-C',str(ROOT),*a],capture_output=True,text=True,timeout=30).stdout.strip()
 except Exception as e:return 'ERR '+repr(e)
tmp=Path(tempfile.mkdtemp(prefix='cleanenv-'));R['tempRoot']=str(tmp);D=tmp/'db'
log=open(OUT/'services.log','w');procs=[]
def wait(url,p):
 for _ in range(600):
  if p.poll() is not None:raise RuntimeError(f'owned process exited {p.returncode}')
  try:urllib.request.urlopen(url,timeout=1);return
  except Exception:time.sleep(.1)
 raise RuntimeError('owned server unavailable: '+url)
def start(data):
 api,web=free(),free()
 env={**os.environ,'PYTHONPATH':str(ROOT/'service'),'CE_DATA':str(data),'CE_PORT':str(api),'DOTNET_CLI_HOME':str(tmp/'dotnet-home'),'MCIS_API':f'http://127.0.0.1:{api}'}
 a=subprocess.Popen([PY,'-B',str(HERE/'server.py')],env=env,stdout=log,stderr=subprocess.STDOUT);procs.append(a);wait(f'http://127.0.0.1:{api}/api/v1/health',a)
 w=subprocess.Popen(['node','node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',str(web),'--strictPort'],cwd=ROOT/'web',env=env,stdout=log,stderr=subprocess.STDOUT);procs.append(w);wait(f'http://127.0.0.1:{web}/',w)
 R['observed']['ports']={'api':api,'web':web,'apiBind':'127.0.0.1','webBind':'127.0.0.1','dataDir':str(data)}
 return f'http://127.0.0.1:{web}'
def dbstate():
 c=sqlite3.connect(f'file:{D/"mcis.db"}?mode=ro',uri=True)
 try:
  tabs=[r[0] for r in c.execute("select name from sqlite_master where type='table'")]
  rep=[(r[0],r[1]) for r in c.execute('select key,doc from investigation_reports')] if 'investigation_reports' in tabs else []
  ras=[]
  if 'report_operation_snapshots' in tabs:
   for k,d in c.execute('select key,doc from report_operation_snapshots'):
    j=jload(d);ras.append({'key':k,'auditSeq':j.get('auditSeq'),'reportId':j.get('reportId')})
  aud=[list(r) for r in c.execute('select seq,utc,action,entity_type,entity_id from audit_events order by seq')] if 'audit_events' in tabs else []
  lines={r[0]:r[1] for r in c.execute('select seq,line from audit_events')} if 'audit_events' in tabs else {}
  cases=c.execute('select count(*) from cases').fetchone()[0] if 'cases' in tabs else 0
  return {'cases':cases,'reports':len(rep),'reportVersion':{k:jload(d).get('version') for k,d in rep},
   'reportDocSha':{k:sha(d.encode() if isinstance(d,str) else d) for k,d in rep},
   'reportAuditSnapshots':sorted(ras,key=lambda x:x['auditSeq'] or 0),'reportAudit':len(ras),'audit':aud,
   'auditLineSha':{str(k):sha(v.encode()) for k,v in lines.items()},'auditLines':{str(k):v for k,v in lines.items()}}
 finally:c.close()
net=[];bodies=[];phase=['setup'];code=2;page=None;pw=None;S={}
R['startUtc']=now()
class Stop(Exception):pass
def step(name,fn):
 phase[0]=name;rec={'step':name,'start':now()};before=set(R['checks'])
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
 global page
 pg=ctx.new_page();pg.set_default_timeout(30000);reqmap={};page=pg
 def on_req(r):
  if not(r.url.startswith(origin+'/') or r.url.startswith('blob:') or r.url.startswith('data:')):R['externalRequests'].append(r.url[:300])
  e={'t':now(),'phase':phase[0],'method':r.method,'path':r.url.split(origin)[-1] if r.url.startswith(origin) else r.url[:200],'status':None};net.append(e);reqmap[r]=e
 def on_resp(r):
  e=reqmap.get(r.request)
  if e is None:return
  e['status']=r.status;p=e['path']
  if '/output-bundle' in p and not p.endswith(':preview'):
   h=r.headers;e['headers']={k:h.get(k) for k in ('content-type','content-disposition','cache-control','x-sha256','content-length')}
  if e['method']=='GET' and re.search(r'/api/v1/cases/[^/]+/reports/[^/]+/audit(\?|$)',p):
   try:
    b=r.body();bodies.append({'t':now(),'phase':phase[0],'path':p,'status':r.status,'bytes':len(b),'sha256':sha(b),'json':json.loads(b)})
   except Exception as ex:bodies.append({'t':now(),'phase':phase[0],'path':p,'status':r.status,'bodyError':repr(ex)})
 pg.on('request',on_req);pg.on('response',on_resp);pg.on('requestfailed',lambda r:reqmap.get(r,{}).update(failure=str(r.failure)))
 pg.on('pageerror',lambda e:R['pageerrors'].append(str(e)))
 return pg
def shot(name):page.screenshot(path=str(OUT/name),full_page=True)
def nav(pg,label):pg.locator('nav.nav a',has_text=label).first.click()
def ui_role(pg):pg.locator('select[title="X-MCIS-Role"]').select_option('LeadInvestigator');pg.wait_for_timeout(500)
def report_ready(pg):
 pg.wait_for_function("()=>!document.body.innerText.includes('正在载入报告数据…')",timeout=30000);pg.wait_for_timeout(800)
def open_report(pg,origin):
 pg.goto(origin+'/');pg.get_by_role('heading',name='案件大厅',exact=True).wait_for();ui_role(pg)
 item=pg.locator('ul.w8-cases li').filter(has_text=CID);item.first.wait_for()
 n=item.count();item.get_by_role('link',name='进入案件：'+TITLE,exact=True).click();pg.wait_for_url(re.compile(r'.*#/evidence\?case='+re.escape(CID)));pg.wait_for_timeout(1200)
 nav(pg,'国际格式报告');pg.wait_for_url(re.compile(r'.*#/report\?case='+re.escape(CID)));report_ready(pg)
 sel=pg.get_by_label('报告版本',exact=True);opts=sel.locator('option').all_inner_texts()
 if any(RID in o for o in opts) and RID not in sel.locator('option:checked').inner_text():
  sel.select_option(RID);pg.wait_for_url(re.compile(r'.*report='+re.escape(RID)));pg.wait_for_timeout(1200)
 report_ready(pg)
 return n,opts,sel.locator('option:checked').inner_text()
def audit_list(pg):
 panel=pg.locator('section.panel').filter(has=pg.locator('.panel-title',has_text=re.compile(r'^报告审计$')))
 panel.first.wait_for();items=panel.locator('details.rpt-audit');n=items.count();ent=[]
 for i in range(n):
  d=items.nth(i)
  if d.get_attribute('open') is None:d.locator('summary').click();pg.wait_for_timeout(200)
  s=d.locator('summary').inner_text().strip();m=re.match(r'#(\d+) ·',s)
  ent.append({'seq':int(m.group(1)) if m else None,'summary':s,'text':d.inner_text()})
 return panel.count(),ent
CID=TITLE=RID=None
try:
 # ---------- environment record ----------
 sv=subprocess.run([PY,'-c','import sys,importlib.metadata as m;print(sys.version.split()[0]);print(m.version("fastapi"));print(m.version("uvicorn"))'],capture_output=True,text=True,timeout=30).stdout.split()
 pw_v=subprocess.run([sys.executable,'-c','import importlib.metadata as m;print(m.version("playwright"))'],capture_output=True,text=True,timeout=30).stdout.strip()
 chrome_v=subprocess.run([CHROME,'--version'],capture_output=True,text=True,timeout=30).stdout.strip() if os.path.exists(CHROME) else None
 node_v=subprocess.run(['node','-v'],capture_output=True,text=True,timeout=30).stdout.strip()
 vite_v=None
 try:vite_v=json.loads((ROOT/'web/node_modules/vite/package.json').read_text())['version']
 except Exception:pass
 head=git('rev-parse','HEAD');diffp=[l for l in git('diff','--name-only',PRODUCT,'HEAD').splitlines() if l]
 status=[l for l in git('status','--porcelain','--untracked-files=all').splitlines() if l]
 R['environment']={'harnessPython':sys.version.split()[0],'servicePython':{'path':PY,'version':sv[0] if sv else None,'fastapi':sv[1] if len(sv)>1 else None,'uvicorn':sv[2] if len(sv)>2 else None},
  'node':node_v,'vite':vite_v,'playwrightPython':pw_v,'chrome':chrome_v,'platform':platform.platform(),
  'worktree':{'path':str(ROOT),'head':head,'filesChangedVsProduct':diffp,'gitStatus':status,
   'serviceVenvIsSymlink':(ROOT/'service/.venv').is_symlink(),'serviceVenvTarget':os.path.realpath(ROOT/'service/.venv'),
   'webNodeModulesIsSymlink':(ROOT/'web/node_modules').is_symlink(),'webNodeModulesTarget':os.path.realpath(ROOT/'web/node_modules')},
  'freshMachineInstall':'未验 (dependencies not installed in this run)'}
 def s0():
  inp=INPUT.read_bytes();S['inputSha']=sha(inp);S['inputBytes']=len(inp)
  check(S['inputSha']==INPUT_SHA,'S0 INPUT-integrity: archived input .mcase SHA-256 = fc410abf… (fixed archived input, evidence b634a0d)')
  z=zipfile.ZipFile(io.BytesIO(inp));mem={n:z.read(n) for n in z.namelist()}
  global CID,TITLE,RID
  man=jload(mem['manifest.json']);case=jload(mem['case.json']);CID=man['caseId'];TITLE=case['title']
  wr=jload(mem['working-records/backup.v1.json']);reps=wr.get('reports',[])
  RID=jload(reps[0]['doc']).get('reportId') if len(reps)==1 else None;S['inputReportVersion']=jload(reps[0]['doc']).get('version') if len(reps)==1 else None
  pa=[jload(l) for l in mem.get('audit/audit.jsonl',b'').decode().splitlines() if l.strip()]
  S['inputAudit']=[{'seq':a.get('seq'),'action':a.get('action'),'lineSha256':None} for a in pa]
  rawlines=[l for l in mem.get('audit/audit.jsonl',b'').decode().splitlines() if l.strip()]
  for e,l in zip(S['inputAudit'],rawlines):e['lineSha256']=sha(l.encode())
  S['inputReportSnapshotSeqs']=sorted(jload(s['doc']).get('auditSeq') for s in wr.get('reportSnapshots',[]))
  S['input']={'path':str(INPUT),'caseId':CID,'title':TITLE,'packageVersion':man.get('packageVersion'),'reportId':RID,'reportVersion':S['inputReportVersion'],
   'auditRows':len(pa),'reportSnapshots':len(wr.get('reportSnapshots',[]))}
  check(len(reps)==1 and RID is not None,'S0: input package working records carry exactly 1 report ('+str(RID)+' v'+str(S['inputReportVersion'])+')')
  check(not D.exists(),'S0: target data dir does not exist before the run (new empty DB; no prior DB copied)')
  D.mkdir()
  prod_ok=subprocess.run(['git','-C',str(ROOT),'diff','--quiet',PRODUCT,'HEAD','--','.',':!tests_acceptance',':!docs'],capture_output=True).returncode==0
  check(prod_ok and all(f.startswith(('tests_acceptance/','docs/')) for f in diffp),'S0: worktree product files identical to 94d5e38 (only tests_acceptance/ docs/ differ)')
  return S['input']
 step('S0: input integrity + derive case/report identity from input package; new empty target dir',s0)
 origin=start(D)
 S['dbAfterServiceStart']=dbstate()
 pw=sync_playwright().start()
 browser=pw.chromium.launch(executable_path=CHROME,headless=True,chromium_sandbox=True);R['browserVersion']=browser.version
 ctx=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True);page=make_page(ctx,origin)
 def s1():
  page.goto(origin+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for();ui_role(page)
  page.get_by_text('暂无案件。',exact=False).wait_for();check(page.get_by_text('暂无案件。',exact=False).count()==1,'S1: new DB starts empty (lobby shows 「暂无案件。」)')
  st=dbstate();S['dbEmpty']=st
  check(st['cases']==0 and st['reports']==0 and len(st['audit'])==0,'S1: read-only: new DB has 0 cases, 0 reports, 0 audit rows before import')
  shot('01-empty-lobby.png')
  page.get_by_role('button',name='选择基础资料包',exact=True).click()
  page.get_by_label('基础资料 .mcase 文件',exact=True).set_input_files(str(INPUT))
  page.get_by_role('button',name='上传并预览基础资料',exact=True).click();page.get_by_role('heading',name='服务端受限恢复范围预览',exact=True).wait_for()
  pv='\n'.join(page.locator('.w85-summary').all_inner_texts());S['importPreview']=pv
  check(CID in pv and S['inputSha'] in pv,'S1: import preview shows the input package case id and the input package SHA-256 (this run recomputed)')
  shot('02-import-preview.png')
  page.get_by_role('checkbox',name=re.compile('^我已核对案号')).check()
  page.get_by_role('button',name='确认首次导入',exact=True).click();page.get_by_text('已核验服务端导入回执',exact=True).wait_for(timeout=60000)
  shot('03-import-receipt.png')
  st=dbstate();S['dbAfterImport']=st
  newimp=st['audit']
  S['importAuditActions']=[a[2] for a in newimp]
  pk=[a['action'] for a in S['inputAudit']]
  check(st['cases']==1 and st['reports']==1 and st['reportVersion'].get(RID)==S['inputReportVersion'],'S1: read-only: after UI confirm, 1 case and the 1 input report ('+str(RID)+' v'+str(S['inputReportVersion'])+') restored')
  check(S['importAuditActions'][:len(pk)]==pk and S['importAuditActions'][len(pk):].count('package.import')>=1,'S1: read-only: restored audit starts with the input package audit actions '+str(pk)+'; confirm added package.import')
  db_lines=[st['auditLineSha'].get(str(a[0])) for a in st['audit'][:len(pk)]]
  check(db_lines==[a['lineSha256'] for a in S['inputAudit']],'S1: read-only: restored audit line texts byte-identical to the input package audit/audit.jsonl')
  check(sorted(x['auditSeq'] for x in st['reportAuditSnapshots'])==S['inputReportSnapshotSeqs'],'S1: read-only: restored report audit snapshots = those in the input package '+str(S['inputReportSnapshotSeqs']))
  return {'preview':pv[:3000],'auditAfterImport':S['importAuditActions']}
 step('S1: restore the archived input .mcase into the NEW EMPTY DB via existing preview/confirm import UI',s1)
 def s2():
  n,opts,opt=open_report(page,origin);S['reportOptions']=opts;S['reportOption']=opt
  check(n==1,'S2: lobby (from home) lists the restored case once')
  check(len(opts)==1 and RID in opt and f'v{S["inputReportVersion"]}' in opt,'S2: report page opens the single restored report version: '+opt)
  pc,ent=audit_list(page);S['auditListBeforeGen']=ent
  seqs_before=sorted(e['seq'] for e in ent)
  check(pc==1 and seqs_before==S['inputReportSnapshotSeqs'],'S2: 「报告审计」 list before generation shows exactly the input package report audit entries '+str(S['inputReportSnapshotSeqs']))
  panel=page.locator('section.rpt-output[aria-label="当次可追溯下载包"]');panel.wait_for()
  check(panel.count()==1,'S2: existing panel 「当次可追溯下载包」 is present')
  st=dbstate();S['dbBeforeGen']=st
  check(st['audit']==S['dbAfterImport']['audit'],'S2: opening the report wrote no audit')
  shot('04-report-before-generate.png')
  panel.get_by_label('单一文件格式').select_option('docx');panel.get_by_label('本次渲染语言').select_option('zh')
  panel.get_by_role('button',name='读取当前已保存快照（不生成）',exact=True).click()
  panel.get_by_role('button',name='生成可追溯下载包（仅一次）',exact=True).wait_for(timeout=30000)
  txt=panel.inner_text();S['previewText']=txt
  m=re.search(r'报告 (\S+) · v(\d+) · (\w+) · 原存语言 (\w+)',txt);S['previewLine']=m.group(0) if m else None
  dg=panel.locator('code').first.inner_text().strip();S['previewDigest']=dg
  check(m and m.group(1)==RID and int(m.group(2))==S['inputReportVersion'],'S2: output preview shows '+str(RID)+' v'+str(S['inputReportVersion'])+' (version from input package)')
  pv=[e for e in net if e['method']=='GET' and e['path'].endswith('/output-bundle:preview')]
  check(len(pv)==1 and pv[0]['status']==200,'S2: exactly one GET output-bundle:preview, HTTP 200')
  st=dbstate();check(st['audit']==S['dbAfterImport']['audit'] and st['reportAudit']==S['dbBeforeGen']['reportAudit'],'S2: output preview wrote no audit')
  shot('05-docx-zh-preview.png')
  panel.get_by_role('checkbox',name=re.compile('^我已核对已保存快照')).check()
  with page.expect_download(timeout=90000) as dl:panel.get_by_role('button',name='生成可追溯下载包（仅一次）',exact=True).click()
  d=dl.value;S['suggested']=d.suggested_filename;pth=OUT/'report-output.zip';d.save_as(str(pth));zb=pth.read_bytes()
  S['zipBytes']=len(zb);S['zipSha']=sha(zb)  # recomputed from THIS run's downloaded bytes
  panel.get_by_text('ZIP结构、成员摘要和本次请求绑定已校验',exact=False).wait_for(timeout=30000)
  msg=[t for t in panel.locator('p[role=status]').all_inner_texts() if 'ZIP结构' in t];S['uiMessage']=msg[-1] if msg else ''
  posts=[e for e in net if e['method']=='POST' and e['path'].endswith('/output-bundle')];S['postNet']=posts
  hdr=(posts[-1].get('headers') or {}) if posts else {}
  check(len(posts)==1 and posts[0]['status']==200,'S2: exactly one POST output-bundle, HTTP 200')
  check(S['suggested']=='report-output.zip' and S['zipSha']==hdr.get('x-sha256') and S['zipSha'] in S['uiMessage'],'S2: saved download report-output.zip; SHA-256 recomputed from downloaded bytes = X-Sha256 response header = SHA shown in UI')
  z=zipfile.ZipFile(io.BytesIO(zb));names=z.namelist();zm={n:z.read(n) for n in names};S['zipMembers']=names
  check(names==MEMBERS and z.testzip() is None,'S2: downloaded ZIP has exactly 4 members report.docx/report.json/audit.json/manifest.json, CRC ok')
  bman=jload(zm['manifest.json']);S['bundleManifest']=bman
  mm=bman.get('members') or []
  okm=bman.get('format')=='MCIS-REPORT-OUTPUT-BUNDLE' and bman.get('caseId')==CID and bman.get('reportId')==RID and bman.get('outputFormat')=='docx' and bman.get('language')=='zh'
  okm=okm and len(mm)==3 and all(mm[i]['name']==MEMBERS[i] and mm[i]['byteLength']==len(zm[MEMBERS[i]]) and mm[i]['sha256']==sha(zm[MEMBERS[i]]) for i in range(3)) and mm[0]['mediaType']==DOCX_MIME
  check(okm,'S2: manifest = docx/zh for this case/report; member lengths and SHA-256 recomputed from downloaded bytes match')
  docx=zm['report.docx'];S['docxBytes']=len(docx);S['docxSha']=sha(docx);(OUT/'report.docx').write_bytes(docx)
  for nme in ('report.json','audit.json','manifest.json'):(OUT/('bundle-'+nme)).write_bytes(zm[nme])
  rj=jload(zm['report.json']);S['reportJsonSha']=sha(zm['report.json'])
  check(rj.get('reportId')==RID and rj.get('version')==S['inputReportVersion'] and rj.get('caseId')==CID and S['reportJsonSha']==dg,'S2: report.json = '+str(RID)+' v'+str(S['inputReportVersion'])+'; its SHA-256 = output preview digest')
  au=jload(zm['audit.json']);line=jload(au['line']);reason=jload(line['reason'])
  S['bundleAudit']={'seq':au['seq'],'action':line['action'],'reason':reason,'lineSha256':sha(au['line'].encode()),'lineSha256Field':au.get('lineSha256')}
  check(line['action']=='report.export' and line['entity_id']==RID and sha(au['line'].encode())==au['lineSha256'] and reason.get('documentSha256')==S['docxSha'] and reason.get('reportDocumentSha256')==S['reportJsonSha'] and reason.get('format')=='docx' and reason.get('lang')=='zh','S2: audit.json in ZIP = one report.export for this report; line hash ok; binds THIS run DOCX SHA and report digest')
  dz=zipfile.ZipFile(io.BytesIO(docx));dok=dz.testzip() is None and 'word/document.xml' in dz.namelist()
  root=ET.fromstring(dz.read('word/document.xml'));W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
  text=''.join(t.text or '' for t in root.iter(W+'t'));S['docxTextChars']=len(text);S['docxTextHead']=text[:400]
  S['docxCjkChars']=sum(1 for ch in text if '\u4e00'<=ch<='\u9fff')
  pd=subprocess.run([PY,'-c','import sys,io,docx;d=docx.Document(io.BytesIO(sys.stdin.buffer.read()));print(len(d.paragraphs),len(d.tables))'],input=docx,capture_output=True,timeout=60)
  S['pythonDocx']={'rc':pd.returncode,'out':pd.stdout.decode().strip(),'err':pd.stderr.decode()[-300:]}
  check(dok and S['docxCjkChars']>50 and CID in text and pd.returncode==0,'S2: DOCX is valid OOXML, word/document.xml parses, has Chinese body text and the case id; python-docx opens it')
  st=dbstate();S['dbAfterGen']=st;base=S['dbAfterImport']['audit'];new=st['audit'][len(base):];S['newAuditAtGen']=new
  newseq=au['seq']
  check(st['audit'][:len(base)]==base and [a[2] for a in new]==['report.export'] and new[0][0]==newseq and st['reportAudit']==S['dbBeforeGen']['reportAudit']+1,'S2: one generation added exactly one report.export audit row (DB seq = audit.json seq '+str(newseq)+'); report audit snapshots +1; earlier audit rows unchanged')
  dbl=st['auditLines'].get(str(newseq))
  check(dbl is not None and dbl==au['line'],'S2: read-only: DB audit line for the new seq is byte-identical to audit.json line in the downloaded ZIP')
  check(st['reports']==1 and st['reportVersion'].get(RID)==S['inputReportVersion'] and st['reportDocSha']==S['dbAfterImport']['reportDocSha'],'S2: report not regenerated: still 1 report, same version, stored report doc unchanged')
  S['reportAuditSeqsAfterGen']=sorted(x['auditSeq'] for x in st['reportAuditSnapshots'])
  shot('06-docx-zh-generated.png')
  return {'zip':[S['zipBytes'],S['zipSha']],'docx':[S['docxBytes'],S['docxSha']],'newAuditSeq':newseq,'auditListBeforeGen':[e['summary'] for e in ent]}
 step('S2: open restored report; preview DOCX/中文; generate ONE Chinese DOCX ZIP; save and inspect downloaded bytes',s2)
 ctx.close()
 ctx=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=False);page=make_page(ctx,origin)
 def s3():
  n,opts,opt=open_report(page,origin);S['reopenReportOption']=opt
  check(n==1 and len(opts)==1 and opt==S['reportOption'],'S3: reopen from home (new browser context): same single report version: '+opt)
  pc,ent=audit_list(page);S['auditListReopen']=ent
  seqs=sorted(e['seq'] for e in ent);newseq=S['bundleAudit']['seq']
  exp=sorted(S['inputReportSnapshotSeqs']+[newseq])
  check(pc==1 and seqs==exp,'S3: 「报告审计」 list after reopen = original entries '+str(S['inputReportSnapshotSeqs'])+' + this run new entry #'+str(newseq))
  ne=[e for e in ent if e['seq']==newseq];nt=ne[0]['text'] if ne else ''
  check(len(ne)==1 and 'report.export' in ne[0]['summary'] and S['docxSha'] in nt,'S3: new entry is report.export and its expanded text shows THIS run DOCX SHA-256')
  check(S['reportJsonSha'] in nt,'S3: new entry expanded text shows THIS run report document digest')
  for e in ent:e_ok=True
  # original entries unchanged: compare with the list read before generation in S2
  before={e['seq']:e for e in S['auditListBeforeGen']}
  same=all(any(x['seq']==s and x['text']==before[s]['text'] for x in ent) for s in before)
  check(same,'S3: original report audit entries unchanged (same text as read before generation)')
  if ne:page.locator('details.rpt-audit').nth([e['seq'] for e in ent].index(newseq)).scroll_into_view_if_needed()
  shot('07-reopen-report-audit-list.png')
  ok=[b for b in bodies if b.get('status')==200 and b.get('phase','').startswith('S3')]
  gseqs=sorted({e.get('auditEvent',{}).get('seq') for b in ok for e in (b.get('json') or []) if isinstance(e,dict)})
  S['reopenAuditGetSeqs']=gseqs
  check(len(ok)>=1 and gseqs==exp,'S3: browser GET …/reports/<report>/audit responded 200 with seqs '+str(exp))
  st=dbstate();S['dbReopen']=st
  check(st['audit']==S['dbAfterGen']['audit'] and st['reportAudit']==S['dbAfterGen']['reportAudit'],'S3: read-only: reopen added no audit rows (audit and report audit = after generation)')
  return {'summaries':[e['summary'] for e in ent],'auditGetSeqs':gseqs}
 step('S3: close page, reopen from home read-only; read 「报告审计」 list and compare with this run records',s3)
 code=0 if not R['failed'] else 1
except Stop:code=2
except Exception as e:R['exception']=repr(e)[:2000];code=2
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
  check_in=sha(INPUT.read_bytes())==INPUT_SHA;pc['POST: input package file unchanged (SHA-256 fc410abf…)']=check_in
  if (D/'mcis.db').exists():
   st=dbstate();R['dbReadOnlyAfter']=st
   pc['POST-RO: after services stop, audit = audit after generation (reopen wrote nothing)']=st['audit']==S.get('dbAfterGen',{}).get('audit')
   base=S.get('dbAfterImport',{}).get('audit',[])
   pc['POST-RO: audit rows restored by import still present unchanged']=[a for a in st['audit'] if a in base]==base and len(base)>0
 except Exception as e:R['postRunError']=repr(e);pc['POST-RO: inspection completed']=False
 api_writes=[e for e in net if e['method'] in ('POST','PUT','PATCH','DELETE')]
 R['networkSummary']={'total':len(net),'byMethod':{m:sum(1 for e in net if e['method']==m) for m in sorted({e['method'] for e in net})},
  'byPhase':{p:len([e for e in net if e['phase']==p]) for p in dict.fromkeys(e['phase'] for e in net)},
  'writes':[{'phase':e['phase'],'method':e['method'],'path':e['path'],'status':e['status']} for e in api_writes],
  'noResponse':[{'phase':e['phase'],'method':e['method'],'path':e['path'],'failure':e.get('failure')} for e in net if e['status'] is None],
  'demo404':sum(1 for e in net if e['status']==404 and 'DEMO' in e['path']),'externalRequests':len(R['externalRequests']),'pageerrors':len(R['pageerrors'])}
 s3w=[e for e in api_writes if e['phase'].startswith('S3')]
 pc['POST-RO: reopen phase S3 had zero POST/PUT/PATCH/DELETE requests']=len(s3w)==0 and R['stoppedAt'] is None
 R['postRunReadOnlyChecks']=pc
 if code==0 and not all(pc.values()):code=1
 R['endUtc']=now()
 R['auditGetBodies']=bodies
 R['summary']={k:v for k,v in S.items() if k not in ('dbEmpty','dbAfterServiceStart')};R['exitCode']=code
 (OUT/'network.json').write_text(json.dumps(net,ensure_ascii=False,indent=1))
 R['screenshots']={f.name:sha(f.read_bytes()) for f in sorted(OUT.glob('*.png'))}
 (OUT/'receipt.json').write_text(json.dumps(R,ensure_ascii=False,indent=1,default=str))
 (OUT/'exit.txt').write_text(str(code)+'\n')
 print(json.dumps({'steps':[(s['step'][:60],s['result']) for s in R['steps']],'stoppedAt':R['stoppedAt'],'passed':sum(R['checks'].values()),'total':len(R['checks']),'failed':R['failed'],'postRun':pc,'zip':[S.get('zipBytes'),S.get('zipSha')],'docx':[S.get('docxBytes'),S.get('docxSha')],'exit':code},ensure_ascii=False))
sys.exit(code)
