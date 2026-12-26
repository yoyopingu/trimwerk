"""
Which printers there are and what each of them can do.

Everything the dialog has to ask the system about a queue is here: CUPS through
`lpstat` and `lpoptions`, Qt for the page sizes and the printable area, or
Windows through winspool.py. The dialog does not ask which system it runs on;
it asks here what there is to offer.
"""
import logging

from PyQt6.QtGui import QPageLayout, QPageSize

from tools import paper, system
from tools.printing import winspool
from tools.printing.spool import (_run_capturing, custom_paper_key, paper_size_pt,
                                  paper_sources, printer_options, queue_defaults)

# Not a CUPS queue. Acrobat's "Adobe PDF": it sits in the printer list, and
# Drucken writes the job to a PDF file instead of sending it to lp.
PDF_PRINTER = "folio"

# Whether printers are reached the Windows way: through their driver, which has
# a settings window of its own, and not through CUPS.
WINDOWS = system.WINDOWS

QUEUE_INFO = {}              # printer -> {"sources": ..., "defaults": ...}
LISTED = None                # (names:list[str], default:str) — last enumeration seen.
                             # Only ever a head start: every dialog open
                             # re-enumerates and replaces it if it has changed.


def _qt_page_sizes():
    """The paper names the print dialog uses, as Qt's page-size ids.

    One table, read in both directions — the reverse of it is what turns the
    queue's default back into a name for the combo. It used to be written out
    twice, once each way, and the lp->Qt copy spelled the ids `QPrinter.PageSize`,
    which is PyQt5: PyQt6 moved them to QPageSize.PageSizeId. That copy was only
    reached when Ghostscript had already failed, so it sat there raising
    AttributeError for anyone who got that far.
    """
    ids = QPageSize.PageSizeId
    return {"A4": ids.A4, "A3": ids.A3, "A5": ids.A5, "Letter": ids.Letter,
            "Legal": ids.Legal, "B4": ids.B4, "B5": ids.B5,
            "Executive": ids.Executive, "Folio": ids.Folio}


def listed():
    """(names, default). Slow, and safe off the GUI thread."""
    if WINDOWS:
        return winspool.printers()
    return cups_printers()


def cups_printers():
    """(names, default) from CUPS. Slow, and safe off the GUI thread."""
    names, default = [], ""
    try:
        # 15s: enumerating queues, which is local and near-instant —
        # generous headroom for a CUPS server having a slow moment.
        r = _run_capturing(["lpstat", "-e"], timeout=15)
        names = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
    except Exception:
        logging.debug("lpstat -e failed; trying Qt", exc_info=True)
    try:
        # 10s: the same query as above, one line instead of a list.
        r = _run_capturing(["lpstat", "-d"], timeout=10)
        out = r.stdout.strip()
        if ":" in out:
            cand = out.split(":", 1)[1].strip()
            if cand in names:
                default = cand
    except Exception:
        logging.debug("lpstat -d failed; no system default", exc_info=True)
    return names, default


def qt_printers():
    """(names, default) from Qt. The native print classes belong on the GUI thread."""
    from PyQt6.QtPrintSupport import QPrinterInfo
    return QPrinterInfo.availablePrinterNames(), QPrinterInfo.defaultPrinterName()


def ask_queue(printer_name, job):
    """The queue's trays and defaults, or None once `job` is cancelled.

    Windows answers for the paper sizes, the margin and duplex here as well. A
    driver may have to ask a printer that is switched off, and takes seconds.
    """
    if WINDOWS:
        return _ask_driver(printer_name)
    options = printer_options(printer_name)
    if job.cancelled:
        return None
    return {"sources": paper_sources(printer_name, options=options),
            "defaults": queue_defaults(printer_name, options=options)}


def _ask_driver(printer_name):
    from tools.printing import gdi_output
    with winspool.com():
        settings = winspool.default_settings(printer_name)
        can = winspool.abilities(printer_name)
        sheet = gdi_output.sheet_for(printer_name, settings)
    set_to = winspool.describe(settings)
    trays = {str(number): name for number, name in can.trays}
    return {
        "sources": ((winspool.TRAY_KEYWORD, list(trays), str(set_to["tray"]))
                    if len(trays) > 1 else None),
        "tray_names": trays,
        "defaults": {"duplex": set_to["duplex"] is not None,
                     "duplex_edge": set_to["duplex"] or "long",
                     "color_mode": "mono" if set_to["mono"] else "color"},
        "papers": _driver_papers(can.papers),
        "paper": paper_key(*sheet.millimetres), "margin": sheet.margin_mm,
        "duplex": can.duplex, "abilities": can}


