"""Normal-page readback of the W7 consultation history list, real sandboxed Google Chrome.
Usage: readback.py <label> <repo_root> <service_python> <out_json>
Readback only: navigate, select role, read text, screenshot. No writes through the UI, no interception/mocking."""
import json, os, shutil, socket, subprocess, sys, time
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler
from playwright.sync_api import sync_playwright

label, repo, py, outjson = sys.argv[1], Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
JOB = Path(__file__).resolve().parent
CASE = "SYN-W7-CHROMIUM-DEADLINE"
NM = Path("/workspace/mcis-w11-lobby-edit-cand/web/node_modules")
CHROME = "/opt/google/chrome/google-chrome"
OPENER = build_opener(ProxyHandler({}))
SAFE_ENV = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "LD_LIBRARY_PATH", "LANG", "LC_ALL", "TMPDIR")}

def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]

def get(url):
    with OPENER.open(Request(url), timeout=3) as r: return r.status

def ready(url, proc):
    for _ in range(150):
        if proc.poll() is not None: raise RuntimeError(f"process exited {proc.returncode}: {url}")
        try:
            if get(url) == 200: return
        except Exception: time.sleep(.1)
    raise RuntimeError("not ready " + url)

run = JOB / "runs" / label
if run.exists(): shutil.rmtree(run)
run.mkdir(parents=True)
shutil.copytree(JOB / "local-fixture" / "data", run / "data")
webcopy = run / "web"; webcopy.mkdir()
for e in ("src", "public", "index.html", "package.json", "vite.config.ts"):
    src = repo / "web" / e
    if src.is_dir(): shutil.copytree(src, webcopy / e)
    else: shutil.copyfile(src, webcopy / e)
(webcopy / "node_modules").symlink_to(NM, target_is_directory=True)
(run / "contracts").symlink_to(repo / "contracts", target_is_directory=True)
(webcopy / "gate.config.mts").write_text(
    'import http from "node:http";\nimport config from "./vite.config.ts";\n'
    'const agent=new http.Agent({keepAlive:false});\n'
    'const proxy={"/api":{target:process.env.MCIS_API,changeOrigin:false,agent,timeout:10000,proxyTimeout:10000}};\n'
    'export default {...config,cacheDir:"./isolated-vite-cache",server:{...config.server,hmr:false,proxy}};\n')

apiport, webport = port(), port()
api, web = f"http://127.0.0.1:{apiport}", f"http://127.0.0.1:{webport}"
res = {"label": label, "repo": str(repo), "head": subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
       "recommendationsPageBlob": subprocess.run(["git", "-C", str(repo), "hash-object", str(webcopy / "src/pages/RecommendationsPage.tsx")], capture_output=True, text=True).stdout.strip(),
       "MCIS_SEED_DEMO": "0", "listen": [api, web]}
ap = vp = None
try:
    ap = subprocess.Popen([py, "-B", "-m", "mcis_service"], cwd=repo / "service",
                          env={**SAFE_ENV, "MCIS_SEED_DEMO": "0", "MCIS_PORT": str(apiport), "MCIS_DATA_DIR": str(run / "data")},
                          stdout=open(run / "api.log", "w"), stderr=subprocess.STDOUT)
    ready(api + "/openapi.json", ap)
    vp = subprocess.Popen(["node", "node_modules/vite/bin/vite.js", "--config", "gate.config.mts", "--configLoader", "runner",
                           "--host", "127.0.0.1", "--port", str(webport), "--strictPort"], cwd=webcopy,
                          env={**SAFE_ENV, "MCIS_API": api}, stdout=open(run / "web.log", "w"), stderr=subprocess.STDOUT)
    ready(web + "/", vp)
    ss = subprocess.run(["ss", "-ltnp"], capture_output=True, text=True).stdout
    res["listeners"] = [l for l in ss.splitlines() if f":{apiport} " in l or f":{webport} " in l]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, chromium_sandbox=True, args=["--no-proxy-server"])
        res["browserVersion"] = browser.version
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, service_workers="block")
        page = ctx.new_page(); page.set_default_timeout(20000)
        writes, reqs = [], []
        page.on("request", lambda r: (reqs.append([r.method, r.url]), writes.append([r.method, r.url]) if r.method in ("POST", "PUT", "PATCH", "DELETE") else None))
        page.goto(web + "/#/recs?case=" + CASE, wait_until="domcontentloaded")
        role = page.locator("select.role-select"); role.wait_for()
        if role.input_value() != "LeadInvestigator": role.select_option("LeadInvestigator")
        page.get_by_text("新建征求意见轮次", exact=True).wait_for()
        notes = page.locator(".w7-consultation .p6-note")
        notes.first.wait_for()
        res["historyNotes"] = [t.strip() for t in notes.all_inner_texts()]
        opts = page.get_by_role("combobox", name="选择轮次")
        res["roundOptions"] = opts.locator("option").all_inner_texts() if opts.count() else None
        res["caseHeader"] = page.locator("body").inner_text().split("\n")[:0]
        body = page.locator("body").inner_text()
        res["pageMentionsCase"] = CASE in body
        res["pageMentionsDemoNames"] = [n for n in ("haili5", "yangze22", "海利", "扬子") if n in body]
        # chrome process args: confirm sandbox kept
        psout = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout
        chrome_lines = [l.strip() for l in psout.splitlines() if "/opt/google/chrome" in l and "--type=" not in l]
        res["chromeMainProcesses"] = chrome_lines
        res["chromeNoSandboxSeen"] = any("--no-sandbox" in l for l in psout.splitlines() if "chrome" in l)
        shots = JOB / "screenshots"; shots.mkdir(exist_ok=True)
        page.screenshot(path=str(shots / f"{label}-01-full.png"), full_page=True)
        notes.first.scroll_into_view_if_needed()
        box = notes.first.bounding_box(); last = notes.nth(notes.count() - 1).bounding_box()
        page.screenshot(path=str(shots / f"{label}-02-history.png"), full_page=True,
                        clip={"x": max(box["x"] - 12, 0), "y": max(box["y"] - 12, 0),
                              "width": max(box["width"], last["width"]) + 24, "height": last["y"] + last["height"] - box["y"] + 24})
        panel = page.locator(".w7-consultation")
        panel.screenshot(path=str(shots / f"{label}-03-consultation-panel.png"))
        res["writesDuringReadback"] = writes
        res["offOriginRequests"] = [u for m, u in reqs if not u.startswith(web) and not u.startswith(("data:", "blob:"))]
        res["requestCount"] = len(reqs)
        browser.close()
finally:
    for p in (vp, ap):
        if p is not None and p.poll() is None:
            p.terminate()
            try: p.wait(timeout=8)
            except subprocess.TimeoutExpired: p.kill(); p.wait()
outjson.write_text(json.dumps(res, ensure_ascii=False, indent=2))
print(json.dumps(res, ensure_ascii=False, indent=2))
