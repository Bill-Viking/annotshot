"""The Copy shortcut shares the screenshot and keeps selected objects editable.
Explicit Copy objects shares only marks. Automatic updates respect foreign copies.
"""
import pytest
from PySide6.QtCore import QCoreApplication, QDateTime, QEvent, QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QKeySequence, QShortcutEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from annotshot import annotation_clipboard as aclip
from annotshot import mainwindow, recent
from annotshot.app import make_app
from annotshot.items import (ITEM_TYPES, ArrowItem, CalloutItem, EllipseItem,
                             HighlightItem, MagnifyItem, PenItem, RectItem, TextBoxItem)
from annotshot.mainwindow import MainWindow
from annotshot.scene import Document

BASE = "#336699"                 # no mark below uses this colour


def base_image(w=640, h=360, colour=BASE):
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor(colour))
    return img


@pytest.fixture(params=(0, 5), ids=("recent-off", "recent-on"))
def window(request, qapp, monkeypatch):
    assert qapp.platformName() == "offscreen"
    make_app()
    monkeypatch.setattr(MainWindow, "_screen_area", lambda s: QRect(0, 0, 1920, 1080))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    w = MainWindow()
    w.set_capture_count(request.param)
    w._bind(Document(base_image()))
    w.show()
    w.activateWindow()
    qapp.processEvents()
    w.fit_to_picture()
    qapp.processEvents()
    aclip.forget()
    QApplication.clipboard().setText("s75 initial clipboard")
    yield w
    w._auto_copy_timer.stop()
    w._autosave_timer.stop()
    recent.writer().waitForDone(5000)
    aclip.forget()
    w.hide()
    w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()
    QApplication.clipboard().clear()


# -- helpers ----------------------------------------------------------------
def rect(x=60, y=60, w=120, h=60, fill="#FF0000", stroke="#00AA00"):
    item = RectItem()
    item.set_geom((x, y, w, h))
    item.apply_props({"fill_color": fill, "stroke_color": stroke, "stroke_width": 4})
    return item


def text_box(text="Hello", fill="#FFFF99", x=40, y=40, w=240, h=50):
    item = TextBoxItem()
    item.set_geom((x, y, w, h))
    item.apply_props({"text": text, "fill_color": fill, "font_px": 40})
    return item


def key(window, qapp, code, modifiers=Qt.ControlModifier, target=None):
    window.activateWindow()
    if target is None:
        window.view.setFocus()
        target = window.view.viewport()
    qapp.processEvents()
    QTest.keyClick(target, code, modifiers)
    qapp.processEvents()


def mime():
    return QApplication.clipboard().mimeData()


def has_objects():
    return mime().hasFormat(aclip.OBJECTS_FORMAT)


def has_picture():
    return mime().hasFormat(mainwindow.CLIPBOARD_PICTURE_FORMAT)


def clip_image():
    picture = mime().imageData()
    assert isinstance(picture, QImage)
    return picture


def colour(image, x, y):
    return QColor(image.pixel(x, y)).name()


def put(window, *items):
    window.doc.add_items(items)
    window.doc.select_only(list(items))
    return items


# -- shortcut routing ---------------------------------------------------------
def test_explicit_copy_objects_shares_transparent_marks_only(window, qapp):
    put(window, rect())
    window.doc.add_items([rect(300, 200, 50, 50, "#0000FF")])   # not selected
    needs_save = window.doc.undo_stack.needs_save()
    window.a_copy_marks.trigger()
    assert has_objects() and not has_picture()
    picture = clip_image()
    assert picture.hasAlphaChannel() and picture.width() < 200 and picture.height() < 120
    assert picture.pixelColor(0, 0).alpha() == 0
    opaque = {colour(picture, x, y) for x in range(picture.width())
              for y in range(picture.height()) if picture.pixelColor(x, y).alpha() == 255}
    assert opaque and opaque <= {"#ff0000", "#00aa00"}      # no base, no unselected mark
    assert window.doc.undo_stack.needs_save() == needs_save   # a copy of marks is no export


@pytest.mark.parametrize("automatic", [True, False])
def test_paste_says_when_it_replaces_marks_on_clipboard(window, automatic):
    window.settings.setValue("capture/copy", automatic)
    put(window, rect())
    assert window.copy_objects()
    assert window.paste_objects()
    assert has_picture() == automatic
    assert ("whole picture" in window.statusBar().currentMessage()) == automatic


