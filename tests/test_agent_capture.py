"""The assistant gets only the approved pixels. Never read a real display."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QLabel, QPlainTextEdit, QRadioButton, QScrollArea)

from annotshot import agent_capture as ac


@pytest.fixture
def rig(qapp, monkeypatch, tmp_path):
    # One secondary display to the left, displaced vertically, at 150%.
    geo = QRect(-300, 50, 200, 100)
    screens = [SimpleNamespace(name=lambda name=name: name, geometry=lambda: QRect(geo),
                               devicePixelRatio=lambda: 1.5)
               for name in ("Main", "Second")]
    image = QImage(300, 150, QImage.Format_RGB32)
    image.fill(QColor("red"))
    # A distinctive interior patch lets tests check both bounds and content.
    for x in range(30, 120):
        for y in range(45, 90):
            image.setPixelColor(x, y, QColor("green"))
    calls = []

    def grab(screen):
        calls.append(screen)
        return ac.capture.ScreenGrab(screen, image, geo, 1.5, QRect(-450, 75, 300, 150))

    monkeypatch.setattr(ac, "_supports_windows", lambda: False)
    monkeypatch.setattr(ac, "TIMEOUT_SECONDS", 3)
    monkeypatch.setattr(ac.capture, "SHOT_SETTLE_MS", 0)
    monkeypatch.setattr(ac.capture, "_grab_screen", grab)
    monkeypatch.setattr(ac.capture, "IS_WINDOWS", False)
    monkeypatch.setattr(ac.macos, "IS_MAC", False)
    monkeypatch.setattr(ac.macos, "float_above_menu_bar", lambda _: False)
    monkeypatch.setattr(ac.macos, "screen_capture_state", lambda: "unknown")
    monkeypatch.setattr(ac, "_windows", lambda: [])
    monkeypatch.setattr(QApplication, "screens", staticmethod(lambda: screens))
    monkeypatch.setattr(QApplication, "doubleClickInterval", staticmethod(lambda: 60))
    monkeypatch.setattr(ac.capture, "QSettings", lambda *_: pytest.fail("settings touched"))
    return SimpleNamespace(screens=screens, image=image, grabs=calls, dest=tmp_path / "job.result")


def _dialogs(monkeypatch, *steps):
    """Drive real modal Qt dialogs. Report callback errors outside the Qt loop."""
    original = QDialog.exec
    seen = []

    def run(dialog):
        step = steps[len(seen)]
        seen.append(dialog.windowTitle())
        errors = []

        def act():
            try:
                step(dialog)
            except BaseException as exc:
                errors.append(exc)
                dialog.reject()

        QTimer.singleShot(0, act)
        result = original(dialog)
        if errors:
            raise errors[0]
        return result

    monkeypatch.setattr(ac._Prompt, "exec", run)
    return seen


def _allow_button(dialog):
    box = dialog.findChild(QDialogButtonBox)
    assert box.button(QDialogButtonBox.Cancel).isDefault()
    allow, = [b for b in box.buttons() if box.buttonRole(b) == QDialogButtonBox.ActionRole]
    assert not allow.isDefault() and not allow.autoDefault()
    return allow


def _start(dialog):
    dialog.findChild(QComboBox).setCurrentIndex(1)
    _allow_button(dialog).click()


def _ready_to_share(dialog):
    button = _allow_button(dialog)
    if not button.isEnabled():
        assert QSignalSpy(dialog._approval_delay.timeout).wait(1000)
    assert button.isEnabled()
    return button


def _share(dialog):
    _ready_to_share(dialog).click()


def _drag(picker, a=QPoint(80, 60), b=QPoint(20, 30)):
    QTest.mousePress(picker, Qt.LeftButton, pos=a)
    QTest.mouseMove(picker, b)
    QTest.mouseRelease(picker, Qt.LeftButton, pos=b)


def _show(action):
    def show(picker):
        # Pin the overlay's screen offset in offscreen Qt, independent of host.
        picker.setGeometry(picker.grab.geometry)
        action(picker)
    return show


def test_approved_drag_returns_only_reviewed_crop(rig, monkeypatch):
    expected = rig.image.copy(30, 45, 90, 45)

    def review(dialog):
        assert rig.grabs == [rig.screens[1]]
        assert dialog.findChild(QPlainTextEdit).toPlainText() == str(rig.dest)
        zoom = dialog.findChild(QCheckBox)
        zoom.click()
        shown = dialog.findChild(QScrollArea).widget().picture.toImage()
        assert shown.convertToFormat(expected.format()) == expected
        assert not rig.dest.exists()
        _share(dialog)

    seen = _dialogs(monkeypatch, _start, review)
    monkeypatch.setattr(ac._Picker, "show_on_screen", _show(_drag))
    assert ac.choose(rig.dest) == expected
    assert len(seen) == 2 and rig.grabs == [rig.screens[1]]
    assert not rig.dest.exists()


def _start_screen_area(dialog):
    assert _modes(dialog)["Whole window"].isChecked()
    _modes(dialog)["Part of the screen"].click()
    _start(dialog)


def test_windows_display_does_not_freeze_a_fading_request(rig, monkeypatch):
    # Model a 250 ms closing animation. The usual 120 ms pause alone
    # would still leave a legible dialog on the synthetic display.
    monkeypatch.setattr(ac.capture, "IS_WINDOWS", True)
    monkeypatch.setattr(ac, "_supports_windows", lambda: True)
    monkeypatch.setattr(ac.capture, "SHOT_SETTLE_MS", 120)
    protected = set()
    prompt = []
    frames = []

    def disable(hwnd):
        dialog, live_hwnd = prompt
        assert dialog.isVisible() and hwnd == live_hwnd
        protected.add(hwnd)
        return True

    def start(dialog):
        prompt.extend((dialog, int(dialog.winId())))
        _start_screen_area(dialog)

    def flush():
        dialog, live_hwnd = prompt
        assert not dialog.isVisible()
        frames.append(0 if live_hwnd in protected else 250)
        return True

    original = ac.capture._grab_screen

    def grab(screen):
        if not frames or frames[-1] > ac.capture.SHOT_SETTLE_MS:
            rig.image.fill(Qt.black)  # pixels from the fading prompt
        return original(screen)

    monkeypatch.setattr(ac.capture, "win32", SimpleNamespace(
        disable_window_transitions=disable, flush_compositor=flush))
    monkeypatch.setattr(ac.capture, "_grab_screen", grab)
    expected = rig.image.copy(30, 45, 90, 45)
    _dialogs(monkeypatch, start, _share)
    monkeypatch.setattr(ac._Picker, "show_on_screen", _show(_drag))
    assert ac.choose(rig.dest) == expected
    assert rig.grabs == [rig.screens[1]]
    assert frames == [0] and len(protected) == 1


@pytest.mark.parametrize("failure", ["transitions", "flush"])
def test_windows_unconfirmed_prompt_removal_never_grabs(rig, monkeypatch, failure):
    monkeypatch.setattr(ac.capture, "IS_WINDOWS", True)
    monkeypatch.setattr(ac, "_supports_windows", lambda: True)
    monkeypatch.setattr(ac.capture, "win32", SimpleNamespace(
        disable_window_transitions=lambda hwnd: failure != "transitions",
        flush_compositor=lambda: failure != "flush"))
    seen = _dialogs(monkeypatch, _start_screen_area)
    with pytest.raises(ac._CaptureFailure, match="request window"):
        ac.choose(rig.dest)
    assert not rig.grabs and len(seen) == 1 and not rig.dest.exists()


@pytest.mark.parametrize("action", [
    lambda d: QTest.keyClick(d, Qt.Key_Escape),
    lambda d: QTest.keyClick(d, Qt.Key_Return),
    lambda d: d.close(),
    lambda d: d.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel).click(),
])
@pytest.mark.parametrize("final", [False, True])
def test_refusal_never_returns_pixels(rig, monkeypatch, action, final):
    seen = _dialogs(monkeypatch, *([_start, action] if final else [action]))
    monkeypatch.setattr(ac._Picker, "show_on_screen", _show(_drag))
    assert ac.choose(rig.dest) is None
    assert len(seen) == (2 if final else 1)
    assert len(rig.grabs) == int(final)
    assert not rig.dest.exists()


@pytest.mark.parametrize("action", [
    lambda p: QTest.keyClick(p, Qt.Key_Escape),
    lambda p: QTest.mouseClick(p, Qt.RightButton),
    lambda p: p.close(),
])
def test_cancel_in_picker(rig, monkeypatch, action):
    _dialogs(monkeypatch, _start)
    monkeypatch.setattr(ac._Picker, "show_on_screen", _show(action))
    assert ac.choose(rig.dest) is None


def test_no_click_or_collapsed_drag_can_fall_back_to_full_screen(rig, monkeypatch):
    w = SimpleNamespace(hwnd=7, title="Report", rect=QRectF(-280, 80, 60, 30))
    monkeypatch.setattr(ac, "_windows", lambda: [w])

    def pick(p):
        picked = []
        p.picked.connect(picked.append)
        QTest.mouseClick(p, Qt.LeftButton, pos=QPoint(150, 80))
        QTest.mouseClick(p, Qt.LeftButton, pos=QPoint(25, 31))
        QTest.mousePress(p, Qt.LeftButton, pos=QPoint(25, 31))
        QTest.mouseMove(p, QPoint(70, 55))
        QTest.mouseRelease(p, Qt.LeftButton, pos=QPoint(25, 31))
        _drag(p, QPoint(25, 31), QPoint(25, 55))  # zero width
        _drag(p, QPoint(25, 31), QPoint(26, 32))  # jitter over a window, at 150% scale
        _drag(p, QPoint(145, 65), QPoint(144, 64))  # jitter over the desktop
        # Combined-axis distance alone accepts these very small crops.
        _drag(p, QPoint(25, 31), QPoint(27, 33))
        _drag(p, QPoint(25, 31), QPoint(28, 55))
        _drag(p, QPoint(25, 31), QPoint(80, 33))
        # A larger drag with only two logical points on this screen.
        _drag(p, QPoint(198, 80), QPoint(204, 90))
        assert not picked
        assert "Area too small" in p.hint()
        # A reversed 4 × 4 point drag is valid (6 × 6 image pixels).
        _drag(p, QPoint(24, 34), QPoint(20, 30))
        assert picked == [rig.image.copy(30, 45, 6, 6)]
        assert "Area too small" not in p.hint()

    _dialogs(monkeypatch, _start, _share)
    monkeypatch.setattr(ac._Picker, "show_on_screen", _show(pick))
    assert ac.choose(rig.dest) == rig.image.copy(30, 45, 6, 6)


@pytest.mark.parametrize("state", ["denied", "unknown"])
def test_mac_permission_must_be_known_before_grab(rig, monkeypatch, state):
    monkeypatch.setattr(ac.macos, "IS_MAC", True)
    monkeypatch.setattr(ac.macos, "screen_capture_state", lambda: state)
    _dialogs(monkeypatch, _start)
    with pytest.raises(RuntimeError, match="permission for this launch.*saved picture"):
        ac.choose(rig.dest)
    assert not rig.grabs


def test_permission_loss_after_approval_discards_frame(rig, monkeypatch):
    monkeypatch.setattr(ac.macos, "IS_MAC", True)
    states = iter(["allowed", "denied"])
    monkeypatch.setattr(ac.macos, "screen_capture_state", lambda: next(states))
    _dialogs(monkeypatch, _start, _share)
    monkeypatch.setattr(ac._Picker, "show_on_screen", _show(_drag))
    with pytest.raises(RuntimeError, match="permission"):
        ac.choose(rig.dest)


def test_unplugged_display_never_falls_back_to_primary(rig, monkeypatch):
    def disconnect(dialog):
        _start(dialog)
        rig.screens.pop()

    _dialogs(monkeypatch, disconnect)
    with pytest.raises(RuntimeError, match="no longer available"):
        ac.choose(rig.dest)
    assert not rig.grabs


def test_failed_screen_read_never_opens_picker(rig, monkeypatch):
    _dialogs(monkeypatch, _start)
    monkeypatch.setattr(ac.capture, "_grab_screen", lambda _: SimpleNamespace(image=QImage()))
    with pytest.raises(RuntimeError, match="could not read"):
        ac.choose(rig.dest)


def test_unexpected_platform_message_stays_private(rig, monkeypatch):
    def fail(_):
        raise RuntimeError("Private window title")

    _dialogs(monkeypatch, _start)
    monkeypatch.setattr(ac.capture, "_grab_screen", fail)
    with pytest.raises(RuntimeError, match="^Annotshot could not complete this capture"):
        ac.choose(rig.dest)


def test_timeout_closes_picker(rig, monkeypatch):
    _dialogs(monkeypatch, _start)
    monkeypatch.setattr(ac._Picker, "show_on_screen", lambda p: p.show())
    monkeypatch.setattr(ac, "_remaining", lambda _: 20)
    assert ac.choose(rig.dest) is None
    assert not any(p.isVisible() for p in QApplication.topLevelWidgets()
                   if isinstance(p, ac._Picker))


def test_hidden_control_in_destination_rejected_before_capture(rig):
    with pytest.raises(RuntimeError, match="hidden characters"):
        ac.choose(rig.dest / "normal\u202eexe")
    assert not rig.grabs


def test_enter_with_allow_focused_still_cannot_share(rig, monkeypatch):
    def enter(dialog):
        button = _ready_to_share(dialog)
        button.setFocus()
        QTest.keyClick(button, Qt.Key_Return)

    _dialogs(monkeypatch, enter)
    assert not ac._approve(rig.dest, rig.image, 1500)


def test_preview_ignores_a_second_click_and_cancel_works_immediately(rig, monkeypatch):
    # Keep the picker double-click interval open throughout this simulated input.
    monkeypatch.setattr(QApplication, "doubleClickInterval", staticmethod(lambda: 1000))

    def second_click(dialog):
        button = _allow_button(dialog)
        assert not button.isEnabled()
        QTest.mouseClick(button, Qt.LeftButton)
        assert dialog.isVisible() and dialog.result() != QDialog.Accepted
        cancel = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel)
        assert cancel.isEnabled()
        cancel.click()

    _dialogs(monkeypatch, second_click)
    assert not ac._approve(rig.dest, rig.image, 1500)


def test_selection_and_review_prompt_each_request_foreground_once(rig, monkeypatch):
    calls = []
    for method in ("raise_", "activateWindow"):
        monkeypatch.setattr(ac._Prompt, method,
                            lambda d, name=method: calls.append((d.windowTitle(), name)))

    def inspect(dialog):
        assert dialog.windowFlags() & Qt.WindowStaysOnTopHint
        assert calls[-2:] == [(dialog.windowTitle(), name) for name in ("raise_", "activateWindow")]
        dialog.reject()

    seen = _dialogs(monkeypatch, inspect, inspect)
    assert ac._pick_screen(rig.dest, 1000) is None
    assert not ac._approve(rig.dest, rig.image, 1000)
    assert [title for title, _ in calls] == [seen[0]] * 2 + [seen[1]] * 2


def test_unanswered_prompts_expire(rig):
    assert ac._pick_screen(rig.dest, 20) is None
    assert not ac._approve(rig.dest, rig.image, 20)
    assert not rig.grabs


def test_large_preview_can_show_every_original_pixel(rig, monkeypatch):
    image = QImage(2160, 1120, QImage.Format_RGB32)
    image.fill(QColor("green"))

    def inspect(dialog):
        view = dialog.findChild(QScrollArea)
        zoom = dialog.findChild(QCheckBox)
        assert zoom.text() == "View at 100%"
        assert view.geometry().bottom() < zoom.geometry().top()
        assert _allow_button(dialog).text() == "Share this picture"
        assert any("Each new screenshot needs your approval" in label.text()
                   for label in dialog.findChildren(QLabel))
        assert view.viewport().size().expandedTo(view.widget().size()) == view.viewport().size()
        zoom.click()
        assert view.widget().picture.size() == image.size()
        assert view.widget().picture.devicePixelRatio() == view.devicePixelRatioF()
        dialog.reject()

    _dialogs(monkeypatch, inspect)
    assert not ac._approve(rig.dest, image, 1000)


@pytest.mark.parametrize("scale", [1, 1.25, 1.5, 2])
def test_preview_fits_current_display_and_zooms_from_source(rig, monkeypatch, scale):
    image = QImage(1620, 1347, QImage.Format_RGB32)
    image.fill(QColor("green"))
    image.setPixelColor(1619, 1346, QColor("red"))
    monkeypatch.setattr(ac._Preview, "devicePixelRatioF", lambda self: scale)
    view = ac._Preview(image)
    view.resize(960, 646)
    view.show()
    try:
        def check_fit():
            QApplication.processEvents()
            area = view.viewport().size()
            bounds = QSize(int(area.width() * scale), int(area.height() * scale))
            pix = view.widget().picture
            assert pix.size() == image.size().scaled(bounds, Qt.KeepAspectRatio)
            assert pix.devicePixelRatio() == scale
            assert view.horizontalScrollBar().maximum() == view.verticalScrollBar().maximum() == 0
            return pix.height()

        height = check_fit()
        assert height > 240 * scale
        view.show_actual(True)
        QApplication.processEvents()
        assert view.verticalScrollBar().maximum() > 0
        assert view.widget().picture.toImage().convertToFormat(image.format()) == image
        view.show_actual(False)
        assert check_fit() == height
        view.resize(620, 380)
        assert check_fit() < height
    finally:
        view.close()


def test_async_picker_uses_one_frame_and_closes_before_review(rig, monkeypatch):
    def show(picker):
        picker.show()
        picker.setGeometry(picker.grab.geometry)
        QTimer.singleShot(0, lambda: _drag(picker))

    def approve(dialog):
        assert not any(w.isVisible() for w in QApplication.topLevelWidgets()
                       if isinstance(w, ac._Picker))
        # Changing the synthetic display after selection cannot change the result.
        rig.image.fill(QColor("blue"))
        _share(dialog)

    expected = rig.image.copy(30, 45, 90, 45)
    monkeypatch.setattr(ac._Picker, "show_on_screen", show)
    _dialogs(monkeypatch, _start, approve)
    assert ac.choose(rig.dest) == expected
    assert len(rig.grabs) == 1


@pytest.fixture
def suggested(rig, monkeypatch):
    monkeypatch.setattr(ac.macos, "IS_MAC", True)
    monkeypatch.setattr(ac.macos, "screen_capture_state", lambda: "allowed")
    monkeypatch.setattr(rig.screens[0], "geometry", lambda: QRect(0, 0, 200, 100))
    w = SimpleNamespace(hwnd=7, owner="Preview", name="Orders.png",
                        title="Preview — Orders.png", rect=QRectF(-280, 80, 60, 30))
    windows = [w]
    monkeypatch.setattr(ac, "_windows", lambda: windows)
    monkeypatch.setattr(ac, "_supports_windows", lambda: True)
    rig.native = []
    rig.report = QImage(90, 45, QImage.Format_RGB32)
    rig.report.fill(QColor("blue"))
    def read(number):
        rig.native.append(number)
        return rig.report.copy()
    monkeypatch.setattr(ac.macos, "isolated_window", read)
    return {"app": w.owner, "title": w.name}, windows


def _modes(dialog):
    return {b.text(): b for b in dialog.findChildren(QRadioButton)}


@pytest.mark.parametrize("label, source", [
    ("Whole window", ac._Source.WINDOW),
    ("Part of one window", ac._Source.WINDOW_AREA),
    ("Part of the screen", ac._Source.DISPLAY_AREA),
])
def test_single_display_exposes_modes_without_a_list(rig, suggested, monkeypatch, label, source):
    rig.screens.pop()

    def select(dialog):
        buttons = _modes(dialog)
        assert all(button.isVisible() for button in buttons.values())
        assert buttons["Whole window"].isChecked()
        buttons[label].click()
        assert dialog.findChild(QComboBox).isHidden()
        _allow_button(dialog).click()

    _dialogs(monkeypatch, select)
    assert ac._pick_screen(rig.dest, 2000) == (rig.screens[0], None, source)
    assert not rig.grabs and not rig.native


def test_suggested_window_ignores_cover_but_never_reads_display(rig, suggested, monkeypatch):
    request, windows = suggested
    windows.insert(0, SimpleNamespace(hwnd=9, owner="Other", name="Private", title="Private",
                                     rect=QRectF(-265, 90, 80, 40)))
    expected = rig.report.copy()
    def select(dialog):
        assert not rig.grabs and not rig.native
        assert _modes(dialog)["Whole window"].isChecked()
        assert "Orders.png" in dialog.findChild(QComboBox).currentText()
        assert "Private" not in dialog.findChild(QComboBox).currentText()
        _allow_button(dialog).click()

    def review(dialog):
        assert not rig.dest.exists() and not rig.grabs and rig.native == [7]
        assert any("hidden behind" in label.text() for label in dialog.findChildren(QLabel))
        rig.report.fill(QColor("yellow"))
        shown = dialog.findChild(QScrollArea).widget().picture.toImage()
        assert shown.convertToFormat(expected.format()) == expected
        _share(dialog)

    _dialogs(monkeypatch, select, review)
    assert ac.choose(rig.dest, request) == expected
    assert rig.native == [7]


def test_suggestion_can_be_refused_before_grab(rig, suggested, monkeypatch):
    _dialogs(monkeypatch, lambda d: d.reject())
    assert ac.choose(rig.dest, suggested[0]) is None
    assert not rig.grabs


def test_person_can_reframe_instead_of_using_suggested_window(rig, suggested, monkeypatch):
    def select_display(dialog):
        assert _allow_button(dialog).text() == "Continue to preview"
        _modes(dialog)["Part of the screen"].click()
        combo = dialog.findChild(QComboBox)
        combo.setCurrentIndex(combo.findText("Display 2", Qt.MatchStartsWith))
        assert any("covering" in label.text() for label in dialog.findChildren(QLabel))
        assert _allow_button(dialog).text() == "Choose an area…"
        _allow_button(dialog).click()

    _dialogs(monkeypatch, select_display, _share)
    monkeypatch.setattr(ac._Picker, "show_on_screen", _show(
        lambda picker: _drag(picker, QPoint(24, 34), QPoint(20, 30))))
    assert ac.choose(rig.dest, suggested[0]) == rig.image.copy(30, 45, 6, 6)
    assert rig.grabs == [rig.screens[1]] and not rig.native


@pytest.mark.parametrize("layer,own_process", [(25, False), (8, False), (0, True)])
def test_native_cover_does_not_prevent_isolation_or_expose_its_title(
        rig, monkeypatch, layer, own_process):
    import os
    def row(pid, z, number, name):
        return dict(kCGWindowLayer=z, kCGWindowOwnerPID=pid, kCGWindowNumber=number,
                    kCGWindowBounds=QRectF(-280, 80, 60, 30),
                    kCGWindowOwnerName="Preview", kCGWindowName=name)
    rows = [row(os.getpid() if own_process else 1, layer, 23, "Private overlay"),
            row(1, 0, 24, "Orders.png")]
    monkeypatch.setattr(ac.macos, "IS_MAC", True)
    monkeypatch.setattr(ac.macos, "_window_info", lambda include_covers: rows)
    assert [w.name for w in ac.macos.list_windows()] == ["Orders.png"]
    covered, document = ac.macos.list_windows(include_covers=True)
    assert covered.name == covered.owner == "" and document.name == "Orders.png"
    screens = [rig.screens[1]]
    request = {"app": "Preview", "title": "Orders.png"}
    monkeypatch.setattr(ac, "_windows", lambda: ac.macos.list_windows())
    assert ac._window_suggestion(request, screens) == (screens[0], document)
    rows[0]["kCGWindowBounds"] = QRectF(-210, 80, 10, 10)
    assert ac._window_suggestion(request, screens) == (screens[0], document)


@pytest.mark.parametrize("change", ["ambiguous", "missing", "split", "wrong app"])
def test_unusable_suggestion_stays_in_manual_picker(rig, suggested, monkeypatch, change):
    request, windows = suggested
    other = SimpleNamespace(**vars(windows[0]))
    other.hwnd = 9
    if change == "ambiguous":
        windows.append(other)
    elif change == "missing":
        windows.clear()
    elif change == "split":
        windows[0].rect = QRectF(-120, 80, 100, 30)
    else:
        request["app"] = "Other"

    def cancel(dialog):
        assert dialog.findChild(QComboBox).count() == len(rig.screens)
        assert any("requested window" in label.text() for label in dialog.findChildren(QLabel))
        assert not rig.grabs
        dialog.reject()

    _dialogs(monkeypatch, cancel)
    assert ac.choose(rig.dest, request) is None


@pytest.mark.parametrize("when", ["before grab", "during grab", "final review"])
def test_changed_or_unapproved_window_never_returns_pixels(rig, suggested, monkeypatch, when):
    request, windows = suggested
    def select(dialog):
        if when == "before grab":
            windows.clear()
        _allow_button(dialog).click()
    read = ac.macos.isolated_window
    def grab(number):
        if when == "during grab":
            windows.clear()
        return read(number)
    monkeypatch.setattr(ac.macos, "isolated_window", grab)
    _dialogs(monkeypatch, select, lambda d: d.reject())
    assert ac.choose(rig.dest, request) is None
    assert len(rig.native) == int(when != "before grab")
    assert not rig.grabs and not rig.dest.exists()


@pytest.mark.parametrize("windows", [False, "display name", "physical origin"])
def test_hover_replaces_occluded_part_and_click_uses_same_pixels(rig, suggested, monkeypatch, windows):
    _, entries = suggested
    report = entries[0]
    cover = SimpleNamespace(hwnd=8, title="Cover", rect=QRectF(-250, 80, 30, 30))
    entries.insert(0, cover)
    if windows:
        origin = QPoint(-450, 75) if windows == "display name" else QPoint(-300, 50)
        report.rect = QRect(30, 45, 90, 45).translated(origin)
        cover.rect = QRect(75, 45, 45, 45).translated(origin)
        monkeypatch.setattr(ac.macos, "IS_MAC", False)
        monkeypatch.setattr(ac.capture, "IS_WINDOWS", True)
        monkeypatch.setattr(ac.capture, "win32", SimpleNamespace(
            monitors=lambda: {"Second" if windows == "display name" else "Other":
                              QRect(origin, QSize(300, 150))},
            window_picture=ac.macos.isolated_window))
    def select(d):
        assert _modes(d)["Whole window"].isChecked()
        assert _allow_button(d).text() == "Choose a window…"
        _start(d)
    def pick(p):
        # Hover on the left. The right half is behind another window.
        p._set_hover(ac.QPointF(25, 31))
        # Let the hover delay fire through the real Qt event loop.
        for _ in range(150):
            if p._picture is not None:
                break
            QTest.qWait(10)
        assert p._picture == rig.report
        rendered = QImage(p.size(), QImage.Format_RGB32)
        rendered.fill(Qt.red)
        p.render(rendered)
        assert rendered.pixelColor(68, 56) == QColor("blue")
        QTest.mouseClick(p, Qt.LeftButton, pos=QPoint(25, 31))
    _dialogs(monkeypatch, select, _share)
    monkeypatch.setattr(ac._WindowPicker, "show_on_screen", _show(pick))
    assert ac.choose(rig.dest) == rig.report
    assert rig.native == [7] and not rig.grabs


@pytest.mark.parametrize("failure", [None, QImage(), "wrong shape"])
def test_failed_reader_offers_explicit_retry_never_a_desktop_crop(rig, suggested, monkeypatch, failure):
    def failed(_):
        return rig.image.copy(0, 0, 40, 40) if isinstance(failure, str) else failure
    monkeypatch.setattr(ac.macos, "isolated_window", failed)
    def retry(d):
        assert any("couldn’t isolate" in label.text() for label in d.findChildren(QLabel))
        assert _modes(d)["Whole window"].isChecked()
        assert not rig.grabs
        d.reject()
    _dialogs(monkeypatch, lambda d: _allow_button(d).click(), retry)
    assert ac.choose(rig.dest, suggested[0]) is None
    assert not rig.grabs and not rig.dest.exists()


@pytest.mark.parametrize("moved", [False, True])
def test_window_mode_ignores_empty_click_and_revalidates_target(rig, suggested, monkeypatch, moved):
    _, entries = suggested
    old = entries[0]
    def pick(p):
        spy = QSignalSpy(p.picked)
        QTest.mouseClick(p, Qt.LeftButton, pos=QPoint(170, 90))
        assert spy.count() == 0
        entries.clear()
        if moved:
            entries.append(SimpleNamespace(**{**vars(old), "rect": old.rect.translated(4, 0)}))
        QTest.mouseClick(p, Qt.LeftButton, pos=QPoint(25, 31))
    _dialogs(monkeypatch, _start, lambda d: d.reject())
    monkeypatch.setattr(ac._WindowPicker, "show_on_screen", _show(pick))
    assert ac.choose(rig.dest) is None
    assert not rig.native and not rig.grabs


def test_late_hover_result_cannot_override_a_different_click(rig, suggested, monkeypatch):
    _, entries = suggested
    entries.append(SimpleNamespace(hwnd=9, owner="Other", title="Other",
                                   rect=QRectF(-205, 80, 60, 30)))
    first = rig.report.copy()
    first.fill(Qt.red)
    tasks = []
    monkeypatch.setattr(ac, "QThreadPool", SimpleNamespace(
        globalInstance=lambda: SimpleNamespace(start=tasks.append)))

    def pick(p):
        p._set_hover(ac.QPointF(25, 31))
        p._delay.stop()
        p._read()
        assert tasks[0].number == 7
        QTest.mouseClick(p, Qt.LeftButton, pos=QPoint(99, 31))
        tasks[0].signals.finished.emit(first)
        QTest.qWait(20)
        assert p._picture is None and tasks[1].number == 9
        tasks[1].signals.finished.emit(rig.report)

    _dialogs(monkeypatch, _start, _share)
    monkeypatch.setattr(ac._WindowPicker, "show_on_screen", _show(pick))
    assert ac.choose(rig.dest) == rig.report
    assert not rig.grabs


def test_escape_during_read_discards_late_picture(rig, suggested, monkeypatch):
    tasks = []
    monkeypatch.setattr(ac, "QThreadPool", SimpleNamespace(
        globalInstance=lambda: SimpleNamespace(start=tasks.append)))

    def pick(p):
        QTest.mouseClick(p, Qt.LeftButton, pos=QPoint(25, 31))
        QTest.keyClick(p, Qt.Key_Escape)

    _dialogs(monkeypatch, _start)
    monkeypatch.setattr(ac._WindowPicker, "show_on_screen", _show(pick))
    assert ac.choose(rig.dest) is None
    tasks[0].signals.finished.emit(rig.report)
    QTest.qWait(20)
    assert not rig.dest.exists() and not rig.grabs


def test_window_read_failure_can_be_recovered_with_explicit_area_choice(rig, suggested, monkeypatch):
    monkeypatch.setattr(ac.macos, "isolated_window", lambda n: None)

    def area(dialog):
        assert not rig.grabs
        _modes(dialog)["Part of the screen"].click()
        _start(dialog)

    _dialogs(monkeypatch, lambda d: _allow_button(d).click(), area, _share)
    monkeypatch.setattr(ac._Picker, "show_on_screen", _show(_drag))
    assert ac.choose(rig.dest, suggested[0]) == rig.image.copy(30, 45, 90, 45)
    assert rig.grabs == [rig.screens[1]]


def test_mac_reader_copies_pixels_before_releasing_native_storage(monkeypatch):
    import ctypes
    array = (ctypes.c_uint32 * 2)(0xff123456, 0xff654321)
    released = []

    def pixels(number, width, height):
        assert number == 35
        width._obj.value, height._obj.value = 2, 1
        return ctypes.addressof(array)

    def free(address):
        assert address == ctypes.addressof(array)
        array[0] = array[1] = 0
        released.append(address)

    monkeypatch.setattr(ac.macos, "_window_library", lambda: SimpleNamespace(
        window_pixels=pixels, window_free=free))
    for bad in (None, True, 0, -1, 1 << 32):
        assert ac.macos.isolated_window(bad) is None
    result = ac.macos.isolated_window(35)
    assert len(released) == 1
    assert [result.pixel(i, 0) for i in range(2)] == [0xff123456, 0xff654321]


def test_area_keeps_suggested_report_and_excludes_cover(rig, suggested, monkeypatch):
    request, windows = suggested
    windows.insert(0, SimpleNamespace(hwnd=9, owner="Other", name="Cover", title="Cover",
                                     rect=QRectF(-250, 80, 30, 30)))
    # The right half would be covered if this were a display grab.
    rig.report.fill(Qt.red)
    for x in range(45, 90):
        for y in range(45):
            rig.report.setPixelColor(x, y, QColor("green"))
    expected = rig.report.copy(48, 6, 36, 30)

    def area(d):
        _modes(d)["Part of one window"].click()
        assert "Orders.png" in d.findChild(QComboBox).currentText()
        assert "area" in _allow_button(d).text()
        assert not rig.native and not rig.grabs
        _allow_button(d).click()

    def crop(p):
        assert p.grab.image == rig.report
        assert rig.native == [7] and not rig.grabs
        rendered = QImage(p.size(), QImage.Format_RGB32)
        p.render(rendered)
        target = p.to_local(expected.rect().translated(48, 6))
        assert rendered.pixelColor(target.center().toPoint()) == QColor("green")
        _drag(p, target.bottomRight().toPoint(), target.topLeft().toPoint())

    def review(d):
        assert any("hidden" in label.text() and "area" in label.text()
                   for label in d.findChildren(QLabel))
        assert d.findChild(QScrollArea).widget().picture.toImage().convertToFormat(
            expected.format()) == expected
        _share(d)

    _dialogs(monkeypatch, area, review)
    monkeypatch.setattr(ac._Picker, "show_on_screen", _show(crop))
    assert ac.choose(rig.dest, request) == expected
    assert rig.native == [7] and not rig.grabs


@pytest.mark.parametrize("stop", ["missing", "read failure", "cancel drag",
                                  "cancel review", "permission", "removed"])
def test_window_area_cannot_fall_back_or_send_whole_window(rig, suggested, monkeypatch, stop):
    request, windows = suggested
    def area(d):
        _modes(d)["Part of one window"].click()
        if stop == "missing":
            windows.clear()
        _allow_button(d).click()

    def crop(p):
        assert stop in ("cancel drag", "cancel review")
        spy = QSignalSpy(p.picked)
        point = p.to_local(rig.report.rect()).center().toPoint()
        _drag(p, QPoint(1, 1), point)
        _drag(p, point, point + QPoint(1, 1))
        assert spy.count() == 0
        if stop == "cancel drag":
            QTest.keyClick(p, Qt.Key_Escape)
        else:
            _drag(p, point, point + QPoint(10, 10))

    def reject(d):
        if stop in ("missing", "read failure"):
            assert any("couldn’t isolate" in label.text() for label in d.findChildren(QLabel))
        else:
            assert stop == "cancel review" and d.findChild(QScrollArea)
        d.reject()

    if stop == "read failure":
        monkeypatch.setattr(ac.macos, "isolated_window", lambda n: None)
    if stop == "removed":
        run = ac._run_picker
        def unplug(*args):
            image = run(*args)
            rig.screens.clear()
            return image
        monkeypatch.setattr(ac, "_run_picker", unplug)
    if stop == "permission":
        states = iter(["allowed", "denied"])
        monkeypatch.setattr(ac.macos, "screen_capture_state", lambda: next(states))
    seen = _dialogs(monkeypatch, area, reject)
    monkeypatch.setattr(ac._Picker, "show_on_screen", _show(crop))
    if stop == "permission":
        with pytest.raises(ac._CaptureFailure, match="Screen Recording"):
            ac.choose(rig.dest, request)
    else:
        assert ac.choose(rig.dest, request) is None
    assert len(seen) == (2 if stop in ("missing", "read failure", "cancel review") else 1)
    assert not rig.grabs and not rig.dest.exists()


@pytest.mark.parametrize("windows", [True, False])
def test_manual_window_then_crop_preserves_clipped_native_pixels(
        rig, suggested, monkeypatch, windows):
    report = suggested[1][0]
    if windows:
        origin = QPoint(-450, 75)
        report.rect = QRect(30, 45, 90, 45).translated(origin)
        monkeypatch.setattr(ac.macos, "IS_MAC", False)
        monkeypatch.setattr(ac.capture, "IS_WINDOWS", True)
        monkeypatch.setattr(ac.capture, "win32", SimpleNamespace(
            monitors=lambda: {"Second": QRect(origin, QSize(300, 150))},
            window_picture=ac.macos.isolated_window))
    rig.report = QImage(900, 450, QImage.Format_RGB32)
    rig.report.fill(Qt.blue)

    def select(d):
        _modes(d)["Part of one window"].click()
        combo = d.findChild(QComboBox)
        combo.setCurrentIndex(combo.findText("Display 2", Qt.MatchStartsWith))
        assert _allow_button(d).text() == "Choose a window…"
        _allow_button(d).click()

    def crop(p):
        # The fitted picture is 104 by 52 logical points. Drag from its
        # centre to the bottom right beyond the picture. No backdrop survives.
        frame = p.to_local(rig.report.rect())
        assert frame == QRectF(48, 48, 104, 52)
        _drag(p, frame.center().toPoint(), QPoint(195, 130))

    _dialogs(monkeypatch, select, _share)
    monkeypatch.setattr(ac._WindowPicker, "show_on_screen", _show(
        lambda p: QTest.mouseClick(p, Qt.LeftButton, pos=QPoint(25, 31))))
    monkeypatch.setattr(ac._Picker, "show_on_screen", _show(crop))
    assert ac.choose(rig.dest) == rig.report.copy(450, 225, 450, 225)
    assert not rig.grabs and rig.native == [7]


@pytest.mark.parametrize("crop", [False, True])
def test_parsed_mac_window_survives_chooser_and_capture(rig, suggested, monkeypatch, crop):
    request, _ = suggested
    rows = [dict(kCGWindowLayer=0, kCGWindowOwnerPID=1, kCGWindowNumber=7,
                 kCGWindowBounds=QRectF(-280, 80, 60, 30),
                 kCGWindowOwnerName="Preview", kCGWindowName="Orders.png")]
    monkeypatch.setattr(ac.macos, "_window_info", lambda include_covers: rows)
    monkeypatch.setattr(ac, "_windows", ac.macos.list_windows)

    def select(d):
        if crop:
            _modes(d)["Part of one window"].click()
        assert d.findChild(QComboBox).currentText() == "Preview — Orders.png"
        assert _allow_button(d).text() == ("Choose an area…" if crop else "Continue to preview")
        _allow_button(d).click()

    def drag(p):
        target = p.to_local(QRect(12, 6, 36, 30))
        _drag(p, target.topLeft().toPoint(), target.bottomRight().toPoint())

    monkeypatch.setattr(ac._WindowArea, "show_on_screen", _show(drag))
    _dialogs(monkeypatch, select, _share)
    expected = rig.report.copy(12, 6, 36, 30) if crop else rig.report
    assert ac.choose(rig.dest, request) == expected
    assert rig.native == [7] and not rig.grabs


@pytest.mark.parametrize("named", [False, True])
def test_changing_mode_retains_the_selected_display(rig, suggested, monkeypatch, named):
    def select(d):
        combo = d.findChild(QComboBox)
        combo.setCurrentIndex(combo.findText("Display 2", Qt.MatchStartsWith))
        _modes(d)["Part of one window"].click()
        assert combo.currentText().startswith("Display 2")
        _modes(d)["Part of the screen"].click()
        assert combo.currentText().startswith("Display 2")
        _modes(d)["Whole window"].click()
        assert combo.currentText().startswith("Display 2")
        d.reject()
    _dialogs(monkeypatch, select)
    assert ac.choose(rig.dest, suggested[0] if named else None) is None
    assert not rig.native and not rig.grabs


@pytest.mark.parametrize("back", ["Whole window", "Part of one window"])
def test_screen_detour_restores_named_window(rig, suggested, monkeypatch, back):
    request, windows = suggested

    def select(dialog):
        combo = dialog.findChild(QComboBox)
        assert "Orders.png" in combo.currentText()
        _modes(dialog)["Part of the screen"].click()
        assert "Second" in combo.currentText()
        _modes(dialog)[back].click()
        assert "Orders.png" in combo.currentText()
        _allow_button(dialog).click()

    _dialogs(monkeypatch, select)
    screen, target, mode = ac._pick_screen(rig.dest, 2000, request)
    assert screen is rig.screens[1] and target is windows[0]
    assert mode == (ac._Source.WINDOW if back == "Whole window" else ac._Source.WINDOW_AREA)
    assert not rig.grabs and not rig.native


def test_screen_change_respects_manual_display_over_suggestion(rig, suggested, monkeypatch):
    def select(dialog):
        combo = dialog.findChild(QComboBox)
        _modes(dialog)["Part of the screen"].click()
        combo.setCurrentIndex(0)
        _modes(dialog)["Part of one window"].click()
        assert "Main" in combo.currentText() and "Choose another window" in combo.currentText()
        _allow_button(dialog).click()

    _dialogs(monkeypatch, select)
    assert ac._pick_screen(rig.dest, 2000, suggested[0]) == (
        rig.screens[0], None, ac._Source.WINDOW_AREA)
    assert not rig.grabs and not rig.native
