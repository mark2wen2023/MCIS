"""W11 combined gate on one candidate (case-context fix + local display auto-layout) at fixed base 875ccc50.
Real sandboxed Chrome -> existing Vite -> real loopback FastAPI + real C# CLI (MCIS_DOTNET) -> temporary SQLite.
Evidence page -> sidebar ECFC -> preview -> one auto-layout toggle -> one explicit save -> restart service on the same DB
-> evidence page of the same case -> sidebar ECFC -> read back. No API doubles, no /api interception. Fictional data only.
Layout persistence is recorded as observed, not asserted. Not source-link/archive/replay/other-case-write acceptance."""
import hashlib,json,os,re,socket,sqlite3,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).parent
OUT=Path(os.environ.get('W11_GATE_OUT','/tmp/w11-gate-out'));OUT.mkdir(parents=True,exist_ok=True)
PY=os.environ['W11_SERVICE_PYTHON'];CHROME=os.environ.get('MCIS_BROWSER_BIN','/opt/google/chrome/google-chrome')
CID='W11-GATE-FICTIONAL';DEMO='CASE-2026-DEMO-LILY-MARY';SVG='svg[aria-label="人工 ECFC 假设示意图"]'
receipt={'chrome':CHROME,'sandbox':'chromium_sandbox=True, no --no-sandbox','apiDoubles':False,'checks':{},'failed':[],'steps':[],'phases':{},'pageerrors':[],'blockedExternal':[],'observed':{}}
def check(v,label):
 receipt['checks'][label]=bool(v)
 if not v:receipt['failed'].append(label)
data=Path(tempfile.mkdtemp(prefix='w11-gate-'));receipt['tempData']=str(data)
def q(sql):
 with sqlite3.connect(data/'mcis.db') as s:return s.execute(sql).fetchall()
def counts():return [q('select count(*) from '+t)[0][0] for t in ('ecfc_drafts','ecfc_draft_audit','ecfc_draft_requests')]
def evidence_rows():return q('select * from evidence_items order by 1,2')
log=open(OUT/'services.log','w');procs={}
def free():
 s=socket.socket();s.bind(('127.0.0.1',0));p=s.getsockname()[1];s.close();return p
apiport,webport=free(),free()
def wait(port,path,p):
 for _ in range(600):
  if p.poll() is not None:raise RuntimeError(f'owned process exited {p.returncode}')
  try:urllib.request.urlopen(f'http://127.0.0.1:{port}{path}',timeout=1);return
  except Exception:time.sleep(.1)
 raise RuntimeError('owned server unavailable')
def start_api(tag):
 l=socket.socket();l.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);l.bind(('127.0.0.1',apiport));l.listen(128)
 p=subprocess.Popen([PY,'-B',str(HERE/'server.py')],env={**os.environ,'PYTHONPATH':str(ROOT/'service'),'W11_GATE_DATA':str(data),'W11_GATE_FD':str(l.fileno())},pass_fds=(l.fileno(),),stdout=log,stderr=subprocess.STDOUT);l.close();procs['api']=p
 wait(apiport,'/api/v1/health',p);receipt['phases'][tag]={'apiPid':p.pid}
def stop(n):
 p=procs.pop(n,None)
 if p and p.poll() is None:
  p.terminate()
  try:p.wait(10)
  except subprocess.TimeoutExpired:p.kill();p.wait()
 return p.returncode if p else None
