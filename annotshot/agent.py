"""One local assistant request per process. Never start the editor implicitly."""
from __future__ import annotations

import json
import os
import sys
import unicodedata

from PySide6.QtCore import QSettings

from . import __version__, agent_io
from .packaged import is_packaged
from .agent_settings import PROTOCOL, environment_disabled, read_flags

MAX_REQUEST = 2 * 1024 * 1024


def _flags():
    if environment_disabled():
        return False, False
    settings = QSettings("Annotshot", "Annotshot")
    settings.setFallbacksEnabled(False)
    settings.sync()
    enabled, capture = read_flags(settings)
    if settings.status() != settings.Status.NoError:
        return False, False
    return enabled, capture


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field in request.")
    return result


def _invalid_number(_):
    raise ValueError("Invalid JSON number.")


def _request(path):
    raw = agent_io.read_bytes(str(path), MAX_REQUEST)
    try:
        job = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                         parse_constant=_invalid_number)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Expected a UTF-8 JSON object.") from exc
    if (not isinstance(job, dict) or type(job.get("version")) is not int
            or job["version"] != PROTOCOL):
        raise ValueError("Expected a version 1 request.")
    action = job.get("action")
    if action not in ("probe", "inspect", "edit", "capture"):
        raise ValueError("Choose probe, inspect, edit or capture.")
    fields = {"version", "action"}
    if action in ("inspect", "edit"):
        fields.add("input")
    if action == "edit":
        fields.update(("sha256", "changes"))
    if action == "capture" and "window" in job:
        fields.add("window")
        window = job["window"]
        if (not isinstance(window, dict) or set(window) != {"app", "title"}
                or not all(isinstance(v, str) and 0 < len(v) <= 256 and v.strip()
                           and all(unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Zl", "Zp")
                                   for c in v) for v in window.values())):
            raise ValueError("A window needs an app name and title of up to 256 printable characters each.")
    if set(job) != fields:
        raise ValueError("Missing or unexpected request fields.")
    return job


def _application(capture):
    # File work creates no window. On Windows keep the editor's native Qt
    # platform so note layout and glyphs match when the project is opened.
    from PySide6.QtWidgets import QApplication
    from .typefaces import load_bundled

    app = QApplication.instance()
    if app is None:
        if sys.platform == "win32":
            os.environ["QT_QPA_PLATFORM"] = "windows"
            os.environ.pop("QT_QPA_FONTDIR", None)
        elif not capture:
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
        app = QApplication([sys.argv[0]])
        app.setApplicationName("Annotshot")
        app.setOrganizationName("Annotshot")
        app.setApplicationVersion(__version__)
        app.setQuitOnLastWindowClosed(False)
        load_bundled()
    return app


def _error(code, message):
    return {"ok": False, "error": code, "message": message}


def _execute(job, root):
    action = job["action"]
    enabled, allowed = _flags()
    if action == "probe":
        from . import macos
        return dict(ok=True, enabled=enabled, capture_enabled=allowed, packaged=is_packaged(),
                    edit_features=["expand", "magnify", "magnify_zoom"],
                    window_suggestion=macos._window_library() is not None)
    capture = action == "capture"
    if not enabled or (capture and not allowed):
        return _error("disabled", "Check the local options in Settings → AI assistants.")
    app = _application(capture)  # keep alive through rendering and publication
    from . import agent_document

    if capture:
        from .agent_capture import choose
        try:
            image = choose(root.folder, job.get("window"))
        except RuntimeError as exc:
            return _error("capture_failed", str(exc))
        if image is None:
            return _error("cancelled", "No picture was shared.")
        metadata, preview, project = agent_document.from_capture(image)
    else:
        metadata, preview, project = agent_document.process(job)
    # A user may have changed Settings while choosing a region or waiting.
    enabled, allowed = _flags()
    if not enabled or (capture and not allowed):
        return _error("disabled", "Access was turned off before the picture was returned.")
    result = dict(metadata, ok=True, preview=str(root.folder / "preview.png"))
    if project is not None:
        agent_io.publish(root, "picture.annotshot", project)
        result["project"] = str(root.folder / "picture.annotshot")
    agent_io.publish(root, "preview.png", preview)
    return result


def run(filename: str) -> int:
    """Publish the completion receipt last, also on windowed Windows builds."""
    try:
        path = agent_io.local_path(filename)
        if path.suffix.lower() != ".json":
            raise ValueError("Expected a .json request.")
        with agent_io.new_result(path) as root:
            try:
                result = _execute(_request(path), root)
            except ValueError as exc:
                result = _error("invalid_request", str(exc))
            except OSError:
                result = _error("io_error", "Check the job folder and available space.")
            except Exception:
                # Never put tracebacks or arbitrary source contents in a receipt.
                result = _error("failed", "Annotshot could not complete this request.")
            result.update(protocol=PROTOCOL, app_version=__version__)
            receipt = json.dumps(result, allow_nan=False).encode("utf-8") + b"\n"
            agent_io.publish(root, "result.json", receipt)
            return 0 if result["ok"] else 1
    except (OSError, ValueError):
        if sys.stderr is not None:
            print("Use a new local .json job path in a writable folder without "
                  "symbolic links, junctions or network drives. "
                  "An existing result folder cannot be reused.", file=sys.stderr)
        return 2
