"""W10.2 second handoff: DB1 (re-export) -> .mcase -> empty DB2 preview/confirm/reopen, browser only, fixed product 94d5e38.
DB1 = byte copy of the verified target dir of run c04d2ce (itself produced only through the UI); the original dir is hashed
before/after and never opened by a service. DB2 = new EMPTY SQLite. Real sandboxed Chrome -> existing Vite UI -> real
loopback FastAPI. No page/context routing or interception, no API doubles, no direct API calls or DB writes in place of UI steps.
The harness reads the DOM, saves browser downloads and inspects their bytes locally, records requests via listeners, and after the
services stop opens both SQLite files strictly read-only (mode=ro).
Exit: 0 all steps done and all checks true; 1 all steps done but a check failed; 2 stopped at a step (exception / no UI)."""
import datetime,hashlib,json,os,re,shutil,socket,sqlite3,subprocess,sys,tempfile,time,urllib.request,zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).parent
OUT=Path(os.environ['HO_OUT']);OUT.mkdir(parents=True,exist_ok=True)
PY=os.environ['HO_SERVICE_PYTHON'];INPUT_PKG=Path(os.environ['HO_INPUT_PACKAGE']);SEED=Path(os.environ['HO_SOURCE_SEED']);CHROME=os.environ.get('MCIS_BROWSER_BIN','/opt/google/chrome/google-chrome')
CID='SYN-W102-UI-001';TITLE='Synthetic W10.2 first track UI recheck';VID='SYN-V1';CSVNAME='synthetic-w102-3pt.csv'
DIGEST='7c887b22f8e1724645bf58f3ecb869c7debaad16168c9fe43647e57d4450519f'
CSV_SHA='ff2bee0a8a89893968d1aa74595d7403c88d5bfd768ef8184e231afd6919acfc'
REPORT_JSON_SHA='611174c943af5f0b58fea7fdf3009bc024921f9ea1b8a9cc19f74e36433a15a7'
ORIG_MCASE_SHA='dca3539b43d4613983a08356e2132f13ce800cf6292e4110ab581c1fa769f2b8'
RID='RPT-fed4483300944b529989';VLABEL='IMO 格式 · 中英双语 · v1 · Draft · RPT-fed4483300944b529989'
PDF_SHA='921c401927cca5f396d63ec0fd9a1d47b4da6d3aca7aaff7b5636d11518f2f7d'
DOT_MCASE_SHA='498d704e46eff922bf049395232f87095bd59f3b85e6898ca70d1dcaf5722e2a'
SRC_ROWS=[["1","-60","2026-01-01T08:29:00Z","121.5 / 31.2","0 / 0","未提供来源类型\nCSV:EV-001:row:1"],["2","0","2026-01-01T08:30:00Z","121.5005 / 31.2005","5.5 / 45.2","未提供来源类型\nCSV:EV-001:row:2"],["3","60.25","2026-01-01T08:31:00.250Z","121.501 / 31.201","6.1 / 47.8","未提供来源类型\nCSV:EV-001:row:3"]]
EXP=[('2026-01-01T08:29:00Z','0 / 0'),('2026-01-01T08:30:00Z','5.5 / 45.2'),('2026-01-01T08:31:00.250Z','6.1 / 47.8')]
R={'chrome':CHROME,'sandbox':'chromium_sandbox=True, no --no-sandbox','routing':'none (no page.route/context.route)','apiDoubles':False,'steps':[],'checks':{},'failed':[],'observed':{},'pageerrors':[],'externalRequests':[],'stoppedAt':None}
def check(v,label):
 R['checks'][label]=bool(v)
 if not v:R['failed'].append(label)
def now():return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]+'Z'
def sha(b):return hashlib.sha256(b).hexdigest()
def tree(p):return {str(f.relative_to(p)):sha(f.read_bytes()) for f in sorted(Path(p).rglob('*')) if f.is_file()}
def free():
 s=socket.socket();s.bind(('127.0.0.1',0));p=s.getsockname()[1];s.close();return p
tmp=Path(tempfile.mkdtemp(prefix='w102ho-'));R['tempRoot']=str(tmp)
log=open(OUT/'services.log','w');procs=[]
def wait(url,p):
 for _ in range(600):
  if p.poll() is not None:raise RuntimeError(f'owned process exited {p.returncode}')
  try:urllib.request.urlopen(url,timeout=1);return
  except Exception:time.sleep(.1)
 raise RuntimeError('owned server unavailable: '+url)
