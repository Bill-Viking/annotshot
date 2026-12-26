"""Private, single-use exchange folders for the local assistant command.

Use the editor's directory handles, including on packaged Windows. The caller
supplies a fresh job in a local folder it controls. Never resolve user links,
replace existing results, or reopen a destination by name after a dialog.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import stat
import sys
import uuid

from .recent import _Root, _identity, _version, _rename_noreplace


def local_path(value: str) -> Path:
    if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
        raise ValueError("Use an absolute local file path.")
    path = Path(value)
    if (not path.is_absolute() or not path.name or ".." in path.parts
            or value.startswith(("//", "\\\\")) or value.endswith(("/", os.sep))):
        raise ValueError("Use an absolute local file path without parent references.")
    if os.name == "nt" and (len(path.drive) != 2 or path.drive[1] != ":"
                            or any(":" in p or p.endswith((" ", ".")) or Path(p).is_reserved()
                                   for p in path.parts[1:])):
        raise ValueError("Use a regular file on a local drive.")
    # macOS has these two system aliases. Rewrite just the known prefix.
    if sys.platform == "darwin" and path.parts[1] in ("tmp", "var"):
        path = Path("/private", *path.parts[1:])
    return path


def _directory(path: Path):
    if os.name == "nt":
        return _Root(path)  # pins and checks the entire chain
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return _Root(path, expected=_identity(os.fstat(fd)))
    finally:
        os.close(fd)


def _read(root, name, limit):
    if os.name == "nt":
        api = root.api
        handle = api.open(root.fd.raw, name)
        try:
            before = api.info(handle)
            if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
                raise ValueError("The input must be a regular file within the size limit.")
            # The Windows handle denies writes and deletion throughout the read.
            data = api.read(handle)
        finally:
            api.close(handle)
    else:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY
        if not stat.S_ISREG(root.stat(name).st_mode):
            raise ValueError("The input must be a regular file.")
        with os.fdopen(os.open(name, flags, dir_fd=root.fd), "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
                raise ValueError("The input must be a regular file within the size limit.")
            data = stream.read(before.st_size + 1)
            if _version(os.fstat(stream.fileno())) != _version(before):
                raise ValueError("The input changed during reading.")
    if len(data) != before.st_size or _version(root.stat(name)) != _version(before):
        raise ValueError("The input changed during reading.")
    root.check()
    return data


def read_bytes(path: str, limit: int) -> bytes:
    file = local_path(path)
    try:
        with _directory(file.parent) as root:
            return _read(root, file.name, limit)
    except OSError as exc:
        raise ValueError("Cannot read that local file. Check access and avoid links.") from exc


@contextmanager
def new_result(request_path: Path):
    """Reserve a fresh directory before starting any user interaction."""
    path = request_path.with_suffix(".result")
    with _directory(path.parent) as parent:
        if os.name == "nt":
            api = parent.api
            handle = api.open(parent.fd.raw, path.name, directory=True, create=True)
            try:
                with _Root(path, expected=_identity(api.info(handle))) as root:
                    yield root
            finally:
                api.close(handle)
        else:
            os.mkdir(path.name, 0o700, dir_fd=parent.fd)
            with _Root(path, expected=_identity(parent.stat(path.name))) as root:
                yield root


def publish(root, name: str, data: bytes):
    """A reader polling result.json must see either nothing or the whole file."""
    if name not in ("preview.png", "picture.annotshot", "result.json"):
        raise ValueError("Unknown output name.")
    root.check()
    temp = "." + uuid.uuid4().hex
    if os.name == "nt":
        api = root.api
        handle = api.open(root.fd.raw, temp, create=True, mutable=True, write=True)
        try:
            api.write(handle, data)
            api.rename(handle, root.fd.raw, name)
        except OSError:
            api.delete(handle)
            raise
        finally:
            api.close(handle)
    else:
        with root.temporary(temp, data) as fd:
            identity = _identity(os.fstat(fd))
            try:
                _rename_noreplace(root, temp, root, name)
            except OSError:
                root.unlink(temp, identity)
                raise
    root.check()
