"""
Graustufen — turn visually grey pages into real DeviceGray, one page at a
time, and check each converted page against the original before shipping it.
"""
import os, re, subprocess, logging, gc, tempfile
from typing import NamedTuple
from tools.render.document_cache import PDFIUM_LOCK as _pdfium_lock
from tools.render.queue import _render_queue
from tools.render.placeholder import source_page_index
from tools.theme import _TV
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
                             QLabel, QLineEdit, QPushButton, QRadioButton, QScrollArea,
                             QSizePolicy, QSlider, QVBoxLayout, QWidget)
from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from tools.app_state import AppState
from tools._base import BasePanel, make_label
from tools.colorspace import is_grey_only, page_colorspaces, scan_document
from tools.controls import PagesSwitch
from tools.ghostscript import (failed, ghostscript_binary, gs_base_flags, gs_input_args,
                               page_range_flags, require_supported_ghostscript,
                               run_chunked, unlink)
from tools.i18n import tr
from tools.icons import paint_icon
from tools.jobs import Cancelled
from tools.publish import publish_staged
from tools.pdf_layers import carry_layers, join_layers, number_layers
from tools.pure_black import (blacken, flatten_spots, mixes_colour, prints_black_only,
                              recolour_text)
from tools.panels._colour import _colour_histogram, _hist_stats
from tools.panels._grey_grid import GreyGrid
from tools.panels._grey_pages import (claims_pdfx, drop_what_is_no_longer_true, fits, garbled, grey_marks,
                                      is_signed, lay_bare, marks_need_colour,
                                      replace_drawing)
from tools.panels._grey_scan import (only_text_may_be_coloured, pale_text, photo_places,
                                     text_places, trimmed, with_grey_text)
from tools.panels._shared import compact_number
from tools.pageverify import BLACKOUT_LIMIT, conversion_damage
from tools.panels._verify import _page_luma, _verify_pages_intact
from tools.render.document_cache import open_document as _open_pdf, _stat_key
from tools.preview_status import PreviewStatusBar
from tools.scrollbar import use_slim_scrollbars
from tools.source_lifetime import _forget_snapshot, _remember_snapshot
from tools.viewer.model import _parse_positions, _positions_to_str
from tools.viewer.bookmarks import BookmarkColumn
from tools.viewer.navigation import GridNavigation


# Scale for the colour-detection scan. Full size (1.0) used to be the only way
# to catch a half-point colour mark — a 128-pixel squash averaged it away — but
# pdfium's anti-aliased renderer catches it at 0.3 too (verified by
# test_greyscale_detects_a_tiny_colour_mark). 0.4 gives margin while cutting
# pixel count ~6x vs scale=1, which is the difference between seconds and
# minutes on a 150-page book of heavy vector pages. The histogram itself is
# size-independent (PIL ImageChops in C).
_SCAN_SCALE = 0.4

# Where both detection modes start. 20 is what the whole tool used to share,
# and it is the value test_greyscale_detects_a_tiny_colour_mark is calibrated
# against — a half-point red mark on A4 has to survive it.
_DEFAULT_THR = 20

# How long the sliders wait after the handle stops before the document is
# re-classified. Long enough that a drag is one pass rather than forty, short
# enough that letting go and looking at the result feels immediate.
_SETTLE_MS = 120

# The histogram of a page that declares nothing but grey. Such a page cannot
# put a coloured pixel on paper, so it is not rendered at all — see _scan_pages
# — and this stands in its place so that _page_data still has one entry per
# page. _hist_stats reads it as "no pixel is any distance from grey", which is
# what it is. Shared and never written to.
_NEUTRAL_HIST = [0] * 256

# What can become of the text on pages that stay in colour: the mode of
# tools.pure_black.TEXT_MODES, its name, what it does.
_TEXT_CHOICES = (
    (None, "Unverändert",
     "Schwarzer Text kann hier aus mehreren Farben gemischt sein."),
    ("black", "Schwarzen Text rein schwarz",
     "Schwarzer und fast schwarzer Text druckt nur mit Schwarz. Alles andere bleibt farbig."),
    ("lines", "Auch schwarze Linien rein schwarz",
     "Schwarzer Text und dünne schwarze Linien drucken nur mit Schwarz. "
     "Alles andere bleibt farbig."),
    ("grey", "Jeden Text in Graustufen",
     "Auch farbiger Text wird grau. Bilder und Flächen bleiben farbig."))

# Real colour that a page loses by turning grey: at least this far from grey, on
# at least this share of the page. The tint of a scan stays below the first, dust
# and the edges of letters below the second.
_LOST_COLOUR, _LOST_SHARE = 60, .0002


class _Scan(NamedTuple):
    """What the scan finds out. Pages are counted as in the file."""
    hists: list                 # colour histogram of each page
    already: set                # pages that need no ink but black
    pale: frozenset = frozenset()       # text would fade in grey
    photos: dict = {}           # page -> where its images are
    # page -> histogram as if its text were grey. After the scan only for pages
    # with hardly any colour beside their text, see _find_texts().
    text_hists: dict = {}
    text_copy: str = None       # the document with grey text, for the preview


def _pages(number):
    return tr("1 Seite") if number == 1 else tr("{p0} Seiten").format(p0=number)


def _ratio_percent(value):
    """The ratio slider's value as a percentage, written out truthfully.

    The scale runs from 0.005 % to 25 %, so two decimal places rounded its
    bottom end away to 0.01 %. Trailing zeros are dropped instead, which keeps
    1.5 % and 25 % short and still lets 0.005 % say what it is.
    """
    return tr("{p0} %").format(p0=compact_number(value / 200.0, 3))


def _slider_row(low, slider, high):
    """The slider between the names of its two ends."""
    line = QHBoxLayout()
    line.setSpacing(7)
    for part in (low, slider, high):
        if isinstance(part, str):
            part = make_label(part, dim=True)
            part.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            part.setWordWrap(False)
            line.addWidget(part)
        else:
            line.addWidget(part, 1)
    return line


def _share_text(share):
    """0.224 as "22,4". What is less than a tenth of a percent keeps its digits."""
    return compact_number(share * 100, 1 if share >= .001 else 3)


class _Note(QWidget):
    """A line above the button that says what to look at, and leads there."""

    def __init__(self, show):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        sign = _NoteSign()
        row.addWidget(sign)
        self._label = QLabel()
        self._label.setObjectName("noteText")
        self._label.setWordWrap(True)
        row.addWidget(self._label, 1)
        self.button = QPushButton(tr("Zeigen"))
        self.button.setObjectName("linkBtn")
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(self._next)
        row.addWidget(self.button)
        self._show, self._pages, self._shown = show, [], -1
        self.hide()

    def say(self, text, pages):
        self._pages = sorted(pages)
        self._label.setText(text)
        self.setToolTip(_positions_to_str([page + 1 for page in self._pages]))
        self.setVisible(bool(pages))

    def _next(self):
        """The next of its pages, and after the last one the first again."""
        self._shown = next((page for page in self._pages if page > self._shown), self._pages[0])
        self._show(self._shown)


class _NoteSign(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(17, 17)

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_icon(painter, "warn", QRectF(self.rect()), _TV["info"])
        painter.end()


class _KeySquare(QWidget):
    """The frame a page gets, beside the name of what it means."""

    def __init__(self, colour):
        super().__init__()
        self._colour = colour
        self.setFixedSize(12, 12)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(_TV[self._colour]), 3))
        painter.drawRoundedRect(QRectF(1.5, 1.5, 9, 9), 2, 2)
        painter.end()


_STANDARD_FONT = re.compile(
    r"(Helvetica|Courier)(-(Bold)?(Oblique)?)?|Times-(Roman|Bold|Italic|BoldItalic)|"
    r"Symbol|ZapfDingbats")


def _lacks_a_font(path, page=None):
    """A page, or any page of the file. Ghostscript brings the standard fonts along."""
    from tools.panels._prepress import unembedded_fonts
    try:
        return any(not _STANDARD_FONT.fullmatch(name) for name in
                   unembedded_fonts(path, page_index=page, max_pages=None))
    except Exception:
        return True             # too odd to tell: look at the page


