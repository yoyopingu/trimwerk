"""
What a tool has to say about its result, above the pages of the result's tab.

A result opens in a tab of its own, and the column of the tool that made it goes
out of sight with everything it said: that a signature is no longer valid, or that
a page stayed in colour. With a warning the strip stays until it is closed; without
one it goes by itself.
"""
from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                             QVBoxLayout, QWidget)

from tools.controls import IconButton
from tools.i18n import tr
from tools.message_line import Sign

_GOES_AFTER = 8000
# It may take this much of the height of its view, and scrolls beyond that.
_MOST_HEIGHT = .4


class ResultStrip(QScrollArea):
    """`notes` are (text, pages): first what was done, then one warning each.

    `pages` are what "Zeigen" calls `show` with, one after the other. `show`
    returns False for a page that is no longer there.
    """

    def __init__(self, show):
        super().__init__()
        self._show_page = show
        self.setObjectName("resultStrip")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def say(self, notes):
        rows = QWidget()
        rows.setObjectName("resultRows")
        column = QVBoxLayout(rows)
        column.setContentsMargins(18, 6, 10, 6)
        column.setSpacing(0)
        for number, (text, pages) in enumerate(notes):
            row = QHBoxLayout()
            row.setSpacing(10)
            sign = Sign()
            sign.set_kind("warn" if number else "ok")
            row.addWidget(sign)
            label = QLabel(text)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setMinimumHeight(30)
            row.addWidget(label, 0 if pages else 1)
            if pages:
                # The label is as wide as its text here, so that the button
                # stands right behind it.
                label.setMinimumWidth(min(620, label.fontMetrics().horizontalAdvance(text) + 4))
                button = QPushButton(tr("Zeigen"))
                button.setObjectName("linkBtn")
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(lambda _on, left=list(pages): self._next(left))
                row.addWidget(button)
                row.addStretch(1)
            if not number:
                close = IconButton("x", tr("Meldung schließen"), size=28, sign_size=14)
                close.clicked.connect(self.hide)
                row.addWidget(close)
            column.addLayout(row)
        self.setWidget(rows)
        rows.installEventFilter(self)
        self.show()
        self._fit()
        if len(notes) == 1:
            self._timer.start(_GOES_AFTER)

    def _next(self, pages):
        """The first page goes to the end, for the next click."""
        for _page in range(len(pages)):
            pages.append(pages.pop(0))
            if self._show_page(pages[-1]) is not False:
                return

    def eventFilter(self, watched, event):
        # The font of the stylesheet arrives after the first measuring.
        if event.type() == QEvent.Type.LayoutRequest:
            self._fit()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        rows = self.widget()
        if rows is None:
            return
        # Sized here and not by the scroll area, which goes by the height the text
        # needs in the narrowest column and pushed the second line out of sight.
        needed = rows.layout().totalHeightForWidth(self.width())
        rows.resize(self.width(), needed)
        needed += 1                     # the line below
        room = self.parentWidget().height() if self.parentWidget() else 0
        self.setFixedHeight(min(needed, max(44, int(room * _MOST_HEIGHT))))
