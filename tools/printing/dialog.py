"""
The print dialog: what to print, on what, and how.

Paper size, orientation, duplex, colour mode, page ranges, copies and
collation, resolved against what the printer says it can do. The sending
itself is tools/printing/spool.py; this decides what to ask it for.
"""
import logging
import os
import weakref
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
                             QLabel, QFrame, QApplication, QDialog,
                             QProgressBar, QMessageBox)
from PyQt6.QtCore import QEventLoop, Qt, QTimer, pyqtSignal
from tools.app_state import AppState
from tools.ask import ask
from tools.i18n import tr
from tools.jobs import cancel_owner, submit
from tools.pdf_access import submit_with_unlocked_sources
from tools.paper import MM_TO_PT, size_pt
from tools.printing import prefs, printers, qt_output
from tools.printing.content import DOCUMENT
from tools.printing.handling import FIXED
from tools.printing.job import JobReporter, PrintJob, PrintRequest
from tools.printing.panes import (
    LOADING_PRINTER_DEFAULTS, ActionBar, HandlingBox, PageRange, PrinterFields,
    SettingsScroll, SheetOptions, booklet_sheet_count)
from tools.printing.preview import _PrintPreview
from tools.printing.printers import PDF_PRINTER
from tools.printing.progress import PageProgress
from tools.printing.spool import paper_size_pt
from tools.viewer.model import _positions_to_str
from tools.viewer.tab_base import owning_tab
from tools.theme import _TV

DRIVER_CHOICES_APPLY = "Die Druckereigenschaften gelten für diesen Auftrag."
DRIVER_IS_SILENT = "Der Druckertreiber antwortet nicht. Ist der Drucker erreichbar?"


def _is_gone(obj):
    """Has Qt already destroyed this widget's C++ half?

    deleteLater() frees that half while the Python object it was wrapped in
    lives on, so a weakref still hands back something that looks like a
    dialog and is not one. Touching it — emitting one of its signals from a
    worker that has just finished — does not raise RuntimeError, it takes the
    process down. This is the check that has to happen first, and it is why
    the font check crashed the print tests seven runs in eight: the only tests
    that waited long enough for Ghostscript to finish were also the ones that
    then closed the dialog.
    """
    try:
        from PyQt6 import sip
    except ImportError:      # not available in this build; the weakref is all
        return False         # there is, and RuntimeError has to do the rest
    try:
        return sip.isdeleted(obj)
    except Exception:
        return False


class _ProgressPopup(QDialog):
    """The print-progress popup, with Esc wired to the job's cancellation.

    A plain QDialog answers Esc by hiding itself — and the Abbrechen button
    lives inside this popup, so that gesture would remove the only way to
    stop the job and leave the disabled dialog behind with no way out. Esc
    therefore cancels, the same as the button, and the same as Esc on the
    main dialog, whose done() cancels the owned job.
    """

    def __init__(self, parent, on_cancel):
        super().__init__(parent)
        self._on_cancel = on_cancel

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            event.accept()
            self._on_cancel()
            return
        super().keyPressEvent(event)


