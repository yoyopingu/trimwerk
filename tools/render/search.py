"""
Finding text on the pages of a document.

A page's letters are read once and kept with their places, so that the next
letter typed into the search field costs no pdfium call. Places are fractions of
the page as it is shown, whatever size it is drawn at.

What does not depend on how a file was made is evened out on both sides: upper
and lower case, ligatures, accents stored as a letter of their own, and spaces.
A line break counts as a space, and a word divided at the end of a line is found
as one word.
"""
from array import array
from collections import OrderedDict
import threading
import unicodedata

from tools.render.document_cache import page_document
from tools.render.region import _revision, shown_box, shown_matrix

# Read pages, oldest first. About 20 bytes for every letter on a page.
_CACHE_BYTES = 48 * 1024 * 1024
_pages: "OrderedDict" = OrderedDict()
_lock = threading.Lock()

# What pdfium gives for the hyphen of a divided word, and the soft hyphen.
_DIVIDED = "\x02\ufffe\xad"


class PageText:
    """The text of one page, made even, and where each of its letters is."""

    __slots__ = ("text", "places", "boxes", "readable", "empty")

    def __init__(self, letters, empty):
        # `letters`: (letter, box as fractions of the page, or None for a break).
        # `places[i]` is the letter that text[i] came from.
        self.boxes = array("f")
        self.places = array("I")
        self.empty = empty          # nothing on it at all, so not a scan either
        self.readable = False
        text = []
        gap = divided = False
        for number, (letter, box) in enumerate(letters):
            self.boxes.extend(box or (0, 0, 0, 0))
            if letter in _DIVIDED:
                divided = True
                continue
            if letter.isspace():
                gap = not divided and bool(text)
                continue
            divided = False
            if not self.readable and letter.isalnum():
                self.readable = True
            if gap:
                text.append(" ")
                self.places.append(number)
                gap = False
            for part in _even(letter):
                text.append(part)
                self.places.append(number)
        self.text = "".join(text)

    def size(self):
        return 200 + len(self.text) * 4 + 4 * len(self.places) + 4 * len(self.boxes)

    def find(self, wanted):
        """The places of `wanted` (see `wanted_text`), as one list of boxes each:
        a box for every line it runs over."""
        found, start = [], 0
        while wanted:
            start = self.text.find(wanted, start)
            if start < 0:
                break
            end = start + len(wanted)
            # "Bar" is not in "Bär", whose dots are a letter of their own here.
            if end < len(self.text) and unicodedata.combining(self.text[end]):
                start += 1
                continue
            found.append(self._lines(self.places[start], self.places[end - 1]))
            start = end
        return found

    def _lines(self, first, last):
        lines = []
        for number in range(first, last + 1):
            x0, y0, x1, y1 = self.boxes[4 * number:4 * number + 4]
            if x1 <= x0 or y1 <= y0:
                continue
            if lines:
                a0, b0, a1, b1 = lines[-1]
                # The same line as long as it lies level with the letter before,
                # or below it where the text runs down the page.
                level = min(b1, y1) - max(b0, y0) > .3 * min(b1 - b0, y1 - y0)
                upright = (min(a1, x1) - max(a0, x0) > .3 * min(a1 - a0, x1 - x0)
                           and y0 < b1 + (y1 - y0) and y1 > b0 - (y1 - y0)
                           and (b1 - b0) > 1.5 * (a1 - a0))
                if level or upright:
                    lines[-1] = min(a0, x0), min(b0, y0), max(a1, x1), max(b1, y1)
                    continue
            lines.append((x0, y0, x1, y1))
        return lines


def _even(text):
    return unicodedata.normalize("NFKD", unicodedata.normalize("NFKD", text).casefold())


def wanted_text(typed):
    """What was typed, in the form pages are searched for it."""
    kept = "".join(letter for letter in typed if letter not in _DIVIDED)
    return " ".join(_even(kept).split())


def page_text(path, index):
    key = _revision(path), index
    with _lock:
        if key in _pages:
            _pages.move_to_end(key)
            return _pages[key]
    page = PageText(*_read(path, index))
    with _lock:
        _pages[key] = page
        spare = sum(kept.size() for kept in _pages.values()) - _CACHE_BYTES
        while spare > 0 and len(_pages) > 1:
            spare -= _pages.popitem(last=False)[1].size()
    return page


def _read(path, index):
    from ctypes import c_double
    from pypdfium2 import raw
    letters = []
    # Not open_page(): a search visits every page, and would push the one on
    # screen out of the small store of loaded pages.
    with page_document(path) as document:
        page = document[index]
        text = None
        try:
            empty = raw.FPDFPage_CountObjects(page) <= 0
            text = page.get_textpage()
            matrix = shown_matrix(page)
            width, height = page.get_size()
            left, right, bottom, top = (c_double() for _ in range(4))
            for number in range(raw.FPDFText_CountChars(text)):
                code = raw.FPDFText_GetUnicode(text, number)
                letter = chr(code) if 0 < code < 0x110000 else "\ufffd"
                if letter.isspace() or not raw.FPDFText_GetCharBox(
                        text, number, left, right, bottom, top):
                    letters.append((letter, None))
                    continue
                x0, y0, x1, y1 = shown_box(matrix, left.value, bottom.value,
                                           right.value, top.value)
                # Beyond the edge: cut away, and not to be found any more.
                if not (0 <= (x0 + x1) / 2 <= width and 0 <= (y0 + y1) / 2 <= height):
                    letters.append((" ", None))
                    continue
                letters.append((letter, (x0 / width, y0 / height, x1 / width, y1 / height)))
        finally:
            if text is not None:
                text.close()
            page.close()
    return letters, empty


def turned(box, rotation):
    """A box on the page after the page manager has turned it clockwise."""
    x0, y0, x1, y1 = box
    return {90: (1 - y1, x0, 1 - y0, x1), 180: (1 - x1, 1 - y1, 1 - x0, 1 - y0),
            270: (y0, 1 - x1, y1, 1 - x0)}.get(rotation % 360, box)


def find_on_page(path, index, rotation, wanted):
    """(places, unreadable): every place of `wanted` on this page as shown, and
    whether there is something on it but no text that can be read."""
    page = page_text(path, index)
    return ([[turned(box, rotation) for box in lines] for lines in page.find(wanted)],
            not page.readable and not page.empty)
