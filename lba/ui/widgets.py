"""The bits every page shares: the rail of pages, the driver's sign, the notice bar and the number stepper."""

from typing import Callable, Optional

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QComboBox, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from ..about import VERSION
from ..paths import resource
from . import theme

PAGES = (("drive", "Drive", "wheel"), ("jobs", "Jobs", "list"), ("leads", "Leads", "pin"),
         ("history", "History", "clock"), ("settings", "Settings", "gear"))


class RailButton(QAbstractButton):
    """One page on the rail: its picture over its name. A dot says something is going on there."""

    def __init__(self, text: str, icon: str):
        super().__init__()
        self.setText(text)
        self.setAccessibleName(text)
        self.icon_name, self.dot = icon, ""
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(84, 70)

    def set_dot(self, color: str) -> None:
        if color != self.dot:
            self.dot = color
            self.update()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if on or self.underMouse():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FFFFFF" if on else theme.ROAD_2))
            p.drawRoundedRect(r, 10, 10)
        if self.hasFocus():
            p.setPen(QPen(QColor(theme.BLUE if on else "#FFFFFF"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 9, 9)
        ink = theme.TEXT if on else theme.ROAD_TEXT
        pm = theme.icon_pixmap(self.icon_name, theme.BLUE if on else ink, 26)
        p.drawPixmap(round((self.width() - 26) / 2), 11, pm)
        p.setPen(QColor(ink))
        p.setFont(theme.sign_font(14))
        p.drawText(self.rect().adjusted(0, 40, 0, -8), Qt.AlignCenter, self.text())
        if self.dot:
            p.setPen(QPen(QColor("#FFFFFF" if on else theme.ROAD), 2))
            p.setBrush(QColor(self.dot))
            p.drawEllipse(QRectF(self.width() - 25, 8, 13, 13))


class Rail(QFrame):
    """The pages down the left side, with the guide, the version and the update check at the bottom."""
    picked = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("rail")
        self.setFixedWidth(104)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 14, 10, 12)
        lay.setSpacing(6)
        logo = QLabel()
        logo.setPixmap(QPixmap(str(resource("icon.png"))).scaled(136, 136, Qt.KeepAspectRatio,
                                                                  Qt.SmoothTransformation))
        logo.setScaledContents(True)
        logo.setFixedSize(44, 44)
        logo.setStyleSheet("background:white; border-radius:10px; padding:5px;")
        lay.addWidget(logo, 0, Qt.AlignHCenter)
        name = theme.label("Browser\nAgent", "railName")
        name.setAlignment(Qt.AlignCenter)
        lay.addWidget(name)
        lay.addSpacing(8)
        self.buttons = {}
        for key, text, icon in PAGES:
            b = RailButton(text, icon)
            b.clicked.connect(lambda _=False, k=key: self.picked.emit(k))
            lay.addWidget(b)
            self.buttons[key] = b
        lay.addStretch()
        self.guide_btn = QPushButton("Show guide")
        self.guide_btn.setObjectName("rail")
        self.guide_btn.setToolTip("Show the pop-up guide again")
        lay.addWidget(self.guide_btn)
        self.update_btn = QPushButton("Check for\nupdates")
        self.update_btn.setObjectName("rail")
        self.update_btn.setToolTip("Looks on GitHub for a newer version")
        lay.addWidget(self.update_btn)
        ver = theme.label("Version " + VERSION.split(" ")[0], "railVersion")
        ver.setAlignment(Qt.AlignCenter)
        lay.addWidget(ver)


class DriverSign(QWidget):
    """The sign over the browser: who is driving, in big letters, and what you can do about it."""
    STATES = {   # who: (colour, picture, headline, what it means)
        "idle": ("#FFFFFF", "wheel", "Your browser",
                 "Sign in to sites here once and the agent can use them."),
        "agent": (theme.BLUE, "wheel", "The agent is driving",
                  "Click the page or press Take control to step in."),
        "you": (theme.GREEN, "pointer", "You're driving", "The agent waits. Press Hand back when you're done."),
        "turn": (theme.YELLOW, "warning", "Your turn", "{why}. Do it in the page below, then press Hand back."),
        "recording": (theme.RED, "record", "Recording",
                      "Do the job yourself in the page below. Press Stop recording when it's done."),
        "looking": (theme.ROAD, "picture", "Step {step}: what the agent saw", "{why}"),
    }

    def __init__(self):
        super().__init__()
        self.key, self.color, self.head, self.detail = "idle", "#FFFFFF", "", ""
        self.setFixedHeight(58)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 14, 0)
        row.setSpacing(8)
        row.addStretch(1)
        self._row = row

    def add_button(self, b: QPushButton) -> None:
        b.setObjectName("onSign")
        b.setCursor(Qt.PointingHandCursor)
        self._row.addWidget(b)

    def show_state(self, key: str, why: str = "", step: str = "") -> None:
        self.key = key
        self.color, self.picture, head, detail = self.STATES[key]
        self.head = head.format(step=step)
        self.detail = detail.format(why=why.rstrip("."))
        self.setAccessibleName(self.text())
        self.setToolTip(self.detail)
        self.update()

    def text(self) -> str:
        return f"{self.head}. {self.detail}"

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        ink = QColor(theme.ink_on(self.color))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.color))
        r = QRectF(self.rect())
        p.drawRoundedRect(r, 9, 9)
        p.setPen(QPen(ink, 2))                       # the thin line just inside the edge, as on a road sign
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(4, 4, -4, -4), 7, 7)
        p.drawPixmap(18, 15, theme.icon_pixmap(self.picture, ink.name(), 28))
        buttons = [b for b in self.findChildren(QPushButton) if b.isVisible()]
        room = (min(b.x() for b in buttons) if buttons else self.width() - 10) - 60 - 12
        p.setPen(ink)
        p.setFont(theme.sign_font(19))
        p.drawText(60, 7, room, 25, Qt.AlignVCenter | Qt.AlignLeft, self.head)
        p.setFont(theme.font(13))
        p.drawText(60, 31, room, 18, Qt.AlignVCenter | Qt.AlignLeft, theme.fit_text(self.detail, 13, room))


