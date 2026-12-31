"""
The one place a PDF page becomes pixels.

Everything the viewer puts on screen — a thumbnail, a whole page, the window of
a page at deep zoom — goes through :func:`render_window`. It has three
properties that the two hand-rolled render paths it replaced did not:

**It can be stopped.** pdfium's progressive API (``FPDF_RenderPageBitmap_Start``
/ ``_Continue``) renders in slices with a callback that decides between them
whether to pause. Rendering one page of a poster-sized PDF takes 130-550 ms, and
a plain ``FPDF_RenderPageBitmap`` is 130-550 ms during which nothing can
interrupt it: the render thread is inside C, holding the process-wide pdfium
lock. Turning the page then meant waiting for a pre-render nobody wanted any
more to finish first. With a :data:`SLICE_MS` budget the same render is 25
slices and a cancel takes effect at the next one — measured at 5 ms against
131 ms, for no measurable loss of throughput.

**It does not copy the pixels four times.** ``bitmap.to_pil().convert("RGB")``,
``.tobytes()``, ``QImage(...).copy()`` was a colour conversion and three full
copies. pdfium's BGRA output is byte-for-byte ``QImage::Format_RGB32`` on a
little-endian machine, so the buffer is wrapped and copied once: 2.4 ms against
23.9 ms for a 1400x1000 window, and the gap grows with the bitmap.

**It rotates in pdfium.** ``FPDF_RenderPageBitmap_Start`` takes a quarter-turn
count, so a rotated page is rasterised turned instead of being rendered upright
and then turned by PIL — one less full-image pass (40 ms on a 4000x2830 render),
and no second bitmap alive at the same time.

Geometry
--------
Callers work in *displayed* pixel space: the page as it appears on screen, with
its rotation already applied, measuring ``page_px`` across. pdfium is told the
displayed page size and a negative offset, which is exactly the same statement,
so there is no coordinate mapping here to get wrong — see :func:`page_px_size`
in ``tools.render.region`` for how a scale becomes that size.
"""

from contextlib import contextmanager
import ctypes
import logging


from tools.render.document_cache import open_page

# How long a render slice may run before the pause callback is asked again.
# The cancel latency; also the granularity at which the GIL is handed back.
SLICE_MS = 8

# The callback type is created once: every ctypes.CFUNCTYPE(...) call builds a
# new type object, and pdfium is handed a pointer to an instance of it.
_PAUSE_CB = None


def _pause_type():
    global _PAUSE_CB
    if _PAUSE_CB is None:
        import pypdfium2.raw as pdfium_c
        _PAUSE_CB = ctypes.CFUNCTYPE(ctypes.c_int,
                                     ctypes.POINTER(pdfium_c.IFSDK_PAUSE))
    return _PAUSE_CB


def _quarter_turns(rotation):
    """pdfium's `rotate` argument: quarter turns clockwise, 0-3."""
    return int(round((rotation % 360) / 90.0)) % 4


def _image_from_bitmap(bitmap):
    """Wrap a BGRA pdfium bitmap as a QImage, copying once.

    Qt is imported here rather than at the top of the module: the pre-render
    worker processes import this file for render_window_raw, and pulling
    PyQt6.QtGui into each of them would cost a GUI toolkit per worker for a
    function they never call.

    Format_RGB32 is 0xffRRGGBB packed into a 32-bit int, which on a
    little-endian machine is the bytes B, G, R, X — pdfium's BGRA layout, with
    the alpha byte ignored rather than blended. The copy is what detaches the
    QImage from the bitmap's buffer, which is freed when the bitmap is.
    """
    from PyQt6.QtGui import QImage
    return QImage(bitmap.buffer, bitmap.width, bitmap.height, bitmap.stride,
                  QImage.Format.Format_RGB32).copy()


def _raw_from_bitmap(bitmap):
    """The same pixels as plain bytes, for crossing a process boundary.

    (buffer, width, height, stride) — BGRA, which is QImage's Format_RGB32 on a
    little-endian machine, so the receiving side wraps it without converting.
    """
    return (bytes(bitmap.buffer), bitmap.width, bitmap.height, bitmap.stride)


