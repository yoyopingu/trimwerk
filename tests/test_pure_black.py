"""Black that stays black when a page is turned grey (tools/pure_black.py)."""
import os
import shutil
from unittest.mock import patch

import pikepdf
import pypdfium2 as pdfium
from pikepdf import Array, Dictionary, Name, Stream, String

from tools import pure_black
from tools.jobs import null_progress
from tools.pdf_function import callable_from
from tools.pure_black import (black_text, blacken, flatten_spots, prints_black_only,
                              recolour_text)
from tests.support import _TMP

_BOX = "0 0 9 9 re f"
_TEXT = "BT /F 12 Tf 20 20 Td (Some text) Tj ET"


def _curve(c0, c1):
    return Dictionary(FunctionType=2, Domain=[0, 1], C0=Array(c0), C1=Array(c1), N=1)


def _ink(name, *cmyk):
    return Array([Name.Separation, Name("/" + name), Name.DeviceCMYK, _curve([0] * 4, cmyk)])


def _file(name, *contents, **resources):
    """A PDF with one page for each content stream, sharing the resources."""
    path = os.path.join(_TMP, name)
    with pikepdf.new() as pdf:
        for kind, table in resources.items():
            for key, value in table.items():
                if callable(value):
                    table[key] = value(pdf)
        shared = Dictionary(
            Font=Dictionary(F=Dictionary(Type=Name.Font, Subtype=Name.Type1,
                                         BaseFont=Name.Helvetica)),
            ColorSpace=Dictionary(Black=_ink("Black", 0, 0, 0, 1), All=_ink("All", 1, 1, 1, 1),
                                  Spot=_ink("PANTONE 032 C", 0, .9, .8, 0),
                                  Process=Name.DeviceCMYK),
            **{kind: Dictionary({f"/{key}": value for key, value in table.items()})
               for kind, table in resources.items()})
        for content in contents:
            pdf.add_blank_page(page_size=(200, 200))
            pdf.pages[-1].obj.Resources = shared
            pdf.pages[-1].obj.Contents = Stream(pdf, content.encode())
        pdf.save(path)
    return path


def _image(pixels, space, bits=8, width=4, height=2, **more):
    def make(pdf):
        image = Stream(pdf, bytes(pixels))
        for key, value in dict(Type=Name.XObject, Subtype=Name.Image, Width=width, Height=height,
                               BitsPerComponent=bits, ColorSpace=space, **more).items():
            image[f"/{key}"] = value
        return image
    return make


def _through(step, source, *more):
    target = source[:-4] + "_out.pdf"
    found = step(source, target, *more)
    return target, found


def _colours(path, page=0):
    """What each thing drawn on the page is drawn in: (operator, colour set last)."""
    drawn, now, saved = [], None, []
    with pikepdf.open(path) as pdf:
        for step in pikepdf.parse_content_stream(pdf.pages[page]):
            name = str(step.operator)
            if name == "q":
                saved.append(now)
            elif name == "Q":
                now = saved.pop()
            elif name in ("g", "rg", "k", "sc", "scn", "cs"):
                now = " ".join([*(str(n) for n in step.operands), name])
            elif name in ("f", "Tj"):
                drawn.append(now)
    return drawn


def _pixel(path, x, y, page=0):
    pdf = pdfium.PdfDocument(path)
    try:
        return pdf[page].render(scale=1).to_pil().convert("RGB").getpixel((x, 200 - y))
    finally:
        pdf.close()


def _ghostscript():
    return shutil.which("gs") or shutil.which("gswin64c")


def _to_grey(source, pages):
    from tools.panels.grayscale import _grey_vector
    return _grey_vector(_ghostscript(), source, source[:-4] + "_grey.pdf", set(range(pages)),
                        pages, null_progress())


