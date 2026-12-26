"""One local, user-approved still. Isolated windows and frozen areas never
substitute for one another. Only the reviewed image can leave this module.
"""
from __future__ import annotations

from enum import Enum, auto
from pathlib import Path
import math
import time
import unicodedata

from PySide6.QtCore import (QEvent, QEventLoop, QPointF, QRect, QRectF, QRunnable,
                            QSize, QThreadPool, QTimer, Qt, Slot)
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QLabel, QPlainTextEdit,
                               QPushButton, QRadioButton, QScrollArea,
                               QVBoxLayout, QWidget)

from . import capture, macos


TIMEOUT_SECONDS = 180


class _CaptureFailure(RuntimeError):
    """Only these operational messages can be returned to the caller."""


def _plain(text: str) -> str:
    # A request path or display name can contain line breaks and bidi controls.
    return "".join(c if unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Zl", "Zp")
                   else ascii(c)[1:-1] for c in text)


class _Prompt(QDialog):
    def __init__(self, title: str, destination: Path):
        super().__init__()
        self.setWindowTitle(f"Annotshot — {title}")
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.body = QVBoxLayout(self)
        self.action = QPushButton()
        self.destination = destination
        self.resize(560, 300)
        self._presented = False
        self._approval_delay = QTimer(self)
        self._approval_delay.setSingleShot(True)
        self._approval_delay.setTimerType(Qt.PreciseTimer)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._presented:
            self._presented = True
            self.raise_()
            self.activateWindow()
            if self._approval_delay.interval() > 0:
                self._approval_delay.start()

    def explain(self, text: str):
        label = QLabel(text)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        self.body.addWidget(label)

    def confirm(self, action: str, remaining_ms: int, *, approve_pixels: bool = False) -> bool:
        self.explain("Your assistant may send the picture to an online AI service. "
                     "If you didn’t ask for a screenshot, choose Cancel.")
        self.explain("Folder for the PNG and editable picture")
        path = QPlainTextEdit()
        path.setReadOnly(True)
        path.setAccessibleName("Destination folder")
        path.setPlainText(str(self.destination))
        path.setFixedHeight(2 * path.fontMetrics().lineSpacing() + 14)
        self.body.addWidget(path)

        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        allow = self.action
        allow.setText(action)
        buttons.addButton(allow, QDialogButtonBox.ActionRole)
        allow.setAutoDefault(False)
        if approve_pixels:
            # A second click from the picker must not approve the preview.
            allow.setEnabled(False)
            self._approval_delay.setInterval(max(1, QApplication.doubleClickInterval()))
            self._approval_delay.timeout.connect(lambda: allow.setEnabled(True))
        cancel = buttons.button(QDialogButtonBox.Cancel)
        cancel.setDefault(True)
        cancel.setFocus()
        allow.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.body.addWidget(buttons)
        # Wrapped instructions need extra rows on narrow screens.
        self.setMinimumHeight(self.body.minimumHeightForWidth(self.width()))
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(self.reject)
        if remaining_ms <= 0:
            return False
        timer.start(remaining_ms)
        try:
            return self.exec() == QDialog.Accepted
        finally:
            timer.stop()
            self._approval_delay.stop()


def _window_suggestion(request, screens):
    """Only an unambiguous external Mac window. Its pixels can be occluded."""
    if not request or not macos.IS_MAC:
        return None
    matches = [w for w in _windows()
               if w.owner == request["app"] and w.name == request["title"]]
    if len(matches) != 1:
        return None
    window = matches[0]
    displays = [s for s in screens if QRectF(s.geometry()).contains(window.rect)]
    return (displays[0], window) if len(displays) == 1 else None


def _supports_windows():
    return capture.IS_WINDOWS or (macos.IS_MAC and macos._window_library() is not None)


class _Source(Enum):
    WINDOW = auto()
    WINDOW_AREA = auto()
    DISPLAY_AREA = auto()


