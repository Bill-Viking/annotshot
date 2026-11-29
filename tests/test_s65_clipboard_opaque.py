"""s65: opaque clipboard pictures have no alpha; transparency survives."""
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QRect
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QMessageBox

from annotshot.app import make_app
from annotshot.items import RectItem
from annotshot.mainwindow import MainWindow, _is_opaque, _release_clipboard_image
from annotshot.scene import Document


@pytest.fixture
def window(qapp, white, monkeypatch):
    assert qapp.platformName() == "offscreen"
    make_app()
    monkeypatch.setattr(MainWindow, "_screen_area", lambda s: QRect(0, 0, 1920, 1080))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    w = MainWindow()
    w.set_capture_count(0)
    w._bind(Document(white))
    w.show()
    qapp.processEvents()
    QApplication.clipboard().setText("s65 initial clipboard")
    yield w
    w._auto_copy_timer.stop()
    w._autosave_timer.stop()
    w.hide()
    w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()
    QApplication.clipboard().clear()


def clipboard_picture():
    picture = QApplication.clipboard().mimeData().imageData()
    assert isinstance(picture, QImage)
    return picture


def rgb(picture):
    return picture.convertToFormat(QImage.Format_RGB32)


def mark(window):
    item = RectItem()
    item.set_geom((30, 30, 180, 90))
    window.doc.add_items([item])


def test_explicit_opaque_copy_has_no_alpha(window):
    expected = window.doc.render_image()
    assert expected.hasAlphaChannel() and _is_opaque(expected)
    window.copy_image()
    copied = clipboard_picture()
    assert not copied.hasAlphaChannel()
    assert rgb(copied) == rgb(expected)


def test_automatic_opaque_copy_stays_ours(window):
    window.copy_image()
    mark(window)
    expected = window.doc.render_image()
    assert window._copy_picture(automatic=True)
    copied = clipboard_picture()
    assert not copied.hasAlphaChannel()
    assert rgb(copied) == rgb(expected)
    assert window._clipboard_still_ours()


@pytest.mark.parametrize("automatic", (False, True))
def test_transparent_document_keeps_alpha(window, white, monkeypatch, automatic):
    base = white.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    point = (base.width() - 1, base.height() - 1)
    base.setPixelColor(*point, QColor(12, 34, 56, 0))
    # RGB32 bases and a filled canvas prevent this today; pin the clipboard guard.
    monkeypatch.setattr(window.doc, "render_image", lambda: base)
    window.copy_image()
    if automatic:
        mark(window)
        assert window._copy_picture(automatic=True)
    copied = clipboard_picture()
    assert copied.hasAlphaChannel()
    assert copied.pixelColor(*point).alpha() == 0
    assert (copied.convertToFormat(QImage.Format_RGBA8888)
            == window.doc.render_image().convertToFormat(QImage.Format_RGBA8888))
    assert window._clipboard_still_ours()


@pytest.mark.parametrize("fmt", (QImage.Format_ARGB32,
                                 QImage.Format_ARGB32_Premultiplied,
                                 QImage.Format_RGBA8888))
def test_is_opaque_reads_last_pixel_of_odd_width(fmt):
    picture = QImage(5, 3, fmt)
    picture.fill(QColor(12, 34, 56, 255))
    assert picture.hasAlphaChannel()
    assert _is_opaque(picture)
    picture.setPixelColor(4, 2, QColor(12, 34, 56, 254))
    assert not _is_opaque(picture)


def test_is_opaque_ignores_scan_line_padding():
    # A 32-bit odd-width image normally has no padding: supply extra bytes.
    data = bytearray((bytes((12, 34, 56, 255)) * 3 + bytes(4)) * 3)
    picture = QImage(data, 3, 3, 16, QImage.Format_RGBA8888)
    assert picture.bytesPerLine() == 16
    assert _is_opaque(picture)
    data[2 * 16 + 2 * 4 + 3] = 254
    assert not _is_opaque(picture)


def test_second_copy_contains_changed_pixel(window):
    window.copy_image()
    first = clipboard_picture()
    mark(window)
    expected = window.doc.render_image()
    assert expected.pixelColor(30, 30) != first.pixelColor(30, 30)
    window.copy_image()
    second = clipboard_picture()
    assert not second.hasAlphaChannel()
    assert second.pixelColor(30, 30) == expected.pixelColor(30, 30)
    assert rgb(second) == rgb(expected)


def test_release_keeps_last_opaque_copy(window):
    window.copy_image()
    mark(window)
    assert window._copy_picture(automatic=True)
    expected = clipboard_picture()
    _release_clipboard_image()
    copied = clipboard_picture()
    assert not copied.hasAlphaChannel()
    assert rgb(copied) == rgb(expected)


@pytest.mark.parametrize("alpha", (255, 254, 0))
def test_image_only_adapter_keeps_pixels_and_alpha(window, white, monkeypatch, alpha):
    base = white.convertToFormat(QImage.Format_ARGB32)
    base.setPixelColor(0, 0, QColor(12, 34, 56, alpha))
    window._bind(Document(base))
    expected = window.doc.render_image()
    if alpha != 255:
        # RGB32 bases and a filled canvas prevent this today; pin the clipboard guard.
        expected = base.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        monkeypatch.setattr(window.doc, "render_image", lambda: expected)
    copies = []

    class ImageOnly:
        def setImage(self, picture):
            copies.append(QImage(picture))

    with monkeypatch.context() as patch:
        patch.setattr(QApplication, "clipboard", staticmethod(lambda: ImageOnly()))
        assert window._copy_picture()
        assert len(copies) == 1
        assert copies[0].hasAlphaChannel() == (alpha != 255)
        if alpha != 255:
            assert copies[0].pixelColor(0, 0).alpha() == alpha
        assert (copies[0].convertToFormat(QImage.Format_RGBA8888)
                == expected.convertToFormat(QImage.Format_RGBA8888))
        assert not window._copy_picture(automatic=True)
        assert len(copies) == 1
