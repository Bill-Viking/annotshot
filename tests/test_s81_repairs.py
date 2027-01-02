"""s81 repairs: a command ends an unfinished drag first, Save waits for a
capture that is still being filed, and a filing whose own capture has gone
removes nothing."""
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QDateTime, QEvent, QPointF, QRect, QThreadPool, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from annotshot import annotation_clipboard as aclip
from annotshot import recent
from annotshot.capture import CaptureResult
from annotshot.items import ArrowItem, TextBoxItem
from annotshot.mainwindow import MainWindow, SAVE_WAITING
from annotshot.scene import Document
from test_s3b2 import picture, settle, window  # noqa: F401
from test_s81_freeze_after_capture import leftovers, make_store


def calm():
    for _ in range(8):
        QApplication.processEvents()


def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)


@pytest.fixture
def w(qapp, monkeypatch):
    from annotshot.app import make_app
    make_app()
    monkeypatch.setattr(MainWindow, '_screen_area', lambda self: QRect(0, 0, 2400, 1600))
    w = MainWindow()
    img = QImage(1000, 600, QImage.Format_RGB32)
    img.fill(QColor('#fff'))
    w._bind(Document(img))
    w.resize(1100, 800)
    w.show()
    w.activateWindow()
    calm()
    yield w
    w.doc.end_text_edit()
    w.doc.undo_stack.mark_exported()
    w._auto_copy_timer.stop()
    aclip.forget()
    w.hide()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def at(w, x, y):
    return w.view.mapFromScene(QPointF(x, y))


def add(w, item, geom, **props):
    item.apply_props(props)
    item.set_geom(geom)
    w.doc.add_items([item])
    return item


def setup(w, covered, path):
    """An arrow at y 300, selected, in a saved editable file. With
    `covered`, a filled text box lies over its middle."""
    arrow = add(w, ArrowItem(), (200, 300, 600, 300))
    if covered:
        add(w, TextBoxItem(), (300, 220, 200, 160), fill_color='#FFFF9300')
    w.doc.select_only([arrow])
    calm()
    w.doc.path = str(path)
    w.doc.save(path)
    calm()
    return arrow


def y_in_file(path):
    doc = Document.load(path)
    return [i.geom()[1] for i in doc.annotation_items()
            if isinstance(i, ArrowItem)][0]


def press(w, y):
    QTest.mousePress(w.view.viewport(), Qt.LeftButton, pos=at(w, 400, y))


def move(w, y):
    QTest.mouseMove(w.view.viewport(), at(w, 400, y))
    calm()


def release(w, y):
    QTest.mouseRelease(w.view.viewport(), Qt.LeftButton, pos=at(w, 400, y))
    calm()


def key(w, k):
    QTest.keyClick(w.view, k, Qt.ControlModifier)
    calm()


def y(arrow):
    return round(arrow.geom()[1], 1)


@pytest.mark.parametrize('covered, moved, escape',
                         [(False, 40, True), (True, 40, True), (True, 4, False)])
def test_save_during_a_drag_saves_the_arrow_where_it_was(w, tmp_path, covered, moved, escape):
    path = tmp_path / 'a.annotshot'
    arrow = setup(w, covered, path)
    steps = w.doc.undo_stack.index()
    press(w, 300)
    move(w, 300 + moved)
    assert y(arrow) != 300, 'the drag never moved the arrow: the test shows nothing'
    key(w, Qt.Key_S)
    assert w.statusBar().currentMessage().startswith('Saved')
    if escape:
        QTest.keyClick(w.view, Qt.Key_Escape)
        calm()
    release(w, 300 + moved)
    assert y(arrow) == 300
    assert y_in_file(path) == 300, 'the file kept a move the person never finished'
    assert w.doc.undo_stack.index() == steps


@pytest.mark.parametrize('covered', [False, True])
@pytest.mark.parametrize('moved', [0, 30])
def test_undo_during_a_drag_is_one_undo(w, tmp_path, covered, moved):
    arrow = setup(w, covered, tmp_path / 'a.annotshot')
    press(w, 300)
    move(w, 320)
    move(w, 340)
    release(w, 340)
    w.doc.select_only([arrow])
    calm()
    there, steps = y(arrow), w.doc.undo_stack.index()
    assert there != 300
    press(w, 340)
    if moved:
        move(w, 340 + moved)
    key(w, Qt.Key_Z)
    assert y(arrow) == 300
    release(w, 340 + moved)
    assert y(arrow) == 300, 'the release took the Undo back'
    assert w.doc.undo_stack.index() == steps - 1, 'the release recorded a step nobody made'
    w.redo()
    calm()
    assert y(arrow) == there
    w.undo()
    calm()
    assert y(arrow) == 300


