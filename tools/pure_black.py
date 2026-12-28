"""
Black that stays black when a page is turned grey.

Ghostscript converts every colour through ICC profiles. For a photo that is
right. For black it is not: black ink alone is not the darkest thing a press can
do, so K 100 % came out as 87.5 % grey. A printer draws that with dots, and small
text loses its edges. The same happened to K 50 % (42 %), and to text in the
near-black that Word and Adobe programs write. Spot colours were not converted at
all: pdfwrite keeps the plate and only makes its stand-in colour grey.

So this module works on both sides of Ghostscript:

* `blacken()` before it. A colour made of black ink alone becomes the same
  amount of grey, and text that is nearly black becomes black. Ghostscript
  leaves grey as it is, and then has only real colours left to convert.
* `flatten_spots()` after it. What is left of the spot plates becomes grey.

`recolour_text()` is for the pages that stay in colour and never see Ghostscript:
only their text goes to the black plate, so that it prints without coloured
edges, and everything else is left as it is.

Callas pdfToolbox maps black the same way, one to one and without profiles, and
PitStop has the same rule for text. Nothing here renders and nothing here knows
Qt; the greyscale tool and Print to PDF share it, and `python -m
tools.pure_black` does the work for large files.
"""
import contextlib
import io
import json
import logging
import math
import os
import sys
from pathlib import Path

import pikepdf
from pikepdf import (Array, ContentStreamInlineImage, ContentStreamInstruction, Dictionary,
                     Name, Operator, PdfImage, Stream, String)

from tools.colorspace import colour_operators
from tools.pdf_function import callable_from
from tools.pdf_layers import carry_layers, join_layers

# Text at least this black becomes 100 % black. (35, 31, 32), the RGB of a K 100
# that went through Adobe's default profile, is 86 %. #333333 is 80 % and stays
# the dark grey somebody chose.
NEAR_BLACK = 0.85
# A line this thin, in points, is drawn like small text. The Ghent Workgroup
# draws the border at the same place.
THIN = 2.0
# How far apart red, green and blue may be and still be called neutral. PitStop
# and callas both start at 3 %.
NEUTRAL = 0.03

_MAX_DEPTH = 8
_DAMAGED = (pikepdf.PdfError, ValueError, KeyError, IndexError, TypeError,
            AttributeError, NotImplementedError)
_GREY = ("/DeviceGray", "/G", "/CalGray")
_RGB = ("/DeviceRGB", "/RGB", "/CalRGB")
_CMYK = ("/DeviceCMYK", "/CMYK")
_SHOW = frozenset(("Tj", "TJ", "'", '"'))
# Where a path, a form or a gradient begins. A colour may not be set between a
# path's first point and its painting, so it has to be right from here on.
_DRAW = frozenset(("Do", "sh"))
_PATH = frozenset(("m", "re", "l", "c", "v", "y", "h"))
_PAINT = frozenset(("f", "F", "f*", "S", "s", "B", "B*", "b", "b*", "n"))
_STROKE = frozenset(("S", "s", "B", "B*", "b", "b*"))
_DEVICE = {"g": "/DeviceGray", "rg": "/DeviceRGB", "k": "/DeviceCMYK"}
_LOOK = "g rg k cs sc scn G RG K CS SC SCN q Q Tj TJ ' \" BI ID EI"
_COLOUR = frozenset(("g", "rg", "k", "cs", "sc", "scn", "G", "RG", "K", "CS", "SC", "SCN"))


# ── What a colour is ─────────────────────────────────────────────────────────

class _Space:
    """A colour space as far as it matters here.

    `kind` is "grey", "rgb", "cmyk", "ink" (its numbers go through `tint` into
    `other`), "indexed", "pattern" or None for what this module leaves alone.
    """
    def __init__(self, obj):
        self.kind, self.count, self.other, self.tint, self.inks = None, 0, None, None, ()
        name = str(obj[0]) if isinstance(obj, Array) else str(obj)
        if name in _GREY:
            self.kind, self.count = "grey", 1
        elif name in _RGB:
            self.kind, self.count = "rgb", 3
        elif name in _CMYK:
            self.kind, self.count = "cmyk", 4
        elif name == "/ICCBased":
            # What the profile says it is: three numbers can also be Lab.
            found = {b"GRAY": ("icc grey", 1), b"RGB ": ("rgb", 3), b"CMYK": ("cmyk", 4)}.get(
                bytes(obj[1].read_bytes()[16:20]))
            if found:
                self.kind, self.count = found
        elif name in ("/Separation", "/DeviceN"):
            self.inks = ((str(obj[1]),) if name == "/Separation"
                         else tuple(str(ink) for ink in obj[1]))
            self.kind, self.count = "ink", len(self.inks)
            self.other, self.tint = _Space(obj[2]), callable_from(obj[3])
        elif name in ("/Indexed", "/I"):
            self.kind, self.count, self.other = "indexed", 1, _Space(obj[1])
        elif name == "/Pattern":
            self.kind = "pattern"

    def first(self):
        """The colour that holds before one is chosen."""
        return {"grey": (0.0,), "icc grey": (0.0,), "rgb": (0.0,) * 3,
                "cmyk": (0.0, 0.0, 0.0, 1.0), "ink": (1.0,) * self.count}.get(self.kind)

    def plain(self, numbers):
        """(kind, numbers) in grey, rgb or cmyk, or None."""
        if len(numbers) != self.count:
            return None
        if self.kind in ("grey", "rgb", "cmyk"):
            return self.kind, numbers
        if self.kind != "ink":
            return None
        # By name, not by their stand-in colour, which may say something else.
        if self.inks == ("/Black",):
            return "cmyk", (0.0, 0.0, 0.0, numbers[0])
        if self.inks == ("/All",):
            return "cmyk", numbers * 4
        return self.other.plain(self.tint(numbers))


def _black_rule(space, numbers, text):
    """The grey a colour has to become before Ghostscript sees it, or None."""
    found = space.plain(numbers)
    if found is None:
        return None
    kind, values = found
    if kind == "grey":
        return 0.0 if text and 0 < values[0] <= 1 - NEAR_BLACK + 1e-6 else None
    if kind == "rgb":
        # Ghostscript gets full black in RGB right by itself.
        dark = 0 < max(values) <= 1 - NEAR_BLACK + 1e-6
        return 0.0 if text and dark and max(values) - min(values) <= NEUTRAL else None
    black = min(values[:3]) + values[3]
    if text and black >= NEAR_BLACK - 1e-6:
        return 0.0
    if not any(values[:3]):
        return round(1 - values[3], 4)
    # Registration marks are there to be on every plate, and there is one now.
    return round(1 - numbers[0], 4) if space.inks == ("/All",) else None