def _grey_cmd(gs_bin, src, dest, first=None, last=None):
    """The lossless vector greyscale conversion, as a command.

    Three call sites ran these same eleven flags — the subset conversion, the
    batch retry and the single-page retry — each with its own copy. A flag
    corrected in one of them was a flag still wrong in the other two, and the
    three are meant to differ only in which pages they are given.
    """
    return [gs_bin, *gs_base_flags(), "-sDEVICE=pdfwrite",
            "-sColorConversionStrategy=Gray", "-dProcessColorModel=/DeviceGray",
            "-dCompatibilityLevel=1.5", "-dAutoRotatePages=/None",
            # Tone curves have one curve per ink. Left in the file they tinted the grey.
            "-dTransferFunctionInfo=/Apply",
            "-dDownsampleColorImages=false", "-dDownsampleGrayImages=false",
            "-dDownsampleMonoImages=false",
            *page_range_flags(first, last),
            "-o", dest, *gs_input_args(src)]


def _grey_file(gs_bin, src, dest, report, timeout, photos=0):
    """Convert a small file in one run, with its black kept (tools/pure_black.py).

    Returns what flatten_spots() found, or None when Ghostscript failed. The long
    run over the whole selection does the same steps itself, because it spreads
    the middle one over several cores."""
    ready = made = None
    try:
        fd, ready = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
        fd, made = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
        blacken(src, ready, report)
        result = report.run(_grey_cmd(gs_bin, ready, made),
                            text=True, errors="replace", timeout=timeout)
        if result.returncode != 0 or not os.path.exists(made) or not os.path.getsize(made):
            return None
        return flatten_spots(made, dest, ready, report, photos)
    finally:
        unlink(ready, made)


def _grey_retry_page(gs_bin, src, index, report, photos=0):
    """Convert a single page on its own, for pages the full-document run damaged.

    Isolating the page drops the surrounding transparency groups and shared
    resources that trip Ghostscript up, so this often succeeds where the whole
    document did not. Returns a one-page PDF path and what
    flatten_spots() found on it, or None."""
    import pikepdf
    one = grey = None
    keep_grey = False
    try:
        fd, one = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
        fd, grey = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
        with pikepdf.open(src) as pdf, pikepdf.Pdf.new() as single:
            single.pages.append(pdf.pages[index])
            carry_layers(pdf, single)
            single.save(one)
        found = _grey_file(gs_bin, one, grey, report, 300, photos)
        if found is None:
            return None
        with pikepdf.open(grey) as result:
            if len(result.pages) != 1:
                return None
        blacked, vanished = conversion_damage(
            _page_luma(src, index), _page_luma(grey, 0))
        if blacked > BLACKOUT_LIMIT or vanished > BLACKOUT_LIMIT:
            return None
        keep_grey = True
        return grey, found
    except Cancelled:
        raise
    except Exception:
        logging.exception("grayscale: single-page retry for page %d failed", index + 1)
        return None
    finally:
        unlink(one)
        if not keep_grey:
            unlink(grey)