def test_delete_during_a_drag_deletes_the_arrow_where_it_was(w, tmp_path):
    setup(w, False, tmp_path / 'a.annotshot')
    press(w, 300)
    move(w, 340)
    QTest.keyClick(w.view, Qt.Key_Delete)
    calm()
    release(w, 340)
    assert not [i for i in w.doc.annotation_items() if isinstance(i, ArrowItem)]
    w.undo()
    calm()
    back = [i for i in w.doc.annotation_items() if isinstance(i, ArrowItem)]
    assert len(back) == 1 and y(back[0]) == 300, \
        'Undo of the delete brought the arrow back where it was never put'


def mark(doc):
    item = TextBoxItem()
    item.set_geom((20, 20, 200, 60))
    item.apply_props({'text': 'mark'})
    doc.add_items([item])


def filing_capture(w, white, monkeypatch):
    """A capture whose filing waits for `gate`, with one mark on it, and the
    list of what a warning box would have said."""
    w.set_capture_count(5)
    w.settings.setValue('capture/copy', False)
    gate = threading.Event()
    real = w.recent_store.file

    def held(*args, **kwargs):
        assert gate.wait(30)
        return real(*args, **kwargs)

    monkeypatch.setattr(w.recent_store, 'file', held)
    said = []
    monkeypatch.setattr(MainWindow, '_warn', lambda self, text, *a, **k: said.append(text))
    w._capture_done(CaptureResult(white))
    doc = w.doc
    mark(doc)
    assert not doc._recent_source.filing_done.is_set()
    return gate, doc, Path(doc.path), said


def marks_on_disk(editable):
    return (len(Document.load(str(editable)).annotation_items())
            if editable.exists() else None)


def protection(w):
    return [p.name for p in w.recent_store.folder.iterdir() if '.pending-' in p.name]


def says_saved(w):
    return w.statusBar().currentMessage().startswith('Saved')


def until(done, seconds=10):
    end = time.monotonic() + seconds
    while not done() and time.monotonic() < end:
        pump(0.02)
    return done()


def tidy(w, doc, gate, qapp):
    """Let the filing end, and leave nothing a later test could be asked about."""
    gate.set()
    for _ in range(2):
        QThreadPool.globalInstance().waitForDone(20000)
        recent.writer().waitForDone(5000)
        settle(qapp)
    w._restart_save = None
    w._restart_pending = False
    doc.undo_stack.mark_exported()
    doc._leave_generation = doc.changes
    doc.last_write = None
    doc._keep_failed = False


def leave(w, monkeypatch, answer):
    """Open…, the question answered by `answer()`, the Open window cancelled.
    Returns the reasons the question gave, one for each time it came."""
    asked = []

    def ask(self, why):
        asked.append(why)
        return answer()

    monkeypatch.setattr(MainWindow, '_ask_failed_write', ask)
    monkeypatch.setattr(QFileDialog, 'getOpenFileName',
                        staticmethod(lambda *a, **k: ('', '')))
    w.open_project()
    return asked


@pytest.mark.parametrize('held', [0.3, 2.6])     # shorter and longer than the writer waits
def test_save_on_a_capture_still_being_filed_saves_when_it_is_filed(
        window, qapp, white, monkeypatch, held):
    w = window
    gate, doc, editable, said = filing_capture(w, white, monkeypatch)
    try:
        assert w._save_editable(doc.path) is False       # nothing is saved yet
        assert w.statusBar().currentMessage() == SAVE_WAITING
        pump(held)                       # no edit and no key: only time passes
        assert said == [], said
        assert w.statusBar().currentMessage() == SAVE_WAITING     # a wait is no failure
        assert marks_on_disk(editable) is None and protection(w)  # not saved, and protected
        gate.set()
        assert until(lambda: says_saved(w)), w.statusBar().currentMessage()
        assert said == [], said
        assert marks_on_disk(editable) == 1
        assert not doc.needs_write() and doc.undo_stack.isClean()
        assert doc not in w._pending_edits
    finally:
        tidy(w, doc, gate, qapp)
    assert not protection(w)


