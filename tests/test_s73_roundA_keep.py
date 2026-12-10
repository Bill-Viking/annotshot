"""Keep edits: real entry points, private files, no displayed windows.

The suite's conftest owns Qt's test platform. Dialogs and capture are seams;
the document, writer, store, undo stack and settings are production objects.
"""
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QMessageBox

from annotshot import mainwindow as mw, recent, scene
from annotshot.capture import CaptureResult
from annotshot.items import RectItem
from annotshot.scene import Document


@pytest.fixture
def window(qapp, monkeypatch):
    from annotshot.app import make_app
    make_app()
    w = mw.MainWindow()
    w.settings.setValue('capture/copy', False)
    w.settings.setValue('capture/minimize', False)
    w.set_capture_count(10)
    w.warnings = []
    monkeypatch.setattr(w, '_warn', w.warnings.append)
    monkeypatch.setattr(w, '_show_again', lambda: None)
    monkeypatch.setattr(w, 'fit_to_picture', lambda: None)
    monkeypatch.setattr(w, '_may_record_screen', lambda: True)
    monkeypatch.setattr(w, 'can_hide_on_close', lambda: True)
    yield w
    w._autosave_timer.stop()
    w._auto_copy_timer.stop()
    assert recent.writer().waitForDone(5000)
    assert QThreadPool.globalInstance().waitForDone(5000)
    # Do not send a close event from teardown (it is a tested entry point).
    for doc, holds in list(w._pending_edits.items()):
        recent.finish_edits(doc.path, holds, abandon=True)
    for (doc, gen, path), holds in list(w._edit_jobs.items()):
        recent.finish_edits(path, holds, abandon=True)
    w.deleteLater()
    QCoreApplication.sendPostedEvents(w, QEvent.DeferredDelete)


def mark(doc, x=10):
    item = RectItem()
    item.set_geom((x, 10, 60, 40))
    item.props.update(fill_color='#EE2030', stroke_color='#EE2030')
    doc.add_items([item])
    doc.select_only([item])
    return item


def bound(w, white, tmp_path, where='recent'):
    if where == 'recent':
        png = w.recent_store.file(white)
        doc = recent.load_edit(png)
    else:
        doc = Document(white)
        doc.save(tmp_path / 'original.annotshot')
    w._bind(doc)
    mark(doc)
    w._autosave_timer.stop()
    return doc


def state(doc):
    stack = doc.undo_stack
    return (doc.to_dict(), doc.selected(), stack.index(), stack.count(),
            stack.isClean(), stack.needs_save())


def picker(monkeypatch, *answers):
    calls = []
    iterator = iter(answers)
    def choose(*args, **kwargs):
        calls.append((args, kwargs))
        path, kind = next(iterator, ('', 0))
        return str(path), mw.SAVE_TYPES[kind][0]
    monkeypatch.setattr(mw.QFileDialog, 'getSaveFileName', choose)
    return calls


def failed_writer(monkeypatch):
    writes = []
    def fail(path, *args):
        writes.append(str(path))
        raise OSError('edit disk denied')
    monkeypatch.setattr(scene, 'write_project', fail)
    return writes


def wait():
    assert recent.writer().waitForDone(5000)


def route(w, name, target, monkeypatch):
    if name == 'capture':
        # Queue the capture boundary but never launch an overlay.
        monkeypatch.setattr(mw.QTimer, 'singleShot', lambda *args: None)
        w.capture()
    elif name == 'clear':
        w.clear_picture()
    elif name == 'recent':
        w.open_recent(str(target))
    elif name == 'open':
        w.open_path(str(target))
    elif name == 'picker':
        monkeypatch.setattr(mw.QFileDialog, 'getOpenFileName', lambda *a: (str(target), ''))
        w.open_project()
    elif name == 'hide':
        w.closeEvent(QCloseEvent())
    elif name == 'quit':
        # close() need not show a window to exercise the production quit guard.
        w.quit_app()


