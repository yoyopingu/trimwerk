"""Replace a positioned PDF text run and keep the page's other objects.

MuPDF runs in a child process because its Python API does not support threads.
Only the edited content and its resources come back from MuPDF. The view-page
writer supplies the page boxes, annotations and AcroForm used by save and print.
"""
import json
import math
import os
import struct
import sys
import tempfile
import unicodedata
from collections import Counter
from contextlib import closing, contextmanager
from difflib import SequenceMatcher
from html import escape
from itertools import groupby
from pathlib import Path
from uuid import uuid4

import pikepdf
from pypdf import PdfWriter

from tools.fonts import Face, catalog, font_key as _font_key, read_face
from tools.jobs import Progress
from tools.pdf_objects import PageContent, displayed, inverted, multiply
from tools.pagebox import is_quarter_turned, register_content_source, write_view_pages


_UNREADABLE = (pikepdf.PdfError, ValueError, KeyError, IndexError, TypeError, AttributeError)
_sources = None


def run_text_edit(job, source, region=None, replacement=None, expected=None, size=None, formats=None,
                  *, place=None, lift=False, paste=None, objects=()):
    """Run one step of a text edit on a page, in a child process.

    Without a region: list the text fields. `region` is the number of one, or
    a list with their texts in `expected` to lift, move or delete several.
    `lift` takes them off the page and returns what the editor needs to show
    them in place. `place` scales them about an `anchor` and moves them by a
    `shift`, in displayed points, and can give a single one a `width`. `paste`
    adds what an earlier lift wrote. `objects` are the numbers and keys of
    images and drawings to treat along with the fields.
    """
    path, index, rotation = source
    if isinstance(region, int):
        region, expected = [region], [expected]
    with tempfile.TemporaryDirectory(prefix="folio_text_work_") as directory:
        work = Path(directory)
        (work / "request.json").write_text(json.dumps({
            "source": (os.path.abspath(path), index, rotation),
            "region": region, "replacement": replacement,
            "expected": expected, "size": size, "formats": formats,
            "place": place, "lift": lift, "paste": paste, "objects": list(objects),
        }), encoding="utf-8")
        report = Progress(job)
        result = report.run([sys.executable, "-m", "tools.pdf_text", directory],
                            cwd=Path(__file__).resolve().parents[1], timeout=60)
        if result.returncode:
            raise RuntimeError(result.stderr.decode(errors="replace").strip())
        report.check()
        response = json.loads(result.stdout)
        if response["status"] in ("edited", "lifted"):
            # Keep ownership with the result until the GUI accepts the edit.
            pending = tempfile.TemporaryDirectory(prefix="folio_text_pending_")
            for name in response.pop("files"):
                os.replace(work / name, Path(pending.name) / name)
            response["pending"] = pending
        return response


def keep_edited_page(pending, source):
    # A page can be copied to another tab, which can outlive the editing tab.
    global _sources
    if _sources is None:
        _sources = tempfile.TemporaryDirectory(prefix="folio_text_pages_")
    path = os.path.join(_sources.name, f"{uuid4().hex}.pdf")
    os.replace(os.path.join(pending.name, "page.pdf"), path)
    register_content_source(path, *source[:2])
    return path


def _normalized(text):
    # Ligatures and Arabic presentation forms are shaping choices. Put their
    # logical characters in the editor so the next layout can shape them again.
    return "".join(unicodedata.normalize("NFKC", char) if
                   0xFB00 <= ord(char) <= 0xFDFF or 0xFE70 <= ord(char) <= 0xFEFC
                   else char for char in text)


def _spans(fitz, page):
    flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
    return page.get_text("rawdict", flags=flags)["blocks"]


def _union(fitz, boxes):
    result = fitz.Rect()
    for box in boxes:
        result |= fitz.Rect(box)
    return result


def _glyphs(blocks):
    return Counter((char["c"], *(round(value, 2) for value in char["origin"]))
                   for block in blocks for line in block.get("lines", ())
                   for span in line["spans"] for char in span["chars"]
                   if not char["c"].isspace())


def _transform(fitz, direction):
    x, y = direction
    return fitz.Matrix(x, -y, y, x, 0, 0)


def _visible_spans(fitz, page):
    # The extraction API also sees invisible OCR. Correlate with painted
    # glyphs, including stroked and translucent text, before offering a box.
    painted = {}
    for run in page.get_texttrace():
        if run["type"] not in (0, 1) or run["opacity"] <= 0:
            continue
        for _, _, origin, _ in run["chars"]:
            key = _font_key(run["font"]), *(round(value, 2) for value in origin)
            painted[key] = run
    return painted


def _style_key(span):
    return span["font"], span["size"], span["flags"], span["color"], span["opacity"]


def _text_lines(fitz, block, painted):
    for line in block.get("lines", ()):
        if line["wmode"] != 0:
            continue
        matrix = _transform(fitz, line["dir"])
        spans = []
        for span in line["spans"]:
            text = _normalized("".join(char["c"] for char in span["chars"]))
            font = _font_key(span["font"])
            run = next((painted[key] for char in span["chars"]
                        if (key := (font, *(round(v, 2) for v in char["origin"]))) in painted), None)
            if "\ufffd" in text or span.get("alpha", 255) == 0:
                continue
            # Spaces can have their own extracted span, especially in bidi text.
            if run is None and text.strip() and not span.get("char_flags", 0) & 0x18:
                continue
            opacity = run["opacity"] if run else span.get("alpha", 255) / 255
            spans.append({**span, "text": text, "opacity": opacity,
                          "local": fitz.Rect(span["bbox"]) * matrix})
        if any(span["text"].strip() for span in spans):
            yield {"box": _union(fitz, (span["bbox"] for span in spans)),
                   "local": _union(fitz, (span["local"] for span in spans)),
                   "dir": line["dir"], "spans": spans, "matrix": matrix}


