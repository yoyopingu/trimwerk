"""
The opened sheet of a booklet: two pages side by side.

Every page comes as Scale/Crop leaves it. The finished pages meet at the fold. A
booklet is cut after folding, so what lies around the finished size, bleed and
added paper, counts on the three outer sides only.
"""
import os
import tempfile
from dataclasses import dataclass, replace

import pikepdf

from tools.i18n import tr
from tools.pagebox import _display_matrix, _mat_mul, _visible_size, transform_rect
from tools.panels._cropmarks import _crop_mark_stream, _trim_mark_segments
from tools.panels._imposition import _booklet_sides, _flatten_annots, form_factory
from tools.panels._press_boxes import (ROUNDING_PT, PagePreparation, PressLayout,
                                       SheetPaper, _inset, _intersection, artwork_passes,
                                       declared_piece_boxes, prepared_page, refuse,
                                       refuse_small_sheet)
from tools.pdf_layers import carry_colour, carry_layers
from tools.publish import replace_file


@dataclass(frozen=True)
class Binding:
    right: bool = False
    sheets_per_section: int = None      # None: all sheets inside each other
    same_size: bool = True              # scale smaller pages up to the largest
    thickness: float = 0                # of the paper in points; 0 for no creep
    # What keeps a page that creeps to the fold on its half: "stretch" narrows
    # it, "fit" shrinks it, "cut" moves it and loses what crosses the fold.
    creep_fit: str = "stretch"

    def sides(self, n_pages):
        return _booklet_sides(n_pages, self.sheets_per_section, self.right)

    def creep(self, side):
        """How far the pages of this sheet side move towards the fold. Folded
        inside others, a sheet sticks out by their thickness and is cut shorter."""
        sheet = side // 2
        return self.thickness * (sheet % self.sheets_per_section
                                 if self.sheets_per_section else sheet)


class Spread:
    """Where the pages lie on the opened sheet. `pages` holds (size, PressLayout)
    of every page, as `prepared_page()` returns them."""

    def __init__(self, pages, binding):
        self._pages, self._binding = pages, binding
        self._cell = tuple(max(press.trim[axis + 2] - press.trim[axis] for _, press in pages)
                           for axis in (0, 1))
        # How far the pages reach from the fold and from the middle of the sheet.
        # The same on both halves, so that the fold stays in the middle.
        page, bleed, trim = [0.0, 0.0], [0.0, 0.0], [0.0, 0.0]
        for side in binding.sides(len(pages)):
            for half, index in enumerate(side):
                if index is None:
                    continue
                size, press = pages[index]
                matrix = self._at_fold(index, half)
                for box, reach in (((0, 0, *size), page), (press.bleed, bleed), (press.trim, trim)):
                    x0, y0, x1, y1 = transform_rect(box, matrix)
                    reach[0] = max(reach[0], x1 if half else -x0)
                    reach[1] = max(reach[1], y1, -y0)
        self.size = 2 * page[0], 2 * page[1]
        self.bleed, self.trim = (
            (page[0] - x, page[1] - y, page[0] + x, page[1] + y) for x, y in (bleed, trim))

    def _at_fold(self, index, half):
        """Puts the inner edge of the finished page on x = 0, its middle on y = 0."""
        x0, y0, x1, y1 = self._pages[index][1].trim
        scale = (min(self._cell[0] / (x1 - x0), self._cell[1] / (y1 - y0))
                 if self._binding.same_size else 1.0)
        return scale, 0, 0, scale, -scale * (x0 if half else x1), -scale * (y0 + y1) / 2

    def pulled(self, creep):
        """(x scale, y scale, shift) that creep gives each half: the scales are
        about the fold and the middle of the sheet, the shift is to the fold."""
        if self._binding.creep_fit == "cut":
            return 1.0, 1.0, creep
        narrower = (self._cell[0] - creep) / self._cell[0]
        return narrower, narrower if self._binding.creep_fit == "fit" else 1.0, 0

    def passes(self, index, half, creep, sheet=(1, 0, 0, 1, 0, 0)):
        """(matrix, clip) for every time the page is drawn, bottom first. `sheet`
        takes the spread to the paper it lies on."""
        press = self._pages[index][1]
        sx, sy, shift = self.pulled(creep)
        width, height = self.size
        at_fold = self._at_fold(index, half)
        matrix = _mat_mul(at_fold, (
            sx, 0, 0, sy, width / 2 + (-shift if half else shift), height / 2))
        clip = press.bleed
        if press.ink is not None:
            # Creep draws in the content, never the boxes. Reflect further out,
            # or the bleed becomes as much narrower as the page was moved.
            x0, y0, x1, y1 = transform_rect(clip, at_fold)
            scale = at_fold[0]
            sides = ((x1 / sx - x1 + shift) / scale if half else 0,
                     (-x0 / sx + x0 + shift) / scale if not half else 0)
            top, bottom = (y1 / sy - y1) / scale, (-y0 / sy + y0) / scale
            clip = _inset(clip, (-sides[1], -top, -sides[0], -bottom))
        own_half = (width / 2, 0, width, height) if half else (0, 0, width / 2, height)
        result = []
        for drawn, area in artwork_passes(press.artwork, clip, press.ink):
            shown = _intersection(transform_rect(area, matrix), own_half)
            if shown is not None:
                result.append((_mat_mul(_mat_mul(drawn, matrix), sheet),
                               transform_rect(shown, sheet)))
        return result


