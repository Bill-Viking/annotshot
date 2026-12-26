"""Copy and paste of annotation objects (s75).

Design, in one place:

* Copy puts TWO things on the system clipboard in one `QMimeData`: the
  whole marked screenshot (just the marks for explicit Copy objects)
  and a private opaque token. The editable objects themselves never
  travel through the clipboard: they stay in this process as a bounded JSON
  snapshot of `to_dict()` data that Annotshot itself produced.
* Paste only trusts the in-process snapshot, and only while the clipboard
  still shows our token AND our image.  A replaced clipboard, an image from
  another program, or another Annotshot's token is never read as objects.
  Nothing is ever deserialized from clipboard bytes.
* Object copy renders on a scratch scene without the underlying picture.
  A subsequent automatic screenshot copy can carry the same private token
  alongside the new picture. Only the latest clipboard image is compared.
"""
from __future__ import annotations

import atexit
import ctypes
import json
import math
import uuid

import shiboken6
from PySide6.QtCore import QMimeData, QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QGraphicsScene

from .items import ITEM_TYPES, BaseItem, item_from_dict

OBJECTS_FORMAT = "application/x-annotshot-objects-token"
MAX_OBJECTS = 200               # one copy never holds more marks than this
MAX_ENCODED = 4_000_000         # bytes of snapshot JSON
MAX_SIDE = 8192                 # the outside-app image, longest side
MAX_PIXELS = 24_000_000         # ... and its pixel count


class CopyRefused(Exception):
    """Nothing was copied; the message is plain words for the status bar."""


class BadSnapshot(Exception):
    """The kept snapshot could not be rebuilt (never partially pasted)."""


def change_number() -> int | None:
    """Detect a newer copy without reading or retaining the user's data.

    Qt's dataChanged can arrive after a synchronous render or an app switch.
    Also check the native counter on Windows and Mac. On other platforms
    use the Qt signal alone. A failed native check disables the first copy.
    """
    platform = QApplication.platformName()
    try:
        if platform == "windows":
            sequence = ctypes.windll.user32.GetClipboardSequenceNumber
            sequence.argtypes = []
            sequence.restype = ctypes.c_uint32
            return sequence() or None
        if platform == "cocoa":
            from .macos import pasteboard_change_count
            return pasteboard_change_count()
    except (AttributeError, OSError, ctypes.ArgumentError):
        return None
    return 0


def same_pixels(picture, expected: QImage) -> bool:
    """Compare token-matched pixels even when macOS added a color profile."""
    if not isinstance(picture, QImage) or picture.isNull() or picture.size() != expected.size():
        return False
    actual = picture.convertToFormat(QImage.Format_RGBA8888)
    if actual.colorSpace() != expected.colorSpace():
        # Relabel the local comparison copy only. Converting colors would
        # change the very bytes we must check before replacing a clipboard.
        actual.setColorSpace(expected.colorSpace())
    return actual == expected


def is_opaque(image: QImage) -> bool:
    """Read every pixel's alpha, excluding any scan-line padding."""
    pixels = image.convertToFormat(QImage.Format_RGBA8888)
    if pixels.isNull():
        return True
    data = bytes(pixels.constBits())
    width, height = pixels.width(), pixels.height()
    stride = pixels.bytesPerLine()
    if stride == width * 4:
        return data[3::4].count(255) == width * height
    return all(data[row + 3:row + width * 4:4].count(255) == width
               for row in range(0, stride * height, stride))


class Snapshot:
    """One bounded copy.  `encoded` is JSON text, so nobody can mutate it."""

    __slots__ = ("token", "encoded", "pixels", "source", "count")

    def __init__(self, token: bytes, encoded: str, pixels: QImage,
                 source: str, count: int):
        self.token = token
        self.encoded = encoded
        self.pixels = pixels            # RGBA8888, as put on the clipboard
        self.source = source            # the copying document's identity
        self.count = count

    def entries(self) -> list[dict]:
        """Fresh dicts every time; a paste never shares state with another."""
        try:
            entries = json.loads(self.encoded)
        except ValueError as error:
            raise BadSnapshot(str(error)) from error
        if (not isinstance(entries, list) or not entries
                or len(entries) > MAX_OBJECTS
                or any(not isinstance(d, dict) or d.get("type") not in ITEM_TYPES
                       for d in entries)):
            raise BadSnapshot("unexpected snapshot")
        return entries


_current: Snapshot | None = None


class _MarksScene(QGraphicsScene):
    """A scratch scene with no picture: items draw as an export draws them
    (no frame, no handles)."""
    rendering = True
    handle_size = 0.0


def build_items(entries: list[dict]) -> list[BaseItem]:
    """New independent items from trusted entries; all or nothing."""
    try:
        return [item_from_dict(dict(d)) for d in entries]
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as error:
        raise BadSnapshot(str(error)) from error


