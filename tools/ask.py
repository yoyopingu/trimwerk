"""
The small window that asks something.

Only for what has to be decided. What a tool or a view has to say stands in its
message line (`tools/message_line.py`).
"""
import errno
import logging

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from tools.i18n import tr
from tools.message_line import Sign, show_details


class Question(QDialog):
    def __init__(self, parent, heading, text, answers, *, bad=False, details="", remember=None):
        super().__init__(parent)
        self.setWindowTitle("Trimwerk")
        self.setObjectName("question")
        self.answer = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 18)
        layout.setSpacing(18)
        top = QHBoxLayout()
        top.setSpacing(14)
        sign = Sign()
        sign.set_kind("bad" if bad else "ask")
        top.addWidget(sign, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(6)
        for name, content in (("questionHeading", heading), ("questionText", text)):
            label = QLabel(content)
            label.setObjectName(name)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setMinimumWidth(360)
            words.addWidget(label)
        if remember:
            self.remember = QCheckBox(tr("Nicht mehr fragen"))
            words.addWidget(self.remember)
        top.addLayout(words, 1)
        layout.addLayout(top)

        row = QHBoxLayout()
        row.setSpacing(8)
        if details:
            more = QPushButton(tr("Details"))
            more.setObjectName("quietBtn")
            more.setAutoDefault(False)
            more.clicked.connect(lambda: show_details(self, details))
            row.addWidget(more)
        # Three answers: the one that loses something stands apart at the left.
        apart = len(answers) > 2
        if not apart:
            row.addStretch()
        self.buttons = {}
        for place, (key, label) in enumerate(answers):
            button = QPushButton(label)
            last = place == len(answers) - 1
            button.setObjectName("actionBtn" if last else "secondaryBtn")
            button.setAutoDefault(last)
            button.setDefault(last)
            button.clicked.connect(lambda _=False, key=key: self._take(key))
            row.addWidget(button)
            self.buttons[key] = button
            if apart and place == 0:
                row.addStretch()
        layout.addLayout(row)
        self.buttons[answers[-1][0]].setFocus()

    def _take(self, key):
        self.answer = key
        self.accept()


def ask(parent, heading, text, answers, *, bad=False, details="", remember=None):
    """The key of the answer picked, or "" if the window was closed with Esc.

    `answers` is [(key, label), …]. The last one is the filled button that Enter
    presses. Give "" as the key of the one that changes nothing.
    """
    question = Question(parent, heading, text, answers, bad=bad, details=details, remember=remember)
    try:
        question.exec()
        if question.answer and remember and question.remember.isChecked():
            remember(question.answer)
        return question.answer
    finally:
        question.deleteLater()


def file_problem(parent, heading, error, advice=""):
    """Keep the original diagnostic available even for a translated OS error."""
    text = plain_reason(error)
    if advice:
        text += " " + advice
    ask(parent, heading, text, [("", tr("Schließen"))], bad=True,
        details=f"{type(error).__name__}: {error}")


def plain_reason(error):
    """Why a file could not be written, for somebody who does not read errno."""
    number = getattr(error, "errno", None)
    if number in (errno.EACCES, errno.EPERM, errno.EROFS):
        return tr("Die Datei oder ihr Ordner ist schreibgeschützt.")
    if number in (errno.ENOSPC, errno.EDQUOT):
        return tr("Auf dem Laufwerk ist kein Platz mehr.")
    if number == errno.ENOENT:
        return tr("Der Ordner ist nicht mehr da, oder das Laufwerk ist nicht verbunden.")
    logging.debug("no plain words for %r", error)
    return str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
