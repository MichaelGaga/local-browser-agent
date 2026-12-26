"""The app's look: road signs. Colours, fonts, the stylesheet, line icons and the step list.

Dark asphalt round the edge, white panels in the middle, and one sign over the browser that
says who is driving. The colours mean the same thing everywhere: blue is the agent, green is
you, yellow is "your turn", red is recording, stopping or a problem.
"""

import math
import re
from typing import Optional

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetrics, QIcon, QPainter, QPainterPath,
                           QPalette, QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QPushButton, QStyle,
                               QStyledItemDelegate, QVBoxLayout)

from ..paths import resource

ROAD = "#1B1F24"        # the asphalt round the edge
ROAD_2 = "#2B3138"      # raised bits on it
ROAD_TEXT = "#C6CDD4"
BG = "#E6EAED"          # behind the panels
SURFACE = "#FFFFFF"     # panels
RAISED = "#F2F4F6"      # quiet buttons, rows
HOVER = "#E3E8EC"
BORDER = "#CBD2D9"
TEXT = "#15191E"
MUTED = "#525D68"
FAINT = "#747F89"
BLUE = "#0B35E0"        # the agent, and the main button (the blue of the app's icon)
BLUE_DARK = "#0828AE"
GREEN = "#00774A"       # you
YELLOW = "#FFC629"      # your turn
RED = "#C4202B"         # recording, stop, a problem
ACCENT = BLUE

FAMILY = "Inter"        # everything you read
SIGN = "Overpass"       # headings, buttons and signs: the lettering used on highway signs
_fonts_loaded = False


def tint(hex_color: str, alpha: int) -> str:
    """A see-through version of a colour, for soft backgrounds."""
    c = QColor(hex_color)
    return f"rgba({c.red()},{c.green()},{c.blue()},{alpha})"


def ink_on(color: str) -> str:
    """Black or white, whichever reads better on this colour."""
    return TEXT if QColor(color).lightness() > 140 or color == YELLOW else "#FFFFFF"


def load_fonts() -> str:
    """Loads the fonts shipped with the app. Falls back to Segoe UI if it can't."""
    global _fonts_loaded, FAMILY, SIGN
    if not _fonts_loaded:
        _fonts_loaded = True
        found = False
        for w in ("Regular", "Medium", "SemiBold", "Bold"):
            path = resource(f"fonts/Inter-{w}.otf")
            if path.exists() and QFontDatabase.addApplicationFont(str(path)) >= 0:
                found = True
        if not found and "Inter" not in QFontDatabase.families():
            FAMILY = "Segoe UI Variable Text" if "Segoe UI Variable Text" in QFontDatabase.families() else "Segoe UI"
        path = resource("fonts/Overpass-Bold.ttf")
        if not (path.exists() and QFontDatabase.addApplicationFont(str(path)) >= 0):
            SIGN = FAMILY
    return FAMILY


def apply(app: QApplication) -> None:
    """The same light look on every PC, also when Windows itself is in dark mode."""
    load_fonts()
    app.setStyle("Fusion")
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):
        hints.setColorScheme(Qt.ColorScheme.Light)
    pal = QPalette()
    for role, color in ((QPalette.Window, BG), (QPalette.Base, SURFACE), (QPalette.AlternateBase, RAISED),
                        (QPalette.Button, RAISED), (QPalette.Text, TEXT), (QPalette.WindowText, TEXT),
                        (QPalette.ButtonText, TEXT), (QPalette.ToolTipBase, ROAD), (QPalette.ToolTipText, "#FFFFFF"),
                        (QPalette.Highlight, BLUE), (QPalette.HighlightedText, "#FFFFFF"),
                        (QPalette.PlaceholderText, FAINT)):
        pal.setColor(role, QColor(color))
    app.setPalette(pal)
    app.setFont(font(14))


def font(px: int, weight: QFont.Weight = QFont.Normal) -> QFont:
    f = QFont(FAMILY)
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


def sign_font(px: int) -> QFont:
    f = QFont(SIGN)
    f.setPixelSize(px)
    f.setWeight(QFont.Bold)
    return f


