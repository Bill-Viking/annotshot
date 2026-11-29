"""s61: startup pixels, a way back to Recent, and clipboard ownership.

All windows and clipboard operations use the suite's offscreen platform.
"""
import time
import subprocess
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QPointF, QRect, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QMessageBox

from annotshot import theme
from annotshot.app import make_app
from annotshot.items import RectItem
from annotshot.mainwindow import MainWindow
from annotshot.scene import Document
from annotshot.tools import Tool


def settle(qapp, ms=0):
    deadline = time.monotonic() + ms / 1000
    while True:
        qapp.processEvents()
        if time.monotonic() >= deadline:
            return
        time.sleep(.005)


@pytest.fixture
def window(qapp, white, monkeypatch):
    make_app()
    monkeypatch.setattr(MainWindow, "_screen_area", lambda s: QRect(0, 0, 1920, 1080))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    w = MainWindow()
    w.set_capture_count(0)
    w._bind(Document(white))
    w.show()
    settle(qapp)
    QApplication.clipboard().setText("s61 initial clipboard")
    yield w
    w._autosave_timer.stop()
    w.hide()
    w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    settle(qapp)
    QApplication.clipboard().clear()


def mark(w):
    item = RectItem()
    item.set_geom((30, 30, 180, 90))
    w.doc.add_items([item])
    return item


def image():
    return QApplication.clipboard().image().convertToFormat(QImage.Format_RGBA8888)


def rendered(w):
    return w.doc.render_image().convertToFormat(QImage.Format_RGBA8888)


def assert_s63_typing_survives_timer(w, qapp, tool):
    assert qapp.platformName() == "offscreen"
    w.copy_image()
    before = image()
    QTest.mouseClick(w.tools_bar.widgetForAction(w.tool_actions[tool]), Qt.LeftButton)
    point = w.view.mapFromScene(QPointF(80, 80))
    QTest.mouseClick(w.view.viewport(), Qt.LeftButton, pos=point)
    item = w.doc.editing_item
    assert item is not None and item.editor.hasFocus()
    settle(qapp, 400)
    assert w.doc.is_editing(), "the timed copy must leave the caret open"
    assert item.editor.hasFocus()
    assert image() == before, "typing must not refresh the clipboard"
    QTest.keyClicks(w.view.viewport(), "Words stay")
    assert item.editor.toPlainText() == "Words stay"
    w.doc.end_text_edit()
    settle(qapp, 400)
    assert image() != before
    assert image() == rendered(w)


def test_s63_a_text_keeps_typing_after_timer(window, qapp):
    assert_s63_typing_survives_timer(window, qapp, Tool.TEXT)


def test_s63_b_callout_keeps_typing_after_timer(window, qapp):
    assert_s63_typing_survives_timer(window, qapp, Tool.CALLOUT)


@pytest.mark.parametrize("finish", ("cancel", "release"))
def test_s63_c_pending_copy_never_catches_second_rect(window, qapp, finish):
    w = window
    assert qapp.platformName() == "offscreen"
    w.copy_image()
    before = image()
    viewport = w.view.viewport()
    QTest.mouseClick(w.tools_bar.widgetForAction(w.tool_actions[Tool.RECT]), Qt.LeftButton)
    first = w.view.mapFromScene(QPointF(30, 30))
    first_end = w.view.mapFromScene(QPointF(180, 120))
    QTest.mousePress(viewport, Qt.LeftButton, pos=first)
    QTest.mouseMove(viewport, first_end)
    QTest.mouseRelease(viewport, Qt.LeftButton, pos=first_end)
    first_finished = time.monotonic()
    assert len(w.doc.annotation_items()) == 1
    expected = rendered(w)
    assert expected != before, "the first Rect must change the rendered pixels"
    assert w._auto_copy_timer.isActive()
    QTest.mouseClick(w.tools_bar.widgetForAction(w.tool_actions[Tool.RECT]), Qt.LeftButton)
    second = w.view.mapFromScene(QPointF(320, 190))
    second_end = w.view.mapFromScene(QPointF(520, 290))
    QTest.mousePress(viewport, Qt.LeftButton, pos=second)
    assert time.monotonic() - first_finished < .250, "second press must be within 250 ms"
    QTest.mouseMove(viewport, second_end)
    assert w._auto_copy_timer.remainingTime() > 0, "second press must precede the tick"
    assert w.view._press is not None and w.view._preview is not None
    try:
        settle(qapp, 400)
        assert image() == before, "clipboard pixels must stay unchanged throughout the drag"
    finally:
        if finish == "cancel":
            QTest.mouseClick(viewport, Qt.RightButton, pos=second_end)
        QTest.mouseRelease(viewport, Qt.LeftButton, pos=second_end)
    assert w.view._preview is None
    items = w.doc.annotation_items()
    assert len(items) == (1 if finish == "cancel" else 2)
    assert all(isinstance(item, RectItem) for item in items)
    settle(qapp, 400)
    assert image() == rendered(w)
    if finish == "cancel":
        assert image() == expected
    else:
        assert image() != expected, "both finished Rects must reach the clipboard"


