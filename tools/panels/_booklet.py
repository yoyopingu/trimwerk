"""
The opened sheet of a booklet: two pages side by side, as if they were one.

The box sections of Layout then apply to that sheet exactly as they do to a page
in Scale/Crop. A booklet is cut after folding, so bleed, finished size and marks
belong to both pages together.
"""
import os
import tempfile
from dataclasses import dataclass

import pikepdf

from tools.i18n import tr
from tools.pagebox import (_display_matrix, _mat_mul,
                           _visible_size, transform_rect)
from tools.panels._imposition import _booklet_sides, _flatten_annots, form_factory
from tools.panels._press_boxes import (PagePreparation, _intersection, declared_piece_boxes,
                                       write_press_boxes)
from tools.pdf_layers import carry_colour, carry_layers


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
    """Where the pages lie on the opened sheet. `pages` holds (size, bleed, trim)
    of every page. The finished pages meet at the fold; what a file has outside
    its finished size stays on the outer edges."""

    def __init__(self, pages, binding):
        self._pages, self._binding = pages, binding
        self._cell = tuple(max(trim[axis + 2] - trim[axis] for _, _, trim in pages)
                           for axis in (0, 1))
        slug = [0.0, 0.0]
        bleed = [0.0, 0.0]
        for index, (size, bleed_box, _) in enumerate(pages):
            matrix = self._centred(index)
            for box, most in (((0, 0, *size), slug), (bleed_box, bleed)):
                box = transform_rect(box, matrix)
                for axis in (0, 1):
                    # The same on every side, so that the fold stays in the middle.
                    half = self._cell[axis] / 2
                    most[axis] = max(most[axis], -box[axis] - half, box[axis + 2] - half)
        self._slug = slug
        width, height = 2 * self._cell[0] + 2 * slug[0], self._cell[1] + 2 * slug[1]
        self.size = width, height
        self.trim = slug[0], slug[1], width - slug[0], height - slug[1]
        self.bleed = tuple(edge + sign * bleed[axis] for edge, sign, axis in zip(
            self.trim, (-1, -1, 1, 1), (0, 1, 0, 1)))

    @property
    def declared(self):
        return self.bleed, self.trim

    def _centred(self, index):
        """Puts the finished page around the origin."""
        x0, y0, x1, y1 = self._pages[index][2]
        scale = (min(self._cell[0] / (x1 - x0), self._cell[1] / (y1 - y0))
                 if self._binding.same_size else 1.0)
        return scale, 0, 0, scale, -scale * (x0 + x1) / 2, -scale * (y0 + y1) / 2

    def pulled(self, creep):
        """(x scale, y scale, shift) that creep gives each half: the scales are
        about the fold and the middle of the sheet, the shift is to the fold."""
        if self._binding.creep_fit == "cut":
            return 1.0, 1.0, creep
        narrower = (self._cell[0] - creep) / self._cell[0]
        return narrower, narrower if self._binding.creep_fit == "fit" else 1.0, 0

    def place(self, index, half, creep=0):
        """(matrix, clip) of a page on the left (0) or right (1) half."""
        width, height = self.size
        sx, sy, shift = self.pulled(creep)
        x = width / 2 + (1 if half else -1) * (self._cell[0] * sx / 2 - shift)
        clip = (0, 0, width / 2, height) if half == 0 else (width / 2, 0, width, height)
        return _mat_mul(self._centred(index), (sx, 0, 0, sy, x, height / 2)), clip

    def passes(self, index, half, creep, sheet_passes):
        """The page once for every time the opened sheet is drawn."""
        matrix, clip = self.place(index, half, creep)
        result = []
        for sheet_matrix, area in sheet_passes:
            shown = _intersection(transform_rect(clip, sheet_matrix), area)
            if shown is not None:
                result.append((_mat_mul(matrix, sheet_matrix), shown))
        return result


def write_booklet(src, out, preparation: PagePreparation, binding, report):
    """First the opened sheets, then the boxes on them, as Scale/Crop does it."""
    with tempfile.TemporaryDirectory(prefix=".trimwerk-booklet-",
                                     dir=os.path.dirname(os.path.abspath(out))) as stage:
        opened = os.path.join(stage, "opened.pdf")
        placed, pulled = _write_spreads(src, opened, binding, report)
        sides = len(pulled)
        write_press_boxes(opened, out, None, preparation.margins, preparation.media_target,
                          preparation.bleed_target, preparation.boxes, report, backs=True,
                          pulled=pulled,
                          # The folded stack is cut as one, with the cover on top.
                          first_marked_only=True)
    return out, tr("Broschüre: {p0} Seiten auf {p1} Blattseiten.").format(p0=placed, p1=sides)


def _write_spreads(src, out, binding, report):
    report.check()
    with pikepdf.open(src) as doc, pikepdf.new() as sheets:
        if not len(doc.pages):
            raise ValueError(tr("Die PDF hat keine Seiten."))
        spread = Spread([(_visible_size(page), *declared_piece_boxes(page))
                         for page in doc.pages], binding)
        _flatten_annots(doc)
        form_for = form_factory(doc)
        sides = binding.sides(len(doc.pages))
        placed = 0
        for number, side in enumerate(sides):
            report.check()
            report(f"{tr('Blatt')} {number + 1} / {len(sides)} …")
            sheet = sheets.add_blank_page(page_size=spread.size)
            sheet.obj["/BleedBox"] = pikepdf.Array(spread.bleed)
            sheet.obj["/TrimBox"] = pikepdf.Array(spread.trim)
            for half, index in enumerate(side):
                if index is None:
                    continue
                form, box, rotation = form_for(index)
                matrix, (x0, y0, x1, y1) = spread.place(index, half, binding.creep(number))
                # The form turns itself but does not come back to the origin.
                shift = _display_matrix(box, rotation)[4:]
                numbers = " ".join(f"{value:.6f}" for value in _mat_mul((1, 0, 0, 1, *shift), matrix))
                name = sheet.add_resource(form, pikepdf.Name.XObject, prefix="Imp")
                sheet.contents_add(sheets.make_stream(
                    f"q {x0:.4f} {y0:.4f} {x1 - x0:.4f} {y1 - y0:.4f} re W n "
                    f"{numbers} cm {name} Do Q\n".encode("latin-1")))
                placed += 1
            sheet.contents_coalesce()
        carry_layers(doc, sheets)
        carry_colour(doc, sheets)
        report(tr("Schreibe Datei …"))
        report.check()
        sheets.save(out)
    return placed, [spread.pulled(binding.creep(number)) for number in range(len(sides))]
