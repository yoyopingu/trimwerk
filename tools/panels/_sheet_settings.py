"""
Papierformat, and how a sheet is shown in Layout.

Scale/Crop has it for the page, N-Up and the booklet for the whole printed sheet.
Controls, meaning and drawing live here once. `ImposedSheet` adds what the two
sheet tools have in common: they take the pages as Scale/Crop leaves them.
"""
from PyQt6 import sip
from PyQt6.QtCore import QPointF, QRect, QRectF, QSignalBlocker, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap, QRegion
from PyQt6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QPushButton, QWidget

from tools._base import make_label, make_separator
from tools.app_state import AppState
from tools.i18n import tr
from tools.jobs import submit
from tools.panels._crop_controls import BoxSection, Insets, measurement
from tools.panels._press_boxes import (UNCHANGED, SheetPaper, artwork_passes, prepared_page,
                                       read_page_boxes, resolve_sheet)
from tools.panels._shared import MM_TO_PT, PaperFormatSelector, size_text
from tools.render.document_cache import _stat_key
from tools.source_lifetime import _lease_source_paths, _release_source_paths
from tools.theme import INK, PAPER, _TV
from tools.viewer.box_overlay import paint_boxes


# Room shown around the sheet for what does not fit on it, as a share of the
# sheet's longer side. A mistyped 2000 mm must not shrink the page to a dot.
_MAX_OVERHANG = .35
# The least paper beyond the bleed that corner marks can use.
MARK_ROOM_PT = .55 * MM_TO_PT
_PROBLEM_RED = (217, 32, 32)


def _screen_rect(box, height, sx, sy):
    """A box in points, from the sheet's bottom left, in sheet pixels."""
    x0, y0, x1, y1 = box
    return QRectF(x0 * sx, (height - y1) * sy, (x1 - x0) * sx, (y1 - y0) * sy)


def _same_box(a, b):
    return (a is not None and b is not None
            and all(abs(x - y) < .001 for x, y in zip(a, b)))


def flip_edge(width, height):
    """The edge to turn a sheet over when its back is mirrored left to right."""
    return tr("Beim Drucken über die lange Kante wenden.") if height >= width else tr(
        "Beim Drucken über die kurze Kante wenden.")


def hint_label(text=""):
    label = QLabel(text)
    label.setObjectName("dimLabel")
    label.setWordWrap(True)
    return label


