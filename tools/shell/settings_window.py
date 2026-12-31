"""
The settings: one window, its sections at the left.

Nothing changes before Speichern, which writes every section at once and stays
grey until there is something to write. The exception is an ICC profile: it is a
file that gets installed, not a choice, and works from then on.
"""
import os

from PyQt6.QtCore import QEvent, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QAbstractButton, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton, QScrollArea,
    QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

import tools.paper as paper
from tools.app_state import AppState
from tools.ask import ask
from tools.controls import IconButton
from tools.i18n import saved_language, set_language, tr
from tools.icons import icon
from tools.panels._icc import (
    CMYK_PROFILES, icc_colour_space, install_profile, profile_by_key, profile_description,
    resolve_icc,
)
from tools.panels._prepress import standard_of
from tools.render.queue import apply_performance_settings
from tools.scrollbar import use_slim_scrollbars
from tools.shell.settings import (
    AppSettings, DISPLAY_CHOICES, DISPLAY_DEFAULTS, _full_page_cache_bytes, _ram_percent_to_gb, _thumb_cache_bytes,
)
from tools.shell.style import apply_theme_globally
from tools.system import WINDOWS
from tools.theme import _TV, tokens


class _ThemeChoice(QAbstractButton):
    """A small picture of the window says more than the name of the theme."""

    def __init__(self, theme, label):
        super().__init__()
        self._colours = tokens(theme)
        self.setText(label)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(188, 146)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        picture = QRectF(6, 6, 176, 106)
        c = {name: QColor(value) for name, value in self._colours.items()
             if isinstance(value, str)}
        outline = QPainterPath()
        outline.addRoundedRect(picture, 8, 8)
        p.save()
        p.setClipPath(outline)
        p.fillRect(picture, c["frame"])
        p.fillRect(QRectF(16, 12, 52, 12), c["panel"])
        p.fillRect(QRectF(6, 24, 176, 88), c["panel"])
        p.fillRect(QRectF(56, 38, 126, 74), c["canvas"])
        p.fillRect(QRectF(150, 28, 26, 6), c["acc"])
        for y in (48, 60, 72):
            p.fillRect(QRectF(14, y, 8, 3), c["acc"])
            p.fillRect(QRectF(27, y, 20, 3), c["low"])
        p.fillRect(QRectF(96, 46, 46, 66), QColor("white"))
        p.fillRect(QRectF(96, 46, 46, 36), QColor("#ef6b4a"))
        p.fillRect(QRectF(96, 82, 46, 30), QColor("#1f4b3a"))
        p.restore()
        p.setPen(QPen(QColor(_TV["edge"]), 1))
        p.drawPath(outline)
        if self.isChecked():
            p.setPen(QPen(QColor(_TV["acc"]), 2))
            p.drawRoundedRect(picture.adjusted(-4, -4, 4, 4), 11, 11)
        font = p.font()
        font.setBold(self.isChecked())
        font.setUnderline(self.hasFocus())
        p.setFont(font)
        p.setPen(QColor(_TV["text"]))
        p.drawText(QRectF(0, 120, self.width(), 24), Qt.AlignmentFlag.AlignCenter, self.text())


def _hint(text=""):
    label = QLabel(text)
    label.setObjectName("dimLabel")
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _with_note(button, note):
    """A tick box or choice with a line of explanation under its name."""
    box = QVBoxLayout()
    box.setSpacing(0)
    box.addWidget(button)
    label = _hint(note)
    label.setContentsMargins(26, 0, 0, 4)
    box.addWidget(label)
    return box


def _number(low, high, step, value, unit):
    spin = QSpinBox()
    spin.setRange(low, high)
    spin.setSingleStep(step)
    spin.setValue(value)
    spin.setSuffix(f" {unit}")
    spin.setFixedWidth(130)
    return spin


