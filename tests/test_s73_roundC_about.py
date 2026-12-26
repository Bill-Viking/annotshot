"""s73 C: private spec builds and unshown readers; no external handlers."""
import os
import runpy
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QImage, QTextDocument
from PySide6.QtWidgets import QLabel, QPushButton, QTextBrowser

from annotshot import feedback, help, theme

ROOT = Path(__file__).resolve().parents[1]
STAMP = "annotshot-build.txt"
INSTANT = 1796076000


@pytest.fixture(autouse=True)
def no_external_handlers(monkeypatch):
    monkeypatch.setattr(help, "open_url", lambda _: pytest.fail("external handler"))


def spec_build(monkeypatch, work, instant, platform="linux", drop_stamp=False):
    """Execute the spec without PyInstaller. Build the native Mac library only on a Mac.

    Analysis consumes the actual datas argument and copies its stamp as a
    bundle would. Its TOC uses PyInstaller's (destination, source, kind) shape.
    """
    work.mkdir(parents=True, exist_ok=True)
    bundle = work / "bundle"
    bundle.mkdir()
    seen = {}
    hooks = types.ModuleType("PyInstaller.utils.hooks")
    hooks.collect_data_files = lambda _: []
    hooks.copy_metadata = lambda _: []
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", hooks)
    monkeypatch.setattr(time, "time", lambda: instant)
    mac_host = sys.platform == "darwin"
    monkeypatch.setattr(sys, "platform", platform)

    # This tests a timestamp on every host. A simulated Mac cannot compile
    # the native helper on Windows or Linux. Still verify the spec wires it in.
    if platform == "darwin":
        run = subprocess.run
        def build_window(command, *, check):
            assert check and command[:2] == [
                sys.executable, str(ROOT / "packaging" / "build-window.py")]
            seen["library"] = Path(command[2]) / "libAnnotshotWindow.dylib"
            if mac_host:
                result = run(command, check=check)
                assert seen["library"].stat().st_size > 0
                return result
            seen["library"].touch()
            return subprocess.CompletedProcess(command, 0)
        monkeypatch.setattr(subprocess, "run", build_window)

    def analysis(*args, **kwargs):
        if platform == "darwin":
            assert (str(seen["library"]), ".") in kwargs["binaries"]
        seen["datas"] = kwargs["datas"]
        toc = []
        for source, destination in kwargs["datas"]:
            if Path(source).name == STAMP:
                seen["stamp"] = Path(source)
                if not drop_stamp:
                    shutil.copyfile(source, bundle / STAMP)
                    toc.append((STAMP, str(source), "DATA"))
        return types.SimpleNamespace(pure=[], scripts=[], binaries=[], datas=toc)

    namespace = dict(SPECPATH=str(ROOT / "packaging"), workpath=str(work),
                     Analysis=analysis)
    namespace.update({name: lambda *a, **kw: None
                      for name in ("PYZ", "EXE", "COLLECT", "BUNDLE")})
    seen["namespace"] = runpy.run_path(str(ROOT / "packaging/annotshot.spec"),
                                       init_globals=namespace)
    return seen, bundle


@pytest.mark.parametrize("platform", ["linux", "win32", "darwin"])
def test_spec_instant_survives_install_dates(qapp, monkeypatch, tmp_path, platform):
    seen, bundle = spec_build(monkeypatch, tmp_path / "build", INSTANT, platform)
    stamps = [(Path(src), dest) for src, dest in seen["datas"]
              if Path(src).name == STAMP]
    assert len(stamps) == 1, "Analysis must receive exactly one embedded instant"
    source, destination = stamps[0]
    assert destination == "." and not source.is_relative_to(ROOT)
    assert source.read_text(encoding="ascii") == f"{INSTANT}\n"
    exe = bundle / "Annotshot.exe"
    exe.write_bytes(b"executable")
    installed = INSTANT + 86400 * 7
    for path in (exe, bundle / STAMP):
        os.utime(path, (installed, installed))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    expected = time.strftime("%a %d %b %Y, %H:%M", time.localtime(INSTANT))
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in bundle.iterdir()}
    widget = help.about_widget()
    try:
        assert help.build_stamp() == expected
        assert widget.findChild(QLabel, "aboutBuild").text() == f"Build: {expected}"
        assert before == {p.name: (p.read_bytes(), p.stat().st_mtime_ns)
                          for p in bundle.iterdir()}, "reader must never write"
    finally:
        widget.deleteLater()


