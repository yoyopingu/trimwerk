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

Callas pdfToolbox maps black the same way, one to one and without profiles, and
PitStop has the same rule for text. Nothing here renders and nothing here knows
Qt; the greyscale tool and Print to PDF share it, and `python -m
tools.pure_black` does the work for large files.
"""
import contextlib
import json
import logging
import os
import sys
from pathlib import Path

import pikepdf
from pikepdf import (Array, ContentStreamInlineImage, Dictionary, Name, Operator,
                     Stream, String)

from tools.colorspace import colour_operators
from tools.pdf_function import callable_from

# Text at least this black becomes 100 % black. (35, 31, 32), the RGB of a K 100
# that went through Adobe's default profile, is 86 %. #333333 is 80 % and stays
# the dark grey somebody chose.
NEAR_BLACK = 0.85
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
_DRAW = frozenset(("m", "re", "Do", "sh"))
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


_RULES = {"black": _black_rule, "spots": _spot_rule}


class _Colour:
    """One colour set in a content stream: how it was set, and as which grey.

    `space_step` and `step` are the instructions that set it. `plain` and
    `text` are the greys that replace it, or the colour itself.
    """
    __slots__ = ("space_step", "step", "plain", "text")

    def __init__(self, space_step, step, plain=None, text=None):
        self.space_step, self.step = space_step, step
        self.plain = self if plain is None else plain
        self.text = self if text is None else text


# ── Rewriting ────────────────────────────────────────────────────────────────

class _Rewriter:
    """Applies one of the two rules to pages and to everything they draw."""

    def __init__(self, pdf, rule):
        self.pdf, self.rule = pdf, rule
        self.seen = set()
        self.spaces = {}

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
            return self.rule(space, numbers, text)
        except _DAMAGED:
            logging.debug("pure_black: unusable colour", exc_info=True)
            return None

    def page(self, page):
        resources = page.resources
        contents = page.obj.get("/Contents")
        if contents is not None:
            data = (b"\n".join(part.read_bytes() for part in contents)
                    if isinstance(contents, Array) else contents.read_bytes())
            new = self.stream(page, data, resources)
            if new is not None:
                page.obj["/Contents"] = Stream(self.pdf, new)
            self._forget_inks(page, page.obj, resources)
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

    def form(self, form, depth):
        """A form, a tiling pattern or a glyph: a content stream of its own."""
        if form.objgen in self.seen or depth > _MAX_DEPTH:
            return
        self.seen.add(form.objgen)
        # Without resources of its own it uses those of whoever draws it, and
        # that can be several. Its named colours are then left alone.
        resources = form.get("/Resources") or Dictionary()
        try:
            new = self.stream(form, form.read_bytes(), resources)
            if new is not None:
                form.write(new)
            self._forget_inks(form, form, resources)
        except _DAMAGED:
            logging.debug("pure_black: unreadable form", exc_info=True)
        self.inside(resources, depth + 1)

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

        each("/XObject", drawing)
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
        if not (b"cs" in data or b"CS" in data or b"BI" in data or self.rule is _black_rule and
                (b"BT" in data or "/DeviceCMYK" in colour_operators(data))):
            return None
        if not self._replaced(pikepdf.parse_content_stream(obj, _LOOK), resources, True)[1]:
            return None
        out, changed = self._replaced(pikepdf.parse_content_stream(obj), resources)
        return pikepdf.unparse_content_stream(out) if changed else None

    def _replaced(self, steps, resources, looking=False):
        """(the steps with their colours replaced, whether any was).

        `looking` is for steps without the drawing: a colour that would be
        replaced counts although nobody can tell whether it is used.
        """
        named = resources.get("/ColorSpace")
        named = named if isinstance(named, Dictionary) else Dictionary()
        out, saved = [], []
        # Fill and stroke: the colour that holds, and the one written last.
        # None is whatever held when the stream began.
        now, written = [None, None], [None, None]
        spaces = [(None, None), (None, None)]       # (the step that chose it, the space)
        changed = False

        def write(text):
            nonlocal changed
            for side, colour in enumerate(now):
                if colour is None:
                    continue
                wanted = colour.text if text else colour.plain
                last = written[side]
                if wanted is last or (isinstance(wanted, float) and wanted == last):
                    continue
                if isinstance(wanted, float):
                    out.append(([wanted], Operator("G" if side else "g")))
                    changed = True
                else:
                    if wanted.space_step is not None and not (
                            isinstance(last, _Colour) and last.space_step is wanted.space_step):
                        out.append(wanted.space_step)
                    if wanted.step is not None:
                        out.append(wanted.step)
                written[side] = wanted

        for step in steps:
            if isinstance(step, ContentStreamInlineImage):
                coloured = not step.iimage.image_mask
                if looking and coloured:
                    return out, True
                write(False)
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
                if looking and isinstance(now[side].plain, float):
                    return out, True
                continue
            if name == "q":
                saved.append((now[:], written[:], spaces[:]))
            elif name == "Q" and saved:
                now, written, spaces = saved.pop()
            elif name in _SHOW:
                write(True)
                if looking and changed:
                    return out, True
            elif name in _DRAW:
                write(False)
            if not looking:
                out.append(step)
        return out, changed

    def _colour(self, space_step, step, space, numbers):
        if space is None or numbers is None:
            return _Colour(space_step, step)
        try:
            numbers = tuple(float(number) for number in numbers)
        except _DAMAGED:
            return _Colour(space_step, step)            # a pattern's name
        return _Colour(space_step, step, self.grey(space, numbers, False),
                       self.grey(space, numbers, True))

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
        if image["/ColorSpace"] == before:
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
        if soft is not None and "/Matte" in soft:
            return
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


def _work(rule, source, target, before=None, check=None):
    """Rewrite the file, and say which pages still have a colour and which lost
    their black, as two lists of page positions. The second needs `before`."""
    coloured, faded = [], []
    with contextlib.ExitStack() as stack:
        pdf = stack.enter_context(pikepdf.open(source))
        reference = stack.enter_context(pikepdf.open(before)) if before else None
        rewriter = _Rewriter(pdf, _RULES[rule])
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
        pdf.save(target)
    return coloured, faded


def _run(rule, source, target, report, before=None):
    files = [os.path.abspath(path) for path in (source, target, before) if path]
    if hasattr(report, "run") and os.path.getsize(source) >= _OWN_PROCESS_FROM:
        result = report.run([sys.executable, "-m", "tools.pure_black", rule, *files],
                            cwd=Path(__file__).resolve().parents[1])
        if result.returncode == 0:
            return tuple(json.loads(result.stdout))
        logging.error("pure_black: the process failed (exit %d): %r", result.returncode,
                      (result.stderr or b"")[-400:])
    return _work(rule, source, target, before, getattr(report, "check", None))


def blacken(source, target, report=None):
    """Write `source` to `target` with its black ready for Ghostscript.

    For a file whose pages all become grey. `report` is the job's Progress; it
    can stop the work between pages.
    """
    _run("black", source, target, report)


def flatten_spots(source, target, before, report=None):
    """Write Ghostscript's grey `source` to `target` without its spot plates.

    `before` is what blacken() wrote. Returns the positions of the pages that
    still need another ink than black, and of those whose black text is no
    longer black. Comparing pictures shows neither: dark grey looks like black.
    """
    return _run("spots", source, target, report, before)


# ── Looking ──────────────────────────────────────────────────────────────────

class _Coloured(Exception):
    """Something on the page needs another ink than black."""


_BLACK_OPERATORS = "g G rg RG k K cs CS sc SC scn SCN Do sh BI ID EI"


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
                if not _is_black(_Space(shape if found is None else found)):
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
    json.dump(_work(*sys.argv[1:]), sys.stdout)
