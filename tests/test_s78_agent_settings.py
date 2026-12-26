"""s78: the switches, launcher discovery and the connection test. No Qt. The
dispatcher is a small stand-in script; settings are
a stub, the environment a dict, every folder a test folder."""
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from annotshot import agent_settings as ag

RECEIPT = {"ok": True, "protocol": 1, "app_version": "0.4.7",
           "enabled": False, "capture_enabled": False}


@pytest.fixture(autouse=True)
def no_real_machine(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "real-home-guard"))
    monkeypatch.delenv(ag.ENV_DISABLE, raising=False)


class Settings:
    """What the page needs of QSettings: value(type=bool), setValue, sync, status."""
    class Status:
        NoError = 0
        AccessError = 1

    def __init__(self, **values):
        self.data, self.synced, self._status = dict(values), 0, 0

    def value(self, key, default=None, type=None):
        return self.data.get(key, default)

    def setValue(self, key, value):
        self.data[key] = value

    def sync(self):
        self.synced += 1

    def status(self):
        return self._status


# -- switches -----------------------------------------------------------------
def test_defaults_are_off_and_capture_needs_commands():
    assert ag.read_flags(Settings()) == (False, False)
    assert ag.read_flags(Settings(**{ag.CAPTURE_KEY: True})) == (False, False)
    assert ag.read_flags(Settings(**{ag.ENABLED_KEY: True, ag.CAPTURE_KEY: True})) == (True, True)


def test_commands_off_forces_capture_off_and_on_never_brings_it_back():
    s = Settings()
    assert ag.set_commands(s, True)
    assert ag.set_capture(s, True) and ag.read_flags(s) == (True, True)
    assert ag.set_commands(s, False) and s.data[ag.CAPTURE_KEY] is False
    assert ag.set_commands(s, True)
    assert ag.read_flags(s) == (True, False)            # no hidden re-enable
    s.data[ag.CAPTURE_KEY] = True                       # a stale value
    assert ag.set_commands(s, True) and s.data[ag.CAPTURE_KEY] is False


def test_capture_cannot_be_set_while_commands_are_off():
    s = Settings()
    assert ag.set_capture(s, True) and s.data[ag.CAPTURE_KEY] is False


def test_saves_are_flushed_and_failure_reported():
    s = Settings()
    ag.set_commands(s, True)
    assert s.synced == 1
    s._status = 1
    assert ag.set_commands(s, True) is False


@pytest.mark.parametrize("value,expected", [("1", True), (" 1 ", True), ("0", False),
                                            ("", False), ("true", False)])
def test_environment_disable_is_exactly_one(value, expected):
    assert ag.environment_disabled({ag.ENV_DISABLE: value}) is expected
    assert ag.environment_disabled({}) is False


def test_environment_defaults_to_the_process(monkeypatch):
    monkeypatch.setenv(ag.ENV_DISABLE, "1")
    assert ag.environment_disabled() is True


# -- launcher discovery -------------------------------------------------------
def test_store_alias_is_the_stable_localappdata_path(tmp_path):
    apps = tmp_path / "Local App" / "Microsoft" / "WindowsApps"
    apps.mkdir(parents=True)
    (apps / ag.STORE_ALIAS).write_bytes(b"")
    found = ag.find_launcher(platform="win32", packaged_app=True, frozen=True,
                             executable=r"C:\Program Files\WindowsApps\Annotshot_0.4.7\Annotshot.exe",
                             env={"LOCALAPPDATA": str(tmp_path / "Local App")})
    assert found.kind == "store-alias" and found.available
    assert found.argv == (str(apps / "annotshot-agent.exe"),)
    assert "WindowsApps\\Annotshot" not in found.shown       # never the versioned path


def test_store_alias_off_is_explained_not_hidden(tmp_path):
    found = ag.find_launcher(platform="win32", packaged_app=True, frozen=True, executable="x",
                             env={"LOCALAPPDATA": str(tmp_path)})
    assert found.kind == "store-alias" and not found.available
    assert "App execution aliases" in found.note and "annotshot-agent.exe" in found.note