def test_key_without_selection_copies_the_whole_marked_picture(window, qapp):
    window.doc.add_items([rect()])
    window.doc.clearSelection()
    key(window, qapp, Qt.Key_C)
    assert has_picture() and not has_objects()
    picture = clip_image()
    assert picture.size() == window.doc.base.size()
    assert colour(picture, 5, 5) == BASE and colour(picture, 100, 80) == "#ff0000"
    assert not window.doc.undo_stack.needs_save()            # the picture is out


def test_button_and_menu_copy_always_the_whole_picture(window, qapp):
    put(window, rect())
    window.a_copy.trigger()
    assert has_picture() and not has_objects()
    assert clip_image().size() == window.doc.base.size()
    # ... while the same action reached by its KEY (a shortcut event) copies
    # the selected objects, and the very next click is whole-picture again.
    QApplication.sendEvent(window.a_copy, QShortcutEvent(QKeySequence("Ctrl+C"), 0))
    assert has_objects() and not window.a_copy.by_key
    window.a_copy.trigger()
    assert has_picture() and clip_image().size() == window.doc.base.size()


def test_text_editor_keeps_its_own_copy_and_paste(window, qapp):
    box = text_box("abc")
    put(window, box)
    key(window, qapp, Qt.Key_C)                  # objects are on the clipboard
    assert has_objects()
    count = window.doc.undo_stack.count()
    window.view.setFocus()
    box.start_edit()
    cursor = box.editor.textCursor()
    cursor.select(QTextCursor.Document)
    box.editor.setTextCursor(cursor)
    qapp.processEvents()
    key(window, qapp, Qt.Key_C)
    assert QApplication.clipboard().text() == "abc" and not has_objects()
    QApplication.clipboard().setText("zzz")
    cursor = box.editor.textCursor()
    cursor.clearSelection()
    cursor.movePosition(QTextCursor.End)
    box.editor.setTextCursor(cursor)
    key(window, qapp, Qt.Key_V)
    assert box.editor.toPlainText() == "abczzz"
    assert len(window.doc.annotation_items()) == 1 and window.doc.undo_stack.count() == count


def test_properties_field_keeps_normal_clipboard(window, qapp):
    box = text_box("abc")
    put(window, box)
    key(window, qapp, Qt.Key_C)
    assert has_objects()
    field = window.f_font.lineEdit()
    field.setFocus()
    qapp.processEvents()
    assert QApplication.focusWidget() in (field, window.f_font)
    field.setText("Fieldtext")
    field.selectAll()
    key(window, qapp, Qt.Key_C, target=field)
    assert QApplication.clipboard().text() == "Fieldtext" and not has_objects()
    aclip.forget()
    count = window.doc.undo_stack.count()
    key(window, qapp, Qt.Key_V, target=field)
    assert window.doc.undo_stack.count() == count          # a field never pastes marks


# -- paste ------------------------------------------------------------------
def test_paste_makes_independent_editable_copies_in_one_undo_step(window, qapp):
    low, high = rect(80, 80), rect(140, 100, 90, 70, "#FFFF00", "#8800FF")
    put(window, low, high)
    window.doc.select_only([low, high])
    key(window, qapp, Qt.Key_C)
    window.doc.set_props([low], {"fill_color": "#00FF00"})     # after the copy
    steps = window.doc.undo_stack.count()
    key(window, qapp, Qt.Key_V)
    items = window.doc.annotation_items()
    assert len(items) == 4 and window.doc.undo_stack.count() == steps + 1
    new = [i for i in items if i not in (low, high)]
    assert set(window.doc.selected()) == set(new)
    assert [i.props["fill_color"] for i in new] == ["#FF0000", "#FFFF00"]   # as copied
    assert new[0].zValue() > high.zValue() and new[0].zValue() < new[1].zValue()
    for old, copy in zip((low, high), new):
        assert copy is not old and copy.props is not old.props
        assert copy.geom() == pytest.approx(old.geom_moved(old.geom(), 12, 12))
    new[0].apply_props({"stroke_width": 9})                    # independent
    assert low.props["stroke_width"] == 4
    window.doc.clearSelection()
    key(window, qapp, Qt.Key_V)                                # cascades
    assert len(window.doc.annotation_items()) == 6
    third = window.doc.selected()[0]
    assert third.geom()[0] == pytest.approx(80 + 24)
    window.undo()
    assert len(window.doc.annotation_items()) == 4
    window.undo()
    assert window.doc.annotation_items() == [low, high]
    window.redo()
    assert len(window.doc.annotation_items()) == 4
    assert window.doc.undo_stack.needs_save()