def test_a_save_waiting_for_a_filing_that_fails_never_says_saved(window, qapp, white, monkeypatch):
    w = window
    w.set_capture_count(1)
    w.settings.setValue('capture/copy', False)
    said = []
    monkeypatch.setattr(type(w), '_warn', lambda self, text, *a, **k: said.append(text))

    def failing(self, image, when, path, **kwargs):
        time.sleep(0.6)                  # the Save below arrives during this
        self.release(path)               # what _file does on its way out
        raise OSError('the disk is full')

    monkeypatch.setattr(recent.RecentStore, '_file', failing)
    w._capture_done(CaptureResult(white))
    doc = w.doc
    done = doc._recent_source.filing_done
    mark(doc)
    assert not done.is_set()
    try:
        assert w._save_editable(doc.path) is False
        assert said == [], said
        end = time.monotonic() + 10
        while doc.path and time.monotonic() < end:
            pump(0.05)
        pump(0.3)
        assert said == [], said
        assert w.doc is doc and doc.path is None, 'a capture never filed is no Recent capture'
        assert not getattr(doc, '_save_asked', False)
        assert not says_saved(w) and w.statusBar().currentMessage() != SAVE_WAITING
        assert doc.undo_stack.needs_save(), 'leaving would no longer ask about the mark'
    finally:
        QThreadPool.globalInstance().waitForDone(20000)
        recent.writer().waitForDone(5000)
        settle(qapp)
        doc.undo_stack.mark_exported()


@pytest.mark.parametrize('pressed, answer, under', [
    (True, 'discard', False),    # finding 1, its five steps
    (True, 'discard', True),     # the filing ends while the question is on screen
    (False, 'discard', True),    # the same for the automatic save alone
    (True, 'cancel', False),
    (True, 'cancel', True),
])
def test_leaving_decides_what_becomes_of_a_waiting_save(
        window, qapp, white, monkeypatch, pressed, answer, under):
    w = window
    gate, doc, editable, said = filing_capture(w, white, monkeypatch)
    done = doc._recent_source.filing_done
    seen = []

    def decide():
        if under:
            gate.set()
            assert done.wait(10)
            pump(1.5)                    # filed, and the question is still on screen
            seen.append(marks_on_disk(editable))
        return answer

    try:
        if pressed:
            assert w._save_editable(doc.path) is False
        asked = leave(w, monkeypatch, decide)
        assert len(asked) == 1 and w.doc is doc      # asked once, and nothing was opened
        assert seen == ([None] if under else []), 'the mark was written before the answer'
        gate.set()
        assert done.wait(10)
        if answer == 'discard':
            pump(1.5)                    # filed: only time passes
            assert marks_on_disk(editable) is None, 'Discard was answered and the mark was saved'
            assert not says_saved(w) and w.statusBar().currentMessage() != SAVE_WAITING
            assert doc not in w._pending_edits
        else:
            assert until(lambda: says_saved(w)), \
                'Cancel lost the Save that was asked for: ' + w.statusBar().currentMessage()
            assert marks_on_disk(editable) == 1
            assert not doc.needs_write() and doc not in w._pending_edits
        assert said == [], said
    finally:
        tidy(w, doc, gate, qapp)
    assert not protection(w)


@pytest.mark.parametrize('first', ['the writer', 'the key'])
def test_a_restart_waiting_for_a_save_goes_on_exactly_once(
        window, qapp, white, monkeypatch, first):
    """Finding 2. The write lands and its signal is still queued. Save is
    pressed again before that signal, or after it."""
    w = window
    gate, doc, editable, said = filing_capture(w, white, monkeypatch)
    quits = []
    monkeypatch.setattr(MainWindow, 'quit_app', lambda self: quits.append(1) or True)
    try:
        assert w._save_editable(doc.path) is False
        w._restart_pending = True
        w._save_before_permission_restart()
        assert quits == [] and w._restart_save is not None      # it waits for the write
        gate.set()
        assert doc._recent_source.filing_done.wait(10)
        assert recent.writer().waitForDone(5000)     # written, and its signal still queued
        if first == 'the key':
            assert w._save_editable(doc.path) is True
        pump(0.6)
        if first == 'the writer':
            assert w._save_editable(doc.path) is True
            pump(0.3)
        assert quits == [1], 'the restart must go on exactly once'
        assert w._restart_save is None and not w._restart_pending
        assert marks_on_disk(editable) == 1
        assert not [key for key in w._save_jobs if key[0] is doc]
        assert said == [], said
    finally:
        tidy(w, doc, gate, qapp)
    assert not protection(w)


