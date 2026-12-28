"""Grey pages go back into their document and nothing else in it is lost."""
import os
import shutil

import pikepdf
from PIL import ImageChops
from pikepdf import Array, Dictionary, Name, Stream, String

from tools.jobs import null_progress
from tools.panels._grey_pages import marks_need_colour
from tools.panels.grayscale import _already_grey_pages, _grey_vector
from tools.pure_black import prints_black_only
from tools.render.document_cache import PDFIUM_LOCK, open_document
from tests.support import _TMP

_FONT = Dictionary(F=Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
_DRAWING = (b"1 0 0 rg 120 70 60 20 re f 0 0 1 rg 60 160 40 60 re f "
            b"0 g BT /F 18 Tf 60 120 Td (Upright) Tj ET /Pattern cs /P scn 120 160 70 60 re f")
_HAS_GS = shutil.which("gs") or shutil.which("gswin64c")


def _look(pdf, content, **more):
    form = Stream(pdf, content)
    form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 40, 20])
    for key, value in more.items():
        form["/" + key] = value
    return pdf.make_indirect(form)


def _page(pdf, content=_DRAWING, **more):
    pdf.add_blank_page(page_size=(300, 300))
    page = pdf.pages[-1].obj
    tile = Stream(pdf, b"0 .6 0 rg 0 0 6 6 re f")
    for key, value in dict(PatternType=1, PaintType=1, TilingType=1, BBox=Array([0, 0, 13, 13]),
                           XStep=13, YStep=13, Resources=Dictionary()).items():
        tile["/" + key] = value
    page.Resources = Dictionary(Font=_FONT, Pattern=Dictionary(P=pdf.make_indirect(tile)))
    page.Contents = Stream(pdf, content)
    for key, value in more.items():
        page["/" + key] = Array(value) if isinstance(value, list) else value
    return page


def _convert(pdf, name, pages, **more):
    source, out = (os.path.join(_TMP, f"{name}{end}.pdf") for end in ("", "_grey"))
    pdf.save(source)
    with pikepdf.open(source) as saved:
        count = len(saved.pages)
    return source, out, _grey_vector(_HAS_GS, source, out, pages, count, null_progress(),
                                     **more)[1]


def _pictures(path):
    with PDFIUM_LOCK:
        document = open_document(path)
        try:
            found = []
            for number in range(len(document)):
                page = document[number]
                found.append(page.render(scale=1).to_pil().convert("RGB"))
                page.close()
            return found
        finally:
            document.close()


def test_a_grey_page_stays_where_it_was_however_it_is_turned():
    if not _HAS_GS:
        return
    cases = [dict(), dict(MediaBox=[30, 20, 330, 270]), dict(Rotate=90), dict(Rotate=180),
             dict(MediaBox=[-20, -30, 280, 240], Rotate=270, CropBox=[10, 20, 220, 230]),
             dict(CropBox=[50, 60, 250, 260], Rotate=90), dict(UserUnit=2, Rotate=270)]
    with pikepdf.new() as pdf:
        for case in cases:
            _page(pdf, TrimBox=[60, 60, 200, 200], **case)
        source, out, message = _convert(pdf, "turned", set(range(len(cases))))
    assert "ACHTUNG" not in message, message
    for case, before, after in zip(cases, _pictures(source), _pictures(out)):
        assert before.size == after.size, case
        assert all(low == high for low, high in
                   (ImageChops.difference(*after.split()[:2]).getextrema(),)), case
        # Red, blue and green become other greys than Pillow's, but at no place
        # may something be drawn that was not there.
        marks = [picture.convert("L").point(lambda v: 255 if v < 215 else 0)
                 for picture in (before, after)]
        apart = ImageChops.difference(*marks).histogram()[255]
        assert apart < .01 * before.width * before.height, (case, apart)
    with pikepdf.open(source) as old, pikepdf.open(out) as new:
        for a, b in zip(old.pages, new.pages):
            for key in ("/MediaBox", "/CropBox", "/TrimBox", "/Rotate", "/UserUnit"):
                assert a.obj.get(key) == b.obj.get(key), key
            assert prints_black_only(b)


