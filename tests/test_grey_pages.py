"""Grey pages go back into their document and nothing else in it is lost."""
import os
import shutil
import subprocess
from unittest.mock import patch

import pikepdf
from PIL import ImageChops
from pikepdf import Array, Dictionary, Name, Stream, String

from tools.ghostscript import run_chunked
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


# ── Faults found with the collections of tests/corpus_grey.py ────────────────

def _inks(path):
    """The strongest cyan, magenta, yellow and black on the first page, 0 to 255."""
    done = subprocess.run([_HAS_GS, "-q", "-dSAFER", "-dPrinted", "-r72", "-sDEVICE=pamcmyk32",
                           "-dLastPage=1", "-o", "-", path], capture_output=True, check=True)
    pixels = done.stdout.partition(b"ENDHDR\n")[2]
    return [max(pixels[ink::4]) for ink in range(4)]


def _group(**more):
    return Dictionary(S=Name.Transparency, **more)


def test_a_hidden_layer_stays_hidden():
    if not _HAS_GS:
        return
    with pikepdf.new() as pdf:
        shown, hidden = (pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Same name")))
                         for _ in range(2))
        page = _page(pdf, b"1 0 0 rg /Seen Do /OC /Off BDC 0 0 1 rg 200 200 80 80 re f EMC")
        page.Resources.Properties = Dictionary(Off=hidden)
        page.Resources.XObject = Dictionary(Seen=_look(pdf, b"1 0 0 rg 0 0 40 20 re f", OC=shown))
        pdf.Root.OCProperties = Dictionary(
            OCGs=Array([None, shown, hidden]), D=Dictionary(OFF=Array([hidden]), Order=Array([hidden])))
        source, out, _ = _convert(pdf, "layers", {0})
    after = _pictures(out)[0]
    assert after.getpixel((240, 60)) == (255, 255, 255), "the hidden layer is printed"
    assert after.getpixel((20, 290)) != (255, 255, 255), "the visible layer is gone"
    with pikepdf.open(out) as pdf:
        layers = pdf.Root.OCProperties
        assert len(layers.OCGs) == 3
        used = [layer.objgen for layer in pdf.pages[0].resources.Properties.values()]
        assert layers.D.OFF[0].objgen in used, "the page has a layer the document does not know"


def test_transparent_groups_and_masks_need_black_ink_only():
    """Ghostscript mixed a grey group of its own in all four inks."""
    if not _HAS_GS:
        return
    with pikepdf.new() as pdf:
        page = _page(pdf, b"1 0 0 rg /G Do 1 g q /Soft gs 0 .4 0 rg 100 100 80 80 re f Q")
        mask = _look(pdf, b"1 g 0 0 300 300 re f", BBox=Array([0, 0, 300, 300]),
                     Group=_group(CS=Name.DeviceGray))
        page.Resources.XObject = Dictionary(G=_look(
            pdf, b"0 0 1 rg 0 0 40 20 re f", Group=_group(CS=Name.DeviceCMYK, I=True)))
        page.Resources.ExtGState = Dictionary(Soft=Dictionary(
            SMask=Dictionary(S=Name.Luminosity, G=mask)))
        source, out, _ = _convert(pdf, "groups", {0})
    assert _inks(out)[:3] == [0, 0, 0] and _inks(out)[3]
    assert _pictures(out)[0].getpixel((140, 160))[0] < 200, "what the mask belongs to is gone"


def test_what_a_mask_shows_does_not_vanish():
    """Ghostscript left out the grey of a mask, so that it was drawn in black."""
    if not _HAS_GS:
        return
    from tools.pure_black import blacken
    with pikepdf.new() as pdf:
        whole = Array([0, 0, 300, 300])
        page = _page(pdf, b"/Outer Do")
        states = {f"M{number}": Dictionary(SMask=Dictionary(S=Name.Luminosity, G=_look(
            pdf, b"1 g %d 100 40 80 re f" % (20 + 60 * number), BBox=whole,
            Group=_group(CS=Name.DeviceGray)))) for number in range(4)}
        page.Resources.XObject = Dictionary(Outer=_look(
            pdf, b"0 0 0 0 k 0 0 9 9 re f " + b" ".join(
                b"q /M%d gs 0 .4 0 rg %d 100 40 80 re f Q 0 0 0 0 k 0 0 9 9 re f"
                % (number, 20 + 60 * number) for number in range(4)),
            BBox=whole, Group=_group(), Resources=Dictionary(
                ExtGState=Dictionary({f"/{key}": state for key, state in states.items()}))))
        source, out, _ = _convert(pdf, "masks", {0})
    picture = _pictures(out)[0]
    shades = [picture.getpixel((40 + 60 * number, 160))[0] for number in range(4)]
    assert max(shades) < 200, shades

    # Whatever Ghostscript thinks is set, it has not met these greys before.
    ready = source[:-4] + "_ready.pdf"
    blacken(source, ready)
    with pikepdf.open(ready) as pdf:
        states = pdf.pages[0].Resources.XObject.Outer.Resources.ExtGState
        greys = [state.SMask.G.read_bytes().split()[0] for state in states.values()]
    assert len(set(greys)) == 4 and all(.999 < float(grey) < 1 for grey in greys), greys


