"""
The page area of a document that cannot be shown, or not yet.

It is being converted, needs a password, is damaged or is not there. It used to
be a window in front of everything, after which nothing was left of the file;
now it is a tab, so the others go on being usable and trying again is a click.

This is only the view. What the buttons do is up to `PageViewerPanel`.
"""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton,
                             QVBoxLayout, QWidget)

from tools.i18n import tr
from tools.icons import icon
from tools.message_line import show_details

WIDTH = 460


class WaitingTab(QWidget):
    close_requested = pyqtSignal()
    retry_requested = pyqtSignal()
    search_requested = pyqtSignal()
    password_given = pyqtSignal(str)

    def __init__(self, path, name, parent=None):
        super().__init__(parent)
        self.setObjectName("waitingTab")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.path = path
        self.remember = False           # reopen it at the next start, once it is open
        self.state = ""
        column = QVBoxLayout(self)
        column.addStretch(2)
        self._sign = QLabel()
        self._heading = QLabel()
        self._heading.setObjectName("startTitle")
        self._name = QLabel(name)
        self._name.setObjectName("dimLabel")
        self._text = QLabel()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText(tr("Passwort"))
        self.password.setAccessibleName(tr("Passwort"))
        self.password.setFixedWidth(260)
        self.password.returnPressed.connect(self._give_password)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedSize(260, 6)
        self._note = QLabel()           # what became of the last attempt
        self._note.setObjectName("waitingNote")
        for widget in (self._sign, self._heading, self._name, self._text, self.password,
                       self.bar, self._note):
            if isinstance(widget, QLabel):
                widget.setTextFormat(Qt.TextFormat.PlainText)
                widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if widget is self._text or widget is self._note:
                widget.setWordWrap(True)
                widget.setFixedWidth(WIDTH)
            column.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
            column.addSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch()
        self.buttons = {}
        for key, label, slot in (
                ("details", tr("Details"), lambda: show_details(self, self._details)),
                ("close", tr("Tab schließen"), self.close_requested.emit),
                ("stop", tr("Abbrechen"), self.close_requested.emit),
                ("search", tr("Datei suchen …"), self.search_requested.emit),
                ("retry", tr("Erneut versuchen"), self.retry_requested.emit),
                ("unlock", tr("Öffnen"), self._give_password)):
            button = QPushButton(label)
            button.clicked.connect(lambda _=False, slot=slot: slot())
            row.addWidget(button)
            self.buttons[key] = button
        row.addStretch()
        column.addLayout(row)
        column.addStretch(3)

    def _give_password(self):
        if self.state == "locked":
            self.password_given.emit(self.password.text())

    def _show(self, state, sign, colour, heading, text, buttons, note="", details=""):
        """`buttons` from left to right; the last one is the filled one."""
        again = self.state == state
        self.state = state
        self._details = details
        self._sign.setVisible(bool(sign))
        if sign:
            self._sign.setPixmap(icon(sign, colour).pixmap(40, 40))
        self._heading.setText(heading)
        self._text.setText(text)
        self._text.setVisible(bool(text))
        # A wrapping label in the middle of a layout is given one line and cuts
        # the rest off.
        self._text.setFixedHeight(self._text.heightForWidth(WIDTH))
        self._note.setText(note)
        self.password.setVisible(state == "locked")
        self.bar.setVisible(state == "loading")
        for key, button in self.buttons.items():
            button.setVisible(key in buttons)
            filled = key == buttons[-1] and state != "loading"
            button.setObjectName("actionBtn" if filled else "secondaryBtn")
            button.style().unpolish(button)
            button.style().polish(button)
        if not again:
            self.password.clear()
        self.buttons[buttons[-1]].setFocus()

    def loading(self, text=""):
        self._show("loading", "", "", tr("Wird umgewandelt …"), text, ("stop",))

    def locked(self, wrong=False):
        self._show("locked", "lock", "mid", tr("Passwort erforderlich"),
                   tr("Trimwerk braucht es nur zum Öffnen und speichert es nicht."),
                   ("close", "unlock"), tr("Das Passwort stimmt nicht.") if wrong else "")
        self.password.setFocus()
        self.password.selectAll()

    def damaged(self, error):
        self._show("damaged", "warn", "bad", tr("Die Datei lässt sich nicht öffnen"),
                   tr("Sie ist beschädigt oder kein gültiges PDF. Am besten die Datei noch "
                      "einmal schicken lassen."), ("details", "close"), details=str(error))

    def not_converted(self, reason):
        self._show("not converted", "warn", "bad", tr("Die Datei ließ sich nicht umwandeln"),
                   next(iter(reason.strip().splitlines()), ""),
                   ("details", "close", "retry"), details=reason)

    def missing(self, again=False):
        self._show("missing", "warn", "bad", tr("Datei nicht gefunden"),
                   tr("Sie wurde verschoben, umbenannt oder gelöscht, oder das Laufwerk ist "
                      "nicht verbunden."), ("close", "search", "retry"),
                   tr("Immer noch nicht gefunden.") if again else "")
