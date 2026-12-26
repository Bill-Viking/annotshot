"""s78: Settings > AI assistants. Offscreen Qt. Home folder, launcher, probe and
environment are injected through agent_settings.Services; settings are the
window's own (conftest points them at a private ini). The real home folder,
real skill folders, real processes and the clipboard are never touched."""
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QRect, QSettings, Qt
from PySide6.QtWidgets import QLabel

from annotshot import agent_settings as ag
from annotshot import agent_skills as sk
from annotshot.settings_dialog import SettingsDialog
from test_s3 import fake_hotkey          # noqa: F401  (a recording capture-key backend)

SHARED, DEDICATED = "codex", "claude"
DEDICATED_FOLDER = ".claude"
APP = ag.Launcher("app", ("/Applications/Annotshot.app/Contents/MacOS/Annotshot",))
OK = ag.ProbeResult("ok", "x", "0.4.7", False, False)


@pytest.fixture
def window(qapp):
    from annotshot.app import make_app
    from annotshot.mainwindow import MainWindow
    make_app()
    w = MainWindow()
    w.view.resize(900, 600)
    yield w
    w.deleteLater()
    # The offscreen tests never run the outer event loop. Retire the dialog
    # and its application-wide keyboard filter before making another one.
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.fixture(autouse=True)
def no_real_machine(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "real-home-guard"))
    monkeypatch.delenv(ag.ENV_DISABLE, raising=False)


class Rig:
    """Injected machine: a home folder, a launcher, a probe that waits for the test."""

    def __init__(self, tmp_path, launcher=APP):
        self.home = tmp_path / "Fake Home"
        self.home.mkdir()
        self.launcher, self.env = launcher, {}
        self.home_reads, self.probes = 0, []
        self.services = ag.Services(home=self._home, launcher=lambda: self.launcher,
                                    start_probe=self._probe, env=lambda: self.env)

    def _home(self):
        self.home_reads += 1
        return self.home

    def _probe(self, launcher, on_done):
        handle = Handle(on_done)
        self.probes.append(handle)
        return handle


class Handle:
    def __init__(self, on_done):
        self.on_done, self.cancelled = on_done, False

    def cancel(self):
        self.cancelled = True


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def make(window, rig):
    dialog = SettingsDialog(window, agent_services=rig.services)
    return dialog, dialog.agents


def show_tab(dialog):
    dialog.tabs.setCurrentWidget(dialog.agents)


def saved(window):
    s = QSettings(window.settings.fileName(), QSettings.IniFormat)
    return (s.value(ag.ENABLED_KEY, False, type=bool), s.value(ag.CAPTURE_KEY, False, type=bool))


def texts(page):
    return [label.text() for label in page.findChildren(QLabel)]


def pump(qapp, until, seconds=3.0):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.01)
    return until()


# -- placement ------------------------------------------------------------------
def test_tab_sits_before_about_and_is_found_by_its_label(window, rig):
    dialog, page = make(window, rig)
    names = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
    assert names[-1] == "About" and "AI assistants" in names
    assert dialog.tabs.widget(names.index("AI assistants")) is page
    assert names[:3] == ["Shortcuts", "Capture", "Look"]
    dialog.deleteLater()


def test_nothing_is_read_from_the_machine_until_the_tab_is_shown(window, rig):
    dialog, page = make(window, rig)
    assert rig.home_reads == 0
    assert not (page.commands.isChecked() or page.capture.isChecked())
    show_tab(dialog)
    assert rig.home_reads == 1 and page.launcher_label.text().startswith("Local command")
    assert "Not set up" in page.rows[SHARED][0].text() and "Not set up" in page.rows[DEDICATED][0].text()
    dialog.deleteLater()


# -- the switches ---------------------------------------------------------------
def test_both_switches_start_off_and_capture_waits_for_commands(window, rig):
    dialog, page = make(window, rig)
    assert (page.commands.isChecked(), page.capture.isChecked()) == (False, False)
    assert page.commands.isEnabled() and not page.capture.isEnabled()
    assert saved(window) == (False, False)
    dialog.deleteLater()


