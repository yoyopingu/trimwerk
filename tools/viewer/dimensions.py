"""
Distances for the guides that stay on every page, drawn like the dimension
lines of a technical drawing: neutral, with arrows between two lines. In the
guides' orange and without arrows they could not be told from a guide.

A chain along the top (vertical guides) and down the left (horizontal guides)
reads edge – line – line – edge. The guide under the pointer also gets its
distance to both parallel edges, next to the pointer. Both follow the visible
part of the sheet, so a zoomed page still shows its numbers.
"""
from PyQt6.QtCore import Qt, QPointF, QRectF
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPolygonF

PINNED_COLOUR = QColor(255, 140, 0)
MM_PER_PT = 25.4 / 72.0

# Not from the theme: this lies on paper, which is as white in the dark theme.
_INK = QColor(69, 75, 87)
_HALO = QColor(255, 255, 255, 215)      # keeps the line in sight on a dark picture
_NUMBER = QColor(34, 38, 46)
_FRAME = QColor(139, 145, 157)

_INSET = 18          # px from the visible sheet edge to the chain on top
_INSET_LEFT = 32     # the numbers lie across this one and need their width
_OFFSET = 24         # px between the pointer and its guide's own distances
_GAP = 2             # px between a guide and the arrow that points at it
_ARROW = 8


def chain(positions, extent):
    """The stretches between the sheet's edges and the guides on it, in the
    units given. Guides off the sheet (set on a larger page) measure nothing."""
    inside = sorted(p for p in positions if 0 < p < extent)
    if not inside:
        return []
    stops = [0.0, *inside, float(extent)]
    return [(a, b) for a, b in zip(stops, stops[1:]) if b - a > 0.1]


def label(points):
    return f"{round(points * MM_PER_PT, 1):g} mm"


def paint(painter, bounds, sheet, horizontal, vertical, focus=None):
    """Draw the distances.

    `sheet` is (left_px, top_px, px_per_pt, width_pt, height_pt), `horizontal`
    and `vertical` are the guides in points from the sheet's top-left corner,
    and `focus` is (axis, position_pt, pointer or None).
    """
    left, top, scale, width, height = sheet
    view = bounds.intersected(QRectF(left, top, width * scale, height * scale))
    if view.isEmpty() or not (horizontal or vertical):
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    font = QFont()
    font.setPointSize(8)
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    taken, numbers = [], []

    def dimension(across, a, b, at):
        """One stretch from `a` to `b` pt; `across` runs left to right, at
        height `at`, otherwise top to bottom at `at` pixels from the left."""
        origin = left if across else top
        first, last = origin + a * scale, origin + b * scale
        low = max(first, view.left() if across else view.top())
        high = min(last, view.right() if across else view.bottom())
        if high <= low:
            return
        point = (lambda p, q: QPointF(p, q)) if across else (lambda p, q: QPointF(q, p))
        at = int(at) + 0.5          # the middle of a pixel, or the line is two wide
        line = point(low + _GAP, at), point(high - _GAP, at)
        if high - low > 2 * _GAP:
            for colour, thick in ((_HALO, 4), (_INK, 1)):
                painter.setPen(QPen(colour, thick, cap=Qt.PenCapStyle.FlatCap))
                painter.drawLine(*line)
        size = min(_ARROW, (high - low) / 2 - _GAP - 1)
        # Where the line goes on beyond the visible part there is no arrow.
        for end, inwards, visible in ((low, 1, first >= low), (high, -1, last <= high)):
            if visible and size > 3:
                tip, back = end + inwards * _GAP, end + inwards * (_GAP + size)
                painter.setPen(QPen(_HALO, 1))
                painter.setBrush(_INK)
                painter.drawPolygon(QPolygonF([
                    point(tip, at), point(back, at - 3.5), point(back, at + 3.5)]))
        text = label(b - a)
        metrics = QFontMetricsF(font)
        box = QRectF(0, 0, metrics.horizontalAdvance(text) + 10, metrics.height() + 4)
        box.moveCenter(point((low + high) / 2, at))
        if high - low < (box.width() if across else box.height()) + 2 * _ARROW + 6:
            # No room between the arrows: the number goes beside them.
            box.translate(QPointF(0, box.height() / 2 + 9) if across
                          else QPointF(box.width() / 2 + 9, 0))
        # Narrow stretches would pile their numbers up: step the later one aside.
        step = QPointF(0, box.height() + 1) if across else QPointF(box.width() + 1, 0)
        for _ in range(8):
            if not any(box.intersects(other) for other in taken):
                break
            box.translate(step)
        taken.append(box)
        numbers.append((box, text))

    # The left column first: in the shared corner it is then the top row that
    # steps down, under its own stretch, rather than a left number sideways.
    for a, b in chain(horizontal, height):
        dimension(False, a, b, view.left() + _INSET_LEFT)
    for a, b in chain(vertical, width):
        dimension(True, a, b, view.top() + _INSET)

    if focus is not None:
        axis, position, pointer = focus
        pointer = pointer if pointer is not None else view.center()
        across = axis == "v"
        extent = width if across else height
        if 0 <= position <= extent:
            if across:
                at = min(pointer.y() + _OFFSET, view.bottom() - _INSET)
            else:
                at = min(pointer.x() + 2 * _OFFSET, view.right() - 2 * _OFFSET)
            dimension(across, 0.0, position, at)
            dimension(across, position, extent, at)

    # Last, so that no line crosses a number.
    for box, text in numbers:
        painter.setPen(QPen(_FRAME, 1))
        painter.setBrush(QColor(255, 255, 255))
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(_NUMBER)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()