def test_a_waiting_save_that_truly_fails_says_so_and_stops_the_restart(
        window, qapp, white, monkeypatch):
    w = window
    gate, doc, editable, said = filing_capture(w, white, monkeypatch)
    quits = []
    monkeypatch.setattr(MainWindow, 'quit_app', lambda self: quits.append(1) or True)

    def full(*args, **kwargs):
        raise OSError('the disk is full')

    try:
        assert w._save_editable(doc.path) is False
        w._restart_pending = True
        w._save_before_permission_restart()
        monkeypatch.setattr(recent, '_write_editable', full)
        gate.set()
        assert doc._recent_source.filing_done.wait(10)
        assert recent.writer().waitForDone(5000)
        pump(0.8)
        assert quits == [], 'it restarted without the mark on disk'
        assert w._restart_save is None and not w._restart_pending
        assert 'the disk is full' in w.statusBar().currentMessage()
        assert said == [], said          # a line, not a box seconds after the key
        assert not says_saved(w) and marks_on_disk(editable) is None
        assert not getattr(doc, '_save_asked', False)
        assert 'the disk is full' in doc.last_write.error         # leaving asks
        assert doc in w._pending_edits and protection(w)          # and the mark is protected
    finally:
        tidy(w, doc, gate, qapp)
        w._release_recent_edits(doc)
    assert not protection(w)


def test_saving_another_picture_never_answers_for_a_failed_restart(
        window, qapp, white, monkeypatch, tmp_path):
    """The capture is never filed, and its window hears that before it hears
    from the writer. The restart's write is gone. Saving the next picture is
    not its answer."""
    w = window
    w.set_capture_count(5)
    w.settings.setValue('capture/copy', False)
    gate = threading.Event()
    quits, said = [], []
    monkeypatch.setattr(MainWindow, 'quit_app', lambda self: quits.append(1) or True)
    monkeypatch.setattr(MainWindow, '_warn', lambda self, text, *a, **k: said.append(text))
    monkeypatch.setattr(MainWindow, '_ask_failed_write', lambda self, why: 'discard')
    monkeypatch.setattr(QMessageBox, 'question',
                        staticmethod(lambda *a, **k: QMessageBox.Discard))

    def failing(self, image, when, path, **kwargs):
        assert gate.wait(30)
        self.release(path)               # what _file does on its way out
        raise OSError('the disk is full')

    monkeypatch.setattr(recent.RecentStore, '_file', failing)
    w._capture_done(CaptureResult(white))
    first = w.doc
    mark(first)
    path, gen = first.path, first.changes
    w._saver.failed.disconnect(w._autosave_failed)      # the writer's word is held back
    try:
        w._restart_pending = True
        w._save_before_permission_restart()
        assert w._restart_save == (first, gen, path) and w._restart_save in w._save_jobs
        gate.set()
        assert until(lambda: first.path is None), 'the capture was never let go'
        assert recent.writer().waitForDone(5000)
        w._autosave_failed(first, gen, path, 'the capture was never filed')
        assert w._restart_save is not None and quits == []     # the older gap, left as it is
        assert w.maybe_discard()
        other = Document(white)
        assert w._bind(other)
        mark(other)
        target = tmp_path / 'other.annotshot'
        assert w._save_editable(str(target)) is True
        pump(0.3)
        assert quits == [], "another picture's Save quit the program"
        assert marks_on_disk(target) == 1 and says_saved(w)
        assert said == [], said
    finally:
        w._saver.failed.connect(w._autosave_failed)
        tidy(w, w.doc, gate, qapp)


def test_a_filing_whose_own_capture_has_gone_removes_nothing(qapp, tmp_path, monkeypatch):
    """What a second running copy does, played on one thread: it files a
    newer capture and removes ours before our clean-up has listed."""
    store = make_store(tmp_path)
    start = QDateTime.fromString('2020-01-01T00:00:00.000', Qt.ISODateWithMs)
    first, second = store.reserve(start), store.reserve(start.addSecs(1))
    real = recent.RecentStore.prune
    other = []

    def prune(self, **kwargs):
        if kwargs.get('arrival') == first and not other:
            other.append(store.file(picture(20, 10), path=second, keep=1))
            assert second.exists() and not first.exists()    # the other copy's count
        return real(self, **kwargs)

    monkeypatch.setattr(recent.RecentStore, 'prune', prune)
    assert store.file(picture(20, 10), path=first, keep=1) == first
    assert other == [second]
    assert second.exists(), 'the older filing removed the newer capture: nothing is left'
    assert not first.exists()
    assert leftovers(store) == []