def _spot_rule(space, numbers, _text):
    """The grey of a spot colour whose stand-in Ghostscript has made grey."""
    if space.kind != "ink" or space.other.kind != "grey" or len(numbers) != space.count:
        return None
    return round(min(max(space.tint(numbers)[0], 0.0), 1.0), 4)


def _near_black_text(space, numbers, text):
    """For a page that stays in colour: text that is nearly black, as black."""
    if not text or _is_black(space, numbers):
        return None             # black ink alone is what this is after
    found = space.plain(numbers)
    if found is None:
        return None
    kind, values = found
    if kind == "cmyk":
        return 0.0 if min(values[:3]) + values[3] >= NEAR_BLACK - 1e-6 else None
    dark = max(values) <= 1 - NEAR_BLACK + 1e-6 and max(values) - min(values) <= NEUTRAL
    return 0.0 if dark else None


def _any_text(space, numbers, text):
    """For a page that stays in colour: every text in its grey. Light text stays
    light, or yellow on dark green could not be read any more."""
    if not text:
        return None
    black = _near_black_text(space, numbers, text)
    if black is not None:
        return black
    found = space.plain(numbers)
    if found is None:
        return None
    kind, values = found
    if kind == "grey" or _is_black(space, numbers):
        return None
    level = grey_of(kind, values)
    return None if level > .995 else round(level, 4)


def _all_grey(space, numbers, text):
    """Everything in its grey, for what Ghostscript does not get to see."""
    black = _black_rule(space, numbers, text)
    if black is not None:
        return black
    found = space.plain(numbers)
    return None if found is None or found[0] == "grey" else round(grey_of(*found), 4)


def grey_of(kind, values):
    """The grey that looks as light as a colour, 0 to 1.

    CMYK goes through a curve fitted to a coated-paper profile (the one pdf.js
    uses), because plain arithmetic makes cyan nearly white. Black ink alone is
    taken as it is, like everywhere in this module.
    """
    if kind == "cmyk":
        c, m, y, k = values
        if not (c or m or y):
            return 1 - k
        values = [min(max(part / 255, 0), 1) for part in (
            255 + c * (-4.387332384609988 * c + 54.48615194189176 * m + 18.82290502165302 * y
                       + 212.25662451639585 * k - 285.2331026137004)
            + m * (1.7149763477362134 * m - 5.6096736904047315 * y - 17.873870861415444 * k
                   - 5.497006427196366)
            + y * (-2.5217340131683033 * y - 21.248923337353073 * k + 17.5119270841813)
            + k * (-21.86122147463605 * k - 189.48180835922747),
            255 + c * (8.841041422036149 * c + 60.118027045597366 * m + 6.871425592049007 * y
                       + 31.159100130055922 * k - 79.2970844816548)
            + m * (-15.310361306967817 * m + 17.575251261109482 * y + 131.35250912493976 * k
                   - 190.9453302588951)
            + y * (4.444339102852739 * y + 9.8632861493405 * k - 24.86741582555878)
            + k * (-20.737325471181034 * k - 187.80453709719578),
            255 + c * (.8842522430003296 * c + 8.078677503112928 * m + 30.89978309703729 * y
                       - .23883238689178934 * k - 14.183576799673286)
            + m * (10.49593273432072 * m + 63.02378494754052 * y + 50.606957656360734 * k
                   - 112.23884253719248)
            + y * (.03296041114873217 * y + 115.60384449646641 * k - 193.58209356861505)
            + k * (-22.33816807309886 * k - 180.12613974708367))]
    light = sum(share * (part / 12.92 if part <= .04045 else ((part + .055) / 1.055) ** 2.4)
                for share, part in zip((.2126, .7152, .0722), values))
    return 12.92 * light if light <= .0031308 else 1.055 * light ** (1 / 2.4) - .055


_RULES = {"black": _black_rule, "spots": _spot_rule}
# What recolour_text() can do with the text of a page that stays in colour.
TEXT_MODES = {"black": _near_black_text, "lines": _near_black_text, "grey": _any_text}
_ON_COLOUR = frozenset(TEXT_MODES.values())


class _Colour:
    """One colour set in a content stream: how it was set, and as which grey.

    `space_step` and `step` are the instructions that set it. `plain` and
    `text` are the greys that replace it, or the colour itself. `known` is
    False for a pattern and for a space nobody here can read.
    """
    __slots__ = ("space_step", "step", "plain", "text", "known")

    def __init__(self, space_step, step, plain=None, text=None, known=False):
        self.space_step, self.step, self.known = space_step, step, known
        self.plain = self if plain is None else plain
        self.text = self if text is None else text


# ── Rewriting ────────────────────────────────────────────────────────────────

def brightness_curve(photos):
    """What becomes of each of 256 greys. Black and white stay what they are."""
    return bytes(round(255 * (i / 255) ** 2 ** -photos) for i in range(256))


