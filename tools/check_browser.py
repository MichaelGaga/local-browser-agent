"""Windows check with the real Chrome: the things that go wrong around the browser, on small pages of our own.

A sign-in pop-up that closes itself, a link that opens a new tab, a double-click, a password typed while
recording, a start page that isn't there, a second copy of the app, and Chrome being closed under a job.
Prints CHECK OK / CHECK FAIL lines and fails if any did."""

import asyncio
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("LBA_HOME", tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lba import winthumb  # noqa: E402
from lba.browser import BrowserSession, wait_open  # noqa: E402
from lba.config import Config  # noqa: E402
from lba.paths import chrome_profile_dir  # noqa: E402
from lba.recorder import KINDS  # noqa: E402

BIG = "position:absolute;left:100px;width:400px;height:60px;font-size:20px;"
PAGES = {
    "/": f"""<title>Shop</title><h3 id=who>Not signed in</h3>
<button style="{BIG}top:100px" onclick="window.open('/signin','s','width=600,height=500')">Continue with Pretend</button>
<a style="{BIG}top:200px" href="/other" target="_blank" rel="noopener">Other page in a new tab</a>
<div style="{BIG}top:300px;background:#ddd" ondblclick="this.textContent='doubled'">Double-click me</div>""",
    "/signin": f"""<title>Sign in</title><button style="{BIG}top:100px"
 onclick="opener.document.getElementById('who').textContent='Signed in as Mike'; window.close()">Yes, it's me</button>""",
    "/other": "<title>Other</title>Another page",
    "/form": f"""<title>Form</title><input style="{BIG}top:100px" placeholder="Email">
<input type=password style="{BIG}top:200px" placeholder="Password"><input autocomplete="cc-number" style="{BIG}top:300px">""",
}
fails = []


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        out = ("<!doctype html><meta charset=utf-8>" + PAGES.get(self.path, "")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def check(what: str, ok, saw="") -> None:
    print(f"CHECK {'OK  ' if ok else 'FAIL'} {what}" + (f"  (saw: {saw})" if saw and not ok else ""), flush=True)
    if not ok:
        fails.append(what)


def wait(ready, secs=12):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            if ready():
                return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


def on_screen() -> list:
    """Chrome windows a person would see: none, since the app draws the page itself."""
    seen = []

    def each(hwnd, _):
        if winthumb.user32.IsWindowVisible(hwnd) and winthumb._class(hwnd).startswith("Chrome_Widget"):
            left, top, right, bottom = winthumb._rect(hwnd)
            if right > 0 and bottom > 0 and right - left > 20 and \
                    "chrom" in winthumb._exe(hwnd).lower():
                seen.append((left, top, right, bottom))
        return True
    winthumb.user32.EnumWindows(winthumb.ENUM_PROC(each), None)
    return seen


def main() -> int:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    here = f"localhost:{srv.server_port}"
    said = []
    s = BrowserSession(Config(start_page="no-such-page.invalid", direct_view=False), on_failed=said.append)
    s.start()
    s.go_to(here + "/other")                          # typed before it's open
    check("opens even when the start page isn't there", wait_open(s, 90), s.error)

    def title():
        return s.submit(s.env._page.title()).result(8)
    check("an address typed while it opens isn't lost", wait(lambda: title() == "Other"))

    def text(css):
        return s.submit(s.env._page.locator(css).text_content(timeout=3000)).result(8)

    def click(x, y, clicks=1):
        w, h = s.feed.page_size
        for n in range(1, clicks + 1):
            s.mouse("press", x / w, y / h, clicks=n)
            s.mouse("release", x / w, y / h)
        time.sleep(0.4)

    def on_page(want):
        ok = wait(lambda: title() == want and s.feed.page is s.env._page)
        time.sleep(0.8)
        return ok

    s.go_to(here)
    check("localhost addresses open, not a search", on_page("Shop"))
    click(300, 330, clicks=2)
    check("a double-click is a double-click", wait(lambda: text("div") == "doubled", 4), text("div"))
    click(300, 130)
    check("a sign-in pop-up shows in the app", on_page("Sign in"))
    click(300, 130)
    check("it closes itself and the page behind it is back, signed in",
          on_page("Shop") and text("#who") == "Signed in as Mike", s.env._page.url)
    click(300, 230)
    check("a link to a new tab shows the new tab", on_page("Other"))
    check("and only one tab is left open", wait(lambda: len(s.env._context.pages) == 1, 4),
          [p.url for p in s.env._context.pages])

    s.go_to(here + "/form")
    on_page("Form")
    seen, secrets = [], []
    s.start_recording(seen.append, lambda: secrets.append(1)).result(20)
    for y, words in ((130, "mike@example.com"), (230, "hunter2"), (330, "4111 1111")):
        click(300, y)
        s.type_text(words)
        time.sleep(0.5)
    acts = s.stop_recording().result(20)
    typed = [a.value for a in acts if a.kind == "type"]
    check("recording keeps what you type but never a password or card number",
          typed == ["mike@example.com"] and len(secrets) >= 2 and all(a.kind in KINDS for a in acts), typed)

    two = BrowserSession(Config(start_page="about:blank", direct_view=False))
    two.start()
    wait_open(two, 60)
    check("a second copy of the app says the first is open", "already open in another copy" in two.error, two.error)
    two.close()
    check("and the first copy still works, undisturbed",
          wait(lambda: title() == "Form") and len(s.env._context.pages) == 1)

    ended = []

    async def job():
        try:
            await asyncio.sleep(120)
        except asyncio.CancelledError:
            ended.append(s.error)
            raise
    s.submit(job())
    time.sleep(0.5)
    profile = str(chrome_profile_dir()).replace("\\", "\\\\")
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"name='chrome.exe'\" | Where-Object { $_.CommandLine -match '"
                    + profile.replace("\\", "\\") + "' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -EA 0 }"],
                   check=False, timeout=60)
    check("when Chrome is closed the app is told", wait(lambda: said and "was closed" in said[0], 15), said)
    s.close()
    check("a job that was running ends, and says why", ended and "was closed" in ended[0], ended)
    check("and the browser's thread is done", not s._thread.is_alive())
    again = BrowserSession(Config(start_page=here, direct_view=False))
    again.start()
    check("the browser opens again afterwards", wait_open(again, 60), again.error)
    time.sleep(6)                                     # long enough for a "Restore pages?" to come up
    check("and nothing of Chrome's lands on the screen", not on_screen(), on_screen())
    again.close()
    print("BROWSER", "FAIL" if fails else "OK", flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
