r"""Round F. Private offscreen Qt events, removal races and opt-in timing.

Windows timing (no windows, user files, preferences, clipboard or network):
  PowerShell: $env:ANNOTSHOT_RECENT_BENCH='1'
  .venv\Scripts\python -B -m pytest -q -s tests/test_s76_recent_ui.py -k large_library
The same command without that environment variable skips the large fixture.
The suite's conftest forces offscreen and isolates settings/Pictures. Output
includes platform, dimensions, cold/theme elapsed time and event-loop gaps.
Native desktop responsiveness remains a caller-owned proof.
"""
import os
import platform
import time

import pytest
from PySide6.QtCore import QCoreApplication, QDateTime, QEvent, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QMessageBox

from annotshot import recent
from annotshot.mainwindow import MainWindow
from annotshot.scene import Document, encode_project, png_bytes
from test_s3b2 import picture
from test_s73_roundB_recover import backend, root_class, strand_work, work_versions


def settle(qapp, pane, seconds=8):
    deadline = time.monotonic() + seconds
    while True:
        qapp.processEvents()
        if not pane.find_pending() and not getattr(pane, '_preview_queue', ()):
            qapp.processEvents()
            return
        assert time.monotonic() < deadline, 'Recent work exceeded its test bound'
        time.sleep(.001)


@pytest.fixture
def window(qapp):
    from annotshot.app import make_app
    make_app()
    w = MainWindow()
    yield w
    w._autosave_timer.stop()
    w._auto_copy_timer.stop()
    w.recent.cancel_find()
    assert recent.find_pool().waitForDone(5000)
    assert recent.writer().waitForDone(5000)
    w.hide()
    w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.mark.skipif(os.environ.get('ANNOTSHOT_RECENT_BENCH') != '1',
                    reason='opt in to generated 100-large-capture timing')
def test_large_library(window, qapp, monkeypatch):
    """One generated 4K fixture repeated privately; total check bound 60 s."""
    from annotshot.items import TextBoxItem
    assert qapp.platformName() == 'offscreen'
    w, pane = window, window.recent
    image = QImage(3840, 2160, QImage.Format_RGB32)
    image.fill(QColor('#e0e6ee'))
    paint = QPainter(image)
    for y in range(0, 2160, 24):
        paint.fillRect(0, y, 3840, 12, QColor(y % 255, 80, 160))
    paint.end()
    doc = Document(image)
    text = TextBoxItem()
    text.props['text'] = 'generated needle'
    text._props_changed()
    doc.add_items([text])
    raw, archive = png_bytes(image), encode_project(*doc.snapshot())
    folder = w.recent_store.folder
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    start_date = QDateTime.fromString('2020-01-01T00:00:00.000', Qt.ISODateWithMs)
    for index in range(100):
        path = folder / (recent.stamp_name(start_date.addSecs(index)) + '.png')
        path.write_bytes(raw)
        path.with_suffix('.annotshot').write_bytes(archive)
        paths.append(path)
    ticks = []
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: ticks.append(time.monotonic()))
    timer.start()
    measurements = {}
    whole = time.monotonic()
    from annotshot import theme
    for name, action in [('cold-pane', pane.refresh), ('theme-pane', pane.retheme),
                         ('theme', lambda: theme.apply(qapp, 'dark'))]:
        ticks.clear()
        start = time.monotonic()
        action()
        returned = time.monotonic()
        settle(qapp, pane, seconds=30)
        end = time.monotonic()
        gaps = [b - a for a, b in zip([start] + ticks, ticks + [end])]
        measurements[name] = dict(return_ms=round((returned-start)*1000, 1),
                                  total_ms=round((end-start)*1000, 1),
                                  max_gap_ms=round(max(gaps)*1000, 1), ticks=len(ticks))
        assert pane.list.count() == 100
        assert all(not pane.list.item(i).icon().isNull() for i in range(100))
        assert time.monotonic() - whole < 60
    ticks.clear()
    start = time.monotonic()
    fresh = MainWindow()  # actual construction against the populated library
    returned = time.monotonic()
    try:
        settle(qapp, fresh.recent, seconds=30)
        end = time.monotonic()
        gaps = [b - a for a, b in zip([start] + ticks, ticks + [end])]
        measurements['startup'] = dict(return_ms=round((returned-start)*1000, 1),
                                       total_ms=round((end-start)*1000, 1),
                                       max_gap_ms=round(max(gaps)*1000, 1), ticks=len(ticks))
        assert fresh.recent.list.count() == 100
        assert all(not fresh.recent.list.item(i).icon().isNull() for i in range(100))
    finally:
        fresh._autosave_timer.stop()
        fresh._auto_copy_timer.stop()
        fresh.recent.cancel_find()
        fresh.hide()
        fresh.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        timer.stop()
    measurements['find_while_editing_type_ms'] = find_while_editing(w, qapp, monkeypatch, paths[-1])
    assert time.monotonic() - whole < 60
    print('RECENT_BENCH', platform.platform(), 'Qt', qapp.platformName(),
          '100 paired 3840x2160 captures', measurements, flush=True)