def test_switches_persist_and_capture_is_never_hidden_reenabled(window, rig):
    dialog, page = make(window, rig)
    page.commands.setChecked(True)
    assert saved(window) == (True, False) and page.capture.isEnabled()
    page.capture.setChecked(True)
    assert saved(window) == (True, True)
    page.commands.setChecked(False)
    assert saved(window) == (False, False)
    assert not page.capture.isChecked() and not page.capture.isEnabled()
    page.commands.setChecked(True)
    assert saved(window) == (True, False) and not page.capture.isChecked()
    dialog.deleteLater()


def test_a_second_dialog_shows_what_was_saved(window, rig):
    dialog, page = make(window, rig)
    page.commands.setChecked(True)
    page.capture.setChecked(True)
    dialog.deleteLater()
    again, page2 = make(window, rig)
    assert page2.commands.isChecked() and page2.capture.isChecked()
    again.deleteLater()


def test_environment_disable_locks_both_and_keeps_saved_choices(window, rig):
    window.settings.setValue(ag.ENABLED_KEY, True)
    window.settings.setValue(ag.CAPTURE_KEY, True)
    window.settings.sync()
    rig.env = {ag.ENV_DISABLE: "1"}
    dialog, page = make(window, rig)
    assert not page.commands.isEnabled() and not page.capture.isEnabled()
    assert not page.env_note.isHidden() and ag.ENV_DISABLE in page.env_note.text()
    assert saved(window) == (True, True)                 # shown, not rewritten
    dialog.deleteLater()


def test_privacy_disclosure_names_recipient_originals_and_cloud(window, rig):
    dialog, page = make(window, rig)
    words = page.privacy.text()
    for needle in ("assistant may send", "to its provider",
                   "original picture under", "plain text"):
        assert needle in words
    everything = " ".join(texts(page))
    assert "Start a new chat" in everything
    assert "use Annotshot first for screenshots across all projects" in everything
    assert "permissions still apply" in everything
    dialog.deleteLater()


# -- the skills -----------------------------------------------------------------
def test_set_up_and_remove_each_assistant_on_its_own(window, rig):
    dialog, page = make(window, rig)
    show_tab(dialog)
    shared_status, shared_set, shared_remove = page.rows[SHARED]
    dedicated_status, dedicated_set, dedicated_remove = page.rows[DEDICATED]
    assert shared_set.isEnabled() and not shared_remove.isEnabled()
    shared_set.click()
    shared_file = rig.home / ".agents" / "skills" / "annotshot" / "SKILL.md"
    assert shared_file.is_file() and not (rig.home / DEDICATED_FOLDER).exists()
    assert "Set up." in shared_status.text() and "Not set up" in dedicated_status.text()
    assert not shared_set.isEnabled() and shared_remove.isEnabled()
    assert "Commands are off" in page.message.text() and "new chat" in page.message.text()
    assert saved(window) == (False, False)               # setting up grants nothing
    dedicated_set.click()
    assert (rig.home / DEDICATED_FOLDER / "skills" / "annotshot" / "SKILL.md").is_file()
    shared_remove.click()
    assert not shared_file.exists() and (rig.home / DEDICATED_FOLDER / "skills" / "annotshot").is_dir()
    assert "Not set up" in shared_status.text() and "Set up." in dedicated_status.text()
    dedicated_remove.click()
    assert not (rig.home / DEDICATED_FOLDER / "skills" / "annotshot" / "SKILL.md").exists()
    assert saved(window) == (False, False)
    dialog.deleteLater()


