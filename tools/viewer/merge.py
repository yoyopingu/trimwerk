"""
The file-level grid, shown when several files are opened at once.

The same idea as the page grid one level up: a card per file, dragged into the
order they should be merged in, with a preview of each. Picking several files
opens this instead of guessing which one was meant.
"""
import logging
import os
import re

from PIL import Image
from PyQt6 import sip
from PyQt6.QtCore import QLocale, QMimeData, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QDrag, QFont, QFontMetrics, QImage, QKeySequence, QPainter, QPen, QPixmap,
                         QShortcut)
from PyQt6.QtWidgets import (QApplication, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from tools._base import make_separator
from tools.app_state import AppState
from tools.controls import CommandRow
from tools.i18n import tr
from tools.icons import paint_icon
from tools.input_formats import IMAGE_EXTS
from tools.multi_open import input_problem
from tools.jobs import submit
from tools.message_line import MessageLine
from tools.preview_status import PreviewStatusBar
from tools.render.caches import _ThumbnailCache
from tools.render.images import pil_to_qpixmap
from tools.render.queue import _ThumbSignals, _ThumbTask, _render_queue, _thumb_render_width
from tools.theme import _DROP_THICKNESS, _TV, _paint_drop_marker, _register_themed
from tools.thumbnail_size import card_height, default_card_width
from tools.viewer.model import _parse_positions, _positions_to_str
from tools.viewer.navigation import GridNavigation
from tools.viewer.options_column import OptionsColumn
from tools.viewer.page_grid import (CARD_CAPTION, CARD_H, CARD_SPACING, CARD_W, GAP, MARGIN,
                                    CardGrid, card_size, focus_grid, paint_card)
from tools.viewer.scrollbar import use_slim_scrollbars
from tools.viewer.shortcuts import ThumbGridShortcutFilter


# What a file is called by its owner, and the sign it gets where its first page
# cannot be shown: a letter on the colour of the program.
_WORD, _EXCEL, _POINT = ("W", "#2b6cb0"), ("X", "#2f855a"), ("P", "#c05621")
_KINDS = {
    ".pdf": ("PDF",), ".jpg": ("JPEG",), ".jpeg": ("JPEG",), ".png": ("PNG",),
    ".tif": ("TIFF",), ".tiff": ("TIFF",), ".bmp": ("BMP",), ".webp": ("WebP",),
    ".docx": ("Word", *_WORD), ".doc": ("Word", *_WORD),
    ".odt": ("Writer", *_WORD), ".rtf": ("RTF", *_WORD), ".pages": ("Pages", *_WORD),
    ".xlsx": ("Excel", *_EXCEL), ".xls": ("Excel", *_EXCEL), ".ods": ("Calc", *_EXCEL),
    ".pptx": ("PowerPoint", *_POINT), ".ppt": ("PowerPoint", *_POINT),
    ".odp": ("Impress", *_POINT),
}


def _extension(path):
    return os.path.splitext(path)[1].lower()


def file_kind(path):
    """(name, letter, colour) of a file by its ending."""
    ext = _extension(path)
    name, *sign = _KINDS.get(ext, (ext.lstrip(".").upper() or tr("Datei"),))
    return (name, *(sign or (name[:1], "#6a6a66")))


def _unseen_page(path, width):
    """A page for a file whose own pages are not known before it is converted."""
    _name, letter, colour = file_kind(path)
    picture = QPixmap(width, round(width * 1.414))
    picture.fill(QColor("white"))
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(width / 210, width / 210)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(colour))
    painter.drawRoundedRect(QRectF(30, 38, 76, 76), 10, 10)
    painter.setBrush(QColor("#dcdcd8"))
    for line in range(9):
        painter.drawRect(QRectF(30, 150 + 14 * line, 150 if line < 8 else 90, 3))
    font = QFont()
    font.setPixelSize(52)
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("white"))
    painter.drawText(QRectF(30, 38, 76, 76), Qt.AlignmentFlag.AlignCenter, letter)
    painter.end()
    return picture


CARD_NOTE = 16        # the second line: what kind of file, how many pages


