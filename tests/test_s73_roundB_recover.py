"""Recovery on disposable local files. No window, keyboard, or special mount.

Host cases use the real OS backend; windows-model cases use the existing
native boundary fake. A model result is never native Windows proof.
"""
import ctypes
import errno
import io
import json
import os
from pathlib import Path
import queue
import stat
import subprocess
import sys
import threading
import warnings
import zipfile
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QImage

from annotshot import recent, scene
from test_s57_windows_recent import NativeCalls
from test_s54_stage3_count import overwrite_existing


def image():
    img = QImage(9, 7, QImage.Format_RGB32)
    img.fill(0xff123456)
    return img


def archive(version=1, text='original marks'):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('project.json', json.dumps(dict(format=scene.FORMAT,
            version=version, items=[dict(type='text', text=text)])))
        z.writestr('base.png', scene.png_bytes(image()))
    return out.getvalue()


@pytest.fixture(params=['host', 'windows-model'])
def backend(request, monkeypatch):
    if request.param == 'host':
        return None
    api = NativeCalls()
    monkeypatch.setattr(recent, '_HOST_WINDOWS', True)
    monkeypatch.setattr(recent, '_WINDOWS_NATIVE', api)
    yield_api = api
    return yield_api


def store_at(folder):
    folder.mkdir(exist_ok=True)
    return recent.RecentStore(lambda: folder, keep=1)


def replace(store, png, data):
    state = recent.edit_source(png)
    hold = recent.pending_edit(png, state)
    try:
        with recent._editing(png, [hold]) as root:
            return recent._EditableTarget(png.with_suffix('.annotshot'), root, state).write_encoded(data)
    finally:
        recent.finish_edits(png, [hold], abandon=True)


def stage_files(folder, name):
    return list(folder.glob('.annotshot-stage-*/' + name))


def root_class():
    # The fixture selects a model, not the host. On Windows both variants
    # use _WindowsRoot, while only windows-model has a NativeCalls instance.
    return recent._WindowsRoot if recent._HOST_WINDOWS else recent._Root


def stage_class():
    return recent._WindowsStage if recent._HOST_WINDOWS else recent._PosixStage


def strand_work(folder, kind):
    """Generated upgrade/crash residue; no mapping or cleanup authority."""
    if kind.startswith('legacy-'):
        stage = folder / ('.annotshot-stage-' + '0' * 32)
        stage.mkdir()
        (stage / kind.removeprefix('legacy-')).write_bytes(b'uncertain legacy bytes')
    else:
        with recent._Root(folder) as root, recent._Stage(root) as operation:
            operation.create(kind if kind != 'torn-record' else 'capture.tmp', b'partial save bytes')
            if kind == 'torn-record':
                operation.create('record-' + '1' * 32 + '.json', b'{')
            stage = operation.folder
    return stage


def work_versions(stage):
    return {p: (p.stat().st_dev, p.stat().st_ino, p.read_bytes()) for p in stage.iterdir()}


@pytest.mark.parametrize('kind', ['legacy-capture.tmp', 'legacy-editable.tmp', 'legacy-previous',
                                 'capture.tmp', 'editable.tmp', 'torn-record'])
def test_retained_work_notifies_each_filing_and_nonstrict_prune_skips(tmp_path, backend, kind):
    store = store_at(tmp_path / 'Recent')
    first = store.file(image())
    stage = strand_work(store.folder, kind)
    original = work_versions(stage)
    for _ in range(3):
        notices = []
        new = store.file(image(), keep=1, expiry_notice=notices.append)
        assert first.exists() and new.exists()
        assert len(notices) == 1 and str(stage) in notices[0]
        assert 'may keep more pictures than your limit' in notices[0]
        assert store.prune(keep=1) == []
        assert work_versions(stage) == original
    assert len(store.files()) == 4
    if backend:
        assert not backend.handles


def test_display_pass_shows_png_placed_by_recovery(tmp_path, monkeypatch, qapp):
    from PySide6.QtCore import Qt
    api = NativeCalls()
    monkeypatch.setattr(recent, '_HOST_WINDOWS', True)
    monkeypatch.setattr(recent, '_WINDOWS_NATIVE', api)
    store = store_at(tmp_path / 'Recent')
    png = store.folder / '2020-01-01_12-00-00-000.png'
    pixels = scene.png_bytes(image())
    pane = recent.RecentPane(store)
    discovered = []
    thumb_key = recent._thumb_key
    def key(path, *, entries=None):
        discovered.extend(entries)
        return thumb_key(path, entries=entries)
    monkeypatch.setattr(recent, '_thumb_key', key)
    try:
        with recent._Root(store.folder) as root, recent._Stage(root) as stage:
            with stage.temporary('capture.tmp', pixels) as fd:
                stage.record('capture.tmp', png.name,
                             recent._fingerprint(png.name, pixels, recent._fd_info(fd)),
                             'capture')
        assert not png.exists() and stage_files(store.folder, 'capture.tmp')
        pane._display_files([png])
        assert png.read_bytes() == pixels, 'recovery did not place the staged PNG'
        assert discovered == [png], 'display reused the listing from before recovery'
        assert pane.list.count() == 1, 'display reused the listing from before recovery'
        assert pane.list.item(0).data(Qt.UserRole) == str(png)
        assert not pane.list.item(0).icon().isNull()
    finally:
        pane.deleteLater()
        qapp.processEvents()
    assert not api.handles