def test_black_ink_becomes_the_same_amount_of_grey():
    for colour, box, text in (
            ("0 0 0 1 k", "0 g", "0 g"),
            ("0 0 0 .5 k", "0.5 g", "0.5 g"),
            ("0 0 0 0 k", "1 g", "1 g"),
            ("/Black cs .25 scn", "0.75 g", "0.75 g"),
            ("/All cs 1 scn", "0 g", "0 g"),
            ("/Process cs 0 0 0 .3 sc", "0.7 g", "0.7 g"),
            # Nearly black: the text becomes black, a box keeps its shade.
            (".137 .122 .125 rg", ".137 .122 .125 rg", "0 g"),
            (".75 .68 .67 .9 k", ".75 .68 .67 .9 k", "0 g"),
            ("1 1 1 0 k", "1 1 1 0 k", "0 g"),
            (".1 g", ".1 g", "0 g"),
            ("0 0 0 .9 k", "0.1 g", "0 g"),
            # Not black, for anything.
            (".2 .2 .2 rg", None, None), ("0 0 .15 rg", None, None),
            ("1 .8 .2 .3 k", None, None), ("1 1 1 rg", None, None), ("1 g", None, None),
            ("/Spot cs 1 scn", None, None)):
        source = _file("rule.pdf", f"{colour} {_BOX} {_TEXT}")
        target, _ = _through(blacken, source)
        want = [box, text] if box else _colours(source)
        same = lambda c: [float(p) if p[-1].isdigit() else p for p in c.split()]
        assert list(map(same, _colours(target))) == list(map(same, want)), \
            (colour, _colours(target))


def test_a_colour_after_a_replaced_one_is_still_the_right_one():
    """`scn` uses the space chosen before. A replaced colour changes that space,
    so it has to be chosen again, also behind a q/Q pair."""
    source = _file("spaces.pdf",
                   f"/Process cs 0 0 0 1 scn {_BOX} 0 1 1 0 scn 50 50 40 40 re f "
                   f"0 0 0 .5 scn q 1 0 0 0 scn 100 50 40 40 re f Q 150 50 40 40 re f "
                   f"0 0 1 0 k 50 100 40 40 re f 1 0 0 0 sc 100 100 40 40 re f "
                   f".1 .1 .1 rg {_TEXT} 150 100 40 40 re f")
    target, _ = _through(blacken, source)
    assert _pixel(target, 5, 5) == (0, 0, 0)
    assert abs(_pixel(target, 170, 70)[0] - 128) <= 1
    for x, y in ((70, 70), (120, 70), (70, 120), (120, 120), (170, 120)):
        assert _pixel(target, x, y) == _pixel(source, x, y), (x, y)


def test_a_page_without_black_ink_is_not_touched():
    content = f"1 0 0 rg {_BOX} 0 0 0 rg {_TEXT}"
    target, _ = _through(blacken, _file("untouched.pdf", content))
    with pikepdf.open(target) as pdf:
        assert pdf.pages[0].obj.Contents.read_bytes() == content.encode()


