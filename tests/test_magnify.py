"""Real editor gestures and the assistant use the same live detail renderer."""
import pytest
from PySide6.QtCore import QLineF, QMargins, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtTest import QTest

from annotshot.items import MagnifyItem, RectItem
from annotshot.scene import Document, png_bytes
from annotshot.tools import Tool
from test_agent_document import add as change, edit, image, inspect, project, source
from test_items import add
from test_s75_drawing import make_window, settle, window


def drag(view, start, end, modifiers=Qt.NoModifier):
    dest = view.mapFromScene(QPointF(*end))
    QTest.mousePress(view.viewport(), Qt.LeftButton, modifiers, pos=view.mapFromScene(QPointF(*start)))
    QTest.mouseMove(view.viewport(), pos=dest)
    QTest.mouseRelease(view.viewport(), Qt.LeftButton, pos=dest)
    settle()


def test_click_places_and_drag_repositions_without_changing_focus(window, qapp):
    v = window.view
    window.tool_actions[Tool.MAGNIFY].trigger()
    QTest.mouseClick(v.viewport(), Qt.LeftButton, pos=v.mapFromScene(102, 142))
    lens, = window.doc.annotation_items()
    assert isinstance(lens, MagnifyItem) and v.tool == Tool.SELECT
    assert window.doc.sceneRect().contains(lens.scene_rect())
    before = lens.geom()
    assert before[4:] == pytest.approx((102, 142), abs=1)
    assert window.doc.selected() == [lens]
    start = lens.scene_rect().center().toTuple()
    drag(v, start, (456, 221))
    assert lens.scene_rect().center().toTuple() == pytest.approx((456, 221), abs=1)
    assert lens.geom()[4:] == before[4:]
    window.undo()
    assert lens.geom() == before
    window.redo()
    window.doc.select_only([lens])
    drag(v, before[4:], (133, 120))
    assert lens.geom()[4:] == pytest.approx((133, 120), abs=1)
    size = lens.rect.width()
    drag(v, lens.mapToScene(lens.handle_points()[2]).toTuple(), (511, 221))
    assert lens.rect.width() == lens.rect.height() < size
    window.copy_image()
    assert qapp.clipboard().image().convertToFormat(window.doc.render_image().format()) == window.doc.render_image()


def test_shift_drag_places_lens_cancel_leaves_no_ghost(window):
    v = window.view
    window.tool_actions[Tool.MAGNIFY].trigger()
    QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.ShiftModifier, pos=v.mapFromScene(120, 80))
    QTest.mouseMove(v.viewport(), pos=v.mapFromScene(380, 200))
    assert window.doc.annotation_items()[0].scene_rect().center().x() == pytest.approx(380, abs=1)
    QTest.keyClick(v.viewport(), Qt.Key_Escape)
    assert window.doc.annotation_items() == [] and window.doc.undo_stack.count() == 0
    drag(v, (120, 80), (380, 201), Qt.ShiftModifier)
    lens, = window.doc.annotation_items()
    assert lens.scene_rect().center().toTuple() == pytest.approx((380, 201), abs=1)
    assert lens.geom()[4:] == pytest.approx((120, 80), abs=1)


def test_live_detail_respects_covers_crop_resize_and_project_round_trip(qapp, white, tmp_path):
    with QPainter(white) as p:
        p.fillRect(68, 78, 24, 24, QColor("red"))
    doc = Document(white)
    lens = add(doc, MagnifyItem, (260, 30, 180, 180, 80, 90))
    assert doc.render_image().pixelColor(380, 120) == QColor("red")  # 10 pixels become 30
    add(doc, RectItem, (60, 70, 40, 40), fill_color="#102030", stroke_width=0)
    assert doc.render_image().pixelColor(350, 120) == QColor("#102030")
    add(doc, MagnifyItem, (415, 152, 120, 120, 80, 90))
    doc.select_only([lens])
    assert doc.render_image().pixelColor(475, 212) == QColor("#102030")
    assert not doc.rendering
    doc.expand_canvas(QMargins(40, 80, 0, 0))
    assert lens.geom() == (300, 110, 180, 180, 120, 170)
    page = doc.render_image()
    assert page.pixelColor(390, 200) == QColor("#102030")
    path = tmp_path / "detail.annotshot"
    doc.save(path)
    assert Document.load(path).render_image() == page
    doc.crop(QRect(210, 0, 470, 440))
    assert doc.render_image().pixelColor(180, 200) == QColor("white")
    doc.undo_stack.undo()
    assert doc.render_image() == page