def test_every_kind_pastes_with_style_text_stack_and_geometry(window, qapp):
    callout = CalloutItem()
    callout.set_geom((260, 20, 180, 60, 300, 140))
    callout.apply_props({"text": "Call me", "bold": True})
    arrow = ArrowItem()
    arrow.set_geom((300, 200, 420, 260))
    arrow.apply_props({"head": "open", "both_ends": True, "line_style": "dashed"})
    pen = PenItem()
    pen.set_points([(30, 270), (70, 300), (110, 280)])
    pen.apply_props({"stroke_width": 7})
    originals = [text_box("Hello\nworld"), callout, rect(), EllipseItem(), arrow,
                 HighlightItem(), pen, MagnifyItem()]
    originals[3].set_geom((200, 120, 100, 70))
    originals[5].set_geom((20, 200, 150, 30))
    originals[7].set_geom((100, 40, 150, 150, 340, 100))
    assert {i.KIND for i in originals} == set(ITEM_TYPES)
    put(window, *originals)
    window.doc.select_only(originals)
    key(window, qapp, Qt.Key_C)
    key(window, qapp, Qt.Key_V)
    pasted = window.doc.selected()
    ordered = sorted(originals, key=lambda i: i.zValue())
    assert [p.KIND for p in pasted] == [o.KIND for o in ordered]
    for old, copy in zip(ordered, pasted):
        assert copy.props == old.props and copy.to_dict().keys() == old.to_dict().keys()
        assert copy.geom() == pytest.approx(old.geom_moved(old.geom(), 12, 12), abs=1.01)
    # the text stays editable and independent
    new_text = next(p for p in pasted if p.KIND == "text")
    new_text.start_edit()
    new_text.editor.setPlainText("changed")
    new_text.end_edit()
    assert new_text.props["text"] == "changed" and originals[0].props["text"] == "Hello\nworld"


def test_paste_into_another_picture_stays_visible(window, qapp):
    far = rect(500, 300, 100, 50)
    put(window, far, text_box("Moves", x=20, y=20))
    window.doc.select_only(window.doc.annotation_items())
    key(window, qapp, Qt.Key_C)
    other = Document(base_image(300, 200, "#996633"))
    assert window._bind(other)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)   # the source is gone
    qapp.processEvents()
    steps = other.undo_stack.count()
    key(window, qapp, Qt.Key_V)
    assert window.doc is other and other.undo_stack.count() == steps + 1
    pasted = other.annotation_items()
    assert len(pasted) == 2
    picture = QRectF(other.base.rect())
    for item in pasted:
        assert picture.contains(item.scene_rect())              # moved in, not lost
    text = next(p for p in pasted if p.KIND == "text")
    assert text.geom()[:2] == (20.0, 20.0) and text.props["text"] == "Moves"   # fits: exact
    window.undo()
    assert not other.annotation_items()


def test_visible_placement_follows_the_visible_part(window):
    doc = window.doc
    entries = [rect(500, 300, 60, 40).to_dict()]
    items = doc.paste_items(entries, step=0, visible=QRectF(0, 0, 300, 200))
    assert QRectF(0, 0, 300, 200).contains(items[0].scene_rect())
    big = [rect(0, 0, 400, 300).to_dict()]
    items = doc.paste_items(big, step=1, visible=QRectF(50, 40, 200, 150))
    assert doc.sceneRect().contains(items[0].scene_rect())
    assert items[0].scene_rect().intersects(QRectF(50, 40, 200, 150))


