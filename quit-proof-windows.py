"""s64 probe 14: alpha, orientation and plain-Qt Windows clipboard pictures.

Place this file at the repository root; TC_SRC is an optional source override.
Run: python -X faulthandler quit-proof-windows.py --drive
The driver runs wait, wait-rgb32, wait-setimage, qt-rgb and qt-argb once.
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


def dib_picture(data):
    """Decode without compositing or throwing away a 32-bit alpha/reserved byte."""
    import io
    import struct
    from PIL import Image
    size, = struct.unpack_from("<I", data)
    channel_masks = None
    if size == 12:  # BITMAPCOREHEADER has RGBTRIPLE palette entries.
        width, height = struct.unpack_from("<HH", data, 4)
        bits, = struct.unpack_from("<H", data, 10)
        compression = 0
        palette, masks = (1 << bits) if bits <= 8 else 0, 0
        offset = size + 3 * palette
    elif 40 <= size <= len(data):
        width, height = struct.unpack_from("<ii", data, 4)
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
        if size >= 52 or (size == 40 and masks):
            channel_masks = list(struct.unpack_from("<III", data, 40))
            channel_masks.append(struct.unpack_from("<I", data, 52)[0]
                                 if size >= 56 or masks == 16 else 0)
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
    details = (f"width={width} height={height} bit_count={bits} "
               f"compression={compression}")
    if size >= 124:
        details += " masks=(%s)" % ",".join(f"0x{m:08x}" for m in channel_masks)
    if width <= 30 or abs(height) <= 269:
        raise ValueError(f"picture too small: {width}x{height}")
    if bits in (16, 32) and compression in (0, 3, 6):
        stride = ((width * bits + 31) // 32) * 4
        needed = stride * abs(height)
        pixels = data[offset:offset + needed]
        if len(pixels) != needed:
            raise ValueError("truncated DIB pixels")
        rgb_masks = (channel_masks[:3] if channel_masks and any(channel_masks[:3])
                     else [0xff0000, 0xff00, 0xff] if bits == 32
                     else [0x7c00, 0x03e0, 0x001f])
        alpha_mask = channel_masks[3] if channel_masks else 0
        # An unset alpha mask means reserved, not proof of opaque pixels.
        details += " alpha_source=" + ("mask" if alpha_mask else
                                       "reserved_byte" if bits == 32 else "opaque")
        rgba = bytearray(width * abs(height) * 4)

        def channel(word, mask):
            shift = (mask & -mask).bit_length() - 1
            maximum = mask >> shift
            return ((word & mask) >> shift) * 255 // maximum

        step = bits // 8
        for y in range(abs(height)):
            source_y = y if height < 0 else abs(height) - 1 - y
            row = source_y * stride
            for x in range(width):
                at = row + x * step
                word = int.from_bytes(pixels[at:at + step], "little")
                r, g, b = (channel(word, mask) for mask in rgb_masks)
                alpha = (channel(word, alpha_mask) if alpha_mask else
                         (word >> 24) & 255 if bits == 32 else 255)
                dest = (y * width + x) * 4
                rgba[dest:dest + 4] = bytes((r, g, b, alpha))
        return Image.frombytes("RGBA", (width, abs(height)), bytes(rgba)), details
    header = struct.pack("<2sIHHI", b"BM", 14 + len(data), 0, 0, 14 + offset)
    with Image.open(io.BytesIO(header + data)) as image:
        return image.convert("RGBA"), details + " alpha_source=decoder"


def picture_details(image, expected_path):
    """Compare RGB triples only; retain alpha in both diagnostic samples."""
    from PIL import Image
    expected_diff = flipped_diff = "n/a"
    if expected_path:
        with Image.open(expected_path) as expected:
            expected = expected.convert("RGB")
        if image.size != expected.size:
            raise ValueError(f"size differs: actual={image.size} expected={expected.size}")
        actual = image.convert("RGB").tobytes()

        def differing(reference):
            other = reference.tobytes()
            return sum(actual[i:i + 3] != other[i:i + 3]
                       for i in range(0, len(actual), 3))

        expected_diff = differing(expected)
        flipped_diff = differing(expected.transpose(Image.Transpose.FLIP_TOP_BOTTOM))
    return (f"px30={image.getpixel((30, 30))} px30_269={image.getpixel((30, 269))} "
            f"diff_expected={expected_diff} diff_flipped={flipped_diff}")


def raw_read(case, tag, expected_path=None):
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

    def bitmap_picture(handle):
        bitmap = Bitmap()
        if not get_object(handle, ctypes.sizeof(bitmap), ctypes.byref(bitmap)):
            raise ctypes.WinError(ctypes.get_last_error())
        width, height = bitmap.width, abs(bitmap.height)
        if width <= 30 or height <= 30:
            raise ValueError(f"bitmap too small: {width}x{height}")
        info = BitmapInfo()
        info.size = 40
        dc = create_dc(None)
        if not dc:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not get_bits(dc, handle, 0, height, None, ctypes.byref(info), 0):
                raise ctypes.WinError(ctypes.get_last_error())
            details = (f"width={info.width} height={info.height} "
                       f"bit_count={info.bits} compression={info.compression}")
            # CF_BITMAP has no packed DIB header. Above is its queried header;
            # below is the explicit GetDIBits conversion used for the samples.
            info = BitmapInfo()
            info.size, info.width, info.height = 40, width, -height
            info.planes, info.bits = 1, 32
            info.image_size = width * height * 4
            buffer = ctypes.create_string_buffer(info.image_size)
            rows = get_bits(dc, handle, 0, height, buffer, ctypes.byref(info), 0)
            if rows != height:
                raise OSError(f"GetDIBits returned {rows}/{height} rows")
            image = Image.frombytes("RGBA", (width, height), buffer.raw,
                                    "raw", "BGRA", width * 4, 1)
            return image, (details + " decoded_height=" + str(info.height)
                           + " decoded_bit_count=32 decoded_compression=0"
                           + " alpha_source=GetDIBits_reserved_byte")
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
                    image, details = bitmap_picture(handle)
                else:
                    data = bytes_for(handle)
                    if fmt in (8, 17):
                        image, details = dib_picture(data)
                    else:
                        with Image.open(io.BytesIO(data)) as image:
                            pixel = image.convert("RGB").getpixel((30, 30))
                if fmt in (2, 8, 17):
                    pixel = image.getpixel((30, 30))
                    details += " " + picture_details(image, expected_path)
                else:
                    details = ""
                line = outside_line(case, tag, "raw", label, pixel)
                print(line + (" " + details if details else ""), flush=True)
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


def outside_read(tag, *, case, env, summary, child=None, expected_path=None):
    """DRIVER only; each route owns a fresh process and a ten-second deadline."""
    read_env = dict(env, TC_CASE=case, TC_TAG=tag)
    for route in ("dotnet", "raw", "qt"):
        try:
            if child is not None and child.poll() is not None:
                raise RuntimeError("owner exited before live read")
            if route == "dotnet":
                output = dotnet_read(read_env)
            else:
                command = [sys.executable, "-X", "faulthandler",
                           str(Path(__file__).resolve()), "--read", route]
                if route == "raw" and expected_path is not None:
                    command.extend(("--expected", str(expected_path)))
                output = subprocess.run(
                    command, env=read_env, check=True,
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
    # Preserve OUT/COPY/PICTURE records, packing complete records as needed.
    # At most 88 data lines plus the two delimiters = 90 physical lines.
    width = max(1, (len(records) + 87) // 88)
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
        with tempfile.TemporaryDirectory(prefix="annotshot-s64-probe14-") as scratch:
            root = Path(scratch)
            for case in ("wait", "wait-rgb32", "wait-setimage", "qt-rgb", "qt-argb"):
                folder = root / case
                expected = folder / (case + "-expected.png")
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
                                             summary=summary, child=child,
                                             expected_path=expected if tag == "live" else None)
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
                                   if line.startswith(("COPY ", "PICTURE ")))
                    print(f"CHILD case={case} exit={code} "
                          f"hex=0x{code & 0xffffffff:08x}", flush=True)
                    outside_read("exit", case=case, env=env, summary=summary,
                                 expected_path=expected)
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

        def rgb32_document():
            if case == "wait-rgb32" and keep.get("rgb32_doc") is not window.doc:
                original_render = window.doc.render_image
                window.doc.render_image = lambda: original_render().convertToFormat(
                    QImage.Format_RGB32)
                keep["rgb32_doc"] = window.doc

        def copy_picture(*, automatic=False):
            try:
                # Capture binds a new doc before it calls _copy_picture.
                rgb32_document()
                p = window.doc.render_image()
                print(f"PICTURE case={case} automatic={automatic} format={p.format()} "
                      f"alpha_channel={p.hasAlphaChannel()} "
                      f"px30={p.pixelColor(30, 30).getRgb()} "
                      f"px0={p.pixelColor(0, 0).getRgb()}", flush=True)
                result = original_copy(automatic=automatic)
                print(f"COPY case={case} automatic={automatic} result={result}",
                      flush=True)
                if result is True and automatic and case == "wait-setimage":
                    QApplication.clipboard().setImage(window.doc.render_image())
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
        rgb32_document()  # Also cover a capture path that did not copy.
        snap("after_capture_done")
        log("copied; ours=%s" % window._clipboard_still_ours())
        (out / "capture-ready").touch()
        wait_for_driver("first-read-done", step2)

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
        QTimer.singleShot(600, wait_ready)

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


def qt_case(case):
    """Plain QGuiApplication owner: this route never imports Annotshot."""
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QGuiApplication, QImage, QPainter, QPen, QColor
    app = QGuiApplication(["plain-qt-clipboard-owner"])
    if app.platformName() != "windows":
        raise RuntimeError("the proof requires the real windows platform")
    out = Path(os.environ["TC_OUT"])
    keep = {}
    image_format = (QImage.Format_RGB32 if case == "qt-rgb"
                    else QImage.Format_ARGB32_Premultiplied)
    image = QImage(400, 300, image_format)
    image.fill(0xff2060c0)
    keep["first"] = image

    def wait_for_driver(filename, then):
        timer = QTimer()
        keep[filename] = timer
        timer.setInterval(20)

        def read_done():
            if (out / filename).exists():
                timer.stop()
                then()

        timer.timeout.connect(read_done)
        timer.start()

    def live_ready():
        (out / "wait-ready").touch()
        wait_for_driver("wait-read-done", app.quit)

    def marked_copy():
        marked = image.copy()
        painter = QPainter(marked)
        painter.setPen(QPen(QColor(229, 57, 53), 3))
        painter.drawRect(30, 30, 180, 90)
        painter.end()
        keep["marked"] = marked
        if not marked.save(str(out / (case + "-expected.png"))):
            raise RuntimeError("could not save expected picture")
        app.clipboard().setImage(marked)
        QTimer.singleShot(300, live_ready)

    def first_ready():
        (out / "capture-ready").touch()
        wait_for_driver("first-read-done", marked_copy)

    # Both 300 ms intervals run the event loop, including delayed rendering.
    app.clipboard().setImage(image)
    QTimer.singleShot(300, first_ready)
    watchdog = QTimer()
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(lambda: os._exit(3))
    watchdog.start(90000)
    return app.exec()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    role = parser.add_mutually_exclusive_group(required=True)
    role.add_argument("--drive", action="store_true")
    role.add_argument("--case", choices=("wait", "wait-rgb32", "wait-setimage",
                                        "qt-rgb", "qt-argb"))
    role.add_argument("--read", choices=("raw", "qt"))
    parser.add_argument("--expected", help="marked PNG for raw RGB comparisons")
    args = parser.parse_args()
    if os.name != "nt":
        parser.exit(1, "Windows only; no clipboard operations were attempted.\n")
    try:
        if args.drive:
            status = drive()
        elif args.read:
            case, tag = os.environ["TC_CASE"], os.environ["TC_TAG"]
            try:
                if args.read == "raw":
                    raw_read(case, tag, args.expected)
                else:
                    qt_read(case, tag)
            except Exception as error:
                print(outside_line(case, tag, args.read, "reader", error=error), flush=True)
            status = 0
        else:
            status = qt_case(args.case) if args.case.startswith("qt-") else child_case(args.case)
    except Exception as error:
        print(f"PROOF ERROR: {type(error).__name__}: {error}", flush=True)
        status = 1
    raise SystemExit(status)