def _regions(fitz, page, blocks, skip=(), only=None):
    painted = _visible_spans(fitz, page)
    regions = []
    for block in blocks:
        group = []
        for line in _text_lines(fitz, block, painted):
            if group:
                previous = group[-1]
                before, after = previous["local"], line["local"]
                em = max(span["size"] for span in previous["spans"])
                # MuPDF sometimes puts columns and same-row labels in one
                # block. Only group aligned lines at ordinary leading.
                if (line["dir"] != previous["dir"] or after.y0 < before.y0 + em * .35
                        or after.y0 - before.y1 > em * .9
                        or min(after.x1, before.x1) <= max(after.x0, before.x0)
                        or min(abs(after.x0 - before.x0), abs(after.x1 - before.x1)) > em):
                    regions.append(_region(fitz, group))
                    group = []
            group.append(line)
        if group:
            regions.append(_region(fitz, group))
    _restore_logical_text(fitz, page, regions, skip, only)
    return regions


def _region(fitz, lines):
    runs = []
    for line in lines:
        if runs:
            runs.append(("\n", runs[-1][1]))
        for span in line["spans"]:
            runs.append((span["text"], _style_key(span)))
    return {"text": "".join(text for text, _ in runs), "runs": runs, "lines": lines,
            "matrix": lines[0]["matrix"], "direction": lines[0]["dir"],
            "box": _union(fitz, (line["box"] for line in lines)),
            "local": _union(fitz, (line["local"] for line in lines))}


