"""s63: real Windows Quit and clipboard persistence, observed after child exit.

Place this file at the repository root; TC_SRC is an optional source override.
Run: python -X faulthandler quit-proof-windows.py --drive
The driver runs mark and foreign twice, with private profiles and ini files.
Do not run on a desk machine: this proof deliberately replaces the clipboard.
"""
import argparse
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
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


def drive():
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

        for case in ("mark", "foreign"):
            for run in (1, 2):
                folder = root / f"{case}-{run}"
                env = profile_env(folder)
                env.update(TC_OUT=str(folder), TC_INI=str(folder / "run.ini"),
                           TC_TOKEN=f"s63 copied elsewhere {uuid.uuid4().hex}")
                output, details = "", []
                timed_out = False
                # An output file avoids pipe-buffer deadlock. Reserve five of
                # the 60 seconds for killing/reaping a hung interpreter.
                with (folder / "child-output.txt").open("w", encoding="utf-8") as stream:
                    child = subprocess.Popen(
                        [sys.executable, "-X", "faulthandler", str(Path(__file__).resolve()),
                         "--case", case], env=env, stdout=stream, stderr=subprocess.STDOUT,
                    )
                    try:
                        code = child.wait(timeout=55)
                    except subprocess.TimeoutExpired:
                        timed_out = True
                        child.kill()
                        code = child.wait(timeout=5)  # reap before any clipboard read
                        details.append("CHILD TIMEOUT: killed after 55 seconds")
                output = (folder / "child-output.txt").read_text(encoding="utf-8", errors="replace")
                clipboard, differing, matches = "empty", "-", False
                # This PowerShell starts only after the child has fully exited.
                try:
                    png = folder / "clipboard.png"
                    observed = read_clipboard(env, png)
                    clipboard = observed["kind"]
                    if clipboard == "picture":
                        clipboard = f"picture {observed['width']}x{observed['height']}"
                    if case == "mark" and observed["kind"] == "picture":
                        differing, detail = rgb_difference(folder / "mark-expected.png", png)
                        matches = differing == 0
                        if detail:
                            details.append(detail)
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
                if code != 0 or timed_out:
                    print("CHILD OUTPUT (last 30 lines):", flush=True)
                    print("\n".join(output.splitlines()[-30:]), flush=True)
    print("QUIT PROOF: " + ("PASS" if all_passed else "FAIL"), flush=True)
    return 0 if all_passed else 1


def child_case(case):
    sys.path.insert(0, os.environ.get("TC_SRC", str(Path(__file__).resolve().parent)))
    ini, out = os.environ["TC_INI"], Path(os.environ["TC_OUT"])
    sys.argv = ["Annotshot"]
    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    for name in ("annotshot.mainwindow", "annotshot.theme", "annotshot.capture"):
        module = importlib.import_module(name)
        module.QSettings = lambda *a, **k: QSettings(ini, QSettings.IniFormat)
    from annotshot import hotkey
    hotkey.backend_class = lambda: hotkey.NoBackend
    from annotshot.app import main
    from annotshot.items import RectItem
    keep = {}

    def log(message):
        print(message, flush=True)
        with (out / (case + ".log")).open("a", encoding="utf-8") as stream:
            stream.write(message + "\n")

    def step1():
        window = [w for w in QApplication.topLevelWidgets()
                  if type(w).__name__ == "MainWindow"][0]
        keep["w"] = window
        picture = QImage(400, 300, QImage.Format_RGB32)
        picture.fill(0xff2060c0)
        from types import SimpleNamespace
        window._capture_was_visible = True
        window._capture_done(SimpleNamespace(image=picture, title=""))
        log("copied; ours=%s" % window._clipboard_still_ours())
        QTimer.singleShot(700, step2)

    def step2():
        window = keep["w"]
        if case == "foreign":
            put_text(os.environ.copy())
            QApplication.processEvents()
        item = RectItem()
        item.set_geom((30, 30, 180, 90))
        window.doc.add_items([item])
        if not window.doc.render_image().save(str(out / (case + "-expected.png"))):
            raise RuntimeError("could not save expected picture")
        log("marked; timer active=%s ours=%s" % (
            window._auto_copy_timer.isActive(), window._clipboard_still_ours()))
        QTimer.singleShot(50, quit_now)

    def quit_now():
        log("quit action triggered")
        keep["w"].a_quit.trigger()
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
    role.add_argument("--case", choices=("mark", "foreign"))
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