def captures(w, count=2):
    start = QDateTime.fromString('2020-01-01T00:00:00.000', Qt.ISODateWithMs)
    paths = [w.recent_store.file(picture(48, 32), start.addSecs(i), keep=100)
             for i in range(count)]
    w.recent.refresh()
    return paths


def focus_list(w, qapp):
    w.show()
    w.activateWindow()
    w.recent.list.setCurrentRow(0)
    w.recent.list.setFocus()
    qapp.processEvents()
    assert w.recent.list.hasFocus()


def test_delete_in_list_spares_selected_marks_and_capture(window, qapp):
    from PySide6.QtTest import QTest
    from annotshot.items import RectItem
    w = window
    paths = captures(w)
    w._bind(Document(picture()))
    mark = RectItem()
    w.doc.add_items([mark])
    w.doc.select_only([mark])
    before = w.doc.undo_stack.index()
    focus_list(w, qapp)
    QTest.keyClick(w.recent.list, Qt.Key_Delete)
    assert w.doc.selected() == [mark]
    assert w.doc.undo_stack.index() == before
    assert all(p.exists() for p in paths)
    w.view.setFocus()
    QTest.keyClick(w.view, Qt.Key_Delete)
    assert mark not in w.doc.annotation_items(), 'canvas Delete was not active in the setup'


@pytest.mark.parametrize('road', ['return', 'enter', 'menu'])
@pytest.mark.parametrize('outcome', ['open', 'current', 'refuse'])
def test_open_roads_hand_canvas_focus_only_after_success(window, qapp, monkeypatch, road, outcome):
    from PySide6.QtTest import QTest
    w = window
    paths = captures(w)
    assert w.open_recent(str(paths[0]))
    target = paths[0] if outcome == 'current' else paths[1]
    row = w.recent.paths().index(str(target))
    focus_list(w, qapp)
    w.recent.list.setCurrentRow(row)
    before = w.doc
    if outcome == 'refuse':
        monkeypatch.setattr(w, 'maybe_discard', lambda: False)
    requested = []
    w.recent.openRequested.connect(requested.append)
    if road == 'menu':
        menu = w.recent.menu_for(w.recent.list.item(row))
        menu.actions()[0].trigger()
        menu.deleteLater()
    else:
        QTest.keyClick(w.recent.list, Qt.Key_Return if road == 'return' else Qt.Key_Enter)
    qapp.processEvents()
    assert requested == [str(target)]
    assert w.view.hasFocus() == (outcome != 'refuse')
    if outcome in ('refuse', 'current'):
        assert w.doc is before
    else:
        assert w.recent.is_document_path(target)


@pytest.mark.parametrize('count', [1, 3])
@pytest.mark.parametrize('filtered', [False, True])
def test_clear_question_count_scope_and_cancel(window, monkeypatch, count, filtered):
    w = window
    paths = captures(w, count)
    if filtered:
        w.recent.find.setText('no match')
    asked = []
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: asked.append(a) or QMessageBox.Cancel)
    assert not w.recent.clear()
    text = asked[0][2]
    assert ('1 capture' if count == 1 else 'all 3 captures') in text
    assert ('outside the results' in text) == filtered
    assert '1 captures' not in text
    assert asked[0][4] == QMessageBox.Cancel
    assert all(p.exists() for p in paths)


