"""The Drive page: the browser with its sign on the left; the job, its steps and the answer on the right."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QHBoxLayout, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
                               QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from ..browser import VIEW_H, VIEW_W
from . import theme
from .live_view import LiveView
from .widgets import BrowserFrame, DriverSign, one_line

EDGE = 5                 # the coloured edge round the browser
SIDE_MIN, SIDE_MAX = 340, 520


class JobBox(QPlainTextEdit):
    """The job, in plain words. Ctrl+Enter runs it."""

    def __init__(self, on_run):
        super().__init__()
        self.on_run = on_run
        self.setTabChangesFocus(True)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and e.modifiers() & Qt.ControlModifier:
            self.on_run()
            return
        super().keyPressEvent(e)


class DrivePage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.split = QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self._browser())
        self.split.addWidget(self._side())
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self._dragged = False                 # once you drag the divider, it stays where you put it
        self.split.splitterMoved.connect(lambda *_: setattr(self, "_dragged", True))
        lay.addWidget(self.split)

    # ---------- the browser ----------

    def _browser(self) -> QWidget:
        self.frame = BrowserFrame()
        lay = QVBoxLayout(self.frame)
        lay.setContentsMargins(EDGE, EDGE, EDGE, EDGE)
        lay.setSpacing(0)
        self.sign = DriverSign()
        self.live_btn = QPushButton("Back to the live page")
        self.control_btn = QPushButton("Take control")
        self.sign.add_button(self.live_btn)
        self.sign.add_button(self.control_btn)
        self.live_btn.hide()
        self.control_btn.hide()
        lay.addWidget(self.sign)

        self.bar = QWidget()
        nav = QHBoxLayout(self.bar)
        nav.setContentsMargins(5, 6, 7, 6)
        nav.setSpacing(3)
        self.back_btn, self.fwd_btn, self.reload_btn = QPushButton(), QPushButton(), QPushButton()
        for b, name, tip in ((self.back_btn, "back", "Back"), (self.fwd_btn, "forward", "Forward"),
                             (self.reload_btn, "reload", "Reload")):
            b.setObjectName("icon")
            b.setIcon(theme.icon(name, theme.TEXT))
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            nav.addWidget(b)
        nav.addSpacing(5)
        self.address = QLineEdit()
        self.address.setObjectName("addressBar")
        self.address.setAccessibleName("Address")
        self.address.setPlaceholderText("Type an address or a search and press Enter")
        self.address.addAction(theme.icon("search", theme.MUTED, 16), QLineEdit.LeadingPosition)
        self.address.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        nav.addWidget(self.address, 1)
        nav.addSpacing(8)
        self.zoom_out_btn, self.zoom_btn, self.zoom_in_btn = QPushButton("−"), QPushButton(), QPushButton("+")
        for b, tip in ((self.zoom_out_btn, "Zoom out (Ctrl+minus or Ctrl+scroll)"),
                       (self.zoom_btn, "Back to 100% (Ctrl+0)"),
                       (self.zoom_in_btn, "Zoom in (Ctrl+plus or Ctrl+scroll)")):
            b.setObjectName("icon")
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            nav.addWidget(b)
        self.zoom_out_btn.setStyleSheet("font-size:20px;")
        self.zoom_in_btn.setStyleSheet("font-size:20px;")
        self.zoom_btn.setStyleSheet("min-width:52px; max-width:52px;")
        nav.addSpacing(8)
        self.record_btn = QPushButton()
        self.record_btn.setToolTip("Teach by showing: do a job yourself in the browser and I'll write down\n"
                                   "each click, typing and scroll, so it can be replayed without the model")
        self.show_recording(False)
        self.record_btn.setEnabled(False)
        nav.addWidget(self.record_btn)
        lay.addWidget(self.bar)

        self.shot = LiveView()
        self.shot.setAccessibleName("The browser's page")
        lay.addWidget(self.shot, 1)
        return self.frame

    def show_recording(self, on: bool) -> None:
        self.record_btn.setText("  Stop recording" if on else "  Record")
        self.record_btn.setObjectName("stop" if on else "danger")
        self.record_btn.setIcon(theme.icon("stop" if on else "record", "#FFFFFF" if on else theme.RED, 14))
        self.record_btn.style().unpolish(self.record_btn)
        self.record_btn.style().polish(self.record_btn)

    # ---------- the job, the steps and the answer ----------

    def _side(self) -> QWidget:
        side = QWidget()
        side.setMinimumWidth(SIDE_MIN)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        job, jl = theme.card(spacing=8, margins=(14, 12, 14, 14))
        head = QHBoxLayout()
        head.addWidget(theme.label("Job for the agent", "h2"))
        head.addStretch()
        self.save_job_btn = QPushButton("Save this job")
        self.save_job_btn.setObjectName("small")
        self.save_job_btn.setToolTip("Keep the job in the box as a quick job, so next time it's one click")
        head.addWidget(self.save_job_btn)
        jl.addLayout(head)
        self.job = JobBox(lambda: self.run_btn.click())
        self.job.setPlaceholderText("Say what to do in plain words, e.g. Go to bom.gov.au and tell me "
                                    "tomorrow's Gold Coast forecast")
        self.job.setAccessibleName("Job for the agent")
        self.job.setFixedHeight(92)
        jl.addWidget(self.job)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.run_btn = QPushButton("  Run job")
        self.run_btn.setObjectName("primary")
        self.run_btn.setIcon(theme.icon("play", "#FFFFFF", 15))
        self.run_btn.setToolTip("Ctrl+Enter in the box does the same")
        self.stop_btn = QPushButton("  Stop")
        self.stop_btn.setObjectName("stop")
        self.stop_btn.setEnabled(False)
        self._stop_icon(False)
        for b in (self.run_btn, self.stop_btn):
            b.setMinimumHeight(40)
        row.addWidget(self.run_btn, 2)
        row.addWidget(self.stop_btn, 1)
        jl.addLayout(row)
        lay.addWidget(job)

        work, wl = theme.card(spacing=8, margins=(14, 10, 8, 10))
        tabs = QHBoxLayout()
        tabs.setSpacing(18)
        self.quick_tab, self.steps_tab = QPushButton("Quick jobs"), QPushButton("Steps")
        for i, b in enumerate((self.quick_tab, self.steps_tab)):
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=i: self.show_tab(k))
            tabs.addWidget(b)
        tabs.addStretch()
        wl.addLayout(tabs)
        self.work = QStackedWidget()
        self.work.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.quick_box = QWidget()
        self.quick_box.setObjectName("clear")
        self.quick_list = QVBoxLayout(self.quick_box)
        self.quick_list.setContentsMargins(0, 0, 6, 0)
        self.quick_list.setSpacing(6)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(self.quick_box)
        self.steps = theme.StepList("Each step the agent takes shows up here. Click one to see what it saw.")
        self.steps.setAccessibleName("Steps")
        self.work.addWidget(scroll)
        self.work.addWidget(self.steps)
        wl.addWidget(self.work, 1)
        lay.addWidget(work, 1)
        self.show_tab(0)

        ans, al = theme.card(spacing=6, margins=(14, 10, 14, 14))
        head = QHBoxLayout()
        head.addWidget(theme.label("Answer", "h2"))
        head.addStretch()
        self.answer_took = theme.label("", "small")
        head.addWidget(self.answer_took)
        al.addLayout(head)
        self.answer = one_line(theme.label("It opens in its own window when a job is done.", "muted"))
        al.addWidget(self.answer)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.open_answer_btn = QPushButton("Open answer")
        self.open_answer_btn.setObjectName("primary")
        self.open_answer_btn.setEnabled(False)
        self.folder_btn = QPushButton("  Run folder")
        self.folder_btn.setIcon(theme.icon("folder", theme.TEXT, 16))
        self.folder_btn.setToolTip("Open the folder with every step's picture from this job")
        row.addWidget(self.open_answer_btn, 3)
        row.addWidget(self.folder_btn, 2)
        al.addLayout(row)
        lay.addWidget(ans)
        return side

    def _stop_icon(self, on: bool) -> None:
        self.stop_btn.setIcon(theme.icon("stop", "#FFFFFF" if on else "#98A2AB", 13))

    def set_busy(self, busy: bool) -> None:
        self.stop_btn.setEnabled(busy)
        self._stop_icon(busy)

    def show_tab(self, which: int) -> None:
        """0: the quick jobs, 1: the steps."""
        (self.steps_tab if which else self.quick_tab).setChecked(True)
        self.work.setCurrentIndex(which)

    def count_steps(self) -> None:
        n = self.steps.count()
        self.steps_tab.setText(f"Steps ({n})" if n else "Steps")

    # ---------- the browser gets as much room as its page can use, the rest goes to the side ----------

    def fit_browser(self) -> None:
        if self._dragged or not self.isVisible():
            return
        room = self.split.width() - self.split.handleWidth()
        page_h = self.split.height() - 2 * EDGE - self.sign.height() - self.bar.sizeHint().height()
        want = round(page_h * VIEW_W / VIEW_H) + 2 * EDGE
        side = max(SIDE_MIN, min(SIDE_MAX, room - want))
        self.split.setSizes([room - side, side])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit_browser()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self.fit_browser)
