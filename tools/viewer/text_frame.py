"""Edit a text field where it stands on the page.

The page underneath is shown without the field's text. This widget draws that
text in the same place, size and turn, with a frame to move it by, handles at
the sides to change its width and at the corners to scale it. It knows screen pixels and points; which PDF is behind it
is the page view's business.
"""
from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAbstractTextDocumentLayout, QColor, QCursor, QKeySequence, QPainter, QPainterPath, QPalette,
    QPen, QPolygonF, QTextCursor, QTextFormat, QTextOption,
    QTransform,
)
from PyQt6.QtWidgets import QApplication, QGraphicsScene, QGraphicsTextItem, QGraphicsView

from tools.theme import _TV

SOFT_BREAK = QTextFormat.Property.UserProperty.value + 20    # on the line after it
EDGE = 8            # pixels around the text that take hold of the frame
HANDLE = 4
CORNERS = "topLeft", "topRight", "bottomLeft", "bottomRight"
_KEYS = QKeySequence.StandardKey
_EDIT_KEYS = (_KEYS.Copy, _KEYS.Cut, _KEYS.Paste, _KEYS.SelectAll, _KEYS.Undo, _KEYS.Redo,
              _KEYS.Bold, _KEYS.Italic, _KEYS.Delete, _KEYS.Backspace)
