"""The History page: every past job with its answer and pictures, ready to run again."""

from typing import Callable, Optional

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from .. import history
from ..dates import stamp
from . import theme
from .answer_window import AnswerPanel

RUN = Qt.UserRole


class RunDelegate(QStyledItemDelegate):
    """One past job: when, what it was, and the first line of its answer."""

    def sizeHint(self, option, index):
        return QSize(100, 76)

    def paint(self, p: QPainter, option, index):
        run = index.data(RUN)
        r = option.rect.adjusted(0, 2, -4, -2)
        on = bool(option.state & QStyle.State_Selected)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if on or option.state & QStyle.State_MouseOver:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.BLUE if on else theme.RAISED))
            p.drawRoundedRect(r, 9, 9)
        x, w = r.x() + 12, r.width() - 24
        soft = QColor("#DDE3FF" if on else theme.MUTED)
        p.setPen(soft)
        p.setFont(theme.font(12))
        when = stamp(run.when) + (f"  ·  {run.took}" if run.took else "") + ("" if run.ok else "  ·  stopped")
        p.drawText(QRect(x, r.y() + 7, w, 17), Qt.AlignVCenter, when)
        p.setPen(QColor("white" if on else theme.TEXT))
        p.setFont(theme.font(14, QFont.DemiBold))
        p.drawText(QRect(x, r.y() + 24, w, 20), Qt.AlignVCenter, theme.fit_text(run.title, 14, w, QFont.DemiBold))
        p.setPen(soft)
        p.setFont(theme.font(13))
        p.drawText(QRect(x, r.y() + 45, w, 18), Qt.AlignVCenter, theme.fit_text(run.first_line, 13, w))
        p.restore()


class HistoryPage(QWidget):
    def __init__(self, run_again: Callable[[history.PastRun], None], can_run_again: Callable[[history.PastRun], bool]):
        super().__init__()
        self.setObjectName("page")
        self.can_run_again = can_run_again
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(12)
        left.addWidget(theme.label("History", "h1"))
        box, bl = theme.card(spacing=8, margins=(12, 12, 6, 12))
        self.find = QLineEdit()
        self.find.setAccessibleName("Find a past job")
        self.find.setPlaceholderText("Find a past job")
        self.find.setClearButtonEnabled(True)
        self.find.addAction(theme.icon("search", theme.MUTED, 16), QLineEdit.LeadingPosition)
        self.find.textChanged.connect(self._filter)
        bl.addWidget(self.find)
        self.list = QListWidget()
        self.list.setAccessibleName("Past jobs")
        self.list.setItemDelegate(RunDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(self._show)
        bl.addWidget(self.list, 1)
        self.count = theme.label("", "small")
        bl.addWidget(self.count)
        box.setFixedWidth(330)
        left.addWidget(box, 1)
        lay.addLayout(left)

        self.right = QStackedWidget()
        none = theme.label("Your past jobs show here, each with its answer and every step's picture.", "muted",
                           wrap=True)
        none.setAlignment(Qt.AlignCenter)
        self.right.addWidget(none)
        self.panel = AnswerPanel()
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.delete_btn = QPushButton("Delete this job")
        self.delete_btn.setObjectName("danger")
        self.delete_btn.clicked.connect(self._delete)
        self.again_btn = QPushButton("  Run it again")
        self.again_btn.setObjectName("primary")
        self.again_btn.setIcon(theme.icon("play", "#FFFFFF", 15))
        self.again_btn.clicked.connect(lambda: self.current() and run_again(self.current()))
        foot.addWidget(self.delete_btn)
        foot.addStretch()
        foot.addWidget(self.again_btn)
        self.panel.lay.addLayout(foot)
        self.right.addWidget(self.panel)
        lay.addWidget(self.right, 1)

    def current(self) -> Optional[history.PastRun]:
        item = self.list.currentItem()
        return item.data(RUN) if item else None

    def refresh(self) -> None:
        """Reads the run folders again, keeping your place."""
        was = self.current().folder if self.current() else None
        self.list.blockSignals(True)
        self.list.clear()
        pick = 0
        for i, run in enumerate(history.load_all()):
            item = QListWidgetItem()
            item.setData(RUN, run)
            item.setData(Qt.AccessibleTextRole, f"{stamp(run.when)}, {run.title}")
            self.list.addItem(item)
            if run.folder == was:
                pick = i
        if self.list.count():
            self.list.setCurrentRow(pick)
        self.list.blockSignals(False)
        self._filter()
        self._show(self.list.currentItem())

    def _filter(self, *_) -> None:
        words = self.find.text().lower().split()
        shown, first = 0, None
        for i in range(self.list.count()):
            run = self.list.item(i).data(RUN)
            text = f"{run.title} {run.answer} {stamp(run.when)}".lower()
            hit = all(w in text for w in words)
            self.list.item(i).setHidden(not hit)
            shown += hit
            first = first or (self.list.item(i) if hit else None)
        n = self.list.count()
        now = self.list.currentItem()
        if now is None or now.isHidden():              # what's on the right is always one you can see on the left
            self.list.setCurrentItem(first)
        self.count.setText(f"{shown} of {n} jobs" if words else f"{n} job{'s' if n != 1 else ''}")

    def _show(self, item, _prev=None) -> None:
        self.right.setCurrentIndex(1 if item else 0)
        if not item:
            return
        run = item.data(RUN)
        self.panel.show_result(run.job or run.title, run.answer, run.folder, run.steps, ok=run.ok, took=run.took,
                               when=stamp(run.when))
        self.update_buttons()

    def update_buttons(self) -> None:
        run = self.current()
        self.again_btn.setEnabled(bool(run) and self.can_run_again(run))

    def _delete(self) -> None:
        run = self.current()
        if not run:
            return
        if QMessageBox.question(self, "Delete this job?",
                                f"This deletes the answer and pictures from {stamp(run.when)}.\n\n"
                                f"{theme.fit_text(run.title, 14, 420)}") != QMessageBox.Yes:
            return
        self.panel.picture.show_file(None)
        history.delete(run)
        self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()