class _Rewriter:
    """Applies one rule to pages and to everything they draw.

    `lines` treats thin lines like text. `overprint` makes black text print on
    top of what is below it instead of leaving a hole there. `photos`, -1 to 1,
    makes grey images darker or lighter.
    """

    def __init__(self, pdf, rule, lines=False, overprint=False, photos=0):
        self.pdf, self.rule = pdf, rule
        self.lines, self.overprint = lines, overprint
        self.curve = brightness_curve(photos) if photos else None
        self.seen = set()
        self.found = {}             # form -> (changed, left), for the next page that draws it
        self.spaces = {}
        self.black_plate = False    # write K instead of grey, see _plate()
        self.groups, self.masks = [], set()     # see mix_in_ink()
        self.asking = False         # only whether something would change
        self.changed = self.left = False

    def space(self, obj):
        key = getattr(obj, "objgen", (0, 0))
        if key == (0, 0):
            return self._read_space(obj)
        if key not in self.spaces:
            self.spaces[key] = self._read_space(obj)
        return self.spaces[key]

    @staticmethod
    def _read_space(obj):
        try:
            return _Space(obj)
        except _DAMAGED:
            logging.debug("pure_black: unreadable colour space", exc_info=True)
            return None

    def grey(self, space, numbers, text):
        try:
            found = self.rule(space, numbers, text)
            if found is None and text and self.overprint and self._full_black(space, numbers):
                return 0.0      # written as K, the only black that can overprint
            return found
        except _DAMAGED:
            logging.debug("pure_black: unusable colour", exc_info=True)
            return None

    @staticmethod
    def _full_black(space, numbers):
        found = space.plain(numbers)
        return found is not None and (found[0] == "grey" and found[1][0] == 0
                                      or found[0] == "cmyk" and tuple(found[1]) == (0, 0, 0, 1))

    def page(self, page):
        resources = page.resources
        contents = page.obj.get("/Contents")
        self.changed = self.left = False
        self.black_plate = self._plate(page.obj, self.rule in _ON_COLOUR)
        if contents is not None:
            data = (b"\n".join(part.read_bytes() for part in contents)
                    if isinstance(contents, Array) else contents.read_bytes())
            new = self.stream(page, data, resources)
            if new is not None:
                page.obj["/Contents"] = Stream(self.pdf, new)
            self._forget_inks(page, page.obj, resources)
        self.groups.append(page.obj)
        self.inside(resources)
        for mark in page.obj.get("/Annots") or ():
            looks = mark.get("/AP") if isinstance(mark, Dictionary) else None
            normal = looks.get("/N") if looks is not None else None
            if isinstance(normal, Stream):
                self.form(normal, 0)
            elif isinstance(normal, Dictionary):        # one look for each state
                for look in normal.values():
                    if isinstance(look, Stream):
                        self.form(look, 0)

    def _plate(self, owner, otherwise):
        """Is black written as K here, or as grey?

        On a page with colour, K is what a press and the GWG rules call black
        text. Inside a transparency group that mixes in RGB it is the wrong one:
        there K 100 % is turned into the brownish black it looks like and printed
        from four colours again, while grey stays neutral.
        """
        group = owner.get("/Group")
        if self.rule not in _ON_COLOUR or group is None or "/CS" not in group:
            return otherwise
        space = self.space(group["/CS"])
        return space is not None and space.kind == "cmyk"

    def form(self, form, depth):
        """A form, a tiling pattern or a glyph: a content stream of its own."""
        if form.objgen in self.seen or depth > _MAX_DEPTH:
            changed, left = self.found.get(form.objgen, (False, False))
            self.changed, self.left = self.changed or changed, self.left or left
            return
        self.seen.add(form.objgen)
        so_far, self.changed, self.left = (self.changed, self.left), False, False
        around, self.black_plate = self.black_plate, self._plate(form, self.black_plate)
        # Without resources of its own it uses those of whoever draws it, and
        # that can be several. Its named colours are then left alone.
        resources = form.get("/Resources") or Dictionary()
        try:
            new = self.stream(form, form.read_bytes(), resources)
            if new is not None:
                form.write(new)
            self._forget_inks(form, form, resources)
            self.groups.append(form)
        except _DAMAGED:
            logging.debug("pure_black: unreadable form", exc_info=True)
        self.inside(resources, depth + 1)
        self.black_plate = around
        self.found[form.objgen] = self.changed, self.left
        self.changed, self.left = self.changed or so_far[0], self.left or so_far[1]

    def _note_mask(self, state):
        """Remember a soft mask, and give it one background value for its one ink.

        Ghostscript makes the mask grey and leaves the four values it had in CMYK.
        A viewer that takes the first reads black as white, and a box with a
        shadow inside was gone from the page.
        """
        mask = state.get("/SMask")
        if not isinstance(mask, Dictionary) or not isinstance(mask.get("/G"), Stream):
            return
        self.masks.add(mask.G.objgen)
        behind, group = mask.get("/BC"), mask.G.get("/Group")
        kind = {3: "rgb", 4: "cmyk"}.get(len(behind)) if isinstance(behind, Array) else None
        if kind and isinstance(group, Dictionary) and group.get("/CS") == Name.DeviceGray:
            mask["/BC"] = Array([round(grey_of(kind, tuple(float(n) for n in behind)), 4)])

    def mix_in_ink(self):
        """Let the transparent groups of grey pages mix in the inks of the printer.

        With a colour space of its own, grey included, Ghostscript mixes a group
        apart and prints the outcome from all four inks: cyan, magenta and yellow
        under a drop shadow on a page that is nothing but grey. A soft mask does
        need its own. It can be listed like any other form, so this waits until
        all masks are known.
        """
        for owner in self.groups:
            group = owner.get("/Group")
            if owner.objgen not in self.masks and isinstance(group, Dictionary) \
                    and "/CS" in group:
                owner["/Group"] = Dictionary(
                    {key: value for key, value in group.items() if key != "/CS"})
        self.groups.clear()

    def _forget_inks(self, content, owner, resources):
        """Take the spot colours nothing uses any more out of the resources.

        A press or a preflight that goes by the list would still count a plate.
        The list is copied first, because other pages may share it.
        """
        named = resources.get("/ColorSpace")
        if (self.rule is not _spot_rule or not isinstance(named, Dictionary)
                or not any(getattr(self.space(value), "kind", None) == "ink"
                           for value in named.values())):
            return
        used = {str(step.iimage.obj.get("/ColorSpace"))
                if isinstance(step, ContentStreamInlineImage) else str(step.operands[0])
                for step in pikepdf.parse_content_stream(content, "cs CS BI ID EI")}
        kept = {name: value for name, value in named.items()
                if name in used or getattr(self.space(value), "kind", None) != "ink"}
        copy = Dictionary({key: value for key, value in resources.items()
                           if key != "/ColorSpace"})
        if kept:
            copy["/ColorSpace"] = Dictionary(kept)
        owner["/Resources"] = copy

    def inside(self, resources, depth=0):
        """Whatever the resources hold that has colours of its own.

        Soft masks are not visited: their colours say how much shows through,
        and black in one is not ink.
        """
        def each(kind, handle):
            table = resources.get(kind)
            for value in table.values() if isinstance(table, Dictionary) else ():
                try:
                    handle(value)
                except _DAMAGED:
                    logging.debug("pure_black: left a %s as it is", kind, exc_info=True)

        def drawing(value):
            if value.get("/Subtype") == Name.Form:
                self.form(value, depth)
            elif value.get("/Subtype") == Name.Image and value.objgen not in self.seen:
                self.seen.add(value.objgen)
                self.image(value)

        def pattern(value):
            if value.get("/PatternType") == 1:
                self.form(value, depth)
            else:
                self.shading(value["/Shading"])

        def font(value):
            if value.get("/Subtype") == Name.Type3:
                own = value.get("/Resources")
                for glyph in value["/CharProcs"].values():
                    if own is not None and "/Resources" not in glyph:
                        glyph["/Resources"] = own
                    self.form(glyph, depth)

        if self.rule is _spot_rule:
            each("/ExtGState", self._note_mask)
        each("/XObject", drawing)
        if self.rule not in _ON_COLOUR:
            each("/Pattern", pattern)
            each("/Shading", self.shading)
        each("/Font", font)

    # ── Content streams ──────────────────────────────────────────────────────

    def stream(self, obj, data, resources):
        """The content with its colours replaced, or None if none has to be.

        A colour is written where something is drawn with it, not where it was
        set, because the same colour can mean two things: text in it becomes
        black and the box beside it keeps its shade. Everything else is passed
        on as it came.
        """
        # Most streams have nothing to replace. Reading every step of an A0 plan
        # to find that out took 18 s and 2.6 GB, so the first look goes through
        # the colours and the text alone.
        if not (b"cs" in data or b"CS" in data or b"BI" in data
                or self.rule is _all_grey or self.rule in _ON_COLOUR and (b"BT" in data or self.lines)
                or self.rule is _black_rule and (
                    b"BT" in data or "/DeviceCMYK" in colour_operators(data))):
            return None
        if not self._replaced(pikepdf.parse_content_stream(obj, _LOOK), resources, True)[1]:
            return None
        if self.asking and not self.lines and not self.overprint:
            # For text the first look is exact. A map took 36 s to write anew,
            # only to throw the result away.
            self.changed = True
            return None
        scale = 1.0
        if "/Matrix" in obj:
            a, b, c, d = (float(n) for n in list(obj["/Matrix"])[:4])
            scale = math.sqrt(abs(a * d - b * c))
        out, changed = self._replaced(pikepdf.parse_content_stream(obj), resources, scale=scale)
        self.changed = self.changed or changed
        return pikepdf.unparse_content_stream(out) if changed else None

    def _replaced(self, steps, resources, looking=False, scale=1.0):
        """(the steps with their colours replaced, whether any was).

        `looking` is for steps without the drawing: a colour that would be
        replaced counts although nobody can tell whether it is used.
        """
        named = resources.get("/ColorSpace")
        named = named if isinstance(named, Dictionary) else Dictionary()
        states = resources.get("/ExtGState")
        states = states if isinstance(states, Dictionary) else Dictionary()
        out, saved = [], []
        # Fill and stroke: the colour that holds, and the one written last.
        # None is whatever held when the stream began.
        now, written = [None, None], [None, None]
        spaces = [(None, None), (None, None)]       # (the step that chose it, the space)
        # Overprinting as the page has it, and whether it is switched on for text.
        over, forced = (False, False, 0), False
        width = 1.0
        path, boxes = None, []      # where in `out` the path starts, its rectangles
        changed = False

        def write(text=(False, False), at=None):
            nonlocal changed
            new = []
            for side, colour in enumerate(now):
                if colour is None:
                    continue
                wanted = colour.text if text[side] else colour.plain
                last = written[side]
                if wanted is last or (isinstance(wanted, float) and wanted == last):
                    continue
                if isinstance(wanted, float):
                    if self.black_plate:
                        new.append(([0, 0, 0, round(1 - wanted, 4)],
                                    Operator("K" if side else "k")))
                    else:
                        new.append(([wanted], Operator("G" if side else "g")))
                    changed = True
                else:
                    if wanted.space_step is not None and not (
                            isinstance(last, _Colour) and last.space_step is wanted.space_step):
                        new.append(wanted.space_step)
                    if wanted.step is not None:
                        new.append(wanted.step)
                written[side] = wanted
            out[len(out) if at is None else at:len(out) if at is None else at] = new

        def printing_over(on):
            nonlocal forced, changed
            if on != forced:
                out.append(self._overprint_step(resources, (True, True, 1) if on else over))
                forced = on
                changed = changed or on

        for step in steps:
            if isinstance(step, ContentStreamInlineImage):
                coloured = not step.iimage.image_mask and self.rule not in _ON_COLOUR
                if looking and coloured:
                    return out, True
                printing_over(False)
                write()
                drawn = self._inline(step.iimage, named, resources) if coloured else None
                changed = changed or drawn is not None
                out.append(step if drawn is None else drawn)
                continue
            name = str(step.operator)
            if name in _COLOUR:
                side, low = int(name.isupper()), name.lower()
                if low == "cs":
                    chosen = step.operands[0]
                    space = self.space(named.get(str(chosen), chosen))
                    spaces[side] = step, space
                    now[side] = self._colour(step, None, space, space and space.first())
                elif low in _DEVICE:
                    space = self.space(Name(_DEVICE[low]))
                    now[side] = self._colour(None, step, space, step.operands)
                    spaces[side] = ([Name(_DEVICE[low])], Operator("CS" if side else "cs")), space
                else:
                    now[side] = self._colour(spaces[side][0], step, spaces[side][1], step.operands)
                if looking and isinstance(
                        now[side].text if self.lines else now[side].plain, float):
                    return out, True
                continue
            if name in _PATH:
                if path is None:
                    printing_over(False)
                    path, boxes = len(out), []
                if name == "re":
                    if boxes is not None:
                        boxes.append(step.operands)
                elif name != "h":
                    boxes = None            # not a path of rectangles alone
            elif name in _PAINT:
                thin = [False, False]
                if self.lines:
                    thin[1] = name in _STROKE and width * scale < THIN
                    # Office programs draw a rule as a very flat box.
                    thin[0] = bool(boxes) and all(
                        min(abs(float(box[2])), abs(float(box[3]))) * scale < THIN
                        for box in boxes)
                if path is not None and name != "n":
                    write(thin, path)
                path = None
            elif name == "q":
                saved.append((now[:], written[:], spaces[:], over, forced, width, scale))
            elif name == "Q" and saved:
                now, written, spaces, over, forced, width, scale = saved.pop()
            elif name == "cm":
                a, b, c, d = (float(n) for n in list(step.operands)[:4])
                scale *= math.sqrt(abs(a * d - b * c))
            elif name == "w":
                width = float(step.operands[0])
            elif name == "gs":
                state = states.get(str(step.operands[0]))
                if state is not None:
                    width = float(state.get("/LW", width))
                    if any(key in state for key in ("/OP", "/op", "/OPM")):
                        stroke = bool(state.get("/OP", over[0]))
                        fill = bool(state.get("/op", state.get("/OP", over[1])))
                        over = stroke, fill, int(state.get("/OPM", over[2]))
                        forced = False
            elif name in _SHOW:
                write((True, True))
                colour = now[0]
                if colour is not None and not colour.known:
                    self.left = True
                if self.overprint and self.black_plate and not looking:
                    printing_over(colour is not None and colour.text == 0.0
                                  and isinstance(colour.text, float))
                if looking and (changed or self.overprint):
                    return out, True
            elif name in _DRAW:
                printing_over(False)
                write()
            if not looking:
                out.append(step)
        return out, changed

    def _overprint_step(self, resources, state):
        """The step that sets overprinting, with its entry in the resources."""
        name = "/TwOver" + "".join(str(int(part)) for part in state)
        if "/ExtGState" not in resources:
            resources["/ExtGState"] = Dictionary()
        if name not in resources["/ExtGState"]:
            resources["/ExtGState"][name] = Dictionary(
                Type=Name.ExtGState, OP=state[0], op=state[1], OPM=state[2])
        return [Name(name)], Operator("gs")

    def _colour(self, space_step, step, space, numbers):
        if space is None or numbers is None:
            return _Colour(space_step, step)
        try:
            numbers = tuple(float(number) for number in numbers)
        except _DAMAGED:
            return _Colour(space_step, step)            # a pattern's name
        return _Colour(space_step, step, self.grey(space, numbers, False),
                       self.grey(space, numbers, True), self._readable(space, numbers))

    @staticmethod
    def _readable(space, numbers):
        try:
            return space.plain(numbers) is not None
        except _DAMAGED:
            return False

    def _inline(self, inline, named, resources):
        """The step that draws a grey copy of an image written into the content.

        Ghostscript writes small images that way. The copy is an ordinary image
        in the resources. None if the image can stay.
        """
        try:
            # As it is stored: read_bytes() of an inline image goes by way of a
            # page of its size, and fails below three pixels.
            stored = inline.unparse().split(b"\nID\n", 1)[1][:-len(b"EI")]
            image = Stream(self.pdf, stored)
            for key in ("/Width", "/Height", "/BitsPerComponent", "/Decode", "/Filter",
                        "/DecodeParms"):
                if key in inline.obj:
                    image[key] = inline.obj[key]
            shape = inline.obj["/ColorSpace"]
            if isinstance(shape, Name):
                shape = named.get(str(shape), shape)
            image["/ColorSpace"] = shape
            image["/Type"], image["/Subtype"] = Name.XObject, Name.Image
            before = image["/ColorSpace"]
            self.image(image)
        except _DAMAGED:
            logging.debug("pure_black: left an inline image as it is", exc_info=True)
            return None
        if image["/ColorSpace"] == before and self.curve is None:
            return None
        if "/XObject" not in resources:
            resources["/XObject"] = Dictionary()
        drawings = resources["/XObject"]
        number = len(drawings)
        while f"/Grey{number}" in drawings:
            number += 1
        drawings[f"/Grey{number}"] = self.pdf.make_indirect(image)
        return [Name(f"/Grey{number}")], Operator("Do")

    # ── Images and gradients ─────────────────────────────────────────────────

    def image(self, image):
        """Change an image to grey where the rule covers every pixel of it."""
        shape = image.get("/ColorSpace")
        if shape is None or image.get("/ImageMask", False) or isinstance(image.get("/Mask"), Array):
            return          # /Mask as an array is in the numbers of the old space
        soft = image.get("/SMask")
        if self.rule in _ON_COLOUR or soft is not None and "/Matte" in soft:
            return
        self._to_grey(image, shape)
        if self.rule is _all_grey and image["/ColorSpace"] == shape and shape != Name.DeviceGray:
            self._write_pixels(image, PdfImage(image).as_pil_image().convert("L").tobytes())
        if self.curve is not None:
            self._brighten(image)

    def _brighten(self, image):
        """Lighter or darker, with black staying black and white staying white."""
        shape = image["/ColorSpace"]
        if shape == Name.DeviceGray and image.get("/BitsPerComponent") == 8 \
                and "/Decode" not in image:
            if image.get("/Filter") in (Name.DCTDecode, Array([Name.DCTDecode])):
                # As a JPEG again: unpacked, a photo would be several times as large.
                packed = io.BytesIO()
                PdfImage(image).as_pil_image().convert("L").point(self.curve).save(
                    packed, "JPEG", quality=95)
                image.write(packed.getvalue(), filter=Name.DCTDecode)
            else:
                self._write_pixels(image, image.read_bytes().translate(self.curve))
        elif isinstance(shape, Array) and shape[0] == Name.Indexed and shape[1] == Name.DeviceGray:
            palette = shape[3]
            palette = palette.read_bytes() if isinstance(palette, Stream) else bytes(palette)
            image["/ColorSpace"] = Array([Name.Indexed, Name.DeviceGray, shape[2],
                                          String(palette.translate(self.curve))])

    def _to_grey(self, image, shape):
        space = self.space(shape)
        bits = int(image.get("/BitsPerComponent", 8))
        if space is None or bits > 8:
            return
        decode = image.get("/Decode")
        decode = [float(n) for n in decode] if decode is not None else None

        if space.kind == "indexed":
            palette = shape[3]
            palette = palette.read_bytes() if isinstance(palette, Stream) else bytes(palette)
            count = space.other.count
            entries = [self.grey(space.other, tuple(n / 255 for n in palette[i:i + count]), False)
                       for i in range(0, len(palette) - count + 1, count)]
            if count and entries and None not in entries:
                image["/ColorSpace"] = Array([Name.Indexed, Name.DeviceGray, len(entries) - 1,
                                              String(bytes(round(g * 255) for g in entries))])
            return
        if decode not in (None, [0.0, 1.0] * space.count, [1.0, 0.0] * space.count):
            return
        turned = decode is not None and decode[0] == 1
        top = (1 << bits) - 1

        if space.count == 1 and space.kind == "ink":
            table = [self.grey(space, ((top - i if turned else i) / top,), False)
                     for i in range(top + 1)]
            if None in table:
                return
            table = bytes(round(g * 255) for g in table)
            if bits == 8:
                self._write_pixels(image, image.read_bytes().translate(table))
            else:
                image["/ColorSpace"] = Array([Name.Indexed, Name.DeviceGray, top, String(table)])
                if "/Decode" in image:
                    del image["/Decode"]
        elif bits == 8 and space.count > 1 and space.kind in ("cmyk", "ink"):
            pixels = image.read_bytes()
            if space.kind == "cmyk":
                none = 255 if turned else 0
                size = len(pixels) // 4
                if (self.rule is not _black_rule
                        or any(pixels[i::4].count(none) != size for i in range(3))):
                    return
                black = pixels[3::4]
                self._write_pixels(image, black if turned else
                                   black.translate(bytes(range(255, -1, -1))))
                return
            if self.rule is not _spot_rule:
                return
            table = {}
            for values in set(zip(*[iter(pixels)] * space.count)):
                grey = self.grey(space, tuple((255 - n if turned else n) / 255 for n in values),
                                 False)
                if grey is None:
                    return
                table[values] = round(grey * 255)
            self._write_pixels(image, bytes(map(table.__getitem__,
                                                zip(*[iter(pixels)] * space.count))))

    @staticmethod
    def _write_pixels(image, grey):
        size = int(image["/Width"]) * int(image["/Height"])
        if len(grey) < size:
            raise ValueError("an image with too few pixels")
        image.write(grey[:size])
        image["/ColorSpace"] = Name.DeviceGray
        image["/BitsPerComponent"] = 8
        if "/Decode" in image:
            del image["/Decode"]

    def shading(self, shading):
        """A gradient in black alone. As grey it also stays a gradient:
        Ghostscript turns one in any other colour space into a coarse image."""
        space = self.space(shading["/ColorSpace"])
        if self.rule is not _black_rule or space is None or "/Function" not in shading:
            return

        def grey(numbers):
            value = self.grey(space, tuple(float(n) for n in numbers), False)
            if value is None:
                raise ValueError("a gradient with colour in it")
            return Array([value])

        def turned(function):
            kind = int(function["/FunctionType"])
            if kind == 2:
                return Dictionary(FunctionType=2, Domain=function["/Domain"], N=function["/N"],
                                  C0=grey(function["/C0"]), C1=grey(function["/C1"]))
            if kind == 3:
                return Dictionary(FunctionType=3, Domain=function["/Domain"],
                                  Bounds=function["/Bounds"], Encode=function["/Encode"],
                                  Functions=Array([turned(f) for f in function["/Functions"]]))
            raise ValueError("a gradient that is a table")

        # An ink other than black has a stand-in that need not be a straight line.
        if space.kind != "cmyk" and space.inks not in (("/Black",), ("/All",)):
            return
        function = turned(shading["/Function"])
        behind = grey(shading["/Background"]) if "/Background" in shading else None
        shading["/Function"], shading["/ColorSpace"] = function, Name.DeviceGray
        if behind is not None:
            shading["/Background"] = behind


