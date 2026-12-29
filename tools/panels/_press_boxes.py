"""Shared geometry for prepared pages in Scale/Crop and imposition."""
from collections import defaultdict
from contextlib import ExitStack
from copy import copy
from dataclasses import dataclass, replace
import os
import shutil
import tempfile
from typing import NamedTuple, Optional

import pikepdf

from tools.i18n import tr
from tools.pagebox import (_box_rect, _display_matrix, _inherited_rotate, _mat_inv, _mat_mul,
                           _visible_box, _visible_size, apply_visible_transform,
                           is_quarter_turned, transform_rect)
from tools.panels._cropmarks import _crop_mark_stream, _trim_mark_segments
from tools.paper import MM_TO_PT
from tools.publish import replace_file


DEFAULT_TRIM_MM = 3
# Paper left around a mirrored bleed when cut marks need somewhere to go.
MARK_ROOM_MM = 5
MARK_LENGTH_PT = 9       # gap and tick, see _mark_span
# Mirrored strips reach this far (points) under the artwork, so that no white
# hairline shows where a viewer or a RIP antialiases the two clip edges.
_SEAM_PT = .25
# The size fields show whole millimetres, and most "A4" files are 595 x 842 pt,
# 0.1 mm less than A4. A box entered at the size on show may exceed the box
# around it by that rounding; it then means the same edge.
ROUNDING_PT = .5 * MM_TO_PT + .001


def _too_large(size, room):
    return size > room + ROUNDING_PT


def _same_edge(size, edge):
    """`edge` when `size` reads the same in the fields, else `size`."""
    return edge if abs(size - edge) <= ROUNDING_PT else size


def _outside(box, limit):
    """The parts of `box` beyond `limit`, or all of `limit` when there is no
    such part to point at (a box with no size left)."""
    x0, y0, x1, y1 = box
    if x1 <= x0 or y1 <= y0:
        return (limit,)
    shared = _intersection(box, limit)
    if shared is None:
        return (box,)
    left, bottom, right, top = shared
    parts = ((x0, y0, left, y1), (right, y0, x1, y1),
             (left, y0, right, bottom), (left, top, right, y1))
    return tuple(part for part in parts
                 if part[2] - part[0] > .001 and part[3] - part[1] > .001) or (limit,)


@dataclass(frozen=True)
class LayoutProblem:
    """Why a layout cannot be made, and which parts of the sheet are to blame."""
    message: str
    areas: tuple = ()       # rectangles, in the coordinates of the sheet

    def moved(self, matrix):
        return replace(self, areas=tuple(transform_rect(area, matrix) for area in self.areas))


def refuse(problems, message, box=None, limit=None):
    """Raise `message`, or with a `problems` list note it there and carry on.

    Export passes no list. The preview does: it still has to show the page,
    with the part that is wrong marked, and both must apply the same rules.
    """
    if problems is None:
        raise ValueError(message)
    areas = _outside(box, limit) if box is not None else ()
    # Two rules can object to the same box; the first is the more specific.
    if areas and any(len(areas) == len(known.areas)
                     and all(abs(a - b) < .01 for old, new in zip(known.areas, areas)
                             for a, b in zip(old, new)) for known in problems):
        return
    problems.append(LayoutProblem(message, areas))


def strict_marks(trim, bleed, sheet, pattern, problems=None):
    """Cut marks on every side, or the reason there is no room for them."""
    try:
        return _trim_mark_segments(trim, bleed, sheet, pattern)
    except ValueError as exc:
        if problems is None:
            raise
        if not problems:
            # The marks' full length around the bleed. What lies off the sheet
            # is the paper they are missing. After another problem there is
            # nothing to add: a box off the sheet never leaves room for marks.
            refuse(problems, str(exc), _inset(bleed, (-MARK_LENGTH_PT,) * 4), sheet)
        return _trim_mark_segments(trim, bleed, sheet, pattern, strict=False)


def resolve_sheet(pw, ph, media_margins, media_target):
    """Return sheet dimensions and signed (top, bottom, left, right) margins."""
    top, bottom, left, right = media_margins
    if media_target is None:
        width, height = pw - left - right, ph - top - bottom
    else:
        kind, value = media_target
        if kind == "percent":
            width, height = pw * value, ph * value
        else:
            width, height = value
        left = right = (pw - width) / 2
        top = bottom = (ph - height) / 2
        media_margins = (top, bottom, left, right)
    if width < 1 or height < 1:
        raise ValueError(tr("Ränder zu groß — von der Seite bleibt nichts übrig."))
    return width, height, media_margins


