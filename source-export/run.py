"""W11 shell <-> ECFC case context: real sandboxed Chrome -> existing Vite -> real loopback FastAPI -> temporary SQLite.
Sidebar navigation evidence(A) -> ECFC -> evidence, case B, back to A, and a first direct ECFC link in a fresh context.
Read-only: no preview/save clicks, no .NET, no API doubles. W11_WEB_ROOT selects which front end Vite serves (baseline vs candidate)."""
import hashlib,json,os,re,socket,sqlite3,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).parent
WEB=Path(os.environ.get('W11_WEB_ROOT',str(ROOT/'web')))
OUT=Path(os.environ.get('W11_CTX_OUT','/tmp/w11-ctx-out'));OUT.mkdir(parents=True,exist_ok=True)
PY=os.environ['W11_SERVICE_PYTHON'];CHROME=os.environ.get('MCIS_BROWSER_BIN','/opt/google/chrome/google-chrome')
DEMO='CASE-2026-DEMO-LILY-MARY';A,B='W11-CTX-A','W11-CTX-B'
receipt={'webRoot':str(WEB),'chrome':CHROME,'sandbox':'chromium_sandbox=True, no --no-sandbox','apiDoubles':False,'steps':[],'checks':{},'failed':[],'pageerrors':[],'blockedExternal':[]}
def check(v,label):
 receipt['checks'][label]=bool(v)
 if not v:receipt['failed'].append(label)
data=Path(tempfile.mkdtemp(prefix='w11-ctx-'))
def snapshot():
 with sqlite3.connect(data/'mcis.db') as s:
  return {t:s.execute(f'select count(*) from "{t}"').fetchone()[0] for (t,) in s.execute("select name from sqlite_master where type='table' order by name")}
log=open(OUT/'services.log','w');procs={}
def free():
 s=socket.socket();s.bind(('127.0.0.1',0));p=s.getsockname()[1];s.close();return p
def wait(port,path,p):
 for _ in range(600):
  if p.poll() is not None:raise RuntimeError('owned process exited')
  try:urllib.request.urlopen(f'http://127.0.0.1:{port}{path}',timeout=1);return
  except Exception:time.sleep(.1)
 raise RuntimeError('owned server unavailable')
