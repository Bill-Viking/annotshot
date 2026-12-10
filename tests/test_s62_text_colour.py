"""s62: choose readable ink only on a new, unfilled typing-tool placement."""
import math

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog

from annotshot.app import make_app
from annotshot.mainwindow import MainWindow
from annotshot.scene import Document
from annotshot.tools import Tool


def settle():
    for _ in range(4):
        QApplication.processEvents()


def picture(colour):
    image = QImage(640, 360, QImage.Format_RGB32)
    image.fill(QColor(colour))
    return image


@pytest.fixture
def windows(qapp, monkeypatch):
    assert qapp.platformName() == "offscreen"
    make_app()
    monkeypatch.setattr(MainWindow, "_screen_area", lambda s: QRect(0, 0, 1280, 900))
    made = []

    def create(colour="#000000"):
        w = MainWindow()
        w._bind(Document(picture(colour)))
        w.resize(1100, 720)
        w.show()  # the platform is asserted above; no native window
        settle()
        w.view.set_zoom(w.view.devicePixelRatioF())
        made.append(w)
        return w

    yield create
    for w in made:
        w.doc.end_text_edit()
        w._autosave_timer.stop()
        w.hide()
        w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def pick(w, tool):
    QTest.mouseClick(w.tools_bar.widgetForAction(w.tool_actions[tool]), Qt.LeftButton)
    settle()


def arm(w, tool=Tool.TEXT, ink="#000000", fill="#00FFFFFF", font=32):
    pick(w, tool)
    w._set({"text_color": ink, "fill_color": fill, "font_px": font}, "Starting style")


def gesture(w, start=(40, 40), end=None):
    view = w.view
    a = view.mapFromScene(QPointF(*start))
    b = view.mapFromScene(QPointF(*end)) if end is not None else a
    QTest.mousePress(view.viewport(), Qt.LeftButton, pos=a)
    if end is not None:
        QTest.mouseMove(view.viewport(), b)
    QTest.mouseRelease(view.viewport(), Qt.LeftButton, pos=b)
    settle()
    return w.doc.selected()[0]


def colour(item):
    return QColor(item.props["text_color"]).name()


def test_dark_first_letter_and_editor_default(windows):
    w = windows()
    arm(w)
    item = gesture(w)
    assert colour(item) == "#ffffff"
    assert item.editor.defaultTextColor() == QColor("white")
    w.view.setFocus()
    QTest.keyClicks(w.view.viewport(), "A")
    assert item.editor.toPlainText() == "A"
    brush = item.editor.textCursor().charFormat().foreground()
    # Qt's unformatted first letter inherits the editor's default ink.
    assert (item.editor.defaultTextColor() if brush.style() == Qt.NoBrush
            else brush.color()) == QColor("white")


@pytest.mark.parametrize("ink", ["#000000", "#ffffff", "#FFFFFF"])
def test_light_and_remembered_white(windows, ink):
    w = windows("#FFFFFF")
    arm(w, ink=ink)
    assert w.view.starting_style("text")["text_color"].lower() == ink.lower()
    assert colour(gesture(w)) == "#000000"


@pytest.mark.parametrize("background", ["#000000", "#FFFFFF"])
def test_red_is_the_persons_pick(windows, background):
    w = windows(background)
    arm(w, ink="#FF0000")
    item = gesture(w)
    assert colour(item) == "#ff0000"
    assert item.editor.defaultTextColor() == QColor("red")


@pytest.mark.parametrize("ink,background,fill", [
    ("#000000", "#000000", "#FFFFFF"),
    ("#FFFFFF", "#FFFFFF", "#01000000"),
])
def test_any_fill_leaves_ink_alone(windows, ink, background, fill):
    w = windows(background)
    arm(w, ink=ink, fill=fill)
    assert colour(gesture(w)) == ink.lower()


