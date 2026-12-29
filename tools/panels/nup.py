"""N-Up ordering, placement and vector output shared with the print dialog."""
import math
import os
import tempfile
from dataclasses import dataclass, replace

import pikepdf

from tools.i18n import tr
from tools.pagebox import (_display_matrix, _mat_mul, _visible_size, is_quarter_turned,
                           transform_rect)
from tools.pdf_layers import carry_colour, carry_layers
from tools.panels._cropmarks import (_crop_mark_segments, _crop_mark_stream, _mark_clear,
                                   _trim_mark_segments)
from tools.panels._imposition import (_slot_placement, _flatten_annots,
                                      form_factory, require_source_page)
from tools.panels._press_boxes import (ROUNDING_PT, UNCHANGED, PagePreparation, SheetPaper,
                                       _inset, _intersection, artwork_passes,
                                       declared_piece_boxes, prepared_page, refuse,
                                       refuse_small_sheet)
from tools.paper import MM_TO_PT
from tools.publish import replace_file
from tools.render.document_cache import _stat_key


# In which order the source pages go onto the sheets. In the double-sided ones two
# source pages after each other are the front and back of one piece.
SEQUENCE, REPEAT, STACK, STACK_DUPLEX, SEQUENCE_DUPLEX, REPEAT_DUPLEX = range(6)
DUPLEX = {SEQUENCE: SEQUENCE_DUPLEX, REPEAT: REPEAT_DUPLEX, STACK: STACK_DUPLEX}
MAX_GRID = 25
_SMALLEST_CELL_PT = 5 * MM_TO_PT


def _nup_sheet_count(n_pages, n_slot, mode):
    if mode == REPEAT:
        return n_pages
    if mode == REPEAT_DUPLEX:
        return 2 * math.ceil(n_pages / 2)
    if mode in (STACK_DUPLEX, SEQUENCE_DUPLEX):
        return 2 * math.ceil(n_pages / (2 * n_slot))
    return math.ceil(n_pages / n_slot)


def _nup_sheet_pages(n_pages, n_slot, mode, sheet, cols=None):
    """Share source ordering between preview and export.

    Cut-and-stack deals consecutive runs into separate piles, in reading order
    across the grid. Padding belongs at the end of those runs, not at the end
    of a sequential sheet list, or cutting an uneven job scrambles its order.
    The double-sided modes pair consecutive source pages on each physical piece;
    their back slots mirror each row, for a sheet turned over like a page.
    Repeat mode fills every slot; sequential mode leaves unused slots blank.
    """
    if mode == 1:
        return [sheet] * n_slot
    sheets = _nup_sheet_count(n_pages, n_slot, mode)
    if mode >= STACK_DUPLEX:
        physical_sheets = sheets // 2
        side = sheet % 2
        physical_sheet = sheet // 2
        cols = cols or n_slot
        if n_slot % cols:
            cols = n_slot
        pages = []
        for slot in range(n_slot):
            pile = slot
            if side:
                row, col = divmod(slot, cols)
                pile = row * cols + cols - 1 - col
            piece = {STACK_DUPLEX: pile * physical_sheets + physical_sheet,
                     SEQUENCE_DUPLEX: physical_sheet * n_slot + pile,
                     REPEAT_DUPLEX: physical_sheet}[mode]
            page = 2 * piece + side
            pages.append(page if page < n_pages else None)
        return pages
    pages = [(slot * sheets + sheet if mode == 2 else sheet * n_slot + slot)
             for slot in range(n_slot)]
    return [page if page < n_pages else None for page in pages]