def stylesheet() -> str:
    fam = f'"{FAMILY}", "Segoe UI Variable Text", "Segoe UI", sans-serif'
    sign = f'"{SIGN}", "{FAMILY}", "Segoe UI", sans-serif'
    return f"""
* {{ font-family: {fam}; }}
QWidget {{ color:{TEXT}; font-size:14px; }}
QMainWindow, QWidget#pages, QWidget#page {{ background:{BG}; }}
QDialog, QMessageBox {{ background:{SURFACE}; }}
QToolTip {{ background:{ROAD}; color:white; border:none; padding:6px 8px; font-size:13px; }}

QFrame#card {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:12px; }}
QFrame#line {{ background:{BORDER}; border:none; }}
QFrame#row {{ background:{RAISED}; border:1px solid {RAISED}; border-radius:9px; }}
QFrame#row:hover {{ border-color:{BORDER}; }}
QLabel#h1 {{ font-family:{sign}; font-size:27px; font-weight:700; }}
QLabel#h2 {{ font-family:{sign}; font-size:18px; font-weight:700; }}
QLabel#h3 {{ font-family:{sign}; font-size:16px; font-weight:700; }}
QLabel#muted {{ color:{MUTED}; }}
QLabel#small {{ color:{MUTED}; font-size:13px; }}
QLabel#field {{ font-weight:600; }}

QPlainTextEdit, QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox {{
    background:{SURFACE}; border:1px solid #AEB8C1; border-radius:8px; padding:7px 10px;
    selection-background-color:{BLUE}; selection-color:white; }}
QPlainTextEdit:focus, QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus {{
    border:2px solid {BLUE}; padding:6px 9px; }}
QPlainTextEdit:read-only {{ color:{MUTED}; }}
QLineEdit#addressBar {{ background:{RAISED}; border-color:{RAISED}; }}
QLineEdit#addressBar:focus {{ background:{SURFACE}; border-color:{BLUE}; }}
QTextBrowser#answer {{ background:transparent; border:none; padding:2px; font-size:15px; }}
QComboBox QLineEdit, QComboBox QLineEdit:focus {{ border:none; padding:0; background:transparent; }}
QComboBox::drop-down {{ border:none; width:30px; }}
QComboBox::down-arrow {{ image:url("{resource("chevron-down.png").as_posix()}"); width:12px; height:8px; }}
QComboBox QAbstractItemView {{ background:{SURFACE}; border:1px solid {BORDER};
    selection-background-color:{BLUE}; selection-color:white; outline:none; }}
QComboBox QAbstractItemView::item {{ min-height:26px; padding:0 6px; }}
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button, QSpinBox::up-button, QSpinBox::down-button {{
    width:0; border:none; }}

QPushButton {{ background:{SURFACE}; border:1px solid #AEB8C1; border-radius:8px; padding:7px 14px;
    font-weight:600; }}
QPushButton:hover {{ background:{HOVER}; }}
QPushButton:pressed {{ background:{BORDER}; }}
QPushButton:focus {{ border:2px solid {BLUE}; padding:6px 13px; }}
QPushButton:disabled {{ color:#98A2AB; background:{RAISED}; border-color:#DCE1E5; }}
QPushButton#primary {{ background:{BLUE}; border-color:{BLUE}; color:white; font-family:{sign}; font-size:15px; font-weight:700; }}
QPushButton#primary:hover {{ background:{BLUE_DARK}; border-color:{BLUE_DARK}; }}
QPushButton#primary:focus {{ border:2px solid {ROAD}; }}
QPushButton#primary:disabled {{ background:#C9D0DB; border-color:#C9D0DB; color:#F5F7F9; }}
QPushButton#danger {{ color:{RED}; }}
QPushButton#danger:hover {{ background:{RED}; border-color:{RED}; color:white; }}
QPushButton#danger:disabled {{ color:#98A2AB; }}
QPushButton#stop {{ background:{RED}; border-color:{RED}; color:white; font-family:{sign}; font-size:15px; font-weight:700; }}
QPushButton#stop:hover {{ background:#9E1821; border-color:#9E1821; }}
QPushButton#stop:disabled {{ background:{RAISED}; border-color:#DCE1E5; color:#98A2AB; }}
QPushButton#small {{ padding:4px 10px; font-size:13px; }}
QPushButton#small:focus {{ padding:3px 9px; }}
QPushButton#icon {{ background:transparent; border:1px solid transparent; border-radius:8px; padding:0;
    min-width:34px; max-width:34px; min-height:34px; max-height:34px; }}
QPushButton#icon:hover {{ background:{HOVER}; }}
QPushButton#icon:disabled {{ color:#98A2AB; }}
QPushButton#pick {{ text-align:left; background:{RAISED}; border-color:{RAISED}; padding:7px 12px; font-weight:500; }}
QPushButton#pick:hover {{ background:{SURFACE}; border-color:{BLUE}; }}
QPushButton#pick:disabled {{ color:#98A2AB; }}
QPushButton#tab {{ background:transparent; border:none; border-bottom:3px solid transparent; border-radius:0;
    padding:4px 2px 5px 2px; color:{MUTED}; font-family:{sign}; font-size:16px; font-weight:700; }}
QPushButton#tab:hover {{ color:{TEXT}; }}
QPushButton#tab:checked {{ color:{TEXT}; border-bottom-color:{BLUE}; }}
QPushButton#choice {{ border-radius:10px; }}
QPushButton#choice:focus {{ border:2px solid #7F8A95; }}
QPushButton#choice:checked {{ border:2px solid {BLUE}; background:{tint(BLUE, 16)}; }}
QPushButton#tick {{ padding:6px 8px; font-weight:500; text-align:left; }}
QPushButton#tick:focus {{ border:1px solid {ROAD}; }}
QPushButton#tick:checked {{ background:{tint(BLUE, 22)}; border-color:{BLUE}; font-weight:600; }}
QPushButton#tick:checked:hover {{ background:{tint(BLUE, 40)}; }}
QPushButton#onSign {{ background:white; border:none; color:{TEXT}; font-family:{sign}; font-size:15px; font-weight:700;
    padding:8px 18px; }}
QPushButton#onSign:hover {{ background:#E3E8EC; }}

QCheckBox {{ spacing:10px; }}
QCheckBox::indicator {{ width:18px; height:18px; border-radius:5px; border:1px solid #8D98A3; background:{SURFACE}; }}
QCheckBox::indicator:checked {{ background:{BLUE}; border-color:{BLUE}; image:url("{resource("tick.png").as_posix()}"); }}
QCheckBox::indicator:focus {{ border:2px solid {ROAD}; }}

QProgressBar {{ background:{BORDER}; border:none; border-radius:4px; max-height:8px; min-height:8px; }}
QProgressBar::chunk {{ background:{BLUE}; border-radius:4px; }}

QListWidget {{ background:transparent; border:none; outline:none; }}
QListWidget::item {{ border:none; }}
QListWidget#plain {{ background:{RAISED}; border-radius:9px; padding:6px; }}
QListWidget#plain::item {{ padding:4px 6px; }}
QListWidget#strip::item {{ color:{MUTED}; border:2px solid transparent; border-radius:8px; padding:3px; font-size:13px; }}
QListWidget#strip::item:selected {{ background:{RAISED}; color:{TEXT}; border-color:{BLUE}; }}
QScrollArea, QScrollArea > QWidget > QWidget#clear {{ background:transparent; border:none; }}

QSplitter::handle {{ background:transparent; }}
QSplitter::handle:horizontal {{ width:12px; }}

QScrollBar:vertical {{ background:transparent; width:12px; margin:2px; }}
QScrollBar::handle:vertical {{ background:#A9B3BD; border-radius:4px; min-height:30px; }}
QScrollBar::handle:vertical:hover {{ background:#7F8A95; }}
QScrollBar:horizontal {{ background:transparent; height:12px; margin:2px; }}
QScrollBar::handle:horizontal {{ background:#A9B3BD; border-radius:4px; min-width:30px; }}
QScrollBar::handle:horizontal:hover {{ background:#7F8A95; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background:none; }}

QFrame#rail {{ background:{ROAD}; border:none; }}
QFrame#rail QLabel {{ color:white; }}
QLabel#railName {{ font-family:{sign}; font-size:14px; font-weight:700; }}
QLabel#railVersion {{ color:{ROAD_TEXT}; font-size:12px; }}
QPushButton#rail {{ background:{ROAD_2}; border:1px solid {ROAD_2}; color:white; font-size:12px; font-weight:500;
    padding:6px 4px; }}
QPushButton#rail:hover {{ border-color:#7F8A95; }}
QFrame#foot {{ background:{ROAD}; border:none; }}
QFrame#foot QLabel {{ color:{ROAD_TEXT}; font-size:13px; }}
QFrame#foot QLabel#pill {{ border-radius:6px; padding:3px 10px; font-family:{sign}; font-size:13px; font-weight:700; }}

QFrame#updateBar {{ background:{YELLOW}; border:none; border-radius:10px; }}
QFrame#updateBar QLabel {{ font-weight:600; }}
QFrame#notice {{ background:{SURFACE}; border:2px solid {BLUE}; border-radius:10px; }}
QFrame#notice[kind="problem"] {{ border-color:{RED}; }}
"""


