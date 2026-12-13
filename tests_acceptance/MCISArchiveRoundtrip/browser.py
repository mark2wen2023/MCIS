"""Real Linux sandboxed Chromium, real Vite production pages and two local stores."""
import hashlib
import os
import re
import socket
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from loopback import client, docs, service, stop, with_fixture
from tests.test_track_history import B, CID, request
from tests.test_working_archive_business_sections import TRANSCRIPT


def preview(backend, context):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    web = Path(__file__).resolve().parents[2] / "web"
    if not (web / "dist/index.html").is_file():
        raise RuntimeError("Build the candidate frontend with npm run build first.")
    origin = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        ["node", "node_modules/vite/bin/vite.js", "preview", "--host", "127.0.0.1", "--port", str(port)],
        cwd=web, env={**os.environ, "MCIS_API": str(backend.base_url)},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    context.callback(stop, proc)
    with httpx.Client(base_url=origin, timeout=2, trust_env=False) as conn:
        for _ in range(100):
            try:
                if conn.get("/api/v1/cases").is_success:
                    return origin
            except httpx.TransportError:
                pass
            if proc.poll() is not None:
                break
            time.sleep(.1)
    raise RuntimeError("Production preview or local backend proxy did not start")


def browser_roundtrip(source, target, archive_file):
    from playwright.sync_api import expect, sync_playwright
    chrome = os.environ.get("MCIS_BROWSER_BIN")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chrome, chromium_sandbox=True)
        ctx = browser.new_context(accept_downloads=True, service_workers="block")
        page = ctx.new_page()
        page_errors = []
        external = []
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        page.on("request", lambda req: external.append(req.url) if urlsplit(req.url).scheme in {"http", "https"} and
                not any(req.url.startswith(origin + "/") for origin in (source, target)) else None)
        page.goto(source + "/#/lobby")
        page.locator('[title="X-MCIS-Role"]').select_option("LeadInvestigator")
        with page.expect_download() as dl:
            page.get_by_role("button", name="导出案件包：Synthetic", exact=True).click()
        dl.value.save_as(archive_file)
        sha = hashlib.sha256(archive_file.read_bytes()).hexdigest()

        page.goto(target + "/#/lobby")
        page.locator('[title="X-MCIS-Role"]').select_option("LeadInvestigator")
        expect(page.get_by_text("暂无案件。当前没有可进入的案件。")).to_be_visible()
        page.get_by_role("button", name="选择基础资料包", exact=True).click()
        page.get_by_label("基础资料 .mcase 文件").set_input_files(archive_file)
        with page.expect_response(lambda res: res.url.endswith("/intakes:preview")) as pre:
            page.get_by_role("button", name="上传并预览基础资料", exact=True).click()
        assert pre.value.status == 200 and pre.value.json()["sourceSha256"] == sha
        page.get_by_role("checkbox", name="我已核对案号", exact=False).check()
        with page.expect_response(lambda res: res.url.endswith("/intakes:commit")) as commit:
            page.get_by_role("button", name="确认首次导入", exact=True).click()
        assert commit.value.status == 200 and commit.value.json()["caseId"] == CID
        expect(page.get_by_role("heading", name="已核验服务端导入回执")).to_be_visible()
        page.get_by_role("link", name="进入导入案件", exact=True).click()
        expect(page).to_have_url(re.compile(r"/#/evidence\?case=" + re.escape(CID) + r"(?:&|$)"))
        assert not external and not page_errors, (len(external), len(page_errors))
        print("Sandboxed Chromium", browser.version, "| archive digest:", sha)
        ctx.close()
        browser.close()


def run(proxy_only=False):
    with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
        root = Path(td)
        _, expected, rpt, original, rid = with_fixture(root / "source")
        a = service(root / "source", stack)
        b = service(root / "target", stack)
        src, dst = preview(a, stack), preview(b, stack)
        with httpx.Client(trust_env=False) as c:
            headers = {"X-MCIS-Role": "LeadInvestigator"}
            assert c.get(src + "/api/v1/cases", headers=headers).json()[0]["caseId"] == CID
            assert c.get(dst + "/api/v1/cases", headers=headers).json() == []
            assert all("text/html" in c.get(url + "/").headers["content-type"] for url in (src, dst))
        if proxy_only:
            print("Proxy preflight only: two real frontends, source scoped, destination empty; no browser run.")
            return
        browser_roundtrip(src, dst, root / "run.mcase")
        assert request(b, "get", B + "/audit:verify").json()["valid"]
        assert request(b, "get", B + "/reports/" + rpt).json()["reportId"] == rpt
        assert request(b, "get", B + "/archive-history/evidence/" + original + "/content").content == TRANSCRIPT
        assert request(b, "get", B + "/archive-history/provenance/interview/" + rid).json()["provenance"]["changedSinceImport"] is False
        with client(root / "target") as checked:
            assert docs(checked) == expected
        print("Six restored document collections match; report, audit and transcript verified.")


if __name__ == "__main__":
    import sys
    run(proxy_only="--proxy-only" in sys.argv)
