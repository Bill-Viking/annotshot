"""`python -m annotshot` starts the app.

    --version   print the version and exit 0
    --agent FILE  run one local JSON request and write a separate result
    --check     headless self-check: build the QApplication and the main
                window offscreen (never shown), save a small picture as Word
                and PowerPoint and re-open both; find the user manual that
                Help shows, the privacy page and both PNGs, and the pixel
                font it carries; a frozen app
                also renders Help, Privacy and About offscreen, checks
                the displayed build stamp and finds its licence texts
                (the GNU texts and the OFL);
                print "Annotshot <version> OK"
                and exit 0; any exception is printed and exits 1
    <file>      an editable file (.annotshot) opens in the window
"""
import os
import sys
from pathlib import Path

from .packaged import app_data_directory, is_packaged


def _check_file() -> Path:
    """A packaged self-check's receipt belongs in the user's app data."""
    if is_packaged():
        folder = app_data_directory()
        folder.mkdir(parents=True, exist_ok=True)
        return folder / "check.txt"
    return Path(sys.executable).resolve().parent / "check.txt"


def _say(line: str, to_file: bool = False) -> None:
    """Print a line where it can be read. A windowed (no console) frozen
    exe on Windows has no stdout, so only then does the frozen app write
    check.txt in app data when packaged, else beside the exe. With working
    stdout (macOS and Linux) it writes nothing, so a signed bundle is never
    changed. A stdout that refuses the line counts as none, so the verdict
    is never lost."""
    printed = False
    if sys.stdout is not None:
        try:
            print(line, flush=True)
            printed = True
        except (OSError, ValueError):   # a closed or broken stdout
            pass
    if to_file and not printed and getattr(sys, "frozen", False):
        try:
            _check_file().write_text(line + "\n", encoding="utf-8")
        except OSError:
            pass


def _check_office() -> None:
    """Save a 4x4 picture as Word and PowerPoint in a scratch folder and
    re-open each: proves the two libraries (and their own data files) ride
    with the app."""
    import tempfile
    from PySide6.QtGui import QColor, QImage
    from docx import Document
    from pptx import Presentation
    from annotshot.office import export_docx, export_pptx
    img = QImage(4, 4, QImage.Format_ARGB32)
    img.fill(QColor("#0878D5"))
    temp_root = None
    if is_packaged():
        from PySide6.QtCore import QStandardPaths
        location = QStandardPaths.writableLocation(QStandardPaths.TempLocation)
        temp_root = (Path(location) if location and Path(location).is_absolute()
                     else app_data_directory())
        temp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=temp_root) as tmp:
        docx_path, pptx_path = f"{tmp}/check.docx", f"{tmp}/check.pptx"
        export_docx(img, docx_path)
        export_pptx(img, pptx_path)
        if len(Document(docx_path).inline_shapes) != 1:
            raise RuntimeError("the Word export holds no picture")
        prs = Presentation(pptx_path)
        pictures = [s for slide in prs.slides for s in slide.shapes
                    if s.shape_type == 13]          # MSO_SHAPE_TYPE.PICTURE
        if len(pictures) != 1:
            raise RuntimeError("the PowerPoint export holds no picture")


LICENCE_TEXTS = ("LGPL-3.0.txt", "GPL-3.0.txt", "OFL-VT323.txt")
MANUAL = Path("docs") / "USER-MANUAL.md"
PRIVACY = Path("docs") / "PRIVACY.md"
PRIVACY_IMAGES = (Path("docs/privacy/recent-menu-macos.png"),
                  Path("docs/privacy/capture-settings-windows.png"))