code=1;page=None
try:
 start_api('first')
 procs['web']=subprocess.Popen(['node','node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',str(webport),'--strictPort'],cwd=ROOT/'web',env={**os.environ,'MCIS_API':f'http://127.0.0.1:{apiport}'},stdout=log,stderr=subprocess.STDOUT)
 wait(webport,'/',procs['web']);origin=f'http://127.0.0.1:{webport}'
 ev0=evidence_rows();receipt['evidenceRowsBefore']=ev0
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=CHROME,headless=True,chromium_sandbox=True);receipt['browserVersion']=browser.version
  api=[];bodies=[]
  def context():
   c=browser.new_context(viewport={'width':1280,'height':900})
   c.add_init_script("localStorage.setItem('mcis.role','LeadInvestigator');localStorage.setItem('mcis.operator','Synthetic W11 Gate')")
   def guard(r):
    if r.request.url.startswith(origin+'/'):r.continue_()
    else:receipt['blockedExternal'].append(r.request.url);r.abort()
   c.route('**/*',guard)
   pg=c.new_page();pg.set_default_timeout(30000)
   pg.on('pageerror',lambda e:receipt['pageerrors'].append(str(e)))
   pg.on('response',lambda r:api.append({'method':r.request.method,'path':r.url.split(origin)[-1],'status':r.status}) if '/api/' in r.url else None)
   pg.on('request',lambda r:bodies.append({'path':r.url.split(origin)[-1],'body':r.post_data_json}) if r.method=='POST' and '/ecfc/' in r.url else None)
   return c,pg
  mark=[0]
  def step(pg,name,shot):
   pg.wait_for_function("()=>{const f=document.querySelector('.sidebar-foot span:last-child');return f&&!f.textContent.includes('…')}",timeout=20000)
   pg.wait_for_load_state('networkidle');pg.wait_for_timeout(300)
   m=re.search(r'[?&]case=([^&]+)',pg.url);uc=urllib.request.unquote(m.group(1)) if m else None
   chip=pg.locator('.case-chip b').inner_text();foot=pg.locator('.sidebar-foot span:last-child').inner_text()
   new=api[mark[0]:];mark[0]=len(api)
   ids=sorted({x.group(1) for a in new for x in [re.match(r'/api/v1/cases/([^/?:]+)',a['path'])] if x})
   receipt['steps'].append({'step':name,'url':pg.url.split(origin)[-1],'urlCase':uc,'headerCase':chip,'footer':foot,'caseScopedIds':ids,'requests':new})
   pg.screenshot(path=str(OUT/shot),full_page=True)
   check(uc==CID and chip==CID,f'{name}: URL and header case are {CID}')
   check(ids in ([CID],[]),f'{name}: case-scoped API requests only name {CID}')
   check(DEMO not in json.dumps(new),f'{name}: no demo-case request')
   check('ONLINE' in foot and 'OFFLINE' not in foot,f'{name}: footer ONLINE')
  def nav(pg,label):pg.locator('nav.nav a',has_text=label).first.click()
  def pos(pg):return pg.eval_on_selector_all(SVG+' g[data-node-id]','gs=>Object.fromEntries(gs.map(g=>[g.dataset.nodeId,[+g.dataset.x,+g.dataset.y]]))')
  def titles(pg):return pg.eval_on_selector_all(SVG+' title','ts=>ts.map(t=>t.textContent)')
  def preview(pg):pg.get_by_role('button',name='预览结构与方法提示（不保存）',exact=True).click();pg.get_by_role('heading',name='结构已接受 · 方法提示单列',exact=True).wait_for();pg.locator(SVG).wait_for()
  def server_draft(pg):return pg.evaluate("async(u)=>{const r=await fetch(u,{headers:{'X-MCIS-Role':'LeadInvestigator','X-MCIS-Operator':'Synthetic W11 Gate'},cache:'no-store'});return {status:r.status,body:await r.json()}}",f'/api/v1/cases/{CID}/ecfc/draft')
  # phase 1
  ctx,page=context()
  page.goto(origin+'/#/evidence?case='+CID);step(page,'1 evidence page (entry)','01-evidence.png')
  nav(page,'ECFC 因果链');page.get_by_label('调查范围 / 假设说明',exact=True).wait_for();step(page,'2 sidebar -> ECFC','02-ecfc.png')
  check(counts()==[0,0,0],'empty before any action')
  page.get_by_label('调查范围 / 假设说明',exact=True).fill('W11 fictional combined gate hypothesis')
  add=lambda:page.get_by_role('button',name='添加人工节点',exact=True).click()
  add();page.get_by_label('节点描述 1',exact=True).fill('Fictional vessel alters course')
  add();page.get_by_label('节点描述 2',exact=True).fill('Fictional lookout sights target')
  add();page.get_by_label('节点类型 3',exact=True).select_option('Condition');page.get_by_label('节点描述 3',exact=True).fill('Fictional restricted visibility');page.get_by_label('泳道 3',exact=False).fill('-1')
  edge=lambda:page.get_by_role('button',name='添加人工连线',exact=True).click()
  edge();page.get_by_label('起点 ID 1',exact=True).fill('N1');page.get_by_label('终点 ID 1',exact=True).fill('N2')
  edge();page.get_by_label('起点 ID 2',exact=True).fill('N3');page.get_by_label('终点 ID 2',exact=True).fill('N2')
  page.locator('.ecfc-source input').check();page.get_by_label('标记为核心事故候选',exact=False).first.check()
  preview(page);check(counts()==[0,0,0],'preview through real CLI is zero-write')
  check(page.get_by_role('status').filter(has_text='本地自动布局').count()==0,'before layout change: input-order schematic shown')
  p_in,t_in=pos(page),titles(page);receipt['positionsInputOrder']=p_in
  page.screenshot(path=str(OUT/'03-preview-input-order.png'),full_page=True)
  page.get_by_role('button',name='自动布局（仅调整显示坐标）',exact=True).click()
  page.get_by_role('button',name='恢复输入顺序示意布局',exact=True).wait_for()
  p_auto,t_auto=pos(page),titles(page);receipt['positionsAutoLayout']=p_auto
  receipt['layoutStatus']=page.get_by_role('status').filter(has_text='本地自动布局').inner_text()
  page.screenshot(path=str(OUT/'04-after-auto-layout.png'),full_page=True)
  check(p_in['N3'][0]!=p_auto['N3'][0] and p_auto['N3'][0]==p_auto['N2'][0] and p_auto['N3'][1]<p_auto['N2'][1],'one layout change: condition N3 moves to its target N2 column, above it')
  check(p_in['N1']==p_auto['N1'] or p_auto['N1'][0]<p_auto['N2'][0],'primary sequence N1 before N2 kept')
  check(t_in==t_auto,'layout change keeps node/edge titles (text, lane, time) unchanged')
  check(counts()==[0,0,0],'layout change is zero-write')
  check(page.get_by_label('节点描述 1',exact=False).input_value()=='Fictional vessel alters course' and page.get_by_label('终点 ID 2',exact=True).input_value()=='N2' and page.get_by_label('泳道 3',exact=False).input_value()=='-1','form draft unchanged after layout')
  page.get_by_label('我了解保存后整个案件暂不能导出',exact=False).check()
  page.get_by_role('button',name='保存 ECFC 人工草稿',exact=True).click();page.get_by_text('此请求的保存回执已核验。',exact=False).wait_for()
  check(counts()==[1,1,1],'one explicit save commits exactly once')
  page.screenshot(path=str(OUT/'05-saved-receipt.png'),full_page=True)
  pv=[b for b in bodies if b['path'].endswith('/preview')];sv=[b for b in bodies if b['path'].endswith('/save')]
  receipt['postBodies']=bodies
  check(len(sv)==1 and pv and sv[0]['body'].get('draft')==pv[-1]['body'].get('draft'),'saved draft equals previewed draft (layout did not alter it)')
  saved=server_draft(page);receipt['savedEnvelope']=saved
  d0=saved['body']['document']
  check(saved['status']==200 and d0['revision']==1 and d0['caseId']==CID,'saved revision 1 for the same case')
  check(d0['draft']==sv[0]['body']['draft'],'server draft equals the save request draft')
  receipt['observed']['coreIssues']=[(i['code'],i['isError']) for i in d0['validation']['issues']]
  check(not [i for i in d0['validation']['issues'] if i['isError']],'real core: no error-level issue in the saved draft')
  receipt['observed']['savedDocumentKeys']=sorted(d0.keys());receipt['observed']['savedDraftKeys']=sorted(d0['draft'].keys())
  receipt['observed']['savedNodeKeys']=sorted({k for n in d0['draft']['nodes'] for k in n})
  ctx.close()
  receipt['phases']['first']['apiExit']=stop('api');receipt['dbSha256BetweenRestarts']=hashlib.sha256((data/'mcis.db').read_bytes()).hexdigest()
  # phase 2
  start_api('restart');check(receipt['phases']['restart']['apiPid']!=receipt['phases']['first']['apiPid'],'service process restarted on the same DB')
  ctx,page=context();mark[0]=len(api)
  page.goto(origin+'/#/evidence?case='+CID);step(page,'6 after restart: evidence page','06-evidence-after-restart.png')
  nav(page,'ECFC 因果链');page.get_by_text('已读取保存版本 1。',exact=False).wait_for();step(page,'7 after restart: sidebar -> ECFC readback','07-ecfc-readback.png')
  back=server_draft(page);receipt['reopenedEnvelope']=back;d1=back['body']['document']
  check(d1['revision']==d0['revision']==1 and d1['digest']==d0['digest'],'same revision and digest after restart')
  check(d1['draft']==d0['draft'] and d1['sources']==d0['sources'],'same draft and sources after restart')
  check(d1['caseId']==CID and d1.get('status')==d0.get('status') and d1.get('strength')==d0.get('strength'),'same case and pending (to-be-verified) status')
  receipt['observed']['readbackStatus']={'status':d1.get('status'),'strength':d1.get('strength')}
  check(page.get_by_label('节点描述 2',exact=False).input_value()=='Fictional lookout sights target' and page.get_by_label('起点 ID 2',exact=True).input_value()=='N3','page shows saved nodes and edges')
  preview(page);p_re=pos(page);receipt['positionsAfterRestart']=p_re
  receipt['observed']['layoutAfterRestart']={'autoButtonPressed':page.get_by_role('button',name='自动布局（仅调整显示坐标）',exact=True).count()==0,'equalsInputOrder':p_re==p_in,'equalsAutoLayout':p_re==p_auto,'layoutKeysInSavedDocument':[k for k in receipt['observed']['savedDocumentKeys'] if 'layout' in k.lower() or 'position' in k.lower()]}
  page.screenshot(path=str(OUT/'08-readback-preview.png'),full_page=True)
  check(counts()==[1,1,1],'re-preview after restart is zero-write')
  page.get_by_role('button',name='读取审计摘要',exact=True).click();page.get_by_text('版本 1 ·',exact=False).wait_for()
  check(page.get_by_text('版本 1 ·',exact=False).count()==1 and page.get_by_text('版本 2 ·',exact=False).count()==0,'audit summary shows exactly one save')
  page.screenshot(path=str(OUT/'09-audit.png'),full_page=True)
  cols=[c[1] for c in q('pragma table_info(ecfc_draft_audit)')];rows=[dict(zip(cols,r)) for r in q('select * from ecfc_draft_audit')];receipt['auditRows']=rows
  check(len(rows)==1 and CID in json.dumps(rows,default=str),'database audit has exactly one row for the case')
  ctx.close();browser.close()
 receipt['apiResponses']=api
 check(len([a for a in api if a['method']=='POST' and a['path'].endswith('/save')])==1,'exactly one save POST across both phases')
 check(not [a for a in api if a['method']=='POST' and not a['path'].endswith(('/save','/preview'))] and not [a for a in api if a['method'] not in ('GET','POST')],'only GET, preview and the one save')
 check(evidence_rows()==ev0,'evidence rows unchanged')
 check(not receipt['pageerrors'] and not receipt['blockedExternal'],'no page errors, no external requests')
 receipt['non2xx']=[a for a in api if a['status']>=400];receipt['finalCounts']=counts()
 code=0 if not receipt['failed'] else 1
except Exception as e:
 receipt['exception']=repr(e);code=2
 try:
  if page:page.screenshot(path=str(OUT/'99-failure.png'),full_page=True);receipt['failureLabels']=page.eval_on_selector_all('label','ls=>ls.map(l=>l.textContent.slice(0,60))')[:60]
 except Exception as e2:receipt['failureCapture']=repr(e2)
finally:
 receipt['phases'].setdefault('restart',{})['apiExit']=stop('api');receipt['webExit']=stop('web');log.close();receipt['exitCode']=code
 receipt['screenshots']={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(OUT.glob('*.png'))}
 (OUT/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=1,default=str))
 print(json.dumps({'passed':sum(receipt['checks'].values()),'total':len(receipt['checks']),'failed':receipt['failed'],'exception':receipt.get('exception'),'observed':receipt['observed'],'exit':code},ensure_ascii=False))
sys.exit(code)
