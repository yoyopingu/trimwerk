"""
N-Up — several pages on one sheet.

Every page comes as Scale/Crop leaves it. Set here is only the printed sheet:
Papierformat (`_sheet_settings.py`), the grid, and the order of the pages.
`nup.py` puts them on the sheet, for the preview and for the file.
"""
import os

from PyQt6 import sip
from PyQt6.QtCore import QRectF, QSignalBlocker, Qt
from PyQt6.QtGui import QColor, QPen
from PyQt6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QSpinBox

from tools._base import BasePanel
from tools.app_state import AppState
from tools.controls import LayoutTree
from tools.i18n import tr
from tools.leased_render import LeasedThumbTask
from tools.pagebox import _mat_inv, _mat_mul, is_quarter_turned
from tools.panels._crop_controls import BoxSection, field_pair, measurement
from tools.panels._press_boxes import LayoutProblem, artwork_passes, prepared_page
from tools.panels._shared import MM_TO_PT, PreviewPageBar, PreviewPane, size_text
from tools.panels._sheet_settings import (ImposedSheet, _same_box, _screen_rect, flip_edge,
                                          hint_label)
from tools.panels.nup import (DUPLEX, MAX_GRID, REPEAT, SEQUENCE, STACK, NUpSettings,
                              _nup_sheet_count, _nup_sheet_of, _nup_sheet_pages, turn_matrix,
                              write_nup)
from tools.render.caches import cached_screen_page
from tools.render.placeholder import paint_page_number
from tools.render.queue import _render_queue, _thumb_render_width, _ThumbSignals
from tools.theme import INK, _TV
from tools.viewer.box_overlay import paint_boxes


def _turned(source, angle):
    path, index, rotation = source
    return path, index, (rotation + angle) % 360


