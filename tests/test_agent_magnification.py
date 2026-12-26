"""Adjustable magnification for assistant edits, saved files and inspection."""
import math

import pytest
from PySide6.QtCore import QPointF, QRectF

from annotshot import agent_skills
from annotshot.agent_settings import Launcher
from annotshot.items import MagnifyItem
from annotshot.scene import Document, png_bytes
from test_agent_document import add as change, edit, inspect, project, source


def lens(zoom=..., **kwargs):
    if zoom is not ...:
        kwargs["zoom"] = zoom
    return change("magnify", **kwargs)


def clear(box, point, zoom):
    x, y, w, _ = box
    return math.hypot(point[0] - x - w / 2, point[1] - y - w / 2) > w / 2 + w / (2 * zoom)


def test_zoom_is_optional_and_defaults_to_three(source):
    assert MagnifyItem.DEFAULT_ZOOM == 3
    meta, _, _ = edit(source, [lens(**{"from": [300, 280]}, box=[160, 8, 180, 180])])
    assert meta["items"][0]["zoom"] == 3
    automatic, _, _ = edit(source, [lens(**{"from": [25, 28]})])
    assert automatic["items"][0]["zoom"] == 3


@pytest.mark.parametrize("zoom", [1, 2, 3, 7, 10])
def test_zoom_levels_round_trip_through_a_saved_project(source, tmp_path, zoom):
    original = source.read_bytes()
    meta, preview, data = edit(source, [lens(zoom, **{"from": [300, 200]}, box=[40, 20, 180, 180])])
    assert meta["items"][0]["zoom"] == zoom
    assert source.read_bytes() == original
    path = tmp_path / "zoom.annotshot"
    path.write_bytes(data)
    doc = Document.load(path)
    saved, = doc.annotation_items()
    assert saved.props["zoom"] == zoom
    assert png_bytes(doc.render_image()) == preview
    assert inspect(path)[0]["items"] == meta["items"]
    after, _, again = edit(path, [change("rect", box=[400, 20, 60, 60])])
    assert after["items"][0]["zoom"] == zoom
    path.write_bytes(again)
    assert inspect(path)[0]["items"][0]["zoom"] == zoom


def test_zoom_changes_the_rendered_lens(source):
    previews = {z: edit(source, [lens(z, **{"from": [300, 200]}, box=[40, 20, 180, 180])])[1]
                for z in (1, 10)}
    assert previews[1] != previews[10]


def test_replace_sets_and_does_not_inherit_zoom(source, tmp_path):
    _, _, data = edit(source, [lens(6, **{"from": [300, 200]}, box=[40, 20, 180, 180])])
    path = tmp_path / "six.annotshot"
    path.write_bytes(data)
    assert inspect(path)[0]["items"][0]["zoom"] == 6
    mark = {"type": "magnify", "from": [300, 200], "box": [40, 20, 180, 180]}
    new, _, _ = edit(path, [{"op": "replace", "id": 0, "mark": dict(mark, zoom=9)}])
    assert new["items"][0]["zoom"] == 9
    fresh, _, _ = edit(path, [{"op": "replace", "id": 0, "mark": mark}])
    assert fresh["items"][0]["zoom"] == 3


@pytest.mark.parametrize("bad", [0, 11, -1, 100, True, False, 3.0, 2.5, "3", "", None, [3], {"z": 3}])
def test_invalid_zoom_is_refused_without_partial_edits(source, bad):
    with pytest.raises(ValueError):
        edit(source, [change("rect", box=[10, 10, 60, 60]),
                      lens(**{"from": [200, 15]}, box=[300, 20, 120, 120], zoom=bad)])
    with pytest.raises(ValueError):
        edit(source, [lens(**{"from": [200, 15]}, zoom=bad)])


def test_zoom_is_only_for_magnifiers(source):
    with pytest.raises(ValueError):
        edit(source, [change("rect", box=[10, 10, 60, 60], zoom=3)])


@pytest.mark.parametrize("zoom", range(1, 11))
def test_automatic_placement_uses_the_zoom(source, zoom):
    point = (25, 28)
    meta, _, _ = edit(source, [lens(zoom, **{"from": list(point)})])
    box = meta["items"][0]["box"]
    expected = MagnifyItem.placement(QPointF(*point), QRectF(0, 0, 640, 360), zoom=zoom)
    assert box == [int(v) for v in expected[:4]]
    assert box[0] >= 0 and box[1] >= 0 and box[0] + box[2] <= 640 and box[1] + box[3] <= 360
    assert clear(box, point, zoom)