def _intersection(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    return (x0, y0, x1, y1) if x0 < x1 and y0 < y1 else None


def artwork_passes(artwork, clip, ink=None):
    """(matrix, clip) for every time the source page is drawn, bottom first.

    Without `ink` that is once. With it, the part of `clip` outside `ink` is
    covered by the page reflected at the edges and corners of `ink`, below the
    page itself. An edge the ink already reaches past gets no reflection.
    Preview, export and N-Up all draw this list.
    """
    if ink is None:
        return [(artwork, clip)]

    def axis(low, high, first, last):
        # (reflection scale, shift, clip) along one axis
        spans = [(1, 0, max(low, first), min(high, last))]
        # One reflection holds no more than the artwork's own extent.
        start, end = max(low, 2 * first - last), min(high, 2 * last - first)
        if start < first - .001:
            spans.append((-1, 2 * first, start, first + _SEAM_PT))
        if end > last + .001:
            spans.append((-1, 2 * last, last - _SEAM_PT, end))
        return spans

    passes = []
    for sx, dx, x0, x1 in axis(clip[0], clip[2], ink[0], ink[2]):
        for sy, dy, y0, y1 in axis(clip[1], clip[3], ink[1], ink[3]):
            if x0 < x1 and y0 < y1:
                passes.append((sx + sy, _mat_mul(artwork, (sx, 0, 0, sy, dx, dy)),
                               (x0, y0, x1, y1)))
    # Corners lie under the sides, and the sides under the page. Not told from
    # the matrix: a page turned by 90 degrees has no scale on its diagonal.
    return [item[1:] for item in sorted(passes, key=lambda item: item[0])]


def declared_piece_boxes(page, extra_rotation=0):
    visible = _visible_box(page)
    display = _display_matrix(visible, _inherited_rotate(page) + extra_rotation)

    def inside(name, outer):
        try:
            return _intersection(_box_rect(page.obj[name]), outer) or outer
        except (IndexError, KeyError, TypeError, ValueError):
            return outer

    bleed = inside("/BleedBox", visible)
    trim = inside("/TrimBox", bleed)
    return transform_rect(bleed, display), transform_rect(trim, display)


def read_piece_boxes(sources, report):
    """Read declared piece boxes once per source file, without loading pixels."""
    by_file = defaultdict(list)
    for path, index, rotation in sources:
        by_file[path].append((index, rotation))
    boxes = {}
    for path, entries in by_file.items():
        report.check()
        with pikepdf.open(path) as pdf:
            for index, rotation in entries:
                report.check()
                boxes[path, index, rotation] = declared_piece_boxes(pdf.pages[index], rotation)
    return boxes


def read_page_boxes(sources):
    """(size, bleed, trim) of each (path, page, turn), as displayed.

    Reads only page-tree geometry and opens each file once, so it neither parses
    content nor waits for pdfium's lock while the viewer renders.
    """
    with ExitStack() as stack:
        docs = {path: stack.enter_context(pikepdf.open(path))
                for path in {source[0] for source in sources}}
        found = []
        for path, index, rotation in sources:
            page = docs[path].pages[index]
            width, height = _visible_size(page)
            size = (height, width) if is_quarter_turned(rotation) else (width, height)
            found.append((size, *declared_piece_boxes(page, rotation)))
        return found


class PressLayout(NamedTuple):
    """Where one page's boxes, artwork and marks sit on its sheet."""
    bleed: tuple
    trim: tuple
    artwork: tuple          # matrix from the source page to the sheet
    marks: tuple            # line segments
    ink: Optional[tuple] = None     # artwork edges to mirror into the bleed


@dataclass(frozen=True)
class PressBoxes:
    bleed: tuple
    trim: tuple
    placement: str
    offset: tuple
    marks: Optional[str]
    trim_size: tuple = None
    safety: float = 0
    factors: tuple = (1, 1)
    trim_offset: tuple = None
    crop_scale: str = None
    bleed_size: tuple = None
    mirror: float = 0       # reflected artwork added outside the BleedBox
    trim_declared: bool = False     # the finished size is the file's own
    fold_marks: bool = False        # where a booklet sheet is folded
    # How creep has drawn in the pages of a booklet sheet, `Spread.pulled()`.
    # What it left bare lies inside every box.
    pulled: tuple = (1, 1, 0)
    # Off for a sheet that is cut along with one that carries the marks. They
    # are still laid out, so that every sheet gets the same size.
    cut_marks: bool = True

    @property
    def has_boxes(self):
        return bool(any(self.bleed) or any(self.trim) or self.trim_size or self.marks
                    or any(self.offset) or self.placement in ("safe", "custom", "fill")
                    or self.bleed_size is not None or self.mirror or self.fold_marks)

    def _file_trim(self, declared):
        """The file's finished size, or None: then the whole piece counts."""
        if not self.trim_declared or declared is None or all(
                abs(a - b) < .01 for a, b in zip(*declared)):
            return None
        return declared[1]

    def bleed_frame(self, width, height, bleed_target, problems=None):
        bw, bh = width, height
        if bleed_target is not None and bleed_target[0] == "size":
            bw, bh = bleed_target[1]
            if _too_large(bw, width) or _too_large(bh, height):
                refuse(problems, tr("Die BleedBox passt nicht in die Blattgröße."),
                       ((width - bw) / 2, (height - bh) / 2, (width + bw) / 2, (height + bh) / 2),
                       (0.0, 0.0, width, height))
            # A standard size can differ from a source sheet by PDF rounding.
            bw, bh = _same_edge(bw, width), _same_edge(bh, height)
        return bw, bh, ((width - bw) / 2, (height - bh) / 2)

    def on_sheet(self, width, height, source_width, source_height, margins, bleed_target,
                 declared=None, problems=None):
        """Fit the bleed area inside the sheet before laying out trim and ink."""
        outer = (0.0, 0.0, width, height)
        dx, dy = -margins[2], -margins[1]
        if bleed_target is None:
            # Unchanged follows the source, even when the sheet adds stock.
            # Cutting the sheet can still clip the source box at its edges.
            visible = (0.0, 0.0, source_width, source_height)
            source_bleed = declared[0] if declared is not None else visible
            move = (1, 0, 0, 1, dx, dy)
            moved = transform_rect(source_bleed, move)
            bleed = _intersection(moved, outer)
            if bleed is None:
                refuse(problems, tr("Die BleedBox liegt außerhalb der gewählten Fläche."),
                       moved, outer)
                bleed = moved
            return self.layout(bleed[2] - bleed[0], bleed[3] - bleed[1],
                               source_width, source_height, margins,
                               origin=bleed[:2], source_offset=(dx, dy),
                               outer_sheet=outer,
                               artwork_area=source_bleed if self.bleed_size is not None else None,
                               problems=problems, file_trim=self._file_trim(declared))
        bw, bh, origin = self.bleed_frame(width, height, bleed_target, problems)
        return self.layout(bw, bh, source_width, source_height, margins,
                           origin=origin, source_offset=(dx, dy), outer_sheet=outer,
                           problems=problems, file_trim=self._file_trim(declared))

    def mirrored(self, source_width, source_height, margins, media_target,
                 bleed_target, declared, problems=None):
        """Add `mirror` points of reflected artwork outside the chosen BleedBox.

        The BleedBox settings mean what they mean without it: they place and
        scale the artwork, and the area they describe is the default finished
        size. A sheet that follows the source grows where the added bleed (and
        marks) need it. A declared TrimBox does not count as bleed that is
        already there: the operator asked for more and has to get it.
        Returns the sheet size and the layout.
        """
        amount = self.mirror
        width, height, margins = resolve_sheet(source_width, source_height, margins, media_target)
        if bleed_target is not None and bleed_target[0] == "media":
            # The sheet is the whole bleed. One that is fixed holds the added
            # part as well; one that follows the source grows by it below.
            inner = 2 * amount if media_target is not None else 0
            if min(width, height) - inner < 1:
                if problems is None:
                    raise ValueError(tr("Die BleedBox passt nicht in die Blattgröße."))
                inner = 0       # leaves the added bleed off the sheet, noted below
            bleed_target = ("size", (width - inner, height - inner))
        base, _, artwork, _, _ = replace(
            self, mirror=0, marks=None, trim=(0, 0, 0, 0), trim_size=None,
            trim_declared=False).on_sheet(
                width, height, source_width, source_height, margins, bleed_target, declared,
                problems)
        # Reflect at the artwork's own edge. Marks in a slug outside a declared
        # BleedBox stay out, and a sliver left by proportional scaling is
        # covered rather than doubled. Creep takes the artwork's edge along: at
        # the old one the bare strip was mirrored, white on both sides of the cut.
        page = (0.0, 0.0, source_width, source_height)
        area = declared[0] if bleed_target is None and declared is not None else page
        sx, sy, shift = self.pulled
        middle = (source_width / 2, source_height / 2)
        area = _inset(transform_rect(area, (sx, 0, 0, sy, middle[0] * (1 - sx),
                                            middle[1] * (1 - sy))), (shift, 0, shift, 0))
        ink = _intersection(base, transform_rect(area, artwork)) or base
        bleed = _inset(base, (-amount,) * 4)
        left = bottom = 0
        # A BleedBox already refused on this sheet is shown on this sheet. On a
        # grown one it would seem to fit, and the noted areas would be off.
        grows = media_target is None and not problems
        if grows:
            room = MARK_ROOM_MM * MM_TO_PT if self.marks or self.fold_marks else 0
            left, bottom = max(0, room - bleed[0]), max(0, room - bleed[1])
            width = left + max(width, bleed[2] + room)
            height = bottom + max(height, bleed[3] + room)
        fits = min(bleed[0], bleed[1], width - bleed[2], height - bleed[3]) >= -ROUNDING_PT
        if not grows and not fits:
            refuse(problems, tr("Die BleedBox passt nicht in die Blattgröße."),
                   bleed, (0.0, 0.0, width, height))
        shift = (1, 0, 0, 1, left, bottom)
        base, ink, bleed = (transform_rect(box, shift) for box in (base, ink, bleed))
        outer = (0.0, 0.0, width, height)
        if grows or fits:
            bleed = _intersection(bleed, outer) or bleed
        trim = base
        file_trim = self._file_trim(declared)
        if file_trim is not None:
            trim = _intersection(transform_rect(file_trim, _mat_mul(artwork, shift)), base) or base
        if self.trim_size is not None:
            tw = _same_edge(self.trim_size[0], base[2] - base[0])
            th = _same_edge(self.trim_size[1], base[3] - base[1])
            cx, cy = (base[0] + base[2]) / 2, (base[1] + base[3]) / 2
            trim = (cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2)
            if _too_large(tw, bleed[2] - bleed[0]) or _too_large(th, bleed[3] - bleed[1]):
                refuse(problems, tr("Die TrimBox passt nicht in die BleedBox."), trim, bleed)
            else:
                trim = _intersection(trim, bleed)
        marks = strict_marks(trim, bleed, outer, self.marks, problems) if self.marks else ()
        return (width, height), PressLayout(bleed, trim, _mat_mul(artwork, shift), marks, ink)

    def box_geometry(self, width, height, origin, outer_sheet=None, problems=None):
        sheet = (origin[0], origin[1], origin[0] + width, origin[1] + height)
        # Marks may use the slug between the BleedBox and the sheet's outer
        # edge (the MediaBox), while the artwork and trim stay in the box.
        outer = outer_sheet or sheet
        bleed = _inset(sheet, self.bleed)
        if self.bleed_size is not None:
            bw, bh = self.bleed_size
            cx = (bleed[0] + bleed[2]) / 2
            cy = (bleed[1] + bleed[3]) / 2
            bleed = (cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2)
            if _too_large(bw, outer[2] - outer[0]) or _too_large(bh, outer[3] - outer[1]):
                refuse(problems, tr("Die BleedBox passt nicht in die Blattgröße."), bleed, outer)
            else:
                # Only the rounded part; anything further out is refused below.
                bleed = tuple(_same_edge(edge, limit) for edge, limit in zip(bleed, outer))
        if self.trim_offset is not None:
            # A job specified as "A4 plus 3 mm" fixes the finished size and
            # grows bleed outwards. Centre the finished piece on each sheet.
            tw, th = self.trim_size
            x = (sheet[0] + sheet[2] - tw) / 2 + self.trim_offset[0]
            y = (sheet[1] + sheet[3] - th) / 2 - self.trim_offset[1]
            trim = (x, y, x + tw, y + th)
            bleed = _inset(trim, tuple(-edge for edge in self.trim))
        elif self.trim_size is not None:
            tw = _same_edge(self.trim_size[0], bleed[2] - bleed[0])
            th = _same_edge(self.trim_size[1], bleed[3] - bleed[1])
            x = (bleed[0] + bleed[2] - tw) / 2
            y = (bleed[1] + bleed[3] - th) / 2
            trim = (x, y, x + tw, y + th)
            if _too_large(tw, bleed[2] - bleed[0]) or _too_large(th, bleed[3] - bleed[1]):
                refuse(problems, tr("Die TrimBox passt nicht in die BleedBox."), trim, bleed)
            else:
                # Avoid declaring a TrimBox outside BleedBox by a rounding error.
                trim = (max(bleed[0], x), max(bleed[1], y),
                        min(bleed[2], x + tw), min(bleed[3], y + th))
        else:
            trim = _inset(bleed, self.trim)
        # The Beschnitt size fields can grow the BleedBox back into the slug
        # between the chosen area and the sheet, so the containment limit is
        # the sheet, not the area the format selector chose.
        if (min(bleed[2] - bleed[0], bleed[3] - bleed[1]) < 1
                or min(bleed[0] - outer[0], bleed[1] - outer[1],
                       outer[2] - bleed[2], outer[3] - bleed[3]) < -0.001):
            refuse(problems, tr("Die BleedBox liegt außerhalb der gewählten Fläche."), bleed, outer)
        if (min(trim[2] - trim[0], trim[3] - trim[1]) < 1
                or any(delta < -0.001 for delta in (
                    trim[0] - bleed[0], trim[1] - bleed[1],
                    bleed[2] - trim[2], bleed[3] - trim[3]))):
            refuse(problems, tr("Die TrimBox passt nicht in die BleedBox."), trim, bleed)
            if min(trim[2] - trim[0], trim[3] - trim[1]) < 1:
                trim = bleed        # nothing left of it to draw

        segments = strict_marks(trim, bleed, outer, self.marks, problems) if self.marks else []
        return bleed, trim, segments

    def layout(self, width, height, source_width, source_height,
               margins=(0, 0, 0, 0), origin=(0, 0), source_offset=None,
               outer_sheet=None, artwork_area=None, problems=None, file_trim=None):
        # The file's finished size is known once the artwork has its place.
        boxes = self if file_trim is None else replace(self, marks=None)
        bleed, trim, segments = boxes.box_geometry(width, height, origin, outer_sheet, problems)
        frame = bleed
        if self.placement == "safe":
            # Keep even edge-to-edge artwork inside the finished cut. Offsets
            # consume room on one side, so reserve that space before fitting.
            mx = self.safety + abs(self.offset[0])
            my = self.safety + abs(self.offset[1])
            frame = _inset(trim, (mx, my, mx, my))
            if frame[2] <= frame[0] or frame[3] <= frame[1]:
                raise ValueError(tr("Abstand und Versatz sind zu groß für das Endformat."))
        if self.crop_scale and self.placement == "actual":
            # Scale the page contents into the resulting BleedBox, including
            # the size-field adjustments: stretch ignores proportions, cut
            # covers the BleedBox (overflow trimmed), fit contains it (white
            # bands on the short axis).
            bx, by = bleed[0], bleed[1]
            bw, bh = bleed[2] - bx, bleed[3] - by
            ax, ay, ar, at = artwork_area or (0, 0, source_width, source_height)
            aw, ah = ar - ax, at - ay
            sx = bw / aw
            sy = bh / ah
            if self.crop_scale == "cut":
                sx = sy = max(sx, sy)
            elif self.crop_scale == "fit":
                sx = sy = min(sx, sy)
            dx = bx + (bw - aw * sx) / 2 - ax * sx + self.offset[0]
            dy = by + (bh - ah * sy) / 2 - ay * sy - self.offset[1]
        else:
            sx = (frame[2] - frame[0]) / source_width
            sy = (frame[3] - frame[1]) / source_height
            if self.placement in ("fit", "safe"):
                sx = sy = min(sx, sy)
            elif self.placement == "fill":
                sx = sy = max(sx, sy)
            elif self.placement == "actual":
                sx = sy = 1.0
            elif self.placement == "custom":
                sx, sy = self.factors
            if self.placement == "actual" and source_offset is not None:
                # At 100% the source keeps its position inside MediaBox, which
                # is the source page shifted by the MediaBox Ränder.
                dx = source_offset[0] + self.offset[0]
                dy = source_offset[1] - self.offset[1]
            else:
                dx = (frame[0] + frame[2] - source_width * sx) / 2 + self.offset[0]
                dy = (frame[1] + frame[3] - source_height * sy) / 2 - self.offset[1]
                if self.placement == "actual":
                    top, bottom, left, right = margins
                    dx += (right - left) / 2
                    dy += (top - bottom) / 2
        matrix = (sx, 0, 0, sy, dx, dy)
        if (dx >= bleed[2] or dy >= bleed[3] or dx + sx * source_width <= bleed[0]
                or dy + sy * source_height <= bleed[1]):
            refuse(problems, tr("Das Motiv liegt außerhalb der BleedBox."),
                   transform_rect((0, 0, source_width, source_height), matrix), bleed)
        if file_trim is not None:
            moved = transform_rect(file_trim, matrix)
            trim = _intersection(moved, bleed)
            if trim is None:
                refuse(problems, tr("Die TrimBox passt nicht in die BleedBox."), moved, bleed)
                trim = bleed
            if self.marks:
                sheet = outer_sheet or (origin[0], origin[1], origin[0] + width, origin[1] + height)
                segments = strict_marks(trim, bleed, sheet, self.marks, problems)

        return PressLayout(bleed, trim, matrix, segments)


def _inset(box, edges):
    left, top, right, bottom = edges
    return box[0] + left, box[1] + bottom, box[2] - right, box[3] - top


def _fold_marks(x, press, size, problems):
    """Dashed ticks above and below the fold. Outside the bleed if the sheet has
    room there, else in the strip that is cut off."""
    marks = []
    for edge, bleed, limit, out in ((press.trim[3], press.bleed[3], size[1], 1),
                                    (press.trim[1], press.bleed[1], 0, -1)):
        start = bleed + 2 * out
        if (limit - start) * out < 5:
            start = edge + 1 * out
        length = min(12, (limit - start) * out - .3)
        if length < 4:
            refuse(problems, tr("Für Falzmarken über und unter dem Endformat mindestens 2 mm "
                                "Platz lassen."), _inset(press.trim, (0, -6, 0, -6)), (0, 0, *size))
            return ()
        dash = length / 5
        marks.extend((x, start + 2 * i * dash * out, x, start + (2 * i + 1) * dash * out)
                     for i in range(3))
    return marks


@dataclass(frozen=True)
class PagePreparation:
    margins: tuple
    media_target: tuple
    bleed_target: tuple
    boxes: PressBoxes

    @property
    def changes_page(self):
        return bool(self.boxes.has_boxes or self.bleed_target is not None
                    or self.media_target is not None or any(self.margins))

    @property
    def needs_declared_boxes(self):
        return self.bleed_target is None or self.boxes.trim_declared

    def back(self):
        """For the back of a sheet, which is turned over like the page of a
        book: what lies on the left of the front lies on the right."""
        top, bottom, left, right = self.margins
        return replace(self, margins=(top, bottom, right, left))

    def geometry(self, source_width, source_height, declared=None, problems=None):
        size, margins, press = self._geometry(source_width, source_height, declared, problems)
        if not self.boxes.cut_marks:
            press = press._replace(marks=())
        if self.boxes.fold_marks:
            middle = transform_rect((source_width / 2, 0, source_width / 2, 0), press.artwork)[0]
            press = press._replace(marks=(*press.marks, *_fold_marks(
                middle, press, size, problems)))
        return size, margins, press

    def _geometry(self, source_width, source_height, declared, problems):
        """Sheet size, margins and layout. With a `problems` list, what cannot
        be made is added to it and returned as far as it can be drawn."""
        try:
            width, height, edges = resolve_sheet(
                source_width, source_height, self.margins, self.media_target)
            if self.boxes.mirror:
                size, press = self.boxes.mirrored(
                    source_width, source_height, self.margins, self.media_target,
                    self.bleed_target, declared, problems)
                return size, self.margins, press
        except ValueError as exc:
            # No sheet is left at all: the uncut page, all of it at fault.
            page = (0.0, 0.0, source_width, source_height)
            refuse(problems, str(exc), page, (0.0, 0.0, 0.0, 0.0))
            return page[2:], (0, 0, 0, 0), PressLayout(page, page, (1, 0, 0, 1, 0, 0), ())
        press = self.boxes.on_sheet(width, height, source_width, source_height,
                                    edges, self.bleed_target, declared, problems)
        return (width, height), edges, press


def _draws_something(annot):
    """Whether an annotation without an appearance leaves a mark on paper.

    Links and empty form fields do not. Refusing a page for them turned away
    ordinary letters: many programs give every link the print flag.
    """
    kind = str(annot.get("/Subtype", ""))
    if kind in ("/Popup", "/Link"):
        return False
    try:
        left, bottom, right, top = _box_rect(annot["/Rect"])
        if left == right or bottom == top:
            return False        # an invisible signature
    except (IndexError, KeyError, TypeError, ValueError):
        pass
    if kind != "/Widget":
        return True
    looks = annot.get("/MK", {})
    if any(key in looks for key in ("/BC", "/BG", "/CA")):
        return True
    field = annot
    for _ in range(32):
        if "/V" in field:
            return str(field["/V"]) not in ("", "/Off")
        if "/Parent" not in field:
            break
        field = field["/Parent"]
    return False


def _move_annotations(pdf, page, matrix, limit, seen):
    """What stays clickable follows the drawing: links, empty fields, notes."""
    kept = []
    for annot in page.obj.get("/Annots", []):
        try:
            rect = _box_rect(annot["/Rect"])
        except (IndexError, KeyError, TypeError, ValueError):
            kept.append(annot)
            continue
        corners = annot.get("/QuadPoints")
        key = annot.objgen if annot.is_indirect else None
        if key in seen:
            # Copies of a page share their annotations. Each has its own placement.
            rect, corners = seen[key]
            annot = pdf.make_indirect(pikepdf.Dictionary(dict(annot.items())))
        elif key is not None:
            seen[key] = rect, corners
        rect = transform_rect(rect, matrix)
        if annot.get("/Subtype") == "/Link" and _intersection(rect, limit) is None:
            continue            # its text was cut off
        annot["/Rect"] = pikepdf.Array(rect)
        if corners is not None:
            a, b, c, d, e, f = matrix
            values = [float(v) for v in corners]
            annot["/QuadPoints"] = pikepdf.Array(
                [v for x, y in zip(values[::2], values[1::2])
                 for v in (a * x + c * y + e, b * x + d * y + f)])
        kept.append(annot)
    if "/Annots" in page.obj:
        page.obj["/Annots"] = pikepdf.Array(kept)


def _bake_print_appearances(pdf, selected):
    """Put printable stamps/form values through the same transform as ink.

    QPDF flattens at document scope. Temporarily detach unselected pages'
    annotations and restore their original form catalog so they stay editable.
    """
    untouched = []
    has_target_annotations = False
    for index, page in enumerate(pdf.pages):
        annots = page.obj.get("/Annots")
        if not annots:
            continue
        if selected is None or index in selected:
            has_target_annotations = True
        else:
            untouched.append((page, annots))
    if not has_target_annotations:
        return
    acroform = pdf.Root.get("/AcroForm")
    if acroform is not None:
        pdf.generate_appearance_streams()
    for page, _ in untouched:
        del page.obj["/Annots"]
    pdf.flatten_annotations("print")
    # QPDF can leave a printable annotation behind when it has no usable
    # appearance. Its coordinates would not follow the artwork transform,
    # so publishing the page would silently move or lose the printed mark.
    for index, page in enumerate(pdf.pages):
        if selected is not None and index not in selected:
            continue
        for annot in page.obj.get("/Annots", []):
            flags = int(annot.get("/F", 0))
            if flags & 4 and not flags & (1 | 2) and _draws_something(annot):
                raise RuntimeError(tr(
                    "Ausgewählte Stempel oder Markierungen konnten nicht "
                    "für den Druck übernommen werden."))
    for page, annots in untouched:
        page.obj["/Annots"] = annots
    if untouched and acroform is not None:
        # A field may have widgets on multiple pages. Keep the parent if it
        # still has a widget, and drop baked widget entries from its kids.
        widgets = {a.objgen for _, annots in untouched for a in annots
                   if str(a.get("/Subtype")) == "/Widget"}

        def remaining(field):
            kids = field.get("/Kids")
            if kids is not None:
                children = [kid for kid in kids if remaining(kid)]
                field["/Kids"] = pikepdf.Array(children)
                return bool(children)
            return field.objgen in widgets

        acroform["/Fields"] = pikepdf.Array(
            [field for field in acroform.get("/Fields", []) if remaining(field)])
        pdf.Root["/AcroForm"] = acroform


def _mirror_under(pdf, page, form, passes):
    """Draw the reflections of `form` below what is already on the page."""
    # The form may share the page's resources. Adding the form to that same
    # dictionary would make it contain itself, so the page gets a copy. Of its
    # own, not the form's: the page's patterns have been moved, the form's not.
    resources = copy(page.obj.get("/Resources") or form.get("/Resources", pikepdf.Dictionary()))
    xobjects = copy(resources.get("/XObject", pikepdf.Dictionary()))
    number = 0
    while f"/Mirror{number}" in xobjects:
        number += 1
    name = f"/Mirror{number}"
    xobjects[name] = form
    resources["/XObject"] = xobjects
    page.obj["/Resources"] = resources
    # An artifact: assistive technology and text export should not read the
    # page again for every edge.
    ops = ["/Artifact BMC"]
    for matrix, (x0, y0, x1, y1) in passes:
        numbers = " ".join(f"{value:.6f}" for value in matrix)
        ops.append(f"q {x0:.4f} {y0:.4f} {x1 - x0:.4f} {y1 - y0:.4f} re W n "
                   f"{numbers} cm {name} Do Q")
    ops.append("EMC\n")
    page.contents_add(pdf.make_stream("\n".join(ops).encode("latin-1")), prepend=True)


def _page_form(page, visible):
    """The page's drawing as a reusable form in its own user space."""
    # qpdf takes the form's BBox from TrimBox before CropBox, which would cut
    # real bleed off the reflection.
    page.obj["/CropBox"] = page.obj["/TrimBox"] = pikepdf.Array(visible)
    form = page.as_form_xobject(handle_transformations=False)
    # qpdf reads the form's content from the page only when it is needed. By
    # then the page draws this form, and it would contain itself.
    form.write(form.read_bytes())
    return form


def write_press_boxes(src, out, positions, margins, media_target, crop_target, settings, report,
                      *, backs=False, pulled=None, first_marked_only=False):
    """With `backs`, every second page is the back of the one before it.
    `pulled` holds `PressBoxes.pulled` for every page. With `first_marked_only`
    the cut marks go on the first page alone."""
    changed = 0
    preparation = PagePreparation(margins, media_target, crop_target, settings)
    write_boxes = settings.has_boxes or crop_target is not None or settings.trim_declared
    # The default finished-size inset alone is a box edit. Leave the original
    # page coordinates and editable forms intact when no layout edit was made.
    default_trim_only = (all(abs(edge - DEFAULT_TRIM_MM * MM_TO_PT) < .001
                             for edge in settings.trim)
                         and not replace(preparation, boxes=replace(
                             settings, trim=(0, 0, 0, 0))).changes_page)
    directory = os.path.dirname(os.path.abspath(out))
    with tempfile.TemporaryDirectory(prefix=".trimwerk-boxes-", dir=directory) as stage:
        staged = os.path.join(stage, "layout.pdf")
        if not preparation.changes_page:
            # Opening and saving through QPDF rewrites even a job that
            # requests no layout changes. Keep this copy byte-for-byte.
            report.check()
            shutil.copyfile(src, staged)
            report.check()
            replace_file(staged, out)
            return 0
        with pikepdf.open(src) as pdf:
            report.check()
            moved, seen = {}, {}
            if not default_trim_only:
                _bake_print_appearances(pdf, positions)
            for index, page in enumerate(pdf.pages):
                report.check()
                if positions is not None and index not in positions:
                    continue
                declared = (declared_piece_boxes(page)
                            if preparation.needs_declared_boxes
                            else None)
                side = preparation.back() if backs and index % 2 else preparation
                if pulled is not None:
                    side = replace(side, boxes=replace(side.boxes, pulled=pulled[index]))
                if first_marked_only and index:
                    side = replace(side, boxes=replace(side.boxes, cut_marks=False))
                (width, height), _, press = side.geometry(*_visible_size(page), declared=declared)
                bleed, trim, placement, marks, ink = press
                visible = _visible_box(page)
                display = _display_matrix(visible, _inherited_rotate(page))
                if default_trim_only:
                    page.obj["/TrimBox"] = pikepdf.Array(transform_rect(trim, _mat_inv(display)))
                    changed += 1
                    continue
                *mirrors, (_, drawn) = artwork_passes(placement, bleed, ink)
                form = _page_form(page, visible) if mirrors else None
                matrix = _mat_mul(display, placement)
                source_bleed = transform_rect(drawn, _mat_inv(matrix))
                # Clip in original page coordinates, before the move/scale,
                # to both the source CropBox and the new BleedBox.
                clip = (max(visible[0], source_bleed[0]), max(visible[1], source_bleed[1]),
                        min(visible[2], source_bleed[2]), min(visible[3], source_bleed[3]))
                clip = (clip[0], clip[1], max(clip[0], clip[2]), max(clip[1], clip[3]))
                apply_visible_transform(page, pdf, matrix, clip, width, height, moved)
                _move_annotations(pdf, page, matrix, bleed, seen)
                if mirrors:
                    _mirror_under(pdf, page, form, [
                        (_mat_mul(display, reflected), area) for reflected, area in mirrors])
                # The new sheet is measured in points, regardless of the
                # original page's user-space unit. CropBox stays the sheet
                # (MediaBox); the BleedBox section defines /BleedBox inside it.
                if "/UserUnit" in page.obj:
                    del page.obj["/UserUnit"]
                if write_boxes:
                    page.obj["/BleedBox"] = pikepdf.Array(bleed)
                    # Trim defaults to CropBox in PDF. Write it explicitly even
                    # with zero insets so it follows the smaller BleedBox.
                    page.obj["/TrimBox"] = pikepdf.Array(trim)
                if marks:
                    page.contents_add(pdf.make_stream(_crop_mark_stream(marks)))
                changed += 1
            report.check()
            pdf.save(staged)
        report.check()
        replace_file(staged, out)
    return changed
