"""s64 probe 13: outside readers of each Windows clipboard picture format.

Place this file at the repository root; TC_SRC is an optional source override.
Run: python -X faulthandler quit-proof-windows.py --drive
The driver runs wait, mark, wait-clear and wait-flush once, with private profiles.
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


def short_error(error):
    message = " ".join(str(error).split())[:120]
    return f"ERR:{type(error).__name__}:{message}"


def outside_line(case, tag, route, fmt, pixel=None, error=None):
    if error is not None:
        verdict, px = short_error(error), "-"
    else:
        pixel = tuple(pixel[:3])
        px = "(%d,%d,%d)" % pixel
        verdict = ("MARKED" if pixel == (229, 57, 53) else
                   "UNMARKED" if pixel == (32, 96, 192) else "OTHER")
    return f"OUT case={case} tag={tag} route={route} fmt={fmt} px={px} verdict={verdict}"


def powershell(command, env):
    """Every call is a separate, bounded STA process, without a user profile."""
    return subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-Command",
         "$ErrorActionPreference = 'Stop'; "
         "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
         + command],
        env=env, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8-sig", errors="replace", timeout=10,
    ).stdout


def dotnet_read(env):
    return powershell(r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$image = [System.Windows.Forms.Clipboard]::GetImage()
if ($null -eq $image) { throw 'GetImage returned no image' }
try {
    $p = $image.GetPixel(30, 30)
    $v = 'OTHER'
    if ($p.R -eq 229 -and $p.G -eq 57 -and $p.B -eq 53) { $v = 'MARKED' }
    elseif ($p.R -eq 32 -and $p.G -eq 96 -and $p.B -eq 192) { $v = 'UNMARKED' }
    'OUT case={0} tag={1} route=dotnet fmt=GetImage px=({2},{3},{4}) verdict={5}' -f `
        $env:TC_CASE,$env:TC_TAG,$p.R,$p.G,$p.B,$v
} finally { $image.Dispose() }
""", env)


def dib_pixel(data):
    """Make a BMP file header; masks in V4/V5 already live inside biSize."""
    import io
    import struct
    from PIL import Image
    size, = struct.unpack_from("<I", data)
    if size == 12:  # BITMAPCOREHEADER has RGBTRIPLE palette entries.
        bits, = struct.unpack_from("<H", data, 10)
        palette, masks = (1 << bits) if bits <= 8 else 0, 0
        offset = size + 3 * palette
    elif 40 <= size <= len(data):
        bits, = struct.unpack_from("<H", data, 14)
        compression, = struct.unpack_from("<I", data, 16)
        used, = struct.unpack_from("<I", data, 32)
        # A 40-byte header stores BI_BITFIELDS masks AFTER the header.
        # Extended headers (52/56/108/124 bytes) include their masks.
        masks = (12 if compression == 3 else 16 if compression == 6 else 0)
        if size != 40:
            masks = 0
        palette = used or ((1 << bits) if bits <= 8 else 0)
        offset = size + masks + 4 * palette
        if size >= 124:
            profile_at, profile_size = struct.unpack_from("<II", data, 112)
            # Packed V5 DIBs may put a profile between palette and pixels.
            # A profile after the pixels must not move the pixel offset.
            if profile_size and profile_at == offset:
                offset += profile_size
    else:
        raise ValueError(f"unsupported DIB header size {size}")
    if offset >= len(data):
        raise ValueError(f"DIB pixel offset {offset} outside {len(data)} bytes")
    header = struct.pack("<2sIHHI", b"BM", 14 + len(data), 0, 0, 14 + offset)
    with Image.open(io.BytesIO(header + data)) as image:
        return image.convert("RGB").getpixel((30, 30))