@pytest.mark.parametrize('kind', [0, 6])
@pytest.mark.parametrize('root_error', ['denied', 'linked'])
def test_1770_editor_external_save_ignores_unreadable_recent(
        window, white, monkeypatch, tmp_path, kind, root_error):
    w = window
    w._bind(Document(white))
    mark(w.doc)
    def unavailable():
        raise PermissionError('Recent listing denied' if root_error == 'denied'
                              else 'Recent must be an ordinary folder')
    monkeypatch.setattr(w.recent_store, 'source_entries', unavailable)
    out = tmp_path / ('external.png' if kind == 0 else 'external.annotshot')
    calls = picker(monkeypatch, (out, kind))
    assert w.save_as(), 'external editor Save must not depend on listing Recent'
    assert len(calls) == 1 and out.is_file() and not w.warnings
    if kind == 6:
        assert len(Document.load(out).annotation_items()) == 1
    else:
        assert (scene.QImage(str(out)).convertToFormat(scene.QImage.Format_ARGB32)
                == w.doc.render_image().convertToFormat(scene.QImage.Format_ARGB32))
    assert w.settings.value('last_dir/save') == str(tmp_path)
    assert w.settings.value('last_filter/save') == mw.SAVE_TYPES[kind][0]


@pytest.mark.parametrize('alias', ['inside', 'inward', 'outward'])
def test_1770_editor_rejects_recent_destinations_even_when_listing_denied(
        window, white, monkeypatch, tmp_path, alias):
    w = window
    w._bind(Document(white))
    folder = w.recent_store.folder
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / 'unsafe.png'
    # Portable realpath doubles: no Windows symlink privilege is needed.
    real_resolve = Path.resolve
    if alias == 'inward':
        target = tmp_path / 'alias' / 'unsafe.png'
        monkeypatch.setattr(Path, 'resolve', lambda p, *a, **k:
            folder / p.name if p == target else folder if p == target.parent
            else real_resolve(p, *a, **k))
    elif alias == 'outward':
        monkeypatch.setattr(Path, 'resolve', lambda p, *a, **k:
            tmp_path / 'outside.png' if p == target else real_resolve(p, *a, **k))
    monkeypatch.setattr(w.recent_store, 'source_entries',
                        lambda: (_ for _ in ()).throw(PermissionError('listing denied')))
    calls = picker(monkeypatch, (target, 0), ('', 0))
    assert not w.save_as()
    assert len(w.warnings) == 1 and w.warnings[0].startswith('Recent is where')
    assert len(calls) == 2 and not target.exists()
    assert w.settings.value('last_dir/save') is None


def test_1770_failed_real_export_preserves_bytes_and_settings(window, white, monkeypatch, tmp_path):
    w = window
    w._bind(Document(white))
    mark(w.doc)
    w.settings.setValue('last_dir/save', str(tmp_path))
    w.settings.setValue('last_filter/save', mw.SAVE_TYPES[1][0])
    target = tmp_path / 'old.png'
    target.write_bytes(b'old bytes')
    monkeypatch.setattr(w.recent_store, 'source_entries',
                        lambda: (_ for _ in ()).throw(PermissionError('listing denied')))
    real_write = mw._write_safely
    entered = []
    def fail(write, path):
        def partial(stream):
            entered.append(str(path))
            stream.write(b'partial')
            raise OSError('disk denied')
        return real_write(partial, path)
    monkeypatch.setattr(mw, '_write_safely', fail)
    picker(monkeypatch, (target, 0))
    assert not w.save_as()
    assert entered == [str(target)], 'must reach the actual atomic writer'
    assert target.read_bytes() == b'old bytes'
    assert w.settings.value('last_dir/save') == str(tmp_path)
    assert w.settings.value('last_filter/save') == mw.SAVE_TYPES[1][0]


