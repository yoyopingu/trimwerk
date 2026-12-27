"""The list of tools: a coloured tile, the name, and one line on what it does."""
from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QPainter
from PyQt6.QtWidgets import QPushButton

from tools.icons import paint_icon
from tools.theme import _TV
from tools.tool_tile import paint_tile


class ToolButton(QPushButton):
    """One row of the list. Text and signs are painted; the button does the rest."""

    def __init__(self, label, sign="plug", ink="k", brief=""):
        super().__init__(label)
        self.setObjectName("toolRow")
        self._sign, self._ink, self._brief = sign, ink, brief
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleDescription(brief)
        self.setFixedHeight(54)

    def sizeHint(self):
        return QSize(200, 54)

    def paintEvent(self, event):
        enabled = self.isEnabled()
        hot = enabled and self.underMouse()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if hot or self.hasFocus():
            painter.setPen(QColor(_TV["acc"]) if self.hasFocus() else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(_TV["hover"]) if hot else Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 10, 10)
        paint_tile(painter, QRectF(8, 8, 38, 38), self._sign, self._ink, enabled=enabled, hot=hot)

        left, width = 58, self.width() - 58 - (26 if hot else 8)
        bold = QFont(self.font())
        bold.setPixelSize(13)
        bold.setWeight(QFont.Weight.DemiBold)
        small = QFont(self.font())
        small.setPixelSize(12)
        elide = Qt.TextElideMode.ElideRight
        for font, text, top, height, colour in (
                (bold, self.text(), 9 if self._brief else 0, 18 if self._brief else 54, "ink"),
                (small, self._brief, 27, 17, "mid")):
            painter.setFont(font)
            painter.setPen(QColor(_TV[colour if enabled else "off"]))
            painter.drawText(QRectF(left, top, width, height),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                             painter.fontMetrics().elidedText(text, elide, width))
        if hot:
            paint_icon(painter, "right", QRectF(self.width() - 24, 20, 14, 14), _TV["low"])
        painter.end()
