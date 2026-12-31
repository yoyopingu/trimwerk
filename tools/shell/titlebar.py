"""
The frameless window's border: the main menu, the document tabs, free space to
move the window by, and the window buttons.
"""
import os

from PyQt6.QtWidgets import QApplication, QWidget, QHBoxLayout, QMenu
from PyQt6.QtCore import Qt, QPoint
from PyQt6.QtGui import QGuiApplication, QKeySequence, QAction
from tools.controls import IconButton
from tools.i18n import key_text, tr
from tools.shell.settings import AppSettings
from tools.shell.shortcut_list import show_shortcuts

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


class TitleBar(QWidget):
    """Custom title row: main menu, tabs, drag area, window controls."""

    def __init__(self, window: "MainWindow", parent=None):
        super().__init__(parent)
        self._win = window
        self._drag_pos = None
        self._press = None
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
            if sign == "max":
                self.max_button = button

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
        self.recent_menu = menu_file.addMenu(tr("Zuletzt geöffnet"))
        self.recent_menu.aboutToShow.connect(self._fill_recent)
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
        act_full = QAction(tr("Vollbild"), self)
        act_full.setShortcut(QKeySequence("F11"))
        act_full.triggered.connect(self._win.toggle_full_screen)
        menu_file.addAction(act_full)
        act_quit = QAction(tr("Beenden"), self)
        act_quit.setShortcut(QKeySequence("Ctrl+Q"))
        act_quit.triggered.connect(self._win.close)
        menu_file.addAction(act_quit)

        # Einstellungen
        menu_settings = mb.addMenu(tr("Einstellungen"))
        for section, label in (("look", tr("Darstellung…")),
                               ("display", tr("Seitenanzeige…")), ("performance", tr("Leistung…")),
                               ("prepress", tr("Druckvorstufe…")), ("paper", tr("Papierformate…")),
                               ("general", tr("Allgemein…")), (None, ""),
                               ("general", tr("Sprache…"))):
            if section is None:
                menu_settings.addSeparator()
                continue
            action = QAction(label, self)
            action.triggered.connect(
                lambda _=False, section=section: self._win.open_settings(section))
            menu_settings.addAction(action)
        menu_settings.actions()[0].setShortcut(QKeySequence("Ctrl+,"))

        # Hilfe
        menu_help = mb.addMenu(tr("Hilfe"))
        act_keys = QAction(tr("Tastenkürzel"), self)
        act_keys.setShortcut(QKeySequence("F1"))
        act_keys.triggered.connect(lambda: show_shortcuts(self._win))
        menu_help.addAction(act_keys)
        act_log = QAction(tr("Fehlerprotokoll anzeigen"), self)
        act_log.triggered.connect(self._win._show_log_folder)
        menu_help.addAction(act_log)
        menu_help.addSeparator()
        act_about = QAction(tr("Über Trimwerk"), self)
        act_about.triggered.connect(self._win._show_about)
        menu_help.addAction(act_about)

        # A shortcut only works while something visible owns its action, and a
        # menu is hidden until it is opened.
        for group in mb.actions():
            for action in group.menu().actions():
                if not action.shortcut().isEmpty():
                    self._win.addAction(action)
                    # After a tab the menu shows this in place of Qt's "Ctrl".
                    action.setText(f"{action.text()}\t{key_text(action.shortcut().toString())}")
        return mb

    def _fill_recent(self):
        """Built when opened: files come and go between two looks."""
        menu = self.recent_menu
        menu.clear()
        paths = AppSettings.get().recent_files()
        for path in paths:
            # A single & would underline a letter instead of showing.
            action = menu.addAction(os.path.basename(path).replace("&", "&&"))
            action.setToolTip(path)
            action.triggered.connect(
                lambda _=False, path=path: self._win.open_paths([path]))
        menu.setToolTipsVisible(True)
        if paths:
            menu.addSeparator()
            menu.addAction(tr("Liste leeren")).triggered.connect(
                lambda _=False: AppSettings.get().clear_recent_files())
        else:
            menu.addAction(tr("Keine Dateien")).setEnabled(False)

    def show_window_state(self):
        """The middle button says what it will do now."""
        back = self._win.isMaximized() or self._win.isFullScreen()
        label = tr("Wiederherstellen") if back else tr("Maximieren")
        self.max_button.set_sign("restore" if back else "max", label)

    def _toggle_max(self):
        if self._win.isFullScreen():
            self._win.toggle_full_screen()
        elif self._win.isMaximized():
            self._win.showNormal()
        else:
            self._win.showMaximized()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.globalPosition().toPoint()
            self._drag_pos = self._press - self._win.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag_pos is not None and e.buttons() == Qt.MouseButton.LeftButton:
            if getattr(self._win, "isFullScreen", bool)():
                return
            # A double click may shake a little; that is not a drag yet.
            if (self._press is not None and
                    (e.globalPosition().toPoint() - self._press).manhattanLength()
                    < QApplication.startDragDistance()):
                return
            # Wayland gives a maximized window its old size back by itself.
            wayland = QGuiApplication.platformName().startswith("wayland")
            if self._win.isMaximized() and not wayland:
                # Global coordinates include the monitor's offset. Anchor to
                # this window, including on monitors left of the primary one.
                frame = self._win.frameGeometry()
                ratio = max(0., min(1., (e.globalPosition().x() - frame.left())
                                    / max(1, frame.width())))
                self._win.showNormal()
                self._drag_pos = QPoint(int(self._win.width() * ratio), self.height() // 2)
            # The window system moves it: Wayland lets no program place its
            # own window, so move() did nothing there.
            handle = self._win.windowHandle()
            if handle is not None and handle.startSystemMove():
                # It keeps the mouse from here on; no release arrives.
                self._drag_pos = None
            else:
                self._win.move(e.globalPosition().toPoint() - self._drag_pos)
            e.accept()

    def mouseReleaseEvent(self, e):
        self._drag_pos = None

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._toggle_max()
