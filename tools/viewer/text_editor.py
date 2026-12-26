"""The panel for editing page text. The text itself is edited on the page."""
import os
import shutil
import tempfile
from typing import NamedTuple

from PyQt6.QtCore import QMimeData, QRectF, QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor, QFont, QFontDatabase, QFontMetricsF, QPixmap, QTextBlockFormat, QTextCharFormat,
    QTextCursor, QTextFormat,
)
from PyQt6.QtWidgets import (
    QApplication, QColorDialog, QDoubleSpinBox, QHBoxLayout,
    QLabel, QPushButton, QVBoxLayout, QWidget,
)

from tools.app_state import AppState
from tools.font_picker import FontPicker, qt_font
from tools.i18n import tr
from tools.theme import _TV, _register_themed
from tools.viewer.text_frame import SOFT_BREAK, TextFrame


_SOURCE_RUN = QTextFormat.Property.UserProperty.value
_POINT_SIZE = _SOURCE_RUN + 1
_INK = _SOURCE_RUN + 2
_FAMILY = _SOURCE_RUN + 3
_BOLD = _SOURCE_RUN + 4
_ITALIC = _SOURCE_RUN + 5
_FIELD_MIME = "application/x-folio-text-field"


class CopiedField(NamedTuple):
    """Text fields on the clipboard, as a PDF with a page for each."""
    directory: object       # keeps the file until the next copy
    path: str
    art: dict
    page: object            # where it came from: pasted there, it is set off

    def __bool__(self): return True


_copied = None


def copy_field(path, art, text, page):
    global _copied
    directory = tempfile.TemporaryDirectory(prefix="folio_text_copy_")
    _copied = CopiedField(directory, shutil.copy(path, directory.name), art, page)
    data = QMimeData()
    data.setText(text)      # for a caret, or another program
    data.setData(_FIELD_MIME, _copied.path.encode())
    QApplication.clipboard().setMimeData(data)


def copied_field():
    """The field a paste would insert, unless something else was copied since."""
    data = QApplication.clipboard().mimeData()
    if _copied is None or data is None or not data.hasFormat(_FIELD_MIME):
        return None
    return _copied if bytes(data.data(_FIELD_MIME)) == _copied.path.encode() else None


