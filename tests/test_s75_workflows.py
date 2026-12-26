"""Exercise the same editor across drawing, object copy and whole-picture paste."""
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from annotshot.app import make_app
from annotshot.capture import CaptureResult
from annotshot.mainwindow import MainWindow
from annotshot.scene import Document
from annotshot.tools import Tool


@pytest.fixture
def editor(qapp, monkeypatch):
    assert qapp.platformName() == "offscreen"
    make_app()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    w = MainWindow()
    w.settings.setValue("capture/copy", True)
    w.show()
    yield w
    w._auto_copy_timer.stop()
    w._autosave_timer.stop()
    w.hide()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.clipboard().clear()


def gesture(w, a, b=None):
    v = w.view
    start = v.mapFromScene(QPointF(*a))
    if b is None:
        QTest.mouseClick(v.viewport(), Qt.LeftButton, pos=start)
        return
    end = v.mapFromScene(QPointF(*b))
    QTest.mousePress(v.viewport(), Qt.LeftButton, pos=start)
    QTest.mouseMove(v.viewport(), end)
    QTest.mouseRelease(v.viewport(), Qt.LeftButton, pos=end)


def rgb(image):
    return image.convertToFormat(QImage.Format_RGB32)


@pytest.mark.parametrize("keep", [0, 5])
@pytest.mark.parametrize("leave", ["switch", "close"])
@pytest.mark.parametrize("edit", ["arrow", "click", "reopen"])
def test_first_paste_matches_finished_picture(editor, white, keep, leave, edit):
    w = editor
    w.set_capture_count(keep)
    w._capture_done(CaptureResult(white))
    w.showNormal()
    w.activateWindow()
    w.view.setFocus()
    QApplication.processEvents()
    vp = w.view.viewport()
    clip = QApplication.clipboard()
    if edit == "arrow":
        w.tool_actions[Tool.ARROW].trigger()
        gesture(w, (40, 40), (180, 120))
    else:
        w.tool_actions[Tool.TEXT].trigger()
        gesture(w, (40, 40))
        QTest.keyClicks(vp, "First")
        if edit == "reopen":
            w.tool_actions[Tool.SELECT].trigger()
            w._flush_auto_copy()
            assert not w._auto_copy_timer.isActive()
            assert rgb(clip.image()) == rgb(w.doc.render_image())
            QTest.mouseDClick(vp, Qt.LeftButton, pos=w.view.mapFromScene(QPointF(65, 62)))
            assert w.doc.is_editing()
            QTest.keyClicks(vp, "NEW")
            assert "NEW" in w.doc.editing_item.editor.toPlainText()
    before = rgb(clip.image())
    # Keep the original alive if Close replaces it. Rendering before leaving
    # would commit live words and conceal the bug.
    doc = w.doc
    if leave == "switch":
        w._copy_on_inactive(Qt.ApplicationInactive)
    else:
        w.close()
    pasted = rgb(clip.image())
    assert pasted != before
    assert pasted == rgb(doc.render_image())


def test_copy_group_then_copy_image_and_reopen(editor, white, tmp_path):
    w = editor
    w.set_capture_count(0)
    w._capture_done(CaptureResult(white))
    w.showNormal()
    w.activateWindow()
    w.view.setFocus()
    QApplication.processEvents()
    vp = w.view.viewport()
    w.tool_actions[Tool.ARROW].trigger()
    gesture(w, (25, 30), (125, 60))
    w.tool_actions[Tool.ARROW].trigger()
    gesture(w, (25, 95), (125, 140))
    assert w.tool_actions[Tool.SELECT].isChecked()
    w.tool_actions[Tool.TEXT].trigger()
    gesture(w, (170, 35))
    QTest.keyClicks(vp, "Click")
    w.tool_actions[Tool.TEXT].trigger()
    gesture(w, (175, 160), (380, 230))
    QTest.keyClicks(vp, "Drag")
    w.tool_actions[Tool.SELECT].trigger()
    originals = w.doc.annotation_items()
    assert [i.KIND for i in originals] == ["arrow", "arrow", "text", "text"]
    assert [i.props["text"] for i in originals[2:]] == ["Click", "Drag"]
    w.doc.select_only(originals)
    w.view.setFocus()
    QTest.keyClick(vp, Qt.Key_C, Qt.ControlModifier)
    QTest.keyClick(vp, Qt.Key_V, Qt.ControlModifier)
    assert len(w.doc.annotation_items()) == 8
    assert len(w.doc.selected()) == 4
    assert not set(originals).intersection(w.doc.selected())
    w.undo()
    assert w.doc.annotation_items() == originals
    w.redo()
    w.doc.select_only(originals)
    w.main_bar.widgetForAction(w.a_copy).click()
    assert rgb(QApplication.clipboard().image()) == rgb(w.doc.render_image())
    path = tmp_path / "marks.annotshot"
    w.doc.save(path)
    reopened = Document.load(path)
    assert reopened.to_dict() == w.doc.to_dict()
    assert reopened.render_image() == w.doc.render_image()