def start(name,data):
 api,web=free(),free()
 env={**os.environ,'PYTHONPATH':str(ROOT/'service'),'HO_DATA':str(data),'HO_PORT':str(api),'DOTNET_CLI_HOME':str(tmp/'dotnet-home'),'MCIS_API':f'http://127.0.0.1:{api}'}
 a=subprocess.Popen([PY,'-B',str(HERE/'server.py')],env=env,stdout=log,stderr=subprocess.STDOUT);procs.append(a);wait(f'http://127.0.0.1:{api}/api/v1/health',a)
 w=subprocess.Popen(['node','node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',str(web),'--strictPort'],cwd=ROOT/'web',env=env,stdout=log,stderr=subprocess.STDOUT);procs.append(w);wait(f'http://127.0.0.1:{web}/',w)
 R['observed'][name]={'apiPort':api,'webPort':web,'dataDir':str(data)}
 return f'http://127.0.0.1:{web}'
net=[];phase=['setup'];code=2;page=None;pw=None
pre={'servicePython':PY,'viteEntry':str(ROOT/'web/node_modules/vite/bin/vite.js'),'chrome':CHROME,'db1SeedDb':str(SEED/'mcis.db')}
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
def make_page(ctx,origin,tag):
 pg=ctx.new_page();pg.set_default_timeout(30000);reqmap={}
 def on_req(r):
  if not(r.url.startswith(origin+'/') or r.url.startswith('blob:') or r.url.startswith('data:')):R['externalRequests'].append(r.url[:300])
  e={'t':now(),'phase':phase[0],'db':tag,'method':r.method,'path':r.url.split(origin)[-1] if r.url.startswith(origin) else r.url[:200],'status':None};net.append(e);reqmap[r]=e
 def on_resp(r):
  e=reqmap.get(r.request)
  if e is not None:e['status']=r.status
 pg.on('request',on_req);pg.on('response',on_resp);pg.on('requestfailed',lambda r:reqmap.get(r,{}).update(failure=str(r.failure)))
 pg.on('pageerror',lambda e:R['pageerrors'].append(str(e)))
 return pg
def shot(name):page.screenshot(path=str(OUT/name),full_page=True)
def nav(pg,label):pg.locator('nav.nav a',has_text=label).first.click()
def ui_role(pg):pg.locator('select[title="X-MCIS-Role"]').select_option('LeadInvestigator');pg.wait_for_timeout(500)
def track_ready(pg):
 pg.get_by_role('heading',name='已保存航迹检查',exact=True).wait_for()
 pg.wait_for_function("()=>!document.body.innerText.includes('正在读取案件、船舶与航迹…')",timeout=30000);pg.wait_for_timeout(500)
def report_ready(pg):
 pg.wait_for_function("()=>!document.body.innerText.includes('正在载入报告数据…')",timeout=30000);pg.wait_for_timeout(800)
