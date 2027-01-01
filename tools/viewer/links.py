"""
Following the links of a SinglePageView, and the way back.

The canvas draws nothing for them: it asks `on_screen()` where they are, and
shows a hand over them. Reading them needs pdfium's lock, so a job does it.
"""
import logging
import os

from PyQt6 import sip
from PyQt6.QtCore import QObject, QUrl
from PyQt6.QtGui import QDesktopServices

from tools.app_state import AppState
from tools.i18n import tr
from tools.jobs import Cancelled, submit
from tools.pdf_access import submit_with_unlocked_sources
from tools.render.document_cache import Unwanted, _stat_key
from tools.render.links import bookmarks, page_links, placed
from tools.render.search import turned
from tools.viewer.bookmarks import Bookmarks


class PageLinks(QObject):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self._key = self._outline_key = None
        self._found = []            # (box as shown, target, file the target counts in)
        self._back, self._forward = [], []
        self._closed = False
        self.entries = []           # the bookmarks, see tools/render/links.py

    def close(self):
        """The tab is closed. A render still on its way repaints its view, and
        that must not open the document again."""
        self._closed = True

    # ── what is where ────────────────────────────────────────────────────────

    def _document(self):
        model = self.page.model
        return model.document_source(self.page.pdf_path)[0]

    def _sources(self):
        """(file and page shown, file and page the links are read from, turn)."""
        model, current = self.page.model, self.page._current
        uid = model.order[current]
        shown = model.page_source(uid, self.page.pdf_path)
        home = model.home.get(uid)
        # A page that was cut or edited is shown from a file of its own, in which
        # a link to another page leads nowhere. The document still knows.
        source = shown if home is None else (self._document(), home)
        return shown, source, model.get_rotation(uid)

    def refresh_outline(self):
        """Read the bookmarks of the document, if it has changed. They are read
        for a view that is not on screen too: the page manager lists them."""
        page = self.page
        if self._closed or not page.model or not page.pdf_path or not page.model.order:
            return
        document = self._document()
        key = document, _stat_key(document)
        if key == self._outline_key:
            return
        self._outline_key, self.entries = key, []
        self._back, self._forward = [], []

        def done(entries):
            if key == self._outline_key:
                self.entries = entries
                Bookmarks.get().poke()

        def failed():
            # Reset the cache key so turning the page or reopening the column
            # retries instead of treating a failed read as "loaded, empty".
            if key == self._outline_key:
                self._outline_key = None
                self.entries = []
                Bookmarks.get().poke()

        self._run("bookmarks", lambda wanted: bookmarks(document, wanted=wanted),
                  [document], done, on_failed=failed)

    def refresh(self):
        """Read what belongs to the page in front, if that has changed."""
        page = self.page
        if self._closed or not page.model or not page.pdf_path or not page.model.order:
            return
        self.refresh_outline()
        shown, source, rotation = self._sources()
        key = shown, _stat_key(shown[0]), source, rotation
        if key == self._key:
            return
        self._key, self._found = key, []

        def read(wanted):
            found = page_links(*source, wanted=wanted)
            boxes = placed(*shown, [box for box, _ in found], wanted=wanted)
            return [(turned(box, rotation), target, source[0])
                    for box, (_, target) in zip(boxes, found)]

        def done(found):
            if key == self._key:
                self._found = found

        def failed():
            if key == self._key:
                self._key = None
                self._found = []

        self._run("links", read, [shown[0], source[0]], done, on_failed=failed)

    def _run(self, name, work, sources, done, on_failed=None):
        def read(job):
            # A closed tab cancels its jobs and then lets go of its documents.
            # One still waiting for pdfium must not cache them again.
            try:
                return work(lambda: not job.cancelled)
            except Unwanted:
                raise Cancelled() from None

        def error(exc):
            # Without on_error, JobSignals.error had no receiver: the exception
            # was dropped silently and `key` stayed cached as if loaded.
            if sip.isdeleted(self):
                return
            logging.warning("link reader job %s failed: %s", name, exc)
            if on_failed is not None:
                on_failed()

        submit_with_unlocked_sources(
            submit, read, sources, owner=self.page, name=name,
            on_done=lambda result: None if sip.isdeleted(self) else done(result),
            on_error=error)

    def at(self, x, y):
        """The target under a place given in fractions of the page, or None."""
        for (x0, y0, x1, y1), target, path in reversed(self._found):
            if x0 <= x <= x1 and y0 <= y <= y1:
                return (*target, path) if target[0] == "page" else target
        return None

    def describe(self, target):
        if target[0] == "web":
            return target[1]
        position = self.position_of(target)
        return (tr("Die Zielseite ist nicht mehr im Dokument.") if position is None
                else tr('Seite {p0}').format(p0=position + 1))

    def position_of(self, target):
        """Where the page a target means is now, or None."""
        if target is None or target[0] != "page" or not self.page.model:
            return None
        model, index = self.page.model, target[1]
        # Bookmarks count in the document; a link says which file it was read in.
        path = target[3] if len(target) > 3 else self._document()
        ours = os.path.realpath(path) == os.path.realpath(self._document())
        for position, uid in enumerate(model.order):
            if ours and model.home.get(uid) == index:
                return position
            if not ours and model.page_source(uid, self.page.pdf_path) == (path, index):
                return position
        return None

    # ── going there ──────────────────────────────────────────────────────────

    def follow(self, target):
        if target[0] == "web":
            QDesktopServices.openUrl(QUrl(target[1]))
            return
        if self.page.editing.finish(lambda: self.follow(target)):
            return
        position = self.position_of(target)
        if position is None:
            AppState.get().status_message.emit(self.describe(target))
            return
        self.remember(self.page._current)
        self.page.show_place(position)
        spot = target[2]
        if spot is None:
            return
        model = self.page.model
        uid = model.order[position]
        shown, rotation = model.page_source(uid, self.page.pdf_path), model.get_rotation(uid)
        x, y = spot

        def read(wanted):
            return turned(placed(*shown, [(x, y - 1, x + 1, y)], wanted=wanted)[0], rotation)

        def done(box):
            if self.page._current == position:
                self.page.show_place(position, tuple(max(0.0, min(1.0, v)) for v in box))

        self._run("link-target", read, [shown[0]], done)

    def remember(self, position):
        """Note the page a jump leaves from."""
        self._back.append(self.page.model.order[position])
        del self._back[:-100]
        self._forward = []

    def step(self, here, forward=False):
        """From the page at `here` one jump back or forward: where to, or None."""
        source, other = (self._forward, self._back) if forward else (self._back, self._forward)
        order = self.page.model.order
        while source:
            uid = source.pop()
            if uid in order:
                other.append(order[here])
                return order.index(uid)
        return None