class PrintDialog(QDialog):
    """
    Vollstaendiger Druckdialog mit allen gaengigen Optionen.
    Verwendet Qt QPrinter wenn verfügbar, sonst Ghostscript/lp als Fallback.
    """

    _stepped_aside = False          # hidden while its job is on the way

    def exec(self):
        """Like QDialog.exec(), but hiding the window does not end it.

        The window steps aside while its job is sent and comes back if that
        fails. Qt's own exec() returns as soon as the dialog is hidden, and the
        caller deletes the dialog then, with the job still running."""
        loop = QEventLoop()
        self.finished.connect(loop.quit)
        self.show()
        loop.exec()
        return self.result()

    def done(self, result_code):
        """Close down the background work this dialog started.

        Printer enumeration and the print job itself run on the pool. Closing
        the dialog used to leave them running against a widget on its way out;
        they now stop at their next checkpoint and their results are dropped.

        The percentage beside "Feste Größe" is a one-off for this job. It
        goes back to 100 % on the way out, so the next open does not inherit
        it — including when the dialog is closed without printing.
        """
        reporter = self._print_reporter
        if result_code == QDialog.DialogCode.Rejected and self._printing:
            if reporter is not None and not reporter.cancel():
                return
        self._closing = True
        self._print_cancelled = True
        self._queue_request = None
        cancel_owner(self)
        preview = getattr(self, "_preview", None)
        if preview is not None and not _is_gone(preview):
            preview.cancel_pending()
        self._close_progress()
        pct = getattr(self, "scale_pct", None)
        if pct is not None and not _is_gone(pct):
            blocked = pct.blockSignals(True)
            pct.setValue(100)
            pct.blockSignals(blocked)
        super().done(result_code)

    # Print-job results delivered from the worker thread to the GUI thread.
    # (A background thread has no event loop, so QTimer.singleShot never fires
    # there — signals are auto-queued to the GUI thread instead.)
    _print_status   = pyqtSignal(object)
    # pages, copies, skipped (dropped from the sent file), dropped (pages an
    # imposed job could never include — they are not in the page count)
    _print_finished = pyqtSignal(object, int, object, object)
    _print_failed   = pyqtSignal(str)

    PAPER_CUSTOM = SheetOptions.PAPER_CUSTOM

    def __init__(self, pdf_path, model, parent=None):
        super().__init__(parent, Qt.WindowType.Dialog)
        self.pdf_path = pdf_path
        self.model    = model
        self._progress = None       # transfer-progress popup while a job spools
        self._closing = False
        self._print_cancelled = False  # Abbrechen was pressed on the job
        self._print_job = None        # the running job, for the popup's Abbrechen
        self._print_reporter = None
        self._printing = False
        self._preview_ready = False
        self._queue_request = None
        self._pending_printer_list = None
        name = os.path.basename(pdf_path) if pdf_path else ""
        self.setWindowTitle(
            tr("Drucken") if not name else tr("Drucken") + " — " + name)
        # A floor, not the size it opens at. 980px used to be the minimum, so
        # on a laptop whose logical screen is under that (1366 at 150%, a
        # 1280-wide panel, a 1024 netbook) the window simply hung off the
        # right edge. The preferred size is applied in _fit_on_screen, and
        # shrunk to whatever the screen can actually show.
        self.setMinimumSize(720, 480)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self._setup()

    def showEvent(self, event):
        super().showEvent(event)
        if self._stepped_aside:
            return                  # back again, as large as it was left
        # Two passes. The first runs as soon as we are on screen. The second
        # waits until the window manager has reported the real title-bar
        # height — on the first pass that height is often still zero, and
        # sizing the client to the whole screen then leaves Drucken below
        # the bottom edge.
        self._fit_pass = 0
        QTimer.singleShot(0, self._fit_on_screen)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_preview_width()

    def _frame_insets(self):
        """Pixels the window manager draws around the client area.

        A zero answer is not "there is no title bar". It is "the window
        manager has not said yet". Treating zero as zero is how the client
        was made as tall as the screen and the buttons fell off the bottom.
        """
        extra_w = extra_h = 0
        handle = self.windowHandle()
        if handle is not None:
            margins = handle.frameMargins()
            extra_w = margins.left() + margins.right()
            extra_h = margins.top() + margins.bottom()
        frame = self.frameGeometry()
        extra_w = max(extra_w, frame.width() - self.width())
        extra_h = max(extra_h, frame.height() - self.height())
        return max(extra_w, 12), max(extra_h, 56)

    def _content_height(self):
        """How tall the dialog has to be to show the last row and the buttons.

        Shorter than this, the scroll area used to squash the settings and
        slice the bottom border off with no scrollbar. The settings pane's
        minimum is raised to its hint so a short screen scrolls instead.
        """
        pane = getattr(self, "_settings_pane", None)
        bar = getattr(self, "_action_bar", None)
        if pane is None or bar is None or _is_gone(pane) or _is_gone(bar):
            return self.sizeHint().height()
        hint = pane.sizeHint().height()
        if hint > pane.minimumHeight():
            pane.setMinimumHeight(hint)
        return hint + bar.sizeHint().height() + 8

    def _fit_on_screen(self):
        """Keep the whole window, title bar included, inside the screen.

        Both edges. A dialog that is taller than the monitor does not clip
        politely inside itself — the bottom, buttons and all, is simply not
        on the desktop. Shrink to what is left after the frame, then slide
        back if we were parked past an edge.
        """
        if _is_gone(self) or not self.isVisible():
            return
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        extra_w, extra_h = self._frame_insets()
        room_w = max(520, avail.width() - extra_w)
        room_h = max(400, avail.height() - extra_h)
        if self.minimumWidth() > room_w:
            self.setMinimumWidth(room_w)
        if self.minimumHeight() > room_h:
            self.setMinimumHeight(room_h)
        need_h = self._content_height()
        w = min(max(self.width(), self.sizeHint().width(), 1000), room_w)
        h = min(max(need_h, self.sizeHint().height()), room_h)
        w = max(self.minimumWidth(), min(w, room_w))
        h = max(self.minimumHeight(), min(h, room_h))
        if w != self.width() or h != self.height():
            self.resize(w, h)
        frame = self.frameGeometry()
        # The insets above are a floor. If the real frame is taller than
        # that floor, the overflow is still off the desktop — give it back.
        over_w = max(0, frame.width() - avail.width())
        over_h = max(0, frame.height() - avail.height())
        if over_w or over_h:
            self.resize(max(self.minimumWidth(), self.width() - over_w),
                        max(self.minimumHeight(), self.height() - over_h))
            frame = self.frameGeometry()
        x, y = frame.x(), frame.y()
        if frame.left() < avail.left():
            x += avail.left() - frame.left()
        if frame.right() > avail.right():
            x -= frame.right() - avail.right()
        if frame.top() < avail.top():
            y += avail.top() - frame.top()
        if frame.bottom() > avail.bottom():
            y -= frame.bottom() - avail.bottom()
        x = max(avail.left(), min(x, avail.right() - max(1, frame.width()) + 1))
        y = max(avail.top(), min(y, avail.bottom() - max(1, frame.height()) + 1))
        if x != frame.x() or y != frame.y():
            self.move(x, y)
        self._fit_pass = getattr(self, "_fit_pass", 0) + 1
        if self._fit_pass == 1:
            QTimer.singleShot(50, self._fit_on_screen)

    def _fit_preview_width(self):
        """Give the settings column the width a narrow window took from it.

        The sheet is 316px when there is room. Below that it steps down so
        the printer row and the sheet-option grid are not pushed off the
        right of the dialog.
        """
        preview = getattr(self, "_preview", None)
        if preview is None or _is_gone(preview):
            return
        w = self.width()
        # 316 is the sheet the dialog was drawn around. Only give it up once
        # the window itself is too narrow to keep the settings on screen.
        if w >= 960:
            want = 316
        elif w >= 820:
            want = 260
        else:
            want = 210
        if preview.width() != want:
            preview.setFixedWidth(want)

    def _scale_buttons(self):
        return self._size_pane.buttons()

    def _scale_index(self):
        """Which mode is chosen, as the index spool.py expects."""
        return self._size_pane.index()

    def _set_scale_index(self, index):
        self._size_pane.set_index(index)

    @property
    def collate(self) -> bool:
        """True: 1,2,3,1,2,3 (sorted sets). False: 1,1,2,2,3,3 (grouped)."""
        return self._collate_sorted.isChecked()

    @property
    def orient_idx(self) -> int:
        """0 auto, 1 portrait, 2 landscape — what preview and spool already use."""
        return self._sheet.orient_idx

    def _set_orient_idx(self, index):
        self._sheet.set_orient_idx(index)

    def _on_handling_tab(self, idx):
        self.handling = HandlingBox.MODES[idx] if 0 <= idx < 4 else "size"
        self._handling_box.show_pane(self.handling)
        self._sync_preview()

    def _set_handling(self, mode):
        modes = HandlingBox.MODES
        if mode not in modes:
            mode = "size"
        idx = modes.index(mode)
        if self._handling_bar.currentIndex() != idx:
            self._handling_bar.setCurrentIndex(idx)
        else:
            self.handling = mode
            self._handling_box.show_pane(mode)

    def _handling_opts(self):
        """Poster / n-up / booklet controls, as the preview composites them."""
        panes = self._handling_panes
        return {**panes["poster"].options(), **panes["nup"].options(),
                **panes["booklet"].options(), "page_count": len(self.model.order)}

    def _imposition_paper(self):
        """Resolvable stock for an imposed sheet, or "" when it is unknown."""
        key = self.selected_paper()
        return key if paper_size_pt(key) is not None else ""

    def _selected_pages_text(self):
        """The pages picked in the page manager, as "1-3, 5" — or "" if none."""
        try:
            order = self.model.order
            positions = sorted(i + 1 for i, uid in enumerate(order)
                               if uid in self.model.selected)
            return _positions_to_str(positions)
        except Exception:
            logging.debug("print dialog: could not read the page selection",
                          exc_info=True)
            return ""

    def _setup(self):
        # Solid themed background. Without this the dialog inherits the system
        # palette; on a light desktop the transparent settings pane then shows
        # light, and the (light) theme text/labels become invisible — the
        # "invisible hitboxes". Painting the panel colour keeps text readable
        # regardless of the OS theme.
        # Compact spins match concept `input[type=number]` (min-height 30).
        # The app sheet uses 36 px, which made the % box sit across two
        # scale radios.
        self.setStyleSheet(
            f"QDialog{{background:{_TV['panel_bg']};}}"
            f"QSpinBox{{min-height:30px;max-height:30px;padding-left:8px;}}")

        # ── Dialog layout: [ preview | divider | settings ] on top, a pinned
        #    action bar at the bottom that is ALWAYS visible (outside the scroll
        #    area, so the Print button never gets clipped on short screens).
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        root = QHBoxLayout()
        root.setSpacing(0)
        outer.addLayout(root, 1)

        # Left: preview panel
        self._preview = _PrintPreview(self.pdf_path, self.model, self)
        root.addWidget(self._preview)

        # 1-px vertical divider — must use background, not color, for QFrame
        div = QFrame()
        div.setFrameShape(QFrame.Shape.VLine)
        div.setFixedWidth(1)
        div.setStyleSheet(
            f"QFrame{{background:{_TV['border']};border:none;}}")
        root.addWidget(div)

        # Right: scrollable settings (scrollbars only — see SettingsScroll)
        scroll = SettingsScroll()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        # AsNeeded, not always off. The settings row is wider than a small
        # screen can give it; with the bar forced off, the right-hand controls
        # were clipped inside the window even after the window itself fitted.
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # Scope to QScrollArea — a bare "border:none;" here cascades to every
        # child widget and strips the comboboxes'/buttons' own borders, making
        # them look like plain text ("invisible" clickable controls).
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        root.addWidget(scroll, 1)

        right = QWidget()
        self._settings_pane = right
        right.setObjectName("printSettingsPane")
        # Scope to this widget only, so the transparent background does not
        # cascade onto the child controls.
        right.setStyleSheet(
            "QWidget#printSettingsPane{background:transparent;}")
        scroll.setWidget(right)
        rl = QVBoxLayout(right)
        # Concept `.settings`: padding 16px 18px 12px.
        rl.setContentsMargins(18, 16, 18, 12)
        rl.setSpacing(6)

        # Filename lives in the window title (`Drucken — datei.pdf`), not as a
        # heading in this pane — that is how the concept dialog is laid out.
        fields, pages, handling = self._build_settings()
        rl.addLayout(fields)
        rl.addWidget(pages)
        rl.addWidget(handling)
        rl.addStretch(1)
        outer.addWidget(self._action_bar)

        self._settings_touched = False
        self._applying = False
        self._use_system_printer_defaults = False
        self._duplex_touched = False
        self.duplex_check.toggled.connect(self._note_duplex_change)
        self.duplex_edge_combo.currentIndexChanged.connect(self._note_duplex_change)

        # Deliver print-job results from the worker thread to the GUI thread.
        self._print_status.connect(self._on_print_status)
        self._print_finished.connect(self._finish)
        self._print_failed.connect(self._on_print_failed)
        self._preview.availability_changed.connect(self._on_preview_availability)
        self._on_preview_availability(self._preview.ready_for_print())

        # All widgets created — populate printers (triggers _on_printer_changed)
        self._load_printers()
        self._on_preview_availability(self._preview_ready)
        self._unembedded = []
        self._print_differs = False
        self._check_fonts()

        self._connect_settings()
        self._sync_preview_pages()
        self._sync_preview()

        self._make_enter_print()

    def _build_settings(self):
        """The groups of controls, top to bottom, and the names used for them here."""
        fields = PrinterFields()
        self.printer_combo = fields.printer_combo
        self.properties_btn = fields.properties_btn
        self.properties_btn.clicked.connect(self._open_driver_window)
        self._driver_settings = None      # what was chosen in that window
        self._driver_paper = ""           # the sheet the driver is set to
        self._can_duplex = True
        self.bitmap_check, self.bitmap_dpi = fields.bitmap_check, fields.bitmap_dpi
        self.copies_spin, self.color_combo = fields.copies_spin, fields.color_combo
        self._collate_sorted = fields.collate_sorted
        self._collate_grouped = fields.collate_grouped

        pages = PageRange(len(self.model.order), self._selected_pages_text())
        self.radio_all, self.radio_current = pages.radio_all, pages.radio_current
        self.radio_range, self.range_edit = pages.radio_range, pages.range_edit
        self.reverse_check = pages.reverse_check

        box = self._handling_box = HandlingBox(len(self.model.order))
        self.handling = "size"
        self._handling_bar, self._handling_panes = box.bar, box.panes
        size = self._size_pane = box.panes["size"]
        self.scale_fit, self.scale_fixed = size.scale_fit, size.scale_fixed
        self.scale_shrink, self.scale_pct = size.scale_shrink, size.scale_pct
        poster = box.panes["poster"]
        self.poster_pct, self.poster_overlap = poster.poster_pct, poster.poster_overlap
        self.poster_cutmarks, self.poster_labels = poster.poster_cutmarks, poster.poster_labels
        nup = box.panes["nup"]
        self.nup_count, self.nup_order = nup.nup_count, nup.nup_order
        self.nup_border, self.nup_rotate = nup.nup_border, nup.nup_rotate
        booklet = box.panes["booklet"]
        self.booklet_side, self.booklet_bind = booklet.booklet_side, booklet.booklet_bind
        self.booklet_from, self.booklet_to = booklet.booklet_from, booklet.booklet_to
        self.booklet_rotate = booklet.booklet_rotate

        sheet = self._sheet = box.sheet
        self._orient_btns = sheet.orient_btns
        self.paper_combo = sheet.paper_combo
        self.paper_w_mm, self.paper_h_mm = sheet.paper_w_mm, sheet.paper_h_mm
        self.source_combo, self.comments_combo = sheet.source_combo, sheet.comments_combo
        self.duplex_check, self.duplex_edge_combo = sheet.duplex_check, sheet.duplex_edge_combo
        self._duplex_loading = sheet.duplex_loading
        self._source_keyword = None
        self._hw_margin_mm = 3.0

        bar = self._action_bar = ActionBar()
        self.status_lbl = bar.status_lbl
        self.cancel_btn, self.print_btn = bar.cancel_btn, bar.print_btn
        self.cancel_btn.clicked.connect(self.close)
        self.print_btn.clicked.connect(self._do_print)
        self._handling_bar.currentChanged.connect(self._on_handling_tab)
        return fields, pages, box

    def _connect_settings(self):
        """Keep the preview current, and remember that the operator chose.

        Connected after the printer list has filled the dialog in, so setting
        itself up is neither an edit nor a dozen redraws.
        """
        seen_on_paper = (
            *(signal for name in ("poster", "nup", "booklet")
              for signal in self._handling_panes[name].signals()),
            self._size_pane.group.idToggled, self.scale_pct.valueChanged,
            self._sheet.orient_group.idToggled, self.paper_combo.currentIndexChanged,
            self.paper_w_mm.valueChanged, self.paper_h_mm.valueChanged,
            self.comments_combo.currentIndexChanged)
        for signal in seen_on_paper:
            signal.connect(self._note_user_change)
            signal.connect(self._sync_preview)
        # The tab bar redraws in _on_handling_tab, once its pane is showing.
        for signal in (
                self._handling_bar.currentChanged, self.color_combo.currentIndexChanged,
                self.source_combo.currentIndexChanged, self.duplex_check.toggled,
                self.duplex_edge_combo.currentIndexChanged, self._collate_sorted.toggled):
            signal.connect(self._note_user_change)

        # Preview follows the page selection (all / current page / range)
        for signal in (
                self.radio_all.toggled, self.radio_current.toggled,
                self.radio_range.toggled, self.range_edit.textChanged,
                self.reverse_check.toggled):
            signal.connect(self._sync_preview_pages)

    def _make_enter_print(self):
        """Enter prints, the way Enter runs a tool in every panel.

        Every QPushButton in a QDialog is autoDefault, so Qt made the first one
        in tab order the default — and the first one here belongs to the
        embedded preview, whose ◀ ▶ arrows are built in printing/preview.py.
        Enter turned the preview page instead of printing: not a missing
        feature so much as the key already being spoken for by the wrong
        control.

        Cleared on every button and granted back to these two, rather than
        named button by button, so a control added to the sidebar or the
        preview later cannot quietly take Enter over again. Cancel keeps it
        because a focused Cancel that prints on Enter is how a print shop
        discovers it has printed a hundred sheets it did not want.
        """
        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)
            btn.setDefault(False)
        for btn in (self.print_btn, self.cancel_btn):
            btn.setAutoDefault(True)
        self.print_btn.setDefault(True)

    def _current_page_pos(self):
        """Position of the page the viewer is showing, or None if unknown.

        Shared by the preview and the print job so they can never disagree
        about which page "Aktuelle Seite" means."""
        parent = owning_tab(self.parent())
        if parent is not None and getattr(parent, "single", None) is not None:
            pos = parent.single._current
            if 0 <= pos < len(self.model.order):
                return pos
        return None

    def _ordered_pages(self, pages):
        """Apply Umgekehrt to an already-resolved page list."""
        if not pages:
            return pages
        if self.reverse_check.isChecked():
            return list(reversed(pages))
        return pages

    def _preview_pages(self):
        return self._get_pages(report_error=False)

    def _sync_preview_pages(self):
        pages = self._preview_pages()
        if not pages:
            self._preview.set_pages([])
            return
        # Booklet sheet ranges refer to the selected signature, not to
        # the source file's page count. Keep an "all sheets" endpoint
        # following the new selection, and clamp explicit endpoints.
        total = booklet_sheet_count(len(pages))
        end = self.booklet_to.value()
        all_sheets = end == self.booklet_to.maximum()
        for spin in (self.booklet_from, self.booklet_to):
            spin.blockSignals(True)
            spin.setMaximum(total)
        if all_sheets:
            self.booklet_to.setValue(total)
        if self.booklet_from.value() > self.booklet_to.value():
            self.booklet_to.setValue(self.booklet_from.value())
        for spin in (self.booklet_from, self.booklet_to):
            spin.blockSignals(False)
        self._preview.set_pages(pages)
        self._sync_preview()

    def _load_printers(self):
        """Populate the printer combo.

        Enumerating printers via CUPS (QPrinterInfo.availablePrinters() or
        `lpstat -e`) takes ~1–2 s — doing it during construction froze the whole
        dialog before it appeared. Instead the dialog opens instantly with a
        placeholder and the list is fetched in a background thread (subprocess —
        safe off the GUI thread, unlike Qt's print classes).

        Later opens show the previous result immediately and enumerate again
        behind it, so the list is both instant and current. The combo is only
        rebuilt if the answer differs.
        """
        self.printer_combo.clear()

        # The cache is a head start, not the answer: show last time's list at
        # once so the dialog is usable immediately, then enumerate anyway. A
        # printer plugged in while the app was running used to be invisible
        # until a restart, because this returned here and never asked again.
        if printers.LISTED is not None:
            names, default = printers.LISTED
            self._apply_printer_list(names, default)
        else:
            # Print to PDF does not need the queue list. It is usable while
            # lpstat is still answering; the placeholder under it is not a
            # printer and is replaced when the list arrives.
            self.printer_combo.addItem(tr("In PDF drucken"), PDF_PRINTER)
            self.printer_combo.addItem(tr("Drucker werden geladen…"), "none")
            self.printer_combo.setCurrentIndex(1)
            self.printer_combo.currentIndexChanged.connect(self._on_printer_changed)

        self_ref = weakref.ref(self)

        def apply_list(result):
            obj = self_ref()
            if obj is None or _is_gone(obj) or obj._closing:
                return
            names, default = result
            if not names:
                names, default = printers.qt_printers()
            obj._on_printers_enumerated(names, default)

        submit(lambda _job: printers.listed(), owner=self,
               name="printer-list", on_done=apply_list)

    def _sync_custom_paper(self):
        self._sheet.sync_custom_paper()

    def selected_paper(self):
        """The media name for the job, or "" to leave the paper alone.

        On Windows the sheet is set in the driver, which says what it is. Naming
        it changes nothing for the job, and the preview shows the real sheet.
        """
        return self._sheet.selected_paper() or self._driver_paper

    def prints_as_bitmap(self):
        """Whether this job is rasterised here rather than sent as a PDF.

        Sent as a PDF, the file is interpreted a second time — by Ghostscript
        and then the printer — and a font the file only references is resolved
        again there, to something other than what pdfium chose for the preview.
        Rasterising is what makes the paper match the screen, because it is the
        preview's own renderer that draws it.
        """
        return self.bitmap_check.isChecked()

    def _raster_dpi(self, printer_dpi):
        """The resolution to rasterise at: the operator's choice when they have
        asked for a bitmap, the printer's own resolution otherwise."""
        if self.prints_as_bitmap():
            return self.bitmap_dpi.currentData() or 300
        return printer_dpi

    def _check_fonts(self):
        """Warn when the print path will not reproduce the preview.

        The first version of this asked whether the fonts were embedded, which
        is one reason among several and not the one that turned up first in
        practice: a file whose fonts *were* embedded still printed wrong, and
        got no warning at all. Every other reason — a broken font program, a
        Type 3, a bad CID map — would have slipped past the same way, because
        each is a separate thing to think of.

        So the question asked is the operator's own: put a page through the
        print path and draw the result with the preview's renderer. If it
        still looks the same, there is nothing to say. The font list is kept
        alongside it, as the usual explanation for a page that does not.

        Off the GUI thread. It runs Ghostscript over a single page and renders
        twice — about a quarter of a second, and the same on a 500-page
        document as on a one-page one — which is still far too long to spend
        in a dialog that is supposed to appear at once.
        """
        if not self.model.order or printers.WINDOWS:
            return          # there the preview's renderer draws on the printer
        from tools.jobs import Progress
        uid = self.model.order[0]
        try:
            path, index = self.model.page_source(uid, self.pdf_path)
        except (IndexError, KeyError):
            return
        self_ref = weakref.ref(self)

        def check_fonts(job):
            from tools.panels._prepress import unembedded_fonts
            from tools.printing.spool import print_path_redraws_the_page

            differs = bool(print_path_redraws_the_page(path, index, progress=Progress(job)))
            if not differs or job.cancelled:
                return [], differs
            try:
                return unembedded_fonts(path, page_index=index), differs
            except Exception:
                logging.debug("could not check fonts of %s", path, exc_info=True)
                return [], differs

        def deliver(result):
            obj = self_ref()
            if obj is not None and not _is_gone(obj) and not obj._closing:
                obj._on_fonts_checked(*result)

        self._font_job = submit_with_unlocked_sources(
            submit, check_fonts, (path,), owner=self, name="font-check", on_done=deliver)

    def _on_fonts_checked(self, names, differs):
        self._unembedded = list(names)
        self._print_differs = bool(differs)
        if not differs or self._printing or self.status_lbl.text():
            # Unembedded fonts that Ghostscript replaces with the same metrics
            # print correctly, and most documents have some — warning about
            # every one of them is how a warning stops being read.
            return
        if names:
            shown = ", ".join(names[:3]) + ("…" if len(names) > 3 else "")
            self.status_lbl.setText(tr(
                "Achtung: Der Ausdruck wird anders aussehen als die Vorschau "
                "— die Schriften {p1} sind nicht eingebettet. „Als Bitmap "
                "drucken“ druckt genau das, was die Vorschau zeigt."
            ).format(p1=shown))
        else:
            self.status_lbl.setText(tr(
                "Achtung: Der Ausdruck wird anders aussehen als die Vorschau. "
                "Die Schriften der Datei überstehen den Druckweg nicht. "
                "„Als Bitmap drucken“ druckt genau das, was die Vorschau "
                "zeigt."))

    def _note_user_change(self, *_):
        if not self._applying:
            self._settings_touched = True

    def _note_duplex_change(self, *_):
        if not self._applying:
            self._duplex_touched = True
            self._remember_duplex_choice()

    def _remember_duplex_choice(self):
        """Store the sides choice for the printer it was made on, at once.

        Remembering only when a job succeeded left a choice made but not yet
        printed invisible until the job ran: cancel the dialog, and the next
        open started one-sided. Written here it sticks across sessions, and
        the next *open* restores it — _restore_saved reads the same store. A
        switch does not carry it: the target printer starts from its
        system-defined default, and the remembered job is an open's, not a
        switch's."""
        name = self.printer_combo.currentData()
        if not name or name in ("lp", "none"):
            return
        try:
            saved = prefs.for_printer(name)
            saved["duplex"] = self.duplex_check.isChecked()
            saved["duplex_edge"] = self.duplex_edge_combo.currentData() or "long"
            prefs.remember(name, saved, make_last=False)
        except Exception:
            logging.debug("print: could not remember the duplex choice",
                          exc_info=True)

    def _load_queue_info(self, printer_name):
        """Refresh system defaults on each switch, off the GUI thread."""
        self._queue_request = None
        self._source_keyword = None
        self.source_combo.setEnabled(False)
        while self.source_combo.count() > 1:
            self.source_combo.removeItem(1)
        if not printer_name or printer_name in ("lp", "none"):
            return
        cached = printers.QUEUE_INFO.get(printer_name)
        if cached is not None and not self._use_system_printer_defaults:
            self._apply_queue_info(printer_name, cached)
            return
        self_ref = weakref.ref(self)
        request = self._queue_request = object()
        self._set_duplex_defaults_loading(self._use_system_printer_defaults)

        def _done(info):
            # A plain callable connected to the job's signal is not tied to
            # the dialog's lifetime: lpoptions can answer after the dialog is
            # gone, and touching a deleted dialog does not raise, it takes
            # the process down. Every other worker result here checks like
            # this one does now.
            obj = self_ref()
            if obj is not None and not _is_gone(obj) and obj._queue_request is request:
                obj._queue_request = None
                obj._apply_queue_info(printer_name, info)
                obj._set_duplex_defaults_loading(False)
                obj._clear_printer_defaults_status()

        submit(lambda job: printers.ask_queue(printer_name, job), owner=self,
               name="queue-info", on_done=_done, on_error=lambda _: _done({}))

    def _set_duplex_defaults_loading(self, loading):
        # An unchecked placeholder looks like a one-sided setting. Reveal the
        # controls only after applying the selected queue's answer.
        self.duplex_check.setVisible(not loading)
        self.duplex_edge_combo.setVisible(not loading)
        self._duplex_loading.setVisible(loading)
        self._on_preview_availability(self._preview_ready)

    def _clear_printer_defaults_status(self):
        if self.status_lbl.text() in (tr(LOADING_PRINTER_DEFAULTS), tr(DRIVER_CHOICES_APPLY),
                                      tr(DRIVER_IS_SILENT)):
            self.status_lbl.clear()

    def _apply_queue_info(self, printer_name, info):
        info = info or {}
        if info.get("sources") or info.get("defaults"):
            # A queue that did not answer is not a queue without trays. Kept,
            # one lpoptions timeout hid the trays until the program restarted.
            printers.QUEUE_INFO[printer_name] = info
        if printer_name != self.printer_combo.currentData():
            return                       # the user picked another printer
        self._applying = True
        try:
            self._apply_queue_info_now(printer_name, info)
        finally:
            self._applying = False

    def _apply_queue_info_now(self, printer_name, info):
        if printers.WINDOWS:
            self._apply_driver_abilities(info)

        # ── The trays ────────────────────────────────────────────────────────
        while self.source_combo.count() > 1:
            self.source_combo.removeItem(1)
        found = info.get("sources")
        if found:
            keyword, choices, default = found
            # The keyword is a property of the queue, not of the entry, so it
            # is held here and only the choice goes in the combo. Item data has
            # to be a plain string: QComboBox.findData compares Python objects
            # by identity, so a tuple rebuilt from parsed text never matches the
            # one that was stored — which is exactly what a remembered tray is.
            self._source_keyword = keyword
            for choice in choices:
                label = choice + (tr("  (Standard)") if choice == default else "")
                self.source_combo.addItem(label, choice)
            self.source_combo.setEnabled(True)
        else:
            # A queue with one tray, or none it will talk about. A combo with a
            # single entry would only be something else to read.
            self._source_keyword = None
            self.source_combo.setEnabled(False)

        if self._use_system_printer_defaults:
            # A switch resets to the system-defined default: the queue's duplex
            # setting when it reports one, one-sided when it has none. The
            # remembered job is what an *open* restores, not a switch — only an
            # edit made since the switch is flagged, and an answer that took a
            # second to arrive may not undo it.
            if not self._duplex_touched:
                self._sheet.set_sides(info.get("defaults") or {})
        elif not self._settings_touched:
            self._restore_saved(printer_name)
        self._sync_preview()

    # ── The Windows driver ───────────────────────────────────────────────────

    def _apply_driver_abilities(self, info):
        """Follow the driver. It answers after the dialog is open."""
        if not info:
            self.status_lbl.setText(tr(DRIVER_IS_SILENT))
            return
        self._show_driver_paper(info.get("paper", ""))
        self._hw_margin_mm = info.get("margin", self._hw_margin_mm)
        self._can_duplex = info.get("duplex", True)
        self._apply_driver_limits()

    def _apply_driver_limits(self):
        """Unlike CUPS and Qt, a Windows driver can be believed about duplex."""
        if not printers.WINDOWS or self._is_pdf_printer():
            self.properties_btn.setEnabled(False)
            return
        name = self.printer_combo.currentData()
        self.properties_btn.setEnabled(name in printers.QUEUE_INFO)
        if not self._can_duplex:
            self.duplex_check.setChecked(False)
            self.duplex_check.setEnabled(False)

    def _open_driver_window(self):
        """Show the driver's window, then show here what was changed in it."""
        try:
            answer = printers.driver_window(
                self._print_request([], None), int(self.winId()))
        except OSError as exc:
            logging.warning("driver window", exc_info=True)
            self._print_problem(
                tr("Druckereigenschaften nicht verfügbar"),
                tr("Die Druckereigenschaften lassen sich nicht öffnen. "
                   "Bitte prüfen, ob der Drucker noch installiert ist."),
                f"{type(exc).__name__}: {exc}")
            return
        if answer is None or _is_gone(self):
            return
        self._driver_settings, changes, sheet = answer
        self._settings_touched = True
        self._show_driver_paper(printers.paper_key(*sheet.millimetres))
        self._hw_margin_mm = sheet.margin_mm
        self._show_driver_choices(changes)
        self._sync_preview()
        self.status_lbl.setText(tr(DRIVER_CHOICES_APPLY))

    def _show_driver_paper(self, key):
        self._driver_paper = key
        size = paper_size_pt(key)
        if size:
            self._sheet.show_driver_sheet(
                key if size_pt(key) else "{:.0f} × {:.0f} mm".format(
                    *(side / MM_TO_PT for side in size)))

    def _show_driver_choices(self, changes):
        def pick(combo, data):
            index = combo.findData(data)
            if index >= 0:
                combo.setCurrentIndex(index)

        if "duplex" in changes:
            self._sheet.set_sides({"duplex": changes["duplex"] is not None,
                                   "duplex_edge": changes["duplex"]})
        if "mono" in changes:
            pick(self.color_combo, "mono" if changes["mono"] else "color")
        if "copies" in changes:
            self.copies_spin.setValue(changes["copies"])
        if "landscape" in changes:
            self._set_orient_idx(2 if changes["landscape"] else 1)

    # ── Remembering what was used last ───────────────────────────────────────

    def _current_settings(self):
        """The dialog's settings, in the shape prefs stores them."""
        opts = self._handling_opts()
        return {
            "paper":        self.paper_combo.currentData(),
            "paper_w":      self.paper_w_mm.value(),
            "paper_h":      self.paper_h_mm.value(),
            "orientation":  self.orient_idx,
            "color":        self.color_combo.currentData(),
            "scale":        self._scale_index(),
            "collate":      self.collate,
            "duplex":       self.duplex_check.isChecked(),
            "duplex_edge":  self.duplex_edge_combo.currentData(),
            "paper_source": ([self._source_keyword, self.source_combo.currentData()]
                             if self._source_keyword and self.source_combo.currentData()
                             else None),
            "comments_forms": self.comments_combo.currentData(),
            "handling":     self.handling,
            "tile_pct":     opts["tile_pct"],
            "overlap_mm":   opts["overlap_mm"],
            "cut_marks":    opts["cut_marks"],
            "labels":       opts["labels"],
            "nup_count":    opts["count"],
            "nup_order":    opts["order"],
            "nup_border":   opts["border"],
            "nup_rotate":   opts["nup_rotate"],
            "booklet_bind": opts["bind"],
            "booklet_side": opts["side"],
            "booklet_rotate": opts["booklet_rotate"],
        }

    def _restore_saved(self, printer_name):
        """Re-apply what this printer was last used with.

        Every field is optional and every one is checked against what the combo
        actually offers now — a saved paper size or tray may simply not exist on
        this queue any more, and a stale setting must not silently change what
        gets printed.
        """
        saved = prefs.for_printer(printer_name)
        if not saved:
            return

        def _combo_by_data(combo, value):
            if not isinstance(value, str):
                return
            idx = combo.findData(value)
            if idx >= 0:
                combo.setCurrentIndex(idx)

        def _valid_spin(spin, value):
            return (type(value) is int
                    and spin.minimum() <= value <= spin.maximum())

        self.paper_combo.blockSignals(True)
        self.paper_w_mm.blockSignals(True)
        self.paper_h_mm.blockSignals(True)
        try:
            valid_width = _valid_spin(self.paper_w_mm, saved.get("paper_w"))
            valid_height = _valid_spin(self.paper_h_mm, saved.get("paper_h"))
            if valid_width and valid_height:
                self.paper_w_mm.setValue(saved["paper_w"])
                self.paper_h_mm.setValue(saved["paper_h"])
            paper = saved.get("paper")
            if paper == self.PAPER_CUSTOM and not (valid_width and valid_height):
                # Never turn corrupt dimensions into a guessed custom sheet.
                self.paper_combo.setCurrentIndex(0)
            else:
                _combo_by_data(self.paper_combo, paper)
        finally:
            self.paper_combo.blockSignals(False)
            self.paper_w_mm.blockSignals(False)
            self.paper_h_mm.blockSignals(False)
        self._sync_custom_paper()
        orientation = saved.get("orientation")
        self._set_orient_idx(orientation if type(orientation) is int else None)
        _combo_by_data(self.color_combo, saved.get("color"))
        scale = saved.get("scale")
        self._set_scale_index(scale if type(scale) is int else None)
        # Not the percentage. It is reset to 100 % when the dialog closes
        # and is not a remembered setting — restoring it here is how a
        # one-off 70 % came back on the next job.
        _combo_by_data(self.comments_combo, saved.get("comments_forms"))
        if isinstance(saved.get("collate"), bool):
            (self._collate_sorted if saved["collate"]
             else self._collate_grouped).setChecked(True)
        if isinstance(saved.get("duplex"), bool):
            self.duplex_check.setChecked(saved["duplex"])
        _combo_by_data(self.duplex_edge_combo, saved.get("duplex_edge"))
        self.duplex_edge_combo.setEnabled(self.duplex_check.isChecked())
        source = saved.get("paper_source")
        # Only if this queue still uses the same keyword: a tray remembered from
        # a driver queue means nothing on a driverless one.
        if (isinstance(source, (list, tuple)) and len(source) == 2
                and all(isinstance(item, str) for item in source)
                and source[0] == self._source_keyword):
            _combo_by_data(self.source_combo, source[1])

        if _valid_spin(self.poster_pct, saved.get("tile_pct")):
            self.poster_pct.setValue(saved["tile_pct"])
        if _valid_spin(self.poster_overlap, saved.get("overlap_mm")):
            self.poster_overlap.setValue(saved["overlap_mm"])
        if isinstance(saved.get("cut_marks"), bool):
            self.poster_cutmarks.setChecked(saved["cut_marks"])
        if isinstance(saved.get("labels"), bool):
            self.poster_labels.setChecked(saved["labels"])
        # Unknown nup counts (a stale 3, a typo) fall back to 4, the default.
        if "nup_count" in saved:
            count = saved.get("nup_count")
            nup_idx = (self.nup_count.findData(count)
                       if type(count) is int and 0 <= count <= 2**31 - 1 else -1)
            self.nup_count.setCurrentIndex(nup_idx if nup_idx >= 0 else 1)
        _combo_by_data(self.nup_order, saved.get("nup_order"))
        if isinstance(saved.get("nup_border"), bool):
            self.nup_border.setChecked(saved["nup_border"])
        if isinstance(saved.get("nup_rotate"), bool):
            self.nup_rotate.setChecked(saved["nup_rotate"])
        _combo_by_data(self.booklet_bind, saved.get("booklet_bind"))
        _combo_by_data(self.booklet_side, saved.get("booklet_side"))
        if isinstance(saved.get("booklet_rotate"), bool):
            self.booklet_rotate.setChecked(saved["booklet_rotate"])
        # Tab last, so the preview sees the restored options.
        if saved.get("handling"):
            self._set_handling(saved["handling"])

    def _on_printers_enumerated(self, names, default):
        """A fresh enumeration has come back from the background thread.

        Usually it says exactly what the cache already said, and then there is
        nothing to do — rebuilding the combo under someone who is using it is
        worse than not refreshing at all. Only a real change redraws, and it
        keeps whatever printer is selected if that printer still exists.

        The cache is shared, and it is not the whole question: another dialog's
        job can set it while this dialog still shows the loading placeholder,
        and then an answer identical to the cache is the only thing that can
        fill this combo in. Compare against what the combo shows as well — a
        dialog stuck on the placeholder has to take the answer."""
        listed = [self.printer_combo.itemData(i)
                  for i in range(self.printer_combo.count())]
        if printers.LISTED == (list(names), default) and \
                listed == [PDF_PRINTER] + list(names):
            return
        current = self.printer_combo.currentData()
        if self._printing or (self._settings_touched and
                              current not in (None, "none", PDF_PRINTER) and
                              current not in names):
            # Keep the target and its settings together. A delayed refresh
            # must never redirect an edited job to a different printer.
            self._pending_printer_list = (names, default)
            return
        self._apply_printer_list(names, default,
                                 keep=current if current not in (None, "none") else None)

    def _apply_printer_list(self, names, default, keep=None):
        """Populate the combo from an enumerated printer list (GUI thread)."""
        printers.LISTED = (list(names), default)
        was_selected = self.printer_combo.currentData()

        try:
            self.printer_combo.currentIndexChanged.disconnect(self._on_printer_changed)
        except TypeError:
            pass   # not connected yet

        self.printer_combo.blockSignals(True)
        self.printer_combo.clear()
        self.printer_combo.setEnabled(True)
        # Always, and first — including when the machine has no queue at
        # all. A dead "Kein Drucker gefunden" row is not a way to get the
        # pages out; this is.
        self.printer_combo.addItem(tr("In PDF drucken"), PDF_PRINTER)
        for nm in names:
            self.printer_combo.addItem(nm, nm)
        # The one used last, if it is still there; otherwise the system default.
        # Reopening on the printer you actually print to is the whole point of
        # remembering it. Print to PDF is only that default when it was the
        # last thing used, not merely because it is the first row.
        for wanted in (keep, prefs.last_printer(), default):
            if not wanted:
                continue
            idx = self.printer_combo.findData(wanted)
            if idx >= 0:
                self.printer_combo.setCurrentIndex(idx)
                break
        else:
            # A real queue when there is one, otherwise the PDF target.
            self.printer_combo.setCurrentIndex(1 if names else 0)
        self.printer_combo.blockSignals(False)

        self.printer_combo.currentIndexChanged.connect(self._on_printer_changed)
        # Only when the selection actually moved, and only if the user has not
        # already made a choice. A refresh that finds the same printer selected
        # has nothing to apply; one that finds the selected printer gone would
        # otherwise undo the paper size and sides the operator just picked.
        # _apply_queue_info has honoured _settings_touched all along — this is
        # the Qt half of the same rule.
        if (self.printer_combo.currentData() != was_selected
                and not self._settings_touched):
            self._on_printer_changed()

    def _is_pdf_printer(self):
        return self.printer_combo.currentData() == PDF_PRINTER

    def _apply_pdf_target_limits(self):
        """Duplex, trays and copy count have nothing to do with a file.

        Acrobat greys them out for Adobe PDF. Leaving them live here would
        promise a two-sided PDF, which is not a thing this save produces.
        """
        if not self._is_pdf_printer():
            return
        self.copies_spin.setEnabled(False)
        self._collate_sorted.setEnabled(False)
        self._collate_grouped.setEnabled(False)
        self.duplex_check.setEnabled(False)
        self.duplex_edge_combo.setEnabled(False)
        self.source_combo.setEnabled(False)

    def _configure_pdf_printer(self):
        """Paper list for Print to PDF, with nothing that only a queue can do.

        "Wie im Drucker eingestellt" means each page keeps its own size —
        there is no queue whose default could be looked up. Picking A4 (or
        anything else) places the job on that sheet, the way Fit / Shrink /
        Feste Größe do for a real printer.
        """
        self._applying = True
        try:
            self._configure_pdf_printer_now()
        finally:
            self._applying = False
        self._settings_touched = False

    def _configure_pdf_printer_now(self):
        self._sheet.offer_papers(printers.fallback_papers())
        self._driver_settings, self._driver_paper = None, ""
        self._hw_margin_mm = 0.0
        self.duplex_check.setChecked(False)
        self._apply_pdf_target_limits()
        self._apply_driver_limits()
        self.source_combo.blockSignals(True)
        while self.source_combo.count() > 1:
            self.source_combo.removeItem(1)
        self.source_combo.setCurrentIndex(0)
        self.source_combo.blockSignals(False)
        self._source_keyword = None
        if not self._use_system_printer_defaults:
            self._restore_saved(PDF_PRINTER)
        # Restore may have ticked duplex from an old session. A file has
        # one side; don't show a checked box that does nothing.
        self.duplex_check.setChecked(False)
        self._apply_pdf_target_limits()
        self._sync_preview()
        self._on_preview_availability(self._preview_ready)

    def _ask_print_pdf_path(self):
        """Where Acrobat would open "Save PDF File As". None if cancelled."""
        from PyQt6.QtWidgets import QFileDialog
        base = os.path.splitext(os.path.basename(self.pdf_path or "dokument"))[0]
        path, _ = QFileDialog.getSaveFileName(
            self, tr("PDF speichern als"), base + ".pdf",
            tr("PDF Dateien (*.pdf)"))
        if not path:
            return None
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
            # The picker asked about the name as typed, not about this one.
            if os.path.lexists(path) and QMessageBox.question(
                    self, tr("PDF speichern als"),
                    tr("Vorhandene Dateien überschreiben?"),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return None
        if os.path.realpath(path) in self._source_files():
            # The open tab addresses its pages by their index in this file.
            # Writing the print output over it swaps them for flattened,
            # reordered or missing ones, and the original is gone.
            self._print_problem(
                tr("PDF nicht gespeichert"),
                tr("Die geöffnete PDF kann nicht überschrieben werden. "
                   "Bitte beim Drucken einen anderen Dateinamen wählen."), path)
            return None
        return path

    def _source_files(self):
        """Every file the open document still draws pages from."""
        paths = {self.pdf_path}
        paths.update(path for path, _index in self.model.foreign_src.values())
        return {os.path.realpath(path) for path in paths if path}

    def _take_pending_printers(self):
        """Apply a printer list that arrived while the old target was in use."""
        if self._pending_printer_list is None:
            return
        names, default = self._pending_printer_list
        current = self.printer_combo.currentData()
        if current in names or current == PDF_PRINTER:
            # Only once applied: a switch to another vanished queue used to
            # drop the list, and with it every printer added since.
            self._pending_printer_list = None
            self._apply_printer_list(names, default, keep=current)

    def _on_printer_changed(self, index=None):
        """Load the selected printer. A combo change starts from system defaults."""
        if index is not None:
            self._use_system_printer_defaults = True
            self._take_pending_printers()
        self._queue_request = None
        self._set_duplex_defaults_loading(False)
        self._clear_printer_defaults_status()
        try:
            if self._is_pdf_printer():
                self._configure_pdf_printer()
            else:
                self._configure_queue(self.printer_combo.currentData())
        except Exception:
            logging.warning("Printer capability query failed", exc_info=True)

    def _configure_queue(self, printer_name):
        """Offer what this queue can do, starting from its own defaults."""
        # Coming back from Print to PDF, which had greyed these out.
        self.copies_spin.setEnabled(True)
        self._collate_sorted.setEnabled(True)
        self._collate_grouped.setEnabled(True)
        # What was set in a driver's window belongs to that printer.
        self._driver_settings, self._driver_paper = None, ""
        self._can_duplex = True
        info = printers.find(printer_name)
        if printers.WINDOWS:
            self._sheet.leave_paper_to_driver()
        else:
            self._sheet.offer_papers(
                (printers.queue_papers(info) if info else []) or printers.fallback_papers())

        # Restore saved sides on open. After a switch the controls stay hidden
        # while the queue supplies its default; start from simplex so a queue
        # with no answer cannot inherit the previous setting. Rebuilding the
        # controls must not overwrite saved preferences.
        self.duplex_check.setEnabled(True)
        saved = ({} if self._use_system_printer_defaults
                 else prefs.for_printer(printer_name))
        self._applying = True
        try:
            self._sheet.set_sides(saved)
        finally:
            self._applying = False

        # Same lesson as duplex: Qt's colour query is not to be trusted on
        # driverless/IPP queues. It reports defaultColorMode() == GrayScale for
        # an EPSON ET-8500 and for both Xerox colour presses here, and the old
        # code turned that into "open in Graustufen" *and* disabled the control
        # — so a colour press printed monochrome and the user could not switch
        # it back.
        #
        # The control is therefore always enabled and always opens on
        # "Drucker-Standard", which sends no colour option at all. A mono-only
        # printer is worth a hint, never a lock.
        self.color_combo.setEnabled(True)
        self.color_combo.blockSignals(True)
        self.color_combo.setCurrentIndex(0)          # "Drucker-Standard"
        self.color_combo.blockSignals(False)

        # Determines how the preview and the baked-in Fit / Shrink behave.
        self._hw_margin_mm = printers.hardware_margin(info) if info else 3.0

        self._sync_preview()
        # Everything above was the dialog setting itself up, not the user.
        self._settings_touched = False
        self._duplex_touched = False

        # The cached answer can apply synchronously, including saved
        # preferences. Load it after building the destination's controls.
        self._load_queue_info(printer_name)
        self._apply_driver_limits()

    def comments_forms_mode(self):
        """Acrobat Comments & Forms choice, as the spooler names it."""
        return self.comments_combo.currentData() or DOCUMENT

    def _sync_preview(self):
        """Push current dialog settings into the preview widget."""
        if _is_gone(self) or _is_gone(self._preview):
            return
        # Booklet uses a landscape spread. Size can only choose sheet axes
        # when paper is known; otherwise the queue or source owns them.
        self._sync_orientation_controls()
        if self.booklet_from.value() > self.booklet_to.value():
            target = (self.booklet_from if self.sender() is self.booklet_to
                      else self.booklet_to)
            target.blockSignals(True)
            target.setValue(self.booklet_to.value() if target is self.booklet_from
                            else self.booklet_from.value())
            target.blockSignals(False)
        self._preview.update_settings(
            scale_idx  = self._scale_index(),
            scale_pct  = self.scale_pct.value(),
            paper_key  = (self.selected_paper() if self.handling == "size"
                          else self._imposition_paper()),
            orient_idx = self.orient_idx,
            margin_mm  = 0.0 if self._is_pdf_printer() else self._hw_margin_mm,
            comments_forms = self.comments_forms_mode(),
            handling = self.handling,
            handling_opts = self._handling_opts(),
            physical = not self._is_pdf_printer(),
        )

    def _sync_orientation_controls(self):
        paper = self.selected_paper()
        enabled = self.handling != "booklet" and paper_size_pt(paper) is not None
        for button in self._orient_btns:
            button.setEnabled(enabled and not self._printing)

    def _get_pages(self, *, report_error=True):
        """Resolve the same strict selection for preview and printing."""
        def invalid(message):
            if report_error:
                self.status_lbl.setText(message)
            return None

        n = len(self.model.order)
        if self.radio_all.isChecked():
            return self._ordered_pages(list(range(n)))
        if self.radio_current.isChecked():
            current = self._current_page_pos()
            if current is None:
                return invalid(tr(
                    "Aktuelle Seite kann nicht ermittelt werden — bitte "
                    "»Alle Seiten« oder einen Bereich wählen."))
            return [current]

        text = self.range_edit.text().strip()
        if not text:
            return invalid(tr("Bitte einen Seitenbereich eingeben (z. B. 1-3, 5)."))
        pages = set()
        try:
            for part in text.split(","):
                part = part.strip()
                if not part:
                    continue
                start, dash, end = part.partition("-")
                lo = int(start)
                hi = int(end) if dash else lo
                if not 1 <= lo <= hi <= n:
                    raise ValueError()
                pages.update(range(lo - 1, hi))
        except ValueError:
            return invalid(tr(
                "Ungültiger Seitenbereich — bitte Zahlen zwischen 1 und {n} eingeben."
            ).format(n=n))
        if not pages:
            return invalid(tr("Kein gültiger Seitenbereich für {n}-seitige Datei.").format(n=n))
        return self._ordered_pages(sorted(pages))

    def _on_preview_availability(self, ready):
        self._preview_ready = bool(ready)
        button = getattr(self, "print_btn", None)
        if button is not None and not _is_gone(button):
            printer = self.printer_combo.currentData()
            button.setEnabled(self._preview_ready and not self._printing
                              and printer not in (None, "none")
                              and self._queue_request is None)

    def _set_printing(self, busy):
        """Disable/re-enable controls while a print job is in progress."""
        self._printing = bool(busy)
        for w in [self.printer_combo, self.copies_spin,
                  self.paper_combo,
                  self.paper_w_mm, self.paper_h_mm,
                  self.color_combo,
                  self._collate_sorted, self._collate_grouped,
                  self.duplex_check, self.duplex_edge_combo,
                  self.source_combo, self.comments_combo,
                  self.radio_all, self.radio_current, self.radio_range,
                  self.range_edit, self.reverse_check, self.bitmap_check, self.bitmap_dpi,
                  self._handling_bar,
                  self.scale_fit, self.scale_fixed, self.scale_shrink,
                  self.scale_pct,
                  self.poster_pct, self.poster_overlap,
                  self.poster_cutmarks, self.poster_labels,
                  self.nup_count, self.nup_order,
                  self.nup_border, self.nup_rotate,
                  self.booklet_side, self.booklet_bind,
                  self.booklet_from, self.booklet_to, self.booklet_rotate]:
            w.setEnabled(not busy)
        for btn in self.findChildren(QPushButton):
            btn.setEnabled(not busy)
        # The edge selector is only usable while duplex is on — re-sync it to
        # the checkbox after a job so it doesn't stay enabled when duplex is off.
        if not busy:
            self.duplex_edge_combo.setEnabled(self.duplex_check.isChecked())
            # Likewise the tray: a queue that offers no choice of one must not
            # come back from a job with an empty combo suddenly enabled.
            self.source_combo.setEnabled(self.source_combo.count() > 1)
            self.bitmap_dpi.setEnabled(self.bitmap_check.isChecked())
            self.range_edit.setEnabled(self.radio_range.isChecked())
            self._size_pane.sync_pct()
            self._apply_pdf_target_limits()
            self._apply_driver_limits()
            self._sync_orientation_controls()
            self._preview._update_nav_label()
        self._on_preview_availability(self._preview.ready_for_print())

    def _print_blocker(self):
        """Why the current settings cannot be printed yet, or None."""
        printer_name = self.printer_combo.currentData()
        if not printer_name or printer_name == "none":
            return tr("Kein Drucker verfügbar.")
        if self._queue_request is not None:
            return tr(LOADING_PRINTER_DEFAULTS)
        if self.handling != "size" and not self._imposition_paper():
            if printers.WINDOWS and not self._is_pdf_printer():
                return tr(DRIVER_IS_SILENT)     # there is no paper list to choose from
            return tr("Poster, Mehrere und Broschüre benötigen ein bekanntes "
                      "Papierformat. Bitte eine Papiergröße wählen.")
        if not self._preview.ready_for_print():
            return tr(
                "Die Vorschau ist noch nicht bereit. Bitte warten, bis alle "
                "Seiteninformationen geladen sind, oder den angezeigten Fehler "
                "beheben.")
        # Before the save dialog: an encrypted file is refused whatever the
        # target, and making the operator pick a destination for a job that
        # cannot run is a dialog for nothing.
        try:
            from tools.pdf_access import is_locked
            if is_locked(self.pdf_path):
                return tr("Fehler: PDF ist passwortgeschützt — "
                          "bitte zuerst entsperren.")
        except Exception:
            logging.debug("could not check whether the PDF is encrypted; "
                          "letting the print attempt report it", exc_info=True)
        return None

    def _print_request(self, pages, save_pdf):
        """The job as the controls describe it now, for a worker to carry out."""
        printer_name = self.printer_combo.currentData()
        tray = self.source_combo.currentData()         # None = printer default
        return PrintRequest(
            pdf_path=self.pdf_path, model=self.model, pages=pages,
            printer_name=printer_name,
            copies=self.copies_spin.value(), collate=self.collate,
            duplex=self.duplex_check.isChecked(),
            duplex_edge=self.duplex_edge_combo.currentData() or "long",
            color_mode=self.color_combo.currentData() or "auto",
            paper_source=(self._source_keyword, tray) if tray else None,
            paper_key=self.selected_paper(), orient_idx=self.orient_idx,
            scale_idx=self._scale_index(), scale_pct=self.scale_pct.value(),
            comments_forms=self.comments_forms_mode(),
            handling=self.handling, handling_opts=self._handling_opts(),
            as_bitmap=self.prints_as_bitmap(),
            raster_dpi=self._raster_dpi(printers.printer_dpi(printer_name)),
            hw_margin_mm=0.0 if save_pdf else self._hw_margin_mm,
            save_pdf=save_pdf, driver_settings=self._driver_settings)

    def _do_print(self):
        if self._printing:
            return
        pages = self._get_pages()
        if pages is None:
            return
        if not pages:
            self.status_lbl.setText(tr("Keine Seiten ausgewählt."))
            return
        blocker = self._print_blocker()
        if blocker is not None:
            self.status_lbl.setText(blocker)
            return

        save_pdf = None
        if self._is_pdf_printer():
            # Asked here, on the GUI thread, before any of the job starts.
            # Cancelling the save dialog must not spool anything.
            save_pdf = self._ask_print_pdf_path()
            if not save_pdf:
                return
            self._pdf_dest = save_pdf

        request = self._print_request(pages, save_pdf)
        self.status_lbl.setText(
            tr("Sende {n} Seite(n) an »{name}«…").format(
                n=len(pages), name=self.printer_combo.currentText()))
        self._set_printing(True)
        self._show_print_progress()

        self_ref = weakref.ref(self)
        self._print_cancelled = False
        reporter = self._print_reporter = JobReporter()

        def gone():
            obj = self_ref()
            return obj is None or _is_gone(obj)

        def deliver(event):
            # A cancelled worker can already have results waiting in Qt's
            # queue when the operator starts another print job.
            if gone() or reporter.cancelled:
                return
            obj = self_ref()
            if obj is None or obj._print_reporter is not reporter:
                return
            kind, args = event
            {"qt": obj._draw_handoff, "status": obj._print_status.emit,
             "finished": obj._print_finished.emit,
             "failed": obj._print_failed.emit}[kind](*args)

        try:
            self._print_job = submit_with_unlocked_sources(
                submit, PrintJob(request, reporter, gone), request.source_paths(),
                owner=self, name="print-job", on_data=deliver)
        except Exception as exc:
            logging.exception("could not start print preparation")
            self._on_print_failed(str(exc) or type(exc).__name__)

    def _show_print_progress(self):
        """A small window takes the place of this one while the job is sent."""
        self._progress = _ProgressPopup(self.parentWidget() and self.parentWidget().window(),
                                        self._cancel_print_job)
        self._progress.setWindowTitle(tr("Drucken"))
        self._progress.setWindowModality(Qt.WindowModality.ApplicationModal)
        self._progress.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        progress_layout = QVBoxLayout(self._progress)
        progress_layout.setContentsMargins(20, 18, 20, 16)
        progress_layout.setSpacing(12)
        self._progress_label = QLabel(tr("Druckauftrag wird vorbereitet…"))
        self._progress_label.setWordWrap(True)
        self._progress_label.setTextFormat(Qt.TextFormat.PlainText)
        # Room for two lines, so that a long stage does not move the bar.
        self._progress_label.setMinimumHeight(2 * self._progress_label.fontMetrics().lineSpacing())
        self._progress_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
        progress_layout.addWidget(self._progress_label)
        self._job_progress = QProgressBar()
        self._job_progress.setAccessibleName(tr("Fortschritt des Druckauftrags"))
        self._job_progress.setTextVisible(False)
        self._job_progress.setFixedHeight(8)
        self._job_progress.setRange(0, 0)       # busy until the first page is counted
        progress_layout.addWidget(self._job_progress)
        # A job used to be uncancellable once it had started: the popup is
        # modal without a close button, and the disabled dialog stayed
        # until the job ended on its own — minutes on a large Ghostscript job.
        # Abbrechen stops the job and clears the busy state, and the popup's
        # Esc does the same (see _ProgressPopup); a cancelled job delivers no
        # result, so nothing else would.
        progress_buttons = QHBoxLayout()
        progress_buttons.addStretch()
        self._progress_cancel = QPushButton(tr("Abbrechen"))
        self._progress_cancel.setObjectName("secondaryBtn")
        self._progress_cancel.clicked.connect(self._cancel_print_job)
        progress_buttons.addWidget(self._progress_cancel)
        progress_layout.addLayout(progress_buttons)
        self._progress.setMinimumWidth(420)
        self._progress.show()
        self._step_aside()

    def _step_aside(self):
        if self.isVisible():
            self._place = self.pos()
            self._stepped_aside = True
            self.hide()

    def _step_back(self):
        """The job was stopped or failed: here are the settings again."""
        if self._stepped_aside:
            self.move(self._place)
            self.show()
            self._stepped_aside = False
            self.activateWindow()

    def _on_print_status(self, update):
        if self._print_cancelled:
            return          # a cancelled job's late progress must not
                            # overwrite the "abgebrochen" status line
        if isinstance(update, PageProgress):
            title = tr("Bogen {page} ({position}/{total})") if update.sheet else tr(
                "Seite {page} ({position}/{total})")
            title = title.format(page=update.page, position=update.position, total=update.total)
            msg = f"{title} — {update.stage}"
        else:
            msg = update
        self.status_lbl.setText(msg)
        if self._progress is None:
            return

        self._progress_label.setText(msg)
        if isinstance(update, PageProgress):
            start, end = {"collect": (0, 20), "layout": (25, 45),
                          "normalize": (45, 80), "render": (45, 80),
                          "output": (80, 95)}[update.phase]
            finished = update.position - 1 + update.completed / max(1, update.steps)
            pct = start + int((end - start) * finished / update.total)
            self._set_job_progress(max(self._job_progress.value(), pct))
        elif update == tr("Sende an Drucker…"):
            self._set_job_progress(95)
        # Repaint also during synchronous Qt drawing on the GUI thread.
        # Avoid pumping events in the middle of a native printer call.
        self._progress.repaint()

    def _set_job_progress(self, percent):
        self._job_progress.setRange(0, 100)
        self._job_progress.setValue(percent)

    def _close_progress(self):
        if self._progress is not None:
            self._progress.close()
            self._progress.deleteLater()
            self._progress = None

    def _cancel_print_job(self):
        """Cancel before handoff, or explain why handoff can no longer be stopped."""
        reporter = getattr(self, "_print_reporter", None)
        if reporter is not None:
            if not reporter.cancel():
                message = tr("Der Druckauftrag wird bereits übergeben und kann nicht "
                             "mehr abgebrochen werden.")
                self.status_lbl.setText(message)
                if self._progress is not None:
                    self._progress_label.setText(message)
                    self._progress_cancel.setEnabled(False)
                return
        elif self._print_job is not None:
            self._print_job.cancel()
        self._print_cancelled = True
        self._print_reporter = None
        self._close_progress()
        self._set_printing(False)
        self.status_lbl.setText(tr("Druckauftrag abgebrochen."))
        self._step_back()

    def _print_problem(self, heading, reason, details):
        # Keep the settings and their geometry intact. The operator must see
        # the outcome before Enter can act on the print controls again.
        self._step_aside()
        ask(self, heading, reason, [("", tr("Zurück zum Druckdialog"))],
            bad=True, details=details)
        if not _is_gone(self) and not self._closing:
            self._step_back()
            self.cancel_btn.setFocus()

    def _on_print_failed(self, msg):
        if self._print_cancelled:
            return          # the cancel handler owns the dialog now
        reporter = self._print_reporter
        self._print_reporter = None
        self._close_progress()
        self.status_lbl.clear()
        self._set_printing(False)
        # Both the worker and the GUI-thread Qt path can lose confirmation.
        # A file destination never needs a warning about duplicate prints.
        details = msg.strip() or tr("Druckfehler:")
        if self._is_pdf_printer():
            heading = tr("PDF nicht gespeichert")
        elif reporter and reporter.handoff_started and msg != tr("Druckauftrag abgebrochen."):
            self._print_problem(
                tr("Druckauftrag nicht bestätigt"),
                tr("Bitte zuerst am Drucker oder in der Druckerwarteschlange prüfen, "
                   "ob der Auftrag angekommen ist. Sonst wird vielleicht doppelt gedruckt."),
                details)
            return
        else:
            heading = tr("Druckauftrag nicht gesendet")
        reason = details.splitlines()[0]
        if len(reason) > 260:
            reason = reason[:260].rstrip() + " …"
        self._print_problem(heading, reason, details)

    def _finish(self, pages, copies, skipped, dropped=None):
        # A cancelled job delivers no result; this guard is for the race
        # where the result was queued before the cancel landed. The cancel
        # handler has already restored the dialog — a late finish must not
        # overwrite its status line or close the dialog the operator wants
        # to retry from.
        if self._print_cancelled:
            return
        # Remember how this was printed, so the next document opens on it.
        # Here rather than at the moment of sending: settings that ended in an
        # error are not the ones to come back to.
        try:
            prefs.remember(self.printer_combo.currentData(),
                           self._current_settings())
        except Exception:
            logging.debug("print: could not remember the settings", exc_info=True)

        # Count what was actually sent, not what was asked for: a page that
        # could not be read was already dropped from the job, so reporting the
        # requested figure told the operator more sheets were coming than the
        # printer had been given — while listing the skipped pages in the same
        # breath.
        sent  = max(0, len(pages) - len(skipped or []))
        imposed = self.handling in ("poster", "nup", "booklet")
        duplex = self.duplex_check.isChecked() and not self._is_pdf_printer()
        impressions = sent * copies
        if duplex and self.collate:
            total = ((sent + 1) // 2) * copies
        elif duplex:
            total = sent * ((copies + 1) // 2)
        else:
            total = sent * copies
        unit = tr("Bogen") if imposed else tr("Seite(n)")
        if self._is_pdf_printer():
            if imposed:
                msg = tr("PDF gespeichert ({pages} Bogen): {path}").format(
                    pages=sent, path=getattr(self, "_pdf_dest", ""))
            else:
                msg = tr("PDF gespeichert ({pages} Seite(n)): {path}").format(
                    pages=sent, path=getattr(self, "_pdf_dest", ""))
        elif duplex:
            msg = tr(
                "Druckauftrag gesendet: {impressions} Druckseiten auf {total} "
                "Blatt ({pages} {unit} × {copies} Kopie(n), beidseitig).").format(
                    impressions=impressions, total=total, pages=sent,
                    unit=unit, copies=copies)
        else:
            msg = tr(
                "Druckauftrag gesendet: {pages} {unit} × {copies} Kopie(n) "
                "= {total} Blatt.").format(
                    pages=sent, unit=unit, copies=copies, total=total)
        if skipped:
            msg += tr("  (Übersprungen: S. {skipped})").format(skipped=skipped)
        if dropped:
            # An imposed job cannot carry its unreadable pages in the sheet
            # count: they never reached the sheet, and `skipped` counts
            # against the pages this result is about — sheets, for an imposed
            # job — so folding source positions into it would corrupt the
            # count above. They travel beside it and are named beside it.
            msg += tr("  (Nicht lesbar, nicht gedruckt: S. {dropped})").format(
                dropped=dropped)
        self.status_lbl.setText(msg)
        if self._progress is not None:
            self._progress_label.setText(
                tr("Fertig — PDF gespeichert.") if self._is_pdf_printer()
                else tr("Fertig — an Drucker gesendet."))
            self._set_job_progress(100)
            self._progress_cancel.setEnabled(False)
        # What was sent is still to be read when both windows are gone.
        AppState.get().status_message.emit(msg)
        # Briefly show 100 %, then close the popup AND the print dialog.
        QTimer.singleShot(600, self._after_print_close)

    def _after_print_close(self):
        self._close_progress()
        self.accept()

    def _draw_handoff(self, handoff):
        """Draw the worker's staged pages, then let it delete them."""
        request, source = handoff.request, handoff.source
        try:
            self._qt_send_to_printer(
                handoff.rendered, handoff.skipped, source.pages, request.copies,
                request.color_mode, request.collate, request.duplex,
                request.duplex_edge, request.printer_name, request.paper_key,
                source.orient_idx, request.raster_dpi, source.dropped,
                handoff.reporter, scale_idx=source.scale_idx)
        finally:
            handoff.done.set()

    def _qt_send_to_printer(self, rendered, skipped, pages, copies, color_mode,
                             collate, duplex, duplex_edge, printer_name,
                             paper_key, orient_idx, render_dpi=None,
                             dropped=None, reporter=None, scale_idx=FIXED):
        """Draw pre-rendered images to QPrinter.  MUST run on the GUI thread."""
        if _is_gone(self) or self._print_cancelled:
            return          # the operator stopped this job; sending now would
                            # put on paper what Abbrechen just took back
        try:
            qt_output.send(
                rendered, [p for p in pages if p + 1 not in skipped], copies,
                color_mode, collate, duplex, duplex_edge, printer_name, paper_key,
                orient_idx, render_dpi, scale_idx=scale_idx,
                sheets=self.handling != "size", report=self._on_print_status,
                begin_handoff=reporter.begin_handoff if reporter is not None else None)
        except Exception as e:
            self._on_print_failed(str(e))
        else:
            # Outside the try: the pages are at the printer, and trouble in
            # reporting that must not come out as a failed print to repeat.
            self._finish(pages, copies, skipped, dropped)
