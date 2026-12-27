"""
Folio — Internationalization
Supported: de (Deutsch), en (English)

Usage:
    from tools.i18n import tr, get_language, load_language, set_language
    label = tr("Speichern")   # → "Save" in English mode
"""
try:
    from PyQt6.QtCore import QSettings
except ImportError:
    QSettings = None

_CURRENT_LANG: str = "de"


def load_language() -> None:
    """Read persisted language from QSettings. Call once at startup."""
    global _CURRENT_LANG
    if QSettings is None:
        return
    lang = QSettings("Folio", "Folio").value("locale/language", "de")
    _CURRENT_LANG = lang if lang in ("de", "en") else "de"


def get_language() -> str:
    return _CURRENT_LANG


def saved_language() -> str:
    """The language of the next launch, which may differ from this session's."""
    lang = QSettings("Folio", "Folio").value("locale/language", "de") if QSettings else "de"
    return lang if lang in ("de", "en") else "de"


def set_language(lang: str) -> None:
    """Save the next launch's language without mixing languages in this session."""
    lang = lang if lang in ("de", "en") else "de"
    if QSettings is None:
        return
    s = QSettings("Folio", "Folio")
    s.setValue("locale/language", lang)
    s.sync()


def tr(text: str) -> str:
    """Return translated string; falls back to the original (German) text."""
    if _CURRENT_LANG == "de" or not text:
        return text
    return _EN.get(text, text)