# ---------- small building blocks shared by the pages ----------

def card(spacing: int = 10, margins=(18, 16, 18, 18)) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return f, lay


def label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    lab = QLabel()
    lab.setTextFormat(Qt.PlainText)          # a job or a page's words are never read as formatting
    lab.setText(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def heading(text: str, under: str = "") -> QHBoxLayout:
    """A page's name, with a few words about it on the same line. Buttons can be added after it."""
    row = QHBoxLayout()
    row.setSpacing(14)
    row.addWidget(label(text, "h1"))
    if under:
        row.addWidget(label(under, "muted"), 0, Qt.AlignVCenter)
    row.addStretch()
    return row


def tick_button(text: str, on: bool = False) -> QPushButton:
    """A button that stays ticked, with the tick box showing which way it is."""
    b = QPushButton("  " + text)
    b.setObjectName("tick")
    b.setCheckable(True)
    b.setAccessibleName(text)
    b.setCursor(Qt.PointingHandCursor)
    b.toggled.connect(lambda v: b.setIcon(icon("boxon" if v else "box", BLUE if v else FAINT, 17)))
    b.setIcon(icon("box", FAINT, 17))
    b.setChecked(on)
    return b


# ---------- line icons, drawn so they stay sharp at any size ----------

def icon(name: str, color: str = TEXT, size: int = 18) -> QIcon:
    return QIcon(icon_pixmap(name, color, size))


def icon_pixmap(name: str, color: str = TEXT, size: int = 18) -> QPixmap:
    scale = 3
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size * scale / 24, size * scale / 24)
    pen = QPen(QColor(color), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if name == "back":
        p.drawPolyline(QPolygonF([QPointF(14.5, 5), QPointF(7.5, 12), QPointF(14.5, 19)]))
    elif name == "forward":
        p.drawPolyline(QPolygonF([QPointF(9.5, 5), QPointF(16.5, 12), QPointF(9.5, 19)]))
    elif name == "reload":
        p.drawArc(QRectF(5, 5, 14, 14), 100 * 16, 290 * 16)
        p.drawPolyline(QPolygonF([QPointF(10, 2.5), QPointF(13, 5), QPointF(10, 7.5)]))
    elif name == "search":
        p.drawEllipse(QRectF(4.5, 4.5, 11, 11))
        p.drawLine(QPointF(14, 14), QPointF(19.5, 19.5))
    elif name == "gear":
        p.drawEllipse(QPointF(12, 12), 3, 3)
        p.drawEllipse(QPointF(12, 12), 6.5, 6.5)
        for k in range(8):
            a = math.radians(k * 45)
            p.drawLine(QPointF(12 + 6.5 * math.cos(a), 12 + 6.5 * math.sin(a)),
                       QPointF(12 + 9 * math.cos(a), 12 + 9 * math.sin(a)))
    elif name == "wheel":                       # a steering wheel: who's driving
        p.drawEllipse(QPointF(12, 12), 9, 9)
        p.drawEllipse(QPointF(12, 12.5), 2.4, 2.4)
        p.drawLine(QPointF(3.4, 11), QPointF(9.6, 12))
        p.drawLine(QPointF(20.6, 11), QPointF(14.4, 12))
        p.drawLine(QPointF(12, 15), QPointF(12, 20.6))
    elif name == "list":
        for y in (6, 12, 18):
            p.drawPoint(QPointF(4.5, y))
            p.drawLine(QPointF(9, y), QPointF(20, y))
    elif name == "pin":
        path = QPainterPath(QPointF(12, 21))
        path.cubicTo(QPointF(5, 14), QPointF(5, 11), QPointF(5, 9.5))
        path.cubicTo(QPointF(5, 1), QPointF(19, 1), QPointF(19, 9.5))
        path.cubicTo(QPointF(19, 11), QPointF(19, 14), QPointF(12, 21))
        p.drawPath(path)
        p.drawEllipse(QPointF(12, 9.6), 2.6, 2.6)
    elif name == "clock":
        p.drawEllipse(QPointF(12, 12), 9, 9)
        p.drawPolyline(QPolygonF([QPointF(12, 6.5), QPointF(12, 12), QPointF(16, 14.5)]))
    elif name == "help":
        p.drawEllipse(QPointF(12, 12), 9, 9)
        path = QPainterPath(QPointF(9.5, 9.5))
        path.cubicTo(QPointF(9.5, 6.5), QPointF(14.5, 6.5), QPointF(14.5, 9.5))
        path.cubicTo(QPointF(14.5, 11.5), QPointF(12, 11.5), QPointF(12, 13.5))
        p.drawPath(path)
        p.drawPoint(QPointF(12, 17))
    elif name == "warning":                     # the yellow diamond road sign
        p.drawPolygon(QPolygonF([QPointF(12, 2), QPointF(22, 12), QPointF(12, 22), QPointF(2, 12)]))
        p.drawLine(QPointF(12, 7.5), QPointF(12, 13))
        p.drawPoint(QPointF(12, 16.5))
    elif name == "copy":
        p.drawRoundedRect(QRectF(8.5, 8.5, 11, 11), 2.5, 2.5)
        p.drawPolyline(QPolygonF([QPointF(5, 15.5), QPointF(5, 6.5), QPointF(6.5, 5), QPointF(15.5, 5)]))
    elif name == "save":
        p.drawLine(QPointF(12, 4), QPointF(12, 15))
        p.drawPolyline(QPolygonF([QPointF(7.5, 11), QPointF(12, 15.5), QPointF(16.5, 11)]))
        p.drawPolyline(QPolygonF([QPointF(4.5, 16), QPointF(4.5, 20), QPointF(19.5, 20), QPointF(19.5, 16)]))
    elif name == "folder":
        path = QPainterPath(QPointF(4, 7))
        for x, y in ((9.5, 7), (11.5, 9), (20, 9), (20, 18), (4, 18)):
            path.lineTo(x, y)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "play":
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(8, 5.5), QPointF(18.5, 12), QPointF(8, 18.5)]))
    elif name == "stop":
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(6.5, 6.5, 11, 11), 2, 2)
    elif name == "record":
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(12, 12), 6, 6)
    elif name in ("box", "boxon"):              # a tick box, empty and ticked
        if name == "boxon":
            p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(3, 3, 18, 18), 4, 4)
        if name == "boxon":
            p.setPen(QPen(QColor("white"), 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF([QPointF(7.5, 12.5), QPointF(10.8, 15.8), QPointF(16.8, 8.8)]))
    elif name == "picture":
        p.drawRoundedRect(QRectF(3.5, 5, 17, 14), 2, 2)
        p.drawPolyline(QPolygonF([QPointF(4, 17), QPointF(9.5, 11.5), QPointF(13, 15), QPointF(15.5, 12.5),
                                  QPointF(20, 17)]))
    elif name == "pointer":
        p.drawPolygon(QPolygonF([QPointF(6, 3.5), QPointF(6, 19), QPointF(10.2, 15.2), QPointF(13, 21),
                                 QPointF(15.6, 19.8), QPointF(12.9, 14.2), QPointF(18.5, 14)]))
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


# ---------- the step list: stops along a route ----------

NUMBER, ACTION, THOUGHT = Qt.UserRole + 1, Qt.UserRole + 2, Qt.UserRole + 3


class StepDelegate(QStyledItemDelegate):
    """One stop per step: a numbered dot on a line, what it did, and why."""
    PAD, BADGE = 9, 24

    def _texts(self, index):
        action = str(index.data(ACTION) or index.data(Qt.DisplayRole) or "")
        thought = str(index.data(THOUGHT) or "")
        if len(action) > 200:
            action = action[:197].rstrip() + "…"
        if len(thought) > 200:
            thought = thought[:197].rstrip() + "…"
        return str(index.data(NUMBER) or ""), breakable(action), breakable(thought)

    def _width(self, option) -> int:
        w = option.rect.width()
        if w <= 0 and option.widget is not None:
            w = option.widget.viewport().width()
        return max(w, 160)

    def _text_rects(self, width: int, action: str, thought: str):
        tw = width - self.PAD * 2 - self.BADGE - 12
        flags = Qt.TextWordWrap
        a = QFontMetrics(font(14, QFont.DemiBold)).boundingRect(QRect(0, 0, tw, 10000), flags, action)
        t = QFontMetrics(font(13)).boundingRect(QRect(0, 0, tw, 10000), flags, thought) \
            if thought else QRect()
        return tw, a.height(), t.height()

    def sizeHint(self, option, index):
        _, action, thought = self._texts(index)
        width = self._width(option)
        _, ah, th = self._text_rects(width, action, thought)
        h = self.PAD * 2 + ah + (th + 3 if th else 0)
        return QSize(width, max(h, self.BADGE + self.PAD * 2))

    def paint(self, p: QPainter, option, index):
        num, action, thought = self._texts(index)
        r = option.rect
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if selected or hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(RAISED))
            p.drawRoundedRect(QRectF(r.adjusted(0, 1, 0, -1)), 9, 9)
        b = QRectF(r.x() + self.PAD, r.y() + self.PAD - 2, self.BADGE, self.BADGE)
        cx = b.center().x()
        p.setPen(QPen(QColor(tint_q(BLUE, 90)), 3))              # the road between the stops
        if index.row() > 0:
            p.drawLine(QPointF(cx, r.y()), QPointF(cx, b.y()))
        if index.row() < index.model().rowCount() - 1:
            p.drawLine(QPointF(cx, b.bottom()), QPointF(cx, r.bottom() + 1))
        p.setPen(QPen(QColor(BLUE), 2))
        p.setBrush(QColor(BLUE if selected else SURFACE))
        p.drawEllipse(b.adjusted(1, 1, -1, -1))
        p.setPen(QColor("white" if selected else BLUE))
        p.setFont(font(12 if len(num) < 3 else 10, QFont.Bold))
        p.drawText(b, Qt.AlignCenter, num)
        tw, ah, th = self._text_rects(r.width(), action, thought)
        x = int(b.right()) + 12
        y = r.y() + self.PAD
        flags = Qt.TextWordWrap
        p.setPen(QColor(TEXT))
        p.setFont(font(14, QFont.DemiBold))
        p.drawText(QRect(x, y, tw, ah), flags, action)
        if thought:
            p.setPen(QColor(MUTED))
            p.setFont(font(13))
            p.drawText(QRect(x, y + ah + 3, tw, th), flags, thought)
        p.restore()


