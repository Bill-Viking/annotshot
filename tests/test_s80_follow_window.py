"""The picture follows the window's size, and a selected line stays in reach
under the marks in front of it.

Offscreen only, with the real window, real resizes and real presses.
"""
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from annotshot import annotation_clipboard as aclip
from annotshot.items import (ArrowItem, EllipseItem, HighlightItem, PenItem,
                             RectItem, TextBoxItem)
from annotshot.mainwindow import MainWindow
from annotshot.scene import Document
from annotshot.tools import Tool
from annotshot.view import FOLLOW_MAX


def settle():
    for _ in range(8):
        QApplication.processEvents()


def picture(w, h, colour="#FFFFFF"):
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor(colour))
    return img


@pytest.fixture
def window(qapp, monkeypatch):
    from annotshot.app import make_app
    make_app()
    assert qapp.platformName() == 'offscreen'
    monkeypatch.setattr(MainWindow, '_screen_area', lambda self: QRect(0, 0, 2400, 1600))
    w = MainWindow()
    w._bind(Document(picture(1516, 895)))
    w.resize(1100, 720)
    w.show()
    settle()
    yield w
    w.doc.end_text_edit()
    w.doc.undo_stack.mark_exported()
    w._auto_copy_timer.stop()
    aclip.forget()
    w.hide()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def resize(w, width, height):
    w.resize(width, height)
    settle()


def shown(w):
    """The whole picture is in the view and no scroll bar is needed."""
    v = w.view
    corners = v.mapFromScene(v.doc.sceneRect()).boundingRect()
    return (v.viewport().rect().contains(corners)
            and not v.horizontalScrollBar().maximum()
            and not v.verticalScrollBar().maximum())


# -- the picture follows the window -------------------------------------------
def test_the_picture_shrinks_and_grows_with_the_window(window):
    w, v = window, window.view
    start = v.zoom
    assert v.following and shown(w) and start < 1
    resize(w, 800, 620)
    small = v.zoom
    assert small < start and shown(w)
    resize(w, 1700, 1100)
    assert v.zoom > start and shown(w)
    resize(w, 1100, 720)
    assert v.zoom == pytest.approx(start)


def test_a_larger_window_passes_100_percent_and_stops_at_200(window):
    w, v = window, window.view
    w._bind(Document(picture(500, 300)))
    settle()
    assert v.zoom == 1.0                       # sharp to begin with
    resize(w, 1110, 730)
    assert 1.0 < v.zoom < 1.1                  # and never a jump
    resize(w, 1500, 1000)
    assert 1.1 < v.zoom < FOLLOW_MAX and shown(w)
    w.setMaximumSize(16000, 16000)
    resize(w, 6000, 5000)
    assert v.zoom == FOLLOW_MAX


def test_a_small_picture_stays_at_100_while_it_fits(window):
    w, v = window, window.view
    w._bind(Document(picture(200, 120)))
    settle()
    resize(w, 800, 620)
    assert v.zoom == 1.0 and shown(w)


@pytest.mark.parametrize('choose', ['a_zoom100', 'a_zoom200', 'a_zoom_in', 'a_zoom_out'])
def test_a_chosen_zoom_holds_until_fit(window, choose):
    w, v = window, window.view
    getattr(w, choose).trigger()
    held = v.zoom
    resize(w, 1500, 1000)
    resize(w, 800, 620)
    assert v.zoom == held and not v.following
    w.a_fit.trigger()
    settle()
    assert v.following and shown(w)
    before = v.zoom
    resize(w, 1300, 900)
    assert v.zoom > before and shown(w)


def test_the_zoom_button_says_which(window):
    w = window
    assert w.zoom_label.text() == f'Fit · {round(w.view.zoom * 100)} %'
    w.a_zoom100.trigger()
    assert w.zoom_label.text() == '100 %' and 'Fit' in w.zoom_label.toolTip()
    w.a_fit.trigger()
    assert w.zoom_label.text().startswith('Fit · ')


def test_another_picture_follows_again(window):
    w, v = window, window.view
    w.a_zoom200.trigger()
    w._bind(Document(picture(1800, 1000)))
    settle()
    assert v.following and shown(w)
    resize(w, 900, 640)
    assert shown(w)


def test_the_recent_pane_makes_and_takes_room(window):
    w, v = window, window.view
    pane = w.recent
    pane.setVisible(False)
    settle()
    wide = v.zoom
    assert shown(w)
    pane.setVisible(True)
    settle()
    assert v.zoom < wide and shown(w)


def test_crop_and_its_undo_stay_fitted(window):
    w, v = window, window.view
    w._bind(Document(picture(1800, 1000)))
    settle()
    whole = v.zoom
    assert w.doc.crop(QRect(100, 100, 900, 500))
    settle()
    assert v.zoom > whole and shown(w)
    w.undo()
    settle()
    assert v.zoom == pytest.approx(whole) and shown(w)


