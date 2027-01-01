"""
The tab host — the widget the main window puts on screen.

Opening files, closing tabs and everything that has to happen when one closes:
the render work it started is cancelled, its thumbnails and page renders are
dropped, and the parsed document behind them is released. A loaded page of a
large PDF is hundreds of megabytes, so a tab that is gone must not keep one.
"""
import logging
import os
import shutil
import tempfile
from PyQt6 import sip
from PyQt6.QtWidgets import (QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QApplication, QComboBox,
                             QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
                             QPlainTextEdit, QProgressDialog, QPushButton, QSizePolicy, QTextEdit,
                             QVBoxLayout, QWidget)
from PyQt6.QtCore import Qt, pyqtSignal, QObject, QEvent, QTimer
from PyQt6.QtGui import QKeySequence, QShortcut
from tools import system
from tools.shell.settings import AppSettings
from tools.app_state import AppState
from tools.ask import ask, file_problem, plain_reason
from tools.i18n import key_text, tr
from tools.controls import IconButton, SegmentButton, Segments
from tools.icons import icon
from tools.export import export_formats, resolve_export, output_paths, export_document
from tools.jobs import Cancelled, Progress, cancel_owner, submit
from tools.multi_open import input_problem
from tools.pdf_access import (discard_unlocked_copy, is_locked, lease_unlocked_copies,
                              release_unlocked_copies, unlock_to_temp)
from tools.render.caches import (_FullPageCache, _ThumbnailCache, _set_active,
                                 cached_screen_page)
from tools.render.document_cache import release
from tools.temp_ownership import delete_at_exit, is_temporary_document, keep_copy
from tools.viewer.bookmark_presenter import BookmarkPresenter
from tools.viewer.bookmarks import Bookmarks
from tools.viewer.document_tabs import DocumentTabs
from tools.viewer.manage import ManagePanel
from tools.viewer.merge import FileCard, FileGrid, MergeOrderWidget
from tools.viewer.waiting import WaitingTab
from tools.viewer.page_grid import PageCard, PageGrid
from tools.viewer.search import DocumentSearch, ScanHint, SearchField
from tools.viewer.start_page import StartPage
from tools.viewer.tab import PdfTab
from tools.viewer.text_frame import TextFrame
from tools.viewer.viewport import plain_control


def _alt_arrow(event):
    """Whether an arrow key was pressed with Alt, either of the two.

    The right one is AltGr on a German keyboard and reaches Qt as no modifier at
    all: the arrow turned a page instead of going back. Linux still tells it in
    the keyboard's own bits (Mod5); Windows reports AltGr as Ctrl+Alt."""
    held = event.modifiers() & ~(Qt.KeyboardModifier.KeypadModifier
                                 | Qt.KeyboardModifier.GroupSwitchModifier)
    if held == Qt.KeyboardModifier.AltModifier:
        return True
    if system.WINDOWS:
        return held == (Qt.KeyboardModifier.ControlModifier
                        | Qt.KeyboardModifier.AltModifier)
    return held == Qt.KeyboardModifier.NoModifier and bool(event.nativeModifiers() & 0x80)


class _ViewerKeyFilter(QObject):
    """The keys that work wherever the focus is.

    What a key does to a page is the matter of the view on screen: `command_key`
    and `page_key` of `SinglePageView` and of `PreviewPane`. Here it is only
    decided which view that is, and whether the focused widget needs the key.
    Tab is left alone, so that it moves from field to field.
    """
    def __init__(self, viewer_panel):
        super().__init__(viewer_panel)
        self._vp = viewer_panel

    # Keys a field needs for what is typed in it.
    _TYPING_KEYS = (Qt.Key.Key_Z, Qt.Key.Key_Y, Qt.Key.Key_Home, Qt.Key.Key_End)
    _TYPING = (QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit, TextFrame)
    # Held down, these would close one document after the other, or flicker.
    _ONCE = (Qt.Key.Key_W, Qt.Key.Key_F4, Qt.Key.Key_O, Qt.Key.Key_R, Qt.Key.Key_G,
             Qt.Key.Key_N)

    def eventFilter(self, obj, event):
        # A dialog, an open menu and the list of a dropdown own their keys.
        # Escape used to leave the tool behind an open menu instead of closing it.
        kind = event.type()
        if (kind not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
                or QApplication.activeModalWidget() is not None
                or QApplication.activePopupWidget() is not None):
            return False
        ctrl = plain_control(event)
        if kind == QEvent.Type.ShortcutOverride:
            # event.accept() tells Qt "send this as KeyPress, not as shortcut".
            # We MUST return False here so Qt still sees the accepted state and
            # dispatches the subsequent KeyPress — returning True would eat the
            # ShortcutOverride entirely and no KeyPress would follow.
            if event.key() == Qt.Key.Key_Escape and not isinstance(
                    QApplication.focusWidget(), QLineEdit):
                event.accept()
            return False
        try:
            return self._handle(event, ctrl)
        except Exception:
            # An exception leaving an event filter aborts the process.
            logging.exception("viewer shortcut failed")
            return True

    def _handle(self, event, ctrl):
        """Act on a key press; True when it is dealt with."""
        k, mods = event.key(), event.modifiers()
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        focused = QApplication.focusWidget()
        if ctrl:
            if event.isAutoRepeat() and k in self._ONCE:
                return True
            return self._control(k, shift, isinstance(focused, self._TYPING))
        if k == Qt.Key.Key_Escape:
            if isinstance(focused, QLineEdit):
                return False
            self._escape()
            return True
        if k == Qt.Key.Key_F4 and mods == Qt.KeyboardModifier.NoModifier:
            if not event.isAutoRepeat():
                Bookmarks.get().toggle()
            return True
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Right) and _alt_arrow(event):
            tab = self._vp._current()
            # The page manager and the grid of greys have no page to go back to.
            if (tab is None or tab.in_manage_mode()
                    or self._vp.page_view_in_front() is None):
                return False
            self._vp.bookmarks.step_back(forward=k == Qt.Key.Key_Right)
            return True
        view_button = {Qt.Key.Key_F5: self._vp._preview_btn, Qt.Key.Key_F6: self._vp._manage_btn,
                       Qt.Key.Key_F7: self._vp._layout_btn}.get(k)
        if view_button is not None and mods == Qt.KeyboardModifier.NoModifier:
            # The button knows whether its view can be opened right now.
            if not event.isAutoRepeat():
                view_button.click()
            return True
        if (k in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown)
                and not mods & ~Qt.KeyboardModifier.KeypadModifier
                and not isinstance(focused, (*self._TYPING, QComboBox, QAbstractItemView,
                                             QAbstractSlider))):
            grid, view = self._vp.grid_in_front(), self._vp.page_view_in_front()
            if grid is not None:
                (grid.next if k == Qt.Key.Key_PageDown else grid.previous).click()
                return True
            return view is not None and view.page_key(event)
        return False

    def _control(self, k, shift, typing):
        """Ctrl and a key."""
        if shift and k == Qt.Key.Key_O:     # the key before F6, for who is used to it
            self._vp._manage_btn.click()
            return True
        # Ctrl+W → close current tab (like browser / Acrobat)
        if k in (Qt.Key.Key_W, Qt.Key.Key_F4) and not shift:
            index = self._vp.tabs.currentIndex()
            if index >= 0:
                self._vp._close_tab(index)
            return True
        # Qt reports Ctrl+Shift+Tab as Key_Backtab
        if k in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            self._vp._cycle_tab(forward=k in (Qt.Key.Key_Tab, Qt.Key.Key_PageDown))
            return True
        if typing and k in self._TYPING_KEYS:
            return False
        grid, view = self._vp.grid_in_front(), self._vp.page_view_in_front()
        if grid is not None:
            # The size of thumbnails. Their other keys: ThumbGridShortcutFilter.
            action = {Qt.Key.Key_Plus: grid.zoom_in.click, Qt.Key.Key_Equal: grid.zoom_in.click,
                      Qt.Key.Key_Minus: grid.zoom_out.click,
                      Qt.Key.Key_0: grid.zoom_reset}.get(k)
            if action is not None:
                action()
            return action is not None
        return view is not None and view.command_key(k, shift)

    def _escape(self):
        tab = self._vp._current()
        if tab is not None and tab.single.editing.escape():
            return
        if tab is not None and tab.single.cutting.leave():
            return
        if self._vp._search_field.is_open:
            self._vp._close_search()
            return
        self._vp._ensure_single_view()


