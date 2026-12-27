"""
Every icon of the application, as line drawings.

One set, one stroke, coloured from the live palette: a view asks for an icon by
name instead of drawing its own. The shapes are the ones of
docs/redesign-template.html, in the path notation of SVG on a 24 x 24 field.
They are read here instead of with QtSvg, which Linux distributions ship as a
package of its own.

`icon()` returns a QIcon that looks its colour up when it is painted, so a
button keeps its icon when the theme changes. `paint_icon()` draws one directly.
"""
import math
import re
from functools import lru_cache

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QIconEngine, QPainter, QPainterPath, QPen, QPixmap
from tools.theme import _TV

ICONS = {
    "eye": (
        "M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12ZM12 9.2a2"
        ".8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6Z"),
    "grid": "M4 4h6.5v6.5H4zM13.5 4H20v6.5h-6.5zM4 13.5h6.5V20H4zM13.5 13.5H20V20h-6.5z",
    "crop": "M7 2.5V17h14.5M2.5 7H17v14.5",
    "bookmark": "M6.5 3h11v18L12 16.5 6.5 21z",
    "book": (
        "M12 6C9.5 4.3 6.5 4 3 4.3v14C6.5 18 9.5 18.3 12 20c2.5-1.7 5.5-2 9-1.7v-14C1"
        "7.5 4 14.5 4.3 12 6Zm0 0v14"),
    "hash": "M9.5 4 7.5 20M16.5 4l-2 16M4.5 9h16M3.5 15h16",
    "scan": "M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M8 9h8M12 9v7",
    "form": "M4 5h16v5H4zM4 14h9v5H4zM16 16.5l1.7 1.7L21 15",
    "check": (
        "M12 3l7.5 2.8v5.7c0 4.5-3 7.9-7.5 9.5-4.5-1.6-7.5-5-7.5-9.5V5.8zM8.7 12l2.4 "
        "2.4 4.3-4.6"),
    "drop": "M12 3s6.5 6.8 6.5 11.2a6.5 6.5 0 0 1-13 0C5.5 9.8 12 3 12 3Z",
    "out": "M12 15V3.5M7.5 8 12 3.5 16.5 8M4 14v6h16v-6",
    "zip": "M4 9h5V4M20 9h-5V4M4 15h5v5M20 15h-5v5",
    "plug": "M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4",
    "text": "M4 20l1-4L16.5 4.5l3 3L8 19zM14 7l3 3",
    "ruler": "M2.5 8h19v8h-19zM6.5 8v3M10.2 8v4M13.9 8v3M17.6 8v4",
    "undo": "M8 5 4 9l4 4M4 9h10a5.5 5.5 0 0 1 0 11h-3",
    "redo": "M16 5l4 4-4 4M20 9H10a5.5 5.5 0 0 0 0 11h3",
    "save": "M5 4h11l4 4v12H4V5a1 1 0 0 1 1-1zM8 4v5h7V4M7.5 20v-6h9v6",
    "print": "M7 8V3.5h10V8M7 17H3.5V8h17v9H17M7 14h10v6.5H7z",
    "search": (
        "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13ZM15.3 15.3 20.5 20.5"),
    "x": "M6 6l12 12M18 6 6 18",
    "plus": "M12 5v14M5 12h14",
    "minus": "M5 12h14",
    "max": "M6 6h12v12H6z",
    "restore": "M9 9V6h9v9h-3M6 9h9v9H6z",
    "cutt": (
        "M6 4l9.5 12M18 4 8.5 16M6.5 20a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5ZM17.5 20a"
        "2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z"),
    "paste": "M8 5H5v16h14V5h-3M8.5 3h7v4h-7zM9 12h6M9 16h6",
    "folder": "M3 5.5h6l2 2.5h10v11H3zM12 10.5v6M9 13.5h6",
    "tabn": "M3 19V6h7l1.5 3H21v10z",
    "each": (
        "M3 4h5.5v7H3zM15.5 4H21v7h-5.5zM3 14h5.5v7H3zM15.5 14H21v7h-5.5zM12 4v17"),
    "every": "M5 3h14v6H5zM5 15h14v6H5zM2 12h3M8 12h3M14 12h3M20 12h2",
    "lines": "M4 6.5h16M4 12h16M4 17.5h16",
    "up": "M5.5 14.5 12 8l6.5 6.5",
    "down": "M5.5 9.5 12 16l6.5-6.5",
    "left": "M14.5 5.5 8 12l6.5 6.5",
    "right": "M9.5 5.5 16 12l-6.5 6.5",
    "back": "M11 5.5 4.5 12l6.5 6.5M4.5 12H20",
    "rl": "M4 5v5h5M4.6 10A8 8 0 1 1 4 13.5",
    "rr": "M20 5v5h-5M19.4 10A8 8 0 1 0 20 13.5",
    "bin": "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
    "copy": "M8 8h12v12H8zM16 8V4H4v12h4",
    "page": "M6 3h8l4 4v14H6zM12 10.5v6M9 13.5h6",
    "tleft": "M4 6h16M4 10.5h10M4 15h16M4 19.5h10",
    "tcenter": "M4 6h16M7 10.5h10M4 15h16M7 19.5h10",
    "tright": "M4 6h16M10 10.5h10M4 15h16M10 19.5h10",
    "tjustify": "M4 6h16M4 10.5h16M4 15h16M4 19.5h16",
    "bullet": "M9.5 6H20M9.5 12H20M9.5 18H20M4.5 6h.8M4.5 12h.8M4.5 18h.8",
    "number": (
        "M10.5 6H20M10.5 12H20M10.5 18H20M4 4.5l1.5-.8v5M3.7 14.8c.5-1.3 2.7-1 2.3.5L"
        "3.7 19h2.6"),
    "fliph": "M12 3v18M9 7v10H3zM15 7v10h6z",
    "flipv": "M3 12h18M7 9h10V3zM7 15h10v6z",
    "swap": "M4 5h9v7H4zM11 16v3h9v-7h-4M17 3v5M14.5 5.5 17 3l2.5 2.5",
    "aleft": "M4 3v18M7.5 6h12v4h-12zM7.5 14h7v4h-7z",
    "acenter": "M12 3v3M12 10v4M12 18v3M5.5 6h13v4h-13zM8.5 14h7v4h-7z",
    "aright": "M20 3v18M4.5 6h12v4h-12zM9.5 14h7v4h-7z",
    "atop": "M3 4h18M6 7.5h4v12H6zM14 7.5h4v7h-4z",
    "amiddle": "M3 12h3M10 12h4M18 12h3M6 5.5h4v13H6zM14 8.5h4v7h-4z",
    "abottom": "M3 20h18M6 4.5h4v12H6zM14 9.5h4v7h-4z",
    "lfront": "M12 13V4M8 8l4-4 4 4M4 16.5h16M4 20h16",
    "lfwd": "M12 16V6M8 10l4-4 4 4M4 20h16",
    "lbwd": "M12 8v10M8 14l4 4 4-4M4 4h16",
    "lback": "M12 11v9M8 16l4 4 4-4M4 4h16M4 7.5h16",
    "note": "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16ZM12 11v5M12 8v.1",
    "files": "M8 3.5h7l4 4V17H8zM5 7v13.5h11",
    "ahead": "M20 12H8M12.5 7 7.5 12l5 5M4 5v14",
    "behind": "M4 12h12M11.5 7l5 5-5 5M20 5v14",
    "gauge": "M4.5 17a8.5 8.5 0 1 1 15 0M12 14l4-5",
    "press": "M7 8V4h10v4M7 16H4V8h16v8h-3M7 13h10v7H7z",
    "gear": "M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4",
    "sheets": "M8 3.5h11v14H8zM5 7v13.5h11",
    "lock": "M6.5 11h11v9h-11zM9 11V8a3 3 0 0 1 6 0v3",
    "tick": "M5 12.5l4.5 4.5L19 7.5",
    "warn": "M12 4 21 19.5H3zM12 10v4.5M12 17v.1",
    "one": "M6.5 3.5h11v17h-11z",
    "fitall": (
        "M3.5 3.5h4v4h-4zM10 3.5h4v4h-4zM16.5 3.5h4v4h-4zM3.5 10h4v4h-4zM10 10h4v4h-4"
        "zM16.5 10h4v4h-4zM3.5 16.5h4v4h-4zM10 16.5h4v4h-4zM16.5 16.5h4v4h-4z"),
    "port": "M7 3.5h10v17H7z",
    "land": "M3.5 7h17v10h-17z",
    "auto": "M4 9V4h9v11H9M20 9v11H9v-9M15 9h5",
}

