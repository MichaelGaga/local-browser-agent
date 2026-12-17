"""Windows check, run on GitHub after each build: teach by showing through the app's own browser.

Opens the app's browser the way the app does (its own Chrome profile), "clicks and types" the
way your clicks in the left pane reach the page, records that, then replays it with a new word.
Prints RECORDER OK or RECORDER FAIL with what it saw. Never changes the build."""

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("LBA_HOME", tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lba import recorder  # noqa: E402
from lba.browser import BrowserSession, wait_open  # noqa: E402
from lba.config import Config  # noqa: E402

PAGE = """<!doctype html><html><body style="margin:0;font:20px sans-serif">
<input id="q" placeholder="Search" style="position:absolute;left:100px;top:100px;width:300px;height:40px">
<button id="go" style="position:absolute;left:450px;top:100px;width:120px;height:40px"
 onclick="document.getElementById('out').textContent='Searched: '+document.getElementById('q').value">Go</button>
<div id="out" style="position:absolute;left:100px;top:200px"></div></body></html>"""


def main() -> int:
    path = Path(tempfile.mkdtemp()) / "check.html"
    path.write_text(PAGE, encoding="utf-8")
    cfg = Config(start_page=path.as_uri(), direct_view=False)
    s = BrowserSession(cfg)
    s.start()
    if not wait_open(s, 90):
        print("RECORDER FAIL: the browser didn't open:", s.error)
        return 1
    try:
        page = s.env._page
        s.submit(page.goto(path.as_uri())).result(30)
        time.sleep(1)
        seen = []
        s.take_control("")
        s.start_recording(seen.append).result(30)
        time.sleep(0.5)
        w, h = s.feed.page_size

        def click(x, y):                       # the way a click in the left pane reaches the page
            s.mouse("press", x / w, y / h)
            s.mouse("release", x / w, y / h)
            time.sleep(0.4)
        click(250, 120)
        s.type_text("blue shoes")
        time.sleep(0.6)
        click(510, 120)
        time.sleep(1)
        acts = s.stop_recording().result(30)
        for a in acts:
            print("recorded:", a.words(), {k: v for k, v in a.target.items() if k in ("id", "text", "tag")})
        rec = recorder.Recording("check", acts)
        made = rec.make_blank("blue", "word1", "Colour?")
        before = s.submit(page.locator("#out").text_content()).result(10)
        s.submit(page.goto("about:blank")).result(10)
        s.submit(recorder.replay(s.env, rec, {"word1": "red"})).result(60)
        after = s.submit(page.locator("#out").text_content()).result(10)
        print("live steps seen:", len(seen), "| fill-in made:", made, "| recorded page said:", before,
              "| replay page says:", after)
        kinds = [a.kind for a in acts]
        if kinds == ["open", "click", "type", "click"] and made and after == "Searched: red shoes":
            print("RECORDER OK")
            return 0
        print("RECORDER FAIL: steps", kinds)
        return 1
    except Exception as e:
        print("RECORDER FAIL:", type(e).__name__, e)
        return 1
    finally:
        s.close()


if __name__ == "__main__":
    sys.exit(main())