@pytest.mark.parametrize("layer", [{}, {"z": 4}], ids=["old", "equal"])
def test_lens_and_save_keep_tied_covers_on_top(layer, qapp, white, tmp_path):
    # Older projects may omit z or use the same value for more than one mark.
    path = project(tmp_path / "covered.annotshot", white, [
        dict(type="rect", rect=[60, 60, 40, 40], fill_color="#ff0000", **layer),
        dict(type="rect", rect=[50, 50, 60, 60], fill_color="#102030", **layer)])
    cover = QColor("#102030")
    doc = Document.load(path)
    assert doc.render_image().pixelColor(80, 80) == cover
    add(doc, MagnifyItem, (260, 30, 180, 180, 80, 80))
    assert doc.render_image().pixelColor(350, 120) == cover
    saved = tmp_path / "saved.annotshot"
    doc.save(saved)
    again = Document.load(saved).render_image()
    assert again.pixelColor(80, 80) == again.pixelColor(350, 120) == cover


@pytest.mark.parametrize("layer", [{}, {"z": 4}], ids=["old", "equal"])
@pytest.mark.parametrize("operation", ["duplicate", "bring_to_front", "send_to_back", "paste"])
def test_tied_selection_keeps_cover_on_top(operation, layer, qapp, white, tmp_path, monkeypatch):
    from annotshot.annotation_clipboard import prepare
    from annotshot.items import DUPLICATE_OFFSET

    path = project(tmp_path / "tied.annotshot", white, [
        dict(type="rect", rect=[60, 60, 40, 40], fill_color="#ff0000", **layer),
        dict(type="rect", rect=[50, 50, 60, 60], fill_color="#102030", **layer)])
    doc = Document.load(path)
    original = doc.annotation_items()
    doc.select_only(original)
    # Qt deliberately leaves selectedItems() unordered. Force the adverse case.
    monkeypatch.setattr(doc, "selectedItems", lambda: original[::-1])
    if operation == "paste":
        snapshot = prepare(doc.selected(), doc.ident)
        doc.paste_items(snapshot.entries(), step=1)
    else:
        getattr(doc, operation)(doc.selected())
    xy = 80 + (int(DUPLICATE_OFFSET) if operation in ("paste", "duplicate") else 0)
    cover = QColor("#102030")
    assert doc.render_image().pixelColor(xy, xy) == cover
    doc.undo_stack.undo()
    assert doc.render_image().pixelColor(80, 80) == cover
    doc.undo_stack.redo()
    assert doc.render_image().pixelColor(xy, xy) == cover


@pytest.mark.parametrize("layer", [{}, {"z": 4}], ids=["old", "equal"])
def test_agent_expand_preserves_tied_cover_and_ids(layer, qapp, white, tmp_path):
    path = project(tmp_path / "covered.annotshot", white, [
        dict(type="rect", rect=[60, 60, 40, 40], fill_color="#ff0000", **layer),
        dict(type="rect", rect=[50, 50, 60, 60], fill_color="#102030", **layer)])
    cover = QColor("#102030")
    expand = {"op": "expand", "margins": [0, 100, 0, 0]}
    before, original, _ = inspect(path)
    assert image(original).pixelColor(80, 80) == cover
    after, preview, _ = edit(path, [expand])
    assert image(preview).pixelColor(80, 180) == cover
    assert [it["box"][0] for it in before["items"]] == [it["box"][0] for it in after["items"]]
    _, removed, _ = edit(path, [expand, {"op": "remove", "id": 0}])
    assert image(removed).pixelColor(80, 180) == cover


def test_agent_margin_and_magnification_are_one_edit(white, source, tmp_path):
    white.fill(QColor("#153446"))
    source.write_bytes(png_bytes(white))
    original = source.read_bytes()
    meta, preview, data = edit(source, [
        {"op": "expand", "margins": [0, 200, 0, 0]},
        change("magnify", **{"from": [300, 280]}, box=[160, 8, 180, 180]),
        change("text", box=[380, 50, 222, 60], text="Check May")])
    assert (meta["width"], meta["height"]) == (640, 560)
    first = meta["items"][0]
    assert first["from"] == [300, 280] and first["zoom"] == 3
    assert image(preview).pixelColor(250, 98) == QColor("#153446")
    assert image(preview).pixelColor(11, 90) == QColor("white")
    assert source.read_bytes() == original
    path = tmp_path / "result.annotshot"
    path.write_bytes(data)
    assert inspect(path)[0]["items"] == meta["items"]
    assert png_bytes(Document.load(path).render_image()) == preview
    again, _, _ = edit(path, [{"op": "expand", "margins": [60, 14, 0, 0], "fill": "dark"}])
    assert again["items"][0]["from"] == [360, 294]
    assert again["items"][1]["box"][:2] == [440, 64]


