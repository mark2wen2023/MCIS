"""W11 candidate production-build supplement (Dot #106 7641418624).
Derived from the b637d733 harness (pure-synthetic selection re-evidence); only the web server changes:
Vite DEV server -> production build (npm run build -> web/dist) served by vite preview (127.0.0.1).
Linux + sandboxed system Chrome + real loopback FastAPI + production build served by vite preview. Product tree unchanged.
One fresh synthetic DB with ONLY fictional cases (see server.py). One fresh browser context (new session):
  enter '/' -> #/lobby ; before selection: case-detail requests must be 0 ;
  click '进入案件 →' of the second fictional case CASE-2026-SYNTH-LILY-MARY-B ; must enter normally and load only that case.
Listeners attached before first navigation. No routing/interception, no API doubles, no harness API calls, no DB access by the browser harness.
Also asserts the lobby lists no case labelled 非虚构案件 and every listed case is one of the two fictional fixture ids.
Exit 0 all checks true; 1 a check failed; 2 harness stopped."""
import datetime, hashlib, json, os, platform, re, shutil, socket, subprocess, sys, tempfile, time, urllib.request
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
CHOSEN = 'CASE-2026-SYNTH-LILY-MARY-B'
FICTIONAL_IDS = {DEFAULT_CASE, CHOSEN}
NONFICTIONAL_IDS = ('CASE-2025-HAILI5-WANA17', 'CJK-2024-1230-YangZe22-VegaDream')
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
     'directApiCalls': False, 'dbAccessByBrowserHarness': False, 'startUtc': now(), 'checks': {}, 'failed': []}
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
                   'case_detail_by_case': {cid: sum(1 for e in det if ('/cases/' + cid) in e['path']) for cid in sorted(FICTIONAL_IDS)},
                   'case_detail_nonfictional': sum(1 for e in det if any(n in e['path'] for n in NONFICTIONAL_IDS)),
                   'api_paths': [f"{e['method']} {e['path']} -> {e['status'] if e['status'] is not None else 'no-response'}{' (' + e['failure'] + ')' if e.get('failure') else ''}" for e in api]}
    return out

