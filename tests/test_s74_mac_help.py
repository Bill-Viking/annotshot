"""s74: PyInstaller's Mac data links, using private, unshown Qt readers."""
import os
from pathlib import Path
import shutil
import sys
import time

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QImage, QTextDocument
from PySide6.QtWidgets import QLabel, QTextBrowser, QWidget

from annotshot import __main__ as entry, help

INSTANT = 1796076000


@pytest.fixture(autouse=True)
def no_external_handlers(monkeypatch):
    monkeypatch.setattr(help, "open_url", lambda _: pytest.fail("external handler"))


@pytest.fixture
def mac_bundle(qapp, tmp_path, monkeypatch):
    contents = tmp_path / "Annotshot.app" / "Contents"
    frameworks, resources, macos = (contents / name for name in
                                    ("Frameworks", "Resources", "MacOS"))
    for folder in (frameworks, resources, macos):
        folder.mkdir(parents=True)
    exe = macos / "Annotshot"
    exe.write_bytes(b"simulated executable; never launched")
    (resources / "docs/privacy").mkdir(parents=True)
    images = "\n\n".join(f"![picture](privacy/{path.name})"
                           for path in entry.PRIVACY_IMAGES)
    (resources / entry.MANUAL).write_text("# Manual\n\n## Bundled help\n\n" + images)
    (resources / entry.PRIVACY).write_text("# Policy\n\n### Bundled privacy\n\n" + images)
    for path in entry.PRIVACY_IMAGES:
        image = QImage(50, 30, QImage.Format_RGB32)
        image.fill(Qt.red)
        assert image.save(str(resources / path), "PNG")
    (resources / help.BUILD_STAMP).write_text(f"{INSTANT}\n")
    (resources / "licenses").mkdir()
    for name in entry.LICENCE_TEXTS:
        (resources / "licenses" / name).write_text("bundled licence")
    # PyInstaller's data directories and files are reached from _MEIPASS.
    for name in ("docs", "licenses", help.BUILD_STAMP):
        (frameworks / name).symlink_to(Path("..") / "Resources" / name,
                                      target_is_directory=name != help.BUILD_STAMP)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "_MEIPASS", str(frameworks), raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    return frameworks, resources, exe


def test_mac_help_about_privacy_and_both_pngs(mac_bundle, monkeypatch):
    root, resources, _ = mac_bundle
    seen = []
    original = QTextBrowser.loadResource

    def load(browser, kind, url):
        seen.append(Path(url.toLocalFile()))
        return original(browser, kind, url)

    monkeypatch.setattr(QTextBrowser, "loadResource", load)
    expected = time.strftime("%a %d %b %Y, %H:%M", time.localtime(INSTANT))
    assert help.manual_text() == (resources / entry.MANUAL).read_text()
    assert help.build_stamp() == expected
    readers = [help.HelpWindow([]), help.PrivacyWindow()]
    about = help.AboutDialog()
    try:
        assert "Bundled help" in readers[0].browser.toPlainText()
        assert "Bundled privacy" in readers[1].browser.toPlainText()
        assert about.findChild(QLabel, "aboutBuild").text() == f"Build: {expected}"
        assert not any(w.isVisible() for w in [*readers, about])
        for reader in readers:
            for path in entry.PRIVACY_IMAGES:
                seen.clear()
                image = reader.browser.loadResource(
                    QTextDocument.ImageResource, QUrl("privacy/" + path.name))
                assert image is not None and not image.isNull()
                assert seen == [resources / path]
                assert help._local_file(QUrl.fromLocalFile(str(resources / path))) == resources / path
        assert entry._check_manual(root) > 0
        assert entry._check_privacy(root) == 2
    finally:
        for widget in [*readers, about]:
            widget.deleteLater()


def test_mac_privacy_fitter_reads_both_pngs(mac_bundle, monkeypatch):
    _, resources, _ = mac_bundle
    seen = []
    original = help.QImage

    def image(*args):
        if args:
            seen.append(args[0])
        return original(*args)

    monkeypatch.setattr(help, "QImage", image)
    reader = help.PrivacyWindow()
    try:
        assert seen == [str(resources / path) for path in entry.PRIVACY_IMAGES]
    finally:
        reader.deleteLater()


@pytest.mark.parametrize("destination", ["outside", "contents", "macos", "other-app"])
def test_mac_rejects_escaped_data(mac_bundle, tmp_path, destination):
    root, resources, exe = mac_bundle
    folders = {"outside": tmp_path / "outside",
               "contents": exe.parent.parent,
               "macos": exe.parent,
               "other-app": tmp_path / "Other.app/Contents/Resources"}
    target = folders[destination]
    target.mkdir(parents=True, exist_ok=True)
    secret = target / "secret.md"
    secret.write_text("OUTSIDE CONTENT")
    manual = resources / entry.MANUAL
    manual.unlink()
    manual.symlink_to(secret)
    assert help.manual_text() is None
    assert help._local_file(QUrl.fromLocalFile(str(secret))) is None
    with pytest.raises(RuntimeError, match="manual"):
        entry._check_manual(root)
    for path in (entry.PRIVACY, *entry.PRIVACY_IMAGES, help.BUILD_STAMP):
        asset = resources / path
        asset.unlink()
        asset.symlink_to(secret)
    assert help.build_stamp() == ""
    with pytest.raises(RuntimeError, match="privacy page"):
        entry._check_privacy(root)
    reader = help.PrivacyWindow()
    try:
        assert help.NO_PRIVACY in reader.browser.toPlainText()
        for path in entry.PRIVACY_IMAGES:
            assert reader.browser.loadResource(
                QTextDocument.ImageResource, QUrl("privacy/" + path.name)) is None
    finally:
        reader.deleteLater()


