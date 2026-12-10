"""Round G: real offscreen fields, isolated preferences and fake native handles."""
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QInputMethodEvent, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from annotshot import hotkey
from annotshot.mainwindow import SHORTCUT_ROWS
import test_s33_settings_key_field as s33
import test_s35_settings_tab_keys as s35
import test_s37_own_key_field as s37
from test_s33_settings_key_field import rig
from test_s37_own_key_field import case


@pytest.fixture(params=[Qt.Key_Backspace, Qt.Key_Delete], ids=['Backspace', 'Delete'])
def clear_key(request):
    return request.param


@pytest.mark.parametrize('row', [key for key, _ in SHORTCUT_ROWS])
def test_clear_every_local_binding(rig, case, clear_key, row):
    w = s33.setup(rig, case)

    def action(page):
        field = page.edits[row]
        s35.place(rig, field)
        others = {k: a.shortcuts() for k, a in w.shortcut_actions.items() if k != row}
        global_before = w.key_state().copy(), dict(rig.backend.held), list(rig.backend.calls)
        writes, calls, chords = s37.observe(rig, w, page)
        triggered = []
        w.shortcut_actions[row].triggered.connect(lambda: triggered.append(1))
        # QTest includes ShortcutOverride. A window Delete shortcut must not
        # act on selected marks while Settings owns this physical key.
        QTest.keyClick(field, clear_key)
        assert calls == {'set_shortcut': [((row, QKeySequence()), {})], 'set_hotkey': []}
        assert not chords and not triggered and not w._s33_captures
        assert w.shortcut_actions[row].shortcuts() == []
        assert w.settings.contains(f'shortcuts/{row}')
        assert w.settings.value(f'shortcuts/{row}') == ''
        assert {k: a.shortcuts() for k, a in w.shortcut_actions.items() if k != row} == others
        assert (w.key_state(), dict(rig.backend.held), list(rig.backend.calls)) == global_before
        s37.shown(field, '', ())
        assert not field.hasUnfinishedInput() and not field.clearButton().isVisible()
        assert QApplication.focusWidget() is field and page.isVisible()
        assert page.message.text() == ''
        after = s37.invariant(rig, w, page)
        s37.edge(field, Qt.Key_Tab)
        assert QApplication.focusWidget() is page.resets[row]
        assert s37.invariant(rig, w, page) == after
        s37.edge(QApplication.focusWidget(), Qt.Key_Escape)
        assert not page.isVisible() and s37.invariant(rig, w, page) == after

    s33.visit(rig, w, action)
    # Loading the stored empty value must not revive a default or its alias.
    again = rig.create(relaunch=True, settings_page=False, help_window=False)
    assert again.shortcut_actions[row].shortcuts() == []
    assert again.reset_shortcut(row) is None
    assert again.shortcut_actions[row].shortcuts() == list(again.default_shortcuts[row])


@pytest.mark.parametrize('state,variant', [
    ('D', 'ordinary'), ('Y', 'ordinary'), ('U', 'ordinary'), ('O', 'ordinary'),
    ('R', 'ordinary'), ('F', 'ordinary'), ('F', 'two_handles'),
    ('TD', 'ordinary'), ('TY', 'ordinary'), ('U', 'legacy'),
])
def test_global_clear_is_off_and_keeps_release_failures_visible(rig, case, clear_key, state, variant):
    w = s33.setup(rig, s33.Case(9, case.platform, state, 'k_off', variant))
    saved = w.hotkey_sequence()
    stored = w.settings.value('hotkey/sequence', None)
    held = dict(rig.backend.held)
    failed = next((seq for backend, seq in w.hotkey._retained
                   if backend.identity in rig.backend.fail_release), None)
    if failed is None and w.hotkey.registered and w.hotkey._backend.identity in rig.backend.fail_release:
        failed = QKeySequence(w.hotkey.sequence)

    def action(page):
        field = page.hotkey_edit
        s35.place(rig, field)
        writes, calls, chords = s37.observe(rig, w, page)
        QTest.keyClick(field, clear_key)
        assert calls == {'set_shortcut': [], 'set_hotkey': [((saved, True, True), {})]}
        assert not chords and not w._s33_captures
        assert w.hotkey_off() and page.hotkey_off.isChecked()
        assert w.hotkey_sequence() == saved and w.settings.value('hotkey/sequence', None) == stored
        s37.raised(field, saved, rig)
        assert not field.hasUnfinishedInput() and QApplication.focusWidget() is field
        if failed is not None:
            reason = hotkey.RELEASE.format(key=rig.words(failed))
            assert page.message.text() == reason
            assert w.key_state()['outcome'] == reason
            assert dict(rig.backend.held) == held and w.hotkey.registered
            assert w.key_state()['menu'] == ['Retry turn off']
            assert w.key_state()['button'] == 'Choose another key'
            # A subsequent fresh clear is a real retry, not a lost handle.
            rig.backend.fail_release.clear()
            QTest.keyClick(field, clear_key)
            assert len(calls['set_hotkey']) == 2
        else:
            assert len(calls['set_hotkey']) == 1
        assert not rig.backend.held and not w.hotkey.registered and not w.hotkey._retained
        assert page.message.text() == '' and w.key_state()['line'] == 'Capture key is off.'
        assert w.key_state()['button'] == 'Key off'
        assert all(entry[1] == 'hotkey/off' for entry in writes)
        after = s37.invariant(rig, w, page)
        s37.edge(field, Qt.Key_Escape)
        assert not page.isVisible() and s37.invariant(rig, w, page) == after

    s33.visit(rig, w, action)
    again = rig.create(relaunch=True, settings_page=False, help_window=False)
    assert again.hotkey_off() and again.hotkey_sequence() == saved
    assert again.apply_hotkey() is None and not again.hotkey.registered


