"""window_picture() from annotshot/win32.py.

FakeWindowTests runs on any OS with PySide6: win32.py is loaded against fake
DLLs, so nothing on the machine is looked at.

LiveWindowTests is opt-in (Windows, ANNOTSHOT_NATIVE_WINDOW_TEST=1). It shows
its own small synthetic windows without activating them and pictures only those.
"""
from __future__ import annotations

import ctypes
import importlib.util
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HWND, DESKTOP, SHELL = 100, 1, 2


class FakeFunction:
    """Stands in for a ctypes function: accepts argtypes/restype."""

    def __init__(self, world, name):
        self.world, self.name = world, name

    def __call__(self, *args):
        return getattr(self.world, self.name)(*args)


class FakeDll:
    def __init__(self, world):
        self._world = world

    def __getattr__(self, name):
        function = FakeFunction(self._world, name)
        setattr(self, name, function)
        return function


class FakeWorld:
    """One 40x30 window with a 3px invisible border left, right and below,
    a 5px title bar, and the GDI objects made to picture it. A screen DC or
    BitBlt is not provided, so using one fails the picture."""

    def __init__(self):
        self.outer = (10, 20, 50, 50)
        self.frame = (13, 20, 47, 47)
        self.client_origin = (13, 25)
        self.client_size = (34, 22)
        self.exists = self.visible = self.answering = True
        self.iconic = self.hung = False
        self.root = HWND
        self.class_name = "Synthetic"
        self.cloaked = 0
        self.dwm_result = 0
        self.affinity = 0
        self.affinity_ok = True
        self.paint = "normal"
        self.print_ok = True
        self.during_print = lambda: None
        self.fail = None
        self.print_flags = []
        self.dcs, self.bitmaps, self.selected = set(), {}, {}
        self.made = 0

    # user32
    def IsWindow(self, hwnd):
        return self.exists

    def GetAncestor(self, hwnd, flag):
        return self.root

    def GetDesktopWindow(self):
        return DESKTOP

    def GetShellWindow(self):
        return SHELL

    def GetClassNameW(self, hwnd, buffer, size):
        buffer.value = self.class_name
        return len(self.class_name)

    def IsWindowVisible(self, hwnd):
        return self.visible

    def IsIconic(self, hwnd):
        return self.iconic

    def GetWindowDisplayAffinity(self, hwnd, out):
        out._obj.value = self.affinity
        return self.affinity_ok

    def GetWindowThreadProcessId(self, hwnd, pid):
        pid._obj.value = 4321
        return 1234

    def GetWindowRect(self, hwnd, out):
        r = out._obj
        r.left, r.top, r.right, r.bottom = self.outer
        return 1

    def GetClientRect(self, hwnd, out):
        r = out._obj
        r.left, r.top = 0, 0
        r.right, r.bottom = self.client_size
        return 1

    def ClientToScreen(self, hwnd, out):
        out._obj.x, out._obj.y = self.client_origin
        return 1

    def IsHungAppWindow(self, hwnd):
        return self.hung

    def SendMessageTimeoutW(self, *args):
        return int(self.answering)

    def SetThreadDpiAwarenessContext(self, context):
        return 1

    def PrintWindow(self, hwnd, dc, flags):
        self.print_flags.append(flags)
        self.during_print()
        width, height, buffer = self.bitmaps[self.selected[dc]]
        for y in range(height):
            for x in range(width):
                in_client = 3 <= x < 37 and 5 <= y < 27
                if self.paint == "black" or (self.paint == "black_client"
                                             and in_client):
                    bgr = b"\0\0\0"
                elif self.paint == "solid":
                    bgr = b"\xff\xff\xff"
                else:
                    bgr = bytes((x, y, 7))
                at = (y * width + x) * 4
                buffer[at:at + 4] = bgr + b"\0"     # alpha 0, as GDI does
        return self.print_ok

    # dwmapi
    def DwmGetWindowAttribute(self, hwnd, attribute, out, size):
        if attribute == 14:
            out._obj.value = self.cloaked
        else:
            r = out._obj
            r.left, r.top, r.right, r.bottom = self.frame
        return self.dwm_result

    # gdi32
    def _new(self):
        self.made += 1
        return 1000 + self.made

    def CreateCompatibleDC(self, source):
        assert source is None
        if self.fail == "dc":
            return None
        dc = self._new()
        self.dcs.add(dc)
        self.selected[dc] = 1
        return dc

    def CreateDIBSection(self, dc, info, usage, bits, section, offset):
        if self.fail == "bitmap":
            return None
        header = info._obj.bmiHeader
        width, height = header.biWidth, -header.biHeight
        buffer = ctypes.create_string_buffer(width * height * 4)
        bits._obj.value = ctypes.addressof(buffer)
        bitmap = self._new()
        self.bitmaps[bitmap] = (width, height, buffer)
        return bitmap

    def SelectObject(self, dc, obj):
        if self.fail == "select":
            return None
        previous, self.selected[dc] = self.selected[dc], obj
        return previous

    def DeleteObject(self, obj):
        assert obj not in self.selected.values(), "deleted while selected"
        del self.bitmaps[obj]
        return 1

    def DeleteDC(self, dc):
        self.dcs.remove(dc)
        del self.selected[dc]
        return 1

    def GdiFlush(self):
        return 1