# -- clipboard ownership ------------------------------------------------------
def test_foreign_and_replaced_clipboards_are_ignored(window, qapp):
    put(window, rect())
    key(window, qapp, Qt.Key_C)
    snapshot_image = clip_image()
    clipboard = QApplication.clipboard()
    steps = window.doc.undo_stack.count()
    # another program's identical picture, no token
    clipboard.setImage(snapshot_image)
    key(window, qapp, Qt.Key_V)
    assert window.doc.undo_stack.count() == steps and not window.a_paste.isEnabled()
    # our token on a different picture
    forged = QMimeDataFor(snapshot_image, b"not-the-token")
    clipboard.setMimeData(forged)
    assert aclip.current() is None
    # replaced by text: kept, never overwritten, nothing pasted
    clipboard.setText("someone else")
    window.paste_objects()
    window._flush_auto_copy()
    assert clipboard.text() == "someone else" and window.doc.undo_stack.count() == steps
    assert not window.a_paste.isEnabled()


def QMimeDataFor(picture, token):
    from PySide6.QtCore import QMimeData
    data = QMimeData()
    data.setImageData(picture)
    data.setData(aclip.OBJECTS_FORMAT, token)
    return data


def test_forged_token_with_other_pixels_is_not_trusted(window, qapp):
    put(window, rect())
    key(window, qapp, Qt.Key_C)
    token = bytes(mime().data(aclip.OBJECTS_FORMAT))
    other = QImage(30, 30, QImage.Format_ARGB32_Premultiplied)
    other.fill(QColor("#123456"))
    QApplication.clipboard().setMimeData(QMimeDataFor(other, token))
    assert aclip.current() is None
    assert window.paste_objects() is False


def test_snapshot_is_bounded(window, qapp, monkeypatch):
    items = [rect(10 + 20 * n, 10, 15, 15) for n in range(3)]
    put(window, *items)
    QApplication.clipboard().setText("kept")
    monkeypatch.setattr(aclip, "MAX_OBJECTS", 2)
    assert window.copy_objects() is False
    assert QApplication.clipboard().text() == "kept"
    assert "Too many" in window.statusBar().currentMessage()


def test_copy_and_paste_wait_for_a_live_gesture(window, qapp):
    put(window, rect())
    QApplication.clipboard().setText("kept")
    window.view._press = (QPointF(1, 1), QPointF(1, 1))
    try:
        assert window.copy_objects() is False
        assert QApplication.clipboard().text() == "kept"
    finally:
        window.view._press = None
    assert window.copy_objects() is True
    window.view._before = {}
    try:
        steps = window.doc.undo_stack.count()
        assert window.paste_objects() is False
        assert window.doc.undo_stack.count() == steps
    finally:
        window.view._before = None


def test_duplicate_stays_and_leaves_the_clipboard_alone(window, qapp):
    put(window, rect())
    QApplication.clipboard().setText("kept")
    window.a_dup.trigger()
    assert len(window.doc.annotation_items()) == 2
    assert window.doc.undo_stack.undoText() == "Duplicate"
    assert QApplication.clipboard().text() == "kept"


def test_exit_release_leaves_an_ordinary_image_and_foreign_content(window, qapp):
    put(window, rect())
    key(window, qapp, Qt.Key_C)
    aclip._release_at_exit()
    assert mime().hasImage() and not has_objects()
    put(window, rect(200, 200))
    key(window, qapp, Qt.Key_C)
    QApplication.clipboard().setText("foreign")
    aclip._release_at_exit()
    assert QApplication.clipboard().text() == "foreign"


# -- context menu -------------------------------------------------------------
def test_context_menu_offers_copy_objects_and_paste(window, qapp):
    item = rect(60, 60, 120, 60)
    window.doc.add_items([item])
    window.doc.clearSelection()
    on = window.view.mapFromScene(QPointF(120, 90))
    menu = window.view.context_menu_at(on)
    names = [a.text() for a in menu.actions()]
    assert "Copy image" in names and "Copy objects" in names and "Paste" in names
    paste = next(a for a in menu.actions() if a.text() == "Paste")
    assert not paste.isEnabled()                      # nothing of ours is copied
    next(a for a in menu.actions() if a.text() == "Copy objects").trigger()
    assert has_objects()
    menu = window.view.context_menu_at(window.view.mapFromScene(QPointF(500, 300)))
    paste = next(a for a in menu.actions() if a.text() == "Paste")
    assert "Copy objects" not in [a.text() for a in menu.actions()] and paste.isEnabled()
    paste.trigger()
    assert len(window.doc.annotation_items()) == 2
    window.undo()
    assert len(window.doc.annotation_items()) == 1