# From this file size on the work is done by a process of its own. An A0 plan
# unpacks to 50 MB of drawing steps and needs more than 2 GB while it is read,
# and the window stands still for as long as pikepdf reads.
_OWN_PROCESS_FROM = 8 << 20


def _work(job, check=None):
    """Do one job, a dictionary that can go to another process as JSON.

    Returns two lists of page positions, see flatten_spots() and recolour_text().
    """
    return (_text_work if job["rule"] == "text" else _grey_work)(job, check)


def _tell_masks_apart(pdf):
    """Give the greys in each soft mask a shade of their own, too small to be seen.

    Ghostscript leaves a grey out of a mask when it takes it for set already, and is
    wrong about that: the mask was drawn in black, so it was empty, and what it belongs
    to was gone from the page. A grey it has not met is always written, rounded back to
    the right one. The missing grey cannot be put in afterwards: what is set around the
    mask is not what Ghostscript thought.
    """
    seen, number = set(), 0

    def nudge(form, step, depth=0):
        if not isinstance(form, Stream) or form.objgen in seen or depth > _MAX_DEPTH \
                or form.get("/Subtype") == Name.Image:
            return
        seen.add(form.objgen)
        content = []
        for part in pikepdf.parse_content_stream(form):
            if not isinstance(part, ContentStreamInlineImage) and str(part.operator) in "gG":
                grey = float(part.operands[0])
                part = ContentStreamInstruction(
                    [round(grey - step if grey > .5 else grey + step, 6)], part.operator)
            content.append(part)
        form.write(pikepdf.unparse_content_stream(content))
        resources = form.get("/Resources")
        inner = resources.get("/XObject") if isinstance(resources, Dictionary) else None
        for part in (inner.values() if isinstance(inner, Dictionary) else ()):
            nudge(part, step, depth + 1)

    def masks(thing, depth=0):
        """Also in what is written inside another object, which is not listed itself."""
        mask = thing.get("/SMask")
        if isinstance(mask, Dictionary):
            yield mask
        for key, value in thing.items() if depth < 4 else ():
            if isinstance(value, Dictionary) and not value.is_indirect and key != "/SMask":
                yield from masks(value, depth + 1)

    for thing in pdf.objects:
        for mask in masks(thing) if isinstance(thing, (Dictionary, Stream)) else ():
            number += 1
            try:
                nudge(mask.get("/G"), (1 + number % 90) * 1e-5)
            except _DAMAGED:
                logging.debug("pure_black: mask left as it is", exc_info=True)