def _grey_vector(gs_bin, src, out, selected, n_pages, report, *, text=None, overprint=False,
                 photos=0, notes=None):
    """Convert the `selected` page indices to greyscale LOSSLESSLY and
    VECTOR-BASED with Ghostscript (pdfwrite + ColorConversionStrategy=Gray):
    text stays text, vectors stay vectors, every colour space (RGB/CMYK/ICC/
    spot) is mapped to DeviceGray, and images keep full resolution (no
    downsampling). Black keeps its strength and spot plates go too, which takes
    a step before and one after Ghostscript: tools/pure_black.py. Pages NOT
    selected are copied through unchanged. Runs on a
    worker thread (only paths/ints cross the boundary). Returns (out, summary).

    Only the *selected* pages are handed to Ghostscript, not the whole
    document. A 145-page book where 92 pages need greying and 53 stay colour
    used to spend 15 s in Ghostscript processing all 145; the subset takes
    under 3 s. The unselected pages are copied through unchanged by pikepdf in
    the assembly step — they never go near Ghostscript.

    `text`, a key of tools.pure_black.TEXT_MODES, changes the text on the pages
    that stay in colour, and `overprint` prints its black over what is below.
    `photos` makes the images of the grey pages darker or lighter, -1 to 1.
    `notes`, a list, is filled with what tools/viewer/result_strip.py shows."""
    import contextlib, pikepdf
    require_supported_ghostscript(gs_bin=gs_bin)
    report(tr("Ghostscript: Graustufen-Konvertierung …"))
    # Bound before the try: the finally cleans all of them up, and batch_grey
    # used to be left unbound on the paths that never reached the batch retry
    # — which the cleanup covered by catching NameError.
    repaired = {}
    text_tmp = grey_tmp = sub_tmp = black_tmp = made_tmp = batch_tmp = batch_grey = None
    try:
        revision = _stat_key(src)
        if revision is None:
            raise ValueError(tr("Eine Quelldatei wurde während der Vorbereitung geändert."))
        fd, grey_tmp = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
        fd, sub_tmp = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
        fd, black_tmp = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
        fd, made_tmp = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
        sel = sorted(selected)
        # Extract only the pages that need conversion. On a heavy 150-page
        # document where half the pages are colour (and stay colour), this
        # alone cuts the Ghostscript run from 15 s to 3 s — and the colour
        # pages never risk being altered by the colour conversion either.
        with pikepdf.open(src) as pdf, pikepdf.Pdf.new() as sub:
            if len(pdf.pages) != n_pages:
                raise ValueError(tr(
                    'Seitenzahl stimmt nicht: {p0} statt {p1} — die Datei wurde nicht gespeichert.'
                ).format(p0=len(pdf.pages), p1=n_pages))
            # A form that draws its pages only while it is open has nothing here
            # that could be converted.
            form = pdf.Root.get("/AcroForm")
            if pdf.Root.get("/NeedsRendering", False) and form is not None and "/XFA" in form:
                raise ValueError(tr("Dieses Formular (XFA) lässt sich nicht umwandeln. Bitte zuerst "
                                    "als normale PDF drucken."))
            signed, pdfx = is_signed(pdf), claims_pdfx(pdf)
            number_layers(pdf)
            for i in sel:
                if i < 0 or i >= n_pages:
                    raise ValueError(tr("Eine Quelldatei wurde während der Vorbereitung geändert."))
                sub.pages.append(pdf.pages[i])
                lay_bare(sub.pages[-1])
            carry_layers(pdf, sub)
            sub.save(sub_tmp)
        convertible = set(sel)
        # orig_to_sub maps an original page index to its position in the
        # subset, so verify and assembly can index the Ghostscript output
        # (which only contains the converted pages) back to the original.
        orig_to_sub = {orig: pos for pos, orig in enumerate(sel)}
        coloured, faded, damaged = set(), set(), {}
        batch_repaired = {}   # orig_idx -> position in batch_grey
        with pikepdf.open(src) as _s:
            n = len(_s.pages)
            if n != n_pages:
                raise ValueError(tr(
                    'Seitenzahl stimmt nicht: {p0} statt {p1} — die Datei wurde nicht gespeichert.'
                ).format(p0=n, p1=n_pages))
        if sel:
            blacken(sub_tmp, black_tmp, report)

            # The subset goes through in several concurrent runs where it is long
            # enough to be worth it. Ghostscript is single-threaded per document,
            # so the pages of one book were converted one core at a time no matter
            # how many the machine had; the ranges here are of black_tmp, which is
            # already only the pages that need converting.
            usable = True
            try:
                # errors="replace": Ghostscript writes its diagnostics in the system
                # locale, and a byte it could not decode used to raise UnicodeDecodeError
                # here — burying the actual failure under a decoding error.
                r = failed(run_chunked(
                    report,
                    lambda dest, first, last: _grey_cmd(gs_bin, black_tmp, dest, first, last),
                    made_tmp, len(sel), timeout=900))
            except pikepdf.PdfError:
                r, usable = None, False         # a part that cannot be read, see below
            except subprocess.TimeoutExpired:
                raise RuntimeError(tr(
                    "Ghostscript hat nach 15 Minuten nicht geantwortet und wurde "
                    "abgebrochen. Die PDF ist vermutlich beschädigt oder sehr groß."))
            if r is not None:
                raise RuntimeError((r.stderr or r.stdout or tr("Ghostscript-Fehler")).strip()[:400])
            if usable and (not os.path.exists(made_tmp) or os.path.getsize(made_tmp) == 0):
                raise RuntimeError(tr("Ghostscript hat keine Ausgabedatei erzeugt."))
            # Pages with a colour left and pages with faded text, by their number in
            # the document. A page that is converted again below gets a new verdict.
            # One page with an odd font can make Ghostscript stop in the middle of the
            # file and still report success. Then every page gets a run of its own.
            try:
                coloured, faded = ({sel[pos] for pos in found} for found in flatten_spots(
                    made_tmp, grey_tmp, black_tmp, report, photos)) if usable else (set(), set())
            except pikepdf.PdfError:
                logging.warning("grayscale: Ghostscript left an unreadable file")
                usable = False

            # ── Verify before anything is written ────────────────────────────────
            # Ghostscript exits 0 while blacking out a transparency group or a
            # soft-masked image. Nothing in the return code, the stderr or the page
            # count reveals it, and the result only shows up on paper. So every
            # converted page is compared against a greyscale render of the original
            # and no page that failed that comparison is ever written out.
            n_grey = len(sel)
            if usable:
                with pikepdf.open(grey_tmp) as _g:
                    n_grey = len(_g.pages)
            if n_grey != len(sel):
                raise ValueError(tr(
                    'Seitenzahl stimmt nicht: {p0} statt {p1} — die Datei wurde nicht gespeichert.'
                ).format(p0=n_grey, p1=len(sel)))
            report(tr("Konvertierte Seiten prüfen …"))
            # Hold the lock for the entire verify + retry phase. The verify and
            # retry functions each acquire the lock internally — RLock re-enters
            # without deadlock — but the render worker is blocked for the whole
            # phase, which is what eliminates the 10 s of contention that stretched
            # this from 7 s to 18 s. The user is watching a progress bar during a
            # conversion; a 5 s viewer freeze is fine there. gc.disable ensures
            # pdfium finalizers never fire on the GC thread (see _scan_pages).
            gc.disable()
            with _pdfium_lock:
                try:
                    # Verify needs to compare each converted page against the
                    # ORIGINAL of that same page. grey_tmp only contains the
                    # selected pages (positions 0..N-1), and so does sub_tmp —
                    # page pos in sub_tmp is the original of page pos in grey_tmp.
                    # Comparing against `src` directly would line up the WRONG
                    # original page whenever the selection isn't an identity map
                    # (e.g. sel={5,10,20} would compare original 0 vs converted 5),
                    # which can let a blacked-out page ship silently.
                    sub_to_orig = {pos: orig for orig, pos in orig_to_sub.items()}
                    sub_convertible = {orig_to_sub[i] for i in convertible}
                    sub_damaged = (
                        _verify_pages_intact(sub_tmp, grey_tmp, sub_convertible, report) if usable
                        else dict.fromkeys(sub_convertible, tr("Ghostscript-Fehler")))
                    # Map damaged results back to original page indices
                    damaged = {sub_to_orig[pos]: reason for pos, reason in sub_damaged.items()}

                    # Give the damaged ones a second chance. Isolating a page drops the
                    # surrounding transparency groups that trip Ghostscript up. Rather than
                    # spawning a separate Ghostscript process for every damaged page (23
                    # pages × 0.3 s each = 7 s of process overhead), all damaged pages are
                    # extracted into one temp PDF and converted in a single Ghostscript run.
                    # Pages that are STILL damaged after the batch get an individual retry.
                    if damaged and usable:
                        report(tr("Beschädigte Seiten isoliert nachkonvertieren …"))
                        fd, batch_tmp = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
                        fd, batch_grey = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
                        try:
                            damaged_sorted = sorted(damaged)
                            with pikepdf.open(sub_tmp) as pdf, pikepdf.Pdf.new() as batch:
                                for i in damaged_sorted:
                                    batch.pages.append(pdf.pages[orig_to_sub[i]])
                                carry_layers(pdf, batch)
                                batch.save(batch_tmp)
                            found = _grey_file(
                                gs_bin, batch_tmp, batch_grey, report, 900, photos)
                            if found is not None:
                                with pikepdf.open(batch_grey) as batch_result:
                                    if len(batch_result.pages) != len(damaged_sorted):
                                        raise ValueError("unexpected batch retry page count")
                                # batch_tmp positions align 1:1 with batch_grey
                                # positions (both built from damaged_sorted order) —
                                # see the sub_tmp comment above for why we can't
                                # compare against `src` directly here.
                                batch_damaged = _verify_pages_intact(
                                    batch_tmp, batch_grey, set(range(len(damaged_sorted))), report)
                                for pos in range(len(damaged_sorted)):
                                    if pos not in batch_damaged:
                                        orig = damaged_sorted[pos]
                                        batch_repaired[orig] = pos
                                for i in batch_repaired:
                                    damaged.pop(i, None)
                                    for pages, now in zip((coloured, faded), found):
                                        pages.discard(i)
                                        if batch_repaired[i] in now:
                                            pages.add(i)
                        except Cancelled:
                            raise
                        except Exception:
                            logging.exception("grayscale: batch retry failed")
                        finally:
                            unlink(batch_tmp)

                    # Still-damaged pages get an individual retry as a last resort.
                    for i in sorted(damaged):
                        report(tr('Seite {p0} erneut versuchen …').format(p0=i + 1))
                        fixed = _grey_retry_page(gs_bin, sub_tmp, orig_to_sub[i], report, photos)
                        if fixed:
                            repaired[i], found = fixed
                            for pages, now in zip((coloured, faded), found):
                                pages.discard(i)
                                if now:
                                    pages.add(i)
                    for i in repaired:
                        damaged.pop(i, None)
                finally:
                    gc.collect(); gc.enable()

        # A font that is not in the file can come out as other letters.
        doubtful = sorted(convertible - set(damaged))
        if doubtful and _lacks_a_font(sub_tmp):
            doubtful = [i for i in doubtful if _lacks_a_font(sub_tmp, orig_to_sub[i])]
        else:
            doubtful = []
        for path, position in ((grey_tmp, orig_to_sub), (batch_grey, batch_repaired)):
            pages = [i for i in doubtful if i not in repaired
                     and (i in batch_repaired) == (position is batch_repaired)]
            if pages:
                wrong = garbled(gs_bin, sub_tmp, [orig_to_sub[i] for i in pages],
                                path, [position[i] for i in pages], report)
                for i in pages:
                    if orig_to_sub[i] in wrong:
                        damaged[i] = tr("Ghostscript-Fehler")
                        batch_repaired.pop(i, None)

        # The pages that stay in colour. Compared like the others, although only
        # their text was touched: what fails goes out as it was.
        text_changed, text_left, broken = [], [], {}
        others = set(range(n)) - convertible
        if text and others:
            report(tr("Text auf Farbseiten …"))
            fd, text_tmp = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
            text_changed, text_left = recolour_text(src, text_tmp, others, text, overprint, report)
            broken = _verify_pages_intact(src, text_tmp, set(text_changed), report)
            text_left = sorted(set(text_left) | set(broken))
            text_changed = sorted(set(text_changed) - set(broken))

        report(tr("Seiten zusammenstellen …"))
        # ExitStack closes whatever was opened even if the second open throws —
        # the old shape opened src_pdf outside the try, so a bad Ghostscript
        # output leaked the source document's handle.
        with contextlib.ExitStack() as stack:
            src_pdf = stack.enter_context(pikepdf.open(src))
            # Validate again before assembly in case the source changed while
            # Ghostscript or the visual checks were running.
            if len(src_pdf.pages) != n:
                raise ValueError(tr(
                    'Seitenzahl stimmt nicht: {p0} statt {p1} — die Datei wurde nicht gespeichert.'
                ).format(p0=len(src_pdf.pages), p1=n))
            out_pdf = (stack.enter_context(pikepdf.open(text_tmp)) if text_changed else src_pdf)
            grey_pdf = stack.enter_context(pikepdf.open(grey_tmp)) if sel and usable else None
            batch_grey_pdf = (stack.enter_context(pikepdf.open(batch_grey))
                             if batch_repaired else None)
            fixed_pdfs = {i: stack.enter_context(pikepdf.open(p))
                          for i, p in repaired.items()}
            n_conv = 0
            for i in range(n):
                report.check()
                page = out_pdf.pages[i]
                if i in broken:
                    replace_drawing(out_pdf, page, src_pdf, src_pdf.pages[i], moved=False)
                if i in fixed_pdfs:
                    made, at = fixed_pdfs[i], 0
                elif i in batch_repaired and batch_grey_pdf is not None:
                    made, at = batch_grey_pdf, batch_repaired[i]
                elif i in convertible and i not in damaged:
                    made, at = grey_pdf, orig_to_sub[i]
                else:
                    # Anything damaged or unselected keeps the original
                    # exactly — a colour page is a nuisance, a black one is a reprint.
                    continue
                if not fits(page, made.pages[at]):
                    damaged[i] = tr("andere Größe")
                    continue
                replace_drawing(out_pdf, page, made, made.pages[at])
                if not grey_marks(out_pdf, page):
                    coloured.add(i)
                n_conv += 1
            if n_conv:
                join_layers(out_pdf)
                drop_what_is_no_longer_true(out_pdf)
            # Save beside the target and rename over it, so a failure part way
            # through cannot leave a half-written PDF for the app to open.
            tmp_fd, out_tmp = tempfile.mkstemp(
                suffix=".pdf", dir=os.path.dirname(os.path.abspath(out)))
            os.close(tmp_fd)
            try:
                out_pdf.save(out_tmp, fix_metadata_version=False)
                report.check()
                if _stat_key(src) != revision:
                    raise ValueError(tr("Eine Quelldatei wurde während der Vorbereitung geändert."))
                publish_staged(out_tmp, out)
            except Exception:
                with contextlib.suppress(OSError): os.remove(out_tmp)
                raise
        msg = (f"{n_conv} {tr('Seite(n) konvertiert (vektorbasiert)')}, "
               f"{n - n_conv - len(text_changed)} {tr('unverändert')}")
        done = [] if not n_conv else [
            tr("1 Seite ist jetzt grau.") if n_conv == 1
            else tr("{p0} Seiten sind jetzt grau.").format(p0=n_conv)]
        if text_changed:
            done.append(tr("Auf 1 Farbseite wurde nur der Text geändert.")
                        if len(text_changed) == 1
                        else tr("Auf {p0} Farbseiten wurde nur der Text geändert.").format(
                            p0=len(text_changed)))
        notes = [] if notes is None else notes
        notes.append((" ".join(done) or tr("Keine Seite wurde geändert."), ()))

        def warn(text, pages=()):
            nonlocal msg
            msg += "\n⚠  " + text
            notes.append((text, sorted(pages)))

        if text_changed:
            msg += "\n" + tr("Auf Seite {p0} wurde nur der Text geändert.").format(
                p0=_positions_to_str([i + 1 for i in text_changed]))
        if text_left:
            warn(tr("Auf Seite {p0} blieb Text, wie er war: Er hat ein Muster oder "
                    "eine Farbe, die sich nicht sicher ändern lässt.").format(
                        p0=_positions_to_str([i + 1 for i in text_left])), text_left)
        if batch_repaired or repaired:
            total_retry = len(batch_repaired) + len(repaired)
            msg += "  — " + tr(
                '{p0} Seite(n) einzeln nachkonvertiert.').format(p0=total_retry)
        if damaged:
            # Loud and specific: these pages are still in colour, on purpose,
            # and the operator has to know which ones before the job goes out.
            detail = ", ".join(f"{i + 1} ({why})" for i, why in sorted(damaged.items()))
            msg += ("\n⚠  " + tr(
                'ACHTUNG: {p0} Seite(n) wurden bei der Konvertierung beschädigt '
                'und blieben deshalb unverändert farbig: {p1}').format(
                    p0=len(damaged), p1=detail))
            notes.append((
                tr("Seite {p0} blieb farbig: Beim Umwandeln wäre sie beschädigt worden.").format(
                    p0=min(damaged) + 1) if len(damaged) == 1
                else tr("Seiten {p0} blieben farbig: Beim Umwandeln wären sie beschädigt "
                        "worden.").format(p0=_positions_to_str([i + 1 for i in sorted(damaged)])),
                sorted(damaged)))
        coloured, faded = (sorted(pages - set(damaged)) for pages in (coloured, faded))
        if signed and (n_conv or text_changed):
            warn(tr("Die digitale Unterschrift gilt für die neue Datei nicht mehr."))
        if pdfx and (n_conv or text_changed):
            warn(tr("Die Datei war PDF/X. Das Druckprofil ist noch darin, aber bitte "
                    "neu als PDF/X exportieren, bevor sie in die Druckerei geht."))
        if coloured:
            warn(tr("Nicht nur Schwarz auf Seite {p0}: Dort ist noch eine Farbe "
                    "übrig, die nicht umgewandelt werden konnte.").format(
                        p0=_positions_to_str([i + 1 for i in coloured])), coloured)
        if faded:
            warn(tr("Schwarzer Text auf Seite {p0} ist nicht mehr ganz schwarz. "
                    "Bitte vor dem Druck ansehen.").format(
                        p0=_positions_to_str([i + 1 for i in faded])), faded)
        return out, msg
    finally:
        unlink(*repaired.values(), text_tmp, grey_tmp, sub_tmp, black_tmp, made_tmp,
               batch_tmp, batch_grey)