def test_agent_automatic_placement_and_replace(source, tmp_path):
    meta, _, data = edit(source, [change("magnify", **{"from": [25, 28]})])
    lens, = meta["items"]
    x, y, w, h = lens["box"]
    assert (x > 25 or y > 28) and x + w <= 640 and y + h <= 360
    path = tmp_path / "detail.annotshot"
    path.write_bytes(data)
    new, _, _ = edit(path, [{"op": "replace", "id": 0, "mark": {
        "type": "magnify", "from": [91, 54], "box": [350, 25, 216, 216]}}])
    assert new["items"][0]["from"] == [91, 54]


@pytest.mark.parametrize("bad", [
    {"op": "expand", "margins": [-1, 0, 0, 0]},
    {"op": "expand", "margins": [0, True, 0, 0]},
    {"op": "expand", "margins": [0, 0, 0, 0]},
    {"op": "expand", "margins": [0, 1, 0, 1], "fill": "custom"},
    {"op": "expand", "margins": [0, 40000, 1, 0]},
    change("magnify", **{"from": [0, 0]}, box=[320, 20, 120, 100]),
    change("magnify", **{"from": [0, 0]}, box=[320, 20, 20, 20]),
    change("magnify", **{"from": [325, 20]}, box=[300, 0, 120, 120]),
    change("magnify", **{"from": [640, 15]}),
    change("magnify", **{"from": [200, 15]}, zoom=1000)])
def test_invalid_changes_fail_together(source, bad):
    with pytest.raises(ValueError):
        edit(source, [bad, change("rect", box=[10, 10, 60, 60])])


def test_no_unattended_reveal_or_unbounded_lenses(source, white, tmp_path):
    hidden = project(tmp_path / "hidden.annotshot", white,
                     [dict(type="rect", rect=[-40, 5, 90, 40])])
    with pytest.raises(ValueError, match="outside"):
        edit(hidden, [{"op": "expand", "margins": [100, 0, 0, 0]}])
    with pytest.raises(ValueError, match="16"):
        edit(source, [change("magnify", **{"from": [16, 30]})] * 17)


@pytest.mark.parametrize("a,b", [((90, 80), (210, 200)), ((210, 200), (90, 80)),
                                 ((90, 140), (210, 140)), ((210, 80), (90, 200))])
def test_plain_drag_traces_the_source_and_preview_matches_commit(window, a, b, tmp_path):
    v = window.view
    window.tool_actions[Tool.MAGNIFY].trigger()
    QTest.mousePress(v.viewport(), Qt.LeftButton, pos=v.mapFromScene(*a))
    QTest.mouseMove(v.viewport(), pos=v.mapFromScene(*b))
    preview, = window.doc.annotation_items()
    layout = preview.geom()
    assert layout[2:] == pytest.approx((360, 360, 150, 140), abs=1)
    assert preview.mapRectToScene(preview.source_rect()) == QRectF(90, 80, 120, 120)
    assert QLineF(preview.focus, preview.rect.center()).length() > 240
    QTest.mouseRelease(v.viewport(), Qt.LeftButton, pos=v.mapFromScene(*b))
    settle()
    lens, = window.doc.annotation_items()
    assert lens.geom() == layout and v.tool == Tool.SELECT
    window.undo()
    assert not window.doc.annotation_items()
    window.redo()
    path = tmp_path / "traced.annotshot"
    window.doc.save(path)
    reopened = Document.load(path)
    assert reopened.annotation_items()[0].geom() == layout


@pytest.mark.parametrize("size", [20, 48, 88])
def test_drag_sizes_source_and_draws_connected_detail(window, size):
    v = window.view
    doc = window.doc
    doc.base.setPixelColor(320, 180, QColor("red"))
    window.tool_actions[Tool.MAGNIFY].trigger()
    r = size // 2
    drag(v, (320-r, 180-r), (320+r, 180+r))
    lens, = doc.annotation_items()
    source = lens.mapRectToScene(lens.source_rect())
    assert source == QRectF(320-r, 180-r, size, size)
    assert lens.rect.width() == size * 3
    assert doc.sceneRect().contains(lens.canvas_bounds())
    line = QLineF(source.center(), lens.scene_rect().center())
    assert line.length() > size * 2
    picture = doc.render_image()
    middle = line.pointAt((r + (line.length() - size * 2) / 2) / line.length())
    assert picture.pixelColor(middle.toPoint()) == QColor(lens.props["stroke_color"])
    assert picture.pixelColor(line.p2().toPoint()).red() == 255
    assert picture.pixelColor(line.p2().toPoint()).green() < 200