@pytest.mark.parametrize('edit_when', ['before', 'during', 'autosave-during'])
def test_clear_protects_debounced_and_changed_edits(window, qapp, monkeypatch, edit_when):
    from annotshot.items import TextBoxItem
    w = window
    path, other = captures(w)
    assert w.open_recent(str(path))
    doc = w.doc
    failures = []
    w.recent.filingFailed.connect(failures.append)
    def edit():
        item = TextBoxItem()
        item.props['text'] = 'private words awaiting autosave'
        item._props_changed()
        doc.add_items([item])
        w._autosave_timer.stop()
    if edit_when != 'during':
        edit()
    def confirm(*args):
        if edit_when == 'during':
            edit()
        if edit_when == 'autosave-during':
            assert w.autosave_now()
            assert recent.writer().waitForDone(5000)
            qapp.processEvents()
        return QMessageBox.Yes
    monkeypatch.setattr(QMessageBox, 'question', confirm)
    assert not w.recent.clear()
    assert path.exists() and not other.exists() and w.doc is doc
    assert doc.annotation_items()[0].props['text'] == 'private words awaiting autosave'
    assert failures and failures[-1].startswith('Clear recent captures could not finish.')
    assert 'Could not keep the capture' not in failures[-1]
    assert 'Removed 1 capture' in failures[-1] and '1 capture remains' in failures[-1]
    if edit_when != 'autosave-during':
        assert w.autosave_now()
        assert recent.writer().waitForDone(5000)
        qapp.processEvents()
    saved = recent.load_edit(path)
    assert saved.annotation_items()[0].props['text'] == 'private words awaiting autosave'


def test_clear_reports_expiry_and_unconfirmed_arrival(window, monkeypatch):
    w = window
    path, other = captures(w)
    notices, failures, deleted = [], [], []
    w.recent.removalNotice.connect(notices.append)
    w.recent.filingFailed.connect(failures.append)
    w.recent.deleted.connect(deleted.append)
    arrival = []
    def confirm(*args):
        w.recent_store.delete(path)
        arrival.append(w.recent_store.file(picture(48, 32), keep=100))
        return QMessageBox.Yes
    monkeypatch.setattr(QMessageBox, 'question', confirm)
    assert w.recent.clear()
    assert not failures
    assert 'Removed 1 capture' in notices[-1]
    assert '1 capture was already gone' in notices[-1]
    assert '1 capture remains' in notices[-1]
    assert 'kept' not in notices[-1]
    assert set(deleted[-1]) == {str(path), str(other)}
    assert arrival[0].exists()


def test_delete_menu_never_authorizes_a_replacement(window):
    w = window
    path = captures(w, 1)[0]
    menu = w.recent.menu_for(w.recent.list.item(0))
    failures = []
    w.recent.filingFailed.connect(failures.append)
    path.unlink()
    replacement = png_bytes(picture(48, 32, '#00ff00'))
    path.write_bytes(replacement)
    menu.actions()[4].trigger()
    assert path.read_bytes() == replacement
    assert failures and failures[-1].startswith('Delete could not finish.')
    assert 'Removed 0 captures' in failures[-1] and '1 capture remains' in failures[-1]
    assert 'Could not keep the capture' not in failures[-1]
    menu.deleteLater()


def test_delete_reports_already_absent_menu_target(window):
    w = window
    path = captures(w, 1)[0]
    menu = w.recent.menu_for(w.recent.list.item(0))
    w.recent_store.delete(path)
    notices = []
    w.recent.removalNotice.connect(notices.append)
    menu.actions()[4].trigger()
    assert 'Removed 0 captures' in notices[-1] and 'already gone' in notices[-1]
    menu.deleteLater()


