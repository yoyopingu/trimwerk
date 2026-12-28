"""
What the greyscale tool finds out about a page before anything is converted.

How much of it is coloured is in `_colour.py`. Here: only the part that is left
after cutting counts, whether a page would be grey if its text were, and which
text could not be read any more in grey.

pdfium is not thread-safe. Whoever hands over a loaded page holds PDFIUM_LOCK.
"""
import logging
import os
import tempfile

from pypdfium2 import raw

from tools.ghostscript import unlink
from tools.jobs import Cancelled
from tools.panels._colour import _colour_histogram, _hist_stats
from tools.pure_black import recolour_text
from tools.render.document_cache import PDFIUM_LOCK, open_document
from tools.render.region import shown_box, shown_matrix

# Text counts as pale when its grey keeps less than this share of the contrast it
# had in colour. Pure cyan on white keeps 30 %, yellow 11 %, red 70 %. Both are
# measured on the same picture, so small letters, which a small picture shows
# washed out, are judged like large ones.
_KEPT_CONTRAST = .3
# Below this contrast, out of 255, the text could hardly be read in colour.
_SEEN = 40
_MOST_OBJECTS = 3000
_LARGE_DRAWING = 20000
# Less colour than this beside the text can be the edges of its letters.
_LITTLE_COLOUR = .015


def _place(matrix, box, scale, size):
    """A box of the page as pixels of its picture, or None if outside of it."""
    left, top, right, bottom = (side * scale for side in shown_box(matrix, *box))
    left, top = max(0, int(left)), max(0, int(top))
    right, bottom = min(size[0], int(right) + 1), min(size[1], int(bottom) + 1)
    return (left, top, right, bottom) if right > left and bottom > top else None


def trimmed(page, picture, scale):
    """The picture of a loaded page without what is cut off.

    Colour bars and registration marks stand outside the trim box. They made a
    black page of a book a colour page.
    """
    place = _place(shown_matrix(page), page.get_trimbox(), scale, picture.size)
    return picture if place is None else picture.crop(place)


def text_places(page, picture, scale):
    """Where the text of a loaded page is in its picture."""
    matrix = shown_matrix(page)
    text = page.get_textpage()
    try:
        places = [_place(matrix, text.get_rect(number), scale, picture.size)
                  for number in range(text.count_rects())]
    finally:
        text.close()
    return [place for place in places if place is not None]


def pale_text(picture, places):
    """How many pieces of text would fade into what is behind them in grey:
    yellow on white, but also red on a green just as dark.

    Measured on the picture, because only that knows what the text stands on.
    """
    grey = picture.convert("L")
    found = 0
    for place in places:
        coloured = max(high - low for low, high in picture.crop(place).getextrema())
        low, high = grey.crop(place).getextrema()
        if coloured >= _SEEN and high - low < _KEPT_CONTRAST * coloured:
            found += 1
    return found


def only_text_may_be_coloured(page, picture, places, scale, thr):
    """Is there next to no colour beside the text of a loaded page?

    Then it is worth looking closer with with_grey_text(). That writes the page
    anew, which takes seconds for a map, so such a drawing is not looked at. What
    stands right behind text is not seen here.
    """
    if not places or raw.FPDFPage_CountObjects(page) > _LARGE_DRAWING:
        return False
    rest = picture.copy()
    for place in places:
        rest.paste((255, 255, 255), place)
    return _hist_stats(_colour_histogram(trimmed(page, rest, scale)), thr)[1] < _LITTLE_COLOUR


def photo_places(page):
    """Where the images on a loaded page are, as fractions of the page as shown.

    For the preview of lighter and darker images. A form that holds an image
    counts as a whole. A page of thousands of lines is a drawing and is left out,
    because asking for every line takes longer than showing the page.
    """
    if raw.FPDFPage_CountObjects(page) > _MOST_OBJECTS:
        return ()
    width, height = page.get_size()
    matrix = shown_matrix(page)
    found = []
    for thing in page.get_objects(max_depth=1):
        if thing.type == raw.FPDF_PAGEOBJ_IMAGE or thing.type == raw.FPDF_PAGEOBJ_FORM and any(
                raw.FPDFPageObj_GetType(raw.FPDFFormObj_GetObject(thing, number))
                == raw.FPDF_PAGEOBJ_IMAGE
                for number in range(min(raw.FPDFFormObj_CountObjects(thing), _MOST_OBJECTS))):
            left, top, right, bottom = shown_box(matrix, *thing.get_bounds())
            found.append((max(0, left / width), max(0, top / height),
                          min(1, right / width), min(1, bottom / height)))
    return tuple(found)


def with_grey_text(src, pages, coloured, scale, report):
    """The document as if all text on `pages` were grey.

    Returns the pages where that changes something, {page: colour histogram} for
    those of them that are `coloured`, and the path of the changed copy, which is
    the caller's from then on. The histograms tell a page that needs colour from
    one where only a heading does; the copy is what the preview shows.
    """
    copy = None
    try:
        fd, copy = tempfile.mkstemp(suffix=".pdf")
        os.close(fd)
        changed, _left = recolour_text(src, copy, pages, "grey", report=report)
        found = {}
        if not changed:
            unlink(copy)
            return frozenset(), found, None
        with PDFIUM_LOCK:
            document = open_document(copy)
        try:
            for number in sorted(set(changed) & set(coloured)):
                report.check()
                with PDFIUM_LOCK:
                    page = document[number]
                    try:
                        picture = page.render(scale=scale).to_pil().convert("RGB")
                        found[number] = _colour_histogram(trimmed(page, picture, scale))
                    finally:
                        page.close()
        finally:
            with PDFIUM_LOCK:
                document.close()
        return frozenset(changed), found, copy
    except Cancelled:
        unlink(copy)
        raise
    except Exception:
        # Only the reason is missing then, not the answer.
        logging.exception("grayscale: could not look at the text alone")
        unlink(copy)
        return frozenset(), {}, None
