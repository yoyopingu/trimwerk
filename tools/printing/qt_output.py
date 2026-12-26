"""
Printing page images through Qt.

This is the way out when Ghostscript or `lp` cannot take the job. It needs no
CUPS, so it is also where printing on another system can start. A QPrinter
belongs to the GUI thread, and so does everything here.
"""
from PyQt6.QtCore import QRect, QSizeF
from PyQt6.QtGui import QPageLayout, QPageSize, QPainter

from tools.i18n import tr
from tools.printing import printers
from tools.printing.handling import FIXED, size_scale
from tools.printing.progress import page_update
from tools.printing.spool import paper_size_pt, raster_image
from tools.render.images import pil_to_qimage


def send(rendered, kept, copies, color_mode, collate, duplex, duplex_edge,
         printer_name, paper_key, orient_idx, render_dpi=None, *, scale_idx=FIXED,
         sheets=False, report, begin_handoff=None):
    """Draw the images on the printer. RuntimeError says why it did not work.

    `kept` are the page positions of the images, `sheets` says that they are
    imposed sheets, and `report` is told about every page.
    """
    painting = False
    try:
        printer = _open_printer(
            copies, color_mode, collate, duplex, duplex_edge, printer_name,
            paper_key, orient_idx, render_dpi, rendered[0][1])
        painter = QPainter()
        if begin_handoff is not None:
            begin_handoff()
        if not painter.begin(printer):
            raise RuntimeError(tr("QPainter konnte nicht gestartet werden."))
        painting = True
        try:
            _draw_pages(
                printer, painter, rendered, kept,
                known_sheet=paper_size_pt(paper_key) is not None,
                turn_pages=orient_idx == 0, scale_idx=scale_idx,
                sheets=sheets, report=report)
            report(tr("Sende an Drucker…"))
        finally:
            ended = painter.end()
        if not ended:
            raise RuntimeError(tr("Druckauftrag konnte nicht abgeschlossen werden."))
    except Exception as e:
        message = tr("Qt-Druckfehler: {e}").format(e=e)
        if painting:
            # Ending the painter submits whatever was drawn, so part of
            # the job can already be in the queue.
            message = tr(
                "Druckfehler: Die Übergabe an den Drucker "
                "ist nicht bestätigt. Bitte die Druckerwarteschlange "
                "prüfen, bevor der Auftrag erneut gesendet wird.\n") + message
        raise RuntimeError(message) from e


def _open_printer(copies, color_mode, collate, duplex, duplex_edge,
                  printer_name, paper_key, orient_idx, render_dpi, first_page):
    """A QPrinter set up for this job, or RuntimeError when it is gone."""
    from PyQt6.QtPrintSupport import QPrinter, QPrinterInfo
    if printer_name and printer_name not in ("lp", "none"):
        info = QPrinterInfo.printerInfo(printer_name)
        if info.isNull():
            raise RuntimeError(tr("Drucker »{name}« ist nicht verfügbar.").format(
                name=printer_name))
        printer = QPrinter(info, QPrinter.PrinterMode.HighResolution)
    else:
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)

    # The pages were rasterised for a device of this many dots per inch,
    # and are about to be drawn a dot to a pixel — so the device has to
    # agree, or they land at the wrong size: 300 dpi of pixels drawn on a
    # 1200 dpi device came out at a quarter size in a corner of the sheet.
    if render_dpi:
        printer.setResolution(int(render_dpi))

    printer.setCopyCount(copies)
    printer.setCollateCopies(collate)
    # Set it either way: leaving it alone means the printer's own default
    # decides, so a queue defaulted to duplex ignored the box being
    # unticked. Same bug as the lp path, same fix.
    printer.setDuplex(
        (QPrinter.DuplexMode.DuplexShortSide if duplex_edge == "short"
         else QPrinter.DuplexMode.DuplexLongSide) if duplex
        else QPrinter.DuplexMode.DuplexNone)
    # Qt's per-printer colour default is unreliable for CUPS queues: a
    # colour press can be reported as GrayScale. The raster is RGB;
    # accepting Qt's guess here is what made "Als Bitmap" turn it black and
    # white even with "Drucker-Standard" selected. Honour a real monochrome
    # queue default when CUPS reports one; otherwise preserve the colour
    # pixels. Explicit Graustufen still wins.
    defaults = printers.QUEUE_INFO.get(printer_name, {}).get("defaults") or {}
    qt_color = (defaults.get("color_mode", "color")
                if color_mode == "auto" else color_mode)
    printer.setColorMode(QPrinter.ColorMode.GrayScale if qt_color == "mono"
                         else QPrinter.ColorMode.Color)

    # Orientation belongs here: QPainter.begin starts the first page, and
    # setting it afterwards is too late for some backends.
    sheet = paper_size_pt(paper_key)
    if sheet is not None:
        # The raster already encodes the selected logical orientation in
        # portrait feed coordinates.
        printer.setPageSize(QPageSize(QSizeF(*sorted(sheet)), QPageSize.Unit.Point))
        printer.setPageOrientation(QPageLayout.Orientation.Portrait)
    elif orient_idx in (1, 2):
        printer.setPageOrientation(
            QPageLayout.Orientation.Landscape if orient_idx == 2
            else QPageLayout.Orientation.Portrait)
    else:
        printer.setPageOrientation(first_page)
    return printer


def _draw_pages(printer, painter, rendered, kept, *, known_sheet, turn_pages,
                scale_idx, sheets, report):
    """Centre each page image on its sheet, a dot to a pixel."""
    stage = "Seite wird an den Drucker übergeben…"
    for i, (image, orientation, _width, _height) in enumerate(rendered):
        page_update(report, "output", kept, i, stage, steps=0, sheet=sheets)
        if i:
            if not known_sheet and turn_pages:
                printer.setPageOrientation(orientation)
            if not printer.newPage():
                raise RuntimeError(tr("Neue Druckseite konnte nicht begonnen werden."))

        with raster_image(image) as pixels:
            picture = pil_to_qimage(pixels)
        # The device's real margins can differ from the preview estimate,
        # especially after changing orientation. Fixed oversize pages must
        # crop equally on both sides.
        layout = printer.pageLayout()
        area = (layout.fullRectPixels(printer.resolution()) if printer.fullPage()
                else layout.paintRectPixels(printer.resolution()))
        width, height = picture.width(), picture.height()
        if not known_sheet and scale_idx != FIXED:
            # With the paper left to the printer the page was rasterised at
            # its own size, because no sheet was known. The device knows
            # its sheet: fit here, where the vector path asks CUPS to.
            # Without this an A3 page on an A4 queue printed its middle.
            factor = size_scale((width, height), (area.width(), area.height()),
                                scale_idx, 100)
            width, height = round(width * factor), round(height * factor)
        painter.drawImage(QRect((area.width() - width) // 2,
                                (area.height() - height) // 2, width, height), picture)
        page_update(report, "output", kept, i, stage, 1, sheet=sheets)
