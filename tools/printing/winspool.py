"""
Printers as Windows knows them.

What CUPS answers through lpstat and lpoptions, Windows answers through
winspool.drv, and there it is the printer's driver that answers. Everything the
driver can be told travels in one block of memory, the DEVMODE: a public part
with paper, tray, sides and colour, and behind it a private part that only the
driver understands (stapling, paper type, tone curves). Folio keeps the block as
bytes, changes the public fields it has controls for and hands the rest back
untouched. That is how a choice made in the driver's own window reaches the job.

No Qt in here, and nothing that needs Windows at import time: the module is
read on Linux too, where nobody calls it.
"""
import ctypes
import logging
from contextlib import contextmanager
from typing import NamedTuple

TRAY_KEYWORD = "windows-tray"       # what prefs stores a remembered tray under

# Fields of the DEVMODE that are in use, as bits of dmFields.
_ORIENTATION, _PAPERSIZE, _PAPERLENGTH, _PAPERWIDTH = 0x1, 0x2, 0x4, 0x8
_COPIES, _DEFAULTSOURCE, _COLOR, _DUPLEX, _COLLATE = 0x100, 0x200, 0x800, 0x1000, 0x8000
_PORTRAIT, _LANDSCAPE = 1, 2
_MONOCHROME, _IN_COLOUR = 1, 2
_SIDES = {1: None, 2: "long", 3: "short"}          # dmDuplex
_OWN_SIZE = 256                                    # DMPAPER_USER

# DeviceCapabilities
_DC_PAPERS, _DC_PAPERSIZE, _DC_BINS, _DC_DUPLEX = 2, 3, 6, 7
_DC_BINNAMES, _DC_PAPERNAMES, _DC_COPIES, _DC_COLLATE = 12, 16, 18, 22

_OUT, _PROMPT, _IN = 2, 4, 8                       # DocumentProperties
_OK = 1

# The driver may name a size with half a millimetre of rounding in it, and a
# paper table in inches does. Two papers of one shop are never this close.
SAME_PAPER_MM = 1.0


class _Devmode(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", ctypes.c_uint16 * 32),
        ("dmSpecVersion", ctypes.c_uint16), ("dmDriverVersion", ctypes.c_uint16),
        ("dmSize", ctypes.c_uint16), ("dmDriverExtra", ctypes.c_uint16),
        ("dmFields", ctypes.c_uint32),
        ("dmOrientation", ctypes.c_int16), ("dmPaperSize", ctypes.c_int16),
        ("dmPaperLength", ctypes.c_int16), ("dmPaperWidth", ctypes.c_int16),
        ("dmScale", ctypes.c_int16), ("dmCopies", ctypes.c_int16),
        ("dmDefaultSource", ctypes.c_int16), ("dmPrintQuality", ctypes.c_int16),
        ("dmColor", ctypes.c_int16), ("dmDuplex", ctypes.c_int16),
        ("dmYResolution", ctypes.c_int16), ("dmTTOption", ctypes.c_int16),
        ("dmCollate", ctypes.c_int16)]


class Paper(NamedTuple):
    id: int
    name: str
    width: float        # mm
    height: float


class Abilities(NamedTuple):
    papers: list
    trays: list         # (id, name)
    duplex: bool
    copies: int         # the most the driver makes by itself
    collate: bool


def same_paper(a, b):
    """Whether two (width, height) in mm are one sheet, whichever way round."""
    return all(abs(x - y) <= SAME_PAPER_MM for x, y in zip(sorted(a), sorted(b)))


# ── The DEVMODE ──────────────────────────────────────────────────────────────

def _view(block):
    return _Devmode.from_buffer(block)


def describe(settings):
    """The public part of a DEVMODE: what Folio has controls for."""
    mode = _view(bytearray(settings))
    used = mode.dmFields
    size = None
    if used & _PAPERWIDTH and used & _PAPERLENGTH and mode.dmPaperWidth > 0 < mode.dmPaperLength:
        size = (mode.dmPaperWidth / 10.0, mode.dmPaperLength / 10.0)
    return {
        "landscape": bool(used & _ORIENTATION) and mode.dmOrientation == _LANDSCAPE,
        "paper": mode.dmPaperSize if used & _PAPERSIZE else 0, "size": size,
        "duplex": _SIDES.get(mode.dmDuplex) if used & _DUPLEX else None,
        "mono": bool(used & _COLOR) and mode.dmColor == _MONOCHROME,
        "tray": mode.dmDefaultSource if used & _DEFAULTSOURCE else None,
        "copies": mode.dmCopies if used & _COPIES and mode.dmCopies > 0 else 1,
    }