def _pick_screen(destination: Path, remaining_ms: int, request=None, problem=""):
    screens = tuple(QApplication.screens())
    if not screens:
        raise _CaptureFailure("No display is available.")
    prompt = _Prompt("An assistant requested a screenshot", destination)
    supported = _supports_windows()
    suggestion = _window_suggestion(request, screens) if supported and not problem else None
    if problem:
        prompt.explain(problem)
    elif request and not suggestion:
        prompt.explain("Annotshot couldn’t select the requested window. Choose what to share.")
    prompt.explain("You’ll review the picture before sharing it.")
    if macos.IS_MAC and not supported:
        prompt.explain("Window capture requires macOS 14 or later and the window reader.")
    modes = {}
    if supported:
        modes[_Source.WINDOW] = QRadioButton("Whole window")
        modes[_Source.WINDOW_AREA] = QRadioButton("Part of one window")
    modes[_Source.DISPLAY_AREA] = QRadioButton("Part of the screen")
    for button in modes.values():
        prompt.body.addWidget(button)
    next(iter(modes.values())).setChecked(True)

    choices = QComboBox()
    choices.setAccessibleName("Window or display")
    prompt.body.addWidget(choices)
    hint = QLabel()
    hint.setWordWrap(True)
    hint.setTextFormat(Qt.PlainText)
    prompt.body.addWidget(hint)
    # Keep native window records out of QVariant. A row can only refer to
    # an entry built for this mode. A missing row must never select a display.
    entries = []
    returning_to_suggestion = False

    def current():
        index = choices.currentIndex()
        if 0 <= index < len(entries):
            return entries[index]
        return None

    def update_hint():
        selection = current()
        if selection is None:
            return
        _, target, source = selection
        if source == _Source.WINDOW:
            if target is not None:
                hint.setText("Preview just this window, including parts hidden behind other windows.")
                prompt.action.setText("Continue to preview")
            else:
                hint.setText("Hover to see a window on its own. Click it to preview the entire window.")
                prompt.action.setText("Choose a window…")
        elif source == _Source.WINDOW_AREA:
            hint.setText("Drag on this window alone. Hidden parts will be visible."
                         if target is not None else
                         "Click a window, then drag on it alone. Hidden parts will be visible.")
            prompt.action.setText("Choose an area…" if target is not None else "Choose a window…")
        else:
            hint.setText("Drag on the frozen screen. Anything covering this area will be included.")
            prompt.action.setText("Choose an area…")

    def populate(checked=True):
        nonlocal returning_to_suggestion
        if not checked:
            return
        mode = next(key for key, button in modes.items() if button.isChecked())
        previous = current()
        if previous and mode == _Source.DISPLAY_AREA:
            returning_to_suggestion = previous[1] is not None
        elif (previous and previous[2] == _Source.DISPLAY_AREA
              and returning_to_suggestion and suggestion and previous[0] is suggestion[0]):
            # The screen choice temporarily hid the named window. Restore
            # it unless the person selected a different display.
            previous = None
        choices.clear()
        entries.clear()
        if suggestion and mode != _Source.DISPLAY_AREA:
            entries.append((*suggestion, mode))
            choices.addItem(_plain(suggestion[1].title))
        for index, screen in enumerate(screens, 1):
            size = screen.geometry().size()
            name = _plain(screen.name())[:48]
            label = f"Display {index}" + (f" · {name}" if name else "")
            label += f" ({size.width()} × {size.height()})"
            if mode != _Source.DISPLAY_AREA:
                if suggestion and len(screens) == 1:
                    label = "Choose another window"
                else:
                    label += " · Choose another window" if suggestion else " · Choose a window"
            entries.append((screen, None, mode))
            choices.addItem(label)
        if previous:
            # Retain a manual monitor choice across modes, or the named
            # window when switching between whole and partial window.
            for i, (screen, target, _) in enumerate(entries):
                if screen is previous[0] and (target is previous[1]
                                             or mode == _Source.DISPLAY_AREA):
                    choices.setCurrentIndex(i)
                    break
        choices.setVisible(len(entries) > 1)
        update_hint()

    for button in modes.values():
        button.toggled.connect(populate)
    choices.currentIndexChanged.connect(update_hint)
    populate()
    # Windows can keep painting the closed prompt (including the destination)
    # beyond SHOT_SETTLE_MS. Use its live handle before confirm's accept slot.
    # Asking for winId() after exec() can create a different native window.
    protected = False

    def before_close():
        nonlocal protected
        if current() and current()[2] == _Source.DISPLAY_AREA:
            protected = capture.win32.disable_window_transitions(int(prompt.winId()))

    if capture.IS_WINDOWS:
        prompt.action.clicked.connect(before_close)
    if not prompt.confirm(prompt.action.text(), remaining_ms):
        return None
    selection = current()
    if selection is None:
        return None
    if capture.IS_WINDOWS and selection[2] == _Source.DISPLAY_AREA:
        # Never use a timer as the only guard. Isolated captures don't read
        # the desktop and can still work if the compositor refuses the call.
        if not protected or prompt.isVisible() or not capture.win32.flush_compositor():
            raise _CaptureFailure("Annotshot couldn’t clear the request window. "
                                  "Try capturing a window instead.")
    return selection