# -- automatic refresh --------------------------------------------------------
def reopen(window, tmp_path, source="file"):
    doc = Document(base_image())
    doc.add_items([text_box("May")])
    if source == "file":
        path = tmp_path / "May.annotshot"
        doc.save(path)
        assert window.open_path(path)
    else:
        folder = window.recent_store.folder
        folder.mkdir(exist_ok=True, parents=True)
        path = folder / (recent.stamp_name(QDateTime.currentDateTime()) + ".png")
        assert doc.base.save(str(path))
        if source == "edited":
            doc.save(path.with_suffix(".annotshot"))
        assert window.open_recent(path)


@pytest.mark.parametrize("source", ["file", "edited", "png"])
def test_reopen_first_mark_copies_whole_picture_without_copy_button(window, tmp_path, source):
    clip = QApplication.clipboard()
    clip.setText("before opening")
    reopen(window, tmp_path, source)
    window.doc.select_only(window.doc.annotation_items())
    window._copy_on_inactive(Qt.ApplicationInactive)
    assert clip.text() == "before opening"
    put(window, rect(330, 200))
    assert window._auto_copy_timer.isActive()
    window._copy_on_inactive(Qt.ApplicationInactive)  # paste before the timer
    assert window._clipboard_still_ours()
    assert clip_image().convertToFormat(QImage.Format_RGBA8888) == \
        window.doc.render_image().convertToFormat(QImage.Format_RGBA8888)
    assert colour(clip_image(), 350, 220) == "#ff0000"
    window.undo()
    window._auto_copy_tick()
    assert colour(clip_image(), 350, 220) == BASE
    window.redo()
    window._auto_copy_tick()
    assert colour(clip_image(), 350, 220) == "#ff0000"
    clip.setText("later copy")
    put(window, rect())
    window._flush_auto_copy()
    assert clip.text() == "later copy"


def test_reopen_first_live_text_fits_and_pastes_on_switch(window, tmp_path):
    reopen(window, tmp_path)
    box, = window.doc.annotation_items()
    width = box.geom()[2]
    box.start_edit()
    box.editor.setPlainText("182")
    window._copy_on_inactive(Qt.ApplicationInactive)
    assert not window.doc.is_editing() and box.geom()[2] < width
    assert box.props["text"] == "182"
    assert clip_image().convertToFormat(QImage.Format_RGBA8888) == \
        window.doc.render_image().convertToFormat(QImage.Format_RGBA8888)


def test_reopen_after_pending_copy_ignores_late_notification(window, tmp_path, monkeypatch):
    # Windows can post the previous picture's dataChanged after _bind.
    window.copy_image()
    put(window, rect())
    assert window._auto_copy_timer.isActive()
    monkeypatch.setattr(aclip, "change_number", lambda: 23)
    reopen(window, tmp_path)
    assert colour(clip_image(), 90, 80) == "#ff0000"  # previous edit flushed
    QApplication.clipboard().dataChanged.emit()
    put(window, rect(330, 200, fill="#0000FF"))
    window._copy_on_inactive(Qt.ApplicationInactive)
    assert colour(clip_image(), 350, 220) == "#0000ff"
    assert window._clipboard_still_ours()


@pytest.mark.parametrize("changed", [24, None])
def test_reopen_native_change_notification_cancels_first_copy(window, tmp_path, monkeypatch, changed):
    monkeypatch.setattr(aclip, "change_number", lambda: 23)
    reopen(window, tmp_path)
    monkeypatch.setattr(aclip, "change_number", lambda: changed)
    QApplication.clipboard().setText("newer")
    assert window._reopen_clipboard is None
    put(window, rect())
    window._flush_auto_copy()
    assert QApplication.clipboard().text() == "newer"


@pytest.mark.parametrize("changed", [24, None])
def test_reopen_delayed_clipboard_signal_or_unreadable_counter(window, tmp_path, monkeypatch, changed):
    # A copy in another app while Qt is busy can precede dataChanged.
    monkeypatch.setattr(aclip, "change_number", lambda: 23)
    reopen(window, tmp_path)
    put(window, rect())
    render = window.doc.render_image

    def interrupted():
        image = render()
        monkeypatch.setattr(aclip, "change_number", lambda: changed)
        return image

    monkeypatch.setattr(window.doc, "render_image", interrupted)
    window._auto_copy_tick()
    assert QApplication.clipboard().text() == "s75 initial clipboard"