class GrayscalePanel(BasePanel):
    TITLE         = "Graustufen"
    ICON, INK     = "gauge", "y"
    NEEDS_DOCUMENT = True
    SUBTITLE      = "Farbseiten umwandeln"
    RUN_LABEL     = "Umwandeln …"
    # The page manager's column, whose other side this is.
    OPTIONS_WIDTH = 296

    pages_requested = pyqtSignal()

    def _setup(self):
        right_w = self.setup_split_view()
        self.use_side_switch(PagesSwitch(grey=True))
        self._switch.pages.clicked.connect(self.pages_requested)
        self._count_label = make_label("", dim=True)
        self._footer_rows.insertWidget(0, self._count_label)
        self._pale_note = _Note(self.show_place)
        self._lost_note = _Note(self.show_place)
        for note in (self._pale_note, self._lost_note):
            self._footer_rows.insertWidget(0, note)

        self._preview_scroll = QScrollArea()
        self._preview_scroll.setWidgetResizable(True)
        self._preview_scroll.setFrameShape(QFrame.Shape.NoFrame)
        use_slim_scrollbars(self._preview_scroll)
        self._grid = GreyGrid()
        self._grid.clicked.connect(self._toggle_manual)
        self._preview_scroll.setWidget(self._grid)
        self._grid_navigation = GridNavigation(self._preview_scroll, self._grid)
        self._original = self._grid_navigation.add_tool(
            "eye", tr("Original zum Vergleich zeigen"))
        self._original.toggled.connect(self._show_original)
        preview_row = QHBoxLayout()
        preview_row.setContentsMargins(0, 0, 0, 0)
        preview_row.setSpacing(0)
        preview_row.addWidget(self._preview_scroll, 1)
        preview_row.addWidget(BookmarkColumn())
        preview_row.addWidget(self._grid_navigation)
        right_w.layout().addLayout(preview_row, 1)

        self._gs_statusbar = PreviewStatusBar()
        self._status = self._gs_statusbar.add_label()
        right_w.layout().addWidget(self._gs_statusbar)
        self._update_pages()
        self._apply_theme()

    def build_ui(self, layout):
        self._page_data    = []
        self._grey_pages   = set()
        self._manual_sel   = set()
        self._manual_skip  = set()
        self._range_start  = None    # first page of a range being chosen
        self._already_grey = set()
        self._found        = _Scan([], set())
        self._result_said  = None    # the last result and what was said about it
        self._scanned_document = None       # the document in front when it was scanned
        self._shares       = []      # how much of each page is coloured
        self._only_text    = set()   # pages that are coloured by their text alone
        self._lost         = set()   # pages that turn grey and lose real colour
        # (mode, overprint) -> pages whose text would change, None while unknown.
        self._texts        = {}
        self._wants_texts  = False
        self._scanned_path = ""
        self._scan_source  = ""      # the file the cards show
        self._scanned_revision = None
        self._scanning     = False
        # Dragging a slider re-classifies every page and repaints every card.
        # Measured on a 300-page document that is 132 ms of GUI thread per step
        # of the handle, and a handle emits one step per pixel of travel — so
        # dragging one slider across the sidebar froze the window for five
        # seconds and did the whole job forty times to arrive at one answer.
        # The number beside the handle still follows it exactly; only the work
        # waits for the handle to come to rest.
        self._settle_timer = QTimer(self)
        self._settle_timer.setSingleShot(True)
        self._settle_timer.timeout.connect(self._on_setting_changed)
        # One timer for "scan the document again", shared by the two things
        # that ask for it, so a newly opened file cannot start two scans.
        self._rescan_timer = QTimer(self)
        self._rescan_timer.setSingleShot(True)
        self._rescan_timer.timeout.connect(self._rescan)

        self._text_timer = QTimer(self)
        self._text_timer.setSingleShot(True)
        self._text_timer.timeout.connect(self._find_texts)

        for kind, colour, title in (("colour", "colour_hand", tr("Farbseiten")),
                                    ("grey", "grey_hand", tr("Graustufenseiten"))):
            head = QHBoxLayout()
            head.setSpacing(7)
            head.addWidget(_KeySquare(colour))
            name = QLabel(title)
            name.setObjectName("sectionLabel")
            head.addWidget(name, 1)
            count = make_label("", dim=True)
            count.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
            count.setWordWrap(False)
            head.addWidget(count)
            layout.addLayout(head)
            field = QLineEdit()
            field.setPlaceholderText(tr("keine"))
            field.setAccessibleName(title)
            field.editingFinished.connect(lambda kind=kind: self._pages_typed(kind))
            layout.addWidget(field)
            setattr(self, f"_{kind}_field", field)
            setattr(self, f"_{kind}_count", count)

        # Each mode carries its own sliders right below it. The threshold used
        # to be one slider for both, and the number does a different job in
        # each: "the page is colour if any pixel is this far from grey" versus
        # "a pixel this far from grey counts towards the percentage". A
        # position tuned for one mode was quietly re-deciding the other.
        grp = QGroupBox(tr("Wann gilt eine Seite als Farbseite?"))
        gl = QVBoxLayout(grp)
        gl.setSpacing(5)
        self.mode_single = QRadioButton(tr("1 farbiger Pixel = Farbseite"))
        self.mode_ratio  = QRadioButton(tr("Nach Anteil farbiger Pixel"))
        self.mode_ratio.setChecked(True)
        self._thresholds = {}
        gl.addWidget(self.mode_single)
        self._single_box = self._under(gl)
        self._add_threshold("single", self._single_box)
        gl.addSpacing(4)
        gl.addWidget(self.mode_ratio)
        self._ratio_box = self._under(gl)
        self.ratio = QSlider(Qt.Orientation.Horizontal)
        self.ratio.setRange(1, 5000)
        self.ratio.setValue(300)
        self.ratio_lbl = self._slider_head(
            self._ratio_box, tr("Farbseite ab einem Anteil von"), _ratio_percent(300))
        self.ratio.valueChanged.connect(self._on_slider_moved)
        # The ends of the scale are read off the slider rather than written out
        # again beside it, so they cannot drift from what it does. Written out,
        # the low end said 0.05 % where the slider bottoms out at 0.005 % — ten
        # times apart, on the control that decides how much colour a page may
        # carry before it costs a colour click.
        self._ratio_box.layout().addLayout(_slider_row(
            _ratio_percent(self.ratio.minimum()), self.ratio,
            _ratio_percent(self.ratio.maximum())))
        self._add_threshold("ratio", self._ratio_box)
        self._single_box.setEnabled(False)
        self.mode_single.toggled.connect(self._on_mode_changed)
        layout.addWidget(grp)

        text = QGroupBox(tr("Text auf Farbseiten"))
        tl = QVBoxLayout(text)
        tl.setSpacing(6)
        self.text_mode = QComboBox()
        self.text_mode.setAccessibleName(tr("Text auf Farbseiten"))
        for mode, name, _what in _TEXT_CHOICES:
            self.text_mode.addItem(tr(name), mode)
        tl.addWidget(self.text_mode)
        self._text_what = make_label("", dim=True)
        self._text_what.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        tl.addWidget(self._text_what)
        self.overprint = QCheckBox(tr("Schwarz über Farbe drucken (Offset)"))
        self.overprint.setToolTip(tr(
            "Für Offsetdruck: So entstehen keine hellen Ränder um die Buchstaben, wenn die "
            "Farben nicht genau übereinander liegen."))
        tl.addWidget(self.overprint)
        self._text_chosen()
        self.text_mode.currentIndexChanged.connect(self._on_text_changed)
        self.overprint.toggled.connect(self._on_text_changed)
        layout.addWidget(text)

        self._photo_group = QGroupBox(tr("Graustufenseiten"))
        pl = QVBoxLayout(self._photo_group)
        pl.setSpacing(1)
        self.photos = QSlider(Qt.Orientation.Horizontal)
        self.photos.setRange(-5, 5)
        self.photos.setAccessibleName(tr("Helligkeit der Bilder"))
        self._photos_label = self._slider_head(self._photo_group, tr("Helligkeit der Bilder"), "0")
        pl.addLayout(_slider_row(tr("Dunkler"), self.photos, tr("Heller")))
        self.photos.valueChanged.connect(self._on_photos_changed)
        layout.addWidget(self._photo_group)

        hand = QGroupBox(tr("Von Hand festlegen"))
        hl = QVBoxLayout(hand)
        hl.setSpacing(3)
        self._key_labels = []
        how = QGridLayout()
        how.setHorizontalSpacing(8)
        how.setVerticalSpacing(3)
        for line, (keys, result) in enumerate((
                (tr("Klick"), tr("immer <b>grau</b>")),
                (tr("Strg + Klick"), tr("immer <b>farbig</b>")),
                (tr("Umschalt + 2 Klicks"), tr("Bereich <b>grau</b>")),
                (tr("Strg + Umschalt + 2 Klicks"), tr("Bereich <b>farbig</b>")),
                (tr("Noch ein Klick"), tr("automatisch")))):
            key_label = QLabel(keys)
            self._key_labels.append(key_label)
            how.addWidget(key_label, line, 0)
            how.addWidget(make_label(result, dim=True), line, 1)
        how.setColumnStretch(1, 1)
        hl.addLayout(how)
        self._reset_button = QPushButton(tr("Alles wieder automatisch"))
        self._reset_button.setObjectName("secondaryBtn")
        self._reset_button.clicked.connect(self._reset_by_hand)
        hl.addSpacing(5)
        hl.addWidget(self._reset_button)
        layout.addWidget(hand)
        AppState.get().pdf_changed.connect(self._on_pdf_changed)

    def _wrap_what_is_too_long(self):
        # The column keeps its width. With a wide system font its longest lines were
        # cut off at the right; only then do they take a second line.
        if self._tool_scroll.widget().minimumSizeHint().width() > \
                self._tool_scroll.viewport().width():
            self.overprint.setText(self.overprint.text().replace(" (", "\n("))
            for label in self._key_labels:
                label.setWordWrap(True)

    @staticmethod
    def _under(layout):
        """What belongs to the mode above it, indented below its name."""
        box = QWidget()
        box.setObjectName("subOption")
        inner = QVBoxLayout(box)
        inner.setContentsMargins(25, 0, 0, 0)
        inner.setSpacing(1)
        layout.addWidget(box)
        return box

    @staticmethod
    def _slider_head(box, text, value):
        head = QHBoxLayout()
        head.addWidget(make_label(text, dim=True), 1)
        label = QLabel(value)
        head.addWidget(label)
        box.layout().addLayout(head)
        return label

    def _add_threshold(self, mode, box):
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(1, 80)
        slider.setValue(_DEFAULT_THR)
        label = self._slider_head(box, tr("Ab wann ein Pixel als farbig zählt"),
                                  str(_DEFAULT_THR))
        slider.valueChanged.connect(self._on_slider_moved)
        box.layout().addLayout(_slider_row(tr("Streng"), slider, tr("Tolerant")))
        self._thresholds[mode] = slider, label

    @property
    def thr(self):
        """The threshold of the mode that is switched on."""
        return self._thresholds["ratio" if self.mode_ratio.isChecked() else "single"][0]

    @property
    def thr_lbl(self):
        return self._thresholds["ratio" if self.mode_ratio.isChecked() else "single"][1]

    def _on_mode_changed(self):
        ratio = self.mode_ratio.isChecked()
        self._ratio_box.setEnabled(ratio)
        self._single_box.setEnabled(not ratio)
        # A radio is one click, so it applies straight away.
        self._on_setting_changed()

    # ── Text on pages that stay in colour ─────────────────────────────────────

    def _text_key(self):
        mode = self.text_mode.currentData()
        return mode, bool(mode) and self.overprint.isChecked()

    def _text_pages(self, colour):
        """Those of the `colour` pages whose text changes, None if not known."""
        if self._text_key()[0] is None:
            return set()
        found = self._texts.get(self._text_key())
        return None if found is None else colour & found

    def _text_chosen(self):
        self._text_what.setText(tr(_TEXT_CHOICES[self.text_mode.currentIndex()][2]))
        self.overprint.setEnabled(self.text_mode.currentData() is not None)

    def _on_text_changed(self, _value=None):
        self._text_chosen()
        self._on_setting_changed()
        self._find_texts()

    def _find_texts(self):
        """Look on which pages the chosen text is, unless that is known."""
        key = self._text_key()
        if key[0] is None or key in self._texts or not self._page_data:
            return
        if self._scanning or getattr(self, "_async_running", False):
            self._wants_texts = True        # see _busy_changed()
            return
        src, revision = self._scanned_path, self._scanned_revision
        pages = set(range(len(self._page_data))) - self._already_grey
        document = self._scanned_document
        coloured = {i for i in pages if _hist_stats(self._page_data[i], 1)[0] > 1}
        preview = key[0] == "grey" and not self._found.text_copy
        # Also the answer if it is stopped: asked once, and not again and again.
        self._texts[key] = None

        def work(report):
            changed, hists, copy = (with_grey_text(src, pages, coloured, _SCAN_SCALE, report)
                                    if preview else (frozenset(), {}, None))
            if copy:
                # Known from here on, so that it goes with its tab, or at the end
                # of the program, even if nobody takes this result any more.
                _remember_snapshot((document, "grey text", copy), copy)
            if key != ("grey", False):
                changed = frozenset(recolour_text(src, None, pages, *key, report)[0])
            return changed, hists, copy

        def found(result):
            changed, hists, copy = result
            if (src, revision) != (self._scanned_path, self._scanned_revision):
                if copy:
                    _forget_snapshot((document, "grey text", copy))
                return
            self._texts[key] = changed
            if copy:
                self._found = self._found._replace(text_hists=hists, text_copy=copy)
            self._reclassify()
            self._repeat_result()

        try:
            self.run_async(
                work, on_done=found, busy_label="Text wird gesucht …", source_paths=(src,))
        except (ValueError, RuntimeError, OSError) as exc:
            self.log.log(str(exc), error=True)

    def _on_photos_changed(self, value):
        self._photos_label.setText(f"{value:+d}".replace("-", "−") if value else "0")
        self._grid.set_photos(value / self.photos.maximum())

    def _show_original(self, original):
        self._grid.set_original(original)
        self._original.set_sign("eye", tr("Ergebnis zeigen") if original
                                else tr("Original zum Vergleich zeigen"))
        self._update_pages()

    def hideEvent(self, event):
        self._original.setChecked(False)
        super().hideEvent(event)

    def _on_slider_moved(self, _value=None):
        """The handle moved: show the number now, do the work when it stops."""
        self._update_slider_labels()
        self._settle_timer.start(_SETTLE_MS)

    def _update_slider_labels(self):
        for slider, label in self._thresholds.values():
            label.setText(str(slider.value()))
        self.ratio_lbl.setText(_ratio_percent(self.ratio.value()))

    def _on_setting_changed(self, _value=None):
        """Apply what the controls now say, whatever put them there."""
        self._settle_timer.stop()
        self._update_slider_labels()
        if self._page_data:
            self._reclassify()

    def _on_pdf_changed(self, path):
        if not path:
            self._rescan_timer.stop()
            self._forget_pages()
            self._scanned_path = ""
            self._scanned_revision = None
            self._grid.set_pages("", ())
            self._update_pages()
        elif self.isVisible():
            self._rescan_timer.start(300)

    def _forget_pages(self):
        self._page_data.clear()
        self._grey_pages.clear()
        self._manual_sel.clear()
        self._manual_skip.clear()
        self._already_grey = set()
        self._range_start = None
        self._grid.set_grey_text("", ())
        if self._found.text_copy:
            _forget_snapshot((self._scanned_document, "grey text", self._found.text_copy))
        self._found = _Scan([], set())
        self._shares, self._texts = [], {}
        self._only_text, self._lost = set(), set()

    def showEvent(self, e):
        super().showEvent(e)
        self._wrap_what_is_too_long()
        if AppState.get().current_pdf and (
                self._scanned_path != self.current_pdf() or not self._page_data):
            self._rescan_timer.start(200)

    def _rescan(self):
        """Scan the current document, or come back to it once the tool is free.

        A conversion still running when another document was opened used to end
        up in run_async's "Vorgang läuft bereits", raised inside a QTimer
        callback where nothing turns it into a log line — so it surfaced as a
        traceback on the unhandled-exception hook, and the new document was
        never scanned at all.
        """
        if self._scanning or getattr(self, "_async_running", False):
            self._rescan_timer.start(1000)
            return
        self._scan()

    def _reclassify(self):
        thr = self.thr.value(); use_ratio = self.mode_ratio.isChecked()
        min_ratio = self.ratio.value() / 20000.0
        all_text = self.text_mode.currentData() == "grey"

        def look(hist):
            max_diff, colour_ratio = _hist_stats(hist, thr)
            return colour_ratio, (colour_ratio >= min_ratio) if use_ratio else (max_diff > thr)

        self._grey_pages.clear()
        self._only_text.clear(); self._lost.clear()
        self._shares = []
        for i, hist in enumerate(self._page_data):
            share, is_colour = look(hist)
            self._shares.append(share)
            text_hist = self._found.text_hists.get(i)
            if is_colour and text_hist is not None and not look(text_hist)[1]:
                self._only_text.add(i)
                is_colour = not all_text        # nothing else on it is coloured
            if not is_colour:
                self._grey_pages.add(i)
                # Text that was meant to turn grey is no loss.
                left = text_hist if all_text and text_hist is not None else hist
                if _hist_stats(left, max(thr, _LOST_COLOUR))[1] >= _LOST_SHARE:
                    self._lost.add(i)
        self._update_pages()

    def show_place(self, position, box=None):
        self._grid.scroll_to(position)

    def shown_position(self):
        return (self._grid_navigation.seen() or (0, 0))[0]

    def _build_preview(self, n_pages):
        """The cards are there before the scan starts, numbered, so that there
        is something to look at and to click on while it works."""
        self._grid.set_pages(self._scan_source, [
            source_page_index(AppState.get().page_model, pos, self._scan_source)
            for pos in range(n_pages)])

    # ── What becomes of each page ─────────────────────────────────────────────

    def _look(self, i):
        """The order is the precedence: an already-grey page is left alone
        whatever else is set, and an explicit choice beats the scan's."""
        if i in self._already_grey: return "already"
        if i in self._manual_skip:  return "colour_hand"
        if i in self._manual_sel:   return "grey_hand"
        if i in self._grey_pages:   return "grey"
        return "colour"

    def _caption(self, i, text_pages):
        """What stands below a page: what becomes of it, and why."""
        look = self._look(i)
        if look == "already":
            return tr("schon grau")
        if look in ("grey", "grey_hand"):
            hand = look == "grey_hand"
            if i in self._found.pale:
                return tr("immer grau, Text blass") if hand else tr("wird grau, Text blass")
            if hand:
                return tr("immer grau")
            return (tr("wird grau, {p0} % Farbe").format(p0=_share_text(self._shares[i]))
                    if i in self._lost else tr("wird grau"))
        hand = look == "colour_hand"
        if i in (text_pages or ()):
            if self.text_mode.currentData() == "grey":
                return tr("immer farbig, Text grau") if hand else tr("farbig, Text grau")
            return tr("immer farbig, Text schwarz") if hand else tr("farbig, Text schwarz")
        if hand:
            return tr("immer farbig")
        if i in self._only_text:
            return tr("farbig, nur Text")
        if i >= len(self._shares):
            return tr("bleibt farbig")
        return tr("bleibt farbig, {p0} %").format(p0=_share_text(self._shares[i]))

    @staticmethod
    def _note_text(pages, one, many):
        return (one.format(p0=_positions_to_str([i + 1 for i in sorted(pages)]))
                if len(pages) <= 3 else many.format(p0=len(pages)))

    def _to_convert(self):
        return (self._grey_pages | self._manual_sel) - self._manual_skip - self._already_grey

    def _update_pages(self):
        """Show the present decision: frames, fields, numbers, button."""
        total = len(self._page_data)
        converted = self._to_convert()
        grey = converted | self._already_grey
        colour = set(range(total)) - grey
        text_pages = self._text_pages(colour)
        if total and total == self._grid.row_geometry()[1]:
            self._grid.set_looks([self._look(i) for i in range(total)],
                                 [self._caption(i, text_pages) for i in range(total)])
            self._grid.set_grey_text(
                self._found.text_copy or "",
                text_pages or () if self.text_mode.currentData() == "grey" else ())
        self._grid.set_range_start(self._range_start)
        for kind, pages in (("colour", colour), ("grey", grey)):
            field = getattr(self, f"_{kind}_field")
            field.setText(_positions_to_str([i + 1 for i in sorted(pages)]))
            field.setToolTip(field.text())
            field.setCursorPosition(0)
            field.setModified(False)
            field.setEnabled(total > 0)
            getattr(self, f"_{kind}_count").setText(_pages(len(pages)) if total else "")
        self._reset_button.setEnabled(bool(self._manual_sel or self._manual_skip))
        says = [] if not total else [
            tr("1 Seite wird grau.") if len(converted) == 1
            else tr("{p0} Seiten werden grau.").format(p0=len(converted))]
        if total and text_pages is not None and self.text_mode.currentData():
            says.append(tr("Auf 1 Farbseite ändert sich nur der Text.") if len(text_pages) == 1
                        else tr("Auf {p0} Farbseiten ändert sich nur der Text.").format(
                            p0=len(text_pages)))
        self._count_label.setText("\n".join(says))
        self._photo_group.setEnabled(bool(converted))
        lost = {i for i in converted & self._lost if self._look(i) == "grey"}
        self._lost_note.say(self._note_text(
            lost, tr("Auf Seite {p0} geht Farbe verloren."),
            tr("Auf {p0} Seiten geht Farbe verloren.")), lost)
        pale = converted & self._found.pale
        self._pale_note.say(self._note_text(
            pale, tr("Auf Seite {p0} wird Text sehr blass."),
            tr("Auf {p0} Seiten wird Text sehr blass.")), pale)
        if not getattr(self, "_async_running", False):
            self.run_btn.setEnabled(self._can_run())
        if not total:
            self._status.clear()
            return
        parts = [_pages(total), f"{tr('SW')}: {len(grey)}", f"{tr('Farbe')}: {len(colour)}"]
        if self._original.isChecked():
            parts.append(tr("Original vor dem Umwandeln"))
        if self._range_start is not None:
            parts.append(tr("Bereich ab Seite {p0}: jetzt die letzte Seite anklicken").format(
                p0=self._range_start + 1))
        self._status.setText("  ·  ".join(parts))

    def _can_run(self):
        # Before the scan nothing is known, and running does the scan.
        if not self._page_data or self._to_convert():
            return True
        pages = self._text_pages(set(range(len(self._page_data))) - self._already_grey)
        return pages is None or bool(pages)

    def _set_by_hand(self, pages, grey):
        """`grey`: True, False, or None for what Trimwerk finds by itself."""
        for i in set(pages) - self._already_grey:
            self._manual_sel.discard(i)
            self._manual_skip.discard(i)
            if grey is not None:
                (self._manual_sel if grey else self._manual_skip).add(i)

    def _reset_by_hand(self):
        self._manual_sel.clear()
        self._manual_skip.clear()
        self._range_start = None
        self._update_pages()

    def _toggle_manual(self, idx, modifiers=Qt.KeyboardModifier.NoModifier):
        """A click makes a page grey, with Ctrl colour, and the same click once
        more leaves it to Trimwerk again. Shift takes the first and then the last
        page of a range."""
        if not self._page_data:
            return      # still being looked at; the answer would be thrown away
        grey = not modifiers & Qt.KeyboardModifier.ControlModifier
        if not modifiers & Qt.KeyboardModifier.ShiftModifier:
            self._range_start = None
            again = idx in (self._manual_sel if grey else self._manual_skip)
            self._set_by_hand([idx], None if again else grey)
        elif self._range_start is None:
            self._range_start = idx
        else:
            first, last = sorted((self._range_start, idx))
            self._set_by_hand(range(first, last + 1), grey)
            self._range_start = None
        self._update_pages()

    def _pages_typed(self, kind):
        """Pages written into a field move there. What Trimwerk finds by itself
        needs no mark by hand."""
        field = getattr(self, f"_{kind}_field")
        if not field.isModified() or not self._page_data:
            return
        total = len(self._page_data)
        text = field.text().strip()
        listed = set(_parse_positions(text, total))
        if text and not listed:
            self._update_pages()        # not a list of pages: back to what it was
            return
        for i in range(total):
            grey = (i in listed) == (kind == "grey")
            self._set_by_hand([i], None if grey == (i in self._grey_pages) else grey)
        self._range_start = None
        self._update_pages()

    def _enter_pressed(self):
        # Enter in one of the fields means the pages in it, not the conversion.
        for kind in ("colour", "grey"):
            if getattr(self, f"_{kind}_field").hasFocus():
                self._pages_typed(kind)
                return
        super()._enter_pressed()

    def _scan(self, then=None):
        """Analyse every page, off the GUI thread.

        `then` is called on the GUI thread once the results are in, which is how
        Ausführen gets its classification when nothing has been scanned yet.

        This used to run inline with QApplication.processEvents() between pages.
        Every page is rendered at full size to build its colour histogram —
        about seven seconds each on a heavy vector page, 58 for eight of them,
        and the window could not repaint or be closed for any of it.
        """
        if self._scanning:
            return
        try: src = self.require_pdf()
        except (ValueError, RuntimeError, OSError) as e:
            self.log.log(str(e), error=True); return
        self.log.clear_log()
        self._forget_pages()
        self._scan_source = src

        # The page model already knows the displayed snapshot's count. Opening
        # pdfium here could queue behind a complex render and hold up the very
        # numbered cards that are supposed to appear while work is pending.
        state = AppState.get()
        model = state.page_model
        if model is not None:
            n = len(model.order)
        else:
            try:
                with _pdfium_lock:
                    doc = _open_pdf(src)
                    try: n = len(doc)
                    finally: doc.close()
            except Exception as e:
                logging.exception("grayscale: could not open the document")
                self.log.log(str(e), error=True); return
        self._build_preview(n)
        self._update_pages()

        self._scanning = True
        thr = self.thr.value()
        document = (state.current_pdf, model)
        revision = _stat_key(src)
        try:
            self.run_async(
                lambda report: _scan_pages(src, thr, report),
                on_done=lambda result: self._scan_done(src, document, result, then, revision),
                on_error=self._scan_failed,
                busy_label="Seiten analysieren …",
                source_paths=(src,),
            )
        except (ValueError, RuntimeError, OSError) as exc:
            self._scanning = False
            self.log.log(str(exc), error=True)

    def _busy_changed(self, busy):
        # Cancellation has no done/error callback. Without clearing this on
        # every completion, a stopped scan prevents all later scans from starting.
        if not busy:
            self._scanning = False
            if self._wants_texts:
                self._wants_texts = False
                self._text_timer.start(0)

    def _scan_done(self, src, document, result, then=None, revision=None):
        self._scanning = False
        # Document tabs stay usable during a scan. Discard a result for a
        # different tab, especially a scan requested as part of conversion.
        state = AppState.get()
        if document != (state.current_pdf, state.page_model):
            return
        if revision is None or _stat_key(src) != revision:
            self.log.log(tr("Eine Quelldatei wurde während der Vorbereitung geändert."),
                         error=True)
            self._rescan_timer.start(300)
            return
        self._found = found = _Scan(*result)
        self._scanned_document = document[0]
        self._page_data[:] = found.hists
        self._already_grey = found.already
        self._texts = {}
        self._grid.set_photos(self.photos.value() / self.photos.maximum(), found.photos)
        self._reclassify()
        self._scanned_path = src
        self._scanned_revision = revision
        self._repeat_result()
        if then is None:
            self._text_timer.start(0)
        if then is not None:
            # Next event-loop turn, not straight away: the job's `finished`
            # signal is already queued behind us, and it re-enables the run
            # button. Starting the conversion before that lands would have it
            # re-enabled while the conversion is running.
            def continue_conversion():
                if document == (state.current_pdf, state.page_model):
                    then()
            QTimer.singleShot(0, continue_conversion)

    def _scan_failed(self, exc):
        # Always clear it: an error escaping the scan used to leave the flag
        # set, and then no later scan would ever run for the rest of the
        # session — the tool just quietly stopped updating.
        self._scanning = False
        logging.error("grayscale scan failed: %s", exc)
        self.log.log(str(exc), error=True)

    def _run_action(self):
        src = self.require_pdf()
        if (self._scanned_path != src or not self._page_data
                or self._scanned_revision != _stat_key(src)):
            # Nothing analysed yet. Scan first and convert when it comes back —
            # the conversion needs the classification the scan produces.
            self._scan(then=self._convert_after_scan)
            return None
        return self._convert()

    def _convert_after_scan(self):
        try:
            # Recheck the snapshot: page-manager edits can occur while the
            # scan runs, without changing the document tab or model object.
            self._run_action()
        except (ValueError, RuntimeError) as e:
            # Raised from a timer callback rather than from _run_action, so
            # _safe_run is not there to turn it into a log line.
            self.log.log(str(e), error=True)
        except Exception as e:
            # Nothing may escape from here. This is a QTimer callback, and an
            # exception leaving one goes to the unhandled-exception hook rather
            # than to the user, who is left looking at a tool that did nothing.
            logging.exception("greyscale: conversion after the scan failed")
            self.log.log(str(e), error=True)

    def _convert(self):
        src = self.require_pdf()
        if not self._page_data:
            raise ValueError(tr("Bitte zuerst eine PDF öffnen."))
        if not self._grey_pages and not self._manual_sel:
            self._reclassify()
        pages_to_convert = self._to_convert()
        if not self._can_run():
            raise ValueError(tr("Keine Seiten zum Konvertieren ausgewählt."))
        out = self.save_pdf(tr("Graustufen-PDF speichern als"))
        if not out: raise ValueError(tr("Kein Ausgabepfad."))

        # Drop the viewer's pending thumbnail/pre-render tasks so the render
        # worker is not competing for the pdfium lock during the conversion.
        # Each verify render and retry render releases the lock between pages,
        # and the render worker seizes those gaps to render a 500 ms thumbnail
        # — stretching a 7 s conversion into 18 s. Cancelling P1/P2 tasks
        # leaves P0 (the visible page) intact but clears the thumbnail flood.
        _render_queue.cancel_queued(1)
        _render_queue.cancel_queued(2)
        # Also cancel the render worker's currently-running thumbnail, if any —
        # cancel_queued only drops the heap, not the in-flight task. The worker
        # checks _active between render steps and bails out when it flips.
        with _render_queue._cond:
            if _render_queue._running is not None:
                _render_queue._running.cancel()

        gs = ghostscript_binary()
        if not gs and pages_to_convert:
            raise RuntimeError(tr(
                "Ghostscript (gs) nicht gefunden — für verlustfreie, vektorbasierte "
                "Graustufen erforderlich. Bitte 'ghostscript' installieren."))
        n_pages = len(self._page_data)
        sel = set(pages_to_convert)
        text, overprint = self._text_key()
        photos = self.photos.value() / self.photos.maximum()
        notes = []
        # Vector-preserving conversion runs off the UI thread.
        self.run_async(
            lambda report: (*_grey_vector(gs, src, out, sel, n_pages, report, text=text,
                                          overprint=overprint, photos=photos, notes=notes), notes),
            on_done=self._grey_done,
            busy_label="Graustufen …",
            source_paths=(src,),
        )
        return None

    def _repeat_result(self):
        """Say again what the conversion said, warnings included. Its result opens
        in a tab and is looked at like any document, and each such job clears the
        message line."""
        if self._result_said and self._scanned_document == self._result_said[0]:
            self.log.log(self._result_said[1])

    def _grey_done(self, result):
        out_path, msg, *notes = result
        self.log.log(msg)
        self._result_said = out_path, msg
        self.open_result(out_path, "Graustufen", *notes)


