"""The update bar: says when a newer version is ready and installs it when Update now is pressed."""
from __future__ import annotations

import sys
import threading
from typing import Callable

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from .. import updater
from ..about import VERSION as CURRENT

WORDS = {
    "looking": "Looking for a newer {app}…",
    "ready": "{app} {new} is ready. You have {old}.",
    "newest": "You have the newest {app} ({old}).",
    "offline": "Couldn't reach GitHub just now. Check your internet and try again.",
    "busy": "Let the running job finish first, then press Update now.",
    "downloading": "Downloading {app} {new}…  {pct}%",
    "installing": "Installing the update. {app} will open again in a moment…",
    "failed": "The update didn't finish. {why}",
    "now": "Update now", "later": "Later", "close": "Close", "again": "Try again",
}


class _Signals(QObject):
    checked = Signal(object, bool)
    progress = Signal(int)
    ready = Signal(object)
    failed = Signal(str)


class UpdateBar(QFrame):
    """Hidden until there is something to say. Checks quietly once, shortly after the app opens."""

    def __init__(self, window: QWidget, is_busy: Callable[[], bool] = lambda: False,
                 words: Callable[[], dict] = lambda: WORDS):
        super().__init__(window)
        self.window_, self.is_busy, self.words = window, is_busy, words
        self.release, self.checking, self.updating = None, False, False
        self.setObjectName("updateBar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 8, 10, 8)
        row.setSpacing(12)
        self.msg = QLabel()
        self.msg.setObjectName("updateMsg")
        self.msg.setWordWrap(True)
        self.later = QPushButton()
        self.go = QPushButton()
        self.go.setObjectName("primary")
        self.later.clicked.connect(self.hide)
        self.go.clicked.connect(self.update_now)
        for b in (self.later, self.go):
            b.setCursor(Qt.PointingHandCursor)
        row.addWidget(self.msg, 1)
        row.addWidget(self.later)
        row.addWidget(self.go)
        self.hide()
        self.sig = _Signals(self)
        self.sig.checked.connect(self.on_checked)
        self.sig.progress.connect(lambda pct: self.msg.setText(self._say("downloading", pct=pct)))
        self.sig.ready.connect(self.on_ready)
        self.sig.failed.connect(self.on_failed)
        if getattr(sys, "frozen", False) and "--selftest" not in sys.argv:
            QTimer.singleShot(2500, lambda: self.check(quiet=True))

    def _say(self, key: str, **more) -> str:
        new = self.release.version if self.release else ""
        return self.words()[key].format(app=updater.APP, old=CURRENT.split(" ")[0], new=new, **more)

    def say(self, text: str, go: str = "", later: str = "close") -> None:
        self.msg.setText(text)
        self.go.setVisible(bool(go))
        self.go.setText(self.words()[go] if go else "")
        self.later.setText(self.words()[later])
        self.go.setEnabled(True)
        self.later.setEnabled(True)
        self.show()

    # -- looking for a newer version ------------------------------------------------------------
    def check(self, quiet: bool = False) -> None:
        if self.checking or self.updating:
            return
        self.checking = True
        if not quiet:
            self.say(self._say("looking"))
        threading.Thread(target=lambda: self.sig.checked.emit(updater.check(), quiet), daemon=True).start()

    def on_checked(self, rel, quiet: bool) -> None:
        self.checking = False
        self.release = rel
        if rel and updater.is_newer(rel.version):
            self.say(self._say("ready"), "now", "later")
            if "--press-update" in sys.argv:      # the build's own test presses the button this way
                self.go.click()
        elif not quiet:
            self.say(self._say("newest" if rel else "offline"))

    # -- installing it --------------------------------------------------------------------------
    def update_now(self) -> None:
        rel = self.release
        if rel is None or self.updating:
            return
        if self.is_busy():
            self.say(self.words()["busy"], "now", "later")
            return
        if not updater.can_update():
            QDesktopServices.openUrl(QUrl(rel.page))
            return
        self.updating = True
        self.go.setEnabled(False)
        self.later.setEnabled(False)
        self.msg.setText(self._say("downloading", pct=0))

        def work():
            try:
                self.sig.ready.emit(updater.prepare(rel, self.sig.progress.emit))
            except Exception as exc:  # noqa: BLE001 - shown in the bar
                self.sig.failed.emit(str(exc))
        threading.Thread(target=work, daemon=True).start()

    def on_ready(self, script) -> None:
        self.updating = False
        if self.is_busy():                       # a job was started while it downloaded
            self.say(self.words()["busy"], "now", "later")
            return
        self.msg.setText(self._say("installing"))
        QTimer.singleShot(700, lambda: self._finish(script))

    def _finish(self, script) -> None:
        if not self.window_.close():             # the app has something to save first
            self.say(self._say("ready"), "now", "later")
            return
        try:
            updater.launch(script)
        except OSError as exc:
            self.window_.show()
            self.on_failed(str(exc))
            return
        QApplication.instance().quit()

    def on_failed(self, why: str) -> None:
        self.updating = False
        self.say(self._say("failed", why=why), "again", "later")
