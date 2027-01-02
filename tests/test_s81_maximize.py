"""s81: the maximize button after a capture. Windows draws the button from one
style bit. The editor sets it, Welcome clears it, and a maximized window stays
maximized through the next capture.

Three tests run offscreen on any system. The last needs a real Windows desktop:
    python -m pytest -q -s -m live tests/test_s81_maximize.py
"""
import ctypes
import os
import sys
import time

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from annotshot.app import make_app
from annotshot.capture import CaptureResult
from annotshot.mainwindow import MainWindow
from annotshot.scene import Document
from test_native_window import load
from test_s26_all_buttons import assert_strip_holds_buttons
from test_s81_blank_tool_row import retire, settle


def shot(width, height):
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor("#dfe8f0"))
    return image


class StyleWorld:
    """One window's style, and every request to draw its frame again."""

    def __init__(self, style):
        self.style, self.frames = style, []

    def GetWindowLongW(self, hwnd, index):
        assert (hwnd, index) == (77, -16)
        return self.style

    def SetWindowLongW(self, hwnd, index, value):
        assert (hwnd, index) == (77, -16)
        self.style = value
        return 0

    def SetWindowPos(self, *request):
        self.frames.append(request)
        return 1


def test_the_maximize_box_is_one_style_bit():
    plain = 0x96CE0000 - (1 << 32)      # a Qt window without the box, as Windows hands it back
    world = StyleWorld(plain)
    win32 = load(world)
    assert win32.set_maximize_box(77, True) and world.style == plain | 0x00010000
    assert not win32.set_maximize_box(77, True)                 # already there
    assert win32.set_maximize_box(77, False) and world.style == plain
    assert not win32.set_maximize_box(77, False)
    # The frame only: no size, move, order or activation.
    assert world.frames == [(77, None, 0, 0, 0, 0, 0x37)] * 2


def test_the_editor_asks_for_the_maximize_box_and_welcome_gives_it_back(qapp, white, monkeypatch):
    asked = []
    monkeypatch.setattr(MainWindow, "_maximize_box",
                        lambda self, wanted: asked.append(wanted))
    make_app()
    window = MainWindow()
    try:
        window.show()
        settle(qapp)
        assert asked and not any(asked)          # Welcome never asks for it
        del asked[:]
        window._bind(Document(white))
        assert window.state_name == "editor" and asked == [True]
        window._bind(Document(white))            # already the editor: nothing more
        assert asked == [True]
        window.doc.undo_stack.mark_exported()
        window._bind(Document())
        assert window.state_name == "welcome" and asked == [True, False]
    finally:
        retire(window, qapp)


def test_a_capture_from_a_maximized_window_leaves_it_maximized(qapp):
    make_app()
    window = MainWindow()
    try:
        window.settings.setValue("capture/copy", False)         # no clipboard here
        window.show()
        settle(qapp)
        window.hide()                                           # as capture() does
        settle(qapp)
        window._capture_done(CaptureResult(shot(476, 400), "Captured"))
        settle(qapp)
        assert window.state_name == "editor" and not window.isMaximized()
        normal = window.size()
        window.showMaximized()
        settle(qapp)
        assert window.isMaximized()
        full = window.size()
        assert full != normal
        window.doc.undo_stack.mark_exported()                   # nothing to ask about
        window.hide()
        settle(qapp)
        window._capture_done(CaptureResult(shot(300, 200), "Captured"))
        settle(qapp)
        assert window.isVisible() and window.isMaximized()
        assert window.size() == full
        assert_strip_holds_buttons(window)
        # What is remembered is the size before maximizing.
        window._save_editor_geometry()
        assert window.settings.value("window/size", type=QSize) == normal
    finally:
        retire(window, qapp)


@pytest.mark.live
@pytest.mark.skipif(sys.platform != "win32"
                    or os.environ.get("QT_QPA_PLATFORM") == "offscreen",
                    reason="live: needs a real Windows desktop (-m live)")