def raw_read(case, tag):
    """No Qt in this process: Win32 via ctypes, Pillow only for byte decoding."""
    import io
    from ctypes import wintypes as wt
    from PIL import Image
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    gdi = ctypes.WinDLL("gdi32", use_last_error=True)

    def bind(dll, name, args, result):
        fn = getattr(dll, name)
        fn.argtypes, fn.restype = args, result
        return fn

    open_clip = bind(user, "OpenClipboard", [wt.HWND], wt.BOOL)
    close_clip = bind(user, "CloseClipboard", [], wt.BOOL)
    sequence = bind(user, "GetClipboardSequenceNumber", [], wt.DWORD)
    enum = bind(user, "EnumClipboardFormats", [wt.UINT], wt.UINT)
    format_name = bind(user, "GetClipboardFormatNameW",
                       [wt.UINT, wt.LPWSTR, ctypes.c_int], ctypes.c_int)
    get_data = bind(user, "GetClipboardData", [wt.UINT], wt.HANDLE)
    lock = bind(kernel, "GlobalLock", [wt.HGLOBAL], ctypes.c_void_p)
    unlock = bind(kernel, "GlobalUnlock", [wt.HGLOBAL], wt.BOOL)
    global_size = bind(kernel, "GlobalSize", [wt.HGLOBAL], ctypes.c_size_t)
    get_object = bind(gdi, "GetObjectW", [wt.HANDLE, ctypes.c_int, ctypes.c_void_p],
                      ctypes.c_int)
    create_dc = bind(gdi, "CreateCompatibleDC", [wt.HDC], wt.HDC)
    delete_dc = bind(gdi, "DeleteDC", [wt.HDC], wt.BOOL)
    get_bits = bind(gdi, "GetDIBits", [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT,
                                      ctypes.c_void_p, ctypes.c_void_p, wt.UINT],
                    ctypes.c_int)

    class Bitmap(ctypes.Structure):
        _fields_ = [("kind", wt.LONG), ("width", wt.LONG), ("height", wt.LONG),
                    ("stride", wt.LONG), ("planes", wt.WORD), ("bits", wt.WORD),
                    ("data", ctypes.c_void_p)]

    class BitmapInfo(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("width", wt.LONG), ("height", wt.LONG),
                    ("planes", wt.WORD), ("bits", wt.WORD),
                    ("compression", wt.DWORD), ("image_size", wt.DWORD),
                    ("xppm", wt.LONG), ("yppm", wt.LONG),
                    ("used", wt.DWORD), ("important", wt.DWORD),
                    ("colors", wt.DWORD * 3)]

    def bitmap_pixel(handle):
        bitmap = Bitmap()
        if not get_object(handle, ctypes.sizeof(bitmap), ctypes.byref(bitmap)):
            raise ctypes.WinError(ctypes.get_last_error())
        width, height = bitmap.width, abs(bitmap.height)
        if width <= 30 or height <= 30:
            raise ValueError(f"bitmap too small: {width}x{height}")
        info = BitmapInfo()
        info.size, info.width, info.height = 40, width, -height
        info.planes, info.bits = 1, 32  # BI_RGB, 32-bit, top-down BGRA.
        info.image_size = width * height * 4
        buffer = ctypes.create_string_buffer(info.image_size)
        dc = create_dc(None)
        if not dc:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            rows = get_bits(dc, handle, 0, height, buffer, ctypes.byref(info), 0)
            if rows != height:
                raise OSError(f"GetDIBits returned {rows}/{height} rows")
            offset = (30 * width + 30) * 4
            b, g, r = buffer.raw[offset:offset + 3]
            return r, g, b
        finally:
            delete_dc(dc)

    def bytes_for(handle):
        size = global_size(handle)
        if not size:
            raise ctypes.WinError(ctypes.get_last_error())
        address = lock(handle)
        if not address:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(address, size)
        finally:
            unlock(handle)  # Clipboard owns the handle: never free it.

    standards = {1: "CF_TEXT", 2: "CF_BITMAP", 3: "CF_METAFILEPICT",
                 4: "CF_SYLK", 5: "CF_DIF", 6: "CF_TIFF", 7: "CF_OEMTEXT",
                 8: "CF_DIB", 9: "CF_PALETTE", 10: "CF_PENDATA",
                 11: "CF_RIFF", 12: "CF_WAVE", 13: "CF_UNICODETEXT",
                 14: "CF_ENHMETAFILE", 15: "CF_HDROP", 16: "CF_LOCALE",
                 17: "CF_DIBV5", 0x80: "CF_OWNERDISPLAY",
                 0x81: "CF_DSPTEXT", 0x82: "CF_DSPBITMAP",
                 0x83: "CF_DSPMETAFILEPICT", 0x8e: "CF_DSPENHMETAFILE"}
    opened = False
    try:
        # Initial attempt plus at most ten 50 ms retries, all in this process.
        for attempt in range(11):
            if open_clip(None):
                opened = True
                break
            if attempt < 10:
                time.sleep(0.05)
        if not opened:
            raise ctypes.WinError(ctypes.get_last_error())
        initial_sequence = sequence()
        formats, fmt = [], 0
        while True:
            ctypes.set_last_error(0)
            fmt = enum(fmt)
            if not fmt:
                if ctypes.get_last_error():
                    raise ctypes.WinError(ctypes.get_last_error())
                break
            name = ctypes.create_unicode_buffer(256)
            length = format_name(fmt, name, len(name))
            label = name.value if length else standards.get(fmt, f"FORMAT_{fmt}")
            formats.append((fmt, label))
        print(f"RAW case={case} tag={tag} sequence={initial_sequence} "
              f"formats={json.dumps(formats, ensure_ascii=True)}", flush=True)
        targets = [(fmt, label) for fmt, label in formats
                   if fmt in (2, 8, 17) or label in ("PNG", "image/png")]
        if not targets:
            raise ValueError("no requested image format is present")
        for fmt, label in targets:
            try:
                handle = get_data(fmt)
                if not handle:
                    raise ctypes.WinError(ctypes.get_last_error())
                if fmt == 2:
                    pixel = bitmap_pixel(handle)
                else:
                    data = bytes_for(handle)
                    if fmt in (8, 17):
                        pixel = dib_pixel(data)
                    else:
                        with Image.open(io.BytesIO(data)) as image:
                            pixel = image.convert("RGB").getpixel((30, 30))
                print(outside_line(case, tag, "raw", label, pixel), flush=True)
            except Exception as error:
                print(outside_line(case, tag, "raw", label, error=error), flush=True)
    finally:
        if opened:
            close_clip()


