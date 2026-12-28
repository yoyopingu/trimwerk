"""Replace a positioned PDF text run and keep the page's other objects.

MuPDF runs in a child process because its Python API does not support threads.
Only the edited content and its resources come back from MuPDF. The view-page
writer supplies the page boxes, annotations and AcroForm used by save and print.
"""
import io
import json
import math
import re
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
                  *, place=None, lift=False, paste=None, objects=(), style=None, add=None,
                  arrange=None, picture=None):
    """Run one step of a text edit on a page, in a child process.

    Without a region: list the text fields. `region` is the number of one, or
    a list with their texts in `expected` to lift, move or delete several.
    `lift` takes them off the page and returns what the editor needs to show
    them in place. `place` has a matrix for each of them, in displayed points,
    or for text that is typeset anew a `shift`, a `turn` and a `width`. `paste`
    adds what an earlier lift wrote, and `add` a new field `at` a place.
    `objects` are the numbers and keys of images and drawings to treat along
    with the fields. `arrange` changes what those are in front of, and `picture`
    is an image file to replace one with, or with a place in `add` to insert.
    """
    path, index, rotation = source
    if isinstance(region, int):
        region, expected = [region], [expected]
    with tempfile.TemporaryDirectory(prefix="trimwerk_text_work_") as directory:
        work = Path(directory)
        (work / "request.json").write_text(json.dumps({
            "source": (os.path.abspath(path), index, rotation),
            "region": region, "replacement": replacement,
            "expected": expected, "size": size, "formats": formats,
            "place": place, "lift": lift, "paste": paste, "objects": list(objects),
            "style": style, "add": add, "arrange": arrange,
            "picture": picture and os.path.abspath(picture),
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
            pending = tempfile.TemporaryDirectory(prefix="trimwerk_text_pending_")
            for name in response.pop("files"):
                os.replace(work / name, Path(pending.name) / name)
            response["pending"] = pending
        return response


def keep_edited_page(pending, source):
    # A page can be copied to another tab, which can outlive the editing tab.
    global _sources
    if _sources is None:
        _sources = tempfile.TemporaryDirectory(prefix="trimwerk_text_pages_")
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
                          "local": _along(fitz, span, line["dir"], matrix)})
        if any(span["text"].strip() for span in spans):
            yield {"box": _union(fitz, (span["bbox"] for span in spans)),
                   "local": _union(fitz, (span["local"] for span in spans)),
                   "dir": line["dir"], "spans": spans, "matrix": matrix}


def _along(fitz, span, direction, matrix):
    """The box of a span along its line."""
    across, down = (abs(value) for value in direction)
    if min(across, down) < 1e-3:
        return fitz.Rect(span["bbox"]) * matrix
    # The boxes of slanted glyphs are upright and too large. Work the width
    # out of them.
    box = fitz.Rect()
    top, bottom = -span["ascender"] * span["size"], -span["descender"] * span["size"]
    for char in span["chars"]:
        bounds, at = fitz.Rect(char["bbox"]), fitz.Point(char["origin"]) * matrix
        width = ((bounds.width - (bottom - top) * down) / across if across > down
                 else (bounds.height - (bottom - top) * across) / down)
        box |= fitz.Rect(at.x, at.y + top, at.x + max(width, .1), at.y + bottom)
    return box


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


def _alignment(region):
    """How the lines of a text stand, as far as they show it."""
    right_to_left = _reading_direction(region["text"])
    boxes = [line["local"] for line in region["lines"]]
    em = region["runs"][0][1][1]

    def even(values):
        return max(values) - min(values) < em * .12
    lefts, rights = [box.x0 for box in boxes], [box.x1 for box in boxes]
    if len(boxes) > 1:
        if len(boxes) > 2 and even(lefts) and even(rights[:-1]) and rights[-1] < rights[0] + 1:
            return "justify"
        if not even(lefts):
            if even([box.x0 + box.x1 for box in boxes]):
                return "center"
            if even(rights):
                return "right"
    return "right" if right_to_left else "left"


def _frame_box(fitz, region):
    """The box the text is set in, which can be wider than its lines."""
    local = region["local"]
    style = region["style"]
    if not style.get("fixed"):
        return local
    column = _column(fitz, region)
    return fitz.Rect(column.x0, local.y0, column.x1,
                     local.y0 + max(local.height, style.get("height") or 0))


def _column(fitz, region):
    """Where the lines of a field that this editor wrote were wrapped."""
    local, style = region["local"], region["style"]
    left = local.x0 + style["inset"]
    return fitz.Rect(left, local.y0, left + style["width"], local.y1)


def _restore_style(doc, region):
    """What was stored when this editor wrote the field, if it is still true."""
    region["style"] = {"align": _alignment(region), "leading": None, "gap": 0, "indents": []}
    kind, stored = doc.xref_get_key(region["form"], "FolioStyle") if "form" in region else ("", "")
    if kind != "string":
        return
    try:
        style = json.loads(stored)
        runs = style.pop("runs")
    except (ValueError, KeyError):
        return
    looks = [look for text, look in region["runs"] for char in text if not char.isspace()]
    letters = "".join("".join(text for text, _ in region["runs"]).split())
    if letters != "".join(_normalized("".join(run[0] for run in runs)).split()):
        return
    result, marks, at = [], [], 0
    for text, size, *look_of_run in runs:
        look = looks[min(at, len(looks) - 1)]
        at += len("".join(_normalized(text).split()))
        # A raised letter is drawn smaller than the size it was given.
        result.append((text, (look[0], size, *look[2:])))
        marks.append(look_of_run)
    region |= {"runs": result, "text": "".join(text for text, _ in result), "marks": marks,
               "style": style, "stored": stored}


def _scaled_style(stored, matrix):
    """The stored style of a field whose letters were made larger or smaller."""
    by = math.sqrt(abs(matrix[0] * matrix[3] - matrix[1] * matrix[2]))
    if not stored or abs(by - 1) < 1e-6:
        return stored
    style = json.loads(stored)
    for key in style.keys() & {"gap", "inset", "width"}:
        style[key] *= by
    style["indents"] = [indent * by for indent in style.get("indents", ())]
    for run in style["runs"]:
        run[1] *= by
        if len(run) > 4:                # the letter spacing
            run[4] *= by
    return json.dumps(style)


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
         "marks": region.get("marks"), "style": region["style"],
         "frame": _shown_frame(fitz, page, rotation, region, _frame_box(fitz, region))}
        for region in regions]}


