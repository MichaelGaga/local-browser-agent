"""Pop-up guide: one bubble at a time, pointing at the thing to use next.

Each step moves on by itself as soon as the app sees it's done, and progress is
saved, so you only ever see each bubble once.
"""

from dataclasses import dataclass
from typing import Callable, List, Optional

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import theme


@dataclass
class GuideStep:
    key: str
    title: str
    text: str
    target: Callable[[], Optional[QWidget]]
    done: Callable[[], bool]
    button: str = ""          # a button to move on by hand ("Got it")


class _Ring(QWidget):
    """Pulsing red ring around the target. Clicks pass straight through."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._phase = 0
        t = QTimer(self)
        t.timeout.connect(self._tick)
        t.start(60)

    def _tick(self):
        self._phase = (self._phase + 1) % 30
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        alpha = 140 + int(115 * abs(15 - self._phase) / 15)
        c = QColor(theme.ACCENT)
        c.setAlpha(alpha)
        p.setPen(QPen(c, 3))
        p.drawRoundedRect(self.rect().adjusted(3, 3, -3, -3), 14, 14)


class _Bubble(QFrame):
    def __init__(self, parent, on_button, on_hide):
        super().__init__(parent)
        self.setObjectName("guideBubble")
        self.setStyleSheet(f"""
            #guideBubble {{ background:{theme.RAISED}; border:1px solid {theme.ACCENT}; border-radius:14px; }}
            #guideBubble QLabel {{ color:{theme.TEXT}; background:transparent; }}
            #guideBubble QPushButton {{ background:{theme.GRADIENT}; color:white; border:none;
                                       border-radius:8px; padding:6px 14px; font-weight:600; }}
            #guideBubble QPushButton#quiet {{ background:transparent; color:{theme.MUTED}; font-weight:500; }}
            #guideBubble QPushButton#quiet:hover {{ color:{theme.TEXT}; }}
        """)
        self.setFixedWidth(330)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(6)
        self.counter = QLabel()
        self.counter.setStyleSheet(f"color:{theme.ACCENT};font-size:11px;font-weight:600;letter-spacing:1px")
        self.title = QLabel()
        self.title.setStyleSheet("font-size:15px;font-weight:600")
        self.title.setWordWrap(True)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setStyleSheet(f"font-size:13px;color:{theme.MUTED}")
        for w in (self.counter, self.title, self.text):
            lay.addWidget(w)
        row = QHBoxLayout()
        hide = QPushButton("Hide guide")
        hide.setObjectName("quiet")
        hide.clicked.connect(on_hide)
        self.button = QPushButton()
        self.button.clicked.connect(on_button)
        row.addWidget(hide)
        row.addStretch()
        row.addWidget(self.button)
        lay.addLayout(row)


class Guide:
    def __init__(self, window: QWidget, steps: List[GuideStep], seen: list, save: Callable[[], None]):
        self.window, self.steps, self.seen, self.save = window, steps, seen, save
        self.ring = _Ring(window)
        self.bubble = _Bubble(window, self._manual_next, self.hide)
        self.ring.hide()
        self.bubble.hide()
        self.hidden = False
        self.timer = QTimer(window)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(400)

    def current(self) -> Optional[GuideStep]:
        for s in self.steps:
            if s.key not in self.seen:
                return s
        return None

    def _mark(self, step: GuideStep):
        self.seen.append(step.key)
        self.save()

    def _manual_next(self):
        s = self.current()
        if s:
            self._mark(s)
        self.refresh()

    def hide(self):
        self.hidden = True
        self.ring.hide()
        self.bubble.hide()

    def restart(self):
        self.seen.clear()
        self.save()
        self.hidden = False
        self.refresh()

    def refresh(self):
        s = self.current()
        while s and s.done():
            self._mark(s)
            s = self.current()
        target = s.target() if s else None
        if self.hidden or not s or not target or not target.isVisible():
            self.ring.hide()
            self.bubble.hide()
            return
        n = self.steps.index(s) + 1
        self.bubble.counter.setText(f"STEP {n} OF {len(self.steps)}")
        self.bubble.title.setText(s.title)
        self.bubble.text.setText(s.text)
        self.bubble.button.setVisible(bool(s.button))
        self.bubble.button.setText(s.button)
        self.bubble.adjustSize()
        top_left = target.mapTo(self.window, QPoint(0, 0))
        r = target.rect().translated(top_left).adjusted(-6, -6, 6, 6)
        self.ring.setGeometry(r)
        self.ring.raise_()
        self.ring.show()
        # Put the bubble beside the target, whichever side has room.
        w, h = self.bubble.width(), self.bubble.height()
        x = r.right() + 12 if r.right() + 12 + w < self.window.width() else max(8, r.left() - w - 12)
        y = min(max(8, r.top()), self.window.height() - h - 8)
        if r.width() > self.window.width() * 0.6:      # wide target: go below or above it
            x = min(max(8, r.left()), self.window.width() - w - 8)
            y = r.bottom() + 12 if r.bottom() + 12 + h < self.window.height() else max(8, r.top() - h - 12)
        self.bubble.move(x, y)
        self.bubble.raise_()
        self.bubble.show()