def render_marks(entries: list[dict]) -> QImage:
    """A transparent picture of just these marks, cropped to their extent."""
    scene = _MarksScene()
    items = build_items(entries)
    for item in items:
        scene.addItem(item)
    bounds = QRectF()
    for item in items:
        bounds = bounds.united(item.sceneBoundingRect())
    rect = bounds.toAlignedRect()
    if rect.width() < 1 or rect.height() < 1:
        scene.clear()
        raise CopyRefused("Nothing to copy")
    scale = min(1.0, MAX_SIDE / max(rect.width(), rect.height()),
                math.sqrt(MAX_PIXELS / (rect.width() * rect.height())))
    size = (max(1, int(rect.width() * scale)), max(1, int(rect.height() * scale)))
    image = QImage(size[0], size[1], QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    scene.render(painter, QRectF(image.rect()), QRectF(rect))
    painter.end()
    scene.clear()
    scene.deleteLater()
    return image


def prepare(items, source: str) -> Snapshot:
    """Freeze editable marks without publishing an intermediate clipboard image."""
    items = sorted((i for i in items if isinstance(i, BaseItem)),
                   key=lambda i: i.zValue())
    if not items:
        raise CopyRefused("Select an object first")
    if len(items) > MAX_OBJECTS:
        raise CopyRefused(f"Too many objects to copy at once (up to {MAX_OBJECTS})")
    try:
        encoded = json.dumps([item.to_dict() for item in items],
                             separators=(",", ":"))
    except (TypeError, ValueError):
        raise CopyRefused("Those objects cannot be copied") from None
    if len(encoded) > MAX_ENCODED:
        raise CopyRefused("Those objects are too large to copy")
    return Snapshot(uuid.uuid4().hex.encode("ascii"), encoded, QImage(), source, len(items))


def attach(mime: QMimeData, pixels: QImage, snapshot: Snapshot) -> None:
    """Pair one private selection with the image other applications will paste."""
    global _current
    snapshot.pixels = pixels
    mime.setData(OBJECTS_FORMAT, snapshot.token)
    _current = snapshot


def copy_objects(items, source: str, clipboard=None) -> int:
    """Explicit Copy objects shares just the selected marks."""
    snapshot = prepare(items, source)
    try:
        picture = render_marks(snapshot.entries())
    except BadSnapshot:
        raise CopyRefused("Those objects cannot be copied") from None
    pixels = picture.convertToFormat(QImage.Format_RGBA8888)
    # As the whole-picture copy does: unused alpha is dropped.
    outside = picture.convertToFormat(QImage.Format_RGB32) if is_opaque(pixels) else picture
    clipboard = clipboard or QApplication.clipboard()
    if not hasattr(clipboard, "setMimeData"):
        raise CopyRefused("This clipboard cannot hold objects")
    mime = QMimeData()
    mime.setImageData(outside)
    attach(mime, pixels, snapshot)
    # ASSUMES: nothing else changes the clipboard between here and the write.
    clipboard.setMimeData(mime)
    return snapshot.count


def current(clipboard=None) -> Snapshot | None:
    """The snapshot, only while the clipboard still shows OUR token and our
    image; otherwise forgotten (it is dead the moment the clipboard moved on)."""
    global _current
    snapshot = _current
    if snapshot is None:
        return None
    clipboard = clipboard or QApplication.clipboard()
    if _shows(clipboard, snapshot):
        return snapshot
    _current = None
    return None


def _shows(clipboard, snapshot) -> bool:
    if not hasattr(clipboard, "mimeData"):
        return False
    mime = clipboard.mimeData()
    if (mime is None or not mime.hasFormat(OBJECTS_FORMAT)
            or bytes(mime.data(OBJECTS_FORMAT)) != snapshot.token):
        return False
    # ASSUMES: another program cannot hand back our random token with a
    # different picture.  Where the platform says we still own the pasteboard
    # (macOS may re-encode alpha), the token alone is enough.
    owns = getattr(clipboard, "ownsClipboard", None)
    if owns is not None and owns():
        return True
    return same_pixels(mime.imageData(), snapshot.pixels)


def carry_forward(mime: QMimeData, pixels: QImage) -> None:
    """Keep the editable marks attached when automatic copy updates the image.

    The private token still refers to the same marks. The public pixels now
    belong to the screenshot. Check ownership against the new pixels next time.
    """
    snapshot = current()
    if snapshot is not None:
        attach(mime, pixels, snapshot)


def forget() -> None:
    global _current
    _current = None


def _release_at_exit() -> None:
    """Leave an ordinary Qt-owned image behind at exit (the private marker is
    useless once this process is gone), without touching foreign content."""
    snapshot = _current
    if snapshot is None:
        return
    try:
        app = QApplication.instance()
        if app is None or not shiboken6.isValid(app):
            return
        clipboard = app.clipboard()
        if not _shows(clipboard, snapshot):
            return
        picture = clipboard.mimeData().imageData()
        if isinstance(picture, QImage):
            clipboard.setImage(picture)
    except RuntimeError:
        pass                            # Qt already gone: never guess ownership


atexit.register(_release_at_exit)
