"""The one browser the app keeps open, shared by you and the agent.

It opens when the app starts and stays open between jobs, so you can browse, sign in
to sites and pass checks yourself, then give Fara a job in the same browser.

It uses your installed Google Chrome (with its own profile, kept apart from yours) and
falls back to the browser the app downloaded if Chrome isn't installed. The Chrome
window sits out of sight and is shown in the app's left pane; tick "Also show the
browser in its own window" in Settings to see the real window too.
"""

import asyncio
import logging
import re
import threading
import time
from concurrent.futures import Future
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote_plus

from . import pagetext, recorder
from .config import Config
from .control import Control
from .live import LiveFeed
from .paths import chrome_profile_dir, find_chrome, profile_dir

log = logging.getLogger(__name__)

VIEW_W, VIEW_H = 1440, 900

# Keep drawing even though the window is out of sight, so the pane stays live.
KEEP_DRAWING = ["--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
                "--disable-background-timer-throttling",
                "--disable-features=CalculateNativeWinOcclusion"]
# Out of sight, and drawn at 1 screen pixel per page pixel whatever the screen's scaling,
# so the whole 1440x900 page fits on more screens when the pane shows Chrome itself.
# The window is a little bigger than the page, for Chrome's own bars; the page sits in
# its top-left corner. 1090 tall still fits a 1080-high screen (Windows allows +20).
# Page zoom steps, the same as Chrome's Ctrl+ and Ctrl-.
ZOOMS = (0.5, 0.67, 0.75, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0)
ZOOM_JS = "z => { document.documentElement.style.zoom = (z === 1 ? '' : String(z)); }"

WINDOW_W, WINDOW_H = VIEW_W + 20, VIEW_H + 190
OUT_OF_SIGHT = ["--hide-crash-restore-bubble", "--window-position=-32000,-32000", f"--window-size={WINDOW_W},{WINDOW_H}",
                "--force-device-scale-factor=1"]
# Chrome trims its first window to fit the screen's free area (above the taskbar), which
# can cut the page's bottom rows off. Sizing it again once it's open gets the full height.
WINDOW_BOUNDS = {"left": -32000, "top": -32000, "width": WINDOW_W, "height": WINDOW_H}


async def size_window(context, page) -> None:
    """Gives the out-of-sight Chrome window its full size. Harmless if it can't."""
    try:
        cdp = await context.new_cdp_session(page)
        wid = (await cdp.send("Browser.getWindowForTarget"))["windowId"]
        await cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": WINDOW_BOUNDS})
        await cdp.detach()
    except Exception as e:                      # an old Chrome, or the page closed
        log.info("Couldn't size Chrome's window: %s", e)


HOME_ADDRESS = re.compile(r"^(localhost|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|"
                          r"172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?(/|$)", re.I)


def web_address(text: str) -> str:
    """What you typed, as something the browser can open: an address, or a search for anything else."""
    text = text.strip()
    if not text or "://" in text or text.startswith("about:"):
        return text
    if HOME_ADDRESS.match(text):                 # your own PC or network, where https rarely answers
        return "http://" + text
    if " " in text or "." not in text:
        return "https://www.bing.com/search?q=" + quote_plus(text)
    return "https://" + text


IN_USE = "The agent's browser is already open in another copy of this app. Close that one first."


async def _free_to_open(profile: Path, secs: float = 6.0) -> None:
    """Chrome holds a file in its profile while it's open. A second Chrome on the same profile doesn't start:
    it opens a window in the first one and leaves. So look first, and give one that's just closing a moment."""
    end = time.monotonic() + secs
    while True:
        try:
            if not (profile / "lockfile").exists():
                return
            with open(profile / "lockfile", "r+b"):
                return
        except FileNotFoundError:
            return
        except OSError:
            if time.monotonic() > end:
                raise RuntimeError(IN_USE) from None
        await asyncio.sleep(0.3)