@dataclass(frozen=True)
class BookletSheet:
    """The paper under the spread, and the marks on it."""
    paper: SheetPaper = SheetPaper()
    marks: str = None           # the pattern of the cut marks
    fold_marks: bool = False

    def place(self, spread, side, problems=None):
        """((width, height), PressLayout) of one side of a sheet."""
        paper = self.paper
        if side % 2:
            # Turned over like the page of a book: what lies on the left of the
            # front lies on the right of its back.
            top, bottom, left, right = paper.margins
            paper = replace(paper, margins=(top, bottom, right, left))
        width, height, edges = paper.around(*spread.size, problems)
        sheet = (0.0, 0.0, width, height)
        matrix = (1, 0, 0, 1, -edges[2], -edges[1])
        bleed, trim = (transform_rect(box, matrix) for box in (spread.bleed, spread.trim))
        if min(trim[0], trim[1], width - trim[2], height - trim[3]) < -ROUNDING_PT:
            refuse_small_sheet(problems, trim, sheet, trim[2] - trim[0], trim[3] - trim[1])
        else:
            bleed, trim = _intersection(bleed, sheet), _intersection(trim, sheet)
        press = PressLayout(bleed, trim, matrix, ())
        if problems:
            return (width, height), press
        marks = []
        if self.marks and not side:
            # The folded stack is cut as one, with the cover on top.
            marks.extend(_trim_mark_segments(trim, bleed, sheet, self.marks, strict=False))
        if self.fold_marks:
            marks.extend(_fold_marks(matrix[4] + spread.size[0] / 2, press, (width, height), problems))
        return (width, height), press._replace(marks=tuple(marks))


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


def write_booklet(src, out, preparation: PagePreparation, sheet: BookletSheet, binding, report):
    with tempfile.TemporaryDirectory(prefix=".trimwerk-booklet-",
                                     dir=os.path.dirname(os.path.abspath(out))) as stage:
        staged = os.path.join(stage, "booklet.pdf")
        placed, sides = _write_sheets(src, staged, preparation, sheet, binding, report)
        report.check()
        replace_file(staged, out)
    return out, tr("Broschüre: {p0} Seiten auf {p1} Blattseiten.").format(p0=placed, p1=sides)


def _write_sheets(src, out, preparation, paper, binding, report):
    report.check()
    with pikepdf.open(src) as doc, pikepdf.new() as sheets:
        if not len(doc.pages):
            raise ValueError(tr("Die PDF hat keine Seiten."))
        spread = Spread([prepared_page(preparation, _visible_size(page), declared_piece_boxes(page))
                         for page in doc.pages], binding)
        sides = binding.sides(len(doc.pages))
        # Every side of the same kind is laid out alike; refuse before the work.
        layouts = [paper.place(spread, side) for side in range(min(3, len(sides)))]
        _flatten_annots(doc)
        form_for = form_factory(doc)
        placed = 0
        for number, side in enumerate(sides):
            report.check()
            report(f"{tr('Blatt')} {number + 1} / {len(sides)} …")
            size, press = layouts[number if number < 2 else 1 if number % 2 else 2]
            sheet = sheets.add_blank_page(page_size=size)
            sheet.obj["/CropBox"] = sheet.mediabox
            sheet.obj["/BleedBox"] = pikepdf.Array(press.bleed)
            sheet.obj["/TrimBox"] = pikepdf.Array(press.trim)
            for half, index in enumerate(side):
                if index is None:
                    continue
                form, box, rotation = form_for(index)
                # The form turns itself but does not come back to the origin.
                shift = _display_matrix(box, rotation)[4:]
                name = sheet.add_resource(form, pikepdf.Name.XObject, prefix="Imp")
                for matrix, area in spread.passes(index, half, binding.creep(number), press.artwork):
                    shown = _intersection(area, (0.0, 0.0, *size))
                    if shown is None:
                        continue
                    x0, y0, x1, y1 = shown
                    numbers = " ".join(
                        f"{value:.6f}" for value in _mat_mul((1, 0, 0, 1, *shift), matrix))
                    sheet.contents_add(sheets.make_stream(
                        f"q {x0:.4f} {y0:.4f} {x1 - x0:.4f} {y1 - y0:.4f} re W n "
                        f"{numbers} cm {name} Do Q\n".encode("latin-1")))
                placed += 1
            if press.marks:
                sheet.contents_add(sheets.make_stream(_crop_mark_stream(press.marks)))
            sheet.contents_coalesce()
        carry_layers(doc, sheets)
        carry_colour(doc, sheets)
        report(tr("Schreibe Datei …"))
        report.check()
        sheets.save(out)
    return placed, len(sides)
