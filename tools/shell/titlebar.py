"""
The frameless window's border: the main menu, the document tabs, free space to
move the window by, and the window buttons.
"""
from PyQt6.QtWidgets import QWidget, QHBoxLayout, QMenu, QPushButton
from PyQt6.QtCore import Qt, QPoint
from PyQt6.QtGui import QKeySequence, QAction, QActionGroup
from tools.controls import IconButton
from tools.i18n import tr, get_language

TITLE_HEIGHT = 44


class _WindowButton(IconButton):
    def __init__(self, sign, label, closes=False):
        super().__init__(sign, label, sign_size=14)
        self.setObjectName("windowClose" if closes else "windowButton")
        self._closes = closes
        self.setFixedSize(46, TITLE_HEIGHT)
        # They are not part of the way through a form with Tab.
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def sign_colour(self):
        return "#ffffff" if self._closes and self.underMouse() else super().sign_colour()


class NavBtn(QPushButton):
    def __init__(self, text, viewer=False, parent=None):
        super().__init__(text, parent)
        self.setObjectName("viewerBtn" if viewer else "navBtn")
        self.setCursor(Qt.CursorShape.PointingHandCursor)


class TitleBar(QWidget):
    """Custom title row: main menu, tabs, drag area, window controls."""

    def __init__(self, window: "MainWindow", parent=None):
        super().__init__(parent)
        self._win = window
        self._drag_pos = None
        self.setObjectName("titleBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(TITLE_HEIGHT)

        self._layout = layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.setSpacing(0)

        self.menu = self._build_menu()
        self.menu_button = IconButton("lines", tr("Datei, Einstellungen, Hilfe"),
                                      size=36, sign_size=20)
        self.menu_button.setObjectName("mainMenu")
        self.menu_button.setFixedHeight(34)
        # Reached with F10 instead of Tab, or it is what a new window focuses.
        self.menu_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.menu_button.clicked.connect(self.open_menu)
        opener = QAction(self)
        opener.setShortcut(QKeySequence("F10"))
        opener.triggered.connect(self.open_menu)
        window.addAction(opener)
        layout.addWidget(self.menu_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)

        for sign, tip, slot in (
                ("minus", "Minimieren", window.showMinimized),
                ("max", "Maximieren", self._toggle_max),
                ("x", "Schließen", window.close)):
            button = _WindowButton(sign, tr(tip), closes=sign == "x")
            button.clicked.connect(slot)
            layout.addWidget(button)

    def set_documents(self, strip):
        """Take the document tabs into the row, with space left to grab."""
        self._layout.insertWidget(1, strip, 1000, Qt.AlignmentFlag.AlignBottom)
        self._layout.insertSpacing(2, 60)

    def open_menu(self):
        button = self.menu_button
        button.setDown(True)
        try:
            self.menu.exec(button.mapToGlobal(QPoint(0, button.height() + 4)))
        finally:
            button.setDown(False)

    def _build_menu(self):
        """One menu with the three groups the menu bar had."""
        mb = QMenu(self)

        # Datei
        menu_file = mb.addMenu(tr("Datei"))
        act_open = QAction(tr("Datei öffnen…"), self)
        act_open.setShortcut(QKeySequence("Ctrl+O"))
        act_open.triggered.connect(self._win._open_dialog)
        menu_file.addAction(act_open)
        act_multi = QAction(tr("Mehrere Dateien öffnen…"), self)
        act_multi.triggered.connect(self._win._open_multi_dialog)
        menu_file.addAction(act_multi)
        menu_file.addSeparator()
        # Saving belongs to the document, not to the page manager — it used to
        # live only in that sidebar, so it was unreachable from the normal view
        # even though Strg+S was already wired up there.
        # Resolved when triggered, not now: the title bar is built before
        # MainWindow creates .viewer.
        act_save = QAction(tr("Speichern"), self)
        act_save.setShortcut(QKeySequence("Ctrl+S"))
        act_save.triggered.connect(lambda: self._win.viewer._save_current())
        menu_file.addAction(act_save)
        act_save_as = QAction(tr("Speichern unter…"), self)
        act_save_as.setShortcut(QKeySequence("Ctrl+Shift+S"))
        act_save_as.triggered.connect(lambda: self._win.viewer._save_as_current())
        menu_file.addAction(act_save_as)
        menu_file.addSeparator()
        act_quit = QAction(tr("Beenden"), self)
        act_quit.setShortcut(QKeySequence("Ctrl+Q"))
        act_quit.triggered.connect(self._win.close)
        menu_file.addAction(act_quit)

        # Einstellungen
        menu_settings = mb.addMenu(tr("Einstellungen"))
        act_appear = QAction(tr("Darstellung…"), self)
        act_appear.triggered.connect(self._win._open_appearance)
        menu_settings.addAction(act_appear)
        act_perf = QAction(tr("Leistung…"), self)
        act_perf.setShortcut(QKeySequence("Ctrl+,"))
        act_perf.triggered.connect(self._win._open_performance)
        menu_settings.addAction(act_perf)
        act_prepress = QAction(tr("Druckvorstufe…"), self)
        act_prepress.triggered.connect(self._win._open_prepress)
        menu_settings.addAction(act_prepress)
        act_general = QAction(tr("Allgemein…"), self)
        act_general.triggered.connect(self._win._open_general)
        menu_settings.addAction(act_general)

        # Sprache submenu
        menu_lang = menu_settings.addMenu(tr("Sprache"))
        language_group = QActionGroup(menu_lang)
        language_group.setExclusive(True)
        act_de = QAction(tr("Deutsch"), self)
        act_de.setCheckable(True)
        act_de.setChecked(get_language() == "de")
        act_de.triggered.connect(lambda: self._win._set_language("de"))
        language_group.addAction(act_de)
        menu_lang.addAction(act_de)
        act_en = QAction(tr("English"), self)
        act_en.setCheckable(True)
        act_en.setChecked(get_language() == "en")
        act_en.triggered.connect(lambda: self._win._set_language("en"))
        language_group.addAction(act_en)
        menu_lang.addAction(act_en)

        # Hilfe
        menu_help = mb.addMenu(tr("Hilfe"))
        act_log = QAction(tr("Fehlerprotokoll anzeigen"), self)
        act_log.triggered.connect(self._win._show_log_folder)
        menu_help.addAction(act_log)
        menu_help.addSeparator()
        act_about = QAction(tr("Über Folio"), self)
        act_about.triggered.connect(self._win._show_about)
        menu_help.addAction(act_about)

        # A shortcut only works while something visible owns its action, and a
        # menu is hidden until it is opened.
        for group in mb.actions():
            for action in group.menu().actions():
                if not action.shortcut().isEmpty():
                    self._win.addAction(action)
        return mb

    def _toggle_max(self):
        if self._win.isMaximized():
            self._win.showNormal()
        else:
            self._win.showMaximized()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = e.globalPosition().toPoint() - self._win.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag_pos is not None and e.buttons() == Qt.MouseButton.LeftButton:
            if self._win.isMaximized():
                # Global coordinates include the monitor's offset. Anchor to
                # this window, including on monitors left of the primary one.
                frame = self._win.frameGeometry()
                ratio = max(0., min(1., (e.globalPosition().x() - frame.left())
                                    / max(1, frame.width())))
                self._win.showNormal()
                self._drag_pos = QPoint(int(self._win.width() * ratio), self.height() // 2)
            self._win.move(e.globalPosition().toPoint() - self._drag_pos)
            e.accept()

    def mouseReleaseEvent(self, e):
        self._drag_pos = None

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._toggle_max()