def _windows():
    try:
        if capture.IS_WINDOWS:
            return capture.win32.list_windows()
        if macos.IS_MAC:
            return macos.list_windows()
    except Exception:
        pass
    return []


class _Picker(capture.CaptureOverlay):
    """Area mode never expands clicks or tiny drags to a window or display."""

    def __init__(self, grab):
        super().__init__(grab, [])
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self._area_too_small = False

    def hint(self):
        drag = "Area too small. Drag a larger area" if self._area_too_small else "Drag an area"
        return drag + " · Esc to cancel"

    def _window_at(self, local):
        return None

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self._press is None:
            return
        self._cur = event.position()
        area = QRectF(self._press, self._cur).normalized().intersected(
            self.to_local(self.grab.image.rect()))
        self._area_too_small = min(area.width(), area.height()) < capture.MIN_DRAG
        rect = QRect() if self._area_too_small else self.region()
        self._press = self._cur = None
        self.update()
        # QImage.copy(empty) copies the entire image.
        if not rect.isEmpty():
            self.picked.emit(self.grab.image.copy(rect))

    def closeEvent(self, event):
        self.picked.emit(None)
        event.accept()


_UNAVAILABLE = object()


class _WindowArea(_Picker):
    """Crop a single frozen window. No display pixels, even outside the image."""

    def __init__(self, screen, image):
        super().__init__(capture.ScreenGrab(screen, image, screen.geometry(),
                                            screen.devicePixelRatio(), image.rect()))

    def _layout(self):
        # Preserve native pixels when there is room. Reserve the top strip
        # for the hint and fit large windows without resampling the output.
        image = self.grab.image
        top = min(48, self.height() // 2)
        scale = max(self.grab.dpr, image.width() / max(1, self.width()),
                    image.height() / max(1, self.height() - top))
        origin = QPointF((self.width() - image.width() / scale) / 2,
                         (self.height() + top - image.height() / scale) / 2)
        return origin, scale

    def to_device(self, p):
        origin, scale = self._layout()
        return ((p - origin) * scale).toPoint()

    def to_local(self, rect):
        origin, scale = self._layout()
        pos = origin + QPointF(rect.topLeft()) / scale
        return QRectF(pos.x(), pos.y(), rect.width() / scale, rect.height() / scale)

    def mousePressEvent(self, event):
        if (event.button() == Qt.LeftButton
                and not self.to_local(self.grab.image.rect()).contains(event.position())):
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor("#191f26"))
            target = self.to_local(self.grab.image.rect())
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(target, self.grab.image)
            if self._dragging():
                region = self.region()
                selected = self.to_local(region)
                p.fillRect(target, capture.DIM)
                if not region.isEmpty():
                    p.drawImage(selected, self.grab.image, QRectF(region))
                    p.setPen(QPen(capture.FRAME, 2))
                    p.drawRect(selected.adjusted(1, 1, -1, -1))
                    self._draw_label(p, selected, f"{region.width()} × {region.height()}")
            self._draw_hint(p)