def test_an_older_skill_offers_update_and_a_user_edit_is_left_alone(window, rig):
    older = sk.render(ag.Launcher("app", ("/old/Annotshot",)), "0.4.6", windows=False)
    sk.install(sk.CLIENTS[SHARED], rig.home, older)
    dialog, page = make(window, rig)
    show_tab(dialog)
    status, setup, remove = page.rows[SHARED]
    assert setup.text() == "Update" and setup.isEnabled() and "out of date" in status.text()
    setup.click()
    assert sk.skill_path(sk.CLIENTS[SHARED], rig.home).read_text(encoding="utf-8") != older
    assert setup.text() == "Set up" and not setup.isEnabled()
    path = sk.skill_path(sk.CLIENTS[SHARED], rig.home)
    path.write_text(path.read_text(encoding="utf-8") + "my rule\n", encoding="utf-8")
    page.refresh()
    kept = path.read_bytes()
    assert "You edited" in status.text() and not setup.isEnabled() and not remove.isEnabled()
    page.remove(SHARED)                                  # even called directly
    page.set_up(SHARED)
    assert path.read_bytes() == kept and "You edited" in page.message.text()
    dialog.deleteLater()


def test_someone_elses_skill_is_never_overwritten(window, rig):
    path = sk.skill_path(sk.CLIENTS[DEDICATED], rig.home)
    path.parent.mkdir(parents=True)
    path.write_text("---\nname: annotshot\n---\nmine\n", encoding="utf-8")
    dialog, page = make(window, rig)
    show_tab(dialog)
    status, setup, remove = page.rows[DEDICATED]
    assert "different skill" in status.text() and not setup.isEnabled() and not remove.isEnabled()
    page.set_up(DEDICATED)
    page.remove(DEDICATED)
    assert path.read_text(encoding="utf-8") == "---\nname: annotshot\n---\nmine\n"
    dialog.deleteLater()


def test_without_a_launcher_no_skill_is_written(window, rig):
    rig.launcher = None
    dialog, page = make(window, rig)
    show_tab(dialog)
    assert "No command" in page.launcher_label.text()
    assert not page.rows[SHARED][1].isEnabled()
    page.set_up(SHARED)
    assert "no command" in page.message.text() and not (rig.home / ".agents").exists()
    page.start_test()
    assert "No command" in page.test_result.text() and rig.probes == []
    dialog.deleteLater()


def test_temporary_mac_launcher_cannot_install_and_explains_move(window, rig):
    advice = "Move Annotshot to Applications and reopen it."
    rig.launcher = ag.Launcher("mac-transient", ("/Volumes/Example/Annotshot",),
                               available=False, note=advice)
    dialog, page = make(window, rig)
    show_tab(dialog)
    assert advice in page.launcher_label.text() and not page.rows[SHARED][1].isEnabled()
    page.set_up(SHARED)
    page.start_test()
    assert advice in page.message.text() and advice in page.test_result.text()
    assert not rig.probes and not (rig.home / ".agents").exists()
    dialog.deleteLater()


def test_an_off_store_alias_is_explained_in_the_tab(window, rig):
    rig.launcher = ag.Launcher("store-alias", (r"C:\Users\b\AppData\Local\Microsoft\WindowsApps\annotshot-agent.exe",),
                               None, False, ag.ALIAS_OFF)
    dialog, page = make(window, rig)
    show_tab(dialog)
    assert "App execution aliases" in page.launcher_label.text()
    dialog.deleteLater()


def test_accessible_names_and_tooltips_name_the_assistant_and_path(window, rig):
    dialog, page = make(window, rig)
    status, setup, remove = page.rows[DEDICATED]
    assert setup.accessibleName() == "Claude Code: Set up" and remove.accessibleName() == "Claude Code: Remove"
    assert status.accessibleName() == "Claude Code skill status"
    assert setup.toolTip() == "~/.claude/skills/annotshot/SKILL.md"
    assert page.test_button.text() == "Test connection"
    dialog.deleteLater()


