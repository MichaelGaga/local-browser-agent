"""The Leads page: pick a trade and suburbs, start the batch, and open the spreadsheets it fills."""

from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QProgressBar, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from .. import batch, quick_jobs
from ..paths import leads_dir
from . import theme
from .widgets import one_line

COLUMNS = 4


class LeadsPage(QWidget):
    def __init__(self, on_start: Callable[[], None], on_stop: Callable[[], None], on_watch: Callable[[], None],
                 open_path: Callable[[Path], None]):
        super().__init__()
        self.setObjectName("page")
        self.open_path = open_path
        self.ready, self.running = False, False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        head = QHBoxLayout()
        head.addWidget(theme.label("Leads", "h1"))
        head.addSpacing(8)
        head.addWidget(theme.label("Finds businesses on Google Maps with no website, one suburb after another. "
                                   "Nobody is listed twice.", "muted"), 0, Qt.AlignBottom)
        head.addStretch()
        lay.addLayout(head)

        self.now = QFrame()                        # shown while a batch runs
        self.now.setObjectName("notice")
        nl = QHBoxLayout(self.now)
        nl.setContentsMargins(16, 10, 12, 10)
        nl.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(5)
        self.now_text = theme.label("", "h3")
        self.now_bar = QProgressBar()
        self.now_bar.setTextVisible(False)
        col.addWidget(self.now_text)
        col.addWidget(self.now_bar)
        nl.addLayout(col, 1)
        watch = QPushButton("Watch it work")
        watch.clicked.connect(on_watch)
        self.stop_btn = QPushButton("Stop batch")
        self.stop_btn.setObjectName("stop")
        self.stop_btn.clicked.connect(on_stop)
        nl.addWidget(watch)
        nl.addWidget(self.stop_btn)
        self.now.hide()
        lay.addWidget(self.now)

        both = QHBoxLayout()
        both.setSpacing(12)
        both.addWidget(self._form(on_start), 3)
        both.addWidget(self._sheets(), 2)
        lay.addLayout(both, 1)
        self._check()

    # ---------- a new batch ----------

    def _form(self, on_start) -> QFrame:
        box, bl = theme.card(spacing=10)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.trade = QComboBox()
        self.trade.setEditable(True)
        self.trade.addItems(quick_jobs.TRADES)
        self.trade.setMaxVisibleItems(15)
        self.trade.setCurrentText("plumbers")
        self.trade.setMinimumWidth(200)
        self.trade.lineEdit().textChanged.connect(self._check)
        left = QVBoxLayout()
        left.setSpacing(5)
        left.addWidget(theme.label("What kind of business?", "field"))
        left.addWidget(self.trade)
        row.addLayout(left, 1)
        right = QVBoxLayout()
        right.setSpacing(5)
        right.addWidget(theme.label("How many per suburb?", "field"))
        group = QWidget()                          # its own box, so only one of the three is picked
        counts = QHBoxLayout(group)
        counts.setContentsMargins(0, 0, 0, 0)
        counts.setSpacing(6)
        self.count_btns = {}
        for n in ("3", "5", "10"):
            b = QPushButton(n)
            b.setObjectName("tick")
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setFixedSize(58, 36)
            counts.addWidget(b)
            self.count_btns[n] = b
        self.count_btns["5"].setChecked(True)
        right.addWidget(group)
        row.addSpacing(14)
        row.addLayout(right)
        bl.addLayout(row)
        bl.addSpacing(6)

        top = QHBoxLayout()
        self.picked = theme.label("", "field")
        top.addWidget(self.picked)
        top.addStretch()
        for words, on in (("Tick all", True), ("Untick all", False)):
            b = QPushButton(words)
            b.setObjectName("small")
            b.clicked.connect(lambda _=False, v=on: self.tick_all(v))
            top.addWidget(b)
        bl.addLayout(top)
        grid = QGridLayout()
        grid.setSpacing(6)
        self.places = {}
        for i, name in enumerate(quick_jobs.SUBURBS[1:]):        # every suburb, not "Gold Coast" itself
            b = QPushButton(name)
            b.setObjectName("tick")
            b.setCheckable(True)
            b.setChecked(True)
            b.setMinimumHeight(34)
            b.setCursor(Qt.PointingHandCursor)
            b.toggled.connect(self._check)
            grid.addWidget(b, i // COLUMNS, i % COLUMNS)
            self.places[name] = b
        for c in range(COLUMNS):
            grid.setColumnStretch(c, 1)
        bl.addLayout(grid)
        bl.addStretch(1)
        foot = QHBoxLayout()
        self.hint = theme.label("", "small", wrap=True)
        foot.addWidget(self.hint, 1)
        self.go = QPushButton()
        self.go.setObjectName("primary")
        self.go.setMinimumSize(220, 42)
        self.go.clicked.connect(on_start)
        foot.addWidget(self.go)
        bl.addLayout(foot)
        return box

    def tick_all(self, on: bool) -> None:
        for b in self.places.values():
            b.setChecked(on)

    def suburbs(self) -> list:
        return [name for name, b in self.places.items() if b.isChecked()]

    def _check(self, *_) -> None:
        if not hasattr(self, "go"):
            return
        n = len(self.suburbs())
        filled = bool(self.trade.currentText().strip()) and n > 0
        self.go.setEnabled(filled and self.ready and not self.running)
        self.go.setText(f"Start batch ({n} suburb{'s' if n != 1 else ''})")
        self.picked.setText(f"Suburbs ({n} of {len(self.places)} picked)")
        self.hint.setText("A batch is running." if self.running else
                          "Pick at least one suburb and a kind of business." if not filled else
                          "Runs by itself, one short job per suburb." if self.ready else
                          "You can start once the agent is ready.")

    def set_ready(self, ready: bool, running: bool) -> None:
        self.ready, self.running = ready, running
        self._check()

    def make(self) -> "batch.Batch":
        count = next(n for n, b in self.count_btns.items() if b.isChecked())
        return batch.Batch(self.trade.currentText().strip(), self.suburbs(), count)

    def show_batch(self, b: "batch.Batch | None") -> None:
        self.now.setVisible(b is not None)
        if b is not None:
            self.now_text.setText(b.progress() if not b.finished() else "Finishing the batch")
            self.now_bar.setRange(0, len(b.suburbs))
            self.now_bar.setValue(b.done)
            self.stop_btn.setEnabled(not b.stopped)

    # ---------- the spreadsheets ----------

    def _sheets(self) -> QFrame:
        box, bl = theme.card(spacing=8, margins=(18, 16, 10, 18))
        top = QHBoxLayout()
        top.addWidget(theme.label("Your spreadsheets", "h2"))
        top.addStretch()
        folder = QPushButton("  Leads folder")
        folder.setObjectName("small")
        folder.setIcon(theme.icon("folder", theme.TEXT, 15))
        folder.clicked.connect(lambda: self.open_path(leads_dir()))
        top.addWidget(folder)
        top.addSpacing(8)
        bl.addLayout(top)
        inner = QWidget()
        inner.setObjectName("clear")
        self.sheet_rows = QVBoxLayout(inner)
        self.sheet_rows.setContentsMargins(0, 0, 8, 0)
        self.sheet_rows.setSpacing(6)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(inner)
        bl.addWidget(scroll, 1)
        return box

    def refresh_sheets(self) -> None:
        while self.sheet_rows.count():
            w = self.sheet_rows.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        sheets = batch.saved_sheets()
        for trade, count, when, path in sheets:
            row = QFrame()
            row.setObjectName("row")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(12, 6, 8, 6)
            words = QVBoxLayout()
            words.setSpacing(0)
            words.addWidget(one_line(theme.label(trade[:1].upper() + trade[1:], "field")))
            words.addWidget(one_line(theme.label(f"{count} lead{'s' if count != 1 else ''}, last changed "
                                                 f"{batch.nice_date(when)}", "small")))
            rl.addLayout(words, 1)
            b = QPushButton("Open")
            b.clicked.connect(lambda _=False, p=path: self.open_path(p))
            rl.addWidget(b)
            self.sheet_rows.addWidget(row)
        if not sheets:
            self.sheet_rows.addWidget(theme.label("None yet. Each trade gets its own spreadsheet, which opens in "
                                                  "Excel.", "muted", wrap=True))
        self.sheet_rows.addStretch()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh_sheets()
