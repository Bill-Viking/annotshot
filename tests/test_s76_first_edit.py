"""An edit can reach the writer before its original PNG reaches Recent."""
from pathlib import Path
import threading

import pytest

from annotshot import recent
from annotshot.capture import CaptureResult
from annotshot.items import TextBoxItem
from annotshot.scene import Document
from test_s3b2 import settle, window  # noqa: F401


def mark(w):
    item = TextBoxItem()
    item.set_geom((20, 20, 200, 60))
    item.apply_props({"text": "first edit"})
    w.doc.add_items([item])
    assert w.autosave_now()


@pytest.mark.parametrize("order", ["normal", "failure first", "filing first"])
def test_edit_before_original(window, qapp, white, monkeypatch, order):
    """Delay just the filer. Both signal orders must recover without a new edit."""
    w = window
    w.set_capture_count(5)
    w.settings.setValue("capture/copy", False)
    release = threading.Event()
    file_capture = w.recent_store.file

    def delayed(*args, **kwargs):
        assert release.wait(12)
        return file_capture(*args, **kwargs)

    monkeypatch.setattr(w.recent_store, "file", delayed)
    try:
        w._capture_done(CaptureResult(white))
        path = Path(w.doc.path)
        done = w.doc._recent_source.filing_done
        started = threading.Event()
        real_wait = done.wait

        def wait(timeout):
            started.set()
            return real_wait(timeout) if order == "normal" else False

        monkeypatch.setattr(done, "wait", wait)
        if order == "filing first":
            # Deliver the worker failure explicitly after the UI sees filing.
            w._saver.failed.disconnect(w._autosave_failed)
        mark(w)
        assert started.wait(5)
        if order != "normal":
            assert recent.writer().waitForDone(5000)
            failure = w.doc.last_write.error
            assert failure and not path.exists()
            if order == "failure first":
                qapp.processEvents()
                assert w.doc._keep_failed
    finally:
        release.set()
        settle(qapp)
    if order == "filing first":
        w._saver.failed.connect(w._autosave_failed)
        w._autosave_failed(w.doc, w.doc.changes, str(path), failure)
    assert recent.writer().waitForDone(5000)
    settle(qapp)
    assert not getattr(w.doc, "_keep_failed", False)
    assert not w.doc.needs_write()
    assert Document.load(path).annotation_items()[0].props["text"] == "first edit"
    assert not list(path.parent.glob(".annotshot-stage-*"))
    assert not w._pending_edits and not w._save_jobs


@pytest.mark.parametrize("newer_edit", [False, True])
def test_later_save_settles_failed_hold(window, qapp, white, monkeypatch, newer_edit):
    """Queue the second save before the first failure reaches the editor."""
    w = window
    w.set_capture_count(5)
    w.settings.setValue("capture/copy", False)
    release = threading.Event()
    file_capture = w.recent_store.file

    def delayed(*args, **kwargs):
        assert release.wait(12)
        return file_capture(*args, **kwargs)

    monkeypatch.setattr(w.recent_store, "file", delayed)
    try:
        w._capture_done(CaptureResult(white))
        path = Path(w.doc.path)
        source = w.doc._recent_source
        done = source.filing_done
        wait = done.wait
        monkeypatch.setattr(done, "wait", lambda timeout: False)
        mark(w)
        assert recent.writer().waitForDone(5000)
        assert w.doc.last_write.waiting_for_capture
    finally:
        release.set()
    assert wait(5)
    mark(w)
    assert recent.writer().waitForDone(5000)
    assert not w.doc.last_write.error
    if newer_edit:
        w.doc.undo_stack.undo()
        w._autosave_timer.stop()
    qapp.processEvents()
    if newer_edit:
        assert source.hold is not None and w.doc in w._pending_edits
        assert w.autosave_now()
        assert recent.writer().waitForDone(5000)
    settle(qapp)
    assert len(Document.load(path).annotation_items()) == (1 if newer_edit else 2)
    assert source.hold is None and not w._pending_edits
    assert not list(path.parent.glob("*.pending-*"))


def test_failed_handoff_explains_what_happened_to_capture(window, white, monkeypatch):
    w = window
    old = w.doc
    w.set_capture_count(5)

    def busy(doc):
        w._show_keep_failed(old, "the pending write has not finished")
        return False

    monkeypatch.setattr(w, "_bind", busy)
    w._capture_done(CaptureResult(white))
    assert w.doc is old
    notice = w.statusBar().currentMessage()
    assert "pending write" in notice and "capture again" in notice.lower()
