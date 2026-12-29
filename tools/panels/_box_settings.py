"""
Papierformat, Beschnitt and Endformat: the three box sections of Layout.

Scale/Crop applies them to a page, the booklet to the opened sheet, two pages
side by side. Controls, meaning, geometry and drawing live here once, so that
the same setting does the same thing on both sides.
"""
from PyQt6 import sip
from PyQt6.QtCore import QPointF, QRect, QRectF, QSignalBlocker, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap, QRegion
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QHBoxLayout, QLabel,
                             QPushButton, QWidget)

from tools._base import make_separator
from tools.i18n import tr
from tools.jobs import submit
from tools.panels._crop_controls import BoxSection, Insets, measurement
from tools.panels._cropmarks import DEFAULT_TRIM_MARK_PATTERN
from tools.panels._press_boxes import (DEFAULT_TRIM_MM, PagePreparation, PressBoxes,
                                       artwork_passes, read_page_boxes, resolve_sheet)
from tools.panels._shared import MM_TO_PT, PaperFormatSelector, size_text
from tools.render.document_cache import _stat_key
from tools.source_lifetime import _lease_source_paths, _release_source_paths
from tools.theme import INK, PAPER, _TV
from tools.viewer.box_overlay import paint_boxes


# Room shown around the sheet for what does not fit on it, as a share of the
# sheet's longer side. A mistyped 2000 mm must not shrink the page to a dot.
_MAX_OVERHANG = .35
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