S={}
try:
 missing=[k for k,v in R['preflight'].items() if not v['exists']]
 if missing:raise RuntimeError('preflight: required local runtime missing (no install performed): '+', '.join(missing))
 seed_before=tree(SEED);R['observed']['seedTreeBefore']=seed_before
 d1=tmp/'db1';shutil.copytree(SEED,d1);check(tree(d1)==seed_before,'S0: DB1 working copy is byte-identical to the verified c04d2ce target dir')
 with sqlite3.connect(f'file:{d1/"mcis.db"}?mode=ro',uri=True) as c:
  S['db1Counts']={t:c.execute(f'select count(*) from {t}').fetchone()[0] for t in ('cases','vessels','track_points','evidence_items','track_local_receipts','investigation_reports','archive_import_history','audit_events')}
  S['db1Points']=[json.loads(r[0]) for r in c.execute('select doc from track_points order by time_sec')]
 check(S['db1Counts']['track_points']==3 and S['db1Counts']['track_local_receipts']==0 and S['db1Counts']['investigation_reports']==1 and S['db1Counts']['archive_import_history']==1,'S0: read-only: DB1 has 3 points, 0 local receipts, 1 report, 1 import history')
 orig=(d1/f'blobs/{CID}/_package_intake/source.mcase').read_bytes();check(sha(orig)==ORIG_MCASE_SHA,'S0: read-only: DB1 retains the original source package dca3539b byte-identical')
 inp=INPUT_PKG.read_bytes();check(sha(inp)==ORIG_MCASE_SHA and inp==orig,'S0: fixed input package (evidence 60d1c5f accept-out/source-case.mcase) digest is dca3539b and equals DB1 intake original')
 with zipfile.ZipFile(INPUT_PKG) as z:INMEM={n:z.read(n) for n in z.namelist()}
 S['db1MaxAuditSeq']=None
 with sqlite3.connect(f'file:{d1/"mcis.db"}?mode=ro',uri=True) as c:S['db1MaxAuditSeq']=c.execute('select max(seq) from audit_events').fetchone()[0]
 db1=start('db1',d1);db2=start('db2',tmp/'db2')
 pw=sync_playwright().start()
 browser=pw.chromium.launch(executable_path=CHROME,headless=True,chromium_sandbox=True);R['browserVersion']=browser.version
 c1=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True);page=make_page(c1,db1,'db1')
 def s1():
  page.goto(db1+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for();ui_role(page)
  item=page.locator('ul.w8-cases li').filter(has_text=CID);item.first.wait_for();check(item.count()==1,'S1: DB1 lobby (from home) lists the case once')
  with page.expect_download(timeout=90000) as dl:page.get_by_role('button',name='导出案件包：'+TITLE,exact=True).click()
  d=dl.value;pth=OUT/'db1-reexport.mcase';d.save_as(str(pth));b=pth.read_bytes();S['mcaseSha']=sha(b);S['mcaseBytes']=len(b)
  with zipfile.ZipFile(pth) as z:
   names=z.namelist();mem={n:z.read(n) for n in names}
  man=json.loads(mem.get('manifest.json',b'{}'));S['packageVersion']=man.get('packageVersion')
  wr=json.loads(mem['working-records/backup.v1.json']) if 'working-records/backup.v1.json' in mem else {}
  S['workingVersion']=wr.get('version');S['members']=names
  bysha={}
  for n,v in mem.items():bysha.setdefault(sha(v),[]).append(n)
  S['origPackageMembers']=bysha.get(ORIG_MCASE_SHA,[]);S['csvMembers']=bysha.get(CSV_SHA,[]);S['reportJsonMembers']=bysha.get(REPORT_JSON_SHA,[])
  check(S['packageVersion']=='1.3.0' and wr.get('version')==2,'S1: re-exported .mcase is 1.3.0 with working-records version 2')
  check(S['csvMembers'] and S['reportJsonMembers'],'S1: re-exported package carries original CSV and import-record JSON bytes')
  check(any(n.endswith(ORIG_MCASE_SHA+'.bin') for n in S['origPackageMembers']),'S1: re-exported package retains the original source package dca3539b byte-identical as history artifact')
  R['observed']['matchesDotSha']=S['mcaseSha']==DOT_MCASE_SHA
  tj='derived/tracks/SYN-V1.track.json';raws=[n for n in INMEM if n.startswith('raw/track-imports/') and not n.endswith('/.keep')]
  S['identical']={n:(n in mem and mem[n]==INMEM[n]) for n in [tj]+raws};S['identicalSha']={n:sha(mem[n]) for n in [tj]+raws if n in mem}
  check(len(raws)==2 and all(S['identical'].values()),'S1: derived/tracks/SYN-V1.track.json and the two raw/track-imports originals are byte-identical to the input package')
  aud=[json.loads(l) for l in mem.get('audit/audit.jsonl',b'').decode().splitlines() if l.strip()];S['pkgAuditActions']=[a.get('action') for a in aud]
  check(any(a.get('action')=='report.export' and PDF_SHA in json.dumps(a,ensure_ascii=False) for a in aud),'S1: package audit carries report.export with the Chinese PDF SHA-256 921c4019')
  check(any(RID.encode() in v for k,v in mem.items() if k.startswith('working-records/')),'S1: package working records carry report '+RID)
  R['observed']['pkgContainsPdf']=any(sha(v)==PDF_SHA for v in mem.values())
  R['observed']['pkgLastAuditAction']=S['pkgAuditActions'][-1] if S['pkgAuditActions'] else None
  shot('01-db1-reexport.png')
  return {'file':d.suggested_filename,'bytes':len(b),'sha256':S['mcaseSha'],'origPackageMembers':S['origPackageMembers']}
 step('S1 DB1: home -> lobby -> export .mcase again via UI',s1)
 c1.close()
 c2=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True);page=make_page(c2,db2,'db2')
 def s2():
  page.goto(db2+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for();ui_role(page)
  page.get_by_text('暂无案件。',exact=False).wait_for();check(page.get_by_text('暂无案件。',exact=False).count()==1,'S2: DB2 starts empty (lobby shows no case)')
  page.get_by_role('button',name='选择基础资料包',exact=True).click()
  page.get_by_label('基础资料 .mcase 文件',exact=True).set_input_files(str(OUT/'db1-reexport.mcase'))
  page.get_by_role('button',name='上传并预览基础资料',exact=True).click();page.get_by_role('heading',name='服务端受限恢复范围预览',exact=True).wait_for()
  pv='\n'.join(page.locator('.w85-summary').all_inner_texts());S['importPreview']=pv
  check(CID in pv and S['mcaseSha'] in pv,'S2: preview shows same case id and re-exported package SHA-256')
  check('1.3.0 受限工作记录归档' in pv and re.search(r'航迹历史回执数（不激活）\s*1\b',pv) and re.search(r'已存报告版本数\s*1\b',pv),'S2: preview shows 1.3.0 archive, 1 track history receipt (not activated), 1 stored report version')
  shot('02-db2-import-preview.png')
  page.get_by_role('checkbox',name=re.compile('^我已核对案号')).check()
  page.get_by_role('button',name='确认首次导入',exact=True).click();page.get_by_text('已核验服务端导入回执',exact=True).wait_for(timeout=60000)
  shot('03-db2-import-receipt.png')
  return {'preview':pv[:4000]}
 step('S2 DB2: import re-exported .mcase into EMPTY DB via existing preview/confirm UI',s2)
 def s3():
  page.goto(db2+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for()
  item=page.locator('ul.w8-cases li').filter(has_text=CID);item.first.wait_for();check(item.count()==1,'S3: DB2 lobby (from home) lists the case once')
  item.get_by_role('link',name='进入案件：'+TITLE,exact=True).click();page.wait_for_url(re.compile(r'.*#/evidence\?case='+CID));page.wait_for_timeout(1500)
  nav(page,'航迹设定');page.wait_for_url(re.compile(r'.*#/track\?case='+CID));track_ready(page)
  rows=[r.locator('td').all_inner_texts() for r in page.locator('.w10-table-scroll tbody tr').all()];S['dstRows']=rows
  check(rows==SRC_ROWS,'S3: DB2 track page shows the same 3 points (UTC, SOG/COG, per-row source CSV:EV-001:row:n)')
  shot('04-db2-track.png')
  page.get_by_role('button',name='＋ 导入明确语义 UTC CSV / 查看导入原件',exact=True).click()
  panel=page.locator('section.w102-panel');panel.locator('label',has_text='目标船舶').locator('select').select_option(VID)
  page.get_by_role('button',name='读取本船导入回执（只读）',exact=True).click();page.wait_for_timeout(2000)
  txt=panel.inner_text();S['lookupText']=[l for l in txt.splitlines() if '回执' in l or '历史' in l][-6:]
  look=[e for e in net if e['db']=='db2' and e['method']=='GET' and re.search(r'/track-imports\?vesselId=',e['path'])];S['lookupNet']=look
  check(page.locator('section.w102-receipt').count()==0 and '已核对保存回执' not in txt and '只读归档历史' in txt and look and look[-1]['status']==409,'S3: old receipt not activated: UI shows read-only archive history, lookup HTTP 409')
  shot('05-db2-lookup-history-only.png')
  page.get_by_role('button',name='独立读取本船归档历史（不核验当前保存）',exact=True).click()
  art=panel.locator('article').filter(has_text='只读航迹归档历史');art.first.wait_for();at=art.first.inner_text();S['historyArticle']=at
  check(DIGEST in at and '3 个原导入点' in at,'S3: archive history shows same digest and 3 original points')
  with page.expect_download(timeout=60000) as dl:art.first.get_by_role('button',name='记录访问并下载历史CSV',exact=True).click()
  p1=OUT/'db2-history-source.csv';dl.value.save_as(str(p1))
  with page.expect_download(timeout=60000) as dl:art.first.get_by_role('button',name='记录访问并下载历史说明',exact=True).click()
  p2=OUT/'db2-history-report.json';dl.value.save_as(str(p2))
  check(sha(p1.read_bytes())==CSV_SHA and sha(p2.read_bytes())==REPORT_JSON_SHA,'S3: downloaded history CSV and import-record JSON byte-identical to originals')
  shot('06-db2-history-downloads.png')
  nav(page,'国际格式报告');page.wait_for_url(re.compile(r'.*#/report\?case='+CID));report_ready(page)
  sel=page.get_by_label('报告版本',exact=True);opts=sel.locator('option').all_inner_texts();R['observed']['db2ReportOptions']=opts
  if any(RID in o for o in opts):
   sel.select_option(RID);page.wait_for_url(re.compile(r'.*report='+re.escape(RID)));page.wait_for_timeout(1200)
  opt=sel.locator('option:checked').inner_text();S['reportOption']=opt
  check(opt==VLABEL and len(opts)==1,'S3: DB2 report shows the same single report version '+RID)
  ex=page.locator('details.rpt-audit').filter(has_text='report.export')
  if ex.count():ex.first.locator('summary').click();page.wait_for_timeout(300)
  aud=page.locator('.rpt-audit-list').inner_text() if page.locator('.rpt-audit-list').count() else ''
  R['observed']['db2AuditHasOriginalPdfSha']=PDF_SHA in aud
  shot('07-db2-report.png')
  return {'rows':rows,'lookup':S['lookupText'],'history':at,'reportOption':opt,'reportOptions':opts}
 step('S3 DB2: reopen from home; points/source, old receipt inactive, history bytes, report version',s3)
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
  pc['POST-RO: original c04d2ce target dir unchanged after run']=tree(SEED)==R['observed'].get('seedTreeBefore')
  db={}
  for tag in ('db1','db2'):
   c=sqlite3.connect(f'file:{tmp/tag/"mcis.db"}?mode=ro',uri=True)
   tabs=[r[0] for r in c.execute("select name from sqlite_master where type='table'")]
   db[tag]={'counts':{t:c.execute(f'select count(*) from "{t}"').fetchone()[0] for t in tabs},
            'audit':[list(r) for r in c.execute('select seq,utc,action,entity_id from audit_events order by seq')],
            'points':[json.loads(r[0]) for r in c.execute('select doc from track_points order by time_sec')]}
   c.close()
  R['dbReadOnly']=db;t=db['db2']
  new1=[a for a in db['db1']['audit'] if a[0]>(S.get('db1MaxAuditSeq') or 0)];S['db1NewAudit']=new1
  pc['POST-RO: DB1 audit gained exactly one package.export (export stage)']=[a[2] for a in new1]==['package.export']
  pa=S.get('pkgAuditActions') or [];d2=[a[2] for a in t['audit']];S['db2NewAudit']=t['audit'][len(pa):]
  pc['POST-RO: DB2 audit = package audit + package.import (confirm) + 2x custody.access (history download); preview wrote none']=d2==pa+['package.import','custody.access','custody.access']
  pc['POST-RO: DB2 has 0 local track receipts (old receipt not activated)']=t['counts'].get('track_local_receipts')==0
  pc['POST-RO: DB2 3 point docs identical to DB1']=t['points']==db['db1']['points'] and len(t['points'])==3
  pc['POST-RO: DB2 exactly 1 report']=t['counts'].get('investigation_reports')==1
  ob=tmp/'db2'/f'blobs/{CID}/_package_intake/source.mcase'
  R['observed']['db2IntakeSourceSha']=sha(ob.read_bytes()) if ob.exists() else None
 except Exception as e:R['postRunError']=repr(e);pc['POST-RO: inspection completed']=False
 R['postRunReadOnlyChecks']=pc
 if code==0 and not all(pc.values()):code=1
 R['summary']={k:v for k,v in S.items() if k not in('importPreview',)};R['exitCode']=code
 (OUT/'network.json').write_text(json.dumps(net,ensure_ascii=False,indent=1))
 R['screenshots']={f.name:sha(f.read_bytes()) for f in sorted(OUT.glob('*.png'))}
 (OUT/'receipt.json').write_text(json.dumps(R,ensure_ascii=False,indent=1,default=str))
 print(json.dumps({'steps':[(s['step'],s['result']) for s in R['steps']],'stoppedAt':R['stoppedAt'],'passed':sum(R['checks'].values()),'total':len(R['checks']),'failed':R['failed'],'postRunReadOnly':pc,'mcaseSha':S.get('mcaseSha'),'matchesDot':R['observed'].get('matchesDotSha'),'exit':code},ensure_ascii=False))
sys.exit(code)
