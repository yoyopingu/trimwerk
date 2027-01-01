"""
The colour spaces of the page on screen, for the label below it.

Reading them is slow and runs in the background: first the page the operator is
looking at, then the rest of the file, so that later page turns are free.
"""
from PyQt6.QtCore import QObject

from tools.colorspace import (cached_page_colorspaces, describe, document_revision,
                              page_colorspaces, scan_document)
from tools.i18n import tr
from tools.jobs import submit
from tools.pdf_access import submit_with_unlocked_sources


class PageColour(QObject):
    """Keeps `label` true for the page that a SinglePageView shows."""

    def __init__(self, page, label):
        super().__init__(page)
        self._page, self._label = page, label
        # The page the label is out for (None when it already says the right
        # thing), the job carrying that answer, and the file revisions whose
        # pages have all been read.
        self._pending = None
        self._job = None
        self._scan_job = None
        self._scanned: set = set()

    def update(self):
        """Say which colour spaces the page uses, without stalling to find out.

        Reading them means walking every content stream on the page — half a
        second on a large one, and this runs after every render, on the GUI
        thread. So: answer at once when it is already known, and otherwise ask
        in the background and fill the label in when the answer arrives.
        """
        try:
            if not self._page.model or not self._page.pdf_path:
                return
            uid = self._page.model.order[self._page._current]
            src_path, orig = self._page.model.page_source(uid, self._page.pdf_path)
        except Exception:
            self._label.setText(tr("Farbprofil: —"))
            return

        # Read the whole file once, in the background, rather than a page at a
        # time as the user turns them. Cheap to ask for again — it is a stat
        # and two comparisons once the scan has been started.
        self._scan(src_path)

        known = cached_page_colorspaces(src_path, orig)
        if known is not None:
            # Nothing is outstanding, and the label now describes this page.
            self._pending = None
            self._label.setText(
                tr('Farbprofil: {p0}').format(p0=tr(describe(known))))
            return

        # The page this answer will belong to. By the time it comes back the
        # user may have turned to another one, and a label from the page before
        # is worse than no label.
        want = (src_path, orig)
        if self._pending == want:
            # Already asked for this page. Either the answer is still coming or
            # it came back unreadable — which page_colorspaces does not cache,
            # since "could not be read" is not an answer to remember — and
            # either way this runs after every render, so asking again would
            # mean re-reading an unreadable page for as long as it is on screen.
            return
        # Whatever was asked for the page before this one, nobody wants any
        # more. Left running, a turn through a long document queued one full
        # read of the file per page onto a pool with as many slots as there are
        # cores — so the answer for the page actually on screen waited behind
        # every page passed on the way to it, and the renders waited with it.
        self._cancel()
        self._pending = want
        self._label.setText(tr("Farbprofil: …"))
        job = submit_with_unlocked_sources(
            submit, lambda job: page_colorspaces(src_path, orig), [src_path],
            owner=self._page, name="colorspace",
            on_done=lambda names: self._answered(want, names),
            on_finished=lambda: self._job_finished(job))
        # Cleared on `finished` rather than on `done`, so a job that fails or is
        # cancelled releases the slot too — otherwise one such job would leave
        # the label convinced an answer was still coming and stop asking.
        self._job = job

    def _cancel(self):
        if self._job is not None:
            self._job.cancel()
            self._job = None

    def _job_finished(self, job):
        if self._job is job:         # not one already replaced by a newer ask
            self._job = None

    def _answered(self, want, names):
        if self._pending != want:
            return                      # the user has moved on
        try:
            self._label.setText(
                tr('Farbprofil: {p0}').format(p0=tr(describe(names))))
        except RuntimeError:
            pass                        # the view is being torn down

    def _scan(self, src_path):
        """Read every page's colour spaces once, so page turns are free.

        The label used to read one page per turn, and reading a page means
        opening the file: 83 ms of cross-reference parsing against 0.36 ms to
        answer, on a 500-page document — and the 83 ms is the part that grows
        with the page count. So a long file was slow to browse precisely
        because it was long, and the whole document costs less than three of
        those turns (see tools.colorspace.scan_document).

        Once per file revision, and abandoned rather than finished if the user
        closes the tab: the pages read before that are kept, since they cost
        nothing to have.
        """
        revision = document_revision(src_path)
        if revision in self._scanned or self._scan_job is not None:
            return
        def scan(job):
            return scan_document(src_path, should_stop=lambda: job.cancelled)

        # Behind the page renders and behind the label's own page: this is work
        # for the turns to come, and nothing on screen is waiting for it.
        job = submit_with_unlocked_sources(
            submit, scan, [src_path], owner=self._page, name="colorspace-document", priority=-1,
            on_done=lambda _result: self._scan_done(revision),
            on_finished=lambda: self._scan_finished(job))
        self._scan_job = job

    def _scan_finished(self, job):
        if self._scan_job is job:
            self._scan_job = None

    def _scan_done(self, revision):
        # Also when the scan met a page it cannot read: this is asked after
        # every render, and the same bytes would fail the same way each time.
        # A cancelled scan never gets here.
        #
        # A set, not one revision: a merged tab draws its pages from
        # several files, and remembering only the last would have the two
        # re-scanning each other away every time the user crossed the join.
        self._scanned.add(revision)