def test_store_falls_back_to_home_when_localappdata_is_missing(tmp_path):
    found = ag.find_launcher(platform="win32", packaged_app=True, env={}, home=tmp_path)
    assert found.argv[0].startswith(str(tmp_path / "AppData" / "Local" / "Microsoft"))
    relative = ag.find_launcher(platform="win32", packaged_app=True,
                                env={"LOCALAPPDATA": "relative"}, home=tmp_path)
    assert relative.argv == found.argv


def test_unpackaged_windows_and_mac_use_the_actual_executable(tmp_path):
    exe = tmp_path / "Annotshot App" / "Annotshot.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    win = ag.find_launcher(platform="win32", packaged_app=False, frozen=True, executable=str(exe))
    assert (win.kind, win.argv, win.cwd) == ("app", (str(exe),), None)
    mac_exe = tmp_path / "Annotshot.app" / "Contents" / "MacOS" / "Annotshot"
    mac_exe.parent.mkdir(parents=True)
    mac_exe.write_bytes(b"")
    mac = ag.find_launcher(platform="darwin", packaged_app=False, frozen=True,
                           executable=str(mac_exe))
    assert (mac.kind, mac.argv) == ("mac-bundle", (str(mac_exe),))


def test_translocated_mac_app_requests_a_permanent_install(tmp_path):
    exe = tmp_path / "AppTranslocation" / "random" / "Annotshot.app" / "Contents" / "MacOS" / "Annotshot"
    exe.parent.mkdir(parents=True)
    exe.touch()
    launcher = ag.find_launcher(platform="darwin", packaged_app=False, frozen=True, executable=str(exe))
    assert launcher.kind == "mac-transient" and not launcher.available
    assert "Applications" in launcher.note


def test_mac_app_on_mounted_volume_offers_move_instead_of_skill(monkeypatch, tmp_path):
    exe = Path(tmp_path.anchor) / "Volumes" / "Installer" / "Annotshot.app" / "Contents" / "MacOS" / "Annotshot"
    monkeypatch.setattr(ag.os.path, "isfile", lambda path: path == str(exe))
    launcher = ag.find_launcher(platform="darwin", packaged_app=False, frozen=True, executable=str(exe))
    assert launcher.kind == "mac-transient" and not launcher.available
    assert "Move Annotshot to Applications" in launcher.note


def test_a_frozen_app_whose_executable_is_gone_has_no_launcher(tmp_path):
    assert ag.find_launcher(platform="darwin", packaged_app=False, frozen=True,
                            executable=str(tmp_path / "gone")) is None
    assert ag.find_launcher(platform="linux", packaged_app=False, frozen=True,
                            executable="relative/Annotshot") is None


def test_source_uses_the_interpreter_m_annotshot_from_the_package_folder(tmp_path):
    root = tmp_path / "My Checkout"
    (root / "annotshot").mkdir(parents=True)
    (root / "annotshot" / "__main__.py").write_text("")
    py = tmp_path / "bin" / "python"
    py.parent.mkdir()
    py.write_text("#!/bin/sh\n")
    py.chmod(0o755)
    found = ag.find_launcher(platform="linux", packaged_app=False, frozen=False,
                             executable=str(py), source_root=root)
    assert (found.kind, found.argv, found.cwd) == ("source", (str(py), "-m", "annotshot"), str(root))
    # not available when the interpreter or the package is not really there
    assert ag.find_launcher(platform="linux", packaged_app=False, frozen=False,
                            executable=str(tmp_path / "nope"), source_root=root) is None
    assert ag.find_launcher(platform="linux", packaged_app=False, frozen=False,
                            executable=str(py), source_root=tmp_path / "empty") is None
    if os.name != "nt":
        py.chmod(0o644)
        assert ag.find_launcher(platform="linux", packaged_app=False, frozen=False,
                                executable=str(py), source_root=root) is None


def test_this_checkout_is_a_valid_source_launcher():
    found = ag.find_launcher(platform=sys.platform, packaged_app=False, frozen=False)
    assert found is not None and found.argv[1:] == ("-m", "annotshot")
    assert (Path(found.cwd) / "annotshot" / "__main__.py").is_file()


@pytest.mark.parametrize("bad", ["/x/a`b/Annotshot", "/x/a\nb/Annotshot"])
def test_unsafe_launcher_paths_are_not_offered(bad):
    assert ag.find_launcher(platform="linux", packaged_app=False, frozen=True, executable=bad) is None


