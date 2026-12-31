"""Document navigation beside the scroll track, within reach at any zoom.

Keep page navigation separate from pixel scrolling: the track must remain
draggable even when a fitted page needs no panning.

Every view has such a column at its right edge: its own tools at the top, page
and zoom below. A page view has a page number and 1:1. A grid shows many pages,
so it says which ones are in sight and offers to show them all.
"""
import math
from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIntValidator
from PyQt6.QtWidgets import QApplication, QFrame, QLabel, QLineEdit, QToolButton, QVBoxLayout, QWidget

from tools.controls import IconButton
from tools.i18n import key_text, tr
from tools.viewer.bookmarks import Bookmarks, bind_button


def physical_dpi(widget):
    """Logical pixels per physical inch on the widget's current screen.

    QScreen already reports physical DPI in widget coordinates. Multiplying by
    devicePixelRatio would make 100% twice as large on a 2x display.
    """
    win = widget.window().windowHandle()
    screen = (win.screen() if win and win.screen()
              else QApplication.primaryScreen())
    if screen is None:
        return None
    dpi = screen.physicalDotsPerInchX()
    if math.isfinite(dpi) and dpi > 0:
        return dpi
    size = screen.physicalSize()
    if size.width() > 0 and math.isfinite(size.width()):
        return screen.geometry().width() * 25.4 / size.width()
    dpi = screen.logicalDotsPerInchX()
    return dpi if math.isfinite(dpi) and dpi > 0 else None


class PageNumberEdit(QLineEdit):
    page_requested = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._page = 0
        self._label = ""
        self._select_timer = QTimer(self)
        self._select_timer.setSingleShot(True)
        self._select_timer.timeout.connect(self.selectAll)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setValidator(QIntValidator(1, 2147483647, self))
        self.setAccessibleName(tr("Aktuelle Seite"))
        self.setToolTip(tr("Seitenzahl eingeben und mit Enter bestätigen"))
        self.setFixedHeight(28)

    def set_page(self, page, label=""):
        self._label = label
        self._page = page
        # Background renders must not overwrite a number being typed.
        if not self.hasFocus():
            self.setText(label or (str(page) if page else ""))

    def focusInEvent(self, event):
        super().focusInEvent(event)
        # Qt places the caret after FocusIn. Select after that click has
        # finished, while subsequent clicks can still position the caret.
        self.setText(str(self._page))
        self._select_timer.start(0)

    def focusOutEvent(self, event):
        self._select_timer.stop()
        self.setText(self._label or str(self._page))
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            page = int(self.text()) if self.text() else self._page
            self.page_requested.emit(page)
            self.clearFocus()
            event.accept()
        elif event.key() == Qt.Key.Key_Escape:
            self.setText(str(self._page))
            self.clearFocus()
            event.accept()
        else:
            super().keyPressEvent(event)


class _Column(QWidget):
    """The frame both kinds of column share."""

    WIDTH = 50

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("documentNavigation")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(self.WIDTH)
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(1, 8, 0, 8)
        self._column.setSpacing(2)
        self._tools = 0         # how many places at the top are taken

    def _add(self, *widgets):
        for widget in widgets:
            self._column.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)

    @staticmethod
    def _button(sign, label, checkable=False):
        button = IconButton(sign, label)
        button.setFixedSize(34, 30)
        button.setCheckable(checkable)
        return button

    @staticmethod
    def _line():
        line = QFrame()
        line.setObjectName("navigationLine")
        line.setFixedSize(22, 1)
        return line

    @staticmethod
    def _label(name):
        label = QLabel()
        label.setObjectName(name)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return label

    def add_tool(self, sign, label, *, checkable=True, line_before=False):
        """A tool of the view, below the ones already there."""
        centre = Qt.AlignmentFlag.AlignHCenter
        if line_before:
            self._column.insertSpacing(self._tools, 6)
            self._column.insertWidget(self._tools + 1, self._line(), 0, centre)
            self._column.insertSpacing(self._tools + 2, 6)
            self._tools += 3
        button = self._button(sign, label, checkable)
        self._column.insertWidget(self._tools, button, 0, centre)
        self._tools += 1
        return button


