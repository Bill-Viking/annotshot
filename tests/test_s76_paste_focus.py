"""Round D: unfinished gestures never become a saved/copied edit.

Real Qt events on the isolated offscreen platform; no native clipboard or
preferences. Native focus delivery and multi-monitor placement remain caller proofs.
"""
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QImage, QMouseEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from annotshot import annotation_clipboard as aclip, recent, scene
from annotshot.app import make_app
from annotshot.items import RectItem, TextBoxItem
from annotshot.mainwindow import MainWindow
from annotshot.scene import Document
from annotshot.tools import Tool


@pytest.fixture
def window(qapp, monkeypatch, white, tmp_path):
    assert qapp.platformName() == 'offscreen'
    make_app()
    monkeypatch.setattr(MainWindow, '_screen_area', lambda s: QRect(0, 0, 1280, 900))
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.Discard)
    w = MainWindow()
    doc = Document(white)
    doc.save(tmp_path / 'edit.annotshot')
    assert w._bind(doc)
    w.resize(1100, 720)
    w.show()
    w.activateWindow()
    qapp.processEvents()
    w.view.set_zoom(w.view.devicePixelRatioF())
    aclip.forget()
    QApplication.clipboard().setText('isolated round D')
    w.copy_image()
    yield w
    w.view.cancel_gesture()
    w.doc.end_text_edit()
    # Hide can deliver deactivation and queue a final autosave retry. Settle
    # that write before destroying its signal owner, including failure tests.
    w.hide()
    w._auto_copy_timer.stop()
    w._autosave_timer.stop()
    assert recent.writer().waitForDone(5000)
    qapp.processEvents()
    w._auto_copy_timer.stop()
    w._autosave_timer.stop()
    assert recent.writer().waitForDone(5000)
    aclip.forget()
    w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()
    QApplication.clipboard().clear()


def image():
    return QApplication.clipboard().image().convertToFormat(QImage.Format_RGBA8888)


def rendered(doc):
    return doc.render_image().convertToFormat(QImage.Format_RGBA8888)


def mark(w):
    item = RectItem()
    item.set_geom((80, 70, 160, 90))
    item.apply_props({'fill_color': '#FF0000'})
    w.doc.add_items([item])
    return item


def point(w, xy):
    return w.view.mapFromScene(QPointF(*xy))


def start(w, kind):
    v = w.view
    if kind in ('move', 'resize', 'crop-resize'):
        item = w.doc.annotation_items()[0]
        v.set_tool(Tool.CROP if kind == 'crop-resize' else Tool.SELECT)
        w.doc.select_only([item])
        xy = (160, 110) if kind == 'move' else (240, 160)
    else:
        v.set_tool(kind)
        xy = (300, 180)
    a = point(w, xy)
    b = a + QPoint(65, 40)
    QTest.mousePress(v.viewport(), Qt.LeftButton, pos=a)
    QTest.mouseMove(v.viewport(), b)
    assert v.gesture_pending()
    return b


CREATIONS = [Tool.RECT, Tool.ELLIPSE, Tool.ARROW, Tool.PEN,
             Tool.HIGHLIGHT, Tool.CALLOUT, Tool.TEXT, Tool.CROP]
GESTURES = CREATIONS + ['move', 'resize', 'crop-resize']