def test_callout_without_fill(windows):
    w = windows()
    arm(w, Tool.CALLOUT)
    item = gesture(w)
    assert item.KIND == "callout"
    assert colour(item) == "#ffffff"
    assert item.editor.defaultTextColor() == QColor("white")


def test_creation_has_one_undo_step_and_redo_keeps_ink(windows):
    w = windows()
    arm(w)
    item = gesture(w, end=(340, 110))  # keep a deliberately sized empty box
    assert colour(item) == "#ffffff"
    assert w.doc.undo_stack.count() == 1
    w.doc.end_text_edit()
    w.doc.undo_stack.undo()
    assert w.doc.annotation_items() == []
    assert not w.doc.undo_stack.canUndo()
    w.doc.set_base(picture("#FFFFFF"))
    w.doc.undo_stack.redo()
    assert w.doc.annotation_items() == [item]
    assert colour(item) == "#ffffff"


def test_selected_colour_button_and_move_never_rechoose(windows, monkeypatch):
    w = windows()
    arm(w)
    item = gesture(w, end=(340, 110))  # keep a deliberately sized empty box
    assert colour(item) == "#ffffff"
    w.doc.end_text_edit()
    monkeypatch.setattr(QColorDialog, "getColor", lambda *a, **k: QColor("black"))
    QTest.mouseClick(w.c_text, Qt.LeftButton)
    assert colour(item) == "#000000"  # explicit black on dark is kept
    before = item.geom()
    pick(w, Tool.SELECT)
    w.doc.clearSelection()
    gesture(w, (70, 70), (90, 90))
    assert item.geom() != before
    assert colour(item) == "#000000"
    assert w.c_text._color == QColor("black")


def test_patch_half_outside_picture_is_clipped(windows):
    w = windows("#FFFFFF")
    arm(w, ink="#FFFFFF")
    height = QFontMetricsF(w.view.defaults_item().editor.font()).height()
    # Text origin is x + padding, so half the six-line-height patch is out.
    item = gesture(w, (640 - 3 * height - 6, 40))
    assert colour(item) == "#000000"


def test_no_patch_area_changes_nothing(windows, monkeypatch):
    w = windows()
    arm(w, ink="#FFFFFF")
    monkeypatch.setattr(w.doc, "render", lambda *a, **k: pytest.fail("empty patch rendered"))
    item = gesture(w, (638, 100))  # origin is beyond the right edge
    assert colour(item) == "#ffffff"


def test_text_colour_button_shows_new_ink(windows):
    w = windows()
    arm(w)
    item = gesture(w)
    assert w.c_text._color == QColor("white")
    assert QColor(item.props["text_color"]) == w.c_text._color


@pytest.mark.parametrize("font", [16, 64])
def test_renders_only_first_line_patch_without_new_object(windows, monkeypatch, font):
    w = windows()
    arm(w, font=font)
    height = QFontMetricsF(w.view.defaults_item().editor.font()).height()
    calls = []
    original = w.doc.render

    def render(painter, target, source, *args):
        calls.append((QRectF(source), painter.device().width(), painter.device().height()))
        assert not any(i.isVisible() for i in w.doc.annotation_items())
        return original(painter, target, source, *args)

    monkeypatch.setattr(w.doc, "render", render)
    monkeypatch.setattr(w.doc, "render_image", lambda: pytest.fail("whole picture rendered"))
    gesture(w)
    expected = QRectF(46, 46, 6 * height, height).intersected(w.doc.sceneRect())
    assert len(calls) == 1
    assert calls[0] == (expected, math.ceil(expected.width()), math.ceil(expected.height()))


def test_reads_marks_already_drawn_on_capture(windows):
    w = windows()
    pick(w, Tool.RECT)
    w._set({"fill_color": "#FFFFFF", "border_width": 0}, "White mark")
    gesture(w, (20, 20), (600, 200))
    arm(w, ink="#FFFFFF")
    assert colour(gesture(w)) == "#000000"