class DocumentNavigation(_Column):
    def __init__(self, parent=None, *, text_edit=False):
        super().__init__(parent)
        self.pen = (self.add_tool("text", tr("Text und Objekte bearbeiten"))
                    if text_edit else None)
        self.bookmarks = self.add_tool("bookmark", tr("Lesezeichen"))
        self.bookmarks.setToolTip(f"{tr('Lesezeichen')}  (F4)")
        bind_button(self.bookmarks)
        self.rulers = self.add_tool("ruler", tr("Lineale und Hilfslinien"))
        self.crop = self.add_tool("crop", tr("Rand abschneiden"))
        self._column.addStretch(1)

        self.previous = self._button("up", tr("Vorherige Seite"))
        self.next = self._button("down", tr("Nächste Seite"))
        self.page = PageNumberEdit()
        self.total = self._label("navigationTotal")
        self._add(self.previous, self.page, self.total, self.next)
        self._column.addSpacing(6)
        self._add(self._line())
        self._column.addSpacing(6)

        self.zoom_in = self._button("plus", tr("Ansicht vergrößern"))
        self.zoom_out = self._button("minus", tr("Ansicht verkleinern"))
        self.actual = QToolButton()
        self.actual.setObjectName("flatIcon")
        self.actual.setText("1:1")
        self.actual.setAccessibleName(tr("Originalgröße (100 %)"))
        self.actual.setToolTip(tr("Originalgröße (100 %)"))
        self.actual.setFixedSize(34, 30)
        self.actual.setCursor(Qt.CursorShape.PointingHandCursor)
        self.zoom = self._label("navigationZoom")
        self.zoom.setText("100%")
        self._add(self.zoom_in, self.zoom, self.zoom_out, self.actual)
        for button, keys in ((self.zoom_in, "Ctrl++"), (self.zoom_out, "Ctrl+-"),
                             (self.actual, "Ctrl+1"), (self.rulers, "Ctrl+R")):
            button.setToolTip(f"{button.toolTip()}  ({key_text(keys)})")
        self.set_document(0, 0)

    def set_document(self, page, total, label=""):
        Bookmarks.get().poke()
        self.page.set_page(page, label)
        self.total.setText(tr("von {p0}").format(p0=total))
        self.previous.setEnabled(page > 1)
        self.next.setEnabled(0 < page < total)
        self.page.setEnabled(total > 0)
        for widget in (self.pen, self.zoom_in, self.zoom_out, self.actual,
                       self.rulers, self.crop):
            if widget is not None:
                widget.setEnabled(total > 0)
        # Large manuals still need a readable page count; a fixed two-digit
        # field clips both the current page and the total once they reach 1000.
        width = max(34, self.page.fontMetrics().horizontalAdvance(str(total)) + 14)
        if label:
            width = max(width, min(140, self.page.fontMetrics().horizontalAdvance(label) + 14))
        self.page.setFixedWidth(width)
        self.setFixedWidth(max(self.WIDTH, width + 10, self.total.sizeHint().width() + 10))


