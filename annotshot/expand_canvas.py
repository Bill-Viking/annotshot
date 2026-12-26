"""Add blank space around a screenshot, without scaling the original."""
from __future__ import annotations

import math

from PySide6.QtCore import QMargins, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QGridLayout,
                               QHBoxLayout, QLabel, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from . import theme
from .scene import MAX_CANVAS_SIDE


def suggested_margins(doc):
    """Fit marks crossing an edge, without reaching for hidden old crop marks."""
    page = doc.sceneRect()
    extent = QRectF(page)
    for item in doc.annotation_items():
        box = item.canvas_bounds()
        if box.intersects(page):
            extent = extent.united(box)
    # Keep suggestions within the spin boxes even for far-off project points.
    # expanded_rect still checks the total dimensions before any allocation.
    return QMargins(*(math.ceil(min(MAX_CANVAS_SIDE, distance)) for distance in (
        page.left() - extent.left(), page.top() - extent.top(),
        extent.right() - page.right(), extent.bottom() - page.bottom())))


class CanvasPreview(QWidget):
    """Draw the scene at preview resolution. Only Apply allocates a new base."""
    moved = Signal(str, int)

    def __init__(self, doc, parent):
        super().__init__(parent)
        self.doc = doc
        self.source = doc.sceneRect()
        self.colour = QColor(Qt.white)
        self.drag = None
        self.setMouseTracking(True)
        self.setMinimumSize(320, 160)
        self.setAccessibleName("Canvas preview")

    def mapping(self):
        # A fixed origin during a drag keeps the grabbed edge under the mouse.
        if self.drag:
            return self.drag[-2:]
        scale = min((self.width() - 84) / self.source.width(),
                    (self.height() - 70) / self.source.height())
        return scale, QRectF(self.rect()).center() - self.source.center() * scale

    def page(self):
        scale, origin = self.mapping()
        return QRectF(origin + self.source.topLeft() * scale,
                      self.source.size() * scale)

    def grips(self):
        r = self.page()
        x, y = r.center().toTuple()
        return {"Top": QRectF(x - 14, r.top() - 5, 28, 10),
                "Bottom": QRectF(x - 14, r.bottom() - 5, 28, 10),
                "Left": QRectF(r.left() - 5, y - 14, 10, 28),
                "Right": QRectF(r.right() - 5, y - 14, 10, 28)}

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), theme.color("canvas"))
            p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing
                             | QPainter.SmoothPixmapTransform)
            page = self.page()
            p.fillRect(page, self.colour)
            # A crop may have left editable marks outside the old picture.
            # Draw those too, clipped to the proposed page, with handles hidden.
            previous = self.doc.rendering
            self.doc.rendering = True
            try:
                self.doc.render(p, page, self.source, Qt.IgnoreAspectRatio)
            finally:
                self.doc.rendering = previous
            scale, origin = self.mapping()
            p.setPen(QPen(theme.color("border-strong"), 1, Qt.DashLine))
            p.drawRect(QRectF(origin, self.doc.sceneRect().size() * scale))
            p.setPen(QPen(theme.color("accent"), 1.5))
            p.drawRect(page)
            p.setBrush(theme.color("handle-fill"))
            for grip in self.grips().values():
                p.drawRoundedRect(grip, 4, 4)

    def edge(self, pos):
        return next((side for side, r in self.grips().items()
                     if r.adjusted(-5, -5, 5, 5).contains(pos)), None)

    def mousePressEvent(self, event):
        side = self.edge(event.position())
        if side and event.button() == Qt.LeftButton:
            self.drag = (side, event.position(), QRectF(self.source), *self.mapping())
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not self.drag:
            side = self.edge(event.position())
            self.setCursor(Qt.SizeHorCursor if side in ("Left", "Right") else
                           Qt.SizeVerCursor if side else Qt.ArrowCursor)
            return
        side, start, source, scale, _ = self.drag
        delta = (event.position() - start) / scale
        original = self.doc.sceneRect()
        value = {"Top": -source.top() - delta.y(),
                 "Bottom": source.bottom() - original.bottom() + delta.y(),
                 "Left": -source.left() - delta.x(),
                 "Right": source.right() - original.right() + delta.x()}[side]
        self.moved.emit(side, max(0, min(MAX_CANVAS_SIDE, round(value))))

    def mouseReleaseEvent(self, event):
        if self.drag and event.button() == Qt.LeftButton:
            self.mouseMoveEvent(event)
            self.drag = None
            self.update()
        else:
            super().mouseReleaseEvent(event)


