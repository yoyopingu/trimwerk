"""Edit a text field where it stands on the page.

The page underneath is shown without the field's text. This widget draws that
text in the same place, size and turn, with a frame to move it by, handles
to resize it and one to turn it. Resizing lets the text wrap anew and never
changes the size of the letters. It knows screen pixels and points; which PDF
is behind it is the page view's business.
"""
import math
import re

from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAbstractTextDocumentLayout, QColor, QCursor, QFontMetricsF, QKeySequence, QPainter, QPainterPath, QPalette,
    QPen, QPixmap, QPolygonF, QTextCursor, QTextFormat, QTextOption,
    QTransform,
)
from PyQt6.QtWidgets import QApplication, QGraphicsScene, QGraphicsTextItem, QGraphicsView

from tools.theme import _TV
from tools.viewer.viewport import plain_control

SOFT_BREAK = QTextFormat.Property.UserProperty.value + 20    # on the line after it
EDGE = 8            # pixels around the text that take hold of the frame
HANDLE = 4
CORNERS = "topLeft", "topRight", "bottomLeft", "bottomRight"
_SLANTS = {"left": 0, "right": 0, "top": 90, "bottom": 90, "topLeft": 45, "bottomRight": 45,
           "topRight": -45, "bottomLeft": -45}
_KEYS = QKeySequence.StandardKey
_EDIT_KEYS = (_KEYS.Copy, _KEYS.Cut, _KEYS.Paste, _KEYS.SelectAll, _KEYS.Undo, _KEYS.Redo,
              _KEYS.Bold, _KEYS.Italic, _KEYS.Delete, _KEYS.Backspace)
ARROWS = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
           Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}

STEM = 22           # pixels from the frame to the handle that turns it


def snapped(angle, steps):
    """An angle, held at the upright ones, or in `steps` of 15 degrees."""
    nearest = round(angle / 15) * 15 if steps else round(angle / 90) * 90
    return nearest if steps or abs(angle - nearest) < 3 else angle


def turn_handle(box, to_canvas, view, side=None):
    """(Where its line starts, the handle that turns a box, its side).

    Above the box, or where the view has room for it: a box at the top of the
    page would otherwise have it out of reach. Inside if all sides are taken.
    """
    centre, room = to_canvas.map(box.center()), QRectF(view).adjusted(6, 6, -6, -6)
    first = None
    for place in [side] if side else [(*at, reach) for reach in (STEM, -STEM)
                                      for at in ((0, -1), (0, 1), (1, 0), (-1, 0))]:
        x, y, reach = place
        foot = to_canvas.map(QPointF(box.center().x() + x * box.width() / 2,
                                     box.center().y() + y * box.height() / 2))
        away = foot - centre
        knob = foot + away * (reach / (math.hypot(away.x(), away.y()) or 1.))
        first = first or (foot, knob, place)
        if room.contains(knob):
            return foot, knob, place
    return first


def turn_cursor():
    pixmap = QPixmap(22, 22)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for colour, width in (("white", 4), ("black", 1.8)):
        painter.setPen(QPen(QColor(colour), width))
        painter.drawArc(QRectF(4, 4, 14, 14), 60 * 16, 270 * 16)
        painter.drawPolyline(QPolygonF([QPointF(10, 1), QPointF(15, 5), QPointF(10, 9)]))
    painter.end()
    return QCursor(pixmap, 11, 11)


