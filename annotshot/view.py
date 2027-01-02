"""EditorView: shows a Document, runs the tools (drag to create, a freehand
pen stroke, crop), turns
each select-tool drag into ONE undo step, zooms with Ctrl+wheel, and shows
the right-click menu (its actions come from the window, through
`menu_actions`, so the view never imports the window).

Zoom 1.0 ("100 %") means one image pixel per physical screen pixel, so a
capture shows sharp and unscaled on a scaled display. Zoom is view-only.

The picture follows the window: it is fitted when it opens and again whenever
the view changes size, until the person picks a zoom. Fit turns it back on.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QGuiApplication, QImage,
                           QKeySequence, QPainter, QMouseEvent, QPainterPath,
                           QPen, QTransform)
from PySide6.QtWidgets import (QApplication, QGraphicsItem, QGraphicsRectItem,
                               QGraphicsSceneMouseEvent, QGraphicsView, QMenu)

from . import theme
from .items import MIN_SIZE, BaseItem, ITEM_TYPES, MagnifyItem
from .scene import CANVAS_COLOR, Document
from .tools import (ITEM_FOR_TOOL, MIN_DRAG, TYPING_TOOLS, Tool, click_geom, drag_geom,
                    make_item)

ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.05, 16.0, 1.25
FOLLOW_MAX = 2.0        # a larger window never enlarges a picture past this
SHOW_THROUGH = 0.5      # a selected line under another mark, on screen only
EMPTY_HINT = ("No picture yet",
              "Click Capture to take a screenshot, or Open… a saved file")
HINT_INK = QColor("#7D8994")         # Light's; the theme's "hint" token
# Beyond the picture (after a crop) shapes are kept and still editable, but
# drawn faded: the canvas surround laid over them at about 65 %, so they show
# at about 35 %. The saved picture never has them (it is the picture rect).
FADE_ALPHA = 166
FADE = QColor(CANVAS_COLOR)
FADE.setAlpha(FADE_ALPHA)
# The live outline of a text box being dragged out: a wide white line under a
# dashed dark one, so one of the two shows on any picture. View-only: it is
# painted by the view's foreground, which no render, save or print reaches.
OUTLINE_LIGHT = QColor("#FFFFFF")
OUTLINE_DARK = QColor("#101820")


def fade_color() -> QColor:
    """The fade in the current theme: its canvas colour at FADE_ALPHA."""
    c = theme.color("canvas")
    c.setAlpha(FADE_ALPHA)
    return c


class EditorView(QGraphicsView):
    zoomChanged = Signal(float)
    # Placement completed. toolChanged separately tracks the active tool.
    toolDone = Signal()
    toolChanged = Signal()

    def __init__(self, doc: Document, parent=None, settings=None):
        super().__init__(parent)
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setMouseTracking(True)
        self.zoom = 1.0
        self.tool = Tool.SELECT
        self.empty_hint = EMPTY_HINT
        self._press = None           # (view pos, scene pos) of a tool drag
        self._place_lens = False
        self._preview = None
        self._drag_view = None       # latest view pos of that drag
        self._handle_drag = None
        self._before: dict | None = None
        self._gesture_timer = QTimer(self)
        self._gesture_timer.setInterval(100)
        self._gesture_timer.timeout.connect(self.check_gesture)
        self._over = None            # (front mark, press) over a selected line
        self._fit_pending = True
        self.following = True        # the zoom keeps up with the view's size
        self._fit_from = 1.0         # the room there was at the last fit
        self._refit_due = False
        self.settings = settings
        self.remember_props = self._remember_enabled()
        self.tool_defaults: dict[str, dict] = {}
        self._once_border: dict[str, dict] = {}
        self.load_tool_defaults()
        # callable(on_item: bool) -> the menu's QActions, None = separator
        self.menu_actions = None
        self._menu_blocked = False       # a right-click that cancelled a drag
        self.set_document(doc)
        self.set_tool(Tool.SELECT)

    # -- starting styles --------------------------------------------------
    @staticmethod
    def factory_style(kind: str) -> dict:
        """Only style: never the previous object's text or geometry."""
        style = {k: v for k, v in ITEM_TYPES[kind]().props.items()
                 if k not in ("text", "padding")}
        # Starting styles change independently of historical document
        # defaults: omitted properties in an old file must keep their ink.
        if kind == "text":
            style.update(font_px=32, border_color="#00E53935")
        elif kind == "callout":
            style.update(font_px=32, border_width=4)
        return style

    def _remember_enabled(self) -> bool:
        value = self.settings.value("props/remember", True) \
            if self.settings is not None else True
        return str(value).lower() not in ("false", "0")

    @staticmethod
    def _style_value(item, key, value):
        """ASSUMES: saved settings can be hand edited; reject bad values."""
        if key == "zoom" and isinstance(value, str):
            # QSettings may read back integers as strings in an INI file.
            value = int(value)
        if key in ("font_px", "border_width", "stroke_width", "opacity"):
            number = float(value)
            lo, hi = (6, 400) if key == "font_px" else \
                (0, 1) if key == "opacity" else (0, 40)
            if not math.isfinite(number) or not lo <= number <= hi:
                raise ValueError("style value out of range")
        if key in ("bold", "italic", "both_ends"):
            if str(value).lower() not in ("true", "false", "1", "0"):
                raise ValueError("not a boolean")
            value = str(value).lower() in ("true", "1")
        if key == "align" and value not in ("left", "center", "right"):
            raise ValueError("not an alignment")
        if key == "font_family" and (not isinstance(value, str) or not value.strip()
                                     or value.strip().startswith(".")):
            raise ValueError("not a font family")
        return item.normalize(key, value)

    def load_tool_defaults(self) -> None:
        """Read only when remembering is on; loading never writes settings."""
        self.tool_defaults = {kind: self.factory_style(kind) for kind in ITEM_TYPES}
        if not self.remember_props or self.settings is None:
            return
        for kind, style in self.tool_defaults.items():
            item = ITEM_TYPES[kind]()
            loaded = set()
            for key in style:
                value = self.settings.value(f"props/{kind}/{key}", None)
                if value is not None:
                    try:
                        style[key] = self._style_value(item, key, value)
                        loaded.add(key)
                    except (ValueError, TypeError, OverflowError):
                        pass
            if kind == "text" and "border_width" in loaded and "border_color" not in loaded:
                # A saved width was an explicit border choice under the
                # former red factory. A saved size alone implies no border.
                style["border_color"] = "#E53935"

    def starting_style(self, kind: str) -> dict:
        style = dict(self.tool_defaults[kind] if self.remember_props
                     else self.factory_style(kind))
        style.update(self._once_border.get(kind, {}))
        return style

    def new_style_choice(self, item: BaseItem, keys) -> None:
        """Explicit remember-off New choices last one successful placement.

        The existing one-placement border store also carries width, colour
        and the other New controls. Misses and same-tool picks retain it;
        completion, a different tool, reset or a remember change clear it.
        Selected-object edits never enter this path.
        """
        if self.remember_props:
            return
        style = self._once_border.setdefault(item.KIND, {})
        for control_key in keys:
            key = item.key_for(control_key)
            if key in self.tool_defaults[item.KIND]:
                style[key] = item.props[key]

    def defaults_item(self) -> BaseItem | None:
        """The active drawing tool's target; Select and Crop have no style."""
        cls = ITEM_FOR_TOOL.get(self.tool)
        if cls is None:
            return None
        item = cls()
        item.apply_props(self.starting_style(item.KIND))
        return item

    def remember_style(self, item: BaseItem, keys) -> None:
        if not self.remember_props:
            return
        style = self.tool_defaults[item.KIND]
        for control_key in keys:
            key = item.key_for(control_key)
            if key in style:
                try:
                    value = self._style_value(item, key, item.props[key])
                except (ValueError, TypeError, OverflowError):
                    continue
                style[key] = value
                if self.settings is not None:
                    self.settings.setValue(f"props/{item.KIND}/{key}", value)
                    if item.KIND == "text" and key == "border_width":
                        # New width choices carry the starting colour.
                        # Only old width-only settings use the red fallback.
                        self.settings.setValue("props/text/border_color",
                                               style["border_color"])
        if self.settings is not None:
            self.settings.sync()

    def set_remember_props(self, on: bool) -> None:
        self._once_border.clear()
        self.remember_props = bool(on)
        if self.settings is not None:
            self.settings.setValue("props/remember", bool(on))
            self.settings.sync()
        self.load_tool_defaults()

    def reset_tool_defaults(self) -> None:
        self._once_border.clear()
        if self.settings is not None:
            for kind in ITEM_TYPES:
                self.settings.remove(f"props/{kind}")
            self.settings.sync()
        self.tool_defaults = {kind: self.factory_style(kind) for kind in ITEM_TYPES}

    # -- document / zoom --------------------------------------------------
    def set_document(self, doc: Document) -> None:
        if hasattr(self, "doc"):
            self.cancel_gesture()
            self.doc.changed.disconnect(self._refresh_details)
            self.doc.sceneRectChanged.disconnect(self._picture_resized)
            self.doc.editingChanged.disconnect(self._typing_changed)
            self.doc.end_text_edit()
        self._press = self._preview = self._before = self._handle_drag = None
        self._drag_view = None
        self.doc = doc
        doc.show_handles = self._handles_live()
        doc.editingChanged.connect(self._typing_changed)
        doc.changed.connect(self._refresh_details)
        doc.sceneRectChanged.connect(self._picture_resized)
        self.setScene(doc)
        if not getattr(self, "_cursor_event_primed", False):
            # ASSUMES: a window can appear under a resting pointer before
            # any base mouse handler runs. Qt's unsetCursor path then reads
            # a missing stored event. Seed it once, away from all items;
            # call the base directly so no drawing tool sees this move.
            outside = QPointF(-10000, -10000)
            QGraphicsView.mouseMoveEvent(self, QMouseEvent(
                QEvent.MouseMove, outside, outside, Qt.NoButton,
                Qt.NoButton, Qt.NoModifier))
            self._cursor_event_primed = True
        self._typing_changed(doc.editing_item)
        self._fit_pending = self.following = True
        self._refit_due = False
        self._apply_zoom(1.0)
        if self.isVisible():
            self.zoom_to_fit_or_100()

    def _dpr(self) -> float:
        return max(1.0, self.devicePixelRatioF())

    def set_zoom(self, zoom: float) -> None:
        """A zoom the person chose: it holds, whatever the window does,
        until Fit or another picture."""
        self.following = False
        self._apply_zoom(zoom)

    def _apply_zoom(self, zoom: float) -> None:
        self.zoom = min(ZOOM_MAX, max(ZOOM_MIN, zoom))
        scale = self.zoom / self._dpr()
        self.setTransform(QTransform.fromScale(scale, scale))
        # Whole enlargements show true pixels. In between, unsmoothed pixels
        # come out in uneven sizes and small print turns ragged.
        self.setRenderHint(QPainter.SmoothPixmapTransform,
                           self.zoom < 2.0 and self.zoom != 1.0)
        self.doc.set_view_scale(scale)
        self.zoomChanged.emit(self.zoom)

    def _room(self) -> float | None:
        """The zoom at which the picture just fills the view. Measured
        without scroll bars: they are gone once it fits."""
        size, area = self.doc.base.size(), self.maximumViewportSize()
        if size.isEmpty() or area.isEmpty():
            return None
        return min(area.width() * self._dpr() / size.width(),
                   area.height() * self._dpr() / size.height()) * 0.98

    def zoom_to_fit_or_100(self) -> None:
        """100 % when the image fits, else zoom out until it does. From here
        on the picture follows the view's size."""
        self._fit_pending = self._refit_due = False
        self.following = True
        room = self._room()
        if room is None:
            return
        self._fit_from = max(1.0, room)
        self._apply_zoom(min(1.0, room))
        self.centerOn(self.doc.sceneRect().center())

    def _follow(self) -> None:
        """Keep the whole picture in the resized view.

        A picture with room to spare starts at 100 %, sharp, and grows from
        there in step with the view, so the first pixel of a resize never
        makes it jump. Never under a drag: the marks would move beneath the
        pointer. The refit then waits for the button."""
        if not self.following:
            return
        if self.gesture_pending():
            self._refit_due = True
            return
        self._refit_due = False
        room = self._room()
        if room is None:
            return
        self._apply_zoom(max(min(1.0, room),
                             min(FOLLOW_MAX, room / self._fit_from)))
        self.centerOn(self.doc.sceneRect().center())

    def _picture_resized(self, *_) -> None:
        """A crop, a larger canvas, or the Undo of one: fit the new size."""
        if not self.following:
            return
        if self.isVisible() and not self.gesture_pending():
            self.zoom_to_fit_or_100()
        else:
            self._fit_pending = self._refit_due = True

    def _refit_if_due(self) -> None:
        if self._refit_due and not self.gesture_pending() and self.isVisible():
            if self._fit_pending:
                self.zoom_to_fit_or_100()
            else:
                self._follow()

    def fit_after_resize(self) -> None:
        """Fit (or 100 %) once the window has taken its new size."""
        self._fit_pending = True
        QTimer.singleShot(0, self._fit_settled)

    def _fit_settled(self) -> None:
        # One resize can arrive as several. Fit again at the last of them, or
        # the later ones would read as the person making the window larger.
        if self.isVisible() and (self._fit_pending or self.following):
            self.zoom_to_fit_or_100()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.isVisible():
            return
        if self._fit_pending:
            self.zoom_to_fit_or_100()
        else:
            self._follow()

    def showEvent(self, event):
        super().showEvent(event)
        if self._fit_pending:
            self.zoom_to_fit_or_100()
            QTimer.singleShot(0, self._fit_settled)

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawForeground(painter, rect)
        self._fade_beyond_picture(painter, rect)
        self._show_covered_lines(painter)
        self._paint_text_outline(painter)
        if self.doc.is_placeholder:
            self._draw_empty_hint(painter)

    def _fade_beyond_picture(self, painter: QPainter, rect: QRectF) -> None:
        """Lay the fade over everything outside the picture, then draw the
        selection frames and handles again above it, so a shape half out
        of the picture is faded there but its handles are not."""
        picture = self.doc.sceneRect()
        if picture.contains(rect):
            return
        outside = QPainterPath()
        outside.addRect(rect)
        inside = QPainterPath()
        inside.addRect(picture)
        painter.save()
        painter.fillPath(outside.subtracted(inside), fade_color())
        for item in self.doc.selected():
            if picture.contains(item.sceneBoundingRect()):
                continue
            painter.save()
            painter.setTransform(item.sceneTransform(), True)
            item.paint_selection(painter)
            painter.restore()
        painter.restore()

    def _show_covered_lines(self, painter: QPainter) -> None:
        """A selected arrow or pen stroke stays in sight under a filled mark:
        faint where it is covered, its handles on top. On screen only. The
        order of the marks, saves and copies stay as they are."""
        lines = [i for i in self.doc.selected() if i.line_shape() is not None]
        if not lines:
            return
        stack = self.doc.annotation_items()
        for item in lines:
            bounds = item.sceneBoundingRect()
            covers = QPainterPath()
            covers.setFillRule(Qt.WindingFill)
            for other in stack[stack.index(item) + 1:]:
                if (not other.isSelected() and other.hides_below()
                        and bounds.intersects(other.sceneBoundingRect())):
                    covers.addPath(other.mapToScene(other.body_shape()))
            if covers.isEmpty():
                continue
            painter.save()
            painter.setClipPath(covers, Qt.IntersectClip)
            painter.setTransform(item.sceneTransform(), True)
            painter.setOpacity(item.opacity() * SHOW_THROUGH)
            item.paint(painter, None)
            painter.restore()
            painter.save()
            painter.setTransform(item.sceneTransform(), True)
            item.paint_selection(painter)
            painter.restore()

    def _draw_empty_hint(self, painter: QPainter) -> None:
        """The start-up blank: two centred lines in the viewport, at the same
        size whatever the zoom."""
        painter.save()
        painter.resetTransform()
        box = QRectF(self.viewport().rect())
        title, line = self.empty_hint
        big = QFont(self.font())
        scale = theme.ui_scale()        # Retro's pixel font needs the size
        big.setPixelSize(round(20 * scale))
        big.setBold(True)
        small = QFont(self.font())
        small.setPixelSize(round(14 * scale))
        painter.setPen(theme.color("hint"))
        mid = box.center().y()
        painter.setFont(big)
        painter.drawText(QRectF(box.left(), mid - 34, box.width(), 30),
                         Qt.AlignHCenter | Qt.AlignBottom, title)
        painter.setFont(small)
        painter.drawText(QRectF(box.left(), mid + 2, box.width(), 24),
                         Qt.AlignHCenter | Qt.AlignTop, line)
        painter.restore()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            steps = event.angleDelta().y() / 120.0
            if steps:
                self.set_zoom(self.zoom * ZOOM_STEP ** steps)
            event.accept()
            return
        super().wheelEvent(event)

    # -- tools ------------------------------------------------------------
    def event(self, event):
        if (event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress)
                and self.gesture_pending()
                and event.key() == Qt.Key_Escape
                and event.modifiers() == Qt.NoModifier):
            # Escape cancels a drag being made, like a right-click does; it
            # is not the window's Escape (stop typing / leave the tool).
            # Acting on the ShortcutOverride (which claims the key from the
            # window's shortcut) is enough: the KeyPress that follows finds
            # no drag left and does nothing.
            self.cancel_gesture()
            event.accept()
            return True
        if event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress) and hasattr(self, "doc"):
            # Forward Delete always belongs to the live text editor. The
            # shared Delete action still removes an object when clicked.
            if (event.type() == QEvent.ShortcutOverride and self.doc.is_editing()
                    and event.key() == Qt.Key_Delete and event.modifiers() == Qt.NoModifier):
                event.accept()
                return True
            # Consume unanswered object keys locally as well as disabling
            # their actions. A live text edit keeps every key its editor
            # takes (a letter, Delete, Backspace), whatever object command
            # the user assigned to it: only a modified key is an object
            # command while typing.
            seq = QKeySequence(event.keyCombination())
            typing = self.doc.is_editing() and not event.modifiers() & (
                Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)
            if (not typing and not self.doc.selected() and any(
                    seq in a.shortcuts() for a in getattr(self, "object_actions", ()))):
                event.accept()
                return True
        # An unmodified tool letter belongs to the text editor while typing.
        # Modified editing/action shortcuts retain their existing behaviour.
        if (event.type() == QEvent.ShortcutOverride
                and hasattr(self, "doc") and self.doc.is_editing()
                and not event.modifiers() & (Qt.ControlModifier
                                             | Qt.AltModifier
                                             | Qt.MetaModifier)
                and event.text() and event.text().isprintable()):
            event.accept()
            return True
        result = super().event(event)
        if (event.type() == QEvent.DevicePixelRatioChange and hasattr(self, "doc")
                and self.following and self.isVisible()):
            self.fit_after_resize()       # another screen, other pixels
        return result

    def set_tool(self, tool: Tool) -> None:
        """Set the mode, including automatic completion and document refresh."""
        self.doc.end_text_edit()
        self.cancel_gesture()
        if tool is not self.tool:
            self._once_border.clear()
        self.tool = tool
        self.doc.show_handles = self._handles_live()
        for item in self.doc.selected():
            item.update()
        select = tool is Tool.SELECT
        self.setInteractive(select)           # create tools own the mouse
        self.setDragMode(QGraphicsView.RubberBandDrag if select
                         else QGraphicsView.NoDrag)
        self.viewport().setCursor(Qt.ArrowCursor if select
                                  else self._tool_cursor())
        self.toolChanged.emit()

    def _tool_cursor(self):
        """What the pointer shows over the picture while a tool is armed:
        the I-beam for Text (a click there types), else the cross."""
        return Qt.IBeamCursor if self.tool is Tool.TEXT else Qt.CrossCursor

    def pick_tool(self, tool: Tool) -> None:
        """An explicit drawing pick gives the next gesture its own target.

        ASSUMES: an explicit drawing pick means New, even for the same kind
        as the selection. Select and Crop retain their existing paths.
        """
        self.doc.end_text_edit(fit=True)
        if tool in ITEM_FOR_TOOL:
            self.doc.clearSelection()
        self.set_tool(tool)

    def _typing_changed(self, item):
        self.setInteractive(self.tool is Tool.SELECT or item is not None)

    def _handles_live(self) -> bool:
        """An explicit drawing choice starts a mark even over a handle."""
        return self.tool not in ITEM_FOR_TOOL

    def selected_handle_at(self, point):
        for item in reversed(self.doc.selected()):
            handle = item.handle_at(item.mapFromScene(point))
            if handle is not None:
                return item, handle
        return None

    def _scene_pos(self, event) -> QPointF:
        return self.mapToScene(event.position().toPoint())

    def _cancel_preview(self) -> None:
        if self._preview is not None and self._preview.scene() is self.doc:
            self.doc.removeItem(self._preview)
        self._press = self._preview = self._drag_view = None
        self.viewport().update()          # the live outline goes with it

    def gesture_pending(self) -> bool:
        return (self._press is not None or self._handle_drag is not None
                or self._before is not None)

    def cancel_gesture(self) -> None:
        """Roll back only the unfinished gesture, keeping completed undo steps.

        Clear the scene's mouse grab too: a late move/release must not mutate
        a restored item or create a cancelled mark after a focus transfer.
        """
        self._gesture_timer.stop()
        before, self._before = self._before, None
        self._handle_drag = self._over = None
        self._cancel_preview()
        if before is not None:
            for item, geom in before.items():
                if item.scene() is self.doc:
                    item._handle = None
                    item.set_geom(geom)
        grabber = self.doc.mouseGrabberItem()
        if grabber is not None and before is not None:
            if isinstance(grabber, BaseItem):
                # Qt forgets where a drag began only at its release. Without
                # one, the next object dragged jumps to the picture's corner.
                QGraphicsItem.mouseReleaseEvent(grabber, QGraphicsSceneMouseEvent(
                    QEvent.GraphicsSceneMouseRelease))
            grabber.ungrabMouse()
        self._refit_if_due()

    def check_gesture(self) -> bool:
        """A held press can finish outside the viewport; a lost release cancels."""
        if self.gesture_pending() and not QGuiApplication.mouseButtons() & Qt.LeftButton:
            self.cancel_gesture()
        if not self.gesture_pending():
            self._gesture_timer.stop()
        return self.gesture_pending()

    def _refresh_details(self, regions):
        # A change at the source also needs to repaint the distant enlargement.
        # Updating the viewport, not the scene, avoids a changed-signal loop.
        for item in self.doc.items():
            if isinstance(item, MagnifyItem):
                source = item.mapRectToScene(item.source_rect())
                if not regions or any(source.intersects(r) for r in regions):
                    self.viewport().update(self.mapFromScene(item.scene_rect()).boundingRect())

    def _start_preview(self, p: QPointF, *, place_lens: bool = False) -> None:
        self._place_lens = place_lens
        if self.tool is Tool.CROP:
            item = QGraphicsRectItem(QRectF(p, p))
            pen = QPen(QColor("#1E88E5"), 0, Qt.DashLine)
            item.setPen(pen)
            item.setBrush(QColor(30, 136, 229, 40))
            item.setZValue(1e9)
        else:
            item = make_item(self.tool)
            item.apply_props(self.starting_style(item.KIND))
            if self.tool is Tool.PEN:
                item.set_points([p])
            elif self.tool is Tool.MAGNIFY:
                layout = item.placement(p, self.doc.sceneRect(), zoom=item.props["zoom"])
                if layout is None:
                    self._press = None
                    return
                item.set_geom(layout)
            else:
                item.set_geom(drag_geom(self.tool, p, p))
            item.setZValue(self.doc.next_z())
        # A Text drag needs only the guide painted by this view. Keeping the
        # empty box out of the document also keeps it out of copies and saves.
        if self.tool is not Tool.TEXT:
            self.doc.addItem(item)
        self._preview = item

    def _is_drag(self, delta):
        threshold = MIN_DRAG
        if self.tool is Tool.MAGNIFY and not self._place_lens:
            # A shaky click should still get the default-size enlargement.
            threshold = max(threshold, QApplication.startDragDistance())
        return delta.manhattanLength() >= threshold

    def _lens_geometry(self, item, p0, p1, dragged):
        bounds = self.doc.sceneRect()
        zoom = item.props["zoom"]
        if not dragged:
            return MagnifyItem.placement(p0, bounds, zoom=zoom)
        if self._place_lens:
            return MagnifyItem.placement(p0, bounds, p1, zoom=zoom)
        return MagnifyItem.traced(p0, p1, bounds, zoom=zoom)

    def _update_preview(self, p0: QPointF, p1: QPointF, *, dragged: bool = True) -> None:
        if self.tool is Tool.CROP:
            self._preview.setRect(QRectF(p0, p1).normalized())
        elif self.tool is Tool.PEN:
            self._preview.add_point(p1)
        elif self.tool is Tool.MAGNIFY:
            self._preview.set_geom(self._lens_geometry(self._preview, p0, p1, dragged))
        else:
            self._preview.set_geom(drag_geom(self.tool, p0, p1))
        if self.tool is Tool.TEXT:
            self.viewport().update()

    def _text_outline_rect(self) -> QRectF | None:
        """The box a Text drag will make, once the press has travelled far
        enough to be a drag; None for a click, any other tool, or no drag."""
        if (self.tool is not Tool.TEXT or self._press is None
                or self._preview is None or self._drag_view is None
                or (self._drag_view - self._press[0]).manhattanLength() < MIN_DRAG):
            return None
        r = self._preview.scene_rect()
        return QRectF(r.x(), r.y(), max(r.width(), MIN_SIZE),
                      max(r.height(), MIN_SIZE))

    def _paint_text_outline(self, painter: QPainter) -> None:
        rect = self._text_outline_rect()
        if rect is None or self.doc.rendering:
            return
        dpr = self._dpr()
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.setBrush(Qt.NoBrush)
        under = QPen(OUTLINE_LIGHT, 4 * dpr)
        under.setCosmetic(True)
        under.setJoinStyle(Qt.MiterJoin)
        painter.setPen(under)
        painter.drawRect(rect)
        over = QPen(OUTLINE_DARK, 2 * dpr)
        over.setCosmetic(True)
        over.setJoinStyle(Qt.MiterJoin)
        over.setStyle(Qt.CustomDashLine)
        over.setDashPattern([3, 3])
        painter.setPen(over)
        painter.drawRect(rect)
        painter.restore()

    def _new_text_colour(self, item: BaseItem) -> None:
        """Choose ink once, before creation enters the undo stack.

        ASSUMES: black/white with no fill can follow the picture; any other
        ink or any visible fill is a person's style and must stay as set.
        Automatic choices belong to this object, never the tool settings.
        """
        if (item.KIND not in ("text", "callout")
                or item.props["text_color"].lower() not in ("#000000", "#ffffff")
                or QColor(item.props["fill_color"]).alpha() != 0):
            return
        height = QFontMetricsF(item.editor.font()).height()
        origin = item.editor.mapToScene(QPointF(0, 0))
        source = QRectF(origin.x(), origin.y(), 6 * height, height).intersected(
            QRectF(self.doc.base.rect()))
        if source.isEmpty():
            return
        patch = QImage(math.ceil(source.width()), math.ceil(source.height()),
                       QImage.Format_RGB888)
        patch.fill(Qt.black)
        # A Callout preview is already in the scene. Hide it and suppress
        # selection frames on the existing marks while sampling the picture.
        visible, rendering = item.isVisible(), self.doc.rendering
        item.setVisible(False)
        self.doc.rendering = True
        painter = QPainter(patch)
        try:
            painter.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            self.doc.render(painter, QRectF(patch.rect()), source, Qt.IgnoreAspectRatio)
        finally:
            painter.end()
            self.doc.rendering = rendering
            item.setVisible(visible)
        data, stride = patch.constBits(), patch.bytesPerLine()
        channels = [sum(sum(data[y * stride + c:y * stride + patch.width() * 3:3])
                        for y in range(patch.height()))
                    / (255 * patch.width() * patch.height()) for c in range(3)]

        def linear(c):
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

        luminance = sum(weight * linear(c) for weight, c in zip(
            (0.2126, 0.7152, 0.0722), channels))
        black, white = (luminance + 0.05) / 0.05, 1.05 / (luminance + 0.05)
        if black != white:  # a tie keeps the starting colour
            item.apply_props({"text_color": "#000000" if black > white else "#FFFFFF"})

    def _finish_tool(self, dragged: bool, p0: QPointF, p1: QPointF) -> None:
        item, tool = self._preview, self.tool
        self._press = self._preview = self._drag_view = None
        if not dragged and tool in TYPING_TOOLS:
            # Decide on release so a deliberate drag can still overlap text.
            hit = next((i for i in self.doc.items(p0)
                        if isinstance(i, BaseItem) and i is not item), None)
            if (hit is not None and hit.KIND == item.KIND
                    and hit.rect.contains(hit.mapFromScene(p0))):
                if item.scene() is self.doc:
                    self.doc.removeItem(item)
                self.set_tool(Tool.SELECT)
                self.doc.select_only([hit])
                hit.start_edit(hit.mapFromScene(p0))
                return
        if tool is Tool.CROP:
            self.doc.removeItem(item)
            item = None
            if dragged:
                self.doc.crop(QRectF(p0, p1).normalized())
        elif tool is Tool.PEN:
            if dragged:                       # the stroke as it was drawn
                item.add_point(p1)
                self.doc.add_items([item], f"Add {item.LABEL}")
            else:                             # under 4 px makes nothing
                self.doc.removeItem(item)
                item = None
        else:
            if tool is Tool.MAGNIFY:
                geom = self._lens_geometry(item, p0, p1, dragged)
            else:
                geom = drag_geom(tool, p0, p1, final=True) if dragged \
                    else click_geom(tool, p0)
            if geom is None:
                self.doc.removeItem(item)
                item = None
            else:
                item.set_geom(geom)
                self._new_text_colour(item)
                self.doc.add_items([item], f"Add {item.LABEL}")
                if not dragged and tool is Tool.TEXT:
                    # Keep deliberately sized boxes and standalone bubbles.
                    item.discard_blank_at = self.doc.undo_stack.index()
        self.viewport().update()              # the live outline goes
        if item is None and tool is not Tool.CROP:
            return  # A missed drag hasn't used the tool or its one-off style.
        # Switch before entering text editing: set_tool finishes any live edit.
        self.set_tool(Tool.SELECT)
        self.doc.select_only([item] if item is not None else [])
        self.toolDone.emit()
        if tool in TYPING_TOOLS:
            item.start_edit()

    def viewportEvent(self, event):
        result = super().viewportEvent(event)
        if event.type() == QEvent.MouseMove:
            point = self._scene_pos(event)
            active = self.doc.editing_item
            if active is not None and active.rect.contains(active.mapFromScene(point)):
                # Even the space below the text accepts the caret.
                self.viewport().setCursor(Qt.IBeamCursor)
                return result
            # Qt can retain the last hover cursor when a gesture changes
            # tools or Undo changes the hovered geometry. Resolve handles
            # against Qt's press target in Select; a selected rear handle
            # must not promise resizing through a front object's body. A
            # selected line is the exception, in the press as well.
            if self.tool is Tool.SELECT:
                body = (self.covered_line_at(event.position().toPoint())
                        or self.item_at(event.position().toPoint()))
                handle = body.handle_at(body.mapFromScene(point)) if body is not None else None
                hit = (body, handle) if handle is not None else None
            else:
                hit = self.selected_handle_at(point) if self._handles_live() else None
            if hit:
                cursor = hit[0].handle_cursor(hit[1])
            elif self.tool is not Tool.SELECT:
                cursor = self._tool_cursor()
            else:
                cursor = Qt.SizeAllCursor if body is not None else Qt.ArrowCursor
            self.viewport().setCursor(cursor)
        return result

    # -- mouse ------------------------------------------------------------
    def mousePressEvent(self, event):
        if self.gesture_pending() and event.button() in (Qt.LeftButton, Qt.RightButton):
            if event.button() == Qt.RightButton:
                self._menu_blocked = True
                self.cancel_gesture()
                event.accept()
                return
            self.cancel_gesture()  # a new press cannot complete a lost release
        passed_over = None
        if self.doc.is_editing():
            active = self.doc.editing_item
            editor = active.editor
            if editor.contains(editor.mapFromScene(self._scene_pos(event))):
                super().mousePressEvent(event)
                return
            if (event.button() == Qt.LeftButton
                    and active.rect.contains(active.mapFromScene(self._scene_pos(event)))):
                # Clicking the empty space below a short line stays in this box.
                cursor = editor.textCursor()
                cursor.movePosition(cursor.MoveOperation.End)
                editor.setTextCursor(cursor)
                editor.setFocus(Qt.MouseFocusReason)
                event.accept()
                return
            # The box closes around its words under this very press. Go by
            # the outline the person aimed at, not by where it is now. A
            # right-click on the box itself wants its menu: it stays as is.
            point = self._scene_pos(event)
            aimed = active.reached_at(point)
            self.doc.end_text_edit(fit=event.button() == Qt.LeftButton or not aimed)
            if event.button() != Qt.LeftButton:
                event.accept()
                return
            if (self.tool is Tool.SELECT and active.scene() is self.doc
                    and active.reached_at(point) != aimed):
                if aimed:                    # at its pointer: it stays selected
                    event.accept()
                    return
                passed_over = active         # beside it: Qt must not grab it
                active.setAcceptedMouseButtons(Qt.NoButton)
        if self.tool is Tool.SELECT:
            self._over, covers = None, []
            at = event.position().toPoint()
            line = self.covered_line_at(at) if (
                event.button() == Qt.LeftButton
                and event.modifiers() == Qt.NoModifier) else None
            if line is not None:
                self._over = (self.item_at(at), event.position())
                for item in self.items(at):
                    if item is line:
                        break
                    covers.append((item, item.acceptedMouseButtons()))
                    item.setAcceptedMouseButtons(Qt.NoButton)
            try:
                super().mousePressEvent(event)
            finally:
                for item, buttons in covers:
                    item.setAcceptedMouseButtons(buttons)
                if passed_over is not None:
                    passed_over.setAcceptedMouseButtons(Qt.AllButtons)
            if event.button() == Qt.LeftButton:
                self._before = {i: i.geom() for i in self.doc.selected()}
                self._gesture_timer.start()
            return
        if event.button() == Qt.LeftButton:
            self._menu_blocked = False
            p = self._scene_pos(event)
            handle = self.selected_handle_at(p) if self._handles_live() else None
            if handle is not None:
                self._handle_drag = handle
                self._before = {handle[0]: handle[0].geom()}
                self._gesture_timer.start()
                event.accept()
                return
            self.doc.clearSelection()
            self._press = (event.position(), p)
            self._drag_view = event.position()
            self._start_preview(p, place_lens=bool(event.modifiers() & Qt.ShiftModifier))
            self._gesture_timer.start()
        elif event.button() == Qt.RightButton:
            if self._press is not None:  # cancels the drag, shows no menu
                self._menu_blocked = True
            self._cancel_preview()
        event.accept()

    def mouseMoveEvent(self, event):
        if self.gesture_pending() and not event.buttons() & Qt.LeftButton:
            self.cancel_gesture()
        if self._handle_drag is not None:
            item, handle = self._handle_drag
            item.drag_handle(handle, self._scene_pos(event))
            event.accept()
            return
        if self._press is not None and self._preview is not None:
            self._drag_view = event.position()
            dragged = self._is_drag(self._drag_view - self._press[0])
            self._update_preview(self._press[1], self._scene_pos(event), dragged=dragged)
            event.accept()
            return
        if self.tool is not Tool.SELECT and not self.doc.is_editing():
            hit = self.selected_handle_at(self._scene_pos(event)) \
                if self._handles_live() else None
            self.viewport().setCursor(hit[0].handle_cursor(hit[1]) if hit
                                      else self._tool_cursor())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._release(event)
        self._refit_if_due()

    def _release(self, event):
        if event.button() == Qt.LeftButton:
            self._gesture_timer.stop()
        if self._handle_drag is not None and event.button() == Qt.LeftButton:
            item, handle = self._handle_drag
            item.drag_handle(handle, self._scene_pos(event))
            self._handle_drag = None
            before, self._before = self._before, None
            self.doc.commit_geometry(before)
            event.accept()
            return
        if self.doc.is_editing():
            super().mouseReleaseEvent(event)
            return
        if self.tool is Tool.SELECT:
            super().mouseReleaseEvent(event)
            if self._before is not None and event.button() == Qt.LeftButton:
                before, self._before = self._before, None
                over, self._over = self._over, None
                if over is not None and (event.position() - over[1]).manhattanLength() \
                        < QApplication.startDragDistance():
                    # A click, not a drag: it picks the mark in front.
                    for item, geom in before.items():
                        if item.geom() != geom:
                            item.set_geom(geom)
                    self.doc.select_only([over[0]])
                    return
                self.doc.commit_geometry(before)
            return
        if event.button() == Qt.LeftButton and self._press is not None:
            v0, p0 = self._press
            dragged = self._is_drag(event.position() - v0)
            self._finish_tool(dragged, p0, self._scene_pos(event))
        event.accept()

    # -- right-click menu ---------------------------------------------------
    def item_at(self, pos: QPoint):
        """The annotation item under the viewport point, or None."""
        for it in self.items(pos):
            while it is not None and not isinstance(it, BaseItem):
                it = it.parentItem()
            if it is not None:
                return it
        return None

    def covered_line_at(self, pos: QPoint):
        """The selected arrow or pen stroke under the viewport point when an
        unselected mark lies over it there, else None. Dragging there moves
        the line the person has just selected, not what covers it. Filled
        marks keep the front-most rule: a label is often dragged across the
        large, still selected box it belongs to."""
        front = self.item_at(pos)
        if front is None or front.isSelected() or self.doc.is_editing():
            return None
        point = self.mapToScene(pos)
        for item in reversed(self.doc.selected()):
            shape = item.line_shape()
            if shape is not None and shape.contains(item.mapFromScene(point)):
                return item
        return None

    def context_menu_at(self, pos: QPoint) -> QMenu | None:
        """The menu for a right-click at the viewport point; None while a
        drag is under way (a right-click then only cancels it). An item
        under the point is selected first and adds the item actions."""
        if self._menu_blocked:
            self._menu_blocked = False
            return None
        if (self._press is not None or self.menu_actions is None
                or QGuiApplication.mouseButtons() & Qt.LeftButton):
            return None
        item = self.item_at(pos)
        if item is not None:
            if self.tool in ITEM_FOR_TOOL:
                self.set_tool(Tool.SELECT)
            if not item.isSelected():
                self.doc.select_only([item])
        menu = QMenu(self)
        for action in self.menu_actions(item is not None):
            if action is None:
                menu.addSeparator()
            else:
                menu.addAction(action)
        return menu

    def contextMenuEvent(self, event):
        item = self.item_at(event.pos())
        if item is not None and item is self.doc.editing_item:
            super().contextMenuEvent(event)   # the text box's own menu
            return
        menu = self.context_menu_at(event.pos())
        if menu is not None:
            menu.exec(event.globalPos())
            menu.deleteLater()
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if self.tool is Tool.SELECT or self.doc.is_editing():
            super().mouseDoubleClickEvent(event)
        else:
            event.accept()