def _grey_work(job, check):
    coloured, faded = [], []
    with contextlib.ExitStack() as stack:
        pdf = stack.enter_context(pikepdf.open(job["source"]))
        before = job.get("before")
        reference = stack.enter_context(pikepdf.open(before)) if before else None
        rewriter = _Rewriter(pdf, _RULES[job["rule"]], photos=job.get("photos", 0))
        for number, page in enumerate(pdf.pages):
            if check is not None:
                check()
            try:
                rewriter.page(page)
            except _DAMAGED:
                # The page goes on as it is, as it always did before.
                logging.warning("pure_black: page %d left as it is", number + 1, exc_info=True)
            if reference is not None:
                if not prints_black_only(page):
                    coloured.append(number)
                if lost_its_black(reference.pages[number], page):
                    faded.append(number)
        if job["rule"] != "spots":
            _tell_masks_apart(pdf)      # Ghostscript comes next
        else:
            rewriter.mix_in_ink()
            if reference is not None:
                carry_layers(reference, pdf)
                join_layers(pdf)
        pdf.save(job["target"], fix_metadata_version=False)
    return coloured, faded


def _text_work(job, check):
    changed, left = [], []
    mode = job["mode"]
    with pikepdf.open(job["source"]) as pdf:
        rewriter = _Rewriter(pdf, TEXT_MODES[mode], lines=mode == "lines",
                             overprint=job["overprint"])
        rewriter.asking = not job.get("target")
        for number in job["pages"]:
            if check is not None:
                check()
            page = pdf.pages[number]
            if prints_black_only(page):
                continue
            try:
                rewriter.page(page)
            except _DAMAGED:
                logging.warning("pure_black: page %d left as it is", number + 1, exc_info=True)
                left.append(number)
                continue
            if rewriter.changed:
                changed.append(number)
            if rewriter.left:
                left.append(number)
        if job.get("target"):
            pdf.save(job["target"], fix_metadata_version=False)
    return changed, left


