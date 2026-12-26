"""Install one local SKILL.md only against the exact revision the caller checked.

Keep all mutations relative to pinned directories. Windows denies other writers
and deletes by handle. POSIX moves the old entry into a private folder, checks
the moved inode and contents, and publishes without replacement. As with an
ordinary atomic save, an editor holding an old POSIX descriptor can still write
that obsolete inode after the last check. The private staging directory assumes
other processes running as the same user respect its private temporary names.
"""
from __future__ import annotations

from contextlib import contextmanager, ExitStack
import ctypes
import os
import stat
import uuid

from . import agent_io, recent

NAME = "SKILL.md"
MAX_BYTES = 256 * 1024
_CONFLICT = "The skill changed. Check its contents before trying again."


@contextmanager
def _folder(home, parts, create):
    parts = tuple(parts)
    if not parts or any(not isinstance(p, str) or not p or p in (".", "..")
                        or any(c in p for c in "/\\:\0") for p in parts):
        raise OSError("Invalid skill folder.")
    base = agent_io.local_path(str(home))
    path = base.joinpath(*parts)
    if recent._HOST_WINDOWS:
        # Admit the existing home before creating any missing children.
        with recent._Root(base), recent._Root(path, create=create) as root:
            yield root
        return
    with agent_io._directory(base) as home_root, ExitStack() as stack:
        fd = home_root.fd
        for name in parts:
            if create:
                try:
                    os.mkdir(name, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            stack.callback(os.close, fd)
        with recent._Root(path, expected=recent._identity(os.fstat(fd))) as root:
            yield root


def _win_bytes(api, handle):
    info = api.info(handle)
    if (not stat.S_ISREG(info.st_mode) or info.st_file_attributes & 0x400
            or info.st_size > MAX_BYTES):
        raise OSError("The skill must be a small ordinary file.")
    data = api.read(handle)
    if len(data) != info.st_size:
        raise OSError(_CONFLICT)
    return data


def read(home, parts) -> bytes | None:
    """Read a bounded regular file. Only absence returns None."""
    try:
        with _folder(home, parts, False) as root:
            if recent._HOST_WINDOWS:
                handle = root.api.open(root.fd.raw, NAME)
                try:
                    return _win_bytes(root.api, handle)
                finally:
                    root.api.close(handle)
            return agent_io._read(root, NAME, MAX_BYTES)
    except FileNotFoundError:
        return None
    except ValueError as error:
        raise OSError(str(error)) from None


def _windows(root, expected, replacement):
    api, parent = root.api, root.fd.raw
    backup = ".annotshot-old-" + uuid.uuid4().hex
    with ExitStack() as stack:
        old = None
        if expected is not None:
            old = api.open(parent, NAME, mutable=True)
            stack.callback(api.close, old)
            if _win_bytes(api, old) != expected or api.info(old).st_file_attributes & 1:
                raise OSError(_CONFLICT)
            if replacement is None:
                api.delete(old)
                return
        new = api.open(parent, ".annotshot-new-" + uuid.uuid4().hex,
                       create=True, mutable=True, write=True)
        stack.callback(api.close, new)
        try:
            api.write(new, replacement)
            if old is not None:
                api.rename(old, parent, backup)
            try:
                api.rename(new, parent, NAME)
            except OSError:
                if old is not None:
                    try:
                        api.rename(old, parent, NAME)
                    except OSError as error:
                        raise OSError(f"Previous skill retained at {root.folder / backup}.") from error
                raise
        except OSError as failure:
            try:
                api.delete(new)
            except OSError as error:
                raise OSError(f"{failure} Check temporary files in {root.folder}.") from error
            raise
        if old is not None:
            try:
                api.delete(old)
            except OSError as error:
                raise OSError(f"Previous skill retained at {root.folder / backup}.") from error


def _move(source, name, target, destination):
    # Use the same native exclusive rename as Recent. A filesystem without
    # this primitive must refuse the change. A link/unlink fallback has a
    # second race on the public name.
    if recent._native_rename(source.fd, os.fsencode(name), target.fd,
                             os.fsencode(destination), recent._RENAME_EXCLUSIVE):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(target.folder / destination))


def _verify(root, name, identity, expected):
    if (recent._identity(root.stat(name)) != identity
            or agent_io._read(root, name, MAX_BYTES) != expected
            or recent._identity(root.stat(name)) != identity):
        raise OSError(_CONFLICT)


def _require_absent(root):
    # Query the exact destination, including case aliases on macOS.
    try:
        root.stat(NAME)
    except FileNotFoundError:
        return
    raise OSError(_CONFLICT)


def _posix(root, expected, replacement):
    with ExitStack() as stack:
        if expected is not None:
            # Hold the inode through retirement so its number cannot be reused.
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY
            fd = os.open(NAME, flags, dir_fd=root.fd)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or not info.st_mode & 0o222:
                raise OSError("The skill must be an ordinary writable file.")
            original = recent._identity(info)
            _verify(root, NAME, original, expected)
        folder = ".annotshot-" + uuid.uuid4().hex
        os.mkdir(folder, 0o700, dir_fd=root.fd)
        identity = recent._identity(root.stat(folder))
        stage = stack.enter_context(recent._Root(root.folder / folder, expected=identity))
        parked = pending = False
        try:
            if replacement is not None:
                fd = stack.enter_context(stage.temporary("new", replacement))
                fresh = recent._identity(os.fstat(fd))
                pending = True
            root.check()
            if expected is not None:
                _move(root, NAME, stage, "previous")
                parked = True
                _verify(stage, "previous", original, expected)
            if pending:
                _verify(stage, "new", fresh, replacement)
                _move(stage, "new", root, NAME)
                pending = False
                _verify(root, NAME, fresh, replacement)
            else:
                _require_absent(root)
            if parked:
                _verify(stage, "previous", original, expected)
                stage.unlink("previous", original)
                parked = False
        finally:
            # A conflicting arrival keeps its name. Recovery also uses
            # exclusive rename, including if the parked entry was a link.
            try:
                if parked:
                    _move(stage, "previous", root, NAME)
                if pending:
                    _verify(stage, "new", fresh, replacement)
                    stage.unlink("new", fresh)
                if recent._identity(root.stat(folder)) != identity:
                    raise OSError(_CONFLICT)
                os.rmdir(folder, dir_fd=root.fd)
            except (OSError, ValueError) as error:
                raise OSError(f"Skill conflict. Check retained files in {stage.folder}.") from error
        root.check()


def change(home, parts, expected: bytes | None, replacement: bytes | None) -> None:
    """Compare exact bytes. None means absent on input or removal on output.

    The caller verifies the ownership marker before supplying expected.
    Leave surrounding client directories and any other files alone.
    """
    for data in (expected, replacement):
        if data is not None and (not isinstance(data, bytes) or len(data) > MAX_BYTES):
            raise OSError("Invalid or oversized skill.")
    if expected == replacement:
        if read(home, parts) != expected:
            raise OSError(_CONFLICT)
        return
    try:
        with _folder(home, parts, expected is None) as root:
            if recent._HOST_WINDOWS:
                _windows(root, expected, replacement)
            else:
                _posix(root, expected, replacement)
    except ValueError as error:
        raise OSError(str(error)) from None
