"""Shows the real Chrome window inside the app's left pane, on Windows.

Chrome sits out of sight. Windows can draw a live copy of any window into another
one (the same thing Alt+Tab uses), straight from the graphics card, so the pane
shows Chrome's own pixels the moment they change: no pictures sent across, no lag.
The page area alone is shown, not Chrome's tabs and address bar.

Anywhere this can't work (not Windows, Chrome not found, the call refused), the app
keeps the live picture it used before.
"""

import ctypes
import os
from typing import Optional

IS_WINDOWS = os.name == "nt"
OFF_SCREEN = -20000            # Chrome is parked at -32000,-32000 (see browser.py)

if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi")

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class THUMB_PROPS(ctypes.Structure):            # DWM_THUMBNAIL_PROPERTIES
        _fields_ = [("dwFlags", wintypes.DWORD), ("rcDestination", RECT), ("rcSource", RECT),
                    ("opacity", ctypes.c_ubyte), ("fVisible", wintypes.BOOL),
                    ("fSourceClientAreaOnly", wintypes.BOOL)]

    HWND = ctypes.c_void_p
    ENUM_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, ctypes.c_void_p)
    user32.EnumWindows.argtypes = [ENUM_PROC, ctypes.c_void_p]
    user32.EnumChildWindows.argtypes = [HWND, ENUM_PROC, ctypes.c_void_p]
    user32.GetClassNameW.argtypes = [HWND, ctypes.c_wchar_p, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [HWND]
    user32.IsIconic.argtypes = [HWND]
    user32.IsWindow.argtypes = [HWND]
    user32.GetWindowRect.argtypes = [HWND, ctypes.POINTER(RECT)]
    user32.ClientToScreen.argtypes = [HWND, ctypes.POINTER(POINT)]
    user32.GetClientRect.argtypes = [HWND, ctypes.POINTER(RECT)]
    user32.GetDpiForWindow.argtypes = [HWND]
    user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wintypes.DWORD)]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_wchar_p,
                                                    ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    dwmapi.DwmRegisterThumbnail.argtypes = [HWND, HWND, ctypes.POINTER(ctypes.c_void_p)]
    dwmapi.DwmUpdateThumbnailProperties.argtypes = [ctypes.c_void_p, ctypes.POINTER(THUMB_PROPS)]
    dwmapi.DwmUnregisterThumbnail.argtypes = [ctypes.c_void_p]

    TNP_DEST, TNP_SOURCE, TNP_OPACITY, TNP_VISIBLE, TNP_CLIENT_ONLY = 0x1, 0x2, 0x4, 0x8, 0x10


def fit(src_w: int, src_h: int, box_w: int, box_h: int) -> tuple[int, int, int, int]:
    """The biggest src_w x src_h shape that fits the box, centred: (x, y, w, h)."""
    if src_w <= 0 or src_h <= 0 or box_w <= 0 or box_h <= 0:
        return 0, 0, 0, 0
    scale = min(box_w / src_w, box_h / src_h)
    w, h = round(src_w * scale), round(src_h * scale)
    return (box_w - w) // 2, (box_h - h) // 2, w, h


def whole_page(w: int, h: int, want_w: int, want_h: int) -> bool:
    """True if Chrome's window holds the whole want_w x want_h page. On a screen too
    small for it, Windows shrinks Chrome's window and cuts the page off, so the pane
    must keep the live picture instead."""
    return abs(w - want_w) <= 2 and abs(h - want_h) <= 2


def _class(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _rect(hwnd) -> tuple[int, int, int, int]:
    r = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _exe(hwnd) -> str:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)       # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(h)


def find_chrome_window() -> Optional[int]:
    """The app's own Chrome window: a Chrome window parked out of sight. None if not there."""
    if not IS_WINDOWS:
        return None
    found = []

    def each(hwnd, _):
        if (_class(hwnd) == "Chrome_WidgetWin_1" and user32.IsWindowVisible(hwnd)
                and not user32.IsIconic(hwnd)):
            left, top, right, bottom = _rect(hwnd)
            if left < OFF_SCREEN and top < OFF_SCREEN and "chrom" in _exe(hwnd).lower():
                found.append(((right - left) * (bottom - top), hwnd))
        return True

    user32.EnumWindows(ENUM_PROC(each), None)
    return max(found)[1] if found else None


_taskbar = None