ARROWS = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
           Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}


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
        self.scale = 1.
        self.set_width = None       # chosen with a handle
        self.units = getattr(self, "units", 1.)
        self._press = self._drag = None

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

    def open(self, frame, page, units):
        """Stand on a field. `units` is how many document units make a point."""
        self._reset()
        self.page = page
        self.units = units
        self.origin, self.angle = QPointF(*frame["origin"]), frame["angle"]
        self.width, self.height = frame["width"], frame["height"]
        self.wrap = self.width * 1.05
        self.item.setTextWidth(self.wrap * units)
        self.document().documentLayout().setProperty("cursorWidth", 0)
        self.show()
        self.raise_()
        self.place()

    def set_layout(self, layout):
        self.origin = QPointF(*layout["origin"])
        self.wrap, self.baseline, self.rtl = layout["width"], layout["baseline"], layout["rtl"]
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

    def _to_canvas(self):
        """From points along the text, starting at the field, to the canvas."""
        sheet = self.canvas._sheet_rect()
        if sheet is None:
            return QTransform()
        scale = sheet.width() / self.page[0]
        at = (self.origin + self.shift) * scale
        return (QTransform().translate(sheet.x() + at.x(), sheet.y() + at.y())
                .rotate(self.angle).scale(scale * self.scale, scale * self.scale))

    def box(self):
        """The frame, in points along the text."""
        if self.set_width is not None:
            width = self.set_width
        elif self.editing or self.baseline is not None:
            width = min(self.wrap, max(self.width, self._text_width()))
        else:
            width = self.width
        height = self.height
        if self.editing or self.set_width is not None:
            top = self._text_top()
            height = max(self.height, top + self.document().size().height() / self.units)
        left = self.wrap - width if self.rtl and self.baseline is not None else 0
        return QRectF(left, 0, width, height)

    def _text_width(self):
        return self.document().idealWidth() / self.units

    def _longest_word(self):
        width, block = 4., self.document().begin()
        while block.isValid():
            width = max(width, block.layout().minimumWidth() / self.units + .5)
            block = block.next()
        return width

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
            area = area.united(self._picture_rect())
        area = area.adjusted(-EDGE - 3, -EDGE - 3, EDGE + 3, EDGE + 3).toAlignedRect()
        self.setGeometry(area)
        self.setSceneRect(QRectF(area))
        self.item.setVisible(self._shows_text())
        self.viewport().update()

    def _shows_text(self):
        return self.text_shown and (self.editing or self.set_width is not None
                                    or self.picture is None)

    def _picture_rect(self):
        sheet = self.canvas._sheet_rect()
        scale = sheet.width() / self.page[0]
        start = self.picture_box.topLeft() - self.origin
        box = QRectF(self.origin + self.shift + start * self.scale, self.picture_box.size() * self.scale)
        return QRectF(sheet.x() + box.x() * scale, sheet.y() + box.y() * scale,
                      box.width() * scale, box.height() * scale)

    def _handles(self):
        box = self.box()
        middle = box.center().y()
        to_canvas = self._to_canvas()
        return {"left": to_canvas.map(QPointF(box.left(), middle)),
                "right": to_canvas.map(QPointF(box.right(), middle)),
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
        well_in = 3 / max(self.pixels_per_point() * self.scale, .01)
        if distance <= EDGE + 2 and not (
                name in CORNERS and self.editing
                and box.adjusted(well_in, well_in, -well_in, -well_in).contains(inside)):
            return name
        # A little slack, or a click at the first letter would grab the frame.
        slack = 2 / max(self.pixels_per_point() * self.scale, .01)
        if ok and box.adjusted(-slack, -slack, slack, slack).contains(inside):
            return "text"
        margin = EDGE / max(self.pixels_per_point() * self.scale, .01)
        return "frame" if ok and box.adjusted(-margin, -margin, margin, margin).contains(inside) else ""

    def drawForeground(self, painter, rect):
        if self.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents):
            if not self._shows_text() and self.picture is not None:
                painter.drawPixmap(self._picture_rect(), self.picture, QRectF(self.picture.rect()))
            return
        colour = QColor(_TV["acc"])
        if self.picture is not None and not self._shows_text() and (
                self.text_shown or not self.shift.isNull() or self.scale != 1):
            # Until the page has let go of the text there are two of them.
            painter.setOpacity(1 if self.text_shown else .5)
            painter.drawPixmap(self._picture_rect(), self.picture, QRectF(self.picture.rect()))
            painter.setOpacity(1)
        outline = self._to_canvas().map(QPolygonF(self.box().adjusted(0, 0, 0, 0)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(colour, 1.5 if not self.editing else 1))
        painter.drawPolygon(outline)
        painter.setPen(QPen(colour, 1))
        painter.setBrush(QColor("white"))
        for point in self._handles().values():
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
        elif part:
            slant = 0 if part not in CORNERS else 45 if part in ("topLeft", "bottomRight") else -45
            turn = round((self.angle + slant) / 45) % 4
            shape = (Qt.CursorShape.SizeHorCursor, Qt.CursorShape.SizeFDiagCursor,
                     Qt.CursorShape.SizeVerCursor, Qt.CursorShape.SizeBDiagCursor)[turn]
        self.viewport().setCursor(QCursor(shape))

    def begin_drag(self, point, part="frame"):
        """Take hold at a canvas position. The canvas also calls this, for a
        field that is not open yet."""
        self._press = point, part, QPointF(self.shift), self.box(), self.wrap, self.scale
        self._drag = False

    def drag_to(self, point, _free=False):
        if self._press is None or self._read_only:
            return
        start, part, shift, box, wrap, scale = self._press
        if not self._drag:
            if (point - start).manhattanLength() < QApplication.startDragDistance():
                return
            self._drag = True
            self.dragging.emit()
        delta = (point - start) / max(self.pixels_per_point(), .01)
        if part in ("frame", "text"):
            self._move_to(shift + delta)
        elif part in CORNERS:
            self._scale_to(part, box, shift, scale, QTransform().rotate(-self.angle).map(delta))
        else:
            along = QTransform().rotate(-self.angle).map(delta).x() / self.scale
            least = self._longest_word()
            if part == "right":
                width, moved = max(least, box.width() + along), box.left()
            else:
                width = max(least, box.width() - along)
                moved = box.left() + box.width() - width
            # The box starts at the wrap area's edge from here on.
            self.shift = shift + QTransform().rotate(self.angle).map(QPointF(moved * self.scale, 0))
            self.set_width = self.wrap = width
            self.item.setTextWidth(width * self.units)
        self.placed.emit(False)
        self.place()

    def end_drag(self):
        press, self._press = self._press, None
        moved, self._drag = self._drag, None
        if press is not None and moved:
            self.placed.emit(True)
        return bool(moved)

    def _scale_to(self, corner, box, shift, scale, delta):
        """Larger or smaller as a whole. The opposite corner stays where it is."""
        opposite = {"topLeft": "bottomRight", "bottomRight": "topLeft",
                    "topRight": "bottomLeft", "bottomLeft": "topRight"}[corner]
        fixed = getattr(box, opposite)()
        out = getattr(box, corner)() - fixed
        reach = out * scale + delta
        # The nearest point on the diagonal, so that either direction counts.
        wanted = ((reach.x() * out.x() + reach.y() * out.y())
                  / max(out.x() ** 2 + out.y() ** 2, .01))
        turned = QTransform().rotate(self.angle)
        least = min(scale, 4 / max(box.height(), .1))
        corner_at = self.origin + shift + turned.map(fixed) * scale
        across = turned.map(out)
        most = 100.
        for at, way, size in ((corner_at.x(), across.x(), self.page[0]),
                              (corner_at.y(), across.y(), self.page[1])):
            if abs(way) > .01:
                most = min(most, ((size if way > 0 else 0) - at) / way)
        self.scale = max(least, min(wanted, max(most, scale)))
        self.shift = shift + turned.map(fixed) * (scale - self.scale)

    def _move_to(self, shift):
        # Keep the whole field on the page, or its middle if it is larger.
        shape = (QTransform().rotate(self.angle).scale(self.scale, self.scale)
                 .mapRect(self.box()).translated(self.origin))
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
            self.drag_to(point)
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
        if control and key in (Qt.Key.Key_B, Qt.Key.Key_I):
            self.command.emit("bold" if key == Qt.Key.Key_B else "italic")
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
