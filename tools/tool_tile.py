"""A tool's coloured tile, in the list of tools and beside the title of an open one."""
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QWidget

from tools.icons import paint_icon
from tools.theme import _TV


def paint_tile(painter, rect, sign, ink, *, enabled=True, hot=False, corner=10, sign_size=21):
    """A tool's tile. The ink says what kind of work it is: cyan arranges pages,
    magenta adds something, yellow checks and converts colour, black puts
    files out."""
    tile, drawing = _TV["tile_" + ink], _TV["ink_" + ink]
    if hot:
        tile, drawing = drawing, _TV["panel"]
    if not enabled:
        painter.setOpacity(.38)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(tile))
    painter.drawRoundedRect(rect, corner, corner)
    side = QRectF(0, 0, sign_size, sign_size)
    side.moveCenter(rect.center())
    paint_icon(painter, sign, side, drawing)
    painter.setOpacity(1)


class ToolTile(QWidget):
    """The small tile beside the title of an open tool."""

    def __init__(self, sign, ink):
        super().__init__()
        self._sign, self._ink = sign, ink
        self.setFixedSize(30, 30)

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_tile(painter, QRectF(self.rect()), self._sign, self._ink, corner=6, sign_size=17)
        painter.end()