def test_forms_gradients_and_images_are_followed():
    def form(pdf):
        out = Stream(pdf, f"/K cs 1 scn {_BOX}".encode())
        out.Type, out.Subtype, out.BBox = Name.XObject, Name.Form, Array([0, 0, 200, 200])
        out.Resources = Dictionary(ColorSpace=Dictionary(K=_ink("Black", 0, 0, 0, 1)))
        return out

    def gradient(c0, c1):
        return Dictionary(ShadingType=2, ColorSpace=Name.DeviceCMYK, Coords=[0, 0, 200, 0],
                          Function=Dictionary(FunctionType=3, Domain=[0, 1], Bounds=[.5],
                                              Encode=[0, 1, 0, 1],
                                              Functions=[_curve(c0, c1), _curve(c1, c0)]))
    black, mixed = [0, 0, 0, 255] * 4 + [0, 0, 0, 51] * 4, [0, 0, 0, 255] * 7 + [9, 0, 0, 0]
    source = _file(
        "inside.pdf", "/Form Do /Kgrad sh /Cgrad sh /Kimg Do /Mixed Do /Bits Do /Palette Do /Neg Do",
        XObject=dict(Form=form, Kimg=_image(black, Name.DeviceCMYK),
                     Mixed=_image(mixed, Name.DeviceCMYK),
                     Neg=_image([255 - n for n in black], Name.DeviceCMYK,
                                Decode=Array([1, 0] * 4)),
                     Bits=_image([0b10100000] * 2, _ink("Black", 0, 0, 0, 1), bits=1),
                     Palette=_image(b"\0\1" * 4, Array([
                         Name.Indexed, Name.DeviceCMYK, 1, String(bytes(black[12:20]))]))),
        Shading=dict(Kgrad=gradient([0] * 4, [0, 0, 0, 1]), Cgrad=gradient([0] * 4, [1, 0, 0, 0])))
    target, _ = _through(blacken, source)
    with pikepdf.open(target) as pdf:
        drawn, shades = pdf.pages[0].obj.Resources.XObject, pdf.pages[0].obj.Resources.Shading
        assert b"0 g" in drawn.Form.read_bytes()
        assert shades.Kgrad.ColorSpace == Name.DeviceGray
        assert [float(n) for n in shades.Kgrad.Function.Functions[0].C1] == [0]
        assert shades.Cgrad.ColorSpace == Name.DeviceCMYK, "a gradient with cyan lost it"
        for name in ("Kimg", "Neg"):
            assert drawn[f"/{name}"].ColorSpace == Name.DeviceGray
            assert drawn[f"/{name}"].read_bytes() == bytes([0] * 4 + [204] * 4), name
        assert drawn.Mixed.ColorSpace == Name.DeviceCMYK
        assert drawn.Mixed.read_bytes() == bytes(mixed), "an image with cyan was changed"
        assert bytes(drawn.Bits.ColorSpace[3]) == b"\xff\x00"
        assert bytes(drawn.Palette.ColorSpace[3]) == b"\x00\xcc"


def test_small_images_inside_the_content_are_followed():
    """Ghostscript writes small images into the page itself, where they use a
    colour space of the page by its name. It has to stay as long as they do."""
    image = "q 90 0 0 90 {} 0 cm BI /W 2 /H 1 /BPC 8 /CS {} ID {} EI Q "
    source = _file("inline.pdf",
                   image.format(0, "/CMYK /F /AHx", "00000001 0000007F>")
                   + image.format(100, "/CMYK", "\x01\0\0\x01\0\0\0\x01"))
    target, _ = _through(blacken, source)
    assert [_pixel(target, x, 50)[0] for x in (20, 70)] == [254, 128]
    with pikepdf.open(target) as pdf:
        left = [step for step in pikepdf.parse_content_stream(pdf.pages[0])
                if isinstance(step, pikepdf.ContentStreamInlineImage)]
        assert len(left) == 1, "the image with cyan has to stay"
    grey = "[/Separation /{} /DeviceGray << /FunctionType 2 /Domain [0 1] /C0 [1] /C1 [.5] /N 1 >>]"
    source = _file("inline_spot.pdf", image.format(0, "/Used", "\x01\x7f"),
                   image.format(0, "/Used", "\0\0"))
    with pikepdf.open(source, allow_overwriting_input=True) as pdf:
        for page in pdf.pages:
            page.obj.Resources.ColorSpace.Used = pikepdf.Object.parse(grey.format("Spot").encode())
        pdf.save()
    target, found = _through(flatten_spots, source, source)
    assert [list(pages) for pages in found] == [[], []], found
    assert [_pixel(target, x, 50)[0] for x in (20, 70)] == [254, 192]
    assert _pixel(target, 50, 50, 1) == (255, 255, 255)


