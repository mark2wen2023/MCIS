"""W11 supplementary acceptance (r3 harness fix) on fixed product bytes a80f62f (no product change).
r3 changes vs a61aa2c (harness only): lobby wait no longer requires footer ONLINE (lobby has no selected case, footer is neutral by design); whole-run network log (request+response, timestamps, phases, nothing filtered) in network.json; stop screenshot captured before the browser closes. All gates incl. "no default/demo-case request" are unchanged and NOT waived.
Real sandboxed Chrome -> existing Vite -> real loopback FastAPI + real C# CLI (MCIS_DOTNET) -> temporary SQLite.
PREPARATION (not acceptance): one saved revision-1 draft created through the existing ECFC UI in a separate browser context.
ACCEPTANCE: product home -> case lobby list -> click the case -> evidence page -> sidebar ECFC -> read back revision 1
-> edit one existing node description -> one explicit save -> revision 2, old audit row byte-identical, exactly one new audit row.
No API doubles, no /api interception, no URL deep link in the acceptance phase. Fictional data only."""
import datetime,hashlib,json,os,re,socket,sqlite3,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).parent
OUT=Path(os.environ.get('W11_LOBBY_OUT','/tmp/w11-lobby-out'));OUT.mkdir(parents=True,exist_ok=True)
PY=os.environ['W11_SERVICE_PYTHON'];CHROME=os.environ.get('MCIS_BROWSER_BIN','/opt/google/chrome/google-chrome')
CID='W11-LOBBY-FICTIONAL';TITLE='W11 fictional lobby edit';DEMO='CASE-2026-DEMO-LILY-MARY'
OLD='Fictional vessel alters course';NEW='Fictional vessel alters course to starboard (edited in acceptance)'
receipt={'chrome':CHROME,'sandbox':'chromium_sandbox=True, no --no-sandbox','apiDoubles':False,'checks':{},'failed':[],'preparation':{},'steps':[],'pageerrors':[],'blockedExternal':[],'observed':{}}
def check(v,label):
 receipt['checks'][label]=bool(v)
 if not v:receipt['failed'].append(label)
data=Path(tempfile.mkdtemp(prefix='w11-lobby-'));receipt['tempData']=str(data)
def q(sql):
 with sqlite3.connect(data/'mcis.db') as s:return s.execute(sql).fetchall()
def counts():return [q('select count(*) from '+t)[0][0] for t in ('ecfc_drafts','ecfc_draft_audit','ecfc_draft_requests')]
def audit_raw():return q('select * from ecfc_draft_audit order by 1,2,3')
def audit_rows():
 cols=[c[1] for c in q('pragma table_info(ecfc_draft_audit)')];return [dict(zip(cols,r)) for r in audit_raw()]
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
def stop(n):
 p=procs.pop(n,None)
 if p and p.poll() is None:
  p.terminate()
  try:p.wait(10)
  except subprocess.TimeoutExpired:p.kill();p.wait()
 return p.returncode if p else None
