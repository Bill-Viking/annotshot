"""Settings for local assistants: the two switches, the command an assistant
would run, and a connection test. No Qt widgets here (the page is in
settings_dialog); everything takes its inputs explicitly so tests can isolate
settings, home folder, environment and processes.

Settings are the window's own QSettings (Annotshot/Annotshot):
  agents/enabled   local commands; default false
  agents/capture   one user-approved screen capture; default false, needs enabled
The environment variable ANNOTSHOT_DISABLE_AGENTS=1 turns both off whatever
is saved (the dispatcher enforces it; this page shows it). Nothing here
re-enables a switch the person turned off.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from . import __version__, packaged

ENABLED_KEY = "agents/enabled"
CAPTURE_KEY = "agents/capture"
ENV_DISABLE = "ANNOTSHOT_DISABLE_AGENTS"
PROTOCOL = 1
STORE_ALIAS = "annotshot-agent.exe"
PROBE_SECONDS = 30.0
RECEIPT_MAX = 64 * 1024


# -- the switches -------------------------------------------------------------
def environment_disabled(env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return env.get(ENV_DISABLE, "").strip() == "1"


def read_flags(settings) -> tuple[bool, bool]:
    """(commands, capture) as saved. Capture without commands reads as off."""
    # Qt converts almost any nonempty string to true. Refuse malformed values.
    def on(key):
        value = settings.value(key, False)
        return value is True or (isinstance(value, str) and value.lower() == "true")

    enabled = on(ENABLED_KEY)
    return enabled, enabled and on(CAPTURE_KEY)


def _store(settings, values: dict) -> bool:
    for key, value in values.items():
        settings.setValue(key, bool(value))
    settings.sync()
    return settings.status() == settings.Status.NoError


def set_commands(settings, on: bool) -> bool:
    """Turn commands on or off. Capture is always written off with it, so
    turning commands back on never brings capture back by itself."""
    return _store(settings, {ENABLED_KEY: on, CAPTURE_KEY: False})


def set_capture(settings, on: bool) -> bool:
    """Capture can be on only while commands are."""
    enabled, _ = read_flags(settings)
    return _store(settings, {CAPTURE_KEY: bool(on and enabled)})


# -- the command --------------------------------------------------------------
@dataclass(frozen=True)
class Launcher:
    kind: str                       # store-alias | app | mac-bundle | mac-transient | source
    argv: tuple[str, ...]           # absolute; no shell involved
    cwd: str | None = None          # source launch only
    available: bool = True          # False: found by name but not usable now
    note: str = ""                  # why not, or what it is

    @property
    def shown(self) -> str:
        parts = [*self.argv, "--agent", "<job.json>"]
        text = " ".join(f'"{p}"' if " " in p else p for p in parts)
        return f"{text}  (in {self.cwd})" if self.cwd else text


ALIAS_OFF = ("Windows' app execution alias for Annotshot is off. Turn on "
             f"{STORE_ALIAS} in Windows Settings > Apps > Advanced app settings > "
             "App execution aliases.")


def _clean(path: str) -> bool:
    return (os.path.isabs(path) and "`" not in path
            and not any(ord(c) < 32 for c in path))


def _alias_exists(path: Path) -> bool:
    try:
        os.lstat(path)
        return True
    except FileNotFoundError:
        return False
    except OSError:                 # an alias stub can refuse stat; assume present
        return True


def find_launcher(*, platform: str | None = None, frozen: bool | None = None,
                  executable: str | None = None, packaged_app: bool | None = None,
                  env: Mapping[str, str] | None = None, source_root: Path | None = None,
                  home: Path | None = None) -> Launcher | None:
    """The command an assistant should run, discovered now (never cached): the
    Store alias, the installed app executable (including a Mac bundle's
    Contents/MacOS), or this interpreter with -m annotshot from the folder
    holding the package. None if nothing usable is found."""
    platform = sys.platform if platform is None else platform
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    executable = sys.executable if executable is None else executable
    env = os.environ if env is None else env
    if packaged_app is None:
        packaged_app = packaged.is_packaged()
    if platform == "win32" and packaged_app:
        base = env.get("LOCALAPPDATA", "")
        if not os.path.isabs(base):
            base = str((home or Path.home()) / "AppData" / "Local")
        alias = Path(base) / "Microsoft" / "WindowsApps" / STORE_ALIAS
        if not _clean(str(alias)):
            return None
        present = _alias_exists(alias)
        return Launcher("store-alias", (str(alias),), None, present,
                        "Microsoft Store alias" if present else ALIAS_OFF)
    if frozen:
        if not executable or not _clean(executable) or not os.path.isfile(executable):
            return None
        mac = platform == "darwin" and f"Contents{os.sep}MacOS" in executable
        if mac and ("AppTranslocation" in Path(executable).parts or
                    Path(executable).parts[1:2] == ("Volumes",)):
            return Launcher("mac-transient", (executable,), available=False,
                            note="Move Annotshot to Applications and open it there before setting up an assistant.")
        return Launcher("mac-bundle" if mac else "app", (executable,), None, True,
                        "Installed app")
    root = Path(source_root) if source_root is not None else Path(__file__).resolve().parent.parent
    if (executable and _clean(executable) and os.path.isfile(executable)
            and os.access(executable, os.X_OK) and _clean(str(root))
            and (root / "annotshot" / "__main__.py").is_file()):
        return Launcher("source", (executable, "-m", "annotshot"), str(root), True,
                        "Python source checkout")
    return None


# -- the connection test ------------------------------------------------------
@dataclass(frozen=True)
class ProbeResult:
    state: str      # ok | cancelled | not_found | launch_failed | timeout | no_receipt | bad_receipt | app_error
    message: str
    app_version: str | None = None
    enabled: bool | None = None
    capture_enabled: bool | None = None


def _plain(text: object, limit: int = 200) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(text))[:limit].strip()


def _read_receipt(path: Path) -> bytes | None:
    """The receipt's bytes if it is an ordinary file we can read, else None."""
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):
            return None
        with open(path, "rb") as handle:
            return handle.read(RECEIPT_MAX + 1)
    except OSError:
        return None


