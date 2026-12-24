"""The app's look: colours, the Inter font, the stylesheet, line icons and the step cards."""

import math
from typing import Optional

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetrics, QIcon, QPainter, QPainterPath,
                           QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import QListWidget, QStyle, QStyledItemDelegate

from ..paths import resource

BG = "#0B0D12"          # window
SURFACE = "#12151C"     # cards
RAISED = "#191D27"      # fields, buttons
HOVER = "#212634"
BORDER = "#252A37"
TEXT = "#E7E9EF"
MUTED = "#8B92A5"
FAINT = "#5B6275"
ACCENT = "#7C6CFF"
ACCENT_2 = "#5B8CFF"
GREEN = "#34D399"
AMBER = "#FBBF24"
BLUE = "#60A5FA"
RED = "#F87171"

GRADIENT = f"qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {ACCENT}, stop:1 {ACCENT_2})"
GRADIENT_HOVER = "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #8E80FF, stop:1 #739CFF)"

FAMILY = "Inter"
_fonts_loaded = False


def tint(hex_color: str, alpha: int) -> str:
    """A see-through version of a colour, for soft backgrounds."""
    c = QColor(hex_color)
    return f"rgba({c.red()},{c.green()},{c.blue()},{alpha})"


def load_fonts() -> str:
    """Loads the Inter font shipped with the app. Falls back to Segoe UI if it can't."""
    global _fonts_loaded, FAMILY
    if not _fonts_loaded:
        _fonts_loaded = True
        found = False
        for w in ("Regular", "Medium", "SemiBold", "Bold"):
            path = resource(f"fonts/Inter-{w}.otf")
            if path.exists() and QFontDatabase.addApplicationFont(str(path)) >= 0:
                found = True
        if not found and "Inter" not in QFontDatabase.families():
            FAMILY = "Segoe UI Variable Text" if "Segoe UI Variable Text" in QFontDatabase.families() else "Segoe UI"
    return FAMILY


def font(px: int, weight: QFont.Weight = QFont.Normal) -> QFont:
    f = QFont(FAMILY)
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


