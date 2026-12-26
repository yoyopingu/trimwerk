"""The panel for editing page text. The text itself is edited on the page."""
import os
import re
import shutil
import tempfile
from typing import NamedTuple

from PyQt6.QtCore import QMimeData, QRectF, QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor, QFont, QFontDatabase, QFontMetricsF, QPixmap, QTextBlockFormat, QTextCharFormat,
    QTextCursor, QTextFormat,
)
from PyQt6.QtWidgets import (
    QApplication, QColorDialog, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QMenu, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from tools.app_state import AppState
from tools.font_picker import FontPicker, qt_font
from tools.i18n import tr
from tools.theme import _TV, _register_themed
from tools.viewer.edit_buttons import GlyphButton
from tools.viewer.text_frame import SOFT_BREAK, TextFrame


_SOURCE_RUN = QTextFormat.Property.UserProperty.value
_POINT_SIZE = _SOURCE_RUN + 1
_INK = _SOURCE_RUN + 2
_FAMILY = _SOURCE_RUN + 3
_BOLD = _SOURCE_RUN + 4
_ITALIC = _SOURCE_RUN + 5
_UNDERLINED = _SOURCE_RUN + 6
_RAISED = _SOURCE_RUN + 7
_SPACING = _SOURCE_RUN + 8      # between letters, in points
_STRETCH = _SOURCE_RUN + 9      # the width of the letters, in percent
# Of the paragraphs. Clear of SOFT_BREAK, which is also one of theirs.
_LEADING = _SOURCE_RUN + 30
_GAP = _SOURCE_RUN + 31
_LIST = _SOURCE_RUN + 32
_INDENT = _SOURCE_RUN + 33
_ALIGNMENTS = {"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
               "right": Qt.AlignmentFlag.AlignRight, "justify": Qt.AlignmentFlag.AlignJustify}
_LIST_SIGN = re.compile(r"(?:•|\d+\.) {2}")
NEW = -2                # the number of a field that is not on the page yet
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
    adding = pyqtSignal(str)            # "text" or "image", or "" to stop

    def __init__(self, canvas, parent=None):
        super().__init__(parent)
        self.canvas = canvas
        self.original = self.region = None
        self.group = 0          # how many elements are selected as objects
        self.objects = 0        # and how many are others than text fields
        self.image = False
        self._font_ids = []
        self._page_fonts = {}
        self.setObjectName("pageTextEditor")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        # All of it does not fit beside a page in a low window.
        scroll = QScrollArea()
        scroll.setObjectName("textEditorScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("textEditorContent")
        scroll.setWidget(content)
        outer.addWidget(scroll)
        layout = QVBoxLayout(content)
        self.setFixedWidth(232)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        title = QLabel(tr("Seite bearbeiten"))
        title.setObjectName("textEditorTitle")
        layout.addWidget(title)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        add = QHBoxLayout()
        add.setSpacing(6)
        layout.addLayout(add)
        self.add_text = QPushButton(tr("+ Text"))
        self.add_image = QPushButton(tr("+ Bild"))
        for button, kind, label in ((self.add_text, "text", tr("Text hinzufügen")),
                                    (self.add_image, "image", tr("Bild hinzufügen"))):
            button.setObjectName("secondaryBtn")
            button.setCheckable(True)
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.clicked.connect(lambda checked, kind=kind: self.adding.emit(kind if checked else ""))
            add.addWidget(button)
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
        self.size.setKeyboardTracking(False)
        self.size.valueChanged.connect(self._change_size)
        size_label = QLabel(tr("Schriftgröße"))
        size_label.setBuddy(self.size)
        tools.addWidget(size_label)
        sized = QHBoxLayout()
        sized.setSpacing(5)
        sized.addWidget(self.size, 1)
        tools.addLayout(sized)
        tools.addLayout(bar)
        bar.addStretch()
        self.bold = QPushButton(tr("F"))
        self.italic = QPushButton(tr("K"))
        self.underline = QPushButton(tr("U"))
        self.superscript = QPushButton("x²")
        self.subscript = QPushButton("x₂")
        self.color = QPushButton()
        for button, label in ((self.bold, tr("Fett")), (self.italic, tr("Kursiv")),
                              (self.underline, tr("Unterstrichen")),
                              (self.superscript, tr("Hochgestellt")),
                              (self.subscript, tr("Tiefgestellt")),
                              (self.color, tr("Textfarbe"))):
            button.setObjectName("textStyle")
            button.setAccessibleName(label)
            button.setToolTip(label)
            if button is self.color:
                button.setFixedWidth(36)
                sized.addWidget(button)
            else:
                button.setFixedWidth(32)
                bar.insertWidget(bar.count() - 1, button)
        self._styles = {self.bold: "bold", self.italic: "italic", self.underline: "underlined",
                        self.superscript: "raised", self.subscript: "raised"}
        for button in self._styles:
            button.setCheckable(True)
            button.clicked.connect(self._change_style)
        self.bold.setStyleSheet("font-weight:bold;")
        self.italic.setStyleSheet("font-style:italic;")
        self.underline.setStyleSheet("text-decoration:underline;")
        row = QHBoxLayout()
        row.setSpacing(5)
        tools.addLayout(row)
        self.aligns = {}
        self.lists = {}
        for glyph, label in (("left", tr("Linksbündig")), ("center", tr("Zentriert")),
                             ("right", tr("Rechtsbündig")), ("justify", tr("Blocksatz")),
                             ("bullet", tr("Aufzählung")), ("number", tr("Nummerierte Liste"))):
            button = GlyphButton(glyph, label)
            button.setCheckable(True)
            row.addWidget(button)
            if glyph in _ALIGNMENTS:
                self.aligns[glyph] = button
                button.clicked.connect(lambda _checked, name=glyph: self._change_paragraphs(align=name))
            else:
                self.lists[glyph] = button
                button.clicked.connect(lambda checked, name=glyph: self._change_list(checked and name))
        row.addStretch()
        spacing = QGridLayout()
        spacing.setHorizontalSpacing(6)
        spacing.setVerticalSpacing(4)
        tools.addLayout(spacing)
        self.line_spacing, self.paragraph_gap = QDoubleSpinBox(), QDoubleSpinBox()
        for column, (box, label, top, step, suffix) in enumerate((
                (self.line_spacing, tr("Zeilenabstand"), 10, .05, ""),
                (self.paragraph_gap, tr("Absatzabstand"), 500, 1, " pt"))):
            caption = QLabel(label)
            caption.setBuddy(box)
            box.setAccessibleName(label)
            box.setRange(.5 if box is self.line_spacing else 0, top)
            box.setSingleStep(step)
            box.setDecimals(2 if box is self.line_spacing else 1)
            box.setSuffix(suffix)
            box.setKeyboardTracking(False)
            spacing.addWidget(caption, 0, column)
            spacing.addWidget(box, 1, column)
        self.line_spacing.valueChanged.connect(lambda value: self._change_paragraphs(leading=value))
        self.paragraph_gap.valueChanged.connect(lambda value: self._change_paragraphs(gap=value))
        self.letter_spacing, self.letter_width = QDoubleSpinBox(), QDoubleSpinBox()
        for column, (box, label, low, high, step, suffix) in enumerate((
                (self.letter_spacing, tr("Zeichenabstand"), -50, 200, .1, " pt"),
                (self.letter_width, tr("Zeichenbreite"), 10, 500, 1, " %"))):
            caption = QLabel(label)
            caption.setBuddy(box)
            box.setAccessibleName(label)
            box.setRange(low - 1, high)
            box.setSpecialValueText("—")        # the lowest value: they differ
            box.setSingleStep(step)
            box.setDecimals(2 if box is self.letter_spacing else 0)
            box.setSuffix(suffix)
            box.setKeyboardTracking(False)
            spacing.addWidget(caption, 2, column)
            spacing.addWidget(box, 3, column)
        self.letter_spacing.valueChanged.connect(lambda value: self._change_letters(spacing=value))
        self.letter_width.valueChanged.connect(lambda value: self._change_letters(stretch=round(value)))
        self.color.clicked.connect(self._choose_color)
        self.actions = QWidget()
        self.actions.setObjectName("textActions")
        actions = QVBoxLayout(self.actions)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        layout.addWidget(self.actions)
        self._build_arrangement(layout)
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
        self.input.typed.connect(self._typed)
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

    def _build_arrangement(self, layout):
        """What can be done to images and drawings, and to several elements."""
        self.arrangement = QWidget()
        self.arrangement.setObjectName("textActions")
        column = QVBoxLayout(self.arrangement)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        layout.addWidget(self.arrangement)
        row = QHBoxLayout()
        row.setSpacing(5)
        column.addLayout(row)
        self.object_buttons = {}
        for glyph, name, label in (
                ("down", "flip_down", tr("Vertikal spiegeln")),
                ("across", "flip_across", tr("Horizontal spiegeln")),
                ("turn_left", "turn_left", tr("Nach links drehen")),
                ("turn_right", "turn_right", tr("Nach rechts drehen")),
                ("crop", "crop", tr("Bild zuschneiden")),
                ("replace", "replace", tr("Bild ersetzen"))):
            button = self.object_buttons[name] = GlyphButton(glyph, label)
            button.clicked.connect(lambda _checked, name=name: self.command.emit(name))
            row.addWidget(button)
        self.crop = self.object_buttons["crop"]
        self.crop.setCheckable(True)
        row.addStretch()
        self.menus = {}
        for name, label in (("align", tr("Objekte ausrichten")), ("arrange", tr("Objekte anordnen"))):
            button = self.menus[name] = QPushButton(label)
            button.setObjectName("secondaryBtn")
            menu = QMenu(button)
            for what, title in self.choices(name):
                menu.addAction(title).triggered.connect(
                    lambda _checked, what=what: self.command.emit(what))
            button.setMenu(menu)
            column.addWidget(button)

    @staticmethod
    def choices(name):
        if name == "align":
            return (("align_left", tr("Links")), ("align_center", tr("Vertikale Mitte")),
                    ("align_right", tr("Rechts")), ("align_top", tr("Oben")),
                    ("align_middle", tr("Horizontale Mitte")), ("align_bottom", tr("Unten")))
        return (("arrange_forward", tr("Eine Ebene nach vorn")),
                ("arrange_backward", tr("Eine Ebene nach hinten")),
                ("arrange_front", tr("In den Vordergrund")), ("arrange_back", tr("In den Hintergrund")))

    def _apply_theme(self):
        palette = _TV
        self.setStyleSheet(
            f"QWidget#pageTextEditor{{background:{palette['panel_bg']};"
            f"border-right:1px solid {palette['border']};}}"
            "QLabel#textEditorTitle{font-weight:600;}"
            "QScrollArea#textEditorScroll,QWidget#textEditorContent,"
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
        self.region = index
        style = info["style"]
        self._own = "width" in style        # its paragraphs are known, not guessed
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
                marks = info["marks"][source] if info.get("marks") else ()
                cursor.insertText(text, self._format(source, family, bold, italic, size, ink, *marks))
            if index == NEW:
                cursor.setBlockCharFormat(self._format(0, *self.runs[0][1:], *self.details[0]))
                cursor.setCharFormat(cursor.blockCharFormat())
                self.input.setTextCursor(cursor)
            self._set_paragraphs(cursor, align=style["align"], leading=style["leading"], gap=style["gap"])
            for number, indent in enumerate(style["indents"]):
                block = document.findBlockByNumber(number)
                if indent and block.isValid():
                    self._indent(cursor, block, "bullet" if block.text().startswith("•") else "number",
                                 indent)
            document.setUndoRedoEnabled(True)
        self._blocks = document.blockCount()
        self.original_formats, self.original_paragraphs = self._formats(), self.paragraphs()
        self.input.setReadOnly(False)
        self.input.open(info["frame"], page, units, bool(style.get("fixed")))
        if index == NEW:
            self.input.wrap = info["frame"]["wrap"]
            self.input.baseline = info["frame"]["baseline"]
            self.input.text_shown = True
            self.input.item.setTextWidth(self.input.wrap * units)
        self.set_editing(not hold)
        self.message("")
        AppState.get().history_changed.emit()

    def set_editing(self, enabled):
        self.input.set_editing(enabled)
        if not enabled:
            self.message(tr("Ziehen oder Pfeiltasten verschieben das Textfeld, die Griffe ändern "
                            "den Rahmen, der runde Griff dreht ihn. Die Schriftgröße bleibt "
                            "gleich. Klick in den Text zum Bearbeiten."))
        elif not self.has_draft():
            self.message("")
        self._sync_controls()

    def lifted(self, layout, fonts, art, directory):
        """The page can now be shown without this text: take the exact measures."""
        self._load_fonts([name and os.path.join(directory, name) for name in fonts])
        untouched = not self.input.document().isUndoAvailable()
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
        if untouched and not self._own:
            self._find_soft_breaks()
            if self.paragraphs()["align"] == "justify":
                self._reflow(force=True)        # Qt leaves the last line of a paragraph ragged
        if untouched:
            self.original_formats, self.original_paragraphs = self._formats(), self.paragraphs()
            self._blocks = self.input.document().blockCount()
            self.input.document().setUndoRedoEnabled(True)
        if art is not None:
            field = art["fields"][0]
            self.input.picture = QPixmap(os.path.join(directory, field["picture"]))
            x0, y0, x1, y1 = field["box"]
            self.input.picture_box = QRectF(x0, y0, x1 - x0, y1 - y0)
        self.input.place()

    def set_group(self, count, objects=0, image=False):
        """`objects` of the elements are images or drawings. `image`: one image."""
        self.group = count
        self.objects = objects
        self.image = image
        if count == 1:
            self.message(tr("Ziehen oder Pfeiltasten verschieben das Objekt, die Ecken ändern "
                            "die Größe, die Griffe an den Seiten nur Breite oder Höhe. Der runde "
                            "Griff dreht es."))
        elif count:
            self.message(tr("{n} Elemente ausgewählt. Ziehen oder Pfeiltasten verschieben sie "
                            "zusammen, die Ecken ändern die Größe, der runde Griff dreht sie.").format(n=count))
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

    def _format(self, source, family, bold, italic, size, ink, underlined=False, raised=0,
                spacing=0., stretch=100):
        fmt = QTextCharFormat()
        font = self._font(source, family, bold, italic, size)
        if stretch != 100:
            font.setStretch(stretch)
        if spacing:
            # The width of the letters goes for the space between them as well.
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing,
                                  spacing * stretch / 100 * self.input.units)
        fmt.setFont(font)
        fmt.setForeground(QColor.fromRgb(ink))
        fmt.setFontUnderline(bool(underlined))
        fmt.setVerticalAlignment((QTextCharFormat.VerticalAlignment.AlignNormal,
                                  QTextCharFormat.VerticalAlignment.AlignSuperScript,
                                  QTextCharFormat.VerticalAlignment.AlignSubScript)[raised])
        for key, value in ((_UNDERLINED, bool(underlined)), (_RAISED, int(raised)),
                           (_SPACING, float(spacing)), (_STRETCH, int(stretch)),
                           (_SOURCE_RUN, source), (_POINT_SIZE, float(size)), (_INK, ink),
                           (_FAMILY, family), (_BOLD, bool(bold)), (_ITALIC, bool(italic))):
            fmt.setProperty(key, value)
        return fmt

    def _style(self, fmt):
        """(source run, family, bold, italic, size, colour, underlined, raised,
        letter spacing, letter width)."""
        if not fmt.hasProperty(_FAMILY):
            # Typed into an emptied field, where Qt has no format left.
            return (0, *self.runs[0][1:], *self.details[0], False, 0, 0., 100)
        return tuple(fmt.property(key) for key in
                     (_SOURCE_RUN, _FAMILY, _BOLD, _ITALIC, _POINT_SIZE, _INK, _UNDERLINED, _RAISED,
                      _SPACING, _STRETCH))

    def _restyle(self, cursor, start, end, **changes):
        """Change the style of a range, keeping what each part has of its own."""
        parts = []
        block = self.input.document().findBlock(start)
        while block.isValid() and block.position() <= end:
            it = block.begin()
            sign = _LIST_SIGN.match(block.text()) if block.blockFormat().property(_LIST) else None
            if sign and ("underlined" in changes or "raised" in changes):
                start = max(start, block.position() + sign.end())       # not the dot of a list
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
        names = "source", "family", "bold", "italic", "size", "ink", "underlined", "raised", "spacing", "stretch"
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
            own = block.blockFormat()
            height = own.property(_LEADING) * size * self.input.units
            gap = own.property(_GAP) * self.input.units if block.next().isValid() else 0.
            if abs(own.lineHeight() - height) > .01 or abs(own.bottomMargin() - gap) > .01:
                fmt = QTextBlockFormat()
                fmt.setBottomMargin(gap)
                fmt.setLineHeight(height, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
                cursor.setPosition(block.position())
                cursor.mergeBlockFormat(fmt)
            block = block.next()

    # ── paragraphs ───────────────────────────────────────────────────────────

    def paragraphs(self):
        """The look of the paragraphs, for the PDF."""
        document = self.input.document()
        first = document.begin().blockFormat()
        shown = first.alignment() & Qt.AlignmentFlag.AlignHorizontal_Mask
        align = next((name for name, value in _ALIGNMENTS.items() if value == shown), "left")
        indents = [document.findBlockByNumber(i).blockFormat().property(_INDENT) or 0
                   for i in range(document.blockCount())]
        return {"align": align, "leading": first.property(_LEADING), "gap": first.property(_GAP),
                "indents": indents if any(indents) else []}

    def _set_paragraphs(self, cursor, align=None, leading=None, gap=None):
        fmt = QTextBlockFormat()
        if align is not None:
            fmt.setAlignment(_ALIGNMENTS[align])
        for key, value in ((_LEADING, leading), (_GAP, gap)):
            if value is not None:
                fmt.setProperty(key, float(value))
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.mergeBlockFormat(fmt)
        cursor.clearSelection()
        self._space_lines(cursor)

    def _begin_change(self, aligned=False):
        """To change paragraphs they have to be whole, and to align them their
        width settled."""
        if not self.input.editing:
            self.command.emit("edit")
        self._reflow(force=True)
        if aligned:
            # A new text grows with every letter. It needs room to go on.
            self.input.fix_width(min(self.input.wrap, 150.) if self.region == NEW else 0)
        cursor = QTextCursor(self.input.document())
        cursor.beginEditBlock()
        return cursor

    def _end_change(self, cursor):
        cursor.endEditBlock()
        self._blocks = self.input.document().blockCount()
        self.input.place()
        self.input.setFocus()
        self._sync_controls()

    def _change_paragraphs(self, **changes):
        if self.region is not None:
            cursor = self._begin_change("align" in changes)
            self._set_paragraphs(cursor, **changes)
            self._end_change(cursor)

    def _indent(self, cursor, block, kind, indent):
        fmt = QTextBlockFormat()
        fmt.setLeftMargin(indent * self.input.units)
        fmt.setTextIndent(-indent * self.input.units)
        fmt.setProperty(_LIST, kind or "")
        fmt.setProperty(_INDENT, float(indent))
        cursor.setPosition(block.position())
        cursor.mergeBlockFormat(fmt)

    def _change_list(self, kind):
        if self.region is None:
            return
        cursor = self._begin_change()
        chosen, document = self.input.textCursor(), self.input.document()
        first = document.findBlock(chosen.selectionStart()).blockNumber()
        last = document.findBlock(chosen.selectionEnd()).blockNumber()
        for number in range(first, last + 1):
            self._indent(cursor, document.findBlockByNumber(number), kind, 0)
        self._sign_lists(cursor)
        self._end_change(cursor)

    def _sign_lists(self, cursor):
        """Give the items of a list their dots or numbers, and no others one."""
        document, count = self.input.document(), 0
        for number in range(document.blockCount()):
            block = document.findBlockByNumber(number)
            fmt = block.blockFormat()
            kind = fmt.property(_LIST)
            if kind is None:
                count = 0
                continue
            count = count + 1 if kind == "number" else 0
            sign = {"bullet": "•  ", "number": f"{count}.  "}.get(kind, "")
            found = _LIST_SIGN.match(block.text())
            if (found.group() if found else "") != sign:
                cursor.setPosition(block.position() + bool(block.text()))
                look = cursor.charFormat() if block.text() else block.charFormat()
                cursor.setPosition(block.position())
                if found:
                    cursor.setPosition(block.position() + found.end(), cursor.MoveMode.KeepAnchor)
                cursor.insertText(sign, self._changed(look, {"underlined": False, "raised": 0}))
                block = document.findBlockByNumber(number)
            if sign:
                cursor.setPosition(block.position() + 1)
                font = cursor.charFormat().font()
                width = QFontMetricsF(font).horizontalAdvance(sign) / self.input.units
            else:
                width = 0
            if abs((fmt.property(_INDENT) or 0) - width) > .001:
                self._indent(cursor, block, kind, width)

    def _typed(self):
        self._reflow()
        document = self.input.document()
        grown, self._blocks = document.blockCount() - self._blocks, document.blockCount()
        blocks = [document.findBlockByNumber(i) for i in range(document.blockCount())]
        if not any(block.blockFormat().property(_LIST) for block in blocks):
            return
        cursor = QTextCursor(document)
        cursor.joinPreviousEditBlock()
        here = self.input.textCursor().block()
        ended = here.previous()
        if (grown == 1 and not here.text() and ended.blockFormat().property(_LIST)
                and _LIST_SIGN.fullmatch(ended.text())):
            # Enter on an item without text ends the list.
            cursor.setPosition(ended.position())
            cursor.setPosition(here.position(), cursor.MoveMode.KeepAnchor)
            cursor.removeSelectedText()
            self._indent(cursor, cursor.block(), "", 0)
        elif grown <= 0:
            for block in blocks:
                if block.blockFormat().property(_LIST) and not _LIST_SIGN.match(block.text()):
                    self._indent(cursor, block, "", 0)      # its sign was deleted
        self._sign_lists(cursor)
        cursor.endEditBlock()
        self._blocks = document.blockCount()
        self._sync_controls()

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
            runs.append((text, *style))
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

    def _change_letters(self, **change):
        ((name, value),) = change.items()
        box = self.letter_spacing if name == "spacing" else self.letter_width
        if value > box.minimum():
            self._change(focus=False, **change)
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
        runs = [run for run in runs if not _LIST_SIGN.fullmatch(run[0])] or runs
        families = {run[2] for run in runs}
        with QSignalBlocker(self.family):
            self.family.setCurrentIndex(self.family.findText(families.pop()) if len(families) == 1 else -1)
        sizes = {round(run[5], 2) for run in runs}
        with QSignalBlocker(self.size):
            self.size.setValue(sizes.pop() if len(sizes) == 1 else 0)
        for box, column in ((self.letter_spacing, 9), (self.letter_width, 10)):
            values = {round(run[column], 2) for run in runs}
            with QSignalBlocker(box):
                box.setValue(values.pop() if len(values) == 1 else box.minimum())
            box.setEnabled(not self.input.rtl)      # letters that are joined
        inks = {run[6] for run in runs}
        self._show_ink(inks.pop() if len(inks) == 1 else None)
        shown = self.paragraphs()
        for name, button in self.aligns.items():
            button.setChecked(name == shown["align"])
        kind = self.input.textCursor().blockFormat().property(_LIST)
        for name, button in self.lists.items():
            button.setChecked(name == kind)
        for box, value in ((self.line_spacing, shown["leading"]), (self.paragraph_gap, shown["gap"])):
            with QSignalBlocker(box):
                box.setValue(value or 0)
        self.superscript.setChecked({run[8] for run in runs} == {1})
        self.subscript.setChecked({run[8] for run in runs} == {-1})
        for button, column, label in ((self.bold, 3, tr("F")), (self.italic, 4, tr("K")),
                                      (self.underline, 7, tr("U"))):
            values = {run[column] for run in runs}
            button.setChecked(values == {True})
            button.setText(label if len(values) <= 1 else label + "±")

    def _change_family(self, index):
        if index >= 0:
            self._change(family=self.family.itemText(index))

    def _change_style(self, checked):
        button = self.sender()
        if button in (self.superscript, self.subscript):
            checked = 0 if not checked else 1 if button is self.superscript else -1
        self._change(**{self._styles[button]: checked})

    def moved(self):
        return (not self.input.shift.isNull() or self.input.set_width is not None
                or bool(self.input.turned()))

    def has_draft(self):
        if self.region == NEW:
            return bool(self.input.toPlainText().strip())
        return self.region is not None and (self.moved() or self._retyped())

    def _retyped(self):
        return (self._formats() != self.original_formats
                or self.paragraphs() != self.original_paragraphs)

    def _draft_changed(self):
        if self.region is not None:
            if self.input.editing:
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
        self.copy_field.setVisible(opened and self.region != NEW or self.group > 0)
        self.delete_field.setVisible(opened and self.region != NEW or self.group > 0)
        only_objects = self.group > 0 and self.objects == self.group
        self.arrangement.setVisible(only_objects or self.group > 1)
        for name, button in self.object_buttons.items():
            button.setVisible(only_objects)
            button.setEnabled(name not in ("crop", "replace") or self.image)
        if (opened or self.group) and not self.image:
            self.crop.setChecked(False)     # with nothing held, a crop can be on its way
        self.menus["align"].setVisible(self.group > 1)
        self.menus["arrange"].setVisible(only_objects)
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
        """What to have written into the PDF. Without formats the field is
        moved and turned exactly as it is."""
        field, place = self.input, None
        if not self._retyped() and field.set_width is None and self.region != NEW:
            by = field.moved_by()
            return {"place": {"matrices": [
                [by.m11(), by.m12(), by.m21(), by.m22(), by.dx(), by.dy()]]}}
        if self.moved():
            place = {"shift": (field.shift.x(), field.shift.y()), "turn": field.turned(),
                     "width": field.wrap}
        formats = self._formats()
        height = field.set_height
        if height is None and field.set_width is None and field.fixed:
            height = field.height
        changes = {"replacement": "".join(run[0] for run in formats), "formats": formats,
                   "style": {**self.paragraphs(), "height": height,
                             "fixed": field.fixed or field.set_width is not None}}
        if self.region == NEW:
            at = field.origin + field.shift
            return {**changes, "add": {"at": (at.x(), at.y()), "width": field.wrap,
                                       "baseline": field.baseline, "turn": field.turned()}}
        return {**changes, "place": place}

    def _run_command(self, name):
        if name in ("bold", "italic"):
            getattr(self, name).click()
        elif name == "apply":
            self.apply.click()
        else:
            self.command.emit(name)
