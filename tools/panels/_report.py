"""What the press check found, and the column that shows it."""
from typing import NamedTuple

from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import (
    QApplication, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from tools._base import make_label
from tools.app_state import AppState
from tools.i18n import tr
from tools.icons import paint_icon
from tools.theme import _TV

# A page with every number of a long document on it would not help anybody. The
# name of the finding steps through all of them.
MOST_CHIPS = 42
_CHIPS_PER_ROW = 7
_SIGNS = {"bad": ("warn", "bad"), "note": ("note", "acc"), "ok": ("tick", "ok")}


class Finding(NamedTuple):
    kind: str               # "bad", "note" or "ok"
    title: str
    detail: str = ""
    pages: tuple = ()       # 1-based


class Report(NamedTuple):
    name: str
    size_kb: int
    page_count: int
    findings: tuple
    active: bool            # whether any check that says something was on

    def of(self, kind):
        return [finding for finding in self.findings if finding.kind == kind]

    def verdict(self):
        bad, notes = self.of("bad"), self.of("note")
        if not self.active:
            return "note", tr("Keine wirksamen Prüfungen ausgewählt."), ""
        checked = tr("1 Seite geprüft") if self.page_count == 1 else tr(
            "{p0} Seiten geprüft").format(p0=self.page_count)
        if notes:
            checked += ", " + (tr("1 Hinweis") if len(notes) == 1
                               else tr("{p0} Hinweise").format(p0=len(notes)))
        if not bad:
            return "ok", tr("Keine Probleme gefunden"), checked
        return "bad", (tr("1 Problem gefunden") if len(bad) == 1
                       else tr("{p0} Probleme gefunden").format(p0=len(bad))), checked

    def lines(self):
        """The same as text, for an e-mail to the customer."""
        _kind, title, checked = self.verdict()
        lines = [f"{self.name}  ({self.size_kb} KB)", ". ".join(filter(None, (title, checked)))]
        for kind, heading in HEADINGS:
            if self.of(kind):
                lines += ["", tr(heading) + ":"]
            for finding in self.of(kind):
                parts = [finding.title, finding.detail]
                if finding.pages:
                    parts.append(tr("Seiten {p0}").format(p0=", ".join(map(str, finding.pages))))
                lines.append("- " + ". ".join(part.rstrip(".:") for part in parts if part))
        return lines


HEADINGS = (("bad", "Probleme"), ("note", "Hinweise"), ("ok", "Bestanden"))


class _Sign(QWidget):
    def __init__(self, kind, size=18):
        super().__init__()
        self._kind = kind
        self.setFixedSize(size, size)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        sign, colour = _SIGNS[self._kind]
        paint_icon(painter, sign, QRectF(self.rect()), _TV[colour])
        painter.end()


class ReportView(QWidget):
    """The findings, each with the pages it is about. A page is a button that
    shows it; it keeps its page when the page manager moves it."""

    def __init__(self):
        super().__init__()
        self.setObjectName("subOption")
        self.report = self._state = self._document = None
        self._chips = []        # (button, uid)
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(8)
        self._body = None

    @staticmethod
    def document_state():
        """What the check has read: the pages on show, and how they are turned."""
        state = AppState.get()
        model = state.page_model
        if model is None:
            return state.current_pdf, (), ()
        return state.current_pdf, tuple(model.order), tuple(
            (model.page_source(uid, state.current_pdf), model.get_rotation(uid))
            for uid in model.order)

    def belongs_here(self):
        return self.report is not None and self._document == AppState.get().current_pdf

    def show_report(self, report, state):
        """`state` is what document_state() said when the check started."""
        self.report, self._state, self._document = report, state, state[0]
        self._chips = []
        if self._body is not None:
            self._body.hide()
            self._body.deleteLater()
        self._body = body = QWidget()
        body.setObjectName("subOption")
        self._column.addWidget(body)
        rows = QVBoxLayout(body)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(8)

        kind, title, checked = report.verdict()
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(_Sign(kind, 24))
        words = QVBoxLayout()
        words.setSpacing(1)
        heading = QLabel(title)
        heading.setObjectName("reportVerdict")
        heading.setWordWrap(True)
        words.addWidget(heading)
        if checked:
            words.addWidget(make_label(checked, dim=True))
        head.addLayout(words, 1)
        rows.addLayout(head)
        self._stale = make_label(tr(
            "Seitdem wurde etwas geändert. Der Bericht kann veraltet sein."), dim=True)
        rows.addWidget(self._stale)

        for kind, heading in HEADINGS:
            findings = report.of(kind)
            if not findings:
                continue
            group = QGroupBox(tr(heading))
            inside = QVBoxLayout(group)
            inside.setContentsMargins(0, inside.contentsMargins().top(), 0, 4)
            inside.setSpacing(11)
            for finding in findings:
                inside.addLayout(self._finding(finding))
            rows.addWidget(group)
        self.copy_button = QPushButton(tr("Bericht kopieren"))
        self.copy_button.setObjectName("secondaryBtn")
        self.copy_button.clicked.connect(
            lambda: QApplication.clipboard().setText("\n".join(report.lines())))
        rows.addWidget(self.copy_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.sync()

    def _finding(self, finding):
        order = self._state[1]
        uids = [order[page - 1] for page in finding.pages if page <= len(order)]
        line = QHBoxLayout()
        line.setSpacing(10)
        line.addWidget(_Sign(finding.kind), 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(3)
        if uids:
            title = QPushButton(finding.title)
            title.setObjectName("findingTitle")
            title.setCursor(Qt.CursorShape.PointingHandCursor)
            title.setToolTip(tr("Nächste betroffene Seite zeigen"))
            title.clicked.connect(lambda: self._show_next(uids))
            words.addWidget(title, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            title = QLabel(finding.title)
            title.setWordWrap(True)
            title.setTextFormat(Qt.TextFormat.PlainText)
            words.addWidget(title)
        if finding.detail:
            detail = make_label(finding.detail, dim=True)
            detail.setTextFormat(Qt.TextFormat.PlainText)
            words.addWidget(detail)
        if uids:
            chips = QGridLayout()
            chips.setContentsMargins(0, 2, 0, 0)
            chips.setSpacing(5)
            for place, uid in enumerate(uids[:MOST_CHIPS]):
                chip = QPushButton()
                chip.setObjectName("pageChip")
                chip.setCheckable(True)
                chip.setFixedSize(QSize(36, 26))
                chip.setCursor(Qt.CursorShape.PointingHandCursor)
                chip.clicked.connect(lambda _=False, uid=uid: self._show(uid))
                chips.addWidget(chip, place // _CHIPS_PER_ROW, place % _CHIPS_PER_ROW)
                self._chips.append((chip, uid))
            chips.setColumnStretch(_CHIPS_PER_ROW, 1)
            words.addLayout(chips)
            if len(uids) > MOST_CHIPS:
                words.addWidget(make_label(tr("und {p0} weitere").format(
                    p0=len(uids) - MOST_CHIPS), dim=True))
        line.addLayout(words, 1)
        return line

    def _order(self):
        model = AppState.get().page_model
        return list(model.order) if model is not None else []

    def _show(self, uid):
        order = self._order()
        if uid in order:
            AppState.get().current_page = order.index(uid)
        self.sync()

    def _show_next(self, uids):
        order = self._order()
        places = sorted(order.index(uid) for uid in uids if uid in order)
        if places:
            here = AppState.get().current_page
            AppState.get().current_page = next(
                (place for place in places if place > here), places[0])

    def sync(self):
        """Numbers, the page on show, and whether the report is still true."""
        if not self.belongs_here():
            return
        order, here = self._order(), AppState.get().current_page
        place = {uid: index for index, uid in enumerate(order)}
        for chip, uid in self._chips:
            index = place.get(uid)
            chip.setEnabled(index is not None)      # its page was deleted
            chip.setChecked(index == here)
            if index is not None:
                chip.setText(str(index + 1))
                chip.setAccessibleName(tr("Seite {p0} zeigen").format(p0=index + 1))
        self._stale.setVisible(self.document_state() != self._state)
