"""Local image requests. Read one revision and return a new project in memory."""
from __future__ import annotations

from hashlib import sha256
import io
import json
import math
from pathlib import Path
import re
import struct
import zipfile
import zlib

from PySide6.QtCore import QMargins, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from .agent_io import read_bytes
from .filetype import EXTENSIONS
from .items import ITEM_TYPES, MagnifyItem, item_from_dict
from .scene import (Document, FORMAT, FORMAT_VERSION, LEGACY_FORMATS,
                    encode_project, png_bytes)


MAX_FILE = 128 * 1024 * 1024
MAX_META = 4 * 1024 * 1024
MAX_ITEMS = 1000
MAX_CHANGES = 200
MAX_TEXT = 4096
_PNG = b"\x89PNG\r\n\x1a\n"
_MARK_FIELDS = {
    "rect": {"box"}, "ellipse": {"box"}, "highlight": {"box"},
    "arrow": {"from", "to"}, "text": {"box", "text"},
    "callout": {"box", "text", "to"}, "magnify": {"from"},
}
_COLOR_KEY = {"highlight": "fill_color", "text": "border_color",
              "callout": "border_color"}
_CHANGE_FIELDS = {"add": {"op", "mark"}, "replace": {"op", "id", "mark"},
                  "set_text": {"op", "id", "text"},
                  "remove": {"op", "id"}}


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _size(width, height):
    _check(0 < width <= 16384 and 0 < height <= 16384 and width * height <= 40_000_000,
           "Use a picture up to 16,384 pixels per side and 40 million pixels total.")


def _canvas(image: QImage) -> QImage:
    _size(image.width(), image.height())
    # Dropping alpha directly can reveal hidden RGB. Paint visible pixels onto
    # a clean white canvas, without copying image comments or display scaling.
    source = QImage(image)
    source.setDevicePixelRatio(1)
    canvas = QImage(source.size(), QImage.Format_RGB32)
    _check(not canvas.isNull(), "Could not allocate the picture.")
    canvas.fill(Qt.white)
    with QPainter(canvas) as painter:
        painter.drawImage(0, 0, source)
    return canvas


