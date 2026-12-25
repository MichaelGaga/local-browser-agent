"""The left pane can show Chrome itself (Windows draws it there). Here a stand-in plays
Chrome's part, so the pane's side of it is checked on any machine."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget

from lba import winthumb
from lba.ui import main_window as mw
from lba.ui.live_view import LiveView


class FakeThumb:
    def __init__(self, size=(1440, 900)):
        self.ok, self.size, self.shown, self.hidden, self.closed = True, size, [], 0, False

    def refresh_source(self):
        return False

    def show(self, x, y, w, h, visible=True):
        self.shown.append((x, y, w, h))

    def hide(self):
        self.hidden += 1

    def close(self):
        self.closed, self.ok = True, False


class FakeSession:
    def __init__(self):
        self.moves = []

    def mouse(self, kind, u, v, button, clicks, mods):
        self.moves.append((kind, round(u, 2), round(v, 2)))


def _app():
    return QApplication.instance() or QApplication([])


def test_fit_and_shape():
    assert winthumb.fit(1440, 900, 720, 900) == (0, 225, 720, 450)
    assert winthumb.fit(1440, 900, 0, 10) == (0, 0, 0, 0)
    assert winthumb.whole_page(1440, 900, 1440, 900)
    assert not winthumb.whole_page(1440, 700, 1440, 900)        # Windows squeezed Chrome
    assert not winthumb.whole_page(1044, 645, 1440, 900)        # cut off, though the shape is close
    assert winthumb.find_chrome_window() is None or os.name == "nt"


def test_pane_draws_chrome_and_steps_aside(tmp_path):
    app = _app()
    top = QWidget()
    top.resize(900, 600)
    view = LiveView()
    view.setParent(top)
    view.setGeometry(20, 30, 800, 500)
    top.show()
    view.session = FakeSession()
    thumb = FakeThumb()
    view.attach_thumb(thumb)

    view.show_bytes(b"not a picture", live=True)   # live frame: Windows draws, no decoding
    view.repaint()
    app.processEvents()
    assert view.direct and thumb.shown
    x, y, w, h = thumb.shown[-1]
    dpr = view.devicePixelRatioF()
    assert (round(w / dpr), round(h / dpr)) == (800, 500)       # 1440x900 shape, filling the pane
    assert round(x / dpr) == 20 and round(y / dpr) == 30

    # Clicks land on the matching spot of the page.
    e = QMouseEvent(QMouseEvent.MouseButtonPress, QPointF(400, 250), QPointF(0, 0),
                    Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    view.mousePressEvent(e)
    assert view.session.moves[-1] == ("press", 0.5, 0.5)

    # A guide bubble over the pane: Chrome steps aside so the bubble shows.
    view.covered = lambda: True
    view.repaint()
    assert not view.direct and thumb.hidden
    view.covered = lambda: False

    # An older step's picture: Chrome is hidden and the picture shows.
    pic = tmp_path / "step.png"
    Image.new("RGB", (1440, 900), "red").save(pic)
    view.show_file(str(pic))
    view.repaint()
    assert not view.direct

    view.detach_thumb()
    assert thumb.closed and view.thumb is None
    top.close()


def test_took_words():
    assert mw.took_words(42.4) == "42 sec"
    assert mw.took_words(83) == "1 min 23 sec"
    assert mw.took_words(120) == "2 min"
    assert mw.took_words(3720) == "1 hr 2 min"