class _WindowTask(QRunnable):
    """The platform reader never receives a desktop image or a crop rectangle."""

    def __init__(self, number, signals):
        super().__init__()
        self.number, self.signals = number, signals

    def run(self):
        try:
            picture = (capture.win32.window_picture(self.number) if capture.IS_WINDOWS
                       else macos.isolated_window(self.number))
        except Exception:
            picture = None
        self.signals.finished.emit(picture)


class _WindowPicker(capture.CaptureOverlay):
    """Show only the window's own pixels over a dimmed, live desktop."""

    def __init__(self, screen, window):
        geo, dpr = screen.geometry(), screen.devicePixelRatio()
        phys = capture._monitors().get(
            screen.name(), QRect(geo.topLeft(), capture._scaled_rect(geo, dpr).size()))
        super().__init__(capture.ScreenGrab(screen, QImage(), geo, dpr, phys), list(_windows()))
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.PointingHandCursor)
        self._suggested = window
        self._locked = False
        self._reading = None
        self._picture = None
        self._failed = False
        self._stopped = False
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.timeout.connect(self._read)

    def _bounds(self, window):
        if capture.IS_WINDOWS:
            return self.to_local(window.rect.translated(-self.grab.phys.topLeft()))
        return window.rect.translated(-QPointF(self.geometry().topLeft()))

    def _window_at(self, local):
        return next((w for w in self.windows if self._bounds(w).contains(local)), None)

    def _current(self, w):
        s = self.grab.screen
        if (s not in QApplication.screens() or s.geometry() != self.grab.geometry
                or s.devicePixelRatio() != self.grab.dpr):
            return False
        if self._suggested is not None:
            request = {"app": w.owner, "title": w.name}
            return _window_suggestion(request, QApplication.screens()) == (s, w)
        return w in _windows()

    def _set_hover(self, local):
        if self._locked or self._stopped:
            return
        w = self._window_at(local)
        if self._hover != w:
            self._delay.stop()
            self._hover, self._picture, self._failed = w, None, False
            if w is not None:
                self._delay.start(140)
            self.update()

    def leaveEvent(self, event):
        self._set_hover(QPointF(-1e9, -1e9))

    def _read(self):
        if self._stopped or self._reading is not None or self._hover is None:
            return
        self._reading = self._hover
        if not self._current(self._hover):
            self._received(None)
            return
        signals = capture._WindowPictureSignals(QApplication.instance())
        signals.finished.connect(self._received, Qt.QueuedConnection)
        signals.finished.connect(signals.deleteLater)
        QThreadPool.globalInstance().start(_WindowTask(self._hover.hwnd, signals))

    @Slot(object)
    def _received(self, image):
        window, self._reading = self._reading, None
        if self._stopped:
            return
        if window != self._hover:
            if not self._delay.isActive():
                self._read()
            return
        self._failed = (not isinstance(image, QImage) or image.isNull()
                        or window.rect.isEmpty() or not self._current(window)
                        or abs(image.width() * window.rect.height()
                               / (image.height() * window.rect.width()) - 1) > .02)
        if not self._failed:
            self._picture = image
        self.update()
        if self._locked:
            self.picked.emit(_UNAVAILABLE if self._failed else self._picture)

    def _choose(self, window):
        self._locked = True
        self._delay.stop()
        self._hover = window
        if self._failed or not self._current(window):
            self.picked.emit(_UNAVAILABLE)
        elif self._picture is not None:
            self.picked.emit(self._picture)
        else:
            self._read()

    def show_on_screen(self):
        if self._suggested is not None:
            self._choose(self._suggested)
        elif any(self._bounds(w).intersects(QRectF(self.rect())) for w in self.windows):
            super().show_on_screen()
        else:
            self.picked.emit(_UNAVAILABLE)

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.picked.emit(None)
        elif event.button() == Qt.LeftButton:
            self._set_hover(event.position())
            self._press = event.position()

    def mouseMoveEvent(self, event):
        self._set_hover(event.position())

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self._press is None or self._locked:
            return
        start, self._press = self._press, None
        self._set_hover(event.position())
        if self._hover is not None and self._window_at(start) == self._hover:
            self._choose(self._hover)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(self.rect(), capture.DIM)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            if self._hover:
                rect = self._bounds(self._hover)
                if self._picture is not None:
                    p.fillRect(rect, Qt.white)
                    p.drawImage(rect, self._picture)
                p.setPen(QPen(capture.FRAME, 2))
                p.drawRect(rect.adjusted(1, 1, -1, -1))
                self._draw_label(p, rect, _plain(self._hover.title))
            self._draw_hint(p)

    def hint(self):
        if self._failed:
            return "Window unavailable. Click to choose again · Esc to cancel"
        return "Click a window to preview it · Esc to cancel"

    def closeEvent(self, event):
        self._stopped = True
        self._delay.stop()
        self.picked.emit(None)
        event.accept()