class NUpPanel(ImposedSheet, BasePanel):
    TITLE = "N-Up"
    ICON, INK = "grid", "c"
    NEEDS_DOCUMENT = True
    SUBTITLE = "Viele auf einem Bogen"
    RUN_LABEL = "Druckbogen erstellen …"

    def __init__(self, parent=None):
        self._init_sheet()
        self._sheet_index = 0
        self._largest_key = self._largest = None
        self._page_problems = ()    # what is wrong with the pages themselves
        self._tasks = {}
        self._signals = _ThumbSignals()
        self._signals.ready.connect(self._image_ready)
        super().__init__(parent)

    def _setup(self):
        right = self.setup_split_view()
        self.use_side_switch(LayoutTree("nup"))
        self._footer_rows.insertLayout(0, self._scope)
        self._build_summary()
        self._pane = PreviewPane(
            lambda w, h, z: self._render_preview(w, h, z, async_load=True),
            page_step=lambda step: self._page_bar.setValue(self._page_bar.value() + step),
            rulers=True,
            guide_page=lambda: ("sheet", AppState.get().current_pdf, self._sheet_index))
        self._preview = self._pane.label
        self._preview_info = self._pane.info
        self._page_bar = PreviewPageBar('Blatt')
        self._page_bar.valueChanged.connect(self._show_sheet)
        self._page_status = QLabel()
        self._page_status.setObjectName('dimLabel')
        self._pane.add_navigation(self._page_bar, self._page_status)
        self._set_sheet_range(0)
        right.layout().addWidget(self._pane)
        self._apply_theme()
        AppState.get().pdf_changed.connect(self._document_changed)
        AppState.get().current_page_changed.connect(self._source_page_changed)

    def use_page_tool(self, panel):
        super().use_page_tool(panel)
        # One choice for both: which pages the job is about.
        self.apply_all.setChecked(panel.apply_all.isChecked())
        self.apply_all.toggled.connect(panel.apply_all.setChecked)
        panel.apply_all.toggled.connect(self.apply_all.setChecked)

    def build_ui(self, layout):
        layout.setSpacing(3)
        self.grid = BoxSection(tr("Raster"), "Fold", tr("Anordnung der Seiten"))
        self.order = BoxSection(tr("Reihenfolge"), "Fold", tr("Seiten und Rückseiten"))
        self._build_sections(layout, self.grid, self.order)
        self._build_grid_controls(self.grid.form)
        self._build_order_controls(self.order.form)
        self.apply_all = QCheckBox(tr("Alle PDF-Seiten"))
        self.apply_all.setToolTip(tr("Ohne Auswahl werden alle Seiten angeordnet."))
        self.apply_all.toggled.connect(self._changed)
        self._sel_info = QLabel()
        self._sel_info.setObjectName("dimLabel")
        self._scope = QHBoxLayout()
        self._scope.addWidget(self.apply_all)
        self._scope.addStretch()
        self._scope.addWidget(self._sel_info)
        self._changed()

    def _build_grid_controls(self, form):
        self._fixed_hint = hint_label(tr(
            "Für die nächsten beiden Optionen unter Papierformat eine feste Größe wählen."))
        form.addWidget(self._fixed_hint)
        self.fill = QCheckBox(tr("So viele wie möglich"))
        self.fill.toggled.connect(self._changed)
        form.addWidget(self.fill)
        self._turned_hint = hint_label(tr(
            "Die Seiten liegen quer, so passen mehr auf den Bogen."))
        self._turned_hint.hide()
        form.addWidget(self._turned_hint)
        self.fit = QCheckBox(tr("Seiten ans Raster anpassen"))
        self.fit.toggled.connect(self._changed)
        form.addWidget(self.fit)
        self._scale_note = QLabel()
        self._scale_note.setObjectName("scaleNote")
        self._scale_note.setWordWrap(True)
        self._scale_note.hide()
        form.addWidget(self._scale_note)
        self.cols, self.rows = QSpinBox(), QSpinBox()
        for field in (self.cols, self.rows):
            field.setRange(1, MAX_GRID)
            field.setValue(2)
            field.setKeyboardTracking(False)
            field.valueChanged.connect(self._changed)
        form.addLayout(field_pair((tr("Spalten"), tr("Zeilen")), (self.cols, self.rows)))
        self.edge = measurement(tr("Mindestrand"), 0, 200)
        self.edge.valueChanged.connect(self._changed)
        row = QHBoxLayout()
        label = QLabel(tr("Mindestrand"))
        label.setBuddy(self.edge)
        row.addWidget(label)
        row.addWidget(self.edge)
        form.addLayout(row)
        form.addWidget(hint_label(tr(
            "Bleibt auf einem festen Bogen rundum frei, weil viele Drucker nicht bis zur "
            "Kante drucken.")))

    def _build_order_controls(self, form):
        self.src_combo = QComboBox()
        for label, order in ((tr("Alle Seiten der Reihe nach"), SEQUENCE),
                             (tr("Jede Seite wiederholt"), REPEAT),
                             (tr("Schneiden und Stapeln"), STACK)):
            self.src_combo.addItem(label, order)
        self.src_combo.setAccessibleName(tr("Reihenfolge der Quellseiten"))
        self.src_combo.currentIndexChanged.connect(self._changed)
        form.addWidget(self.src_combo)
        self._stack_hint = hint_label(tr(
            "Bogen in Reihenfolge lassen, schneiden und die Stapel zeilenweise von links "
            "nach rechts aufeinanderlegen, der erste oben."))
        form.addWidget(self._stack_hint)
        self.duplex = QCheckBox(tr("Beidseitig"))
        self.duplex.toggled.connect(self._changed)
        form.addWidget(self.duplex)
        self._duplex_hint = hint_label(tr(
            "Seite 1 und 2, 3 und 4 … sind Vorder- und Rückseite desselben Motivs."))
        form.addWidget(self._duplex_hint)

    # ── what is set ──────────────────────────────────────────────────────────

    def _changed(self, *_):
        """Another grid or order has other sheets: back to the first."""
        self._sheet_index = 0
        self._update_preview()

    def _update_preview(self):
        # Papierformat decides what the grid can do, and it reports here too.
        fixed = self._paper().fixed
        self._fixed_hint.setVisible(not fixed)
        self.fit.setEnabled(fixed)
        self.edge.setEnabled(fixed)
        self.fill.setEnabled(fixed and not self.fit.isChecked())
        for field in (self.cols, self.rows):
            field.setEnabled(not self._filling())
        if not self._filling():
            self._turned_hint.hide()
        self._stack_hint.setVisible(self.src_combo.currentData() == STACK)
        self._duplex_hint.setVisible(self.duplex.isChecked())
        self.grid.size_label.setText(f"{self.cols.value()} × {self.rows.value()}")
        self.order.size_label.setText(
            tr("Beidseitig") if self.duplex.isChecked() else tr("Einseitig"))
        super()._update_preview()

    def _filling(self):
        return self.fill.isEnabled() and self.fill.isChecked()

    def _settings(self):
        paper, order = self._paper(), self.src_combo.currentData()
        return NUpSettings(
            self.cols.value(), self.rows.value(),
            DUPLEX[order] if self.duplex.isChecked() else order, paper,
            self.edge.value() * MM_TO_PT if paper.fixed else 0,
            paper.fixed and self.fit.isChecked(), self._filling(), self._page_marks(),
            self._page_preparation())

    def _show_grid(self, settings):
        """The grid "So viele wie möglich" has found, in the fields it greys out."""
        for control, value in ((self.cols, settings.cols), (self.rows, settings.rows)):
            with QSignalBlocker(control):
                control.setValue(value)
        self._turned_hint.setVisible(settings.turned)
        self.grid.size_label.setText(f"{settings.cols} × {settings.rows}")

    def _reset_values(self):
        for option in (self.fill, self.fit, self.duplex):
            option.setChecked(False)
        for field in (self.cols, self.rows):
            field.setValue(2)
        self.edge.setValue(0)
        self.src_combo.setCurrentIndex(0)
        self._reset_sheet()
        self._changed()
        self.log.clear_log()

    # ── which sheet ──────────────────────────────────────────────────────────

    def _positions(self):
        model = AppState.get().page_model
        if model is None:
            return []
        if self.apply_all.isChecked() or not model.selected:
            return list(range(len(model.order)))
        return [i for i, uid in enumerate(model.order) if uid in model.selected]

    def _set_sheet_range(self, total, *, duplex=False):
        self._sheet_index = min(self._sheet_index, max(0, total - 1))
        with QSignalBlocker(self._page_bar):
            self._page_bar.setRange(0, max(0, total - 1))
            self._page_bar.setPageStep(1)
            self._page_bar.setValue(self._sheet_index)
        self._page_bar.setEnabled(total > 1)
        self._pane.set_page_total(total)
        if duplex:
            self._page_bar.setAccessibleName(tr("Blattseite"))
            self._page_status.setText(tr("Blatt {p0} / {p1} · {p2}").format(
                p0=self._sheet_index // 2 + 1 if total else 0, p1=(total + 1) // 2,
                p2=tr("Vorderseite") if self._sheet_index % 2 == 0 else tr("Rückseite")))
        else:
            self._page_bar.setAccessibleName(tr("Blatt"))
            self._page_status.setText(tr("Blatt {p0} / {p1}").format(
                p0=self._sheet_index + 1 if total else 0, p1=total))

    def _show_sheet(self, index):
        self._sheet_index = index
        self._pane.refresh()

    def _sheet_with(self, position):
        """The first sheet side with this page of the document, or None."""
        positions = self._positions()
        if position not in positions:
            return None
        settings = self._settings()
        return _nup_sheet_of(positions.index(position), len(positions), settings.cells,
                             settings.order)

    def _source_page_changed(self, page):
        sheet = self._sheet_with(page)
        if sheet is not None:
            self._sheet_index = sheet
            self._pane.refresh()

    def show_place(self, position, box=None):
        """Turn to the sheet with this page (for the search). With pages selected
        only those are arranged, and the sheet stays."""
        sheet = self._sheet_with(position)
        if sheet is not None:
            self._page_bar.setValue(sheet)
            self._pane.reveal_mark()

    def _on_sheet(self, positions, settings):
        """The document's pages on this sheet, None for an empty place."""
        return [positions[i] if i is not None else None for i in _nup_sheet_pages(
            len(positions), settings.cells, settings.order, self._sheet_index, settings.cols)]

    def shown_position(self):
        positions = self._positions()
        shown = self._on_sheet(positions, self._settings()) if positions else ()
        return min((page for page in shown if page is not None), default=0)

    # ── pictures ─────────────────────────────────────────────────────────────

    def _cancel_images(self):
        for task in self._tasks.values():
            task.cancel()
        self._tasks.clear()

    def _document_changed(self, *_):
        self._cancel_images()
        self._forget_all_boxes()
        self._around = None
        self._sheet_index = 0
        self.media.size_label.setText("—")
        self._set_sheet_range(0)
        self._pane.refresh()

    def _image_ready(self, *_):
        if not sip.isdeleted(self):
            self._pane.refresh()

    def _grid_image(self, source, size, async_load):
        # Fixed preview resolution per source so resizing and zooming the
        # sheet do not send a new render for every cell.
        pw, ph = size
        scale = min(800 / max(pw, ph), 2)
        wanted = max(1, int(scale * pw))
        image, sharp = cached_screen_page(*source, wanted)
        if sharp:
            task = self._tasks.pop(source, None)
            if task is not None:
                task.cancel()
            return image
        task = self._tasks.get(source)
        if task is not None and task.failed:
            # Not again on every paint; the next sheet or document retries.
            return image
        if task is None or not task._active:
            width = ph if is_quarter_turned(source[2]) else pw
            task = LeasedThumbTask(0, 0, *source, _thumb_render_width(int(width * scale)),
                                   self._signals if async_load else None)
            if async_load:
                self._tasks[source] = task
                _render_queue.submit(task, 0)
            else:
                task.run()
                image, _ = cached_screen_page(*source, wanted)
        return image

    def _apply_theme(self):
        super()._apply_theme()
        self._style_boxes()
        self._pane.refresh()

    def hideEvent(self, event):
        self._cancel_images()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._cancel_images()
        self._forget_all_boxes()
        super().closeEvent(event)

    # ── the sheet on show ────────────────────────────────────────────────────

    def _measure(self, positions, settings):
        """The size of the largest prepared page, also when it is on another
        sheet: it decides how the grid lies."""
        key = self._all_boxes_key, tuple(positions), settings.preparation
        if key != self._largest_key:
            problems = []
            sizes = {prepared_page(settings.preparation, self._all_boxes[page][0],
                                   self._all_boxes[page][1:], problems)[0] for page in positions}
            self._page_problems = tuple(LayoutProblem(text) for text in dict.fromkeys(
                problem.message for problem in problems))
            self._largest = tuple(max(size[axis] for size in sizes) for axis in (0, 1))
            self._largest_key = key
        return self._largest

    def _draw_preview(self, avail_w, avail_h, zoom, async_load):
        pdf_path = AppState.get().current_pdf
        positions = self._positions()
        if not pdf_path or not os.path.isfile(pdf_path) or not positions:
            self._sel_info.setText("")
            self._set_sheet_range(0)
            self._show_summary("")
            # A document whose file is gone is not the same as no document.
            return None, (tr("Keine PDF geöffnet") if not pdf_path else
                          tr("Keine Seiten ausgewählt.") if os.path.isfile(pdf_path) else
                          tr("Datei nicht mehr auffindbar"))
        count = len(positions)
        self._sel_info.setText(tr("1 Seite") if count == 1 else tr("{p0} Seiten").format(p0=count))
        sources = self._preview_sources()
        if self._boxes_of(sources, async_load) is None:
            return None, tr("rendert …")
        settings = self._settings()
        largest = self._measure(positions, settings)
        if settings.fill:
            settings = settings.filled(*largest)
            self._show_grid(settings)
        self._around = settings.grid_size(largest)
        self._sheet_fields_or_page(*self._around)
        problems = list(self._page_problems)
        layout = settings.layout(largest, problems)
        total = _nup_sheet_count(count, settings.cells, settings.order)
        self._set_sheet_range(total, duplex=settings.duplex)
        self._sync_media_pct(*layout.size, *self._around)
        self.media.set_size(*layout.size)
        if settings.duplex and self._sheet_index % 2:
            layout = layout.back()
        shown = self._on_sheet(positions, settings)
        # Drop queued work for cells that are no longer on the sheet.
        wanted = {_turned(sources[page], layout.turn) for page in shown if page is not None}
        for source in self._tasks.keys() - wanted:
            self._tasks.pop(source).cancel()
        pieces = []
        for page, slot in zip(shown, layout.slots):
            if page is not None:
                size, *declared = self._all_boxes[page]
                piece = settings.source_page(size, declared, tolerant=True)
                pieces.append((sources[page], size, slot, layout.place(piece, slot, problems)))
        self._problems = problems
        self._describe(settings, layout, shown, count, total)
        result, drawn = self._draw_sheet(
            self._pane.page_scale(self._fit(avail_w, avail_h, *layout.size), zoom),
            layout, pieces, async_load)
        info = f"{size_text(*layout.size)}  ·  "
        info += tr("{p0}×{p1} = {p2} Plätze").format(
            p0=settings.cols, p1=settings.rows, p2=settings.cells)
        return result, info if drawn else f"{info}  ·  {tr('rendert …')}"

    def _describe(self, settings, layout, shown, count, total):
        """What comes out, below the settings."""
        first = next((page for page in shown if page is not None), 0)
        size, press = self._show_first_page(self._all_boxes[first])
        width, height = layout.size
        # Proportional, so one side tells the scale of both.
        side = size[1] if layout.turn else size[0]
        x0, _, x1, _ = layout.page_rect(size[::-1] if layout.turn else size, layout.slots[0])
        scale = (x1 - x0) / side
        percent = round(100 * scale)
        self._scale_note.setVisible(percent != 100)
        self._scale_note.setText((tr("Die Seiten werden auf {p0} % vergrößert.") if percent > 100 else
                                  tr("Die Seiten werden auf {p0} % verkleinert.")).format(p0=percent))
        sheets = total // 2 if settings.duplex else total
        text = tr("{p0} auf {p1}, {p2}, {p3}.").format(
            p0=tr("1 Seite") if count == 1 else tr("{p0} Seiten").format(p0=count),
            p1=tr("1 Bogen") if sheets == 1 else tr("{p0} Bögen").format(p0=sheets),
            p2=tr("beidseitig") if settings.duplex else tr("einseitig"),
            p3=tr("1 Platz je Bogen") if settings.cells == 1 else
            tr("{p0} Plätze je Bogen").format(p0=settings.cells))
        trim = press.trim
        text += "\n" + tr("Fertig geschnitten: {p0}.").format(p0=size_text(
            (trim[2] - trim[0]) * scale, (trim[3] - trim[1]) * scale))
        if settings.duplex:
            text += "\n" + flip_edge(width, height)
        # Marks go where paper is free: around the grid or on the page itself.
        top, _, left, _ = layout.params[2:6]
        room = max(left, top, press.bleed[0], size[1] - press.bleed[3])
        self._show_summary(text, self._no_room_for_marks(room) if settings.marks else "")

    def _draw_sheet(self, scale, layout, pieces, async_load):
        """Returns the sheet, and whether every piece on it has its artwork."""
        width, height = layout.size
        self._pane.sheet_size_pt = width, height
        self._media_format.show_size(width, height)
        px_w, px_h = max(1, int(width * scale)), max(1, int(height * scale))
        result, painter = self._new_sheet(width, height, px_w, px_h)
        sheet = QRectF(0, 0, px_w, px_h)
        sx, sy = px_w / width, px_h / height
        drawn = True

        def screen(box):
            return _screen_rect(box, height, sx, sy)

        painter.setPen(QPen(QColor(_TV["border"]), 1, Qt.PenStyle.DotLine))
        for slot in layout.slots:
            painter.drawRect(screen(slot).adjusted(.5, .5, -.5, -.5))
        for source, size, slot, piece in pieces:
            # A piece on its side is drawn from a picture that was rendered so.
            shown, artwork = _turned(source, layout.turn), piece.artwork
            if layout.turn:
                artwork = _mat_mul(_mat_inv(turn_matrix(size, layout.turn)), artwork)
                size = size[::-1]
            image = self._grid_image(shown, size, async_load)
            if image is None:
                task = self._tasks.get(shown)
                drawn = drawn and task is not None and task.failed
                paint_page_number(painter, screen(piece.page or slot).toRect(), source[1])
            elif piece.clip is not None:
                self._pane.draw_artwork(
                    painter, shown, size,
                    artwork_passes(artwork, piece.clip, piece.ink), image, screen)
            boxes = self._piece_guides(piece.bleed, piece.trim)
            if not _same_box(piece.page, piece.bleed):
                # Added paper is white on white stock. Outline the page, so that
                # the space it makes between the pieces can be told.
                boxes = {"MediaBox": piece.page, "CropBox": piece.page, **boxes}
            paint_boxes(painter, sheet, width, height, boxes)
        # A full preview pixel stays legible at fit zoom. The PDF uses
        # the physical half-point stroke defined by the mark stream.
        painter.setPen(QPen(QColor(INK), max(1, .5 * sx)))
        for a, b, c, d in layout.marks([piece for *_, piece in pieces]):
            painter.drawLine(round(a * sx), round((height - b) * sy),
                             round(c * sx), round((height - d) * sy))
        painter.setPen(QPen(QColor(_TV["border"]), 1))
        painter.drawRect(0, 0, px_w - 1, px_h - 1)
        self._paint_problems(painter, screen)
        painter.end()
        return result, drawn

    def _run_action(self):
        src = self.require_pdf()
        pages = self._positions()
        if not pages:
            raise ValueError(tr("Keine Seiten ausgewählt."))
        settings = self._settings()
        out = self.save_pdf("N-Up PDF speichern als")
        if not out:
            raise ValueError(tr("Kein Ausgabepfad."))

        def done(result):
            path, summary = result
            self.log.log(summary)
            self.open_result(path, os.path.basename(path))

        self.run_async(lambda report: write_nup(src, out, pages, settings, report), done,
                       source_paths=(src,))