@pytest.mark.parametrize('row', ['copy', 'hotkey'])
@pytest.mark.parametrize('history', ['rest', 'preview', 'clear_button', 'refusal', 'dead'])
@pytest.mark.parametrize('keypad', [False, True])
def test_clear_retires_draft_and_claims_override_only_on_press(rig, case, clear_key, row, history, keypad):
    w = s33.setup(rig, case)

    def action(page):
        field = s37.field_for(page, row)
        s35.place(rig, field)
        if history == 'preview':
            s37.edge(field, Qt.Key_Shift, Qt.ShiftModifier)
        elif history == 'clear_button':
            QTest.mouseClick(field.clearButton(), Qt.LeftButton)
        elif history == 'refusal':
            s37.edge(field, Qt.Key_Z, Qt.ControlModifier)
            s37.up(field, Qt.Key_Z)
            assert 'already used' in page.message.text()
        elif history == 'dead':
            s37.edge(field, Qt.Key_Dead_Acute)
        writes, calls, chords = s37.observe(rig, w, page)
        before = s37.invariant(rig, w, page), field.text(), field._paint_parts
        flags = Qt.KeypadModifier if keypad else Qt.NoModifier
        override = s37.edge(field, clear_key, flags, QEvent.ShortcutOverride)
        assert override.isAccepted()
        assert (s37.invariant(rig, w, page), field.text(), field._paint_parts) == before
        s37.edge(field, clear_key, flags)
        assert not field.hasUnfinishedInput() and not field.accessibleDescription()
        assert field.keySequence() == (w.hotkey_sequence() if row == 'hotkey' else QKeySequence())
        assert len(calls['set_hotkey' if row == 'hotkey' else 'set_shortcut']) == 1
        assert page.message.text() == '' and not chords
        # Neither repeat, duplicate down, release, nor a late modifier-up is
        # another choice, including while the key remains down across blur.
        after = s37.invariant(rig, w, page), len(writes)
        for repeat in (True, False):
            s37.edge(field, clear_key, flags, repeat=repeat)
        s35.place(rig, page.resets['copy'])
        s37.up(QApplication.focusWidget(), clear_key, flags)
        s37.up(QApplication.focusWidget(), Qt.Key_Shift)
        assert (s37.invariant(rig, w, page), len(writes)) == after

    s33.visit(rig, w, action)


@pytest.mark.parametrize('row', ['copy', 'hotkey'])
@pytest.mark.parametrize('mods', [Qt.ControlModifier, Qt.AltModifier, Qt.ShiftModifier, Qt.MetaModifier])
def test_modified_delete_keys_are_chords_including_collision(rig, case, clear_key, row, mods):
    w = s33.setup(rig, case)
    candidate = QKeySequence(s37.QKeyCombination(mods, clear_key))
    # Give this candidate a real owner so even a valid local chord is refused.
    assert w.set_shortcut('help', candidate) is None

    def action(page):
        field = s37.field_for(page, row)
        s35.place(rig, field)
        before = s37.invariant(rig, w, page)
        _, calls, chords = s37.observe(rig, w, page)
        s37.edge(field, clear_key, mods)
        assert chords == [candidate]
        setter = 'set_hotkey' if row == 'hotkey' else 'set_shortcut'
        assert len(calls[setter]) == 1
        assert s37.invariant(rig, w, page)[:4] == before[:4]
        assert page.message.text()
        if row == 'copy':
            assert 'already used by Help' in page.message.text()
        assert not w.hotkey_off()
        s37.shown(field, rig.words(w.hotkey_sequence() if row == 'hotkey' else w.a_copy.shortcut()))

    s33.visit(rig, w, action)