class FileCard(QFrame):
    """Thumbnail card for one file.

    The merge view is the page-manager view for files, so a file card must be
    the same card: same width, same selected look, same Ctrl-click handling and
    the same multi-drag pixmap. It used to be a near-copy of PageCard kept in
    step by hand and by one test; the drawing is now literally the same code
    (page_grid.paint_card), and only what goes on the card differs — a file
    name with a second line below it rather than a page number."""
    clicked = pyqtSignal(int)
    dragging = False          # inside QDrag.exec, so not to be deleted

    def __init__(self, pos, path, pixmap=None, parent=None,
                 card_w=CARD_W, card_h=CARD_H, pages=None, problem=""):
        super().__init__(parent)
        self.pos         = pos
        self.display_pos = pos       # same attribute name PageCard uses
        self.path        = path
        self._card_w     = card_w
        self._card_h     = card_h
        width, height = card_size(card_w, card_h)
        self.setFixedSize(width, height + CARD_NOTE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._selected           = False
        self._drag_pos           = None
        self._pending_ctrl_click = False

        self._pixmap = None
        self._pages = pages                 # None until they are counted
        self._caption = os.path.basename(path)
        self.problem = problem
        self.setToolTip(path + ("\n" + problem if problem else ""))
        if problem:
            self.setAccessibleName(self._caption + ", " + problem)
        elif pixmap is not None:
            self.set_pixmap(pixmap)
        else:
            self._load_local_preview()

    def pixmap(self):
        return self._pixmap

    def set_pixmap(self, pm):
        if pm is None or pm.isNull(): return
        self._pixmap = pm.scaled(
            self._card_w, self._card_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        self.update()

    def set_image(self, image: QImage):
        """Called from the GUI thread with a freshly rendered QImage (same entry
        point as PageCard, so the shared render queue can drive both)."""
        self.set_pixmap(QPixmap.fromImage(image))

    def paintEvent(self, _e):
        paint_card(self, self._pixmap, "", self._card_w, self._card_h, self._selected,
                   page_index=0 if not self.problem and _extension(self.path) == ".pdf" else None,
                   stacked=not self.problem and (self._pages or 0) > 1)
        if self._caption:
            painter = QPainter(self)
            if self.problem:
                colour = QColor(_TV["bad"])
                box = QRectF(0, 0, self._card_w * .78, self._card_h * .78)
                box.moveCenter(QRectF(self.rect()).center())
                box.translate(0, -(CARD_CAPTION + CARD_NOTE + CARD_SPACING) / 2)
                painter.setPen(QPen(colour, 2, Qt.PenStyle.DashLine))
                painter.drawRect(box)
                sign = QRectF(0, 0, 38, 38)
                sign.moveCenter(box.center())
                paint_icon(painter, "warn", sign, colour)
            self._paint_caption(painter)
            painter.end()

    def _paint_caption(self, painter):
        """The position, which is the order of the merge, then the name, and
        what becomes of the file on a line of its own."""
        size = max(9, min(13, self._card_w // 10))
        font, bold = QFont(painter.font()), QFont(painter.font())
        font.setPixelSize(size)
        bold.setPixelSize(size)
        bold.setBold(True)
        number = str(self.pos + 1)
        number_w = QFontMetrics(bold).horizontalAdvance(number) + 6
        measure = QFontMetrics(font)
        name = measure.elidedText(self._caption, Qt.TextElideMode.ElideMiddle,
                                  self._card_w - number_w)
        name_w = measure.horizontalAdvance(name) + 2
        area = self.rect()
        left = (area.width() - number_w - name_w) / 2
        top = area.height() - CARD_NOTE - CARD_CAPTION - CARD_SPACING
        middle = Qt.AlignmentFlag.AlignVCenter
        painter.setPen(QColor(_TV["text"]))
        painter.setFont(bold)
        painter.drawText(QRectF(left, top, number_w, CARD_CAPTION), middle, number)
        painter.setFont(font)
        painter.drawText(QRectF(left + number_w, top, name_w, CARD_CAPTION), middle, name)
        font.setPixelSize(max(9, size - 1))
        painter.setFont(font)
        painter.setPen(QColor(_TV["bad" if self.problem else "dim"]))
        note = QFontMetrics(font).elidedText(
            self.note(), Qt.TextElideMode.ElideRight, self._card_w)
        painter.drawText(QRectF(0, top + CARD_CAPTION - 2, area.width(), CARD_NOTE),
                         Qt.AlignmentFlag.AlignCenter, note)

    def note(self):
        if self.problem:
            return self.problem
        kind = file_kind(self.path)[0]
        if _extension(self.path) != ".pdf":
            return tr("{p0}, wird umgewandelt").format(p0=kind)
        if not self._pages:
            return kind
        return f"{kind}, " + (tr("1 Seite") if self._pages == 1
                              else tr("{p0} Seiten").format(p0=self._pages))

    def set_pages(self, pages):
        self._pages = pages
        self.update()

    def _load_local_preview(self):
        """Non-PDF files: images render from disk, everything else says what it is.
        PDF thumbnails come from the shared render queue via FileGrid."""
        ext = os.path.splitext(self.path)[1].lower()
        if ext == ".pdf":
            return
        try:
            if ext in IMAGE_EXTS:
                pixmap = QPixmap(self.path)
                if pixmap.isNull():
                    # Qt and Pillow do not ship the same codecs. Newly exposed
                    # image formats still need a thumbnail in the merge grid.
                    with Image.open(self.path) as image:
                        image.thumbnail((self._card_w * 2, self._card_h * 2))
                        pixmap = pil_to_qpixmap(image.convert('RGBA'))
                self.set_pixmap(pixmap)
                return
        except Exception:
            logging.info("no preview for %s", self.path, exc_info=True)
        self.set_pixmap(_unseen_page(self.path, max(210, self._card_w * 2)))

    def set_selected(self, sel):
        sel = bool(sel)
        if sel != self._selected:
            self._selected = sel
            self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        self._drag_pos = e.position().toPoint()
        ctrl = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
        # Ctrl+click on a selected card: defer, so a following drag keeps the
        # whole selection (exactly what PageCard does).
        if ctrl and self._selected:
            self._pending_ctrl_click = True
        else:
            self._pending_ctrl_click = False
            self.clicked.emit(self.pos)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._pending_ctrl_click:
            self._pending_ctrl_click = False
            self.clicked.emit(self.pos)

    def mouseMoveEvent(self, e):
        if not (e.buttons() & Qt.MouseButton.LeftButton): return
        if self._drag_pos is None: return
        if (e.position().toPoint()-self._drag_pos).manhattanLength() < 12: return
        self._pending_ctrl_click = False

        grid = self.parent()
        while grid and not isinstance(grid, FileGrid):
            grid = grid.parent()
        if not self._selected:
            self.clicked.emit(self.pos)
        is_multi = bool(grid and self._selected and len(grid._selected) > 1)

        drag = QDrag(self)
        mime = QMimeData()
        mime.setText(f"multi:{self.pos}" if is_multi else str(self.pos))
        drag.setMimeData(mime)
        if is_multi and grid:
            pm = QPixmap(self.size()); pm.fill(QColor(_TV['border']))
            p = QPainter(pm); p.setPen(QColor(_TV['text']))
            f = QFont(); f.setPointSize(11); f.setBold(True); p.setFont(f)
            p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter,
                       tr('{p0} Dateien').format(p0=len(grid._selected)))
            p.end()
        else:
            pm = QPixmap(self.size()); self.render(pm)
        drag.setPixmap(pm); drag.setHotSpot(e.position().toPoint())
        self.dragging = True
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            self.dragging = False


class FileGrid(CardGrid):
    """Grid of FileCards — the file-level twin of PageGrid: same zoom, same
    Ctrl/Shift selection, same drag & drop, and PDF thumbnails come off the same
    shared render queue instead of a thread per card."""
    order_changed          = pyqtSignal()
    order_about_to_change  = pyqtSignal()  # fired before a drag reorders the list
    selection_changed      = pyqtSignal(int)   # pos of the card that was clicked

    def __init__(self, paths, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._paths          = list(paths)
        self.problems = {}
        self.page_counts     = {}         # path -> pages, 0 if it cannot be read
        self._cards          = []
        self._selected       = set()
        self._last_selected  = -1
        self._last_click_pos = None       # for Shift+click ranges
        self._drop_indicator = -1
        self._card_w         = default_card_width(self)
        self._card_h         = card_height(self._card_w)
        self._thumb_gen      = 0
        self._thumb_tasks    = []
        self._thumb_signals  = _ThumbSignals()
        self._thumb_signals.ready.connect(self._on_thumb_ready)
        self._scroll_connected = False
        self.setAcceptDrops(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._rebuild()
        _register_themed(self)

    def _apply_theme(self):
        self._rebuild()

    def _outer_size(self, card_w, card_h):
        width, height = card_size(card_w, card_h)
        return width, height + CARD_NOTE

    def set_page_count(self, path, pages):
        self.page_counts[path] = pages
        for card in self._cards:
            if card.path == path:
                card.set_pages(pages)

    def _render_w(self):
        return _thumb_render_width(max(self._card_w * 2, 200))

    def _rebuild(self):
        if getattr(self, "_rebuilding", False):
            return
        self._rebuilding = True
        try:
            for t in self._thumb_tasks: t.cancel()
            self._thumb_tasks.clear()
            self._thumb_gen += 1
            old_cards = self._cards[:]
            old_pm = {c.path: c.pixmap() for c in old_cards
                      if c.pixmap() and not c.pixmap().isNull()}
            self.problems = {path: self.problems.get(path) or input_problem(path)
                             for path in dict.fromkeys(self._paths)}
            self._cards = []
            render_w = self._render_w()
            for i, path in enumerate(self._paths):
                pm = None
                if not self.problems[path] and _extension(path) == ".pdf":
                    cached = (_ThumbnailCache.get((path, 0, 0, render_w))
                              or _ThumbnailCache.get_any(path, 0, 0))
                    if cached is not None:
                        pm = QPixmap.fromImage(cached)
                    else:
                        pm = old_pm.get(path)
                card = FileCard(i, path, pm, self, self._card_w, self._card_h,
                                pages=self.page_counts.get(path), problem=self.problems[path])
                card.clicked.connect(self._on_click)
                card.set_selected(i in self._selected)
                self._cards.append(card)
            for c in old_cards:
                c.hide(); c.deleteLater()
            self._relayout()
            QTimer.singleShot(0, self._connect_scroll)
            QTimer.singleShot(0, self._schedule_visible)
        finally:
            self._rebuilding = False

    # ── lazy PDF thumbnails on the shared queue ───────────────────────────────
    def _schedule_visible(self, _=None):
        if not self._cards: return
        sa = self._get_scroll_area()
        if sa is not None:
            scroll_y   = sa.verticalScrollBar().value()
            viewport_h = sa.viewport().height() or 600
            y_min = max(0, scroll_y - viewport_h); y_max = scroll_y + 2*viewport_h
        else:
            y_min, y_max = 0, 9_999_999
        per_row = self._per_row()
        cell_h  = self._cell_size()[1]
        row_min = max(0, int((y_min - MARGIN) // cell_h))
        row_max = int((y_max - MARGIN) // cell_h) + 1
        gen = self._thumb_gen
        for i, card in enumerate(self._cards):
            if i // per_row < row_min or i // per_row > row_max: continue
            self._maybe_schedule(i, gen)

    def _maybe_schedule(self, cidx, gen):
        if cidx >= len(self._cards): return
        card = self._cards[cidx]
        if card.problem or _extension(card.path) != ".pdf": return
        render_w = self._render_w()
        cached = _ThumbnailCache.get((card.path, 0, 0, render_w))
        if cached is not None:
            # Another view can populate the shared cache after this card was
            # built. Skipping the task without applying it leaves a blank card.
            card.set_image(cached)
            return
        self._thumb_tasks = [t for t in self._thumb_tasks if t._active]
        for t in self._thumb_tasks:
            if t._cidx == cidx: return
        task = _ThumbTask(gen, cidx, card.path, 0, 0, render_w, self._thumb_signals)
        self._thumb_tasks.append(task)
        _render_queue.submit(task, 1)

    def _on_thumb_ready(self, gen, cidx, image):
        if gen != self._thumb_gen: return
        if 0 <= cidx < len(self._cards):
            self._cards[cidx].set_image(image)

    # ── layout ────────────────────────────────────────────────────────────────
    def _relayout(self):
        if not self._cards:
            self.setMinimumHeight(200)
            self.view_changed.emit()
            return
        pr = self._per_row()
        cell_w, cell_h = self._cell_size()
        rows   = (len(self._cards)+pr-1)//pr
        left   = self._row_left(pr, cell_w)
        for i, card in enumerate(self._cards):
            card.move(left+i%pr*cell_w, MARGIN+i//pr*cell_h)
            card.show()
        self.setMinimumHeight(MARGIN+rows*cell_h+MARGIN)
        self.update()
        self.view_changed.emit()

    def resizeEvent(self, e):
        self._relayout(); self._schedule_visible()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._drop_indicator < 0 or not self._cards: return
        pr     = self._per_row()
        cell_w, cell_h = self._cell_size()
        left   = self._row_left(pr, cell_w)
        pos    = min(self._drop_indicator, len(self._cards))
        p = QPainter(self)
        if pr == 1:
            y = MARGIN + pos*cell_h - GAP//2
            _paint_drop_marker(p, left, y - _DROP_THICKNESS/2.0,
                               self._cards[0].width(), horizontal=True)
        else:
            col = pos%pr; row = pos//pr
            x   = left+col*cell_w-GAP//2
            y   = MARGIN+row*cell_h
            _paint_drop_marker(p, x - _DROP_THICKNESS/2.0, y, self._card_h)
        p.end()

    def _pos_from_point(self, pt):
        # Same rule as PageGrid._pos_from_point, including the past-the-end
        # guard. Clamping the cell index to n-1 first and only then applying the
        # half-cell test made the marker flip between "before" and "after" the
        # last card as the cursor swept across the empty space beyond it.
        if not self._cards: return 0
        n      = len(self._cards)
        pr     = self._per_row()
        cell_w, cell_h = self._cell_size()
        rel_x  = pt.x()-self._row_left(pr, cell_w); rel_y = pt.y()-MARGIN
        if pr == 1:
            for i in range(n):
                top    = MARGIN + i*cell_h
                bottom = top + self._card_h
                if pt.y() < (top + bottom) // 2:
                    return i
            return n
        col    = max(0, min(rel_x//cell_w, pr-1))
        row    = max(0, rel_y//cell_h)
        pos    = row*pr + col
        if pos >= n:
            return n
        if rel_x - col*cell_w > cell_w//2:
            pos += 1
        return min(pos, n)

    # ── selection (Ctrl toggles, Shift selects a range — as in PageGrid) ──────
    def mousePressEvent(self, e):
        # Click on empty background clears the selection, as in PageGrid. The
        # file grid simply had no handler, so a picked thumbnail could not be
        # unpicked by clicking beside it.
        if e.button() == Qt.MouseButton.LeftButton:
            self.deselect_all()
        super().mousePressEvent(e)

    def _on_click(self, pos):
        mods  = QApplication.keyboardModifiers()
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        ctrl  = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if shift and self._last_click_pos is not None:
            lo, hi = sorted((self._last_click_pos, pos))
            self._selected |= set(range(lo, hi+1))
        elif ctrl:
            self._selected ^= {pos}
            self._last_click_pos = pos
        else:
            self._selected = {pos}
            self._last_click_pos = pos
        self._last_selected = pos
        self._update_selection()
        self.selection_changed.emit(pos)

    def _active_card(self):
        return self._last_selected if self._last_selected in self._selected else None

    def _select_to(self, pos, extend):
        if not extend or self._last_click_pos is None:
            self._last_click_pos = pos
        lo, hi = sorted((self._last_click_pos, pos))
        self._selected = set(range(lo, hi + 1))
        self._last_selected = pos
        self._update_selection()
        self.selection_changed.emit(pos)

    def _update_selection(self):
        for i, c in enumerate(self._cards):
            c.set_selected(i in self._selected)

    def select_all(self):
        self._selected = set(range(len(self._paths)))
        self._update_selection(); self.selection_changed.emit(self._last_selected)

    def deselect_all(self):
        self._selected.clear(); self._last_selected = -1; self._last_click_pos = None
        self._update_selection(); self.selection_changed.emit(-1)

    # ── drag & drop ───────────────────────────────────────────────────────────
    def handle_drop(self, from_pos, to_pos, multi=False):
        self._drop_indicator = -1; self.update()
        if not 0 <= from_pos < len(self._paths):
            return
        if multi:
            picked = [self._paths[i] for i in sorted(self._selected)
                      if 0 <= i < len(self._paths)]
            if not picked: return
            before = sum(1 for i in self._selected if i < to_pos)
            rest   = [p for i, p in enumerate(self._paths) if i not in self._selected]
            ins    = max(0, min(to_pos - before, len(rest)))
            paths = rest[:ins] + picked + rest[ins:]
            selected = set(range(ins, ins+len(picked)))
        else:
            paths = self._paths[:]
            p = paths.pop(from_pos)
            ins = to_pos-1 if from_pos < to_pos else to_pos
            ins = max(0, min(ins, len(paths)))
            paths.insert(ins, p)
            selected = {ins}
        if paths == self._paths:
            return
        # Snapshot only a real change; a no-op must not discard redo history.
        self.order_about_to_change.emit()
        self._paths = paths
        self._selected = selected
        self._last_selected = ins
        self._last_click_pos = self._last_selected
        self._rebuild(); self.order_changed.emit()
        self.selection_changed.emit(self._last_selected)

    def dragEnterEvent(self, e):
        if self._owns_drag(e): e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if not self._owns_drag(e): return
        e.acceptProposedAction()
        self._drop_indicator = self._pos_from_point(e.position().toPoint())
        self.update()

    def dragLeaveEvent(self, e):
        self._drop_indicator = -1; self.update()

    def dropEvent(self, e):
        if not self._owns_drag(e): return
        to = self._drop_indicator
        if to < 0: to = self._pos_from_point(e.position().toPoint())
        self._drop_indicator = -1; self.update()
        text = e.mimeData().text()
        e.acceptProposedAction()
        try:
            if text.startswith("multi:"):
                self.handle_drop(int(text.split(":")[1]), to, multi=True)
            else:
                self.handle_drop(int(text), to)
        except (ValueError, IndexError):
            pass

    def _owns_drag(self, event):
        source = event.source()
        return (isinstance(source, FileCard) and source.parent() is self
                and event.mimeData().hasText())

    # ── operations ────────────────────────────────────────────────────────────
    def remove_selected(self):
        for i in sorted(self._selected, reverse=True):
            if 0<=i<len(self._paths): self._paths.pop(i)
        self._selected.clear(); self._last_selected = -1; self._last_click_pos = None
        self._rebuild(); self.order_changed.emit(); self.selection_changed.emit(-1)

    def move_up(self):
        sel = sorted(self._selected)
        if not sel or sel[0]==0: return
        for i in sel:
            self._paths[i-1], self._paths[i] = self._paths[i], self._paths[i-1]
        self._selected = {i-1 for i in sel}
        self._last_selected = min(self._selected)
        self._last_click_pos = self._last_selected
        self._rebuild(); self.order_changed.emit()
        self.selection_changed.emit(self._last_selected)

    def move_down(self):
        sel = sorted(self._selected, reverse=True)
        if not sel or sel[0]>=len(self._paths)-1: return
        for i in sel:
            self._paths[i], self._paths[i+1] = self._paths[i+1], self._paths[i]
        self._selected = {i+1 for i in sel}
        self._last_selected = max(self._selected)
        self._last_click_pos = self._last_selected
        self._rebuild(); self.order_changed.emit()
        self.selection_changed.emit(self._last_selected)

    def reorder(self, order):
        """The files in another order, `order` being their present places. What
        is selected stays selected."""
        if sorted(order) != list(range(len(self._paths))):
            return
        self.set_state([self._paths[i] for i in order],
                       {place for place, i in enumerate(order) if i in self._selected})

    def get_paths(self): return list(self._paths)

    def insert_paths(self, at, paths):
        """Insert files at a position and leave them selected — the file-level
        twin of pasting pages into the page manager."""
        paths = [p for p in paths if p]
        if not paths: return
        at = max(0, min(at, len(self._paths)))
        self._paths[at:at] = list(paths)
        self._selected = set(range(at, at + len(paths)))
        self._last_selected  = at
        self._last_click_pos = at
        self._rebuild(); self.order_changed.emit()
        self.selection_changed.emit(self._last_selected)

    def set_state(self, paths, selected):
        """Restore a previous list and selection wholesale (undo / redo)."""
        self._paths    = list(paths)
        self._selected = {i for i in selected if 0 <= i < len(self._paths)}
        self._last_selected  = min(self._selected) if self._selected else -1
        self._last_click_pos = self._last_selected if self._selected else None
        self._rebuild(); self.order_changed.emit()
        self.selection_changed.emit(self._last_selected)


def _size_text(path):
    try:
        size = os.path.getsize(path)
    except OSError:
        return "–"
    if size >= 1_000_000:
        return f"{QLocale().toString(size / 1_000_000, 'f', 1)} MB"
    return f"{max(1, round(size / 1000))} KB"


class MergeOrderWidget(QWidget):
    merge_confirmed = pyqtSignal(list)
    open_separately = pyqtSignal(list)
    cancelled       = pyqtSignal()
    stop_requested  = pyqtSignal()          # stop converting, keep the list

    # Shared between merge previews, like ManagePanel._shared_clipboard
    _shared_clipboard: list = []

    def __init__(self, file_paths, parent=None):
        super().__init__(parent)
        self._busy        = False
        self.source_paths = list(file_paths)   # what the tab was opened with
        self.tmp_dir      = None               # set by PageViewerPanel
        self._history     = []
        self._redo_stack  = []
        self._key_filter  = None
        self._counting    = set()              # PDFs whose pages are being counted
        self._setup(file_paths)
        self.destroyed.connect(self._cleanup_filter)

    # ── keyboard ─────────────────────────────────────────────────────────────
    def showEvent(self, e):
        super().showEvent(e)
        self._sync()                # files may have been copied in another tab
        if self._key_filter is None:
            self._key_filter = ThumbGridShortcutFilter(
                lambda: self.isVisible() and not self._busy, self._grid,
                self._remove, self._copy, self._cut, self._paste,
                self._undo, self._redo)
            QApplication.instance().installEventFilter(self._key_filter)
        focus_grid(self._grid)

    def hideEvent(self, e):
        super().hideEvent(e)
        self._cleanup_filter()

    def _cleanup_filter(self):
        if getattr(self, "_key_filter", None) is not None:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self._key_filter)
            self._key_filter = None

    # ── clipboard / history, mirroring the page manager ──────────────────────
    def _save_history(self):
        self._history.append((self._grid.get_paths(), set(self._grid._selected)))
        del self._history[:-40]
        self._redo_stack.clear()
        AppState.get().history_changed.emit()

    def append_paths(self, paths):
        """Add a later file-manager delivery to this preview without losing its order.

        The launcher's next batch belongs to the preview in focus, not to a
        new preview with an independent conversion directory.
        """
        if self._busy or not paths:
            return False
        self._save_history()
        self._grid.insert_paths(len(self._grid.get_paths()), paths)
        return True

    def _copy(self):
        picked = [self._grid.get_paths()[i] for i in sorted(self._grid._selected)
                  if 0 <= i < len(self._grid.get_paths())]
        if not picked:
            self.status.setText(tr("Zuerst Dateien auswählen.")); return
        MergeOrderWidget._shared_clipboard = picked
        self._sync()
        self.status.setText(tr('{p0} Datei(en) kopiert.').format(p0=len(picked)))

    def _cut(self):
        if not self._grid._selected:
            self.status.setText(tr("Zuerst Dateien auswählen.")); return
        self._copy()
        self._save_history()
        self._grid.remove_selected()
        self._on_order_changed()

    def _paste(self):
        clip = MergeOrderWidget._shared_clipboard
        if not clip:
            self.status.setText(tr("Zwischenablage ist leer.")); return
        self._insert(clip)
        self.status.setText(tr('{p0} Datei(en) eingefügt.').format(p0=len(clip)))

    def _undo(self):
        if not self._history:
            self.status.setText(tr("Nichts rückgängig zu machen.")); return
        self._redo_stack.append((self._grid.get_paths(), set(self._grid._selected)))
        paths, sel = self._history.pop()
        self._grid.set_state(paths, sel)
        self._on_order_changed()
        self.status.setText(tr("Rückgängig."))
        AppState.get().history_changed.emit()

    def _redo(self):
        if not self._redo_stack:
            self.status.setText(tr("Nichts zu wiederholen.")); return
        self._history.append((self._grid.get_paths(), set(self._grid._selected)))
        paths, sel = self._redo_stack.pop()
        self._grid.set_state(paths, sel)
        self._on_order_changed()
        self.status.setText(tr("Wiederhergestellt."))
        AppState.get().history_changed.emit()

    def history(self, redo=False):
        if not self._busy:
            (self._redo if redo else self._undo)()

    def history_state(self):
        if self._busy:
            return False, False
        return bool(self._history), bool(self._redo_stack)

    def _setup(self, file_paths):
        # "Seiten verwalten" for files: the same column at the left, the same
        # grid beside it, and the same column at the right edge.
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._scroll = QScrollArea()
        self._scroll.setObjectName("gridScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        use_slim_scrollbars(self._scroll)
        self._grid = FileGrid(file_paths)
        self._grid.order_changed.connect(self._on_order_changed)
        self._grid.order_about_to_change.connect(self._save_history)
        self._grid.selection_changed.connect(self._on_select)
        self._scroll.setWidget(self._grid)
        view = QHBoxLayout()
        view.setContentsMargins(0, 0, 0, 0)
        view.setSpacing(0)
        view.addWidget(self._scroll, 1)
        self._navigation = GridNavigation(self._scroll, self._grid, files=True)
        view.addWidget(self._navigation)
        self._preview_status = PreviewStatusBar()
        self._preview_count = self._preview_status.add_label()
        self.status = self._preview_status.add_label()      # what was just done
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addLayout(view, 1)
        right.addWidget(self._preview_status)

        self._column = OptionsColumn()
        self._build_options(self._column)
        root.addWidget(self._column)
        root.addLayout(right, 1)

        # Keys go through the same app-level filter class the page manager uses
        # (ThumbGridShortcutFilter, installed in showEvent), so this view
        # answers to the same set. It used to register three lone QShortcuts,
        # which is why
        # Ctrl+C / Ctrl+X / Ctrl+V / Ctrl+Z did nothing here while working one
        # view over.
        self._on_select(-1)

        # Enter merges, the way Enter runs a tool in every panel. This is a
        # plain QWidget in a tab rather than a QDialog, so there is no default
        # button to inherit it from — the same two QShortcuts BasePanel
        # registers are what carry it here.
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(self._enter_pressed)

    def _build_options(self, column):
        options, section, rows = column.options, column._section, column._command_rows
        title = QLabel(tr("Dateien öffnen"))
        title.setObjectName("toolTitle")
        column.top.addWidget(title)

        section(options, tr("Auswahl"))
        self.sel_edit, self._clear_button = column._selection_field(
            options, self._apply_sel_edit, self._grid.deselect_all)
        self.sel_edit.setAccessibleName(tr("Dateien auswählen"))
        pick = column._menu(tr("Auswählen"))
        menu = pick.menu()
        menu.addAction(tr("Alle auswählen  (Strg+A)"), self._grid.select_all)
        self._clear_action = menu.addAction(
            tr("Auswahl aufheben  (Strg+D)"), self._grid.deselect_all)
        menu.addAction(tr("Auswahl umkehren"), lambda: self._select_where(
            lambda place, _path: place not in self._grid._selected))
        menu.addSeparator()
        menu.addAction(tr("Nur PDF-Dateien"), lambda: self._select_where(
            lambda _place, path: _extension(path) == ".pdf"))
        menu.addAction(tr("Dateien, die umgewandelt werden"), lambda: self._select_where(
            lambda _place, path: _extension(path) != ".pdf"))
        options.addWidget(pick)

        section(options, tr("Reihenfolge"))
        self._up_row = CommandRow("ahead", tr("Weiter nach vorn"), self._move_up)
        self._down_row = CommandRow("behind", tr("Weiter nach hinten"), self._move_down)
        rows(options, self._up_row, self._down_row)
        self._sort_button = column._menu(tr("Sortieren"))
        menu = self._sort_button.menu()
        for label, key in ((tr("Nach Name"), self._by_name), (tr("Nach Datum"), self._by_date),
                           (tr("Nach Art"), self._by_kind)):
            menu.addAction(label, lambda key=key: self._sort(key))
        menu.addSeparator()
        menu.addAction(tr("Umkehren"), lambda: self._reorder(
            list(reversed(range(len(self._grid.get_paths()))))))
        options.addWidget(self._sort_button)

        section(options, tr("Bearbeiten"))
        self._copy_row = CommandRow("copy", tr("Kopieren"), self._copy, keys=tr("Strg+C"))
        self._cut_row = CommandRow("cutt", tr("Ausschneiden"), self._cut, keys=tr("Strg+X"))
        self._remove_row = CommandRow("bin", tr("Aus der Liste nehmen"), self._remove,
                                      keys=tr("Entf"), danger=True)
        rows(options, self._copy_row, self._cut_row, self._remove_row)

        self._insert_place = section(
            options, tr("Einfügen ").strip(), note=True)    # "Insert"; the other key is "Paste"
        self._paste_row = CommandRow("paste", tr("Kopierte Dateien"), self._paste,
                                     keys=tr("Strg+V"))
        rows(options, CommandRow("folder", tr("Weitere Dateien …"), self._add_files),
             self._paste_row)

        section(options, tr("Datei"))
        facts = QGridLayout()
        facts.setHorizontalSpacing(14)
        facts.setVerticalSpacing(4)
        self._facts = []
        for line, name in enumerate((tr("Name"), tr("Art"), tr("Seiten"), tr("Größe"))):
            caption = QLabel(name)
            caption.setObjectName("dimLabel")
            value = QLabel("–")
            value.setTextFormat(Qt.TextFormat.PlainText)
            # A long name must not make the column wider.
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            facts.addWidget(caption, line, 0)
            facts.addWidget(value, line, 1)
            self._facts.append(value)
        facts.setColumnStretch(1, 1)
        options.addLayout(facts)
        options.addStretch()

        # ── The ways out, below the scrolling part ───────────────────────
        # These are what the view exists for, so they must never be scrolled
        # out of reach: at the bottom of the scrolling column they sat below
        # the fold on a standard window and "Zusammenführen" was invisible
        # until the sidebar was scrolled.
        self.log = MessageLine()
        self._stop = QPushButton(tr("Abbrechen"))
        self._stop.setObjectName("secondaryBtn")
        self._stop.clicked.connect(self.stop_requested)
        self._stop.hide()
        self.log.add_button(self._stop)
        column.foot.addWidget(self.log)
        column.foot.addWidget(make_separator())
        foot = QVBoxLayout()
        foot.setContentsMargins(18, 12, 18, 14)
        foot.setSpacing(8)
        column.foot.addLayout(foot)
        self._total = QLabel()
        self._total.setObjectName("dimLabel")
        foot.addWidget(self._total)
        self._btn_go = QPushButton(tr("Zusammenführen"))
        self._btn_go.setObjectName("actionBtn")
        self._btn_go.setToolTip(tr(
            "Alle Dateien in dieser Reihenfolge zu einem Dokument verbinden (Eingabe)"))
        self._btn_go.clicked.connect(self._confirm)
        foot.addWidget(self._btn_go)
        self._btn_single = QPushButton(tr("Einzeln öffnen"))
        self._btn_single.setToolTip(tr("Jede Datei in einem eigenen Tab öffnen"))
        self._btn_single.clicked.connect(self._do_open_separately)
        self._btn_cancel = QPushButton(tr("Abbrechen"))
        self._btn_cancel.setToolTip(tr("Tab schließen, nichts öffnen"))
        self._btn_cancel.clicked.connect(self._do_cancel)
        pair = QHBoxLayout()
        pair.setSpacing(8)
        for button in (self._btn_single, self._btn_cancel):
            button.setObjectName("secondaryBtn")
            pair.addWidget(button)
        foot.addLayout(pair)

    # ── picking and sorting ──────────────────────────────────────────────────

    def _select_where(self, wanted):
        self._pick({place for place, path in enumerate(self._grid.get_paths())
                    if wanted(place, path)})

    def mark_problems(self, reasons):
        self._grid.problems = {}
        for path in reasons:
            problem = input_problem(path)
            if not problem:
                problem = tr("PDF nicht lesbar") if _extension(path) == ".pdf" else tr("Umwandlung fehlgeschlagen")
            self._grid.problems[path] = problem
        self._grid._rebuild()
        self.select_paths(reasons)
        self._on_order_changed()

    def select_paths(self, paths):
        wanted = set(paths)
        self._select_where(lambda _place, path: path in wanted)

    def _pick(self, places):
        grid = self._grid
        grid._selected = set(places)
        grid._last_selected = min(places, default=-1)
        grid._last_click_pos = grid._last_selected if places else None
        grid._update_selection()
        self._on_select(grid._last_selected)

    @staticmethod
    def _by_name(path):
        # Seite 2 before Seite 10, and no difference between A and a.
        return [int(part) if part.isdigit() else part.casefold()
                for part in re.split(r"(\d+)", os.path.basename(path))]

    @staticmethod
    def _by_date(path):
        try:
            return os.path.getmtime(path)
        except OSError:
            return 0

    @staticmethod
    def _by_kind(path):
        return file_kind(path)[0].casefold()

    def _sort(self, key):
        paths = self._grid.get_paths()
        self._reorder(sorted(range(len(paths)), key=lambda place: key(paths[place])))

    def _reorder(self, order):
        if self._busy or order == list(range(len(order))):
            return
        self._save_history()
        self._grid.reorder(order)

    def _add_files(self):
        from tools.multi_open import file_dialog_filter
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Weitere Dateien"), "", file_dialog_filter())
        if paths:
            self._insert(paths)

    def _insert(self, paths):
        at = (max(self._grid._selected) + 1) if self._grid._selected \
             else len(self._grid.get_paths())
        self._save_history()
        self._grid.insert_paths(at, paths)

    def _enter_pressed(self):
        """Enter merges — except in the selection box, which asked for it first.

        That field's own placeholder reads "z.B. 1, 3, 5-8, 12  →  Enter", so
        Enter there is a documented instruction to apply what was typed. A
        window-wide shortcut is seen before the focused widget's own
        returnPressed, so merging on Enter unconditionally would have quietly
        broken the one thing the field tells the user to do.
        """
        if self.sel_edit.hasFocus():
            self._apply_sel_edit()
            return
        self._confirm()

    def _on_order_changed(self):
        paths = self._grid.get_paths()
        count = len(paths)
        others = sum(_extension(path) != ".pdf" and not self._grid.problems[path]
                     for path in paths)
        text = tr("1 Datei") if count == 1 else tr("{p0} Dateien").format(p0=count)
        if others:
            text += ", " + (tr("1 wird umgewandelt") if others == 1
                            else tr("{p0} werden umgewandelt").format(p0=others))
        self._total.setText(text)
        self._count_pages(paths)
        self._sync()

    def _sync(self):
        """Grey is what cannot be done now; nothing disappears."""
        count, picked = len(self._grid.get_paths()), self._grid._selected
        free = not self._busy
        self._column.body.setEnabled(free)
        self._grid.setEnabled(free)          # the list is being worked through
        for control in (self._clear_button, self._clear_action, self._copy_row,
                        self._cut_row, self._remove_row):
            control.setEnabled(bool(picked))
        self._up_row.setEnabled(bool(picked) and min(picked) > 0)
        self._down_row.setEnabled(bool(picked) and max(picked) < count - 1)
        self._sort_button.setEnabled(count > 1)
        self._paste_row.setEnabled(bool(MergeOrderWidget._shared_clipboard))
        self._insert_place.setText(tr("nach der Auswahl") if picked else tr("am Ende"))
        self._btn_go.setEnabled(free and count > 1)
        self._btn_single.setEnabled(free and count > 0)
        self._btn_cancel.setEnabled(free)
        self._preview_count.setText(tr('{p0} Dateien  ·  {p1} ausgewählt').format(
            p0=count, p1=len(picked)))

    def _apply_sel_edit(self):
        positions = _parse_positions(self.sel_edit.text(), len(self._grid.get_paths()))
        if positions:
            self._pick(positions)
        else:
            self.update_info()
        focus_grid(self._grid)      # Entf now means the files, not the numbers

    def update_info(self):
        """Keep the selection field showing the current selection in compact
        form — the page manager does the same after every selection change."""
        self.sel_edit.blockSignals(True)
        self.sel_edit.setText(_positions_to_str(sorted(i+1 for i in self._grid._selected)))
        self.sel_edit.blockSignals(False)

    def _on_select(self, _pos):
        self.update_info()
        self._show_facts()
        self._on_order_changed()

    def _show_facts(self):
        """About the one file that is picked."""
        picked, paths = self._grid._selected, self._grid.get_paths()
        path = paths[min(picked)] if len(picked) == 1 and min(picked) < len(paths) else None
        facts = ["–"] * 4
        if path:
            pages = tr("nach dem Umwandeln")
            if _extension(path) == ".pdf":
                pages = self._grid.page_counts.get(path, "…") or "?"
            if self._grid.problems[path]:
                pages = "–"
            facts = [os.path.basename(path), file_kind(path)[0], str(pages), _size_text(path)]
        for label, text in zip(self._facts, facts):
            label.setText(text)
            label.setToolTip(text if label is self._facts[0] and path else "")

    def _count_pages(self, paths):
        """In a job: a large file would stop the window."""
        new = [path for path in dict.fromkeys(paths) if _extension(path) == ".pdf"
               and not self._grid.problems[path] and path not in self._grid.page_counts
               and path not in self._counting]
        if not new:
            return
        self._counting.update(new)

        def count(job):
            from pypdf import PdfReader
            for path in new:
                if job.cancelled:
                    return
                try:
                    with PdfReader(path, strict=False) as reader:
                        job.emit_data((path, len(reader.pages)))
                except Exception:       # locked or damaged; opening it says so
                    logging.info("pages not counted: %s", path, exc_info=True)
                    job.emit_data((path, 0))

        def show(found):
            if sip.isdeleted(self):
                return
            self._counting.discard(found[0])
            self._grid.set_page_count(*found)
            self._show_facts()

        # Stopping a conversion stops this as well; what is left is asked again.
        submit(count, owner=self, name="count-pages", on_data=show,
               on_finished=lambda: self._counting.difference_update(new))

    def _move_up(self):
        if not self._grid._selected or min(self._grid._selected) == 0:
            return
        self._save_history()
        self._grid.move_up()
        self._on_order_changed()

    def _move_down(self):
        if not self._grid._selected or max(self._grid._selected) >= len(self._grid.get_paths()) - 1:
            return
        self._save_history()
        self._grid.move_down()
        self._on_order_changed()

    def _remove(self):
        if not self._grid._selected:
            self.status.setText(tr("Zuerst Dateien auswählen.")); return
        self._save_history()
        self._grid.remove_selected()
        self._on_order_changed()

    def set_busy(self, busy):
        """Latch the view while a conversion runs. Every button that starts or
        aborts work goes dead, so a double click — or a click on the second
        button while the first one's work is in flight — cannot start a second
        run behind the first one."""
        self._busy = bool(busy)
        self._stop.setVisible(self._busy)
        self._stop.setEnabled(True)
        self.log.set_running(tr("Dateien werden umgewandelt …") if self._busy else None)
        self._sync()

    def show_progress(self, text):
        if self._busy:
            self.log.set_running(text)

    def _confirm(self):
        if self._busy:
            return
        paths = self._grid.get_paths()
        logging.debug(f"MergeOrderWidget._confirm: {paths}")
        if len(paths) < 2:      # nothing to join; the button is grey as well
            return
        self.set_busy(True)
        self.merge_confirmed.emit(paths)

    def _do_open_separately(self):
        if self._busy:
            return
        paths = self._grid.get_paths()
        if not paths:
            return
        self.set_busy(True)
        self.open_separately.emit(paths)

    def _do_cancel(self):
        if self._busy:
            return
        self._busy = True        # one cancel only — the tab is about to go
        self._sync()
        self.cancelled.emit()