def test_a_small_image_with_a_grey_palette_is_no_colour():
    with pikepdf.new() as pdf:
        page = _page(pdf, b"q 9 0 0 9 0 0 cm BI /W 1 /H 1 /BPC 8 /CS /P ID \x01 EI Q")
        page.Resources = Dictionary(ColorSpace=Dictionary(
            P=Array([Name.Indexed, Name.DeviceGray, 1, String(b"\x00\x80")])))
        assert prints_black_only(pdf.pages[0])


def test_tone_curves_for_single_inks_do_not_tint_the_grey():
    if not _HAS_GS:
        return
    with pikepdf.new() as pdf:
        page = _page(pdf, b"/Curves gs 1 0 0 rg 0 0 300 300 re f")
        plain, turned = (pdf.make_indirect(Dictionary(
            FunctionType=2, Domain=[0, 1], C0=[a], C1=[b], N=1)) for a, b in ((0, 1), (1, 0)))
        page.Resources.ExtGState = Dictionary(
            Curves=Dictionary(TR=Array([plain, turned, plain, plain])))
        source, out, _ = _convert(pdf, "curves", {0})
    assert len(set(_pictures(out)[0].getpixel((150, 150)))) == 1
    assert _inks(out)[:3] == [0, 0, 0]


def test_grey_that_still_needs_other_inks_is_converted():
    def already(name, content, annotation=None, **resources):
        with pikepdf.new() as pdf:
            page = _page(pdf, content)
            del page.Resources["/Pattern"]
            for key, value in resources.items():
                page.Resources["/" + key] = value
            if annotation:
                page.Annots = Array([Dictionary(Type=Name.Annot, Rect=[9, 9, 90, 90],
                                                C=[1, 0, 0], **annotation)])
            path = os.path.join(_TMP, name + ".pdf")
            pdf.save(path)
        return _already_grey_pages(path, 1, null_progress()) == {0}

    black = b"0 g 0 0 50 50 re f"
    measured = Dictionary(C=Array([Name.CalGray, Dictionary(WhitePoint=[.95, 1, 1.09])]))
    assert already("plain", black)
    assert not already("calgray", b"/C cs .3 sc 0 0 50 50 re f", ColorSpace=measured)
    assert not already("difference", b"/D gs " + black,
                       ExtGState=Dictionary(D=Dictionary(BM=Name.Difference)))
    # A comment without a look of its own is drawn from its colour, if it is printed.
    assert not already("line", black, dict(Subtype=Name.Polygon, F=4))
    assert already("screen_only", black, dict(Subtype=Name.Link, F=0))
    assert already("word_link", black, dict(Subtype=Name.Link, F=4, Border=[0, 0, 0]))


def test_one_page_that_stops_ghostscript_does_not_stop_the_document():
    """It wrote half a file and reported success."""
    if not _HAS_GS:
        return

    def cut_short(report, build, out, *args, **more):
        results = run_chunked(report, build, out, *args, **more)
        with open(out, "r+b") as file:
            file.truncate(300)
        return results

    with pikepdf.new() as pdf:
        _page(pdf)
        _page(pdf)
        with patch("tools.panels.grayscale.run_chunked", cut_short):
            source, out, _ = _convert(pdf, "stopped", {0, 1})
    for picture in _pictures(out):
        red, green, blue = picture.split()
        assert not ImageChops.difference(red, green).getbbox()
        assert not ImageChops.difference(green, blue).getbbox()


def test_a_page_whose_letters_change_stays_as_it_was():
    """A font that is not in the file, and Ghostscript wrote other letters than it reads."""
    if not _HAS_GS:
        return
    from tools.panels._grey_pages import garbled
    with pikepdf.new() as pdf:
        for text, pen in ((b"Hello", b"0 g"), (b"Hello", b".2 g"), (b"WWWWW", b"0 g"), (b"", b"")):
            _page(pdf, pen + b" 0 0 9 9 re f BT /F 60 Tf 20 100 Td (" + text + b") Tj ET")
        path = os.path.join(_TMP, "letters.pdf")
        pdf.save(path)
    report = null_progress()
    assert garbled(_HAS_GS, path, [0], path, [1], report) == set(), "only the shade differs"
    assert garbled(_HAS_GS, path, [0], path, [2], report) == {0}
    assert garbled(_HAS_GS, path, [0], path, [3], report) == {0}

    with pikepdf.new() as pdf:
        for _ in range(2):
            page = _page(pdf, b"1 0 0 rg BT /F 30 Tf 20 100 Td (Hello) Tj ET")
            page.Resources.Font = Dictionary(F=Dictionary(
                Type=Name.Font, Subtype=Name.TrueType, BaseFont=Name.Arial))
        with patch("tools.panels.grayscale.garbled", return_value={1}):
            _source, out, message = _convert(pdf, "garbled", {0, 1})
    assert "blieben deshalb unverändert farbig: 2" in message, message
    coloured = [len(set(picture.getextrema())) > 1 for picture in _pictures(out)]
    assert coloured == [False, True], coloured