def qt_read(case, tag):
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication(["outside-clipboard-reader"])
    clipboard = app.clipboard()
    image = clipboard.image()
    mime = clipboard.mimeData()
    print(f"QT case={case} tag={tag} "
          f"formats={json.dumps(mime.formats() if mime else [], ensure_ascii=True)}",
          flush=True)
    if image.isNull() or image.width() <= 30 or image.height() <= 30:
        raise ValueError("Qt clipboard image missing or too small")
    print(outside_line(case, tag, "qt", "image", image.pixelColor(30, 30).getRgb()),
          flush=True)


def outside_read(tag, *, case, env, summary, child=None):
    """DRIVER only; each route owns a fresh process and a ten-second deadline."""
    read_env = dict(env, TC_CASE=case, TC_TAG=tag)
    for route in ("dotnet", "raw", "qt"):
        try:
            if child is not None and child.poll() is not None:
                raise RuntimeError("owner exited before live read")
            if route == "dotnet":
                output = dotnet_read(read_env)
            else:
                output = subprocess.run(
                    [sys.executable, "-X", "faulthandler", str(Path(__file__).resolve()),
                     "--read", route], env=read_env, check=True,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    encoding="utf-8-sig", errors="replace", timeout=10,
                ).stdout
            if child is not None and child.poll() is not None:
                raise RuntimeError("owner exited during live read")
            lines = output.splitlines()
            if not any(line.startswith("OUT ") for line in lines):
                raise ValueError("reader produced no OUT record")
            for line in lines:
                print(line, flush=True)
                if line.startswith("OUT "):
                    summary.append(line)
        except Exception as error:
            if (isinstance(error, (subprocess.CalledProcessError,
                                   subprocess.TimeoutExpired)) and error.stdout
                    and (child is None or child.poll() is None)):
                # Keep any per-format measurements made before a reader failed.
                partial = error.stdout
                if isinstance(partial, bytes):
                    partial = partial.decode("utf-8-sig", errors="replace")
                for line in partial.splitlines():
                    print(line, flush=True)
                    if line.startswith("OUT "):
                        summary.append(line)
            line = outside_line(case, tag, route, "reader", error=error)
            print(line, flush=True)
            summary.append(line)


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