def test_windows_maximize_after_a_capture(qapp, tmp_path):
    """Real windows, the app's own roads, the native bit and a real
    double-click message on the title bar. Shows windows. No screen capture."""
    user32 = ctypes.windll.user32
    user32.GetWindowLongW.argtypes = (ctypes.c_void_p, ctypes.c_int)
    user32.PostMessageW.argtypes = (ctypes.c_void_p, ctypes.c_uint,
                                    ctypes.c_size_t, ctypes.c_ssize_t)
    user32.IsZoomed.argtypes = (ctypes.c_void_p,)

    def spin(seconds=.4):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            qapp.processEvents()
            time.sleep(.005)

    def hwnd(w):
        return int(w.winId())

    def box(w):
        return bool(user32.GetWindowLongW(hwnd(w), -16) & 0x00010000)

    def zoomed(w):
        return bool(user32.IsZoomed(hwnd(w)))

    def double_click(w):
        user32.PostMessageW(hwnd(w), 0x00A3, 2, 0)      # on the title bar
        spin(.6)
        return zoomed(w)

    def capture(w, width, height):
        w.doc.undo_stack.mark_exported()
        w.hide()                                        # as capture() does
        spin(.2)
        w._capture_done(CaptureResult(shot(width, height), "Captured"))
        spin(.6)

    def say(text):
        print("s81 maximize | " + text, flush=True)

    def private(w):
        w.settings.setValue("capture/copy", False)
        w.settings.setValue("hotkey/off", True)
        w.settings.setValue("app/keep_running", False)  # no tray icon

    make_app()
    windows = [MainWindow()]
    window = windows[0]
    try:
        private(window)
        window.show()
        spin()
        screen = window.screen()
        say(f"screen {screen.availableGeometry().getRect()} scale {screen.devicePixelRatio()}")
        first = hwnd(window)
        welcome = (box(window), double_click(window))
        say(f"Welcome: box {welcome[0]}, double-click maximizes {welcome[1]}")
        assert welcome == (False, False)

        capture(window, 476, 400)
        assert window.state_name == "editor" and window.isVisible()
        normal = window.size()
        editor = (hwnd(window) == first, box(window), double_click(window))
        say(f"editor after a capture: same window {editor[0]}, box {editor[1]}, "
            f"double-click maximizes {editor[2]}")
        assert editor == (True, True, True)             # today: (True, False, False)
        assert window.isMaximized()
        full = window.size()
        assert_strip_holds_buttons(window)
        say(f"maximized {full.width()}x{full.height()}: the tool rows hold their buttons, "
            f"zoom {window.view.zoom:.2f}")

        capture(window, 300, 200)
        second = (window.isVisible(), zoomed(window) and window.isMaximized(),
                  window.size() == full, box(window))
        say(f"second capture: visible {second[0]}, still maximized {second[1]}, "
            f"size kept {second[2]}, box {second[3]}")
        assert all(second)
        assert_strip_holds_buttons(window)
        window._save_editor_geometry()
        kept = window.settings.value("window/size", type=QSize)
        say(f"remembered {kept.width()}x{kept.height()}, "
            f"before maximizing {normal.width()}x{normal.height()}")
        assert max(abs(kept.width() - normal.width()),
                   abs(kept.height() - normal.height())) <= 2

        window.doc.undo_stack.mark_exported()
        window.clear_picture()                          # Close picture, while maximized
        spin()
        again = (window.state_name, box(window), zoomed(window),
                 window.size().toTuple(), double_click(window))
        say(f"Welcome again: box {again[1]}, maximized {again[2]}, "
            f"{again[3][0]}x{again[3][1]}, double-click maximizes {again[4]}")
        assert again == ("welcome", False, False, (640, 430), False)

        capture(window, 476, 400)
        before = window.geometry()
        third = (box(window), zoomed(window), double_click(window))
        window.showNormal()
        spin()
        drift = max(abs(a - b) for a, b in zip(before.getRect(), window.geometry().getRect()))
        say(f"editor again: box {third[0]}, opens maximized {third[1]}, "
            f"double-click maximizes {third[2]}, back within {drift} px, "
            f"same window {hwnd(window) == first}")
        assert third == (True, False, True) and drift <= 2 and hwnd(window) == first
        retire(window, qapp)
        windows.remove(window)

        path = tmp_path / "opened.annotshot"
        Document(shot(476, 400)).save(path)
        other = MainWindow()
        windows.append(other)
        private(other)
        assert other.open_path(str(path))               # before it is ever shown, as main() does
        other.show()
        spin()
        opened = box(other)
        other.doc.undo_stack.mark_exported()
        other.clear_picture()
        spin()
        closed = (other.state_name, box(other), double_click(other))
        say(f"file at start: editor box {opened}, then Welcome box {closed[1]}, "
            f"double-click maximizes {closed[2]}")
        assert opened and closed == ("welcome", False, False)
    finally:
        for w in windows:
            retire(w, qapp)