def _already_grey_pages(src, n, report):
    """Which of the first `n` pages need no ink but black as they are.

    That is every page that declares nothing but grey, and every page whose
    colours are black ink alone, K in CMYK or the ink called Black. The second
    kind is the normal page of a book from a layout program. It prints in black
    already, so converting it could only do harm.

    The scan is tools/colorspace.py — this used not to look inside Form
    XObjects, so a page produced by N-Up, imposition or merge showed no colour
    spaces at all and was never recognised. What counts as grey is that
    module's call, and it is deliberately strict: anything it cannot place —
    a spot plate, an /Indexed palette, /Lab — is colour, because being wrong
    that way converts a grey page to grey while being wrong the other way
    sends a colour page out unconverted.

    scan_document reads the whole file through one open; asking page by page
    opened it once per page. A failure here is not fatal: an unrecognised page
    is simply rendered and classified like any other, which is the safe
    direction.
    """
    try:
        scan_document(src, should_stop=lambda: report.cancelled)
        import pikepdf
        found, seen = set(), set()
        with pikepdf.open(src) as pdf:
            for i in range(n):
                report.check()
                names = page_colorspaces(src, i)
                # What lies on the page is not among the names: a red stamp on a
                # page of black text.
                # CalGray names a tone, not an ink, and is printed from all four.
                if not names or "/CalGray" in names or marks_need_colour(pdf.pages[i]):
                    continue
                if (is_grey_only(names) and not mixes_colour(pdf.pages[i].obj, seen)) or (
                        "/DeviceRGB" not in names and prints_black_only(pdf.pages[i])):
                    found.add(i)
        return found
    except Cancelled:
        raise
    except Exception:
        logging.exception("grayscale: colour-space probe failed")
        return set()


