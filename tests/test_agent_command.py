"""Public command contract. All pictures and preferences are disposable."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage

from annotshot import __version__, agent, agent_io, agent_capture
from annotshot.__main__ import run
from annotshot.scene import Document


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    monkeypatch.delenv("ANNOTSHOT_DISABLE_AGENTS", raising=False)
    def factory(*args):
        return QSettings(str(tmp_path / "private.ini"), QSettings.IniFormat)
    monkeypatch.setattr(agent, "QSettings", factory)
    return factory()


@pytest.fixture
def picture():
    image = QImage(640, 300, QImage.Format_RGB32)
    image.fill(0xffeeeeee)
    return image


def ask(folder, action, name="job", **kwargs):
    path = folder / (name + ".json")
    path.write_text(json.dumps(dict(version=1, action=action, **kwargs)), encoding="utf-8")
    code = run(["--agent", str(path)])
    receipt = json.loads((path.with_suffix(".result") / "result.json").read_bytes())
    assert receipt["protocol"] == 1 and receipt["app_version"] == __version__
    assert code == (0 if receipt["ok"] else 1), receipt
    return receipt


@pytest.mark.parametrize("capture", [False, True], ids=["file", "capture"])
def test_windows_selects_native_qt_before_starting_an_application(monkeypatch, tmp_path, capture):
    from PySide6 import QtWidgets
    from annotshot import typefaces

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("QT_QPA_FONTDIR", str(tmp_path / "bad-fonts"))
    monkeypatch.setattr(agent, "sys", SimpleNamespace(platform="win32", argv=["Annotshot", "--agent", "job"]))
    observed = []
    application = Mock()

    def start(argv):
        observed.append((argv, os.environ.get("QT_QPA_PLATFORM"), os.environ.get("QT_QPA_FONTDIR")))
        return application

    factory = Mock(side_effect=start)
    factory.instance.return_value = None
    monkeypatch.setattr(QtWidgets, "QApplication", factory)
    monkeypatch.setattr(typefaces, "load_bundled", lambda: None)
    assert agent._application(capture) is application
    assert observed == [(["Annotshot"], "windows", None)]


def test_probe_from_outside_checkout(tmp_path):
    # The environment switch forces off, so even this subprocess never reads
    # the local profile. Use a filename with punctuation and Unicode.
    path = tmp_path / "A & B π.json"
    path.write_bytes(b'{"version":1,"action":"probe"}')
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]),
               ANNOTSHOT_DISABLE_AGENTS="1")
    subprocess.run([sys.executable, "-m", "annotshot", "--agent", str(path)],
                   check=True, cwd=tmp_path, env=env, timeout=40)
    result = json.loads((path.with_suffix(".result") / "result.json").read_bytes())
    assert result == dict(ok=True, enabled=False, capture_enabled=False,
                          edit_features=["expand", "magnify", "magnify_zoom"],
                          packaged=False, protocol=1, app_version=__version__,
                          window_suggestion=agent_capture.macos._window_library() is not None)


def test_disabled_defaults_and_independent_capture(tmp_path, prefs, monkeypatch):
    monkeypatch.setattr(agent_capture, "choose", lambda *_: pytest.fail("unexpected picker"))
    assert not ask(tmp_path, "probe")["enabled"]
    assert ask(tmp_path, "capture", "named-disabled",
               window={"app": "Preview", "title": "Orders.png"})["error"] == "disabled"
    assert ask(tmp_path, "inspect", "disabled", input="absent")["error"] == "disabled"
    prefs.setValue("agents/enabled", True)
    prefs.sync()
    assert ask(tmp_path, "probe", "on")["enabled"]
    assert ask(tmp_path, "capture", "deny")["error"] == "disabled"
    prefs.setValue("agents/capture", True)
    prefs.sync()
    assert ask(tmp_path, "probe", "both")["capture_enabled"]
    monkeypatch.setenv("ANNOTSHOT_DISABLE_AGENTS", "1")
    assert ask(tmp_path, "capture", "blocked")["error"] == "disabled"
    assert not ask(tmp_path, "probe", "off")["enabled"]


@pytest.mark.parametrize("value", [False, "false", "0", "broken", 42])
def test_bad_permission_fails_closed(tmp_path, prefs, value):
    prefs.setValue("agents/enabled", value)
    prefs.setValue("agents/capture", True)
    prefs.sync()
    p = ask(tmp_path, "probe")
    assert not p["enabled"] and not p["capture_enabled"]


def test_real_roundtrip_and_stale_edit(tmp_path, prefs, qapp, picture):
    prefs.setValue("agents/enabled", True)
    prefs.sync()
    original = tmp_path / "Report.png"
    assert picture.save(str(original))
    source = original.read_bytes()
    inspected = ask(tmp_path, "inspect", input=str(original))
    assert inspected["ok"] and inspected["items"] == [] and "project" not in inspected
    assert inspected["sha256"] == hashlib.sha256(source).hexdigest()
    change = dict(op="add", mark=dict(type="text", box=[20, 20, 480, 100], text="Check May"))
    job = dict(input=str(original), sha256=inspected["sha256"], changes=[change])
    edited = ask(tmp_path, "edit", "annotate", **job)
    assert edited["ok"], edited
    assert edited["items"][0]["text"] == "Check May"
    assert original.read_bytes() == source
    project = Path(edited["project"])
    assert edited["sha256"] == hashlib.sha256(project.read_bytes()).hexdigest()
    again = ask(tmp_path, "inspect", "reopen", input=str(project))
    assert again["items"] == edited["items"]
    assert not QImage(edited["preview"]).isNull()
    assert len(Document.load(project).annotation_items()) == 1
    picture.fill(0xff333333)
    assert picture.save(str(original))
    stale = ask(tmp_path, "edit", "stale", **job)
    assert not stale["ok"]
    assert [p.name for p in (tmp_path / "stale.result").iterdir()] == ["result.json"]


@pytest.mark.parametrize("target", [None, {"app": "Preview", "title": "Screenshot 8.30\u202fAM.png"},
                                    {"app": "Preview", "title": "Quarterly\u00a0orders.png"}])
@pytest.mark.parametrize("outcome", ["approve", "cancel", "deny", "revoke"])
def test_one_capture_only_after_approval(tmp_path, prefs, qapp, picture, monkeypatch, outcome, target):
    prefs.setValue("agents/enabled", True)
    prefs.setValue("agents/capture", True)
    prefs.sync()
    def choose(destination, window):
        assert window == target
        assert destination.samefile(tmp_path / "job.result")
        assert not list(destination.iterdir())
        if outcome == "cancel":
            return None
        if outcome == "deny":
            raise RuntimeError("Screen permission denied")
        if outcome == "revoke":
            prefs.setValue("agents/capture", False)
            prefs.sync()
        return picture
    monkeypatch.setattr(agent_capture, "choose", choose)
    result = ask(tmp_path, "capture", **({"window": target} if target else {}))
    if outcome == "approve":
        assert result["ok"] and result["items"] == []
        assert Path(result["project"]).is_file() and Path(result["preview"]).is_file()
    else:
        assert not result["ok"]
        assert [p.name for p in (tmp_path / "job.result").iterdir()] == ["result.json"]


@pytest.mark.parametrize("body", [b"[]", b'{"version":true,"action":"probe"}',
    b'{"version":1,"action":"probe","action":"capture"}', b'{"version":1,"action":"capture","approve":true}',
    b'{"version":1,"action":"inspect","input":NaN}', b'{"version":1,"action":"send"}', b"\xff"])
def test_invalid_requests_get_no_picture(tmp_path, prefs, body):
    path = tmp_path / "bad.json"
    path.write_bytes(body)
    assert run(["--agent", str(path)]) == 1
    result = json.loads((tmp_path / "bad.result" / "result.json").read_bytes())
    assert not result["ok"] and result["error"] == "invalid_request"


@pytest.mark.parametrize("bad", [None, {}, "Orders", {"app": "Preview"},
    {"app": "Preview", "title": "a\u202eb"}, {"app": "a" * 257, "title": "Report"},
    {"app": 1, "title": "Report"}, {"app": "Preview", "title": "  "},
    {"app": "Preview", "title": "Report", "auto_approve": True}])
def test_malformed_suggestion_never_starts_capture(tmp_path, prefs, monkeypatch, bad):
    monkeypatch.setattr(agent, "_execute", lambda *_: pytest.fail("invalid request executed"))
    receipt = ask(tmp_path, "capture", window=bad)
    assert receipt["error"] == "invalid_request"
    assert [p.name for p in (tmp_path / "job.result").iterdir()] == ["result.json"]


def test_no_overwrite_or_option_fallthrough(tmp_path, prefs):
    result = ask(tmp_path, "probe")
    path = str(tmp_path / "job.json")
    assert run(["--agent", path]) == 2
    assert run(["--agent", path, "--check"]) == 2
    assert run(["--version", "--agent"]) == 2
    assert run(["--agent", "relative.json"]) == 2
    assert json.loads((tmp_path / "job.result" / "result.json").read_bytes()) == result


def test_io_size_and_exclusive_publication(tmp_path):
    job = tmp_path / "test.json"
    job.write_bytes(b"abc")
    with pytest.raises(ValueError):
        agent_io.read_bytes(str(job), 2)
    assert agent_io.read_bytes(str(job), 3) == b"abc"
    with agent_io.new_result(job) as root:
        agent_io.publish(root, "preview.png", b"first")
        with pytest.raises(OSError):
            agent_io.publish(root, "preview.png", b"second")
    assert (tmp_path / "test.result" / "preview.png").read_bytes() == b"first"


@pytest.mark.skipif(os.name == "nt", reason="Creating symlinks needs a privileged Windows test profile")
def test_no_symlink_fifo_or_redirected_results(tmp_path):
    safe = tmp_path / "real"
    safe.mkdir()
    (safe / "source").write_bytes(b"abc")
    (tmp_path / "alias").symlink_to(safe, target_is_directory=True)
    (safe / "link").symlink_to(safe / "source")
    os.mkfifo(safe / "pipe")
    for path in (tmp_path / "alias" / "source", safe / "link", safe / "pipe"):
        with pytest.raises(ValueError):
            agent_io.read_bytes(str(path), 100)
    with agent_io.new_result(safe / "job.json") as root:
        root.folder.rename(safe / "moved")
        root.folder.symlink_to(tmp_path, target_is_directory=True)
        with pytest.raises(OSError):
            agent_io.publish(root, "preview.png", b"secret")
        assert not (tmp_path / "preview.png").exists()