code=1
try:
 l=socket.socket();l.bind(('127.0.0.1',0));l.listen(128);apiport=l.getsockname()[1];webport=free()
 procs['api']=subprocess.Popen([PY,'-B',str(HERE/'server.py')],env={**os.environ,'PYTHONPATH':str(ROOT/'service'),'W11_CTX_DATA':str(data),'W11_CTX_FD':str(l.fileno())},pass_fds=(l.fileno(),),stdout=log,stderr=subprocess.STDOUT);l.close()
 wait(apiport,'/api/v1/health',procs['api'])
 procs['web']=subprocess.Popen(['node','node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',str(webport),'--strictPort'],cwd=WEB,env={**os.environ,'MCIS_API':f'http://127.0.0.1:{apiport}'},stdout=log,stderr=subprocess.STDOUT)
 wait(webport,'/',procs['web'])
 origin=f'http://127.0.0.1:{webport}'
 before=snapshot();receipt['tablesBefore']=before
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=CHROME,headless=True,chromium_sandbox=True);receipt['browserVersion']=browser.version
  api=[]
  def context():
   c=browser.new_context(viewport={'width':1280,'height':900})
   c.add_init_script("localStorage.setItem('mcis.role','LeadInvestigator');localStorage.setItem('mcis.operator','Synthetic W11 Context')")
   def guard(r):
    if r.request.url.startswith(origin+'/'):r.continue_()
    else:receipt['blockedExternal'].append(r.request.url);r.abort()
   c.route('**/*',guard)
   pg=c.new_page();pg.set_default_timeout(20000)
   pg.on('pageerror',lambda e:receipt['pageerrors'].append(str(e)))
   pg.on('response',lambda r:api.append({'method':r.request.method,'path':r.url.split(origin)[-1],'status':r.status}) if '/api/' in r.url else None)
   return c,pg
  def settle(pg):
   pg.wait_for_function("()=>{const f=document.querySelector('.sidebar-foot span:last-child');return f&&!f.textContent.includes('…')}",timeout=20000)
   pg.wait_for_load_state('networkidle');pg.wait_for_timeout(300)
  def step(pg,name,expect,shot):
   start=len(api);settle(pg)
   hashcase=re.search(r'[?&]case=([^&]+)',pg.url);hashcase=urllib.request.unquote(hashcase.group(1)) if hashcase else None
   chip=pg.locator('.case-chip b').inner_text();foot=pg.locator('.sidebar-foot span:last-child').inner_text();banner=pg.locator('.demo-banner').inner_text()
   new=api[step.mark:];step.mark=len(api)
   cases=sorted({m.group(1) for a in new for m in [re.match(r'/api/v1/cases/([^/?:]+)',a['path'])] if m})
   rec={'step':name,'url':pg.url.split(origin)[-1],'urlCase':hashcase,'headerCase':chip,'footer':foot,'banner':banner,'caseScopedIds':cases,'requests':new}
   receipt['steps'].append(rec);pg.screenshot(path=str(OUT/shot),full_page=False)
   other=B if expect==A else A
   check(hashcase==expect,f'{name}: URL case is {expect}')
   check(chip==expect,f'{name}: header case is {expect}')
   check(cases==[expect],f'{name}: case-scoped API requests only name {expect}')
   check(DEMO not in json.dumps(new) and DEMO not in chip,f'{name}: no demo-case request or header')
   check('ONLINE' in foot and 'OFFLINE' not in foot,f'{name}: footer ONLINE, not OFFLINE')
   check(other not in pg.locator('body').inner_text(),f'{name}: no {other} text on page')
  step.mark=0
  def nav(pg,label):pg.locator('nav.nav a',has_text=label).first.click()
  ctx,page=context()
  page.goto(origin+'/#/evidence?case='+A);step(page,'A evidence (deep link)',A,'01-A-evidence.png')
  nav(page,'ECFC 因果链');step(page,'A sidebar -> ECFC',A,'02-A-ecfc.png')
  check(page.get_by_label('调查范围 / 假设说明',exact=True).count()==1,'A ECFC editor rendered')
  nav(page,'证据中心');step(page,'A sidebar -> evidence',A,'03-A-evidence-back.png')
  page.goto(origin+'/#/evidence?case='+B);step(page,'switch to B evidence (URL)',B,'04-B-evidence.png')
  nav(page,'ECFC 因果链');step(page,'B sidebar -> ECFC',B,'05-B-ecfc.png')
  nav(page,'证据中心');step(page,'B sidebar -> evidence',B,'06-B-evidence-back.png')
  page.goto(origin+'/#/evidence?case='+A);step(page,'back to A evidence (URL)',A,'07-A-evidence-again.png')
  nav(page,'ECFC 因果链');step(page,'A again sidebar -> ECFC',A,'08-A-ecfc-again.png')
  ctx.close()
  ctx,page=context()
  page.goto(origin+'/#/ecfc?case='+B);step(page,'fresh context first direct ECFC link B',B,'09-B-ecfc-direct.png')
  ctx.close();browser.close()
 after=snapshot();receipt['tablesAfter']=after
 check(before==after,'no table row count changed (read-only)')
 check(not [a for a in api if a['method']!='GET'],'only GET requests')
 check(not receipt['pageerrors'] and not receipt['blockedExternal'],'no page errors, no external requests')
 receipt['non2xx']=[a for a in api if a['status']>=400]
 code=0 if not receipt['failed'] else 1
except Exception as e:
 receipt['exception']=repr(e);code=2
finally:
 for n in ('api','web'):
  p=procs.get(n)
  if p and p.poll() is None:
   p.terminate()
   try:p.wait(10)
   except subprocess.TimeoutExpired:p.kill();p.wait()
 log.close();receipt['exitCode']=code
 receipt['screenshots']={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(OUT.glob('*.png'))}
 (OUT/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=1))
 print(json.dumps({'passed':sum(receipt['checks'].values()),'total':len(receipt['checks']),'failed':receipt['failed'],'exception':receipt.get('exception'),'exit':code},ensure_ascii=False))
sys.exit(code)