class GridNavigation(_Column):
    """The column beside a grid of cards, pages or files.

    `grid` is a `CardGrid` lying in `scroll`.
    """

    def __init__(self, scroll, grid, *, files=False):
        super().__init__()
        self._scroll, self._grid, self._files = scroll, grid, files
        self._before_fit = None         # the size of the cards "show all" replaced,
        self._place_before = None       # and where one was
        self._fitted = None
        self.bookmarks = None       # files to be merged have none
        if not files:
            self.bookmarks = self.add_tool("bookmark", tr("Lesezeichen"))
            self.bookmarks.setToolTip(f"{tr('Lesezeichen')}  (F4)")
            bind_button(self.bookmarks)
        self._column.addStretch(1)
        self.previous = self._button(
            "up", tr("Vorherige Dateien") if files else tr("Vorherige Seiten"))
        self.next = self._button(
            "down", tr("Nächste Dateien") if files else tr("Nächste Seiten"))
        self.range = self._label("navigationRange")
        self.range.setWordWrap(True)
        self.range.setAccessibleName(
            tr("Angezeigte Dateien") if files else tr("Angezeigte Seiten"))
        self.total = self._label("navigationTotal")
        self._add(self.previous, self.range, self.total, self.next)
        self._column.addSpacing(6)
        self._add(self._line())
        # Where the page view shows its percentage, so that the buttons do not
        # jump when the views are switched.
        self._column.addSpacing(26)
        self.zoom_in = self._button("plus", tr("Thumbnails vergrößern"))
        self.zoom_out = self._button("minus", tr("Thumbnails verkleinern"))
        self.fit = self._button(
            "fitall", tr("Alle Dateien zeigen") if files else tr("Alle Seiten zeigen"), True)
        self._add(self.zoom_in, self.zoom_out, self.fit)

        self.previous.clicked.connect(lambda: self._step(-1))
        self.next.clicked.connect(lambda: self._step(1))
        self.zoom_in.clicked.connect(grid.zoom_in)
        self.zoom_out.clicked.connect(grid.zoom_out)
        self.fit.clicked.connect(self._toggle_fit)
        self._refit_timer = QTimer(self)
        self._refit_timer.setSingleShot(True)
        self._refit_timer.timeout.connect(self._refit)
        grid.view_changed.connect(self.refresh)
        bar = scroll.verticalScrollBar()
        bar.valueChanged.connect(self.refresh)
        bar.rangeChanged.connect(self.refresh)
        scroll.installEventFilter(self)
        self.refresh()

    def zoom_reset(self):
        self._grid.zoom_reset()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize and self._fitted is not None:
            self._refit_timer.start(130)
        return super().eventFilter(obj, event)

    def _rows(self):
        """Columns, number of cards, top of a row by its number, height of a card."""
        columns, count, pitch, height = self._grid.row_geometry()
        return columns, count, pitch, height, (count + columns - 1) // columns

    def seen(self):
        """First and last card in sight, by position. At least half of a card
        has to show, or as much as shows of the best one."""
        columns, count, pitch, height, rows = self._rows()
        if not count:
            return None
        top = self._scroll.verticalScrollBar().value() - self._grid.FIRST_ROW
        bottom = top + self._scroll.viewport().height()
        near = range(max(0, int(top // pitch)), min(rows, int(bottom // pitch) + 1))
        shown = {row: (min(bottom, row * pitch + height) - max(top, row * pitch)) / height
                 for row in near}
        if not shown:
            return None
        enough = min(.5, max(shown.values())) - .001
        lines = [row for row, part in shown.items() if part >= enough]
        return lines[0] * columns, min(count, (lines[-1] + 1) * columns) - 1

    def refresh(self, *_):
        if self._fitted is not None and self._grid.card_width() != self._fitted:
            # Zoomed by hand meanwhile. The size chosen there is the one to keep.
            self._fitted = self._before_fit = None
        if not self._files:
            Bookmarks.get().poke()
        self.fit.setChecked(self._fitted is not None)
        count = self._rows()[1]
        seen = self.seen()
        if seen is None:
            self.range.setText("–")
        else:
            first, last = seen[0] + 1, seen[1] + 1
            # Two lines from four digits on: "1001–1008" is wider than the column.
            joint = "–\n" if last > 999 else "–"
            self.range.setText(str(first) if first == last else f"{first}{joint}{last}")
        self.total.setText(tr("von {p0}").format(p0=count))
        bar = self._scroll.verticalScrollBar()
        self.previous.setEnabled(count > 0 and bar.value() > bar.minimum())
        self.next.setEnabled(count > 0 and bar.value() < bar.maximum())
        for button in (self.zoom_in, self.zoom_out, self.fit):
            button.setEnabled(count > 0)

    def _step(self, direction):
        """One screenful on, beginning with a whole row."""
        _columns, _count, pitch, height, rows = self._rows()
        bar = self._scroll.verticalScrollBar()
        room = self._scroll.viewport().height()
        first = self._grid.FIRST_ROW
        value = bar.value()
        if direction > 0:
            # The first row that is cut off below, but always at least one on.
            row = int((value + room - first - height) // pitch) + 1
            row = max(row, int(value // pitch) + 1)
        else:
            above = max(0, -int(-(value - first) // pitch) - 1)     # last one cut off above
            row = -int(-(above * pitch + height + 2 * first - room) // pitch)
            row = min(max(0, row), above)
        bar.setValue(min(rows, row) * pitch)

    def _toggle_fit(self):
        if self._fitted is None:
            self._before_fit = self._grid.card_width()
            self._place_before = self._grid.place()
            self._refit(force=True)
        else:
            width, self._fitted, self._before_fit = self._before_fit, None, None
            self._grid.set_card_width(width, self._place_before)
        self.refresh()

    def _refit(self, force=False):
        if self._fitted is None and not force:
            return
        self._fitted = self._grid.width_to_show_all(self._scroll.maximumViewportSize())
        self._grid.set_card_width(self._fitted)
