"""W10.2 track + report -> .mcase -> empty target reopen: browser-only handoff re-check on fixed product 94d5e38.
Source DB = byte copy of the W10.2 formal run (harness 2990d29) data dir, produced earlier only through the UI; the original dir
is hashed before/after and never opened by a service. Target = new EMPTY SQLite. Real sandboxed Chrome -> existing Vite UI -> real
loopback FastAPI. No page/context routing or interception, no API doubles, no direct API calls or DB writes in place of UI steps.
The harness reads the DOM, saves browser downloads and inspects their bytes locally, records requests via listeners, and after the
services stop opens both SQLite files strictly read-only (mode=ro).
Exit: 0 all steps done and all checks true; 1 all steps done but a check failed; 2 stopped at a step (exception / no UI)."""
import datetime,hashlib,json,os,re,shutil,socket,sqlite3,subprocess,sys,tempfile,time,urllib.request,zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).parent
OUT=Path(os.environ['HO_OUT']);OUT.mkdir(parents=True,exist_ok=True)
PY=os.environ['HO_SERVICE_PYTHON'];SEED=Path(os.environ['HO_SOURCE_SEED']);CHROME=os.environ.get('MCIS_BROWSER_BIN','/opt/google/chrome/google-chrome')
CID='SYN-W102-UI-001';TITLE='Synthetic W10.2 first track UI recheck';VID='SYN-V1';CSVNAME='synthetic-w102-3pt.csv'
DIGEST='7c887b22f8e1724645bf58f3ecb869c7debaad16168c9fe43647e57d4450519f'
CSV_SHA='ff2bee0a8a89893968d1aa74595d7403c88d5bfd768ef8184e231afd6919acfc'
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
pre={'servicePython':PY,'viteEntry':str(ROOT/'web/node_modules/vite/bin/vite.js'),'chrome':CHROME,'sourceSeedDb':str(SEED/'mcis.db')}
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
 srcdata=tmp/'source';shutil.copytree(SEED,srcdata);copy=tree(srcdata);R['observed']['copyEqualsSeed']=copy==seed_before
 check(copy==seed_before,'S0: source working copy is byte-identical to the W10.2 formal-run data dir')
 with sqlite3.connect(f'file:{srcdata/"mcis.db"}?mode=ro',uri=True) as c:
  S['seedCounts']={t:c.execute(f'select count(*) from {t}').fetchone()[0] for t in ('cases','vessels','track_points','evidence_items','track_local_receipts','investigation_reports','audit_events')}
  S['reportJsonSha']=json.loads(c.execute("select doc from evidence_items where key='EV-002'").fetchone()[0])['sha256']
 rj=(srcdata/f'blobs/{CID}/raw/track-imports/{DIGEST}/report.json').read_bytes();S['reportJsonBlobSha']=sha(rj)
 check(S['seedCounts']['track_points']==3 and S['seedCounts']['investigation_reports']==0 and S['seedCounts']['track_local_receipts']==1,'S0: read-only: copy has 3 points, 1 local receipt, 0 reports (W10.2 end state)')
 check(sha((srcdata/f'blobs/{CID}/raw/track-imports/{DIGEST}/source.csv').read_bytes())==CSV_SHA and S['reportJsonBlobSha']==S['reportJsonSha'],'S0: read-only: original CSV and import-record JSON blobs match registered SHA-256')
 src=start('source',srcdata);dst=start('target',tmp/'target')
 pw=sync_playwright().start()
 browser=pw.chromium.launch(executable_path=CHROME,headless=True,chromium_sandbox=True);R['browserVersion']=browser.version
 sctx=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True);page=make_page(sctx,src,'source')
 def s1():
  page.goto(src+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for();ui_role(page)
  item=page.locator('ul.w8-cases li').filter(has_text=CID);item.first.wait_for();check(item.count()==1,'S1: source lobby (from home) lists the W10.2 synthetic case once')
  item.get_by_role('link',name='进入案件：'+TITLE,exact=True).click();page.wait_for_url(re.compile(r'.*#/evidence\?case='+CID))
  nav(page,'航迹设定');page.wait_for_url(re.compile(r'.*#/track\?case='+CID));track_ready(page)
  rows=[r.locator('td').all_inner_texts() for r in page.locator('.w10-table-scroll tbody tr').all()];S['srcRows']=rows
  check(len(rows)==3 and all(r[2]==e[0] and r[4]==e[1] and f'CSV:EV-001:row:{i+1}' in r[5] for i,(r,e) in enumerate(zip(rows,EXP))),'S1: source track page shows the 3 W10.2 points with per-row source')
  shot('01-source-track.png')
  return {'rows':rows}
 step('S1 source: home -> lobby -> existing W10.2 case -> track page',s1)
 def s2():
  nav(page,'国际格式报告');page.wait_for_url(re.compile(r'.*#/report\?case='+CID))
  page.get_by_role('button',name='＋ 生成报告草稿',exact=True).wait_for();report_ready(page)
  page.get_by_role('button',name='＋ 生成报告草稿',exact=True).click();page.wait_for_url(re.compile(r'.*report=RPT-'),timeout=60000)
  page.wait_for_function("()=>{const o=document.querySelector('select[aria-label=\"报告版本\"] option:checked');return o&&o.textContent.includes(' · v')}",timeout=30000);page.wait_for_timeout(800)
  m=re.search(r'[?&]report=([^&]+)',page.url);rid=urllib.request.unquote(m.group(1));S['reportId']=rid
  opt=page.get_by_label('报告版本',exact=True).locator('option:checked').inner_text();S['versionLabel']=opt
  body=page.locator('body').inner_text();R['observed']['draftMentionsEV001']='EV-001' in body;R['observed']['draftMentionsEV002']='EV-002' in body
  check(rid in opt and ' · v1 · ' in opt,'S2: report version selector shows the new report id at v1')
  shot('02-source-report-draft.png')
  return {'reportId':rid,'versionLabel':opt}
 step('S2 source: generate report draft via UI',s2)
 def s3():
  with page.expect_download(timeout=90000) as dl:page.get_by_role('button',name='PDF 中文',exact=True).click()
  d=dl.value;pth=OUT/'source-report-zh.pdf';d.save_as(str(pth));b=pth.read_bytes();S['pdfSha']=sha(b);S['pdfBytes']=len(b)
  check(b[:5]==b'%PDF-','S3: downloaded file is a PDF')
  t=subprocess.run(['pdftotext','-q',str(pth),'-'],capture_output=True,text=True).stdout;(OUT/'source-report-zh.pdf.txt').write_text(t)
  R['observed']['pdfContainsReportId']=S['reportId'] in t;R['observed']['pdfMentionsEV001']='EV-001' in t
  try:page.wait_for_function("()=>{const a=document.querySelector('.rpt-audit-list');return a&&/export/i.test(a.innerText)}",timeout=15000)
  except Exception:pass
  ex=page.locator('details.rpt-audit').filter(has_text='report.export')
  if ex.count():ex.first.locator('summary').click();page.wait_for_timeout(300)
  aud=page.locator('.rpt-audit-list').inner_text() if page.locator('.rpt-audit-list').count() else ''
  check(S['pdfSha'] in aud,'S3: source UI audit report.export entry shows SHA-256 equal to downloaded PDF bytes')
  shot('03-source-pdf-exported.png')
  return {'file':d.suggested_filename,'bytes':len(b),'sha256':S['pdfSha']}
 step('S3 source: download Chinese PDF via UI (kept separately)',s3)
 def s4():
  nav(page,'案件大厅');page.get_by_role('heading',name='案件大厅',exact=True).wait_for();page.get_by_text(CID,exact=True).wait_for()
  with page.expect_download(timeout=90000) as dl:page.get_by_role('button',name='导出案件包：'+TITLE,exact=True).click()
  d=dl.value;pth=OUT/'source-case.mcase';d.save_as(str(pth));b=pth.read_bytes();S['mcaseSha']=sha(b);S['mcaseBytes']=len(b)
  with zipfile.ZipFile(pth) as z:
   names=z.namelist();mem={n:z.read(n) for n in names}
  man=json.loads(mem.get('manifest.json',b'{}'));S['packageVersion']=man.get('packageVersion')
  wr=json.loads(mem['working-records/backup.v1.json']) if 'working-records/backup.v1.json' in mem else {}
  S['workingVersion']=wr.get('version');S['members']=names
  shas={sha(v) for v in mem.values()}
  check(S['packageVersion']=='1.3.0','S4: exported .mcase manifest packageVersion is 1.3.0')
  check(wr.get('version')==2,'S4: working-records/backup.v1.json version is 2')
  check(CSV_SHA in shas and S['reportJsonSha'] in shas,'S4: package carries original CSV bytes and import-record JSON bytes (by SHA-256)')
  R['observed']['workingRecordsKeys']=sorted(wr.keys()) if isinstance(wr,dict) else None
  shot('04-source-mcase-exported.png')
  return {'file':d.suggested_filename,'bytes':len(b),'sha256':S['mcaseSha'],'members':names}
 step('S4 source: export .mcase via lobby UI',s4)
 sctx.close()
 tctx=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True);page=make_page(tctx,dst,'target')
 def s5():
  page.goto(dst+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for();ui_role(page)
  page.get_by_text('暂无案件。',exact=False).wait_for();check(page.get_by_text('暂无案件。',exact=False).count()==1,'S5: target DB starts empty (lobby shows no case)')
  page.get_by_role('button',name='选择基础资料包',exact=True).click()
  page.get_by_label('基础资料 .mcase 文件',exact=True).set_input_files(str(OUT/'source-case.mcase'))
  page.get_by_role('button',name='上传并预览基础资料',exact=True).click();page.get_by_role('heading',name='服务端受限恢复范围预览',exact=True).wait_for()
  pv='\n'.join(page.locator('.w85-summary').all_inner_texts());S['importPreview']=pv
  check(CID in pv and S['mcaseSha'] in pv,'S5: import preview shows same case id and package SHA-256')
  check('1.3.0 受限工作记录归档' in pv,'S5: import preview labels the 1.3.0 restricted working-records archive')
  check(re.search(r'航迹历史回执数（不激活）\s*1\b',pv) is not None,'S5: import preview shows 1 track history receipt (not activated)')
  check(re.search(r'已存报告版本数\s*1\b',pv) is not None,'S5: import preview shows 1 stored report version')
  shot('05-target-import-preview.png')
  page.get_by_role('checkbox',name=re.compile('^我已核对案号')).check()
  page.get_by_role('button',name='确认首次导入',exact=True).click();page.get_by_text('已核验服务端导入回执',exact=True).wait_for(timeout=60000)
  shot('06-target-import-receipt.png')
  return {'preview':pv[:4000]}
 step('S5 target: import .mcase into EMPTY DB via existing restricted preview/confirm UI',s5)
 def s6():
  page.goto(dst+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for()
  item=page.locator('ul.w8-cases li').filter(has_text=CID);item.first.wait_for();check(item.count()==1,'S6: target lobby (from home) lists the case once')
  item.get_by_role('link',name='进入案件：'+TITLE,exact=True).click();page.wait_for_url(re.compile(r'.*#/evidence\?case='+CID));page.wait_for_timeout(1500)
  ev=page.locator('body').inner_text()
  check(CSV_SHA in ev and 'EV-001' in ev and CSVNAME in ev,'S6: target evidence center shows EV-001 original CSV with same SHA-256')
  check('EV-002' in ev,'S6: target evidence center lists EV-002 import record')
  R['observed']['targetEvidenceShowsReportJsonSha']=S['reportJsonSha'] in ev
  shot('07-target-evidence.png')
  nav(page,'航迹设定');page.wait_for_url(re.compile(r'.*#/track\?case='+CID));track_ready(page)
  rows=[r.locator('td').all_inner_texts() for r in page.locator('.w10-table-scroll tbody tr').all()];S['dstRows']=rows
  check(rows==S['srcRows'],'S6: target track page shows the same 3 points (UTC, SOG/COG, per-row source) as source')
  det={}
  for i in (1,2):
   page.get_by_role('button',name=f'查看点 {i}',exact=True).click();page.wait_for_timeout(300);det[i]=page.locator('section.w10-detail').inner_text()
  check('0 kn / 0°' in det[1] and re.search(r'船首向 HDG\s*未提供',det[2]) is not None,'S6: target point 1 SOG 0 kn; point 2 HDG still 未提供')
  shot('08-target-track.png')
  page.get_by_role('button',name='＋ 导入明确语义 UTC CSV / 查看导入原件',exact=True).click()
  panel=page.locator('section.w102-panel');panel.locator('label',has_text='目标船舶').locator('select').select_option(VID)
  page.get_by_role('button',name='读取本船导入回执（只读）',exact=True).click();page.wait_for_timeout(2000)
  txt=panel.inner_text();S['lookupText']=[l for l in txt.splitlines() if '回执' in l or '历史' in l][-6:]
  check(page.locator('section.w102-receipt').count()==0 and '已核对保存回执' not in txt,'S6: read-only receipt lookup does NOT revive a local save receipt')
  check('只读归档历史' in txt,'S6: UI states the record is read-only archive history (ARCHIVE_HISTORY_ONLY)')
  look=[e for e in net if e['db']=='target' and e['method']=='GET' and re.search(r'/track-imports\?vesselId=',e['path'])];S['lookupNet']=look
  check(look and look[-1]['status']==409,'S6: lookup response is HTTP 409 (recorded by listener)')
  shot('09-target-lookup-history-only.png')
  page.get_by_role('button',name='独立读取本船归档历史（不核验当前保存）',exact=True).click()
  art=panel.locator('article').filter(has_text='只读航迹归档历史');art.first.wait_for();at=art.first.inner_text();S['historyArticle']=at
  check(DIGEST in at and '3 个原导入点' in at,'S6: independent archive history shows same digest and 3 original points')
  with page.expect_download(timeout=60000) as dl:art.first.get_by_role('button',name='记录访问并下载历史CSV',exact=True).click()
  p1=OUT/'target-history-source.csv';dl.value.save_as(str(p1));b1=p1.read_bytes()
  check(sha(b1)==CSV_SHA,'S6: downloaded history CSV SHA-256 equals original CSV')
  with page.expect_download(timeout=60000) as dl:art.first.get_by_role('button',name='记录访问并下载历史说明',exact=True).click()
  p2=OUT/'target-history-report.json';dl.value.save_as(str(p2));b2=p2.read_bytes()
  check(sha(b2)==S['reportJsonSha'] and b2==rj,'S6: downloaded history import-record JSON is byte-identical to source EV-002')
  shot('10-target-history-downloads.png')
  nav(page,'国际格式报告');page.wait_for_url(re.compile(r'.*#/report\?case='+CID));report_ready(page)
  sel=page.get_by_label('报告版本',exact=True);opts=sel.locator('option').all_inner_texts();R['observed']['targetReportOptions']=opts
  if any(S['reportId'] in o for o in opts):
   sel.select_option(S['reportId']);page.wait_for_url(re.compile(r'.*report='+re.escape(S['reportId'])));page.wait_for_timeout(1200)
  opt=sel.locator('option:checked').inner_text();check(opt==S['versionLabel'],'S6: target report shows same report id and version label')
  ex=page.locator('details.rpt-audit').filter(has_text='report.export')
  if ex.count():ex.first.locator('summary').click();page.wait_for_timeout(300)
  aud=page.locator('.rpt-audit-list').inner_text() if page.locator('.rpt-audit-list').count() else ''
  check(S['pdfSha'] in aud,'S6: target UI audit keeps report.export with same PDF SHA-256')
  shot('11-target-report.png')
  page.reload();report_ready(page)
  check(page.get_by_label('报告版本',exact=True).locator('option:checked').inner_text()==S['versionLabel'],'S6: after reload same report version')
  return {'rows':rows,'details':det,'lookup':S['lookupText'],'history':at,'reportOption':opt}
 step('S6 target: reopen from home; evidence, track, history-only, history bytes, report',s6)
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
  pc['POST-RO: original W10.2 data dir unchanged after run']=tree(SEED)==R['observed'].get('seedTreeBefore')
  db={}
  for tag in ('source','target'):
   c=sqlite3.connect(f'file:{tmp/tag/"mcis.db"}?mode=ro',uri=True)
   tabs=[r[0] for r in c.execute("select name from sqlite_master where type='table'")]
   db[tag]={'counts':{t:c.execute(f'select count(*) from "{t}"').fetchone()[0] for t in tabs},
            'audit':[list(r) for r in c.execute('select seq,utc,action,entity_id from audit_events order by seq')],
            'points':[json.loads(r[0]) for r in c.execute('select doc from track_points order by time_sec')]}
   c.close()
  R['dbReadOnly']=db;t=db['target']
  pc['POST-RO: target has 0 local track receipts (old link not revived)']=t['counts'].get('track_local_receipts')==0
  pc['POST-RO: target 3 points with same docs as source']=t['points']==db['source']['points'] and len(t['points'])==3
  pc['POST-RO: target has exactly 1 report']=t['counts'].get('investigation_reports')==1
 except Exception as e:R['postRunError']=repr(e);pc['POST-RO: inspection completed']=False
 R['postRunReadOnlyChecks']=pc
 if code==0 and not all(pc.values()):code=1
 R['summary']={k:v for k,v in S.items() if k not in('importPreview',)};R['exitCode']=code
 (OUT/'network.json').write_text(json.dumps(net,ensure_ascii=False,indent=1))
 R['screenshots']={f.name:sha(f.read_bytes()) for f in sorted(OUT.glob('*.png'))}
 (OUT/'receipt.json').write_text(json.dumps(R,ensure_ascii=False,indent=1,default=str))
 print(json.dumps({'steps':[(s['step'],s['result']) for s in R['steps']],'stoppedAt':R['stoppedAt'],'passed':sum(R['checks'].values()),'total':len(R['checks']),'failed':R['failed'],'postRunReadOnly':pc,'exit':code},ensure_ascii=False))
sys.exit(code)