def test_same_version_builds_have_private_independent_instants(monkeypatch, tmp_path):
    first, a = spec_build(monkeypatch, tmp_path / "a", INSTANT)
    second, b = spec_build(monkeypatch, tmp_path / "b", INSTANT + 120)
    assert (a / STAMP).is_file() and (b / STAMP).is_file(), "both builds need stamps"
    assert first["namespace"]["VERSION"] == second["namespace"]["VERSION"]
    assert first["stamp"] != second["stamp"]
    assert (a / STAMP).read_text() == f"{INSTANT}\n"
    assert (b / STAMP).read_text() == f"{INSTANT + 120}\n"


def test_spec_cannot_silently_drop_stamp(monkeypatch, tmp_path):
    with pytest.raises(RuntimeError, match="build.*stamp|stamp.*bundl"):
        spec_build(monkeypatch, tmp_path / "drop", INSTANT, drop_stamp=True)


def test_spec_write_failure_aborts_build(monkeypatch, tmp_path):
    original = Path.write_text

    def fail_stamp(path, *args, **kwargs):
        if path.name == STAMP:
            raise PermissionError("stamp write denied")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_stamp)
    with pytest.raises(PermissionError, match="stamp write denied"):
        spec_build(monkeypatch, tmp_path / "blocked", INSTANT)


def test_frozen_bad_stamps_omit_build_line(qapp, monkeypatch, tmp_path):
    exe = tmp_path / "program.exe"
    exe.write_bytes(b"exe")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    stamp = tmp_path / STAMP
    for damaged in (None, b"", b"not an epoch", b"nan", b"inf", b"-1",
                    b"1.25", b"999999999999999999999999", b"\xff"):
        if damaged is not None:
            stamp.write_bytes(damaged)
        assert help.build_stamp() == "", f"damaged stamp: {damaged!r}"
        widget = help.about_widget()
        assert widget.findChild(QLabel, "aboutBuild") is None
        widget.deleteLater()
    stamp.unlink()
    stamp.mkdir()  # an unreadable file on every host, even under root
    assert help.build_stamp() == ""
    stamp.rmdir()
    stamp.write_text(f"{INSTANT}\n")
    original = Path.read_text

    def denied(path, *args, **kwargs):
        if path == stamp:
            raise PermissionError("unreadable stamp")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", denied)
    assert help.build_stamp() == ""
    widget = help.about_widget()
    assert widget.findChild(QLabel, "aboutBuild") is None
    widget.deleteLater()


def bundle_documents(tmp_path, monkeypatch):
    root = tmp_path / "Bundle"
    docs = root / "docs"
    docs.mkdir(parents=True)
    outside = tmp_path / "outside.png"
    image = QImage(50, 30, QImage.Format_RGB32)
    image.fill(Qt.red)
    assert image.save(str(outside))
    inside = docs / "inside.png"
    shutil.copyfile(outside, inside)
    for name in ("USER-MANUAL.md", "PRIVACY.md"):
        (docs / name).write_text("# Reader\n\n## Body\n\n![inside](inside.png)\n")
    monkeypatch.setattr(help, "_root", lambda: root)
    return root, inside, outside


def resource_spy(monkeypatch):
    seen = []
    original = QTextBrowser.loadResource

    def load(browser, kind, url):
        seen.append(url)
        return original(browser, kind, url)

    monkeypatch.setattr(QTextBrowser, "loadResource", load)
    return seen


