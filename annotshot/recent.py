"""Recent captures: every capture is kept in the Recent folder
(Pictures/Annotshot/Recent) as a pair — `<stamp>.png`, the original pixels,
never rewritten, and `<stamp>.annotshot`, the editable record beside it,
written by the autosave from the first edit on — and shown in a dock pane on
the right of the window as a column of thumbnails WITH their edits, newest at
the top. The last KEEP unedited captures are kept; an edited one is never
pruned.

A click opens a capture as the current picture; the right-click menu opens,
deletes both files (no question), shows the folder, or clears it all (asked
once). A file removed outside the app simply drops from the list at the next
refresh. Filing and every autosave write run on worker threads, so the
window never waits for the disk; a write that fails is one sentence on the
status line.
"""
from __future__ import annotations

import os
import ctypes
import errno
import hashlib
import io
import json
import time
from contextlib import contextmanager, ExitStack
import re
import stat
import sys
import threading
import uuid
import unicodedata
import warnings
import zipfile
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from typing import Callable
from types import SimpleNamespace

from PySide6.QtCore import (QDateTime, QEvent, QObject, QRect, QRunnable, QSize, Qt,
                            QThreadPool, QTimer, QUrl, Signal)
from PySide6.QtGui import (QDesktopServices, QFont, QIcon, QImage,
                           QImageReader, QPainter, QPen, QPixmap)
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QApplication, QDockWidget,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPushButton, QStyle, QStyledItemDelegate, QVBoxLayout,
                               QWidget)

from . import theme

KEEP = 12
TITLE = "Recent captures"
SETTING = "recent/keep"                 # QSettings key: file each capture
COUNT_SETTING = "recent/count-v1"
FIRST_WELCOME = "recent/first-welcome-v1"
COUNT_ERROR = "Enter a whole number from 0 to 100."
PAUSED_TEXT = "Recent keeping is paused. Choose a count to start again."
THUMB = QSize(160, 90)                  # 16:9, letterboxed
CURRENT_ROLE = Qt.UserRole + 1
PREVIEW_ROLE = Qt.UserRole + 2
DOCK_EDGES = (Qt.LeftDockWidgetArea, Qt.RightDockWidgetArea, Qt.BottomDockWidgetArea)
EDGE_NAMES = dict(zip(DOCK_EDGES, ('left', 'right', 'bottom')))
THUMB_GROUND = "#E9EDF1"                # Light's; the theme's "thumb-ground"
TIME_INK = "#7A8591"                    # Light's; the theme's "time-ink"
EMPTY_TEXT = "Your captures appear here."
CLEAR_QUESTION = ("Remove {count} from Recent captures{scope}? The pictures "
                  "in the Recent folder are deleted; files you saved "
                  "yourself are not touched.")
FIND_SCOPE = "Search words you typed in Text or Callout."
NO_MATCH_TEXT = "No annotations match. Find looks at words you typed with Text or Callout."
MAX_FIND_META = 4 * 1024 * 1024
MAX_FIND_DIRECTORY = 1024 * 1024
# Small libraries retain their immediate preview. Larger cold displays yield
# between individual decodes; a QGraphicsScene must stay on the UI thread.
IMMEDIATE_PREVIEWS = 24


def clear_question(count, filtered=False):
    return CLEAR_QUESTION.format(
        count='1 capture' if count == 1 else f'all {count} captures',
        scope=', including captures outside the results' if filtered else '')


def _captures(count):
    return f'{count} capture' + ('' if count == 1 else 's')


# The file names: an ISO date and time with '-' for ':' (Windows refuses a
# colon in a file name) and milliseconds, so names sort by time.
# ASSUMES: the files in the folder are named by stamp_name(); a file with any
# other .png name still shows, timed by its modification time.
NAME_FORMAT = "yyyy-MM-ddTHH-mm-ss-zzz"
NAME_RE = re.compile(
    r"^(\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d-\d{3})(?:-\d+)?\.(?:png|annotshot)$", re.IGNORECASE)
EDITABLE = ".annotshot"
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
          "Oct", "Nov", "Dec")


def _count(value) -> int | None:
    if type(value) is int:
        return value if 0 <= value <= 100 else None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,3}", value.strip()):
        number = int(value)
        return number if number <= 100 else None
    return None


def write_count(settings, number: int) -> None:
    if type(number) is not int or _count(number) is None:
        raise ValueError(COUNT_ERROR)
    settings.setValue(COUNT_SETTING, number)
    settings.setValue(SETTING, number == KEEP)  # real Boolean for 0.4.4
    settings.sync()


def read_count(settings) -> int | None:
    """A malformed numeric key wins over the old Boolean: pause, don't guess."""
    if not callable(getattr(settings, 'sync', None)):
        # Read-only preference views (the build check) expose reads only.
        # Migration belongs to a writable profile, not that inspection.
        if settings.contains(COUNT_SETTING):
            return _count(settings.value(COUNT_SETTING))
        return KEEP if settings.value(SETTING, True, type=bool) else 0
    settings.sync()
    if not settings.contains(COUNT_SETTING):
        number = KEEP if settings.value(SETTING, True, type=bool) else 0
        write_count(settings, number)
        return number
    stored_count = settings.value(COUNT_SETTING)
    number = _count(stored_count)
    if number is None:
        settings.setValue(SETTING, False)
        settings.sync()
        return None
    stored_legacy = settings.value(SETTING, number == KEEP)
    legacy = settings.value(SETTING, number == KEEP, type=bool)
    if legacy != (number == KEEP):
        number = KEEP if legacy else 0
        write_count(settings, number)
    elif (not settings.contains(SETTING) or type(stored_legacy) is not bool
          or type(stored_count) is not int):
        # INI settings lose scalar types across processes. Normalize the
        # valid loaded choice with typed writes; never coerce a bad count.
        write_count(settings, number)
    return number


def fresh_profile(settings, folder: Path) -> bool:
    # ASSUMES: startup has not yet written defaults. An uncertain inventory
    # is an established profile, never permission to offer setup or expire.
    if not all(callable(getattr(settings, name, None)) for name in (
            'allKeys', 'fallbacksEnabled', 'setFallbacksEnabled')):
        return False
    # Native QSettings can include system-wide preferences in allKeys().
    # Inspect only this profile, then restore the caller's lookup policy.
    fallbacks = settings.fallbacksEnabled()
    try:
        settings.setFallbacksEnabled(False)
        if settings.allKeys():
            return False
    except (OSError, RuntimeError):
        return False
    finally:
        settings.setFallbacksEnabled(fallbacks)
    try:
        _root_identity(folder)
        return not any(folder.iterdir())
    except FileNotFoundError:
        return not os.path.lexists(folder)
    except OSError:
        return False


class CountSpinBox(QAbstractSpinBox):
    """Keep the typed draft separate from the committed whole number.

    QSpinBox's built-in fixup silently rounds/restores invalid drafts before
    editingFinished. Here Return and blur validate the actual text first.
    """
    committed = Signal(int)
    invalid = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._value = KEEP
        self._draft_edited = False
        self.setFocusPolicy(Qt.StrongFocus)  # a wheel must not acquire focus
        self.setAccessibleName("Captures to keep")
        self.lineEdit().installEventFilter(self)
        self.lineEdit().textEdited.connect(self._edited)
        self.display(KEEP)

    def _edited(self, _text):
        self._draft_edited = True

    def value(self):
        return self._value

    def display(self, number):
        self._value = number or 0
        self.lineEdit().setText(str(number) if number else "Off")
        self._draft_edited = False

    def setValue(self, number):
        if _count(number) is None or type(number) is not int:
            raise ValueError(COUNT_ERROR)
        self.display(number)
        self.committed.emit(number)

    def commit(self):
        text = self.lineEdit().text().strip()
        number = 0 if text.casefold() == "off" else _count(text)
        if number is None:
            self.display(self._value)
            self.invalid.emit()
        else:
            self.setValue(number)

    def stepBy(self, steps):
        text = self.lineEdit().text().strip()
        number = 0 if text.casefold() == 'off' else _count(text)
        if number is None:
            self.commit()           # restore the last choice and name the error
            return
        self.setValue(max(0, min(100, number + steps)))

    def stepEnabled(self):
        flags = QAbstractSpinBox.StepNone
        if self._value < 100:
            flags |= QAbstractSpinBox.StepUpEnabled
        if self._value > 0:
            flags |= QAbstractSpinBox.StepDownEnabled
        return flags

    def wheelEvent(self, event):
        if not self.hasFocus() and not self.lineEdit().hasFocus():
            event.ignore()
            return
        super().wheelEvent(event)

    def eventFilter(self, obj, event):
        if obj is self.lineEdit() and event.type() == QEvent.FocusOut:
            self._commit_on_blur()
        return super().eventFilter(obj, event)

    def _commit_on_blur(self):
        expected = str(self._value) if self._value else 'Off'
        if self._draft_edited or self.lineEdit().text() != expected:
            self.commit()

    def focusOutEvent(self, event):
        # QAbstractSpinBox itself owns focus on the shipped Qt platforms;
        # its line edit alone does not receive every real focus transfer.
        self._commit_on_blur()
        super().focusOutEvent(event)

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() in (
                Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.commit()
            event.accept()
            return
        super().keyPressEvent(event)


class CaptureCountControl(QWidget):
    def __init__(self, window, parent=None, *, earlier=False):
        super().__init__(parent)
        self.window_ = window
        # Settings names pictures an earlier version kept (they never
        # expire). The first Welcome is shown only while Recent is empty
        # (fresh_profile), so that sentence would be about nothing there.
        self.earlier_ = earlier
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        self.caption = QLabel("Captures to keep", self)
        self.caption.setWordWrap(True)
        self.spin = CountSpinBox(self)
        self.spin.setObjectName("captureCount")
        self.caption.setBuddy(self.spin)
        self.note = QLabel(self)
        self.error = QLabel(self)
        for label in (self.note, self.error):
            label.setWordWrap(True)
            label.setTextFormat(Qt.PlainText)
        for widget in (self.caption, self.spin, self.note, self.error):
            box.addWidget(widget)
        self.spin.committed.connect(window.set_capture_count)
        self.spin.invalid.connect(self._invalid)
        window.captureCountChanged.connect(self.refresh)
        self.refresh()

    def _invalid(self):
        self.error.setText(COUNT_ERROR)
        self.error.show()

    def refresh(self):
        number = self.window_.capture_count()
        self.spin.display(number)
        self.error.clear()
        self.error.hide()
        self.note.setText(PAUSED_TEXT if number is None else
                          "New captures won’t be kept." if number == 0 else
                          "Recent keeps the newest " +
                          ("capture" if number == 1 else f"{number} captures") +
                          ". When the next capture is saved to Recent, older ones "
                          "without edits are removed." +
                          (" Pictures from an earlier version stay until you "
                           "delete them." if self.earlier_ else ""))
        self.spin.setAccessibleDescription(self.note.text())

    def commit(self):
        # Do not turn a paused or untouched field into an explicit Off pick.
        expected = str(self.spin.value()) if self.spin.value() else "Off"
        if self.spin.lineEdit().text() != expected:
            self.spin.commit()


def stamp_name(when: QDateTime) -> str:
    return when.toString(NAME_FORMAT) + ".png"


def editable_for(path) -> Path:
    """The editable record beside a capture's PNG (existing or to be
    written)."""
    return Path(path).with_suffix(EDITABLE)


def png_for(path) -> Path:
    return Path(path).with_suffix(".png")


def _companions(path, entries) -> tuple[Path, Path]:
    """Choose actual companion names from one capture's inventory entries."""
    png = next((p for p in entries if p.suffix.lower() == '.png'), png_for(path))
    editable = next((p for p in entries if p.suffix.lower() == EDITABLE), editable_for(path))
    return png, editable


def _without_extended_prefix(path: str) -> str:
    """Remove Windows' extended path prefix by text, on any system."""
    if path[:8].upper() == "\\\\?\\UNC\\":
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def taken_at(path: Path) -> QDateTime:
    """When the capture was taken: from its name, else the file's time."""
    m = NAME_RE.match(path.name)
    if m:
        when = QDateTime.fromString(m.group(1), NAME_FORMAT)
        if when.isValid():
            return when
    try:
        return QDateTime.fromSecsSinceEpoch(int(path.stat().st_mtime))
    except OSError:
        return QDateTime.currentDateTime()


def time_label(when: QDateTime, now: QDateTime | None = None) -> str:
    """"12:34" today, "Tue 12:34" within the week, the date beyond it. Fixed
    English names, so the label never depends on the system's language."""
    now = now or QDateTime.currentDateTime()
    hm = when.toString("HH:mm")
    days = when.date().daysTo(now.date())
    if days == 0:
        return hm
    if 0 < days < 7:
        return f"{DAYS[when.date().dayOfWeek() - 1]} {hm}"
    d = when.date()
    text = f"{d.day()} {MONTHS[d.month() - 1]}"
    return text if d.year() == now.date().year() else f"{text} {d.year()}"


def _version(info):
    return (_identity(info), info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _identity(info):
    return (info.st_dev, info.st_ino)


def _root_identity(folder, *, create=False):
    """Never follow a linked Recent root, including Windows reparse points."""
    if _HOST_WINDOWS:
        with _WindowsRoot(folder, create=create) as root:
            return root.identity
    try:
        info = folder.lstat()
    except FileNotFoundError:
        if not create:
            raise
        folder.mkdir(parents=True, exist_ok=True)
        info = folder.lstat()
    if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & 0x400):
        raise OSError("Recent must be an ordinary folder, not a link or junction")
    return _identity(info)


_DIR_FUNCTIONS = (os.open, os.stat, os.unlink, os.link, os.rename, os.mkdir, os.rmdir)
# The backend belongs to the real host, not sys.platform (also used for UI tests).
_HOST_WINDOWS = os.name == 'nt'


def _require_handles():
    # Check capabilities, not a platform guess. There is no pathname fallback
    # after admission: checks alone cannot close a root-exchange race.
    if _HOST_WINDOWS:
        _windows_native()           # missing APIs fail before any mutation
        return
    if (not all(fn in os.supports_dir_fd for fn in _DIR_FUNCTIONS)
            or not hasattr(os, 'O_NOFOLLOW') or not hasattr(os, 'O_DIRECTORY')
            or _native_rename is None):
        raise OSError('Safe Recent directory handles are unavailable; edits remain unsaved')


def _load_rename():
    if os.name != 'posix':
        return None
    library = ctypes.CDLL(None, use_errno=True)
    name = 'renameatx_np' if sys.platform == 'darwin' else 'renameat2'
    function = getattr(library, name, None)
    if function is not None:
        function.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                             ctypes.c_char_p, ctypes.c_uint)
        function.restype = ctypes.c_int
    return function


_native_rename = _load_rename()
_RENAME_EXCLUSIVE = 4 if sys.platform == 'darwin' else 1


def _rename_noreplace(source, src, destination, dst):
    """Move one entry, including a symlink itself, without replacing anything."""
    _require_handles()
    source._name(src)
    destination._name(dst)
    if isinstance(source, _WindowsRoot):
        source.rename(src, destination, dst)
        return
    # Native flags belong to the host selected at import, even in tests that
    # simulate another platform's UI by changing sys.platform.
    if _native_rename(source.fd, os.fsencode(src), destination.fd, os.fsencode(dst), _RENAME_EXCLUSIVE):
        number = ctypes.get_errno()
        error = OSError(number, os.strerror(number), str(destination.folder / dst))
        if number not in (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS):
            raise error
        identity = _identity(source.stat(src))
        try:
            os.link(src, dst, src_dir_fd=source.fd, dst_dir_fd=destination.fd,
                    follow_symlinks=False)
        except FileExistsError:
            raise
        except OSError:
            raise error from None
        try:
            if (_identity(source.stat(src)) != identity
                    or _identity(destination.stat(dst)) != identity):
                raise OSError('Recent entry changed during link move')
            source.unlink(src, identity)
        except OSError:
            try:
                destination.unlink(dst, identity)
            except OSError:
                pass
            raise


class _Root:
    """Pin a validated directory for metadata/publication/unlink operations.

    ASSUMES: a root may be exchanged after reservation. Identity checks
    refuse the exchange; POSIX dir_fd operations cannot follow its new link.
    A platform without these handles refuses before mutation.
    """
    def __new__(cls, *args, **kwargs):
        if cls is _Root and _HOST_WINDOWS:
            return object.__new__(_WindowsRoot)
        return object.__new__(cls)

    def __init__(self, folder, expected=None, *, create=False):
        self.folder, self.fd = Path(folder), None
        _require_handles()
        self.identity = _root_identity(self.folder, create=create)
        if expected is not None and self.identity != expected:
            raise OSError("Recent folder changed since reservation")
        self.fd = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if _identity(os.fstat(self.fd)) != self.identity:
                raise OSError("Recent folder changed while opening it")
            self.check()
        except BaseException:
            self.close()
            raise

    def check(self):
        if _root_identity(self.folder) != self.identity:
            raise OSError("Recent folder changed")

    @classmethod
    def held(cls, hold):
        """Duplicate the directory admitted by this editor, never its pathname."""
        if isinstance(hold.fd, _WindowsHandle):
            return _WindowsRoot.held(hold)
        _require_handles()
        root = cls.__new__(cls)
        root.folder = hold.folder
        root.fd = os.dup(hold.fd)
        root.identity = _identity(os.fstat(root.fd))
        if root.identity != hold.directory:
            root.close()
            raise OSError('Recent directory hold changed')
        return root

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def duplicate(self):
        root = object.__new__(_Root)
        root.folder, root.identity = self.folder, self.identity
        root.fd = os.dup(self.fd)
        return root

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @staticmethod
    def _name(name):
        if Path(name).name != str(name):
            raise OSError("Recent entry must be a single name")

    def _args(self, name):
        self._name(name)
        return name, {'dir_fd': self.fd}

    def names(self):
        return os.listdir(self.fd)

    def stat(self, name):
        path, kw = self._args(name)
        return os.stat(path, follow_symlinks=False, **kw)

    @contextmanager
    def pin(self, name):
        path, kw = self._args(name)
        before = self.stat(name)
        if not stat.S_ISREG(before.st_mode):
            raise OSError("Recent record is not a regular file")
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0), **kw)
        with os.fdopen(fd, 'rb') as source:
            info = os.fstat(source.fileno())
            if _version(info) != _version(before):
                raise OSError("Recent record changed while opening it")
            data = source.read()
            if _version(os.fstat(source.fileno())) != _version(info):
                raise OSError("Recent entry changed while reading")
            if _version(self.stat(name)) != _version(info):
                raise OSError("Recent entry changed while reading")
            yield data, info, source.fileno()

    def read(self, name):
        with self.pin(name) as (data, info, _):
            return data, info

    @contextmanager
    def stream(self, name):
        """Seek through one admitted regular file, without loading its pixels."""
        path, kw = self._args(name)
        before = self.stat(name)
        if not stat.S_ISREG(before.st_mode):
            raise OSError('Recent record is not a regular file')
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW, **kw)
        with os.fdopen(fd, 'rb') as source:
            info = os.fstat(source.fileno())
            if _version(info) != _version(before):
                raise OSError('Recent record changed while opening it')
            yield source
            if (_version(os.fstat(source.fileno())) != _version(info)
                    or _version(self.stat(name)) != _version(info)):
                raise OSError('Recent record changed while reading it')
            self.check()

    @contextmanager
    def temporary(self, name, data, mode=0o600):
        path, kw = self._args(name)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600, **kw)
        try:
            try:
                with os.fdopen(fd, 'wb', closefd=False) as output:
                    if output.write(data) != len(data):
                        raise OSError('Recent record write was incomplete')
                    output.flush()
                    os.fsync(fd)
                os.fchmod(fd, mode)
            except BaseException:
                # ASSUMES: a failed write has not yielded a revision to its
                # caller. Remove only our still-open inode, never a replacement.
                try:
                    self.unlink(name, _identity(os.fstat(fd)))
                except FileNotFoundError:
                    pass
                except OSError as error:
                    warnings.warn(f'Failed write retained in {self.folder}: {error}', RuntimeWarning)
                raise
            yield fd
        finally:
            os.close(fd)

    def create(self, name, data=b''):
        path, kw = self._args(name)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, **kw)
        with os.fdopen(fd, 'wb') as output:
            if output.write(data) != len(data):
                raise OSError("Recent record write was incomplete")
            output.flush()
            os.fsync(output.fileno())
            return _identity(os.fstat(output.fileno()))

    def unlink(self, name, identity=None):
        path, kw = self._args(name)
        if identity is not None and _identity(self.stat(name)) != identity:
            raise OSError("Recent entry changed before cleanup")
        os.unlink(path, **kw)

    def publish(self, temporary, name, source=None):
        source = source or self
        source._name(temporary)
        self._name(name)
        os.link(temporary, name, src_dir_fd=source.fd, dst_dir_fd=self.fd,
                follow_symlinks=False)