@pytest.mark.parametrize('companion', [False, True])
@pytest.mark.parametrize('alias', [False, True])
def test_1771_thumbnail_protects_open_external_with_truthful_warning(
        window, white, monkeypatch, tmp_path, companion, alias):
    w = window
    b = w.recent_store.file(white)
    doc = bound(w, white, tmp_path, 'external')
    png = Path(doc.path).with_suffix('.png')
    assert white.save(str(png), 'PNG')
    target = png if companion else Path(doc.path)
    original = target
    if alias:
        target = tmp_path / ('alias' + original.suffix)
        same = w._same_file
        monkeypatch.setattr(w, '_same_file', lambda a, b:
            same(original if str(a) == str(target) else a, b))
    before, data = state(doc), original.read_bytes()
    calls = picker(monkeypatch, (target, 0 if companion else 6), ('', 0))
    monkeypatch.setattr(w, '_ask_replace', lambda *a: pytest.fail('must not ask to replace open A'))
    assert not w.save_recent(str(b))
    assert w.warnings == ['That file is the picture you have open. Choose another name or folder.']
    assert len(calls) == 2 and calls[1][0][2] == str(target)
    assert state(doc) == before and original.read_bytes() == data
    assert w.settings.value('last_dir/save') is None


@pytest.mark.parametrize('when', ['before', 'during'])
def test_1772_thumbnail_listing_failure_warns_once_without_reoffer(
        window, white, monkeypatch, tmp_path, when):
    w = window
    b = w.recent_store.file(white)
    calls, writes, remembers = [], [], []
    def fail():
        raise PermissionError('Recent listing denied')
    def choose(*a, **k):
        calls.append(a)
        monkeypatch.setattr(w.recent_store, 'source_entries', fail)
        return str(tmp_path / 'out.png'), mw.SAVE_TYPES[0][0]
    monkeypatch.setattr(mw.QFileDialog, 'getSaveFileName', choose)
    monkeypatch.setattr(w, '_save_picture', lambda *a: writes.append(a))
    monkeypatch.setattr(w, '_remember', lambda *a: remembers.append(a))
    if when == 'before':
        monkeypatch.setattr(w.recent_store, 'source_entries', fail)
    # A baseline that re-offers forever is bounded by the second picker call.
    reoffers = []
    def bounded_choose(*a, **k):
        if calls:
            reoffers.append(a)
            return '', ''
        return choose(*a, **k)
    monkeypatch.setattr(mw.QFileDialog, 'getSaveFileName', bounded_choose)
    assert not w.save_recent(str(b))
    assert len(w.warnings) == 1 and 'Recent' in w.warnings[0] and 'Recent listing denied' in w.warnings[0]
    assert len(calls) == (0 if when == 'before' else 1)
    assert not reoffers
    assert not writes and not remembers


@pytest.mark.parametrize('copy', [False, True])
def test_1774_failed_capture_lineage_releases_only_own_reservation(
        window, white, monkeypatch, copy):
    w = window
    peer = recent.RecentStore(lambda: w.recent_store.folder)
    other = peer.reserve()
    reserved, filers, copies = [], [], []
    reserve = w.recent_store.reserve
    def own_reserve():
        path = reserve()
        reserved.append(path)
        return path
    monkeypatch.setattr(w.recent_store, 'reserve', own_reserve)
    monkeypatch.setattr(recent, 'capture_source', lambda *a:
                        (_ for _ in ()).throw(OSError('lineage denied')))
    monkeypatch.setattr(w.recent, 'file_capture', lambda *a, **k: filers.append(k))
    monkeypatch.setattr(w, '_copy_picture', lambda *a, **k: copies.append(True))
    w.settings.setValue('capture/copy', copy)
    w._capture_done(CaptureResult(white))
    try:
        assert not filers, 'a rejected reservation must not reach the filer'
        assert w.doc.path is None and w.doc.base == white
        assert str(reserved[0]) not in recent._RESERVED
        assert not reserved[0].exists()
        assert not list(reserved[0].parent.glob('.' + reserved[0].name + '.reserve'))
        assert not list(reserved[0].parent.glob(reserved[0].stem + '*.json'))
        assert str(other) in recent._RESERVED
        assert bool(copies) == copy and w.quick_copy() == copy
        mark(w.doc)
        assert w.doc.undo_stack.canUndo()
    finally:
        peer.release(other)


