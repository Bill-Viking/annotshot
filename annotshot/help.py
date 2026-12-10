"""About Annotshot and Help.

One function, `about_widget`, builds the About content for both places it
shows: the About Annotshot… window (the right-click menu) and the Settings
window's About tab. `HelpWindow` shows the user manual the app carries, with
the user's own keys at the top, and two buttons to the project's pages.
"""
from __future__ import annotations

import os
import posixpath
import re
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QImage, QTextCursor
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QTextBrowser,
                               QVBoxLayout, QWidget)

from . import __version__
from . import feedback as feedback_support
from .keywords import key_words

PUBLISHER = "Bill Moldestad"
PROJECT_URL = "https://github.com/Bill-Viking/annotshot"
ISSUES_URL = PROJECT_URL + "/issues"
MANUAL_URL = PROJECT_URL + "/blob/main/docs/USER-MANUAL.md"
PRIVACY_URL = PROJECT_URL + "/blob/main/docs/PRIVACY.md"
PRIVACY_SUMMARY = (
    "Annotshot captures and edits pictures on your computer. By default, it keeps "
    "each capture in Recent captures and copies it to the clipboard. You can turn "
    "either option off in Settings… → Capture. Turning off Recent leaves earlier "
    "pictures in place. Send feedback shows our address and version details; "
    "it sends nothing.")
NO_PRIVACY = ("This copy of Annotshot could not open the full privacy page. "
              "Choose Open on GitHub to read it online.")
ABOUT_LINE = ("Capture a region or a window, annotate it, copy or save it, "
              "and keep the project editable.")
LICENCE_LINE = "MIT licence"
NO_NOTICES = "No notices are bundled with this copy of Annotshot."
NO_MANUAL = ("The user manual is not in this copy of Annotshot. "
             "Click Open on GitHub to read it there.")
NO_KEY = "no key"
ICON_SIZE = 64
BUILD_STAMP = "annotshot-build.txt"


def open_url(url: str) -> bool:
    """Ask the system to open a web page or a mail draft."""
    return QDesktopServices.openUrl(QUrl(url))


def _root() -> Path:
    from .__main__ import app_root
    return app_root()


def _reader_roots(root: Path) -> tuple[Path, ...]:
    """Allow PyInstaller's data links only inside the running Mac bundle.

    Resolve the app itself first. A redirected Contents, Frameworks or
    Resources directory must never make its destination a trusted root.
    The caller handles missing paths and symlink loops.
    """
    admitted = root.resolve(strict=True)
    if not admitted.is_dir() or not os.access(admitted, os.R_OK | os.X_OK):
        return ()
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        return (admitted,)

    exe = Path(sys.executable)
    app = exe.parent.parent.parent
    if app.suffix != ".app" or exe.parent != app / "Contents" / "MacOS":
        return (admitted,)  # a plain one-folder build
    contents = app.resolve(strict=True) / "Contents"
    if (admitted != contents / "Frameworks"
            or exe.resolve(strict=True).parent != contents / "MacOS"):
        return ()
    resources = contents / "Resources"
    if (resources.is_dir() and resources.resolve(strict=True) == resources
            and os.access(resources, os.R_OK | os.X_OK)):
        return admitted, resources
    return (admitted,)