class _StageRecords:
    def close_owner(self, *, delete=False):
        if self.owner is not None:
            self.owner.close(delete=delete)

    def record(self, slot, name, fingerprint, kind='revision'):
        """Immutable intent, durable BEFORE the unique revision can move."""
        self._name(slot)
        self.parent._name(name)
        record = dict(version=1, root=list(self.parent.identity), stage=list(self.identity),
                      slot=slot, name=name, revision=fingerprint, kind=kind)
        self.create('record-' + uuid.uuid4().hex + '.json', json.dumps(record).encode())

    def forget_finished(self):
        for name in self.names():
            if name.startswith('record-') and name.endswith('.json'):
                data, info = self.read(name)
                try:
                    record = _stage_record(self, data)
                    self.stat(record['slot'])
                except FileNotFoundError:
                    self.unlink(name, _identity(info))
                except (ValueError, KeyError, TypeError):
                    pass           # torn intent never authorizes cleanup


class _PosixStage(_StageRecords, _Root):
    """Private operation directory; only explicitly owned work is cleaned.

    Unknown or recovered entries are never swept. A failed restoration stays
    here, with its path in the notice, rather than risking another file.
    """
    def __init__(self, root):
        # ASSUMES: a marker/reservation can outlive its creating root.
        # Keep the admitted directory pinned through final empty cleanup.
        self.parent = root.duplicate()
        root = self.parent
        self.name = '.annotshot-stage-' + uuid.uuid4().hex
        self.folder = root.folder / self.name
        self.fd = None
        try:
            os.mkdir(self.name, 0o700, dir_fd=root.fd)
            self.fd = os.open(self.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                              dir_fd=root.fd)
            self.identity = _identity(os.fstat(self.fd))
            self.owner = _StageOwner(root, self)
        except BaseException:
            self.close()
            self.parent.close()
            raise

    def __exit__(self, *_):
        try:
            self.forget_finished()
        except OSError:
            pass
        self.close()
        removed = False
        try:
            if _identity(self.parent.stat(self.name)) == self.identity:
                os.rmdir(self.name, dir_fd=self.parent.fd)  # empty only
                removed = True
        except OSError:
            pass
        self.close_owner(delete=removed)
        self.parent.close()


class _WindowsReadStream(io.RawIOBase):
    """Seekable ZIP reader over the Windows road's held, serialized handle."""
    def __init__(self, api, handle, size):
        super().__init__()
        self.api, self.handle, self.size, self.position = api, handle, size, 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        target = offset + (self.position if whence == 1 else self.size if whence == 2 else 0)
        if target < 0 or whence not in (0, 1, 2):
            raise OSError('Invalid archive seek')
        self.position = target
        return target

    def read(self, size=-1):
        size = max(0, min(self.size - self.position, size if size >= 0 else self.size))
        if size > MAX_FIND_META + 65536:
            raise OSError('Archive read is too large')
        data = self.api.read_at(self.handle, self.position, size) if size else b''
        self.position += len(data)
        return data


class _WindowsNative:
    """The native call boundary. Every child name is relative to an open folder.

    NtCreateFile's OPEN_REPARSE_POINT applies to the final entry, including
    junctions. NtSetInformationFile takes the verified *source handle* and a
    pinned destination directory, with ReplaceIfExists FALSE. No pathname
    delete/replace fallback is permitted. Unsupported filesystems refuse.
    """
    def __init__(self):
        from ctypes import wintypes as w
        self.w = w
        self.nt = ctypes.WinDLL('ntdll', use_last_error=True)
        self.k = ctypes.WinDLL('kernel32', use_last_error=True)

        class Unicode(ctypes.Structure):
            _fields_ = [('length', w.USHORT), ('maximum', w.USHORT), ('buffer', w.LPWSTR)]
        class Attributes(ctypes.Structure):
            _fields_ = [('length', w.ULONG), ('root', w.HANDLE),
                        ('name', ctypes.POINTER(Unicode)), ('attributes', w.ULONG),
                        ('security', w.LPVOID), ('quality', w.LPVOID)]
        class IO(ctypes.Structure):
            _fields_ = [('status', ctypes.c_void_p), ('information', ctypes.c_size_t)]
        class Info(ctypes.Structure):
            _fields_ = [('attributes', w.DWORD), ('created', w.FILETIME),
                        ('accessed', w.FILETIME), ('written', w.FILETIME),
                        ('volume', w.DWORD), ('size_high', w.DWORD), ('size_low', w.DWORD),
                        ('links', w.DWORD), ('index_high', w.DWORD), ('index_low', w.DWORD)]
        class Rename(ctypes.Structure):
            _fields_ = [('replace', w.ULONG), ('root', w.HANDLE),
                        ('length', w.ULONG), ('name', w.WCHAR * 1)]
        class FileID(ctypes.Structure):
            _fields_ = [('volume', ctypes.c_ulonglong), ('file', ctypes.c_ubyte * 16)]
        self.Unicode, self.Attributes, self.IO = Unicode, Attributes, IO
        self.Info, self.Rename, self.FileID = Info, Rename, FileID
        signatures = [
            (self.nt.NtCreateFile, [ctypes.POINTER(w.HANDLE), w.DWORD,
                ctypes.POINTER(Attributes), ctypes.POINTER(IO), w.LPVOID,
                w.ULONG, w.ULONG, w.ULONG, w.ULONG, w.LPVOID, w.ULONG], ctypes.c_long),
            (self.nt.NtSetInformationFile, [w.HANDLE, ctypes.POINTER(IO),
                w.LPVOID, w.ULONG, w.ULONG], ctypes.c_long),
            (self.nt.NtQueryInformationFile, [w.HANDLE, ctypes.POINTER(IO),
                w.LPVOID, w.ULONG, w.ULONG], ctypes.c_long),
            (self.nt.RtlNtStatusToDosError, [ctypes.c_long], w.ULONG),
            (self.k.GetFileInformationByHandle, [w.HANDLE, ctypes.POINTER(Info)], w.BOOL),
            (self.k.GetFileInformationByHandleEx, [w.HANDLE, ctypes.c_int,
                w.LPVOID, w.DWORD], w.BOOL),
            (self.k.ReadFile, [w.HANDLE, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD), w.LPVOID], w.BOOL),
            (self.k.WriteFile, [w.HANDLE, w.LPCVOID, w.DWORD, ctypes.POINTER(w.DWORD), w.LPVOID], w.BOOL),
            (self.k.SetFilePointerEx, [w.HANDLE, ctypes.c_longlong, w.LPVOID, w.DWORD], w.BOOL),
            (self.k.FlushFileBuffers, [w.HANDLE], w.BOOL),
            (self.k.SetFileTime, [w.HANDLE, ctypes.POINTER(w.FILETIME),
                ctypes.POINTER(w.FILETIME), ctypes.POINTER(w.FILETIME)], w.BOOL),
            (self.k.CloseHandle, [w.HANDLE], w.BOOL),
            (self.k.GetCurrentProcess, [], w.HANDLE),
            (self.k.DuplicateHandle, [w.HANDLE, w.HANDLE, w.HANDLE,
                ctypes.POINTER(w.HANDLE), w.DWORD, w.BOOL, w.DWORD], w.BOOL),
            (self.k.GetDriveTypeW, [w.LPCWSTR], w.UINT),
        ]
        for function, args, result in signatures:
            function.argtypes, function.restype = args, result

    def _ok(self, ok):
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    def _status(self, status):
        if status < 0:
            raise ctypes.WinError(self.nt.RtlNtStatusToDosError(status))

    def open(self, parent, name, *, directory=False, create=False,
             mutable=False, write=False, metadata=False, listing=False, hidden=False):
        if parent is None:
            # ASSUMES: Recent is on a local volume. Network/device paths do
            # not inherit this proof. Open only the volume root by full name.
            if self.k.GetDriveTypeW(str(name)) not in (2, 3, 6):
                raise OSError('Recent needs an ordinary local volume')
            name = '\\??\\' + str(name)
        buffer = ctypes.create_unicode_buffer(str(name))
        length = len(str(name).encode('utf-16-le'))
        unicode = self.Unicode(length, length + 2, ctypes.cast(buffer, self.w.LPWSTR))
        attributes = self.Attributes(ctypes.sizeof(self.Attributes), parent,
                                     ctypes.pointer(unicode), 0x40, None, None)
        handle, io = self.w.HANDLE(), self.IO()
        access = 0x100000 | 0x80  # SYNCHRONIZE | FILE_READ_ATTRIBUTES
        if directory:
            # IopOpenLinkOrRenameTarget opens the destination directory
            # internally. A persistent LIST_DIRECTORY/DELETE handle can
            # conflict with that open. Admission needs TRAVERSE/ATTRIBUTES;
            # enumeration gets its own short-lived LIST_DIRECTORY handle.
            access |= 0x20 | (1 if listing else 0)
        elif not metadata:
            access |= 0x80000000
        if mutable:
            access |= 0x10000   # DELETE, held before verification
        if write:
            access |= 0x40000000
        if create:
            access |= 0x100     # FILE_WRITE_ATTRIBUTES, on our new entry only
        # Inspection must classify a directory called e.g. photo.png before
        # discovery can skip it. FILE_NON_DIRECTORY_FILE rejects that open.
        # Keep reparse points unopened at their destination and require an
        # ordinary file for every content or mutation handle.
        options = 0x200000 | 0x20
        if directory:
            options |= 1
        elif not metadata:
            options |= 0x40
        # Directory handles disallow renaming/removal of the admitted path.
        # File handles deny competing writes AND deletes, not just root swaps.
        share = 3 if directory else (7 if metadata else 1)
        self._status(self.nt.NtCreateFile(ctypes.byref(handle), access,
            ctypes.byref(attributes), ctypes.byref(io), None, 2 if hidden else 0,
            share, 2 if create else 1, options, None, 0))
        if directory and create and hidden:
            try:
                # Directory creation may ignore FileAttributes. Set HIDDEN
                # immediately through the handle of the directory we created.
                self.set_hidden(handle.value, True)
            except BaseException:
                self.close(handle.value)
                raise
        return handle.value

    def info(self, handle):
        info = self.Info()
        self._ok(self.k.GetFileInformationByHandle(handle, ctypes.byref(info)))
        file_id = self.FileID()
        self._ok(self.k.GetFileInformationByHandleEx(handle, 18,
            ctypes.byref(file_id), ctypes.sizeof(file_id)))  # FileIdInfo
        inode = int.from_bytes(bytes(file_id.file), 'little')
        if not inode:
            raise OSError('Recent cannot prove a stable Windows file ID')
        def ns(value):
            return (((value.dwHighDateTime << 32) | value.dwLowDateTime)
                    - 116444736000000000) * 100
        mode = stat.S_IFDIR if info.attributes & 0x10 else stat.S_IFREG
        if info.attributes & 0x400:
            mode = stat.S_IFLNK
        mode |= 0o444 if info.attributes & 1 else 0o666
        return SimpleNamespace(st_dev=file_id.volume, st_ino=inode, st_mode=mode,
            st_size=(info.size_high << 32) | info.size_low,
            st_mtime_ns=ns(info.written), st_ctime_ns=ns(info.created),
            st_file_attributes=info.attributes)

    def close(self, handle):
        self._ok(self.k.CloseHandle(handle))

    def duplicate(self, handle):
        process, duplicate = self.k.GetCurrentProcess(), self.w.HANDLE()
        self._ok(self.k.DuplicateHandle(process, handle, process,
            ctypes.byref(duplicate), 0, False, 2))
        return duplicate.value

    def names(self, handle):
        # ASSUMES: an empty relative UNICODE_STRING reopens RootDirectory
        # itself. NT does not accept the Win32 path components '.' or '..'.
        listing = self.open(handle, '', directory=True, listing=True)
        try:
            return self._names(listing)
        finally:
            self.close(listing)

    def _names(self, handle):
        # FILE_ID_BOTH_DIR_INFO: the WCHAR name starts at byte 104.
        # Restart once per inventory; subsequent batches continue this handle.
        result, kind = [], 11  # FileIdBothDirectoryRestartInfo
        while True:
            buffer = ctypes.create_string_buffer(65536)
            if not self.k.GetFileInformationByHandleEx(handle, kind, buffer, len(buffer)):
                error = ctypes.get_last_error()
                if error == 18:  # ERROR_NO_MORE_FILES
                    return result
                raise ctypes.WinError(error)
            kind, offset = 10, 0
            while True:
                following = int.from_bytes(buffer[offset:offset + 4], 'little')
                length = int.from_bytes(buffer[offset + 60:offset + 64], 'little')
                if length % 2 or offset + 104 + length > len(buffer):
                    raise OSError('Incomplete Windows Recent inventory')
                name = buffer[offset + 104:offset + 104 + length].decode('utf-16-le')
                if name not in ('.', '..'):
                    result.append(name)
                if following == 0:
                    break
                if following < 104 or offset + following >= len(buffer):
                    raise OSError('Incomplete Windows Recent inventory')
                offset += following

    def case_sensitive(self, handle):
        flags, io = self.w.ULONG(), self.IO()
        status = self.nt.NtQueryInformationFile(handle, ctypes.byref(io),
            ctypes.byref(flags), ctypes.sizeof(flags), 71)  # FileCaseSensitiveInformation
        # Before Win10 1803 (or on a filesystem without this class), ordinary
        # Windows names are case-insensitive. Access/I/O failures prove nothing.
        if (status & 0xffffffff) in (0xc0000003, 0xc000000d, 0xc00000bb):
            return False  # INVALID_INFO_CLASS, INVALID_PARAMETER, NOT_SUPPORTED
        self._status(status)
        return bool(flags.value & 1)

    def set_hidden(self, handle, hidden):
        class Basic(ctypes.Structure):
            _fields_ = [('created', ctypes.c_longlong), ('accessed', ctypes.c_longlong),
                        ('written', ctypes.c_longlong), ('changed', ctypes.c_longlong),
                        ('attributes', self.w.ULONG)]
        # Zero timestamps preserve them. NORMAL must stand alone and zero
        # attributes would mean "do not change", rather than "clear HIDDEN".
        attributes = self.info(handle).st_file_attributes & ~0x80
        attributes = (attributes | 2) if hidden else (attributes & ~2)
        basic, io = Basic(), self.IO()
        basic.attributes = attributes or 0x80
        self._status(self.nt.NtSetInformationFile(handle, ctypes.byref(io),
            ctypes.byref(basic), ctypes.sizeof(basic), 4))  # FileBasicInformation

    def read(self, handle):
        self._ok(self.k.SetFilePointerEx(handle, 0, None, 0))
        chunks = []
        while True:
            data, read = ctypes.create_string_buffer(1024 * 1024), self.w.DWORD()
            self._ok(self.k.ReadFile(handle, data, len(data), ctypes.byref(read), None))
            if not read.value:
                return b''.join(chunks)
            chunks.append(data.raw[:read.value])

    def read_at(self, handle, offset, size):
        self._ok(self.k.SetFilePointerEx(handle, offset, None, 0))
        data, read = ctypes.create_string_buffer(size), self.w.DWORD()
        self._ok(self.k.ReadFile(handle, data, size, ctypes.byref(read), None))
        return data.raw[:read.value]

    def write(self, handle, data):
        for offset in range(0, len(data), 1024 * 1024):
            chunk, written = data[offset:offset + 1024 * 1024], self.w.DWORD()
            self._ok(self.k.WriteFile(handle, chunk, len(chunk), ctypes.byref(written), None))
            if written.value != len(chunk):
                raise OSError('Recent record write was incomplete')
        self._ok(self.k.FlushFileBuffers(handle))

    def seal(self, handle, mode):
        # Explicit last-write time, then suppress deferred close-time updates
        # on this writing handle. Receipts can be bound before it closes.
        ticks = time.time_ns() // 100 + 116444736000000000
        stamp = self.w.FILETIME(ticks & 0xffffffff, ticks >> 32)
        frozen = self.w.FILETIME(0xffffffff, 0xffffffff)
        self._ok(self.k.SetFileTime(handle, None, None, ctypes.byref(stamp)))
        self._ok(self.k.SetFileTime(handle, None, ctypes.byref(frozen), ctypes.byref(frozen)))

    def _move_info(self, handle, parent, name, kind):
        # Native FILE_RENAME_INFORMATION / FILE_LINK_INFORMATION share this
        # prefix. ReplaceIfExists stays FALSE, even on recovery collisions.
        encoded = name.encode('utf-16-le')
        size = ctypes.sizeof(self.Rename) + len(encoded)
        buffer = ctypes.create_string_buffer(size)
        info = self.Rename.from_buffer(buffer)
        info.replace, info.root, info.length = False, parent, len(encoded)
        ctypes.memmove(ctypes.addressof(buffer) + self.Rename.name.offset, encoded, len(encoded))
        io = self.IO()
        self._status(self.nt.NtSetInformationFile(handle, ctypes.byref(io), buffer, size, kind))

    def link(self, handle, parent, name):
        self._move_info(handle, parent, name, 11)  # FileLinkInformation

    def rename(self, handle, parent, name):
        self._move_info(handle, parent, name, 10)  # FileRenameInformation

    def delete(self, handle):
        if self.info(handle).st_file_attributes & 1:
            raise PermissionError('Recent file is read-only')
        io, delete = self.IO(), self.w.BOOLEAN(True)
        self._status(self.nt.NtSetInformationFile(handle, ctypes.byref(io),
            ctypes.byref(delete), ctypes.sizeof(delete), 13))  # FileDispositionInformation


