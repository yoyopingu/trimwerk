"""
What every test module needs: the application, the fixture PDFs, and the
helpers more than one subject uses.

Importing this is what makes a test module runnable — it puts the repo on the
path, creates the QApplication, and builds the fixture PDFs. FX is built here,
at import, rather than by a runner: it used to be filled in by main(), so under
pytest every test that touched it failed on an empty dict before it began.

Import order below is not arbitrary; see the note on main.
"""
import os, sys, time, tempfile

ON_WINDOWS = sys.platform == "win32"

# Application startup and shutdown sweep their own temporary document stores.
# Give tests and their subprocesses a private store before importing the app,
# so those sweeps can never touch a real user's snapshots or decrypted files.
_suite_temp = tempfile.TemporaryDirectory(prefix="trimwerk_test_run_")
os.environ["TMPDIR"] = _suite_temp.name
tempfile.tempdir = _suite_temp.name

os.environ["QT_QPA_PLATFORM"] = "offscreen"
# Before tools.app is imported below, because importing it is what configures
# logging. Left unset, every test run appended its fixture chatter to the log
# the user's real installation writes to — a day of runs buried the actual
# tracebacks under a megabyte of /tmp paths.
os.environ["TRIMWERK_LOG_DIR"] = os.path.join(_suite_temp.name, "logs")
# The settings store, for the same reason as the log dir above — and forced,
# not defaulted, so a real XDG_CONFIG_HOME in the environment cannot leak the
# user's store back into the run. The print dialog remembers its last printer
# and that printer's settings there; a run's print used to reopen the next
# module's dialog on the remembered printer and restore its saved handling
# tab, which is how one module's print broke another's booklet test. A
# per-process config dir keeps every module hermetic and the real store
# untouched. Set before any QSettings exists: i18n reads the locale at import.
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="trimwerk_test_config_")
if ON_WINDOWS:
    # The same there, where the store would be the registry: a file instead.
    # Before the application is imported, whose modules take the name over.
    from PyQt6 import QtCore

    class _FileSettings(QtCore.QSettings):
        def __init__(self, *arguments):
            if arguments in (("Trimwerk", "Trimwerk"), ("Folio", "Folio")):
                arguments = (os.path.join(os.environ["XDG_CONFIG_HOME"], arguments[0] + ".ini"),
                             QtCore.QSettings.Format.IniFormat)
            super().__init__(*arguments)
    QtCore.QSettings = _FileSettings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox
_app = QApplication.instance() or QApplication(sys.argv)
if ON_WINDOWS:
    # Without a screen Qt finds no fonts there. Every letter would be a box,
    # and wider than any real one.
    from PyQt6.QtGui import QFontDatabase
    for _name in ("segoeui", "segoeuib", "arial", "arialbd", "NotoSans-Regular", "NotoSans-Bold"):
        _font = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Fonts", _name + ".ttf")
        if os.path.exists(_font):
            QFontDatabase.addApplicationFont(_font)

from pypdf import PdfReader
import pypdfium2 as pdfium
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from PIL import Image


def image_pixels(im):
    """Pixel values of an 8-bit L/RGB/RGBA image as a list (ints for 1 band, tuples otherwise).

    Tests run on the declared Pillow 11.3 floor too: `get_flattened_data()` needs
    Pillow 12 and `getdata()` is deprecated in Pillow 12+, so use `tobytes()`.
    """
    raw = im.tobytes()
    bands = len(im.getbands())
    if bands == 1:
        return list(raw)
    return [tuple(raw[i:i + bands]) for i in range(0, len(raw), bands)]

from tools.jobs import null_progress, cancel_owner
from tools.app_state import AppState
from tools.render.document_cache import PDFIUM_LOCK, close_all
from tools.viewer.model import PageModel
from tools.panels.nup_sheet import NUpPanel

# Not used here, and not removable: the entry-point module pulls in
# PyQt6.QtNetwork, and loading that extension module later — once the render
# threads are running — segfaults inside the import machinery. Importing it now
# is the ordering that works.
import tools.app as MAIN                                            # noqa: F401
from tools.ask import Question


MM = 2.8346456693

if ON_WINDOWS:
    # The printing tests describe the way through CUPS, with a stand-in for
    # `lp`. tests/test_printing_windows.py switches to the other one.
    from tools.printing import printers
    printers.WINDOWS = False


# What the tests run instead of `sleep` and `sh`, which Windows does not have.
def python(code):
    """A command that runs this Python code."""
    return [sys.executable, "-S", "-c", code]


def sleeping(seconds):
    return python(f"import time; time.sleep({seconds})")