def _scan_pages(src, thr, report):
    """Colour histogram of every page, and which pages are already grey.

    The colour-space pass runs first, and the pages it finds are never
    rendered — see the note beside it.

    Plain data only; the panel classifies and draws back on the GUI thread.
    """
    hists, pale, photos, close_look = [], set(), {}, []
    # PIL images from to_pil() can end up in reference cycles; Python's cyclic
    # GC runs at allocation thresholds on whatever thread happens to allocate —
    # including the render worker, which is NOT under our lock. If it collects a
    # cycled PIL image whose ImagingCore still holds the pdfium bitmap buffer,
    # the buffer's weakref finalizer fires FPDFBitmap_Destroy on the GC thread
    # without the lock, racing the render worker's own pdfium call → heap
    # corruption → SIGSEGV/SIGABRT. Disabling cyclic GC for the scan forces
    # every pdfium object to be freed by refcounting at statement end (always
    # inside the `with _pdfium_lock`), never by a surprise GC pass.
    gc.disable()
    try:
        # PdfDocument(src) is FPDF_LoadDocument and close() is FPDF_CloseDocument —
        # pdfium calls like any other, so both need the process-wide lock. This
        # document has a broken xref (the file that exposed it did), which makes
        # loading slow and widens the race against the render worker: constructing
        # it unlocked corrupted the heap and took the whole app down with a
        # malloc abort, with no Python traceback to show for it.
        with _pdfium_lock:
            doc = _open_pdf(src)
        try:
            with _pdfium_lock:
                n = len(doc)
            # Read what the pages declare before rendering any of them, and do
            # not render the ones that come back grey. Rendering a page to
            # measure its pixels is the expensive half of this — it is why the
            # scan is worth a scale constant and a gc dance — while reading
            # what a page declares costs a fraction of a millisecond once the
            # file is open. A page that declares nothing but DeviceGray cannot
            # put a coloured pixel on paper, so rendering it could only confirm
            # what reading it already said. On a document that is mostly grey
            # already, which is most of what this tool is pointed at, that is
            # the difference between minutes and seconds.
            already_grey = _already_grey_pages(src, n, report)
            for i in range(n):
                report.check()
                if i in already_grey:
                    hists.append(_NEUTRAL_HIST)
                    report(tr('Seite {p0}: bereits Graustufen').format(p0=i + 1))
                    continue
                with _pdfium_lock:
                    page = doc[i]
                    try:
                        pil = page.render(scale=_SCAN_SCALE).to_pil().convert("RGB")
                        photos[i] = photo_places(page)
                        hist = _colour_histogram(trimmed(page, pil, _SCAN_SCALE))
                        if _hist_stats(hist, thr)[0] > thr:
                            places = text_places(page, pil, _SCAN_SCALE)
                            if pale_text(pil, places):
                                pale.add(i)
                            if only_text_may_be_coloured(page, pil, places, _SCAN_SCALE, thr):
                                close_look.append(i)
                    finally:
                        # Closed here rather than left to fall out of scope: a
                        # loaded pdfium page is not small — hundreds of
                        # megabytes on a poster — and this keeps the free
                        # inside the lock, which is the same reason gc is off
                        # for the duration.
                        page.close()
                hists.append(hist)
                max_diff, ratio = _hist_stats(hist, thr)
                report(tr('Seite {p0}: max={p1}, farbig={p2}%').format(
                    p0=i + 1, p1=max_diff, p2=compact_number(ratio * 100)))
        finally:
            # Always: a failed render used to leave the document (and its file
            # handle) open for the life of the app.
            with _pdfium_lock:
                doc.close()
        text_hists = {}
        if close_look:
            _changed, text_hists, copy = with_grey_text(
                src, close_look, close_look, _SCAN_SCALE, report)
            if copy:
                unlink(copy)
    finally:
        gc.collect()   # under no lock — safe: all pdfium objects are already closed
        gc.enable()
    return _Scan(hists, already_grey, frozenset(pale), photos, text_hists)