_WINDOWS_NATIVE = None


def _windows_native():
    global _WINDOWS_NATIVE
    if _WINDOWS_NATIVE is None:
        try:
            _WINDOWS_NATIVE = _WindowsNative()
        except (AttributeError, OSError) as error:
            raise OSError('Safe Windows Recent primitives are unavailable; edits remain unsaved') from error
    return _WINDOWS_NATIVE


_WINDOWS_LEASES = {}
_WINDOWS_LEASE_LOCK = threading.RLock()
_WINDOWS_OPENING = set()
_LEASE_OPERATION = threading.local()


@contextmanager
def _lease_budget():
    """Nested store calls share one sharing-conflict retry allowance.

    Only the first busy acquisition may retry, for at most 250 ms total.
    Thread-local state keeps independent workers from spending each other's
    budget. Native open time itself is controlled by the filesystem.
    """
    outer = not hasattr(_LEASE_OPERATION, 'budget')
    if outer:
        _LEASE_OPERATION.budget = SimpleNamespace(used=False)
    try:
        yield _LEASE_OPERATION.budget
    finally:
        if outer:
            del _LEASE_OPERATION.budget


def _lease_operation(function):
    @wraps(function)
    def bounded(*args, **kwargs):
        with _lease_budget():
            return function(*args, **kwargs)
    return bounded


class _WindowsHandle:
    def __init__(self, api, raw):
        self.api, self.raw, self.closed = api, raw, False
        self.references = 1
        self.owner = threading.get_ident()
        self.io_lock = threading.RLock()
        self.after_close = []


def _fd_info(fd):
    return fd.api.info(fd.raw) if isinstance(fd, _WindowsHandle) else os.fstat(fd)


def _dup_handle(fd):
    return (_WindowsHandle(fd.api, fd.api.duplicate(fd.raw))
            if isinstance(fd, _WindowsHandle) else os.dup(fd))


def _close_handle(fd):
    if not isinstance(fd, _WindowsHandle):
        os.close(fd)
        return
    callbacks = []
    with _WINDOWS_LEASE_LOCK:
        if not fd.closed:
            fd.references -= 1
            if fd.references:
                return
            fd.api.close(fd.raw)
            fd.closed = True
            for key, value in list(_WINDOWS_LEASES.items()):
                if value is fd:
                    del _WINDOWS_LEASES[key]
            callbacks, fd.after_close = fd.after_close, []
    # Stage cleanup can reopen directories and records. Never carry the
    # shared bookkeeping lock into those native calls, even indirectly.
    for callback in callbacks:
        callback()


class _WindowsRoot(_Root):
    """Pin every component on admission; all later child use is handle-relative."""
    def __init__(self, folder, expected=None, *, create=False):
        self.folder, self.fd, self.chain = Path(folder), None, []
        self.api = _windows_native()
        absolute = Path(_without_extended_prefix(os.path.abspath(folder)))
        try:
            parent = None
            for index, name in enumerate(absolute.parts):
                if index:
                    self._name(name)
                try:
                    raw = self.api.open(parent, name, directory=True)
                except FileNotFoundError:
                    if not create or index == 0:
                        raise
                    try:
                        raw = self.api.open(parent, name, directory=True, create=True)
                    except FileExistsError:
                        raw = self.api.open(parent, name, directory=True)
                handle = _WindowsHandle(self.api, raw)
                self.chain.append(handle)
                self._directory(_fd_info(handle))
                parent = raw
            self.fd = self.chain[-1]
            self.identity = _identity(_fd_info(self.fd))
            if expected is not None and expected != self.identity:
                raise OSError('Recent folder changed since reservation')
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _directory(info):
        if not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & 0x400:
            raise OSError('Recent must be an ordinary folder, not a link or junction')

    @staticmethod
    def _name(name):
        name = str(name)
        if (not name or name in ('.', '..') or any(c in name for c in '/\\:')
                or name[-1] in '. ' or '\x00' in name):
            raise OSError('Recent entry must be a single ordinary name')

    def check(self):
        self._directory(_fd_info(self.fd))
        with _WindowsRoot(self.folder, self.identity):
            pass

    @classmethod
    def held(cls, hold):
        root = object.__new__(cls)
        root.folder, root.fd, root.chain = hold.folder, None, []
        root.api = hold.fd.api
        try:
            for handle in hold.fd.chain:
                root.chain.append(_dup_handle(handle))
            root.fd = root.chain[-1]
            root.identity = _identity(_fd_info(root.fd))
            if root.identity != hold.directory:
                raise OSError('Recent directory hold changed')
            return root
        except BaseException:
            root.close()
            raise

    def duplicate(self):
        handle = _dup_handle(self.fd)
        handle.chain = []
        try:
            for ancestor in self.chain[:-1]:
                handle.chain.append(_dup_handle(ancestor))
            handle.chain.append(handle)
            return handle
        except BaseException:
            for h in handle.chain:
                _close_handle(h)
            _close_handle(handle)
            raise

    def close(self):
        for handle in reversed(self.chain):
            _close_handle(handle)
        self.chain, self.fd = [], None

    def names(self):
        self._directory(_fd_info(self.fd))
        names = self.api.names(self.fd.raw)
        ordinary = []
        for name in names:
            try:
                self._name(name)
            except OSError:
                continue          # foreign spellings grant no access authority
            ordinary.append(name)
        return ordinary

    def _key(self, name):
        self._name(name)
        return id(self.api), self.identity, str(name).casefold()

    @contextmanager
    def _lease(self, name, *, metadata=False, create=False, write=False):
        with _lease_budget() as budget:
            with self._acquire_lease(name, budget, metadata=metadata,
                                     create=create, write=write) as handle:
                yield handle

    @contextmanager
    def _acquire_lease(self, name, budget, *, metadata, create, write):
        key = self._key(name)
        deadline = None
        while True:
            try:
                with _WINDOWS_LEASE_LOCK:
                    handle = _WINDOWS_LEASES.get(key)
                    if handle is not None:
                        if create:
                            raise FileExistsError(str(self.folder / name))
                        if not metadata and handle.owner != threading.get_ident():
                            # Never borrow a peer's DELETE-capable handle.
                            error = PermissionError('Recent capture is busy; work remains protected')
                            error.winerror = 32
                            raise error
                        handle.references += 1
                    elif not metadata and key in _WINDOWS_OPENING:
                        error = PermissionError('Recent capture is busy; work remains protected')
                        error.winerror = 32
                        raise error
                    elif not metadata:
                        # Reserve this key, not the global lock, across open.
                        _WINDOWS_OPENING.add(key)
                if handle is None:
                    try:
                        handle = _WindowsHandle(self.api, self.api.open(self.fd.raw, name,
                            metadata=metadata, mutable=not metadata, create=create,
                            write=write, hidden=create))
                        if not metadata:
                            with _WINDOWS_LEASE_LOCK:
                                _WINDOWS_LEASES[key] = handle
                    finally:
                        if not metadata:
                            with _WINDOWS_LEASE_LOCK:
                                _WINDOWS_OPENING.discard(key)
                break
            except OSError as error:
                if (metadata or create or write or getattr(error, 'winerror', None) != 32
                        or (deadline is None and budget.used)):
                    raise
                if deadline is None:
                    budget.used = True
                    deadline = time.monotonic() + 0.25
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                # ASSUMES: thumbnail/AV read handles can briefly deny DELETE
                # sharing. Retry only that refusal, outside the lease lock.
                time.sleep(min(0.025, remaining))
        try:
            yield handle
        finally:
            _close_handle(handle)

    def stat(self, name):
        with self._lease(name, metadata=True) as handle:
            return _fd_info(handle)

    @contextmanager
    def pin(self, name):
        with self._lease(name) as handle:
            # A borrowed native handle has one file pointer. Retain the
            # handle and serialize that pointer through the entire pin.
            with handle.io_lock:
                info = _fd_info(handle)
                if not stat.S_ISREG(info.st_mode) or info.st_file_attributes & 0x400:
                    raise OSError('Recent record is not a regular file')
                data = self.api.read(handle.raw)
                if _version(_fd_info(handle)) != _version(info):
                    raise OSError('Recent entry changed while reading')
                yield data, info, handle

    @contextmanager
    def stream(self, name):
        with self._lease(name) as handle, handle.io_lock:
            info = _fd_info(handle)
            if not stat.S_ISREG(info.st_mode) or info.st_file_attributes & 0x400:
                raise OSError('Recent record is not a regular file')
            with _WindowsReadStream(self.api, handle.raw, info.st_size) as source:
                yield source
            if _version(_fd_info(handle)) != _version(info):
                raise OSError('Recent record changed while reading it')
            self.check()

    @contextmanager
    def temporary(self, name, data, mode=0o600):
        with self._lease(name, create=True, write=True) as handle:
            with handle.io_lock:
                try:
                    self.api.write(handle.raw, data)
                    self.api.seal(handle.raw, mode)
                except BaseException:
                    try:
                        self.api.delete(handle.raw)
                    except OSError as error:
                        warnings.warn(f'Failed write retained in {self.folder}: {error}', RuntimeWarning)
                    raise
                yield handle

    def create(self, name, data=b''):
        with self.temporary(name, data) as handle:
            return _identity(_fd_info(handle))

    def expiry_entries(self, entries, *, claimed=False):
        """An idle empty companion cannot be an archive or prove a filing.

        Only expiry uses this view. Keep the actual entry on disk, including
        when its PNG expires; ambiguity, links, busy handles and claims keep
        their usual protection. The candidate check owns its stem claim.
        """
        pngs = [p for p in entries if p.suffix.lower() == '.png']
        edits = [p for p in entries if p.suffix.lower() == EDITABLE]
        if len(pngs) != 1 or len(edits) != 1:
            return entries
        if not claimed and _claim_name(pngs[0]) in self.names():
            return entries
        info = self.stat(edits[0].name)
        if (info.st_size or not stat.S_ISREG(info.st_mode)
                or info.st_file_attributes & 0x400):
            return entries
        with self.pin(edits[0].name) as (data, _, _):
            return entries if data else [p for p in entries if p != edits[0]]

    @contextmanager
    def expiry_companion(self, name):
        """Pin an empty companion; delete only the one this attempt creates."""
        with ExitStack() as stack:
            try:
                handle = stack.enter_context(self._lease(name, create=True, write=True))
                created = True
            except FileExistsError:
                data, _, handle = stack.enter_context(self.pin(name))
                if data:
                    raise FileExistsError(str(self.folder / name))
                created = False
            identity, marked = None, False
            try:
                identity = _identity(_fd_info(handle))
                if created:
                    self.api.seal(handle.raw, 0o600)
                    info = _fd_info(handle)
                    if (_identity(info) != identity or info.st_size
                            or not stat.S_ISREG(info.st_mode)
                            or info.st_file_attributes & 0x400):
                        raise OSError('Recent expiry placeholder changed')
                    # Mark while exclusive, so even process death retires our
                    # placeholder. The creating handle is the deletion target.
                    self.api.delete(handle.raw)
                    marked = True
                yield
            finally:
                if created and not marked:
                    # Setup/marking may have raised before the usual mark.
                    # Never reopen by path or remove an entry with any bytes.
                    info = _fd_info(handle)
                    if identity is None:
                        # The first metadata query failed. FILE_CREATE's still
                        # exclusive handle remains our ownership proof; obtain
                        # its ID here, without opening the pathname again.
                        identity = _identity(info)
                    if (_identity(info) == identity and info.st_size == 0
                            and stat.S_ISREG(info.st_mode)
                            and not info.st_file_attributes & 0x400):
                        self.api.delete(handle.raw)

    def unlink(self, name, identity=None):
        with self._lease(name) as handle:
            info = _fd_info(handle)
            if identity is not None and _identity(info) != identity:
                raise OSError('Recent entry changed before cleanup')
            self.api.delete(handle.raw)
            if isinstance(self, _WindowsStage):
                self.pending.append(handle)
            with _WINDOWS_LEASE_LOCK:
                _WINDOWS_LEASES.pop(self._key(name), None)

    def publish(self, temporary, name, source=None):
        source = source or self
        with source._lease(temporary) as handle:
            self._name(name)
            # HIDDEN belongs to the inode, including every hard link. Clear
            # it on our temp before publication so the person's PNG/editable
            # is visible from its first instant. Failed temps stay in a hidden
            # operation directory; no existing picture's attributes are set.
            public = (isinstance(source, _WindowsStage)
                      and Path(name).suffix.lower() in ('.png', EDITABLE))
            if public:
                self.api.set_hidden(handle.raw, False)
            try:
                self.api.link(handle.raw, self.fd.raw, name)
            except OSError:
                if public:
                    self.api.set_hidden(handle.raw, True)
                raise
            with _WINDOWS_LEASE_LOCK:
                _WINDOWS_LEASES[self._key(name)] = handle

    def rename(self, name, destination, target):
        with self._lease(name) as handle:
            info = _fd_info(handle)
            if info.st_file_attributes & 1 or not info.st_mode & 0o222:
                raise PermissionError('Recent file is read-only')
            destination._name(target)
            self.api.rename(handle.raw, destination.fd.raw, target)
            with _WINDOWS_LEASE_LOCK:
                _WINDOWS_LEASES.pop(self._key(name), None)
                _WINDOWS_LEASES[destination._key(target)] = handle


class _WindowsStage(_StageRecords, _WindowsRoot):
    def names(self):
        # Discovery may ignore foreign public names. Recovery must account
        # for every private-stage byte before it grants cleanup authority.
        self._directory(_fd_info(self.fd))
        names = self.api.names(self.fd.raw)
        for name in names:
            self._name(name)
        return names

    def __init__(self, root):
        self.parent, self.api = root, root.api
        self.name = '.annotshot-stage-' + uuid.uuid4().hex
        self.folder, self.chain, self.pending = root.folder / self.name, [], []
        self.parent_handle = None
        self.fd = _WindowsHandle(self.api, self.api.open(root.fd.raw, self.name,
            directory=True, create=True, hidden=True))
        self.chain = [self.fd]
        try:
            self._directory(_fd_info(self.fd))
            self.identity = _identity(_fd_info(self.fd))
            self.parent_handle = _dup_handle(root.fd)
            self.owner = _StageOwner(root, self)
        except BaseException:
            self.close()
            if self.parent_handle is not None:
                _close_handle(self.parent_handle)
                self.parent_handle = None
            raise

    def __exit__(self, *_):
        # Windows removes a marked link at last handle close. A proven inode
        # may still be pinned by the caller. Keep this directory handle until
        # those closes; remove only the same, now-empty directory, by handle.
        def finish():
            if self.fd is not None and all(h.closed for h in self.pending):
                try:
                    self.forget_finished()
                except OSError:
                    pass
                try:
                    empty = not self.api.names(self.fd.raw)
                except OSError:
                    empty = False
                if not empty:
                    # A retained file is already at the reported location.
                    # Do not drop its directory pin to attempt any cleanup.
                    self.close()
                    _close_handle(self.parent_handle)
                    self.parent_handle = None
                    self.close_owner()
                    return
                # Drop the non-delete admission handle before opening our
                # empty directory for deletion. Reopen relative to the held
                # parent and verify its ID; an exchanged entry stays intact.
                # Deletion itself still uses that verified exclusive handle.
                self.close()
                cleanup = None
                removed = False
                try:
                    cleanup = _WindowsHandle(self.api, self.api.open(
                        self.parent_handle.raw, self.name, directory=True, mutable=True))
                    info = _fd_info(cleanup)
                    self._directory(info)
                    if _identity(info) == self.identity:
                        self.api.delete(cleanup.raw)
                        removed = True
                except OSError:
                    pass           # retained recovery work is never swept
                finally:
                    if cleanup is not None:
                        _close_handle(cleanup)
                    _close_handle(self.parent_handle)
                    self.parent_handle = None
                    self.close_owner(delete=removed)
        for handle in self.pending:
            if not handle.closed:
                handle.after_close.append(finish)
        finish()


