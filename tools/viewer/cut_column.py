"""The column of "Rand abschneiden". It shows and asks; `cutting.py` decides."""
from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractSpinBox, QApplication, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QVBoxLayout,
)

from tools._base import make_separator
from tools.controls import IconButton, SegmentButton, Segments
from tools.i18n import tr
from tools.message_line import MessageLine
from tools.tool_tile import ToolTile
from tools.viewer.model import _positions_to_str
from tools.viewer.options_column import OptionsColumn

SIDES = ("left", "right", "top", "bottom")
MOST_CHIPS = 24
_CHIPS_PER_ROW = 6


def size_text(width, height):
    """A size in whole millimetres, as the status bar shows it."""
    return tr("{p0:.0f} × {p1:.0f} mm").format(p0=width, p1=height)


class _Millimetres(QDoubleSpinBox):
    """The arrows go to the next whole millimetre; anything finer is typed."""

    def __init__(self):
        super().__init__()
        self.setDecimals(1)
        self.setSuffix(" mm")
        # One step to undo for a number, not one for each of its digits.
        self.setKeyboardTracking(False)

    def textFromValue(self, value):
        return self.locale().toString(value, "f", 0 if value == int(value) else 1)

    def stepBy(self, steps):
        self.setValue(round(self.value()) + steps)
        self.selectAll()