def changed(settings, *, paper=None, size=None, landscape=None, duplex=None,
            mono=None, tray=None, copies=None, collate=None):
    """The same DEVMODE with these fields set. None leaves a field alone.

    `paper` is a driver's paper number, `size` a sheet in mm for which it has
    none. `duplex` is "long", "short" or "" for one side.
    """
    block = bytearray(settings)
    mode = _view(block)
    if paper is not None:
        mode.dmPaperSize = paper
        # A width left over from an earlier choice overrides the number.
        mode.dmFields = mode.dmFields & ~(_PAPERWIDTH | _PAPERLENGTH) | _PAPERSIZE
    elif size is not None:
        width, height = sorted(size)
        mode.dmPaperSize = _OWN_SIZE
        mode.dmPaperWidth, mode.dmPaperLength = round(width * 10), round(height * 10)
        mode.dmFields |= _PAPERSIZE | _PAPERWIDTH | _PAPERLENGTH
    for value, name, bit in (
            (None if landscape is None else _LANDSCAPE if landscape else _PORTRAIT,
             "dmOrientation", _ORIENTATION),
            (None if duplex is None else {"": 1, "long": 2, "short": 3}[duplex],
             "dmDuplex", _DUPLEX),
            (None if mono is None else _MONOCHROME if mono else _IN_COLOUR,
             "dmColor", _COLOR),
            (tray, "dmDefaultSource", _DEFAULTSOURCE),
            (copies, "dmCopies", _COPIES),
            (None if collate is None else int(collate), "dmCollate", _COLLATE)):
        if value is not None:
            setattr(mode, name, value)
            mode.dmFields |= bit
    del mode            # a bytearray with a view on it cannot be copied out
    return bytes(block)


def paper_for(size, papers, current=0):
    """The driver's number for a sheet of this size in mm, or None.

    Drivers list several papers of one size (A4, A4 borderless, A4 tabs). The
    one already set stays: it may have been picked in the driver's window.
    Otherwise the first is the plain one, preferably listed upright.
    """
    matches = [p for p in papers if same_paper((p.width, p.height), size)]
    for paper in matches:
        if paper.id == current:
            return current
    matches.sort(key=lambda p: p.width > p.height)
    return matches[0].id if matches else None


# ── Asking Windows ───────────────────────────────────────────────────────────

_libraries = {}


def _library(name):
    if name not in _libraries:
        library = ctypes.WinDLL(name, use_last_error=True)
        if name == "winspool.drv":
            pointer, text = ctypes.c_void_p, ctypes.c_wchar_p
            library.OpenPrinterW.argtypes = [text, pointer, pointer]
            library.ClosePrinter.argtypes = [pointer]
            library.DocumentPropertiesW.argtypes = [
                pointer, pointer, text, pointer, pointer, ctypes.c_uint32]
            library.DeviceCapabilitiesW.argtypes = [
                text, text, ctypes.c_uint16, pointer, pointer]
            library.GetPrinterW.argtypes = [
                pointer, ctypes.c_uint32, pointer, ctypes.c_uint32, pointer]
        _libraries[name] = library
    return _libraries[name]


def _refused():
    return ctypes.WinError(ctypes.get_last_error())


@contextmanager
def com():
    """Some drivers are built on COM and need it started on the calling thread."""
    ole = _library("ole32")
    started = ole.CoInitializeEx(None, 2) in (0, 1)     # apartment-threaded
    try:
        yield
    finally:
        if started:
            ole.CoUninitialize()


@contextmanager
def _opened(name):
    spool, handle = _library("winspool.drv"), ctypes.c_void_p()
    if not spool.OpenPrinterW(name, ctypes.byref(handle), None):
        raise _refused()
    try:
        yield handle
    finally:
        spool.ClosePrinter(handle)


