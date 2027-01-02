"""s81: filing a capture claims no edited picture, lets the lock go between
pictures, and lets an edit in while it cleans up."""
import threading
import time
from pathlib import Path

from PySide6.QtCore import QDateTime, Qt

from annotshot import recent
from annotshot.scene import Document
from test_s3b2 import picture


def make_store(tmp_path):
    folder = tmp_path / 'Recent'
    return recent.RecentStore(lambda: folder, keep=100)


def filed(store, n):
    """n unedited pictures with their filing records, oldest first."""
    start = QDateTime.fromString('2020-01-01T00:00:00.000', Qt.ISODateWithMs)
    return [store.file(picture(20, 10), start.addSecs(i), keep=100) for i in range(n)]


def mark_up(path):
    Document(picture(20, 10)).save(str(path.with_suffix('.annotshot')))


def leftovers(store):
    return sorted(p.name for p in store.folder.iterdir()
                  if p.name.startswith('.annotshot-') or p.name.endswith('.claim-v1')
                  or p.name.endswith('.reserve') or '.pending-' in p.name)


def test_filing_claims_no_edited_picture(qapp, tmp_path, monkeypatch):
    store = make_store(tmp_path)
    old = filed(store, 8)
    edited, plain = old[:5], old[5:]
    for path in edited:
        mark_up(path)
    kept = {p.name: p.read_bytes() for path in edited
            for p in (path, path.with_suffix('.annotshot'))}
    real, claimed = recent._claim, []

    def counted(root, path):
        claimed.append(Path(path).stem)
        return real(root, path)

    monkeypatch.setattr(recent, '_claim', counted)
    new = store.file(picture(20, 10), keep=1)
    assert sorted(claimed) == sorted(p.stem for p in plain), \
        'a picture with an editable copy was claimed'
    assert {name: (store.folder / name).read_bytes() for name in kept} == kept
    assert new.exists() and not any(p.exists() for p in plain)
    # The owner's case: every picture beyond the number is marked up.
    claimed.clear()
    assert store.prune(keep=1) == []
    assert claimed == [], 'pictures that can never be removed were claimed'
    assert {name: (store.folder / name).read_bytes() for name in kept} == kept
    assert leftovers(store) == []


class WatchedLock:
    """Stands in for recent._IO_LOCK and counts each time it is let go completely."""

    def __init__(self, real):
        self.real, self.depth, self.let_go = real, 0, 0

    def __enter__(self):
        self.real.__enter__()
        self.depth += 1
        return self

    def __exit__(self, *exc):
        self.depth -= 1
        if self.depth == 0:
            self.let_go += 1
        return self.real.__exit__(*exc)

    def __getattr__(self, name):
        return getattr(self.real, name)


def test_filing_lets_the_lock_go_between_pictures(qapp, tmp_path, monkeypatch):
    store = make_store(tmp_path)
    old = filed(store, 5)
    watched = WatchedLock(recent._IO_LOCK)
    monkeypatch.setattr(recent, '_IO_LOCK', watched)
    path = store.reserve()
    state = recent.capture_source(path)
    real, seen = recent._claim, []

    def counted(root, claimed):
        seen.append((watched.let_go, watched.depth, state.filing_done.is_set(),
                     str(path) in recent._RESERVED))
        return real(root, claimed)

    monkeypatch.setattr(recent, '_claim', counted)
    assert store.file(picture(20, 10), path=path, keep=1) == path
    assert len(seen) == 5 and not any(p.exists() for p in old)
    assert all(depth >= 1 for _, depth, _, _ in seen), 'a claim was made outside the lock'
    let_go = [entry[0] for entry in seen]
    assert all(later > earlier for earlier, later in zip(let_go, let_go[1:])), \
        'the lock was held from one picture to the next'
    assert seen[0][2] and not seen[0][3], \
        'the clean-up began before the new capture counted as filed'
    assert leftovers(store) == []


def test_edit_begun_during_the_clean_up_gets_in_and_keeps_its_picture(qapp, tmp_path, monkeypatch):
    store = make_store(tmp_path)
    old = filed(store, 6)
    target = old[0]                   # the clean-up takes the newest first, so this is last
    kept = target.read_bytes()
    real = recent._claim
    walking, editing = threading.Event(), threading.Event()
    worker = []

    def counted(root, path):
        if worker and threading.current_thread() is worker[0] and not walking.is_set():
            walking.set()             # the first picture's turn, with the lock held
            assert editing.wait(10)
            time.sleep(0.5)           # by now the edit is waiting for the lock
        return real(root, path)

    monkeypatch.setattr(recent, '_claim', counted)
    result = []

    def file_one():
        try:
            result.append(store.file(picture(20, 10), keep=1))
        except BaseException as error:    # noqa: BLE001 - the test reports it
            result.append(error)

    thread = threading.Thread(target=file_one, daemon=True)
    worker.append(thread)
    thread.start()
    assert walking.wait(10)
    editing.set()
    hold = refused = None
    try:
        hold = recent.pending_edit(target)
    except OSError as error:
        refused = error
    thread.join(20)
    assert not thread.is_alive()
    try:
        assert result and isinstance(result[0], Path), result
        assert refused is None and target.exists(), \
            f'the edit waited for the whole clean-up and lost its picture: {refused}'
        assert target.read_bytes() == kept
        assert not any(p.exists() for p in old[1:]), 'the other old pictures still go'
    finally:
        if hold is not None:
            recent.finish_edits(target, [hold], abandon=True)
    assert leftovers(store) == []


def test_two_filings_at_once_keep_the_newest(qapp, tmp_path, monkeypatch):
    store = make_store(tmp_path)
    start = QDateTime.fromString('2020-01-01T00:00:00.000', Qt.ISODateWithMs)
    first, second = store.reserve(start), store.reserve(start.addSecs(1))
    real = recent.RecentStore.prune
    other, result = [], []

    def file_second():
        try:
            result.append(store.file(picture(20, 10), path=second, keep=1))
        except BaseException as error:    # noqa: BLE001 - the test reports it
            result.append(error)

    def prune(self, **kwargs):
        if kwargs.get('arrival') == first and not other:
            # The first capture is filed and its clean-up is about to list.
            # A second filing gets one second to slip in ahead of that listing.
            other.append(threading.Thread(target=file_second, daemon=True))
            other[0].start()
            other[0].join(1)
        return real(self, **kwargs)

    monkeypatch.setattr(recent.RecentStore, 'prune', prune)
    assert store.file(picture(20, 10), path=first, keep=1) == first
    assert other, 'the first filing never reached its clean-up'
    other[0].join(20)
    assert not other[0].is_alive()
    assert result == [second], result
    assert second.exists(), "the newest capture was removed by an older capture's clean-up"
    assert not first.exists(), 'with one to keep, the older capture still goes'
    assert leftovers(store) == []