@pytest.mark.parametrize('swapped', [False, True])
def test_stage_cleanup_outlives_parent(tmp_path, backend, swapped):
    store = store_at(tmp_path / 'Recent')
    with recent._Root(store.folder) as root:
        stage = recent._Stage(root)
    saved = stage.folder
    saved_identity = saved.stat().st_dev, saved.stat().st_ino
    protected = swapped and recent._HOST_WINDOWS and backend is None
    try:
        if swapped:
            moved = saved.with_name('original-stage')
            if protected:
                # A real Windows directory handle omits delete sharing.
                with pytest.raises(PermissionError) as denied:
                    saved.rename(moved)
                assert denied.value.winerror in (5, 32)
                assert saved.is_dir() and not moved.exists()
                assert (saved.stat().st_dev, saved.stat().st_ino) == saved_identity
            else:
                if backend:
                    with pytest.raises(PermissionError, match='sharing'):
                        backend.compete(saved, 'exchange')
                saved.rename(moved)
                if backend:
                    # Deliberately bypass model sharing for the identity gate.
                    for handle in backend.handles.values():
                        if handle.path == saved:
                            handle.path = moved
                saved.mkdir()
                (saved / 'foreign').write_bytes(b'keep me')
    finally:
        stage.__exit__(None, None, None)
    if swapped and not protected:
        assert (saved / 'foreign').read_bytes() == b'keep me'
    else:
        assert not saved.exists(), 'empty stage outlived its finished operation'
        assert not list(store.folder.glob('.annotshot-owner-*'))
    if backend:
        assert not backend.handles


def test_failed_restore_stays_owned_until_editor_finishes(tmp_path, monkeypatch, backend):
    store = store_at(tmp_path / 'Recent')
    png = store.file(image())
    old = archive()
    replace(store, png, old)
    state = recent.edit_source(png)
    hold = recent.pending_edit(png, state)
    owner = root_class()
    publish = owner.publish
    faults = []
    def denied(root, temporary, name, source=None):
        if temporary == 'editable.tmp':
            faults.append(temporary)
            raise PermissionError('install denied')
        return publish(root, temporary, name, source)
    try:
        with monkeypatch.context() as m:
            m.setattr(owner, 'publish', denied)
            m.setattr(recent, '_restore', lambda *a: (_ for _ in ()).throw(PermissionError('restore denied')))
            with pytest.raises(PermissionError, match='restore denied'):
                with recent._editing(png, [hold]) as root:
                    recent._EditableTarget(png.with_suffix('.annotshot'), root, state).write_encoded(b'new')
        assert faults == ['editable.tmp'], 'publication fault did not run'
        retained = stage_files(store.folder, 'previous')
        assert len(retained) == 1 and retained[0].read_bytes() == old
        store.file(image(), keep=1)
        assert retained[0].read_bytes() == old, 'live editor recovery work moved behind its notice'
    finally:
        recent.finish_edits(png, [hold], abandon=True)
    store.files()
    assert png.with_suffix('.annotshot').read_bytes() == old
    assert not list(store.folder.glob('.annotshot-stage-*'))
    if backend:
        assert not backend.handles


# No QApplication in a child: encoded archives and QImages need no GUI.
CHILD = r'''
import json, sys, queue, threading
from pathlib import Path
from annotshot import recent
folder, png, action = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
store = recent.RecentStore(lambda: folder, keep=1)
move = recent._rename_noreplace
def paused(source, src, destination, dst):
    move(source, src, destination, dst)
    if dst == action:
        print('MOVED', flush=True)
        lines = queue.Queue()
        threading.Thread(target=lambda: lines.put(sys.stdin.readline()), daemon=True).start()
        assert lines.get(timeout=12).strip() == 'GO'
recent._rename_noreplace = paused
if action == 'previous':
    state = recent.edit_source(png)
    hold = recent.pending_edit(png, state)
    with recent._editing(png, [hold]) as root:
        recent._EditableTarget(png.with_suffix('.annotshot'), root, state).write_encoded(b'new revision')
elif action == 'expired':
    store.prune(keep=1, strict=True)
else:
    store.delete(png)
'''


def start_child(folder, png, action):
    child = subprocess.Popen([sys.executable, '-B', '-c', CHILD, str(folder), str(png), action],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, cwd=Path(__file__).resolve().parents[1])
    lines = queue.Queue()
    threading.Thread(target=lambda: lines.put(child.stdout.readline()), daemon=True).start()
    try:
        assert lines.get(timeout=8).strip() == 'MOVED', 'child did not reach the real move'
    except BaseException:
        child.kill()
        child.communicate(timeout=3)
        raise
    return child


