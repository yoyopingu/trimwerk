"""Option sections and measurement editors in Scale/Crop."""
from PyQt6.QtCore import QRectF, Qt, QSignalBlocker, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (QCheckBox, QGridLayout, QHBoxLayout,
                             QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from tools.i18n import tr
from tools.icons import paint_icon
from tools.panels._shared import MM_TO_PT, CompactSpinBox, size_text
from tools.theme import _TV

# The outlines lie on white paper and keep one colour; these follow the theme.
_STRIPES = {"MediaBox": "low", "BleedBox": "bleed", "TrimBox": "trim",
            "Fold": "mid"}


def measurement(name, minimum=0, maximum=2000):
    field = CompactSpinBox()
    field.setAccessibleName(name)
    field.setRange(minimum, maximum)
    field.setKeyboardTracking(False)
    field.setSuffix(" mm")
    field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return field


def field_pair(labels, fields):
    grid = QGridLayout()
    grid.setHorizontalSpacing(12)
    grid.setVerticalSpacing(3)
    for col, (text, field) in enumerate(zip(labels, fields)):
        label = QLabel(text)
        label.setBuddy(field)
        grid.addWidget(label, 0, col)
        grid.addWidget(field, 1, col)
        grid.setColumnStretch(col, 1)
    return grid


class Insets(QWidget):
    """Four independent edges, optionally driven by any one of the fields."""
    changed = pyqtSignal()

    def __init__(self, title, *, signed=False):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(QLabel(title))
        self.link = QCheckBox(tr("Alle gleich"))
        labels = (tr("Links"), tr("Oben"), tr("Rechts"), tr("Unten"))
        self.fields = tuple(measurement(label, -2000 if signed else 0) for label in labels)
        # A linked inset is one measurement. Keep the same editor so a
        # toggle cannot lose an uncommitted value or the keyboard focus.
        self._grid = QGridLayout()
        self._grid.setHorizontalSpacing(12)
        self._grid.setVerticalSpacing(3)
        self._labels = tuple(QLabel(text) for text in labels)
        for i, (label, field) in enumerate(zip(self._labels, self.fields)):
            row, col = (i % 2) * 2, i // 2
            label.setBuddy(field)
            self._grid.addWidget(label, row, col)
            self._grid.addWidget(field, row + 1, col)
        self._grid.setColumnStretch(0, 1)
        self._grid.setColumnStretch(1, 1)
        layout.addLayout(self._grid)
        # Under its fields and flush left, like every other option in Layout.
        layout.addWidget(self.link)
        for field in self.fields:
            field.valueChanged.connect(self._edited)
        self.link.toggled.connect(self._link_edges)

    def sync_fields(self):
        linked = self.link.isChecked()
        for widget in self._labels + self.fields[1:]:
            widget.setVisible(not linked)
        self.fields[0].setAccessibleName(tr("Alle gleich") if linked else tr("Links"))
        self._grid.setColumnStretch(1, 0 if linked else 1)

    def _link_edges(self, checked):
        self.sync_fields()
        if checked:
            self._edited(max(self.fields, key=lambda field: abs(field.value())).value())

    def _edited(self, value):
        if self.link.isChecked():
            for field in self.fields:
                with QSignalBlocker(field):
                    field.setValue(value)
        self.changed.emit()

    def points(self):
        return tuple(field.value() * MM_TO_PT for field in self.fields)


class _Stripe(QWidget):
    """The colour of a PDF box, which its outline on the page has too."""

    def __init__(self, token):
        super().__init__()
        self._token = token
        self.setFixedSize(3, 30)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_TV[self._token]))
        painter.drawRoundedRect(self.rect(), 1.5, 1.5)
        painter.end()


class _HeaderSign(QWidget):
    """The arrow of a section that opens, or the switch of one that is on or off."""

    def __init__(self, button, switch):
        super().__init__()
        self._button, self._switch = button, switch
        self.setFixedSize(*((32, 18) if switch else (16, 16)))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        button.toggled.connect(self.update)

    def paintEvent(self, event):
        on = self._button.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._switch:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(_TV["acc" if on else "low"]))
            painter.drawRoundedRect(self.rect(), 9, 9)
            painter.setBrush(QColor(_TV["on_acc" if on else "panel"]))
            painter.drawEllipse(QRectF(16 if on else 2, 2, 14, 14))
        else:
            paint_icon(painter, "down" if on else "right", QRectF(self.rect()), _TV["mid"])
        painter.end()


class BoxSection(QWidget):
    """A keyboard-focusable header keeps the output measurements in view.

    `name` selects the outline colour for PDF boxes. A section without a
    corresponding box can omit the colour stripe and secondary label.
    """
    def __init__(self, title, name, label=None, switch=False):
        super().__init__()
        self.setObjectName("boxSection")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        self.button = QPushButton()
        self.button.setObjectName("boxHeader")
        self.button.setCheckable(True)
        display = label or name
        self.button.setAccessibleName(f"{title} · {display}" if display else title)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        header = QHBoxLayout(self.button)
        header.setContentsMargins(0, 3, 4, 3)
        header.setSpacing(9)
        if name:
            header.addWidget(_Stripe(_STRIPES[name]))
        heading = QVBoxLayout()
        heading.setSpacing(1)
        self.caption = QLabel(title)
        self.caption.setObjectName("boxTitle")
        heading.addWidget(self.caption)
        self.tag = QLabel(display or "")
        self.tag.setVisible(bool(display))
        self.tag.setObjectName("boxName")
        heading.addWidget(self.tag)
        header.addLayout(heading)
        header.addStretch()
        self.size_label = QLabel("—")
        self.size_label.setObjectName("boxSize")
        header.addWidget(self.size_label)
        header.addWidget(_HeaderSign(self.button, switch))
        for label in self.button.findChildren(QLabel):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.button.setFixedHeight(44)
        layout.addWidget(self.button)
        self.body = QWidget()
        self.body.setObjectName("boxBody")
        self.form = QVBoxLayout(self.body)
        self.form.setContentsMargins(12 if name else 0, 4, 0, 8)
        self.form.setSpacing(6)
        layout.addWidget(self.body)
        self.body.hide()
        self.button.toggled.connect(self._expand)

    def _expand(self, checked):
        self.body.setVisible(checked)

    def set_size(self, width, height):
        text = size_text(width, height)
        self.size_label.setText(text)
        self.button.setAccessibleDescription(text)