def _with_frame(ident, frame):
    """An id for an object that also says how its frame lies on the page.

    The frame is a matrix that puts the unit square there. Without it a turned
    object would be found in a larger, upright box, and could neither be turned
    back nor be resized along its own sides.
    """
    return ident + "".join(f" {value:.4f}" for value in frame)


def _object_frame(element, shown):
    """The frame of an object on the displayed page, from its top left corner."""
    x0, y0, x1, y1 = element["box"]
    try:
        frame = [float(value) for value in (element["id"] or "").split(" ")[1:]]
    except ValueError:
        frame = []
    if len(frame) == 6:
        a, b, c, d, x, y = frame
        xs, ys = (sorted((at, at + p, at + q, at + p + q)) for at, p, q in ((x, a, c), (y, b, d)))
        # Unless another program has moved what is in it. An object that
        # reaches over the edge of the page has a smaller box than frame.
        common = [min(high, all_of[-1] + 1) - max(low, all_of[0] - 1)
                  for low, high, all_of in ((x0, x1, xs), (y0, y1, ys))]
        if (min(common) > 0 and common[0] * common[1] >= (x1 - x0) * (y1 - y0) / 2
                and abs(a * d - b * c) > 1e-6):
            return multiply(frame, shown)
    a, b, c, d, x, y = multiply((x1 - x0, 0, 0, y1 - y0, x0, y0), shown)
    xs, ys = (sorted((at, at + p + q)) for at, p, q in ((x, a, c), (y, b, d)))
    return xs[1] - xs[0], 0., 0., ys[1] - ys[0], xs[0], ys[0]


def _changed_frame(frame, matrix):
    """The frame after a change. A mirrored object keeps the top of its frame."""
    a, b, c, d, x, y = multiply(frame, matrix)
    if matrix[0] * matrix[3] - matrix[1] * matrix[2] < 0:
        if a * frame[0] + b * frame[1] < 0:
            return -a, -b, c, d, x + a, y + b
        return a, b, -c, -d, x + c, y + d
    return a, b, c, d, x, y


