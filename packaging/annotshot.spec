# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Annotshot: onedir, windowed (no console), name Annotshot.

Build from the repository root:
    pyinstaller --noconfirm packaging/annotshot.spec
Windows/Linux -> dist/Annotshot/ ; macOS -> dist/Annotshot.app (plus dist/Annotshot/).
The PySide6 plugins (platforms incl. offscreen, imageformats, iconengines
for the SVG icons) are collected by PyInstaller's own PySide6 hooks.
"""
import os
import re
import sys
import tempfile
import time
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

ROOT = os.path.dirname(SPECPATH)            # the repository root
with open(os.path.join(ROOT, "annotshot", "__init__.py"), encoding="utf-8") as f:
    VERSION = re.search(r'__version__ = "([^"]+)"', f.read()).group(1)


def at(*parts):
    return os.path.join(ROOT, *parts)


# The app finds its icons at <bundle>/annotshot/icons and the window icon at
# <bundle>/annotshot.ico or icon.png (annotshot/app.py: ROOT = package parent).
datas = [
    (at("annotshot", "icons", "*.svg"), os.path.join("annotshot", "icons")),
    (at("annotshot.ico"), "."),
    (at("icon.png"), "."),
]
# One UTC epoch per build, never a source member or a runtime write. The
# default PyInstaller workpath is in the checkout; keep generated metadata
# outside it, using a private directory even for concurrent same-version builds.
stamp_parent = Path(workpath).resolve()
if stamp_parent.is_relative_to(Path(ROOT).resolve()):
    stamp_parent = Path(tempfile.gettempdir()).resolve()
if stamp_parent.is_relative_to(Path(ROOT).resolve()):
    raise RuntimeError("build stamp storage must be outside the checkout")
stamp_parent.mkdir(parents=True, exist_ok=True)
_stamp_dir = tempfile.TemporaryDirectory(prefix="annotshot-build-", dir=stamp_parent)
build_stamp = Path(_stamp_dir.name) / "annotshot-build.txt"
build_stamp.write_text(f"{int(time.time())}\n", encoding="ascii")
datas.append((str(build_stamp), "."))
# The Word / PowerPoint libraries open their own blank document and
# presentation (and their default XML parts) from package data files.
datas += collect_data_files("docx") + collect_data_files("pptx")

# The licence texts ride inside the app. Qt is bundled as separate libraries
# under the LGPL, which asks that its notice and licence text travel with it:
# the two GNU texts go into licenses/ (the frozen --check looks for them).
datas += [
    (at("packaging", "licenses", "LGPL-3.0.txt"), "licenses"),
    (at("packaging", "licenses", "GPL-3.0.txt"), "licenses"),
]
# The bundled pixel font (VT323, SIL Open Font License 1.1) and its licence,
# which travels with it (the frozen --check looks for both).
datas += [
    (at("annotshot", "fonts", "VT323-Regular.ttf"), os.path.join("annotshot", "fonts")),
    (at("packaging", "licenses", "OFL-VT323.txt"), "licenses"),
]
# The user manual Help shows (the frozen --check looks for it).
datas += [(at("docs", "USER-MANUAL.md"), "docs"),
          (at("docs", "PRIVACY.md"), "docs"),
          (at("docs", "privacy", "recent-menu-macos.png"), os.path.join("docs", "privacy")),
          (at("docs", "privacy", "capture-settings-windows.png"), os.path.join("docs", "privacy"))]
# The project's own licence and the third-party notices sit at the bundle's
# root when the repository has them (the public repository does; a copy
# without them builds without them).
for name in ("LICENSE", "THIRD-PARTY-NOTICES.md"):
    if os.path.isfile(at(name)):
        datas.append((at(name), "."))
# Every bundled library's own metadata folder, with the licence files it
# ships, rides along too.
for dist in ("PySide6-Essentials", "shiboken6", "python-docx", "python-pptx",
             "lxml", "pillow", "typing_extensions", "xlsxwriter"):
    datas += copy_metadata(dist)

if sys.platform == "win32":
    icon = at("annotshot.ico")
elif sys.platform == "darwin":
    try:                                    # .png -> .icns needs Pillow
        import PIL  # noqa: F401
        icon = at("icon.png")
    except ImportError:
        icon = None
else:
    icon = None                             # Linux executables carry no icon

binaries = []
if sys.platform == "darwin":
    import subprocess
    subprocess.run([sys.executable, at("packaging", "build-window.py"), _stamp_dir.name],
                   check=True)
    binaries.append((os.path.join(_stamp_dir.name, "libAnnotshotWindow.dylib"), "."))

a = Analysis(
    [at("packaging", "annotshot_entry.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=["PySide6.QtSvg"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # The app has no network code. This leaves out Qt's network module with
    # its TLS and connection plugins; without_network() drops the rest.
    excludes=["tkinter", "pytest", "PySide6.QtNetwork"],
    noarchive=False,
)
if not any(entry[0] == "annotshot-build.txt" for entry in a.datas):
    raise RuntimeError("build stamp was not bundled by Analysis")


def without_network(toc):
    """Drop Qt's network library and the two plugins that still ask for it:
    touch tables that report over the network, and a remote display."""
    drop = ("qtnetwork", "qt6network", "qtuiotouchplugin", "qvnc")
    return [entry for entry in toc
            if not any(name in entry[0].lower() for name in drop)]


a.binaries, a.datas = without_network(a.binaries), without_network(a.datas)
pyz = PYZ(a.pure)

# What Windows shows under Properties, Details, and what a deployment tool
# reads to tell one version of the program from the next.
version_file = None
if sys.platform == "win32":
    numbers = tuple(int(n) for n in VERSION.split(".")) + (0,)
    with open(at("annotshot", "help.py"), encoding="utf-8") as f:
        publisher = re.search(r'^PUBLISHER = "([^"]+)"', f.read(), re.M).group(1)
    strings = {"CompanyName": publisher, "FileDescription": "Annotshot",
               "FileVersion": VERSION, "InternalName": "Annotshot",
               "OriginalFilename": "Annotshot.exe", "ProductName": "Annotshot",
               "ProductVersion": VERSION}
    fields = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in strings.items())
    version_file = Path(_stamp_dir.name) / "version-info.txt"
    version_file.write_text(
        f"VSVersionInfo(ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}),"
        f" kids=[StringFileInfo([StringTable('040904B0', [{fields}])]),"
        " VarFileInfo([VarStruct('Translation', [1033, 1200])])])\n",
        encoding="utf-8")

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Annotshot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,                          # windowed: no console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon,
    version=str(version_file) if version_file else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Annotshot",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Annotshot.app",
        icon=icon,
        bundle_identifier="com.annotshot.Annotshot",
        info_plist={
            "NSHighResolutionCapable": True,
            "CFBundleShortVersionString": VERSION,
            # The editable file: Finder opens a .annotshot file in the app.
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "Annotshot editable file",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Owner",
                "LSItemContentTypes": ["com.annotshot.editable"],
            }],
            "UTExportedTypeDeclarations": [{
                "UTTypeIdentifier": "com.annotshot.editable",
                "UTTypeDescription": "Annotshot editable file",
                "UTTypeConformsTo": ["public.zip-archive", "public.data"],
                "UTTypeTagSpecification": {
                    "public.filename-extension": ["annotshot"]},
            }],
        },
    )
