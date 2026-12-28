"""
The pages as the greyscale view shows them: what becomes of each one.

The frame says it. Neutral stands for grey and petrol for colour; a thin frame
is Trimwerk's own finding, a thick one was set by hand. A page that is grey in the
file already has only a dashed outline, for nothing happens to it.
"""
from PIL import Image
from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QSizePolicy

from tools.app_state import AppState
from tools.i18n import tr
from tools.leased_render import LeasedThumbTask
from tools.pure_black import brightness_curve
from tools.render.caches import _ThumbnailCache
from tools.render.placeholder import paint_page_number
from tools.render.queue import _render_queue, _thumb_render_width, _ThumbSignals
from tools.theme import _TV, _register_themed
from tools.thumbnail_size import card_height, default_card_width
from tools.viewer.page_grid import CARD_CAPTION, GAP, MARGIN, CardGrid, card_size
from tools.viewer.search_marks import SearchMarks, paint_marks

# Colour of the frame, width of the frame, what stands below the page.
LOOKS = {
    "already":     (None,          0, "schon grau"),
    "grey":        ("grey_found",  3, "wird grau"),
    "grey_hand":   ("grey_hand",   5, "immer grau"),
    "colour":      ("colour_found", 3, "bleibt farbig"),
    "colour_hand": ("colour_hand", 5, "immer farbig"),
}
_EDGE = 8          # between the frame of a card and the page in it


def _brighter(image, photos, places):
    """The picture of a grey page with lighter or darker images on it."""
    image = image.convertToFormat(QImage.Format.Format_Grayscale8)
    width, height = image.width(), image.height()
    page = Image.frombytes("L", (width, height), image.constBits().asstring(image.sizeInBytes()),
                           "raw", "L", image.bytesPerLine(), 1)
    # Where two images overlap, each spot is changed once.
    mask = Image.new("1", page.size)
    for left, top, right, bottom in places:
        mask.paste(1, (round(left * width), round(top * height),
                       round(right * width), round(bottom * height)))
    page.paste(page.point(brightness_curve(photos)), mask=mask)
    return QImage(page.tobytes(), width, height, width,
                  QImage.Format.Format_Grayscale8).copy()


