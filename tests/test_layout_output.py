"""What Layout writes into the file: gradients, links, back sides, ink of the marks."""
import os
from dataclasses import replace

import pikepdf
import pypdfium2 as pdfium
from PIL import Image, ImageChops
from pikepdf import Array, Dictionary, Name

from tests.support import _TMP
from tools.jobs import null_progress
from tools.panels._press_boxes import UNCHANGED, PressBoxes, SheetPaper, write_press_boxes
from tools.panels._booklet import Binding, BookletSheet, write_booklet
from tools.panels.nup import NUpSettings, write_nup
from tools.printing import spool

_PLAIN = PressBoxes((0,) * 4, (0,) * 4, "actual", (0, 0), None)
_SCALED = replace(_PLAIN, crop_scale="fit")


def _path(name):
    return os.path.join(_TMP, name)


def _scale(source, out, factor, width=400, height=600):
    write_press_boxes(source, out, None, (0,) * 4, ("size", (width * factor, height * factor)),
                      ("media", None), _SCALED, null_progress())


def _gradients(name, *, inherited=False, copies=1):
    """A page filled through a gradient and through tiles, and a form that relies
    on the page's resources."""
    path = _path(name)
    with pikepdf.new() as pdf:
        blend = Dictionary(FunctionType=2, Domain=Array([0, 1]), C0=Array([1, 0, 0]),
                           C1=Array([0, 0, 1]), N=1)
        gradient = pdf.make_indirect(Dictionary(PatternType=2, Shading=Dictionary(
            ShadingType=2, ColorSpace=Name.DeviceRGB, Coords=Array([50, 0, 350, 0]),
            Function=blend)))
        tiles = pikepdf.Stream(pdf, b"0 .5 0 rg 0 0 30 30 re f")
        for key, value in dict(Type=Name.Pattern, PatternType=1, PaintType=1, TilingType=1,
                               BBox=Array([0, 0, 60, 60]), XStep=60, YStep=60,
                               Matrix=Array([1, 0, 0, 1, 7, 11]), Resources=Dictionary()).items():
            tiles["/" + key] = value
        form = pikepdf.Stream(pdf, b"/Pattern cs /Blend scn 50 40 300 100 re f")
        form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 400, 600])
        resources = Dictionary(Pattern=Dictionary(Blend=gradient, Tiles=tiles),
                               XObject=Dictionary(Old=form))
        for _ in range(copies):
            page = pdf.add_blank_page(page_size=(400, 600))
            page.obj.Contents = pdf.make_stream(
                b"/Pattern cs /Blend scn 50 400 300 150 re f /Tiles scn 50 200 300 150 re f /Old Do")
            if inherited:
                del page.obj["/Resources"]
            else:
                page.obj.Resources = resources
        if inherited:
            pdf.Root.Pages.Resources = resources
        pdf.save(path)
    return path


def _image(path, index, width):
    with pdfium.PdfDocument(path) as document:
        page = document[index]
        return page.render(scale=width / page.get_width()).to_pil().convert("RGB")


def _unlike(path, index, reference):
    shown = _image(path, index, reference.width).resize(reference.size)
    values = ImageChops.difference(shown, reference).convert("L").histogram()
    return sum(values[90:]) / sum(values)


def test_gradients_and_tiles_scale_with_the_page():
    for name, options in (("grad.pdf", {"copies": 2}), ("grad_tree.pdf", {"inherited": True})):
        source = _gradients(name, **options)
        reference = _image(source, 0, 400)
        out = _path("scaled_" + name)
        for factor in (.5, 1.5):
            _scale(source, out, factor)
            for index in range(options.get("copies", 1)):
                assert _unlike(out, index, reference) < .02, (name, factor, index)


def test_gradients_scale_with_a_mirrored_bleed():
    source, out = _gradients("grad_mirror.pdf"), _path("grad_mirrored.pdf")
    write_press_boxes(source, out, None, (0,) * 4, None, None,
                      replace(_PLAIN, mirror=20), null_progress())
    reference = _image(source, 0, 400)
    shown = _image(out, 0, 440).crop((20, 20, 420, 620))
    values = ImageChops.difference(shown, reference).convert("L").histogram()
    assert sum(values[90:]) / sum(values) < .02