def test_both_readers_confine_actual_resource_loads(qapp, monkeypatch, tmp_path):
    root, inside, outside = bundle_documents(tmp_path, monkeypatch)
    seen = resource_spy(monkeypatch)
    readers = [help.HelpWindow([]), help.PrivacyWindow()]
    bad = [QUrl("../../outside.png"), QUrl.fromLocalFile(str(outside)),
           QUrl("https://example.test/picture.png"), QUrl("data:image/png;base64,eA==")]
    link = root / "docs" / "escape.png"
    link.symlink_to(outside)
    bad.append(QUrl("escape.png"))
    sibling = tmp_path / "bundle"
    sibling.mkdir(exist_ok=True)
    if not sibling.samefile(root):
        shutil.copyfile(outside, sibling / "sibling.png")
        bad.append(QUrl.fromLocalFile(str(sibling / "sibling.png")))
    try:
        for reader in readers:
            seen.clear()
            for url in bad:
                reader.browser.loadResource(QTextDocument.ImageResource, url)
            assert seen == [], "escaped resources must never reach Qt's file loader"
            result = reader.browser.loadResource(QTextDocument.ImageResource, QUrl("inside.png"))
            assert result is not None and not result.isNull()
            assert [Path(u.toLocalFile()) for u in seen] == [inside.resolve()]
    finally:
        for reader in readers:
            reader.deleteLater()


def test_network_and_windows_paths_denied_before_filesystem(qapp, monkeypatch, tmp_path):
    root, _, _ = bundle_documents(tmp_path, monkeypatch)
    reader = help.HelpWindow([])
    seen = resource_spy(monkeypatch)
    touched = []
    original = Path.resolve

    def resolve(path, *args, **kwargs):
        touched.append(str(path))
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve)
    for raw in ("file://server/share/image.png", "file://localhost/tmp/image.png",
                "//server/share/image.png", r"\\server\share\image.png",
                "https://github.com/Bill-Viking/annotshot/image.png",
                "ftp://server/image.png", "C:/outside/image.png", r"C:\outside\image.png",
                "file:////server/share/image.png", "file://user@server/share/image.png"):
        reader.browser.loadResource(QTextDocument.ImageResource, QUrl(raw))
    assert seen == [], "network and foreign drive paths cannot reach Qt's loader"
    assert touched == [], "reject network authorities before consulting the filesystem"
    reader.deleteLater()


def test_missing_or_unreadable_resource_and_root_fail_closed(qapp, monkeypatch, tmp_path):
    root, inside, _ = bundle_documents(tmp_path, monkeypatch)
    readers = [help.HelpWindow([]), help.PrivacyWindow()]
    seen = resource_spy(monkeypatch)
    try:
        for reader in readers:
            reader.browser.loadResource(QTextDocument.ImageResource, QUrl("missing.png"))
        assert seen == [], "missing file cannot reach the loader"
        original = os.access
        for denied in (root, inside):
            monkeypatch.setattr(os, "access", lambda path, mode, d=denied:
                                False if Path(path) == d else original(path, mode))
            for reader in readers:
                reader.browser.loadResource(QTextDocument.ImageResource, QUrl("inside.png"))
            assert seen == []
        monkeypatch.setattr(help, "_root", lambda: tmp_path / "missing-root")
        for reader in readers:
            reader.browser.loadResource(QTextDocument.ImageResource,
                                        QUrl.fromLocalFile(str(inside)))
        assert seen == []
    finally:
        for reader in readers:
            reader.deleteLater()


def test_privacy_fitter_uses_the_same_file_boundary(qapp, monkeypatch, tmp_path):
    root, inside, outside = bundle_documents(tmp_path, monkeypatch)
    (root / "docs" / "escape.png").symlink_to(outside)
    policy = root / "docs" / "PRIVACY.md"
    policy.write_text("# Policy\n\n" + "\n\n".join(
        f"![picture]({path})" for path in
        ("inside.png", "../../outside.png", outside.as_posix(), "escape.png",
         "file://server/share/picture.png", "https://example.test/p.png")))
    seen = []
    original = help.QImage

    def image(*args):
        if args:
            seen.append(Path(args[0]))
        return original(*args)

    monkeypatch.setattr(help, "QImage", image)
    reader = help.PrivacyWindow()
    try:
        assert seen == [inside.resolve()], "fitter must never decode an escaped image"
        seen.clear()
        reader._fit_images()
        assert seen == [inside.resolve()]
    finally:
        reader.deleteLater()