class SettingsWindow(QDialog):
    SECTIONS = (("look", "eye", "Darstellung"), ("display", "eye", "Seitenanzeige"),
                ("performance", "gauge", "Leistung"),
                ("prepress", "press", "Druckvorstufe"), ("paper", "sheets", "Papierformate"),
                ("general", "gear", "Allgemein"))

    def __init__(self, parent=None, section="look"):
        super().__init__(parent)
        self.setWindowTitle(tr("Einstellungen"))
        self.setObjectName("settingsWindow")
        self.setModal(True)
        self.resize(780, 600)
        self._s = AppSettings.get()
        self._groups = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        middle = QHBoxLayout()
        middle.setSpacing(0)
        outer.addLayout(middle, 1)
        nav = QWidget()
        nav.setObjectName("settingsList")
        nav.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        nav.setFixedWidth(190)
        column = QVBoxLayout(nav)
        column.setContentsMargins(8, 12, 8, 12)
        column.setSpacing(2)
        middle.addWidget(nav)
        self._pages = QStackedWidget()
        middle.addWidget(self._pages, 1)
        self._nav = {}
        choice = QButtonGroup(self)
        builders = (self._build_look, self._build_display, self._build_performance, self._build_prepress,
                    self._build_paper, self._build_general)
        for (key, sign, label), build in zip(self.SECTIONS, builders):
            button = QPushButton(tr(label))
            button.setObjectName("settingsSection")
            button.setCheckable(True)
            button.setIcon(icon(sign, "mid", on="soft_ink"))
            button.clicked.connect(lambda _=False, key=key: self.show_section(key))
            choice.addButton(button)
            column.addWidget(button)
            self._nav[key] = button
            self._pages.addWidget(self._page(build))
        column.addStretch()

        foot = QWidget()
        foot.setObjectName("settingsFoot")
        foot.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(foot)
        row.setContentsMargins(20, 12, 20, 12)
        row.setSpacing(8)
        self.reset_btn = QPushButton(tr("Standardwerte wiederherstellen"))
        self.reset_btn.setObjectName("secondaryBtn")
        self.reset_btn.setToolTip(tr("Nur diesen Bereich zurücksetzen"))
        self.reset_btn.clicked.connect(self._restore_defaults)
        row.addWidget(self.reset_btn)
        self._changed_note = _hint()
        row.addWidget(self._changed_note, 1)
        self.cancel_btn = QPushButton(tr("Abbrechen"))
        self.cancel_btn.setObjectName("secondaryBtn")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = QPushButton(tr("Speichern"))
        self.save_btn.setObjectName("actionBtn")
        self.save_btn.clicked.connect(self._save)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.save_btn)
        outer.addWidget(foot)

        # Enter saves. Every QPushButton in a QDialog is autoDefault, so Qt made
        # the first one in tab order the default, and Enter opened a file picker
        # or threw away the settings just typed. Cleared across the window and
        # granted back to these two, so a control added above cannot silently
        # take it over again.
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)
        for button in (self.cancel_btn, self.save_btn):
            button.setAutoDefault(True)
        self.save_btn.setDefault(True)
        self._was = self._values()
        self._sync()
        self.show_section(section)

    def show_section(self, key):
        self._nav[key].setChecked(True)
        self._pages.setCurrentIndex(list(self._nav).index(key))

    # ── building ─────────────────────────────────────────────────────────────

    def _page(self, build):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        use_slim_scrollbars(scroll)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        page = QWidget()
        page.setObjectName("settingsPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 18, 24, 22)
        layout.setSpacing(8)
        self._groups = 0
        build(layout)
        layout.addStretch()
        scroll.setWidget(page)
        return scroll

    def _group(self, layout, title):
        if self._groups:
            line = QFrame()
            line.setObjectName("thinLine")
            line.setFixedHeight(1)
            layout.addSpacing(8)
            layout.addWidget(line)
            layout.addSpacing(8)
        self._groups += 1
        label = QLabel(title)
        label.setObjectName("sectionLabel")
        layout.addWidget(label)

    @staticmethod
    def _line(layout, label, control):
        row = QHBoxLayout()
        name = QLabel(label)
        name.setBuddy(control)
        name.setFixedWidth(110)
        row.addWidget(name)
        row.addWidget(control)
        row.addStretch()
        layout.addLayout(row)

    def _build_look(self, layout):
        self._group(layout, tr("Farbschema"))
        row = QHBoxLayout()
        row.setSpacing(12)
        self._themes = {"light": _ThemeChoice("light", tr("Hell")),
                        "dark": _ThemeChoice("dark", tr("Dunkel"))}
        for choice in self._themes.values():
            choice.toggled.connect(self._sync)
            row.addWidget(choice)
        row.addStretch()
        self._themes["light" if self._s.theme() == "light" else "dark"].setChecked(True)
        layout.addLayout(row)
        self._group(layout, tr("Vorschau"))
        self._page_boxes = self._tick(tr("PDF-Seitenrahmen anzeigen"),
                                      AppState.get().show_page_boxes())
        layout.addLayout(_with_note(self._page_boxes, tr(
            "Zeichnet Endformat und Beschnitt als farbige Linien über die Seite. "
            "Gedruckt werden sie nicht.")))

    def _tick(self, label, on):
        tick = QCheckBox(label)
        tick.setChecked(on)
        tick.toggled.connect(self._sync)
        return tick

    def _build_display(self, layout):
        values = self._s.display_options()
        self._display = {}
        unavailable = tr("Diese Funktion wird von der aktuellen Vorschau nicht unterstützt.")

        def tick(key, label, note="", supported=True):
            control = self._tick(label, values[key])
            self._display[key] = control
            if not supported:
                control.setEnabled(False)
                control.setToolTip(unavailable)
            if note:
                layout.addLayout(_with_note(control, note))
            else:
                layout.addWidget(control)

        def choice(key, label, supported=True):
            combo = QComboBox()
            self._display[key] = combo
            for value in DISPLAY_CHOICES[key]:
                combo.addItem(tr(value), value)
            combo.setCurrentIndex(combo.findData(values[key]))
            combo.currentIndexChanged.connect(self._sync)
            combo.setFixedWidth(240)
            if not supported:
                combo.setEnabled(False)
                combo.setToolTip(unavailable)
            row = QHBoxLayout()
            name = QLabel(label)
            name.setWordWrap(True)
            name.setBuddy(combo)
            row.addWidget(name, 1)
            row.addWidget(combo)
            layout.addLayout(row)

        self._group(layout, tr("Linien und Bilder"))
        tick("weights", tr("Linienstärken anzeigen"),
             tr("Ausgeschaltet erscheinen alle PDF-Linien einen Bildschirmpixel breit."))
        tick("thin", tr("Dünne Linien verstärken"),
             tr("Hält feine Vektorlinien beim Verkleinern sichtbar."))
        self._display["weights"].toggled.connect(self._display["thin"].setEnabled)
        self._display["thin"].setEnabled(values["weights"])
        tick("paths", tr("Vektorgrafiken glätten"))
        tick("images", tr("Bilder glätten"))
        layout.addWidget(_hint(tr("Diese Einstellungen gelten nur für die Bildschirmansicht.")))
        self._group(layout, tr("Text"))
        choice("text", tr("Text glätten"))
        tick("fonts", tr("Lokale Schriften verwenden"), supported=False)
        self._group(layout, tr("Beim Öffnen"))
        choice("layout", tr("Seitenlayout"), supported=False)
        choice("zoom", tr("Zoom"))
        self._group(layout, tr("Bildschirmauflösung"))
        system = QRadioButton(tr("Systemeinstellung verwenden"))
        custom = QRadioButton(tr("Eigene Auflösung"))
        self._system_resolution = system
        self._display["custom"] = custom
        system.setChecked(not values["custom"])
        custom.setChecked(values["custom"])
        custom.toggled.connect(self._sync)
        layout.addWidget(system)
        layout.addWidget(custom)
        dpi = _number(36, 600, 1, values["dpi"], "dpi")
        self._display["dpi"] = dpi
        dpi.valueChanged.connect(self._sync)
        dpi.setEnabled(custom.isChecked())
        custom.toggled.connect(dpi.setEnabled)
        layout.addWidget(dpi)
        self._group(layout, tr("Seiteninhalt"))
        tick("large", tr("Große Bilder anzeigen"))
        tick("grid", tr("Transparenzraster anzeigen"))
        tick("logical", tr("Logische Seitenzahlen verwenden"))
        tick("size", tr("Seitengröße immer anzeigen"))
        choice("overprint", tr("Überdruckenvorschau"), supported=False)
        choice("blend", tr("Transparenzfarbraum"), supported=False)
        if WINDOWS:
            self._group(layout, tr("Windows"))
            tick("smooth", tr("Zoomübergänge glätten"), supported=False)
            tick("accelerate", tr("2D-Grafikbeschleunigung verwenden"), supported=False)

    def _build_performance(self, layout):
        self._group(layout, tr("Blättern"))
        self._prerender_cb = self._tick(tr("Seiten im Hintergrund vorbereiten"),
                                        self._s.prerender())
        layout.addLayout(_with_note(self._prerender_cb, tr(
            "Die nächsten Seiten sind dann schon fertig, wenn weitergeblättert wird.")))
        self._group(layout, tr("Seitenspeicher"))
        self._ram_spin = _number(5, 80, 5, self._s.ram_percent(), tr("% RAM"))
        self._ram_spin.valueChanged.connect(self._update_ram_hint)
        self._line(layout, tr("Höchstens"), self._ram_spin)
        self._ram_hint = _hint()
        layout.addWidget(self._ram_hint)
        layout.addWidget(_hint(tr(
            "Mehr Speicher hält mehr Seiten bereit. Bei großen Dokumenten muss Trimwerk sie "
            "dann seltener neu zeichnen.")))
        self._update_ram_hint()

    def _update_ram_hint(self):
        """What that share of RAM buys, in the terms the user is choosing in.

        The number of pages is not a setting because it is not a constant: it
        is the budget divided by what a page of *this* document costs, and a
        poster costs twenty times a paperback. The example is a page rendered
        to a normal window, which is what most of them are."""
        percent = self._ram_spin.value()
        typical = 2.5 * 1024 * 1024
        self._ram_hint.setText(tr("≈ {p0} GB — etwa {p1} Seiten üblicher Größe").format(
            p0=self.locale().toString(_ram_percent_to_gb(percent), "f", 1),
            p1=int(_full_page_cache_bytes(percent) / typical)))
        self._sync()

    def _build_prepress(self, layout):
        self._group(layout, tr("PDF/X-Standard"))
        self._standards = {}
        notes = {"x4": tr("Für moderne Druckmaschinen. Transparenz bleibt erhalten."),
                 "x3": tr("Für ältere Systeme. Seiten mit Transparenz werden zu Bildern, "
                          "auch Schrift und Vektoren darauf.")}
        current = standard_of(self._s.pdfx_standard())[0]
        for key, note in notes.items():
            button = QRadioButton(standard_of(key)[1].split(":")[0])
            button.setChecked(key == current)
            button.toggled.connect(self._sync)
            self._standards[key] = button
            layout.addLayout(_with_note(button, note))

        self._group(layout, tr("Druckbedingung"))
        self._cond_combo = QComboBox()
        # Named after paper and use, and not to be wider than the window.
        self._cond_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for label, *_rest in CMYK_PROFILES:
            self._cond_combo.addItem(tr(label), label)
        self._cond_combo.setCurrentIndex(max(0, self._cond_combo.findData(
            self._s.pdfx_condition())))
        layout.addWidget(self._cond_combo)
        row = QHBoxLayout()
        row.setSpacing(10)
        self._profile_sign = QLabel()
        row.addWidget(self._profile_sign)
        self._prof_hint = _hint()
        self._prof_hint.setMinimumHeight(3 * self._prof_hint.fontMetrics().lineSpacing())
        row.addWidget(self._prof_hint, 1)
        self._install_btn = QPushButton(tr("Profil installieren…"))
        self._install_btn.setObjectName("secondaryBtn")
        self._install_btn.clicked.connect(self._install)
        row.addWidget(self._install_btn)
        layout.addLayout(row)

        self._group(layout, tr("Bildauflösung"))
        self._dpi_spin = _number(72, 2400, 50, self._s.pdfx_image_dpi(), "dpi")
        self._dpi_spin.valueChanged.connect(self._sync)
        self._line(layout, tr("Höchstens"), self._dpi_spin)
        layout.addWidget(_hint(tr(
            "Bilder darüber werden beim Export verkleinert, kleinere bleiben, wie sie sind. "
            "PDF/X-3 wandelt Seiten mit Transparenz in dieser Auflösung um. Höher heißt "
            "größere Dateien und längeres Warten.")))
        self._cond_combo.currentIndexChanged.connect(self._update_profile_hint)
        self._update_profile_hint()

    def _update_profile_hint(self):
        """Say whether the chosen condition has its profile, because the
        export quietly falls back to generic when it does not — and a file
        separated generically under a named condition is a false claim."""
        candidates = profile_by_key(self._cond_combo.currentData())[1]
        found = resolve_icc(candidates) if candidates else None
        good = not candidates or bool(found)
        if not candidates:
            text = tr("Kein ICC-Profil nötig.")
        elif found:
            text = tr("Profil installiert: {p0}").format(p0=os.path.basename(found))
        else:
            text = tr("Profil fehlt ({p0}). Bis es installiert ist, exportiert Trimwerk mit "
                      "generischem CMYK und vermerkt das im Bericht.").format(p0=candidates[0])
        self._prof_hint.setText(text)
        self._profile_sign.setPixmap(icon("tick" if good else "warn",
                                          "ok" if good else "bad").pixmap(18, 18))
        self._install_btn.setEnabled(bool(candidates))
        self._sync()

    def _install(self):
        label, candidates, *_rest = profile_by_key(self._cond_combo.currentData())
        path, _ = QFileDialog.getOpenFileName(
            self, tr("ICC-Profil auswählen"), os.path.expanduser("~"), "ICC (*.icc *.icm)")
        if not path:
            return
        space = icc_colour_space(path)
        close = [("", tr("Schließen"))]
        if space != "CMYK":
            ask(self, tr("Kein CMYK-Profil"), tr(
                "Diese Datei ist kein CMYK-Profil ({p0}). Ein Profil in einem anderen "
                "Farbraum würde jeden Export falsch separieren.").format(
                    p0=space or tr("unlesbar")), close, bad=True)
            return
        described = profile_description(path) or os.path.basename(path)
        if ask(self, tr("Profil installieren?"),
               tr("„{p0}“ wird als Profil für {p1} eingerichtet und gilt sofort.").format(
                   p0=described, p1=label.split(" — ")[0]),
               [("", tr("Abbrechen")), ("install", tr("Installieren"))]) != "install":
            return
        try:
            install_profile(path, candidates[0])
        except (ValueError, OSError) as exc:
            ask(self, tr("Installation fehlgeschlagen"), str(exc), close, bad=True)
            return
        self._update_profile_hint()

    def _build_paper(self, layout):
        self._own = {name: (w / paper.MM_TO_PT, h / paper.MM_TO_PT)
                     for name, (w, h) in paper.custom_sizes().items()}
        self._offered = {}
        layout.addWidget(_hint(tr("Angehakte Formate stehen in allen Werkzeugen und beim "
                                  "Drucken zur Auswahl.")))
        self._group(layout, tr("Eigene Formate"))
        self._own_box = QVBoxLayout()
        layout.addLayout(self._own_box)
        row = QHBoxLayout()
        row.setSpacing(8)
        self._paper_name = QLineEdit()
        self._paper_name.setPlaceholderText(tr("Name"))
        self._paper_name.setAccessibleName(tr("Name des neuen Formats"))
        self._paper_w = _number(1, 5000, 10, 320, "mm")
        self._paper_h = _number(1, 5000, 10, 450, "mm")
        self._add_btn = QPushButton(tr("Hinzufügen"))
        self._add_btn.setObjectName("secondaryBtn")
        self._add_btn.clicked.connect(self._add_paper)
        self._add_btn.setEnabled(False)
        self._paper_name.textChanged.connect(
            lambda text: self._add_btn.setEnabled(bool(text.strip())))
        row.addWidget(self._paper_name, 1)
        for control in (self._paper_w, QLabel("×"), self._paper_h, self._add_btn):
            row.addWidget(control)
        for control in (self._paper_name, self._paper_w, self._paper_h):
            control.installEventFilter(self)
        layout.addLayout(row)
        self._paper_msg = QLabel()
        self._paper_msg.setObjectName("waitingNote")
        layout.addWidget(self._paper_msg)
        hidden = paper.hidden_names()
        for title, names in paper.GROUPS:
            self._group(layout, tr(title))
            grid = self._paper_grid()
            for place, name in enumerate(names):
                w, h = (side / paper.MM_TO_PT for side in paper.size_pt(name))
                grid.addWidget(self._paper_row(name, w, h, name not in hidden),
                               place // 2, place % 2)
            layout.addLayout(grid)
        self._list_own(hidden)

    @staticmethod
    def _paper_grid():
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        return grid

    def _paper_row(self, name, w, h, offered, own=False):
        row = QWidget()
        row.setObjectName("paperRow")
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        tick = self._tick(name.replace("&", "&&"), offered)
        self._offered[name] = tick
        line.addWidget(tick, 1)
        size = QLabel(f"{w:.0f} × {h:.0f} mm")
        size.setObjectName("dimLabel")
        line.addWidget(size)
        row.setFixedHeight(28)
        if own:
            remove = IconButton("bin", tr("{p0} löschen").format(p0=name), size=26, sign_size=15)
            remove.clicked.connect(lambda: self._remove_paper(name))
            line.addWidget(remove)
        return row

    def _list_own(self, hidden=()):
        """The shop's own sizes as they will be once saved."""
        ticks = {name: self._offered.pop(name).isChecked()
                 for name in list(self._offered) if name not in paper.builtin_names()}
        while self._own_box.count():
            old = self._own_box.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        block = QWidget()
        block.setObjectName("paperRow")
        grid = self._paper_grid()
        grid.setContentsMargins(0, 0, 0, 0)
        block.setLayout(grid)
        for place, (name, (w, h)) in enumerate(sorted(self._own.items())):
            grid.addWidget(self._paper_row(name, w, h, ticks.get(name, name not in hidden),
                                           own=True), place // 2, place % 2)
        if not self._own:
            grid.addWidget(_hint(tr("Noch keine.")), 0, 0)
        self._own_box.addWidget(block)

    def _add_paper(self):
        w, h = self._paper_w.value(), self._paper_h.value()
        try:
            name = paper.check_custom(self._paper_name.text(), w, h)
        except ValueError as exc:
            self._paper_msg.setText(str(exc))
            self._paper_name.setFocus()
            return
        self._own[name] = (w, h)
        self._paper_msg.clear()
        self._paper_name.clear()
        self._list_own()
        self._offered[name].setChecked(True)
        self._paper_name.setFocus()
        self._sync()

    def _remove_paper(self, name):
        del self._own[name]
        self._list_own()
        self._sync()

    def _build_general(self, layout):
        self._group(layout, tr("Programmstart"))
        self._reopen_cb = self._tick(tr("Letzte Datei automatisch öffnen"),
                                     self._s.reopen_last())
        layout.addWidget(self._reopen_cb)
        self._group(layout, tr("Beim Schließen geänderter Dokumente"))
        self._close_actions = {}
        for key, label in (("ask", tr("Jedes Mal fragen")), ("save", tr("Immer speichern")),
                           ("discard", tr("Nie speichern"))):
            button = QRadioButton(label)
            self._close_actions[key] = button
            if key == "discard":
                layout.addLayout(_with_note(button, tr("Ungespeicherte Änderungen gehen auch beim Beenden verloren.")))
            else:
                layout.addWidget(button)
            button.toggled.connect(self._sync)
        self._close_actions[self._s.close_action()].setChecked(True)
        self._group(layout, tr("Sprache"))
        self._language = QComboBox()
        # Each in its own language, to be found by who cannot read the other.
        self._language.addItem("Deutsch", "de")
        self._language.addItem("English", "en")
        self._language.setCurrentIndex(self._language.findData(saved_language()))
        self._language.currentIndexChanged.connect(self._sync)
        self._language.setFixedWidth(240)
        layout.addWidget(self._language, 0, Qt.AlignmentFlag.AlignRight)
        layout.addWidget(_hint(tr("Eine neue Sprache gilt ab dem nächsten Start von Trimwerk.")))

    # ── what is chosen, and writing it ───────────────────────────────────────

    def _restore_defaults(self):
        # Change the draft controls so Cancel and Save work like manual edits.
        section = self.SECTIONS[self._pages.currentIndex()][0]
        if section == "look":
            self._themes["light"].setChecked(True)
            self._page_boxes.setChecked(False)
        elif section == "display":
            self._system_resolution.setChecked(True)
            for key, control in self._display.items():
                default = DISPLAY_DEFAULTS[key]
                if isinstance(control, QComboBox):
                    control.setCurrentIndex(control.findData(default))
                elif isinstance(control, QSpinBox):
                    control.setValue(default)
                elif isinstance(control, QCheckBox):
                    control.setChecked(default)
        elif section == "performance":
            self._prerender_cb.setChecked(True)
            self._ram_spin.setValue(25)
        elif section == "prepress":
            self._standards["x4"].setChecked(True)
            self._cond_combo.setCurrentIndex(0)
            self._dpi_spin.setValue(600)
        elif section == "paper":
            for tick in self._offered.values():
                tick.setChecked(True)
        elif section == "general":
            self._reopen_cb.setChecked(False)
            self._close_actions["ask"].setChecked(True)
            self._language.setCurrentIndex(self._language.findData("de"))
        self._sync()

    def _values(self):
        return {
            "theme": next(key for key, b in self._themes.items() if b.isChecked()),
            "display": {key: control.currentData() if isinstance(control, QComboBox)
                        else control.value() if isinstance(control, QSpinBox)
                        else control.isChecked() for key, control in self._display.items()},
            "boxes": self._page_boxes.isChecked(),
            "prerender": self._prerender_cb.isChecked(),
            "ram": self._ram_spin.value(),
            "standard": next(key for key, b in self._standards.items() if b.isChecked()),
            "condition": self._cond_combo.currentData(),
            "dpi": self._dpi_spin.value(),
            "own": {name: (round(w, 2), round(h, 2)) for name, (w, h) in self._own.items()},
            "hidden": {name for name, tick in self._offered.items() if not tick.isChecked()},
            "close": next(key for key, button in self._close_actions.items() if button.isChecked()),
            "reopen": self._reopen_cb.isChecked(),
            "language": self._language.currentData(),
        }

    def _sync(self, *_):
        if not hasattr(self, "_was"):
            return                      # still being built
        try:
            changed = self._values() != self._was
        except StopIteration:           # between one choice and the next
            return
        self.save_btn.setEnabled(changed)
        self._changed_note.setText(
            tr("Geändert, noch nicht gespeichert") if changed else "")

    def _save(self):
        new, was, s = self._values(), self._was, self._s
        if new == was:
            return
        if new["boxes"] != was["boxes"]:
            AppState.get().set_show_page_boxes(new["boxes"])
        if new["display"] != was["display"]:
            s.set_display_options(new["display"])
            AppState.get().display_changed.emit(s.display_options())
        s.set_prerender(new["prerender"])
        s.set_ram_percent(new["ram"])
        apply_performance_settings(prerender=new["prerender"],
                                   thumb_bytes=_thumb_cache_bytes(new["ram"]),
                                   full_page_bytes=_full_page_cache_bytes(new["ram"]))
        s.set_pdfx_standard(new["standard"])
        s.set_pdfx_condition(new["condition"])
        s.set_pdfx_image_dpi(new["dpi"])
        s.set_close_action(new["close"])
        s.set_reopen_last(new["reopen"])
        for name in was["own"].keys() - new["own"].keys():
            paper.set_hidden(name, False)       # or a later one of that name is hidden
            paper.remove_custom(name)
        for name, size in new["own"].items():
            if was["own"].get(name) != size:
                paper.add_custom(name, *self._own[name])
        # Against the store, not against `was`: a new size may bear the name of
        # one that was hidden and deleted long ago.
        stored = paper.hidden_names()
        for name in self._offered:
            if (name in new["hidden"]) != (name in stored):
                paper.set_hidden(name, name in new["hidden"])
        message = tr("Einstellungen gespeichert.")
        if new["language"] != was["language"]:
            set_language(new["language"])
            message = tr("Gespeichert. Die Sprache wechselt beim nächsten Start.")
        if new["theme"] != was["theme"]:
            s.set_theme(new["theme"])
            apply_theme_globally(new["theme"])
        self._was = new
        self.accept()
        AppState.get().status_message.emit(message)

    def eventFilter(self, watched, event):
        # Enter in the row of a new paper size adds it. It would press
        # Speichern and close the window with the size still in the fields.
        if (event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and watched in (self._paper_name, self._paper_w, self._paper_h)):
            for spin in (self._paper_w, self._paper_h):
                spin.interpretText()
            if self._add_btn.isEnabled():
                self._add_paper()
            return True
        return super().eventFilter(watched, event)
