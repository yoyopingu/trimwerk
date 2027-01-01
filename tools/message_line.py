"""
What a tool has to say, in one line above its button.

There used to be a text box there that said "Log..." until something happened.
The line is only there when there is something to say: what is being done, what
came of it, or why it did not work. The last message counts; everything said in
the run, a traceback included, is behind "Details".
"""
from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QPainter, QPen, QColor
from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QPlainTextEdit,
                             QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from tools.controls import IconButton
from tools.i18n import tr
from tools.icons import paint_icon
from tools.shell.crash_report import open_log_folder
from tools.theme import _TV

# A message longer than this would push the options out of the column.
MAX_CHARS, MAX_LINES = 260, 5

_SIGNS = {"ok": ("tick", "ok"), "bad": ("warn", "bad"), "info": ("note", "info"),
          "ask": ("note", "acc"), "warn": ("warn", "info")}


def show_details(parent, text, title=None):
    """The full text of a message, to read and to copy."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title or tr("Technische Details"))
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 20, 20, 20)
    layout.setSpacing(14)
    box = QPlainTextEdit(text)
    box.setReadOnly(True)
    layout.addWidget(box)
    row = QHBoxLayout()
    folder = QPushButton(tr("Protokollordner öffnen"))
    folder.setObjectName("quietBtn")
    folder.clicked.connect(lambda: open_log_folder(dialog))
    row.addWidget(folder)
    row.addStretch()
    copy = QPushButton(tr("Kopieren"))
    copy.setObjectName("secondaryBtn")
    copy.clicked.connect(lambda: QApplication.clipboard().setText(text))
    close = QPushButton(tr("Schließen"))
    close.setObjectName("actionBtn")
    close.clicked.connect(dialog.accept)
    close.setDefault(True)
    row.addWidget(copy)
    row.addWidget(close)
    layout.addLayout(row)
    dialog.resize(640, 380)
    try:
        dialog.exec()
    finally:
        dialog.deleteLater()


class Sign(QWidget):
    """The sign in front of the text; it turns while something is running."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(18, 24)
        self._kind, self._turn = "info", 0
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._advance)

    def set_kind(self, kind):
        self._kind = kind
        self._run()
        self.update()

    def _run(self):
        if self._kind == "busy" and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._run()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._run()

    def _advance(self):
        self._turn = (self._turn - 24) % 360
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        if self._kind != "busy":
            sign, colour = _SIGNS[self._kind]
            paint_icon(painter, sign, QRectF(0, 3, 18, 18), _TV[colour])
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ring = QRectF(2.5, 5.5, 13, 13)
        painter.setPen(QPen(QColor(_TV["edge"]), 2))
        painter.drawEllipse(ring)
        painter.setPen(QPen(QColor(_TV["acc"]), 2))
        painter.drawArc(ring, self._turn * 16, 90 * 16)


class MessageLine(QWidget):
    """`log()` and `clear_log()` are what tools and plugins call."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("messageLine")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._said = []
        self._running = False
        self._diagnostic = ""
        # What a plain message means: a note, or the good end of a run.
        self.good = "info"

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 6, 8)
        row.setSpacing(8)
        self._sign = Sign()
        row.addWidget(self._sign, 0, Qt.AlignmentFlag.AlignTop)
        self._label = QLabel()
        self._label.setObjectName("messageText")
        self._label.setWordWrap(True)
        self._label.setTextFormat(Qt.TextFormat.PlainText)
        self._label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._label.setMinimumWidth(40)
        self._label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self._label, 1, Qt.AlignmentFlag.AlignTop)
        self._details = QPushButton(tr("Details"))
        self._details.setObjectName("quietBtn")
        self._details.clicked.connect(
            lambda: show_details(self.window(), self.toPlainText()))
        row.addWidget(self._details, 0, Qt.AlignmentFlag.AlignTop)
        self._close = IconButton("x", tr("Meldung schließen"), size=24, sign_size=13)
        self._close.clicked.connect(self.clear_log)
        row.addWidget(self._close, 0, Qt.AlignmentFlag.AlignTop)
        self.hide()

    def add_button(self, button):
        """A button that belongs to the running work, before the cross."""
        self.layout().insertWidget(self.layout().indexOf(self._close), button,
                                   0, Qt.AlignmentFlag.AlignTop)

    def set_running(self, text):
        """Work has started (`text` says which) or ended (None)."""
        self._running = text is not None
        self._close.setVisible(not self._running)
        if self._running:
            self._show(text, "busy")
        elif self._said:
            self._show(*self._said[-1])
        else:
            self.hide()

    def show_problem(self, message, details):
        """Keep even a short diagnostic accessible without crowding the page."""
        self.clear_log()
        self._diagnostic = str(details)
        self.log(message, error=True)

    def log(self, msg, error=False):
        text = str(msg).strip()
        if not text:
            return
        kind = "bad" if error else "busy" if self._running else self.good
        self._said.append((text, "info" if kind == "busy" else kind))
        # A traceback belongs to the message before it.
        if error and text.startswith("Traceback") and len(self._said) > 1:
            self._said[-1], self._said[-2] = self._said[-2], self._said[-1]
        else:
            self._show(text, kind)
        self._details.setVisible(self._needs_details())

    def _show(self, text, kind):
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        short = "\n".join(lines[:MAX_LINES])
        if len(short) > MAX_CHARS:
            short = short[:MAX_CHARS].rstrip()
        cut = len(short) < len("\n".join(lines))
        self._label.setText(short + (" …" if cut else ""))
        self._cut = cut
        self._sign.set_kind(kind)
        self._details.setVisible(self._needs_details())
        self.show()
        self._fit()

    def _needs_details(self):
        return self._cut or bool(self._diagnostic) or any(
            text.startswith("Traceback") for text, _kind in self._said)

    def clear_log(self):
        self._diagnostic = ""
        self._said.clear()
        if not self._running:
            self.hide()

    def toPlainText(self):
        messages = [text for text, _kind in self._said]
        if self._diagnostic:
            messages.append(self._diagnostic)
        return "\n".join(messages)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        # A wrapping label asks for the height its text needs in a much
        # narrower column, which left half the message line empty.
        self.layout().activate()
        self._label.setFixedHeight(
            max(24, self._label.heightForWidth(self._label.width())))
