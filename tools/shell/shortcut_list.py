"""
The keys of the application at a glance (F1).

The keys themselves are handled where they work: `tools/viewer/panel.py`,
`SinglePageView.command_key`, `tools/viewer/shortcuts.py`, `text_frame.py` and
the menu in `titlebar.py`. A new one is added to this list as well.
"""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                             QScrollArea, QVBoxLayout, QWidget)

from tools.i18n import key_text, tr


def shortcut_groups():
    """[(heading, [(keys, what they do), …]), …]"""
    return [
        (tr("Überall"), [
            ("Ctrl+O", tr("Datei öffnen")),
            ("Ctrl+S", tr("Speichern")),
            ("Ctrl+Shift+S", tr("Speichern unter…")),
            ("Ctrl+P", tr("Drucken")),
            ("Ctrl+Z  /  Ctrl+Y", tr("Rückgängig") + " / " + tr("Wiederholen")),
            ("Ctrl+F", tr("Im Dokument suchen")),
            ("F3  /  Shift+F3", tr("Nächste / vorherige Seite mit Treffern")),
            ("Ctrl+W", tr("Dokument schließen")),
            ("Ctrl+Tab  /  Ctrl+Shift+Tab", tr("Nächstes / vorheriges Dokument")),
            ("Ctrl+,", tr("Einstellungen")),
            ("F10", tr("Hauptmenü")),
            ("F11", tr("Vollbild")),
            ("F1", tr("Tastenkürzel")),
            ("Ctrl+Q", tr("Beenden")),
        ]),
        (tr("Ansicht"), [
            ("F5", tr("Vorschau")),
            ("F6", tr("Seiten verwalten")),
            ("F7", tr("Layout")),
            ("Esc", tr("Zurück zur Vorschau, Abbrechen")),
            ("Ctrl++  /  Ctrl+-", tr("Vergrößern / verkleinern")),
            ("Ctrl+0", tr("Ganze Seite")),
            ("Ctrl+1", tr("Originalgröße")),
            ("Ctrl+2", tr("Seitenbreite")),
        ]),
        (tr("Vorschau und Layout"), [
            ("↑ ↓  PgUp  PgDn  Space", tr("Weiterrollen, am Ende zur nächsten Seite")),
            ("← →", tr("Seite für Seite, auf breiten Seiten seitwärts")),
            ("Home  /  End", tr("Erste / letzte Seite")),
            ("Ctrl+G", tr("Gehe zu Seite …")),
            ("F4", tr("Lesezeichen")),
            ("Alt+←  /  Alt+→", tr("Nach einem Verweis zurück / wieder vor")),
            ("Ctrl+R", tr("Lineale")),
            ("Enter", tr("Offenes Werkzeug ausführen")),
        ]),
        (tr("Seiten verwalten und Dateien öffnen"), [
            ("← → ↑ ↓", tr("Auswahl bewegen")),
            ("Shift+← → ↑ ↓", tr("Auswahl erweitern")),
            ("Ctrl+A  /  Ctrl+D", tr("Alles auswählen / Auswahl aufheben")),
            ("Ctrl+C  /  Ctrl+X  /  Ctrl+V",
             " / ".join((tr("Kopieren"), tr("Ausschneiden"), tr("Einfügen")))),
            ("Del", tr("Löschen")),
            ("Ctrl+R  /  Ctrl+Shift+R", tr("Seiten rechts / links herum drehen")),
        ]),
        (tr("Text bearbeiten"), [
            ("Ctrl+B  /  Ctrl+I  /  Ctrl+U", tr("Fett / kursiv / unterstrichen")),
            ("Ctrl+Enter", tr("Änderung übernehmen")),
            ("← → ↑ ↓", tr("Verschieben, mit Umschalt in großen Schritten")),
        ]),
    ]


class ShortcutList(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Tastenkürzel"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(14)
        content = QWidget()
        content.setObjectName("shortcutList")
        content.setStyleSheet("QWidget#shortcutList{background:transparent;}")
        grid = QGridLayout(content)
        grid.setContentsMargins(0, 0, 12, 0)
        grid.setHorizontalSpacing(28)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        line = 0
        for heading, keys in shortcut_groups():
            title = QLabel(heading)
            title.setObjectName("questionHeading")
            if line:
                grid.setRowMinimumHeight(line, 12)
                line += 1
            grid.addWidget(title, line, 0, 1, 2)
            for combination, meaning in keys:
                line += 1
                grid.addWidget(QLabel(key_text(combination)), line, 0)
                grid.addWidget(QLabel(meaning), line, 1)
            line += 1
        area = QScrollArea()
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidgetResizable(True)
        area.setWidget(content)
        area.viewport().setAutoFillBackground(False)
        area.setMinimumWidth(content.sizeHint().width() + 24)
        layout.addWidget(area, 1)
        row = QHBoxLayout()
        row.addStretch()
        close = QPushButton(tr("Schließen"))
        close.setObjectName("actionBtn")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        row.addWidget(close)
        layout.addLayout(row)
        room = parent.height() if parent is not None else 720
        self.resize(self.sizeHint().width(), max(360, min(760, room - 60)))
        area.setFocus()


def show_shortcuts(parent):
    dialog = ShortcutList(parent)
    try:
        dialog.exec()
    finally:
        dialog.deleteLater()
