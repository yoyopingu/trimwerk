"""
Broschüre / Ausschießen — imposition: lay the pages out on larger sheets, in
the order a folded booklet needs.

One job: saddle-stitch imposition. There was a MODUS box offering an "N-up
Raster (Spalten × Zeilen)" mode and a "2-up" mode as well, and both were the
N-Up Layout tool written a second time — without that tool's margins, gaps,
crop marks or preview. 2-up in particular is exactly a 2×1 grid with the pages
in reading order.

What is left is the thing N-Up cannot do: order the pages so the sheets fold
into a booklet. That is not a layout option, it is the whole tool, so there is
nothing to choose a mode between.

Papierformat, Beschnitt and Endformat are the sections of Scale/Crop
(`_box_settings.py`). Here they apply to the opened sheet, two pages side by side
(`_booklet.py`). Only what a fold needs is added: "Bindung".
"""
from PyQt6 import sip
from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPen
from PyQt6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel
from dataclasses import replace
from tools._base import BasePanel, make_label
from tools.app_state import AppState
from tools.controls import LayoutSwitch
from tools.i18n import tr
from tools.panels._booklet import Binding, Spread, write_booklet
from tools.panels._box_settings import BoxSettings, flip_edge, hint_label
from tools.panels._crop_controls import BoxSection, measurement
from tools.panels._shared import MM_TO_PT, PreviewPane, PreviewPageBar, size_text
from tools.leased_render import LeasedThumbTask
from tools.pagebox import is_quarter_turned, transform_rect
from tools.render.caches import cached_screen_page
from tools.render.placeholder import paint_page_number
from tools.render.queue import _ThumbSignals, _render_queue, _thumb_render_width
from tools.theme import _TV