class _StageOwner:
    """A kernel lease, never a PID/age test. Held from creation to cleanup.

    ASSUMES: local disks implement flock (POSIX) or NT sharing (Windows).
    An unsupported/denied lease grants no recovery authority. The external
    header survives a busy empty-directory cleanup so it can be retried.
    """
    def __init__(self, root, stage=None, *, name=None):
        self.root, self.fd, self.parent_fd = root, None, None
        self.name = name or '.annotshot-owner-' + stage.name.removeprefix('.annotshot-stage-')
        root._name(self.name)
        self.windows = isinstance(root, _WindowsRoot)
        published_name = self.name
        if stage is not None and not self.windows:
            # ASSUMES: recovery can list this directory concurrently. Its
            # owner namespace contains only fully written, already locked leases.
            self.name = '.annotshot-preparing-' + uuid.uuid4().hex
        try:
            if self.windows:
                self.fd = _WindowsHandle(root.api, root.api.open(root.fd.raw, self.name,
                    create=stage is not None, mutable=True, write=True, hidden=stage is not None))
                info = _fd_info(self.fd)
                if not stat.S_ISREG(info.st_mode) or info.st_file_attributes & 0x400:
                    raise OSError('Recovery owner is not an ordinary file')
            else:
                import fcntl
                self.parent_fd = os.dup(root.fd)
                self.fd = os.open(self.name, os.O_RDWR | os.O_NOFOLLOW |
                    (os.O_CREAT | os.O_EXCL if stage is not None else 0), 0o600, dir_fd=root.fd)
                info = os.fstat(self.fd)
                self.identity = _identity(info)
                if not stat.S_ISREG(info.st_mode):
                    raise OSError('Recovery owner is not an ordinary file')
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.identity = _identity(info)
            if stage is not None:
                self.header = dict(version=1, root=list(root.identity),
                                   stage=list(stage.identity), name=stage.name)
                data = json.dumps(self.header).encode()
                if self.windows:
                    root.api.write(self.fd.raw, data)
                else:
                    with os.fdopen(os.dup(self.fd), 'wb') as out:
                        out.write(data)
                        out.flush()
                        os.fsync(out.fileno())
                    _rename_noreplace(root, self.name, root, published_name)
                    self.name = published_name
            else:
                if self.windows:
                    data = root.api.read(self.fd.raw)
                else:
                    with os.fdopen(os.dup(self.fd), 'rb') as src:
                        data = src.read(4097)
                self.header = json.loads(data)
                if (set(self.header) != {'version', 'root', 'stage', 'name'}
                        or self.header['version'] != 1 or self.header['root'] != list(root.identity)
                        or self.header['name'] != '.annotshot-stage-' + self.name.removeprefix('.annotshot-owner-')
                        or not _valid_identity(self.header['stage'])):
                    raise ValueError('Invalid recovery owner')
                if _identity(root.stat(self.name)) != self.identity:
                    raise OSError('Recovery owner changed')
        except BaseException:
            self.close(delete=stage is not None and not self.windows)
            raise

    def close(self, *, delete=False):
        if self.fd is not None:
            try:
                if delete:
                    if self.windows:
                        self.root.api.delete(self.fd.raw)
                    elif _identity(os.stat(self.name, dir_fd=self.parent_fd, follow_symlinks=False)) == self.identity:
                        os.unlink(self.name, dir_fd=self.parent_fd)
            except OSError:
                pass
            finally:
                _close_handle(self.fd)
                self.fd = None
        if self.parent_fd is not None:
            os.close(self.parent_fd)
            self.parent_fd = None


def _valid_identity(value):
    return isinstance(value, list) and len(value) == 2 and all(type(n) is int for n in value)


def _Stage(root):
    return _WindowsStage(root) if isinstance(root, _WindowsRoot) else _PosixStage(root)


@contextmanager
def _expiry_guard(root, path):
    """Hold companion absence through Windows expiry, not just its scan.

    ASSUMES: a peer can create an editable after the inventory. FILE_CREATE
    either observes it (pin only if empty) or owns an empty, delete-pending
    entry that denies competing writes/deletes until expiry finishes. The
    handle removes only its own placeholder on close, including process death.
    A pre-existing empty companion is pinned but never removed here.
    Case-sensitive directories cannot exclude every companion spelling this
    way, so they keep the original. Only explicitly unsupported case queries
    imply ordinary Windows names; other query failures keep the original.
    """
    if not isinstance(root, _WindowsRoot):
        yield
        return
    if root.api.case_sensitive(root.fd.raw):
        raise OSError(f'Recent cannot prove companion absence in this case-sensitive folder; file kept at {path}')
    name = editable_for(path).name
    try:
        with root.expiry_companion(name):
            names = root.names()
            companions = [n for n in names if Path(n).stem.casefold() == path.stem.casefold()
                          and Path(n).suffix.lower() in ('.png', EDITABLE)
                          and n.casefold() != name.casefold()]
            if (companions != [path.name]
                    or any(n.split('.pending-', 1)[0].casefold() == path.stem.casefold()
                           for n in names if '.pending-' in n)):
                raise OSError(f'Recent companions changed; file kept at {path}')
            yield
    except FileExistsError as error:
        raise OSError(f'Recent companion appeared; file kept at {path}') from error


def _moved_matches(name, data, info, expected):
    actual = _fingerprint(name, data, info)
    return (stat.S_ISREG(info.st_mode) and
            all(actual[key] == value for key, value in expected.items() if key != 'ctime_ns'))


def _restore(stage, staged, root, name):
    """No check-then-replace: a competing occupant always keeps its entry."""
    try:
        _rename_noreplace(stage, staged, root, name)
        return name
    except FileExistsError:
        for _ in range(8):
            recovery = Path(name).stem + '-recovered-' + uuid.uuid4().hex + Path(name).suffix
            try:
                _rename_noreplace(stage, staged, root, recovery)
                return recovery
            except FileExistsError:
                continue
            except OSError as error:
                raise OSError(f'{error}; retained file: {stage.folder / staged}') from error
    except OSError as error:
        raise OSError(f'{error}; retained file: {stage.folder / staged}') from error
    raise OSError(f'Could not restore; retained file: {stage.folder / staged}')


def _receipt_name(path):
    return '.' + Path(path).name + '.filed-v1'


def _fingerprint(name, data, info):
    return {'name': name, 'device': info.st_dev, 'inode': info.st_ino,
            'size': info.st_size, 'mtime_ns': info.st_mtime_ns, 'ctime_ns': info.st_ctime_ns,
            'sha256': hashlib.sha256(data).hexdigest()}


def _claim_name(path):
    # All spellings of a stem use the same bounded portable filename.
    key = hashlib.sha256(Path(path).stem.casefold().encode('utf-8')).hexdigest()
    return '.' + key + '.claim-v1'


@dataclass
class _Claim:
    name: str
    identity: tuple
    stage: object = None

    def release(self, root):
        try:
            root.unlink(self.name, self.identity)
            if self.stage is not None:
                self.stage.unlink(self.name, self.identity)
        finally:
            self.close()

    def close(self):
        if self.stage is not None:
            self.stage.__exit__(None, None, None)
            self.stage = None

    def __del__(self):
        self.close()


def _owned_marker(root, name):
    stage = _Stage(root)
    try:
        identity = stage.create(name)
        data, info = stage.read(name)
        stage.record(name, name, _fingerprint(name, data, info), 'marker')
        root.publish(name, name, stage)
        return _Claim(name, identity, stage)
    except BaseException:
        # Unpublished empty markers are disposable, not user revisions.
        try:
            stage.unlink(name, identity)
        except (OSError, UnboundLocalError):
            pass
        stage.__exit__(None, None, None)
        raise


def _claim(root, path):
    name = _claim_name(path)
    return _owned_marker(root, name)


def _stage_record(stage, data):
    record = json.loads(data)
    if (not isinstance(record, dict) or set(record) != {
            'version', 'root', 'stage', 'slot', 'name', 'revision', 'kind'}
            or record['version'] != 1 or record['root'] != list(stage.parent.identity)
            or record['stage'] != list(stage.identity)
            or record['kind'] not in ('revision', 'capture', 'disposable', 'marker')):
        raise ValueError('Invalid recovery record')
    stage._name(record['slot'])
    stage.parent._name(record['name'])
    rev = record['revision']
    if (not isinstance(rev, dict) or set(rev) != {
            'name', 'device', 'inode', 'size', 'mtime_ns', 'ctime_ns', 'sha256'}
            or rev['name'] != record['name']
            or any(type(rev[k]) is not int for k in ('device', 'inode', 'size', 'mtime_ns', 'ctime_ns'))
            or not isinstance(rev['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', rev['sha256'])):
        raise ValueError('Invalid recovery revision')
    return record


def _reopen_stage(root, owner):
    """Reopen exactly the directory named by the locked ownership header."""
    cls = _WindowsStage if isinstance(root, _WindowsRoot) else _PosixStage
    stage = object.__new__(cls)
    stage.parent, stage.owner = root, owner
    stage.name = owner.header['name']
    stage.folder = root.folder / stage.name
    stage.fd = None
    if isinstance(root, _WindowsRoot):
        stage.api, stage.chain, stage.pending, stage.parent_handle = root.api, [], [], None
        try:
            stage.fd = _WindowsHandle(root.api, root.api.open(root.fd.raw, stage.name, directory=True))
            stage.chain = [stage.fd]
            info = _fd_info(stage.fd)
            stage._directory(info)
            stage.identity = _identity(info)
            stage.parent_handle = _dup_handle(root.fd)
        except BaseException:
            stage.close()
            raise
    else:
        stage.parent = root.duplicate()
        try:
            stage.fd = os.open(stage.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=stage.parent.fd)
            stage.identity = _identity(os.fstat(stage.fd))
        except BaseException:
            stage.parent.close()
            raise
    if (list(stage.identity) != owner.header['stage']
            or _identity(root.stat(stage.name)) != stage.identity):
        stage.close()
        if not isinstance(root, _WindowsRoot):
            stage.parent.close()
        if isinstance(root, _WindowsRoot) and stage.parent_handle is not None:
            _close_handle(stage.parent_handle)
        raise OSError('Recovery stage was exchanged; retained it')
    return stage


def _recovery_name(name):
    return Path(name).stem + '-recovered-' + uuid.uuid4().hex + Path(name).suffix


def _recover_record(stage, record):
    root, slot, name = stage.parent, record['slot'], record['name']
    try:
        data, info = stage.read(slot)
    except FileNotFoundError:
        return                     # move/cleanup already finished, even after another crash
    if not _moved_matches(name, data, info, record['revision']):
        raise OSError(f'Recovery revision changed; retained file: {stage.folder / slot}')
    identity = _identity(info)
    if record['kind'] == 'marker':
        # Reclaim only the exact empty marker published by this dead owner.
        try:
            current, current_info = root.read(name)
            if (_identity(current_info) == identity and not current
                    and _moved_matches(name, current, current_info, record['revision'])):
                root.unlink(name, identity)
        except FileNotFoundError:
            pass
        stage.unlink(slot, identity)
        return
    if record['kind'] == 'disposable':
        stage.unlink(slot, identity)
        return
    names = root.names()
    # A completed fallback can leave both hard links. Bytes alone, a symlink,
    # or a stale receipt never proves that the root owns this exact revision.
    same = []
    for entry in names:
        if Path(entry).suffix.lower() not in ('.png', EDITABLE):
            continue
        try:
            other = root.stat(entry)
            if stat.S_ISREG(other.st_mode) and _identity(other) == identity:
                pixels, other = root.read(entry)
                if _moved_matches(name, pixels, other, record['revision']):
                    same.append(entry)
        except FileNotFoundError:
            continue
    ambiguous = any(n.casefold() == name.casefold() and n != name for n in names)
    if name in same or (name in names or ambiguous) and same:
        stage.unlink(slot, identity)
        return
    target = _recovery_name(name) if ambiguous else name
    _restore(stage, slot, root, target)


def _recover(root, *, strict=False, names=None):
    """Recover dead operations before discovery/expiry, also in running peers.

    ASSUMES: a complete record plus an acquired kernel lease is authority.
    Torn records, unowned legacy bytes and inaccessible directories are kept;
    they withhold expiry authority, rather than guessing a capture name.
    """
    notices, owned = [], set()
    names = root.names() if names is None else names
    for name in names:
        if not re.fullmatch(r'\.annotshot-owner-[0-9a-f]{32}', name):
            continue
        owner = None
        try:
            owner = _StageOwner(root, name=name)
        except OSError as error:
            if isinstance(error, BlockingIOError) or getattr(error, 'winerror', None) in (32, 33):
                owned.add('.annotshot-stage-' + name.removeprefix('.annotshot-owner-'))
                continue           # active peer, never borrow its lease
            notices.append(str(root.folder / ('.annotshot-stage-' + name.removeprefix('.annotshot-owner-'))))
            continue
        except (ValueError, TypeError, KeyError) as error:
            notices.append(str(root.folder / ('.annotshot-stage-' + name.removeprefix('.annotshot-owner-'))))
            continue
        stage = None
        try:
            owned.add(owner.header['name'])
            try:
                stage = _reopen_stage(root, owner)
            except FileNotFoundError:
                owner.close(delete=True)
                continue
            records = []
            for entry in stage.names():
                if entry.startswith('record-') and entry.endswith('.json'):
                    data, info = stage.read(entry)
                    records.append((entry, _identity(info), _stage_record(stage, data)))
            # Validate the WHOLE journal before its first mutation. A torn
            # record grants no partial deletion/restore authority.
            slots = [r['slot'] for _, _, r in records]
            if len(slots) != len(set(slots)):
                raise ValueError('Ambiguous recovery slots')
            unknown = set(stage.names()) - set(slots) - {n for n, _, _ in records}
            if unknown:
                raise ValueError('Unmapped retained work: ' + ', '.join(sorted(unknown)))
            for entry, identity, record in records:
                _recover_record(stage, record)
                stage.unlink(entry, identity)
        except (OSError, ValueError, KeyError, TypeError) as error:
            notices.append(str(root.folder / owner.header['name']))
        finally:
            if stage is not None:
                stage.__exit__(None, None, None)
            if owner is not None:
                owner.close()
    # Legacy stages have no lease/mapping. Never treat their name as proof.
    for name in names:
        if name.startswith('.annotshot-stage-') and name not in owned:
            child = None
            try:
                if isinstance(root, _WindowsRoot):
                    child = _WindowsHandle(root.api, root.api.open(root.fd.raw, name, directory=True))
                    root._directory(_fd_info(child))
                    contents = root.api.names(child.raw)
                else:
                    child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root.fd)
                    contents = os.listdir(child)
                if contents:
                    notices.append(str(root.folder / name))
            except OSError as error:
                notices.append(str(root.folder / name))
            finally:
                if child is not None:
                    _close_handle(child)
    if notices:
        message = ('Automatic removal paused. Recent may keep more pictures than your limit. '
                   'Annotshot retained recovery work in ' + ', '.join(sorted(set(notices))))
        if strict:
            raise OSError(message)
        warnings.warn(message, RuntimeWarning)
        return message


@dataclass(frozen=True)
class _CaptureFiles:
    path: Path
    entries: tuple                 # actual names and their admitted versions
    receipts: tuple = ()


@dataclass(frozen=True)
class _LibrarySnapshot:
    folder: Path
    directory: tuple | None
    captures: tuple[_CaptureFiles, ...]


@dataclass(frozen=True)
class _PreviewRevision:
    key: tuple | None


class _RemovalResult(list):
    """Absent stems for scene release, with separate user-facing counts."""

    def __init__(self):
        super().__init__()
        self.removed_count = 0
        self.absent_count = 0
        self.unconfirmed_absent_count = 0
        self.remaining_count = None
        self.retained_notice = None

    def message(self):
        text = f'Removed {_captures(self.removed_count)} from Recent captures.'
        if self.absent_count:
            text += f' {_captures(self.absent_count)} ' + (
                'was' if self.absent_count == 1 else 'were') + ' already gone.'
        if self.unconfirmed_absent_count:
            text += f' {_captures(self.unconfirmed_absent_count)} ' + (
                'is' if self.unconfirmed_absent_count == 1 else 'are') + ' no longer present.'
        if self.remaining_count is None:
            text += ' Remaining captures could not be counted.'
        elif self.remaining_count:
            text += f' {_captures(self.remaining_count)} ' + (
                'remains.' if self.remaining_count == 1 else 'remain.')
        if self.retained_notice:
            text += ' ' + self.retained_notice
        return text


def _find_text(text):
    return unicodedata.normalize('NFC', unicodedata.normalize('NFC', text).casefold())


def _annotation_metadata(source):
    # ASSUMES: an archive can be malformed or enormous. Bound the ZIP central
    # directory BEFORE ZipFile allocates it, then bound decoded metadata too.
    # _EndRecData reads only the bounded EOCD/ZIP64 tail from a seekable file.
    end = zipfile._EndRecData(source)
    if end is None or end[5] > MAX_FIND_DIRECTORY or end[4] > 4096:
        raise ValueError('Unsearchable archive directory')
    with zipfile.ZipFile(source) as archive:
        member = archive.getinfo('project.json')
        if member.file_size > MAX_FIND_META:
            raise ValueError('Annotation metadata is too large')
        with archive.open(member) as data:
            raw = data.read(MAX_FIND_META + 1)
        if len(raw) > MAX_FIND_META:
            raise ValueError('Annotation metadata is too large')
    from .scene import FORMAT, FORMAT_VERSION, LEGACY_FORMATS
    meta = json.loads(raw.decode('utf-8'))
    if not isinstance(meta, dict) or meta.get('format') not in (FORMAT, *LEGACY_FORMATS):
        raise ValueError('Unsupported annotation format')
    version = meta.get('version', 1)
    if type(version) is not int or not 1 <= version <= FORMAT_VERSION:
        raise ValueError('Unsupported annotation version')
    items = meta.get('items')
    if not isinstance(items, list):
        raise ValueError('Invalid annotation items')
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('Invalid annotation item')
        if item.get('type') in ('text', 'callout') and not isinstance(item.get('text'), str):
            raise ValueError('Invalid typed annotation')
    return items


