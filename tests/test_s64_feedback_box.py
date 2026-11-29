"""The local feedback box, entirely offscreen with every URL intercepted."""
import platform
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlsplit

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from annotshot import __version__, feedback, help, theme


@pytest.fixture(autouse=True)
def opened(monkeypatch):
    calls = []
    monkeypatch.setattr(help, "open_url", lambda url: calls.append(url) or True)
    return calls


@pytest.fixture
def window(qapp):
    from annotshot.app import make_app
    from annotshot.mainwindow import MainWindow
    make_app()
    w = MainWindow()
    yield w
    w._auto_copy_timer.stop()
    w._autosave_timer.stop()
    w.doc.undo_stack.mark_exported()
    w.hide()
    w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()


@pytest.fixture
def box(qapp):
    b = feedback.FeedbackBox()
    b.open()
    b.activateWindow()
    qapp.processEvents()
    yield b
    b.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.mark.parametrize("door", ["menu", "welcome", "about", "settings", "help"])
def test_each_door_opens_one_box_without_a_url(window, qapp, opened, door):
    from annotshot.help import AboutDialog, HelpWindow
    from annotshot.settings_dialog import SettingsDialog
    parent = window
    if door == "menu":
        window.a_feedback.trigger()
    elif door == "welcome":
        # The actual visible anchor uses the existing QAction.
        window.welcome.feedback_link.linkActivated.emit("feedback")
    elif door in ("about", "settings"):
        parent = AboutDialog(window) if door == "about" else SettingsDialog(window)
        parent.findChild(QPushButton, "feedbackButton").click()
    else:
        parent = HelpWindow(window.shortcut_rows(), window)
        parent.report.click()
    boxes = parent.findChildren(feedback.FeedbackBox)
    assert len(boxes) == 1
    assert boxes[0].isVisible() and boxes[0].parentWidget() is parent
    assert opened == []
    boxes[0].close()
    if parent is not window:
        parent.deleteLater()


def test_all_door_tooltips(window):
    from annotshot.help import AboutDialog, HelpWindow
    from annotshot.settings_dialog import SettingsDialog
    expected = ("Report a bug or suggest an improvement: shows our address and "
                "the version details")
    assert window.a_feedback.toolTip() == expected
    assert window.welcome.feedback_link.toolTip() == expected
    for parent in (AboutDialog(window), SettingsDialog(window)):
        assert parent.findChild(QPushButton, "feedbackButton").toolTip() == expected
        parent.deleteLater()
    reader = HelpWindow(window.shortcut_rows(), window)
    assert reader.report.toolTip() == expected
    assert reader.github.toolTip() == help.MANUAL_URL
    reader.deleteLater()


def test_box_words_details_and_default(box):
    assert box.windowTitle() == "Send feedback"
    assert box.address.text() == feedback.EMAIL
    assert box.address.textInteractionFlags() & Qt.TextSelectableByMouse
    assert box.details.isReadOnly()
    assert box.details.toPlainText() == feedback.details_text()
    assert len(box.details.toPlainText().splitlines()) == 2
    assert box.status.text() == ""
    assert box.write_email.isDefault()
    assert [b.text() for b in (box.write_email, box.copy_address,
                               box.copy_details, box.close_button)] == [
        "Write an email", "Copy address", "Copy details", "Close"]


def test_write_email_is_one_encoded_mailto_and_stays_open(box, opened):
    box.copy_details.click()
    assert box.status.text() == "Details copied"
    box.write_email.click()
    assert len(opened) == 1
    url = opened[0]
    parsed = urlsplit(url)
    assert parsed.scheme == "mailto" and parsed.path == feedback.EMAIL
    subject = f"Annotshot {__version__} feedback"
    body = "\r\n\r\n---\r\n" + feedback.details_text().replace("\n", "\r\n")
    assert parsed.query == f"subject={quote(subject, safe='')}&body={quote(body, safe='')}"
    assert parse_qs(parsed.query) == {"subject": [subject], "body": [body]}
    assert "%0D%0A" in url and "%0A" not in url.replace("%0D%0A", "")
    assert box.isVisible()
    assert box.status.text() == (
        "Asked your mail program to open. If nothing opened, use Copy address.")


def test_mail_handler_false_copies_address_and_explains(box, monkeypatch, opened):
    monkeypatch.setattr(help, "open_url", lambda url: opened.append(url) or False)
    box.write_email.click()
    assert opened == [feedback.mailto_url()]
    assert QApplication.clipboard().text() == feedback.EMAIL
    assert box.status.text() == (
        "No mail program answered. The address is copied: paste it into your mail.")
    assert box.isVisible()


@pytest.mark.parametrize("answered", [True, False])
def test_long_mail_status_wraps_without_widening_or_clipping(box, monkeypatch, qapp,
                                                          answered):
    monkeypatch.setattr(help, "open_url", lambda url: answered)
    assert box.width() == 480
    box.write_email.click()
    qapp.processEvents()
    assert box.status.wordWrap()
    assert box.width() == 480
    assert box.rect().contains(box.status.geometry())
    assert box.status.height() >= box.status.heightForWidth(box.status.width())