def _run(report, source, **job):
    job.update(source=os.path.abspath(source))
    for key in ("target", "before"):
        if job.get(key):
            job[key] = os.path.abspath(job[key])
    if hasattr(report, "run") and os.path.getsize(source) >= _OWN_PROCESS_FROM:
        result = report.run([sys.executable, "-m", "tools.pure_black", json.dumps(job)],
                            cwd=Path(__file__).resolve().parents[1])
        if result.returncode == 0:
            return tuple(json.loads(result.stdout))
        logging.error("pure_black: the process failed (exit %d): %r", result.returncode,
                      (result.stderr or b"")[-400:])
    return _work(job, getattr(report, "check", None))


def blacken(source, target, report=None):
    """Write `source` to `target` with its black ready for Ghostscript.

    For a file whose pages all become grey. `report` is the job's Progress; it
    can stop the work between pages.
    """
    _run(report, source, rule="black", target=target)


def flatten_spots(source, target, before, report=None, photos=0):
    """Write Ghostscript's grey `source` to `target` without its spot plates.

    `photos` makes the images darker or lighter, -1 to 1. `before` is what
    blacken() wrote. Returns the positions of the pages that still need another
    ink than black, and of those whose black text is no longer black. Comparing
    pictures shows neither: dark grey looks like black.
    """
    return _run(report, source, rule="spots", target=target, before=before, photos=photos)


