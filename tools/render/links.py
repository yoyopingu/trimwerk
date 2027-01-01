"""
The links and bookmarks of a document, as pdfium reads them.

A target is ("page", index, spot) with `spot` in the page's own units or None,
or ("web", address). `wanted` is asked before a document is cached, see
document_cache.Unwanted.
"""
import ctypes
import logging
from urllib.parse import urlsplit

from tools.render.document_cache import open_page, page_document
from tools.render.region import shown_box, shown_matrix

# What a click may hand to the desktop. A file of somebody else decides the
# address, so nothing that starts a program or opens a local file.
_WEB = ("http", "https", "mailto")
_MOST_ENTRIES = 5000


def _target(raw, document, dest, action):
    if action:
        kind = raw.FPDFAction_GetType(action)
        if kind == raw.PDFACTION_URI:
            length = raw.FPDFAction_GetURIPath(document, action, None, 0)
            text = ctypes.create_string_buffer(max(1, length))
            raw.FPDFAction_GetURIPath(document, action, text, length)
            address = text.value.decode("utf-8", "replace").strip()
            try:
                parts = urlsplit(address)
            except ValueError:
                # Malformed IPv6 brackets or NFKC characters in the netloc:
                # one broken URI must not hide the page's other links or the
                # whole bookmark tree.
                return None
            scheme = parts.scheme.lower()
            if scheme not in _WEB:
                return None
            if scheme in ("http", "https") and not parts.netloc:
                return None
            return ("web", address)
        if kind != raw.PDFACTION_GOTO:
            return None             # another file or a program: not followed
        dest = raw.FPDFAction_GetDest(document, action)
    if not dest:
        return None
    index = raw.FPDFDest_GetDestPageIndex(document, dest)
    if index < 0:
        return None
    has = [ctypes.c_int() for _ in range(3)]
    at = [ctypes.c_float() for _ in range(3)]
    spot = None
    if raw.FPDFDest_GetLocationInPage(dest, *has, *at) and has[1].value:
        spot = (at[0].value if has[0].value else 0.0, at[1].value)
    return "page", index, spot


def page_links(path, index, *, wanted=None):
    """[((left, bottom, right, top), target), …] in the units of the page."""
    from pypdfium2 import raw
    found = []
    with page_document(path, wanted=wanted) as document:
        if not 0 <= index < len(document):
            return found
    # The page the renderer has loaded already: parsing it again could take
    # seconds, with pdfium locked.
    with open_page(path, index, wanted=wanted) as page:
        document = page.pdf
        start, link = ctypes.c_int(0), raw.FPDF_LINK()
        while raw.FPDFLink_Enumerate(page, start, link):
            rect = raw.FS_RECTF()
            try:
                if not raw.FPDFLink_GetAnnotRect(link, rect):
                    continue
                target = _target(raw, document, raw.FPDFLink_GetDest(document, link),
                                 raw.FPDFLink_GetAction(link))
            except Exception:
                logging.debug("Skipping unreadable link annotation", exc_info=True)
                continue
            if target is not None:
                found.append(((rect.left, rect.bottom, rect.right, rect.top), target))
    return found


def placed(path, index, boxes, *, wanted=None):
    """`boxes` in the units of a page as fractions of that page as it is shown."""
    with open_page(path, index, wanted=wanted) as page:
        matrix, (width, height) = shown_matrix(page), page.get_size()
    result = []
    for box in boxes:
        x0, y0, x1, y1 = shown_box(matrix, *box)
        result.append((x0 / width, y0 / height, x1 / width, y1 / height))
    return result


def bookmarks(path, *, wanted=None):
    """[(depth, title, target or None, open), …] in the order of the document."""
    from pypdfium2 import raw
    found, seen = [], set()
    with page_document(path, wanted=wanted) as document:
        def walk(parent, depth):
            item = raw.FPDFBookmark_GetFirstChild(document, parent)
            while item and len(found) < _MOST_ENTRIES and depth < 32:
                address = ctypes.addressof(item.contents)
                if address in seen:     # a damaged file can go in a circle
                    return
                seen.add(address)
                # Fetch the sibling before reading this entry so a failure
                # here can never leave `item` unadvanced on the next pass.
                next_item = raw.FPDFBookmark_GetNextSibling(document, item)
                try:
                    length = raw.FPDFBookmark_GetTitle(item, None, 0)
                    text = ctypes.create_string_buffer(max(2, length))
                    raw.FPDFBookmark_GetTitle(item, text, length)
                    title = text.raw[:max(0, length - 2)].decode("utf-16-le", "replace")
                    target = _target(raw, document, raw.FPDFBookmark_GetDest(document, item),
                                     raw.FPDFBookmark_GetAction(item))
                    found.append((depth, " ".join(title.split()), target,
                                  raw.FPDFBookmark_GetCount(item) > 0))
                    walk(item, depth + 1)
                except Exception:
                    logging.debug("Skipping unreadable bookmark entry", exc_info=True)
                item = next_item
        walk(None, 0)
    return found
