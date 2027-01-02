"""Annotation items: a shared base (selection frame, resize handles, to/from
dict, clone) and the annotation tools.

Geometry convention: one scene unit is one pixel of the captured image. A
box item's scene top-left is its pos() and its local rect is always
(0, 0, w, h); geom() returns (x, y, w, h) in scene units. An arrow's geom()
is (x1, y1, x2, y2), its two endpoints in scene units. A pen stroke's geom()
is its points' bounding box (x, y, w, h); its points are kept local to pos().
A callout's geom() is its box then its pointer's tip: (x, y, w, h, tx, ty).
"""
from __future__ import annotations

import math

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QPainter, QPainterPath,
                           QPainterPathStroker, QPen, QPolygonF,
                           QTextBlockFormat, QTextCursor, QTextOption,
                           QTransform)
from PySide6.QtWidgets import QGraphicsItem, QGraphicsTextItem

from . import theme, typefaces

SELECT_COLOR = QColor("#1E88E5")      # Light's; the theme's "select" token
MIN_SIZE = 8.0            # smallest box a handle drag can make (scene px)
DUPLICATE_OFFSET = 12.0
HANDLE_VIEW_PX = 8.0      # handle size on screen, in logical view pixels
HIGHLIGHT_ALPHA = 0x73    # a highlight's fixed fill alpha (~0.45)

# Handle order: 0 top-left, 1 top, 2 top-right, 3 right, 4 bottom-right,
# 5 bottom, 6 bottom-left, 7 left.
HANDLE_CURSORS = [Qt.SizeFDiagCursor, Qt.SizeVerCursor, Qt.SizeBDiagCursor,
                  Qt.SizeHorCursor, Qt.SizeFDiagCursor, Qt.SizeVerCursor,
                  Qt.SizeBDiagCursor, Qt.SizeHorCursor]
ALIGNMENTS = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter,
              "right": Qt.AlignRight}


def color_hex(value) -> str:
    """Normalise a color to '#RRGGBB' (opaque) or '#AARRGGBB'."""
    c = QColor(value)
    if not c.isValid():
        raise ValueError(f"not a color: {value!r}")
    fmt = QColor.HexRgb if c.alpha() == 255 else QColor.HexArgb
    return c.name(fmt).upper()


def without_alpha(value) -> str:
    """The same color with alpha 0 -- 'no fill' / 'no border'."""
    c = QColor(value)
    c.setAlpha(0)
    return color_hex(c)


def _num(v: float):
    """Integral floats as ints so project.json stays tidy."""
    v = float(v)
    return int(v) if v.is_integer() else round(v, 3)


def handle_points(r: QRectF) -> list[QPointF]:
    l, t, rt, b = r.left(), r.top(), r.right(), r.bottom()
    cx, cy = r.center().x(), r.center().y()
    return [QPointF(l, t), QPointF(cx, t), QPointF(rt, t), QPointF(rt, cy),
            QPointF(rt, b), QPointF(cx, b), QPointF(l, b), QPointF(l, cy)]


def resized_rect(r: QRectF, handle: int, p: QPointF,
                 min_size: float = MIN_SIZE) -> QRectF:
    """The rect after dragging `handle` to scene point `p`. The opposite
    edges stay put; the result never gets smaller than min_size."""
    l, t, rt, b = r.left(), r.top(), r.right(), r.bottom()
    x, y = round(p.x()), round(p.y())
    if handle in (0, 6, 7):
        l = min(x, rt - min_size)
    if handle in (2, 3, 4):
        rt = max(x, l + min_size)
    if handle in (0, 1, 2):
        t = min(y, b - min_size)
    if handle in (4, 5, 6):
        b = max(y, t + min_size)
    return QRectF(l, t, rt - l, b - t)


def _pen(color: QColor, width: float, style: str = "solid") -> QPen:
    pen = styled_pen(color, width, style)
    pen.setJoinStyle(Qt.MiterJoin)
    return pen


LINE_STYLES = ("solid", "dashed", "long_dash", "dotted", "dash_dot")


def rhythm(style: str, w: float) -> list[float]:
    """Nominal picture-pixel ink/space lengths (candidate A)."""
    gap, dash = max(2, 2 * w), max(4, 4 * w)
    if style == "dashed":
        return [dash, gap]
    if style == "long_dash":
        return [max(8, 8 * w), gap]
    if style == "dotted":
        return [w, gap]
    if style == "dash_dot":
        return [dash, gap, w, gap]
    return []


def fit_cycle(span, nominal, style):
    """Centre primary ink at both boundaries; hold square dots at w."""
    period = sum(nominal)
    if not nominal or span < period:
        return [], 0
    count = math.floor(span / period + 0.5)
    fixed = 0 if style == "dotted" else 2 if style == "dash_dot" else None
    dot = nominal[fixed] if fixed is not None else 0
    scale = (span / count - dot) / (period - dot)
    return [v if i == fixed else v * scale for i, v in enumerate(nominal)], count


def intervals(span, nominal, style):
    if span <= 0:
        return
    cycle, count = fit_cycle(span, nominal, style)
    if not count:
        yield 0, span
        return
    x = -cycle[0] / 2
    for _ in range(count + 1):
        for i, length in enumerate(cycle):
            end = x + length
            if i % 2 == 0 and x < span and end > 0:
                yield max(0, x), min(end, span)
            x = end


def styled_pen(color: QColor, width: float, style: str = "solid") -> QPen:
    """Nominal rhythm, phase zero; Qt reads lengths in pen widths."""
    pen = QPen(color, width)
    if width > 0 and (nominal := rhythm(style, width)):
        pen.setDashPattern([v / width for v in nominal])
        pen.setDashOffset(0)
        pen.setCapStyle(Qt.FlatCap)
    return pen


