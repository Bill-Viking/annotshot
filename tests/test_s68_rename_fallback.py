"""POSIX no-replace moves when the filesystem refuses native rename flags."""
import ctypes
import errno
import os

import pytest
from PySide6.QtCore import QDateTime, Qt

from annotshot import recent
from annotshot.items import RectItem
from annotshot.scene import Document
from test_s54_stage3_count import w, settle, seed
from test_s3b2 import picture


pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX rename fallback")


def fail_rename(monkeypatch, number=errno.EINVAL):
    calls = []
    def refused(*args):
        calls.append(args)
        ctypes.set_errno(number)
        return -1
    monkeypatch.setattr(recent, "_native_rename", refused)
    return calls


@pytest.fixture
def roots(tmp_path):
    source, destination = tmp_path / "source", tmp_path / "destination"
    source.mkdir()
    destination.mkdir()
    (source / "original").write_bytes(b"source bytes")
    with recent._Root(source) as src, recent._Root(destination) as dst:
        yield src, dst


def test_einval_two_autosaves_expiry_delete_and_clear(w, qapp, monkeypatch):
    calls = fail_rename(monkeypatch)
    store = w.recent_store
    victim, edited = seed(store, 2)
    pixels = edited.read_bytes()
    assert w.open_recent(str(edited))
    archives = []
    for number in (1, 2):
        w.doc.add_items([RectItem()])
        assert w.autosave_now()
        settle(qapp)
        assert not w.doc.needs_write()
        assert edited.read_bytes() == pixels
        archives.append(edited.with_suffix(".annotshot").read_bytes())
        assert len(Document.load(edited.with_suffix(".annotshot")).annotation_items()) == number
    assert archives[0] != archives[1]
    arrival = store.file(picture(30, 20), QDateTime.fromString(
        '2020-01-01T00:00:02.000', Qt.ISODateWithMs), keep=1)
    assert not victim.exists() and not victim.with_suffix(".annotshot").exists()
    assert set(store.files()) == {edited, arrival}
    assert edited.read_bytes() == pixels
    store.delete(edited)
    assert not edited.exists() and not edited.with_suffix(".annotshot").exists()
    assert store.files() == [arrival]
    assert store.clear() == [arrival]
    assert not store.files()
    assert not list(store.folder.iterdir())
    assert calls


@pytest.mark.parametrize("number", sorted({errno.EINVAL, errno.ENOTSUP,
                                         errno.EOPNOTSUPP, errno.ENOSYS}))
def test_supported_fallback_errnos_move_without_replacement(roots, monkeypatch, number):
    src, dst = roots
    fail_rename(monkeypatch, number)
    recent._rename_noreplace(src, "original", dst, "moved")
    assert not (src.folder / "original").exists()
    assert (dst.folder / "moved").read_bytes() == b"source bytes"


def test_taken_destination_keeps_both_files(roots, monkeypatch):
    src, dst = roots
    (dst.folder / "moved").write_bytes(b"destination bytes")
    fail_rename(monkeypatch)
    with pytest.raises(FileExistsError) as caught:
        recent._rename_noreplace(src, "original", dst, "moved")
    assert caught.value.errno == errno.EEXIST
    assert (src.folder / "original").read_bytes() == b"source bytes"
    assert (dst.folder / "moved").read_bytes() == b"destination bytes"


@pytest.mark.parametrize("link_errno", [errno.EXDEV, errno.EPERM, errno.EISDIR])
def test_link_failure_raises_original_rename_error(roots, monkeypatch, link_errno):
    src, dst = roots
    fail_rename(monkeypatch)
    def refused(*args, **kwargs):
        raise OSError(link_errno, "link refused")
    monkeypatch.setattr(recent.os, "link", refused)
    with pytest.raises(OSError) as caught:
        recent._rename_noreplace(src, "original", dst, "moved")
    error = caught.value
    assert error.errno == errno.EINVAL
    assert error.strerror == os.strerror(errno.EINVAL)
    assert error.filename == str(dst.folder / "moved")
    assert (src.folder / "original").read_bytes() == b"source bytes"
    assert not (dst.folder / "moved").exists()


def test_unlink_failure_rolls_back_new_name_and_raises_that_error(roots, monkeypatch):
    src, dst = roots
    fail_rename(monkeypatch)
    unlink = recent.os.unlink
    error = PermissionError(errno.EACCES, "source unlink refused", "original")
    def refused(name, *, dir_fd=None):
        if name == "original" and dir_fd == src.fd:
            raise error
        return unlink(name, dir_fd=dir_fd)
    monkeypatch.setattr(recent.os, "unlink", refused)
    with pytest.raises(PermissionError) as caught:
        recent._rename_noreplace(src, "original", dst, "moved")
    assert caught.value is error
    assert (src.folder / "original").read_bytes() == b"source bytes"
    assert not (dst.folder / "moved").exists()


def test_other_native_error_does_not_try_link(roots, monkeypatch):
    src, dst = roots
    fail_rename(monkeypatch, errno.EACCES)
    monkeypatch.setattr(recent.os, "link", lambda *a, **k: pytest.fail("unexpected fallback"))
    with pytest.raises(PermissionError) as caught:
        recent._rename_noreplace(src, "original", dst, "moved")
    assert caught.value.errno == errno.EACCES
    assert caught.value.filename == str(dst.folder / "moved")
    assert (src.folder / "original").read_bytes() == b"source bytes"
    assert not (dst.folder / "moved").exists()


def test_fallback_moves_symlink_itself(roots, monkeypatch):
    src, dst = roots
    target = src.folder / "original"
    (src.folder / "link").symlink_to(target)
    fail_rename(monkeypatch)
    recent._rename_noreplace(src, "link", dst, "moved")
    assert not os.path.lexists(src.folder / "link")
    assert (dst.folder / "moved").is_symlink()
    assert os.readlink(dst.folder / "moved") == str(target)
    assert target.read_bytes() == b"source bytes"
