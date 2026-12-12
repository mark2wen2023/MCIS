"""Prepare the existing pure-synthetic W7 rounds (same payloads as the 0092734 harness http_only path)
via the official loopback API, MCIS_SEED_DEMO=0. This is fixture preparation only, not the readback."""
import json, os, socket, subprocess, sys, time
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError
from datetime import datetime

SERVICE = Path(sys.argv[1]); PY = sys.argv[2]; OUT = Path(sys.argv[3])
OUT.mkdir(parents=True, exist_ok=True)
OPENER = build_opener(ProxyHandler({}))
CASE = "SYN-W7-CHROMIUM-DEADLINE"
API = f"/api/v1/cases/{CASE}"
ROUNDS = API + "/consultation/rounds"
DOC = dict(caseId=CASE, title="Synthetic W7 two-deadline trial", schemaVersion="1.0.0", accidentType="Collision",
           incidentTimeUtc="2026-02-01T12:00:00Z", caseEpochUtc="2026-02-01T12:00:00Z",
           incidentLocation={"latDeg": 0, "lonDeg": 0}, displayTimeZoneOffsetMinutes=0, isFictionalDemo=True)

def call(origin, path, data=None):
    payload = None if data is None else json.dumps(data, ensure_ascii=False).encode()
    req = Request(origin + path, data=payload, headers={"X-MCIS-Role": "LeadInvestigator", "X-MCIS-Operator": "W19-synthetic",
                                                       "Content-Type": "application/json"})
    try:
        with OPENER.open(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except HTTPError as r:
        return r.code, json.loads(r.read())

with socket.socket() as s:
    s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
origin = f"http://127.0.0.1:{port}"
env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "LANG", "LC_ALL", "TMPDIR")}
env.update(MCIS_SEED_DEMO="0", MCIS_PORT=str(port), MCIS_DATA_DIR=str(OUT))
log = open(OUT.parent / "prep-api.log", "w")
p = subprocess.Popen([PY, "-B", "-m", "mcis_service"], cwd=SERVICE, env=env, stdout=log, stderr=subprocess.STDOUT)
rec = {"method": "official loopback HTTP API (fixture preparation only)", "MCIS_SEED_DEMO": env["MCIS_SEED_DEMO"], "steps": []}
try:
    for _ in range(150):
        if p.poll() is not None: raise RuntimeError(f"service exited {p.returncode}")
        try:
            if call(origin, "/openapi.json")[0] == 200: break
        except OSError: time.sleep(.1)
    st, body = call(origin, "/api/v1/cases", DOC); rec["steps"].append(["POST /api/v1/cases", st]); assert st == 201, (st, body)
    for n in (1, 2):
        data = {"draftVersion": f"SYN-DEADLINE-{n}", "parties": [{"partyId": "SYN-A", "name": "虚构相关方"}],
                "draftSha256": "", "isAgreedDeadline": n == 2}
        if n == 2: data["days"] = 45
        st, r = call(origin, ROUNDS, data); rec["steps"].append([f"POST rounds ({'declared 45' if n == 2 else 'default 30'})", st]); assert st == 201, (st, r)
        st, r = call(origin, ROUNDS + f"/{n}/replies", {"partyId": "SYN-A", "text": "仅登记合成答复，不发送。", "comments": []})
        rec["steps"].append([f"POST rounds/{n}/replies", st]); assert st == 201, (st, r)
        st, r = call(origin, ROUNDS + f"/{n}:close", {}); rec["steps"].append([f"POST rounds/{n}:close", st]); assert r["isClosed"], (st, r)
    st, cases = call(origin, "/api/v1/cases"); rec["steps"].append(["GET /api/v1/cases", st])
    ids = [c.get("caseId") for c in (cases if isinstance(cases, list) else cases.get("items", cases.get("cases", [])))]
    rec["caseIds"] = ids
    st, rounds = call(origin, ROUNDS); rec["steps"].append(["GET rounds", st])
    t = datetime.fromisoformat
    rec["rounds"] = [{k: r.get(k) for k in ("roundNo", "draftVersion", "openedUtc", "deadlineUtc", "isClosed", "isAgreedDeadline")} for r in rounds]
    rec["intervalDays"] = [(t(r["deadlineUtc"]) - t(r["openedUtc"])).days for r in rounds]
    st, audit = call(origin, API + "/audit?category=Consultation"); rec["steps"].append(["GET audit", st])
    rec["auditOpen"] = [e.get("after") for e in audit if e.get("action") == "consultation.open"]
    rec["auditActions"] = [e.get("action") for e in audit]
finally:
    p.terminate()
    try: p.wait(timeout=8)
    except subprocess.TimeoutExpired: p.kill(); p.wait()
(OUT.parent / "prep-record.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2))
print(json.dumps(rec, ensure_ascii=False, indent=2))