@pytest.mark.parametrize('entry', ['deleted', 'expired', 'filing'])
@pytest.mark.parametrize('protection', ['marker', 'claim'])
def test_1775_proven_absence_releases_pending_marker_and_handle(
        window, white, monkeypatch, tmp_path, entry, protection):
    w = window
    if protection == 'claim':
        root = recent._WindowsRoot if recent._HOST_WINDOWS else recent._Root
        create = root.create
        def denied_marker(self, name, *a, **k):
            if '.pending-' in name:
                raise PermissionError('marker denied')
            return create(self, name, *a, **k)
        monkeypatch.setattr(root, 'create', denied_marker)
    doc = bound(w, white, tmp_path)
    path, hold = doc.path, w._pending_edits[doc][0]
    before = state(doc)
    marker = hold.folder / (hold.marker or hold.claim.name)
    # The public operation's notification arrives with this exact pair absent.
    recent.png_for(path).unlink()
    if entry == 'deleted':
        w._recent_deleted([recent.png_for(path)])
    elif entry == 'expired':
        w._recent_filed('another.png')
    else:
        w._filing_failed('trim failed')
    assert doc not in w._pending_edits, 'detach must relinquish the admitted hold'
    assert not marker.exists() and hold.fd is None and hold.users == 0
    assert doc.path is None
    if entry != 'deleted':
        assert w.doc is doc and state(doc) == before
        monkeypatch.setattr(w, '_ask_failed_write', lambda why: 'cancel')
        monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Cancel)
        w.clear_picture()
        assert w.doc is doc, 'expiry detaches the path, but does not discard unsaved marks'


@pytest.mark.parametrize('notice', ['deleted', 'expired', 'filing'])
@pytest.mark.parametrize('evidence', ['denied', 'case-survivor'])
def test_1775_unknown_or_case_only_survivor_keeps_binding(
        window, white, monkeypatch, tmp_path, notice, evidence):
    w = window
    doc = bound(w, white, tmp_path)
    path, hold = doc.path, w._pending_edits[doc][0]
    if evidence == 'denied':
        monkeypatch.setattr(w.recent_store, 'library_snapshot', lambda:
            (_ for _ in ()).throw(PermissionError('listing denied')))
        # exists() can swallow a permission error: it is not absence evidence.
        monkeypatch.setattr(Path, 'is_file', lambda p: False)
        monkeypatch.setattr(Path, 'exists', lambda p: False)
    else:
        survivor = Path(path).with_name(Path(path).stem.swapcase() + '.PNG')
        monkeypatch.setattr(w.recent_store, 'library_snapshot', lambda:
            SimpleNamespace(captures=[SimpleNamespace(path=survivor)]))
        monkeypatch.setattr(Path, 'is_file', lambda p: False)
        monkeypatch.setattr(Path, 'exists', lambda p: False)
    if notice == 'deleted':
        w._recent_deleted([recent.png_for(path)])
    elif notice == 'expired':
        w._recent_filed()
    else:
        w._filing_failed('trim denied')
    assert w.doc is doc and doc.path == path
    assert w._pending_edits[doc] == [hold] and hold.fd is not None


ROUTES = ['capture', 'clear', 'recent', 'open', 'picker', 'hide', 'quit']


@pytest.mark.parametrize('name', ROUTES)
@pytest.mark.parametrize('delivered', [False, True])
def test_1787_failed_last_write_cancel_keeps_marks_undo_and_scene(
        window, white, monkeypatch, tmp_path, qapp, name, delivered):
    w = window
    target = w.recent_store.file(white) if name == 'recent' else tmp_path / 'next.annotshot'
    if name != 'recent':
        Document(white).save(target)
    doc = bound(w, white, tmp_path)
    before = state(doc)
    writes = failed_writer(monkeypatch)
    assert w.autosave_now()
    wait()
    if delivered:
        qapp.processEvents()
    asked, hidden = [], []
    monkeypatch.setattr(w, '_ask_failed_write', lambda why: asked.append(why) or 'cancel')
    monkeypatch.setattr(w, 'hide', lambda: hidden.append(True))
    route(w, name, target, monkeypatch)
    assert asked == ['edit disk denied'], 'every replacement must ask on the latest failed outcome'
    assert w.doc is doc and state(doc) == before and not hidden
    assert len(writes) == (2 if delivered else 1)
    assert not w._quitting and not w._capture_pending
    qapp.processEvents()
    assert w.doc is doc and doc._keep_failed


