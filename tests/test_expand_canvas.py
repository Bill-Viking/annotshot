"""Editable margins, reversible geometry and the actual preview on offscreen Qt."""
from unittest.mock import patch

import pytest
from PySide6.QtCore import QMargins, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from annotshot.expand_canvas import ExpandCanvasDialog
from annotshot.items import ArrowItem, CalloutItem, HighlightItem, RectItem, TextBoxItem
from annotshot.scene import Document
from annotshot.tools import Tool
from test_items import add, add_pen, pts
from test_s75_drawing import make_window, window


@pytest.mark.parametrize("sides", [(0, 60, 0, 60), (0, 0, 170, 0),
                                    (105, 0, 0, 0), (77, 39, 21, 125)])
def test_margins_preserve_pixels_editable_geometry_and_history(qapp, white, sides, tmp_path):
    white.setPixelColor(0, 0, QColor("blue"))
    white.setPixelColor(639, 359, QColor("yellow"))
    doc = Document(white)
    arrow = add(doc, ArrowItem, (19, 20, 96, 53))
    note = add(doc, CalloutItem, (198, 20, 200, 80, 145, 116), text="June")
    label = add(doc, TextBoxItem, (42, 240, 140, 80), text="Target")
    highlight = add(doc, HighlightItem, (300, 220, 100, 20))
    pen = add_pen(doc)
    points = pts(pen)
    before = doc.to_dict()
    steps = doc.undo_stack.index()
    left, top, right, bottom = sides
    colour = QColor("#20252b")
    assert doc.expand_canvas(QMargins(*sides), colour)
    assert doc.undo_stack.index() == steps + 1
    assert doc.base.size().toTuple() == (640 + left + right, 360 + top + bottom)
    assert doc.base.copy(left, top, 640, 360) == white
    assert doc.base.pixelColor(0 if left or top else 640, 0) == colour
    assert arrow.geom() == (19 + left, 20 + top, 96 + left, 53 + top)
    assert note.geom() == (198 + left, 20 + top, 200, 80, 145 + left, 116 + top)
    assert label.geom()[:2] == (42 + left, 240 + top)
    assert highlight.geom() == (300 + left, 220 + top, 100, 20)
    assert pts(pen) == [(x + left, y + top) for x, y in points]
    result = doc.render_image()
    doc.undo_stack.undo()
    assert doc.to_dict() == before and doc.base == white
    doc.undo_stack.redo()
    assert doc.render_image() == result
    path = tmp_path / "marked.annotshot"
    doc.save(path)
    reopened = Document.load(path)
    assert reopened.to_dict() == doc.to_dict()
    assert reopened.render_image() == result


def test_rejects_oversize_or_negative_before_allocation(qapp, white):
    doc = Document(white)
    assert not doc.expand_canvas(QMargins())
    for margins in (QMargins(-1, 0, 0, 0), QMargins(0, 0, 2**30, 0),
                    QMargins(0, 0, 8000, 8000)):
        with pytest.raises(ValueError):
            doc.expand_canvas(margins)
    assert doc.base == white and doc.undo_stack.index() == 0


def test_picture_already_too_large_explains_why_even_after_reset(qapp, white, monkeypatch):
    monkeypatch.setattr("annotshot.scene.MAX_CANVAS_PIXELS", white.width() * white.height())
    doc = Document(white)
    dialog = ExpandCanvasDialog(doc)
    for amount in (10, 0):
        dialog.preset(("Top",), amount)
        assert "already at" in dialog.size_note.text()
        assert not dialog.apply.isEnabled()
    dialog.close()


def test_allocation_failure_preserves_document_and_undo(qapp, white):
    doc = Document(white)
    add(doc, RectItem, (25, 25, 50, 50))
    before, index = doc.to_dict(), doc.undo_stack.index()
    with patch("annotshot.scene.QImage", return_value=QImage()):
        with pytest.raises(MemoryError):
            doc.expand_canvas(QMargins(25, 0, 0, 0))
    assert doc.base == white and doc.to_dict() == before and doc.undo_stack.index() == index


@pytest.mark.parametrize("scale", [0.25, 1, 2])
def test_notice_ignores_handles_but_keeps_strokes_and_callout_tips(qapp, white, scale):
    doc = Document(white)
    doc.set_view_scale(scale)
    item = add(doc, RectItem, (5, 5, 95, 55), stroke_width=3)

    def notice():
        dialog = ExpandCanvasDialog(doc)
        shown = any("Marks outside" in label.text() for label in dialog.findChildren(QLabel))
        dialog.close()
        return shown

    assert not notice()
    item.set_geom((1, 5, 95, 55))
    assert notice()
    item.set_geom((5, 5, 95, 55))
    add(doc, CalloutItem, (150, 60, 120, 90, -25, 115), text="Note")
    assert notice()


