"""The images and drawings of a page, as elements that can be moved.

A PDF page has no such elements, only a list of drawing instructions that build
on each other: colour, clipping and position are set once and hold until they
are changed. An element is one or more painting instructions of that list. It
is moved where it stands in the list, so it stays in front of and behind the
same things. For that the graphics state is taken down before it and built up
again, once with the move in front of it for the element and once without for
what follows.
"""
import math
import operator

import pikepdf
from pikepdf import Array, Dictionary, Name, Operator, String

IDENTITY = (1., 0., 0., 1., 0., 0.)
_BUILD = frozenset(("m", "l", "c", "v", "y", "h", "re"))
_CLIP = frozenset(("W", "W*"))
_FILL = frozenset(("f", "F", "f*", "B", "B*", "b", "b*"))
_STROKE = frozenset(("S", "s", "B", "B*", "b", "b*"))
_PAINT = _FILL | _STROKE | {"n"}
_MARKS = frozenset(("BMC", "BDC", "EMC", "MP", "DP"))
# What a later instruction replaces. Everything else adds to what is there.
_REPLACES = {
    "CS": ("CS", "SC"), "cs": ("cs", "sc"),
    "SC": ("SC",), "SCN": ("SC",), "sc": ("sc",), "scn": ("sc",),
    "G": ("CS", "SC"), "RG": ("CS", "SC"), "K": ("CS", "SC"),
    "g": ("cs", "sc"), "rg": ("cs", "sc"), "k": ("cs", "sc"),
    **{name: (name,) for name in ("w", "J", "j", "M", "d", "ri", "i",
                                  "Tc", "Tw", "Tz", "TL", "Tf", "Tr", "Ts")},
}
_RESOURCES = {"gs": "ExtGState", "cs": "ColorSpace", "CS": "ColorSpace", "scn": "Pattern",
              "SCN": "Pattern", "sh": "Shading", "Do": "XObject", "Tf": "Font",
              "BDC": "Properties", "DP": "Properties"}
_NEAR = 2.              # points between the parts of one drawing
_BACKDROP = .5          # an element covering this much of the page holds nothing together
_WRAPPER = .8           # a form covering this much is the page, not something on it
_MOST_PATHS = 6000      # beyond it a page's paths are not told apart


def multiply(a, b):
    """The matrix that does `a` first and then `b`."""
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


def _apply(matrix, x, y):
    return (x * matrix[0] + y * matrix[2] + matrix[4], x * matrix[1] + y * matrix[3] + matrix[5])


def _numbers(values):
    return tuple(float(value) for value in values)


def _around(points):
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def _placed(matrix, box):
    x0, y0, x1, y1 = box
    return _around([_apply(matrix, x, y) for x in (x0, x1) for y in (y0, y1)])


def _shared(a, b):
    """The common part of two boxes, or None. None is also a box without limits."""
    if a is None or b is None:
        return b if a is None else a
    box = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    return box if box[0] < box[2] and box[1] < box[3] else (0, 0, 0, 0)


def _curve_limits(start, first, second, end):
    """The points of a Bezier curve where it turns back in x or y."""
    found = []
    for p, q, r, s in zip(start, first, second, end):
        a, b, c = s - 3 * r + 3 * q - p, 2 * (r - 2 * q + p), q - p
        if abs(a) < 1e-9:
            times = [-c / b] if abs(b) > 1e-9 else []
        else:
            root = b * b - 4 * a * c
            times = [(-b + sign * math.sqrt(root)) / (2 * a) for sign in (1, -1)] if root >= 0 else []
        for t in times:
            if 0 < t < 1:
                u = 1 - t
                found.append(tuple(u ** 3 * w + 3 * u * u * t * x + 3 * u * t * t * y + t ** 3 * z
                                   for w, x, y, z in zip(start, first, second, end)))
    return found


def _area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def _touch(a, b, room=0.):
    return (a[0] <= b[2] + room and b[0] <= a[2] + room
            and a[1] <= b[3] + room and b[1] <= a[3] + room)


