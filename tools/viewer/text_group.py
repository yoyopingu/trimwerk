"""Elements of a page, selected as objects: images, drawings and text fields.

A single text field has TextFrame, which can also be typed into. What is held
here can only be moved, scaled, copied and deleted, so it needs no widget: the
canvas paints it and hands it the pointer.
"""
from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPen
from PyQt6.QtWidgets import QApplication

from tools.theme import _TV
from tools.viewer.text_frame import EDGE, HANDLE


class FieldGroup(QObject):
    dragging = pyqtSignal()
    placed = pyqtSignal(bool)       # moved or scaled; True once the drag has ended

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.clear()

    def clear(self):
        self.indices = ()
        self.boxes = []             # points on the displayed page
        self.pictures = []          # (pixmap, box), to show while they move
        self.page = (1., 1.)
        self.shift = QPointF()      # after scaling about the page's corner
        self.scale = (1., 1.)
        self.free = False           # may be stretched, which text can not
        self.text_shown = False     # the page has let go of the texts
        self.lingers = False        # only the pictures are left, until the page is drawn
        self._press = self._drag = None
        self.canvas.update()

    @property
    def active(self):
        return bool(self.indices)

    def moved(self):
        return self.active and self._changed()

    def _changed(self):
        return not self.shift.isNull() or self.scale != (1., 1.)

    def reset(self):
        self.shift, self.scale = QPointF(), (1., 1.)

    def place(self):
        return {"shift": (self.shift.x(), self.shift.y()), "scale": self.scale}

    def open(self, indices, boxes, page, free=False):
        self.clear()
        self.free = free
        self.indices, self.page = tuple(indices), page
        self.boxes = [QRectF(QPointF(*box[:2]), QPointF(*box[2:])) for box in boxes]

    def finish(self):
        """Let go of the fields. Their pictures stay until the page shows them."""
        self.indices = ()
        self.lingers = True
        self._press = self._drag = None
        self.canvas.update()

    def pixels_per_point(self):
        sheet = self.canvas._sheet_rect()
        return sheet.width() / self.page[0] if sheet is not None else 1.

    def _placed(self, box):
        sx, sy = self.scale
        return QRectF(box.x() * sx + self.shift.x(), box.y() * sy + self.shift.y(),
                      box.width() * sx, box.height() * sy)

    def _around(self):
        shape = QRectF(self.boxes[0])
        for box in self.boxes[1:]:
            shape = shape.united(box)
        return self._placed(shape)

    def _on_canvas(self, box):
        sheet, scale = self.canvas._sheet_rect(), self.pixels_per_point()
        box = self._placed(box)
        return QRectF(sheet.x() + box.x() * scale, sheet.y() + box.y() * scale,
                      box.width() * scale, box.height() * scale)

    def _handles(self):
        """The corners of all of it together, as {(right, bottom): position}."""
        sheet, scale, box = self.canvas._sheet_rect(), self.pixels_per_point(), self._around()
        return {(right, bottom): QPointF(
            sheet.x() + (box.right() if right else box.left()) * scale + (2 if right else -2),
            sheet.y() + (box.bottom() if bottom else box.top()) * scale + (2 if bottom else -2))
            for right in (False, True) for bottom in (False, True)}

    def corner_at(self, point):
        if not self.active or self.canvas._sheet_rect() is None:
            return None
        distance, corner = min(((point - handle).manhattanLength(), corner)
                               for corner, handle in self._handles().items())
        return corner if distance <= EDGE + 2 else None

    def contains(self, point):
        return (self.active and self.canvas._sheet_rect() is not None
                and (self.corner_at(point) is not None
                     or any(self._on_canvas(box).adjusted(-EDGE, -EDGE, EDGE, EDGE).contains(point)
                            for box in self.boxes)))

    def cursor_at(self, point):
        corner = self.corner_at(point)
        if corner is None:
            return Qt.CursorShape.SizeAllCursor
        return (Qt.CursorShape.SizeFDiagCursor if corner[0] == corner[1]
                else Qt.CursorShape.SizeBDiagCursor)

    def paint(self, painter):
        if not self.active and not self.lingers:
            return
        if self.text_shown or self._changed():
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
            painter.setPen(QPen(QColor(_TV["acc"]), 1))
            painter.setBrush(QColor("white"))
            for point in self._handles().values():
                painter.drawRect(QRectF(point.x() - HANDLE, point.y() - HANDLE, 2 * HANDLE, 2 * HANDLE))

    # ── moving and scaling ───────────────────────────────────────────────────────────────

    def begin_drag(self, point):
        self._press = point, QPointF(self.shift), self.scale, self.corner_at(point), self._around()
        self._drag = False

    def drag_to(self, point, free=False):
        """`free` lets width and height change independently of each other."""
        if self._press is None:
            return
        start, shift, scale, corner, box = self._press
        if not self._drag:
            if (point - start).manhattanLength() < QApplication.startDragDistance():
                return
            self._drag = True
            self.dragging.emit()
        delta = (point - start) / max(self.pixels_per_point(), .01)
        if corner is None:
            self._move_to(shift + delta)
        else:
            self._stretch(box, shift, scale, corner, delta, free and self.free)

    def _stretch(self, box, shift, scale, corner, delta, free):
        right, bottom = corner
        width, height = max(box.width(), .1), max(box.height(), .1)
        # The opposite corner stays, and the dragged one stays on the page.
        fixed = QPointF(box.left() if right else box.right(), box.top() if bottom else box.bottom())
        room = (self.page[0] - fixed.x() if right else fixed.x(),
                self.page[1] - fixed.y() if bottom else fixed.y())
        x = (width + (delta.x() if right else -delta.x())) / width
        y = (height + (delta.y() if bottom else -delta.y())) / height
        most = max(1., room[0] / width), max(1., room[1] / height)
        least = min(1., 4 / width), min(1., 4 / height)
        if free:
            x, y = (max(low, min(high, value)) for low, high, value in zip(least, most, (x, y)))
        else:
            # The nearest point on the diagonal, so that either direction counts.
            along = (x * width ** 2 + y * height ** 2) / (width ** 2 + height ** 2)
            x = y = max(min(1., 4 / max(width, height)), min(min(most), along))
        self.scale = scale[0] * x, scale[1] * y
        self.shift = QPointF(fixed.x() + (shift.x() - fixed.x()) * x,
                             fixed.y() + (shift.y() - fixed.y()) * y)
        self.canvas.update()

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
        shape = self._around().translated(-self.shift)
        values = []
        for low, high, size, value in ((shape.left(), shape.right(), self.page[0], shift.x()),
                                       (shape.top(), shape.bottom(), self.page[1], shift.y())):
            least, most = sorted((-low, size - high))
            values.append(max(least, min(most, value)))
        self.shift = QPointF(*values)
        self.canvas.update()