code = 2
tmp = Path(tempfile.mkdtemp(prefix='w11syn-')); D = tmp / 'db'; D.mkdir()
procs = []
try:
    sv = subprocess.run([PY, '-c', 'import sys,importlib.metadata as m;print(sys.version.split()[0]);print(m.version("fastapi"));print(m.version("uvicorn"))'], capture_output=True, text=True, timeout=30).stdout.split()
    R['environment'] = {'harnessPython': sys.version.split()[0], 'servicePython': PY, 'servicePythonVersion': sv[0] if sv else None,
                        'fastapi': sv[1] if len(sv) > 1 else None, 'uvicorn': sv[2] if len(sv) > 2 else None,
                        'playwrightPython': subprocess.run([sys.executable, '-c', 'import importlib.metadata as m;print(m.version("playwright"))'], capture_output=True, text=True).stdout.strip(),
                        'chrome': subprocess.run([CHROME, '--version'], capture_output=True, text=True).stdout.strip(),
                        'node': subprocess.run(['node', '-v'], capture_output=True, text=True).stdout.strip(),
                        'vite': json.loads((ROOT / 'web/node_modules/vite/package.json').read_text())['version'],
                        'platform': platform.platform(),
                        'sourceSha256': {f: sha((ROOT / f).read_bytes()) for f in ('web/src/main.tsx', 'web/src/Layout.tsx', 'service/mcis_service/seed/lily_mary.py', 'service/mcis_service/main.py')},
                        'gitStatusTracked': git('status', '--porcelain', '--untracked-files=no').splitlines()}
    check(R['head'] == 'ab9cf9ff46feea88fee5e441035320c5900355d2', f'product HEAD is ab9cf9f ({R["head"]})')
    check(not R['environment']['gitStatusTracked'], 'product tracked files unchanged')
    res = {'dataDir': str(D), 'dataDirFreshBeforeStart': not (D / 'mcis.db').exists()}
    R['db'] = res
    api, web = free(), free()
    manifest = tmp / 'fixture-manifest.json'
    env = {**os.environ, 'PYTHONPATH': str(ROOT / 'service'), 'W11ND_DATA': str(D), 'W11SYN_MANIFEST': str(manifest),
           'MCIS_API': f'http://127.0.0.1:{api}', 'MCIS_SEED_DEMO': '0'}
    a = subprocess.Popen([PY, '-B', '-m', 'uvicorn', 'server:app', '--host', '127.0.0.1', '--port', str(api), '--log-level', 'warning', '--app-dir', str(HERE)],
                         env=env, stdout=log, stderr=subprocess.STDOUT); procs.append(a)
    wait(f'http://127.0.0.1:{api}/api/v1/health', a)
    R['fixtureManifest'] = json.loads(manifest.read_text())
    shutil.copy(manifest, OUT / 'fixture-manifest.json')
    fm = R['fixtureManifest']
    check(fm['allFictional'] and {c['caseId'] for c in fm['casesInDbAfterFixture']} == FICTIONAL_IDS,
          f'fixture DB contains exactly the two fictional cases: {[c["caseId"] for c in fm["casesInDbAfterFixture"]]}')
    dist = ROOT / 'web/dist'
    R['productionBuild'] = {'distExists': (dist / 'index.html').exists(),
                            'distFiles': {str(f.relative_to(dist)): sha(f.read_bytes()) for f in sorted(dist.rglob('*')) if f.is_file()}}
    check(R['productionBuild']['distExists'], 'production build output web/dist/index.html exists')
    w = subprocess.Popen(['node', 'node_modules/vite/bin/vite.js', 'preview', '--host', '127.0.0.1', '--port', str(web), '--strictPort'],
                         cwd=ROOT / 'web', env=env, stdout=log, stderr=subprocess.STDOUT); procs.append(w)
    wait(f'http://127.0.0.1:{web}/', w)
    origin = f'http://127.0.0.1:{web}'
    res['ports'] = {'api': api, 'web': web, 'bind': '127.0.0.1'}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True, chromium_sandbox=True)
        R['browserVersion'] = browser.version
        try:
            ctx = browser.new_context(viewport={'width': 1440, 'height': 1000})
            net = []; phase = ['before-selection']; pageerrors = []; external = []
            pg = ctx.new_page(); pg.set_default_timeout(30000); reqmap = {}
            def on_req(r):
                if not (r.url.startswith(origin + '/') or r.url.startswith('blob:') or r.url.startswith('data:')): external.append(r.url[:200])
                e = {'t': now(), 'phase': phase[0], 'method': r.method, 'path': r.url[len(origin):] if r.url.startswith(origin) else r.url[:200],
                     'resourceType': r.resource_type, 'status': None}
                try: e['pageHash'] = pg.evaluate('location.hash')
                except Exception: e['pageHash'] = None
                net.append(e); reqmap[r] = e
            def on_resp(r):
                e = reqmap.get(r.request)
                if e is not None: e['status'] = r.status
            def on_fail(r):
                e = reqmap.get(r.request)
                if e is not None: e['failure'] = str(r.failure)
            pg.on('request', on_req); pg.on('response', on_resp); pg.on('requestfailed', on_fail)
            pg.on('pageerror', lambda e: pageerrors.append(str(e)))
            s = {'listenersAttachedBeforeFirstNavigation': True, 'storageBeforeNavigation': {'cookies': len(ctx.cookies())}}
            s['firstNavigation'] = '/'; s['firstNavigationUtc'] = now()
            pg.goto(origin + '/')
            pg.get_by_role('heading', name='案件大厅', exact=True).wait_for()
            pg.wait_for_function("()=>!document.body.innerText.includes('正在加载案件列表…')", timeout=30000)
            pg.wait_for_timeout(2500)
            s['urlAfterLobbyReady'] = pg.url[len(origin):]
            s['documentAndAssetsBeforeSelection'] = [f"{e['method']} {e['path']} -> {e['status']} [{e['resourceType']}]" for e in net if e['phase'] == 'before-selection' and not API.match(e['path'])]
            idx = pg.content()
            s['servedIndexHasHashedAssets'] = '/assets/index-CwmIL_Ij.js' in idx
            s['devClientLoaded'] = any('/@vite/' in e['path'] or e['path'].startswith('/src/') or '/node_modules/.vite/' in e['path'] or 'react-refresh' in e['path'] for e in net)
            s['servedBundleEqualsDist'] = None
            try:
                body = urllib.request.urlopen(origin + '/assets/index-CwmIL_Ij.js', timeout=10).read()
                s['servedBundleSha256'] = sha(body)
                s['servedBundleEqualsDist'] = sha(body) == R['productionBuild']['distFiles'].get('assets/index-CwmIL_Ij.js')
            except Exception as ex:
                s['servedBundleError'] = repr(ex)
            s['lobbyStatusText'] = [t.strip() for t in pg.locator('section.w8-lobby [role=status]').all_inner_texts()]
            s['headerChip'] = pg.locator('.case-chip').inner_text().replace('\n', ' | ')
            items = pg.locator('ul.w8-cases li'); listed = []
            for i in range(items.count()):
                li = items.nth(i)
                listed.append({'caseId': li.locator('.w8-id').inner_text().strip(), 'title': li.locator('h2').inner_text().strip(),
                               'kind': li.locator('.w8-kind').inner_text().strip()})
            s['listedCases'] = listed
            s['lobbyTextContainsNonFictionalLabel'] = '非虚构案件' in pg.locator('body').inner_text()
            s['localStorageKeysAfterLobby'] = pg.evaluate('Object.keys(localStorage)')
            s['sessionStorageKeysAfterLobby'] = pg.evaluate('Object.keys(sessionStorage)')
            pg.screenshot(path=str(OUT / 'synth-1-lobby-before-selection.png'), full_page=True)
            phase[0] = 'after-selection-click'
            s['chosenCaseId'] = CHOSEN; s['selectClickUtc'] = now()
            pg.locator('ul.w8-cases li').filter(has=pg.locator('.w8-id', has_text=re.compile('^' + re.escape(CHOSEN) + '$'))).locator('a[aria-label^="进入案件："]').first.click()
            pg.wait_for_function("()=>location.hash.startsWith('#/evidence')", timeout=30000)
            pg.wait_for_timeout(2500)
            s['urlAfterEnter'] = pg.url[len(origin):]
            s['headerChipAfterEnter'] = pg.locator('.case-chip').inner_text().replace('\n', ' | ')
            body_after = pg.locator('body').inner_text()
            s['enteredPageTextContainsNonFictionalLabel'] = '非虚构案件' in body_after
            s['enteredPageShowsFictionalBanner'] = '示例数据（虚构）' in body_after
            pg.screenshot(path=str(OUT / 'synth-2-entered.png'), full_page=True)
            ctx.close()
            s['summary'] = summarise(net, ['before-selection', 'after-selection-click'])
            s['pageerrors'] = pageerrors; s['externalRequests'] = external; s['requests'] = net
            R['scenario'] = s
        finally:
            browser.close()
    s = R['scenario']
    check(s['servedIndexHasHashedAssets'] and not s['devClientLoaded'] and s['servedBundleEqualsDist'] is True,
          f'page served from production build via vite preview (hashed assets {s["servedIndexHasHashedAssets"]}, dev client loaded {s["devClientLoaded"]}, served bundle == dist {s["servedBundleEqualsDist"]})')
    check(s['urlAfterLobbyReady'].endswith('#/lobby'), f'landed on #/lobby ({s["urlAfterLobbyReady"]})')
    check('尚未选择' in s['headerChip'], 'lobby header shows 尚未选择')
    check(len(s['listedCases']) == 2 and {c['caseId'] for c in s['listedCases']} == FICTIONAL_IDS, f'lobby lists exactly the two fictional cases: {[c["caseId"] for c in s["listedCases"]]}')
    check(all(c['kind'] == '虚构演示' for c in s['listedCases']), f'every listed case labelled 虚构演示: {[c["kind"] for c in s["listedCases"]]}')
    check(not s['lobbyTextContainsNonFictionalLabel'], 'lobby page text has no 非虚构案件 label')
    b = s['summary']['before-selection']
    check(b['case_detail'] == 0, f'case-detail requests before selection = 0 (observed {b["case_detail"]}, status {b["case_detail_status"]})')
    check(s['urlAfterEnter'].startswith('/#/evidence') and f'case={CHOSEN}' in s['urlAfterEnter'], f'URL after 进入案件 carries chosen fictional case {CHOSEN} ({s["urlAfterEnter"]})')
    check(CHOSEN in s['headerChipAfterEnter'] and '当前案件' in s['headerChipAfterEnter'], f'header shows chosen case {CHOSEN}')
    aft = s['summary']['after-selection-click']
    det = [x for x in aft['api_paths'] if DETAIL.match(x.split(' ')[1])]
    check(len(det) > 0 and all(('/cases/' + CHOSEN) in x for x in det), f'case-detail requests after click are all for chosen case {CHOSEN} ({len(det)} requests)')
    check(any(x.startswith(f'GET /api/v1/cases/{CHOSEN} ') and x.endswith('-> 200') or (f'/cases/{CHOSEN}' in x and x.endswith('-> 200')) for x in det), 'chosen case detail returned 200')
    check(not any(x.split(' -> ')[-1].startswith(('4', '5')) for x in aft['api_paths']), f'no 4xx/5xx API responses after click: {[x for x in aft["api_paths"] if x.split(" -> ")[-1].startswith(("4","5"))]}')
    check(s['enteredPageShowsFictionalBanner'] and not s['enteredPageTextContainsNonFictionalLabel'], 'entered page shows 示例数据（虚构） and no 非虚构案件 label')
    check(not s['pageerrors'], f'no page errors ({s["pageerrors"]})')
    check(not s['externalRequests'], 'no external requests')
    code = 0 if not R['failed'] else 1