def _describe_objects(fitz, page, rotation, path, index):
    """The images and drawings, or none if the page's code makes no sense."""
    try:
        with pikepdf.open(path) as pdf:
            elements = PageContent(pdf, pdf.pages[index]).elements
    except _UNREADABLE:
        return []
    shown = displayed((page.rect.width, page.rect.height), rotation, tuple(page.transformation_matrix))
    return [{"key": element["key"], "id": element["id"],
             "image": element["image"], "frame": _object_frame(element, shown),
             "box": _display_box(fitz, page, rotation,
                                 fitz.Rect(element["box"]) * page.transformation_matrix)}
            for element in elements]


def _picture_page(work, path):
    """An image file as a PDF page that is not turned, and its size."""
    from tools.multi_open import images_to_pdf_bytes
    result = work / "picture.pdf"
    with pikepdf.open(io.BytesIO(images_to_pdf_bytes([path]))) as source, pikepdf.new() as pdf:
        form = pdf.copy_foreign(source.pages[0].as_form_xobject())
        box = pikepdf.Rectangle(form.BBox)
        corners = [box.lower_left, box.upper_right]
        matrix = [float(value) for value in form.get("/Matrix", (1, 0, 0, 1, 0, 0))]
        xs, ys = zip(*[(float(x) * matrix[0] + float(y) * matrix[2] + matrix[4],
                        float(x) * matrix[1] + float(y) * matrix[3] + matrix[5]) for x, y in corners])
        size = max(xs) - min(xs), max(ys) - min(ys)
        pdf.add_blank_page(page_size=size)
        page = pdf.pages[0]
        page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Picture=form))
        page.Contents = pdf.make_stream(f"q 1 0 0 1 {-min(xs)} {-min(ys)} cm /Picture Do Q".encode())
        pdf.save(result)
    return str(result), size


def _fitted_frame(frame, size):
    """The part of a frame that a picture of another shape fills."""
    a, b, c, d, x, y = frame
    across, down = math.hypot(a, b), math.hypot(c, d)
    scale = min(across / size[0], down / size[1])
    u, v = scale * size[0] / across, scale * size[1] / down
    return (a * u, b * u, c * v, d * v, x + (a * (1 - u) + c * (1 - v)) / 2,
            y + (b * (1 - u) + d * (1 - v)) / 2)


def _picture_paste(fitz, work, snapshot, rotation, request):
    """An image file as something to paste, no larger than fits the page."""
    path, (width, height) = _picture_page(work, request["picture"])
    with fitz.open(snapshot) as doc:
        page = doc[0]
        rotation += page.rotation
        page.set_rotation(0)
        page_width, page_height = _shown_size(page, rotation)
    x, y = request["add"]["at"]
    wanted = request["add"].get("width")
    scale = (wanted / width if wanted else
             min(1, page_width * .6 / width, page_height * .6 / height))
    scale = min(scale, page_width / width, page_height / height)
    size = width * scale, height * scale
    x, y = max(0, min(x, page_width - size[0])), max(0, min(y, page_height - size[1]))
    return {"path": path, "rotation": 0, "at": (x, y), "fields": [
        {"box": (0, 0, *size), "clip": (0, 0, width, height), "object": True}]}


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
        place, shown = request["place"], displayed(size, rotation, to_page)
        frames = [_object_frame(elements[number], shown) for number in numbers]
        if request["lift"]:
            with pikepdf.new() as alone:
                for number, frame, copy in zip(numbers, frames, content.alone(numbers)):
                    alone.pages.append(copy)
                    box = fitz.Rect(elements[number]["box"]) * fitz.Matrix(*to_page)
                    clips.append(((box + (-1, -1, 1, 1)) & limits, frame))
                alone.save(work / "objects.pdf")
        crop = place.get("crop") if place else None
        if place:
            frames = [_changed_frame(crop or frame, matrix)
                      for frame, matrix in zip(frames, place["matrices"][-len(numbers):])]
        if request["picture"]:
            path, picture_size = _picture_page(work, request["picture"])
            frames = [_fitted_frame(frames[0], picture_size)]
        idents = [_with_frame(ident, multiply(frame, inverted(shown)))
                  for ident, frame in zip(idents, frames)]
        if request["arrange"]:
            content.arrange(numbers, request["arrange"], idents)
        elif request["lift"] or not (place or request["picture"]):
            content.change(numbers)
        else:
            place = place or {"matrices": [(1, 0, 0, 1, 0, 0)] * len(numbers)}
            matrices = [multiply(multiply(shown, matrix), inverted(shown))
                        for matrix in place["matrices"][-len(numbers):]]
            if crop is not None:
                crop = multiply(crop, inverted(shown))
            if request["picture"]:
                with pikepdf.open(path) as source:
                    picture = pdf.copy_foreign(source.pages[0].as_form_xobject())
                    content.change(numbers, matrices, idents,
                                   picture=(picture, multiply(frames[0], inverted(shown))))
            else:
                content.change(numbers, matrices, idents, crop)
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
    page, blocks, regions = _find_fields(fitz, page)
    for region in regions:
        _restore_style(page.parent, region)
        if region["style"]["leading"] is None:
            region["style"]["leading"] = _line_spacing(fitz, region)
    return page, blocks, regions