class PageViewerPanel(QWidget):
    tab_opened = pyqtSignal()  # neuer Tab geöffnet
    tabs_changed = pyqtSignal()  # Tab hinzugefügt/entfernt
    layout_requested = pyqtSignal()
    greyscale_requested = pyqtSignal()
    open_requested = pyqtSignal()
    text_recognition_requested = pyqtSignal()
    files_dropped = pyqtSignal(list)    # paths, dropped from the file manager

    def __init__(self, parent=None):
        super().__init__(parent)
        # Callbacks die MainWindow setzt:
        self.switch_to_viewer   = None   # lambda: main._switch(0)
        self.get_main_stack_idx = None   # lambda: main._nav_index
        self.restore_main_idx   = None   # lambda idx: main._switch(idx)
        self.hide_sidebar       = None   # lambda: sidebar.setVisible(False)
        self.show_sidebar       = None   # lambda: sidebar.setVisible(True)
        self.tool_in_front      = None   # lambda: the panel that is open, or this viewer
        self.active_tool_preview = None  # MainWindow's visible output-sheet pane
        self._pre_manage_idx    = None   # gespeicherter Stack-Index vor Manage-Modus
        self.bookmarks = BookmarkPresenter(self)
        self._setup_ui()
        AppState.get().result_ready.connect(self._open_tool_result)
        # Qt removes the filter when its parent destroys it. Calling back
        # into the viewer from its destroyed signal can hit a dead wrapper.
        self._key_filter = _ViewerKeyFilter(self)
        QApplication.instance().installEventFilter(self._key_filter)

    def _toggle_manage(self):
        """
        Tab: Einzelansicht ↔ Seiten verwalten umschalten.
        Beim Hineingehen: aktuellen Stack-Index merken.
        Beim Herausgehen: zum gespeicherten Stack-Index zurückkehren.
        """
        if self._toggle_in_progress:
            return   # block re-entrant calls from rapid key presses
        self._toggle_in_progress = True
        try:
            self._toggle_manage_impl()
        finally:
            self._toggle_in_progress = False

    def _toggle_manage_impl(self):
        tab = self._current()
        if tab is not None and tab.single.editing.finish(self._manage_current):
            return
        # Wenn wir noch nicht im Viewer sind, müssen wir erst prüfen ob wir
        # gerade schon im Manage-Modus sind (Stack-Index 0 aber Manage aktiv)
        currently_in_manage = tab is not None and tab.in_manage_mode()

        if currently_in_manage:
            # → Manage verlassen und zurück zur vorherigen Ansicht
            tab._exit_manage()
            if self._pre_manage_idx is not None and self.restore_main_idx:
                self.restore_main_idx(self._pre_manage_idx)
            self._pre_manage_idx = None
        else:
            # → Manage betreten: aktuellen Stack-Index speichern, Viewer zeigen
            if self.get_main_stack_idx:
                self._pre_manage_idx = self.get_main_stack_idx()
            if self.switch_to_viewer:
                self.switch_to_viewer()
            tab = self._current()   # nach switch_to_viewer neu holen
            if tab:
                if self.hide_sidebar:
                    self.hide_sidebar()
                show_sb = self.show_sidebar and self._sync_sidebar
                def _on_exit():
                    self._manage_tab = None
                    self._sync_workspace_buttons()
                    if show_sb:
                        show_sb()
                try:
                    self._manage_tab = tab
                    tab._enter_manage(on_exit=_on_exit)
                except Exception:
                    import traceback
                    logging.error(traceback.format_exc())
                    if tab.in_manage_mode():
                        tab._exit_manage()
                    self._manage_tab = None
                    if show_sb:
                        show_sb()  # always restore sidebar on failure
        self._sync_workspace_buttons()

    def _ensure_single_view(self):
        """Esc: immer zur Einzelansicht — Manage verlassen, Viewer zeigen, kein Zurück-Sprung."""
        self._leave_manage()
        if self.switch_to_viewer:
            self.switch_to_viewer()

    def _leave_manage(self):
        tab = self._current()
        if tab and tab.in_manage_mode():
            tab._exit_manage()
            self._sync_sidebar()
        self._pre_manage_idx = None   # Esc bricht den Rücksprung-Pfad ab
        self._sync_workspace_buttons()

    def _sync_workspace_buttons(self):
        self._history_timer.start()
        managing = self._manage_tab is not None or self._greyscale
        self._manage_btn.setChecked(managing)
        self._preview_btn.setChecked(not managing and not self._layout_btn.isChecked())

    def set_layout_active(self, active, tool_open=False, greyscale=False):
        self._greyscale = greyscale     # the other side of "Seiten verwalten"
        self._layout_btn.setChecked(active)
        self._tool_open = tool_open
        self._sync_print_button()
        self._sync_workspace_buttons()
        Bookmarks.get().poke()

    def _sync_print_button(self):
        """A view has one filled button. Where a tool or the editing column
        brings its own, Drucken steps back to a tint."""
        quiet = self._tool_open or self._editing_page()
        if self._print_btn.property("quiet") != quiet:
            self._print_btn.setProperty("quiet", quiet)
            self._print_btn.setIcon(icon("print", "soft_ink" if quiet else "on_acc"))
            self._print_btn.style().unpolish(self._print_btn)
            self._print_btn.style().polish(self._print_btn)

    def _editing_page(self):
        """Whether the column of the pen or of the cut stands where the tools are."""
        tab = self._current()
        return tab is not None and not tab.in_manage_mode() and (
            tab.single.editing.active() or tab.single.cutting.active())

    def leave_page_columns(self):
        """Close the column of the pen or of the cut, for a tool that takes its place."""
        tab = self._current()
        if tab is not None:
            tab.single.editing.cancel()
            tab.single.cutting.leave()

    def _pen_toggled(self):
        # The column takes the place of an open tool, as one tool does of another.
        if self._editing_page() and self._tool_open and self.switch_to_viewer:
            self.switch_to_viewer()
        self._sync_sidebar()

    def _cycle_tab(self, forward=True):
        """Ctrl+Tab / Ctrl+Shift+Tab: zum nächsten / vorherigen Tab wechseln."""
        n = self.tabs.count()
        if n < 2:
            return
        cur = self.tabs.currentIndex()
        nxt = (cur + (1 if forward else -1)) % n
        self.tabs.setCurrentIndex(nxt)

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Shortcuts
        # Ctrl+S / Ctrl+Shift+S belong to the Datei menu actions, which are
        # window-scoped and so fire from a tool panel too. Registering them here
        # as well made both ambiguous, and Qt then delivers neither.
        sc_print = QShortcut(QKeySequence("Ctrl+P"), self)
        sc_print.activated.connect(self._print_current)

        # ── Obere Toolbar ────────────────────────────────────────────────────
        self._top_bar = QWidget()
        self._top_bar.setObjectName("workspaceToolbar")
        self._top_bar.setFixedHeight(52)
        top_bar = self._top_bar
        tbl = QHBoxLayout(top_bar)
        tbl.setContentsMargins(12, 0, 12, 0)
        tbl.setSpacing(6)

        self._preview_btn = SegmentButton(tr("Vorschau"), "eye")
        self._preview_btn.setToolTip(tr("Vorschau") + "  (F5)")
        self._preview_btn.clicked.connect(self._ensure_single_view)
        self._manage_btn = SegmentButton(tr("Seiten verwalten"), "grid")
        self._manage_btn.setToolTip(tr("Seiten verwalten") + "  (F6)")
        self._manage_btn.setEnabled(False)
        self._manage_btn.clicked.connect(self._manage_current)
        self._layout_btn = SegmentButton(tr("Layout"), "crop")
        self._layout_btn.setToolTip(tr("Layout") + "  (F7)")
        self._layout_btn.setVisible(False)  # The main window supplies this workspace.
        self._layout_btn.clicked.connect(self.layout_requested)
        tbl.addWidget(Segments(self._preview_btn, self._manage_btn, self._layout_btn))
        self._preview_btn.setChecked(True)

        self._viewer_info = QLabel("")
        self._viewer_info.setObjectName("dimLabel")
        self._viewer_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        tbl.addSpacing(12)
        tbl.addWidget(self._viewer_info, 1)

        self._history_btns = []
        for glyph, label, redo in (("undo", tr("Rückgängig (Strg+Z)"), False),
                                   ("redo", tr("Wiederholen (Strg+Y)"), True)):
            button = IconButton(glyph, label)
            button.setEnabled(False)
            # The view keeps the keyboard, and an open text field its caret.
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda _, redo=redo: self.history(redo))
            self._history_btns.append(button)
            tbl.addWidget(button)
        self._search_field = SearchField()
        tbl.addWidget(self._search_field)
        # Deferred, so that a change is read after it is complete.
        self._history_timer = QTimer(self)
        self._history_timer.setSingleShot(True)
        self._history_timer.timeout.connect(self._sync_history_buttons)
        AppState.get().history_changed.connect(self._history_timer.start)

        # The same as Ctrl+S, which works in every view.
        self._save_btn = QPushButton(tr("Speichern"))
        self._save_btn.setObjectName("secondaryBtn")
        self._save_btn.setIcon(icon("save", "ink"))
        self._save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._save_btn.setToolTip(tr("Speichern") + f"  ({key_text('Ctrl+S')})")
        self._save_btn.setEnabled(False)
        self._save_btn.clicked.connect(self._save_current)
        tbl.addWidget(self._save_btn)

        self._print_btn = QPushButton(tr("Drucken"))
        self._print_btn.setObjectName("workspacePrint")
        self._print_btn.setIcon(icon("print", "on_acc"))
        self._print_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._print_btn.setToolTip(tr("Drucken") + f"  ({key_text('Ctrl+P')})")
        self._print_btn.setEnabled(False)
        self._print_btn.clicked.connect(self._print_current)
        tbl.addWidget(self._print_btn)

        layout.addWidget(top_bar)

        self.tabs = DocumentTabs()
        bar = self.tabs.tabBar()
        self.tabs.openRequested.connect(self.open_requested)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        # Cards already drag for reordering. The bar is a second, explicit drop
        # target: dropping there creates a tab instead of reordering the grid.
        # Also accept drops on the unoccupied part of the strip.
        # The strip itself counts too: it may lie in the window's title row,
        # outside the host.
        for target in (bar, self.tabs.strip):
            target.setAcceptDrops(True)
            target.installEventFilter(self)
        self.tabs.setAcceptDrops(True)
        self.tabs.installEventFilter(self)

        layout.addWidget(self.tabs, 1)
        # The lowest page of the stack: it shows whenever no tab is left.
        # Above the pages, not in their layout: they must not move for it.
        self._scan_hint = ScanHint(self)
        self._scan_hint.recognise.connect(self._recognise_text)
        self.search = DocumentSearch(self, self._search_field)
        self._search_field.opened.connect(self.open_search)
        self._search_field.closed.connect(self._close_search)
        self._search_field.step.connect(self.search.step)
        for keys, action in (("Ctrl+F", self.open_search),
                             ("F3", lambda: self._search_step(1)),
                             ("Shift+F3", lambda: self._search_step(-1))):
            QShortcut(QKeySequence(keys), self).activated.connect(action)
        self._start_page = StartPage()
        self._start_page.open_requested.connect(self.open_requested)
        self.tabs.pages.addWidget(self._start_page)

        self._manage_tab = None
        self._greyscale = False
        self._tool_open = False
        self._closed_tabs = []       # removed from the strip, not yet deleted
        self._dropped_card = None
        self._toggle_in_progress     = False # reentrancy guard for _toggle_manage
        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(self._clear_status)
        self._status_shown = ""

        AppState.get().status_message.connect(self._on_status)
        self._update_toolbar()

    def _history_view(self):
        """What on screen undo and redo act on, or None."""
        tab = self.tabs.currentWidget()
        if isinstance(tab, MergeOrderWidget):
            return tab
        if not isinstance(tab, PdfTab):
            return None
        if tab.in_manage_mode():
            return tab._manage_panel
        if self.active_tool_preview is not None:
            return self.active_tool_preview
        return None if self.tabs.pages.isHidden() else tab.single

    def grid_in_front(self):
        """The navigation column of the grid of cards on screen, or None."""
        tab = self.tabs.currentWidget()
        if self.tool_in_front is not None:
            grey = getattr(self.tool_in_front(), "_grid_navigation", None)
            if grey is not None and grey.isVisible():
                return grey
        if isinstance(tab, MergeOrderWidget):
            return tab._navigation if tab._navigation.isVisible() else None
        if isinstance(tab, PdfTab) and tab.in_manage_mode():
            return tab._manage_navigation
        return None

    def page_view_in_front(self):
        """The page view or the output sheet on screen, or None."""
        view = self._history_view()
        if not hasattr(view, "command_key"):
            return None
        return view if view is self.active_tool_preview or self.tabs.pages.isVisible() else None

    def history(self, redo=False):
        """Undo or redo in whatever is on screen, as Ctrl+Z / Ctrl+Y would."""
        view = self._history_view()
        if view is not None:
            view.history(redo)

    def _sync_history_buttons(self):
        view = self._history_view()
        state = view.history_state() if view is not None else (False, False)
        for button, possible in zip(self._history_btns, state):
            button.setEnabled(possible)
        self._sync_document_state()
        self.search.document_changed()

    # ── search ───────────────────────────────────────────────────────────────

    def open_search(self):
        tab = self._current()
        if tab is None or tab.single.editing.finish(self.open_search):
            return
        self.search.open(self._viewer_info.width())

    def _close_search(self):
        self.search.close(room=0)
        self.focus_page_view()

    def _search_step(self, direction):
        if not self._search_field.is_open:
            self.open_search()
        else:
            self.search.step(direction)

    def _recognise_text(self):
        self._close_search()
        self.text_recognition_requested.emit()

    def search_target(self):
        tab = self._current()
        return None if tab is None or tab.model is None else (tab.model, tab.pdf_path)

    def _search_view(self):
        """What shows the pages: a tool with a preview of its own, or the tab."""
        panel = self.tool_in_front() if self.tool_in_front is not None else None
        return panel if panel is not self and hasattr(panel, "show_place") else None

    def search_position(self):
        tab, tool = self._current(), self._search_view()
        if tool is not None:
            return tool.shown_position()
        if tab.in_manage_mode():
            return (tab._manage_navigation.seen() or (0, 0))[0]
        return tab.single._current

    def show_found(self, position, boxes):
        tab, tool = self._current(), self._search_view()
        if tab is None:
            return
        box = None
        if boxes:
            x0, y0, x1, y1 = zip(*boxes)
            box = min(x0), min(y0), max(x1), max(y1)
        if tool is not None:
            tool.show_place(position, box)
        elif tab.in_manage_mode():
            tab._manage_panel.grid.scroll_to(position)
        else:
            tab.single.show_place(position, box)

    def show_scan_hint(self, positions, total):
        if not positions:
            self._scan_hint.hide()
            return
        self._scan_hint.say(positions, total)
        self._place_scan_hint()
        self._scan_hint.show()
        self._scan_hint.raise_()

    def _place_scan_hint(self):
        corner = self._search_field.mapTo(self, self._search_field.rect().bottomRight())
        self._scan_hint.move(max(8, corner.x() + 1 - self._scan_hint.width()), corner.y() + 8)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # After the toolbar has been laid out anew.
        QTimer.singleShot(0, self._place_scan_hint)

    def _sync_document_state(self):
        """Is there something to save? The button and the tab say the same."""
        tab = self._current()
        unsaved = tab is not None and tab.has_unsaved_changes()
        self._save_btn.setEnabled(unsaved)
        if tab is not None and tab.model.order:
            uid = tab.model.order[0]
            image, _ = cached_screen_page(*tab.model.page_source(uid, tab.pdf_path),
                                          tab.model.get_rotation(uid), 28)
            self.tabs.set_tab_picture(tab, image, unsaved)

    def _on_status(self, msg):
        """Show a message in the bar above the page for a while."""
        self._status_shown = " ".join(msg.split())
        self._viewer_info.setText(self._status_shown)
        self._status_timer.start(8000)

    def _clear_status(self):
        if self._viewer_info.text() == self._status_shown:
            self._viewer_info.clear()

    def has_document(self):
        return self._current() is not None

    def _current(self):
        w = self.tabs.currentWidget()
        return w if isinstance(w, PdfTab) else None

    def eventFilter(self, obj, event):
        bar = self.tabs.tabBar()
        kind = event.type()
        strip = self.tabs.strip
        if obj not in (bar, strip, self.tabs):
            return super().eventFilter(obj, event)
        if kind == QEvent.Type.DragLeave:
            self.tabs.dismiss_drop_preview()
            return super().eventFilter(obj, event)
        if kind not in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            return super().eventFilter(obj, event)

        source = event.source()
        if source is None and self._take_files(event, kind):
            return True
        if not isinstance(source, (FileCard, PageCard)):
            return super().eventFilter(obj, event)
        position = event.position()
        in_strip = obj is not self.tabs or (
            strip.parentWidget() is self.tabs
            and strip.y() <= position.y() < strip.y() + strip.height())
        x = position.x() + (bar.x() if obj is bar else 0)
        if in_strip:
            page_drag = isinstance(source, PageCard)
            # Use the live modifier state so Ctrl can be pressed or released
            # after the drag starts. The MIME text describes its initial state.
            copy = page_drag and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            if kind == QEvent.Type.Drop:
                index, _ = self.tabs.drop_position(x)
                accepted = self._drop_card_on_tab_bar(source, index, copy=copy)
                if accepted:
                    self.tabs.dismiss_drop_preview(self.tabs.currentWidget())
            else:
                self.tabs.show_drop_preview(x, self._tab_drop_label(source, copy=copy))
                accepted = True
            if accepted:
                if page_drag:
                    event.setDropAction(Qt.DropAction.CopyAction if copy else Qt.DropAction.MoveAction)
                    event.accept()
                else:
                    event.acceptProposedAction()
                return True
        self.tabs.dismiss_drop_preview()
        # Enter can arrive over the workspace before the cursor reaches the
        # strip. Accept it so Qt keeps delivering moves to the tab host.
        if kind == QEvent.Type.DragEnter:
            event.acceptProposedAction()
        else:
            event.ignore()
        return True

    def _take_files(self, event, kind):
        """Files dragged in from the file manager, onto any part of the window
        below the title or onto the tabs."""
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        paths = [path for path in paths if path and not os.path.isdir(path)]
        if len(paths) == 1 and input_problem(paths[0]) and not isinstance(
                self.tabs.currentWidget(), MergeOrderWidget):
            return False
        if not paths:
            return False
        # A copy: the file manager must not take its file for moved away.
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        if kind == QEvent.Type.Drop:
            # After the drop has ended. Opening an Office file takes seconds,
            # and the file manager waits for the answer all that time.
            QTimer.singleShot(0, lambda: self.files_dropped.emit(paths))
        return True

    def _tab_drop_label(self, card, *, copy=False):
        if isinstance(card, PageCard):
            tab = self._current()
            count = len(tab.model.selected) if tab is not None else 0
            label = tr("1 Seite") if count <= 1 else tr("{p0} Seiten").format(p0=count)
            return tr("Kopieren: {p0}").format(p0=label) if copy else label
        tab = self.tabs.currentWidget()
        selected = tab._grid._selected if isinstance(tab, MergeOrderWidget) else ()
        count = len(selected) if card.pos in selected else 1
        return tr("1 Datei") if count == 1 else tr("{p0} Dateien").format(p0=count)

    def _drop_card_on_tab_bar(self, card, index=None, *, copy=False):
        """Use the actual drag source, not the positional text MIME payload.

        Both grids encode positions as plain text for their own reordering, so
        that text alone cannot tell a page from a file (or identify its tab).
        """
        self._dropped_card = card
        if isinstance(card, FileCard):
            grid = card.parent()
            while grid is not None and not isinstance(grid, FileGrid):
                grid = grid.parent()
            owner = grid.parent() if grid is not None else None
            while owner is not None and not isinstance(owner, MergeOrderWidget):
                owner = owner.parent()
            if owner is None or self.tabs.indexOf(owner) < 0 or owner._busy:
                return False
            positions = (grid._selected if card.pos in grid._selected
                         else {card.pos})
            paths = [grid._paths[i] for i in sorted(positions)
                     if 0 <= i < len(grid._paths)]
            if not paths:
                return False
            # A source can disappear after its card was created. A normal open
            # filters missing files, but moving a selection must be all-or-none:
            # otherwise the missing cards are removed without reaching the new tab.
            try:
                destination = self.show_merge_tab(paths, dedupe=False, index=index,
                                                  require_all=True)
            except Exception as exc:
                logging.exception("file-card drop could not open a destination")
                owner.log.show_problem(tr("Die Dateien konnten nicht verschoben werden."), exc)
                return False
            if destination is None:
                return False
            owner._save_history()
            grid._selected = set(positions)
            grid.remove_selected()
            if not grid.get_paths():
                self._close_tab(self.tabs.indexOf(owner))
            return True
        if isinstance(card, PageCard):
            grid = card.parent()
            while grid is not None and not isinstance(grid, PageGrid):
                grid = grid.parent()
            for i in range(self.tabs.count()):
                tab = self.tabs.widget(i)
                if (isinstance(tab, PdfTab) and tab._manage_panel is not None
                        and tab._manage_panel.grid is grid
                        and tab.in_manage_mode()):
                    def open_tab(path, title):
                        return self._open_result_tab(path, title, index=index)

                    if not tab._manage_panel.open_selection_in_new_tab(open_tab, move=not copy):
                        return False
                    if not tab.model.order:
                        self._close_tab(self.tabs.indexOf(tab))
                    return True
        return False

    def _open(self, path=None, *, waiting=None):
        """Open one file of any supported kind. Returns its tab if it is there
        at once; what takes time or cannot be shown gets a `WaitingTab`."""
        from tools.multi_open import (ALL_EXTS, IMAGE_EXTS, OFFICE_EXTS, POSTSCRIPT_EXTS,
                                      file_dialog_filter)
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                self, tr("Datei öffnen"), "", file_dialog_filter())
        if not path:
            return None
        ext = os.path.splitext(path)[1].lower()
        if ext not in ALL_EXTS:
            ask(self, tr("Format nicht unterstützt"),
                tr('Trimwerk kann "{p0}" nicht öffnen.').format(p0=ext or "?"),
                [("", tr("Schließen"))], bad=True)
            return None
        again = waiting is not None
        if waiting is None:
            # Opened once more: the tab that is waiting for it, not a second one.
            waiting = next((w for w in map(self.tabs.widget, range(self.tabs.count()))
                            if isinstance(w, WaitingTab) and w.path == path), None)
            if waiting is not None:
                self.tabs.setCurrentWidget(waiting)
                if waiting.state == "loading":
                    return None

        # Everything below assumes a readable file. Opening one that vanished
        # between being picked and being read (a stale "recent file", a removed
        # USB stick) used to fall through to the PDF parser and raise inside a
        # slot, which aborts the process rather than showing anything.
        if not os.path.isfile(path):
            self._waiting_tab(path, waiting).missing(again)
            return None
        if ext in IMAGE_EXTS | OFFICE_EXTS | POSTSCRIPT_EXTS:
            self._open_converted(path, self._waiting_tab(path, waiting))
            return None
        if is_locked(path):
            waiting = self._waiting_tab(path, waiting)
            self.tabs.set_tab_sign(waiting, "lock")
            waiting.locked()
            return None
        return self._add_pdf_tab(path, waiting=waiting)

    def _waiting_tab(self, path, tab=None):
        name = os.path.basename(path)
        if tab is None:
            tab = WaitingTab(path, name)
            tab.close_requested.connect(lambda: self._close_tab(self.tabs.indexOf(tab)))
            tab.retry_requested.connect(lambda: self._opened(self._open(path, waiting=tab), tab))
            tab.search_requested.connect(lambda: self._search_for(tab))
            tab.password_given.connect(lambda password: self._unlock(tab, password))
            index = self.tabs.addTab(tab, name)
            self.tabs.setTabToolTip(index, path)
            self.tabs.set_tab_sign(tab, "warn")
            self.tabs.setCurrentIndex(index)
            self.tab_opened.emit()
            self.tabs_changed.emit()
        return tab

    def _opened(self, tab, waiting):
        """Remember a file for the next start only once it really is open."""
        if tab is not None and waiting.remember:
            self._remember_last_file(waiting.path)

    def _search_for(self, waiting):
        from tools.multi_open import file_dialog_filter
        folder = os.path.dirname(waiting.path)
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Datei öffnen"), folder if os.path.isdir(folder) else "",
            file_dialog_filter())
        if path:
            self._remove_tab(waiting)
            self.open_file(path)

    def _unlock(self, waiting, password):
        """Work goes on with a decrypted copy (see tools/pdf_access.py)."""
        import pikepdf
        path = waiting.path
        try:
            copy = unlock_to_temp(path, password)
        except pikepdf.PasswordError:
            waiting.locked(wrong=True)
            return
        except Exception as exc:
            # Disk and parsing failures are not incorrect passwords. Retrying
            # cannot fix them, and would hide the reason.
            logging.exception("unlocking %s failed", path)
            waiting.damaged(exc)
            return
        tab = self._add_pdf_tab(copy, name=os.path.basename(path), waiting=waiting)
        if tab is None:
            discard_unlocked_copy(copy)
            return
        tab.save_suggestion = path
        self._opened(tab, waiting)

    def _open_converted(self, path, waiting):
        """Convert one input with the shared input converter, beside the window."""
        from tools.multi_open import convert_to_pdf
        self.tabs.set_tab_sign(waiting, "files")
        waiting.loading()
        # A copied page can outlive its tab, so retain its source until exit.
        folder = delete_at_exit(tempfile.mkdtemp(prefix="trimwerk_"))

        def work(job):
            try:
                return convert_to_pdf(path, folder, Progress(job))
            except BaseException:
                shutil.rmtree(folder, ignore_errors=True)
                raise

        def done(converted):
            tab = self._add_pdf_tab(converted, waiting=waiting)
            if tab is None:
                return
            if os.path.abspath(converted) == os.path.abspath(path):
                shutil.rmtree(folder, ignore_errors=True)
            else:
                tab.save_suggestion = os.path.splitext(path)[0] + ".pdf"
            self._opened(tab, waiting)

        def error(exc):
            logging.error("converting %s failed", path, exc_info=exc)
            self.tabs.set_tab_sign(waiting, "warn")
            waiting.not_converted(str(exc) or type(exc).__name__)

        submit(work, owner=waiting, name="convert-file", on_progress=waiting.loading,
               on_done=done, on_error=error)

    def _add_pdf_tab(self, path, *, name=None, waiting=None):
        """Show a PDF, in the place of the tab that was waiting for it."""
        # A damaged, encrypted or truncated PDF makes this raise. Unhandled in a
        # slot, PyQt takes the whole process down — so a single bad file killed
        # the app instead of reporting one failed open.
        try:
            tab = PdfTab(path)
        except Exception as exc:
            logging.exception("open failed: %s", path)
            waiting = self._waiting_tab(path, waiting)
            self.tabs.set_tab_sign(waiting, "warn")
            waiting.damaged(exc)
            return None
        index = None if waiting is None else self.tabs.indexOf(waiting)
        # Another document may have been taken up while this one was converted.
        in_front = waiting is None or self.tabs.currentWidget() is waiting
        self._insert_tab(tab, name or os.path.basename(path), index, in_front=in_front)
        if waiting is not None:
            self._remove_tab(waiting)
        if in_front:
            AppState.get().open_pdf(path)
            self.focus_page_view()
        return tab

    def _insert_tab(self, tab, title, index=None, *, in_front=True):
        """Put an opened document on the strip, and in front."""
        tab.open_result_tab = self._open_result_tab
        tab.before_replacing = lambda path: self._keep_sources_for_others(tab, path)
        index = self.tabs.addTab(tab, title, index=index)
        self.tabs.setTabToolTip(index, title)
        self.tabs.set_tab_picture(tab, None, False)
        # The small page in the tab is taken from what the view has drawn.
        tab.single.page_drawn.connect(self._history_timer.start)
        tab.changed.connect(self._history_timer.start)
        tab.greyscale_requested.connect(self.greyscale_requested)
        tab.single.editing.mode_changed.connect(self._pen_toggled)
        tab.single.cutting.mode_changed.connect(self._pen_toggled)
        if in_front:
            self.tabs.setCurrentIndex(index)
            self.tab_opened.emit()
        self.tabs_changed.emit()

    def _keep_sources_for_others(self, saving, path):
        """`path` is about to be replaced by `saving`: whatever else indexes its
        pages must go on seeing the pages it was given."""
        if not os.path.isfile(path):
            return
        copies = []

        def keep():
            if not copies:
                copies.append(keep_copy(path))
            return copies[0]

        ManagePanel.keep_clipboard_source(path, keep)
        for tab in self._pdf_tabs():
            if tab is not saving and os.path.realpath(path) in tab.source_files():
                tab.model.keep_source(path, keep())

    def _pdf_tabs(self):
        return [w for w in map(self.tabs.widget, range(self.tabs.count()))
                if isinstance(w, PdfTab)]

    def focus_page_view(self):
        """Give the page view the keyboard, once it is actually on screen.

        Two reasons this is not simply setFocus() here. addTab on an empty
        tab bar makes the new tab current by itself, so setCurrentIndex is a
        no-op and _on_tab_changed — which is where focus was being set — never
        runs for the first file opened. And even when it does run, the widget
        is not visible yet at that moment, and Qt drops focus set on a widget
        that cannot take it.

        The result was that after opening a file the arrow keys did nothing
        until the preview had been clicked, because the keys were still going
        to whatever was focused before — usually the Öffnen button.
        """
        def _focus():
            # A zero-delay callback can outlive the panel or run while its tab
            # bar has already been destroyed during Qt's child teardown.
            if (sip.isdeleted(self) or sip.isdeleted(self.tabs) or
                    sip.isdeleted(self.tabs._bar)):
                return
            widget = self._current()
            if widget is not None and not sip.isdeleted(widget) and widget.isVisible():
                view = widget.single._view
                if not sip.isdeleted(view) and view.isVisible():
                    view.setFocus()
        QTimer.singleShot(0, _focus)

    def open_file(self, path):
        tab = self._open(path)
        # Persist last opened file for the "reopen on startup" setting — but
        # only when it actually opened. Remembering a file that failed meant the
        # next start reopened it and failed again, every time.
        if tab is not None:
            self._remember_last_file(path)
            return
        waiting = self.tabs.currentWidget()
        if isinstance(waiting, WaitingTab) and waiting.path == path:
            waiting.remember = True

    @staticmethod
    def _remember_last_file(path):
        # A converted or merged document is deleted with the session.
        if is_temporary_document(path):
            return
        try:
            from PyQt6.QtCore import QSettings
            QSettings("Trimwerk", "Trimwerk").setValue("general/last_file", path)
            AppSettings.get().add_recent_file(path)
        except Exception:
            logging.debug("could not record the last opened file", exc_info=True)

    def _open_tool_result(self, path, title, notes=None):
        # A request is not an opened result until PdfTab has accepted it.
        tab = self._open_result_tab(path, title)
        if tab is not None:
            if notes:
                tab.say_about_result(notes)
            AppState.get().status_message.emit(
                tr('Ergebnis geöffnet: {p0}').format(p0=title))

    def _open_result_tab(self, path, title, *, index=None):
        # Reached from AppState.result_ready, i.e. from a tool that just wrote a
        # file. If that file is unreadable this raises inside a slot and takes
        # the process with it — the tool's own error handling never sees it.
        try:
            tab = PdfTab(path)
        except Exception as e:
            logging.exception("result tab failed: %s", path)
            source = self.tabs.currentWidget()
            text = tr("„{name}“ lässt sich nicht öffnen. Bitte die Einstellungen prüfen "
                      "und das Werkzeug erneut ausführen.").format(name=os.path.basename(path))
            if isinstance(source, PdfTab):
                source.document_message.show_problem(text, e)
            elif isinstance(source, MergeOrderWidget):
                source.log.show_problem(text, e)
            else:
                ask(self, tr("Ergebnis konnte nicht geöffnet werden"), text,
                    [("", tr("Schließen"))], bad=True, details=str(e))
            return
        self._insert_tab(tab, title, index)
        return tab

    def _close_choice(self, heading, text, save_label):
        settings = AppSettings.get()
        action = settings.close_action()
        if action != "ask":
            return action
        return ask(self, heading, text,
                   [("discard", tr("Nicht speichern")), ("", tr("Abbrechen")),
                    ("save", save_label)], remember=settings.set_close_action)

    def can_close(self, idx):
        """Offer to save what closing this tab would lose; False keeps it open."""
        tab = self.tabs.widget(idx)
        if not isinstance(tab, PdfTab) or not tab.model or not tab.model.order:
            return True
        draft = tab.single.editing.has_unapplied()
        if not draft and not tab.model.is_modified():
            return True
        self.tabs.setCurrentIndex(idx)
        if self.switch_to_viewer:
            self.switch_to_viewer()
        if draft:
            return False
        answer = self._close_choice(
            tr("Änderungen an „{name}“ speichern?").format(name=self._tab_name(tab)),
            tr("Ohne Speichern gehen sie beim Schließen verloren."),
            tr("Speichern"))
        if answer == "save":
            self._save_current()
            return not tab.model.is_modified()
        return answer == "discard"

    def _tab_name(self, tab):
        return self.tabs.tabText(self.tabs.indexOf(tab)).strip()

    def can_close_all(self):
        """The same for the whole window: one question, however many there are."""
        changed = [tab for tab in self._pdf_tabs() if tab.model and tab.model.order
                   and (tab.single.editing.has_unapplied() or tab.model.is_modified())]
        for tab in changed:
            # A text being typed is not part of its document yet.
            if len(changed) == 1 or tab.single.editing.has_unapplied():
                if not self.can_close(self.tabs.indexOf(tab)):
                    return False
        if len(changed) < 2:
            return True
        names = "\n".join("•  " + self._tab_name(tab) for tab in changed)
        answer = self._close_choice(
            tr("{p0} Dokumente sind nicht gespeichert").format(p0=len(changed)),
            names + "\n\n" + tr("Ohne Speichern gehen die Änderungen verloren."),
            tr("Alle speichern"))
        if answer != "save":
            return answer == "discard"
        for tab in changed:
            self.tabs.setCurrentWidget(tab)
            self._save_current()
            if tab.model.is_modified():     # failed, or no name was chosen for it
                return False
        return True

    def running_work(self):
        """The tabs whose export or conversion closing the window would stop."""
        found = []
        for index in range(self.tabs.count()):
            tab = self.tabs.widget(index)
            job = getattr(tab, '_export_job', None)
            if (job is not None and not job.is_finished) or (
                    isinstance(tab, MergeOrderWidget) and tab._busy):
                found.append(tab)
        return found

    def may_stop(self, work):
        """Ask before closing what would end `work` half done; True if it may."""
        if not work:
            return True
        return ask(self, tr("Es läuft noch ein Vorgang"),
                   tr("Beim Schließen wird er abgebrochen, und die Ausgabe "
                      "bleibt unvollständig oder fehlt."),
                   [("stop", tr("Trotzdem schließen")), ("", tr("Weiterarbeiten"))]) == "stop"

    def _close_tab(self, idx):
        if not self.may_stop([t for t in self.running_work() if t is self.tabs.widget(idx)]):
            return
        if not self.can_close(idx):
            return
        w = self.tabs.widget(idx)
        # Whatever this tab (or a dialog it owns) put on the pool stops here.
        try:
            cancel_owner(w)
            for child in w.findChildren(QWidget):
                cancel_owner(child)
        except Exception:
            logging.debug("closing a tab: cancelling its jobs failed", exc_info=True)
        if isinstance(w, PdfTab):
            w.cancel_render_work()
            # Another tab can be showing the same file, and still needs these.
            if not any(tab is not w and tab.pdf_path == w.pdf_path
                       for tab in self._pdf_tabs()):
                self._release_document(w.pdf_path)
        elif isinstance(w, MergeOrderWidget):
            # Closing the preview discards its conversions — unless one is still
            # running, in which case the worker is still writing in there and
            # they go when the application does.
            if w.tmp_dir and not w._busy:
                shutil.rmtree(w.tmp_dir, ignore_errors=True)
        self._remove_tab(w)
        self.tabs_changed.emit()

    def _release_document(self, path):
        """Drop everything held for a document no tab shows any more."""
        _ThumbnailCache.evict_tab(path)
        _FullPageCache.evict_tab(path)
        # …and the parsed document behind them. A loaded page of a
        # large PDF is hundreds of megabytes; holding one for a tab
        # that is gone is the largest single thing this app can leak.
        try:
            if path and os.path.isfile(path):
                release(path)
        except Exception:
            logging.exception("close: releasing the cached document failed")
        # And the flattened copy the tools were reading. It is a whole
        # document in the temp directory; nothing used to remove it, so a
        # counter that opens a hundred files a day left a hundred copies
        # of customer work behind it.
        try:
            from tools._base import discard_snapshots_for
            discard_snapshots_for(path)
        except Exception:
            logging.debug("close: removing the view snapshot failed", exc_info=True)
        # A decrypted copy can be retired here, but a worker or copied
        # page may still need it after this tab is gone.
        try:
            discard_unlocked_copy(path)
        except Exception:
            logging.debug("close: removing the decrypted copy failed", exc_info=True)

    def _remove_tab(self, widget):
        """Take a tab off the strip and delete it, with the pages it rendered.

        The strip only lets go of the widget. Left at that, every document
        opened in a day stayed in memory until the application closed.
        """
        index = self.tabs.indexOf(widget)
        if index < 0:
            return
        self.tabs.removeTab(index)
        widget.hide()
        self._closed_tabs.append(widget)
        QTimer.singleShot(0, self._delete_closed_tabs)

    def _delete_closed_tabs(self):
        if sip.isdeleted(self):
            return
        card = self._dropped_card
        if card is not None and not sip.isdeleted(card) and card.dragging:
            # QDrag.exec is still running inside that card's mouse handler, and
            # the card may belong to the tab that its drop just emptied.
            QTimer.singleShot(50, self._delete_closed_tabs)
            return
        self._dropped_card = None
        closed, self._closed_tabs = self._closed_tabs, []
        for widget in closed:
            if not sip.isdeleted(widget):
                widget.deleteLater()

    def get_tab_names(self):
        """Gibt Liste von (idx, name, is_current) für alle PDF-Tabs zurück."""
        result = []
        current = self.tabs.currentIndex()
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, PdfTab):
                name = self.tabs.tabText(i).strip()
                result.append((i, name, i == current))
        return result

    def switch_to_tab(self, idx):
        self.tabs.setCurrentIndex(idx)

    def _manage_current(self):
        """Show the page manager, and stay there if it is open already. As a
        toggle it led back to Layout or a tool, so that the same key or button
        went to and fro between two views."""
        tab = self._current()
        if tab is not None and tab.in_manage_mode():
            self._sync_workspace_buttons()      # the click has unticked the button
            return
        self._toggle_manage()

    def show_merge_tab(self, file_paths, *, dedupe=True, index=None, require_all=False):
        """Preview for several picked files, shown as a tab in the same style as
        the page manager: sort them, then either merge them into one document or
        open them as separate tabs."""
        file_paths = list(file_paths)
        if require_all:
            missing = next((p for p in file_paths if not os.path.isfile(p)), None)
            if missing is not None:
                raise FileNotFoundError(tr('Die Datei existiert nicht mehr:\n{p0}').format(p0=missing))
        if not file_paths:
            return
        logging.debug(f"show_merge_tab: {len(file_paths)} Dateien: {file_paths}")

        # A repeat call with the same files is a double click or a re-sent open
        # request, not a second job. Raise the tab that is already open instead
        # of stacking an identical one behind it — that stack was how a fast
        # click ended up merging twice at once.
        if dedupe:
            for i in range(self.tabs.count()):
                w = self.tabs.widget(i)
                if isinstance(w, MergeOrderWidget) and w.source_paths == file_paths:
                    self.tabs.setCurrentIndex(i)
                    return w

        widget = MergeOrderWidget(file_paths)   # records file_paths as source_paths
        # One conversion directory per tab. A single panel-wide one was wiped by
        # whichever merge tab was cancelled first, taking the output another tab
        # was still using with it.
        widget.tmp_dir = delete_at_exit(tempfile.mkdtemp(prefix="trimwerk_"))
        idx = self.tabs.addTab(widget, tr("Dateien öffnen"), index=index)
        self.tabs.set_tab_sign(widget, "files")
        self.tabs.setCurrentIndex(idx)
        self._update_toolbar()

        def _on_cancelled():
            self._remove_tab(widget)
            self._update_toolbar()
            shutil.rmtree(widget.tmp_dir, ignore_errors=True)

        widget.merge_confirmed.connect(lambda paths: self._do_convert_and_merge(paths, widget))
        widget.open_separately.connect(lambda paths: self._do_convert_and_open(paths, widget))
        widget.cancelled.connect(_on_cancelled)

        def _on_stop():
            cancel_owner(widget)
            widget.set_busy(False)
            widget.log.log(tr("Umwandeln abgebrochen. Die Liste ist unverändert."))

        widget.stop_requested.connect(_on_stop)
        return widget

    def _start_conversion(self, file_paths, merge_widget, on_done, *, merge=False):
        """Keep the original order until every input has succeeded. Even one
        omitted file can turn an apparently complete print job into a misprint."""
        from tools.multi_open import convert_files
        folder = merge_widget.tmp_dir

        def done(result):
            pdfs, failures = result
            if failures:
                self._file_problems(merge_widget, failures)
                return
            on_done(pdfs)

        def work(job):
            return convert_files(file_paths, folder, job, merge)

        self._run_conversion(merge_widget, "convert-files", work, done)

    def _run_conversion(self, merge_widget, name, work, on_done):
        def error(exc):
            logging.error("%s failed", name, exc_info=exc)
            self._conversion_failed(merge_widget, str(exc) or type(exc).__name__)

        submit(work, owner=merge_widget, name=name,
               on_progress=merge_widget.show_progress, on_done=on_done, on_error=error)

    def _file_problems(self, merge_widget, failures):
        """Keep the affected cards selected so removal is explicit and undoable."""
        detail = "\n\n".join(f"{path}\n{reason}" for path, reason in failures)
        logging.error("conversion failed:\n%s", detail)
        self.tabs.setCurrentWidget(merge_widget)
        merge_widget.mark_problems(dict(failures))
        lines = []
        # Keep the buttons on screen for large batches. Details lists every path.
        for path, reason in failures[:5]:
            lines.append("•  " + os.path.basename(path))
            lines.append(reason.strip().splitlines()[0][:180])
        if len(failures) > 5:
            lines.append(tr("Weitere Dateien siehe Details."))
        count = len(failures)
        heading = (tr("Eine Datei kann nicht verarbeitet werden") if count == 1 else
                   tr("{p0} Dateien können nicht verarbeitet werden").format(p0=count))
        lines.append("")
        lines.append(tr("Nehmen Sie die markierte Datei aus der Liste und versuchen Sie es erneut.")
                     if count == 1 else
                     tr("Nehmen Sie die markierten Dateien aus der Liste und versuchen Sie es erneut."))
        lines.append(tr("Die Originale bleiben erhalten."))
        answer = ask(self, heading, "\n".join(lines),
                     [("", tr("Zurück zur Liste")), ("remove", tr("Aus der Liste nehmen"))],
                     bad=True, details=detail)
        if sip.isdeleted(merge_widget) or self.tabs.indexOf(merge_widget) < 0:
            return
        merge_widget.set_busy(False)
        if answer == "remove":
            merge_widget._remove()
        else:
            merge_widget.log.log(heading + ".\n" + detail, error=True)

    def _conversion_failed(self, merge_widget, message):
        """Nothing came of it — put the tab back the way it was so the
        user can change the list and try again instead of being stuck."""
        merge_widget.set_busy(False)
        merge_widget.log.log(message, error=True)

    def _do_convert_and_merge(self, file_paths, merge_widget):
        """Konvertiert Dateien und fuegt sie zusammen."""
        from tools.multi_open import merge_documents
        # A folder per attempt: one that was stopped may still be writing.
        target = os.path.join(tempfile.mkdtemp(dir=merge_widget.tmp_dir),
                              "zusammengeführt.pdf")

        def merged(path):
            tab = self._open_result_tab(path, tr("Zusammengeführt"))
            if tab is None:
                self._conversion_failed(
                    merge_widget, tr("Ergebnis konnte nicht geöffnet werden"))
                return
            tab.save_suggestion = os.path.join(
                os.path.dirname(os.path.abspath(file_paths[0])), os.path.basename(path))
            self._remove_tab(merge_widget)
            self._update_toolbar()

        def converted(pdfs):
            self._run_conversion(merge_widget, "merge-files",
                                 lambda job: merge_documents(pdfs, target, job), merged)

        self._start_conversion(file_paths, merge_widget, converted, merge=True)

    def _do_convert_and_open(self, file_paths, merge_widget):
        """"Einzeln öffnen" — same conversion as the merge, but every file
        becomes its own tab instead of one combined document."""
        self._start_conversion(
            file_paths, merge_widget,
            lambda pdfs: self._open_converted_files(pdfs, merge_widget))

    def _open_converted_files(self, pdfs, merge_widget):
        self._remove_tab(merge_widget)
        for path in pdfs:
            self._open(path)
        self._update_toolbar()

    def _update_toolbar(self):
        """What the bar above the page offers for the tab in front."""
        widget = self.tabs.currentWidget()
        document = isinstance(widget, PdfTab)
        self._preview_btn.setEnabled(document or widget is None)
        for button in (self._manage_btn, self._layout_btn, self._print_btn):
            button.setEnabled(document)
        self._search_field.setEnabled(document)
        if not document:
            self.search.close()
        self._viewer_info.clear()

    def _print_current(self):
        tab = self._current()
        if tab: tab._print()

    def _save_current(self):
        """Ctrl+S — aktuellen Tab am Originalpfad speichern."""
        tab = self._current()
        if not tab or tab.single.editing.finish(self._save_current): return
        if is_temporary_document(tab.pdf_path):
            # A converted, unlocked or merged document, or a tool's result, is
            # a file only this application knows, and it is deleted. Saving
            # there said "saved" and lost the work.
            self._save_as(tab)
            return
        try:
            tab.save_to(tab.pdf_path)
        except Exception as e:
            self._save_failed(tab, e)
            return
        self._retarget_tab(tab, tab.pdf_path)
        if not tab.in_manage_mode():
            tab.single.refresh()
        AppState.get().status_message.emit(
            tr('Gespeichert: {p0}').format(p0=os.path.basename(tab.pdf_path)))

    def _save_failed(self, tab, exc, uids=None):
        """The old file is untouched, and the operator has to know the new one
        does not exist: closing the document now would lose the changes."""
        logging.error("saving failed", exc_info=exc)
        if ask(self, tr("„{name}“ wurde nicht gespeichert").format(name=self._tab_name(tab)),
               plain_reason(exc) + " " + tr("Die bisherige Datei ist unverändert, die "
                                            "Änderungen sind hier noch offen."),
               [("", tr("Abbrechen")), ("elsewhere", tr("Speichern unter…"))],
               bad=True, details=f"{type(exc).__name__}: {exc}") == "elsewhere":
            self._save_as(tab, uids)

    def _save_as_current(self):
        """Ctrl+Shift+S — save under a new name.

        With pages picked in the page manager this saves *those pages only*; it
        used to write the whole document and ignore the selection entirely. The
        selection is honoured only while the manager is actually on screen, so a
        selection left behind from an earlier visit cannot silently truncate an
        ordinary Save As."""
        tab = self._current()
        if not tab or tab.single.editing.finish(self._save_as_current): return
        uids = tab.selected_uids() if tab.in_manage_mode() else []
        self._save_as(tab, uids if 0 < len(uids) < len(tab.model.order) else None)

    def _save_as(self, tab, uids=None):
        """Ask where to, then write the document or only the pages `uids`."""
        original = tab.save_suggestion or tab.pdf_path
        if tab.save_suggestion is None and is_temporary_document(original):
            # A tool's result: offer its name, but not the folder it is in.
            original = os.path.join(os.path.expanduser("~"), os.path.basename(original))
        stem, ext = os.path.splitext(original)
        suggested = f"{stem}_auswahl{ext or '.pdf'}" if uids else original
        title = tr('Auswahl speichern als ({p0} Seiten)').format(p0=len(uids)) \
                if uids else tr("Speichern als")
        chosen_path, selected_filter = QFileDialog.getSaveFileName(
            self, title, suggested,
            ';;'.join(f.dialog_filter() for f in export_formats()))
        if not chosen_path: return
        try:
            path, fmt = resolve_export(chosen_path, selected_filter)
        except ValueError as e:
            file_problem(self, tr("Speichern als"), e)
            return
        if fmt.key != 'pdf':
            self._export_current(tab, path, fmt, uids,
                                 overwrite_confirmed=(path == chosen_path))
            return
        if uids and os.path.realpath(path) in tab.source_files():
            # The tab goes on showing the whole document, which would then
            # consist of these pages only, with no way back to the others.
            ask(self, title, tr("Bitte eine andere Zieldatei als die Quelldatei wählen."),
                [("", tr("Schließen"))], bad=True, details=path)
            return
        if not self._may_replace(path, confirmed=(path == chosen_path)):
            return
        try:
            tab.save_to(path, uids=uids)
        except Exception as e:
            # save_to stages its PDF atomically. Deleting the destination here
            # would delete the user's previous file after a failed save.
            self._save_failed(tab, e, uids)
            return
        name = os.path.basename(path)
        if uids:
            # An export of part of the document — the tab still shows the
            # whole thing, so it keeps its own file.
            AppState.get().status_message.emit(
                tr('{p0} Seite(n) gespeichert als: {p1}').format(p0=len(uids), p1=name))
            return
        self._retarget_tab(tab, path)
        AppState.get().status_message.emit(tr('Gespeichert als: {p0}').format(p0=name))

    def _may_replace(self, path, *, confirmed):
        """Ask before replacing a file the picker has not already asked about.

        The picker may have confirmed a different suffix before we corrected it
        to the format selected in its dropdown. A dangling symlink can also
        evade the picker's normal existence check.
        """
        if not os.path.lexists(path) or (
                confirmed and not (os.path.islink(path) and not os.path.exists(path))):
            return True
        return QMessageBox.question(
            self, tr("Speichern als"), tr('Vorhandene Dateien überschreiben?'),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def export_copy(self, fmt, *, dpi, quality, compression):
        """Pick the destination for the format already chosen in the tool."""
        tab = self._current()
        if tab is None or not tab.model.order:
            raise ValueError(tr('Keine PDF geladen.'))
        if tab.single.editing.has_unapplied():
            raise ValueError(tr("Textänderung übernehmen oder abbrechen."))
        active = getattr(tab, '_export_job', None)
        if active is not None and not active.is_finished:
            raise RuntimeError(tr("Vorgang läuft bereits — bitte warten."))
        extension = '.' + fmt.extensions[0]
        stem = os.path.splitext(tab.pdf_path)[0]
        path, _ = QFileDialog.getSaveFileName(
            self, tr('Datei exportieren'), stem + ('_export' if fmt.key == 'pdf' else '') + extension,
            fmt.dialog_filter(), options=QFileDialog.Option.DontConfirmOverwrite)
        if not path:
            return
        if os.path.splitext(path)[1].lower().lstrip('.') not in fmt.extensions:
            path += extension
        uids = (tab.selected_uids() or None) if tab.in_manage_mode() else None
        self._export_current(tab, path, fmt, uids, dpi=dpi, quality=quality,
                             compression=compression)

    def _export_current(self, tab, path, fmt, uids=None, *, overwrite_confirmed=False,
                        dpi=None, quality=95, compression=None):
        # Capture the view before starting a worker. An image/Office export is
        # a copy; it must not rebase the PDF tab or clear its unsaved edits.
        active = getattr(tab, '_export_job', None)
        if active is not None and not active.is_finished:
            return
        wanted = set(uids) if uids is not None else None
        sources = tuple((*tab.model.page_source(uid, tab.pdf_path),
                         tab.model.get_rotation(uid)) for uid in tab.model.order
                        if wanted is None or uid in wanted)
        document = None
        if fmt.key == 'pdf':
            origin, homes = tab.model.document_source(tab.pdf_path)
            document = (origin, [home for uid, home in zip(tab.model.order, homes)
                                 if wanted is None or uid in wanted])
        targets = output_paths(path, fmt, len(sources))
        if fmt.per_page and len(targets) > 1:
            text = tr('Jede Seite wird als eigene Datei gespeichert:\n{p0}\n…\n{p1}').format(
                p0=os.path.basename(targets[0]), p1=os.path.basename(targets[-1]))
            if any(os.path.lexists(p) for p in targets):
                text += '\n\n' + tr('Vorhandene Dateien überschreiben?')
            if QMessageBox.question(self, tr("Speichern als"), text,
                                    QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                                    QMessageBox.StandardButton.Ok) != QMessageBox.StandardButton.Ok:
                return
        elif not self._may_replace(path, confirmed=overwrite_confirmed):
            return
        if dpi is None and fmt.backend == 'image':
            dpi, ok = QInputDialog.getInt(self, tr('Bildexport'), tr('Auflösung (DPI):'),
                                         300, 72, 600)
            if not ok:
                return
        progress = QProgressDialog(tr('Datei wird konvertiert …'), tr('Abbrechen'), 0, 0, self)
        progress.setWindowTitle(tr('Speichern als'))
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.show()
        tab._export_progress = progress

        def alive():
            return not sip.isdeleted(self) and not sip.isdeleted(tab) and not sip.isdeleted(progress)

        def finished():
            if not sip.isdeleted(progress):
                progress.close()
                progress.deleteLater()

        def done(paths):
            if alive():
                AppState.get().status_message.emit(
                    tr('Exportiert: {p0} Datei(en)').format(p0=len(paths)))

        def error(exc):
            if alive() and not isinstance(exc, Cancelled):
                progress.hide()
                file_problem(self, tr('Export fehlgeschlagen'), exc)

        def report(message):
            if alive():
                progress.setLabelText(message)

        leases = ()
        try:
            leases = lease_unlocked_copies(
                [source for source, _, _ in sources] + ([document[0]] if document else []))
            tab._export_job = submit(
                lambda job: export_document(sources, path, fmt, Progress(job), dpi or 300,
                                            quality=quality, compression=compression,
                                            document=document),
                owner=tab, name='export-document', on_done=done, on_error=error,
                on_progress=report, on_finished=finished,
                on_cleanup=lambda: release_unlocked_copies(leases))
        except Exception:
            release_unlocked_copies(leases)
            finished()
            raise
        progress.canceled.connect(tab._export_job.cancel)

    def _retarget_tab(self, tab, path):
        """Point a tab at the file just written for it."""
        self._history_timer.start()
        tab.single.reset_page_edits()
        tab.pdf_path        = path
        tab.single.pdf_path = path
        tab.save_suggestion = None
        tab.model.rebase()
        if tab._manage_panel is not None:
            panel = tab._manage_panel
            panel.reset_after_save(path)
        idx  = self.tabs.indexOf(tab)
        name = os.path.basename(path)
        if idx >= 0:
            self.tabs.setTabText(idx, name)
            self.tabs.setTabToolTip(idx, name)
        self._remember_last_file(path)
        self.tabs_changed.emit()
        if self.tabs.currentWidget() is tab:
            # Save As changes the open document's identity as well as its tab
            # title. Keep tool file bars and the preview status bars in sync.
            AppState.get().open_pdf(path)

    def _on_tab_changed(self, idx):
        self._history_timer.start()
        Bookmarks.get().poke()
        if self._manage_tab is not None:
            old_tab = self._manage_tab
            old_tab._leave_manage_view()
            old_tab._on_manage_exit = None
            self._manage_tab = None
            self._sync_workspace_buttons()
            if self.show_sidebar:
                self.show_sidebar()

        # ── Memory management: freeze outgoing tab, resume incoming tab ────────
        # Cancel pre-render tasks for ALL non-active tabs to stop them burning
        # cache slots that belong to the tab the user is actually looking at.
        active_widget = self.tabs.currentWidget()
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if isinstance(tab, PdfTab) and tab is not active_widget:
                for t in list(tab.single._prerender_tasks):
                    t.cancel()
                tab.single._prerender_tasks.clear()
                # Its rendered pages stay. They used to be thrown away here,
                # every page but the one it was showing, on the reasoning that
                # "it can re-render quickly when the user switches back" — which
                # is true of a text page and false of the ones this application
                # exists for: seconds each, and a document's worth of them.
                #
                # That was written when the cache held six entries and evicting
                # another tab was the only way to make room. It is bounded by
                # memory now, and _priority_evict already drops other tabs first
                # when room is actually needed. Throwing the work away before
                # anything asks for the space just means doing it twice.

        w = active_widget
        if isinstance(w, PdfTab):
            _set_active(w.pdf_path, w.single._current)
            state = AppState.get()
            # Tool previews resolve the page source as soon as pdf_changed
            # fires. The outgoing tab may have a completely different order.
            state.page_model = w.model
            state.open_pdf(w.pdf_path)
            state.current_page = w.single._current
            self.focus_page_view()
        elif isinstance(w, MergeOrderWidget):
            if self.switch_to_viewer:
                self.switch_to_viewer()
            w.setFocus()
        self._update_toolbar()
        if not isinstance(w, PdfTab):
            _set_active("", 0)
            state = AppState.get()
            state.page_model = None
            state.open_pdf("")
            state.current_page = 0
        self._sync_sidebar()

    def _sync_sidebar(self):
        """The merge preview brings its own sidebar. The app's tool nav sitting
        next to it made two stacked sidebars, the left one offering tools that
        do not apply to the view — so it steps aside for that tab, exactly as it
        does for the page manager."""
        w = self.tabs.currentWidget()
        if isinstance(w, MergeOrderWidget):
            if self.hide_sidebar: self.hide_sidebar()
        elif self._editing_page():
            if self.hide_sidebar: self.hide_sidebar()
        elif self._manage_tab is None:   # manage mode owns it there
            if self.show_sidebar: self.show_sidebar()
        self._sync_print_button()