def app_root() -> Path:
    """Where the files the app carries sit: a frozen app's bundle folder
    (PyInstaller's _MEIPASS, else the exe's folder), else the source tree.
    ASSUMES: a frozen build lays its data files out from that root as
    packaging/annotshot.spec says (licenses/, docs/, the notices)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def licence_folder(root: Path) -> Path:
    """The GNU texts: <root>/licenses in a build, packaging/licenses in the
    source tree."""
    built = root / "licenses"
    return built if built.is_dir() else root / "packaging" / "licenses"


def _missing_text(root: Path, relative: Path, label: str) -> RuntimeError:
    """Distinguish an absent or refused file from a failed text read."""
    from PySide6.QtCore import QUrl
    from .help import _local_file
    url = QUrl.fromLocalFile(str(root / relative))
    problem = ("missing or unreadable" if _local_file(url, root=root) is None
               else "empty or unreadable")
    return RuntimeError(f"the {label} {relative.as_posix()} is {problem}")


def _check_manual(root: Path) -> int:
    """Count the lines that the Help reader can actually display."""
    from .help import manual_text
    text = manual_text(root)
    if not text or not text.strip():
        raise _missing_text(root, MANUAL, "user manual")
    return len(text.splitlines())


def _check_licences(root: Path) -> int:
    """In a frozen app, the two GNU licence texts and the pixel font's SIL
    Open Font License must sit in <root>/licenses (the LGPL asks that Qt's
    licence text travel with it; the OFL that the font's does). Returns how many
    licence files the app carries; raises naming the first missing text."""
    folder = root / "licenses"
    for name in LICENCE_TEXTS:
        if not (folder / name).is_file():
            raise RuntimeError(
                f"the licence text licenses/{name} is missing from the app")
    found = [p for p in folder.iterdir() if p.is_file()]
    found += [root / n for n in ("LICENSE", "THIRD-PARTY-NOTICES.md")
              if (root / n).is_file()]
    found += [p for p in root.glob("*.dist-info/**/*")
              if p.is_file() and p.name.upper().startswith(("LICEN", "COPYING"))]
    return len(found)


def _check_privacy(root: Path) -> int:
    """Release gate, separate from the installed reader's recovery path."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QImageReader
    from .help import _bundled_text, _local_file
    if _bundled_text(PRIVACY, root) is None:
        raise _missing_text(root, PRIVACY, "privacy page")
    for image in PRIVACY_IMAGES:
        path = _local_file(QUrl.fromLocalFile(str(root / image)), root=root)
        if path is None:
            raise RuntimeError(f"the privacy image {image.as_posix()} is missing or unreadable")
        reader = QImageReader(str(path))
        if bytes(reader.format()).lower() != b"png" or reader.read().isNull():
            raise RuntimeError(f"the privacy image {image.as_posix()} is missing or unreadable")
    return len(PRIVACY_IMAGES)


def _check_dialogs(parent) -> None:
    """Exercise the packaged widgets themselves, entirely offscreen."""
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QLabel
    from . import help

    manual = help.HelpWindow([], parent)
    privacy = help.PrivacyWindow(parent)
    about = help.AboutDialog(parent)
    for dialog in (manual, privacy, about):
        dialog.ensurePolished()
        dialog.adjustSize()
        image = QImage(dialog.size(), QImage.Format_ARGB32)
        if image.isNull():
            raise RuntimeError(f"could not render {dialog.windowTitle()}")
        dialog.render(image)
    for dialog, path, name in ((manual, MANUAL, "user manual"),
                               (privacy, PRIVACY, "privacy page")):
        # Both documents have plain section headings. A title alone can
        # also appear in the short fallback shown when a reader fails.
        source = help._bundled_text(path) or ""
        heading = next((line.lstrip("#").strip() for line in source.splitlines()
                        if line.startswith("##") and line.lstrip("#").startswith(" ")), "")
        if not heading or heading not in dialog.browser.toPlainText():
            raise RuntimeError(f"the {name} did not load in its window")
    stamp = help.build_stamp()
    label = about.findChild(QLabel, "aboutBuild")
    if not stamp or label is None or label.isHidden() or label.text() != f"Build: {stamp}":
        raise RuntimeError("the About window did not show the build stamp")


def _check_window() -> None:
    """Exercise startup without opening the user's settings or Recent folder.

    On macOS a different HOME does not isolate native preferences. Give each
    reader an explicit INI path for the duration of this command.
    """
    import tempfile
    from PySide6.QtCore import QEvent, QSettings
    from annotshot import app, capture, mainwindow, theme

    readers = (capture, mainwindow, theme)
    original = [(module, module.QSettings) for module in readers]
    pictures = mainwindow.DEFAULT_DIR
    with tempfile.TemporaryDirectory() as folder:
        def settings(*_):
            return QSettings(str(Path(folder) / "check.ini"), QSettings.IniFormat)

        try:
            for module in readers:
                module.QSettings = settings
            mainwindow.DEFAULT_DIR = Path(folder) / "Pictures"
            application = app.make_app([sys.argv[0]])
            window = mainwindow.MainWindow()
            try:
                if window.isVisible():
                    raise RuntimeError("the main window was shown")
                if getattr(sys, "frozen", False):
                    _check_dialogs(window)
                    _say("Help, Privacy and About rendered offscreen OK")
            finally:
                window.deleteLater()
                application.sendPostedEvents(window, QEvent.DeferredDelete)
                application.processEvents()
        finally:
            mainwindow.DEFAULT_DIR = pictures
            for module, factory in original:
                module.QSettings = factory


def check() -> int:
    """Build the app and the main window offscreen; never show a window."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"   # before Qt loads
    if sys.platform == "win32":
        fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        if fonts.is_dir():
            os.environ.setdefault("QT_QPA_FONTDIR", str(fonts))
    from annotshot import __version__
    try:
        _check_window()
        _check_office()
        _say("office export OK")
        _say(f"manual OK ({_check_manual(app_root())} lines)")
        _say(f"privacy OK ({_check_privacy(app_root())} images)")
        from annotshot.typefaces import check_fonts
        _say(f"font OK ({', '.join(check_fonts())})")
        if getattr(sys, "frozen", False):
            from annotshot import macos
            if macos.supports_window_reader():
                if macos._window_library() is None:
                    raise RuntimeError("Cannot load the bundled libAnnotshotWindow.dylib window reader")
                _say("Window reader OK (libAnnotshotWindow.dylib loaded)")
            from annotshot.help import build_stamp
            stamp = build_stamp()
            if not stamp.strip():
                raise RuntimeError("the build stamp is missing, invalid or unreadable from the app")
            _say(f"build stamp OK ({stamp})")
            n = _check_licences(app_root())
            _say(f"licences OK ({n} files)")
    except BaseException as exc:            # noqa: BLE001 - report anything
        import traceback
        _say(f"Annotshot {__version__} FAILED: "
             + "".join(traceback.format_exception(
                 type(exc), exc, exc.__traceback__)).strip(), True)
        return 1
    _say(f"Annotshot {__version__} OK", True)
    return 0


def run(argv: list[str]) -> int:
    if "--agent" in argv:
        if len(argv) != 2 or argv[0] != "--agent":
            return 2
        from .agent import run as agent_run
        return agent_run(argv[1])
    if "--screen-permission" in argv:
        from annotshot.macos import screen_capture_state
        _say(screen_capture_state())
        return 0
    if "--version" in argv:
        from annotshot import __version__
        _say(__version__)
        return 0
    if "--check" in argv:
        return check()
    from annotshot.app import main
    return main([sys.argv[0], *argv])   # a file argument opens that file


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
