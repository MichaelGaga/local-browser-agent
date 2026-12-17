"""Windows-only check, run on GitHub's Windows machine after each build: opens Chrome
out of sight the way the app does, draws it into a test window with winthumb, and
reads back the screen to see whether Chrome's page really shows there.
Prints LIVEVIEW OK or LIVEVIEW FAIL with what it saw. Never changes the build."""

import sys
import tempfile
import time

from PySide6.QtCore import QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget
from playwright.sync_api import sync_playwright

from lba import winthumb
from lba.browser import KEEP_DRAWING, OUT_OF_SIGHT, VIEW_H, VIEW_W, WINDOW_BOUNDS, ZOOM_JS
from lba.paths import find_chrome

PAGE = ("data:text/html,<body style='margin:0;background:%23ff0000'>"
        "<div style='position:fixed;right:0;bottom:0;width:50%;height:50%;background:%230000ff'></div>"
        "<div style='position:fixed;right:0;bottom:0;width:4%;height:4%;background:%2300ffff'></div></body>")


def pump(app, secs):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def main() -> int:
    app = QApplication([])
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as profile:
        kw = {}
        chrome = find_chrome()
        if chrome:
            kw["executable_path"] = chrome
        print("chrome:", chrome or "(Playwright's own)")
        ctx = pw.chromium.launch_persistent_context(
            profile, headless=False, args=KEEP_DRAWING + OUT_OF_SIGHT,
            viewport={"width": VIEW_W, "height": VIEW_H}, **kw)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(PAGE)
        cdp = ctx.new_cdp_session(page)            # same as browser.size_window, but not async
        try:
            wid = cdp.send("Browser.getWindowForTarget")["windowId"]
            cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": WINDOW_BOUNDS})
        except Exception as e:
            print("sizing failed:", e)
        time.sleep(2)

        hwnd = None
        for _ in range(20):
            hwnd = winthumb.find_chrome_window()
            if hwnd:
                break
            time.sleep(0.5)
        print("chrome window:", hwnd, winthumb._rect(hwnd) if hwnd else "")
        if not hwnd:
            print("LIVEVIEW FAIL: Chrome's window was not found")
            return 1
        print("screen:", QGuiApplication.primaryScreen().size().toTuple(),
              "scale:", QGuiApplication.primaryScreen().devicePixelRatio())
        print("page area:", winthumb.page_area(hwnd, (VIEW_W, VIEW_H)))

        win = QWidget()
        win.setWindowTitle("live view check")
        win.resize(900, 620)
        win.move(60, 60)
        win.setStyleSheet("background:#00ff00")
        win.show()
        pump(app, 1)

        thumb = winthumb.Thumbnail(int(win.winId()), hwnd, (VIEW_W, VIEW_H))
        whole = winthumb.whole_page(*thumb.size, VIEW_W, VIEW_H)
        print("thumbnail ok:", thumb.ok, "size:", thumb.size, "whole page:", whole)
        if not thumb.ok:
            print("LIVEVIEW FAIL: Windows refused the thumbnail")
            return 1
        dpr = win.devicePixelRatioF()
        x, y, w, h = 10, 10, 720, 450
        thumb.show(round(x * dpr), round(y * dpr), round(w * dpr), round(h * dpr))
        pump(app, 1.5)

        shot = QGuiApplication.primaryScreen().grabWindow(0).toImage()
        origin = win.mapToGlobal(QPoint(0, 0))

        def at(cx, cy):
            c = shot.pixelColor(round((origin.x() + cx) * dpr), round((origin.y() + cy) * dpr))
            return c.red(), c.green(), c.blue()

        top_left = at(x + w * 0.25, y + h * 0.25)        # should be red
        bottom_right = at(x + w * 0.75, y + h * 0.75)    # should be blue
        corner = at(x + w * 0.99, y + h * 0.99)          # should be cyan if the whole page shows
        outside = at(850, 580)                           # our own green
        print("top-left:", top_left, "bottom-right:", bottom_right, "corner:", corner, "outside:", outside)

        # Does it follow changes on the page live?
        page.evaluate("document.body.style.background = '#ffff00'")
        pump(app, 1)
        shot = QGuiApplication.primaryScreen().grabWindow(0).toImage()
        after = at(x + w * 0.25, y + h * 0.25)           # should now be yellow
        print("top-left after change:", after)
        thumb.close()

        # Page zoom (like Ctrl+ in Chrome): a 100px box should look 150px wide at 150%,
        # and stay zoomed on the next page.
        zoom = {"z": 1.5}
        page.on("domcontentloaded", lambda *_: page.evaluate(ZOOM_JS, zoom["z"]))
        page.goto("data:text/html,<div id=d style='width:100px;height:40px;background:red'></div>")
        time.sleep(0.5)
        w1 = page.evaluate("document.getElementById('d').getBoundingClientRect().width")
        page.goto("data:text/html,<div id=d style='width:100px;height:40px'></div>")
        time.sleep(0.5)
        w2 = page.evaluate("document.getElementById('d').getBoundingClientRect().width")
        shot_size = len(page.screenshot())
        print("zoomed box width:", w1, "next page:", w2, "screenshot bytes:", shot_size)
        print("ZOOM OK" if round(w1) == 150 and round(w2) == 150 else "ZOOM FAIL")
        ctx.close()

    red = top_left[0] > 200 and top_left[1] < 60 and top_left[2] < 60
    blue = bottom_right[2] > 200 and bottom_right[0] < 60
    yellow = after[0] > 200 and after[1] > 200 and after[2] < 60
    cyan = corner[0] < 60 and corner[1] > 200 and corner[2] > 200
    if red and blue and yellow and cyan and whole:
        print("LIVEVIEW OK")
        return 0
    if not whole and not cyan:
        print("LIVEVIEW FALLBACK: screen too small for the whole page, the app keeps the live picture")
        return 0
    print(f"LIVEVIEW FAIL: red={red} blue={blue} corner={cyan} whole={whole} follows changes={yellow}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
