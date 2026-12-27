"""
Where a page has something on it, so that its white edge can be cut off.

A page made on a computer is plain: whatever is not white counts, a hairline too.
A scan is never white. Its paper is grey or yellowish and grainy, there is dust
on the glass, and the lid leaves a shadow along the edge. All of that has to be
told from what was printed, or no scan would ever have a white edge.
"""
from PIL import Image, ImageChops

from tools.render.raster import render_window_raw
from tools.render.region import page_size_pt

_DPI = 100
_MAX_SIDE = 2000                # pixels; a poster needs no finer look
_MM = 25.4

AIR = 2                         # mm left standing around what is on the page
_FAINT = 8                      # this much darker than white is something, on a clean page
_PAPER_GRAIN = 40               # and this much darker than its paper on a scan
_CELL = .5                      # mm; a scan is judged in squares of this size
_SPECK = 1.5                    # mm; dust is no larger
_SHADOW = 8                     # mm; how far a shadow reaches in from the edge


def _picture(path, index, should_cancel):
    """(darkest of the three colours per pixel, width and height in mm)."""
    width, height = page_size_pt(path, index)
    scale = min(_DPI / 72, _MAX_SIDE / max(width, height, 1))
    raw = render_window_raw(path, index, round(width * scale), round(height * scale),
                            should_cancel=should_cancel)
    if raw is None:
        return None
    pixels, w, h, stride = raw
    picture = Image.frombuffer("RGB", (w, h), pixels, "raw", "BGRX", stride, 1)
    # Pale yellow is as bright as paper, but not in blue.
    red, green, blue = picture.split()
    return (ImageChops.darker(ImageChops.darker(red, green), blue),
            width / 72 * _MM, height / 72 * _MM)


def _is_grainy(picture):
    """Whether the light parts are uneven from one pixel to the next: a scan."""
    w, h = picture.size
    if w < 3 or h < 3:
        return False
    beside = ImageChops.difference(picture.crop((0, 0, w - 1, h)), picture.crop((1, 0, w, h)))
    light = picture.crop((0, 0, w - 1, h)).point(lambda value: 255 * (value > 190))
    steps = beside.histogram(light)
    # Around letters the paper of a clean page is uneven too, but not everywhere.
    return sum(steps[1:20]) > .25 * max(1, sum(steps))


def _take_shadows(inked, columns, rows, deep):
    shadow = set()
    for count, length, start, along, inwards in (
            (rows, columns, 0, columns, 1),
            (rows, columns, columns - 1, columns, -1),
            (columns, rows, 0, 1, columns),
            (columns, rows, (rows - 1) * columns, 1, -columns)):
        for line in range(count):
            first, run = start + line * along, 0
            while run <= deep and run < length and first + run * inwards in inked:
                run += 1
            if run <= deep:
                shadow.update(range(first, first + run * inwards, inwards))
    inked -= shadow


def _scanned_box(picture, across):
    """The box of what is on a scanned page, in pixels, or None."""
    light = picture.histogram()
    paper = max(range(190, 256), key=light.__getitem__)
    near = sum(light[max(0, paper - 15):paper + 16])
    if near < .03 * sum(light):
        return 0, 0, *picture.size                # no paper to be seen: all of it counts
    cell = max(1, round(picture.width / across * _CELL))
    share = picture.point(lambda value: 255 * (value < paper - _PAPER_GRAIN)).reduce(cell)
    columns, rows = share.size
    inked = {at for at, value in enumerate(share.tobytes()) if value > 50}
    size = across / picture.width * cell          # what a cell came out as, in mm

    # What is dark from the edge inwards, but not for long, is a shadow. Where two
    # of them meet, the corner is only found once the rest of both is gone.
    _take_shadows(inked, columns, rows, round(_SHADOW / size))
    _take_shadows(inked, columns, rows, round(_SHADOW / size))

    box = None
    while inked:                                  # one patch after the other
        patch = [inked.pop()]
        left = right = patch[0] % columns
        top = bottom = patch[0] // columns
        while patch:
            at = patch.pop()
            x, y = at % columns, at // columns
            left, right, top, bottom = min(left, x), max(right, x), min(top, y), max(bottom, y)
            for below in (y - 1, y, y + 1):
                for beside in (x - 1, x, x + 1):
                    next_to = below * columns + beside
                    if 0 <= beside < columns and next_to in inked:
                        inked.discard(next_to)
                        patch.append(next_to)
        if max(right - left, bottom - top) + 1 <= round(_SPECK / size):
            continue
        found = left, top, right + 1, bottom + 1
        box = found if box is None else (min(box[0], left), min(box[1], top),
                                         max(box[2], found[2]), max(box[3], found[3]))
    if box is None:
        return None
    return (box[0] * cell, box[1] * cell,
            min(picture.width, box[2] * cell), min(picture.height, box[3] * cell))


def content_frame(path, index, should_cancel=None):
    """What would be left of a page without its white edge, in fractions of it.

    The page is taken as its file shows it, before the page manager's turn.
    Whole millimetres are cut off, and AIR is left. Returns None for a page with
    nothing on it, and all of the page where there is no edge to cut off.
    """
    seen = _picture(path, index, should_cancel)
    if seen is None:
        return None
    picture, across, down = seen
    if _is_grainy(picture):
        box = _scanned_box(picture, across)
    else:
        box = picture.point(lambda value: 255 * (value < 255 - _FAINT)).getbbox()
    if box is None:
        return None
    w, h = picture.size

    def off(share, length):
        return max(0, int(share * length - AIR)) / length

    return (off(box[0] / w, across), off(box[1] / h, down),
            1 - off(1 - box[2] / w, across), 1 - off(1 - box[3] / h, down))