def _local_file(url: QUrl, base: QUrl = QUrl(), root: Path | None = None) -> Path | None:
    """Resolve a document resource, then admit a readable file under the
    canonical bundle roots. Reject network names before any filesystem call.
    The text readers, Qt loader and image fitter share this boundary."""
    if (not url.isValid() or url.authority() or url.scheme() not in ("", "file")
            or url.path().startswith("//") or "\\" in url.path()):
        return None
    local = base.resolved(url)
    if not local.isValid() or not local.isLocalFile() or local.authority():
        return None
    name = local.toLocalFile()
    # Qt accepts UNC names as local files, including file:////server/share.
    # Backslashes are not used in bundled document URLs on any platform.
    if not name or "\\" in name or name.startswith("//"):
        return None
    try:
        roots = _reader_roots(_root() if root is None else root)
        path = Path(name).resolve(strict=True)
        # Keep the host's case and drive semantics for both roots.
        if (any(path.is_relative_to(folder) for folder in roots)
                and path.is_file() and os.access(path, os.R_OK)):
            return path
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _bundled_text(relative: Path | str, root: Path | None = None) -> str | None:
    root = _root() if root is None else root
    path = _local_file(QUrl.fromLocalFile(str(root / relative)), root=root)
    if path is not None:
        try:
            text = path.read_text(encoding="utf-8")
            return text if text.strip() else None
        except (OSError, UnicodeDecodeError):
            pass
    return None


def _project_link(url: QUrl) -> bool:
    """Only HTTPS pages in this repository may leave the offline reader."""
    if (not url.isValid() or url.scheme() != "https" or url.host() != "github.com"
            or "@" in url.authority() or url.port() not in (-1, 443)):
        return False
    path = url.path(QUrl.FullyDecoded)
    if "\\" in path:
        return False
    parts = posixpath.normpath(path).split("/")
    return parts[:3] == ["", "Bill-Viking", "annotshot"]


# -- About ----------------------------------------------------------------------
def build_stamp() -> str:
    """The packaged build instant, in the reader's local time; from source,
    the newest package file's date. An unreadable/invalid stamp gives ''."""
    # ASSUMES: packaging carries a valid epoch stamp. A damaged/missing stamp
    # omits the line; installation dates are never substituted for it.
    try:
        if getattr(sys, "frozen", False):
            raw = _bundled_text(BUILD_STAMP)
            if raw is None or re.fullmatch(r"[0-9]{1,12}", raw.strip()) is None:
                return ""
            stamp = int(raw.strip())
        else:
            stamp = max(f.stat().st_mtime
                        for f in Path(__file__).resolve().parent.glob("*.py"))
        return time.strftime("%a %d %b %Y, %H:%M", time.localtime(stamp))
    except (OSError, ValueError, OverflowError):
        return ""