def crash_code():
    """Code that dies of a memory fault. ctypes would catch it on Windows."""
    return ("import faulthandler; faulthandler._read_null()" if ON_WINDOWS
            else "import ctypes; ctypes.string_at(0)")


def survivors(started):
    """The processes among `started` that still run."""
    return [process for process in started if process.poll() is None]


if ON_WINDOWS:
    # The viewer keeps documents open, and Windows does not delete an open
    # file. Tests put theirs in a folder that is deleted at the end of the
    # test; what the application itself deletes is not helped along.
    class _TestFolder(tempfile.TemporaryDirectory):
        def cleanup(self):
            caller = sys._getframe(1)
            if caller.f_code.co_name == "__exit__":
                caller = caller.f_back
            ours = os.path.basename(caller.f_code.co_filename).startswith("test_")
            for _ in range(20 if ours else 0):
                close_all()
                try:
                    return super().cleanup()
                except OSError:         # a page is being drawn from it just now
                    time.sleep(0.1)
            super().cleanup()
    tempfile.TemporaryDirectory = _TestFolder


_TMP = tempfile.mkdtemp(prefix="trimwerk_tests_")


def _make_fixtures():
    W, H = A4
    # normal: 5 pages, black text
    p = os.path.join(_TMP, "normal.pdf")
    c = canvas.Canvas(p, pagesize=A4)
    for i in range(5):
        c.setFont("Helvetica", 48); c.drawString(80, 700, f"PAGE {i+1}"); c.showPage()
    c.save()
    # single page
    s = os.path.join(_TMP, "single.pdf")
    c = canvas.Canvas(s, pagesize=A4); c.drawString(80, 700, "ONLY"); c.showPage(); c.save()
    # colour: 3 pages, coloured shapes + text, page 3 has transparency
    col = os.path.join(_TMP, "color.pdf")
    c = canvas.Canvas(col, pagesize=A4)
    for pg in range(3):
        c.setFillColorRGB(1, 0, 0); c.rect(60, H-200, 220, 120, fill=1, stroke=0)
        c.setFillColorRGB(0, 0.4, 1); c.setFont("Helvetica", 46); c.drawString(60, H-300, f"WORD{pg+1}")
        if pg == 2:
            try: c.setFillAlpha(0.4)
            except Exception: pass
            c.setFillColorRGB(0, 1, 0); c.rect(120, 200, 300, 200, fill=1, stroke=0); c.setFillAlpha(1)
        c.showPage()
    c.save()
    # framed: content reaching every page edge, so the ink bounding box of a
    # rendered page *is* its visible box — that is what the placement tests
    # measure. Three variants of the same page: plain, with a CropBox inset by
    # 10 mm, and with /Rotate 90.
    fr = os.path.join(_TMP, "framed.pdf")
    c = canvas.Canvas(fr, pagesize=A4)
    c.setLineWidth(3); c.rect(1.5, 1.5, W-3, H-3)
    c.setLineWidth(1); c.line(0, H/2, W, H/2); c.line(W/2, 0, W/2, H)
    c.setFont("Helvetica", 40); c.drawCentredString(W/2, H/2+10, "CENTER")
    c.showPage(); c.save()
    import pikepdf
    box = os.path.join(_TMP, "framed_cropbox.pdf")
    with pikepdf.open(fr) as pdf:
        pdf.pages[0].obj["/CropBox"] = pikepdf.Array(
            [10*MM, 10*MM, float(W)-10*MM, float(H)-10*MM])
        pdf.save(box)
    rot = os.path.join(_TMP, "framed_rot90.pdf")
    with pikepdf.open(fr) as pdf:
        pdf.pages[0].obj["/Rotate"] = 90
        pdf.save(rot)
    # mixed page sizes: page 2 is neither A4 nor the same aspect ratio
    mix = os.path.join(_TMP, "mixed.pdf")
    c = canvas.Canvas(mix, pagesize=A4)
    for pw, ph in ((W, H), (500.0, 700.0), (W, H)):
        c.setPageSize((pw, ph))
        c.setLineWidth(3); c.rect(1.5, 1.5, pw-3, ph-3)
        c.setFont("Helvetica", 30); c.drawCentredString(pw/2, ph/2, "X")
        c.showPage()
    c.save()
    # locked: a real user password, nothing can read a page without it
    enc = os.path.join(_TMP, "encrypted.pdf")
    with pikepdf.open(p) as pdf:
        pdf.save(enc, encryption=pikepdf.Encryption(owner="o", user="u"))
    # restricted: an owner password and no user password. Encrypted, and read
    # by every viewer there is — this is what most "password-protected" files
    # in circulation actually are.
    restricted = os.path.join(_TMP, "restricted.pdf")
    with pikepdf.open(p) as pdf:
        pdf.save(restricted, encryption=pikepdf.Encryption(
            owner="o", user="", allow=pikepdf.Permissions(extract=False)))
    # an image for Image→PDF
    img = os.path.join(_TMP, "img.png")
    Image.new("RGB", (400, 600), (40, 90, 160)).save(img)
    # booklet: 32 pages, each a unique flat grey so a half of an imposed sheet
    # identifies the source page it came from, plus a black bar along the bottom
    # edge so a lost /Rotate is visible as the bar landing on the wrong side.
    bk = os.path.join(_TMP, "booklet32.pdf")
    c = canvas.Canvas(bk, pagesize=A4)
    for i in range(32):
        c.setFillGray(_BK_GREY(i)); c.rect(0, 0, W, H, fill=1, stroke=0)
        c.setFillGray(0.0);         c.rect(0, 0, W, H * 0.05, fill=1, stroke=0)
        c.showPage()
    c.save()
    return {"normal": p, "single": s, "color": col, "encrypted": enc,
            "restricted": restricted, "image": img,
            "framed": fr, "framed_cropbox": box, "framed_rot90": rot, "mixed": mix,
            "booklet32": bk}


