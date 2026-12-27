"""What the document area shows before a file is open: a sheet to drop one on."""
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from tools.i18n import tr
from tools.icons import icon
from tools.theme import _TV, _register_themed
from tools.viewer.navigation import DocumentNavigation

SHEET_W, SHEET_H = 360, 440


class _Sheet(QWidget):
    open_requested = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(200, 200)
        self._text = QWidget(self)
        self._text.setObjectName("startText")
        layout = QVBoxLayout(self._text)
        layout.setContentsMargins(0, 66, 0, 0)     # below the four inks
        layout.setSpacing(6)
        title = QLabel(tr("Datei hier ablegen"))
        title.setObjectName("startTitle")
        kinds = QLabel(tr("PDF, Bilder, Office- und PostScript-Dateien"))
        kinds.setObjectName("dimLabel")
        for label in (title, kinds):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addSpacing(12)
        self.button = QPushButton(tr("Datei öffnen…"))
        self.button.setObjectName("actionBtn")
        self.button.setIcon(icon("folder", "on_acc"))
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(self.open_requested)
        layout.addWidget(self.button, 0, Qt.AlignmentFlag.AlignHCenter)
        _register_themed(self)

    def _apply_theme(self):
        self.update()

    def _sheet(self):
        return QRectF((self.width() - SHEET_W) / 2, (self.height() - SHEET_H) / 2,
                      SHEET_W, SHEET_H)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._text.setFixedWidth(SHEET_W - 60)
        height = self._text.sizeHint().height()
        sheet = self._sheet()
        self._text.setGeometry(round(sheet.left() + 30), round(sheet.center().y() - height / 2),
                               SHEET_W - 60, height)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(_TV["canvas"]))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        sheet = self._sheet()
        for grow, alpha in ((6, 6), (4, 10), (2, 16)):
            painter.fillRect(sheet.adjusted(-grow, -grow + 3, grow, grow + 3),
                             QColor(0, 0, 0, alpha))
        painter.fillRect(sheet, QColor(_TV["panel"]))
        painter.setPen(QPen(QColor(_TV["trim"]), 1, Qt.PenStyle.DashLine))
        painter.drawRect(sheet.adjusted(18.5, 18.5, -18.5, -18.5))

        # The marks of a press sheet: corners on the trim, register in the middle.
        painter.setPen(QPen(QColor(_TV["frame_mid"]), 1))
        for x, away_x in ((sheet.left(), -1), (sheet.right(), 1)):
            for y, away_y in ((sheet.top(), -1), (sheet.bottom(), 1)):
                corner = QPointF(x - away_x * 18, y - away_y * 18)
                painter.drawLine(QPointF(corner.x(), y + away_y * 8),
                                 QPointF(corner.x(), y + away_y * 26))
                painter.drawLine(QPointF(x + away_x * 8, corner.y()),
                                 QPointF(x + away_x * 26, corner.y()))
        for y in (sheet.top() - 17, sheet.bottom() + 17):
            centre = QPointF(sheet.center().x(), y)
            painter.drawEllipse(centre, 5.5, 5.5)
            painter.drawLine(centre - QPointF(9, 0), centre + QPointF(9, 0))
            painter.drawLine(centre - QPointF(0, 9), centre + QPointF(0, 9))

        painter.setPen(Qt.PenStyle.NoPen)
        # Light tiles overprint like inks; on dark they lie side by side.
        light = _TV["tile_c"] != _TV["tile_k"]
        if light:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        top = self._text.y() + 4
        for place, ink in enumerate("cmyk"):
            painter.setBrush(QColor(_TV[("tile_" if light else "ink_") + ink]))
            painter.drawEllipse(QRectF(sheet.center().x() - 80 + place * 38, top, 46, 46))
        painter.end()


class StartPage(QWidget):
    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.sheet = _Sheet()
        self.open_requested = self.sheet.open_requested
        row.addWidget(self.sheet, 1)
        # Grey, but in its place, like everything else without a document.
        self.navigation = DocumentNavigation(text_edit=True)
        self.navigation.zoom.setText("–")
        row.addWidget(self.navigation)
