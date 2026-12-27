"""The page manager controls and commands on the live PageModel."""
import logging
import os
import shutil
import tempfile
from typing import NamedTuple
from contextlib import ExitStack, closing

from PyQt6 import sip

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QIntValidator
from PyQt6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel,
                             QInputDialog, QLineEdit, QMenu, QMessageBox, QProgressDialog, QPushButton, QScrollArea, QSizePolicy,
                             QToolButton, QVBoxLayout, QWidget)
from tools.app_state import AppState
from tools.controls import CommandRow, IconButton, PagesSwitch
from tools.export import export_pdf_parts
from tools.i18n import tr
from tools.jobs import Cancelled, Progress, submit
from tools.pagebox import displayed_size, write_view_pages
from tools.pdf_access import retain_unlocked_copy, submit_with_unlocked_sources
from tools.scrollbar import use_slim_scrollbars
from tools.temp_ownership import delete_at_exit, keep_copy
from tools.theme import _TV, _register_themed
from tools.viewer.model import _parse_positions, _positions_to_str
from tools.viewer.shortcuts import ThumbGridShortcutFilter

# Blank pages can be copied to another tab. Their source files must survive
# the originating tab and its undo history.
_blank_sources = None
# Inserted pages can outlive their originating tab through clipboard copies or
# undo history, so their immutable source copies live until application exit.
_inserted_sources = None


class _PageSnapshot(NamedTuple):
    order: list
    rotations: dict
    src: dict
    next_uid: int
    foreign_src: dict
    pdf_path: str


