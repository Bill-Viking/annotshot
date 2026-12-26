"""The Annotshot document: a QGraphicsScene holding the captured image (painted
as the background) and the annotation items, with undoable operations,
PNG rendering and the .annotshot project file (a zip of project.json +
base.png).
"""
from __future__ import annotations

import io
import json
import os
import stat
import sys
import tempfile
import uuid
import warnings
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import (QBuffer, QIODevice, QMargins, QPointF, QRect, QRectF, Qt,
                            Signal)
from PySide6.QtGui import QColor, QImage, QPainter, QUndoStack
from PySide6.QtWidgets import QGraphicsScene

from .annotation_clipboard import build_items
from .commands import (AddItems, ChangeProps, Crop, MoveResize, Reframe, RemoveItems,
                       ZOrder)
from . import theme
from .items import DUPLICATE_OFFSET, HANDLE_VIEW_PX, BaseItem, item_from_dict

if TYPE_CHECKING:
    from .recent import WriteOutcome

FORMAT = "annotshot"
LEGACY_FORMATS = ("snagup",)       # files saved before the rename (same zip)
FORMAT_VERSION = 1
CANVAS_COLOR = QColor("#E9EDF2")    # Light's quiet grey around the picture
# (the surround follows the theme: theme.color("canvas"))
MAX_CANVAS_SIDE = 16_384
MAX_CANVAS_PIXELS = 40_000_000


def blank_image(w: int = 1280, h: int = 720) -> QImage:
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor("#FFFFFF"))
    return img