def test_crop_leaves_a_chosen_zoom_alone(window):
    w, v = window, window.view
    w._bind(Document(picture(1800, 1000)))
    settle()
    w.a_zoom200.trigger()
    assert w.doc.crop(QRect(100, 100, 900, 500))
    settle()
    assert v.zoom == 2 and not v.following


def test_a_resize_under_a_drag_waits_for_the_button(window):
    w, v = window, window.view
    box = add(w, RectItem, (300, 200, 400, 300))
    w.doc.select_only([box])
    settle()
    port, at = v.viewport(), v.mapFromScene(QPointF(500, 350))
    zoom = v.zoom
    QTest.mousePress(port, Qt.LeftButton, pos=at)
    QTest.mouseMove(port, at + QPoint(20, 10))
    resize(w, 900, 640)
    assert v.zoom == zoom
    QTest.mouseRelease(port, Qt.LeftButton, pos=at + QPoint(20, 10))
    settle()
    assert v.zoom < zoom and shown(w)


def test_a_new_screenshot_opens_at_100_percent_not_a_little_over(window):
    """ASSUMES: one window change can reach the view as several resizes. The
    later ones must not read as the person making the window larger."""
    w, v = window, window.view
    for size in ((1200, 700), (300, 200)):
        w._bind(Document(picture(*size)))
        w.fit_to_picture()
        settle()
        assert v.following and v.zoom <= 1.0 and shown(w)


# -- a selected line under another mark ---------------------------------------
def add(w, kind, geom, **props):
    item = kind()
    item.apply_props(props)
    if kind is PenItem:
        item.set_points([QPointF(*p) for p in geom])
    else:
        item.set_geom(geom)
    w.doc.add_items([item])
    return item


def arrow_under_text(w):
    """A filled text box drawn over an arrow."""
    w.view.set_zoom(w.view.devicePixelRatioF())
    w.view.centerOn(400, 300)
    arrow = add(w, ArrowItem, (200, 300, 600, 300), stroke_width=6)
    text = add(w, TextBoxItem, (300, 220, 200, 160), fill_color='#FFFF9300')
    settle()
    return arrow, text


def vp(w, x, y):
    return w.view.mapFromScene(QPointF(x, y))


def click(w, x, y, modifier=Qt.NoModifier):
    QTest.mouseClick(w.view.viewport(), Qt.LeftButton, modifier, vp(w, x, y))
    settle()


def drag(w, start, end):
    a, b, port = vp(w, *start), vp(w, *end), w.view.viewport()
    QTest.mousePress(port, Qt.LeftButton, pos=a)
    QTest.mouseMove(port, (a + b) / 2)
    QTest.mouseMove(port, b)
    QTest.mouseRelease(port, Qt.LeftButton, pos=b)
    settle()


def test_a_selected_arrow_moves_from_under_a_text_box(window):
    w = window
    arrow, text = arrow_under_text(w)
    count = w.doc.undo_stack.count()
    click(w, 230, 300)                         # the part that shows
    assert w.doc.selected() == [arrow]
    drag(w, (400, 300), (400, 340))            # the part that is covered
    assert arrow.geom() == (200, 340, 600, 340)
    assert text.geom() == (300, 220, 200, 160)
    assert w.doc.selected() == [arrow]
    assert w.doc.undo_stack.count() == count + 1
    w.undo()
    assert arrow.geom() == (200, 300, 600, 300)


def test_a_covered_arrow_end_can_be_dragged(window):
    w = window
    arrow, text = arrow_under_text(w)
    arrow.set_geom((200, 300, 400, 300))       # the tip is under the box
    w.doc.select_only([arrow])
    settle()
    drag(w, (400, 300), (420, 350))
    assert arrow.geom() == (200, 300, 420, 350)
    assert text.geom() == (300, 220, 200, 160)


def test_a_covered_pen_stroke_moves_by_its_line_only(window):
    w = window
    w.view.set_zoom(w.view.devicePixelRatioF())
    w.view.centerOn(400, 300)
    pen = add(w, PenItem, [(200, 200), (400, 300), (600, 400)])
    text = add(w, TextBoxItem, (300, 200, 220, 200), fill_color='#FFFF9300')
    w.doc.select_only([pen])
    settle()
    before = pen.geom()
    drag(w, (400, 300), (400, 330))
    assert pen.geom()[1] == before[1] + 30 and text.geom()[1] == 200
    w.doc.select_only([pen])
    drag(w, (480, 230), (490, 230))            # in the stroke's box, off its line
    assert text.geom()[0] == 310 and w.doc.selected() == [text]


def test_a_click_still_picks_the_mark_in_front(window):
    w = window
    arrow, text = arrow_under_text(w)
    w.doc.select_only([arrow])
    count = w.doc.undo_stack.count()
    click(w, 400, 300)
    assert w.doc.selected() == [text]
    assert arrow.geom() == (200, 300, 600, 300)
    assert w.doc.undo_stack.count() == count
    drag(w, (400, 300), (400, 320))            # and now the box is the one to move
    assert text.geom() == (300, 240, 200, 160)
    assert arrow.geom() == (200, 300, 600, 300)


