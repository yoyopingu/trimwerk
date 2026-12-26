"""
The one-page view — what the app shows by default.

Turning pages, and the zoom. The zoom is where most of this module is: past
MAX_RENDER_PX a page is no longer rendered as one bitmap but a window at a time
at the exact scale, so the view has to track which window it is holding, whether
that window still covers the viewport after a scroll, and what to put on screen
in the meantime. A gesture shows a cheap stand-in per step and renders once,
exactly, when it stops.

A few `except Exception` blocks here fall back to a harmless default (100%
zoom, no ruler guides for a page it cannot identify, the zoom-percentage
label read from `self._zoom` instead of computed from the screen) rather than
surface anything — the fallback is the correct behaviour, not a bug being
hidden. They are logged at debug level anyway, the same convention
tools/render/ uses, so a real recurring failure still shows up for anyone who
goes looking.
"""
import logging
import math
import os
import weakref
from PyQt6.QtWidgets import (QFileDialog, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QCheckBox, QDialog, QInputDialog, QLabel, QMenu,
                             QPushButton, QSizePolicy)
from PyQt6.QtCore import Qt, pyqtSignal, QTimer, QPointF, QRect, QRectF, QEvent
from PyQt6.QtGui import QKeySequence, QPixmap, QPolygonF, QTransform, QUndoCommand, QUndoStack
from PyQt6 import sip
from tools.colorspace import (cached_page_colorspaces, describe,
                              document_revision, page_colorspaces,
                              scan_document)
from tools.i18n import tr
from tools.app_state import AppState
from tools.jobs import Progress, submit
from tools.multi_open import image_dialog_filter
from tools.pagebox import crop_page_file, read_display_boxes
from tools.page_numbering import number_label
from tools.pdf_access import submit_with_unlocked_sources
from tools.pdf_text import keep_edited_page, run_text_edit
from tools.render.caches import _FullPageCache, _ThumbnailCache, _revision
from tools.render.document_cache import release
from tools.render.images import MAX_RENDER_PX, _SCALE_EPS, _good_enough
from tools.render.queue import _PageSignals, _RegionSignals, prerender_enabled, _render_queue, _target_scale
from tools.leased_render import (LeasedPageTask as _PageRenderTask,
                                 LeasedRegionTask as _RegionRenderTask)
from tools.render.region import cached_page_size_pt, covers, page_px_size, region_for_viewport, snap_scale
from tools.viewer.canvas import PdfPageCanvas
from tools.viewer.navigation import DocumentNavigation, physical_dpi
from tools.viewer.rulers import GuideHost, RulerBar, RulerCorner
from tools.viewer.scrollbar import SlimScrollBar
from tools.viewer.tab_base import owning_tab
from tools.viewer.text_editor import NEW, PageTextEditor, copied_field, copy_field
from tools.viewer.text_frame import ARROWS
from tools.viewer.viewport import (ScreenWatcher, anchored_scroll,
                                   clamp_scroll, clamp_zoom, document_track_position,
                                   sheet_offset, sync_document_track, wheel_step)
from tools.preview_status import PreviewStatusBar
from tools.theme import _TV, _register_themed


