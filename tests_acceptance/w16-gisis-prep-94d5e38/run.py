"""W16 GISIS local preparation piece: real-browser acceptance at fixed product 94d5e38 (Dot #106 comment 7623760435).
Synthetic demo case only (repository built-in seed, CASE-2026-DEMO-LILY-MARY). Real sandboxed system Chrome -> existing Vite UI ->
real loopback FastAPI. Every GISIS action is a real UI click / UI input. No routing, no API doubles, no direct API calls, no DB writes.
SQLite is opened strictly read-only (mode=ro) between steps to read this case's audit records.
Response bodies of attachment (download) responses are not readable via Playwright (0 bytes); downloads are compared via the X-Sha256 response header and audit.
Network capture = Playwright request/response events (summarised, headers limited to content-type/disposition/x-sha256); not a raw NetLog.
Exit: 0 all steps done and all checks true; 1 all steps done but a check failed; 2 stopped at a step."""
import csv, datetime, hashlib, io, json, os, platform, re, socket, sqlite3, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]; HERE = Path(__file__).parent
OUT = Path(os.environ['W16_OUT'])
if OUT.exists() and any(OUT.iterdir()): sys.exit('W16_OUT must be a new empty directory: ' + str(OUT))
OUT.mkdir(parents=True, exist_ok=True); DL = OUT / 'downloads'; DL.mkdir()
PY = os.environ.get('W16_SERVICE_PYTHON', str(ROOT / 'service/.venv/bin/python'))
CHROME = os.environ.get('MCIS_BROWSER_BIN', '/opt/google/chrome/google-chrome')
PRODUCT = '94d5e38c926fda232bb987b60fa9145e4bcf01a7'
CID = 'CASE-2026-DEMO-LILY-MARY'
R = {'product': PRODUCT, 'caseId': CID, 'chrome': CHROME, 'sandbox': 'chromium_sandbox=True, no --no-sandbox',
     'routing': 'none (no page.route/context.route)', 'apiDoubles': False, 'directApiCalls': False, 'steps': [], 'checks': {},
     'failed': [], 'observed': {}, 'pageerrors': [], 'externalRequests': [], 'stoppedAt': None, 'downloads': []}
def check(v, label):
    R['checks'][label] = bool(v)
    if not v: R['failed'].append(label)