# ── English translations (key = German source string) ─────────────────────────
_EN: dict[str, str] = {
    "Ghostscript: {p0} Seitenbereiche parallel …": "Ghostscript: processing {p0} page ranges in parallel …",
    "Seitenbereiche werden zusammengefügt …": "Combining page ranges …",
    "LibreOffice-Timeout nach {p0}s ({p1} MB)": "LibreOffice timed out after {p0}s ({p1} MB)",
    "Prüfung läuft in diesem Prozess weiter …": "Verification continues in this process …",
    "Prüfe {p0} Seiten in {p1} Prozessen …{p2}": "Checking {p0} pages in {p1} processes …{p2}",
    "Ab welchem Abstand ein Pixel als farbig zählt:": "Minimum distance for a pixel to count as coloured:",
    "Beschädigte Seiten isoliert nachkonvertieren …": "Retrying damaged pages individually …",
    "PDF konnte nicht geöffnet werden: {p0}": "Could not open PDF: {p0}",
    "PDFium-Fehler beim Öffnen: {p0}": "PDFium error while opening: {p0}",
    "Komprimierung fehlgeschlagen: {p0}": "Compression failed: {p0}",
    "Lese Formularfelder …": "Reading form fields …",
    "Kein Speicherplatz mehr auf dem Gerät.": "No space left on the device.",
    "Keine Schreibberechtigung.": "Write permission denied.",
    "Zielverzeichnis nicht gefunden.": "Destination directory missing.",
    "Datei konnte nicht kopiert werden: {p0}": "Could not copy file: {p0}",
    "Thumbnails": "Thumbnails",
    "Formularfeld „{p0}“ kommt in mehreren Dateien vor. Bitte vor dem Zusammenführen umbenennen oder reduzieren.": "Form field ‘{p0}’ occurs in multiple files. Rename or flatten it before merging.",
    "Das Dokument hätte {p0} Seiten. Höchstens {p1} Seiten sind möglich.": "The document would have {p0} pages. At most {p1} pages are possible.",
    "Zu viele Seiten zum Zusammenführen: Mit „{p0}“ sind es {p1}, höchstens {p2} sind möglich. Bitte in mehreren Teilen zusammenführen.": "Too many pages to merge: with ‘{p0}’ there are {p1}, at most {p2} are possible. Please merge in several parts.",
    "Zusammenführen nicht möglich": "Cannot merge",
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
    "PDF-Seitenrahmen in der Dokumentansicht anzeigen": "Show PDF page boxes in the document view",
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
    "Das Medienformat ist zu klein.": "The media size is too small.",
    "Grob zuschneiden": "Quick crop",
    "Zuschnitt anwenden?": "Apply this crop?",
    "Auf alle Seiten anwenden": "Apply to all pages",
    "Ausführen": "Run",
    "Grob zuschneiden — Rechteck aufziehen, Esc bricht ab":
        "Quick crop — drag a rectangle, Esc cancels",
    "Der Ausschnitt ist zu klein.": "The crop area is too small.",
    "Zuschneiden fehlgeschlagen: {p0}": "Cropping failed: {p0}",
    "Seite grob zugeschnitten.": "Page cropped roughly.",
    "Motiv und Anschnitt": "Artwork and bleed",
    "Endformat": "Finished size",
    "Wie Vorlage": "Original size",
    "Ränder": "Margins",
    "In die BleedBox einpassen": "Fit proportionally to BleedBox",
    "BleedBox füllen und zuschneiden": "Fill BleedBox and crop",
    "Auf BleedBox strecken": "Stretch to BleedBox",
    "Mit Sicherheitsabstand einpassen": "Fit inside trim with a safe margin",
    "Eigene Skalierung": "Custom scale",
    "Abstand zur Schnittkante": "Safe margin",
    "Abstand und Versatz sind zu groß für das Endformat.": "Reduce the safe margin or offset to fit the finished size.",
    "Das Motiv liegt außerhalb der BleedBox.": "Artwork lies outside the BleedBox.",
    "Breite": "Width",
    "Höhe": "Height",
    "Anschnitt": "Bleed",
    "Zurücksetzen": "Reset",
    "Motiv": "Artwork",
    "Versatz rechts": "Offset right",
    "Versatz unten": "Offset down",
    "Schnittmarken außerhalb der BleedBox": "Cut marks outside the BleedBox",
    "Die BleedBox liegt außerhalb der gewählten Fläche.":
        "The BleedBox lies outside the chosen area.",
    "Die TrimBox passt nicht in die BleedBox.": "The TrimBox does not fit inside the BleedBox.",
    "Für Schnittmarken rund um die BleedBox mindestens 0,6 mm Platz lassen.":
        "Leave at least 0.6 mm around the BleedBox for cut marks.",
    "Abstände zur CropBox": "Insets from CropBox",
    "Abstände zur BleedBox": "Insets from BleedBox",
    "Die BleedBox folgt dem Endformat und dem Anschnitt.": "Finished size and bleed determine the BleedBox.",
    "Endformat X": "Trim offset X",
    "Endformat Y": "Trim offset Y",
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
    "Rückgängig": "Undo",
    "Wiederholen": "Redo",
    "Rechteck in der Vorschau ziehen. Esc bricht ab. Danach lassen sich die Ränder genau einstellen.": "Drag a rectangle in the preview. Esc cancels. Fine-tune the margins afterwards.",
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
    "PDF öffnen…": "Open PDF…",
    "Mehrere PDFs öffnen…": "Open Multiple PDFs…",
    "Beenden": "Quit",
    "Einstellungen": "Settings",
    "Leistung…": "Performance…",
    "Darstellung…": "Appearance…",
    "Allgemein…": "General…",
    "Darstellung": "Appearance",
    "Allgemein": "General",
    "Sprache": "Language",
    "Die gewählte Sprache wird beim nächsten Öffnen der Anwendung verwendet.":
        "The selected language will be used the next time you open the application.",
    "Hilfe": "Help",
    "Über Folio": "About Folio",
    "Fehlerprotokoll anzeigen": "Show error log",

    # ── Absturzbericht ────────────────────────────────────────────────────────
    "Fehler in Folio": "Error in Folio",
    "Folio wurde unerwartet beendet":
        "Folio closed unexpectedly",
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
    "Seiten-Viewer": "Page Viewer",
    "Zurück zu den Werkzeugen": "Back to tools",
    "PDF/X (druckfertig, CMYK)": "PDF/X (press-ready, CMYK)",

    # ── Tool names (sidebar nav) ──────────────────────────────────────────────
    "Komprimieren": "Compress",
    "Zuschneiden / Skalieren": "Crop / Scale",
    "Seitenzahlen": "Page Numbers",
    "Bild → PDF": "Image → PDF",
    "Bild ↔ PDF": "Image ↔ PDF",
    "Graustufen": "Grayscale",
    "Formulare / Reduzieren": "Forms / Flatten",
    "OCR": "OCR",
    "OCR — Texterkennung": "OCR — Text Recognition",
    "Druckvorstufenprüfung": "Preflight Check",
    "Farbprofil": "Color Profile",
    "Farbprofil / CMYK": "Color Profile / CMYK",
    "Aufschlag / Ausschuss": "Imposition",
    "Ausschießen (2-up)": "Impose (2-up)",

    # ── Panel TITLE fields ────────────────────────────────────────────────────
    "Zusammenführen / Trennen": "Merge / Split",
    "Bild zu/von PDF": "Image to/from PDF",
    "Graustufen-Konvertierung": "Grayscale Conversion",
    "Ausschießen (2-up / Broschüre)": "Impose (2-up / Booklet)",
    "OCR -- Texterkennung": "OCR — Text Recognition",

    # ── Tool subtitles ────────────────────────────────────────────────────────
    "PDF-Dateigrösse reduzieren — Ghostscript oder pikepdf":
        "Reduce PDF file size — Ghostscript or pikepdf",
    "PDF-Dateigröße reduzieren. Ergebnis wird als neuer Tab geöffnet.":
        "Reduce PDF file size. Result opens as a new tab.",
    "PDFs zusammenführen oder in Teile aufteilen.":
        "Merge PDFs or split into parts.",
    "Seiten zuschneiden oder auf ein anderes Format skalieren":
        "Crop or scale pages to a different format",
    "Seitenzahlen automatisch einfügen":
        "Automatically insert page numbers",
    "Seitenzahlen auf jede Seite stempeln.":
        "Stamp page numbers onto every page.",
    "Bilder zu einer PDF zusammenfügen":
        "Combine images into a PDF",
    "Bilder in PDF umwandeln oder PDF-Seiten als Bilder exportieren.":
        "Convert images to PDF or export PDF pages as images.",
    "PDF in Graustufen umwandeln":
        "Convert PDF to grayscale",
    "Visuell graue Seiten in echtes DeviceGray umwandeln. Farbseiten bleiben unverändert.":
        "Convert visually gray pages to true DeviceGray. Color pages remain unchanged.",
    "Formularfelder aus PDF entfernen / einbetten":
        "Remove / embed form fields from PDF",
    "Formularfelder ausfüllen und einbetten.":
        "Fill in and embed form fields.",
    "Text aus Scans erkennen (OCR)":
        "Recognize text from scans (OCR)",
    "Gescannte PDFs durchsuchbar machen.":
        "Make scanned PDFs searchable.",
    "PDF auf Druckprobleme prüfen":
        "Check PDF for print issues",
    "PDF auf Drucktauglichkeit prüfen.":
        "Check PDF for print readiness.",
    "ICC-Farbprofil einbetten oder entfernen":
        "Embed or remove ICC color profile",
    "ICC-Profile prüfen und in CMYK umwandeln.":
        "Check ICC profiles and convert to CMYK.",
    "Seiten für den Druck anordnen":
        "Arrange pages for printing",
    "Mehrere Seiten auf größere Bögen anordnen.":
        "Arrange multiple pages on larger sheets.",

    # ── BasePanel ────────────────────────────────────────────
    "Log...": "Log...",
    "  Ausführen": "  Run",

    # ── Page Viewer toolbar ───────────────────────────────────────────────────
    "  Öffnen...": "  Open...",
    "  Seiten verwalten  [Tab]": "  Manage Pages  [Tab]",
    "  Drucken": "  Print",

    # ── Manage panel ──────────────────────────────────────────────────────────
    "Seiten verwalten": "Manage Pages",
    "← Einzelansicht": "← Single page",
    "Zur Einzelansicht (Esc)": "Return to single-page view (Esc)",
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
    "Exportieren und trennen": "Export and split",
    "Auswahl als PDF extrahieren …": "Extract selection to PDF…",
    "Seitenausrichtung wird geprüft …": "Checking page orientation…",
    "Keine passenden Seiten.": "No matching pages.",
    "Bearbeiten": "Edit",
    "Ausgabe": "Output",
    "Wiederholen (Strg+Y)": "Redo (Ctrl+Y)",
    "Leere Seite nach der Auswahl einfügen": "Insert blank page after the selection",
    "Auswahl  (z.B. 1, 3, 5-8)": "Selection  (e.g. 1, 3, 5–8)",
    "z.B. 1, 3, 5-8, 12  →  Enter": "e.g. 1, 3, 5–8, 12  →  Enter",
    "Alle auswählen  (Strg+A)": "Select all  (Ctrl+A)",
    "Auswahl aufheben  (Strg+D)": "Deselect all  (Ctrl+D)",
    "Thumbnails verkleinern": "Smaller thumbnails",
    "Thumbnails vergrößern": "Larger thumbnails",
    "Zoom zurücksetzen": "Reset zoom",
    "Auswahl 90° gegen den Uhrzeigersinn drehen": "Rotate selection 90° counter-clockwise",
    "Auswahl um 180° drehen": "Rotate selection 180°",
    "Auswahl 90° im Uhrzeigersinn drehen": "Rotate selection 90° clockwise",
    "Löschen  (Entf)": "Delete  (Del)",
    "Kopieren  (Strg+C)": "Copy  (Ctrl+C)",
    "Einfügen  (Strg+V)": "Paste  (Ctrl+V)",
    "Rückgängig  (Strg+Z)": "Undo  (Ctrl+Z)",
    "Extrahieren...": "Extract...",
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
    "Leere Seite einfügen": "Insert blank page",
    "Aus Datei(en) einfügen...": "Insert from file(s)...",
    "Speichern": "Save",
    "Jede Seite als Datei": "Each page as file",
    "Alle N Seiten...": "Every N pages...",
    "◀  Einzelansicht  [Tab / Esc]": "◀  Single view  [Tab / Esc]",

    # ── Print dialog ──────────────────────────────────────────────────────────
    "Drucken": "Print",
    "Drucker:": "Printer:",
    "Seiten:": "Pages:",
    "Alle": "All",
    "Kopien:": "Copies:",
    "Duplex:": "Duplex:",
    "Aus": "Off",
    "Lange Seite": "Long edge",
    "Kurze Seite": "Short edge",
    "Lange Seite (Buch)": "Long edge (book)",
    "Kurze Seite (Notizblock)": "Short edge (notepad)",
    "Sortiert": "Collated",
    "Farbkonvertierung:": "Color conversion:",
    "Unverändert (Druckertreiber entscheidet)": "Unchanged (printer driver decides)",
    "→ CMYK (für CMYK-Drucker)": "→ CMYK (for CMYK printers)",
    "→ sRGB (für RGB-Drucker)": "→ sRGB (for RGB printers)",
    "  Drucken  ": "  Print  ",

    # ── Print dialog (full) ─────────────────────────────────────────────────────
    "Drucker": "Printer",
    "Kopien": "Copies",
    "Kommentare & Formulare": "Comments & Forms",
    "Als Bitmap": "As bitmap",
    "Alle  (1 – {n})": "All  (1 – {n})",
    "Aktuelle": "Current",
    "Bereich": "Range",
    "Umgekehrt": "Reverse",
    "Druckt die gewählten Seiten in umgekehrter Reihenfolge.":
        "Prints the chosen pages in reverse order.",
    "Sortiert: der ganze Satz, dann der nächste Satz.":
        "Collated: the whole set, then the next set.",
    "Gruppiert: alle Kopien von Seite 1, dann Seite 2, dann Seite 3.":
        "Grouped: every copy of page 1, then page 2, then page 3.",
    "Dokument": "Document",
    "Dokument und Markierungen": "Document and Markups",
    "Ausgewählte Stempel oder Markierungen konnten nicht für den Druck übernommen werden.":
        "Some selected stamps or markups could not be included in the print job.",
    "Der ausgewählte Seiteninhalt konnte nicht für den Druck vorbereitet werden.":
        "The selected page content could not be prepared for printing.",
    "Dokument und Stempel": "Document and Stamps",
    "Nur Formularfelder": "Form fields only",
    "Was auf das Papier kommt, wie in Adobe Acrobat.\n\n"
    "Dokument: Seiteninhalt und Formularfelder, keine Kommentare.\n"
    "Dokument und Markierungen: zusätzlich Kommentare und Zeichnungen.\n"
    "Dokument und Stempel: Seiteninhalt, Formularfelder und Stempel.\n"
    "Nur Formularfelder: nur die ausgefüllten Werte, ohne das "
    "Formular — zum Bedrucken von Vordrucken.":
        "What goes on the paper, as in Adobe Acrobat.\n\n"
        "Document: page contents and form fields, no comments.\n"
        "Document and Markups: comments and drawings as well.\n"
        "Document and Stamps: page, form fields and stamps.\n"
        "Form fields only: just the filled-in values, without the form — "
        "for printing onto pre-printed stock.",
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
    "Alle Seiten  (1 – {n})": "All pages  (1 – {n})",
    "z.B.  1-3, 5, 7-9": "e.g.  1-3, 5, 7-9",
    "Skalierung:": "Scaling:",
    "Feste Größe": "Fixed size",
    "Druckt in der Größe daneben — 100 % ist 1:1, Inhalt kann am Rand beschnitten werden":
        "Prints at the size beside it — 100 % is 1:1, content may be clipped at the edge",
    "Größe relativ zum Original. 100 % druckt 1:1.": "Size relative to the original. 100 % prints 1:1.",
    "Auf bedruckbaren Bereich verkleinern": "Shrink to printable area",
    "Skaliert hoch und runter — Seite füllt den Druckbereich vollständig (Acrobat: Fit Page)":
        "Scales up and down — the page completely fills the print area (Acrobat: Fit Page)",
    "Verkleinert nur wenn nötig, vergrössert nie (Acrobat: Shrink to Printable Area)":
        "Shrinks only when necessary, never enlarges (Acrobat: Shrink to Printable Area)",
    "Automatisch": "Automatic",
    "Papier:": "Paper:",
    "Sortieren  (1,2,3 / 1,2,3)": "Collate  (1,2,3 / 1,2,3)",
    "Farbe:": "Color:",
    "Beidseitig drucken  (Duplex)": "Print double-sided  (duplex)",
    "Als Bitmap drucken": "Print as bitmap",
    "Benutzerdefiniert…": "Custom…",
    "Wie im Drucker eingestellt": "As set on the printer",
    "Welche Formate in allen Werkzeugen und im Druckdialog zur Auswahl "
    "stehen. Abgewählte werden nirgends mehr angeboten; eigene "
    "Formate erscheinen überall, wo ein Format gewählt wird.":
        "Which sizes are offered in every tool and in the print dialog. "
        "Unticked ones are offered nowhere; your own sizes appear everywhere "
        "a size is chosen.",
    "Name": "Name",
    "Hinzufügen": "Add",
    "Eigenes entfernen": "Remove own",
    "Eigenes Format": "Your own size",
    "{p0} hinzugefügt.": "{p0} added.",
    "{p0} entfernt.": "{p0} removed.",
    "Mitgelieferte Formate lassen sich nicht löschen — "
    "das Häkchen entfernen blendet sie überall aus.":
        "Sizes that ship with the app cannot be deleted — unticking one hides "
        "it everywhere instead.",
    "Papier im Schacht: {p0}": "Paper in the tray: {p0}",
    "Papier wie im Drucker eingestellt": "Paper as set on the printer",
    "Drucker-Standard lässt das Papier so, wie die Warteschlange es "
    "eingestellt hat — richtig, solange im Drucker liegt, worauf "
    "gedruckt werden soll.\n\n"
    "Eine Größe hier zu wählen überschreibt das. Wird eine "
    "kleinere genannt als eingelegt ist, wird nur diese Fläche "
    "bedruckt; wird eine größere genannt, verkleinert der Drucker.":
        "Printer default leaves the paper as the queue has it set — right, "
        "as long as what you mean to print on is what is loaded.\n\n"
        "Choosing a size here overrides that. Name one smaller than what is "
        "loaded and only that area is printed; name a larger one and the "
        "printer shrinks to fit.",
    "Druckt die Seiten so, wie sie in der Vorschau aussehen.\n\n"
    "Normalerweise wird die PDF an den Drucker geschickt und dort "
    "erneut interpretiert — mit einer anderen Schrift-Ersetzung als "
    "in der Vorschau, wenn die Datei ihre Schriften nicht mitbringt.\n"
    "Als Bitmap wird stattdessen genau das gedruckt, was die Vorschau "
    "zeigt.\n\n"
    "Dafür ist der Text im Druckauftrag nicht mehr markierbar und "
    "die Datei wird größer.":
        "Prints the pages exactly as they look in the preview.\n\n"
        "Normally the PDF is sent to the printer and interpreted again "
        "there — substituting fonts differently from the preview, when the "
        "file does not carry its own.\n"
        "As a bitmap, what gets printed is what the preview shows.\n\n"
        "In exchange the text in the job is no longer selectable, and the "
        "file is larger.",
    "Auflösung der Rasterung. 300 dpi ist für Text und normale "
    "Grafiken üblich, 600 dpi für feine Linien und kleine Schrift.":
        "Resolution of the rasterisation. 300 dpi is usual for text and "
        "ordinary graphics, 600 dpi for fine lines and small type.",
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
    "Lange Seite: Rückseite steht gleich herum wie die Vorderseite "
    "(Bindung an der langen Kante, wie ein Buch).\n"
    "Kurze Seite: Rückseite ist um 180° gedreht "
    "(Bindung an der kurzen Kante, wie ein Notizblock).":
        "Long edge: the back is the same way up as the front "
        "(bound on the long edge, like a book).\n"
        "Short edge: the back is rotated 180° "
        "(bound on the short edge, like a notepad).",
    "Drucker werden geladen…": "Loading printers…",
    "Drucker-Standardeinstellungen werden geladen…": "Loading printer defaults…",
    "Kein Drucker gefunden": "No printer found",
    "In PDF drucken": "Print to PDF",
    "PDF wird geschrieben…": "Writing the PDF…",
    "PDF gespeichert ({pages} Seite(n)): {path}":
        "PDF saved ({pages} page(s)): {path}",
    "PDF gespeichert ({pages} Bogen): {path}":
        "PDF saved ({pages} sheets): {path}",
    "Fertig — PDF gespeichert.": "Done — PDF saved.",
    "Dieser Drucker unterstützt kein Duplex-Drucken.":
        "This printer does not support duplex printing.",
    "Dieser Drucker druckt nur in Graustufen.":
        "This printer prints in grayscale only.",
    "Randloser Druck — bei gleichem Seitenformat keine Skalierung":
        "Borderless printing — no scaling when the paper size matches",
    "Dieser Drucker unterstützt randlosen Druck (full-bleed). "
    "'An Seite anpassen' ändert eine A4-Seite auf A4-Papier nicht.":
        "This printer supports borderless (full-bleed) printing. "
        "'Fit to page' does not change an A4 page on A4 paper.",
    "Druckrand: ca. {m:.1f} mm  (roter Rahmen in Vorschau)":
        "Print margin: approx. {m:.1f} mm  (red frame in preview)",
    "Ca. {m:.1f} mm Hardware-Rand kann nicht bedruckt werden. "
    "'An Seite anpassen' verkleinert den Inhalt auf den bedruckbaren Bereich.":
        "Approx. {m:.1f} mm hardware margin cannot be printed. "
        "'Fit to page' shrinks the content to the printable area.",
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
    "Druckauftrag gesendet: {pages} Seite(n) × {copies} Kopie(n) = {total} Blatt.":
        "Print job sent: {pages} page(s) × {copies} copy/copies = {total} sheet(s).",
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
    "Öffnen...": "Open...",
    "Auswahl als Datei speichern": "Save selection as file",
    "Zuerst Seiten auswählen.": "Select pages first.",
    "Auswahl speichern als": "Save selection as",
    "Zielordner wählen": "Choose target folder",
    "Seite(n) gespeichert.": "page(s) saved.",
    "Bitte eine andere Zieldatei als die Quelldatei wählen.": "Please choose a destination other than the source file.",
    "Dateien erstellt": "files created",
    "Seiten pro Teil": "Pages per part",
    "Wie viele Seiten pro Datei?": "How many pages per file?",
    "Seitenbereiche": "Page ranges",
    "Bereiche eingeben": "Enter ranges",
    "Seiten gesamt": "pages total",

    # ── Tools: grayscale / N-Up / imposition / CMYK / workers ───────────────────
    "Vorgang läuft bereits — bitte warten.": "Operation already running — please wait.",
    "Prüfung läuft bereits — bitte warten.": "Check already running — please wait.",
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
    "Auf Format zuschneiden / skalieren": "Crop / scale to format",
    "  Felder laden": "  Load fields",
    "CMYK-Profil:": "CMYK profile:",
    "Benannte Profile nutzen die passende .icc-Datei aus {p0} — fehlt sie, wird generisch konvertiert.":
        "Named profiles use the matching .icc file from {p0} — if it is missing, a generic conversion is used.",
    "Rand oben": "Top margin",
    "unten": "bottom",
    "Rand links": "Left margin",
    "rechts": "right",
    "Abstand H": "Gap H",
    "V": "V",
    "Quellseiten in Originalgröße (100 %)": "Source pages at original size (100%)",
    "Seiten werden nicht verkleinert. Das Ausgabeformat muss groß "
    "genug sein, sonst meldet das Werkzeug, wie groß es sein müsste.":
        "Pages are not scaled down. The output format has to be large enough; "
        "if it is not, the tool reports the size it would need.",
    "Bei 100 % ist kein Platz: Seite {p0}×{p1} mm, Feld {p2}×{p3} mm. "
    "Nötig wäre ein Ausgabeformat von mindestens {p4}×{p5} mm.":
        "No room at 100%: page {p0}×{p1} mm, slot {p2}×{p3} mm. "
        "The output format would have to be at least {p4}×{p5} mm.",
    "Schnittmarken hinzufügen": "Add crop marks",
    "N-Up PDF speichern als": "Save N-Up PDF as",
    "Jede Seite wiederholt (ein Blatt je Seite)": "Repeat each page (one sheet per page)",
    "Abstände zu groß — kein Platz für Inhalt.": "Gaps too large — no room for content.",
    "Ränder zu groß — von der Seite bleibt nichts übrig.":
        "Margins too large — nothing left of the page.",

    # ── Static UI strings: menus, buttons, dialogs, merge/plugin panels ─────────
    "Folio": "Folio",
    "Deutsch": "Deutsch",
    "English": "English",
    "PDF (*.pdf)": "PDF (*.pdf)",
    "Python-Dateien (*.py)": "Python files (*.py)",
    "Mehrere PDFs öffnen": "Open multiple PDFs",
    "Datei öffnen": "Open file",
    "PDF(s) einfügen": "Insert PDF(s)",
    "PDFs einfügen": "Insert PDFs",
    "Extrahieren als": "Extract as",
    "Speichern als": "Save as",
    "Gehe zu Seite": "Go to page",
    "Kopieren": "Copy",
    "Alles auswählen": "Select all",
    "⚠ Inhalt wird beschnitten": "⚠ Content will be clipped",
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
    "Bild-Konvertierung fehlgeschlagen": "Image conversion failed",
    "LibreOffice fehlt": "LibreOffice missing",
    "LibreOffice wird benötigt um Office-Dateien zu öffnen.\nInstallation: sudo pacman -S libreoffice-still":
        "LibreOffice is required to open Office files.\nInstallation: sudo pacman -S libreoffice-still",
    "Office-Konvertierung fehlgeschlagen": "Office conversion failed",
    "Alle unterstützten Dateien (*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp *.docx *.doc *.xlsx *.xls *.pptx *.ppt *.odt *.ods *.odp *.rtf *.pages);;PDF (*.pdf);;Bilder (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp);;Office (*.docx *.doc *.xlsx *.xls *.pptx *.ppt *.odt *.ods *.odp *.rtf *.pages)":
        "All supported files (*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp *.docx *.doc *.xlsx *.xls *.pptx *.ppt *.odt *.ods *.odp *.rtf *.pages);;PDF (*.pdf);;Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp);;Office (*.docx *.doc *.xlsx *.xls *.pptx *.ppt *.odt *.ods *.odp *.rtf *.pages)",
    "z.B. Seite ": "e.g. page ",
    "z.B.  / {gesamt}": "e.g.  / {gesamt}",
    # Merge / multi-open panels
    "Dateien zusammenführen": "Merge files",
    "Dateien öffnen — Folio": "Open files — Folio",
    "Dateien sortieren und zusammenführen": "Sort and merge files",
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
    "Folio braucht es nur zum Öffnen und speichert es nicht.": "Folio only needs it to open the file and does not store it.",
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
    "Mehr Speicher hält mehr Seiten bereit. Bei großen Dokumenten muss Folio sie dann seltener neu zeichnen.": "More memory keeps more pages ready. Folio then has to redraw large documents less often.",
    "Bilder darüber werden beim Export verkleinert, kleinere bleiben, wie sie sind. PDF/X-3 wandelt Seiten mit Transparenz in dieser Auflösung um. Höher heißt größere Dateien und längeres Warten.": "Images above this are reduced on export, smaller ones stay as they are. PDF/X-3 converts pages with transparency at this resolution. Higher means larger files and longer waiting.",
    "Profil installieren?": "Install the profile?",
    "Angehakte Formate stehen in allen Werkzeugen und beim Drucken zur Auswahl.": "Ticked sizes are offered in every tool and when printing.",
    "Eine neue Sprache gilt ab dem nächsten Start von Folio.": "A new language applies from the next start of Folio.",
    "Geändert, noch nicht gespeichert": "Changed, not saved yet",
    "≈ {p0} GB — etwa {p1} Seiten üblicher Größe": "≈ {p0} GB — about {p1} pages of usual size",
    "Noch keine.": "None yet.",
    "Profil installiert: {p0}": "Profile installed: {p0}",
    "Profil fehlt ({p0}). Bis es installiert ist, exportiert Folio mit generischem CMYK und vermerkt das im Bericht.": "Profile missing ({p0}). Until it is installed, Folio exports with generic CMYK and notes that in the report.",
    "„{p0}“ wird als Profil für {p1} eingerichtet und gilt sofort.": "“{p0}” is set up as the profile for {p1} and applies at once.",
    "Installieren": "Install",
    "{p0} löschen": "Delete {p0}",
    "Rohbogen": "Untrimmed sheets",
    "Nordamerika": "North America",
    "Dateien öffnen": "Open files",
    "Was soll mit den Dateien passieren?": "What should happen with the files?",
    "Keine Auswahl": "No selection",
    "Drag & Drop zum Umsortieren": "Drag & drop to reorder",
    "  Drag & Drop zum Umsortieren  |  Klick zum Auswählen  |  Entf zum Entfernen":
        "  Drag & drop to reorder  |  Click to select  |  Del to remove",
    "Drag & Drop zum Umsortieren  ·  Strg/Shift zum Mehrfachauswählen":
        "Drag & drop to reorder  ·  Ctrl/Shift for multiple selection",
    "Entfernen  (Entf)": "Remove  (Del)",
    "✗  Abbrechen": "✗  Cancel",
    "{p0} Dateien": "{p0} files",
    "  Zusammenführen": "  Merge",
    "  Zusammenführen...": "  Merge...",
    "  Einzeln öffnen": "  Open separately",
    "  🔗  Zusammenführen  ": "  🔗  Merge  ",
    "Fehler: Keine Dateien konvertiert": "Error: no files converted",
    # ── Open dialogs / supported formats ──────────────────────────────────────
    "Datei öffnen…": "Open File…",
    "Mehrere Dateien öffnen…": "Open Multiple Files…",
    "Mehrere Dateien öffnen": "Open Multiple Files",
    "Alle unterstützten Dateien": "All supported files",
    "Bilder": "Images",
    "Office & Text": "Office & Text",
    "Alle Dateien": "All files",
    "Konvertiere {p0} …": "Converting {p0} …",
    "LibreOffice hat nicht innerhalb von 120 Sekunden geantwortet.":
        "LibreOffice did not respond within 120 seconds.",
    "LibreOffice hat keine PDF erzeugt.": "LibreOffice produced no PDF.",
    "Datei nicht gefunden": "File not found",
    "Format nicht unterstützt": "Format not supported",
    'Folio kann "{p0}" nicht öffnen.': 'Folio cannot open "{p0}".',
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
    "Seiten konnten nicht gerendert werden (poppler installiert?):\n{p0}":
        "Could not render pages (is poppler installed?):\n{p0}",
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
    "Ausschneiden  (Strg+X)": "Cut  (Ctrl+X)",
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
    "Nicht konvertierte Dateien": "Files that were not converted",
    "Diese Dateien fehlen im Ergebnis:\n\n{p0}":
        "These files are missing from the result:\n\n{p0}",
    "{p0} Datei(en) konnten nicht konvertiert werden":
        "{p0} file(s) could not be converted",
    "Seiten: ?": "Pages: ?",
    "Seiten: nach Konvertierung": "Pages: after conversion",
    "Seiten: nach Konvertierung bekannt": "Pages: known after conversion",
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
    '  Datei prüfen':
        '  Check file',
    'PDF/X-Prüfbericht erscheint hier...':
        'PDF/X check report appears here...',
    'PDF/X exportiert':
        'PDF/X exported',
    'Ghostscript: PDF/X-Konvertierung …':
        'Ghostscript: PDF/X conversion …',
    '(unbenannt)':
        '(unnamed)',
    'Das Ausgabeprofil beschreibt, für welche Druckbedingung die Datei separiert wurde. Es wird als Output-Intent eingebettet — die Druckerei liest daran ab, ob die Datei zu ihrer Maschine passt.':
        'The output profile records which printing condition the file was separated for. It is embedded as an output intent — the print shop reads it to tell whether the file suits their press.',
    'Ausgabeprofil:':
        'Output profile:',
    'Benannte Profile nutzen die passende .icc-Datei aus ~/.local/share/folio/icc/ — fehlt sie, wird ein generisches CMYK-Profil eingebettet und im Bericht vermerkt.':
        'Named profiles use the matching .icc file from ~/.local/share/folio/icc/ — without it a generic CMYK profile is embedded and the report says so.',
    'Die Ausgabe trägt keine PDF/X-Kennung.':
        'The output carries no PDF/X identifier.',
    'Die Ausgabe hat keinen Output-Intent.':
        'The output has no output intent.',
    'Der Output-Intent enthält kein ICC-Profil.':
        'The output intent contains no ICC profile.',
    '⚠  RGB vorhanden — wird beim Export nach CMYK konvertiert.':
        '⚠  RGB present — will be converted to CMYK on export.',
    '✓  Keine RGB-Farben gefunden.':
        '✓  No RGB colours found.',
    '✓  Jede Seite hat eine TrimBox.':
        '✓  Every page has a TrimBox.',
    'Ebenen (in PDF/X-3 nicht zulässig, werden aufgelöst):':
        'Layers (not permitted in PDF/X-3, resolved on export):',
    '✓  Keine Ebenen (OCG).':
        '✓  No layers (OCG).',
    'Ausgabebedingung: {p0}  ({p1})':
        'Output condition: {p0}  ({p1})',
    'PDF/X-Export abgeschlossen ({p0}).':
        'PDF/X export finished ({p0}).',
    'Der Export erzeugt {p0}: alle Farben in CMYK, alle Schriften eingebettet, Transparenz reduziert, TrimBox auf jeder Seite. Ebenen (OCG) werden dabei gemäß ihrer Standard-Sichtbarkeit aufgelöst — ausgeschaltete Ebenen sind in der Ausgabe nicht mehr enthalten.':
        'The export produces {p0}: all colour in CMYK, all fonts embedded, transparency flattened, a TrimBox on every page. Layers (OCG) are resolved by their default visibility — a layer switched off is not in the output.',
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
    '⚠  {p0} Seite(n) ohne TrimBox — wird beim Export ergänzt.':
        '⚠  {p0} page(s) without a TrimBox — added on export.',
    '   ✓ {p0} — sichtbar, wird eingerechnet':
        '   ✓ {p0} — visible, will be included',
    '   ✗ {p0} — ausgeschaltet, entfällt':
        '   ✗ {p0} — switched off, dropped',
    'Kein CMYK-ICC-Profil gefunden. PDF/X verlangt ein eingebettetes Ausgabeprofil.\n.icc-Datei nach {p0} legen.':
        'No CMYK ICC profile found. PDF/X requires an embedded output profile.\nPut the .icc file in {p0}.',
    "⚠  Profil '{p0}' nicht installiert — generische CMYK-Konvertierung verwendet.\n   .icc-Datei nach {p1} legen.":
        "⚠  Profile '{p0}' is not installed — generic CMYK conversion used.\n   Put the .icc file in {p1}.",
    'Druckfertige PDF/X-3 erzeugen.':
        'Produce a press-ready PDF/X-3.',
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
    'Ausgabebedingung: {p0}   ·   Bilder: {p1} dpi':
        'Output condition: {p0}   ·   Images: {p1} dpi',
    'Erzeugt {p0}: alle Farben in CMYK gegen das eingestellte Ausgabeprofil, alle Schriften eingebettet, Transparenz reduziert, Ebenen aufgelöst, Bilder auf Druckauflösung. Das Ergebnis wird geprüft, bevor es gespeichert wird.':
        'Produces {p0}: all colour in CMYK against the configured output profile, all fonts embedded, transparency flattened, layers resolved, images at press resolution. The result is checked before it is saved.',
    'Der Beschnitt hat sich verändert auf Seite(n): {p0} — die Datei wurde nicht gespeichert.':
        'The trim geometry changed on page(s): {p0} — the file was not saved.',
    '{p0} ({p1})':
        '{p0} ({p1})',
    'Druckvorstufe':
        'Prepress',
    'Ausgabebedingung:':
        'Output condition:',
    'Bildauflösung:':
        'Image resolution:',
    'Profil installieren…':
        'Install profile…',
    'Bilder über der eingestellten Auflösung werden beim PDF/X-Export\nreduziert — 300 dpi ist, was die Maschine belichten kann. Bilder\ndarunter bleiben unverändert.':
        'Images above the configured resolution are downsampled on PDF/X export\n— 300 dpi is what the press can image. Images below it are left\nunchanged.',
    'ICC-Profil auswählen':
        'Choose an ICC profile',
    'Profil installiert':
        'Profile installed',
    'Generisches CMYK — kein ICC-Profil nötig.':
        'Generic CMYK — no ICC profile needed.',
    'Kein Profil nötig':
        'No profile needed',
    'Die generische Ausgabebedingung braucht keine ICC-Datei.':
        'The generic output condition needs no ICC file.',
    'Kein CMYK-Profil':
        'Not a CMYK profile',
    'Profil installieren':
        'Install profile',
    'Installiert nach {p0}':
        'Installed to {p0}',
    '✓  Profil installiert: {p0}':
        '✓  Profile installed: {p0}',
    '✗  Profil fehlt ({p0}). Der Export nutzt so lange generisches CMYK und vermerkt das im Bericht. Mit „Profil installieren…“ eine heruntergeladene .icc-Datei hinzufügen.':
        '✗  Profile missing ({p0}). Until it is there the export uses generic CMYK and says so in the report. Use “Install profile…” to add a downloaded .icc file.',
    'Diese Datei ist kein CMYK-Profil ({p0}). Ein Profil in einem anderen Farbraum würde jeden Export falsch separieren.':
        'This file is not a CMYK profile ({p0}). A profile in another colour space would separate every export wrongly.',
    '„{p0}“ als Profil für {p1} installieren?':
        'Install “{p0}” as the profile for {p1}?',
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
    'Kein Anschnitt definiert — Endformat = Seitenformat':
        'No bleed defined — trim size = page size',
    'Schriften nicht eingebettet: {p0}':
        'Fonts not embedded: {p0}',
    'Bilder unter {p0} dpi: {p1}':
        'Images below {p0} dpi: {p1}',
    'Bildauflösung mindestens {p0} dpi':
        'Image resolution at least {p0} dpi',
    'Ebenen: {p0} sichtbar, {p1} ausgeschaltet — beim PDF/X-Export wird beides aufgelöst':
        'Layers: {p0} visible, {p1} switched off — the PDF/X export resolves both',
    'Anschnitt nur auf einem Teil der Seiten (ohne TrimBox: {p0})':
        'Bleed on only some pages (no TrimBox on: {p0})',
    'Anschnitt: {p0} mm': 'Bleed: {p0} mm',
    'Anschnitt: {p0}–{p1} mm': 'Bleed: {p0}–{p1} mm',
    '{p0} — knapp, üblich sind 3 mm':
        '{p0} — tight; 3 mm is usual',
    'Seite {p0} ({p1} dpi)':
        'page {p0} ({p1} dpi)',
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
    'Keine Transparenz — Vektoren bleiben Vektoren':
        'No transparency — vectors stay vectors',
    'Transparenz auf {p0} Seite(n) — beim PDF/X-Export werden diese Seiten in Pixel umgewandelt (Vektoren gehen dort verloren) und der Export dauert entsprechend länger: {p1}':
        'Transparency on {p0} page(s) — the PDF/X export converts those pages to pixels (vectors are lost there) and takes correspondingly longer: {p1}',
    'Alle Farben in CMYK gegen das eingestellte Ausgabeprofil, alle Schriften eingebettet, Bilder auf Druckauflösung. Vektoren und Schrift bleiben scharf in jeder Größe. Das Ergebnis wird geprüft, bevor es gespeichert wird.':
        'All colour in CMYK against the configured output profile, all fonts embedded, images at press resolution. Vectors and type stay sharp at any size. The result is checked before it is saved.',
    '{p0}   ·   {p1}   ·   Bilder: {p2} dpi':
        '{p0}   ·   {p1}   ·   Images: {p2} dpi',
    'Transparenz auf {p0} Seite(n) — PDF/X-3 kann sie nicht darstellen, diese Seiten werden in Pixel umgewandelt (Vektoren gehen dort verloren) und der Export dauert entsprechend länger: {p1}':
        'Transparency on {p0} page(s) — PDF/X-3 cannot represent it, so those pages are converted to pixels (vectors are lost there) and the export takes correspondingly longer: {p1}',
    'Transparenz auf {p0} Seite(n) — PDF/X-4 behält sie, nichts wird gerastert':
        'Transparency on {p0} page(s) — PDF/X-4 keeps it, nothing is rasterised',
    'Standard:':
        'Standard:',
    'Gilt für zwei Dinge: Bilder über diesem Wert werden reduziert\n(darunterliegende bleiben unverändert). Bei PDF/X-3 werden Seiten\nmit Transparenz in dieser Auflösung in Pixel umgewandelt; dabei\ngehen dort auch Vektoren und Schrift als solche verloren.\nPDF/X-4 erhält die Transparenz.\nHöher heißt größere Dateien und längere Exportzeiten.':
        'Images above this value are downsampled; those below are left alone.\nIn PDF/X-3, pages with transparency are converted to pixels at this\nresolution, including their vector artwork and text. PDF/X-4 preserves\ntransparency. Higher values mean larger files and longer exports.',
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
    '  Komprimieren':
        '  Compress',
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
    "Mindestens eine PDF hinzufügen.": "Add at least one PDF.",
    "Bilder hinzufügen.": "Add images.",
    "Keine Formularfelder gefunden.": "No form fields found.",
    "Rendere Seiten …": "Rendering pages …",
    "Starte ocrmypdf …": "Starting ocrmypdf …",
    "N-Up läuft …": "N-Up running …",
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
    "Bilder werden exportiert …": "Exporting images …",
    "Ghostscript: komprimiere …": "Ghostscript: compressing …",
    "Ghostscript: CMYK-Konvertierung …": "Ghostscript: converting to CMYK …",
    "Ghostscript: reduziere …": "Ghostscript: flattening …",
    "Komprimiere Streams …": "Compressing streams …",
    "Prüfe Seiten …": "Checking pages …",
    "Komprimiere …": "Compressing …",
    "CMYK-Konvertierung …": "Converting to CMYK …",
    "Ghostscript hat keine Ausgabedatei erzeugt.": "Ghostscript produced no output file.",
    "Konvertierte Seiten prüfen …": "Verifying converted pages …",
    "Drucker-Standard": "Printer default",
    "Papierfach:": "Paper source:",
    "  (Standard)": "  (default)",
    "Aus welchem Schacht das Papier gezogen wird.\nDrucker-Standard: keine Vorgabe senden — die Warteschlange entscheidet.":
        "Which tray the paper is drawn from.\nPrinter default: send no preference — the queue decides.",
    "Drucker-Standard: keine Vorgabe senden — der Drucker bzw. die Warteschlange entscheidet.\nDie Farbinformation bleibt in jedem Fall in der Datei erhalten.":
        "Printer default: send no preference — the printer or queue decides.\nThe colour information is kept in the file either way.",
    "Dieser Drucker meldet nur Graustufen — die Farbe bleibt in der Datei erhalten und kann anderswo gedruckt werden.":
        "This printer reports greyscale only — the colour stays in the file and can be printed elsewhere.",
    "Aktuelle Seite kann nicht ermittelt werden — bitte »Alle Seiten« oder einen Bereich wählen.":
        "Cannot determine the current page — please choose \u00abAll pages\u00bb or a range.",
    "{p0} Dateien zusammengeführt ({p1} Seiten)": "{p0} files merged ({p1} pages)",
    "Keine der gewählten Dateien enthielt Seiten.": "None of the selected files contained any pages.",
    "Ohne Seiten übersprungen: {p0}": "Skipped, no pages: {p0}",
    "Reduzieren hat Seiteninhalt entfernt — die Datei wurde nicht gespeichert. Bitte ohne 'Reduzieren' erneut speichern.":
        "Flattening removed page content — the file was not saved. Please save again without 'flatten'.",
    "Reduzieren hat die ausgefüllten Werte nicht ins Seitenbild übernommen — die Datei wurde nicht gespeichert. Bitte ohne 'Reduzieren' erneut speichern.":
        "Flattening did not transfer the filled-in values onto the page — the file was not saved. Please save again without 'flatten'.",
    "Komprimierung hat die Seitenzahl verändert ({p0} → {p1}) — Datei nicht gespeichert.":
        "Compression changed the page count ({p0} → {p1}) — file not saved.",
    "Komprimierung hat Seite(n) beschädigt: {p0} — Datei nicht gespeichert.":
        "Compression damaged page(s): {p0} — file not saved.",
    "Reduzieren hat Seite(n) beschädigt: {p0} — die unreduzierte Datei wurde behalten.":
        "Flattening damaged page(s): {p0} — the unflattened file was kept.",
    "Seitenzahl": "page count",
    "Farbumwandlung hat Seite(n) {p0} geschwärzt — es wird ohne Umwandlung gedruckt.":
        "Colour conversion blacked out page(s) {p0} — printing without conversion.",
    "ACHTUNG: {p0} Seite(n) wurden bei der Konvertierung beschädigt und blieben deshalb unverändert: {p1}":
        "WARNING: {p0} page(s) were damaged by the conversion and were therefore left unchanged: {p1}",
    "Prüfe Seite {p0} / {p1} …{p2}": "Verifying page {p0} / {p1} …{p2}",
    "Seite {p0} erneut versuchen …": "Retrying page {p0} …",
    "{p0} Seite(n) einzeln nachkonvertiert.": "{p0} page(s) re-converted individually.",
    "ACHTUNG: {p0} Seite(n) wurden bei der Konvertierung beschädigt und blieben deshalb unverändert farbig: {p1}":
        "WARNING: {p0} page(s) were damaged by the conversion and were therefore left unchanged, in colour: {p1}",
    "Ghostscript beendet mit Code {p0}": "Ghostscript exited with code {p0}",
    "Ghostscript hat nach 15 Minuten nicht geantwortet und wurde abgebrochen. Die PDF ist vermutlich beschädigt oder sehr groß.":
        "Ghostscript did not respond within 15 minutes and was aborted. The PDF is probably damaged or very large.",
    "{p0} Seite(n) konnte Ghostscript nicht umwandeln und blieben farbig.":
        "Ghostscript could not convert {p0} page(s); they were left in colour.",
    "Dokument hat nur {p0} Seiten.": "Document only has {p0} pages.",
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
    "Aus Bildern": "From images",
    "Ebenen verarbeitet": "Layers processed",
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
    "Nicht verschlüsselt": "Not encrypted",
    "Gemischte Ausrichtungen": "Mixed orientations",
    "Einheitlich: {p0}": "Uniform: {p0}",
    "Keine Farbseiten erkannt": "No color pages detected",
    "Farbseiten: {p0}": "Color pages: {p0}",
    "BERICHT -- {p0}": "REPORT -- {p0}",
    "PROBLEME ({p0}):": "ISSUES ({p0}):",
    "BESTANDEN:": "PASSED:",
    "Die Ausgabe hat keinen PDF/X-Output-Intent.": "The output has no PDF/X output intent.",
    "Das eingebettete Ausgabeprofil ist ungültig.": "The embedded output profile is invalid.",
    "Die Seitengröße für die Rasterung konnte nicht bestimmt werden.": "The page size for rasterization could not be determined.",
    "Die Seite ist für eine sichere Rasterung zu groß.": "The page is too large to rasterize safely.",
    "Die PDF/X-3-Ausgabe enthält Transparenz auf Seite(n): {p0}": "The PDF/X-3 output contains transparency on page(s): {p0}",
    "BESTANDEN": "PASSED",
    "FEHLER ({p0} Problem(e))": "FAILED ({p0} issue(s))",
    "Farbraum: {p0}": "Color space: {p0}",
    "nicht erkennbar": "not recognizable",
    "Die ausgewählten Prüfungen haben keine Probleme gefunden.": "The selected checks found no problems.",
    "Keine wirksamen Prüfungen ausgewählt.": "No applicable checks selected.",
    "✓  CMYK — druckfertig.": "✓  CMYK — print-ready.",
    "Profil: {p0}  ({p1})": "Profile: {p0}  ({p1})",
    "Profil: Standard (generisch)": "Profile: Standard (generic)",
    "⚠  Gemischt (RGB + CMYK) — vor Profidruck vollständig in CMYK umwandeln.": "⚠  Mixed (RGB + CMYK) — convert fully to CMYK before professional printing.",
    "⚠  RGB — vor Profidruck in CMYK umwandeln.": "⚠  RGB — convert to CMYK before professional printing.",
    "ℹ  Farbraum nicht eindeutig erkennbar.": "ℹ  Color space not clearly recognizable.",
    "⚠  Einige RGB-Bilder noch vorhanden (eingebettete Profile).": "⚠  Some RGB images still present (embedded profiles).",
    "✓  Farbraum erfolgreich in CMYK konvertiert.": "✓  Color space successfully converted to CMYK.",
    "(Verifikation nicht möglich)": "(Verification not possible)",
    "⚠  RGB-Farbräume sind in der Ausgabe noch vorhanden.": "⚠  RGB color spaces are still present in the output.",
    "⚠  Farbräume konnten nicht vollständig geprüft werden.": "⚠  Color spaces could not be checked completely.",
    "✓  Bei der Farbraumprüfung wurde kein RGB gefunden.": "✓  No RGB was found by the color space check.",
    "ℹ  Nicht alle Farbräume lassen sich eindeutig beurteilen.": "ℹ  Not all color spaces can be assessed conclusively.",
    "ℹ  CMYK erkannt; weitere Druckprüfungen bleiben nötig.": "ℹ  CMYK detected; further print checks are still needed.",
    "Farbraumprüfung der Ausgabe fehlgeschlagen.": "Checking the output color spaces failed.",
    "Ghostscript fehlt — {p0}": "Ghostscript is missing — {p0}",
    "Komprimiert": "Compressed",
    "Anmerkungen auf Seite {p0} konnten nicht geprüft werden.": "Annotations on page {p0} could not be checked.",
    "Graustufen kann interaktive Formularfelder nicht erhalten. Bitte diese vor der Konvertierung einbetten oder entfernen.": "Grayscale conversion cannot preserve interactive form fields. Please flatten or remove them before conversion.",
    "Seite {p0} enthält Anmerkungen, die bei der Graustufen-Konvertierung verloren gehen könnten. Bitte diese vorher einbetten oder entfernen.": "Page {p0} contains annotations that grayscale conversion could lose. Please flatten or remove them first.",
    "Seite {p0} enthält Anmerkungen oder Formularfelder. Die Tesseract-Ersatzmethode würde diese entfernen; bitte ocrmypdf verwenden oder sie vorher reduzieren oder entfernen.": "Page {p0} contains annotations or form fields. The Tesseract fallback would remove them; use ocrmypdf or flatten or remove them first.",
    "Eine zugeschnittene Seite enthält Anmerkungen oder Formularfelder. Bitte diese vor der OCR reduzieren oder entfernen.": "A cropped page contains annotations or form fields. Flatten or remove them before OCR.",
    "Die Standardsichtbarkeit der Ebenen ist nicht eindeutig.": "The default layer visibility is ambiguous.",
    "▲  Hoch": "▲  Up",
    "▼  Runter": "▼  Down",
    "✕  Entfernen  (Entf)": "✕  Remove  (Del)",
    "am Ende": "at the end",
    "LibreOffice nicht gefunden.\nsudo pacman -S libreoffice-still": "LibreOffice not found.\nsudo pacman -S libreoffice-still",
    "Nicht unterstützt: {p0}": "Not supported: {p0}",
    "Verarbeite: {p0}": "Processing: {p0}",
    # Plugin manager
    "Installierte Plugins:": "Installed plugins:",
    "Installiert. Nach Neustart aktiv.": "Installed. Active after restart.",
    "Buttons oben verwenden.": "Use the buttons above.",
    "Plugin-Ordner:  {p0}": "Plugin folder:  {p0}",
    "Lege eine .py-Datei mit einer BasePanel-Unterklasse und PLUGIN_NAME in den Plugin-Ordner. Nach einem Neustart erscheint das Plugin in der Seitenleiste.":
        "Place a .py file with a BasePanel subclass and PLUGIN_NAME in the plugin folder. After a restart the plugin appears in the sidebar.",
    "Name:    {p0}\nTitel:   {p1}\nInfo:    {p2}": "Name:    {p0}\nTitle:   {p1}\nInfo:    {p2}",
    # Tool names, window controls, plugin subtitle (tr'd at use-site)
    "N-Up Layout": "N-Up Layout",
    "Aktiv": "On",
    "Zum Ein- oder Ausschalten von N-Up anklicken.": "Click to turn N-Up on or off.",
    "Schnittmarkenmuster": "Crop mark pattern",
    "Das Schnittmarkenmuster wird im Abschnitt Endformat gewählt.":
        "Choose the crop mark pattern in the TrimBox section.",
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
    "Zuschneiden / Skalieren anwenden": "Apply Crop / Scale to each page",
    "Blattgröße, BleedBox und TrimBox vor dem Anordnen auf jede Seite anwenden.":
        "Apply the page size, BleedBox and TrimBox to each page before arranging them.",
    "Blattränder": "Sheet margins",
    "Platzierung im Raster": "Placement in grid",
    "Seitengröße beibehalten (100 %)": "Keep page size (100%)",
    "Ohne Auswahl werden alle Seiten angeordnet.": "With no selection, all pages are arranged.",
    "Reihenfolge der Quellseiten": "Source page order",
    "Spalten": "Columns",
    "Zeilen": "Rows",
    "Horizontaler Abstand": "Horizontal gap",
    "Vertikaler Abstand": "Vertical gap",
    "Schnittmarken für das Blatt": "Add sheet crop marks",
    "Schnittmarken je Motiv": "Add crop marks per piece",
    "Schnittmarken entlang der Außenkanten des Rasters.": "Add crop marks at the grid's outer edges.",
    "Plugin-Manager": "Plugin Manager",
    "Minimieren": "Minimize",
    "Maximieren": "Maximize",
    "Schließen": "Close",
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
    "In Graustufen umwandeln …": "Convert to grayscale …",
    "Farbseiten": "Colour pages",
    "Graustufenseiten": "Grayscale pages",
    "keine": "none",
    "schon grau": "already grey",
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
    "1 Seite wird umgewandelt.": "1 page will be converted.",
    "{p0} Seiten werden umgewandelt.": "{p0} pages will be converted.",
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
    "Einzelne Seite zeigen": "Show a single page",
    "Druckbogen zeigen": "Show the printed sheet",
    "Druckbogen zeigen (N-Up ist aus)": "Show the printed sheet (N-Up is off)",
    # Start page
    "Datei hier ablegen": "Drop a file here",
    "PDF, Bilder, Office- und PostScript-Dateien": "PDF, images, Office and PostScript files",
    "Eigene Werkzeuge installieren und verwalten.": "Install and manage custom tools.",

    # ── Dynamic status / progress messages (f-string templates) ─────────────────
    "Fehler: {p0}": "Error: {p0}",
    "Ghostscript-Fehler:\n{p0}": "Ghostscript error:\n{p0}",
    "Vorschau: {p0}": "Preview: {p0}",
    "Ergebnis geöffnet: {p0}": "Result opened: {p0}",
    "Gespeichert: {p0}": "Saved: {p0}",
    "Gespeichert als: {p0}": "Saved as: {p0}",
    "Speicherfehler: {p0}": "Could not save: {p0}",
    "Diese Seite kann nicht dargestellt werden.": "This page cannot be displayed.",
    "Seiten werden zugeschnitten …": "Cropping pages …",
    "Die Seiten wurden inzwischen geändert. Bitte erneut zuschneiden.":
        "The pages have changed in the meantime. Please crop again.",
    "Gespeichert: {p0} Seiten": "Saved: {p0} pages",
    "Gespeichert: {p0} Seiten -> {p1}": "Saved: {p0} pages -> {p1}",
    "Text gespeichert: {p0}": "Text saved: {p0}",
    "Seite {p0}": "Page {p0}",
    "Seite {p0} / {p1}": "Page {p0} / {p1}",
    "Seite {p0}   ({p1} / {p2} ausgewählt)": "Page {p0}   ({p1} / {p2} selected)",
    "Seite (1 – {p0}):": "Page (1 – {p0}):",
    "nach Seite {p0}": "after page {p0}",
    "{p0} Seiten": "{p0} pages",
    "+{p0} Seiten": "+{p0} pages",
    "{p0} Seiten ausgewählt": "{p0} pages selected",
    "{p0} Seiten: {p1}": "{p0} pages: {p1}",
    "{p0} Seite(n) bearbeitet.": "{p0} page(s) processed.",
    "{p0} Seite(n) gelöscht.  Strg+Z = Rückgängig.": "{p0} page(s) deleted.  Ctrl+Z = Undo.",
    "{p0} Seite(n) kopiert.  Strg+V = Einfügen (auch in anderen Tabs).": "{p0} page(s) copied.  Ctrl+V = Paste (also in other tabs).",
    "{p0} Seite(n) ausgeschnitten.  Strg+V = Einfügen.": "{p0} page(s) cut.  Ctrl+V = Paste.",
    "{p0} Seite(n) eingefügt.": "{p0} page(s) pasted.",
    "{p0} Seite(n) extrahiert.": "{p0} page(s) extracted.",
    "{p0} Seite(n) als neuer Tab geöffnet.": "{p0} page(s) opened as a new tab.",
    "OK: {p0} Seite(n) {p1} eingefügt": "OK: {p0} page(s) {p1} inserted",
    "Datei {p0}": "File {p0}",
    "Datei {p0} von {p1}": "File {p0} of {p1}",
    "Datei:   {p0}": "File:   {p0}",
    "Seiten: {p0}": "Pages: {p0}",
    "Seiten:  {p0}": "Pages:  {p0}",
    "Seiten: {p0}  |  {p1} KB": "Pages: {p0}  |  {p1} KB",
    "Größe: {p0:.0f} KB": "Size: {p0:.0f} KB",
    "Masse: {p0:.0f} × {p1:.0f} mm": "Size: {p0:.0f} × {p1:.0f} mm",
    "Farbprofil: {p0}": "Color profile: {p0}",
    "{p0} Datei(en)": "{p0} file(s)",
    "{p0} Datei(en) ausgewählt": "{p0} file(s) selected",
    "{p0} Dateien ausgewählt": "{p0} files selected",
    "{p0} Dateien zusammengeführt": "{p0} files merged",
    "In {p0} Dateien aufgeteilt": "Split into {p0} files",
    "Teil 1 von {p0}": "Part 1 of {p0}",
    "  Zusammenführen  ({p0})": "  Merge  ({p0})",
    "  Einzeln öffnen  ({p0})": "  Open separately  ({p0})",
    "  —  {p0} werden noch konvertiert": "  —  {p0} still converting",
    "  🔗  Konvertieren & zusammenführen  ({p0})": "  🔗  Convert & merge  ({p0})",
    "Konvertierung fehlgeschlagen:\n{p0}": "Conversion failed:\n{p0}",
    "Konvertierung abgeschlossen.\n{p0}\n{p1}": "Conversion complete.\n{p0}\n{p1}",
    "PDF aus {p0} Bildern erstellt": "PDF created from {p0} images",
    "{p0} Bilder exportiert": "{p0} images exported",
    "Seitenzahlen auf {p0} Seiten hinzugefügt": "Page numbers added to {p0} pages",
    "Broschüre: {p0} Seiten auf {p1} Blattseiten.": "Booklet: {p0} pages on {p1} sheet sides.",
    "{p0}×{p1}-up: {p2} Seiten auf {p3} Bögen.": "{p0}×{p1}-up: {p2} pages on {p3} sheets.",
    "Fertig. {p0} Seiten auf {p1} Blatt ({p2}×{p3}).": "Done. {p0} pages on {p1} sheets ({p2}×{p3}).",
    "Fertig. {p0} → {p1}  ({p2}%)": "Done. {p0} → {p1}  ({p2}%)",
    "Formular ausgefüllt ({p0} Felder)": "Form filled ({p0} fields)",
    "{p0} Feld(er) geladen.": "{p0} field(s) loaded.",
    "{p0} Ebene(n) gefunden.": "{p0} layer(s) found.",
    "OCR Seite {p0} / {p1} …": "OCR page {p0} / {p1} …",
    "--- Seite {p0} ---\n": "--- Page {p0} ---\n",
    "OCR abgeschlossen ({p0})": "OCR complete ({p0})",
    "OCR abgeschlossen — Text gespeichert ({p0})": "OCR complete — text saved ({p0})",
    "Seite {p0}: max={p1}, farbig={p2}%": "Page {p0}: max={p1}, color={p2}%",
    "Seite {p0}: {p1:.0f}x{p2:.0f}pt != {p3:.0f}x{p4:.0f}pt": "Page {p0}: {p1:.0f}x{p2:.0f}pt != {p3:.0f}x{p4:.0f}pt",
    "⚠  Profil '{p0}' nicht installiert — generische CMYK-Konvertierung verwendet.\n   .icc-Datei nach ~/.local/share/folio/icc/ legen.":
        "⚠  Profile '{p0}' not installed — using generic CMYK conversion.\n   Place the .icc file in ~/.local/share/folio/icc/.",

    "Eigenschaften…": "Properties…",
    "{p0} (im Drucker eingestellt)": "{p0} (set on the printer)",
    "Der Druckertreiber antwortet nicht. Ist der Drucker erreichbar?":
        "The printer driver does not answer. Can the printer be reached?",
    "Die Druckereigenschaften konnten nicht geöffnet werden: {p0}":
        "The printer properties could not be opened: {p0}",
    "Die Druckereigenschaften gelten für diesen Auftrag.":
        "The printer properties apply to this job.",
    "Der Druckertreiber übernimmt das Papierformat {wanted} mm nicht, er ist auf {found} mm eingestellt. Bitte das Format unter „Eigenschaften“ wählen und die Papiergröße auf „Wie im Drucker eingestellt“ lassen.":
        "The printer driver does not accept the paper size {wanted} mm, it is set to {found} mm. Please choose the size under “Properties” and leave the paper size on “As set on the printer”.",
    "Kein Dateimanager gefunden.": "No file manager was found.",
    "Die Datei ist in einem anderen Programm geöffnet oder schreibgeschützt: {p0}":
        "The file is open in another program or write-protected: {p0}",

    # ── Settings dialog ───────────────────────────────────────────────────────
    "Leistung": "Performance",
    "Design:": "Theme:",
    "Hell": "Light",
    "Dunkel": "Dark",
    "Vorschau-Threads:": "Preview threads:",
    "Voraus-Rendering:": "Pre-rendering:",
    "Seiten": "Pages",
    "% RAM": "% RAM",
    "Abbrechen": "Cancel",

    # ── Common section labels ─────────────────────────────────────────────────
    "BILDER  nach  PDF": "IMAGES  to  PDF",
    "PDF  nach  BILDER  (aktuell geöffnete PDF)": "PDF  to  IMAGES  (currently open PDF)",

    # ── Compress panel ────────────────────────────────────────────────────────
    "Methode:": "Method:",
    "Ghostscript (empfohlen)": "Ghostscript (recommended)",
    "pikepdf (schnell, verlustfrei)": "pikepdf (fast, lossless)",
    "GS Qualität:": "GS Quality:",
    "Screen (72 dpi)": "Screen (72 dpi)",
    "Ebook (150 dpi)": "Ebook (150 dpi)",
    "Printer (300 dpi)": "Printer (300 dpi)",
    "Prepress (300 dpi, Farbtreue)": "Prepress (300 dpi, color accurate)",
    "Default": "Default",
    "Ausgabe:": "Output:",
    "Neue Datei erstellen": "Create new file",
    "Original überschreiben": "Overwrite original",
    "Screen  (72 dpi — Web)": "Screen  (72 dpi — Web)",
    "Ebook   (150 dpi — Tablet)": "Ebook   (150 dpi — Tablet)",
    "Drucker (300 dpi — Standard)": "Printer (300 dpi — Standard)",
    "Vordruck (300 dpi — Profidruck)": "Prepress (300 dpi — Professional)",

    # ── Crop / Scale panel ────────────────────────────────────────────────────
    "Format:": "Format:",
    "Breite (mm):": "Width (mm):",
    "Höhe (mm):": "Height (mm):",
    "Ausrichtung:": "Orientation:",
    "Hochformat": "Portrait",
    "Querformat": "Landscape",
    "Skalieren (Inhalt anpassen)": "Scale (fit content)",
    "Zuschneiden (Ränder abschneiden)": "Crop (cut margins)",
    "Alle Seiten": "All pages",
    "Auswahl...": "Selection...",

    # ── Page numbers panel ────────────────────────────────────────────────────
    "Position:": "Position:",
    "Unten Mitte": "Bottom center",
    "Unten Rechts": "Bottom right",
    "Unten Links": "Bottom left",
    "Oben Mitte": "Top center",
    "Oben Rechts": "Top right",
    "Oben Links": "Top left",
    "Schriftgrösse:": "Font size:",
    "Startnummer:": "Start number:",
    "Arabisch (1, 2, 3)": "Arabic (1, 2, 3)",
    "Römisch (i, ii, iii)": "Roman (i, ii, iii)",
    "Präfix:": "Prefix:",
    "Suffix:": "Suffix:",

    # ── Image → PDF panel ─────────────────────────────────────────────────────
    "Bilder hinzufügen": "Add images",
    "Entfernen": "Remove",
    "Hoch": "Up",
    "Runter": "Down",
    "Seitenformat:": "Page format:",
    "An Seite anpassen": "Fit to page",

    # ── Grayscale panel ───────────────────────────────────────────────────────
    "Ghostscript": "Ghostscript",
    "pikepdf + Pillow": "pikepdf + Pillow",

    # ── Forms panel ───────────────────────────────────────────────────────────
    "Aktion:": "Action:",
    "Formularfelder einbetten (flatten)": "Flatten form fields",
    "Formularfelder entfernen": "Remove form fields",
    "Felder laden": "Load fields",

    # ── OCR panel ─────────────────────────────────────────────────────────────
    "Sprache:": "Language:",
    "Deutsch (deu)": "German (deu)",
    "Englisch (eng)": "English (eng)",
    "Deutsch + Englisch": "German + English",
    "Engine:": "Engine:",
    "ocrmypdf (empfohlen)": "ocrmypdf (recommended)",
    "DPI:": "DPI:",
    "Durchsuchbare PDF erstellen": "Create searchable PDF",
    "Nur Text extrahieren": "Extract text only",

    # ── Preflight panel ───────────────────────────────────────────────────────
    "Schriften eingebettet": "Fonts embedded",
    "Transparenz vorhanden": "Transparency present",
    "Überdrucken aktiv": "Overprint active",
    "CMYK-Farbraum": "CMYK color space",
    "Bildauflösung < 150 dpi": "Image resolution < 150 dpi",
    "Anschnitt vorhanden": "Bleed present",
    "Seitenformat prüfen": "Check page format",
    "Prüfen": "Check",

    # ── Color profile panel ───────────────────────────────────────────────────
    "Profil:": "Profile:",
    "Profil einbetten": "Embed profile",
    "Profil entfernen": "Remove profile",
    "Aktuelles Profil:": "Current profile:",
    "Kein Profil eingebettet": "No profile embedded",

    # ── Imposition panel ──────────────────────────────────────────────────────
    "Layout:": "Layout:",
    "2-seitig (Booklet)": "2-up (Booklet)",
    "4-seitig": "4-up",
    "Ausschuss (Drucker)": "Imposition (printer)",
    "Rand (mm):": "Margin (mm):",

    # ── File dialog strings ───────────────────────────────────────────────────
    "PDF öffnen": "Open PDF",
    "PDF Dateien (*.pdf)": "PDF Files (*.pdf)",
    "PDF speichern als": "Save PDF as",
    "Ausgabe-Ordner wählen": "Select output folder",
    "PDFs öffnen": "Open PDFs",
    "Bilder öffnen": "Open images",
    "Bilder (*.png *.jpg *.jpeg *.tiff *.tif *.bmp *.webp)":
        "Images (*.png *.jpg *.jpeg *.tiff *.tif *.bmp *.webp)",

    # ── all_tools.py panel strings ────────────────────────────────────────────
    "PDFs hinzufügen. Reihenfolge per Drag & Drop.":
        "Add PDFs. Drag & drop to reorder.",
    "+ Hinzufügen": "+ Add",
    "- Entfernen": "- Remove",
    "  Zusammenführen und speichern...": "  Merge and save...",
    "Verwendet die aktuell im Viewer geöffnete PDF.":
        "Uses the currently open PDF in the viewer.",
    "Jede Seite als eigene Datei": "Each page as separate file",
    "Nach Seitenbereichen  (z.B. 1-3, 5, 7-9)": "By page ranges  (e.g. 1-3, 5, 7-9)",
    "Alle N Seiten": "Every N pages",
    "z.B. 1-3, 5, 7-9": "e.g. 1-3, 5, 7-9",
    "Seitenbereiche:": "Page ranges:",
    "Seiten pro Teil:": "Pages per part:",
    "  Trennen und in Ordner speichern...": "  Split and save to folder...",
    "Qualitätsstufe:": "Quality level:",
    "Ghostscript verwenden (empfohlen)": "Use Ghostscript (recommended)",
    "Bilder hinzufügen. Reihenfolge per Drag & Drop.":
        "Add images. Drag & drop to reorder.",
    "+ Bilder": "+ Images",
    "  In PDF umwandeln...": "  Convert to PDF...",
    "Ausgabeformat:": "Output format:",
    "Auflösung:": "Resolution:",
    "  Seiten als Bilder exportieren...": "  Export pages as images...",
    "  Seiten analysieren": "  Analyze pages",
    "Ergebnis  (Grau = wird konvertiert, Rot = bleibt unverändert):":
        "Result  (grey = will be converted, red = stays unchanged):",
    "Erste N Seiten überspringen:": "Skip first N pages:",
    "Schriftgröße (pt):": "Font size (pt):",
    "Abstand vom Rand (pt):": "Distance from edge (pt):",
    "Alle gleich": "All equal",
    "Auf Null setzen": "Reset to zero",
    "Skalieren": "Scale",
    "Skalierung": "Scale",
    "Zeigt, wie gross die Seite durch Format und Ränder wird. Eingabe skaliert die ganze Seite zentriert auf diesen Wert.":
        "Shows how big the page becomes from Format and margins. "
        "Typing a value scales the whole page, centred, to that amount.",
    "Inhalt in das neue Format einpassen": "Fit content into the new size",
    "Proportionen beibehalten": "Keep proportions",
    "Alle PDF-Seiten": "All PDF pages",
    "Modus:": "Mode:",
    "Letzte Seite mit Leerseiten auffüllen": "Fill last page with blank pages",
    "Nach dem Speichern reduzieren (für Druck)": "Flatten after saving (for printing)",
    "Erwartetes Format:": "Expected format:",
    "Seiten begradigen": "Deskew pages",
    "Seiten mit Text überspringen": "Skip pages with text",
    "Beliebige Größe": "Any size",
    "Seitenformat korrekt": "Page format correct",
    "Einheitliche Ausrichtung": "Consistent orientation",
    "Farbige Seiten erkennen": "Detect color pages",
    "Nicht passwortgeschützt": "Not password protected",
    "Bericht:": "Report:",
    "Prüfung starten...": "Start check...",

    # ── NUp panel ─────────────────────────────────────────────────────────────
    "Mehrere Seiten auf einem Blatt — mit Rand- und Abstandssteuerung.":
        "Multiple pages per sheet — with margin and gap controls.",
    "Alle Seiten der Reihe nach": "All pages in sequence",
    "Schneiden und Stapeln (einseitig)": "Cut and stack (single-sided)",
    "Schneiden und Stapeln (beidseitig)": "Cut and stack (double-sided)",
    "Blattseite": "Sheet side",
    "Vorderseite": "Front",
    "Rückseite": "Back",
    "Blatt {p0} / {p1} · {p2}": "Sheet {p0} / {p1} · {p2}",
    "Schneiden und Stapeln: Einseitig drucken, Blattreihenfolge beibehalten, schneiden und die Stapel zeilenweise von links nach rechts aufeinanderlegen (erster Stapel oben).": "Cut and stack: Print single-sided, keep sheets in order, cut, then stack the piles from left to right, row by row (first pile on top).",
    "Schneiden und Stapeln: Beidseitig drucken (lange Seite, Hochformat), Blattreihenfolge beibehalten, schneiden und die Stapel zeilenweise von links nach rechts aufeinanderlegen (erster Stapel oben). Aufeinanderfolgende Quellseiten bilden Vorder- und Rückseite desselben Stücks; die Rückseite ist zeilenweise horizontal gespiegelt.": "Cut and stack: Print double-sided (long edge, portrait), keep sheets in order, cut, then stack the piles from left to right, row by row (first pile on top). Consecutive source pages form the front and back of the same piece; back-side slots are mirrored horizontally within each row.",
    "Nur aktuelle Seite (wiederholt)": "Current page only (repeated)",
    "Seitenbereich:": "Page range:",
    "Quelle:": "Source:",
    "Bereich:": "Range:",
    "Spalten:": "Columns:",
    "Zeilen:": "Rows:",
    "Quellseite um 90° drehen": "Rotate source page 90°",
    "Wie Quellseite × Raster  (automatisch)": "Match source × grid  (auto)",
    "Rand oben:": "Top margin:",
    "Rand unten:": "Bottom margin:",
    "Rand links:": "Left margin:",
    "Rand rechts:": "Right margin:",
    "Abstand H:": "H gap:",
    "Abstand V:": "V gap:",
    "Alle Ränder gleich": "All margins equal",
    "Beide Abstände gleich": "Both gaps equal",
    "Vorschau (erstes Blatt)": "Preview (first sheet)",
    "N-Up erstellen": "Create N-Up",
    "z.B.  1-3, 5": "e.g.  1-3, 5",

    # ── Imposition panel (ImposePanel) ────────────────────────────────────────
    "Broschüre / Ausschießen": "Booklet / Imposition",
    "Seiten in Falzreihenfolge auf größere Bögen ausschießen.":
        "Impose pages onto larger sheets in folding order.",
    "Wie Quellseite × 2  (automatisch)": "Same as source page × 2  (automatic)",
    "Der Bogen, auf den gedruckt wird. Zwei Seiten liegen nebeneinander "
    "darauf, A3 quer nimmt also zwei A4-Seiten auf.":
        "The sheet that goes through the printer. Two pages sit side by side "
        "on it, so A3 landscape takes two A4 pages.",
    "Alle Seiten werden auf ihre Hälfte des Bogens gebracht. "
    "Proportionen bleiben erhalten, der Rand wird aufgefüllt.":
        "Every page is fitted to its half of the sheet. "
        "Proportions are kept, the remainder is padded.",
    "Seiten in Falzreihenfolge auf größere Bögen ausschießen": "Impose pages onto larger sheets in folding order",
    "Vor dem Ausschießen normalisieren": "Normalize before imposing",
    "Die PDF hat keine Seiten.": "The PDF has no pages.",
    "Ausschießen …": "Imposing …",
    "Ausgeschossene PDF speichern als": "Save imposed PDF as",
    "Kein Ausgabepfad.": "No output path.",

    # ── Grayscale panel (enhanced) ────────────────────────────────────────────
    "Visuell graue Seiten in echtes DeviceGray umwandeln.":
        "Convert visually gray pages to true DeviceGray.",
    "Grün = konvertiert": "Green = converted",
    "Blau = erzwungen": "Blue = forced",
    "Orange = übersprungen": "Orange = skipped",
    "Rot = Farbe": "Red = color",
    "← PDF öffnen um Vorschau zu laden": "← Open PDF to load preview",
    "Farb-Erkennung": "Color detection",
    "1 farbiger Pixel = Farbseite": "1 colored pixel = color page",
    "Nach Anteil farbiger Pixel": "By ratio of colored pixels",
    "Wann gilt eine Seite als Farbseite?": "When does a page count as color?",
    "Farb-Schwellwert": "Color threshold",
    "Abstand vom Grau pro Pixel:": "Color distance per pixel:",
    "Mindest-Anteil farbiger Pixel": "Minimum ratio of colored pixels",
    "Ab wieviel % gilt die Seite als Farbseite?":
        "From what % is the page considered color?",
    "Seite {p0}: bereits Graustufen": "Page {p0}: already grayscale",
    "SW": "B&W",
    "Farbe": "Color",
    "Gesamt": "Total",
    "Seite(n) werden konvertiert": "page(s) will be converted",
    "bleiben unverändert": "remain unchanged",
    "Bitte zuerst eine PDF öffnen.": "Please open a PDF first.",
    "Keine Seiten zum Konvertieren ausgewählt.": "No pages selected for conversion.",
    "Seite(n) konvertiert": "page(s) converted",
    "unverändert": "unchanged",
    "erzwungen": "forced",
    "übersprungen": "skipped",

    # ── About dialog ──────────────────────────────────────────────────────────
    "Professionelles PDF-Werkzeug für Druckereien und Druckvorstufe.":
        "Professional PDF tool for print shops and print pre-press.",
    "Entwickelt mit Python · PyQt6 · pypdfium2 · pikepdf · pypdf":
        "Built with Python · PyQt6 · pypdfium2 · pikepdf · pypdf",
    "open source": "open source",

    # ── Settings dialog (SettingsDialog) ─────────────────────────────────────
    "Farbschema:": "Color scheme:",
    "Seiten im Hintergrund vorab rendern": "Pre-render pages in background",
    "Gerendert wird in einem Thread: pdfium ist nicht threadsicher, und\n"
    "alle Aufrufe teilen sich eine Sperre. Mehr Threads wären hier ohne\n"
    "Wirkung.":
        "Rendering runs on one thread: pdfium is not thread-safe and every\n"
        "call shares one lock. More threads would make no difference here.",
    "Seitenspeicher:": "Page memory:",
    "≈ {p0:.1f} GB — etwa {p1} Seiten üblicher Größe":
        "≈ {p0:.1f} GB — about {p1} pages of a typical size",
    "Vorab-Rendering:": "Pre-rendering:",
    "Thumbnail-Cache:": "Thumbnail cache:",
    "Letzte Datei beim Programmstart automatisch öffnen":
        "Automatically open last file on startup",

    # ── Crop/Scale panel ─────────────────────────────────────────────────────
    "Vorschau": "Preview",
    "Layout": "Layout",
    "Text im ausgewählten Bereich": "Text in the selected area",
    "Schriftgröße": "Font size",
    "Schriftart": "Font family",
    "Übernehmen (Strg+Eingabe)": "Apply (Ctrl+Enter)",
    "Abbrechen (Esc)": "Cancel (Esc)",
    "Änderungen an „{name}“ vor dem Schließen speichern?": "Save changes to “{name}” before closing?",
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
    "Textbearbeitung fehlgeschlagen.": "Text editing failed.",
    "Format": "Format",
    "— Kein —": "— None —",
    "Ränder  [+ schneiden / - erweitern]": "Margins  [+ crop / - expand]",
    "Oben": "Top",
    "Unten": "Bottom",

    # ── Grayscale panel ───────────────────────────────────────────────────────
    "Erkennungs-Modus": "Detection mode",
    "Einzelner Pixel reicht — schon 1 farbiger Pixel = Farbseite":
        "Single pixel suffices — even 1 colored pixel = color page",
    "Nach Anteil — erst ab X% farbiger Pixel = Farbseite":
        "By ratio — only if X% of pixels are colored = color page",
    "Farb-Schwellwert  (Farbabstand pro Pixel)": "Color threshold  (color distance per pixel)",
    "Wie stark muss ein Pixel von Grau abweichen um als 'farbig' zu gelten?":
        "How much must a pixel deviate from gray to be considered 'colored'?",
    "Streng": "Strict",
    "Tolerant": "Tolerant",
    "Mindest-Anteil farbiger Pixel  (für Modus 'Nach Anteil')":
        "Minimum ratio of colored pixels  (for 'By ratio' mode)",
    "Wieviel % der Pixel muss farbig sein damit die Seite als Farbseite gilt?":
        "What % of pixels must be colored for the page to count as a color page?",

    # ── Imposition panel ─────────────────────────────────────────────────────
    "2-up (zwei Seiten nebeneinander)": "2-up (two pages side by side)",
    "Broschüre (Sattelheftung)": "Booklet (saddle stitch)",

    # ── Layers panel ─────────────────────────────────────────────────────────

    # ── Color profile panel ───────────────────────────────────────────────────
    "  Farbprofil prüfen": "  Check color profile",
    "Farbprofil-Info erscheint hier...": "Color profile info appears here...",
    "Konvertiert via Ghostscript nach DeviceCMYK. Qualitätsstufe: Prepress (höchste Qualität, alle Fonts eingebettet).":
        "Converts to DeviceCMYK via Ghostscript. Quality: Prepress (highest quality, all fonts embedded).",
    "✓  Ghostscript verfügbar": "✓  Ghostscript available",
    "✗  Ghostscript fehlt  →  {p0}":
        "✗  Ghostscript missing  →  {p0}",
    "Auswahl": "Selection",
    "Ansicht": "View",
    "Zu druckende Seiten": "Pages to print",
    "Seitengröße & Handhabung": "Page size & handling",
    "Papierformate": "Paper sizes",
    "Öffnen": "Open",
    "Datei-Info": "File info",
    "Wie Plugins funktionieren": "How plugins work",
    "Druckfähigkeit": "Press readiness",
    "Prüfungen": "Checks",
    "Formularfelder": "Form fields",
    "In CMYK umwandeln": "Convert to CMYK",
    "Seiten normalisieren": "Normalize pages",
}