@pytest.mark.parametrize('conflict', ['free', 'occupied', 'case'])
def test_1788_1799_dead_writer_recovers_marks_before_expiry(tmp_path, monkeypatch, conflict):
    store = store_at(tmp_path / 'Recent')
    png = store.file(image())
    editable = png.with_suffix('.annotshot')
    old = archive()
    replace(store, png, old)
    identity = editable.stat().st_dev, editable.stat().st_ino
    unrelated = store.folder / 'unrelated.bin'
    unrelated.write_bytes(b'unrelated bytes')
    child = start_child(store.folder, png, 'previous')
    try:
        # Second running copy cannot borrow the operation's ownership lock.
        assert png in recent.RecentStore(lambda: store.folder).files()
        assert not editable.exists()
        previous = stage_files(store.folder, 'previous')[0]
        assert (previous.stat().st_dev, previous.stat().st_ino) == identity
        if os.name == 'nt':
            # The child's DELETE-capable handle forbids a CRT read open
            # without delete sharing. This is protection, not missing bytes.
            with pytest.raises(PermissionError) as denied:
                previous.read_bytes()
            assert denied.value.errno == errno.EACCES
            # Python's CRT open reports errno, not necessarily winerror.
            # The actual NT backend must identify a sharing violation.
            with recent._Root(previous.parent) as protected:
                with pytest.raises(PermissionError) as sharing:
                    with protected.pin(previous.name):
                        pytest.fail('peer acquired the live writer revision')
                assert sharing.value.winerror == 32
        else:
            assert previous.read_bytes() == old
    finally:
        child.terminate()
        child.communicate(timeout=3)
    assert previous.read_bytes() == old, 'dead writer changed the retained revision'
    if conflict == 'occupied':
        editable.write_bytes(b'newer occupant')
    elif conflict == 'case':
        # Portable listing double, including on case-insensitive APFS/NTFS.
        editable.with_name(editable.name.upper()).write_bytes(b'newer case occupant')
        owner = root_class()
        actual = owner.names
        def ambiguous(root):
            names = actual(root)
            if root.folder == store.folder:
                names += [editable.name.upper()]
            return names
        monkeypatch.setattr(owner, 'names', ambiguous)
    restarted = recent.RecentStore(lambda: store.folder, keep=1)
    restarted.files()
    recovered = list(store.folder.glob('*recovered-*.annotshot'))
    if conflict == 'free':
        assert editable.exists(), 'dead writer left the only marks hidden'
        assert editable.read_bytes() == old
    else:
        assert len(recovered) == 1 and recovered[0].read_bytes() == old, 'conflict lost the old revision'
        if conflict == 'occupied':
            assert editable.read_bytes() == b'newer occupant'
    monkeypatch.undo()
    restarted.file(image(), keep=1)
    assert png.exists(), 'recovery happened after expiry could erase the marked capture'
    assert unrelated.read_bytes() == b'unrelated bytes'
    assert not list(store.folder.glob('*.pending-*')), 'dead pending marker was not reclaimed'
    assert not list(store.folder.glob('.*.claim-v1')), 'dead exact claim was not reclaimed'
    before = {p.name: p.read_bytes() for p in store.folder.glob('*.annotshot')}
    restarted.files()
    assert before == {p.name: p.read_bytes() for p in store.folder.glob('*.annotshot')}
    # Claims are usable after recovery.
    state = recent.edit_source(png)
    hold = recent.pending_edit(png, state)
    recent.finish_edits(png, [hold], abandon=True)


@pytest.mark.skipif(os.name == 'nt', reason='POSIX fallback only; native Windows exercised separately')
@pytest.mark.parametrize('slot', ['expired', 'removed-0'])
def test_1747_interrupted_link_only_cleans_identical_regular_entry(tmp_path, monkeypatch, slot):
    store = store_at(tmp_path / 'Recent')
    png = store.file(image())
    # Complete owned stage setup on the public mutation road, stop between
    # link and unlink without running Python cleanup (snapshot the live bytes).
    native = recent._native_rename
    def unsupported(*args):
        ctypes.set_errno(errno.EINVAL)
        return -1
    monkeypatch.setattr(recent, '_native_rename', unsupported)
    original_unlink = os.unlink
    def interrupted(name, *a, **kw):
        if str(name) == png.name:
            raise OSError('interrupted unlink')
        if str(name) == slot:
            raise PermissionError('retain the proven duplicate')
        return original_unlink(name, *a, **kw)
    monkeypatch.setattr(os, 'unlink', interrupted)
    if slot == 'expired':
        # A later arrival gives expiry a candidate.
        # Round E: the new capture succeeds even when the old expiry cannot
        # finish. Keep all interrupted-link recovery checks below intact.
        with pytest.warns(RuntimeWarning, match='Capture kept'):
            arrival = store.file(image(), keep=1)
        assert arrival != png and arrival.is_file()
        assert (store.folder / recent._receipt_name(arrival)).is_file()
    else:
        with pytest.raises(OSError):
            store.delete(png)
    monkeypatch.setattr(os, 'unlink', original_unlink)
    monkeypatch.setattr(recent, '_native_rename', native)
    staged = stage_files(store.folder, slot)
    assert staged, 'fault must leave both links live'
    receipt = (store.folder / recent._receipt_name(png)).read_bytes()
    # Equal bytes on another inode are never a duplicate proof.
    foreign = store.folder / '.annotshot-stage-foreign'
    foreign.mkdir()
    (foreign / slot).write_bytes(png.read_bytes())
    peer = recent.RecentStore(lambda: store.folder)
    peer.files()
    assert not staged[0].exists(), 'restart left the owned identical staged link'
    assert (foreign / slot).exists()
    assert (store.folder / recent._receipt_name(png)).read_bytes() == receipt, 'stale receipt was blessed by name'
    peer.delete(png)
    assert not png.exists() and not staged[0].exists()