class ManagePanel(QWidget):
    closed = pyqtSignal()
    greyscale_requested = pyqtSignal()

    # Shared cross-tab clipboard: list of (pdf_path, orig_page_idx, rotation)
    _shared_clipboard: list = []

    def __init__(self, model, pdf_path, grid, tab, status, parent=None):
        super().__init__(parent)
        self.setObjectName("managePanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.model = model
        self.pdf_path = pdf_path
        self.grid = grid
        self.tab = tab
        self.status = status
        self._history = []
        self._redo_stack = []
        self._orientation_job = None
        self.grid.order_changed.connect(self._cancel_orientation_selection)
        self.grid.selection_changed.connect(self._cancel_orientation_selection)
        self.setFixedWidth(296)
        self._setup()
        self._filter = ThumbGridShortcutFilter(
            self.isVisible, self.grid, self._delete, self._copy,
            self._cut, self._paste, self._undo, self._redo, parent=self)
        _register_themed(self)
        self._apply_theme()
        self.update_info()

    def _setup(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 1, 0)      # the line at the right
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        use_slim_scrollbars(scroll)
        # Unlike a grid, this column mostly fits, and then needs no bar.
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        body = QWidget()
        body.setObjectName("manageOptions")
        options = QVBoxLayout(body)
        options.setContentsMargins(18, 4, 18, 14)
        options.setSpacing(6)
        scroll.setWidget(body)
        self._switch = PagesSwitch(grey=False)
        self._switch.grey.clicked.connect(self.greyscale_requested)
        top = QHBoxLayout()
        top.setContentsMargins(18, 12, 18, 4)
        top.addWidget(self._switch)
        outer.addLayout(top)
        outer.addWidget(scroll)

        self._section(options, tr("Auswahl"))
        self.sel_edit = QLineEdit()
        self.sel_edit.setPlaceholderText(tr("z. B. 1, 3, 5-8"))
        self.sel_edit.setAccessibleName(tr("Seitenbereich"))
        self.sel_edit.setToolTip(tr("Seitenbereich eingeben und mit Enter bestätigen"))
        self.sel_edit.returnPressed.connect(self._apply_sel_edit)
        self.sel_edit.setTextMargins(0, 0, 26, 0)
        options.addWidget(self.sel_edit)
        self._clear_button = IconButton("x", tr("Auswahl aufheben  (Strg+D)"),
                                        size=26, sign_size=14)
        self._clear_button.clicked.connect(self.grid.deselect_all)
        inside = QHBoxLayout(self.sel_edit)
        inside.setContentsMargins(0, 0, 3, 0)
        inside.addWidget(self._clear_button, 0, Qt.AlignmentFlag.AlignRight)

        selection = self._menu(tr("Auswählen"))
        menu = selection.menu()
        menu.addAction(tr("Alle auswählen  (Strg+A)"), self.grid.select_all)
        self._clear_action = menu.addAction(
            tr("Auswahl aufheben  (Strg+D)"), self.grid.deselect_all)
        menu.addAction(tr("Auswahl umkehren"), self._invert_selection)
        menu.addSeparator()
        menu.addAction(tr("Hochformatseiten"), lambda: self._select_orientation(portrait=True))
        menu.addAction(tr("Querformatseiten"), lambda: self._select_orientation(portrait=False))
        menu.addSeparator()
        menu.addAction(tr("Ungerade Seiten"), lambda: self._select_every(2, start=0))
        menu.addAction(tr("Gerade Seiten"), lambda: self._select_every(2))
        menu.addAction(tr("Jede n-te Seite …"), self._show_interval)
        options.addWidget(selection)

        self._interval_row = QWidget()
        self._interval_row.setObjectName("manageInterval")
        interval_layout = QHBoxLayout(self._interval_row)
        interval_layout.setContentsMargins(0, 0, 0, 0)
        interval_layout.setSpacing(8)
        self._interval = QLineEdit("2")
        self._interval.setValidator(QIntValidator(1, 2_147_483_647, self._interval))
        self._interval.setAccessibleName(tr("Seitenabstand"))
        self._interval.returnPressed.connect(self._apply_interval)
        self._interval.setFixedWidth(56)
        interval_layout.addWidget(QLabel(tr("Jede")))
        interval_layout.addWidget(self._interval)
        interval_layout.addWidget(QLabel(tr(". Seite")))
        interval_layout.addStretch()
        apply = QPushButton(tr("Anwenden"))
        apply.setObjectName("secondaryBtn")
        apply.clicked.connect(self._apply_interval)
        self._interval.textChanged.connect(
            lambda: apply.setEnabled(self._interval.hasAcceptableInput()))
        interval_layout.addWidget(apply)
        options.addWidget(self._interval_row)
        self._interval_row.hide()

        self._section(options, tr("Bearbeiten"))
        rotation = QHBoxLayout()
        rotation.setSpacing(6)
        self._rotate_buttons = []
        for sign, description, degrees in (
            ("rl", tr("Auswahl 90° gegen den Uhrzeigersinn drehen"), 270),
            ("rr", tr("Auswahl 90° im Uhrzeigersinn drehen"), 90),
        ):
            button = IconButton(sign, description, size=36, sign_size=22)
            button.setObjectName("framedIcon")
            button.setFixedSize(48, 36)
            button.clicked.connect(lambda _=False, deg=degrees: self.grid.rotate_selected(deg))
            rotation.addWidget(button)
            self._rotate_buttons.append(button)
        rotation.addStretch()
        options.addLayout(rotation)
        copy = CommandRow("copy", tr("Kopieren"), self._copy, keys=tr("Strg+C"))
        cut = CommandRow("cutt", tr("Ausschneiden"), self._cut, keys=tr("Strg+X"))
        delete = CommandRow("bin", tr("Löschen"), self._delete, keys=tr("Entf"), danger=True)
        self._command_rows(options, copy, cut, delete)

        self._insert_place = self._section(
            options, tr("Einfügen ").strip(), note=True)   # "Insert"; the other key is "Paste"
        self._paste_row = CommandRow("paste", tr("Kopierte Seiten"), self._paste,
                                     keys=tr("Strg+V"))
        self._command_rows(
            options, CommandRow("page", tr("Leere Seite"), self._insert_blank),
            CommandRow("folder", tr("Aus Datei(en) …"), self._insert_from_file),
            self._paste_row)

        self._output_what = self._section(options, tr("Ausgeben"), note=True)
        extract = CommandRow("out", tr("Auswahl als PDF …"), self._extract)
        open_tab = CommandRow("tabn", tr("Auswahl in neuem Tab"), self._open_as_tab)
        self._command_rows(
            options, CommandRow("each", tr("In einzelne Dateien …"), self._split),
            extract, open_tab)
        options.addStretch()
        # What only works on picked pages. Grey without them, never gone.
        self._need_selection = (self._clear_button, *self._rotate_buttons,
                                copy, cut, delete, extract, open_tab)

        # One strip follows the active selection inside the viewport. Creating
        # controls for each page would defeat the grid's cheap tab switch.
        self._page_actions = QWidget(self.grid)
        self._page_actions.setObjectName("managePageActions")
        self._page_actions.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        strip = QVBoxLayout(self._page_actions)
        strip.setContentsMargins(3, 3, 3, 3)
        strip.setSpacing(3)
        for sign, label, slot in (
            ("rl", tr("Auswahl 90° gegen den Uhrzeigersinn drehen"),
             lambda: self.grid.rotate_selected(270)),
            ("rr", tr("Auswahl 90° im Uhrzeigersinn drehen"),
             lambda: self.grid.rotate_selected(90)),
            ("plus", tr("Leere Seite nach der Auswahl einfügen"), self._insert_blank),
            ("x", tr("Löschen  (Entf)"), self._delete),
        ):
            button = IconButton(sign, label, size=28, sign_size=16)
            button.clicked.connect(lambda _=False, slot=slot: slot())
            strip.addWidget(button)
        self._page_actions.setFixedSize(self._page_actions.sizeHint())
        self.grid.set_page_actions(self._page_actions)

    @staticmethod
    def _section(layout, text, note=False):
        """A heading. With `note`, returns the label of the remark beside it."""
        layout.addSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(8)
        label = QLabel(text)
        label.setObjectName("sectionLabel")
        row.addWidget(label)
        remark = QLabel()
        remark.setObjectName("dimLabel")
        row.addWidget(remark, 1)
        layout.addLayout(row)
        return remark if note else None

    @staticmethod
    def _command_rows(layout, *rows):
        # They reach a little beyond the headings, so that the icons line up
        # with the text above them and the hovered row does not.
        block = QVBoxLayout()
        block.setContentsMargins(-8, 0, -8, 0)
        block.setSpacing(0)
        for row in rows:
            block.addWidget(row)
        layout.addLayout(block)

    def _menu(self, label):
        button = QToolButton(self)
        button.setObjectName("manageMenuButton")
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        button.setText(label)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(button)
        button.setMenu(menu)
        return button

    def showEvent(self, e):
        super().showEvent(e)
        QApplication.instance().installEventFilter(self._filter)
        self.update_info()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._cancel_orientation_selection()
        QApplication.instance().removeEventFilter(self._filter)

    def _apply_theme(self):
        t = _TV
        self.setStyleSheet(
            f"QWidget#managePanel{{background:{t['panel_bg']};"
            f"border-right:1px solid {t['border']};}}"
            f"QScrollArea,QWidget#manageOptions,QWidget#manageInterval"
            f"{{background:{t['panel_bg']};}}"
            f"QToolButton#manageMenuButton{{background:{t['raise']};color:{t['text']};"
            f"border:1px solid {t['border']};border-radius:6px;padding:0 10px;"
            f"min-height:30px;text-align:left;}}"
            f"QToolButton#manageMenuButton:hover{{background:{t['hover']};}}"
            f"QToolButton#manageMenuButton:focus{{border-color:{t['acc']};}}")
        self._page_actions.setStyleSheet(
            f"QWidget#managePageActions{{background:{t['panel_bg']};"
            f"border:1px solid {t['border']};border-radius:8px;}}")

    def update_info(self):
        selected = self.model.selected
        positions = [i + 1 for i, uid in enumerate(self.model.order)
                     if uid in selected] if selected else []
        self.sel_edit.setText(self._positions_to_str(positions))
        for control in (self._clear_action, *self._need_selection):
            control.setEnabled(bool(selected))
        self._paste_row.setEnabled(bool(ManagePanel._shared_clipboard))
        self._insert_place.setText(tr("nach der Auswahl") if selected else tr("am Ende"))
        self._output_what.setText(tr("Auswahl") if selected else tr("ganzes Dokument"))

    _positions_to_str = staticmethod(_positions_to_str)

    def _apply_sel_edit(self):
        """Parst den Eingabetext und setzt Auswahl — nur bei Enter."""
        positions = _parse_positions(self.sel_edit.text(), len(self.model.order))
        if positions:
            self._set_selection(self.model.order[i] for i in positions)
        else:
            self.update_info()

    def _set_selection(self, uids):
        self.model.selected = set(uids)
        self.grid._update_selection()
        self.grid.selection_changed.emit()

    def _invert_selection(self):
        self._set_selection(set(self.model.order) - self.model.selected)

    def _show_interval(self):
        self._interval_row.show()
        self._interval.setFocus()
        self._interval.selectAll()

    def _apply_interval(self):
        if not self._interval.hasAcceptableInput():
            return
        interval, ok = self._interval.locale().toInt(self._interval.text())
        if not ok:
            return
        self._select_every(interval)
        self._interval_row.hide()
        self.sel_edit.setFocus()

    def _select_every(self, interval, start=None):
        # The default selects N, 2N, 3N in current document order.
        start = interval - 1 if start is None else start
        self._set_selection(self.model.order[start::interval])

    def _cancel_orientation_selection(self):
        if self._orientation_job is not None:
            self._orientation_job.cancel()
            self._orientation_job = None
            if self.status.text() == tr("Seitenausrichtung wird geprüft …"):
                self.status.clear()

    def _select_orientation(self, portrait):
        self._cancel_orientation_selection()
        sources = tuple((uid, *self.model.page_source(uid, self.pdf_path),
                         self.model.get_rotation(uid)) for uid in self.model.order)
        self.status.setText(tr("Seitenausrichtung wird geprüft …"))

        def done(uids):
            if sip.isdeleted(self) or self._orientation_job is not job:
                return
            self._orientation_job = None
            self._set_selection(uids)
            self.status.setText("" if uids else tr("Keine passenden Seiten."))

        def error(exc):
            if sip.isdeleted(self) or self._orientation_job is not job:
                return
            self._orientation_job = None
            self.status.setText(tr('Fehler: {p0}').format(p0=exc))

        try:
            self._orientation_job = job = submit_with_unlocked_sources(
                submit, lambda task: _pages_with_orientation(task, sources, portrait),
                (path for _, path, _, _ in sources), owner=self,
                name="select-page-orientation", on_done=done, on_error=error)
        except Exception:
            self.status.clear()
            raise

    def _snapshot(self):
        return _PageSnapshot(
            list(self.model.order),
            dict(self.model.rotations),
            dict(self.model.src),
            self.model._next_uid,
            dict(self.model.foreign_src),
            self.pdf_path,
        )

    def _restore_snapshot(self, snap):
        self.model.order = snap.order
        self.model.rotations = snap.rotations
        self.model.src = snap.src
        # Single-page crop/text undo commands also address UIDs. Reusing an ID
        # after undoing an insertion could apply an old edit to a different page.
        self.model._next_uid   = max(self.model._next_uid, snap.next_uid)
        self.model.foreign_src = snap.foreign_src
        self.model.selected.clear()
        if snap.pdf_path and snap.pdf_path != self.pdf_path:
            self._swap_source(snap.pdf_path)

    def update_page_history_sources(self, changes):
        """Keep manager history in step with single-page source undo/redo.

        The two views have separate histories. A manager snapshot may contain a
        page that is currently deleted, so updating only the live model would
        resurrect an already-undone crop when that deletion is undone.
        """
        for snapshot in (*self._history, *self._redo_stack):
            for uid, source in changes.items():
                if uid not in snapshot.src:
                    continue
                if source is None:
                    snapshot.foreign_src.pop(uid, None)
                else:
                    snapshot.foreign_src[uid] = source

    def reset_after_save(self, path):
        # A save can replace the file those snapshots index. Old positions
        # and rotation offsets cannot be replayed against the rebased PDF.
        self._history.clear()
        self._redo_stack.clear()
        AppState.get().history_changed.emit()
        self._cancel_orientation_selection()
        self._swap_source(path)
        self.grid._rebuild()
        self.update_info()

    def _record_current(self, stack):
        stack.append(self._snapshot())
        if len(stack) > 50:
            stack.pop(0)

    def _save_history(self):
        self._record_current(self._history)
        self._redo_stack.clear()
        AppState.get().history_changed.emit()

    def _delete(self):
        if not self.model.selected:
            self.status.setText(tr("Zuerst Seiten auswählen.")); return
        self._save_history()
        n = len(self.model.selected)
        self.grid.delete_selected()
        self.status.setText(tr('{p0} Seite(n) gelöscht.  Strg+Z = Rückgängig.').format(p0=n))

    @classmethod
    def keep_clipboard_source(cls, path, keep):
        """`path` is about to be replaced: copied pages mean the old one."""
        real = os.path.realpath(path)
        if any(os.path.realpath(source) == real for source, _, _ in cls._shared_clipboard):
            copy = keep()
            cls._shared_clipboard = [
                (copy if os.path.realpath(source) == real else source, page, rotation)
                for source, page, rotation in cls._shared_clipboard]

    def _copy(self):
        if not self.model.selected:
            self.status.setText(tr("Zuerst Seiten auswählen.")); return
        # Store (pdf_path, orig_page_idx, rotation) in shared cross-tab clipboard
        ManagePanel._shared_clipboard = []
        for u in self.model.order:
            if u in self.model.selected:
                path, orig = self.model.page_source(u, self.pdf_path)
                retain_unlocked_copy(path)
                rot = self.model.rotations.get(u, 0)
                ManagePanel._shared_clipboard.append((path, orig, rot))
        n = len(ManagePanel._shared_clipboard)
        self.status.setText(
            tr('{p0} Seite(n) kopiert.  Strg+V = Einfügen (auch in anderen Tabs).').format(p0=n))

    def _cut(self):
        if not self.model.selected:
            self.status.setText(tr("Zuerst Seiten auswählen.")); return
        self._copy()
        self._save_history()
        n = len(self.model.selected)
        self.grid.delete_selected()
        self.status.setText(
            tr('{p0} Seite(n) ausgeschnitten.  Strg+V = Einfügen.').format(p0=n))

    def _paste(self):
        if not ManagePanel._shared_clipboard:
            self.status.setText(tr("Nichts zum Einfügen.  Zuerst Strg+C.")); return
        self._insert_pages(ManagePanel._shared_clipboard)
        n = len(ManagePanel._shared_clipboard)
        self.status.setText(tr('{p0} Seite(n) eingefügt.').format(p0=n))

    def _undo(self):
        self.history()

    def _redo(self):
        self.history(redo=True)

    def history(self, redo=False):
        source, destination = ((self._redo_stack, self._history) if redo
                               else (self._history, self._redo_stack))
        if not source:
            self.status.setText(tr("Nichts zum Wiederholen.") if redo else
                                tr("Nichts zum Rückgängig."))
            return
        self._record_current(destination)
        self._restore_snapshot(source.pop())
        self.grid._rebuild()
        self.grid.order_changed.emit()
        self.status.setText(tr("Wiederholt.") if redo else
                            tr("Rückgängig.  Strg+Y = Wiederholen."))
        AppState.get().history_changed.emit()

    def history_state(self):
        return bool(self._history), bool(self._redo_stack)

    def _extract(self):
        self._split_selection(tr("Extrahieren als"))

    def _open_as_tab(self):
        """Ausgewählte Seiten als neue temporäre PDF in neuem Tab öffnen.

        Asks whether to copy or move them. Moving is the case the separate
        "Nach Bereichen..." split button used to cover, and it is easier to do
        by picking the pages you want than by typing ranges into a prompt."""
        if not self.model.selected:
            self.status.setText(tr("Zuerst Seiten auswählen.")); return
        box = QMessageBox(self)
        box.setWindowTitle(tr("Als neuen Tab öffnen"))
        box.setText(tr('{p0} Seite(n) in einem neuen Tab öffnen.').format(
            p0=len(self.model.selected)))
        box.setInformativeText(tr("Sollen die Seiten hier ebenfalls bleiben?"))
        keep = box.addButton(tr("Kopieren  (hier behalten)"),
                             QMessageBox.ButtonRole.AcceptRole)
        move = box.addButton(tr("Verschieben  (hier entfernen)"),
                             QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(keep)
        box.exec()
        if box.clickedButton() not in (keep, move):
            return
        self.open_selection_in_new_tab(self.tab.open_result_tab,
                                       move=box.clickedButton() is move)

    def _write_selection_to_temp(self):
        """Flatten selected model pages, not the unchanged source PDF on disk.

        A page may come from an inserted document and may have a live rotation;
        both the toolbar action and a tab-bar drop must use this same view.
        """
        from pypdf import PdfWriter
        sources = []
        rotations = []
        for uid in self.model.order:
            if uid not in self.model.selected:
                continue
            src_path, orig = self.model.page_source(uid, self.pdf_path)
            sources.append((src_path, orig))
            rotations.append(self.model.get_rotation(uid))
        with closing(PdfWriter()) as writer:
            write_view_pages(writer, sources, rotations, require_all=True)
            count = len(writer.pages)
            tmp = tempfile.NamedTemporaryFile(
                suffix=".pdf", delete=False, prefix="folio_sel_")
            delete_at_exit(tmp.name)
            try:
                with tmp:
                    writer.write(tmp)
            except Exception:
                os.unlink(tmp.name)
                raise
        return tmp.name, count

    def open_selection_in_new_tab(self, open_tab, *, move):
        """Copy the selected view pages, removing them only for a successful move."""
        if not self.model.selected:
            return False
        path = None
        opened = False
        try:
            path, n = self._write_selection_to_temp()
            stem = os.path.splitext(os.path.basename(self.pdf_path))[0]
            if open_tab(path, f"{stem} [{n}S]") is None:
                os.unlink(path)
                return False
            opened = True
            if move:
                self._save_history()
                self.model.delete_selected()
                self.grid._rebuild()
                self.grid.order_changed.emit()
                self.grid.selection_changed.emit()
                message = tr('{p0} Seite(n) in neuen Tab verschoben.')
            else:
                message = tr('{p0} Seite(n) als neuer Tab geöffnet.')
            self.status.setText(message.format(p0=n))
            return True
        except Exception as e:
            logging.exception("manage: tab-bar page drop failed")
            if path is not None and not opened:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            self.status.setText(tr('Fehler: {p0}').format(p0=e))
            return False

    def _swap_source(self, new_path):
        """Point the page manager — and everything else that resolves the model's
        page indexes — at a rebuilt file.

        The grid, the owning tab and AppState each cached the old path, and only
        the panel's own copy was updated. Anything reading the document therefore
        resolved the model against the *previous* file: the tools kept processing
        the pre-edit PDF (the booklet tool imposed the old page order, so an
        inserted blank surfaced as the back of the cover), and switching tabs
        snapped the viewer back to it too."""
        self.pdf_path = new_path
        self.grid.pdf_path = new_path
        self.tab.pdf_path = new_path
        self.tab.single.pdf_path = new_path
        if AppState.get().page_model is self.model:
            AppState.get().current_pdf = new_path

    def _insertion_index(self):
        for index in reversed(range(len(self.model.order))):
            if self.model.order[index] in self.model.selected:
                return index + 1
        return len(self.model.order)

    def _insert_pages(self, sources):
        """Apply a batch in one history step and shift the order suffix once."""
        index = self._insertion_index()
        # This model reads an older version of a file saved over meanwhile;
        # a page picked from the new version needs a path of its own.
        sources = [(keep_copy(path) if self.model.is_kept(path) else path, page, rotation)
                   for path, page, rotation in sources]
        self._save_history()
        self.model.insert_pages(index, sources, self.pdf_path)
        self.grid._rebuild()
        self.grid.order_changed.emit()

    def _insert_blank(self):
        global _blank_sources
        try:
            from pypdf import PdfReader, PdfWriter

            insert_at = self._insertion_index()
            if insert_at:
                uid = self.model.order[insert_at - 1]
                ref_path, ref_orig = self.model.page_source(uid, self.pdf_path)
                extra = self.model.get_rotation(uid)
            else:
                ref_path, ref_orig, extra = self.pdf_path, 0, 0
            with PdfReader(ref_path, strict=False) as reader:
                pw, ph = displayed_size(reader.pages[ref_orig], extra)

            # Use a tiny foreign source, so inserting a blank never copies
            # the entire document or invalidates its rendered pages.
            if _blank_sources is None:
                _blank_sources = tempfile.TemporaryDirectory(prefix="folio_blank_")
            with closing(PdfWriter()) as writer:
                writer.add_blank_page(pw, ph)
                with tempfile.NamedTemporaryFile(dir=_blank_sources.name, suffix=".pdf",
                                                 delete=False) as out:
                    writer.write(out)
                    path = out.name

            self._insert_pages([(path, 0, 0)])
            self.status.setText(tr("Leere Seite eingefügt."))
        except Exception as e:
            logging.exception("manage: _insert_blank failed")
            self.status.setText(tr('Fehler: {p0}').format(p0=e))

    def _insert_from_file(self):
        """Insert the pages of one or more PDFs after the selection.

        Takes several files because this replaced the separate "PDFs
        zusammenführen..." button, which asked the same question and inserted at
        the same place — the only difference was that it opened the result in a
        new tab instead of editing this one, which is not what a page manager is
        for."""
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("PDF(s) einfügen"), "", tr("PDF Dateien (*.pdf)"))
        if not paths: return
        global _inserted_sources
        folder = None
        try:
            from pypdf import PdfReader
            if _inserted_sources is None:
                _inserted_sources = tempfile.TemporaryDirectory(prefix="folio_insert_")
            folder = tempfile.mkdtemp(dir=_inserted_sources.name)
            ins_sources = []
            copies = {}
            for path in paths:
                if path not in copies:
                    copy = os.path.join(folder, f'{len(copies)}.pdf')
                    shutil.copyfile(path, copy)
                    with open(copy, 'rb') as stream:
                        n = len(PdfReader(stream, strict=False).pages)
                    copies[path] = (copy, n)
                copy, n = copies[path]
                ins_sources.extend((copy, i) for i in range(n))
            n_ins = len(ins_sources)
            if not n_ins:
                shutil.rmtree(folder)
                return
            folder = None  # retained while pasted pages or history can use it
            self._insert_pages((path, index, 0) for path, index in ins_sources)
            self.status.setText(tr('{p0} Seite(n) eingefügt.').format(p0=n_ins))
        except Exception as e:
            if folder is not None:
                shutil.rmtree(folder, ignore_errors=True)
            logging.exception("manage: _insert_from_file failed")
            self.status.setText(tr('Fehler: {p0}').format(p0=e))

    # ── Trennen ──────────────────────────────────────────────────────────────
    def history_source_files(self):
        """What a deleted page may still be restored from by Undo or Redo."""
        for snapshot in (*self._history, *self._redo_stack):
            yield snapshot.pdf_path
            yield from (path for path, _ in snapshot.foreign_src.values())

    def _split_selection(self, title=None):
        """Save the selection without creating a tab; that has its own action."""
        if not self.model.selected:
            self.status.setText(tr("Zuerst Seiten auswählen.")); return
        path, _ = QFileDialog.getSaveFileName(
            self, title or tr("Auswahl speichern als"), "", tr("PDF (*.pdf)"))
        if not path: return
        try:
            # Replacing a source with a subset invalidates the indexes held by
            # the rest of the model, including unselected foreign pages.
            if os.path.realpath(path) in self.tab.source_files():
                raise ValueError(tr("Bitte eine andere Zieldatei als die Quelldatei wählen."))
            self.tab.save_to(path, self.model.selected)
            n = len(self.model.selected)
            self.status.setText(f"OK: {n} {tr('Seite(n) gespeichert.')}")
        except Exception as e:
            logging.exception("manage: _split_selection failed")
            self.status.setText(tr('Fehler: {p0}').format(p0=e))

    def _split(self):
        n, ok = QInputDialog.getInt(self, tr("In einzelne Dateien"),
                                    tr("Wie viele Seiten pro Datei?"), 1, 1, 9999)
        if not ok: return
        out_dir = QFileDialog.getExistingDirectory(self, tr("Zielordner wählen"))
        if not out_dir: return
        self._split_to_files(out_dir, n, "seite" if n == 1 else "teil")

    def _split_to_files(self, out_dir, per_file, suffix):
        active = getattr(self.tab, '_export_job', None)
        if active is not None and not active.is_finished:
            self.status.setText(tr("Vorgang läuft bereits — bitte warten."))
            return
        uids = [uid for uid in self.model.order
                if not self.model.selected or uid in self.model.selected]
        if not uids:
            self.status.setText(tr("Keine PDF geladen."))
            return
        sources = tuple((*self.model.page_source(uid, self.pdf_path),
                         self.model.get_rotation(uid)) for uid in uids)
        parts = tuple(sources[i:i + per_file] for i in range(0, len(sources), per_file))
        stem = os.path.splitext(os.path.basename(self.pdf_path))[0]
        targets = tuple(os.path.join(out_dir, f"{stem}_{suffix}{i + 1:03d}.pdf")
                        for i in range(len(parts)))
        protected = self.tab.source_files()
        if any(os.path.realpath(path) in protected for path in targets):
            self.status.setText(tr('Wählen Sie für den Export einen anderen Dateinamen.'))
            return
        if any(os.path.lexists(path) for path in targets):
            if QMessageBox.question(self, tr('Speichern als'),
                                    tr('Vorhandene Dateien überschreiben?'),
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        progress = QProgressDialog(tr('Datei wird konvertiert …'), tr('Abbrechen'), 0, 0, self.tab)
        progress.setWindowTitle(tr('Speichern als'))
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.show()

        def alive():
            return not sip.isdeleted(self) and not sip.isdeleted(self.tab)

        def done(paths):
            if alive():
                self.status.setText(f"OK: {len(paths)} {tr('Dateien erstellt')}")

        def error(exc):
            if alive() and not isinstance(exc, Cancelled):
                self.status.setText(tr('Fehler: {p0}').format(p0=exc))
                QMessageBox.warning(self, tr('Speichern als'), str(exc))

        def finished():
            if not sip.isdeleted(progress):
                progress.close()
                progress.deleteLater()

        try:
            job = submit_with_unlocked_sources(
                submit, lambda task: export_pdf_parts(parts, targets, protected, Progress(task)),
                (source for source, _, _ in sources), owner=self.tab, name="split-pdf",
                on_done=done, on_error=error, on_finished=finished)
        except Exception:
            finished()
            raise
        self.tab._export_job = job
        progress.canceled.connect(job.cancel)


def _pages_with_orientation(job, sources, portrait):
    """Read each source page tree once, without waiting for raster work."""
    from pypdf import PdfReader

    readers = {}
    matches = set()
    with ExitStack() as stack:
        for uid, path, index, rotation in sources:
            if job.cancelled:
                return matches
            if path not in readers:
                stream = stack.enter_context(open(path, "rb"))
                readers[path] = PdfReader(stream, strict=False)
            width, height = displayed_size(readers[path].pages[index], rotation)
            if (height > width if portrait else width > height):
                matches.add(uid)
    return matches