def test_quit_drains_reader_still_inside_file(window, qapp, monkeypatch):
    import threading
    from PySide6.QtGui import QCloseEvent
    w = window
    captures(w, 1)
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    def reader(query, cancel):
        entered.set()
        assert release.wait(3)
        assert cancel.is_set()
        finished.set()
        return [], 0
    monkeypatch.setattr(w.recent_store, 'find_annotations', reader)
    w.recent.find.setText('needle')
    deadline = time.monotonic() + 2
    while not entered.is_set():
        qapp.processEvents()
        assert time.monotonic() < deadline
    monkeypatch.setattr(w, 'can_hide_on_close', lambda: False)
    releaser = threading.Timer(.08, release.set)
    releaser.start()
    try:
        event = QCloseEvent()
        w.closeEvent(event)
        assert event.isAccepted() and finished.is_set()
        assert w.recent._find_pool.activeThreadCount() == 0
    finally:
        release.set()
        releaser.join(1)


def test_quit_timeout_keeps_window_and_hotkey_usable(window, monkeypatch):
    from PySide6.QtGui import QCloseEvent
    w = window
    calls = []
    monkeypatch.setattr(w, 'can_hide_on_close', lambda: False)
    monkeypatch.setattr(w.recent._find_pool, 'waitForDone', lambda ms: calls.append(ms) or False)
    monkeypatch.setattr(w.hotkey, 'clear', lambda: pytest.fail('hotkey retired before Find stopped'))
    event = QCloseEvent()
    w.closeEvent(event)
    assert not event.isAccepted() and not w._quitting
    assert calls == [5000]
    assert 'Find is still stopping' in w.statusBar().currentMessage()
    # Undo the fault before this fixture's bounded teardown drain.
    monkeypatch.undo()


def test_large_display_yields_and_drops_superseded_queue(window, qapp, monkeypatch):
    w = window
    paths = captures(w, 30)
    pane = w.recent
    pane._thumbs.clear()
    drawn = []
    original = recent.thumbnail
    monkeypatch.setattr(recent, 'thumbnail', lambda p, *a, **k: drawn.append(p) or original(p, *a, **k))
    pane.refresh()
    assert pane.list.count() == 30 and not drawn
    assert len(pane._preview_queue) == 30
    # Find cancels all deferred ordinary tiles before they can draw.
    pane.find.setText('needle')
    settle(qapp, pane)
    assert not drawn and pane.paths() == []
    pane.find.clear()
    pane.retheme()
    assert len(pane._preview_queue) == 30
    settle(qapp, pane)
    assert len(drawn) == 30
    assert set(drawn) == set(paths)
    assert all(not pane.list.item(i).icon().isNull() for i in range(30))


def test_deferred_tile_rejects_same_mtime_replacement(window, qapp):
    w = window
    paths = captures(w, 30)
    pane = w.recent
    pane._thumbs.clear()
    pane.refresh()
    target = paths[-1]
    before = target.stat()
    target.unlink()
    target.write_bytes(png_bytes(picture(48, 32, '#00ff00')))
    os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
    settle(qapp, pane)
    assert str(target) not in pane.paths()
    pane.refresh()
    settle(qapp, pane)
    assert str(target) in pane.paths()


