"""
Bleed mirrored from the edge of the artwork in Layout.
"""
import os
import pikepdf
import pypdfium2 as pdfium
from pypdf import PdfReader
from reportlab.pdfgen import canvas
from tools.i18n import tr
from tools.jobs import null_progress
from tools.panels._press_boxes import PagePreparation, PressBoxes, artwork_passes, write_press_boxes
from tools.panels.crop_resize import CropResizePanel
from tools.panels.nup import NUpSettings, write_nup
from tools.render.document_cache import PDFIUM_LOCK
from tests.support import MM, _TMP, _dispose, _open, _wait_for

RED, GREEN, BLUE, YELLOW = (255, 0, 0), (0, 160, 0), (0, 0, 255), (255, 220, 0)


def _quadrants(name, *, rotate=0, slug=0, declared=False):
    """A 100 x 60 mm page in four colours, red bottom left, on grey slug."""
    path = os.path.join(_TMP, name)
    w, h, s = 100 * MM, 60 * MM, slug * MM
    c = canvas.Canvas(path, pagesize=(w + 2 * s, h + 2 * s))
    c.setFillGray(.5)
    c.rect(0, 0, w + 2 * s, h + 2 * s, stroke=0, fill=1)
    for x, y, rgb in ((0, 0, RED), (w / 2, 0, GREEN), (0, h / 2, BLUE), (w / 2, h / 2, YELLOW)):
        c.setFillColorRGB(*(v / 255 for v in rgb))
        c.rect(s + x, s + y, w / 2, h / 2, stroke=0, fill=1)
    c.save()
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        if declared:
            page.obj["/BleedBox"] = page.obj["/TrimBox"] = pikepdf.Array([s, s, s + w, s + h])
        page.obj["/Rotate"] = rotate
        pdf.save(path)
    return path


def _boxes(**kwargs):
    return PressBoxes(bleed=(0,) * 4, trim=(0,) * 4, placement="actual", offset=(0, 0),
                      marks=kwargs.pop("marks", None), **kwargs)


def _export(src, *, margins=(0,) * 4, media=None, bleed=None, amount=3, **boxes):
    out = src[:-4] + "_out.pdf"
    write_press_boxes(src, out, None, margins, media, bleed,
                      _boxes(mirror=amount * MM, **boxes), null_progress())
    return out


def _render(path, scale=4):
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(path)
        try:
            return doc[0].render(scale=scale).to_pil().convert("RGB")
        finally:
            doc.close()


def _at(image, x, y, scale=4):
    """The colour at x, y in millimetres from the bottom left."""
    return image.getpixel((int(x * MM * scale), image.height - 1 - int(y * MM * scale)))


def _near(a, b):
    return all(abs(x - y) < 6 for x, y in zip(a, b))


def _mm(box):
    return [round(float(v) / MM, 2) for v in box]


def test_missing_bleed_is_mirrored_around_an_unchanged_page():
    out = _export(_quadrants("mirror.pdf"))
    page = PdfReader(out).pages[0]
    assert _mm(page.mediabox) == _mm(page.bleedbox) == [0, 0, 106, 66]
    assert _mm(page.trimbox) == [3, 3, 103, 63]
    image = _render(out)
    # Every edge and corner of the bleed, and no white seam at the trim.
    for x, y, colour in ((1, 1, RED), (105, 1, GREEN), (1, 65, BLUE), (105, 65, YELLOW),
                         (1, 20, RED), (30, 1, RED), (105, 50, YELLOW), (80, 65, YELLOW)):
        assert _near(_at(image, x, y), colour), (x, y)
    assert all(_near(image.getpixel((x, 100)), BLUE) for x in range(60))


def test_mirrored_bleed_follows_a_turned_page():
    out = _export(_quadrants("mirror_turned.pdf", rotate=90))
    assert _mm(PdfReader(out).pages[0].trimbox) == [3, 3, 63, 103]
    image = _render(out)
    # Clockwise: what was bottom left is now top left.
    for x, y, colour in ((1, 105, RED), (1, 1, GREEN), (65, 105, BLUE), (65, 1, YELLOW)):
        assert _near(_at(image, x, y), colour), (x, y)


def test_slug_outside_the_declared_bleed_is_never_mirrored_or_printed():
    out = _export(_quadrants("mirror_slug.pdf", slug=10, declared=True))
    # The slug has room for the added bleed, so the sheet stays as it is.
    page = PdfReader(out).pages[0]
    assert _mm(page.mediabox) == [0, 0, 120, 80] and _mm(page.bleedbox) == [7, 7, 113, 73]
    image = _render(out)
    assert _near(_at(image, 8, 8), RED) and _near(_at(image, 112, 72), YELLOW)
    assert _near(_at(image, 3, 40), (255, 255, 255))