@pytest.mark.skipif(os.name == 'nt', reason='POSIX fallback; Windows uses pinned native rename')
@pytest.mark.parametrize('destination_swap,deny', [(False, False), (True, False), (True, True)])
def test_1748_fallback_rechecks_both_names_before_unlink(tmp_path, monkeypatch, destination_swap, deny):
    src, dst = tmp_path / 'source', tmp_path / 'target'
    src.write_bytes(b'owned revision')
    def unsupported(*args):
        ctypes.set_errno(errno.EINVAL)
        return -1
    monkeypatch.setattr(recent, '_native_rename', unsupported)
    link, unlink = os.link, os.unlink
    def swap(source, target, **kw):
        link(source, target, **kw)
        src.rename(tmp_path / 'pinned')
        src.write_bytes(b'foreign source')
        if destination_swap:
            dst.rename(tmp_path / 'linked')
            dst.write_bytes(b'foreign destination')
    def denied(name, **kw):
        if deny and str(name) == 'target':
            raise PermissionError('rollback denied')
        return unlink(name, **kw)
    monkeypatch.setattr(os, 'link', swap)
    monkeypatch.setattr(os, 'unlink', denied)
    # Capability admission sees the actual OS primitives, not fault doubles.
    monkeypatch.setattr(recent, '_require_handles', lambda: None)
    with recent._Root(tmp_path) as root:
        with pytest.raises(OSError, match='changed'):
            recent._rename_noreplace(root, 'source', root, 'target')
    assert src.exists() and src.read_bytes() == b'foreign source', 'fallback unlinked the replacement source'
    assert (dst.read_bytes() == b'foreign destination') if destination_swap else not dst.exists()


@pytest.mark.parametrize('kind', ['corrupt', 'future', 'readable'])
@pytest.mark.parametrize('fault', ['none', 'backup', 'publish', 'read'])
def test_1792_load_preserves_unsupported_bytes_on_first_replacement(tmp_path, monkeypatch, backend, kind, fault):
    store = store_at(tmp_path / 'Recent')
    png = store.file(image())
    editable = png.with_suffix('.annotshot')
    old = b'corrupt companion' if kind == 'corrupt' else archive(99 if kind == 'future' else 1)
    editable.write_bytes(old)
    class ReadDocument:
        @classmethod
        def load_bytes(cls, data, path):
            if kind == 'corrupt':
                raise ValueError('corrupt')
            if kind == 'future':
                warnings.warn('newer Annotshot')
            return SimpleNamespace()
        def __init__(self, pixels):
            pass
    monkeypatch.setattr(scene, 'Document', ReadDocument)
    owner = root_class()
    read, publish = owner.read, owner.publish
    faults = []
    def denied_read(root, name):
        if fault == 'read' and name == editable.name:
            faults.append('read')
            raise PermissionError('denied read')
        return read(root, name)
    monkeypatch.setattr(owner, 'read', denied_read)
    if fault == 'read':
        with pytest.raises(OSError):
            recent.load_edit(png)
        assert faults == ['read'], 'read fault did not run'
        assert editable.read_bytes() == old
        return
    doc = recent.load_edit(png)
    assert editable.read_bytes() == old and not list(store.folder.glob('*recovered*')), 'opening changed the bytes'
    hold = recent.pending_edit(png, doc._recent_source)
    def denied_publish(root, temporary, name, source=None):
        if (fault == 'backup' and 'recovered-' in name
                or fault == 'publish' and name == editable.name):
            faults.append(fault)
            raise PermissionError('denied ' + fault)
        return publish(root, temporary, name, source)
    monkeypatch.setattr(owner, 'publish', denied_publish)
    try:
        with recent._editing(png, [hold]) as root:
            target = recent._EditableTarget(editable, root, doc._recent_source)
            if fault == 'publish' or fault == 'backup' and kind != 'readable':
                with pytest.raises(OSError):
                    target.write_encoded(b'new marks')
            else:
                target.write_encoded(b'new marks')
        # Independent path reads must wait until _editing releases Windows
        # DELETE-capable pins (including the old revision after rollback).
        if fault == 'publish' or fault == 'backup' and kind != 'readable':
            assert editable.read_bytes() == old, 'failed replacement changed the original'
        else:
            assert editable.read_bytes() == b'new marks'
            backups = list(store.folder.glob('*recovered-*.annotshot'))
            assert (len(backups) == 1 and backups[0].read_bytes() == old) if kind != 'readable' else not backups
        expected = [fault] if fault == 'publish' or fault == 'backup' and kind != 'readable' else []
        assert faults == expected, 'publication fault did not reach the selected backend'
    finally:
        recent.finish_edits(png, [hold], abandon=True)


def test_1793_failed_png_is_recovered_before_clear_snapshot(tmp_path, monkeypatch, backend):
    store = store_at(tmp_path / 'Recent')
    owner = root_class()
    publish = owner.publish
    faults = []
    def denied(root, temporary, name, source=None):
        if temporary == 'capture.tmp':
            faults.append(temporary)
            raise OSError('publication denied')
        return publish(root, temporary, name, source)
    monkeypatch.setattr(owner, 'publish', denied)
    with pytest.raises(OSError, match='incomplete filing'):
        store.file(image())
    assert faults == ['capture.tmp'], 'capture publication fault did not run'
    retained = stage_files(store.folder, 'capture.tmp')
    assert len(retained) == 1
    pixels = retained[0].read_bytes()
    monkeypatch.setattr(owner, 'publish', publish)
    snapshot = store.library_snapshot()
    assert len(snapshot.captures) == 1, 'Clear omitted a retained unique PNG'
    assert snapshot.captures[0].path.read_bytes() == pixels
    assert store.clear(snapshot) == [snapshot.captures[0].path]
    assert not store.files() and not stage_files(store.folder, 'capture.tmp')


