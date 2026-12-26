"""Finished typing closes a Text or Callout box around its words.

Offscreen only, with the real window and real presses. The expected sizes
come from Qt's own ideal width and document height, not the app's sums.
"""
import math

import pytest
from PySide6.QtCore import QEvent, QPointF, QRect, Qt
from PySide6.QtGui import QAbstractTextDocumentLayout, QImage, QPainter, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from annotshot import annotation_clipboard as aclip
from annotshot.items import CalloutItem, RectItem, TextBoxItem, item_from_dict
from annotshot.mainwindow import MainWindow
from annotshot.scene import Document
from annotshot.tools import Tool

AWAY = (600, 20)
TYPING = [Tool.TEXT, Tool.CALLOUT]


def settle():
    for _ in range(8):
        QApplication.processEvents()


@pytest.fixture
def window(qapp, white, monkeypatch):
    from annotshot.app import make_app
    make_app()
    assert qapp.platformName() == 'offscreen'
    monkeypatch.setattr(MainWindow, '_screen_area', lambda self: QRect(0, 0, 1280, 900))
    w = MainWindow()
    w._bind(Document(white))
    w.resize(1100, 720)
    w.show()  # the offscreen platform was asserted above
    settle()
    w.view.set_zoom(w.view.devicePixelRatioF())   # 1 scene px = 1 view px
    yield w
    w.doc.end_text_edit()
    w.doc.undo_stack.mark_exported()
    w._auto_copy_timer.stop()
    aclip.forget()
    w.hide()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def vp(w, point):
    return w.view.mapFromScene(QPointF(*point))


def pick(w, tool):
    QTest.mouseClick(w.tools_bar.widgetForAction(w.tool_actions[tool]), Qt.LeftButton)
    settle()


def click(w, point, button=Qt.LeftButton):
    QTest.mouseClick(w.view.viewport(), button, pos=vp(w, point))
    settle()


def drag(w, start, end):
    a, b, port = vp(w, start), vp(w, end), w.view.viewport()
    QTest.mousePress(port, Qt.LeftButton, pos=a)
    QTest.mouseMove(port, (a + b) / 2)
    QTest.mouseMove(port, b)
    QTest.mouseRelease(port, Qt.LeftButton, pos=b)
    settle()


def place(w, tool, start=(60, 40), end=(300, 160)):
    pick(w, tool)
    drag(w, start, end)
    item = w.doc.editing_item
    assert item is not None and item.geom()[:4] == (
        *start, end[0] - start[0], max(end[1] - start[1], item.geom()[3]))
    return item


def write(item, text):
    item.editor.textCursor().insertText(text)
    settle()


def finish(w, how):
    w.escape() if how == 'escape' else click(w, AWAY)
    assert not w.doc.is_editing() and w.view.tool is Tool.SELECT


def lines(item):
    """Where every laid-out line starts in the text."""
    starts, block = [], item.editor.document().begin()
    while block.isValid():
        layout = block.layout()
        starts += [block.position() + layout.lineAt(i).textStart()
                   for i in range(layout.lineCount())]
        block = block.next()
    return starts


def hugs(item):
    """The box is its text, as Qt measures it, plus the padding."""
    doc, pad = item.editor.document(), item.props['padding']
    width, height = item.geom()[2:4]
    return (abs(width - math.ceil(doc.idealWidth()) - 2 * pad) <= 1
            and height == math.ceil(doc.size().height() + 2 * pad))


def alone(item):
    """The exported picture with only this mark on a white page."""
    page = QImage(640, 360, QImage.Format_RGB32)
    page.fill(Qt.white)
    doc = Document(page)
    doc.add_items([item_from_dict(item.to_dict())])
    return doc.render_image()


