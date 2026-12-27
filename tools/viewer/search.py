"""
"Im Dokument suchen": the field in the toolbar, and the search behind it.

`SearchField` is the magnifier that opens into a field. `DocumentSearch` looks
through the document in front, as the page manager shows it, in a job of its own
and hands what it finds to `SearchMarks`, where every view picks it up.
"""
import logging
import time

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
                             QStyle, QVBoxLayout, QWidget)

from tools.controls import IconButton
from tools.i18n import tr
from tools.jobs import submit
from tools.pdf_access import submit_with_unlocked_sources
from tools.render.document_cache import _stat_key
from tools.render.search import find_on_page, wanted_text
from tools.viewer.model import _positions_to_str
from tools.viewer.search_marks import SearchMarks


class _SearchEdit(QLineEdit):
    step = pyqtSignal(int)
    closed = pyqtSignal()
    focus_changed = pyqtSignal(bool)

    _OWN = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape,
            Qt.Key.Key_Up, Qt.Key.Key_Down)

    def event(self, event):
        # An open tool runs on Enter wherever the focus is. Here it means the
        # next page with a match, as the arrow down does.
        if event.type() == QEvent.Type.ShortcutOverride and event.key() in self._OWN:
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.closed.emit()
        elif event.key() in self._OWN:
            back = (event.key() == Qt.Key.Key_Up or event.key() != Qt.Key.Key_Down
                    and event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self.step.emit(-1 if back else 1)
        else:
            super().keyPressEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focus_changed.emit(True)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.focus_changed.emit(False)


class SearchField(QWidget):
    """Folded it is the magnifier alone. It opens to the left, so that Speichern
    and Drucken stay where they are."""

    opened = pyqtSignal()
    closed = pyqtSignal()
    step = pyqtSignal(int)

    FOLDED, NARROW, WIDE = 34, 250, 340

    def __init__(self):
        super().__init__()
        self.setObjectName("searchField")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(34)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.sign = IconButton("search", tr("Im Dokument suchen  (Strg+F)"))
        self.sign.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sign.clicked.connect(self.opened)
        self.edit = _SearchEdit()
        self.edit.setPlaceholderText(tr("Im Dokument suchen"))
        self.edit.setAccessibleName(tr("Im Dokument suchen"))
        self.edit.setMinimumWidth(30)
        self.count = QLabel()
        self.count.setObjectName("searchCount")
        self.previous = self._button("up", tr("Vorherige Seite mit Treffern  (↑)"))
        self.next = self._button("down", tr("Nächste Seite mit Treffern  (↓)"))
        self.cross = self._button("x", tr("Suche schließen  (Esc)"))
        row.addWidget(self.sign)
        row.addWidget(self.edit, 1)
        self._inside = (self.edit, self.count, self.previous, self.next, self.cross)
        for widget in self._inside[1:]:
            row.addWidget(widget)
        row.addSpacing(3)
        self.previous.clicked.connect(lambda: self.step.emit(-1))
        self.next.clicked.connect(lambda: self.step.emit(1))
        self.cross.clicked.connect(self.closed)
        self.edit.step.connect(self.step)
        self.edit.closed.connect(self.closed)
        self.edit.focus_changed.connect(self._show_focus)
        self._growing = QVariantAnimation(self)
        self._growing.valueChanged.connect(self.setFixedWidth)
        self._growing.finished.connect(self._settle)
        self.is_open = False
        self._settle()
        self.show_count("", None)

    @staticmethod
    def _button(sign, label):
        button = IconButton(sign, label, size=28, sign_size=15)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return button

    def sizeHint(self):
        size = super().sizeHint()
        size.setWidth(self.WIDE if self.is_open else self.FOLDED)
        return size

    def set_open(self, on, room=None):
        """`room`: how much of the toolbar is free beside it, to grow into. Without
        it the field is there at once."""
        if on == self.is_open:
            return
        self.is_open = on
        self._growing.stop()
        self._set_property("open", on)
        for widget in self._inside:
            widget.setVisible(on)
        style = self.style()
        time_ms = style.styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration, None, self)
        if room is None or time_ms <= 0:
            self._settle()
            return
        wide = min(self.WIDE, max(self.NARROW, self.FOLDED + room))
        self._growing.setDuration(180)
        self._growing.setStartValue(self.width())
        self._growing.setEndValue(wide if on else self.FOLDED)
        self._growing.start()

    def _settle(self):
        """Leave the width to the toolbar: a narrow window makes the field smaller."""
        if self.is_open:
            self.setMinimumWidth(self.NARROW)
            self.setMaximumWidth(self.WIDE)
        else:
            self.setFixedWidth(self.FOLDED)
        for widget in self._inside:
            widget.setVisible(self.is_open)
        self.updateGeometry()

    def _show_focus(self, on):
        self._set_property("active", on)

    def _set_property(self, name, value):
        self.setProperty(name, value)
        self.style().unpolish(self)
        self.style().polish(self)

    def show_count(self, text, found, pages=""):
        """`found`: whether there is something to step through; None without a search.
        `pages`: which pages that is, to read under the pointer."""
        self.count.setText(text)
        self.count.setToolTip(pages)
        bad = found is False and bool(text)
        if self.count.property("bad") != bad:
            self.count.setProperty("bad", bad)
            self.count.style().unpolish(self.count)
            self.count.style().polish(self.count)
        for button in (self.previous, self.next):
            button.setEnabled(bool(found))


