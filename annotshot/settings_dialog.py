"""Settings…: five tabs. Keys -- every action's shortcut, each with its own
Reset, Reset all, and the capture key that works from anywhere. Capture --
quick capture (copy each capture, then minimize) and whether the last
captures are kept in the Recent pane. Look -- the theme (Light, Dark,
Retro), applied to the whole app the moment it is picked. AI assistants --
local commands and one-time capture for assistants, off by
default (AgentsPage, below). About -- the
same content as About Annotshot… (help.about_widget builds both).

Every change applies and is saved at once; a key already in use is refused
with one line naming what uses it. The window owns the rules
(MainWindow.set_shortcut / set_hotkey); this page only shows them.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import (QEvent, QKeyCombination, QSignalBlocker, Qt, QTimer,
                            Signal)
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFormLayout, QFrame,
                               QGridLayout, QHBoxLayout,
                               QLabel, QPushButton, QScrollArea, QTabWidget,
                               QVBoxLayout, QWidget, QSpacerItem, QSizePolicy, QStyle)

from . import agent_settings, agent_skills, hotkey, recent, theme
from .help import about_widget
from .shortcut_field import ShortcutField
from .mainwindow import HOTKEY_NAME, SHORTCUT_ROWS

COPY_TEXT = "Copy to the clipboard right after each capture"
MINIMIZE_TEXT = "Then minimize the window"


class SettingsDialog(QDialog):
    def __init__(self, window, agent_services=None):
        super().__init__(window)
        self.setWindowTitle("Annotshot settings")
        self.window_ = window
        self._message_owner = "capture"
        self._shown_outcome = None
        self.edits: dict[str, ShortcutField] = {}
        self.resets: dict[str, QPushButton] = {}
        self._guides_to_hide = set()
        self._guide_collapse = QTimer(self)
        self._guide_collapse.setSingleShot(True)
        self._guide_collapse.timeout.connect(self._collapse_guides)
        tabs = QTabWidget(self)
        tabs.addTab(self._keys_tab(), "Shortcuts")
        tabs.addTab(self._capture_tab(), "Capture")
        tabs.addTab(self._look_tab(), "Look")
        self.agents = AgentsPage(window, agent_services, self)
        tabs.addTab(self.agents, "AI assistants")
        tabs.addTab(about_widget(self, on_help=lambda: window._help_from(self)),
                    "About")
        self.tabs = tabs
        self.message = QLabel(self)
        self.message.setWordWrap(True)
        self.message.setObjectName("settingsMessage")
        self.retheme()
        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        self.reset_all = buttons.addButton("Reset all",
                                           QDialogButtonBox.ResetRole)
        self.reset_all.clicked.connect(self._reset_all)
        box = QVBoxLayout(self)
        box.addWidget(tabs)
        box.addWidget(self.message)
        box.addWidget(buttons)
        # Give step 3 room on a laptop while leaving space for the frame.
        screen = window.screen() or QApplication.primaryScreen()
        available = screen.availableGeometry().height() if screen else 688
        self.resize(520, min(720, max(420, available - 48)))
        window.keyStateChanged.connect(self.refresh_capture_key)
        self.refresh_capture_key()
        tabs.currentChanged.connect(lambda _: self._end_fields('page'))
        tabs.currentChanged.connect(self._tab_changed)
        QApplication.instance().installEventFilter(self)

    def retheme(self) -> None:
        """The refusal line's red, in the current theme (theme.apply calls
        this; the rest of the window follows the app's look by itself)."""
        self.message.setStyleSheet(
            f"color: {theme.color('error').name()};")
        box = getattr(self, "theme_box", None)
        if box is not None and box.currentData() != theme.current():
            box.blockSignals(True)          # shown, not picked again
            box.setCurrentIndex(theme.NAMES.index(theme.current()))
            box.blockSignals(False)
        if hasattr(self, '_label_hint'):
            self._label_hint.changeSize(max(label.sizeHint().width() for label in self._key_labels),
                                        0, QSizePolicy.Preferred, QSizePolicy.Fixed)
            self.key_scroll.widget().layout().invalidate()

    # -- the Shortcuts tab --------------------------------------------------
    def _edit(self, seq: QKeySequence) -> ShortcutField:
        return ShortcutField(seq, self, owner=self.window_)

    def _keys_tab(self) -> QWidget:
        page = QWidget(self)
        grid = QGridLayout(page)
        grid.setColumnStretch(1, 1)
        grid.setAlignment(Qt.AlignTop)
        w = self.window_
        self._guides = {}
        self._extra_controls = []
        self.hotkey_edit = self._edit(w.hotkey_sequence())
        self.hotkey_edit.setAccessibleName(HOTKEY_NAME)
        self.hotkey_edit.chordEntered.connect(self.commit_hotkey, Qt.DirectConnection)
        # Clearing capture uses Off: retain the saved choice and publish any
        # failed native release through the existing owner transaction.
        self.hotkey_edit.clearRequested.connect(lambda: self._off_toggled(True),
                                               Qt.DirectConnection)
        self.hotkey_off = QCheckBox("Off", page)
        self.hotkey_off.setAccessibleName(f'{HOTKEY_NAME}: Off')
        self.hotkey_off.setChecked(w.hotkey_off())
        self.hotkey_off.toggled.connect(self._off_toggled)
        label = QLabel(HOTKEY_NAME, page)
        label.setWordWrap(True)
        label.setBuddy(self.hotkey_edit)
        label.setToolTip("Works while Annotshot is not in front")
        labels = [label]
        grid.addWidget(label, 0, 0)
        cell = QWidget(page)
        h = QHBoxLayout(cell)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.hotkey_edit, 1)
        h.addWidget(self.hotkey_off)
        grid.addWidget(cell, 0, 1)
        self.hotkey_reset = QPushButton("Reset", page)
        self.hotkey_reset.setAccessibleName(f'{HOTKEY_NAME}: Reset')
        self.hotkey_reset.clicked.connect(self.reset_hotkey)
        grid.addWidget(self.hotkey_reset, 0, 2)
        self._add_guide(grid, 1, self.hotkey_edit, page)
        if not w.hotkey.available:          # Linux: not built yet
            label.setText(f"{HOTKEY_NAME} — {hotkey.NOT_ON_LINUX}")
            for x in (label, self.hotkey_edit, self.hotkey_off, self.hotkey_reset):
                x.setEnabled(False)
        line = QFrame(page)
        line.setFrameShape(QFrame.HLine)
        grid.addWidget(line, 2, 0, 1, 3)
        row = 3
        common = ('capture', 'copy', 'save')
        rows = [(key, dict(SHORTCUT_ROWS)[key]) for key in common]
        rows.extend((key, name) for key, name in SHORTCUT_ROWS if key not in common)
        self._extra_count = len(rows) - len(common)
        for index, (key, name) in enumerate(rows):
            if index == len(common):
                self.more_shortcuts = QPushButton(f'More shortcuts ({self._extra_count})', page)
                self.more_shortcuts.setIcon(self.style().standardIcon(QStyle.SP_ArrowRight))
                self.more_shortcuts.setCheckable(True)
                self.more_shortcuts.setAccessibleName('More shortcuts')
                self.more_shortcuts.setAccessibleDescription(
                    f'Show or hide the other {self._extra_count} shortcut settings')
                self.more_shortcuts.toggled.connect(self._more_toggled)
                grid.addWidget(self.more_shortcuts, row, 0, 1, 3, Qt.AlignLeft)
                row += 1
            a = w.shortcut_actions[key]
            edit = self._edit(a.shortcut())
            edit.setAccessibleName(name)
            edit.chordEntered.connect(lambda seq, k=key: self.commit(k, seq),
                                      Qt.DirectConnection)
            edit.clearRequested.connect(lambda k=key: self.commit(k, QKeySequence()),
                                        Qt.DirectConnection)
            # The field's existing trailing action reports ×. The owner gives
            # ordinary clear its F35 meaning, also for programmatic clear().
            edit.clearButton().defaultAction().triggered.connect(
                lambda _=False, k=key: self.commit(k, QKeySequence()))
            reset = QPushButton("Reset", page)
            reset.setAccessibleName(f'{name}: Reset')
            reset.clicked.connect(lambda _=False, k=key: self.reset(k))
            label = QLabel(name, page)
            label.setWordWrap(True)
            label.setBuddy(edit)
            labels.append(label)
            grid.addWidget(label, row, 0)
            grid.addWidget(edit, row, 1)
            grid.addWidget(reset, row, 2)
            self._add_guide(grid, row + 1, edit, page)
            if index >= len(common):
                self._extra_controls.extend((label, edit, reset))
                for control in (label, edit, reset):
                    control.hide()
            self.edits[key], self.resets[key] = edit, reset
            row += 2
        # Preserve the full list's preferred column width while allowing it
        # to shrink on a small dialog. The spacer has no row height.
        self._key_labels = labels
        self._label_hint = QSpacerItem(max(label.sizeHint().width() for label in labels),
                                      0, QSizePolicy.Preferred, QSizePolicy.Fixed)
        grid.addItem(self._label_hint, 0, 0)
        # Widget construction follows the visible order, including the Off cell.
        chain = [self.hotkey_edit, self.hotkey_off, self.hotkey_reset]
        for index, key in enumerate(self.edits):
            if index == len(common):
                chain.append(self.more_shortcuts)
            chain.extend((self.edits[key], self.resets[key]))
        for left, right in zip(chain, chain[1:]):
            QWidget.setTabOrder(left, right)
        grid.setRowStretch(row, 1)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        # Reserve the existing gutter in both disclosure states. Folding or
        # adding a guide must not change the key box or its clear hit target.
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)
        self.key_scroll = scroll
        return scroll

    def _add_guide(self, grid, row, field, page):
        guide = QLabel(page)
        guide.setWordWrap(True)
        guide.setObjectName('settingsNote')
        guide.hide()
        grid.addWidget(guide, row, 0, 1, 3)
        self._guides[field] = guide
        def show(text):
            guide.setText(text)
            if text:
                self._guides_to_hide.discard(guide)
                guide.setMinimumHeight(0)
                guide.setMaximumHeight(16777215)
                guide.show()
            elif guide.isVisible() and QApplication.mouseButtons() != Qt.NoButton:
                # Blur may occur during a press on a lower row. Clear the
                # words now; hold its space until that original click ends.
                guide.setFixedHeight(guide.height())
                self._guides_to_hide.add(guide)
            else:
                self._hide_guide(guide)
            if text and hasattr(self, 'key_scroll'):
                self.key_scroll.ensureWidgetVisible(field)
        field.guidanceChanged.connect(show)

    def _hide_guide(self, guide):
        self._guides_to_hide.discard(guide)
        guide.hide()
        guide.setMinimumHeight(0)
        guide.setMaximumHeight(16777215)

    def _collapse_guides(self):
        for guide in tuple(self._guides_to_hide):
            if not guide.text():
                self._hide_guide(guide)

    def _more_toggled(self, expanded):
        focus = QApplication.focusWidget()
        if not expanded and focus in self._extra_controls:
            self.more_shortcuts.setFocus(Qt.OtherFocusReason)
        for control in self._extra_controls:
            control.setVisible(expanded)
        if not expanded:
            for field in self.edits.values():
                if field in self._extra_controls:
                    field.endInput('fold')
        self.more_shortcuts.setAccessibleDescription(
            ('Expanded. Hide' if expanded else 'Collapsed. Show') +
            f' the other {self._extra_count} shortcut settings')
        self.more_shortcuts.setIcon(self.style().standardIcon(
            QStyle.SP_ArrowDown if expanded else QStyle.SP_ArrowRight))

    def say(self, text: str | None, owner="local") -> None:
        self._message_owner = owner
        self.message.setText(text or "")

    def _show_key(self, key: str) -> None:
        with QSignalBlocker(self.edits[key]):
            self.edits[key].setKeySequence(
                self.window_.shortcut_actions[key].shortcut())

    def commit(self, key: str, sequence=None) -> str | None:
        """A deliberate row choice, once. A3 keeps the old keypad twin."""
        field = self.edits[key]
        seq = QKeySequence(field.keySequence() if sequence is None else sequence)
        if sequence is not None and not seq.isEmpty():
            combo = seq[0]
            seq = QKeySequence(QKeyCombination(
                combo.keyboardModifiers() & ~Qt.KeypadModifier, combo.key()))
        problem = self.window_.set_shortcut(key, seq)
        taken = problem is None
        self.say(problem or self.window_.key_state()["outcome"])
        self._show_key(key)
        field.settleChord(self.window_.shortcut_actions[key].shortcut(), taken, origin=sequence)
        return problem

    def reset(self, key: str) -> str | None:
        self._end_fields('control')
        problem = self.window_.reset_shortcut(key)
        self.say(problem or self.window_.key_state()["outcome"])
        self._show_key(key)
        return problem

    def refresh_capture_key(self):
        state = self.window_.key_state()
        outcome_changed = self._shown_outcome != state["outcome"]
        self._shown_outcome = state["outcome"]
        # Compare the field's saved presentation, including while X is empty.
        # An identical passive publish must not interrupt preview or a live cap.
        if outcome_changed or self.hotkey_edit._sequence != state["requested"]:
            self._restore_capture_field()
        else:
            with QSignalBlocker(self.hotkey_off):
                self.hotkey_off.setChecked(state["off"])
        if self._message_owner == "capture" or outcome_changed:
            self.say(state["outcome"], "capture")

    def _restore_capture_field(self):
        state = self.window_.key_state()
        with QSignalBlocker(self.hotkey_off):
            self.hotkey_edit.setKeySequence(state["requested"])
            self.hotkey_off.setChecked(state["off"])

    def _end_fields(self, reason):
        for field in (*self.edits.values(), self.hotkey_edit):
            field.endInput(reason)

    def _off_toggled(self, off):
        self._end_fields('control')
        self._message_owner = "capture"
        self.window_.set_hotkey(self.window_.hotkey_sequence(), off, True)
        self.refresh_capture_key()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.MouseButtonRelease and self._guides_to_hide:
            self._guide_collapse.start(0)
        if (event.type() == QEvent.FocusIn and isinstance(watched, QWidget)
                and event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
                and self.key_scroll.widget().isAncestorOf(watched)):
            # A shortcut field's text cursor can be visible while its lower
            # edge is clipped. Allow room for the next row of key guidance
            # using the same 50 px margin as QScrollArea.ensureWidgetVisible.
            centre = watched.mapTo(self.key_scroll.widget(), watched.rect().center())
            self.key_scroll.ensureVisible(centre.x(), centre.y(), 0, watched.height() // 2 + 50)
        # Observation only: hand off a try before the triggering input. No
        # key identity, flags, field state, ownership or consumption here.
        # A window mouse press arrives before QWidget assigns child focus.
        # A departing FocusAboutToChange may instead be the legitimate Try
        # minimize; it supplies no evidence that the person has returned.
        return_click = event.type() == QEvent.MouseButtonPress and watched is self.windowHandle()
        child_input = (event.type() in (QEvent.WindowActivate, QEvent.FocusIn,
                                       QEvent.KeyPress, QEvent.MouseButtonPress)
                       and isinstance(watched, QWidget)
                       and (watched is self or self.isAncestorOf(watched)))
        if ((return_click or child_input) and self.isVisible()
                and self.window_._key_try is not None):
            self.window_.end_key_try("Try cancelled")
        return super().eventFilter(watched, event)

    def showEvent(self, event):
        self.window_.end_key_try("Try cancelled")
        super().showEvent(event)

    def done(self, result):
        self._end_fields("leave")
        self.agents.cancel_test()
        super().done(result)

    def closeEvent(self, event):
        self._end_fields("leave")
        self.agents.cancel_test()
        super().closeEvent(event)

    def _tab_changed(self, index: int) -> None:
        # Read the machine (skill folders, command) only when the page is
        # looked at, never while the dialog is merely built.
        active = self.tabs.widget(index) is self.agents
        self.reset_all.setVisible(not active)
        if active:
            self.agents.refresh()

    def capture_key_has_focus(self):
        focus = QApplication.focusWidget()
        return (self.isVisible() and QApplication.applicationState() == Qt.ApplicationActive
                and (focus is self.hotkey_edit or self.hotkey_edit.isAncestorOf(focus)))

    def commit_hotkey(self, sequence=None, *, explicit=True) -> str | None:
        if not explicit:
            self.hotkey_edit.endInput('passive')
            self._restore_capture_field()
            return None
        self._message_owner = "capture"
        seq = QKeySequence(self.hotkey_edit.keySequence() if sequence is None else sequence)
        previous_backend = self.window_.hotkey._backend
        problem = self.window_.set_hotkey(seq,
                                         self.hotkey_off.isChecked() if sequence is None else False, True)
        w = self.window_
        # A successful setter return takes the chord. A replacement may also
        # take it and report an old-handle release fault: its primary changed.
        # A validation refusal keeps its primary, even for exact legacy re-entry.
        if problem is None or w.hotkey._backend is not previous_backend:
            taken = (not w.hotkey.cleanup_blocked and w.hotkey.registered
                     and not w.hotkey_off() and w.hotkey.sequence == seq)
        else:
            taken = False
        self.refresh_capture_key()
        self.hotkey_edit.settleChord(w.hotkey_sequence(), bool(taken), origin=sequence)
        return problem

    def reset_hotkey(self) -> str | None:
        self._end_fields('control')
        self._message_owner = "capture"
        problem = self.window_._apply_key(QKeySequence(hotkey.DEFAULT),
                                          self.hotkey_off.isChecked(), reset=True)
        self.refresh_capture_key()
        return problem

    def _reset_all(self) -> None:
        self._end_fields('control')
        self._message_owner = "capture"
        w = self.window_
        problem = w.reset_all_shortcuts()
        for key in self.edits:
            self._show_key(key)
        self.refresh_capture_key()

    # -- the Capture tab ----------------------------------------------------
    def _capture_tab(self) -> QWidget:
        page = QWidget(self)
        box = QVBoxLayout(page)
        w = self.window_
        self.quick_copy = QCheckBox(COPY_TEXT, page)
        self.quick_minimize = QCheckBox(MINIMIZE_TEXT, page)
        self.quick_copy.setChecked(w.quick_copy())
        self.quick_minimize.setChecked(
            w.settings.value("capture/minimize", False, type=bool))
        self.quick_minimize.setEnabled(self.quick_copy.isChecked())
        self.quick_copy.toggled.connect(self._copy_toggled)
        self.quick_minimize.toggled.connect(
            lambda on: w.settings.setValue("capture/minimize", bool(on)))
        where = "the Dock" if sys.platform == "darwin" else "the taskbar"
        note = QLabel("Automatic copying also copies the whole picture on your first edit "
                      "after reopening it. "
                      f"With both options on, a new capture minimizes Annotshot to {where}. " +
                      ("Click Annotshot in the Dock to bring it back." if sys.platform == "darwin" else
                       "Click Annotshot on the taskbar to bring it back."), page)
        note.setWordWrap(True)
        note.setObjectName("settingsNote")
        box.addWidget(self.quick_copy)
        inset = QHBoxLayout()
        inset.addSpacing(22)
        inset.addWidget(self.quick_minimize)
        box.addLayout(inset)
        box.addSpacing(8)
        box.addWidget(note)
        box.addSpacing(16)
        self.count_control = recent.CaptureCountControl(w, page, earlier=True)
        self.keep_recent = self.count_control.spin
        box.addWidget(self.count_control)
        self.keep_running = QCheckBox(
            "Keep Annotshot running when its window is closed", page)
        self.keep_running.setChecked(w.keep_running())
        if sys.platform == "linux":
            self.keep_running.setEnabled(False)
            self.keep_running.setToolTip("Not available on Linux yet")
        self.keep_running.toggled.connect(w.set_keep_running)
        box.addWidget(self.keep_running)
        box.addStretch(1)
        return page

    def _copy_toggled(self, on: bool) -> None:
        self.window_.settings.setValue("capture/copy", bool(on))
        self.quick_minimize.setEnabled(on)

    # -- the Look tab -------------------------------------------------------
    def _look_tab(self) -> QWidget:
        page = QWidget(self)
        form = QFormLayout(page)
        self.theme_box = QComboBox(page)
        self.theme_box.setObjectName("themeBox")
        for key, name in theme.CHOICES:
            self.theme_box.addItem(name, key)
        self.theme_box.setCurrentIndex(theme.NAMES.index(theme.current()))
        self.theme_box.setToolTip("Light, Dark or Retro (the pixel font); "
                                  "applied at once")
        self.theme_box.currentIndexChanged.connect(self._theme_picked)
        form.addRow("Theme", self.theme_box)
        self.remember_props = QCheckBox(
            "Start each tool with the settings I used last", page)
        self.remember_props.setChecked(self.window_.view.remember_props)
        self.remember_props.toggled.connect(self.window_.set_remember_props)
        form.addRow(self.remember_props)
        self.reset_props = QPushButton("Reset to factory settings", page)
        self.reset_props.clicked.connect(self._reset_props)
        form.addRow(self.reset_props)
        return page

    def _reset_props(self) -> None:
        self.window_.reset_tool_defaults()
        self.say("Reset")

    def _theme_picked(self, index: int) -> None:
        self.window_.set_theme(self.theme_box.itemData(index))


# -- the AI assistants tab ----------------------------------------------------
STATUS_TEXT = {
    agent_skills.NONE: "Not set up",
    agent_skills.CURRENT: "Set up. Start a new chat.",
    agent_skills.OUTDATED: "Set up, but out of date. Update it to match this version.",
    agent_skills.MODIFIED: "You edited this skill file, so Annotshot leaves it alone.",
    agent_skills.FOREIGN: "A different skill already uses this name; Annotshot leaves it alone.",
    agent_skills.UNSAFE: "This location cannot be used safely.",
}
PRIVACY_TEXT = (
    "Your assistant may send pictures and plain text notes to its provider. "
    "Editable files include the original picture under your marks.")
FRESH_TEXT = (
    "Set up installs a skill asking your assistant to use Annotshot first for screenshots "
    "across all projects. Your assistant’s permissions still apply. Start a new chat afterwards.")
REMOVE_TEXT = (
    "Remove deletes those instructions. Your pictures and settings stay.")
STEP_TITLES = (
    "1. Let assistants use Annotshot",
    "2. Tell your assistant about Annotshot",
    "3. Check it works",
)


class AgentsPage(QScrollArea):
    """Settings > AI assistants, in three steps: permission, instructions, check.
    Reads and writes the window's own settings; nothing is read from the machine
    until refresh() (when the tab is shown)."""
    testDone = Signal(int, object)          # (test number, ProbeResult)

    def __init__(self, window, services, parent=None):
        super().__init__(parent)
        self.window_ = window
        self.services = services or agent_settings.Services()
        self._test = None                   # (number, handle) while running
        self._test_number = 0
        self._found = None                  # (launcher, skill states) after refresh()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        page = QWidget(self)
        box = QVBoxLayout(page)
        box.setSpacing(8)
        self.step_headings = [self._heading(title, page) for title in STEP_TITLES]
        box.addWidget(self.step_headings[0])
        self.commands = QCheckBox("Allow local commands", page)
        self.commands.setAccessibleDescription(
            "Any local program can ask Annotshot to read a picture or project and return an edited copy.")
        self.capture = QCheckBox("Allow screenshot requests", page)
        self.capture.setAccessibleDescription(
            "You choose a window or area and approve each picture.")
        self.capture_note = self._note(
            "Optional. You choose a window or area and approve each picture.", page)
        self.env_note = self._note(
            f"Turned off here by the {agent_settings.ENV_DISABLE} environment variable. "
            "Your saved choices are kept and apply again when it is removed.", page)
        self.env_note.hide()
        box.addWidget(self.commands)
        box.addWidget(self._note(
            self.commands.accessibleDescription(), page))
        for widget in (self.capture, self.capture_note):
            inset = QHBoxLayout()
            inset.addSpacing(22)
            inset.addWidget(widget, 1)
            box.addLayout(inset)
        box.addWidget(self.env_note)
        self.privacy = self._note(PRIVACY_TEXT, page)
        box.addWidget(self.privacy)
        box.addWidget(self._rule(page))
        box.addWidget(self.step_headings[1])
        box.addWidget(self._note(FRESH_TEXT, page))
        self.off_hint = self._note("", page)
        box.addWidget(self.off_hint)
        self.setup_problem = self._note("", page)
        box.addWidget(self.setup_problem)
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.rows: dict[str, tuple[QLabel, QPushButton, QPushButton]] = {}
        for row, client in enumerate(agent_skills.CLIENTS.values()):
            name = QLabel(client.name, page)
            status = self._note("", page)
            status.setAccessibleName(f"{client.name} skill status")
            setup = QPushButton("Set up", page)
            setup.setAccessibleName(f"{client.name}: Set up")
            setup.clicked.connect(lambda _=False, k=client.key: self.set_up(k))
            remove = QPushButton("Remove", page)
            remove.setAccessibleName(f"{client.name}: Remove")
            remove.clicked.connect(lambda _=False, k=client.key: self.remove(k))
            for widget in (name, status, setup, remove):
                widget.setToolTip(client.shown)
            grid.addWidget(name, row, 0)
            grid.addWidget(status, row, 1)
            grid.addWidget(setup, row, 2)
            grid.addWidget(remove, row, 3)
            self.rows[client.key] = (status, setup, remove)
        box.addLayout(grid)
        self.message = self._note("", page)
        self.message.hide()
        self.message.setAccessibleName("Assistant setup message")
        box.addWidget(self.message)
        box.addWidget(self._note(REMOVE_TEXT, page))
        box.addWidget(self._rule(page))
        box.addWidget(self.step_headings[2])
        box.addWidget(self._note(
            "Test connection checks the local command. It can’t tell whether "
            "your assistant loaded the skill.", page))
        self.next_step = self._note("", page)
        self.next_step.setAccessibleName("Next step")
        box.addWidget(self.next_step)
        self.test_button = QPushButton("Test connection", page)
        self.test_button.clicked.connect(self.start_test)
        box.addWidget(self.test_button, 0, Qt.AlignLeft)
        self.test_result = self._note("", page)
        self.test_result.setAccessibleName("Test connection result")
        box.addWidget(self.test_result)
        # Reference detail, so it comes last.
        self.launcher_label = self._note("", page)
        self.launcher_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.addWidget(self.launcher_label)
        box.addStretch(1)
        self.setWidget(page)
        self.commands.toggled.connect(self._commands_toggled)
        self.capture.toggled.connect(self._capture_toggled)
        self.testDone.connect(self._test_finished)
        self._show_flags()                  # settings only; no machine reads yet

    @staticmethod
    def _heading(text, parent):
        label = QLabel(text, parent)
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        label.setWordWrap(True)
        return label

    @staticmethod
    def _note(text, parent) -> QLabel:
        label = QLabel(parent)
        label.setTextFormat(Qt.PlainText)
        label.setText(text)
        label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        label.setWordWrap(True)
        label.setObjectName("settingsNote")
        return label

    @staticmethod
    def _rule(parent) -> QFrame:
        line = QFrame(parent)
        line.setFrameShape(QFrame.HLine)
        return line

    # -- the switches ---------------------------------------------------------
    def _locked(self) -> bool:
        return agent_settings.environment_disabled(self.services.env())

    def _show_flags(self) -> None:
        settings = self.window_.settings
        settings.sync()
        enabled, capture = agent_settings.read_flags(settings)
        locked = self._locked()
        for box, on in ((self.commands, enabled), (self.capture, capture)):
            with QSignalBlocker(box):
                box.setChecked(on)
        self.commands.setEnabled(not locked)
        self.capture.setEnabled(enabled and not locked)
        self.env_note.setVisible(locked)
        self._show_guidance()

    def _show_guidance(self) -> None:
        """The words that depend on the switches and, once the tab has been
        shown, on what refresh() found. Changes nothing."""
        enabled, capture = agent_settings.read_flags(self.window_.settings)
        locked = self._locked()
        if locked:
            hint = "Local commands are off. Set up does not turn them on."
        elif not enabled:
            hint = "Set up alone gives no permission. Local commands are off."
        else:
            hint = ""

        problem, states = "", None
        if self._found is not None:
            launcher, states = self._found
            if launcher is None:
                problem = ("Set up is not available. No command an assistant could "
                           "run was found for this install.")
            elif not launcher.available:
                problem = launcher.note

        if locked:
            step = f"Local commands are disabled by {agent_settings.ENV_DISABLE}."
        elif not enabled:
            step = "Turn on Allow local commands in step 1."
        elif problem:
            step = "First, fix the problem shown in step 2, then press Test connection."
        elif states is not None and not states & {
                agent_skills.CURRENT, agent_skills.OUTDATED, agent_skills.MODIFIED}:
            step = ("Set up your assistant in step 2." if agent_skills.NONE in states else
                    "Check the skill locations in step 2. Annotshot cannot install there.")
        elif (states is not None and agent_skills.OUTDATED in states
              and agent_skills.CURRENT not in states):
            step = "Press Update in step 2, then start a new chat."
        else:
            ask = ("ask your assistant for a screenshot, which you approve" if capture
                   else "give your assistant a picture file and ask it to add an arrow")
            step = f"Start a new chat and {ask}."

        for label, words in ((self.off_hint, hint), (self.setup_problem, problem),
                             (self.next_step, step)):
            label.setText(words)
            label.setVisible(bool(words))

    def _write(self, saved: bool) -> None:
        self._show_flags()
        if self._test is None:
            self.test_result.setText("")    # it described the earlier switches
        if not saved:
            self.say("Annotshot could not save this setting.")

    def _commands_toggled(self, on: bool) -> None:
        self.say("")
        self._write(agent_settings.set_commands(self.window_.settings, on))

    def _capture_toggled(self, on: bool) -> None:
        self.say("")
        self._write(agent_settings.set_capture(self.window_.settings, on))

    def say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))

    # -- the skills -----------------------------------------------------------
    def _expected(self):
        """(launcher, skill text) for now, or (None, None) if there is no command."""
        launcher = self.services.launcher()
        if launcher is None or launcher.kind == "mac-transient":
            return launcher, None
        try:
            return launcher, agent_skills.render(launcher, agent_settings.__version__)
        except agent_skills.SkillError:
            return None, None

    def refresh(self) -> None:
        """Re-read the switches, the command and each skill location."""
        self._show_flags()
        launcher, text = self._expected()
        if launcher is None:
            self.launcher_label.setText(
                "No command an assistant could run was found for this install.")
        else:
            self.launcher_label.setText(
                "Local command\n" + launcher.shown
                + ("" if launcher.available else f"\n{launcher.note}"))
        home = self.services.home()
        states = set()
        for key, client in agent_skills.CLIENTS.items():
            status_label, setup, remove = self.rows[key]
            found = agent_skills.status(client, home, text)
            states.add(found.state)
            words = STATUS_TEXT[found.state]
            if found.state in (agent_skills.MODIFIED, agent_skills.FOREIGN,
                               agent_skills.UNSAFE):
                words = f"{words} {found.detail or found.path}"
            status_label.setText(words)
            setup.setText("Update" if found.state == agent_skills.OUTDATED else "Set up")
            setup.setAccessibleName(f"{client.name}: {setup.text()}")
            setup.setEnabled(found.state in (agent_skills.NONE, agent_skills.OUTDATED)
                             and text is not None)
            remove.setEnabled(found.state in (agent_skills.CURRENT, agent_skills.OUTDATED))
        self._found = (launcher, states)
        self._show_guidance()

    def set_up(self, key: str) -> None:
        client = agent_skills.CLIENTS[key]
        launcher, text = self._expected()
        if text is None:
            self.say(launcher.note if launcher else
                     "Annotshot found no command an assistant could run, so it did not write a skill.")
            return
        try:
            done = agent_skills.install(client, self.services.home(), text)
        except agent_skills.SkillError as error:
            self.say(str(error))
        else:
            enabled, _ = agent_settings.read_flags(self.window_.settings)
            words = f"Skill {done} for {client.name} at {client.shown}. Start a new chat to use it."
            if self._locked() or not enabled:
                words = (f"Skill {done} for {client.name} at {client.shown}. Commands are "
                         "off, and setting up did not turn them on. See step 1, then "
                         "start a new chat.")
            if not launcher.available:
                words += f" {launcher.note}"
            self.say(words)
        self.refresh()

    def remove(self, key: str) -> None:
        client = agent_skills.CLIENTS[key]
        try:
            done = agent_skills.remove(client, self.services.home())
        except agent_skills.SkillError as error:
            self.say(str(error))
        else:
            self.say(f"Skill {done} for {client.name}. Start a new chat to refresh the list.")
        self.refresh()

    # -- test connection ------------------------------------------------------
    def start_test(self) -> None:
        if self._test is not None:
            return
        launcher = self.services.launcher()
        if launcher is None:
            self.test_result.setText(
                "No command an assistant could run was found for this install.")
            return
        if launcher.kind == "mac-transient":
            self.test_result.setText(launcher.note)
            return
        self._test_number += 1
        number = self._test_number
        self.test_button.setEnabled(False)
        self.test_result.setText("Testing…")
        self._test = (number, None)

        def done(result, n=number):
            try:                            # may arrive on the probe's own thread
                self.testDone.emit(n, result)
            except RuntimeError:            # the page is already gone
                pass
        handle = self.services.start_probe(launcher, done)
        if self._test is not None and self._test[0] == number:
            self._test = (number, handle)

    def _test_finished(self, number: int, result) -> None:
        if self._test is None or self._test[0] != number:
            return                          # cancelled or superseded
        self._test = None
        self.test_button.setEnabled(True)
        enabled, capture = agent_settings.read_flags(self.window_.settings)
        locked = self._locked()
        self.test_result.setText(agent_settings.describe(
            result, enabled=enabled and not locked, capture=capture and not locked))

    def cancel_test(self) -> None:
        if self._test is not None:
            handle = self._test[1]
            self._test = None
            if handle is not None:
                handle.cancel()
            self.test_button.setEnabled(True)
            self.test_result.setText("")