def test_a_grey_page_has_exact_black_and_no_plates():
    """Ghostscript alone made K 100 % an 87.5 % grey and left spot plates."""
    if not _ghostscript():
        return "SKIP (no ghostscript)"
    pixels = [255, 128, 0, 64] * 2
    source = _file("chart.pdf", *(f"{colour} {_BOX} {_TEXT}" for colour in (
        "0 0 0 1 k", "0 0 0 .5 k", "/Black cs 1 scn", ".137 .122 .125 rg", "/Spot cs 1 scn",
        "1 0 0 rg")), "q 90 0 0 90 0 0 cm /Img Do Q",
        XObject=dict(Img=_image(pixels, _ink("PANTONE 032 C", 0, .9, .8, 0))))
    out, message = _to_grey(source, 7)
    assert "⚠" not in message, message
    with pikepdf.open(out) as pdf:
        assert all(prints_black_only(page) for page in pdf.pages)
        assert not any("Separation" in repr(obj) for obj in pdf.objects), "a plate is still listed"
    levels = [[float(colour.split()[0]) for colour in _colours(out, page)] for page in range(6)]
    assert levels[0] == [0, 0] and levels[2] == [0, 0]
    assert all(abs(level - .5) < .005 for level in levels[1]), levels[1]
    assert levels[3][0] > .1 and levels[3][1] == 0, levels[3]
    assert .4 < levels[4][0] < .6 and .4 < levels[5][0] < .6, levels[4:]
    return f"spot {levels[4][0]}, red {levels[5][0]}"


def test_text_that_faded_and_colour_that_stayed_are_reported():
    """Neither shows in a comparison of pictures, so both are read from the file."""
    before = _file("before.pdf", "0 g " + _TEXT * 4, "0 g " + _TEXT * 4)
    after = _file("after.pdf", ".125 g " + _TEXT * 4, f"0 g {_TEXT * 4} 1 0 0 rg {_BOX}")
    target, (coloured, faded) = _through(flatten_spots, after, before)
    assert (list(coloured), list(faded)) == ([1], [0])
    if not _ghostscript():
        return "SKIP (no ghostscript)"
    with patch("tools.panels.grayscale.flatten_spots",
               side_effect=lambda src, dst, *_: shutil.copyfile(src, dst) and ([1], [0])):
        _, message = _to_grey(before, 2)
    assert "Schwarzer Text auf Seite 1 " in message and "Schwarz auf Seite 2:" in message, message


def test_a_large_file_is_done_by_another_process_with_the_same_result():
    from tools.jobs import Progress

    class Job:
        cancelled = False
    source = _file("large.pdf", f"0 0 0 1 k {_BOX} .1 .1 .1 rg {_TEXT * 3}", f"1 0 0 rg {_BOX}")
    here, _ = _through(blacken, source)
    expected = [_colours(here, page) for page in range(2)]
    there = os.path.join(_TMP, "large_there.pdf")
    with patch.object(pure_black, "_OWN_PROCESS_FROM", 0), \
            patch.object(pure_black, "_work", side_effect=AssertionError("done in this process")):
        blacken(source, there, Progress(Job()))
        assert [_colours(there, page) for page in range(2)] == expected
        found = flatten_spots(there, os.path.join(_TMP, "large_spots.pdf"), there, Progress(Job()))
    assert [list(pages) for pages in found] == [[1], []]


def test_a_page_in_black_ink_alone_needs_no_conversion():
    from tools.panels.grayscale import _already_grey_pages
    pages = {
        f"0 0 0 1 k {_BOX} {_TEXT} 0 0 0 .3 K": True,       # spot colours listed, none used
        f"/Black cs .5 scn {_BOX} .3 g {_BOX}": True,
        f"/Process cs 0 0 0 .5 sc {_BOX} 0 0 0 1 k 0 0 0 .2 sc {_BOX}": True,
        "/Kimg Do": True,
        "/Cimg Do": False,
        f".1 0 0 1 k {_BOX}": False,
        f"0 0 0 rg {_TEXT}": False,         # up to the printer what it mixes it from
        f"/All cs 1 scn {_BOX}": False,     # on every plate
        f"/Spot cs 1 scn {_BOX}": False,
    }
    source = _file("alone.pdf", *pages, XObject=dict(
        Kimg=_image([0, 0, 0, 90] * 8, Name.DeviceCMYK),
        Cimg=_image([1, 0, 0, 90] * 8, Name.DeviceCMYK)))
    with pikepdf.open(source) as pdf:
        assert [prints_black_only(page) for page in pdf.pages] == list(pages.values())
    wanted = {i for i, black in enumerate(pages.values()) if black}
    # The image with colour is declared on every page, and only drawn on one.
    assert _already_grey_pages(source, len(pages), null_progress()) == wanted