# Replaced as a whole on the GUI thread. Tasks snapshot the options so an
# in-flight render cannot mix two settings or populate the new screen cache.
_screen = {}


def set_screen_options(options):
    global _screen
    _screen = options.copy()


def screen_options():
    return _screen


@contextmanager
def _screen_objects(page, options, width, cancel):
    """Temporarily adjust strokes under open_page's lock. Restore even on
    cancellation: the same open page can next be used for printing."""
    import pypdfium2.raw as pdfium_c

    weights = options.get("weights", True)
    enhance = weights and options.get("thin", False)
    hide = not options.get("large", True)
    changes = []
    try:
        if hide or enhance or not weights:
            # PDFium already gives thin strokes approximately one pixel.
            # At a pixel boundary that coverage splits over two pale rows.
            minimum = 1.5 if enhance else 1.0
            scale = width / max(1, page.get_width())
            for index in range(pdfium_c.FPDFPage_CountObjects(page)):
                if index % 256 == 0 and cancel and cancel():
                    yield False
                    return
                obj = pdfium_c.FPDFPage_GetObject(page, index)
                kind = pdfium_c.FPDFPageObj_GetType(obj)
                if hide and kind == pdfium_c.FPDF_PAGEOBJ_IMAGE:
                    w, h = ctypes.c_uint(), ctypes.c_uint()
                    active = ctypes.c_int()
                    if (pdfium_c.FPDFImageObj_GetImagePixelSize(obj, w, h)
                            and w.value * h.value >= 1000000
                            and pdfium_c.FPDFPageObj_GetIsActive(obj, active) and active.value
                            and pdfium_c.FPDFPageObj_SetIsActive(obj, False)):
                        changes.append((pdfium_c.FPDFPageObj_SetIsActive, obj, True))
                elif kind == pdfium_c.FPDF_PAGEOBJ_PATH and (enhance or not weights):
                    stroke, fill = ctypes.c_int(), ctypes.c_int()
                    if not pdfium_c.FPDFPath_GetDrawMode(obj, fill, stroke) or not stroke.value:
                        continue
                    size, matrix = ctypes.c_float(), pdfium_c.FS_MATRIX()
                    if not (pdfium_c.FPDFPageObj_GetStrokeWidth(obj, size)
                            and pdfium_c.FPDFPageObj_GetMatrix(obj, matrix)):
                        continue
                    factor = scale * abs(matrix.a * matrix.d - matrix.b * matrix.c) ** .5
                    if factor and (not weights or size.value * factor < minimum):
                        if pdfium_c.FPDFPageObj_SetStrokeWidth(obj, minimum / factor):
                            changes.append((pdfium_c.FPDFPageObj_SetStrokeWidth, obj, size.value))
        yield True
    finally:
        for restore, obj, previous in reversed(changes):
            restore(obj, previous)


def _image_reduction(page, width):
    """Only compensate a downsampled image sheet. Applying the same filter to
    vector paths would amplify the renderer's minimum stroke width again."""
    import pypdfium2.raw as pdfium_c

    if pdfium_c.FPDFPage_CountObjects(page) != 1:
        return 1.
    obj = pdfium_c.FPDFPage_GetObject(page, 0)
    if pdfium_c.FPDFPageObj_GetType(obj) != pdfium_c.FPDF_PAGEOBJ_IMAGE:
        return 1.
    w, h = ctypes.c_uint(), ctypes.c_uint()
    if not pdfium_c.FPDFImageObj_GetImagePixelSize(obj, w, h):
        return 1.
    sheet_area = width * width * page.get_height() / max(1., page.get_width())
    return (w.value * h.value / max(1., sheet_area)) ** .5


