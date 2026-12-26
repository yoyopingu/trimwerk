"""
Printing on Windows: the job is drawn on the printer, page by page.

Linux hands CUPS a PDF. Windows has no such thing: a program opens a "device
context" for the printer and draws, and the driver turns that into whatever the
machine understands. The drawing is done by pdfium, the renderer of the preview,
so letters stay letters and lines stay lines, and Ghostscript is not needed.
What Windows cannot draw is transparency: GDI on a printer knows only opaque
ink, and a half-transparent red came out solid and dark. Pages that use it are
sent as an image, like every page of "Als Bitmap".

The placing on the sheet is the same as everywhere else (spool._place_on_sheet).
Two things are better known here than under CUPS: the driver says how large the
loaded sheet is even when the paper was left to the printer, and which strip
along the edges it cannot reach.

Runs on a worker. A device context belongs to the thread that opened it.
"""
import ctypes
import logging
import os
from contextlib import contextmanager
from typing import NamedTuple

from tools.i18n import tr
from tools.printing import winspool
from tools.printing.handling import size_orientation
from tools.printing.progress import page_update
from tools.printing.spool import (_check_progress, _place_on_sheet, _prepared_subset,
                                  _temp_files, paper_size_pt)
from tools.render.document_cache import PDFIUM_LOCK
from tools.render.document_cache import open_document as _open_pdf

MM = 72 / 25.4

# How much of a bitmap page is drawn at once. An SRA3 sheet at 1200 dpi is
# close to a gigabyte in one piece.
_BAND_BYTES = 32 * 1024 * 1024

# Fine enough that letters in the image of a page look like letters.
_FLATTENED_DPI = 600

_CANCELLED = 1223               # ERROR_CANCELLED
_ANNOTATIONS, _GREY, _FOR_PRINTING = 0x01, 0x08, 0x800     # pdfium


class Sheet(NamedTuple):
    """The paper as the driver sees it, in dots of the device."""
    dpi_x: int
    dpi_y: int
    width: int
    height: int
    left: int                   # the strips that cannot be printed on
    top: int
    right: int
    bottom: int

    @property
    def points(self):
        return self.width * 72 / self.dpi_x, self.height * 72 / self.dpi_y

    @property
    def millimetres(self):
        return tuple(side / MM for side in self.points)

    @property
    def margin_mm(self):
        """One margin for all sides, so what is centred on paper stays centred.

        The widest strip: with a narrower one "fit" would lose an edge.
        """
        return max(self.left * 25.4 / self.dpi_x, self.right * 25.4 / self.dpi_x,
                   self.top * 25.4 / self.dpi_y, self.bottom * 25.4 / self.dpi_y, 0.0)


class _DocInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_int), ("name", ctypes.c_wchar_p),
                ("output", ctypes.c_wchar_p), ("datatype", ctypes.c_wchar_p),
                ("type", ctypes.c_uint32)]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("width", ctypes.c_int32),
                ("height", ctypes.c_int32), ("planes", ctypes.c_uint16),
                ("bits", ctypes.c_uint16), ("compression", ctypes.c_uint32),
                ("image", ctypes.c_uint32), ("x", ctypes.c_int32), ("y", ctypes.c_int32),
                ("used", ctypes.c_uint32), ("important", ctypes.c_uint32)]


_loaded = None


def _gdi():
    global _loaded
    if _loaded is None:
        gdi = ctypes.WinDLL("gdi32", use_last_error=True)
        handle, number = ctypes.c_void_p, ctypes.c_int
        gdi.CreateDCW.restype = gdi.CreateICW.restype = handle
        gdi.CreateDCW.argtypes = gdi.CreateICW.argtypes = [
            ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p, handle]
        gdi.GetDeviceCaps.argtypes = [handle, number]
        gdi.StartDocW.argtypes = [handle, handle]
        gdi.StretchDIBits.argtypes = (
            [handle] + [number] * 8 + [handle, handle, ctypes.c_uint, ctypes.c_uint32])
        for name in ("DeleteDC", "StartPage", "EndPage", "EndDoc", "AbortDoc"):
            getattr(gdi, name).argtypes = [handle]
        _loaded = gdi
    return _loaded