@pytest.mark.parametrize('row', ['copy', 'hotkey'])
@pytest.mark.parametrize('composition', ['preedit', 'compose', 'altgr'])
def test_composition_delete_does_not_clear_a_binding(rig, case, clear_key, row, composition):
    w = s33.setup(rig, case)

    def action(page):
        field = s37.field_for(page, row)
        s35.place(rig, field)
        if composition == 'preedit':
            QApplication.sendEvent(field, QInputMethodEvent('draft', []))
        elif composition == 'compose':
            s37.edge(field, Qt.Key_Multi_key)
        else:
            s37.edge(field, Qt.Key_AltGr, Qt.GroupSwitchModifier)
        before = s37.invariant(rig, w, page)
        _, calls, chords = s37.observe(rig, w, page)
        QTest.keyClick(field, clear_key)
        assert s37.invariant(rig, w, page) == before
        assert not chords and calls == {'set_shortcut': [], 'set_hotkey': []}

    s33.visit(rig, w, action)


def test_regular_text_editing_is_unchanged(rig, case, clear_key):
    w = s33.setup(rig, case)

    def action(page):
        text = QLineEdit('abcd', page)
        text.show()
        s35.place(rig, text)
        text.setCursorPosition(2)
        before = s37.invariant(rig, w, page)
        _, calls, chords = s37.observe(rig, w, page)
        QTest.keyClick(text, clear_key)
        assert text.text() == ('acd' if clear_key == Qt.Key_Backspace else 'abd')
        assert QApplication.focusWidget() is text
        assert s37.invariant(rig, w, page) == before
        assert not chords and calls == {'set_shortcut': [], 'set_hotkey': []}

    s33.visit(rig, w, action)


@pytest.mark.parametrize('row', ['copy', 'hotkey'])
def test_held_clear_cannot_erase_a_later_choice(rig, case, clear_key, row):
    w = s33.setup(rig, case)

    def action(page):
        field = s37.field_for(page, row)
        s35.place(rig, field)
        _, calls, _ = s37.observe(rig, w, page)
        s37.edge(field, clear_key)
        s37.edge(field, Qt.Key_F8)
        s37.up(field, Qt.Key_F8)
        assert field.keySequence() == QKeySequence('F8')
        before = s37.invariant(rig, w, page)
        s35.place(rig, page.resets['copy'])
        s35.place(rig, field)
        s37.edge(field, clear_key)  # same unresolved physical down
        s37.edge(field, clear_key, repeat=True)
        assert s37.invariant(rig, w, page) == before
        assert field.keySequence() == QKeySequence('F8')
        setter = 'set_hotkey' if row == 'hotkey' else 'set_shortcut'
        assert len(calls[setter]) == 2
        s37.up(field, clear_key)
        s37.edge(field, clear_key)  # release evidence makes a fresh choice
        assert len(calls[setter]) == 3
        assert w.hotkey_off() if row == 'hotkey' else field.keySequence().isEmpty()

    s33.visit(rig, w, action)


@pytest.mark.parametrize('row', ['copy', 'hotkey'])
def test_newer_chord_during_clear_presentation_wins(rig, case, clear_key, row):
    w = s33.setup(rig, case)

    def action(page):
        field = s37.field_for(page, row)
        s35.place(rig, field)
        s37.edge(field, Qt.Key_Shift, Qt.ShiftModifier)
        _, calls, chords = s37.observe(rig, w, page)
        field.guidanceChanged.connect(lambda text: s37.edge(field, Qt.Key_F8) if not text else None)
        s37.edge(field, clear_key)
        assert chords == [QKeySequence('F8')]
        setter = 'set_hotkey' if row == 'hotkey' else 'set_shortcut'
        assert len(calls[setter]) == 1
        assert field.keySequence() == QKeySequence('F8') and not w.hotkey_off()

    s33.visit(rig, w, action)


def test_unavailable_capture_field_cannot_clear(rig, case, clear_key):
    w = s33.setup(rig, case)
    rig.monkeypatch.setattr(rig.backend, 'available', False)

    def action(page):
        field = page.hotkey_edit
        assert not field.isEnabled()
        before = s37.invariant(rig, w, page)
        _, calls, chords = s37.observe(rig, w, page)
        s37.edge(field, clear_key)
        assert s37.invariant(rig, w, page) == before
        assert not chords and calls == {'set_shortcut': [], 'set_hotkey': []}

    s33.visit(rig, w, action)


def test_local_clear_retries_capture_after_freeing_its_chord(rig, case, clear_key):
    w = rig.create(saved='Alt+Y', local='Alt+Y', settings_page=False, help_window=False)
    assert w.apply_hotkey() and not w.hotkey.registered
    w.show()
    w.activateWindow()
    rig.qapp.processEvents()

    def action(page):
        field = page.edits['copy']
        s35.place(rig, field)
        assert 'already used by Copy image' in page.message.text()
        _, calls, chords = s37.observe(rig, w, page)
        QTest.keyClick(field, clear_key)
        assert calls == {'set_shortcut': [(('copy', QKeySequence()), {})], 'set_hotkey': []}
        assert not chords and field.keySequence().isEmpty()
        assert w.hotkey.registered and w.hotkey.sequence == QKeySequence('Alt+Y')
        assert not w.hotkey_off() and page.message.text() == ''
        assert list(rig.backend.held.values()) == ['Alt+Y']

    s33.visit(rig, w, action)
