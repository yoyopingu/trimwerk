"""
MainWindow: the nav sidebar, and what sits beside it.

The document tabs lie in the window border and the toolbar below it, both above
the workspace. Tools either add an
options column beside the document or supply a specialized preview workspace.
"""
import os
from PyQt6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QStackedWidget, QScrollArea, QFrame, QFileDialog, QMessageBox
from PyQt6.QtCore import QEvent, Qt, QTimer
from tools._base import BasePanel
from tools.brand import AppBrand
from tools.i18n import tr
from tools.viewer.panel import PageViewerPanel
from tools.plugin_manager import PluginManagerPanel, discover_plugins
from tools.panels.colour_profile import ColourProfilePanel
from tools.panels.compress import CompressPanel
from tools.panels.crop_resize import CropResizePanel
from tools.panels.forms import FormsPanel
from tools.panels.grayscale import GrayscalePanel
from tools.panels.export_file import ExportFilePanel
from tools.panels.impose import ImposePanel
from tools.panels.nup_sheet import NUpPanel
from tools.panels.ocr import OcrPanel
from tools.panels.page_numbers import PageNumbersPanel
from tools.panels.preflight import PreflightPanel
from tools.shell.resize_grips import ResizeGrips
from tools.shell.settings import AppSettings
from tools.shell.settings_window import SettingsWindow
from tools.shell.titlebar import TitleBar
from tools.shell.tool_list import ToolButton


# Listed in the order a job runs through the shop: arrange the pages, fix what
# is on them, check them for press, hand the file out. Crop/Scale, N-Up and
# the booklet are opened from the toolbar and Graustufen from "Seiten verwalten", not from the list.
TOOLS = [
    ("Zuschneiden / Skalieren",   CropResizePanel),
    ("N-Up",                      NUpPanel),
    ("Broschüre / Ausschießen",   ImposePanel),
    ("Seitenzahlen",              PageNumbersPanel),
    ("OCR — Texterkennung",       OcrPanel),
    ("Formulare / Reduzieren",    FormsPanel),
    ("Druckvorstufenprüfung",     PreflightPanel),
    ("Farbprofil / CMYK",         ColourProfilePanel),
    ("Graustufen",                GrayscalePanel),
    ("Datei exportieren",         ExportFilePanel),
    ("Komprimieren",              CompressPanel),
    ("Plugin-Manager",            PluginManagerPanel),
]