@contextmanager
def _device(printer, settings, *, ask_only=False):
    gdi = _gdi()
    block = ctypes.create_string_buffer(settings, len(settings))
    open_it = gdi.CreateICW if ask_only else gdi.CreateDCW
    device = open_it("WINSPOOL", printer, None, block)
    if not device:
        raise RuntimeError(tr("Drucker »{name}« ist nicht verfügbar.").format(name=printer))
    try:
        yield device
    finally:
        gdi.DeleteDC(device)


def _sheet(device):
    def ask(what):
        return _gdi().GetDeviceCaps(device, what)

    width, height, left, top = ask(110), ask(111), ask(112), ask(113)
    return Sheet(ask(88), ask(90), width, height, left, top,
                 width - left - ask(8), height - top - ask(10))


def sheet_for(printer, settings):
    """The sheet these settings print on."""
    with _device(printer, settings, ask_only=True) as device:
        return _sheet(device)


def _paper_mm(request):
    size = paper_size_pt(request.paper_key)
    return size and tuple(side / MM for side in size)


def _chosen(request, abilities, *, landscape):
    """The DEVMODE for what the dialog shows.

    What the operator set in the driver's window is the starting point, and the
    controls Folio has itself come on top.
    """
    start = request.driver_settings or winspool.default_settings(request.printer_name)
    size = _paper_mm(request)
    tray = None
    if request.paper_source and request.paper_source[0] == winspool.TRAY_KEYWORD:
        tray = int(request.paper_source[1])
    paper = {}
    if size is not None:
        number = winspool.paper_for(size, abilities.papers,
                                    winspool.describe(start)["paper"])
        paper = {"size": size} if number is None else {"paper": number}
    by_driver = _driver_copies(request.copies, request.collate, abilities)
    return winspool.accepted(request.printer_name, winspool.changed(
        start, **paper, landscape=landscape, tray=tray,
        duplex=(request.duplex_edge if request.duplex else "") if abilities.duplex else None,
        mono={"mono": True, "color": False}.get(request.color_mode),
        copies=request.copies if by_driver else 1,
        collate=request.collate if by_driver else None))


def driver_window(request, abilities, window):
    """Let the operator set the printer up in the driver's own window.

    Returns (DEVMODE, what changed in it, sheet) or None after Cancel. The window
    opens on what the dialog shows, and what is changed there and has a control
    in the dialog belongs back in that control: two answers to one question is
    how the wrong paper gets printed.
    """
    given = _chosen(request, abilities, landscape=request.orient_idx == 2)
    settings = winspool.ask_operator(request.printer_name, given, window)
    if settings is None:
        return None
    before, after = winspool.describe(given), winspool.describe(settings)
    changes = {key: value for key, value in after.items() if value != before[key]}
    sheet = sheet_for(request.printer_name, settings)
    if "size" in changes:
        changes["paper"] = after["paper"]
    return settings, changes, sheet


def job_settings(request, abilities):
    """(DEVMODE for this job, the sheet it prints on).

    The sheet stays upright whatever the layout: a landscape sheet is turned in
    the page content, as it is for CUPS, so nothing depends on which way a
    driver turns.
    """
    settings = _chosen(request, abilities, landscape=False)
    sheet, size = sheet_for(request.printer_name, settings), _paper_mm(request)
    if size is not None and not winspool.same_paper(sheet.millimetres, size):
        # A driver that does not know a size quietly keeps its own. The job
        # would come out scaled or cut on the wrong stock.
        raise RuntimeError(tr(
            "Der Druckertreiber übernimmt das Papierformat {wanted} mm nicht, er ist auf "
            "{found} mm eingestellt. Bitte das Format unter „Eigenschaften“ wählen und die "
            "Papiergröße auf „Wie im Drucker eingestellt“ lassen.").format(
                wanted=_in_words(size), found=_in_words(sheet.millimetres)))
    return settings, sheet


