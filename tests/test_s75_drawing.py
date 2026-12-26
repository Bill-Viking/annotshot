"""Return to Select after a successful placement. Keep the new mark editable.

Offscreen only, real mouse/key gestures through QTest on the real window.
"""
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from annotshot.mainwindow import MainWindow
from annotshot.scene import Document
from annotshot.tools import Tool


def settle():
    for _ in range(8):
        QApplication.processEvents()


@pytest.fixture
def make_window(qapp, monkeypatch):
    from annotshot.app import make_app
    make_app()
    assert qapp.platformName() == 'offscreen'
    monkeypatch.setattr(MainWindow, '_screen_area', lambda self: QRect(0, 0, 1280, 900))
    made = []

    def make(base):
        w = MainWindow()
        w._bind(Document(base))
        w.resize(1100, 720)
        w.show()  # the offscreen platform was asserted above
        settle()
        w.view.set_zoom(w.view.devicePixelRatioF())   # 1 scene px = 1 view px
        made.append(w)
        return w

    yield make
    for w in made:
        w.doc.end_text_edit()
        w.doc.undo_stack.mark_exported()
        w.hide()
        w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.fixture
def window(make_window, white):
    return make_window(white)


def pick(w, tool):
    button = w.tools_bar.widgetForAction(w.tool_actions[tool])
    assert button.isVisible() and button.isEnabled()
    QTest.mouseClick(button, Qt.LeftButton)
    settle()


def checked(w):
    return [t for t, a in w.tool_actions.items() if a.isChecked()]


def vp(w, point):
    return w.view.mapFromScene(QPointF(*point))


def click(w, point):
    QTest.mouseClick(w.view.viewport(), Qt.LeftButton, pos=vp(w, point))
    settle()


def drag(w, start, end, cancel=None):
    """A whole drag; cancel='right' cancels with a right-click before release,
    cancel='escape' with the Escape key."""
    v = w.view
    a, b = vp(w, start), vp(w, end)
    QTest.mousePress(v.viewport(), Qt.LeftButton, pos=a)
    QTest.mouseMove(v.viewport(), (a + b) / 2)
    QTest.mouseMove(v.viewport(), b)
    if cancel == 'right':
        QTest.mousePress(v.viewport(), Qt.RightButton, pos=b)
        QTest.mouseRelease(v.viewport(), Qt.RightButton, pos=b)
    elif cancel == 'escape':
        v.setFocus()
        QTest.keyClick(v, Qt.Key_Escape)
    QTest.mouseRelease(v.viewport(), Qt.LeftButton, pos=b)
    settle()