def _remaining(deadline: float) -> int:
    return max(0, int((deadline - time.monotonic()) * 1000))


def _check_permission():
    if macos.IS_MAC and macos.screen_capture_state() != "allowed":
        raise _CaptureFailure("Annotshot could not verify macOS Screen Recording permission "
                              "for this launch. Open Annotshot, capture the area yourself "
                              "and give the assistant the saved picture.")


def _select(screen, deadline: float, window, source: _Source):
    # Let the compositor remove the first prompt before freezing its display.
    # If the app exits the nested loop early, leave without reading the screen.
    settle = QEventLoop()
    delay = QTimer()
    delay.setSingleShot(True)
    delay.timeout.connect(settle.quit)
    delay.start(capture.SHOT_SETTLE_MS)
    settle.exec()
    if delay.isActive() or not _remaining(deadline):
        return None
    _check_permission()
    if screen not in QApplication.screens():
        raise _CaptureFailure("The selected display is no longer available.")
    if source in (_Source.WINDOW, _Source.WINDOW_AREA):
        image = _run_picker(screen, deadline, _WindowPicker(screen, window))
        if source == _Source.WINDOW or image is None or image is _UNAVAILABLE:
            return image
        if not _remaining(deadline) or screen not in QApplication.screens():
            return None
        _check_permission()
        picker = _WindowArea(screen, image)
    elif source == _Source.DISPLAY_AREA:
        grab = capture._grab_screen(screen)
        if grab.image.isNull() or grab.geometry.isEmpty():
            raise _CaptureFailure("Annotshot could not read the selected display.")
        picker = _Picker(grab)
        if picker._pix.isNull():
            raise _CaptureFailure("Annotshot could not show the selected display.")
    else:
        raise _CaptureFailure("Choose a window or display.")
    return _run_picker(screen, deadline, picker)


def _run_picker(screen, deadline, picker):
    loop = QEventLoop()
    result = []

    def finish(image=None):
        if not result:
            result.append(image)
            loop.quit()

    def removed(display):
        if display is screen:
            finish()

    app = QApplication.instance()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(finish)
    picker.picked.connect(finish)
    app.screenRemoved.connect(removed)
    try:
        timer.start(_remaining(deadline))
        picker.show_on_screen()
        if not result:
            loop.exec()
    finally:
        timer.stop()
        app.screenRemoved.disconnect(removed)
        picker.picked.disconnect(finish)
        picker.close()
    return result[0] if result else None


class _Picture(QWidget):
    """Paint the chosen pixels directly, without a second resize by a label."""

    def set_picture(self, pixmap):
        self.picture = pixmap
        ratio = pixmap.devicePixelRatio()
        self.setFixedSize(math.ceil(pixmap.width() / ratio), math.ceil(pixmap.height() / ratio))
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.drawPixmap(0, 0, self.picture)