def test_bleed_is_added_outside_a_declared_trimbox_too():
    # Folio's own exports declare a TrimBox 3 mm inside the page.
    src = _quadrants("mirror_trimmed.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.pages[0].obj["/TrimBox"] = pikepdf.Array([3 * MM, 3 * MM, 97 * MM, 57 * MM])
        pdf.save(src)
    page = PdfReader(_export(src)).pages[0]
    assert _mm(page.bleedbox) == [0, 0, 106, 66] and _mm(page.trimbox) == [3, 3, 103, 63]
    # Entering the declared size moves the line back; the artwork stays put.
    out = _export(src, trim_size=(94 * MM, 54 * MM))
    assert _mm(PdfReader(out).pages[0].trimbox) == [6, 6, 100, 60]
    image = _render(out)
    assert _near(_at(image, 52.5, 20), RED) and _near(_at(image, 53.5, 20), GREEN)
    # Artwork that already covers the area is drawn once.
    clip, ink = (0, 0, 10, 10), (-1, -1, 11, 11)
    assert artwork_passes((1, 0, 0, 1, 0, 0), clip, ink) == [((1, 0, 0, 1, 0, 0), clip)]


def test_a_box_entered_at_the_size_on_show_means_the_same_edge():
    # 595 x 842 pt is 209.9 mm wide and shown as 210.
    path = os.path.join(_TMP, "short_a4.pdf")
    c = canvas.Canvas(path, pagesize=(595, 842))
    c.rect(0, 0, 595, 842, fill=1)
    c.save()
    _open(path)
    panel = CropResizePanel()
    try:
        assert panel._render_preview(400, 500, 1)[0] is not None

        def press():
            return panel._page_preparation().geometry(595, 842, ((0, 0, 595, 842),) * 2)[2]

        for field, value in zip(panel._trim_size, (210, 297)):
            field.setValue(value)
        pixmap, reason = panel._render_preview(400, 500, 1)
        assert pixmap is not None, reason
        assert press().trim == press().bleed == (0, 0, 595, 842)
        panel._mirror_bleed.setValue(3)
        layout = press()
        assert all(abs(a - b) < .001 for a, b in zip(layout.trim, layout.ink))
        panel._mirror_bleed.setValue(0)
        panel._crop_format.set_format("A4")
        assert press().bleed == (0, 0, 595, 842)
        # The size fields resize around the source box while Unverändert.
        panel._crop_format.set_format(tr("Unverändert"))
        panel._bleed_size[0].setValue(200)
        panel._bleed_size[0].setValue(210)
        assert panel._bleed_override and press().bleed == (0, 0, 595, 842)
        # A real difference is still refused.
        panel._trim_size[0].setValue(211)
        pixmap, reason = panel._render_preview(400, 500, 1)
        assert pixmap is None and "TrimBox" in reason
    finally:
        _dispose(panel)


def test_mirrored_page_does_not_contain_itself():
    out = _export(_quadrants("mirror_form.pdf"))
    with pikepdf.open(out) as pdf:
        outer = pdf.pages[0].obj["/Resources"]["/XObject"]
        assert list(outer.keys()) == ["/Mirror0"]
        # qpdf fills a page's form lazily, from what the page draws by then.
        assert b"/Mirror0" not in outer["/Mirror0"].read_bytes()
        assert "/XObject" not in outer["/Mirror0"].get("/Resources", {})
        assert not pdf.check_pdf_syntax()


def test_mirrored_bleed_is_independent_of_the_bleedbox_size_and_stock():
    src = _quadrants("mirror_sizes.pdf")
    # The BleedBox setting scales the page as it always did; the mirror adds.
    half = {"bleed": ("size", (50 * MM, 30 * MM)), "crop_scale": "fit"}
    page = PdfReader(_export(src, **half)).pages[0]
    assert _mm(page.mediabox) == [0, 0, 100, 60]
    assert _mm(page.bleedbox) == [22, 12, 78, 48] and _mm(page.trimbox) == [25, 15, 75, 45]
    out = _export(src, media=("size", (56 * MM, 36 * MM)), **half)
    assert _mm(PdfReader(out).pages[0].bleedbox) == [0, 0, 56, 36]
    image = _render(out)
    assert _near(_at(image, 1, 1), RED) and _near(_at(image, 55, 35), YELLOW)
    # "Wie Blattgröße": inside a fixed sheet, around one that follows the page.
    page = PdfReader(_export(src, bleed=("media", None), crop_scale="fit",
                             media=("size", (100 * MM, 60 * MM)))).pages[0]
    assert _mm(page.bleedbox) == [0, 0, 100, 60] and _mm(page.trimbox) == [3, 3, 97, 57]
    page = PdfReader(_export(src, bleed=("media", None), crop_scale="fit")).pages[0]
    assert _mm(page.bleedbox) == [0, 0, 106, 66] and _mm(page.trimbox) == [3, 3, 103, 63]
    # Marks get paper of their own when the sheet follows the page.
    page = PdfReader(_export(src, marks="guides")).pages[0]
    assert _mm(page.mediabox) == [0, 0, 116, 76] and _mm(page.trimbox) == [8, 8, 108, 68]
    page = PdfReader(_export(src, media=("size", (200 * MM, 100 * MM)))).pages[0]
    assert _mm(page.trimbox) == [50, 20, 150, 80]
    # A positive Rand cuts first; a negative one is room the bleed can use.
    page = PdfReader(_export(src, margins=(0, 0, 10 * MM, -4 * MM))).pages[0]
    assert _mm(page.mediabox) == [0, 0, 97, 66] and _mm(page.trimbox) == [3, 3, 93, 63]
    try:
        _export(src, media=("size", (100 * MM, 60 * MM)))
    except ValueError as exc:
        assert "BleedBox" in str(exc)
    else:
        raise AssertionError("the bleed cannot fit on a sheet of the finished size")


def test_nup_pieces_keep_their_mirrored_bleed():
    src = _quadrants("mirror_nup.pdf")
    out = src[:-4] + "_out.pdf"
    preparation = PagePreparation((0,) * 4, None, None, _boxes(mirror=3 * MM))
    settings = NUpSettings(2, 1, 1, (0,) * 4, (10 * MM, 0), None, "actual", True, False,
                           preparation)
    write_nup(src, out, [0], 0, settings, null_progress())
    assert _mm(PdfReader(out).pages[0].mediabox) == [0, 0, 222, 66]
    image = _render(out)
    for left in (0, 116):
        assert _near(_at(image, left + 1, 20), RED) and _near(_at(image, left + 105, 65), YELLOW)
    assert _near(_at(image, 111, 33), (255, 255, 255))


def test_layout_preview_matches_the_mirrored_export():
    src = _quadrants("mirror_panel.pdf")
    _open(src)
    panel = CropResizePanel()
    panel.resize(1000, 740)
    panel.show()
    try:
        panel.sheet.button.click()
        assert panel._mirror_bleed.isVisible() and panel._mirror_bleed.value() == 0
        panel._mirror_bleed.setValue(3)
        for zoom in (1, 12):
            pixmap, _ = panel._render_preview(530, 330, zoom)
            image = pixmap.toImage()
            if zoom == 1:
                scale = image.width() / 106
                for x, y, colour in ((1.5, 1.5, BLUE), (104, 1.5, YELLOW),
                                     (1.5, 64, RED), (104, 64, GREEN)):
                    pixel = image.pixelColor(int(x * scale), int(y * scale))
                    assert _near(pixel.getRgb()[:3], colour), (x, y)
        assert "106 × 66" in panel.sheet.size_label.text()
        assert "100 × 60" in panel.trim.size_label.text()
        out = os.path.join(_TMP, "mirror_panel_out.pdf")
        opened = []
        panel.save_pdf = lambda *_: out
        panel.open_result = lambda path, *_: opened.append(path)
        panel._run_action()
        assert _wait_for(lambda: opened == [out])
        assert _mm(PdfReader(out).pages[0].trimbox) == [3, 3, 103, 63]
        # Neither setting changes the other.
        for amount, total in ((5, "110 × 70"), (3, "106 × 66")):
            panel._mirror_bleed.setValue(amount)
            assert panel._render_preview(530, 330, 1)[0] is not None
            assert [f.value() for f in panel._bleed_size] == [100, 60]
            assert total in panel.sheet.size_label.text()
        panel._bleed_size[0].setValue(90)
        assert panel._render_preview(530, 330, 1)[0] is not None
        assert panel._mirror_bleed.value() == 3 and "96 × 66" in panel.sheet.size_label.text()
        panel._crop_format.set_format(tr("Wie Blattgröße"))
        assert panel._mirror_bleed.value() == 3
        panel._reset.click()
        assert panel._crop_target is None and panel._mirror_bleed.value() == 0
    finally:
        _dispose(panel)