@pytest.mark.parametrize('name', ROUTES)
@pytest.mark.parametrize('choice', ['save', 'discard'])
def test_1787_one_failure_choice_continues_once_without_another_write(
        window, white, monkeypatch, tmp_path, qapp, name, choice):
    w = window
    target = w.recent_store.file(white) if name == 'recent' else tmp_path / 'next.annotshot'
    if name != 'recent':
        Document(white).save(target)
    doc = bound(w, white, tmp_path)
    expected = doc.to_dict()
    real_write = scene.write_project
    writes = failed_writer(monkeypatch)
    assert w.autosave_now()
    wait()
    asked, saved, hidden = [], [], []
    out = tmp_path / 'rescued.annotshot'
    def answer(why):
        asked.append(why)
        if choice == 'save':
            monkeypatch.setattr(scene, 'write_project', real_write)
        return choice
    monkeypatch.setattr(w, '_ask_failed_write', answer)
    calls = picker(monkeypatch, (out, 6))
    monkeypatch.setattr(w, 'hide', lambda: hidden.append(True))
    monkeypatch.setattr(qapp, 'quit', lambda: saved.append('quit'))
    route(w, name, target, monkeypatch)
    assert asked == ['edit disk denied']
    assert len(writes) == 1, 'Discard/Save a copy must not queue the original again'
    assert len(calls) == (1 if choice == 'save' else 0)
    if choice == 'save':
        assert Document.load(out).to_dict() == expected
    if name == 'capture':
        assert w._capture_pending and len(hidden) == 1
        w._capture_done(None)  # cancelled overlay retains the old usable scene
        assert w.doc is doc and w.doc.undo_stack.canUndo()
    elif name == 'quit':
        assert w._quitting and saved == ['quit']
    else:
        assert w.doc is not doc
    qapp.processEvents()
    assert doc not in w._pending_edits


@pytest.mark.parametrize('copy_result', ['cancel', 'failure'])
def test_1787_failed_or_cancelled_copy_preserves_original(window, white, monkeypatch, tmp_path, copy_result):
    w = window
    doc = bound(w, white, tmp_path)
    before = state(doc)
    failed_writer(monkeypatch)
    monkeypatch.setattr(w, '_ask_failed_write', lambda why: 'save')
    calls = picker(monkeypatch, ('' if copy_result == 'cancel' else tmp_path / 'copy.annotshot', 6))
    w.clear_picture()
    assert len(calls) == 1 and w.doc is doc and state(doc) == before


def test_1787_discard_then_cancel_open_picker_keeps_scene_usable(window, white, monkeypatch, tmp_path):
    w = window
    doc = bound(w, white, tmp_path)
    before = state(doc)
    writes = failed_writer(monkeypatch)
    asked = []
    monkeypatch.setattr(w, '_ask_failed_write', lambda why: asked.append(why) or 'discard')
    calls = []
    monkeypatch.setattr(mw.QFileDialog, 'getOpenFileName', lambda *a: calls.append(a) or ('', ''))
    w.open_project()
    wait()
    assert len(calls) == 1 and w.doc is doc and state(doc) == before
    assert asked == ['edit disk denied']
    assert len(writes) == 1 and w.doc.undo_stack.canUndo()