class ScanHint(QFrame):
    """Below the field, when nothing was found and some pages cannot be read."""

    recognise = pyqtSignal()
    WIDTH = 320

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("searchHint")
        self.setFixedWidth(self.WIDTH)
        column = QVBoxLayout(self)
        column.setContentsMargins(14, 12, 14, 12)
        column.setSpacing(10)
        self.text = QLabel()
        self.text.setWordWrap(True)
        column.addWidget(self.text)
        self.button = QPushButton(tr("Texterkennung öffnen"))
        self.button.setObjectName("secondaryBtn")
        self.button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.button.clicked.connect(self.recognise)
        column.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeft)
        self.hide()

    def say(self, positions, total):
        count = len(positions)
        if count == 1:
            text = tr("Seite {p0} enthält keinen lesbaren Text, vielleicht ein Scan. "
                      "Dort kann die Suche nichts finden.").format(p0=positions[0] + 1)
        elif count == total:
            text = tr("Dieses Dokument enthält keinen lesbaren Text, vielleicht Scans. "
                      "Dort kann die Suche nichts finden.")
        elif count > 12:
            text = tr("{p0} Seiten enthalten keinen lesbaren Text, vielleicht Scans. "
                      "Dort kann die Suche nichts finden.").format(p0=count)
        else:
            text = tr("Seiten {p0} enthalten keinen lesbaren Text, vielleicht Scans. "
                      "Dort kann die Suche nichts finden.").format(
                          p0=_positions_to_str([position + 1 for position in positions]))
        self.text.setText(text)
        # A wrapping label asks for the height of a much narrower one.
        self.text.setFixedHeight(self.text.heightForWidth(self.WIDTH - 30))
        self.adjustSize()


def _look_through(job, sources, order, wanted):
    """Report what is found page by page, in batches: a long document shows its
    first places long before the last page has been read."""
    batch, sent = [], time.monotonic()
    for position in order:
        if job.cancelled:
            return
        try:
            places, unreadable = find_on_page(*sources[position], wanted)
        except Exception:
            # The page view says what is wrong with such a page.
            logging.debug("search: page %s could not be read", position, exc_info=True)
            places, unreadable = [], False
        batch.append((position, places, unreadable))
        if time.monotonic() - sent > .08:
            job.emit_data(batch)
            batch, sent = [], time.monotonic()
    job.emit_data(batch)