def ink(image):
    """(left, top, right, bottom) of everything on the white page."""
    grey = image.convertToFormat(QImage.Format_Grayscale8)
    data, stride = bytes(grey.constBits()), grey.bytesPerLine()
    rows = [y for y in range(360) if data[y * stride:y * stride + 640].strip(b'\xff')]
    cols = [x for x in range(640) if data[x::stride].strip(b'\xff')]
    return cols[0], rows[0], cols[-1], rows[-1]


# -- the fit -----------------------------------------------------------------
@pytest.mark.parametrize('how', ['escape', 'click'])
@pytest.mark.parametrize('tool', TYPING)
@pytest.mark.parametrize('text', ['Hi', 'a few more words than one line can hold',
                                  'one\n\ntwo words\n'])
def test_finished_typing_closes_the_box_in_one_undo_step(window, tool, how, text):
    w = window
    item = place(w, tool)
    start, steps = item.geom(), w.doc.undo_stack.count()
    write(item, text)
    drawn, broken = item.geom(), lines(item)
    assert drawn[:3] == start[:3] and drawn[3] >= start[3]     # typing only grows
    finish(w, how)
    fitted = item.geom()
    assert hugs(item) and lines(item) == broken
    assert fitted[:2] == drawn[:2] and fitted[4:] == drawn[4:]  # corner and tip
    assert fitted[2] <= drawn[2] and fitted[3] <= drawn[3]
    assert fitted[2] < drawn[2] or text != 'Hi'
    assert w.doc.selected() == ([item] if how == 'escape' else [])
    assert w.doc.undo_stack.count() == steps + 1
    for _ in range(2):
        w.undo()
        assert item.geom() == start and item.props['text'] == ''
        w.redo()
        assert item.geom() == fitted and item.props['text'] == text
        assert lines(item) == broken


@pytest.mark.parametrize('kind', [TextBoxItem, CalloutItem])
@pytest.mark.parametrize('align,words', [('left', 'j'), ('right', 'f')])
def test_large_italic_has_all_its_ink(qapp, kind, align, words):
    page = QImage(640, 360, QImage.Format_ARGB32_Premultiplied)
    page.fill(Qt.white)
    doc, item = Document(page), kind()
    item.apply_props(dict(font_px=128, italic=True, align=align,
                          fill_color='#00FFFFFF', border_width=0))
    item.set_geom((100, 50, 440, 250))
    doc.add_items([item])
    item.start_edit()
    write(item, words)
    item.end_edit(fit=True)
    ed = item.editor
    assert item.geom()[2] < 440
    # The extra painting room mustn't steal clicks outside the box.
    assert not ed.contains(QPointF(-item.props['padding'] - 1, 50))
    # Paint the same document without the graphics item's clip as a reference.
    context = QAbstractTextDocumentLayout.PaintContext()
    context.palette.setColor(QPalette.Text, ed.defaultTextColor())
    reference = page.copy()
    with QPainter(reference) as p:
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        p.translate(ed.scenePos())
        ed.document().documentLayout().draw(p, context)
    assert reference != page
    assert doc.render_image() == reference


@pytest.mark.parametrize('kind', [TextBoxItem, CalloutItem])
@pytest.mark.parametrize('fail_at', [1, 2])
def test_fit_failure_keeps_words_and_pre_fit_geometry(qapp, monkeypatch, kind, fail_at):
    page = QImage(640, 360, QImage.Format_RGB32)
    page.fill(Qt.white)
    doc, item = Document(page), kind()
    item.apply_props({'text': 'Old'})
    item.set_geom((50, 50, 380, 60))
    doc.add_items([item])
    start, steps = item.geom(), doc.undo_stack.count()
    item.start_edit()
    write(item, '\nnew\nwords')
    drawn, measure, seen = item.geom(), item._lines, []
    assert drawn[3] > start[3]

    def fail_layout():
        seen.append(item.geom())
        if len(seen) == fail_at:
            raise RuntimeError('layout unavailable')
        return measure()

    monkeypatch.setattr(item, '_lines', fail_layout)
    doc.end_text_edit(fit=True)
    assert len(seen) == fail_at and seen[0] == drawn
    if fail_at == 2:
        assert seen[1][2] < drawn[2]  # failed after the first resize
    assert not doc.is_editing() and doc.undo_stack.count() == steps + 1
    words = 'Old\nnew\nwords'
    reopened = item_from_dict(item.to_dict())
    assert reopened.geom() == drawn and reopened.props['text'] == words
    doc.undo_stack.undo()
    assert item.geom() == start and item.props['text'] == 'Old'
    doc.undo_stack.redo()
    assert item.geom() == drawn and item.props['text'] == words