def test_direct_manual_and_policy_reads_reject_symlink_escape(qapp, monkeypatch, tmp_path):
    root, _, _ = bundle_documents(tmp_path, monkeypatch)
    secret = tmp_path / "secret.md"
    secret.write_text("PRIVATE OUTSIDE CONTENT")
    for name in ("USER-MANUAL.md", "PRIVACY.md"):
        path = root / "docs" / name
        path.unlink()
        path.symlink_to(secret)
    assert help.manual_text() is None, "direct manual read must use the bundle boundary"
    reader = help.PrivacyWindow()
    try:
        assert "PRIVATE OUTSIDE CONTENT" not in reader.browser.toPlainText()
        assert help.NO_PRIVACY in reader.browser.toPlainText()
    finally:
        reader.deleteLater()


def test_policy_direct_read_alone_rejects_escape(qapp, monkeypatch, tmp_path):
    root, _, _ = bundle_documents(tmp_path, monkeypatch)
    elsewhere = tmp_path / "policies"
    elsewhere.mkdir()
    (elsewhere / "PRIVACY.md").write_text("PRIVATE OUTSIDE CONTENT")
    shutil.rmtree(root / "docs")
    (root / "docs").symlink_to(elsewhere, target_is_directory=True)
    reader = help.PrivacyWindow()
    try:
        assert "PRIVATE OUTSIDE CONTENT" not in reader.browser.toPlainText()
        assert help.NO_PRIVACY in reader.browser.toPlainText()
    finally:
        reader.deleteLater()


def test_reader_scroll_positions_stay_independent(qapp, monkeypatch, tmp_path):
    root, _, _ = bundle_documents(tmp_path, monkeypatch)
    long_text = "# Reader\n\n" + "\n\n".join(f"## Line {i}\n\nParagraph" for i in range(150))
    for name in ("USER-MANUAL.md", "PRIVACY.md"):
        (root / "docs" / name).write_text(long_text)
    h, p = help.HelpWindow([]), help.PrivacyWindow()
    seen = resource_spy(monkeypatch)
    try:
        # The new boundary is part of this refresh contract too.
        h.browser.loadResource(QTextDocument.ImageResource, QUrl("../../outside.png"))
        assert seen == [], "refresh must retain a confined resource loader"
        for reader, position in ((h, 83), (p, 161)):
            reader.browser.resize(450, 250)
            reader.browser.document().setTextWidth(430)
            assert reader.browser.verticalScrollBar().maximum() >= position
            reader.browser.verticalScrollBar().setValue(position)
            assert reader.browser.verticalScrollBar().value() == position
        h.refresh([])
        assert h.browser.verticalScrollBar().value() == 83
        assert p.browser.verticalScrollBar().value() == 161
        p.refresh()
        p._fit_images()
        assert h.browser.verticalScrollBar().value() == 83
        assert p.browser.verticalScrollBar().value() == 161
    finally:
        h.deleteLater()
        p.deleteLater()


def test_help_click_routes_only_https_repository_once(qapp, monkeypatch, tmp_path):
    bundle_documents(tmp_path, monkeypatch)
    opened, internal, anchors = [], [], []
    monkeypatch.setattr(help, "open_url", lambda url: opened.append(url) or True)
    h = help.HelpWindow([])
    h.privacyRequested.connect(lambda: internal.append(True))
    monkeypatch.setattr(h.browser, "scrollToAnchor", anchors.append)
    denied = ["https://example.test/manual", "http://github.com/Bill-Viking/annotshot",
              "mailto:x@example.test", "file:///tmp/manual.md", "javascript:alert(1)",
              "https://github.com.evil.test/Bill-Viking/annotshot",
              "https://github.com/Bill-Viking/annotshot-other/issues",
              "https://github.com/Other/annotshot", "https://github.com/Bill-Viking",
              "https://user:pass@github.com/Bill-Viking/annotshot",
              "https://@github.com/Bill-Viking/annotshot",
              "https://github.com:444/Bill-Viking/annotshot",
              help.PROJECT_URL + "/../other", help.PROJECT_URL + "/%2e%2e/other",
              help.PROJECT_URL + "/%2e%2e%2fother", "//github.com/Bill-Viking/annotshot",
              "https://github.com/Bill-Viking/annotshot%2dother",
              "https://github.com/Bill-Viking/annotshot/..%5cother",
              "//server#privacy", "?query=1#privacy"]
    try:
        for url in denied:
            h.browser.anchorClicked.emit(QUrl(url))
        assert opened == [], "unapproved links cannot reach open_url"
        assert internal == [] and anchors == []
        allowed = [help.PROJECT_URL, help.PROJECT_URL + "/releases", help.MANUAL_URL,
                   help.PRIVACY_URL + "?near=1", help.PROJECT_URL + "/issues#new",
                   "https://GITHUB.COM:443/Bill-Viking/annotshot/issues",
                   help.PROJECT_URL + "/blob/main/../docs/USER-MANUAL.md"]
        for url in allowed:
            before = len(opened)
            h.browser.anchorClicked.emit(QUrl(url))
            assert len(opened) == before + 1
            assert opened[-1] == QUrl(url).toString()
        h.browser.anchorClicked.emit(QUrl(help.PRIVACY_URL))
        h.browser.anchorClicked.emit(QUrl("#privacy"))
        assert internal == [True] and anchors == ["privacy"]
        assert len(opened) == len(allowed)
    finally:
        h.deleteLater()