def test_gradients_scale_with_the_printed_page():
    source, out = _gradients("grad_print.pdf"), _path("grad_printed.pdf")
    spool._place_on_sheet(source, out, 200, 300, spool.FIT, 100)
    assert _unlike(out, 0, _image(source, 0, 400)) < .03


def test_links_and_empty_fields_are_no_reason_to_refuse_a_page():
    source, out = _path("links.pdf"), _path("links_out.pdf")
    link = dict(Type=Name.Annot, Subtype=Name.Link, F=4)
    with pikepdf.new() as pdf:
        shared = [pdf.make_indirect(Dictionary(
                      **link, Rect=Array([100, 200, 200, 220]),
                      QuadPoints=Array([100, 220, 200, 220, 100, 200, 200, 200]))),
                  pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, F=4,
                                               FT=Name.Tx, T=pikepdf.String("name"),
                                               Rect=Array([20, 20, 120, 40])))]
        for _ in range(2):
            pdf.add_blank_page(page_size=(400, 600)).obj.Annots = Array(shared)
        pdf.Root.AcroForm = Dictionary(Fields=Array([shared[1]]))
        pdf.save(source)
    _scale(source, out, .5)
    with pikepdf.open(out) as pdf:
        for page in pdf.pages:
            found = [a for a in page.obj.Annots if a.Subtype == Name.Link]
            assert [[round(float(v)) for v in a.Rect] for a in found] == [[50, 100, 100, 110]]
            assert [round(float(v)) for v in found[0].QuadPoints] == [50, 110, 100, 110, 50, 100, 100, 100]


def test_a_filled_field_that_cannot_be_drawn_is_still_refused():
    from tools.panels._press_boxes import _draws_something
    field = Dictionary(Subtype=Name.Widget, FT=Name.Tx)
    assert not _draws_something(field)
    assert _draws_something(Dictionary(Subtype=Name.Widget, Parent=Dictionary(V=pikepdf.String("5 EUR"))))
    assert _draws_something(Dictionary(Subtype=Name.Stamp))
    signature = Dictionary(Subtype=Name.Widget, FT=Name.Sig, V=Dictionary(), Rect=Array([-10] * 4))
    assert not _draws_something(signature)


def test_the_back_of_a_sheet_has_its_margins_the_other_way_round():
    source, out = _path("cards.pdf"), _path("cards_out.pdf")
    with pikepdf.new() as pdf:
        for _ in range(2):
            page = pdf.add_blank_page(page_size=(100, 60))
            page.obj.Contents = pdf.make_stream(b"0 g 0 0 100 60 re f")
        pdf.save(source)
    settings = NUpSettings(2, 1, 3, SheetPaper((-10, -10, -60, -15)), marks="guides")
    write_nup(source, out, [0, 1], settings, null_progress())
    front, back = (_image(out, side, 800) for side in (0, 1))
    turned = back.transpose(Image.Transpose.FLIP_LEFT_RIGHT)    # as seen through the paper
    values = ImageChops.difference(front, turned).convert("L").histogram()
    assert sum(values[90:]) / sum(values) < .003


def test_marks_are_pure_black_ink_and_the_colour_profile_stays():
    source, sheet, booklet = _path("intent.pdf"), _path("intent_nup.pdf"), _path("intent_book.pdf")
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(200, 100))
        pdf.Root.OutputIntents = Array([Dictionary(
            Type=Name.OutputIntent, S=Name.GTS_PDFX,
            OutputConditionIdentifier=pikepdf.String("FOGRA39"))])
        pdf.save(source)
    write_nup(source, sheet, [0], NUpSettings(1, 1, paper=SheetPaper((-30,) * 4), marks="guides"),
              null_progress())
    write_booklet(source, booklet, UNCHANGED, BookletSheet(SheetPaper((-30,) * 4), "guides"),
                  Binding(), null_progress())
    for path in (sheet, booklet):
        with pikepdf.open(path) as pdf:
            assert str(pdf.Root.OutputIntents[0].OutputConditionIdentifier) == "FOGRA39"
    for path in (sheet, booklet):
        with pikepdf.open(path) as pdf:
            content = pdf.pages[0].Contents.read_bytes()
        assert b"0 0 0 1 K" in content and b"RG" not in content