def test_text_nobody_sees_does_not_count_as_black_text():
    source = _file("hidden.pdf", _TEXT, "0 0 0 rg " + _TEXT, "3 Tr " + _TEXT, f"1 g {_TEXT}")
    with pikepdf.open(source) as pdf:
        assert [black_text(page) for page in pdf.pages] == [9, 9, 0, 0]


def test_print_to_pdf_in_grey_keeps_black():
    if not _ghostscript():
        return "SKIP (no ghostscript)"
    from tools.printing.spool import build_print_pdf
    from tools.viewer.model import PageModel
    source = _file("print.pdf", f"0 0 0 1 k {_BOX} {_TEXT} /Spot cs 1 scn 50 50 9 9 re f")
    for mode, black in (("mono", True), ("auto", False)):
        target = os.path.join(_TMP, f"printed_{mode}.pdf")
        assert not build_print_pdf(source, PageModel(1), [0], target, color_mode=mode)
        with pikepdf.open(target) as pdf:
            assert prints_black_only(pdf.pages[0]) is black
            assert not black or black_text(pdf.pages[0]) == 9
            assert str(pdf.pdf_version) == "1.7", "the presses need 1.7"


def test_pdf_functions():
    with pikepdf.new() as pdf:
        def program(text, inputs, outputs):
            out = Stream(pdf, text)
            out.FunctionType, out.Domain = 4, Array([0, 1] * inputs)
            out.Range = Array([0, 1] * outputs)
            return callable_from(out)

        table = Stream(pdf, bytes([0, 255, 255, 0]))
        table.FunctionType, table.Domain, table.Range = 0, Array([0, 1] * 2), Array([0, 1])
        table.Size, table.BitsPerSample = Array([2, 2]), 8
        look = callable_from(table)
        assert [look(at) for at in ((0, 0), (1, 0), (0, 1), (1, 1), (.5, .5))] == \
            [(0,), (1,), (1,), (0,), (.5,)]
        table.BitsPerSample, table.Size = 4, Array([4, 2])     # 0 0 f f / f f 0 0
        assert callable_from(table)((1, 0)) == (1,) and callable_from(table)((1, 1)) == (0,)
        row = Dictionary(FunctionType=3, Domain=[0, 1], Bounds=[.5], Encode=[0, 1, 1, 0],
                         Functions=[_curve([0], [1]), _curve([0], [1])])
        assert [callable_from(row)((x,))[0] for x in (0, .25, .5, 1)] == [0, .5, 1, 0]
        assert program(b"{dup 0.5 gt {pop 1} {2 mul} ifelse % note\n 0 exch}",
                       1, 2)((.25,)) == (0, .5)
        assert program(b"{3 1 roll}", 3, 3)((.1, .2, .3)) == (.3, .1, .2)
        assert program(b"{1 index sub 2 copy pop}", 2, 3)((.2, .5)) == (.2, .3, .2)
        for broken in (b"{pop pop}", b"{frobnicate}", b"{0 div}"):
            try:
                program(broken, 1, 1)((.5,))
            except ValueError:
                pass
            else:
                raise AssertionError(f"{broken} was accepted")


# ── Pages that stay in colour ────────────────────────────────────────────────

_RED_BOX = "1 0 0 rg " + _BOX


def _recoloured(name, mode, *contents, overprint=False, **resources):
    source = _file(name, *contents, **resources)
    target = source[:-4] + "_out.pdf"
    return target, recolour_text(source, target, range(len(contents)), mode, overprint)