def find_while_editing(w, qapp, monkeypatch, path):
    """Hold one real metadata stream while typing and starting autosave.

    On Windows this holds the production read lease across the edit. No
    native call is faked here; the same check is reproducible on that host.
    """
    import threading
    from PySide6.QtTest import QTest
    assert w.open_recent(str(path))
    w.show()
    w.activateWindow()
    item = w.doc.annotation_items()[0]
    item.start_edit()
    w.view.setFocus()
    qapp.processEvents()
    entered, release = threading.Event(), threading.Event()
    read = recent._annotation_metadata
    def held(source):
        entered.set()
        assert release.wait(3), 'metadata fixture not released within 3 s'
        return read(source)
    monkeypatch.setattr(recent, '_annotation_metadata', held)
    w.recent.find.setText('needle')
    deadline = time.monotonic() + 2
    while not entered.is_set():
        qapp.processEvents()
        assert time.monotonic() < deadline
    assert w.recent.find_pending()
    # Release from a separate thread even if Windows admission needs the
    # held read lease. Typing starts under Find; the fixture cannot strand
    # the UI while it waits for that admission.
    releaser = threading.Timer(.1, release.set)
    releaser.start()
    try:
        before = item.editor.toPlainText()
        start = time.monotonic()
        QTest.keyClicks(w.view.viewport(), ' private edit')
        typed_ms = (time.monotonic() - start) * 1000
        words = item.editor.toPlainText()
        assert 'private edit' in words and words != before
        assert w.doc.editing_item is item
        assert w.autosave_now(end_edit=True)
        assert recent.writer().waitForDone(5000)
    finally:
        release.set()
        releaser.join(1)
    settle(qapp, w.recent, seconds=15)
    if getattr(w.doc.last_write, 'error', None):
        # A busy writer may report a bounded refusal; the live scene must
        # retain its words and an explicit retry must publish them safely.
        assert w.doc.annotation_items()[0].props['text'] == words
        assert w.autosave_now()
        assert recent.writer().waitForDone(5000)
        settle(qapp, w.recent, seconds=15)
    assert not getattr(w.doc.last_write, 'error', None)
    assert recent.load_edit(path).annotation_items()[0].props['text'] == words
    return round(typed_ms, 1)


def test_find_while_editing_preserves_and_publishes_words(window, qapp, monkeypatch):
    from annotshot.items import TextBoxItem
    path = captures(window, 1)[0]
    doc = Document(picture(48, 32))
    item = TextBoxItem()
    item.props['text'] = 'needle'
    item._props_changed()
    doc.add_items([item])
    doc.save(str(path.with_suffix('.annotshot')))
    find_while_editing(window, qapp, monkeypatch, path)


@pytest.mark.parametrize('marker', ['present', 'creation-failed'])
def test_store_removal_cannot_consume_unsaved_admission(tmp_path, qapp, monkeypatch, backend, marker):
    folder = tmp_path / 'Recent'
    store = recent.RecentStore(lambda: folder)
    path = store.file(picture(24, 16), keep=100)
    snapshot = store.library_snapshot()
    if marker == 'creation-failed':
        create = recent._owned_marker
        def deny(root, name):
            if '.pending-' in name:
                raise PermissionError('generated marker refusal')
            return create(root, name)
        monkeypatch.setattr(recent, '_owned_marker', deny)
    hold = recent.pending_edit(path)
    try:
        with pytest.raises(OSError) as failure:
            store.clear(snapshot)
        assert failure.value.removed == []
        assert failure.value.removed.remaining_count == 1
        assert path.exists()
    finally:
        recent.finish_edits(path, [hold], abandon=True)
    assert store.delete(path)
    if backend is not None:
        assert not backend.handles


def test_partial_clear_counts_actual_absence_and_retained_work(window, monkeypatch):
    w = window
    first, second = captures(w)
    rename = recent._rename_noreplace
    def denied(source, name, destination, target):
        if name == first.name:
            raise PermissionError('generated removal refusal')
        return rename(source, name, destination, target)
    monkeypatch.setattr(recent, '_rename_noreplace', denied)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Yes)
    failures, released = [], []
    w.recent.filingFailed.connect(failures.append)
    w.recent.deleted.connect(released.append)
    assert not w.recent.clear()
    assert first.exists() and not second.exists()
    assert released == [[str(second)]]
    assert 'Removed 1 capture' in failures[-1] and '1 capture remains' in failures[-1]
    assert 'generated removal refusal' in failures[-1]


def test_clear_reports_cleanup_failure_without_claiming_capture_kept(window, monkeypatch, backend):
    w = window
    path = captures(w, 1)[0]
    owner = root_class()
    unlink = owner.unlink
    receipt = recent._receipt_name(path)
    faults = []
    def denied(root, name, *args):
        if name == receipt:
            faults.append(name)
            raise PermissionError('generated receipt cleanup refusal')
        return unlink(root, name, *args)
    monkeypatch.setattr(owner, 'unlink', denied)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Yes)
    failures, released = [], []
    w.recent.filingFailed.connect(failures.append)
    w.recent.deleted.connect(released.append)
    assert not w.recent.clear()
    assert faults == [receipt], 'receipt cleanup fault did not run'
    assert not path.exists() and released == [[str(path)]]
    assert 'no longer present' in failures[-1]
    assert 'generated receipt cleanup refusal' in failures[-1]
    assert 'kept' not in failures[-1]
    assert (w.recent_store.folder / receipt).is_file()
    if backend:
        assert not backend.handles