def _screen_image(bitmap, options, x, y, reduction):
    from PIL import Image, ImageChops, ImageFilter
    from PyQt6.QtGui import QImage

    if not options.get("grid") and reduction <= 1:
        return _image_from_bitmap(bitmap)
    image = bitmap.to_pil()
    if options.get("grid"):
        tile = Image.new("RGB", (16, 16), "white")
        tile.paste((220, 220, 220), (0, 0, 8, 8))
        tile.paste((220, 220, 220), (8, 8, 16, 16))
        # Keep the checkerboard anchored to the sheet when panning.
        backing = Image.new("RGB", image.size)
        for top in range(-(y % 16), image.height, 16):
            for left in range(-(x % 16), image.width, 16):
                backing.paste(tile, (left, top))
        backing.paste(image, mask=image.getchannel("A"))
        image = backing
    if reduction > 1:
        # A two-pixel pen shrunk tenfold covers only a fifth of a pixel.
        # Estimate its ink coverage before reduction, limiting the gain
        # and protecting flat areas (including solid grey backgrounds).
        image = image.convert("RGB")
        grey = image.convert("L")
        edge = ImageChops.subtract(grey.filter(ImageFilter.BoxBlur(3)), grey)
        mask = edge.point(lambda diff: min(255, diff * 85))
        gain = min(6., 1 + (reduction - 1) * .55)
        ink = image.point(lambda value: round(255 * (value / 255) ** gain))
        image = Image.composite(ink, image, mask)
    return QImage(image.tobytes(), image.width, image.height, image.width * 3,
                  QImage.Format.Format_RGB888).copy()


def render_window(path, page_index, page_px_w, page_px_h, box=None,
                  rotation=0, should_cancel=None, slice_ms=SLICE_MS,
                  printing=False, display=None):
    """Rasterise part of a page into a QImage. See _render_window."""
    return _render_window(path, page_index, page_px_w, page_px_h, box,
                          rotation, should_cancel, slice_ms, _image_from_bitmap,
                          printing, None if printing else display)


def render_window_raw(path, page_index, page_px_w, page_px_h, box=None,
                      rotation=0, should_cancel=None, slice_ms=SLICE_MS,
                      printing=False):
    """Rasterise part of a page into plain bytes, for a worker process.

    Same render, different last step: (buffer, w, h, stride) instead of a
    QImage, so the result can be pickled back to the process that has the GUI.
    """
    return _render_window(path, page_index, page_px_w, page_px_h, box,
                          rotation, should_cancel, slice_ms, _raw_from_bitmap,
                          printing)


