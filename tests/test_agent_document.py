"""Offline agent edits use the same project format and renderer as the editor."""
from hashlib import sha256
import io
import json
import struct
import zipfile

import pytest
from PySide6.QtGui import QColor, QImage

from annotshot import agent_document as engine
from annotshot.scene import Document, png_bytes


@pytest.fixture
def source(qapp, white, tmp_path):
    path = tmp_path / "report chart.PNG"
    path.write_bytes(png_bytes(white))
    return path


def inspect(path):
    return engine.process(dict(version=1, action="inspect", input=str(path)))


def edit(path, changes, digest=None):
    return engine.process(dict(version=1, action="edit", input=str(path),
                               sha256=digest or sha256(path.read_bytes()).hexdigest(),
                               changes=changes))


def add(kind, **kwargs):
    return dict(op="add", mark=dict(type=kind, **kwargs))


def image(png):
    return QImage.fromData(png, "PNG").convertToFormat(QImage.Format_RGB32)


def project(path, base, items, **fields):
    meta = dict(format="annotshot", version=1, items=items)
    meta.update(fields)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("project.json", json.dumps(meta))
        archive.writestr("base.png", png_bytes(base))
    return path


def test_existing_png_inspect_edit_and_reopen(source, white):
    original = source.read_bytes()
    meta, preview, result = inspect(source)
    assert result is None and image(preview) == white
    assert meta == dict(width=640, height=360, items=[], sha256=sha256(original).hexdigest())
    changes = [
        add("rect", box=[3, 5, 120, 90], color="#008080"),
        add("ellipse", box=[125, 5, 65, 90]),
        add("arrow", **{"from": [250, 130], "to": [125, 70]}),
        add("highlight", box=[0, 300, 640, 60], color="#FF00FF"),
        add("text", box=[243, 140, 300, 70], text="1. Check May"),
        add("callout", box=[260, 5, 360, 75], to=[170, 40],
            text="<b>May</b> — 42", color="#009900"),
    ]
    after, png, archive = edit(source, changes, meta["sha256"])
    assert source.read_bytes() == original
    assert after["sha256"] == sha256(archive).hexdigest()
    assert [m["id"] for m in after["items"]] == list(range(6))
    assert [m["type"] for m in after["items"]] == [c["mark"]["type"] for c in changes]
    assert after["items"][2]["to"] == [125, 70]
    assert after["items"][5]["text"] == "<b>May</b> — 42"
    assert after["items"][5]["to"] == [170, 40]
    assert image(png).pixelColor(3, 55) == QColor("#008080")
    assert 0 < image(png).pixelColor(90, 320).green() < 255
    output = source.with_suffix(".annotshot")
    output.write_bytes(archive)
    doc = Document.load(output)
    assert image(png) == doc.render_image().convertToFormat(QImage.Format_RGB32)
    assert doc.base == white
    assert doc.annotation_items()[-1].editor.toPlainText() == "<b>May</b> — 42"
    assert doc.annotation_items()[-1].props["border_color"] == "#009900"
    reopened, again, _ = inspect(output)
    assert reopened == after and image(again) == image(png)
    assert doc.set_props([doc.annotation_items()[-1]], {"text": "Revised"})
    assert doc.render_image().convertToFormat(QImage.Format_RGB32) != image(png)


@pytest.mark.parametrize("suffix", [".annotshot", "." + engine.LEGACY_FORMATS[0].upper()])
def test_original_ids_and_stack_survive_multi_edit_and_cropped_marks(source, white, suffix):
    path = project(source.with_suffix(suffix), white, [
        dict(type="rect", rect=[90, 90, 35, 42], z=4),
        dict(type="text", rect=[2, 1, 123, 48], text="Delete", z=-2),
        dict(type="pen", points=[[-7, 8], [100, 25]], opacity=.7, z=1),
        dict(type="arrow", p1=[190, 12], p2=[300, 120], head="none",
             terminal="bar", line_style="dotted", z=4),
    ], format="snagup")
    meta, png, _ = inspect(path)
    doc = Document.load(path)
    assert image(png) == doc.render_image().convertToFormat(QImage.Format_RGB32)
    assert meta["items"][1]["box"] == [-7, 8, 107, 17]
    original = path.read_bytes()
    after, png, archive = edit(path, [
        dict(op="remove", id=0),
        add("highlight", box=[10, 10, 100, 50]),
        dict(op="replace", id=2, mark=dict(type="ellipse", box=[80, 90, 51, 60])),
    ])
    assert path.read_bytes() == original
    assert [i["type"] for i in after["items"]] == ["pen", "ellipse", "arrow", "highlight"]
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        items = json.loads(z.read("project.json"))["items"]
    assert items[0]["points"] == [[-7, 8], [100, 25]] and items[0]["opacity"] == .7
    assert items[2]["terminal"] == "bar" and items[2]["line_style"] == "dotted"
    reopened = Document.load_bytes(archive, "result.annotshot")
    assert reopened.render_image().convertToFormat(QImage.Format_RGB32) == image(png)


