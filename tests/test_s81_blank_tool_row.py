"""s81: the tool rows hold their buttons when the editor opens in a hidden window."""
from PySide6.QtCore import QCoreApplication, QEvent, QRect, QSize
from PySide6.QtGui import QColor, QImage

from annotshot import app as app_module
from annotshot.app import make_app
from annotshot.capture import CaptureResult
from annotshot.mainwindow import MainWindow
from annotshot.scene import Document
from test_s26_all_buttons import assert_strip_holds_buttons


def settle(qapp):
    for _ in range(8):
        qapp.processEvents()


def retire(window, qapp):
    window.doc.undo_stack.mark_exported()
    window.hide()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()


def test_a_file_opened_at_start_shows_its_tool_buttons(qapp, white, tmp_path, monkeypatch):
    """main() opens the file before the window is ever shown."""
    path = tmp_path / "opened.annotshot"
    Document(white).save(path)
    windows = []

    def window_for_main(*args, **kwargs):
        windows.append(MainWindow(*args, **kwargs))
        return windows[-1]

    monkeypatch.setattr(app_module, "MainWindow", window_for_main)
    monkeypatch.setattr(app_module.filetype, "register", lambda: None)
    monkeypatch.setattr(app_module.filetype, "user_choice", lambda: None)
    monkeypatch.setattr(qapp, "exec", lambda: 0)
    try:
        assert app_module.main(["annotshot", str(path)]) == 0
        window = windows[0]
        settle(qapp)
        assert window.isVisible() and window.state_name == "editor"
        assert_strip_holds_buttons(window)
    finally:
        qapp.removeEventFilter(qapp._annotshot_file_filter)
        for window in windows:
            retire(window, qapp)


def test_a_capture_that_keeps_the_width_shows_its_tool_buttons(qapp, monkeypatch):
    """Welcome, hidden for the capture, bound, shown, fitted: no width change."""
    monkeypatch.setattr(MainWindow, "_screen_area", lambda self: QRect(0, 0, 1220, 800))
    make_app()
    window = MainWindow()
    try:
        window.settings.setValue("window/size", QSize(640, 570))   # under the 900 floor
        window.settings.setValue("capture/copy", False)            # no clipboard here
        window.show()
        settle(qapp)
        assert window.state_name == "welcome"
        window.hide()                                              # as capture() does
        settle(qapp)
        shot = QImage(476, 726, QImage.Format_RGB32)               # a 714 px picture at 150 %
        shot.fill(QColor("#dfe8f0"))
        window._capture_done(CaptureResult(shot, "Captured"))
        settle(qapp)
        assert window.isVisible() and window.state_name == "editor"
        # The editor opens at the floor and the picture needs less, so the
        # fit leaves the width alone: the road that showed the blank row.
        assert window.width() == window.minimumWidth() == 900
        assert_strip_holds_buttons(window)
    finally:
        retire(window, qapp)