@pytest.mark.parametrize("y", [28, 128])
def test_connected_lens_fits_a_short_strip_without_needing_expansion(y):
    bounds = QRectF(0, 0, 500, 156)
    start, end = QPointF(56, y - 24), QPointF(104, y + 24)
    left, top, w, h, x, sy = MagnifyItem.traced(start, end, bounds)
    assert (x, sy, w, h) == (80, y, 144, 144)
    box = QRectF(left, top, w, h)
    assert bounds.contains(box.adjusted(-6, -6, 6, 6))
    assert QLineF(QPointF(x, sy), box.center()).length() > 96


def test_large_traced_source_can_be_revealed_by_expanding(window):
    from annotshot.expand_canvas import suggested_margins
    window.tool_actions[Tool.MAGNIFY].trigger()
    drag(window.view, (210, 70), (430, 290))
    lens, = window.doc.annotation_items()
    assert lens.rect.width() == 660 and lens.source_rect().width() == 220
    assert QLineF(lens.focus, lens.rect.center()).length() > 440
    assert not suggested_margins(window.doc).isNull()
    assert window.b_expand.property("clipped")


def test_traced_diameter_limits_and_escape(window):
    v = window.view
    bounds = window.doc.sceneRect()
    assert MagnifyItem.traced(QPointF(), QPointF(6, 6), bounds)[2:4] == (36, 36)
    assert MagnifyItem.traced(QPointF(), QPointF(2000, 80), bounds)[2:4] == (1200, 1200)
    window.tool_actions[Tool.MAGNIFY].trigger()
    QTest.mousePress(v.viewport(), Qt.LeftButton, pos=v.mapFromScene(100, 80))
    QTest.mouseMove(v.viewport(), pos=v.mapFromScene(230, 210))
    QTest.keyClick(v.viewport(), Qt.Key_Escape)
    assert not window.doc.annotation_items() and window.doc.undo_stack.count() == 0


def test_slight_motion_still_places_a_click_lens(window, monkeypatch):
    from PySide6.QtWidgets import QApplication
    monkeypatch.setattr(QApplication, "startDragDistance", staticmethod(lambda: 10))
    window.tool_actions[Tool.MAGNIFY].trigger()
    drag(window.view, (120, 120), (125, 121))
    lens, = window.doc.annotation_items()
    assert lens.geom() == pytest.approx(
        MagnifyItem.placement(QPointF(120, 120), window.doc.sceneRect()), abs=1)


def choose_zoom(window, zoom):
    choice = window.cb_magnification
    assert choice.isVisible() and choice.isEnabled()
    choice.setCurrentIndex(choice.findData(zoom))
    settle()
    assert choice.currentText() == f"{zoom}×"


def test_magnification_control_edits_one_lens_without_moving_it(window, tmp_path, qapp):
    v = window.view
    choice = window.cb_magnification
    assert not choice.isVisible()
    window.tool_actions[Tool.MAGNIFY].trigger()
    assert choice.currentText() == "3×"
    assert [choice.itemData(i) for i in range(choice.count())] == list(range(1, 11))
    drag(v, (100, 90), (160, 150))
    first, = window.doc.annotation_items()
    assert v.tool is Tool.SELECT and window.doc.selected() == [first]
    original = first.geom()
    scale = v.zoom
    choose_zoom(window, 10)
    assert first.geom() == original and first.source_rect().width() == 18
    assert v.zoom == scale
    window.undo()
    assert first.props["zoom"] == 3 and choice.currentText() == "3×"
    window.redo()
    assert first.props["zoom"] == 10 and choice.currentText() == "10×"
    second = add(window.doc, MagnifyItem, (480, 200, 120, 120, 120, 220))
    window.doc.select_only([second])
    choose_zoom(window, 1)
    assert second.source_rect().width() == 120 and first.props["zoom"] == 10
    window.copy_image()
    picture = window.doc.render_image()
    assert qapp.clipboard().image().convertToFormat(picture.format()) == picture
    path = tmp_path / "two.annotshot"
    window.doc.save(path)
    reopened = Document.load(path)
    assert [item.props["zoom"] for item in reopened.annotation_items()] == [10, 1]
    assert reopened.render_image() == picture
    window.doc.clearSelection()
    assert not choice.isVisible()


