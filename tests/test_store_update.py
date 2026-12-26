"""Store update handoff. Use offscreen windows and intercept every external launch."""
import pytest
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QMessageBox

from annotshot import app, tray
from test_s10_welcome import background_window, unsaved_picture
from test_s14_close import (answer_close, edited_capture, failed_write, quit_calls,
                            wait_writer)


@pytest.fixture
def store(background_window, monkeypatch, qapp):
    w, _ = background_window
    monkeypatch.setattr(tray, "is_packaged", lambda: True)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: pytest.fail("Unexpected launch"))
    w.settings.setValue("capture/copy", False)
    w.set_keep_running(True)
    w._ensure_tray()
    w.show()
    qapp.processEvents()
    yield w
    w._autosave_timer.stop()
    wait_writer()
    qapp.processEvents()


def test_unpacked_menu_has_no_store_action(background_window, monkeypatch):
    w, _ = background_window
    monkeypatch.setattr(tray, "is_packaged", lambda: False)
    w._ensure_tray()
    assert [a.text() for a in w.tray.menu.actions()][1:] == ["Open Annotshot", "Quit Annotshot"]


@pytest.mark.parametrize("outcome", ["opened", "refused", "exception", "ordinary", "error"])
def test_store_launch_after_editor_loop(store, qapp, monkeypatch, outcome):
    w = store
    calls = []
    monkeypatch.setattr(app, "MainWindow", lambda: w)
    monkeypatch.setattr(app.filetype, "register", lambda: None)
    monkeypatch.setattr(app.filetype, "user_choice", lambda: None)
    monkeypatch.setattr(w, "apply_hotkey", lambda: None)
    monkeypatch.setattr(qapp, "quit", lambda: calls.append("quit"))
    monkeypatch.setattr(QMessageBox, "warning", lambda parent, title, text: calls.append(text))

    def open_page(url):
        calls.append(url.toString())
        if outcome == "exception":
            raise OSError("Store unavailable")
        return outcome != "refused"

    def run():
        w.close()  # normal close keeps the shortcut alive
        assert not w.isVisible() and w.tray.icon.shown and not calls
        assert w.tray.store_action.text() == "Quit && Open Microsoft Store"
        action = w.tray.quit_action if outcome == "ordinary" else w.tray.store_action
        action.trigger()
        assert not w.tray.icon.shown and calls == ["quit"]
        calls.append("loop ended")
        return 1 if outcome == "error" else 0

    monkeypatch.setattr(QDesktopServices, "openUrl", open_page)
    monkeypatch.setattr(qapp, "exec", run)
    try:
        assert app.main(["Annotshot.exe"]) == (1 if outcome == "error" else 0)
    finally:
        qapp.removeEventFilter(qapp._annotshot_file_filter)
    expected = ["quit", "loop ended"]
    if outcome not in ("ordinary", "error"):
        expected.append("ms-windows-store://pdp/?ProductId=9NTGM85RWL8M")
    if outcome in ("refused", "exception"):
            assert "search for Annotshot" in calls.pop()
    assert calls == expected


@pytest.mark.parametrize("answer,saved", [("cancel", False), ("save", False), ("save", True)])
def test_store_respects_unsaved_changes(store, qapp, monkeypatch, white, failed_write, answer, saved):
    w = store
    doc, item = edited_capture(w, qapp, white)
    asked = answer_close(w, monkeypatch, answer)
    monkeypatch.setattr(w, "save_as", lambda: saved)
    quits = quit_calls(qapp, monkeypatch)
    w.tray.store_action.trigger()
    assert asked == ["No space left on device"]
    assert w.tray.store_requested is saved
    assert quits == (["quit"] if saved else [])
    if not saved:
        assert w.isVisible() and w.doc is doc and item in doc.annotation_items()
        assert not w._quitting and w.tray.icon.shown
        answer_close(w, monkeypatch, "discard")
        w.quit_app()
        assert quits == ["quit"] and not w.tray.store_requested


@pytest.mark.parametrize("busy", ["capture", "modal", "find"])
def test_store_request_cannot_bypass_busy_editor(store, qapp, monkeypatch, busy):
    w = store
    quits = quit_calls(qapp, monkeypatch)
    dialog = QDialog(w)
    if busy == "capture":
        monkeypatch.setattr(w, "_capture_pending", True)
    elif busy == "modal":
        dialog.setModal(True)
        dialog.show()
        qapp.processEvents()
    else:
        monkeypatch.setattr(w.recent, "shutdown_find", lambda: False)
    try:
        w.tray.store_action.trigger()
        assert not quits and not w._quitting and w.isVisible()
        assert not w.tray.store_requested
    finally:
        dialog.reject()


def test_store_menu_disables_until_modal_closes(store, qapp):
    dialog = QDialog(store)
    dialog.setModal(True)
    dialog.show()
    qapp.processEvents()
    try:
        store.tray.menu.aboutToShow.emit()
        assert not store.tray.store_action.isEnabled()
    finally:
        dialog.reject()
    store.tray.menu.aboutToShow.emit()
    assert store.tray.store_action.isEnabled()


@pytest.mark.parametrize("first", ["close", "quit", "store"])
@pytest.mark.parametrize("second", ["tray", "system"])
def test_quit_during_save_question_keeps_cancel_effective(
        store, qapp, monkeypatch, white, first, second):
    from PySide6.QtCore import QEvent

    w = store
    unsaved_picture(w, white)
    original = w.doc
    quits = quit_calls(qapp, monkeypatch)
    questions = []
    quit_filter = app.FileOpenFilter(w)

    def question(*args):
        questions.append(args[2])
        if len(questions) == 1:
            if second == "tray":
                w.tray.quit_action.trigger()
            elif not quit_filter.eventFilter(qapp, QEvent(QEvent.Quit)):
                quits.append("unhandled system quit")
        return QMessageBox.Cancel

    monkeypatch.setattr(QMessageBox, "question", question)
    if first == "close":
        w.close()
    elif first == "quit":
        w.tray.quit_action.trigger()
    else:
        w.tray.store_action.trigger()
    assert len(questions) == 1 and not quits
    assert w.isVisible() and w.doc is original and original.undo_stack.needs_save()
    assert not w._quitting and not w.tray.store_requested
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Discard)
    assert w.quit_app() and quits == ["quit"]