# -- the three steps ------------------------------------------------------------
def tab_stops(page):
    """The page's keyboard stops, in the order Tab visits them."""
    stops, widget = [], page.commands
    for _ in range(1000):
        if (widget is not page and page.isAncestorOf(widget)
                and widget.focusPolicy() in (Qt.TabFocus, Qt.StrongFocus, Qt.WheelFocus)):
            stops.append(widget)
        widget = widget.nextInFocusChain()
        if widget == page.commands:
            break
    return stops


def test_three_steps_read_in_order_with_the_command_last(window, rig):
    dialog, page = make(window, rig)
    assert [h.text() for h in page.step_headings] == [
        "1. Let assistants use Annotshot",
        "2. Tell your assistant about Annotshot",
        "3. Check it works"]
    layout = page.widget().layout()
    first, second, third = (layout.indexOf(h) for h in page.step_headings)
    assert 0 <= first < layout.indexOf(page.commands) < second
    assert second < layout.indexOf(page.off_hint) < layout.indexOf(page.message) < third
    assert third < layout.indexOf(page.test_button) < layout.indexOf(page.test_result)
    assert layout.indexOf(page.test_result) < layout.indexOf(page.launcher_label)
    assert "Any local program can ask Annotshot" in " ".join(texts(page))
    assert "read a picture or project" in page.commands.accessibleDescription()
    assert "Remove deletes those instructions" in " ".join(texts(page))
    dialog.deleteLater()


def test_tab_order_follows_the_steps(window, rig):
    dialog, page = make(window, rig)
    page.commands.setChecked(True)                        # so every switch can take focus
    show_tab(dialog)
    assert tab_stops(page) == [
        page.commands, page.capture,
        page.rows[SHARED][1], page.rows[SHARED][2],
        page.rows[DEDICATED][1], page.rows[DEDICATED][2],
        page.test_button]
    dialog.deleteLater()


def test_with_commands_off_setting_up_never_reads_as_permission(window, rig):
    dialog, page = make(window, rig)
    show_tab(dialog)
    assert not page.off_hint.isHidden() and "gives no permission" in page.off_hint.text()
    assert page.next_step.text() == "Turn on Allow local commands in step 1."
    page.rows[SHARED][1].click()
    assert "setting up did not turn them on" in page.message.text()
    assert not page.off_hint.isHidden() and not page.commands.isChecked()
    assert not page.capture.isChecked() and not page.capture.isEnabled()
    assert saved(window) == (False, False)
    dialog.deleteLater()


def test_with_commands_on_the_next_step_follows_what_is_set_up(window, rig):
    dialog, page = make(window, rig)
    show_tab(dialog)
    page.commands.setChecked(True)
    assert page.off_hint.isHidden()
    assert page.next_step.text() == "Set up your assistant in step 2."
    page.rows[SHARED][1].click()
    assert "Start a new chat to use it" in page.message.text()
    assert "Commands are off" not in page.message.text()
    assert "Start a new chat" in page.next_step.text()
    assert "picture file" in page.next_step.text() and "screenshot" not in page.next_step.text()
    assert saved(window) == (True, False)                 # setting up adds no capture
    page.capture.setChecked(True)
    assert "screenshot, which you approve" in page.next_step.text()
    page.commands.setChecked(False)
    assert not page.off_hint.isHidden() and "step 1" in page.next_step.text()
    assert saved(window) == (False, False)
    dialog.deleteLater()


def test_an_older_skill_makes_update_the_next_step(window, rig):
    older = sk.render(ag.Launcher("app", ("/old/Annotshot",)), "0.4.6", windows=False)
    sk.install(sk.CLIENTS[SHARED], rig.home, older)
    dialog, page = make(window, rig)
    page.commands.setChecked(True)
    show_tab(dialog)
    assert page.next_step.text() == "Press Update in step 2, then start a new chat."
    dialog.deleteLater()