def _content(path, page=0):
    with pikepdf.open(path) as pdf:
        return b" ".join(pikepdf.unparse_content_stream(
            pikepdf.parse_content_stream(pdf.pages[page])).split())


def test_only_black_text_changes_on_a_colour_page():
    rich, near = ".75 .68 .67 .9 k ", ".1 .1 .1 rg "
    for number, (colour, black) in enumerate((
            (rich, True), ("0 0 0 rg ", True), (near, True), ("/All cs 1 scn ", True),
            ("1 0 0 rg ", False), ("0 0 .3 rg ", False), ("1 1 1 rg ", False),
            (".5 .5 .5 rg ", False), ("/Spot cs 1 scn ", False))):
        out, (changed, left) = _recoloured(f"on_colour{number}.pdf", "black",
                                           _RED_BOX + " " + colour + _BOX + " " + _TEXT)
        content = _content(out)
        assert (changed == [0]) == black, colour
        assert left == []
        assert (b"0 0 0 1 k" in content) == black, colour
        # The box in the very same colour keeps it.
        assert colour.split()[0].encode() in content
        assert content.index(b"re f", content.index(b"re f") + 1) < (
            content.index(b"0 0 0 1 k") if black else len(content))


def test_text_in_black_ink_already_is_no_change():
    for colour in ("0 0 0 1 k ", "0 g ", ".5 g ", "/Black cs 1 scn "):
        for mode in ("black", "lines", "grey"):
            _out, (changed, _left) = _recoloured("black_already.pdf", mode,
                                                 _RED_BOX + " " + colour + _TEXT)
            assert changed == [], (colour, mode)


def test_all_text_turns_grey_and_white_text_stays_white():
    out, (changed, _left) = _recoloured(
        "all_text.pdf", "grey",
        _RED_BOX + " 1 0 0 rg " + _TEXT, _RED_BOX + " 1 1 1 rg " + _TEXT,
        _RED_BOX + " 1 1 0 rg " + _TEXT)
    assert changed == [0, 2]
    assert _content(out).count(b"1 0 0 rg") == 1        # the box
    with pikepdf.open(out) as pdf:
        blacks = [[float(step.operands[3]) for step in pikepdf.parse_content_stream(page, "k")]
                  for page in pdf.pages]
    assert .4 < blacks[0][0] < .6 and blacks[1] == [] and 0 < blacks[2][0] < .15


def test_thin_lines_follow_black_text_only_when_asked():
    draw = _RED_BOX + " 0 0 0 RG 0 0 0 rg "
    cases = {"1 w 0 0 m 50 0 l S": True, "5 w 0 0 m 50 0 l S": False,
             "0 0 50 1 re f": True, "0 0 50 20 re f": False,
             "q 10 0 0 10 0 0 cm 1 w 0 0 m 5 0 l S Q": False,
             "0 0 50 1 re 0 0 50 50 re f": False, "0 0 m 50 0 l 50 1 l f": False}
    for number, (line, thin) in enumerate(cases.items()):
        for mode in ("lines", "black"):
            _out, (changed, _left) = _recoloured(f"line{number}.pdf", mode, draw + line)
            assert (changed == [0]) == (thin and mode == "lines"), (line, mode)


def test_overprint_covers_black_text_and_nothing_else():
    out, (changed, _left) = _recoloured(
        "over.pdf", "black", _RED_BOX + " 0 g " + _TEXT + " " + _BOX + " 1 0 0 rg " + _TEXT,
        overprint=True)
    assert changed == [0]
    with pikepdf.open(out) as pdf:
        page = pdf.pages[0]
        states, state, seen = page.resources.ExtGState, None, []
        for step in pikepdf.parse_content_stream(page, "gs Tj f"):
            if str(step.operator) == "gs":
                state = states[str(step.operands[0])]
            else:
                seen.append((str(step.operator), bool(state is not None and state.op)))
        assert seen == [("f", False), ("Tj", True), ("f", False), ("Tj", False)]
        assert states["/TwOver111"].OPM == 1