@pytest.mark.parametrize('conflict', [False, True])
def test_1796_partial_filing_and_detached_failure_use_one_quit_choice(
        window, white, monkeypatch, tmp_path, qapp, conflict):
    w = window
    monkeypatch.setattr(w.recent_store, 'prune', lambda *a, **k:
        (_ for _ in ()).throw(PermissionError('expiry denied after publish')))
    w._capture_done(CaptureResult(white))
    assert QThreadPool.globalInstance().waitForDone(5000)
    qapp.processEvents()
    doc = w.doc
    path = doc.path
    assert path is not None and recent.png_for(path).is_file()
    assert 'expiry denied' in w.statusBar().currentMessage()
    mark(doc)
    w._autosave_timer.stop()
    monkeypatch.setattr(w.recent_store, 'library_snapshot', lambda:
        (_ for _ in ()).throw(PermissionError('trim listing denied')))
    w._filing_failed('expiry failed after publish')
    assert doc.path == path, 'trim failure cannot prove this published PNG vanished'
    def fail(*a):
        raise recent.RecentConflict('peer conflict') if conflict else OSError('disk denied')
    monkeypatch.setattr(scene, 'write_project', fail)
    assert w.autosave_now()
    wait()
    qapp.processEvents()
    assert bool(doc.path is None) == conflict
    asked, ordinary = [], []
    monkeypatch.setattr(w, '_ask_failed_write', lambda why: asked.append(why) or 'cancel')
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: ordinary.append(a) or QMessageBox.Cancel)
    w.quit_app()
    assert len(asked) == 1 and not ordinary, 'a detached failed scene still uses the failed-write choice'
    assert w.doc is doc and not w._quitting and len(doc.annotation_items()) == 1


@pytest.mark.parametrize('entry', ['queued', 'synchronous'])
def test_1797_recent_write_requires_live_hold_external_needs_none(
        window, white, monkeypatch, tmp_path, entry):
    w = window
    doc = bound(w, white, tmp_path)
    seen = []
    real = recent._write_editable
    def guarded(path, meta, base, holds):
        seen.append(str(path))
        assert holds and all(h.fd is not None and h.users for h in holds)
        return real(path, meta, base, holds)
    monkeypatch.setattr(recent, '_write_editable', guarded)
    if entry == 'queued':
        assert w.autosave_now()
        wait()
    else:
        assert w._save_editable(doc.path)
    assert seen == [doc.path]
    orphan = Document(white)
    w._bind(orphan)
    unsafe = w.recent_store.folder / 'unadmitted.annotshot'
    assert not w._save_editable(str(unsafe)), 'a no-path scene must never write into Recent without admission'
    assert not unsafe.exists()
    out = tmp_path / 'external.annotshot'
    assert w._save_editable(str(out))
    assert Document.load(out).base == white


@pytest.mark.parametrize('choice', ['copy', 'discard'])
def test_1800_two_generations_settle_before_release_peer_and_late_signals_survive(
        window, white, monkeypatch, tmp_path, qapp, choice):
    w = window
    doc = bound(w, white, tmp_path)
    peer = recent.load_edit(recent.png_for(doc.path))
    peer_hold = recent.pending_edit(peer.path, peer._recent_source)
    hold = w._pending_edits[doc][0]
    real = scene.write_project
    entered, finish = threading.Event(), threading.Event()
    calls = []
    def write(path, *a):
        calls.append(str(path))
        if Path(path).parent == Path(doc.path).parent:
            assert hold.fd is not None
            entered.set()
            assert finish.wait(3)
            raise OSError('last generation denied')
        return real(path, *a)
    monkeypatch.setattr(scene, 'write_project', write)
    assert w.autosave_now()
    assert entered.wait(3)
    mark(doc, 90)
    w._autosave_timer.stop()
    assert w.autosave_now()
    assert hold.users == 2
    assert hold.fd is not None
    releaser = threading.Timer(0.05, finish.set)
    releaser.start()  # the entry point must wait for the two live workers
    out = tmp_path / 'copy.annotshot'
    expected = doc.to_dict()
    if choice == 'copy':
        picker(monkeypatch, (out, 6))
        assert w.save_as()
        data = out.read_bytes()
        assert Document.load(out).to_dict() == expected
    else:
        monkeypatch.setattr(w, '_ask_failed_write', lambda why: 'discard')
        w.clear_picture()
    releaser.join(3)
    wait()  # neither completion signal has been delivered
    assert hold.fd is None and hold.users == 0, 'this scene must release both generations after settlement'
    assert peer_hold.fd is not None and peer_hold.users == 1
    qapp.processEvents()
    assert doc not in w._pending_edits, 'late failures must not resurrect abandoned holds'
    assert not w.statusBar().currentMessage().startswith('Could not keep your changes')
    try:
        monkeypatch.setattr(scene, 'write_project', real)
        mark(peer, 160)
        recent._write_editable(peer.path, *peer.snapshot(), [peer_hold])
        assert len(Document.load(peer.path).annotation_items()) == 1
        if choice == 'copy':
            assert out.read_bytes() == data
    finally:
        recent.finish_edits(peer.path, [peer_hold], abandon=True)


