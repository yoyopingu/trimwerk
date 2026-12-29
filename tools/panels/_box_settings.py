"""
Beschnitt and Endformat, and with Papierformat the three boxes of a page.

Only Scale/Crop has them. N-Up and the booklet take over the finished page.
"""
from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QWidget

from tools._base import make_separator
from tools.i18n import tr
from tools.panels._crop_controls import BoxSection, measurement
from tools.panels._cropmarks import DEFAULT_TRIM_MARK_PATTERN
from tools.panels._press_boxes import DEFAULT_TRIM_MM, PagePreparation, PressBoxes
from tools.panels._shared import MM_TO_PT, PaperFormatSelector
from tools.panels._sheet_settings import SheetSettings, _same_box, hint_label


class BoxSettings(SheetSettings):
    SHEET_NAME = "Blattgröße"

    def _init_boxes(self):
        self._init_sheet()
        self._crop_target = None
        self._bleed_override = False

    def _build_boxes(self, layout):
        self.sheet = BoxSection(tr("Beschnitt"), "BleedBox")
        self.trim = BoxSection(tr("Endformat"), "TrimBox")
        self._build_sections(layout, self.sheet, self.trim)
        self.sections = (self.media, self.sheet, self.trim)
        self._build_sheet_controls()
        self._build_trim_controls()
        self._widen_size_fields(self._crop_format, self._trim_format)
        self._crop_format.changed.connect(self._crop_format_changed)
        self._crop_format.dimensions_edited.connect(self._bleed_size_changed)
        self._crop_scale.currentIndexChanged.connect(self._update_preview)
        self._trim_format.changed.connect(self._trim_format_changed)
        self._trim_format.dimensions_edited.connect(self._trim_size_changed)
        self._press_marks.toggled.connect(self._marks_hint.setVisible)
        self._press_marks.toggled.connect(self._update_preview)
        self._mark_pattern.currentIndexChanged.connect(self._update_preview)

    def _reset_boxes(self):
        self._crop_target = None
        self._bleed_override = False
        self._reset_sheet()
        for selector in (self._crop_format, self._trim_format):
            with QSignalBlocker(selector):
                selector.reset()
                selector.landscape.setChecked(False)
        with QSignalBlocker(self._crop_scale):
            self._crop_scale.setCurrentIndex(self._crop_scale.findData("fit"))
        self._crop_scale.setEnabled(False)
        with QSignalBlocker(self._mirror_bleed):
            self._mirror_bleed.setValue(0)
        self._reset_bleed_size()
        self._reset_trim_size()
        self._press_marks.setChecked(False)
        self._mark_pattern.setCurrentIndex(self._mark_pattern.findData(DEFAULT_TRIM_MARK_PATTERN))
        self._trim_format_changed()

    def page_marks(self):
        """The pattern of the cut marks, or None without any."""
        return self._mark_pattern.currentData() if self._press_marks.isChecked() else None

    def _show_trim_origin(self, bleed, trim):
        """Under "Wie in der Datei": whether the file states a finished size."""
        self._trim_hint.setText(
            tr("Die Datei nennt kein Endformat. Es gilt die ganze Seite.")
            if _same_box(bleed, trim) else tr("Dieses Endformat steht in der Datei."))

    def _build_sheet_controls(self):
        self._crop_format = PaperFormatSelector(
            before=[tr("Unverändert"), tr("Wie Blattgröße")], always_show_dimensions=True)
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

    def _build_trim_controls(self):
        self._trim_format = PaperFormatSelector(
            before=[tr("Abstände zur BleedBox"), tr("Wie in der Datei")],
            always_show_dimensions=True)
        self.trim.form.addWidget(self._trim_format)
        self._trim_size = (self._trim_format.width_mm, self._trim_format.height_mm)
        self._trim_hint = hint_label()
        self.trim.form.addWidget(self._trim_hint)
        self._press_marks = QCheckBox(tr("Schnittmarken hinzufügen"))
        self.trim.form.addWidget(self._press_marks)
        self._marks_hint = hint_label(tr(
            "In N-Up und Broschüre stehen die Marken auf dem Druckbogen. Hier braucht "
            "die Seite selbst Platz dafür."))
        self._marks_hint.hide()
        self.trim.form.addWidget(self._marks_hint)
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
        pattern = self.page_marks() if include_marks else None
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

    def page_preparation(self):
        """What becomes of every page. N-Up and the booklet put their marks on
        their own sheet, so the page needs no room for any."""
        return PagePreparation(
            tuple(mm * MM_TO_PT for mm in self._margins_mm()), self._media_target,
            self._crop_target, self._press_settings(include_marks=False))

    def _show_page_box_sizes(self, size, bleed, trim):
        self.media.set_size(*size)
        bw, bh = bleed[2] - bleed[0], bleed[3] - bleed[1]
        self.sheet.set_size(bw, bh)
        if not self._bleed_override:
            # The fields are the BleedBox setting; the header counts the
            # mirrored part too.
            added = 2 * self._mirror_bleed.value()
            self._set_bleed_fields_mm(bw / MM_TO_PT - added, bh / MM_TO_PT - added)
        self.trim.set_size(trim[2] - trim[0], trim[3] - trim[1])
        if self._trim_format.target_size_pt() is None:
            self._set_trim_fields_mm((trim[2] - trim[0]) / MM_TO_PT,
                                     (trim[3] - trim[1]) / MM_TO_PT)
