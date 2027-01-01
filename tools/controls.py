"""
Controls more than one view uses, so that they look and behave the same there.

What they look like is in the stylesheet, under the object names set here.
"""
from PyQt6.QtCore import QPoint, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (QGridLayout, QHBoxLayout, QMenu, QPushButton, QSizePolicy,
                             QToolButton, QWidget)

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


class _TreeButton(QPushButton):
    """One box of `LayoutTree`: icon, name and purpose, and at the right the
    size of the page and whether anything is set for it."""

    def __init__(self, sign, name, purpose):
        super().__init__()
        self._sign, self._name, self._purpose = sign, name, purpose
        self._size, self._state, self._changed = "", "", False
        self.setCheckable(True)
        self.setFixedHeight(48)
        self.setMinimumWidth(1)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{name} · {purpose}")

    def show_page(self, size, changed):
        self._size, self._changed = size, changed
        self._state = tr("angepasst") if changed else tr("unverändert")
        self.setAccessibleDescription(f"{size} · {self._state}")
        self.update()

    def paintEvent(self, event):
        here = self.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = 2 if here else 1
        painter.setPen(QPen(QColor(_TV["acc" if here or self.hasFocus() else
                                       "low" if self.underMouse() else "edge"]), width))
        painter.setBrush(QColor(_TV["soft" if here else "field"]))
        inset = width / 2
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(inset, inset, -inset, -inset), 6, 6)
        paint_icon(painter, self._sign, QRectF(11, 15.5, 17, 17), _TV["acc" if here else "mid"])
        left, right = 38, self.width() - 11
        name, small = QFont(self.font()), QFont(self.font())
        name.setPixelSize(13)
        name.setWeight(QFont.Weight.DemiBold)
        small.setPixelSize(11)
        end = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        start = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for font, text, colour, note, note_colour, top in (
                (name, self._name, "ink", self._size, "mid", 7),
                (small, self._purpose, "low", self._state, "acc" if self._changed else "low", 25)):
            note_font = QFont(font)
            note_font.setWeight(QFont.Weight.DemiBold if self._changed and font is small
                                else QFont.Weight.Normal)
            painter.setFont(note_font)
            painter.setPen(QColor(_TV[note_colour]))
            painter.drawText(QRectF(left, top, right - left, 17), end, note)
            taken = painter.fontMetrics().horizontalAdvance(note) + 8 if note else 0
            painter.setFont(font)
            painter.setPen(QColor(_TV[colour]))
            room = right - left - taken
            painter.drawText(QRectF(left, top, room, 17), start, painter.fontMetrics().elidedText(
                text, Qt.TextElideMode.ElideRight, int(room)))
        painter.end()


class _Branches(QWidget):
    """The two ways that lead on from the page. The one in use has the colour."""

    def __init__(self, side):
        super().__init__()
        self._side = side
        self.setFixedHeight(16)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        middle, down, bottom = self.width() // 2, self.height() // 2, self.height()
        left_end = (self.width() - 8) // 4
        right_end = self.width() - left_end
        # The trunk from Crop is shared by every layout mode and always active:
        # draw it once so overlapping strokes never double-blend its edges
        # (matches docs/redesign-template.html where trunk is always .on/acc).
        painter.setPen(QPen(QColor(_TV["acc"]), 2))
        painter.drawLine(QPoint(middle, 0), QPoint(middle, down))
        for end_x, used in (
                (left_end, self._side in ("nup", "crop")),
                (right_end, self._side in ("book", "crop"))):
            painter.setPen(QPen(QColor(_TV["acc" if used else "edge"]), 2))
            painter.drawPolyline([QPoint(middle, down), QPoint(end_x, down),
                                  QPoint(end_x, bottom)])
        painter.end()


class LayoutTree(QWidget):
    """The three tools of "Layout", drawn so that it shows which takes over from
    which: the page on top, and below it two sheets that know nothing of each
    other. All three carry one, so it does not move when it is used. It says where
    one is; only the main window changes that."""

    requested = pyqtSignal(str)

    def __init__(self, side):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 2)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(0)
        self.crop = _TreeButton("crop", tr("Zuschneiden / Skalieren"), tr("Einzelne Seite"))
        self.nup = _TreeButton("grid", tr("N-Up"), tr("Viele auf einem Bogen"))
        self.book = _TreeButton("book", tr("Broschüre"), tr("Falzen und heften"))
        self.crop.setToolTip(tr("Gilt auch für N-Up und Broschüre"))
        self.nup.setToolTip(tr(
            "Übernimmt die Seiten aus Zuschneiden / Skalieren, nichts aus der Broschüre"))
        self.book.setToolTip(tr(
            "Übernimmt die Seiten aus Zuschneiden / Skalieren, nichts aus N-Up"))
        grid.addWidget(self.crop, 0, 0, 1, 2)
        grid.addWidget(_Branches(side), 1, 0, 1, 2)
        grid.addWidget(self.nup, 2, 0)
        grid.addWidget(self.book, 2, 1)
        for column in (0, 1):
            grid.setColumnStretch(column, 1)
        for name, button in (("crop", self.crop), ("nup", self.nup), ("book", self.book)):
            here = name == side
            button.setChecked(here)
            button.clicked.connect(lambda _=False, b=button, on=here: b.setChecked(on))
            button.clicked.connect(lambda _=False, n=name: self.requested.emit(n))

    def show_page(self, size, changed):
        self.crop.show_page(size, changed)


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