def _find_fields(fitz, page):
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
    # Story embeds the standard PDF families under their Nimbus names. Some
    # systems (Ubuntu) also have those installed, and a text set in Times then
    # came back as Nimbus Roman.
    standard = {"Nimbus Sans": "Helvetica", "Nimbus Roman": "Times",
                "Nimbus Mono PS": "Courier"}
    if match := names.get(_font_key(name)):
        return standard.get(match[0], match[0])
    base = name.split("+", 1)[-1]
    if base == "Times-Roman":
        return "Times"
    for suffix in ("Bold Italic", "Bold Ital", "Bold Oblique", "BoldItalic", "BoldOblique",
                   "Regular", "Bold", "Italic", "Oblique"):
        if base.endswith(("-" + suffix, " " + suffix)):
            base = base[:-len(suffix) - 1]
            break
    return standard.get(base, base)


def _formatted_runs(region, formats):
    for text, index, family, bold, italic, *details in formats:
        name, size, flags, color, opacity = region["runs"][index][1]
        marks = ()
        if details:
            size, color, *marks = details
        new_flags = (flags & ~18) | (16 if bold else 0) | (2 if italic else 0)
        if new_flags != flags or family != _family(name):
            # A requested face must never reuse the old embedded font merely
            # because it has the right glyphs.
            name = (family, bold, italic)
        yield text, (name, size, new_flags, color, opacity, *marks)


def _is_shaped(char):
    """Whether it belongs to a script whose letters change with their neighbours."""
    return (0x0590 <= char < 0x1100 or 0x1780 <= char < 0x1C80 or 0xA800 <= char < 0xAC00
            or 0xFB1D <= char < 0xFE00 or 0xFE70 <= char < 0xFF00)


