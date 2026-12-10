"""Cocoa regression for capture from the Dock. Run on a disposable desktop.

ANNOTSHOT_MAC_WINDOW_TEST=1 python -m pytest -m live tests/test_live_macos.py
The test opens a second app and real overlays. It supplies synthetic pixels
and replaces the clipboard during the quick capture case.
"""
import ctypes as c
import os
import subprocess
import sys
import time

import pytest

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(sys.platform != "darwin" or os.environ.get("ANNOTSHOT_MAC_WINDOW_TEST") != "1",
                       reason="opt in on a disposable Mac desktop"),
]


def wait(until):
    from PySide6.QtTest import QTest
    end = time.monotonic() + 12
    while not until() and time.monotonic() < end:
        QTest.qWait(20)
    assert until()


@pytest.mark.parametrize("finish", ["cancel", "picture", "quick minimize", "unsaved", "failed write"])
def test_minimized_editor_stays_out_of_capture(qapp, white, monkeypatch, finish):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtTest import QTest
    from annotshot import app, capture, macos, mainwindow

    assert qapp.platformName() == "cocoa"
    app.make_app()
    w = mainwindow.MainWindow()
    w.set_capture_count(0)
    question = finish in ("unsaved", "failed write")
    if question:
        from annotshot.items import TextBoxItem
        from annotshot.scene import Document
        w._bind(Document(white))
        w.doc.add_items([TextBoxItem()])
        assert w.doc.undo_stack.needs_save()
        if finish == "failed write":
            monkeypatch.setattr(mainwindow.MainWindow, "_ask_failed_write",
                                mainwindow.MainWindow._ask_failed_write.original)
            w._show_keep_failed(w.doc, "test write failure")
    quick = finish == "quick minimize"
    w.settings.setValue("capture/copy", quick)
    w.settings.setValue("capture/minimize", quick)
    # Isolate native ordering from permissions and pixel acquisition.
    monkeypatch.setattr(w, "_may_record_screen", lambda: True)
    if quick:
        qapp.clipboard().setText("Before quick capture")
    monkeypatch.setattr(capture.CaptureSession, "refresh_windows", lambda self: None)
    monkeypatch.setattr(capture, "_grab_screen", lambda *a, **kw: pytest.fail("unexpected grab"))
    p = c.c_void_p

    def native(widget):
        return macos._msg(p, p, p)(int(widget.winId()), macos._sel("window"))

    def flag(win, name):
        return bool(macos._msg(c.c_bool, p, p)(win, macos._sel(name)))

    w.show()
    w.activateWindow()
    wait(w.isActiveWindow)
    root = native(w)
    macos._msg(None, p, p, p)(root, macos._sel("miniaturize:"), None)
    wait(lambda: w.isMinimized() and flag(root, "isMiniaturized"))
    other = subprocess.Popen([sys.executable, "-c", """
from PySide6.QtWidgets import QApplication, QLabel
app = QApplication([])
w = QLabel('Capture sample')
w.show()
w.raise_()
w.activateWindow()
app.exec()
"""])
    try:
        wait(lambda: qapp.applicationState() != Qt.ApplicationActive)
        QTest.qWait(700)
        if question:
            from PySide6.QtCore import QTimer
            from PySide6.QtWidgets import QMessageBox
            seen = []

            def cancel_question():
                box = qapp.activeModalWidget()
                if isinstance(box, QMessageBox):
                    dialog = native(box)
                    expected = "Save your changes" if finish == "unsaved" else "test write failure"
                    seen.append((expected in box.text(),
                                 flag(dialog, "isVisible"), flag(dialog, "isKeyWindow"),
                                 flag(dialog, "isMiniaturized")))
                    box.reject()

            timer = QTimer(w)
            timer.timeout.connect(cancel_question)
            timer.start(900)
            try:
                w.capture_from_anywhere()
            finally:
                timer.stop()
            assert seen == [(True, True, True, False)]
            wait(lambda: not flag(root, "isMiniaturized") and flag(root, "isVisible"))
            assert w.doc.undo_stack.needs_save() and w._capture is None
            return
        w.capture_from_anywhere()
        wait(lambda: w._capture and w._capture.overlays)
        # A native Dock animation can reshow the window after Qt reports it hidden.
        QTest.qWait(1300)
        overlays = w._capture.overlays
        assert not flag(root, "isVisible") or flag(root, "isMiniaturized")
        assert all(flag(native(o), "isVisible") for o in overlays)
        assert any(flag(native(o), "isKeyWindow") for o in overlays)
        if finish == "cancel":
            QTest.keyClick(overlays[0], Qt.Key_Escape)
        else:
            w._capture._finish(capture.CaptureResult(white))
        wait(lambda: w._capture is None and w.isVisible() and w.isMinimized() == quick)
        QTest.qWait(1000)
        assert flag(root, "isMiniaturized") == quick
        if quick:
            image = qapp.clipboard().image()
            assert image.size() == white.size()
            assert image.pixelColor(0, 0) == white.pixelColor(0, 0)
        else:
            assert flag(root, "isVisible")
    finally:
        if w._capture is not None and w._capture.overlays:
            QTest.keyClick(w._capture.overlays[0], Qt.Key_Escape)
        other.terminate()
        other.wait(timeout=8)
        if quick:
            qapp.clipboard().clear()
        w.hotkey.clear()
        w.hide()
        w.deleteLater()
        qapp.sendPostedEvents(None, QEvent.DeferredDelete)
