"""
Controls more than one view uses, so that they look and behave the same there.

What they look like is in the stylesheet, under the object names set here.
"""
from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QHBoxLayout, QPushButton, QSizePolicy, QToolButton, QWidget

from tools.icons import icon, paint_icon
from tools.theme import _TV


class SegmentButton(QPushButton):
    """One choice of a switch. The icon follows the state of the button."""

    def __init__(self, label, sign=None):
        super().__init__(label)
        self.setObjectName("segment")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if sign is not None:
            self.setIcon(icon(sign, "mid", on="ink"))
            self.setIconSize(QSize(16, 16))


class Segments(QWidget):
    """A switch: buttons side by side in one recess, one of them raised.

    Who is raised is up to the owner. Views switch by more than a click, so the
    buttons show a state and do not hold it.
    """

    def __init__(self, *buttons, stretch=False):
        super().__init__()
        self.setObjectName("segments")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        for button in buttons:
            row.addWidget(button, 1 if stretch else 0)


class IconButton(QToolButton):
    """A flat, square button with one of the icons of tools/icons.py."""

    def __init__(self, sign, label, *, size=34, sign_size=18, parent=None):
        super().__init__(parent)
        self.setObjectName("flatIcon")
        self._sign, self._sign_size = sign, sign_size
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sign_colour(self):
        if not self.isEnabled():
            return _TV["off"]
        if self.isChecked():
            return _TV["soft_ink"]
        return _TV["ink" if self.underMouse() else "mid"]

    def paintEvent(self, event):
        super().paintEvent(event)
        side = self._sign_size
        painter = QPainter(self)
        paint_icon(painter, self._sign, QRectF((self.width() - side) / 2,
                                               (self.height() - side) / 2, side, side),
                   self.sign_colour())
        painter.end()
