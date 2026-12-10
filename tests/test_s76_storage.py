"""Round E: private settings, stray entries, lease contention and filing results.

Windows tests run the production handle backend against the existing native
call model. They are not real Windows or desktop proofs.
"""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from annotshot import recent
from annotshot.capture import CaptureResult
from annotshot.items import RectItem
from test_s3b2 import picture
from test_s54_stage3_count import w, settle, seed, symlink, overwrite_existing
from test_s57_windows_recent import win, when
from test_s73_roundB_recover import backend, strand_work, work_versions


def test_1752_real_qsettings_fallbacks_are_not_profile_keys(tmp_path):
    # Run in a child so QSettings.setPath cannot change the suite's defaults.
    # Both scope directories are disposable; no native preferences are touched.
    code = '''import sys
from pathlib import Path
from PySide6.QtCore import QSettings
from annotshot import recent
folder = Path(sys.argv[1])
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(folder / 'user'))
QSettings.setPath(QSettings.IniFormat, QSettings.SystemScope, str(folder / 'system'))
global_settings = QSettings(QSettings.IniFormat, QSettings.SystemScope, 'ScopeTest', 'App')
global_settings.setValue('global/value', 17)
global_settings.sync()
s = QSettings(QSettings.IniFormat, QSettings.UserScope, 'ScopeTest', 'App')
assert s.allKeys() == ['global/value']
assert recent.fresh_profile(s, folder / 'Recent')
assert s.fallbacksEnabled() and s.value('global/value', type=int) == 17
s.setValue('own/value', 1)
s.sync()
assert not recent.fresh_profile(s, folder / 'Recent')
assert s.fallbacksEnabled()
s.setFallbacksEnabled(False)
assert not recent.fresh_profile(s, folder / 'Recent')
assert not s.fallbacksEnabled()
print('isolated fallback scopes passed')
'''
    result = subprocess.run([sys.executable, '-B', '-c', code, str(tmp_path)],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert 'isolated fallback scopes passed' in result.stdout


@pytest.mark.parametrize('enabled', [False, True])
@pytest.mark.parametrize('fault', [False, True])
def test_1752_inventory_restores_prior_settings_policy(tmp_path, enabled, fault):
    class Settings:
        def __init__(self):
            self.enabled = enabled
        def fallbacksEnabled(self):
            return self.enabled
        def setFallbacksEnabled(self, value):
            self.enabled = value
        def allKeys(self):
            assert not self.enabled
            if fault:
                raise OSError('profile inventory denied')
            return []
    settings = Settings()
    assert recent.fresh_profile(settings, tmp_path / 'Recent') is (not fault)
    assert settings.enabled is enabled
    (tmp_path / 'Recent').mkdir()
    (tmp_path / 'Recent' / 'foreign').write_bytes(b'keep')
    assert not recent.fresh_profile(settings, tmp_path / 'Recent')
    assert settings.enabled is enabled


def test_1752_unknown_settings_inventory_is_not_a_fresh_profile(tmp_path):
    settings = SimpleNamespace(allKeys=lambda: [])
    assert not recent.fresh_profile(settings, tmp_path / 'Recent')


@pytest.mark.parametrize('target', ['spin', 'lineEdit'])
def test_1791_wheel_requires_focus(w, qapp, target):
    w.show()
    qapp.processEvents()
    spin = w.welcome.count_control.spin
    other = w.welcome.capture_bar.capture_button
    other.setFocus()
    qapp.processEvents()
    assert not spin.hasFocus() and not spin.lineEdit().hasFocus()
    before = w.capture_count()
    commits = []
    spin.committed.connect(commits.append)
    def scroll(receiver):
        event = QWheelEvent(QPointF(3, 3), QPointF(3, 3), QPoint(), QPoint(0, 120),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(receiver, event)
    assert spin.focusPolicy() == Qt.StrongFocus
    scroll(spin if target == 'spin' else spin.lineEdit())
    assert w.capture_count() == before and not commits
    spin.setFocus()
    qapp.processEvents()
    scroll(spin)
    assert w.capture_count() > before and commits


@pytest.mark.parametrize('backend', ['host', 'windows-model'])
def test_1795_stray_directories_do_not_hide_file_or_authorize_deletion(
        w, request, backend):
    if backend == 'windows-model':
        request.getfixturevalue('win')
    store = w.recent_store
    old = store.file(picture(), when(2020), keep=100)
    directory = store.folder / 'foreign.png'
    directory.mkdir()
    (directory / 'sentinel').write_bytes(b'keep directory contents')
    edit_dir = store.folder / 'foreign-edit.annotshot'
    edit_dir.mkdir()
    assert store.files() == [old]
    assert len(store.library_snapshot().captures) == 1
    arrival = store.file(picture(), when(2021), keep=1)
    assert arrival.exists() and not old.exists()
    assert store.clear() == [arrival]
    assert (directory / 'sentinel').read_bytes() == b'keep directory contents'
    assert edit_dir.is_dir()


def test_1802_windows_skips_foreign_spellings_and_keeps_ordinary_guards(w, win):
    store = w.recent_store
    old = store.file(picture(), when(2020), keep=100)
    foreign_names = ('foreign.png.', 'foreign.annotshot ', 'a:b.png')
    # Win32 path calls normalize trailing dots/spaces and interpret colons as
    # streams. Supply those native enumeration names at the existing OS seam;
    # POSIX hosts can additionally prove the real directory bytes survive.
    strays = [store.folder / n for n in foreign_names] if os.name != 'nt' else []
    for path in strays:
        path.write_bytes(b'foreign sentinel')
    native_names = win.names
    def names(handle):
        found = native_names(handle)
        if win.handles[handle].path == store.folder:
            found += [n for n in foreign_names if n not in found]
        return found
    win.names = names
    assert store.files() == [old]
    new = store.file(picture(), when(2021), keep=1)
    assert not old.exists() and store.files() == [new]
    store.clear()
    assert all(p.read_bytes() == b'foreign sentinel' for p in strays)
    with recent._Root(store.folder) as root:
        for name in ('x.', 'x ', '../x', 'x:y', 'x\\y', '\x00'):
            with pytest.raises(OSError):
                root.stat(name)


@pytest.mark.parametrize('protection', ['none', 'claim', 'pending', 'reserve', 'busy', 'bytes', 'link'])
def test_1804_orphan_placeholder_is_skipped_only_when_idle(w, win, tmp_path, protection):
    store = w.recent_store
    store.folder.mkdir(parents=True, exist_ok=True)
    ghost = store.folder / '2020-01-01T00-00-00-000.annotshot'
    target = tmp_path / 'outside.annotshot'
    if protection == 'link':
        target.write_bytes(b'outside sentinel')
        symlink(ghost, target)
    else:
        ghost.write_bytes(b'marks' if protection == 'bytes' else b'')
    marker = None
    if protection in ('claim', 'pending', 'reserve'):
        name = (recent._claim_name(ghost) if protection == 'claim' else
                ghost.stem + '.pending-peer' if protection == 'pending' else
                '.' + ghost.with_suffix('.png').name + '.reserve')
        marker = store.folder / name
        marker.write_bytes(b'peer protection')
    if protection == 'busy':
        win.busy.add(str(ghost))
    visible = protection != 'none'
    assert bool(store.files()) is visible
    snapshot = store.library_snapshot()
    assert bool(snapshot.captures) is visible
    matches, skipped = store.find_annotations('test', threading.Event())
    assert not matches and skipped == int(visible)
    if protection == 'none':
        assert store.clear() == []
    assert ghost.is_symlink() if protection == 'link' else ghost.read_bytes() == (b'marks' if protection == 'bytes' else b'')
    if marker:
        assert marker.read_bytes() == b'peer protection'
    if protection == 'link':
        assert target.read_bytes() == b'outside sentinel'


def test_1804_ignored_placeholder_still_reserves_its_stem(w, win):
    store = w.recent_store
    store.folder.mkdir(parents=True, exist_ok=True)
    ghost = store.folder / recent.stamp_name(when(2020))
    ghost = ghost.with_suffix('.annotshot')
    ghost.write_bytes(b'')
    path = store.file(picture(), when(2020), keep=1)
    assert path.stem != ghost.stem and ghost.read_bytes() == b''


@pytest.mark.parametrize('changed', [False, True])
def test_1804_placeholder_admission_checks_version_without_reading_contents(w, win, changed):
    store = w.recent_store
    store.folder.mkdir(parents=True, exist_ok=True)
    ghost = store.folder / 'foreign.annotshot'
    ghost.write_bytes(b'')
    native_open, native_read = win.open, win.read
    def open_file(parent, name, **kwargs):
        if changed and name == ghost.name and not kwargs.get('metadata'):
            ghost.write_bytes(b'new marks arrived before pin')
        return native_open(parent, name, **kwargs)
    reads = []
    def read(handle):
        reads.append(win.handles[handle].path)
        return native_read(handle)
    win.open, win.read = open_file, read
    assert store.files() == ([ghost] if changed else [])
    assert ghost not in reads
    assert ghost.read_bytes() == (b'new marks arrived before pin' if changed else b'')


def test_1805_slow_open_does_not_hold_bookkeeping_lock(w, win):
    store = w.recent_store
    first, other = seed(store, 2)
    opened, release = threading.Event(), threading.Event()
    calls = []
    native_open = win.open
    def slow(parent, name, **kwargs):
        if name == first.name and not kwargs.get('metadata'):
            calls.append(first)
            opened.set()
            assert release.wait(3), 'slow-open release timeout'
        return native_open(parent, name, **kwargs)
    win.open = slow
    with recent._Root(store.folder) as root, ThreadPoolExecutor(3) as pool:
        def pin():
            with root.pin(first.name) as (data, _, _):
                return data
        future = pool.submit(pin)
        try:
            assert opened.wait(2)
            # An unrelated metadata read must complete while open is paused.
            assert pool.submit(root.stat, other.name).result(timeout=1).st_size > 0
            assert pool.submit(root.stat, first.name).result(timeout=1).st_size > 0
            # A second mutable admission of the SAME key must not call open.
            blocked = pool.submit(pin)
            with pytest.raises(PermissionError, match='busy'):
                blocked.result(timeout=1)
            assert len(calls) == 1
        finally:
            release.set()
        assert future.result(timeout=2) == first.read_bytes()
    assert not recent._WINDOWS_OPENING and not recent._WINDOWS_LEASES


def test_1805_cleanup_callbacks_run_outside_bookkeeping_lock(w, win):
    png = w.recent_store.file(picture(), when(2020))
    with recent._Root(png.parent) as root, ThreadPoolExecutor(1) as pool:
        with root._lease(png.name) as handle:
            # A stage's after-close callback can itself perform native opens.
            # An unrelated metadata read must be able to finish from there.
            handle.after_close.append(lambda:
                pool.submit(root.stat, png.name).result(timeout=1))
    assert handle.closed


def test_1805_failed_open_retires_pending_key(w, win):
    png = w.recent_store.file(picture(), when(2020))
    def denied(event, path):
        if event == 'open' and path == png:
            raise OSError('open failed')
    win.hook = denied
    with recent._Root(png.parent) as root:
        with pytest.raises(OSError, match='open failed'):
            root.read(png.name)
        assert not recent._WINDOWS_OPENING
        win.hook = lambda *a: None
        assert root.read(png.name)[0] == png.read_bytes()


@pytest.mark.parametrize('operation', ['clear', 'file', 'prune', 'find'])
def test_1806_many_busy_files_share_one_wait_budget(w, win, monkeypatch, operation):
    store = w.recent_store
    paths = seed(store, 5)
    if operation == 'find':
        paths = [p.with_suffix('.annotshot') for p in paths]
        for p in paths:
            p.write_bytes(b'not a readable archive')
    before = {p: p.read_bytes() for p in paths}
    win.busy.update(str(p) for p in paths)
    elapsed, sleeps = [0.0], []
    def sleep(seconds):
        assert 0 < seconds <= 0.025
        elapsed[0] += seconds
        sleeps.append(seconds)
    monkeypatch.setattr(recent, 'time', SimpleNamespace(
        monotonic=lambda: elapsed[0], sleep=sleep, time_ns=time.time_ns))
    if operation == 'clear':
        with pytest.raises(OSError, match='Could not remove all'):
            store.clear()
    elif operation == 'file':
        notices = []
        new = store.file(picture(), when(2025), keep=1, expiry_notice=notices.append)
        assert new.exists() and len(notices) == 1 and 'Capture kept' in notices[0]
    elif operation == 'prune':
        assert store.prune(keep=1) == []
    else:
        assert store.find_annotations('anything', threading.Event()) == ([], 5)
    assert sleeps and 0.25 <= elapsed[0] <= 0.251
    assert all(p.read_bytes() == data for p, data in before.items())


def test_1806_first_transient_conflict_spends_the_only_retry(w, win, monkeypatch):
    store = w.recent_store
    paths = seed(store, 4)
    first = store.library_snapshot().captures[0].path
    win.busy.update(str(p) for p in paths)
    elapsed, sleeps = [0.0], []
    def sleep(seconds):
        elapsed[0] += seconds
        sleeps.append(seconds)
    def transient(event, path):
        if event == 'open' and path == first and elapsed[0] >= 0.1:
            win.busy.discard(str(first))
    win.hook = transient
    monkeypatch.setattr(recent, 'time', SimpleNamespace(
        monotonic=lambda: elapsed[0], sleep=sleep, time_ns=time.time_ns))
    with pytest.raises(OSError) as failed:
        store.clear()
    assert failed.value.removed == [first]
    assert 0.1 <= sum(sleeps) < 0.125
    assert all(p.exists() for p in paths if p != first)
    # A new top-level operation gets a new allowance, even on this thread.
    before = elapsed[0]
    with pytest.raises(OSError):
        store.clear()
    assert elapsed[0] - before == pytest.approx(0.25, abs=0.001)


def test_1802_stray_private_stage_names_still_withhold_recovery_authority(w, win):
    store = w.recent_store
    store.folder.mkdir(parents=True, exist_ok=True)
    with recent._Root(store.folder) as root:
        stage = recent._Stage(root)
        foreign = stage.folder / 'unmapped'
        foreign.write_bytes(b'retained private sentinel')
        native_names = win.names
        def names(handle):
            found = native_names(handle)
            return found + ['unmapped.'] if win.handles[handle].path == stage.folder else found
        win.names = names
        with pytest.raises(OSError, match='ordinary name'):
            stage.names()
        stage.__exit__(None, None, None)
    with pytest.warns(RuntimeWarning, match='retained recovery work'):
        assert store.recover()
    assert foreign.read_bytes() == b'retained private sentinel'


@pytest.mark.parametrize('wait', [False, True])
@pytest.mark.parametrize('fault', ['read-only', 'case-sensitive', 'busy', 'receipt'])
def test_1807_success_refreshes_and_warns_without_filing_failure(w, qapp, win, wait, fault):
    store = w.recent_store
    old = store.file(picture(), when(2020), keep=100)
    original = old.read_bytes()
    if fault == 'read-only':
        old.chmod(0o444)
    elif fault == 'case-sensitive':
        win.case_flags = 1
    elif fault == 'busy':
        win.busy.add(str(old))
    else:
        overwrite_existing(store.folder / recent._receipt_name(old), b'bad record')
    new = store.reserve(when(2025))
    filed, failed, notices = [], [], []
    w.recent.filingFinished.connect(filed.append)
    w.recent.filingFailed.connect(failed.append)
    w.recent.expiryWarning.connect(notices.append)
    try:
        w.recent.file_capture(picture(), path=new, keep=1, wait=wait)
        settle(qapp)
        assert filed == [str(new)] and not failed
        assert len(notices) == 1 and 'Capture kept' in notices[0]
        assert w.statusBar().currentMessage() == notices[0]
        assert str(new) in w.recent.paths()
        assert old.read_bytes() == original and new.is_file()
        assert (store.folder / recent._receipt_name(new)).is_file()
    finally:
        old.chmod(0o666)


def test_1807_expiry_warning_keeps_capture_source_and_edit_guarantees(w, qapp, win):
    old = w.recent_store.file(picture(), when(2020), keep=100)
    win.case_flags = 1
    w.set_capture_count(1)
    w._capture_done(CaptureResult(picture()))
    settle(qapp)
    doc = w.doc
    path = doc.path
    assert path and recent.png_for(path).exists()
    assert 'Capture kept' in w.statusBar().currentMessage()
    assert str(recent.png_for(path)) in w.recent.paths()
    doc.add_items([RectItem()])
    w._autosave_timer.stop()
    assert w.autosave_now()
    settle(qapp)
    assert w.doc is doc and doc.path == path and not doc.needs_write()
    assert Path(path).is_file() and old.exists()


def test_1807_store_returns_path_and_expiry_warning(w, win):
    store = w.recent_store
    old = store.file(picture(), when(2020), keep=100)
    win.case_flags = 1
    with pytest.warns(RuntimeWarning, match='Capture kept'):
        new = store.file(picture(), when(2021), keep=1)
    assert isinstance(new, Path) and old.exists() and new.exists()


def test_1807_publication_failure_still_fails_and_does_not_rotate(w, qapp, win, monkeypatch):
    store = w.recent_store
    old = store.file(picture(), when(2020), keep=100)
    publish = recent._WindowsRoot.publish
    def deny(self, temporary, name, source=None):
        if name.endswith('.png'):
            raise PermissionError('PNG publication denied')
        return publish(self, temporary, name, source)
    monkeypatch.setattr(recent._WindowsRoot, 'publish', deny)
    filed, failed, notices = [], [], []
    w.recent.filingFinished.connect(filed.append)
    w.recent.filingFailed.connect(failed.append)
    w.recent.expiryWarning.connect(notices.append)
    w.recent.file_capture(picture(), keep=1)
    settle(qapp)
    assert not filed and not notices and len(failed) == 1
    assert 'Could not keep' in failed[0] and old.exists()


@pytest.mark.parametrize('wait', [False, True])
@pytest.mark.parametrize('kind', ['legacy-capture.tmp', 'legacy-editable.tmp', 'legacy-previous',
                                 'capture.tmp', 'editable.tmp', 'torn-record'])
def test_retained_work_repeated_filing_reaches_status(w, qapp, backend, wait, kind):
    store = w.recent_store
    first = store.file(picture(), when(2020), keep=100)
    stage = strand_work(store.folder, kind)
    original = work_versions(stage)
    filed, failed, notices = [], [], []
    w.recent.filingFinished.connect(filed.append)
    w.recent.filingFailed.connect(failed.append)
    w.recent.expiryWarning.connect(notices.append)
    for index in range(3):
        new = store.reserve(when(2021 + index))
        w.recent.file_capture(picture(), path=new, keep=1, wait=wait)
        settle(qapp)
        assert filed[-1] == str(new) and not failed
        assert len(notices) == index + 1
        assert str(stage) in notices[-1] and 'may keep more pictures than your limit' in notices[-1]
        assert w.statusBar().currentMessage() == notices[-1]
        assert first.exists() and str(new) in w.recent.paths()
        assert work_versions(stage) == original
    assert len(store.files()) == 4
    if backend:
        assert not backend.handles


@pytest.mark.parametrize('wait', [False, True])
def test_retained_work_and_expiry_failure_share_visible_notice(w, qapp, backend, wait):
    store = w.recent_store
    first = store.file(picture(), when(2020), keep=100)
    stage = strand_work(store.folder, 'legacy-capture.tmp')
    original = work_versions(stage)
    overwrite_existing(store.folder / recent._receipt_name(first), b'torn receipt')
    notices, failed = [], []
    w.recent.expiryWarning.connect(notices.append)
    w.recent.filingFailed.connect(failed.append)
    w.recent.file_capture(picture(), keep=1, wait=wait)
    settle(qapp)
    assert not failed and len(notices) == 1
    assert str(stage) in notices[0] and 'may keep more pictures than your limit' in notices[0]
    assert 'unreadable Recent filing record' in notices[0]
    assert w.statusBar().currentMessage() == notices[0]
    assert first.exists() and work_versions(stage) == original
    assert len(store.files()) == 2
    if backend:
        assert not backend.handles


def test_cleanup_details_survive_status_timeout_until_next_clean_filing(w, qapp, monkeypatch):
    store = w.recent_store
    store.file(picture(), when(2020))
    stage = strand_work(store.folder, 'legacy-capture.tmp')
    pane = w.recent
    assert pane.expiry_details.isHidden()
    with pytest.warns(RuntimeWarning):
        pane.file_capture(picture(), keep=1, wait=True)
        w.statusBar().clearMessage()
        pane.refresh()
    assert not pane.expiry_details.isHidden()
    messages = []
    monkeypatch.setattr(recent.QMessageBox, 'exec',
                        lambda box: messages.append(box.detailedText()))
    pane.expiry_details.click()
    assert len(messages) == 1 and str(stage) in messages[0]
    stage.rename(store.folder.parent / 'preserved-test-fixture')
    pane.file_capture(picture(), keep=1, wait=True)
    assert pane.expiry_details.isHidden()
    assert len(store.files()) == 1