class CutColumn(OptionsColumn):
    closed = pyqtSignal()
    same_chosen = pyqtSignal(bool)
    side_typed = pyqtSignal(str, float)     # which side, how many millimetres
    reset = pyqtSignal()
    find = pyqtSignal(bool)                 # on all pages
    page_chosen = pyqtSignal(int)           # its position
    copy_to = pyqtSignal(str)
    uncrop = pyqtSignal(bool)               # on all pages
    discarded = pyqtSignal()
    applied = pyqtSignal()
    stopped = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.top.setContentsMargins(9, 11, 18, 11)
        self.top.setSpacing(9)
        back = IconButton("back", tr("Zurück zu den Werkzeugen"), size=32)
        back.clicked.connect(self.closed)
        title = QLabel(tr("Rand abschneiden"))
        title.setObjectName("toolTitle")
        self.top.addWidget(back)
        self.top.addWidget(ToolTile("crop", "m"))
        self.top.addWidget(title, 1)

        self.each, self.same = SegmentButton(tr("Jede Seite einzeln")), SegmentButton(tr("Alle gleich"))
        self.each.clicked.connect(lambda: self.same_chosen.emit(False))
        self.same.clicked.connect(lambda: self.same_chosen.emit(True))
        switch = QHBoxLayout()
        switch.setContentsMargins(18, 0, 18, 8)
        switch.addWidget(Segments(self.each, self.same, stretch=True))
        self.layout().insertLayout(1, switch)

        self.hint = self._note(self.options)
        # Room for two lines, or what lies below would jump with the text.
        self.hint.setMinimumHeight(2 * self.hint.fontMetrics().lineSpacing() + 2)
        self._build_frame()
        self._build_find()
        self._build_pages()
        self._build_uncrop()
        self.options.addStretch()
        self._build_foot()

        # As in a tool. Hidden with the column, so that Enter turns the page again.
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(self._enter)
        # A line of text keeps Escape from the viewer.
        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.copies)
        escape.setContext(Qt.ShortcutContext.WidgetShortcut)
        escape.activated.connect(self.closed)

    # ── building ─────────────────────────────────────────────────────────────

    @staticmethod
    def _note(layout):
        note = QLabel()
        note.setObjectName("dimLabel")
        note.setTextFormat(Qt.TextFormat.PlainText)
        note.setAlignment(Qt.AlignmentFlag.AlignTop)
        note.setWordWrap(True)
        layout.addWidget(note)
        return note

    def _group(self, text):
        """A line and a heading. Returns the heading and its row."""
        self.options.addSpacing(6)
        self.options.addWidget(make_separator())
        self.options.addSpacing(4)
        row = QHBoxLayout()
        label = QLabel(text)
        label.setObjectName("sectionLabel")
        row.addWidget(label, 1)
        self.options.addLayout(row)
        return label, row

    def _pair(self, signal):
        """"Diese Seite" and "Alle Seiten" side by side."""
        row = QHBoxLayout()
        row.setSpacing(8)
        buttons = []
        for text, every in ((tr("Diese Seite"), False), (tr("Alle Seiten"), True)):
            button = QPushButton(text)
            button.setObjectName("secondaryBtn")
            button.clicked.connect(lambda _=False, every=every: signal.emit(every))
            row.addWidget(button, 1)
            buttons.append(button)
        self.options.addLayout(row)
        return buttons

    def _build_frame(self):
        self.whose, head = self._group("")
        head.setContentsMargins(0, 0, -8, 0)    # its text ends where the fields do
        self.back_to_whole = QPushButton(tr("Zurücksetzen"))
        self.back_to_whole.setObjectName("quietBtn")
        self.back_to_whole.setToolTip(tr("Wieder die ganze Seite"))
        self.back_to_whole.clicked.connect(self.reset)
        head.addWidget(self.back_to_whole)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(3)
        self.sides = {}
        for place, (name, text) in enumerate(zip(SIDES, (
                tr("Links"), tr("Rechts"), tr("Oben"), tr("Unten")))):
            field = self.sides[name] = _Millimetres()
            field.setAccessibleName(text)
            field.valueChanged.connect(lambda value, name=name: self.side_typed.emit(name, value))
            row, column = place // 2 * 3, place % 2
            label = QLabel(text)
            label.setObjectName("dimLabel")
            grid.addWidget(label, row, column)
            grid.addWidget(field, row + 1, column)
        grid.setRowMinimumHeight(2, 4)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.options.addLayout(grid)
        self.options.addSpacing(4)
        line = QHBoxLayout()
        label = QLabel(tr("Neue Größe"))
        label.setObjectName("dimLabel")
        self.new_size = QLabel()
        self.new_size.setObjectName("sectionLabel")
        line.addWidget(label, 1)
        line.addWidget(self.new_size)
        self.options.addLayout(line)
        self.other_sizes = self._note(self.options)
        self.other_sizes.hide()

    def _build_find(self):
        self._group(tr("Weißen Rand finden"))
        self.find_here, self.find_all = self._pair(self.find)
        self.find_note = self._note(self.options)

    def _build_pages(self):
        self._group(tr("Seiten mit Rahmen"))
        self.pages_text = self._note(self.options)
        self._chip_grid = QGridLayout()
        self._chip_grid.setSpacing(5)
        self._chip_grid.setColumnStretch(_CHIPS_PER_ROW, 1)
        self.options.addLayout(self._chip_grid)
        self.chips = []
        self.options.addSpacing(4)
        self.copy_label = QLabel(tr("Diesen Rahmen auch für Seiten"))
        self.copy_label.setObjectName("dimLabel")
        self.options.addWidget(self.copy_label)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.copies = QLineEdit()
        self.copies.setPlaceholderText(tr("z. B. 1, 3, 5-8"))
        self.copies.setAccessibleName(tr("Diesen Rahmen auch für Seiten"))
        self.copy_btn = QPushButton(tr("Übernehmen"))
        self.copy_btn.setObjectName("secondaryBtn")
        self.copy_btn.clicked.connect(self._copy)
        row.addWidget(self.copies, 1)
        row.addWidget(self.copy_btn)
        self.options.addLayout(row)

    def _build_uncrop(self):
        self._group(tr("Zuschnitt aufheben"))
        self.uncrop_here, self.uncrop_all = self._pair(self.uncrop)
        self._note(self.options).setText(
            tr("Holt den ausgeblendeten Rand zurück, auch nach dem Speichern."))

    def _build_foot(self):
        self.message = MessageLine()
        self.message.good = "ok"
        self.stop = QPushButton(tr("Stopp"))
        self.stop.setObjectName("quietBtn")
        self.stop.clicked.connect(self.stopped)
        self.stop.hide()
        self.message.add_button(self.stop)
        self.foot.addWidget(self.message)
        self.foot.addWidget(make_separator())
        block = QVBoxLayout()
        block.setContentsMargins(18, 10, 18, 14)
        block.setSpacing(10)
        self.foot.addLayout(block)
        self.count = self._note(block)
        row = QHBoxLayout()
        self.cancel = QPushButton(tr("Abbrechen"))
        self.cancel.setObjectName("secondaryBtn")
        self.cancel.setToolTip(tr("Alle Rahmen verwerfen"))
        self.cancel.clicked.connect(self.discarded)
        self.apply = QPushButton(tr("Abschneiden"))
        self.apply.setObjectName("actionBtn")
        self.apply.setToolTip(tr("Abschneiden (Eingabe)"))
        self.apply.clicked.connect(self.applied)
        row.addWidget(self.cancel)
        row.addStretch()
        row.addWidget(self.apply)
        block.addLayout(row)

    # ── using ────────────────────────────────────────────────────────────────

    def _copy(self):
        if self.copies.text().strip():
            self.copy_to.emit(self.copies.text())
        else:
            self.copies.setFocus()

    def _enter(self):
        focus = QApplication.focusWidget()
        if focus is self.copies:
            self._copy()
            return
        if isinstance(focus, QAbstractSpinBox):
            focus.interpretText()       # what is typed there counts
        if self.apply.isEnabled():
            self.apply.click()

    def say(self, text, kind="ok"):
        self.message.good = kind
        self.message.clear_log()
        if text:
            self.message.log(text, error=kind == "bad")

    def set_running(self, text):
        """Work has started, or ended (None)."""
        self.stop.setVisible(text is not None)
        self.message.set_running(text)

    def show_state(self, *, position, same, box, size, framed, total, others, cropped,
                   cropped_here, busy):
        """Everything the column says. `box` is the frame of the page in sight in
        fractions, `size` that page in millimetres (None: not measured yet),
        `framed` the positions with a frame, `others` how many pages have another
        shape, `cropped` whether any page hides a part of its sheet."""
        ready = size is not None and not busy
        cuts = position in framed
        self.each.setChecked(not same)
        self.same.setChecked(same)
        self.hint.setText(
            tr("Rahmen verschieben oder am Rand ziehen. Daneben beginnt ein neuer.") if cuts else
            tr("Auf der Seite einen Rahmen aufziehen. Was außerhalb liegt, fällt weg."))
        self.whose.setText(tr("Alle Seiten") if same else
                           tr("Seite {p0}").format(p0=position + 1))
        self.back_to_whole.setEnabled(cuts and ready)
        w, h = size or (0, 0)
        values = {"left": box[0] * w, "right": (1 - box[2]) * w,
                  "top": box[1] * h, "bottom": (1 - box[3]) * h}
        for name, field in self.sides.items():
            field.setEnabled(ready)
            with QSignalBlocker(field):
                field.setMaximum(w if name in ("left", "right") else h)
                field.setValue(values[name])
        self.new_size.setText(size_text((box[2] - box[0]) * w, (box[3] - box[1]) * h)
                              if size else "—")
        self.other_sizes.setVisible(same and others > 0)
        self.other_sizes.setText(
            tr("Eine Seite hat ein anderes Format. Dort wird im gleichen Verhältnis abgeschnitten.")
            if others == 1 else
            tr("{p0} Seiten haben ein anderes Format. Dort wird im gleichen Verhältnis "
               "abgeschnitten.").format(p0=others))
        self.find_here.setEnabled(not same and not busy)
        self.find_all.setEnabled(not busy)
        self.find_note.setText(tr("Nimmt nur weg, was auf allen Seiten weiß ist.") if same else
                               tr("Mit eigenem Rahmen je Seite."))
        self._show_pages(framed, position, same, total)
        for widget in (self.copy_label, self.copies, self.copy_btn):
            widget.setEnabled(cuts and not same and ready)
        self.uncrop_here.setEnabled(cropped_here and not busy)
        self.uncrop_all.setEnabled(cropped and not busy)
        self.count.setText("\n".join((
            tr("Noch nichts abgeschnitten.") if not framed else
            tr("Auf einer Seite fällt etwas weg.") if len(framed) == 1 else
            tr("Auf {p0} Seiten fällt etwas weg.").format(p0=len(framed)),
            tr("Der Rand wird ausgeblendet, nicht gelöscht."))))
        self.each.setEnabled(not busy)
        self.same.setEnabled(not busy)
        self.cancel.setEnabled(not busy)
        self.apply.setEnabled(bool(framed) and not busy)

    def _show_pages(self, framed, position, same, total):
        chips = [] if same or len(framed) > MOST_CHIPS else framed
        self.pages_text.setVisible(not chips)
        self.pages_text.setText(
            tr("Noch keine") if not framed else
            tr("Alle Seiten") if len(framed) == total else
            _positions_to_str([place + 1 for place in framed]))
        if [place for place, _chip in self.chips] != chips:
            for _place, chip in self.chips:
                self._chip_grid.removeWidget(chip)
                chip.hide()
                chip.deleteLater()
            self.chips = []
            for at, place in enumerate(chips):
                chip = QPushButton(str(place + 1))
                chip.setObjectName("pageChip")
                chip.setCheckable(True)
                chip.setFixedSize(36, 26)
                chip.setCursor(Qt.CursorShape.PointingHandCursor)
                chip.setAccessibleName(tr("Seite {p0} zeigen").format(p0=place + 1))
                chip.clicked.connect(lambda _=False, place=place: self.page_chosen.emit(place))
                self._chip_grid.addWidget(chip, at // _CHIPS_PER_ROW, at % _CHIPS_PER_ROW)
                self.chips.append((place, chip))
        for place, chip in self.chips:
            chip.setChecked(place == position)
