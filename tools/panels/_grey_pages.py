"""
Putting pages that were turned grey back into their document.

The document stays what it is and only the drawing of a page is replaced. The
output used to be put together from single pages instead. That lost the form
fields and what the file says about its colours, so a document with a form was
refused, and one with a link on a grey page too.

The page keeps its boxes and its turn, because links, fields and marks are placed
by them. Ghostscript is given the bare sheet and moves its corner to zero, so the
grey drawing is moved back to where the page expects it.
"""
import logging
import os
import re
import tempfile

import pikepdf
from pikepdf import Array, Dictionary, Name, Stream, String

from tools.ghostscript import gs_base_flags, gs_input_args, plan_chunks
from tools.pure_black import grey_drawing, grey_of, needs_colour

_SIZE_TOLERANCE = 0.2       # points
_COLOUR_WORDS = re.compile(rb"((?:[-+.\d]+\s+){3})rg\b|((?:[-+.\d]+\s+){4})k\b")
# Of the old drawing: the marks for screen readers in it and what was made from it.
_STALE = ("/StructParents", "/Thumb", "/PieceInfo", "/LastModified", "/Tabs")


def _sheet(page):
    left, bottom, right, top = (float(n) for n in page.mediabox)
    return min(left, right), min(bottom, top), max(left, right), max(bottom, top)


def lay_bare(page):
    """Prepare a page for Ghostscript: the whole sheet, not turned, nothing on it.

    Its own way of turning and cropping loses parts of a page that is both. And
    it would draw some comments into the page, which stay with the document here.
    """
    page.obj.MediaBox = Array(_sheet(page))
    page.obj.Rotate = 0
    page.obj.CropBox = page.obj.MediaBox
    for key in ("/Annots", "/UserUnit", "/TrimBox", "/BleedBox", "/ArtBox"):
        if key in page.obj:
            del page.obj[key]


def fits(original, converted):
    """Can the converted page be put back: is it as large as expected?"""
    left, bottom, right, top = _sheet(original)
    return all(abs(a - b) <= _SIZE_TOLERANCE for a, b in
               zip(_sheet(converted), (0, 0, right - left, top - bottom)))


# How much of the ink on a page may be somewhere else afterwards. Of 150 files, those
# with wrong letters had .36 and more and all others .06 at most.
_GARBLED = .2


def garbled(gs_bin, original, places, converted, made, report):
    """Which of the pages `places` of `original` have other letters in `converted`,
    where they are the pages `made`. Both lists ascend; the answer is from `places`.

    For pages with a font that is not in the file. Ghostscript puts in one of its
    own, and with some encodings it writes the wrong letters or none. pdfium replaces
    the font differently anyway, so Ghostscript draws both: it prints the original too.
    """
    from PIL import Image, ImageChops, ImageFilter

    def ink(folder, number):
        with Image.open(os.path.join(folder, f"{number}.png")) as picture:
            return picture.convert("L")

    def lost(dark, light):
        return sum(ImageChops.subtract(light, dark).histogram()[81:])

    found = set()
    with tempfile.TemporaryDirectory() as before, tempfile.TemporaryDirectory() as after:
        shares = plan_chunks(len(places))
        report.run_many(
            [[gs_bin, *gs_base_flags(), "-sDEVICE=pnggray", "-r100",
              "-dTextAlphaBits=4",
              "-sPageList=" + ",".join(str(p + 1) for p in pages[first - 1:last]),
              "-o", os.path.join(folder, f"{first}_%d.png"), *gs_input_args(path)]
             for first, last in shares
             for folder, path, pages in ((before, original, places), (after, converted, made))],
            timeout=900, text=True, errors="replace")
        for number, place in ((f"{first}_{page - first + 1}", places[page - 1])
                              for first, last in shares for page in range(first, last + 1)):
            report.check()
            try:
                one, other = ink(before, number), ink(after, number)
            except OSError:
                continue                # not drawn: the other check has the say
            if one.size != other.size:
                continue
            # Only what has nothing as dark near it in the other picture, so that a
            # line one pixel wider does not count.
            limit = _GARBLED * max(1, *(sum(p.histogram()[:150]) for p in (one, other)))
            if lost(one, other) + lost(other, one) <= limit:
                continue                # the slow filter could only make it less
            near = ImageFilter.MinFilter(3)
            if lost(one, other.filter(near)) + lost(other, one.filter(near)) > limit:
                found.add(place)
    return found


def _brought(document, source, value):
    """A copy in `document` of a part of the PDF `source`."""
    if not value.is_indirect:
        value = source.make_indirect(value)
    return document.copy_foreign(value)


def replace_drawing(document, page, source, converted, *, moved=True):
    """Draw on `page` of `document` what `converted`, a page of `source`, shows.

    `moved` says that it comes from Ghostscript; otherwise it is the same page
    in another copy of the document.
    """
    contents = converted.obj.get("/Contents")
    if isinstance(contents, Array):
        contents = Stream(source, b"\n".join(part.read_bytes() for part in contents))
    elif contents is None:
        contents = Stream(source, b"")
    contents = _brought(document, source, contents)
    resources = _brought(document, source, converted.resources)
    left, bottom, right, top = _sheet(page)
    if moved and (left or bottom):
        # In a form of its own, because patterns are laid out from the corner of
        # what draws them and would not follow a plain change of coordinates.
        contents.Type, contents.Subtype = Name.XObject, Name.Form
        contents.BBox = Array([0, 0, right - left, top - bottom])
        contents.Matrix = Array([1, 0, 0, 1, left, bottom])
        contents.Resources = resources
        resources = Dictionary(XObject=Dictionary(Page=contents))
        contents = Stream(document, b"/Page Do")
    page.obj.Contents, page.obj.Resources = contents, resources
    group = converted.obj.get("/Group")
    if group is not None:
        page.obj.Group = _brought(document, source, group)
    elif "/Group" in page.obj:
        del page.obj["/Group"]
    if moved:
        for key in _STALE:
            if key in page.obj:
                del page.obj[key]


