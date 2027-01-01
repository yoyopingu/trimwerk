"""
Trimwerk — Internationalization
Supported: de (Deutsch), en (English)

Usage:
    from tools.i18n import tr, get_language, load_language, set_language
    label = tr("Speichern")   # → "Save" in English mode
"""
import logging

try:
    from PyQt6.QtCore import QLocale, QSettings
except ImportError:
    QLocale = None
    QSettings = None

_LOG = logging.getLogger("tools.i18n")
_CURRENT_LANG: str = "de"
# Cap distinct missing strings remembered so accidental dynamic arguments
# (file names etc.) can never grow this set without bound.
_MISSING_WARNED: set[str] = set()


def load_language() -> None:
    """Read persisted language from QSettings. Call once at startup."""
    global _CURRENT_LANG
    if QSettings is None:
        return
    lang = QSettings("Trimwerk", "Trimwerk").value("locale/language", "de")
    _CURRENT_LANG = lang if lang in ("de", "en") else "de"
    if QLocale is not None:
        # Qt's default QLocale follows the OS unless told otherwise — without
        # this an English session on a German OS still formats/parses 1,5.
        QLocale.setDefault(QLocale("de_DE") if _CURRENT_LANG == "de" else QLocale("en_US"))


def get_language() -> str:
    return _CURRENT_LANG


def saved_language() -> str:
    """The language of the next launch, which may differ from this session's."""
    lang = QSettings("Trimwerk", "Trimwerk").value("locale/language", "de") if QSettings else "de"
    return lang if lang in ("de", "en") else "de"


def set_language(lang: str) -> None:
    """Save the next launch's language without mixing languages in this session.

    Intentionally leaves `QLocale.setDefault` alone too: changing number locale
    here while strings stay in the session's language would mix the two."""
    lang = lang if lang in ("de", "en") else "de"
    if QSettings is None:
        return
    s = QSettings("Trimwerk", "Trimwerk")
    s.setValue("locale/language", lang)
    s.sync()


_GERMAN_KEYS = (("Ctrl", "Strg"), ("Shift", "Umschalt"), ("Del", "Entf"), ("Enter", "Eingabe"),
                ("Space", "Leertaste"), ("PgUp", "Bild ↑"), ("PgDn", "Bild ↓"),
                ("Home", "Pos1"), ("End", "Ende"))


def key_text(keys: str) -> str:
    """"Ctrl+S" as it is written on the keyboard of the interface language. Qt
    would need its own translation files for that, which are not loaded."""
    if _CURRENT_LANG == "de":
        for english, german in _GERMAN_KEYS:
            keys = keys.replace(english, german)
    return keys


def N_(text: str) -> str:
    """Marks a German source string inside a dynamic table for _EN coverage checks; still pass the value through tr() where shown."""
    return text


def tr(text: str) -> str:
    """Return translated string; falls back to the original (German) text."""
    if _CURRENT_LANG == "de" or not text:
        return text
    if text in _EN:
        return _EN[text]
    if text not in _MISSING_WARNED and len(_MISSING_WARNED) < 500:
        _MISSING_WARNED.add(text)
        _LOG.warning("missing English translation for %r", text)
    return text


