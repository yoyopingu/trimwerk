"""
Seitenzahlen — stamp page numbers onto the pages.
"""
import os
import tempfile
from contextlib import closing
from PyQt6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLineEdit, QSpinBox,
                             QComboBox, QGroupBox, QCheckBox)
from tools.app_state import AppState
from tools._base import BasePanel
from tools.i18n import tr
from tools import fonts
from tools.font_picker import FontPicker
from tools.page_numbering import number_label
from tools.text_stamp import stamp_labels
from tools.pagebox import (_display_matrix, _mat_inv, _visible_box,
                           _visible_size, _inherited_rotate, draw_over_page,
                           write_view_pages)
from tools.panels._shared import row
from tools.publish import replace_file


# ══════════════════════════════════════════════════════════════════════════════
# PAGE NUMBERS
# ══════════════════════════════════════════════════════════════════════════════
class PageNumbersPanel(BasePanel):
    TITLE         = "Seitenzahlen"
    ICON, INK     = "hash", "m"
    NEEDS_DOCUMENT = True
    SUBTITLE      = "Auf jede Seite stempeln"

    def __init__(self, parent=None):
        self._overlay_token = object()
        self._result_path = None
        super().__init__(parent)
        AppState.get().pdf_changed.connect(self._document_changed)
        token = self._overlay_token
        self.destroyed.connect(
            lambda *_: AppState.get().clear_preview_overlay(token))

    def _preview_settings(self):
        return {
            "kind": "page_numbers",
            "path": AppState.get().current_pdf,
            "position": self.pos.currentIndex(),
            "prefix": self.prefix.text(),
            "suffix": self.suffix.text(),
            "start": self.start_spin.value(),
            "skip": self.skip_spin.value(),
            "font_size": self.font_spin.value(),
            "margin": self.margin_spin.value(),
            "family": self.family.currentText(),
            "bold": self.bold.isChecked(),
            "italic": self.italic.isChecked(),
        }

    def _publish_preview(self):
        state = AppState.get()
        if (self.isVisible() and state.current_pdf
                and state.current_pdf != self._result_path):
            state.set_preview_overlay(self._overlay_token,
                                      self._preview_settings())
        else:
            state.clear_preview_overlay(self._overlay_token)

    def _settings_changed(self, *_):
        self._result_path = None
        self._publish_preview()

    def _document_changed(self, *_):
        self._publish_preview()

    def showEvent(self, event):
        super().showEvent(event)
        self._publish_preview()

    def hideEvent(self, event):
        AppState.get().clear_preview_overlay(self._overlay_token)
        super().hideEvent(event)

    def build_ui(self, layout):
        ob = QGroupBox(tr("Einstellungen")); ol = QVBoxLayout(ob)

        self.pos = QComboBox()
        self.pos.addItems([tr("Unten Mitte"), tr("Unten Links"), tr("Unten Rechts"),
                           tr("Oben Mitte"),  tr("Oben Links"),  tr("Oben Rechts")])
        ol.addLayout(row(tr("Position:"), self.pos))

        self.prefix = QLineEdit(); self.prefix.setPlaceholderText(tr("z.B. Seite "))
        ol.addLayout(row(tr("Präfix:"), self.prefix))

        self.suffix = QLineEdit(); self.suffix.setPlaceholderText(tr("z.B.  / {gesamt}"))
        ol.addLayout(row(tr("Suffix:"), self.suffix))

        self.start_spin = QSpinBox(); self.start_spin.setRange(0,9999); self.start_spin.setValue(1)
        ol.addLayout(row(tr("Startnummer:"), self.start_spin))

        self.skip_spin = QSpinBox(); self.skip_spin.setRange(0,999); self.skip_spin.setValue(0)
        ol.addLayout(row(tr("Erste N Seiten überspringen:"), self.skip_spin))

        self.family = FontPicker()
        self.family.setAccessibleName(tr("Schriftart"))
        self.family.addItems(fonts.families())
        self.family.setCurrentText(fonts.DEFAULT_FAMILY)
        ol.addLayout(row(tr("Schriftart:"), self.family))

        styles = QHBoxLayout()
        self.bold = QCheckBox(tr("Fett"))
        self.italic = QCheckBox(tr("Kursiv"))
        styles.addWidget(self.bold); styles.addWidget(self.italic); styles.addStretch()
        ol.addLayout(styles)

        self.font_spin = QSpinBox(); self.font_spin.setRange(5,48); self.font_spin.setValue(10)
        ol.addLayout(row(tr("Schriftgröße (pt):"), self.font_spin))

        self.margin_spin = QSpinBox(); self.margin_spin.setRange(5,100); self.margin_spin.setValue(20)
        ol.addLayout(row(tr("Abstand vom Rand (pt):"), self.margin_spin))

        layout.addWidget(ob)
        self.pos.currentIndexChanged.connect(self._settings_changed)
        self.family.currentIndexChanged.connect(self._family_changed)
        for box in (self.bold, self.italic):
            box.toggled.connect(self._settings_changed)
        for field in (self.prefix, self.suffix):
            field.textChanged.connect(self._settings_changed)
        for field in (self.start_spin, self.skip_spin,
                      self.font_spin, self.margin_spin):
            field.valueChanged.connect(self._settings_changed)

    def _family_changed(self, *_):
        # Offer only the styles this family really has; nothing is synthesised.
        faces, family = fonts.catalog()[0], self.family.currentText()
        for box, index in ((self.bold, 1), (self.italic, 2)):
            available = any(key[0] == family and key[index] for key in faces)
            box.setEnabled(available)
            if not available:
                box.setChecked(False)
        self._settings_changed()

    def _run_action(self):
        src = self.require_pdf()
        out = self.save_pdf("PDF mit Seitenzahlen speichern als")
        if not out:
            raise ValueError(tr("Kein Ausgabepfad."))
        settings = (self.skip_spin.value(), self.start_spin.value(),
                    self.font_spin.value(), self.margin_spin.value(),
                    self.pos.currentIndex(), self.prefix.text(), self.suffix.text(),
                    (self.family.currentText(), self.bold.isChecked(),
                     self.italic.isChecked()))

        def done(count):
            self._result_path = out
            self.open_result(out, tr("Mit Seitenzahlen"))
            self.log.log(tr('Seitenzahlen auf {p0} Seiten hinzugefügt').format(p0=count))

        self.run_async(lambda report: _number_pages(src, out, settings, report),
                       on_done=done, source_paths=(src,))


