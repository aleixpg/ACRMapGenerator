"""The GUI's page in a headless Chrome or Edge, without pywebview: loaded as it is, or with a stand-in for the app
behind it (page_app.js) and a script that uses the page."""

import base64
import functools
import hashlib
import http.server
import json
import re
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

import acr_map_generator

WEB = Path(acr_map_generator.__file__).parent / "gui" / "web"
APP = Path(__file__).with_name("page_app.js")
BROWSERS = [
    "google-chrome",
    "chromium",
    "chromium-browser",
    "chrome",
    "msedge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]


def find_browser() -> str | None:
    for b in BROWSERS:
        found = shutil.which(b) or (b if Path(b).is_file() else None)
        if found:
            return found
    return None


class _Page(http.server.SimpleHTTPRequestHandler):
    """The web folder, its index.html with `head` put before the first script."""

    head = ""

    def do_GET(self):  # noqa: N802 - http.server's name
        if self.path.split("?")[0] in ("/", "/index.html"):
            text = (WEB / "index.html").read_text(encoding="utf-8")
            i = text.index("<script src=")
            # the page runs the app's own scripts only (its Content-Security-Policy): these too, by their hash
            own = [
                hashlib.sha256(s.encode("utf-8")).digest()
                for s in re.findall(r"<script>(.*?)</script>", self.head, re.S)
            ]
            hashes = " ".join(f"'sha256-{base64.b64encode(h).decode()}'" for h in own)
            text = text.replace("script-src ", f"script-src {hashes} ", 1)
            i = text.index("<script src=")
            body = (text[:i] + self.head + text[i:]).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()

    def log_message(self, *args):
        pass


def dump(tmp_path: Path, head: str, budget_ms: int = 5000) -> str:
    """The page's DOM once its scripts have run; the test is skipped without a browser."""
    browser = find_browser()
    if browser is None:
        pytest.skip("no Chrome or Edge to load the page in")
    page = type("Page", (_Page,), {"head": head})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(page, directory=str(WEB)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/index.html"
        args = [browser, "--headless=new", "--disable-gpu", "--no-sandbox", f"--user-data-dir={tmp_path}"]
        args += ["--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"]  # no map tiles
        args += [f"--virtual-time-budget={budget_ms}", "--dump-dom", url]
        return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=120).stdout
    finally:
        server.shutdown()


def use(tmp_path: Path, script: str):
    """What `script` returns (the body of an async function), run in the page with page_app.js's two projects behind
    it: `await openProject("A")`, `await pickStage("SS1")`, `app` for what the app holds and the calls it got."""
    run = """
addEventListener("load", async () => {
  const out = document.createElement("pre");
  out.id = "__out";
  try {
    dispatchEvent(new Event("pywebviewready"));
    await wait(500);
    out.textContent = JSON.stringify({ value: await (async () => {%s})() });
  } catch (e) {
    out.textContent = JSON.stringify({ error: String(e.stack || e) });
  }
  document.body.append(out);
});"""
    head = f"<script>{APP.read_text(encoding='utf-8')}</script><script>{run % script}</script>"
    dom = dump(tmp_path, head, 30000)
    found = re.search(r'<pre id="__out">(.*?)</pre>', dom, re.S)
    assert found, "the script did not finish"
    text = found.group(1).replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    answer = json.loads(text)
    assert "error" not in answer, answer["error"]
    return answer.get("value")
