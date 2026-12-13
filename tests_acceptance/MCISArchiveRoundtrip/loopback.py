import hashlib, io, json, os, socket, subprocess, sys, tempfile, time, zipfile
from pathlib import Path

import httpx
from tests.test_working_archive_business_sections import B, CID, CSV, TRANSCRIPT, docs, populate
from tests.test_track_history import client, request, restore, setup

def service(root, context):
    port = socket.socket()
    port.bind(("127.0.0.1",0))
    n = port.getsockname()[1]
    port.close()
    env = {**os.environ, "MCIS_DB_URL":f"sqlite:///{root}/mcis.db", "MCIS_DATA_DIR":str(root),
           "MCIS_SEED_DEMO":"0", "MCIS_PORT":str(n)}
    pr = subprocess.Popen([sys.executable, "-m", "mcis_service"], env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    context.callback(stop, pr)
    sess = context.enter_context(httpx.Client(base_url=f"http://127.0.0.1:{n}",timeout=15,trust_env=False))
    for _ in range(100):
        try:
            if sess.get("/api/v1/cases",headers={"X-MCIS-Role":"LeadInvestigator"}).is_success:
                return sess
        except httpx.TransportError:
            pass
        if pr.poll() is not None:
            raise RuntimeError(f"uvicorn exited {pr.returncode}")
        time.sleep(.1)
    raise RuntimeError("uvicorn was not ready")

def stop(pr):
    pr.terminate()
    pr.wait(timeout=10)

def with_fixture(root):
    with client(root) as fixture:
        track = request(fixture, "post", B + "/track-imports:commit", setup(fixture)).json()
        original, rid = populate(fixture,track["sourceEvidenceId"])
        report = request(fixture, "post", B+"/reports", {"templateId":"imo-cic","lang":"bilingual"},201).json()
        return track, docs(fixture), report["reportId"], original, rid

from contextlib import ExitStack
if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        a,b=Path(temp)/"a",Path(temp)/"b"
        track, expected, rpt, original, rid = with_fixture(a)
        with ExitStack() as context:
            source, destination = service(a,context), service(b,context)
            assert request(destination,"get","/api/v1/cases").json()==[]
            output_path = B + "/reports/" + rpt + "/output-bundle"
            digest = request(source, "get", output_path + ":preview").json()["reportDocumentSha256"]
            output = request(source, "post", output_path, {
                "format": "docx", "lang": "zh", "expectedReportDigest": digest})
            assert hashlib.sha256(output.content).hexdigest() == output.headers["x-sha256"]
            with zipfile.ZipFile(io.BytesIO(output.content)) as z:
                assert z.read("report.docx").startswith(b"PK")
                exported_audit = json.loads(z.read("audit.json"))
            raw=request(source,"get",B+"/export").content
            assert restore(destination,raw)["caseId"]==CID
            assert request(destination,"get",B+"/reports/"+rpt).json()["reportId"]==rpt
            assert request(destination,"get",B+"/audit:verify").json()["valid"] is True
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                history = json.loads(z.read("working-records/backup.v1.json"))
                assert any(row["doc"] == exported_audit["snapshot"]["doc"] for row in history["reportSnapshots"])
            transcript = request(destination, "get", B + "/archive-history/evidence/" + original + "/content")
            assert transcript.content == TRANSCRIPT
            assert transcript.headers["x-sha256"] == hashlib.sha256(TRANSCRIPT).hexdigest()
            provenance = request(destination, "get", B + "/archive-history/provenance/interview/" + rid).json()["provenance"]
            assert provenance["changedSinceImport"] is False
            hp=B+"/archive-history/track-imports/"+track["previewDigest"]
            assert request(destination,"get",hp+"/source").content==CSV.encode()
            assert request(destination,"get",B+"/track-imports/"+track["previewDigest"],status=409).json()["code"]=="ARCHIVE_HISTORY_ONLY"
            print("Actual Linux loopback: export, preview, commit, reopen, Chinese DOCX export receipt, report, audit, original transcript and CSV, historical receipt verified.")
        with client(b) as check:
            assert docs(check)==expected
            print("Document equality: "+str({k:len(v) for k,v in expected.items()}))