# -- receipts -----------------------------------------------------------------
def receipt_bytes(**changes):
    data = dict(RECEIPT)
    data.update(changes)
    return json.dumps(data).encode()


def test_valid_receipt_is_read_with_effective_flags():
    r = ag.parse_receipt(receipt_bytes(enabled=True))
    assert (r.state, r.app_version, r.enabled, r.capture_enabled) == ("ok", "0.4.7", True, False)
    assert ag.parse_receipt(b"\xef\xbb\xbf" + receipt_bytes()).state == "ok"


@pytest.mark.parametrize("raw", [
    b"not json", b"[]", b"\xff", b'{"ok":"yes"}', receipt_bytes(protocol=2),
    receipt_bytes(protocol=True), receipt_bytes(app_version=7), receipt_bytes(enabled="no"),
    json.dumps({k: v for k, v in RECEIPT.items() if k != "capture_enabled"}).encode(),
    b" " * (ag.RECEIPT_MAX + 1)])
def test_malformed_receipts_are_bad_not_ok(raw):
    assert ag.parse_receipt(raw).state == "bad_receipt"


def test_an_app_error_is_reported_with_its_message_and_no_control_characters():
    r = ag.parse_receipt(json.dumps({"ok": False, "protocol": 1, "error": "disabled",
                                     "message": "Turn on\nAssistants\x1b[31m"}).encode())
    assert r.state == "app_error" and "Turn on Assistants" in r.message and "\x1b" not in r.message


# -- the probe, against a stand-in dispatcher ---------------------------------
def dispatcher(tmp_path, mode="ok", body=None):
    folder = tmp_path / "Dispatcher Dir"                 # a space in the launcher path
    folder.mkdir(exist_ok=True)
    script = folder / "fake agent.py"
    script.write_text(f"""
import json, os, sys, time
args = sys.argv[1:]
json.dump(args, open(os.path.join({str(folder)!r}, "args.json"), "w"))
job = args[1]
request = json.load(open(job, encoding="utf-8"))
json.dump(dict(request, cwd=os.getcwd(), stdin_closed=sys.stdin.read() == ""),
          open(os.path.join({str(folder)!r}, "request.json"), "w"))
out = os.path.splitext(job)[0] + ".result"
mode = {mode!r}
if mode == "hang":
    time.sleep(60)
elif mode == "slow":
    time.sleep(0.5)
if mode in ("ok", "slow"):
    os.mkdir(out)          # a result folder that already exists is a conflict
    open(os.path.join(out, "result.json"), "w", encoding="utf-8").write({(body or json.dumps(RECEIPT))!r})
sys.exit(3 if mode == "silent" else 0)
""", encoding="utf-8")
    return ag.Launcher("app", (sys.executable, "-I", str(script))), folder


def run(launcher, **kw):
    kw.setdefault("timeout", 20.0)
    kw.setdefault("grace", 1.0)
    return ag.run_probe(launcher, **kw)


def leftovers(monkeypatch, tmp_path):
    """Make every temp folder land in a folder we can inspect afterwards."""
    root = tmp_path / "tmp-root"
    root.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(root))
    return root


def test_probe_succeeds_sends_exactly_the_request_and_leaks_nothing(tmp_path, monkeypatch):
    root = leftovers(monkeypatch, tmp_path)
    launcher, folder = dispatcher(tmp_path)
    result = run(launcher)
    assert (result.state, result.app_version, result.enabled) == ("ok", "0.4.7", False)
    args = json.loads((folder / "args.json").read_text())
    assert args[0] == "--agent" and len(args) == 2 and args[1].endswith("job.json")
    assert Path(args[1]).is_absolute()
    request = json.loads((folder / "request.json").read_text())
    assert request == dict(version=1, action="probe", cwd=request["cwd"], stdin_closed=True)
    assert list(root.iterdir()) == []                    # private folder removed


def test_probe_reads_a_slow_receipt_and_an_error_receipt(tmp_path):
    launcher, _ = dispatcher(tmp_path, "slow")
    assert run(launcher).state == "ok"
    bad = json.dumps({"ok": False, "protocol": 1, "error": "disabled", "message": "Off"})
    launcher, _ = dispatcher(tmp_path, "ok", body=bad)
    assert run(launcher).state == "app_error"
    launcher, _ = dispatcher(tmp_path, "ok", body="{not json")
    assert run(launcher).state == "bad_receipt"