class SheetSettings:
    """Mixed into the Layout panels, before BasePanel.

    A panel supplies `_current_preview_size()`: what the sheet lies around, in
    points, or None until it is measured.
    """
    SHEET_LANDSCAPE = False     # whether Papierformat starts in Querformat
    SHEET_NAME = "Ganzer Druckbogen"

    def _init_sheet(self):
        self._pane = None       # the controls say what changed before it exists
        self._media_target = None
        self._problems = []     # why the settings on show cannot be carried out
        self._all_boxes_key = self._all_boxes_pending = self._all_boxes_error = None
        self._all_boxes = []
        self._all_boxes_job = None

    def _build_sections(self, layout, *more):
        """Papierformat, then `more`; one of them is open at a time."""
        self.media = BoxSection(tr("Papierformat"), "MediaBox", tr(self.SHEET_NAME))
        self._section_group = QButtonGroup(self)
        for section in (self.media, *more):
            self._section_group.addButton(section.button)
            if section is not self.media:
                layout.addWidget(make_separator())
            layout.addWidget(section)
        self.media.button.setChecked(True)
        self._build_media_controls()
        self._widen_size_fields(self._media_format)
        self._reset = QPushButton(tr("Zurücksetzen"))
        self._reset.setObjectName("secondaryBtn")
        self._reset.clicked.connect(self._reset_values)
        self._crop_edges.changed.connect(self._manual_margin_edited)
        self._media_format.changed.connect(self._media_changed)
        self._media_pct.valueChanged.connect(self._on_media_pct_edited)

    def _reset_sheet(self):
        self._media_target = None
        with QSignalBlocker(self._media_format):
            self._media_format.reset()
            self._media_format.landscape.setChecked(self._media_format.starts_landscape)
        with QSignalBlocker(self._media_pct):
            self._media_pct.setValue(100)
        self._crop_edges.link.setChecked(False)
        for field in self._crop_edges.fields:
            with QSignalBlocker(field):
                field.setValue(0)
        self.media.button.setChecked(True)

    def _build_problem_label(self):
        # Beside the button it switches off, and outside the scrolling options.
        self._problem_label = QLabel()
        self._problem_label.setObjectName("layoutProblem")
        self._problem_label.setTextFormat(Qt.TextFormat.PlainText)
        self._problem_label.setWordWrap(True)
        self._problem_label.hide()
        self._footer_rows.insertWidget(1, self._problem_label)

    @staticmethod
    def _widen_size_fields(*selectors):
        for selector in selectors:
            # Leave room for four-digit stock sizes and the unit at 340 px.
            for field in (selector.width_mm, selector.height_mm):
                field.setFixedWidth(112)
                field.setKeyboardTracking(False)

    def build_action_row(self, row):
        row.addWidget(self._reset)
        super().build_action_row(row)

    def _busy_changed(self, busy):
        self._reset.setEnabled(not busy)

    def _style_boxes(self):
        t = _TV
        self._tool_left_w.setStyleSheet(self._tool_left_w.styleSheet() + f"""
            QWidget#boxSection {{background:transparent;border:none;}}
            QWidget#boxBody, QWidget#boxBody > QWidget, QPushButton#boxHeader QLabel {{
                background:transparent;
            }}
            QPushButton#boxHeader {{background:transparent;border:1px solid transparent;
                                    border-radius:6px;padding:0;}}
            QPushButton#boxHeader:hover {{background:{t['hover']};}}
            QPushButton#boxHeader:focus {{border:1px solid {t['acc']};}}
            QLabel#boxTitle {{font-weight:600;font-size:13px;}}
            QLabel#boxName {{font-size:11px;color:{t['dim']};}}
            QLabel#boxSize {{font-size:12px;color:{t['text']};}}
            QFrame#separator {{border:none;background:{t['line']};}}
            QWidget#boxBody QDoubleSpinBox, QWidget#boxBody QComboBox {{
                min-height:30px;background:{t['input_bg']};
            }}
            QWidget#boxBody QPushButton#secondaryBtn {{min-height:24px;padding:4px 8px;}}
            QWidget#boxBody QPushButton#secondaryBtn:checked {{
                background:{t['sel_bg']};border-color:{t['acc']};
            }}
        """)
        self._preview.setStyleSheet(f"background:{t['card_bg']};")

    def _boxes_of(self, sources, async_load):
        """(size, bleed, trim) of every page in `sources`, or None while they
        are being read. Raises ValueError with the reason if they cannot be."""
        sources = tuple(sources)
        key = sources, tuple((path, _stat_key(path)) for path in sorted({s[0] for s in sources}))
        if key == self._all_boxes_key:
            return self._all_boxes
        if not async_load:
            self._all_boxes = read_page_boxes(sources)
            self._all_boxes_key = key
            return self._all_boxes
        if self._all_boxes_error is not None and self._all_boxes_error[0] == key:
            raise ValueError(tr("Vorschau: {p0}").format(p0=self._all_boxes_error[1]))
        self._request_all_boxes(sources, key)
        return None

    def _request_all_boxes(self, sources, key):
        if self._all_boxes_pending == key:
            return
        if self._all_boxes_job is not None:
            self._all_boxes_job.cancel()
        self._all_boxes_pending = key
        self._all_boxes_error = None

        def ready(boxes):
            if sip.isdeleted(self) or self._all_boxes_pending != key:
                return
            self._all_boxes_pending = None
            self._all_boxes_key, self._all_boxes = key, boxes
            self._pane.refresh()

        def failed(error):
            if sip.isdeleted(self) or self._all_boxes_pending != key:
                return
            self._all_boxes_pending = None
            self._all_boxes_error = (key, str(error))
            self._pane.refresh()

        leases = ((), ())
        try:
            leases = _lease_source_paths(path for path, _, _ in sources)
            self._all_boxes_job = submit(
                lambda _job: read_page_boxes(sources), owner=self,
                name="layout-page-boxes", on_done=ready, on_error=failed,
                on_cleanup=lambda: _release_source_paths(leases))
        except Exception as exc:
            _release_source_paths(leases)
            failed(exc)

    def _forget_all_boxes(self):
        if self._all_boxes_job is not None:
            self._all_boxes_job.cancel()
        self._all_boxes_key = self._all_boxes_pending = self._all_boxes_error = None
        self._all_boxes = []

    def _update_preview(self):
        # Bridge for the controls; the pane owns the actual render flow and calls
        # back into _render_preview().
        if self._pane is not None:
            self._pane.refresh()

    def _build_media_controls(self):
        self._media_format = PaperFormatSelector(before=[tr("Wie Vorlage")],
                                                 landscape=self.SHEET_LANDSCAPE)
        self.media.form.addWidget(self._media_format)
        self._media_pct = measurement(tr("Skalierung"), 5, 400)
        self._media_pct.setDecimals(1)
        self._media_pct.setSuffix(" %")
        self._media_pct.setValue(100)
        self._media_pct.setSingleStep(5)
        self._media_pct.setFixedWidth(106)
        self._media_row = QWidget()
        row = QHBoxLayout(self._media_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel(tr("Skalierung")))
        row.addWidget(self._media_pct)
        self.media.form.addWidget(self._media_row)
        self._media_pct.setToolTip(tr("Skaliert die Blattgröße relativ zur Ausgangsseite."))
        self._crop_edges = Insets(tr("Ränder"), signed=True)
        self.cl2, self.ct, self.cr, self.cb2 = self._crop_edges.fields
        self.sync_cb = self._crop_edges.link
        self.media.form.addWidget(self._crop_edges)
        self._crop_hint = QLabel(tr("+ erweitert das Papier, − schneidet ab."))
        self._crop_hint.setObjectName("dimLabel")
        self._crop_hint.setWordWrap(True)
        self.media.form.addWidget(self._crop_hint)

    def _show_media_margins(self, edges):
        if self.sync_cb.isChecked() and max(edges) - min(edges) >= .005 * MM_TO_PT:
            # A preset can give each axis a different margin. Show both
            # before the operator uses them as the starting point for a cut.
            with QSignalBlocker(self.sync_cb):
                self.sync_cb.setChecked(False)
        for field, pts in zip((self.ct, self.cb2, self.cl2, self.cr), edges):
            mm = 0 - pts / MM_TO_PT     # see _margins_mm; 0 - x never shows "-0"
            with QSignalBlocker(field):
                field.setMinimum(min(field.minimum(), mm))
                field.setMaximum(max(field.maximum(), mm))
                field.setValue(mm)
        self._crop_edges.sync_fields()

    def _can_run(self):
        return not self._problems

    def _show_problems(self):
        # The same reason can apply to every piece on an N-Up sheet.
        text = "\n".join(dict.fromkeys(problem.message for problem in self._problems))
        self._problem_label.setText(f"⚠  {text}" if text else "")
        self._problem_label.setVisible(bool(text))
        if not getattr(self, "_async_running", False):
            self.run_btn.setEnabled(self._can_run())

    def _overhang(self, width, height):
        """Room (left, top, right, bottom) in points for problems off the sheet."""
        areas = [area for problem in self._problems for area in problem.areas]
        if not areas:
            return 0, 0, 0, 0
        beyond = (-min(area[0] for area in areas), max(area[3] for area in areas) - height,
                  max(area[2] for area in areas) - width, -min(area[1] for area in areas))
        limit = _MAX_OVERHANG * max(width, height)
        # A little air, or the outline would lie on the edge of the picture.
        return tuple(min(edge * 1.1, limit) if edge > .01 else 0 for edge in beyond)

    def _new_sheet(self, width, height, px_w, px_h):
        """A pixmap for the sheet and what hangs over it, and its painter."""
        left, top, right, bottom = self._overhang(width, height)
        sx, sy = px_w / width, px_h / height
        area = self._pane.begin_sheet(px_w, px_h, (
            round(left * sx), round(top * sy), round(right * sx), round(bottom * sy)))
        result = QPixmap(area.size())
        result.fill(QColor(_TV["card_bg"]))
        painter = QPainter(result)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(-area.x(), -area.y())
        painter.fillRect(0, 0, px_w, px_h, QColor(PAPER))
        return result, painter

    def _paint_problems(self, painter, screen):
        """Mark what is wrong in red, over the page it is wrong with."""
        # Regions rather than a QPainterPath: the marked frames of nested boxes
        # share their edges, and QPainterPath.simplified() then loses some of
        # them and fills the page between the others.
        everything, outlines = QRegion(), QRegion()
        for problem in self._problems:
            region = QRegion()
            for area in problem.areas:
                rect = screen(area)
                x, y = round(rect.left()), round(rect.top())
                region += QRect(x, y, max(1, round(rect.right()) - x),
                                max(1, round(rect.bottom()) - y))
            # What is left after moving the shape inwards from every corner.
            inner = region
            for dx, dy in ((-2, -2), (-2, 2), (2, -2), (2, 2)):
                inner = inner & region.translated(dx, dy)
            everything += region
            outlines += region - inner
        if everything.isEmpty():
            return
        painter.save()
        bounds = everything.boundingRect()
        painter.setClipRegion(everything)       # each spot once, however many overlap
        painter.fillRect(bounds, QColor(*_PROBLEM_RED, 70))
        painter.fillRect(bounds, QBrush(QColor(*_PROBLEM_RED, 170), Qt.BrushStyle.BDiagPattern))
        painter.setClipRegion(outlines)
        painter.fillRect(bounds, QColor(*_PROBLEM_RED))
        painter.restore()

    def _media_changed(self):
        """React to MediaBox format / custom-size / orientation changes."""
        size = self._media_format.target_size_pt()
        self._media_target = ("size", size) if size is not None else None
        if size is None:
            for field in self._crop_edges.fields:
                with QSignalBlocker(field):
                    field.setValue(0)
            self._crop_edges.sync_fields()
        else:
            source = self._current_preview_size()
            if source is not None:
                self._sync_media_fields(*source)
        self._update_preview()

    def _sync_media_fields(self, pw, ph):
        margins = tuple(mm * MM_TO_PT for mm in self._margins_mm())
        width, height, edges = resolve_sheet(pw, ph, margins, self._media_target)
        self._sync_media_pct(width, height, pw, ph)
        if self._media_target is not None:
            self._show_media_margins(edges)
        return width, height, edges

    def _on_media_pct_edited(self, val):
        """Scale the MediaBox relative to the source page by a percentage.

        The width/height fields and standard-format choice are the same
        instruction in other units; the percentage readout tracks any of them.
        """
        self._media_target = ("percent", val / 100.0)
        with QSignalBlocker(self._media_format.landscape):
            self._media_format.landscape.setChecked(self._media_format.starts_landscape)
        size = self._current_preview_size()
        if size is not None:
            self._sync_media_fields(*size)
        self._update_preview()

    def _show_media_mm(self, width_pt, height_pt):
        """Reflect a percentage-driven MediaBox in the selector's mm fields."""
        fmt = self._media_format
        controls = [fmt.combo, fmt.width_mm, fmt.height_mm]
        blocked = [control.blockSignals(True) for control in controls]
        try:
            custom = fmt.combo.findText(tr("Benutzerdefiniert (mm)"))
            if custom >= 0:
                fmt.combo.setCurrentIndex(custom)
            # First, because it brings back the size that was typed in last.
            fmt._sync_custom_row()
            fmt.width_mm.setValue(width_pt / MM_TO_PT)
            fmt.height_mm.setValue(height_pt / MM_TO_PT)
        finally:
            for control, was_blocked in zip(controls, blocked):
                control.blockSignals(was_blocked)

    def _sync_media_pct(self, media_w, media_h, pw, ph):
        """Keep the scale readout true for mm/standard-size MediaBox changes."""
        if pw <= 0 or ph <= 0:
            return
        pct = 100.0 * ((media_w * media_h) / (pw * ph)) ** 0.5
        blocked = self._media_pct.blockSignals(True)
        self._media_pct.setValue(pct)
        self._media_pct.blockSignals(blocked)
        if self._media_target is not None and self._media_target[0] == "percent":
            self._show_media_mm(media_w, media_h)

    def _margins_mm(self):
        """(top, bottom, left, right) as the geometry takes them: what is cut off.

        The fields count the other way. Raising a value makes the sheet larger,
        like every other size in Layout.
        """
        return tuple(0 - field.value() for field in (self.ct, self.cb2, self.cl2, self.cr))

    def _manual_margin_edited(self, *_):
        if self._media_target is not None:
            self._media_target = None
            with QSignalBlocker(self._media_format):
                self._media_format.reset()
        self._update_preview()

    def _sheet_fields_or_page(self, pw, ph):
        """_sync_media_fields, or the uncut page when the Ränder leave nothing."""
        try:
            return self._sync_media_fields(pw, ph)
        except ValueError:
            return pw, ph, (0, 0, 0, 0)

    def _fit(self, avail_w, avail_h, width, height):
        """The scale that shows the sheet and whatever hangs over it."""
        left, top, right, bottom = self._overhang(width, height)
        return min(avail_w / (width + left + right), avail_h / (height + top + bottom))

    @staticmethod
    def _piece_guides(bleed, trim):
        # The same guide policy applies to pending pages and imposed pieces.
        boxes = ({"TrimBox": trim} if trim is not None and not _same_box(trim, bleed)
                 else {})
        if bleed is not None:
            boxes["BleedBox"] = bleed
        return boxes

    def _render_sheet(self, artwork, pw, ph, width, height, px_w, px_h, press,
                       sharp, *, guides=True):
        """The sheet with its boxes and marks. `artwork(painter, passes, screen)`
        draws what lies on it."""
        media = (0.0, 0.0, width, height)
        bleed, trim = press.bleed, press.trim
        result, painter = self._new_sheet(width, height, px_w, px_h)
        sx, sy = px_w / width, px_h / height

        def screen(box):
            return _screen_rect(box, height, sx, sy)

        artwork(painter, artwork_passes(press.artwork, bleed, press.ink), screen)
        if not guides:
            painter.end()
            return result, tr('rendert …')
        painter.setPen(QPen(QColor(INK), max(1.0, 0.5 * sx)))
        for x0, y0, x1, y1 in press.marks:
            painter.drawLine(QPointF(x0 * sx, (height - y0) * sy),
                             QPointF(x1 * sx, (height - y1) * sy))
        boxes = {"MediaBox": media, "CropBox": media,
                 "BleedBox": bleed, "TrimBox": trim}
        # A TrimBox equal to the BleedBox is the same line; painting the green
        # TrimBox on top hid the BleedBox colour that matches its settings.
        painted = {"MediaBox": media, "CropBox": media, **self._piece_guides(bleed, trim)}
        if _same_box(media, bleed) and _same_box(bleed, trim):
            painter.setPen(QPen(QColor(_TV['acc']), 2))
            painter.drawRect(screen(media).adjusted(1, 1, -1, -1))
            info = size_text(width, height)
            if abs(width - pw) > .01 or abs(height - ph) > .01:
                info = f"{size_text(pw, ph)}  →  {info}"
        else:
            info = "  ·  ".join(
                f"{name} {size_text(box[2] - box[0], box[3] - box[1])}"
                for name, box in boxes.items())
        paint_boxes(painter, screen(media), width, height, painted)
        self._paint_problems(painter, screen)
        painter.end()
        return result, info if sharp else f"{info}  ·  {tr('rendert …')}"


