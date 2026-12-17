"""Windows-only probe on GitHub's machine: can Chrome's out-of-sight window be made big
enough for the whole 1440x900 page when the screen is smaller? Prints what it sees.
Information only."""

import ctypes
import tempfile
import time

from playwright.sync_api import sync_playwright

from lba import winthumb
from lba.browser import KEEP_DRAWING, OUT_OF_SIGHT, VIEW_H, VIEW_W
from lba.paths import find_chrome

u32 = ctypes.WinDLL("user32")
u32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                             ctypes.c_int, ctypes.c_int, ctypes.c_uint]


def report(tag, hwnd, page):
    shot = page.screenshot()
    from PIL import Image
    import io
    print(f"[{tag}] window {winthumb._rect(hwnd)} page area {winthumb.page_area(hwnd)} "
          f"screenshot {Image.open(io.BytesIO(shot)).size} "
          f"inner {page.evaluate('[innerWidth, innerHeight, devicePixelRatio]')}")


with sync_playwright() as pw, tempfile.TemporaryDirectory() as prof:
    print("screen", u32.GetSystemMetrics(0), u32.GetSystemMetrics(1),
          "max track", u32.GetSystemMetrics(59), u32.GetSystemMetrics(60))
    ctx = pw.chromium.launch_persistent_context(
        prof, headless=False, args=KEEP_DRAWING + OUT_OF_SIGHT, executable_path=find_chrome() or None,
        viewport={"width": VIEW_W, "height": VIEW_H})
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto("data:text/html,<body style='background:red'>hi</body>")
    time.sleep(2)
    hwnd = winthumb.find_chrome_window()
    report("start", hwnd, page)

    cdp = ctx.new_cdp_session(page)
    try:
        wid = cdp.send("Browser.getWindowForTarget")["windowId"]
        cdp.send("Browser.setWindowBounds", {"windowId": wid,
                 "bounds": {"left": -32000, "top": -32000, "width": 1460, "height": 1060}})
        time.sleep(1)
        report("cdp bounds", hwnd, page)
    except Exception as e:
        print("cdp bounds failed:", e)

    ok = u32.SetWindowPos(hwnd, None, -32000, -32000, 1460, 1060, 0x0004 | 0x0010)
    time.sleep(1)
    print("SetWindowPos returned", ok)
    report("setwindowpos", hwnd, page)

    try:
        cdp.send("Emulation.setDeviceMetricsOverride",
                 {"width": VIEW_W, "height": VIEW_H, "deviceScaleFactor": 1, "mobile": False, "scale": 0.6})
        time.sleep(1)
        report("scale 0.6", hwnd, page)
        page.goto("data:text/html,<body style='background:blue'>next</body>")
        time.sleep(1)
        report("scale after navigation", hwnd, page)
    except Exception as e:
        print("scale failed:", e)
    ctx.close()