class _QuickCropDialog(QDialog):
    """Ask whether the drawn crop applies only to this page or all pages."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Grob zuschneiden"))
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Zuschnitt anwenden?")))
        self.all_pages = QCheckBox(tr("Auf alle Seiten anwenden"))
        layout.addWidget(self.all_pages)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.cancel_btn = QPushButton(tr("Abbrechen"))
        self.ok_btn = QPushButton(tr("Ausführen"))
        self.ok_btn.setDefault(True)
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self.accept)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.ok_btn)
        layout.addLayout(buttons)


def _distance(point, box, page):
    """From a point to a box in fractions of the page, in points."""
    x0, y0, x1, y1 = (value * size for value, size in zip(box, page * 2))
    return (max(x0 - point.x(), 0, point.x() - x1) ** 2 + max(y0 - point.y(), 0, point.y() - y1) ** 2)


class _PageSourceCommand(QUndoCommand):
    def __init__(self, view, model, before, after, label, status, *, text_edit=False):
        super().__init__(label)
        self._view = weakref.ref(view)
        self._model = model
        self._before = before
        self._after = after
        self._status = status
        self.text_edit = text_edit

    def source_files(self):
        for mapping in (self._before, self._after):
            yield from (source[0] for source in mapping.values() if source is not None)

    def _apply(self, mapping):
        for uid, value in mapping.items():
            if uid not in self._model.src:
                continue
            if value is None:
                self._model.foreign_src.pop(uid, None)
            else:
                self._model.foreign_src[uid] = value
        view = self._view()
        if view is not None and not sip.isdeleted(view):
            tab = owning_tab(view)
            if tab is not None:
                tab.update_page_history_sources(mapping)
            if self.text_edit:
                view._keep_picture()
            view.refresh()

    def undo(self):
        self._apply(self._before)

    def redo(self):
        self._apply(self._after)
        AppState.get().status_message.emit(self._status)


class SinglePageView(GuideHost, QWidget):
    page_changed = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pdf_path   = None
        self.model      = None
        self._current   = 0
        self._manager_active = False
        self._zoom      = 1.0   # 1.0 = Fit-to-window
        self._physical_size_mode = False
        self._physical_size_pending = False
        self._screen = ScreenWatcher(self, self._screen_changed)
        self._last_pm   = None
        self._last_zoom = 1.0
        # Which page _last_pm holds. It is a stand-in for zooming, and a
        # stand-in is only honest about the page it was rendered from — see
        # _stand_in_is_current.
        self._last_pm_key = None
        self._page_w_pt = 0.0   # page dimensions in PDF points (stored on render)
        self._page_h_pt = 0.0
        self._scroll_x  = 0.0  # Scroll-Offset (float für präzise Berechnung)
        self._scroll_y  = 0.0
        # "put me at the bottom of this page once its height is known" — see
        # _place_scroll. Never expressed as a coordinate.
        self._want_bottom = False
        self._zoom_timer = QTimer()
        self._zoom_timer.setSingleShot(True)
        self._zoom_timer.timeout.connect(self._render)
        self._size_retry_timer = QTimer()
        self._size_retry_timer.setSingleShot(True)
        self._size_retry_timer.timeout.connect(self._render)
        # Re-aims the pre-render window at wherever the user has got to. Single
        # shot and restarted on every render, so holding the arrow key down
        # queues one round of pre-rendering at the end, not one per page.
        self._prerender_timer = QTimer()
        self._prerender_timer.setSingleShot(True)
        self._prerender_timer.timeout.connect(self._prerender_all)
        self._prerender_aim = None   # page the window was last aimed at
        # Background render infrastructure
        self._render_gen     = 0
        self._render_task    = None          # current active _PageRenderTask
        self._render_zoom    = 1.0           # the zoom that task was started for
        # True while the page on screen is a stand-in scaled from another zoom.
        # Never the resting state: an exact render is in flight whenever it is set.
        self._showing_provisional = False
        # Window rendering, used past MAX_RENDER_PX (see _show_region)
        self._region_img     = None    # QPixmap of the rendered window
        self._region_rect    = None    # (px0, py0, w, h) in displayed page pixels
        self._region_scale   = 0.0
        self._region_chars   = []
        self._region_task    = None
        self._region_signals = _RegionSignals()
        self._region_signals.ready.connect(self._on_region_ready)
        # Colour-space label: the page the label is out for (None when it
        # already says the right thing), the job carrying that answer, and the
        # file revisions whose pages have all been read.
        self._cs_pending  = None
        self._cs_job      = None
        self._cs_scan_job = None
        self._box_job = None
        self._box_key = None
        self._show_page_boxes = AppState.get().show_page_boxes()
        self._cs_scanned: set = set()
        # Which page and rotation _page_w_pt/_page_h_pt currently describe
        self._dims_key = None
        self._dims_rot = None
        self._render_signals = _PageSignals()
        self._render_signals.dimensions.connect(self._on_page_dimensions)
        self._render_signals.ready.connect(self._on_page_ready)
        # Pre-render (background warm-up) state
        self._prerender_tasks: list = []
        self._rulers_on = False
        # Crop, text edits and ruler guides share it, to undo in actual order.
        self._quick_crop_undo = QUndoStack(self)
        self._quick_crop_undo.indexChanged.connect(AppState.get().history_changed)
        self._crop_job = None
        self._text_job = None
        self._text_generation = 0
        self._text_kind = ""
        self._text_queue = None         # the next request, while one is running
        self._text_lift = None          # the open field, taken off the page
        self._text_lift_shown = False
        self._text_lingers = False      # a closed field waits for the page to show it
        self._text_then = None          # what to do once the change is on the page
        self._text_wishes = []          # copy, cut or paste, asked for before the lift is in
        self._text_caret = None
        self._text_written = ()         # indices of the fields written last
        self._text_page = (1., 1.)
        self._linger_timer = QTimer(self, singleShot=True, timeout=self._end_linger)
        self._move_timer = QTimer(self, singleShot=True,
                                  timeout=lambda: self._apply_text(self._hold_written_text))
        self._swap_uid = None
        self._swap_key = None           # the page _last_pm may stand in for, see _keep_picture
        self._region_stale = False
        self._text_key = None
        self._text_regions = ()
        self._setup()
        AppState.get().page_boxes_changed.connect(self._set_page_boxes_visible)
        _register_themed(self)

    def _setup(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Haupt-Bereich: Seite + rechte Leiste
        main = QHBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        # Seiten-Anzeigebereich, mit Linealen an den Kanten (Strg+R)
        self._view = PdfPageCanvas()
        self._view.installEventFilter(self)
        self._text_editor = PageTextEditor(self._view, self)
        self._text_editor.applied.connect(self._apply_text)
        self._text_editor.command.connect(self._text_command)
        self._text_editor.cancelled.connect(self._discard_text_field)
        self._text_editor.adding.connect(self._start_adding)
        frame = self._text_editor.input
        frame.dragging.connect(self._show_text_lift)
        frame.placed.connect(self._field_dragged)
        frame.refused.connect(self._turn_refused)
        frame.released.connect(lambda: self._text_command("hold"))
        frame.menu.connect(self._open_text_menu)
        self._view.repainted.connect(self._text_repainted)
        self.page_changed.connect(self._sync_editable_text)
        main.addWidget(self._text_editor)
        self._view.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding)
        self._ruler_top  = RulerBar(horizontal=True)
        self._ruler_left = RulerBar(horizontal=False)
        self._ruler_corner = RulerCorner()
        page_area = QGridLayout()
        page_area.setContentsMargins(0, 0, 0, 0)
        page_area.setSpacing(0)
        page_area.addWidget(self._ruler_corner, 0, 0)
        page_area.addWidget(self._ruler_top,    0, 1)
        page_area.addWidget(self._ruler_left,   1, 0)
        page_area.addWidget(self._view,         1, 1)
        page_area.setRowStretch(1, 1)
        page_area.setColumnStretch(1, 1)
        # The track stays next to the sheet. Navigation has its own column,
        # so adding page controls never takes away the draggable scrollbar.
        self._vbar = SlimScrollBar(Qt.Orientation.Vertical)
        self._hbar = SlimScrollBar(Qt.Orientation.Horizontal)
        # The vertical bar is part of the window, not something that waits
        # for a zoom. The horizontal one only earns its strip once the sheet
        # is wider than the view.
        self._hbar.setVisible(False)
        self._vbar.setRange(0, 0)
        self._v_slot = 1
        self._vbar.valueChanged.connect(self._on_vscroll)
        self._hbar.valueChanged.connect(self._on_hscroll)
        page_wrap = QGridLayout()
        page_wrap.setContentsMargins(0, 0, 0, 0)
        page_wrap.setSpacing(0)
        page_wrap.addLayout(page_area, 0, 0)
        page_wrap.addWidget(self._vbar, 0, 1)
        page_wrap.addWidget(self._hbar, 1, 0)
        page_wrap.setRowStretch(0, 1)
        page_wrap.setColumnStretch(0, 1)
        main.addLayout(page_wrap, 1)
        self._navigation = DocumentNavigation(text_edit=True)
        main.addWidget(self._navigation)
        self._pen_btn = self._navigation.pen
        self._pen_btn.toggled.connect(self._set_text_edit_mode)
        self._view.text_edit_clicked.connect(self._click_text)
        self._view.text_frame_pressed.connect(self._grab_text)
        self._view.text_menu_requested.connect(self._text_menu)
        self._view.text_field_toggled.connect(self._toggle_text)
        self._view.text_area_selected.connect(self._select_text_area)
        self._view.text_place_chosen.connect(self._add_at)
        self._text_group = self._view.text_group
        self._text_group.dragging.connect(self._show_text_lift)
        self._text_group.placed.connect(self._group_dragged)
        self._text_group.refused.connect(self._turn_refused)
        self._crop_btn = self._navigation.crop
        self._crop_btn.toggled.connect(self._set_quick_crop_mode)
        self._view.crop_selected.connect(self._apply_quick_crop)
        self._view.crop_cancelled.connect(
            lambda: self._crop_btn.setChecked(False))
        self._num_lbl = self._navigation.page
        self._tot_lbl = self._navigation.total
        self._nav_btns = [self._navigation.previous, self._navigation.next]
        self._nav_btns[0].clicked.connect(self.prev_page)
        self._nav_btns[1].clicked.connect(self.next_page)
        self._num_lbl.page_requested.connect(self._jump_from_navigation)
        self._ruler_btn = self._navigation.rulers
        self._ruler_btn.clicked.connect(self._set_rulers_visible)
        self._zoom_btns = [self._navigation.zoom_out, self._navigation.zoom_in]
        for button, action in zip(self._zoom_btns, (self._zoom_out, self._zoom_in)):
            button.clicked.connect(action)
        self._navigation.actual.clicked.connect(self._zoom_actual_size)
        self._zoom_lbl = self._navigation.zoom
        # Off until Strg+R or the rail button is used. Hide them before the
        # first layout so the fitted page gets the full canvas dimensions.
        for w in (self._ruler_top, self._ruler_left, self._ruler_corner):
            w.setVisible(False)

        self._init_guide_host()
        self._view.repainted.connect(self._sync_rulers)

        layout.addLayout(main, 1)

        # Untere Info-Leiste
        self._info_bar = PreviewStatusBar()
        self._size_lbl = self._info_bar.add_label(tr("Masse: —"))
        self._color_lbl = self._info_bar.add_label(tr("Farbprofil: —"))
        self._number_status = self._info_bar.add_label()
        self._number_status.setMinimumWidth(1)
        self._number_status.setMaximumWidth(240)
        self._number_status.hide()
        layout.addWidget(self._info_bar)

        AppState.get().preview_overlay_changed.connect(self._sync_number_overlay)
        self.page_changed.connect(self._sync_number_overlay)
        self._view.repainted.connect(self._sync_number_overlay)

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._apply_theme()

    def _apply_theme(self):
        t = _TV
        self._view.setStyleSheet(f"background:{t['viewer_bg']};")

    def _sync_number_overlay(self, *_):
        spec = AppState.get().preview_overlay
        if (spec is None or spec.get("kind") != "page_numbers"
                or spec.get("path") != self.pdf_path or self.model is None):
            self._view.set_number_overlay(None, 0, 0, None)
            self._number_status.hide()
            return
        total = len(self.model.order)
        size = ((self._page_w_pt, self._page_h_pt)
                if self._page_w_pt > 0 and self._page_h_pt > 0 else None)
        self._view.set_number_overlay(spec, self._current, total, size)
        label = number_label(self._current, total, spec["skip"], spec["start"],
                             spec["prefix"], spec["suffix"])
        self._number_status.setText(
            tr('Seitenzahl: {p0}').format(p0=label) if label is not None
            else tr('Seitenzahl: übersprungen'))
        self._number_status.setToolTip(self._number_status.text())
        self._number_status.show()

    def _jump_from_navigation(self, page):
        self.go_to(page)
        self._view.setFocus()

    # ── Zoom-Methoden ─────────────────────────────────────────────────────────

    def _display_scale(self, zoom):
        """Pixels per point the page is shown at. No ceiling: past
        MAX_RENDER_PX the page is not rendered in one piece any more, it is
        rendered a window at a time, so the zoom is free to keep going.

        Snapped to a scale that puts a whole number of pixels across the page,
        which is the only kind that can be rendered — see snap_scale in
        tools/render/region.py. Without it the scale laid out with and the scale
        rendered at differ in the seventh decimal, and every pan reads as a new
        zoom and re-renders instead of blitting.
        """
        if self._page_w_pt <= 0 or self._page_h_pt <= 0:
            return None
        avail_w = self._view.width()
        avail_h = self._view.height()
        if avail_w < 16 or avail_h < 16:
            return None
        pad = 16
        fit = min((avail_w - pad) / self._page_w_pt,
                  (avail_h - pad) / self._page_h_pt)
        return snap_scale(self._page_w_pt, self._page_h_pt, fit * zoom)

    def _capped_display_size(self, zoom):
        """Size in pixels (w, h) the page occupies on screen at `zoom`, or
        (None, None) if its dimensions are not known yet.

        This is what the scroll limits and the zoom anchor are built on. It used
        to clamp to MAX_RENDER_PX, because that really was as large as the page
        could get — the render was one bitmap. With window rendering the page on
        screen keeps growing, and clamping here would have pinned the scroll
        range while the page kept getting bigger under it."""
        scale = self._display_scale(zoom)
        if scale is None:
            return None, None
        return self._page_px(scale)

    def _use_region_rendering(self, scale):
        """Is the page at this scale too large to render in one piece?"""
        if self._page_w_pt <= 0 or self._page_h_pt <= 0 or scale is None:
            return False
        return max(self._page_w_pt * scale,
                   self._page_h_pt * scale) > MAX_RENDER_PX

    def _apply_zoom(self, new_zoom, mx=None, my=None):
        """
        Ändert den Zoom und passt _scroll_x/y so an, dass der Inhaltspunkt
        unter (mx, my) in Widget-Koordinaten fixiert bleibt.
        Wenn mx/my None, wird die Viewport-Mitte verwendet.

        Kern-Invariante:
            off_x = max(0, (avail_w - eff_pm_w) / 2) - scroll_x
        Dabei ist eff_pm_w die tatsächlich angezeigte Breite, also:
            _last_pm.width() * (_zoom / _last_zoom)
        Das muss für old_zoom und new_zoom konsistent gelten.
        """
        self._physical_size_mode = False
        self._physical_size_pending = False
        self._unwatch_screen()
        avail_w = float(self._view.width())
        avail_h = float(self._view.height())
        if avail_w < 1 or avail_h < 1:
            self._zoom = clamp_zoom(new_zoom)
            return

        if mx is None: mx = avail_w / 2.0
        if my is None: my = avail_h / 2.0

        old_zoom = self._zoom
        self._zoom = clamp_zoom(new_zoom)

        if self._last_pm is None or self._last_zoom <= 0 or old_zoom <= 0:
            return

        # Use cap-aware display sizes when page dimensions are known.
        # The naive formula `_last_pm.width() * (zoom / _last_zoom)` breaks
        # once the MAX_RENDER_PX render cap kicks in, because zooming further no
        # longer increases the actual pixel width — leading to wrong scroll
        # limits that push the page completely off-screen.
        eff_w_cap, eff_h_cap = self._capped_display_size(old_zoom)
        new_w_cap, new_h_cap = self._capped_display_size(self._zoom)

        if eff_w_cap is not None and new_w_cap is not None:
            eff_w, eff_h = eff_w_cap, eff_h_cap
            new_w, new_h = new_w_cap, new_h_cap
        else:
            # Fallback: linear extrapolation (no page dims yet)
            eff_w = self._last_pm.width()  * (old_zoom / self._last_zoom)
            eff_h = self._last_pm.height() * (old_zoom / self._last_zoom)
            ratio = self._zoom / old_zoom
            new_w = eff_w * ratio
            new_h = eff_h * ratio

        self._scroll_x = anchored_scroll(eff_w, new_w, avail_w, self._scroll_x, mx)
        self._scroll_y = anchored_scroll(eff_h, new_h, avail_h, self._scroll_y, my)

    def _zoom_in(self):
        self._apply_zoom(self._zoom * 1.25)
        self._render_preview()
        self._zoom_timer.start(120)

    def _zoom_out(self):
        self._apply_zoom(self._zoom / 1.25)
        self._render_preview()
        self._zoom_timer.start(120)

    def _zoom_fit(self):
        self._physical_size_mode = False
        self._physical_size_pending = False
        self._unwatch_screen()
        self._zoom     = 1.0
        self._scroll_x = 0.0
        self._scroll_y = 0.0
        self._render()

    def _zoom_actual_size(self):
        """Show one PDF point as 1/72 inch on the monitor, including after resize."""
        self._physical_size_mode = True
        self._scroll_x = 0.0
        self._scroll_y = 0.0
        self._render()

    def _physical_dpi(self):
        return physical_dpi(self)

    def _sync_physical_size(self):
        """Express an absolute physical scale in the renderer's fit-relative zoom."""
        if self._page_w_pt <= 0 or self._page_h_pt <= 0:
            self._physical_size_pending = True
            return
        dpi = self._physical_dpi()
        avail_w, avail_h = self._view.width(), self._view.height()
        if dpi is None or avail_w <= 16 or avail_h <= 16:
            return
        fit = min((avail_w - 16) / self._page_w_pt,
                  (avail_h - 16) / self._page_h_pt)
        if fit > 0:
            # Physical size is an absolute scale. The usual manual-zoom bounds
            # must not make it depend on the window or monitor dimensions.
            self._zoom = (dpi / 72.0) / fit
            self._physical_size_pending = False

    def _screen_changed(self):
        if self._physical_size_mode:
            self._render()

    def _watch_screen(self):
        """A true-size page must be recalculated when its window changes screen."""
        self._screen.watch()

    def _unwatch_screen(self):
        self._screen.unwatch()

    def wheelEvent(self, e):
        ctrl  = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        dy    = e.angleDelta().y()
        dx    = e.angleDelta().x()

        if ctrl:
            if not dy:
                e.accept()      # sideways only, or the end of a gesture
                return
            factor = 1.15 if dy > 0 else 1.0 / 1.15
            mp = self._view.mapFrom(self, e.position().toPoint())
            self._apply_zoom(self._zoom * factor, float(mp.x()), float(mp.y()))
            self._render_preview()
            self._zoom_timer.start(120)
            e.accept()
            return

        # Shift + wheel, or a sideways swipe → horizontal scroll within page.
        # The swipe has no vertical part, and used to count as scrolling up.
        if shift or not dy:
            # wheel-down → scroll right, wheel-up → scroll left
            dx = -(dy or dx)
            disp_w, _ = self._capped_display_size(self._zoom)
            if disp_w is None and self._last_pm is not None and self._last_zoom > 0:
                disp_w = self._last_pm.width() * (self._zoom / self._last_zoom)
            avail_w = float(self._view.width())
            max_sx  = max(0.0, (disp_w or 0.0) - avail_w)
            if max_sx > 0 and dx:
                step_x = wheel_step(avail_w)
                self._scroll_x = max(0.0, min(self._scroll_x + (step_x if dx > 0 else -step_x), max_sx))
                self._render_preview(); self._schedule_settle()
            e.accept()
            return

        # No modifier: scroll vertically within page, page-flip only at boundary.
        disp_w, disp_h = self._capped_display_size(self._zoom)
        # Only use _last_pm as fallback when it belongs to the CURRENT page
        # (i.e. page dimensions are already known from a completed render).
        # Using stale dims from a previous page during a mid-flight render causes
        # incorrect max_sy → unexpected page flips.
        if disp_h is None and self._page_w_pt > 0 and self._last_pm is not None and self._last_zoom > 0:
            ratio  = self._zoom / self._last_zoom
            disp_h = self._last_pm.height() * ratio
        avail_h = float(self._view.height())
        max_sy  = max(0.0, (disp_h or 0.0) - avail_h)
        step    = wheel_step(avail_h)

        # A page turn is never refused. It used to be skipped whenever a render
        # was in flight, which on a simple document is a few milliseconds and
        # on a complex one is most of the time — so scrolling towards a page
        # further on stopped dead at the first slow page in the way. The render
        # is cancelled and re-aimed instead, and the page that has not arrived
        # yet stands in as blank paper.
        if dy < 0:   # wheel down → scroll down, then next page
            if max_sy > 0 and self._scroll_y < max_sy - 0.5:
                self._scroll_y = min(self._scroll_y + step, max_sy)
                self._render_preview(); self._schedule_settle()
            else:
                self.next_page()          # lands at top of next page (scroll_y=0)
        else:        # wheel up → scroll up, then prev page at its BOTTOM
            if self._scroll_y > 0.5:
                self._scroll_y = max(self._scroll_y - step, 0.0)
                self._render_preview(); self._schedule_settle()
            else:
                self.prev_page(start_at_bottom=True)
        e.accept()

    # ── Window rendering, for zooms past MAX_RENDER_PX ───────────────────────

    def _known_page_size(self, src_path, orig, rot):
        """(w, h) in points of the page as displayed, from whatever has already
        measured it — (0, 0) if nothing has.

        Both sources are dictionary lookups. Neither ever parses: see
        _ensure_page_dims on why this must not touch pdfium.
        """
        size = cached_page_size_pt(src_path, orig)
        if size is not None:
            w, h = size
            return (h, w) if rot % 180 == 90 else (w, h)
        # _FullPageCache stores the dimensions already turned, and keys on the
        # rotation, so this needs no swap of its own.
        return _FullPageCache.get_dims(src_path, orig, rot)

    def _ensure_page_dims(self, src_path, orig, rot):
        """Keep _page_w_pt/_page_h_pt describing the page *as displayed*.

        Turning a page a quarter swaps its width and height, and everything
        downstream — the scale, the scroll range, which part of the page the
        window covers — is computed from them. They otherwise only change when a
        render finishes, so the first render after a rotation was laid out for
        the page's old shape.

        Turning to a *different* page used to leave them at zero — next_page
        clears them deliberately — and at zoom, zero dimensions mean _render()
        cannot tell that the page needs window rendering. It fell back to
        rendering the whole sheet in one bitmap, clamped to MAX_RENDER_PX: the
        most expensive render there is, and not the zoom that was asked for, so
        the view stayed on a stand-in. Taking the size from a cache that already
        knows it puts the new page straight into the right mode.

        Deliberately does no I/O: this runs on the GUI thread inside _render(),
        and asking pdfium for the size would queue behind the render worker's
        lock and stall the window.
        """
        key = (src_path, orig)
        if (self._dims_key == key and self._dims_rot is not None
                and self._page_w_pt > 0 and self._page_h_pt > 0):
            if (rot % 180) != (self._dims_rot % 180):
                self._page_w_pt, self._page_h_pt = self._page_h_pt, self._page_w_pt
            if rot != self._dims_rot:
                self._leave_region_mode()   # these pixels use the old turn
        elif self._dims_key != key or self._page_w_pt <= 0 or self._page_h_pt <= 0:
            # A different page: whatever window is rendered belongs to the old
            # one, and blitting it here would show the wrong page at the right
            # scroll position. A text change is the same page in a new file.
            if not (self._region_stale and self._swap_uid == self._current_uid()):
                self._leave_region_mode()
            w_pt, h_pt = self._known_page_size(src_path, orig, rot)
            if w_pt > 0 and h_pt > 0:
                self._page_w_pt, self._page_h_pt = w_pt, h_pt
        self._dims_key = key
        self._dims_rot = rot

    def _current_page_key(self):
        """(path, page index, rotation) of the page on screen, or None."""
        if self._text_lift_shown:
            return self._lift_source(self._text_lift)
        return self._model_page_key()

    def _model_page_key(self):
        try:
            uid = self.model.order[self._current]
            src_path, orig = self.model.page_source(uid, self.pdf_path)
            return (src_path, orig, self.model.get_rotation(uid))
        except Exception:
            logging.debug("single_page: could not resolve the current page's "
                          "key", exc_info=True)
            return None

    def _stand_in_is_current(self):
        """Is _last_pm a picture of the page we are showing?

        It is only ever a stand-in — stretched to a new zoom while the exact
        render runs — and stretching the *previous* page is not a stand-in, it
        is the wrong page. On a simple document the real render lands in
        milliseconds and nobody sees it; on a complex one it takes seconds, so
        every page turn showed the page before it, and scrolling through a file
        showed page 1 over and over.
        """
        return (self._last_pm is not None and self._last_zoom > 0
                and self._last_pm_key is not None
                and self._last_pm_key == self._current_page_key())

    def _has_stand_in(self):
        """Also a picture of the page as it was before a text change."""
        return (self._stand_in_is_current()
                or self._last_pm is not None and self._last_zoom > 0
                and self._swap_key is not None and self._last_pm_key == self._swap_key
                and self._swap_uid == self._current_uid())

    def _current_uid(self):
        order = self.model.order if self.model else ()
        return order[self._current] if 0 <= self._current < len(order) else None

    def _show_empty_sheet(self, src_path, orig, rot, avail_w, avail_h):
        """Blank paper the size this page will be, while it renders.

        The size comes from whatever already knows it — the size cache, or a
        previous render of the same page. Before either has measured it, use
        the viewport as a temporary well so a cold page is still identifiable.
        """
        w_pt, h_pt = self._known_page_size(src_path, orig, rot)
        if w_pt <= 0 or h_pt <= 0:
            self._view.show_placeholder(8, 8, max(1, avail_w - 16),
                                        max(1, avail_h - 16), orig)
            return
        scale = _target_scale(avail_w, avail_h, self._zoom, w_pt, h_pt)
        page_px_w, page_px_h = page_px_size(w_pt, h_pt, scale, 0)
        self._place_scroll(page_px_w, page_px_h, avail_w, avail_h)
        ox = max(0.0, (avail_w - page_px_w) / 2.0) - self._scroll_x
        oy = max(0.0, (avail_h - page_px_h) / 2.0) - self._scroll_y
        self._view.show_placeholder(ox, oy, page_px_w, page_px_h, orig)

    # ── rulers and guides ────────────────────────────────────────────────────

    MM_PER_PT = 25.4 / 72.0

    def _set_rulers_visible(self, on):
        self._rulers_on = bool(on)
        for w in (self._ruler_top, self._ruler_left, self._ruler_corner):
            w.setVisible(self._rulers_on)
        # Ctrl+R and the button are two ways to the same switch; the button has
        # to show the state even when the shortcut was what changed it.
        if self._ruler_btn.isChecked() != self._rulers_on:
            self._ruler_btn.setChecked(self._rulers_on)
        if self._rulers_on:
            self._sync_rulers()
        # The bars take 22 px of width and of height away from the page, or
        # give them back, so the page has to be laid out again for the room it
        # now has. Queued rather than called: Qt applies the new layout after
        # this returns, and _render measures the view.
        #
        # Without this the sheet stayed the size it had been rendered at while
        # the rulers measured the size it should have been — 477 px drawn
        # against 461 px assumed, on a 1100 px window — so every reading on
        # them was 3.4 % out. It came right the moment anything else caused a
        # render, which is why zooming once appeared to fix the rulers.
        QTimer.singleShot(0, self._render)

    def toggle_rulers(self):
        """Strg+R, as in Acrobat."""
        self._set_rulers_visible(not self._rulers_on)

    def _sheet_on_screen(self):
        """(left_px, top_px, px_per_pt) of the sheet, or None if unmeasured.

        The one conversion between a place on the page and a place on screen.
        Everything about guides and rulers goes through it, so they cannot
        drift apart from the page they are measuring.
        """
        scale = self._display_scale(self._zoom)
        if scale is None or self._page_w_pt <= 0:
            return None
        page_px_w, page_px_h = self._page_px(scale)
        ox, oy = self._page_origin(page_px_w, page_px_h)
        if page_px_w <= 0:
            return None
        return ox, oy, page_px_w / self._page_w_pt

    def _sync_rulers(self):
        """Put the rulers and the guides where the page currently is. The guides
        stay on the page with the rulers hidden, so they are placed either
        way."""
        sheet = self._sheet_on_screen()
        if sheet is None:
            self._ruler_top.set_scale(0, 0)
            self._ruler_left.set_scale(0, 0)
            self._show_guides(None)
            return
        ox, oy, px_per_pt = sheet
        px_per_mm = px_per_pt / self.MM_PER_PT
        self._ruler_top.set_scale(ox, px_per_mm)
        self._ruler_left.set_scale(oy, px_per_mm)
        self._show_guides(sheet)

    def _guide_surface(self):
        return self._view

    def _guide_key(self):
        return self._current_page_key()

    def _document_key(self):
        return None             # one view per document

    def _sheet_size(self):
        return self._page_w_pt, self._page_h_pt

    def _rulers_shown(self):
        return self._rulers_on

    def _place_scroll(self, page_px_w, page_px_h, avail_w, avail_h):
        """Clamp the scroll to the page, honouring a pending "start at bottom".

        prev_page(start_at_bottom=True) used to write 999999 into _scroll_y and
        trust every path to clamp it. The paths that can only clamp against a
        height they know could not: on a page nothing had measured yet the
        number stayed, and the wheel then walked it down 137 pixels a click —
        8,537 clicks from the bottom of a page 3,154 pixels tall. Scrolling
        down still turned pages, so it looked as though only "up" was broken,
        and only the page button worked because it sets the scroll to zero.
        """
        max_sx = max(0.0, page_px_w - avail_w)
        max_sy = max(0.0, page_px_h - avail_h)
        if self._want_bottom and page_px_h > 0:
            self._scroll_y = max_sy
            self._want_bottom = False
        self._scroll_x = clamp_scroll(self._scroll_x, page_px_w, avail_w)
        self._scroll_y = clamp_scroll(self._scroll_y, page_px_h, avail_h)
        self._sync_scrollbars(max_sx, max_sy)

    def _page_count(self):
        if self.model and self.model.order:
            return len(self.model.order)
        return 1

    def _sync_scrollbars(self, max_sx, max_sy):
        """The vertical bar covers the whole document, not just this page."""
        self._v_slot = sync_document_track(
            self._vbar, self._current, self._page_count(), self._view.height(),
            max_sy, self._scroll_y)
        self._vbar.setVisible(True)
        self._set_bar(self._hbar, max_sx, self._scroll_x, self._view.width())

    def _set_bar(self, bar, maximum, value, page):
        bar.blockSignals(True)
        bar.setRange(0, int(maximum))
        bar.setPageStep(max(1, int(page * 0.9)))
        bar.setSingleStep(max(16, int(page * 0.08)))
        bar.setValue(int(round(min(max(value, 0.0), maximum))))
        bar.setVisible(maximum > 1)
        bar.blockSignals(False)

    def _on_vscroll(self, value):
        avail_h = max(1, int(self._view.height()))
        slot = self._v_slot or avail_h
        n = self._page_count()
        if slot <= 0 or n <= 0:
            return
        max_sy = float(max(0, slot - avail_h))
        page, offset = document_track_position(self._vbar, value, slot, n, avail_h)
        if page != self._current:
            if self.finish_text(lambda: self._turn_to(page, scroll_y=offset)):
                self._sync_scrollbars(self._hbar.maximum(), max_sy)
                return
            self._turn_to(page, scroll_y=offset)
            return
        if abs(self._scroll_y - offset) < 0.5:
            return
        self._scroll_y = offset
        self._render_preview()

    def _on_hscroll(self, value):
        if abs(self._scroll_x - value) < 0.5:
            return
        self._scroll_x = float(value)
        self._render_preview()

    def _leave_region_mode(self):
        if self._region_task is not None:
            self._region_task.cancel()
            self._region_task = None
        self._region_img   = None
        self._region_rect  = None
        self._region_scale = 0.0
        self._region_stale = False

    def _schedule_settle(self, ms=120):
        """Render exactly, once the gesture stops. Zooming and scrolling both
        show a cheap stand-in per step and let this fire once at the end —
        rendering per step made a complex page crawl."""
        self._zoom_timer.start(ms)

    def _page_px(self, scale):
        """The sheet's size on screen in whole pixels at `scale`.

        The same number the renderer works to, so the window it produces lands
        exactly where the view expects it. _page_w_pt/_page_h_pt already
        describe the page as displayed, hence rotation=0 here.
        """
        return page_px_size(self._page_w_pt, self._page_h_pt, scale, 0)

    def _page_origin(self, page_px_w, page_px_h):
        """Where the sheet's top-left corner sits in widget coordinates."""
        avail_w = float(self._view.width())
        avail_h = float(self._view.height())
        return (sheet_offset(page_px_w, avail_w, self._scroll_x),
                sheet_offset(page_px_h, avail_h, self._scroll_y))

    def _blit_region(self):
        """Put the rendered window on screen at the current scroll position.
        No rendering — this is what makes panning inside the margin free."""
        if self._region_img is None or self._region_rect is None:
            return False
        px0, py0, _, _ = self._region_rect
        page_px_w, page_px_h = self._page_px(self._region_scale)
        ox, oy = self._page_origin(page_px_w, page_px_h)
        chars = [(ch, ox + x0, oy + y0, ox + x1, oy + y1)
                 for ch, x0, y0, x1, y1 in self._region_chars]
        self._view.set_page(self._region_img, chars,
                            int(ox + px0), int(oy + py0),
                            page_rect=(int(ox), int(oy),
                                       int(page_px_w), int(page_px_h)))
        self._apply_zoom_labels_for(page_px_w)
        return True

    def _show_region(self, src_path, orig, rot, scale, avail_w, avail_h):
        page_px_w, page_px_h = self._page_px(scale)
        # Clamp the scroll to the page as it is at this zoom before deciding
        # what is visible, or the window is computed for a position the view
        # cannot actually be at.
        self._place_scroll(page_px_w, page_px_h, avail_w, avail_h)

        same_scale = not self._region_stale and abs(self._region_scale - scale) <= scale * 1e-6
        if same_scale and covers(self._region_rect, page_px_w, page_px_h,
                                 avail_w, avail_h, self._scroll_x, self._scroll_y):
            self._blit_region()          # already have these pixels
            self._showing_provisional = False
            return

        rect = region_for_viewport(page_px_w, page_px_h, avail_w, avail_h,
                                   self._scroll_x, self._scroll_y)
        # Something to look at while the window renders: whatever is already on
        # screen, stretched to the new zoom. Provisional by definition — the
        # render below replaces it.
        self._region_preview(scale, page_px_w, page_px_h)

        if self._region_task is not None:
            self._region_task.cancel()
        self._render_gen += 1
        task = _RegionRenderTask(self._render_gen, src_path, orig, rot,
                                 scale, rect, self._region_signals)
        self._region_task = task
        _render_queue.submit(task, 0)

    def _region_preview(self, scale, page_px_w, page_px_h):
        """Stretch whatever pixels we have to the new zoom, so the view is never
        blank while a window renders.

        Crops to what is on screen *before* scaling. Scaling first and cropping
        never — which is what this did — meant a jump from 6x to 35x built a
        16428x23205 pixmap, 381 megapixels, on the GUI thread: three gigabytes
        and four seconds of freeze for an image of which all but one screenful
        was thrown away. That was the stall, and the smeared over-zoomed frame
        that flashed up before the real render landed.
        """
        src_pm, src_rect, src_scale = None, None, 0.0
        if self._region_img is not None and self._region_scale > 0:
            src_pm, src_rect, src_scale = (self._region_img, self._region_rect,
                                           self._region_scale)
        elif self._has_stand_in() and self._page_w_pt > 0:
            src_pm = self._last_pm
            src_rect = (0, 0, self._last_pm.width(), self._last_pm.height())
            src_scale = self._last_pm.width() / self._page_w_pt
        if src_pm is None or src_scale <= 0:
            # Nothing of this page to stretch. A numbered sheet rather than the
            # previous page left sitting there while this one renders.
            ox, oy = self._page_origin(page_px_w, page_px_h)
            page_key = self._current_page_key()
            self._view.show_placeholder(ox, oy, page_px_w, page_px_h,
                                        page_key[1] if page_key else None)
            self._showing_provisional = True
            return
        f = scale / src_scale
        rx, ry, _, _ = src_rect
        avail_w = float(self._view.width()); avail_h = float(self._view.height())

        # The visible slice, in the source image's own pixels.
        vis_x = self._scroll_x if page_px_w > avail_w else 0.0
        vis_y = self._scroll_y if page_px_h > avail_h else 0.0
        sx = int(max(0, math.floor(vis_x / f) - rx))
        sy = int(max(0, math.floor(vis_y / f) - ry))
        sw = int(min(src_pm.width()  - sx, math.ceil(min(avail_w, page_px_w) / f) + 2))
        sh = int(min(src_pm.height() - sy, math.ceil(min(avail_h, page_px_h) / f) + 2))
        if sw <= 0 or sh <= 0:
            return
        crop = src_pm.copy(QRect(sx, sy, sw, sh))
        pm = crop.scaled(max(1, int(sw * f)), max(1, int(sh * f)),
                         Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.FastTransformation)
        ox, oy = self._page_origin(page_px_w, page_px_h)
        self._view.set_page(pm, [],
                            int(ox + (rx + sx) * f), int(oy + (ry + sy) * f),
                            page_rect=(int(ox), int(oy),
                                       int(page_px_w), int(page_px_h)))
        self._showing_provisional = True
        self._apply_zoom_labels_for(page_px_w)

    def _apply_zoom_labels_for(self, page_px_w):
        """Zoom/size labels from the sheet's on-screen width."""
        class _W:                      # _apply_zoom_labels only reads .width()
            def __init__(self, w): self._w = int(w)
            def width(self): return self._w
        self._apply_zoom_labels(_W(page_px_w), self._page_w_pt, self._page_h_pt)

    def _on_region_ready(self, gen, image, px0, py0, scale, chars):
        if gen != self._render_gen:
            return                      # overtaken by a newer zoom or scroll
        self._region_img    = QPixmap.fromImage(image)
        self._region_rect   = (px0, py0, image.width(), image.height())
        self._region_scale  = scale
        self._region_chars  = chars
        self._region_task   = None
        self._region_stale  = False
        self._showing_provisional = False
        self._blit_region()
        QTimer.singleShot(0, self._update_color_label)

    def _render_preview(self, schedule_settle=True):
        """Schnelle Qt-Skalierung als Vorschau während Zoom-Debounce.

        Never renders. This runs on every wheel click of a zoom or a scroll, and
        the exact render is the settle timer's job — one at the end of the
        gesture instead of one per click.

        `schedule_settle=False` is for the one caller that *is* the settle:
        _render() shows a stand-in on a cache miss while its own exact render is
        already in flight. Re-arming the timer there meant _render() ran again
        120 ms later, cancelled the render it had just started, and started
        another — so any page taking longer than 120 ms to render never finished
        one. That is every complex page: the view sat on an interpolated
        stand-in indefinitely while the render thread threw away the same work
        eight times a second.
        """
        avail_w = float(self._view.width())
        avail_h = float(self._view.height())
        if avail_w < 50 or avail_h < 50:
            return
        scale = self._display_scale(self._zoom)
        if scale is not None:
            # One path for both modes: crop to what is on screen, then scale.
            # The old whole-page branch stretched the entire sheet on every
            # wheel click — at 3.8x that is an 11-megapixel scale per click, of
            # which one screenful is kept.
            page_px_w, page_px_h = self._page_px(scale)
            self._place_scroll(page_px_w, page_px_h, avail_w, avail_h)
            if (self._region_scale > 0 and not self._region_stale
                    and abs(self._region_scale - scale) <= scale * 1e-6
                    and covers(self._region_rect, page_px_w, page_px_h,
                               avail_w, avail_h, self._scroll_x, self._scroll_y)):
                self._blit_region()          # already have these pixels
            else:
                self._region_preview(scale, page_px_w, page_px_h)
            if schedule_settle:
                self._schedule_settle()
            return

        # Page dimensions not known yet (nothing rendered): extrapolate.
        if self._last_pm is None or self._last_zoom <= 0:
            return
        ratio = self._zoom / self._last_zoom
        new_w = max(1, int(self._last_pm.width()  * ratio))
        new_h = max(1, int(self._last_pm.height() * ratio))
        pm = self._last_pm.scaled(new_w, new_h,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.FastTransformation)
        off_x = int(max(0.0, (avail_w - pm.width())  / 2.0) - self._scroll_x)
        off_y = int(max(0.0, (avail_h - pm.height()) / 2.0) - self._scroll_y)
        self._view.set_page(pm, [], off_x, off_y)
        self._zoom_lbl.setText(f"{int(self._zoom * 100)}%")

    def load(self, pdf_path, model):
        self._clear_page_boxes()
        self.reset_page_edits()
        # Cancel any in-flight pre-render tasks from previous file
        for t in self._prerender_tasks:
            t.cancel()
        self._prerender_tasks.clear()

        self.pdf_path  = pdf_path
        self.model     = model
        self._current  = 0
        self._page_w_pt = 0.0
        self._page_h_pt = 0.0
        self._sync_number_overlay()
        self._physical_size_pending = False
        self._scroll_x = 0.0
        self._scroll_y = 0.0
        n = len(model.order)
        self._navigation.set_document(1 if n else 0, n)
        self._prerender_aim = None   # a new file: re-aim even at the same index
        QTimer.singleShot(0, self._render)
        # Give the canvas focus so arrow keys work without needing a click first
        QTimer.singleShot(0, self._view.setFocus)

    def set_manager_active(self, active):
        self._manager_active = active
        if active:
            # A resize or settle timer from the outgoing view must not
            # claim P0 and preempt the new view's thumbnails.
            self.stop_background_work()
            self._render_gen += 1
            self._prerender_aim = None

    def showEvent(self, event):
        super().showEvent(event)
        # Returning to a tab left in Page Manager cancels its old render.
        # Resume on show even when the canvas size stayed the same.
        if self.pdf_path and self._prerender_aim is None and not self._manager_active:
            self._size_retry_timer.start(0)

    def stop_background_work(self):
        """Cancel every render this view has outstanding and stop it asking for
        more. Called when the tab closes; safe to call twice."""
        self.cancel_text_edit()
        self._unwatch_screen()
        self._clear_page_boxes()
        for timer in (self._zoom_timer, self._size_retry_timer,
                      self._prerender_timer):
            try: timer.stop()
            except RuntimeError: pass   # C++ timer already destroyed
        for task in list(self._prerender_tasks):
            try: task.cancel()
            except Exception: pass   # a task past its checkpoint stops on its own
        self._prerender_tasks.clear()
        for name in ("_render_task", "_region_task"):
            task = getattr(self, name, None)
            if task is not None:
                try: task.cancel()
                except Exception: pass   # as above; the attribute is cleared regardless
                setattr(self, name, None)

    def _prerender_all(self):
        """Pre-render a window of pages around the current position.

        Only submits as many tasks as fit in _FullPageCache so we never queue
        hundreds of renders for a file the cache can't hold anyway.
        Thumbnails are rendered on-demand by PageGrid — we don't bulk-pre-render
        them here to avoid flooding the pool for large PDFs.
        """
        # A timer can fire after its tab or window was hidden. Warming that
        # view wastes the shared render worker and delays the visible one.
        if not self.isVisible():
            self._prerender_aim = None
            return
        if self._manager_active or not prerender_enabled():
            return
        if not self.pdf_path or not self.model:
            return
        # A zoom or scroll is still in flight. Speculative work belongs after
        # the gesture, not in the middle of it: the page the user is actually
        # looking at is about to be rendered, and a pre-render started now holds
        # the render thread when that happens.
        if self._zoom_timer.isActive():
            self._prerender_timer.start(350)
            return
        # Skip pre-rendering if the system is low on free RAM (< 512 MB)
        try:
            with open("/proc/meminfo") as _mf:
                for _line in _mf:
                    if _line.startswith("MemAvailable:"):
                        if int(_line.split()[1]) < 512 * 1024:
                            return
                        break
        except (OSError, ValueError, IndexError):
            pass      # no procfs to ask: pre-render rather than refuse to
        avail_w = self._view.width()
        avail_h = self._view.height()
        if avail_w < 50 or avail_h < 50:
            return

        for t in self._prerender_tasks:
            t.cancel()
        self._prerender_tasks.clear()

        order   = self.model.order
        n       = len(order)
        cur     = max(0, min(self._current, n - 1))
        # Window: fill the cache forward then backward from current page.
        # Cap at _FullPageCache.MAX so we never queue more than the cache holds.
        # As many as the memory budget affords at this document's page size —
        # see _FullPageCache.capacity. This used to be a fixed entry count,
        # which meant a window of poster pages and a window of paperback pages
        # were the same number and only one of them fitted.
        window  = _FullPageCache.capacity()
        ahead   = min(window * 3 // 4, n)    # ~75 % forward
        behind  = window - ahead
        start   = max(0, cur - behind)
        end     = min(n, start + window)
        if end - start < window:
            start = max(0, end - window)

        for pos in range(start, end):
            uid = order[pos]
            src_path, orig = self.model.page_source(uid, self.pdf_path)
            rot            = self.model.get_rotation(uid)
            if _FullPageCache.get(src_path, orig, rot, avail_w, avail_h) is None:
                task = _PageRenderTask(0, src_path, orig, rot,
                                       avail_w, avail_h, 1.0,
                                       signals=None)
                self._prerender_tasks.append(task)
                _render_queue.submit(task, 2)   # lowest priority: pre-render

    def refresh(self):
        if self.model:
            n = len(self.model.order)
            self._current = min(self._current, max(0, n-1))
            self._navigation.set_document(self._current + 1 if n else 0, n)
            self._render()

    def _render(self):
        if self._manager_active or not self.pdf_path or not self.model:
            return
        self._size_retry_timer.stop()
        n = len(self.model.order)
        if n == 0:
            return
        self._current = max(0, min(self._current, n-1))
        if self._text_lift is not None and self._editable_text_key() != self._text_key:
            self._clear_editable_text()
        src_path, orig, rot = self._current_page_key()
        if self._show_page_boxes:
            self._request_page_boxes(src_path, orig, rot)

        avail_w = self._view.width()
        avail_h = self._view.height()

        if avail_w < 50 or avail_h < 50:
            self._size_retry_timer.start(150)
            return

        # Update page counter immediately
        self._navigation.set_document(self._current + 1, n)
        self.page_changed.emit(self._current + 1)

        # The page's dimensions have to be right *before* anything is computed
        # from them. They used to arrive only with a finished render, so a page
        # that had just been rotated — or not yet rendered at all — was measured
        # as it used to be, and at deep zoom that misplaces the whole window.
        self._ensure_page_dims(src_path, orig, rot)
        self._sync_number_overlay()
        if self._physical_size_mode:
            self._watch_screen()
            self._sync_physical_size()

        # Pre-rendering used to run once, 400 ms after the file opened, over a
        # window around page 1 — so it warmed the pages the user had already
        # seen and never the ones ahead of them. Ten pages in, every turn was a
        # cold render again. Re-aiming it here covers every way the page can
        # change, since they all end up in _render().
        #
        # Only when the page changes, though: _render() also runs on every zoom
        # settle and every resize, and starting speculative work in the middle
        # of a gesture is exactly the waste the settle timer exists to avoid.
        if self._prerender_aim != self._current:
            self._prerender_aim = self._current
            self._prerender_timer.start(350)
            # Ask which colour spaces this page uses *now*, alongside the
            # render rather than after it. The two share nothing — one
            # rasterises, the other reads the content stream — so the scan
            # used to sit waiting for a render it did not need, and only then
            # spend its own third of a second. Started here it overlaps, and
            # on the large pages where the scan is slow the render is slow
            # too, so the answer is usually there when the page appears.
            self._update_color_label()

        # ── Too big to render whole: render the window instead ────────────────
        scale = self._display_scale(self._zoom)
        if self._use_region_rendering(scale):
            self._show_region(src_path, orig, rot, scale, avail_w, avail_h)
            return
        self._leave_region_mode()

        # Whole page. A cached render answers straight away when it is at
        # least as fine as this zoom needs; otherwise one is started and
        # something stands in until it lands.
        if self._show_cached_page(src_path, orig, rot, avail_w, avail_h):
            if self._physical_size_pending and self._page_w_pt > 0:
                self._physical_size_pending = False
                QTimer.singleShot(0, self._render)
            return
        self._start_page_render(src_path, orig, rot, avail_w, avail_h)

    def _set_page_boxes_visible(self, enabled):
        self._show_page_boxes = enabled
        if not enabled:
            self._clear_page_boxes()
        elif self.isVisible() and not self._manager_active:
            source = self._current_page_key()
            if source is not None:
                self._request_page_boxes(*source)

    def _clear_page_boxes(self):
        if self._box_job is not None:
            self._box_job.cancel()
            self._box_job = None
        self._box_key = None
        if not sip.isdeleted(self._view):
            self._view.set_page_boxes(None)

    def _request_page_boxes(self, path, index, rotation):
        key = (path, _revision(path), index, rotation)
        if key == self._box_key:
            return
        self._clear_page_boxes()
        self._box_key = key

        def loaded(boxes):
            if not sip.isdeleted(self) and self._box_key == key:
                self._box_job = None
                self._view.set_page_boxes(boxes)

        def failed(_exc):
            if not sip.isdeleted(self) and self._box_key == key:
                self._box_job = None
                self._box_key = None

        self._box_job = submit_with_unlocked_sources(
            submit, lambda _job: read_display_boxes(path, index, rotation), [path],
            owner=self, name="read-page-boxes", on_done=loaded, on_error=failed)

    def _show_cached_page(self, src_path, orig, rot, avail_w, avail_h):
        """Put an already-rendered page on screen, if there is one good enough.

        Returns True when nothing more is needed — the cached render was made
        at this scale or finer, so shrinking it is the finished article.
        Returns False when there is nothing cached, or only something coarser
        that would have to be enlarged, which is _start_page_render's job.
        """
        # ── Something to look at now; the real render may follow ──────────────
        # The cached render is resized to this zoom so the page appears at once.
        # Whether that resize is the finished article or only a stand-in is
        # _good_enough()'s call: shrinking is, enlarging is not.
        cached = _FullPageCache.get(src_path, orig, rot, avail_w, avail_h)
        if cached is not None:
            img, page_w_pt, page_h_pt, cached_scale, raw_chars = cached
            # Compute how much we need to scale the cached image for this zoom
            ratio = 1.0
            target_scale = cached_scale
            if page_w_pt > 0 and page_h_pt > 0 and cached_scale > 0:
                target_scale = _target_scale(avail_w, avail_h, self._zoom,
                                             page_w_pt, page_h_pt, cached_scale)
                ratio = target_scale / cached_scale
            final = _good_enough(cached_scale, target_scale)
            # Qt-scale the cached pixmap to the requested zoom (GUI thread — fast)
            if abs(ratio - 1.0) > _SCALE_EPS:
                # Exactly the pixels a render at target_scale would have made,
                # computed the same way rather than by multiplying out a ratio.
                # One pixel narrower is a page shown at the wrong physical size,
                # and this tool puts that size on the status bar.
                disp_w, disp_h = page_px_size(page_w_pt, page_h_pt,
                                              target_scale, 0)
                pm = QPixmap.fromImage(img).scaled(
                    max(1, disp_w), max(1, disp_h),
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)
            else:
                pm = QPixmap.fromImage(img)
            # Clamp to the page, and settle a pending "start at the bottom"
            # from prev_page now that the height is known.
            self._place_scroll(pm.width(), pm.height(), avail_w, avail_h)
            off_x = int(max(0.0, (avail_w - pm.width())  / 2.0) - self._scroll_x)
            off_y = int(max(0.0, (avail_h - pm.height()) / 2.0) - self._scroll_y)
            # raw_chars are image-relative: multiply by ratio then add display offset
            display_chars = [(ch, off_x + x*ratio, off_y + y*ratio,
                                  off_x + x2*ratio, off_y + y2*ratio)
                             for ch, x, y, x2, y2 in raw_chars]
            self._last_pm   = pm
            self._last_zoom = self._zoom
            self._last_pm_key = (src_path, orig, rot)
            self._page_w_pt = page_w_pt   # needed by _capped_display_size
            self._page_h_pt = page_h_pt
            self._showing_provisional = not final
            self._view.set_page(pm, display_chars, off_x, off_y)
            self._apply_zoom_labels(pm, page_w_pt, page_h_pt)
            QTimer.singleShot(0, self._update_color_label)
            # Enlarged from a coarser render? Then this is a stand-in and the
            # page has to be rendered properly. Shrunk from a finer one? Then it
            # is already as good as a render and nothing more is needed.
            if self._render_task is not None:
                self._render_task.cancel()
                self._render_task = None
            self._render_gen += 1
            if not final:
                # stand_in_shown: the scaled cache entry is already on screen,
                # put there a few lines up. The task would otherwise smooth-scale
                # the same multi-megapixel image again on the render thread and
                # emit an identical frame, delaying the render being waited for.
                task = _PageRenderTask(self._render_gen, src_path, orig, rot,
                                       avail_w, avail_h, self._zoom,
                                       self._render_signals, stand_in_shown=True)
                self._render_task = task
                self._render_zoom = self._zoom
                _render_queue.submit(task, 0)   # P0: active page, preempts low-pri
            # Answered either way: with the finished image, or with a stand-in
            # and the exact render already on its way. Returning False here
            # would start a second render of the same page.
            return True

        return False

    def _start_page_render(self, src_path, orig, rot, avail_w, avail_h):
        """Render this page in the background, showing a stand-in meanwhile."""
        # ── Cache miss: show preview, submit background render ────────────────
        if self._render_task is not None:
            self._render_task.cancel()
            self._render_task = None

        self._render_gen += 1
        gen = self._render_gen

        if self._has_stand_in():
            # No settle timer: the exact render is submitted below, and _render()
            # *is* the settle. See _render_preview.
            self._render_preview(schedule_settle=False)
        else:
            # Nothing of *this* page to stretch — show a scaled-up thumbnail of
            # it for instant feedback. This branch used to be unreachable after
            # the first render of a session, because the test above was only
            # "is there a previous pixmap", and after a page turn there always
            # is: the previous page's.
            thumb_img = _ThumbnailCache.get_any(src_path, orig, rot)
            if thumb_img is not None:
                pm = QPixmap.fromImage(thumb_img).scaled(
                    max(1, avail_w - 16), max(1, avail_h - 16),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.FastTransformation)
                off_x = (avail_w - pm.width())  // 2
                off_y = (avail_h - pm.height()) // 2
                self._view.set_page(pm, [], off_x, off_y)
                self._showing_provisional = True
            else:
                # Nothing of this page to show yet. A numbered sheet rather
                # than the page before it: leaving its render on screen is how a slow
                # document came to look like the same page over and over.
                self._show_empty_sheet(src_path, orig, rot, avail_w, avail_h)
                self._showing_provisional = True

        task = _PageRenderTask(gen, src_path, orig, rot,
                               avail_w, avail_h, self._zoom,
                               self._render_signals)
        self._render_task = task
        self._render_zoom = self._zoom
        _render_queue.submit(task, 0)   # P0: active page

    def _apply_zoom_labels(self, pm, page_w_pt, page_h_pt):
        """Update size + physical zoom % labels from a rendered QPixmap."""
        if page_w_pt > 0 and page_h_pt > 0:
            mm_w = page_w_pt / 72 * 25.4
            mm_h = page_h_pt / 72 * 25.4
            self._size_lbl.setText(tr('Masse: {p0:.0f} × {p1:.0f} mm').format(p0=mm_w, p1=mm_h))
            try:
                phys_dpi = self._physical_dpi()
                if phys_dpi is None:
                    raise ValueError("no screen DPI")
                displayed_w_in = pm.width() / phys_dpi
                actual_w_in    = page_w_pt / 72.0
                phys_pct       = round(displayed_w_in / actual_w_in * 100)
                self._zoom_lbl.setText(f"{phys_pct}%")
                self._phys_pct  = phys_pct
                self._phys_base = phys_pct
            except Exception:
                logging.debug("single_page: could not compute the physical "
                              "zoom percentage", exc_info=True)
                self._zoom_lbl.setText(f"{int(self._zoom * 100)}%")
        else:
            self._zoom_lbl.setText(f"{int(self._zoom * 100)}%")

    def _on_page_dimensions(self, gen, page_w_pt, page_h_pt):
        """Size a cold placeholder before the raster work has finished."""
        if gen != self._render_gen or page_w_pt <= 0 or page_h_pt <= 0:
            return
        self._page_w_pt, self._page_h_pt = page_w_pt, page_h_pt
        if self._view._placeholder_page is None:
            return  # keep an available thumbnail or cached stand-in visible
        key = self._current_page_key()
        if key is None:
            return
        self._show_empty_sheet(key[0], key[1], key[2],
                               self._view.width(), self._view.height())
        self._sync_number_overlay()
        self._size_lbl.setText(tr('Masse: {p0:.0f} × {p1:.0f} mm').format(
            p0=page_w_pt / 72 * 25.4, p1=page_h_pt / 72 * 25.4))

    def _on_page_ready(self, gen, image, off_x, off_y,
                       page_w_pt, page_h_pt, scale, raw_chars,
                       provisional=False):
        """Called on the GUI thread when a background render finishes.
        raw_chars are image-relative coords (no centering offset, no scroll).

        A provisional image is a stand-in scaled from another zoom: show it, but
        leave the task in place, because the exact render is still coming and
        must be what the user is left with.
        """
        if gen != self._render_gen:
            return   # stale – a newer render is already in flight

        pm = QPixmap.fromImage(image)
        if not provisional:
            self._render_task = None
        if self._render_zoom != self._zoom:
            # The zoom has moved on since this render was asked for, and the
            # settle timer will ask for the right one. Placed as it is, it would
            # clamp the scroll to a page of the old size and lose the spot the
            # wheel is holding. It is still the best picture to stretch.
            self._last_pm = pm
            self._last_zoom = self._render_zoom
            self._last_pm_key = self._current_page_key()
            self._page_w_pt, self._page_h_pt = page_w_pt, page_h_pt
            self._render_preview()
            return

        # Compute scroll-adjusted display offsets. Place the scroll first, so
        # a pending "start at the bottom" from prev_page resolves against the
        # height this render just established.
        avail_w = self._view.width()
        avail_h = self._view.height()
        self._place_scroll(pm.width(), pm.height(), avail_w, avail_h)
        off_x = int(max(0.0, (avail_w - pm.width())  / 2.0) - self._scroll_x)
        off_y = int(max(0.0, (avail_h - pm.height()) / 2.0) - self._scroll_y)

        # raw_chars: image-relative → add scroll-adjusted centering offset
        display_chars = [(ch, off_x + x, off_y + y, off_x + x2, off_y + y2)
                         for ch, x, y, x2, y2 in raw_chars]

        self._last_pm   = pm
        self._last_zoom = self._zoom
        self._last_pm_key = self._current_page_key()
        self._page_w_pt = page_w_pt   # needed by _capped_display_size
        self._page_h_pt = page_h_pt
        self._showing_provisional = provisional
        self._view.set_page(pm, display_chars, off_x, off_y)
        self._apply_zoom_labels(pm, page_w_pt, page_h_pt)

        if not provisional and self._physical_size_pending:
            self._physical_size_pending = False
            QTimer.singleShot(0, self._render)

        # The dimensions have only just arrived, and they may say this page is
        # too big to be shown in one bitmap at this zoom — which is exactly the
        # case _render() could not judge before the render, on a page nothing
        # had measured yet. What it produced is the whole sheet clamped to
        # MAX_RENDER_PX, i.e. not the zoom asked for, so ask again now that the
        # answer is knowable. _show_region emits through a different signal, so
        # this cannot come back round a second time.
        if (not provisional and page_w_pt > 0
                and self._use_region_rendering(self._display_scale(self._zoom))):
            QTimer.singleShot(0, self._render)

        QTimer.singleShot(0, self._update_color_label)

    def _update_color_label(self):
        """Say which colour spaces the page uses, without stalling to find out.

        Reading them means walking every content stream on the page — half a
        second on a large one, and this runs after every render, on the GUI
        thread. So: answer at once when it is already known, and otherwise ask
        in the background and fill the label in when the answer arrives.
        """
        try:
            if not self.model or not self.pdf_path:
                return
            uid = self.model.order[self._current]
            src_path, orig = self.model.page_source(uid, self.pdf_path)
        except Exception:
            self._color_lbl.setText(tr("Farbprofil: —"))
            return

        # Read the whole file once, in the background, rather than a page at a
        # time as the user turns them. Cheap to ask for again — it is a stat
        # and two comparisons once the scan has been started.
        self._scan_colour_spaces(src_path)

        known = cached_page_colorspaces(src_path, orig)
        if known is not None:
            # Nothing is outstanding, and the label now describes this page.
            self._cs_pending = None
            self._color_lbl.setText(
                tr('Farbprofil: {p0}').format(p0=describe(known)))
            return

        # The page this answer will belong to. By the time it comes back the
        # user may have turned to another one, and a label from the page before
        # is worse than no label.
        want = (src_path, orig)
        if self._cs_pending == want:
            # Already asked for this page. Either the answer is still coming or
            # it came back unreadable — which page_colorspaces does not cache,
            # since "could not be read" is not an answer to remember — and
            # either way this runs after every render, so asking again would
            # mean re-reading an unreadable page for as long as it is on screen.
            return
        # Whatever was asked for the page before this one, nobody wants any
        # more. Left running, a turn through a long document queued one full
        # read of the file per page onto a pool with as many slots as there are
        # cores — so the answer for the page actually on screen waited behind
        # every page passed on the way to it, and the renders waited with it.
        self._cancel_colour_job()
        self._cs_pending = want
        self._color_lbl.setText(tr("Farbprofil: …"))
        job = submit_with_unlocked_sources(
            submit, lambda job: page_colorspaces(src_path, orig), [src_path],
            owner=self, name="colorspace",
            on_done=lambda names: self._apply_color_label(want, names),
            on_finished=lambda: self._colour_job_finished(job))
        # Cleared on `finished` rather than on `done`, so a job that fails or is
        # cancelled releases the slot too — otherwise one such job would leave
        # the label convinced an answer was still coming and stop asking.
        self._cs_job = job

    def _cancel_colour_job(self):
        if self._cs_job is not None:
            self._cs_job.cancel()
            self._cs_job = None

    def _colour_job_finished(self, job):
        if self._cs_job is job:         # not one already replaced by a newer ask
            self._cs_job = None

    def _apply_color_label(self, want, names):
        if self._cs_pending != want:
            return                      # the user has moved on
        try:
            self._color_lbl.setText(
                tr('Farbprofil: {p0}').format(p0=describe(names)))
        except RuntimeError:
            pass                        # the view is being torn down

    def _scan_colour_spaces(self, src_path):
        """Read every page's colour spaces once, so page turns are free.

        The label used to read one page per turn, and reading a page means
        opening the file: 83 ms of cross-reference parsing against 0.36 ms to
        answer, on a 500-page document — and the 83 ms is the part that grows
        with the page count. So a long file was slow to browse precisely
        because it was long, and the whole document costs less than three of
        those turns (see tools.colorspace.scan_document).

        Once per file revision, and abandoned rather than finished if the user
        closes the tab: the pages read before that are kept, since they cost
        nothing to have.
        """
        revision = document_revision(src_path)
        if revision in self._cs_scanned or self._cs_scan_job is not None:
            return
        def scan(job):
            return scan_document(src_path, should_stop=lambda: job.cancelled)

        # Behind the page renders and behind the label's own page: this is work
        # for the turns to come, and nothing on screen is waiting for it.
        job = submit_with_unlocked_sources(
            submit, scan, [src_path], owner=self, name="colorspace-document", priority=-1,
            on_done=lambda _result: self._colour_scan_done(revision),
            on_finished=lambda: self._colour_scan_finished(job))
        self._cs_scan_job = job

    def _colour_scan_finished(self, job):
        if self._cs_scan_job is job:
            self._cs_scan_job = None

    def _colour_scan_done(self, revision):
        # Also when the scan met a page it cannot read: this is asked after
        # every render, and the same bytes would fail the same way each time.
        # A cancelled scan never gets here.
        #
        # A set, not one revision: a merged tab draws its pages from
        # several files, and remembering only the last would have the two
        # re-scanning each other away every time the user crossed the join.
        self._cs_scanned.add(revision)

    def _set_quick_crop_mode(self, checked):
        if checked and self.finish_text(lambda: self._crop_btn.setChecked(True)):
            self._crop_btn.setChecked(False)
            return
        self._view.set_crop_mode(checked)
        if checked:
            self.cancel_text_edit()
            self._view.setFocus()

    def _cancel_quick_crop(self):
        if self._crop_btn.isChecked():
            self._crop_btn.setChecked(False)

    def _ask_quick_crop_scope(self):
        dlg = _QuickCropDialog(self)
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            return dlg.all_pages.isChecked()
        finally:
            dlg.deleteLater()

    def _apply_quick_crop(self, fx0, fy0, fx1, fy1):
        self._crop_btn.setChecked(False)
        if not self.model or not self.pdf_path:
            return
        if not (0 <= self._current < len(self.model.order)):
            return
        apply_all = self._ask_quick_crop_scope()
        if apply_all is None:
            return
        uids = (list(self.model.order) if apply_all
                else [self.model.order[self._current]])
        model = self.model

        def sources():
            return {uid: (*model.page_source(uid, self.pdf_path), model.get_rotation(uid))
                    for uid in uids if uid in model.src}

        asked_for = sources()

        def work(job):
            report = Progress(job)
            after = {}
            try:
                for uid, (path, index, rotation) in asked_for.items():
                    report.check()
                    after[uid] = (crop_page_file(path, index, rotation,
                                                 (fx0, fy0, fx1, fy1)), 0)
            except BaseException:
                discard(after)
                raise
            return after

        def discard(after):
            for path, _index in after.values():
                try: os.unlink(path)
                except OSError: pass

        def done(after):
            if sip.isdeleted(self):
                return discard(after)
            if sources() != asked_for:
                # Edited, saved or deleted while the crops were being written.
                discard(after)
                AppState.get().status_message.emit(
                    tr("Die Seiten wurden inzwischen geändert. Bitte erneut zuschneiden."))
                return
            before = {uid: model.foreign_src.get(uid) for uid in uids}
            self._quick_crop_undo.push(_PageSourceCommand(
                self, model, before, after, tr("Grob zuschneiden"),
                tr("Seite grob zugeschnitten.")))

        def failed(exc):
            AppState.get().status_message.emit(
                tr("Zuschneiden fehlgeschlagen: {p0}").format(p0=exc))

        def finished():
            if not sip.isdeleted(self):
                self._crop_job = None
                self._crop_btn.setEnabled(True)

        # One file per page, so a long document takes seconds.
        self._crop_btn.setEnabled(False)
        if len(uids) > 1:
            AppState.get().status_message.emit(tr("Seiten werden zugeschnitten …"))
        self._crop_job = submit_with_unlocked_sources(
            submit, work, [path for path, _, _ in asked_for.values()],
            owner=owning_tab(self) or self, name="quick-crop",
            on_done=done, on_error=failed, on_finished=finished)

    # ── text editing ─────────────────────────────────────────────────────────
    #
    # An open field is lifted off the page: the view shows a copy of the page
    # without it and TextFrame draws the text on top. One child process works
    # at a time. A request made meanwhile waits in _text_queue.

    def _set_text_edit_mode(self, checked):
        if not checked and self.finish_text(lambda: self._pen_btn.setChecked(False)):
            self._pen_btn.blockSignals(True)
            self._pen_btn.setChecked(True)
            self._pen_btn.blockSignals(False)
            return
        self._view.set_text_edit_mode(checked)
        self._text_editor.setVisible(checked)
        if checked:
            self._cancel_quick_crop()
            self._view.setFocus()
            self._sync_editable_text()
        else:
            self._clear_editable_text()

    def _clear_editable_text(self):
        self._stop_adding()
        self._text_editor.close_field()
        self._clear_text_group()
        self._view.cancel_text_area()
        self._drop_text_lift()
        self._text_generation += 1
        self._text_queue = self._text_then = None
        self._text_lingers = False
        self._move_timer.stop()
        if self._text_job is not None:
            # Keep the slot occupied until the child has exited. A run of page
            # turns can arrive faster than cancellation stops the subprocess.
            self._text_job.cancel()
        self._text_key = None
        self._text_regions = ()
        self._view.set_text_regions()

    def cancel_text_edit(self):
        checked = self._pen_btn.isChecked()
        if checked:
            self._clear_editable_text()
            self._pen_btn.setChecked(False)
        return checked

    def escape_text_edit(self):
        if self._view.cancel_text_area() | self._stop_adding():
            return True
        if self._text_group.active:
            if not self._text_editor.input.isReadOnly():
                self._close_text_group()
            return True
        if self._text_editor.region is not None:
            if not self._text_editor.input.isReadOnly():
                self._discard_text_field()
            return True
        return self.cancel_text_edit()

    def _has_text_draft(self):
        return self._text_editor.has_draft() or self._text_group.moved()

    def has_unapplied_text(self):
        if self._has_text_draft():
            self._text_editor.message(tr("Textänderung übernehmen oder abbrechen."))
            return True
        return False

    def finish_text(self, then=None):
        """Apply an open text change before something else happens.

        Returns True if there is one. `then` runs once it is on the page, and
        not at all if it could not be applied.
        """
        if not self._has_text_draft():
            return False
        self._text_then = then
        if not self._text_editor.input.isReadOnly():
            self._apply_text(then)
        return True

    def history_source_files(self):
        """What Undo and Redo here can put back on a page."""
        stack = self._quick_crop_undo
        for command in map(stack.command, range(stack.count())):
            if isinstance(command, _PageSourceCommand):
                yield from command.source_files()

    def has_unsaved_text(self):
        stack = self._quick_crop_undo
        return any(stack.command(i).text_edit for i in range(stack.index()))

    def reset_page_edits(self):
        self.cancel_text_edit()
        # Once saving rebases the model, its old source mappings no longer
        # identify the pages they did when the undo commands were recorded.
        self._quick_crop_undo.clear()

    def _editable_text_key(self):
        source = self._model_page_key()
        if source is not None:
            return self.model.order[self._current], source, document_revision(source[0])
        return None

    def _sync_editable_text(self, *_):
        if not self._pen_btn.isChecked():
            return
        key = self._editable_text_key()
        if key is None or self._text_key == key:
            return
        if self._text_key is not None:
            self._clear_editable_text()
        self._text_editor.message(tr("Textbereiche werden gesucht …"))
        if self._text_job is None:
            self._text_key = key
            self._run_text_job("scan")

    def _show_text_regions(self, scan):
        width, height = scan["page"]
        # Objects follow the text fields and are numbered on from them.
        self._text_regions = scan["regions"] + [
            {**part, "object": True, "text": "", "lines": [part["box"]], "matrix": part["frame"],
             "frame": {"origin": (part["box"][0] * width, part["box"][1] * height)}}
            for part in scan["objects"]]
        self._text_families = scan["families"]
        self._text_page = scan["page"]
        self._view.set_text_regions(self._text_regions)
        self._text_hint()

    def _text_hint(self):
        hint = (tr("In einen Text klicken, um ihn zu bearbeiten. Textfelder am Rand anfassen, "
                   "um sie zu verschieben, Bilder und Grafiken direkt. Daneben ein Rechteck "
                   "aufziehen, um mehrere auszuwählen.") if self._text_regions
                else tr("Nichts Bearbeitbares auf dieser Seite."))
        if self.has_unsaved_text():
            hint = tr("Seite geändert. Mit Strg+S speichern.") + "  " + hint
        self._text_editor.message(hint)

    # ── picking a field ──────────────────────────────────────────────────────

    def _text_spot(self, point):
        sheet = self._view._sheet_rect()
        return ((point.x() - sheet.x()) / sheet.width(), (point.y() - sheet.y()) / sheet.height())

    def _text_point(self, spot):
        sheet = self._view._sheet_rect()
        return QPointF(sheet.x() + spot[0] * sheet.width(), sheet.y() + spot[1] * sheet.height())

    def _click_text(self, index, point):
        spot = self._text_spot(point)
        if self._text_editor.region is not None:
            if self._text_editor.input.isReadOnly():
                return
            # The regions are read again once the change is in.
            if self.finish_text(lambda: self._click_text_at(spot)):
                return
            if index != self._text_editor.region:
                self._close_text_field()
        elif self._text_group.active:
            if (self._text_editor.input.isReadOnly()
                    or (index,) == self._text_group.indices):
                return
            if self.finish_text(lambda: self._click_text_at(spot)):
                return
            self._close_text_group()
        self._pick_text(index, point)

    def _click_text_at(self, spot):
        point = self._text_point(spot)
        self._pick_text(self._view.element_at(point), point)

    def _pick_text(self, index, point=None, hold=False):
        """Open a field for typing, or `hold` it as an object."""
        editor = self._text_editor
        if not 0 <= index < len(self._text_regions) or editor.input.isReadOnly():
            return
        if self._text_regions[index].get("object"):
            if not self.has_unapplied_text():
                self._select_text([index])
            return
        if index != editor.region:
            if self.has_unapplied_text():
                return
            self._text_lingers = False
            self._clear_text_group()
            self._drop_text_lift()
            self._view.select_text_region(index)
            editor.open_field(index, self._text_regions[index], self._text_families,
                              self._text_page, hold)
            self._text_wishes = []
            if hold:
                editor.input.picture, editor.input.picture_box = self._ghost_text(index)
            self._request_text("lift", index=index,
                               scale=editor.input.pixels_per_point() * self.devicePixelRatioF())
        elif not hold:
            self._text_command("edit")
        self._text_caret = None
        if not hold and point is None:
            editor.input.selectAll()
        elif not hold:
            editor.input.caret_at(point)
            # Placed again once the page's own font is there.
            self._text_caret = self._text_spot(point), editor.input.textCursor().position()

    def _ghost_text(self, index):
        """Something to drag until the field's own picture is there."""
        view = self._view
        rect = view.text_region_rect(index)
        x0, y0, x1, y1 = self._text_points(index)
        box = QRectF(x0, y0, x1 - x0, y1 - y0)
        if view._pixmap is None or rect is None:
            return None, box
        return view._pixmap.copy(
            rect.translated(-view._offset_x, -view._offset_y).toAlignedRect()), box

    def _text_points(self, index):
        width, height = self._text_page
        return tuple(value * size for value, size in
                     zip(self._text_regions[index]["box"], (width, height) * 2))

    def _text_outline(self, index):
        """The field along its own direction: its box is larger if it is turned."""
        frame = self._text_regions[index]["frame"]
        if abs(math.remainder(frame["angle"], 90)) < .01:
            x0, y0, x1, y1 = self._text_points(index)
            return QPolygonF(QRectF(x0, y0, x1 - x0, y1 - y0))
        along = QTransform().translate(*frame["origin"]).rotate(frame["angle"])
        return along.map(QPolygonF(QRectF(0, 0, frame["width"], frame["height"])))

    # ── several fields ───────────────────────────────────────────────────────

    def _select_text(self, indices):
        """Hold these fields as objects, whether it is one or many."""
        indices = sorted({i for i in indices if 0 <= i < len(self._text_regions)})
        self._close_text_field()
        self._close_text_group()
        objects = [i for i in indices if self._text_regions[i].get("object")]
        if len(indices) == 1 and not objects:
            self._pick_text(indices[0], hold=True)
            return
        if not indices:
            return
        self._text_lingers = False
        self._clear_text_group()
        self._text_group.open(indices, [self._text_points(i) for i in indices], self._text_page,
                              resizable=True, texts={number: self._text_outline(i) for number, i in enumerate(indices)
                                     if i not in objects},
                              frame=self._text_regions[indices[0]]["matrix"] if len(indices) == 1 else None)
        self._text_group.pictures = [(*ghost, number) for number, i in enumerate(indices)
                                     if (ghost := self._ghost_text(i))[0]]
        self._text_editor.input.close_field()
        image = len(objects) == len(indices) == 1 and self._text_regions[indices[0]]["image"]
        self._text_editor.set_group(len(indices), len(objects), image)
        self._text_group.cropping = self._text_editor.crop.isChecked()
        self._view.setFocus()
        self._text_wishes = []
        self._request_text("lift", index=indices,
                           scale=self._text_group.pixels_per_point() * self.devicePixelRatioF())

    def _selected_text_fields(self):
        if self._text_group.active:
            return self._text_group.indices
        return () if self._text_editor.region is None else (self._text_editor.region,)

    def _toggle_text(self, point):
        """Shift or Ctrl and a click: add a field to the selection or take it out."""
        if self._text_editor.input.isReadOnly():
            return
        spot = self._text_spot(point)

        def toggle(chosen):
            at = self._text_point(spot)
            self._select_text(set(chosen) ^ {self._view.element_at(at)})
        # Applying a draft numbers the fields anew.
        if not self.finish_text(lambda: toggle(self._text_written)):
            toggle(self._selected_text_fields())

    def _select_text_area(self, area, add):
        def select(chosen):
            hits = self._view.text_regions_in(area)
            if hits or add:
                self._select_text((set(chosen) if add else set()) | set(hits))
        if self._text_editor.input.isReadOnly() or self._text_lingers:
            # Pressing the button had the last change applied. It is still on its way.
            self._text_then = lambda: select(self._text_written)
        elif not self.finish_text(lambda: select(self._text_written)):
            select(self._selected_text_fields())

    def _clear_text_group(self):
        if self._view.text_drag is self._text_group:
            self._view.text_drag = None
        self._text_group.clear()
        if self._text_editor.group:
            self._text_editor.set_group(0)

    def _close_text_group(self):
        """Let go of the group, back where it is in the document."""
        if not self._text_group.active:
            return
        self._move_timer.stop()
        self._text_editor.crop.setChecked(False)
        shown = self._text_lift_shown
        self._text_group.reset()
        if shown:
            self._text_group.finish()
            self._text_editor.set_group(0)
        else:
            self._clear_text_group()
        self._text_editor.set_busy(False)
        self._drop_text_lift()
        self._text_hint()
        if shown:
            self._render()
            self._linger()

    def _turn_refused(self):
        self._text_editor.message(tr("So gedreht passt der Text nicht auf die Seite."))

    def _group_dragged(self, finished):
        if finished:
            self._apply_text(self._hold_written_text)
        else:
            self._move_timer.start(600)     # arrow keys: one change for a run of them

    def _group_key(self, event):
        """Keys for the selected fields. Returns whether it was one of them."""
        copy, cut = (event.matches(key) for key in
                     (QKeySequence.StandardKey.Copy, QKeySequence.StandardKey.Cut))
        if self._pen_btn.isChecked() and event.matches(QKeySequence.StandardKey.SelectAll):
            def action():
                if not self._text_editor.input.isReadOnly():
                    everything = lambda: self._select_text(range(len(self._text_regions)))
                    if not self.finish_text(everything):
                        everything()
        elif not self._text_group.active:
            return False
        elif event.key() in ARROWS:
            step = 10. if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.

            def action():
                if not self._text_editor.input.isReadOnly():
                    self._text_group.nudge(*(step * way for way in ARROWS[event.key()]))
        elif copy or cut or event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            def action():
                self._text_command("copy" if copy else "cut" if cut else "delete")
        else:
            return False
        if event.type() == QEvent.Type.KeyPress:
            action()
        event.accept()
        return True

    def _grab_text(self, index, point):
        """The pointer took hold of a field's edge, open or not, or of an object."""
        editor = self._text_editor
        if editor.input.isReadOnly():
            return
        if index != editor.region:
            spot = self._text_spot(point)

            def again():
                at = self._text_point(spot)
                self._pick_text(self._view.element_at(at), hold=True)
            if self.finish_text(again):
                return
            self._select_text([index])
        if self._selected_text_fields() == (index,):
            held = self._text_group if self._text_group.active else editor.input
            held.begin_drag(point)
            self._view.text_drag = held

    def _text_menu(self, index, point, where):
        if self._text_editor.input.isReadOnly():
            return
        if (index >= 0 and index not in self._selected_text_fields()
                and not self.has_unapplied_text()):
            self._select_text([index])
        self._open_text_menu(where, self._text_spot(point))

    def _open_text_menu(self, where, spot=None):
        editor, menu = self._text_editor, QMenu(self)
        opened, names = bool(self._selected_text_fields()) and editor.region != NEW, editor.names()
        if editor.region is not None and editor.input.editing:
            for label, name in ((tr("Ausschneiden"), "cut_text"), (tr("Kopieren"), "copy_text"),
                                (tr("Einfügen"), "paste_text")):
                action = menu.addAction(label)
                action.setEnabled(name == "paste_text" or editor.input.textCursor().hasSelection())
                action.triggered.connect(getattr(editor.input, name))
            menu.addAction(tr("Alles auswählen")).triggered.connect(editor.input.selectAll)
            menu.addSeparator()
        for name in ("cut", "copy", "delete"):
            action = menu.addAction(names[name])
            action.setEnabled(opened)
            action.triggered.connect(lambda _checked, name=name: self._text_command(name))
        if self._text_group.active:
            menu.addSeparator()
            for title, button in [(button.toolTip(), button) for button in editor.object_buttons.values()]:
                if not button.isHidden():
                    action = menu.addAction(title)
                    action.setEnabled(button.isEnabled())
                    action.triggered.connect(lambda _checked, button=button: button.click())
            for button in editor.menus.values():
                if not button.isHidden():
                    menu.addAction(button.text()).setMenu(button.menu())
            menu.addSeparator()
        paste = menu.addAction(tr("Einfügen"))
        paste.setEnabled(copied_field() is not None)
        paste.triggered.connect(lambda: self._paste_text(spot))
        menu.exec(where)
        menu.deleteLater()

    def _text_command(self, name):
        editor, chosen = self._text_editor, self._selected_text_fields()
        if name in ("undo", "redo"):
            self.history(redo=name == "redo")
        elif editor.input.isReadOnly():
            return
        elif name in ("copy", "cut", "paste") and self._text_job is not None and chosen:
            self._text_wishes.append(name)      # the child is still taking the field off
        elif name == "paste":
            self._paste_text()
        elif not chosen:
            return
        elif editor.region == NEW and (name == "delete" or name == "hold" and not editor.has_draft()):
            self._discard_text_field()
        elif self._text_group.active and self._object_command(name):
            pass
        elif name == "edit":
            editor.set_editing(True)
            self._show_text_lift()
        elif name == "hold":
            if not self.finish_text(self._hold_written_text):
                editor.set_editing(False)
        elif name == "delete":
            self._move_timer.stop()
            editor.set_busy(True)
            self._request_text("edit", index=list(chosen), replacement="")
        elif self._text_lift is not None:
            art = self._text_lift["art"]
            if art is None:
                editor.message(tr("Diese Auswahl kann nicht kopiert werden."))
                return
            copy_field(os.path.join(self._text_lift["pending"].name, "field.pdf"), art,
                       "\n".join(self._text_regions[i]["text"] for i in chosen
                                 if self._text_regions[i]["text"]), self._text_key[0])
            if name == "cut":
                self._text_command("delete")

    def _object_command(self, name):
        """What the panel can do to images, drawings and several elements."""
        group, editor = self._text_group, self._text_editor
        what, _, how = name.partition("_")
        if what == "turn":
            group.turn(-90 if how == "left" else 90)
        elif what == "flip":
            group.flip(how == "across", how == "down")
        elif what == "align":
            if self.finish_text(lambda: (self._hold_written_text(), group.align(how))):
                return True
            group.align(how)
        elif name == "crop":
            if self.finish_text(self._hold_written_text):
                return True
            group.cropping = editor.crop.isChecked()
            self._view.update()
        elif what == "arrange" or name == "replace":
            if self.finish_text(lambda: (self._hold_written_text(), self._object_command(name))):
                return True
            change = {"arrange": how}
            if name == "replace":
                change = {"picture": self._choose_picture(tr("Bild ersetzen"))}
                if not change["picture"]:
                    return True
            editor.crop.setChecked(False)
            editor.set_busy(True)
            self._text_then = self._hold_written_text
            self._request_text("edit", index=list(group.indices), **change)
        else:
            return False
        return True

    # ── adding text and images ───────────────────────────────────────────────

    def _choose_picture(self, title):
        return QFileDialog.getOpenFileName(self, title, "", image_dialog_filter())[0]

    def _stop_adding(self):
        self._add_picture = None
        was, self._view.placing = self._view.placing, False
        for button in (self._text_editor.add_text, self._text_editor.add_image):
            button.setChecked(False)
        return was

    def _start_adding(self, kind):
        """The next click or drag on the page says where it goes."""
        editor = self._text_editor
        self._stop_adding()
        if (not kind or self._text_key is None or editor.input.isReadOnly()
                or self.finish_text(lambda: self._start_adding(kind))):
            return
        picture = self._choose_picture(tr("Bild hinzufügen")) if kind == "image" else None
        if kind == "image" and not picture:
            return
        self._close_text_field()
        self._close_text_group()
        self._add_picture = picture
        self._view.placing = True
        (editor.add_image if picture else editor.add_text).setChecked(True)
        editor.message(tr("Auf die Seite klicken oder einen Rahmen in der gewünschten Breite aufziehen."))

    def _add_at(self, area):
        picture = self._add_picture
        self._stop_adding()
        if self._text_key is None:
            return
        page_width, page_height = self._text_page
        area = QRectF(area.x() * page_width, area.y() * page_height,
                      area.width() * page_width, area.height() * page_height)
        drawn = area.width() * self._text_editor.input.canvas._sheet_rect().width() / page_width > 8
        if picture:
            self._text_editor.message(tr("Wird eingefügt …"))
            self._text_editor.input.setReadOnly(True)
            self._text_then = self._hold_written_text
            self._request_text("edit", picture=picture, add={
                "at": (area.x(), area.y()), "width": area.width() if drawn else None})
            return
        # As the text nearby looks, for it to belong to the page.
        near = min((region for region in self._text_regions if not region.get("object")),
                   default=None, key=lambda region: _distance(area.topLeft(), region["box"], self._text_page))
        if near is not None:
            _, family, bold, italic = near["runs"][0]
            size, ink = near["details"][0]
        else:
            family = next((name for name in ("Helvetica", "Arial", "Liberation Sans", "DejaVu Sans")
                           if name in self._text_families), self._text_families[0])
            size, ink, bold, italic = 12., 0, False, False
        top = area.y() if drawn else area.y() - size * .6
        top = max(0., min(top, page_height - size * 1.3))
        width = area.width() if drawn else page_width - area.x() - 4
        width = max(size, min(width, page_width - area.x()))
        self._text_lingers = False
        self._text_editor.open_field(NEW, {
            "text": "", "runs": [("", family, bold, italic)], "details": [(size, ink)],
            "style": {"align": "left", "leading": 1.15, "gap": 0., "indents": [], "fixed": drawn},
            "frame": {"origin": (area.x(), top), "angle": 0., "width": width if drawn else size * .5,
                      "height": max(size * 1.2, area.height() if drawn else 0),
                      "wrap": width, "baseline": size}},
            self._text_families, self._text_page)

    def _paste_text(self, spot=None):
        field = copied_field()
        if (field is None or not self._pen_btn.isChecked() or self._text_key is None
                or self._text_job is not None and self._text_kind != "lift"):
            return
        if self.finish_text(lambda: self._paste_text(spot)):
            return
        boxes = [copied["box"] for copied in field.art["fields"]]
        x0, y0 = (min(box[i] for box in boxes) for i in (0, 1))
        x1, y1 = (max(box[i] for box in boxes) for i in (2, 3))
        width, height = self._text_page
        if spot is not None:
            x, y = spot[0] * width, spot[1] * height
        else:
            # Beside what it was copied from, and beside earlier copies.
            taken = [region["frame"]["origin"] for region in self._text_regions]
            first, step = boxes[0], 0
            while step < 20:
                x, y = x0 + 12 * step, y0 + 12 * step
                if not any(abs(a - first[0] - 12 * step) < 8 and abs(b - first[1] - 12 * step) < 8
                           for a, b in taken):
                    break
                step += 1
        x = max(0, min(x, width - (x1 - x0)))
        y = max(0, min(y, height - (y1 - y0)))
        self._text_editor.message(tr("Wird eingefügt …"))
        self._close_text_field()
        self._close_text_group()
        self._text_editor.input.setReadOnly(True)
        self._text_then = self._hold_written_text
        self._request_text("edit", paste={**field.art, "path": field.path, "at": (x, y)},
                           keep=field)

    # ── what the view shows meanwhile ────────────────────────────────────────

    def _keep_picture(self):
        """Let the page on screen stand in until its changed version is drawn."""
        self._swap_key = self._last_pm_key
        self._swap_uid = self._text_key[0] if self._text_key else self._current_uid()
        self._region_stale = self._region_img is not None
        self._render_gen += 1
        for name in ("_render_task", "_region_task"):
            task = getattr(self, name)
            if task is not None:
                task.cancel()
                setattr(self, name, None)

    def _picture_is_current(self):
        if self._region_img is not None:
            return not self._region_stale
        return self._stand_in_is_current()

    def _show_text_lift(self):
        """Show the page without the open field, if that is ready."""
        if self._text_lift is not None and not self._text_lift_shown:
            self._keep_picture()
            self._text_lift_shown = True
            self._render()

    def _drop_text_lift(self):
        lift, self._text_lift = self._text_lift, None
        if lift is None:
            return
        path = self._lift_source(lift)[0]
        if self._text_lift_shown:
            self._keep_picture()
            self._text_lift_shown = False
        release(path)
        _FullPageCache.evict_tab(path)

    def _lift_source(self, lift):
        return os.path.join(lift["pending"].name, "page.pdf"), 0, self._text_key[1][2]

    def _text_repainted(self):
        if not self._picture_is_current():
            return
        if self._text_lingers:
            self._end_linger()
        elif self._text_lift_shown and self._text_group.active:
            if not self._text_group.text_shown:
                self._text_group.text_shown = True
                self._view.update()
        elif self._text_lift_shown and not self._text_editor.input.text_shown:
            self._text_editor.input.text_shown = True
            self._text_editor.input.place()

    def _linger(self):
        """Keep the text in view until the page itself shows it."""
        self._text_lingers = True
        self._linger_timer.start(1500)      # a page that cannot be drawn
        if self._picture_is_current():
            self._end_linger()

    def _end_linger(self):
        self._linger_timer.stop()
        if not self._text_lingers:
            return
        self._text_lingers = False
        if self._text_editor.region is None:
            self._text_editor.input.close_field()
        if self._text_group.lingers:
            self._text_group.clear()
        then, self._text_then = self._text_then, None
        if then is not None:
            QTimer.singleShot(0, lambda: None if sip.isdeleted(self) else then())

    def _close_text_field(self):
        if self._text_editor.region is None:
            return
        self._move_timer.stop()
        shown = self._text_lift_shown
        self._text_editor.close_field(linger=shown)
        self._view.select_text_region(-1)
        self._view.setFocus()
        self._drop_text_lift()
        self._text_hint()
        if shown:
            self._render()
            self._linger()

    def _discard_text_field(self):
        self._close_text_field()
        self._text_editor.input.close_field()

    def _hold_written_text(self):
        """Keep hold of the fields just written, to go on moving them."""
        self._select_text(self._text_written)

    # ── the child process ────────────────────────────────────────────────────

    def _field_dragged(self, finished):
        editor = self._text_editor
        if editor.input.editing:
            return                  # part of the draft
        if finished:
            self._apply_text(self._hold_written_text)
        elif self._view.text_drag is None and editor.input._press is None:
            self._move_timer.start(600)     # arrow keys: one change for a run of them

    def _apply_text(self, then=None):
        editor = self._text_editor
        self._move_timer.stop()
        if not self._has_text_draft() or editor.input.isReadOnly():
            return
        self._text_then = then
        if self._text_group.active:
            editor.set_busy(True)
            self._request_text("edit", index=list(self._text_group.indices),
                               place=self._text_group.place())
            return
        changes = editor.request()
        editor.set_busy(True)
        self._request_text("edit", index=None if editor.region == NEW else editor.region, **changes)

    def _commit_text(self, result):
        uid, source, _ = self._text_key
        try:
            path = keep_edited_page(result["pending"], source)
        except OSError:
            self._text_failed(tr("Textbearbeitung fehlgeschlagen."))
            return
        self._text_editor.close_field(linger=True)
        if self._text_group.active:
            if not self._text_group.moved():
                self._text_group.pictures = []      # deleted
            self._text_group.finish()
            self._text_editor.set_group(0)
        self._view.setFocus()
        self._drop_text_lift()
        self._keep_picture()
        # The child has read the new page already, so it is not scanned again.
        source = path, 0, source[2]
        self._text_key = uid, source, document_revision(path)
        self._text_written = result["fields"]
        # Undo and Redo report through the tab's state. The regions have to
        # belong to the new page by then.
        self._quick_crop_undo.push(_PageSourceCommand(
            self, self.model, {uid: self.model.foreign_src.get(uid)}, {uid: (path, 0)},
            tr("Seite bearbeiten"), tr("Seite geändert. Mit Strg+S speichern."), text_edit=True))
        if self._text_key == self._editable_text_key():
            self._show_text_regions(result["scan"])
            self._linger()

    def _text_failed(self, message, lifting=False):
        self._text_then = None
        editor = self._text_editor
        if self._text_group.active:
            self._close_text_group()
        elif lifting:
            self._discard_text_field()
        elif editor.region is not None:
            editor.set_busy(False)
        else:
            editor.input.setReadOnly(False)
        if editor.region is not None and not editor.input.editing:
            # The field goes back to where it is in the document.
            self._discard_text_field()
        editor.message(message)

    def _request_text(self, kind, **request):
        if self._text_job is None:
            self._run_text_job(kind, **request)
            return
        self._text_queue = kind, request
        if self._text_kind == "lift":
            self._text_generation += 1      # its result is no longer wanted
            self._text_job.cancel()

    def _run_text_job(self, kind, **request):
        source = self._text_key[1]
        model = self.model
        generation = self._text_generation
        key = self._text_key
        index = request.get("index")
        if isinstance(index, int):
            index = [index]
        fields, objects = None, []
        if index is not None:
            texts = sum(not region.get("object") for region in self._text_regions)
            fields = [i for i in index if i < texts]
            objects = [(i - texts, self._text_regions[i]["key"]) for i in index if i >= texts]
        expected = [self._text_regions[i]["text"] for i in fields or ()]

        def current():
            return (not sip.isdeleted(self) and self._text_generation == generation
                    and self.model is model
                    and self._editable_text_key() == key)

        def finish():
            if sip.isdeleted(self):
                return
            self._text_job = None
            wishes, self._text_wishes = self._text_wishes, []
            for name in wishes:
                self._text_command(name)
            if self._text_job is not None:
                return
            queued, self._text_queue = self._text_queue, None
            if queued is not None and self._editable_text_key() == key:
                self._run_text_job(queued[0], **queued[1])
            else:
                self._sync_editable_text()

        def failed(_exc):
            if current():
                self._text_failed(tr("Textbearbeitung fehlgeschlagen."), kind == "lift")

        def done(result):
            if not current():
                return
            status = result["status"]
            if status == "ready":
                self._show_text_regions(result)
            elif status == "lifted":
                self._text_lifted(result)
            elif status == "edited":
                self._commit_text(result)
            else:
                self._text_failed({
                    "unsupported": tr("Dieser PDF-Text kann nicht sicher ersetzt werden.") if not objects
                                   else tr("Diese Auswahl kann nicht sicher geändert werden."),
                    "face": tr("Schriftschnitt nicht verfügbar oder nicht einbettbar. Andere Schriftart wählen."),
                    "characters": tr("Für einige Zeichen fehlt eine passende Schrift."),
                    "too-long": tr("Der Ersatztext passt nicht in den verfügbaren Platz."),
                    "missing": tr("Für die Textbearbeitung fehlt PyMuPDF."),
                }[status], kind == "lift")

        def work(task):
            return run_text_edit(
                task, source, fields, request.get("replacement"), expected,
                size=request.get("scale"), formats=request.get("formats"),
                place=request.get("place"), lift=kind == "lift", paste=request.get("paste"),
                objects=objects, style=request.get("style"), add=request.get("add"),
                arrange=request.get("arrange"), picture=request.get("picture"))

        self._text_kind = kind
        self._text_job = submit_with_unlocked_sources(
            submit, work, [source[0]], owner=owning_tab(self) or self, name="edit-pdf-text",
            on_done=done, on_error=failed, on_finished=finish)

    def _text_lifted(self, result):
        editor, group = self._text_editor, self._text_group
        if group.active:
            self._text_lift = result
            if result["art"] is not None:
                folder = result["pending"].name
                # The child draws objects first, for the text to lie on them.
                isolated = [bool(self._text_regions[i].get("object")) for i in group.indices]
                numbers = sorted(range(len(isolated)), key=lambda number: not isolated[number])
                group.pictures = [
                    (QPixmap(os.path.join(folder, field["picture"])),
                     QRectF(QPointF(*field["box"][:2]), QPointF(*field["box"][2:])), number)
                    for number, field in zip(numbers, result["art"]["fields"])]
            if group.moved() or self._view.text_drag is group:
                self._show_text_lift()
            return
        if editor.region is None:
            return
        self._text_lift = result
        editor.lifted(result["layout"], result["fonts"], result["art"], result["pending"].name)
        if self._text_caret is not None:
            spot, position = self._text_caret
            cursor = editor.input.textCursor()
            if (not cursor.hasSelection() and cursor.position() == position
                    and not editor.input.document().isUndoAvailable()):
                editor.input.caret_at(self._text_point(spot))
        if editor.input.editing or editor.moved() or self._view.text_drag:
            self._show_text_lift()

    def _turn_to(self, page, *, scroll_y=0.0, at_bottom=False):
        """Show another page, whichever control asked for it."""
        self._cancel_quick_crop()
        self._current = page
        self._scroll_x = 0.0
        self._scroll_y = scroll_y
        # Recorded as intent, not as a coordinate: _place_scroll puts the
        # view at the bottom once something knows how tall the page is.
        self._want_bottom = at_bottom
        # These are the previous page's. _render measures the new one before
        # it lays the scroll out, and the wheel only uses fresh ones.
        self._page_w_pt = 0.0
        self._page_h_pt = 0.0
        self._render()

    def next_page(self):
        if self.finish_text(self.next_page):
            return
        if self.model and self._current < len(self.model.order) - 1:
            self._turn_to(self._current + 1)
        else:
            self._cancel_quick_crop()

    def prev_page(self, start_at_bottom=False):
        if self.finish_text(lambda: self.prev_page(start_at_bottom)):
            return
        if self._current > 0:
            self._turn_to(self._current - 1, at_bottom=bool(start_at_bottom))
        else:
            self._cancel_quick_crop()

    def go_to(self, page_1based):
        if self.finish_text(lambda: self.go_to(page_1based)):
            return
        self._turn_to(max(0, min(self._page_count() - 1, page_1based - 1)))

    def eventFilter(self, obj, event):
        if (obj is self._view and event.type() in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride)
                and self._group_key(event)):
            return True
        if (obj is self._view and event.type() == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape and self.escape_text_edit()):
            return True
        if (obj is self._view and event.type() == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape
                and self._crop_btn.isChecked()):
            self._crop_btn.setChecked(False)
            return True
        if (obj is self._view and event.type() == QEvent.Type.Resize
                and self.pdf_path and not self._manager_active):
            # Scrollbars, rulers and the navigation rail can resize the canvas
            # without resizing SinglePageView. Invalidate work sized for the
            # old viewport and render after Qt has finished the layout pass.
            # Otherwise a zoom can settle with a bitmap at the old fit scale.
            self._render_gen += 1
            if self._render_task is not None:
                self._render_task.cancel()
                self._render_task = None
            if self._region_task is not None:
                self._region_task.cancel()
                self._region_task = None
            self._showing_provisional = True
            self._size_retry_timer.start(0)
        return super().eventFilter(obj, event)

    def history(self, redo=False):
        """Undo or redo in the open text field, else the last page change."""
        field = self._text_editor.input
        if self._text_group.active:
            if field.isReadOnly():
                return
            moved = self._text_group.moved()
            self._close_text_group()
            if moved:
                return
        if self._text_editor.region is not None:
            if field.isReadOnly():
                return
            document = field.document()
            if self._text_editor.region == NEW and not self._text_editor.has_draft():
                self._discard_text_field()
                return
            if document.isRedoAvailable() if redo else document.isUndoAvailable():
                (field.redo if redo else field.undo)()
                return
            if self._text_editor.has_draft():
                return
            self._discard_text_field()
        if redo:
            self._quick_crop_undo.redo()
        else:
            self._quick_crop_undo.undo()

    def history_state(self):
        """(can undo, can redo), for what history() would act on."""
        if self._text_group.active and self._text_editor.input.isReadOnly():
            return False, False
        if self._text_editor.region is not None:
            if self._text_editor.input.isReadOnly():
                return False, False
            draft = self._text_editor.input.document()
            if (draft.isUndoAvailable() or draft.isRedoAvailable()
                    or self._text_editor.has_draft()):
                return draft.isUndoAvailable(), draft.isRedoAvailable()
        return self._quick_crop_undo.canUndo(), self._quick_crop_undo.canRedo()

    def _guide_stack(self):
        return self._quick_crop_undo

    def keyPressEvent(self, e):
        k    = e.key()
        ctrl  = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)

        if ctrl:
            # ── Undo / redo (Ctrl+Z / Ctrl+Y) ───────────────────────────────
            if k in (Qt.Key.Key_Z, Qt.Key.Key_Y):
                self.history(redo=k == Qt.Key.Key_Y or shift)
                return
            if k == Qt.Key.Key_V and self._pen_btn.isChecked():
                self._text_command("paste"); return
            # ── Zoom (Acrobat: Ctrl++/Ctrl+-, Ctrl+0=fit, Ctrl+1=100%) ──────
            if k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
                self._zoom_in(); return
            if k == Qt.Key.Key_Minus:
                self._zoom_out(); return
            if k == Qt.Key.Key_0:
                self._zoom_fit(); return
            if k == Qt.Key.Key_1:
                self._zoom_actual_size(); return
            # ── Rulers (Acrobat: Ctrl+R) ─────────────────────────────────────
            if k == Qt.Key.Key_R:
                self.toggle_rulers(); return
            # ── Navigation ───────────────────────────────────────────────────
            if k == Qt.Key.Key_Home:
                self.go_to(1); return
            if k == Qt.Key.Key_End:
                if self.model: self.go_to(len(self.model.order)); return
            # ── Go to page (Acrobat: Ctrl+Shift+N or Ctrl+G) ─────────────────
            if k == Qt.Key.Key_G or (shift and k == Qt.Key.Key_N):
                self._go_to_dialog(); return
            # ── Print ─────────────────────────────────────────────────────────
            if k == Qt.Key.Key_P:
                parent = owning_tab(self.parent())
                if parent:
                    parent._print()
                return
            super().keyPressEvent(e)
            return

        # ── Page navigation (no modifier) ────────────────────────────────────
        if k in (Qt.Key.Key_Right, Qt.Key.Key_Down,
                 Qt.Key.Key_PageDown, Qt.Key.Key_Space, Qt.Key.Key_Return,
                 Qt.Key.Key_Enter):
            self.next_page()
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_PageUp,
                   Qt.Key.Key_Backspace):
            self.prev_page()
        elif k == Qt.Key.Key_Home:
            self.go_to(1)
        elif k == Qt.Key.Key_End:
            if self.model: self.go_to(len(self.model.order))
        else:
            super().keyPressEvent(e)

    def _go_to_dialog(self):
        """Ctrl+G / Ctrl+Shift+N: Go-to-page input (like Acrobat)."""
        if not self.model:
            return
        n = len(self.model.order)
        page, ok = QInputDialog.getInt(
            self, tr("Gehe zu Seite"), tr('Seite (1 – {p0}):').format(p0=n),
            self._current + 1, 1, n)
        if ok:
            self.go_to(page)