@pytest.mark.parametrize('kind', GESTURES)
@pytest.mark.parametrize('leave', ['inactive', 'activation', 'close', 'bind'])
def test_1782_leaving_rolls_back_partial_but_publishes_completed(
        window, qapp, monkeypatch, white, kind, leave):
    w = window
    doc = w.doc
    item = mark(w)  # completed work is pending on both debounces
    expected, pixels = doc.to_dict(), rendered(doc)
    generation, count = doc.changes, doc.undo_stack.count()
    b = start(w, kind)
    if kind in ('move', 'resize', 'crop-resize'):
        assert item.geom() != (80, 70, 160, 90), 'exercise a real partial geometry edit'
    if leave == 'inactive':
        qapp.applicationStateChanged.emit(Qt.ApplicationInactive)
        assert w.autosave_now()
    elif leave == 'activation':
        monkeypatch.setattr(w, 'isActiveWindow', lambda: False)
        QApplication.sendEvent(w, QEvent(QEvent.ActivationChange))
        w._flush_auto_copy()
    elif leave == 'close':
        monkeypatch.setattr(w, 'can_hide_on_close', lambda: True)
        assert not w.close()  # hide-on-close intentionally ignores native close
    else:
        assert w._bind(Document(white))
    assert recent.writer().waitForDone(5000)
    assert Document.load(doc.path).to_dict() == expected
    assert doc.to_dict() == expected and doc.changes == generation
    assert doc.undo_stack.count() == count
    assert image() == pixels
    assert not w.view.gesture_pending()
    # Native delivery of an old release must never resurrect the preview.
    QTest.mouseRelease(w.view.viewport(), Qt.LeftButton, pos=b)
    assert doc.to_dict() == expected
    if w.doc is doc:
        doc.undo_stack.undo()
        assert doc.annotation_items() == []
        doc.undo_stack.redo()
        assert doc.to_dict() == expected


@pytest.mark.parametrize('kind', GESTURES)
def test_1782_timers_do_not_publish_or_save_a_held_gesture(window, kind):
    w = window
    mark(w)
    saved = Document.load(w.doc.path).to_dict()
    before = image()
    b = start(w, kind)
    w._auto_copy_tick()
    assert not w.autosave_now(from_timer=True)
    assert image() == before and Document.load(w.doc.path).to_dict() == saved
    assert w._auto_copy_timer.isActive() and w._autosave_timer.isActive()
    QTest.mouseRelease(w.view.viewport(), Qt.LeftButton, pos=b)
    assert not w.view.gesture_pending()
    w._flush_auto_copy()
    assert w.autosave_now()
    assert recent.writer().waitForDone(5000)
    assert Document.load(w.doc.path).to_dict() == w.doc.to_dict()
    assert image() == rendered(w.doc)