def _without_ligatures(data, required):
    """A font from the document, with its glyph substitutions switched off.

    It was cut down to the letters the page used. The joined shapes for "fi"
    or "fl" are still in its tables but empty, and those letters would be
    missing from the page. Scripts that cannot be written without keep them.
    """
    if (data[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true")
            or any(map(_is_shaped, required))):
        return data
    count = struct.unpack_from(">H", data, 4)[0]
    for entry in range(12, 12 + count * 16, 16):
        if data[entry:entry + 4] == b"GSUB":
            # Its length, in the directory of the font's tables.
            return data[:entry + 12] + b"\0\0\0\0" + data[entry + 16:]
    return data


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
            return _without_ligatures(data, required), ext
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


_WRAP = "\u2028"


def _is_spread(marks):
    return tuple(marks) not in ((), (0, 100))


def _advances(page, styled):
    """[(character, its style, its origin, its right edge, its new advance)] for
    each line.
    None if letters and glyphs are not one to one."""
    glyphs = [(char[2], char[3][2]) for run in page.get_texttrace() for char in run["chars"]]
    lines, at = [[]], 0
    for text, style in styled:
        for char in text.replace("\t", "    "):
            if char in ("\n", _WRAP):
                lines.append([])
            elif at == len(glyphs):
                return None
            else:
                lines[-1].append((char, style, *glyphs[at]))
                at += 1
    if at != len(glyphs):
        return None
    result = []
    for line in lines:
        row = []
        for number, (char, style, origin, right) in enumerate(line):
            following = line[number + 1] if number + 1 < len(line) else None
            right = following[2][0] if following else right
            spacing, stretch = (style[7:] or (0, 100))
            if following and unicodedata.combining(following[0]):
                spacing = 0             # an accent stays over its letter
            row.append((char, style, origin, right, (right - origin[0] + spacing) * stretch / 100))
        result.append(row)
    return result


def _wrapped(lines, styled, width, indents):
    """The text with a _WRAP where a line gets wider than `width`."""
    wraps, at = set(), 0
    for number, line in enumerate(lines):
        used, last, since = 0., None, 0.
        for place, (char, *_, advance) in enumerate(line):
            ideograph = "\u2e80" <= char < "\ua000" or "\uac00" <= char < "\ud7a4" or char >= "\uff00"
            if ideograph and place:
                last, since = place, used
            if used + advance > width + .05 and not char.isspace() and last is not None:
                wraps.add(at + last)
                # Lines after the first start at the indent of the paragraph.
                used += (indents[number] if number < len(indents) else 0) - since
                last = None
            used += advance
            if char.isspace() and char != "\u00a0":
                last, since = place + 1, used
        at += len(line)
    result, at = [], 0
    for text, style in styled:
        parts = []
        for char in text.replace("\t", "    "):
            if char != "\n":
                if at in wraps:
                    parts.append(_WRAP)
                at += 1
            parts.append(char)
        result.append(("".join(parts), style))
    return result


def _spread(page, styled, width, corner, align):
    """Give the letters of a composed page their spacing and width.

    Story knows neither. It has set every line from the left, with nothing to
    wrap. The letters are placed anew one by one, each line in its alignment
    in `width`, from the `corner` of the composed box. Returns whether that was
    possible.
    """
    lines = _advances(page, styled)
    children = [xref for xref, _, parent, _ in page.get_xobjects() if parent]
    if lines is None or len(children) != 1:
        return False
    glyphs, rows = [], []
    ends = [char for text, _ in styled for char in text if char in ("\n", _WRAP)]
    for number, line in enumerate(lines):
        if not line:
            continue
        start = line[0][2][0]
        inked = max((i + 1 for i, entry in enumerate(line) if not entry[0].isspace()), default=0)
        spare = corner + width - start - sum(entry[-1] for entry in line[:inked])
        gaps = [i for i, entry in enumerate(line[:inked]) if entry[0] == " "
                and any(not other[0].isspace() for other in line[:i])]
        stretch = (spare / len(gaps) if align == "justify" and gaps and spare > 0
                   and number < len(ends) and ends[number] == _WRAP else 0)
        x, edges = start + {"center": spare / 2, "right": spare}.get(align, 0), []
        for i, (_, style, origin, right, advance) in enumerate(line):
            glyphs.append((x - corner, origin[1] - corner, (style[7:] or (0, 100))[1]))
            edges.append((origin[0] - corner, x - corner))
            # No line goes on under the space at which the text wraps.
            x += (advance + (stretch if i in gaps else 0)) * (i < inked or not inked)
            edges.append((right - corner, x - corner))
        rows.append((line[0][2][1] - corner, edges))
    (xref,), doc = children, page.parent

    def moved(x, y):
        """An end of a line drawn under letters."""
        _, edges = min(rows, key=lambda row: abs(row[0] - y))
        return min(edges, key=lambda edge: abs(edge[0] - x))[1]

    out, at, font, matrix = [], 0, None, None
    with pikepdf.new() as pdf:
        for operands, operator in pikepdf.parse_content_stream(
                pdf.make_stream(doc.xref_stream(xref))):
            name = str(operator)
            if name == "Tf":
                font = operands
            elif name == "Tm":
                matrix = list(operands)[:4]
            elif name in ("Tj", "TJ"):
                parts = operands[0] if name == "TJ" else operands
                codes = b"".join(bytes(part) for part in parts if isinstance(part, pikepdf.String))
                for start in range(0, len(codes), 2):
                    if at == len(glyphs):
                        return False
                    x, y, stretch = glyphs[at]
                    at += 1
                    out += [_operation("BT"), _operation("Tf", *font), _operation("Tz", stretch),
                            _operation("Tm", *matrix, round(x, 4), round(y, 4)),
                            _operation("Tj", pikepdf.String(codes[start:start + 2])), _operation("ET")]
            elif name in ("m", "l"):
                x, y = (float(value) for value in operands)
                out.append(_operation(name, round(moved(x, y), 4), operands[1]))
            elif name not in ("BT", "ET", "Td"):
                out.append((operands, operator))
        if at != len(glyphs):
            return False
        doc.update_stream(xref, pikepdf.unparse_content_stream(out))
    return True


def _operation(name, *operands):
    return list(operands), pikepdf.Operator(name)


def _css_text(fitz, page, regions, styled, scale, paragraphs):
    archive = fitz.Archive()
    fonts = {_font_key(entry[3]): entry[0] for entry in page.get_fonts()}
    css = ["body, div { margin:0; padding:0; white-space:pre-wrap; }"]
    html = []
    families = {}
    for text, style in styled:
        name, size, flags, color, _opacity, *marks = style
        underlined, raised, *spread = marks or (False, 0)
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
                if _is_spread(spread):
                    data = _without_ligatures(data, required)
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
        fragment = escape(text).replace("\n", "<br>").replace("\t", "    ").replace(
            _WRAP, "<br/>")         # not a new paragraph
        look = (f"font-family:{face};font-size:{size * scale * (2 / 3 if raised else 1)}pt;"
                f"font-weight:{weight};font-style:{slant};color:#{color:06x}")
        if underlined:
            look += ";text-decoration:underline"
        if raised:
            look += ";vertical-align:" + ("super" if raised > 0 else "sub")
        # MuPDF joins "fi" and "fl" into one glyph if the font has a place for
        # it. In a font cut down to the letters of a page that place is empty.
        html.append((look, re.sub("f(?=[fil])", "f<span></span>", fragment)))
    def spans(parts):
        return "".join(f'<span style="{look}">{text}</span>' for look, text in parts if text)
    if not paragraphs["gap"] and not any(paragraphs["indents"]):
        return '<div dir="auto">' + spans(html) + "</div>", " ".join(css), archive
    lines = [[]]
    for look, fragment in html:
        first, *rest = fragment.split("<br>")
        lines[-1].append((look, first))
        lines.extend([(look, text)] for text in rest)
    blocks = []
    for number, line in enumerate(lines):
        indent = paragraphs["indents"][number] if number < len(paragraphs["indents"]) else 0
        gap = paragraphs["gap"] if number < len(lines) - 1 else 0
        blocks.append(f'<p dir="auto" style="margin:0 0 {gap}pt {indent}pt;text-indent:{-indent}pt">'
                      + (spans(line) or f'<span style="{line[0][0]}">&#160;</span>') + "</p>")
    return "<div>" + "".join(blocks) + "</div>", " ".join(css), archive


def _reading_direction(text):
    for char in text:
        direction = unicodedata.bidirectional(char)
        if direction in ("L", "R", "AL"):
            return direction in ("R", "AL")
    return False


def _layout_area(fitz, page, region, regions, obstacles):
    matrix = region["matrix"]
    box = region["local"]
    if "width" in region["style"]:
        box = _column(fitz, region)
        return fitz.Rect(box.x0, box.y0, box.x1, ((page.rect * page.derotation_matrix)
                                                  * region["matrix"]).y1)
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
    if len(region["lines"]) > 1 and region["style"]["align"] in ("center", "right") and not right_to_left:
        slack = max(1, widest * .0125)
        left, right = ((box.x0 - slack, box.x1 + slack) if region["style"]["align"] == "center"
                       else (box.x0 - 2 * slack, box.x1))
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
                     move=None, width=None, turn=0, style=None):
    if not replacement.strip():
        return None, "edited"
    area = _layout_area(fitz, page, region, regions, obstacles)
    spans = region["lines"][0]["spans"]
    first = spans[0]
    origin = fitz.Point(first["origin"]) * region["matrix"]
    placed_by_hand = move is not None
    if placed_by_hand:
        # The operator chose the place, so only the page itself limits it.
        corner = fitz.Point(area.x0, area.y0) * ~region["matrix"] + move
        if turn:
            x, y = region["direction"]
            cos, sin = math.cos(math.radians(turn)), math.sin(math.radians(turn))
            x, y = x * cos - y * sin, x * sin + y * cos
            region = {**region, "direction": (x, y), "matrix": _transform(fitz, (x, y))}
        corner *= region["matrix"]
        left, top = corner.x, corner.y
        origin = fitz.Point(left, top + origin.y - area.y0)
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
    style = {**region["style"], **(style or {})}
    leading, align, opacity = style["leading"], style["align"], opacities.pop()
    spread = any(_is_spread(key[7:]) for _, key in styled)

    def compose(doc, styled, width):
        """(The page, the height left on it), or None without the fonts."""
        markup = _css_text(fitz, page, regions, styled, font_scale, style)
        if markup is None:
            return None
        html, css, archive = markup
        css += (f" body {{line-height:{leading};font-size:{em}pt;}} "
                f"div, p {{text-align:{'left' if spread else align};}}")
        sheet = doc.new_page(width=width + padding * 2, height=area.height + padding * 2)
        return sheet, sheet.insert_htmlbox(
            (padding, padding, padding + width, padding + area.height),
            html, css=css, archive=archive, scale_low=1, opacity=opacity)[0]

    text, width = styled, area.width
    if spread:
        if any(_is_shaped(ord(char)) for char in replacement):
            return None, "unsupported"      # its letters are joined to each other
        text = [(unicodedata.normalize("NFC", part), key) for part, key in styled]
        width += 2 * em * font_scale + sum(len(part) * key[1] * font_scale * 2 for part, key in text)
        with fitz.open() as draft:
            composed = compose(draft, text, width)
            lines = composed and composed[1] >= 0 and _advances(composed[0], text)
        if lines:
            text = _wrapped(lines, text, area.width, style["indents"])
    composed = compose(art, text, width)
    if composed is None:
        return None, "face"
    scratch, spare = composed
    if spare < 0:
        return None, "too-long"
    if spread and not _spread(scratch, text, area.width, padding, align):
        return None, "unsupported"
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
    # What the page does not tell once it is written: where lines end by
    # choice, how they are aligned, and in which width.
    inset = padding - min(run["chars"][0][2][0] for run in traces)
    if was_rtl == _reading_direction(replacement):
        style |= {"inset": inset, "width": area.width}
    else:       # the text did not stay in that column
        style = {key: value for key, value in style.items() if key not in ("fixed", "inset", "width")}
    stored = json.dumps({**style, "runs": [
        [text, key[1] * font_scale, *(key[5:] or (False, 0))] for text, key in styled]})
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
    return (destination, angle, clip, stored), "edited"


