"""Your clicks and keys in the pane reach the page in the right spot."""

import asyncio
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import QApplication

from lba.browser import BrowserSession
from lba.config import Config
from lba.live import LiveFeed
from lba.ui import keys


def test_feed_maps_picture_spots_to_page_pixels():
    async def go():
        feed = LiveFeed(object(), lambda b: None)
        assert feed.to_page(0.5, 0.5) == (720.0, 450.0)
        feed._frame(_Sess(), {"data": "", "sessionId": 1,
                              "metadata": {"deviceWidth": 1280, "deviceHeight": 800}})
        assert feed.to_page(0.25, 1.0) == (320.0, 800.0)
        await asyncio.sleep(0)
    asyncio.run(go())


class _Sess:
    async def send(self, *a):
        pass


def test_session_sends_mouse_wheel_and_keys():
    sent = []

    class Feed:
        def to_page(self, u, v):
            return u * 1000, v * 500

        async def send(self, method, params):
            sent.append((method, params))

    s = BrowserSession(Config())
    s.loop = asyncio.new_event_loop()
    import threading
    threading.Thread(target=s.loop.run_forever, daemon=True).start()
    s.ready.set()
    s.feed = Feed()
    s.mouse("press", 0.5, 0.2)
    s.mouse("release", 0.5, 0.2)
    s.wheel(0.1, 0.1, 0, 120)
    s.type_text("hello")
    s.key([{"type": "keyDown", "key": "a"}, {"type": "keyUp", "key": "a"}])
    import time
    time.sleep(0.3)
    s.loop.call_soon_threadsafe(s.loop.stop)
    kinds = [(m, p.get("type")) for m, p in sent]
    assert ("Input.dispatchMouseEvent", "mousePressed") in kinds
    press = next(p for m, p in sent if p.get("type") == "mousePressed")
    assert (press["x"], press["y"], press["button"], press["clickCount"]) == (500, 100, "left", 1)
    assert next(p for m, p in sent if p.get("type") == "mouseWheel")["deltaY"] == 120
    assert ("Input.insertText", None) in kinds
    assert sum(1 for m, _ in kinds if m == "Input.dispatchKeyEvent") == 2


def _key(k, text="", mods=Qt.NoModifier):
    return QKeyEvent(QKeyEvent.KeyPress, k, mods, text)


def test_keys_translate():
    QApplication.instance() or QApplication([])
    kind, ev = keys.translate(_key(Qt.Key_A, "a"))
    assert kind == "keys" and ev[0]["text"] == "a" and ev[0]["type"] == "keyDown" and ev[1]["type"] == "keyUp"
    kind, ev = keys.translate(_key(Qt.Key_Return, "\r"))
    assert ev[0]["key"] == "Enter" and ev[0]["text"] == "\r" and ev[0]["windowsVirtualKeyCode"] == 13
    kind, ev = keys.translate(_key(Qt.Key_Backspace))
    assert ev[0]["type"] == "rawKeyDown" and ev[0]["key"] == "Backspace"
    kind, ev = keys.translate(_key(Qt.Key_A, "\x01", Qt.ControlModifier))
    assert ev[0]["commands"] == ["selectAll"] and "text" not in ev[0]
    QGuiApplication.clipboard().setText("pasted words")
    assert keys.translate(_key(Qt.Key_V, "\x16", Qt.ControlModifier)) == ("text", "pasted words")
    assert keys.translate(_key(Qt.Key_Shift)) is None