# ── English translations (key = German source string) ─────────────────────────
_EN: dict[str, str] = {
    "Diese Funktion wird von der aktuellen Vorschau nicht unterstützt.": "The current preview does not support this feature.",
    "Linien und Bilder": "Lines and images",
    "Linienstärken anzeigen": "Show line weights",
    "Ausgeschaltet erscheinen alle PDF-Linien einen Bildschirmpixel breit.": "When off, all PDF lines appear one screen pixel wide.",
    "Dünne Linien verstärken": "Enhance thin lines",
    "Hält feine Vektorlinien beim Verkleinern sichtbar.": "Keeps fine vector lines visible when zooming out.",
    "Vektorgrafiken glätten": "Smooth line art",
    "Bilder glätten": "Smooth images",
    "Text glätten": "Smooth text",
    "Lokale Schriften verwenden": "Use local fonts",
    "Beim Öffnen": "When opening",
    "Seitenlayout": "Page layout",
    "Zoom": "Zoom",
    "Bildschirmauflösung": "Screen resolution",
    "Systemeinstellung verwenden": "Use system setting",
    "Eigene Auflösung": "Custom resolution",
    "Seiteninhalt": "Page content",
    "Große Bilder anzeigen": "Show large images",
    "Transparenzraster anzeigen": "Show transparency grid",
    "Logische Seitenzahlen verwenden": "Use logical page numbers",
    "Seitengröße immer anzeigen": "Always show page size",
    "Überdruckenvorschau": "Overprint preview",
    "Transparenzfarbraum": "Transparency blending colour space",
    "Diese Einstellungen gelten nur für die Bildschirmansicht.": "These settings apply only to the screen preview.",
    "Windows": "Windows",
    "Zoomübergänge glätten": "Smooth zoom transitions",
    "2D-Grafikbeschleunigung verwenden": "Use 2D graphics acceleration",
    "Aus": "Off",
    "Bildschirm": "Screen",
    "LCD-Monitor": "LCD monitor",
    "Einzelseite": "Single page",
    "Fortlaufend": "Continuous",
    "Zwei Seiten": "Two pages",
    "Zwei Seiten fortlaufend": "Two pages continuous",
    "Sichtbarer Bereich": "Fit visible",
    "50 %": "50 %",
    "75 %": "75 %",
    "100 %": "100 %",
    "125 %": "125 %",
    "150 %": "150 %",
    "200 %": "200 %",
    "400 %": "400 %",
    "Nie": "Never",
    "Nur PDF/X": "Only PDF/X",
    "Immer": "Always",
    "Arbeitsfarbraum RGB": "Working RGB",
    "Arbeitsfarbraum CMYK": "Working CMYK",
    "Seitenanzeige": "Page display",
    "Seitenanzeige…": "Page display…",
    "Lesezeichen schließen": "Close bookmarks",
    "Ein Klick wählt das ganze Kapitel aus, {p0}+Klick nimmt ein weiteres dazu.":
        "A click selects the whole chapter, {p0}+click adds another.",
    "Lesezeichen": "Bookmarks",
    "Die Zielseite ist nicht mehr im Dokument.": "The target page is no longer in the document.",
    "Nach einem Verweis zurück / wieder vor": "Back / forward after following a link",
    "Es läuft noch ein Vorgang": "A task is still running",
    "Beim Schließen wird er abgebrochen, und die Ausgabe bleibt unvollständig oder fehlt.": "Closing stops it, and the output will be incomplete or missing.",
    "Trotzdem schließen": "Close anyway",
    "Weiterarbeiten": "Keep working",
    "Zuletzt geöffnet": "Open Recent",
    "Liste leeren": "Clear List",
    "Keine Dateien": "No files",
    "Vollbild": "Full Screen",
    "Wiederherstellen": "Restore",
    "Aufruf: trimwerk [--help] [--version] [DATEI …]": "Usage: trimwerk [--help] [--version] [FILE …]",
    "Mehrere Dateien öffnen die Vorschau zum Sortieren und Zusammenführen.": "Several files open the preview for sorting and merging.",
    "Datei nicht gefunden: {p0}": "File not found: {p0}",
    "Ghostscript: {p0} Seitenbereiche parallel …": "Ghostscript: processing {p0} page ranges in parallel …",
    "Seitenbereiche werden zusammengefügt …": "Combining page ranges …",
    "LibreOffice-Timeout nach {p0}s ({p1} MB)": "LibreOffice timed out after {p0}s ({p1} MB)",
    "Prüfung läuft in diesem Prozess weiter …": "Verification continues in this process …",
    "Prüfe {p0} Seiten in {p1} Prozessen …{p2}": "Checking {p0} pages in {p1} processes …{p2}",
    "Beschädigte Seiten isoliert nachkonvertieren …": "Retrying damaged pages individually …",
    "PDF konnte nicht geöffnet werden: {p0}": "Could not open PDF: {p0}",
    "PDFium-Fehler beim Öffnen: {p0}": "PDFium error while opening: {p0}",
    "Komprimierung fehlgeschlagen: {p0}": "Compression failed: {p0}",
    "Lese Formularfelder …": "Reading form fields …",
    "Kein Speicherplatz mehr auf dem Gerät.": "No space left on the device.",
    "Keine Schreibberechtigung.": "Write permission denied.",
    "Zielverzeichnis nicht gefunden.": "Destination directory missing.",
    "Datei konnte nicht kopiert werden: {p0}": "Could not copy file: {p0}",
    "Formularfeld „{p0}“ kommt in mehreren Dateien vor. Bitte vor dem Zusammenführen umbenennen oder reduzieren.": "Form field ‘{p0}’ occurs in multiple files. Rename or flatten it before merging.",
    "Das Dokument hätte {p0} Seiten. Höchstens {p1} Seiten sind möglich.": "The document would have {p0} pages. At most {p1} pages are possible.",
    "Zu viele Seiten zum Zusammenführen: Mit „{p0}“ sind es {p1}, höchstens {p2} sind möglich. Bitte in mehreren Teilen zusammenführen.": "Too many pages to merge: with ‘{p0}’ there are {p1}, at most {p2} are possible. Please merge in several parts.",
    "Die Formularstruktur konnte nicht sicher gelesen werden.": "The form structure could not be read safely.",
    "Datei: {p0}\nPlugins werden beim Start geladen.": "File: {p0}\nPlugins are loaded on startup.",
    "Zu jeder Schnittbox muss eine BleedBox angegeben werden.": "Each trim box must have a bleed box.",
    "Für Passkreuze rund um die BleedBox mindestens 1,2 mm Platz lassen.": "Leave at least 1.2 mm around the bleed box for registration crosses.",
    "Text auf Seite {p0} konnte nicht geprüft werden: {p1}": "Could not check text on page {p0}: {p1}",
    "OCR für Seite {p0} hat nicht genau eine Seite erzeugt.": "OCR for page {p0} did not produce exactly one page.",
    "Die Exportziele sind unvollständig oder mehrfach angegeben.": "Export destinations are incomplete or duplicated.",
    "Ein Papierformat braucht einen Namen.": "A paper size needs a name.",
    "Papiernamen dürfen nicht mit „Custom.“ beginnen.": "Paper names must not start with ‘Custom.’.",
    "{p0} ist bereits ein mitgeliefertes Format.": "{p0} is already a built-in size.",
    "Die Blattmaße müssen zwischen 1 und 5000 mm liegen.": "Sheet dimensions must be between 1 and 5000 mm.",
    "Bitte zuerst Formularfelder laden.": "Please load the form fields first.",
    "Die Auswahlwerte des Formularfelds „{p0}“ konnten nicht gelesen werden.":
        "The choices for form field “{p0}” could not be read.",
    "Der Wert des Formularfelds „{p0}“ ist ungültig.":
        "The value of form field “{p0}” is invalid.",
    "Mehrfachauswahl im Formularfeld „{p0}“ wird nicht unterstützt.":
        "Multiple selections in form field “{p0}” are not supported.",
    "Die Auswahlliste „{p0}“ wird nicht unterstützt.":
        "The choice list “{p0}” is not supported.",
    "Schriften auf Seite {p0} konnten nicht geprüft werden.":
        "Fonts on page {p0} could not be checked.",
    "Transparenz auf Seite {p0} konnte nicht geprüft werden.":
        "Transparency on page {p0} could not be checked.",
    "Das Dokument wurde geändert. Bitte Formularfelder erneut laden.":
        "The document has changed. Please reload the form fields.",
    "Eine Quelldatei wurde während der Vorbereitung geändert.":
        "A source file changed while the page view was being prepared.",
    "Bildauflösung auf Seite {p0} konnte nicht geprüft werden.":
        "Image resolution on page {p0} could not be checked.",
    "Druckvorstufenprüfungen nur auf den ersten {p0} von {p1} Seiten durchgeführt.":
        "Press-readiness checks were performed on only the first {p0} of {p1} pages.",
    "Die aktuelle Seitenansicht enthält keine Seiten.":
        "The current page view contains no pages.",
    "Die aktuelle Seitenansicht konnte nicht vorbereitet werden: {p0}":
        "The current page view could not be prepared: {p0}",
    "Beschnitt": "Bleed",
    "Papierformat": "Paper size",
    "Blattgröße": "Sheet size",
    "Unverändert": "Unchanged",
    "Wie Blattgröße": "Same as sheet size",
    "Gespiegelter Beschnitt": "Mirrored bleed",
    "Zusätzlich je Seite, außerhalb der Größe oben. Der Rand des Motivs wird nach außen gespiegelt, die Größe oben wird zum Endformat.":
        "Added per side, outside the size above. The edge of the artwork is mirrored outwards, and the size above becomes the finished size.",
    "+ erweitert das Papier, − schneidet ab.":
        "+ extends the paper, − crops.",
    "Inhalt skalieren": "Scale content",
    "Proportional skalieren": "Scale proportionally",
    "Skalieren und beschneiden": "Scale and crop",
    "Skalieren und strecken": "Scale and stretch",
    "Wie der Seiteninhalt in die gewählte BleedBox eingepasst wird.":
        "How page content is fitted into the chosen BleedBox.",
    "Die BleedBox passt nicht in die Blattgröße.":
        "The BleedBox does not fit inside the sheet size.",
    "Skaliert die Blattgröße relativ zur Ausgangsseite.":
        "Scales the sheet size relative to the original page.",
    "Rand abschneiden": "Trim edges",
    "Jede Seite einzeln": "Each page by itself",
    "Auf der Seite einen Rahmen aufziehen. Was außerhalb liegt, fällt weg.":
        "Draw a frame on the page. What lies outside of it goes.",
    "Rahmen verschieben oder am Rand ziehen. Daneben beginnt ein neuer.":
        "Move the frame or drag its edges. Beside it a new one begins.",
    "Wieder die ganze Seite": "The whole page again",
    "Neue Größe": "New size",
    "Eine Seite hat ein anderes Format. Dort wird im gleichen Verhältnis abgeschnitten.":
        "One page has another size. It is trimmed in the same proportion.",
    "{p0} Seiten haben ein anderes Format. Dort wird im gleichen Verhältnis abgeschnitten.":
        "{p0} pages have another size. They are trimmed in the same proportion.",
    "Weißen Rand finden": "Find white edges",
    "Mit eigenem Rahmen je Seite.": "With a frame of its own for each page.",
    "Nimmt nur weg, was auf allen Seiten weiß ist.": "Takes off only what is white on all pages.",
    "Seiten mit Rahmen": "Pages with a frame",
    "Noch keine": "None yet",
    "Diesen Rahmen auch für Seiten": "This frame for pages, too",
    "Zuschnitt aufheben": "Undo trimming",
    "Holt den ausgeblendeten Rand zurück, auch nach dem Speichern.":
        "Brings the hidden edge back, even after saving.",
    "Noch nichts abgeschnitten.": "Nothing trimmed yet.",
    "Auf einer Seite fällt etwas weg.": "Something goes on one page.",
    "Auf {p0} Seiten fällt etwas weg.": "Something goes on {p0} pages.",
    "Der Rand wird ausgeblendet, nicht gelöscht.": "The edge is hidden, not deleted.",
    "Alle Rahmen verwerfen": "Discard all frames",
    "Abschneiden": "Trim",
    "Abschneiden (Eingabe)": "Trim (Enter)",
    "Der Rahmen bleibt gemerkt, abgeschnitten ist noch nichts.":
        "The frame is remembered. Nothing has been trimmed yet.",
    "Die Rahmen bleiben gemerkt, abgeschnitten ist noch nichts.":
        "The frames are remembered. Nothing has been trimmed yet.",
    "Kein weißer Rand, den alle Seiten gemeinsam haben.": "No white edge that all pages share.",
    "Weißen Rand auf {p0} von {p1} Seiten gefunden.": "White edges found on {p0} of {p1} pages.",
    "Keinen weißen Rand gefunden.": "No white edges found.",
    "Diese Seite hat keinen weißen Rand.": "This page has no white edge.",
    "Weißer Rand wird gesucht …": "Looking for white edges …",
    "Rand abgeschnitten: Seite {p0} ist jetzt {p1} groß. Strg+Z macht es rückgängig.":
        "Edge trimmed: page {p0} is now {p1}. Ctrl+Z undoes it.",
    "Rand auf {p0} Seiten abgeschnitten. Strg+Z macht es rückgängig.":
        "Edges trimmed on {p0} pages. Ctrl+Z undoes it.",
    "Der Rand ist wieder da.": "The edge is back.",
    "Auf {p0} Seiten ist der Rand wieder da.": "The edge is back on {p0} pages.",
    "Der Rand wird zurückgeholt …": "Bringing the edge back …",
    "Die Seiten wurden inzwischen geändert. Bitte noch einmal versuchen.":
        "The pages were changed meanwhile. Please try again.",
    "Ausschnitt {p0}": "Selection {p0}",
    "Diese Seite": "This page",
    "Alle Seiten": "All pages",
    "{p0:.0f} × {p1:.0f} mm": "{p0:.0f} × {p1:.0f} mm",
    "Ausführen": "Run",
    "Grob zuschneiden — Rechteck aufziehen, Esc bricht ab":
        "Quick crop — drag a rectangle, Esc cancels",
    "Der Ausschnitt ist zu klein.": "The crop area is too small.",
    "Zuschneiden fehlgeschlagen: {p0}": "Cropping failed: {p0}",
    "Endformat": "Finished size",
    "Wie Vorlage": "Original size",
    "Ränder": "Margins",
    "Abstand und Versatz sind zu groß für das Endformat.": "Reduce the safe margin or offset to fit the finished size.",
    "Das Motiv liegt außerhalb der BleedBox.": "Artwork lies outside the BleedBox.",
    "Breite": "Width",
    "Höhe": "Height",
    "Zurücksetzen": "Reset",
    "Die BleedBox liegt außerhalb der gewählten Fläche.":
        "The BleedBox lies outside the chosen area.",
    "Die TrimBox passt nicht in die BleedBox.": "The TrimBox does not fit inside the BleedBox.",
    "Für Schnittmarken rund um die BleedBox mindestens 0,6 mm Platz lassen.":
        "Leave at least 0.6 mm around the BleedBox for cut marks.",
    "Abstände zur BleedBox": "Insets from BleedBox",
    "Datei exportieren": "Export File",
    "Exportieren…": "Export…",
    "Ausgabeformat": "Output format",
    "Bildqualität": "Image quality",
    "PNG-Komprimierung": "PNG compression",
    "TIFF-Komprimierung": "TIFF compression",
    "Deflate (verlustfrei)": "Deflate (lossless)",
    "LZW (verlustfrei)": "LZW (lossless)",
    "Unkomprimiert": "Uncompressed",
    "Eine Datei pro Seite.": "One file per page.",
    "Alle Seiten in einer TIFF-Datei.": "All pages in one TIFF file.",
    "Wählen Sie für den Export einen anderen Dateinamen.": "Choose a different filename for the export.",
    "Rich Text (Textfluss)": "Rich Text (flowing text)",
    "EPUB (festes Layout)": "EPUB (fixed layout)",
    "PostScript": "PostScript",
    # Save As conversion formats
    'TIFF (mehrseitig)': 'TIFF (multiple pages)',
    'PGM (Graustufen)': 'PGM (grayscale)',
    'PBM (Schwarzweiß)': 'PBM (black and white)',
    'Text (UTF-8)': 'Text (UTF-8)',
    'XML (Text und Positionen)': 'XML (text and positions)',
    'OpenDocument Textvorlage': 'OpenDocument text template',
    'OpenDocument Präsentation': 'OpenDocument presentation',
    'OpenDocument Präsentation (XML)': 'OpenDocument presentation (XML)',
    'OpenDocument Präsentationsvorlage': 'OpenDocument presentation template',
    'OpenDocument Zeichnung': 'OpenDocument drawing',
    'OpenDocument Zeichnung (XML)': 'OpenDocument drawing (XML)',
    'OpenDocument Zeichnungsvorlage': 'OpenDocument drawing template',
    'Nicht unterstütztes Ausgabeformat: {p0}': 'Unsupported output format: {p0}',
    'Benötigtes Programm nicht gefunden: {p0}': 'Required program not found: {p0}',
    'Jede Seite wird als eigene Datei gespeichert:\n{p0}\n…\n{p1}': 'Each page will be saved as a separate file:\n{p0}\n…\n{p1}',
    'Vorhandene Dateien überschreiben?': 'Overwrite existing files?',
    'Bildexport': 'Image export',
    'Auflösung (DPI):': 'Resolution (DPI):',
    'Datei wird konvertiert …': 'Converting document …',
    'Exportiert: {p0} Datei(en)': 'Exported: {p0} file(s)',


    # Document navigation rail
    "Aktuelle Seite": "Current page",
    "Seitenzahl eingeben und mit Enter bestätigen": "Enter a page number and press Enter",
    "Vorherige Seite": "Previous page",
    "Nächste Seite": "Next page",
    "Ansicht vergrößern": "Zoom in",
    "Ansicht verkleinern": "Zoom out",
    "Originalgröße (100 %)": "Actual size (100%)",
    "von {p0}": "of {p0}",

    # ── Menu bar ──────────────────────────────────────────────────────────────
    "Datei": "File",
    "Beenden": "Quit",
    "Einstellungen": "Settings",
    "Leistung…": "Performance…",
    "Darstellung…": "Appearance…",
    "Allgemein…": "General…",
    "Darstellung": "Appearance",
    "Allgemein": "General",
    "Sprache": "Language",
    "Hilfe": "Help",
    "Über Trimwerk": "About Trimwerk",
    "Fehlerprotokoll anzeigen": "Show error log",

    # ── Absturzbericht ────────────────────────────────────────────────────────
    "Fehler in Trimwerk": "Error in Trimwerk",
    "Trimwerk wurde unerwartet beendet":
        "Trimwerk closed unexpectedly",
    "Es ist ein unerwarteter Fehler {p0} aufgetreten.":
        "An unexpected error occurred {p0}.",
    "in der Anwendung": "in the application",
    "in einem Hintergrund-Prozess": "in a background process",
    "Beim letzten Mal wurde das Programm unerwartet beendet.":
        "Last time, the program closed unexpectedly.",
    "Die Ursache liess sich nicht automatisch bestimmen. "
    "Die technischen Details stehen unten.":
        "The cause could not be determined automatically. "
        "The technical details are below.",
    "Bericht kopieren": "Copy report",
    "Weitere Fehler dieser Sitzung werden nur noch ins Protokoll geschrieben.":
        "Further errors this session will only be written to the log.",
    "Der Arbeitsspeicher hat nicht gereicht. Sehr grosse Seiten bei hohem "
    "Zoom sind die häufigste Ursache — mit weniger Zoom oder weniger "
    "geöffneten Dateien erneut versuchen.":
        "There was not enough memory. Very large pages at high zoom are the "
        "most common cause — try again with less zoom, or fewer files open.",
    "Auf dem Datenträger ist kein Platz mehr frei.":
        "The disk is full.",
    "Der Zugriff wurde vom Betriebssystem verweigert. Meist ist das Ziel "
    "schreibgeschützt, gehört einem anderen Benutzer, oder die Datei ist "
    "in einem anderen Programm geöffnet.":
        "The operating system refused access. Usually the target is "
        "read-only, belongs to another user, or the file is open in another "
        "program.",
    "{p0} wurde nicht gefunden. Dieses Programm wird separat installiert — "
    "siehe README, Abschnitt Requirements.":
        "{p0} was not found. It is installed separately — see the README, "
        "Requirements section.",
    "Ein benötigtes Python-Paket fehlt oder lässt sich nicht laden. "
    "requirements.txt nennt die Pakete, die installiert sein müssen.":
        "A required Python package is missing or will not load. "
        "requirements.txt lists the packages that must be installed.",
    "Die Datei war nicht mehr da. Sie wurde vermutlich verschoben, "
    "umbenannt oder gelöscht, während sie hier geöffnet war.":
        "The file was gone. It was probably moved, renamed or deleted while "
        "it was open here.",
    "Die PDF-Datei ist passwortgeschützt und kann ohne das Passwort nicht "
    "bearbeitet werden.":
        "The PDF is password-protected and cannot be edited without the "
        "password.",
    "Die PDF-Datei ist beschädigt oder entspricht nicht dem Standard. "
    "Andere Programme können sie trotzdem anzeigen — sie sind toleranter "
    "als die Bibliothek, die hier bearbeitet.":
        "The PDF is damaged, or does not follow the standard. Other programs "
        "may still display it — they are more tolerant than the library that "
        "edits it here.",
    "Ein Fenster-Element wurde benutzt, nachdem Qt es bereits gelöscht "
    "hatte. Das ist ein Fehler in dieser Anwendung, nicht an Ihrer Datei — "
    "der Bericht unten gehört in eine Fehlermeldung an die Entwickler.":
        "A window element was used after Qt had already deleted it. That is "
        "a bug in this application, not a problem with your file — the "
        "report below belongs in a bug report to the developers.",
    "Eine Verschachtelung war zu tief — bei PDFs mit sehr tief "
    "verschachtelten Strukturen kann das vorkommen.":
        "Something was nested too deeply — PDFs with very deeply nested "
        "structures can cause this.",
    "Der Absturzbericht verweist auf die Qt-Anbindung. "
    "Die genaue Ursache lässt sich daraus nicht sicher bestimmen.":
        "The crash report references the Qt bindings. Its exact cause cannot "
        "be determined from this alone.",
    "Der Absturzbericht verweist auf die PDF-Darstellung. "
    "Die genaue Ursache lässt sich daraus nicht sicher bestimmen.":
        "The crash report references PDF rendering. Its exact cause cannot "
        "be determined from this alone.",
    "Der Absturzbericht verweist auf Ghostscript. "
    "Die genaue Ursache lässt sich daraus nicht sicher bestimmen.":
        "The crash report references Ghostscript. Its exact cause cannot "
        "be determined from this alone.",

    # ── Sidebar ───────────────────────────────────────────────────────────────
    "Zurück zu den Werkzeugen": "Back to tools",
    "PDF/X (druckfertig, CMYK)": "PDF/X (press-ready, CMYK)",

    # ── Tool names (sidebar nav) ──────────────────────────────────────────────
    "Komprimieren": "Compress",
    "Zuschneiden / Skalieren": "Crop / Scale",
    "Seitenzahlen": "Page Numbers",
    "Graustufen": "Grayscale",
    "Formulare / Reduzieren": "Forms / Flatten",
    "OCR": "OCR",
    "OCR — Texterkennung": "OCR — Text Recognition",
    "Druckvorstufenprüfung": "Preflight Check",
    "Farbprofil / CMYK": "Color Profile / CMYK",

    # ── Manage panel ──────────────────────────────────────────────────────────
    "Seiten verwalten": "Manage Pages",
    "Seitenbereich": "Page range",
    "Seitenbereich eingeben und mit Enter bestätigen": "Enter a page range and press Enter",
    "z. B. 1, 3, 5-8": "e.g. 1, 3, 5–8",
    "Auswählen": "Select",
    "Auswahl umkehren": "Invert selection",
    "Hochformatseiten": "Portrait pages",
    "Querformatseiten": "Landscape pages",
    "Ungerade Seiten": "Odd pages",
    "Gerade Seiten": "Even pages",
    "Jede n-te Seite …": "Every Nth page…",
    "Seitenabstand": "Page interval",
    "Anwenden": "Apply",
    "Seitenausrichtung wird geprüft …": "Checking page orientation…",
    "Keine passenden Seiten.": "No matching pages.",
    "Bearbeiten": "Edit",
    "Wiederholen (Strg+Y)": "Redo (Ctrl+Y)",
    "Leere Seite nach der Auswahl einfügen": "Insert blank page after the selection",
    "Alle auswählen  (Strg+A)": "Select all  (Ctrl+A)",
    "Auswahl aufheben  (Strg+D)": "Deselect all  (Ctrl+D)",
    "Thumbnails verkleinern": "Smaller thumbnails",
    "Thumbnails vergrößern": "Larger thumbnails",
    "Auswahl 90° gegen den Uhrzeigersinn drehen": "Rotate selection 90° counter-clockwise",
    "Auswahl 90° im Uhrzeigersinn drehen": "Rotate selection 90° clockwise",
    "Löschen  (Entf)": "Delete  (Del)",
    "Einfügen  (Strg+V)": "Paste  (Ctrl+V)",
    "Als neuen Tab öffnen": "Open as new tab",
    "Datei, Einstellungen, Hilfe": "File, Settings, Help",
    "Tab schließen": "Close tab",
    "1 Seite": "1 page",
    "1 Datei": "1 file",
    "Kopieren: {p0}": "Copy: {p0}",
    "Speichern unter…": "Save as…",
    "{p0} Seite(n) in einem neuen Tab öffnen.": "Open {p0} page(s) in a new tab.",
    "Sollen die Seiten hier ebenfalls bleiben?": "Should the pages also stay here?",
    "Kopieren  (hier behalten)": "Copy  (keep here)",
    "Verschieben  (hier entfernen)": "Move  (remove here)",
    "{p0} Seite(n) in neuen Tab verschoben.": "Moved {p0} page(s) into a new tab.",
    "Standardwerte wiederherstellen": "Restore defaults",
    "Nur diesen Bereich zurücksetzen": "Reset this section only",
    "Speichern": "Save",

    # ── Print dialog ──────────────────────────────────────────────────────────
    "Drucken": "Print",
    "Lange Seite (Buch)": "Long edge (book)",
    "Kurze Seite (Notizblock)": "Short edge (notepad)",
    "  Drucken  ": "  Print  ",

    # ── Print dialog (full) ─────────────────────────────────────────────────────
    "Drucker": "Printer",
    "Kopien": "Copies",
    "Als Bitmap": "As bitmap",
    "Alle  (1 – {n})": "All  (1 – {n})",
    "Aktuelle": "Current",
    "Bereich": "Range",
    "Umgekehrt": "Reverse",
    "Dokument": "Document",
    "Dokument und Markierungen": "Document and Markups",
    "Ausgewählte Stempel oder Markierungen konnten nicht für den Druck übernommen werden.":
        "Some selected stamps or markups could not be included in the print job.",
    "Der ausgewählte Seiteninhalt konnte nicht für den Druck vorbereitet werden.":
        "The selected page content could not be prepared for printing.",
    "Dokument und Stempel": "Document and Stamps",
    "Nur Formularfelder": "Form fields only",
    "Größe": "Size",
    "Poster": "Poster",
    "Mehrere": "Multiple",
    "Broschüre": "Booklet",
    "Fach: Standard": "Tray: Default",
    "Beidseitig": "Two-sided",
    "Kachel-Skalierung": "Tile scale",
    "Überlappung": "Overlap",
    "Schnittmarken": "Cut marks",
    "Kachel beschriften": "Label tiles",
    "Seiten / Bogen": "Pages / sheet",
    "Reihenfolge": "Order",
    "Horizontal": "Horizontal",
    "Horizontal umgekehrt": "Horizontal reversed",
    "Vertikal": "Vertical",
    "Vertikal umgekehrt": "Vertical reversed",
    "Seitenrahmen": "Page border",
    "Automatisch drehen": "Auto-rotate",
    "Bogen": "Sheets",
    "Seite(n)": "page(s)",
    "Bindung": "Binding",
    "Beide Seiten": "Both sides",
    "Nur Vorderseite": "Front side only",
    "Nur Rückseite": "Back side only",
    "Links": "Left",
    "Rechts": "Right",
    "Blätter": "Sheets",
    "bis": "to",
    "Bogen {p0} / {p1}": "Sheet {p0} / {p1}",
    "Poster · {pct} % · {n} Blatt ({cols} × {rows})":
        "Poster · {pct} % · Sheets: {n} ({cols} × {rows})",
    " · Raster {cols} × {rows}": " · Grid {cols} × {rows}",
    " · Automatisch gedrehte Seiten: {n}": " · Pages auto-rotated: {n}",
    " · Keine Drehung erforderlich": " · No rotation needed",
    " · Überlappung {ov} mm": " · Overlap {ov} mm",
    " · Überlappung {ox} × {oy} mm": " · Overlap {ox} × {oy} mm",
    " · Druckbereich {margin:g} mm": " · Printable area {margin:g} mm",
    "{n} Seiten / Bogen · {order}": "{n} pages / sheet · {order}",
    "Broschüre · Bindung {bind}": "Booklet · Binding {bind}",
    "z.B.  1-3, 5, 7-9": "e.g.  1-3, 5, 7-9",
    "Feste Größe": "Fixed size",
    "Automatisch": "Automatic",
    "Benutzerdefiniert…": "Custom…",
    "Wie im Drucker eingestellt": "As set on the printer",
    "Name": "Name",
    "Hinzufügen": "Add",
    "Papier im Schacht: {p0}": "Paper in the tray: {p0}",
    "Papier wie im Drucker eingestellt": "Paper as set on the printer",
    "Achtung: Der Ausdruck wird anders aussehen als die Vorschau "
    "— die Schriften {p1} sind nicht eingebettet. „Als Bitmap "
    "drucken“ druckt genau das, was die Vorschau zeigt.":
        "Warning: the print will not look like the preview — the fonts {p1} "
        "are not embedded. “Print as bitmap” prints exactly what the preview "
        "shows.",
    "Achtung: Der Ausdruck wird anders aussehen als die Vorschau. "
    "Die Schriften der Datei überstehen den Druckweg nicht. "
    "„Als Bitmap drucken“ druckt genau das, was die Vorschau "
    "zeigt.":
        "Warning: the print will not look like the preview. This file's "
        "fonts do not survive the print path. “Print as bitmap” prints "
        "exactly what the preview shows.",
    "Drucker werden geladen…": "Loading printers…",
    "Drucker-Standardeinstellungen werden geladen…": "Loading printer defaults…",
    "In PDF drucken": "Print to PDF",
    "PDF wird geschrieben…": "Writing the PDF…",
    "PDF gespeichert ({pages} Seite(n)): {path}":
        "PDF saved ({pages} page(s)): {path}",
    "PDF gespeichert ({pages} Bogen): {path}":
        "PDF saved ({pages} sheets): {path}",
    "Fertig — PDF gespeichert.": "Done — PDF saved.",
    "Ungültiger Seitenbereich — bitte Zahlen zwischen 1 und {n} eingeben.":
        "Invalid page range — please enter numbers between 1 and {n}.",
    "Kein gültiger Seitenbereich für {n}-seitige Datei.":
        "No valid page range for a {n}-page file.",
    "Bitte einen Seitenbereich eingeben (z. B. 1-3, 5).":
        "Please enter a page range (e.g. 1-3, 5).",
    "Keine Seiten ausgewählt.": "No pages selected.",
    "Kein Drucker verfügbar.": "No printer available.",
    "Fehler: PDF ist passwortgeschützt — bitte zuerst entsperren.":
        "Error: PDF is password-protected — please unlock it first.",
    "Sende {n} Seite(n) an »{name}«…": "Sending {n} page(s) to »{name}«…",
    "Poster: {n} Kachel(n)…": "Poster: {n} tile(s)…",
    "Mehrere: {n} Bogen…": "Multiple: {n} sheet(s)…",
    "Broschüre: {n} Bogen…": "Booklet: {n} sheet(s)…",
    "Druckauftrag wird vorbereitet…": "Preparing print job…",
    "Druckauftrag abgebrochen.": "Print job cancelled.",
    "Poster, Mehrere und Broschüre benötigen ein bekanntes "
    "Papierformat. Bitte eine Papiergröße wählen.":
        "Poster, Multiple and Booklet require a known paper size. "
        "Choose a paper size.",
    "Die Vorschau ist noch nicht bereit. Bitte warten, bis alle "
    "Seiteninformationen geladen sind, oder den angezeigten Fehler "
    "beheben.":
        "The preview is not ready. Wait until all page information has "
        "loaded, or fix the displayed error.",
    "Der Druckauftrag wird bereits übergeben und kann nicht "
    "mehr abgebrochen werden.":
        "The print job is already being handed off and can no longer be cancelled.",
    "Druckfehler: Die Übergabe an den Drucker "
    "ist nicht bestätigt. Bitte die Druckerwarteschlange "
    "prüfen, bevor der Auftrag erneut gesendet wird.\n":
        "Print error: handoff to the printer is unconfirmed. "
        "Check the print queue before sending the job again.\n",
    "Für diese Anordnung wird ein bekanntes Papierformat benötigt. "
    "Bitte eine Papiergröße wählen.":
        "This layout requires a known paper size. Choose a paper size.",
    "Seite {page} kann nicht in der Vorschau dargestellt werden. "
    "Der Druck ist bis zur Klärung gesperrt. {error}":
        "Page {page} cannot be shown in the preview. "
        "Printing is blocked until this is resolved. {error}",
    "Seiteninformationen werden geladen…": "Loading page information…",
    "Für die ausgewählte Anordnung gibt es keine Blätter.":
        "The selected layout has no sheets.",
    "Bilddaten konnten nicht gelesen werden.": "Image data could not be read.",
    "Fortschritt des Druckauftrags": "Print job progress",
    "Druckbögen werden aufgebaut…": "Building print sheets…",
    "Seite {page} ({position}/{total})": "Page {page} ({position}/{total})",
    "Bogen {page} ({position}/{total})": "Sheet {page} ({position}/{total})",
    "Seite wird zusammengestellt…": "Collecting page…",
    "Seitenlayout wird angewendet…": "Applying page layout…",
    "Ghostscript: Seite wird normalisiert…": "Ghostscript: normalising page…",
    "Seite wird gerendert…": "Rendering page…",
    "Seitenbild wird für die Ausgabe vorbereitet…": "Preparing page image for output…",
    "Seite wird in die PDF-Datei geschrieben…": "Writing page to PDF…",
    "Seite wird an den Drucker übergeben…": "Sending page to printer…",
    "GS-Pfad fehlgeschlagen — Versuche Qt-Fallback…":
        "GS path failed — trying Qt fallback…",
    "Druckauftrag nicht gesendet": "Print job not sent",
    "Druckauftrag nicht bestätigt": "Print job unconfirmed",
    "PDF nicht gespeichert": "PDF not saved",
    "Zurück zum Druckdialog": "Back to print settings",
    "Druckereigenschaften nicht verfügbar": "Printer properties unavailable",
    "Die Druckereigenschaften lassen sich nicht öffnen. "
    "Bitte prüfen, ob der Drucker noch installiert ist.":
        "Could not open printer properties. Check whether the printer is still installed.",
    "Die geöffnete PDF kann nicht überschrieben werden. "
    "Bitte beim Drucken einen anderen Dateinamen wählen.":
        "The open PDF cannot be overwritten. Choose another filename when printing.",
    "Bitte zuerst am Drucker oder in der Druckerwarteschlange prüfen, "
    "ob der Auftrag angekommen ist. Sonst wird vielleicht doppelt gedruckt.":
        "Check the printer or print queue first to see whether the job arrived. "
        "Sending it again could print it twice.",
    "Die PDF enthält eine fehlerhafte Liste von Anmerkungen. "
    "Bitte eine korrigierte PDF anfordern.":
        "The PDF has a malformed list of annotations. Ask for a corrected PDF.",
    "Seite {page}: {reason}": "Page {page}: {reason}",
    "Druckfehler:": "Print error:",
    "Seiten zusammenstellen… ({count})": "Collecting pages… ({count})",
    "Ghostscript: Normalisierung und Skalierung…":
        "Ghostscript: normalising and scaling…",
    "Sende an Drucker…": "Sending to printer…",
    "Keine Seiten konnten gelesen werden (Datei beschädigt?).":
        "No pages could be read (file corrupted?).",
    "Rendere Seite {i} / {total}…": "Rendering page {i} / {total}…",
    "Keine Seiten konnten gerendert werden.": "No pages could be rendered.",
    "Formularfelder konnten nicht für den Druck übernommen werden.":
        "Form fields could not be prepared for printing.",
    "Der gewählte Papierschacht benötigt den CUPS-Druckpfad (lp).":
        "The selected paper tray requires the CUPS print path (lp).",
    "Drucker »{name}« ist nicht verfügbar.": "Printer “{name}” is unavailable.",
    "Neue Druckseite konnte nicht begonnen werden.": "Could not start a new print page.",
    "Druckauftrag konnte nicht abgeschlossen werden.": "Could not finish the print job.",
    "Graustufen-PDF benötigt Ghostscript (gs).": "Grayscale PDF output requires Ghostscript (gs).",
    "Ghostscript (gs) konnte das Graustufen-PDF nicht erstellen.":
        "Ghostscript (gs) could not create the grayscale PDF.",
    "QPainter konnte nicht gestartet werden.": "QPainter could not be started.",
    "Qt-Druckfehler: {e}": "Qt print error: {e}",
    "Re-centre: keine Seiten.": "Re-centre: no pages.",
    "Druckauftrag gesendet: {pages} {unit} × {copies} Kopie(n) "
    "= {total} Blatt.":
        "Print job sent: {pages} {unit} × {copies} copy/copies = {total} sheet(s).",
    "Druckauftrag gesendet: {impressions} Druckseiten auf {total} "
    "Blatt ({pages} {unit} × {copies} Kopie(n), beidseitig).":
        "Print job sent: {impressions} printed sides on {total} physical "
        "sheet(s) ({pages} {unit} × {copies} copy/copies, duplex).",
    "  (Übersprungen: S. {skipped})": "  (Skipped: p. {skipped})",
    "  (Nicht lesbar, nicht gedruckt: S. {dropped})":
        "  (Unreadable — not printed: p. {dropped})",
    "Fertig — an Drucker gesendet.": "Done — sent to printer.",

    # ── Manage panel / save & split dialogs / main buttons ──────────────────────
    "Zuerst Seiten auswählen.": "Select pages first.",
    "Auswahl speichern als": "Save selection as",
    "Zielordner wählen": "Choose target folder",
    "Seite(n) gespeichert.": "page(s) saved.",
    "Bitte eine andere Zieldatei als die Quelldatei wählen.": "Please choose a destination other than the source file.",
    "Dateien erstellt": "files created",
    "Wie viele Seiten pro Datei?": "How many pages per file?",

    # ── Tools: grayscale / N-Up / imposition / CMYK / workers ───────────────────
    "Vorgang läuft bereits — bitte warten.": "Operation already running — please wait.",
    "Keine PDF geöffnet": "No PDF open",
    "Datei nicht mehr auffindbar": "File no longer found",
    "Die Datei ist nicht mehr auffindbar:\n{p0}\n\n"
    "Sie wurde verschoben, umbenannt oder gelöscht — oder das "
    "Laufwerk ist nicht mehr verbunden. Die Seitenansicht zeigt "
    "noch den letzten Stand; zum Weiterarbeiten die Datei wieder "
    "verfügbar machen und neu öffnen.":
        "The file can no longer be found:\n{p0}\n\n"
        "It has been moved, renamed or deleted — or its drive is no longer "
        "connected. The page view still shows the last state; to carry on, "
        "make the file available again and reopen it.",
    "Seite": "Page",
    "Blatt": "Sheet",
    "Blatt {p0} / {p1}": "Sheet {p0} / {p1}",
    "{p0} Seiten  ·  {p1} ausgewählt": "{p0} pages  ·  {p1} selected",
    "{p0} Dateien  ·  {p1} ausgewählt": "{p0} files  ·  {p1} selected",
    "Seitenzahl: {p0}": "Page number: {p0}",
    "Seitenzahl: übersprungen": "Page number: skipped",
    "{p0}×{p1} = {p2} Plätze": "{p0}×{p1} = {p2} slots",
    "Schreibe Datei …": "Writing file …",
    "Seiten zusammenstellen …": "Collecting pages …",
    "rendert …": "rendering …",
    "Ghostscript: Graustufen-Konvertierung …": "Ghostscript: grayscale conversion …",
    "Graustufen-PDF speichern als": "Save grayscale PDF as",
    "Seite(n) konvertiert (vektorbasiert)": "page(s) converted (vector-based)",
    "Ghostscript (gs) nicht gefunden — für verlustfreie, vektorbasierte Graustufen erforderlich. Bitte 'ghostscript' installieren.":
        "Ghostscript (gs) not found — required for lossless, vector-based grayscale. Please install 'ghostscript'.",
    "Benutzerdefiniert (mm)": "Custom (mm)",
    "B": "W",
    "H": "H",
    "  Felder laden": "  Load fields",
    "CMYK-Profil:": "CMYK profile:",
    "Benannte Profile nutzen die passende .icc-Datei aus {p0} — fehlt sie, wird generisch konvertiert.":
        "Named profiles use the matching .icc file from {p0} — if it is missing, a generic conversion is used.",
    "V": "V",
    "Schnittmarken hinzufügen": "Add crop marks",
    "N-Up PDF speichern als": "Save N-Up PDF as",
    "Ränder zu groß — von der Seite bleibt nichts übrig.":
        "Margins too large — nothing left of the page.",

    # ── Static UI strings: menus, buttons, dialogs, merge/plugin panels ─────────
    "Trimwerk": "Trimwerk",
    "Deutsch": "Deutsch",
    "English": "English",
    "PDF (*.pdf)": "PDF (*.pdf)",
    "Python-Dateien (*.py)": "Python files (*.py)",
    "Datei öffnen": "Open file",
    "PDF(s) einfügen": "Insert PDF(s)",
    "Extrahieren als": "Extract as",
    "Speichern als": "Save as",
    "Gehe zu Seite": "Go to page",
    "Kopieren": "Copy",
    "Alles auswählen": "Select all",
    "Anpassen": "Fit",
    "Verkleinern": "Shrink",
    "Inhalt wird beschnitten": "Content will be clipped",
    "Seite 1 / 1": "Page 1 / 1",
    "Masse: —": "Size: —",
    "Farbprofil: —": "Color profile: —",
    "Farbprofil: …": "Color profile: …",
    "Leere Seite eingefügt.": "Blank page inserted.",
    "Nichts zum Einfügen.  Zuerst Strg+C.": "Nothing to paste.  Press Ctrl+C first.",
    "Nichts zum Rückgängig.": "Nothing to undo.",
    "Rückgängig.  Strg+Y = Wiederholen.": "Undone.  Ctrl+Y = Redo.",
    "Nichts zum Wiederholen.": "Nothing to redo.",
    "Wiederholt.": "Redone.",
    "OCR läuft …": "OCR running …",
    "Fertig.": "Done.",
    "Fehler.": "Error.",
    "z.B. Seite ": "e.g. page ",
    "z.B.  / {gesamt}": "e.g.  / {gesamt}",
    # Merge / multi-open panels
    "Dateien auswählen": "Select files",
    "Nur PDF-Dateien": "PDF files only",
    "Dateien, die umgewandelt werden": "Files to be converted",
    "Weiter nach vorn": "Move forward",
    "Weiter nach hinten": "Move back",
    "Sortieren": "Sort",
    "Umkehren": "Reverse",
    "Aus der Liste nehmen": "Remove from the list",
    "Kopierte Dateien": "Copied files",
    "Zusammenführen": "Merge",
    "Alle Dateien in dieser Reihenfolge zu einem Dokument verbinden (Eingabe)": "Join all files in this order into one document (Enter)",
    "Einzeln öffnen": "Open separately",
    "Jede Datei in einem eigenen Tab öffnen": "Open every file in a tab of its own",
    "Tab schließen, nichts öffnen": "Close the tab, open nothing",
    "Weitere Dateien": "More files",
    "Weitere Dateien …": "More files …",
    "nach dem Umwandeln": "after converting",
    "Nach Name": "By name",
    "Nach Datum": "By date",
    "Nach Art": "By type",
    "Art": "Type",
    "Dateien werden umgewandelt …": "Converting files …",
    "{p0}, wird umgewandelt": "{p0}, will be converted",
    "1 wird umgewandelt": "1 to be converted",
    "{p0} werden umgewandelt": "{p0} to be converted",
    "Umwandeln abgebrochen. Die Liste ist unverändert.": "Conversion stopped. The list is unchanged.",
    "Die Datei oder ihr Ordner ist schreibgeschützt.": "The file or its folder is write-protected.",
    "Auf dem Laufwerk ist kein Platz mehr.": "There is no space left on the drive.",
    "Der Ordner ist nicht mehr da, oder das Laufwerk ist nicht verbunden.": "The folder is gone, or the drive is not connected.",
    "Ohne Speichern gehen sie beim Schließen verloren.": "Without saving they are lost on closing.",
    "Ohne Speichern gehen die Änderungen verloren.": "Without saving the changes are lost.",
    "Eine Datei ließ sich nicht umwandeln": "One file could not be converted",
    "{p0} Dateien ließen sich nicht umwandeln": "{p0} files could not be converted",
    "Zurück zur Liste": "Back to the list",
    "Die übrigen öffnen": "Open the others",
    "Änderungen an „{name}“ speichern?": "Save the changes to “{name}”?",
    "Nicht mehr fragen": "Don’t ask again",
    "Beim Schließen geänderter Dokumente": "When closing modified documents",
    "Jedes Mal fragen": "Ask every time",
    "Immer speichern": "Always save",
    "Nie speichern": "Never save",
    "Ungespeicherte Änderungen gehen auch beim Beenden verloren.": "Unsaved changes are lost even when quitting.",
    "Nicht speichern": "Do not save",
    "{p0} Dokumente sind nicht gespeichert": "{p0} documents are not saved",
    "Alle speichern": "Save all",
    "Nur die andere öffnen": "Open only the other one",
    "Ohne sie zusammenführen": "Merge without them",
    "Die bisherige Datei ist unverändert, die Änderungen sind hier noch offen.": "The previous file is unchanged, and the changes are still open here.",
    "„{name}“ wurde nicht gespeichert": "“{name}” was not saved",
    "Die Datei existiert nicht mehr:\n{p0}": "The file no longer exists:\n{p0}",
    "Passwort": "Password",
    "Wird umgewandelt …": "Converting …",
    "Trimwerk braucht es nur zum Öffnen und speichert es nicht.": "Trimwerk only needs it to open the file and does not store it.",
    "Die Datei lässt sich nicht öffnen": "The file cannot be opened",
    "Sie ist beschädigt oder kein gültiges PDF. Am besten die Datei noch einmal schicken lassen.": "It is damaged or not a valid PDF. It is best to have the file sent again.",
    "Die Datei ließ sich nicht umwandeln": "The file could not be converted",
    "Sie wurde verschoben, umbenannt oder gelöscht, oder das Laufwerk ist nicht verbunden.": "It was moved, renamed or deleted, or the drive is not connected.",
    "Datei suchen …": "Find the file …",
    "Erneut versuchen": "Try again",
    "Das Passwort stimmt nicht.": "The password is not correct.",
    "Immer noch nicht gefunden.": "Still not found.",
    "Papierformate…": "Paper sizes…",
    "Sprache…": "Language…",
    "Einstellungen gespeichert.": "Settings saved.",
    "Farbschema": "Colour scheme",
    "PDF-Seitenrahmen anzeigen": "Show PDF page boxes",
    "Blättern": "Turning pages",
    "Seiten im Hintergrund vorbereiten": "Prepare pages in the background",
    "Seitenspeicher": "Page memory",
    "Höchstens": "At most",
    "PDF/X-Standard": "PDF/X standard",
    "Für moderne Druckmaschinen. Transparenz bleibt erhalten.": "For modern presses. Transparency is kept.",
    "Für ältere Systeme. Seiten mit Transparenz werden zu Bildern, auch Schrift und Vektoren darauf.": "For older systems. Pages with transparency become images, including the text and vectors on them.",
    "Druckbedingung": "Printing condition",
    "Bildauflösung": "Image resolution",
    "Kein ICC-Profil nötig.": "No ICC profile needed.",
    "Eigene Formate": "Your own sizes",
    "Name des neuen Formats": "Name of the new size",
    "Programmstart": "Start",
    "Letzte Datei automatisch öffnen": "Open the last file automatically",
    "Gespeichert. Die Sprache wechselt beim nächsten Start.": "Saved. The language changes at the next start.",
    "Zeichnet Endformat und Beschnitt als farbige Linien über die Seite. Gedruckt werden sie nicht.": "Draws trim size and bleed as coloured lines over the page. They are not printed.",
    "Die nächsten Seiten sind dann schon fertig, wenn weitergeblättert wird.": "The next pages are then ready by the time you turn to them.",
    "Mehr Speicher hält mehr Seiten bereit. Bei großen Dokumenten muss Trimwerk sie dann seltener neu zeichnen.": "More memory keeps more pages ready. Trimwerk then has to redraw large documents less often.",
    "Bilder darüber werden beim Export verkleinert, kleinere bleiben, wie sie sind. PDF/X-3 wandelt Seiten mit Transparenz in dieser Auflösung um. Höher heißt größere Dateien und längeres Warten.": "Images above this are reduced on export, smaller ones stay as they are. PDF/X-3 converts pages with transparency at this resolution. Higher means larger files and longer waiting.",
    "Profil installieren?": "Install the profile?",
    "Angehakte Formate stehen in allen Werkzeugen und beim Drucken zur Auswahl.": "Ticked sizes are offered in every tool and when printing.",
    "Eine neue Sprache gilt ab dem nächsten Start von Trimwerk.": "A new language applies from the next start of Trimwerk.",
    "Geändert, noch nicht gespeichert": "Changed, not saved yet",
    "≈ {p0} GB — etwa {p1} Seiten üblicher Größe": "≈ {p0} GB — about {p1} pages of usual size",
    "Noch keine.": "None yet.",
    "Profil installiert: {p0}": "Profile installed: {p0}",
    "Profil fehlt ({p0}). Bis es installiert ist, exportiert Trimwerk mit generischem CMYK und vermerkt das im Bericht.": "Profile missing ({p0}). Until it is installed, Trimwerk exports with generic CMYK and notes that in the report.",
    "„{p0}“ wird als Profil für {p1} eingerichtet und gilt sofort.": "“{p0}” is set up as the profile for {p1} and applies at once.",
    "Installieren": "Install",
    "{p0} löschen": "Delete {p0}",
    "Rohbogen": "Untrimmed sheets",
    "Nordamerika": "North America",
    "Dateien öffnen": "Open files",
    "Keine Auswahl": "No selection",
    "{p0} Dateien": "{p0} files",
    # ── Open dialogs / supported formats ──────────────────────────────────────
    "Datei öffnen…": "Open File…",
    "Mehrere Dateien öffnen…": "Open Multiple Files…",
    "Mehrere Dateien öffnen": "Open Multiple Files",
    "Alle unterstützten Dateien": "All supported files",
    "Bilder": "Images",
    "Office & Text": "Office & Text",
    "Alle Dateien": "All files",
    "Datei nicht gefunden": "File not found",
    "Eine Datei kann nicht verarbeitet werden": "One file cannot be processed",
    "{p0} Dateien können nicht verarbeitet werden": "{p0} files cannot be processed",
    "Nehmen Sie die markierte Datei aus der Liste und versuchen Sie es erneut.":
        "Remove the marked file from the list and try again.",
    "Nehmen Sie die markierten Dateien aus der Liste und versuchen Sie es erneut.":
        "Remove the marked files from the list and try again.",
    "Die Originale bleiben erhalten.": "The original files are kept.",
    "Umwandlung fehlgeschlagen": "Conversion failed",
    "Bitte die PDF zuerst mit dem Passwort öffnen und eine entsperrte Kopie hinzufügen.":
        "Open the PDF with its password first and add an unlocked copy.",
    "Die Datei enthält keine Seiten.": "The file has no pages.",
    "PDF nicht lesbar": "Unreadable PDF",
    "Weitere Dateien siehe Details.": "See Details for the other files.",
    "Format nicht unterstützt": "Format not supported",
    'Trimwerk kann "{p0}" nicht öffnen.': 'Trimwerk cannot open "{p0}".',
    "Ergebnis konnte nicht geöffnet werden": "Could not open result",
    "{p0}\n\n{p1}": "{p0}\n\n{p1}",
    # ── Plugin manager ────────────────────────────────────────────────────────
    "Plugin ist bereits installiert.": "Plugin is already installed.",
    "Plugin ersetzen?": "Replace plugin?",
    '"{p0}" ist bereits installiert. Ersetzen?': '"{p0}" is already installed. Replace it?',
    "Installation fehlgeschlagen": "Installation failed",
    "Installation fehlgeschlagen: {p0}": "Installation failed: {p0}",
    "Ordner konnte nicht geöffnet werden: {p0}\n{p1}":
        "Could not open folder: {p0}\n{p1}",
    # ── OCR ───────────────────────────────────────────────────────────────────
    "✓  tesseract  —  erzeugt durchsuchbare PDFs\n"
    "○  ocrmypdf fehlt  →  optional, bringt echtes Deskew "
    "und PDF/A:  pip install ocrmypdf --break-system-packages":
        "✓  tesseract  —  produces searchable PDFs\n"
        "○  ocrmypdf missing  →  optional, adds true deskew "
        "and PDF/A:  pip install ocrmypdf --break-system-packages",
    "✗  Kein OCR-Programm  →  {p0}":
        "✗  No OCR program  →  {p0}",
    "Sprachpakete: {p0}": "Language packs: {p0}",
    "Sprachpaket fehlt: {p0}\nVerfuegbar: {p1}\n"
    "Installation z.B.:  {p2}":
        "Language pack missing: {p0}\nAvailable: {p1}\n"
        "Install e.g.:  {p2}",
    "Das PDF enthält keine Seiten.": "This PDF has no pages.",
    "Die Datei ist beschädigt oder keine gültige PDF.\n{p0}":
        "This file is damaged or not a valid PDF.\n{p0}",
    "Zeitüberschreitung bei Seite {p0}.": "Timed out on page {p0}.",
    "Seite {p0}: {p1}": "Page {p0}: {p1}",
    "tesseract beendet mit Code {p0}": "tesseract exited with code {p0}",
    "OCR hat keine Seiten erzeugt.": "OCR produced no pages.",
    "OCR abgeschlossen ({p0}) — {p1} Seite(n) erkannt":
        "OCR complete ({p0}) — {p1} page(s) recognised",
    ", {p0} bereits mit Text übersprungen": ", {p0} already had text and were skipped",
    # The OCR language names used to live here as tr() keys — moved into
    # OcrPanel._LANG_NAMES as (German, English) pairs, since a language name
    # is not a sentence and collided here with the "Deutsch" menu item below.
    "Zuerst Dateien auswählen.": "Select files first.",
    "Zwischenablage ist leer.": "Clipboard is empty.",
    "Rückgängig.": "Undone.",
    "Wiederhergestellt.": "Redone.",
    "Nichts rückgängig zu machen.": "Nothing to undo.",
    "Nichts zu wiederholen.": "Nothing to redo.",
    "{p0} Datei(en) kopiert.": "{p0} file(s) copied.",
    "{p0} Datei(en) eingefügt.": "{p0} file(s) pasted.",
    "Auswahl speichern als ({p0} Seiten)": "Save selection as ({p0} pages)",
    "{p0} Seite(n) gespeichert als: {p1}": "{p0} page(s) saved as: {p1}",
    # Plugin manager
    "Plugin-Ordner öffnen": "Open plugin folder",
    "Plugin auswählen für Details...": "Select a plugin for details...",
    "Plugin installieren (.py)...": "Install plugin (.py)...",
    "Liste aktualisieren": "Refresh list",
    "  (keine Plugins installiert)": "  (no plugins installed)",
    "Plugin auswählen": "Select plugin",

    # ── Exceptions, tool status, combo items, section labels (final pass) ────────
    "Keine PDF geöffnet.\nÖffne zuerst eine PDF im Page Viewer (linke Seite).":
        "No PDF open.\nOpen a PDF in the Page Viewer first (left side).",
    "Die Datei konnte nicht geschrieben werden:\n{p0}\n\n{p1}":
        "The file could not be written:\n{p0}\n\n{p1}",
    "Die Datei konnte nicht geschrieben werden:\n{p0}":
        "The file could not be written:\n{p0}",
    "Diese PDF enthält keine Formularfelder.\n\"Felder laden\" zeigt, was ausfüllbar ist.":
        "This PDF has no form fields.\n\"Felder laden\" shows what can be filled in.",
    "Passwort erforderlich": "Password required",
    "Diese PDF ist passwortgeschützt.\nBitte zuerst entsperren (Passwort entfernen), dann erneut öffnen.":
        "This PDF is password-protected.\nPlease unlock it first (remove the password), then reopen.",
    "Lineale und Hilfslinien": "Rulers and guides",
    "Lineale": "Rulers",
    "Hilfslinien dieser Seite entfernen": "Clear guides on page",
    "Alle Hilfslinien entfernen": "Clear all guides",
    "Rückgängig (Strg+Z)": "Undo (Ctrl+Z)",
    "Ziehen: Hilfslinie für diese Seite · Umschalt+Ziehen: Hilfslinie für alle Seiten":
        "Drag: guide for this page · Shift+drag: guide for all pages",
    'PDF/X exportiert':
        'PDF/X exported',
    'Ghostscript: PDF/X-Konvertierung …':
        'Ghostscript: PDF/X conversion …',
    '(unbenannt)':
        '(unnamed)',
    'Die Ausgabe trägt keine PDF/X-Kennung.':
        'The output carries no PDF/X identifier.',
    'Die Ausgabe hat keinen Output-Intent.':
        'The output has no output intent.',
    'Der Output-Intent enthält kein ICC-Profil.':
        'The output intent contains no ICC profile.',
    'Ausgabebedingung: {p0}  ({p1})':
        'Output condition: {p0}  ({p1})',
    'PDF/X-Export abgeschlossen ({p0}).':
        'PDF/X export finished ({p0}).',
    "⚠  Profil '{p0}' nicht installiert — generisches CMYK eingebettet.\n   .icc-Datei nach {p1} legen.":
        "⚠  Profile '{p0}' is not installed — generic CMYK embedded.\n   Put the .icc file in {p1}.",
    'Ausgabebedingung: {p0}':
        'Output condition: {p0}',
    'Aufgelöste Ebenen (nicht in der Ausgabe): {p0}':
        'Resolved layers (not in the output): {p0}',
    'Seiten ohne TrimBox: {p0}':
        'Pages without a TrimBox: {p0}',
    'Seitenzahl stimmt nicht: {p0} statt {p1} — die Datei wurde nicht gespeichert.':
        'Page count does not match: {p0} instead of {p1} — the file was not saved.',
    'Export fehlgeschlagen: {p0}\nEinige Dateien konnten nicht wiederhergestellt werden:\n{p1}':
        'Export failed: {p0}\nSome files could not be restored:\n{p1}',
    'PDF/X-Export hat Seite(n) beschädigt: {p0} — die Datei wurde nicht gespeichert.':
        'The PDF/X export damaged page(s): {p0} — the file was not saved.',
    'Kein CMYK-ICC-Profil gefunden. PDF/X verlangt ein eingebettetes Ausgabeprofil.\n.icc-Datei nach {p0} legen.':
        'No CMYK ICC profile found. PDF/X requires an embedded output profile.\nPut the .icc file in {p0}.',
    "⚠  Profil '{p0}' nicht installiert — generische CMYK-Konvertierung verwendet.\n   .icc-Datei nach {p1} legen.":
        "⚠  Profile '{p0}' is not installed — generic CMYK conversion used.\n   Put the .icc file in {p1}.",
    'PDF/X exportieren':
        'Export PDF/X',
    'PDF/X wird erzeugt …':
        'Producing PDF/X …',
    'Ausgabebedingung ändern…':
        'Change output condition…',
    'Was die Datei mitbringt — Anschnitt, Schriften, Bildauflösung — zeigt „Druckvorstufenprüfung“.':
        'What the file brings with it — bleed, fonts, image resolution — is shown by “Druckvorstufenprüfung”.',
    '{p0}  (Profil fehlt — generisches CMYK)':
        '{p0}  (profile missing — generic CMYK)',
    'Der Beschnitt hat sich verändert auf Seite(n): {p0} — die Datei wurde nicht gespeichert.':
        'The trim geometry changed on page(s): {p0} — the file was not saved.',
    '{p0} ({p1})':
        '{p0} ({p1})',
    'Druckvorstufe':
        'Prepress',
    'Profil installieren…':
        'Install profile…',
    'ICC-Profil auswählen':
        'Choose an ICC profile',
    'Kein CMYK-Profil':
        'Not a CMYK profile',
    'Diese Datei ist kein CMYK-Profil ({p0}). Ein Profil in einem anderen Farbraum würde jeden Export falsch separieren.':
        'This file is not a CMYK profile ({p0}). A profile in another colour space would separate every export wrongly.',
    'unlesbar':
        'unreadable',
    'Druckvorstufe…':
        'Prepress…',
    'Anschnitt / Endformat (TrimBox)':
        'Bleed / trim size (TrimBox)',
    'Bildauflösung ausreichend':
        'Image resolution sufficient',
    'Ebenen (OCG) auflisten':
        'List layers (OCG)',
    'Anschnitt …':
        'Bleed …',
    'Schriften …':
        'Fonts …',
    'Bildauflösung …':
        'Image resolution …',
    'Alle Schriften eingebettet':
        'All fonts embedded',
    'Schriften nicht eingebettet: {p0}':
        'Fonts not embedded: {p0}',
    'Bildauflösung mindestens {p0} dpi':
        'Image resolution at least {p0} dpi',
    'Anschnitt: {p0} mm': 'Bleed: {p0} mm',
    'Anschnitt: {p0}–{p1} mm': 'Bleed: {p0}–{p1} mm',
    'Das eingebettete Ausgabeprofil ist nicht CMYK.':
        'The embedded output profile is not CMYK.',
    'Die Ausgabe enthält noch Ebenen (OCG).':
        'The output still contains layers (OCG).',
    'Die Ausgabe ist verschlüsselt.':
        'The output is encrypted.',
    'eingebettete Dateien':
        'embedded files',
    'Die Ausgabe enthält {p0}.':
        'The output contains {p0}.',
    'Transparenz wird reduziert — das dauert bei grossen Seiten …':
        'Flattening transparency — this takes a while on large pages …',
    'Rasterauflösung auf {p0} dpi begrenzt — bei dieser Seitengröße wäre ein höherer Wert für Betrachter nicht mehr lesbar.':
        'Raster resolution capped at {p0} dpi — at this page size a higher value would be unreadable to viewers.',
    'Transparenz (wird beim Export reduziert)':
        'Transparency (flattened on export)',
    'Transparenz …':
        'Transparency …',
    'Alle Farben in CMYK gegen das eingestellte Ausgabeprofil, alle Schriften eingebettet, Bilder auf Druckauflösung. Vektoren und Schrift bleiben scharf in jeder Größe. Das Ergebnis wird geprüft, bevor es gespeichert wird.':
        'All colour in CMYK against the configured output profile, all fonts embedded, images at press resolution. Vectors and type stay sharp at any size. The result is checked before it is saved.',
    '{p0}   ·   {p1}   ·   Bilder: {p2} dpi':
        '{p0}   ·   {p1}   ·   Images: {p2} dpi',
    'PDF/X-4 — moderne Pressen, Transparenz bleibt erhalten':
        'PDF/X-4 — modern presses, transparency preserved',
    'PDF/X-3 — ältere RIPs, Transparenz wird reduziert':
        'PDF/X-3 — older RIPs, transparency flattened',
    'Stopp':
        'Stop',
    'Wird abgebrochen …':
        'Stopping …',
    'Abgebrochen. Bitte prüfen, ob eine Ausgabedatei erstellt wurde.':
        'Stopped. Please check whether an output file was created.',
    'Bild {p0} / {p1} wird separiert …':
        'Separating image {p0} / {p1} …',
    'Bilder werden separiert …':
        'Separating images …',
    'Datei ist bereits {p0} — unverändert übernommen.':
        'The file is already {p0} — passed through unchanged.',
    'nicht lesbar':
        'not readable',
    'Wird konvertiert: {p0}':
        'Converting: {p0}',
    'Datei ist für {p0} separiert, eingestellt ist {p1}':
        'the file is separated for {p0}, the setting is {p1}',
    'Bilder mit bis zu {p0} dpi, Ziel sind {p1} dpi':
        'images up to {p0} dpi, the target is {p1} dpi',
    'Datei ist {p0}, gewünscht ist {p1}':
        'the file is {p0}, the target is {p1}',
    'unbenannt':
        'unnamed',
    'noch kein PDF/X':
        'not PDF/X yet',
    "Keine PDF geladen.": "No PDF loaded.",
    "OCR-Ausgabe hat eine unerwartete Seitenzahl.": "OCR output has an unexpected number of pages.",
    "pdftoppm hat kein Bild erzeugt (Code {p0}).": "pdftoppm did not produce an image (exit code {p0}).",
    "Eine oder mehrere Seiten konnten nicht gelesen werden.": "One or more pages could not be read.",
    "Keine Seiten ausgewählt": "No pages selected",
    "Kein Ausgabepfad angegeben.": "No output path specified.",
    "Keine Formularfelder gefunden.": "No form fields found.",
    "Starte ocrmypdf …": "Starting ocrmypdf …",
    "Prüfung abgeschlossen.": "Check complete.",
    "Ghostscript-Fehler": "Ghostscript error",
    "Unsicheres Verzeichnis für temporäre Dokumente: {p0}":
        "Unsafe temporary-document directory: {p0}",
    "Unsichere Zugriffsrechte für temporäre Dokumente: {p0}":
        "Unsafe temporary-document directory permissions: {p0}",
    "Für jeden Ghostscript-Seitenbereich muss eine Seitenzahl vorliegen.":
        "A page count is required for every Ghostscript chunk.",
    "Ghostscript-Seitenbereich {p0} enthält {p1} Seiten; erwartet wurden {p2}.":
        "Ghostscript chunk {p0} contains {p1} pages; expected {p2}.",
    "Seite {i} / {total}…": "Page {i} / {total}…",
    "Seiten analysieren …": "Analysing pages …",
    "Prüfung läuft …": "Checking …",
    "Formular wird ausgefüllt …": "Filling in the form …",
    "Formular wird reduziert …": "Flattening the form …",
    "Ghostscript: komprimiere …": "Ghostscript: compressing …",
    "Ghostscript: CMYK-Konvertierung …": "Ghostscript: converting to CMYK …",
    "Komprimiere Streams …": "Compressing streams …",
    "Prüfe Seiten …": "Checking pages …",
    "Komprimiere …": "Compressing …",
    "CMYK-Konvertierung …": "Converting to CMYK …",
    "Ghostscript hat keine Ausgabedatei erzeugt.": "Ghostscript produced no output file.",
    "Konvertierte Seiten prüfen …": "Verifying converted pages …",
    "Drucker-Standard": "Printer default",
    "  (Standard)": "  (default)",
    "Aktuelle Seite kann nicht ermittelt werden — bitte »Alle Seiten« oder einen Bereich wählen.":
        "Cannot determine the current page — please choose \u00abAll pages\u00bb or a range.",
    "Reduzieren hat Seiteninhalt entfernt — die Datei wurde nicht gespeichert. Bitte ohne 'Reduzieren' erneut speichern.":
        "Flattening removed page content — the file was not saved. Please save again without 'flatten'.",
    "Reduzieren hat die ausgefüllten Werte nicht ins Seitenbild übernommen — die Datei wurde nicht gespeichert. Bitte ohne 'Reduzieren' erneut speichern.":
        "Flattening did not transfer the filled-in values onto the page — the file was not saved. Please save again without 'flatten'.",
    "Komprimierung hat die Seitenzahl verändert ({p0} → {p1}) — Datei nicht gespeichert.":
        "Compression changed the page count ({p0} → {p1}) — file not saved.",
    "Komprimierung hat Seite(n) beschädigt: {p0} — Datei nicht gespeichert.":
        "Compression damaged page(s): {p0} — file not saved.",
    "ACHTUNG: {p0} Seite(n) wurden bei der Konvertierung beschädigt und blieben deshalb unverändert: {p1}":
        "WARNING: {p0} page(s) were damaged by the conversion and were therefore left unchanged: {p1}",
    "Prüfe Seite {p0} / {p1} …{p2}": "Verifying page {p0} / {p1} …{p2}",
    "Seite {p0} erneut versuchen …": "Retrying page {p0} …",
    "{p0} Seite(n) einzeln nachkonvertiert.": "{p0} page(s) re-converted individually.",
    "ACHTUNG: {p0} Seite(n) wurden bei der Konvertierung beschädigt und blieben deshalb unverändert farbig: {p1}":
        "WARNING: {p0} page(s) were damaged by the conversion and were therefore left unchanged, in colour: {p1}",
    "Nicht nur Schwarz auf Seite {p0}: Dort ist noch eine Farbe übrig, die nicht umgewandelt werden konnte.":
        "Not only black on page {p0}: a colour is left there that could not be converted.",
    "Text auf Farbseiten …": "Text on colour pages …",
    "Dieses Formular (XFA) lässt sich nicht umwandeln. Bitte zuerst als normale PDF drucken.":
        "This form (XFA) cannot be converted. Please print it to an ordinary PDF first.",
    "andere Größe": "different size",
    "Die digitale Unterschrift gilt für die neue Datei nicht mehr.":
        "The digital signature is not valid for the new file.",
    "Die Datei war PDF/X. Das Druckprofil ist noch darin, aber bitte neu als PDF/X exportieren, bevor sie in die Druckerei geht.":
        "The file was PDF/X. The print profile is still in it, but please export it as PDF/X again before it goes to the printer.",
    "Auf Seite {p0} wurde nur der Text geändert.": "On page {p0} only the text was changed.",
    "Auf Seite {p0} blieb Text, wie er war: Er hat ein Muster oder eine Farbe, die sich nicht sicher ändern lässt.":
        "On page {p0} some text stayed as it was: it has a pattern or a colour that cannot be changed safely.",
    "Schwarzer Text auf Seite {p0} ist nicht mehr ganz schwarz. Bitte vor dem Druck ansehen.":
        "Black text on page {p0} is no longer fully black. Please check it before printing.",
    "Ghostscript hat nach 15 Minuten nicht geantwortet und wurde abgebrochen. Die PDF ist vermutlich beschädigt oder sehr groß.":
        "Ghostscript did not respond within 15 minutes and was aborted. The PDF is probably damaged or very large.",
    "OCR hat keine Ausgabedatei erzeugt.": "OCR produced no output file.",
    "ocrmypdf beendet mit Code {p0}": "ocrmypdf exited with code {p0}",
    "Kein OCR-Programm gefunden.\nInstallation:  {p0}":
        "No OCR program found.\nInstallation:  {p0}",
    "PDF/X-4 braucht Ghostscript {p0} oder neuer, installiert ist {p1}. "
    "PDF/X-3 geht auch mit dieser Version.":
        "PDF/X-4 needs Ghostscript {p0} or newer, {p1} is installed. "
        "PDF/X-3 also works with this version.",
    "Ghostscript nicht gefunden.\nInstallation:  {p0}":
        "Ghostscript not found.\nInstallation:  {p0}",
    "Zusammengeführt": "Merged",
    "Mit Seitenzahlen": "With page numbers",
    "CMYK konvertiert": "CMYK converted",
    "Formular ausgefüllt": "Form filled",
    "Französisch": "French",
    "Sonderfarbe": "Spot color",
    "Standard (generisch) — universell, ohne ICC-Datei": "Standard (generic) — universal, without ICC file",
    "ISO Coated v2 (FOGRA39) — gestrichenes Papier, EU-Offset-Standard": "ISO Coated v2 (FOGRA39) — coated paper, EU offset standard",
    "PSO Coated v3 (FOGRA51) — modernes gestrichenes Papier, Premium-Offset": "PSO Coated v3 (FOGRA51) — modern coated paper, premium offset",
    "PSO Uncoated v3 (FOGRA52) — ungestrichenes/Naturpapier, Bücher & Briefbögen": "PSO Uncoated v3 (FOGRA52) — uncoated/natural paper, books & letterheads",
    "U.S. Web Coated (SWOP) v2 — US-Rollenoffset, Magazine (gestrichen)": "U.S. Web Coated (SWOP) v2 — US web offset, magazines (coated)",
    "Coated GRACoL 2006 — US-Bogenoffset, hochwertiges gestrichenes Papier": "Coated GRACoL 2006 — US sheet offset, high-quality coated paper",
    "PDF ist passwortgeschützt": "PDF is password-protected",
    "Gemischte Ausrichtungen": "Mixed orientations",
    "Keine Farbseiten erkannt": "No color pages detected",
    "Die Ausgabe hat keinen PDF/X-Output-Intent.": "The output has no PDF/X output intent.",
    "Das eingebettete Ausgabeprofil ist ungültig.": "The embedded output profile is invalid.",
    "Die Seitengröße für die Rasterung konnte nicht bestimmt werden.": "The page size for rasterization could not be determined.",
    "Die Seite ist für eine sichere Rasterung zu groß.": "The page is too large to rasterize safely.",
    "Die PDF/X-3-Ausgabe enthält Transparenz auf Seite(n): {p0}": "The PDF/X-3 output contains transparency on page(s): {p0}",
    "Farbraum: {p0}": "Color space: {p0}",
    "nicht erkennbar": "not recognizable",
    "Keine wirksamen Prüfungen ausgewählt.": "No applicable checks selected.",
    "Profil: {p0}  ({p1})": "Profile: {p0}  ({p1})",
    "Profil: Standard (generisch)": "Profile: Standard (generic)",
    "⚠  Gemischt (RGB + CMYK) — vor Profidruck vollständig in CMYK umwandeln.": "⚠  Mixed (RGB + CMYK) — convert fully to CMYK before professional printing.",
    "⚠  RGB — vor Profidruck in CMYK umwandeln.": "⚠  RGB — convert to CMYK before professional printing.",
    "ℹ  Farbraum nicht eindeutig erkennbar.": "ℹ  Color space not clearly recognizable.",
    "⚠  RGB-Farbräume sind in der Ausgabe noch vorhanden.": "⚠  RGB color spaces are still present in the output.",
    "⚠  Farbräume konnten nicht vollständig geprüft werden.": "⚠  Color spaces could not be checked completely.",
    "✓  Bei der Farbraumprüfung wurde kein RGB gefunden.": "✓  No RGB was found by the color space check.",
    "ℹ  Nicht alle Farbräume lassen sich eindeutig beurteilen.": "ℹ  Not all color spaces can be assessed conclusively.",
    "ℹ  CMYK erkannt; weitere Druckprüfungen bleiben nötig.": "ℹ  CMYK detected; further print checks are still needed.",
    "Farbraumprüfung der Ausgabe fehlgeschlagen.": "Checking the output color spaces failed.",
    "Ghostscript fehlt — {p0}": "Ghostscript is missing — {p0}",
    "Komprimiert": "Compressed",
    "Anmerkungen auf Seite {p0} konnten nicht geprüft werden.": "Annotations on page {p0} could not be checked.",
    "Seite {p0} enthält Anmerkungen oder Formularfelder. Die Tesseract-Ersatzmethode würde diese entfernen; bitte ocrmypdf verwenden oder sie vorher reduzieren oder entfernen.": "Page {p0} contains annotations or form fields. The Tesseract fallback would remove them; use ocrmypdf or flatten or remove them first.",
    "Eine zugeschnittene Seite enthält Anmerkungen oder Formularfelder. Bitte diese vor der OCR reduzieren oder entfernen.": "A cropped page contains annotations or form fields. Flatten or remove them before OCR.",
    "Die Standardsichtbarkeit der Ebenen ist nicht eindeutig.": "The default layer visibility is ambiguous.",
    "am Ende": "at the end",
    "Nicht unterstützt: {p0}": "Not supported: {p0}",
    "Verarbeite: {p0}": "Processing: {p0}",
    # Plugin manager
    "Installierte Plugins:": "Installed plugins:",
    "Installiert. Nach Neustart aktiv.": "Installed. Active after restart.",
    "Buttons oben verwenden.": "Use the buttons above.",
    "Plugin-Ordner:  {p0}": "Plugin folder:  {p0}",
    "Lege eine .py-Datei mit einer BasePanel-Unterklasse und PLUGIN_NAME in den Plugin-Ordner. Nach einem Neustart erscheint das Plugin in der Seitenleiste.":
        "Place a .py file with a BasePanel subclass and PLUGIN_NAME in the plugin folder. After a restart the plugin appears in the sidebar.",
    # Tool names, window controls, plugin subtitle (tr'd at use-site)
    "Schnittmarkenmuster": "Crop mark pattern",
    "Eckmarken mit Schnitthilfen (1 mm)": "Corner marks with 1 mm cutting guides",
    "Eckmarken mit Passkreuzen": "Corner marks with registration crosses",
    "Passkreuze außerhalb der BleedBox helfen, Vorder- und Rückseite zu vergleichen.":
        "Registration crosses outside the BleedBox help check front-to-back alignment.",
    "Schnittkontur für Lineal und Messer": "Cut outline for ruler and knife",
    "Vier durchgehende Linien im Abfallstreifen. An der Innenkante der Linie schneiden.":
        "Four continuous lines in the waste strip. Cut along the inside edge of each line.",
    "Für die Schnittkontur rund um die TrimBox mindestens 0,2 mm Platz lassen.":
        "Leave at least 0.2 mm around the TrimBox for the cut outline.",
    "Schnitthilfen liegen 1 mm außerhalb der TrimBox und können in den Anschnitt fallen.":
        "Cutting guides sit 1 mm outside the TrimBox and may fall inside the bleed.",
    "Für die Hilfslinien rund um die TrimBox mindestens 1,2 mm Platz lassen.":
        "Leave at least 1.2 mm around the TrimBox for the cutting guides.",
    "Ohne Auswahl werden alle Seiten angeordnet.": "With no selection, all pages are arranged.",
    "Reihenfolge der Quellseiten": "Source page order",
    "Spalten": "Columns",
    "Zeilen": "Rows",
    "Plugin-Manager": "Plugin Manager",
    "Minimieren": "Minimize",
    "Maximieren": "Maximize",
    "Schließen": "Close",
    "Technische Details": "Technical details",
    "Protokollordner öffnen": "Open log folder",
    "Plugin nicht installiert": "Plugin not installed",
    "Bitte die Zugriffsrechte für die Datei und den Plugin-Ordner prüfen.":
        "Check access permissions for the file and the plugin folder.",
    "Export fehlgeschlagen": "Export failed",
    "Die Dateien konnten nicht verschoben werden.": "Could not move the files.",
    "Die Seiten konnten nicht verschoben werden.": "Could not move the pages.",
    "Die Seiten konnten nicht kopiert werden.": "Could not copy the pages.",
    "„{name}“ lässt sich nicht öffnen. Bitte die Einstellungen prüfen "
    "und das Werkzeug erneut ausführen.":
        "Could not open “{name}”. Check the settings and run the tool again.",
    "Details": "Details",
    "Meldung schließen": "Dismiss message",
    "Wird ausgeführt …": "Working …",
    # The line below a tool's name in the list.
    "Seiten für Hefte anordnen": "Arrange pages for booklets",
    "Auf jede Seite stempeln": "Stamp on every page",
    "Scans durchsuchbar machen": "Make scans searchable",
    "Felder ausfüllen und einbetten": "Fill in and embed fields",
    "Auf Drucktauglichkeit prüfen": "Check whether it can be printed",
    "Profil prüfen und umwandeln": "Check and convert the profile",
    "Farbseiten umwandeln": "Convert colour pages",
    "PDF/X, TIFF, Word und mehr": "PDF/X, TIFF, Word and more",
    "Dateigröße verringern": "Reduce the file size",
    "Eigene Werkzeuge verwalten": "Manage your own tools",
    # Page manager and its greyscale side
    "Jede": "Every", ". Seite": "th page",
    "Strg+C": "Ctrl+C", "Strg+X": "Ctrl+X", "Strg+V": "Ctrl+V", "Entf": "Del",
    "Einfügen ": "Insert",
    "Kopierte Seiten": "Copied pages",
    "Leere Seite": "Blank page",
    "Löschen": "Delete",
    "Aus Datei(en) …": "From file(s) …",
    "Ausgeben": "Output",
    "In einzelne Dateien …": "Into separate files …",
    "In einzelne Dateien": "Into separate files",
    "Auswahl als PDF …": "Selection as PDF …",
    "Auswahl in neuem Tab": "Selection in a new tab",
    "nach der Auswahl": "after the selection",
    "ganzes Dokument": "whole document",
    "Umwandeln …": "Convert …",
    "Farbseiten": "Colour pages",
    "Graustufenseiten": "Grayscale pages",
    "keine": "none",
    "schon grau": "already grey",
    "Seiten {p0} blieben farbig: Beim Umwandeln wären sie beschädigt worden.":
        "Pages {p0} stayed in colour: converting would have damaged them.",
    "Seite {p0} blieb farbig: Beim Umwandeln wäre sie beschädigt worden.":
        "Page {p0} stayed in colour: converting would have damaged it.",
    "Keine Seite wurde geändert.":
        "No page was changed.",
    "Auf {p0} Farbseiten wurde nur der Text geändert.":
        "On {p0} colour pages only the text was changed.",
    "Auf 1 Farbseite wurde nur der Text geändert.":
        "On 1 colour page only the text was changed.",
    "{p0} Seiten sind jetzt grau.":
        "{p0} pages are grey now.",
    "1 Seite ist jetzt grau.":
        "1 page is grey now.",
    "{p0} %": "{p0}%",
    "Schwarzer Text kann hier aus mehreren Farben gemischt sein.":
        "Black text may be mixed from several colours here.",
    "Schwarzen Text rein schwarz": "Black text in pure black",
    "Schwarzer und fast schwarzer Text druckt nur mit Schwarz. Alles andere bleibt farbig.":
        "Black and nearly black text prints with black only. Everything else stays in colour.",
    "Auch schwarze Linien rein schwarz": "Black lines in pure black too",
    "Schwarzer Text und dünne schwarze Linien drucken nur mit Schwarz. Alles andere bleibt farbig.":
        "Black text and thin black lines print with black only. Everything else stays in colour.",
    "Jeden Text in Graustufen": "All text in greyscale",
    "Auch farbiger Text wird grau. Bilder und Flächen bleiben farbig.":
        "Coloured text turns grey too. Images and areas stay in colour.",
    "Text auf Farbseiten": "Text on colour pages",
    "Schwarz über Farbe drucken (Offset)": "Print black over colour (offset)",
    "Für Offsetdruck: So entstehen keine hellen Ränder um die Buchstaben, wenn die Farben nicht genau übereinander liegen.":
        "For offset printing: no light edges appear around the letters when the colours are not exactly on top of each other.",
    "Helligkeit der Bilder": "Brightness of images",
    "Dunkler": "Darker",
    "Heller": "Lighter",
    "Original zum Vergleich zeigen": "Show the original to compare",
    "Ergebnis zeigen": "Show the result",
    "Original vor dem Umwandeln": "Original before converting",
    "Text wird gesucht …": "Looking for text …",
    "Zeigen": "Show",
    "immer grau, Text blass": "always grey, pale text",
    "wird grau, Text blass": "turns grey, pale text",
    "wird grau, {p0} % Farbe": "turns grey, {p0}% colour",
    "immer farbig, Text grau": "always colour, text grey",
    "farbig, Text grau": "colour, text grey",
    "immer farbig, Text schwarz": "always colour, text black",
    "farbig, Text schwarz": "colour, text black",
    "farbig, nur Text": "colour, only text",
    "bleibt farbig, {p0} %": "stays colour, {p0}%",
    "1 Seite wird grau.": "1 page turns grey.",
    "{p0} Seiten werden grau.": "{p0} pages turn grey.",
    "Auf 1 Farbseite ändert sich nur der Text.": "On 1 colour page only the text changes.",
    "Auf {p0} Farbseiten ändert sich nur der Text.":
        "On {p0} colour pages only the text changes.",
    "Auf Seite {p0} geht Farbe verloren.": "Colour is lost on page {p0}.",
    "Auf {p0} Seiten geht Farbe verloren.": "Colour is lost on {p0} pages.",
    "Auf Seite {p0} wird Text sehr blass.": "Text on page {p0} gets very pale.",
    "Auf {p0} Seiten wird Text sehr blass.": "Text on {p0} pages gets very pale.",
    "wird grau": "turns grey",
    "immer grau": "always grey",
    "bleibt farbig": "stays colour",
    "immer farbig": "always colour",
    "Bereich ab hier …": "Range from here …",
    "Farbseite ab einem Anteil von": "Colour page from a share of",
    "Ab wann ein Pixel als farbig zählt": "When a pixel counts as colour",
    "Von Hand festlegen": "Set by hand",
    "Klick": "Click",
    "Strg + Klick": "Ctrl + click",
    "Umschalt + 2 Klicks": "Shift + 2 clicks",
    "Strg + Umschalt + 2 Klicks": "Ctrl + Shift + 2 clicks",
    "Noch ein Klick": "Click again",
    "immer <b>grau</b>": "always <b>grey</b>",
    "immer <b>farbig</b>": "always <b>colour</b>",
    "Bereich <b>grau</b>": "range <b>grey</b>",
    "Bereich <b>farbig</b>": "range <b>colour</b>",
    "automatisch": "automatic",
    "Alles wieder automatisch": "All automatic again",
    "Bereich ab Seite {p0}: jetzt die letzte Seite anklicken":
        "Range from page {p0}: now click the last page",
    # The report of the press check
    "Bericht": "Report", 
    "Prüfung starten": "Start check", "Erneut prüfen": "Check again",
    "Probleme": "Problems", "Hinweise": "Notes", "Bestanden": "Passed",
    "1 Problem gefunden": "1 problem found",
    "{p0} Probleme gefunden": "{p0} problems found",
    "Keine Probleme gefunden": "No problems found",
    "1 Seite geprüft": "1 page checked", "{p0} Seiten geprüft": "{p0} pages checked",
    "1 Hinweis": "1 note", "{p0} Hinweise": "{p0} notes",
    "Seiten {p0}": "Pages {p0}", "Seite {p0} zeigen": "Show page {p0}",
    "und {p0} weitere": "and {p0} more",
    "Nächste betroffene Seite zeigen": "Show the next page concerned",
    "Seitdem wurde etwas geändert. Der Bericht kann veraltet sein.":
        "Something was changed since. The report may be out of date.",
    "Falsches Seitenformat": "Wrong page size",
    "Seitenformat stimmt": "Page size is right",
    "{p0} mm statt {p1} mm": "{p0} mm instead of {p1} mm",
    "{p0}-mal Hochformat, {p1}-mal Querformat. Abweichend:":
        "{p0} portrait, {p1} landscape. Different:",
    "Ausrichtung einheitlich": "Uniform orientation",
    "{p0} von {p1} Seiten": "{p0} of {p1} pages",
    "Kein Anschnitt definiert": "No bleed defined",
    "Endformat = Seitenformat": "Trim size = page size",
    "Anschnitt fehlt auf einem Teil der Seiten": "Bleed is missing on some pages",
    "Ohne TrimBox:": "Without a TrimBox:",
    "Knapp, üblich sind 3 mm.": "Tight, 3 mm is usual.",
    "Schriften nicht eingebettet": "Fonts not embedded",
    "Bilder unter {p0} dpi": "Images below {p0} dpi",
    "Niedrigste Auflösung: {p0} dpi": "Lowest resolution: {p0} dpi",
    "Keine Transparenz": "No transparency",
    "Vektoren bleiben Vektoren.": "Vectors stay vectors.",
    "Transparenz": "Transparency",
    "PDF/X-3 kann sie nicht darstellen. Diese Seiten werden beim Export in "
    "Pixel umgewandelt, Vektoren gehen dort verloren, und es dauert länger.":
        "PDF/X-3 cannot represent it. These pages become pixels on export, "
        "their vectors are lost, and it takes longer.",
    "PDF/X-4 behält sie, nichts wird gerastert.": "PDF/X-4 keeps it, nothing is rasterised.",
    "Beim PDF/X-Export werden sie aufgelöst.": "The PDF/X export resolves them.",
    "Ausgeschaltet, entfällt: {p0}": "Switched off, dropped: {p0}",
    "Ebenen: {p0} sichtbar, {p1} ausgeschaltet": "Layers: {p0} visible, {p1} switched off",
    "Keine Ebenen": "No layers",
    # Layout and its booklet side
    "Broschüre erstellen …": "Create booklet …",
    "{p0} Seiten auf 1 Bogen, beidseitig.": "{p0} pages on 1 sheet, double-sided.",
    "{p0} Seiten auf {p1} Bögen, beidseitig.": "{p0} pages on {p1} sheets, double-sided.",
    "Eine Seite bleibt leer.": "One page stays blank.",
    "{p0} Seiten bleiben leer.": "{p0} pages stay blank.",
    "Seiten {p0} und {p1}": "Pages {p0} and {p1}",
    # The column at the right edge
    "Vorherige Seiten": "Previous pages",
    "Nächste Seiten": "Next pages",
    "Vorherige Dateien": "Previous files",
    "Nächste Dateien": "Next files",
    "Angezeigte Seiten": "Pages in view",
    "Angezeigte Dateien": "Files in view",
    "Alle Seiten zeigen": "Show all pages",
    "Alle Dateien zeigen": "Show all files",
    # Start page
    "Datei hier ablegen": "Drop a file here",
    "PDF, Bilder, Office- und PostScript-Dateien": "PDF, images, Office and PostScript files",

    # ── Dynamic status / progress messages (f-string templates) ─────────────────
    "Fehler: {p0}": "Error: {p0}",
    "Ghostscript-Fehler:\n{p0}": "Ghostscript error:\n{p0}",
    "Vorschau: {p0}": "Preview: {p0}",
    "Ergebnis geöffnet: {p0}": "Result opened: {p0}",
    "Gespeichert: {p0}": "Saved: {p0}",
    "Gespeichert als: {p0}": "Saved as: {p0}",
    "Diese Seite kann nicht dargestellt werden.": "This page cannot be displayed.",
    "Seiten werden zugeschnitten …": "Cropping pages …",
    "Gespeichert: {p0} Seiten -> {p1}": "Saved: {p0} pages -> {p1}",
    "Text gespeichert: {p0}": "Text saved: {p0}",
    "Seite {p0}": "Page {p0}",
    "Seite {p0} / {p1}": "Page {p0} / {p1}",
    "Seite {p0}   ({p1} / {p2} ausgewählt)": "Page {p0}   ({p1} / {p2} selected)",
    "Seite (1 – {p0}):": "Page (1 – {p0}):",
    "{p0} Seiten": "{p0} pages",
    "+{p0} Seiten": "+{p0} pages",
    "{p0} Seiten ausgewählt": "{p0} pages selected",
    "{p0} Seiten: {p1}": "{p0} pages: {p1}",
    "{p0} Seite(n) bearbeitet.": "{p0} page(s) processed.",
    "{p0} Seite(n) gelöscht.  Strg+Z = Rückgängig.": "{p0} page(s) deleted.  Ctrl+Z = Undo.",
    "{p0} Seite(n) kopiert.  Strg+V = Einfügen (auch in anderen Tabs).": "{p0} page(s) copied.  Ctrl+V = Paste (also in other tabs).",
    "{p0} Seite(n) ausgeschnitten.  Strg+V = Einfügen.": "{p0} page(s) cut.  Ctrl+V = Paste.",
    "{p0} Seite(n) eingefügt.": "{p0} page(s) pasted.",
    "{p0} Seite(n) als neuer Tab geöffnet.": "{p0} page(s) opened as a new tab.",
    "Datei:   {p0}": "File:   {p0}",
    "Seiten:  {p0}": "Pages:  {p0}",
    "Masse: {p0:.0f} × {p1:.0f} mm": "Size: {p0:.0f} × {p1:.0f} mm",
    "Farbprofil: {p0}": "Color profile: {p0}",
    "Konvertierung fehlgeschlagen:\n{p0}": "Conversion failed:\n{p0}",
    "Konvertierung abgeschlossen.\n{p0}\n{p1}": "Conversion complete.\n{p0}\n{p1}",
    "Seitenzahlen auf {p0} Seiten hinzugefügt": "Page numbers added to {p0} pages",
    "Broschüre: {p0} Seiten auf {p1} Blattseiten.": "Booklet: {p0} pages on {p1} sheet sides.",
    "Fertig. {p0} Seiten auf {p1} Blatt ({p2}×{p3}).": "Done. {p0} pages on {p1} sheets ({p2}×{p3}).",
    "Fertig. {p0} → {p1}  ({p2}%)": "Done. {p0} → {p1}  ({p2}%)",
    "Formular ausgefüllt ({p0} Felder)": "Form filled ({p0} fields)",
    "{p0} Feld(er) geladen.": "{p0} field(s) loaded.",
    "OCR Seite {p0} / {p1} …": "OCR page {p0} / {p1} …",
    "OCR abgeschlossen ({p0})": "OCR complete ({p0})",
    "Seite {p0}: max={p1}, farbig={p2}%": "Page {p0}: max={p1}, color={p2}%",

    "Eigenschaften…": "Properties…",
    "Papier: {p0} (im Drucker eingestellt)": "Paper: {p0} (set on the printer)",
    "Der Druckertreiber antwortet nicht. Ist der Drucker erreichbar?":
        "The printer driver does not answer. Can the printer be reached?",
    "Die Druckereigenschaften konnten nicht geöffnet werden: {p0}":
        "The printer properties could not be opened: {p0}",
    "Die Druckereigenschaften gelten für diesen Auftrag.":
        "The printer properties apply to this job.",
    "Der Druckertreiber übernimmt das Papierformat {wanted} mm nicht, er ist auf {found} mm eingestellt. Bitte das Format unter „Eigenschaften“ prüfen.":
        "The printer driver does not accept the paper size {wanted} mm, it is set to {found} mm. Please check the size under “Properties”.",
    "Kein Dateimanager gefunden.": "No file manager was found.",
    "Die Datei ist in einem anderen Programm geöffnet oder schreibgeschützt: {p0}":
        "The file is open in another program or write-protected: {p0}",

    # ── Settings dialog ───────────────────────────────────────────────────────
    "Leistung": "Performance",
    "Hell": "Light",
    "Dunkel": "Dark",
    "Seiten": "Pages",
    "% RAM": "% RAM",
    "Abbrechen": "Cancel",

    # ── Compress panel ────────────────────────────────────────────────────────
    "Screen  (72 dpi — Web)": "Screen  (72 dpi — Web)",
    "Ebook   (150 dpi — Tablet)": "Ebook   (150 dpi — Tablet)",
    "Drucker (300 dpi — Standard)": "Printer (300 dpi — Standard)",
    "Vordruck (300 dpi — Profidruck)": "Prepress (300 dpi — Professional)",

    # ── Crop / Scale panel ────────────────────────────────────────────────────
    "Hochformat": "Portrait",
    "Querformat": "Landscape",

    # ── Page numbers panel ────────────────────────────────────────────────────
    "Position:": "Position:",
    "Unten Mitte": "Bottom center",
    "Unten Rechts": "Bottom right",
    "Unten Links": "Bottom left",
    "Oben Mitte": "Top center",
    "Oben Rechts": "Top right",
    "Oben Links": "Top left",
    "Startnummer:": "Start number:",
    "Präfix:": "Prefix:",
    "Suffix:": "Suffix:",

    # ── Grayscale panel ───────────────────────────────────────────────────────
    "Ghostscript": "Ghostscript",

    # ── OCR panel ─────────────────────────────────────────────────────────────
    "Sprache:": "Language:",
    "Deutsch (deu)": "German (deu)",
    "Deutsch + Englisch": "German + English",

    # ── Preflight panel ───────────────────────────────────────────────────────
    "Schriften eingebettet": "Fonts embedded",

    # ── File dialog strings ───────────────────────────────────────────────────
    "PDF öffnen": "Open PDF",
    "PDF Dateien (*.pdf)": "PDF Files (*.pdf)",
    "PDF speichern als": "Save PDF as",
    "PDFs öffnen": "Open PDFs",
    "Bilder öffnen": "Open images",

    # ── all_tools.py panel strings ────────────────────────────────────────────
    "Qualitätsstufe:": "Quality level:",
    "Ghostscript verwenden (empfohlen)": "Use Ghostscript (recommended)",
    "Erste N Seiten überspringen:": "Skip first N pages:",
    "Schriftgröße (pt):": "Font size (pt):",
    "Abstand vom Rand (pt):": "Distance from edge (pt):",
    "Alle gleich": "All equal",
    "Skalierung": "Scale",
    "Alle PDF-Seiten": "All PDF pages",
    "Nach dem Speichern reduzieren (für Druck)": "Flatten after saving (for printing)",
    "Erwartetes Format:": "Expected format:",
    "Seiten begradigen": "Deskew pages",
    "Seiten mit Text überspringen": "Skip pages with text",
    "Beliebige Größe": "Any size",
    "Seitenformat korrekt": "Page format correct",
    "Einheitliche Ausrichtung": "Consistent orientation",
    "Farbige Seiten erkennen": "Detect color pages",
    "Nicht passwortgeschützt": "Not password protected",

    # ── NUp panel ─────────────────────────────────────────────────────────────
    "Alle Seiten der Reihe nach": "All pages in sequence",
    "Blattseite": "Sheet side",
    "Vorderseite": "Front",
    "Rückseite": "Back",
    "Blatt {p0} / {p1} · {p2}": "Sheet {p0} / {p1} · {p2}",

    # ── Imposition panel (ImposePanel) ────────────────────────────────────────
    "Beim Drucken über die lange Kante wenden.":
        "When printing, flip on the long edge.",
    "Beim Drucken über die kurze Kante wenden.":
        "When printing, flip on the short edge.",
    "Wie in der Datei":
        "As in the file",
    "Die Datei nennt kein Endformat. Es gilt die ganze Seite.":
        "The file states no finished size. The whole page counts.",
    "Dieses Endformat steht in der Datei.":
        "This finished size is stated in the file.",
    "Für Falzmarken über und unter dem Endformat mindestens 2 mm Platz lassen.":
        "Leave at least 2 mm above and below the finished size for fold marks.",
    "So viele wie möglich":
        "As many as fit",
    "Jede Seite wiederholt":
        "Each page repeated",
    "Schneiden und Stapeln":
        "Cut and stack",
    "Seite 1 und 2, 3 und 4 … sind Vorder- und Rückseite desselben Motivs.":
        "Pages 1 and 2, 3 and 4 … are the front and back of the same piece.",
    "Falz und Lagen":
        "Fold and sections",
    "Alle Bögen ineinander":
        "All sheets inside each other",
    "Alle Seiten auf gleiche Größe bringen":
        "Bring all pages to the same size",
    "Vergrößert kleinere Seiten auf die größte im Dokument.":
        "Enlarges smaller pages to the largest one in the document.",
    "Falzmarken hinzufügen":
        "Add fold marks",
    "Papierdicke":
        "Paper thickness",
    "Gebunden":
        "Bound",
    "Lagen":
        "Sections",
    "Ineinander für geheftete Broschüren. Lagen sind für dicke Bücher: Jede wird für sich gefalzt, dann werden alle gebunden.":
        "Inside each other for stapled booklets. Sections are for thick books: each is folded by itself, then all are bound.",
    "Geheftet":
        "Stapled",
    "1 Bogen je Lage":
        "1 sheet per section",
    "{p0} Bögen je Lage":
        "{p0} sheets per section",
    "{p0} Lagen.":
        "{p0} sections.",
    "Fertiges Heft: {p0}.":
        "Finished booklet: {p0}.",
    "angepasst": "adjusted",
    "Einzelne Seite": "Single page",
    "N-Up": "N-Up",
    "Viele auf einem Bogen": "Many on one sheet",
    "Falzen und heften": "Fold and staple",
    "Gilt auch für N-Up und Broschüre": "Applies to N-Up and the booklet too",
    "Übernimmt die Seiten aus Zuschneiden / Skalieren, nichts aus der Broschüre":
        "Takes the pages from Crop / Scale, nothing from the booklet",
    "Übernimmt die Seiten aus Zuschneiden / Skalieren, nichts aus N-Up":
        "Takes the pages from Crop / Scale, nothing from N-Up",
    "Ganzer Druckbogen": "Whole printed sheet",
    "Setzt nur diesen Druckbogen zurück, nicht die einzelne Seite":
        "Resets this printed sheet only, not the single page",
    "Setzt die einzelne Seite zurück, auch für N-Up und Broschüre":
        "Resets the single page, for N-Up and the booklet too",
    "Kein Platz für Schnittmarken: Ränder oder einen größeren Bogen wählen.":
        "No room for cut marks: choose margins or a larger sheet.",
    "Raster": "Grid",
    "Anordnung der Seiten": "How the pages lie",
    "Seiten und Rückseiten": "Pages and backs",
    "Für die nächsten beiden Optionen unter Papierformat eine feste Größe wählen.":
        "For the next two options, choose a fixed size under Paper size.",
    "Die Seiten liegen quer, so passen mehr auf den Bogen.":
        "The pages lie on their side, so more of them fit on the sheet.",
    "Seiten ans Raster anpassen": "Fit pages to the grid",
    "Mindestrand": "Smallest margin",
    "Bogen in Reihenfolge lassen, schneiden und die Stapel zeilenweise von links nach rechts aufeinanderlegen, der erste oben.":
        "Keep the sheets in order, cut them, and put the stacks on each other row by row from left to right, the first on top.",
    "Bleibt auf einem festen Bogen rundum frei, weil viele Drucker nicht bis zur Kante drucken.":
        "Stays free all around on a fixed sheet, because many printers do not print to the edge.",
    "Einseitig": "One-sided",
    "einseitig": "single-sided",
    "beidseitig": "double-sided",
    "1 Bogen": "1 sheet",
    "{p0} Bögen": "{p0} sheets",
    "{p0} auf {p1}, {p2}, {p3}.": "{p0} on {p1}, {p2}, {p3}.",
    "1 Platz je Bogen": "1 place per sheet",
    "{p0} Plätze je Bogen": "{p0} places per sheet",
    "Fertig geschnitten: {p0}.": "Finished after cutting: {p0}.",
    "Die Seiten werden auf {p0} % vergrößert.": "The pages are enlarged to {p0} %.",
    "Die Seiten werden auf {p0} % verkleinert.": "The pages are reduced to {p0} %.",
    "In N-Up und Broschüre stehen die Marken auf dem Druckbogen. Hier braucht die Seite selbst Platz dafür.":
        "In N-Up and the booklet, the marks are on the printed sheet. Here the page itself needs room for them.",
    "Die Seiten passen nicht auf den Bogen. Er braucht mindestens {p0}.":
        "The pages do not fit on the sheet. It needs at least {p0}.",
    "Der Beschnitt passt nicht ganz auf den Bogen.":
        "The bleed does not fit on the sheet completely.",
    "Innere Bögen stehen nach dem Falzen vor und werden schmaler geschnitten. Mit der Papierdicke rückt ihr Inhalt passend zum Falz, bei 0 bleibt er stehen. 80 g/m² sind etwa 0,1 mm.":
        "After folding, inner sheets stick out and are cut narrower. With the paper thickness, their content moves towards the fold to match; at 0 it stays. 80 g/m² is about 0.1 mm.",
    "Mindestrand zu groß — kein Platz für Inhalt.":
        "Smallest margin too large — no room for content.",
    "Broschüre / Ausschießen": "Booklet / Imposition",
    "Die PDF hat keine Seiten.": "The PDF has no pages.",
    "Ausschießen …": "Imposing …",
    "Ausgeschossene PDF speichern als": "Save imposed PDF as",
    "Kein Ausgabepfad.": "No output path.",

    # ── Grayscale panel (enhanced) ────────────────────────────────────────────
    "1 farbiger Pixel = Farbseite": "1 colored pixel = color page",
    "Nach Anteil farbiger Pixel": "By ratio of colored pixels",
    "Wann gilt eine Seite als Farbseite?": "When does a page count as color?",
    "Seite {p0}: bereits Graustufen": "Page {p0}: already grayscale",
    "SW": "B&W",
    "Farbe": "Color",
    "Bitte zuerst eine PDF öffnen.": "Please open a PDF first.",
    "Keine Seiten zum Konvertieren ausgewählt.": "No pages selected for conversion.",
    "unverändert": "unchanged",

    # ── About dialog ──────────────────────────────────────────────────────────
    "Professionelles PDF-Werkzeug für Druckereien und Druckvorstufe.":
        "Professional PDF tool for print shops and print pre-press.",
    "Entwickelt mit Python · PyQt6 · pypdfium2 · pikepdf · pypdf":
        "Built with Python · PyQt6 · pypdfium2 · pikepdf · pypdf",
    "open source": "open source",

    # ── Crop/Scale panel ─────────────────────────────────────────────────────
    "Vorschau": "Preview",
    "Layout": "Layout",
    "Text im ausgewählten Bereich": "Text in the selected area",
    "Schriftgröße": "Font size",
    "Schriftart": "Font family",
    "Übernehmen (Strg+Eingabe)": "Apply (Ctrl+Enter)",
    "Abbrechen (Esc)": "Cancel (Esc)",
    "Schriftart suchen": "Search fonts",
    "Schriftart:": "Font family:",
    "Diese Schriftart hat den gewählten Schriftschnitt nicht.": "This font does not have the selected style.",
    "Der Schriftart fehlen Zeichen aus dem Text.": "The font is missing characters used in the text.",
    "Keine passende Schriftart.": "No matching fonts.",
    "Textfarbe": "Text color",
    "Fett": "Bold",
    "Kursiv": "Italic",
    "F": "B",
    "K": "I",
    "Gemischt": "Mixed",
    "Schriftschnitt nicht verfügbar oder nicht einbettbar. Andere Schriftart wählen.":
        "This font style is unavailable or cannot be embedded. Choose another font.",
    "Übernehmen": "Apply",
    "Textbereiche werden gesucht …": "Finding text areas …",
    "Text anklicken und schreiben. Bilder und Formen anklicken und ziehen. Ein Rechteck daneben wählt mehrere aus.":
        "Click text and write. Click images and shapes and drag them. A rectangle beside them selects several.",
    "Wörter markieren, um nur sie zu ändern. Ein Klick daneben übernimmt, Esc verwirft.":
        "Select words to change only those. A click elsewhere applies, Esc discards.",
    "Textfeld ausgewählt. Ziehen verschiebt es, der runde Griff dreht. Ein Klick hinein öffnet es zum Schreiben.":
        "Text field selected. Drag to move it, the round handle turns it. Click into it to write.",
    "Ziehen verschiebt, Umschalt hält gerade. Die Griffe ändern die Größe, der runde Griff dreht.":
        "Drag to move, Shift keeps it straight. The handles change the size, the round one turns.",
    "{n} Elemente ausgewählt. Ziehen verschiebt sie zusammen, die Ecken ändern die Größe, der runde Griff dreht.":
        "{n} elements selected. Drag to move them together, the corners change the size, the round handle turns.",
    "Seite geändert. Mit Strg+S speichern.": "Page changed. Save with Ctrl+S.",
    "Bild und Form": "Image and shape", "Text": "Text", "Bild": "Image",
    "Anordnen": "Arrange",
    "Ausrichten: {p0}": "Align: {p0}",
    "Nichts Bearbeitbares auf dieser Seite.": "Nothing on this page can be edited.",
    "Seite bearbeiten": "Edit page",
    "Text und Objekte bearbeiten": "Edit text and objects",
    "Wird eingefügt …": "Pasting …",
    "Diese Auswahl kann nicht kopiert werden.": "This selection cannot be copied.",
    "Diese Auswahl kann nicht sicher geändert werden.": "This selection cannot be changed safely.",
    "So gedreht passt der Text nicht auf die Seite.": "Turned like this, the text does not fit on the page.",
    "Text hinzufügen": "Add text",
    "Bild hinzufügen": "Add image",
    "Auf die Seite klicken oder einen Rahmen in der gewünschten Breite aufziehen.":
        "Click on the page, or drag a frame of the width you want.",
    "U": "U",
    "Unterstrichen": "Underline",
    "Hochgestellt": "Superscript",
    "Tiefgestellt": "Subscript",
    "Linksbündig": "Align left",
    "Zentriert": "Center",
    "Rechtsbündig": "Align right",
    "Blocksatz": "Justify",
    "Aufzählung": "Bulleted list",
    "Nummerierte Liste": "Numbered list",
    "Zeilenabstand": "Line spacing",
    "Absatzabstand": "Paragraph gap",
    "Zeichenabstand": "Letter spacing",
    "Zeichenbreite": "Letter width",
    "Vertikal spiegeln": "Flip vertical",
    "Horizontal spiegeln": "Flip horizontal",
    "Nach links drehen": "Rotate left",
    "Nach rechts drehen": "Rotate right",
    "Bild zuschneiden": "Crop image",
    "Bild ersetzen": "Replace image",
    "Objekte ausrichten": "Align objects",
    "Objekte anordnen": "Arrange objects",
    "Vertikale Mitte": "Vertical center",
    "Horizontale Mitte": "Horizontal center",
    "Eine Ebene nach vorn": "Bring forward",
    "Eine Ebene nach hinten": "Send backward",
    "In den Vordergrund": "Bring to front",
    "In den Hintergrund": "Send to back",
    "Elemente ausschneiden": "Cut elements",
    "Elemente kopieren": "Copy elements",
    "Elemente löschen": "Delete elements",
    "Objekt ausschneiden": "Cut object",
    "Objekt kopieren": "Copy object",
    "Objekt löschen": "Delete object",
    "Ausschneiden": "Cut",
    "Einfügen": "Paste",
    "Textfeld kopieren": "Copy text field",
    "Textfeld ausschneiden": "Cut text field",
    "Textfeld löschen": "Delete text field",
    "Textänderung übernehmen oder abbrechen.": "Apply or cancel the text change first.",
    "Dieser PDF-Text kann nicht sicher ersetzt werden.": "This PDF text cannot be safely replaced.",
    "Für einige Zeichen fehlt eine passende Schrift.": "No suitable font was found for some characters.",
    "Der Ersatztext passt nicht in den verfügbaren Platz.": "The replacement text does not fit.",
    "Für die Textbearbeitung fehlt PyMuPDF.": "Text editing requires PyMuPDF.",
    "Für Seitenzahlen fehlt das Python-Paket PyMuPDF. Bitte install.sh aus dem Programmordner ausführen.":
        "Page numbers require the Python package PyMuPDF. Please run install.sh from the program folder.",
    "Textbearbeitung fehlgeschlagen.": "Text editing failed.",
    "Oben": "Top",
    "Unten": "Bottom",

    # ── Grayscale panel ───────────────────────────────────────────────────────
    "Streng": "Strict",
    "Tolerant": "Tolerant",

    # ── Color profile panel ───────────────────────────────────────────────────
    "  Farbprofil prüfen": "  Check color profile",
    "Farbprofil-Info erscheint hier...": "Color profile info appears here...",
    "Konvertiert via Ghostscript nach DeviceCMYK. Qualitätsstufe: Prepress (höchste Qualität, alle Fonts eingebettet).":
        "Converts to DeviceCMYK via Ghostscript. Quality: Prepress (highest quality, all fonts embedded).",
    "✓  Ghostscript verfügbar": "✓  Ghostscript available",
    "✗  Ghostscript fehlt  →  {p0}":
        "✗  Ghostscript missing  →  {p0}",
    "Auswahl": "Selection",
    "Zu druckende Seiten": "Pages to print",
    "Seitengröße & Handhabung": "Page size & handling",
    "Papierformate": "Paper sizes",
    "Öffnen": "Open",
    "Wie Plugins funktionieren": "How plugins work",
    "Druckfähigkeit": "Press readiness",
    "Prüfungen": "Checks",
    "Formularfelder": "Form fields",
    "In CMYK umwandeln": "Convert to CMYK",

    # ── Search ────────────────────────────────────────────────────────────────
    "Im Dokument suchen": "Search the document",
    "Im Dokument suchen  (Strg+F)": "Search the document  (Ctrl+F)",
    "Vorherige Seite mit Treffern  (↑)": "Previous page with matches  (↑)",
    "Nächste Seite mit Treffern  (↓)": "Next page with matches  (↓)",
    "Suche schließen  (Esc)": "Close search  (Esc)",
    "Kein Treffer": "No match",
    "{p0} von {p1} Seite": "{p0} of {p1} page",
    "Treffer auf Seite {p0}": "Matches on page {p0}",
    "Texterkennung öffnen": "Open text recognition",
    "Seite {p0} enthält keinen lesbaren Text, vielleicht ein Scan. Dort kann die Suche nichts finden.":
        "Page {p0} contains no readable text and may be a scan. The search cannot find anything there.",
    "Dieses Dokument enthält keinen lesbaren Text, vielleicht Scans. Dort kann die Suche nichts finden.":
        "This document contains no readable text and may consist of scans. The search cannot find anything there.",
    "{p0} Seiten enthalten keinen lesbaren Text, vielleicht Scans. Dort kann die Suche nichts finden.":
        "{p0} pages contain no readable text and may be scans. The search cannot find anything there.",
    "Seiten {p0} enthalten keinen lesbaren Text, vielleicht Scans. Dort kann die Suche nichts finden.":
        "Pages {p0} contain no readable text and may be scans. The search cannot find anything there.",
    # The list of keys (tools/shell/shortcut_list.py)
    "Tastenkürzel": "Keyboard shortcuts",
    "Rückgängig": "Undo", "Wiederholen": "Redo",
    "Überall": "Everywhere",
    "Nächste / vorherige Seite mit Treffern": "Next / previous page with matches",
    "Dokument schließen": "Close document",
    "Nächstes / vorheriges Dokument": "Next / previous document",
    "Hauptmenü": "Main menu",
    "Ansicht": "View",
    "Zurück zur Vorschau, Abbrechen": "Back to the preview, cancel",
    "Vergrößern / verkleinern": "Zoom in / out",
    "Ganze Seite": "Whole page",
    "Originalgröße": "Actual size",
    "Seitenbreite": "Page width",
    "Vorschau und Layout": "Preview and Layout",
    "Weiterrollen, am Ende zur nächsten Seite": "Scroll, at the end on to the next page",
    "Seite für Seite, auf breiten Seiten seitwärts": "Page by page, sideways on wide pages",
    "Erste / letzte Seite": "First / last page",
    "Gehe zu Seite …": "Go to page …",
    "Offenes Werkzeug ausführen": "Run the open tool",
    "Seiten verwalten und Dateien öffnen": "Manage Pages and Open Files",
    "Auswahl bewegen": "Move the selection",
    "Auswahl erweitern": "Extend the selection",
    "Alles auswählen / Auswahl aufheben": "Select all / deselect",
    "Seiten rechts / links herum drehen": "Rotate pages clockwise / counterclockwise",
    "Text bearbeiten": "Edit text",
    "Fett / kursiv / unterstrichen": "Bold / italic / underline",
    "Änderung übernehmen": "Apply the change",
    "Verschieben, mit Umschalt in großen Schritten": "Move, with Shift in large steps",
    "Druckbogen erstellen …": "Create print sheet …",
    "Felder werden geladen …": "Loading fields …",
    "Graustufen …": "Grayscale …",
    "Kal. Grau": "Cal. Gray",
    "Kal. RGB": "Cal. RGB",
    "RGB": "RGB",
    "CMYK": "CMYK",
    "ICC": "ICC",
    "CIE Lab": "CIE Lab",
    "DeviceN": "DeviceN",
}
