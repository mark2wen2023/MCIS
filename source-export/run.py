"""Restored-case Chinese DOCX delivery, browser only, fixed product 94d5e38.
DB = byte copy of the DB2 restored through the UI in run 27a518b (evidence b634a0d); the original dir is hashed before/after and
never opened by a service. Real sandboxed Chrome -> existing Vite UI -> real loopback FastAPI. No page/context routing or
interception, no API doubles, no direct API calls or DB writes in place of UI steps. Request/response listeners only. Between
steps and after the run the SQLite file is opened strictly read-only (mode=ro) to count audit rows.
One report v1 is opened; the existing panel 「当次可追溯下载包」 previews once and generates ONE Chinese DOCX ZIP; the browser
download is saved and its bytes inspected locally. No report draft regeneration, no fault injection, no permission bypass.
Exit: 0 all steps done and all checks true; 1 all steps done but a check failed; 2 stopped at a step (exception / no UI)."""
import datetime,hashlib,io,json,os,re,shutil,socket,sqlite3,subprocess,sys,tempfile,time,urllib.request,zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).parent
OUT=Path(os.environ['RD_OUT']);OUT.mkdir(parents=True,exist_ok=True)
PY=os.environ['RD_SERVICE_PYTHON'];SEED=Path(os.environ['RD_SOURCE_DB2']);CHROME=os.environ.get('MCIS_BROWSER_BIN','/opt/google/chrome/google-chrome')
CID='SYN-W102-UI-001';TITLE='Synthetic W10.2 first track UI recheck'
RID='RPT-fed4483300944b529989';VLABEL='IMO 格式 · 中英双语 · v1 · Draft · RPT-fed4483300944b529989'
REEXPORT_SHA='fc410abffb3b48733dc1218e53c10d4be5268c3bec3867dc364cfb1466eaa9b6'
MEMBERS=['report.docx','report.json','audit.json','manifest.json']
DOCX_MIME='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
DOT={'zipSha':'d07e7189e96258403288d369335114abc82f27f326df3e09af70211301cb9bce','zipBytes':59992,'docxSha':'6024e8eb98f7b13c0f90025e1d034f39ffc430a543a617ab95519895129a7ec4','docxBytes':39270}
R={'chrome':CHROME,'sandbox':'chromium_sandbox=True, no --no-sandbox','routing':'none (no page.route/context.route)','apiDoubles':False,'steps':[],'checks':{},'failed':[],'observed':{},'pageerrors':[],'externalRequests':[],'stoppedAt':None}
def check(v,label):
 R['checks'][label]=bool(v)
 if not v:R['failed'].append(label)
def now():return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]+'Z'
def sha(b):return hashlib.sha256(b).hexdigest()
def tree(p):return {str(f.relative_to(p)):sha(f.read_bytes()) for f in sorted(Path(p).rglob('*')) if f.is_file()}
def free():
 s=socket.socket();s.bind(('127.0.0.1',0));p=s.getsockname()[1];s.close();return p
tmp=Path(tempfile.mkdtemp(prefix='rdocx-'));R['tempRoot']=str(tmp);D=tmp/'db'
log=open(OUT/'services.log','w');procs=[]
def wait(url,p):
 for _ in range(600):
  if p.poll() is not None:raise RuntimeError(f'owned process exited {p.returncode}')
  try:urllib.request.urlopen(url,timeout=1);return
  except Exception:time.sleep(.1)
 raise RuntimeError('owned server unavailable: '+url)
def start(data):
 api,web=free(),free()
 env={**os.environ,'PYTHONPATH':str(ROOT/'service'),'RD_DATA':str(data),'RD_PORT':str(api),'DOTNET_CLI_HOME':str(tmp/'dotnet-home'),'MCIS_API':f'http://127.0.0.1:{api}'}
 a=subprocess.Popen([PY,'-B',str(HERE/'server.py')],env=env,stdout=log,stderr=subprocess.STDOUT);procs.append(a);wait(f'http://127.0.0.1:{api}/api/v1/health',a)
 w=subprocess.Popen(['node','node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',str(web),'--strictPort'],cwd=ROOT/'web',env=env,stdout=log,stderr=subprocess.STDOUT);procs.append(w);wait(f'http://127.0.0.1:{web}/',w)
 R['observed']['ports']={'api':api,'web':web,'dataDir':str(data)}
 return f'http://127.0.0.1:{web}'
