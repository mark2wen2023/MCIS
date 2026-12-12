"""W11 lobby no-default-case acceptance (Dot #106 7640030121).
Linux + sandboxed system Chrome + real loopback FastAPI + existing Vite dev UI.
Two independent fresh synthetic DBs: demo (built-in seed) and nodemo (no seed, empty).
Per DB, three fresh browser contexts (no old session state):
  home     : first navigation to '/'            -> redirect to #/lobby
  lobby    : first navigation to '/#/lobby'     -> explicit lobby
  select   : first navigation to '/', then click an existing case's '进入案件 →' (only if a case is listed)
Listeners (Playwright request/response/requestfailed events) are attached before the first navigation.
No routing/interception, no API doubles, no direct API calls from the harness, no DB access.
Case-detail request = API path /api/v<N>/cases/<non-empty segment>...; /api/v<N>/cases (list) is not a detail request.
Exit 0 all checks true; 1 a check failed; 2 harness stopped."""
import datetime, hashlib, json, os, platform, re, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(os.environ['W11ND_ROOT']).resolve(); HERE = Path(__file__).parent
OUT = Path(os.environ['W11ND_OUT'])
if OUT.exists() and any(OUT.iterdir()): sys.exit('W11ND_OUT must be a new empty directory: ' + str(OUT))
OUT.mkdir(parents=True, exist_ok=True)
PY = os.environ.get('W11ND_SERVICE_PYTHON', '/workspace/mcis-w11-lobby-edit-cand/service/.venv/bin/python')
CHROME = os.environ.get('MCIS_BROWSER_BIN', '/opt/google/chrome/google-chrome')
LABEL = os.environ.get('W11ND_LABEL', ROOT.name)
DEFAULT_CASE = 'CASE-2026-DEMO-LILY-MARY'
DETAIL = re.compile(r'^/api/v\d+/cases/[^/?#]+')
LIST = re.compile(r'^/api/v\d+/cases/?$')
API = re.compile(r'^/api/')

def now(): return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'
def sha(b): return hashlib.sha256(b).hexdigest()
def free():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p
def git(*a): return subprocess.run(['git', '-C', str(ROOT), *a], capture_output=True, text=True, timeout=30).stdout.strip()

R = {'label': LABEL, 'root': str(ROOT), 'head': git('rev-parse', 'HEAD'), 'branch': git('rev-parse', '--abbrev-ref', 'HEAD'),
     'sandbox': 'chromium_sandbox=True, no --no-sandbox', 'routing': 'none (no page.route/context.route)', 'apiDoubles': False,
     'directApiCalls': False, 'dbAccess': False, 'startUtc': now(), 'dbs': {}, 'checks': {}, 'failed': []}
def check(v, label):
    R['checks'][label] = bool(v)
    if not v: R['failed'].append(label)

log = open(OUT / 'services.log', 'w')
def wait(url, p):
    for _ in range(600):
        if p.poll() is not None: raise RuntimeError(f'owned process exited {p.returncode}')
        try: urllib.request.urlopen(url, timeout=1); return
        except Exception: time.sleep(.1)
    raise RuntimeError('owned server unavailable: ' + url)

def summarise(net, phases):
    out = {}
    for ph in phases:
        ev = [e for e in net if e['phase'] == ph]
        api = [e for e in ev if API.match(e['path'])]
        det = [e for e in api if DETAIL.match(e['path'])]
        out[ph] = {'total_requests': len(ev), 'api_requests': len(api),
                   'case_list': sum(1 for e in api if LIST.match(urlsplit(e['path']).path)),
                   'case_detail': len(det),
                   'case_detail_status': [e['status'] if e['status'] is not None else 'no-response' for e in det],
                   'case_detail_default_case': sum(1 for e in det if DEFAULT_CASE in e['path']),
                   'api_paths': [f"{e['method']} {e['path']} -> {e['status'] if e['status'] is not None else 'no-response'}{' (' + e['failure'] + ')' if e.get('failure') else ''}" for e in api]}
    return out