def test_stale_edit_never_applies_to_changed_input(source, white):
    revision = inspect(source)[0]["sha256"]
    white.fill(QColor("blue"))
    current = png_bytes(white)
    source.write_bytes(current)
    with pytest.raises(ValueError, match="revision"):
        edit(source, [add("rect", box=[10, 20, 80, 70])], revision)
    assert source.read_bytes() == current


def test_capture_is_pixel_sized_and_opaque_without_hidden_rgb_or_comments(qapp):
    shot = QImage(200, 100, QImage.Format_ARGB32)
    shot.fill(QColor(220, 0, 0, 0))
    shot.setPixelColor(199, 99, QColor("blue"))
    shot.setDevicePixelRatio(2)
    shot.setText("Comment", "private metadata")
    meta, png, archive = engine.from_capture(shot)
    assert meta == dict(width=200, height=100, items=[], sha256=sha256(archive).hexdigest())
    doc = Document.load_bytes(archive, "capture.annotshot")
    assert doc.base == image(png)
    assert doc.base.pixelColor(0, 0) == QColor("white")
    assert doc.base.pixelColor(199, 99) == QColor("blue")
    assert not doc.base.textKeys()
    assert shot.devicePixelRatio() == 2 and shot.text("Comment") == "private metadata"
    with pytest.raises(ValueError):
        engine.from_capture(QImage())


@pytest.mark.parametrize("change", [
    None, [], dict(op="erase"), dict(op="remove", id=False),
    dict(op="remove", id=0), dict(op="remove", id=-1),
    dict(op="add", mark=None), dict(op="add", mark={"type": []}),
    dict(op="add", id=0, mark=dict(type="rect", box=[0, 0, 20, 20])),
    add("rect", box=[0, 0, 0, 50]), add("rect", box=[-1, 5, 4, 4]),
    add("rect", box=[0, 0, True, 30]), add("ellipse", box=[0, 0, 640, 361]),
    add("highlight", box=[10, 20, 100, float("nan")]),
    add("arrow", **{"from": [0, 1], "to": [0, 1]}),
    add("arrow", **{"from": [1, 2], "to": [640, 42]}),
    add("callout", box=[20, 20, 110, 65], text="No tip"),
    add("text", box=[20, 20, 110, 65], text=" \n"),
    add("text", box=[20, 20, 110, 65], text="\ud800"),
    add("text", box=[20, 20, 110, 65], text="x" * 4097),
    add("text", box=[639, 20, 1, 85], text="W"),
    add("text", box=[20, 355, 100, 5], text="Would clip"),
    add("rect", box=[5, 5, 11, 11], color="red"),
    add("rect", box=[5, 5, 11, 11], extra=7),
    add("pen", points=[[0, 0], [1, 1]]),
])
def test_invalid_second_change_refuses_entire_batch(source, change):
    old = source.read_bytes()
    with pytest.raises(ValueError):
        edit(source, [add("rect", box=[15, 20, 80, 90]), change])
    assert source.read_bytes() == old


def test_duplicate_target_and_empty_or_large_batch_refused(source, white):
    path = project(source.with_suffix(".annotshot"), white, [dict(type="rect", rect=[3, 5, 8, 10])])
    remove = dict(op="remove", id=0)
    for changes in ([remove, remove], [], [remove] * (engine.MAX_CHANGES + 1)):
        with pytest.raises(ValueError):
            edit(path, changes)
    meta, preview, _ = edit(path, [remove])
    assert meta["items"] == [] and image(preview) == white


@pytest.mark.parametrize("fields", [
    dict(version=True), dict(version=1.0), dict(action="capture"), dict(changes=[]),
    dict(input="relative.png"), dict(input=["invalid"]), dict(input="/tmp/photo.jpeg"),
])
def test_rejects_invalid_request(source, fields):
    request = dict(version=1, action="inspect", input=str(source))
    with pytest.raises(ValueError):
        engine.process(request | fields)