def _decode(data: bytes) -> QImage:
    bad = "Use a complete, single PNG image."
    _check(len(data) >= 33 and data.startswith(_PNG + b"\0\0\0\rIHDR"), bad)
    _size(*struct.unpack_from(">II", data, 16))
    # Keep only the pixel stream, palette and transparency. In particular,
    # never expand compressed text or embedded profiles supplied by a file.
    chunks = bytearray(_PNG)
    pos = len(_PNG)
    for _ in range(65536):
        _check(pos + 12 <= len(data), bad)
        length, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + length + 12
        _check(end <= len(data) and kind != b"acTL", bad)
        if kind in (b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"):
            _check(kind != b"IHDR" or pos == len(_PNG), bad)
            crc = struct.unpack_from(">I", data, end - 4)[0]
            _check(zlib.crc32(memoryview(data)[pos + 4:end - 4]) == crc, bad)
            chunks.extend(memoryview(data)[pos:end])
        else:
            _check(kind[:1].islower(), bad)
        pos = end
        if kind == b"IEND":
            _check(length == 0 and pos == len(data), bad)
            image = QImage.fromData(bytes(chunks), "PNG")
            _check(not image.isNull(), bad)
            return _canvas(image)
    raise ValueError(bad)


def _unique(pairs):
    obj = dict(pairs)
    _check(len(obj) == len(pairs), "Duplicate project field.")
    return obj


def _number(value, low=-65536, high=65536):
    return type(value) in (int, float) and low <= value <= high


def _zoom_level(value):
    # bool is an int, and 3.0 is not a magnification step.
    return type(value) is int and value in MagnifyItem.ZOOM_LEVELS


def _coords(values, n):
    return isinstance(values, list) and len(values) == n and all(map(_number, values))


def _validate_item(d):
    """Bound geometry, style and text before Qt lays out untrusted items.

    The interactive loader can skip a damaged mark and warn. An automated
    edit must refuse the entire project if it cannot preserve every mark.
    Older projects may omit optional styling, z and the callout tip.
    """
    bad = "The project has an unsupported or damaged annotation."
    _check(isinstance(d, dict) and isinstance(d.get("type"), str)
           and d["type"] in ITEM_TYPES and _number(d.get("z", 0), -1e9, 1e9), bad)
    kind = d["type"]
    cls = ITEM_TYPES[kind]
    if kind == "arrow":
        geom = {"p1", "p2", "terminal"}
        _check(_coords(d.get("p1"), 2) and _coords(d.get("p2"), 2), bad)
        if "terminal" in d:
            _check(d["terminal"] == "bar" and d.get("head") == "none", bad)
    elif kind == "pen":
        geom = {"points"}
        pts = d.get("points")
        _check(isinstance(pts, list) and 0 < len(pts) <= 100_000
               and all(_coords(p, 2) for p in pts), bad)
    else:
        geom = {"rect"}
        _check(_coords(d.get("rect"), 4) and min(d["rect"][2:]) >= 1, bad)
        if kind == "callout":
            geom.add("tip")
            _check("tip" not in d or _coords(d["tip"], 2), bad)
        elif kind == "magnify":
            geom.add("source")
            w, h = d["rect"][2:]
            _check(_coords(d.get("source"), 2)
                   and MagnifyItem.MIN_DIAMETER <= w == h <= MagnifyItem.MAX_DIAMETER, bad)
    _check(d.keys() <= geom | {"type", "z"} | cls.DEFAULTS.keys(), bad)
    for key in d.keys() & cls.DEFAULTS.keys():
        v = d[key]
        if key in cls.COLOR_KEYS:
            _check(isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", v), bad)
        elif key in cls.CHOICES:
            _check(v in cls.CHOICES[key], bad)
        elif key == "align":
            _check(v in ("left", "center", "right"), bad)
        elif key in ("font_family", "text"):
            _check(isinstance(v, str) and len(v) <= (512 if key == "font_family" else 32768)
                   and "\x00" not in v, bad)
            v.encode("utf-8")  # reject lone surrogates before Qt
        elif key == "opacity":
            _check(_number(v, 0, 1), bad)
        elif key == "zoom":
            _check(_zoom_level(v), bad)
        elif isinstance(cls.DEFAULTS[key], bool):
            _check(type(v) is bool, bad)
        else:
            _check(type(v) is int and (1 <= v <= 512 if key == "font_px" else 0 <= v <= 128), bad)


def _member(archive, name, limit):
    info = archive.getinfo(name)
    bad = "Invalid project member."
    _check(info.file_size <= limit and info.compress_type in
           (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), bad)
    # A forged directory can understate the expanded size. Bound the actual
    # inflate call too. ZipFile.read() can otherwise inflate a gigabyte at once.
    with archive.open(info) as member:
        data = member.read(info.file_size + 1)
    _check(len(data) == info.file_size, bad)
    return data


def _check_work(entries):
    # Keep expensive text layout and path stroking bounded even for a small
    # JSON document made of repeated long lines or large jumps between points.
    _check(sum(len(e.get("text", "")) for e in entries) <= 65536,
           "Too much annotation text for one request.")
    _check(sum(e["type"] == "magnify" for e in entries) <= 16,
           "Use at most 16 magnifiers per picture.")
    distance = 0
    for e in entries:
        if e["type"] == "pen":
            pts = e["points"]
            distance += sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
        elif e["type"] == "arrow":
            distance += math.dist(e["p1"], e["p2"])
        elif e["type"] in ("rect", "ellipse"):
            distance += 2 * sum(e["rect"][2:])
    _check(distance <= 2_000_000, "The marks are too complex for one request.")


def _project(data):
    bad = "Use a supported Annotshot project with a readable picture and annotations."
    try:
        source = io.BytesIO(data)
        # As in Recent, bound the central directory before ZipFile allocates it.
        end = zipfile._EndRecData(source)
        _check(end is not None and end[4] == 2 and 0 < end[5] <= 65536, bad)
        with zipfile.ZipFile(source) as archive:
            _check(sorted(archive.namelist()) == ["base.png", "project.json"], bad)
            raw = _member(archive, "project.json", MAX_META)
            meta = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
            _check(isinstance(meta, dict) and meta.keys() <= {"format", "version", "size", "items"}
                   and meta.get("format") in (FORMAT, *LEGACY_FORMATS)
                   and type(meta.get("version", 1)) is int
                   and 1 <= meta.get("version", 1) <= FORMAT_VERSION, bad)
            entries = meta.get("items")
            _check(isinstance(entries, list) and len(entries) <= MAX_ITEMS, bad)
            for entry in entries:
                _validate_item(entry)
            base = _decode(_member(archive, "base.png", MAX_FILE))
            if "size" in meta:
                _check(meta["size"] == [base.width(), base.height()]
                       and all(type(n) is int for n in meta["size"]), bad)
            # Qt stacks equal-z siblings in insertion order. Keep that order
            # when replacing or removing several ids in one request.
            return base, sorted(entries, key=lambda e: e.get("z", 0))
    except (ValueError, KeyError, OSError, RuntimeError, EOFError,
            OverflowError, struct.error, zipfile.BadZipFile, zlib.error):
        raise ValueError(bad) from None


def _point(p, width, height):
    _check(_coords(p, 2) and all(type(n) is int for n in p)
           and 0 <= p[0] < width and 0 <= p[1] < height,
           "Use integer points inside the picture.")
    return p


def _note_text(text):
    _check(isinstance(text, str) and text.strip() and len(text) <= MAX_TEXT
           and "\x00" not in text and not re.search(r"[\ud800-\udfff]", text),
           "Use a nonempty note of up to 4,096 characters.")
    return text


def _check_fit(item, height):
    available = item.geom()[2] - 2 * item.props["padding"]
    _check(item.scene_rect().bottom() <= height
           and item.editor.document().size().width() <= available,
           "Move or widen the note so its text fits.")


def _new_note(kind, props, scale):
    # A fixed 24 px label is almost illegible when a Retina picture is
    # pasted into a report. Fit a larger face using the editor's actual
    # layout. At the ordinary minimum allow the editor to grow the box.
    _, _, w, h = props["rect"]
    props.update(border_width=round(2 * scale), padding=round(6 * scale))
    if kind == "callout":
        props.update(align="center", bold=True)
    low, high = 24, round(28 * scale)
    best = item_from_dict(dict(type=kind, **props, font_px=low))
    while low < high:
        size = (low + high + 1) // 2
        trial = item_from_dict(dict(type=kind, **props, font_px=size))
        if (trial.geom()[3] <= h and
                trial.editor.document().size().width() <= w - 2 * props["padding"]):
            low, best = size, trial
        else:
            high = size - 1
    return best


def _mark(mark, width, height):
    _check(isinstance(mark, dict) and isinstance(mark.get("type"), str)
           and mark["type"] in _MARK_FIELDS, "Unknown mark type.")
    kind = mark["type"]
    optional = {"type", "color"}
    if kind == "magnify":
        optional.update(("box", "zoom"))
    _check(mark.keys() - optional == _MARK_FIELDS[kind],
           "Check the fields for this mark type.")
    props = {}
    scale = min(4, max(1, max(width, height) / 1440))
    if kind in ("rect", "ellipse", "arrow", "magnify"):
        props["stroke_width"] = round((4 if kind == "arrow" else 3) * scale)
    if "color" in mark:
        color = mark["color"]
        _check(isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color),
               "Use a color in #RRGGBB form.")
        props[_COLOR_KEY.get(kind, "stroke_color")] = color
    if kind == "magnify":
        point = _point(mark["from"], width, height)
        props["source"] = point
        zoom = mark.get("zoom", MagnifyItem.DEFAULT_ZOOM)
        _check(_zoom_level(zoom), "Use a whole-number zoom from 1 to 10.")
        props["zoom"] = zoom
        if "box" not in mark:
            g = MagnifyItem.placement(QPointF(*point), QRectF(0, 0, width, height),
                                      zoom=zoom)
            _check(g is not None, "Add space before magnifying this picture.")
            mark = dict(mark, box=[int(v) for v in g[:4]])
    if kind == "arrow":
        a = _point(mark["from"], width, height)
        b = _point(mark["to"], width, height)
        _check(a != b, "Use two different arrow endpoints.")
        props.update(p1=a, p2=b)
    else:
        box = mark["box"]
        _check(_coords(box, 4) and all(type(n) is int for n in box)
               and 0 <= box[0] < box[0] + box[2] <= width
               and 0 <= box[1] < box[1] + box[3] <= height,
               "Use a positive integer width and height and keep the box inside the picture.")
        props["rect"] = box
    if kind == "callout":
        props["tip"] = _point(mark["to"], width, height)
    if kind == "magnify":
        x, y, w, h = props["rect"]
        sx, sy = props["source"]
        _check(w == h and MagnifyItem.MIN_DIAMETER <= w <= MagnifyItem.MAX_DIAMETER,
               "Use a square magnifier box between 36 and 1200 px.")
        _check(math.hypot(sx - x - w/2, sy - y - h/2) > w/2 + w/(2*props["zoom"]),
               "Place the magnifier clear of its source or expand the canvas first.")
    if "text" in mark:
        props["text"] = _note_text(mark["text"])
        item = _new_note(kind, props, scale)
        _check_fit(item, height)
    else:
        item = item_from_dict(dict(type=kind, **props))
    return item.to_dict()


def _edit(entries, changes, width, height):
    _check(isinstance(changes, list) and 0 < len(changes) <= MAX_CHANGES,
           "Supply between 1 and 200 changes.")
    edited = entries.copy()
    seen = set()
    top = entries[-1].get("z", 0) if entries else 0
    for change in changes:
        _check(isinstance(change, dict) and isinstance(change.get("op"), str)
               and change["op"] in _CHANGE_FIELDS,
               "Use add, set_text, replace or remove.")
        op = change["op"]
        _check(change.keys() == _CHANGE_FIELDS[op], "Check the fields for this change.")
        if op != "add":
            i = change["id"]
            _check(type(i) is int and 0 <= i < len(entries) and i not in seen,
                   "Use each original item id at most once.")
            seen.add(i)
        if op == "remove":
            edited[i] = None
        elif op == "set_text":
            _check(entries[i]["type"] in ("text", "callout"), "Choose a text box or callout.")
            changed = dict(entries[i], text=_note_text(change["text"]))
            item = item_from_dict(changed)
            _check_fit(item, height)
            changed["rect"] = list(item.geom()[:4])
            edited[i] = changed
        elif op == "replace":
            edited[i] = dict(_mark(change["mark"], width, height), z=entries[i].get("z", 0))
        else:
            top += 1
            edited.append(dict(_mark(change["mark"], width, height), z=top))
    result = [entry for entry in edited if entry is not None]
    if top > 1e9:
        result = [dict(entry, z=i) for i, entry in enumerate(result)]
    return result


def _expand(base, entries, change):
    """Expand once before editing. Don't automatically expose off-page marks."""
    margins = change.get("margins")
    _check(change.keys() <= {"op", "margins", "fill"}
           and _coords(margins, 4) and all(type(n) is int and n >= 0 for n in margins)
           and any(margins) and change.get("fill", "white") in ("white", "dark"),
           "Use nonnegative left, top, right and bottom margins and white or dark fill.")
    doc = Document(base)
    pad = QMargins(*margins)
    doc.expanded_rect(pad)
    _check_work(entries)
    for entry in entries:
        item = item_from_dict(entry)
        doc.addItem(item)
        _check(doc.sceneRect().contains(item.mark_scene_bounds()),
               "Check marks near or outside the picture in Expand canvas before adding space.")
    colour = QColor("#20252b" if change.get("fill") == "dark" else "#ffffff")
    doc.expand_canvas(pad, colour)
    return doc.base, [item.to_dict() for item in doc.annotation_items()]


def _describe(i, item):
    g = [int(v) if v.is_integer() else v for v in item.geom()]
    result = {"id": i, "type": item.KIND}
    if item.KIND == "arrow":
        result.update({"from": g[:2], "to": g[2:]})
    else:
        result["box"] = g[:4]
        if item.KIND == "callout":
            result["to"] = g[4:]
        elif item.KIND == "magnify":
            result["from"] = g[4:]
            result["zoom"] = item.props["zoom"]
    if "text" in item.props:
        result["text"] = item.props["text"]
    result["color"] = "#" + item.props[_COLOR_KEY.get(item.KIND, "stroke_color")][-6:]
    return result


def _render(base, entries, source_hash=None):
    width, height = base.width(), base.height()
    _check(len(entries) <= MAX_ITEMS, "That would create too many marks.")
    _check_work(entries)
    project = None
    if source_hash is None:
        meta = json.dumps(dict(format=FORMAT, version=FORMAT_VERSION,
                               size=[width, height], items=entries), ensure_ascii=False)
        _check(len(meta.encode("utf-8")) <= MAX_META, "The project would be too large.")
        project = encode_project(meta, base)
        _check(len(project) <= MAX_FILE, "The project would be too large.")
        source_hash = sha256(project).hexdigest()
    doc = Document(base)
    items = []
    for i, entry in enumerate(entries):
        item = item_from_dict(entry)
        doc.addItem(item)
        items.append(_describe(i, item))
    preview = png_bytes(doc.render_image())
    return dict(width=width, height=height, sha256=source_hash, items=items), preview, project


def process(request: dict) -> tuple[dict, bytes, bytes | None]:
    """Inspect or edit the same bytes that provided the revision digest."""
    _check(isinstance(request, dict) and type(request.get("version")) is int
           and request["version"] == 1 and request.get("action") in ("inspect", "edit"),
           "Use version 1 with inspect or edit.")
    edit = request["action"] == "edit"
    keys = {"version", "action", "input"}
    if edit:
        keys.update(("sha256", "changes"))
    _check(request.keys() == keys, "Check the fields for this request.")
    path = request["input"]
    _check(isinstance(path, str) and Path(path).suffix.lower() in (".png", *EXTENSIONS),
           "Supply a local PNG or editable Annotshot project.")
    data = read_bytes(path, MAX_FILE)
    digest = sha256(data).hexdigest()
    if edit:
        _check(request["sha256"] == digest, "The source revision differs. Inspect it again.")
    base, entries = (_decode(data), []) if path.lower().endswith(".png") else _project(data)
    if edit:
        changes = request["changes"]
        if (isinstance(changes, list) and changes and isinstance(changes[0], dict)
                and changes[0].get("op") == "expand"):
            _check(len(changes) <= MAX_CHANGES, "Use at most 200 changes.")
            base, entries = _expand(base, entries, changes[0])
            changes = changes[1:]
            if not changes:
                return _render(base, entries)
        entries = _edit(entries, changes, base.width(), base.height())
    return _render(base, entries, None if edit else digest)


def from_capture(image: QImage) -> tuple[dict, bytes, bytes]:
    """Return the approved frame at its original pixel dimensions."""
    return _render(_canvas(image), [])