def _display_box(fitz, page, rotation, box):
    rect = box * page.rotation_matrix
    x0, x1 = rect.x0 / page.rect.width, rect.x1 / page.rect.width
    y0, y1 = rect.y0 / page.rect.height, rect.y1 / page.rect.height
    return ((x0, y0, x1, y1), (1 - y1, x0, 1 - y0, x1),
            (1 - x1, 1 - y1, 1 - x0, 1 - y0), (y0, 1 - x1, y1, 1 - x0))[rotation // 90 % 4]


def _turned(point, rotation):
    """A point given as fractions of the page, on the page as displayed."""
    x, y = point
    return ((x, y), (1 - y, x), (1 - x, 1 - y), (y, 1 - x))[rotation // 90 % 4]


def _shown_size(page, rotation):
    size = page.rect.width, page.rect.height
    return size[::-1] if is_quarter_turned(rotation) else size


def _shown(page, rotation, point):
    """A point of the unrotated page, in points on the page as displayed."""
    x, y = _turned((point[0] / page.rect.width, point[1] / page.rect.height), rotation)
    width, height = _shown_size(page, rotation)
    return x * width, y * height


def _shown_frame(fitz, page, rotation, region, local):
    """Where a rectangle along the text starts on the displayed page, and its turn."""
    back = ~region["matrix"]
    x0, y0 = _shown(page, rotation, fitz.Point(local.x0, local.y0) * back)
    x1, y1 = _shown(page, rotation, fitz.Point(local.x0 + 100, local.y0) * back)
    return {"origin": (x0, y0), "angle": math.degrees(math.atan2(y1 - y0, x1 - x0)),
            "width": local.width, "height": local.height}


def _describe(fitz, page, rotation, path, index=0):
    objects = _describe_objects(fitz, page, rotation, path, index)
    page, _, regions = _scan(fitz, page)
    faces, _ = catalog()
    families = {key[0] for key in faces}
    families.update(_family(style[0]) for region in regions for _, style in region["runs"])
    return {"status": "ready", "families": sorted(families, key=str.casefold),
            "page": _shown_size(page, rotation), "objects": objects, "regions": [
        {"text": region["text"], "box": _display_box(fitz, page, rotation, region["box"]),
         "lines": [_display_box(fitz, page, rotation, line["box"]) for line in region["lines"]],
         "runs": [(text, _family(style[0]), bool(style[2] & 16), bool(style[2] & 2))
                  for text, style in region["runs"]],
         "details": [(style[1], style[3]) for _, style in region["runs"]],
         "font": region["runs"][0][1][0], "size": region["runs"][0][1][1],
         "id": region.get("id"),
         "frame": _shown_frame(fitz, page, rotation, region, region["local"])}
        for region in regions]}


def _describe_objects(fitz, page, rotation, path, index):
    """The images and drawings, or none if the page's code makes no sense."""
    try:
        with pikepdf.open(path) as pdf:
            elements = PageContent(pdf, pdf.pages[index]).elements
    except _UNREADABLE:
        return []
    return [{"key": element["key"], "id": element["id"],
             "box": _display_box(fitz, page, rotation,
                                 fitz.Rect(element["box"]) * page.transformation_matrix)}
            for element in elements]


def _edit_objects(fitz, work, snapshot, rotation, request):
    """Take the chosen objects off the page, or move them.

    Returns (changed page, their new ids, clips of the copies in objects.pdf),
    or None if the page has changed since they were chosen.
    """
    with fitz.open(snapshot) as doc:
        page = doc[0]
        page.set_rotation(0)
        to_page = tuple(page.transformation_matrix)
        size, limits = (page.rect.width, page.rect.height), page.rect
    changed = work / "objects-changed.pdf"
    numbers = [number for number, _ in request["objects"]]
    idents, clips = [uuid4().hex for _ in numbers], []
    with pikepdf.open(snapshot) as pdf:
        content = PageContent(pdf, pdf.pages[0])
        elements = content.elements
        if any(not 0 <= number < len(elements) or elements[number]["key"] != key
               for number, key in request["objects"]):
            return None
        if request["lift"]:
            with pikepdf.new() as alone:
                for number, copy in zip(numbers, content.alone(numbers)):
                    alone.pages.append(copy)
                    box = fitz.Rect(elements[number]["box"]) * fitz.Matrix(*to_page)
                    clips.append((box + (-1, -1, 1, 1)) & limits)
                alone.save(work / "objects.pdf")
        place, matrix = request["place"], None
        if place and not request["lift"]:
            shown = displayed(size, rotation, to_page)
            matrix = multiply(multiply(shown, _place_matrix(place)), inverted(shown))
        content.change(numbers, matrix, idents)
        pdf.save(changed)
    return changed, idents, clips


def _placed_fields(page):
    """The text fields this editor wrote, as {id: (xref, resource name)}.

    Each is a form of its own, so it stays one field however close it is put
    to other text, and can be taken away again without touching that text.
    """
    fields = {}
    for xref, name, parent, _ in page.get_xobjects():
        if not parent:
            kind, ident = page.parent.xref_get_key(xref, "FolioField")
            if kind == "string":
                fields[ident] = xref, name
    return fields


def _set_contents(page, data):
    doc = page.parent
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, data)
    doc.xref_set_key(page.xref, "Contents", f"{xref} 0 R")
    return doc.reload_page(page)


def _show_only(page, name):
    return _set_contents(page, f"q /{name} Do Q".encode("latin-1"))


@contextmanager
def _hidden(doc, fields):
    """Blank placed fields for a while, leaving the page's own content."""
    streams = {xref: doc.xref_stream(xref) for xref, _ in fields.values()}
    try:
        for xref in streams:
            doc.update_stream(xref, b" ")
        yield
    finally:
        for xref, stream in streams.items():
            doc.update_stream(xref, stream)


def _scan(fitz, page):
    """The page (reloaded), all its text, and the fields it can be edited in."""
    doc = page.parent
    blocks = _spans(fitz, page)
    fields = _placed_fields(page)
    if fields:
        found = []
        with _hidden(doc, fields):
            page = doc.reload_page(page)
            own = _spans(fitz, page)
            regions = _regions(fitz, page, own, skip=[xref for xref, _ in fields.values()])
        found.append(own)
        contents = doc.xref_get_key(page.xref, "Contents")[1]
        for ident, (xref, name) in fields.items():
            page = _show_only(page, name)
            inside = _spans(fitz, page)
            found.append(inside)
            parts = _regions(fitz, page, inside, only=xref)
            if len({part["direction"] for part in parts}) > 1:
                break
            if parts:
                region = (parts[0] if len(parts) == 1 else
                          _region(fitz, [line for part in parts for line in part["lines"]]))
                regions.append({**region, "id": ident, "form": xref, "name": name})
        doc.xref_set_key(page.xref, "Contents", contents)
        page = doc.reload_page(page)
        # Another program can have rearranged the page around the forms. They
        # are then ordinary text again.
        if sum((_glyphs(part) for part in found), Counter()) == _glyphs(blocks):
            return page, blocks, regions
    return page, blocks, _regions(fitz, page, blocks)


def _restore_logical_text(fitz, page, regions, skip=(), only=None):
    # A tagged Story form can map several logical characters to one glyph.
    # MuPDF's geometry is useful in that case, but its extraction can repeat
    # part of the cluster. Recover the exact edit from that form's PDF text.
    forms = {xref: (parent, bounds) for xref, _, parent, bounds in page.get_xobjects()}
    doc = page.parent
    for form in forms:
        kind, text = doc.xref_get_key(form, "FolioLogicalText")
        if kind != "string":
            continue
        top = form
        for _ in range(32):
            parent, bounds = forms[top]
            if not parent:
                if top in skip or only not in (None, top):
                    break
                box = fitz.Rect(bounds) * page.transformation_matrix
                matches = [region for region in regions if box.contains(region["box"])]
                if len(matches) == 1:
                    region = matches[0]
                    region["text"] = text
                    region["runs"] = [(text, region["runs"][0][1])]
                    region["logical_form"] = form
                break
            if parent not in forms:
                break
            top = parent


def _without_annotations(page):
    doc = page.parent
    doc.xref_set_key(page.xref, "Annots", "null")
    return doc.reload_page(page)


def _style_replacement(region, replacement):
    text = region["text"]
    styles = [style for run, style in region["runs"] for _ in run]
    chunks = []
    for tag, start, end, a, b in SequenceMatcher(None, text, replacement).get_opcodes():
        if tag == "equal":
            chunks.extend(zip(replacement[a:b], styles[start:end]))
        elif tag in ("replace", "insert"):
            style = styles[min(start, len(styles) - 1)]
            chunks.extend((char, style) for char in replacement[a:b])
    return [("".join(char for char, _ in chunk), style)
            for style, chunk in groupby(chunks, key=lambda pair: pair[1])]


def _embeddable_font(data):
    # This editor subsets its replacement fonts. Do not copy installed fonts
    # whose OpenType flags prohibit embedding or subsetting.
    if data[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true") or len(data) < 12:
        return False
    count = struct.unpack_from(">H", data, 4)[0]
    if 12 + count * 16 > len(data):
        return False
    for tag, _, offset, length in struct.iter_unpack(">4sIII", data[12:12 + count * 16]):
        if tag == b"OS/2":
            return (length >= 10 and offset + 10 <= len(data)
                    and not struct.unpack_from(">H", data, offset + 8)[0] & 0x0302)
    return True


def _family(name):
    _, names = catalog()
    if match := names.get(_font_key(name)):
        return match[0]
    base = name.split("+", 1)[-1]
    # Story embeds the standard PDF families under their Nimbus names.
    if base == "Times-Roman":
        return "Times"
    for suffix in ("Bold Italic", "Bold Ital", "Bold Oblique", "BoldItalic", "BoldOblique",
                   "Regular", "Bold", "Italic", "Oblique"):
        if base.endswith(("-" + suffix, " " + suffix)):
            base = base[:-len(suffix) - 1]
            break
    return {"Nimbus Sans": "Helvetica", "Nimbus Roman": "Times",
            "Nimbus Mono PS": "Courier"}.get(base, base)


def _formatted_runs(region, formats):
    for text, index, family, bold, italic, *details in formats:
        name, size, flags, color, opacity = region["runs"][index][1]
        if details:
            size, color = details
        new_flags = (flags & ~18) | (16 if bold else 0) | (2 if italic else 0)
        if new_flags != flags or family != _family(name):
            # A requested face must never reuse the old embedded font merely
            # because it has the right glyphs.
            name = (family, bold, italic)
        yield text, (name, size, new_flags, color, opacity)


def _matching_font(fitz, page, name, xref, required):
    def usable(data, ext):
        if not data or not (ext == "cff" or _embeddable_font(data)):
            return False
        try:
            font = fitz.Font(fontbuffer=data)
            return all(font.has_glyph(char) for char in required)
        except (ValueError, RuntimeError):
            return False

    if xref:
        _, ext, _, data = page.parent.extract_font(xref)
        if usable(data, ext):
            return data, ext
    _, names = catalog()
    match = names.get(_font_key(name))
    data, ext = read_face(match[1]) if match else (b"", "")
    return (data, ext) if usable(data, ext) else (b"", "")


def _selected_face(fitz, page, fonts, regions, key, required):
    faces, _ = catalog()
    face = faces.get(key)
    if isinstance(face, Face):
        data, ext = read_face(face)
        if _embeddable_font(data):
            return data, ext
    elif face:
        return fitz.Font(face).buffer, "cff"
    # A document can supply its own bold or italic sibling even when that
    # family is absent on this computer. Subsets must cover the entire run.
    for region in regions:
        for _, (name, _, flags, _, _) in region["runs"]:
            if (_family(name), bool(flags & 16), bool(flags & 2)) == key:
                xref = fonts.get(_font_key(name))
                data, ext = _matching_font(fitz, page, name, xref, required)
                if data:
                    return data, ext
    return b"", ""


def _css_text(fitz, page, regions, styled, scale):
    archive = fitz.Archive()
    fonts = {_font_key(entry[3]): entry[0] for entry in page.get_fonts()}
    css = ["body, div { margin:0; padding:0; white-space:pre-wrap; }"]
    html = []
    families = {}
    for text, style in styled:
        name, size, flags, color, _opacity = style
        if style not in families:
            families[style] = ("monospace" if flags & 8 else "serif" if flags & 4 else "sans-serif")
            required = {ord(char) for run, key in styled if key == style for char in run
                        if not char.isspace() and unicodedata.category(char) != "Cf"}
            if isinstance(name, tuple):
                data, ext = _selected_face(fitz, page, fonts, regions, name, required)
                if not data:
                    return None
            else:
                xref = fonts.get(_font_key(name))
                data, ext = _matching_font(fitz, page, name, xref, required)
                # CSS serif can resolve to Charis when the source was Times.
                # Preserve the standard PDF family on unrelated style edits.
                if not data and _family(name) in ("Times", "Courier", "Helvetica"):
                    key = (_family(name), bool(flags & 16), bool(flags & 2))
                    data, ext = _selected_face(fitz, page, fonts, regions, key, required)
            if data:
                family = f"copyfont{len(families)}"
                filename = f"{family}.{ext}"
                archive.add((data, filename))
                css.append(f"@font-face {{font-family:{family};src:url({filename});"
                           f"font-style:{'italic' if flags & 2 else 'normal'};"
                           f"font-weight:{'bold' if flags & 16 else 'normal'};}}")
                families[style] = family
        weight = "bold" if flags & 16 else "normal"
        slant = "italic" if flags & 2 else "normal"
        face = families[style]
        # Indicate formatting in markup, escaping all user-supplied content.
        fragment = escape(text).replace("\n", "<br>").replace("\t", "    ")
        html.append(f'<span style="font-family:{face};font-size:{size * scale}pt;'
                    f'font-weight:{weight};font-style:{slant};color:#{color:06x}">{fragment}</span>')
    return "<div dir=\"auto\">" + "".join(html) + "</div>", " ".join(css), archive


def _reading_direction(text):
    for char in text:
        direction = unicodedata.bidirectional(char)
        if direction in ("L", "R", "AL"):
            return direction in ("R", "AL")
    return False


def _layout_area(fitz, page, region, regions, obstacles):
    matrix = region["matrix"]
    box = region["local"]
    visible = (page.rect * page.derotation_matrix) * matrix
    font_size = region["runs"][0][1][1]
    widest = max(line["local"].width for line in region["lines"])
    # A paragraph reflows within its column. A standalone line can grow into
    # free space. Neighbours on either side constrain that expansion.
    left = box.x0
    right = visible.x1 if len(region["lines"]) == 1 else box.x1 + max(2, widest * .025)
    bottom = visible.y1
    right_to_left = _reading_direction(region["text"])
    if right_to_left:
        left = visible.x0 if len(region["lines"]) == 1 else max(visible.x0, box.x0 - 2)
        right = box.x1
    neighbours = [other["box"] * matrix for other in regions if other is not region]
    neighbours.extend(bounds * matrix for bounds in obstacles if not bounds.intersects(region["box"]))
    for rect in neighbours:
        if min(rect.y1, box.y1) > max(rect.y0, box.y0):
            if rect.x0 >= box.x1 - .1:
                right = min(right, max(box.x1, rect.x0 - font_size * .25))
            if rect.x1 <= box.x0 + .1:
                left = max(left, min(box.x0, rect.x1 + font_size * .25))
    for rect in neighbours:
        if rect.y0 >= box.y1 - .1 and min(rect.x1, right) > max(rect.x0, left):
            bottom = min(bottom, max(box.y1, rect.y0 - font_size * .12))
    return fitz.Rect(left, box.y0, right, bottom)


def _line_spacing(fitz, region):
    if len(region["lines"]) < 2:
        return 1.15
    first, second = (fitz.Point(line["spans"][0]["origin"]) * region["matrix"]
                     for line in region["lines"][:2])
    return max(.9, min(2, (second.y - first.y) / region["lines"][0]["spans"][0]["size"]))


def _page_vector(fitz, rotation, vector):
    """A distance on the displayed page, on the unrotated page."""
    x, y = vector
    return fitz.Point(*((x, y), (y, -x), (-x, -y), (-y, x))[rotation // 90 % 4])


def _replacement_art(fitz, page, region, regions, replacement, art, obstacles, size, formats,
                     move=None, width=None, scale=1.):
    if not replacement.strip():
        return None, "edited"
    area = _layout_area(fitz, page, region, regions, obstacles)
    spans = region["lines"][0]["spans"]
    first = spans[0]
    origin = fitz.Point(first["origin"]) * region["matrix"]
    placed_by_hand = move is not None
    if placed_by_hand:
        # The operator chose the place, so only the page itself limits it.
        delta = move * region["matrix"]
        origin.y = area.y0 + (origin.y - area.y0) * scale
        origin += delta
        left, top = area.x0 + delta.x, area.y0 + delta.y
        extent = (page.rect * page.derotation_matrix) * region["matrix"]
        area = fitz.Rect(left, top, left + (width or area.width), max(extent.y1, top + 1))
    styled = (list(_formatted_runs(region, formats)) if formats is not None
              else _style_replacement(region, replacement))
    # Story applies opacity to the whole insertion, not individual spans.
    # Replacing mixed-opacity text would silently change its appearance.
    opacities = {style[4] for text, style in styled if text.strip()}
    if len(opacities) > 1:
        return None, "unsupported"
    em = size or styled[0][1][1]
    font_scale = size / first["size"] if size else 1.
    if area.width <= 1 or area.height <= 1:
        return None, "too-long"
    # Pad the scratch sheet so descenders, swashes and marks can be measured
    # before the output is placed at the original baseline.
    padding = max(em * 2, 10)
    scratch = art.new_page(width=area.width + padding * 2, height=area.height + padding * 2)
    markup = _css_text(fitz, page, regions, styled, font_scale)
    if markup is None:
        return None, "face"
    html, css, archive = markup
    leading = _line_spacing(fitz, region)
    align = "right" if _reading_direction(region["text"]) else "left"
    css += f" body {{line-height:{leading};font-size:{em}pt;}} div {{text-align:{align};}}"
    spare, _ = scratch.insert_htmlbox(
        (padding, padding, padding + area.width, padding + area.height),
        html, css=css, archive=archive, scale_low=1, opacity=opacities.pop())
    if spare < 0:
        return None, "too-long"
    traces = scratch.get_texttrace()
    if not traces or any(gid == 0 for run in traces for _, gid, _, _ in run["chars"]):
        return None, "characters"
    glyph_box = _union(fitz, (run["bbox"] for run in traces))
    baseline = traces[0]["chars"][0][2][1]
    left = area.x0 - padding
    was_rtl = _reading_direction(region["text"])
    if was_rtl != _reading_direction(replacement):
        # A change of writing direction changes shaping and alignment in
        # Story. Keep the original box's anchored edge on the page.
        left = area.x1 - glyph_box.x1 if was_rtl else area.x0 - glyph_box.x0
    offset = fitz.Point(left, origin.y - baseline)
    placed = glyph_box + (offset.x, offset.y, offset.x, offset.y)
    on_page = placed * ~region["matrix"]
    visible = page.rect * page.derotation_matrix
    if not (visible + (-.6, -.6, .6, .6)).contains(on_page):
        return None, "too-long"
    # Rendering lines can have different vertical font metrics. Refuse actual
    # overlap with neighbouring text after shaping, before removing anything.
    for other in () if placed_by_hand else regions:
        if other is not region:
            for line in other["lines"]:
                neighbour = line["box"] * region["matrix"]
                # A field that was put on top of other text stays editable.
                touching = region["local"] & neighbour
                if touching.width > .6 and touching.height > .6:
                    continue
                overlap = placed & neighbour
                if overlap.width > .6 and overlap.height > .6:
                    return None, "too-long"
    bleed = max(2, em * .3)
    clip = (glyph_box + (-bleed, -bleed, bleed, bleed)) & scratch.rect
    destination = (clip + (offset.x, offset.y, offset.x, offset.y)) * ~region["matrix"]
    angle = -math.degrees(math.atan2(region["direction"][1], region["direction"][0]))
    _mark_shaped_text(scratch, replacement)
    return (destination, angle, clip), "edited"


def _mark_shaped_text(scratch, text):
    collapsed = "".join(text.split())
    extracted = "".join(_normalized(scratch.get_text()).split())
    if extracted == collapsed:
        return
    # HarfBuzz can map a cluster onto glyph IDs without Unicode assignments.
    # Put the logical text on the innermost Story form so readers can copy it.
    children = [xref for xref, _, invoker, _ in scratch.get_xobjects() if invoker]
    if len(children) == 1:
        (xref,) = children
        doc = scratch.parent
        actual = text.encode("utf-16-be").hex().encode("ascii")
        stream = doc.xref_stream(xref)
        doc.update_stream(xref, b"/Span << /ActualText <FEFF" + actual + b"> >> BDC\n"
                          + stream + b"\nEMC")
        doc.xref_set_key(xref, "FolioLogicalText", "<FEFF" + actual.decode("ascii") + ">")


def _remove_regions(fitz, page, chosen, blocks):
    removed = [{"lines": region["lines"]} for region in chosen]
    expected = _glyphs(blocks) - _glyphs(removed)
    doc = page.parent
    for region in chosen:
        if "form" in region:
            doc.update_stream(region["form"], b" ")
            # The text itself sits in a form further in. Leave no way to it.
            doc.xref_set_key(region["form"], "Resources", "<<>>")
            doc.xref_set_key(region["form"], "FolioField", "null")
        elif "logical_form" in region:
            # This form contains only replacement text we wrote. Clearing it
            # also clears cluster glyphs that do not have individual text boxes.
            art = [entry for entry in page.get_bboxlog() if not entry[0].endswith("-text")]
            doc.update_stream(region["logical_form"], b"")
            page = doc.reload_page(page)
            if [entry for entry in page.get_bboxlog() if not entry[0].endswith("-text")] != art:
                return None
    page = doc.reload_page(page)
    plain = [region for region in chosen if "form" not in region and "logical_form" not in region]
    if plain:
        # Redaction works by place and would also take glyphs of a placed field
        # lying over this text. Put those fields back as they were afterwards.
        fields = _placed_fields(page)
        with _hidden(doc, fields):
            page = doc.reload_page(page)
            _keep_text(fitz, page, _spans(fitz, page), plain, inverse=True)
            for ident, (_, name) in _placed_fields(page).items():
                doc.xref_set_key(page.xref, f"Resources/XObject/{name}", f"{fields[ident][0]} 0 R")
        page = doc.reload_page(page)
    return page if _glyphs(_spans(fitz, page)) == expected else None


def _band(fitz, box):
    # A thin band through each glyph is enough. Tall character boxes
    # can overlap text on adjacent baselines, even on a clean page. Its ends
    # stay where they are: shortened, it would miss a narrow first or last letter.
    return fitz.Rect(box.x0, box.y0 + box.height * .35, box.x1, box.y1 - box.height * .35)


def _keep_text(fitz, page, blocks, regions, inverse=False):
    """Remove all text but that of `regions`, or with `inverse` only theirs."""
    ours = _glyphs([{"lines": region["lines"]} for region in regions])
    kept, bands, single = [], [], []
    for block in blocks:
        for line in block.get("lines", ()):
            sides = {True: [], False: []}
            for span in line["spans"]:
                for char in span["chars"]:
                    if not char["c"].isspace() and not fitz.Rect(char["bbox"]).is_empty:
                        key = char["c"], *(round(value, 2) for value in char["origin"])
                        sides[(key in ours) == inverse].append(char["bbox"])
            going, staying = sides[True], sides[False]
            if staying:
                kept.append(_union(fitz, staying))
            if going and not staying and 0 in (round(v, 6) for v in line["dir"]):
                box = _union(fitz, going)
                if abs(line["dir"][0]) < .5:        # upright band for sideways text
                    turned = _band(fitz, fitz.Rect(box.y0, box.x0, box.y1, box.x1))
                    band = fitz.Rect(turned.y0, turned.x0, turned.y1, turned.x1)
                else:
                    band = _band(fitz, box)
                bands.append((band, going))
            else:
                single.extend(going)
    # MuPDF compares every glyph with every area, so one area per glyph takes
    # many seconds on a full page. Take whole lines, and join them as long as
    # nothing that stays is in between.
    areas = []
    for band, boxes in bands:
        if any(band.intersects(box) for box in kept):
            single.extend(boxes)
            continue
        joined = areas[-1] | band if areas else None
        if joined is not None and not any(joined.intersects(box) for box in kept):
            areas[-1] = joined
        else:
            areas.append(band)
    for box in single:
        box = fitz.Rect(box)
        areas.append(box + (box.width * .35, box.height * .35, -box.width * .35, -box.height * .35))
    for area in areas:
        page.add_redact_annot(area, fill=False, cross_out=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                          graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                          text=fitz.PDF_REDACT_TEXT_REMOVE)


def _isolate(fitz, page, regions):
    """A document with one page per field and nothing else on it, or None.

    One document, so that fields sharing a font go on sharing it.
    """
    doc = page.parent
    numbers = [None] * len(regions)
    for i, region in enumerate(regions):
        if "form" in region:
            doc.fullcopy_page(0)
            numbers[i] = doc.page_count - 1
            alone = doc[numbers[i]]
            # The page's images would otherwise be copied along with the field.
            doc.xref_set_key(alone.xref, "Resources",
                             f"<</XObject<</{region['name']} {region['form']} 0 R>>>>")
            _show_only(alone, region["name"])
    plain = [i for i, region in enumerate(regions) if "form" not in region]
    if plain:
        page = doc[0]
        with _hidden(doc, _placed_fields(page)):
            page = doc.reload_page(page)
            page.add_redact_annot(page.rect, fill=False, cross_out=False)
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_REMOVE,
                                  graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                                  text=fitz.PDF_REDACT_TEXT_NONE)
            page = doc.reload_page(page)
            _keep_text(fitz, page, _spans(fitz, page), [regions[i] for i in plain])
        numbers[plain[0]] = 0
        for i in plain[1:]:
            doc.fullcopy_page(0)
            numbers[i] = doc.page_count - 1
        if len(plain) > 1:
            for i in plain:
                alone = doc[numbers[i]]
                _keep_text(fitz, alone, _spans(fitz, alone), [regions[i]])
    doc.select(numbers)
    for alone, region in zip(doc, regions):
        if (_glyphs(_spans(fitz, alone)) != _glyphs([{"lines": region["lines"]}])
                or any(not kind.endswith("-text") for kind, _ in alone.get_bboxlog())):
            return None
    return doc


def _text_alone(fitz, work, snapshot, chosen):
    def isolated(path):
        doc = fitz.open(path)
        doc[0].set_rotation(0)
        return _isolate(fitz, _without_annotations(doc[0]), chosen)

    if fields := isolated(snapshot):
        return fields
    # Redaction leaves colour gradients and some artwork on the page.
    stripped = work / "text-only.pdf"
    try:
        with pikepdf.open(snapshot) as pdf:
            PageContent(pdf, pdf.pages[0]).keep_text()
            pdf.save(stripped)
    except _UNREADABLE:
        return None
    return isolated(stripped)


def _place(page, rect, art, clip, angle, ident, number=0, key="FolioField"):
    """Show part of another document's page here, as a field of its own."""
    before = {name for _, name, parent, _ in page.get_xobjects() if not parent}
    page.show_pdf_page(rect, art, number, rotate=angle, clip=clip, keep_proportion=False)
    doc = page.parent
    (xref,) = [xref for xref, name, parent, _ in page.get_xobjects()
               if not parent and name not in before]
    doc.xref_set_key(xref, key, f"({ident})")


def _field_bounds(fitz, page, region):
    """The field with room for strokes and swashes that leave the glyph boxes."""
    bleed = max(2, max(style[1] for _, style in region["runs"]) * .3)
    return (region["box"] + (-bleed, -bleed, bleed, bleed)) & page.rect


def _shown_box(page, rotation, rect):
    corners = [_shown(page, rotation, point) for point in (rect.tl, rect.br)]
    x0, x1 = sorted(corner[0] for corner in corners)
    y0, y1 = sorted(corner[1] for corner in corners)
    return x0, y0, x1, y1


def _from_shown(fitz, page, rotation, box):
    corners = [_turned((x / size[0], y / size[1]), -rotation)
               for size in (_shown_size(page, rotation),) for x, y in (box[:2], box[2:])]
    rect = fitz.Rect(*(value * size for corner in corners
                       for value, size in zip(corner, (page.rect.width, page.rect.height))))
    rect.normalize()
    return rect


def _place_matrix(place):
    """Scaling and moving, as a matrix on the displayed page."""
    (sx, sy), (x, y), (dx, dy) = (place.get(key, default) for key, default in
                                  (("scale", (1, 1)), ("anchor", (0, 0)), ("shift", (0, 0))))
    return sx, 0, 0, sy, x - x * sx + dx, y - y * sy + dy


def _placed_rect(fitz, page, rotation, rect, place):
    sx, _, _, sy, dx, dy = _place_matrix(place)
    x0, y0, x1, y1 = _shown_box(page, rotation, rect)
    return _from_shown(fitz, page, rotation,
                       (x0 * sx + dx, y0 * sy + dy, x1 * sx + dx, y1 * sy + dy))


def _save_fields(fitz, work, page, fields, clips, rotation, scale):
    """The fields on their own: a page each to paste, and pictures to drag."""
    art, files = [], ["field.pdf"]
    for i, (field, (clip, is_object)) in enumerate(zip(fields, clips)):
        name = f"field{i}.png"
        zoom = min(scale or 2, 3000 / max(clip.width, clip.height, 1))
        field.get_pixmap(matrix=fitz.Matrix(zoom, zoom).prerotate(rotation), clip=clip,
                         alpha=True).save(work / name)
        files.append(name)
        art.append({"box": _shown_box(page, rotation, clip), "clip": tuple(clip), "picture": name,
                    "object": is_object})
    fields.save(work / "field.pdf", garbage=3, deflate=True)
    return {"rotation": rotation % 360, "fields": art}, files


def _save_layout(fitz, work, page, region, regions, obstacles, rotation):
    """The measurements and fonts the editor sets the text with."""
    files = []
    layout = _shown_frame(fitz, page, rotation, region,
                          _layout_area(fitz, page, region, regions, obstacles))
    local = region["local"]
    origin = fitz.Point(region["lines"][0]["spans"][0]["origin"]) * region["matrix"]
    layout |= {"baseline": origin.y - local.y0, "leading": _line_spacing(fitz, region),
               "rtl": _reading_direction(region["text"])}
    xrefs = {_font_key(entry[3]): entry[0] for entry in page.get_fonts()}
    names = {}
    for _, (name, *_) in region["runs"]:
        if name not in names:
            required = {ord(char) for text, style in region["runs"] if style[0] == name
                        for char in text if not char.isspace()
                        and unicodedata.category(char) != "Cf"}
            data, ext = _matching_font(fitz, page, name, xrefs.get(_font_key(name)), required)
            names[name] = f"font{len(names)}.{ext}" if data else None
            if data:
                (work / names[name]).write_bytes(data)
                files.append(names[name])
    return {"layout": layout, "fonts": [names[style[0]] for _, style in region["runs"]]}, files

def _paste(fitz, page, rotation, paste, idents):
    """Put copied fields on the page, the first corner of all of them at a
    place given in displayed points."""
    boxes = [field["box"] for field in paste["fields"]]
    left, top = min(box[0] for box in boxes), min(box[1] for box in boxes)
    with fitz.open(paste["path"]) as art:
        for number, (field, ident) in enumerate(zip(paste["fields"], idents)):
            x0, y0, x1, y1 = field["box"]
            dx, dy = paste["at"][0] - left, paste["at"][1] - top
            rect = _from_shown(fitz, page, rotation, (x0 + dx, y0 + dy, x1 + dx, y1 + dy))
            _place(page, rect, art, fitz.Rect(field["clip"]),
                   (rotation - paste["rotation"]) % 360, ident, number,
                   "FolioObject" if field["object"] else "FolioField")


def _edit_text(fitz, work, request, snapshot, rotation, response, files, idents, object_clips):
    """The part of a step that MuPDF does. Fills `response`, `files` and
    `idents`, writes page.pdf and returns (what went wrong or None, rotation)."""
    replacement, paste, place = request["replacement"], request["paste"], request["place"]
    content = work / "content.pdf"
    with fitz.open(snapshot) as doc, fitz.open() as art:
        page = doc[0]
        rotation += page.rotation
        # Placement uses the unrotated CropBox. On a turned page MuPDF's
        # form placement matrix can omit the CropBox offset. Only the edited
        # streams travel back, so the real page keeps its original /Rotate.
        page.set_rotation(0)
        obstacles = [fitz.Rect(bbox) for kind, bbox in page.get_bboxlog()
                     if kind in ("fill-image", "fill-shade", "fill-path", "stroke-path")]
        obstacles.extend(widget.rect for widget in page.widgets())
        # Work on content only. Applying redactions otherwise also acts on
        # existing redaction annotations and intersecting links.
        page = _without_annotations(page)
        if paste is not None:
            idents += [uuid4().hex for _ in paste["fields"]]
            _paste(fitz, page, rotation, paste, idents)
        else:
            page, blocks, regions = _scan(fitz, page)
            wanted = request["region"] or []
            if any(not 0 <= i < len(regions) or regions[i]["text"] != text
                   for i, text in zip(wanted, request["expected"] or ())):
                return "unsupported", rotation
            chosen = [regions[i] for i in wanted]
            fresh = [uuid4().hex for _ in chosen]
            idents += fresh
            move = _page_vector(fitz, rotation, place["shift"]) if place else None
            # Moving or copying takes the glyphs along as they are.
            whole = replacement is None or request["lift"]
            fields = None
            if whole and chosen:
                fields = _text_alone(fitz, work, snapshot, chosen)
                if fields is None and not request["lift"]:
                    return "unsupported", rotation
            shape = None
            if request["lift"]:
                response |= {"status": "lifted", "art": None}
                if fields is not None or not chosen:
                    clips = [(clip, True) for clip in object_clips]
                    clips += [(_field_bounds(fitz, page, region), False) for region in chosen]
                    # Objects first, for the text on them to stay on them.
                    copies = fitz.open(work / "objects.pdf") if object_clips else fields
                    if object_clips and fields is not None:
                        copies.insert_pdf(fields)
                    response["art"], more = _save_fields(fitz, work, page, copies, clips,
                                                         rotation, request["size"])
                    files += more
                if len(chosen) == 1 and not object_clips:
                    layout, more = _save_layout(fitz, work, page, chosen[0], regions,
                                                obstacles, rotation)
                    response |= layout
                    files += more
            elif not whole and replacement:
                shape, status = _replacement_art(
                    fitz, page, chosen[0], regions, replacement, art, obstacles, request["size"],
                    request["formats"], move, place and place.get("width"), place["scale"][0] if place and "scale" in place else 1.)
                if status != "edited":
                    return status, rotation
            if chosen:
                page = _remove_regions(fitz, page, chosen, blocks)
            if page is None:
                return "unsupported", rotation
            if shape is not None:
                destination, angle, clip = shape
                art.subset_fonts()
                _place(page, destination, art, clip, angle, fresh[0])
            elif whole and not request["lift"]:
                for number, (region, ident) in enumerate(zip(chosen, fresh)):
                    clip = _field_bounds(fitz, page, region)
                    _place(page, _placed_rect(fitz, page, rotation, clip, place), fields, clip, 0,
                           ident, number)
        doc.save(content)
    with pikepdf.open(snapshot) as target, pikepdf.open(content) as edited:
        source_page = edited.pages[0]
        parts = pikepdf.Dictionary(
            Contents=source_page.Contents, Resources=source_page.Resources)
        layers = edited.Root.get("/OCProperties")
        if layers is not None:
            parts.Layers = layers
        parts = target.copy_foreign(edited.make_indirect(parts))
        target.pages[0].Contents = parts.Contents
        target.pages[0].Resources = parts.Resources
        if layers is not None:
            # The content names its own copies of the layers, annotations the
            # ones from before. Either would show if it were not listed.
            before = target.Root.get("/OCProperties")
            for new, old, keys in ((parts.Layers, before, ("/OCGs",)),
                                   (parts.Layers.D, before.D, ("/OFF", "/ON"))):
                for key in keys:
                    if key in old:
                        new[key] = pikepdf.Array([*new.get(key, ()), *old[key]])
            target.Root.OCProperties = parts.Layers
        target.save(work / "page.pdf")
    return None, rotation


def _edit(fitz, work, request):
    path, index, rotation = request["source"]
    if request["region"] is None and request["paste"] is None and not request["objects"]:
        with fitz.open(path) as doc:
            page = doc[index]
            rotation += page.rotation
            page.set_rotation(0)
            return _describe(fitz, _without_annotations(page), rotation, path, index)

    paste = request["paste"]
    snapshot = work / "source.pdf"
    with closing(PdfWriter()) as writer:
        if not write_view_pages(writer, [(path, index)], require_all=False):
            return {"status": "unsupported"}
        writer.write(snapshot)
    files, response = ["page.pdf"], {"status": "edited"}
    idents, object_clips = [], []
    if request["objects"]:
        with fitz.open(snapshot) as doc:
            turn = rotation + doc[0].rotation
        edited = _edit_objects(fitz, work, snapshot, turn, request)
        if edited is None:
            return {"status": "unsupported"}
        snapshot, idents, object_clips = edited
    if request["objects"] and not request["region"] and not request["lift"] and paste is None:
        # Nothing for MuPDF to do.
        os.replace(snapshot, work / "page.pdf")
        with fitz.open(work / "page.pdf") as doc:
            rotation += doc[0].rotation
    else:
        status, rotation = _edit_text(fitz, work, request, snapshot, rotation, response, files,
                                      idents, object_clips)
        if status:
            return {"status": status}
    if response["status"] == "edited":
        # The page's fields as they are now save the editor another round trip.
        with fitz.open(work / "page.pdf") as doc:
            page = doc[0]
            page.set_rotation(0)
            response["scan"] = _describe(fitz, _without_annotations(page), rotation,
                                         work / "page.pdf")
        # Counted through, with the objects after the text fields.
        response["fields"] = [i for i, part in enumerate(
            response["scan"]["regions"] + response["scan"]["objects"]) if part["id"] in idents]
    return {**response, "files": files}


def _main(directory):
    try:
        import pymupdf
    except ImportError:
        return {"status": "missing"}
    pymupdf.TOOLS.set_small_glyph_heights(True)
    work = Path(directory)
    return _edit(pymupdf, work, json.loads((work / "request.json").read_text(encoding="utf-8")))


if __name__ == "__main__":
    print(json.dumps(_main(sys.argv[1])))