@pytest.mark.parametrize("fields", [
    dict(version=2), dict(format="other"), dict(size=[42, 25]), dict(items="invalid"),
    dict(items=[dict(type="future")]), dict(items=[dict(type="rect", rect=[1, 2])]),
    dict(items=[dict(type="pen", points=[[1, float("inf")]])]),
    dict(items=[dict(type="text", rect=[3, 6, 70, 50], font_px=2**40)]),
    dict(items=[dict(type="arrow", p1=[1, 2], p2=[4, 5], stroke_width=-1)]),
])
def test_invalid_or_future_project_refused_instead_of_dropping_marks(source, white, fields):
    fields = dict(fields)
    path = project(source.with_suffix(".annotshot"), white, fields.pop("items", []), **fields)
    with pytest.raises(ValueError):
        inspect(path)


def test_archive_size_member_names_duplicates_and_bad_json(source, monkeypatch):
    path = source.with_suffix(".annotshot")
    for names, raw in [
        (["../base.png"], b"{}"),
        (["base.png", "extra"], b"{}"),
        (["base.png"], b'{"format":"annotshot","items":[],"items":[]}'),
        (["base.png"], b"\xff"),
    ]:
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("project.json", raw)
            for name in names:
                z.writestr(name, source.read_bytes())
        with pytest.raises(ValueError):
            inspect(path)
    monkeypatch.setattr(engine, "MAX_META", 60)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.json", b'{"format":"annotshot","items":[]}' + b" " * 20_000)
        z.writestr("base.png", source.read_bytes())
    with pytest.raises(ValueError):
        inspect(path)
    path.write_bytes(b"broken archive")
    with pytest.raises(ValueError):
        inspect(path)


def test_damage_and_pixel_limits_before_decode(source):
    good = source.read_bytes()
    for data in (b"not PNG", good[:-1], good[:16] + struct.pack(">II", 8192, 8192) + good[24:]):
        source.write_bytes(data)
        with pytest.raises(ValueError):
            inspect(source)


def test_png_discards_private_comments_and_transparent_colors(source):
    original = QImage(40, 40, QImage.Format_ARGB32)
    original.fill(QColor(0, 0, 255, 0))
    original.setText("Comment", "private")
    source.write_bytes(png_bytes(original))
    meta, png, archive = edit(source, [add("rect", box=[2, 2, 12, 12])])
    assert image(png).pixelColor(34, 35) == QColor("white")
    base = Document.load_bytes(archive, "editable.annotshot").base
    assert not base.textKeys() and base.pixelColor(34, 35) == QColor("white")
    assert all(type(n) is int for n in meta["items"][0]["box"])


def test_refuse_path_that_would_be_expensive_to_stroke(source, white):
    points = [[0, 0], [65535, 65535]] * 20
    path = project(source.with_suffix(".annotshot"), white, [dict(type="pen", points=points)])
    with pytest.raises(ValueError, match="complex"):
        inspect(path)


def test_large_report_and_wording_only_revision_keep_personal_style(qapp, tmp_path):
    base = QImage(2880, 1300, QImage.Format_RGB32)
    base.fill(QColor("white"))
    source = tmp_path / "chart.png"
    source.write_bytes(png_bytes(base))
    _, _, data = edit(source, [
        add("rect", box=[1905, 775, 294, 380]),
        add("callout", box=[1680, 480, 780, 160], to=[2050, 780],
            text="Why did orders fall?")])
    path = tmp_path / "report.annotshot"
    path.write_bytes(data)
    doc = Document.load(path)
    rect, note = doc.annotation_items()
    assert rect.props["stroke_width"] == 6
    assert note.props["font_px"] >= 40 and note.props["bold"]
    assert note.geom()[3] == 160
    assert doc.set_props([note], {"text_color": "#18334A", "italic": True, "align": "right"})
    doc.save(path)
    before = doc.to_dict()
    _, preview, data = edit(path, [dict(op="set_text", id=1, text="Check May")])
    revised = tmp_path / "revised.annotshot"
    revised.write_bytes(data)
    reopened = Document.load(revised)
    before["items"][1]["text"] = "Check May"
    assert reopened.to_dict() == before
    assert reopened.render_image().convertToFormat(QImage.Format_RGB32) == image(preview)


def test_wording_only_validates_target_text_and_bottom_edge(qapp, white, tmp_path):
    path = project(tmp_path / "note.annotshot", white, [
        dict(type="rect", rect=[10, 10, 50, 50]),
        dict(type="text", rect=[10, 290, 150, 70], text="Test")])
    original = path.read_bytes()
    for i, text in [(0, "A"), (1, " "), (1, None), (1, "too long " * 40)]:
        with pytest.raises(ValueError):
            edit(path, [dict(op="set_text", id=i, text=text)])
    assert path.read_bytes() == original
