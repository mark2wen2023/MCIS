"""Import-hint check (Dot #106 7641880811). Linux + sandboxed system Chrome + real loopback FastAPI + Vite dev server (127.0.0.1).
Fixture: seed_demo=False, only lily_mary (fictional). A third fictional vessel with no track points is registered through the real UI (船舶参数页 -> 新增船舶).
Then open 航迹设定 (#/track) and compare the import entry (W10.2 panel) with the empty-vessel status text in TrackView.
No import executed, no upload, no interception, no API doubles, no harness API calls, no DB access by the browser harness."""
import datetime, hashlib, json, os, platform, re, shutil, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(os.environ['IH_ROOT']).resolve(); HERE = Path(__file__).parent
OUT = Path(os.environ['IH_OUT'])
if OUT.exists() and any(OUT.iterdir()): sys.exit('IH_OUT must be a new empty directory: ' + str(OUT))
OUT.mkdir(parents=True, exist_ok=True)
PY = '/workspace/mcis-w11-lobby-edit-cand/service/.venv/bin/python'
CHROME = '/opt/google/chrome/google-chrome'
LABEL = os.environ.get('IH_LABEL', 'run')
CASE = 'CASE-2026-DEMO-LILY-MARY'
NEW_VESSEL = ('vessel_synth_c', '合成船 C（虚构，无航迹）')
OLD_HINT = '本页未开放导入'
NEW_HINT = '此处只读检查不提供导入，明确语义 UTC CSV 的首次输入请使用本页上方的独立输入面板（仅对调查组开放）。'
EXPECT = os.environ.get('IH_EXPECT', 'base')  # base: old misleading hint expected; candidate: scoped hint expected
IMPORT_BTN = '＋ 导入明确语义 UTC CSV / 查看导入原件'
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