def recolour_text(source, target, pages, mode, overprint=False, report=None):
    """Write `source` to `target` with other text on `pages`, which stay in colour.

    `mode` is a key of TEXT_MODES: nearly black text becomes black, or thin lines
    as well, or all text becomes grey. Pages that need only black ink are left
    alone. Returns the positions of the pages that changed, and of those with
    text in a pattern or a colour that could not be read. Without a `target` it
    only says which pages would change, and the second list may be incomplete.
    """
    return _run(report, source, rule="text", target=target, pages=sorted(pages), mode=mode,
                overprint=overprint)


def grey_drawing(pdf, form):
    """Turn a form of `pdf`, such as the look of a comment, grey in its place."""
    _Rewriter(pdf, _all_grey).form(form, 0)


# ── Looking ──────────────────────────────────────────────────────────────────

class _Coloured(Exception):
    """Something on the page needs another ink than black."""


_BLACK_OPERATORS = "g G rg RG k K cs CS sc SC scn SCN Do sh gs BI ID EI"
# White over white is black in these two. A press works that out ink by ink, so
# even a page of nothing but grey gets cyan, magenta and yellow.
_COLOUR_FROM_GREY = frozenset(("/Difference", "/Exclusion"))


def prints_black_only(page):
    """Is black the only ink this page needs, as it stands in the file?

    What the page draws counts, not what its resources declare: layout programs
    list spot colours on pages that never use them. RGB and ICC grey count as
    colour even where they look grey, because it is up to the printer whether it
    mixes them from four inks. So does the registration colour, which is on every
    plate. False for anything that cannot be read.
    """
    try:
        _look(page, page.resources, set(), 0)
        for mark in page.obj.get("/Annots") or ():
            if "/AP" in mark:
                return False            # not worth telling apart
        return True
    except _Coloured:
        return False
    except _DAMAGED:
        logging.debug("pure_black: page could not be read", exc_info=True)
        return False


def mixes_colour(owner, seen, depth=0):
    """Does something here blend grey in a way that a press prints in colour?

    Only the resources are read, not the drawing: this is asked of every page of
    a grey book. `seen` is shared by the pages of a document."""
    if depth > _MAX_DEPTH or not isinstance(owner, (Dictionary, Stream)):
        return False
    resources = owner.get("/Resources")
    if not isinstance(resources, Dictionary):
        return False
    for state in (resources.get("/ExtGState") or Dictionary()).values():
        blend = state.get("/BM") if isinstance(state, Dictionary) else None
        if any(str(mode) in _COLOUR_FROM_GREY
               for mode in (blend if isinstance(blend, Array) else [blend])):
            return True
    for form in (resources.get("/XObject") or Dictionary()).values():
        if isinstance(form, Stream) and form.objgen not in seen:
            if mixes_colour(form, seen, depth + 1):
                return True
            seen.add(form.objgen)       # only what is harmless: the next page asks too
    return False


def needs_colour(form):
    """The same question about a form, the other way round."""
    try:
        _look(form, form.get("/Resources"), {form.objgen}, 0)
        return False
    except _Coloured:
        return True
    except _DAMAGED:
        return True


def _is_black(space, numbers=None):
    """A colour of black ink, or a space that has no other."""
    if space.kind == "grey" or space.inks == ("/Black",):
        return True
    return (space.kind == "cmyk" and numbers is not None and len(numbers) == 4
            and not any(float(n) for n in numbers[:3]))