def test_links_fields_and_the_print_profile_are_kept():
    if not _HAS_GS:
        return
    with pikepdf.new() as pdf:
        for _ in range(2):
            _page(pdf)
        shared = _look(pdf, b"1 0 0 rg 0 0 40 20 re f")
        for page in pdf.pages:
            page.obj.Annots = Array([
                pdf.make_indirect(Dictionary(
                    Type=Name.Annot, Subtype=Name.Link, Rect=Array([10, 10, 60, 30]),
                    C=Array([1, 0, 0]), A=Dictionary(S=Name.URI, URI=String("https://a.example")))),
                pdf.make_indirect(Dictionary(
                    Type=Name.Annot, Subtype=Name.Stamp, Rect=Array([200, 20, 240, 40]),
                    F=4, AP=Dictionary(N=shared)))])
        field = pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String("name"), V=String("Ada"),
            DA=String("/F 12 Tf 0 0 1 rg"), Rect=Array([60, 250, 160, 270]), F=4,
            MK=Dictionary(BG=Array([1, 1, 0])),
            AP=Dictionary(N=_look(pdf, b"1 1 0 rg 0 0 40 20 re f"))))
        pdf.pages[0].obj.Annots.append(field)
        pdf.Root.AcroForm = Dictionary(Fields=Array([field]), DR=Dictionary(Font=_FONT))
        profile = Stream(pdf, b"a profile")
        pdf.Root.OutputIntents = Array([Dictionary(
            Type=Name.OutputIntent, S=Name.GTS_PDFX, OutputConditionIdentifier=String("FOGRA39"),
            DestOutputProfile=pdf.make_indirect(profile))])
        _source, out, message = _convert(pdf, "kept", {0})
    assert "PDF/X" in message and "Nicht nur Schwarz" not in message, message
    with pikepdf.open(out) as pdf:
        grey, colour = pdf.pages
        link, stamp, name = grey.obj.Annots
        assert str(link.A.URI) == "https://a.example" and len(link.C) == 1
        assert not marks_need_colour(grey) and marks_need_colour(colour)
        assert name.objgen == pdf.Root.AcroForm.Fields[0].objgen and str(name.V) == "Ada"
        assert bytes(name.DA).endswith(b" g") and len(name.MK.BG) == 1
        assert pdf.Root.OutputIntents[0].DestOutputProfile.read_bytes() == b"a profile"
        assert len(colour.obj.Annots) == 2 and len(colour.obj.Annots[0].C) == 3
    first, second = _pictures(out)
    spot = first.getpixel((220, 270))
    assert max(spot) - min(spot) == 0 and spot[0] < 200, spot
    assert second.getpixel((220, 270))[0] > 200 > 60 > second.getpixel((220, 270))[1]


def test_a_stamp_with_a_photo_turns_grey_as_well():
    if not _HAS_GS:
        return
    with pikepdf.new() as pdf:
        page = _page(pdf)
        photo = Stream(pdf, bytes([255, 0, 0, 0, 0, 255]))
        photo.Type, photo.Subtype, photo.ColorSpace = Name.XObject, Name.Image, Name.DeviceRGB
        photo.Width, photo.Height, photo.BitsPerComponent = 2, 1, 8
        page.Annots = Array([pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Stamp, Rect=Array([200, 20, 240, 40]), F=4,
            AP=Dictionary(N=_look(pdf, b"q 40 0 0 20 0 0 cm /I Do Q", Resources=Dictionary(
                XObject=Dictionary(I=pdf.make_indirect(photo)))))))])
        _source, out, message = _convert(pdf, "photostamp", {0})
    assert "Nicht nur Schwarz" not in message, message
    with pikepdf.open(out) as pdf:
        assert not marks_need_colour(pdf.pages[0])


def test_a_red_stamp_on_a_black_page_needs_colour():
    with pikepdf.new() as pdf:
        for content in (b"1 0 0 rg 0 0 40 20 re f", b"0 g 0 0 40 20 re f"):
            page = _page(pdf, b"0 g 20 20 50 50 re f")
            page.Resources = Dictionary()
            page.Annots = Array([pdf.make_indirect(Dictionary(
                Type=Name.Annot, Subtype=Name.Stamp, Rect=Array([200, 20, 240, 40]), F=4,
                AP=Dictionary(N=_look(pdf, content))))])
        path = os.path.join(_TMP, "stamps.pdf")
        pdf.save(path)
    assert _already_grey_pages(path, 2, null_progress()) == {1}


def test_a_signature_is_said_to_be_void():
    with pikepdf.new() as pdf:
        _page(pdf, b"1 0 0 rg 0 0 9 9 re f .1 .1 .1 rg BT /F 12 Tf 20 20 Td (Some text) Tj ET")
        pdf.Root.AcroForm = Dictionary(Fields=Array([pdf.make_indirect(Dictionary(
            FT=Name.Sig, T=String("s"), V=Dictionary(Type=Name.Sig)))]))
        _source, _out, message = _convert(pdf, "signed", set(), text="black")
    assert "Unterschrift" in message, message