class PageTextEditor(QWidget):
    applied = pyqtSignal()
    command = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, canvas, parent=None):
        super().__init__(parent)
        self.canvas = canvas
        self.original = self.region = None
        self.group = 0          # how many elements are selected as objects
        self.objects = False    # and whether there are others than text fields
        self._font_ids = []
        self._page_fonts = {}
        self.setObjectName("pageTextEditor")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self)
        self.setFixedWidth(208)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        title = QLabel(tr("Seite bearbeiten"))
        title.setObjectName("textEditorTitle")
        layout.addWidget(title)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.tools = QWidget()
        self.tools.setObjectName("textTools")
        tools = QVBoxLayout(self.tools)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(6)
        layout.addWidget(self.tools)
        self.family = FontPicker()
        self.family.setAccessibleName(tr("Schriftart"))
        self.family.currentIndexChanged.connect(self._change_family)
        font_label = QLabel(tr("Schriftart"))
        font_label.setBuddy(self.family)
        tools.addWidget(font_label)
        tools.addWidget(self.family)
        bar = QHBoxLayout()
        bar.setSpacing(5)
        self.size = QDoubleSpinBox()
        self.size.setAccessibleName(tr("Schriftgröße"))
        self.size.setToolTip(tr("Schriftgröße"))
        self.size.setSuffix(" pt")
        self.size.setRange(0, 2000)
        self.size.setSpecialValueText("—")
        self.size.setSingleStep(.5)
        self.size.setMaximumWidth(122)
        self.size.setKeyboardTracking(False)
        self.size.valueChanged.connect(self._change_size)
        size_label = QLabel(tr("Schriftgröße"))
        size_label.setBuddy(self.size)
        tools.addWidget(size_label)
        tools.addWidget(self.size)
        tools.addLayout(bar)
        bar.addStretch()
        self.bold = QPushButton(tr("F"))
        self.italic = QPushButton(tr("K"))
        self.color = QPushButton()
        for button, label in ((self.bold, tr("Fett")), (self.italic, tr("Kursiv")),
                              (self.color, tr("Textfarbe"))):
            button.setObjectName("textStyle")
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setFixedWidth(36)
            bar.insertWidget(bar.count() - 1, button)
        for button in (self.bold, self.italic):
            button.setCheckable(True)
            button.clicked.connect(self._change_style)
        self.bold.setStyleSheet("font-weight:bold;")
        self.italic.setStyleSheet("font-style:italic;")
        self.color.clicked.connect(self._choose_color)
        self.actions = QWidget()
        self.actions.setObjectName("textActions")
        actions = QVBoxLayout(self.actions)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        layout.addWidget(self.actions)
        self.fields = QWidget()
        self.fields.setObjectName("textActions")
        fields = QVBoxLayout(self.fields)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(6)
        layout.addWidget(self.fields)
        layout.addStretch()
        self.copy_field = QPushButton(tr("Textfeld kopieren"))
        self.paste_field = QPushButton(tr("Einfügen"))
        self.delete_field = QPushButton(tr("Textfeld löschen"))
        for button, name in ((self.copy_field, "copy"), (self.paste_field, "paste"),
                             (self.delete_field, "delete")):
            button.setObjectName("secondaryBtn")
            button.clicked.connect(lambda _checked, name=name: self.command.emit(name))
            fields.addWidget(button)
        QApplication.clipboard().dataChanged.connect(self._sync_controls)
        self.apply = QPushButton(tr("Übernehmen"))
        self.apply.setToolTip(tr("Übernehmen (Strg+Eingabe)"))
        self.cancel = QPushButton(tr("Abbrechen"))
        self.cancel.setToolTip(tr("Abbrechen (Esc)"))
        for button in (self.apply, self.cancel):
            button.setObjectName("actionBtn" if button is self.apply else "secondaryBtn")
            actions.addWidget(button)
        self.apply.clicked.connect(self.applied.emit)
        self.cancel.clicked.connect(self.cancelled.emit)
        self.input = TextFrame(canvas)
        self.input.setAccessibleName(tr("Text im ausgewählten Bereich"))
        self.input.textChanged.connect(self._draft_changed)
        self.input.typed.connect(self._reflow)
        self.input.command.connect(self._run_command)
        self.input.placed.connect(self._resized)
        for signal in (self.input.document().undoAvailable, self.input.document().redoAvailable):
            signal.connect(AppState.get().history_changed)
        self.input.cursorChanged.connect(self._sync_format)
        canvas.repainted.connect(self.input.place)
        _register_themed(self)
        self._apply_theme()
        self.close_field()
        self.hide()

    def _apply_theme(self):
        palette = _TV
        self.setStyleSheet(
            f"QWidget#pageTextEditor{{background:{palette['panel_bg']};"
            f"border-right:1px solid {palette['border']};}}"
            "QLabel#textEditorTitle{font-weight:600;}"
            "QWidget#textTools,QWidget#textActions,QWidget#pageTextEditor QLabel{background:transparent;}"
            "QWidget#pageTextEditor QPushButton#actionBtn,"
            "QWidget#pageTextEditor QPushButton#secondaryBtn{min-height:32px;padding:0 10px;}"
            "QWidget#pageTextEditor QComboBox{min-height:32px;}"
            "QWidget#pageTextEditor QDoubleSpinBox{min-height:32px;max-height:32px;}"
            "QPushButton#textStyle{padding:0;min-height:32px;border-radius:5px;"
            f"background:{palette['btn_bg']};color:{palette['text']};border:1px solid {palette['border']};}}"
            f"QPushButton#textStyle:hover{{border-color:{palette['acc']};}}"
            f"QPushButton#textStyle:checked{{background:{palette['sel_bg']};"
            f"border-color:{palette['acc']};}}")
        self.family.popup.setStyleSheet(
            f"QWidget#textFontPopup{{background:{palette['panel_bg']};"
            f"border:1px solid {palette['input_brd']};}}"
            f"QListWidget{{background:{palette['input_bg']};color:{palette['text']};border:0;"
            f"selection-background-color:{palette['sel_bg']};selection-color:{palette['text']};}}"
            "QListWidget::item{padding:5px 8px;}"
            "QWidget#textFontPopup QLabel{background:transparent;}")

    def message(self, text):
        self.status.setText(text)
        self.status.setVisible(bool(text))

    # ── opening and closing ──────────────────────────────────────────────────

    def open_field(self, index, info, families, page, hold=False):
        """Take up a field: with a caret, or as an object when `hold` is set."""
        self._unload_fonts()
        self.original = info["text"]
        self.details = info["details"]
        self.runs = info["runs"]
        self.leading = 1.15
        self.region = index
        with QSignalBlocker(self.family):
            self.family.clear()
            self.family.addItems(families)
        largest = max(size for size, _ in self.details)
        # Fine enough that rounding to whole units never shows, without
        # laying out a poster headline tens of thousands of units tall.
        units = max(1., min(20., 4000 / largest))
        with QSignalBlocker(self.input):
            document = self.input.document()
            document.setUndoRedoEnabled(False)
            document.clear()
            self.input.units = units
            cursor = self.input.textCursor()
            for source, (text, family, bold, italic) in enumerate(self.runs):
                size, ink = self.details[source]
                cursor.insertText(text, self._format(source, family, bold, italic, size, ink))
            self._space_lines()
            document.setUndoRedoEnabled(True)
        self.original_formats = self._formats()
        self.input.setReadOnly(False)
        self.input.open(info["frame"], page, units)
        self.set_editing(not hold)
        self.message("")
        AppState.get().history_changed.emit()

    def set_editing(self, enabled):
        self.input.set_editing(enabled)
        if not enabled:
            self.message(tr("Ziehen oder Pfeiltasten verschieben das Textfeld, die Ecken ändern "
                            "die Größe, die Griffe an den Seiten die Breite. Klick in den Text "
                            "zum Bearbeiten."))
        elif not self.has_draft():
            self.message("")
        self._sync_controls()

    def lifted(self, layout, fonts, art, directory):
        """The page can now be shown without this text: take the exact measures."""
        self._load_fonts([name and os.path.join(directory, name) for name in fonts])
        untouched = not self.input.document().isUndoAvailable()
        self.leading = layout["leading"]
        cursor = QTextCursor(self.input.document())
        if untouched:
            self.input.document().setUndoRedoEnabled(False)
        else:
            cursor.joinPreviousEditBlock()
        self._restyle(cursor, 0, self.input.document().characterCount() - 1)
        self._space_lines(cursor)
        if not untouched:
            cursor.endEditBlock()
        self.input.set_layout(layout)
        if untouched:
            self._find_soft_breaks()
            self.input.document().setUndoRedoEnabled(True)
        if art is not None:
            field = art["fields"][0]
            self.input.picture = QPixmap(os.path.join(directory, field["picture"]))
            x0, y0, x1, y1 = field["box"]
            self.input.picture_box = QRectF(x0, y0, x1 - x0, y1 - y0)
        self.input.place()

    def set_group(self, count, objects=False):
        self.group = count
        self.objects = objects
        if count == 1:
            self.message(tr("Ziehen oder Pfeiltasten verschieben das Objekt, die Ecken ändern "
                            "die Größe. Mit Umschalt lässt es sich verzerren."))
        elif count:
            self.message(tr("{n} Elemente ausgewählt. Ziehen oder Pfeiltasten verschieben sie "
                            "zusammen, die Ecken ändern die Größe.").format(n=count))
        self._sync_controls()
        AppState.get().history_changed.emit()

    def close_field(self, linger=False):
        """Let go of the field. It can stay in view until the page has drawn it."""
        self.region = self.original = None
        self.set_busy(False)
        if linger:
            self.input.finish()
        else:
            self.input.close_field()
        self._sync_controls()
        AppState.get().history_changed.emit()

    # ── fonts ────────────────────────────────────────────────────────────────

    def _load_fonts(self, paths):
        """The page's own fonts, so that the text does not change its face."""
        loaded = {}
        for source, path in enumerate(paths):
            if path is None:
                continue
            if path not in loaded:
                ident = QFontDatabase.addApplicationFont(path)
                names = QFontDatabase.applicationFontFamilies(ident) if ident >= 0 else []
                if ident >= 0:
                    self._font_ids.append(ident)
                loaded[path] = names[0] if names else None
            if loaded[path]:
                self._page_fonts[source] = loaded[path]

    def _unload_fonts(self):
        for ident in self._font_ids:
            QFontDatabase.removeApplicationFont(ident)
        self._font_ids = []
        self._page_fonts = {}

    def _font(self, source, family, bold, italic, size):
        if (family, bold, italic) == tuple(self.runs[source][1:]) and source in self._page_fonts:
            font = QFont()
            font.setFamilies([self._page_fonts[source]])
            font.setBold(bold)
            font.setItalic(italic)
        else:
            font = qt_font(family, bold, italic)
        font.setPixelSize(max(1, round(size * self.input.units)))
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        return font

    def _format(self, source, family, bold, italic, size, ink):
        fmt = QTextCharFormat()
        fmt.setFont(self._font(source, family, bold, italic, size))
        fmt.setForeground(QColor.fromRgb(ink))
        for key, value in ((_SOURCE_RUN, source), (_POINT_SIZE, float(size)), (_INK, ink),
                           (_FAMILY, family), (_BOLD, bool(bold)), (_ITALIC, bool(italic))):
            fmt.setProperty(key, value)
        return fmt

    def _style(self, fmt):
        """(source run, family, bold, italic, size, colour) of some text."""
        if not fmt.hasProperty(_FAMILY):
            # Typed into an emptied field, where Qt has no format left.
            return (0, *self.runs[0][1:], *self.details[0])
        return tuple(fmt.property(key) for key in
                     (_SOURCE_RUN, _FAMILY, _BOLD, _ITALIC, _POINT_SIZE, _INK))

    def _restyle(self, cursor, start, end, **changes):
        """Change the style of a range, keeping what each part has of its own."""
        parts = []
        block = self.input.document().findBlock(start)
        while block.isValid() and block.position() <= end:
            it = block.begin()
            while not it.atEnd():
                piece = it.fragment()
                a, b = max(start, piece.position()), min(end, piece.position() + piece.length())
                if a < b:
                    parts.append((a, b, piece.charFormat()))
                it += 1
            block = block.next()
        for a, b, fmt in parts:
            cursor.setPosition(a)
            cursor.setPosition(b, cursor.MoveMode.KeepAnchor)
            cursor.setCharFormat(self._changed(fmt, changes))

    def _changed(self, fmt, changes):
        names = "source", "family", "bold", "italic", "size", "ink"
        return self._format(**{**dict(zip(names, self._style(fmt))), **changes})

    def _space_lines(self, cursor=None):
        cursor = cursor or QTextCursor(self.input.document())
        block = self.input.document().begin()
        while block.isValid():
            sizes, it = [], block.begin()
            while not it.atEnd():
                sizes.append(self._style(it.fragment().charFormat())[4])
                it += 1
            size = max(sizes, default=self._style(block.charFormat())[4])
            height = self.leading * size * self.input.units
            if abs(block.blockFormat().lineHeight() - height) > .01:
                fmt = QTextBlockFormat()
                fmt.setLineHeight(height, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
                cursor.setPosition(block.position())
                cursor.mergeBlockFormat(fmt)
            block = block.next()

    # ── paragraphs ───────────────────────────────────────────────────────────

    def _next_word_fits(self, block):
        """Whether the next line's first word would have had room on this one."""
        following = block.next().text().split()
        layout = block.layout()
        if not following or not layout.lineCount():
            return False
        line = layout.lineAt(layout.lineCount() - 1)
        font = block.next().begin().fragment().charFormat().font()
        width = QFontMetricsF(font).horizontalAdvance(" " + following[0])
        return line.naturalTextWidth() + width < self.input.wrap * self.input.units * .97

    def _find_soft_breaks(self):
        """A PDF stores lines, not paragraphs. A line that ends because the
        next word did not fit belongs to the same paragraph."""
        if self.input.rtl:
            return
        block = self.input.document().begin()
        while block.next().isValid():
            if block.text().strip() and block.next().text().strip() and not self._next_word_fits(block):
                fmt = QTextBlockFormat()
                fmt.setProperty(SOFT_BREAK, True)
                QTextCursor(block.next()).mergeBlockFormat(fmt)
            block = block.next()

    def _soft_blocks(self):
        block = self.input.document().begin().next()
        while block.isValid():
            if block.blockFormat().property(SOFT_BREAK):
                yield block
            block = block.next()

    def _reflow(self, force=False):
        """Let a paragraph run on once its lines no longer end where they did."""
        soft = list(self._soft_blocks())
        if not soft or not force and not any(
                block.previous().layout().lineCount() > 1 or self._next_word_fits(block.previous())
                for block in soft):
            return
        cursor = QTextCursor(self.input.document())
        cursor.joinPreviousEditBlock()
        for position in reversed([block.position() for block in soft]):
            before = self.input.document().findBlock(position - 1).text()
            after = self.input.document().findBlock(position).text()
            cursor.setPosition(position)
            fmt = cursor.charFormat()
            cursor.setPosition(position - 1, cursor.MoveMode.KeepAnchor)
            divided = len(before) > 1 and before[-1] in "-\u2010\u00ad" and before[-2].isalpha()
            if divided and after[:1].islower():
                cursor.setPosition(position - 2, cursor.MoveMode.KeepAnchor)
                cursor.removeSelectedText()
            elif before.endswith((" ", "-")):
                cursor.removeSelectedText()
            else:
                cursor.insertText(" ", fmt)
        cursor.endEditBlock()

    # ── reading and changing the text ────────────────────────────────────────

    def _fragments(self, selection=False):
        cursor = self.input.textCursor()
        if selection and not cursor.hasSelection() and self.input.editing:
            yield "", cursor.charFormat()
            return
        selection = selection and cursor.hasSelection()
        block = self.input.document().begin()
        while block.isValid():
            if block.blockNumber() and not selection:
                yield "\n", block.charFormat()
            it = block.begin()
            while not it.atEnd():
                fragment = it.fragment()
                if not selection or (fragment.position() < cursor.selectionEnd()
                                     and fragment.position() + fragment.length() > cursor.selectionStart()):
                    yield fragment.text().replace("\u2028", "\n"), fragment.charFormat()
                it += 1
            block = block.next()

    def _formats(self, selection=False):
        runs, last = [], None
        for text, fmt in self._fragments(selection):
            # A line break has no look of its own.
            style = last if text == "\n" and last else self._style(fmt)
            last = style
            source, family, bold, italic, size, ink = style
            runs.append((text, source, family, bold, italic, size, ink))
        return runs

    def _change(self, focus=True, **changes):
        if self.region is None:
            return
        if not self.input.editing:
            # Choosing a font for a selected field changes all of it.
            self.command.emit("edit")
            self.input.selectAll()
        cursor = self.input.textCursor()
        if cursor.hasSelection():
            start, end = cursor.selectionStart(), cursor.selectionEnd()
            edit = QTextCursor(self.input.document())
            edit.beginEditBlock()
            self._restyle(edit, start, end, **changes)
            self._space_lines(edit)
            edit.endEditBlock()
            self._reflow()
        else:
            cursor.setCharFormat(self._changed(cursor.charFormat(), changes))
            self.input.setTextCursor(cursor)
        if focus:
            self.input.setFocus()
        self._sync_controls()

    def _change_size(self, size):
        if size > 0:
            self._change(focus=False, size=size)
        else:
            self._sync_format()

    def _choose_color(self):
        color = QColorDialog.getColor(QColor.fromRgb(self.ink or 0), self, tr("Textfarbe"))
        if color.isValid():
            self._change_color(color.rgb() & 0xffffff)

    def _change_color(self, ink):
        self._change(ink=ink)

    def _show_ink(self, ink):
        if hasattr(self, "ink") and self.ink == ink:
            return
        self.ink = ink
        value = tr("Gemischt") if ink is None else f"#{ink:06X}"
        self.color.setToolTip(tr("Textfarbe") + "  " + value)
        self.color.setText("±" if ink is None else "")
        self.color.setStyleSheet("" if ink is None else
                                 f"QPushButton#textStyle{{background:{value};margin:5px;"
                                 "min-height:20px;border-radius:4px;}")

    def _sync_format(self):
        if self.region is None:
            return
        runs = self._formats(selection=True)
        families = {run[2] for run in runs}
        with QSignalBlocker(self.family):
            self.family.setCurrentIndex(self.family.findText(families.pop()) if len(families) == 1 else -1)
        sizes = {round(run[5], 2) for run in runs}
        with QSignalBlocker(self.size):
            self.size.setValue(sizes.pop() if len(sizes) == 1 else 0)
        inks = {run[6] for run in runs}
        self._show_ink(inks.pop() if len(inks) == 1 else None)
        for button, column, label in ((self.bold, 3, tr("F")), (self.italic, 4, tr("K"))):
            values = {run[column] for run in runs}
            button.setChecked(values == {True})
            button.setText(label if len(values) <= 1 else label + "±")

    def _change_family(self, index):
        if index >= 0:
            self._change(family=self.family.itemText(index))

    def _change_style(self, checked):
        self._change(**{"bold" if self.sender() is self.bold else "italic": checked})

    def moved(self):
        return (not self.input.shift.isNull() or self.input.set_width is not None
                or self.input.scale != 1)

    def has_draft(self):
        return self.region is not None and (self.moved() or self._formats() != self.original_formats)

    def _draft_changed(self):
        if self.region is not None:
            self.message("")
            self._sync_controls()

    def _resized(self, finished):
        if self.input.set_width is not None:
            self._reflow(force=True)
        self._sync_controls()

    def names(self):
        """What the actions are called for what is selected."""
        if self.group > 1:
            return {"cut": tr("Elemente ausschneiden"), "copy": tr("Elemente kopieren"),
                    "delete": tr("Elemente löschen")}
        if self.group and self.objects:
            return {"cut": tr("Objekt ausschneiden"), "copy": tr("Objekt kopieren"),
                    "delete": tr("Objekt löschen")}
        return {"cut": tr("Textfeld ausschneiden"), "copy": tr("Textfeld kopieren"),
                "delete": tr("Textfeld löschen")}

    def _sync_controls(self):
        opened = self.region is not None
        self.tools.setVisible(opened)
        self.actions.setVisible(opened and self.input.editing)
        self.copy_field.setVisible(opened or self.group > 0)
        self.delete_field.setVisible(opened or self.group > 0)
        names = self.names()
        self.copy_field.setText(names["copy"])
        self.delete_field.setText(names["delete"])
        self.paste_field.setEnabled(copied_field() is not None)
        self._sync_format()
        self.apply.setEnabled(not self.input.isReadOnly() and self.has_draft())

    def set_busy(self, busy):
        self.input.setReadOnly(busy)
        self.tools.setEnabled(not busy)
        self.cancel.setEnabled(not busy)
        self._sync_controls()
        AppState.get().history_changed.emit()

    def request(self):
        """(text, formats, place) for the PDF. Without formats the field is
        moved exactly as it is."""
        formats = self._formats()
        place = None
        if self.moved():
            shift, origin, scale = self.input.shift, self.input.origin, self.input.scale
            place = {"shift": (shift.x(), shift.y()), "anchor": (origin.x(), origin.y()),
                     "scale": (scale, scale), "width": self.input.wrap * scale}
        if formats == self.original_formats and self.input.set_width is None:
            return None, None, place
        formats = [(*run[:5], run[5] * self.input.scale, run[6]) for run in formats]
        return "".join(run[0] for run in formats), formats, place

    def _run_command(self, name):
        if name in ("bold", "italic"):
            getattr(self, name).click()
        elif name == "apply":
            self.apply.click()
        else:
            self.command.emit(name)