def stylesheet() -> str:
    fam = f'"{FAMILY}", "Segoe UI Variable Text", "Segoe UI", sans-serif'
    return f"""
* {{ font-family: {fam}; }}
QWidget {{ background:{BG}; color:{TEXT}; font-size:13px; }}
QToolTip {{ background:{RAISED}; color:{TEXT}; border:1px solid {BORDER}; border-radius:6px; padding:6px 8px; }}
QDialog {{ background:{SURFACE}; }}
QDialog QLabel {{ background:transparent; }}

QFrame#card {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:14px; }}
QFrame#card QLabel, QFrame#card QCheckBox {{ background:transparent; }}
QFrame#updateBar {{ background:{tint(ACCENT, 38)}; border:1px solid {ACCENT}; border-radius:12px; }}
QFrame#updateBar QLabel {{ background:transparent; font-weight:600; }}
QLabel#cardTitle {{ color:{MUTED}; font-size:11px; font-weight:600; letter-spacing:1px; background:transparent; }}
QFrame#card QLabel#count {{ background:{RAISED}; color:{MUTED}; border-radius:10px; padding:0 8px;
    min-height:20px; max-height:20px; min-width:8px; font-size:11px; font-weight:600; }}
QLabel#brand {{ font-size:15px; font-weight:600; background:transparent; }}
QLabel#version {{ color:{FAINT}; font-size:12px; background:transparent; }}
QLabel#muted {{ color:{MUTED}; background:transparent; }}
QLabel#chip {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:13px; padding:4px 12px; color:{MUTED}; font-size:12px; }}

QPlainTextEdit, QLineEdit, QComboBox, QDoubleSpinBox {{
    background:{RAISED}; border:1px solid {BORDER}; border-radius:10px; padding:8px 10px;
    selection-background-color:{ACCENT}; }}
QPlainTextEdit:focus, QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus {{ border:1px solid {ACCENT}; }}
QPlainTextEdit#bare {{ background:transparent; border:none; padding:4px 2px; font-size:14px; }}
QPlainTextEdit#answer {{ background:transparent; border:none; padding:2px; font-size:14px; }}
QTextBrowser#answer {{ background:transparent; border:none; padding:4px; font-size:15px; color:{TEXT}; selection-background-color:{tint(ACCENT, 110)}; }}
QLineEdit#addressBar {{ border-radius:17px; padding:7px 14px; background:{RAISED}; }}
QComboBox::drop-down {{ border:none; width:28px; }}
QComboBox::down-arrow {{ image:url("{resource("chevron-down.png").as_posix()}"); width:12px; height:8px; }}
QComboBox QAbstractItemView {{ background:{RAISED}; border:1px solid {BORDER}; border-radius:8px;
    selection-background-color:{HOVER}; padding:4px; outline:none; }}
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width:0; border:none; }}

QPushButton {{ background:{RAISED}; border:1px solid {BORDER}; border-radius:10px; padding:8px 16px; font-weight:500; }}
QPushButton:hover {{ background:{HOVER}; border-color:#323949; }}
QPushButton:pressed {{ background:{BORDER}; }}
QPushButton:disabled {{ color:{FAINT}; background:{SURFACE}; border-color:{BORDER}; }}
QPushButton#primary {{ background:{GRADIENT}; border:none; color:white; font-weight:600; }}
QPushButton#primary:hover {{ background:{GRADIENT_HOVER}; }}
QPushButton#primary:disabled {{ background:{tint(ACCENT, 50)}; color:{tint("#FFFFFF", 110)}; }}
QPushButton#ghost {{ background:transparent; border:1px solid transparent; color:{MUTED}; }}
QPushButton#ghost:hover {{ background:{RAISED}; color:{TEXT}; }}
QPushButton#ghost:disabled {{ color:{FAINT}; background:transparent; }}
QPushButton#icon {{ background:transparent; border:1px solid transparent; border-radius:17px; padding:0;
    min-width:34px; max-width:34px; min-height:34px; max-height:34px; }}
QPushButton#icon:hover {{ background:{RAISED}; border-color:{BORDER}; }}
QPushButton#choice {{ text-align:left; padding:14px 16px; font-size:14px; border-radius:12px; }}
QPushButton#choice:checked {{ border:1px solid {ACCENT}; background:{tint(ACCENT, 28)}; }}

QCheckBox {{ spacing:10px; background:transparent; }}
QCheckBox::indicator {{ width:18px; height:18px; border-radius:5px; border:1px solid #3A4152; background:{RAISED}; }}
QCheckBox::indicator:checked {{ background:{ACCENT}; border-color:{ACCENT}; }}

QProgressBar {{ background:{RAISED}; border:none; border-radius:3px; max-height:6px; }}
QProgressBar::chunk {{ background:{GRADIENT}; border-radius:3px; }}

QLabel#pill {{ border-radius:13px; padding:4px 12px; font-weight:600; font-size:12px; }}
QLabel#driver {{ border-radius:10px; padding:9px 12px; font-weight:500; }}

QListWidget {{ background:transparent; border:none; outline:none; }}
QListWidget::item {{ border:none; }}

QSplitter::handle {{ background:transparent; }}
QSplitter::handle:horizontal {{ width:12px; }}

QScrollBar:vertical {{ background:transparent; width:10px; margin:2px; }}
QScrollBar::handle:vertical {{ background:#2B3140; border-radius:3px; min-height:30px; }}
QScrollBar::handle:vertical:hover {{ background:#3A4256; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background:none; height:0; }}
QScrollBar:horizontal {{ height:0; }}

QMessageBox {{ background:{SURFACE}; }}
QDialogButtonBox QPushButton {{ min-width:90px; }}
"""


# ---------- line icons, drawn so they stay sharp at any size ----------

def icon(name: str, color: str = TEXT, size: int = 18) -> QIcon:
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
    elif name == "help":
        p.drawEllipse(QPointF(12, 12), 9, 9)
        path = QPainterPath(QPointF(9.5, 9.5))
        path.cubicTo(QPointF(9.5, 6.5), QPointF(14.5, 6.5), QPointF(14.5, 9.5))
        path.cubicTo(QPointF(14.5, 11.5), QPointF(12, 11.5), QPointF(12, 13.5))
        p.drawPath(path)
        p.drawPoint(QPointF(12, 17))
    elif name == "copy":
        p.drawRoundedRect(QRectF(8.5, 8.5, 11, 11), 2.5, 2.5)
        p.drawPolyline(QPolygonF([QPointF(5, 15.5), QPointF(5, 6.5), QPointF(6.5, 5), QPointF(15.5, 5)]))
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
    elif name == "pointer":
        p.drawPolygon(QPolygonF([QPointF(6, 3.5), QPointF(6, 19), QPointF(10.2, 15.2), QPointF(13, 21),
                                 QPointF(15.6, 19.8), QPointF(12.9, 14.2), QPointF(18.5, 14)]))
    p.end()
    pm.setDevicePixelRatio(scale)
    return QIcon(pm)


# ---------- the step list: one small card per step ----------