def test_sliced_display_on_store_backend(tmp_path, qapp, backend):
    folder = tmp_path / 'Recent'
    store = recent.RecentStore(lambda: folder)
    for index in range(30):
        store.file(picture(24, 16), keep=100)
    pane = recent.RecentPane(store)
    try:
        assert len(pane._preview_queue) == 30
        settle(qapp, pane)
        assert pane.list.count() == len(pane._thumbs) == 30
        assert all(not pane.list.item(i).icon().isNull() for i in range(30))
    finally:
        pane.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if backend is not None:
        assert not backend.handles


def test_sliced_display_refuses_replaced_root(window, qapp, monkeypatch):
    w = window
    captures(w, 30)
    pane = w.recent
    pane._thumbs.clear()
    pane.refresh()
    root = w.recent_store.folder
    root.rename(root.with_name('old-private-fixtures'))
    root.mkdir()
    drawn = []
    monkeypatch.setattr(recent, 'thumbnail', lambda *a, **k: drawn.append(a[0]) or pytest.fail('replaced root decoded'))
    settle(qapp, pane)
    assert not drawn and not pane.paths()


def test_clear_counts_removed_revision_but_preserves_racing_arrival(window, monkeypatch):
    w = window
    path = captures(w, 1)[0]
    remove = w.recent_store.delete
    arrival = png_bytes(picture(48, 32, '#00ff00'))
    def replace_after_delete(*args, **kwargs):
        result = remove(*args, **kwargs)
        path.write_bytes(arrival)
        return result
    monkeypatch.setattr(w.recent_store, 'delete', replace_after_delete)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Yes)
    failures, released = [], []
    w.recent.filingFailed.connect(failures.append)
    w.recent.deleted.connect(released.append)
    assert not w.recent.clear()
    assert path.read_bytes() == arrival and released == [[]]
    assert 'Removed 1 capture' in failures[-1] and '1 capture remains' in failures[-1]
    assert 'appeared again' in failures[-1]


def test_delete_stale_tile_refuses_replacement_before_menu_opens(window):
    w = window
    path = captures(w, 1)[0]
    replacement = png_bytes(picture(48, 32, '#00ff00'))
    path.unlink()
    path.write_bytes(replacement)
    failures = []
    w.recent.filingFailed.connect(failures.append)
    menu = w.recent.menu_for(w.recent.list.item(0))
    menu.actions()[4].trigger()
    menu.deleteLater()
    assert path.read_bytes() == replacement
    assert failures and 'changed since it was displayed' in failures[-1]


def test_delete_after_autosave_uses_updated_tile_revision(window, qapp):
    from annotshot.items import TextBoxItem
    w = window
    path = captures(w, 1)[0]
    assert w.open_recent(str(path))
    w.doc.add_items([TextBoxItem()])
    assert w.autosave_now()
    assert recent.writer().waitForDone(5000)
    qapp.processEvents()
    failures = []
    w.recent.filingFailed.connect(failures.append)
    menu = w.recent.menu_for(w.recent.list.item(0))
    menu.actions()[4].trigger()
    menu.deleteLater()
    assert not failures
    assert not path.exists() and not path.with_suffix('.annotshot').exists()