def printers():
    """(names, default). Asks the local list only, never a printer or its server."""
    class Info(ctypes.Structure):       # PRINTER_INFO_4
        _fields_ = [("name", ctypes.c_wchar_p), ("server", ctypes.c_wchar_p),
                    ("attributes", ctypes.c_uint32)]

    spool = _library("winspool.drv")
    here = 0x2 | 0x4                    # local ones, and connections to a server
    needed, count = ctypes.c_uint32(), ctypes.c_uint32()
    spool.EnumPrintersW(here, None, 4, None, 0, ctypes.byref(needed), ctypes.byref(count))
    names = []
    if needed.value:
        block = ctypes.create_string_buffer(needed.value)
        if not spool.EnumPrintersW(here, None, 4, block, needed, ctypes.byref(needed),
                                   ctypes.byref(count)):
            raise _refused()
        names = [info.name for info in (Info * count.value).from_buffer(block)]
    length = ctypes.c_uint32(0)
    spool.GetDefaultPrinterW(None, ctypes.byref(length))
    default = ctypes.create_unicode_buffer(max(1, length.value))
    if not (length.value and spool.GetDefaultPrinterW(default, ctypes.byref(length))):
        return names, ""
    return names, default.value if default.value in names else ""


def _document_properties(name, settings, flags, window=None):
    spool = _library("winspool.drv")
    with _opened(name) as handle:
        size = spool.DocumentPropertiesW(None, handle, name, None, None, 0)
        if size <= 0:
            raise _refused()
        # Drivers have been known to write past the size they ask for.
        out = ctypes.create_string_buffer(size + 1024)
        given = ctypes.create_string_buffer(settings, len(settings) + 1024) if settings else None
        answer = spool.DocumentPropertiesW(window, handle, name, out, given,
                                           flags | _OUT | (_IN if settings else 0))
        if answer < 0:
            raise _refused()
        if answer != _OK:
            return None                 # closed with Cancel
        mode = _view(bytearray(out.raw))
        return out.raw[:mode.dmSize + mode.dmDriverExtra]


def default_settings(name):
    """How the printer is set up in Windows, for this user."""
    return _document_properties(name, None, 0)


def accepted(name, settings):
    """The settings as the driver takes them: it settles what contradicts."""
    return _document_properties(name, settings, 0)


def ask_operator(name, settings, window):
    """Show the driver's own window. The settings chosen, or None if cancelled.

    GUI thread only. The call returns when that window is closed; `window` is
    blocked by it until then.
    """
    return _document_properties(name, settings, _PROMPT, window)


def _port(name):
    """Some drivers want the port along with the name, others ignore it."""
    needed = ctypes.c_uint32()
    spool = _library("winspool.drv")
    try:
        with _opened(name) as handle:
            spool.GetPrinterW(handle, 5, None, 0, ctypes.byref(needed))
            if not needed.value:
                return None
            block = ctypes.create_string_buffer(needed.value)
            if not spool.GetPrinterW(handle, 5, block, needed, ctypes.byref(needed)):
                return None
            # PRINTER_INFO_5 starts with the name and the port.
            return (ctypes.c_wchar_p * 2).from_buffer(block)[1]
    except OSError:
        return None


def abilities(name):
    """What the driver offers. A question it does not answer counts as "no"."""
    spool, port = _library("winspool.drv"), _port(name)

    def number(what):
        return max(0, spool.DeviceCapabilitiesW(name, port, what, None, None))

    def listed(what, kind, count):
        block = (kind * count)()
        spool.DeviceCapabilitiesW(name, port, what, block, None)
        return block

    def names(what, length, count):
        # Fixed-width fields. A name that fills its field has no zero at the end.
        text = listed(what, ctypes.c_wchar * length, count)
        return ["".join(field).split("\0", 1)[0].strip() for field in text]

    papers = []
    count = number(_DC_PAPERS)
    if count and number(_DC_PAPERSIZE) == count == number(_DC_PAPERNAMES):
        sizes = listed(_DC_PAPERSIZE, ctypes.c_int32 * 2, count)
        papers = [Paper(paper, label, size[0] / 10.0, size[1] / 10.0)
                  for paper, label, size in zip(
                      listed(_DC_PAPERS, ctypes.c_uint16, count),
                      names(_DC_PAPERNAMES, 64, count), sizes)
                  if size[0] > 0 and size[1] > 0]
    trays = []
    count = number(_DC_BINS)
    if count and number(_DC_BINNAMES) == count:
        trays = list(zip(listed(_DC_BINS, ctypes.c_uint16, count),
                         names(_DC_BINNAMES, 24, count)))
    found = Abilities(papers, trays, number(_DC_DUPLEX) == 1,
                      max(1, number(_DC_COPIES)), number(_DC_COLLATE) == 1)
    logging.info("%s: %d papers, %d trays, duplex %s, %d copies, collate %s",
                 name, len(papers), len(trays), *found[2:])
    return found
