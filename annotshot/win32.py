"""Win32 helpers through ctypes (no pywin32): the visible top-level windows
in z-order with their visible bounds, the monitors with their physical
rects, and the window under a point.

Every coordinate is in physical pixels. Call these after the Qt application
exists: Qt makes the process per-monitor DPI aware, and without that Windows
would hand back scaled (virtualised) coordinates.
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import NamedTuple

from PySide6.QtCore import QRect
from PySide6.QtGui import QImage

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32")
dwmapi = ctypes.WinDLL("dwmapi")
shell32 = ctypes.WinDLL("shell32")

GWL_EXSTYLE = -20
GWL_STYLE = -16
WS_MAXIMIZEBOX = 0x00010000
# No size, move, order or activation: only the frame is worked out again.
SWP_FRAME_ONLY = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020
WS_EX_TOOLWINDOW = 0x00000080
DWMWA_TRANSITIONS_FORCEDISABLED = 3
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR,
                                     wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                     wintypes.LPARAM)


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
                ("szDevice", wintypes.WCHAR * 32)]


user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = wintypes.LONG
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
user32.SetWindowLongW.restype = wintypes.LONG
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wintypes.UINT]
user32.SetWindowPos.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p,
                                       MONITORENUMPROC, wintypes.LPARAM]
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR,
                                   ctypes.POINTER(MONITORINFOEXW)]
dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD,
                                         ctypes.c_void_p, wintypes.DWORD]
dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD,
                                         ctypes.c_void_p, wintypes.DWORD]
dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
dwmapi.DwmFlush.argtypes = []
dwmapi.DwmFlush.restype = ctypes.c_long
kernel32.GetConsoleWindow.restype = wintypes.HWND
shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long


def set_maximize_box(hwnd: int, wanted: bool) -> bool:
    """Give this window the title bar's maximize box, or take it away.
    Only that one style bit changes. True when it had to change."""
    style = user32.GetWindowLongW(hwnd, GWL_STYLE)
    if not style:
        return False        # the read failed: never write a style built from 0
    new = style | WS_MAXIMIZEBOX if wanted else style & ~WS_MAXIMIZEBOX
    if new == style:
        return False
    user32.SetWindowLongW(hwnd, GWL_STYLE, new)
    user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAME_ONLY)
    return True


def disable_window_transitions(hwnd: int) -> bool:
    """Keep this window out of the desktop's open and close animations."""
    disabled = wintypes.BOOL(True)
    return dwmapi.DwmSetWindowAttribute(
        hwnd, DWMWA_TRANSITIONS_FORCEDISABLED, ctypes.byref(disabled),
        ctypes.sizeof(disabled)) == 0


def flush_compositor() -> bool:
    """Wait for this process's queued desktop updates to be presented."""
    return dwmapi.DwmFlush() == 0


class Window(NamedTuple):
    hwnd: int
    title: str
    rect: QRect      # visible bounds, physical pixels


def _qrect(r: wintypes.RECT) -> QRect:
    return QRect(r.left, r.top, r.right - r.left, r.bottom - r.top)


def _cloaked(hwnd) -> bool:
    value = ctypes.c_int(0)
    hr = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(value),
                                      ctypes.sizeof(value))
    return hr == 0 and value.value != 0


def window_bounds(hwnd) -> QRect:
    """The visible frame (DWM extended frame bounds), else GetWindowRect."""
    r = wintypes.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS,
                                    ctypes.byref(r), ctypes.sizeof(r)) != 0:
        if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return QRect()
    return _qrect(r)


def _window(hwnd) -> Window | None:
    if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return None
    if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
        return None
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0 or _cloaked(hwnd):
        return None
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    rect = window_bounds(hwnd)
    if not buf.value.strip() or rect.isEmpty():
        return None
    return Window(int(hwnd), buf.value, rect)


def list_windows() -> list[Window]:
    """Visible, titled, uncloaked top-level windows, topmost first."""
    found: list[Window] = []

    def visit(hwnd, _):
        try:
            w = _window(hwnd)
            if w is not None:
                found.append(w)
        except OSError:
            pass
        return True

    user32.EnumWindows(WNDENUMPROC(visit), 0)
    return found


def monitors() -> dict[str, QRect]:
    """{device name (e.g. \\\\.\\DISPLAY1): physical monitor rect}."""
    found: dict[str, QRect] = {}

    def visit(hmon, _hdc, _rect, _data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            found[info.szDevice] = _qrect(info.rcMonitor)
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(visit), 0)
    return found


def window_under_point(x: int, y: int, exclude=(),
                       windows: list[Window] | None = None) -> Window | None:
    """The topmost listed window containing the physical point (x, y)."""
    exclude = {int(h) for h in exclude}
    for w in (list_windows() if windows is None else windows):
        if w.hwnd not in exclude and w.rect.contains(x, y):
            return w
    return None


def console_window() -> int:
    """This process's console window handle, or 0."""
    return int(kernel32.GetConsoleWindow() or 0)


