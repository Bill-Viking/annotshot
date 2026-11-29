"""s63: real Windows Quit and clipboard persistence, observed after child exit.

Place this file at the repository root; TC_SRC is an optional source override.
Run: python -X faulthandler quit-proof-windows.py --drive
The driver runs mark, foreign and wait twice, with private profiles and ini files.
Do not run on the owner's Mac: this proof deliberately replaces the clipboard.
"""
import argparse
import atexit
import csv
import ctypes
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid


def powershell(command, env):
    """Every call is a separate, bounded STA process, without a user profile."""
    return subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-Command",
         "$ErrorActionPreference = 'Stop'; "
         "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
         + command],
        env=env, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8-sig", errors="replace", timeout=15,
    ).stdout


def put_text(env):
    powershell("Set-Clipboard -Value $env:TC_TOKEN", env)


def read_clipboard(env, png):
    read_env = dict(env, TC_CLIP_PNG=str(png))
    raw = powershell(r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$image = [System.Windows.Forms.Clipboard]::GetImage()
if ($null -ne $image) {
    try {
        $image.Save($env:TC_CLIP_PNG, [System.Drawing.Imaging.ImageFormat]::Png)
        @{kind='picture'; width=$image.Width; height=$image.Height} | ConvertTo-Json -Compress
    } finally { $image.Dispose() }
} elseif ([System.Windows.Forms.Clipboard]::ContainsText()) {
    @{kind='text'; text=[System.Windows.Forms.Clipboard]::GetText()} | ConvertTo-Json -Compress
} else {
    @{kind='empty'} | ConvertTo-Json -Compress
}
""", read_env)
    result = json.loads(raw)
    if result.get("kind") not in ("picture", "text", "empty"):
        raise ValueError("unrecognized clipboard result: " + raw)
    return result


def profile_env(folder):
    env = os.environ.copy()
    for key, path in (
        ("USERPROFILE", folder / "home"),
        ("HOME", folder / "home"),
        ("APPDATA", folder / "home" / "AppData" / "Roaming"),
        ("LOCALAPPDATA", folder / "home" / "AppData" / "Local"),
    ):
        path.mkdir(parents=True, exist_ok=True)
        env[key] = str(path)
    env["QT_QPA_PLATFORM"] = "windows"
    env["PYTHONUNBUFFERED"] = "1"
    env["QT_LOGGING_RULES"] = "qt.qpa.mime=true"
    return env


def rgb_difference(expected, actual):
    # Pillow reads pixels without a QApplication or a Qt clipboard owner.
    # RGB bytes ignore alpha and dots-per-metre metadata; never use QImage ==.
    from PIL import Image
    with Image.open(expected) as source, Image.open(actual) as observed:
        if source.size != observed.size:
            return "-", f"SIZE: expected={source.size} observed={observed.size}"
        width = source.width
        left = source.convert("RGB").tobytes()
        right = observed.convert("RGB").tobytes()
    count, first = 0, None
    for offset in range(0, len(left), 3):
        if left[offset:offset + 3] != right[offset:offset + 3]:
            count += 1
            if first is None:
                pixel = offset // 3
                first = (
                    f"FIRST DIFFERING PIXEL: x={pixel % width} y={pixel // width} "
                    f"expected RGB={tuple(left[offset:offset + 3])} "
                    f"observed RGB={tuple(right[offset:offset + 3])}"
                )
    return count, first


def clipboard_formats(env):
    return powershell(r"""
Add-Type -AssemblyName System.Windows.Forms
$data = [System.Windows.Forms.Clipboard]::GetDataObject()
$formats = @()
if ($null -ne $data) { $formats = @($data.GetFormats()) }
ConvertTo-Json -InputObject $formats -Compress
""", env).strip()


def drive():
    print("SESSIONNAME=" + os.environ.get("SESSIONNAME", ""), flush=True)
    try:
        running = powershell(
            "[bool](Get-Process -Name rdpclip -ErrorAction SilentlyContinue)",
            os.environ.copy()).strip()
        print("rdpclip.exe=" + running, flush=True)
    except (OSError, subprocess.SubprocessError) as error:
        print(f"rdpclip.exe=ERR:{type(error).__name__}: {error}", flush=True)
    all_passed = True
    with tempfile.TemporaryDirectory(prefix="annotshot-s63-") as scratch:
        root = Path(scratch)
        env = profile_env(root / "preflight")
        env["TC_TOKEN"] = "s63 preflight " + uuid.uuid4().hex
        try:
            put_text(env)
            observed = read_clipboard(env, root / "preflight.png")
            if observed.get("kind") != "text" or observed.get("text") != env["TC_TOKEN"]:
                raise RuntimeError("clipboard text did not round-trip")
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            print(f"Preflight: {error}", flush=True)
            print("CLIPBOARD: UNAVAILABLE", flush=True)
            print("QUIT PROOF: INCONCLUSIVE", flush=True)
            return 0

        for case in ("mark", "foreign", "wait"):
            for run in (1, 2):
                folder = root / f"{case}-{run}"
                env = profile_env(folder)
                env.update(TC_OUT=str(folder), TC_INI=str(folder / "run.ini"),
                           TC_TOKEN=f"s63 copied elsewhere {uuid.uuid4().hex}")
                output, details = "", []
                timed_out = False
                live_observed, live_png, live_ok = None, folder / "live.png", False
                live_differing, live_detail, live_matches = "-", None, False
                # An output file avoids pipe-buffer deadlock. Reserve five of
                # the 60 seconds for killing/reaping a hung interpreter.
                with (folder / "child-output.txt").open("w", encoding="utf-8") as stream:
                    started = time.monotonic()
                    child = subprocess.Popen(
                        [sys.executable, "-X", "faulthandler", str(Path(__file__).resolve()),
                         "--case", case], env=env, stdout=stream, stderr=subprocess.STDOUT,
                    )
                    if case == "wait":
                        # ASSUMES: ready is written after the 600 ms snap; the
                        # child keeps pumping Qt events until our read finishes.
                        # Missing ready or an early exit fails, never reads stale.
                        try:
                            ready = folder / "wait-ready"
                            deadline = started + 20
                            while (not ready.exists() and child.poll() is None
                                   and time.monotonic() < deadline):
                                time.sleep(0.02)
                            if not ready.exists() or child.poll() is not None:
                                raise RuntimeError("no live wait checkpoint")
                            live_observed = read_clipboard(env, live_png)
                            if live_observed["kind"] == "picture":
                                live_differing, live_detail = rgb_difference(
                                    folder / "wait-expected.png", live_png)
                                live_matches = live_differing == 0
                            live_ok = child.poll() is None
                            print(f"WAIT LIVE run {run}: child_alive={live_ok} "
                                  f"clipboard={live_observed} "
                                  f"differing_pixels={live_differing} "
                                  f"RESULT: {'PASS' if live_ok and live_matches else 'FAIL'}",
                                  flush=True)
                        except (OSError, ValueError, RuntimeError,
                                subprocess.SubprocessError) as error:
                            details.append(f"WAIT LIVE CHECK ERROR: {error}")
                        finally:
                            (folder / "wait-read-done").touch()
                    try:
                        code = child.wait(timeout=max(0.01, 55 - (time.monotonic() - started)))
                    except subprocess.TimeoutExpired:
                        timed_out = True
                        child.kill()
                        code = child.wait(timeout=5)  # reap before any clipboard read
                        details.append("CHILD TIMEOUT: killed after 55 seconds")
                output = (folder / "child-output.txt").read_text(encoding="utf-8", errors="replace")
                print(f"CHILD OUTPUT {case} run {run} (whole):", flush=True)
                print(output, end="" if output.endswith("\n") else "\n", flush=True)
                clipboard, differing, matches = "empty", "-", False
                # Format diagnostics always run after the interpreter exits.
                try:
                    print(f"CLIPBOARD FORMATS after exit {case} run {run}: "
                          + clipboard_formats(env), flush=True)
                except (OSError, subprocess.SubprocessError) as error:
                    details.append(f"CLIPBOARD FORMATS ERROR: {error}")
                try:
                    png = live_png if case == "wait" else folder / "clipboard.png"
                    observed = (live_observed if case == "wait"
                                else read_clipboard(env, png))
                    if observed is None:
                        raise ValueError("no live clipboard reading")
                    clipboard = observed["kind"]
                    if clipboard == "picture":
                        clipboard = f"picture {observed['width']}x{observed['height']}"
                    if case == "mark" and observed["kind"] == "picture":
                        differing, detail = rgb_difference(folder / "mark-expected.png", png)
                        matches = differing == 0
                        if detail:
                            details.append(detail)
                    elif case == "wait":
                        differing, matches = live_differing, live_matches and live_ok
                        if live_detail:
                            details.append(live_detail)
                    elif case == "foreign":
                        matches = (observed["kind"] == "text"
                                   and observed["text"] == env["TC_TOKEN"])
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                    details.append(f"CLIPBOARD CHECK ERROR: {error}")
                passed = code == 0 and not timed_out and matches
                all_passed &= passed
                print(f"CASE {case} run {run}: exit={code} (0x{code & 0xffffffff:08x}) "
                      f"clipboard={clipboard} differing_pixels={differing} "
                      f"RESULT: {'PASS' if passed else 'FAIL'}", flush=True)
                for detail in details:
                    print(detail, flush=True)
    print("QUIT PROOF: " + ("PASS" if all_passed else "FAIL"), flush=True)
    return 0 if all_passed else 1


def child_case(case):
    sys.path.insert(0, os.environ.get("TC_SRC", str(Path(__file__).resolve().parent)))
    ini, out = os.environ["TC_INI"], Path(os.environ["TC_OUT"])
    sys.argv = ["Annotshot"]
    os.environ["QT_LOGGING_RULES"] = "qt.qpa.mime=true"
    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    keep = {}

    def snap(tag):
        """Read-only diagnostics: every field fails independently, even at exit."""
        try:
            cache, fields = {}, []

            def value(key, read):
                if key not in cache:
                    cache[key] = read()
                return cache[key]

            def window():
                return keep["w"]

            def doc():
                return value("doc", lambda: window().doc)

            def cb():
                return value("cb", QApplication.clipboard)

            def mime():
                return value("mime", lambda: cb().mimeData())

            def picture():
                return value("picture", lambda: mime().imageData())

            def user32():
                def load():
                    from ctypes import wintypes
                    api = ctypes.WinDLL("user32", use_last_error=True)
                    api.GetClipboardSequenceNumber.restype = wintypes.DWORD
                    api.GetClipboardOwner.restype = wintypes.HWND
                    api.GetWindowThreadProcessId.argtypes = [
                        wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
                    api.GetWindowThreadProcessId.restype = wintypes.DWORD
                    api.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR,
                                                 ctypes.c_int]
                    api.GetClassNameW.restype = ctypes.c_int
                    return api
                return value("user32", load)

            def owner():
                return value("owner", lambda: user32().GetClipboardOwner() or 0)

            def owner_pid():
                def read():
                    from ctypes import wintypes
                    pid = wintypes.DWORD()
                    if owner() and not user32().GetWindowThreadProcessId(
                            owner(), ctypes.byref(pid)):
                        raise ctypes.WinError(ctypes.get_last_error())
                    return pid.value
                return value("owner_pid", read)

            def owner_class():
                if not owner():
                    return "n/a"
                name = ctypes.create_unicode_buffer(256)
                if not user32().GetClassNameW(owner(), name, len(name)):
                    raise ctypes.WinError(ctypes.get_last_error())
                return name.value

            def owner_image():
                pid = owner_pid()
                if not pid or pid == os.getpid():
                    return "n/a"
                result = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                    check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, errors="replace", timeout=2)
                row = next(csv.reader(result.stdout.splitlines()))
                if len(row) < 2 or int(row[1]) != pid:
                    raise ValueError("tasklist did not identify owner")
                return row[0]

            def field(key, read):
                # Each invocation has its own try, including serialization.
                try:
                    result = json.dumps(read(), default=str, separators=(",", ":"))
                except BaseException as error:
                    result = "ERR:" + type(error).__name__
                fields.append(key + "=" + result)

            field("tag", lambda: tag)
            field("owns", lambda: cb().ownsClipboard())
            field("mime_type", lambda: type(mime()).__name__)
            field("formats", lambda: sorted(mime().formats()))
            field("has_image", lambda: mime().hasImage())
            field("token_equal", lambda: bytes(mime().data(CLIPBOARD_PICTURE_FORMAT))
                  == doc()._clipboard_token)
            field("image_format", lambda: picture().format())
            field("image_size", lambda: picture().size())
            field("pixel_30_30", lambda: picture().pixelColor(30, 30).getRgb())
            field("image_equal", lambda: picture().convertToFormat(QImage.Format_RGBA8888)
                  == doc()._clipboard_image)
            for key, read in (("sequence", lambda: user32().GetClipboardSequenceNumber()),
                              ("owner", owner), ("owner_pid", owner_pid),
                              ("owner_class", owner_class), ("owner_image", owner_image)):
                field(key, read if sys.platform == "win32" else lambda: "n/a")
            field("same_doc", lambda: doc() is keep["doc_at_copy"])
            field("changes", lambda: doc().changes)
            field("clipboard_changes", lambda: doc()._clipboard_changes)
            field("quick_copy", lambda: window().quick_copy())
            field("timer_active", lambda: window()._auto_copy_timer.isActive())
            field("still_ours", lambda: window()._clipboard_still_ours())
            print("SNAP " + " ".join(fields), flush=True)
        except BaseException:
            pass  # Even unavailable stdout/Qt during teardown cannot alter exit.

    # atexit is LIFO: this one observes the product's completed hand-off.
    atexit.register(snap, "atexit_after_handoff")
    importlib.import_module("annotshot.mainwindow")
    from annotshot.mainwindow import CLIPBOARD_PICTURE_FORMAT
    atexit.register(snap, "atexit_before_handoff")
    for name in ("annotshot.mainwindow", "annotshot.theme", "annotshot.capture"):
        module = importlib.import_module(name)
        module.QSettings = lambda *a, **k: QSettings(ini, QSettings.IniFormat)
    from annotshot import hotkey
    hotkey.backend_class = lambda: hotkey.NoBackend
    from annotshot.app import main
    from annotshot.items import RectItem

    def log(message):
        print(message, flush=True)
        with (out / (case + ".log")).open("a", encoding="utf-8") as stream:
            stream.write(message + "\n")

    def step1():
        window = [w for w in QApplication.topLevelWidgets()
                  if type(w).__name__ == "MainWindow"][0]
        keep["w"] = window
        original_copy = window._copy_picture

        def copy_picture(*, automatic=False):
            try:
                result = original_copy(automatic=automatic)
            except BaseException as error:
                print(f"COPY automatic={automatic} result=ERR:{type(error).__name__}",
                      flush=True)
                raise
            else:
                if result and "doc_at_copy" not in keep:
                    keep["doc_at_copy"] = window.doc
                print(f"COPY automatic={automatic} result={result}", flush=True)
                return result
            finally:
                snap("copy_picture")

        window._copy_picture = copy_picture
        picture = QImage(400, 300, QImage.Format_RGB32)
        picture.fill(0xff2060c0)
        from types import SimpleNamespace
        window._capture_was_visible = True
        window._capture_done(SimpleNamespace(image=picture, title=""))
        snap("after_capture_done")
        keep["poll"] = QTimer()
        keep["poll"].setInterval(100)
        keep["poll"].timeout.connect(lambda: snap("before_mark_100ms"))
        keep["poll"].start()
        log("copied; ours=%s" % window._clipboard_still_ours())
        QTimer.singleShot(700, step2)

    def step2():
        keep["poll"].stop()
        window = keep["w"]
        if case == "foreign":
            put_text(os.environ.copy())
            QApplication.processEvents()
        item = RectItem()
        item.set_geom((30, 30, 180, 90))
        snap("before_add_items")
        window.doc.add_items([item])
        snap("after_add_items")
        if not window.doc.render_image().save(str(out / (case + "-expected.png"))):
            raise RuntimeError("could not save expected picture")
        log("marked; timer active=%s ours=%s" % (
            window._auto_copy_timer.isActive(), window._clipboard_still_ours()))
        if case == "wait":
            QTimer.singleShot(600, wait_ready)
        else:
            QTimer.singleShot(50, quit_now)

    def wait_ready():
        snap("wait_600ms")
        (out / "wait-ready").touch()
        keep["read_done"] = QTimer()
        keep["read_done"].setInterval(20)

        def read_done():
            if (out / "wait-read-done").exists():
                keep["read_done"].stop()
                quit_now()

        keep["read_done"].timeout.connect(read_done)
        keep["read_done"].start()

    def quit_now():
        snap("quit_now")
        log("quit action triggered")
        keep["w"].a_quit.trigger()
        snap("after_quit_trigger")
        log("quit action returned")

    def hang():
        log("HANG")
        os._exit(3)  # only the 25-second hang watchdog bypasses interpreter exit

    def arm():
        if QApplication.platformName() != "windows":
            raise RuntimeError("the proof requires the real windows platform")
        keep["s"] = QTimer()
        keep["s"].setSingleShot(True)
        keep["s"].timeout.connect(step1)
        keep["s"].start(1500)
        keep["h"] = QTimer()
        keep["h"].setSingleShot(True)
        keep["h"].timeout.connect(hang)
        keep["h"].start(25000)

    QTimer.singleShot(0, arm)
    code = main([sys.argv[0]])
    log("main returned %s" % code)
    return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    role = parser.add_mutually_exclusive_group(required=True)
    role.add_argument("--drive", action="store_true")
    role.add_argument("--case", choices=("mark", "foreign", "wait"))
    args = parser.parse_args()
    if os.name != "nt":
        parser.exit(1, "Windows only; no clipboard operations were attempted.\n")
    try:
        status = drive() if args.drive else child_case(args.case)
    except Exception as error:
        print(f"PROOF ERROR: {type(error).__name__}: {error}", flush=True)
        if args.drive:
            print("QUIT PROOF: FAIL", flush=True)
        status = 1
    raise SystemExit(status)