class RecentStore:
    """The Recent folder on disk. `folder` is read at every call, so a test
    (or a changed setting) can point it elsewhere."""

    def __init__(self, folder: Callable[[], Path], keep: int = KEEP):
        self._folder = folder
        self.keep = keep

    @property
    def folder(self) -> Path:
        return Path(self._folder())

    @_lease_operation
    def files(self) -> list[Path]:
        """The kept captures, newest first, one path each: the PNG, or the
        `.annotshot` alone when its PNG is gone (the editable carries the
        base). None when the folder is not there."""
        try:
            groups = self._inventory()
            found = [next((p for p in entries if p.suffix.lower() == '.png'
                           and p.is_file()),
                          next((p for p in entries if p.is_file()), None))
                     for entries in groups.values()]
        except OSError:
            return []
        return sorted((p for p in found if p is not None),
                      key=lambda p: (taken_at(p).toMSecsSinceEpoch(), p.stem),
                      reverse=True)

    @_lease_operation
    def _inventory(self) -> dict[str, list[Path]]:
        """Actual names, including links: errors propagate to expiry."""
        groups: dict[str, list[Path]] = {}
        with ExitStack() as stack:
            if _HOST_WINDOWS:
                with _IO_LOCK:
                    try:
                        root = stack.enter_context(_Root(self.folder))
                        names = root.names()
                        before = _version(_fd_info(root.fd))
                        _recover(root, names=names)
                        # Recovery can place work or remove finished stages.
                        # Read the held directory's revision, not its path;
                        # an unchanged root can reuse the discovery listing.
                        if _version(_fd_info(root.fd)) != before:
                            names = root.names()
                    except FileNotFoundError:
                        if os.path.lexists(self.folder):
                            raise
                        return groups
                entries = [root.folder / name for name in names
                           if Path(name).suffix.lower() in ('.png', EDITABLE)]
            else:
                root = None
                self.recover()
                entries = self.source_entries()
            for path in sorted(entries):
                info = root.stat(path.name) if root else path.lstat()
                mode = info.st_mode
                if stat.S_ISDIR(mode) and not getattr(info, 'st_file_attributes', 0) & 0x400:
                    continue       # a stray folder is not a capture
                if not (stat.S_ISREG(mode) or stat.S_ISLNK(mode)):
                    raise OSError(f"uncertain Recent entry: {path.name}")
                if root and self._orphan_placeholder(root, path, info, names):
                    continue
                groups.setdefault(path.stem.casefold(), []).append(path)
        return groups

    @staticmethod
    def _orphan_placeholder(root, path, info, names):
        """Ignore only an idle, pinned empty Windows editable, never erase it.

        A live claim/reservation/pending edit or another companion makes the
        stem uncertain. Reparse points and unreadable/busy entries retain
        their normal safeguards and stay in the inventory.
        """
        if (not isinstance(root, _WindowsRoot) or path.suffix.lower() != EDITABLE
                or info.st_size or not stat.S_ISREG(info.st_mode)
                or info.st_file_attributes & 0x400):
            return False
        stem = path.stem.casefold()
        if any((Path(n).stem.casefold() == stem and n != path.name
                and Path(n).suffix.lower() in ('.png', EDITABLE))
               or n.casefold() in (_claim_name(path).casefold(),
                                   ('.' + png_for(path).name + '.reserve').casefold())
               or ('.pending-' in n and n.split('.pending-', 1)[0].casefold() == stem)
               for n in names):
            return False
        try:
            with root._lease(path.name) as handle:
                pinned = _fd_info(handle)
                # The exclusive sharing pin proves emptiness without reading
                # a file that might have grown since the metadata scan.
                return (_version(pinned) == _version(info) and pinned.st_size == 0
                        and stat.S_ISREG(pinned.st_mode)
                        and not pinned.st_file_attributes & 0x400)
        except OSError:
            return False

    @staticmethod
    def _occupied_stem(root, path):
        # Even ignored folders/placeholders reserve their spelling. Discovery
        # is not permission to publish over a companion or foreign entry.
        return any(Path(n).stem.casefold() == path.stem.casefold()
                   and Path(n).suffix.lower() in ('.png', EDITABLE) for n in root.names())

    def companions(self, path) -> tuple[Path, Path]:
        """Use actual names on case-sensitive volumes too."""
        entries = self._inventory().get(Path(path).stem.casefold(), [])
        return _companions(path, entries)

    def source_entries(self) -> list[Path]:
        """Actual source names for the Save guard; listing errors propagate.

        Do not use the thumbnail inventory: it merges companions and treats
        an unreadable directory as empty. Missing Recent has no sources yet.
        """
        folder = self.folder
        self.recover()
        try:
            if _HOST_WINDOWS:
                with _Root(folder) as root:
                    return [folder / name for name in root.names()
                            if Path(name).suffix.lower() in ('.png', EDITABLE)]
            _root_identity(folder)
            return [p for p in folder.iterdir()
                    if p.suffix.lower() in (".png", EDITABLE)]
        except FileNotFoundError:
            if os.path.lexists(folder):
                raise
            return []

    @_lease_operation
    def library_snapshot(self) -> _LibrarySnapshot:
        """Count on-disk stems, including unreadable captures; never guess empty.

        Names, no-follow metadata and directory identity use the existing
        platform road. A denied/inconsistent listing grants no Clear authority.
        """
        folder = self.folder
        self.recover()
        entries = self.source_entries()
        try:
            with _Root(folder) as root:
                names = root.names()
                actual = {n for n in names if Path(n).suffix.lower() in ('.png', EDITABLE)}
                if actual != {p.name for p in entries}:
                    raise OSError('Recent changed while counting captures')
                groups = {}
                for path in sorted(entries):
                    info = root.stat(path.name)
                    if stat.S_ISDIR(info.st_mode) and not getattr(info, 'st_file_attributes', 0) & 0x400:
                        continue
                    if not (stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)):
                        raise OSError('Recent membership is uncertain')
                    if self._orphan_placeholder(root, path, info, names):
                        continue
                    groups.setdefault(path.stem.casefold(), []).append((path, _version(info)))
                captures = []
                for group in groups.values():
                    path = next((p for p, v in group if p.suffix.lower() == '.png'), group[0][0])
                    receipts = []
                    for p, _ in group:
                        name = _receipt_name(p)
                        if p.suffix.lower() == '.png' and name in names:
                            receipts.append((name, _version(root.stat(name))))
                    captures.append(_CaptureFiles(path, tuple((p.name, v) for p, v in group), tuple(receipts)))
                captures.sort(key=lambda c: (taken_at(c.path).toMSecsSinceEpoch(), c.path.stem), reverse=True)
                root.check()
                return _LibrarySnapshot(folder, root.identity, tuple(captures))
        except FileNotFoundError:
            if entries or os.path.lexists(folder):
                raise
            return _LibrarySnapshot(folder, None, ())

    def annotation_match(self, snapshot, capture, query):
        edits = [(name, version) for name, version in capture.entries
                 if Path(name).suffix.lower() == EDITABLE]
        if not edits:
            return False             # PNG-only is an ordinary nonmatch
        matched = False
        with _Root(snapshot.folder, snapshot.directory) as root:
            for name, version in edits:
                if _version(root.stat(name)) != version:
                    raise OSError('Editable changed during Find')
                with root.stream(name) as source:
                    items = _annotation_metadata(source)
                matched |= any(query in _find_text(i['text']) for i in items
                               if i.get('type') in ('text', 'callout'))
        return matched

    @_lease_operation
    def find_annotations(self, query, cancelled):
        snapshot = self.library_snapshot()
        matches, skipped = [], 0
        for capture in snapshot.captures:
            if cancelled.is_set():
                return [], 0
            try:
                if self.annotation_match(snapshot, capture, query):
                    matches.append(capture.path)
            except Exception:         # one malformed capture cannot abort the library
                skipped += 1
        return matches, skipped

    def contains_destination(self, path) -> bool:
        """Save-dialog copies must live outside Recent and its descendants."""
        # ASSUMES: spelling a folder through a link does not make a copy safe
        # from Recent's cleanup. Resolve the destination before containment.
        resolved_folder = self.folder.resolve()
        folder = os.path.normcase(str(resolved_folder))
        # ASSUMES: the destination may itself be a link. The writer replaces
        # the link, not its target, so the folder that HOLDS the entry counts
        # as much as the folder its target is in.
        for resolved_parent in (Path(path).resolve().parent,
                                Path(path).parent.resolve()):
            # normcase alone does not fold case on a case-insensitive Mac volume.
            for ancestor in (resolved_parent, *resolved_parent.parents):
                try:
                    if os.path.samefile(ancestor, resolved_folder):
                        return True
                except FileNotFoundError:
                    pass               # a new folder, or Recent not made yet
            parent = os.path.normcase(str(resolved_parent))
            try:
                if os.path.commonpath((parent, folder)) == folder:
                    return True
            except ValueError:         # different Windows drives
                pass
        return False

    def owns(self, path) -> bool:
        """True when `path` is a capture's file in the Recent folder."""
        # ASSUMES: a path the app made from the folder's name carries that name.
        try:
            parent, folder = Path(path).parent, self.folder
            if os.path.normcase(os.path.abspath(parent)) == \
                    os.path.normcase(os.path.abspath(folder)):
                return True
            resolved_parent = _without_extended_prefix(str(parent.resolve()))
            resolved_folder = _without_extended_prefix(str(folder.resolve()))
            return os.path.normcase(resolved_parent) == os.path.normcase(resolved_folder)
        except OSError:
            return False

    @_lease_operation
    def reserve(self, when: QDateTime | None = None) -> Path:
        """Reserve a fresh path in a validated ordinary Recent directory."""
        with _IO_LOCK, _Root(self.folder, create=True) as root:
            _recover(root)
            name = stamp_name(when or QDateTime.currentDateTime())
            path, n = self.folder / name, 1
            while True:
                try:
                    self._reserve_path(path, root)
                    return path
                except FileExistsError:
                    path = self.folder / f"{name[:-4]}-{n}.png"
                    n += 1

    def _reserve_path(self, path, root):
        if not self.owns(path) or Path(path).suffix != '.png':
            raise OSError("capture destination is outside Recent")
        if self._occupied_stem(root, path) or str(path) in _RESERVED:
            raise FileExistsError(str(path))
        marker = '.' + path.name + '.reserve'
        owner = _owned_marker(root, marker)
        identity = owner.identity
        _RESERVED.add(str(path))
        _RESERVATIONS[str(path)] = (self, marker, identity, root.identity)
        _RESERVATION_OWNERS[str(path)] = owner

    def release(self, path):
        with _IO_LOCK:
            record = _RESERVATIONS.get(str(path))
            if record is None or record[0] is not self:
                return
            _, marker, identity, directory = _RESERVATIONS.pop(str(path))[:4]
            if len(record) > 4 and record[4].filing_done is not None:
                record[4].filing_done.set()
            _RESERVED.discard(str(path))
            try:
                with _Root(self.folder, directory) as root:
                    owner = _RESERVATION_OWNERS.pop(str(path), None)
                    if owner is not None:
                        owner.release(root)
                    else:
                        root.unlink(marker, identity)
            except OSError:
                pass  # Never clean through an exchanged root.
            finally:
                owner = _RESERVATION_OWNERS.pop(str(path), None)
                if owner is not None:
                    owner.close()

    @_lease_operation
    def recover(self, *, strict=False):
        with _IO_LOCK:
            try:
                with _Root(self.folder) as root:
                    return _recover(root, strict=strict)
            except FileNotFoundError:
                if os.path.lexists(self.folder):
                    raise

    @_lease_operation
    def file(self, image: QImage, when: QDateTime | None = None,
             path: Path | None = None, *, keep: int | None = None,
             expiry_notice: Callable[[str], None] | None = None) -> Path:
        """Publish PNG then its exact receipt; only complete filing rotates.

        Return the filed path even if older expiry fails or is withheld.
        Report each through expiry_notice, or a RuntimeWarning without one.
        Publication/receipt failures still raise and never rotate.
        """
        # One filing at a time, from publication to the end of its clean-up,
        # as it always has. Only filing takes this lock. The window never does.
        with _FILING:
            return self._file(image, when, path, keep=keep, expiry_notice=expiry_notice)

    def _file(self, image, when, path, *, keep, expiry_notice):
        count = self.keep if keep is None else keep
        if type(count) is not int or not 1 <= count <= 100:
            raise OSError("Recent keeping is paused or off")
        path = Path(path) if path is not None else self.reserve(when)
        try:
            with _IO_LOCK, _Root(self.folder, create=True) as root:
                record = _RESERVATIONS.get(str(path))
                if record is None:
                    self._reserve_path(path, root)
                    record = _RESERVATIONS[str(path)]
                if record[0] is not self:
                    raise OSError("capture belongs to another reservation")
                if record[3] != root.identity:
                    raise OSError("Recent folder changed since reservation")
                from .scene import png_bytes
                pixels = png_bytes(image)
                with _Stage(root) as stage:
                    try:
                        with stage.temporary('capture.tmp', pixels) as fd:
                            stage.record('capture.tmp', path.name,
                                _fingerprint(path.name, pixels, _fd_info(fd)), 'capture')
                            if self._occupied_stem(root, path):
                                raise OSError(f"capture destination is occupied: {path.name}")
                            root.check()
                            root.publish('capture.tmp', path.name, stage)
                            stage.unlink('capture.tmp', _identity(_fd_info(fd)))
                            # Link removal changes ctime. Fingerprint our encoded
                            # bytes and the still-open fd after that last change.
                            info = _fd_info(fd)
                            if _version(root.stat(path.name)) != _version(info):
                                raise OSError('published PNG was substituted')
                            receipt = _fingerprint(path.name, pixels, info)
                            root.create(_receipt_name(path), json.dumps(receipt).encode('utf-8'))
                            if _version(root.stat(path.name)) != _version(_fd_info(fd)):
                                raise OSError('published PNG changed during receipt creation')
                            if len(record) > 4:
                                state = record[4]
                                state.original = (path.name, receipt)
                                state.capture = None
                    except OSError as error:
                        raise OSError(f'incomplete filing: {error}; retained work, if any: {stage.folder}') from error
                root.check()
                directory = root.identity
        finally:
            self.release(path)
        # Filed. Cleaning up older pictures is separate work: it takes
        # the lock one picture at a time, and nothing that waits for this
        # capture waits for it.
        notices = []
        try:
            self.prune(keep=count, arrival=path, strict=True,
                       directory_identity=directory,
                       retained_notice=notices.append)
        except OSError as error:
            notices.append(f'Capture kept in Recent captures; older captures could not be removed: {error}')
        if notices:
            notice = ' '.join(notices)
            if expiry_notice is not None:
                expiry_notice(notice)
            else:
                warnings.warn(notice, RuntimeWarning)
        return path

    def _proven(self, root, path):
        """Missing/stale records grant nothing; unreadable records fail closed."""
        try:
            data, _ = root.read(_receipt_name(path))
        except FileNotFoundError:
            return False
        try:
            receipt = json.loads(data)
        except (ValueError, UnicodeError) as error:
            raise OSError("unreadable Recent filing record") from error
        pixels, info = root.read(path.name)
        return receipt == _fingerprint(path.name, pixels, info)

    def _expiry_order(self, *, retained_notice=None, edited=None):
        """Usual discovery order, restricted to stems with proof on disk."""
        with _Root(self.folder) as root:
            retained = _recover(root)
            if retained and retained_notice is not None:
                retained_notice(retained)
            groups = self._inventory()
            # A damaged record anywhere makes the inventory uncertain, even
            # if its PNG has gone. Never silently turn a bad record into proof.
            for entry in ([root.folder / n for n in root.names()] if _HOST_WINDOWS
                          else self.folder.iterdir()):
                if entry.name.startswith('.') and entry.name.endswith('.filed-v1'):
                    data, _ = root.read(entry.name)
                    try:
                        record = json.loads(data)
                        if not isinstance(record, dict) or set(record) != {
                                'name', 'device', 'inode', 'size', 'mtime_ns', 'ctime_ns', 'sha256'}:
                            raise ValueError('bad fields')
                    except (ValueError, UnicodeError) as error:
                        raise OSError("unreadable Recent filing record") from error
            if retained:
                return []          # filing is allowed; uncertain work grants no expiry
            ordered = []
            for entries in groups.values():
                if _HOST_WINDOWS:
                    entries = root.expiry_entries(entries)
                modes = [root.stat(p.name).st_mode for p in entries]
                regular = [p for p, mode in zip(entries, modes) if stat.S_ISREG(mode)]
                pngs = [p for p in regular if p.suffix.lower() == '.png']
                edits = [p for p in regular if p.suffix.lower() == EDITABLE]
                if edits:
                    ordered.append(pngs[0] if pngs else edits[0])
                    if edited is not None:
                        edited.add(ordered[-1])
                elif pngs and any(self._proven(root, p) for p in pngs):
                    ordered.append(pngs[0])
            return sorted(ordered, key=lambda p: (
                taken_at(p).toMSecsSinceEpoch(), p.stem), reverse=True)

    def _expiry_candidate(self, root, old, expected):
        """Final check under the stem claim. Caller holds it through unlink."""
        entries = self._inventory().get(old.stem.casefold(), [])
        if _HOST_WINDOWS:
            entries = root.expiry_entries(entries, claimed=True)
        if entries != [old] or not stat.S_ISREG(root.stat(old.name).st_mode):
            return False
        if _version(root.stat(old.name)) != _version(expected) or not self._proven(root, old):
            return False
        names = root.names() if _HOST_WINDOWS else [p.name for p in self.folder.iterdir()]
        return not any(n.split('.pending-', 1)[0].casefold() == old.stem.casefold()
                       for n in names if '.pending-' in n)

    @_lease_operation
    def prune(self, *, keep: int | None = None, arrival: Path | None = None,
              strict=False, directory_identity=None, retained_notice=None) -> list[Path]:
        count = self.keep if keep is None else keep
        if type(count) is not int or not 1 <= count <= 100:
            return []
        gone = []
        notices = []
        try:
            _IO_LOCK.give_way()
            with _IO_LOCK, _Root(self.folder, directory_identity) as root:
                edited = set()
                ordered = self._expiry_order(retained_notice=retained_notice, edited=edited)
                if arrival is not None:
                    # A filing removes older pictures only while its own
                    # capture is still here. If another running copy has
                    # already removed it as the older one, that copy's count
                    # stands and this filing removes nothing.
                    try:
                        root.stat(arrival.name)
                    except FileNotFoundError:
                        return gone
                    # Only this filing promotes the actual arrival, never its
                    # clock or suffix. Discovery itself is left unchanged.
                    ordered = [arrival] + [p for p in ordered if p != arrival]
                # A picture with an editable copy is never removed. It keeps
                # its place in the count and is never claimed.
                selected = [(p, root.stat(p.name)) for p in ordered[count:]
                            if p not in edited]
                directory_identity = root.identity
            for old, expected in selected:
                # One picture, one hold. Nothing crosses the gap: no
                # claim, stage, pin or folder handle. A waiting thread goes first.
                _IO_LOCK.give_way()
                with _IO_LOCK, _Root(self.folder, directory_identity) as root:
                    claim = None
                    try:
                        claim = _claim(root, old)  # exclusive across processes
                        if arrival is not None:
                            try:
                                root.stat(arrival.name)
                            except FileNotFoundError:
                                break      # our own capture has gone: remove no more
                        if self._expiry_candidate(root, old, expected):
                            # Hold the proven inode open until the moved entry
                            # has been verified and erased in private staging.
                            with root.pin(old.name) as (data, info, _):
                                with root.pin(_receipt_name(old)) as (proof, receipt_info, _), _expiry_guard(root, old):
                                    receipt = json.loads(proof)
                                    if receipt != _fingerprint(old.name, data, info):
                                        continue
                                    with _Stage(root) as stage:
                                        stage.record('expired', old.name, receipt)
                                        _rename_noreplace(root, old.name, stage, 'expired')
                                        try:
                                            moved, moved_info = stage.read('expired')
                                            match = _moved_matches(old.name, moved, moved_info, receipt)
                                        except OSError:
                                            match = False
                                        if match:
                                            try:
                                                stage.unlink('expired', _identity(info))
                                            except OSError:
                                                restored = _restore(stage, 'expired', root, old.name)
                                                raise OSError(f'Expiry incomplete; file kept at {root.folder / restored}')
                                            gone.append(old)
                                            root.unlink(_receipt_name(old), _identity(receipt_info))
                                        else:
                                            restored = _restore(stage, 'expired', root, old.name)
                                            raise OSError(f'Recent entry changed; file kept at {root.folder / restored}')
                    except FileExistsError:
                        continue  # busy stem, never steal its claim
                    except OSError as error:
                        notices.append(str(error))
                    finally:
                        if claim is not None:
                            try:
                                claim.release(root)
                            except OSError:
                                pass
        except OSError:
            if strict:
                raise
        for notice in notices:
            warnings.warn(notice, RuntimeWarning)
        if notices and strict:
            raise OSError('; '.join(notices))
        return gone

    @_lease_operation
    def delete(self, path: Path, *, snapshot=None, capture=None) -> bool:
        """Explicit deletion, including this entry's private receipt."""
        writer().waitForDone()
        if not self.owns(path):
            raise OSError('capture destination is outside Recent')
        snapshot = snapshot or self.library_snapshot()
        capture = capture or next((c for c in snapshot.captures
                                   if c.path.stem.casefold() == Path(path).stem.casefold()), None)
        if capture is None:
            return False
        with _IO_LOCK, _Root(snapshot.folder, snapshot.directory) as root:
            if snapshot.folder != self.folder:
                raise OSError('Recent folder changed since confirmation')
            claim = _claim(root, path)
            try:
                names = root.names()
                current = {n for n in names if Path(n).stem.casefold() == capture.path.stem.casefold()
                           and Path(n).suffix.lower() in ('.png', EDITABLE)}
                if not current:
                    return False      # expired during the question, not retained
                # Admission precedes the autosave debounce. The claim prevents
                # a new admission through removal; an existing hold protects
                # words that have not reached either confirmed disk revision.
                pending = sorted(n for n in names if '.pending-' in n
                                 and n.split('.pending-', 1)[0].casefold() == capture.path.stem.casefold())
                if pending:
                    raise OSError('This capture may have unsaved edits. Check the protection file at '
                                  + ', '.join(str(root.folder / n) for n in pending))
                if current != {n for n, _ in capture.entries}:
                    raise OSError('Capture changed since confirmation')
                for name, version in capture.entries:
                    if _version(root.stat(name)) != version or not stat.S_ISREG(version[1]):
                        raise OSError('Capture changed or is a link')
                # ASSUMES: another process may exchange a name even after the
                # check. Move without replacement, verify the actual moved
                # entry, and restore on mismatch/failure, as expiry already does.
                with _Stage(root) as stage:
                    staged = []
                    try:
                        for index, (name, version) in enumerate(capture.entries):
                            data, info = root.read(name)
                            if _version(info) != version:
                                raise OSError('Capture changed since confirmation')
                            expected = _fingerprint(name, data, info)
                            del data
                            target = f'removed-{index}'
                            stage.record(target, name, expected)
                            _rename_noreplace(root, name, stage, target)
                            staged.append((name, target))
                            data, info = stage.read(target)
                            matches = (_version(info)[:4] == version[:4]
                                       and _moved_matches(name, data, info, expected))
                            del data
                            if not matches:
                                raise OSError('Capture changed during removal')
                        for name, target in list(staged):
                            stage.unlink(target)
                            staged.remove((name, target))
                    finally:
                        for name, target in staged:
                            _restore(stage, target, root, name)
                for name, version in capture.receipts:
                    try:
                        if _version(root.stat(name)) == version:
                            root.unlink(name, version[0])
                    except FileNotFoundError:
                        pass
            finally:
                claim.release(root)
        return True

    @_lease_operation
    def clear(self, snapshot=None) -> list[Path]:
        snapshot = snapshot or self.library_snapshot()
        gone, failures = _RemovalResult(), []
        for capture in snapshot.captures:
            removed, failure = False, None
            try:
                removed = self.delete(capture.path, snapshot=snapshot, capture=capture)
            except OSError as error:
                failure = error
            if removed:
                gone.removed_count += 1
            # Only proven absence of the ENTIRE stem can release its scene.
            try:
                with _Root(snapshot.folder, snapshot.directory) as root:
                    survives = any(Path(n).stem.casefold() == capture.path.stem.casefold()
                                   and Path(n).suffix.lower() in ('.png', EDITABLE) for n in root.names())
                if not survives:
                    gone.append(capture.path)
                    if not removed and not failure:
                        gone.absent_count += 1
                    elif not removed:
                        gone.unconfirmed_absent_count += 1
                        if not isinstance(failure, FileNotFoundError):
                            failures.append(str(failure))
                elif failure:
                    failures.append(str(failure))
                else:
                    failures.append('Capture appeared again during removal')
            except FileNotFoundError:
                if not os.path.lexists(snapshot.folder):
                    gone.append(capture.path)
                    if not removed:
                        gone.unconfirmed_absent_count += 1
                else:
                    failures.append(str(failure) if failure else 'Recent folder changed during removal')
            except OSError as error:
                failures.append(str(failure or error))
        # Removal of confirmed captures and retention of unplaced work are
        # separate outcomes, including work stranded after confirmation.
        try:
            gone.retained_notice = self.recover()
        except OSError as error:
            failures.append(str(error))
        try:
            gone.remaining_count = len(self.library_snapshot().captures)
        except OSError as error:
            failures.append(str(error))
        if failures:
            error = OSError('Could not remove all confirmed captures: ' + '; '.join(failures))
            error.removed = gone
            raise error
        return gone