def parse_receipt(raw: bytes) -> ProbeResult:
    try:
        if len(raw) > RECEIPT_MAX:
            raise ValueError("too large")
        data = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("ok"), bool):
            raise ValueError("not a receipt")
    except (ValueError, UnicodeDecodeError):
        return ProbeResult("bad_receipt", "Annotshot answered, but its reply was not a valid receipt.")
    if not data["ok"]:
        what = _plain(data.get("message") or data.get("error") or "no reason given")
        return ProbeResult("app_error", f"Annotshot answered with an error: {what}")
    version, enabled, capture = (data.get("app_version"), data.get("enabled"),
                                 data.get("capture_enabled"))
    if (type(data.get("protocol")) is not int or data["protocol"] != PROTOCOL
            or not isinstance(version, str) or not isinstance(enabled, bool)
            or not isinstance(capture, bool)):
        return ProbeResult("bad_receipt", "Annotshot answered, but with a protocol this "
                           "version of Settings does not understand.")
    return ProbeResult("ok", "Annotshot answered.", _plain(version, 40), enabled, capture)


def run_probe(launcher: Launcher, *, timeout: float = PROBE_SECONDS,
              cancel: threading.Event | None = None, popen=subprocess.Popen,
              grace: float = 2.0) -> ProbeResult:
    """Run `--agent job.json` with a probe, in a private folder removed on the
    way out, and read the receipt. Blocks: call it off the GUI thread. The
    folder is made by this process, so under a Store identity the app that is
    started shares its (virtualised) temp folder and can answer it."""
    cancel = cancel or threading.Event()
    folder = Path(tempfile.mkdtemp(prefix="annotshot-probe-"))
    proc = None
    try:
        job = folder / "job.json"
        job.write_bytes(json.dumps({"version": PROTOCOL, "action": "probe"}).encode("utf-8"))
        receipt = folder / "job.result" / "result.json"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            proc = popen([*launcher.argv, "--agent", str(job)], cwd=launcher.cwd,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, shell=False, creationflags=flags)
        except FileNotFoundError:
            return ProbeResult("not_found", launcher.note if not launcher.available and launcher.note
                               else "The Annotshot command was not found where it should be.")
        except OSError as error:
            return ProbeResult("launch_failed", f"The Annotshot command could not start: "
                               f"{_plain(error.strerror or error)}.")
        deadline = time.monotonic() + timeout
        exited_at = None
        bad = None                      # an unreadable receipt may still be mid-write
        while True:
            raw = _read_receipt(receipt)
            bad = None
            if raw is not None:
                parsed = parse_receipt(raw)
                if parsed.state != "bad_receipt":
                    return parsed
                bad = parsed
            if cancel.is_set():
                return ProbeResult("cancelled", "Test cancelled.")
            now = time.monotonic()
            if exited_at is None and proc.poll() is not None:
                exited_at = now
            if exited_at is not None and now - exited_at > grace:
                return bad or ProbeResult(
                    "no_receipt", "The Annotshot command ran but left no receipt "
                    f"(exit code {proc.returncode}). It may be an older version "
                    "without assistant support.")
            if now > deadline:
                return bad or ProbeResult("timeout", f"No answer within {int(timeout)} seconds.")
            time.sleep(0.05)
    finally:
        if proc is not None and proc.poll() is None:
            try:
                proc.wait(timeout=grace)        # a normal probe exits at once
            except Exception:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
        shutil.rmtree(folder, ignore_errors=True)