@pytest.mark.parametrize('style', [{}, {'bold': True}, {'italic': True}])
@pytest.mark.parametrize('align', ['left', 'center', 'right'])
def test_aligned_words_stay_put_and_whole_in_the_export(window, align, style):
    w, words = window, 'fjord of\nj'
    item = place(w, Tool.TEXT, (100, 60), (440, 200))
    w.doc.set_props([item], {'align': align, 'fill_color': '#00FFFFFF',
                             'border_width': 0, **style})
    write(item, words)
    drawn = item_from_dict({**item.to_dict(), 'text': words})
    w.escape()
    assert hugs(item) and item.geom()[2] < 340
    before, after = alone(drawn), alone(item)
    if align == 'center':       # whole pixels: the middle may move by a half
        assert abs(item.scene_rect().center().x() - 270) <= .5
        assert all(abs(a - b) <= 1 for a, b in zip(ink(before), ink(after)))
    else:
        assert item.scene_rect().left() == 100 if align == 'left' \
            else item.scene_rect().right() == 440
        assert after == before


@pytest.mark.parametrize('align', ['left', 'center', 'right'])
def test_a_placed_pointer_keeps_its_target(window, align):
    w = window
    item = place(w, Tool.CALLOUT, (200, 40), (460, 130))
    w.escape()
    w.doc.set_props([item], {'align': align})
    item.drag_handle(8, QPointF(520, 300))
    start = item.geom()
    item.start_edit()
    write(item, 'Look')
    click(w, AWAY)
    fitted = item.geom()
    assert hugs(item) and fitted[4:] == (520, 300)
    left, right = fitted[0], fitted[0] + fitted[2]
    assert {'left': left == 200, 'right': right == 460,
            'center': abs((left + right) / 2 - 330) <= .5}[align]
    w.undo()
    assert item.geom() == start
    w.redo()
    assert item.geom() == fitted


def test_a_box_too_narrow_for_its_word_never_widens(window):
    w = window
    item = place(w, Tool.TEXT, (100, 40), (120, 60))
    write(item, 'wide')
    drawn, broken = item.geom(), lines(item)
    assert len(broken) > 1
    w.escape()
    assert item.geom() == drawn and lines(item) == broken


@pytest.mark.parametrize('tool', TYPING)
def test_a_closed_box_saves_reopens_and_pastes_as_it_is(window, tmp_path, tool):
    w = window
    item = place(w, tool, (200, 40), (440, 160))
    w.doc.set_props([item], {'align': 'right', 'italic': True})
    write(item, 'a few more words than one line can hold')
    w.escape()
    path = tmp_path / 'closed.annotshot'
    w.doc.write(path)
    back = Document.load(path)
    copy, = back.annotation_items()
    assert copy.to_dict() == item.to_dict()
    assert hugs(copy) and lines(copy) == lines(item)
    assert back.render_image() == w.doc.render_image()
    assert w.copy_objects() and w.paste_objects()
    pasted, = w.doc.selected()
    assert pasted is not item and pasted.props == item.props
    assert pasted.geom()[2:4] == item.geom()[2:4] and lines(pasted) == lines(item)