def test_s63_d_inactive_ends_typing_and_copies_words(window, qapp):
    w = window
    assert qapp.platformName() == "offscreen"
    w.copy_image()
    before = image()
    QTest.mouseClick(w.tools_bar.widgetForAction(w.tool_actions[Tool.TEXT]), Qt.LeftButton)
    point = w.view.mapFromScene(QPointF(80, 80))
    QTest.mouseClick(w.view.viewport(), Qt.LeftButton, pos=point)
    item = w.doc.editing_item
    assert item is not None
    QTest.keyClicks(w.view.viewport(), "Words on leaving")
    assert item.editor.toPlainText() == "Words on leaving" and w.doc.is_editing()
    w._copy_on_inactive(Qt.ApplicationInactive)
    assert not w.doc.is_editing()
    assert item.props["text"] == "Words on leaving"
    assert w.doc.undo_stack.count() == 2, "placement plus one undo step for typing"
    assert image() != before
    assert image() == rendered(w)


def recent_button(w):
    actions = [a for a in w.main_bar.actions() if a.text() == "Recent"]
    assert len(actions) == 1, "Main bar needs one visible Recent action"
    return w.main_bar.widgetForAction(actions[0])


def test_recent_close_reopen_and_window_visibility(window, qapp):
    w = window
    w.addDockWidget(Qt.LeftDockWidgetArea, w.recent)
    settle(qapp)
    close = w.recent.findChild(QAbstractButton, "qt_dockwidget_closebutton")
    assert close is not None and close.isVisible()
    QTest.mouseClick(close, Qt.LeftButton)
    settle(qapp)
    b = recent_button(w)
    assert b.isVisible() and b.isCheckable() and not b.isChecked()
    assert b.text() == "Recent" and b.toolTip() == "Show or hide Recent captures"
    assert not b.icon().isNull()
    actions = w.main_bar.actions()
    i = actions.index(b.defaultAction())
    assert actions[i - 1].isSeparator() and actions[i + 1] is w.a_clear
    QTest.mouseClick(b, Qt.LeftButton)
    settle(qapp)
    assert w.recent.isVisible() and b.isChecked()
    assert not w.recent.isFloating()
    assert w.dockWidgetArea(w.recent) == Qt.LeftDockWidgetArea
    w.hide()
    settle(qapp)
    assert b.isChecked()
    w.show()
    settle(qapp)
    assert b.isChecked()
    w.showMinimized()
    settle(qapp)
    assert b.isChecked()
    w.showNormal()
    QTest.mouseClick(b, Qt.LeftButton)
    assert w.recent.isHidden() and not b.isChecked()
    w.a_recent.trigger()  # the existing right-click entry
    settle(qapp)
    assert b.isChecked() and w.recent.isVisible()
    w.recent.setFloating(True)
    settle(qapp)
    w.hide()
    settle(qapp)
    assert b.isChecked()
    w.show()
    settle(qapp)
    assert b.isChecked()
    w.recent.close()  # a floating pane's x means redock, as before
    settle(qapp)
    assert b.isChecked() and not w.recent.isFloating()


def test_recent_welcome_keeps_editor_placement(window, qapp):
    w = window
    b = recent_button(w)
    w.recent.close()
    w.show_welcome()
    assert not w.main_bar.isVisible() and not b.isVisible()
    w.show_editor()
    settle(qapp)
    assert not b.isChecked() and w.recent.isHidden()
    QTest.mouseClick(b, Qt.LeftButton)
    w.show_welcome()
    w.show_editor()
    settle(qapp)
    assert b.isChecked() and w.recent.isVisible()


