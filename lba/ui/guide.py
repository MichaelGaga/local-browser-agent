"""Pop-up guide: one bubble at a time, pointing at the thing to use next.

Each step moves on by itself as soon as the app sees it's done, and progress is
saved, so you only ever see each bubble once.
"""

from dataclasses import dataclass
from typing import Callable, List, Optional

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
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
    page: str = "drive"       # only shows on this page
    heading: str = ""         # words over the title instead of "STEP 2 OF 5"


class _Ring(QWidget):
    """Pulsing ring around the target. Clicks pass straight through."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._phase = 0
        t = QTimer(self)
        t.timeout.connect(self._tick)
        t.start(60)

    def _tick(self):
        if self.isVisible():
            self._phase = (self._phase + 1) % 30
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(theme.YELLOW)
        r = self.rect().adjusted(3, 3, -3, -3)
        p.setPen(QPen(QColor(theme.ROAD), 5))
        p.drawRoundedRect(r, 13, 13)
        c.setAlpha(150 + int(105 * abs(15 - self._phase) / 15))
        p.setPen(QPen(c, 3))
        p.drawRoundedRect(r, 13, 13)


class _Bubble(QFrame):
    """A yellow road sign with the next thing to do on it."""

    def __init__(self, parent, on_button, on_hide):
        super().__init__(parent)
        self.setObjectName("guideBubble")
        self.setStyleSheet(f"""
            #guideBubble {{ background:{theme.YELLOW}; border:3px solid {theme.ROAD}; border-radius:14px; }}
            #guideBubble QLabel {{ color:{theme.ROAD}; background:transparent; }}
            #guideBubble QPushButton {{ background:{theme.ROAD}; color:white; border:none; border-radius:8px;
                                       padding:8px 18px; font-family:"{theme.SIGN}"; font-size:15px; font-weight:700; }}
            #guideBubble QPushButton:hover {{ background:{theme.ROAD_2}; }}
            #guideBubble QPushButton#quiet {{ background:transparent; border:none; padding:8px 4px; color:{theme.ROAD};
                                             font-family:"{theme.FAMILY}"; font-size:13px; font-weight:600;
                                             text-decoration:underline; }}
        """)
        self.setFixedWidth(330)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(6)
        self.counter = QLabel()
        self.counter.setStyleSheet("font-size:12px; font-weight:700;")
        self.title = QLabel()
        self.title.setObjectName("h2")
        self.title.setWordWrap(True)
        self.text = QLabel()
        self.text.setWordWrap(True)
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
    """page: the page on show. avoid: the part of the window a bubble should keep off if it can (the
    browser, which has to step aside for it)."""

    def __init__(self, window: QWidget, steps: List[GuideStep], seen: list, save: Callable[[], None],
                 page: Callable[[], str] = lambda: "drive", avoid: Callable[[], QRect] = QRect):
        self.window, self.steps, self.seen, self.save = window, steps, seen, save
        self.page, self.avoid = page, avoid
        self.ring = _Ring(window)
        self.bubble = _Bubble(window, self._manual_next, self.hide)
        self.ring.hide()
        self.bubble.hide()
        self.hidden = False
        self.timer = QTimer(window)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(400)

    def here(self) -> List[GuideStep]:
        return [s for s in self.steps if s.page == self.page()]

    def current(self) -> Optional[GuideStep]:
        return next((s for s in self.here() if s.key not in self.seen), None)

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
        self.steps = [s for s in self.steps if not s.heading]      # "what's new" only shows once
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
        count = [x for x in self.here() if not x.heading]
        self.bubble.counter.setText(s.heading or f"STEP {count.index(s) + 1} OF {len(count)}")
        self.bubble.counter.setVisible(bool(s.heading) or len(count) > 1)
        self.bubble.title.setText(s.title)
        self.bubble.text.setText(s.text)
        self.bubble.button.setVisible(bool(s.button))
        self.bubble.button.setText(s.button)
        w = self.bubble.width()
        self.bubble.resize(w, self.bubble.layout().totalHeightForWidth(w))    # room for every wrapped line
        top_left = target.mapTo(self.window, QPoint(0, 0))
        r = target.rect().translated(top_left).adjusted(-6, -6, 6, 6)
        self.ring.setGeometry(r)
        self.ring.raise_()
        self.ring.show()
        self.bubble.move(self._place(r))
        self.bubble.raise_()
        self.bubble.show()

    def _place(self, target: QRect) -> QPoint:
        """Beside the target: whichever side fits in the window and stays off the browser."""
        w, h = self.bubble.width(), self.bubble.height()
        room = self.window.rect().adjusted(8, 8, -8, -8)
        x = min(max(room.left(), target.left()), room.right() - w)
        y = min(max(room.top(), target.top()), room.bottom() - h)
        spots = [QRect(x, target.bottom() + 12, w, h), QRect(x, target.top() - h - 12, w, h),
                 QRect(target.right() + 12, y, w, h), QRect(target.left() - w - 12, y, w, h)]
        fits = [q for q in spots if room.contains(q)]
        clear = [q for q in fits if not q.intersects(self.avoid())]
        return (clear or fits or [QRect(x, y, w, h)])[0].topLeft()