_TOKEN = re.compile(r"[A-Za-z]|-?(?:\d+\.?\d*|\.\d+)")
_ARGUMENTS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "A": 7, "Z": 0}


def _arc(path, start, rx, ry, turn, large, sweep, end):
    """Add an SVG arc as Bézier curves (SVG 1.1, appendix F.6)."""
    if start == end or not rx or not ry:
        path.lineTo(end)
        return
    phi = math.radians(turn)
    cos, sin = math.cos(phi), math.sin(phi)
    dx, dy = (start.x() - end.x()) / 2, (start.y() - end.y()) / 2
    x, y = cos * dx + sin * dy, cos * dy - sin * dx
    # Radii too small for the distance are enlarged until they reach.
    reach = math.sqrt(max(1.0, (x / rx) ** 2 + (y / ry) ** 2))
    rx, ry = rx * reach, ry * reach
    away = (rx * y) ** 2 + (ry * x) ** 2
    factor = math.sqrt(max(0.0, ((rx * ry) ** 2 - away) / away))
    if bool(large) == bool(sweep):
        factor = -factor
    cx, cy = factor * rx * y / ry, -factor * ry * x / rx
    middle = QPointF(cos * cx - sin * cy + (start.x() + end.x()) / 2,
                     sin * cx + cos * cy + (start.y() + end.y()) / 2)
    first = math.atan2((y - cy) / ry, (x - cx) / rx)
    span = math.atan2((-y - cy) / ry, (-x - cx) / rx) - first
    if sweep and span < 0:
        span += 2 * math.pi
    elif not sweep and span > 0:
        span -= 2 * math.pi

    def at(px, py):
        return QPointF(middle.x() + cos * rx * px - sin * ry * py,
                       middle.y() + sin * rx * px + cos * ry * py)

    parts = max(1, math.ceil(abs(span) / (math.pi / 2)))
    step = span / parts
    pull = 4 / 3 * math.tan(step / 4)
    for part in range(parts):
        a, b = first + part * step, first + (part + 1) * step
        path.cubicTo(at(math.cos(a) - pull * math.sin(a), math.sin(a) + pull * math.cos(a)),
                     at(math.cos(b) + pull * math.sin(b), math.sin(b) - pull * math.cos(b)),
                     end if part == parts - 1 else at(math.cos(b), math.sin(b)))