class BaseItem(QGraphicsItem):
    """Shared behaviour for every annotation item."""

    KIND = ""
    LABEL = ""
    DEFAULTS: dict = {}
    COLOR_KEYS: tuple = ()
    ALIASES: dict = {}        # control key -> this kind's prop key
    CHOICES: dict = {}        # prop key -> the values it may take
    SHOW_FRAME = True

    def __init__(self):
        super().__init__()
        self.rect = QRectF(0, 0, 100, 60)
        self.props = dict(self.DEFAULTS)
        self._handle: int | None = None
        self.setFlags(QGraphicsItem.ItemIsMovable
                      | QGraphicsItem.ItemIsSelectable
                      | QGraphicsItem.ItemIsFocusable
                      | QGraphicsItem.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)

    # -- properties -------------------------------------------------------
    def key_for(self, control_key: str) -> str | None:
        """This item's prop key for a properties-bar key, or None."""
        key = self.ALIASES.get(control_key, control_key)
        return key if key in self.DEFAULTS else None

    def normalize(self, key: str, value):
        if key == "font_family" and str(value).strip().startswith("."):
            return typefaces.text_family()
        if key in self.COLOR_KEYS:
            return color_hex(value)
        default = self.DEFAULTS[key]
        if key in self.CHOICES:
            if value not in self.CHOICES[key]:
                raise ValueError(f"{key} may not be {value!r}")
            return value
        if key == "align":
            return value if value in ALIGNMENTS else "left"
        if isinstance(default, bool):
            return bool(value)
        if isinstance(default, int):
            return int(round(float(value)))
        if isinstance(default, float):
            return min(1.0, max(0.0, float(value))) if key == "opacity" \
                else float(value)
        return str(value)

    def apply_props(self, props: dict) -> None:
        for key, value in props.items():
            if key in self.DEFAULTS:
                try:
                    self.props[key] = self.normalize(key, value)
                except (ValueError, TypeError):
                    # One malformed value (an older or hand-edited file) falls
                    # back to that key's default; the item is kept.
                    self.props[key] = self.DEFAULTS[key]
        self._props_changed()

    def _props_changed(self) -> None:
        self.prepareGeometryChange()
        self.setOpacity(float(self.props.get("opacity", 1.0)))
        self.update()

    # -- geometry ---------------------------------------------------------
    def geom(self) -> tuple:
        p = self.pos()
        return (p.x() + self.rect.x(), p.y() + self.rect.y(),
                self.rect.width(), self.rect.height())

    def set_geom(self, g) -> None:
        x, y, w, h = (float(v) for v in g)
        self.prepareGeometryChange()
        self.setPos(x, y)
        self.rect = QRectF(0, 0, max(1.0, w), max(1.0, h))
        self._geometry_changed()
        self.update()

    def _geometry_changed(self) -> None:
        pass

    def scene_rect(self) -> QRectF:
        x, y, w, h = self.geom()[:4]
        return QRectF(x, y, w, h)

    def geom_moved(self, g, dx: float, dy: float) -> tuple:
        """Geometry g translated by (dx, dy) -- what a plain move gives."""
        return (g[0] + dx, g[1] + dy, *g[2:])

    def refresh_geometry(self) -> None:
        """Called when the view zoom changes the handle size."""
        self.prepareGeometryChange()
        self.update()

    def itemChange(self, change, value):
        # Snap positions to whole image pixels so edges stay crisp.
        if change == QGraphicsItem.ItemPositionChange:
            return QPointF(round(value.x()), round(value.y()))
        return super().itemChange(change, value)

    # -- dict / clone -----------------------------------------------------
    def geom_dict(self) -> dict:
        return {"rect": [_num(v) for v in self.geom()]}

    def to_dict(self) -> dict:
        d = {"type": self.KIND, "z": _num(self.zValue())}
        d.update(self.geom_dict())
        d.update(self.props)
        return d

    def geom_from_dict(self, d: dict) -> tuple:
        return tuple(d["rect"])

    @classmethod
    def from_dict(cls, d: dict) -> "BaseItem":
        item = cls()
        item.apply_props({k: d[k] for k in cls.DEFAULTS if k in d})
        item.set_geom(item.geom_from_dict(d))
        item.setZValue(float(d.get("z", 0)))
        return item

    def clone(self) -> "BaseItem":
        return type(self).from_dict(self.to_dict())

    # -- handles ----------------------------------------------------------
    def _rendering(self) -> bool:
        sc = self.scene()
        return bool(sc is not None and getattr(sc, "rendering", False))

    def _handle_size(self) -> float:
        sc = self.scene()
        return float(getattr(sc, "handle_size", HANDLE_VIEW_PX)) if sc \
            else HANDLE_VIEW_PX

    def handle_points(self) -> list[QPointF]:
        return handle_points(self.rect)

    def handle_rects(self) -> list[QRectF]:
        s = self._handle_size()
        return [QRectF(p.x() - s / 2, p.y() - s / 2, s, s)
                for p in self.handle_points()]

    def handle_at(self, local: QPointF) -> int | None:
        if not self.isSelected():
            return None
        for i, r in enumerate(self.handle_rects()):
            if r.adjusted(-1, -1, 1, 1).contains(local):
                return i
        return None

    def handle_cursor(self, handle: int):
        return HANDLE_CURSORS[handle]

    def drag_handle(self, handle: int, scene_pos: QPointF) -> None:
        """Resize by dragging `handle` to `scene_pos` (min MIN_SIZE)."""
        self.set_geom(resized_rect(self.scene_rect(), handle, scene_pos)
                      .getRect())

    def _stroke_margin(self) -> float:
        return 0.0

    def boundingRect(self) -> QRectF:
        m = self._handle_size() + self._stroke_margin() + 2
        return self.rect.adjusted(-m, -m, m, m)

    def mark_scene_bounds(self) -> QRectF:
        """Keep stroke and tip bounds, excluding the zoom-dependent selection halo."""
        pad = self._handle_size() + 2
        return self.mapRectToScene(self.boundingRect().adjusted(pad, pad, -pad, -pad))

    def canvas_bounds(self) -> QRectF:
        """Extent for suggesting margins. Keep project validation separate."""
        return self.mark_scene_bounds()

    def body_shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(self.rect)
        return path

    def shape(self) -> QPainterPath:
        path = self.body_shape()
        if self.isSelected():
            handles = QPainterPath()
            handles.setFillRule(Qt.WindingFill)
            for r in self.handle_rects():
                handles.addRect(r)
            # Overlap with an odd-even body must add targets, not holes.
            path = path.united(handles)
        return path

    def line_shape(self) -> QPainterPath | None:
        """Where a line can be picked up under other marks; None for marks
        that cover an area."""
        return None

    def hides_below(self) -> bool:
        """Whether this mark's body covers the marks beneath it."""
        return QColor(self.props.get("fill_color", "#00FFFFFF")).alpha() > 0

    def paint_selection(self, p: QPainter) -> None:
        if not self.isSelected() or self._rendering():
            return
        p.save()
        p.setOpacity(1.0)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setBrush(Qt.NoBrush)
        if self.SHOW_FRAME:
            p.setPen(QPen(theme.color("select"), 0, Qt.DashLine))
            p.drawRect(self.rect)
        # While drawing, show which mark the controls affect without
        # advertising resize handles that only work after choosing Select.
        if not getattr(self.scene(), "show_handles", True):
            if not self.SHOW_FRAME:
                p.setPen(QPen(theme.color("select"), 0, Qt.DashLine))
                p.drawRect(self.body_shape().boundingRect())
            p.restore()
            return
        p.setPen(QPen(theme.color("select"), 0))
        p.setBrush(theme.color("handle-fill"))
        for r in self.handle_rects():
            p.drawRect(r)
        p.restore()

    # -- mouse ------------------------------------------------------------
    def hoverMoveEvent(self, event):
        h = self.handle_at(event.pos())
        self.setCursor(self.handle_cursor(h) if h is not None
                       else Qt.SizeAllCursor)
        super().hoverMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            h = self.handle_at(event.pos())
            if h is not None:
                self._handle = h
                event.accept()
                return
        self._handle = None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._handle is not None:
            self.drag_handle(self._handle, event.scenePos())
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._handle is not None:
            self._handle = None
            event.accept()
            return
        super().mouseReleaseEvent(event)