@pytest.mark.parametrize("zoom", [1, 4, 10])
def test_new_zoom_sizes_the_traced_lens_and_remembers_the_choice(window, zoom):
    v = window.view
    window.tool_actions[Tool.MAGNIFY].trigger()
    choose_zoom(window, zoom)
    assert f"{zoom}×" in window.sel_heading.text()
    assert not window.doc.undo_stack.count()
    drag(v, (110, 110), (150, 150))
    lens, = window.doc.annotation_items()
    assert lens.props["zoom"] == zoom
    assert lens.source_rect().width() == 40 and lens.rect.width() == 40 * zoom
    assert QLineF(lens.focus, lens.rect.center()).length() > 20 * (zoom + 1)
    v.load_tool_defaults()
    assert v.starting_style("magnify")["zoom"] == zoom
    v.reset_tool_defaults()
    assert v.starting_style("magnify")["zoom"] == 3


def test_magnification_once_and_copy_objects(window):
    from annotshot.annotation_clipboard import prepare

    v, doc = window.view, window.doc
    v.set_remember_props(False)
    window.tool_actions[Tool.MAGNIFY].trigger()
    choose_zoom(window, 1)
    QTest.mouseClick(v.viewport(), Qt.LeftButton, pos=v.mapFromScene(320, 180))
    first, = doc.annotation_items()
    assert first.props["zoom"] == 1
    assert QLineF(first.focus, first.rect.center()).length() > first.rect.width()
    assert v.starting_style("magnify")["zoom"] == 3
    snapshot = prepare([first], doc.ident)
    doc.paste_items(snapshot.entries(), step=1)
    assert [it.props["zoom"] for it in doc.annotation_items()] == [1, 1]


@pytest.mark.parametrize("zoom", range(1, 11))
def test_rendered_detail_keeps_exact_zoom_and_respects_covers(qapp, white, zoom):
    # A 150-pixel lens at e.g. 8× samples a fractional 18.75-pixel source.
    with QPainter(white) as p:
        p.fillRect(94, 50, 12, 100, QColor("red"))
    doc = Document(white)
    lens = add(doc, MagnifyItem, (325, 105, 150, 150, 100, 100), zoom=zoom)
    picture = doc.render_image()
    assert lens.source_rect().width() == pytest.approx(150 / zoom)
    stripe = [x for x in range(335, 465) if picture.pixelColor(x, 180).green() < 128]
    assert stripe == list(range(400 - 6 * zoom, 400 + 6 * zoom))
    add(doc, RectItem, (85, 85, 30, 30), fill_color="#102030", stroke_width=0)
    assert doc.render_image().pixelColor(400, 180) == QColor("#102030")


@pytest.mark.parametrize("bad", [0, 11, True, 2.5, "8", None, []])
def test_legacy_or_malformed_lens_uses_default_zoom(qapp, bad):
    from annotshot.items import item_from_dict

    old = dict(type="magnify", rect=[200, 20, 180, 180], source=[50, 50])
    for entry in (old, dict(old, zoom=bad)):
        assert item_from_dict(entry).source_rect().width() == 60


def test_zoom_from_saved_settings_is_validated(window):
    view = window.view
    for saved, expected in [("10", 10), ("1", 1), ("11", 3), ("2.5", 3), ("", 3)]:
        view.settings.setValue("props/magnify/zoom", saved)
        view.load_tool_defaults()
        assert view.starting_style("magnify")["zoom"] == expected


def test_click_can_use_corner_at_actual_size_and_keeps_small_default_gap():
    x, y, w, h, sx, sy = MagnifyItem.placement(
        QPointF(200, 200), QRectF(0, 0, 400, 400), zoom=1)
    centre = QRectF(x, y, w, h).center()
    assert centre.x() != sx and centre.y() != sy
    assert QLineF(centre, QPointF(sx, sy)).length() > w
    # At 3× a 36 px lens still lands 34 px from its source on a short strip.
    x, _, w, _, sx, _ = MagnifyItem.placement(QPointF(75, 25), QRectF(0, 0, 150, 50))
    assert w == 36 and abs(x + w / 2 - sx) == 34


def test_lowering_zoom_retains_centres_even_if_rings_touch(window):
    lens = add(window.doc, MagnifyItem, (240, 60, 180, 180, 190, 150))
    window.doc.select_only([lens])
    start = lens.geom()
    assert not lens.rect.intersects(lens.source_rect())
    choose_zoom(window, 1)
    assert lens.geom() == start and lens.rect.intersects(lens.source_rect())
    drag(window.view, (330, 150), (450, 150))
    assert lens.geom()[4:] == start[4:]
    assert not lens.rect.intersects(lens.source_rect())
    window.undo()
    window.undo()
    assert lens.geom() == start and lens.props["zoom"] == 3