@pytest.mark.parametrize("name", theme.NAMES)
@pytest.mark.parametrize("face", ("copy", "close"))
def test_startup_outline_pixels(window, qapp, name, face):
    # Apply BEFORE construction, exactly like startup. A retheme after
    # construction hides the old bug by polishing the already-named buttons.
    theme.apply(qapp, name)
    w = MainWindow()
    try:
        w._bind(Document(window.doc.base))
        w.show()
        settle(qapp)
        bar = w.main_bar.grab().toImage()
        scale = bar.devicePixelRatio()
        for action, ink, width in ((w.a_copy, "copy-icon", 2),) if face == "copy" else ((w.a_clear, "icon", 1),):
            b = w.main_bar.widgetForAction(action)
            r = QRect(b.mapTo(w.main_bar, b.rect().topLeft()), b.size())
            # Stay clear of the rounded corners; check every straight edge.
            for edge in ("left", "right", "top", "bottom"):
                for depth in range(width):
                    points = ({"left": [(r.left() + depth, y) for y in range(r.top()+6, r.bottom()-5)],
                               "right": [(r.right() - depth, y) for y in range(r.top()+6, r.bottom()-5)],
                               "top": [(x, r.top() + depth) for x in range(r.left()+6, r.right()-5)],
                               "bottom": [(x, r.bottom() - depth) for x in range(r.left()+6, r.right()-5)]}[edge])
                    assert all(bar.pixelColor(int((x+.5)*scale), int((y+.5)*scale)) == theme.color(ink)
                               for x, y in points), (name, action.text(), edge, depth)
            inside = ((r.left()+width, r.center().y()), (r.right()-width, r.center().y()),
                      (r.center().x(), r.top()+width), (r.center().x(), r.bottom()-width))
            assert all(bar.pixelColor(int((x+.5)*scale), int((y+.5)*scale)) == theme.color("bar-main")
                       for x, y in inside), (name, action.text(), "border thickness")
    finally:
        w.hide()
        w.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_capture_edit_debounce_and_no_recopy(window, qapp, white):
    w = window
    w._capture_done(SimpleNamespace(image=white, title="test"))
    assert image() == rendered(w)
    writes = []
    clipboard = QApplication.clipboard()
    changed = lambda: writes.append(True)
    clipboard.dataChanged.connect(changed)
    try:
        mark(w)
        settle(qapp, 120)
        assert writes == []
        w.doc.set_props(w.doc.annotation_items(), {"border_width": 8})
        settle(qapp, 160)
        assert writes == []
        settle(qapp, 180)
        assert image() == rendered(w), "last edit must reach the clipboard"
        assert len(writes) == 1
        settle(qapp, 350)
        assert len(writes) == 1
        assert w.statusBar().currentMessage().startswith("Copied with your marks — ")
    finally:
        clipboard.dataChanged.disconnect(changed)


@pytest.mark.parametrize("other", ("text", "image", "stripped", "wrong-token", "changed-pixels"))
def test_foreign_clipboard_survives(window, qapp, white, monkeypatch, other):
    w = window
    w.copy_image()
    cb = QApplication.clipboard()
    if other == "text":
        cb.setText("copied in another program")
    elif other in ("image", "stripped"):
        foreign = QImage(white)
        if other == "image":
            foreign.fill(Qt.blue)
        cb.setImage(foreign)  # even identical pixels without a marker aren't ours
    elif other == "wrong-token":
        CLIPBOARD_PICTURE_FORMAT = "application/x-annotshot-picture-token"
        mime = QMimeData()
        mime.setImageData(white)
        mime.setData(CLIPBOARD_PICTURE_FORMAT, b"another picture")
        cb.setMimeData(mime)
    else:
        marker = bytes(cb.mimeData().data("application/x-annotshot-picture-token"))
        foreign = QImage(white)
        foreign.fill(Qt.blue)
        mime = QMimeData()
        mime.setImageData(foreign)
        mime.setData("application/x-annotshot-picture-token", marker)
        cb.setMimeData(mime)
    before_text, before_image = cb.text(), image()
    mark(w)
    settle(qapp, 350)
    assert cb.text() == before_text and image() == before_image
    # Explicit Copy re-enrols this picture; the next edit must follow it.
    w.copy_image()
    w.doc.set_props(w.doc.annotation_items(), {"border_width": 8})
    settle(qapp, 350)
    assert image() == rendered(w), "explicit Copy must re-enrol this picture"
    # A clipboard takeover or setting change DURING the debounce also wins.
    w.doc.set_props(w.doc.annotation_items(), {"border_width": 9})
    cb.setText("copied while the timer was pending")
    w.hide()
    assert cb.text() == "copied while the timer was pending"
    w.copy_image()
    w.doc.set_props(w.doc.annotation_items(), {"border_width": 10})
    render = w.doc.render_image

    def copied_during_render():
        picture = render()
        cb.setText("copied while rendering")
        return picture

    monkeypatch.setattr(w.doc, "render_image", copied_during_render)
    settle(qapp, 350)
    assert cb.text() == "copied while rendering"