def test_rgb_transparency_gets_grey_instead_of_black_ink():
    source = _file("rgb_group.pdf", _RED_BOX + " .1 .1 .1 rg " + _TEXT)
    with pikepdf.open(source, allow_overwriting_input=True) as pdf:
        pdf.pages[0].obj.Group = Dictionary(S=Name.Transparency, CS=Name.DeviceRGB)
        pdf.save(source)
    target = source[:-4] + "_out.pdf"
    assert recolour_text(source, target, [0], "black") == ([0], [])
    assert b" k " not in _content(target) and b"0 g" in _content(target)


def test_a_shared_drawing_counts_on_every_page_and_other_pages_stay():
    def form(pdf):
        made = Stream(pdf, (".1 .1 .1 rg " + _TEXT).encode())
        made.Type, made.Subtype, made.BBox = Name.XObject, Name.Form, Array([0, 0, 200, 200])
        made.Resources = Dictionary(Font=Dictionary(F=Dictionary(
            Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica)))
        return pdf.make_indirect(made)

    source = _file("shared.pdf", *[_RED_BOX + " /Fm Do"] * 3,
                   _RED_BOX + " .1 .1 .1 rg " + _TEXT, XObject=dict(Fm=form))
    target = source[:-4] + "_out.pdf"
    assert recolour_text(source, target, [0, 1], "black") == ([0, 1], [])
    assert _content(target, 3) == _content(source, 3)


def test_text_with_a_pattern_is_reported():
    def pattern(pdf):
        return pdf.make_indirect(Dictionary(PatternType=2, Shading=Dictionary(
            ShadingType=2, ColorSpace=Name.DeviceRGB, Coords=[0, 0, 200, 0],
            Function=_curve([1, 0, 0], [0, 0, 1]))))
    _out, found = _recoloured("pattern_text.pdf", "grey",
                              _RED_BOX + " /Pattern cs /P scn " + _TEXT,
                              Pattern=dict(P=pattern))
    assert found == ([], [0])


def test_a_document_with_grey_and_colour_pages_is_put_together():
    from tools.panels.grayscale import _grey_vector
    if not _ghostscript():
        return
    page = _RED_BOX + " .1 .1 .1 rg " + _TEXT
    source = _file("mixed.pdf", page, page, page)
    out = source[:-4] + "_done.pdf"
    notes = []
    _path, message = _grey_vector(_ghostscript(), source, out, {1}, 3, null_progress(), notes=notes,
                                  text="black")
    assert "1-3" not in message and "1, 3" in message, message
    assert notes == [("1 Seite ist jetzt grau. Auf 2 Farbseiten wurde nur der Text geändert.",
                      ())], notes
    with pikepdf.open(out) as pdf:
        assert [prints_black_only(page) for page in pdf.pages] == [False, True, False]
    assert b"0 0 0 1 k" in _content(out, 0) and b"0 0 0 1 k" in _content(out, 2)
    # Nothing to turn grey at all: only the text, and no Ghostscript.
    _grey_vector("/no/such/program", source, out, set(), 3, null_progress(), text="grey")
    assert b"1 0 0 rg" in _content(out, 1) and b".1 .1 .1 rg" not in _content(out, 1)