def breakable(text: str) -> str:
    """Lets a long web address wrap at its slashes instead of running off the edge."""
    return re.sub(r"\S{28,}", lambda m: re.sub(r"([/&+?=._-])", "\\1\u200b", m.group(0)), text)


def tint_q(hex_color: str, alpha: int) -> QColor:
    c = QColor(hex_color)
    c.setAlpha(alpha)
    return c


class StepList(QListWidget):
    """The steps, with a hint when there are none yet."""

    def __init__(self, empty_text: str):
        super().__init__()
        self.empty_text = empty_text
        self.setItemDelegate(StepDelegate(self))
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.doItemsLayout()             # re-wrap the text to the new width

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.count():
            return
        p = QPainter(self.viewport())
        p.setPen(QColor(MUTED))
        p.setFont(font(14))
        r = self.viewport().rect()
        p.drawText(r.adjusted(24, 0, -24, -r.height() // 5), Qt.AlignCenter | Qt.TextWordWrap, self.empty_text)
        p.end()


def fit_text(text: str, px: int, width: int, weight: Optional[QFont.Weight] = None) -> str:
    """One line of text, cut with … if it's wider than width."""
    fm = QFontMetrics(font(px, weight or QFont.Normal))
    return fm.elidedText(" ".join(text.split()), Qt.ElideRight, width)