def hover(w, point):
    v = w.view
    p = vp(w, point)
    QApplication.sendEvent(v.viewport(), QMouseEvent(
        QEvent.MouseMove, QPointF(p), v.viewport().mapToGlobal(p),
        Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    return v.viewport().cursor().shape()


def type_text(w, text):
    QTest.keyClicks(w.view.viewport(), text)
    settle()


def texts(w):
    return [i.props['text'] for i in w.doc.annotation_items()]


def shot(w):
    return w.view.viewport().grab().toImage()


def solid(color):
    img = QImage(640, 360, QImage.Format_RGB32)
    img.fill(QColor(color))
    return img


# -- cursor ------------------------------------------------------------------
def test_text_tool_shows_ibeam_over_blank_canvas_others_keep_cross(window):
    w = window
    assert hover(w, (200, 150)) == Qt.ArrowCursor
    pick(w, Tool.TEXT)
    assert w.view.viewport().cursor().shape() == Qt.IBeamCursor
    assert hover(w, (200, 150)) == Qt.IBeamCursor
    assert hover(w, (500, 300)) == Qt.IBeamCursor
    for tool in (Tool.CALLOUT, Tool.RECT, Tool.ELLIPSE, Tool.ARROW,
                 Tool.HIGHLIGHT, Tool.PEN, Tool.CROP):
        pick(w, tool)
        assert hover(w, (200, 150)) == Qt.CrossCursor, tool
    pick(w, Tool.SELECT)
    assert hover(w, (200, 150)) == Qt.ArrowCursor


def test_ibeam_for_active_editor_and_select_cursor_outside(window):
    w = window
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    assert w.doc.is_editing() and checked(w) == [Tool.SELECT]
    assert w.doc.editing_item.editor.cursor().shape() == Qt.IBeamCursor
    assert hover(w, (500, 300)) == Qt.ArrowCursor
    w.doc.end_text_edit()
    pick(w, Tool.RECT)
    drag(w, (400, 200), (520, 300))
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    assert w.doc.is_editing()
    assert hover(w, (450, 250)) == Qt.SizeAllCursor


# -- click types at once -------------------------------------------------------
def test_click_places_default_geometry_and_types_immediately(window):
    w = window
    pick(w, Tool.TEXT)
    count = w.doc.undo_stack.count()
    click(w, (50, 60))
    item = w.doc.annotation_items()[0]
    assert w.doc.is_editing() and w.doc.editing_item is item
    assert item.geom()[:3] == (50, 60, 300)             # the click size
    assert w.doc.selected() == [item]
    assert w.doc.undo_stack.count() == count + 1
    type_text(w, 'hello')
    assert item.editor.toPlainText() == 'hello'
    w.escape()
    assert item.props['text'] == 'hello' and not w.doc.is_editing()
    assert w.doc.undo_stack.count() == count + 2
    assert [w.doc.undo_stack.text(i) for i in range(count, count + 2)] == \
        ['Add Text', 'Edit text']
    assert checked(w) == [Tool.SELECT] and w.view.tool is Tool.SELECT


def test_drag_sets_the_box_and_typing_follows(window):
    w = window
    pick(w, Tool.TEXT)
    drag(w, (100, 100), (300, 180))
    item = w.doc.annotation_items()[0]
    assert item.geom()[:3] == (100, 100, 200) and item.geom()[3] >= 80
    assert w.doc.is_editing() and checked(w) == [Tool.SELECT]
    type_text(w, 'a b c d e f g h i j k l m n o p')
    assert item.geom()[:3] == (100, 100, 200)           # width is the drag's
    assert w.doc.undo_stack.count() == 1


def test_chosen_style_is_kept_for_each_new_text(window, monkeypatch):
    w = window
    pick(w, Tool.TEXT)
    w.view.tool_defaults['text'].update(font_px=20, text_color='#3355AA',
                                        fill_color='#00FFFFFF', bold=True)
    click(w, (40, 40))
    type_text(w, 'one')
    pick(w, Tool.TEXT)
    click(w, (300, 200))
    second = w.doc.editing_item
    assert second is not w.doc.annotation_items()[0]
    for item in w.doc.annotation_items():
        assert item.props['font_px'] == 20 and item.props['bold'] is True
        assert item.props['text_color'] == '#3355AA'


# -- live outline ----------------------------------------------------------
def _edge_pixels(img, w, scene_y, xs):
    scale = img.devicePixelRatio()
    y = round(vp(w, (0, scene_y)).y() * scale)
    return [img.pixelColor(round(vp(w, (x, 0)).x() * scale), y) for x in xs]


@pytest.mark.parametrize('bg', ['#FFFFFF', '#000000', '#808080'])
def test_live_outline_is_visible_on_any_background_and_gone_after(make_window, bg):
    w = make_window(solid(bg))
    base = QColor(bg)
    pick(w, Tool.TEXT)
    before = shot(w)
    a, b = vp(w, (100, 100)), vp(w, (300, 200))
    v = w.view
    QTest.mousePress(v.viewport(), Qt.LeftButton, pos=a)
    QTest.mouseMove(v.viewport(), (a + b) / 2)
    middle = shot(w)
    QTest.mouseMove(v.viewport(), b)
    settle()
    during = shot(w)
    xs = range(120, 180)           # clear of the new box's own handles
    # The two tones sit on the box's top edge rows (the outline is a 4px
    # white line centred on y=100 with a 2px dark dashed line over it).
    ring = _edge_pixels(during, w, 99, xs) + _edge_pixels(during, w, 100, xs)
    changed = [c for c in ring if abs(c.lightness() - base.lightness()) >= 60]
    assert len(changed) >= 40, (bg, [c.lightness() for c in ring[:12]])
    extension = range(230, 280)
    assert all(c == base for c in _edge_pixels(middle, w, 100, extension))
    assert any(c != base for c in _edge_pixels(during, w, 100, extension))
    assert during != before
    if bg == '#FFFFFF':
        assert any(c.lightness() < 80 for c in ring)     # the dark dashes
    else:
        assert any(c.lightness() >= 240 for c in ring)   # the white line
    # Not in anything the app writes: render / save / copy.
    rendered = w.doc.render_image()
    assert not w.doc.annotation_items()
    assert rendered.pixelColor(150, 145) == base
    for x in xs:
        for y in (97, 98, 99):
            assert QColor(rendered.pixel(x, y)).lightness() == base.lightness()
    # Release: the outline is gone, the box and the caret remain.
    QTest.mouseRelease(v.viewport(), Qt.LeftButton, pos=b)
    settle()
    after = shot(w)
    for c in _edge_pixels(after, w, 98, xs):
        assert c.lightness() == base.lightness()


@pytest.mark.parametrize('how', ['right', 'escape'])
def test_cancelled_drag_removes_outline_and_makes_nothing(window, how):
    w = window
    pick(w, Tool.TEXT)
    count = w.doc.undo_stack.count()
    before = shot(w)
    drag(w, (100, 100), (300, 200), cancel=how)
    assert w.doc.annotation_items() == [] and w.doc.undo_stack.count() == count
    assert not w.doc.is_editing() and w.view._press is None
    assert shot(w) == before                          # not a pixel left over
    assert checked(w) == [Tool.TEXT]
    click(w, (60, 60))                                # still armed and working
    assert w.doc.is_editing()


def test_click_alone_draws_no_outline(window):
    w = window
    pick(w, Tool.TEXT)
    v = w.view
    a = vp(w, (100, 100))
    QTest.mousePress(v.viewport(), Qt.LeftButton, pos=a)
    QTest.mouseMove(v.viewport(), a + QPoint(2, 1))
    assert v._text_outline_rect() is None
    QTest.mouseRelease(v.viewport(), Qt.LeftButton, pos=a)


def test_no_outline_for_other_tools(window):
    w = window
    for tool in (Tool.RECT, Tool.CALLOUT):
        pick(w, tool)
        a, b = vp(w, (100, 100)), vp(w, (300, 200))
        QTest.mousePress(w.view.viewport(), Qt.LeftButton, pos=a)
        QTest.mouseMove(w.view.viewport(), b)
        assert w.view._text_outline_rect() is None
        QTest.mouseRelease(w.view.viewport(), Qt.LeftButton, pos=b)
        w.doc.end_text_edit()
        settle()


# -- consecutive placements -------------------------------------------------
@pytest.mark.parametrize('tool', [Tool.RECT, Tool.ELLIPSE, Tool.ARROW, Tool.HIGHLIGHT,
                                  Tool.PEN, Tool.CALLOUT, Tool.TEXT, Tool.MAGNIFY])
def test_each_mark_returns_to_select_and_next_drag_cannot_draw(window, tool):
    w = window
    pick(w, tool)
    drag(w, (40, 40), (90, 75))
    item, = w.doc.annotation_items()
    assert w.view.tool is Tool.SELECT and checked(w) == [Tool.SELECT]
    assert w.doc.selected() == [item] and w.doc.show_handles and w.view.isInteractive()
    if tool in (Tool.TEXT, Tool.CALLOUT):
        assert w.doc.editing_item is item
        type_text(w, 'x')
        w.escape()
        assert w.doc.selected() == [item]
    saved = item.to_dict()
    count = w.doc.undo_stack.count()
    drag(w, (530, 290), (580, 330))
    assert w.doc.annotation_items() == [item] and item.to_dict() == saved
    assert w.doc.undo_stack.count() == count


def test_next_drag_adjusts_the_arrow_tip_then_moves_the_same_arrow(window):
    w = window
    pick(w, Tool.ARROW)
    drag(w, (50, 50), (200, 50))
    arrow, = w.doc.annotation_items()
    assert w.doc.selected() == [arrow]
    drag(w, (200, 50), (250, 50))
    assert arrow.geom() == (50, 50, 250, 50)
    drag(w, (100, 50), (130, 90))
    assert arrow.geom() == (80, 90, 280, 90)
    assert w.doc.annotation_items() == [arrow]
    w.undo()
    assert arrow.geom() == (50, 50, 250, 50)
    w.undo()
    assert arrow.geom() == (50, 50, 200, 50)
    w.undo()
    assert not w.doc.annotation_items()


def test_arrows_chain_from_the_previous_tip_and_each_undoes_alone(window):
    w = window
    pick(w, Tool.ARROW)
    drag(w, (50, 50), (200, 50))
    first = w.doc.annotation_items()[0]
    assert w.doc.selected() == [first]
    # Start exactly on the first arrow's tip handle, and on its tail handle.
    pick(w, Tool.ARROW)
    drag(w, (200, 50), (200, 180))
    pick(w, Tool.ARROW)
    drag(w, (50, 50), (50, 200))
    arrows = w.doc.annotation_items()
    assert len(arrows) == 3
    assert first.geom() == (50, 50, 200, 50)           # never resized
    assert arrows[1].geom() == (200, 50, 200, 180)
    assert arrows[2].geom() == (50, 50, 50, 200)
    assert w.view.tool is Tool.SELECT and checked(w) == [Tool.SELECT]
    w.doc.undo_stack.undo()
    assert len(w.doc.annotation_items()) == 2
    w.doc.undo_stack.undo()
    w.doc.undo_stack.undo()
    assert w.doc.annotation_items() == []


def test_stacked_highlights_start_on_the_previous_corner(window):
    w = window
    pick(w, Tool.HIGHLIGHT)
    drag(w, (50, 50), (250, 70))
    pick(w, Tool.HIGHLIGHT)
    drag(w, (50, 70), (250, 90))          # begins on the first band's handle
    pick(w, Tool.HIGHLIGHT)
    drag(w, (50, 90), (250, 110))
    assert [i.geom() for i in w.doc.annotation_items()] == [
        (50, 50, 200, 20), (50, 70, 200, 20), (50, 90, 200, 20)]


def test_pen_strokes_repeat_and_click_makes_nothing(window):
    w = window
    pick(w, Tool.PEN)
    click(w, (100, 100))                   # too short: nothing, still armed
    assert w.doc.annotation_items() == [] and checked(w) == [Tool.PEN]
    drag(w, (40, 40), (200, 90))
    pick(w, Tool.PEN)
    drag(w, (40, 120), (200, 170))
    assert len(w.doc.annotation_items()) == 2 and checked(w) == [Tool.SELECT]
    assert w.doc.selected() == [w.doc.annotation_items()[-1]]


def test_crop_stays_one_shot(window):
    w = window
    pick(w, Tool.CROP)
    drag(w, (100, 50), (400, 250))
    assert w.doc.base.size().width() == 300
    assert w.view.tool is Tool.SELECT and checked(w) == [Tool.SELECT]
    pick(w, Tool.CROP)
    click(w, (50, 50))                      # a bare click also ends it
    assert w.view.tool is Tool.SELECT and checked(w) == [Tool.SELECT]


def test_completion_signal_observes_select(window):
    w = window
    seen = []
    w.view.toolDone.connect(lambda: seen.append(w.view.tool))
    pick(w, Tool.RECT)
    drag(w, (40, 40), (160, 110))
    assert seen == [Tool.SELECT]
    pick(w, Tool.CROP)
    drag(w, (100, 50), (400, 250))
    assert seen == [Tool.SELECT, Tool.SELECT]


def test_remember_off_new_choice_lasts_one_placement(window):
    w = window
    w.view.set_remember_props(False)
    pick(w, Tool.RECT)
    w.view._once_border['rect'] = {'stroke_width': 9}
    drag(w, (40, 40), (160, 110))
    assert w.doc.annotation_items()[0].props['stroke_width'] == 9
    assert w.view._once_border == {}
    pick(w, Tool.RECT)
    drag(w, (200, 40), (300, 110))
    assert w.doc.annotation_items()[1].props['stroke_width'] == 3


# -- select / escape still work with existing marks -------------------------
def test_escape_and_select_let_users_work_with_existing_marks(window):
    w = window
    pick(w, Tool.RECT)
    drag(w, (40, 40), (160, 110))
    rect = w.doc.annotation_items()[0]
    w.escape()                                         # the window's Escape
    assert w.view.tool is Tool.SELECT and checked(w) == [Tool.SELECT]
    assert w.doc.selected() == []
    drag(w, (100, 70), (140, 90))                      # moves it (a body drag)
    assert rect.geom()[:2] == (80, 60)
    w.doc.undo_stack.undo()
    assert rect.geom()[:2] == (40, 40)
    # And through the toolbar: handles resize in Select, one undo step.
    pick(w, Tool.SELECT)
    w.doc.select_only([rect])
    count = w.doc.undo_stack.index()
    drag(w, (160, 110), (200, 140))
    assert rect.geom()[2:4] == (160, 100)
    assert w.doc.undo_stack.index() == count + 1
    w.undo()
    assert rect.geom() == (40, 40, 120, 70)


def test_press_on_a_handle_while_armed_draws_not_resizes(window):
    w = window
    pick(w, Tool.RECT)
    drag(w, (40, 40), (160, 110))
    rect = w.doc.annotation_items()[0]
    assert w.doc.selected() == [rect]
    pick(w, Tool.RECT)
    assert hover(w, (160, 110)) == Qt.CrossCursor
    drag(w, (160, 110), (240, 170))
    assert rect.geom() == (40, 40, 120, 70)
    assert len(w.doc.annotation_items()) == 2


def test_properties_change_the_just_placed_mark_and_are_remembered(window, monkeypatch):
    from PySide6.QtWidgets import QColorDialog
    w = window
    pick(w, Tool.RECT)
    drag(w, (40, 40), (160, 110))
    rect = w.doc.annotation_items()[0]
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *a, **k: QColor('#0000FF'))
    QTest.mouseClick(w.c_border, Qt.LeftButton)
    settle()
    assert rect.props['stroke_color'] == '#0000FF'
    assert w.view.tool is Tool.SELECT
    pick(w, Tool.RECT)
    drag(w, (240, 150), (370, 250))                    # remembered for the next
    assert w.doc.annotation_items()[1].props['stroke_color'] == '#0000FF'


# -- press elsewhere while typing --------------------------------------------
def test_press_elsewhere_finishes_text_without_creating_another_box(window):
    w = window
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    first = w.doc.editing_item
    type_text(w, 'first')
    click(w, (350, 200))
    assert w.doc.annotation_items() == [first] and first.props['text'] == 'first'
    assert not w.doc.is_editing() and checked(w) == [Tool.SELECT]
    pick(w, Tool.TEXT)
    click(w, (60, 60))
    assert w.doc.editing_item is first and checked(w) == [Tool.SELECT]
    assert w.doc.selected() == [first]


def test_press_elsewhere_with_a_drag_selects_an_existing_mark(window):
    w = window
    pick(w, Tool.RECT)
    drag(w, (390, 170), (460, 210))
    rect, = w.doc.annotation_items()
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    type_text(w, 'one')
    drag(w, (350, 150), (500, 220))
    assert not w.doc.is_editing() and w.doc.selected() == [rect]
    assert len(w.doc.annotation_items()) == 2
    assert w.doc.annotation_items()[1].props['text'] == 'one'


def test_press_inside_the_typing_box_places_the_caret_only(window):
    w = window
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    type_text(w, 'abcdef')
    item = w.doc.editing_item
    click(w, (60, 60))
    assert w.doc.editing_item is item and len(w.doc.annotation_items()) == 1


def test_text_edit_undo_redo_after_repeated_text(window):
    w = window
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    type_text(w, 'one')
    pick(w, Tool.TEXT)
    click(w, (350, 200))
    type_text(w, 'two')
    w.escape()
    stack = w.doc.undo_stack
    assert [stack.text(i) for i in range(stack.count())] == \
        ['Add Text', 'Edit text', 'Add Text', 'Edit text']
    stack.undo()
    assert texts(w) == ['one', '']
    stack.undo()
    assert texts(w) == ['one']
    stack.undo()
    stack.undo()
    assert texts(w) == []
    stack.redo()
    stack.redo()
    assert texts(w) == ['one']
    stack.redo()
    assert texts(w) == ['one', '']
    stack.redo()
    assert texts(w) == ['one', 'two']


@pytest.mark.parametrize('tool', [Tool.TEXT, Tool.CALLOUT])
def test_typing_has_a_caret_and_no_resize_targets_until_finished(window, tool):
    w = window
    pick(w, tool)
    click(w, (40, 40))
    item = w.doc.editing_item
    corner = item.rect.bottomRight()
    inside = item.mapToScene(corner - QPointF(1, 1)).toTuple()
    outside = item.mapToScene(corner + QPointF(2, 2)).toTuple()
    assert not item.handle_rects() and item.handle_at(corner) is None
    assert hover(w, inside) == Qt.IBeamCursor
    assert hover(w, outside) == Qt.ArrowCursor
    click(w, inside)
    assert w.doc.editing_item is item
    type_text(w, 'Note')
    w.escape()
    assert w.doc.selected() == [item] and item.props['text'] == 'Note'
    corner = item.rect.bottomRight()
    assert item.handle_at(corner) == 4
    point = item.mapToScene(corner).toTuple()
    assert hover(w, point) == Qt.SizeFDiagCursor
    width = item.rect.width()
    drag(w, point, (point[0] + 30, point[1] + 20))
    assert item.rect.width() == width + 30
    w.undo()
    assert item.rect.width() == width


@pytest.mark.parametrize('button', [Qt.MiddleButton, Qt.RightButton])
def test_other_buttons_while_typing_only_finish_the_text(window, button):
    w = window
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    type_text(w, 'x')
    QTest.mouseClick(w.view.viewport(), button, pos=vp(w, (400, 250)))
    settle()
    assert not w.doc.is_editing() and len(w.doc.annotation_items()) == 1


# -- no accidental blank marks ---------------------------------------------
def test_blank_text_is_taken_back_with_its_undo_step(window):
    w = window
    pick(w, Tool.TEXT)
    stack = w.doc.undo_stack
    count, clean = stack.count(), stack.isClean()
    click(w, (40, 40))
    assert len(w.doc.annotation_items()) == 1
    w.escape()
    assert w.doc.annotation_items() == [] and not w.doc.is_editing()
    assert stack.count() == count and not stack.canRedo()
    assert stack.isClean() == clean
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    assert stack.count() == count + 1
    click(w, (400, 200))
    assert w.doc.annotation_items() == [] and stack.count() == count
    assert checked(w) == [Tool.SELECT]


def test_blank_text_dropped_when_the_tool_is_changed_or_saved(window):
    w = window
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    pick(w, Tool.RECT)
    assert w.doc.annotation_items() == []
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    w.doc.render_image()                      # a save/copy ends typing first
    assert w.doc.annotation_items() == [] and w.doc.undo_stack.count() == 0


def test_text_with_content_or_a_style_change_or_callout_is_kept(window, monkeypatch):
    from PySide6.QtWidgets import QColorDialog
    w = window
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    type_text(w, 'x')
    w.escape()
    assert texts(w) == ['x']
    # A style change made while the new text is still empty keeps it.
    pick(w, Tool.TEXT)
    click(w, (300, 200))
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *a, **k: QColor('#0000FF'))
    QTest.mouseClick(w.c_border, Qt.LeftButton)
    settle()
    w.doc.end_text_edit()
    assert len(w.doc.annotation_items()) == 2
    # A callout bubble is a mark even with no words in it.
    pick(w, Tool.CALLOUT)
    click(w, (60, 280))
    w.escape()
    assert len(w.doc.annotation_items()) == 3