def set_app_id(app_id: str) -> None:
    """Group the taskbar button under Annotshot's own icon, not python's."""
    try:
        shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except OSError:
        pass


# --- One window's own pixels ------------------------------------------------
#
# PrintWindow(PW_RENDERFULLCONTENT) draws one window, covered parts included,
# into a memory bitmap of ours. No screen or desktop DC is ever opened and there
# is deliberately no screen-grab fallback: anything doubtful gives None.

PW_RENDERFULLCONTENT = 0x00000002
GA_ROOT = 2
WM_NULL = 0x0000
SMTO_ABORTIFHUNG = 0x0002
WDA_NONE = 0
DIB_RGB_COLORS = 0
BI_RGB = 0
PER_MONITOR_AWARE_V2 = -4

PICTURE_TIMEOUT = 3.0              # seconds window_picture() waits at most
PROBE_TIMEOUT_MS = 500             # the owner must answer a no-op this fast
MAX_PICTURE_SIDE = 16384
MAX_PICTURE_PIXELS = 40_000_000    # above 8K; 160 MB per 32-bit copy
MAX_PICTURE_WORKERS = 4            # includes ones stuck on a hung owner

_DESKTOP_CLASSES = ("progman", "workerw")


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER),
                ("bmiColors", wintypes.DWORD * 1)]


gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

user32.IsWindow.argtypes = [wintypes.HWND]
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetDesktopWindow.argtypes = []
user32.GetDesktopWindow.restype = wintypes.HWND
user32.GetShellWindow.argtypes = []
user32.GetShellWindow.restype = wintypes.HWND
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                            ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.IsHungAppWindow.argtypes = [wintypes.HWND]
user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT,
                                       wintypes.WPARAM, wintypes.LPARAM,
                                       wintypes.UINT, wintypes.UINT,
                                       ctypes.c_void_p]
user32.SendMessageTimeoutW.restype = ctypes.c_void_p
user32.GetWindowDisplayAffinity.argtypes = [wintypes.HWND,
                                            ctypes.POINTER(wintypes.DWORD)]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.ClientToScreen.argtypes = [wintypes.HWND,
                                  ctypes.POINTER(wintypes.POINT)]
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
if hasattr(user32, "SetThreadDpiAwarenessContext"):
    user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFO),
                                   wintypes.UINT,
                                   ctypes.POINTER(ctypes.c_void_p),
                                   wintypes.HANDLE, wintypes.DWORD]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.GdiFlush.argtypes = []

_picture_lock = threading.Lock()
_pictures_in_flight: set[int] = set()


def _edges(r: wintypes.RECT) -> tuple[int, int, int, int]:
    return r.left, r.top, r.right, r.bottom


def _dwm(hwnd, attribute: int, value) -> bool:
    return dwmapi.DwmGetWindowAttribute(hwnd, attribute, ctypes.byref(value),
                                        ctypes.sizeof(value)) == 0


def _picture_state(hwnd: int):
    """(owner, window rect, visible frame, client rect) as screen edges, or
    None when the window must not be pictured. Every unanswered question is a
    refusal."""
    if not user32.IsWindow(hwnd) or user32.GetAncestor(hwnd, GA_ROOT) != hwnd:
        return None
    if hwnd in (user32.GetDesktopWindow(), user32.GetShellWindow()):
        return None
    name = ctypes.create_unicode_buffer(257)
    if not user32.GetClassNameW(hwnd, name, len(name)):
        return None
    if name.value.lower() in _DESKTOP_CLASSES:
        return None
    if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return None
    cloaked = wintypes.DWORD(0)
    if not _dwm(hwnd, DWMWA_CLOAKED, cloaked) or cloaked.value:
        return None
    affinity = wintypes.DWORD(0)
    if (not user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(affinity))
            or affinity.value != WDA_NONE):
        return None
    pid = wintypes.DWORD(0)
    tid = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not tid:
        return None
    outer, frame, client = wintypes.RECT(), wintypes.RECT(), wintypes.RECT()
    origin = wintypes.POINT(0, 0)
    if (not user32.GetWindowRect(hwnd, ctypes.byref(outer))
            or not _dwm(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, frame)
            or not user32.GetClientRect(hwnd, ctypes.byref(client))
            or not user32.ClientToScreen(hwnd, ctypes.byref(origin))):
        return None
    inner = (origin.x, origin.y, origin.x + client.right,
             origin.y + client.bottom)
    return (tid, pid.value), _edges(outer), _edges(frame), inner


def _answers(hwnd: int) -> bool:
    if user32.IsHungAppWindow(hwnd):
        return False
    reply = ctypes.c_size_t(0)
    return bool(user32.SendMessageTimeoutW(
        hwnd, WM_NULL, 0, 0, SMTO_ABORTIFHUNG, PROBE_TIMEOUT_MS,
        ctypes.byref(reply)))