def test_source_clearance_follows_zoom(source):
    # The lens has radius 60 and its centre is at (260, 160). Its view of the
    # source needs more than 60 + 60 / zoom px between the two centres.
    box = [200, 100, 120, 120]
    with pytest.raises(ValueError, match="clear"):
        edit(source, [lens(1, **{"from": [360, 160]}, box=box)])
    for zoom in (3, 10):
        meta, _, _ = edit(source, [lens(zoom, **{"from": [360, 160]}, box=box)])
        assert meta["items"][0]["zoom"] == zoom
    # Exactly touching is still too close: 90 px at 2×, 80 px at 3×.
    with pytest.raises(ValueError, match="clear"):
        edit(source, [lens(2, **{"from": [350, 160]}, box=box)])
    edit(source, [lens(3, **{"from": [350, 160]}, box=box)])
    with pytest.raises(ValueError, match="clear"):
        edit(source, [lens(3, **{"from": [340, 160]}, box=box)])
    with pytest.raises(ValueError, match="clear"):
        edit(source, [lens(10, **{"from": [326, 160]}, box=box)])
    edit(source, [lens(10, **{"from": [327, 160]}, box=box)])


def test_existing_geometry_and_count_rules_hold_at_every_zoom(source):
    for zoom in (1, 3, 10):
        for bad in (lens(zoom, **{"from": [0, 0]}, box=[320, 20, 120, 100]),
                    lens(zoom, **{"from": [0, 0]}, box=[320, 20, 20, 20]),
                    lens(zoom, **{"from": [640, 15]}),
                    lens(zoom, **{"from": [200, 15]}, box=[600, 20, 120, 120])):
            with pytest.raises(ValueError):
                edit(source, [bad])
    with pytest.raises(ValueError, match="16"):
        edit(source, [lens(5, **{"from": [16, 30]})] * 17)


def test_zoom_works_after_expanding_the_canvas(source):
    meta, _, _ = edit(source, [{"op": "expand", "margins": [0, 200, 0, 0]},
                               lens(8, **{"from": [300, 280]}, box=[160, 8, 180, 180])])
    assert meta["items"][0]["zoom"] == 8 and meta["items"][0]["from"] == [300, 280]


def saved(tmp_path, white, **fields):
    entry = dict(type="magnify", rect=[160, 8, 180, 180], source=[300, 280], **fields)
    return project(tmp_path / "saved.annotshot", white, [entry])


def test_older_projects_without_zoom_remain_valid(tmp_path, white):
    path = saved(tmp_path, white)
    meta, preview, _ = inspect(path)
    assert meta["items"][0]["zoom"] == 3 and meta["items"][0]["from"] == [300, 280]
    assert preview == png_bytes(Document.load(path).render_image())
    after, _, data = edit(path, [change("rect", box=[400, 20, 60, 60])])
    assert after["items"][0]["zoom"] == 3
    path.write_bytes(data)
    assert inspect(path)[0]["items"][0]["zoom"] == 3


@pytest.mark.parametrize("zoom", [1, 4, 10])
def test_saved_zoom_is_reported(tmp_path, white, zoom):
    path = saved(tmp_path, white, zoom=zoom)
    assert inspect(path)[0]["items"][0]["zoom"] == zoom


@pytest.mark.parametrize("bad", [0, 11, -3, 1000, True, False, 3.0, 4.5, "3", None, [], {}])
def test_strict_validation_rejects_bad_saved_zoom(tmp_path, white, bad):
    path = saved(tmp_path, white, zoom=bad)
    with pytest.raises(ValueError, match="supported"):
        inspect(path)
    with pytest.raises(ValueError, match="supported"):
        edit(path, [change("rect", box=[400, 20, 60, 60])])


def test_zoom_is_not_accepted_on_other_saved_marks(tmp_path, white):
    path = project(tmp_path / "other.annotshot", white,
                   [dict(type="rect", rect=[10, 10, 60, 60], zoom=3)])
    with pytest.raises(ValueError, match="supported"):
        inspect(path)


def test_skill_documents_zoom_and_older_version_fallback():
    body = agent_skills.render(Launcher(
        kind="app", argv=("/Applications/Annotshot.app/Contents/MacOS/Annotshot",)),
        "0.4.7", windows=False)
    assert "magnify_zoom" in body and '"zoom":5' in body
    assert "1 to 10" in body and "older Annotshot" in body
    assert body.index("magnify_zoom") > body.index("lists magnify")