except Exception as e:
    R['harnessError'] = repr(e); code = 2
finally:
    for pr in procs:
        try: pr.terminate()
        except Exception: pass
    for pr in procs:
        try: pr.wait(timeout=10)
        except Exception: pr.kill()
    log.close()
R['exitCode'] = code; R['endUtc'] = now()
(OUT / 'receipt.json').write_text(json.dumps(R, ensure_ascii=False, indent=1, default=str))
(OUT / 'exit.txt').write_text(str(code) + '\n')
brief = {'label': LABEL, 'head': R['head'], 'exit': code, 'failed': R['failed'], 'harnessError': R.get('harnessError'),
         'listed': R.get('scenario', {}).get('listedCases'), 'fixture': R.get('fixtureManifest'),
         'counts': {ph: {k: v for k, v in d.items() if k != 'api_paths'} for ph, d in R.get('scenario', {}).get('summary', {}).items()},
         'after': R.get('scenario', {}).get('summary', {}).get('after-selection-click', {}).get('api_paths'),
         'prod': {k: R.get('scenario', {}).get(k) for k in ('servedIndexHasHashedAssets', 'devClientLoaded', 'servedBundleEqualsDist', 'servedBundleSha256', 'documentAndAssetsBeforeSelection')},
         'before': R.get('scenario', {}).get('summary', {}).get('before-selection', {}).get('api_paths'),
         'url': R.get('scenario', {}).get('urlAfterEnter'), 'chip': R.get('scenario', {}).get('headerChipAfterEnter')}
print(json.dumps(brief, ensure_ascii=False, indent=1))
sys.exit(code)