def _new_region(fitz, page, rotation, request):
    """A field without text yet, whose frame starts `at` a place on the page."""
    size, first = request["formats"][0][5], request["add"]["baseline"]
    x, y = (value / full for value, full in zip(request["add"]["at"], _shown_size(page, rotation)))
    x, y = _turned((x, y), -rotation)
    corner = fitz.Point(x * page.rect.width, y * page.rect.height)
    direction = tuple(_page_vector(fitz, rotation, (1, 0)))
    matrix = _transform(fitz, direction)
    at = corner * matrix
    local = fitz.Rect(at.x, at.y, at.x + 1, at.y + size * 1.2)
    look = "", size, 0, 0, 1.
    line = {"local": local, "box": local * ~matrix, "dir": direction, "matrix": matrix,
            "spans": [{"origin": tuple(fitz.Point(at.x, at.y + first) * ~matrix), "size": size}]}
    return {"text": "", "runs": [("", look)], "lines": [line], "matrix": matrix,
            "direction": direction, "box": line["box"], "local": local,
            "style": {"align": "left", "leading": 1.15, "gap": 0, "indents": []}}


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
    # A form of ours holds the text and what belongs to it, such as underlines.
    ours = ["form" in region for region in regions]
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
    for alone, region, own in zip(doc, regions, ours):
        if (_glyphs(_spans(fitz, alone)) != _glyphs([{"lines": region["lines"]}])
                or not own and any(not kind.endswith("-text") for kind, _ in alone.get_bboxlog())):
            return None
    return doc