# ══════════════════════════════════════════════════════════════════════════════
# IMPOSE
# ══════════════════════════════════════════════════════════════════════════════
class ImposePanel(BoxSettings, BasePanel):
    TITLE         = "Broschüre / Ausschießen"
    ICON, INK     = "book", "c"
    NEEDS_DOCUMENT = True
    SUBTITLE      = "Seiten für Hefte anordnen"
    RUN_LABEL     = "Broschüre erstellen …"
    SHEET_LANDSCAPE = True      # two upright pages side by side

    crop_requested = pyqtSignal()

    def __init__(self, parent=None):
        self._sheet_index = 0
        self._sides = []
        self._spread_key = self._spread = None
        self._init_boxes()
        self._finished = None       # opened size and how to turn the sheet over
        self._tasks = {}
        self._generation = 0
        self._signals = _ThumbSignals()
        self._signals.ready.connect(self._image_ready)
        super().__init__(parent)

    def _setup(self):
        right = self.setup_split_view()
        self.use_side_switch(LayoutSwitch(book=True))
        self._switch.crop.clicked.connect(self.crop_requested)
        self._summary = make_label("", dim=True)
        self._footer_rows.insertWidget(0, self._summary)
        self._build_problem_label()
        self._pane = PreviewPane(
            lambda w, h, z: self._render_preview(w, h, z, async_load=True),
            page_step=self._step_sheet, rulers=True,
            guide_page=lambda: ("booklet", self._sheet_index))
        self._preview = self._pane.label
        self._preview_info = self._pane.info
        self._sheet_bar = PreviewPageBar('Blattseite')
        self._sheet_bar.valueChanged.connect(self._show_sheet)
        self._sheet_status = QLabel()
        self._sheet_status.setObjectName('dimLabel')
        self._pane.add_navigation(self._sheet_bar, self._sheet_status)
        # The same column as on the other side. A booklet has no single page.
        single = self._pane.navigation.add_tool(
            "one", tr("Einzelne Seite zeigen"), line_before=True)
        single.setEnabled(False)
        sheet = self._pane.navigation.add_tool("grid", tr("Druckbogen zeigen"))
        sheet.setChecked(True)
        sheet.clicked.connect(lambda: sheet.setChecked(True))
        self._set_sheet_range()
        right.layout().addWidget(self._pane)
        self._apply_theme()
        AppState.get().pdf_changed.connect(self._document_changed)

    def _apply_theme(self):
        super()._apply_theme()
        self._style_boxes()
        self._pane.refresh()

    def _cancel_images(self):
        self._generation += 1
        for task in self._tasks.values():
            task.cancel()
        self._tasks.clear()

    def _document_changed(self, *_):
        self._cancel_images()
        self._forget_all_boxes()
        self._sides = []
        for section in self.sections:
            section.size_label.setText("—")
        self._sheet_index = 0
        self._set_sheet_range()
        self._pane.refresh()

    def _set_sheet_range(self):
        total = len(self._sides)
        self._sheet_index = min(self._sheet_index, max(0, total - 1))
        blocked = self._sheet_bar.blockSignals(True)
        self._sheet_bar.setRange(0, max(0, total - 1))
        self._sheet_bar.setPageStep(1)
        self._sheet_bar.setValue(self._sheet_index)
        self._sheet_bar.blockSignals(blocked)
        self._sheet_bar.setEnabled(total > 1)
        self._pane.set_page_total(total)
        self._sheet_status.setText(tr('Blatt {p0} / {p1} · {p2}').format(
            p0=self._sheet_index // 2 + 1 if total else 0, p1=total // 2,
            p2=tr('Vorderseite') if self._sheet_index % 2 == 0 else tr('Rückseite')))
        self._summary.setText(self._summary_text())

    def _summary_text(self):
        total = sum(page is not None for side in self._sides for page in side)
        if not total:
            return ""
        sheets = len(self._sides) // 2
        blank = sum(len(side) for side in self._sides) - total
        text = (tr("{p0} Seiten auf 1 Bogen, beidseitig.") if sheets == 1
                else tr("{p0} Seiten auf {p1} Bögen, beidseitig.")).format(p0=total, p1=sheets)
        if blank:
            text += " " + (tr("Eine Seite bleibt leer.") if blank == 1
                           else tr("{p0} Seiten bleiben leer.").format(p0=blank))
        sections = -(-sheets // (self._per_section() or sheets))
        if sections > 1:
            text += " " + tr("{p0} Lagen.").format(p0=sections)
        if self._finished is not None:
            width, height, edge = self._finished
            text += "\n" + tr("Fertiges Heft: {p0}.").format(p0=size_text(width / 2, height))
            text += "\n" + edge
        return text

    def _show_sheet(self, index):
        self._cancel_images()
        self._sheet_index = index
        self._set_sheet_range()
        self._pane.refresh()

    def show_place(self, position, box=None):
        """Turn to the sheet with this page (for the search)."""
        sides = self._sides or self._binding().sides(len(self._preview_sources()))
        sheet = next((number for number, side in enumerate(sides) if position in side), None)
        if sheet is not None:
            self._sheet_bar.setValue(sheet)
            self._pane.reveal_mark()

    def shown_position(self):
        side = self._sides[self._sheet_index] if self._sides else ()
        return min((page for page in side if page is not None), default=0)

    def _step_sheet(self, direction):
        self._sheet_bar.setValue(max(0, min(len(self._sides) - 1,
                                          self._sheet_index + direction)))

    def _preview_sources(self):
        # Resolve the model directly: a flattened snapshot loses the cache keys
        # of pages already rendered in the viewer and makes large jobs wait.
        state = AppState.get()
        model = state.page_model
        if model is not None:
            return tuple((*model.page_source(uid, state.current_pdf),
                          model.get_rotation(uid)) for uid in model.order)
        return ()

    def _image_ready(self, generation, _slot, _image):
        if generation != self._generation or sip.isdeleted(self):
            return
        self._pane.refresh()

    def _page_image(self, source, size, width):
        # Bound render sizes independently of zoom, and reuse both shared screen
        # caches. Only the two visible pages get work, at foreground priority so
        # switching away from the viewer cannot cancel these as old thumbnails.
        wanted = max(1, min(800, width))
        image, sharp = cached_screen_page(*source, wanted)
        if not sharp:
            base_width = wanted * size[1] / size[0] if is_quarter_turned(source[2]) else wanted
            render_width = _thumb_render_width(base_width, cap=1536)
            key = (*source, render_width)
            task = self._tasks.get(key)
            if task is None or not task._active:
                task = LeasedThumbTask(self._generation, 0, *source, render_width, self._signals)
                self._tasks[key] = task
                _render_queue.submit(task, 0)
        return image

    def _current_spread(self, async_load=True):
        """The opened sheet of this document, or None while it is measured."""
        sources = self._preview_sources()
        boxes = self._boxes_of(sources, async_load) if sources else None
        if not boxes:
            return None
        key = self._all_boxes_key, self._same_size.isChecked(), self._creep_fit.currentData()
        if key != self._spread_key:
            self._spread_key, self._spread = key, Spread(boxes, self._binding())
        return self._spread

    def _current_preview_size(self):
        try:
            spread = self._current_spread()
        except ValueError:
            return None
        return spread.size if spread is not None else None

    def _binding(self):
        return Binding(self._side.currentData(), self._per_section(),
                       self._same_size.isChecked(),
                       self._thickness.value() * MM_TO_PT if self._creep.isChecked() else 0,
                       self._creep_fit.currentData())

    def _per_section(self):
        return self._sections_of.currentData()

    def _press_settings(self, **options):
        return replace(super()._press_settings(**options), fold_marks=self._fold_marks.isChecked())

    def _booklet_preparation(self):
        return replace(self._page_preparation(), boxes=self._press_settings())

    def _render_preview(self, avail_w, avail_h, zoom, async_load=False):
        # Drawing finds out what is wrong, so the reason and the button follow it.
        self._problems = []
        try:
            return self._draw_preview(avail_w, avail_h, zoom, async_load)
        except ValueError as exc:
            for section in self.sections:
                section.size_label.setText("—")
            return None, str(exc)
        finally:
            self._show_problems()

    def _draw_preview(self, avail_w, avail_h, zoom, async_load):
        sources = self._preview_sources()
        if not AppState.get().current_pdf or not sources:
            self._sides, self._finished = [], None
            self._set_sheet_range()
            return None, tr('Keine PDF geöffnet')
        spread = self._current_spread(async_load)
        if spread is None:
            self._cancel_images()
            return None, tr('rendert …')
        binding = self._binding()
        self._sides = binding.sides(len(sources))
        self._sheet_index = min(self._sheet_index, len(self._sides) - 1)
        creep = binding.creep(self._sheet_index)
        self._sheet_fields_or_page(*spread.size)
        preparation = self._booklet_preparation()
        preparation = replace(preparation, boxes=replace(
            preparation.boxes, pulled=spread.pulled(creep),
            cut_marks=self._sheet_index == 0))
        if self._sheet_index % 2:
            preparation = preparation.back()
        problems = []
        (width, height), _, press = preparation.geometry(*spread.size, spread.declared, problems)
        self._problems = problems
        self._sync_media_pct(width, height, *spread.size)
        self._show_page_box_sizes((width, height), press.bleed, press.trim)
        self._show_trim_origin(*spread.declared)
        self._finished = (press.trim[2] - press.trim[0], press.trim[3] - press.trim[1],
                          flip_edge(width, height))
        self._set_sheet_range()
        self._pane.sheet_size_pt = width, height
        self._media_format.show_size(width, height)
        scale = self._pane.page_scale(self._fit(avail_w, avail_h, width, height), zoom)
        px_w, px_h = max(1, int(width * scale)), max(1, int(height * scale))
        side = self._sides[self._sheet_index]
        pending = []

        def artwork(painter, sheet_passes, screen):
            for half, page in enumerate(side):
                if page is None:
                    continue
                source, size = sources[page], self._all_boxes[page][0]
                passes = spread.passes(page, half, creep, sheet_passes)
                if not passes:
                    continue
                target = screen(transform_rect((0, 0, *size), passes[-1][0]))
                image = self._page_image(source, size, int(target.width()))
                if image is None:
                    paint_page_number(painter, target.toRect(), source[1])
                    pending.append(page)
                else:
                    self._pane.draw_artwork(painter, source, size, passes, image, screen)
            fold = screen(transform_rect((spread.size[0] / 2, 0, spread.size[0] / 2, 0),
                                         press.artwork)).x()
            painter.setPen(QPen(QColor(_TV['dim']), 1, Qt.PenStyle.DashLine))
            painter.drawLine(round(fold), 0, round(fold), px_h)

        result, _ = self._render_sheet(artwork, *spread.size, width, height, px_w, px_h,
                                       press, True)
        shown = [str(page + 1) for page in side if page is not None]
        info = (tr("Seiten {p0} und {p1}").format(p0=shown[0], p1=shown[1]) if len(shown) == 2
                else f"{tr('Seite')} {shown[0]}" if shown else tr("Leere Seite"))
        info += f'  ·  {size_text(width, height)}'
        if pending:
            info += '  ·  ' + tr('rendert …')
        return result, info

    def hideEvent(self, event):
        self._cancel_images()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._cancel_images()
        self._forget_all_boxes()
        super().closeEvent(event)

    def build_ui(self, layout):
        layout.setSpacing(3)
        self.binding = BoxSection(tr("Bindung"), "Fold", tr("Falz und Lagen"))
        self._build_boxes(layout, self.binding)
        form = self.binding.form
        self._side = QComboBox()
        self._side.addItem(tr("Links"), False)
        self._side.addItem(tr("Rechts"), True)
        self._sections_of = QComboBox()
        self._sections_of.addItem(tr("Alle Bögen ineinander"), None)
        for sheets in range(1, 9):
            self._sections_of.addItem(tr("1 Bogen je Lage") if sheets == 1 else
                                      tr("{p0} Bögen je Lage").format(p0=sheets), sheets)
        for text, box in ((tr("Gebunden"), self._side), (tr("Lagen"), self._sections_of)):
            row = QHBoxLayout()
            label = QLabel(text)
            label.setBuddy(box)
            row.addWidget(label)
            row.addWidget(box, 1)
            form.addLayout(row)
            box.currentIndexChanged.connect(self._binding_changed)
        form.addWidget(hint_label(tr(
            "Ineinander für geheftete Broschüren. Lagen sind für dicke Bücher: Jede wird "
            "für sich gefalzt, dann werden alle gebunden.")))
        self._same_size = QCheckBox(tr("Alle Seiten auf gleiche Größe bringen"))
        self._same_size.setChecked(True)
        self._same_size.setToolTip(tr("Vergrößert kleinere Seiten auf die größte im Dokument."))
        self._fold_marks = QCheckBox(tr("Falzmarken hinzufügen"))
        self._creep = QCheckBox(tr("Bundzuwachs ausgleichen"))
        for option in (self._same_size, self._fold_marks, self._creep):
            option.toggled.connect(self._binding_changed)
            form.addWidget(option)
        self._thickness = measurement(tr("Papierdicke"), 0.01, 2)
        self._thickness.setDecimals(2)
        self._thickness.setSingleStep(.01)
        self._thickness.setValue(.1)
        self._thickness.setEnabled(False)
        self._thickness.valueChanged.connect(self._binding_changed)
        self._creep.toggled.connect(self._thickness.setEnabled)
        row = QHBoxLayout()
        label = QLabel(tr("Papierdicke"))
        label.setBuddy(self._thickness)
        row.addWidget(label)
        row.addWidget(self._thickness)
        form.addLayout(row)
        self._creep_fit = QComboBox()
        for text, key in ((tr("Proportional skalieren"), "fit"),
                          (tr("Skalieren und beschneiden"), "cut"),
                          (tr("Skalieren und strecken"), "stretch")):
            self._creep_fit.addItem(text, key)
        self._creep_fit.setCurrentIndex(self._creep_fit.findData("stretch"))
        self._creep_fit.setEnabled(False)
        self._creep_fit.currentIndexChanged.connect(self._binding_changed)
        self._creep.toggled.connect(self._creep_fit.setEnabled)
        row = QHBoxLayout()
        label = QLabel(tr("Inhalt skalieren"))
        label.setBuddy(self._creep_fit)
        row.addWidget(label)
        row.addWidget(self._creep_fit, 1)
        form.addLayout(row)
        form.addWidget(hint_label(tr(
            "Innere Bögen stehen nach dem Falzen vor und werden schmaler geschnitten. "
            "Ihr Inhalt rückt deshalb zum Falz. 80 g/m² sind etwa 0,1 mm.")))
        self._binding_changed()

    def _binding_changed(self, *_):
        per = self._per_section()
        self.binding.size_label.setText(
            tr("Geheftet") if per is None else self._sections_of.currentText())
        self._cancel_images()
        self._update_preview()

    def _reset_values(self):
        for control, value in ((self._side, 0), (self._sections_of, 0)):
            with QSignalBlocker(control):
                control.setCurrentIndex(value)
        self._same_size.setChecked(True)
        self._fold_marks.setChecked(False)
        self._creep.setChecked(False)
        self._thickness.setValue(.1)
        self._creep_fit.setCurrentIndex(self._creep_fit.findData("stretch"))
        self._reset_boxes()
        self._binding_changed()
        self.log.clear_log()

    def _run_action(self):
        src = self.require_pdf()
        out = self.save_pdf(tr("Ausgeschossene PDF speichern als"))
        if not out: raise ValueError(tr("Kein Ausgabepfad."))
        # Capture widgets here; page-tree parsing and layout can take a long
        # time for large documents and belong to the owned worker job.
        preparation, binding = self._booklet_preparation(), self._binding()
        self.run_async(
            lambda report: write_booklet(src, out, preparation, binding, report),
            on_done=self._impose_done,
            busy_label="Ausschießen …",
            source_paths=(src,),
        )
        return None

    def _impose_done(self, result):
        out_path, summary = result
        self.log.log(summary)
        self.open_result(out_path, "Ausgeschossen")
