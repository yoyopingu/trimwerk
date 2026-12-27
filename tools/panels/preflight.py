"""
Druckvorstufenprüfung — check a PDF for what tends to go wrong at the
press, and report it rather than changing anything.
"""
import os, gc, math
from tools.render.document_cache import PDFIUM_LOCK as _pdfium_lock
from PyQt6.QtWidgets import QButtonGroup, QCheckBox, QComboBox, QGroupBox, QVBoxLayout, QWidget
from tools._base import BasePanel
from tools.app_state import AppState
from tools.controls import SegmentButton, Segments
from tools.i18n import tr
from tools.pagebox import MM_TO_PT, _visible_size
from tools.panels._shared import _paper_sizes_pt, compact_number, row
from tools.panels._colour import _colour_histogram, _hist_stats
from tools.panels._prepress import MIN_PRESS_DPI
from tools.panels._report import Finding, Report, ReportView
from tools.render.document_cache import open_document as _open_pdf


# ══════════════════════════════════════════════════════════════════════════════
# PREFLIGHT
# ══════════════════════════════════════════════════════════════════════════════
class PreflightPanel(BasePanel):
    TITLE    = "Druckvorstufenprüfung"
    ICON, INK     = "check", "y"
    NEEDS_DOCUMENT = True
    SUBTITLE      = "Auf Drucktauglichkeit prüfen"
    RUN_LABEL     = "Prüfung starten"

    def _setup(self):
        super()._setup()
        self._checks_side = SegmentButton(tr("Prüfungen"))
        self._report_side = SegmentButton(tr("Bericht"))
        sides = QButtonGroup(self)
        for button in (self._checks_side, self._report_side):
            sides.addButton(button)
        self._checks_side.setChecked(True)
        self._report_side.toggled.connect(self._side_changed)
        self._tool_header.layout().addSpacing(4)
        self._tool_header.layout().addWidget(
            Segments(self._checks_side, self._report_side, stretch=True))
        state = AppState.get()
        for signal in (state.pdf_changed, state.current_page_changed, state.history_changed):
            signal.connect(self._sync_report)
        self._sync_report()

    def _side_changed(self, report):
        self._options.setVisible(not report)
        self.report.setVisible(report)
        self.run_btn.setText(tr("Erneut prüfen") if report else tr(self.RUN_LABEL))
        self._tool_scroll.verticalScrollBar().setValue(0)

    def _sync_report(self, *_):
        """A report is about one document, and only there can it be read."""
        here = self.report.belongs_here()
        self._report_side.setEnabled(here)
        if not here:
            self._checks_side.setChecked(True)
        self.report.sync()

    def _checks(self):
        boxes = dict(size=self.chk_size, orient=self.chk_orient, colour=self.chk_colour,
                     enc=self.chk_enc, bleed=self.chk_bleed, fonts=self.chk_fonts,
                     dpi=self.chk_dpi, trans=self.chk_trans, layers=self.chk_layers)
        return {name: box.isChecked() and box.isEnabled() for name, box in boxes.items()}

    def _can_run(self):
        return any(self._checks().values())

    def _checks_changed(self, *_):
        self.chk_size.setEnabled(self.size_combo.currentData() is not None)
        if hasattr(self, "run_btn") and not getattr(self, "_async_running", False):
            self.run_btn.setEnabled(self._can_run())

    def build_ui(self, column):
        self._options = QWidget()
        self._options.setObjectName("subOption")
        layout = QVBoxLayout(self._options)
        layout.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self._options)
        cb=QGroupBox(tr("Prüfungen")); cl=QVBoxLayout(cb)
        self.size_combo=QComboBox(); self.size_combo.addItem(tr("Beliebige Größe"))
        for name, size in _paper_sizes_pt().items():
            self.size_combo.addItem(name, size)
        cl.addLayout(row(tr("Erwartetes Format:"), self.size_combo))
        self.chk_size=QCheckBox(tr("Seitenformat korrekt")); self.chk_size.setChecked(True); cl.addWidget(self.chk_size)
        self.chk_orient=QCheckBox(tr("Einheitliche Ausrichtung")); self.chk_orient.setChecked(True); cl.addWidget(self.chk_orient)
        self.chk_colour=QCheckBox(tr("Farbige Seiten erkennen")); self.chk_colour.setChecked(True); cl.addWidget(self.chk_colour)
        self.chk_enc=QCheckBox(tr("Nicht passwortgeschützt")); self.chk_enc.setChecked(True); cl.addWidget(self.chk_enc)
        layout.addWidget(cb)

        # What decides whether the file can go on a press at all, and what the
        # PDF/X export will have to do to it. Separate group because these are
        # about the file's fitness, not about it matching an expected format.
        xb = QGroupBox(tr("Druckfähigkeit")); xl = QVBoxLayout(xb)
        self.chk_bleed = QCheckBox(tr("Anschnitt / Endformat (TrimBox)"))
        self.chk_bleed.setChecked(True); xl.addWidget(self.chk_bleed)
        self.chk_fonts = QCheckBox(tr("Schriften eingebettet"))
        self.chk_fonts.setChecked(True); xl.addWidget(self.chk_fonts)
        self.chk_dpi = QCheckBox(tr("Bildauflösung ausreichend"))
        self.chk_dpi.setChecked(True); xl.addWidget(self.chk_dpi)
        self.chk_trans = QCheckBox(tr("Transparenz (wird beim Export reduziert)"))
        self.chk_trans.setChecked(True); xl.addWidget(self.chk_trans)
        self.chk_layers = QCheckBox(tr("Ebenen (OCG) auflisten"))
        self.chk_layers.setChecked(True); xl.addWidget(self.chk_layers)
        layout.addWidget(xb)
        self.report = ReportView()
        self.report.hide()
        column.addWidget(self.report)
        self.size_combo.currentIndexChanged.connect(self._checks_changed)
        for box in self._options.findChildren(QCheckBox):
            box.toggled.connect(self._checks_changed)
        self._checks_changed()

    def _run_action(self):
        # The checks are read here; the page walk goes to a worker. It renders
        # every page at full size to look for colour, which is seconds per page
        # on a heavy document — 77 seconds for eight of them, during which the
        # window could not repaint. run_async also replaces the _preflighting
        # flag: it refuses a second run of its own accord.
        src = self.require_pdf()
        checks, state = self._checks(), self.report.document_state()
        name = os.path.basename(state[0] or src)
        target = self.size_combo.currentData()

        self.run_async(
            lambda report: _preflight(src, checks, target, MIN_PRESS_DPI, report, name),
            on_done=lambda result: self._preflight_done(result, state),
            busy_label="Prüfung läuft …",
            source_paths=(src,),
        )
        return None

    def _preflight_done(self, result, state):
        self.report.show_report(result, state)
        self._sync_report()
        if self.report.belongs_here():
            self.log.clear_log()
            self._report_side.setChecked(True)
        else:   # another document was opened meanwhile
            self.log.log(f"{result.name}: {result.verdict()[1]}")


