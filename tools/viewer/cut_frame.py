"""
The frame of "Rand abschneiden": what lies outside of it will be cut off.

It is drawn on the page by the canvas, which also hands it the mouse. It knows
the page only as a size in millimetres. Whose frame it is, and what becomes of
it, is the business of `cutting.py`.
"""
import math

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication

from tools.theme import _TV
from tools.viewer.text_frame import HANDLE

SMALLEST = 5                    # mm, for width and height
WHOLE = (0.0, 0.0, 1.0, 1.0)
_HANDLES = [(i, j) for j in (-1, 0, 1) for i in (-1, 0, 1) if i or j]
_NEW = "new"
_MOVE = "move"


def cuts_something(box):
    """Whether a frame leaves anything out, more than a rounding error."""
    return any(abs(a - b) > .0005 for a, b in zip(box, WHOLE))


class CutFrame(QObject):
    dragged = pyqtSignal(tuple)         # the frame as it is right now
    released = pyqtSignal(object)       # the frame to keep, or None

    def __init__(self, canvas):
        super().__init__(canvas)
        self._canvas = canvas
        self.on = False
        self.box = WHOLE                # in fractions of the page as displayed
        self.size = None                # of that page in millimetres, once it is known
        self._page = None
        self._drag = None               # (part, first point, frame before, moving yet)

    def show(self, on):
        self.on, self._drag = on, None
        self._canvas._refresh_cursor()
        self._canvas.update()

    def set(self, page, box, size):
        """`page` only has to tell one page from another."""
        if self._drag is not None and (page, size) == (self._page, self.size):
            return                      # something else was brought up to date
        self._drag = None
        self._page, self.box, self.size = page, box, size
        self._canvas.update()

    # ── the mouse ────────────────────────────────────────────────────────────

    def _on_page(self, point):
        """Where a point of the canvas lies on the page, in millimetres."""
        sheet = self._canvas._sheet_rect()
        return ((point.x() - sheet.left()) / sheet.width() * self.size[0],
                (point.y() - sheet.top()) / sheet.height() * self.size[1])

    def _rect(self):
        sheet = self._canvas._sheet_rect()
        if sheet is None or sheet.isEmpty():
            return None
        x0, y0, x1, y1 = self.box
        return QRectF(QPointF(sheet.left() + x0 * sheet.width(), sheet.top() + y0 * sheet.height()),
                      QPointF(sheet.left() + x1 * sheet.width(), sheet.top() + y1 * sheet.height()))

    @staticmethod
    def _handle(rect, part):
        return QPointF(rect.center().x() + part[0] * rect.width() / 2,
                       rect.center().y() + part[1] * rect.height() / 2)

    def _part_at(self, point):
        """A handle, else the whole edge, else inside or not. While nothing is cut
        off the frame is the page itself, and a drag inside draws a new one."""
        rect = self._rect()
        if rect is None:
            return None
        for part in _HANDLES:
            away = self._handle(rect, part) - point
            if math.hypot(away.x(), away.y()) < 9:
                return part
        if not rect.adjusted(-5, -5, 5, 5).contains(point):
            return _NEW
        for part, distance in (((-1, 0), point.x() - rect.left()), ((1, 0), point.x() - rect.right()),
                               ((0, -1), point.y() - rect.top()), ((0, 1), point.y() - rect.bottom())):
            if abs(distance) < 5:
                return part
        return _MOVE if cuts_something(self.box) else _NEW

    def cursor_at(self, point):
        part = (self._drag[0] if self._drag is not None else
                self._part_at(point) if point is not None else _NEW)
        shapes = Qt.CursorShape
        if part == _MOVE:
            return shapes.SizeAllCursor
        if part is None or part == _NEW:
            return shapes.CrossCursor
        i, j = part
        if i and j:
            return shapes.SizeFDiagCursor if i == j else shapes.SizeBDiagCursor
        return shapes.SizeHorCursor if i else shapes.SizeVerCursor

    def press(self, point):
        if self.size is not None and self._canvas._sheet_rect() is not None:
            self._drag = [self._part_at(point), QPointF(point), self.box, False]

    def move(self, point):
        """Returns False if no drag is going on."""
        if self._drag is None:
            return False
        part, start, before, moving = self._drag
        if not moving:
            if (point - start).manhattanLength() < min(4, QApplication.startDragDistance()):
                return True
            self._drag[3] = True
        self.box = self._dragged_box(part, self._on_page(start), self._on_page(point), before)
        self._canvas.update()
        self.dragged.emit(self.box)
        return True

    def _dragged_box(self, part, start, now, before):
        w, h = self.size
        left, top, right, bottom = before[0] * w, before[1] * h, (1 - before[2]) * w, (1 - before[3]) * h
        dx, dy = now[0] - start[0], now[1] - start[1]

        def within(value, low, high):
            return max(low, min(high, value))

        if part == _MOVE:
            dx, dy = within(dx, -left, right), within(dy, -top, bottom)
            left, right, top, bottom = left + dx, right - dx, top + dy, bottom - dy
        elif part == _NEW:
            left, x1 = sorted((within(start[0], 0, w), within(now[0], 0, w)))
            top, y1 = sorted((within(start[1], 0, h), within(now[1], 0, h)))
            right, bottom = w - x1, h - y1
        else:
            if part[0] < 0:
                left = within(left + dx, 0, w - right - SMALLEST)
            elif part[0] > 0:
                right = within(right - dx, 0, w - left - SMALLEST)
            if part[1] < 0:
                top = within(top + dy, 0, h - bottom - SMALLEST)
            elif part[1] > 0:
                bottom = within(bottom - dy, 0, h - top - SMALLEST)
        # A cut by hand lands on whole millimetres. Finer ones can be typed.
        left, top, right, bottom = round(left), round(top), round(right), round(bottom)
        return left / w, top / h, max(left, w - right) / w, max(top, h - bottom) / h

    def release(self):
        if self._drag is None:
            return
        _part, _start, before, moved = self._drag
        self._drag = None
        if not moved:
            return
        box, self.box = self.box, before
        x0, y0, x1, y1 = box
        # A little below the limit: the numbers were rounded.
        fits = min((x1 - x0) * self.size[0], (y1 - y0) * self.size[1]) >= SMALLEST - 1
        self._canvas.update()
        self.released.emit(box if fits else None)

    # ── drawing ──────────────────────────────────────────────────────────────

    def paint(self, painter):
        rect = self._rect() if self.on else None
        if rect is None:
            return
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        outside, kept = QPainterPath(), QPainterPath()
        outside.addRect(self._canvas._sheet_rect())
        kept.addRect(rect)
        painter.fillPath(outside.subtracted(kept), QColor(0, 0, 0, 128))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        # The white one keeps the line apart from a dark picture.
        for colour, width in (("white", 4), (_TV["acc"], 2)):
            painter.setPen(QPen(QColor(colour), width))
            painter.drawRect(rect)
        painter.setPen(QPen(QColor(_TV["acc"]), 1.5))
        painter.setBrush(QColor("white"))
        side = HANDLE + 1
        for part in _HANDLES:
            at = self._handle(rect, part)
            painter.drawRect(QRectF(at.x() - side, at.y() - side, 2 * side, 2 * side))
        painter.restore()
