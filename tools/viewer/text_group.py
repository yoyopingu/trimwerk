"""Elements of a page, selected as objects: images, drawings and text fields.

A single text field has TextFrame, which can also be typed into. What is held
here can only be moved, turned, copied and deleted, and images and drawings
resized and cropped. That needs no widget: the canvas paints it and hands it
the pointer.
"""
import math

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainterPath, QPen, QPolygonF, QTransform
from PyQt6.QtWidgets import QApplication

from tools.theme import _TV
from tools.viewer.text_frame import EDGE, HANDLE, snapped, turn_cursor, turn_handle

_SIDES = [(x, y) for y in (-1, 0, 1) for x in (-1, 0, 1) if x or y]


class FieldGroup(QObject):
    dragging = pyqtSignal()
    placed = pyqtSignal(bool)       # changed; True once the drag has ended
    refused = pyqtSignal()          # turned so that its text does not fit the page

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.clear()

    def clear(self):
        self.indices = ()
        self.boxes = []             # points on the displayed page
        self.base = QTransform()    # a single one can lie in it at an angle
        self.pictures = []          # (pixmap, box, number of the element)
        self.page = (1., 1.)
        self.reset()
        self.resizable = False
        self.texts = ()             # the outline of each text in it, on the page
        self._fits = True
        self._turn_side = None
        self.cropping = False
        self.text_shown = False     # the page has let go of the elements
        self.lingers = False        # only the pictures are left, until the page is drawn
        self._press = self._drag = None
        self.canvas.update()

    def reset(self):
        self.matrix = QTransform()  # what was done to all of them, in points
        self.own = [QTransform() for _ in self.indices]     # and before it, to each
        self.crop = None            # what is to be left of the only one, in points

    @property
    def active(self):
        return bool(self.indices)

    def moved(self):
        return self.active and self._changed()

    def _changed(self):
        return (not self.matrix.isIdentity() or self.crop is not None
                or any(not own.isIdentity() for own in self.own))

    def place(self):
        place = {"matrices": [
            [m.m11(), m.m12(), m.m21(), m.m22(), m.dx(), m.dy()]
            for m in (own * self.matrix for own in self.own)]}
        if self.crop is not None:
            crop = self.crop
            m = QTransform(crop.width(), 0, 0, crop.height(), crop.x(), crop.y()) * self.base
            place["crop"] = [m.m11(), m.m12(), m.m21(), m.m22(), m.dx(), m.dy()]
        return place

    @property
    def full(self):
        """From where the boxes are measured to the page as changed."""
        return self.base * self.matrix

    @full.setter
    def full(self, value):
        self.matrix = self.base.inverted()[0] * value

    def open(self, indices, boxes, page, resizable=False, frame=None,
             texts=None):
        """`frame`: of a single one, the matrix that puts the unit square there.
        `texts`: {number: outline} of those that are text, which may lie at an
        angle in their box."""
        self.clear()
        self.indices, self.page = tuple(indices), page
        self.boxes = [QRectF(QPointF(*box[:2]), QPointF(*box[2:])) for box in boxes]
        self.resizable, self.texts = resizable, dict(texts or {})
        if frame is not None:
            a, b, c, d, x, y = frame
            width, height = max(math.hypot(a, b), .01), max(math.hypot(c, d), .01)
            self.boxes = [QRectF(0, 0, width, height)]
            self.base = QTransform(a / width, b / width, c / height, d / height, x, y)
        self.reset()

    def finish(self):
        """Let go of the elements. Their pictures stay until the page shows them."""
        self.indices = ()
        self.lingers = True
        self._press = self._drag = None
        self.canvas.update()

    def pixels_per_point(self):
        sheet = self.canvas._sheet_rect()
        return sheet.width() / self.page[0] if sheet is not None else 1.

    def _to_canvas(self):
        sheet, scale = self.canvas._sheet_rect(), self.pixels_per_point()
        return QTransform(scale, 0, 0, scale, sheet.x(), sheet.y())

    def _around(self):
        """The box of all of them, before `full`."""
        if self.cropping:
            return QRectF(self.crop or self.boxes[0])
        shape = QRectF()
        for box, own in zip(self.boxes, self.own):
            shape = shape.united(own.mapRect(box))
        return shape

    def _outline(self, box, matrix):
        to_canvas = self._to_canvas()
        return to_canvas.map(matrix.map(QPolygonF(box)))

    def _handles(self):
        """{part: position on the canvas}. A part is the side or corner as
        (x, y) from -1 to 1, or "turn"."""
        box, total = self._around(), self.full * self._to_canvas()
        handles = {}
        if self.resizable or self.cropping:
            for x, y in _SIDES:
                if self.texts and not (x and y):
                    continue            # it would squeeze the letters
                handles[x, y] = total.map(QPointF(box.center().x() + x * box.width() / 2,
                                                  box.center().y() + y * box.height() / 2))
        if not self.cropping:
            handles["turn"] = self._turn_handle()[1]
        return handles

    def _turn_handle(self):
        # While it is dragged it stays on its side.
        return turn_handle(self._around(), self.full * self._to_canvas(), self.canvas.rect(),
                           self._turn_side if self._press is not None else None)

    def part_at(self, point):
        if not self.active or self.canvas._sheet_rect() is None:
            return None
        found = [((point - handle).manhattanLength(), str(part), part)
                 for part, handle in self._handles().items()]
        distance, _, part = min(found, default=(1000, "", None))
        return part if distance <= EDGE + 2 else None

    def contains(self, point):
        if not self.active or self.canvas._sheet_rect() is None:
            return False
        return self.part_at(point) is not None or any(
            self._outline(box, self.base * own * self.matrix).boundingRect()
            .adjusted(-EDGE, -EDGE, EDGE, EDGE).contains(point)
            for box, own in zip(self.boxes, self.own))

    def cursor_at(self, point):
        part = self.part_at(point)
        if part is None:
            return Qt.CursorShape.SizeAllCursor
        if part == "turn":
            return turn_cursor()
        out = self.full.map(QPointF(*part)) - self.full.map(QPointF())
        return (Qt.CursorShape.SizeHorCursor, Qt.CursorShape.SizeFDiagCursor,
                Qt.CursorShape.SizeVerCursor, Qt.CursorShape.SizeBDiagCursor)[
                    round(math.degrees(math.atan2(out.y(), out.x())) / 45) % 4]

    def paint(self, painter):
        if not self.active and not self.lingers:
            return
        if self.pictures and (self.text_shown or self._changed()):
            # Until the page has let go of them there are two of each.
            painter.save()
            painter.setRenderHint(painter.RenderHint.SmoothPixmapTransform)
            painter.setOpacity(1 if self.text_shown or self.lingers else .5)
            to_canvas = self._to_canvas()
            for picture, box, number in self.pictures:
                painter.setWorldTransform(self.own[number] * self.matrix * to_canvas)
                if self.crop is not None and self.lingers:
                    kept = QPainterPath()
                    kept.addPolygon(self.base.map(QPolygonF(self.crop)))
                    painter.setClipPath(kept, Qt.ClipOperation.IntersectClip)
                painter.drawPixmap(box, picture, QRectF(picture.rect()))
            painter.restore()
        if not self.active:
            return
        # What is moved shows on the page only, its handles also beside it.
        painter.setClipping(False)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(_TV["acc"]), 1.5))
        for box, own in zip(self.boxes, self.own):
            painter.drawPolygon(self._outline(box, self.base * own * self.matrix))
        if self.cropping:
            shade = QPainterPath()
            shade.addPolygon(self._outline(self.boxes[0], self.full))
            kept = QPainterPath()
            kept.addPolygon(self._outline(self._around(), self.full))
            painter.fillPath(shade.subtracted(kept), QColor(0, 0, 0, 110))
        handles = self._handles()
        painter.setPen(QPen(QColor(_TV["acc"]), 1))
        painter.setBrush(QColor("white"))
        if "turn" in handles:
            painter.drawLine(self._turn_handle()[0], handles["turn"])
            painter.drawEllipse(handles.pop("turn"), HANDLE + 1, HANDLE + 1)
        for point in handles.values():
            painter.drawRect(QRectF(point.x() - HANDLE, point.y() - HANDLE, 2 * HANDLE, 2 * HANDLE))

    # ── moving, turning and resizing ─────────────────────────────────────────

    def begin_drag(self, point):
        self._press = None
        self._turn_side = self._turn_handle()[2]
        self._press = point, self.part_at(point), self.full, self._around()
        self._drag = False

    def drag_to(self, point, straight=False):
        """`straight` keeps to a straight line, or turns in steps."""
        if self._press is None:
            return
        start, part, matrix, box = self._press
        if not self._drag:
            if (point - start).manhattanLength() < QApplication.startDragDistance():
                return
            self._drag = True
            self.dragging.emit()
        delta = (point - start) / max(self.pixels_per_point(), .01)
        if part is None:
            if self.cropping:
                return
            if straight:
                delta = QPointF(delta.x(), 0) if abs(delta.x()) > abs(delta.y()) else QPointF(0, delta.y())
            self._move(matrix, delta)
        elif part == "turn":
            centre = matrix.map(box.center())
            back = self._to_canvas().inverted()[0]
            before, now = (back.map(at) - centre for at in (start, point))
            turn = math.degrees(math.atan2(now.y(), now.x()) - math.atan2(before.y(), before.x()))
            standing = math.degrees(math.atan2(matrix.m12(), matrix.m11()))
            self._fits = self._turn(matrix, centre, snapped(standing + turn, straight) - standing)
        else:
            inside = QTransform(matrix.m11(), matrix.m12(), matrix.m21(), matrix.m22(), 0, 0)
            self._resize(matrix, box, part, inside.inverted()[0].map(delta))
        self.canvas.update()

    def _turn(self, matrix, centre, angle):
        """Returns whether the text among them has room on the page like this."""
        self.full = (matrix * QTransform.fromTranslate(-centre.x(), -centre.y())
                     * QTransform().rotate(angle) * QTransform.fromTranslate(centre.x(), centre.y()))
        return self._bring_text_back()

    def _bring_text_back(self):
        """Move all of it as far as its text sticks out of the page, or return
        False. Letters out there are not found again, and the next change would
        lose them."""
        shape = QRectF()
        for number, outline in self.texts.items():
            shape = shape.united(self.full.map(self.own[number].map(outline)).boundingRect())
        if shape.width() > self.page[0] + .01 or shape.height() > self.page[1] + .01:
            return False
        self.full = self.full * QTransform.fromTranslate(
            max(0., -shape.left()) - max(0., shape.right() - self.page[0]),
            max(0., -shape.top()) - max(0., shape.bottom() - self.page[1]))
        return True

    def _resize(self, matrix, box, part, delta):
        x, y = part
        width, height = max(box.width(), .1), max(box.height(), .1)
        across, down = width + x * delta.x(), height + y * delta.y()
        if self.cropping:
            whole = self.boxes[0]
            left = max(whole.left(), min(box.right() - 4, box.left() + delta.x())) if x < 0 else box.left()
            right = min(whole.right(), max(box.left() + 4, box.right() + delta.x())) if x > 0 else box.right()
            top = max(whole.top(), min(box.bottom() - 4, box.top() + delta.y())) if y < 0 else box.top()
            bottom = min(whole.bottom(), max(box.top() + 4, box.bottom() + delta.y())) if y > 0 else box.bottom()
            self.crop = QRectF(QPointF(left, top), QPointF(right, bottom))
            return
        if x and y:
            # A corner keeps the proportions. The nearest point on the
            # diagonal, so that either direction counts.
            by_x = by_y = ((across * width + down * height) / (width ** 2 + height ** 2))
        else:
            by_x, by_y = across / width if x else 1., down / height if y else 1.
        by_x, by_y = (max(min(1., 4 / size), by) for by, size in ((by_x, width), (by_y, height)))
        fixed = QPointF(box.center().x() - x * width / 2, box.center().y() - y * height / 2)
        if self.texts:
            by_x = by_y = min(by_x, self._room_for_text(matrix, fixed))
        self.full = (QTransform.fromTranslate(-fixed.x(), -fixed.y()) * QTransform.fromScale(by_x, by_y)
                       * QTransform.fromTranslate(fixed.x(), fixed.y()) * matrix)

    def _room_for_text(self, matrix, fixed):
        """How many times larger the text can get. Letters beyond the edge of
        the page are not found again, and the next change would lose them."""
        start, most = matrix.map(fixed), math.inf
        for number, outline in self.texts.items():
            for corner in matrix.map(self.own[number].map(outline)):
                for size, at, to in ((self.page[0], start.x(), corner.x()),
                                     (self.page[1], start.y(), corner.y())):
                    if abs(to - at) > .01:
                        most = min(most, ((size if to > at else 0) - at) / (to - at))
        return max(1., most)

    def end_drag(self):
        press, self._press = self._press, None
        moved, self._drag = self._drag, None
        if press is not None and moved:
            if self._fits:
                self.placed.emit(True)
            else:
                self.full, self._fits = press[2], True
                self.canvas.update()
                self.refused.emit()
        return bool(moved)

    def nudge(self, dx, dy):
        self.dragging.emit()
        self._move(self.full, QPointF(dx, dy))
        self.canvas.update()
        self.placed.emit(False)

    def _move(self, matrix, delta):
        # Together they stay on the page, as a single field does.
        shape = matrix.mapRect(self._around())
        values = []
        for low, high, size, value in ((shape.left(), shape.right(), self.page[0], delta.x()),
                                       (shape.top(), shape.bottom(), self.page[1], delta.y())):
            least, most = sorted((-low, size - high))
            values.append(max(least, min(most, value)))
        self.full = matrix * QTransform.fromTranslate(*values)

    # ── by command ───────────────────────────────────────────────────────────

    def turn(self, angle):
        before = self.full
        if self._turn(before, before.map(self._around().center()), angle):
            self._done()
        else:
            self.full = before
            self.refused.emit()

    def flip(self, across, down):
        centre = self.full.map(self._around().center())
        self.full = (self.full * QTransform.fromTranslate(-centre.x(), -centre.y())
                       * QTransform.fromScale(-1 if across else 1, -1 if down else 1)
                       * QTransform.fromTranslate(centre.x(), centre.y()))
        self._done()

    def align(self, side):
        """Line them up on the outermost of them, or on the middle."""
        around = self._around()
        for number, box in enumerate(self.boxes):
            x, y = 0., 0.
            if side in ("left", "right"):
                x = getattr(around, side)() - getattr(box, side)()
            elif side in ("top", "bottom"):
                y = getattr(around, side)() - getattr(box, side)()
            elif side == "center":
                x = around.center().x() - box.center().x()
            else:
                y = around.center().y() - box.center().y()
            self.own[number] = QTransform.fromTranslate(x, y)
        self._done()

    def _done(self):
        self.dragging.emit()
        self.canvas.update()
        self.placed.emit(True)