def _in_words(size):
    return " × ".join(f"{side:.0f}" for side in sorted(size))


def _driver_copies(copies, collate, abilities):
    """Can the driver make the copies, in the order asked for?"""
    return copies == 1 or (copies <= abilities.copies
                           and (not collate or abilities.collate))


def page_sequence(count, copies, collate, duplex):
    """Which page goes on which side when the copies are made here.

    None is an empty side: a set with an odd number of pages would otherwise
    start on the back of the last sheet of the set before.
    """
    sides = 2 if duplex else 1
    sheets = [[page if page < count else None for page in range(first, first + sides)]
              for first in range(0, count, sides)]
    if copies == 1:
        return list(range(count))
    order = sheets * copies if collate else [s for s in sheets for _ in range(copies)]
    sequence = [side for sheet in order for side in sheet]
    while sequence[-1] is None:
        sequence.pop()
    return sequence


def send(request, source, reporter, *, page_progress=None, output=None):
    """Print `source` as `request` says. Returns the page numbers it left out.

    `output` names a file to print into instead of the printer's port.
    """
    with winspool.com(), _temp_files() as temp:
        _check_progress(reporter)
        abilities = winspool.abilities(request.printer_name)
        settings, sheet = job_settings(request, abilities)
        logging.info("printing on %s: %s, margin %.1f mm", request.printer_name,
                     sheet, sheet.margin_mm)
        reporter(tr("Seiten zusammenstellen… ({count})").format(count=len(source.pages)))
        prepared, kept, skipped = _prepared_subset(
            temp, source.path, source.model, source.pages, source.comments_forms,
            page_progress=page_progress, progress=reporter)
        placed = temp("_sheets.pdf")
        axes, _ = size_orientation(tuple(sorted(sheet.points)), source.orient_idx, (0, 0))
        _place_on_sheet(prepared, placed, *axes, source.scale_idx, source.scale_pct,
                        auto_orient=source.orient_idx == 0, physical=True,
                        margin_pt=sheet.margin_mm * MM, pages=kept,
                        page_progress=page_progress, progress=reporter)
        order = page_sequence(
            len(kept), 1 if _driver_copies(request.copies, request.collate, abilities)
            else request.copies, request.collate, request.duplex and abilities.duplex)
        if request.as_bitmap:
            pixels = dict.fromkeys(range(len(kept)), request.raster_dpi)
        else:
            pixels = dict.fromkeys(_transparent(placed), _FLATTENED_DPI)
        with PDFIUM_LOCK:
            document = _open_pdf(placed)
        try:
            with _device(request.printer_name, settings) as device:
                _print(device, sheet, document, order, kept, pixels, request, reporter,
                       source.sheets, page_progress, output)
        finally:
            with PDFIUM_LOCK:
                document.close()
        return skipped


def _transparent(path):
    """Indexes of the pages GDI would draw wrong."""
    from tools.panels._prepress import transparent_pages
    found = transparent_pages(path, max_pages=None, groups=False)
    if found:
        logging.info("sent as images because of transparency: pages %s", found)
    return [page - 1 for page in found]