def _BK_GREY(i):
    """Grey level identifying source page `i` of the booklet fixture."""
    return 0.90 - 0.02 * i


FX = {}


def _open(path):
    """Point AppState at a PDF with a matching PageModel."""
    n = len(PdfReader(path, strict=False).pages) if "encrypt" not in path else 5
    st = AppState.get(); st.open_pdf(path)
    try:
        st.page_model = PageModel(len(PdfReader(path).pages))
    except Exception:
        st.page_model = PageModel(n)
    st.current_page = 0
    return st


def _sync_async(panel):
    """Make run_async run synchronously for deterministic tests.

    Follows the real contract rather than only its happy path: progress goes to
    on_progress and a failure goes to on_error when one was given, which is how
    a panel learns its work fell over. Without an on_error the exception
    propagates, exactly as run_async's default does by logging it.
    """
    def run(work, on_done, *, on_error=None, on_progress=None, busy_label=None,
            source_paths=()):
        try:
            result = work(on_progress or (null_progress()))
        except Exception as exc:
            if on_error is None:
                raise
            on_error(exc)
            return
        on_done(result)
    panel.run_async = run


def _nobody_answers(question):
    # Nobody sits in front of a test: a window that waits would hang it.
    raise AssertionError(f"asked without an answer: {question.windowTitle()} {question.buttons}")


Question.exec = _nobody_answers


def _unanswered_modal(method):
    def fail(*args, **kwargs):
        raise AssertionError(
            f"{method} called without explicit patch in test: args={args!r}, kwargs={kwargs!r}"
        )
    return fail


# Static helpers can enter a modal loop in Qt itself, bypassing Python exec.
# Guard both entry paths on these classes, leaving custom QDialogs alone.
for _dialog, _methods in (
    (QFileDialog, "getOpenFileName getOpenFileNames getSaveFileName getExistingDirectory "
                  "getOpenFileUrl getOpenFileUrls getSaveFileUrl getExistingDirectoryUrl"),
    (QInputDialog, "getInt getDouble getText getItem getMultiLineText"),
    (QMessageBox, "question warning information critical about aboutQt"),
):
    _kind = _dialog.__name__
    for _method in _methods.split():
        setattr(_dialog, _method, staticmethod(_unanswered_modal(f"{_kind}.{_method}")))
    _dialog.exec = _unanswered_modal(f"{_kind}.exec")


def _close_unsaved(viewer, index=0):
    """Close a tab whose pages a test has edited, giving the edits up."""
    from unittest.mock import patch
    with patch("tools.viewer.panel.ask", return_value="discard"):
        viewer._close_tab(index)


