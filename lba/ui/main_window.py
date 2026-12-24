"""The app window: type a job, press Run, watch each step, get the answer."""

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QSizePolicy, QSplitter, QVBoxLayout, QWidget)

from ..about import APP_NAME, VERSION
from ..browser import VIEW_H, VIEW_W, ZOOMS, BrowserSession
from ..config import MODELS, OLLAMA_AGENT_NAME, OLLAMA_PULL_NAME, Config
from ..paths import log_path, resource, runs_dir
from ..runner import JobRunner, Step
from .. import batch, quick_jobs, recorder, remote, winthumb
from ..replayer import Replay
from ..remote import RemoteError, RemoteServer
from ..server import LlamaServer, ServerError
from ..setup_steps import SetupError, everything_ready, gpu_info, run_all
from . import keys, theme
from .answer_window import FINAL_NAME, AnswerWindow
from .guide import Guide, GuideStep
from .update_bar import UpdateBar

log = logging.getLogger(__name__)


def took_words(secs: float) -> str:
    """How long a job took, the way you'd say it: 42 sec, 3 min 5 sec, 1 hr 2 min."""
    secs = max(0, round(secs))
    if secs < 60:
        return f"{secs} sec"
    m, s = divmod(secs, 60)
    if m < 60:
        return f"{m} min {s} sec" if s else f"{m} min"
    h, m = divmod(m, 60)
    return f"{h} hr {m} min" if m else f"{h} hr"

# Who drives the browser: (colour, words in the bar above it)
DRIVER = {"idle": (theme.MUTED, "Your browser. Sign in to sites here once and the agent can use them."),
          "agent": (theme.BLUE, "The agent is driving. Click the page or press Take control to step in."),
          "you": (theme.GREEN, "You're driving. The agent waits. Press Hand back when you're done."),
          "turn": (theme.AMBER, "Your turn: {why}. Do it in the browser below, then press Hand back.")}

PILL = {"setup": (theme.AMBER, "Setting up"), "loading": (theme.AMBER, "Loading model"),
        "ready": (theme.GREEN, "Ready"), "working": (theme.BLUE, "Working"),
        "error": (theme.RED, "Needs attention")}


class Bridge(QObject):
    """Carries messages from worker threads to the window."""
    setup_progress = Signal(float, str)
    setup_done = Signal(str)          # "" = ok, else the error to show
    server_status = Signal(str)
    server_ready = Signal(object)      # GB the model uses, or None if unknown
    server_failed = Signal(str)
    step = Signal(object)
    frame = Signal(bytes)             # a live picture of the browser
    driver = Signal(str, str)         # who drives now ("idle", "agent", "you"), and why
    turn = Signal(str)                # the page needs you (e.g. a "prove you're human" check)
    url = Signal(str)
    browser_failed = Signal(str)
    question = Signal(str)
    job_done = Signal(str, object)
    job_failed = Signal(str, object)
    recorded = Signal(object)          # one step written down while you record
    recording_done = Signal(object)    # the list of steps, when you press Stop recording


STRIP = 36                    # room above Chrome for the "who's driving" tag


