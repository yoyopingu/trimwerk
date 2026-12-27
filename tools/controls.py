"""
Controls more than one view uses, so that they look and behave the same there.

What they look like is in the stylesheet, under the object names set here.
"""
from PyQt6.QtCore import QPoint, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QPainter
from PyQt6.QtWidgets import QHBoxLayout, QMenu, QPushButton, QSizePolicy, QToolButton, QWidget

from tools.i18n import tr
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

    def set_sign(self, sign, label):
        self._sign = sign
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.update()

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


class CommandRow(QPushButton):
    """A command in an options column: icon, name, and its keys at the right."""

    def __init__(self, sign, label, slot, *, keys="", danger=False):
        super().__init__(label)
        self.setObjectName("commandRow")
        self._sign, self._keys, self._danger = sign, keys, danger
        self.setFixedHeight(30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(lambda: slot())

    def sizeHint(self):
        return QSize(120, 30)

    def paintEvent(self, event):
        hot = self.isEnabled() and self.underMouse()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QColor(_TV["acc"]) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_TV["press" if self.isDown() else "hover"])
                         if hot else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(frame, 6, 6)
        off = None if self.isEnabled() else _TV["off"]
        red = _TV["bad"] if hot and self._danger else None
        paint_icon(painter, self._sign, QRectF(8, 6, 18, 18), off or red or _TV["mid"])
        font = QFont(self.font())
        font.setPixelSize(13)
        painter.setFont(font)
        painter.setPen(QColor(off or red or _TV["ink"]))
        centre = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        painter.drawText(QRectF(37, 0, self.width() - 45, 30), centre, self.text())
        if self._keys:
            font.setPixelSize(12)
            painter.setFont(font)
            painter.setPen(QColor(off or _TV["low"]))
            painter.drawText(QRectF(0, 0, self.width() - 8, 30),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                             self._keys)
        painter.end()


class _SideSwitch(Segments):
    """The two sides of one view, at the top of its options column. Both sides
    carry one, so it does not move when it is used. It says where one is; only
    the main window changes that."""

    def __init__(self, names, side):
        self.buttons = [SegmentButton(name) for name in names]
        super().__init__(*self.buttons, stretch=True)
        for index, button in enumerate(self.buttons):
            here = index == side
            button.setChecked(here)
            button.clicked.connect(lambda _=False, b=button, on=here: b.setChecked(on))


class PagesSwitch(_SideSwitch):
    """"Seiten verwalten": the pages, or what becomes grey."""

    def __init__(self, grey):
        super().__init__((tr("Seiten"), tr("Graustufen")), int(grey))
        self.pages, self.grey = self.buttons


class LayoutSwitch(_SideSwitch):
    """"Layout": single pages and N-Up, or a booklet."""

    def __init__(self, book):
        super().__init__((tr("Zuschneiden / Skalieren"), tr("Broschüre")), int(book))
        self.crop, self.book = self.buttons


class MenuButton(QPushButton):
    """A button that opens a list of commands: label at the left, arrow at the
    right. Not `setMenu()`: a stylesheet that places the arrow of such a button
    makes Qt forget the padding of its label."""

    def __init__(self, label, parent=None):
        super().__init__(label, parent)
        self.setObjectName("menuButton")
        self._list = QMenu(self)
        self.clicked.connect(self._open)

    def menu(self):
        return self._list

    def _open(self):
        self._list.setMinimumWidth(self.width())
        self._list.popup(self.mapToGlobal(QPoint(0, self.height() + 2)))

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        paint_icon(painter, "down", QRectF(self.width() - 26, (self.height() - 14) / 2, 14, 14),
                   _TV["mid" if self.isEnabled() else "off"])
