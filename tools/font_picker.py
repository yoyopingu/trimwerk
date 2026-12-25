"""The searchable font list shared by the tools. Each name is drawn in its face."""
from functools import lru_cache

from PyQt6.QtCore import QEvent, QPoint, Qt
from PyQt6.QtGui import QFont, QFontDatabase, QFontMetricsF, QPalette
from PyQt6.QtWidgets import (
    QComboBox, QLabel, QLineEdit, QListWidget, QStyle, QStyledItemDelegate,
    QStyleOptionComboBox, QStyleOptionViewItem, QStylePainter, QVBoxLayout, QWidget,
)

from tools import fonts
from tools.i18n import tr

# The standard PDF names are rarely installed under those names.
_LOOKALIKES = {
    "Helvetica": ["Nimbus Sans", "TeX Gyre Heros", "Helvetica", "Liberation Sans"],
    "Times": ["Nimbus Roman", "TeX Gyre Termes", "Times", "Liberation Serif"],
    "Courier": ["Nimbus Mono PS", "TeX Gyre Cursor", "Courier", "Liberation Mono"],
}


@lru_cache(maxsize=1)
def _register_bundled():
    for path in sorted(fonts.BUNDLED.glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(path))


def qt_font(family, bold=False, italic=False, base=None):
    """A screen QFont matching a listed family."""
    _register_bundled()
    font = QFont(base) if base is not None else QFont()
    face = fonts.catalog()[0].get((family, bold, italic))
    style = ""
    if family in _LOOKALIKES:
        font.setFamilies(_LOOKALIKES[family])
    elif isinstance(face, fonts.Face):
        font.setFamilies([face.base])
        style = face.style
    else:
        regular = fonts.catalog()[0].get((family, False, False))
        font.setFamilies([getattr(regular, "base", family)])
        style = getattr(regular, "style", "")
    if style:
        font.setStyleName(" ".join([style] + ["Bold"] * bold + ["Italic"] * italic))
    else:
        font.setBold(bold)
        font.setItalic(italic)
    return font


def _preview_font(name, base):
    """The family's own face, unless that cannot spell its name (symbol fonts)."""
    faces = fonts.catalog()[0]
    bold, italic = next(((b, i) for b in (False, True) for i in (False, True)
                         if (name, b, i) in faces), (False, False))
    font = qt_font(name, bold, italic, base)
    metrics = QFontMetricsF(font)
    return font if all(metrics.inFontUcs4(ord(c)) for c in name) else base


class _FaceDelegate(QStyledItemDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.font = _preview_font(option.text, option.font)
        option.fontMetrics = option.fontMetrics.__class__(option.font)

    def paint(self, painter, option, index):
        # Drawn by hand: the application stylesheet overrides item fonts.
        option = QStyleOptionViewItem(option)
        self.initStyleOption(option, index)
        name, option.text = option.text, ""
        style = option.widget.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
        rect = option.rect.adjusted(8, 0, -8, 0)
        role = (QPalette.ColorRole.HighlightedText
                if option.state & QStyle.StateFlag.State_Selected else QPalette.ColorRole.Text)
        painter.save()
        painter.setFont(option.font)
        painter.setPen(option.palette.color(role))
        painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine,
                         option.fontMetrics.elidedText(
                             name, Qt.TextElideMode.ElideRight, rect.width()))
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(30)
        return size


class FontPicker(QComboBox):
    def __init__(self):
        super().__init__()
        self.setPlaceholderText(tr("Gemischt"))
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(6)
        self.popup = QWidget(self, Qt.WindowType.Popup)
        self.popup.setObjectName("textFontPopup")
        self.popup.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self.popup)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Schriftart suchen"))
        self.search.setAccessibleName(tr("Schriftart suchen"))
        self.search.setClearButtonEnabled(True)
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self.results = QListWidget()
        self.results.setItemDelegate(_FaceDelegate(self.results))
        self.results.setUniformItemSizes(True)
        self.results.setAccessibleName(tr("Schriftart"))
        self.results.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.itemClicked.connect(lambda item: self._choose(item.text()))
        layout.addWidget(self.results, 1)
        self.empty = QLabel(tr("Keine passende Schriftart."))
        layout.addWidget(self.empty)
        self.search.textChanged.connect(self._filter)

    def paintEvent(self, event):
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        rect = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option,
            QStyle.SubControl.SC_ComboBoxEditField, self).adjusted(4, 0, -2, 0)
        name = self.currentText()
        font = _preview_font(name, self.font()) if name else self.font()
        painter.setFont(font)
        painter.setPen(option.palette.color(QPalette.ColorRole.ButtonText))
        painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine,
                         QFontMetricsF(font).elidedText(
                             name or self.placeholderText(),
                             Qt.TextElideMode.ElideRight, rect.width()))

    def showPopup(self):
        self.search.clear()
        self._filter("")
        area = self.screen().availableGeometry()
        below = self.mapToGlobal(QPoint(0, self.height()))
        above = self.mapToGlobal(QPoint(0, 0))
        below_space = area.bottom() - below.y()
        above_space = above.y() - area.top()
        opens_up = below_space < min(360, above_space)
        height = min(360, above_space if opens_up else below_space)
        width = min(area.width(), max(250, self.width()))
        x = max(area.left(), min(below.x(), area.right() - width + 1))
        self.popup.setGeometry(x, above.y() - height if opens_up else below.y(), width, height)
        self.popup.show()
        self.search.setFocus()

    def hidePopup(self):
        self.popup.hide()
        super().hidePopup()

    def _filter(self, query):
        match = query.strip().casefold()
        names = [self.itemText(i) for i in range(self.count())]
        names = [name for name in names if match in name.casefold()]
        self.results.clear()
        self.results.addItems(names)
        for row, name in enumerate(names):
            self.results.item(row).setToolTip(name)
        self.results.setVisible(bool(names))
        self.empty.setVisible(not names)
        if names:
            current = self.currentText()
            self.results.setCurrentRow(names.index(current) if not match and current in names else 0)

    def _choose(self, name):
        self.hidePopup()
        self.setCurrentText(name)

    def eventFilter(self, obj, event):
        if obj is self.search and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.hidePopup()
                self.setFocus()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                item = self.results.currentItem()
                if item is not None:
                    self._choose(item.text())
                return True
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self.results.count():
                step = 1 if key == Qt.Key.Key_Down else -1
                row = self.results.currentRow() + step
                self.results.setCurrentRow(max(0, min(self.results.count() - 1, row)))
                return True
        return super().eventFilter(obj, event)