class LiveView(QWidget):
    """The browser, painted to fit whatever room the window gives it, and clickable.
    Your mouse and keys go to the page. It never asks for more room, so the window
    can't grow by itself."""

    def __init__(self):
        super().__init__()
        self.image: Optional[QImage] = None
        self.message = "The browser opens here once setup is done"
        self.live = False             # False while you're looking at an older step's picture
        self.driver = "idle"
        self.session: Optional[BrowserSession] = None
        self.on_touch = lambda: None  # called when you click or type in the page
        self.covered = lambda: False  # True while a guide bubble sits over the pane
        self.on_zoom = lambda step: None   # Ctrl+scroll / Ctrl+plus/minus/0: +1, -1, 0 = 100%
        self._img_rect = QRect()
        self._last_move = 0.0
        self.thumb: Optional[winthumb.Thumbnail] = None    # Chrome itself, drawn by Windows
        self._thumb_timer = QTimer(self)
        self._thumb_timer.setInterval(400)
        self._thumb_timer.timeout.connect(self._refresh_thumb)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumSize(320, 200)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)

    # ---- Chrome itself in the pane (Windows) ----

    def attach_thumb(self, thumb: "winthumb.Thumbnail") -> None:
        self.detach_thumb()
        self.thumb = thumb
        self._thumb_timer.start()
        self.update()

    def detach_thumb(self) -> None:
        if self.thumb:
            self.thumb.close()
        self.thumb = None
        self._thumb_timer.stop()
        self.update()

    @property
    def direct(self) -> bool:
        """True while the pane shows Chrome itself rather than a picture."""
        return bool(self.thumb and self.thumb.ok and self.live and self.thumb.size[0]
                    and not self.covered())

    def _refresh_thumb(self):
        if self.thumb:
            self.thumb.refresh_source()
            self.update()      # also catches a guide bubble opening or closing over the pane

    def moveEvent(self, e):
        self.update()          # the pane moved inside the window: move Chrome with it
        super().moveEvent(e)

    def hideEvent(self, e):
        if self.thumb:
            self.thumb.hide()
        super().hideEvent(e)

    def _paint_direct(self, p: QPainter, r: QRect) -> None:
        """Windows draws Chrome on top of this spot, so the tag goes in a strip above it."""
        self._paint_tag(p, 12, (STRIP - 24) // 2)
        sw, sh = self.thumb.size
        x, y, w, h = winthumb.fit(sw, sh, r.width(), r.height() - STRIP)
        y += STRIP
        self._img_rect = QRect(x, y, w, h)
        at = self.mapTo(self.window(), QPoint(x, y))
        dpr = self.devicePixelRatioF()
        self.thumb.show(round(at.x() * dpr), round(at.y() * dpr), round(w * dpr), round(h * dpr))

    def show_bytes(self, data: bytes, live: bool) -> None:
        if live and self.thumb and self.thumb.ok and self.thumb.size[0]:
            if not self.live:
                self.live = True
                self.update()
            return             # Windows is already drawing Chrome itself here
        img = QImage.fromData(data)
        if not img.isNull():
            self.image, self.live = img, live
            self.update()

    def show_file(self, path: str) -> None:
        img = QImage(path)
        if not img.isNull():
            self.image, self.live = img, False
            self.update()

    def show_message(self, text: str) -> None:
        self.image, self.message, self.live = None, text, False
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect()
        frame = QPainterPath()
        frame.addRoundedRect(r.adjusted(0, 0, -1, -1), 12, 12)
        p.setClipPath(frame)
        p.fillRect(r, QColor("#0E1117"))
        if self.direct:
            self._paint_direct(p, r)
            return
        if self.thumb:
            self.thumb.hide()
        if self.image is None:
            self._img_rect = QRect()
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.font(13))
            p.drawText(r.adjusted(30, 0, -30, 0), Qt.AlignCenter | Qt.TextWordWrap, self.message)
            return
        img = self.image.scaled(r.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        x, y = (r.width() - img.width()) // 2, (r.height() - img.height()) // 2
        self._img_rect = QRect(x, y, img.width(), img.height())
        p.drawImage(x, y, img)
        self._paint_tag(p, x + 12, y + 12)

    def _tag(self):
        if not self.live:
            return "STEP PICTURE", QColor(theme.FAINT)
        if self.driver == "agent":
            return "AGENT DRIVING", QColor(theme.ACCENT)
        if self.driver == "you":
            return "YOU'RE DRIVING", QColor("#10B981")
        return "YOUR BROWSER", QColor("#3A4152")

    def _paint_tag(self, p: QPainter, x: int, y: int) -> None:
        tag, color = self._tag()
        p.setFont(theme.font(10, QFont.Bold))
        w = p.fontMetrics().horizontalAdvance(tag) + 30
        pill = QRect(x, y, w, 24)
        p.setPen(Qt.NoPen)
        color.setAlpha(235)
        p.setBrush(color)
        p.drawRoundedRect(pill, 12, 12)
        p.setBrush(QColor("white"))
        p.drawEllipse(pill.x() + 10, pill.y() + 9, 6, 6)
        p.setPen(QColor("white"))
        p.drawText(pill.adjusted(14, 0, 0, 0), Qt.AlignCenter, tag)

    # ---- your mouse and keys go to the page ----

    def _spot(self, pos):
        r = self._img_rect
        if r.isEmpty() or not self.live or self.session is None:
            return None
        u, v = (pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height()
        if not (0 <= u <= 1 and 0 <= v <= 1):
            return None
        return u, v

    @staticmethod
    def _button(b) -> str:
        return {Qt.LeftButton: "left", Qt.RightButton: "right", Qt.MiddleButton: "middle"}.get(b, "none")

    def _mouse(self, kind, e, clicks=1):
        spot = self._spot(e.position())
        if spot is None:
            return False
        if kind == "press":
            self.setFocus()
            self.on_touch()
        self.session.mouse(kind, spot[0], spot[1], self._button(e.button()), clicks,
                           keys.modifiers(e.modifiers()))
        return True

    def mousePressEvent(self, e):
        if not self._mouse("press", e):
            super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if not self._mouse("press", e, clicks=2):
            super().mouseDoubleClickEvent(e)

    def mouseReleaseEvent(self, e):
        if not self._mouse("release", e, clicks=1):
            super().mouseReleaseEvent(e)

    def mouseMoveEvent(self, e):
        now = time.monotonic()
        if e.buttons() == Qt.NoButton and now - self._last_move < 0.016:
            return
        self._last_move = now
        self._mouse("move", e)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:      # Ctrl+scroll zooms, like in Chrome
            dy = e.angleDelta().y()
            if dy:
                self.on_zoom(1 if dy > 0 else -1)
            return
        spot = self._spot(e.position())
        if spot is None:
            return
        self.on_touch()
        d = e.angleDelta()
        self.session.wheel(spot[0], spot[1], -d.x(), -d.y())

    def keyPressEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            step = {Qt.Key_Plus: 1, Qt.Key_Equal: 1, Qt.Key_Minus: -1, Qt.Key_0: 0}.get(e.key())
            if step is not None:
                self.on_zoom(step)
                return
        if not self.live or self.session is None:
            return super().keyPressEvent(e)
        out = keys.translate(e)
        if out is None:
            return
        self.on_touch()
        kind, data = out
        if kind == "text":
            self.session.type_text(data)
        else:
            self.session.key(data)

    def focusNextPrevChild(self, _next):
        return False          # Tab goes to the page, not to the app's next box


class AskDialog(QDialog):
    """Fara stops before anything you can't undo and asks. This is that question."""

    def __init__(self, parent, question: str):
        super().__init__(parent)
        self.setWindowTitle("The agent needs your OK")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        q = QLabel(question)
        q.setWordWrap(True)
        q.setStyleSheet("font-size:16px;font-weight:600")
        lay.addWidget(q)
        lay.addWidget(QLabel("Tell it what to do (or just press Go ahead):"))
        self.reply = QLineEdit()
        lay.addWidget(self.reply)
        row = QHBoxLayout()
        stop = QPushButton("Stop the job")
        go = QPushButton("Go ahead")
        go.setObjectName("primary")
        stop.clicked.connect(self.reject)
        go.clicked.connect(self.accept)
        row.addWidget(stop)
        row.addStretch()
        row.addWidget(go)
        lay.addLayout(row)
        self.resize(480, 200)

    def answer(self) -> str:
        if self.exec() != QDialog.Accepted:
            return ""
        return self.reply.text().strip() or "Yes, go ahead."


class FillDialog(QDialog):
    """Asks for a quick job's blanks, with the starting answers already in."""

    def __init__(self, parent, job: quick_jobs.QuickJob):
        super().__init__(parent)
        self.job = job
        self.setWindowTitle(job.title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        head = QLabel(job.title)
        head.setStyleSheet("font-size:16px;font-weight:600")
        tip = QLabel(job.tip)
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{theme.MUTED}")
        lay.addWidget(head)
        lay.addWidget(tip)
        form = QFormLayout()
        form.setSpacing(8)
        self.boxes = {}
        for b in job.blanks:
            if b.choices:
                pick = QComboBox()
                pick.setEditable(True)            # a list to pick from, or type your own
                pick.addItems(b.choices)
                pick.setMaxVisibleItems(15)
                pick.setCurrentText(b.default)
                box = pick.lineEdit()
                field = pick
            else:
                box = field = QLineEdit(b.default)
            box.setPlaceholderText(b.hint)
            box.textChanged.connect(self._check)
            form.addRow(b.question, field)
            self.boxes[b.name] = box
        lay.addLayout(form)
        row = QHBoxLayout()
        cancel = QPushButton("Cancel")
        self.go = QPushButton("Run it")
        self.go.setObjectName("primary")
        self.go.setDefault(True)
        cancel.clicked.connect(self.reject)
        self.go.clicked.connect(self.accept)
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(self.go)
        lay.addLayout(row)
        self._check()
        self.resize(460, 0)
        first_empty = next((x for x in self.boxes.values() if not x.text()), None)
        (first_empty or next(iter(self.boxes.values()))).setFocus()

    def answers(self) -> dict:
        return {name: box.text() for name, box in self.boxes.items()}

    def _check(self):
        self.go.setEnabled(all(box.text().strip() for box in self.boxes.values()))


class BatchDialog(QDialog):
    """Leads batch: a trade, the suburbs to cover and how many per suburb. Runs hands-off."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Leads batch")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        head = QLabel("Leads batch")
        head.setStyleSheet("font-size:16px;font-weight:600")
        tip = QLabel("Runs a short leads job for each suburb you tick, one after another, and saves "
                     "every business with no website into one spreadsheet. Nobody is listed twice.")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{theme.MUTED}")
        lay.addWidget(head)
        lay.addWidget(tip)
        form = QFormLayout()
        form.setSpacing(8)
        self.trade = QComboBox()
        self.trade.setEditable(True)
        self.trade.addItems(quick_jobs.TRADES)
        self.trade.setMaxVisibleItems(15)
        self.trade.setCurrentText("plumbers")
        self.trade.lineEdit().textChanged.connect(self._check)
        self.count = QComboBox()
        self.count.addItems(["3", "5", "10"])
        self.count.setCurrentText("5")
        form.addRow("What kind of business?", self.trade)
        form.addRow("How many per suburb?", self.count)
        lay.addLayout(form)
        top = QHBoxLayout()
        top.addWidget(QLabel("Suburbs"))
        top.addStretch()
        for label, on in (("Tick all", True), ("Untick all", False)):
            b = QPushButton(label)
            b.setObjectName("ghost")
            b.setStyleSheet("padding:2px 10px; font-size:12px;")
            b.clicked.connect(lambda _=False, v=on: self._tick_all(v))
            top.addWidget(b)
        lay.addLayout(top)
        self.places = QListWidget()
        for name in quick_jobs.SUBURBS[1:]:              # every suburb, not "Gold Coast" itself
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            self.places.addItem(item)
        self.places.setFixedHeight(210)
        self.places.itemChanged.connect(self._check)
        lay.addWidget(self.places)
        self.where = QLabel(f"Saved to {batch.LeadsSheet('plumbers').path.parent}")
        self.where.setWordWrap(True)
        self.where.setStyleSheet(f"color:{theme.FAINT}; font-size:12px;")
        lay.addWidget(self.where)
        row = QHBoxLayout()
        cancel = QPushButton("Cancel")
        self.go = QPushButton("Start batch")
        self.go.setObjectName("primary")
        self.go.setDefault(True)
        cancel.clicked.connect(self.reject)
        self.go.clicked.connect(self.accept)
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(self.go)
        lay.addLayout(row)
        self.setMinimumWidth(460)
        self._check()

    def showEvent(self, e):
        super().showEvent(e)
        self.resize(self.width(), max(self.height(), self.sizeHint().height()))

    def _tick_all(self, on: bool):
        for i in range(self.places.count()):
            self.places.item(i).setCheckState(Qt.Checked if on else Qt.Unchecked)

    def suburbs(self) -> list:
        return [self.places.item(i).text() for i in range(self.places.count())
                if self.places.item(i).checkState() == Qt.Checked]

    def _check(self, *_):
        n = len(self.suburbs())
        self.go.setEnabled(bool(self.trade.currentText().strip()) and n > 0)
        self.go.setText(f"Start batch ({n} suburbs)")

    def make(self) -> "batch.Batch":
        return batch.Batch(self.trade.currentText().strip(), self.suburbs(), self.count.currentText())


class RecordingDialog(QDialog):
    """After recording: name it, tap typed words to make fill-ins, and save."""

    def __init__(self, parent, acts: list):
        super().__init__(parent)
        self.rec = recorder.Recording("Maps leads" if recorder.is_maps(acts) else "My recording", acts)
        self.setWindowTitle("Save your recording")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        head = QLabel(f"I wrote down {len(acts)} steps")
        head.setStyleSheet("font-size:16px;font-weight:600")
        lay.addWidget(head)
        self.steps = QListWidget()
        self.steps.setFixedHeight(150)
        lay.addWidget(self.steps)
        lay.addWidget(QLabel("Tap a word you typed to make it a fill-in, so each run can use a different one:"))
        self.chip_row = QHBoxLayout()
        self.chip_row.setSpacing(6)
        self.chips = {}
        phrases = recorder.typed_phrases(acts)
        for phrase in phrases:
            chip = QPushButton(phrase)
            chip.setCheckable(True)
            chip.setCursor(Qt.PointingHandCursor)
            chip.setStyleSheet(f"QPushButton {{ border-radius:13px; padding:3px 12px; }}"
                               f"QPushButton:checked {{ background:{theme.ACCENT}; color:white;"
                               f" border-color:{theme.ACCENT}; }}")
            chip.toggled.connect(lambda on, p=phrase: self._tap(p, on))
            self.chip_row.addWidget(chip)
            self.chips[phrase] = chip
        if not phrases:
            none = QLabel("You didn't type anything, so there's nothing to swap. It will replay as is.")
            none.setStyleSheet(f"color:{theme.MUTED}")
            self.chip_row.addWidget(none)
        self.chip_row.addStretch()
        lay.addLayout(self.chip_row)
        self.blank_note = QLabel()
        self.blank_note.setStyleSheet(f"color:{theme.MUTED}")
        self.blank_note.setWordWrap(True)
        lay.addWidget(self.blank_note)
        form = QFormLayout()
        form.setSpacing(8)
        self.name = QLineEdit(self.rec.title)
        self.name.textChanged.connect(self._check)
        self.question = QLineEdit(recorder.MAPS_QUESTION if recorder.is_maps(acts) else "")
        self.question.setCursorPosition(0)
        self.question.setPlaceholderText("Optional: a question to ask of the last page")
        self.question.setToolTip("After the steps, the model reads the last page once and answers this.\n"
                                 "Leave it empty and the replay just does the steps.")
        form.addRow("Name", self.name)
        form.addRow("Then ask", self.question)
        lay.addLayout(form)
        row = QHBoxLayout()
        drop = QPushButton("Throw away")
        self.save_btn = QPushButton("Save recording")
        self.save_btn.setObjectName("primary")
        self.save_btn.setDefault(True)
        drop.clicked.connect(self.reject)
        self.save_btn.clicked.connect(self.accept)
        row.addStretch()
        row.addWidget(drop)
        row.addWidget(self.save_btn)
        lay.addLayout(row)
        self.setMinimumWidth(520)
        self._show()
        # A known trade or suburb is almost always what he'll want to swap: tap it for him.
        for phrase, chip in self.chips.items():
            if recorder.guess_blank(phrase, set())[0] in ("business", "area"):
                chip.setChecked(True)

    def _tap(self, phrase: str, on: bool):
        if on:
            taken = {b.name for b in self.rec.blanks}
            name, question, choices = recorder.guess_blank(phrase, taken)
            if not self.rec.make_blank(phrase, name, question, choices):
                self.chips[phrase].blockSignals(True)
                self.chips[phrase].setChecked(False)
                self.chips[phrase].blockSignals(False)
        else:
            b = next((x for x in self.rec.blanks if x.default == phrase), None)
            if b:
                self.rec.drop_blank(b.name)
        self._show()

    def _show(self):
        self.steps.clear()
        for i, a in enumerate(self.rec.acts, 1):
            self.steps.addItem(f"{i}. {a.words(self.rec.defaults())}")
        if self.rec.blanks:
            self.blank_note.setText("Each run will ask for: " + ", ".join(
                f"{b.question.rstrip('?')} (was “{b.default}”)" for b in self.rec.blanks))
        else:
            self.blank_note.setText("")
        self._check()

    def _check(self, *_):
        self.save_btn.setEnabled(bool(self.name.text().strip()) and bool(self.rec.acts))

    def result_recording(self) -> recorder.Recording:
        self.rec.title = self.name.text().strip()
        self.rec.question = self.question.text().strip()
        return self.rec


def recording_job(rec: recorder.Recording) -> quick_jobs.QuickJob:
    """A recording's fill-ins, as a quick job, so the usual fill-in pop-up can ask for them."""
    blanks = tuple(quick_jobs.Blank(b.name, b.question, b.default, "several? split them with commas",
                                    tuple(b.choices)) for b in rec.blanks)
    return quick_jobs.QuickJob(rec.title, "", f"Replays your recording, {len(rec.acts)} steps, "
                               "without the model. Put several, split by commas, to run it for each.", blanks)


def check_address(address: str) -> tuple[bool, str]:
    """Quick look at the other PC: is it there, what is it running, does it have Fara."""
    QGuiApplication.setOverrideCursor(QCursor(Qt.WaitCursor))
    try:
        base = remote.normalize(address)
        kind = remote.detect(base)
        models = remote.list_models(base, kind)
        if kind == "ollama":
            have = [m for m in models if "fara" in m.lower()]
            head = f"Found Ollama {remote.ollama_version(base)} at {remote.short(base)}."
            if any(m.startswith(OLLAMA_AGENT_NAME) for m in have):
                return True, head + " It already has fara-agent set up."
            if have:
                return True, head + " It has Fara; the app sets up fara-agent when it starts."
            return True, head + " Fara isn't on it yet; the app will download it there (about 8 GB)."
        return True, (f"Found a llama.cpp server at {remote.short(base)} running "
                      f"{', '.join(models) or 'no model'}.")
    except RemoteError as e:
        return False, str(e)
    finally:
        QGuiApplication.restoreOverrideCursor()


class AddressRow(QWidget):
    """Address box, a Check button and the result under it."""

    def __init__(self, address: str):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.edit = QLineEdit(address)
        self.edit.setPlaceholderText("e.g. 10.0.0.20  (Ollama's port 11434 is added for you)")
        check = QPushButton("Check")
        check.clicked.connect(self.check)
        row.addWidget(self.edit, 1)
        row.addWidget(check)
        lay.addLayout(row)
        self.result = QLabel("")
        self.result.setWordWrap(True)
        self.result.hide()
        lay.addWidget(self.result)
        self.ok = False

    def text(self) -> str:
        return self.edit.text().strip()

    def check(self) -> bool:
        self.ok, msg = check_address(self.text())
        self.result.setStyleSheet(f"color:{theme.GREEN if self.ok else theme.RED}; background:transparent")
        self.result.setText(msg)
        self.result.show()
        return self.ok


class WhereDialog(QDialog):
    """First run: where does the model run? One tap, plus the address if it's another PC."""

    def __init__(self, parent, cfg: Config):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("Where does the model run?")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 20)
        lay.setSpacing(12)
        head = QLabel("Where does the AI model run?")
        head.setStyleSheet("font-size:18px;font-weight:600")
        lay.addWidget(head)
        self.here = QPushButton("On this PC\nDownloads the model here (about 9 GB). Needs an NVIDIA card.")
        self.there = QPushButton("On another PC on my network\nUses that PC's Ollama. This PC only runs "
                                 "the agent's browser.")
        for b in (self.here, self.there):
            b.setObjectName("choice")
            b.setCheckable(True)
            b.setAutoExclusive(True)
            lay.addWidget(b)
        self.address = AddressRow(cfg.server_address)
        self.address.hide()
        lay.addWidget(self.address)
        self.there.toggled.connect(self.address.setVisible)
        if cfg.server_mode == "remote":
            self.there.setChecked(True)
        else:
            self.here.setChecked(True)
        go = QPushButton("Continue")
        go.setObjectName("primary")
        go.clicked.connect(self._go)
        lay.addWidget(go)
        self.resize(540, 300)

    def _go(self):
        if self.there.isChecked():
            if not self.address.check():
                return
            self.cfg.server_mode = "remote"
            self.cfg.server_address = self.address.text()
        else:
            self.cfg.server_mode = "local"
        self.cfg.save()
        self.accept()


class SettingsDialog(QDialog):
    def __init__(self, parent, cfg: Config):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(600)
        self.cfg = cfg
        form = QFormLayout(self)
        form.setContentsMargins(22, 20, 22, 18)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.form = form
        self.where = QComboBox()
        self.where.addItem("This PC", "local")
        self.where.addItem("Another PC on my network", "remote")
        self.where.setCurrentIndex(1 if cfg.server_mode == "remote" else 0)
        self.address = AddressRow(cfg.server_address)
        self.remote_model = QLineEdit(cfg.remote_model)
        self.remote_model.setToolTip("The Ollama name the app pulls on the other PC. "
                                     f"Default: {OLLAMA_PULL_NAME}")
        self.share = QCheckBox("Share this PC's model on my network (so a laptop can use it)")
        self.share.setChecked(cfg.share_on_network)
        self.model = QComboBox()
        for key, m in MODELS.items():
            self.model.addItem(f"{m.label}  ({m.size_gb:.1f} GB download)", key)
        self.model.setCurrentIndex(list(MODELS).index(cfg.model) if cfg.model in MODELS else 0)
        self.cap = QDoubleSpinBox()
        self.cap.setRange(4, 48)
        self.cap.setSuffix(" GB")
        self.cap.setValue(cfg.vram_cap_gb)
        self.browser_window = QCheckBox("Also show the browser in its own window, as well as in the app")
        self.browser_window.setChecked(cfg.browser_window)
        self.direct_view = QCheckBox("Show Chrome itself in the pane (no lag; untick to use a live picture)")
        self.direct_view.setChecked(cfg.direct_view)
        self.start_page = QLineEdit(cfg.start_page)
        form.addRow("Model runs on", self.where)
        form.addRow("Address of that PC", self.address)
        form.addRow("Ollama model", self.remote_model)
        form.addRow("Model", self.model)
        form.addRow("Keep the model under", self.cap)
        form.addRow("", self.share)
        form.addRow("", self.browser_window)
        form.addRow("", self.direct_view)
        form.addRow("Start page", self.start_page)
        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Save).setObjectName("primary")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)
        self.where.currentIndexChanged.connect(self._toggle)
        self._toggle()

    def _toggle(self):
        far = self.where.currentData() == "remote"
        for w in (self.address, self.remote_model):
            self.form.setRowVisible(w, far)
        for w in (self.model, self.cap, self.share):
            self.form.setRowVisible(w, not far)
        self.adjustSize()

    def accept(self):
        if self.where.currentData() == "remote" and not self.address.check():
            return
        super().accept()

    def apply(self) -> bool:
        """Saves; returns True if the model needs restarting. (self.browser_changed says
        whether the browser needs reopening.)"""
        self.browser_changed = (self.browser_window.isChecked() != self.cfg.browser_window
                                or self.direct_view.isChecked() != self.cfg.direct_view
                                or (self.start_page.text().strip() or "https://www.bing.com/") != self.cfg.start_page)
        new_model = self.model.currentData()
        new_where = self.where.currentData()
        restart = (new_model != self.cfg.model or self.cap.value() != self.cfg.vram_cap_gb
                   or new_where != self.cfg.server_mode or self.address.text() != self.cfg.server_address
                   or self.remote_model.text().strip() != self.cfg.remote_model
                   or self.share.isChecked() != self.cfg.share_on_network)
        self.cfg.server_mode = new_where
        self.cfg.server_address = self.address.text()
        self.cfg.remote_model = self.remote_model.text().strip() or OLLAMA_PULL_NAME
        self.cfg.share_on_network = self.share.isChecked()
        self.cfg.model = new_model
        self.cfg.vram_cap_gb = self.cap.value()
        self.cfg.browser_window = self.browser_window.isChecked()
        self.cfg.direct_view = self.direct_view.isChecked()
        self.cfg.start_page = self.start_page.text().strip() or "https://www.bing.com/"
        self.cfg.save()
        return restart


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = Config.load()
        self.server = self._make_server()
        self.runner: Optional[JobRunner] = None
        self.bridge = Bridge()
        self.state = "setup"
        self.jobs_started = 0
        self.jobs_finished = 0
        self.run_dir: Optional[Path] = None
        self._cancel_setup = False
        self._answer_box = {}
        self.answer_text = ""
        self.job_text = ""
        self.took_text = ""
        self._job_started = 0.0
        self._last_frame: Optional[bytes] = None
        self._step_pics: list[tuple[str, Optional[str]]] = []
        self.answer_window: Optional[AnswerWindow] = None
        self.batch: Optional[batch.Batch] = None

        self.setWindowTitle(f"{APP_NAME}  ·  {VERSION}")
        self.resize(1320, 840)
        theme.load_fonts()
        QApplication.setFont(theme.font(13))
        self.setStyleSheet(theme.stylesheet())
        self._build()
        self._wire()
        self.guide = Guide(self, self._guide_steps(), self.cfg.guide_done, self.cfg.save)
        QTimer.singleShot(200, self.begin)

    def _make_server(self):
        return RemoteServer(self.cfg) if self.cfg.server_mode == "remote" else LlamaServer(self.cfg)

    @property
    def far(self) -> bool:
        return self.cfg.server_mode == "remote"

    # ---------- layout ----------

    @staticmethod
    def _card(spacing: int = 10, margins=(16, 14, 16, 16)):
        f = QFrame()
        f.setObjectName("card")
        lay = QVBoxLayout(f)
        lay.setContentsMargins(*margins)
        lay.setSpacing(spacing)
        return f, lay

    def _build(self):
        root = QWidget()
        lay = QVBoxLayout(root)
        lay.setContentsMargins(18, 14, 18, 18)
        lay.setSpacing(12)

        # Top bar: name, state, where the model is, guide and settings.
        top = QHBoxLayout()
        top.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(QPixmap(str(resource("icon.png"))).scaled(26, 26, Qt.KeepAspectRatio,
                                                                  Qt.SmoothTransformation))
        logo.setStyleSheet("background:transparent")
        brand = QLabel(APP_NAME)
        brand.setObjectName("brand")
        ver = QLabel(VERSION.split(" ")[0])
        ver.setObjectName("version")
        self.pill = QLabel()
        self.pill.setObjectName("pill")
        self.status = QLabel("Starting")
        self.status.setObjectName("muted")
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # long text never widens the window
        self.gpu = QLabel()
        self.gpu.setObjectName("chip")
        self.gpu.hide()                # shows once there's something to say
        guide_btn = QPushButton()
        guide_btn.setObjectName("icon")
        guide_btn.setIcon(theme.icon("help", theme.MUTED))
        guide_btn.setToolTip("Show the guide again")
        guide_btn.clicked.connect(lambda: self.guide.restart())
        settings = QPushButton("  Settings")
        settings.setIcon(theme.icon("gear", theme.TEXT, 16))
        settings.clicked.connect(self.open_settings)
        top.addWidget(logo)
        top.addWidget(brand)
        top.addWidget(ver)
        self.update_btn = QPushButton("Check for updates")
        self.update_btn.setObjectName("ghost")
        self.update_btn.setToolTip("Looks on GitHub for a newer version")
        self.update_btn.clicked.connect(lambda: self.update_bar.check())
        top.addWidget(self.update_btn)
        top.addSpacing(14)
        top.addWidget(self.pill)
        top.addWidget(self.status, 1)
        top.addWidget(self.gpu)
        top.addWidget(guide_btn)
        top.addWidget(settings)
        lay.addLayout(top)

        self.update_bar = UpdateBar(self, lambda: self.state == "working" or self.recording or self.batch is not None)
        lay.addWidget(self.update_bar)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.hide()
        lay.addWidget(self.progress)

        # The job box, with Run and Stop beside it.
        job_card, jl = self._card(margins=(14, 10, 12, 10))
        job_row = QHBoxLayout()
        job_row.setSpacing(12)
        self.job = QPlainTextEdit()
        self.job.setObjectName("bare")
        self.job.setPlaceholderText("Type a job for the agent, e.g. Go to bom.gov.au and tell me tomorrow's Gold Coast forecast")
        self.job.setFixedHeight(62)
        btns = QVBoxLayout()
        btns.setSpacing(6)
        self.run_btn = QPushButton("  Run job")
        self.run_btn.setObjectName("primary")
        self.run_btn.setIcon(theme.icon("play", "#FFFFFF", 14))
        self.run_btn.setMinimumWidth(140)
        self.stop_btn = QPushButton("  Stop")
        self.stop_btn.setObjectName("ghost")
        self.stop_btn.setIcon(theme.icon("stop", theme.MUTED, 12))
        self.stop_btn.setEnabled(False)
        btns.addWidget(self.run_btn)
        btns.addWidget(self.stop_btn)
        job_row.addWidget(self.job, 1)
        job_row.addLayout(btns)
        jl.addLayout(job_row)
        self.quick_row = QHBoxLayout()
        self.quick_row.setSpacing(6)
        jl.addLayout(self.quick_row)
        self._build_quick_jobs()
        lay.addWidget(job_card)

        # Left: the browser. Right: the steps.
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        pane, pl = self._card(spacing=10, margins=(12, 12, 12, 12))
        pane.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        nav = QHBoxLayout()
        nav.setSpacing(4)
        self.back_btn, self.fwd_btn, self.reload_btn = QPushButton(), QPushButton(), QPushButton()
        for b, name, tip in ((self.back_btn, "back", "Back"), (self.fwd_btn, "forward", "Forward"),
                             (self.reload_btn, "reload", "Reload")):
            b.setObjectName("icon")
            b.setIcon(theme.icon(name, theme.MUTED))
            b.setToolTip(tip)
            nav.addWidget(b)
        nav.addSpacing(6)
        self.address = QLineEdit()
        self.address.setObjectName("addressBar")
        self.address.setPlaceholderText("Type an address or a search and press Enter")
        self.address.addAction(theme.icon("search", theme.FAINT, 16), QLineEdit.LeadingPosition)
        self.address.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        nav.addWidget(self.address, 1)
        nav.addSpacing(6)
        self.zoom_out_btn, self.zoom_btn, self.zoom_in_btn = QPushButton("−"), QPushButton(), QPushButton("+")
        for b, tip in ((self.zoom_out_btn, "Zoom out (Ctrl+minus or Ctrl+scroll)"),
                       (self.zoom_btn, "Back to 100% (Ctrl+0)"),
                       (self.zoom_in_btn, "Zoom in (Ctrl+plus or Ctrl+scroll)")):
            b.setObjectName("icon")
            b.setToolTip(tip)
            nav.addWidget(b)
        self.zoom_out_btn.setStyleSheet("font-size:18px; font-weight:600;")
        self.zoom_in_btn.setStyleSheet("font-size:18px; font-weight:600;")
        self.zoom_btn.setMinimumWidth(52)
        self.zoom_out_btn.clicked.connect(lambda: self.zoom_step(-1))
        self.zoom_in_btn.clicked.connect(lambda: self.zoom_step(1))
        self.zoom_btn.clicked.connect(lambda: self.zoom_step(0))
        self._show_zoom()
        nav.addSpacing(6)
        self.record_btn = QPushButton("\u25CF  Record")
        self.record_btn.setToolTip("Teach by showing: do a job yourself in the browser and I'll write down\n"
                                   "each click, typing and scroll, so it can be replayed without the model")
        self.record_btn.setStyleSheet(f"QPushButton {{ color:{theme.RED}; font-weight:600; }}")
        self.record_btn.setEnabled(False)
        nav.addWidget(self.record_btn)
        self.recording = False
        pl.addLayout(nav)
        drv = QHBoxLayout()
        drv.setSpacing(10)
        self.driver_bar = QLabel()
        self.driver_bar.setObjectName("driver")
        self.driver_bar.setWordWrap(True)
        self.driver_bar.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.control_btn = QPushButton("Take control")
        self.control_btn.setObjectName("primary")
        self.control_btn.hide()
        drv.addWidget(self.driver_bar, 1)
        drv.addWidget(self.control_btn)
        pl.addLayout(drv)
        self.shot = LiveView()
        self.shot.covered = self._guide_over_pane
        self.shot.on_zoom = self.zoom_step
        self.shot.on_touch = self._touched
        pl.addWidget(self.shot, 1)
        self.browser: Optional[BrowserSession] = None
        self.who = "idle"
        self._hold_until = 0.0       # after you click a step, live pictures wait a few seconds

        steps_card, sl = self._card(spacing=8, margins=(12, 14, 8, 10))
        steps_card.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 6, 0)
        head.addWidget(theme.card_title("Steps"))
        head.addStretch()
        self.step_count = QLabel("0")
        self.step_count.setObjectName("count")
        head.addWidget(self.step_count)
        sl.addLayout(head)
        self.steps = theme.StepList("Each step the agent takes shows up here.\nClick one to see what it saw.")
        self.steps.setWordWrap(True)
        self.steps.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.steps.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.steps.currentItemChanged.connect(self._show_step)
        self.steps.itemClicked.connect(self._step_clicked)
        sl.addWidget(self.steps, 1)
        split.addWidget(pane)
        split.addWidget(steps_card)
        split.setSizes([860, 400])
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)

        # The answer opens in its own window; this bar shows its first line and reopens it.
        ans_card, al = self._card(spacing=6, margins=(16, 10, 12, 10))
        ans_row = QHBoxLayout()
        ans_row.setSpacing(12)
        ans_row.addWidget(theme.card_title("Answer"))
        self.answer = QLabel("The answer opens in its own window when the job is done")
        self.answer.setObjectName("muted")
        self.answer.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        ans_row.addWidget(self.answer, 1)
        self.answer_took = QLabel("")
        self.answer_took.setObjectName("muted")
        ans_row.addWidget(self.answer_took)
        self.folder_btn = QPushButton("  Open run folder")
        self.folder_btn.setObjectName("ghost")
        self.folder_btn.setIcon(theme.icon("folder", theme.MUTED, 15))
        self.folder_btn.clicked.connect(lambda: _open(self.run_dir or runs_dir()))
        self.open_answer_btn = QPushButton("  Open answer")
        self.open_answer_btn.setObjectName("primary")
        self.open_answer_btn.setIcon(theme.icon("search", "#FFFFFF", 15))
        self.open_answer_btn.setEnabled(False)
        self.open_answer_btn.clicked.connect(self.show_answer)
        ans_row.addWidget(self.folder_btn)
        ans_row.addWidget(self.open_answer_btn)
        al.addLayout(ans_row)
        lay.addWidget(ans_card)
        self.setCentralWidget(root)
        self.set_state("setup")
        self._show_driver("idle", "")

    def _wire(self):
        b = self.bridge
        b.setup_progress.connect(self._on_setup_progress)
        b.setup_done.connect(self._on_setup_done)
        b.server_status.connect(lambda t: self.status.setText(t))
        b.server_ready.connect(self._on_server_ready)
        b.server_failed.connect(self._on_server_failed)
        b.step.connect(self._on_step)
        b.frame.connect(self._on_frame)
        b.driver.connect(self._show_driver)
        b.turn.connect(self._on_turn)
        b.url.connect(self._show_url)
        b.browser_failed.connect(self._on_browser_failed)
        self.control_btn.clicked.connect(self._control_clicked)
        self.back_btn.clicked.connect(lambda: self.browser and self.browser.back())
        self.fwd_btn.clicked.connect(lambda: self.browser and self.browser.forward())
        self.reload_btn.clicked.connect(lambda: self.browser and self.browser.reload())
        self.address.returnPressed.connect(self._go_address)
        b.question.connect(self._on_question)
        b.job_done.connect(self._on_job_done)
        b.job_failed.connect(self._on_job_failed)
        self.run_btn.clicked.connect(self.run_job)
        self.stop_btn.clicked.connect(self.stop_job)
        self.record_btn.clicked.connect(self.toggle_recording)
        b.recorded.connect(self._on_recorded)
        b.recording_done.connect(self._on_recording_done)

    def _guide_steps(self):
        return [
            GuideStep("setup", "Getting everything ready",
                      "First time only. On this PC I'm getting the agent's own browser. The model comes "
                      "from the PC you picked (or is downloaded here, about 9 GB, if it runs on this PC). "
                      "Nothing for you to do; it picks up where it left off if cut off.",
                      lambda: self.pill, lambda: self.state in ("ready", "working")),
            GuideStep("type", "Type a job",
                      "Say what to do in plain words, with the site if you know it. "
                      "One clear goal works best. Or press a quick job under the box.",
                      lambda: self.job, lambda: bool(self.job.toPlainText().strip()) or self.jobs_started > 0),
            GuideStep("run", "Press Run job",
                      "The agent starts working in the browser on the left, where you can watch it.",
                      lambda: self.run_btn, lambda: self.jobs_started > 0),
            GuideStep("watch", "Watch it work",
                      "Each step lands here. Click one to see what the agent saw. To step in, just click "
                      "the browser (or press Take control); press Hand back and it carries on. If a page "
                      "wants you to prove you're human, it stops and hands it to you. Before buying, "
                      "sending or booking anything, a pop-up asks you first.",
                      lambda: self.steps, lambda: self.jobs_finished > 0),
            GuideStep("answer", "Your answer",
                      "The answer opens in its own window, with the page as the job ended and every "
                      "step's picture. Copy or save any of them. Open answer here brings it back.",
                      lambda: self.open_answer_btn, lambda: False, button="Got it"),
        ]

    # ---------- state ----------

    def set_state(self, state: str, text: str = ""):
        self.state = state
        color, label = PILL[state]
        self.pill.setText(f"\u25CF  {label}")
        self.pill.setStyleSheet(theme.soft_label_style(color, 30, border=color))
        if text:
            self.status.setText(text)
        busy = state == "working"
        self.run_btn.setEnabled(state == "ready")
        self.stop_btn.setEnabled(busy)
        self.job.setReadOnly(busy)
        for chip in self.quick_chips:
            chip.setEnabled(not busy and not self.recording)
        if self.recording:
            self.run_btn.setEnabled(False)
        self.record_btn.setEnabled(self.recording or (not busy and self.browser is not None))

    def _update_gpu(self, used: Optional[float] = None):
        self.gpu.show()
        if self.far:
            txt = f"Model on {self.cfg.server_address or 'the other PC'}"
            if used:
                txt += f"  ·  using {used:.1f} GB there"
            self.gpu.setText(txt)
            return
        g = gpu_info()
        if not g:
            self.gpu.setText("No NVIDIA card found")
            return
        txt = f"{g['name']}"
        if used is not None:
            txt += f"  ·  model using {used:.1f} GB (cap {self.cfg.vram_cap_gb:.0f} GB)"
        self.gpu.setText(txt)

    # ---------- setup and model ----------

    def begin(self):
        if not self.cfg.server_mode:
            if WhereDialog(self, self.cfg).exec() != QDialog.Accepted:
                self.set_state("error", "Pick where the model runs in Settings to get started.")
                return
            self.server = self._make_server()
        self._update_gpu()
        if everything_ready(self.cfg):
            self.start_server()
            return
        self.set_state("setup", "Downloading what the agent needs (first run only)")
        self.progress.show()
        self._cancel_setup = False

        def work():
            try:
                run_all(self.cfg, self.bridge.setup_progress.emit, lambda: self._cancel_setup)
                self.bridge.setup_done.emit("")
            except SetupError as e:
                self.bridge.setup_done.emit(str(e))
            except Exception as e:
                self.bridge.setup_done.emit(f"Setup hit a problem: {e}")
        threading.Thread(target=work, daemon=True).start()

    def _on_setup_progress(self, frac: float, text: str):
        self.progress.show()
        self.progress.setValue(int(frac * 1000))
        self.status.setText(text)

    def _on_setup_done(self, err: str):
        self.progress.hide()
        if self._cancel_setup:          # the window is closing
            return
        if err:
            self.set_state("error", err)
            if QMessageBox.question(self, "Setup didn't finish", f"{err}\n\nTry again?") == QMessageBox.Yes:
                self.begin()
            return
        self.start_server()

    def open_browser(self):
        """Opens the shared browser (once). It stays open between jobs."""
        if self.browser is not None:
            return
        b = self.bridge
        self.shot.show_message("Opening the browser")
        self.browser = BrowserSession(self.cfg, on_frame=b.frame.emit, on_driver=b.driver.emit,
                                      on_turn=b.turn.emit, on_url=b.url.emit,
                                      on_failed=b.browser_failed.emit)
        self.shot.session = self.browser
        self.browser.start()
        self.record_btn.setEnabled(self.state != "working")
        self._thumb_tries = 0
        if winthumb.IS_WINDOWS and self.cfg.direct_view and not self.cfg.browser_window:
            QTimer.singleShot(1500, self._try_direct_view)

    # ---- page zoom ----

    def zoom_step(self, step: int) -> None:
        """+1 / -1 moves one of Chrome's zoom steps; 0 goes back to 100%."""
        now = self.cfg.page_zoom or 1.0
        if step == 0:
            new = 1.0
        else:
            i = min(range(len(ZOOMS)), key=lambda k: abs(ZOOMS[k] - now))
            new = ZOOMS[max(0, min(len(ZOOMS) - 1, i + step))]
        if new == now and step != 0:
            return
        self.cfg.page_zoom = new
        self.cfg.save()
        self._show_zoom()
        if self.browser:
            self.browser.set_zoom(new)

    def _show_zoom(self) -> None:
        z = self.cfg.page_zoom or 1.0
        self.zoom_btn.setText(f"{round(z * 100)}%")
        self.zoom_out_btn.setEnabled(z > ZOOMS[0])
        self.zoom_in_btn.setEnabled(z < ZOOMS[-1])

    def _guide_over_pane(self) -> bool:
        """Windows draws Chrome above everything in its spot, so step aside for the guide."""
        guide = getattr(self, "guide", None)
        if guide is None:
            return False
        pane = QRect(self.shot.mapTo(self, QPoint(0, 0)), self.shot.size())
        return any(w.isVisible() and pane.intersects(w.geometry()) for w in (guide.bubble, guide.ring))

    def _try_direct_view(self):
        """Find the app's Chrome window and draw it straight into the pane. If it can't
        be found, the pane keeps showing the live picture."""
        if self.browser is None or self.shot.thumb:
            return
        hwnd = winthumb.find_chrome_window() if self.browser.is_open else None
        if hwnd:
            thumb = winthumb.Thumbnail(int(self.winId()), hwnd, (VIEW_W, VIEW_H))
            if not thumb.ok:
                log.info("Windows won't draw Chrome in the pane, so it keeps the live picture")
                return
            if winthumb.whole_page(*thumb.size, VIEW_W, VIEW_H):
                self.shot.attach_thumb(thumb)
                log.info("Pane shows Chrome itself (%sx%s)", *thumb.size)
                return
            thumb.close()
            if self._thumb_tries >= 5:      # Chrome has had time to settle: the screen is too small
                log.info("This screen only fits %sx%s of the page in Chrome's window, so the pane "
                         "keeps the live picture", *thumb.size)
                return
        self._thumb_tries += 1
        if self._thumb_tries < 30:
            QTimer.singleShot(1000, self._try_direct_view)

    def close_browser(self):
        if self.recording:
            self.recording = False
            self.record_btn.setText("\u25CF  Record")
            self.record_btn.setStyleSheet(f"QPushButton {{ color:{theme.RED}; font-weight:600; }}")
        if self.browser is not None:
            self.shot.detach_thumb()
            self.browser.close()
            self.browser = None
            self.shot.session = None
            self.shot.show_message("The browser is closed")
        self.record_btn.setEnabled(False)

    def _on_browser_failed(self, err: str):
        self.shot.show_message(err)
        self.status.setText(err)
        self.close_browser()

    def start_server(self):
        self.open_browser()
        self.set_state("loading", "Connecting to the other PC" if self.far
                       else "Loading the model onto your graphics card")
        self._cancel_setup = False

        def work():
            try:
                if self.far:
                    used = self.server.start(self.bridge.server_status.emit,
                                             self.bridge.setup_progress.emit, lambda: self._cancel_setup)
                else:
                    used = self.server.start(self.bridge.server_status.emit)
                self.bridge.server_ready.emit(used)
            except (ServerError, RemoteError) as e:
                self.bridge.server_failed.emit(str(e))
            except Exception as e:
                self.bridge.server_failed.emit(f"The model didn't start: {e}")
        threading.Thread(target=work, daemon=True).start()

    def _on_server_ready(self, used: Optional[float]):
        self.progress.hide()
        self._update_gpu(used)
        if self.far:
            size = f", using {used:.1f} GB there" if used else ""
            self.set_state("ready", f"Connected to {self.cfg.server_address}{size}. Type a job and press Run.")
            return
        over = used > self.cfg.vram_cap_gb
        note = (f"Over your {self.cfg.vram_cap_gb:.0f} GB cap. Pick a lighter model in Settings."
                if over else "Type a job and press Run.")
        if self.cfg.share_on_network:
            note = f"Shared on your network: on the laptop, use address {self.server.shared_address()}. " + note
        self.set_state("ready", f"Model ready ({used:.1f} GB). {note}")

    def _on_server_failed(self, err: str):
        self.progress.hide()
        self.set_state("error", err)
        if self.far:
            box = QMessageBox(QMessageBox.Warning, "Couldn't use the other PC's model", err, parent=self)
            change = box.addButton("Change settings", QMessageBox.AcceptRole)
            retry = box.addButton("Try again", QMessageBox.ActionRole)
            box.addButton(QMessageBox.Close)
            box.exec()
            if box.clickedButton() is change:
                self.open_settings()
            elif box.clickedButton() is retry:
                self.start_server()
            return
        QMessageBox.warning(self, "The model didn't start", f"{err}\n\nThe log is at {log_path().parent}.")

    # ---------- quick jobs ----------

    def _build_quick_jobs(self):
        """The row of one-click jobs under the job box: the built-in ones, then his saved ones."""
        while self.quick_row.count():
            item = self.quick_row.takeAt(0)
            if item.widget():
                item.widget().hide()          # gone at once, even before Qt gets round to deleting it
                item.widget().deleteLater()
        self.quick_chips = []
        label = QLabel("Quick jobs")
        label.setStyleSheet(f"color:{theme.FAINT}; font-size:12px;")
        self.quick_row.addWidget(label)
        for job in quick_jobs.BUILT_IN:
            chip = self._chip(job.title, job.tip)
            chip.clicked.connect(lambda _=False, j=job: self.use_quick_job(j))
            self.quick_row.addWidget(chip)
        chip = self._chip("Leads batch", "Leads for many suburbs in one go, saved to one spreadsheet")
        chip.clicked.connect(self.start_batch)
        self.quick_row.addWidget(chip)
        for saved in self.cfg.saved_jobs:
            chip = self._chip(saved["title"], saved["text"] + "\n\nRight-click to delete.", saved=True)
            chip.clicked.connect(lambda _=False, t=saved["text"]: self._run_text(t))
            chip.setContextMenuPolicy(Qt.CustomContextMenu)
            chip.customContextMenuRequested.connect(
                lambda _pos, t=saved["text"], c=chip: self._saved_menu(c, t))
            self.quick_row.addWidget(chip)
        for rec in recorder.load_all():
            chip = self._chip("\u25B6 " + quick_jobs.short_title(rec.title, 22),
                              f"Your recording: {len(rec.acts)} steps, replayed without the model."
                              "\n\nRight-click to delete.")
            chip.clicked.connect(lambda _=False, r=rec: self.use_recording(r))
            chip.setContextMenuPolicy(Qt.CustomContextMenu)
            chip.customContextMenuRequested.connect(
                lambda _pos, r=rec, c=chip: self._recording_menu(c, r))
            self.quick_row.addWidget(chip)
        self.quick_row.addStretch()
        self.save_job_btn = QPushButton("+ Save this job")
        self.save_job_btn.setObjectName("ghost")
        self.save_job_btn.setStyleSheet("padding:3px 10px; font-size:12px;")
        self.save_job_btn.setToolTip("Keep the job in the box as a quick job, so next time it's one click")
        self.save_job_btn.clicked.connect(self.save_current_job)
        self.quick_row.addWidget(self.save_job_btn)
        busy = getattr(self, "state", "") == "working" or getattr(self, "recording", False)
        for chip in self.quick_chips:
            chip.setEnabled(not busy)

    def _chip(self, title: str, tip: str, saved: bool = False) -> QPushButton:
        chip = QPushButton(("\u2605 " if saved else "") + title)
        chip.setToolTip(tip)
        chip.setCursor(Qt.PointingHandCursor)
        chip.setStyleSheet(f"QPushButton {{ border-radius:13px; padding:3px 12px; font-size:12px; }}"
                           f"QPushButton:hover {{ border-color:{theme.ACCENT}; }}")
        self.quick_chips.append(chip)
        return chip

    def use_quick_job(self, job: quick_jobs.QuickJob):
        """Ask for the blanks, put the finished job in the box and run it."""
        if not job.blanks:
            self._run_text(job.fill({}))
            return
        dlg = FillDialog(self, job)
        if dlg.exec() != QDialog.Accepted:
            return
        self._run_text(job.fill(dlg.answers()))

    def _run_text(self, text: str):
        self.job.setPlainText(text)
        if self.run_btn.isEnabled():
            self.run_job()
        else:
            self.status.setText("The job is in the box. Press Run job once the agent is ready.")

    def save_current_job(self):
        ok, msg = quick_jobs.add_saved(self.cfg.saved_jobs, self.job.toPlainText())
        if ok:
            self.cfg.save()
            self._build_quick_jobs()
        self.status.setText(msg)

    def _saved_menu(self, chip: QPushButton, text: str):
        menu = QMenu(self)
        gone = menu.addAction("Delete this saved job")
        if menu.exec(chip.mapToGlobal(chip.rect().bottomLeft())) is gone:
            self.delete_saved_job(text)

    def delete_saved_job(self, text: str):
        self.cfg.saved_jobs = [s for s in self.cfg.saved_jobs if s.get("text") != text]
        self.cfg.save()
        self._build_quick_jobs()
        self.status.setText("Deleted that saved job.")

    # ---------- leads batch ----------

    def start_batch(self):
        if self.state != "ready":
            self.status.setText("Start the batch once the agent is ready.")
            return
        dlg = BatchDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.batch = dlg.make()
        self._next_in_batch()

    def _next_in_batch(self):
        b = self.batch
        if b is None:
            return
        if b.finished():
            self.batch = None
            self.job_text = f"Leads batch: {b.trade}"
            self._job_started = self._batch_started
            self.run_dir = b.sheet.path.parent        # "Open run folder" opens the spreadsheet's folder
            self._finish(b.summary(), None, ok=True)
            self.set_state("ready", f"Batch done: {len(b.found)} new leads")
            return
        if b.done == 0:
            self._batch_started = time.monotonic()
        self.job.setPlainText(b.job_text())
        self.run_job()
        if self.state == "working":
            self.status.setText(b.progress())
            self.answer.setText(b.progress())
        else:                                 # the browser wasn't open yet; try again shortly
            QTimer.singleShot(3000, self._next_in_batch)

    def _batch_job_ended(self, answer: str) -> bool:
        """After each job in a batch: save its leads and start the next suburb. True if handled."""
        b = self.batch
        if b is None:
            return False
        where = b.current
        new = b.record(answer, ok=bool(answer))
        self.status.setText(f"{where}: {len(new)} new leads")
        self.set_state("ready")
        QTimer.singleShot(1500, self._next_in_batch)
        return True

    # ---------- teach by showing ----------

    def toggle_recording(self):
        if self.recording:
            self.record_btn.setEnabled(False)
            fut = self.browser.stop_recording()
            fut.add_done_callback(lambda f: self.bridge.recording_done.emit(
                f.result() if not f.cancelled() and f.exception() is None else []))
            return
        if self.browser is None or not self.browser.is_open or self.state == "working":
            self.status.setText("Open the browser first, then press Record.")
            return
        self.recording = True
        self.steps.clear()
        self.step_count.setText("0")
        self.record_btn.setText("\u25A0  Stop recording")
        self.record_btn.setStyleSheet(f"QPushButton {{ background:{theme.RED}; color:white; font-weight:600;"
                                      f" border-color:{theme.RED}; }}")
        self.set_state(self.state)
        self.browser.take_control("")
        self.browser.start_recording(self.bridge.recorded.emit)
        self.status.setText("Recording. Do the job yourself in the browser, then press Stop recording.")
        self.shot.setFocus()

    def _on_recorded(self, act):
        words = act.words()
        last = self.steps.item(self.steps.count() - 1) if self.steps.count() else None
        if last is not None and last.data(Qt.UserRole + 50) is act:
            last.setText(f"{self.steps.count()}. {words}")         # still typing / scrolling
            last.setData(theme.ACTION, words)
            return
        n = self.steps.count() + 1
        item = QListWidgetItem(f"{n}. {words}")
        item.setData(Qt.UserRole + 50, act)
        item.setData(theme.NUMBER, str(n))
        item.setData(theme.ACTION, words)
        item.setData(theme.THOUGHT, "Recorded")
        self.steps.addItem(item)
        self.steps.scrollToBottom()
        self.step_count.setText(str(n))

    def _on_recording_done(self, acts):
        self.recording = False
        self.record_btn.setText("\u25CF  Record")
        self.record_btn.setStyleSheet(f"QPushButton {{ color:{theme.RED}; font-weight:600; }}")
        self.set_state(self.state)
        if self.browser and self.who == "you":
            self.browser.hand_back()
        if not acts:
            self.status.setText("Nothing was recorded.")
            return
        dlg = RecordingDialog(self, acts)
        if dlg.exec() != QDialog.Accepted:
            self.status.setText("Recording thrown away.")
            return
        rec = dlg.result_recording()
        rec.save()
        self._build_quick_jobs()
        self.status.setText(f"Saved “{rec.title}”. Press its \u25B6 chip to replay it.")

    def _recording_menu(self, chip: QPushButton, rec: recorder.Recording):
        menu = QMenu(self)
        gone = menu.addAction("Delete this recording")
        if menu.exec(chip.mapToGlobal(chip.rect().bottomLeft())) is gone:
            recorder.delete(rec.title)
            self._build_quick_jobs()
            self.status.setText("Deleted that recording.")

    def use_recording(self, rec: recorder.Recording):
        answers = {}
        if rec.blanks:
            dlg = FillDialog(self, recording_job(rec))
            dlg.go.setText("Replay")
            if dlg.exec() != QDialog.Accepted:
                return
            answers = dlg.answers()
        self.replay(rec, recorder.runs_for(answers) if answers else [{}])

    def replay(self, rec: recorder.Recording, runs: list):
        if self.state != "ready" or self.browser is None or not self.browser.is_open:
            self.status.setText("Replay once the agent and its browser are ready.")
            return
        self.steps.clear()
        self.step_count.setText("0")
        self.answer_text = ""
        self.job_text = f"Replay: {rec.title}"
        self._last_frame = None
        self._step_pics = []
        self.answer.setText("Replaying")
        self.answer_took.setText("")
        self._job_started = time.monotonic()
        self.open_answer_btn.setEnabled(False)
        self._hold_until = 0.0
        self.jobs_started += 1
        b = self.bridge
        self.runner = Replay(self.cfg, self.server.endpoint_config(), self.browser, rec, runs,
                             on_step=b.step.emit, on_done=b.job_done.emit, on_error=b.job_failed.emit,
                             ask=self._ask_from_worker)
        self.run_dir = self.runner.start()
        self.set_state("working", f"Replaying {rec.title}")


    # ---------- jobs ----------

    def run_job(self):
        job = self.job.toPlainText().strip()
        if not job:
            self.job.setFocus()
            return
        if self.browser is None or (self.browser.ready.is_set() and not self.browser.is_open):
            self.browser = None
            self.open_browser()
            self.status.setText("Opening the browser first. Press Run job again in a moment.")
            return
        if not self.browser.is_open:
            self.status.setText("The browser is still opening. Press Run job again in a moment.")
            return
        self.steps.clear()
        self.step_count.setText("0")
        self.answer_text = ""
        self.job_text = job
        self._last_frame = None
        self._step_pics = []
        self.answer.setText("Working on it")
        self.answer_took.setText("")
        self._job_started = time.monotonic()
        self.open_answer_btn.setEnabled(False)
        self._hold_until = 0.0
        self.jobs_started += 1
        b = self.bridge
        self.runner = JobRunner(self.cfg, self.server.endpoint_config(),
                                on_step=b.step.emit, ask=self._ask_from_worker,
                                on_done=b.job_done.emit, on_error=b.job_failed.emit,
                                session=self.browser)
        self.run_dir = self.runner.start(job)
        self.set_state("working", "Working on your job")

    def stop_job(self):
        if self.batch:
            self.batch.stopped = True
        if self.runner:
            self.runner.stop()
            self.status.setText("Stopping")

    def _ask_from_worker(self, question: str) -> str:
        """Called on the worker thread; waits for the pop-up's answer."""
        done = threading.Event()
        self._answer_box = {"event": done, "reply": ""}
        self.bridge.question.emit(question)
        done.wait()
        return self._answer_box["reply"]

    def _on_question(self, question: str):
        self.status.setText("Waiting for your OK")
        reply = AskDialog(self, question).answer()
        self._answer_box["reply"] = reply
        self._answer_box["event"].set()
        self.status.setText("Working on your job" if reply else "Stopping")

    def _on_step(self, step: Step):
        item = QListWidgetItem(f"{step.number}. {step.action}\n{step.thought[:220]}")
        item.setData(Qt.UserRole, str(step.screenshot) if step.screenshot else "")
        item.setData(theme.NUMBER, str(step.number))
        item.setData(theme.ACTION, step.action)
        item.setData(theme.THOUGHT, step.thought)
        item.setToolTip(step.thought)
        self._step_pics.append((f"Step {step.number}: {step.action}", str(step.screenshot) if step.screenshot else None))
        self.steps.addItem(item)
        self.steps.setCurrentItem(item)
        self.step_count.setText(str(self.steps.count()))
        self.status.setText(f"Step {step.number}: {step.action}")

    def _on_frame(self, data: bytes):
        self._last_frame = data
        if time.monotonic() >= self._hold_until:
            self.shot.show_bytes(data, live=True)

    # ---------- who drives ----------

    def _show_driver(self, who: str, why: str):
        self.who = who
        self.shot.driver = who
        key = "turn" if who == "you" and why else who
        color, text = DRIVER[key]
        self.driver_bar.setText(text.format(why=why.rstrip(".")))
        self.driver_bar.setStyleSheet(
            f"background:{theme.tint(color, 26)}; color:{theme.TEXT if key == 'idle' else color};"
            f" border:1px solid {theme.tint(color, 60)};")
        self.control_btn.setIcon(theme.icon("pointer", "#FFFFFF", 15))
        self.control_btn.setVisible(who in ("agent", "you"))
        self.control_btn.setText("Hand back" if who == "you" else "Take control")
        self.shot.update()
        if who == "you":
            self.status.setText("You're driving. The agent waits for you.")
        elif who == "agent" and self.state == "working":
            self.status.setText("The agent is driving again")

    def _control_clicked(self):
        if not self.browser:
            return
        if self.who == "you":
            self.browser.hand_back()
        else:
            self.browser.take_control("")

    def _touched(self):
        """You clicked or typed in the page: if the agent was driving, you take over."""
        self._hold_until = 0.0
        if self.who == "agent" and self.browser:
            self.browser.take_control("")

    def _on_turn(self, why: str):
        QApplication.alert(self, 0)
        self.raise_()
        self.activateWindow()
        self.shot.setFocus()

    def _show_url(self, url: str):
        if not self.address.hasFocus():
            self.address.setText(url)
            self.address.setCursorPosition(0)        # show the start of the address, not the end

    def _go_address(self):
        if self.browser:
            self._touched()
            self.browser.go_to(self.address.text())
            self.shot.setFocus()

    def _step_clicked(self, item: QListWidgetItem):
        self._hold_until = time.monotonic() + 5     # let you look at that step first
        self._show_step(item)

    def _show_step(self, item: Optional[QListWidgetItem], _prev=None):
        if not item:
            return
        if self.state == "working" and time.monotonic() >= self._hold_until:
            return                                    # the live view is showing
        path = item.data(Qt.UserRole)
        if path and Path(path).exists():
            self.shot.show_file(path)

    def _on_job_done(self, answer: str, run_dir):
        self.jobs_finished += 1
        self._hold_until = 0.0
        if self._batch_job_ended(answer):
            return
        self._finish(answer, run_dir, ok=True)
        self.set_state("ready", f"Done in {self.steps.count()} steps.")

    def _on_job_failed(self, msg: str, run_dir):
        self.jobs_finished += 1
        self._hold_until = 0.0
        if self._batch_job_ended(""):
            return
        self._finish(msg, run_dir, ok=False)
        self.set_state("ready", "The job stopped. Details are in the answer window.")

    def _finish(self, text: str, run_dir, ok: bool):
        self.answer_text = text
        self._answer_ok = ok
        if run_dir:
            self.run_dir = Path(run_dir)
            if self._last_frame:                  # keep the page as the job ended
                try:
                    self.run_dir.mkdir(parents=True, exist_ok=True)
                    (self.run_dir / FINAL_NAME).write_bytes(self._last_frame)
                except OSError:
                    pass
        first = next((line.strip(" -*#") for line in text.splitlines() if line.strip()), "")
        self.answer.setText(first or "No answer came back")
        self.answer.setToolTip(text)
        self.took_text = took_words(time.monotonic() - self._job_started) if self._job_started else ""
        self.answer_took.setText(f"Took {self.took_text}" if self.took_text else "")
        self.open_answer_btn.setEnabled(True)
        self.show_answer()

    def show_answer(self):
        if self.answer_window is None:
            self.answer_window = AnswerWindow(self)
        self.answer_window.show_result(self.job_text, self.answer_text, self.run_dir, self._step_pics,
                                       ok=getattr(self, "_answer_ok", True), took=self.took_text)

    def showEvent(self, e):
        # Never open bigger than the screen.
        screen = self.screen().availableGeometry() if self.screen() else None
        if screen and (self.width() > screen.width() or self.height() > screen.height()):
            self.resize(min(self.width(), screen.width() - 20), min(self.height(), screen.height() - 40))
            self.move(screen.topLeft())
        super().showEvent(e)

    # ---------- settings / close ----------

    def open_settings(self):
        dlg = SettingsDialog(self, self.cfg)
        if dlg.exec() != QDialog.Accepted:
            return
        restart = dlg.apply()
        if self.state == "working":
            return
        if dlg.browser_changed:
            self.close_browser()
        if restart or self.state == "error":
            self.server.stop()
            self.server = self._make_server()
            self.begin()
        elif dlg.browser_changed:
            self.open_browser()

    def closeEvent(self, e):
        self._cancel_setup = True
        if self.runner and self.runner.busy():
            self.runner.stop()
        self.close_browser()
        self.server.stop()
        super().closeEvent(e)


def _open(path: Path):
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(str(path))  # noqa: S606 - opens Explorer
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])
