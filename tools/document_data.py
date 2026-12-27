"""
What a PDF knows about itself as a whole, kept when its pages are written anew.

The page manager's view is a new document put together from pages, and append
brings only what hangs on a page. Saving therefore dropped the bookmarks, title
and author, attachments, page numbering and named targets, also when nothing had
been changed. They are copied here from the file the document was opened from,
and whatever points at a page is pointed at its new place.
"""
import logging
import os
from contextlib import closing, suppress

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, DictionaryObject, IndirectObject,
                           NameObject, NumberObject, TextStringObject)

# Entries of the catalog that name no page and can be taken as they are.
_AS_THEY_ARE = ("/Metadata", "/ViewerPreferences", "/PageMode", "/PageLayout",
                "/Lang", "/OutputIntents", "/AF")


# What vouches for the file it stands in (PDF/A, PDF/X, its colours). A tool
# that has changed the pages must not take these along.
_CLAIMS = ("/Metadata", "/OutputIntents", "/AF")


def keep_document_data(writer, written, reader, homes, *, claims=True):
    """Carry `reader`'s document-wide entries into `writer`.

    `homes` says for each page in `written` which page of `reader` it is, or
    None for a page that came from somewhere else.
    """
    # With such a page in it the file is no longer the one that was vouched for.
    claims = claims and all(home is not None for home in homes)
    root = reader.trailer["/Root"].get_object()
    targets = {}                # object number in the source -> written page
    for page, home in zip(written, homes):
        if home is not None and 0 <= home < len(reader.pages):
            targets.setdefault(reader.pages[home].indirect_reference.idnum,
                               page.indirect_reference)
    names = _named_targets(root)
    # A damaged entry costs that entry, never the save.
    for part, keep in (
            ("title and author", lambda: _keep_info(writer, reader)),
            ("catalog", lambda: _keep_entries(writer, root, claims)),
            ("attachments", lambda: _keep_attachments(writer, root)),
            ("page numbering", lambda: _keep_labels(writer, root, homes)),
            ("named targets", lambda: _keep_names(writer, names, targets)),
            ("links", lambda: _keep_links(written, homes, reader, names, targets)),
            ("bookmarks", lambda: write_outline(
                writer, _read_outline(writer, root, names, targets))),
            ("opening view", lambda: _keep_open_action(writer, root, names, targets))):
        try:
            keep()
        except Exception:
            logging.warning("saving: the %s could not be kept", part, exc_info=True)


def carry_over(result, source, homes=None):
    """Give the finished file `result` what `source` knows about itself.

    For tools that put their output together page by page. `homes` is as above
    and follows the pages of `source` where it is left out.
    """
    staged = result + ".document"
    try:
        with PdfReader(source, strict=False) as reader, closing(PdfWriter(clone_from=result)) as writer:
            keep_document_data(writer, writer.pages, reader,
                               range(len(writer.pages)) if homes is None else homes,
                               claims=False)
            with open(staged, "wb") as stream:
                writer.write(stream)
        os.replace(staged, result)      # `result` is itself still a staged file
    except Exception:
        logging.warning("%s: the document data could not be carried over",
                        result, exc_info=True)
        with suppress(OSError):
            os.remove(staged)


def outline_items(writer, reader, written):
    """The bookmarks of `reader`, whose pages are `written`, for write_outline()."""
    try:
        root = reader.trailer["/Root"].get_object()
        targets = {page.indirect_reference.idnum: new.indirect_reference
                   for page, new in zip(reader.pages, written)}
        return _read_outline(writer, root, _named_targets(root), targets)
    except Exception:
        logging.warning("the bookmarks of %s could not be kept", reader, exc_info=True)
        return []


def _object(value):
    return None if value is None else value.get_object()


def _keep_info(writer, reader):
    info = reader.metadata
    if info:
        writer.add_metadata({key: value for key in info
                             if isinstance(value := _object(info[key]), str)})