def test_guidance_when_the_environment_has_turned_assistants_off(window, rig):
    window.settings.setValue(ag.ENABLED_KEY, True)
    window.settings.setValue(ag.CAPTURE_KEY, True)
    window.settings.sync()
    rig.env = {ag.ENV_DISABLE: "1"}
    dialog, page = make(window, rig)
    show_tab(dialog)
    assert "does not turn them on" in page.off_hint.text()
    assert ag.ENV_DISABLE in page.next_step.text()
    page.rows[SHARED][1].click()
    assert "Commands are off" in page.message.text()
    assert saved(window) == (True, True)
    dialog.deleteLater()


@pytest.mark.parametrize("launcher, words", [
    (None, "Set up is not available"),
    (ag.Launcher("mac-transient", ("/Volumes/Example/Annotshot",), available=False,
                 note="Move Annotshot to Applications and reopen it."),
     "Move Annotshot to Applications"),
])
def test_why_set_up_is_unavailable_is_said_beside_the_buttons(window, rig, launcher, words):
    rig.launcher = launcher
    dialog, page = make(window, rig)
    page.commands.setChecked(True)
    assert page.setup_problem.isHidden()                  # nothing claimed before a look
    show_tab(dialog)
    assert not page.setup_problem.isHidden() and words in page.setup_problem.text()
    assert "fix the problem shown in step 2" in page.next_step.text()
    dialog.deleteLater()


def test_changing_a_switch_drops_a_finished_result_but_not_a_running_test(window, rig):
    dialog, page = make(window, rig)
    page.start_test()
    page.commands.setChecked(True)
    assert page.test_result.text() == "Testing…"
    rig.probes[0].on_done(OK)
    assert "answered" in page.test_result.text()
    page.commands.setChecked(False)
    assert page.test_result.text() == ""
    dialog.deleteLater()


# -- test connection ------------------------------------------------------------
def test_test_connection_reports_the_app_and_re_enables_the_button(window, rig):
    dialog, page = make(window, rig)
    page.start_test()
    assert not page.test_button.isEnabled() and page.test_result.text() == "Testing…"
    page.start_test()                                     # a second click is ignored
    assert len(rig.probes) == 1
    rig.probes[0].on_done(OK)
    assert page.test_button.isEnabled() and "Annotshot 0.4.7 answered" in page.test_result.text()
    assert "Commands off" in page.test_result.text()
    dialog.deleteLater()


def test_a_result_from_the_probe_thread_reaches_the_page(window, rig, qapp):
    dialog, page = make(window, rig)
    page.start_test()
    # Queue the reply before pumping Qt. A busy processEvents() can spend
    # the whole wait on older events and miss a reply posted during that pass.
    worker = threading.Thread(target=rig.probes[0].on_done, args=(OK,), daemon=True)
    worker.start()
    worker.join(timeout=3)
    assert not worker.is_alive(), "The simulated probe did not finish"
    assert not page.test_button.isEnabled() and page.test_result.text() == "Testing…"
    assert pump(qapp, lambda: page.test_button.isEnabled()), "Qt did not deliver the reply"
    assert "Annotshot 0.4.7 answered" in page.test_result.text()
    dialog.deleteLater()


def test_a_failed_test_says_what_failed(window, rig):
    dialog, page = make(window, rig)
    page.start_test()
    rig.probes[0].on_done(ag.ProbeResult("timeout", "No answer within 30 seconds."))
    assert page.test_result.text() == "No answer within 30 seconds." and page.test_button.isEnabled()
    dialog.deleteLater()


def test_the_test_compares_with_the_switches_shown(window, rig):
    dialog, page = make(window, rig)
    page.commands.setChecked(True)
    page.start_test()
    rig.probes[0].on_done(OK)                             # command reports off
    assert "does not match the switches" in page.test_result.text()
    dialog.deleteLater()


def test_closing_cancels_a_running_test_and_ignores_a_late_answer(window, rig):
    dialog, page = make(window, rig)
    page.start_test()
    handle = rig.probes[0]
    dialog.reject()
    assert handle.cancelled and page.test_button.isEnabled()
    handle.on_done(OK)                                    # arrives too late
    assert page.test_result.text() == ""
    dialog.deleteLater()