def test_copy_setting_off_preserves_clipboard(window, qapp):
    w = window
    w.copy_image()
    before = image()
    w.settings.setValue("capture/copy", False)
    item = mark(w)
    settle(qapp, 350)
    assert image() == before
    w.settings.setValue("capture/copy", True)
    w.doc.set_props([item], {"border_width": 8})
    settle(qapp, 350)
    assert image() == rendered(w), "enabled setting must follow our copied picture"
    w.doc.set_props([item], {"border_width": 9})
    before = image()
    w.settings.setValue("capture/copy", False)
    w.hide()
    assert image() == before


def test_other_picture_does_not_claim_copy(window, qapp, white):
    w = window
    w.copy_image()
    a = image()
    w._bind(Document(white))
    item = mark(w)
    settle(qapp, 350)
    assert image() == a
    w.copy_image()
    w.doc.set_props([item], {"border_width": 8})
    settle(qapp, 350)
    assert image() == rendered(w), "B follows only after its own explicit Copy"


@pytest.mark.parametrize("leave", ("picture", "window", "hide", "open", "inactive", "quit"))
def test_pending_copy_flushes_before_leaving(window, qapp, white, monkeypatch, leave):
    w = window
    w.copy_image()
    mark(w)
    expected = rendered(w)
    # Automatic copying must not change the document's save/export decision.
    exported = w.doc.undo_stack.exported_index
    if leave == "picture":
        w.clear_picture()
    elif leave == "window":
        w.close()
    elif leave == "hide":
        w.hide()
    elif leave == "open":
        w._bind(Document(white))
    elif leave == "inactive":
        qapp.applicationStateChanged.emit(Qt.ApplicationInactive)
    else:
        qapp.aboutToQuit.emit()
    assert image() == expected, f"{leave} must flush synchronously"
    if leave not in ("picture", "open", "window"):
        assert w.doc.undo_stack.exported_index == exported


def test_undo_redo_move_delete_and_crop(window, qapp):
    w = window
    w.copy_image()
    plain = image()
    item = mark(w)
    settle(qapp, 350)
    assert image() == rendered(w), "placed rectangle must copy itself"
    w.undo()
    settle(qapp, 350)
    assert image() == plain
    w.redo()
    settle(qapp, 350)
    assert image() == rendered(w)
    w.doc.set_props([item], {"border_width": 7})
    settle(qapp, 350)
    assert image() == rendered(w)
    before = {item: item.geom()}
    item.moveBy(15, 10)
    assert w.doc.commit_geometry(before)
    settle(qapp, 350)
    assert image() == rendered(w)
    w.doc.remove_items([item])
    settle(qapp, 350)
    assert image() == plain
    w.doc.crop(QRect(10, 10, 300, 200))
    settle(qapp, 350)
    assert image() == rendered(w) and image().size() != plain.size()


@pytest.mark.parametrize("foreign", (False, True))
def test_clipboard_shutdown_keeps_picture_or_foreign_text(window, foreign):
    window.copy_image()
    assert QApplication.clipboard().mimeData().hasFormat("application/x-annotshot-picture-token")
    code = '''
from types import SimpleNamespace
from PySide6.QtCore import QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from annotshot.mainwindow import MainWindow
from annotshot.scene import Document
app = QApplication([])
picture = QImage(64, 64, QImage.Format_RGB32)
picture.fill(0xffffffff)
holder = SimpleNamespace(doc=Document(picture), _auto_copy_timer=QTimer())
MainWindow._copy_picture(holder)
'''
    if foreign:
        code += 'app.clipboard().setText("copied elsewhere")\n'
    # Do not clear the board to hide a shutdown fault. The registered product
    # cleanup must retain the same payload and let Qt terminate normally.
    code += '''
from annotshot.mainwindow import _release_clipboard_image
_release_clipboard_image()
'''
    code += ('assert app.clipboard().text() == "copied elsewhere"\n' if foreign else
             'assert app.clipboard().image().convertToFormat(QImage.Format_RGBA8888) == picture.convertToFormat(QImage.Format_RGBA8888)\n')
    # Leave another Python-created MIME payload at actual interpreter exit.
    if not foreign:
        code += 'MainWindow._copy_picture(holder)\n'
    result = subprocess.run([sys.executable, "-c", code], capture_output=True,
                            text=True, timeout=15)
    assert result.returncode == 0, (result.returncode, result.stderr)