def _holds(outer, inner):
    return (outer[0] < inner[0] and outer[1] < inner[1]
            and outer[2] > inner[2] and outer[3] > inner[3])


class _Level:
    """The graphics state set since one `q`, as the instructions that set it."""

    def __init__(self, above=None):
        self.state = {}
        self.ctm = above.ctm if above else IDENTITY
        self.clip = above.clip if above else None
        self.width = above.width if above else 1.
        self.plain = above.plain if above else True     # nothing see-through
        self.mode = above.mode if above else 0

    def put(self, key, instructions):
        self.state.pop(key, None)
        self.state[key] = instructions

    def add(self, instructions):
        self.state[object()] = instructions

    def set(self, instruction, name):
        replaced = _REPLACES[name]
        for key in replaced[1:]:
            self.state.pop(key, None)
        # A colour space and a colour set apart both have to be kept.
        self.put(replaced[0], [instruction])


class _Painted:
    """One painting instruction, with those that build its path."""

    def __init__(self, start, end, kind, box, rect=False, ident=None):
        self.start, self.end, self.kind, self.box = start, end, kind, box
        self.rect, self.ident = rect, ident


class PageContent:
    """The drawing instructions of a page. Changes stay in memory until `save`."""

    def __init__(self, pdf, page):
        self.pdf, self.page = pdf, page
        crop = _numbers(page.cropbox)
        self.crop = (min(crop[0], crop[2]), min(crop[1], crop[3]),
                     max(crop[0], crop[2]), max(crop[1], crop[3]))
        found, node = None, page.obj
        while found is None and node is not None:
            found, node = node.get("/Resources"), node.get("/Parent")
        found = Dictionary() if found is None else found
        self.resources = Dictionary({
            key: Dictionary(dict(value.items())) if isinstance(value, Dictionary) else value
            for key, value in found.items()})
        self._names = 0
        self._read = None
        self._hidden_layers = self._layers_off()
        self.code = self._open_wrappers(_parsed(page))
        self.elements = self._group([part for part in self._walk()
                                     if part.kind != "text" and part.box is not None])

    # ── reading ──────────────────────────────────────────────────────────────

    def _layers_off(self):
        try:
            return {layer.objgen for layer in self.pdf.Root.OCProperties.D.get("/OFF", ())}
        except (AttributeError, KeyError, TypeError):
            return set()

    def _hidden(self, layer):
        return isinstance(layer, Dictionary) and layer.objgen in self._hidden_layers

    def _resource(self, kind, name):
        try:
            return self.resources[f"/{kind}"][str(name)]
        except (KeyError, TypeError):
            return None

    def _add_resource(self, kind, value, name="/Fo"):
        table = self.resources.get(f"/{kind}")
        if table is None:
            table = self.resources[f"/{kind}"] = Dictionary()
        while True:
            self._names += 1
            fresh = f"/Fo{self._names}{str(name)[1:] if name != '/Fo' else ''}"
            if fresh not in table:
                self.resources[f"/{kind}"][fresh] = value
                return Name(fresh)

    def _open_wrappers(self, code, depth=0):
        """Put the content of forms that are the whole page into the page.

        Many programs draw a page as one form. Taken as one element, nothing on
        such a page could be picked.
        """
        self.code = code
        opened, at = [], 0
        for part in self._walk():
            if part.kind != "form" or depth > 5:
                continue
            inside = self._unwrapped(part)
            if inside is not None:
                opened += code[at:part.start] + inside
                at = part.end
        return self._open_wrappers(opened + code[at:], depth + 1) if at else code

    def _unwrapped(self, part):
        form = self._resource("XObject", self.code[part.start][1][0])
        level = self.levels[-1]
        box = _numbers(form.BBox)
        if (part.ident or part.box is None or "/OC" in form or "/FolioField" in form
                or _area(part.box) < _WRAPPER * _area(self.crop)):
            return None
        matrix = _numbers(form.get("/Matrix", IDENTITY))
        code = _parsed(form)
        names = [name for name, _ in code]
        if "INLINE IMAGE" in names:
            return None             # it can name a colour space of the form
        depth = 0
        for name in names:
            depth += (name == "q") - (name == "Q")
            if depth < 0:
                return None
        if depth:
            return None
        own = form.get("/Resources")
        if "/Group" in form:
            # Drawn as a group, see-through parts are blended with each other
            # first. Without any, that makes no difference.
            states = own.get("/ExtGState", Dictionary()) if own is not None else Dictionary()
            if not level.plain or not all(_plain(state) for _, state in states.items()):
                return None
        if own is not None:
            code = self._renamed(code, own, multiply(matrix, level.ctm))
        x0, y0, x1, y1 = box
        return [_step("q"), _step("cm", *matrix), _step("re", x0, y0, x1 - x0, y1 - y0),
                _step("W"), _step("n"), *code, _step("Q")]

    def _renamed(self, code, own, matrix):
        fresh, result = {}, []
        for step in code:
            kind, operands = _RESOURCES.get(step[0]), step[1]
            at = 0 if kind == "Font" else -1
            if kind and operands and isinstance(operands[at], Name):
                key = kind, str(operands[at])
                if key not in fresh:
                    value = own.get(f"/{kind}", Dictionary()).get(key[1])
                    if value is not None and kind == "Pattern":
                        value = self._moved_pattern(value, matrix)
                    fresh[key] = value and self._add_resource(kind, value, key[1])
                if fresh[key]:
                    operands = list(operands)
                    operands[at] = fresh[key]
                    step = step[0], operands
            result.append(step)
        return result

    def _moved_pattern(self, pattern, matrix):
        """A pattern lies on the page, not on what it fills, so it has to move too."""
        if isinstance(pattern, pikepdf.Stream):
            copy = self.pdf.make_stream(pattern.read_raw_bytes())
            for key, value in pattern.items():
                if key != "/Length":
                    copy[key] = value
        else:
            copy = Dictionary(dict(pattern.items()))
        copy.Matrix = Array(multiply(_numbers(pattern.get("/Matrix", IDENTITY)), matrix))
        return self.pdf.make_indirect(copy)

    def _walk(self):
        """Go through the instructions and stop at each that paints.

        While stopped, `levels` holds the graphics state up to there.
        """
        code = self.code
        if self._read is not code:
            self._read, self._coordinates = code, {}
        known = self._coordinates       # it is gone through several times
        self.levels = [_Level()]
        marks, start, points, rect, clips = [], None, [], False, False
        text_end, shapes, last = 0, False, (0., 0.)
        for i, step in enumerate(code):
            name, operands = step
            level = self.levels[-1]
            if name in _BUILD:
                if start is None:
                    start, points, rect, clips = i, [], True, False
                values = known.get(i)
                if values is None:
                    values = known[i] = _numbers(operands)
                if name == "re":
                    x, y, width, height = values
                    values = x, y, x + width, y, x + width, y + height, x, y + height
                    rect = rect and level.ctm[1] == level.ctm[2] == 0
                elif name in "cvy":
                    rect = False
                ends = [_apply(level.ctm, *values[k:k + 2]) for k in range(0, len(values), 2)]
                if name in "cvy" and points:
                    # Its handles reach further than the curve does.
                    handles = {"c": ends, "v": [last, *ends], "y": [*ends, ends[-1]]}[name]
                    points += _curve_limits(last, *handles)
                if name in "mlcvy":
                    last = ends[-1]
                    points.append(last)
                else:
                    points += ends
            elif name in _CLIP:
                clips = True
            elif name in _PAINT:
                if start is None:
                    start, points = i, []
                box = _around(points) if points else None
                if name != "n":
                    seen = box
                    if box and name in _STROKE:
                        room = level.width / 2 * math.sqrt(abs(
                            level.ctm[0] * level.ctm[3] - level.ctm[1] * level.ctm[2])) or .1
                        seen = box[0] - room, box[1] - room, box[2] + room, box[3] + room
                    yield _Painted(start, i + 1, "path", self._seen(seen, level, marks),
                                   rect and self._is_rect(points), self._ident(marks))
                if clips and box is not None:
                    level.add([*code[start:i], _step("n")])
                    level.clip = _shared(level.clip, box)
                start = None
            elif name == "q":
                self.levels.append(_Level(level))
            elif name == "Q":
                if len(self.levels) > 1:
                    self.levels.pop()
            elif name == "cm":
                level.add([step])
                level.ctm = multiply(_numbers(operands), level.ctm)
            elif name == "gs":
                level.put(("gs", str(operands[0])), [step])
                state = self._resource("ExtGState", operands[0])
                if state is not None:
                    level.width = float(state.get("/LW", level.width))
                    level.plain = _plain(state)
            elif name in _REPLACES:
                level.set(step, name)
                if name == "w":
                    level.width = float(operands[0])
                elif name == "Tr":
                    level.mode = int(operands[0])
                    shapes = shapes or level.mode > 3
            elif name == "BT":
                text_start, shapes = i, level.mode > 3
                text_end = next((k + 1 for k in range(i, len(code))
                                 if code[k][0] == "ET"), len(code))
                yield _Painted(i, text_end, "text", None)
            elif name == "ET":
                if shapes:
                    # Text can be the shape through which a picture is seen.
                    level.add([_step("Tr", 7) if part[0] == "Tr" else part
                               for part in code[text_start:i + 1]])
                shapes = False
            elif name == "Do":
                item = self._resource("XObject", operands[0])
                if item is None or self._hidden(item.get("/OC")):
                    yield _Painted(i, i + 1, "other", None)
                elif item.get("/Subtype") == Name.Image:
                    yield _Painted(i, i + 1, "image",
                                   self._seen(_placed(level.ctm, (0, 0, 1, 1)), level, marks),
                                   ident=self._ident(marks))
                elif "/FolioField" in item or "/BBox" not in item or _is_empty(item):
                    yield _Painted(i, i + 1, "other", None)
                else:
                    matrix = multiply(_numbers(item.get("/Matrix", IDENTITY)), level.ctm)
                    ident = self._ident(marks) or item.get("/FolioObject")
                    yield _Painted(i, i + 1, "form",
                                   self._seen(_placed(matrix, _numbers(item.BBox)), level, marks),
                                   ident=ident and str(ident))
            elif name == "INLINE IMAGE":
                yield _Painted(i, i + 1, "image",
                               self._seen(_placed(level.ctm, (0, 0, 1, 1)), level, marks),
                               ident=self._ident(marks))
            elif name == "sh":
                yield _Painted(i, i + 1, "path", self._seen(level.clip or self.crop, level, marks),
                               ident=self._ident(marks))
            elif name in ("BMC", "BDC"):
                if i >= text_end:
                    yield _Painted(i, i + 1, "mark", None, ident=_mark_ident(step))
                marks.append((_mark_ident(step), self._hides(step)))
            elif name == "EMC":
                ident = marks.pop()[0] if marks else None
                if i >= text_end:
                    yield _Painted(i, i + 1, "mark", None, ident=ident)

    def _hides(self, step):
        if step[0] != "BDC" or step[1][0] != Name.OC:
            return False
        named = step[1][1]
        return isinstance(named, Name) and self._hidden(self._resource("Properties", named))

    @staticmethod
    def _ident(marks):
        return next((ident for ident, _ in reversed(marks) if ident), None)

    def _seen(self, box, level, marks):
        """The part of a box that shows on the page, or None."""
        if box is None or any(hides for _, hides in marks):
            return None
        box = _shared(_shared(box, level.clip), self.crop)
        return box if _area(box) > 0 else None

    @staticmethod
    def _is_rect(points):
        x0, y0, x1, y1 = _around(points)
        return all(min(abs(x - x0), abs(x - x1)) < .01 and min(abs(y - y0), abs(y - y1)) < .01
                   for x, y in points)

    # ── what belongs together ────────────────────────────────────────────────

    def _group(self, parts):
        owner = list(range(len(parts)))

        def find(i):
            while owner[i] != i:
                owner[i] = owner[owner[i]]
                i = owner[i]
            return i

        first = {}
        for i, part in enumerate(parts):
            if part.ident:          # moved before, and one element since
                owner[i] = first.setdefault(part.ident, i)
        most = _BACKDROP * _area(self.crop)
        loose = [i for i, part in enumerate(parts) if not part.ident and part.kind == "path"
                 and _area(part.box) < most]
        if len(loose) > _MOST_PATHS:
            for i in loose:
                owner[i] = loose[0]
        else:
            self._join(parts, loose, owner, find, self._one_drawing)
        # Flattened artwork comes as an image cut into strips.
        images = [i for i, part in enumerate(parts) if not part.ident and part.kind == "image"]
        self._join(parts, images, owner, find, self._one_image)
        groups = {}
        for i, part in enumerate(parts):
            groups.setdefault(find(i), []).append(part)
        elements = []
        for group in groups.values():
            boxes = [part.box for part in group]
            elements.append({
                "parts": group, "id": group[0].ident,
                "image": len(group) == 1 and group[0].kind in ("image", "form"),
                "box": _around([box[:2] for box in boxes] + [box[2:] for box in boxes]),
                "key": f"{group[0].start}-{group[-1].end}-{len(group)}"})
        return elements

    @staticmethod
    def _join(parts, indices, owner, find, belong):
        active = []
        for i in sorted(indices, key=lambda i: parts[i].box[0]):
            box = parts[i].box
            active = [j for j in active if parts[j].box[2] + _NEAR >= box[0]]
            for j in active:
                if find(i) != find(j) and belong(parts[i], parts[j]):
                    owner[find(i)] = find(j)
            active.append(i)

    @staticmethod
    def _one_drawing(a, b):
        # What stands in a box is not part of the box.
        return (_touch(a.box, b.box, _NEAR)
                and not (a.rect and _holds(a.box, b.box)) and not (b.rect and _holds(b.box, a.box)))

    @staticmethod
    def _one_image(a, b):
        a, b = a.box, b.box
        if not _touch(a, b, .3):
            return False
        overlap = _area(_shared(a, b))
        level = abs(a[1] - b[1]) < .5 and abs(a[3] - b[3]) < .5
        upright = abs(a[0] - b[0]) < .5 and abs(a[2] - b[2]) < .5
        return (level != upright) and overlap < .2 * min(_area(a), _area(b))

    # ── writing ──────────────────────────────────────────────────────────────

    def change(self, chosen, matrices=(), idents=(), crop=None, picture=None):
        """Transform elements in page space, or without matrices take them out.

        `crop` leaves of the first one what is in that frame on the page as it
        was: a matrix that puts the unit square there. `picture` is a form to show in place of it.
        """
        members = {part.start: k for k, index in enumerate(chosen)
                   for part in self.elements[index]["parts"]}
        instead = {}
        if picture is not None:
            first, *rest = self.elements[chosen[0]]["parts"]
            instead[first.start] = first
            for part in rest:
                del members[part.start]
        gone = {part.start for index in chosen for part in self.elements[index]["parts"]}

        def where(part):
            if self._is_mark_of(chosen, part):
                return "drop"
            if part.start in gone and part.kind not in ("text", "mark"):
                return members.get(part.start, "drop") if matrices else "drop"
            return None
        self._write(self._rewritten(where, matrices, idents, crop, instead, picture))

    def _is_mark_of(self, chosen, part):
        return part.kind == "mark" and part.ident is not None and part.ident in {
            self.elements[index]["id"] for index in chosen}

    def arrange(self, chosen, how, idents):
        """Put elements in front of or behind others: "front", "back", or past
        the next one they overlap with "forward" and "backward"."""
        mine = [self.elements[index] for index in chosen]
        others = [element for index, element in enumerate(self.elements) if index not in chosen
                  and any(_touch(element["box"], own["box"]) for own in mine)]
        first = min(own["parts"][0].start for own in mine)
        last = max(own["parts"][-1].start for own in mine)
        at = None if how in ("front", "forward") else -1
        if how == "forward":
            at = min((other["parts"][-1].end for other in others
                      if other["parts"][-1].start > last), default=None)
        elif how == "backward":
            at = max((other["parts"][0].start for other in others
                      if other["parts"][0].start < first), default=-1)
        order = sorted(range(len(chosen)), key=lambda k: mine[k]["parts"][0].start)
        codes = self._codes(chosen)
        pieces = [step for k in order for step in (
            _step("BDC", Name.FolioObject, Dictionary(ID=String(idents[k]))), *codes[k], _step("EMC"))]
        gone = {part.start for own in mine for part in own["parts"]}
        self._write(self._rewritten(
            lambda part: "drop" if self._is_mark_of(chosen, part) or part.start in gone
            and part.kind not in ("text", "mark") else None, splice=(at, pieces)))

    def _fitted(self, part, picture):
        """A form drawn where an image was, as large as fits, in its middle.

        `picture` is the form and the frame of the old one. A scan often lies
        sideways on a page that is turned to be read, so which side of its area
        is up is told by the frame and not by the area itself.
        """
        name, operands = self.code[part.start]
        picture, frame = picture
        ctm, before, box = self.levels[-1].ctm, [], (0., 0., 1., 1.)
        if part.kind == "form":
            form = self._resource("XObject", operands[0])
            matrix, box = _numbers(form.get("/Matrix", IDENTITY)), _numbers(form.BBox)
            ctm, before = multiply(matrix, ctm), [_step("cm", *matrix)]
        x0, y0, x1, y1 = _placed(_numbers(picture.get("/Matrix", IDENTITY)), _numbers(picture.BBox))
        across, up = math.hypot(ctm[0], ctm[1]), math.hypot(ctm[2], ctm[3])
        def along(axis, length, side):
            return (ctm[axis] * side[0] + ctm[axis + 1] * side[1]) / length
        right, top = frame[:2], (-frame[2], -frame[3])
        sideways = abs(along(0, across, right)) < abs(along(2, up, right))
        width, height = (box[2] - box[0]) * across, (box[3] - box[1]) * up
        if sideways:
            size = min(height / (x1 - x0), width / (y1 - y0))
            turn = (0., math.copysign(size / up, along(2, up, right)),
                    math.copysign(size / across, along(0, across, top)), 0.)
        else:
            size = min(width / (x1 - x0), height / (y1 - y0))
            turn = (math.copysign(size / across, along(0, across, right)), 0.,
                    0., math.copysign(size / up, along(2, up, top)))
        middle = (x0 + x1) / 2, (y0 + y1) / 2
        return [_step("q"), *before,
                _step("cm", *turn,
                      (box[0] + box[2]) / 2 - middle[0] * turn[0] - middle[1] * turn[2],
                      (box[1] + box[3]) / 2 - middle[0] * turn[1] - middle[1] * turn[3]),
                _step("Do", self._add_resource("XObject", picture)), _step("Q")]

    def keep_text(self):
        """Take off everything painted that can not hold text."""
        self._write(self._rewritten(
            lambda part: "drop" if part.kind in ("path", "image") else None))

    def alone(self, chosen):
        """For each of the elements a page of its own, to add to a new document."""
        return [self._page(code) for code in self._codes(chosen)]

    def _codes(self, chosen):
        """The instructions that draw each of the elements from nothing."""
        owner = {part.start: k for k, index in enumerate(chosen)
                 for part in self.elements[index]["parts"]}
        codes, last = [[] for _ in chosen], [None] * len(chosen)
        # All in one go: a page can hold many elements and be slow to read.
        for part in self._walk():
            k = owner.get(part.start)
            if k is None or part.kind in ("text", "mark"):
                continue
            state = [step for level in self.levels for steps in level.state.values() for step in steps]
            same = last[k] is not None and len(state) == len(last[k]) and all(
                map(operator.is_, state, last[k]))
            if not same:
                if codes[k]:
                    codes[k].append(_step("Q"))
                codes[k] += [_step("q"), *state]
                last[k] = state
            steps = self.code[part.start:part.end]
            codes[k] += [step for step in steps if step[0] not in _CLIP]
        return [code + [_step("Q")] for code in codes]

    def _page(self, code):
        used = _used(code)
        resources = Dictionary()
        for kind, table in self.resources.items():
            if isinstance(table, Dictionary):
                kept = {name: value for name, value in table.items() if (kind[1:], name) in used}
                if kept:
                    resources[kind] = Dictionary(kept)
        page = Dictionary(Type=Name.Page, MediaBox=self.page.mediabox, CropBox=self.page.cropbox,
                          Resources=resources, Contents=self.pdf.make_stream(_unparsed(code)))
        if "/UserUnit" in self.page:
            page.UserUnit = self.page.UserUnit
        return pikepdf.Page(self.pdf.make_indirect(page))

    def _write(self, code):
        used = _used(code)
        images = self.resources.get("/XObject")
        if images is not None:
            # A deleted picture must not stay in the file, out of sight.
            for name in [name for name in images.keys() if ("XObject", name) not in used]:
                del images[name]
        self.page.Contents = self.pdf.make_stream(_unparsed(code))
        self.page.Resources = self.resources
        self.code = code

    def _rewritten(self, where, matrices=(), idents=(), crop=None, instead=(), picture=None,
                   splice=None):
        """The instructions again. `where` says for each that paints: None to
        leave it, "drop", or the number of the moved element it belongs to.
        `splice` puts others in between: (before which place or None, those)."""
        out, at, inside, patterns = [_step("q")], 0, None, {}

        def copy(steps):
            if inside is None:
                out.extend(steps)
                return
            for step in steps:
                if step[0] in ("scn", "SCN") and isinstance(step[1][-1], Name):
                    name = str(step[1][-1])
                    if (inside, name) not in patterns:
                        pattern = self._resource("Pattern", name)
                        patterns[inside, name] = (step[1][-1] if pattern is None else
                                          self._add_resource("Pattern",
                                                             self._moved_pattern(
                                                                 pattern, matrices[inside])))
                    step = step[0], [*list(step[1])[:-1], patterns[inside, name]]
                out.append(step)

        def enter(target):
            nonlocal inside
            if target == inside:
                return
            out.extend(_step("Q") for _ in self.levels)
            if inside is not None:
                out.append(_step("EMC"))
            inside = target
            if inside is not None:
                out.append(_step("BDC", Name.FolioObject, Dictionary(ID=String(idents[inside]))))
            for depth, level in enumerate(self.levels):
                out.append(_step("q"))
                if inside is not None and not depth:
                    out.append(_step("cm", *matrices[inside]))
                    if crop is not None and not inside:
                        a, b, c, d, x, y = crop
                        out.extend((_step("m", x, y), _step("l", x + a, y + b),
                                    _step("l", x + a + c, y + b + d), _step("l", x + c, y + d),
                                    _step("h"), _step("W"), _step("n")))
                for steps in level.state.values():
                    copy(steps)

        def put_in():
            nonlocal splice
            enter(None)
            out.extend(_step("Q") for _ in self.levels)
            out.extend(splice[1])
            for level in self.levels:
                out.append(_step("q"))
                for steps in level.state.values():
                    copy(steps)
            splice = None

        extra = _surplus(self.code)
        for part in self._walk():
            between = [step for i, step in enumerate(self.code[at:part.start], at) if i not in extra]
            copy(between)
            if splice is not None and splice[0] is not None and part.start >= splice[0]:
                put_in()
            steps = self.code[part.start:part.end]
            target = where(part)
            if target == "drop":
                if part.kind == "text":
                    # Font and colour set in there hold on after it.
                    copy(step for step in steps if step[0] in _REPLACES)
                    if any(name == "Tr" and int(operands[0]) > 3 for name, operands in steps):
                        copy([_step("Tr", 7) if step[0] == "Tr" else step for step in steps])
                elif any(step[0] in _CLIP for step in steps):
                    copy([*steps[:-1], _step("n")])
            else:
                enter(target)
                copy(self._fitted(part, picture) if part.start in instead else steps)
            at = part.end
        copy(step for i, step in enumerate(self.code[at:], at) if i not in extra)
        enter(None)
        if splice is not None:
            put_in()
        out.extend(_step("Q") for _ in self.levels)
        return _pruned(out)