def test_copy_to_next_capture_then_resume_automatic_copy(editor, white):
    w = editor
    w.set_capture_count(0)
    w._capture_done(CaptureResult(white))
    w.tool_actions[Tool.ARROW].trigger()
    gesture(w, (25, 30), (125, 60))
    w.a_copy_marks.trigger()
    w._capture_done(CaptureResult(white))
    assert w.a_paste.isEnabled() and w._clipboard_still_ours()
    assert rgb(QApplication.clipboard().image()) == rgb(white)
    assert not w.doc.annotation_items()
    w.a_paste.trigger()
    assert [item.KIND for item in w.doc.selected()] == ["arrow"]
    assert w.view.tool is Tool.SELECT
    w._flush_auto_copy()
    assert w.a_paste.isEnabled()
    assert rgb(QApplication.clipboard().image()) == rgb(w.doc.render_image())
    w.a_copy.trigger()
    assert w._clipboard_still_ours()
    assert not w.a_paste.isEnabled()
    w.undo()
    w._flush_auto_copy()
    assert rgb(QApplication.clipboard().image()) == rgb(white)


@pytest.mark.parametrize("leave", ["switch", "close"])
@pytest.mark.parametrize("copy", ["shortcut", "objects"])
def test_rectangle_paste_outside_matches_copy_image(editor, white, leave, copy):
    w = editor
    w.set_capture_count(5)
    w._capture_done(CaptureResult(white))
    w.showNormal()
    w.activateWindow()
    w.view.setFocus()
    QApplication.processEvents()
    w.tool_actions[Tool.ARROW].trigger()
    gesture(w, (20, 20), (130, 120))
    w.tool_actions[Tool.ARROW].trigger()
    gesture(w, (200, 140), (340, 200))
    w.tool_actions[Tool.RECT].trigger()
    gesture(w, (250, 50), (420, 160))
    w.tool_actions[Tool.SELECT].trigger()
    vp = w.view.viewport()
    w.view.setFocus()
    if copy == "shortcut":
        QTest.keyClick(vp, Qt.Key_C, Qt.ControlModifier)
    else:
        w.a_copy_marks.trigger()
    assert w.a_paste.isEnabled()
    for _ in range(2):
        QTest.keyClick(vp, Qt.Key_V, Qt.ControlModifier)
    doc = w.doc
    assert [i.KIND for i in doc.annotation_items()] == ["arrow", "arrow", "rect", "rect", "rect"]
    # Paste must already have published the picture. Move the last rectangle
    # and leave before the normal refresh timer has a chance to run.
    assert rgb(QApplication.clipboard().image()) == rgb(doc.render_image())
    last = doc.selected()[0]
    before = last.scene_rect()
    x, y = before.center().x(), before.top()
    gesture(w, (x, y), (x + 60, y + 75))
    assert last.scene_rect() != before
    w.doc.clearSelection()
    if leave == "switch":
        w._copy_on_inactive(Qt.ApplicationInactive)
    else:
        w.close()
    first = rgb(QApplication.clipboard().image())
    assert first.size() == white.size()
    assert first == rgb(doc.render_image())
    if leave == "switch":
        assert w.a_paste.isEnabled()
        w.a_copy.trigger()
        assert first == rgb(QApplication.clipboard().image())


def test_copy_after_drawing_in_select_also_keeps_editable_marks(editor, white, monkeypatch):
    w = editor
    w.set_capture_count(0)
    w._capture_done(CaptureResult(white))
    w.tool_actions[Tool.ARROW].trigger()
    gesture(w, (35, 40), (130, 70))
    assert w.view.tool is Tool.SELECT and w.doc.selected()
    w.showNormal()
    w.activateWindow()
    w.view.setFocus()
    QApplication.processEvents()
    QTest.keyClick(w.view.viewport(), Qt.Key_C, Qt.ControlModifier)
    assert w.doc.undo_stack.needs_save() and w.a_paste.isEnabled()
    assert w._clipboard_still_ours()
    assert rgb(QApplication.clipboard().image()) == rgb(w.doc.render_image())
    # A copy of editable marks is not consent to discard the only project.
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Cancel)
    original = w.doc
    w.clear_picture()
    assert w.doc is original and len(w.doc.annotation_items()) == 1
    w.copy_image()
    assert not w.doc.undo_stack.needs_save() and w.maybe_discard()
    assert w._clipboard_still_ours()
    assert rgb(QApplication.clipboard().image()) == rgb(w.doc.render_image())


def test_click_existing_words_and_empty_space_in_same_box(editor, white):
    w = editor
    w.set_capture_count(0)
    w._capture_done(CaptureResult(white))
    w.tool_actions[Tool.TEXT].trigger()
    gesture(w, (40, 40), (340, 190))
    QTest.keyClicks(w.view.viewport(), "First")
    gesture(w, (80, 160))
    QTest.keyClicks(w.view.viewport(), " line")
    w._copy_on_inactive(Qt.ApplicationInactive)
    assert not w.doc.is_editing()
    w.tool_actions[Tool.TEXT].trigger()
    gesture(w, (60, 65))
    assert w.view.tool is Tool.SELECT and w.doc.is_editing()
    QTest.keyClicks(w.view.viewport(), "X")
    w.escape()
    item, = w.doc.annotation_items()
    assert item.props["text"].replace("X", "") == "First line"
    assert "X" in item.props["text"]


def test_finishing_a_callout_does_not_leave_a_stray_bubble(editor, white):
    w = editor
    w.set_capture_count(0)
    w._capture_done(CaptureResult(white))
    w.tool_actions[Tool.CALLOUT].trigger()
    gesture(w, (30, 40))
    QTest.keyClicks(w.view.viewport(), "Keep")
    gesture(w, (400, 220))
    w._copy_on_inactive(Qt.ApplicationInactive)
    assert [i.props["text"] for i in w.doc.annotation_items()] == ["Keep"]