code = 2
tmp = Path(tempfile.mkdtemp(prefix='ih-')); D = tmp / 'db'; D.mkdir()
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
                        'sourceSha256': {f: sha((ROOT / f).read_bytes()) for f in ('web/src/tracks/TrackView.tsx', 'web/src/trackInput/TrackInputPanel.tsx', 'web/src/pages/TrackPage.tsx', 'service/mcis_service/seed/lily_mary.py')},
                        'gitStatusTracked': git('status', '--porcelain', '--untracked-files=no').splitlines()}
    api, web = free(), free()
    manifest = tmp / 'fixture-manifest.json'
    env = {**os.environ, 'PYTHONPATH': str(ROOT / 'service'), 'IH_DATA': str(D), 'IH_MANIFEST': str(manifest),
           'MCIS_API': f'http://127.0.0.1:{api}', 'MCIS_SEED_DEMO': '0'}
    a = subprocess.Popen([PY, '-B', '-m', 'uvicorn', 'server:app', '--host', '127.0.0.1', '--port', str(api), '--log-level', 'warning', '--app-dir', str(HERE)],
                         env=env, stdout=log, stderr=subprocess.STDOUT); procs.append(a)
    wait(f'http://127.0.0.1:{api}/api/v1/health', a)
    R['fixtureManifest'] = json.loads(manifest.read_text())
    shutil.copy(manifest, OUT / 'fixture-manifest.json')
    fm = R['fixtureManifest']
    check(fm['seedDemo'] is False and fm['allFictional'] and [c['caseId'] for c in fm['casesInDbAfterFixture']] == [CASE],
          f'fixture DB (seed_demo=False) contains exactly the fictional case {CASE}: {[c["caseId"] for c in fm["casesInDbAfterFixture"]]}')
    w = subprocess.Popen(['node', 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', str(web), '--strictPort'],
                         cwd=ROOT / 'web', env=env, stdout=log, stderr=subprocess.STDOUT); procs.append(w)
    wait(f'http://127.0.0.1:{web}/', w)
    origin = f'http://127.0.0.1:{web}'
    R['ports'] = {'api': api, 'web': web, 'bind': '127.0.0.1', 'webServer': 'vite dev'}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True, chromium_sandbox=True)
        R['browserVersion'] = browser.version
        try:
            ctx = browser.new_context(viewport={'width': 1440, 'height': 1000})
            net = []; phase = ['lobby']; pageerrors = []; external = []
            pg = ctx.new_page(); pg.set_default_timeout(30000); reqmap = {}
            def on_req(r):
                if not (r.url.startswith(origin + '/') or r.url.startswith('blob:') or r.url.startswith('data:')): external.append(r.url[:200])
                e = {'t': now(), 'phase': phase[0], 'method': r.method, 'path': r.url[len(origin):] if r.url.startswith(origin) else r.url[:200],
                     'resourceType': r.resource_type, 'status': None}
                net.append(e); reqmap[r] = e
            def on_resp(r):
                e = reqmap.get(r.request)
                if e is not None: e['status'] = r.status
            pg.on('request', on_req); pg.on('response', on_resp)
            pg.on('pageerror', lambda e: pageerrors.append(str(e)))
            s = {'storageBeforeNavigation': {'cookies': len(ctx.cookies())}}
            pg.goto(origin + '/')
            pg.get_by_role('heading', name='案件大厅', exact=True).wait_for()
            pg.wait_for_function("()=>!document.body.innerText.includes('正在加载案件列表…')", timeout=30000)
            pg.wait_for_timeout(1500)
            items = pg.locator('ul.w8-cases li'); listed = []
            for i in range(items.count()):
                li = items.nth(i)
                listed.append({'caseId': li.locator('.w8-id').inner_text().strip(), 'title': li.locator('h2').inner_text().strip(),
                               'kind': li.locator('.w8-kind').inner_text().strip()})
            s['listedCases'] = listed
            s['lobbyTextContainsNonFictionalLabel'] = '非虚构案件' in pg.locator('body').inner_text()
            s['roleSelect'] = pg.locator('select').filter(has=pg.locator('option[value="Investigator"]')).first.input_value() if pg.locator('option[value="Investigator"]').count() else None
            pg.screenshot(path=str(OUT / 'synth-1-lobby.png'), full_page=True)
            pg.locator('ul.w8-cases li').filter(has=pg.locator('.w8-id', has_text=re.compile('^' + re.escape(CASE) + '$'))).locator('a[aria-label^="进入案件："]').first.click()
            pg.wait_for_function("()=>location.hash.startsWith('#/evidence')", timeout=30000)
            pg.wait_for_timeout(1500)
            s['headerChipAfterEnter'] = pg.locator('.case-chip').inner_text().replace('\n', ' | ')

            # register a third fictional vessel with no track points via the real UI
            phase[0] = 'ships-add-vessel'
            pg.get_by_role('link', name=re.compile('航迹设定|船舶参数')).first  # ensure nav exists
            pg.locator('a.nav-item', has=pg.locator('.nav-item-name', has_text=re.compile('^船舶参数$'))).first.click()
            pg.wait_for_function("()=>location.hash.startsWith('#/ships')", timeout=30000)
            pg.get_by_role('button', name='＋ 新增船舶').click()
            pg.get_by_label(re.compile('^船舶编号')).fill(NEW_VESSEL[0])
            pg.get_by_label(re.compile('^船名（必填）')).fill(NEW_VESSEL[1])
            pg.screenshot(path=str(OUT / 'synth-2-ships-new-vessel-form.png'), full_page=True)
            pg.get_by_role('button', name='保存船舶', exact=True).click()
            pg.get_by_text('船舶已保存').wait_for(timeout=30000)
            s['vesselSavedText'] = pg.locator('section.w9-create [role=status]').inner_text()
            pg.screenshot(path=str(OUT / 'synth-3-ships-vessel-saved.png'), full_page=True)

            # track page
            phase[0] = 'track-page'
            pg.locator('a.nav-item', has=pg.locator('.nav-item-name', has_text=re.compile('^航迹设定$'))).first.click()
            pg.wait_for_function("()=>location.hash.startsWith('#/track')", timeout=30000)
            pg.get_by_role('heading', name='已保存航迹检查', exact=True).wait_for()
            pg.locator('.w10-case').wait_for()
            pg.wait_for_timeout(1500)
            s['trackUrl'] = pg.url[len(origin):]
            s['trackIntro'] = pg.locator('section.w10-page > p').first.inner_text()
            sel = pg.locator('label.w10-filter', has_text='选择船舶').locator('select')
            s['vesselOptions'] = sel.locator('option').all_inner_texts()
            s['importEntryVisible'] = pg.get_by_role('button', name=IMPORT_BTN).is_visible()
            s['importEntryText'] = pg.get_by_role('button', name=IMPORT_BTN).inner_text() if s['importEntryVisible'] else None
            def state(tag):
                body = pg.locator('body').inner_text()
                st = pg.locator('section.w10-page p[role=status]')
                return {'selectedVessel': sel.input_value(), 'statusTexts': [t.strip() for t in st.all_inner_texts()],
                        'oldHintPresent': OLD_HINT in body, 'newHintPresent': NEW_HINT in body, 'importEntryVisible': pg.get_by_role('button', name=IMPORT_BTN).count() > 0 and pg.get_by_role('button', name=IMPORT_BTN).is_visible(),
                        'statsCount': pg.locator('.w10-stats strong').first.inner_text() if pg.locator('.w10-stats strong').count() else None,
                        'caseLabel': pg.locator('.w10-case span').first.inner_text(), 'tag': tag}
            s['defaultVessel'] = state('default')
            pg.screenshot(path=str(OUT / 'synth-4-track-default-vessel.png'), full_page=True)
            # select the new vessel
            phase[0] = 'track-select-empty-vessel'
            val = [o for o in sel.locator('option').evaluate_all('os=>os.map(o=>o.value)') if o == NEW_VESSEL[0]]
            sel.select_option(NEW_VESSEL[0])
            pg.wait_for_timeout(800)
            s['emptyVessel'] = state('empty-vessel')
            # positions
            s['emptyVesselPositions'] = pg.evaluate("""()=>{const b=[...document.querySelectorAll('button')].find(x=>x.textContent.includes('导入明确语义 UTC CSV'));
              const h=[...document.querySelectorAll('p[role=status]')].find(x=>x.textContent.includes('本船没有已保存航迹点'));
              const r=e=>e?{top:Math.round(e.getBoundingClientRect().top+scrollY),bottom:Math.round(e.getBoundingClientRect().bottom+scrollY)}:null;
              return {importButton:r(b),hint:r(h),viewportH:innerHeight}}""")
            pg.screenshot(path=str(OUT / 'synth-5-track-empty-vessel-hint-and-import.png'), full_page=True)
            # open the import panel (no upload, no preview) and inspect target vessel options
            phase[0] = 'track-open-import-panel'
            pg.get_by_role('button', name=IMPORT_BTN).click()
            pg.get_by_role('heading', name='首次输入航迹', exact=True).wait_for()
            tgt = pg.locator('label', has_text='目标船舶').locator('select')
            s['importPanel'] = {'title': pg.locator('#w102-title').inner_text(),
                                'scopeText': pg.locator('section.w102-panel > p').first.inner_text(),
                                'targetVesselOptions': tgt.locator('option').all_inner_texts(),
                                'oldHintStillPresent': OLD_HINT in pg.locator('body').inner_text(), 'newHintStillPresent': NEW_HINT in pg.locator('body').inner_text(),
                                'fileInputs': pg.locator('section.w102-panel input[type=file]').count()}
            pg.screenshot(path=str(OUT / 'synth-6-import-panel-open.png'), full_page=True)
            ctx.close()
            R['scenario'] = s
            s['pageerrors'] = pageerrors; s['externalRequests'] = external; s['requests'] = net
            R['scenario'] = s
        finally:
            browser.close()
    s = R['scenario']
    check(len(s['listedCases']) == 1 and s['listedCases'][0]['caseId'] == CASE and s['listedCases'][0]['kind'] == '虚构演示', f'lobby lists only the fictional case: {s["listedCases"]}')
    check(not s['lobbyTextContainsNonFictionalLabel'], 'no 非虚构案件 label in lobby')
    check(CASE in s['headerChipAfterEnter'], f'entered fictional case {CASE}: {s["headerChipAfterEnter"]}')
    check(NEW_VESSEL[0] in s['vesselSavedText'], f'third vessel registered via UI: {s["vesselSavedText"]!r}')
    check(any(NEW_VESSEL[0] in o for o in s['vesselOptions']) and len(s['vesselOptions']) == 3, f'track page vessel selector lists 3 vessels: {s["vesselOptions"]}')
    check(s['importEntryVisible'], f'W10.2 import entry visible on track page: {s["importEntryText"]!r}')
    check(not s['defaultVessel']['oldHintPresent'] and not s['defaultVessel']['newHintPresent'], f'default vessel (with points) shows neither empty-vessel hint: {s["defaultVessel"]["statusTexts"]}')
    check(s['emptyVessel']['selectedVessel'] == NEW_VESSEL[0], f'selected empty vessel {NEW_VESSEL[0]}')
    R['expect'] = EXPECT
    R['observation'] = {'oldHintPresentForEmptyVessel': s['emptyVessel']['oldHintPresent'], 'newHintPresentForEmptyVessel': s['emptyVessel']['newHintPresent'],
                        'importEntryVisibleForEmptyVessel': s['emptyVessel']['importEntryVisible'],
                        'contradictionObserved': s['emptyVessel']['oldHintPresent'] and s['emptyVessel']['importEntryVisible']}
    if EXPECT == 'base':
        check(s['emptyVessel']['oldHintPresent'], f'BASE observation: empty vessel shows old hint 「{OLD_HINT}」: {s["emptyVessel"]["statusTexts"]}')
    else:
        check(not s['emptyVessel']['oldHintPresent'], f'CANDIDATE: empty vessel no longer shows 「{OLD_HINT}」')
        check(s['emptyVessel']['newHintPresent'], f'CANDIDATE: empty vessel shows scoped hint: {s["emptyVessel"]["statusTexts"]}')
        check(s['emptyVessel']['importEntryVisible'], 'CANDIDATE: W10.2 import entry still visible for empty vessel')
        check(not s['importPanel']['oldHintStillPresent'] and s['importPanel']['newHintStillPresent'], 'CANDIDATE: with import panel open, scoped hint shown and old hint absent')
    check(not s['pageerrors'], f'no page errors ({s["pageerrors"]})')
    check(not s['externalRequests'], 'no external requests')
    code = 0 if not R['failed'] else 1
except Exception as e:
    R['harnessError'] = repr(e); code = 2
    try:
        pg.screenshot(path=str(OUT / 'harness-error.png'), full_page=True)
    except Exception: pass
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
sc = R.get('scenario', {})
brief = {'label': LABEL, 'head': R['head'], 'exit': code, 'failed': R['failed'], 'harnessError': R.get('harnessError'),
         'listed': sc.get('listedCases'), 'role': sc.get('roleSelect'), 'saved': sc.get('vesselSavedText'), 'intro': sc.get('trackIntro'),
         'options': sc.get('vesselOptions'), 'default': sc.get('defaultVessel'), 'empty': sc.get('emptyVessel'), 'pos': sc.get('emptyVesselPositions'),
         'panel': sc.get('importPanel'), 'observation': R.get('observation'), 'expect': R.get('expect'),
         'writes': [f"{e['method']} {e['path']} -> {e['status']}" for e in sc.get('requests', []) if e['method'] != 'GET' and API.match(e['path'])],
         'api4xx': [f"{e['method']} {e['path']} -> {e['status']}" for e in sc.get('requests', []) if API.match(e['path']) and (e['status'] or 0) >= 400]}
print(json.dumps(brief, ensure_ascii=False, indent=1))
sys.exit(code)