@pytest.mark.parametrize("redirect", ["resources", "frameworks", "executable", "root"])
def test_only_genuine_resources_of_this_executable(mac_bundle, tmp_path, monkeypatch, redirect):
    root, resources, exe = mac_bundle
    if redirect in ("resources", "frameworks"):
        path = resources if redirect == "resources" else root
        moved = tmp_path / (redirect + "-elsewhere")
        path.rename(moved)
        path.symlink_to(moved, target_is_directory=True)
    elif redirect == "executable":
        other = tmp_path / "Other.app/Contents/MacOS/Annotshot"
        other.parent.mkdir(parents=True)
        other.write_bytes(b"other executable")
        monkeypatch.setattr(sys, "executable", str(other))
    else:
        other = tmp_path / "arbitrary/Frameworks"
        other.mkdir(parents=True)
        (other.parent / "Resources").symlink_to(resources, target_is_directory=True)
        (other / "docs").symlink_to(resources / "docs", target_is_directory=True)
        monkeypatch.setattr(sys, "_MEIPASS", str(other))
    assert help.manual_text() is None


@pytest.mark.parametrize("platform,frozen", [("darwin", False), ("linux", True), ("win32", True)])
def test_extra_resource_root_is_only_for_frozen_macos(mac_bundle, monkeypatch, platform, frozen):
    root, _, _ = mac_bundle
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "frozen", frozen)
    assert help.manual_text(root) is None


@pytest.mark.parametrize("path", [entry.PRIVACY, *entry.PRIVACY_IMAGES])
@pytest.mark.parametrize("damage", ["escape", "unreadable"])
def test_privacy_gate_uses_reader_boundary_for_every_asset(mac_bundle, monkeypatch,
                                                        tmp_path, path, damage):
    root, resources, _ = mac_bundle
    asset = resources / path
    if damage == "escape":
        outside = tmp_path / path.name
        shutil.copyfile(asset, outside)
        asset.unlink()
        asset.symlink_to(outside)
    else:
        original = os.access
        monkeypatch.setattr(os, "access", lambda p, mode:
                            False if p == asset else original(p, mode))
    with pytest.raises(RuntimeError, match="privacy.*" + path.name.replace(".", r"\.")):
        entry._check_privacy(root)


@pytest.fixture
def isolated_check(qapp, monkeypatch):
    """Keep check()'s dispatch and data gates real; isolate unrelated work."""
    from annotshot import app, macos, mainwindow, typefaces
    monkeypatch.setattr(macos, "_window_library", lambda: object())
    monkeypatch.setattr(app, "make_app", lambda _: qapp)
    monkeypatch.setattr(mainwindow, "MainWindow", QWidget)
    monkeypatch.setattr(entry, "_check_office", lambda: None)
    monkeypatch.setattr(typefaces, "check_fonts", lambda: ["fixture font"])


def test_closing_privacy_cancels_queued_image_resize(qapp, monkeypatch):
    from PySide6.QtCore import QEvent, QSize
    from PySide6.QtGui import QResizeEvent

    dialog = help.PrivacyWindow()
    calls = []
    monkeypatch.setattr(dialog, "_fit_images", lambda: calls.append(True))
    resize = QResizeEvent(QSize(500, 300), QSize(400, 300))
    dialog.eventFilter(dialog.browser.viewport(), resize)
    qapp.processEvents()
    assert calls
    calls.clear()
    dialog.eventFilter(dialog.browser.viewport(), resize)
    dialog.deleteLater()
    qapp.sendPostedEvents(dialog, QEvent.DeferredDelete)
    qapp.processEvents()
    assert not calls


def test_check_uses_private_files_even_if_native_settings_ignore_home(qapp, monkeypatch):
    from pathlib import Path
    from PySide6.QtCore import QSettings
    from annotshot import capture, mainwindow, theme

    readers = (capture, mainwindow, theme)
    original = [m.QSettings for m in readers]
    pictures = mainwindow.DEFAULT_DIR
    seen = []

    def inspect():
        for module in readers:
            prefs = module.QSettings("Annotshot", "Annotshot")
            assert prefs.format() == QSettings.IniFormat
            assert Path(prefs.fileName()).parent == mainwindow.DEFAULT_DIR.parent
            seen.append(Path(prefs.fileName()))
            prefs.setValue("test", True)
            prefs.sync()
        assert mainwindow.DEFAULT_DIR != pictures
        return QWidget()

    monkeypatch.setattr(mainwindow, "MainWindow", inspect)
    entry._check_window()
    assert len(seen) == 3 and len(set(seen)) == 1 and not seen[0].exists()
    assert [m.QSettings for m in readers] == original
    assert mainwindow.DEFAULT_DIR == pictures