def test_1776_old_failure_cannot_claim_new_scene_or_erase_its_failure(
        window, white, monkeypatch, tmp_path, qapp):
    w = window
    old = bound(w, white, tmp_path)
    next_doc = Document(white)
    next_doc.save(tmp_path / 'next.annotshot')
    writes = failed_writer(monkeypatch)
    assert w.autosave_now()
    wait()
    monkeypatch.setattr(w, '_ask_failed_write', lambda why: 'discard')
    w.clear_picture()
    w._bind(next_doc)
    current = w.doc
    mark(current)
    w._autosave_timer.stop()
    assert w.autosave_now()
    wait()
    qapp.processEvents()
    assert current._keep_failed and w._failure_status_doc is current
    assert old not in w._pending_edits
    message = w.statusBar().currentMessage()
    w._autosaved(old, old.changes, writes[0])
    assert w.statusBar().currentMessage() == message and current._keep_failed
    w._autosaved(current, current._keep_failed_gen - 1, current.path)
    assert w.statusBar().currentMessage() == message and current._keep_failed


def test_fix1_copy_cleanup_failure_reports_and_keeps_copy_successful(
        window, white, monkeypatch, tmp_path):
    w = window
    doc = bound(w, white, tmp_path)
    before = state(doc)
    hold = w._pending_edits[doc][0]
    out = tmp_path / 'safe-copy.annotshot'
    picker(monkeypatch, (out, 6))
    real_finish = recent.finish_edits
    with monkeypatch.context() as patch:
        def refused(path, holds, *args, **kwargs):
            if kwargs.get('abandon'):
                raise PermissionError('release denied')
            return real_finish(path, holds, *args, **kwargs)
        patch.setattr(recent, 'finish_edits', refused)
        assert w.save_as(), 'a written copy must succeed even if hold cleanup fails'
        assert w.doc is doc and state(doc) == before
        assert 'release denied' in w.statusBar().currentMessage()
        assert not doc._keep_failed and w._pending_edits[doc] == [hold]
        assert hold.fd is not None and hold.users == 1
    assert Document.load(out).to_dict() == doc.to_dict()


def test_1787_escape_is_cancel_without_running_a_dialog(window):
    box = window._failed_write_box('disk denied')
    try:
        assert not box.isVisible()
        assert box.escapeButton() is box.button(QMessageBox.Cancel)
    finally:
        box.deleteLater()


@pytest.mark.parametrize('entry', ['clear', 'hide', 'quit'])
def test_fix1_discard_cleanup_failure_continues_once(
        window, white, monkeypatch, tmp_path, qapp, entry):
    w = window
    doc = bound(w, white, tmp_path)
    hold = w._pending_edits[doc][0]
    failed_writer(monkeypatch)
    asked, quits = [], []
    monkeypatch.setattr(w, '_ask_failed_write', lambda why: asked.append(why) or 'discard')
    monkeypatch.setattr(qapp, 'quit', lambda: quits.append(1))
    real_finish = recent.finish_edits
    with monkeypatch.context() as patch:
        def refuse(path, holds, *args, **kwargs):
            if kwargs.get('abandon'):
                raise PermissionError('release denied')
            return real_finish(path, holds, *args, **kwargs)
        patch.setattr(recent, 'finish_edits', refuse)
        route(w, entry, None, monkeypatch)
        assert asked == ['edit disk denied']
        assert (w.doc is not doc) if entry != 'quit' else quits == [1]
        assert 'release denied' in w.statusBar().currentMessage()
        assert hold.fd is not None, 'a failed cleanup must keep ownership for retry'
    wait()
    qapp.processEvents()
    assert doc not in [key[0] for key in w._save_jobs]
    assert not w.statusBar().currentMessage().startswith('Could not keep your changes')


