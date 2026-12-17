"""Streams the browser into the app window, live, and sends your clicks and keys back.

Chrome sends a picture of the page each time it changes (its "screencast"), which the
window paints in the left pane. Your mouse and keyboard in that pane go to the page the
same way. When a new tab opens, the feed follows it. If the pictures ever stop coming
(some PCs pause drawing for a window that's out of sight), a plain screenshot fills in
every few seconds so the pane never freezes.
"""

import asyncio
import base64
import time
from typing import Callable, Optional

Frame = Callable[[bytes], None]


class LiveFeed:
    def __init__(self, env, on_frame: Frame, fps: float = 12, width: int = 1440, height: int = 900,
                 fill_in_after: float = 3.0):
        self.env, self.on_frame = env, on_frame
        self.gap = 1.0 / fps
        self.size = (width, height)
        self.page_size = (float(width), float(height))   # the page's own size, in CSS pixels
        self.fill_in_after = fill_in_after
        self._page = None
        self._session = None
        self._last = 0.0
        self._task: Optional[asyncio.Task] = None

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self._watch())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        await self._detach()

    @property
    def page(self):
        return self._page

    async def send(self, method: str, params: dict) -> None:
        """Sends one input event (mouse, key, text) to the page on show."""
        s = self._session
        if s is not None:
            try:
                await s.send(method, params)
            except Exception:
                pass

    def to_page(self, u: float, v: float) -> tuple[float, float]:
        """Turns a spot on the picture (0..1 across, 0..1 down) into page pixels."""
        return u * self.page_size[0], v * self.page_size[1]

    async def _watch(self) -> None:
        while True:
            page = getattr(self.env, "_page", None)
            if page is not None and page is not self._page and not page.is_closed():
                try:
                    await self._attach(page)
                except Exception:
                    self._page = None     # try again on the next pass
            elif (self._page is not None and self.fill_in_after
                  and time.monotonic() - self._last > self.fill_in_after):
                await self._fill_in()
            await asyncio.sleep(0.3)

    async def _fill_in(self) -> None:
        self._last = time.monotonic()
        try:
            data = await self._page.screenshot(type="jpeg", quality=65)
        except Exception:
            return
        try:
            self.on_frame(data)
        except Exception:
            pass

    async def _attach(self, page) -> None:
        await self._detach()
        session = await page.context.new_cdp_session(page)
        session.on("Page.screencastFrame", lambda p: self._frame(session, p))
        await session.send("Page.startScreencast", {
            "format": "jpeg", "quality": 70, "everyNthFrame": 1,
            "maxWidth": self.size[0], "maxHeight": self.size[1]})
        self._page, self._session = page, session
        self._last = time.monotonic()

    async def _detach(self) -> None:
        s, self._session = self._session, None
        if s is not None:
            try:
                await s.send("Page.stopScreencast")
                await s.detach()
            except Exception:
                pass

    def _frame(self, session, params: dict) -> None:
        # Chrome waits for this reply before sending the next picture.
        asyncio.get_running_loop().create_task(self._ack(session, params.get("sessionId")))
        meta = params.get("metadata") or {}
        if meta.get("deviceWidth") and meta.get("deviceHeight"):
            self.page_size = (float(meta["deviceWidth"]), float(meta["deviceHeight"]))
        now = time.monotonic()
        if now - self._last < self.gap:
            return
        self._last = now
        try:
            self.on_frame(base64.b64decode(params["data"]))
        except Exception:
            pass

    @staticmethod
    async def _ack(session, sid) -> None:
        try:
            await session.send("Page.screencastFrameAck", {"sessionId": sid})
        except Exception:
            pass