def test_double_click_edit_of_existing_blank_text_keeps_it(window):
    w = window
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    type_text(w, 'x')
    w.escape()
    item = w.doc.annotation_items()[0]
    pick(w, Tool.SELECT)
    item.start_edit()
    for _ in range(3):
        QTest.keyClick(w.view.viewport(), Qt.Key_Backspace)
    w.doc.end_text_edit()
    assert w.doc.annotation_items() == [item] and item.props['text'] == ''


# -- typing, shortcuts, cancel ---------------------------------------------------
def test_tool_letters_type_while_text_is_armed_and_typing(window):
    w = window
    pick(w, Tool.TEXT)
    click(w, (40, 40))
    type_text(w, 'vtbreahpmc')                         # every tool's letter
    assert w.doc.editing_item.editor.toPlainText() == 'vtbreahpmc'
    assert w.view.tool is Tool.SELECT and checked(w) == [Tool.SELECT]


def test_shortcut_letter_picks_tool_when_not_typing(window):
    w = window
    w.view.setFocus()
    settle()
    QTest.keyClick(w.view, Qt.Key_T)
    settle()
    assert w.view.tool is Tool.TEXT and checked(w) == [Tool.TEXT]
    click(w, (40, 40))
    type_text(w, 'r')
    assert w.view.tool is Tool.SELECT
    w.escape()
    assert w.doc.selected()
    w.escape()
    assert not w.doc.selected()
    assert w.view.tool is Tool.SELECT and checked(w) == [Tool.SELECT]


def test_escape_during_a_drag_is_not_the_windows_escape(window):
    w = window
    pick(w, Tool.RECT)
    drag(w, (40, 40), (160, 110), cancel='escape')
    assert w.doc.annotation_items() == [] and w.view.tool is Tool.RECT
    drag(w, (40, 40), (160, 110), cancel='right')
    assert w.doc.annotation_items() == [] and w.view.tool is Tool.RECT
    drag(w, (40, 40), (160, 110))
    assert len(w.doc.annotation_items()) == 1


def test_callout_repeat_requires_explicit_pick(window):
    w = window
    pick(w, Tool.CALLOUT)
    click(w, (60, 60))
    type_text(w, 'a')
    pick(w, Tool.CALLOUT)
    click(w, (350, 200))
    type_text(w, 'b')
    w.escape()
    assert texts(w) == ['a', 'b'] and checked(w) == [Tool.SELECT]
    pick(w, Tool.SELECT)
    assert checked(w) == [Tool.SELECT]