def test_frozen_check_exercises_both_readers(mac_bundle, isolated_check, monkeypatch, capsys):
    calls = []
    manual, stamp = help.manual_text, help.build_stamp

    def read_manual(root=None):
        calls.append("manual")
        return manual(root)

    def read_stamp():
        calls.append("stamp")
        return stamp()

    monkeypatch.setattr(help, "manual_text", read_manual)
    monkeypatch.setattr(help, "build_stamp", read_stamp)
    assert entry.run(["--check"]) == 0
    # The windows themselves and the independent file checks must both read
    # the bundle. About also compares the displayed line with the build time.
    assert calls.count("manual") == 2 and calls.count("stamp") == 3
    assert "FAILED" not in capsys.readouterr().out


@pytest.mark.parametrize("broken", ["Help", "Privacy", "About"])
def test_check_rejects_empty_dialog_even_with_intact_files(
        mac_bundle, isolated_check, monkeypatch, capsys, broken):
    if broken == "About":
        original = help.about_widget

        def hidden(*args, **kwargs):
            from PySide6.QtWidgets import QLabel
            widget = original(*args, **kwargs)
            widget.findChild(QLabel, "aboutBuild").hide()
            return widget

        monkeypatch.setattr(help, "about_widget", hidden)
    else:
        cls = help.HelpWindow if broken == "Help" else help.PrivacyWindow
        monkeypatch.setattr(cls, "refresh", lambda self, *args: self.browser.clear())
    assert entry.run(["--check"]) == 1
    assert "FAILED" in capsys.readouterr().out


@pytest.mark.parametrize("path", [entry.MANUAL, help.BUILD_STAMP])
@pytest.mark.parametrize("damage", ["missing", "unreadable", "empty", "invalid"])
def test_frozen_check_rejects_broken_reader(mac_bundle, isolated_check, monkeypatch,
                                          capsys, path, damage):
    _, resources, _ = mac_bundle
    asset = resources / path
    if damage == "missing":
        asset.unlink()
    elif damage == "unreadable":
        original = type(asset).read_text

        def denied(p, *args, **kwargs):
            if p == asset:
                raise PermissionError("private fixture denied")
            return original(p, *args, **kwargs)

        monkeypatch.setattr(type(asset), "read_text", denied)
    else:
        asset.write_bytes(b" \n" if damage == "empty" else b"\xff")
    assert entry.run(["--check"]) == 1
    output = capsys.readouterr().out
    assert "FAILED" in output
    expected = "manual" if path == entry.MANUAL else "build stamp"
    assert expected in output


@pytest.mark.parametrize("reader,result", [("manual_text", None), ("build_stamp", "")])
def test_check_fails_when_reader_refuses_existing_files(mac_bundle, isolated_check,
                                                     monkeypatch, capsys, reader, result):
    monkeypatch.setattr(help, reader, lambda *args: result)
    assert entry.run(["--check"]) == 1
    assert "FAILED" in capsys.readouterr().out


def test_redirected_frameworks_cannot_become_a_new_trusted_root(mac_bundle, tmp_path):
    root, _, _ = mac_bundle
    outside = tmp_path / "external"
    (outside / "docs").mkdir(parents=True)
    (outside / entry.MANUAL).write_text("Outside the app")
    root.rename(root.with_name("original-frameworks"))
    root.symlink_to(outside, target_is_directory=True)
    assert help.manual_text() is None


def test_frozen_check_rejects_missing_window_reader(mac_bundle, isolated_check, monkeypatch, capsys):
    import platform
    from annotshot import macos
    monkeypatch.setattr(macos, "IS_MAC", True)
    monkeypatch.setattr(platform, "mac_ver", lambda: ("14.0", (), "arm64"))
    monkeypatch.setattr(macos, "_window_library", lambda: None)
    assert entry.run(["--check"]) == 1
    assert "libAnnotshotWindow.dylib" in capsys.readouterr().out


def test_frozen_window_reader_requires_both_exports(mac_bundle, monkeypatch):
    import platform
    from types import SimpleNamespace
    from annotshot import macos
    monkeypatch.setattr(macos, "IS_MAC", True)
    version = ["13.6"]
    monkeypatch.setattr(platform, "mac_ver", lambda: (version[0], (), "arm64"))
    seen = []
    def load(path):
        seen.append(Path(path))
        return SimpleNamespace(window_pixels=SimpleNamespace())
    monkeypatch.setattr(macos, "_lib", load)
    assert macos._window_library() is None and not seen
    version[0] = "14.0"
    assert macos._window_library() is None
    assert seen == [mac_bundle[0] / "libAnnotshotWindow.dylib"]