class MagnifyItem(BaseItem):
    """A live circular detail and its source. No second copy of the picture."""

    KIND, LABEL = "magnify", "magnifier"
    DEFAULT_ZOOM = 3
    ZOOM_LEVELS = range(1, 11)
    DEFAULTS = {"stroke_color": "#086DBE", "stroke_width": 3, "opacity": 1.0,
                "zoom": DEFAULT_ZOOM}
    COLOR_KEYS = ("stroke_color",)
    ALIASES = {"border_color": "stroke_color", "border_width": "stroke_width"}
    MIN_DIAMETER, MAX_DIAMETER = 36, 1200
    SHOW_FRAME = False

    def __init__(self):
        super().__init__()
        self.rect = QRectF(0, 0, 150, 150)
        self.focus = QPointF(225, 75)

    @classmethod
    def placement(cls, point, bounds, destination=None, *, zoom=DEFAULT_ZOOM):
        """Click for the roomiest side or Shift-drag to place the lens."""
        w, h = bounds.width(), bounds.height()
        if min(w, h) < cls.MIN_DIAMETER:
            return None
        x = min(w - 1, max(0, round(point.x())))
        y = min(h - 1, max(0, round(point.y())))
        d = max(cls.MIN_DIAMETER, 6 * round(min(480, 72 + max(w, h) / 6, min(w, h) * .55) / 6))
        r = d / 2
        pad = min(8, (min(w, h) - d) / 2)
        def fit(cx, cy):
            return (round(min(w - d - pad, max(pad, cx - r))),
                    round(min(h - d - pad, max(pad, cy - r))))
        if destination is None:
            # At 1× both circles are the same size. Leave room for the line.
            gap = d + 16 if zoom == 1 else d * .95
            candidates = [fit(x + dx, y + dy) for dx, dy in
                          ((gap, 0), (-gap, 0), (0, -gap), (0, gap))]
            def distance(pos):
                return math.hypot(pos[0] + r - x, pos[1] + r - y)
            left, top = max(candidates, key=distance)
            if distance((left, top)) <= r + r / zoom:
                left, top = max((fit(cx, cy) for cx in (0, w) for cy in (0, h)),
                                key=distance)
        else:
            left, top = fit(destination.x(), destination.y())
        return left, top, d, d, x, y

    @classmethod
    def traced(cls, start, end, bounds, *, zoom=DEFAULT_ZOOM):
        """The drag sizes the source circle. Keep its close-up clear of it."""
        box = QRectF(start, end).normalized()
        source_radius = round(max(box.width(), box.height()) / 2)
        diameter = min(cls.MAX_DIAMETER, max(cls.MIN_DIAMETER,
                       2 * source_radius * zoom))
        centre = box.center()
        x = min(int(bounds.width()) - 1, max(0, round(centre.x())))
        y = min(int(bounds.height()) - 1, max(0, round(centre.y())))
        r = diameter // 2
        separation = r + r / zoom
        distance = separation + max(16, min(40, r // 2))

        # Try the sides first. A diagonal may fit when a side alone cannot.
        # The rim needs a little padding. A large lens may cross an edge,
        # in which case the existing Expand canvas cue offers to make room.
        w, h = bounds.width(), bounds.height()
        def fitted(value, length):
            pad = min(length / 2, r + 6)
            return min(length - pad, max(pad, value))

        def overflow(pos):
            left, top = pos
            return (max(0, 6 - left) + max(0, left + diameter + 6 - w)
                    + max(0, 6 - top) + max(0, top + diameter + 6 - h))

        candidates = []
        for dx, dy in ((1, 0), (-1, 0), (0, -1), (0, 1),
                       (1, -1), (1, 1), (-1, -1), (-1, 1)):
            cx = fitted(x + dx * distance, w)
            cy = fitted(y + dy * distance, h)
            length = math.hypot(cx - x, cy - y)
            if length >= separation + 10:
                # Shorten long diagonals, leaving a visible connecting line.
                scale = min(1, distance / length)
                # Keep the rim inside when the source is close to an edge.
                cx = fitted(x + scale * (cx - x), w)
                cy = fitted(y + scale * (cy - y), h)
            else:
                # Preserve the selected detail even on a cramped canvas.
                scale = distance / math.hypot(dx, dy)
                cx, cy = x + scale * dx, y + scale * dy
            pos = round(cx) - r, round(cy) - r
            candidates.append(pos)
            if not overflow(pos):
                break
        left, top = min(candidates, key=overflow)
        return left, top, diameter, diameter, x, y

    def geom(self):
        target = self.mapToScene(self.focus)
        return (*super().geom(), target.x(), target.y())

    def geom_moved(self, g, dx, dy):
        return g[0]+dx, g[1]+dy, g[2], g[3], g[4]+dx, g[5]+dy

    def set_geom(self, g):
        x, y, w, h, sx, sy = map(float, g)
        if not (self.MIN_DIAMETER <= w == h <= self.MAX_DIAMETER
                and all(math.isfinite(n) for n in (x, y, sx, sy))):
            raise ValueError("A magnifier needs a square box between 36 and 1200 px.")
        super().set_geom((x, y, w, h))
        self.prepareGeometryChange()
        self.focus = self.mapFromScene(QPointF(round(sx), round(sy)))
        self.update()

    def geom_dict(self):
        g = [_num(v) for v in self.geom()]
        return {"rect": g[:4], "source": g[4:]}

    def geom_from_dict(self, d):
        return (*d["rect"], *d["source"])

    def normalize(self, key, value):
        if key == "zoom":
            if type(value) is not int or value not in self.ZOOM_LEVELS:
                raise ValueError("Choose a whole magnification from 1× to 10×.")
            return value
        return super().normalize(key, value)

    def apply_props(self, props):
        if "zoom" in props:
            # Qt needs the old bounds before the source circle changes size.
            self.prepareGeometryChange()
        super().apply_props(props)

    def source_rect(self):
        r = self.rect.width() / (2 * self.props["zoom"])
        return QRectF(self.focus.x() - r, self.focus.y() - r, 2*r, 2*r)

    def boundingRect(self):
        pad = self._handle_size() + 2 + self.props["stroke_width"] / 2 + 2
        return self.rect.united(self.source_rect()).adjusted(-pad, -pad, pad, pad)

    def body_shape(self):
        path = QPainterPath()
        path.setFillRule(Qt.WindingFill)
        path.addEllipse(self.rect)
        path.addEllipse(self.source_rect())
        return path

    def handle_points(self):
        return [self.focus] + handle_points(self.rect)[1::2]

    def handle_cursor(self, handle):
        return Qt.CrossCursor if not handle else HANDLE_CURSORS[handle * 2 - 1]

    def drag_handle(self, handle, scene_pos):
        if handle == 0:
            self.set_geom((*self.geom()[:4], scene_pos.x(), scene_pos.y()))
        else:
            c = self.scene_rect().center()
            distance = scene_pos - c
            r = abs(distance.y() if handle % 2 else distance.x())
            r = min(self.MAX_DIAMETER // 2, max(self.MIN_DIAMETER // 2, round(r)))
            self.set_geom((c.x()-r, c.y()-r, r*2, r*2, *self.geom()[4:]))

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        # Dragging just the lens keeps the target pinned. A group moves intact.
        self._pin = (self.mapToScene(self.focus) if self._handle is None
                     and self.rect.contains(event.pos()) and len(self.scene().selectedItems()) == 1
                     else None)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self._pin is not None:
            self.prepareGeometryChange()
            self.focus = self.mapFromScene(self._pin)
            self.update()

    def paint(self, p, option, widget=None):
        scene = self.scene()
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(Qt.NoBrush)
        line = QLineF(self.focus, self.rect.center())
        source = self.source_rect()
        width = max(1, self.props["stroke_width"])
        colour = QColor(self.props["stroke_color"])
        # A thin contrast rim keeps both ends legible on dark and light pictures.
        rim = QColor("#172330" if colour.lightness() > 170 else "#ffffff")
        for ink, weight in ((rim, width + 3), (colour, width)):
            p.setPen(QPen(ink, weight, Qt.SolidLine, Qt.RoundCap))
            if line.length() > (source.width() + self.rect.width()) / 2:
                p.drawLine(line.pointAt(source.width() / (2*line.length())),
                           line.pointAt(1 - self.rect.width() / (2*line.length())))
            p.drawEllipse(source)
        if hasattr(scene, "detail_patch"):
            # A 150 px lens at 8× spans 18.75 picture pixels. Compose whole
            # pixels, then sample the exact centred fraction at display time.
            sample = self.mapRectToScene(source)
            pixels = QRectF(sample.toAlignedRect())
            patch = scene.detail_patch(pixels)
            clip = QPainterPath()
            clip.addEllipse(self.rect)
            p.save()
            p.setClipPath(clip, Qt.IntersectClip)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(self.rect, patch, sample.translated(-pixels.topLeft()))
            p.restore()
        for ink, weight in ((rim, width + 4), (colour, width)):
            p.setPen(QPen(ink, weight))
            p.drawEllipse(self.rect)
        p.restore()
        self.paint_selection(p)


class _TextEditor(QGraphicsTextItem):
    """The child that holds a text box's QTextDocument and edits it."""

    def __init__(self, box: "TextBoxItem"):
        super().__init__(box)
        self.box = box
        self.document().setDocumentMargin(0)
        self.setTextInteractionFlags(Qt.NoTextInteraction)
        self.setAcceptedMouseButtons(Qt.NoButton)

    def boundingRect(self) -> QRectF:
        """Qt clips the text to this rect. Letters that lean past their line
        (italics, scripts) may use the padding beside it, or a box closed
        around its words would cut them. While typing the rect stays tight:
        Qt draws the typing frame around it."""
        if self.box.is_editing:
            return super().boundingRect()
        pad = self.box.props["padding"]
        font = self.font()
        if font.italic():
            # A large italic j or f can overhang by more than the padding.
            # Allow an em for paint only. Qt's text shape, the box, and
            # the line layout still use their original widths.
            pad = max(pad, font.pixelSize())
        return super().boundingRect().adjusted(-pad, 0, pad, 0)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        # A color dialog or a window switch is not the end of an edit.
        if event.reason() not in (Qt.ActiveWindowFocusReason,
                                  Qt.PopupFocusReason):
            # Focus moving to a Properties control ends the edit but is not a
            # decision to discard: a blank new box stays for that control.
            self.box.end_edit(keep_blank=True)


class TextBoxItem(BaseItem):
    """A PowerPoint-style text box: its own text color, fill and border."""

    KIND = "text"
    LABEL = "Text"
    DEFAULTS = {
        "text": "", "text_color": "#000000", "fill_color": "#FFFFFF",
        "border_color": "#E53935", "border_width": 2,
        "font_family": "", "font_px": 24, "bold": False,
        "italic": False, "align": "left", "opacity": 1.0, "padding": 6,
    }
    COLOR_KEYS = ("text_color", "fill_color", "border_color")

    def __init__(self):
        # Resolve after QApplication exists; saved props are applied later
        # and retain public family names, including unavailable families.
        self.DEFAULTS["font_family"] = typefaces.text_family()
        super().__init__()
        self._editing = False
        self._edit_geom: tuple | None = None
        # Set by the view for a text box it has just placed and opened for
        # typing: the undo index right after its Add step. If typing ends with
        # nothing typed and nothing else done, the placement is taken back.
        self.discard_blank_at: int | None = None
        self.rect = QRectF(0, 0, 300, 44)
        self.editor = _TextEditor(self)
        self.editor.document().contentsChanged.connect(self._autofit)
        self._props_changed()

    @property
    def is_editing(self) -> bool:
        return self._editing

    def handle_rects(self) -> list[QRectF]:
        # The same rectangles drive painting, the hit area and handle_at.
        # While the caret is live, a click in this box edits the text.
        return [] if self._editing else super().handle_rects()

    def _props_changed(self) -> None:
        super()._props_changed()
        p, ed = self.props, self.editor
        font = QFont(p["font_family"])
        font.setPixelSize(max(1, int(p["font_px"])))
        font.setBold(p["bold"])
        font.setItalic(p["italic"])
        ed.setFont(font)
        ed.setDefaultTextColor(QColor(p["text_color"]))
        if not self._editing and ed.toPlainText() != p["text"]:
            ed.setPlainText(p["text"])
        self._apply_alignment()
        self._layout_editor()

    def _apply_alignment(self) -> None:
        align = ALIGNMENTS.get(self.props["align"], Qt.AlignLeft)
        doc = self.editor.document()
        opt = doc.defaultTextOption()
        opt.setAlignment(align)
        opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        doc.setDefaultTextOption(opt)
        # Every merge is a step in the text's own undo history (the one
        # Undo drives while typing), so merge only when a block differs.
        block = doc.begin()
        while block.isValid() and block.blockFormat().alignment() == align:
            block = block.next()
        if not block.isValid():
            return
        cursor = QTextCursor(doc)
        cursor.select(QTextCursor.Document)
        fmt = QTextBlockFormat()
        fmt.setAlignment(align)
        cursor.mergeBlockFormat(fmt)

    def _geometry_changed(self) -> None:
        self._layout_editor()

    def drag_handle(self, handle: int, scene_pos: QPointF) -> None:
        r = resized_rect(self.scene_rect(), handle, scene_pos)
        self.set_geom(r.getRect())
        x, y, w, h = self.geom()[:4]
        if handle in (0, 1, 2) and h > r.height():   # grew to fit: keep the bottom
            self.set_geom((x, r.bottom() - h, w, h))

    def _layout_editor(self) -> None:
        pad = self.props["padding"]
        self.editor.setPos(pad, pad)
        self.editor.setTextWidth(max(1.0, self.rect.width() - 2 * pad))
        self._autofit()

    def _autofit(self) -> None:
        """Grow (never shrink) the box so the text fits."""
        need = math.ceil(self.editor.document().size().height()
                         + 2 * self.props["padding"])
        if need > self.rect.height():
            self.prepareGeometryChange()
            self.rect.setHeight(need)
            self.update()

    def _lines(self) -> dict[int, QRectF]:
        """The lines as Qt laid them out: first character -> its place."""
        doc = self.editor.document()
        doc.size()                      # finishes a layout still under way
        lines, block = {}, doc.begin()
        while block.isValid():
            layout = block.layout()
            for i in range(layout.lineCount()):
                line = layout.lineAt(i)
                lines[block.position() + line.textStart()] = \
                    line.naturalTextRect().translated(layout.position())
            block = block.next()
        return lines

    def _fit_to_text(self) -> None:
        """Close the box around the words just typed. The lines break where
        they did and stay where they were on the picture, so aligned text
        keeps its anchor. The box never widens; a pointer's tip stays put."""
        g, before = self.geom(), self._lines()
        widest = max(before, key=lambda start: before[start].width())
        tight = math.ceil(before[widest].width()) + 2 * self.props["padding"]
        for width in (min(tight, g[2]), g[2]):
            # From a height of 1, _autofit grows to exactly the text's own.
            self.set_geom((*g[:2], width, 1, *g[4:]))
            after = self._lines()
            if after.keys() == before.keys():
                break                   # else a line moved: keep the width
        shift = round(before[widest].left() - after[widest].left())
        self.set_geom((g[0] + shift, *self.geom()[1:]))

    def reached_at(self, point: QPointF) -> bool:
        """Whether a press at this scene point takes the box, its pointer or
        a handle, counting the handles that are only away while typing."""
        local = self.mapFromScene(point)
        handles = super().handle_rects() if self.isSelected() else ()
        return (self.body_shape().contains(local)
                or any(r.contains(local) for r in handles))

    def _stroke_margin(self) -> float:
        return float(self.props["border_width"])

    def paint(self, p: QPainter, option, widget=None):
        r, pr = self.rect, self.props
        fill = QColor(pr["fill_color"])
        if fill.alpha():
            p.fillRect(r, fill)
        bw, bc = float(pr["border_width"]), QColor(pr["border_color"])
        if bw > 0 and bc.alpha():
            p.setPen(_pen(bc, bw))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r.adjusted(bw / 2, bw / 2, -bw / 2, -bw / 2))
        self.paint_selection(p)

    # -- editing ----------------------------------------------------------
    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.start_edit(event.pos())
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def start_edit(self, local_pos: QPointF | None = None) -> None:
        if self._editing:
            return
        sc = self.scene()
        if sc is not None and hasattr(sc, "end_text_edit"):
            sc.end_text_edit()
        self.editor.prepareGeometryChange()     # its rect follows _editing
        self._editing = True
        self.update()
        self._edit_geom = self.geom()
        ed = self.editor
        ed.setTextInteractionFlags(Qt.TextEditorInteraction)
        ed.setAcceptedMouseButtons(Qt.AllButtons)
        # The editor child takes the hover events over the text, so the
        # I-beam is set on it (the view shows the topmost item's cursor).
        ed.setCursor(Qt.IBeamCursor)
        ed.setFocus(Qt.MouseFocusReason)
        # Undo while typing covers this edit only (character level).
        ed.document().clearUndoRedoStacks()
        cursor = ed.textCursor()
        if local_pos is not None:
            hit = ed.document().documentLayout().hitTest(
                ed.mapFromParent(local_pos), Qt.FuzzyHit)
            cursor.setPosition(max(0, hit))
        else:
            cursor.movePosition(QTextCursor.End)
        ed.setTextCursor(cursor)
        if sc is not None and hasattr(sc, "editing_item"):
            sc.editing_item = self

    def end_edit(self, push: bool = True, keep_blank: bool = False,
                 fit: bool = False) -> None:
        """Leave edit mode; push ONE undoable text change if it changed
        (push=False keeps the text without an undo step -- used from inside
        an undo command, where pushing would corrupt the stack). A text box
        just placed and left blank is taken back, unless keep_blank. With
        fit (the person finished typing), changed words also close the box
        around themselves, in the same undo step."""
        if not self._editing:
            return
        self.editor.prepareGeometryChange()     # its rect follows _editing
        self._editing = False
        self.update()
        ed = self.editor
        ed.setTextInteractionFlags(Qt.NoTextInteraction)
        ed.setAcceptedMouseButtons(Qt.NoButton)
        ed.unsetCursor()
        cursor = ed.textCursor()
        cursor.clearSelection()
        ed.setTextCursor(cursor)
        if ed.hasFocus():
            ed.clearFocus()
        sc = self.scene()
        if sc is not None and getattr(sc, "editing_item", None) is self:
            sc.editing_item = None
        new = ed.toPlainText()
        pending, self.discard_blank_at = self.discard_blank_at, None
        if (push and not keep_blank and pending is not None and not new
                and sc is not None and sc.discard_empty_placement(self, pending)):
            return
        if new != self.props["text"]:
            if push and sc is not None and hasattr(sc, "commit_text_edit"):
                if fit and new.strip():
                    drawn = self.geom()
                    try:
                        self._fit_to_text()
                    except Exception:
                        # Fitting is optional. Undo a partial resize, keeping
                        # any height gained while typing and the pointer tip.
                        if self.geom() != drawn:
                            self.set_geom(drawn)
                sc.commit_text_edit(self, new, self._edit_geom)
            else:
                self.props["text"] = new
        elif (push and sc is not None and self._edit_geom is not None
              and self.geom() != self._edit_geom
              and hasattr(sc, "commit_geometry")):
            # Same text, but grow-only autofit made the box taller while
            # typing: one undo step so Ctrl+Z restores the height.
            sc.commit_geometry({self: self._edit_geom})


class CalloutItem(TextBoxItem):
    """A speech bubble: a text box (the same text, font, colors and editing)
    drawn as a rounded box joined to a pointer whose tip is a ninth handle.
    The box and the pointer are one outline, filled and stroked once."""

    KIND = "callout"
    LABEL = "Callout"
    _tip: QPointF | None = None    # local to pos(); None = the default spot

    def tip_local(self) -> QPointF:
        """The pointer's tip in local coordinates: where it was put, else
        below and to the left of the box."""
        if self._tip is not None:
            return QPointF(self._tip)
        r = self.rect
        return QPointF(round(r.width() * 0.15) - 16, r.height() + 40)

    # -- geometry ---------------------------------------------------------
    def geom(self) -> tuple:
        p = self.pos()
        t = self.mapToScene(self.tip_local())
        return (p.x() + self.rect.x(), p.y() + self.rect.y(),
                self.rect.width(), self.rect.height(), t.x(), t.y())

    def geom_moved(self, g, dx: float, dy: float) -> tuple:
        return (g[0] + dx, g[1] + dy, g[2], g[3], g[4] + dx, g[5] + dy)

    def set_geom(self, g) -> None:
        """(x, y, w, h) sets the box and keeps a placed tip where it is on
        the picture; (x, y, w, h, tx, ty) sets the tip too."""
        g = [float(v) for v in g]
        keep = QPointF(g[4], g[5]) if len(g) >= 6 else (
            self.mapToScene(self._tip) if self._tip is not None else None)
        super().set_geom(g[:4])
        if keep is not None:
            self.prepareGeometryChange()
            self._tip = self.mapFromScene(QPointF(round(keep.x()),
                                                  round(keep.y())))
            self.update()

    def geom_dict(self) -> dict:
        g = self.geom()
        return {"rect": [_num(v) for v in g[:4]],
                "tip": [_num(g[4]), _num(g[5])]}

    def geom_from_dict(self, d: dict) -> tuple:
        if "tip" in d:
            return (*d["rect"], *d["tip"])
        return tuple(d["rect"])

    # -- the tip handle ---------------------------------------------------
    def handle_points(self) -> list[QPointF]:
        return handle_points(self.rect) + [self.tip_local()]

    def handle_cursor(self, handle: int):
        return Qt.CrossCursor if handle == 8 else HANDLE_CURSORS[handle]

    def drag_handle(self, handle: int, scene_pos: QPointF) -> None:
        if handle != 8:
            super().drag_handle(handle, scene_pos)
            return
        self.prepareGeometryChange()
        self._tip = self.mapFromScene(QPointF(round(scene_pos.x()),
                                              round(scene_pos.y())))
        self.update()

    # -- the outline ------------------------------------------------------
    def bubble_path(self) -> QPainterPath:
        """The rounded box united with the pointer (one path, no seam). The
        pointer runs from the box's middle to the tip, so it leaves the box
        on whichever side the tip is."""
        r = self.rect
        radius = max(0.0, min(10.0, r.width() / 4, r.height() / 4))
        path = QPainterPath()
        path.addRoundedRect(r, radius, radius)
        tip = self.tip_local()
        if r.contains(tip):
            return path
        c = r.center()
        line = QLineF(c, tip)
        length = line.length()
        half = max(6.0, min(18.0, min(r.width(), r.height()) * 0.25))
        ux, uy = line.dx() / length, line.dy() / length
        pointer = QPainterPath()
        pointer.addPolygon(QPolygonF([
            QPointF(c.x() - uy * half, c.y() + ux * half), QPointF(tip),
            QPointF(c.x() + uy * half, c.y() - ux * half)]))
        pointer.closeSubpath()
        return path.united(pointer).simplified()

    def boundingRect(self) -> QRectF:
        m = self._handle_size() + self._stroke_margin() + 2
        r, t = self.rect, self.tip_local()       # (a point rect would not unite)
        box = QRectF(QPointF(min(r.left(), t.x()), min(r.top(), t.y())),
                     QPointF(max(r.right(), t.x()), max(r.bottom(), t.y())))
        return box.adjusted(-m, -m, m, m)

    def body_shape(self) -> QPainterPath:
        return self.bubble_path()

    def paint(self, p: QPainter, option, widget=None):
        pr = self.props
        fill = QColor(pr["fill_color"])
        bw, bc = float(pr["border_width"]), QColor(pr["border_color"])
        p.setPen(_pen(bc, bw) if bw > 0 and bc.alpha() else Qt.NoPen)
        p.setBrush(fill if fill.alpha() else Qt.NoBrush)
        p.drawPath(self.bubble_path())
        self.paint_selection(p)


class _ShapeItem(BaseItem):
    DEFAULTS = {"stroke_color": "#E53935", "stroke_width": 3,
                "fill_color": "#00FFFFFF", "opacity": 1.0,
                "line_style": "solid"}
    COLOR_KEYS = ("stroke_color", "fill_color")
    ALIASES = {"border_color": "stroke_color", "border_width": "stroke_width"}
    CHOICES = {"line_style": LINE_STYLES}

    def _stroke_margin(self) -> float:
        return float(self.props["stroke_width"])

    def canvas_bounds(self):
        # Shapes inset their stroke by half its width when painting.
        return self.scene_rect()

    def _draw(self, p: QPainter, r: QRectF) -> None:
        raise NotImplementedError

    def paint(self, p: QPainter, option, widget=None):
        sw, sc = float(self.props["stroke_width"]), \
            QColor(self.props["stroke_color"])
        fill = QColor(self.props["fill_color"])
        inset = sw / 2 if sw > 0 else 0
        r = self.rect.adjusted(inset, inset, -inset, -inset)
        p.setPen(Qt.NoPen)
        if r.isEmpty() and sw > 0 and sc.alpha():
            p.setBrush(sc)
            self._draw(p, self.rect)
        else:
            p.setBrush(fill if fill.alpha() else Qt.NoBrush)
            self._draw(p, self.rect if r.isEmpty() else r)
            if sw > 0 and sc.alpha():
                self._paint_outline(p, r, sw, sc)
        self.paint_selection(p)

    def _paint_outline(self, p, r, w, color):
        style = self.props["line_style"]
        nominal = rhythm(style, w)
        pen = QPen(color, w, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin)
        pen.setMiterLimit(2)
        p.setBrush(Qt.NoBrush)
        p.setPen(pen)
        if self.KIND == "rect":
            if not nominal:
                p.drawRect(r)
                return
            ink = QPainterPath()
            ink.setFillRule(Qt.WindingFill)
            for a, b in intervals(r.width(), nominal, style):
                for y in (r.top(), r.bottom()):
                    ink.addRect(QRectF(r.left() + a, y - w / 2, b - a, w))
            for a, b in intervals(r.height(), nominal, style):
                for x in (r.left(), r.right()):
                    ink.addRect(QRectF(x - w / 2, r.top() + a, w, b - a))
            for x in (r.left(), r.right()):
                for y in (r.top(), r.bottom()):
                    ink.addRect(QRectF(x - w / 2, y - w / 2, w, w))
            p.fillPath(ink, color)
        else:
            path = QPainterPath()
            path.addEllipse(r)
            cycle, _ = fit_cycle(path.length(), nominal, style)
            if cycle:
                pen.setDashPattern([v / w for v in cycle])
                pen.setDashOffset(cycle[0] / (2 * w))
                p.setPen(pen)
            p.drawPath(path)


class RectItem(_ShapeItem):
    KIND = "rect"
    LABEL = "Rectangle"

    def _draw(self, p, r):
        p.drawRect(r)


class EllipseItem(_ShapeItem):
    KIND = "ellipse"
    LABEL = "Ellipse"

    def _draw(self, p, r):
        p.drawEllipse(r)

    def body_shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addEllipse(self.rect)
        return path


class HighlightItem(BaseItem):
    """A translucent marker band, multiplied so the text under it reads."""

    KIND = "highlight"
    LABEL = "Highlight"
    DEFAULTS = {"fill_color": "#73FFFF00", "opacity": 1.0}
    COLOR_KEYS = ("fill_color",)

    def normalize(self, key: str, value):
        """The band's alpha stays fixed: a new fill changes its hue only."""
        value = super().normalize(key, value)
        if key == "fill_color":
            c = QColor(value)
            c.setAlpha(HIGHLIGHT_ALPHA)
            value = color_hex(c)
        return value

    def hides_below(self) -> bool:
        return False                      # what is under it reads through

    def paint(self, p: QPainter, option, widget=None):
        p.save()
        p.setCompositionMode(QPainter.CompositionMode_Multiply)
        p.fillRect(self.rect, QColor(self.props["fill_color"]))
        p.restore()
        self.paint_selection(p)


HEAD_KINDS = ("filled", "open", "none", "bar")
HEAD_SIZES = {"small": 0.75, "medium": 1.0, "large": 1.5}


def head_geometry(length, w, head, size="medium", both=False):
    """A tip at the origin facing +x: (depth, shaft trim, solid ink).

    All arrow consumers share this clamped construction, including the
    open fork's inner apex and the Bar's inward face.
    """
    tip = QPainterPath()
    if w <= 0 or length < 1e-6 or head == "none":
        return 0.0, 0.0, tip
    scale = HEAD_SIZES[size]
    limit = length / (2 if both else 1)
    depth = min(4 * w * scale
                * (1.5 if head == "open" else 1), limit)
    half_angle = math.radians(22.5)
    half_base = depth * math.tan(half_angle)
    trim = depth
    if head in ("filled", "open"):
        vertices = [(0, 0), (-depth, half_base)]
        if head == "open":
            thickness = min(0.75 * w, 0.70 * depth * math.sin(half_angle))
            notch = thickness / math.sin(half_angle)
            inside = (depth - notch) * math.tan(half_angle)
            vertices.extend([(-depth, inside), (-notch, 0), (-depth, -inside)])
            trim = min(depth, w / (2 * math.tan(half_angle)))
        vertices.append((-depth, -half_base))
        tip.addPolygon(QPolygonF([QPointF(*v) for v in vertices]))
        tip.closeSubpath()
    elif head == "bar":
        depth = trim = min(w, limit)
        span = min(4 * w * scale, 2 * limit)
        tip.addRect(QRectF(-trim, -span / 2, trim, span))
    return depth, trim, tip


def arrow_ink(length, w, style, head, size="medium", both=False):
    """Candidate A ink on the local +x axis; paint colour/alpha once."""
    ink = QPainterPath()
    if w <= 0 or length < 1e-6:
        return ink
    _, trim, tip = head_geometry(length, w, head, size, both)
    start = trim if both else 0
    for x1, x2 in intervals(length - trim - start, rhythm(style, w), style):
        ink.addRect(QRectF(start + x1, -w / 2, x2 - x1, w))
    ink = ink.united(QTransform.fromTranslate(length, 0).map(tip))
    if both:
        ink = ink.united(QTransform.fromScale(-1, 1).map(tip))
    return ink


class ArrowItem(BaseItem):
    """A line with a head at p2 (and at p1 too with both_ends); two endpoint
    handles. The head is filled, open, none or a bar, in three sizes
    scaled from the line width."""

    KIND = "arrow"
    LABEL = "Arrow"
    DEFAULTS = {"stroke_color": "#E53935", "stroke_width": 4, "opacity": 1.0,
                "head": "filled", "head_size": "medium", "both_ends": False,
                "line_style": "solid"}
    COLOR_KEYS = ("stroke_color",)
    ALIASES = {"border_color": "stroke_color", "border_width": "stroke_width"}
    CHOICES = {"head": HEAD_KINDS, "head_size": tuple(HEAD_SIZES),
               "line_style": LINE_STYLES}
    SHOW_FRAME = False

    def __init__(self):
        super().__init__()
        self.p1 = QPointF(0, 0)
        self.p2 = QPointF(100, 0)

    def geom(self) -> tuple:
        a, b = self.mapToScene(self.p1), self.mapToScene(self.p2)
        return (a.x(), a.y(), b.x(), b.y())

    def geom_moved(self, g, dx: float, dy: float) -> tuple:
        return (g[0] + dx, g[1] + dy, g[2] + dx, g[3] + dy)

    def set_geom(self, g) -> None:
        x1, y1, x2, y2 = (float(v) for v in g)
        self.prepareGeometryChange()
        self.setPos(x1, y1)
        self.p1 = QPointF(0, 0)
        self.p2 = QPointF(x2 - x1, y2 - y1)
        self.update()

    def scene_rect(self) -> QRectF:
        x1, y1, x2, y2 = self.geom()
        return QRectF(QPointF(x1, y1), QPointF(x2, y2)).normalized()

    def geom_dict(self) -> dict:
        x1, y1, x2, y2 = self.geom()
        return {"p1": [_num(x1), _num(y1)], "p2": [_num(x2), _num(y2)]}

    def geom_from_dict(self, d: dict) -> tuple:
        return (*d["p1"], *d["p2"])

    def handle_points(self) -> list[QPointF]:
        return [QPointF(self.p1), QPointF(self.p2)]

    def handle_cursor(self, handle: int):
        return Qt.CrossCursor

    def drag_handle(self, handle: int, scene_pos: QPointF) -> None:
        x1, y1, x2, y2 = self.geom()
        x, y = round(scene_pos.x()), round(scene_pos.y())
        g = (x, y, x2, y2) if handle == 0 else (x1, y1, x, y)
        if math.hypot(g[2] - g[0], g[3] - g[1]) >= MIN_SIZE:
            self.set_geom(g)

    def to_dict(self) -> dict:
        d = super().to_dict()
        if self.props["head"] == "bar":
            d.update(head="none", terminal="bar")
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "ArrowItem":
        # Only this exact neutral pair is the v1 Bar extension. All other
        # values follow the ordinary choice validation and legacy defaults.
        if d.get("head") == "none" and d.get("terminal") == "bar":
            d = dict(d, head="bar")
        return super().from_dict(d)

    def _head_geometry(self):
        return head_geometry(QLineF(self.p1, self.p2).length(),
                             float(self.props["stroke_width"]),
                             self.props["head"], self.props["head_size"],
                             bool(self.props["both_ends"]))

    def _head_len(self) -> float:
        """Final depth, after size, open-wing scaling and short-span clamp."""
        return self._head_geometry()[0]

    def _axis(self) -> QTransform:
        line = QLineF(self.p1, self.p2)
        transform = QTransform()
        transform.translate(self.p1.x(), self.p1.y())
        transform.rotate(math.degrees(math.atan2(line.dy(), line.dx())))
        return transform

    def _heads(self) -> tuple[QPointF, QPointF, list[QPainterPath]]:
        """Exposed shaft endpoints and oriented solid head paths."""
        length = QLineF(self.p1, self.p2).length()
        _, trim, tip = self._head_geometry()
        if tip.isEmpty():
            return QPointF(self.p1), QPointF(self.p2), []
        axis = self._axis()
        both = bool(self.props["both_ends"])
        heads = [axis.map(QTransform.fromTranslate(length, 0).map(tip))]
        if both:
            heads.append(axis.map(QTransform.fromScale(-1, 1).map(tip)))
        return (axis.map(QPointF(trim if both else 0, 0)),
                axis.map(QPointF(length - trim, 0)), heads)

    def canvas_bounds(self):
        # A solid shaft bounds every dash pattern in constant time. Exclude
        # the click target and keep the tip's extra width only where it lies.
        ink = arrow_ink(QLineF(self.p1, self.p2).length(),
                        float(self.props["stroke_width"]), "solid", self.props["head"],
                        self.props["head_size"], bool(self.props["both_ends"]))
        return self.mapToScene(self._axis().map(ink)).boundingRect()

    def _stroke_margin(self) -> float:
        line = QRectF(self.p1, self.p2).normalized()
        margin = max(10.0, float(self.props["stroke_width"]) + 6) / 2
        for head in self._heads()[2]:
            r = head.boundingRect()
            margin = max(margin, line.left() - r.left(), r.right() - line.right(),
                         line.top() - r.top(), r.bottom() - line.bottom())
        return margin

    def boundingRect(self) -> QRectF:
        m = self._handle_size() + self._stroke_margin() + 2
        return QRectF(self.p1, self.p2).normalized().adjusted(-m, -m, m, m)

    def body_shape(self) -> QPainterPath:
        # Keep the generous continuous shaft target, even across dash gaps.
        path = QPainterPath(self.p1)
        path.lineTo(self.p2)
        stroker = QPainterPathStroker()
        stroker.setWidth(max(10.0, float(self.props["stroke_width"]) + 6))
        out = stroker.createStroke(path)
        for head in self._heads()[2]:
            out = out.united(head)
        return out

    def line_shape(self) -> QPainterPath:
        return self.shape()               # the shaft, the head, both handles

    def paint(self, p: QPainter, option, widget=None):
        color = QColor(self.props["stroke_color"])
        if color.alpha():
            ink = arrow_ink(QLineF(self.p1, self.p2).length(),
                            float(self.props["stroke_width"]),
                            self.props["line_style"], self.props["head"],
                            self.props["head_size"], bool(self.props["both_ends"]))
            p.fillPath(self._axis().map(ink), color)
        self.paint_selection(p)


class PenItem(BaseItem):
    """A freehand stroke. Its points are kept local to pos() (the bounding
    box's top-left, snapped to a whole pixel); `rect` is their bounding box,
    so the frame, the 8 handles and geom() -> (x, y, w, h) work as for a
    rect. Resizing scales the points inside the box; moving moves them."""

    KIND = "pen"
    LABEL = "Pen stroke"
    DEFAULTS = {"stroke_color": "#E53935", "stroke_width": 4, "opacity": 1.0,
                "line_style": "solid"}
    COLOR_KEYS = ("stroke_color",)
    ALIASES = {"border_color": "stroke_color", "border_width": "stroke_width"}
    CHOICES = {"line_style": LINE_STYLES}

    def __init__(self):
        super().__init__()
        self.points: list[QPointF] = []
        self.rect = QRectF()

    # -- points -----------------------------------------------------------
    def scene_points(self) -> list[QPointF]:
        o = self.pos()
        return [QPointF(o.x() + p.x(), o.y() + p.y()) for p in self.points]

    def set_points(self, pts) -> None:
        """Replace the stroke with `pts` (scene px: QPointF or [x, y])."""
        pts = [QPointF(p) if isinstance(p, QPointF)
               else QPointF(float(p[0]), float(p[1])) for p in pts]
        self.prepareGeometryChange()
        if not pts:
            self.points, self.rect = [], QRectF()
            self.update()
            return
        self.setPos(min(p.x() for p in pts), min(p.y() for p in pts))
        o = self.pos()                     # snapped to a whole pixel
        self.points = [QPointF(p.x() - o.x(), p.y() - o.y()) for p in pts]
        self._fit_rect()
        self.update()

    def add_point(self, p: QPointF) -> None:
        """Extend the stroke being drawn (points closer than 1 px are
        dropped)."""
        pts = self.scene_points()
        if pts and QLineF(pts[-1], p).length() < 1.0:
            return
        self.set_points(pts + [QPointF(p)])

    def _fit_rect(self) -> None:
        xs = [p.x() for p in self.points]
        ys = [p.y() for p in self.points]
        self.rect = QRectF(min(xs), min(ys), max(xs) - min(xs),
                           max(ys) - min(ys))

    # -- geometry ---------------------------------------------------------
    def set_geom(self, g) -> None:
        """Map the stroke onto the box (x, y, w, h): a move when the size is
        the same, a scale inside the box when it differs. An axis with no
        extent (a straight stroke) only moves along it."""
        if not self.points:
            return
        x, y, w, h = (float(v) for v in g)
        sx, sy, sw, sh = self.geom()
        fx = w / sw if sw > 1e-9 else 0.0
        fy = h / sh if sh > 1e-9 else 0.0
        self.set_points([QPointF(x + (p.x() - sx) * fx, y + (p.y() - sy) * fy)
                         for p in self.scene_points()])

    def geom_dict(self) -> dict:
        return {"points": [[_num(p.x()), _num(p.y())]
                           for p in self.scene_points()]}

    @classmethod
    def from_dict(cls, d: dict) -> "PenItem":
        item = cls()
        item.apply_props({k: d[k] for k in cls.DEFAULTS if k in d})
        pts = d["points"]
        if not isinstance(pts, list) or not pts:
            raise ValueError("a pen stroke needs points")
        item.set_points(pts)
        item.setZValue(float(d.get("z", 0)))
        return item

    # -- painting ---------------------------------------------------------
    def path(self) -> QPainterPath:
        """A smooth path through the points: quadratic segments from
        midpoint to midpoint, each bent at a recorded point."""
        pts = self.points
        path = QPainterPath()
        if not pts:
            return path
        path.moveTo(pts[0])
        if len(pts) == 1:
            path.lineTo(pts[0])
            return path
        for a, b in zip(pts[1:-1], pts[2:]):
            path.quadTo(a, QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2))
        path.lineTo(pts[-1])
        return path

    def _stroke_margin(self) -> float:
        return float(self.props["stroke_width"]) / 2 + 1

    def line_shape(self) -> QPainterPath:
        """The stroke alone, without the box a selected stroke drags by."""
        stroker = QPainterPathStroker()
        stroker.setWidth(max(10.0, float(self.props["stroke_width"]) + 6))
        stroker.setCapStyle(Qt.RoundCap)
        stroker.setJoinStyle(Qt.RoundJoin)
        return stroker.createStroke(self.path())

    def body_shape(self) -> QPainterPath:
        out = self.line_shape()
        if self.isSelected():               # a selected stroke drags by its box
            out.addRect(self.rect)
        return out

    def paint(self, p: QPainter, option, widget=None):
        color = QColor(self.props["stroke_color"])
        width = float(self.props["stroke_width"])
        if width > 0 and color.alpha() and self.points:
            pen = styled_pen(color, width, self.props["line_style"])
            if self.props["line_style"] == "solid":
                pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(self.path())
        self.paint_selection(p)


ITEM_TYPES: dict[str, type[BaseItem]] = {
    cls.KIND: cls for cls in (TextBoxItem, CalloutItem, RectItem,
                              EllipseItem, ArrowItem, HighlightItem, PenItem, MagnifyItem)}


def item_from_dict(d: dict) -> BaseItem:
    """Rebuild an item; raises KeyError for an unknown type."""
    return ITEM_TYPES[d["type"]].from_dict(d)