# An instruction is a pair (name, operands). pikepdf's own objects spell the
# name out anew at every look, which made up most of the time on a full page.

def _parsed(stream):
    names = {}
    return [(names.setdefault(name, name), step.operands)
            for step in pikepdf.parse_content_stream(stream) for name in (str(step.operator),)]


def _unparsed(code):
    operators = {name: Operator(name) for name in {name for name, _ in code}}
    return pikepdf.unparse_content_stream([(operands, operators[name]) for name, operands in code])


def _step(name, *operands):
    return name, [round(value, 6) if isinstance(value, float) else value for value in operands]


def _is_empty(form):
    # What is left of a text field that was moved or deleted.
    return int(form.get("/Length", 0)) < 20 and not form.read_bytes().strip()


def _plain(state):
    return (float(state.get("/ca", 1)) == float(state.get("/CA", 1)) == 1
            and state.get("/BM", Name.Normal) in (Name.Normal, Name.Compatible)
            and state.get("/SMask", Name("/None")) == Name("/None"))


def _mark_ident(step):
    if step[0] == "BDC" and step[1][0] == Name.FolioObject:
        return str(step[1][1].get("/ID", "")) or None
    return None


def _surplus(code):
    """Where a `Q` has nothing left to close."""
    depth, extra = 0, set()
    for i, (name, _) in enumerate(code):
        if name == "q":
            depth += 1
        elif name == "Q":
            if depth:
                depth -= 1
            else:
                extra.add(i)
    return extra