class _Text(QGraphicsTextItem):
    """Qt's text control, painted like the page: no palette colours on text."""

    caret = True

    def paint(self, painter, option, widget=None):
        frame = self.scene().views()[0]
        document, cursor = self.document(), self.textCursor()
        if frame.editing and cursor.hasSelection():
            colour = QColor(_TV["acc"])
            colour.setAlpha(80)
            painter.fillPath(self._selection(cursor), colour)
        document.documentLayout().draw(painter, QAbstractTextDocumentLayout.PaintContext())
        if frame.editing and self.caret and not frame.isReadOnly() and frame.hasFocus():
            line, x, y = self._line_at(cursor.position())
            if line is not None:
                ink = cursor.charFormat().foreground()
                pen = QPen(ink.color() if ink.style() != Qt.BrushStyle.NoBrush else QColor("black"), 1.5)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.drawLine(QPointF(x, y), QPointF(x, y + line.ascent() + line.descent()))

    def _line_at(self, position):
        block = self.document().findBlock(position)
        layout = block.layout()
        line = layout.lineForTextPosition(position - block.position())
        if not line.isValid():
            return None, 0, 0
        x, _ = line.cursorToX(position - block.position())
        origin = self.document().documentLayout().blockBoundingRect(block).topLeft()
        return line, origin.x() + x, origin.y() + line.y()

    def _selection(self, cursor):
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)
        block = self.document().findBlock(cursor.selectionStart())
        while block.isValid() and block.position() < cursor.selectionEnd():
            layout = block.layout()
            origin = self.document().documentLayout().blockBoundingRect(block).topLeft()
            for i in range(layout.lineCount()):
                line = layout.lineAt(i)
                start = max(cursor.selectionStart() - block.position(), line.textStart())
                end = min(cursor.selectionEnd() - block.position(),
                          line.textStart() + line.textLength())
                if start < end:
                    x0, x1 = sorted((line.cursorToX(start)[0], line.cursorToX(end)[0]))
                    path.addRect(QRectF(origin.x() + x0, origin.y() + line.y(),
                                        x1 - x0, line.ascent() + line.descent()))
            block = block.next()
        return path


