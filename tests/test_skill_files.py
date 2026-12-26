"""Skill installation, conditional updates and competing writers in private homes."""
from __future__ import annotations

import os

import pytest

from annotshot import recent, skill_files as files


PARTS = (".agents", "skills", "annotshot")
OLD = b"previous revision"
NEW = "Étape suivante\n".encode()
MINE = b"my own edits"
posix = pytest.mark.skipif(os.name == "nt", reason="POSIX rename races")


@pytest.fixture
def home(tmp_path):
    directory = tmp_path / "My Hôme 漢字"
    directory.mkdir()
    return directory


@pytest.fixture
def target(home):
    return home.joinpath(*PARTS, "SKILL.md")


@pytest.fixture
def windows(monkeypatch):
    # Exercise the native handle calls on all CI hosts. The ordinary tests
    # also run against real Windows handles on Windows.
    from test_s57_windows_recent import NativeCalls
    api = NativeCalls()
    monkeypatch.setattr(recent, "_HOST_WINDOWS", True)
    monkeypatch.setattr(recent, "_windows_native", lambda: api)
    yield api
    assert not api.handles


def test_read_install_update_remove_and_keep_neighbors(home, target):
    assert files.read(home, PARTS) is None
    assert list(home.iterdir()) == []
    files.change(home, PARTS, None, OLD)
    assert files.read(home, PARTS) == OLD
    neighbor = target.with_name("my notes")
    neighbor.write_bytes(MINE)
    files.change(home, PARTS, OLD, NEW)
    assert files.read(home, PARTS) == NEW
    files.change(home, PARTS, NEW, None)
    assert files.read(home, PARTS) is None
    assert list(target.parent.iterdir()) == [neighbor]
    assert neighbor.read_bytes() == MINE


@pytest.mark.parametrize("expected,replacement", [(None, NEW), (OLD, NEW), (OLD, None)])
def test_competing_revision_wins(home, target, expected, replacement):
    files.change(home, PARTS, None, MINE)
    with pytest.raises(OSError):
        files.change(home, PARTS, expected, replacement)
    assert target.read_bytes() == MINE


@pytest.mark.parametrize("parts", [(), ("..",), ("a/b",), ("a\\b",), ("C:",), ("",)])
def test_reject_escaped_target(home, parts):
    with pytest.raises(OSError):
        files.change(home, parts, None, NEW)
    assert list(home.iterdir()) == []


@pytest.mark.parametrize("level", range(4))
def test_refuse_every_link(home, target, tmp_path, level):
    outside = tmp_path / "outside"
    outside.mkdir()
    link = home.joinpath(*(*PARTS, "SKILL.md")[:level + 1])
    link.parent.mkdir(parents=True, exist_ok=True)
    if link == target:
        other = outside / "mine"
        other.write_bytes(MINE)
    else:
        other = outside
    try:
        link.symlink_to(other, target_is_directory=other.is_dir())
    except OSError as exc:
        pytest.skip(f"symlink unavailable: {exc}")
    with pytest.raises(OSError):
        files.read(home, PARTS)
    for expected, replacement in [(None, NEW), (MINE, NEW), (MINE, None)]:
        with pytest.raises(OSError):
            files.change(home, PARTS, expected, replacement)
    assert link.is_symlink()
    if link == target:
        assert other.read_bytes() == MINE
    else:
        assert list(outside.iterdir()) == []


def test_refuse_oversize_and_directory(home, target):
    target.mkdir(parents=True)
    with pytest.raises(OSError):
        files.read(home, PARTS)
    target.rmdir()
    target.write_bytes(b"x" * (files.MAX_BYTES + 1))
    with pytest.raises(OSError):
        files.read(home, PARTS)


@posix
@pytest.mark.parametrize("replacement", [NEW, None])
@pytest.mark.parametrize("swap", ["edit", "replace", "symlink"])
def test_recheck_after_move_restores_a_changed_entry(home, target, tmp_path, monkeypatch,
                                                    replacement, swap):
    files.change(home, PARTS, None, OLD)
    peer = tmp_path / "peer"
    peer.write_bytes(MINE)
    move = files._move

    def race(src, name, dest, new):
        if name == files.NAME:
            if swap == "edit":
                target.write_bytes(MINE)
            elif swap == "replace":
                # Even an identical substitute has a different identity.
                peer.write_bytes(OLD)
                peer.replace(target)
            else:
                target.unlink()
                target.symlink_to(peer)
        move(src, name, dest, new)

    monkeypatch.setattr(files, "_move", race)
    with pytest.raises(OSError):
        files.change(home, PARTS, OLD, replacement)
    assert target.read_bytes() == (OLD if swap == "replace" else MINE)
    assert target.is_symlink() == (swap == "symlink")
    assert list(target.parent.iterdir()) == [target]