def test_both_copy_buttons_are_exact_plain_text(box, opened):
    box.copy_address.click()
    clipboard = QApplication.clipboard()
    assert clipboard.text() == feedback.EMAIL
    assert not clipboard.mimeData().hasImage()
    assert box.status.text() == "Address copied"
    box.copy_details.click()
    assert clipboard.text() == feedback.details_text()
    assert not clipboard.mimeData().hasImage()
    assert box.status.text() == "Details copied"
    assert opened == []


@pytest.mark.parametrize("system,expected", [
    ("Windows", "Windows 11 (10.0.12345)"),
    ("Darwin", "macOS 15.2"),
    ("Linux", "Linux 6.12"),
])
def test_system_details_are_exact_and_private(monkeypatch, system, expected):
    node, home = platform.node(), Path.home().name
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "release", lambda: "11" if system == "Windows" else "6.12")
    monkeypatch.setattr(platform, "version", lambda: "10.0.12345")
    monkeypatch.setattr(platform, "mac_ver", lambda: ("15.2", (), ""))
    def forbidden():
        pytest.fail("Feedback asked for private machine details")
    monkeypatch.setattr(platform, "node", forbidden)
    monkeypatch.setattr(platform, "platform", forbidden)
    text = feedback.details_text()
    assert text == f"Annotshot {__version__}\n{expected}"
    assert not node or node not in text
    assert not home or home not in text


def test_mailto_encodes_special_details_and_reads_the_one_address(monkeypatch, qapp):
    monkeypatch.setattr(feedback, "EMAIL", "changed-" + feedback.EMAIL)
    monkeypatch.setattr(platform, "system", lambda: "Example & OS")
    monkeypatch.setattr(platform, "release", lambda: "1 / 2?")
    b = feedback.FeedbackBox()
    assert b.address.text() == feedback.EMAIL
    b.copy_address.click()
    assert QApplication.clipboard().text() == feedback.EMAIL
    url = urlsplit(feedback.mailto_url())
    assert url.path == feedback.EMAIL
    assert parse_qs(url.query)["body"] == [
        "\r\n\r\n---\r\n" + feedback.details_text().replace("\n", "\r\n")]
    assert "%26" in url.query and "%2F" in url.query and "%3F" in url.query
    b.deleteLater()


@pytest.mark.parametrize("key", [Qt.Key_Return, Qt.Key_Enter])
def test_enter_writes_once_and_escape_closes(box, opened, key):
    QTest.keyClick(box.write_email, key)
    assert opened == [feedback.mailto_url()]
    assert box.isVisible()
    QTest.keyClick(box, Qt.Key_Escape)
    assert not box.isVisible()


def test_tab_order_is_the_four_buttons(box, qapp):
    buttons = (box.write_email, box.copy_address, box.copy_details, box.close_button)
    buttons[0].setFocus(Qt.TabFocusReason)
    for expected in buttons[1:] + buttons[:1]:
        QTest.keyClick(box.focusWidget(), Qt.Key_Tab)
        assert box.focusWidget() is expected
    QTest.keyClick(box.focusWidget(), Qt.Key_Backtab)
    assert box.focusWidget() is box.close_button


@pytest.mark.parametrize("name", theme.NAMES)
def test_box_builds_in_every_theme(qapp, name):
    theme.apply(qapp, name)
    b = feedback.FeedbackBox()
    b.open()
    qapp.processEvents()
    assert b.isVisible() and b.address.text() == feedback.EMAIL
    assert b.palette().color(b.backgroundRole()) == theme.color("window")
    assert b.details.toPlainText() == feedback.details_text()
    assert b.details.height() >= b.details.fontMetrics().lineSpacing() * 2
    for button in (b.write_email, b.copy_address, b.copy_details, b.close_button):
        assert b.rect().contains(button.geometry())
    b.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_copy_address_after_capture_survives_mark_and_flush(window, white, qapp):
    from annotshot.items import RectItem
    window.set_capture_count(0)
    window.settings.setValue("capture/copy", True)
    window._capture_was_visible = False
    window._capture_done(SimpleNamespace(image=white))
    assert QApplication.clipboard().mimeData().hasImage()
    assert window._clipboard_still_ours()
    # Arm a pending picture copy before the person chooses to copy text.
    mark = RectItem()
    mark.set_geom((30, 30, 180, 90))
    window.doc.add_items([mark])
    assert window._auto_copy_timer.isActive()
    b = feedback.FeedbackBox(window)
    b.copy_address.click()
    mark2 = RectItem()
    mark2.set_geom((50, 50, 80, 40))
    window.doc.add_items([mark2])
    window._flush_auto_copy()
    qapp.processEvents()
    assert QApplication.clipboard().text() == feedback.EMAIL
    assert not QApplication.clipboard().mimeData().hasImage()
    b.deleteLater()
