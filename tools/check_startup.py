"""Starts the app's browser part many times, each in a fresh process, and counts how often it fails to load.

The agent's libraries load while the window and the model check are already running, and once in a
while they tripped over each other ("The browser didn't open: cannot import name ..."). One start
says little about a clash like that, so this does many. Chrome itself isn't opened.
    python tools/check_startup.py 60"""

import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def one() -> int:
    """One start, the way app.main does it, up to the moment Chrome would open."""
    sys.path.insert(0, str(ROOT))
    from http.server import ThreadingHTTPServer

    from tools import screens
    srv = ThreadingHTTPServer(("127.0.0.1", 0), screens.Model)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    screens.seed(srv.server_port)
    from lba import browser
    done, bad = threading.Event(), []
    real = browser.make_env

    def loads(cfg):
        try:
            real(cfg)
        except BaseException:
            bad.append(traceback.format_exc())
        done.set()
        raise RuntimeError("stop before Chrome")
    browser.make_env = loads
    from PySide6.QtWidgets import QApplication

    from lba.ui.main_window import MainWindow
    app = QApplication([])
    w = MainWindow()
    w.show()
    end = time.time() + 90
    while time.time() < end and not (done.is_set() and w.state == "ready"):
        app.processEvents()
        time.sleep(0.01)
    print("".join(bad) or ("LOADED" if done.is_set() else "NEVER LOADED"), flush=True)
    os._exit(1 if bad or not done.is_set() else 0)


def main() -> int:
    if sys.argv[-1] == "one":
        return one()
    times = int(sys.argv[1])

    def start(_):
        env = {**os.environ, "LBA_HOME": tempfile.mkdtemp(), "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"}
        p = subprocess.run([sys.executable, __file__, "100", "one"], env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=150)
        return p.returncode, p.stdout + p.stderr
    t = time.time()
    with ThreadPoolExecutor(4) as pool:
        ran = list(pool.map(start, range(times)))
    fails = [out for code, out in ran if code]
    for out in fails[:2]:
        print(out[-6000:])
    print(f"CHECK {'FAIL' if fails else 'OK  '} {times - len(fails)} of {times} starts loaded, {time.time() - t:.0f} sec")
    return bool(fails)


if __name__ == "__main__":
    sys.exit(main())