def about_widget(parent=None, on_help=None) -> QWidget:
    """The About content: the icon, name and version, one line of what it
    does, the publisher, the project page, the licence, and the buttons for
    the third-party notices (and Help, when `on_help` is given)."""
    from .app import app_icon
    w = QWidget(parent)
    w.setObjectName("about")
    box = QVBoxLayout(w)
    box.setSpacing(8)
    icon = QLabel(w)
    icon.setObjectName("aboutIcon")
    icon.setPixmap(app_icon().pixmap(QSize(ICON_SIZE, ICON_SIZE)))
    icon.setFixedSize(ICON_SIZE, ICON_SIZE)
    name = QLabel(f"Annotshot {__version__}", w)
    name.setObjectName("aboutName")
    big = QFont(name.font())
    if big.pointSizeF() > 0:
        big.setPointSizeF(big.pointSizeF() * 1.5)
    else:                           # a font sized in pixels (the style sheet)
        big.setPixelSize(round(max(big.pixelSize(), 12) * 1.5))
    big.setBold(True)
    name.setFont(big)
    head = QHBoxLayout()
    head.addWidget(icon)
    head.addSpacing(10)
    titles = QVBoxLayout()
    titles.setSpacing(2)
    titles.addWidget(name)
    built = build_stamp()
    if built:                       # tells two builds of one version apart
        build = QLabel(f"Build: {built}", w)
        build.setObjectName("aboutBuild")
        build.setTextInteractionFlags(Qt.TextSelectableByMouse)
        titles.addWidget(build)
    head.addLayout(titles, 1)
    box.addLayout(head)
    line = QLabel(ABOUT_LINE, w)
    line.setWordWrap(True)
    box.addWidget(line)
    study_line = QLabel('AI models wrote Annotshot. Its maker directed and tested it.', w)
    study_line.setObjectName("aboutStudy1")
    study_line.setTextFormat(Qt.PlainText)
    study_line.setWordWrap(True)
    box.addWidget(study_line)
    study_line = QLabel('Through November 19, 2026, the project had 511 commits across 13 dates.', w)
    study_line.setObjectName("aboutStudy2")
    study_line.setTextFormat(Qt.PlainText)
    study_line.setWordWrap(True)
    box.addWidget(study_line)
    study_line = QLabel('Read “How Annotshot was built” in Help.', w)
    study_line.setObjectName("aboutStudy3")
    study_line.setTextFormat(Qt.PlainText)
    study_line.setWordWrap(True)
    box.addWidget(study_line)
    box.addWidget(QLabel(PUBLISHER, w))
    link = QLabel(f'<a href="{PROJECT_URL}">{PROJECT_URL}</a>', w)
    link.setObjectName("aboutLink")
    link.setTextFormat(Qt.RichText)
    link.setTextInteractionFlags(Qt.TextBrowserInteraction)
    link.setOpenExternalLinks(True)
    box.addWidget(link)
    if on_help is not None:
        help_button = QPushButton("Help", w)
        help_button.setObjectName("helpButton")
        help_button.clicked.connect(on_help)
        box.addWidget(help_button)
    feedback = QPushButton("Send feedback…", w)
    feedback.setObjectName("feedbackButton")
    feedback.setToolTip(feedback_support.TIP)
    feedback.clicked.connect(lambda: feedback_support.FeedbackBox(w.window()).open())
    box.addWidget(feedback)
    box.addWidget(QLabel(LICENCE_LINE, w))
    buttons = QHBoxLayout()
    notices = QPushButton("Third-party notices", w)
    notices.setObjectName("noticesButton")
    notices.clicked.connect(lambda: show_notices(w.window()))
    buttons.addWidget(notices)
    buttons.addStretch(1)
    box.addLayout(buttons)
    box.addStretch(1)
    return w


class AboutDialog(QDialog):
    def __init__(self, parent=None, on_help=None):
        super().__init__(parent)
        self.setWindowTitle("About Annotshot")
        box = QVBoxLayout(self)
        self.about = about_widget(self, on_help)
        box.addWidget(self.about)
        close = QDialogButtonBox(QDialogButtonBox.Close, self)
        close.rejected.connect(self.reject)
        box.addWidget(close)


# -- the third-party notices ------------------------------------------------------
def notice_files(root: Path | None = None) -> list[Path]:
    """The notice and licence texts the app carries: THIRD-PARTY-NOTICES.md
    and LICENSE (in a public build), then every text in the licences
    folder."""
    from .__main__ import licence_folder
    root = _root() if root is None else root
    files = [root / n for n in ("THIRD-PARTY-NOTICES.md", "LICENSE")
             if (root / n).is_file()]
    folder = licence_folder(root)
    if folder.is_dir():
        files += sorted(p for p in folder.iterdir() if p.is_file())
    return files


def notices_text(root: Path | None = None) -> str:
    parts = []
    for path in notice_files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            text = f"(could not read it: {e})"
        rule = "=" * 72
        parts.append(f"{rule}\n{path.name}\n{rule}\n\n{text.strip()}\n")
    return "\n\n".join(parts) if parts else NO_NOTICES


