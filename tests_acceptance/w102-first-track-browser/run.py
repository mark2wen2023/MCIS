"""W10.2 first track import, browser re-check (synthetic, UI only) on fixed product 94d5e38.
Real sandboxed Chrome -> existing Vite UI -> one real loopback FastAPI service on an EMPTY SQLite (seed_demo=False).
Every product action is a real UI action starting from the product home page. No page/context routing or interception,
no API doubles, no direct API calls or DB writes standing in for UI steps. The harness only reads the DOM, saves browser
downloads, records requests via listeners, and AFTER the services stop opens the SQLite file strictly read-only (mode=ro).
Exit: 0 all steps done and all checks true; 1 all steps done but a check failed; 2 stopped at a step (exception / no UI)."""
import datetime,hashlib,json,os,re,socket,sqlite3,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).parent
OUT=Path(os.environ['W102_OUT']);OUT.mkdir(parents=True,exist_ok=True)
PY=os.environ['W102_SERVICE_PYTHON'];CHROME=os.environ.get('MCIS_BROWSER_BIN','/opt/google/chrome/google-chrome')
CID='SYN-W102-UI-001';TITLE='Synthetic W10.2 first track UI recheck';VID='SYN-V1';VNAME='Synthetic Vessel A (fictional)'
SRC='Synthetic three-point track prepared for UI acceptance (fictional, not AIS)';TB='Synthetic UTC Z timestamps typed by tester; not receiver or GNSS time'
CSVNAME='synthetic-w102-3pt.csv'
CSV=('utc,latDeg,lonDeg,sogKn,sogStatus,cogDeg,cogStatus,hdgDeg,hdgStatus\r\n'
     '2026-01-01T08:29:00Z,31.2,121.5,0,reported,0,reported,90,reported\r\n'
     '2026-01-01T08:30:00Z,31.2005,121.5005,5.5,reported,45.2,reported,511,unavailable\r\n'
     '2026-01-01T08:31:00.250Z,31.201,121.501,6.1,reported,47.8,reported,48.5,reported\r\n').encode()
EXP=[('2026-01-01T08:29:00Z','0','0','90'),('2026-01-01T08:30:00Z','5.5','45.2',None),('2026-01-01T08:31:00.250Z','6.1','47.8','48.5')]
R={'chrome':CHROME,'sandbox':'chromium_sandbox=True, no --no-sandbox','routing':'none (no page.route/context.route)','apiDoubles':False,'steps':[],'checks':{},'failed':[],'observed':{},'pageerrors':[],'externalRequests':[],'stoppedAt':None}
def check(v,label):
 R['checks'][label]=bool(v)
 if not v:R['failed'].append(label)
def now():return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]+'Z'
def sha(b):return hashlib.sha256(b).hexdigest()
def free():
 s=socket.socket();s.bind(('127.0.0.1',0));p=s.getsockname()[1];s.close();return p
tmp=Path(tempfile.mkdtemp(prefix='w102-ui-'));R['tempRoot']=str(tmp)
log=open(OUT/'services.log','w');procs=[]
def wait(url,p):
 for _ in range(600):
  if p.poll() is not None:raise RuntimeError(f'owned process exited {p.returncode}')
  try:urllib.request.urlopen(url,timeout=1);return
  except Exception:time.sleep(.1)
 raise RuntimeError('owned server unavailable: '+url)
data=tmp/'svc'
def start():
 api,web=free(),free()
 env={**os.environ,'PYTHONPATH':str(ROOT/'service'),'W102_DATA':str(data),'W102_PORT':str(api),'DOTNET_CLI_HOME':str(tmp/'dotnet-home'),'MCIS_API':f'http://127.0.0.1:{api}'}
 a=subprocess.Popen([PY,'-B',str(HERE/'server.py')],env=env,stdout=log,stderr=subprocess.STDOUT);procs.append(a);wait(f'http://127.0.0.1:{api}/api/v1/health',a)
 w=subprocess.Popen(['node','node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',str(web),'--strictPort'],cwd=ROOT/'web',env=env,stdout=log,stderr=subprocess.STDOUT);procs.append(w);wait(f'http://127.0.0.1:{web}/',w)
 R['observed']['service']={'apiPort':api,'webPort':web,'dataDir':str(data)}
 return f'http://127.0.0.1:{web}'