# -- what leaves the drawn size alone ---------------------------------------
def test_boxes_without_new_words_keep_their_size(window):
    w = window
    item = item_from_dict({'type': 'text', 'rect': [60, 40, 240, 120], 'text': 'Hi'})
    size = item.geom()
    assert size == (60, 40, 240, 120)               # loading never closes a box
    w.doc.add_items([item])
    steps = w.doc.undo_stack.count()
    for how in ('escape', 'click'):
        item.start_edit()
        finish(w, how)
        assert item.geom() == size and w.doc.undo_stack.count() == steps
    w.doc.set_props([item], {'text': 'Program'})
    assert item.geom() == size
    item.start_edit()
    item.editor.setPlainText('')
    w.escape()
    assert item.props['text'] == '' and item.geom() == size
    for words in ('', '   '):                       # drawn, then left blank
        blank = place(w, Tool.TEXT, (60, 200), (300, 300))
        write(blank, words)
        w.escape()
        assert blank.geom() == (60, 200, 240, 100) and blank.props['text'] == words
        w.doc.remove_items([blank])


@pytest.mark.parametrize('how', ['program', 'field'])
def test_other_endings_commit_the_words_at_the_drawn_size(window, how):
    w = window
    item = place(w, Tool.TEXT)
    write(item, 'Hi')
    if how == 'program':
        w.doc.end_text_edit()
    else:                       # on to Properties: the box is still in hand
        w.s_size.setFocus(Qt.MouseFocusReason)
        settle()
    assert not w.doc.is_editing() and item.props['text'] == 'Hi'
    assert item.geom() == (60, 40, 240, 120)


@pytest.mark.parametrize('how', ['tool', 'copy', 'save'])
def test_a_tool_pick_copy_or_save_finishes_typing_too(window, monkeypatch, how):
    w = window
    item = place(w, Tool.TEXT)
    write(item, 'Hi')
    if how == 'tool':
        pick(w, Tool.ARROW)
    elif how == 'copy':
        w.copy_image()
    else:
        monkeypatch.setattr(w, '_save_dialog', lambda doc: True)
        assert w.save_as()
    assert not w.doc.is_editing() and hugs(item)
    if how == 'copy':
        copied = QApplication.clipboard().image()
        assert copied.convertToFormat(QImage.Format_RGB32) == \
            w.doc.render_image().convertToFormat(QImage.Format_RGB32)


@pytest.mark.parametrize('tool', TYPING)
def test_switching_apps_copies_the_fitted_note_on_the_first_paste(window, tool):
    w = window
    w.copy_image()                      # Annotshot still owns the picture
    item = place(w, tool)
    drawn = item.geom()
    write(item, 'May 182')
    w._copy_on_inactive(Qt.ApplicationInactive)
    assert not w.doc.is_editing()
    fitted = item.geom()
    assert hugs(item) and fitted[2] < drawn[2] and fitted[3] < drawn[3]
    assert fitted[4:] == drawn[4:] and item.props['text'] == 'May 182'
    copied = QApplication.clipboard().image()
    assert copied.convertToFormat(QImage.Format_RGB32) == \
        w.doc.render_image().convertToFormat(QImage.Format_RGB32)
    w.undo()
    assert item.geom() == drawn and item.props['text'] == ''
    w.redo()
    assert item.geom() == fitted and item.props['text'] == 'May 182'


@pytest.mark.parametrize('reason', ['off', 'other_copy'])
def test_switch_without_auto_copy_keeps_typing_and_clipboard_intact(window, reason):
    w = window
    w.copy_image()
    clipboard = QApplication.clipboard()
    original = clipboard.image()
    if reason == 'off':
        w.settings.setValue('capture/copy', False)
    else:
        clipboard.setText('Keep this')
    item = place(w, Tool.TEXT)
    drawn = item.geom()
    write(item, 'May 182')
    w._copy_on_inactive(Qt.ApplicationInactive)
    assert w.doc.editing_item is item and item.geom() == drawn
    if reason == 'off':
        assert clipboard.image() == original
    else:
        assert clipboard.text() == 'Keep this'
    w.escape()
    assert hugs(item)