class _IoLock:
    """The module's one re-entrant lock. It counts the threads that wait for
    it, so a long job can let them in between two steps."""

    def __init__(self):
        self._lock = threading.RLock()
        self._state = threading.Condition(threading.Lock())
        self._waiting = 0

    def __enter__(self):
        if not self._lock.acquire(blocking=False):
            with self._state:
                self._waiting += 1
            try:
                self._lock.acquire()
            finally:
                with self._state:
                    self._waiting -= 1
                    self._state.notify_all()
        return self

    def __exit__(self, *_):
        self._lock.release()

    def give_way(self):
        """Call while holding nothing. Returns when no thread waits for the
        lock: one that was waiting has it now or has had it. Never waits
        longer than a quarter of a second."""
        with self._state:
            self._state.wait_for(lambda: not self._waiting, timeout=0.25)


_RESERVED: set[str] = set()
_RESERVATIONS: dict[str, tuple] = {}
_RESERVATION_OWNERS: dict[str, _Claim] = {}
_IO_LOCK = _IoLock()
_FILING = threading.RLock()
_WRITER: QThreadPool | None = None


class RecentConflict(OSError):
    """The editor's loaded revision no longer owns in-place publication."""


class _FilingPending(OSError):
    """The original has not yet established the revision we can edit."""


@dataclass
class _EditState:
    directory: tuple
    original: tuple | None
    companion: tuple | None
    capture: str | None = None
    hold: object = None
    conflicted: bool = False
    preserve_companion: bool = False
    filing_done: threading.Event | None = field(default=None, repr=False, compare=False)
    lock: object = field(default_factory=threading.RLock, repr=False, compare=False)


@dataclass
class _EditHold:
    folder: Path
    directory: tuple
    state: _EditState
    marker: str | None
    marker_identity: tuple | None
    claim: _Claim | None
    fd: int | _WindowsHandle | None
    users: int = 1
    marker_owner: object = None
    recovery_owners: list = field(default_factory=list)

    def __del__(self):
        for owner in self.recovery_owners:
            owner.close()
        self.recovery_owners.clear()
        if self.marker_owner is not None:
            self.marker_owner.close()
            self.marker_owner = None
        if self.fd is not None:
            _close_hold_handle(self.fd)
            self.fd = None


def _close_hold_handle(fd):
    if isinstance(fd, _WindowsHandle):
        for handle in reversed(fd.chain):
            _close_handle(handle)
    else:
        os.close(fd)


def _edit_entries(root, path):
    names = sorted(n for n in root.names()
                   if Path(n).stem.casefold() == Path(path).stem.casefold()
                   and Path(n).suffix.lower() in ('.png', EDITABLE))
    pngs = [n for n in names if Path(n).suffix.lower() == '.png']
    edits = [n for n in names if Path(n).suffix.lower() == EDITABLE]
    if len(pngs) > 1 or len(edits) > 1:
        raise RecentConflict('Save conflict: Recent has ambiguous companions; use Save As')
    if any(not stat.S_ISREG(root.stat(n).st_mode) for n in names):
        raise RecentConflict('Save conflict: Recent entry is not a regular file; use Save As')
    return (pngs or [None])[0], (edits or [None])[0]


def _read_revision(root, name):
    if name is None:
        return None, None
    data, info = root.read(name)
    return (name, _fingerprint(name, data, info)), data


def _read_edit(root, path):
    png, edit = _edit_entries(root, path)
    original, pixels = _read_revision(root, png)
    companion, archive = _read_revision(root, edit)
    return _EditState(root.identity, original, companion), pixels, archive


def edit_source(path):
    """Read both actual companions under the stem claim, never just the PNG."""
    path = Path(path)
    with _IO_LOCK, _Root(path.parent) as root:
        _recover(root)
        claim = _claim(root, path)
        try:
            state, _, _ = _read_edit(root, path)
            if state.original is None and state.companion is None:
                raise FileNotFoundError('That capture is no longer in Recent')
            return state
        finally:
            claim.release(root)


def load_edit(path, *, fallback=True):
    """Bind the baseline to the exact bytes the editor loads, under one claim."""
    from .scene import Document
    path = Path(path)
    with _IO_LOCK, _Root(path.parent) as root:
        _recover(root)
        claim = _claim(root, path)
        try:
            state, pixels, archive = _read_edit(root, path)
            if pixels is None and archive is None:
                raise FileNotFoundError('That capture is no longer in the Recent folder')
            doc = None
            if archive is not None:
                try:
                    with warnings.catch_warnings(record=True) as seen:
                        warnings.simplefilter('always')
                        doc = Document.load_bytes(archive, root.folder / state.companion[0])
                    state.preserve_companion = bool(seen)
                    if not fallback:
                        for warning in seen:
                            warnings.warn(str(warning.message), warning.category)
                except Exception:
                    if not fallback:
                        raise
                    state.preserve_companion = True
            if doc is None:
                if not fallback:
                    raise FileNotFoundError(str(path))
                img = QImage.fromData(pixels or b'', 'PNG')
                if img.isNull():
                    raise OSError('That capture could not be read')
                doc = Document(img)
            name = state.companion[0] if state.companion else editable_for(path).name
            doc.path = str(root.folder / name)
            doc._recent_source = state
            root.check()
            return doc
        finally:
            claim.release(root)


def capture_source(path):
    """A reserved capture starts with explicit companion absence.

    The filer supplies its own final fd revision to this same lineage. An
    editor never discovers a different writer's revision by a later read.
    """
    path = Path(path)
    with _IO_LOCK, _Root(path.parent) as root:
        record = _RESERVATIONS[str(path)]
        state = _EditState(record[3], None, None, capture=path.name,
                           filing_done=threading.Event())
        _RESERVATIONS[str(path)] = (*record[:4], state)
        return state


def _compare_edit(root, path, state, *, admission=False):
    if state.conflicted:
        raise RecentConflict('Save conflict: another editor saved this capture; use Save As')
    if root.identity != state.directory:
        raise RecentConflict('Save conflict: Recent folder changed; use Save As')
    actual, _, _ = _read_edit(root, path)
    if state.capture is not None:
        # Admission may precede the asynchronous filer. Publication cannot.
        if not admission or actual.original is not None:
            raise OSError('The capture has not finished filing; edits remain unsaved')
    elif actual.original != state.original:
        raise RecentConflict('Save conflict: the original changed; use Save As')
    if actual.companion != state.companion:
        raise RecentConflict('Save conflict: another editor saved this capture; use Save As')
    if state.capture is None and state.original is None and state.companion is None:
        raise RecentConflict('Save conflict: that capture is no longer in Recent; use Save As')


def pending_edit(path, expected=None) -> _EditHold:
    """Admission precedes debounce. One editor's queued snapshots share lineage."""
    path = Path(path)
    with _IO_LOCK, _Root(path.parent) as root:
        _recover(root)
        state = expected
        if state is not None and state.conflicted:
            raise RecentConflict('Save conflict: another editor saved this capture; use Save As')
        if state is not None:
            with state.lock:
                if state.hold is not None:
                    hold = state.hold
                    if root.identity != hold.directory:
                        raise RecentConflict('Save conflict: Recent folder changed; use Save As')
                    # One editor's marker protects all its queued generations.
                    name, identity = ((hold.marker, hold.marker_identity) if hold.marker is not None
                                      else (hold.claim.name, hold.claim.identity))
                    if _identity(root.stat(name)) != identity:
                        raise RecentConflict('Save conflict: this editor lost its protection; use Save As')
                    hold.users += 1
                    return hold
        claim = _claim(root, path)
        try:
            if state is None:
                state, _, _ = _read_edit(root, path)
            _compare_edit(root, path, state, admission=True)
        except BaseException:
            claim.release(root)
            raise
        try:
            hold = _EditHold(path.parent, root.identity, state, None, None, claim,
                root.duplicate() if isinstance(root, _WindowsRoot) else os.dup(root.fd))
        except BaseException:
            claim.release(root)
            raise
        state.hold = hold
        marker = path.stem + '.pending-' + uuid.uuid4().hex
        try:
            hold.marker_owner = _owned_marker(root, marker)
            hold.marker_identity = hold.marker_owner.identity
            hold.marker = marker
        except OSError:
            # The claim survives marker failure while its owner lives;
            # _recover reclaims a dead owner's (s73 ruling).
            return hold
        claim.release(root)
        hold.claim = None
        return hold


@contextmanager
def _editing(path, holds):
    """Compare the loaded revision under the claim held through publication."""
    holds = tuple(holds)
    if not holds:
        yield None
        return
    first = holds[0]
    done = first.state.filing_done
    if done is not None and not done.is_set():
        raise _FilingPending('The capture has not finished filing; edits remain unsaved')
    if first.state.conflicted:
        raise RecentConflict('Save conflict: another editor saved this capture; use Save As')
    with _Root.held(first) as root:
        _check_edit_root(root)
        claim = next((h.claim for h in holds if h.claim is not None), None)
        owned = claim is not None
        if owned:
            if _identity(root.stat(claim.name)) != claim.identity:
                raise OSError('Recent edit claim changed')
        else:
            deadline = time.monotonic() + 0.5
            while True:
                try:
                    claim = _claim(root, Path(path))
                    break
                except FileExistsError:
                    if time.monotonic() >= deadline:
                        raise OSError('Recent capture is busy; edits remain unsaved')
                    time.sleep(0.01)
        try:
            with ExitStack() as pins:
                if isinstance(root, _WindowsRoot):
                    # Keep both loaded revisions locked through install and
                    # rollback. A folder lock cannot protect either child.
                    for expected in (first.state.original, first.state.companion):
                        if expected is not None:
                            pins.enter_context(_optional_pin(root, expected))
                _compare_edit(root, path, first.state)
                yield root
        finally:
            if not owned:
                claim.release(root)


def finish_edits(path, markers, root=None, *, abandon=False):
    if not markers:
        return
    if root is None:
        active = [hold for hold in markers if hold.users and hold.fd is not None]
        if not active:
            return
        with _Root.held(active[0]) as held_root:
            finish_edits(path, active, held_root, abandon=abandon)
        return
    for hold in markers:
        with hold.state.lock:
            _finish_hold(root, hold, abandon)


def _finish_hold(root, hold, abandon):
    if hold.users == 0:
        return
    if not abandon and hold.users > 1:
        hold.users -= 1
        return
    if hold.marker is not None:
        try:
            if hold.marker_owner is not None:
                hold.marker_owner.release(root)
                hold.marker_owner = None
            else:
                root.unlink(hold.marker, hold.marker_identity)
        except FileNotFoundError:
            pass
    if hold.claim is not None:
        hold.claim.release(root)
        hold.claim = None
    for owner in hold.recovery_owners:
        owner.close()
    hold.recovery_owners.clear()
    hold.users = 0
    hold.state.hold = None
    if hold.fd is not None:
        _close_hold_handle(hold.fd)
        hold.fd = None


def _check_edit_root(root):
    try:
        root.check()
    except OSError as error:
        raise RecentConflict('Save conflict: Recent folder changed; use Save As') from error


