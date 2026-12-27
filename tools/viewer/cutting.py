"""
"Rand abschneiden": a frame for every page, and the cut along all of them.

Frames are kept until they are cut or thrown away, so one can look through the
document, or at another one, in between. They belong to a page and not to its
place, and are measured on the page as its file shows it: the page manager can
move and turn it meanwhile. Nothing in the document changes before "Abschneiden".
That puts pages with a smaller CropBox in the place of the old ones, as one step
to undo in the view's own history.
"""
import logging
import os

from PyQt6 import sip
from PyQt6.QtCore import QObject, pyqtSignal

from tools.app_state import AppState
from tools.i18n import tr
from tools.jobs import Progress, submit
from tools.pagebox import crop_page_file, is_quarter_turned, page_shapes, uncrop_page_file
from tools.pdf_access import submit_with_unlocked_sources
from tools.render.search import turned
from tools.render.white_edge import content_frame
from tools.viewer.cut_column import CutColumn, size_text
from tools.viewer.cut_frame import SMALLEST, WHOLE, cuts_something
from tools.viewer.model import _parse_positions
from tools.viewer.tab_base import owning_tab

_MM = 25.4 / 72
_EDGE = {"left": 0, "top": 1, "right": 2, "bottom": 3}


class PageCutting(QObject):
    mode_changed = pyqtSignal()

    def __init__(self, page, view, button, put_pages):
        """`put_pages(before, after, status)` shows other files for some pages, as
        one step to undo."""
        super().__init__(page)
        self.page, self.view, self._button = page, view, button
        self._put_pages = put_pages
        self.column = CutColumn()
        self.column.hide()
        self.frames = {}            # uid -> box, on the page before the manager's turn
        self.same = False           # what is drawn goes to all pages
        self._undo, self._redo = [], []
        self._shapes = {}           # uid -> (width, height, cropped), of its file
        self._shapes_of = self._shapes_job = None
        self.job = None             # looking for white edges, or writing pages
        self._shown = None, None    # the page and its size the column speaks of

        column, frame = self.column, view.cut_frame
        button.toggled.connect(self.set_mode)
        column.closed.connect(self.leave)
        column.same_chosen.connect(self.set_same)
        column.side_typed.connect(self.set_side)
        column.reset.connect(lambda: self._step(lambda: self._put(WHOLE)))
        column.find.connect(self.find)
        column.page_chosen.connect(lambda place: page.go_to(place + 1))
        column.copy_to.connect(self.copy_to)
        column.uncrop.connect(self.uncrop)
        column.discarded.connect(self.discard)
        column.applied.connect(self.apply)
        column.stopped.connect(self.stop)
        frame.dragged.connect(self._dragged)
        frame.released.connect(self._released)
        view.repainted.connect(self._measured)
        page.page_changed.connect(self._page_changed)
        AppState.get().history_changed.connect(self._document_changed)

    # ── the mode ─────────────────────────────────────────────────────────────

    def active(self):
        return not self.column.isHidden()

    def set_mode(self, on):
        if on and self.page.editing.finish(lambda: self._button.setChecked(True)):
            self._button.setChecked(False)
            return
        if on == self.active():
            return
        if on:
            self.page.editing.cancel()
            self.page.bookmarks.leave()
            self.column.say("")
        else:
            self.stop()
        self.column.setVisible(on)
        self.view.cut_frame.show(on)
        if on:
            self.view.setFocus()
            self._read_shapes()
            self.sync()
        self.mode_changed.emit()
        AppState.get().history_changed.emit()

    def leave(self):
        """Back to the tools. The frames stay. Returns False if it was not open."""
        if not self.active():
            return False
        kept = len(self.pages())
        self._button.setChecked(False)
        if kept:
            AppState.get().status_message.emit(
                tr("Der Rahmen bleibt gemerkt, abgeschnitten ist noch nichts.") if kept == 1 else
                tr("Die Rahmen bleiben gemerkt, abgeschnitten ist noch nichts."))
        return True

    def discard(self):
        self.clear()
        self._button.setChecked(False)

    def clear(self):
        """No frames, and nothing to undo about them."""
        self.stop()
        self.frames, self.same = {}, False
        self._undo, self._redo = [], []
        self.column.copies.clear()
        self.sync()

    def saved(self, rotations):
        """Saving has written the turns of the page manager into the pages."""
        self.frames = {uid: turned(box, rotations.get(uid, 0))
                       for uid, box in self.frames.items()}
        self._undo, self._redo = [], []

    def drop(self, uids):
        """The pages show another part of their sheet: their frames lie wrong now."""
        self.frames = {uid: box for uid, box in self.frames.items() if uid not in uids}
        self._undo, self._redo = [], []
        self.sync()

    # ── pages and their frames ───────────────────────────────────────────────

    def _order(self):
        return self.page.model.order if self.page.model else []

    def _here(self):
        order, at = self._order(), self.page._current
        return order[at] if 0 <= at < len(order) else None

    def box(self, uid):
        """The frame of a page as that page is shown."""
        return turned(self.frames.get(uid, WHOLE), self.page.model.get_rotation(uid))

    def pages(self):
        return [uid for uid in self._order() if uid in self.frames]

    def _size(self):
        """The page in sight in millimetres, once the view has measured it."""
        w, h = self.page._page_w_pt * _MM, self.page._page_h_pt * _MM
        return (w, h) if w > 0 and h > 0 else None

    def _lay(self, uid, box):
        """Give a page a frame, as that page is shown."""
        self.frames = dict(self.frames)         # the steps keep the old ones
        if cuts_something(box):
            self.frames[uid] = turned(box, -self.page.model.get_rotation(uid))
        else:
            self.frames.pop(uid, None)

    def _put(self, box):
        """What is drawn or typed goes to this page, or to all of them."""
        here = self._here()
        for uid in self._order() if self.same else () if here is None else (here,):
            self._lay(uid, box)

    # ── changing them, step by step ──────────────────────────────────────────

    def _step(self, change):
        if self.job is not None:
            return
        before = self.frames, self.same
        change()
        self.column.say("")
        if (self.frames, self.same) != before:
            self._undo.append(before)
            self._redo = []
            AppState.get().history_changed.emit()
        self.sync()

    def history(self, redo):
        """Undo or redo a step of the frames. False if there is none."""
        steps, back = (self._redo, self._undo) if redo else (self._undo, self._redo)
        if not self.active() or not steps or self.job is not None:
            return False
        back.append((self.frames, self.same))
        self.frames, self.same = steps.pop()
        self.column.say("")
        AppState.get().history_changed.emit()
        self.sync()
        return True

    def history_state(self):
        if not self.active() or self.job is not None:
            return False, False
        return bool(self._undo), bool(self._redo)

    def set_same(self, same):
        def change():
            self.same = same
            if not same:
                return              # they all keep theirs, to be adjusted one by one
            # The frame in sight, else the first there is, becomes the one for all.
            here, framed = self._here(), self.pages()
            if framed:
                self._put(self.box(here if here in self.frames else framed[0]))
        if same != self.same:
            self._step(change)
        self.sync()                 # the switch shows a state, it does not hold it

    def set_side(self, name, value):
        size = self._size()
        if size is None:
            return
        at = _EDGE[name]
        length = size[at % 2]
        box = list(self.box(self._here()))
        opposite = box[(at + 2) % 4]
        if at < 2:
            box[at] = max(0.0, min(value / length, opposite - SMALLEST / length))
        else:
            box[at] = min(1.0, max(1 - value / length, opposite + SMALLEST / length))
        self._step(lambda: self._put(tuple(box)))

    def copy_to(self, text):
        here, order = self._here(), self._order()
        places = _parse_positions(text, len(order))
        if here not in self.frames or self.same or not places:
            self.column.copies.setFocus()
            self.column.copies.selectAll()
            return
        box = self.box(here)
        self.column.copies.clear()
        self._step(lambda: [self._lay(order[place], box) for place in sorted(places)])

    def _dragged(self, box):
        self._show(box)

    def _released(self, box):
        if box is None:
            self.sync()             # too small to be meant
        else:
            self._step(lambda: self._put(box))

    # ── showing ──────────────────────────────────────────────────────────────

    def _page_changed(self, *_):
        if self.active():
            if self.job is None and self._shown[0] != self._here():
                self.column.say("")
            self.sync()

    def _measured(self):
        if self.active() and self._shown != (self._here(), self._size()):
            self.sync()

    def _document_changed(self):
        if self.active():
            self._read_shapes()
            self.sync()

    def sync(self):
        if not self.active() or self._here() is None:
            return
        here, size = self._here(), self._size()
        self._shown = here, size
        # While work is going on the frame is there to look at.
        self.view.cut_frame.set(here, self.box(here), size if self.job is None else None)
        self._show(self.box(here))

    def _show(self, box):
        order, here, size = self._order(), self._here(), self._size()
        framed = [place for place, uid in enumerate(order) if uid in self.frames]
        at = self.page._current
        if cuts_something(box) and at not in framed:
            framed = sorted((*framed, at))      # being drawn
        shapes = {uid: self._shown_shape(uid) for uid in order if uid in self._shapes}
        mine = shapes.get(here)
        self.column.show_state(
            position=at, same=self.same, box=box, size=size, framed=framed, total=len(order),
            others=sum(shape[:2] != mine[:2] for shape in shapes.values()) if mine else 0,
            cropped=any(shape[2] for shape in shapes.values()),
            cropped_here=bool(mine and mine[2]), busy=self.job is not None)
        self.page.show_cut_size(
            size_text((box[2] - box[0]) * size[0], (box[3] - box[1]) * size[1])
            if size and cuts_something(box) else "")

    def _shown_shape(self, uid):
        """(width, height, cropped) of a page as shown, in whole millimetres."""
        w, h, cropped = self._shapes[uid]
        if is_quarter_turned(self.page.model.get_rotation(uid)):
            w, h = h, w
        return round(w * _MM), round(h * _MM), cropped

    # ── work in the background ───────────────────────────────────────────────

    def _sources(self, uids):
        model = self.page.model
        return {uid: model.page_source(uid, self.page.pdf_path)
                for uid in uids if uid in model.src}

    def _submit(self, work, sources, **callbacks):
        return submit_with_unlocked_sources(
            submit, work, [path for path, _index in sources.values()],
            owner=owning_tab(self.page) or self.page, **callbacks)

    def _read_shapes(self):
        """Which pages have another shape, and which are cropped already."""
        asked = self._sources(self._order())
        if asked == self._shapes_of:
            return
        self._shapes_of = asked
        if self._shapes_job is not None:
            self._shapes_job.cancel()

        def done(shapes):
            if not sip.isdeleted(self) and self._shapes_of == asked:
                self._shapes = shapes
                self.sync()

        self._shapes_job = self._submit(
            lambda job: dict(zip(asked, page_shapes(asked.values(), Progress(job).check))),
            asked, name="page-shapes", on_done=done,
            on_error=lambda exc: logging.debug("page shapes: %s", exc))

    def stop(self):
        if self.job is not None:
            self.job.cancel()

    def _run(self, text, uids, work, done, wasted=lambda result: None):
        """Do `work(report, uid, source)` for every page, off the window's thread.

        `done({uid: result})` is called only if the pages are still the same ones;
        `wasted` takes back a result nobody wants any more.
        """
        asked = self._sources(uids)

        def body(job):
            report, results = Progress(job), {}
            try:
                for uid, source in asked.items():
                    report.check()
                    results[uid] = work(report, uid, source)
                report.check()
            except BaseException:
                waste(results)
                raise
            return results

        def waste(results):
            for result in results.values():
                wasted(result)

        def arrived(results):
            if sip.isdeleted(self):
                return waste(results)
            ended()
            if self._sources(uids) != asked:
                # Edited, saved or deleted while the work was going on.
                waste(results)
                self.column.say(tr("Die Seiten wurden inzwischen geändert. "
                                   "Bitte noch einmal versuchen."), "bad")
            else:
                done(results)

        def failed(exc):
            if not sip.isdeleted(self):
                ended()
                self.column.say(tr("Zuschneiden fehlgeschlagen: {p0}").format(p0=exc), "bad")

        def ended():
            self.job = None
            self.column.set_running(None)

        def finished():
            if sip.isdeleted(self):
                return
            if self.job is not None:        # it was stopped
                ended()
            AppState.get().history_changed.emit()
            self.sync()

        self.column.say("")
        # One file per page, or one picture: a long document takes seconds.
        self.job = self._submit(body, asked, name="cut-pages",
                                on_done=arrived, on_error=failed, on_finished=finished)
        self.column.set_running(text)
        AppState.get().history_changed.emit()
        self.sync()

    def find(self, every):
        """Lay frames along the white edge, of this page or of all."""
        if self.job is not None or self._here() is None or (self.same and not every):
            return
        uids = list(self._order()) if every else [self._here()]

        def work(report, _uid, source):
            return content_frame(*source, should_cancel=lambda: report.cancelled)

        def done(found):
            turn = self.page.model.get_rotation
            boxes = {uid: turned(box, turn(uid)) for uid, box in found.items() if box is not None}
            some = [uid for uid, box in boxes.items() if cuts_something(box)]
            if every and self.same:
                common = WHOLE if not boxes else (
                    min(box[0] for box in boxes.values()), min(box[1] for box in boxes.values()),
                    max(box[2] for box in boxes.values()), max(box[3] for box in boxes.values()))
                if cuts_something(common):
                    self._step(lambda: self._put(common))
                else:
                    self.column.say(tr("Kein weißer Rand, den alle Seiten gemeinsam haben."), "info")
                return
            self._step(lambda: [self._lay(uid, boxes[uid]) for uid in some])
            if every and some:
                self.column.say(tr("Weißen Rand auf {p0} von {p1} Seiten gefunden.").format(
                    p0=len(some), p1=len(uids)))
            elif every:
                self.column.say(tr("Keinen weißen Rand gefunden."), "info")
            elif not some:
                self.column.say(tr("Diese Seite hat keinen weißen Rand."), "info")

        self._run(tr("Weißer Rand wird gesucht …"), uids, work, done)

    def apply(self):
        """Cut every page that has a frame."""
        uids = self.pages()
        if self.job is not None or not uids:
            return
        frames = {uid: self.frames[uid] for uid in uids}

        def work(_report, uid, source):
            path = crop_page_file(*source, 0, frames[uid])
            return path, page_shapes([(path, 0)])[0]

        def done(results):
            count = len(results)
            if count == 1:
                (uid, (_path, (w, h, _cropped))), = results.items()
                if is_quarter_turned(self.page.model.get_rotation(uid)):
                    w, h = h, w
                text = tr("Rand abgeschnitten: Seite {p0} ist jetzt {p1} groß. "
                          "Strg+Z macht es rückgängig.").format(
                    p0=self._order().index(uid) + 1, p1=size_text(w * _MM, h * _MM))
            else:
                text = tr("Rand auf {p0} Seiten abgeschnitten. Strg+Z macht es "
                          "rückgängig.").format(p0=count)
            self._replace({uid: path for uid, (path, _shape) in results.items()}, text)
            self.clear()
            self._button.setChecked(False)

        self._run(tr("Seiten werden zugeschnitten …"), uids, work, done,
                  lambda result: _remove(result[0]))

    def uncrop(self, every):
        """Show the whole sheet of cropped pages again."""
        uids = [uid for uid in (self._order() if every else [self._here()])
                if uid in self._shapes and self._shapes[uid][2]]
        if self.job is not None or not uids:
            return

        def done(results):
            kept = {uid: self.frames[uid] for uid in results if uid in self.frames}
            text = (tr("Der Rand ist wieder da.") if len(results) == 1 else
                    tr("Auf {p0} Seiten ist der Rand wieder da.").format(p0=len(results)))
            self._replace({uid: path for uid, (path, _place) in results.items()}, text)
            # A frame stays where it was on the paper, which now shows more of it.
            for uid, (a, b, c, d) in kept.items():
                x0, y0, x1, y1 = results[uid][1]
                self.frames[uid] = (x0 + a * (x1 - x0), y0 + b * (y1 - y0),
                                    x0 + c * (x1 - x0), y0 + d * (y1 - y0))
            self.sync()
            self.column.say(text)

        self._run(tr("Der Rand wird zurückgeholt …"), uids,
                  lambda _report, _uid, source: uncrop_page_file(*source), done,
                  lambda result: _remove(result[0]))

    def _replace(self, files, text):
        model = self.page.model
        self._put_pages({uid: model.foreign_src.get(uid) for uid in files},
                        {uid: (path, 0) for uid, path in files.items()}, text)


def _remove(path):
    try:
        os.unlink(path)
    except OSError:
        pass
