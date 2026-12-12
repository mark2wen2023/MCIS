"""W11 production-build normal case switch (Dot #106 7643789137).
Derived from the 5762e53c production-build harness (same fixture server.py, same vite preview serving web/dist).
Flow in one fresh browser context, production build, sandboxed system Chrome, real loopback FastAPI:
  '/' -> #/lobby ; enter synthetic A (CASE-2026-DEMO-LILY-MARY, fictional Lily/Mary) via '进入案件 →' ;
  return to lobby via the sidebar nav '案件大厅' ; enter synthetic B (CASE-2026-SYNTH-LILY-MARY-B) via '进入案件 →'.
Records per-request start/response/finish times, the page hash at start, and staged navigation (framenavigated).
No routing/interception/delay, no API doubles, no harness API calls, no DB access by the browser harness.
Exit 0 all checks true; 1 a check failed; 2 harness stopped."""
import datetime, hashlib, json, os, platform, re, shutil, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(os.environ['W11SW_ROOT']).resolve(); HERE = Path(__file__).parent
OUT = Path(os.environ['W11SW_OUT'])
if OUT.exists() and any(OUT.iterdir()): sys.exit('W11SW_OUT must be a new empty directory: ' + str(OUT))
OUT.mkdir(parents=True, exist_ok=True)
PY = os.environ.get('W11SW_SERVICE_PYTHON', '/workspace/mcis-w11-lobby-edit-cand/service/.venv/bin/python')
CHROME = os.environ.get('MCIS_BROWSER_BIN', '/opt/google/chrome/google-chrome')
LABEL = os.environ.get('W11SW_LABEL', ROOT.name)
CASE_A = 'CASE-2026-DEMO-LILY-MARY'
CASE_B = 'CASE-2026-SYNTH-LILY-MARY-B'
FICTIONAL_IDS = {CASE_A, CASE_B}
NONFICTIONAL_IDS = ('CASE-2025-HAILI5-WANA17', 'CJK-2024-1230-YangZe22-VegaDream')
DETAIL = re.compile(r'^/api/v\d+/cases/[^/?#]+')
LIST = re.compile(r'^/api/v\d+/cases/?$')
API = re.compile(r'^/api/')
PHASES = ['P0-initial-lobby', 'P1-in-A', 'P2-returned-lobby', 'P3-in-B']

def now(): return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'
def sha(b): return hashlib.sha256(b).hexdigest()
def free():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p
def git(*a): return subprocess.run(['git', '-C', str(ROOT), *a], capture_output=True, text=True, timeout=30).stdout.strip()
def case_of(path):
    m = re.match(r'^/api/v\d+/cases/([^/?#]+)', path)
    return m.group(1) if m else None

