"""Several text fields of a page, selected together as objects.

A single field has TextFrame, which can also be typed into. A group can only be
moved, copied and deleted, so it needs no widget: the canvas paints it and
hands it the pointer.
"""
from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPen
from PyQt6.QtWidgets import QApplication

from tools.theme import _TV
from tools.viewer.text_frame import EDGE


class FieldGroup(QObject):
    dragging = pyqtSignal()
    placed = pyqtSignal(bool)       # moved; True once the drag has ended

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.clear()

    def clear(self):
        self.indices = ()
        self.boxes = []             # points on the displayed page
        self.pictures = []          # (pixmap, box), to show while they move
        self.page = (1., 1.)
        self.shift = QPointF()
        self.text_shown = False     # the page has let go of the texts
        self.lingers = False        # only the pictures are left, until the page is drawn
        self._press = self._drag = None
        self.canvas.update()

    @property
    def active(self):
        return bool(self.indices)

    def moved(self):
        return self.active and not self.shift.isNull()

    def open(self, indices, boxes, page):
        self.clear()
        self.indices, self.page = tuple(indices), page
        self.boxes = [QRectF(QPointF(*box[:2]), QPointF(*box[2:])) for box in boxes]

    def finish(self):
        """Let go of the fields. Their pictures stay until the page shows them."""
        self.indices = ()
        self.lingers = True
        self._press = self._drag = None
        self.canvas.update()

    def _scale(self):
        sheet = self.canvas._sheet_rect()
        return sheet.width() / self.page[0] if sheet is not None else 1.

    def _on_canvas(self, box):
        sheet, scale = self.canvas._sheet_rect(), self._scale()
        box = box.translated(self.shift)
        return QRectF(sheet.x() + box.x() * scale, sheet.y() + box.y() * scale,
                      box.width() * scale, box.height() * scale)

    def contains(self, point):
        return (self.active and self.canvas._sheet_rect() is not None
                and any(self._on_canvas(box).adjusted(-EDGE, -EDGE, EDGE, EDGE).contains(point)
                        for box in self.boxes))

    def paint(self, painter):
        if not self.active and not self.lingers:
            return
        if self.text_shown or not self.shift.isNull():
            # Until the page has let go of the texts there are two of each.
            painter.setOpacity(1 if self.text_shown or self.lingers else .5)
            for picture, box in self.pictures:
                painter.drawPixmap(self._on_canvas(box), picture, QRectF(picture.rect()))
            painter.setOpacity(1)
        if self.active:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(_TV["acc"]), 1.5))
            for box in self.boxes:
                painter.drawRect(self._on_canvas(box).adjusted(-2, -2, 2, 2))

    # ── moving ───────────────────────────────────────────────────────────────

    def begin_drag(self, point):
        self._press, self._drag = (point, QPointF(self.shift)), False

    def drag_to(self, point):
        if self._press is None:
            return
        start, shift = self._press
        if not self._drag:
            if (point - start).manhattanLength() < QApplication.startDragDistance():
                return
            self._drag = True
            self.dragging.emit()
        self._move_to(shift + (point - start) / max(self._scale(), .01))

    def end_drag(self):
        press, self._press = self._press, None
        moved, self._drag = self._drag, None
        if press is not None and moved:
            self.placed.emit(True)
        return bool(moved)

    def nudge(self, dx, dy):
        self.dragging.emit()
        self._move_to(self.shift + QPointF(dx, dy))
        self.placed.emit(False)

    def _move_to(self, shift):
        # Together they stay on the page, as a single field does.
        shape = QRectF(self.boxes[0])
        for box in self.boxes[1:]:
            shape = shape.united(box)
        values = []
        for low, high, size, value in ((shape.left(), shape.right(), self.page[0], shift.x()),
                                       (shape.top(), shape.bottom(), self.page[1], shift.y())):
            least, most = sorted((-low, size - high))
            values.append(max(least, min(most, value)))
        self.shift = QPointF(*values)
        self.canvas.update()