class TextFrame(QGraphicsView):
    """An open text field: `editing` with a caret, or selected as an object."""

    textChanged = pyqtSignal()
    typed = pyqtSignal()            # by the operator, as opposed to loaded or undone
    cursorChanged = pyqtSignal()
    placed = pyqtSignal(bool)       # moved or resized; True once the drag has ended
    dragging = pyqtSignal()
    refused = pyqtSignal()          # turned so that it does not fit the page
    released = pyqtSignal()         # the frame was clicked: hold the field as an object
    command = pyqtSignal(str)
    menu = pyqtSignal(object)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.setObjectName("pageTextInput")
        self.setStyleSheet("QGraphicsView#pageTextInput{background:transparent;border:0;}")
        self.viewport().setAutoFillBackground(False)
        self.setFrameShape(self.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                            | QPainter.RenderHint.SmoothPixmapTransform)
        self.setViewportUpdateMode(self.ViewportUpdateMode.FullViewportUpdate)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setScene(QGraphicsScene(self))
        self.item = _Text()
        self.item.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.item.setAcceptDrops(False)
        self.item.document().setDocumentMargin(0)
        # Never within a word. The PDF is laid out the same way.
        self.item.document().setDefaultTextOption(QTextOption())
        self.setAcceptDrops(False)
        palette = QPalette(self.palette())
        palette.setColor(QPalette.ColorRole.Text, QColor("black"))
        self.scene().setPalette(palette)
        self.scene().addItem(self.item)
        self.item.document().contentsChanged.connect(self._contents_changed)
        self._blink = QTimer(self)
        self._blink.setInterval(max(200, QApplication.cursorFlashTime() // 2) or 500)
        self._blink.timeout.connect(self._toggle_caret)
        self._read_only = False
        self._reset()
        self.hide()

    def _reset(self):
        self.editing = False
        self.text_shown = False     # the page has let go of the text
        self.picture = None         # the field exactly as printed, for moving it
        self.picture_box = QRectF()
        self.origin = QPointF()     # points on the displayed page
        self.angle = 0.
        self.width = self.height = self.wrap = 1.
        self.baseline = None
        self.rtl = False
        self.page = (1., 1.)
        self.shift = QPointF()
        self.start_angle = 0.
        self.set_width = None       # chosen with a handle
        self.set_height = None      # the same, though the text can need more
        self.fixed = False          # the field already has a width of its own
        self.units = getattr(self, "units", 1.)
        self._press = self._drag = None
        self._fits = True

    # ── the document ─────────────────────────────────────────────────────────

    def document(self): return self.item.document()
    def textCursor(self): return self.item.textCursor()
    def isReadOnly(self): return self._read_only
    def toPlainText(self): return self.item.toPlainText()

    def setTextCursor(self, cursor):
        self.item.setTextCursor(cursor)
        self._cursor_moved()

    def setReadOnly(self, enabled):
        self._read_only = enabled
        self.item.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse if enabled
            else Qt.TextInteractionFlag.TextEditorInteraction)

    def selectAll(self):
        cursor = self.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        self.setTextCursor(cursor)

    def setPlainText(self, text):
        cursor = self.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        self._insert(text, cursor)

    def currentCharFormat(self):
        return self.textCursor().charFormat()

    def mergeCurrentCharFormat(self, fmt):
        cursor = self.textCursor()
        cursor.mergeCharFormat(fmt)
        self.setTextCursor(cursor)

    def undo(self): self.document().undo()
    def redo(self): self.document().redo()

    def _insert(self, text, cursor=None):
        # Only the characters. Formatting from elsewhere names fonts and sizes
        # the panel does not know about.
        cursor = cursor or self.textCursor()
        fmt = cursor.charFormat()
        if cursor.hasSelection():
            first = QTextCursor(self.document())
            first.setPosition(cursor.selectionStart() + 1)
            fmt = first.charFormat()
        cursor.insertText(text.replace("\r\n", "\n").replace("\r", "\n"), fmt)
        self.setTextCursor(cursor)

    def _contents_changed(self):
        self.place()
        self.textChanged.emit()

    def _cursor_moved(self):
        self.item.caret = True
        self._blink.start()
        self.item.update()
        self.cursorChanged.emit()

    def _toggle_caret(self):
        self.item.caret = not self.item.caret
        self.item.update()

    # ── geometry ─────────────────────────────────────────────────────────────

    def open(self, frame, page, units, fixed=False):
        """Stand on a field. `units` is how many document units make a point."""
        self._reset()
        self.page = page
        self.units = units
        self.origin, self.angle = QPointF(*frame["origin"]), frame["angle"]
        self.start_angle = self.angle
        self.width, self.height = frame["width"], frame["height"]
        self.fixed = fixed
        self.wrap = self.width * (1 if fixed else 1.05)
        self.item.setTextWidth(self.wrap * units)
        self.document().documentLayout().setProperty("cursorWidth", 0)
        self.show()
        self.raise_()
        self.place()

    def set_layout(self, layout):
        origin = QPointF(*layout["origin"])
        if self.set_width is not None:
            self.shift += self.origin - origin      # resized before the page had answered
        else:
            self.wrap = layout["width"]
        self.origin, self.baseline, self.rtl = origin, layout["baseline"], layout["rtl"]
        self.item.setTextWidth(self.wrap * self.units)
        self.place()

    def finish(self):
        """Stop taking input. The text stays until the page shows it itself."""
        self._blink.stop()
        self.editing = False
        self._press = self._drag = None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.viewport().update()

    def close_field(self):
        self._blink.stop()
        self._reset()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.hide()

    def set_editing(self, enabled):
        self.editing = enabled
        if enabled:
            self.item.setFocus()
            self._cursor_moved()
        else:
            self._blink.stop()
            cursor = self.textCursor()
            cursor.clearSelection()
            self.item.setTextCursor(cursor)
        self.setFocus()
        self.place()

    def pixels_per_point(self):
        sheet = self.canvas._sheet_rect()
        return sheet.width() / self.page[0] if sheet is not None else 1.

    def _sheet_transform(self):
        sheet, scale = self.canvas._sheet_rect(), self.pixels_per_point()
        return QTransform(scale, 0, 0, scale, sheet.x(), sheet.y())

    def _to_canvas(self):
        """From points along the text, starting at the field, to the canvas."""
        sheet = self.canvas._sheet_rect()
        if sheet is None:
            return QTransform()
        scale = sheet.width() / self.page[0]
        at = (self.origin + self.shift) * scale
        return (QTransform().translate(sheet.x() + at.x(), sheet.y() + at.y())
                .rotate(self.angle).scale(scale, scale))

    def box(self):
        """The frame, in points along the text."""
        if self.set_width is not None or self.fixed:
            width = self.wrap
        elif self.editing or self.baseline is not None:
            width = min(self.wrap, max(self.width, self._text_width()))
        else:
            width = self.width
        height = self.height
        if self.set_width is not None:
            height = max(self.set_height or 0, self._text_height())
        elif self.editing:
            height = max(self.height, self._text_height())
        # The frame lies around the lines, wherever they stand in the column.
        align = self.document().begin().blockFormat().alignment() & Qt.AlignmentFlag.AlignHorizontal_Mask
        spare = self.wrap - width if self.baseline is not None else 0
        left = (spare if self.rtl or align == Qt.AlignmentFlag.AlignRight else
                spare / 2 if align == Qt.AlignmentFlag.AlignHCenter else 0)
        return QRectF(left, 0, width, height)

    def _text_height(self):
        return self._text_top() + self.document().size().height() / self.units

    def fix_width(self, least=0.):
        """Keep the frame as wide as it is now, whatever happens to the text."""
        if self.set_width is not None:
            return
        box = self.box()
        # Another program's lines can come out a little wider than they were.
        width = box.width() if self.fixed else max(least, box.width() * 1.005 + 1)
        self.shift += QTransform().rotate(self.angle).map(QPointF(box.left(), 0))
        if self.fixed:
            self.set_height = box.height()
        self.set_width = self.wrap = width
        self.item.setTextWidth(width * self.units)

    def _text_width(self):
        return self.document().idealWidth() / self.units

    def _longest_word(self):
        """How narrow the frame can get. Qt also breaks lines within what has no
        spaces, such as an address. The PDF is written without such breaks."""
        widest, block = 4., self.document().begin()
        while block.isValid():
            width = margin = max(0., block.blockFormat().leftMargin()) / self.units
            it = block.begin()
            while not it.atEnd():
                metrics = QFontMetricsF(it.fragment().charFormat().font())
                for number, part in enumerate(re.split(r"\s", it.fragment().text())):
                    width = (margin if number else width) + metrics.horizontalAdvance(part) / self.units
                    widest = max(widest, width * 1.005 + .5)
                it += 1
            block = block.next()
        return widest

    def _text_top(self):
        """Put the first line on the baseline it has in the PDF."""
        if self.baseline is None:
            return 0.
        layout = self.document().begin().layout()
        if not layout.lineCount():
            return 0.
        line = layout.lineAt(0)
        return self.baseline - (line.y() + line.ascent()) / self.units

    def place(self):
        if not self.isVisible() or self.canvas._sheet_rect() is None:
            return
        to_canvas = self._to_canvas()
        unit = 1 / self.units
        self.item.setTransform(QTransform.fromScale(unit, unit)
                               * QTransform.fromTranslate(0, self._text_top()) * to_canvas)
        area = to_canvas.mapRect(self.box())
        if self.picture is not None:
            area = area.united(self._picture_transform().mapRect(self.picture_box))
        turn = self._handles()["turn"]
        area = area.united(QRectF(turn, turn).adjusted(-1, -1, 1, 1))
        area = area.adjusted(-EDGE - 3, -EDGE - 3, EDGE + 3, EDGE + 3).toAlignedRect()
        self.setGeometry(area)
        self.setSceneRect(QRectF(area))
        # Hidden it would lose the keyboard, and what is typed before the page
        # has let go of the text with it.
        self.item.setOpacity(1 if self._shows_text() else 0)
        self.viewport().update()

    def _shows_text(self):
        return self.text_shown and (self.editing or self.set_width is not None
                                    or self.picture is None)

    def _picture_transform(self):
        """From the picture's place on the page to where the field is now."""
        sheet = self.canvas._sheet_rect()
        scale = sheet.width() / self.page[0]
        return self.moved_by() * QTransform(scale, 0, 0, scale, sheet.x(), sheet.y())

    def moved_by(self):
        """Turning about the field's own corner, then moving, in points."""
        at = self.origin + self.shift
        return (QTransform.fromTranslate(-self.origin.x(), -self.origin.y())
                * QTransform().rotate(self.angle - self.start_angle)
                * QTransform.fromTranslate(at.x(), at.y()))

    def turned(self):
        return self.angle - self.start_angle

    def _draw_picture(self, painter):
        painter.save()
        painter.setWorldTransform(self._picture_transform(), True)
        painter.drawPixmap(self.picture_box, self.picture, QRectF(self.picture.rect()))
        painter.restore()

    def _turn_handle(self):
        # While it is dragged it stays on its side.
        return turn_handle(self.box(), self._to_canvas(), self.canvas.rect(),
                           self._turn_side if self._press is not None else None)

    def _handles(self):
        box = self.box()
        middle, centre = box.center().y(), box.center().x()
        to_canvas = self._to_canvas()
        return {"left": to_canvas.map(QPointF(box.left(), middle)),
                "right": to_canvas.map(QPointF(box.right(), middle)),
                "top": to_canvas.map(QPointF(centre, box.top())),
                "bottom": to_canvas.map(QPointF(centre, box.bottom())),
                "turn": self._turn_handle()[1],
                **{corner: to_canvas.map(getattr(box, corner)()) for corner in CORNERS}}

    def _part_at(self, point):
        """What a canvas position takes hold of."""
        back, ok = self._to_canvas().inverted()
        box = self.box()
        inside = back.map(point)
        distance, name = min(((point - handle).manhattanLength(), name)
                             for name, handle in self._handles().items())
        # The first and last letters lie close to the corners. A click on them
        # sets the caret.
        well_in = 3 / max(self.pixels_per_point(), .01)
        if distance <= EDGE + 2 and not (
                name in (*CORNERS, "top", "bottom") and self.editing
                and box.adjusted(well_in, well_in, -well_in, -well_in).contains(inside)):
            return name
        # A little slack, or a click at the first letter would grab the frame.
        slack = 2 / max(self.pixels_per_point(), .01)
        if ok and box.adjusted(-slack, -slack, slack, slack).contains(inside):
            return "text"
        margin = EDGE / max(self.pixels_per_point(), .01)
        return "frame" if ok and box.adjusted(-margin, -margin, margin, margin).contains(inside) else ""

    def drawForeground(self, painter, rect):
        if self.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents):
            if not self._shows_text() and self.picture is not None:
                self._draw_picture(painter)
            return
        colour = QColor(_TV["acc"])
        if self.picture is not None and not self._shows_text() and (
                self.text_shown or not self.shift.isNull() or self.turned()):
            # Until the page has let go of the text there are two of them.
            painter.setOpacity(1 if self.text_shown else .5)
            self._draw_picture(painter)
            painter.setOpacity(1)
        outline = self._to_canvas().map(QPolygonF(self.box().adjusted(0, 0, 0, 0)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(colour, 1.5 if not self.editing else 1))
        painter.drawPolygon(outline)
        painter.setPen(QPen(colour, 1))
        painter.setBrush(QColor("white"))
        handles = self._handles()
        turn = handles.pop("turn")
        painter.drawLine(self._turn_handle()[0], turn)
        painter.drawEllipse(turn, HANDLE + 1, HANDLE + 1)
        for point in handles.values():
            painter.drawRect(QRectF(point.x() - HANDLE, point.y() - HANDLE, 2 * HANDLE, 2 * HANDLE))

    # ── mouse ────────────────────────────────────────────────────────────────

    def _canvas_point(self, event):
        return QPointF(self.pos()) + event.position()

    def _show_cursor(self, part):
        shape = Qt.CursorShape.ArrowCursor
        if part == "frame" or part == "text" and not self.editing:
            shape = Qt.CursorShape.SizeAllCursor
        elif part == "text":
            shape = Qt.CursorShape.IBeamCursor
        elif part == "turn":
            self.viewport().setCursor(turn_cursor())
            return
        elif part:
            turn = round((self.angle + _SLANTS[part]) / 45) % 4
            shape = (Qt.CursorShape.SizeHorCursor, Qt.CursorShape.SizeFDiagCursor,
                     Qt.CursorShape.SizeVerCursor, Qt.CursorShape.SizeBDiagCursor)[turn]
        self.viewport().setCursor(QCursor(shape))

    def begin_drag(self, point, part="frame"):
        """Take hold at a canvas position. The canvas also calls this, for a
        field that is not open yet."""
        self._press = None
        self._turn_side = self._turn_handle()[2]
        self._press = point, part, QPointF(self.shift), self.box(), self.wrap, self.angle
        self._drag = False

    def drag_to(self, point, straight=False):
        """`straight` keeps to a straight line, or turns in steps."""
        if self._press is None or self._read_only:
            return
        start, part, shift, box, wrap, angle = self._press
        if not self._drag:
            if (point - start).manhattanLength() < QApplication.startDragDistance():
                return
            self._drag = True
            self.dragging.emit()
        delta = (point - start) / max(self.pixels_per_point(), .01)
        if part in ("frame", "text"):
            if straight:
                delta = QPointF(delta.x(), 0) if abs(delta.x()) > abs(delta.y()) else QPointF(0, delta.y())
            self._move_to(shift + delta)
        elif part == "turn":
            middle = QTransform().rotate(angle).map(box.center())
            centre = self._sheet_transform().map(self.origin + shift + middle)
            before, now = start - centre, point - centre
            turn = math.degrees(math.atan2(now.y(), now.x()) - math.atan2(before.y(), before.x()))
            self.angle = snapped(angle + turn, straight)
            self._fits = self._has_room()
            self.shift = shift + middle - QTransform().rotate(self.angle).map(box.center())
            if self._fits:
                self._move_to(self.shift)
        else:
            self._resize(part.lower(), box, shift, QTransform().rotate(-self.angle).map(delta))
            return
        self.placed.emit(False)
        self.place()

    def _resize(self, part, box, shift, delta):
        """The frame follows the pointer. The text wraps in it anew, in its own size."""
        width, left = box.width() + (1 if self.set_width is None and not self.fixed else 0), box.left()
        if "right" in part:
            width = max(self._longest_word(), box.width() + delta.x())
        elif "left" in part:
            width = max(self._longest_word(), box.width() - delta.x())
            left = box.right() - width
        # The box starts at the wrap area's edge from here on.
        self.set_width = self.wrap = width
        self.item.setTextWidth(width * self.units)
        self.placed.emit(False)         # joins the lines of a paragraph
        if "top" in part or "bottom" in part:
            self.set_height = box.height() + (delta.y() if "bottom" in part else -delta.y())
        height = max(self.set_height or 0, self._text_height())
        top = box.bottom() - height if "top" in part else 0
        self.shift = shift + QTransform().rotate(self.angle).map(QPointF(left, top))
        self.place()

    def end_drag(self):
        press, self._press = self._press, None
        moved, self._drag = self._drag, None
        if press is not None and moved:
            if self._fits:
                self.placed.emit(True)
            else:
                self.shift, self.angle, self._fits = press[2], press[5], True
                self.placed.emit(False)
                self.place()
                self.refused.emit()
        return bool(moved)

    def _has_room(self):
        """Whether the field fits on the page at this angle. Letters beyond the
        edge would be lost with the next change."""
        shape = QTransform().rotate(self.angle).mapRect(self.box())
        return shape.width() <= self.page[0] + .01 and shape.height() <= self.page[1] + .01

    def _move_to(self, shift):
        # Keep the whole field on the page, or its middle if it is larger.
        shape = QTransform().rotate(self.angle).mapRect(self.box()).translated(self.origin)
        values = []
        for low, high, size, value in ((shape.left(), shape.right(), self.page[0], shift.x()),
                                       (shape.top(), shape.bottom(), self.page[1], shift.y())):
            least, most = -low, size - high
            values.append(max(least, min(most, value)) if least <= most
                          else max(most, min(least, value)))
        self.shift = QPointF(*values)

    def nudge(self, dx, dy):
        self._move_to(self.shift + QPointF(dx, dy))
        self.place()
        self.placed.emit(False)

    def mousePressEvent(self, event):
        point = self._canvas_point(event)
        part = self._part_at(point)
        if event.button() != Qt.MouseButton.LeftButton or not part:
            event.accept()
            return
        if part == "text" and self.editing:
            super().mousePressEvent(event)
            self._cursor_moved()
        else:
            self.begin_drag(point, part)

    def mouseMoveEvent(self, event):
        point = self._canvas_point(event)
        if self._press is not None:
            self.drag_to(point, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        elif event.buttons() & Qt.MouseButton.LeftButton and self.editing:
            super().mouseMoveEvent(event)
            self._cursor_moved()
        else:
            self._show_cursor(self._part_at(point))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            event.accept()          # X11 would paste its selection, formatted
        elif self._press is not None:
            part = self._press[1]
            if part in ("text", "frame"):
                straight = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                self.drag_to(self._canvas_point(event), straight)
            if not self.end_drag():
                if part == "text":
                    self.command.emit("edit")
                    self.caret_at(self._canvas_point(event))
                elif part == "frame" and self.editing:
                    self.released.emit()
        elif self.editing:
            super().mouseReleaseEvent(event)
            self._cursor_moved()

    def mouseDoubleClickEvent(self, event):
        if self.editing and self._part_at(self._canvas_point(event)) == "text":
            super().mouseDoubleClickEvent(event)
            self._cursor_moved()

    def caret_at(self, point):
        back, ok = self.item.transform().inverted()
        if ok:
            cursor = self.textCursor()
            cursor.setPosition(max(0, self.document().documentLayout().hitTest(
                back.map(point), Qt.HitTestAccuracy.FuzzyHit)))
            self.setTextCursor(cursor)

    def wheelEvent(self, event):
        event.ignore()              # the page view scrolls and zooms

    def contextMenuEvent(self, event):
        self.menu.emit(event.globalPos())

    # ── keyboard ─────────────────────────────────────────────────────────────

    def event(self, event):
        # Editing keys belong to the field while it is open, not to the
        # window's shortcuts. Zoom, page and file shortcuts keep working.
        if event.type() == QEvent.Type.ShortcutOverride:
            typed = event.text() and not event.modifiers() & (
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
                | Qt.KeyboardModifier.MetaModifier)
            if (any(event.matches(key) for key in _EDIT_KEYS) or event.key() in ARROWS
                    or typed and event.key() != Qt.Key.Key_Escape):
                event.accept()
                return True
        return super().event(event)

    def keyPressEvent(self, event):
        key = event.key()
        control = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        for match, name in ((_KEYS.Undo, "undo"), (_KEYS.Redo, "redo")):
            if event.matches(match):
                self.command.emit(name)
                return
        if control and key == Qt.Key.Key_Y:
            self.command.emit("redo")
        elif control and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.command.emit("apply")
        elif self.editing:
            self._type(event, key, control)
        elif self._read_only:
            event.accept()
        else:
            self._handle(event, key)

    def _type(self, event, key, control):
        cursor, before = self.textCursor(), self.document().revision()
        style = {Qt.Key.Key_B: "bold", Qt.Key.Key_I: "italic", Qt.Key.Key_U: "underline"}.get(key)
        if style and plain_control(event):
            self.command.emit(style)
        elif event.matches(_KEYS.Copy) or event.matches(_KEYS.Cut):
            (self.copy_text if event.matches(_KEYS.Copy) else self.cut_text)()
        elif event.matches(_KEYS.Paste):
            self.paste_text()
            return
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not self._read_only:
                fmt = cursor.blockFormat()
                fmt.clearProperty(SOFT_BREAK)
                cursor.insertBlock(fmt)
                self.setTextCursor(cursor)
        elif key == Qt.Key.Key_Escape or key == Qt.Key.Key_Tab:
            event.ignore()
        else:
            super().keyPressEvent(event)
            self._cursor_moved()
        if self.document().revision() != before:
            self.typed.emit()

    def copy_text(self):
        cursor = self.textCursor()
        if cursor.hasSelection():
            QApplication.clipboard().setText(cursor.selection().toPlainText())

    def cut_text(self):
        cursor = self.textCursor()
        if cursor.hasSelection() and not self._read_only:
            self.copy_text()
            cursor.removeSelectedText()
            self.setTextCursor(cursor)

    def paste_text(self):
        text = QApplication.clipboard().text()
        if text and not self._read_only:
            self._insert(text)
            self.typed.emit()

    def _handle(self, event, key):
        """Keys for a field that is selected as an object."""
        if key in ARROWS:
            step = 10. if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.
            dx, dy = ARROWS[key]
            self.dragging.emit()
            self.nudge(dx * step, dy * step)
            return
        for match, name in ((_KEYS.Copy, "copy"), (_KEYS.Cut, "cut"), (_KEYS.Paste, "paste")):
            if event.matches(match):
                self.command.emit(name)
                return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.command.emit("delete")
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_F2):
            self.command.emit("edit")
        else:
            event.ignore()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.item.update()