def test_1794_recent_mode_comes_from_png_and_ordinary_save_keeps_default(tmp_path, monkeypatch, backend):
    store = store_at(tmp_path / 'Recent')
    if recent._HOST_WINDOWS:
        reserved = store.reserve()
        marker = store.folder / ('.' + reserved.name + '.reserve')
        assert (backend.hidden(marker) if backend else marker.stat().st_file_attributes & 2), 'private ownership marker became public'
        store.release(reserved)
    png = store.file(image())
    requested = []
    owner = stage_class()
    temp = owner.temporary
    from contextlib import contextmanager
    @contextmanager
    def modes(stage, name, data, mode=0o600):
        requested.append((name, mode))
        with temp(stage, name, data, mode) as fd:
            if recent._HOST_WINDOWS:
                assert recent._fd_info(fd).st_file_attributes & 2, 'private temporary became public'
                assert recent._fd_info(stage.fd).st_file_attributes & 2, 'private stage became public'
            yield fd
    monkeypatch.setattr(owner, 'temporary', modes)
    monkeypatch.setattr(scene, '_NEW_FILE_MODE', 0o666)
    replace(store, png, archive())
    assert ('editable.tmp', 0o600) in requested, 'new companion used ordinary Save As rights'
    if backend:
        # Both private files inherit through identically-created stage dirs.
        created = [(p.name, hidden) for p, directory, hidden in backend.created if not directory]
        assert ('capture.tmp', True) in created and ('editable.tmp', True) in created
    elif recent._HOST_WINDOWS:
        assert not png.stat().st_file_attributes & 2
        assert not png.with_suffix('.annotshot').stat().st_file_attributes & 2
        assert png.with_suffix('.annotshot').stat().st_mode & stat.S_IWRITE
    else:
        assert stat.S_IMODE(png.with_suffix('.annotshot').stat().st_mode) == 0o600
    plain = tmp_path / 'ordinary.annotshot'
    scene.write_project(plain, json.dumps(dict(format=scene.FORMAT, version=1, items=[])), image())
    if os.name != 'nt':
        assert stat.S_IMODE(plain.stat().st_mode) == 0o666


def test_legacy_previous_withholds_expiry_and_reports_bytes(tmp_path):
    store = store_at(tmp_path / 'Recent')
    png = store.file(image())
    legacy = store.folder / '.annotshot-stage-legacy'
    legacy.mkdir()
    (legacy / 'previous').write_bytes(b'unmappable marks')
    notices = []
    with pytest.warns(RuntimeWarning, match='recover|previous|retained'):
        store.file(image(), keep=1, expiry_notice=notices.append)
    assert png.exists() and (legacy / 'previous').read_bytes() == b'unmappable marks'
    assert len(notices) == 1 and str(legacy) in notices[0]
    assert 'may keep more pictures than your limit' in notices[0]


@pytest.mark.parametrize('conflict', [False, True])
def test_1808_windows_interrupted_previous_restores_without_replacing(tmp_path, monkeypatch, conflict):
    api = NativeCalls()
    monkeypatch.setattr(recent, '_HOST_WINDOWS', True)
    monkeypatch.setattr(recent, '_WINDOWS_NATIVE', api)
    store = store_at(tmp_path / 'Recent')
    png = store.file(image())
    old = archive()
    replace(store, png, old)
    editable = png.with_suffix('.annotshot')
    restore = recent._restore
    class Death(BaseException):
        pass
    def crash(kind, path):
        if kind == 'link' and path.name == editable.name:
            raise Death()
    api.hook = crash
    monkeypatch.setattr(recent, '_restore', lambda *a: (_ for _ in ()).throw(Death()))
    with pytest.raises(Death):
        replace(store, png, b'new')
    api.hook = lambda *a: None
    monkeypatch.setattr(recent, '_restore', restore)
    assert stage_files(store.folder, 'previous')[0].read_bytes() == old
    if conflict:
        editable.write_bytes(b'newer occupant')
    restarted = recent.RecentStore(lambda: store.folder, keep=1)
    restarted.files()
    copies = list(store.folder.glob('*recovered-*.annotshot'))
    assert (len(copies) == 1 and copies[0].read_bytes() == old) if conflict else editable.exists() and editable.read_bytes() == old
    if conflict:
        assert editable.read_bytes() == b'newer occupant'
    before = sorted(p.name for p in store.folder.iterdir())
    restarted.files()
    assert before == sorted(p.name for p in store.folder.iterdir()), 'second restart added a recovery copy'
    assert not api.handles


@pytest.mark.skipif(os.name == 'nt', reason='POSIX name exchange; Windows handles deny independent swaps')
def test_1748_denied_unlink_rollback_preserves_foreign_destination(tmp_path, monkeypatch):
    (tmp_path / 'source').write_bytes(b'owned')
    def unsupported(*args):
        ctypes.set_errno(errno.EINVAL)
        return -1
    monkeypatch.setattr(recent, '_native_rename', unsupported)
    unlink = os.unlink
    def denied(name, **kw):
        if name == 'source':
            (tmp_path / 'target').rename(tmp_path / 'retained')
            (tmp_path / 'target').write_bytes(b'foreign rollback target')
            raise PermissionError('source unlink denied')
        return unlink(name, **kw)
    monkeypatch.setattr(os, 'unlink', denied)
    with recent._Root(tmp_path) as root:
        with pytest.raises(PermissionError):
            recent._rename_noreplace(root, 'source', root, 'target')
    assert (tmp_path / 'target').read_bytes() == b'foreign rollback target'
    assert (tmp_path / 'source').read_bytes() == b'owned'