def test_an_unselected_arrow_under_a_text_box_stays_put(window):
    w = window
    arrow, text = arrow_under_text(w)
    w.doc.clearSelection()
    drag(w, (400, 300), (400, 320))
    assert arrow.geom() == (200, 300, 600, 300)
    assert text.geom() == (300, 240, 200, 160)


def test_a_label_still_moves_over_the_selected_box_below(window):
    """The front mark keeps its press over an area. Else dragging a label
    across the box just drawn would move the box."""
    w = window
    w.view.set_zoom(w.view.devicePixelRatioF())
    w.view.centerOn(400, 300)
    box = add(w, RectItem, (200, 150, 400, 300))
    text = add(w, TextBoxItem, (300, 220, 200, 100), fill_color='#FFFF9300')
    w.doc.select_only([box])
    settle()
    drag(w, (400, 270), (420, 280))
    assert box.geom() == (200, 150, 400, 300)
    assert text.geom() == (320, 230, 200, 100)


def test_escape_puts_a_covered_arrow_back(window):
    w = window
    arrow, text = arrow_under_text(w)
    w.doc.select_only([arrow])
    settle()
    port = w.view.viewport()
    QTest.mousePress(port, Qt.LeftButton, pos=vp(w, 400, 300))
    QTest.mouseMove(port, vp(w, 400, 340))
    QTest.keyClick(w.view, Qt.Key_Escape)
    QTest.mouseRelease(port, Qt.LeftButton, pos=vp(w, 400, 340))
    settle()
    assert arrow.geom() == (200, 300, 600, 300)
    assert text.geom() == (300, 220, 200, 160)
    drag(w, (320, 240), (330, 240))            # the box takes presses again
    assert text.geom() == (310, 220, 200, 160)


def test_the_next_drag_after_escape_starts_where_the_mark_is(window):
    """0.4.7 sent the second mark to the picture's top left corner."""
    w = window
    w.view.set_zoom(w.view.devicePixelRatioF())
    w.view.centerOn(400, 300)
    first = add(w, RectItem, (200, 250, 80, 60))
    second = add(w, RectItem, (400, 250, 80, 60))
    w.doc.clearSelection()
    settle()
    port = w.view.viewport()
    QTest.mousePress(port, Qt.LeftButton, pos=vp(w, 240, 280))
    QTest.mouseMove(port, vp(w, 260, 300))
    QTest.keyClick(w.view, Qt.Key_Escape)
    assert w.doc.selected() == [first]
    QTest.mouseRelease(port, Qt.LeftButton, pos=vp(w, 260, 300))
    settle()
    drag(w, (440, 280), (450, 280))
    assert first.geom() == (200, 250, 80, 60)
    assert second.geom() == (410, 250, 80, 60)


def pixel(w, x, y):
    return w.view.viewport().grab().toImage().pixelColor(
        vp(w, x, y) * w.view.devicePixelRatioF())


def test_a_selected_arrow_shows_through_on_screen_only(window):
    w = window
    arrow, text = arrow_under_text(w)
    w.doc.clearSelection()
    settle()
    fill = QColor('#FF9300')
    plain = w.doc.render_image()
    assert pixel(w, 400, 300) == fill
    w.doc.select_only([arrow])
    settle()
    assert pixel(w, 400, 300) != fill
    assert w.doc.render_image() == plain       # copies and saves are untouched
    assert plain.pixelColor(400, 300) == fill
    w.doc.select_only([text])
    settle()
    assert pixel(w, 400, 300) == fill


@pytest.mark.parametrize('kind, props', [
    (HighlightItem, {}), (EllipseItem, {'fill_color': '#00FFFFFF'})])
def test_marks_that_read_through_add_no_second_arrow(window, kind, props):
    w = window
    w.view.set_zoom(w.view.devicePixelRatioF())
    w.view.centerOn(400, 300)
    arrow = add(w, ArrowItem, (200, 300, 600, 300), stroke_width=6, opacity=0.5)
    add(w, kind, (300, 220, 200, 160), **props)
    w.doc.clearSelection()
    settle()
    before = pixel(w, 400, 300)
    w.doc.select_only([arrow])
    settle()
    assert pixel(w, 400, 300) == before


def test_another_screens_pixels_refit_the_picture(window, monkeypatch):
    w, v = window, window.view
    before = v.zoom
    monkeypatch.setattr(v, '_dpr', lambda: 2.0)
    QApplication.sendEvent(v, QEvent(QEvent.DevicePixelRatioChange))
    settle()
    assert v.zoom > before and shown(w)
    w.a_zoom200.trigger()
    QApplication.sendEvent(v, QEvent(QEvent.DevicePixelRatioChange))
    settle()
    assert v.zoom == 2 and not v.following