def print_summary(records):
    print("SUMMARY BEGIN", flush=True)
    # Ten checkpoints can expose five raw formats each: 70 OUT records plus
    # COPY/HRESULT records. Preserve every record; if necessary put two or more
    # complete records on a physical line so the whole block is <=70 lines.
    width = max(1, (len(records) + 67) // 68)
    for offset in range(0, len(records), width):
        print(" | ".join(records[offset:offset + width]), flush=True)
    print("SUMMARY END", flush=True)


def drive():
    summary = []
    try:
        print("SESSIONNAME=" + os.environ.get("SESSIONNAME", ""), flush=True)
        try:
            running = powershell(
                "[bool](Get-Process -Name rdpclip -ErrorAction SilentlyContinue)",
                os.environ.copy()).strip()
            print("rdpclip.exe=" + running, flush=True)
        except Exception as error:
            print("rdpclip.exe=" + short_error(error), flush=True)
        with tempfile.TemporaryDirectory(prefix="annotshot-s64-probe13-") as scratch:
            root = Path(scratch)
            for case in ("wait", "mark", "wait-clear", "wait-flush"):
                folder = root / case
                env = profile_env(folder)
                env.update(TC_OUT=str(folder), TC_INI=str(folder / "run.ini"))
                child = None
                try:
                    # A file avoids deadlock from verbose Qt diagnostics.
                    with (folder / "child-output.txt").open("w", encoding="utf-8") as stream:
                        started = time.monotonic()
                        child = subprocess.Popen(
                            [sys.executable, "-X", "faulthandler",
                             str(Path(__file__).resolve()), "--case", case],
                            env=env, stdout=stream, stderr=subprocess.STDOUT,
                        )
                        if case.startswith("wait"):
                            for tag, ready_name, done_name in (
                                ("first", "capture-ready", "first-read-done"),
                                ("live", "wait-ready", "wait-read-done"),
                            ):
                                try:
                                    ready = folder / ready_name
                                    deadline = min(started + 85, time.monotonic() + 20)
                                    while (not ready.exists() and child.poll() is None
                                           and time.monotonic() < deadline):
                                        time.sleep(0.02)
                                    if not ready.exists() or child.poll() is not None:
                                        raise RuntimeError(f"no live {tag} checkpoint")
                                    outside_read(tag, case=case, env=env,
                                                 summary=summary, child=child)
                                except Exception as error:
                                    # Every missing checkpoint gets one ERR per route.
                                    for route in ("dotnet", "raw", "qt"):
                                        line = outside_line(case, tag, route, "reader",
                                                            error=error)
                                        print(line, flush=True)
                                        summary.append(line)
                                finally:
                                    (folder / done_name).touch()
                        try:
                            code = child.wait(timeout=max(
                                0.01, 95 - (time.monotonic() - started)))
                        except subprocess.TimeoutExpired:
                            child.kill()
                            code = child.wait(timeout=5)
                            print(f"CHILD case={case} timeout=killed", flush=True)
                    output = (folder / "child-output.txt").read_text(
                        encoding="utf-8", errors="replace")
                    print(f"CHILD OUTPUT case={case} (whole):", flush=True)
                    print(output, end="" if output.endswith("\n") else "\n", flush=True)
                    summary.extend(line for line in output.splitlines()
                                   if line.startswith(("COPY ", "HRESULT ")))
                    print(f"CHILD case={case} exit={code} "
                          f"hex=0x{code & 0xffffffff:08x}", flush=True)
                    outside_read("exit", case=case, env=env, summary=summary)
                except Exception as error:
                    # Never leave an owner running into the next case's capture.
                    if child is not None and child.poll() is None:
                        child.kill()
                        child.wait(timeout=5)
                    print(f"CASE case={case} {short_error(error)}", flush=True)
    except Exception as error:
        print("DRIVER " + short_error(error), flush=True)
    finally:
        # Measurement, never a clipboard-content gate. Nothing prints after this.
        print_summary(summary)
    return 0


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
                if automatic and case == "wait-clear":
                    QApplication.clipboard().clear()
                    QApplication.processEvents()
                result = original_copy(automatic=automatic)
                print(f"COPY case={case} automatic={automatic} result={result}",
                      flush=True)
                if automatic and case == "wait-clear" and result is False:
                    print(f"COPY case={case} automatic=True "
                          "guard_returned=False after_clear=True retry=automatic_False",
                          flush=True)
                    result = original_copy(automatic=False)
                    print(f"COPY case={case} automatic=False after_clear=True "
                          f"result={result}", flush=True)
                if result and automatic and case == "wait-flush":
                    flush = ctypes.windll.ole32.OleFlushClipboard
                    flush.argtypes, flush.restype = [], ctypes.c_long
                    hresult = flush()
                    print(f"HRESULT case={case} OleFlushClipboard="
                          f"0x{hresult & 0xffffffff:08x} signed={hresult}", flush=True)
                    snap("after_OleFlushClipboard")
            except BaseException as error:
                print(f"COPY case={case} automatic={automatic} "
                      f"result={short_error(error)}",
                      flush=True)
                raise
            else:
                if result and "doc_at_copy" not in keep:
                    keep["doc_at_copy"] = window.doc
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
        log("copied; ours=%s" % window._clipboard_still_ours())
        if case.startswith("wait"):
            (out / "capture-ready").touch()
            wait_for_driver("first-read-done", step2)
        else:
            QTimer.singleShot(700, step2)

    def step2():
        window = keep["w"]
        item = RectItem()
        item.set_geom((30, 30, 180, 90))
        snap("before_add_items")
        window.doc.add_items([item])
        snap("after_add_items")
        if not window.doc.render_image().save(str(out / (case + "-expected.png"))):
            raise RuntimeError("could not save expected picture")
        log("marked; timer active=%s ours=%s" % (
            window._auto_copy_timer.isActive(), window._clipboard_still_ours()))
        if case.startswith("wait"):
            QTimer.singleShot(600, wait_ready)
        else:
            QTimer.singleShot(50, quit_now)

    def wait_ready():
        snap("wait_600ms")
        (out / "wait-ready").touch()
        wait_for_driver("wait-read-done", quit_now)

    def wait_for_driver(filename, then):
        # A timer polls FILES only. The main event loop keeps delayed Windows
        # clipboard rendering alive during all three outside reader processes.
        timer = QTimer()
        keep[filename] = timer
        timer.setInterval(20)

        def read_done():
            if (out / filename).exists():
                timer.stop()
                then()

        timer.timeout.connect(read_done)
        timer.start()

    def quit_now():
        snap("quit_now")
        log("quit action triggered")
        keep["w"].a_quit.trigger()
        snap("after_quit_trigger")
        log("quit action returned")

    def hang():
        log("HANG")
        os._exit(3)  # Only the bounded hang watchdog bypasses interpreter exit.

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
        # Two checkpoints can each spend 3 x 10 s in the outside readers.
        keep["h"].start(90000)

    QTimer.singleShot(0, arm)
    code = main([sys.argv[0]])
    log("main returned %s" % code)
    return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    role = parser.add_mutually_exclusive_group(required=True)
    role.add_argument("--drive", action="store_true")
    role.add_argument("--case", choices=("wait", "mark", "wait-clear", "wait-flush"))
    role.add_argument("--read", choices=("raw", "qt"))
    args = parser.parse_args()
    if os.name != "nt":
        parser.exit(1, "Windows only; no clipboard operations were attempted.\n")
    try:
        if args.drive:
            status = drive()
        elif args.read:
            case, tag = os.environ["TC_CASE"], os.environ["TC_TAG"]
            try:
                (raw_read if args.read == "raw" else qt_read)(case, tag)
            except Exception as error:
                print(outside_line(case, tag, args.read, "reader", error=error), flush=True)
            status = 0
        else:
            status = child_case(args.case)
    except Exception as error:
        print(f"PROOF ERROR: {type(error).__name__}: {error}", flush=True)
        status = 1
    raise SystemExit(status)