def _press_readiness(src, checks, min_dpi, report, page_count):
    """The half of the report that is about going on a press.

    Returns the findings. Separated from _preflight so the page-by-page walk
    below is not interleaved with four independent document-wide questions —
    and so each of these can be read next to what it means for the job.
    """
    from tools.panels import _prepress
    from tools.panels._prepress import standard_of
    from tools.shell.settings import AppSettings
    # Whether transparency is a problem depends on which profile the export
    # will write, so the report reflects the setting in force rather than
    # warning about something X-4 handles.
    flattens = standard_of(AppSettings.get().pdfx_standard())[0] != "x4"
    found = []
    add = lambda *finding: found.append(Finding(*finding))

    # These four checks deliberately bound their page-tree walk; the verdict
    # must say when that leaves part of the document unexamined.
    if page_count > _prepress.MAX_PAGES and any(
            checks.get(name) for name in ("bleed", "fonts", "dpi", "trans")):
        add("bad", tr(
            "Druckvorstufenprüfungen nur auf den ersten {p0} von {p1} "
            "Seiten durchgeführt.").format(p0=_prepress.MAX_PAGES, p1=page_count))

    if checks.get("bleed"):
        report(tr("Anschnitt …"))
        measured, bleeds, untrimmed = _prepress.page_bleed(src)
        if not measured:
            pass
        elif not bleeds:
            # Not an error: a flyer that ends at the paper edge has no bleed
            # and needs none. It is a fact the operator has to know, because
            # the export cannot invent one and neither can the shop.
            add("note", tr("Kein Anschnitt definiert"), tr("Endformat = Seitenformat"))
        elif untrimmed:
            add("bad", tr("Anschnitt fehlt auf einem Teil der Seiten"), tr("Ohne TrimBox:"),
                tuple(untrimmed))
        else:
            low, high = min(bleeds), max(bleeds)
            low_text = compact_number(low, 1)
            where = (tr('Anschnitt: {p0} mm').format(p0=low_text) if high - low < 0.1
                     else tr('Anschnitt: {p0}–{p1} mm').format(
                         p0=low_text, p1=compact_number(high, 1)))
            # 3 mm is the usual minimum a shop asks for; less than 2 mm leaves
            # nothing for the cutter's tolerance.
            add(*(("ok", where) if low >= 2.0
                  else ("bad", where, tr("Knapp, üblich sind 3 mm."))))

    if checks.get("fonts"):
        report(tr("Schriften …"))
        try:
            missing = _prepress.unembedded_fonts(src)
        except RuntimeError as exc:
            add("bad", str(exc))
        else:
            if missing:
                add("bad", tr("Schriften nicht eingebettet"),
                    ", ".join(missing[:12]) + (" …" if len(missing) > 12 else ""))
            else:
                add("ok", tr("Alle Schriften eingebettet"))

    if checks.get("dpi"):
        report(tr("Bildauflösung …"))
        try:
            low_res = _prepress.low_resolution_images(src, min_dpi)
        except RuntimeError as exc:
            add("bad", str(exc))
        else:
            if low_res:
                add("bad", tr('Bilder unter {p0} dpi').format(p0=min_dpi),
                    tr('Niedrigste Auflösung: {p0} dpi').format(
                        p0=min(dpi for _page, dpi in low_res)),
                    tuple(dict.fromkeys(page for page, _dpi in low_res)))
            else:
                add("ok", tr('Bildauflösung mindestens {p0} dpi').format(p0=min_dpi))

    if checks.get("trans"):
        report(tr("Transparenz …"))
        try:
            pages = _prepress.transparent_pages(src)
        except RuntimeError as exc:
            add("bad", str(exc))
            pages = None
        if pages is None:
            pass
        elif not pages:
            add("ok", tr("Keine Transparenz"), tr("Vektoren bleiben Vektoren."))
        elif flattens:
            # Only a problem under X-3, which is PDF 1.3 and has no
            # transparency: those pages get rendered to pixels, which is both
            # the quality cost and where the minutes go. Said before the
            # export rather than discovered after it.
            add("bad", tr("Transparenz"), tr(
                "PDF/X-3 kann sie nicht darstellen. Diese Seiten werden beim Export in "
                "Pixel umgewandelt, Vektoren gehen dort verloren, und es dauert länger."),
                tuple(pages))
        else:
            add("note", tr("Transparenz"), tr("PDF/X-4 behält sie, nichts wird gerastert."),
                tuple(pages))

    if checks.get("layers"):
        on, off = _prepress.layer_summary(src)
        if on or off:
            detail = tr("Beim PDF/X-Export werden sie aufgelöst.")
            if off:
                detail += " " + tr("Ausgeschaltet, entfällt: {p0}").format(
                    p0=", ".join(off[:12]) + (" …" if len(off) > 12 else ""))
            add("note", tr("Ebenen: {p0} sichtbar, {p1} ausgeschaltet").format(
                p0=len(on), p1=len(off)), detail)
        else:
            add("ok", tr("Keine Ebenen"))
    return found