@pytest.mark.parametrize('change', ['inode', 'link', 'active'])
def test_1747_recovery_spares_unproven_or_live_staged_entries(tmp_path, monkeypatch, change):
    store = store_at(tmp_path / 'Recent')
    png = store.file(image())
    with recent._Root(store.folder) as root:
        stage = recent._Stage(root)
        data, info = root.read(png.name)
        # Source and stage are genuinely the same revision before the fault.
        stage.record('expired', png.name, recent._fingerprint(png.name, data, info))
        stage.publish(png.name, 'expired', root)
        if change != 'active':
            stage.__exit__(None, None, None)
            replacement = stage.folder / 'expired'
            replacement.unlink()
            replacement.write_bytes(data)
        if change == 'link':
            # Portable no-follow metadata double; no symlink privilege needed.
            owner = recent._WindowsRoot if recent._HOST_WINDOWS else recent._Root
            actual = owner.stat
            def linked(r, name):
                result = actual(r, name)
                if r.folder == stage.folder and name == 'expired':
                    result = SimpleNamespace(**{k: getattr(result, k) for k in (
                        'st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')},
                        st_mode=stat.S_IFLNK | 0o777)
                return result
            monkeypatch.setattr(owner, 'stat', linked)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('ignore')
                store.files()
            assert (stage.folder / 'expired').read_bytes() == data
            assert png.read_bytes() == data
        finally:
            if change == 'active':
                stage.unlink('expired')
                stage.__exit__(None, None, None)


@pytest.mark.parametrize('source', ['external', 'recent-save'])
def test_recovery_interruption_restarts_without_a_second_copy(tmp_path, monkeypatch, backend, source):
    store = store_at(tmp_path / 'Recent')
    png = store.file(image())
    original = png.with_suffix('.annotshot')
    if source == 'external':
        original.write_bytes(archive())
    else:
        replace(store, png, archive())
    old = original.read_bytes()
    with recent._Root(store.folder) as root, recent._Stage(root) as stage:
        data, info = root.read(original.name)
        stage.record('previous', original.name, recent._fingerprint(original.name, data, info))
        recent._rename_noreplace(root, original.name, stage, 'previous')
        moved, moved_info = stage.read('previous')
        assert recent._moved_matches(original.name, moved, moved_info,
                                     recent._fingerprint(original.name, data, info)), 'fixture lost its recorded revision at the move'
    original.write_bytes(b'new occupant')
    move = recent._rename_noreplace
    interruptions = []
    class Interrupted(OSError):
        pass
    def interrupt(source, src, destination, dst):
        move(source, src, destination, dst)
        if 'recovered-' in dst:
            interruptions.append(dst)
            raise Interrupted('recovery interrupted after move')
    monkeypatch.setattr(recent, '_rename_noreplace', interrupt)
    with warnings.catch_warnings(record=True) as notices:
        warnings.simplefilter('always')
        store.files()
    monkeypatch.setattr(recent, '_rename_noreplace', move)
    store.files()
    copies = list(store.folder.glob('*recovered-*.annotshot'))
    assert len(interruptions) == 1, 'recovery never reached the post-move fault: ' + '; '.join(str(n.message) for n in notices)
    assert len(copies) == 1 and copies[0].read_bytes() == old
    assert original.read_bytes() == b'new occupant'
    if backend:
        assert not backend.handles


def test_1793_unrecoverable_retained_png_clear_reports_retention(tmp_path, monkeypatch, backend):
    store = store_at(tmp_path / 'Recent')
    owner = root_class()
    publish = owner.publish
    faults = []
    def denied(root, temporary, name, source=None):
        if temporary == 'capture.tmp':
            faults.append(temporary)
            raise OSError('denied publish')
        return publish(root, temporary, name, source)
    monkeypatch.setattr(owner, 'publish', denied)
    with pytest.raises(OSError):
        store.file(image())
    assert faults == ['capture.tmp'], 'capture publication fault did not run'
    retained = stage_files(store.folder, 'capture.tmp')[0]
    pixels = retained.read_bytes()
    monkeypatch.setattr(owner, 'publish', publish)
    monkeypatch.setattr(recent, '_rename_noreplace', lambda *a: (_ for _ in ()).throw(OSError('denied recovery')))
    gone = store.clear()
    assert gone == [] and gone.removed_count == gone.remaining_count == 0
    assert str(retained.parent) in gone.message()
    assert 'may keep more pictures than your limit' in gone.message()
    assert retained.read_bytes() == pixels


def test_disposable_cleanup_never_unlinks_a_foreign_temp(tmp_path, monkeypatch, backend):
    from contextlib import contextmanager
    store = store_at(tmp_path / 'Recent')
    png = store.file(image())
    owner = stage_class()
    temporary = owner.temporary
    faults = []
    @contextmanager
    def foreign(stage, name, data, mode=0o600):
        if name != 'editable.tmp':
            with temporary(stage, name, data, mode) as fd:
                yield fd
            return
        with temporary(stage, name, b'foreign staged bytes'):
            pass
        faults.append(name)
        raise PermissionError('temp creation lost its name')
        yield
    monkeypatch.setattr(owner, 'temporary', foreign)
    with pytest.raises(OSError):
        replace(store, png, b'new revision')
    assert faults == ['editable.tmp'], 'temporary fault did not run'
    retained = stage_files(store.folder, 'editable.tmp')
    assert len(retained) == 1 and retained[0].read_bytes() == b'foreign staged bytes'


def test_torn_move_record_confers_no_authority_and_blocks_expiry(tmp_path):
    store = store_at(tmp_path / 'Recent')
    png = store.file(image())
    replace(store, png, archive())
    child = start_child(store.folder, png, 'previous')
    child.terminate()
    child.communicate(timeout=3)
    records = list(store.folder.glob('.annotshot-stage-*/*.json'))
    assert records, 'child left no journal to corrupt'
    for record in records:
        overwrite_existing(record, b'{')
    notices = []
    with pytest.warns(RuntimeWarning, match='recover|retained|record|previous'):
        store.file(image(), keep=1, expiry_notice=notices.append)
    assert png.exists() and stage_files(store.folder, 'previous')
    assert len(notices) == 1
    assert str(stage_files(store.folder, 'previous')[0].parent) in notices[0]
    assert 'may keep more pictures than your limit' in notices[0]


