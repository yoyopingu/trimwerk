"""
Where the search has found something, for every view that draws a page.

There is one search, about the document in front. The page view, the grids and
the sheets of Layout ask here what to mark while they draw. The marks are on the
screen only: nothing that goes to a file or a printer asks for them.
"""
from PyQt6.QtCore import QObject, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen

from tools.theme import SEARCH


class SearchMarks(QObject):
    changed = pyqtSignal()
    _instance = None

    def __init__(self):
        super().__init__()
        self.model = None
        self._pages = {}            # position -> [boxes of a place, …]
        self._current = None        # position, number of the place on it
        self._positions = {}        # (path, page, rotation) -> positions it is shown at

    @classmethod
    def get(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def show(self, model, sources, pages, current):
        """`sources`: what is shown at each position of `model`."""
        self.model, self._pages, self._current = model, pages, current
        self._positions = {}
        for position in pages:
            self._positions.setdefault(sources[position], []).append(position)
        self.changed.emit()

    def clear(self):
        if self.model is not None or self._pages:
            self.model, self._pages, self._current, self._positions = None, {}, None, {}
            self.changed.emit()

    def on(self, model, position):
        """[(boxes, whether it is the current one), …] in fractions of the page."""
        if model is None or model is not self.model:
            return ()
        return [(boxes, (position, number) == self._current)
                for number, boxes in enumerate(self._pages.get(position, ()))]

    def of_source(self, model, source):
        """The same for a view that knows the page only by where it comes from.
        A copy of the page is the same picture, so the current one counts."""
        positions = self._positions.get(source)
        if not positions:
            return ()
        here = self._current is not None and self._current[0] in positions
        return self.on(model, self._current[0] if here else positions[0])


def paint_marks(painter, sheet, marks, *, small=False):
    """Draw `marks` on a page that lies at `sheet`. Returns the area of the
    current one, or None."""
    if not marks:
        return None
    current = None
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    def rect(box, wider):
        x0, y0, x1, y1 = box
        return QRectF(sheet.x() + x0 * sheet.width(), sheet.y() + y0 * sheet.height(),
                      (x1 - x0) * sheet.width(), (y1 - y0) * sheet.height()).adjusted(
                          -wider, -wider, wider, wider)

    fill = QColor(SEARCH["fill"])
    fill.setAlphaF(.32)
    painter.setBrush(fill)
    painter.setPen(QPen(QColor(SEARCH["line"]), 1))
    for boxes, active in marks:
        for box in boxes:
            if not active:
                painter.drawRoundedRect(rect(box, 1), 1.5, 1.5)
    # The current one last and as a frame around the word, which stays readable.
    room, line, halo = (1.5, 1.5, 3.5) if small else (3, 2.5, 6)
    for boxes, active in marks:
        if not active:
            continue
        fill.setAlphaF(.2)
        for box in boxes:
            place = rect(box, room)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(SEARCH["halo"]), halo))
            painter.drawRoundedRect(place, 2, 2)
            painter.setBrush(fill)
            painter.setPen(QPen(QColor(SEARCH["current"]), line))
            painter.drawRoundedRect(place, 2, 2)
            current = place if current is None else current.united(place)
    painter.restore()
    return current