def dbstate():
 c=sqlite3.connect(f'file:{D/"mcis.db"}?mode=ro',uri=True)
 try:
  rep=[(r[0],r[1]) for r in c.execute('select key,doc from investigation_reports')]
  return {'reports':len(rep),'reportDocSha':{k:sha(d.encode() if isinstance(d,str) else d) for k,d in rep},
          'reportVersion':{k:json.loads(d).get('version') for k,d in rep},
          'reportAudit':c.execute('select count(*) from report_operation_snapshots').fetchone()[0],
          'audit':[list(r) for r in c.execute('select seq,utc,action,entity_type,entity_id from audit_events order by seq')]}
 finally:c.close()
net=[];phase=['setup'];code=2;page=None;pw=None;S={}
pre={'servicePython':PY,'viteEntry':str(ROOT/'web/node_modules/vite/bin/vite.js'),'chrome':CHROME,'sourceDb2':str(SEED/'mcis.db')}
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
   if '/output-bundle' in e['path']:
    h=r.headers;e['headers']={k:h.get(k) for k in ('content-type','content-disposition','cache-control','x-sha256','content-length')}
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
 if missing:raise RuntimeError('preflight: required local runtime missing (no install performed): '+', '.join(missing))
 seed_before=tree(SEED);R['observed']['seedTreeBefore']=seed_before
 def s0():
  shutil.copytree(SEED,D);check(tree(D)==seed_before,'S0: working DB is a byte-identical copy of the DB2 dir restored in run 27a518b')
  ob=D/f'blobs/{CID}/_package_intake/source.mcase';S['intakeSha']=sha(ob.read_bytes()) if ob.exists() else None
  check(S['intakeSha']==REEXPORT_SHA,'S0: read-only: DB2 copy retains intake package fc410abf (= b634a0d accept-out/db1-reexport.mcase)')
  st=dbstate();S['db0']=st
  check(st['reports']==1 and st['reportVersion'].get(RID)==1 and st['reportAudit']==2,'S0: read-only: 1 report '+RID+' v1, report audit rows = 2')
  return {'intakeSha':S['intakeSha'],'auditMaxSeq':st['audit'][-1][0] if st['audit'] else None,'reportAudit':st['reportAudit']}
 step('S0 read-only: byte copy of restored DB2 (no rebuild)',s0)
 origin=start(D)
 pw=sync_playwright().start()
 browser=pw.chromium.launch(executable_path=CHROME,headless=True,chromium_sandbox=True);R['browserVersion']=browser.version
 ctx=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True);page=make_page(ctx,origin)
 def s1():
  page.goto(origin+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for();ui_role(page)
  item=page.locator('ul.w8-cases li').filter(has_text=CID);item.first.wait_for();check(item.count()==1,'S1: lobby (from home) lists the restored case once')
  item.get_by_role('link',name='进入案件：'+TITLE,exact=True).click();page.wait_for_url(re.compile(r'.*#/evidence\?case='+CID));page.wait_for_timeout(1200)
  nav(page,'国际格式报告');page.wait_for_url(re.compile(r'.*#/report\?case='+CID));report_ready(page)
  sel=page.get_by_label('报告版本',exact=True);opts=sel.locator('option').all_inner_texts();R['observed']['reportOptions']=opts
  if any(RID in o for o in opts):
   sel.select_option(RID);page.wait_for_url(re.compile(r'.*report='+re.escape(RID)));page.wait_for_timeout(1200)
  opt=sel.locator('option:checked').inner_text();S['reportOption']=opt
  check(opt==VLABEL and len(opts)==1,'S1: report page opens the single original version '+VLABEL)
  panel=page.locator('section.rpt-output[aria-label="当次可追溯下载包"]');panel.wait_for()
  check(panel.count()==1 and '当次可追溯下载包' in panel.inner_text(),'S1: existing panel 「当次可追溯下载包」 is present')
  st=dbstate();S['db1']=st
  check(st['audit']==S['db0']['audit'] and st['reportAudit']==2,'S1: opening the report wrote no audit (audit and report audit unchanged)')
  shot('01-report-v1-panel.png')
  return {'option':opt,'options':opts}
 step('S1: home -> lobby -> case -> report page, open original report v1',s1)
 def s2():
  panel=page.locator('section.rpt-output')
  panel.get_by_label('单一文件格式').select_option('docx');panel.get_by_label('本次渲染语言').select_option('zh')
  panel.get_by_role('button',name='读取当前已保存快照（不生成）',exact=True).click()
  panel.get_by_role('button',name='生成可追溯下载包（仅一次）',exact=True).wait_for(timeout=30000)
  txt=panel.inner_text();S['previewText']=txt
  m=re.search(r'报告 (\S+) · v(\d+) · (\w+) · 原存语言 (\w+)',txt);S['previewLine']=m.group(0) if m else None
  dg=panel.locator('code').first.inner_text().strip();S['previewDigest']=dg
  check(m and m.group(1)==RID and m.group(2)=='1' and m.group(3)=='Draft','S2: preview shows '+RID+' v1 Draft')
  check(re.fullmatch(r'[a-f0-9]{64}',dg),'S2: preview shows a 64-hex stored report document digest')
  pv=[e for e in net if e['method']=='GET' and e['path'].endswith('/output-bundle:preview')];S['previewNet']=pv
  check(len(pv)==1 and pv[0]['status']==200,'S2: exactly one GET output-bundle:preview, HTTP 200')
  st=dbstate();S['db2']=st
  check(st['audit']==S['db0']['audit'] and st['reportAudit']==2,'S2: preview wrote no audit (audit and report audit unchanged)')
  shot('02-docx-zh-preview.png')
  return {'previewLine':S['previewLine'],'digest':dg}
 step('S2: choose DOCX + 中文, read saved snapshot (preview, no generation)',s2)
 def s3():
  panel=page.locator('section.rpt-output')
  panel.get_by_role('checkbox',name=re.compile('^我已核对已保存快照')).check()
  with page.expect_download(timeout=90000) as dl:panel.get_by_role('button',name='生成可追溯下载包（仅一次）',exact=True).click()
  d=dl.value;S['suggested']=d.suggested_filename;pth=OUT/'report-output.zip';d.save_as(str(pth));zb=pth.read_bytes()
  S['zipBytes']=len(zb);S['zipSha']=sha(zb)
  panel.get_by_text('ZIP结构、成员摘要和本次请求绑定已校验',exact=False).wait_for(timeout=30000)
  msg=[t for t in panel.locator('p[role=status]').all_inner_texts() if 'ZIP结构' in t];S['uiMessage']=msg[-1] if msg else ''
  posts=[e for e in net if e['method']=='POST' and e['path'].endswith('/output-bundle')];S['postNet']=posts
  hdr=(posts[-1].get('headers') or {}) if posts else {}
  check(len(posts)==1 and posts[0]['status']==200,'S3: exactly one POST output-bundle, HTTP 200')
  check(S['suggested']=='report-output.zip' and S['zipSha']==hdr.get('x-sha256') and S['zipSha'] in S['uiMessage'],'S3: saved download report-output.zip; SHA-256 equals X-Sha256 header and UI-reported SHA')
  z=zipfile.ZipFile(io.BytesIO(zb));names=z.namelist();mem={n:z.read(n) for n in names};S['zipMembers']=names
  check(names==MEMBERS and z.testzip() is None and all(i.compress_type==zipfile.ZIP_STORED for i in z.infolist()),'S3: ZIP has exactly 4 members report.docx/report.json/audit.json/manifest.json, CRC ok')
  man=json.loads(mem['manifest.json']);S['manifest']=man
  okm=man.get('format')=='MCIS-REPORT-OUTPUT-BUNDLE' and man.get('version')==1 and man.get('caseId')==CID and man.get('reportId')==RID and man.get('outputFormat')=='docx' and man.get('language')=='zh'
  mm=man.get('members') or [];okm=okm and len(mm)==3 and all(mm[i]['name']==MEMBERS[i] and mm[i]['byteLength']==len(mem[MEMBERS[i]]) and mm[i]['sha256']==sha(mem[MEMBERS[i]]) for i in range(3)) and mm[0]['mediaType']==DOCX_MIME
  check(okm,'S3: manifest = docx/zh for '+CID+'/'+RID+'; member names, lengths and SHA-256 recomputed and match')
  docx=mem['report.docx'];S['docxBytes']=len(docx);S['docxSha']=sha(docx)
  rj=json.loads(mem['report.json']);S['reportJsonSha']=sha(mem['report.json'])
  check(rj.get('reportId')==RID and rj.get('version')==1 and rj.get('caseId')==CID and S['reportJsonSha']==S['previewDigest'],'S3: report.json is '+RID+' v1 and its SHA-256 equals the preview digest')
  au=json.loads(mem['audit.json']);line=json.loads(au['line']);reason=json.loads(line['reason']);S['auditJson']={'seq':au['seq'],'action':line['action'],'reason':reason,'after':line['after'],'snapshotKey':au['snapshot']['key']}
  check(line['action']=='report.export' and line['entity_id']==RID and sha(au['line'].encode())==au['lineSha256'] and reason.get('documentSha256')==S['docxSha'] and reason.get('reportDocumentSha256')==S['reportJsonSha'] and reason.get('format')=='docx' and reason.get('lang')=='zh' and au['snapshot']['doc'].get('afterValue',{}).get('sha256')==S['docxSha'],'S3: audit.json = one report.export for '+RID+'; line hash ok; reason/snapshot bind DOCX SHA and report digest')
  dz=zipfile.ZipFile(io.BytesIO(docx));dok=dz.testzip() is None and 'word/document.xml' in dz.namelist()
  root=ET.fromstring(dz.read('word/document.xml'));W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
  text=''.join(t.text or '' for t in root.iter(W+'t'));S['docxTextChars']=len(text);S['docxTextHead']=text[:400]
  S['docxCjkChars']=sum(1 for ch in text if '\u4e00'<=ch<='\u9fff')
  pd=subprocess.run([PY,'-c','import sys,io,docx;d=docx.Document(io.BytesIO(sys.stdin.buffer.read()));print(len(d.paragraphs),len(d.tables))'],input=docx,capture_output=True,timeout=60)
  S['pythonDocx']={'rc':pd.returncode,'out':pd.stdout.decode().strip(),'err':pd.stderr.decode()[-300:]}
  check(dok and S['docxCjkChars']>50 and CID in text and pd.returncode==0,'S3: DOCX is a valid OOXML zip, word/document.xml parses, has Chinese body text and the case id; python-docx opens it')
  (OUT/'report.docx').write_bytes(docx)
  st=dbstate();S['db3']=st;new=st['audit'][len(S['db0']['audit']):];S['newAudit']=new
  check(st['audit'][:len(S['db0']['audit'])]==S['db0']['audit'] and [a[2] for a in new]==['report.export'] and new[0][0]==au['seq'] and st['reportAudit']==3,'S3: one generation added exactly one report.export (seq = audit.json seq); report audit 2 -> 3')
  check(st['reports']==1 and st['reportVersion'].get(RID)==1 and st['reportDocSha']==S['db0']['reportDocSha'],'S3: report not regenerated: still 1 report v1, stored report doc unchanged')
  R['observed']['matchesDotZipSha']=S['zipSha']==DOT['zipSha'];R['observed']['matchesDotDocxSha']=S['docxSha']==DOT['docxSha']
  shot('03-docx-zh-generated.png')
  return {'zip':[S['zipBytes'],S['zipSha']],'docx':[S['docxBytes'],S['docxSha']],'auditSeq':au['seq']}
 step('S3: confirm and generate ONE Chinese DOCX ZIP; save download; inspect bytes',s3)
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
  pc['POST-RO: original 27a518b DB2 dir unchanged after run']=tree(SEED)==R['observed'].get('seedTreeBefore')
  st=dbstate();R['dbReadOnlyAfter']=st
  pc['POST-RO: after services stop, audit = pre-run audit + exactly one report.export']=[a[2] for a in st['audit'][len(S['db0']['audit']):]]==['report.export'] if 'db0' in S else False
  pc['POST-RO: report audit rows = 3, 1 report v1, report doc unchanged']=st['reportAudit']==3 and st['reports']==1 and st['reportDocSha']==S.get('db0',{}).get('reportDocSha')
 except Exception as e:R['postRunError']=repr(e);pc['POST-RO: inspection completed']=False
 R['postRunReadOnlyChecks']=pc
 if code==0 and not all(pc.values()):code=1
 R['summary']=S;R['exitCode']=code
 (OUT/'network.json').write_text(json.dumps(net,ensure_ascii=False,indent=1))
 R['screenshots']={f.name:sha(f.read_bytes()) for f in sorted(OUT.glob('*.png'))}
 (OUT/'receipt.json').write_text(json.dumps(R,ensure_ascii=False,indent=1,default=str))
 print(json.dumps({'steps':[(s['step'],s['result']) for s in R['steps']],'stoppedAt':R['stoppedAt'],'passed':sum(R['checks'].values()),'total':len(R['checks']),'failed':R['failed'],'postRunReadOnly':pc,'zip':[S.get('zipBytes'),S.get('zipSha')],'docx':[S.get('docxBytes'),S.get('docxSha')],'exit':code},ensure_ascii=False))
sys.exit(code)
