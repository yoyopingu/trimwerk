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

from tools.ghostscript import unlink
from tools.jobs import Cancelled
from tools.panels._colour import _colour_histogram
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


def pale_text(page, picture, scale):
    """How many pieces of text on a loaded page would fade into what is behind
    them in grey: yellow on white, but also red on a green just as dark.

    Measured on the picture, because only that knows what the text stands on.
    """
    grey = picture.convert("L")
    matrix = shown_matrix(page)
    text = page.get_textpage()
    found = 0
    try:
        for number in range(text.count_rects()):
            place = _place(matrix, text.get_rect(number), scale, picture.size)
            if place is None:
                continue
            coloured = max(high - low for low, high in picture.crop(place).getextrema())
            low, high = grey.crop(place).getextrema()
            if coloured >= _SEEN and high - low < _KEPT_CONTRAST * coloured:
                found += 1
    finally:
        text.close()
    return found


def with_grey_text(src, pages, scale, report):
    """{page: colour histogram} as if all text on it were grey, for those of
    `pages` that have coloured text.

    It tells a page that needs colour from one where only a heading does.
    """
    copy = None
    try:
        fd, copy = tempfile.mkstemp(suffix=".pdf")
        os.close(fd)
        changed, _left = recolour_text(src, copy, pages, "grey", report=report)
        found = {}
        if not changed:
            return found
        with PDFIUM_LOCK:
            document = open_document(copy)
        try:
            for number in changed:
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
        return found
    except Cancelled:
        raise
    except Exception:
        # Only the reason is missing then, not the answer.
        logging.exception("grayscale: could not look at the text alone")
        return {}
    finally:
        unlink(copy)