class _Preview(QScrollArea):
    """Fit the frozen selection to the display, or show one pixel per screen pixel."""

    def __init__(self, image: QImage):
        super().__init__()
        self._original = QPixmap.fromImage(image)
        if self._original.isNull():
            raise _CaptureFailure("Annotshot could not preview this picture.")
        self._actual = False
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(100)
        self.setWidget(_Picture())
        self._refresh()

    def show_actual(self, actual: bool):
        self._actual = actual
        self._refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh()

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.DevicePixelRatioChange:
            self._refresh()
        return result

    def _refresh(self):
        ratio = self.devicePixelRatioF()
        # Measure without old scroll bars when switching back from 100%.
        area = self.maximumViewportSize()
        bounds = QSize(max(1, int(area.width() * ratio)), max(1, int(area.height() * ratio)))
        pix = QPixmap(self._original)
        if not self._actual and (pix.width() > bounds.width() or pix.height() > bounds.height()):
            pix = pix.scaled(bounds, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if pix.isNull():
            raise _CaptureFailure("Annotshot could not preview this picture.")
        pix.setDevicePixelRatio(ratio)
        self.widget().set_picture(pix)


def _approve(destination: Path, image: QImage, remaining_ms: int, *,
             source=_Source.DISPLAY_AREA) -> bool:
    prompt = _Prompt("Share this picture with your assistant?", destination)
    available = prompt.screen().availableGeometry()
    ratio = prompt.devicePixelRatioF()
    width = max(680, math.ceil(image.width() / ratio) + 48)
    height = max(450, math.ceil(image.height() / ratio) + 280)
    prompt.resize(min(width, 1240, int(available.width() * .9)),
                  min(height, 980, int(available.height() * .9)))
    warning = ("Check anything that covered your selection." if source == _Source.DISPLAY_AREA
               else "Check parts that were hidden behind other windows.")
    label = "window" if source == _Source.WINDOW else "area"
    prompt.explain(f"Review this {label} ({image.width()} × {image.height()} pixels). {warning}")
    view = _Preview(image)
    prompt.body.addWidget(view, 1)
    zoom = QCheckBox("View at 100%")
    zoom.setToolTip("Scroll to check details. Zoom changes only the preview.")
    zoom.toggled.connect(view.show_actual)
    prompt.body.addWidget(zoom)
    prompt.explain("Your assistant gets a saved copy of this picture. "
                   "Each new screenshot needs your approval.")
    return prompt.confirm("Share this picture", remaining_ms, approve_pixels=True)


def choose(destination: Path, window=None) -> QImage | None:
    """Return only an explicitly approved crop, None on refusal or timeout."""
    if not isinstance(QApplication.instance(), QApplication):
        raise RuntimeError("Assistant capture needs a desktop session.")
    if not destination.is_absolute() or _plain(str(destination)) != str(destination):
        raise RuntimeError("Choose an absolute output folder without hidden characters.")
    deadline = time.monotonic() + TIMEOUT_SECONDS
    try:
        problem = ""
        while _remaining(deadline):
            selection = _pick_screen(destination, _remaining(deadline), window, problem)
            if selection is None or not _remaining(deadline):
                return None
            screen, selected_window, source = selection
            image = _select(screen, deadline, selected_window, source)
            if image is not _UNAVAILABLE:
                break
            problem = ("Annotshot couldn’t isolate that window. "
                       "Choose another window or select Part of the screen.")
        else:
            return None
        if image is None or not _remaining(deadline):
            return None
        if image.isNull():
            raise _CaptureFailure("Annotshot could not copy the selection.")
        if not _approve(destination, image, _remaining(deadline), source=source):
            return None
        if not _remaining(deadline):
            return None
        _check_permission()
        return image
    except _CaptureFailure:
        raise
    except Exception as exc:
        raise RuntimeError("Annotshot could not complete this capture.") from exc