R = {'label': LABEL, 'root': str(ROOT), 'head': git('rev-parse', 'HEAD'), 'branch': git('rev-parse', '--abbrev-ref', 'HEAD'),
     'caseA': CASE_A, 'caseB': CASE_B,
     'sandbox': 'chromium_sandbox=True, no --no-sandbox', 'routing': 'none (no page.route/context.route, no delay)', 'apiDoubles': False,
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

code = 2
tmp = Path(tempfile.mkdtemp(prefix='w11sw-')); D = tmp / 'db'; D.mkdir()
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
            net = []; nav = []; actions = []; phase = [PHASES[0]]; pageerrors = []; external = []
            pg = ctx.new_page(); pg.set_default_timeout(30000); reqmap = {}
            def rel(u): return u[len(origin):] if u.startswith(origin) else u[:200]
            def on_nav(f):
                if f == pg.main_frame: nav.append({'t': now(), 'phase': phase[0], 'url': rel(f.url)})
            def on_req(r):
                if not (r.url.startswith(origin + '/') or r.url.startswith('blob:') or r.url.startswith('data:')): external.append(r.url[:200])
                e = {'n': len(net) + 1, 'startedUtc': now(), 'startedPhase': phase[0], 'method': r.method, 'path': rel(r.url),
                     'resourceType': r.resource_type, 'status': None, 'responseUtc': None, 'finishedUtc': None, 'finishedPhase': None, 'failure': None}
                net.append(e); reqmap[r] = e
            def on_resp(r):
                e = reqmap.get(r.request)
                if e is not None: e['status'] = r.status; e['responseUtc'] = now()
            def on_fin(r):
                e = reqmap.get(r)
                if e is not None: e['finishedUtc'] = now(); e['finishedPhase'] = phase[0]
            def on_fail(r):
                e = reqmap.get(r)
                if e is not None: e['failure'] = str(r.failure); e['finishedUtc'] = e['finishedUtc'] or now(); e['finishedPhase'] = e['finishedPhase'] or phase[0]
            pg.on('framenavigated', on_nav)
            pg.on('request', on_req); pg.on('response', on_resp); pg.on('requestfinished', on_fin); pg.on('requestfailed', on_fail)
            pg.on('pageerror', lambda e: pageerrors.append(str(e)))
            s = {'listenersAttachedBeforeFirstNavigation': True, 'storageBeforeNavigation': {'cookies': len(ctx.cookies())}, 'stages': {}}
            def snap(name, shot):
                st = {'utc': now(), 'url': rel(pg.url), 'hash': pg.evaluate('location.hash'),
                      'headerChip': pg.locator('.case-chip').inner_text().replace('\n', ' | '),
                      'sidebarBanner': pg.locator('.demo-banner').inner_text().replace('\n', ' | ')}
                body = pg.locator('body').inner_text()
                st['bodyContainsA'] = CASE_A in body
                st['bodyContainsB'] = CASE_B in body
                st['bodyContainsNonFictionalLabel'] = '非虚构案件' in body
                st['bodyShowsFictionalBanner'] = '示例数据（虚构）' in body
                st['bodyIdsMentioned'] = sorted(set(re.findall(r'CASE-[A-Z0-9-]+', body)))
                pg.screenshot(path=str(OUT / shot), full_page=True)
                s['stages'][name] = st
                return st
            def lobby_ready():
                pg.get_by_role('heading', name='案件大厅', exact=True).wait_for()
                pg.wait_for_function("()=>!document.body.innerText.includes('正在加载案件列表…')", timeout=30000)
                pg.wait_for_timeout(2500)
            def enter(cid):
                pg.locator('ul.w8-cases li').filter(has=pg.locator('.w8-id', has_text=re.compile('^' + re.escape(cid) + '$'))).locator('a[aria-label^="进入案件："]').first.click()
                pg.wait_for_function("()=>location.hash.startsWith('#/evidence')", timeout=30000)
                pg.wait_for_function("(cid)=>document.querySelector('.case-chip') && document.querySelector('.case-chip').innerText.includes(cid)", arg=cid, timeout=30000)
                pg.wait_for_timeout(2500)
            def listed():
                items = pg.locator('ul.w8-cases li'); out = []
                for i in range(items.count()):
                    li = items.nth(i)
                    out.append({'caseId': li.locator('.w8-id').inner_text().strip(), 'title': li.locator('h2').inner_text().strip(),
                                'kind': li.locator('.w8-kind').inner_text().strip()})
                return out
            # P0 initial lobby
            actions.append({'t': now(), 'action': "goto '/'", 'phase': phase[0]})
            pg.goto(origin + '/')
            lobby_ready()
            idx = pg.content()
            s['servedIndexHasHashedAssets'] = bool(re.search(r'/assets/index-[A-Za-z0-9_-]+\.js', idx))
            m = re.search(r'/assets/(index-[A-Za-z0-9_-]+\.js)', idx)
            s['servedBundleName'] = m.group(1) if m else None
            s['devClientLoaded'] = any('/@vite/' in e['path'] or e['path'].startswith('/src/') or '/node_modules/.vite/' in e['path'] or 'react-refresh' in e['path'] for e in net)
            s['servedBundleEqualsDist'] = None
            if m:
                body = urllib.request.urlopen(origin + m.group(0), timeout=10).read()
                s['servedBundleSha256'] = sha(body)
                s['servedBundleEqualsDist'] = sha(body) == R['productionBuild']['distFiles'].get('assets/' + m.group(1))
            snap('P0-initial-lobby', '1-initial-lobby.png')
            s['listedInitial'] = listed()
            # P1 enter A
            phase[0] = PHASES[1]
            actions.append({'t': now(), 'action': f"click '进入案件 →' of synthetic A {CASE_A}", 'phase': phase[0]})
            enter(CASE_A)
            snap('P1-in-A', '2-in-A.png')
            # P2 return to lobby via sidebar
            phase[0] = PHASES[2]
            lob = pg.locator('nav.nav a.nav-item').filter(has=pg.locator('.nav-item-name', has_text=re.compile('^案件大厅$')))
            s['sidebarLobbyLinkCount'] = lob.count()
            s['sidebarLobbyHref'] = lob.first.get_attribute('href')
            actions.append({'t': now(), 'action': f"click sidebar nav '案件大厅' (href {s['sidebarLobbyHref']})", 'phase': phase[0]})
            s['returnClickUtc'] = now()
            lob.first.click()
            pg.wait_for_function("()=>location.hash.startsWith('#/lobby')", timeout=30000)
            lobby_ready()
            s['lobbyReturnedCompleteUtc'] = now()
            snap('P2-returned-lobby', '3-returned-lobby.png')
            s['listedReturned'] = listed()
            # P3 enter B
            phase[0] = PHASES[3]
            actions.append({'t': now(), 'action': f"click '进入案件 →' of synthetic B {CASE_B}", 'phase': phase[0]})
            s['enterBClickUtc'] = now()
            enter(CASE_B)
            s['inBCompleteUtc'] = now()
            snap('P3-in-B', '4-in-B.png')
            pg.wait_for_timeout(1000)
            ctx.close()
            s['pageerrors'] = pageerrors; s['externalRequests'] = external; s['requests'] = net; s['navigations'] = nav; s['actions'] = actions
            R['scenario'] = s
        finally:
            browser.close()
    s = R['scenario']
    net = s['requests']
    # classify
    for e in net:
        pth = urlsplit(e['path']).path
        e['kind'] = 'case-detail' if DETAIL.match(pth) else ('case-list' if LIST.match(pth) else ('api-other' if API.match(pth) else e['resourceType']))
        e['case'] = case_of(pth)
    t_ret = s['returnClickUtc']; t_lob = s['lobbyReturnedCompleteUtc']; t_b = s['enterBClickUtc']
    def in_window_started(e, lo, hi):
        return e['startedUtc'] >= lo and (hi is None or e['startedUtc'] < hi)
    lobby_initiated = [e for e in net if in_window_started(e, t_ret, t_b)]
    pre_return_late = [e for e in net if e['startedUtc'] < t_ret and (e['finishedUtc'] is None or e['finishedUtc'] >= t_ret)]
    s['analysis'] = {
        'windows': {'returnClickUtc': t_ret, 'lobbyReturnedCompleteUtc': t_lob, 'enterBClickUtc': t_b, 'inBCompleteUtc': s['inBCompleteUtc']},
        'byStartedPhase': {ph: [{'n': e['n'], 'startedUtc': e['startedUtc'], 'method': e['method'], 'path': e['path'], 'kind': e['kind'],
                                  'status': e['status'], 'responseUtc': e['responseUtc'], 'finishedUtc': e['finishedUtc'], 'finishedPhase': e['finishedPhase'],
                                  'failure': e['failure']} for e in net if e['startedPhase'] == ph] for ph in PHASES},
        'lobbyInitiatedAfterReturnClickBeforeEnterB': [{'n': e['n'], 'startedUtc': e['startedUtc'], 'method': e['method'], 'path': e['path'], 'kind': e['kind'], 'status': e['status']} for e in lobby_initiated],
        'lobbyInitiatedCaseDetail': [{'n': e['n'], 'startedUtc': e['startedUtc'], 'path': e['path'], 'status': e['status']} for e in lobby_initiated if e['kind'] == 'case-detail'],
        'startedBeforeReturnButFinishedAfterOrUnfinished': [{'n': e['n'], 'startedUtc': e['startedUtc'], 'startedPhase': e['startedPhase'], 'path': e['path'], 'kind': e['kind'],
                                                             'status': e['status'], 'finishedUtc': e['finishedUtc'], 'finishedPhase': e['finishedPhase'], 'failure': e['failure']} for e in pre_return_late],
    }
    an = s['analysis']
    st = s['stages']
    check(s['servedIndexHasHashedAssets'] and not s['devClientLoaded'] and s['servedBundleEqualsDist'] is True,
          f'page served from production build via vite preview (hashed assets {s["servedIndexHasHashedAssets"]}, bundle {s["servedBundleName"]}, dev client loaded {s["devClientLoaded"]}, served bundle == dist {s["servedBundleEqualsDist"]})')
    check(st['P0-initial-lobby']['hash'].startswith('#/lobby') and '尚未选择' in st['P0-initial-lobby']['headerChip'], f'initial lobby neutral ({st["P0-initial-lobby"]["hash"]}, {st["P0-initial-lobby"]["headerChip"]})')
    check({c['caseId'] for c in s['listedInitial']} == FICTIONAL_IDS and all(c['kind'] == '虚构演示' for c in s['listedInitial']), f'initial lobby lists exactly the two fictional cases: {[c["caseId"] for c in s["listedInitial"]]}')
    check(st['P1-in-A']['hash'].startswith('#/evidence') and f'case={CASE_A}' in st['P1-in-A']['hash'] and CASE_A in st['P1-in-A']['headerChip'], f'entered A ({st["P1-in-A"]["hash"]}, {st["P1-in-A"]["headerChip"]})')
    pa = [e for e in net if e['startedPhase'] == 'P1-in-A' and e['kind'] == 'case-detail']
    check(len(pa) > 0 and all(e['case'] == CASE_A for e in pa), f'A-stage case-detail requests all for A ({len(pa)} requests, cases {sorted({e["case"] for e in pa})})')
    check(st['P2-returned-lobby']['hash'].startswith('#/lobby'), f'returned to lobby ({st["P2-returned-lobby"]["hash"]})')
    check('尚未选择' in st['P2-returned-lobby']['headerChip'] and '当前案件' not in st['P2-returned-lobby']['headerChip'], f'returned lobby header neutral ({st["P2-returned-lobby"]["headerChip"]})')
    check({c['caseId'] for c in s['listedReturned']} == FICTIONAL_IDS, f'returned lobby lists exactly the two fictional cases: {[c["caseId"] for c in s["listedReturned"]]}')
    check(len(an['lobbyInitiatedCaseDetail']) == 0, f'no new case-detail request initiated by returned lobby before entering B (observed {len(an["lobbyInitiatedCaseDetail"])}); lobby-window requests: {[(x["method"], x["path"], x["status"]) for x in an["lobbyInitiatedAfterReturnClickBeforeEnterB"]]}')
    check(st['P3-in-B']['hash'].startswith('#/evidence') and f'case={CASE_B}' in st['P3-in-B']['hash'], f'entered B URL ({st["P3-in-B"]["hash"]})')
    check(CASE_B in st['P3-in-B']['headerChip'] and '当前案件' in st['P3-in-B']['headerChip'], f'B header shows B ({st["P3-in-B"]["headerChip"]})')
    check(not st['P3-in-B']['bodyContainsA'] and CASE_A not in st['P3-in-B']['headerChip'] and CASE_A not in st['P3-in-B']['sidebarBanner'], f'no A residue on B page (bodyContainsA {st["P3-in-B"]["bodyContainsA"]}, ids {st["P3-in-B"]["bodyIdsMentioned"]})')
    check(st['P3-in-B']['bodyShowsFictionalBanner'] and not st['P3-in-B']['bodyContainsNonFictionalLabel'], 'B page shows 示例数据（虚构） and no 非虚构案件 label')
    pb = [e for e in net if e['startedPhase'] == 'P3-in-B' and e['kind'] == 'case-detail']
    check(len(pb) > 0 and all(e['case'] == CASE_B for e in pb), f'B-stage case-detail requests all for B ({len(pb)} requests, cases {sorted({e["case"] for e in pb})})')
    check(any(e['case'] == CASE_B and e['status'] == 200 for e in pb), 'B case detail returned 200')
    bad = [(e['method'], e['path'], e['status']) for e in net if API.match(urlsplit(e['path']).path) and e['status'] is not None and e['status'] >= 400]
    check(not bad, f'no 4xx/5xx API responses ({bad})')
    check(not any(n in e['path'] for e in net for n in NONFICTIONAL_IDS), 'no request for non-fictional cases')
    writes = [(e['method'], e['path']) for e in net if API.match(urlsplit(e['path']).path) and e['method'] not in ('GET', 'HEAD')]
    s['nonGetApiRequests'] = writes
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
print(json.dumps({'label': LABEL, 'head': R['head'], 'exit': code, 'failed': R['failed'], 'harnessError': R.get('harnessError'),
                  'checks': R['checks']}, ensure_ascii=False, indent=1))
sys.exit(code)