net=[];phase=['setup'];code=2;page=None;pw=None
pre={'servicePython':PY,'viteEntry':str(ROOT/'web/node_modules/vite/bin/vite.js'),'chrome':CHROME}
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
  if e is not None:e['status']=r.status
 pg.on('request',on_req);pg.on('response',on_resp);pg.on('requestfailed',lambda r:reqmap.get(r,{}).update(failure=str(r.failure)))
 pg.on('pageerror',lambda e:R['pageerrors'].append(str(e)))
 return pg
def shot(name,pg=None):(pg or page).screenshot(path=str(OUT/name),full_page=True)
def nav(pg,label):pg.locator('nav.nav a',has_text=label).first.click()
def enter_case_from_home(pg,origin):
 pg.goto(origin+'/');pg.get_by_role('heading',name='案件大厅',exact=True).wait_for()
 item=pg.locator('ul.w8-cases li').filter(has_text=CID);item.first.wait_for()
 n=item.count();item.get_by_role('link',name='进入案件：'+TITLE,exact=True).click();pg.wait_for_url(re.compile(r'.*#/evidence\?case='+CID))
 return n
def goto_track(pg):
 nav(pg,'航迹设定');pg.wait_for_url(re.compile(r'.*#/track\?case='+CID));pg.get_by_role('heading',name='已保存航迹检查',exact=True).wait_for()
 pg.wait_for_function("()=>!document.body.innerText.includes('正在读取案件、船舶与航迹…')",timeout=30000);pg.wait_for_timeout(500)