@pytest.mark.parametrize('where', ['recent', 'external'])
@pytest.mark.parametrize('kind', [0, 6])
@pytest.mark.parametrize('prior_failure', [False, True])
def test_fix1_healthy_copy_during_debounce_keeps_last_edit(
        window, white, monkeypatch, tmp_path, qapp, where, kind, prior_failure):
    w = window
    doc = bound(w, white, tmp_path, where)
    if prior_failure:
        with monkeypatch.context() as patch:
            failed_writer(patch)
            assert w.autosave_now()
            wait()
            qapp.processEvents()
        assert doc._keep_failed
        mark(doc, 120)  # this newer step has never failed or been written
        w._autosave_timer.stop()
    expected, own_path = doc.to_dict(), doc.path
    out = tmp_path / ('copy.png' if kind == 0 else 'copy.annotshot')
    picker(monkeypatch, (out, kind))
    assert w.save_as()
    assert out.is_file() and doc.needs_write()
    assert getattr(doc, '_leave_generation', -1) != doc.changes
    # No focus event from a native picker: Quit must still flush the debounce.
    monkeypatch.setattr(w, '_ask_failed_write', lambda why: pytest.fail(why))
    monkeypatch.setattr(mw.QApplication.instance(), 'quit', lambda: None)
    w.quit_app()
    assert w._quitting
    assert Document.load(own_path).to_dict() == expected


@pytest.mark.parametrize('entry', ['clear', 'recent', 'open', 'hide', 'quit'])
def test_fix1_leaving_refreshes_last_thumbnail_before_queued_signal(
        window, white, monkeypatch, tmp_path, qapp, entry):
    w = window
    doc = bound(w, white, tmp_path)
    path, expected = doc.path, doc.to_dict()
    target = w.recent_store.file(white)
    open_target = tmp_path / 'next.annotshot'
    Document(white).save(open_target)
    seen = []
    real_refresh = w.recent.refresh_one
    def refreshed(path):
        seen.append((str(path), Document.load(path).to_dict()))
        real_refresh(path)
    monkeypatch.setattr(w.recent, 'refresh_one', refreshed)
    monkeypatch.setattr(qapp, 'quit', lambda: None)
    route(w, entry, target if entry == 'recent' else open_target, monkeypatch)
    assert (path, expected) in seen
    assert not any(key[0] is doc for key in w._save_jobs)


@pytest.mark.parametrize('entry', ['bind', 'recent', 'open', 'capture'])
def test_fix1_refused_bind_stops_caller_success_and_filing(
        window, white, monkeypatch, tmp_path, entry):
    w = window
    doc = bound(w, white, tmp_path)
    before = state(doc)
    target = w.recent_store.file(white)
    open_target = tmp_path / 'next.annotshot'
    Document(white).save(open_target)
    remembered, filed, copied = [], [], []
    monkeypatch.setattr(w, 'maybe_discard', lambda: True)
    monkeypatch.setattr(w, 'autosave_now', lambda *a, **k: False)
    # Only bounded settlement fails; the caller's earlier unbounded wait ends.
    with monkeypatch.context() as patch:
        patch.setattr(recent, 'writer', lambda: SimpleNamespace(waitForDone=lambda *a: not a))
        patch.setattr(w, '_remember', lambda *a: remembered.append(a))
        patch.setattr(w.recent, 'file_capture', lambda *a, **k: filed.append(a))
        patch.setattr(w, '_copy_picture', lambda: copied.append(1))
        if entry == 'bind':
            replacement = Document(white)
            try:
                assert w._bind(replacement) is False
            finally:
                if w.doc is not replacement:
                    replacement.deleteLater()
        elif entry == 'recent':
            assert w.open_recent(str(target)) is False
        elif entry == 'open':
            assert w._open_now(str(open_target), ask=False) is False
        else:
            w.settings.setValue('capture/copy', True)
            w._capture_done(CaptureResult(white))
        assert w.doc is doc and state(doc) == before
        assert not remembered and not filed and not copied
        assert 'pending write has not finished' in w.statusBar().currentMessage()
        assert not list(w.recent_store.folder.glob('.*.reserve'))