@posix
@pytest.mark.parametrize("expected", [None, OLD])
def test_exclusive_publication_preserves_arrival_and_reports_recovery(
        home, target, monkeypatch, expected):
    if expected:
        files.change(home, PARTS, None, expected)
    move = files._move

    def race(src, name, dest, new):
        if name == "new":
            target.write_bytes(MINE)
        move(src, name, dest, new)

    monkeypatch.setattr(files, "_move", race)
    with pytest.raises(OSError) as error:
        files.change(home, PARTS, expected, NEW)
    assert target.read_bytes() == MINE
    if expected:
        saved, = target.parent.glob(".annotshot-*/previous")
        assert saved.read_bytes() == OLD
        assert str(saved.parent) in str(error.value)


@posix
def test_failed_publication_restores_original_without_leftovers(home, target, monkeypatch):
    files.change(home, PARTS, None, OLD)
    move = files._move

    def fail(src, name, dest, new):
        if name == "new":
            raise PermissionError("publication blocked")
        move(src, name, dest, new)

    monkeypatch.setattr(files, "_move", fail)
    with pytest.raises(OSError, match="publication blocked"):
        files.change(home, PARTS, OLD, NEW)
    assert target.read_bytes() == OLD
    assert list(target.parent.iterdir()) == [target]


@posix
def test_late_edit_to_parked_inode_survives_publication(home, target, monkeypatch):
    files.change(home, PARTS, None, OLD)
    move = files._move
    with target.open("r+b") as editor:
        def race(src, name, dest, new):
            move(src, name, dest, new)
            if name == "new":
                editor.write(MINE)
                editor.truncate()
                editor.flush()

        monkeypatch.setattr(files, "_move", race)
        with pytest.raises(OSError, match="retained"):
            files.change(home, PARTS, OLD, NEW)
    assert target.read_bytes() == NEW
    saved, = target.parent.glob(".annotshot-*/previous")
    assert saved.read_bytes() == MINE


@posix
def test_parent_swap_cannot_redirect_updates(home, target, tmp_path, monkeypatch):
    files.change(home, PARTS, None, OLD)
    outside = tmp_path / "outside"
    outside.mkdir()
    foreign = outside / files.NAME
    foreign.write_bytes(MINE)
    moved = target.parent.with_name("moved")
    move = files._move

    def race(src, name, dest, new):
        if name == files.NAME:
            target.parent.rename(moved)
            target.parent.symlink_to(outside, target_is_directory=True)
        move(src, name, dest, new)

    monkeypatch.setattr(files, "_move", race)
    with pytest.raises(OSError):
        files.change(home, PARTS, OLD, NEW)
    assert foreign.read_bytes() == MINE
    assert list(outside.iterdir()) == [foreign]
    assert (moved / files.NAME).read_bytes() == OLD


def test_windows_pins_ancestors_and_denies_competing_writes(home, target, windows):
    files.change(home, PARTS, None, OLD)
    attempts = []

    def race(event, path):
        if event == "rename" and path.name.startswith(".annotshot-old-"):
            for entry, op in [(target, "write"), (target, "replace"), (target.parent, "exchange")]:
                with pytest.raises(PermissionError):
                    windows.compete(entry, op)
                attempts.append(op)

    windows.hook = race
    files.change(home, PARTS, OLD, NEW)
    assert attempts == ["write", "replace", "exchange"]
    assert files.read(home, PARTS) == NEW
    files.change(home, PARTS, NEW, None)
    assert list(target.parent.iterdir()) == []


@pytest.mark.parametrize("leaf", [False, True])
def test_windows_refuses_reparse_attributes(home, target, windows, leaf):
    files.change(home, PARTS, None, OLD)
    stat = (target if leaf else target.parent).stat()
    windows.attributes[stat.st_dev, stat.st_ino] = 0x400
    with pytest.raises(OSError):
        files.read(home, PARTS)
    with pytest.raises(OSError):
        files.change(home, PARTS, OLD, NEW)
    assert target.read_bytes() == OLD


def test_windows_competing_rename_preserves_both_files(home, target, windows):
    files.change(home, PARTS, None, OLD)

    def race(event, path):
        if event == "rename" and path == target and not path.exists():
            path.write_bytes(MINE)

    windows.hook = race
    with pytest.raises(OSError) as error:
        files.change(home, PARTS, OLD, NEW)
    assert target.read_bytes() == MINE
    previous, = target.parent.glob(".annotshot-old-*")
    assert previous.read_bytes() == OLD
    assert str(previous) in str(error.value)


def test_windows_failed_publication_restores_original(home, target, windows):
    files.change(home, PARTS, None, OLD)

    def fail(event, path):
        if event == "rename" and path == target:
            windows.hook = lambda *_: None
            raise PermissionError("publication blocked")

    windows.hook = fail
    with pytest.raises(OSError, match="publication blocked"):
        files.change(home, PARTS, OLD, NEW)
    assert target.read_bytes() == OLD
    assert list(target.parent.iterdir()) == [target]