class ExpandCanvasDialog(QDialog):
    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Expand canvas")
        self.resize(680, 470)
        self.doc = doc
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        layout.addWidget(QLabel("Drag an edge handle or enter the space to add in pixels."))
        # The older-crop warning stays conservative, including stroke padding.
        if any(not doc.sceneRect().contains(item.mark_scene_bounds())
               for item in doc.annotation_items()):
            notice = QLabel("Check the preview. Marks outside the original picture may appear in the new space.")
            notice.setWordWrap(True)
            layout.addWidget(notice)
        presets = QHBoxLayout()
        layout.addLayout(presets)
        pad = min(180, max(48, round(max(doc.base.width(), doc.base.height()) / 8)))
        for title, sides in (("Above and below", ("Top", "Bottom")),
                             ("Left and right", ("Left", "Right")),
                             ("All sides", ("Left", "Top", "Right", "Bottom")),
                             ("Reset", ())):
            button = QPushButton(title)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _, edges=sides: self.preset(edges, pad))
            presets.addWidget(button)
        self.preview = CanvasPreview(doc, self)
        layout.addWidget(self.preview, 1)
        grid = QGridLayout()
        layout.addLayout(grid)
        self.fields = {}
        for column, side in enumerate(("Top", "Bottom", "Left", "Right")):
            field = QSpinBox()
            field.setRange(0, MAX_CANVAS_SIDE)
            field.setSuffix(" px")
            field.setAccessibleName(side + " margin")
            self.fields[side] = field
            label = QLabel(side)
            label.setBuddy(field)
            grid.addWidget(label, 0, column)
            grid.addWidget(field, 1, column)
            field.valueChanged.connect(self.refresh)
        self.preview.moved.connect(lambda side, value: self.fields[side].setValue(value))
        self.fill = QComboBox()
        self.fill.setAccessibleName("Margin colour")
        self.fill.addItem("White", "#ffffff")
        self.fill.addItem("Dark", "#20252b")
        self.fill.currentIndexChanged.connect(self.refresh)
        grid.addWidget(QLabel("Colour"), 0, 4)
        grid.addWidget(self.fill, 1, 4)
        bottom = QHBoxLayout()
        layout.addLayout(bottom)
        self.size_note = QLabel()
        self.size_note.setWordWrap(True)
        bottom.addWidget(self.size_note, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.apply = buttons.addButton("Expand canvas", QDialogButtonBox.AcceptRole)
        self.apply.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bottom.addWidget(buttons)
        proposal = suggested_margins(doc)
        if proposal.isNull():
            self.preset(("Top", "Bottom"), pad)
        else:
            self.fields["Left"].setValue(proposal.left())
            self.fields["Top"].setValue(proposal.top())
            self.fields["Right"].setValue(proposal.right())
            self.fields["Bottom"].setValue(proposal.bottom())
            self.refresh()

    def preset(self, sides, amount):
        for name, field in self.fields.items():
            field.setValue(amount if name in sides else 0)
        self.refresh()

    def margins(self):
        return QMargins(*(self.fields[s].value() for s in ("Left", "Top", "Right", "Bottom")))

    def refresh(self):
        margins = self.margins()
        try:
            rect = self.doc.expanded_rect(margins)
        except ValueError as error:
            self.size_note.setText(str(error))
            self.apply.setEnabled(False)
            return
        self.preview.source = QRectF(rect)
        self.preview.colour = QColor(self.fill.currentData())
        self.preview.update()
        self.size_note.setText(f"{rect.width()} × {rect.height()} px")
        self.apply.setEnabled(not margins.isNull())
