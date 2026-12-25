"""The Jobs page: the ready-made jobs, the ones you saved, and your recordings, each with its buttons in view."""

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QScrollArea, QVBoxLayout, QWidget

from .. import quick_jobs
from . import theme
from .widgets import one_line


class JobsPage(QWidget):
    """Shows; the window does. `do` holds what each button calls."""

    def __init__(self, do: dict[str, Callable]):
        super().__init__()
        self.setObjectName("page")
        self.do = do
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        head = QHBoxLayout()
        head.addWidget(theme.label("Jobs", "h1"))
        head.addSpacing(8)
        head.addWidget(theme.label("Ready to run at a press.", "muted"), 0, Qt.AlignBottom)
        head.addStretch()
        self.record_btn = QPushButton("  Record a new job")
        self.record_btn.setObjectName("danger")
        self.record_btn.setIcon(theme.icon("record", theme.RED, 14))
        self.record_btn.setToolTip("Do a job yourself in the browser and I'll write down each step to replay later")
        self.record_btn.clicked.connect(lambda: do["record"]())
        head.addWidget(self.record_btn)
        lay.addLayout(head)

        ready = QHBoxLayout()
        ready.setSpacing(12)
        self.run_btns = []
        for job in quick_jobs.BUILT_IN:
            box, bl = theme.card(spacing=6, margins=(16, 14, 16, 14))
            bl.addWidget(theme.label(job.title, "h2"))
            tip = theme.label(job.tip, "muted", wrap=True)
            tip.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            bl.addWidget(tip, 1)
            bl.addWidget(self._button("Fill in and run" if job.blanks else "Run", lambda _=False, j=job: do["quick"](j),
                                      "primary"))
            ready.addWidget(box, 1)
        lay.addLayout(ready)
        self.fixed_btns = list(self.run_btns)

        mine = QHBoxLayout()
        mine.setSpacing(12)
        self.saved_box, self.saved_title, self.saved_rows = self._list()
        self.rec_box, self.rec_title, self.rec_rows = self._list()
        mine.addWidget(self.saved_box, 1)
        mine.addWidget(self.rec_box, 1)
        lay.addLayout(mine, 1)

    def _button(self, words: str, slot, name: str = "", runs: bool = True) -> QPushButton:
        b = QPushButton(words)
        if name:
            b.setObjectName(name)
        b.clicked.connect(slot)
        if runs:
            self.run_btns.append(b)
        return b

    @staticmethod
    def _list():
        box, bl = theme.card(spacing=8, margins=(16, 14, 8, 12))
        title = theme.label("", "h2")
        bl.addWidget(title)
        inner = QWidget()
        inner.setObjectName("clear")
        rows = QVBoxLayout(inner)
        rows.setContentsMargins(0, 0, 8, 0)
        rows.setSpacing(6)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(inner)
        bl.addWidget(scroll, 1)
        return box, title, rows

    def _row(self, title: str, under: str, tip: str, *buttons) -> QFrame:
        row = QFrame()
        row.setObjectName("row")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(12, 6, 8, 6)
        lay.setSpacing(6)
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(one_line(theme.label(title, "field")))
        words.addWidget(one_line(theme.label(under, "small")))
        lay.addLayout(words, 1)
        for b in buttons:
            lay.addWidget(b)
        row.setToolTip(tip)
        return row

    def rebuild(self, saved: list, recordings: list) -> None:
        self.run_btns = list(self.fixed_btns)
        for rows in (self.saved_rows, self.rec_rows):
            while rows.count():
                w = rows.takeAt(0).widget()
                if w:
                    w.hide()
                    w.deleteLater()
        do = self.do
        self.saved_title.setText(f"Your saved jobs ({len(saved)} of {quick_jobs.MAX_SAVED})")
        for s in saved:
            text = s["text"]
            self.saved_rows.addWidget(self._row(
                s["title"], text, text,
                self._button("Run", lambda _=False, t=text: do["run"](t)),
                self._button("Edit", lambda _=False, t=text: do["edit"](t), runs=False),
                self._button("Delete", lambda _=False, t=text: do["delete"](t), "danger", runs=False)))
        if not saved:
            self.saved_rows.addWidget(theme.label("Type a job on the Drive page and press Save this job. "
                                                  "It shows here and beside the browser.", "muted", wrap=True))
        self.rec_title.setText(f"Your recordings ({len(recordings)})" if recordings else "Your recordings")
        for rec in recordings:
            asks = ", ".join(b.question.rstrip("?").lower() for b in rec.blanks)
            under = f"{len(rec.acts)} steps" + (f", asks for: {asks}" if asks else ", runs as recorded")
            steps = "\n".join(f"{i}. {a.words(rec.defaults())}" for i, a in enumerate(rec.acts, 1))
            self.rec_rows.addWidget(self._row(
                rec.title, under, steps,
                self._button("Replay", lambda _=False, r=rec: do["replay"](r)),
                self._button("Delete", lambda _=False, r=rec: do["delete_recording"](r), "danger", runs=False)))
        if not recordings:
            self.rec_rows.addWidget(theme.label("Press Record a new job and do it once yourself. It then replays "
                                                "in seconds, without the model.", "muted", wrap=True))
        self.saved_rows.addStretch()
        self.rec_rows.addStretch()

    def set_enabled(self, can_run: bool, can_record: bool) -> None:
        for b in self.run_btns:
            b.setEnabled(can_run)
        self.record_btn.setEnabled(can_record)