def run_db(p, kind, seed):
    tmp = Path(tempfile.mkdtemp(prefix=f'w11nd-{kind}-')); D = tmp / 'db'; D.mkdir()
    procs = []
    res = {'seedDemo': seed, 'dataDir': str(D), 'dataDirFreshBeforeStart': not (D / 'mcis.db').exists(), 'scenarios': {}}
    try:
        api, web = free(), free()
        env = {**os.environ, 'PYTHONPATH': str(ROOT / 'service'), 'W11ND_DATA': str(D), 'W11ND_SEED_DEMO': '1' if seed else '0',
               'MCIS_API': f'http://127.0.0.1:{api}', 'MCIS_SEED_DEMO': '1' if seed else '0'}
        a = subprocess.Popen([PY, '-B', '-m', 'uvicorn', 'server:app', '--host', '127.0.0.1', '--port', str(api), '--log-level', 'warning', '--app-dir', str(HERE)],
                             env=env, stdout=log, stderr=subprocess.STDOUT); procs.append(a)
        wait(f'http://127.0.0.1:{api}/api/v1/health', a)
        w = subprocess.Popen(['node', 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', str(web), '--strictPort'],
                             cwd=ROOT / 'web', env=env, stdout=log, stderr=subprocess.STDOUT); procs.append(w)
        wait(f'http://127.0.0.1:{web}/', w)
        origin = f'http://127.0.0.1:{web}'
        res['ports'] = {'api': api, 'web': web, 'bind': '127.0.0.1'}
        browser = p.chromium.launch(executable_path=CHROME, headless=True, chromium_sandbox=True)
        R['browserVersion'] = browser.version
        try:
            for scen in ('home', 'lobby', 'select'):
                ctx = browser.new_context(viewport={'width': 1440, 'height': 1000})
                net = []; phase = ['pre']; pageerrors = []; external = []
                pg = ctx.new_page(); pg.set_default_timeout(30000); reqmap = {}
                def on_req(r, net=net, phase=phase, external=external):
                    if not (r.url.startswith(origin + '/') or r.url.startswith('blob:') or r.url.startswith('data:')): external.append(r.url[:200])
                    e = {'t': now(), 'phase': phase[0], 'method': r.method, 'path': r.url[len(origin):] if r.url.startswith(origin) else r.url[:200],
                         'resourceType': r.resource_type, 'status': None}
                    try: e['pageHash'] = pg.evaluate('location.hash')
                    except Exception: e['pageHash'] = None
                    net.append(e); reqmap[r] = e
                def on_resp(r, reqmap=reqmap):
                    e = reqmap.get(r.request)
                    if e is not None: e['status'] = r.status
                def on_fail(r, reqmap=reqmap):
                    e = reqmap.get(r.request)
                    if e is not None: e['failure'] = str(r.failure)
                pg.on('request', on_req); pg.on('response', on_resp); pg.on('requestfailed', on_fail)
                pg.on('pageerror', lambda e, pe=pageerrors: pe.append(str(e)))
                storage_before = {'cookies': len(ctx.cookies())}
                s = {'listenersAttachedBeforeFirstNavigation': True, 'storageBeforeNavigation': storage_before}
                target = origin + '/' if scen in ('home', 'select') else origin + '/#/lobby'
                phase[0] = 'nav-' + scen if scen != 'select' else 'nav-home'
                s['firstNavigation'] = target[len(origin):]
                s['firstNavigationUtc'] = now()
                pg.goto(target)
                pg.get_by_role('heading', name='案件大厅', exact=True).wait_for()
                pg.wait_for_function("()=>!document.body.innerText.includes('正在加载案件列表…')", timeout=30000)
                pg.wait_for_timeout(2500)  # settle: late requests would still be counted
                s['urlAfterLobbyReady'] = pg.url[len(origin):]
                s['lobbyStatusText'] = [t.strip() for t in pg.locator('section.w8-lobby [role=status]').all_inner_texts()]
                s['headerChip'] = pg.locator('.case-chip').inner_text().replace('\n', ' | ')
                items = pg.locator('ul.w8-cases li')
                listed = []
                for i in range(items.count()):
                    li = items.nth(i)
                    listed.append({'caseId': li.locator('.w8-id').inner_text().strip(), 'title': li.locator('h2').inner_text().strip(),
                                   'kind': li.locator('.w8-kind').inner_text().strip()})
                s['listedCases'] = listed
                s['localStorageKeysAfterLobby'] = pg.evaluate('Object.keys(localStorage)')
                s['sessionStorageKeysAfterLobby'] = pg.evaluate('Object.keys(sessionStorage)')
                pg.screenshot(path=str(OUT / f'{kind}-{scen}-1-lobby.png'), full_page=True)
                phases = [phase[0]]
                if scen == 'lobby':
                    # stay on explicit lobby; nothing else
                    pass
                if scen == 'select':
                    if listed:
                        # prefer a listed case other than the default demo case, so "loaded case == chosen case" is distinguishable
                        chosen = next((c['caseId'] for c in listed if c['caseId'] != DEFAULT_CASE), listed[0]['caseId'])
                        phase[0] = 'select-enter-case'; phases.append(phase[0])
                        s['chosenCaseId'] = chosen; s['selectClickUtc'] = now()
                        pg.locator('ul.w8-cases li').filter(has=pg.locator('.w8-id', has_text=re.compile('^' + re.escape(chosen) + '$'))).locator('a[aria-label^="进入案件："]').first.click()
                        pg.wait_for_function("()=>location.hash.startsWith('#/evidence')", timeout=30000)
                        pg.wait_for_timeout(2500)
                        s['urlAfterEnter'] = pg.url[len(origin):]
                        s['headerChipAfterEnter'] = pg.locator('.case-chip').inner_text().replace('\n', ' | ')
                        pg.screenshot(path=str(OUT / f'{kind}-{scen}-2-entered.png'), full_page=True)
                    else:
                        s['selection'] = 'no case listed in lobby; nothing selected; no data inserted'
                ctx.close()
                s['summary'] = summarise(net, phases)
                s['pageerrors'] = pageerrors; s['externalRequests'] = external
                s['requests'] = net
                res['scenarios'][scen] = s
        finally:
            browser.close()
    finally:
        for pr in procs:
            try: pr.terminate()
            except Exception: pass
        for pr in procs:
            try: pr.wait(timeout=10)
            except Exception: pr.kill()
    R['dbs'][kind] = res

code = 2
try:
    sv = subprocess.run([PY, '-c', 'import sys,importlib.metadata as m;print(sys.version.split()[0]);print(m.version("fastapi"));print(m.version("uvicorn"))'], capture_output=True, text=True, timeout=30).stdout.split()
    R['environment'] = {'harnessPython': sys.version.split()[0], 'servicePython': PY, 'servicePythonVersion': sv[0] if sv else None,
                        'fastapi': sv[1] if len(sv) > 1 else None, 'uvicorn': sv[2] if len(sv) > 2 else None,
                        'playwrightPython': subprocess.run([sys.executable, '-c', 'import importlib.metadata as m;print(m.version("playwright"))'], capture_output=True, text=True).stdout.strip(),
                        'chrome': subprocess.run([CHROME, '--version'], capture_output=True, text=True).stdout.strip(),
                        'node': subprocess.run(['node', '-v'], capture_output=True, text=True).stdout.strip(),
                        'vite': json.loads((ROOT / 'web/node_modules/vite/package.json').read_text())['version'],
                        'platform': platform.platform(),
                        'webSrcSha256': {f: sha((ROOT / 'web/src' / f).read_bytes()) for f in ('main.tsx', 'Layout.tsx')},
                        'gitStatus': git('status', '--porcelain', '--untracked-files=all').splitlines()}
    with sync_playwright() as p:
        run_db(p, 'demo', True)
        run_db(p, 'nodemo', False)
    for kind, res in R['dbs'].items():
        for scen, s in res['scenarios'].items():
            navph = [k for k in s['summary'] if k.startswith('nav-')][0]
            n = s['summary'][navph]
            check(s['urlAfterLobbyReady'].endswith('#/lobby'), f'{kind}/{scen}: landed on #/lobby ({s["urlAfterLobbyReady"]})')
            check('尚未选择' in s['headerChip'], f'{kind}/{scen}: lobby header shows 尚未选择')
            check(n['case_detail'] == 0, f'{kind}/{scen}: case-detail requests before selection = 0 (observed {n["case_detail"]}, status {n["case_detail_status"]})')
            check(not s['pageerrors'], f'{kind}/{scen}: no page errors')
            check(not s['externalRequests'], f'{kind}/{scen}: no external requests')
            if scen == 'select':
                if s.get('chosenCaseId'):
                    c = s['chosenCaseId']; sel = s['summary']['select-enter-case']
                    check(f'case={c}' in s['urlAfterEnter'], f'{kind}/select: URL after 进入案件 carries chosen case {c} ({s["urlAfterEnter"]})')
                    check(c in s['headerChipAfterEnter'] and '当前案件' in s['headerChipAfterEnter'], f'{kind}/select: header shows chosen case {c}')
                    det = [x for x in sel['api_paths'] if DETAIL.match(x.split(' ')[1])]
                    check(len(det) > 0 and all(('/cases/' + c) in x for x in det), f'{kind}/select: case-detail requests after click are for chosen case {c}: {det}')
                    check(any(x.endswith('-> 200') for x in det), f'{kind}/select: chosen case detail returned 200')
                else:
                    s['selectionCheck'] = 'not applicable: empty lobby, no case to select (recorded as-is)'
    code = 0 if not R['failed'] else 1
except Exception as e:
    R['harnessError'] = repr(e); code = 2
finally:
    log.close()
R['exitCode'] = code; R['endUtc'] = now()
(OUT / 'receipt.json').write_text(json.dumps(R, ensure_ascii=False, indent=1, default=str))
(OUT / 'exit.txt').write_text(str(code) + '\n')
brief = {'label': LABEL, 'head': R['head'], 'exit': code, 'failed': R['failed'], 'harnessError': R.get('harnessError'),
         'counts': {k: {sc: {ph: {kk: vv for kk, vv in v.items() if kk != 'api_paths'} for ph, v in s['summary'].items()} for sc, s in res['scenarios'].items()} for k, res in R['dbs'].items()}}
print(json.dumps(brief, ensure_ascii=False, indent=1))
sys.exit(code)