class DocumentSearch(QObject):
    """The search in the document in front. `host` answers what that is:

    search_target()      (model, path of its file), or None
    search_position()    the position of the page one is looking at
    show_found(position, boxes)   go there; boxes None is the page alone
    """

    def __init__(self, host, field):
        super().__init__(host)
        self.host, self.field = host, field
        self.marks = SearchMarks.get()
        self.start = 0              # where the search began, or was led to last
        self._job = None
        self._run = 0
        self._running = False
        self._leading = False       # the search that is running leads to what it finds
        self._forget()
        self._typing = QTimer(self, singleShot=True, interval=120,
                              timeout=lambda: self.search(go=True))
        field.edit.textEdited.connect(self._typing.start)
        field.edit.focus_changed.connect(self._focus_changed)

    def _forget(self):
        self._key = None
        self._model = None
        self._sources = ()
        self._found = {}            # position -> places
        self._pages = []            # the positions with a match, in their order
        self._unread = []
        self.current = None         # (position, number of the place on it)

    # ── running it ───────────────────────────────────────────────────────────

    def _target(self):
        target = self.host.search_target()
        if target is None:
            return None, ()
        model, path = target
        return model, tuple((*model.page_source(uid, path), model.get_rotation(uid))
                            for uid in model.order)

    def _document_key(self, model, sources):
        # The files as they are now: a text that was changed is a new one.
        files = {path: _stat_key(path) for path in {source[0] for source in sources}}
        return id(model), sources, tuple(files.items())

    def search(self, *, go):
        """Look for what is in the field. `go` leads to the first place found."""
        self._typing.stop()
        self._stop()
        model, sources = self._target()
        wanted = wanted_text(self.field.edit.text()) if self.field.is_open else ""
        same = model is self._model
        before = self.current if same and not go else None
        self._forget()
        self._model, self._sources = model, sources
        self._key = self._document_key(model, sources) if model is not None else None
        if model is None or not wanted or not sources:
            self._show()
            return
        first = min(self.start, len(sources) - 1)
        order = [*range(first, len(sources)), *range(first)]
        self._run += 1
        run, self._running, self._leading = self._run, True, go

        def alive():
            return not sip.isdeleted(self) and run == self._run

        def found(batch):
            if not alive():
                return
            for position, places, unreadable in batch:
                if places:
                    self._found[position] = places
                if unreadable:
                    self._unread.append(position)
            self._pages = sorted(self._found)
            led = self._leading and self.current is None
            if before is not None and before[0] in self._found:
                self.current = before[0], 0
            elif self.current is None and self._pages:
                # The pages come in this order, so this is the next one from here.
                self.current = next((page for page in self._pages if page >= first),
                                    self._pages[0]), 0
            self._show()
            if led and self.current is not None:
                self._leading = False
                self._go()

        def finished():
            if not alive():
                return
            self._running, self._job = False, None
            if go and not self._pages:
                self.host.show_found(first, None)
            self._show()

        self._show()
        self._job = submit_with_unlocked_sources(
            submit, lambda job: _look_through(job, sources, order, wanted),
            {source[0] for source in sources}, owner=self.host, name="search",
            on_data=found, on_finished=finished)

    def _stop(self):
        self._run += 1
        self._running = False
        if self._job is not None:
            self._job.cancel()
            self._job = None

    def document_changed(self):
        """Pages were moved, turned, edited, or another document is in front."""
        if (not self.field.is_open or not self.field.edit.text()
                or self._typing.isActive()):    # about to be searched anyway
            return
        model, sources = self._target()
        if model is None:
            if self._model is not None:
                self.search(go=False)
            return
        if self._document_key(model, sources) != self._key:
            if model is not self._model:
                self.start = self.host.search_position()
            # What was typed has not led anywhere yet: it still has to.
            self.search(go=self._leading and self._running)

    # ── using it ─────────────────────────────────────────────────────────────

    def open(self, room=None):
        if not self.field.is_open:
            self.field.set_open(True, room)
            self.start = self.host.search_position()
            if self.field.edit.text():
                self.search(go=True)
        self.field.edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.field.edit.selectAll()

    def close(self, room=None):
        if self.field.is_open:
            self._typing.stop()
            self._stop()
            self._forget()
            self.field.set_open(False, room)
            self._show()

    def step(self, direction):
        """To the next page with a match, not to the next match: all of a page are
        marked at once, and a word that is on it twenty times held one up there."""
        if self._typing.isActive():         # Enter before the typing has settled
            self.search(go=True)
            return
        if not self._pages:
            return
        index = self._pages.index(self.current[0])
        self.current = self._pages[(index + direction) % len(self._pages)], 0
        self._show()
        self._go()

    def _go(self):
        position, number = self.current
        self.start = position
        self.host.show_found(position, self._found[position][number])

    def _focus_changed(self, on):
        # An empty field folds up by itself. One with text shows what is marked.
        if not on and self.field.is_open and not self.field.edit.text():
            QTimer.singleShot(0, self._fold_if_left)

    def _fold_if_left(self):
        if not sip.isdeleted(self) and not self.field.edit.hasFocus() and not self.field.edit.text():
            self.close(room=0)

    def _show(self):
        total = len(self._pages)
        if self._model is None or not wanted_text(self.field.edit.text()):
            self.field.show_count("", None)
        elif total:
            text = tr("{p0} von {p1} Seiten") if total > 1 else tr("{p0} von {p1} Seite")
            self.field.show_count(
                text.format(p0=self._pages.index(self.current[0]) + 1, p1=total), True,
                tr("Treffer auf Seite {p0}").format(
                    p0=_positions_to_str([position + 1 for position in self._pages])))
        else:
            self.field.show_count("" if self._running else tr("Kein Treffer"), False)
        if self._found:
            self.marks.show(self._model, self._sources, dict(self._found), self.current)
        else:
            self.marks.clear()
        missed = (sorted(self._unread) if self._model is not None and not total
                  and not self._running else [])
        self.host.show_scan_hint(missed, len(self._sources))
