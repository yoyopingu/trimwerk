"""Small painted buttons for the panel that edits a page."""
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QPushButton

from tools.theme import _TV


class GlyphButton(QPushButton):
    """A button whose sign is drawn with strokes that follow the palette."""

    def __init__(self, glyph, label, width=26):
        super().__init__()
        self._glyph = glyph
        self.setObjectName("textStyle")
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.setFixedWidth(width)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(self.width() / 2, self.height() / 2)
        ink = QColor(_TV["off"] if not self.isEnabled() else _TV["soft_ink"] if self.isChecked() else _TV["ink"])
        pen = QPen(ink, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        getattr(self, "_" + self._glyph)(p, ink)
        p.end()

    @staticmethod
    def _lines(p, ends):
        for row, (left, right) in enumerate(ends):
            y = -4.5 + 3 * row
            p.drawLine(QPointF(left, y), QPointF(right, y))

    def _left(self, p, _ink): self._lines(p, ((-6, 6), (-6, 2), (-6, 6), (-6, 0)))
    def _center(self, p, _ink): self._lines(p, ((-6, 6), (-3, 3), (-6, 6), (-4, 4)))
    def _right(self, p, _ink): self._lines(p, ((-6, 6), (-2, 6), (-6, 6), (0, 6)))
    def _justify(self, p, _ink): self._lines(p, ((-6, 6),) * 4)

    def _bullet(self, p, ink):
        for y in (-4, 0, 4):
            p.drawLine(QPointF(-2, y), QPointF(6, y))
            p.setBrush(ink)
            p.drawEllipse(QPointF(-5.5, y), .7, .7)

    def _number(self, p, _ink):
        font = p.font()
        font.setPixelSize(6)
        font.setBold(False)
        p.setFont(font)
        for text, y in (("1", -4), ("2", 0.5), ("3", 5)):
            p.drawLine(QPointF(-1, y), QPointF(6, y))
            p.drawText(QRectF(-8, y - 4, 5, 8), Qt.AlignmentFlag.AlignCenter, text)

    def _across(self, p, ink):
        """Mirrored left to right."""
        p.drawPolygon(QPolygonF([QPointF(-2, -5), QPointF(-2, 5), QPointF(-7, 5)]))
        p.setBrush(ink)
        p.drawPolygon(QPolygonF([QPointF(2, -5), QPointF(2, 5), QPointF(7, 5)]))

    def _down(self, p, ink):
        p.rotate(90)
        self._across(p, ink)

    def _turn_right(self, p, _ink):
        p.drawArc(QRectF(-5, -5, 10, 10), 40 * 16, 270 * 16)
        p.drawPolyline(QPolygonF([QPointF(4.5, -7), QPointF(4, -3), QPointF(0, -3.5)]))

    def _turn_left(self, p, ink):
        p.scale(-1, 1)
        self._turn_right(p, ink)

    def _crop(self, p, _ink):
        p.drawPolyline(QPolygonF([QPointF(-4, -7), QPointF(-4, 4), QPointF(7, 4)]))
        p.drawPolyline(QPolygonF([QPointF(-7, -4), QPointF(4, -4), QPointF(4, 7)]))

    def _replace(self, p, _ink):
        p.drawRect(QRectF(-7, -5.5, 14, 11))
        p.drawPolyline(QPolygonF([QPointF(-6, 4), QPointF(-2, -1), QPointF(1, 2),
                                  QPointF(3, 0), QPointF(6, 4)]))
        p.drawEllipse(QPointF(3, -2.5), 1, 1)
