"""
Zuschneiden / Skalieren — set the sheet size, crop inside it, fit the artwork,
set bleed and finished trim, and add cut marks. Shows the sheet it will produce.
"""
import os
from dataclasses import replace
from tools.render.caches import _FullPageCache, _revision, cached_screen_page
from tools.render.queue import _ThumbSignals, _ThumbTask, _render_queue, _thumb_render_width
from tools.theme import PAPER
from PyQt6.QtWidgets import QCheckBox, QHBoxLayout, QLabel
from PyQt6.QtCore import QRect, QRectF
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6 import sip
from tools.app_state import AppState
from tools.controls import LayoutTree
from tools._base import BasePanel
from tools.source_lifetime import _lease_source_paths, _release_source_paths
from tools.i18n import tr
from tools.pagebox import is_quarter_turned
from tools.panels._shared import MM_TO_PT, PreviewPane, PreviewPageBar, size_text
from tools.panels._box_settings import BoxSettings
from tools.leased_render import LeasedThumbTask
from tools.panels._press_boxes import PressLayout, read_piece_boxes, write_press_boxes
from tools.render.placeholder import paint_page_number
from tools.render.region import cached_page_size_pt, page_size_pt
from tools.jobs import Progress, null_progress, submit
from tools.viewer.box_overlay import paint_boxes