def _print(device, sheet, document, order, kept, pixels, request, reporter, sheets,
           page_progress, output):
    """`pixels` names the pages that go out as an image, and their resolution."""
    gdi = _gdi()

    def must(result):
        if result <= 0:
            raise ctypes.WinError(ctypes.get_last_error())

    info = _DocInfo(ctypes.sizeof(_DocInfo), os.path.basename(request.pdf_path), output)
    reporter.check()
    # From here on pages can come out: Windows starts printing while the job
    # is still being drawn. So this is the last moment to cancel it.
    reporter.begin_handoff()
    if gdi.StartDocW(device, ctypes.byref(info)) <= 0:
        error = ctypes.get_last_error()
        if error == _CANCELLED:
            # A printer that writes files asks for a name, and that window
            # was closed.
            raise PrinterDeclined(tr("Druckauftrag abgebrochen."))
        raise ctypes.WinError(error)
    try:
        stage = "Seite wird an den Drucker übergeben…"
        reported = [index for index in order if index is not None]
        done = 0
        for index in order:
            must(gdi.StartPage(device))
            if index is not None:
                page_update(page_progress, "output", [kept[i] for i in reported], done,
                            stage, steps=0, sheet=sheets)
                _draw(device, sheet, document, index, pixels.get(index),
                      request.color_mode == "mono")
                done += 1
                page_update(page_progress, "output", [kept[i] for i in reported],
                            done - 1, stage, 1, sheet=sheets)
            must(gdi.EndPage(device))
        must(gdi.EndDoc(device))
    except BaseException:
        gdi.AbortDoc(device)
        raise


class PrinterDeclined(RuntimeError):
    """Nothing was printed, and it was the operator who said so."""


def _draw(device, sheet, document, index, dpi, grey):
    """One finished sheet, dot for dot onto the whole paper.

    The device counts from the corner of the printable area, so the paper's
    corner lies above and to the left of its zero.
    """
    # Papers that a driver lists sideways stay sideways with "portrait" set.
    turn = 1 if sheet.width > sheet.height else 0
    with PDFIUM_LOCK:
        page = document[index]
        try:
            if dpi:
                _draw_bitmap(device, sheet, page, turn, dpi, grey)
            else:
                _pdfium().FPDF_RenderPage(
                    device, page, -sheet.left, -sheet.top, sheet.width, sheet.height,
                    turn, _ANNOTATIONS | _FOR_PRINTING)
        finally:
            page.close()


def _pdfium():
    """pdfium's call for drawing on a device, which exists on Windows only.

    pypdfium2 describes the calls every system has, so this one is described here.
    """
    import pypdfium2.raw as raw
    from pypdfium2_raw import bindings
    library = bindings._libs["pdfium"]
    draw = library["FPDF_RenderPage"]
    draw.argtypes = [ctypes.c_void_p, raw.FPDF_PAGE] + [ctypes.c_int] * 6
    draw.restype = None

    class Calls:
        FPDF_RenderPage = staticmethod(draw)
    return Calls


def _draw_bitmap(device, sheet, page, turn, dpi, grey):
    """The page as pixels, strip by strip: what the preview shows, exactly."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    gdi = _gdi()
    # Finer than the device only costs time.
    dpi_x, dpi_y = min(dpi, sheet.dpi_x), min(dpi, sheet.dpi_y)
    width = max(1, round(sheet.width * dpi_x / sheet.dpi_x))
    height = max(1, round(sheet.height * dpi_y / sheet.dpi_y))
    flags = _ANNOTATIONS | _FOR_PRINTING | (_GREY if grey else 0)
    step = max(1, min(height, _BAND_BYTES // (width * 4)))
    for top in range(0, height, step):
        rows = min(step, height - top)
        bitmap = pdfium.PdfBitmap.new_native(width, rows, raw.FPDFBitmap_BGRx)
        try:
            bitmap.fill_rect((255, 255, 255, 255), 0, 0, width, rows)
            raw.FPDF_RenderPageBitmap(bitmap, page, 0, -top, width, height, turn, flags)
            # A negative height: the first row in memory is the top one.
            info = _BitmapInfo(ctypes.sizeof(_BitmapInfo), width, -rows, 1, 32)
            first = round(top * sheet.height / height)
            last = round((top + rows) * sheet.height / height)
            drawn = gdi.StretchDIBits(
                device, -sheet.left, first - sheet.top, sheet.width, last - first,
                0, 0, width, rows, raw.FPDFBitmap_GetBuffer(bitmap), ctypes.byref(info),
                0, 0x00CC0020)
            if drawn in (0, -1):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            bitmap.close()