class BoxSettings:
    """Mixed into the two Layout panels, before BasePanel.

    A panel supplies `_current_preview_size()`: what the boxes are applied to,
    in points, or None until it is measured.
    """
    SHEET_LANDSCAPE = False     # whether Papierformat and Beschnitt start in Querformat

    def _init_boxes(self):
        self._pane = None       # the controls say what changed before it exists
        self._media_target = None
        self._crop_target = None
        self._bleed_override = False
        self._problems = []     # why the settings on show cannot be carried out
        self._all_boxes_key = self._all_boxes_pending = self._all_boxes_error = None
        self._all_boxes = []
        self._all_boxes_job = None

    def _build_boxes(self, layout, *more):
        """The three sections, then `more`; one of them is open at a time."""
        self.media = BoxSection(tr("Papierformat"), "MediaBox", tr("Blattgröße"))
        self.sheet = BoxSection(tr("Beschnitt"), "BleedBox")
        self.trim = BoxSection(tr("Endformat"), "TrimBox")
        self.sections = (self.media, self.sheet, self.trim)
        self._section_group = QButtonGroup(self)
        for section in (*self.sections, *more):
            self._section_group.addButton(section.button)
            if section is not self.media:
                layout.addWidget(make_separator())
            layout.addWidget(section)
        self.media.button.setChecked(True)
        self._build_sheet_controls()
        self._build_media_controls()
        self._build_trim_controls()
        self._widen_size_fields(self._crop_format, self._media_format, self._trim_format)
        self._reset = QPushButton(tr("Zurücksetzen"))
        self._reset.setObjectName("secondaryBtn")
        self._reset.clicked.connect(self._reset_values)

        self._crop_format.changed.connect(self._crop_format_changed)
        self._crop_format.dimensions_edited.connect(self._bleed_size_changed)
        self._crop_scale.currentIndexChanged.connect(self._update_preview)
        self._crop_edges.changed.connect(self._manual_margin_edited)
        self._media_format.changed.connect(self._media_changed)
        self._media_pct.valueChanged.connect(self._on_media_pct_edited)
        self._trim_format.changed.connect(self._trim_format_changed)
        self._trim_format.dimensions_edited.connect(self._trim_size_changed)
        self._press_marks.toggled.connect(self._update_preview)
        self._mark_pattern.currentIndexChanged.connect(self._update_preview)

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

    def _reset_boxes(self):
        self._media_target = None
        self._crop_target = None
        self._bleed_override = False
        for selector in (self._crop_format, self._media_format, self._trim_format):
            with QSignalBlocker(selector):
                selector.reset()
                selector.landscape.setChecked(selector.starts_landscape)
        with QSignalBlocker(self._media_pct):
            self._media_pct.setValue(100)
        with QSignalBlocker(self._crop_scale):
            self._crop_scale.setCurrentIndex(self._crop_scale.findData("fit"))
        self._crop_scale.setEnabled(False)
        with QSignalBlocker(self._mirror_bleed):
            self._mirror_bleed.setValue(0)
        self._crop_edges.link.setChecked(False)
        for field in self._crop_edges.fields:
            with QSignalBlocker(field):
                field.setValue(0)
        self._reset_bleed_size()
        self._reset_trim_size()
        self._press_marks.setChecked(False)
        self._mark_pattern.setCurrentIndex(self._mark_pattern.findData(DEFAULT_TRIM_MARK_PATTERN))
        self.media.button.setChecked(True)
        self._trim_format_changed()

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
            QFrame#nupDivider {{border:none;background:{t['border']};}}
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

    def _previews_bare_pages(self):
        return False

    def _show_trim_origin(self, bleed, trim):
        """Under "Wie in der Datei": whether the file states a finished size."""
        self._trim_hint.setText(
            tr("Die Datei nennt kein Endformat. Es gilt die ganze Seite.")
            if _same_box(bleed, trim) else tr("Dieses Endformat steht in der Datei."))

    def _build_sheet_controls(self):
        self._crop_format = PaperFormatSelector(
            before=[tr("Unverändert"), tr("Wie Blattgröße")], always_show_dimensions=True,
            landscape=self.SHEET_LANDSCAPE)
        self.sheet.form.addWidget(self._crop_format)
        self._bleed_size = (self._crop_format.width_mm, self._crop_format.height_mm)
        self._crop_scale = QComboBox()
        self._crop_scale.setAccessibleName(tr("Inhalt skalieren"))
        for label, key in (
            (tr("Proportional skalieren"), "fit"),
            (tr("Skalieren und beschneiden"), "cut"),
            (tr("Skalieren und strecken"), "stretch"),
        ):
            self._crop_scale.addItem(label, key)
        self._crop_scale.setToolTip(tr("Wie der Seiteninhalt in die gewählte BleedBox eingepasst wird."))
        self._crop_scale.setCurrentIndex(self._crop_scale.findData("fit"))
        self._crop_scale.setEnabled(False)
        scale_row = QWidget()
        scale = QHBoxLayout(scale_row)
        scale.setContentsMargins(0, 0, 0, 0)
        scale.addWidget(QLabel(tr("Inhalt skalieren")))
        scale.addWidget(self._crop_scale, 1)
        self.sheet.form.addWidget(scale_row)
        self.sheet.form.addWidget(make_separator())
        self._mirror_bleed = measurement(tr("Gespiegelter Beschnitt"), 0, 50)
        self._mirror_bleed.valueChanged.connect(self._update_preview)
        mirror = QHBoxLayout()
        label = QLabel(tr("Gespiegelter Beschnitt"))
        label.setBuddy(self._mirror_bleed)
        mirror.addWidget(label)
        mirror.addWidget(self._mirror_bleed)
        self.sheet.form.addLayout(mirror)
        self.sheet.form.addWidget(hint_label(tr(
            "Zusätzlich je Seite, außerhalb der Größe oben. Der Rand des Motivs "
            "wird nach außen gespiegelt, die Größe oben wird zum Endformat.")))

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

    def _build_trim_controls(self):
        self._trim_format = PaperFormatSelector(
            before=[tr("Wie in der Datei"), tr("Abstände zur BleedBox")],
            always_show_dimensions=True)
        self.trim.form.addWidget(self._trim_format)
        self._trim_size = (self._trim_format.width_mm, self._trim_format.height_mm)
        self._trim_hint = hint_label()
        self.trim.form.addWidget(self._trim_hint)
        self._press_marks = QCheckBox(tr("Schnittmarken hinzufügen"))
        self.trim.form.addWidget(self._press_marks)
        label = QLabel(tr("Schnittmarkenmuster"))
        self._mark_pattern = QComboBox()
        for caption, pattern, hint in (
            (tr("Eckmarken mit Schnitthilfen (1 mm)"), DEFAULT_TRIM_MARK_PATTERN,
             tr("Schnitthilfen liegen 1 mm außerhalb der TrimBox und können in den Anschnitt fallen.")),
            (tr("Eckmarken mit Passkreuzen"), "registration",
             tr("Passkreuze außerhalb der BleedBox helfen, Vorder- und Rückseite zu vergleichen.")),
            (tr("Schnittkontur für Lineal und Messer"), "outline",
             tr("Vier durchgehende Linien im Abfallstreifen. An der Innenkante der Linie schneiden.")),
        ):
            self._mark_pattern.addItem(caption, pattern)
            self._mark_pattern.setItemData(self._mark_pattern.count() - 1, hint,
                                           Qt.ItemDataRole.ToolTipRole)
        self._mark_pattern.setToolTip(self._mark_pattern.currentData(Qt.ItemDataRole.ToolTipRole))
        self._mark_pattern.currentIndexChanged.connect(
            lambda index: self._mark_pattern.setToolTip(
                self._mark_pattern.itemData(index, Qt.ItemDataRole.ToolTipRole)))
        label.setBuddy(self._mark_pattern)
        self.trim.form.addWidget(label)
        self.trim.form.addWidget(self._mark_pattern)

    def _set_bleed_fields_mm(self, width_mm, height_mm):
        for field, value in zip(self._bleed_size, (width_mm, height_mm)):
            with QSignalBlocker(field):
                field.setValue(value)

    def _reset_bleed_size(self):
        size = self._current_preview_size()
        if size is None:
            self._set_bleed_fields_mm(210, 297)
        else:
            self._set_bleed_fields_mm(size[0] / MM_TO_PT, size[1] / MM_TO_PT)

    def _sync_format_to_bleed_size(self):
        with QSignalBlocker(self._crop_format), QSignalBlocker(self._crop_format.landscape):
            self._crop_format.landscape.setChecked(self._crop_format.starts_landscape)
            self._crop_format.set_format(tr("Benutzerdefiniert (mm)"))
        self._crop_format_changed()

    def _crop_format_changed(self):
        """React to BleedBox format changes."""
        # A custom size entered from Unchanged still resizes around the
        # source BleedBox. Replacing it with a preset ends that override.
        self._bleed_override = self._bleed_override and self._crop_format.is_custom()
        special = self._crop_format.special()
        size = self._crop_format.target_size_pt()
        if special == tr("Wie Blattgröße"):
            # The sheet itself is the BleedBox area; the content scaling mode
            # decides how the page is fitted into it.
            self._crop_target = ("media", None)
        elif size is not None:
            self._crop_target = None if self._bleed_override else ("size", size)
        else:
            self._crop_target = None
        if size is not None:
            self._set_bleed_fields_mm(size[0] / MM_TO_PT, size[1] / MM_TO_PT)
        self._crop_scale.setEnabled(self._bleed_scales_content())
        self._update_preview()

    def _bleed_scales_content(self):
        return self._crop_target is not None or self._bleed_override

    def _bleed_size_changed(self, *_):
        if self._crop_target is None:
            self._bleed_override = True
        self._sync_format_to_bleed_size()

    def _crop_scale_mode(self):
        if not self._bleed_scales_content():
            return None
        return self._crop_scale.currentData()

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

    def _set_trim_fields_mm(self, width_mm, height_mm):
        for field, value in zip(self._trim_size, (width_mm, height_mm)):
            with QSignalBlocker(field):
                field.setValue(value)

    def _trim_size_changed(self):
        with QSignalBlocker(self._trim_format), QSignalBlocker(self._trim_format.landscape):
            self._trim_format.landscape.setChecked(False)
            self._trim_format.set_format(tr("Benutzerdefiniert (mm)"))
        self._trim_format_changed()

    def _trim_from_file(self):
        return self._trim_format.special() == tr("Wie in der Datei")

    def _trim_format_changed(self):
        size = self._trim_format.target_size_pt()
        self._trim_hint.setVisible(self._trim_from_file())
        if size is not None:
            self._set_trim_fields_mm(size[0] / MM_TO_PT, size[1] / MM_TO_PT)
        self._update_preview()

    def _reset_trim_size(self):
        size = self._current_preview_size() or (210 * MM_TO_PT, 297 * MM_TO_PT)
        self._set_trim_fields_mm(
            max(1, size[0] / MM_TO_PT - 2 * DEFAULT_TRIM_MM),
            max(1, size[1] / MM_TO_PT - 2 * DEFAULT_TRIM_MM))

    def _press_settings(self, *, include_marks=True):
        trim_size = self._trim_format.target_size_pt()
        pattern = (self._mark_pattern.currentData()
                   if include_marks and self._press_marks.isChecked() else None)
        bleed_size = (tuple(field.value() * MM_TO_PT for field in self._bleed_size)
                      if self._bleed_override else None)
        return PressBoxes(
            bleed=(0.0, 0.0, 0.0, 0.0),
            trim=((DEFAULT_TRIM_MM * MM_TO_PT,) * 4
                  if trim_size is None and not self._trim_from_file() else (0.0, 0.0, 0.0, 0.0)),
            placement="actual",
            offset=(0.0, 0.0),
            marks=pattern,
            trim_size=trim_size,
            trim_declared=self._trim_from_file(),
            crop_scale=self._crop_scale_mode(),
            bleed_size=bleed_size,
            mirror=self._mirror_bleed.value() * MM_TO_PT)

    def _page_preparation(self):
        return PagePreparation(
            tuple(mm * MM_TO_PT for mm in self._margins_mm()), self._media_target,
            self._crop_target, self._press_settings(include_marks=False))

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

    def _show_page_box_sizes(self, size, bleed, trim):
        self.media.set_size(*size)
        bw, bh = bleed[2] - bleed[0], bleed[3] - bleed[1]
        self.sheet.set_size(bw, bh)
        if not self._bleed_override:
            # The fields are the BleedBox setting; the header counts the
            # mirrored part too.
            added = 0 if self._previews_bare_pages() else 2 * self._mirror_bleed.value()
            self._set_bleed_fields_mm(bw / MM_TO_PT - added, bh / MM_TO_PT - added)
        self.trim.set_size(trim[2] - trim[0], trim[3] - trim[1])
        if self._trim_format.target_size_pt() is None:
            self._set_trim_fields_mm((trim[2] - trim[0]) / MM_TO_PT,
                                     (trim[3] - trim[1]) / MM_TO_PT)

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