def _render_window(path, page_index, page_px_w, page_px_h, box,
                   rotation, should_cancel, slice_ms, finish, printing=False, display=None):
    """Rasterise part of a page.

    `page_px_w`/`page_px_h` are the size of the whole page in displayed pixels
    (rotation applied); `box` is ``(x, y, w, h)`` within that space, defaulting
    to the whole page. Returns a QImage exactly ``w`` x ``h``, or None if
    `should_cancel` asked to stop or the page could not be rendered.

    `should_cancel` is called between slices, at most every `slice_ms`
    milliseconds of rendering.
    """
    import time
    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_c

    page_px_w = max(1, int(page_px_w))
    page_px_h = max(1, int(page_px_h))
    if box is None:
        box = (0, 0, page_px_w, page_px_h)
    x, y, w, h = (int(box[0]), int(box[1]), max(1, int(box[2])), max(1, int(box[3])))

    if should_cancel is not None and should_cancel():
        return None

    deadline = [0.0]

    def _need_pause(_p):
        return 1 if time.monotonic() >= deadline[0] else 0

    callback = _pause_type()(_need_pause)
    pause = pdfium_c.IFSDK_PAUSE(version=1, NeedToPauseNow=callback, user=None)

    # FPDF_ANNOT draws markup annotations (highlights, stamps, ink). Form
    # *widgets* are also annotations, but pdfium does not paint their
    # values through this flag — that is a separate form-fill pass
    # (FPDF_FFLDraw) after the page has been rasterised. Skipping it is
    # how a filled-in delivery note showed blank in the viewer while
    # Acrobat showed it filled: the typed value lives in the field
    # dictionary, and only FFLDraw (or a pre-generated appearance
    # stream that this flag still does not composite) puts it on the
    # bitmap. pypdfium2's page.render() does both; this path has to too.
    #
    # FPDF_PRINTING honours the Print annotation flag, so a field set to
    # "Visible but doesn't print" stays on screen and drops off paper,
    # and "Hidden but printable" does the reverse — Acrobat's four
    # Form Field visibility states.
    flags = pdfium_c.FPDF_ANNOT
    options = display or {}
    if not options.get("paths", True):
        flags |= pdfium_c.FPDF_RENDER_NO_SMOOTHPATH
    if not options.get("images", True):
        flags |= pdfium_c.FPDF_RENDER_NO_SMOOTHIMAGE
    if options.get("text") == "Aus":
        flags |= pdfium_c.FPDF_RENDER_NO_SMOOTHTEXT
    elif options.get("text") == "LCD-Monitor":
        flags |= pdfium_c.FPDF_LCD_TEXT
    if printing:
        flags |= pdfium_c.FPDF_PRINTING
    rotate = _quarter_turns(rotation)

    try:
        with open_page(path, page_index) as page, _screen_objects(
                page, options, page_px_h if rotate % 2 else page_px_w, should_cancel) as ready:
            if not ready:
                return None
            bitmap = pdfium.PdfBitmap.new_native(
                w, h, pdfium_c.FPDFBitmap_BGRA, rev_byteorder=False)
            try:
                # White under the page: a PDF paints no background of its own,
                # and an uninitialised bitmap shows through wherever it doesn't.
                bitmap.fill_rect((255, 255, 255, 0 if options.get("grid") else 255), 0, 0, w, h)

                budget = max(1, int(slice_ms)) / 1000.0
                deadline[0] = time.monotonic() + budget
                status = pdfium_c.FPDF_RenderPageBitmap_Start(
                    bitmap, page, -x, -y, page_px_w, page_px_h,
                    rotate, flags, ctypes.byref(pause))
                try:
                    while status == pdfium_c.FPDF_RENDER_TOBECONTINUED:
                        if should_cancel is not None and should_cancel():
                            return None
                        deadline[0] = time.monotonic() + budget
                        status = pdfium_c.FPDF_RenderPage_Continue(
                            page, ctypes.byref(pause))
                finally:
                    # Required whether the render finished or was abandoned: it
                    # frees the progressive renderer hanging off the page. Skip
                    # it and the next render of that page renders nothing.
                    pdfium_c.FPDF_RenderPage_Close(page)

                if status == pdfium_c.FPDF_RENDER_FAILED:
                    return None
                formenv = getattr(page, "formenv", None)
                if formenv is not None:
                    try:
                        pdfium_c.FPDF_FFLDraw(
                            formenv, bitmap, page, -x, -y,
                            page_px_w, page_px_h, rotate, flags)
                    except Exception:
                        # A broken form is not a reason to throw the page away:
                        # the content stream still rendered, only the values
                        # in the fields are missing, which is what happened
                        # everywhere before this pass existed.
                        logging.debug(
                            "raster: form fields of %s page %s not drawn",
                            path, page_index, exc_info=True)
                # A render that got as far as finishing is returned even if the
                # caller has since lost interest: it costs one copy, and the
                # caller may still want to cache it. Only an abandoned one
                # comes back None.
                if not options:
                    return finish(bitmap)
                reduction = 1.
                if options.get("detail"):
                    reduction = _image_reduction(page, page_px_h if rotate % 2 else page_px_w)
                return _screen_image(bitmap, options, x, y, reduction)
            finally:
                try:
                    bitmap.close()
                except Exception:
                    logging.debug("raster: bitmap close failed", exc_info=True)
    except Exception:
        logging.exception("raster: rendering %s page %s failed", path, page_index)
        return None