class ImposedSheet(SheetSettings):
    """A sheet that carries the pages as they are set in Scale/Crop, without that
    tool having to run. N-Up and the booklet take nothing from each other."""
    page_tool = None        # Scale/Crop; without it the pages stay as they are

    def use_page_tool(self, panel):
        self.page_tool = panel

    def _init_sheet(self):
        super()._init_sheet()
        self._around = None     # what Papierformat lies around, in points

    def _build_summary(self):
        self._summary = make_label("", dim=True)
        self._footer_rows.insertWidget(0, self._summary)
        self._build_problem_label()
        # What is worth knowing before printing but is no reason to refuse.
        self._warning = QLabel()
        self._warning.setObjectName("scaleNote")
        self._warning.setWordWrap(True)
        self._warning.hide()
        self._footer_rows.insertWidget(1, self._warning)
        self._reset.setToolTip(tr("Setzt nur diesen Druckbogen zurück, nicht die einzelne Seite"))

    def _show_summary(self, text, warning=""):
        self._summary.setText(text)
        self._summary.setVisible(not self._problems)
        self._warning.setText(warning)
        self._warning.setVisible(bool(warning) and not self._problems)

    @staticmethod
    def _no_room_for_marks(room):
        return tr("Kein Platz für Schnittmarken: Ränder oder einen größeren Bogen "
                  "wählen.") if room < MARK_ROOM_PT else ""

    def _current_preview_size(self):
        return self._around

    def _page_preparation(self):
        return self.page_tool.page_preparation() if self.page_tool is not None else UNCHANGED

    def _page_marks(self):
        return self.page_tool.page_marks() if self.page_tool is not None else None

    def _paper(self):
        return SheetPaper(tuple(mm * MM_TO_PT for mm in self._margins_mm()), self._media_target)

    def _preview_sources(self):
        # Resolve the model directly: a flattened snapshot loses the cache keys
        # of pages already rendered in the viewer and makes large jobs wait.
        state = AppState.get()
        model = state.page_model
        if model is None:
            return ()
        return tuple((*model.page_source(uid, state.current_pdf), model.get_rotation(uid))
                     for uid in model.order)

    def _show_first_page(self, boxes):
        """The page the sheet starts with, as it comes from Scale/Crop."""
        preparation = self._page_preparation()
        size, press = prepared_page(preparation, boxes[0], boxes[1:], [])
        self._switch.show_page(size_text(*size), preparation.changes_page)
        return size, press

    def _render_preview(self, avail_w, avail_h, zoom, async_load=False):
        # Drawing finds out what is wrong, so the reason and the button follow it.
        self._problems = []
        try:
            return self._draw_preview(avail_w, avail_h, zoom, async_load)
        except ValueError as exc:
            self.media.size_label.setText("—")
            return None, str(exc)
        finally:
            self._show_problems()