class GreyGrid(CardGrid):
    """One widget that paints its cards. A page here has no controls of its own,
    and a book of a thousand pages then costs no more than what is in sight."""

    clicked = pyqtSignal(int, object)       # position, keyboard modifiers

    def __init__(self):
        super().__init__()
        self._card_w = default_card_width(self)
        self._card_h = card_height(self._card_w)
        self._cards = []            # the page number each card shows while loading
        self._looks = []
        self._captions = []         # what stands below each page
        self._original = False      # show the pages as they are, to compare
        self._text_path, self._text_pages = "", frozenset()
        self._photos, self._photo_places = 0, {}
        self._start = None          # first page of a range that is being chosen
        self._path = ""
        self._images = {}
        self._asked = {}            # the width each page was asked for
        self._pictures = {}
        self._hover = -1
        self._tasks = []
        self._generation = 0
        self._scroll_connected = False
        self._signals = _ThumbSignals()
        self._signals.ready.connect(self._thumb_ready)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("greyGrid")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        _register_themed(self)
        SearchMarks.get().changed.connect(self.update)

    def _apply_theme(self):
        self.update()

    # ── What it shows ─────────────────────────────────────────────────────────

    def set_pages(self, path, numbers):
        """`numbers`: the source page index of each displayed page."""
        self.stop_thumbnail_work()
        self._path = path
        self._cards = list(numbers)
        self._looks = [None] * len(self._cards)
        self._captions = [""] * len(self._cards)
        self._text_path, self._text_pages = "", frozenset()
        self._photo_places = {}
        self._start, self._hover = None, -1
        self._images.clear()
        self._asked.clear()
        self._pictures.clear()
        self._rebuild()

    def set_looks(self, looks, captions=None):
        """Say what becomes of every page. Repaints the ones that changed."""
        captions = captions or [tr(LOOKS[look][2]) for look in looks]
        for pos, now in enumerate(zip(looks, captions)):
            if (self._looks[pos], self._captions[pos]) != now:
                self._looks[pos], self._captions[pos] = now
                self.update(self._card_rect(pos).toAlignedRect())

    def set_original(self, original):
        """Show the pages as they are now instead of as they will be."""
        if self._original != original:
            self._original = original
            self._other_source(self._text_pages)
            self.update()

    def set_grey_text(self, path, pages):
        """`path` is a copy of the document in which the text of `pages` is grey."""
        pages = frozenset(pages) if path else frozenset()
        if (path, pages) != (self._text_path, self._text_pages):
            other = pages | self._text_pages if path != self._text_path else \
                pages ^ self._text_pages
            self._text_path, self._text_pages = path, pages
            self._other_source(other)

    def _other_source(self, pages):
        """These pages come from another file now. The old picture stays until the
        new one is there."""
        if not pages:
            return
        self.stop_thumbnail_work()
        for pos in pages:
            self._asked.pop(pos, None)
        self._schedule_visible()

    def _source(self, pos):
        return self._text_path if pos in self._text_pages and not self._original else self._path

    def set_photos(self, photos, places=None):
        """How much lighter the images of grey pages get, -1 to 1, and where they
        are on each page."""
        if places is not None:
            self._photo_places = places
        if photos != self._photos or places is not None:
            self._photos = photos
            self.update()

    def set_range_start(self, pos):
        for place in {self._start, pos} - {None}:
            self.update(self._card_rect(place).toAlignedRect())
        self._start = pos

    # ── Layout ────────────────────────────────────────────────────────────────

    def _shown_width(self):
        """A card wider than the view is shown as wide as the view."""
        room = (self.width() or 800) - 2 * MARGIN - (card_size(0, 0)[0])
        return max(60, min(self._card_w, room))

    def _cell_size(self):
        width = self._shown_width()
        w, h = card_size(width, card_height(width))
        return w + GAP, h + GAP

    def _rebuild(self):
        self._pictures.clear()
        self._relayout()

    def _relayout(self):
        rows = -(-len(self._cards) // self._per_row())
        self.setMinimumHeight(2 * MARGIN + rows * self._cell_size()[1])
        self._connect_scroll()
        self._schedule_visible()
        self.update()
        self.view_changed.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout()

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_visible()

    def hideEvent(self, event):
        self.stop_thumbnail_work()
        super().hideEvent(event)

    def _card_rect(self, pos):
        columns = self._per_row()
        cell_w, cell_h = self._cell_size()
        return QRectF(self._row_left(columns, cell_w) + pos % columns * cell_w,
                      MARGIN + pos // columns * cell_h, cell_w - GAP, cell_h - GAP)

    def _positions(self, top, bottom):
        """The cards whose row touches this part of the grid."""
        columns, pitch = self._per_row(), self._cell_size()[1]
        first = max(0, int((top - MARGIN) // pitch)) * columns
        last = max(0, int((bottom - MARGIN) // pitch) + 1) * columns
        return range(min(first, len(self._cards)), min(last, len(self._cards)))

    def _pos_at(self, point):
        for pos in self._positions(point.y(), point.y()):
            if self._card_rect(pos).contains(point):
                return pos
        return -1

    # ── Thumbnails: the page manager's cache and queue, for what is in sight ──

    def _schedule_visible(self, _=None):
        if not self._cards or not self._path or not self.isVisible():
            return
        area = self._get_scroll_area()
        top = area.verticalScrollBar().value() if area is not None else 0
        room = area.viewport().height() if area is not None else self.height()
        wanted = self._positions(top, top + room)
        near = self._positions(top - room, top + 2 * room)
        for store in (self._images, self._pictures, self._asked):
            for pos in [pos for pos in store if pos not in near]:
                del store[pos]
        for task in self._tasks:
            if task._cidx not in wanted:
                task.cancel()
        self._tasks = [task for task in self._tasks if task._active]
        width = _thumb_render_width(max(self._shown_width() * 2, 200))
        under_way = {task._cidx for task in self._tasks if self._asked.get(task._cidx) == width}
        for pos in wanted:
            if pos in under_way or (pos in self._images and self._asked.get(pos) == width):
                continue
            self._asked[pos] = width
            path = self._source(pos)
            cached = (_ThumbnailCache.get((path, pos, 0, width))
                      or _ThumbnailCache.get_at_least(path, pos, 0, width))
            if cached is not None:
                self._take(pos, cached)
                continue
            task = LeasedThumbTask(self._generation, pos, path, pos, 0,
                                   width, self._signals)
            self._tasks.append(task)
            try:
                _render_queue.submit(task, 1)
            except Exception:
                task._queue_discard()
                raise

    def _thumb_ready(self, generation, pos, image):
        if generation == self._generation and pos < len(self._cards):
            self._take(pos, image)

    def _take(self, pos, image):
        self._images[pos] = image
        self._pictures.pop(pos, None)
        self.update(self._card_rect(pos).toAlignedRect())

    def stop_thumbnail_work(self):
        self._generation += 1
        for task in self._tasks:
            task.cancel()
        self._tasks.clear()
        # What has not arrived has to be asked for again.
        self._asked = {pos: width for pos, width in self._asked.items() if pos in self._images}

    # ── Drawing ───────────────────────────────────────────────────────────────

    def _picture(self, pos, size, grey):
        """The page as large as the card, in the colours it will have."""
        kept = self._pictures.get(pos)
        ratio = self.devicePixelRatioF()
        photos = self._photos if grey and self._photo_places.get(pos) else 0
        if kept is not None and kept[0] == (size, grey, ratio, photos):
            return kept[1]
        image = self._images[pos]
        if grey:
            image = image.convertToFormat(QImage.Format.Format_Grayscale8)
        image = image.scaled((size * ratio).toSize(), Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        if photos:
            image = _brighter(image, photos, self._photo_places[pos])
        picture = QPixmap.fromImage(image)
        picture.setDevicePixelRatio(ratio)
        self._pictures[pos] = (size, grey, ratio, photos), picture
        return picture

    def _caption(self, pos):
        if pos == self._start:
            return tr("Bereich ab hier …")
        return self._captions[pos]

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        exposed = event.rect()
        for pos in self._positions(exposed.top(), exposed.bottom()):
            self._paint_card(painter, pos)
        painter.end()

    def _paint_card(self, painter, pos):
        rect = self._card_rect(pos)
        look = self._looks[pos]
        chosen = pos == self._start
        if chosen:
            frame, thick = _TV["acc"], 4
        else:
            name, thick, _text = LOOKS.get(look, (None, 0, ""))
            frame = _TV[name] if name else None
        painter.setPen(Qt.PenStyle.NoPen)
        if look != "already" or chosen:
            painter.setBrush(QColor(_TV["soft" if chosen else
                                        "hover" if pos == self._hover else "panel"]))
            painter.drawRoundedRect(rect, 10, 10)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if frame:
            half = thick / 2
            painter.setPen(QPen(QColor(frame), thick))
            painter.drawRoundedRect(rect.adjusted(half, half, -half, -half), 10 - half, 10 - half)
        elif look == "already":
            painter.setPen(QPen(QColor(_TV["low"]), 1.5, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 9, 9)

        well = rect.adjusted(_EDGE, _EDGE, -_EDGE, -CARD_CAPTION - 8)
        if pos in self._images:
            picture = self._picture(pos, well.size(),
                                    look in ("grey", "grey_hand") and not self._original)
            size = picture.deviceIndependentSize()
            place = QRectF(well.center().x() - size.width() / 2,
                           well.center().y() - size.height() / 2, size.width(), size.height())
            painter.drawPixmap(place, picture, QRectF(picture.rect()))
            painter.setPen(QPen(QColor(0, 0, 0, 40), 1))
            painter.drawRect(place)
            marks = SearchMarks.get().on(AppState.get().page_model, pos)
            paint_marks(painter, place, marks, small=True)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        else:
            painter.fillRect(well, QColor(_TV["card_bg"]))
            paint_page_number(painter, well.toRect(), self._cards[pos])

        # "3  wird grau", centred as one, and only the number on a narrow card.
        hand = look in ("grey_hand", "colour_hand")
        strong, plain = QFont(self.font()), QFont(self.font())
        for font in (strong, plain):
            font.setPixelSize(12)
        strong.setWeight(QFont.Weight.DemiBold)
        if hand or chosen:
            plain.setWeight(QFont.Weight.DemiBold)
        plain.setItalic(look == "already" and not chosen)
        number, text = str(pos + 1), self._caption(pos)
        painter.setFont(strong)
        number_w = painter.fontMetrics().horizontalAdvance(number)
        painter.setFont(plain)
        text_w = painter.fontMetrics().horizontalAdvance(text)
        if number_w + 8 + text_w > rect.width() - 16:
            text, text_w = "", 0
        left = rect.center().x() - (number_w + (8 + text_w if text else 0)) / 2
        line = QRectF(left, rect.bottom() - CARD_CAPTION - 5, number_w + 2, CARD_CAPTION)
        middle = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        painter.setFont(strong)
        painter.setPen(QColor(_TV["soft_ink" if chosen else "ink"]))
        painter.drawText(line, middle, number)
        if text:
            painter.setFont(plain)
            painter.setPen(QColor(_TV["soft_ink" if chosen else "ink" if hand else "mid"]))
            painter.drawText(line.translated(number_w + 8, 0).adjusted(0, 0, text_w, 0),
                             middle, text)

    # ── Mouse ─────────────────────────────────────────────────────────────────

    def mouseMoveEvent(self, event):
        self._set_hover(self._pos_at(event.position()))
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._set_hover(-1)
        super().leaveEvent(event)

    def _set_hover(self, pos):
        if pos == self._hover:
            return
        for place in {pos, self._hover} - {-1}:
            if place < len(self._cards):
                self.update(self._card_rect(place).toAlignedRect())
        self._hover = pos
        self.setToolTip(self._caption(pos) if pos >= 0 else "")
        usable = pos >= 0 and self._looks[pos] != "already"
        self.setCursor(Qt.CursorShape.PointingHandCursor if usable
                       else Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event):
        pos = self._pos_at(event.position())
        if event.button() == Qt.MouseButton.LeftButton and pos >= 0:
            self.clicked.emit(pos, event.modifiers())
            event.accept()
        else:
            super().mousePressEvent(event)