class _EditableTarget(str):
    """A path-shaped pinned sink keeps ordinary writer call seams intact."""
    def __new__(cls, path, root, state):
        self = super().__new__(cls, str(path))
        self.root, self.state = root, state
        return self

    def write_encoded(self, data):
        root, state = self.root, self.state
        name = Path(self).name
        expected = state.companion
        with _Stage(root) as stage:
            staged_old = False
            old_data = old_info = old_fd = None
            temporary_identity = None
            # Keep the old inode pinned even through rollback. Its ctime can
            # change on moves; a restored baseline comes from this fd only.
            with _optional_pin(root, expected) as pinned:
                if pinned is not None:
                    old_data, old_info, old_fd = pinned
                mode = (stat.S_IMODE(old_info.st_mode) if old_info else
                        0o600 if isinstance(root, _WindowsRoot) else
                        stat.S_IMODE(root.stat(state.original[0]).st_mode) if state.original else 0o600)
                try:
                    with stage.temporary('editable.tmp', data, mode) as fd:
                        temporary_identity = _identity(_fd_info(fd))
                        stage.record('editable.tmp', name,
                            _fingerprint(name, data, _fd_info(fd)), 'disposable')
                        _check_edit_root(root)
                        if expected is not None:
                            if state.preserve_companion:
                                # Preserve the exact unsupported archive BEFORE
                                # the first replacement. Opening alone is read-only.
                                backup = _recovery_name(name)
                                root.publish(name, backup)
                                copied, copied_info = root.read(backup)
                                if not _moved_matches(name, copied, copied_info, expected[1]):
                                    raise RecentConflict('Save conflict: recovery copy changed; use Save As')
                            stage.record('previous', name, expected[1])
                            _rename_noreplace(root, name, stage, 'previous')
                            staged_old = True
                            moved, info = stage.read('previous')
                            if not _moved_matches(name, moved, info, expected[1]):
                                raise RecentConflict('Save conflict: companion changed at publication; use Save As')
                        try:
                            root.publish('editable.tmp', name, stage)
                        except FileExistsError as error:
                            raise RecentConflict('Save conflict: companion appeared at publication; use Save As') from error
                        stage.unlink('editable.tmp', _identity(_fd_info(fd)))
                        info = _fd_info(fd)
                        if _version(root.stat(name)) != _version(info):
                            raise RecentConflict('Save conflict: published companion changed; use Save As')
                        # Commit from our own encoded bytes and final fd, never
                        # from whatever a later UI callback sees by pathname.
                        revision = (name, _fingerprint(name, data, info))
                        state.companion = revision
                        state.preserve_companion = False
                        if staged_old:
                            stage.unlink('previous', _identity(old_info))
                            staged_old = False
                        _check_edit_root(root)
                        return revision
                except BaseException as error:
                    if staged_old:
                        try:
                            restored = _restore(stage, 'previous', root, name)
                        except OSError:
                            # The editor still owns this failed operation and
                            # its notice names this exact retained location.
                            # Death/finish releases the lease for later recovery.
                            if state.hold is not None:
                                state.hold.recovery_owners.append(stage.owner)
                                stage.owner = None
                            raise
                        if restored != name:
                            raise RecentConflict(f'Save conflict; previous file kept at {root.folder / restored}; use Save As') from error
                        if old_fd is not None and _moved_matches(name, old_data, _fd_info(old_fd), expected[1]):
                            state.companion = (name, _fingerprint(name, old_data, _fd_info(old_fd)))
                        elif not isinstance(error, RecentConflict):
                            error = RecentConflict('Save conflict: companion changed; use Save As')
                    raise error
                finally:
                    # Only this private temp may be removed. Failed recovery
                    # work is retained, never swept by later operations.
                    try:
                        if temporary_identity is not None:
                            stage.unlink('editable.tmp', temporary_identity)
                    except FileNotFoundError:
                        pass
                    except OSError as error:
                        warnings.warn(f'Unfinished editable retained at {stage.folder / "editable.tmp"}: {error}', RuntimeWarning)


@contextmanager
def _optional_pin(root, expected):
    if expected is None:
        yield None
    else:
        with root.pin(expected[0]) as pinned:
            data, info, _ = pinned
            if _fingerprint(expected[0], data, info) != expected[1]:
                raise RecentConflict('Save conflict: companion changed before publication; use Save As')
            yield pinned


def _write_editable(path, meta, base, holds):
    from .scene import write_project
    try:
        with _editing(path, holds) as root:
            if root is None:
                return write_project(path, meta, base)
            target = _EditableTarget(path, root, holds[0].state)
            revision = write_project(target, meta, base)
            finish_edits(path, holds, root)
            return revision
    except RecentConflict:
        for hold in holds:
            hold.state.conflicted = True
        try:
            finish_edits(path, holds, abandon=True)
        except OSError as error:
            warnings.warn(f'Could not release this editor protection in {Path(path).parent}: {error}', RuntimeWarning)
        raise


def writer() -> QThreadPool:
    """The one thread every autosave write runs on, in order (two writes of
    one file never overlap)."""
    global _WRITER
    if _WRITER is None:
        _WRITER = QThreadPool()
        _WRITER.setMaxThreadCount(1)
    return _WRITER


class _Filer(QObject):
    filed = Signal(str)
    failed = Signal(str)
    expiryWarning = Signal(str)


class _FileJob(QRunnable):
    def __init__(self, store: RecentStore, image: QImage, signals: _Filer,
                 path: Path | None = None, keep: int | None = None):
        super().__init__()
        self.store, self.image, self.signals = store, image, signals
        self.path = path
        self.keep = store.keep if keep is None else keep

    def run(self) -> None:
        try:
            notices = []
            try:
                path = self.store.file(self.image, path=self.path, keep=self.keep,
                                       expiry_notice=notices.append)
            except Exception as e:      # noqa: BLE001 - never fail a capture
                self.signals.failed.emit(str(e))
                return
            self.signals.filed.emit(str(path))
            for notice in notices:
                self.signals.expiryWarning.emit(notice)
        except RuntimeError:            # the pane closed meanwhile
            pass


def rendered(path: Path) -> QImage:
    """The capture WITH its edits: the editable loaded offscreen and drawn
    by the same road as Copy image and Save… as a picture
    (Document.render_image). A null image when it cannot be read."""
    from .scene import Document         # the scene imports the theme only
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            doc = Document.load(path)
    except Exception:                   # noqa: BLE001 - a broken file: no thumb
        return QImage()
    try:
        return doc.render_image()
    finally:
        doc.setParent(None)
        del doc


class _Saver(QObject):
    written = Signal(object, int, str)          # doc, change count, path
    failed = Signal(object, int, str, str)      # doc, change count, path, why


@dataclass
class WriteOutcome:
    error: str | None = None
    markers: tuple = ()
    waiting_for_capture: bool = False


class _SaveJob(QRunnable):
    """One autosave write on the writer thread."""

    def __init__(self, doc, gen: int, path: str, meta: str, base: QImage,
                 signals: _Saver, outcome: WriteOutcome):
        super().__init__()
        self.doc, self.gen, self.path = doc, gen, path
        self.meta, self.base, self.signals = meta, base, signals
        self.outcome = outcome

    def run(self) -> None:
        from .scene import write_project
        try:
            try:
                # Filing and autosave run on different pools. Wait only here,
                # outside locks and off the UI thread. A slow filer can wake
                # a retry later. Revision checks still guard every publication.
                for hold in self.outcome.markers:
                    done = hold.state.filing_done
                    if done is not None:
                        done.wait(2)
                        break
                _write_editable(self.path, self.meta, self.base, self.outcome.markers)
            except Exception as e:      # noqa: BLE001 - never raise on a thread
                self.outcome.waiting_for_capture = isinstance(e, _FilingPending)
                self.outcome.error = _one_line(e)
                self.signals.failed.emit(self.doc, self.gen, self.path,
                                         self.outcome.error)
                return
            self.signals.written.emit(self.doc, self.gen, self.path)
        except RuntimeError:            # the window closed meanwhile
            pass


def _one_line(e: Exception) -> str:
    text = getattr(e, "strerror", None) or str(e) or type(e).__name__
    return " ".join(str(text).split())