def _number_pages(src, out, settings, report):
    """Stamp the captured view in a worker and publish only a complete file."""
    from pypdf import PdfReader, PdfWriter

    skip, start, fs, margin, pos_idx, prefix, suffix, face = settings
    report.check()
    with PdfReader(src, strict=False) as reader:
        n = len(reader.pages)
    # PdfWriter's context manager writes its configured file but does not
    # close the writer; closing() also releases it on cancellation or failure.
    with closing(PdfWriter()) as writer:
        # Append preserves the document's form and stamps only the writer's copy.
        pages = write_view_pages(writer, [(src, i) for i in range(n)], check=report.check,
                                 document=(src, list(range(n))))
        stamped = []
        for i, page in enumerate(pages):
            report.check()
            label = number_label(i, n, skip, start, prefix, suffix)
            if label is not None:
                stamped.append((i, page, label))

        if stamped:
            family, bold, italic = face
            # One file for all labels, so they share one embedded font subset.
            with tempfile.TemporaryDirectory(prefix="trimwerk_numbers_") as work:
                overlay = os.path.join(work, "labels.pdf")
                stamp_labels(report,
                             [(*_visible_size(page), label) for _, page, label in stamped],
                             family=family, bold=bold, italic=italic, size=fs,
                             margin=margin, position=pos_idx, dest=overlay)
                with PdfReader(overlay) as labels:
                    for (i, page, _), stamp in zip(stamped, labels.pages):
                        report.check()
                        # Labels are placed in displayed CropBox coordinates,
                        # then mapped back: a MediaBox or unrotated coordinate
                        # puts them outside the view.
                        placed = _mat_inv(_display_matrix(
                            _visible_box(page), _inherited_rotate(page)))
                        draw_over_page(writer, page, stamp, placed)
                        report(tr("Seite {p0} / {p1}").format(p0=i + 1, p1=n))

        report.check()
        # A failed or cancelled write must not truncate an existing destination.
        with tempfile.TemporaryDirectory(prefix=".trimwerk-numbers-",
                                         dir=os.path.dirname(os.path.abspath(out))) as stage:
            candidate = os.path.join(stage, "result.pdf")
            with open(candidate, "wb") as f:
                writer.write(f)
            report.check()
            replace_file(candidate, out)
    return max(0, n - skip)