def test_a_probe_that_answers_at_once_is_handled(window, rig):
    rig.services.start_probe = lambda launcher, on_done: (on_done(OK), Handle(on_done))[1]
    dialog, page = make(window, rig)
    page.start_test()
    assert page.test_button.isEnabled() and "answered" in page.test_result.text()
    dialog.deleteLater()


# -- the other tabs and Reset all -----------------------------------------------
def test_other_tabs_still_work(window, rig):
    dialog, page = make(window, rig)
    for index in range(dialog.tabs.count()):
        dialog.tabs.setCurrentIndex(index)
    assert dialog.tabs.tabText(dialog.tabs.currentIndex()) == "About"
    on = dialog.quick_copy.isChecked()
    dialog.quick_copy.setChecked(not on)
    assert window.settings.value("capture/copy", False, type=bool) is (not on)
    assert dialog.theme_box.isEnabled() and dialog.remember_props.isEnabled()
    assert set(dialog.edits) and dialog.hotkey_reset is not None
    dialog.deleteLater()


def test_reset_all_resets_shortcuts_only_and_deletes_nothing(window, rig, fake_hotkey):
    dialog, page = make(window, rig)
    show_tab(dialog)
    page.commands.setChecked(True)
    page.capture.setChecked(True)
    page.rows[SHARED][1].click()
    path = sk.skill_path(sk.CLIENTS[SHARED], rig.home)
    before = path.read_bytes()
    dialog._reset_all()
    assert saved(window) == (True, True) and path.read_bytes() == before
    assert dialog.reset_all.isHidden()
    dialog.tabs.setCurrentIndex(0)
    assert not dialog.reset_all.isHidden()
    assert dialog.reset_all.text() == "Reset all"
    dialog.deleteLater()


@pytest.mark.parametrize("look", ["light", "dark", "retro"])
@pytest.mark.parametrize("usable_height", [824, 600])
def test_connection_button_at_laptop_and_short_screen_sizes(
        window, rig, qapp, monkeypatch, look, usable_height):
    from types import SimpleNamespace
    from annotshot import theme
    screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 1536, usable_height))
    monkeypatch.setattr(window, "screen", lambda: screen)
    original = theme.current()
    theme.apply(qapp, look)
    dialog, page = make(window, rig)
    try:
        dialog.show()
        show_tab(dialog)
        dialog.layout().activate()
        for _ in range(3):
            qapp.processEvents()
        assert dialog.width() == 520 and dialog.height() <= usable_height - 48
        assert page.horizontalScrollBar().maximum() == 0
        button = page.test_button
        if usable_height == 600:
            assert page.verticalScrollBar().maximum() > 0
            page.ensureWidgetVisible(button)
        viewport = page.viewport()
        assert button.focusPolicy() != Qt.NoFocus
        assert button.mapTo(viewport, button.rect().topLeft()).y() >= 0
        bottom = button.mapTo(viewport, button.rect().bottomLeft()).y()
        assert bottom <= viewport.height() - 8, (look, bottom, viewport.height())
    finally:
        dialog.close()
        dialog.deleteLater()
        theme.apply(qapp, original)


def test_guidance_does_not_suggest_unavailable_setup_or_repeated_probe(window, rig):
    for directory in (".agents", DEDICATED_FOLDER):
        path = rig.home / directory / "skills" / "annotshot" / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text("Unrelated instructions", encoding="utf-8")
    dialog, page = make(window, rig)
    show_tab(dialog)
    page.commands.setChecked(True)
    assert all(not setup.isEnabled() for _, setup, _ in page.rows.values())
    assert "cannot install" in page.next_step.text()
    page.start_test()
    rig.probes[0].on_done(ag.ProbeResult("ok", "", "0.4.7", True, False))
    assert "press Test connection" not in page.next_step.text()
    dialog.deleteLater()