NUMBER, ACTION, THOUGHT = Qt.UserRole + 1, Qt.UserRole + 2, Qt.UserRole + 3


class StepDelegate(QStyledItemDelegate):
    PAD, BADGE = 12, 24

    def _texts(self, index):
        action = str(index.data(ACTION) or index.data(Qt.DisplayRole) or "")
        thought = str(index.data(THOUGHT) or "")
        if len(thought) > 200:
            thought = thought[:197].rstrip() + "…"
        return str(index.data(NUMBER) or ""), action, thought

    def _width(self, option) -> int:
        w = option.rect.width()
        if w <= 0 and option.widget is not None:
            w = option.widget.viewport().width()
        return max(w, 160)

    def _text_rects(self, width: int, action: str, thought: str):
        tw = width - self.PAD * 2 - self.BADGE - 12
        a = QFontMetrics(font(13, QFont.DemiBold)).boundingRect(QRect(0, 0, tw, 10000), Qt.TextWordWrap, action)
        t = QFontMetrics(font(12)).boundingRect(QRect(0, 0, tw, 10000), Qt.TextWordWrap, thought) \
            if thought else QRect()
        return tw, a.height(), t.height()

    def sizeHint(self, option, index):
        _, action, thought = self._texts(index)
        width = self._width(option)
        _, ah, th = self._text_rects(width, action, thought)
        h = self.PAD * 2 + ah + (th + 4 if th else 0)
        return QSize(width, max(h, self.BADGE + self.PAD * 2))

    def paint(self, p: QPainter, option, index):
        num, action, thought = self._texts(index)
        r = option.rect.adjusted(2, 2, -2, -2)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if selected or hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(RAISED if selected else "#151923"))
            p.drawRoundedRect(QRectF(r), 10, 10)
            if selected:
                p.setBrush(QColor(ACCENT))
                p.drawRoundedRect(QRectF(r.x(), r.y() + 10, 3, r.height() - 20), 1.5, 1.5)
        # number badge
        b = QRectF(r.x() + self.PAD, r.y() + self.PAD - 2, self.BADGE, self.BADGE)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ACCENT) if selected else QColor(tint_q(ACCENT, 45)))
        p.drawEllipse(b)
        p.setPen(QColor("white") if selected else QColor("#B9B1FF"))
        p.setFont(font(11, QFont.Bold))
        p.drawText(b, Qt.AlignCenter, num)
        # text
        tw, ah, th = self._text_rects(r.width() + 4, action, thought)
        x = int(b.right()) + 12
        y = r.y() + self.PAD - 2
        p.setPen(QColor(TEXT))
        p.setFont(font(13, QFont.DemiBold))
        p.drawText(QRect(x, y, tw, ah), Qt.TextWordWrap, action)
        if thought:
            p.setPen(QColor(MUTED))
            p.setFont(font(12))
            p.drawText(QRect(x, y + ah + 4, tw, th), Qt.TextWordWrap, thought)
        p.restore()


def tint_q(hex_color: str, alpha: int) -> QColor:
    c = QColor(hex_color)
    c.setAlpha(alpha)
    return c


class StepList(QListWidget):
    """The step cards, with a hint when there are none yet."""

    def __init__(self, empty_text: str):
        super().__init__()
        self.empty_text = empty_text
        self.setItemDelegate(StepDelegate(self))
        self.setMouseTracking(True)
        self.setSpacing(2)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.doItemsLayout()             # re-wrap the text to the new width

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.count():
            return
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        r = self.viewport().rect()
        cx, cy = r.center().x(), r.center().y() - 20
        p.setPen(QPen(QColor(BORDER), 2, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(cx - 22, cy - 22, 44, 44), 12, 12)
        p.setPen(QPen(QColor(FAINT), 2, Qt.SolidLine, Qt.RoundCap))
        for k, w in enumerate((16, 12, 14)):
            p.drawLine(QPointF(cx - 8, cy - 7 + k * 7), QPointF(cx - 8 + w, cy - 7 + k * 7))
        p.setPen(QColor(MUTED))
        p.setFont(font(12))
        p.drawText(QRect(r.x() + 20, cy + 34, r.width() - 40, 60), Qt.AlignHCenter | Qt.TextWordWrap,
                   self.empty_text)
        p.end()


def card_title(text: str):
    from PySide6.QtWidgets import QLabel
    lab = QLabel(text.upper())
    lab.setObjectName("cardTitle")
    return lab


def soft_label_style(color: str, alpha: int = 34, border: Optional[str] = None) -> str:
    s = f"background:{tint(color, alpha)}; color:{color};"
    if border:
        s += f" border:1px solid {tint(color, 70)};"
    return s