def _preflight(src, checks, target, min_dpi, report, name=None):
    """Walk the document and describe what would go wrong at the press.

    Returns a Report. Plain data only — the panel puts it on screen back on the
    GUI thread. `name` is what the document is called where `src` is a copy.
    """
    from pypdf import PdfReader
    active_checks = any(enabled for name, enabled in checks.items()
                        if name != "size" or target is not None)
    try:
        reader = PdfReader(src, strict=False)
    except Exception as e:
        raise RuntimeError(tr("PDF konnte nicht geöffnet werden: {p0}").format(p0=e))
    # See grayscale._scan_pages: PIL from to_pil() can be collected by cyclic GC
    # on the render worker's thread, firing pdfium finalizers without the lock.
    gc.disable()
    try:
        # Only the colour check renders pages. Other checks must not depend on
        # opening a second copy through pdfium or consume its native resources.
        doc = None
        if checks["colour"]:
            try:
                with _pdfium_lock:
                    doc = _open_pdf(src)
            except Exception as e:
                raise RuntimeError(tr("PDFium-Fehler beim Öffnen: {p0}").format(p0=e))
        try:
            n = len(reader.pages); found = []
            add = lambda *finding: found.append(Finding(*finding))
            if checks["enc"]:
                if reader.is_encrypted: add("bad", tr("PDF ist passwortgeschützt"))
                else: add("ok", tr("Nicht passwortgeschützt"))
            orients = []; colour_pages = []; wrong_size = {}
            for i in range(n):
                report(tr('Seite {i} / {total}…').format(i=i + 1, total=n))
                page = reader.pages[i]
                report.check()
                # The page on screen, not the MediaBox. A crop leaves the old
                # sheet in the file, and /Rotate does not swap the MediaBox,
                # so either one reported a size the operator is not looking at.
                pw, ph = _visible_size(page)
                orients.append("Q" if pw > ph else "H")
                if checks["size"] and target:
                    # Box coordinates are in user units, which can represent
                    # more than one physical point on large-format PDFs.
                    unit = float(page.get("/UserUnit", 1))
                    if not math.isfinite(unit) or unit <= 0:
                        raise ValueError("Invalid PDF /UserUnit")
                    pw, ph = pw * unit, ph * unit
                    tw, th = target
                    if not ((abs(pw-tw) < 5 and abs(ph-th) < 5)
                            or (abs(pw-th) < 5 and abs(ph-tw) < 5)):
                        measured = f"{pw / MM_TO_PT:.0f} × {ph / MM_TO_PT:.0f}"
                        wrong_size.setdefault(measured, []).append(i + 1)
                if checks["colour"]:
                    with _pdfium_lock:
                        pil = doc[i].render(scale=0.4).to_pil().convert("RGB")
                    # Every pixel of a ~240px render, not a 64x64 squash of the
                    # page: averaging the render first hid small colour marks
                    # completely, and this check reporting "Keine Farbseiten
                    # erkannt" for a page that has them is a preflight that
                    # passes a job it should stop. scale=0.4 catches a
                    # half-point mark (verified by
                    # test_preflight_sees_a_tiny_colour_mark) while rendering
                    # ~6x faster than scale=1 on heavy vector pages.
                    if _hist_stats(_colour_histogram(pil), 20)[0] > 20:
                        colour_pages.append(i + 1)
            if checks["size"] and target and wrong_size:
                sizes = ", ".join(list(wrong_size)[:4]) + (" …" if len(wrong_size) > 4 else "")
                add("bad", tr("Falsches Seitenformat"), tr("{p0} mm statt {p1} mm").format(
                    p0=sizes, p1=f"{target[0] / MM_TO_PT:.0f} × {target[1] / MM_TO_PT:.0f}"),
                    tuple(sorted(page for pages in wrong_size.values() for page in pages)))
            elif checks["size"] and target:
                add("ok", tr("Seitenformat stimmt"))
            if checks["orient"] and orients:
                kinds = {kind: tuple(i + 1 for i, seen in enumerate(orients) if seen == kind)
                         for kind in "HQ"}
                if kinds["H"] and kinds["Q"]:
                    add("bad", tr("Gemischte Ausrichtungen"), tr(
                        "{p0}-mal Hochformat, {p1}-mal Querformat. Abweichend:").format(
                            p0=len(kinds["H"]), p1=len(kinds["Q"])),
                        min(kinds["Q"], kinds["H"], key=len))
                else:
                    add("ok", tr("Ausrichtung einheitlich"),
                        tr("Hochformat") if kinds["H"] else tr("Querformat"))
            if checks["colour"]:
                if colour_pages:
                    add("note", tr("Farbseiten"), tr("{p0} von {p1} Seiten").format(
                        p0=len(colour_pages), p1=n), tuple(colour_pages))
                else:
                    add("ok", tr("Keine Farbseiten erkannt"))
            found += _press_readiness(src, checks, min_dpi, report, n)
        finally:
            if doc is not None:
                with _pdfium_lock:
                    doc.close()
    finally:
        try:
            reader.close()
        finally:
            gc.collect(); gc.enable()
    return Report(name or os.path.basename(src), os.path.getsize(src) // 1024, n,
                  tuple(found), active_checks)