def test_old_marks_are_previewed_but_cropped_pixels_never_return(qapp, white):
    white.fill(QColor("navy"))
    doc = Document(white)
    item = add(doc, RectItem, (18, 80, 70, 80), fill_color="#ff0000")
    doc.crop(QRect(120, 0, 520, 360))
    dialog = ExpandCanvasDialog(doc)
    assert any("Marks outside" in label.text() for label in dialog.findChildren(QLabel))
    dialog.preset(("Left",), 120)
    dialog.show()
    qapp.processEvents()
    widget = dialog.preview
    scale, origin = widget.mapping()
    pixel = origin + item.sceneBoundingRect().center() * scale
    image = widget.grab().toImage()
    assert image.pixelColor((pixel * image.devicePixelRatio()).toPoint()) == QColor("red")
    assert doc.base.width() == 520 and not doc.rendering
    assert doc.expand_canvas(dialog.margins())
    assert doc.base.pixelColor(5, 12) == QColor("white")
    assert doc.render_image().pixelColor(46, 100) == QColor("red")
    dialog.close()


@pytest.mark.parametrize("side,delta", [("Top", QPoint(0, -22)), ("Bottom", QPoint(0, 22)),
                                         ("Left", QPoint(-22, 0)), ("Right", QPoint(22, 0))])
def test_drag_grows_one_edge_in_preview_only(qapp, white, side, delta):
    doc = Document(white)
    dialog = ExpandCanvasDialog(doc)
    dialog.show()
    qapp.processEvents()
    assert dialog.margins() == QMargins(0, 80, 0, 80)
    next(b for b in dialog.findChildren(QPushButton) if b.text() == "Reset").click()
    assert not dialog.apply.isEnabled()
    widget = dialog.preview
    start = widget.grips()[side].center().toPoint()
    QTest.mousePress(widget, Qt.LeftButton, pos=start)
    QTest.mouseMove(widget, start + delta)
    assert dialog.fields[side].value() > 0
    assert (widget.grips()[side].center().toPoint() - start - delta).manhattanLength() <= 1
    QTest.mouseRelease(widget, Qt.LeftButton, pos=start + delta)
    assert dialog.apply.isEnabled()
    assert all(field.value() == 0 for k, field in dialog.fields.items() if k != side)
    dialog.fields["Top"].setValue(16384)
    assert not dialog.apply.isEnabled()
    QTest.keyClick(dialog, Qt.Key_Escape)
    assert doc.base == white and doc.undo_stack.count() == 0


@pytest.mark.parametrize("replace", [False, True])
def test_cancel_or_new_capture_dismisses_preview_without_changes(window, white, replace):
    seen, timed_out = [], []
    replacement = Document(white)

    def interrupt():
        dialog = QApplication.activeModalWidget()
        seen.append(isinstance(dialog, ExpandCanvasDialog))
        dialog.preset(("Top",), 210)
        if replace:
            window._bind(replacement)
        else:
            QTest.keyClick(dialog, Qt.Key_Escape)

    def timeout():
        timed_out.append(True)
        QApplication.activeModalWidget().reject()

    watchdog = QTimer()
    watchdog.timeout.connect(timeout)
    watchdog.start(2500)
    QTimer.singleShot(0, interrupt)
    window.a_expand.trigger()
    watchdog.stop()
    assert seen == [True] and not timed_out
    assert (window.doc is replacement) == replace
    assert window.doc.base == white and window.doc.undo_stack.count() == 0


def test_expand_from_crop_updates_whole_clipboard_and_allows_typing(window, qapp, tmp_path):
    w = window
    assert not w.b_expand.isHidden() and w.a_expand in w.menu_actions(False)
    w.copy_image()
    w.tool_actions[Tool.CROP].trigger()

    def approve():
        dialog = QApplication.activeModalWidget()
        dialog.preset(("Top", "Bottom"), 120)
        dialog.fill.setCurrentIndex(1)
        dialog.apply.click()

    QTimer.singleShot(0, approve)
    w.b_expand.click()
    assert w.view.tool == Tool.SELECT
    assert w.size_label.text() == "640 × 600 px"
    assert w.doc.base.pixelColor(5, 8) == QColor("#20252b")
    w._flush_auto_copy()
    assert qapp.clipboard().image().size() == w.doc.base.size()
    w.undo()
    assert w.doc.base.height() == 360
    w.redo()
    assert w.doc.base.height() == 600
    w.tool_actions[Tool.TEXT].trigger()
    view = w.view
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.mapFromScene(65, 32))
    QTest.keyClicks(view.viewport(), "June totals")
    w.doc.end_text_edit()
    item, = w.doc.annotation_items()
    assert isinstance(item, TextBoxItem) and item.props["text"] == "June totals"
    assert item.sceneBoundingRect().bottom() < 120
    path = tmp_path / "note.annotshot"
    w.doc.save(path)
    assert Document.load(path).render_image() == w.doc.render_image()