def load(world):
    spec = importlib.util.spec_from_file_location(
        "_win32_under_test", ROOT / "annotshot" / "win32.py")
    module = importlib.util.module_from_spec(spec)
    with mock.patch.object(ctypes, "WinDLL", lambda *a, **k: FakeDll(world),
                           create=True), \
            mock.patch.object(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE,
                              create=True):
        spec.loader.exec_module(module)
    return module


def join_workers():
    for thread in threading.enumerate():
        if thread.name == "window-picture":
            thread.join(5)


class FakeWindowTests(unittest.TestCase):
    def setUp(self):
        self.world = FakeWorld()
        self.win32 = load(self.world)

    def assertReleased(self):
        join_workers()
        self.assertEqual((self.world.dcs, self.world.bitmaps), (set(), {}))
        self.assertEqual(self.win32._pictures_in_flight, set())

    def test_prompt_transitions_use_the_requested_handle_and_check_hresult(self):
        def set_attribute(hwnd, attribute, value, size):
            self.assertEqual((hwnd, attribute), (HWND, 3))
            self.assertEqual(value._obj.value, 1)
            self.assertEqual(size, ctypes.sizeof(ctypes.wintypes.BOOL))
            return self.world.dwm_result

        self.world.DwmSetWindowAttribute = set_attribute
        self.world.DwmFlush = lambda: self.world.dwm_result
        for result in (0, -1):
            self.world.dwm_result = result
            self.assertEqual(self.win32.disable_window_transitions(HWND), result == 0)
            self.assertEqual(self.win32.flush_compositor(), result == 0)

    def test_picture_is_cropped_to_the_visible_frame_and_opaque(self):
        image = self.win32.window_picture(HWND)
        self.assertIsNotNone(image)
        self.assertEqual((image.width(), image.height()), (34, 27))
        self.assertEqual(image.pixel(0, 0), 0xFF070003)
        self.assertEqual(image.pixel(33, 26), 0xFF071A24)
        self.assertEqual(self.world.print_flags, [2])
        self.assertReleased()

    def test_refusals(self):
        cases = {
            "gone": {"exists": False},
            "child": {"root": 99},
            "desktop": {"root": DESKTOP},
            "progman": {"class_name": "Progman"},
            "wallpaper host": {"class_name": "WorkerW"},
            "hidden": {"visible": False},
            "minimized": {"iconic": True},
            "cloaked": {"cloaked": 2},
            "dwm failed": {"dwm_result": -1},
            "monitor affinity": {"affinity": 1},
            "excluded from capture": {"affinity": 0x11},
            "affinity unknown": {"affinity_ok": False},
            "hung": {"hung": True},
            "silent": {"answering": False},
            "print failed": {"print_ok": False},
            "black": {"paint": "black"},
            "one colour": {"paint": "solid"},
            "frame without contents": {"paint": "black_client"},
            "too wide": {"outer": (0, 0, 20000, 30)},
            "too many pixels": {"outer": (0, 0, 16000, 16000)},
            "empty": {"outer": (10, 20, 10, 50)},
            "frame outside window": {"frame": (60, 60, 70, 70)},
        }
        for name, changes in cases.items():
            with self.subTest(name):
                self.world = FakeWorld()
                self.world.__dict__.update(changes)
                self.win32 = load(self.world)
                number = DESKTOP if name == "desktop" else HWND
                self.assertIsNone(self.win32.window_picture(number))
                self.assertReleased()

    def test_bad_numbers(self):
        for number in (0, -1, True, None, "100", 100.0, 1 << 64):
            with self.subTest(number=number):
                self.assertIsNone(self.win32.window_picture(number))
        self.assertEqual(self.world.made, 0)

    def test_gdi_failures_release_everything(self):
        for step in ("dc", "bitmap", "select"):
            with self.subTest(step):
                self.world.fail = step
                self.assertIsNone(self.win32.window_picture(HWND))
                self.assertReleased()

    def test_exception_while_printing_releases_everything(self):
        def boom():
            raise OSError("synthetic")

        self.world.during_print = boom
        self.assertIsNone(self.win32.window_picture(HWND))
        self.assertEqual(self.world.print_flags, [2])
        self.assertReleased()

    def test_change_while_printing_is_refused(self):
        for name, value in (("affinity", 1), ("iconic", True),
                            ("outer", (10, 20, 51, 50))):
            with self.subTest(name):
                self.world = FakeWorld()
                self.win32 = load(self.world)
                self.world.during_print = (
                    lambda n=name, v=value: setattr(self.world, n, v))
                self.assertIsNone(self.win32.window_picture(HWND))
                self.assertReleased()

    def test_hung_print_times_out_and_cleans_up_later(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.world.during_print = lambda: release.wait(10)
        self.win32.PICTURE_TIMEOUT = 0.2
        started = time.monotonic()
        self.assertIsNone(self.win32.window_picture(HWND))
        self.assertLess(time.monotonic() - started, 2)
        # The stuck window is not given a second thread.
        self.assertIsNone(self.win32.window_picture(HWND))
        self.assertEqual(len(self.world.print_flags), 1)
        release.set()
        self.assertReleased()

    def test_stuck_workers_are_capped(self):
        self.win32._pictures_in_flight.update(
            range(500, 500 + self.win32.MAX_PICTURE_WORKERS))
        self.assertIsNone(self.win32.window_picture(HWND))
        self.assertEqual(self.world.made, 0)


HUNG_CHILD = """
import time
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget
app = QApplication([])
w = QWidget()
w.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus)
w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
w.resize(200, 120)
w.show()
for _ in range(20):
    app.processEvents()
    time.sleep(0.02)
print(int(w.winId()), flush=True)
time.sleep(60)
"""


@unittest.skipUnless(
    sys.platform == "win32"
    and os.environ.get("ANNOTSHOT_NATIVE_WINDOW_TEST") == "1",
    "opt-in: Windows with ANNOTSHOT_NATIVE_WINDOW_TEST=1")
class LiveWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        if cls.app.platformName() != "windows":
            raise unittest.SkipTest("needs the windows Qt platform")
        sys.path.insert(0, str(ROOT))
        from annotshot import win32
        cls.win32 = win32

    def window(self, colors, geometry, extra=None):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QPainter
        from PySide6.QtWidgets import QWidget

        class Halves(QWidget):
            def paintEvent(self, _event):
                p = QPainter(self)
                half = self.width() // 2
                p.fillRect(0, 0, half, self.height(), QColor(colors[0]))
                p.fillRect(half, 0, self.width() - half, self.height(),
                           QColor(colors[1]))

        w = Halves()
        w.setWindowTitle("annotshot synthetic test")
        w.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus)
        if extra is not None:
            w.setWindowFlag(extra)
        w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        w.setGeometry(*geometry)
        w.show()
        self.addCleanup(w.close)
        self.pump(0.5)
        return w

    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def picture(self, number):
        """window_picture() off the main thread while this one pumps."""
        result = []
        thread = threading.Thread(
            target=lambda: result.append(self.win32.window_picture(number)),
            daemon=True)
        thread.start()
        end = time.monotonic() + 10
        while thread.is_alive() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertFalse(thread.is_alive(), "window_picture did not return")
        return result[0]

    def test_disable_transitions_and_flush_on_a_real_window(self):
        target = self.window(("#ff0000", "#00ff00"), (200, 200, 300, 200))
        self.assertTrue(self.win32.disable_window_transitions(int(target.winId())))
        target.hide()
        self.assertTrue(self.win32.flush_compositor())

    def test_covered_window_gives_only_its_own_pixels(self):
        from PySide6.QtCore import Qt
        target = self.window(("#ff0000", "#00ff00"), (200, 200, 300, 200))
        self.window(("#0000ff", "#0000ff"), (150, 130, 400, 320),
                    Qt.WindowType.WindowStaysOnTopHint)
        foreground = ctypes.windll.user32.GetForegroundWindow
        before = foreground()
        number = int(target.winId())
        image = self.picture(number)
        self.assertEqual(foreground(), before)
        self.assertIsNotNone(image)
        self.assertEqual(image.size(),
                         self.win32.window_bounds(number).size())
        seen = {image.pixel(x, y) & 0xFFFFFF
                for x in range(0, image.width(), 3)
                for y in range(0, image.height(), 3)}
        self.assertIn(0xFF0000, seen)
        self.assertIn(0x00FF00, seen)
        self.assertNotIn(0x0000FF, seen)

    def test_hidden_minimized_and_protected_are_refused(self):
        target = self.window(("#ff0000", "#00ff00"), (200, 200, 300, 200))
        number = int(target.winId())
        user32 = ctypes.windll.user32
        handle = ctypes.c_void_p(number)
        self.assertTrue(user32.SetWindowDisplayAffinity(handle, 1))
        self.assertIsNone(self.picture(number))
        self.assertTrue(user32.SetWindowDisplayAffinity(handle, 0))
        user32.ShowWindow(handle, 7)          # SW_SHOWMINNOACTIVE
        self.pump(0.5)
        self.assertIsNone(self.picture(number))
        target.hide()
        self.pump(0.3)
        self.assertIsNone(self.picture(number))

    def test_hung_owner_returns_in_bounded_time(self):
        child = subprocess.Popen([sys.executable, "-c", HUNG_CHILD],
                                 stdout=subprocess.PIPE, text=True)
        watchdog = threading.Timer(30, child.kill)
        watchdog.start()
        try:
            number = int(child.stdout.readline())
            time.sleep(0.5)
            started = time.monotonic()
            self.assertIsNone(self.win32.window_picture(number))
            self.assertLess(time.monotonic() - started,
                            self.win32.PICTURE_TIMEOUT + 1)
        finally:
            watchdog.cancel()
            child.kill()
            child.communicate(timeout=10)


if __name__ == "__main__":
    unittest.main()