def test_reopen_disabled_before_open_never_copies(window, tmp_path):
    window.settings.setValue("capture/copy", False)
    reopen(window, tmp_path)
    put(window, rect())
    window._copy_on_inactive(Qt.ApplicationInactive)
    assert QApplication.clipboard().text() == "s75 initial clipboard"


def test_reopen_timer_then_new_document_does_not_steal_clipboard(window, tmp_path):
    reopen(window, tmp_path)
    put(window, rect(330, 200))
    window._auto_copy_tick()
    assert colour(clip_image(), 350, 220) == "#ff0000"
    assert window._bind(Document(base_image()))
    put(window, rect(330, 200, fill="#0000FF"))
    window._flush_auto_copy()
    assert colour(clip_image(), 350, 220) == "#ff0000"


@pytest.mark.parametrize("when", ["before", "pending", "render"])
def test_reopen_newer_copy_wins_even_on_first_edit(window, tmp_path, monkeypatch, when):
    clip = QApplication.clipboard()
    reopen(window, tmp_path)
    if when == "before":
        clip.setText("newer")
    put(window, rect(330, 200))
    if when == "pending":
        clip.setText("newer")
    if when == "render":
        render = window.doc.render_image

        def interrupted():
            image = render()
            clip.setText("newer")
            return image

        monkeypatch.setattr(window.doc, "render_image", interrupted)
    window._flush_auto_copy()
    assert clip.text() == "newer"
    window.undo()
    window._auto_copy_tick()
    assert clip.text() == "newer"


def test_reopen_off_and_undo_before_timer_leave_clipboard_alone(window, tmp_path):
    reopen(window, tmp_path)
    put(window, rect())
    window.undo()
    window._flush_auto_copy()
    assert QApplication.clipboard().text() == "s75 initial clipboard"
    window.settings.setValue("capture/copy", False)
    window.redo()
    window._flush_auto_copy()
    assert QApplication.clipboard().text() == "s75 initial clipboard"


def test_reopen_explicit_copy_objects_stays_objects_only(window, tmp_path):
    reopen(window, tmp_path)
    window.doc.select_only(window.doc.annotation_items())
    assert window.copy_objects()
    put(window, rect(330, 200))
    window._flush_auto_copy()
    assert has_objects() and not has_picture()


def test_refresh_respects_explicit_objects_and_an_unrelated_clipboard(window, qapp):
    window.copy_image()
    window.doc.add_items([rect(300, 100, 50, 50, "#0000FF")])
    assert window._auto_copy_timer.isActive()
    put(window, rect())
    window.a_copy_marks.trigger()
    assert has_objects()
    window._flush_auto_copy()
    window._auto_copy_tick()
    assert has_objects() and not has_picture()
    QApplication.clipboard().setText("mine")
    window.doc.add_items([rect(10, 10, 20, 20)])
    window._flush_auto_copy()
    window._copy_on_inactive(Qt.ApplicationInactive)
    assert QApplication.clipboard().text() == "mine"


def test_edit_after_object_paste_updates_picture_and_keeps_editable_copy(window, qapp):
    put(window, rect())
    key(window, qapp, Qt.Key_C)
    key(window, qapp, Qt.Key_V)
    assert has_picture() and has_objects()
    put(window, rect(330, 200, 60, 50, "#0000FF"))
    window._copy_on_inactive(Qt.ApplicationInactive)
    assert colour(clip_image(), 350, 220) == "#0000ff"
    key(window, qapp, Qt.Key_V)
    assert len(window.doc.annotation_items()) == 4
    assert window.doc.selected()[0].props["fill_color"].lower() == "#ff0000"
    assert window._clipboard_still_ours()


@pytest.mark.parametrize("changed_pixel", [False, True])
def test_mac_profile_tag_preserves_ownership_only_for_identical_pixels(window, qapp, changed_pixel):
    from PySide6.QtGui import QColorSpace
    put(window, rect())
    key(window, qapp, Qt.Key_C)
    picture = clip_image().copy()
    picture.setColorSpace(QColorSpace(QColorSpace.SRgb))
    if changed_pixel:
        picture.setPixelColor(0, 0, QColor("#ff00ff"))
    tagged = QMimeDataFor(picture, bytes(mime().data(aclip.OBJECTS_FORMAT)))
    fmt = mainwindow.CLIPBOARD_PICTURE_FORMAT
    tagged.setData(fmt, mime().data(fmt))
    QApplication.clipboard().setMimeData(tagged)
    assert window._clipboard_still_ours() == (not changed_pixel)
    assert window.a_paste.isEnabled() == (not changed_pixel)
    put(window, rect(330, 200, 60, 50, "#0000FF"))
    window._copy_on_inactive(Qt.ApplicationInactive)
    if changed_pixel:
        assert clip_image() == picture
    else:
        assert colour(clip_image(), 350, 220) == "#0000ff"