def _forget_crash(profile: Path) -> None:
    """After a power cut or a crash, Chrome asks "Restore pages?" in a little window of its own, which would
    land on top of the app. Marking the last visit as closed properly keeps it quiet."""
    prefs = profile / "Default" / "Preferences"
    try:
        text = prefs.read_text(encoding="utf-8")
        calm = text.replace('"exit_type":"Crashed"', '"exit_type":"Normal"')
        if calm != text:
            prefs.write_text(calm, encoding="utf-8")
    except (OSError, UnicodeDecodeError):            # a new profile, or nothing to mend
        pass


def make_env(cfg: Config):
    try:
        from fara.environments.playwright import PlaywrightEnvironment
    except ImportError as e:                    # a clash while loading; what did load stays loaded
        log.warning("Loading the agent again: %s", e, exc_info=True)
        from fara.environments.playwright import PlaywrightEnvironment

    chrome = find_chrome()

    class AppBrowser(PlaywrightEnvironment):
        async def _init_persistent_browser(self) -> None:
            args = list(KEEP_DRAWING)
            if not cfg.browser_window:
                args += OUT_OF_SIGHT
            kw = dict(headless=False, args=args, viewport={"width": VIEW_W, "height": VIEW_H})
            if chrome:
                kw["executable_path"] = chrome
            await _free_to_open(Path(self.config.browser_data_dir))
            _forget_crash(Path(self.config.browser_data_dir))
            self._context = await self._playwright.chromium.launch_persistent_context(
                self.config.browser_data_dir, **kw)
            pages = self._context.pages
            self._page = pages[0] if pages else await self._context.new_page()
            if not cfg.browser_window:
                await size_window(self._context, self._page)

        async def get_page_markdown(self) -> str:
            return pagetext.compact(await super().get_page_markdown())

    return AppBrowser(
        viewport_width=VIEW_W, viewport_height=VIEW_H, headless=False,
        browser_channel="chromium", start_page="about:blank", single_tab_mode=True,
        browser_data_dir=str(chrome_profile_dir() if chrome else profile_dir()))