def off_taskbar(hwnd) -> None:
    """Takes Chrome's button off the taskbar: its window is out of sight, so the button does nothing useful,
    it flashes red while the agent works, and closing it there would close the agent's browser."""
    global _taskbar
    if not IS_WINDOWS or _taskbar is False:
        return
    try:
        if _taskbar is None:
            ole = ctypes.OleDLL("ole32")
            ids = [(ctypes.c_ubyte * 16)() for _ in range(2)]
            for text, into in zip(("{56FDF344-FD6D-11D0-958A-006097C9A090}",       # the taskbar's list of buttons
                                   "{56FDF342-FD6D-11D0-958A-006097C9A090}"), ids):
                ole.CLSIDFromString(ctypes.c_wchar_p(text), into)
            made = ctypes.c_void_p()
            ole.CoCreateInstance(ids[0], None, 1, ids[1], ctypes.byref(made))
            table = ctypes.cast(ctypes.cast(made, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
            ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p)(table[3])(made)    # HrInit
            _taskbar = made, ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, HWND)(table[5])       # DeleteTab
        _taskbar[1](_taskbar[0], hwnd)
    except OSError:                                   # nothing but the button's look depends on it
        _taskbar = False


def page_area(chrome_hwnd, page: tuple[int, int]) -> Optional[tuple[int, int, int, int]]:
    """Where the page_w x page_h web page sits in Chrome's window (left, top, right,
    bottom), measured from the window's inner corner. Chrome draws pages in a child
    window; the page fills its top-left corner. Only what's inside the window counts."""
    best = []

    def each(hwnd, _):
        if _class(hwnd) == "Chrome_RenderWidgetHostHWND" and user32.IsWindowVisible(hwnd):
            l, t, r, b = _rect(hwnd)
            best.append(((r - l) * (b - t), (l, t, r, b)))
        return True

    user32.EnumChildWindows(chrome_hwnd, ENUM_PROC(each), None)
    if not best:
        return None
    l, t, r, b = max(best)[1]
    origin = POINT(0, 0)
    user32.ClientToScreen(chrome_hwnd, ctypes.byref(origin))
    inner = RECT()
    user32.GetClientRect(chrome_hwnd, ctypes.byref(inner))
    # Only the part inside Chrome's window really gets drawn. If Windows made the
    # window smaller than the page (small screen), the shape check then says no.
    left, top = max(l - origin.x, 0), max(t - origin.y, 0)
    return (left, top, min(left + page[0], r - origin.x, inner.right),
            min(top + page[1], b - origin.y, inner.bottom))


class Thumbnail:
    """A live copy of Chrome's page drawn into one of our windows."""

    def __init__(self, dest_hwnd: int, chrome_hwnd: int, page: tuple[int, int]):
        self.dest, self.chrome, self.page = dest_hwnd, chrome_hwnd, page
        self.handle = ctypes.c_void_p()
        self.ok = IS_WINDOWS and dwmapi.DwmRegisterThumbnail(
            dest_hwnd, chrome_hwnd, ctypes.byref(self.handle)) == 0
        self.source = page_area(chrome_hwnd, page) if self.ok else None
        self._last = None

    @property
    def size(self) -> tuple[int, int]:
        """The page's size in screen pixels (so the pane can keep its shape)."""
        if not self.source:
            return 0, 0
        l, t, r, b = self.source
        return r - l, b - t

    def refresh_source(self) -> bool:
        """Chrome may move the page area (e.g. a bar opens). True if it changed."""
        if not self.ok:
            return False
        if not user32.IsWindow(self.chrome):
            self.close()
            return False
        off_taskbar(self.chrome)                      # Windows puts it back now and then
        area = page_area(self.chrome, self.page)
        if area and area != self.source:
            self.source = area
            self._last = None
            return True
        return False

    def show(self, x: int, y: int, w: int, h: int, visible: bool = True) -> None:
        """Draw it at x, y, w, h (screen pixels inside our window's inner area)."""
        if not self.ok or not self.source:
            return
        want = (x, y, w, h, visible, self.source)
        if want == self._last:
            return
        self._last = want
        p = THUMB_PROPS()
        p.dwFlags = TNP_DEST | TNP_SOURCE | TNP_OPACITY | TNP_VISIBLE | TNP_CLIENT_ONLY
        p.rcDestination = RECT(x, y, x + w, y + h)
        p.rcSource = RECT(*self.source)
        p.opacity = 255
        p.fVisible = bool(visible and w > 0 and h > 0)
        p.fSourceClientAreaOnly = True
        dwmapi.DwmUpdateThumbnailProperties(self.handle, ctypes.byref(p))

    def hide(self) -> None:
        if self.ok and self._last and self._last[4]:
            x, y, w, h, _, _ = self._last
            self.show(x, y, w, h, visible=False)

    def close(self) -> None:
        if self.ok:
            dwmapi.DwmUnregisterThumbnail(self.handle)
        self.ok = False