def _look(obj, resources, seen, depth):
    if depth > _MAX_DEPTH:
        raise _Coloured
    resources = resources if resources is not None else Dictionary()

    def named(kind, name):
        return (resources.get(kind) or Dictionary()).get(str(name))

    def pattern(name):
        found = named("/Pattern", name)
        if found is None:
            raise _Coloured
        if found.get("/PatternType") == 1:
            enter(found)
        else:
            gradient(found["/Shading"])

    def gradient(shading):
        space = _Space(shading["/ColorSpace"])
        if not _is_black(space):
            raise _Coloured             # black in CMYK too: rare, and safe this way

    def enter(form):
        if form.objgen not in seen:
            seen.add(form.objgen)
            _look(form, form.get("/Resources", resources), seen, depth + 1)

    images = []
    spaces = {}
    for step in pikepdf.parse_content_stream(obj, _BLACK_OPERATORS):
        if isinstance(step, ContentStreamInlineImage):
            image = step.iimage
            if not image.image_mask:
                shape = image.obj["/ColorSpace"]
                found = named("/ColorSpace", shape) if isinstance(shape, Name) else None
                space = _Space(shape if found is None else found)
                if not _is_black(space.other if space.kind == "indexed" else space):
                    raise _Coloured
            continue
        name = str(step.operator)
        low = name.lower()
        if low == "rg":
            raise _Coloured
        if low == "k":
            if any(float(n) for n in step.operands[:3]):
                raise _Coloured
            spaces[name.isupper()] = _Space(Name.DeviceCMYK)
        elif low == "g":
            spaces[name.isupper()] = None
        elif low == "cs":
            chosen = step.operands[0]
            found = named("/ColorSpace", chosen)
            space = _Space(chosen if found is None else found)
            if space.kind not in ("pattern", "cmyk") and not _is_black(space):
                raise _Coloured
            spaces[name.isupper()] = space
        elif low in ("sc", "scn"):
            space = spaces.get(name.isupper())
            if step.operands and isinstance(step.operands[-1], Name):
                if len(step.operands) > 1:
                    raise _Coloured     # a pattern that takes its colour from here
                pattern(step.operands[0])
            elif space is not None and not _is_black(space, step.operands):
                raise _Coloured
        elif name == "gs":
            blend = (named("/ExtGState", step.operands[0]) or Dictionary()).get("/BM")
            if any(str(mode) in _COLOUR_FROM_GREY
                   for mode in (blend if isinstance(blend, Array) else [blend])):
                raise _Coloured
        elif name == "sh":
            shading = named("/Shading", step.operands[0])
            if shading is None:
                raise _Coloured
            gradient(shading)
        elif name == "Do":
            drawn = named("/XObject", step.operands[0])
            if drawn is None:
                continue
            if drawn.get("/Subtype") == Name.Form:
                enter(drawn)
            elif drawn.objgen not in seen:
                seen.add(drawn.objgen)
                images.append(drawn)
    for font in (resources.get("/Font") or Dictionary()).values():
        if font.get("/Subtype") == Name.Type3:
            for glyph in font["/CharProcs"].values():
                if glyph.objgen not in seen:
                    seen.add(glyph.objgen)
                    _look(glyph, font.get("/Resources", resources), seen, depth + 1)
    # Last, because a CMYK image has to be unpacked to be sure.
    for image in images:
        if not image.get("/ImageMask", False) and not _black_image(image):
            raise _Coloured


def _black_image(image):
    if "/ColorSpace" not in image:
        return False                    # JPEG 2000 keeps it inside
    space = _Space(image["/ColorSpace"])
    if space.kind == "indexed":
        return _is_black(space.other)
    if _is_black(space):
        return True
    if space.kind != "cmyk" or int(image.get("/BitsPerComponent", 8)) != 8 or "/Decode" in image:
        return False
    pixels = image.read_bytes()
    return all(pixels[i::4].count(0) == len(pixels) // 4 for i in range(3))


# Fewer letters than this say nothing: they may lie outside the page.
_FEWEST_BLACK_BYTES = 20


def lost_its_black(before, after):
    """Was the page's text black, and is most of it no longer?

    Ghostscript may write a font with half the bytes for each letter, and drops
    letters outside the page, so only a large difference counts.
    """
    try:
        expected = black_text(before)
        return expected >= _FEWEST_BLACK_BYTES and black_text(after) < expected / 4
    except _DAMAGED:
        logging.debug("pure_black: a page's text could not be compared", exc_info=True)
        return False


def black_text(page):
    """How many bytes of text the page shows in full black."""
    return _count(page, page.resources, 0.0, 0, {})


def _count(obj, resources, grey, depth, known):
    if depth > _MAX_DEPTH:
        return 0
    drawings = (resources.get("/XObject") if resources is not None else None) or Dictionary()
    total, shown, saved = 0, True, []
    for step in pikepdf.parse_content_stream(obj, "g rg k cs sc scn q Q Tr Tj TJ ' \" Do"):
        name = str(step.operator)
        if name == "q":
            saved.append((grey, shown))
        elif name == "Q":
            grey, shown = saved.pop() if saved else (grey, shown)
        elif name == "g":
            grey = float(step.operands[0])
        elif name in ("rg", "sc", "scn"):
            # Three zeros are black in RGB, plain or with a profile.
            zeros = len(step.operands) == 3 and not any(
                isinstance(n, Name) or float(n) for n in step.operands)
            grey = 0.0 if zeros else None
        elif name in ("k", "cs"):
            grey = None
        elif name == "Tr":
            shown = int(step.operands[0]) not in (1, 3, 5, 7)
        elif name == "Do":
            form = drawings.get(str(step.operands[0]))
            if form is not None and form.get("/Subtype") == Name.Form:
                key = form.objgen, grey
                if key not in known:
                    known[key] = 0          # a form that draws itself
                    known[key] = _count(form, form.get("/Resources", resources), grey,
                                        depth + 1, known)
                total += known[key]
        elif grey == 0 and shown and step.operands:
            text = step.operands[-1]
            total += sum(len(bytes(part)) for part in (text if name == "TJ" else [text])
                         if isinstance(part, String))
    return total


if __name__ == "__main__":
    json.dump(_work(json.loads(sys.argv[1])), sys.stdout)