def driver_window(request, window):
    """The driver's own settings window, on Windows. See gdi_output."""
    from tools.printing import gdi_output
    return gdi_output.driver_window(
        request, QUEUE_INFO[request.printer_name]["abilities"], window)


def paper_key(width_mm, height_mm):
    """The key of a sheet in the paper dropdown, by its size."""
    for name, (width, height) in paper.all_sizes().items():
        if winspool.same_paper((width / paper.MM_TO_PT, height / paper.MM_TO_PT),
                               (width_mm, height_mm)):
            return name
    return custom_paper_key(round(width_mm, 1), round(height_mm, 1))


def _driver_papers(papers):
    """A driver's papers as (label, key), one entry for each size.

    What tells two papers of one size apart (borderless, tabs) is the driver's
    affair and is chosen in its window.
    """
    entries = {}
    for sheet in papers:
        entries.setdefault(
            paper_key(sheet.width, sheet.height),
            f"{sheet.name}  ({sheet.width:.0f} × {sheet.height:.0f} mm)")
    return [(label, key) for key, label in entries.items()]


def find(printer_name):
    """Qt's description of a queue, or None when there is none."""
    if WINDOWS:
        return None         # ask_queue answers for everything, off the GUI thread
    from PyQt6.QtPrintSupport import QPrinterInfo
    if not printer_name or printer_name in ("lp", "none"):
        return None
    info = QPrinterInfo.printerInfo(printer_name)
    return None if info.isNull() else info


def fallback_papers():
    """Shown when the queue reports nothing to enumerate — which is every
    driverless press, including the one this came up on.

    The operator's own list, so a sheet added in Einstellungen can be named
    here too. It used to be five entries ending at A3, so the stock
    actually in the machine could not be picked at all.
    """
    return [(paper.label(name), name) for name in paper.sizes()]


def queue_papers(info):
    """The queue's own sizes as (label, key), or [] when it names none."""
    qt_to_lp = {v: k for k, v in _qt_page_sizes().items()}
    shop_sizes = paper.custom_sizes()
    entries = {}
    try:
        for size in info.supportedPageSizes():
            key = qt_to_lp.get(size.id(), size.name())
            mm = size.size(QPageSize.Unit.Millimeter)
            # A queue can use the same label as a shop size for different
            # stock. Its measured dimensions, not the local label, describe
            # this queue entry.
            unknown = paper_size_pt(key) is None
            clashes = size.id() not in qt_to_lp and key in shop_sizes
            if (unknown or clashes) and mm.width() > 0 and mm.height() > 0:
                key = custom_paper_key(round(mm.width(), 1), round(mm.height(), 1))
            entries.setdefault(
                key, f"{size.name()}  ({mm.width():.0f} × {mm.height():.0f} mm)")
    except Exception:
        logging.debug("printer reported no usable page sizes; "
                      "falling back to the built-in list", exc_info=True)
        return []
    return [(label, key) for key, label in entries.items()]


def hardware_margin(info):
    """The strip the printer cannot reach, in mm; 3 mm when it won't say."""
    from PyQt6.QtPrintSupport import QPrinter
    try:
        layout = QPrinter(info, QPrinter.PrinterMode.ScreenResolution).pageLayout()
        sheet = layout.fullRect(QPageLayout.Unit.Millimeter)
        area = layout.paintRect(QPageLayout.Unit.Millimeter)
        return max(0.0, min(abs(area.left() - sheet.left()),
                            abs(area.top() - sheet.top()),
                            abs(sheet.right() - area.right()),
                            abs(sheet.bottom() - area.bottom())))
    except Exception:
        logging.warning("Hardware margin detection failed", exc_info=True)
        return 3.0


def printer_dpi(printer_name):
    """The queue's resolution. GUI thread only: QPrinter is not for workers."""
    if WINDOWS:
        return 600          # not used: the job is drawn in the driver's own dots
    try:
        from PyQt6.QtPrintSupport import QPrinter, QPrinterInfo
        mode = QPrinter.PrinterMode.HighResolution
        if printer_name and printer_name not in ("lp", "none", PDF_PRINTER):
            info = QPrinterInfo.printerInfo(printer_name)
            if not info.isNull():
                return QPrinter(info, mode).resolution()
        return QPrinter(mode).resolution()
    except Exception:
        return 600   # laser-printer safe default