# ══════════════════════════════════════════════════════════════════════════════
# CROP / RESIZE
# ══════════════════════════════════════════════════════════════════════════════
class CropResizePanel(BoxSettings, BasePanel):
    TITLE         = "Zuschneiden / Skalieren"
    SUBTITLE      = ""
    RUN_LABEL     = "Ausführen"

    def __init__(self, parent=None):
        self._init_boxes()
        self._preview_signals = _ThumbSignals()
        self._preview_signals.ready.connect(self._on_preview_image_ready)
        self._preview_gen = 0
        self._preview_task = None
        self._preview_task_key = None
        self._preview_failed = None     # the last image that could not be drawn
        self._preview_meta_job = None
        self._preview_meta_key = None
        self._preview_meta_error = None
        self._piece_boxes = {}
        super().__init__(parent)

    def _setup(self):
        self._preview_index = 0
        self._page_positions = []
        right_w = self.setup_split_view()
        self.use_side_switch(LayoutTree("crop"))
        self._reset.setToolTip(tr("Setzt die einzelne Seite zurück, auch für N-Up und Broschüre"))
        self._footer_rows.insertLayout(0, self._scope)
        self._build_problem_label()

        right_l = right_w.layout()

        # Shared preview pane — owns zoom controls, Ctrl+wheel, and the refresh
        # wiring (page change / new PDF / on show / on resize). This panel only
        # supplies the render callback below.
        self._pane = PreviewPane(
            lambda w, h, z: self._render_preview(w, h, z, async_load=True),
            page_step=self._step_preview_page, rulers=True,
            guide_page=self._guide_page)
        self._preview      = self._pane.label   # kept for _apply_theme()
        self._preview_info = self._pane.info
        self._preview_info.setMinimumWidth(1)
        self._preview.setWordWrap(True)
        self._page_bar = PreviewPageBar('Seite')
        self._page_bar.valueChanged.connect(self._show_preview_page)
        self._page_status = QLabel()
        self._page_status.setObjectName('dimLabel')
        self._pane.add_navigation(self._page_bar, self._page_status)
        self._clear_navigation()
        right_l.addWidget(self._pane)

        self._apply_theme()
        AppState.get().pdf_changed.connect(self._document_changed)

    def _guide_page(self):
        """What the cyan guides belong to: the source page on show, however the
        page manager has ordered it."""
        if not self._page_positions:
            return None
        return self._preview_source(AppState.get().current_pdf, self._page_positions[self._preview_index])

    def _document_changed(self, *_):
        self._cancel_preview_work()
        self._piece_boxes.clear()
        self._forget_all_boxes()
        self._preview_index = 0
        for section in self.sections:
            section.size_label.setText("—")
        self._clear_navigation()
        # PreviewPane receives the document signal before this panel resets
        # its navigation state.
        self._pane.refresh()

    def _preview_positions(self):
        model = AppState.get().page_model
        if model is None or not model.order:
            return []
        if self.apply_all.isChecked() or not model.selected:
            return list(range(len(model.order)))
        return [i for i, uid in enumerate(model.order) if uid in model.selected]

    def _set_page_range(self, positions, document_total):
        self._page_positions = positions
        self._preview_index = min(self._preview_index, max(0, len(positions) - 1))
        bar = self._page_bar
        was_blocked = bar.blockSignals(True)
        bar.setRange(0, max(0, len(positions) - 1))
        bar.setPageStep(1)
        bar.setValue(self._preview_index)
        bar.blockSignals(was_blocked)
        bar.setEnabled(len(positions) > 1)
        self._pane.set_page_total(len(positions))
        current = positions[self._preview_index] + 1 if positions else 0
        self._page_status.setText(tr('Seite {p0} / {p1}').format(
            p0=current, p1=document_total))

    def _clear_navigation(self):
        self._set_page_range([], 0)

    def _show_preview_page(self, index):
        self._preview_index = index
        model = AppState.get().page_model
        self._set_page_range(self._page_positions,
                             len(model.order) if model is not None else 0)
        if (model is not None and not model.selected
                and not self.apply_all.isChecked() and self._page_positions):
            # With no explicit selection, the current page is also the page
            # the run will crop. Keep navigation and the output target aligned.
            state = AppState.get()
            page = self._page_positions[index]
            if state.current_page != page:
                state.current_page = page  # its signal refreshes the pane
                return
        self._pane.refresh()

    def show_place(self, position, box=None):
        """Turn to this page (for the search). With
        pages selected only those are shown, and the others stay where they are."""
        positions = self._preview_positions()
        if position not in positions:
            return
        self._page_bar.setValue(positions.index(position))
        self._pane.reveal_mark()

    def shown_position(self):
        return self._preview_position(self._preview_positions())

    def _step_preview_page(self, direction):
        self._page_bar.setValue(self._page_bar.value() + direction)

    def build_ui(self, layout):
        layout.setSpacing(3)
        self._build_boxes(layout)
        self.apply_all = QCheckBox(tr("Alle PDF-Seiten"))
        self._sel_info = QLabel()
        self._sel_info.setObjectName("dimLabel")
        self._scope = QHBoxLayout()
        self._scope.addWidget(self.apply_all)
        self._scope.addStretch()
        self._scope.addWidget(self._sel_info)

        self.apply_all.toggled.connect(self._update_preview)

    def _apply_theme(self):
        super()._apply_theme()
        self._style_boxes()
        # The preview is a pixmap painted over that label, and it paints its own
        # backdrop from the palette. Restyling the label alone left the previous
        # theme's canvas sitting on top of the new one until something else
        # happened to trigger a render. refresh() no-ops while hidden.
        self._pane.refresh()

    def _cancel_preview_image(self):
        # The shared queue can still be drawing the previous tool after this
        # panel is hidden. Do not let that obsolete page delay the new view.
        if self._preview_task is not None:
            self._preview_task.cancel()
            self._preview_gen += 1
        self._preview_task = None
        self._preview_task_key = None

    def _cancel_preview_work(self):
        self._cancel_preview_image()
        self._preview_failed = None
        if self._preview_meta_job is not None:
            self._preview_meta_job.cancel()
        self._preview_meta_job = None
        self._preview_meta_key = None
        self._preview_meta_error = None

    def hideEvent(self, event):
        self._cancel_preview_work()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._cancel_preview_work()
        super().closeEvent(event)

    def _reset_values(self):
        self._reset_boxes()
        self._update_preview()
        self.log.clear_log()

    def _current_preview_size(self):
        pdf_path = AppState.get().current_pdf
        if not pdf_path or not os.path.isfile(pdf_path):
            return None
        page_idx = self._preview_position(self._preview_positions())
        source = self._preview_source(pdf_path, page_idx)
        size = self._known_preview_size(source)
        return size if size[0] > 0 and size[1] > 0 else None

    def _preview_position(self, positions):
        state = AppState.get()
        if not positions:
            return 0
        if not state.page_model.selected and not self.apply_all.isChecked():
            return max(0, min(state.current_page, len(positions) - 1))
        return positions[min(self._preview_index, len(positions) - 1)]

    def _get_target_pages(self):
        """(page index, uid) for the pages this run should act on.

        The index is a position in the document as displayed — the same thing
        enumerate() yields over current_pdf()'s pages — and not the page's
        original number in the file on disk.

        It used to be the original number, from model.orig(). The two agree
        only while the page manager is showing the file unchanged, which is
        why this looked fine most of the time: reorder, delete or insert
        anything and they part company, and every user of this measures
        against the flattened snapshot, where display order is the only order
        there is. Deleting the first five pages of an eight-page document left
        the run hunting for pages 5, 6 and 7 of a file that now had three, so
        it matched nothing, changed nothing, and saved a copy of the input.
        """
        state = AppState.get(); model = state.page_model
        if model and model.selected:
            return [(pos, uid) for pos, uid in enumerate(model.order)
                    if uid in model.selected]
        if model and model.order:
            cur = max(0, min(state.current_page, len(model.order)-1))
            return [(cur, model.order[cur])]
        return []

    def _preview_source(self, pdf_path, page_idx):
        """Source page and page-manager turn for one displayed position.

        A flattened page-manager snapshot has different cache keys from the
        page the viewer already rendered. The model maps its displayed position
        back to that source, including pages pulled from other tabs.
        """
        state = AppState.get()
        model = state.page_model
        if model is not None and 0 <= page_idx < len(model.order):
            uid = model.order[page_idx]
            src_path, orig = model.page_source(uid, state.current_pdf or pdf_path)
            return src_path, orig, model.get_rotation(uid)
        return pdf_path, page_idx, 0

    def _known_preview_size(self, source):
        src_path, orig, rot = source
        size = cached_page_size_pt(src_path, orig)
        if size is not None:
            w, h = size
            return (h, w) if is_quarter_turned(rot) else (w, h)
        return _FullPageCache.get_dims(src_path, orig, rot)

    def _request_preview_sizes(self, sources, piece_keys=None):
        sizes = tuple(sorted({source[:2] for source in sources}))
        key = (sizes, tuple(sorted(piece_keys or ())))
        if self._preview_meta_key is not None:
            pending_sizes, pending_pieces = self._preview_meta_key
            # Dimensions can enter the render cache while this same job is
            # still reading declared boxes. Let it finish that second read.
            if set(sizes).issubset(pending_sizes) and set(key[1]).issubset(pending_pieces):
                return
        if self._preview_meta_job is not None:
            self._preview_meta_job.cancel()
        self._preview_meta_key = key
        self._preview_meta_error = None

        def ready(boxes):
            if sip.isdeleted(self) or self._preview_meta_key != key:
                return
            self._preview_meta_key = None
            self._piece_boxes.update(boxes)
            while len(self._piece_boxes) > 512:
                self._piece_boxes.pop(next(iter(self._piece_boxes)))
            self._pane.refresh()

        def failed(error):
            if sip.isdeleted(self) or self._preview_meta_key != key:
                return
            self._preview_meta_key = None
            self._preview_meta_error = (key, str(error))
            self._pane.refresh()

        def measure(job):
            report = Progress(job)
            for path, index in sizes:
                report.check()
                page_size_pt(path, index)
            if not piece_keys:
                return {}
            declared = read_piece_boxes(piece_keys, report)
            return {(source, piece_keys[source]): boxes for source, boxes in declared.items()}

        # Metadata first: a complex content stream must not keep the numbered
        # sheet at a guessed aspect ratio while the shared render queue draws.
        leases = ((), ())
        try:
            paths = [path for path, _ in sizes]
            paths.extend(source[0] for source in (piece_keys or ()))
            leases = _lease_source_paths(paths)
            self._preview_meta_job = submit(
                measure, owner=self,
                name='crop-preview-dimensions', on_done=ready, on_error=failed,
                on_cleanup=lambda: _release_source_paths(leases))
        except Exception as exc:
            _release_source_paths(leases)
            failed(exc)

    def _request_preview_image(self, source, render_width):
        key = (*source, render_width)
        if self._preview_failed == key:
            # Every answer refreshes the preview, which asks here again. A page
            # that cannot be drawn kept the render thread busy for good.
            return
        if (self._preview_task_key == key and self._preview_task is not None
                and self._preview_task._active):
            return
        if self._preview_task is not None:
            self._preview_task.cancel()
        self._preview_gen += 1
        self._preview_task_key = key
        task = LeasedThumbTask(self._preview_gen, 0, source[0], source[1],
                          source[2], render_width, self._preview_signals)
        self._preview_task = task
        # The tool is showing this one sheet now. Priority 0 preempts the old
        # view's thumbnail work and survives its cancel_queued(1) calls.
        _render_queue.submit(task, 0)

    def _on_preview_image_ready(self, gen, _card, _image):
        if gen != self._preview_gen or sip.isdeleted(self):
            return
        if self._preview_task is not None and self._preview_task.failed:
            self._preview_failed = self._preview_task_key
        self._preview_task = None
        self._preview_task_key = None
        self._pane.refresh()

    def _pending_preview(self, avail_w, avail_h, zoom, source_index, sheet=None, press=None):
        if sheet is not None:
            media_w, media_h = sheet
            self._pane.sheet_size_pt = sheet
            self._media_format.show_size(*sheet)
            fit = self._pane.page_scale(
                min(avail_w / media_w, avail_h / media_h), zoom)
            width, height = max(1, int(media_w * fit)), max(1, int(media_h * fit))
        else:
            width, height = max(1, avail_w), max(1, avail_h)
        area = (self._pane.begin_sheet(width, height) if sheet is not None
                else QRect(0, 0, width, height))
        pm = QPixmap(area.size())
        pm.fill(QColor(PAPER))
        painter = QPainter(pm)
        painter.translate(-area.x(), -area.y())
        rect = QRect(0, 0, width, height)
        paint_page_number(painter, rect, source_index)
        if press is not None:
            media_box = (0.0, 0.0, media_w, media_h)
            paint_boxes(painter, QRectF(rect), media_w, media_h, {
                "MediaBox": media_box, "CropBox": media_box,
                **self._piece_guides(press.bleed, press.trim)})
        painter.end()
        return pm, tr('rendert …')

    def _render_preview(self, avail_w, avail_h, zoom, async_load=False):
        # Drawing finds out what is wrong, so the reason and the button follow
        # it. Until a page is measured nothing is known to be wrong.
        self._problems = []
        try:
            return self._draw_preview(avail_w, avail_h, zoom, async_load)
        finally:
            self._show_problems()

    def _draw_preview(self, avail_w, avail_h, zoom, async_load):
        # The model resolves each displayed page to its source and rotation.
        # A preview needs no flattened PDF; require_pdf() still makes one for
        # the actual operation, where display order has to be written to disk.
        pdf_path = AppState.get().current_pdf
        if not pdf_path:
            self._sel_info.setText("")
            self._clear_navigation()
            return None, tr("Keine PDF geöffnet")
        if not os.path.isfile(pdf_path):
            # Same distinction the run makes: a document is open, its file is
            # not there any more. "No PDF open" describes a different problem
            # and sends the operator to fix the wrong one.
            self._sel_info.setText("")
            self._clear_navigation()
            return None, tr("Datei nicht mehr auffindbar")
        try:
            return self._render_page(self._show_scope(), pdf_path,
                                     avail_w, avail_h, zoom, async_load)
        except ValueError as exc:
            for section in self.sections:
                section.size_label.setText("—")
            return None, str(exc)

    def _show_scope(self):
        """Say which pages a run would change; returns the position on show."""
        positions = self._preview_positions()
        model = AppState.get().page_model
        page_idx = self._preview_position(positions)
        if model is not None and not model.selected and not self.apply_all.isChecked():
            self._preview_index = page_idx
        self._set_page_range(positions, len(model.order) if model else 0)
        n_pages = (len(positions) if self.apply_all.isChecked()
                   or (model and model.selected) else 1)
        if n_pages > 1:
            self._sel_info.setText(f"{n_pages} {tr('Seiten')}")
        else:
            self._sel_info.setText(f"{tr('Seite')} {page_idx + 1}")
        return page_idx

    def _declared_boxes(self, source, async_load):
        """The page's own piece boxes, or None while they are being read."""
        revision = _revision(source[0])
        declared = self._piece_boxes.get((source, revision))
        if declared is not None:
            return declared
        if not async_load:
            return read_piece_boxes((source,), null_progress())[source]
        error = self._preview_meta_error
        if error is not None and error[0] == ((), (source,)):
            raise ValueError(tr("Vorschau: {p0}").format(p0=error[1]))
        self._request_preview_sizes((), {source: revision})
        for section in (self.sheet, self.trim):
            section.size_label.setText("—")
        return None

    def _render_page(self, page_idx, pdf_path, avail_w, avail_h, zoom, async_load):
        source = self._preview_source(pdf_path, page_idx)
        if self._preview_task_key is not None and self._preview_task_key[:3] != source:
            # Geometry reads also take the pdfium lock. Cancel the outgoing
            # raster before asking for the next page's dimensions.
            self._cancel_preview_image()
        size = self._known_preview_size(source)
        if size[0] <= 0 or size[1] <= 0:
            if async_load:
                for section in self.sections:
                    section.size_label.setText("—")
                error = self._preview_meta_error
                if error is not None and error[0] == ((source[:2],), ()):
                    raise ValueError(tr('Vorschau: {p0}').format(p0=error[1]))
                self._request_preview_sizes((source,))
                target = self._media_target
                sheet = target[1] if target is not None and target[0] == "size" else None
                return self._pending_preview(avail_w, avail_h, zoom,
                                             source[1], sheet)
            raw_w, raw_h = page_size_pt(source[0], source[1])
            size = ((raw_h, raw_w) if is_quarter_turned(source[2])
                    else (raw_w, raw_h))
        pw, ph = size
        preparation = replace(self.page_preparation(), boxes=self._press_settings())
        declared = (self._declared_boxes(source, async_load)
                    if preparation.needs_declared_boxes else None)
        pending_boxes = preparation.needs_declared_boxes and declared is None
        media_w, media_h, edges = self._sheet_fields_or_page(pw, ph)
        if pending_boxes:
            # Reuse the raster while metadata is pending, without
            # advertising provisional box coordinates or marks.
            media = (0, 0, media_w, media_h)
            press = PressLayout(media, media, (1, 0, 0, 1, -edges[2], -edges[1]), ())
        else:
            problems = []
            (media_w, media_h), _, press = preparation.geometry(pw, ph, declared, problems)
            self._problems = problems
            self._sync_media_pct(media_w, media_h, pw, ph)
            # As the other two take it over: without the room for its own marks.
            carried = self.page_preparation()
            self._switch.show_page(size_text(*carried.geometry(pw, ph, declared, [])[0]),
                                   carried.changes_page)
        if not pending_boxes:
            self._show_page_box_sizes((media_w, media_h), press.bleed, press.trim)
            if declared is not None:
                self._show_trim_origin(*declared)
        self._pane.sheet_size_pt = (media_w, media_h)
        self._media_format.show_size(media_w, media_h)
        fit = self._fit(avail_w, avail_h, media_w, media_h)
        cs = self._pane.page_scale(fit, zoom)
        cw_px = max(1, int(media_w * cs))
        ch_px = max(1, int(media_h * cs))

        # A full viewer render or a page-manager thumbnail is already the same
        # source image this tool needs. Use either immediately. Only a display
        # size wider than every cached image calls for a new shared thumbnail.
        source_w = ph if is_quarter_turned(source[2]) else pw
        artwork_scale = max(press.artwork[0], press.artwork[3])
        render_scale = min(cs * artwork_scale, 1400.0 / max(pw, ph))
        wanted_w = max(1, int(pw * render_scale))
        render_w = _thumb_render_width(max(1, int(source_w * render_scale)),
                                       cap=1536)
        image, sharp = cached_screen_page(source[0], source[1], source[2],
                                          wanted_w)
        if not sharp:
            if async_load:
                self._request_preview_image(source, render_w)
            else:
                _ThumbTask(0, 0, source[0], source[1], source[2],
                           render_w, None).run()
                image, sharp = cached_screen_page(source[0], source[1],
                                                  source[2], wanted_w)
        else:
            self._cancel_preview_image()
        if image is None:
            result, info = self._pending_preview(avail_w, avail_h, zoom, source[1],
                                                 (media_w, media_h), None if pending_boxes else press)
        else:
            result, info = self._render_sheet(
                lambda painter, passes, screen: self._pane.draw_artwork(
                    painter, source, (pw, ph), passes, image, screen),
                pw, ph, media_w, media_h, cw_px, ch_px,
                press, sharp, guides=not pending_boxes)
        if self._preview_failed == (*source, render_w):
            info = tr("Diese Seite kann nicht dargestellt werden.")
        return result, info

    def _run_action(self):
        src_path = self.require_pdf()
        positions = None if self.apply_all.isChecked() else frozenset(
            pos for pos, _ in self._get_target_pages())
        if positions is not None and not positions:
            raise ValueError(tr("Keine Seiten ausgewählt."))
        margins = tuple(mm * MM_TO_PT for mm in self._margins_mm())
        settings = self._press_settings()
        media_target = self._media_target
        crop_target = self._crop_target
        out = self.save_pdf("PDF speichern als")
        if not out:
            raise ValueError(tr("Kein Ausgabepfad."))

        def done(count):
            self.open_result(out, os.path.basename(out))
            self.log.log(tr('{p0} Seite(n) bearbeitet.').format(p0=count))

        self.run_async(lambda report: write_press_boxes(
            src_path, out, positions, margins, media_target, crop_target,
            settings, report), done, source_paths=(src_path,))