def _used(code):
    used = set()
    for name, operands in code:
        kind = _RESOURCES.get(name)
        for operand in operands if kind else ():
            if isinstance(operand, Name):
                used.add((kind, str(operand)))
    return used


def _pruned(code):
    """Without states that are set up and taken down again for nothing."""
    result, opened = [], []
    for step in code:
        name = step[0]
        if name == "q":
            opened.append([len(result), False])
        elif name == "Q" and opened:
            start, needed = opened.pop()
            if not needed:
                del result[start:]
                continue
            if opened:
                opened[-1][1] = True
        elif opened and (name in _MARKS or name in ("Do", "sh", "INLINE IMAGE", "BT")
                         or name in _PAINT and name != "n"):
            opened[-1][1] = True
        result.append(step)
    return result


def displayed(size, rotation, back):
    """The matrix from page space to the page as displayed.

    `size` is the unrotated page's, `back` the matrix from page space to it.
    """
    width, height = size
    turn = rotation // 90 % 4
    shown = ((1, 0, 0, 1, 0, 0), (0, 1, -1, 0, height, 0),
             (-1, 0, 0, -1, width, height), (0, -1, 1, 0, 0, width))[turn]
    return multiply(back, shown)


def inverted(matrix):
    a, b, c, d, e, f = matrix
    scale = a * d - b * c
    return (d / scale, -b / scale, -c / scale, a / scale,
            (c * f - d * e) / scale, (b * e - a * f) / scale)
