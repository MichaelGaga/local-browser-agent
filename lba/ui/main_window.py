"""The app window: the rail of pages, the status line, and everything the pages' buttons do."""

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from ..about import APP_NAME, VERSION
from ..browser import VIEW_H, VIEW_W, ZOOMS, BrowserSession
from ..config import Config
from ..paths import log_path, runs_dir
from ..runner import JobRunner, Step
from .. import batch, history, quick_jobs, recorder, winthumb
from ..replayer import Replay
from ..remote import RemoteError, RemoteServer
from ..server import LlamaServer, ServerError
from ..setup_steps import SetupError, everything_ready, gpu_info, run_all
from . import theme
from .answer_window import FINAL_NAME, AnswerWindow
from .dialogs import AskDialog, FillDialog, RecordingDialog, WhereDialog
from .drive_page import DrivePage
from .guide import Guide, GuideStep
from .history_page import HistoryPage
from .jobs_page import JobsPage
from .leads_page import LeadsPage
from .settings_page import SettingsPage
from .update_bar import UpdateBar
from .widgets import Notice, Rail, one_line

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


NO_BROWSER = "The browser isn't open"
PILL = {"setup": (theme.YELLOW, "Setting up"), "loading": (theme.YELLOW, "Loading model"),
        "ready": (theme.GREEN, "Ready"), "working": (theme.BLUE, "Working"),
        "error": (theme.RED, "Needs attention")}


class Bridge(QObject):
    """Carries messages from worker threads to the window."""
    later = Signal(int, object)       # from setting up or starting the model: which go it was, and what to do
    step = Signal(object)
    frame = Signal(bytes)             # a live picture of the browser
    driver = Signal(str, str)         # who drives now ("idle", "agent", "you"), and why
    turn = Signal(str)                # the page needs you (e.g. a "prove you're human" check)
    url = Signal(str)
    browser_failed = Signal(str)
    question = Signal(str)
    job_done = Signal(str, object)
    job_failed = Signal(str, object)
    secret_typed = Signal()            # a password was typed while recording, and left out
    recorded = Signal(object)          # one step written down while you record
    recording_done = Signal(object)    # the list of steps, when you press Stop recording