def now(): return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'
def local(ts):
    d = datetime.datetime.strptime(ts[:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=datetime.timezone.utc)
    return d.astimezone(datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S') + ' (Asia/Shanghai)'
def sha(b): return hashlib.sha256(b).hexdigest()
def free():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p
def git(*a):
    try: return subprocess.run(['git', '-C', str(ROOT), *a], capture_output=True, text=True, timeout=30).stdout.strip()
    except Exception as e: return 'ERR ' + repr(e)

tmp = Path(tempfile.mkdtemp(prefix='w16gisis-')); R['tempRoot'] = str(tmp); D = tmp / 'db'
log = open(OUT / 'services.log', 'w'); procs = []
def wait(url, p):
    for _ in range(600):
        if p.poll() is not None: raise RuntimeError(f'owned process exited {p.returncode}')
        try: urllib.request.urlopen(url, timeout=1); return
        except Exception: time.sleep(.1)
    raise RuntimeError('owned server unavailable: ' + url)
def start():
    api, web = free(), free(); D.mkdir()
    env = {**os.environ, 'PYTHONPATH': str(ROOT / 'service'), 'W16_DATA': str(D), 'MCIS_API': f'http://127.0.0.1:{api}'}
    a = subprocess.Popen([PY, '-B', '-m', 'uvicorn', 'server:app', '--host', '127.0.0.1', '--port', str(api), '--log-level', 'warning',
                          '--app-dir', str(HERE)], env=env, stdout=log, stderr=subprocess.STDOUT); procs.append(a)
    wait(f'http://127.0.0.1:{api}/api/v1/health', a)
    w = subprocess.Popen(['node', 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', str(web), '--strictPort'],
                         cwd=ROOT / 'web', env=env, stdout=log, stderr=subprocess.STDOUT); procs.append(w)
    wait(f'http://127.0.0.1:{web}/', w)
    R['observed']['ports'] = {'api': api, 'web': web, 'apiBind': '127.0.0.1', 'webBind': '127.0.0.1', 'dataDir': str(D)}
    return f'http://127.0.0.1:{web}'

def dbstate():
    c = sqlite3.connect(f'file:{D/"mcis.db"}?mode=ro', uri=True)
    try:
        aud = [{'seq': r[0], 'utc': r[1], 'operator': r[2], 'role': r[3], 'action': r[4], 'entityType': r[5], 'entityId': r[6], 'lineSha256': sha(r[7].encode())}
               for r in c.execute('select seq,utc,operator,role,action,entity_type,entity_id,line from audit_events where case_id=? order by seq', (CID,))]
        snaps = {}
        for k, d in c.execute('select key,doc from report_operation_snapshots where case_id=?', (CID,)):
            j = json.loads(d); snaps[j.get('auditSeq')] = {'snapshotRef': 'report-snapshot:' + k, 'reportId': j.get('reportId'),
                                                          'beforeValue': j.get('beforeValue'), 'afterValue': j.get('afterValue'), 'summary': j.get('summary')}
        for a in aud: a.update(snaps.get(a['seq'], {}))
        other = c.execute('select count(*) from audit_events where case_id<>?', (CID,)).fetchone()[0]
        reports = c.execute('select count(*) from investigation_reports').fetchone()[0]
        return {'caseAudit': aud, 'gisisAudit': [a for a in aud if a['action'].startswith('report.gisis')], 'auditOtherCases': other, 'reportsAllCases': reports}
    finally: c.close()

net = []; bodies = []; phase = ['setup']; code = 2; page = None
R['startUtc'] = now()
class Stop(Exception): pass
def step(name, fn):
    phase[0] = name; rec = {'step': name, 'startUtc': now()}; before = set(R['checks'])
    try:
        rec['detail'] = fn(); rec['checks'] = {k: R['checks'][k] for k in R['checks'] if k not in before}
        rec['result'] = 'browser-passed' if all(rec['checks'].values()) else 'failed'
    except Exception as e:
        rec['checks'] = {k: R['checks'][k] for k in R['checks'] if k not in before}; rec['result'] = 'stopped'; rec['error'] = repr(e)[:2000]; R['stoppedAt'] = name
        try:
            if page: page.screenshot(path=str(OUT / f'99-stop-{len(R["steps"])+1:02d}.png'), full_page=True); rec['stopUrl'] = page.url; rec['stopVisibleText'] = page.locator('body').inner_text()[:6000]
        except Exception as e2: rec['failureCapture'] = repr(e2)
        rec['endUtc'] = now(); R['steps'].append(rec); raise Stop(name)
    rec['endUtc'] = now(); R['steps'].append(rec)

def make_page(ctx, origin):
    global page
    pg = ctx.new_page(); pg.set_default_timeout(30000); reqmap = {}; page = pg
    def on_req(r):
        if not (r.url.startswith(origin + '/') or r.url.startswith('blob:') or r.url.startswith('data:')): R['externalRequests'].append(r.url[:300])
        e = {'t': now(), 'phase': phase[0], 'method': r.method, 'path': r.url.split(origin)[-1] if r.url.startswith(origin) else r.url[:200], 'status': None}
        if r.method == 'POST' and '/gisis:validate' in e['path']:
            try: e['requestBody'] = json.loads(r.post_data or 'null')
            except Exception: e['requestBody'] = (r.post_data or '')[:500]
        net.append(e); reqmap[r] = e
    def on_resp(r):
        e = reqmap.get(r.request)
        if e is None: return
        e['status'] = r.status; p = e['path']
        if '/gisis' in p:
            h = r.headers; e['headers'] = {k: h.get(k) for k in ('content-type', 'content-disposition', 'x-sha256', 'content-length') if h.get(k) is not None}
            try:
                b = r.body(); e['responseBytes'] = len(b); e['responseSha256'] = sha(b)
                if r.request.method == 'GET' and re.search(r'/gisis$', p):
                    bodies.append({'t': now(), 'phase': phase[0], 'path': p, 'status': r.status, 'bytes': len(b), 'sha256': sha(b), 'json': json.loads(b)})
                elif 'validate' in p and r.status != 200:
                    e['responseJson'] = json.loads(b)
            except Exception as ex: e['bodyError'] = repr(ex)
    pg.on('request', on_req); pg.on('response', on_resp); pg.on('requestfailed', lambda r: reqmap.get(r, {}).update(failure=str(r.failure)))
    pg.on('download', lambda d: R['downloads'].append({'t': now(), 'phase': phase[0], 'suggested': d.suggested_filename}))
    pg.on('pageerror', lambda e: R['pageerrors'].append(str(e)))
    return pg

def report_ready(pg):
    pg.wait_for_function("()=>!document.body.innerText.includes('正在载入报告数据…')", timeout=30000); pg.wait_for_timeout(800)
def nav(pg, label): pg.locator('nav.nav a', has_text=label).first.click()
def open_prep(pg, origin):
    pg.goto(origin + '/'); pg.get_by_role('heading', name='案件大厅', exact=True).wait_for()
    pg.locator('select[title="X-MCIS-Role"]').select_option('LeadInvestigator'); pg.wait_for_timeout(500)
    item = pg.locator('ul.w8-cases li').filter(has_text=CID); item.first.wait_for()
    title = item.first.locator('a[aria-label^="进入案件："]').first.get_attribute('aria-label')
    item.first.locator('a[aria-label^="进入案件："]').first.click()
    pg.wait_for_function("(c)=>location.hash.startsWith('#/evidence') && (!location.hash.includes('case=') || location.hash.includes(c))", arg=CID); pg.wait_for_timeout(1000)
    nav(pg, '国际格式报告'); pg.locator('[data-testid="report-page"]').wait_for(); pg.wait_for_function("()=>location.hash.startsWith('#/report')"); report_ready(pg)
    gisis_panel(pg).locator('.rpt-gisis-field').first.wait_for()
    S.setdefault('urls', []).append(pg.url)
    return title
def gisis_panel(pg):
    return pg.locator('section.panel').filter(has=pg.locator('.panel-title', has_text=re.compile(r'^GISIS 上报字段$')))
def read_fields(pg):
    panel = gisis_panel(pg); items = panel.locator('.rpt-gisis-field'); out = []
    for i in range(items.count()):
        f = items.nth(i); ctl = f.locator('input, select').first
        fid = (ctl.get_attribute('id') or '').removeprefix('rpt-gisis-')
        tag = ctl.evaluate('e=>e.tagName.toLowerCase()')
        val = ctl.input_value()
        miss = f.locator('.rpt-missing')
        src = f.locator('.rpt-field-source')
        mp = f.locator('.rpt-field-mapping')
        lab = f.locator('label').first
        out.append({'id': fid, 'label': lab.inner_text().strip(), 'required': f.locator('b.rpt-required').count() > 0, 'control': tag,
                    'uiValue': val, 'missingMarker': miss.first.inner_text().strip() if miss.count() else None,
                    'mapping': mp.first.inner_text().strip() if mp.count() else None, 'source': src.first.inner_text().strip() if src.count() else None})
    notes = [t.strip() for t in panel.locator('.rpt-gisis-note').all_inner_texts()]
    buttons = [b.strip() for b in panel.locator('.rpt-export button').all_inner_texts()]
    selects = panel.locator('select').count()
    return {'notice': notes, 'buttons': buttons, 'selectCount': selects, 'fields': out}
def status_text(pg):
    p = gisis_panel(pg); s = p.locator('[role=status], [role=alert]')
    return [t.strip() for t in s.all_inner_texts()]
def page_msgs(pg):
    return {'error': [t.strip() for t in pg.locator('.rpt-error').all_inner_texts()], 'notice': [t.strip() for t in pg.locator('.rpt-notice').all_inner_texts()],
            'gisisStatus': status_text(pg)}
def click_download(pg, label, save_as):
    n0 = len(R['downloads'])
    with pg.expect_download(timeout=30000) as dl:
        gisis_panel(pg).get_by_role('button', name=label, exact=True).click()
    d = dl.value; path = DL / save_as; d.save_as(str(path)); b = path.read_bytes()
    pg.wait_for_timeout(800)
    return {'button': label, 'suggestedFilename': d.suggested_filename, 'savedAs': 'downloads/' + save_as, 'bytes': len(b), 'sha256': sha(b), 'downloadEventsSince': len(R['downloads']) - n0}
def click_no_download(pg, label, wait_ms=2500):
    n0 = len(R['downloads'])
    gisis_panel(pg).get_by_role('button', name=label, exact=True).click(); pg.wait_for_timeout(wait_ms)
    return len(R['downloads']) - n0
def gisis_delta(before, after):
    bs = {a['seq'] for a in before['caseAudit']}
    return [a for a in after['caseAudit'] if a['seq'] not in bs]

S = {}; origin = None; pw = None; browser = None
try:
    sv = subprocess.run([PY, '-c', 'import sys,importlib.metadata as m;print(sys.version.split()[0]);print(m.version("fastapi"));print(m.version("uvicorn"))'], capture_output=True, text=True, timeout=30).stdout.split()
    pw_v = subprocess.run([sys.executable, '-c', 'import importlib.metadata as m;print(m.version("playwright"))'], capture_output=True, text=True, timeout=30).stdout.strip()
    chrome_v = subprocess.run([CHROME, '--version'], capture_output=True, text=True, timeout=30).stdout.strip()
    node_v = subprocess.run(['node', '-v'], capture_output=True, text=True, timeout=30).stdout.strip()
    vite_v = json.loads((ROOT / 'web/node_modules/vite/package.json').read_text())['version']
    head = git('rev-parse', 'HEAD'); diffp = [l for l in git('diff', '--name-only', PRODUCT, 'HEAD').splitlines() if l]
    status = [l for l in git('status', '--porcelain', '--untracked-files=all').splitlines() if l]
    R['environment'] = {'harnessPython': sys.version.split()[0], 'servicePython': {'path': PY, 'version': sv[0] if sv else None, 'fastapi': sv[1] if len(sv) > 1 else None, 'uvicorn': sv[2] if len(sv) > 2 else None},
                        'node': node_v, 'vite': vite_v, 'playwrightPython': pw_v, 'chrome': chrome_v, 'platform': platform.platform(),
                        'worktree': {'path': str(ROOT), 'head': head, 'filesChangedVsProduct': diffp, 'gitStatus': status,
                                     'serviceVenvIsSymlink': (ROOT / 'service/.venv').is_symlink(), 'serviceVenvTarget': os.path.realpath(ROOT / 'service/.venv'),
                                     'webNodeModulesIsSymlink': (ROOT / 'web/node_modules').is_symlink(), 'webNodeModulesTarget': os.path.realpath(ROOT / 'web/node_modules')}}
    def s0():
        prod_same = subprocess.run(['git', '-C', str(ROOT), 'diff', '--quiet', PRODUCT, '--', '.', ':!tests_acceptance'], capture_output=True).returncode == 0
        check(prod_same, 'S0: product files in worktree identical to 94d5e38 (git diff, excluding tests_acceptance/)')
        check(all(s[3:].startswith('tests_acceptance/') or s.startswith('?? service/.venv') for s in status), 'S0: git status only harness dir and ignored-by-rule dependency symlink')
        check(not D.exists(), 'S0: data dir does not exist before start (fresh DB, built-in synthetic seed only)')
        return {'head': head, 'gitStatus': status}
    step('S0: worktree identity and fresh data dir', s0)
    origin = start()
    base = dbstate(); S['dbAfterStart'] = {'caseAuditRows': len(base['caseAudit']), 'gisisAuditRows': len(base['gisisAudit']), 'reportsAllCases': base['reportsAllCases']}
    check(len(base['gisisAudit']) == 0, 'S0: no GISIS audit rows for this case before any browser action')

    with sync_playwright() as p:
        pw = p
        browser = p.chromium.launch(executable_path=CHROME, headless=True, chromium_sandbox=True)
        R['browserVersion'] = browser.version
        ctx1 = browser.new_context(accept_downloads=True, viewport={'width': 1440, 'height': 1000})
        pg = make_page(ctx1, origin)

        def s1():
            title = open_prep(pg, origin); page.screenshot(path=str(OUT / '01-gisis-prep-open.png'), full_page=True)
            gisis_panel(pg).screenshot(path=str(OUT / '02-gisis-panel.png'))
            ui = read_fields(pg); S['ui1'] = ui; S['caseLinkLabel'] = title
            gb = [b for b in bodies if b['phase'].startswith('S1')]
            check(len(gb) >= 1 and gb[-1]['status'] == 200, 'S1: page loaded GISIS fields via GET /gisis (service 200)')
            doc = gb[-1]['json'] if gb else {'fields': []}
            S['service1'] = {'path': gb[-1]['path'] if gb else None, 'status': gb[-1]['status'] if gb else None, 'sha256': gb[-1]['sha256'] if gb else None,
                             'notice': doc.get('notice'), 'realDataStatus': doc.get('realDataStatus'), 'isFictionalDemo': doc.get('isFictionalDemo'), 'fieldCount': len(doc['fields'])}
            check(doc.get('caseId') == CID and doc.get('isFictionalDemo') is True, 'S1: service GISIS doc is for the synthetic demo case (isFictionalDemo=true)')
            check(any('未向 IMO 提交' in n for n in ui['notice']), 'S1: panel notice states local preparation, not submitted to IMO')
            svc = {f['id']: f for f in doc['fields']}
            check(len(ui['fields']) == len(doc['fields']) and [f['id'] for f in ui['fields']] == [f['id'] for f in doc['fields']], f'S1: UI shows the same {len(doc["fields"])} fields in the same order as the service')
            mism = []
            for f in ui['fields']:
                s = svc.get(f['id'])
                if not s: mism.append((f['id'], 'absent')); continue
                sv_ = '' if s['value'] is None else (json.dumps(s['value'], ensure_ascii=False) if isinstance(s['value'], (dict, list)) else ('true' if s['value'] is True else 'false' if s['value'] is False else str(s['value'])))
                if f['uiValue'] != sv_: mism.append((f['id'], 'value', f['uiValue'], sv_))
                if bool(f['missingMarker']) != bool(s['missing']): mism.append((f['id'], 'missing', f['missingMarker'], s['missing']))
                if f['required'] != bool(s['required']): mism.append((f['id'], 'required'))
                exp_src = '来源：' + (' / '.join(s['sourceRefs']) if s['sourceRefs'] else '缺数据')
                if f['source'] != exp_src: mism.append((f['id'], 'source', f['source'], exp_src))
            S['fieldMismatches'] = mism
            check(not mism, 'S1: every UI field value / missing marker / required flag / source text equals the service GISIS doc')
            known = [f['id'] for f in doc['fields'] if not f['missing']]; missing = [f['id'] for f in doc['fields'] if f['missing']]
            S['knownFields'] = known; S['missingFields'] = missing
            S['missingRequired'] = [f['id'] for f in doc['fields'] if f['missing'] and f['required']]
            check(len(known) > 0 and len(missing) > 0, f'S1: known fields ({len(known)}) and missing/unconfirmed fields ({len(missing)}) both present and distinguishable')
            st = dbstate(); S['dbAfterS1'] = {'newAudit': gisis_delta(base, st)}
            check(len(S['dbAfterS1']['newAudit']) == 0, 'S1: opening/reading the prep page wrote no audit row for this case')
            S['prev'] = st
            return {'caseLinkLabel': title, 'buttons': ui['buttons'], 'known': known, 'missing': missing}
        step('S1: open synthetic case GISIS prep page from the web UI; compare UI fields with service GET /gisis', s1)

        def s2():
            prev = S['prev']; n = click_no_download(pg, '校验并导出')
            page.screenshot(path=str(OUT / '03-validate-export-rejected.png'), full_page=True)
            gisis_panel(pg).screenshot(path=str(OUT / '04-gisis-panel-rejected.png'))
            msgs = page_msgs(pg); S['rejectMsgs'] = msgs
            posts = [e for e in net if e['phase'].startswith('S2') and e['method'] == 'POST' and '/gisis:validate' in e['path']]
            S['rejectPost'] = [{k: e.get(k) for k in ('method', 'path', 'status', 'requestBody', 'responseJson', 'headers')} for e in posts]
            check(len(posts) == 1 and posts[0]['status'] == 422, 'S2: 「校验并导出」 on unchanged fields -> POST gisis:validate returned 422')
            check(bool(posts) and (posts[0].get('requestBody') or {}).get('export') is True, 'S2: request body had export=true')
            check(n == 0, 'S2: rejected validation produced NO browser download')
            txt = ' '.join(msgs['error'] + msgs['gisisStatus'])
            errs = ((posts[0].get('responseJson') or {}).get('detail') or {}) if posts else {}
            S['rejectErrors'] = errs
            check('校验' in txt and ('未通过' in txt or '未' in txt), 'S2: page shows validation-failure message')
            st = dbstate(); d = gisis_delta(prev, st); S['auditAfterReject'] = d
            acts = [a['action'] for a in d]
            check('report.gisis.export_rejected' in acts, 'S2: audit recorded report.gisis.export_rejected')
            check(not any(a['action'] == 'report.gisis.export' for a in d), 'S2: no report.gisis.export audit row on rejection')
            rej = [a for a in d if a['action'] == 'report.gisis.export_rejected']
            check(bool(rej) and (rej[0].get('afterValue') or {}).get('validated') is False, 'S2: rejection audit afterValue.validated=false')
            S['prev'] = st
            return {'downloads': n, 'messages': msgs, 'auditDelta': [(a['seq'], a['action']) for a in d]}
        step('S2: UI 「校验并导出」 with unchanged (invalid) fields -> expect rejection and no download', s2)

        def s3():
            prev = S['prev']; panel = gisis_panel(pg)
            fixes = {'vessels.vessel_lily.imoNumber': '9900100', 'vessels.vessel_mary.imoNumber': '9900203', 'investigatingState': '示例调查国（虚构）'}
            for fid, v in fixes.items(): panel.locator(f'[id="rpt-gisis-{fid}"]').fill(v)
            panel.locator('[id="rpt-gisis-locationCategory"]').select_option('Open sea')
            fixes['locationCategory'] = 'Open sea'; S['fixes'] = fixes
            page.screenshot(path=str(OUT / '05-fields-corrected.png'), full_page=True)
            dl = click_download(pg, '校验并导出', 'validated-export.json')
            page.screenshot(path=str(OUT / '06-validated-export-done.png'), full_page=True)
            S['validatedJson'] = dl; msgs = page_msgs(pg); S['validatedMsgs'] = msgs
            posts = [e for e in net if e['phase'].startswith('S3') and e['method'] == 'POST' and '/gisis:validate' in e['path']]
            S['validatedPost'] = [{k: e.get(k) for k in ('method', 'path', 'status', 'requestBody', 'headers', 'responseBytes', 'responseSha256')} for e in posts]
            check(len(posts) == 1 and posts[0]['status'] == 200, 'S3: 「校验并导出」 after correction -> POST gisis:validate 200')
            check(dl['downloadEventsSince'] == 1, 'S3: exactly one browser download')
            check(bool(posts) and (posts[0].get('headers') or {}).get('content-disposition', '').startswith('attachment'), 'S3: service response is an attachment (download)')
            check(bool(posts) and (posts[0].get('headers') or {}).get('x-sha256') == dl['sha256'], 'S3: downloaded bytes SHA-256 = response X-Sha256 header')
            doc = json.loads((DL / 'validated-export.json').read_bytes())
            fm = {f['id']: f for f in doc['fields']}
            S['validatedJsonFields'] = {k: {'value': fm[k]['value'], 'sourceRefs': fm[k]['sourceRefs']} for k in fixes if k in fm}
            check(all(k in fm and str(fm[k]['value']) == v for k, v in fixes.items()), 'S3: validated JSON contains the corrected values entered in the UI')
            check(doc.get('caseId') == CID, 'S3: validated JSON is bound to this case')
            st = dbstate(); d = gisis_delta(prev, st); S['auditAfterValidated'] = d
            ex = [a for a in d if a['action'] == 'report.gisis.export']
            check(len(ex) == 1 and (ex[0].get('afterValue') or {}).get('validated') is True and (ex[0].get('afterValue') or {}).get('format') == 'json', 'S3: one audit report.gisis.export with validated=true, format=json')
            check(bool(ex) and (ex[0].get('afterValue') or {}).get('sha256') == dl['sha256'], 'S3: audit sha256 = recomputed SHA-256 of downloaded validated JSON')
            check(all(a['entityId'] == CID for a in d), 'S3: new audit rows are limited to this case')
            S['prev'] = st
            return {'download': dl, 'messages': msgs, 'auditDelta': [(a['seq'], a['action'], (a.get('afterValue') or {}).get('validated'), (a.get('afterValue') or {}).get('sha256')) for a in d]}
        step('S3: correct fields in UI, 「校验并导出」 -> download validated JSON; reconcile SHA-256 with audit', s3)

        def s4():
            prev = S['prev']; panel = gisis_panel(pg)
            btns = [b.strip() for b in panel.locator('.rpt-export button').all_inner_texts()]
            sels = panel.locator('select').evaluate_all('els=>els.map(e=>e.id)')
            S['csvUi'] = {'buttons': btns, 'selectsInPanel': sels, 'validatedCsvControl': None}
            res = {}
            for fmt in ('json', 'csv'):
                dl = click_download(pg, fmt.upper(), f'plain-export.{fmt}')
                st = dbstate(); d = gisis_delta(prev, st); prev = st
                ex = [a for a in d if a['action'] == 'report.gisis.export']
                res[fmt] = {'download': dl, 'auditDelta': [(a['seq'], a['action'], a.get('afterValue')) for a in d]}
                gets = [e for e in net if e['phase'].startswith('S4') and e['method'] == 'GET' and f'/gisis/export?format={fmt}' in e['path']]
                res[fmt]['get'] = [{k: e.get(k) for k in ('path', 'status', 'headers', 'responseSha256')} for e in gets]
                check(dl['downloadEventsSince'] == 1, f'S4: ordinary {fmt.upper()} button produced exactly one browser download')
                check(bool(gets) and gets[-1]['status'] == 200 and (gets[-1].get('headers') or {}).get('x-sha256') == dl['sha256'], f'S4: ordinary {fmt.upper()} download SHA-256 = service GET response X-Sha256 header')
                check(len(ex) == 1 and (ex[0].get('afterValue') or {}).get('validated') is False and (ex[0].get('afterValue') or {}).get('format') == fmt, f'S4: ordinary {fmt.upper()} export audited as report.gisis.export validated=false format={fmt}')
                check(bool(ex) and (ex[0].get('afterValue') or {}).get('sha256') == dl['sha256'], f'S4: ordinary {fmt.upper()} audit sha256 = recomputed SHA-256 of downloaded file')
            page.screenshot(path=str(OUT / '07-plain-json-csv-exported.png'), full_page=True)
            vj = json.loads((DL / 'validated-export.json').read_bytes()); pj = json.loads((DL / 'plain-export.json').read_bytes())
            vmap = {f['id']: f['value'] for f in vj['fields']}; pmap = {f['id']: f['value'] for f in pj['fields']}
            S['validatedVsPlainJson'] = {k: {'validated': vmap.get(k), 'plain': pmap.get(k)} for k in S['fixes']}
            check(all(pmap.get(k) != v for k, v in S['fixes'].items()), 'S4: ordinary JSON export carries registered case values, not the temporary UI corrections')
            rows = list(csv.DictReader(io.StringIO((DL / 'plain-export.csv').read_bytes().decode('utf-8-sig'))))
            S['plainCsvRows'] = len(rows); S['plainCsvCaseIds'] = sorted({r['caseId'] for r in rows})
            check(S['plainCsvCaseIds'] == [CID], 'S4: ordinary CSV rows all bound to this case')
            S['plain'] = res; S['prev'] = st
            S['validatedCsvUiAvailable'] = False
            return {'buttons': btns, 'plain': {k: v['download'] for k, v in res.items()}}
        step('S4: ordinary JSON / CSV buttons (unvalidated export) -> download; reconcile; record absence of validated CSV control', s4)
        ctx1.close()

        def s5():
            prev = dbstate()
            ctx2 = browser.new_context(accept_downloads=True, viewport={'width': 1440, 'height': 1000})
            pg2 = make_page(ctx2, origin)
            open_prep(pg2, origin)
            pg2.screenshot(path=str(OUT / '08-reopen-new-session.png'), full_page=True)
            gisis_panel(pg2).screenshot(path=str(OUT / '09-reopen-gisis-panel.png'))
            ui = read_fields(pg2); S['ui2'] = ui
            st = dbstate(); d = gisis_delta(prev, st); S['reopenReadAuditDelta'] = d
            reqs = [e for e in net if e['phase'].startswith('S5')]
            S['reopenRequests'] = [(e['method'], e['path'], e['status']) for e in reqs if '/api/' in e['path']]
            check(len(d) == 0, 'S5: new Chrome session reopening the prep page (ordinary field read) wrote no audit row for this case')
            check(not any(e['method'] != 'GET' for e in reqs if '/api/' in e['path']), 'S5: reopen issued only GET API requests')
            check(any(e['method'] == 'GET' and e['path'].endswith('/gisis') and e['status'] == 200 for e in reqs), 'S5: reopen read fields via GET /gisis 200')
            same = [(a['id'], a['uiValue'], a['missingMarker']) for a in S['ui1']['fields']] == [(a['id'], a['uiValue'], a['missingMarker']) for a in ui['fields']]
            check(same, 'S5: reopened page shows the original registered field values (temporary corrections were not written back)')
            # ordinary export GET in the new session: a GET that DOES write audit
            n0 = len(R['downloads'])
            with pg2.expect_download(timeout=30000) as dlh:
                gisis_panel(pg2).get_by_role('button', name='CSV', exact=True).click()
            d_ = dlh.value; path = DL / 'reopen-plain-export.csv'; d_.save_as(str(path)); b = path.read_bytes()
            pg2.wait_for_timeout(800)
            st2 = dbstate(); d2 = gisis_delta(st, st2)
            ex = [a for a in d2 if a['action'] == 'report.gisis.export']
            S['reopenPlainCsv'] = {'suggestedFilename': d_.suggested_filename, 'savedAs': 'downloads/reopen-plain-export.csv', 'bytes': len(b), 'sha256': sha(b),
                                   'sameAsSession1PlainCsv': sha(b) == S['plain']['csv']['download']['sha256'], 'auditDelta': [(a['seq'], a['action'], a.get('afterValue')) for a in d2]}
            check(len(ex) == 1 and (ex[0].get('afterValue') or {}).get('validated') is False, 'S5: ordinary export GET (CSV button) in new session DID write one report.gisis.export validated=false audit row')
            check(bool(ex) and (ex[0].get('afterValue') or {}).get('sha256') == sha(b), 'S5: reopen CSV audit sha256 = recomputed SHA-256 of downloaded file')
            pg2.screenshot(path=str(OUT / '10-reopen-plain-csv-exported.png'), full_page=True)
            S['auditPanelText'] = pg2.locator('section.panel').filter(has=pg2.locator('.panel-title', has_text=re.compile(r'^报告审计$'))).first.inner_text()[:500]
            ctx2.close()
            return {'reopenAuditDelta': len(d), 'csv': S['reopenPlainCsv']}
        step('S5: new Chrome session reopens prep page; ordinary read vs export action; ordinary export GET audit', s5)
        browser.close()
    code = 0 if not R['failed'] and R['stoppedAt'] is None else 1
except Stop:
    code = 2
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

final = None
try:
    final = dbstate()
    R['finalCaseAudit'] = final['caseAudit']; R['finalGisisAudit'] = final['gisisAudit']
except Exception as e: R['finalDbError'] = repr(e)
R['network'] = net
R['gisisGetBodies'] = bodies
R['networkSummary'] = {'total': len(net), 'gisisRequests': [(e['phase'][:3], e['method'], e['path'], e['status']) for e in net if '/gisis' in e['path']],
                       'externalRequests': len(R['externalRequests']), 'pageerrors': len(R['pageerrors'])}
R['downloadFiles'] = {f.name: {'bytes': f.stat().st_size, 'sha256': sha(f.read_bytes())} for f in sorted(DL.iterdir())}
R['screenshots'] = {f.name: sha(f.read_bytes()) for f in sorted(OUT.glob('*.png'))}
R['summary'] = S; R['exitCode'] = code; R['endUtc'] = now()
(OUT / 'receipt.json').write_text(json.dumps(R, ensure_ascii=False, indent=1, default=str))
(OUT / 'exit.txt').write_text(str(code) + '\n')
lines = [f"# step log (times Asia/Shanghai)", f"start {local(R['startUtc'])}"]
for s in R['steps']:
    lines.append(f"{local(s['startUtc'])} | {s['step']} | {s['result']}" + (f" | {s.get('error')}" if s.get('error') else ''))
    for k, v in s.get('checks', {}).items(): lines.append(f"    [{'PASS' if v else 'FAIL'}] {k}")
lines.append(f"end {local(R['endUtc'])} | exit {code} | passed {sum(R['checks'].values())}/{len(R['checks'])}")
(OUT / 'steps.log').write_text('\n'.join(lines) + '\n')
print(json.dumps({'steps': [(s['step'][:50], s['result']) for s in R['steps']], 'stoppedAt': R['stoppedAt'], 'passed': sum(R['checks'].values()), 'total': len(R['checks']),
                  'failed': R['failed'], 'downloads': R['downloadFiles'], 'exit': code, 'harnessError': R.get('harnessError')}, ensure_ascii=False))
sys.exit(code)