S={}
try:
 missing=[k for k,v in R['preflight'].items() if not v['exists']]
 if missing:raise RuntimeError('preflight: required local runtime missing (no install performed): '+', '.join(missing))
 src=start()
 pw=sync_playwright().start()
 browser=pw.chromium.launch(executable_path=CHROME,headless=True,chromium_sandbox=True);R['browserVersion']=browser.version
 ctx=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True);page=make_page(ctx,src)
 (OUT/CSVNAME).write_bytes(CSV);S['csvSha']=sha(CSV);S['csvBytes']=len(CSV)
 def s1():
  page.goto(src+'/');page.get_by_role('heading',name='案件大厅',exact=True).wait_for()
  page.locator('select[title="X-MCIS-Role"]').select_option('LeadInvestigator');page.wait_for_timeout(500)
  page.get_by_text('暂无案件。',exact=False).wait_for()
  check('#/lobby' in page.url,'S1: home redirects to lobby');check(page.get_by_text('暂无案件。',exact=False).count()==1,'S1: DB starts empty (lobby shows no case)')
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
  txt=page.locator('.w82-success').inner_text();check(CID in txt and TITLE in txt,'S1: UI create receipt shows case id and title')
  shot('01-case-created.png')
  page.get_by_role('link',name='进入新案件 →',exact=True).click();page.wait_for_url(re.compile(r'.*#/evidence\?case='+CID))
  return {'receipt':txt}
 step('S1 home -> lobby -> create synthetic case via UI',s1)
 def s2():
  nav(page,'船舶参数');page.wait_for_url(re.compile(r'.*#/ships\?case='+CID));page.get_by_role('heading',name='船舶参数',exact=True).wait_for()
  page.get_by_text('本案尚无船舶参数',exact=False).wait_for();check(True,'S2: ships page shows no vessel before registration')
  page.get_by_role('button',name='＋ 新增船舶',exact=True).click()
  f=page.locator('section.w9-create')
  f.get_by_label('船舶编号（必填，案件内唯一）',exact=True).fill(VID)
  f.get_by_label('船名（必填）',exact=True).fill(VNAME)
  page.get_by_role('button',name='保存船舶',exact=True).click();page.get_by_role('heading',name='船舶已保存',exact=True).wait_for()
  t=f.inner_text();check(VID in t and VNAME in t,'S2: UI vessel receipt shows vessel id and name')
  shot('02-vessel-registered.png')
  return {'receipt':t[:1500]}
 step('S2 register synthetic vessel via ships UI',s2)
 def s3():
  goto_track(page)
  body=page.locator('body').inner_text();S['epochLine']=[l for l in body.splitlines() if '时间纪元' in l][:1]
  check('本船没有已保存航迹点' in body,'S3: track page shows vessel has no stored points before import')
  page.get_by_role('button',name='＋ 导入明确语义 UTC CSV / 查看导入原件',exact=True).click()
  p=page.locator('section.w102-panel')
  p.locator('label',has_text='目标船舶').locator('select').select_option(VID)
  p.locator('input[type=file]').set_input_files(str(OUT/CSVNAME))
  page.get_by_text('SHA-256：'+S['csvSha'],exact=False).first.wait_for()
  p.locator('label',has_text='资料来源说明（必填）').locator('textarea').fill(SRC);p.locator('label',has_text='UTC 时间依据说明（必填）').locator('textarea').fill(TB)
  page.get_by_role('button',name='服务端预览（不保存）',exact=True).click();page.get_by_role('heading',name='2 · 核对预览与来源声明',exact=True).wait_for()
  pv=p.locator('section.w102-preview').inner_text();S['previewText']=pv
  m=re.search(r'预览摘要：([0-9a-f]{64})',pv);S['previewDigest']=m.group(1) if m else None
  check('原文件 3 行' in pv and '本船已有 0 点' in pv and '问题 0 项' in pv,'S3: preview shows 3 rows, 0 existing points, 0 issues')
  check(('文件 SHA-256：'+S['csvSha']) in pv,'S3: preview file SHA-256 equals local CSV bytes')
  check(SRC in pv and TB in pv,'S3: preview echoes source and UTC basis declarations')
  rows=[r.locator('td').all_inner_texts() for r in p.locator('.w102-table tbody tr').all()];S['previewRows']=rows
  check(len(rows)==3,'S3: preview table lists 3 points')
  ok=len(rows)==3 and all(r[0]==e[0] and r[3]==e[1] and r[4]==e[2] and (r[5]=='不可用 / 未提供' if e[3] is None else r[5]==e[3]) for r,e in zip(rows,EXP))
  check(ok,'S3: preview rows: UTC as typed, SOG 0 kept as 0, row 2 HDG not available (not filled from COG 45.2)')
  check(p.get_by_role('button',name='确认保存本次航迹').is_disabled(),'S3: save disabled until explicit confirmation checkbox')
  shot('03-preview.png')
  commits=[e for e in net if e['method']=='POST' and 'track-imports:commit' in e['path']];check(len(commits)==0,'S3: no commit request sent during preview')
  # read-only check in a second tab of the same browser, from the home page, before confirming
  phase[0]='S3b';p2=make_page(ctx,src)
  n=enter_case_from_home(p2,src);p2.wait_for_timeout(1500)
  evb=p2.locator('body').inner_text();check('暂无证据' in evb,'S3: during preview, evidence center (second tab, from home) shows no evidence')
  shot('04-preview-second-tab-evidence.png',p2)
  goto_track(p2);tb=p2.locator('body').inner_text();check('本船没有已保存航迹点' in tb,'S3: during preview, track page (second tab) still shows no stored points')
  shot('05-preview-second-tab-track.png',p2);p2.close();phase[0]='S3 preview'
  check(page.locator('section.w102-preview').count()==1,'S3: first tab preview still present after read-only second-tab check')
  S['previewEndUtc']=now()
  return {'previewDigest':S['previewDigest'],'rows':rows,'lobbyItems':n}
 step('S3 track page -> upload 3-point UTC CSV -> server preview (no persist)',s3)
 def s4():
  p=page.locator('section.w102-panel')
  p.locator('label.w102-confirm input[type=checkbox]').check();S['commitClickUtc']=now()
  page.get_by_role('button',name='确认保存本次航迹',exact=True).click()
  page.get_by_role('heading',name='已核对保存回执',exact=True).wait_for(timeout=60000)
  rc=p.locator('section.w102-receipt').inner_text();S['receiptText']=rc
  ids=re.findall(r'原件：(\S+?)；说明：(\S+?)。',rc);S['sourceEvidenceId'],S['reportEvidenceId']=ids[0] if ids else (None,None)
  check(f'船舶 {VID} · 3 点' in rc,'S4: receipt shows target vessel and 3 points')
  check(('原件 SHA-256：'+S['csvSha']) in rc,'S4: receipt source SHA-256 equals local CSV bytes')
  check(S['previewDigest'] and ('摘要：'+S['previewDigest']) in rc,'S4: receipt digest equals preview digest')
  check('已存在的相同提交' not in rc,'S4: receipt is a first save (not replayed)')
  page.wait_for_timeout(1000)
  commits=[e for e in net if e['method']=='POST' and 'track-imports:commit' in e['path']];S['commitRequests']=commits
  check(len(commits)==1 and commits[0]['status']==200,'S4: exactly one commit request, HTTP 200')
  shot('06-commit-receipt.png')
  return {'receipt':rc,'commits':commits}
 step('S4 explicit confirm once',s4)
 def s5():
  page.close();globals()['page']=make_page(ctx,src)
  n=enter_case_from_home(page,src);check(n==1,'S5: lobby (from home) lists the case once')
  goto_track(page)
  rows=[r.locator('td').all_inner_texts() for r in page.locator('.w10-table-scroll tbody tr').all()];S['storedRows']=rows
  check(len(rows)==3,'S5: reopened track page lists 3 stored points')
  src_ok=len(rows)==3 and all(r[2]==e[0] and r[4]==f'{e[1]} / {e[2]}' and f'CSV:{S["sourceEvidenceId"]}:row:{i+1}' in r[5] for i,(r,e) in enumerate(zip(rows,EXP)))
  check(src_ok,'S5: stored points: same UTC, SOG/COG, and per-row source CSV:<source evidence>:row:n')
  check(len(rows)==3 and rows[0][4].startswith('0 / '),'S5: point 1 SOG stays 0 kn')
  det={}
  for i in (1,2,3):
   page.get_by_role('button',name=f'查看点 {i}',exact=True).click();page.wait_for_timeout(300)
   det[i]=page.locator('section.w10-detail').inner_text()
  S['pointDetails']=det
  check('0 kn / 0°' in det[1] and '90°' in det[1],'S5: point 1 detail SOG 0 kn, HDG 90')
  check('5.5 kn / 45.2°' in det[2] and re.search(r'船首向 HDG\s*未提供',det[2]) is not None and '45.2°' not in det[2].split('船首向 HDG')[1].split('转向率')[0],'S5: point 2 HDG stays unknown (未提供), not filled from COG 45.2')
  check('48.5°' in det[3],'S5: point 3 HDG 48.5')
  shot('07-reopened-track.png')
  page.reload();goto_track(page) if '#/track' not in page.url else None
  page.wait_for_function("()=>!document.body.innerText.includes('正在读取案件、船舶与航迹…')",timeout=30000);page.wait_for_timeout(500)
  rows2=[r.locator('td').all_inner_texts() for r in page.locator('.w10-table-scroll tbody tr').all()]
  check(rows2==rows,'S5: after browser reload the same 3 stored points are read back')
  p=page;p.get_by_role('button',name='＋ 导入明确语义 UTC CSV / 查看导入原件',exact=True).click()
  panel=p.locator('section.w102-panel');panel.locator('label',has_text='目标船舶').locator('select').select_option(VID)
  p.get_by_role('button',name='读取本船导入回执（只读）',exact=True).click();p.get_by_role('heading',name='已核对保存回执',exact=True).wait_for()
  rc=panel.locator('section.w102-receipt').inner_text();S['reopenReceipt']=rc
  check(S['previewDigest'] in rc and S['csvSha'] in rc and S['sourceEvidenceId'] in rc,'S5: reopened read-only receipt has same digest, source SHA and evidence id')
  with p.expect_download(timeout=60000) as dl:p.get_by_role('button',name='下载已保存 CSV 原件',exact=True).click()
  pth=OUT/'downloaded-saved-source.csv';dl.value.save_as(str(pth));b=pth.read_bytes();S['downloadSha']=sha(b)
  check(b==CSV,'S5: downloaded saved CSV is byte-identical to the uploaded CSV')
  shot('08-reopened-receipt.png')
  return {'rows':rows,'details':det,'receipt':rc,'download':{'name':dl.value.suggested_filename,'bytes':len(b),'sha256':S['downloadSha']}}
 step('S5 reopen from home and read back points, source, unknown HDG, original CSV',s5)
 def s6():
  nav(page,'证据中心');page.wait_for_url(re.compile(r'.*#/evidence\?case='+CID));page.wait_for_timeout(1500)
  row=page.locator('tr').filter(has_text=S['sourceEvidenceId']).filter(has_text=CSVNAME)
  t=row.first.inner_text() if row.count() else '';S['evidenceRow']=t
  allt=page.locator('body').inner_text()
  check(row.count()==1,'S6: evidence center lists the source CSV registration once')
  check((S['csvSha'][:6]+'…'+S['csvSha'][-4:]) in t,'S6: evidence row shows abbreviated SHA-256 matching local CSV bytes');check(S['csvSha'] in allt,'S6: full source SHA-256 equal to local CSV bytes appears in evidence center UI')
  shot('09-evidence-center.png')
  return {'row':t[:2000],'shaFullInPage':S['csvSha'] in allt}
 step('S6 evidence center shows original CSV registration digest',s6)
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
 # read-only post-run DB inspection (services stopped). Never writes.
 try:
  dbp=data/'mcis.db';con=sqlite3.connect(f'file:{dbp}?mode=ro',uri=True);cur=con.cursor()
  tabs=[r[0] for r in cur.execute("select name from sqlite_master where type='table'")]
  R['dbReadOnly']={'tables':{t:cur.execute(f'select count(*) from "{t}"').fetchone()[0] for t in tabs}}
  dump={}
  for t in tabs:
   if any(k in t.lower() for k in ('evidence','audit','track','receipt','custody')):
    cols=[c[1] for c in cur.execute(f'pragma table_info("{t}")')];dump[t]={'cols':cols,'rows':[list(map(lambda x:x if not isinstance(x,bytes) else '<bytes>',r)) for r in cur.execute(f'select * from "{t}"').fetchall()[:20]]}
  R['dbReadOnly']['dump']=dump
  ev=[json.loads(r[0]) for r in cur.execute("select doc from evidence_items")];au=[r for r in cur.execute("select action,utc from audit_events")]
  tp=[json.loads(r[0]) for r in cur.execute("select doc from track_points order by time_sec")]
  pc={}
  pc['DB-RO: exactly 2 evidence items (source CSV + import record), both created at commit']=len(ev)==2 and all(e.get('extractedUtc','')>=S.get('commitClickUtc','9')[:19]+'Z' for e in ev)
  pc['DB-RO: source evidence sha256 equals uploaded CSV bytes']=any(e.get('evidenceId')==S.get('sourceEvidenceId') and e.get('sha256')==S.get('csvSha') for e in ev)
  pc['DB-RO: exactly one track.import audit; no audit event between case/vessel creation and commit second']=sum(a[0]=='track.import' for a in au)==1 and all(a[0] in('case.create','vessel.create') or a[1]>=S.get('commitClickUtc','9')[:19]+'Z' for a in au)
  pc['DB-RO: 3 stored points; point1 sogKn 0.0; point2 hdgDeg null with cogDeg 45.2; source CSV:EV:row:n']=len(tp)==3 and tp[0]['sogKn']==0 and tp[1]['hdgDeg'] is None and tp[1]['cogDeg']==45.2 and all(p['source']==f"CSV:{S.get('sourceEvidenceId')}:row:{i+1}" for i,p in enumerate(tp))
  R['postRunReadOnlyChecks']=pc;con.close()
 except Exception as e:R['dbReadOnlyError']=repr(e)
 R['summary']={k:v for k,v in S.items() if k not in('previewText',)}
 if code==0 and not all(R.get('postRunReadOnlyChecks',{'missing':False}).values()):code=1
 R['exitCode']=code
 (OUT/'network.json').write_text(json.dumps(net,ensure_ascii=False,indent=1))
 R['screenshots']={f.name:sha(f.read_bytes()) for f in sorted(OUT.glob('*.png'))}
 (OUT/'receipt.json').write_text(json.dumps(R,ensure_ascii=False,indent=1,default=str))
 print(json.dumps({'steps':[(s['step'],s['result']) for s in R['steps']],'stoppedAt':R['stoppedAt'],'passed':sum(R['checks'].values()),'total':len(R['checks']),'failed':R['failed'],'postRunReadOnly':R.get('postRunReadOnlyChecks'),'exit':code},ensure_ascii=False))
sys.exit(code)