class BrowserSession:
    """Runs the browser on its own thread. Everything here is safe to call from the window."""

    def __init__(self, cfg: Config, *,
                 on_frame: Callable[[bytes], None] = lambda b: None,
                 on_driver: Callable[[str, str], None] = lambda who, why: None,
                 on_turn: Callable[[str], None] = lambda why: None,
                 on_url: Callable[[str], None] = lambda u: None,
                 on_failed: Callable[[str], None] = lambda e: None,
                 env_factory=None):
        self.cfg = cfg
        self.on_frame, self.on_url, self.on_failed = on_frame, on_url, on_failed
        self.on_driver, self.on_turn = on_driver, on_turn
        self.env_factory = env_factory or (lambda: make_env(cfg))
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.env = None
        self.feed: Optional[LiveFeed] = None
        self.control: Optional[Control] = None
        self.ready = threading.Event()
        self.error = ""
        self._thread: Optional[threading.Thread] = None
        self._closing: Optional[asyncio.Event] = None
        self._last_url = ""
        self._mouse_buttons = 0
        self._clicks = 1
        self._first = ""                    # an address typed before the browser was open
        self._going: set = set()            # what the window asked for that hasn't finished
        self._openers: dict = {}            # a pop-up page: the page that opened it
        self.zoom = float(getattr(cfg, "page_zoom", 1.0) or 1.0)
        self.recorder = recorder.Recorder()

    # ---------- life ----------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._main, daemon=True)
        self._thread.start()

    def _main(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._life())
        finally:
            self.loop.close()

    async def _life(self) -> None:
        self._closing = asyncio.Event()
        self.control = Control(self.on_driver, self.on_turn)
        try:
            self.env = self.env_factory()
            await self.env.initialize()
            self.env._lba_control = self.control
            context = getattr(self.env, "_context", None)
            if context is not None:
                context.on("page", lambda p: asyncio.ensure_future(self._new_tab(p)))
                context.on("page", self._keep_zoom)
                for p in context.pages:
                    self._keep_zoom(p)
                    asyncio.ensure_future(self._apply_zoom(p))
                context.on("close", lambda *_: self._chrome_gone())
                await self._open_start_page()
            self.feed = LiveFeed(self.env, self.on_frame, width=VIEW_W, height=VIEW_H)
            self.feed.start()
        except Exception as e:
            log.exception("The browser didn't open")
            self.error = _plain(e)
            self.ready.set()
            self.on_failed(self.error)
            return
        self.ready.set()
        watcher = asyncio.ensure_future(self._watch_page())
        await self._closing.wait()
        watcher.cancel()
        # A job that's still going ends here, and gets to say so, before the thread does.
        going = set(self._going)
        for task in going:
            task.cancel()
        if going:
            await asyncio.wait(going, timeout=3)
        if self.feed:
            await self.feed.stop()
        try:
            await self.env.close()
        except Exception:
            pass

    async def _open_start_page(self) -> None:
        """No internet, or a mistyped start page, must not stop the browser from opening."""
        opened = None
        while opened != (self._first or web_address(self.cfg.start_page)):       # you may type one meanwhile
            opened = self._first or web_address(self.cfg.start_page)
            try:
                await self.env._page.goto(opened, wait_until="commit", timeout=20000)
            except Exception as e:
                log.warning("The start page didn't open: %s", e)

    def _chrome_gone(self) -> None:
        """Chrome was closed or crashed, and not by us."""
        if not self._closing.is_set() and not self.error:
            log.warning("Chrome closed by itself")
            self.error = "The agent's browser was closed."
            self.on_failed(self.error)

    def close(self, wait: float = 5.0) -> None:
        if self.loop and self._closing and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self._closing.set)
            if self._thread:
                self._thread.join(wait)

    @property
    def is_open(self) -> bool:
        return self.ready.is_set() and not self.error and self.loop is not None

    def submit(self, coro) -> Future:
        """Runs a coroutine on the browser's thread."""
        async def tracked():
            me = asyncio.current_task()
            self._going.add(me)
            try:
                return await coro
            finally:
                self._going.discard(me)
        return asyncio.run_coroutine_threadsafe(tracked(), self.loop)

    def _call(self, fn, *a) -> None:
        if self.is_open:
            self.loop.call_soon_threadsafe(fn, *a)

    async def _new_tab(self, page) -> None:
        # A link you clicked opened a new tab: show it. (Fara's own tab changes are
        # handled by Fara.)
        if not self.control.you_drive or page is getattr(self.env, "_page", None):
            return
        try:
            if await self._answers_to(page):          # a sign-in pop-up: the page behind it waits for its answer
                self._openers[page] = self.env._page
                self.env._page = page
            else:
                await self.env._swap_to_new_page(page)
            await self.env._controller.on_new_page(page)
        except Exception:
            pass

    @staticmethod
    async def _answers_to(page) -> bool:
        """True when the page that opened this one is still waiting to hear from it."""
        try:
            return await page.evaluate("!!window.opener")
        except Exception:                             # still loading: keep both, closing one could break a sign-in
            return True

    async def _page_closed(self, gone) -> None:
        """The page on show closed itself, as sign-in pop-ups do: go back to the one behind it."""
        behind = self._openers.pop(gone, None)
        open_ones = [p for p in self.env._context.pages if not p.is_closed()]
        self.env._page = behind if behind in open_ones else \
            open_ones[-1] if open_ones else await self.env._context.new_page()

    async def _watch_page(self) -> None:
        while True:
            page = getattr(self.env, "_page", None)
            if page is not None and getattr(self.env, "_context", None) is not None and page.is_closed():
                try:
                    await self._page_closed(page)
                except Exception:                     # Chrome is on its way out
                    pass
                await asyncio.sleep(0.5)
                continue
            url = getattr(page, "url", "") if page is not None else ""
            if url and url != self._last_url:
                self._last_url = url
                self.on_url(url)
            await asyncio.sleep(0.5)

    # ---------- page zoom (like Ctrl+ in Chrome; the agent sees it too) ----------

    def _keep_zoom(self, page) -> None:
        """Every page that loads gets the chosen zoom."""
        page.on("domcontentloaded", lambda *_: asyncio.ensure_future(self._apply_zoom(page)))

    async def _apply_zoom(self, page) -> None:
        try:
            await page.evaluate(ZOOM_JS, self.zoom)
        except Exception:
            pass                     # the page was closing or still blank

    def set_zoom(self, zoom: float) -> None:
        self.zoom = zoom
        if not self.is_open:
            return

        async def go():
            context = getattr(self.env, "_context", None)
            for p in (context.pages if context is not None else []):
                await self._apply_zoom(p)
        self.submit(go())

    # ---------- who drives ----------

    def take_control(self, why: str = "") -> None:
        self._call(self.control.take, why)

    def hand_back(self) -> None:
        self._call(self.control.give_back)

    # ---------- your mouse and keys ----------

    def mouse(self, kind: str, u: float, v: float, button: str = "left", clicks: int = 1,
              modifiers: int = 0) -> None:
        """kind: press, release or move. u, v: where on the picture, 0..1."""
        if not self.is_open:
            return
        bit = {"left": 1, "right": 2, "middle": 4}.get(button, 0)
        if kind == "press":
            self._mouse_buttons |= bit
            self._clicks = clicks
        elif kind == "release":
            self._mouse_buttons &= ~bit
        x, y = self.feed.to_page(u, v)
        params = {"type": {"press": "mousePressed", "release": "mouseReleased", "move": "mouseMoved"}[kind],
                  "x": x, "y": y, "modifiers": modifiers, "buttons": self._mouse_buttons,
                  "button": button if kind != "move" else ("left" if self._mouse_buttons & 1 else "none"),
                  "clickCount": self._clicks if kind != "move" else 0}        # a double-click ends on two as well
        self.submit(self.feed.send("Input.dispatchMouseEvent", params))

    def wheel(self, u: float, v: float, dx: float, dy: float) -> None:
        if not self.is_open:
            return
        x, y = self.feed.to_page(u, v)
        self.submit(self.feed.send("Input.dispatchMouseEvent", {
            "type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy}))

    def key(self, events: list) -> None:
        """events: CDP key events made by ui.keys (press and release)."""
        if not self.is_open:
            return

        async def go():
            for e in events:
                await self.feed.send("Input.dispatchKeyEvent", e)
        self.submit(go())

    def type_text(self, text: str) -> None:
        if self.is_open and text:
            self.submit(self.feed.send("Input.insertText", {"text": text}))

    # ---------- the bar above the pane ----------

    def go_to(self, address: str) -> None:
        url = web_address(address)
        if not url:
            return
        if not self.is_open:                          # typed while it's opening: it opens there instead
            self._first = url
            return
        self._call(self.recorder.note, "open", url)
        self._page_call(lambda p: p.goto(url, wait_until="commit"))

    def back(self) -> None:
        self._call(self.recorder.note, "back")
        self._page_call(lambda p: p.go_back(wait_until="commit"))

    # ---------- teach by showing ----------

    def start_recording(self, on_event=lambda act: None, on_secret=lambda: None) -> Future:
        """From now on, what you do in the page is written down as steps."""
        self.recorder.on_event, self.recorder.on_secret = on_event, on_secret
        return self.submit(self.recorder.start(self.env))

    def stop_recording(self) -> Future:
        async def go():
            return self.recorder.stop()
        return self.submit(go())

    def forward(self) -> None:
        self._page_call(lambda p: p.go_forward(wait_until="commit"))

    def reload(self) -> None:
        self._page_call(lambda p: p.reload(wait_until="commit"))

    def _page_call(self, make) -> None:
        if not self.is_open:
            return

        async def go():
            page = getattr(self.env, "_page", None)
            if page is None:
                return
            try:
                await make(page)
            except Exception:
                pass
        self.submit(go())


def _plain(e: Exception) -> str:
    text = f"{type(e).__name__}: {e}"
    if "Executable doesn't exist" in text:
        return "The agent's browser isn't installed. Run setup again."
    if IN_USE in text or "ProcessSingleton" in text or "user data directory is already in use" in text:
        return IN_USE
    return "The browser didn't open: " + text


def wait_open(session: BrowserSession, secs: float = 60) -> bool:
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if session.ready.wait(0.2):
            return session.is_open
    return False