class BrowserFrame(QFrame):
    """The panel round the browser. Its edge takes the colour of the sign."""

    def __init__(self):
        super().__init__()
        self.edge = theme.BORDER

    def set_edge(self, color: str) -> None:
        self.edge = theme.BORDER if color == "#FFFFFF" else color
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.edge))
        r = QRectF(self.rect())
        p.drawRoundedRect(r, 12, 12)
        p.setBrush(QColor(theme.SURFACE))
        inset = 1 if self.edge == theme.BORDER else 4
        p.drawRoundedRect(r.adjusted(inset, inset, -inset, -inset), 11 - inset / 2, 11 - inset / 2)


class Notice(QFrame):
    """A bar across the top for things that need you (or are still getting ready), with the buttons to fix them."""

    def __init__(self):
        super().__init__()
        self.setObjectName("notice")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 10, 12, 10)
        row.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(4)
        self.title = theme.label("", "h3")
        self.text = theme.label("", wrap=True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        for w in (self.title, self.text, self.bar):
            col.addWidget(w)
        row.addLayout(col, 1)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(8)
        row.addLayout(self.buttons)
        self.kind = ""
        self.hide()

    def _set(self, kind: str, title: str, text: str) -> None:
        if kind != self.kind:
            self.kind = kind
            self.setProperty("kind", kind)
            self.style().unpolish(self)
            self.style().polish(self)
        self.title.setText(title)
        self.text.setText(text)
        self.show()

    def _clear_buttons(self) -> None:
        while self.buttons.count():
            w = self.buttons.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()

    def progress(self, title: str, text: str, frac: Optional[float] = None) -> None:
        if self.kind != "busy":
            self._clear_buttons()
        self._set("busy", title, text)
        self.bar.setVisible(frac is not None)
        self.bar.setValue(int((frac or 0) * 1000))

    def problem(self, title: str, text: str, buttons: list[tuple[str, Callable[[], None]]]) -> None:
        """buttons: (words, what it does), the main one first. Close is always there."""
        self._clear_buttons()
        self.bar.hide()
        self._set("problem", title, text)
        for i, (words, do) in enumerate(list(buttons) + [("Close", None)]):
            b = QPushButton(words)
            if i == 0 and do:
                b.setObjectName("primary")
            b.clicked.connect(lambda _=False, f=do: self._press(f))
            self.buttons.addWidget(b)

    def _press(self, do: Optional[Callable[[], None]]) -> None:
        self.done()
        if do:
            do()

    def done(self) -> None:
        self.kind = ""
        self.hide()


class Stepper(QWidget):
    """A number with a minus and a plus beside it."""

    def __init__(self, spin):
        super().__init__()
        self.spin = spin
        spin.setAlignment(Qt.AlignCenter)
        spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        spin.setFixedWidth(96)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        for text, step, tip in (("−", -1, "Less"), ("+", 1, "More")):
            b = QPushButton(text)
            b.setAccessibleName(tip)
            b.setToolTip(tip)
            b.setFixedSize(36, 36)
            b.setStyleSheet("font-size:18px; padding:0;")
            b.clicked.connect(lambda _=False, s=step: spin.stepBy(s))
            row.addWidget(b)
            if step < 0:
                row.addWidget(spin)
        row.addStretch()


def pick_or_type(choices, text: str) -> QComboBox:
    """A list to pick from, or type your own. It opens on what's in the box."""
    box = QComboBox()
    box.setEditable(True)
    box.addItems(choices)
    box.setMaxVisibleItems(15)
    box.setCurrentIndex(box.findText(text))
    box.setCurrentText(text)
    return box


def one_line(lab: QLabel) -> QLabel:
    """A label that never makes the window wider, however long its words."""
    lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return lab