def _copy_pixels(address: int, stride: int, crop, client) -> QImage | None:
    """Copy crop (x, y, width, height) out of a 32-bit top-down bitmap. None
    if it is all one colour, or if the client area inside it is all black (a
    frame whose contents did not render)."""
    x, y, width, height = crop
    image = QImage(width, height, QImage.Format.Format_RGB32)
    if image.isNull():
        return None
    target = image.bits()
    step = image.bytesPerLine()
    opaque = b"\xff" * width
    left, top, right, bottom = client
    left, top = max(left, 0), max(top, 0)
    right, bottom = min(right, width), min(bottom, height)
    has_client = right > left and bottom > top
    black = b"\x00\x00\x00\xff" * max(right - left, 0)
    flat = None
    varied = False
    client_drawn = not has_client
    for n in range(height):
        row = bytearray(ctypes.string_at(address + (y + n) * stride + x * 4,
                                         width * 4))
        row[3::4] = opaque         # GDI leaves alpha undefined
        if flat is None:
            flat = bytes(row[:4]) * width
        varied = varied or row != flat
        if (not client_drawn and top <= n < bottom
                and row[left * 4:right * 4] != black):
            client_drawn = True
        target[n * step:n * step + width * 4] = row
    return image if varied and client_drawn else None


def _read_window(hwnd: int) -> QImage | None:
    """The blocking part of window_picture(); runs on its own thread."""
    if hasattr(user32, "SetThreadDpiAwarenessContext"):
        # Physical pixels, to match DWM's frame bounds. This thread only.
        user32.SetThreadDpiAwarenessContext(PER_MONITOR_AWARE_V2)
    before = _picture_state(hwnd)
    if before is None or not _answers(hwnd):
        return None
    _, outer, frame, inner = before
    width, height = outer[2] - outer[0], outer[3] - outer[1]
    if (not 0 < width <= MAX_PICTURE_SIDE
            or not 0 < height <= MAX_PICTURE_SIDE
            or width * height > MAX_PICTURE_PIXELS):
        return None
    # The bitmap covers GetWindowRect, which includes the invisible resize
    # border; keep only DWM's visible frame.
    left = max(frame[0], outer[0]) - outer[0]
    top = max(frame[1], outer[1]) - outer[1]
    right = min(frame[2], outer[2]) - outer[0]
    bottom = min(frame[3], outer[3]) - outer[1]
    if right <= left or bottom <= top:
        return None
    client = (inner[0] - outer[0] - left, inner[1] - outer[1] - top,
              inner[2] - outer[0] - left, inner[3] - outer[1] - top)

    info = BITMAPINFO()
    header = info.bmiHeader
    header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    header.biWidth, header.biHeight = width, -height      # top-down
    header.biPlanes, header.biBitCount = 1, 32
    header.biCompression = BI_RGB

    dc = gdi32.CreateCompatibleDC(None)    # memory only, not the screen's DC
    if not dc:
        return None
    bitmap = previous = None
    try:
        bits = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(dc, ctypes.byref(info), DIB_RGB_COLORS,
                                        ctypes.byref(bits), None, 0)
        if not bitmap or not bits.value:
            return None
        previous = gdi32.SelectObject(dc, bitmap)
        if not previous:
            return None
        ctypes.memset(bits.value, 0, width * height * 4)
        if not user32.PrintWindow(hwnd, dc, PW_RENDERFULLCONTENT):
            return None
        gdi32.GdiFlush()
        # The window may have been resized, protected, hidden or its handle
        # reused while it was drawing.
        if _picture_state(hwnd) != before:
            return None
        return _copy_pixels(bits.value, width * 4,
                            (left, top, right - left, bottom - top), client)
    finally:
        if previous:
            gdi32.SelectObject(dc, previous)
        if bitmap:
            gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(dc)


def window_picture(number: int) -> QImage | None:
    """The visible frame of top-level window `number`, drawn by that window
    alone, or None. Touches neither focus, disk nor clipboard.

    Returns after about PICTURE_TIMEOUT seconds even if the owner hangs: the
    Win32 work runs on a daemon thread that is abandoned on timeout and frees
    its own GDI objects if the call ever returns. Call it off the Qt main
    thread; for this process's own windows the main thread must be free to
    answer messages."""
    if (not isinstance(number, int) or isinstance(number, bool)
            or not 0 < number < 1 << (8 * ctypes.sizeof(ctypes.c_void_p))):
        return None
    hwnd = int(number)
    with _picture_lock:
        if (hwnd in _pictures_in_flight
                or len(_pictures_in_flight) >= MAX_PICTURE_WORKERS):
            return None
        _pictures_in_flight.add(hwnd)
    result: list[QImage | None] = []
    done = threading.Event()

    def work():
        try:
            result.append(_read_window(hwnd))
        except Exception:      # any failure is just "no picture"
            pass
        finally:
            with _picture_lock:
                _pictures_in_flight.discard(hwnd)
            done.set()

    try:
        threading.Thread(target=work, name="window-picture",
                         daemon=True).start()
    except RuntimeError:
        with _picture_lock:
            _pictures_in_flight.discard(hwnd)
        return None
    if not done.wait(PICTURE_TIMEOUT) or not result:
        return None
    return result[0]