@lru_cache(maxsize=None)
def icon_path(name):
    """The named icon as a path on a 24 x 24 field."""
    path = QPainterPath()
    here = begin = QPointF()
    handle = None                 # the last curve's second handle, for S
    command, numbers = None, []

    def run():
        nonlocal here, begin, handle, command
        kind, relative = command.upper(), command.islower()
        base = here if relative else QPointF()
        points = [QPointF(base.x() + numbers[i], base.y() + numbers[i + 1])
                  for i in range(0, len(numbers) - 1, 2)]
        curve = None
        if kind == "M":
            here = begin = points[0]
            path.moveTo(here)
            command = "l" if relative else "L"      # further pairs are lines
        elif kind == "Z":
            path.closeSubpath()
            here = begin
        elif kind == "A":
            end = QPointF(base.x() + numbers[5], base.y() + numbers[6])
            _arc(path, here, *numbers[:5], end)
            here = end
        elif kind in "CS":
            if kind == "S":
                points.insert(0, here if handle is None else here * 2 - handle)
            path.cubicTo(*points)
            curve, here = points[1], points[2]
        else:
            here = (points[0] if kind == "L"
                    else QPointF(base.x() + numbers[0], here.y()) if kind == "H"
                    else QPointF(here.x(), base.y() + numbers[0]))
            path.lineTo(here)
        handle = curve
        numbers.clear()

    for token in _TOKEN.findall(ICONS[name]):
        if token.isalpha():
            command = token
            if token in "zZ":
                run()
            continue
        numbers.append(float(token))
        if len(numbers) == _ARGUMENTS[command.upper()]:
            run()
    return path


def paint_icon(painter, name, rect, colour, stroke=1.6):
    """Draw the icon centred in `rect`. `stroke` is on the 24 px field."""
    rect = QRectF(rect)
    size = min(rect.width(), rect.height())
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(rect.center().x() - size / 2, rect.center().y() - size / 2)
    painter.scale(size / 24, size / 24)
    painter.setPen(QPen(QColor(colour), stroke, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(icon_path(name))
    painter.restore()


class _Engine(QIconEngine):
    def __init__(self, name, colour, on):
        super().__init__()
        self._name, self._colour, self._on = name, colour, on

    def clone(self):
        return _Engine(self._name, self._colour, self._on)

    def paint(self, painter, rect, mode, state):
        colour = ("off" if mode == QIcon.Mode.Disabled
                  else self._on if state == QIcon.State.On else self._colour)
        paint_icon(painter, self._name, QRectF(rect), _TV[colour])

    def pixmap(self, size, mode, state):
        pixmap = QPixmap(size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        self.paint(painter, QRectF(0, 0, size.width(), size.height()), mode, state)
        painter.end()
        return pixmap

    def actualSize(self, size, mode, state):
        side = min(size.width(), size.height())
        return QSize(side, side)


def icon(name, colour="mid", on=None):
    """A QIcon in the palette's `colour`, greyed out where it is disabled.

    `on` is the colour while a button that carries it is checked."""
    if name not in ICONS:
        raise KeyError(name)
    return QIcon(_Engine(name, colour, on or colour))