def test_photos_get_lighter_or_darker_but_keep_black_and_white():
    import io
    from PIL import Image
    packed = io.BytesIO()
    ramp = Image.new("L", (64, 8))
    ramp.putdata([x * 255 // 63 for _y in range(8) for x in range(64)])
    ramp.save(packed, "JPEG", quality=95)

    def jpeg(pdf):
        image = Stream(pdf, packed.getvalue())
        image.Type, image.Subtype, image.ColorSpace = Name.XObject, Name.Image, Name.DeviceGray
        image.Width, image.Height, image.BitsPerComponent = 64, 8, 8
        image.Filter = Name.DCTDecode
        return image

    source = _file("photo.pdf", "q 9 0 0 9 0 0 cm /J Do /R Do Q", XObject=dict(
        J=jpeg, R=_image([0, 128, 255, 60] * 2, Name.DeviceGray)))
    for photos, lighter in ((.5, True), (-.5, False)):
        target = source[:-4] + "_out.pdf"
        flatten_spots(source, target, source, photos=photos)
        with pikepdf.open(target) as pdf:
            images = pdf.pages[0].resources.XObject
            raw = images["/R"].read_bytes()
            assert raw[0] == 0 and raw[2] == 255 and (raw[1] > 128) == lighter
            assert images["/J"].Filter == Name.DCTDecode
            shown = pikepdf.PdfImage(images["/J"]).as_pil_image()
            assert shown.getpixel((0, 4)) < 8 and shown.getpixel((63, 4)) > 247
            assert (shown.getpixel((32, 4)) > 145) == lighter


# ── What the scan can say about a page ───────────────────────────────────────

def _picture_of(path, look, scale=.4):
    from tools.render.document_cache import PDFIUM_LOCK, open_document
    with PDFIUM_LOCK:
        document = open_document(path)
        page = document[0]
        try:
            return look(page, page.render(scale=scale).to_pil().convert("RGB"), scale)
        finally:
            page.close()
            document.close()


def test_text_that_fades_in_grey_is_found():
    from tools.panels._grey_scan import pale_text, text_places

    def pale_pieces(page, picture, scale):
        return pale_text(picture, text_places(page, picture, scale))

    behind = "0 0 200 200 re f "
    for number, (content, pale) in enumerate((
            ("1 1 0 rg " + _TEXT, True), ("0 0 0 rg " + _TEXT, False),
            ("1 0 0 rg " + _TEXT, False), ("0 .4 0 rg " + _TEXT, False),
            ("0 .1 .3 rg " + behind + "1 1 0 rg " + _TEXT, False),
            ("0 .51 0 rg " + behind + "1 0 0 rg " + _TEXT, True),
            (".97 .97 .97 rg " + _TEXT, False))):
        path = _file(f"pale{number}.pdf", content)
        assert bool(_picture_of(path, pale_pieces)) == pale, content


def test_colour_outside_the_trim_box_is_cut_off():
    from tools.panels._grey_scan import trimmed
    path = _file("trim.pdf", _RED_BOX)
    for turn in (0, 90, 270):
        with pikepdf.open(path, allow_overwriting_input=True) as pdf:
            pdf.pages[0].obj.TrimBox = Array([20, 20, 180, 150])
            pdf.pages[0].obj.Rotate = turn
            pdf.save(path)
        part = _picture_of(path, trimmed, 1)
        assert part.getextrema() == ((255, 255),) * 3, turn
        assert abs(part.width - (160 if not turn else 130)) <= 2


def test_asking_which_text_changes_gives_the_same_pages_as_changing_it():
    path = _file("ask.pdf", "1 0 0 rg " + _TEXT, _RED_BOX, ".1 .1 .1 rg " + _TEXT,
                 "0 g " + _TEXT, _RED_BOX + " 0 0 0 rg " + _TEXT)
    for mode in ("black", "lines", "grey"):
        for overprint in (False, True):
            asked = recolour_text(path, None, range(5), mode, overprint)[0]
            done = recolour_text(path, path + ".done.pdf", range(5), mode, overprint)[0]
            assert asked == done and asked, (mode, overprint, asked, done)


def test_a_page_with_only_a_coloured_heading_is_told_apart():
    from tools.panels._colour import _hist_stats
    from tools.panels._grey_scan import with_grey_text
    path = _file("heading.pdf", "1 0 0 rg " + _TEXT, _RED_BOX + " 1 0 0 rg " + _TEXT,
                 _RED_BOX)
    changed, found, copy = with_grey_text(path, [0, 1, 2], [0, 1], .4, null_progress())
    assert changed == {0, 1} == set(found) and os.path.exists(copy)
    assert _hist_stats(found[0], 20)[0] <= 20 < _hist_stats(found[1], 20)[0]