def _read_matrix(text):
    return tuple(float(value) for value in text.strip("[] ").split())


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


def _place(page, rect, art, clip, angle, ident, number=0, key="FolioField",
           matrix=None, style=None):
    """Show part of another document's page here, as a field of its own."""
    before = {name for _, name, parent, _ in page.get_xobjects() if not parent}
    page.show_pdf_page(rect, art, number, rotate=angle, clip=clip, keep_proportion=False)
    doc = page.parent
    (xref,) = [xref for xref, name, parent, _ in page.get_xobjects()
               if not parent and name not in before]
    doc.xref_set_key(xref, key, f"({ident})")
    if style:
        doc.xref_set_key(xref, "FolioStyle", "<FEFF" + style.encode("utf-16-be").hex() + ">")
    if matrix is not None:
        kind, own = doc.xref_get_key(xref, "Matrix")
        own = _read_matrix(own) if kind == "array" else (1, 0, 0, 1, 0, 0)
        doc.xref_set_key(xref, "Matrix", "[" + " ".join(
            f"{value:.6f}" for value in multiply(own, tuple(matrix))) + "]")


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


def _page_matrix(fitz, page, rotation, matrix):
    """A matrix on the displayed page, in the space of the PDF's own page."""
    shown = displayed((page.rect.width, page.rect.height), rotation, tuple(page.transformation_matrix))
    return fitz.Matrix(*multiply(multiply(shown, matrix), inverted(shown)))