def test_probe_without_a_receipt_fails_and_does_not_hang(tmp_path):
    launcher, _ = dispatcher(tmp_path, "silent")
    started = time.monotonic()
    result = run(launcher)
    assert result.state == "no_receipt" and "exit code 3" in result.message
    assert time.monotonic() - started < 10


def test_probe_times_out_and_kills_the_process(tmp_path, monkeypatch):
    root = leftovers(monkeypatch, tmp_path)
    launcher, _ = dispatcher(tmp_path, "hang")
    started = time.monotonic()
    result = run(launcher, timeout=1.0, grace=0.3)
    assert result.state == "timeout" and "1 seconds" in result.message
    assert time.monotonic() - started < 15
    assert list(root.iterdir()) == []


def test_probe_cancel_stops_it(tmp_path):
    launcher, _ = dispatcher(tmp_path, "hang")
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    assert run(launcher, cancel=cancel, grace=0.3).state == "cancelled"


def test_probe_missing_command_is_not_found_and_uses_the_alias_note(tmp_path):
    gone = ag.Launcher("app", (str(tmp_path / "nothing"),))
    assert run(gone).state == "not_found"
    off = ag.Launcher("store-alias", (str(tmp_path / "annotshot-agent.exe"),), None, False, ag.ALIAS_OFF)
    assert run(off).message == ag.ALIAS_OFF


def test_probe_that_cannot_start_is_launch_failed(tmp_path):
    notexec = tmp_path / "plain.txt"
    notexec.write_text("x")
    if os.name != "nt":
        assert run(ag.Launcher("app", (str(notexec),))).state == "launch_failed"


def test_probe_never_uses_a_shell(tmp_path):
    seen = {}

    def popen(argv, **kw):
        seen.update(argv=argv, **kw)
        raise OSError(13, "stop here")
    odd = ag.Launcher("app", ("/Apps/My App; rm -rf x/Annotshot",))
    assert run(odd, popen=popen).state == "launch_failed"
    assert seen["shell"] is False and isinstance(seen["argv"], list)
    assert seen["argv"][0] == "/Apps/My App; rm -rf x/Annotshot" and seen["argv"][1] == "--agent"


def test_probe_handle_delivers_once_on_its_own_thread_and_cancel_silences_it(tmp_path):
    launcher, _ = dispatcher(tmp_path)
    got, event = [], threading.Event()

    def done(result):
        got.append((result, threading.current_thread() is not threading.main_thread()))
        event.set()
    handle = ag.start_probe(launcher, done, grace=1.0)
    assert event.wait(20) and got[0][0].state == "ok" and got[0][1]
    launcher, _ = dispatcher(tmp_path, "hang")
    quiet = []
    handle = ag.start_probe(launcher, quiet.append, grace=0.3)
    time.sleep(0.3)
    handle.cancel()
    handle._thread.join(15)
    assert quiet == [] and not handle._thread.is_alive()


# -- words --------------------------------------------------------------------
def ok(**kw):
    return ag.ProbeResult("ok", "x", **dict(dict(app_version="0.4.7", enabled=False,
                                                capture_enabled=False), **kw))


def test_describe_separates_the_app_answer_from_the_assistants():
    said = ag.describe(ok(), enabled=False, capture=False, version="0.4.7")
    assert "Annotshot 0.4.7 answered" in said and "Commands off, screen capture off" in said
    assert "Turn on commands above" in said
    assert "cannot see whether an assistant has loaded its skill" in said


def test_describe_flags_other_versions_and_disagreeing_settings():
    other = ag.describe(ok(app_version="0.4.6"), enabled=False, capture=False, version="0.4.7")
    assert "not this version (0.4.7)" in other
    clash = ag.describe(ok(), enabled=True, capture=False, version="0.4.7")
    assert "does not match the switches shown here" in clash and ag.ENV_DISABLE in clash
    on = ag.describe(ok(enabled=True), enabled=True, capture=False, version="0.4.7")
    assert "Turn on commands" not in on and "does not match" not in on


def test_describe_failure_is_the_failure_message():
    failed = ag.ProbeResult("timeout", "No answer within 30 seconds.")
    assert ag.describe(failed, enabled=True, capture=True) == "No answer within 30 seconds."