@pytest.mark.parametrize("caller", ["dialog", "settings"])
def test_about_help_and_feedback_are_equal_adjacent_rows(qapp, monkeypatch, caller):
    from annotshot.mainwindow import MainWindow
    from annotshot.settings_dialog import SettingsDialog
    calls, drafts = [], []
    monkeypatch.setattr(feedback.FeedbackBox, "open", lambda box: drafts.append(box))
    monkeypatch.setattr(feedback.platform, "system", lambda: "Windows")
    monkeypatch.setattr(feedback.platform, "release", lambda: "10")
    monkeypatch.setattr(feedback.platform, "version", lambda: "test")
    window = MainWindow() if caller == "settings" else None
    if window:
        monkeypatch.setattr(window, "_help_from", lambda parent: calls.append(parent))
        dialog = SettingsDialog(window)
        page = dialog.tabs.widget(dialog.tabs.count() - 1)
    else:
        dialog = help.AboutDialog(on_help=lambda: calls.append(dialog))
        page = dialog.about
    try:
        for look in theme.NAMES:
            theme.apply(qapp, look)
            first = page.findChild(QPushButton, "helpButton")
            second = page.findChild(QPushButton, "feedbackButton")
            notices = page.findChild(QPushButton, "noticesButton")
            layout = page.layout()
            assert layout.indexOf(first) >= 0, "Help must fill its own About row"
            assert layout.indexOf(second) == layout.indexOf(first) + 1
            licence = next(label for label in page.findChildren(QLabel)
                           if label.text() == help.LICENCE_LINE)
            assert layout.indexOf(licence) == layout.indexOf(second) + 1
            assert any(layout.itemAt(i).layout() and
                       layout.itemAt(i).layout().indexOf(notices) >= 0
                       for i in range(layout.indexOf(licence) + 1, layout.count()))
            page.resize(480, 600)
            layout.setGeometry(page.rect())
            assert first.width() == second.width()
            assert first.height() == second.height()
            assert first.styleSheet() == second.styleSheet()
            assert first.style() == second.style()
            assert first.sizePolicy() == second.sizePolicy()
            assert first.focusPolicy() == second.focusPolicy() != Qt.NoFocus
            assert first.nextInFocusChain() is second
            assert (first.text(), second.text()) == ("Help", "Send feedback…")
            assert first.accessibleName() == second.accessibleName() == ""
            assert first.toolTip() == "" and second.toolTip() == feedback.TIP
        first.click()
        assert calls == [dialog]
        second.click()
        assert len(drafts) == 1 and drafts[0].parentWidget() is dialog
        assert drafts[0].windowTitle() == "Send feedback"
        assert "Windows 10 (test)" in drafts[0].details.toPlainText()
        plain = help.about_widget()
        assert plain.findChild(QPushButton, "helpButton") is None
        plain.deleteLater()
    finally:
        dialog.deleteLater()
        if window:
            window.deleteLater()


def test_security_review_heading_is_the_reviewed_release():
    heading = (ROOT / "docs/SECURITY-REVIEW-FACTS.md").read_text(encoding="utf-8").splitlines()[0]
    assert heading == "# Annotshot 0.4.5 — security review"