def _is_move(item, a: tuple, b: tuple) -> bool:
    """True when geometry b is geometry a translated (no resize)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    moved = item.geom_moved(a, dx, dy)
    return len(moved) == len(b) and all(abs(m - v) < 1e-9
                                        for m, v in zip(moved, b))


def encode_project(meta_json: str, base: QImage) -> bytes:
    """Finish the archive before any destination is touched; worker-safe."""
    png = png_bytes(base)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        z.writestr("project.json", meta_json,
                   compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("base.png", png)
    return stream.getvalue()


def write_project(path, meta_json: str, base: QImage):
    """Ordinary saves use a sibling temporary; Recent supplies a pinned sink.

    Both roads encode the same archive, and an encoder failure touches no
    destination. No scene object is touched on the worker thread.
    """
    data = encode_project(meta_json, base)
    if callable(getattr(path, 'write_encoded', None)):
        return path.write_encoded(data)
    path = str(path)
    tmp = None
    try:
        folder, name = os.path.split(os.path.abspath(path))
        short = name.encode("utf-8")[:200].decode("utf-8", "ignore")
        # ASSUMES: a sibling called <destination>.tmp may belong to someone
        # else, including a link. Only this exclusively created file is ours.
        fd, tmp = tempfile.mkstemp(prefix="." + short + ".", suffix=".tmp",
                                   dir=folder)
        with os.fdopen(fd, "wb") as output:
            if output.write(data) != len(data):
                raise OSError("the editable file write was incomplete")
        # ASSUMES: mkstemp makes a private (0600) file. The file put in place
        # keeps the bits its owner set; a new one gets what any new file gets.
        # Only «nothing there» earns a new file's bits: any other error
        # reading them stops the save, so a private file is never widened.
        try:
            mode = stat.S_IMODE(os.stat(path).st_mode)
        except FileNotFoundError:      # no file yet, or a dangling link
            mode = _NEW_FILE_MODE
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if tmp is not None:
            # ASSUMES: a read-only file can be removed. False on Windows, and
            # a read-only destination has just given this file its bits.
            try:
                os.chmod(tmp, stat.S_IREAD | stat.S_IWRITE)
            except OSError:
                pass
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise


def _new_file_mode() -> int:
    """The permission bits a newly created file gets here (0666 less the
    process's umask)."""
    if sys.platform == "win32":
        return 0o666
    mask = os.umask(0)
    os.umask(mask)
    return 0o666 & ~mask


# Read once at import, on the main thread: os.umask can only be read by
# setting it, process-wide, and write_project also runs on a worker thread.
_NEW_FILE_MODE = _new_file_mode()


def png_bytes(img: QImage) -> bytes:
    buf = QBuffer()
    if not buf.open(QIODevice.WriteOnly):
        raise OSError("the picture encoding buffer could not be opened")
    try:
        if not img.save(buf, "PNG"):
            raise OSError("the picture could not be encoded as PNG")
        data = bytes(buf.data())
        if not data:
            raise OSError("the encoded PNG is empty")
        return data
    finally:
        buf.close()


class UndoStack(QUndoStack):
    """A QUndoStack that also remembers the step last exported (Copy image
    or Save… as a picture): the picture is out, so that state counts as saved
    too."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.exported_index: int | None = None

    def mark_exported(self) -> None:
        self.exported_index = self.index()

    def needs_save(self) -> bool:
        """True when replacing or closing the document should ask: the
        current step is neither the saved one nor the exported one."""
        return not (self.isClean() or self.index() == self.exported_index)

    def push(self, cmd) -> None:
        before = self.index()
        if self.exported_index is not None and before < self.exported_index:
            self.exported_index = None      # the exported steps get discarded
        super().push(cmd)
        if self.index() == before and before == self.exported_index:
            self.exported_index = None      # merged into the exported step


class Document(QGraphicsScene):
    """The scene IS the model: 1 scene unit = 1 pixel of `base`."""

    # The text box now being edited, or None when the edit ends.
    editingChanged = Signal(object)

    def __init__(self, base: QImage | None = None, parent=None):
        super().__init__(parent)
        self.undo_stack = UndoStack(self)
        self.rendering = False
        self.handle_size = HANDLE_VIEW_PX
        # Who this document is to a copied snapshot, and how many times each
        # snapshot has been pasted here (so repeated pastes cascade).
        self.ident = uuid.uuid4().hex
        self.paste_steps: dict[bytes, int] = {}
        self._editing_item = None
        self.path: str | None = None
        # The autosave's bookkeeping: every change to the stack (a push, an
        # undo, a redo, a merge) counts one; `written` is the count the
        # last write done (-1 after a failed one).
        self.changes = 0
        self.written = 0
        self.last_write: WriteOutcome | None = None
        self.base = QImage()
        # The start-up blank (no capture, no file): the view shows a hint
        # instead of a white page. Any capture or open makes a new Document
        # from a real picture; the first edit clears it.
        self.is_placeholder = base is None or base.isNull()
        self.set_base(blank_image() if self.is_placeholder else base)
        self.undo_stack.indexChanged.connect(self._edited)

    def _edited(self, *_) -> None:
        self.changes += 1
        if self.is_placeholder:
            self.is_placeholder = False
            self.update()

    # -- base image -------------------------------------------------------
    def set_base(self, img: QImage) -> None:
        img = img.convertToFormat(QImage.Format_RGB32)
        img.setDevicePixelRatio(1.0)
        self.base = img
        self.setSceneRect(QRectF(img.rect()))
        self.update()

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        if not self.rendering:  # leave preview margins in their chosen colour
            painter.fillRect(rect, theme.color("canvas"))
        if self.rendering or not self.is_placeholder:  # the export: white
            painter.drawImage(QPointF(0, 0), self.base)

    def detail_patch(self, source: QRectF) -> QImage:
        """Render just the visible detail, including marks covering the base.

        Never re-enter the painting scene. Qt can skip an already painted
        cover on a second render, exposing the original underneath it.
        Compose overlapping marks in a separate scene without any lenses.
        """
        patch = QImage(source.size().toSize(), QImage.Format_RGB32)
        patch.fill(Qt.white)
        visible = source.intersected(self.sceneRect())
        if visible.isEmpty() or patch.isNull():
            return patch
        detail = QGraphicsScene()
        detail.rendering = True
        detail.setSceneRect(visible)
        # A spatial query during a Qt paint can omit already visited items.
        # Enumerate the stack and intersect its bounds ourselves.
        for item in self.annotation_items():
            if item.KIND != "magnify" and visible.intersects(item.sceneBoundingRect()):
                detail.addItem(item.clone())
        with QPainter(patch) as painter:
            painter.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            target = visible.translated(-source.topLeft())
            painter.drawImage(target, self.base, visible)
            detail.render(painter, target, visible, Qt.IgnoreAspectRatio)
        detail.clear()
        return patch

    # -- item queries -----------------------------------------------------
    def annotation_items(self) -> list[BaseItem]:
        """Every annotation item, bottom to top."""
        # Qt also knows the stacking order for equal z values. Sorting its
        # default top-first list by z would reverse ties in a lens or save.
        return [i for i in self.items(Qt.AscendingOrder) if isinstance(i, BaseItem)]

    def selected(self) -> list[BaseItem]:
        items = [i for i in self.selectedItems() if isinstance(i, BaseItem)]
        if len(items) < 2:
            return items
        # selectedItems() has no defined order. Older files can have tied
        # layers, so use the same stacking order as rendering and saving.
        if len({item.zValue() for item in items}) != len(items):
            return [item for item in self.annotation_items() if item.isSelected()]
        return sorted(items, key=lambda item: item.zValue())

    def next_z(self) -> float:
        items = self.annotation_items()
        return items[-1].zValue() + 1 if items else 1.0

    def select_only(self, items) -> None:
        self.clearSelection()
        for item in items:
            item.setSelected(True)

    # -- text editing -----------------------------------------------------
    @property
    def editing_item(self):
        return self._editing_item

    @editing_item.setter
    def editing_item(self, item) -> None:
        if item is not self._editing_item:
            self._editing_item = item
            self.editingChanged.emit(item)

    def is_editing(self) -> bool:
        return self.editing_item is not None

    def end_text_edit(self, push: bool = True, fit: bool = False) -> None:
        """`fit` is for the person's own ways to finish typing: the box then
        closes around its words. Everything else keeps the drawn size."""
        if self.editing_item is not None:
            self.editing_item.end_edit(push, fit=fit)

    def commit_text_edit(self, item, text: str, geom_before) -> None:
        self.undo_stack.push(ChangeProps(
            [(item, {"text": text})], "Edit text",
            geom_before={item: geom_before} if geom_before else None))

    def set_view_scale(self, scale: float) -> None:
        """Keep handles ~8 screen pixels at any zoom."""
        self.handle_size = HANDLE_VIEW_PX / max(scale, 1e-6)
        for item in self.annotation_items():
            item.refresh_geometry()

    # -- undoable operations ----------------------------------------------
    def add_items(self, items, text: str = "Add") -> None:
        items = list(items)
        z = self.next_z()
        for item in items:
            if item.scene() is not self:
                item.setZValue(z)
                z += 1
        self.undo_stack.push(AddItems(self, items, text))

    def discard_empty_placement(self, item, index: int) -> bool:
        """Cancel an unused Text click, only while its own Add is still last."""
        stack = self.undo_stack
        if stack.index() != index or stack.count() != index or not index:
            return False
        add = stack.command(index - 1)
        if type(add) is not AddItems or add.items != [item]:
            return False
        self.removeItem(item)
        # Undo drops an obsolete command without offering it for Redo.
        add.setObsolete(True)
        stack.undo()
        return True

    def remove_items(self, items) -> None:
        items = list(items)
        if items:
            self.undo_stack.push(RemoveItems(self, items, "Delete"))

    def duplicate(self, items) -> list[BaseItem]:
        self.end_text_edit()
        clones = []
        for item in sorted(items, key=lambda i: i.zValue()):
            clone = item.clone()
            clone.moveBy(DUPLICATE_OFFSET, DUPLICATE_OFFSET)
            clones.append(clone)
        if clones:
            self.add_items(clones, "Duplicate")
            self.select_only(clones)
        return clones

    def paste_items(self, entries, *, step: int = 0, visible=None,
                    text: str = "Paste") -> list[BaseItem]:
        """Add NEW independent items built from trusted snapshot entries, as
        ONE undo step, selected, on top (their own stacking order kept).
        `step` cascades repeated pastes by DUPLICATE_OFFSET; `visible` is the
        visible part of the picture. Prefer to fit the group there, then
        fit it on the picture, then bring individual marks into reach.
        Nothing is changed when an entry cannot be rebuilt."""
        items = build_items(list(entries))
        if not items:
            return []
        self.end_text_edit()
        items.sort(key=lambda i: i.zValue())
        picture = self.sceneRect()
        area = picture.intersected(visible) if visible is not None else picture
        if area.isEmpty():
            area = picture
        group = QRectF()
        for item in items:
            group = group.united(item.sceneBoundingRect())

        offset = step * DUPLICATE_OFFSET
        if step > 1 and not area.contains(group.translated(offset, offset)):
            offset = DUPLICATE_OFFSET

        def shift(start, size, group_start, group_size, lo, span, edge, extent):
            # Keep the group together even when zoomed in. Only when the
            # entire picture is too small do we fit marks individually on
            # this axis, so no editable mark is stranded outside the crop.
            if group_size <= extent:
                start, size = group_start, group_size
            if size > span:
                lo, span = edge, extent
            target = max(lo, min(start + offset, lo + span - size))
            return target - start

        for item in items:
            r = item.sceneBoundingRect()
            item.moveBy(
                shift(r.x(), r.width(), group.x(), group.width(),
                      area.x(), area.width(), picture.x(), picture.width()),
                shift(r.y(), r.height(), group.y(), group.height(),
                      area.y(), area.height(), picture.y(), picture.height()))
        self.add_items(items, text)
        self.select_only(items)
        return items

    def bring_to_front(self, items) -> None:
        items = sorted(items, key=lambda i: i.zValue())
        if items:
            top = self.next_z()
            self.undo_stack.push(ZOrder(
                {item: top + n for n, item in enumerate(items)},
                "Bring to front"))

    def send_to_back(self, items) -> None:
        items = sorted(items, key=lambda i: i.zValue())
        if items:
            all_items = self.annotation_items()
            start = all_items[0].zValue() - len(items)
            self.undo_stack.push(ZOrder(
                {item: start + n for n, item in enumerate(items)},
                "Send to back"))

    def set_props(self, items, props: dict, text: str = "Change",
                  merge_key=None) -> bool:
        """Apply properties-bar values to every item that has the key.
        A value may be a callable(item, key) -> value. True if pushed."""
        changes = []
        for item in items:
            new = {}
            for control_key, value in props.items():
                key = item.key_for(control_key)
                if key is None:
                    continue
                v = value(item, key) if callable(value) else value
                v = item.normalize(key, v)
                if item.props[key] != v:
                    new[key] = v
            if new:
                changes.append((item, new))
        if not changes:
            return False
        self.undo_stack.push(ChangeProps(changes, text, merge_key))
        return True

    def commit_geometry(self, before: dict) -> bool:
        """Push ONE MoveResize for whatever a drag changed."""
        changed = {item: g for item, g in before.items()
                   if item.scene() is self and item.geom() != g}
        if not changed:
            return False
        after = {item: item.geom() for item in changed}
        moved = all(_is_move(item, g, after[item])
                    for item, g in changed.items())
        self.undo_stack.push(MoveResize(changed, after,
                                        "Move" if moved else "Resize"))
        return True

    def crop(self, rect) -> bool:
        r = QRectF(rect).toAlignedRect() if not isinstance(rect, QRect) \
            else QRect(rect)
        r = r.intersected(self.base.rect())
        if r.width() < 1 or r.height() < 1 or r == self.base.rect():
            return False
        self.undo_stack.push(Crop(self, r))
        return True

    def expanded_rect(self, margins: QMargins) -> QRect:
        """The future page in old coordinates. Check before Qt allocates it."""
        l, t, r, b = margins.left(), margins.top(), margins.right(), margins.bottom()
        width, height = self.base.width(), self.base.height()
        if max(width, height) > MAX_CANVAS_SIDE or width * height >= MAX_CANVAS_PIXELS:
            raise ValueError("This picture is already at the canvas size limit. Crop it first to add space.")
        w, h = width + l + r, height + t + b
        if (min(l, t, r, b) < 0 or max(w, h) > MAX_CANVAS_SIDE
                or w * h > MAX_CANVAS_PIXELS):
            raise ValueError("Use smaller margins. The limit is 16,384 px per side and 40 megapixels.")
        return QRect(-l, -t, w, h)

    def expand_canvas(self, margins: QMargins, colour=Qt.white) -> bool:
        if margins.isNull():
            return False
        rect = self.expanded_rect(margins)
        base = QImage(rect.size(), QImage.Format_RGB32)
        if base.isNull():
            raise MemoryError("Not enough memory for this canvas. Try smaller margins.")
        base.fill(colour)
        with QPainter(base) as painter:
            painter.drawImage(-rect.topLeft(), self.base)
        self.end_text_edit()
        self.undo_stack.push(Reframe(self, rect, base, "Expand canvas"))
        return True

    # -- export -----------------------------------------------------------
    def render_image(self) -> QImage:
        """The flattened picture at the base size (no frames, no handles)."""
        self.end_text_edit()
        img = QImage(self.base.size(), QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        self.rendering = True
        try:
            p = QPainter(img)
            p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            self.render(p, QRectF(img.rect()), self.sceneRect())
            p.end()
        finally:
            self.rendering = False
        return img

    # -- project file -----------------------------------------------------
    def to_dict(self) -> dict:
        return {"format": FORMAT, "version": FORMAT_VERSION,
                "size": [self.base.width(), self.base.height()],
                "items": [i.to_dict() for i in self.annotation_items()]}

    def snapshot(self) -> tuple[str, QImage]:
        """What a write needs, taken on the UI thread: the project text and
        the base (a shared copy; Qt copies it only if it changes)."""
        return json.dumps(self.to_dict(), indent=1), QImage(self.base)

    def needs_write(self) -> bool:
        """True when a change has not reached the disk by a write yet."""
        return self.changes != self.written

    def write(self, path) -> None:
        """Write the editable file at `path`; the document keeps its own
        path (a copy, as Save… makes one)."""
        self.end_text_edit()
        write_project(path, *self.snapshot())

    def save(self, path) -> None:
        self.write(path)
        self.path = str(path)
        self.written = self.changes
        self.last_write = None  # this synchronous save supersedes an autosave
        self.undo_stack.setClean()

    @classmethod
    def load(cls, path) -> "Document":
        return cls._load(str(path), path)

    @classmethod
    def load_bytes(cls, data: bytes, path) -> "Document":
        """Load the exact pinned bytes read under Recent's stem claim."""
        return cls._load(io.BytesIO(data), path)

    @classmethod
    def _load(cls, source, path) -> "Document":
        with zipfile.ZipFile(source) as z:
            meta = json.loads(z.read("project.json").decode("utf-8"))
            data = z.read("base.png")
        if not isinstance(meta, dict) or meta.get("format") not in (FORMAT, *LEGACY_FORMATS):
            raise ValueError(f"{Path(path).name} is not an Annotshot project")
        if int(meta.get("version", 1)) > FORMAT_VERSION:
            warnings.warn(f"{Path(path).name} was saved by a newer Annotshot "
                          f"(version {meta.get('version')}); some parts may "
                          "be missing")
        img = QImage.fromData(data, "PNG")
        if img.isNull():
            raise ValueError(f"{Path(path).name}: the image is unreadable")
        items = meta.get("items", [])
        if not isinstance(items, list):
            raise ValueError(f"{Path(path).name}: \"items\" is not a list")
        doc = cls(img)
        for d in items:
            try:
                item = item_from_dict(d)
            except (KeyError, TypeError, ValueError) as e:
                kind = d.get("type") if isinstance(d, dict) else d
                warnings.warn(f"skipping item {kind!r}: {e!r}")
                continue
            doc.addItem(item)
        doc.path = str(path)
        return doc