def _nup_sheet_of(position, n_pages, n_slot, mode):
    """The first sheet side _nup_sheet_pages() puts this page on."""
    if mode == 0:
        return position // n_slot
    if mode in (REPEAT, REPEAT_DUPLEX):
        return position
    if mode == SEQUENCE_DUPLEX:
        return 2 * (position // 2 // n_slot) + position % 2
    sheets = _nup_sheet_count(n_pages, n_slot, mode)
    if mode == STACK_DUPLEX:
        return 2 * (position // 2 % (sheets // 2)) + position % 2
    return position % sheets


def _nup_slot_rects(params, n_slot):
    """The (x0, y0, x1, y1) rectangle (PDF points, origin bottom-left) of every
    slot on a sheet. Pages fit inside these cells; crop marks follow the
    actual placed page rectangles instead of the cells' blank padding."""
    (out_w, out_h, mt, mb, ml, mr, gh, gv, slot_w, slot_h, cols, rows) = params
    rects = []
    for slot_i in range(n_slot):
        col_i = slot_i % cols; row_i = slot_i // cols
        x0 = ml + col_i * (slot_w + gh)
        y0 = out_h - mt - (row_i + 1) * slot_h - row_i * gv
        rects.append((x0, y0, x0 + slot_w, y0 + slot_h))
    return rects


def _nup_page_rect(width, height, slot, fixed_scale=None):
    """Placed page edges, using the same fit/centering as the PDF transform."""
    scale, x, y = _slot_placement((0.0, 0.0, width, height), 0, slot,
                                fixed_scale=fixed_scale)
    return x, y, x + width * scale, y + height * scale


def turn_matrix(size, angle):
    """Turns an area of `size` clockwise and puts it back at the origin."""
    return _display_matrix((0.0, 0.0, *size), angle)


@dataclass(frozen=True)
class NUpPage:
    size: tuple
    artwork: tuple
    clip: tuple
    bleed: tuple
    trim: tuple
    ink: tuple = None       # see PressLayout
    problems: tuple = ()    # in the coordinates of the prepared page

    def turned(self, angle):
        """The same piece turned clockwise by 90, 180 or 270 degrees."""
        if not angle:
            return self
        matrix = turn_matrix(self.size, angle)
        boxes = {name: transform_rect(box, matrix) if box is not None else None
                 for name, box in (("clip", self.clip), ("bleed", self.bleed),
                                   ("trim", self.trim), ("ink", self.ink))}
        return replace(self, size=self.size[::-1] if is_quarter_turned(angle) else self.size,
                       artwork=_mat_mul(self.artwork, matrix),
                       problems=tuple(problem.moved(matrix) for problem in self.problems), **boxes)


@dataclass(frozen=True)
class PlacedPiece:
    page: tuple
    artwork: tuple
    clip: tuple
    bleed: tuple
    trim: tuple
    ink: tuple = None


@dataclass(frozen=True)
class NUpLayout:
    params: tuple
    fit: bool               # pages scaled to their cells, else at their own size
    mark_pattern: str       # cut marks of every piece, or None
    turn: int = 0           # degrees clockwise each piece is turned by

    def back(self):
        """The same sheet seen from behind, turned over like the page of a
        book: what is 20 mm from the left on the front is 20 mm from the right
        here. A piece on its side has its top at the other side, too."""
        width, height, top, bottom, left, right, *rest = self.params
        return replace(self, params=(width, height, top, bottom, right, left, *rest),
                       turn=-self.turn % 360)

    @property
    def size(self):
        return self.params[:2]

    @property
    def slots(self):
        cols, rows = self.params[-2:]
        return _nup_slot_rects(self.params, cols * rows)

    def page_rect(self, size, slot):
        return _nup_page_rect(*size, slot, None if self.fit else 1.0)

    def place(self, page, slot, problems=None):
        page = page.turned(self.turn)
        pw, ph = page.size
        x0, y0, x1, y1 = self.page_rect(page.size, slot)
        matrix = ((x1 - x0) / pw, 0, 0, (y1 - y0) / ph, x0, y0)
        if problems is not None:
            problems.extend(problem.moved(matrix) for problem in page.problems)
        return PlacedPiece(
            _intersection((x0, y0, x1, y1), slot),
            _mat_mul(page.artwork, matrix),
            _intersection(transform_rect(page.clip, matrix), slot),
            _intersection(transform_rect(page.bleed, matrix), slot),
            _intersection(transform_rect(page.trim, matrix), slot),
            # Not cut to the slot: its edges are where the artwork is mirrored.
            transform_rect(page.ink, matrix) if page.ink is not None else None)

    def marks(self, pieces):
        if self.mark_pattern is None:
            return ()
        # The free paper of a page may leave no room for a tick. Never draw a
        # piece mark over neighbouring artwork or outside the physical sheet.
        stock = (0, 0, *self.size)
        marks = []
        for i, piece in enumerate(pieces):
            if piece.trim is None or piece.bleed is None:
                continue
            others = [other.clip for j, other in enumerate(pieces)
                      if i != j and other.clip is not None]
            segments = _trim_mark_segments(piece.trim, piece.bleed, stock,
                                           self.mark_pattern, strict=False, obstacles=others)
            marks.extend(segment for segment in segments if _mark_clear(segment, stock, others))
        return tuple(marks)


@dataclass(frozen=True)
class NUpSettings:
    """The prepared pages lie edge to edge as a grid, and `paper` is the sheet
    around it. Space between them is paper added to each page in Scale/Crop."""
    cols: int
    rows: int
    order: int = SEQUENCE
    paper: SheetPaper = SheetPaper()
    edge: float = 0         # stays free on a chosen paper, all around
    fit: bool = False       # pages scaled so that the grid fills a chosen paper
    fill: bool = False      # as many as fit on it: grid and turn follow
    marks: str = None       # pattern of the cut marks
    preparation: PagePreparation = UNCHANGED
    turned: bool = False    # pieces lie on their side, set by filled()

    @property
    def cells(self):
        return self.cols * self.rows

    @property
    def duplex(self):
        return self.order >= STACK_DUPLEX

    @property
    def scales(self):
        return self.fit and self.paper.fixed

    def filled(self, width, height):
        """With `fill`, the grid that puts the most pieces of this size on the
        paper at 100 %, upright or on their side."""
        if not self.fill or not self.paper.fixed or self.fit:
            return self
        room = [side - 2 * self.edge for side in self.paper.target[1]]

        def grid(size):
            return [max(0, min(MAX_GRID, math.floor((space + ROUNDING_PT) / side)))
                    for space, side in zip(room, size)]

        upright, on_side = grid((width, height)), grid((height, width))
        turned = math.prod(on_side) > math.prod(upright)
        cols, rows = on_side if turned else upright
        # Not even one fits: one is shown, and refused with the size it needs.
        return replace(self, cols=max(1, cols), rows=max(1, rows), turned=turned)

    def source_page(self, size, declared, *, tolerant=False):
        problems = [] if tolerant else None
        size, press = prepared_page(self.preparation, size, declared, problems)
        return NUpPage(size, press.artwork, press.bleed, press.bleed, press.trim, press.ink,
                       tuple(problems or ()))

    def grid_size(self, piece):
        """What the pages cover together. `piece` is the size of the largest."""
        if self.scales:
            return tuple(side - 2 * self.edge for side in self.paper.target[1])
        width, height = piece[::-1] if self.turned else piece
        return self.cols * width, self.rows * height

    def layout(self, piece, problems=None):
        width, height = self.grid_size(piece)
        if self.scales and min(width / self.cols, height / self.rows) < _SMALLEST_CELL_PT:
            sheet = (0.0, 0.0, *self.paper.target[1])
            refuse(problems, tr("Mindestrand zu groß — kein Platz für Inhalt."), sheet, (0.0,) * 4)
            # Keep the pages on show, without the edge that leaves no room.
            width, height = sheet[2:]
        out_w, out_h, (top, bottom, left, right) = self.paper.around(width, height, problems)
        top, bottom, left, right = (-edge for edge in (top, bottom, left, right))
        if self.paper.target is not None and not self.scales:
            edge = self.edge if self.paper.fixed else 0
            if min(top + bottom, left + right) < 2 * edge - ROUNDING_PT:
                refuse_small_sheet(problems, (left, bottom, out_w - right, out_h - top),
                                   _inset((0, 0, out_w, out_h), (edge,) * 4),
                                   width + 2 * edge, height + 2 * edge)
        params = (out_w, out_h, top, bottom, left, right, 0, 0,
                  width / self.cols, height / self.rows, self.cols, self.rows)
        return NUpLayout(params, self.scales, self.marks, 90 if self.turned else 0)


def write_nup(src, out, pages, settings, report):
    """Measure and validate the captured view before replacing any output."""
    report.check()
    revision = _stat_key(src)
    if revision is None:
        raise ValueError(tr("Eine Quelldatei wurde während der Vorbereitung geändert."))
    with pikepdf.open(src) as pdf:
        pages = list(pages)
        if not pages:
            raise ValueError(tr("Keine Seiten ausgewählt."))
        for index in pages:
            require_source_page(index, len(pdf.pages))
        sources = {}
        for index in dict.fromkeys(pages):
            report.check()
            page = pdf.pages[index]
            sources[index] = settings.source_page(_visible_size(page), declared_piece_boxes(page))
        largest = tuple(max(source.size[axis] for source in sources.values()) for axis in (0, 1))
        settings = settings.filled(*largest)
        layout = settings.layout(largest)
    cells = settings.cells
    positions = [pages[i] if i is not None else None
                 for sheet in range(_nup_sheet_count(len(pages), cells, settings.order))
                 for i in _nup_sheet_pages(len(pages), cells, settings.order, sheet,
                                           settings.cols)]
    with tempfile.TemporaryDirectory(prefix=".trimwerk-nup-",
                                     dir=os.path.dirname(os.path.abspath(out))) as temp:
        staged = os.path.join(temp, "layout.pdf")
        _, summary = _build_nup(src, staged, positions, layout.params, cells, report,
                                layout=layout, sources=sources,
                                duplex=settings.duplex)
        report.check()
        # Measurement and imposition open the file separately. A replacement
        # between them could apply one document's boxes to another's artwork.
        if _stat_key(src) != revision:
            raise ValueError(tr("Eine Quelldatei wurde während der Vorbereitung geändert."))
        replace_file(staged, out)
    return out, summary


def _build_nup(src, out, src_pages, params, n_slot, report, crop_marks=False,
               fixed_scale=None, border=False, layout=None, sources=None,
               sheet_progress=None, duplex=False):
    """Build the N-Up PDF on a worker thread (via BasePanel.run_async).

    Each source page becomes a Form XObject that is scaled to fit its slot,
    keeping its aspect ratio, and centred there — or, with `fixed_scale=1.0`,
    placed at its own size and centred without being resized at all. `border`
    strokes a hairline around each occupied slot (the print dialog's
    Seitenrahmen). Faster than pypdf's ``merge_transformed_page`` on
    vector-heavy pages (which parses + decompresses every content stream —
    ~30s and a 10× larger output for a dense 4-page file vs ~0.5s here) and
    keeps the source content compressed. Only plain data crosses the thread
    boundary."""
    with pikepdf.open(src) as src_doc, pikepdf.new() as out_doc:
        summary = _write_nup_sheets(src_doc, out_doc, src_pages, params, n_slot, report,
                                    crop_marks, fixed_scale, border, layout, sources,
                                    sheet_progress, duplex)
        carry_layers(src_doc, out_doc)
        carry_colour(src_doc, out_doc)
        report(tr("Schreibe Datei …"))
        report.check()
        out_doc.save(out)
    return out, summary


def _write_nup_sheets(src_doc, out_doc, src_pages, params, n_slot, report,
                      crop_marks, fixed_scale, border, layout, sources,
                      sheet_progress=None, duplex=False):
    (out_w, out_h, mt, mb, ml, mr, gh, gv, slot_w, slot_h, cols, rows) = params
    report.check()
    _flatten_annots(src_doc)
    rects = _nup_slot_rects(params, n_slot)
    faces = ((layout, rects), (layout.back(), layout.back().slots)) if duplex else ()

    # One Form XObject per used source page, built once and reused across
    # slots and sheets — see form_factory's docstring for what it pins down.
    _form_for = form_factory(src_doc)

    # Marks depend on each occupied page, not the grid: fitting can leave
    # padding inside a cell, and mixed-size sheets have different trim edges.
    n_sheets = math.ceil(len(src_pages) / n_slot)
    placed   = 0
    for sheet_i in range(n_sheets):
        if faces:
            layout, rects = faces[sheet_i % 2]
        report.check()
        report(f"{tr('Blatt')} {sheet_i+1} / {n_sheets} …")
        if sheet_progress is not None:
            sheet_progress(sheet_i, n_sheets, 0)
        sheet = out_doc.add_blank_page(page_size=(out_w, out_h))
        if layout is not None:
            sheet.obj["/CropBox"] = sheet.mediabox
        mark_rects = []
        pieces = []
        names = {}   # one resource name per page, even when it fills several slots
        for slot_i in range(n_slot):
            page_i = sheet_i * n_slot + slot_i
            if page_i >= len(src_pages): break
            src_pi = src_pages[page_i]
            if src_pi is None: continue
            require_source_page(src_pi, len(src_doc.pages))
            fx, box, rot = _form_for(src_pi)
            slot = rects[slot_i]
            if layout is None:
                s, tx, ty = _slot_placement(box, rot, slot, fixed_scale=fixed_scale)
                passes = [((s, 0, 0, s, tx, ty), None)]
                if crop_marks:
                    mark_rects.append(_nup_page_rect(*_visible_size(src_doc.pages[src_pi]),
                                                     slot, fixed_scale))
            else:
                piece = layout.place(sources[src_pi], slot)
                pieces.append(piece)
                if piece.clip is None:
                    placed += 1
                    continue
                _, _, _, _, dx, dy = _display_matrix(box, rot)
                passes = [(_mat_mul((1, 0, 0, 1, dx, dy), matrix), area) for matrix, area
                          in artwork_passes(piece.artwork, piece.clip, piece.ink)]
            if src_pi not in names:
                names[src_pi] = sheet.add_resource(fx, pikepdf.Name.XObject, prefix="NUp")
            name = names[src_pi]
            for (a, b, c, d, e, f), area in passes:
                clip = ""
                if area is not None:
                    x0, y0, x1, y1 = area
                    clip = f"{x0:.6f} {y0:.6f} {x1-x0:.6f} {y1-y0:.6f} re W n "
                sheet.contents_add(out_doc.make_stream(
                    f"q {clip}{a:.6f} {b:g} {c:g} {d:.6f} {e:.6f} {f:.6f} cm {name} Do Q\n".encode("latin-1")))
            if border:
                x0, y0, x1, y1 = rects[slot_i]
                sheet.contents_add(out_doc.make_stream(
                    (f"q 0 0 0 1 K 0.4 w {x0:.2f} {y0:.2f} "
                     f"{x1 - x0:.2f} {y1 - y0:.2f} re S Q\n").encode("latin-1")))
            placed += 1
        marks = layout.marks(pieces) if layout is not None else _crop_mark_segments(mark_rects)
        if marks:
            sheet.contents_add(out_doc.make_stream(_crop_mark_stream(marks)))
        sheet.contents_coalesce()
        if sheet_progress is not None:
            sheet_progress(sheet_i, n_sheets, 1)
    return tr('Fertig. {p0} Seiten auf {p1} Blatt ({p2}×{p3}).').format(
        p0=placed, p1=n_sheets, p2=cols, p3=rows)
