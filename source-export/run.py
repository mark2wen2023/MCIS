"""Archive line browser re-check (synthetic, UI only) on fixed product 94d5e38.
Real sandboxed Chrome -> existing Vite UI -> two real loopback FastAPI services (+ real C# core via MCIS_DOTNET), each on its own EMPTY SQLite.
Every product action is a real UI action starting from the product home page. No API doubles, no request interception, no direct API
calls standing in for UI steps. The harness only (a) reads the DOM, (b) saves browser downloads and hashes/inspects their bytes locally,
(c) records the network log. The run stops at the first step that has no usable UI or fails.
Exit: 0 all steps done and all checks true; 1 all steps done but a check failed; 2 stopped at a step (exception / no UI)."""
import datetime,hashlib,json,os,re,socket,subprocess,sys,tempfile,time,urllib.request,zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).parent
OUT=Path(os.environ['ARCH_OUT']);OUT.mkdir(parents=True,exist_ok=True)
PY=os.environ['ARCH_SERVICE_PYTHON'];CHROME=os.environ.get('MCIS_BROWSER_BIN','/opt/google/chrome/google-chrome')
CID='SYN-ARCH-UI-001';TITLE='Synthetic archive UI recheck';EVT='Synthetic VTS log extract (not real)'
PAYLOAD='SYNTHETIC ONLY - fictional VTS excerpt for archive UI recheck\n08:30:00Z vessel A alters course\n'.encode()
R={'chrome':CHROME,'sandbox':'chromium_sandbox=True, no --no-sandbox','apiDoubles':False,'interception':False,'steps':[],'checks':{},'failed':[],'observed':{},'pageerrors':[],'blockedExternal':[],'stoppedAt':None}
def check(v,label):
 R['checks'][label]=bool(v)
 if not v:R['failed'].append(label)
def now():return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]+'Z'
def sha(b):return hashlib.sha256(b).hexdigest()
def free():
 s=socket.socket();s.bind(('127.0.0.1',0));p=s.getsockname()[1];s.close();return p
tmp=Path(tempfile.mkdtemp(prefix='arch-ui-'));R['tempRoot']=str(tmp)
log=open(OUT/'services.log','w');procs=[]
def wait(url,p):
 for _ in range(600):
  if p.poll() is not None:raise RuntimeError(f'owned process exited {p.returncode}')
  try:urllib.request.urlopen(url,timeout=1);return
  except Exception:time.sleep(.1)
 raise RuntimeError('owned server unavailable: '+url)
def start(name):
 api,web=free(),free();data=tmp/name
 env={**os.environ,'PYTHONPATH':str(ROOT/'service'),'ARCH_DATA':str(data),'ARCH_PORT':str(api),'DOTNET_CLI_HOME':str(tmp/'dotnet-home'),'MCIS_API':f'http://127.0.0.1:{api}'}
 a=subprocess.Popen([PY,'-B',str(HERE/'server.py')],env=env,stdout=log,stderr=subprocess.STDOUT);procs.append(a);wait(f'http://127.0.0.1:{api}/api/v1/health',a)
 w=subprocess.Popen(['node','node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',str(web),'--strictPort'],cwd=ROOT/'web',env=env,stdout=log,stderr=subprocess.STDOUT);procs.append(w);wait(f'http://127.0.0.1:{web}/',w)
 R['observed'][name]={'apiPort':api,'webPort':web,'dataDir':str(data)}
 return f'http://127.0.0.1:{web}'
net=[];phase=['setup'];code=2;page=None;pw=None
pre={'servicePython':PY,'viteEntry':str(ROOT/'web/node_modules/vite/bin/vite.js'),'dotnet':os.environ.get('MCIS_DOTNET',''),'chrome':CHROME}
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
 pg=ctx.new_page();pg.set_default_timeout(30000)
 def guard(r):
  if r.request.url.startswith(origin+'/') or r.request.url.startswith('blob:') or r.request.url.startswith('data:'):r.continue_()
  else:R['blockedExternal'].append(r.request.url);r.abort()
 ctx.route('**/*',guard)
 reqmap={}
 def on_req(r):
  e={'t':now(),'phase':phase[0],'origin':origin,'method':r.method,'path':r.url.split(origin)[-1] if r.url.startswith(origin) else r.url[:200],'status':None};net.append(e);reqmap[r]=e
 def on_resp(r):
  e=reqmap.get(r.request)
  if e is not None:e['status']=r.status
 pg.on('request',on_req);pg.on('response',on_resp);pg.on('requestfailed',lambda r:reqmap.get(r,{}).update(failure=str(r.failure)))
 pg.on('pageerror',lambda e:R['pageerrors'].append(str(e)))
 return pg