def test_selected_overflow_lights_expand_and_suggests_just_the_needed_edges(window):
    w = window
    glow = w.b_expand.graphicsEffect()
    assert not glow.isEnabled()
    w.tool_actions[Tool.ARROW].trigger()
    v = w.view
    a, b = v.mapFromScene(80, -25), v.mapFromScene(180, 80)
    QTest.mousePress(v.viewport(), Qt.LeftButton, pos=a)
    QTest.mouseMove(v.viewport(), pos=b)
    QTest.mouseRelease(v.viewport(), Qt.LeftButton, pos=b)
    QApplication.processEvents()
    arrow, = w.doc.annotation_items()
    assert arrow.isSelected() and w.b_expand.isVisible()
    assert w.b_expand.property("clipped") and "copied" in w.b_expand.toolTip()
    assert glow.isEnabled()
    assert w.b_expand.isEnabled()
    before = w.doc.base.size()
    seen = []

    def approve():
        dialog = QApplication.activeModalWidget()
        seen.append(dialog.margins())
        dialog.apply.click()

    QTimer.singleShot(0, approve)
    w.b_expand.click()
    margins, = seen
    assert margins.top() >= 25 and margins == QMargins(0, margins.top(), 0, 0)
    assert w.doc.base.height() == before.height()+margins.top()
    assert w.doc.sceneRect().contains(arrow.canvas_bounds())
    assert not w.b_expand.property("clipped")
    assert not glow.isEnabled() and w.b_expand.isHidden()
    w.undo()
    assert w.doc.base.size() == before and w.b_expand.property("clipped")
    assert glow.isEnabled() and w.b_expand.isVisible()
    w.redo()
    assert not w.b_expand.property("clipped")
    assert not glow.isEnabled()


def test_expand_glow_follows_the_theme_without_changing_the_picture(window):
    from annotshot import theme
    from test_s54_stage2_topbar import contrast

    add(window.doc, ArrowItem, (80, -25, 180, 80))
    picture = window.doc.render_image()
    for look in theme.NAMES:
        window.set_theme(look)
        QApplication.processEvents()
        glow = window.b_expand.graphicsEffect()
        assert glow.isEnabled() and glow.offset().isNull()
        assert glow.blurRadius() > 0 and 0 < glow.color().alpha() < 255
        assert glow.color().name() == theme.color("accent", look).name()
        colors = theme.tokens(look)
        for fill in ("accent", "accent-hover", "accent-pressed"):
            assert contrast(colors["expand-text"], colors[fill]) >= 4.5
        assert window.doc.render_image() == picture


def test_margins_cover_multiple_sides_without_reviving_remote_crop_marks(qapp, white):
    from annotshot.expand_canvas import suggested_margins
    doc = Document(white)
    add(doc, RectItem, (-400, 20, 15, 30))
    assert suggested_margins(doc).isNull()
    a = add(doc, RectItem, (-32, 20, 80, 33))
    b = add(doc, CalloutItem, (450, 220, 100, 60, 657, 370), text="Target")
    for zoom in (.25, 1, 2):
        doc.set_view_scale(zoom)
        m = suggested_margins(doc)
        assert 32 <= m.left() < 50 and m.top() == 0 and m.right() >= 17 and m.bottom() >= 10
    assert doc.expand_canvas(m)
    assert all(doc.sceneRect().contains(i.canvas_bounds()) for i in [a, b])
    assert suggested_margins(doc).isNull()


def test_hit_padding_inside_picture_does_not_prompt_expansion(window):
    from annotshot.expand_canvas import suggested_margins
    doc = window.doc
    add(doc, RectItem, (0, 20, 90, 60), stroke_width=10)
    add(doc, ArrowItem, (100, 5, 100, 180), stroke_width=8, head_size="large")
    assert suggested_margins(doc).isNull()
    assert not window.b_expand.property("clipped")
    add(doc, ArrowItem, (250, -25, 250, 180), stroke_width=8, head_size="large")
    assert suggested_margins(doc) == QMargins(0, 25, 0, 0)
    window.a_expand.setEnabled(False)
    window.a_expand.setEnabled(True)
    assert "copied" in window.b_expand.toolTip()
    window.undo()
    assert "copied" not in window.b_expand.toolTip()