class TextWindow(QDialog):
    """A read-only text that scrolls (the notices)."""

    def __init__(self, title: str, text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.text = QPlainTextEdit(self)
        self.text.setReadOnly(True)
        self.text.setPlainText(text)
        self.text.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        close = QDialogButtonBox(QDialogButtonBox.Close, self)
        close.rejected.connect(self.reject)
        box = QVBoxLayout(self)
        box.addWidget(self.text)
        box.addWidget(close)
        self.resize(700, 600)


def show_notices(parent=None) -> TextWindow:
    window = TextWindow("Third-party notices", notices_text(), parent)
    window.setAttribute(Qt.WA_DeleteOnClose)
    window.show()
    return window


# -- Help ---------------------------------------------------------------------------
def _cell(text: str) -> str:
    """Text safe inside a Markdown table cell."""
    for ch in "\\|[]*_`":
        text = text.replace(ch, "\\" + ch)
    return text


def keys_text(seqs) -> str:
    keys = [key_words(s) for s in seqs if not s.isEmpty()]
    return " or ".join(keys) if keys else NO_KEY


def shortcuts_markdown(rows) -> str:
    """The Keyboard shortcuts section from (what it does, [key sequences])."""
    lines = ["## Keyboard shortcuts", "",
             "Your keys as they are set now (change them in **Settings…**). "
             "The table further down lists the keys Annotshot starts with. "
             "The default capture key is Control+Command+Space on Mac and Ctrl+Alt+Space on Windows. "
             "Same area is a button on the capture bar. Hover to preview it, "
             "then click once to capture it. No key takes the last area.",
             "", "| Keys | Does |", "|---|---|"]
    lines += [f"| {_cell(keys_text(seqs))} | {_cell(name)} |"
              for name, seqs in rows]
    return "\n".join(lines) + "\n"


def manual_text(root: Path | None = None) -> str | None:
    from .__main__ import MANUAL
    return _bundled_text(MANUAL, root)


def help_markdown(rows, manual: str | None) -> str:
    """The manual with the live shortcuts section inserted at its top: after
    its title and date line, before its first section."""
    keys = shortcuts_markdown(rows)
    if manual is None:
        return (f"# Annotshot help\n\n{NO_MANUAL}\n\n{keys}\n\n"
                f"## Privacy\n\n{PRIVACY_SUMMARY}\n\n"
                f"[How it stays private]({PRIVACY_URL})")
    lines = manual.splitlines()
    at = next((i for i, l in enumerate(lines) if l.startswith("## ")),
              len(lines))
    return "\n".join(lines[:at]) + "\n\n" + keys + "\n" + "\n".join(lines[at:])


class LocalBrowser(QTextBrowser):
    """Read bundled pictures only, without fetching remote resources."""

    def loadResource(self, kind, url):
        path = _local_file(url, self.document().baseUrl())
        if path is not None:
            return super().loadResource(kind, QUrl.fromLocalFile(str(path)))
        return None


class HelpWindow(QDialog):
    """The manual, the user's own keys at the top, and two buttons to the
    project's pages. It does not block the editor."""

    privacyRequested = Signal()

    def __init__(self, rows, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Annotshot help")
        self.setModal(False)
        self.browser = LocalBrowser(self)
        self.browser.setOpenExternalLinks(False)
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self._link)
        self.github = QPushButton("Open on GitHub", self)
        self.github.setToolTip(MANUAL_URL)
        self.github.clicked.connect(lambda: open_url(MANUAL_URL))
        self.report = QPushButton("Report a problem", self)
        self.report.setToolTip(feedback_support.TIP)
        self.report.clicked.connect(lambda: feedback_support.FeedbackBox(self).open())
        close = QDialogButtonBox(QDialogButtonBox.Close, self)
        close.rejected.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.github)
        bottom.addWidget(self.report)
        bottom.addStretch(1)
        bottom.addWidget(close)
        box = QVBoxLayout(self)
        box.addWidget(self.browser)
        box.addLayout(bottom)
        self.resize(760, 720)
        self.refresh(rows)

    def _link(self, url):
        if url.toString() == PRIVACY_URL:
            self.privacyRequested.emit()
        elif (not url.scheme() and not url.authority() and not url.path()
              and not url.hasQuery() and url.hasFragment()):
            self.browser.scrollToAnchor(url.fragment())
        elif _project_link(url):
            open_url(url.toString())

    def refresh(self, rows) -> None:
        """Show the manual again with the keys as they are now. Pictures
        the manual names that are not on this computer are left out."""
        from .__main__ import MANUAL
        position = self.browser.verticalScrollBar().value()
        self.browser.document().setBaseUrl(QUrl.fromLocalFile(str(_root() / MANUAL)))
        self.browser.setSearchPaths([str(_root() / MANUAL.parent)])
        self.browser.setMarkdown(help_markdown(rows, manual_text()).replace(
            "## Privacy", '<a name="privacy"></a>\n\n## Privacy'))
        self.browser.verticalScrollBar().setValue(position)