def _keep_entries(writer, root, claims):
    for key in _AS_THEY_ARE:
        if key in root and (claims or key not in _CLAIMS):
            writer.root_object[NameObject(key)] = root.raw_get(key).clone(writer)


def _names_dictionary(writer):
    names = _object(writer.root_object.get("/Names"))
    if names is None:
        names = DictionaryObject()
        writer.root_object[NameObject("/Names")] = writer._add_object(names)
    return names


def _keep_attachments(writer, root):
    names = _object(root.get("/Names"))
    if names is not None and "/EmbeddedFiles" in names:
        _names_dictionary(writer)[NameObject("/EmbeddedFiles")] = \
            names.raw_get("/EmbeddedFiles").clone(writer)


def _tree(node, key):
    """The pairs of a PDF name tree or number tree."""
    pending, seen = [node], set()
    while pending:
        node = pending.pop(0)
        reference = getattr(node, "indirect_reference", node)
        node = _object(node)
        mark = getattr(reference, "idnum", id(node))
        if node is None or mark in seen:
            continue
        seen.add(mark)
        pairs = _object(node.get(key)) or []
        for i in range(0, len(pairs) - 1, 2):
            yield _object(pairs[i]), pairs[i + 1]
        pending[:0] = list(_object(node.get("/Kids")) or [])


def _named_targets(root):
    found = {}
    old = _object(root.get("/Dests"))        # the form of PDF 1.1
    if old is not None:
        found.update({str(key): old.raw_get(key) for key in old})
    names = _object(root.get("/Names"))
    if names is not None:
        found.update({str(key): value for key, value in _tree(names.get("/Dests"), "/Names")})
    return found


def _destination(value, names, targets, depth=0):
    """`value` as an explicit target on a written page, or None if it is gone."""
    value = _object(value)
    if value is None or depth > 8:
        return None
    if isinstance(value, DictionaryObject):
        return _destination(value.get("/D"), names, targets, depth + 1)
    if isinstance(value, ArrayObject):
        if not value or not isinstance(value[0], IndirectObject):
            return None
        page = targets.get(value[0].idnum)
        return None if page is None else ArrayObject([page, *value[1:]])
    if isinstance(value, bytes):
        value = value.decode("latin-1")
    return _destination(names.get(str(value)), names, targets, depth + 1)


def _points_at_page(holder):
    """What `holder` (a link or a bookmark) leads to inside this document."""
    if "/Dest" in holder:
        return holder["/Dest"]
    action = _object(holder.get("/A"))
    if action is not None and action.get("/S") == "/GoTo":
        return action.get("/D")
    return None


def _keep_names(writer, names, targets):
    pairs = ArrayObject()
    for name in sorted(names):
        target = _destination(names[name], names, targets)
        if target is not None:
            pairs.extend((TextStringObject(name), target))
    if pairs:
        _names_dictionary(writer)[NameObject("/Dests")] = writer._add_object(
            DictionaryObject({NameObject("/Names"): pairs}))


def _keep_links(written, homes, reader, names, targets):
    """Point the links again. append loses the ones that go by a name, and those
    to a page written from another file, such as one whose edge was cut off."""
    def links(page):
        for annotation in _object(page.get("/Annots")) or []:
            annotation = _object(annotation)
            if annotation is not None and annotation.get("/Subtype") == "/Link":
                yield annotation, tuple(float(_object(v)) for v in annotation["/Rect"])

    for page, home in zip(written, homes):
        if home is None or not 0 <= home < len(reader.pages):
            continue
        before = {rect: link for link, rect in links(reader.pages[home])}
        for link, rect in links(page):
            source = before.get(rect)
            value = None if source is None else _points_at_page(source)
            if value is None:
                continue                # a web address, or not one of these
            target = _destination(value, names, targets)
            link.pop("/A", None)
            link.pop("/Dest", None)
            if target is not None:
                link[NameObject("/Dest")] = target