def _dispose(*widgets):
    """Destroy widgets for real, so nothing of theirs outlives the test.

    deleteLater() only queues a deferred delete, and the queue is run by an
    idle event loop — the tests pump processEvents(), which does not run it.
    A widget cleaned up with deleteLater() alone therefore survives: still
    visible, still connected to AppState.pdf_changed. The next test's
    open_file() then makes it react to the new document — the greyscale panel
    rescans it, and that opens the file behind the next test's back. This is
    how a page-geometry test used to make an unrelated colour-space test
    fail. Owned jobs are cancelled first, so their results have nowhere to
    land, and the deferred-delete queue is flushed by hand.
    """
    for w in widgets:
        cancel_owner(w)
        w.close()
        w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _ink_margins(path, i=0, scale=4):
    """(left, right, bottom, top) white space around the ink of page `i`, in mm.
    Used to check that content really is centred in the sheet."""
    d = pdfium.PdfDocument(path)
    im = d[i].render(scale=scale, fill_color=(255, 255, 255, 255)).to_pil().convert("L")
    d.close()
    from PIL import ImageOps
    bb = ImageOps.invert(im).getbbox()
    assert bb is not None, f"{path} page {i+1} is blank"
    l, t, r, b = bb                     # r/b are exclusive
    W, H = im.size
    return (l/scale/MM, (W-r)/scale/MM, (H-b)/scale/MM, t/scale/MM)


def _nup_panel(page_tool=None):
    """The N-Up panel; `page_tool` is the Scale/Crop panel it takes pages from."""
    panel = NUpPanel()
    if page_tool is not None:
        panel.use_page_tool(page_tool)
    return panel


def _nup(src, *, cols=1, rows=1, fmt=None, margins=0.0, edge=0.0, fit=False, name="nup_c.pdf"):
    """Run the real N-Up panel over `src` and return the output path."""
    _open(src)
    p = _nup_panel()
    p.cols.setValue(cols); p.rows.setValue(rows)
    # None means the sheet is sized from the source page and the grid.
    if fmt is not None:
        p._media_format.set_format(fmt)
    p.fit.setChecked(fit); p.edge.setValue(edge)
    for w in p._crop_edges.fields: w.setValue(margins)
    out = os.path.join(_TMP, name); p.save_pdf = lambda *a, **k: out
    cap = {}; p.open_result = lambda path, t="": cap.update(p=path); _sync_async(p)
    p._run_action()
    return cap["p"], p


def _refused(panel, *words):
    """The preview still shows the page, says why it cannot be made and turns
    the run button off."""
    pixmap, info = panel._render_preview(400, 500, 1)
    assert pixmap is not None, info
    reason = panel._problem_label.text()
    assert all(word in reason for word in words), reason
    assert reason and not panel._problem_label.isHidden() and not panel.run_btn.isEnabled()
    return reason


def _brightest(path, i):
    d = pdfium.PdfDocument(path)
    im = d[i].render(scale=1, fill_color=(255, 255, 255, 255)).to_pil().convert("L")
    px = image_pixels(im); d.close()
    return max(px)


def _settle(vp, done, tries=600):
    """Pump the event loop until `done()`. `vp` is unused — kept because most
    callers pass the viewer they are waiting on, which reads better."""
    for _ in range(tries):
        _app.processEvents(); time.sleep(0.02)
        if done():
            return True
    return False


def _wait_for(done, timeout=5.0):
    """Pump Qt until the specific asynchronous result arrives, with a limit."""
    end = time.monotonic() + timeout
    while True:
        _app.processEvents()
        if done():
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.005)


def _spin(n=60, delay=0.02):
    for _ in range(n):
        _app.processEvents(); time.sleep(delay)


def _pdfium_page_text(path):
    """The text layer of each page, read through pdfium (which sees an OCR
    layer that pypdf's extract_text can miss). Named apart from _page_labels
    below — two helpers with one name silently shadowed each other."""
    # The viewer can still be rendering when an export is inspected.
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(path)
        try:
            return [doc[i].get_textpage().get_text_range().strip()
                    for i in range(len(doc))]
        finally:
            doc.close()


def _open_single_view(path, w=1000, h=760):
    """A viewer showing `path`, settled on its first real render."""
    from tools.viewer.panel import PageViewerPanel
    from tools.render.caches import _FullPageCache
    # Start from a cold cache: these tests care about what happens when the
    # cached render is coarser or finer than the zoom asked for, and a render
    # left behind by an earlier test decides that for them.
    _FullPageCache.invalidate()
    vp = PageViewerPanel(); vp.resize(w, h); vp.show()
    vp.open_file(path)
    _settle(vp, lambda: vp.tabs.count() and vp.tabs.currentWidget().single._last_pm,
            tries=300)
    sv = vp.tabs.currentWidget().single
    _settle(vp, lambda: sv._render_task is None
            and not getattr(sv, "_showing_provisional", False), tries=300)
    return vp, sv


def _page_labels(path):
    return [p.extract_text().strip().replace("\n", "") for p in PdfReader(path).pages]


# Built once, at import: see the module docstring.
FX = _make_fixtures()