class MainWindow(QMainWindow):
    def __init__(self, open_file=None, open_files=None):
        super().__init__()
        self.setWindowTitle(tr("Trimwerk"))
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        # A small or strongly scaled screen has less room than the usual
        # minimum, and a window larger than the screen cannot be got at.
        screen = QApplication.primaryScreen().availableGeometry()
        self.setMinimumSize(min(1000, screen.width()), min(640, screen.height()))
        self.resize(min(1280, screen.width()), min(760, screen.height()))
        self._build()
        ResizeGrips(self)
        # Size, place and whether it was maximized, as it was left. Wayland
        # gives back the size only; the compositor decides the place.
        geometry = AppSettings.get().window_geometry()
        if geometry is not None:
            self.restoreGeometry(geometry)
        self.viewer.tabs_changed.connect(self._show_document_name)
        self.viewer.tabs.currentChanged.connect(self._show_document_name)
        # The startup file is opened here, synchronously, on purpose. Deferring
        # it into the event loop spends the loop's first turn blocked on the
        # open — and a launch that forwards a file in exactly that window has
        # its connection dropped, so that file never arrives. Better to finish
        # opening before the loop starts serving anything.
        if open_file:
            self._switch(0)
            self.viewer.open_file(open_file)
        elif open_files:
            QTimer.singleShot(100, lambda: self._open_multi(open_files))

    def closeEvent(self, event):
        running = self.viewer.running_work() + [
            panel for panel in self._by_nav[1:] if getattr(panel, "_async_running", False)]
        if not self.viewer.may_stop(running) or not self.viewer.can_close_all():
            event.ignore()
            return
        AppSettings.get().set_window_geometry(self.saveGeometry())
        super().closeEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "_title_bar"):
            self._title_bar.show_window_state()

    def toggle_full_screen(self):
        # The other bits stay, so a maximized window comes back maximized.
        self.setWindowState(self.windowState() ^ Qt.WindowState.WindowFullScreen)

    def _show_document_name(self, *_):
        """The file in front in the title, for the task bar and Alt+Tab."""
        tabs = self.viewer.tabs
        name = tabs.tabText(tabs.currentIndex()).strip() if tabs.count() else ""
        self.setWindowTitle(f"{name} — Trimwerk" if name else tr("Trimwerk"))

    def open_paths(self, paths, activation_token=""):
        """Open files in THIS window — one file becomes a tab, several go through
        the merge preview. Called when another launch forwards its files to the
        running instance (see _listen_for_open_requests).

        Raises the window exactly once, carrying the launcher's activation
        token. It used to be raised twice — once by the receiver with the token
        and again here without one — and that second, unauthenticated request
        landing right behind the good one is what left the window merely
        blinking in the task bar instead of coming forward."""
        # A file asked for by name that is not there gets a tab that says so.
        missing = [p for p in paths if not os.path.isfile(p)]
        paths = [p for p in paths if os.path.isfile(p)]
        self._raise_to_front(activation_token)
        if missing:
            QTimer.singleShot(0, lambda: self.open_missing(missing))
        if not paths:
            return
        # Let the raise reach the compositor before anything slow runs. Opening
        # a non-PDF shells out to LibreOffice for seconds on this very thread,
        # and a frozen window cannot come forward.
        QTimer.singleShot(0, lambda: self._open_forwarded(paths))

    def open_missing(self, paths):
        for path in paths:
            self._switch(0)
            self.viewer.open_file(path)

    def _open_forwarded(self, paths):
        # A second launch is part of the merge preview the operator is using.
        # Check at delivery time, after the compositor raise, so the focused
        # tab is the destination even when several merge previews are open.
        from tools.viewer.merge import MergeOrderWidget
        from tools.multi_open import classify
        tabs = getattr(self.viewer, "tabs", None)
        current = tabs.currentWidget() if tabs is not None else None
        if isinstance(current, MergeOrderWidget):
            files = [p for p in paths if classify(p)]
            if current.append_paths(files):
                self._switch(0)
                return
        if len(paths) == 1:
            self._switch(0)
            self.viewer.open_file(paths[0])
        else:
            self._open_multi(paths)

    def _raise_to_front(self, activation_token=""):
        """Bring this window forward when another launch hands us its files.

        On Wayland a compositor ignores raise_()/activateWindow() from a process
        the user did not just interact with — that is focus-stealing prevention,
        and it is why the file opened silently in the background. The launching
        process is given an XDG activation token by the file manager; it hands
        that token over with the paths, and Qt's Wayland plugin consumes it from
        the environment on requestActivate(). X11 ignores the token and the
        plain raise still works there."""
        if activation_token:
            os.environ["XDG_ACTIVATION_TOKEN"] = activation_token
        try:
            if self.isMinimized():
                self.showNormal()
            self.show()
            self.raise_()
            self.activateWindow()
            handle = self.windowHandle()
            if handle is not None:
                handle.requestActivate()
            # If the compositor still refuses, at least mark the task bar entry so
            # the window is not simply lost.
            QApplication.alert(self)
        finally:
            # Activation tokens are single-use, even when raising fails.
            os.environ.pop("XDG_ACTIVATION_TOKEN", None)

    def _open_multi(self, files):
        """Several files at once go straight to the merge preview, which offers
        both "merge" and "open separately".

        There used to be a modal chooser in front of it. Clicking its merge
        button faster than the preview could be built queued the click again
        and stacked up one merge tab per click, and confirming a second merge
        while the first was still converting destroyed a running QThread —
        an instant abort. The preview is the only step now."""
        from tools.multi_open import classify
        files = [f for f in files if os.path.isfile(f) and classify(f)]
        if not files:
            return
        self._switch(0)
        if len(files) == 1:
            self.viewer.open_file(files[0])
        else:
            self.viewer.show_merge_tab(files)

    def _build(self):
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── Custom Title Bar ──────────────────────────────────────────────────
        self._title_bar = TitleBar(self)
        outer.addWidget(self._title_bar)

        # ── Body (sidebar + main) ─────────────────────────────────────────────
        body = QWidget()
        root = QHBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Seitenleiste ─────────────────────────────────────────────────────
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(296)
        sb = QVBoxLayout(sidebar)
        # One pixel on the right, or the children paint over the dividing line.
        sb.setContentsMargins(0, 0, 1, 0)
        sb.setSpacing(0)
        sidebar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # Scrolls so that plugins cannot push entries off a short window.
        nav_scroll = QScrollArea()
        nav_scroll.setObjectName("navScroll")
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_list = QWidget()
        nav_list.setObjectName("navList")
        nav = QVBoxLayout(nav_list)
        nav.setContentsMargins(8, 8, 8, 8)
        nav.setSpacing(2)
        nav_scroll.setWidget(nav_list)
        sb.addWidget(nav_scroll, 1)

        self._btns = []
        self._nav_index = 0
        # What the nav index points at. Index 0 is the viewer; the rest are
        # tool panels, in the same order as the buttons below it.
        self._by_nav = []
        # Only the workspace below the tabs changes when switching tools.
        self._stage = QStackedWidget()
        self._tool_column = QStackedWidget()
        self._tool_column.setObjectName("toolColumn")
        # A box layout otherwise gives the preview the spare room and clips
        # form controls at their minimum width.
        self._tool_column.setFixedWidth(BasePanel.OPTIONS_WIDTH)
        self._tool_column.hide()

        self.viewer = PageViewerPanel()
        self.viewer.open_requested.connect(self._open_dialog)
        self._title_bar.set_documents(self.viewer.tabs.strip)
        outer.addWidget(self.viewer, 1)
        document_area = QWidget()
        document_row = QHBoxLayout(document_area)
        document_row.setContentsMargins(0, 0, 0, 0)
        document_row.setSpacing(0)
        document_row.addWidget(self._tool_column)
        document_row.addWidget(self.viewer.tabs.pages, 1)
        self._document_area = document_area
        self._stage.addWidget(document_area)
        self.viewer.tabs.set_workspace(body)
        self._by_nav.append(self.viewer)
        self.viewer.tab_opened.connect(lambda: self._switch(0))
        self.viewer.switch_to_viewer   = lambda: self._switch(0)
        # The page manager puts this index back on the way out. It has to be
        # the nav index, not the stage's: a column tool never becomes the
        # stage, so the stage would report "viewer" and the column would not
        # come back.
        self.viewer.get_main_stack_idx = lambda: self._nav_index
        self.viewer.restore_main_idx   = lambda idx: self._switch(idx)
        self.viewer._layout_btn.show()
        self.viewer.layout_requested.connect(self._show_layout)

        # Tools
        # Layout belongs to the toolbar. Its position in the tool catalog
        # must not silently hide a different sidebar tool after a reorder.
        self._layout_index = len(self._by_nav)
        crop = self._place_tool(CropResizePanel)
        self._nup_index = len(self._by_nav)
        nup = self._place_tool(NUpPanel)
        self._booklet_index = len(self._by_nav)
        booklet = self._place_tool(ImposePanel)
        # Both sheets take the pages as they are set in Scale/Crop.
        nup.use_page_tool(crop)
        booklet.use_page_tool(crop)
        # Layout opens on the side that was used last.
        self._layout_side = self._layout_index
        sides = {"crop": self._layout_index, "nup": self._nup_index, "book": self._booklet_index}
        for panel in (crop, nup, booklet):
            panel._switch.requested.connect(lambda name: self._switch(sides[name]))
        # Greyscale is the second side of "Seiten verwalten".
        self._grey_index = len(self._by_nav)
        grey = self._place_tool(GrayscalePanel)
        grey.pages_requested.connect(self._show_pages)
        self.viewer.greyscale_requested.connect(self._show_greyscale)
        entries = [(tr(label), cls) for label, cls in TOOLS
                   if cls not in (CropResizePanel, NUpPanel, ImposePanel, GrayscalePanel)]
        entries += [(label.strip() if hasattr(cls, "PLUGIN_ICON") else cls.PLUGIN_NAME, cls)
                    for label, cls in discover_plugins()]
        ink = entries[0][1].INK
        for label, PanelClass in entries:
            idx = len(self._by_nav)
            # A line where the next kind of work begins.
            if PanelClass.INK != ink:
                ink = PanelClass.INK
                line = QFrame()
                line.setObjectName("toolGroupLine")
                line.setFixedHeight(1)
                nav.addSpacing(5); nav.addWidget(line); nav.addSpacing(5)
            btn = ToolButton(label, PanelClass.ICON, PanelClass.INK, tr(PanelClass.SUBTITLE))
            btn.clicked.connect(lambda c, x=idx: self._switch(x))
            nav.addWidget(btn); self._btns.append((idx, btn))
            panel = self._place_tool(PanelClass)
            panel.show_back_button()
            panel.back_requested.connect(lambda: self._switch(0))
        nav.addStretch()

        sb.addWidget(AppBrand())

        root.addWidget(sidebar)
        self._sidebar = sidebar   # keep reference for manage-mode hide/show

        root.addWidget(self._stage, 1)

        # Wire sidebar hide/show into the page viewer
        self.viewer.hide_sidebar = lambda: self._sidebar.setVisible(False)
        # The list belongs to the plain viewer. An open tool takes its place.
        self.viewer.show_sidebar = lambda: self._sidebar.setVisible(
            self._nav_index == 0)

        self.viewer.tool_in_front = lambda: self._by_nav[self._nav_index]
        self.viewer.text_recognition_requested.connect(self._open_text_recognition)

        self.viewer.files_dropped.connect(self._open_forwarded)
        self.viewer.tabs.currentChanged.connect(self._sync_tools)
        self._sync_tools()
        self._switch(0)

    def _sync_tools(self, *_):
        """Without a document the tools stay in the list, greyed out."""
        document = self.viewer.has_document()
        for idx, button in self._btns:
            button.setEnabled(document or not self._by_nav[idx].NEEDS_DOCUMENT)
        # A tab left while its page was being edited: one column at a time.
        if not self._tool_column.isHidden() and self.viewer._editing_page():
            self._switch(0)
        # The last document was closed below an open tool or Layout.
        if not self.viewer.tabs.count() and self._nav_index and (
                self._nav_index == self._layout_index
                or self._by_nav[self._nav_index].NEEDS_DOCUMENT):
            self._switch(0)

    def _show_layout(self):
        self.viewer._leave_manage()
        self._switch(self._layout_side)

    def _show_greyscale(self):
        self.viewer._leave_manage()
        self._switch(self._grey_index)

    def _open_text_recognition(self):
        self.viewer._leave_manage()
        self.viewer.leave_page_columns()
        self._switch(next(index for index, panel in enumerate(self._by_nav)
                          if isinstance(panel, OcrPanel)))

    def _show_pages(self):
        # Through the plain view, so that leaving the page manager later leads
        # there and not back to the greyscale side.
        self._switch(0)
        self.viewer._manage_current()

    def _place_tool(self, PanelClass):
        """Build one tool and put it where its picture lives.

        A panel that builds `_tool_splitter` draws its own preview and takes
        the main area (N-Up, Crop/Scale, Booklet, Graustufen). Any other panel is a
        column of options and leaves the viewer where it is.
        """
        panel = (PanelClass(self.viewer.export_copy)
                 if PanelClass is ExportFilePanel else PanelClass())
        self._by_nav.append(panel)
        if getattr(panel, "_tool_splitter", None) is not None:
            self._stage.addWidget(panel)
        else:
            self._tool_column.addWidget(panel)
        return panel

    def _switch(self, idx: int):
        if idx < 0 or idx >= len(self._by_nav):
            return
        self._nav_index = idx
        layout = idx in (self._layout_index, self._nup_index, self._booklet_index)
        if layout:
            self._layout_side = idx
        self.viewer.set_layout_active(layout, tool_open=idx != 0,
                                      greyscale=idx == self._grey_index)
        self.viewer._sync_sidebar()
        panel = self._by_nav[idx]
        split_view = getattr(panel, "_tool_splitter", None) is not None
        self.viewer.active_tool_preview = getattr(panel, "_pane", None) if split_view else None
        if idx == 0 or split_view:
            self._tool_column.hide()
            self._stage.setCurrentWidget(panel if split_view else self._document_area)
            if idx == 0:
                self.viewer.focus_page_view()
            else:
                # The sheet, not the back arrow Qt would pick once the list
                # that had the focus is hidden.
                (self.viewer.active_tool_preview or panel).setFocus()
            return
        self._stage.setCurrentWidget(self._document_area)
        self._tool_column.setCurrentWidget(panel)
        self._tool_column.show()
        # The page is the preview. Give it the keyboard so the arrows move
        # through the document instead of sitting on the nav button that
        # opened the tool.
        self.viewer.focus_page_view()

    def _open_dialog(self):
        # Every open path offers the same formats. This dialog used to filter to
        # *.pdf even though the viewer converts images and Office documents on
        # open, so the app hid files it was perfectly able to handle.
        from tools.multi_open import file_dialog_filter
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Datei öffnen"), "", file_dialog_filter())
        if path:
            self._switch(0)
            self.viewer.open_file(path)

    def _open_multi_dialog(self):
        from tools.multi_open import file_dialog_filter
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Mehrere Dateien öffnen"), "", file_dialog_filter())
        if len(paths) == 1:
            # Keep the viewer's diagnostic when a selected file disappeared
            # or came from the unrestricted file filter.
            self._switch(0)
            self.viewer.open_file(paths[0])
        elif paths:
            self._open_multi(paths)

    def _show_log_folder(self):
        """Open the folder holding the log and the native-crash file.

        The app is normally started from the desktop entry, so stderr is
        discarded and this is the only way to reach the record of a failure
        without knowing the XDG path by heart.
        """
        from tools.shell.crash_report import open_log_folder
        open_log_folder(self)

    def _show_about(self):
        QMessageBox.about(
            self,
            tr("Über Trimwerk"),
            "<b>Trimwerk</b><br><br>"
            + tr("Professionelles PDF-Werkzeug für Druckereien und Druckvorstufe.") + "<br><br>"
            + tr("Entwickelt mit Python · PyQt6 · pypdfium2 · pikepdf · pypdf") + "<br><br>"
            "<i>" + tr("open source") + "</i>"
        )

    def open_settings(self, section="look"):
        # A parented dialog survives exec() and keeps receiving signals until
        # explicitly deleted or the entire window closes.
        dialog = SettingsWindow(self, section)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