code=1;page=None
pre={'servicePython':PY,'viteEntry':str(ROOT/'web/node_modules/vite/bin/vite.js'),'dotnet':os.environ.get('MCIS_DOTNET',''),'chrome':CHROME}
receipt['preflight']={k:{'path':v,'exists':bool(v) and os.path.exists(v)} for k,v in pre.items()}
try:
 missing=[k for k,v in receipt['preflight'].items() if not v['exists']]
 if missing:raise RuntimeError('preflight: required local runtime missing (no install performed): '+', '.join(missing))
 l=socket.socket();l.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);l.bind(('127.0.0.1',apiport));l.listen(128)
 procs['api']=subprocess.Popen([PY,'-B',str(HERE/'server.py')],env={**os.environ,'PYTHONPATH':str(ROOT/'service'),'W11_LOBBY_DATA':str(data),'W11_LOBBY_FD':str(l.fileno())},pass_fds=(l.fileno(),),stdout=log,stderr=subprocess.STDOUT);l.close()
 wait(apiport,'/api/v1/health',procs['api']);receipt['apiPid']=procs['api'].pid
 procs['web']=subprocess.Popen(['node','node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',str(webport),'--strictPort'],cwd=ROOT/'web',env={**os.environ,'MCIS_API':f'http://127.0.0.1:{apiport}'},stdout=log,stderr=subprocess.STDOUT)
 wait(webport,'/',procs['web']);origin=f'http://127.0.0.1:{webport}'
 ev0=evidence_rows();receipt['evidenceRowsBefore']=ev0
 pw=sync_playwright().start()
 if True:
  browser=pw.chromium.launch(executable_path=CHROME,headless=True,chromium_sandbox=True);receipt['browserVersion']=browser.version
  api=[];bodies=[];net=[];phase=['prep'];reqmap={};t0=time.time()
  def now():return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]+'Z'
  def context():
   c=browser.new_context(viewport={'width':1280,'height':900})
   c.add_init_script("localStorage.setItem('mcis.role','LeadInvestigator');localStorage.setItem('mcis.operator','Synthetic W11 Lobby')")
   def guard(r):
    if r.request.url.startswith(origin+'/'):r.continue_()
    else:receipt['blockedExternal'].append(r.request.url);r.abort()
   c.route('**/*',guard)
   pg=c.new_page();pg.set_default_timeout(30000)
   def on_req(r):
    e={'tReq':now(),'msSinceStart':int((time.time()-t0)*1000),'phase':phase[0],'urlAtEvent':pg.url.split(origin)[-1],'method':r.method,'path':r.url.split(origin)[-1] if r.url.startswith(origin) else r.url,'status':None};net.append(e);reqmap[r]=e
   def on_resp(r):
    e=reqmap.get(r.request)
    if e is not None:e['status']=r.status;e['tResp']=now()
   def on_fail(r):
    e=reqmap.get(r);
    if e is not None:e['failure']=str(r.failure);e['tFail']=now()
   pg.on('request',on_req);pg.on('response',on_resp);pg.on('requestfailed',on_fail)
   pg.on('pageerror',lambda e:receipt['pageerrors'].append(str(e)))
   pg.on('response',lambda r:api.append({'method':r.request.method,'path':r.url.split(origin)[-1],'status':r.status}) if '/api/' in r.url else None)
   pg.on('request',lambda r:bodies.append({'path':r.url.split(origin)[-1],'body':r.post_data_json}) if r.method=='POST' and '/ecfc/' in r.url else None)
   return c,pg
  mark=[0]
  def settle(pg,lobby=False):
   if lobby:
    pg.wait_for_function("()=>location.hash.startsWith('#/lobby')&&!!document.querySelector('.sidebar-foot span:last-child')",timeout=20000)
   else:
    pg.wait_for_function("()=>{const f=document.querySelector('.sidebar-foot span:last-child');return f&&!f.textContent.includes('…')}",timeout=20000)
   pg.wait_for_load_state('networkidle');pg.wait_for_timeout(300)
  def step(pg,name,shot,expect_case=True,lobby=False):
   settle(pg,lobby)
   m=re.search(r'[?&]case=([^&]+)',pg.url);uc=urllib.request.unquote(m.group(1)) if m else None
   chip=pg.locator('.case-chip b').inner_text();foot=pg.locator('.sidebar-foot span:last-child').inner_text()
   new=api[mark[0]:];mark[0]=len(api)
   ids=sorted({x.group(1) for a in new for x in [re.match(r'/api/v1/cases/([^/?:]+)',a['path'])] if x})
   receipt['steps'].append({'step':name,'url':pg.url.split(origin)[-1],'urlCase':uc,'headerCase':chip,'footer':foot,'caseScopedIds':ids,'requests':new})
   pg.screenshot(path=str(OUT/shot),full_page=True)
   if expect_case:check(uc==CID and chip==CID,f'{name}: URL and header case are {CID}')
   check(ids in ([CID],[]),f'{name}: case-scoped API requests only name {CID}')
   check(DEMO not in json.dumps(new),f'{name}: no demo-case request')
   if lobby:check(foot.strip()=='…' and 'ONLINE' not in foot and 'OFFLINE' not in foot,f'{name}: lobby footer is neutral (no case selected: neither ONLINE nor OFFLINE)')
   else:check('ONLINE' in foot and 'OFFLINE' not in foot,f'{name}: footer ONLINE')
   return chip
  def nav(pg,label):pg.locator('nav.nav a',has_text=label).first.click()
  def server_draft(pg):return pg.evaluate("async(u)=>{const r=await fetch(u,{headers:{'X-MCIS-Role':'LeadInvestigator','X-MCIS-Operator':'Synthetic W11 Lobby'},cache:'no-store'});return {status:r.status,body:await r.json()}}",f'/api/v1/cases/{CID}/ecfc/draft')
  # ---------------- PREPARATION (not acceptance): one saved revision-1 draft via the existing ECFC UI ----------------
  ctx,page=context()
  page.goto(origin+'/#/evidence?case='+CID);settle(page)
  nav(page,'ECFC 因果链');page.get_by_label('调查范围 / 假设说明',exact=True).wait_for();settle(page)
  receipt['preparation']['countsBefore']=counts()
  page.get_by_label('调查范围 / 假设说明',exact=True).fill('W11 fictional lobby edit hypothesis')
  add=lambda:page.get_by_role('button',name='添加人工节点',exact=True).click()
  add();page.get_by_label('节点描述 1',exact=True).fill(OLD)
  add();page.get_by_label('节点描述 2',exact=True).fill('Fictional lookout sights target')
  add();page.get_by_label('节点类型 3',exact=True).select_option('Condition');page.get_by_label('节点描述 3',exact=True).fill('Fictional restricted visibility');page.get_by_label('泳道 3',exact=False).fill('-1')
  edge=lambda:page.get_by_role('button',name='添加人工连线',exact=True).click()
  edge();page.get_by_label('起点 ID 1',exact=True).fill('N1');page.get_by_label('终点 ID 1',exact=True).fill('N2')
  edge();page.get_by_label('起点 ID 2',exact=True).fill('N3');page.get_by_label('终点 ID 2',exact=True).fill('N2')
  page.locator('.ecfc-source input').check();page.get_by_label('标记为核心事故候选',exact=False).first.check()
  page.get_by_label('我了解保存后整个案件暂不能导出',exact=False).check()
  page.get_by_role('button',name='保存 ECFC 人工草稿',exact=True).click();page.get_by_text('此请求的保存回执已核验。',exact=False).wait_for()
  page.screenshot(path=str(OUT/'00-prep-saved-revision1.png'),full_page=True)
  d1=server_draft(page)['body']['document'];receipt['preparation']['revision1']=d1
  receipt['preparation']['countsAfter']=counts();receipt['preparation']['apiRequests']=list(api);receipt['preparation']['postBodies']=list(bodies)
  prep_ok=d1['revision']==1 and d1['caseId']==CID and d1['draft']['nodes'][0]['text']==OLD and counts()==[1,1,1] and not [i for i in d1['validation']['issues'] if i['isError']]
  receipt['preparation']['ok']=prep_ok
  if not prep_ok:raise RuntimeError('preparation did not produce a clean saved revision 1')
  audit_before=audit_raw();receipt['auditRawBeforeAcceptance']=audit_before;row1=audit_rows()[0]
  ctx.close()
  # ---------------- ACCEPTANCE ----------------
  api_mark=len(api);body_mark=len(bodies);mark[0]=api_mark
  ctx,page=context()
  phase[0]='A1-home-bootstrap'
  page.goto(origin+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for()
  page.get_by_text(CID,exact=True).wait_for()
  phase[0]='A1-lobby'
  chip=step(page,'A1 product home -> case lobby','01-lobby.png',expect_case=False,lobby=True)
  check(page.url.split(origin)[-1].startswith('/#/lobby'),'A1: product home redirects to #/lobby')
  check(chip=='尚未选择','A1: header shows no case selected on the lobby')
  item=page.locator('ul.w8-cases li').filter(has_text=CID)
  receipt['observed']['lobbyStatus']=page.get_by_role('status').first.inner_text();receipt['observed']['lobbyItemText']=item.inner_text()
  check(item.count()==1,'A1: lobby list shows exactly one entry for the case')
  phase[0]='A2-enter-case'
  item.get_by_role('link',name='进入案件：'+TITLE,exact=True).click()
  step(page,'A2 lobby click -> case evidence page','02-evidence-from-lobby.png')
  check('/#/evidence?case=' in page.url,'A2: lobby link lands on the evidence page of the case')
  nav(page,'ECFC 因果链');page.get_by_text('已读取保存版本 1。',exact=False).wait_for()
  step(page,'A3 sidebar -> ECFC readback revision 1','03-ecfc-revision1.png')
  check(page.get_by_label('节点描述 1',exact=False).input_value()==OLD,'A3: UI shows the saved node description (revision 1)')
  check(counts()==[1,1,1] and audit_raw()==audit_before,'A3: entering via lobby is zero-write')
  page.get_by_label('节点描述 1',exact=False).fill(NEW)
  page.get_by_text('尚有未保存的人工草稿。',exact=True).wait_for()
  page.screenshot(path=str(OUT/'04-edited-unsaved.png'),full_page=True)
  check(counts()==[1,1,1],'A4: editing is zero-write until explicit save')
  page.get_by_label('我了解保存后整个案件暂不能导出',exact=False).check()
  phase[0]='A5-save'
  page.get_by_role('button',name='保存 ECFC 人工草稿',exact=True).click();page.get_by_text('此请求的保存回执已核验。',exact=False).wait_for()
  phase[0]='A6-readback'
  page.screenshot(path=str(OUT/'05-saved-receipt-revision2.png'),full_page=True)
  sv=[b for b in bodies[body_mark:] if b['path'].endswith('/save')];receipt['acceptancePostBodies']=bodies[body_mark:]
  check(len(sv)==1,'A5: exactly one save POST in acceptance')
  sb=sv[0]['body']
  check(sb['expectedDigest']==d1['digest'],'A5: save request is bound to revision-1 digest')
  d2r=server_draft(page);d2=d2r['body']['document'];receipt['revision2']=d2
  check(d2r['status']==200 and d2['caseId']==CID,'A5: server draft is the same case')
  check(d2['revision']==2,'A5: revision went from 1 to exactly 2')
  check(d2['digest']!=d1['digest'],'A5: digest changed')
  check(d2['draft']['nodes'][0]['text']==NEW and d1['draft']['nodes'][0]['text']==OLD,'A5: node N1 description changed (read back)')
  n1a={k:v for k,v in d1['draft']['nodes'][0].items() if k!='text'};n1b={k:v for k,v in d2['draft']['nodes'][0].items() if k!='text'}
  check(n1a==n1b and d1['draft']['nodes'][1:]==d2['draft']['nodes'][1:] and d1['draft']['edges']==d2['draft']['edges'] and d1['draft']['scope']==d2['draft']['scope'] and d1['sources']==d2['sources'],'A5: only that one field changed (other nodes, edges, scope, sources identical)')
  check(d2['draft']==sb['draft'],'A5: server draft equals the save request draft')
  check(not [i for i in d2['validation']['issues'] if i['isError']],'A5: real core reports no error-level issue')
  receipt['observed']['coreIssuesRevision2']=[(i['code'],i['isError']) for i in d2['validation']['issues']]
  receipt['observed']['statusRevision2']={'status':d2.get('status'),'strength':d2.get('strength')}
  page.get_by_role('button',name='重新打开服务端草稿（放弃未保存修改）',exact=True).click();page.get_by_text('已读取保存版本 2。',exact=False).wait_for()
  check(page.get_by_label('节点描述 1',exact=False).input_value()==NEW,'A6: reopened UI shows the edited description (revision 2)')
  page.screenshot(path=str(OUT/'06-reopened-revision2.png'),full_page=True)
  page.get_by_role('button',name='读取审计摘要',exact=True).click();page.get_by_text('版本 2 ·',exact=False).wait_for()
  check(page.get_by_text('版本 2 ·',exact=False).count()==1 and page.get_by_text('版本 1 ·',exact=False).count()==1 and page.get_by_text('版本 3 ·',exact=False).count()==0,'A6: UI audit summary lists revision 2 and revision 1 once each')
  page.screenshot(path=str(OUT/'07-audit-summary.png'),full_page=True)
  after=audit_raw();rows=audit_rows();receipt['auditRowsAfter']=rows
  check(counts()==[1,2,2],'A7: DB counts drafts/audit/requests = [1,2,2]')
  check(len(after)==2 and after[0]==audit_before[0],'A7: old audit row unchanged byte-for-byte')
  new=[r for r in rows if r!=row1]
  check(len(new)==1,'A7: exactly one new audit row')
  ev=json.loads(new[0]['doc']) if isinstance(new[0].get('doc'),str) else new[0].get('doc')
  receipt['observed']['newAuditRowColumns']=sorted(new[0].keys())
  e1=json.loads(row1['doc']) if isinstance(row1.get('doc'),str) else row1.get('doc')
  check(ev['caseId']==CID and ev['revision']==2 and ev['action']=='ecfc.draft.save','A7: new audit row is ecfc.draft.save revision 2 of the case')
  check(ev['requestId']==sb['requestId'],'A7: new audit row requestId equals the one save request')
  check(ev['beforeDigest']==d1['digest'] and ev['afterDigest']==d2['digest'],'A7: new audit row before/after digests are revision 1 -> revision 2')
  check(ev['prevHash']==e1['hash'],'A7: new audit row chains to the old row hash')
  receipt['observed']['auditNewEvent']={k:ev[k] for k in ('caseId','revision','utc','operator','role','action','requestId','beforeDigest','afterDigest','prevHash','hash')}
  ctx.close();browser.close()
 acc=api[api_mark:];receipt['acceptanceApi']=acc
 check(not [a for a in acc if a['method']=='POST' and not a['path'].endswith('/save')] and not [a for a in acc if a['method'] not in ('GET','POST')],'acceptance: only GET and the one save')
 check(evidence_rows()==ev0,'evidence rows unchanged')
 check(not receipt['pageerrors'] and not receipt['blockedExternal'],'no page errors, no external requests')
 receipt['non2xx']=[a for a in api if a['status']>=400];receipt['finalCounts']=counts()
 code=0 if not receipt['failed'] else 1
except Exception as e:
 receipt['exception']=repr(e);code=2
 try:
  if page:
   page.screenshot(path=str(OUT/'99-stop.png'),full_page=True);receipt['stopUrl']=page.url;receipt['stopVisibleText']=page.locator('body').inner_text()[:4000]
 except Exception as e2:receipt['failureCapture']=repr(e2)
finally:
 try:
  nl=globals().get('net',[]);(OUT/'network.json').write_text(json.dumps(nl,ensure_ascii=False,indent=1))
  receipt['networkLog']='network.json';receipt['networkLogEntries']=len(nl);receipt['defaultCaseRequests']=[e for e in nl if DEMO in e['path']]
 except Exception as e3:receipt['networkLogError']=repr(e3)
 try:
  if globals().get('pw'):pw.stop()
 except Exception as e4:receipt['playwrightStopError']=repr(e4)
 receipt['apiExit']=stop('api');receipt['webExit']=stop('web');log.close();receipt['exitCode']=code
 receipt['screenshots']={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(OUT.glob('*.png'))}
 (OUT/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=1,default=str))
 print(json.dumps({'passed':sum(receipt['checks'].values()),'total':len(receipt['checks']),'failed':receipt['failed'],'exception':receipt.get('exception'),'exit':code},ensure_ascii=False))
sys.exit(code)