@pytest.mark.parametrize('road', ['delete', 'clear'])
@pytest.mark.parametrize('fault', [None, 'removal', 'cleanup'])
@pytest.mark.parametrize('kind', ['legacy-capture.tmp', 'editable.tmp'])
def test_confirmed_removal_separates_retention_from_failure(
        window, monkeypatch, backend, road, fault, kind):
    w = window
    first, second = captures(w)
    stage = strand_work(w.recent_store.folder, kind)
    original = work_versions(stage)
    faults = []
    if fault == 'removal':
        rename = recent._rename_noreplace
        def denied(source, name, destination, target):
            if name == first.name:
                faults.append(name)
                raise PermissionError('generated removal refusal')
            return rename(source, name, destination, target)
        monkeypatch.setattr(recent, '_rename_noreplace', denied)
    elif fault == 'cleanup':
        owner = root_class()
        unlink = owner.unlink
        def denied(root, name, *args):
            if name == recent._receipt_name(first):
                faults.append(name)
                raise PermissionError('generated receipt cleanup refusal')
            return unlink(root, name, *args)
        monkeypatch.setattr(owner, 'unlink', denied)
    notices, failures, released = [], [], []
    w.recent.removalNotice.connect(notices.append)
    w.recent.filingFailed.connect(failures.append)
    w.recent.deleted.connect(released.append)
    if road == 'delete':
        menu = w.recent.menu_for(w.recent.list.item(w.recent.paths().index(str(first))))
        menu.actions()[4].trigger()
        menu.deleteLater()
    else:
        monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Yes)
        assert w.recent.clear() == (fault is None)
    text = (failures if fault else notices)[-1]
    assert bool(failures) == bool(fault) and bool(notices) == (fault is None)
    assert str(stage) in text and 'may keep more pictures than your limit' in text
    assert w.statusBar().currentMessage() == text
    removed = (1 if road == 'delete' else 2) - (1 if fault else 0)
    assert f'Removed {removed} capture' in text
    remaining = (road == 'delete') + (fault == 'removal')
    if remaining:
        assert f'{remaining} capture' + (' remains.' if remaining == 1 else 's remain.') in text
    else:
        assert 'remains.' not in text and 'remain.' not in text
    assert first.exists() == (fault == 'removal')
    assert second.exists() == (road == 'delete')
    assert len(released[-1]) == (1 if road == 'delete' else 2) - (fault == 'removal')
    if fault:
        assert faults == [first.name if fault == 'removal' else recent._receipt_name(first)], 'removal fault did not run'
        assert ('generated removal refusal' if fault == 'removal'
                else 'generated receipt cleanup refusal') in text
    assert work_versions(stage) == original
    if backend:
        assert not backend.handles


def test_clear_reports_work_stranded_during_confirmation(window, monkeypatch, backend):
    w = window
    paths = captures(w)
    stranded = []
    def confirm(*args):
        stage = strand_work(w.recent_store.folder, 'torn-record')
        stranded.append((stage, work_versions(stage)))
        return QMessageBox.Yes
    monkeypatch.setattr(QMessageBox, 'question', confirm)
    notices, failures = [], []
    w.recent.removalNotice.connect(notices.append)
    w.recent.filingFailed.connect(failures.append)
    assert w.recent.clear()
    assert not failures and len(notices) == 1
    assert 'Removed 2 captures' in notices[0] and str(stranded[0][0]) in notices[0]
    assert w.statusBar().currentMessage() == notices[0]
    assert all(not path.exists() for path in paths)
    assert work_versions(stranded[0][0]) == stranded[0][1]
    if backend:
        assert not backend.handles


@pytest.mark.parametrize('road', ['delete', 'clear'])
def test_stale_pending_marker_is_named_and_still_protects(window, monkeypatch, backend, road):
    w = window
    first, second = captures(w)
    marker = first.with_name(first.stem + '.pending-' + '9' * 32)
    marker.write_bytes(b'')
    original = first.read_bytes()
    failures = []
    w.recent.filingFailed.connect(failures.append)
    if road == 'delete':
        w.recent.delete(str(first))
    else:
        monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Yes)
        assert not w.recent.clear()
    assert 'capture may have unsaved edits' in failures[-1] and str(marker) in failures[-1]
    assert w.statusBar().currentMessage() == failures[-1]
    assert marker.read_bytes() == b'' and first.read_bytes() == original
    assert second.exists() == (road == 'delete')
    assert w.recent_store.prune(keep=1) == []
    assert first.read_bytes() == original
    if backend:
        assert not backend.handles
