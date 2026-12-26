"""Starts the app. `--selftest` checks a built exe has everything, then exits."""

import logging
import logging.handlers
import os
import sys

from .paths import browsers_dir, log_path, resource


def _prepare_env():
    # The agent's Chromium lives in the app's own folder, not the system one.
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers_dir())
    keep = logging.handlers.RotatingFileHandler(log_path(), maxBytes=5_000_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(handlers=[keep], level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")


def selftest() -> int:
    _prepare_env()
    from fara.agents.fara.fara15_agent import Fara15Agent  # noqa: F401
    from fara.environments.playwright import PlaywrightEnvironment  # noqa: F401
    from playwright._impl._driver import compute_driver_executable
    node, cli = compute_driver_executable()
    assert os.path.exists(node) and os.path.exists(cli), "Playwright driver missing"
    assert resource("icon.png").exists(), "icon missing"
    for name in ("fonts/Inter-Regular.otf", "fonts/Overpass-Bold.ttf", "chevron-down.png", "tick.png"):
        assert resource(name).exists(), f"{name} missing"
    from .about import VERSION
    from .ui.main_window import MainWindow  # noqa: F401 - the whole window must import too
    from . import control
    control.install()                          # the take-control hooks fit this Fara version
    print(f"SELFTEST OK {VERSION}")
    return 0


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    _prepare_env()
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from .about import APP_NAME
    from .ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(str(resource("icon.png"))))
    win = MainWindow()
    win.showMaximized()
    return app.exec()