def _save_fields(fitz, work, page, fields, clips, rotation, scale):
    """The fields on their own: a page each to paste, and pictures to drag."""
    art, files = [], ["field.pdf"]
    for i, (field, (clip, is_object, style)) in enumerate(zip(fields, clips)):
        name = f"field{i}.png"
        zoom = min(scale or 2, 3000 / max(clip.width, clip.height, 1))
        field.get_pixmap(matrix=fitz.Matrix(zoom, zoom).prerotate(rotation), clip=clip,
                         alpha=True).save(work / name)
        files.append(name)
        art.append({"box": _shown_box(page, rotation, clip), "clip": tuple(clip), "picture": name,
                    "object": is_object, "style": style})
    fields.save(work / "field.pdf", garbage=3, deflate=True)
    return {"rotation": rotation % 360, "fields": art}, files


def _save_layout(fitz, work, page, region, regions, obstacles, rotation):
    """The measurements and fonts the editor sets the text with."""
    files = []
    layout = _shown_frame(fitz, page, rotation, region,
                          _layout_area(fitz, page, region, regions, obstacles))
    local = region["local"]
    origin = fitz.Point(region["lines"][0]["spans"][0]["origin"]) * region["matrix"]
    layout |= {"baseline": origin.y - local.y0, "leading": region["style"]["leading"],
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
            style = field.get("style")
            if field["object"] and style:
                shown = displayed((page.rect.width, page.rect.height), rotation,
                                  tuple(page.transformation_matrix))
                ident = idents[number] = _with_frame(ident, multiply(
                    (*style[:4], style[4] + dx, style[5] + dy), inverted(shown)))
                style = None
            _place(page, rect, art, fitz.Rect(field["clip"]),
                   (rotation - paste["rotation"]) % 360, ident, number,
                   "FolioObject" if field["object"] else "FolioField", style=style)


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
        if request["add"] and paste is None:
            idents.append(uuid4().hex)
            page, _, regions = _scan(fitz, page)
            shape, status = _replacement_art(
                fitz, page, _new_region(fitz, page, rotation, request), regions, replacement, art,
                [], None, request["formats"], fitz.Point(0, 0), request["add"]["width"],
                request["add"].get("turn", 0), request["style"])
            if status != "edited" or shape is None:
                return status if status != "edited" else "unsupported", rotation
            destination, angle, clip, stored = shape
            art.subset_fonts()
            _place(page, destination, art, clip, angle, idents[0], style=stored)
        elif paste is not None:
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
            move = _page_vector(fitz, rotation, place["shift"]) if place and "shift" in place else None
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
                    clips = [(clip, True, frame) for clip, frame in object_clips]
                    clips += [(_field_bounds(fitz, page, region), False, region.get("stored"))
                              for region in chosen]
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
                    request["formats"], move, place and place.get("width"), place.get("turn", 0) if place else 0,
                    request["style"])
                if status != "edited":
                    return status, rotation
            if chosen:
                page = _remove_regions(fitz, page, chosen, blocks)
            if page is None:
                return "unsupported", rotation
            if shape is not None:
                destination, angle, clip, stored = shape
                art.subset_fonts()
                _place(page, destination, art, clip, angle, fresh[0], style=stored)
            elif whole and not request["lift"]:
                for number, (region, ident) in enumerate(zip(chosen, fresh)):
                    clip = _field_bounds(fitz, page, region)
                    _place(page, clip, fields, clip, 0, ident, number,
                           style=_scaled_style(region.get("stored"), place["matrices"][number]),
                           matrix=_page_matrix(fitz, page, rotation, place["matrices"][number]))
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
    if (request["region"] is None and request["paste"] is None and not request["objects"]
            and not request["add"]):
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
    if request["add"] and request["picture"]:
        request["paste"] = paste = _picture_paste(fitz, work, snapshot, rotation, request)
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
