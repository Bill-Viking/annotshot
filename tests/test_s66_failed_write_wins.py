"""A failed keep stays visible while automatic copy still refreshes the image."""
import os
import sys

import pytest
from PySide6.QtGui import QImage, QKeySequence
from PySide6.QtWidgets import QApplication

from annotshot.keywords import key_words
from annotshot.scene import Document
from test_s5b import captured, draw, settle, wait_written, window  # noqa: F401 - fixture


def copy_sentence():
    return (f"Copied with your marks — "
            f"{key_words(QKeySequence(QKeySequence.Paste))} to paste")


def assert_marked_clipboard(window, original):
    copied = QApplication.clipboard().image().convertToFormat(QImage.Format_RGBA8888)
    assert copied == window.doc.render_image().convertToFormat(QImage.Format_RGBA8888)
    assert copied != original.convertToFormat(QImage.Format_RGBA8888)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX read-only folder")
def test_failed_keep_wins_and_marked_picture_is_still_copied(
        window, qapp, private_pictures):
    png = captured(window, qapp)
    original = QImage(QApplication.clipboard().image())
    folder = png.parent
    os.chmod(folder, 0o555)
    try:
        draw(window)
        wait_written(qapp)
        message = window.statusBar().currentMessage()
        assert message.startswith("Could not keep your changes to this picture: ")
        assert "\n" not in message and "\r" not in message
        assert window.doc.needs_write()
        assert_marked_clipboard(window, original)
    finally:
        os.chmod(folder, 0o755)
        window.hide()


def test_successful_keep_ends_on_copy_sentence(window, qapp, private_pictures):
    png = captured(window, qapp)
    original = QImage(QApplication.clipboard().image())
    draw(window)
    wait_written(qapp, path=png.with_suffix(".annotshot"))
    assert window.statusBar().currentMessage() == copy_sentence()
    assert not window.doc.needs_write()
    assert_marked_clipboard(window, original)
    window.hide()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX read-only folder")
def test_success_after_failure_allows_copy_sentence_again(
        window, qapp, private_pictures):
    png = captured(window, qapp)
    folder = png.parent
    os.chmod(folder, 0o555)
    try:
        draw(window)
        wait_written(qapp)
        assert window.statusBar().currentMessage().startswith(
            "Could not keep your changes to this picture: ")
    finally:
        os.chmod(folder, 0o755)
    draw(window, x=200)
    window._auto_copy_timer.stop()
    assert window.autosave_now()
    settle(qapp)
    editable = png.with_suffix(".annotshot")
    wait_written(qapp, path=editable)
    assert len(Document.load(editable).annotation_items()) == 2
    assert not window.doc.needs_write()
    assert window.statusBar().currentMessage() == ""
    window._auto_copy_tick()
    assert window.statusBar().currentMessage() == copy_sentence()
    window.hide()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX read-only folder")
def test_recovered_save_clears_failure_when_copy_ran_first(
        window, qapp, private_pictures):
    png = captured(window, qapp)
    folder = png.parent
    os.chmod(folder, 0o555)
    try:
        draw(window)
        wait_written(qapp)
        assert window.statusBar().currentMessage().startswith(
            "Could not keep your changes to this picture: ")
    finally:
        os.chmod(folder, 0o755)
    draw(window, x=200)
    editable = png.with_suffix(".annotshot")
    wait_written(qapp, ms=1200, path=editable)
    assert len(Document.load(editable).annotation_items()) == 2
    assert not window.doc.needs_write()
    assert window.statusBar().currentMessage() == ""
    window.hide()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX read-only folder")
def test_stale_success_keeps_newer_failure(window, qapp, private_pictures):
    png = captured(window, qapp)
    folder = png.parent
    os.chmod(folder, 0o555)
    try:
        draw(window)
        wait_written(qapp)
        assert window.statusBar().currentMessage().startswith(
            "Could not keep your changes to this picture: ")
    finally:
        os.chmod(folder, 0o755)
    window._autosaved(window.doc, window.doc._keep_failed_gen - 1,
                      str(png.with_suffix(".annotshot")))
    assert window.statusBar().currentMessage().startswith(
        "Could not keep your changes to this picture: ")
    assert window.doc._keep_failed is True
    assert window._failure_status_doc is window.doc
    window.hide()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX read-only folder")
def test_other_picture_success_never_clears_failure(window, qapp, private_pictures):
    png = captured(window, qapp)
    folder = png.parent
    os.chmod(folder, 0o555)
    try:
        draw(window)
        wait_written(qapp)
        assert window.statusBar().currentMessage().startswith(
            "Could not keep your changes to this picture: ")
    finally:
        os.chmod(folder, 0o755)
    other = Document(window.doc.base)
    window._autosaved(other, other.changes, "other.annotshot")
    assert window.statusBar().currentMessage().startswith(
        "Could not keep your changes to this picture: ")
    assert window._failure_status_doc is window.doc
    window.hide()