class PrivacyWindow(QDialog):
    """The offline policy, independent of Help and its reading position."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("How it stays private")
        self.setModal(False)
        self.browser = LocalBrowser(self)
        self.browser.setOpenLinks(False)
        self.browser.setOpenExternalLinks(False)
        self.github = QPushButton("Open on GitHub", self)
        self.github.setToolTip(PRIVACY_URL)
        self.github.clicked.connect(self._open_github)
        self.failure = QLabel(self)
        self.failure.setTextFormat(Qt.PlainText)
        self.failure.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.failure.setWordWrap(True)
        self.failure.hide()
        self.close_buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        self.close_buttons.rejected.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.github)
        bottom.addStretch(1)
        bottom.addWidget(self.close_buttons)
        box = QVBoxLayout(self)
        box.addWidget(self.browser)
        box.addWidget(self.failure)
        box.addLayout(bottom)
        self.resize(760, 720)
        self.refresh()
        self.browser.viewport().installEventFilter(self)

    def refresh(self):
        from .__main__ import PRIVACY
        path = _root() / PRIVACY
        position = self.browser.verticalScrollBar().value()
        text = _bundled_text(PRIVACY) or ""
        self.browser.document().setBaseUrl(QUrl.fromLocalFile(str(path)))
        self.browser.setSearchPaths([str(path.parent)])
        # ASSUMES: the bundled policy is readable. A damaged copy keeps the
        # short answer available locally and never switches to the web.
        self.browser.setMarkdown(text if text.strip() else
            f"# How it stays private\n\n{PRIVACY_SUMMARY}\n\n{NO_PRIVACY}")
        self._fit_images()
        self.browser.verticalScrollBar().setValue(position)

    def _fit_images(self):
        document = self.browser.document()
        position = self.browser.verticalScrollBar().value()
        width = max(1, self.browser.viewport().width() - 2 * document.documentMargin())
        block = document.begin()
        while block.isValid():
            fragment = block.begin()
            while not fragment.atEnd():
                part = fragment.fragment()
                fmt = part.charFormat()
                if fmt.isImageFormat():
                    fmt = fmt.toImageFormat()
                    path = _local_file(QUrl(fmt.name()), document.baseUrl())
                    image = QImage(str(path)) if path is not None else QImage()
                    if not image.isNull():
                        fitted = min(width, image.width())
                        fmt.setWidth(fitted)
                        fmt.setHeight(image.height() * fitted / image.width())
                        cursor = QTextCursor(document)
                        cursor.setPosition(part.position())
                        cursor.setPosition(part.position() + part.length(), QTextCursor.KeepAnchor)
                        cursor.setCharFormat(fmt)
                fragment += 1
            block = block.next()
        self.browser.verticalScrollBar().setValue(position)

    def eventFilter(self, watched, event):
        # The dialog resizes before its layout gives the reader its new
        # width. Let the browser handle that resize (including scrollbars)
        # before fitting against the viewport's actual width.
        if (watched is self.browser.viewport() and event.type() == QEvent.Resize
                and event.size().width() != event.oldSize().width()):
            # Closing the window can destroy the browser before this turn.
            QTimer.singleShot(0, self, self._fit_images)
        return super().eventFilter(watched, event)

    def _open_github(self):
        position = self.browser.verticalScrollBar().value()
        if not open_url(PRIVACY_URL):
            self.failure.setText("Could not open the privacy page in your browser.\n" + PRIVACY_URL)
            self.failure.show()
        else:
            self.failure.hide()
        self.browser.verticalScrollBar().setValue(position)
