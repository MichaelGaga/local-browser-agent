"""The browser's page inside the app: painted to fit, clickable, and typed into like the real thing."""

import time
from typing import Optional

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import winthumb
from ..browser import BrowserSession
from . import keys, theme


class LiveView(QWidget):
    """The browser, painted to fit whatever room the window gives it, and clickable.
    Your mouse and keys go to the page. It never asks for more room, so the window
    can't grow by itself."""

    def __init__(self):
        super().__init__()
        self.image: Optional[QImage] = None
        self.message = "The browser opens here once setup is done"
        self.live = False             # False while you're looking at an older step's picture
        self.session: Optional[BrowserSession] = None
        self.on_touch = lambda: None  # called when you click or type in the page
        self.covered = lambda: False  # True while a guide bubble sits over the pane
        self.on_zoom = lambda step: None   # Ctrl+scroll / Ctrl+plus/minus/0: +1, -1, 0 = 100%
        self._img_rect = QRect()
        self._last_move = 0.0
        self._holding = False        # a mouse button went down on the page and hasn't come up
        self.thumb: Optional[winthumb.Thumbnail] = None    # Chrome itself, drawn by Windows
        self._thumb_timer = QTimer(self)
        self._thumb_timer.setInterval(400)
        self._thumb_timer.timeout.connect(self._refresh_thumb)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumSize(320, 200)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)

    # ---- Chrome itself in the pane (Windows) ----

    def attach_thumb(self, thumb: "winthumb.Thumbnail") -> None:
        self.detach_thumb()
        self.thumb = thumb
        self._thumb_timer.start()
        self.update()

    def detach_thumb(self) -> None:
        if self.thumb:
            self.thumb.close()
        self.thumb = None
        self._thumb_timer.stop()
        self.update()

    @property
    def _windows_draws(self) -> bool:
        return bool(self.thumb and self.thumb.ok and self.thumb.size[0] and not self.covered())

    @property
    def direct(self) -> bool:
        """True while the pane shows Chrome itself rather than a picture."""
        return self.live and self._windows_draws

    def _refresh_thumb(self):
        if self.thumb:
            self.thumb.refresh_source()
            self.update()      # also catches a guide bubble opening or closing over the pane

    def moveEvent(self, e):
        self.update()          # the pane moved inside the window: move Chrome with it
        super().moveEvent(e)

    def hideEvent(self, e):
        if self.thumb:
            self.thumb.hide()
        super().hideEvent(e)

    def _paint_direct(self, r: QRect) -> None:
        """Windows draws Chrome on top of this spot."""
        sw, sh = self.thumb.size
        x, _, w, h = winthumb.fit(sw, sh, r.width(), r.height())
        y = 0                                       # any room left over goes under the page
        self._img_rect = QRect(x, y, w, h)
        at = self.mapTo(self.window(), QPoint(x, y))
        dpr = self.devicePixelRatioF()
        self.thumb.show(round(at.x() * dpr), round(at.y() * dpr), round(w * dpr), round(h * dpr))

    def show_bytes(self, data: bytes, live: bool) -> None:
        if live and self._windows_draws:
            if not self.live:
                self.live = True
                self.update()
            return             # Windows is already drawing Chrome itself here
        img = QImage.fromData(data)
        if not img.isNull():
            self.image, self.live = img, live
            self.update()

    def show_live(self) -> None:
        """Back from an older step's picture to the page itself."""
        self.live = True
        self.update()

    def show_file(self, path: str) -> None:
        img = QImage(path)
        if not img.isNull():
            self.image, self.live = img, False
            self.update()

    def show_message(self, text: str) -> None:
        self.image, self.message, self.live = None, text, False
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = self.rect()
        p.fillRect(r, QColor(theme.RAISED if self.image is None and not self.direct else theme.HOVER))
        if self.direct:
            self._paint_direct(r)
            return
        if self.thumb:
            self.thumb.hide()
        if self.image is None:
            self._img_rect = QRect()
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.font(15))
            p.drawText(r.adjusted(40, 0, -40, 0), Qt.AlignCenter | Qt.TextWordWrap, self.message)
            return
        img = self.image.scaled(r.size() * self.devicePixelRatioF(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        x, _, w, h = winthumb.fit(img.width(), img.height(), r.width(), r.height())
        y = 0
        self._img_rect = QRect(x, y, w, h)
        p.drawImage(self._img_rect, img)

    # ---- your mouse and keys go to the page ----

    def _spot(self, pos):
        r = self._img_rect
        if r.isEmpty() or not self.live or self.session is None:
            return None
        u, v = (pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height()
        if not (0 <= u <= 1 and 0 <= v <= 1):
            if not self._holding:
                return None
            u, v = min(max(u, 0.0), 1.0), min(max(v, 0.0), 1.0)     # a drag that left the page stays at its edge
        return u, v

    @staticmethod
    def _button(b) -> str:
        return {Qt.LeftButton: "left", Qt.RightButton: "right", Qt.MiddleButton: "middle"}.get(b, "none")

    def _mouse(self, kind, e, clicks=1):
        spot = self._spot(e.position())
        if spot is None:
            return False
        if kind == "press":
            self.setFocus()
            self.on_touch()
            self._holding = True
        self.session.mouse(kind, spot[0], spot[1], self._button(e.button()), clicks,
                           keys.modifiers(e.modifiers()))
        return True

    def mousePressEvent(self, e):
        if not self._mouse("press", e):
            super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if not self._mouse("press", e, clicks=2):
            super().mouseDoubleClickEvent(e)

    def mouseReleaseEvent(self, e):
        sent = self._mouse("release", e, clicks=1)
        self._holding = e.buttons() != Qt.NoButton
        if not sent:
            super().mouseReleaseEvent(e)

    def mouseMoveEvent(self, e):
        now = time.monotonic()
        if e.buttons() == Qt.NoButton and now - self._last_move < 0.016:
            return
        self._last_move = now
        self._mouse("move", e)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:      # Ctrl+scroll zooms, like in Chrome
            dy = e.angleDelta().y()
            if dy:
                self.on_zoom(1 if dy > 0 else -1)
            return
        spot = self._spot(e.position())
        if spot is None:
            return
        self.on_touch()
        d = e.angleDelta()
        self.session.wheel(spot[0], spot[1], -d.x(), -d.y())

    def keyPressEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            step = {Qt.Key_Plus: 1, Qt.Key_Equal: 1, Qt.Key_Minus: -1, Qt.Key_0: 0}.get(e.key())
            if step is not None:
                self.on_zoom(step)
                return
        if not self.live or self.session is None:
            return super().keyPressEvent(e)
        out = keys.translate(e)
        if out is None:
            return
        self.on_touch()
        kind, data = out
        if kind == "text":
            self.session.type_text(data)
        else:
            self.session.key(data)

    def focusNextPrevChild(self, _next):
        return False          # Tab goes to the page, not to the app's next box