def test_a_manual_size_lasts_until_the_words_change(window):
    w = window
    item = place(w, Tool.TEXT)
    start = item.geom()
    write(item, 'Hi')
    w.escape()
    fitted = item.geom()
    x, y = item.mapToScene(item.rect.bottomRight()).toTuple()
    drag(w, (x, y), (x + 150, y + 60))
    resized = item.geom()
    assert resized == (*fitted[:2], fitted[2] + 150, fitted[3] + 60)
    item.start_edit()
    click(w, AWAY)
    assert item.geom() == resized
    item.start_edit()
    write(item, ' there')
    assert item.geom() == resized
    w.escape()
    assert hugs(item) and fitted[2] < item.geom()[2] < resized[2]
    for expected in (resized, fitted, start):
        w.undo()
        assert item.geom() == expected


# -- the press that ends typing ----------------------------------------------
def test_a_press_beside_the_drawn_box_does_not_grab_the_closed_one(window):
    w = window
    item = place(w, Tool.TEXT)
    write(item, 'Hi')
    w.escape()
    fitted = item.geom()
    w.undo()
    item.start_edit()
    write(item, 'Hi')
    beside = (fitted[0] + fitted[2], 37)   # above the drawn edge, on the new corner
    assert item.isSelected() and not item.reached_at(QPointF(*beside))
    drag(w, beside, (beside[0] + 60, 10))
    assert item.geom() == fitted and w.doc.selected() == []
    item.setSelected(True)
    assert item.reached_at(QPointF(*beside))    # its handle did come under it


def test_a_press_on_a_mark_reaches_it_though_the_pointer_swings_over(window):
    w = window
    mark = RectItem()
    mark.apply_props({'fill_color': '#FFFF00'})
    mark.set_geom((196, 122, 30, 18))
    w.doc.add_items([mark])
    item = place(w, Tool.CALLOUT, (200, 40), (420, 110))
    write(item, 'Hi')
    point = QPointF(218, 130)
    assert not item.reached_at(point)
    click(w, point.toTuple())
    assert item.body_shape().contains(item.mapFromScene(point))
    assert w.doc.selected() == [mark] and hugs(item)
    click(w, point.toTuple())               # the callout is on top again
    assert w.doc.selected() == [item]


def test_a_press_on_the_drawn_pointer_keeps_the_callout_selected(window):
    w = window
    item = place(w, Tool.CALLOUT, (200, 40), (420, 110))
    write(item, 'Hi')
    tip, steps, point = item.geom()[4:], w.doc.undo_stack.count(), QPointF(242, 130)
    assert item.reached_at(point)
    drag(w, point.toTuple(), (320, 220))
    assert not item.reached_at(point)
    assert w.doc.selected() == [item] and hugs(item)
    assert item.geom()[:2] == (200, 40) and item.geom()[4:] == tip
    assert w.doc.undo_stack.count() == steps + 1


def test_the_pointer_can_be_dragged_straight_from_typing(window):
    w = window
    item = place(w, Tool.CALLOUT, (200, 40), (420, 110))
    write(item, 'Hi')
    drag(w, item.geom()[4:], (500, 300))
    assert hugs(item) and item.geom()[:2] == (200, 40)
    assert item.geom()[4:] == (500, 300)
    stack = w.doc.undo_stack
    assert [stack.text(i) for i in range(stack.count())] == \
        ['Add Callout', 'Edit text', 'Resize']


def test_a_right_click_closes_the_box_only_from_outside_it(window):
    w = window
    item = place(w, Tool.TEXT)
    write(item, 'Hi')
    click(w, (200, 150), Qt.RightButton)    # its own empty space: for its menu
    assert not w.doc.is_editing() and item.geom() == (60, 40, 240, 120)
    item.start_edit()
    write(item, '!')
    click(w, AWAY, Qt.RightButton)
    assert not w.doc.is_editing() and hugs(item)