@pytest.mark.parametrize('kind', GESTURES)
@pytest.mark.parametrize('resolve', ['watchdog', 'copy-tick', 'save-tick', 'move', 'new-press'])
def test_1783_lost_release_cancels_without_perpetual_tick(window, kind, resolve):
    w = window
    mark(w)
    expected, pixels = w.doc.to_dict(), rendered(w.doc)
    b = start(w, kind)
    sink = QWidget()
    QTest.mouseRelease(sink, Qt.LeftButton)  # button is up; the view missed it
    assert not QApplication.mouseButtons() & Qt.LeftButton
    if resolve == 'watchdog':
        # A busy event loop can deliver the 100 ms timer late. Require the
        # first real tick to cancel the gesture without help from other timers.
        w._auto_copy_timer.stop()
        w._autosave_timer.stop()
        timer = w.view._gesture_timer
        assert timer.isActive() and 0 < timer.interval() <= 100
        tick = QSignalSpy(timer.timeout)
        assert tick.wait(2000)
        assert tick.count() == 1
    elif resolve == 'copy-tick':
        w._auto_copy_tick()
    elif resolve == 'save-tick':
        w.autosave_now(from_timer=True)
    elif resolve == 'move':
        p = b + QPoint(5, 5)
        QApplication.sendEvent(w.view.viewport(), QMouseEvent(
            QEvent.MouseMove, QPointF(p), w.view.viewport().mapToGlobal(p),
            Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    else:
        # A new press cancels the stale drag before starting its own gesture.
        QTest.mousePress(w.view.viewport(), Qt.LeftButton, pos=b)
        w.view.cancel_gesture()
        QTest.mouseRelease(w.view.viewport(), Qt.LeftButton, pos=b)
    assert not w.view.gesture_pending()
    assert not w.view._gesture_timer.isActive()
    assert w.doc.to_dict() == expected
    w._auto_copy_tick()
    assert not w._auto_copy_timer.isActive()
    w.autosave_now()
    assert recent.writer().waitForDone(5000)
    assert image() == pixels and Document.load(w.doc.path).to_dict() == expected
    QTest.mouseRelease(w.view.viewport(), Qt.LeftButton, pos=b)
    assert w.doc.to_dict() == expected
    sink.deleteLater()


@pytest.mark.parametrize('kind', [Tool.RECT, 'move', 'resize', 'crop-resize'])
def test_1783_release_outside_viewport_is_a_completed_edit(window, kind):
    w = window
    mark(w)
    before = w.doc.to_dict()
    start(w, kind)
    # Still held, even outside: no leave/containment heuristic may cancel it.
    outside = QPoint(w.view.viewport().width() + 30, 120)
    QTest.mouseMove(w.view.viewport(), outside)
    assert w.view.check_gesture()
    QTest.mouseRelease(w.view.viewport(), Qt.LeftButton, pos=outside)
    assert not w.view.gesture_pending() and w.doc.to_dict() != before
    w._flush_auto_copy()
    assert image() == rendered(w.doc)


@pytest.mark.parametrize('kind', [Tool.RECT, 'move', 'resize'])
def test_1782_failed_close_keeps_only_completed_work(window, monkeypatch, qapp, kind):
    w = window
    mark(w)
    expected, pixels = w.doc.to_dict(), rendered(w.doc)
    b = start(w, kind)
    def denied(*args):
        raise OSError('round D disk denied')
    monkeypatch.setattr(scene, 'write_project', denied)
    asked = []
    monkeypatch.setattr(w, '_ask_failed_write', lambda why: asked.append(why) or 'cancel')
    assert not w.close()
    assert asked == ['round D disk denied']
    assert w.doc.to_dict() == expected and not w.view.gesture_pending()
    qapp.processEvents()  # deliver the worker's failure notice after settlement
    w._auto_copy_tick()
    assert image() == pixels
    assert 'disk denied' in w.statusBar().currentMessage()
    QTest.mouseRelease(w.view.viewport(), Qt.LeftButton, pos=b)
    assert w.doc.to_dict() == expected


@pytest.mark.parametrize('entry', ['image', 'selection', 'objects', 'automatic', 'paste'])
def test_1784_copy_preserves_visible_failed_save_notice(window, entry):
    w = window
    item = mark(w)
    w.doc.select_only([item])
    if entry == 'paste':
        assert w.copy_objects()
    w._show_keep_failed(w.doc, 'actionable disk failure')
    warning = w.statusBar().currentMessage()
    if entry == 'image':
        w.copy_image()
    elif entry == 'selection':
        w.copy_selection_or_image()
    elif entry == 'objects':
        assert w.copy_objects()
    elif entry == 'paste':
        assert w.paste_objects()
    else:
        w._flush_auto_copy()
    assert w.statusBar().currentMessage() == warning
    assert w.doc._keep_failed
    if entry != 'objects':
        assert image() == rendered(w.doc)
    else:
        assert aclip.current() is not None


def test_1785_detach_allows_feedback_after_notice_expires(window):
    w = window
    mark(w)
    w._detach_recent_conflict(w.doc, w.doc.path, 'foreign replacement')
    assert w.doc.path is None and w.doc._keep_failed
    warning = w.statusBar().currentMessage()
    w._flush_auto_copy()
    assert w.statusBar().currentMessage() == warning
    w.statusBar().clearMessage()  # same state as the notice's timeout
    mark(w)
    w._flush_auto_copy()
    assert w.statusBar().currentMessage().startswith('Copied with your marks')
    assert w.doc._keep_failed  # clipboard success never resolves a save failure


def test_1784_refused_copy_has_no_success_feedback_or_export(window, monkeypatch):
    w = window
    mark(w)
    exported = w.doc.undo_stack.exported_index
    w.statusBar().showMessage('previous notice')
    monkeypatch.setattr(w, '_copy_picture', lambda: False)
    w.copy_image()
    assert w.doc.undo_stack.exported_index == exported
    assert w.statusBar().currentMessage() == 'previous notice'


def test_1784_failed_restart_notice_survives_copy(window):
    w = window
    mark(w)
    w._show_keep_failed(w.doc, 'restart save denied')
    warning = 'Annotshot did not restart: your changes to this picture could not be kept (disk denied)'
    w.statusBar().showMessage(warning)
    w.copy_image()
    assert w.statusBar().currentMessage() == warning


@pytest.mark.parametrize('ownership', ['foreign', 'objects', 'copy-off'])
def test_1782_cancelling_preview_preserves_clipboard_choice(window, ownership):
    w = window
    item = mark(w)
    w.doc.select_only([item])
    if ownership == 'foreign':
        QApplication.clipboard().setText('foreign copy wins')
    elif ownership == 'objects':
        assert w.copy_objects()
    else:
        w.settings.setValue('capture/copy', False)
    before = image()
    snapshot = aclip.current()
    expected = w.doc.to_dict()
    b = start(w, Tool.RECT)
    w._copy_on_inactive(Qt.ApplicationInactive)
    assert w.doc.to_dict() == expected and image() == before
    assert aclip.current() is snapshot
    if ownership == 'foreign':
        assert QApplication.clipboard().text() == 'foreign copy wins'
    QTest.mouseRelease(w.view.viewport(), Qt.LeftButton, pos=b)
    if ownership == 'objects':
        assert w.paste_objects()
        assert len(w.doc.annotation_items()) == 2
        w.undo()
        assert w.doc.to_dict() == expected


@pytest.mark.parametrize('foreign', [False, True])
def test_1780_reopened_text_commits_and_respects_clipboard_owner(window, qapp, foreign):
    w = window
    box = TextBoxItem()
    box.set_geom((40, 40, 220, 50))
    box.apply_props({'text': 'old words'})
    w.doc.add_items([box])
    w.copy_image()
    box.start_edit()
    box.editor.setPlainText('current words')
    w._auto_copy_timer.stop()
    if foreign:
        QApplication.clipboard().setText('foreign words')
    qapp.applicationStateChanged.emit(Qt.ApplicationInactive)
    if foreign:
        assert QApplication.clipboard().text() == 'foreign words'
    else:
        assert not w.doc.is_editing() and box.props['text'] == 'current words'
        assert image() == rendered(w.doc)
        w.undo()
        assert box.props['text'] == 'old words'
        w.redo()
        assert box.props['text'] == 'current words'


@pytest.mark.parametrize('valid', [False, True])
def test_1769_toolbar_checks_floating_recent_placement(window, monkeypatch, valid):
    w = window
    w.recent.setFloating(True)
    w.recent.hide()
    checked, raised = [], []
    monkeypatch.setattr(w, '_recent_placement_valid', lambda: checked.append(1) or valid)
    monkeypatch.setattr(w, '_raise_recent', lambda: raised.append(1) or True)
    w.a_recent_toggle.trigger()
    assert checked == [1]
    assert not w.recent.isHidden() and w.a_recent_toggle.isChecked()
    assert w.recent.isFloating() == valid
    assert raised == ([1] if valid else [])
    w.a_recent_toggle.trigger()
    assert w.recent.isHidden() and not w.a_recent_toggle.isChecked()


def test_1769_toolbar_hide_wins_over_pending_float_reveal(window, monkeypatch):
    w = window
    w.recent.setFloating(True)
    w.recent.hide()
    monkeypatch.setattr(w, '_recent_placement_valid', lambda: True)
    def asynchronous_raise():
        w.recent.show()
        return None  # native activation is checked after 100 ms
    monkeypatch.setattr(w, '_raise_recent', asynchronous_raise)
    w.a_recent_toggle.trigger()
    assert not w.recent.isHidden()
    w.a_recent_toggle.trigger()
    assert w.recent.isHidden()
    QTest.qWait(140)
    assert w.recent.isHidden() and not w.a_recent_toggle.isChecked()