def recording_job(rec: recorder.Recording) -> quick_jobs.QuickJob:
    """A recording's fill-ins, as a quick job, so the usual fill-in pop-up can ask for them."""
    blanks = tuple(quick_jobs.Blank(b.name, b.question, b.default, "several? split them with commas",
                                    tuple(b.choices)) for b in rec.blanks)
    return quick_jobs.QuickJob(rec.title, "", f"Replays your recording, {len(rec.acts)} steps, "
                               "without the model. Put several, split by commas, to run it for each.", blanks)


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
        self._go_number = 0                   # goes up each time the model is set up or started again
        self._setup_thread: Optional[threading.Thread] = None
        self._run_when_open = ""              # the job to run as soon as the browser is open
        self._answer_box = {}
        self.answer_text = ""
        self.job_text = ""
        self.took_text = ""
        self._job_started = 0.0
        self._last_frame: Optional[bytes] = None
        self._step_pics: list[tuple[str, Optional[str]]] = []
        self._replaying = ""                  # the recording being replayed, if any
        self._settings_wait = None            # settings saved while a job ran: (model changed, browser changed)
        self.answer_window: Optional[AnswerWindow] = None
        self.batch: Optional[batch.Batch] = None
        self.recording = False
        self.looking = False                  # True while you look at an older step's picture
        self._look_at = ("", "")              # which step that is, and what it did
        self.browser: Optional[BrowserSession] = None
        self.who, self.why = "idle", ""
        self.quick_chips = []

        self.setWindowTitle(f"{APP_NAME}  ·  {VERSION}")
        self.setMinimumSize(1120, 660)
        self.resize(1400, 860)
        theme.apply(QApplication.instance())
        self.setStyleSheet(theme.stylesheet())
        self._build()
        self._wire()
        self.guide = Guide(self, self._guide_steps(), self.cfg.guide_done, self.cfg.save,
                           page=lambda: self.page, avoid=self._pane_rect)
        QTimer.singleShot(200, self.begin)

    def _make_server(self):
        return RemoteServer(self.cfg) if self.cfg.server_mode == "remote" else LlamaServer(self.cfg)

    @property
    def far(self) -> bool:
        return self.cfg.server_mode == "remote"

    # ---------- layout ----------

    def _build(self):
        root = QWidget()
        root.setObjectName("pages")
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.rail = Rail()
        self.rail.picked.connect(self.go)
        self.rail.guide_btn.clicked.connect(lambda: self.guide.restart())
        self.update_btn = self.rail.update_btn
        self.update_btn.clicked.connect(lambda: self.update_bar.check())
        lay.addWidget(self.rail)

        right = QVBoxLayout()
        right.setSpacing(0)
        lay.addLayout(right, 1)
        body = QVBoxLayout()
        body.setContentsMargins(14, 12, 14, 12)
        body.setSpacing(10)
        self.update_bar = UpdateBar(self, lambda: self.state == "working" or self.recording or self.batch is not None)
        body.addWidget(self.update_bar)
        self.notice = Notice()
        body.addWidget(self.notice)

        self.drive = d = DrivePage()
        self.jobs = JobsPage({"record": self.record_from_jobs, "quick": self.use_quick_job, "run": self._run_text,
                              "edit": self.edit_job, "delete": self._ask_delete_job, "replay": self.use_recording,
                              "delete_recording": self._ask_delete_recording})
        self.leads = LeadsPage(self.start_batch, self.stop_job, lambda: self.go("drive"), _open)
        self.history = HistoryPage(self.run_again, self.can_run_again)
        self.settings = SettingsPage(self.cfg, self._settings_saved, _open)
        self.pages = {"drive": d, "jobs": self.jobs, "leads": self.leads, "history": self.history,
                      "settings": self.settings}
        self.stack = QStackedWidget()
        for page in self.pages.values():
            page.setFocusPolicy(Qt.StrongFocus)
            self.stack.addWidget(page)
        body.addWidget(self.stack, 1)
        right.addLayout(body, 1)

        # The line along the bottom: how the agent is, what it's doing, and where its model runs.
        foot = QFrame()
        foot.setObjectName("foot")
        foot.setFixedHeight(36)
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(14, 0, 14, 0)
        fl.setSpacing(12)
        self.pill = theme.label("", "pill")
        self.pill.setFixedHeight(24)
        self.status = one_line(theme.label("Starting"))       # long text never widens the window
        self.retry_btn = QPushButton("Try again")
        self.retry_btn.setObjectName("small")
        self.retry_btn.clicked.connect(self.begin)
        self.retry_btn.hide()
        self.gpu = theme.label("")
        self.gpu.hide()                # shows once there's something to say
        fl.addWidget(self.pill, 0, Qt.AlignVCenter)
        fl.addWidget(self.status, 1)
        fl.addWidget(self.retry_btn)
        fl.addWidget(self.gpu)
        right.addWidget(foot)

        # The Drive page's parts, by the names the rest of this file uses.
        self.shot, self.driver_bar, self.frame = d.shot, d.sign, d.frame
        self.control_btn, self.live_btn, self.record_btn = d.control_btn, d.live_btn, d.record_btn
        self.back_btn, self.fwd_btn, self.reload_btn, self.address = d.back_btn, d.fwd_btn, d.reload_btn, d.address
        self.zoom_out_btn, self.zoom_btn, self.zoom_in_btn = d.zoom_out_btn, d.zoom_btn, d.zoom_in_btn
        self.job, self.run_btn, self.stop_btn, self.save_job_btn = d.job, d.run_btn, d.stop_btn, d.save_job_btn
        self.steps, self.answer, self.answer_took = d.steps, d.answer, d.answer_took
        self.open_answer_btn, self.folder_btn = d.open_answer_btn, d.folder_btn
        self.shot.covered = self._guide_over_pane
        self.shot.on_zoom = self.zoom_step
        self.shot.on_touch = self._touched

        self.setCentralWidget(root)
        self.page = "drive"
        self.go("drive")
        self._build_quick_jobs()
        self._show_zoom()
        self.set_state("setup")
        self._show_driver("idle", "")

    def _wire(self):
        b = self.bridge
        b.later.connect(self._do_later)
        b.secret_typed.connect(lambda: self.say("Recording. Passwords and card numbers are left out, so sign in "
                                                "before you record."))
        b.step.connect(self._on_step)
        b.frame.connect(self._on_frame)
        b.driver.connect(self._show_driver)
        b.turn.connect(self._on_turn)
        b.url.connect(self._show_url)
        b.browser_failed.connect(self._on_browser_failed)
        b.question.connect(self._on_question)
        b.job_done.connect(self._on_job_done)
        b.job_failed.connect(self._on_job_failed)
        b.recorded.connect(self._on_recorded)
        b.recording_done.connect(self._on_recording_done)
        self.control_btn.clicked.connect(self._control_clicked)
        self.live_btn.clicked.connect(self.back_to_live)
        self.back_btn.clicked.connect(lambda: self.browser and self.browser.back())
        self.fwd_btn.clicked.connect(lambda: self.browser and self.browser.forward())
        self.reload_btn.clicked.connect(lambda: self.browser and self.browser.reload())
        self.address.returnPressed.connect(self._go_address)
        self.zoom_out_btn.clicked.connect(lambda: self.zoom_step(-1))
        self.zoom_in_btn.clicked.connect(lambda: self.zoom_step(1))
        self.zoom_btn.clicked.connect(lambda: self.zoom_step(0))
        self.record_btn.clicked.connect(self.toggle_recording)
        self.run_btn.clicked.connect(self.run_job)
        self.stop_btn.clicked.connect(self.stop_job)
        self.save_job_btn.clicked.connect(self.save_current_job)
        self.steps.itemClicked.connect(self._step_clicked)
        self.steps.currentItemChanged.connect(      # the arrow keys look through the steps too
            lambda item, _was: self._step_clicked(item) if item and self.steps.hasFocus() else None)
        self.folder_btn.clicked.connect(lambda: _open(self.run_dir or runs_dir()))
        self.open_answer_btn.clicked.connect(self.show_answer)

    def _guide_steps(self):
        steps = [
            GuideStep("setup", "Getting everything ready",
                      "First time only. On this PC I'm getting the agent's own browser. The model comes "
                      "from the PC you picked (or is downloaded here, about 9 GB, if it runs on this PC). "
                      "Nothing for you to do; it picks up where it left off if cut off.",
                      lambda: self.pill, lambda: self.state in ("ready", "working")),
            GuideStep("type", "Type a job",
                      "Say what to do in plain words, with the site if you know it. "
                      "One clear goal works best. Or press one of the quick jobs under the box.",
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
            GuideStep("page-jobs", "Every job you can run at a press",
                      "Press a button below to run one. Edit puts a saved job in the box so you can change it first. "
                      "To teach a new one by doing it yourself, press Record a new job.",
                      lambda: self.jobs.record_btn, lambda: False, button="Got it", page="jobs"),
            GuideStep("page-leads", "Pick, then press Start batch",
                      "Choose the kind of business and the suburbs. It works through them by itself and "
                      "adds each lead to that trade's spreadsheet on the right.",
                      lambda: self.leads.trade, lambda: False, button="Got it", page="leads"),
            GuideStep("page-history", "Every job you've run",
                      "Click one to read its answer and see its pictures. Run it again repeats it.",
                      lambda: self.history.find, lambda: False, button="Got it", page="history"),
            GuideStep("page-settings", "Change, then press Save settings",
                      "Nothing changes until you press Save settings. Undo changes puts it all back.",
                      lambda: self.settings.save_btn, lambda: False, button="Got it", page="settings"),
        ]
        if "answer" in self.cfg.guide_done or "watch" in self.cfg.guide_done:      # he knows the old layout
            steps.insert(0, GuideStep(
                "new-look", "Same app, new layout",
                "Everything you had is still here. Quick jobs sit under the job box. The leads batch, your "
                "saved jobs and recordings, and Settings have their own pages here, and History keeps "
                "every past job.",
                lambda: None if self.notice.isVisible() else self.rail,        # a problem comes first
                lambda: False, button="Got it", heading="NEW IN THIS VERSION"))
        return steps

    # ---------- pages ----------

    def go(self, page: str) -> None:
        if page != self.page and self.page == "settings" and self.settings.dirty:
            box = QMessageBox(QMessageBox.Question, "Save your settings?", "You changed some settings.", parent=self)
            save = box.addButton("Save settings", QMessageBox.AcceptRole)
            drop = box.addButton("Undo changes", QMessageBox.DestructiveRole)
            box.addButton("Keep editing", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is drop:
                self.settings.load()
            elif box.clickedButton() is not save or not self.settings.save():
                self.rail.buttons["settings"].setChecked(True)
                return
        self.page = page
        self.rail.buttons[page].setChecked(True)
        self.stack.setCurrentWidget(self.pages[page])
        self.pages[page].setFocus()           # not the first button on it, which would look picked

    def _dots(self) -> None:
        """The dots on the rail, so you can see from any page that something is going on."""
        turn = self.who == "you" and bool(self.why)
        busy = theme.RED if self.recording else theme.YELLOW if turn else \
            theme.BLUE if self.state == "working" else ""
        self.rail.buttons["drive"].set_dot(busy)
        self.rail.buttons["leads"].set_dot(theme.BLUE if self.batch is not None else "")

    # ---------- state ----------

    def set_state(self, state: str, text: str = ""):
        self.state = state
        color, words = PILL[state]
        self.pill.setText(words)
        self.pill.setStyleSheet(f"background:{color}; color:{theme.ink_on(color)};")
        if text:
            self.say(text)
        busy = state == "working"
        self.run_btn.setEnabled(state == "ready" and not self.recording and self.batch is None)
        self.drive.set_busy(busy)
        if busy:
            self.drive.show_tab(1)
        self.job.setReadOnly(busy)
        self.retry_btn.setVisible(state == "error")
        self._enable_jobs()

    def _enable_jobs(self) -> None:
        busy = self.state == "working" or self.recording or self.batch is not None
        for chip in self.quick_chips:
            chip.setEnabled(not busy)
        self.record_btn.setEnabled(self.recording or (not busy and self.browser is not None))
        self.jobs.set_enabled(not busy, not busy and self.browser is not None)
        self.leads.set_ready(self.state == "ready" and not self.recording, self.batch is not None)
        self.leads.show_batch(self.batch)
        self.history.update_buttons()
        self._dots()

    def say(self, text: str) -> None:
        self.status.setText(text)
        self.status.setToolTip(text)

    def _update_gpu(self, used: Optional[float] = None):
        self.gpu.show()
        if self.far:
            txt = f"Model on {self.cfg.server_address or 'the other PC'}"
            if used:
                txt += f", using {used:.1f} GB there"
            self.gpu.setText(txt)
            return
        g = gpu_info()
        if not g:
            self.gpu.setText("No NVIDIA card found")
            return
        txt = f"{g['name']}"
        if used is not None:
            txt += f", model using {used:.1f} GB (cap {self.cfg.vram_cap_gb:.0f} GB)"
        self.gpu.setText(txt)

    # ---------- setup and model ----------

    def _new_go(self):
        """Setting up and starting the model happen on their own thread. A new go makes the one before it
        stop, and whatever that one still says is ignored. Returns (tell the window, was it called off)."""
        self._go_number += 1
        mine = self._go_number
        return (lambda do, *a: self.bridge.later.emit(mine, lambda: do(*a))), (lambda: mine != self._go_number)

    def _do_later(self, go: int, do) -> None:
        if go == self._go_number:
            do()

    def begin(self):
        self.notice.done()
        if not self.cfg.server_mode:
            if WhereDialog(self, self.cfg).exec() != QDialog.Accepted:
                self.set_state("error", "Pick where the model runs in Settings to get started.")
                return
            self.settings.load()
            self.server = self._make_server()
            self.cfg.guide_done.append("new-look")       # a new install never saw the old layout
            self.cfg.save()
        self._update_gpu()
        if everything_ready(self.cfg):
            self.start_server()
            return
        self.set_state("setup", "Downloading what the agent needs (first run only)")
        self.notice.progress("Getting everything ready", "Downloading what the agent needs (first run only)", 0.0)
        tell, off = self._new_go()
        before = self._setup_thread

        def work():
            if before is not None:
                before.join()               # two downloads into one file would spoil it
            try:
                run_all(self.cfg, lambda f, t: tell(self._on_setup_progress, f, t), off)
                tell(self._on_setup_done, "")
            except SetupError as e:
                tell(self._on_setup_done, str(e))
            except Exception as e:
                tell(self._on_setup_done, f"Setup hit a problem: {e}")
        self._setup_thread = threading.Thread(target=work, daemon=True)
        self._setup_thread.start()

    def _on_setup_progress(self, frac: float, text: str):
        self.notice.progress("Getting everything ready", text, frac)
        self.say(text)

    def _on_setup_done(self, err: str):
        self.notice.done()
        if err:
            self.set_state("error", err)
            self.notice.problem("Setup didn't finish", err, [("Try again", self.begin),
                                                             ("Change settings", self.open_settings)])
            return
        self.start_server()

    def open_browser(self):
        """Opens the shared browser (once). It stays open between jobs."""
        if self.browser is not None:
            return
        if self.notice.title.text() == NO_BROWSER:
            self.notice.done()
        b = self.bridge
        self.shot.show_message("Opening the browser")
        self.browser = BrowserSession(self.cfg, on_frame=b.frame.emit, on_driver=b.driver.emit,
                                      on_turn=b.turn.emit, on_url=b.url.emit,
                                      on_failed=b.browser_failed.emit)
        self.shot.session = self.browser
        self.browser.start()
        self._enable_jobs()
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

    def _pane_rect(self) -> QRect:
        """Where the page shows, inside this window. Empty when another page is open."""
        if not self.shot.isVisible():
            return QRect()
        return QRect(self.shot.mapTo(self, QPoint(0, 0)), self.shot.size())

    def _guide_over_pane(self) -> bool:
        """Windows draws Chrome above everything in its spot, so step aside for the guide."""
        guide = getattr(self, "guide", None)
        if guide is None:
            return False
        pane = self._pane_rect()
        return any(w.isVisible() and pane.intersects(w.geometry()) for w in (guide.bubble, guide.ring))

    def _try_direct_view(self):
        """Find the app's Chrome window and draw it straight into the pane. If it can't
        be found, the pane keeps showing the live picture."""
        if self.browser is None or self.shot.thumb:
            return
        hwnd = winthumb.find_chrome_window() if self.browser.is_open else None
        if hwnd:
            winthumb.off_taskbar(hwnd)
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
            self._set_recording(False)
        if self.browser is not None:
            self.shot.detach_thumb()
            self.browser.close()
            self.browser = None
            self.shot.session = None
            self.looking = False
            self._last_frame = None
            self.shot.show_message("The browser is closed")
            self._show_sign()
        self._enable_jobs()

    def _on_browser_failed(self, err: str):
        if self.browser is None or self.browser.error != err:      # one that's already been replaced
            return
        self.close_browser()                  # a running job ends with it, and says why
        self.shot.show_message(err)
        self.say(err)
        self.notice.problem(NO_BROWSER, err, [("Open it again", self.open_browser)])

    def start_server(self):
        self.open_browser()
        self.set_state("loading", "Connecting to the other PC" if self.far
                       else "Loading the model onto your graphics card")
        tell, off = self._new_go()
        server, far = self.server, self.far

        def work():
            try:
                if far:
                    used = server.start(lambda t: tell(self.say, t),
                                        lambda f, t: tell(self._on_setup_progress, f, t), off)
                else:
                    used = server.start(lambda t: tell(self.say, t))
                tell(self._on_server_ready, used)
            except (ServerError, RemoteError) as e:
                tell(self._on_server_failed, str(e))
            except Exception as e:
                tell(self._on_server_failed, f"The model didn't start: {e}")
        threading.Thread(target=work, daemon=True).start()

    def _on_server_ready(self, used: Optional[float]):
        if self.browser is not None or self.notice.title.text() != NO_BROWSER:
            self.notice.done()
        self._update_gpu(used)
        if self.far:
            size = f", using {used:.1f} GB there" if used else ""
            self.set_state("ready", f"Connected to {self.cfg.server_address}{size}. Type a job and press Run job.")
            return
        over = used > self.cfg.vram_cap_gb
        note = (f"Over your {self.cfg.vram_cap_gb:.0f} GB cap. Pick a lighter model in Settings."
                if over else "Type a job and press Run job.")
        if self.cfg.share_on_network:
            note = f"Shared on your network: on the laptop, use address {self.server.shared_address()}. " + note
        self.set_state("ready", f"Model ready ({used:.1f} GB). {note}")

    def _on_server_failed(self, err: str):
        self.set_state("error", err)
        if self.far:
            self.notice.problem("Couldn't use the other PC's model", err,
                                [("Try again", self.start_server), ("Change settings", self.open_settings)])
            return
        self.notice.problem("The model didn't start", err,
                            [("Try again", self.start_server), ("Change settings", self.open_settings),
                             ("Open the log", lambda: _open(log_path().parent))])

    # ---------- quick jobs ----------

    def _build_quick_jobs(self):
        """The one-press jobs under the job box: the built-in ones, then his saved ones and recordings.
        The Jobs page shows the same ones with more room."""
        rows = self.drive.quick_list
        while rows.count():
            item = rows.takeAt(0)
            if item.widget():
                item.widget().hide()          # gone at once, even before Qt gets round to deleting it
                item.widget().deleteLater()
        self.quick_chips = []
        for job in quick_jobs.BUILT_IN:
            chip = self._chip(job.title, job.tip)
            chip.clicked.connect(lambda _=False, j=job: self.use_quick_job(j))
        chip = self._chip("Leads batch", "Leads for many suburbs in one go, saved to one spreadsheet")
        chip.clicked.connect(lambda: self.go("leads"))
        for saved in self.cfg.saved_jobs:
            chip = self._chip(saved["title"], saved["text"] + "\n\nRight-click to delete.", saved=True)
            chip.clicked.connect(lambda _=False, t=saved["text"]: self._run_text(t))
            chip.setContextMenuPolicy(Qt.CustomContextMenu)
            chip.customContextMenuRequested.connect(
                lambda _pos, t=saved["text"], c=chip: self._saved_menu(c, t))
        recordings = recorder.load_all()
        for rec in recordings:
            chip = self._chip("\u25B6 " + quick_jobs.short_title(rec.title, 34),
                              f"Your recording: {len(rec.acts)} steps, replayed without the model."
                              "\n\nRight-click to delete.")
            chip.clicked.connect(lambda _=False, r=rec: self.use_recording(r))
            chip.setContextMenuPolicy(Qt.CustomContextMenu)
            chip.customContextMenuRequested.connect(
                lambda _pos, r=rec, c=chip: self._recording_menu(c, r))
        rows.addStretch()
        self.jobs.rebuild(self.cfg.saved_jobs, recordings)
        self._enable_jobs()

    def _chip(self, title: str, tip: str, saved: bool = False) -> QPushButton:
        chip = QPushButton(("\u2605 " if saved else "") + title)
        chip.setObjectName("pick")
        chip.setToolTip(tip)
        chip.setCursor(Qt.PointingHandCursor)
        self.drive.quick_list.addWidget(chip)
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
        self.go("drive")
        self.job.setPlainText(text)
        if self.run_btn.isEnabled():
            self.run_job()
        else:
            self.say("The job is in the box. Press Run job once the agent is ready.")

    def edit_job(self, text: str):
        """Put a saved job in the box, ready to change before running it."""
        self.go("drive")
        if self.state == "working":
            self.say("Wait for the running job to finish, then edit that one.")
            return
        self.job.setPlainText(text)
        self.job.setFocus()
        self.say("Change what you like, then press Run job.")

    def save_current_job(self):
        ok, msg = quick_jobs.add_saved(self.cfg.saved_jobs, self.job.toPlainText())
        if ok:
            self.cfg.save()
            self._build_quick_jobs()
            self.drive.show_tab(0)             # so you see it land in the list
        self.say(msg)

    def _saved_menu(self, chip: QPushButton, text: str):
        menu = QMenu(self)
        gone = menu.addAction("Delete this saved job")
        if menu.exec(chip.mapToGlobal(chip.rect().bottomLeft())) is gone:
            self.delete_saved_job(text)

    def _ask_delete_job(self, text: str):
        if self._sure("Delete this saved job?", text):
            self.delete_saved_job(text)

    def _sure(self, question: str, what: str) -> bool:
        return QMessageBox.question(self, "Delete?", f"{question}\n\n{theme.fit_text(what, 14, 420)}") \
            == QMessageBox.Yes

    def delete_saved_job(self, text: str):
        self.cfg.saved_jobs = [s for s in self.cfg.saved_jobs if s.get("text") != text]
        self.cfg.save()
        self._build_quick_jobs()
        self.say("Deleted that saved job.")

    # ---------- past jobs ----------

    def _recording_named(self, title: str) -> Optional[recorder.Recording]:
        """By its whole name, or by the start of it, which is all an old run folder kept."""
        all_ = recorder.load_all()
        return next((r for r in all_ if r.title == title), None) or \
            next((r for r in all_ if recorder.safe_name(r.title)[:30] == recorder.safe_name(title)[:30]), None)

    def can_run_again(self, run: history.PastRun) -> bool:
        if self.state == "working" or self.recording or self.batch is not None:
            return False
        return self._recording_named(run.recording) is not None if run.recording else bool(run.job)

    def run_again(self, run: history.PastRun):
        if run.recording:
            self.use_recording(self._recording_named(run.recording))
        else:
            self._run_text(run.job)

    # ---------- leads batch ----------

    def start_batch(self):
        if self.state != "ready":
            self.say("Start the batch once the agent is ready.")
            return
        self.batch = self.leads.make()
        self.go("drive")
        self._next_in_batch()

    def _next_in_batch(self):
        b = self.batch
        if b is None:
            return
        if b.finished():
            self.batch = None
            self.job_text = f"Leads batch: {b.trade}"
            self._job_started = self._batch_started
            self.run_dir = b.sheet.path.parent        # "Run folder" opens the spreadsheet's folder
            self._finish(b.summary(), None, ok=True)
            self.set_state("ready", f"Batch done: {len(b.found)} new leads")
            self._late_settings()
            return
        if b.done == 0:
            self._batch_started = time.monotonic()
        self.job.setPlainText(b.job_text())
        self.run_job()
        if self.state == "working":
            self.say(b.progress())
            self.answer.setText(b.progress())
        else:                                 # the browser wasn't open yet; try again shortly
            QTimer.singleShot(3000, self._next_in_batch)

    def _batch_job_ended(self, answer: str, run_dir) -> bool:
        """After each job in a batch: save its leads and start the next suburb. True if handled."""
        b = self.batch
        if b is None:
            return False
        where = b.current
        self._keep_run(run_dir, answer or "This one stopped before it had an answer.", bool(answer),
                       title=f"Leads batch: {b.trade} in {where}")
        new = b.record(answer, ok=bool(answer))
        self.leads.refresh_sheets()
        self.set_state("ready", f"{where}: {len(new)} new leads")
        QTimer.singleShot(1500, self._next_in_batch)
        return True

    # ---------- teach by showing ----------

    def record_from_jobs(self):
        self.go("drive")
        if not self.recording:
            self.toggle_recording()

    def _set_recording(self, on: bool):
        self.recording = on
        self.drive.show_recording(on)
        self.set_state(self.state)
        self._show_sign()

    def toggle_recording(self):
        if self.recording:
            self.record_btn.setEnabled(False)
            fut = self.browser.stop_recording()
            fut.add_done_callback(lambda f: self.bridge.recording_done.emit(
                f.result() if not f.cancelled() and f.exception() is None else []))
            return
        if self.browser is None or not self.browser.is_open or self.state == "working":
            self.say("Open the browser first, then press Record.")
            return
        self._clear_steps()
        self._set_recording(True)
        self.browser.take_control("")
        self.browser.start_recording(self.bridge.recorded.emit, self.bridge.secret_typed.emit)
        self.say("Recording. Do the job yourself in the browser, then press Stop recording.")
        self.shot.setFocus()

    def _clear_steps(self):
        self.back_to_live()
        self.steps.clear()
        self.drive.count_steps()
        self.drive.show_tab(1)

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
        self.drive.count_steps()

    def _on_recording_done(self, acts):
        self._set_recording(False)
        if self.browser and self.who == "you":
            self.browser.hand_back()
        if not acts:
            self.say("Nothing was recorded.")
            return
        dlg = RecordingDialog(self, acts)
        if dlg.exec() != QDialog.Accepted:
            self.say("Recording thrown away.")
            return
        rec = dlg.result_recording()
        rec.save()
        self._build_quick_jobs()
        self.drive.show_tab(0)
        self.say(f"Saved “{rec.title}”. Press it under Quick jobs to replay it.")

    def _recording_menu(self, chip: QPushButton, rec: recorder.Recording):
        menu = QMenu(self)
        gone = menu.addAction("Delete this recording")
        if menu.exec(chip.mapToGlobal(chip.rect().bottomLeft())) is gone:
            self.delete_recording(rec)

    def _ask_delete_recording(self, rec: recorder.Recording):
        if self._sure("Delete this recording?", rec.title):
            self.delete_recording(rec)

    def delete_recording(self, rec: recorder.Recording):
        recorder.delete(rec.title)
        self._build_quick_jobs()
        self.say("Deleted that recording.")

    def use_recording(self, rec: recorder.Recording):
        answers = {}
        if rec.blanks:
            dlg = FillDialog(self, recording_job(rec))
            dlg.go.setText("Replay")
            if dlg.exec() != QDialog.Accepted:
                return
            answers = dlg.answers()
        self.replay(rec, recorder.runs_for(answers) if answers else [{}])

    def _job_begins(self, words: str, answer: str):
        """Clears the last job off the page, ready for a new one."""
        if self.batch is None:           # a batch leaves you on the page you're looking at
            self.go("drive")
        self._clear_steps()
        self.answer_text = ""
        self.job_text = words
        self._last_frame = None
        self._step_pics = []
        self._replaying = ""
        self.answer.setText(answer)
        self.answer_took.setText("")
        self._job_started = time.monotonic()
        self.open_answer_btn.setEnabled(False)
        self.jobs_started += 1

    def replay(self, rec: recorder.Recording, runs: list):
        if self.state != "ready" or self.browser is None or not self.browser.is_open:
            self.say("Replay once the agent and its browser are ready.")
            return
        self._job_begins(f"Replay: {rec.title}", "Replaying")
        self._replaying = rec.title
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
            self.say("Type a job in the box first.")
            self.job.setFocus()
            return
        if self.browser is None or (self.browser.ready.is_set() and not self.browser.is_open):
            self.close_browser()
            self.open_browser()
        if not self.browser.is_open:
            self.say("Opening the browser first. The job starts by itself once it's open.")
            if self.batch is None and not self._run_when_open:      # a batch tries again by itself
                self._run_when_open = job
                self._wait_for_browser()
            return
        self._run_when_open = ""
        self._job_begins(job, "Working on it")
        b = self.bridge
        self.runner = JobRunner(self.cfg, self.server.endpoint_config(),
                                on_step=b.step.emit, ask=self._ask_from_worker,
                                on_done=b.job_done.emit, on_error=b.job_failed.emit,
                                session=self.browser)
        self.run_dir = self.runner.start(job)
        self.set_state("working", "Working on your job")

    def _wait_for_browser(self):
        """Runs the job that was asked for while the browser was still opening."""
        job = self._run_when_open
        if self.browser is None or self.job.toPlainText().strip() != job or not self.run_btn.isEnabled():
            self._run_when_open = ""          # it couldn't open, or you've moved on
        elif self.browser.is_open:
            self.run_job()
        else:
            QTimer.singleShot(400, self._wait_for_browser)

    def stop_job(self):
        if self.batch:
            self.batch.stopped = True
            self.leads.show_batch(self.batch)
        if self.runner:
            self.runner.stop()
            self.say("Stopping")

    def _ask_from_worker(self, question: str) -> str:
        """Called on the worker thread; waits for the pop-up's answer."""
        done = threading.Event()
        self._answer_box = {"event": done, "reply": ""}
        self.bridge.question.emit(question)
        done.wait()
        return self._answer_box["reply"]

    def _on_question(self, question: str):
        self.say("Waiting for your OK")
        QApplication.alert(self, 0)
        reply = AskDialog(self, question).answer()
        self._answer_box["reply"] = reply
        self._answer_box["event"].set()
        self.say("Working on your job" if reply else "Stopping")

    def _on_step(self, step: Step):
        item = QListWidgetItem(f"{step.number}. {step.action}\n{step.thought[:220]}")
        item.setData(Qt.UserRole, str(step.screenshot) if step.screenshot else "")
        item.setData(theme.NUMBER, str(step.number))
        item.setData(theme.ACTION, step.action)
        item.setData(theme.THOUGHT, step.thought)
        item.setToolTip(step.thought)
        self._step_pics.append((f"Step {step.number}: {step.action}", str(step.screenshot) if step.screenshot else None))
        self.steps.addItem(item)
        if not self.looking:
            self.steps.blockSignals(True)         # moving on by itself isn't you picking a step
            self.steps.setCurrentItem(item)
            self.steps.blockSignals(False)
            self.steps.scrollToItem(item)
        self.drive.count_steps()
        if self.batch is None:                    # a batch says how far through the suburbs it is instead
            self.say(f"Step {step.number}: {step.action}")

    def _on_frame(self, data: bytes):
        self._last_frame = data
        if not self.looking:
            self.shot.show_bytes(data, live=True)

    # ---------- who drives ----------

    def _show_driver(self, who: str, why: str):
        self.who, self.why = who, why
        self._show_sign()
        self._dots()
        if who == "you" and not self.recording:
            self.say("You're driving. The agent waits for you.")
        elif who == "agent" and self.state == "working":
            self.say("The agent is driving again")

    def _show_sign(self):
        """The sign over the browser and the edge round it: one look at the colour says who drives."""
        key, why, step = self.who, self.why, ""
        if self.looking:
            key = "looking"
            step, why = self._look_at
        elif self.recording:
            key = "recording"
        elif self.who == "you" and self.why:
            key = "turn"
        self.driver_bar.show_state(key, why, step)
        self.frame.set_edge(self.driver_bar.color)
        self.live_btn.setVisible(self.looking)
        self.control_btn.setText("Hand back" if self.who == "you" else "Take control")
        self.control_btn.setVisible(self.who in ("agent", "you") and not self.looking and not self.recording)
        self.driver_bar.update()

    def _control_clicked(self):
        if not self.browser:
            return
        if self.who == "you":
            self.browser.hand_back()
        else:
            self.browser.take_control("")

    def _touched(self):
        """You clicked or typed in the page: if the agent was driving, you take over."""
        self.back_to_live()
        if self.who == "agent" and self.browser:
            self.browser.take_control("")

    def _on_turn(self, why: str):
        self.go("drive")
        self.back_to_live()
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
        """Show what the agent saw at that step. The live page comes back when you press the button for it."""
        path = item.data(Qt.UserRole)
        if path and Path(path).exists():
            self.looking = True
            self._look_at = str(item.data(theme.NUMBER)), str(item.data(theme.ACTION))
            self.shot.show_file(path)
            self._show_sign()

    def back_to_live(self):
        if not self.looking:
            return
        self.looking = False
        if self._last_frame:
            self.shot.show_bytes(self._last_frame, live=True)
        else:
            self.shot.show_live()
        self._show_sign()

    # ---------- when a job ends ----------

    def _on_job_done(self, answer: str, run_dir):
        self.jobs_finished += 1
        if self._batch_job_ended(answer, run_dir):
            return
        self._finish(answer, run_dir, ok=True)
        self.set_state("ready", f"Done in {self.steps.count()} step{'' if self.steps.count() == 1 else 's'}.")
        self._late_settings()

    def _on_job_failed(self, msg: str, run_dir):
        self.jobs_finished += 1
        if self._batch_job_ended("", run_dir):
            return
        self._finish(msg, run_dir, ok=False)
        self.set_state("ready", "The job stopped. Details are in the answer window.")
        self._late_settings()

    def _keep_run(self, run_dir, answer: str, ok: bool, title: str = ""):
        """Keeps the page as the job ended, and what History needs to show it later."""
        if not run_dir:
            return
        folder = Path(run_dir)
        if self._last_frame:
            try:
                folder.mkdir(parents=True, exist_ok=True)
                (folder / FINAL_NAME).write_bytes(self._last_frame)
            except OSError:
                pass
        took = took_words(time.monotonic() - self._job_started) if self._job_started else ""
        history.save(folder, title=title or self.job_text, job="" if self._replaying else self.job_text,
                     answer=answer, ok=ok, took=took, steps=self._step_pics, recording=self._replaying)

    def _finish(self, text: str, run_dir, ok: bool):
        self.answer_text = text
        self._answer_ok = ok
        if run_dir:
            self.run_dir = Path(run_dir)
        self._keep_run(run_dir, text, ok)
        self.answer.setText(history.first_line(text) or "No answer came back")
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
        self.go("settings")

    def _settings_saved(self):
        """Settings take effect at once, or when the running job is done."""
        changed = (self.settings.model_changed, self.settings.browser_changed)
        if self._settings_wait:
            changed = tuple(a or b for a, b in zip(changed, self._settings_wait, strict=True))
        if self.state == "working" or self.batch is not None or self.recording:
            self._settings_wait = changed
            self.say("Saved. It takes effect when this job is done.")
            return
        self._settings_wait = None
        self._use_settings(*changed)

    def _late_settings(self):
        if self._settings_wait:
            changed, self._settings_wait = self._settings_wait, None
            self._use_settings(*changed)

    def _use_settings(self, model_changed: bool, browser_changed: bool):
        if browser_changed:
            self.close_browser()
        if model_changed or self.state == "error":
            self._new_go()
            self.server.stop()
            self.server = self._make_server()
            self.begin()
        elif browser_changed:
            self.open_browser()
            self.say("Saved. The browser is opening again.")
        else:
            self.say("Saved.")

    def closeEvent(self, e):
        self._new_go()
        if self.runner and self.runner.busy():
            self.runner.stop()
        self.close_browser()
        self.server.stop()
        super().closeEvent(e)


def _open(path: Path):
    if not path.exists():
        path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(str(path))  # noqa: S606 - opens Explorer, or a spreadsheet in Excel
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])