@pytest.mark.parametrize('action', ['capture', 'autosave'])
@pytest.mark.parametrize('point', ['temporary', 'record'])
@pytest.mark.parametrize('failure', ['partial-write', 'flush'])
def test_disk_full_then_capture_delete_find_and_clear(tmp_path, monkeypatch, backend, action, point, failure):
    if backend:
        # Same native-boundary extension used by the existing Find tests.
        def read_at(handle, offset, size):
            with backend.handles[handle].path.open('rb') as source:
                source.seek(offset)
                return source.read(size)
        monkeypatch.setattr(backend, 'read_at', read_at, raising=False)
    store = store_at(tmp_path / 'Recent')
    png = store.file(image())
    old = archive(text='kept searchable marks')
    replace(store, png, old)
    editable = png.with_suffix('.annotshot')
    original = (editable.stat().st_dev, editable.stat().st_ino, editable.read_bytes())
    failed = []

    def is_target(path):
        return (path.name.endswith('.tmp') if point == 'temporary'
                else path.name.startswith('record-') and path.suffix == '.json'
                and any(path.parent.glob('*.tmp')))

    # Use the real write road, then make its flush/write fail as a full disk
    # can do. Do not fill the host disk or grant cleanup authority by name.
    if backend:
        write = backend.write
        def full(handle, data):
            path = backend.handles[handle].path
            if not failed and is_target(path):
                write(handle, data[:max(1, len(data) // 2)] if failure == 'partial-write' else data)
                failed.append(path)
                error = OSError(errno.ENOSPC, 'No space left on device')
                error.winerror = 112
                raise error
            return write(handle, data)
        monkeypatch.setattr(backend, 'write', full)
    elif recent._HOST_WINDOWS:
        # Keep the real NT backend, real handles, WriteFile and error mapping.
        # Only the selected DLL result reports ERROR_DISK_FULL. Never fill
        # the machine's disk, patch fsync, or substitute the Windows model.
        from contextlib import contextmanager
        api = recent._windows_native()
        assert isinstance(api, recent._WindowsNative), 'host case must use the real NT backend'
        temporary = recent._WindowsStage.temporary
        active = []
        @contextmanager
        def writing(stage, name, data, mode=0o600):
            active.append(stage.folder / name)
            try:
                with temporary(stage, name, data, mode) as fd:
                    yield fd
            finally:
                active.pop()
        monkeypatch.setattr(recent._WindowsStage, 'temporary', writing)
        seam = 'WriteFile' if failure == 'partial-write' else 'FlushFileBuffers'
        native_call = getattr(api.k, seam)
        def full(*args):
            if active and not failed and is_target(active[-1]):
                if failure == 'partial-write':
                    handle, data, size, written, overlapped = args
                    assert native_call(handle, data, max(1, size // 2), written, overlapped)
                    assert 0 < written._obj.value < size
                failed.append(active[-1])
                ctypes.set_last_error(112)
                return 0
            return native_call(*args)
        monkeypatch.setattr(api.k, seam, full)
    else:
        fsync = os.fsync
        def full(fd):
            info = os.fstat(fd)
            for stage in store.folder.glob('.annotshot-stage-*'):
                for path in stage.iterdir():
                    if is_target(path) and (path.stat().st_dev, path.stat().st_ino) == (info.st_dev, info.st_ino) and not failed:
                        if failure == 'partial-write':
                            os.ftruncate(fd, max(1, info.st_size // 2))
                        failed.append(path)
                        raise OSError(errno.ENOSPC, 'No space left on device')
            return fsync(fd)
        monkeypatch.setattr(os, 'fsync', full)
    with pytest.raises(OSError) as error:
        if action == 'capture':
            store.file(image())
        else:
            replace(store, png, archive(text='failed autosave'))
    assert len(failed) == 1
    causes = []
    cause = error.value
    while cause is not None:
        causes.append(cause)
        cause = cause.__cause__
    assert any(getattr(e, 'winerror', None) == 112 if recent._HOST_WINDOWS
               else e.errno == errno.ENOSPC for e in causes), 'disk-full error did not escape the real write road'
    if point == 'temporary':
        assert not failed[0].exists(), 'our failed temp was left unplaced'
    assert (editable.stat().st_dev, editable.stat().st_ino, editable.read_bytes()) == original
    # Space has been freed. Restore exactly the faulted write/flush seam.
    if backend:
        monkeypatch.setattr(backend, 'write', write)
    elif recent._HOST_WINDOWS:
        monkeypatch.setattr(api.k, seam, native_call)
        monkeypatch.setattr(recent._WindowsStage, 'temporary', temporary)
    else:
        monkeypatch.setattr(os, 'fsync', fsync)
    stranded = {p: (p.stat().st_dev, p.stat().st_ino, p.read_bytes())
                for p in store.folder.glob('.annotshot-stage-*/*')}
    if backend is None:
        # A fresh OS process has no leases or Python recovery state from the
        # failure. Its startup must retain the original searchable revision.
        result = subprocess.run([sys.executable, '-B', '-c', '''
import sys, threading
from pathlib import Path
from annotshot import recent
folder, png = map(Path, sys.argv[1:])
store = recent.RecentStore(lambda: folder, keep=1)
assert png in store.files()
assert store.find_annotations('searchable', threading.Event()) == ([png], 0)
print('RECOVERED', flush=True)
''', str(store.folder), str(png)], capture_output=True, text=True, timeout=15,
            cwd=Path(__file__).resolve().parents[1])
        assert result.returncode == 0 and 'RECOVERED' in result.stdout, result.stderr
    peer = recent.RecentStore(lambda: store.folder, keep=1)
    recovered = peer.files()
    retained = {p: expected for p, expected in stranded.items() if p.exists()}
    if len(retained) != len(stranded):
        # A flush failure can leave a complete POSIX journal. Startup may
        # recover that proven capture; torn/unmapped work must stay intact.
        assert backend is None and not recent._HOST_WINDOWS
        assert (failure, point, action) == ('flush', 'record', 'capture')
        assert not retained
        placed = [p for p in recovered if p != png]
        assert len(placed) == 1 and placed[0].read_bytes() == scene.png_bytes(image())
        assert not list(store.folder.glob('.annotshot-stage-*'))
    expiry_notices = []
    with warnings.catch_warnings(record=True) as notices:
        warnings.simplefilter('always')
        first = peer.file(image(), expiry_notice=expiry_notices.append)
        second = peer.file(image(), expiry_notice=expiry_notices.append)
        if retained:
            assert first.exists(), 'unplaced work did not withhold expiry'
            assert len(expiry_notices) == 2
            assert all('may keep more pictures than your limit' in n for n in expiry_notices)
        peer.delete(second)
        assert not second.exists()
        assert peer.find_annotations('searchable', threading.Event()) == ([png], 0)
        if retained:
            gone = peer.clear()
            assert png in gone and first in gone
            assert gone.removed_count == 2 and gone.remaining_count == 0
            assert any(str(p.parent) in gone.message() for p in retained)
            assert notices and any(str(p.parent) in str(n.message) for p in retained for n in notices)
        else:
            assert png in peer.clear()
    assert not peer.files()
    for path, expected in retained.items():
        assert (path.stat().st_dev, path.stat().st_ino, path.read_bytes()) == expected
    if backend:
        assert not backend.handles


@pytest.mark.skipif(os.name == 'nt', reason='POSIX owner publication race')
def test_owner_is_published_only_after_lock_and_header(tmp_path, monkeypatch):
    import fcntl
    store = store_at(tmp_path / 'Recent')
    flock = fcntl.flock
    racing, stolen = [True], []
    def peer_first(fd, flags):
        peer = None
        if racing[0]:
            racing[0] = False
            # The competing reader can discover only a published owner name.
            for path in store.folder.glob('.annotshot-owner-*'):
                if len(path.name.removeprefix('.annotshot-owner-')) != 32:
                    continue
                peer = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
                flock(peer, fcntl.LOCK_EX | fcntl.LOCK_NB)
                stolen.append(path)
                break
        try:
            return flock(fd, flags)
        finally:
            if peer is not None:
                os.close(peer)
    monkeypatch.setattr(fcntl, 'flock', peer_first)
    with recent._Root(store.folder) as root, recent._Stage(root) as stage:
        assert not stolen, 'a peer locked the owner before its writer'
        header = json.loads((store.folder / stage.owner.name).read_bytes())
        assert header['stage'] == list(stage.identity)
        assert header['root'] == list(root.identity)
        with pytest.raises(BlockingIOError):
            recent._StageOwner(root, name=stage.owner.name)
    assert not list(store.folder.iterdir())


@pytest.mark.parametrize('fault', ['listing', 'reparse', 'swapped', 'nonempty', 'busy'])
def test_1803_windows_cleanup_spares_uncertain_stages(tmp_path, monkeypatch, fault):
    api = NativeCalls()
    monkeypatch.setattr(recent, '_HOST_WINDOWS', True)
    monkeypatch.setattr(recent, '_WINDOWS_NATIVE', api)
    store = store_at(tmp_path / 'Recent')
    def block(kind, path):
        if kind == 'delete' and path.name.startswith('.annotshot-stage-'):
            raise PermissionError('busy')
    api.hook = block
    with recent._Root(store.folder) as root, recent._Stage(root) as stage:
        saved = stage.folder
    if fault == 'nonempty':
        (saved / 'foreign').write_bytes(b'foreign')
    if fault == 'swapped':
        saved.rename(saved.with_name('moved-stage'))
        saved.mkdir()
    info = saved.stat()
    if fault == 'reparse':
        api.attributes[(info.st_dev, info.st_ino)] = 0x400
    def refuse(kind, path):
        if path == saved and (kind == 'names' and fault == 'listing'
                              or kind == 'delete' and fault == 'busy'):
            raise PermissionError('uncertain directory')
    api.hook = refuse
    store.files()
    assert saved.exists()
    if fault == 'nonempty':
        assert (saved / 'foreign').read_bytes() == b'foreign'
    assert not api.handles


def test_1803_windows_busy_empty_owned_stage_retried_on_startup(tmp_path, monkeypatch):
    api = NativeCalls()
    monkeypatch.setattr(recent, '_HOST_WINDOWS', True)
    monkeypatch.setattr(recent, '_WINDOWS_NATIVE', api)
    store = store_at(tmp_path / 'Recent')
    def busy(kind, path):
        if kind == 'delete' and path.name.startswith('.annotshot-stage-'):
            raise PermissionError('scanner busy')
    api.hook = busy
    with recent._Root(store.folder) as root, recent._Stage(root) as stage:
        saved = stage.folder
    assert saved.exists()
    api.hook = lambda *a: None
    store.files()
    assert not saved.exists(), 'startup never retried verified empty stage cleanup'
    assert not api.handles