def shot(name):page.screenshot(path=str(OUT/name),full_page=True)
def ui_role(pg):
 pg.locator('select[title="X-MCIS-Role"]').select_option('LeadInvestigator');pg.wait_for_timeout(500)
def nav(pg,label):pg.locator('nav.nav a',has_text=label).first.click()
S={}
try:
 missing=[k for k,v in R['preflight'].items() if not v['exists']]
 if missing:raise RuntimeError('preflight: required local runtime missing (no install performed): '+', '.join(missing))
 src=start('source');dst=start('target')
 pw=sync_playwright().start()
 browser=pw.chromium.launch(executable_path=CHROME,headless=True,chromium_sandbox=True);R['browserVersion']=browser.version
 sctx=browser.new_context(viewport={'width':1280,'height':900},accept_downloads=True);page=make_page(sctx,src)
 def s1():
  page.goto(src+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for()
  ui_role(page);page.get_by_text('暂无案件。',exact=False).wait_for()
  check('#/lobby' in page.url,'S1: home redirects to lobby');check(page.get_by_text('暂无案件。',exact=False).count()==1,'S1: source DB starts empty (lobby shows no case)')
  page.get_by_role('button',name='＋ 新建案件',exact=True).click()
  f=page.locator('section.w82-create')
  f.locator('label',has_text='案号').locator('input').fill(CID)
  f.locator('label',has_text='案件名称').locator('input').fill(TITLE)
  f.locator('label',has_text='事故类型').locator('select').select_option('Collision')
  f.locator('label',has_text='数据性质').locator('select').select_option('true')
  f.locator('label',has_text='事故时间').locator('input').fill('2026-01-01T08:30:00Z')
  f.locator('label',has_text='经度').locator('input').fill('121.5')
  f.locator('label',has_text='纬度').locator('input').fill('31.2')
  f.locator('label',has_text='水域 / 地点').locator('input').fill('Synthetic fairway (fictional)')
  page.get_by_role('button',name='创建案件',exact=True).click();page.get_by_role('heading',name='案件已创建',exact=True).wait_for()
  shot('01-case-created.png')
  txt=page.locator('.w82-success').inner_text();check(CID in txt and TITLE in txt,'S1: UI create receipt shows case id and title')
  page.get_by_role('link',name='进入新案件 →',exact=True).click();page.wait_for_url(re.compile(r'.*#/evidence\?case='+CID))
  return {'receipt':txt}
 step('S1 home -> lobby -> create case via UI',s1)
 def s2():
  page.get_by_role('button',name='＋ 登记已有文件副本 / 查看登记原件',exact=True).click()
  p=page.locator('section.w42-panel')
  fpath=tmp/'synthetic-vts-extract.txt';fpath.write_bytes(PAYLOAD)
  p.locator('input[type=file]').set_input_files(str(fpath))
  page.get_by_text('SHA-256：'+sha(PAYLOAD),exact=False).wait_for()
  p.locator('label',has_text='证据标题').locator('input').fill(EVT)
  p.get_by_label('原来源 / 取得或移交方式（必填）',exact=True).fill('Synthetic hand-over for UI acceptance (fictional)')
  p.locator('label',has_text='提取人').locator('input').fill('Synthetic Extractor')
  p.locator('label',has_text='提取时间 UTC').locator('input').fill('2026-01-01T09:00:00Z')
  page.get_by_role('button',name='服务端预览（不登记）',exact=True).click();page.get_by_role('heading',name='2 · 核对服务预览',exact=True).wait_for()
  pv=p.locator('section.w42-preview').inner_text();check(sha(PAYLOAD) in pv,'S2: server preview SHA-256 equals local synthetic bytes')
  shot('02-evidence-preview.png')
  p.locator('label.w42-confirm input[type=checkbox]').check()
  page.get_by_role('button',name='确认登记文件副本',exact=True).click()
  h=page.locator('#w42-receipt-title');h.wait_for();eid=h.inner_text().split('·')[-1].strip();S['evidenceId']=eid
  rc=p.locator('section.w42-receipt').inner_text();check(sha(PAYLOAD) in rc and EVT in rc,'S2: UI registration receipt shows title and SHA-256')
  shot('03-evidence-registered.png')
  page.locator('table').filter(has_text=EVT).first.wait_for()
  body=page.locator('body').inner_text();check(eid in body and EVT in body,'S2: evidence list shows the registered item')
  return {'evidenceId':eid,'sha256':sha(PAYLOAD),'receipt':rc[:3000]}
 step('S2 register synthetic evidence via UI',s2)
 def s3():
  nav(page,'国际格式报告');page.wait_for_url(re.compile(r'.*#/report\?case='+CID))
  page.get_by_role('button',name='＋ 生成报告草稿',exact=True).wait_for()
  page.wait_for_function("()=>!document.body.innerText.includes('正在载入报告数据…')",timeout=30000)
  page.get_by_role('button',name='＋ 生成报告草稿',exact=True).click();page.wait_for_url(re.compile(r'.*report=RPT-'),timeout=60000)
  page.wait_for_function("()=>{const o=document.querySelector('select[aria-label=\"报告版本\"] option:checked');return o&&o.textContent.includes(' · v')}",timeout=30000);page.wait_for_timeout(800)
  m=re.search(r'[?&]report=([^&]+)',page.url);rid=urllib.request.unquote(m.group(1));S['reportId']=rid
  opt=page.get_by_label('报告版本',exact=True).locator('option:checked').inner_text();S['versionLabel']=opt
  body=page.locator('body').inner_text();S['reportBodySource']=body
  check(rid in opt and ' · v' in opt,'S3: report version selector shows the new report id and version')
  check(S['evidenceId'] in body,'S3: draft body cites the registered evidence id')
  shot('04-report-draft.png')
  return {'reportId':rid,'versionLabel':opt}
 step('S3 generate report draft via UI',s3)
 def s4():
  with page.expect_download(timeout=90000) as dl:page.get_by_role('button',name='PDF 中文',exact=True).click()
  d=dl.value;pth=OUT/'source-report-zh.pdf';d.save_as(str(pth));b=pth.read_bytes();S['pdfSha']=sha(b)
  note=page.get_by_text('已导出',exact=False).first.inner_text(timeout=3000) if page.get_by_text('已导出',exact=False).count() else None
  R['observed']['pdfNoticeAfterDownload']=note;R['observed']['pdfNoticeShaMatches']=bool(note and S['pdfSha'] in note)
  check(b[:5]==b'%PDF-','S4: downloaded file is a PDF')
  t=subprocess.run(['pdftotext','-q',str(pth),'-'],capture_output=True,text=True).stdout;(OUT/'source-report-zh.pdf.txt').write_text(t)
  check(S['evidenceId'] in t,'S4: PDF text cites the same evidence id as the draft')
  R['observed']['pdfContainsReportId']=S['reportId'] in t
  try:page.wait_for_function("()=>{const a=document.querySelector('.rpt-audit-list');return a&&/export/i.test(a.innerText)}",timeout=15000)
  except Exception:pass
  ex=page.locator('details.rpt-audit').filter(has_text='report.export')
  if ex.count():ex.first.locator('summary').click();page.wait_for_timeout(300)
  page.wait_for_timeout(500);shot('05-pdf-exported.png')
  aud=page.locator('.rpt-audit-list').inner_text() if page.locator('.rpt-audit-list').count() else '';S['auditSource']=aud;R['observed']['sourceAudit']=aud[:3000]
  check('export' in aud.lower(),'S4: report audit list in UI shows an export event')
  R['observed']['pdfShaInSourceAuditText']=S['pdfSha'] in aud
  check(S['pdfSha'] in aud,'S4: UI audit report.export entry shows SHA-256 equal to downloaded PDF bytes')
  return {'file':d.suggested_filename,'bytes':len(b),'sha256':S['pdfSha'],'notice':note,'audit':aud[:3000]}
 step('S4 download Chinese PDF via UI',s4)
 def s5():
  nav(page,'案件大厅');page.get_by_role('heading',name='案件大厅',exact=True).wait_for();page.get_by_text(CID,exact=True).wait_for()
  with page.expect_download(timeout=90000) as dl:page.get_by_role('button',name='导出案件包：'+TITLE,exact=True).click()
  d=dl.value;pth=OUT/'source-case.mcase';d.save_as(str(pth));b=pth.read_bytes();S['mcaseSha']=sha(b)
  with zipfile.ZipFile(pth) as z:names=z.namelist()
  R['observed']['mcaseMembers']=names;check(len(b)>0 and names,'S5: .mcase downloaded and is a ZIP')
  page.wait_for_timeout(500);shot('06-mcase-exported.png')
  return {'file':d.suggested_filename,'bytes':len(b),'sha256':S['mcaseSha'],'members':names}
 step('S5 export case package (.mcase) via lobby UI',s5)
 sctx.close()
 tctx=browser.new_context(viewport={'width':1280,'height':900},accept_downloads=True);page=make_page(tctx,dst)
 def s6():
  page.goto(dst+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for();ui_role(page)
  page.get_by_text('暂无案件。',exact=False).wait_for();check(page.get_by_text('暂无案件。',exact=False).count()==1,'S6: target DB starts empty (lobby shows no case)')
  page.get_by_role('button',name='选择基础资料包',exact=True).click()
  page.get_by_label('基础资料 .mcase 文件',exact=True).set_input_files(str(OUT/'source-case.mcase'))
  page.get_by_role('button',name='上传并预览基础资料',exact=True).click();page.get_by_role('heading',name='服务端受限恢复范围预览',exact=True).wait_for()
  pv=page.locator('div.w85-summary').inner_text()+'\n'+page.locator('aside.w85-summary').inner_text();check(CID in pv and S['mcaseSha'] in pv,'S6: import preview shows same case id and package SHA-256')
  shot('07-import-preview.png')
  page.get_by_role('checkbox',name=re.compile('^我已核对案号')).check()
  page.get_by_role('button',name='确认首次导入',exact=True).click();page.get_by_text('已核验服务端导入回执',exact=True).wait_for(timeout=60000)
  shot('08-import-receipt.png')
  return {'preview':pv[:3000]}
 step('S6 import .mcase into empty target via existing lobby UI',s6)
 def s7():
  page.get_by_role('button',name='刷新案件列表',exact=True).click()
  item=page.locator('ul.w8-cases li').filter(has_text=CID);item.first.wait_for();page.wait_for_timeout(300);R['observed']['targetLobbyItemCount']=item.count();R['observed']['targetLobbyItems']=page.locator('ul.w8-cases li').all_inner_texts();check(item.count()==1 and TITLE in item.inner_text(),'S7: target lobby lists the same case id and title once')
  item.get_by_role('link',name='进入案件：'+TITLE,exact=True).click();page.wait_for_url(re.compile(r'.*#/evidence\?case='+CID));page.wait_for_timeout(1500)
  ev=page.locator('body').inner_text();check(S['evidenceId'] in ev and EVT in ev and sha(PAYLOAD) in ev,'S7: target evidence page shows same evidence id, title and SHA-256')
  shot('09-target-evidence.png')
  nav(page,'国际格式报告');page.wait_for_url(re.compile(r'.*#/report\?case='+CID))
  page.wait_for_function("()=>!document.body.innerText.includes('正在载入报告数据…')",timeout=30000);page.wait_for_timeout(800)
  sel=page.get_by_label('报告版本',exact=True);opts=sel.locator('option').all_inner_texts();R['observed']['targetReportOptions']=opts
  check(any(S['reportId'] in o for o in opts),'S7: target report selector lists the same report id')
  if any(S['reportId'] in o for o in opts):
   sel.select_option(S['reportId']);page.wait_for_url(re.compile(r'.*report='+re.escape(S['reportId'])));page.wait_for_timeout(1200)
  opt=sel.locator('option:checked').inner_text();check(opt==S['versionLabel'],'S7: target report version label equals source (same version)')
  body=page.locator('body').inner_text();check(S['evidenceId'] in body,'S7: target report still cites the same evidence id')
  ex=page.locator('details.rpt-audit').filter(has_text='report.export')
  if ex.count():ex.first.locator('summary').click();page.wait_for_timeout(300)
  aud=page.locator('.rpt-audit-list').inner_text() if page.locator('.rpt-audit-list').count() else ''
  R['observed']['pdfShaInTargetAuditText']=S['pdfSha'] in aud;check(S['pdfSha'] in aud,'S7: target UI audit keeps the report.export entry with the same PDF SHA-256');R['observed']['targetAudit']=aud[:3000]
  shot('10-target-report.png')
  page.reload();page.wait_for_function("()=>!document.body.innerText.includes('正在载入报告数据…')",timeout=30000);page.wait_for_timeout(800)
  check(page.get_by_label('报告版本',exact=True).locator('option:checked').inner_text()==S['versionLabel'],'S7: after reload the same report version is shown')
  shot('11-target-report-reloaded.png')
  return {'targetOption':opt,'auditHasPdfSha':S['pdfSha'] in aud}
 step('S7 reopen case in target via UI and compare',s7)
 code=0 if not R['failed'] else 1
except Stop:code=2
except Exception as e:R['exception']=repr(e);code=2
finally:
 R['summary']={k:v for k,v in S.items() if k not in('reportBodySource','auditSource')}
 try:
  if pw:pw.stop()
 except Exception as e:R['playwrightStopError']=repr(e)
 for p in procs:
  if p.poll() is None:
   p.terminate()
   try:p.wait(10)
   except subprocess.TimeoutExpired:p.kill()
 log.close();R['exitCode']=code
 (OUT/'network.json').write_text(json.dumps(net,ensure_ascii=False,indent=1))
 R['screenshots']={f.name:sha(f.read_bytes()) for f in sorted(OUT.glob('*.png'))}
 (OUT/'receipt.json').write_text(json.dumps(R,ensure_ascii=False,indent=1,default=str))
 print(json.dumps({'steps':[(s['step'],s['result']) for s in R['steps']],'stoppedAt':R['stoppedAt'],'passed':sum(R['checks'].values()),'total':len(R['checks']),'failed':R['failed'],'exit':code},ensure_ascii=False))
sys.exit(code)
