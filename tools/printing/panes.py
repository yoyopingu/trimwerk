"""
The print dialog's settings, as the operator sees them: which controls there
are, how they are laid out, and what they say.

Each group is a widget that knows only its own controls. What a change means
for the preview or for the job is decided in dialog.py.
"""
from PyQt6 import sip
from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QGridLayout,
                             QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QRadioButton, QScrollArea, QSizePolicy,
                             QSpinBox, QTabBar, QVBoxLayout, QWidget)

from tools.i18n import tr
from tools.printing import printers
from tools.printing.content import (
    DOCUMENT, DOCUMENT_AND_MARKUPS, DOCUMENT_AND_STAMPS, FORM_FIELDS_ONLY)
from tools.printing.spool import PAPER_PRINTER_DEFAULT, custom_paper_key
from tools.theme import _TV

LOADING_PRINTER_DEFAULTS = "Drucker-Standardeinstellungen werden geladen…"

_ORIENT_ICONS = {}


def _orient_icon(kind, on):
    """20×18 stroke icon for auto / portrait / landscape, concept `.orient`."""
    key = (kind, bool(on), _TV["acc"], _TV["dim"])
    cached = _ORIENT_ICONS.get(key)
    if cached is not None:
        return cached
    pm = QPixmap(20, 18)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor(_TV["acc"] if on else _TV["dim"])
    pen = QPen(color, 1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    if kind == 1:       # Hochformat
        p.drawRoundedRect(QRectF(6, 2, 8, 14), 1.2, 1.2)
    elif kind == 2:     # Querformat
        p.drawRoundedRect(QRectF(2, 5, 16, 9), 1.2, 1.2)
    else:               # Automatisch: page + two rotate ticks
        p.drawRoundedRect(QRectF(6, 3, 8, 11), 1.0, 1.0)
        left = QPainterPath()
        left.moveTo(3, 8)
        left.quadTo(3, 3, 6, 3)
        p.drawPath(left)
        p.drawLine(3, 5, 3, 8)
        p.drawLine(3, 8, 6, 8)
        right = QPainterPath()
        right.moveTo(17, 10)
        right.quadTo(17, 15, 14, 15)
        p.drawPath(right)
        p.drawLine(17, 13, 17, 10)
        p.drawLine(17, 10, 14, 10)
    p.end()
    icon = QIcon(pm)
    _ORIENT_ICONS[key] = icon
    return icon


class SettingsScroll(QScrollArea):
    """The dialog's settings pane, minus the mouse wheel.

    Scrolling the pane slid the controls out from under the cursor while
    the operator was reaching for the preview, where the wheel now walks
    the pages instead. The scrollbars stay: on a short screen the pane's
    content is taller than the viewport, and the last row is reached by
    dragging one — which is what _content_height() keeps possible by
    raising the pane's minimum to its size hint.
    """

    def wheelEvent(self, e):
        e.accept()   # handled by doing nothing: the pane stays put


class HandlingTabs(QTabBar):
    """The Größe / Poster / Mehrere / Broschüre strip, minus the wheel.

    QTabBar changes the current tab on a wheel event on its own, so the
    gesture switched handling modes while the operator was reaching for
    the preview — the pane's own SettingsScroll never even saw the
    event, because the tab bar consumed it first. The tabs stay clickable;
    only the wheel is taken away.
    """

    def wheelEvent(self, e):
        e.accept()   # handled by doing nothing: the tab stays selected


def _shrinkable(box, chars=14):
    """Let a combo shrink instead of forcing the dialog past the screen.

    The default policy sizes the box to its longest entry and then refuses to
    go narrower, which is what pushed the dpi box and the right-hand sheet
    options off a small monitor.
    """
    box.setSizeAdjustPolicy(
        QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(chars)


def _field_label(text):
    """Field label: left-aligned, flush to the preview."""
    label = QLabel(text)
    label.setStyleSheet(
        f"color:{_TV['text']};background:transparent;font-size:13px;")
    label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    label.setWordWrap(False)
    return label


def _pane_label(text):
    label = QLabel(text)
    label.setStyleSheet(f"color:{_TV['text']};background:transparent;")
    return label


def _flush(layout, spacing):
    """No margins of its own: the box around it already has them."""
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    return layout


def _packed_row(widgets):
    row = _flush(QHBoxLayout(), 16)
    for widget in widgets:
        row.addWidget(widget)
    row.addStretch()
    return row


def _spin(low, high, value, width, suffix=""):
    """The compact number box this dialog uses (see the 30 px rule in
    PrintDialog._setup)."""
    box = QSpinBox()
    box.setRange(low, high)
    box.setValue(value)
    box.setSuffix(suffix)
    box.setFixedWidth(width)
    box.setFixedHeight(30)
    return box


def booklet_sheet_count(pages):
    """Sheets in one saddle-stitched signature: four pages to a sheet."""
    return max(1, (pages + 3) // 4)


class _Pane(QWidget):
    """A named strip of controls, see-through so what it lies on shows behind it."""

    def __init__(self, name, style=None):
        super().__init__()
        # Qt draws the background and border of a stylesheet on a plain QWidget
        # only. A subclass has to ask for it.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName(name)
        self.setStyleSheet(style or f"QWidget#{name}{{background:transparent;}}")


class PrinterFields(QGridLayout):
    """The grid on top: printer, copies and colour."""

    def __init__(self):
        super().__init__()
        # Left-aligned, flush to the preview — not right-aligned against the
        # controls. 128px is enough for these three words and still lines the
        # controls up; 176px left a hole that pushed Bitmap and dpi off a
        # small screen.
        self.setContentsMargins(0, 0, 0, 0)
        self.setHorizontalSpacing(10)
        self.setVerticalSpacing(8)
        self.setColumnMinimumWidth(0, 128)
        self.setColumnStretch(0, 0)
        self.setColumnStretch(1, 1)
        for row in range(3):
            self.setRowMinimumHeight(row, 32)

        self.addWidget(_field_label(tr("Drucker")), 0, 0)
        printer_row = _flush(QHBoxLayout(), 10)
        self.printer_combo = QComboBox()
        _shrinkable(self.printer_combo, 10)
        printer_row.addWidget(self.printer_combo, 1)
        # Opens the driver's own window. CUPS has none, so there is no button.
        self.properties_btn = QPushButton(tr("Eigenschaften…"))
        self.properties_btn.setObjectName("secondaryBtn")
        self.properties_btn.setEnabled(False)
        self.properties_btn.setVisible(printers.WINDOWS)
        printer_row.addWidget(self.properties_btn)
        self.bitmap_check = QCheckBox(tr("Als Bitmap"))
        self.bitmap_dpi = QComboBox()
        for dpi in (150, 300, 600, 1200):
            self.bitmap_dpi.addItem(f"{dpi} dpi", dpi)
        self.bitmap_dpi.setCurrentIndex(1)          # 300 dpi
        self.bitmap_dpi.setFixedWidth(96)
        self.bitmap_dpi.setEnabled(False)
        self.bitmap_dpi.setStyleSheet(
            f"QComboBox:disabled{{color:{_TV['dim']};}}")
        self.bitmap_check.toggled.connect(self.bitmap_dpi.setEnabled)
        self.addLayout(printer_row, 0, 1)

        self.addWidget(_field_label(tr("Kopien")), 1, 0)
        copies_row = _flush(QHBoxLayout(), 10)
        self.copies_spin = _spin(1, 999, 1, 56)
        copies_row.addWidget(self.copies_spin)
        self.collate_sorted = QRadioButton("1,2,3,1,2,3")
        self.collate_grouped = QRadioButton("1,1,2,2,3,3")
        self._collate_group = QButtonGroup(self)
        self._collate_group.addButton(self.collate_sorted, 1)
        self._collate_group.addButton(self.collate_grouped, 0)
        self.collate_sorted.setChecked(True)
        copies_row.addWidget(self.collate_sorted)
        copies_row.addWidget(self.collate_grouped)
        copies_row.addStretch()
        self.addLayout(copies_row, 1, 1)

        self.addWidget(_field_label(tr("Farbe")), 2, 0)
        self.color_combo = QComboBox()
        # "Drucker-Standard" sends no colour option at all, so the queue's own
        # setting decides — that is what lets a job be re-routed or configured
        # from somewhere else. Every other PDF viewer on Linux behaves this way.
        self.color_combo.addItem(tr("Drucker-Standard"), "auto")
        self.color_combo.addItem(tr("Farbe"),            "color")
        self.color_combo.addItem(tr("Graustufen"),       "mono")
        _shrinkable(self.color_combo, 12)
        # Beside the colour on both systems. Next to the printer it took the room
        # of its name, which is long on Windows and has a button beside it there.
        color_row = _flush(QHBoxLayout(), 10)
        color_row.addWidget(self.color_combo, 1)
        color_row.addWidget(self.bitmap_check)
        color_row.addWidget(self.bitmap_dpi)
        self.addLayout(color_row, 2, 1)


class PageRange(QGroupBox):
    """ZU DRUCKENDE SEITEN: all, the one on screen, or a typed range."""

    def __init__(self, n, picked_pages):
        """`picked_pages` is what the page manager has selected, as "1-3, 5"."""
        super().__init__(tr("Zu druckende Seiten"))
        pages_row = QHBoxLayout(self)
        pages_row.setContentsMargins(12, 8, 12, 6)
        pages_row.setSpacing(18)
        self.radio_all     = QRadioButton(tr("Alle  (1 – {n})").format(n=n))
        self.radio_current = QRadioButton(tr("Aktuelle"))
        self.radio_range   = QRadioButton(tr("Bereich"))
        self.radio_all.setChecked(True)
        pages_row.addWidget(self.radio_all)
        pages_row.addWidget(self.radio_current)
        pages_row.addWidget(self.radio_range)
        self.range_edit = QLineEdit()
        self.range_edit.setPlaceholderText(tr("z.B.  1-3, 5, 7-9"))
        # Preferred width stays the concept's 148, but the field may shrink.
        # Locked at 148 it was the widest row in the dialog, so on a small
        # screen the dpi box and the right-hand sheet options slid out of view.
        self.range_edit.setMinimumWidth(88)
        self.range_edit.setMaximumWidth(168)
        self.range_edit.setEnabled(False)
        # Start from whatever is picked in "Seiten verwalten", written the same
        # way its own selection field writes it — _positions_to_str is shared,
        # so the two read identically rather than merely similarly. A pick here
        # is also what gets printed: the dialog opens on "Bereich" with those
        # pages, because selecting pages in the manager and then silently
        # printing the whole file is the surprise this replaces. Nothing
        # selected there means nothing here, and the radio stays on "Alle":
        # the field is ready if you want a range, not chosen on your behalf.
        self.range_edit.setText(picked_pages)
        self.radio_range.toggled.connect(self.range_edit.setEnabled)
        if picked_pages:
            # Checked after the connection above, so the field enables with it.
            # The dialog has not connected its preview yet — the explicit call
            # at the end of PrintDialog._setup() picks the selection up there.
            self.radio_range.setChecked(True)
        pages_row.addWidget(self.range_edit)
        self.reverse_check = QCheckBox(tr("Umgekehrt"))
        pages_row.addWidget(self.reverse_check)
        pages_row.addStretch()


class SizePane(_Pane):
    def __init__(self):
        super().__init__("printSizePane")
        size_col = _flush(QVBoxLayout(self), 2)
        size_col.setContentsMargins(0, 2, 0, 2)
        self.scale_fit    = QRadioButton(tr("Anpassen"))
        self.scale_fixed  = QRadioButton(tr("Feste Größe"))
        self.scale_shrink = QRadioButton(tr("Verkleinern"))
        self.group = QButtonGroup(self)
        for i, btn in enumerate(self.buttons()):
            self.group.addButton(btn, i)
            btn.setMinimumHeight(24)
        self.scale_fit.setChecked(True)
        self.scale_pct = _spin(10, 400, 100, 84, " %")
        size_col.addWidget(self.scale_fit)
        fixed_row = _flush(QHBoxLayout(), 8)
        fixed_row.addWidget(self.scale_fixed, 0, Qt.AlignmentFlag.AlignVCenter)
        fixed_row.addWidget(self.scale_pct, 0, Qt.AlignmentFlag.AlignVCenter)
        fixed_row.addStretch()
        size_col.addLayout(fixed_row)
        size_col.addWidget(self.scale_shrink)
        self.group.idToggled.connect(lambda _i, _on: self.sync_pct())
        self.sync_pct()

    def buttons(self):
        """The three scaling modes, in the order the rest of the code numbers
        them: 0 fit, 1 fixed size, 2 shrink only."""
        return (self.scale_fit, self.scale_fixed, self.scale_shrink)

    def index(self):
        """Which mode is chosen, as the index spool.py expects."""
        checked = self.group.checkedId()
        return checked if checked >= 0 else 0

    def set_index(self, index):
        if isinstance(index, int) and 0 <= index < 3:
            self.buttons()[index].setChecked(True)

    def sync_pct(self):
        """The percentage only means anything beside "Feste Größe"."""
        on = self.scale_fixed.isChecked()
        self.scale_pct.setEnabled(on)


class PosterPane(_Pane):
    def __init__(self):
        super().__init__("printPosterPane")
        col = _flush(QVBoxLayout(self), 8)
        self.poster_pct = _spin(10, 400, 200, 78, " %")
        self.poster_overlap = _spin(0, 50, 3, 78, " mm")
        col.addLayout(_packed_row([
            _pane_label(tr("Kachel-Skalierung")), self.poster_pct,
            _pane_label(tr("Überlappung")), self.poster_overlap]))
        self.poster_cutmarks = QCheckBox(tr("Schnittmarken"))
        self.poster_cutmarks.setChecked(True)
        self.poster_labels = QCheckBox(tr("Kachel beschriften"))
        col.addLayout(_packed_row([self.poster_cutmarks, self.poster_labels]))

    def options(self):
        return {"tile_pct": self.poster_pct.value(),
                "overlap_mm": self.poster_overlap.value(),
                "cut_marks": self.poster_cutmarks.isChecked(),
                "labels": self.poster_labels.isChecked()}

    def signals(self):
        """What each control says when it changes."""
        return (self.poster_pct.valueChanged, self.poster_overlap.valueChanged,
                self.poster_cutmarks.toggled, self.poster_labels.toggled)


class NupPane(_Pane):
    def __init__(self):
        super().__init__("printNupPane")
        col = _flush(QVBoxLayout(self), 8)
        self.nup_count = QComboBox()
        for c in (2, 4, 6, 9, 16):
            self.nup_count.addItem(str(c), c)
        self.nup_count.setCurrentIndex(1)          # 4
        self.nup_count.setFixedWidth(64)
        self.nup_order = QComboBox()
        self.nup_order.addItem(tr("Horizontal"), "h")
        self.nup_order.addItem(tr("Horizontal umgekehrt"), "hr")
        self.nup_order.addItem(tr("Vertikal"), "v")
        self.nup_order.addItem(tr("Vertikal umgekehrt"), "vr")
        self.nup_order.setMaximumWidth(220)
        _shrinkable(self.nup_order, 12)
        col.addLayout(_packed_row([
            _pane_label(tr("Seiten / Bogen")), self.nup_count,
            _pane_label(tr("Reihenfolge")), self.nup_order]))
        self.nup_border = QCheckBox(tr("Seitenrahmen"))
        self.nup_border.setChecked(True)
        self.nup_rotate = QCheckBox(tr("Automatisch drehen"))
        self.nup_rotate.setChecked(True)
        col.addLayout(_packed_row([self.nup_border, self.nup_rotate]))

    def options(self):
        return {"count": self.nup_count.currentData() or 4,
                "order": self.nup_order.currentData() or "h",
                "border": self.nup_border.isChecked(),
                "nup_rotate": self.nup_rotate.isChecked()}

    def signals(self):
        """What each control says when it changes."""
        return (self.nup_count.currentIndexChanged, self.nup_order.currentIndexChanged,
                self.nup_border.toggled, self.nup_rotate.toggled)


class BookletPane(_Pane):
    def __init__(self, page_count):
        super().__init__("printBookletPane")
        col = _flush(QVBoxLayout(self), 8)
        self.booklet_side = QComboBox()
        self.booklet_side.addItem(tr("Beide Seiten"), "both")
        self.booklet_side.addItem(tr("Nur Vorderseite"), "front")
        self.booklet_side.addItem(tr("Nur Rückseite"), "back")
        self.booklet_side.setMinimumWidth(148)
        _shrinkable(self.booklet_side, 12)
        self.booklet_bind = QComboBox()
        self.booklet_bind.addItem(tr("Links"), "left")
        self.booklet_bind.addItem(tr("Rechts"), "right")
        self.booklet_bind.setMinimumWidth(148)
        _shrinkable(self.booklet_bind, 8)
        col.addLayout(_packed_row([
            _pane_label(tr("Bogen")), self.booklet_side,
            _pane_label(tr("Bindung")), self.booklet_bind]))
        sheets = booklet_sheet_count(page_count)
        self.booklet_from = _spin(1, sheets, 1, 56)
        self.booklet_to = _spin(1, sheets, sheets, 56)
        self.booklet_rotate = QCheckBox(tr("Automatisch drehen"))
        self.booklet_rotate.setChecked(True)
        col.addLayout(_packed_row([
            _pane_label(tr("Blätter")), self.booklet_from,
            QLabel(tr("bis")), self.booklet_to, self.booklet_rotate]))

    def options(self):
        return {"side": self.booklet_side.currentData() or "both",
                "bind": self.booklet_bind.currentData() or "left",
                "sheet_from": self.booklet_from.value(),
                "sheet_to": self.booklet_to.value(),
                "booklet_rotate": self.booklet_rotate.isChecked()}

    def signals(self):
        """What each control says when it changes."""
        return (self.booklet_side.currentIndexChanged, self.booklet_bind.currentIndexChanged,
                self.booklet_from.valueChanged, self.booklet_to.valueChanged,
                self.booklet_rotate.toggled)


class SheetOptions(_Pane):
    """Orientation, stock, tray, sides and Comments & Forms: whatever the
    handling, the sheet still needs these."""

    PAPER_CUSTOM = "__custom__"      # combo entry, not a media name

    def __init__(self):
        super().__init__("printSheetOpts",
            f"QWidget#printSheetOpts{{background:transparent;"
            f"border-top:1px solid {_TV['border']};}}")
        fg = QGridLayout(self)
        fg.setContentsMargins(0, 8, 0, 0)
        fg.setHorizontalSpacing(8)
        fg.setVerticalSpacing(8)
        fg.setColumnMinimumWidth(0, 110)
        fg.setColumnStretch(1, 1)
        fg.setColumnStretch(2, 1)

        orient_row = _flush(QHBoxLayout(), 4)
        self.orient_group = QButtonGroup(self)
        self.orient_group.setExclusive(True)
        self.orient_btns = []
        for i, name in enumerate((
                tr("Automatisch"), tr("Hochformat"), tr("Querformat"))):
            b = QPushButton()
            b.setCheckable(True)
            b.setObjectName("printOrientBtn")
            b.setFixedSize(34, 30)
            b.setIconSize(QSize(20, 18))
            # Name for assistive tech only. A tooltip here is the hover
            # popup this dialog does not show.
            b.setAccessibleName(name)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            self.orient_group.addButton(b, i)
            self.orient_btns.append(b)
            orient_row.addWidget(b)
        orient_row.addStretch()
        self.orient_btns[0].setChecked(True)
        self.setStyleSheet(
            self.styleSheet() +
            f"QPushButton#printOrientBtn{{background:{_TV['input_bg']};"
            f"color:{_TV['dim']};border:1px solid {_TV['input_brd']};"
            f"border-radius:5px;padding:4px;}}"
            f"QPushButton#printOrientBtn:checked{{border-color:{_TV['acc']};"
            f"color:{_TV['acc']};background:{_TV['sel_bg']};}}"
            f"QPushButton#printOrientBtn:hover{{border-color:{_TV['acc']};}}")
        self._sync_orient_icons()
        self.orient_group.idToggled.connect(self._sync_orient_icons)
        fg.addLayout(orient_row, 0, 0)

        paper_row = _flush(QHBoxLayout(), 8)
        self.paper_combo = QComboBox()
        _shrinkable(self.paper_combo, 12)
        paper_row.addWidget(self.paper_combo, 1)
        self.paper_w_mm = QSpinBox()
        self.paper_w_mm.setRange(10, 2000); self.paper_w_mm.setValue(320)
        self.paper_w_mm.setSuffix(" mm"); self.paper_w_mm.setFixedWidth(80)
        self.paper_h_mm = QSpinBox()
        self.paper_h_mm.setRange(10, 2000); self.paper_h_mm.setValue(450)
        self.paper_h_mm.setSuffix(" mm"); self.paper_h_mm.setFixedWidth(80)
        self._paper_x = QLabel("×")
        for w in (self.paper_w_mm, self._paper_x, self.paper_h_mm):
            w.setVisible(False)
            paper_row.addWidget(w)
        self.paper_combo.currentIndexChanged.connect(self.sync_custom_paper)
        # On Windows paper and tray are set in the driver's window, as in every
        # program there. Trimwerk only says which sheet that is.
        self.driver_sheet = QLabel()
        self.driver_sheet.setVisible(False)
        paper_row.addWidget(self.driver_sheet, 1)
        fg.addLayout(paper_row, 0, 1, 1, 2 if printers.WINDOWS else 1)

        self.source_combo = QComboBox()
        self.source_combo.addItem(tr("Fach: Standard"), None)
        _shrinkable(self.source_combo, 12)
        self.source_combo.setEnabled(False)
        if printers.WINDOWS:
            self.source_combo.setParent(self)
            self.source_combo.hide()
        else:
            fg.addWidget(self.source_combo, 0, 2)

        self.duplex_check = QCheckBox(tr("Beidseitig"))
        fg.addWidget(self.duplex_check, 1, 0)

        self.duplex_edge_combo = QComboBox()
        self.duplex_edge_combo.addItem(tr("Lange Seite (Buch)"),       "long")
        self.duplex_edge_combo.addItem(tr("Kurze Seite (Notizblock)"), "short")
        _shrinkable(self.duplex_edge_combo, 14)
        self.duplex_edge_combo.setEnabled(False)
        self.duplex_check.toggled.connect(self.duplex_edge_combo.setEnabled)
        fg.addWidget(self.duplex_edge_combo, 1, 1)
        self.duplex_loading = QLabel(tr(LOADING_PRINTER_DEFAULTS))
        self.duplex_loading.setObjectName("dimLabel")
        self.duplex_loading.setWordWrap(True)
        self.duplex_loading.hide()
        fg.addWidget(self.duplex_loading, 1, 0, 1, 2)
        for control in (self.duplex_check, self.duplex_edge_combo):
            policy = control.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            control.setSizePolicy(policy)

        # Acrobat's "Comments & Forms": which of the interactive layer goes
        # on paper. Default is "Dokument" — the page and the filled-in
        # fields, no review comments — which is what a print shop almost
        # always wants, and what Acrobat itself opens on. It sits here, with
        # the sheet options, rather than up in the printer grid: the same
        # slot the colour-space dropdown had.
        self.comments_combo = QComboBox()
        self.comments_combo.addItem(tr("Dokument"), DOCUMENT)
        self.comments_combo.addItem(tr("Dokument und Markierungen"),
                                    DOCUMENT_AND_MARKUPS)
        self.comments_combo.addItem(tr("Dokument und Stempel"),
                                    DOCUMENT_AND_STAMPS)
        self.comments_combo.addItem(tr("Nur Formularfelder"),
                                    FORM_FIELDS_ONLY)
        _shrinkable(self.comments_combo, 12)
        fg.addWidget(self.comments_combo, 1, 2)

    @property
    def orient_idx(self) -> int:
        """0 auto, 1 portrait, 2 landscape — what preview and spool already use."""
        i = self.orient_group.checkedId()
        return i if i >= 0 else 0

    def set_orient_idx(self, index):
        if isinstance(index, int) and 0 <= index < 3:
            self.orient_btns[index].setChecked(True)
            self._sync_orient_icons()

    def _sync_orient_icons(self, *_):
        if sip.isdeleted(self):
            return
        on = self.orient_idx
        for i, btn in enumerate(self.orient_btns):
            if sip.isdeleted(btn):
                return
            btn.setIcon(_orient_icon(i, i == on))

    def sync_custom_paper(self):
        """Show the two millimetre boxes only for "Benutzerdefiniert"."""
        on = self.paper_combo.currentData() == self.PAPER_CUSTOM
        for w in (self.paper_w_mm, self._paper_x, self.paper_h_mm):
            w.setVisible(on)

    def leave_paper_to_driver(self):
        """No list, only a line for the sheet the driver is set to.

        The list keeps its first entry, "leave the paper alone": a size
        remembered from an earlier version finds nothing to select."""
        self.offer_papers([])
        self.paper_combo.removeItem(self.paper_combo.count() - 1)
        self.paper_combo.hide()
        self.driver_sheet.show()
        self.show_driver_sheet("")

    def show_driver_sheet(self, name):
        self.driver_sheet.setText(
            tr("Papier: {p0} (im Drucker eingestellt)").format(p0=name) if name
            else tr("Papier wie im Drucker eingestellt"))

    def selected_paper(self):
        """The media name for the job, or "" to leave the paper alone.

        "" is not a size and is never sent: the queue keeps whatever it is set
        to. That is the right answer far more often than naming one — the
        operator has already loaded the stock and picked the tray, and a size
        named here can only agree with that or override it wrongly.
        """
        data = self.paper_combo.currentData()
        if data == self.PAPER_CUSTOM:
            return custom_paper_key(self.paper_w_mm.value(),
                                    self.paper_h_mm.value())
        return data or ""

    def offer_papers(self, entries):
        """Offer (label, key) entries, opening on "leave the paper alone"."""
        self.driver_sheet.hide()
        self.paper_combo.show()
        self.paper_combo.blockSignals(True)
        self.paper_combo.clear()
        # First, and selected by default: leave the paper alone. A press with
        # SRA3 loaded was being told "media=A4" on every job, because this
        # list had no way to say "the one that is already in there" — and, for
        # a driverless queue that reports no sizes at all, no way to name SRA3
        # either. The colour control has worked this way all along.
        # Not "Drucker-Standard": that reads as "look up the printer's default
        # size and send it", which is the thing this exists to stop — and was,
        # until recently, exactly what happened.
        self.paper_combo.addItem(tr("Wie im Drucker eingestellt"),
                                 PAPER_PRINTER_DEFAULT)
        for label, key in entries:
            self.paper_combo.addItem(label, key)
        # Last: a size no list here has. A driverless press reports nothing to
        # enumerate, so without this there is no way to name the sheet it is
        # actually running.
        self.paper_combo.addItem(tr("Benutzerdefiniert…"), self.PAPER_CUSTOM)
        self.paper_combo.blockSignals(False)
        # The selection moved without a signal. The millimetre boxes otherwise
        # stayed beside "Wie im Drucker eingestellt" after leaving a printer
        # with a custom sheet, showing a size the job would not use.
        self.sync_custom_paper()

    def set_sides(self, values):
        """Apply duplex settings, one-sided unless they say otherwise."""
        self.duplex_check.setChecked(values.get("duplex") is True)
        edge = "short" if values.get("duplex_edge") == "short" else "long"
        self.duplex_edge_combo.setCurrentIndex(self.duplex_edge_combo.findData(edge))
        # setChecked() only emits toggled() when the state changes, so an
        # already-unchecked box would leave the edge combo stale.
        self.duplex_edge_combo.setEnabled(self.duplex_check.isChecked())


class HandlingBox(QGroupBox):
    """The four ways to lay pages on sheets, over the options they share."""

    MODES = ("size", "poster", "nup", "booklet")

    def __init__(self, page_count):
        super().__init__(tr("Seitengröße & Handhabung").replace("&", "&&"))
        hl = QVBoxLayout(self)
        hl.setContentsMargins(12, 10, 12, 10)
        hl.setSpacing(10)

        self.bar = HandlingTabs()
        self.bar.setObjectName("printHTabs")
        self.bar.setExpanding(True)
        self.bar.setDrawBase(False)
        self.bar.setDocumentMode(True)
        self.bar.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.bar.setStyleSheet(
            f"QTabBar#printHTabs{{background:{_TV['input_bg']};"
            f"border:1px solid {_TV['input_brd']};border-radius:6px;}}"
            f"QTabBar#printHTabs::tab{{background:{_TV['input_bg']};"
            f"color:{_TV['dim']};border:none;"
            f"border-right:1px solid {_TV['input_brd']};"
            f"min-height:28px;padding:5px 8px;font-size:13px;}}"
            f"QTabBar#printHTabs::tab:last{{border-right:0;}}"
            f"QTabBar#printHTabs::tab:selected{{background:{_TV['sel_bg']};"
            f"color:{_TV['text']};font-weight:bold;"
            f"border-top:2px solid {_TV['acc']};}}"
            f"QTabBar#printHTabs::tab:hover{{background:{_TV['hover']};"
            f"color:{_TV['text']};}}")
        for label in (tr("Größe"), tr("Poster"), tr("Mehrere"), tr("Broschüre")):
            self.bar.addTab(label)
        hl.addWidget(self.bar)

        pane_host = QWidget()
        pane_host.setObjectName("printPaneHost")
        # The app sheet paints every QWidget with the window background, which
        # is darker than the group box. Without this the scale options sat in
        # a dark band that looked like a hole in the group.
        pane_host.setStyleSheet(
            "QWidget#printPaneHost{background:transparent;}")
        ph = _flush(QVBoxLayout(pane_host), 0)
        self.panes = {
            "size": SizePane(), "poster": PosterPane(),
            "nup": NupPane(), "booklet": BookletPane(page_count)}
        for pane in self.panes.values():
            pane.setMinimumHeight(84)
            ph.addWidget(pane)
        self.show_pane("size")
        hl.addWidget(pane_host)
        self.sheet = SheetOptions()
        hl.addWidget(self.sheet)

    def show_pane(self, mode):
        for name, pane in self.panes.items():
            pane.setVisible(name == mode)


class ActionBar(_Pane):
    """Status and buttons, always visible."""

    def __init__(self):
        # Lives in the dialog's vertical layout, OUTSIDE the scroll area, so the
        # Print button is never clipped when the settings don't fit the height.
        super().__init__("printActionBar",
            f"QWidget#printActionBar{{background:{_TV['panel_bg']};"
            f"border-top:1px solid {_TV['border']};}}")
        bl = QHBoxLayout(self)
        bl.setContentsMargins(18, 10, 18, 12)
        bl.setSpacing(8)
        # Fixed, and tall enough for the button's own min-height plus these
        # margins. A bar of 52px let the 32px button plus its padding paint
        # past the window edge, which is the bottom looking cut off.
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                             QSizePolicy.Policy.Fixed)

        self.status_lbl = QLabel("")
        self.status_lbl.setObjectName("dimLabel")
        self.status_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.status_lbl.setWordWrap(True)
        # Concept `.actions`: status left, Abbrechen + Drucken right, one row.
        # Stretch keeps the buttons pinned while a long unembedded-fonts
        # notice can still wrap.
        self.status_lbl.setMinimumHeight(16)
        bl.addWidget(self.status_lbl, 1)

        cancel_btn = self.cancel_btn = QPushButton(tr("Abbrechen"))
        cancel_btn.setObjectName("secondaryBtn")
        bl.addWidget(cancel_btn)
        print_btn = QPushButton(tr("  Drucken  "))
        self.print_btn = print_btn
        print_btn.setObjectName("actionBtn")
        print_btn.setMinimumWidth(112)
        bl.addWidget(print_btn)
        # sizeHint already includes the stylesheet's padding. The margins
        # above are on top of that. A short fixed bar clipped the buttons.
        self.setMinimumHeight(
            max(print_btn.sizeHint().height(), cancel_btn.sizeHint().height())
            + 10 + 12)