def _read_outline(writer, root, names, targets):
    """The bookmarks as (entry, children, open), pointing at the new pages."""
    outlines = _object(root.get("/Outlines"))
    if outlines is None or "/First" not in outlines:
        return []
    seen = set()

    def read(first):
        items, reference = [], first
        while reference is not None and reference.idnum not in seen:
            seen.add(reference.idnum)
            source = reference.get_object()
            children = read(source.raw_get("/First")) if "/First" in source else []
            item = DictionaryObject({NameObject("/Title"): TextStringObject(source.get("/Title", ""))})
            for key in ("/C", "/F"):
                if key in source:
                    item[NameObject(key)] = source.raw_get(key).clone(writer)
            value = _points_at_page(source)
            if value is not None:
                target = _destination(value, names, targets)
                if target is not None:
                    item[NameObject("/Dest")] = target
            elif "/A" in source:
                item[NameObject("/A")] = source.raw_get("/A").clone(writer)
            # A bookmark to a page that is gone stays only to hold its children.
            if "/Dest" in item or "/A" in item or children:
                items.append((item, children, int(source.get("/Count", 0)) > 0))
            reference = source.raw_get("/Next") if "/Next" in source else None
        return items

    return read(outlines.raw_get("/First"))


def write_outline(writer, items):
    if not items:
        return

    def link(parent, parent_reference, items):
        references = [writer._add_object(item) for item, _, _ in items]
        visible = 0
        for i, (item, children, shown) in enumerate(items):
            item[NameObject("/Parent")] = parent_reference
            if i:
                item[NameObject("/Prev")] = references[i - 1]
            if i + 1 < len(items):
                item[NameObject("/Next")] = references[i + 1]
            below = link(item, references[i], children)
            if children:
                item[NameObject("/Count")] = NumberObject(below if shown else -below)
            visible += 1 + (below if shown else 0)
        if references:
            parent[NameObject("/First")] = references[0]
            parent[NameObject("/Last")] = references[-1]
        return visible

    top = DictionaryObject({NameObject("/Type"): NameObject("/Outlines")})
    reference = writer._add_object(top)
    top[NameObject("/Count")] = NumberObject(link(top, reference, items))
    writer.root_object[NameObject("/Outlines")] = reference


def _keep_open_action(writer, root, names, targets):
    action = _object(root.get("/OpenAction"))
    if isinstance(action, DictionaryObject):
        action = action.get("/D") if action.get("/S") == "/GoTo" else None
    target = _destination(action, names, targets)     # scripts are not carried
    if target is not None:
        writer.root_object[NameObject("/OpenAction")] = target


def _keep_labels(writer, root, homes):
    """Page numbering such as i, ii, 1, 2. Each range keeps its pages, which are
    counted again in their new order, so a removed page leaves no hole."""
    if "/PageLabels" not in root:
        return
    ranges = sorted((int(start), _object(style))
                    for start, style in _tree(root["/PageLabels"], "/Nums"))
    if not ranges:
        return

    def range_of(home):
        return max((i for i, (start, _) in enumerate(ranges) if start <= home), default=0)

    first = next((range_of(home) for home in homes if home is not None), 0)
    counts, numbers, previous = {}, ArrayObject(), None
    current = first
    for position, home in enumerate(homes):
        if home is not None:
            current = range_of(home)    # a page from elsewhere joins its neighbour
        offset = counts.get(current, 0)
        counts[current] = offset + 1
        number = int(ranges[current][1].get("/St", 1)) + offset
        if previous != (current, number - 1):
            style = ranges[current][1]
            entry = DictionaryObject({NameObject(key): style[key] for key in ("/S", "/P")
                                      if key in style})
            if number != 1:
                entry[NameObject("/St")] = NumberObject(number)
            numbers.extend((NumberObject(position), entry))
        previous = (current, number)
    writer.root_object[NameObject("/PageLabels")] = writer._add_object(
        DictionaryObject({NameObject("/Nums"): numbers}))