@pytest.mark.parametrize("background,ink,expected", [
    ("#808080", "#FFFFFF", "#000000"),
    ("#707070", "#000000", "#ffffff"),
    ("#FF0000", "#FFFFFF", "#000000"),
])
def test_wcag_contrast_instead_of_brightness(windows, background, ink, expected):
    w = windows(background)
    arm(w, ink=ink)
    assert colour(gesture(w)) == expected


def test_average_colour_before_relative_luminance(windows):
    w = windows()
    arm(w)
    height = QFontMetricsF(w.view.defaults_item().editor.font()).height()
    image = picture("#000000")
    painter = QPainter(image)
    painter.fillRect(QRectF(46, 46, 1.2 * height, height), QColor("white"))
    painter.end()
    w.doc.set_base(image)
    # 20% white + 80% black averages to dark grey; averaging the separate
    # luminances instead would incorrectly select black.
    assert colour(gesture(w)) == "#ffffff"


@pytest.mark.parametrize("remember", [True, False])
def test_alternating_backgrounds_and_restart(windows, remember):
    w = windows()
    w.set_remember_props(remember)
    arm(w)
    assert colour(gesture(w)) == "#ffffff"
    w.doc.end_text_edit()
    w._bind(Document(picture("#FFFFFF")))
    arm(w, ink="#FFFFFF")
    assert colour(gesture(w)) == "#000000"
    # No automatic colour writes to style settings; a fresh window reads
    # the same ini, as a restart does. Only explicit controls persist.
    saved = w.settings.value("props/text/text_color")
    if remember:
        assert QColor(saved) == QColor("white")
    restarted = windows("#FFFFFF")
    pick(restarted, Tool.TEXT)
    if not remember:
        restarted._set({"fill_color": "#00FFFFFF"}, "No fill")
    assert colour(gesture(restarted)) == "#000000"
    restarted.doc.end_text_edit()
    restarted._bind(Document(picture("#000000")))
    pick(restarted, Tool.TEXT)
    if not remember:
        restarted._set({"fill_color": "#00FFFFFF"}, "No fill")
    assert colour(gesture(restarted)) == "#ffffff"


def test_reopen_duplicate_and_reconstruct_keep_object_colour(windows, tmp_path):
    w = windows()
    arm(w)
    item = gesture(w, end=(340, 110))  # keep a deliberately sized empty box
    assert colour(item) == "#ffffff"
    w.doc.end_text_edit()
    w.doc.set_base(picture("#FFFFFF"))
    clone = w.doc.duplicate([item])[0]
    assert colour(clone) == "#ffffff"
    path = tmp_path / "kept.annotshot"
    w.doc.save(path)
    loaded = Document.load(path)
    assert [colour(i) for i in loaded.annotation_items()] == ["#ffffff", "#ffffff"]
    w._bind(loaded)
    w.doc.select_only(w.doc.annotation_items())
    w.refresh_props()
    assert w.c_text._color == QColor("white")


@pytest.mark.parametrize("tool", [Tool.TEXT, Tool.CALLOUT])
def test_same_picture_adapts_in_both_directions(windows, tool):
    w = windows()
    image = picture("#000000")
    painter = QPainter(image)
    painter.fillRect(QRectF(320, 0, 320, 360), QColor("white"))
    painter.end()
    w.doc.set_base(image)
    arm(w, tool, font=16)
    for point, expected in [((30, 40), "#ffffff"), ((360, 40), "#000000"),
                            ((30, 180), "#ffffff")]:
        pick(w, tool)
        assert colour(gesture(w, point)) == expected
    assert w.view.starting_style(tool.name.lower())["text_color"] == "#000000"


def test_drag_creation_uses_final_text_origin(windows):
    w = windows()
    arm(w)
    item = gesture(w, (300, 180), (40, 40))
    assert item.geom()[:2] == (40, 40)
    assert colour(item) == "#ffffff"