class ProbeHandle:
    """A probe running on its own thread; `on_done(result)` is called there."""

    def __init__(self, launcher: Launcher, on_done: Callable[[ProbeResult], None], **kw):
        self._cancel = threading.Event()
        self._on_done = on_done
        self._thread = threading.Thread(target=self._run, args=(launcher, kw),
                                        name="annotshot-probe", daemon=True)
        self._thread.start()

    def _run(self, launcher, kw) -> None:
        try:
            result = run_probe(launcher, cancel=self._cancel, **kw)
        except Exception as error:                      # never lose the answer
            result = ProbeResult("launch_failed", f"The test failed: {_plain(error)}")
        if not self._cancel.is_set():
            self._on_done(result)

    def cancel(self) -> None:
        self._cancel.set()


def start_probe(launcher: Launcher, on_done, **kw) -> ProbeHandle:
    return ProbeHandle(launcher, on_done, **kw)


def default_home():
    return Path.home()


@dataclass
class Services:
    """Everything the page reads from the machine, replaceable by tests."""
    home: Callable[[], Path] = lambda: default_home()
    launcher: Callable[[], Launcher | None] = find_launcher
    start_probe: Callable = start_probe
    env: Callable[[], Mapping[str, str]] = lambda: os.environ


def describe(result: ProbeResult, *, enabled: bool, capture: bool,
             version: str = __version__) -> str:
    """What the connection test found, in words. The app's answer is reported
    apart from whether any assistant has loaded its skill, which Annotshot
    cannot see."""
    if result.state != "ok":
        return result.message
    on = lambda flag: "on" if flag else "off"
    lines = [f"Annotshot {result.app_version} answered. Commands {on(result.enabled)}, "
             f"screen capture {on(result.capture_enabled)}."]
    if result.app_version != version:
        lines.append(f"That is not this version ({version}); the command an assistant "
                     "runs may belong to another install.")
    if (result.enabled, result.capture_enabled) != (enabled, capture):
        lines.append("This does not match the switches shown here. The command may read "
                     f"other settings, or {ENV_DISABLE}=1 is set where it runs.")
    elif not result.enabled:
        lines.append("Turn on commands above to let an assistant use it.")
    lines.append("Annotshot cannot see whether an assistant has loaded its skill: start "
                 "a new chat there.")
    return " ".join(lines)