def thumbnail(path: Path, size: QSize = THUMB, dpr: float = 1.0, *, entries=None) -> QPixmap:
    """The capture scaled into a 16:9 box on a light ground (letterboxed):
    from its `.annotshot` (with the edits) when there is one, else the PNG;
    an empty pixmap when neither can be read."""
    box = QSize(round(size.width() * dpr), round(size.height() * dpr))
    try:
        _, editable = (RecentStore(lambda: Path(path).parent).companions(path)
                       if entries is None else _companions(path, entries))
    except OSError:
        return QPixmap()
    img = rendered(editable) if editable.is_file() else QImage()
    if not img.isNull():
        img = img.scaled(box, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    elif Path(path).suffix.lower() == ".png":
        reader = QImageReader(str(path))
        full = reader.size()
        if not full.isValid() or full.isEmpty():
            return QPixmap()
        fit = full.scaled(box, Qt.KeepAspectRatio)
        reader.setScaledSize(fit.expandedTo(QSize(1, 1)))
        img = reader.read()
    if img.isNull():
        return QPixmap()
    pm = QPixmap(box)
    pm.fill(theme.color("thumb-ground"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    target = QRect(0, 0, img.width(), img.height())
    target.moveCenter(QRect(0, 0, box.width(), box.height()).center())
    p.drawImage(target, img)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


class _ThumbDelegate(QStyledItemDelegate):
    """The picture's frame and keyboard focus have independent perimeters.

    Gutters belong to every cell; neither cue paints on the thumbnail,
    including the letterbox pixels already present in its icon.
    """

    @staticmethod
    def image_rect(cell: QRect) -> QRect:
        return QRect(cell.left() + (cell.width() - THUMB.width()) // 2,
                     cell.top() + 4, THUMB.width(), THUMB.height())

    def paint(self, painter, option, index):
        painter.save()
        cell = option.rect
        painter.setClipRect(cell)
        painter.fillRect(cell, theme.color('surface'))
        image = self.image_rect(cell)
        icon = index.data(Qt.DecorationRole)
        if icon:
            icon.paint(painter, image)
        if index.data(CURRENT_ROLE):
            # Filled strips give exactly two logical pixels, outside the image.
            ink = theme.color('accent')
            painter.fillRect(QRect(image.left() - 2, image.top() - 2,
                                   image.width() + 4, 2), ink)
            painter.fillRect(QRect(image.left() - 2, image.bottom() + 1,
                                   image.width() + 4, 2), ink)
            painter.fillRect(QRect(image.left() - 2, image.top(), 2, image.height()), ink)
            painter.fillRect(QRect(image.right() + 1, image.top(), 2, image.height()), ink)
        caption = QRect(cell.left() + 3, image.bottom() + 4,
                        cell.width() - 6, cell.bottom() - image.bottom() - 5)
        painter.setFont(index.data(Qt.FontRole) or option.font)
        selected = bool(option.state & QStyle.State_Selected)
        if selected:
            painter.fillRect(caption, theme.color('accent-soft'))
        painter.setPen(theme.color('time-ink'))
        painter.drawText(caption, Qt.AlignHCenter | Qt.AlignVCenter, index.data(Qt.DisplayRole))
        if option.state & QStyle.State_HasFocus:
            painter.setPen(QPen(theme.color('text'), 1, Qt.DotLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(cell.adjusted(1, 1, -2, -2))
        painter.restore()


_FIND_POOL = None


def find_pool():
    global _FIND_POOL
    if _FIND_POOL is None:
        _FIND_POOL = QThreadPool()
        _FIND_POOL.setMaxThreadCount(2)
    return _FIND_POOL


class _Finder(QObject):
    finished = Signal(int, object, int, str)


class _FindJob(QRunnable):
    def __init__(self, store, query, epoch, cancel, signals):
        super().__init__()
        self.store, self.query, self.epoch = store, query, epoch
        self.cancel, self.signals = cancel, signals

    def run(self):
        paths, skipped, error = [], 0, ''
        try:
            paths, skipped = self.store.find_annotations(self.query, self.cancel)
        except Exception:  # no source text, titles or query in messages/logs
            error = 'Recent captures could not be searched.'
        try:
            self.signals.finished.emit(self.epoch, paths if not self.cancel.is_set() else [], skipped, error)
        except RuntimeError:
            pass                # pane destroyed: neither delivery nor UI access


class _FindField(QLineEdit):
    canvasRequested = Signal()

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() == Qt.Key_Escape:
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.clear()
            self.canvasRequested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _ThumbList(QListWidget):
    """The column of thumbnails: as wide as one thumbnail and its scroll
    bar, so the docked pane takes no more of the canvas than it needs."""

    canvasRequested = Signal()
    openRequested = Signal(str)

    def event(self, event):
        if (event.type() == QEvent.ShortcutOverride
                and event.key() in (Qt.Key_Escape, Qt.Key_Delete, Qt.Key_Return, Qt.Key_Enter)):
            event.accept()
            return True
        if (event.type() == QEvent.ShortcutOverride
                and not event.modifiers() & (Qt.ControlModifier
                                             | Qt.AltModifier | Qt.MetaModifier)
                and event.text() and event.text().isprintable()):
            event.accept()
            return True  # QListWidget receives the ordinary search KeyPress
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Delete:
            event.accept()             # list focus grants no canvas deletion
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self.currentItem() is not None:
                self.openRequested.emit(self.currentItem().data(Qt.UserRole))
            event.accept()
            return
        if event.key() == Qt.Key_Escape:
            event.accept()
            self.canvasRequested.emit()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event):
        if self.flow() != QListWidget.LeftToRight:
            return super().wheelEvent(event)
        # Both a horizontal trackpad gesture and an ordinary wheel travel the row.
        pixels, angle = event.pixelDelta(), event.angleDelta()
        delta = pixels.x() or pixels.y()
        if not delta:
            delta = (angle.x() or angle.y()) / 120 * self.horizontalScrollBar().singleStep() * 3
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - round(delta))
        event.accept()

    def sizeHint(self) -> QSize:
        bar = self.style().pixelMetric(QStyle.PM_ScrollBarExtent)
        if self.flow() == QListWidget.LeftToRight:
            return QSize(super().sizeHint().width(), self.row_height())
        return QSize(self.gridSize().width() + 2 * self.frameWidth() + bar + 4,
                     super().sizeHint().height())

    def row_height(self):
        return (self.gridSize().height() + 2 * self.frameWidth()
                + 2 * self.spacing() + self.style().pixelMetric(QStyle.PM_ScrollBarExtent))


class RecentPane(QDockWidget):
    """The dock pane. `openRequested(path)` asks the window to open a
    capture; the window decides (the discard question first)."""

    openRequested = Signal(str)
    saveRequested = Signal(str)
    filingFailed = Signal(str)
    filingFinished = Signal(str)
    expiryWarning = Signal(str)
    removalNotice = Signal(str)
    redockRequested = Signal()
    # The captures deleted from the pane (their PNG paths), so the window
    # can let go of the one it is showing.
    deleted = Signal(list)

    def __init__(self, store: RecentStore, parent=None):
        super().__init__(TITLE, parent)
        self.setObjectName("recentPane")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea
                             | Qt.BottomDockWidgetArea)
        self.setFeatures(QDockWidget.DockWidgetClosable
                         | QDockWidget.DockWidgetMovable
                         | QDockWidget.DockWidgetFloatable)
        self.store = store
        self.last_edge = Qt.RightDockWidgetArea
        self.direction = 'vertical'
        self._bound_stem = None
        self._reveal_stem = None
        self._layout_epoch = 0
        self._reveal_timer = QTimer(self)
        self._reveal_timer.setSingleShot(True)
        self._reveal_timer.timeout.connect(self._reveal_changed_document)
        self._thumbs: dict[tuple, QPixmap] = {}
        self._preview_queue = []
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._draw_next_preview)
        self._last_click: tuple[str, int] | None = None
        self.opening_thumbnail = False
        body = QWidget(self)
        box = QVBoxLayout(body)
        box.setContentsMargins(6, 6, 6, 6)
        box.setSpacing(4)
        self.find = _FindField(body)
        self.find.setObjectName('recentFind')
        self.find.setPlaceholderText('Find annotations')
        self.find.setAccessibleName('Find annotations')
        self.find.setToolTip(FIND_SCOPE)
        self.find.setAccessibleDescription(FIND_SCOPE)
        self.find.setClearButtonEnabled(True)
        self.skipped = QLabel(body)
        self.skipped.setWordWrap(True)
        self.skipped.hide()
        self._find_epoch = 0
        self._find_query = ''
        self._find_state = None
        self._find_tasks = {}
        self._find_requested = None
        self._find_pool = find_pool()
        self._finder = _Finder(self)
        self._finder.finished.connect(self._find_finished)
        self._find_timer = QTimer(self)
        self._find_timer.setSingleShot(True)
        self._find_timer.timeout.connect(self._start_find)
        tasks = self._find_tasks
        self.destroyed.connect(lambda: [cancel.set() for cancel in tasks.values()])
        self.empty = QLabel(EMPTY_TEXT, body)
        self.empty.setObjectName("recentEmpty")
        self.empty.setWordWrap(True)
        self.empty.setStyleSheet(f"color: {theme.color('time-ink').name()};")
        self.list = _ThumbList(body)
        self.list.setObjectName("recentList")
        self.list.setItemDelegate(_ThumbDelegate(self.list))
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setFlow(QListWidget.TopToBottom)
        self.list.setWrapping(False)
        self.list.setMovement(QListWidget.Static)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setIconSize(THUMB)
        self.list.setGridSize(QSize(THUMB.width() + 12, THUMB.height() + 26))
        self.list.setSpacing(2)
        self.list.setUniformItemSizes(True)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu_at)
        self.list.itemClicked.connect(self._clicked)
        self.list.itemDoubleClicked.connect(self._double_clicked)
        self.list.openRequested.connect(self._request_thumbnail)
        box.addWidget(self.find)
        # Quick capture may minimize the editor before anyone sees its
        # temporary status message. Keep the details available in Recent.
        self.expiry_details = QPushButton("Older captures kept", body)
        self.expiry_details.hide()
        self.expiry_details.clicked.connect(self._show_expiry_details)
        self.expiryWarning.connect(self._remember_expiry_warning)
        box.addWidget(self.expiry_details)
        box.addWidget(self.empty)
        box.addWidget(self.skipped)
        box.addWidget(self.list, 1)
        self.setWidget(body)
        self.setMinimumWidth(THUMB.width() + 36)
        self._filer = _Filer(self)
        self._filer.filed.connect(self._filed)
        self._filer.failed.connect(self._failed)
        self._filer.expiryWarning.connect(self.expiryWarning)
        self.visibilityChanged.connect(
            lambda shown: self.refresh() if shown else None)
        self.dockLocationChanged.connect(self._dock_location)
        self.topLevelChanged.connect(self._floating_changed)
        self.find.textChanged.connect(self.refresh)
        self.refresh()

    def _dock_location(self, area):
        if area in DOCK_EDGES:
            self.last_edge = area
            if not self.isFloating():
                self.set_direction('horizontal' if area == Qt.BottomDockWidgetArea else 'vertical')

    def _floating_changed(self, floating):
        self.setMaximumHeight(16777215)
        if floating:
            self._float_direction(self.size())
        else:
            self._dock_location(self.last_edge)

    def _float_direction(self, size):
        # ASSUMES: these are the CLIENT dimensions, before list/scrollbar layout.
        w, h = size.width(), size.height()
        if w * 5 >= h * 6:
            self.set_direction('horizontal')
        elif h * 5 >= w * 6:
            self.set_direction('vertical')

    def resizeEvent(self, event):
        if hasattr(self, 'list') and self.isFloating():
            self._float_direction(event.size())
        super().resizeEvent(event)

    def closeEvent(self, event):
        self.cancel_find()
        parent = self.parentWidget()
        if (self.isFloating() and getattr(parent, 'state_name', None) == 'editor'
                and not getattr(parent, '_quitting', False)):
            event.ignore()
            self.redockRequested.emit()
            return
        super().closeEvent(event)

    def _view_state(self):
        items = [self.list.item(i) for i in range(self.list.count())]
        stems = [Path(i.data(Qt.UserRole)).stem.casefold() for i in items]
        visible = [n for n, i in enumerate(items)
                   if self.list.visualItemRect(i).intersects(self.list.viewport().rect())]
        start = visible[0] if visible else 0
        current = self.list.currentItem()
        return (stems[start:] + stems[:start],
                Path(current.data(Qt.UserRole)).stem.casefold() if current else None,
                bool(current and current.isSelected()))

    def _restore_view(self, state):
        order, current, selected = state
        items = {Path(self.list.item(i).data(Qt.UserRole)).stem.casefold(): self.list.item(i)
                 for i in range(self.list.count())}
        if current in items:
            self.list.setCurrentItem(items[current])
            items[current].setSelected(selected)
        anchor = next((items[s] for s in order if s in items), None)
        self.list.doItemsLayout()
        if anchor is not None:
            self.list.scrollToItem(anchor, QAbstractItemView.PositionAtTop)

    def _settle_view(self, state):
        self._layout_epoch += 1
        self._reveal_timer.stop()  # the settled layout will consume the request
        epoch = self._layout_epoch
        self._restore_view(state)
        # QMainWindow assigns dock space after the flow changes. Restore once
        # more on that layout, without allowing an old resize to win a later one.
        def settled():
            if epoch == self._layout_epoch:
                self._restore_view(state)
                self._reveal_changed_document()
        QTimer.singleShot(0, self, settled)

    def _reveal_changed_document(self):
        # Only a changed picture requests this. Keep the request until a
        # capture's asynchronous filing (or Find) supplies its cell.
        if self._reveal_stem is None:
            return
        for i in range(self.list.count()):
            item = self.list.item(i)
            if (item.data(CURRENT_ROLE)
                    and Path(item.data(Qt.UserRole)).stem.casefold() == self._reveal_stem):
                cell, viewport = self.list.visualItemRect(item), self.list.viewport().rect()
                # QListWidget.EnsureVisible adds its spacing as a margin.
                # Move only the pixels needed to expose the whole cell.
                if self.direction == 'horizontal':
                    bar = self.list.horizontalScrollBar()
                    delta = min(0, cell.left()) + max(0, cell.right() - viewport.right())
                else:
                    bar = self.list.verticalScrollBar()
                    delta = min(0, cell.top()) + max(0, cell.bottom() - viewport.bottom())
                bar.setValue(bar.value() + delta)
                self._reveal_stem = None
                return

    def set_direction(self, direction):
        direction = direction if direction in ('horizontal', 'vertical') else 'vertical'
        state = self._view_state()
        changed = direction != self.direction
        self.direction = direction
        horizontal = direction == 'horizontal'
        self.list.setFlow(QListWidget.LeftToRight if horizontal else QListWidget.TopToBottom)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded if horizontal else Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff if horizontal else Qt.ScrollBarAsNeeded)
        self.list.setMinimumHeight(self.list.row_height() if horizontal and not self.isFloating() else 0)
        self.setMaximumHeight(16777215)
        self.list.updateGeometry()
        self.widget().layout().invalidate()
        if horizontal and not self.isFloating():
            self.setMaximumHeight(self.sizeHint().height())
        self.updateGeometry()
        if changed:
            self._settle_view(state)

    def set_document_path(self, path):
        """The bound scene owns this identity; list selection never does.

        Folder membership uses the store's existing per-platform road. This
        stage adds no file operation to the store or its safety machinery.
        """
        stem = Path(path).stem.casefold() if path and self.store.owns(path) else None
        changed = stem != self._bound_stem
        self._bound_stem = stem
        for i in range(self.list.count()):
            self._mark(self.list.item(i))
        if changed:
            self._reveal_stem = stem
            # Cancel an older layout restore, without re-anchoring the
            # person's current pixel position before revealing the cell.
            self._layout_epoch += 1
            self._reveal_timer.start(0)

    def _mark(self, item):
        current = self._bound_stem is not None and (
            Path(item.data(Qt.UserRole)).stem.casefold()) == self._bound_stem
        item.setData(CURRENT_ROLE, current)
        item.setData(Qt.AccessibleTextRole, ('Current, ' if current else '') + item.text())

    def is_document_path(self, path):
        return bool(path and self._bound_stem is not None and self.store.owns(path)
                    and Path(path).stem.casefold() == self._bound_stem)

    def _filed(self, path):
        self.expiry_details.hide()
        self.refresh()
        self.filingFinished.emit(path)

    def _remember_expiry_warning(self, message):
        self.expiry_details.setAccessibleDescription(message)
        self.expiry_details.show()

    def _show_expiry_details(self):
        box = QMessageBox(QMessageBox.Information, "Older captures kept", "",
                          QMessageBox.Ok, self)
        box.setTextFormat(Qt.PlainText)
        box.setText("Recent may contain more pictures than your chosen limit.")
        box.setDetailedText(self.expiry_details.accessibleDescription())
        box.exec()
        box.deleteLater()

    # -- filing ---------------------------------------------------------------
    def file_capture(self, image: QImage, wait: bool = False,
                     path: Path | None = None, *, keep: int | None = None) -> None:
        """Keep `image` in the Recent folder (at `path`, from reserve()) on a
        worker thread (at once with wait=True, for tests); the pane
        refreshes when it lands."""
        if wait:
            notices = []
            try:
                filed = self.store.file(image, path=path, keep=keep,
                                        expiry_notice=notices.append)
            except Exception as e:      # noqa: BLE001
                self._failed(str(e))
                return
            self._filed(str(filed))
            for notice in notices:
                self.expiryWarning.emit(notice)
            return
        QThreadPool.globalInstance().start(
            _FileJob(self.store, image.copy(), self._filer, path, keep))

    def _failed(self, why: str) -> None:
        self.filingFailed.emit(f"Could not keep the capture in Recent "
                               f"captures: {why}")

    # -- the list -------------------------------------------------------------
    def paths(self) -> list[str]:
        return [self.list.item(i).data(Qt.UserRole)
                for i in range(self.list.count())]

    def retheme(self) -> None:
        """The theme changed: the empty line's ink, and the thumbnails drawn
        again on the new ground."""
        self.empty.setStyleSheet(f"color: {theme.color('time-ink').name()};")
        self._thumbs = {}
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the list from the folder; a file gone from the folder is
        simply not shown."""
        was_searching = bool(self._find_query)
        state = self._view_state()
        if was_searching and self._find_state is not None:
            old_order, old_current, old_selected = self._find_state
            order, current, selected = state
            seen = set(order)
            state = (order + [s for s in old_order if s not in seen],
                     current or old_current, selected if current else old_selected)
        self.cancel_find()
        self._cancel_previews()
        self._find_query = _find_text(self.find.text().strip())
        self.skipped.hide()
        if self._find_query:
            # Do not render/load a project here: matching is metadata-only.
            self._find_state = state
            self.list.clear()
            self.empty.setText('Finding annotations…')
            self.empty.show()
            self._find_requested = self._find_epoch
            self._find_timer.start(0)       # coalesce changes in this event turn
            return
        files = self.store.files()
        message = 'Captures could not be previewed.'
        if not files:
            try:
                if not self.store.library_snapshot().captures:
                    message = EMPTY_TEXT
            except OSError:
                message = 'Recent captures could not be read.'
        self.empty.setText(message)
        self._display_files(files, state=state)
        self._find_state = None

    def _display_files(self, files, *, searching=False, state=None):
        self._cancel_previews()
        files = list(files)
        dpr = max(1.0, self.devicePixelRatioF())
        now = QDateTime.currentDateTime()
        state = self._view_state() if state is None else state
        self.list.clear()
        keep = dict(self._thumbs) if searching else {}
        small = QFont(self.list.font())
        small.setPixelSize(round(11 * theme.ui_scale()))
        try:
            directory = _root_identity(self.store.folder) if len(files) > IMMEDIATE_PREVIEWS else None
            groups = self.store._inventory()
        except OSError:
            groups = None
        for path in files:
            # Matching is metadata-only; delivered results use the same
            # preview and corrupt-base fallback as the ordinary list.
            entries = groups.get(Path(path).stem.casefold(), []) if groups is not None else []
            key = _thumb_key(path, entries=entries) if groups is not None else None
            pm = self._thumbs.get(key, QPixmap()) if key else QPixmap()
            queued = key and pm.isNull() and len(files) > IMMEDIATE_PREVIEWS
            if key and pm.isNull() and not queued:
                pm = thumbnail(path, THUMB, dpr, entries=entries)
            if not pm.isNull():
                keep[key] = pm
            elif not searching and not queued:
                continue
            item = QListWidgetItem(pm, time_label(taken_at(path), now))
            item.setData(Qt.UserRole, str(path))
            item.setData(PREVIEW_ROLE, _PreviewRevision(key))
            item.setToolTip(path.name)
            item.setForeground(theme.color("time-ink"))
            item.setFont(small)
            item.setTextAlignment(Qt.AlignHCenter)
            self.list.addItem(item)
            self._mark(item)
            if queued:
                self._preview_queue.append((path, entries, key, item, dpr, directory, searching))
        self._thumbs = keep
        self.empty.setVisible(self.list.count() == 0)
        self._settle_view(state)
        if self._preview_queue:
            self._preview_timer.start(0)

    def _cancel_previews(self):
        self._preview_timer.stop()
        self._preview_queue.clear()

    def _draw_next_preview(self):
        """One uncached decode per event turn; never carry an old tile forward.

        The discovery listing is shared. Recheck the admitted root and the
        two file revisions around the decode, without rescanning the library.
        A refresh, query or theme change cancels the outstanding queue.
        """
        if not self._preview_queue:
            return
        path, entries, key, item, dpr, directory, searching = self._preview_queue.pop(0)
        pm = QPixmap()
        try:
            if (_root_identity(self.store.folder) == directory
                    and _thumb_key(path, entries=entries) == key):
                pm = thumbnail(path, THUMB, dpr, entries=entries)
                if (_root_identity(self.store.folder) != directory
                        or _thumb_key(path, entries=entries) != key):
                    pm = QPixmap()
        except OSError:
            pass
        if not pm.isNull():
            self._thumbs[key] = pm
            item.setIcon(QIcon(pm))
            item.setData(PREVIEW_ROLE, _PreviewRevision(key))
        elif not searching:
            self.list.takeItem(self.list.row(item))
        self.empty.setVisible(self.list.count() == 0)
        if self._preview_queue:
            self._preview_timer.start(0)

    def cancel_find(self):
        self._find_epoch += 1
        self._find_timer.stop()
        self._find_requested = None
        for cancel in self._find_tasks.values():
            cancel.set()

    def shutdown_find(self, timeout=5000):
        """Bound shutdown while a cancelled reader is still inside a file."""
        self.cancel_find()
        self._cancel_previews()
        return self._find_pool.waitForDone(timeout)

    def find_pending(self):
        return (self._find_timer.isActive() or self._find_requested is not None
                or any(not c.is_set() for c in self._find_tasks.values())
                or bool(self._find_query and self._preview_queue))

    def _start_find(self):
        epoch = self._find_requested
        if epoch is None or len(self._find_tasks) >= 2:
            return
        self._find_requested = None
        cancel = self._find_tasks[epoch] = threading.Event()
        self._find_pool.start(_FindJob(self.store, self._find_query, epoch, cancel, self._finder))

    def _find_finished(self, epoch, paths, skipped, error):
        self._find_tasks.pop(epoch, None)
        if epoch == self._find_epoch and self._find_query:
            self.empty.setText(error or NO_MATCH_TEXT)
            # An autosave already refreshed its displayed tile. If matching
            # kept the same rows, keep those items and their exact scroll.
            if self.paths() != [str(path) for path in paths]:
                self._display_files(paths, searching=True, state=self._find_state)
            else:
                self.empty.setVisible(self.list.count() == 0)
            self.skipped.setText(f'{skipped} capture' + ('s' if skipped != 1 else '') + ' could not be searched.')
            self.skipped.setVisible(skipped > 0)
        self._start_find()              # only the latest pending request survives

    def refresh_one(self, path) -> None:
        """Draw one capture's thumbnail again (after an autosave of it),
        not the whole list; a capture not listed yet refreshes the list."""
        if self._find_query:
            stem = Path(path).stem.casefold()
            self._thumbs = {k: pm for k, pm in self._thumbs.items()
                            if Path(k[0]).stem.casefold() != stem}
        mine = {os.path.normcase(str(png_for(path))),
                os.path.normcase(str(editable_for(path)))}
        dpr = max(1.0, self.devicePixelRatioF())
        for i in range(self.list.count()):
            item = self.list.item(i)
            shown = Path(item.data(Qt.UserRole))
            if os.path.normcase(str(shown)) not in mine:
                continue
            try:
                entries = self.store._inventory().get(shown.stem.casefold(), [])
            except OSError:
                entries = []
            key = _thumb_key(shown, entries=entries)
            # An autosave owns this row now, including a deferred cold tile.
            self._preview_queue = [job for job in self._preview_queue if job[3] is not item]
            pm = thumbnail(shown, THUMB, dpr, entries=entries) if key else QPixmap()
            if pm.isNull():
                break
            for old in [k for k in self._thumbs if k[0] == str(shown)]:
                del self._thumbs[old]
            self._thumbs[key] = pm
            item.setIcon(QIcon(pm))
            item.setData(PREVIEW_ROLE, _PreviewRevision(key))
            if self._find_query:
                # Recheck membership without blanking or rebuilding the
                # displayed results while the worker reads the new text.
                self.cancel_find()
                self._find_state = self._view_state()
                self._find_requested = self._find_epoch
                self._find_timer.start(0)
            return
        self.refresh()

    def _clicked(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.UserRole)
        self._last_click = (path, _now_ms())
        self._request_thumbnail(path)

    def _request_thumbnail(self, path: str) -> None:
        self.opening_thumbnail = True
        try:
            self.openRequested.emit(path)
        finally:
            self.opening_thumbnail = False

    def _double_clicked(self, item: QListWidgetItem) -> None:
        """A double-click opens too; the click just before it already asked,
        so the same capture is not asked for twice in one double-click."""
        path = item.data(Qt.UserRole)
        last = self._last_click
        self._last_click = None
        if last and last[0] == path and \
                _now_ms() - last[1] <= QApplication.doubleClickInterval():
            return
        self._request_thumbnail(path)

    # -- the right-click menu -----------------------------------------------------
    def menu_for(self, item: QListWidgetItem | None) -> QMenu:
        menu = QMenu(self)
        path = item.data(Qt.UserRole) if item is not None else None
        a_open = menu.addAction("Open")
        a_save = menu.addAction("Save…")
        a_show = menu.addAction("Show in folder")
        menu.addSeparator()
        a_delete = menu.addAction("Delete")
        menu.addSeparator()
        a_clear = menu.addAction("Clear recent captures")
        a_open.setEnabled(path is not None)
        a_save.setEnabled(path is not None)
        a_delete.setEnabled(path is not None)
        snapshot = None
        try:
            snapshot = self.store.library_snapshot()
            a_clear.setEnabled(bool(snapshot.captures))
        except OSError:
            a_clear.setEnabled(False)
            a_delete.setEnabled(False)
        a_open.triggered.connect(lambda: self._request_thumbnail(path))
        a_save.triggered.connect(lambda: self.saveRequested.emit(path))
        revision = item.data(PREVIEW_ROLE) if item is not None else None
        a_delete.triggered.connect(lambda: self.delete(path, snapshot=snapshot, revision=revision))
        a_show.triggered.connect(self.show_folder)
        a_clear.triggered.connect(self.clear)
        return menu

    def _menu_at(self, pos) -> None:
        menu = self.menu_for(self.list.itemAt(pos))
        menu.exec(self.list.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def delete(self, path: str | None, *, snapshot=None, revision=None) -> None:
        """Remove the capture (its PNG and its editable) and its thumbnail;
        no question. A menu grants authority only over its admitted revision."""
        if path:
            try:
                snapshot = snapshot or self.store.library_snapshot()
                capture = next((c for c in snapshot.captures
                                if c.path.stem.casefold() == Path(path).stem.casefold()), None)
                if capture is not None and revision is not None:
                    entries = [snapshot.folder / name for name, _ in capture.entries]
                    current = _thumb_key(Path(path), entries=entries)
                    if current is not None and current != revision.key:
                        raise OSError('Capture changed since it was displayed; refresh Recent before deleting it')
                # A menu's old target never authorizes a later arrival.
                confirmed = _LibrarySnapshot(snapshot.folder, snapshot.directory,
                                             (capture,) if capture else ())
                gone = self.store.clear(confirmed)
            except OSError as e:
                gone = getattr(e, 'removed', None)
                if gone is None:
                    gone = _RemovalResult()
                    try:
                        gone.remaining_count = len(self.store.library_snapshot().captures)
                    except OSError:
                        pass
                self.filingFailed.emit('Delete could not finish. ' + gone.message() + ' ' + _one_line(e))
            else:
                self.removalNotice.emit(gone.message())
            self.deleted.emit([str(png_for(p)) for p in gone])
        self.refresh()

    def show_folder(self) -> bool:
        folder = self.store.folder
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def clear(self) -> bool:
        """Every kept capture goes, after one question."""
        try:
            snapshot = self.store.library_snapshot()
        except OSError as error:
            self.filingFailed.emit('Clear recent captures could not start: ' + _one_line(error))
            return False
        if not snapshot.captures:
            return False
        answer = QMessageBox.question(
            self, "Annotshot", clear_question(len(snapshot.captures), bool(self.find.text().strip())),
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if answer != QMessageBox.Yes:
            return False
        success = True
        try:
            gone = self.store.clear(snapshot)
        except OSError as error:
            gone = getattr(error, 'removed', _RemovalResult())
            self.filingFailed.emit('Clear recent captures could not finish. ' + gone.message() + ' ' + _one_line(error))
            success = False
        else:
            self.removalNotice.emit(gone.message())
        self.deleted.emit([str(png_for(p)) for p in gone])
        self.refresh()
        return success


def _thumb_key(path: Path, *, entries=None) -> tuple | None:
    """A thumbnail follows both revisions, including same-mtime replacements."""
    try:
        source, companion = (RecentStore(lambda: Path(path).parent).companions(path)
                             if entries is None else _companions(path, entries))
    except OSError:
        return None

    def revision(file):
        try:
            return _version(file.lstat())
        except OSError:
            return None

    png, editable = revision(source), revision(companion)
    if not png and not editable:
        return None
    return (str(path), png, editable)


def _now_ms() -> int:
    return QDateTime.currentMSecsSinceEpoch()