# ── Links, comments and form fields ──────────────────────────────────────────

_PRINTED = 4            # in /F


def _line_width(mark):
    """How wide the line around it is. Word writes links with a colour and no line."""
    style, border = mark.get("/BS"), mark.get("/Border")
    if isinstance(style, Dictionary):
        return float(style.get("/W", 1))
    if isinstance(border, Array) and len(border) > 2:
        return float(border[2])
    return 1


def _has_colour(numbers):
    numbers = [float(n) for n in numbers]
    return any(numbers[:3]) if len(numbers) == 4 else len(set(numbers)) > 1


def _grey_numbers(numbers):
    kind = {3: "rgb", 4: "cmyk"}.get(len(numbers))
    if kind is None:
        return None
    return round(grey_of(kind, tuple(float(n) for n in numbers)), 4)


def _grey_words(text):
    """The colour in a field's text settings: `0 0 1 rg` becomes `0.3 g`."""
    return _COLOUR_WORDS.sub(
        lambda found: b"%g g" % _grey_numbers((found[1] or found[2]).split()), text)


def _text_settings(document, mark):
    """The text settings of a field, which it may have from the one above it. A
    viewer writes the field anew with them."""
    node = mark
    for _ in range(32):
        if "/DA" in node:
            return bytes(node["/DA"])
        node = node.get("/Parent")
        if not isinstance(node, Dictionary):
            break
    form = document.Root.get("/AcroForm")
    inherited = form.get("/DA") if form is not None and mark.get("/Subtype") == Name.Widget else None
    return None if inherited is None else bytes(inherited)


def grey_marks(document, page):
    """Turn what lies on the page grey: comments, stamps, fields. True if done.

    Their looks are copied first. A page that stays in colour may use the same.
    """
    done = True
    for mark in page.obj.get("/Annots") or ():
        if not isinstance(mark, Dictionary):
            continue
        try:
            for owner, keys in ((mark, ("/C", "/IC")), (mark.get("/MK"), ("/BC", "/BG"))):
                for key in keys if owner is not None else ():
                    grey = _grey_numbers(owner[key]) if key in owner else None
                    if grey is not None:
                        owner[key] = Array([grey])
            settings = _text_settings(document, mark)
            if settings is not None:
                grey_settings = _grey_words(settings)
                if grey_settings != settings:
                    mark["/DA"] = String(grey_settings)
            looks = mark.get("/AP")
            if looks is None:
                continue
            with pikepdf.new() as apart:
                copy = apart.copy_foreign(document.make_indirect(Dictionary(looks)))
                for look in _streams(copy):
                    grey_drawing(apart, look)
                    done = done and not needs_colour(look)
                mark["/AP"] = _brought(document, apart, copy)
        except (ValueError, TypeError, KeyError, AttributeError, RuntimeError,
                pikepdf.PdfError):
            logging.warning("grayscale: a mark on the page stays as it is", exc_info=True)
            done = False
    return done


def _streams(looks):
    for look in looks.values():
        if isinstance(look, Stream):
            yield look
        elif isinstance(look, Dictionary):          # one look for each state
            yield from (state for state in look.values() if isinstance(state, Stream))


def marks_need_colour(page):
    """Does something lying on the page print in another ink than black?"""
    for mark in page.obj.get("/Annots") or ():
        if not isinstance(mark, Dictionary):
            continue
        looks = mark.get("/AP")
        if looks is not None:
            if "/N" in looks and any(
                    needs_colour(look) for look in _streams(Dictionary(N=looks["/N"]))):
                return True
        # Without a look of its own the viewer draws it from its colour. It is only
        # printed when it says so: the red boxes around the links of a LaTeX file
        # do not.
        elif int(mark.get("/F", 0)) & _PRINTED and _line_width(mark) and any(
                isinstance(mark.get(key), Array) and len(mark[key]) > 1
                and _has_colour(mark[key]) for key in ("/C", "/IC")):
            return True
    return False


# ── The document as a whole ──────────────────────────────────────────────────

def is_signed(document):
    form = document.Root.get("/AcroForm")
    pending, seen = list(form.get("/Fields") or ()) if form is not None else [], 0
    while pending and seen < 20_000:
        field, seen = pending.pop(), seen + 1
        if isinstance(field, Dictionary):
            if field.get("/FT") == Name.Sig and "/V" in field:
                return True
            pending += list(field.get("/Kids") or ())
    return False


def claims_pdfx(document):
    return "/GTS_PDFXVersion" in document.docinfo or any(
        intent.get("/S") == Name.GTS_PDFX for intent in document.Root.get("/OutputIntents") or ())


def drop_what_is_no_longer_true(document):
    """The marks for screen readers point into drawings that are gone, and the
    claim to follow PDF/A or PDF/X was made for them. The profile that says what
    the remaining colours mean stays."""
    for key in ("/StructTreeRoot", "/MarkInfo", "/Metadata"):
        if key in document.Root:
            del document.Root[key]
    form = document.Root.get("/AcroForm")
    if form is not None and "/XFA" in form:
        # A second copy of the form with colours of its own, which some viewers
        # would show instead of the pages.
        del form["/XFA"]