def test_foreign_copy_during_paste_render_wins(window, qapp, monkeypatch):
    put(window, rect())
    key(window, qapp, Qt.Key_C)
    render = window.doc.render_image
    def interrupted():
        picture = render()
        QApplication.clipboard().setText("copied elsewhere")
        return picture
    monkeypatch.setattr(window.doc, "render_image", interrupted)
    assert window.paste_objects()
    window._copy_on_inactive(Qt.ApplicationInactive)
    assert QApplication.clipboard().text() == "copied elsewhere"


def test_auto_copy_off_does_not_publish_picture_after_explicit_object_paste(window):
    window.settings.setValue("capture/copy", False)
    put(window, rect())
    window.a_copy_marks.trigger()
    before = clip_image()
    assert window.paste_objects()
    window._copy_on_inactive(Qt.ApplicationInactive)
    assert clip_image() == before and has_objects() and not has_picture()


def test_refresh_off_setting_is_respected(window, qapp):
    window.settings.setValue("capture/copy", False)
    window.copy_image()
    before = clip_image()
    window.doc.add_items([rect()])
    window._flush_auto_copy()
    assert clip_image() == before


def test_switch_with_no_pending_timer_is_not_stale(window, qapp):
    window.copy_image()
    window.doc.add_items([rect(100, 100, 100, 60)])
    window._auto_copy_timer.stop()                      # nothing pending
    assert not window._auto_copy_timer.isActive()
    assert window._bind(Document(base_image(200, 100, "#996633")))
    picture = clip_image()
    assert picture.size() == QImage(640, 360, QImage.Format_RGB32).size()
    assert colour(picture, 150, 130) == "#ff0000"       # the old picture's final marks


def test_app_switch_commits_live_words_without_copying_selection_highlight(window, qapp):
    box = text_box("a", fill="#FF0000", y=20, h=40)
    put(window, box)
    window.copy_image()
    window.view.setFocus()
    box.start_edit()
    box.editor.setPlainText("1\n2\n3\n4\n5\n6")
    cursor = box.editor.textCursor()
    cursor.setPosition(3)
    cursor.setPosition(6, QTextCursor.KeepAnchor)
    box.editor.setTextCursor(cursor)
    window._auto_copy_timer.stop()                      # nothing pending
    steps = window.doc.undo_stack.count()
    before = clip_image()
    window._copy_on_inactive(Qt.ApplicationInactive)
    assert not window.doc.is_editing()
    assert window.doc.undo_stack.count() == steps + 1
    after = clip_image()
    # Six short lines grow down and fit to a single digit across. Sample
    # inside the left padding, then beyond the new right edge.
    assert after != before and colour(after, 43, 200) == "#ff0000"
    assert colour(after, 100, 200) == "#336699"
    # A second flush must not commit the same edit twice.
    window._flush_auto_copy()
    assert not window.doc.is_editing() and window.doc.undo_stack.count() == steps + 1
    assert clip_image().convertToFormat(QImage.Format_RGBA8888) == \
        window.doc.render_image().convertToFormat(QImage.Format_RGBA8888)


def test_undo_and_changing_back_leave_the_copy_current(window, qapp):
    window.copy_image()
    original = clip_image().convertToFormat(QImage.Format_RGBA8888)
    window.doc.add_items([rect(100, 100, 100, 60)])
    window.undo()                                       # back to the copied state
    window._flush_auto_copy()
    assert clip_image().convertToFormat(QImage.Format_RGBA8888) == original
    window.redo()
    window._flush_auto_copy()
    assert colour(clip_image(), 150, 130) == "#ff0000"
    window.autosave_now()
    recent.writer().waitForDone(5000)
    window._flush_auto_copy()
    assert has_picture() and window._clipboard_still_ours()
