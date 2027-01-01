<img src="docs/logo.svg" alt="" width="96" height="96">

# Trimwerk

A desktop PDF viewer, page manager and prepress toolkit built for print shops —
the jobs you do before something goes on paper: reorder and rotate pages, merge
files, impose a booklet, check a document is printable, and send it to a
printer.

Written in Python with PyQt6. The interface ships in German and English
(☰ ▸ Einstellungen ▸ Sprache).

![The Layout view with a flyer, its bleed and cut marks](docs/screenshots/layout.png)

The version is **0**: Trimwerk is used for real work, but it is not declared
finished yet. It was called Folio until December 2026; an update takes the old
settings, plugins and colour profiles along.

## Screenshots

<table>
<tr><td width="50%" valign="top"><img src="docs/screenshots/preview.png" alt="Preview, with the tools at the left and the bookmarks at the right"><br>Preview, with the tools at the left and the bookmarks at the right</td><td width="50%" valign="top"><img src="docs/screenshots/manage-pages.png" alt="Manage Pages: sort, turn, insert and remove"><br>Manage Pages: sort, turn, insert and remove</td></tr>
<tr><td width="50%" valign="top"><img src="docs/screenshots/booklet.png" alt="Booklet: the sheets as they will be printed"><br>Booklet: the sheets as they will be printed</td><td width="50%" valign="top"><img src="docs/screenshots/press-check.png" alt="Preflight check with its report"><br>Preflight check with its report</td></tr>
<tr><td width="50%" valign="top"><img src="docs/screenshots/edit-text.png" alt="Editing text, images and drawings on a page"><br>Editing text, images and drawings on a page</td><td width="50%" valign="top"><img src="docs/screenshots/greyscale.png" alt="Greyscale: which pages stay in colour"><br>Greyscale: which pages stay in colour</td></tr>
<tr><td width="50%" valign="top"><img src="docs/screenshots/print.png" alt="The print window"><br>The print window</td><td width="50%" valign="top"><img src="docs/screenshots/settings.png" alt="Settings"><br>Settings</td></tr>
<tr><td width="50%" valign="top"><img src="docs/screenshots/dark-theme.png" alt="The dark theme"><br>The dark theme</td></tr>
</table>

The interface is shown in English here; it starts in German.

## Quick start (Windows)

Download **[install.exe](https://github.com/yoyopingu/trimwerk/raw/main/install.exe)**,
open it and click *Installieren*. It downloads Trimwerk (about 300 MB) and
installs it; no administrator rights needed. If Windows says that it protected
your PC, click *Weitere Informationen* and then *Trotzdem ausführen*: the file is
not signed. To update, open the same file again.

## Quick start (Linux)

On Arch, Debian/Ubuntu, Fedora or openSUSE:

```bash
git clone https://github.com/yoyopingu/trimwerk.git
cd trimwerk
./install.sh
```

The script asks for your password to install system programs, then adds Trimwerk
to the application menu and a `trimwerk` command. LibreOffice, needed for Office
files, is not installed by it. Other ways, and Windows, are under
[Install](#install).

---

## What it does

**Viewer and page manager**

- Tabbed viewer with continuous zoom, page navigation and text selection.
- *Seiten verwalten* — a thumbnail grid for the whole document: reorder by drag
  and drop, rotate, delete, duplicate, cut/copy/paste, insert blank pages,
  insert pages from other files, undo/redo. Edits live in memory until you
  save, and every tool sees the document as the manager shows it.
- A pen that edits the text, images and drawings on a page
  ([details](#edit-existing-text)), and trimming of white edges
  ([details](#trim-edges)).
- Search through the whole document, clickable links and a bookmarks column.
- Opening several files at once goes straight to a sort preview, where they can
  be merged into one document or opened as separate tabs. Images and Office
  documents, vector drawings and PostScript files are converted on the way in.
- Printing with page ranges, copies and collation, paper size and tray,
  orientation, scaling, duplex and a colour mode. The dialog reopens with
  the last successful job's settings. Switching printers resets paper, tray,
  colour and duplex to that printer's system defaults. The duplex controls
  show a loading message until the queue responds. The IPP duplex default
  takes precedence over the driver default; conflicting IPP values, or no
  reported duplex default, mean one-sided. Paper defaults to
  **Wie im Drucker eingestellt** ("as set on the printer"), which
  sends no size at all and lets the queue's own setting stand — the right answer whenever what you mean to print
  on is what is loaded, and the only one that works for oversized stock like
  SRA3 on a driverless press that reports no sizes to choose from. Name a size
  only to override that, or type one under **Benutzerdefiniert**. Picking a
  tray brings the size loaded in it along (read from the printer over IPP), so
  the job cannot ask for one size out of a tray holding another. The preview
  then shows the page alone — no sheet, no bleed marks — because none of that
  is known until a size is named. The spooled
  job is verified against what was requested. The dialog also prints posters,
  several pages per sheet and booklets, can send pages as pictures (**Als
  Bitmap**) and can write the job to a PDF file (**In PDF drucken**).
- On Windows the paragraph above differs: paper size and tray are set in the
  driver's own window (**Eigenschaften…**), as in other Windows programs, and
  the dialog says which sheet that is. Settings only the driver knows, such as
  stapling, are set there too and hold while the print dialog is open. The
  printer interface takes RGB only, so CMYK is converted on the way.

**Tools** (listed at the left; an open tool takes the list's place, ← brings it
back). Four are reached elsewhere: Crop/Scale, N-Up and Booklet make up
**Layout** in the toolbar, Greyscale is the second side of **Seiten verwalten**.

| Tool | What it does |
| --- | --- |
| Zuschneiden / Skalieren | set stock, bleed, finished size and cut marks of every page; N-Up and the booklet take them over |
| N-Up | several pages on one sheet: grid, order, double-sided, as many as fit |
| Broschüre / Ausschießen | booklet imposition: fold order, sections, binding side, creep, fold marks and sheet size |
| Seitenzahlen | page numbers |
| OCR — Texterkennung | make scanned PDFs searchable |
| Formulare / Reduzieren | fill and flatten AcroForms |
| Druckvorstufenprüfung | preflight: bleed, fonts, image resolution, colour, layers |
| Farbprofil / CMYK | colour profile conversion |
| Graustufen | greyscale conversion that keeps black fully black and refuses to damage a page; on pages that stay in colour, text alone in pure black or in grey; warns where colour is lost or text gets pale |
| Datei exportieren | save a copy as PDF, press-ready PDF/X-4 (or X-3), image, vector, Office, or text |
| Komprimieren | Ghostscript-based size reduction, output validated |
| Plugin-Manager | install your own tool panels |

---

## Requirements

**Python 3.9 or newer.**

### System binaries — pip cannot install these

The app shells out to several external programs. They are *not* Python packages
and will not appear in any `pip install`; without them the matching features
fail with a message telling you what is missing.

| Binary | Needed for | Required? |
| --- | --- | --- |
| `gs` (ghostscript) | Compress, Greyscale, Farbprofil/CMYK, print colour conversion, PostScript/EPS input; GS-backed tools require GS ≥ 9.55 (9.55.0 or newer; Debian 12's 10.0 and Ubuntu 24.04's 10.02 qualify), PDF/X-4 requires 10.07.1 or newer | yes, for those tools |
| poppler (`pdftoppm`, `pdftocairo`, `pdftotext`, `pdftohtml`) | OCR rendering; image, vector, text/web and EPUB export | yes, for those conversions |
| `tesseract` + language data | OCR | yes, for OCR |
| `soffice` (LibreOffice) | opening Office/text/vector files; saving Office documents, presentations and drawings | only for those formats |
| CUPS (`lp`, `lpstat`, `lpoptions`) | printing on Linux; Windows prints through the printer's driver | only for printing |
| `ipptool` (Debian/Ubuntu: `cups-ipp-utils`, Fedora: `cups-ipptool`) | on Linux, asking a printer about its trays and duplex default | no; without it these are not read |
| `fc-list` (fontconfig) | on Linux, offering installed fonts in the text editor and page numbers | no |
| `ocrmypdf` | optional OCR back end — adds true deskew and PDF/A | optional |

Without `ocrmypdf`, OCR still produces searchable PDFs by driving `tesseract`
directly.

### Python packages

See [`requirements.txt`](requirements.txt). Derived from the actual imports:
PyQt6, pypdf, pikepdf, pypdfium2, PyMuPDF, Pillow>=11.3, img2pdf, reportlab,
and cryptography, which pypdf needs for password-protected files.
Pillow 11.3+ provides PFM reading and QOI encoding.

---

## Install

### Windows

Windows 10 (1809) or newer, 64 bit. Open
[`install.exe`](https://github.com/yoyopingu/trimwerk/raw/main/install.exe): it
downloads the newest setup and runs it. For a computer without internet, take
`Trimwerk-Setup.exe` from the
[releases](https://github.com/yoyopingu/trimwerk/releases/latest) instead. It needs
no administrator rights, installs for the current user, and brings every program
Trimwerk uses with it: Python, Ghostscript, Poppler, Tesseract (German and English),
OCRmyPDF and a LibreOffice of its own for Office files, which leaves an installed
one alone. The setup is not signed, so Windows warns that the publisher is unknown.

Trimwerk can be made the default program for every format it opens, not only PDF:
right-click a file, *Öffnen mit* ▸ *Andere App auswählen*, or the Windows settings
under *Standard-Apps* ▸ *Trimwerk*. The setup changes no default by itself.

Two things it cannot bring: the printer's driver, and the ECI and Idealliance
colour profiles (ISO Coated v2, PSO Coated v3, …). ECI does not allow passing its
profiles on without written permission. Download them from
[eci.org](https://www.eci.org/) and add them in the settings; until then the
export uses generic CMYK and says so.

Tesseract cannot be started from a folder whose name has letters outside the
Windows language, such as `C:\Users\Łukasz` on a German Windows (`Müller` is
fine). Choose another folder in the setup there, or OCR will not work.

Build the setup with `python3 packaging/windows/build.py`, on Windows or on
Linux with Wine; it also needs 7-Zip. The result is in `dist/`. With
`install.exe` as argument it builds only that small file.

Windows support is new. It has been tested with Wine and simulated printers,
not yet on many real ones.

### Arch / CachyOS

```bash
# system binaries
sudo pacman -S ghostscript poppler tesseract tesseract-data-deu tesseract-data-eng \
               cups libreoffice-still

# Python packages available in the official repos
sudo pacman -S python-pyqt6 python-pypdf python-pikepdf python-pillow \
               python-cryptography \
               python-reportlab python-pymupdf img2pdf

# for the remaining packages, use the venv route below
paru -S python-pypdfium2
```

### Debian / Ubuntu

```bash
# system binaries
sudo apt install ghostscript poppler-utils tesseract-ocr tesseract-ocr-deu \
                 tesseract-ocr-eng cups cups-ipp-utils libreoffice

# Python packages
sudo apt install python3-pyqt6 python3-pypdf python3-pikepdf python3-pil \
                 python3-cryptography \
                 python3-reportlab python3-img2pdf
pip install pypdfium2 'PyMuPDF>=1.24.12,<2'
```

### Any distro — virtualenv

The reliable route. Install the system binaries with your package manager
first, then:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# optional OCR back end
pip install ocrmypdf
```

### As a package

```bash
pip install .            # provides a `trimwerk` command
pip install '.[ocr]'     # …with the optional OCR back end
```

---

## Running

```bash
python3 main.py                    # empty
python3 main.py datei.pdf          # one file
python3 main.py *.pdf              # several — opens the sort/merge preview
```

Non-PDF arguments (images, Office documents, vector drawings and PostScript) are converted on open.

Saving keeps the bookmarks, title and author, attachments, page numbering and
links of the file you opened, and follows pages you moved or removed.

**Ctrl+C** in that terminal closes Trimwerk like **Ctrl+Q**: it asks about unsaved
changes first. Pressed a second time it ends Trimwerk at once.

The window comes back with the size it was closed with (on Wayland the desktop
chooses the place). **F11** is full screen, **Datei ▸ Zuletzt geöffnet** lists
the last ten files, and closing while an export or a tool is still running asks
first. `--version` and `--help` answer in the terminal.

Links in a PDF can be clicked in the preview: to another page, or to a web or
mail address (nothing that opens a file or starts a program). The bookmark
button at the right, or **F4**, lists the bookmarks in a column beside the page,
in the preview, in Layout and in the page manager. In the page manager a click
selects the whole chapter. **Alt+←** goes back to where you came from.

Drag the free space of the title row to move the window, its edges and corners to
resize it.

The app is single-instance: launching it again while a window is open hands the
files to that window instead of starting a second copy.

`install.sh` / `uninstall.sh` install and remove a copy of Trimwerk for the current
user (see [Quick start](#quick-start-linux)); neither is needed to run from the
repo.

### When something goes wrong

The app says so. An unexpected error raises a dialog with a plain-language
cause where it recognises one — an encrypted file, a missing Ghostscript, a
full disk — the full traceback behind **Show Details**, and a button to copy
the report. Unrecognised failures say they are unrecognised rather than
guessing, and the same fault repeating shows one dialog, not one per repaint.

A native crash cannot announce itself as it happens: a segfault leaves no
interpreter to build a dialog with. It is reported at the next start instead,
once, and cleared after.

**☰ ▸ Hilfe ▸ Fehlerprotokoll anzeigen** ("Show error log") opens the folder holding
both log files. Started from the desktop entry the app has no terminal, so
these are the only record:

| File | What it holds |
|---|---|
| `trimwerk.log` | Everything Python-level: errors, warnings, Qt's own diagnostics, and an unhandled exception from any thread. Rotates at 2 MB, three kept. |
| `trimwerk-crash.log` | Native crashes — a segfault takes the interpreter out with no exception to report, so this is written by `faulthandler` from the signal handler itself. |

Both live in `${XDG_DATA_HOME:-~/.local/share}/trimwerk/`, on Windows in
`%LOCALAPPDATA%\Trimwerk\`. Set
`TRIMWERK_LOG_DIR` to put them somewhere else.

A session that logged `starting` and never logged `exiting cleanly` is one that
died rather than quit — check `trimwerk-crash.log` for the same timestamp.

---

## Tests

Regression suite — no fixtures on disk. It generates its own PDFs in a temp
directory, runs headless, and exits non-zero on failure.

```bash
python3 tests/run.py               # everything, no pytest needed
python3 tests/run.py zoom render   # only modules whose name matches
pytest tests/test_render.py        # if you have pytest
```

Both runners see the same tests. `tests/run.py` exists because the
interpreter this app runs on has PyQt6, pypdfium2, pikepdf and reportlab but
not necessarily pytest, and a suite the app's own machine cannot run is not
much of a suite.

One caveat, stated plainly. A full run in a *single* process dies of a heap
fault about three times in eight — deep in, long after most tests have reported
PASS. Every test passes; a crashed run is one that got most of the way and fell
over. Both runners are affected, so it is the app or its libraries in a process
that has built and destroyed the whole GUI a hundred times over, not the
runner.

A single module almost never does; `test_printing_dialog` has been seen to. So
`python3 tests/run.py` with no arguments runs **one process per module**:
8 clean runs out of 8, against 5 out of 8 for the same tests in one process.
`--one-process` keeps the old behaviour, because the next person to look at
this needs the reproduction.

That is a way around the fault, not a fix. Chasing it properly means ASAN or
valgrind against Qt and pdfium, which has not been done.

### Odd PDFs from outside

`tests/corpus_grey.py` runs the greyscale tool over folders of PDFs and lists what
goes wrong: crashes, ink that is not black, pages that look different.

```bash
python3 tests/corpus_grey.py FOLDER [FOLDER ...] --jobs 5
```

It is not part of the suite and the files are not in the repository. Good ones:

- [pdf.js test files](https://github.com/mozilla/pdf.js) (`test/pdfs`): over a thousand
  files that once broke a viewer
- [pdf-differences](https://github.com/pdf-association/pdf-differences): cases that
  programs read differently
- Ghent Output Suite (Ghent Workgroup) and Altona Test Suite (bvdm): test pages for
  prepress. Their terms are unclear, so do not publish them with Trimwerk.

Some of what it lists is no fault of Trimwerk: files that no program reads rightly.

The tests are grouped by subject — `test_viewer_zoom.py`, `test_printing_spool.py`,
`test_render.py` and so on — over `tests/support.py`, which holds the
QApplication, the fixture PDFs and the helpers more than one subject uses.

GitHub runs the whole suite after every push and for every pull request
(`.github/workflows/tests.yml`). The Linux run has to pass. The Windows run may
still fail, because Windows support is new.

It tests the source tree in place, so run it from the repository root. Tests
that need an external binary (OCR) skip themselves and say so when it is
missing.

---

## Architecture

[How Trimwerk works](docs/how-trimwerk-works.md) is the one-page introduction.

Four layers, and imports only ever point downwards.

**`tools/render/` — turning a PDF into pixels.** Depends on nothing above it.

| Module | Responsibility |
| --- | --- |
| `document_cache.py` | Open documents and their parsed pages, both pooled. Loading a page of a large PDF costs hundreds of milliseconds and hundreds of megabytes, so neither is done twice. Also owns the process-wide pdfium lock: libpdfium is not thread-safe even across different documents. |
| `raster.py` | One page, one bitmap, through pdfium's progressive API — so a render that is no longer wanted stops in milliseconds instead of finishing. |
| `region.py` | What to render for a viewport, and the whole-pixel geometry both sides agree on. Past a certain zoom the viewer renders only the window on screen. |
| `search.py` | The text of a page with its places, read once, and what is found in it. |
| `links.py` | Page link annotations and bookmarks read by pdfium. |
| `form_appearances.py` | Recovers a filled text widget whose saved appearance is still blank. |
| `placeholder.py` | The page number shown wherever source pixels have not arrived yet. |
| `white_edge.py` | Where a page has something on it, on a clean page and on a scan. |
| `images.py` | Whole-page renders, and the arithmetic of what scale to render at. |
| `caches.py` | The thumbnail and full-page LRUs, evicted by what the user is looking at rather than by age. |
| `queue.py` | One worker, a priority heap, and the render tasks. A page turn preempts the thumbnail in flight. |

**`tools/viewer/` — showing it.** One module per part: `model`, `canvas`,
`single_page`, `page_editing` (pen mode), `page_colour`, `page_grid`, `manage`,
`merge`, `tab` (with `tab_base`), `panel`, `document_tabs` (selector and tab rows
sharing one model), `start_page` (before a file is open), `options_column`
(shared by the page manager and the sort view), `navigation` (the column at the
right edge), `search` (with `search_marks`), `links`, `bookmarks` (with
`bookmark_presenter`), `rulers` (with `dimensions` for guide distances), `shortcuts`,
`scrollbar` (compatibility path for the slim scrollbar), `viewport` (zoom, scroll
and document-track rules shared with sheet previews), `box_overlay` (screen-only
outlines), `text_frame`, `text_group` and `text_editor` (the pen mode's text),
`cutting` (with `cut_column` and `cut_frame`: trimming edges),
`waiting` (the tab of a document that cannot be shown yet, or not at all)
and `result_strip` (what a tool has to say about its result, above the pages).

**`tools/printing/` — putting it on paper.** `dialog` decides what to print, on
what, and how; `panes` holds its controls; `printers` asks the system which
printers there are and what they can do; `preview` draws the sheet as the
printer will produce it; `spool` is the sending through Ghostscript and lp;
`qt_output` the way through Qt. On Windows `winspool` asks the printer's driver
and `gdi_output` draws the pages on it. `spool` takes a path, a page model and the
settings, and touches no widget, which is what lets it be tested directly: it
is the part that has to be right when the shop is billing for the output. Other parts: `job` (a `PrintRequest` captured from the dialog and its worker), `handling` (poster, n-up and booklet PDFs, no Qt), `content` (Comments & Forms — what of the interactive layer prints), `prefs` (what the dialog remembers between runs) and `progress` (measured print preparation progress without widgets).

**`tools/panels/` — the tools.** One module per sidebar/Layout entry: `compress`,
`grayscale`, `colour_profile`, `crop_resize`, `nup_sheet`, `impose`, `forms`,
`ocr`, `preflight`, `page_numbers`, `export_file`, and `pdfx` (the PDF/X export
format of `export_file`, not a separate sidebar tool) — over shared helpers
`_shared`, `_verify`, `_colour`, `_cropmarks`, `_sheet_settings`, `_box_settings`,
`_crop_controls`, `nup` (N-Up without widgets), `_booklet`, `_icc`, `_prepress`,
`_press_boxes`, `_imposition`, `_images`, `_grey_scan`, `_grey_grid`, `_grey_pages`
and `_report` (what the press check found and the column that shows it).

**`tools/shell/` — everything around the documents.** `style` (palette,
stylesheets, window icon), `settings` (persisted preferences),
`settings_window` (the one window that edits them), `titlebar` (the window's own
border: main menu, document tabs, window buttons), `window` (`MainWindow`),
`tool_list` (the tools at the left), `instance`
(a second launch hands its files to the running window), `launches` (puts the
files of a selection opened in the Windows Explorer back together), and `inputs` (click a
number field and its value is selected, ready to be typed over — one event
filter on the application rather than a subclass per field), `resize_grips` (frameless window resize grips), `interrupt` (terminal Ctrl+C closes like Ctrl+Q), `shortcut_list` (the F1 shortcut list) and `crash_report` (failure/crash details dialog). `tools/app.py` is
the entry point; `main.py` at the root is a launcher for running from a
checkout, and is deliberately not installed.

And the rest of `tools/`:

| Module | Responsibility |
| --- | --- |
| `_base.py` | `BasePanel`, the contract every tool panel follows — head, options, message line, the run button, and `run_async()` for off-thread work. Also `displayed_pdf()`, which flattens the page manager's in-memory edits into a temp PDF so tools operate on what the user sees rather than what is on disk. |
| `jobs.py` | The one mechanism for background work: owned, cancellable, and waited for at shutdown. `Progress` is what a worker body is handed — a progress reporter that also carries the Stop flag and can run a subprocess that dies with it. |
| `app_state.py` | Small singleton holding the current document, page model and page, plus the signals other parts subscribe to (`pdf_changed`, `result_ready`, `status_message`). How a tool finds the open file without asking for one. |
| `input_formats.py` / `multi_open.py` | Input capabilities from Pillow and LibreOffice registries; shared file-dialog filters and PDF conversion through img2pdf, Ghostscript and LibreOffice. |
| `theme.py` | The live palette every widget paints with, and the switch between light and dark. Shared by the viewer, the panels, the print dialog and the window, so it belongs to none of them. |
| `colorspace.py` | Which colour spaces a page uses, read from the file's structure — declared spaces, image spaces, and the colour operators in the content streams, recursing into Form XObjects. Shared by the viewer's label, the Farbprofil tool and the greyscale scan, which each used to have their own copy and disagree. Read through one open of the file for the whole document, not one per page: opening a 500-page PDF costs 83 ms and reading every page out of it 181 ms, so asking page by page made a long document slow to browse precisely because it was long. |
| `i18n.py` / `i18n_en.py` | `tr()` in `i18n.py`, and the German→English `_EN` string table in `i18n_en.py` (re-exported by `i18n.py`). German source strings are the keys. |
| `system.py` | What Linux and Windows do differently outside printing: folders, finding programs, how to install a missing one. |
| `export.py` | The formats of **Save As** and **Datei exportieren**, and their converters. |
| `document_data.py` | Keeps bookmarks, title, attachments, page numbering and named targets when pages are written anew. |
| `paper.py` | The paper sizes the application offers, in one place — built-ins plus whatever the shop adds in Einstellungen ▸ Papierformate. Every size dropdown in the app is built from it: the tools, the print dialog and its fallback list. There were three separate tables before, and they had drifted: the tools reached A0 and had never heard of SRA3. Hiding a size takes it off the dropdowns without stopping it resolving, so a job saved with one keeps working. |
| `logging_setup.py` | The log files and everything that feeds them: rotation, the exception hooks for the main thread and every worker thread, Qt's own message handler, and `faulthandler` for native crashes. Installed from `app.py` before the panels are imported, so a failure while importing them is still recorded. Deliberately Qt-free — it hands failures to a registered reporter rather than drawing anything itself. |
| `shell/crash_report.py` | The other half: the dialog that shows a failure to the user, the plain-language guesses at its cause, and the report of a native crash the previous run died of. Marshals onto the GUI thread, since the thread that failed is rarely the one that may build a widget. |
| `ghostscript.py` | Finding and running Ghostscript, one conversion on several cores. Shared `gs_base_flags()` (`-dSAFER -dBATCH -dNOPAUSE -dQUIET`) and `require_supported_ghostscript()` enforce explicit safety flags and the GS ≥ 9.55 minimum version. |
| `pdf_access.py` | Opening PDFs that have a password. |
| `pagebox.py` | Page boxes, and the one place that writes the page manager's pages. |
| `pure_black.py`, `pdf_function.py` | Black that stays black when a page turns grey, and grey without leftover spot plates. Works before and after Ghostscript, for the greyscale tool and Print to PDF. Can also change only the text of pages that stay in colour. |
| `pdf_layers.py` | Hidden layers stay hidden when pages move to another PDF or through Ghostscript. |
| `publish.py` | Putting a finished file in its place without damaging the old one. |
| `source_lifetime.py`, `leased_render.py`, `temp_ownership.py` | Who owns temporary PDFs, and when they are deleted. |
| `pdf_text.py`, `pdf_objects.py`, `text_stamp.py`, `fonts.py` | Editing and stamping what is on a page. |
| `page_numbering.py` | Page-number text and placement, shared by preview and export. |
| `pageverify.py` | Worker process that compares a converted page with its original. |
| `version.py` | The single source of `VERSION` (pyproject, window, log, installers). |
| `controls.py` | Shared controls (`SegmentButton`, `IconButton`, `LayoutTree` and tree buttons). |
| `icons.py` | Every icon as SVG paths; follows theme and greys out disabled. |
| `ask.py` | The small question/confirmation dialog (`ask()`). |
| `message_line.py` | Tool message line above the run button with Details and log link. |
| `preview_status.py` | `PreviewStatusBar` under previews and columns. |
| `scrollbar.py` | The slim scrollbar of document and tool views. |
| `thumbnail_size.py` | Default thumbnail geometry shared by page and tool grids. |
| `tool_tile.py` | A tool's coloured tile in the list and beside an open tool's title. |
| `brand.py` | `AppBrand`, the mark at the foot of options columns. |
| `font_picker.py` | Searchable font list drawn in each face. |
| `gui_release.py` | `give_back()` returns Qt objects to the thread that owns them. |
| `plugin_manager.py` | Discovers `BasePanel` subclasses in `plugins/`, and the panel for installing them. |

Drop a `.py` file defining a `BasePanel` subclass with a `PLUGIN_NAME` into
`plugins/` and it appears in the tool list on next start.

---

## License

GPL-3.0-only — see [LICENSE](LICENSE).

This is not a preference. The app links PyQt6, which Riverbank distributes under
the GPL v3, so a distributable combined work has to be GPL-compatible. If you
would rather allow later versions of the GPL, change the `license` field in
`pyproject.toml` to `GPL-3.0-or-later`; the licence text is the same either way.

Trimwerk's source does not contain these components, except for the fonts. `pip`
or your distribution installs them. The Windows setup does contain them; it
installs `THIRD-PARTY.txt` with the versions, the licences and where to get the
source code:

| Component | Licence |
| --- | --- |
| PyQt6 | GPL-3.0 (or commercial) |
| PyMuPDF | AGPL-3.0 (or commercial) |
| pikepdf | MPL-2.0 |
| pypdf, pypdfium2, reportlab | BSD (pypdfium2 also Apache-2.0) |
| cryptography | Apache-2.0 or BSD |
| Pillow | MIT-CMU |
| img2pdf | LGPL-3.0 |
| Ghostscript, called as a program | AGPL-3.0 (or commercial) |
| poppler, called as a program | GPL |
| tesseract, called as a program | Apache-2.0 |
| LibreOffice, called as a program | MPL-2.0 |
| OCRmyPDF, optional, called as a program | MPL-2.0 |
| Liberation fonts, shipped in `tools/bundled_fonts/` | SIL OFL 1.1 |

GPL-3.0 and AGPL-3.0 may be combined; section 13 of both licences covers it.
Whoever offers the combination over a network also has to offer its source.

### Print orientation

With a paper size selected, **Automatic** shows how each page turns onto
the physical stock. **Portrait** and **Landscape** keep the source content
upright in the chosen layout. The app prepares that layout before sending it
to the printer so the queue does not need to rotate or fit it again.
Automatic Fit and Shrink on the vector path still use the driver's actual
printable area. Fixed percentages are applied before sending the job.

When paper is left to the printer, the app preserves the displayed page
orientation and lets the printer handle the unknown stock. Choosing a paper
size makes automatic rotation independent of printer-side rotation filters.
Print to PDF continues to produce portrait or landscape sheets per source page.
Automatic Poster compares both stock orientations per source and chooses the
one needing fewer tiles (portrait on a tie), for PDF and physical jobs alike.
N-Up uses one canonical portrait geometry per job. Physical Poster tiles are
fitted once to the printable area; Print to PDF has no hardware margin.
Poster, N-Up and booklet require an explicitly resolvable paper size rather
than guessing from the source pages.

### Prepare a print sheet

**Crop / Scale** previews the result as you set up the sheet. The colours on
the three section headers match the outlines on the preview. Only selected
cut marks print. The coloured guides stay on screen.

1. In **Paper size / Sheet size**, choose the stock or enter custom
   millimetres, or type a percentage to scale the sheet relative to the source
   page. The percentage readout follows mm and stock changes. The **Ränder**
   fields move the sheet's edges from the source page (+ extends the paper, − crops).
   This is the base size everything else is placed on.
2. In **BleedBox**, **Unchanged** (the default) uses the original BleedBox, or
   the original visible page if no BleedBox is declared. Added sheet space
   stays outside that box. **Same as sheet size** uses the whole sheet, and
   a fixed or custom size centres a smaller BleedBox inside the sheet. The
   **Breite** and **Höhe** fields show the current BleedBox dimensions and
   stay in sync with the selected fixed or custom size. Editing either field
   selects **Custom**. If the edit starts from **Unchanged**, the resized box
   stays centred on the source BleedBox. Content scales into the resized box.
   The preview shows the BleedBox outline by
   default; a TrimBox that coincides with it keeps the BleedBox colour.
   **Scale content** decides how the page fills that area: **Scale
   proportionally** leaves white bands where proportions differ, **Scale and
   crop** fills every edge and cuts the overflow, and **Scale and stretch**
   distorts to fit exactly. **Unchanged** keeps the original artwork scale
   until you edit the BleedBox dimensions. The output
   page's MediaBox and CropBox remain the sheet size; the BleedBox is stored
   as the PDF BleedBox inside that sheet.
   **Mirrored bleed** (0 by default) is for a file that ends at the cut edge.
   It mirrors the edge of the artwork outwards by that much per side, outside
   the BleedBox size set above it. That size becomes the finished size, so an
   A4 page with 3 mm gives a 216 × 303 mm bleed around an A4 trim. The two
   settings are independent: choose A6 as the BleedBox and 3 mm mirrored bleed
   to scale the page to A6 and still have bleed. With the paper on **Original
   size** the sheet grows to hold it, plus 5 mm for cut marks if they are on.
   Text or a frame right at the edge is mirrored too, so check the preview.
3. In **Finished size**, the TrimBox starts 3 mm inside the BleedBox on every
   side by default. The **Breite** and **Höhe** fields show its current dimensions
   and stay in sync with the format selector. Editing either field selects
   **Custom**; fixed and custom sizes are centred inside the BleedBox and cannot
   exceed it. The default mode continues to apply 3 mm independently to each
   page. For A4 with 3 mm bleed, set the BleedBox to 216 × 303 mm and
   choose A4 as the finished size. Turn on **Add crop marks** and choose a
   **Crop mark pattern**. **Corner marks with 1 mm cutting guides** add two
   guides per edge that survive the perpendicular cuts. **Corner marks with
   registration crosses** add targets outside the bleed for comparing
   front-to-back alignment. **Cut outline for ruler and knife** draws four
   continuous waste-side lines. Cut along the inside edge of each line.

With the default settings, exporting a copy keeps the original page boxes and
editable forms. When you change the layout, printable form values and stamps
on the processed pages become part of the artwork so they follow the same
crop and scale.

If a setting cannot work, such as a BleedBox larger than the sheet, the page
stays on show with the part that does not fit marked in red. The reason
appears above **Run**, which stays off until it is fixed.

### From one page to a printed sheet

**Layout** has three tools. **Crop / Scale** sets the single page. **N-Up** and
**Booklet** put such pages on a printed sheet and take them over as they are set
there, at once and without **Run**. They take nothing from each other. The
drawing at the top of the column shows this, with the size of the page and
whether it is adjusted. Cut marks from **Finished size** then stand on the sheet.

### Arrange multiple pages on one sheet

Choose **N-Up**. **Paper size** is the whole printed sheet. On **Original size** it
is as large as the pages together, plus any margins. The pages lie edge to edge
in their own size; for space between them, add margins under
**Paper size** in **Crop / Scale**, which also gives the cut marks room.

**Grid** sets columns and rows. With a fixed sheet, **As many as fit**
fills it and turns the pages if more fit that way, and **Fit pages to the grid**
scales them; the tool says by how much. **Smallest margin** keeps the edge free
that many printers cannot print on. If the pages do not fit, the tool says which
sheet they need.

**Order** arranges all pages one after the other, repeats each page, or uses
**Cut and stack**, which deals consecutive page runs into slot piles.
**Double-sided** works with every order: pages 1 and 2, 3 and 4 … are the front
and back of the same piece. The tool says over which edge to flip when printing.
Uneven jobs retain blank padding, including a blank back for an unpaired final page.

The grid uses the Page Manager selection in displayed order. **All PDF pages**
includes the entire document, as does leaving the selection empty.

### Make a booklet

Choose **Booklet**. For an A5 booklet from A4 pages, choose A5 as the sheet size and
**Same as sheet size** in the bleed section of **Crop / Scale**, then A4 as the sheet
of the booklet (landscape is preset).

The finished pages (TrimBox) touch at the fold. Bleed and added paper stay on the
three outer sides, where the folded booklet is cut. The finished size comes from
**Crop / Scale**, where it starts 3 mm inside each edge. For a file without bleed,
choose **As in the file** there, or 3 mm are lost on every side. Cut marks are
printed on the outside of the cover only.

**Binding** adds what a fold needs: the binding side, sections for thick books and
fold marks. Inner sheets stick out after folding and are cut narrower. Enter the
**Paper thickness** to make up for it (0 is off): the inner pages are stretched
narrower so that nothing is cut off at the fold; **Scale content** can instead
shrink them or cut them there.

### Trim edges

Click the crop icon at the right edge of the viewer. Draw a frame on the page,
move it, or drag its edges and corners; what lies outside of it goes. The fields
beside it show the same in millimetres. **Each page by itself** gives every page
a frame of its own, **All equal** one to all of them. A frame can be copied to
other pages, for example `1, 3, 5-8`.

**Find white edges** lays the frames by itself, for scans too, and leaves 2 mm
around what is on the page. With **All equal** it only takes off what is white
on every page.

Nothing changes before **Trim** (Enter). It cuts all pages with a frame in one
step, which **Ctrl+Z** undoes. **Esc** leaves the tool and remembers the frames,
**Cancel** discards them. The edge is hidden, not deleted: **Undo trimming**
brings it back, even after saving. For a new sheet size, bleed or cut marks use
**Crop / Scale**.

### Keyboard shortcuts

**F1** lists all keys. Those for a page work wherever the focus is, in the
preview and in Layout alike:

| Keys | |
| --- | --- |
| **F5**, **F6**, **F7** | Preview, Manage Pages, Layout |
| **Esc** | Cancel, or back to the preview |
| **↑ ↓**, **Page Up/Down**, **Space** | Scroll a zoomed page, then turn it |
| **Ctrl+0**, **Ctrl+1**, **Ctrl+2** | Whole page, actual size, page width |
| **Ctrl+G**, **Ctrl+Home/End** | Go to a page, first and last page |
| **Ctrl+R** | Rulers; in the page manager it turns the selected pages, with **Shift** the other way |
| Arrow keys in the page manager | Select, with **Shift** a range |

### Search

Click the magnifying glass in the toolbar or press **Ctrl+F**. Every place is
marked, in the viewer as well as in the page manager, greyscale and layout.
The arrows in the field, or **↓** and **↑** on the keyboard, go through the pages
that have a match and skip the others. **Enter** and **F3** do the same, with
**Shift** backwards. The field shows how many pages there are; hold the pointer
over that number to read which. A
scanned page has no text to search; Trimwerk says so and leads to OCR.

### Edit existing text

Click the pen beside the ruler to outline the text fields of the page, then
click into a text and type. The text is edited where it stands, in its own
font and size, and a paragraph runs on as its lines get longer or shorter.
Select words to change just those. The panel on the left sets font, size and
color, **Bold** (**Ctrl+B**), **Italic** (**Ctrl+I**), underline, superscript
and subscript. A ± marks mixed styles. Alignment, line spacing and paragraph
gap apply to the whole field, bulleted and numbered lists to the paragraphs you
select. **Enter** adds an item to a list, and on an empty item ends it.
Letter spacing and letter width apply to the selected words. They are not
available for scripts with joined letters, such as Arabic. A spacing that
another program gave a text is not read, and is lost when the text is changed.

**+ Text** adds a text: click where it starts, or drag a frame of the width you
want. It takes on the look of the text nearby. **+ Image** adds an image file
the same way.

A click beside the field applies the change, as do **Ctrl+Enter**, turning the
page and saving. **Esc** discards it. **Ctrl+Z** and **Ctrl+Y** undo and redo,
first within the open field and then field by field.

Text fields, images and drawings can also be handled as objects. Take a text
field by its edge, an image or a drawing anywhere, to:

- move it with the mouse or the arrow keys (**Shift** for bigger steps);
  Holding **Shift** while dragging keeps to a straight line;
- resize a text field with any of its handles. The text wraps anew and keeps
  its font size, which only changes in the panel;
- resize images and drawings. The corners keep their proportions, the handles
  at the sides change only the width or the height;
- turn it with the round handle, which is above it or where there is room, with **Shift** in steps of 15°;
- copy, cut and paste it with **Ctrl+C**, **Ctrl+X** and **Ctrl+V**, also onto
  another page or into another document;
- delete it with **Del**.

To handle several together, start beside them and draw a rectangle over them.
**Shift** or **Ctrl** and a click adds one or takes it out, and **Ctrl+A**
selects all. The corners resize them together. Text among them grows and shrinks
with the rest, and its font size with it. Something that fills more than a quarter of the page counts as
background: a click selects it, and only then can it be dragged.

An object stays in front of and behind the same things when it is moved. Lines
and shapes that touch each other are one drawing.

Images and drawings can also be flipped, rotated by 90°, brought forward or
sent behind others, and a single image cropped or replaced. Several elements
can be aligned with each other.

The panel and the right mouse button offer the same. Moving, turning and
copying keep the letters exactly as they are in the PDF.

The text editor and **Page Numbers** share one searchable font list, with
each name drawn in its own face. It holds the standard Helvetica, Times and
Courier families, the Liberation Sans, Serif and Mono families shipped with
Trimwerk (the same on every computer), and the installed fonts found by
Fontconfig (`fc-list`), including collections (`.ttc`) and weights such as
Light or Condensed. Fonts that do not permit embedding are left out. The text
editor also lists the fonts used on the page. Some families lack a bold or
italic face, and an embedded subset may only contain the characters already
used in the document. Page numbers are always written with an embedded font.

The Liberation fonts are licensed under the SIL Open Font License 1.1; see
`tools/bundled_fonts/LICENSE`.

`install.sh` offers to install the Microsoft core fonts (Arial, Times New
Roman and others, under Microsoft's licence) plus Carlito and Caladea, as far
as your distribution packages them. They are downloaded to your computer and
are not part of Trimwerk.

Changed text is shaped for its script and can wrap within the available
area. The editor uses the original font when the embedded or installed
font has the needed glyphs. It uses a fallback font when necessary. It
preserves the rest of the page and refuses edits that would remove neighboring
text or overrun the available area. Image-only scans, outlined lettering,
hidden OCR text, and text with an unusable glyph mapping cannot be edited this
way. Vertical typesetting is separate from ordinary text rotated on the page
and is outside this tool's editing support.

### Save and convert

Opening files converts supported inputs to PDF, including from the command
line, drag and drop and the multi-file merge preview:

- Images: the installed Pillow readers determine the list, including JPEG,
  PNG, TIFF, GIF, WebP, JPEG 2000, AVIF, QOI, PSD, icons, portable bitmaps,
  TGA, PCX and scientific image formats. Identification-only plugins are
  excluded. JPEG keeps its original compressed data where possible and uses
  only its main picture; multipage TIFF and GIF retain their frames. Numeric
  images use a min/max display range when PDF cannot represent their samples.
- Office/text/vector documents: installed LibreOffice import filters with a
  PDF exporter determine the list. This includes Microsoft and OpenDocument
  documents, templates, macro-capable containers, flat XML variants, Apple
  Pages/Numbers/Keynote, older word processors and spreadsheets, Visio,
  Publisher, CorelDRAW, SVG/SVGZ and supported ebook formats such as FB2.
  Without LibreOffice installed, the picker shows the standard format list and
  opening one names the missing program. File-version support and rendering
  fidelity depend on LibreOffice; accepting an extension does not guarantee
  that every historical variant is readable.
- PostScript, EPS and PostScript-based Illustrator files use Ghostscript and
  preserve vectors and page geometry. PDF-compatible Illustrator files open
  directly. EPUB is an export option, not a LibreOffice input format.

Each converted input gets its own output directory and LibreOffice profile,
so same-name inputs cannot overwrite one another or reuse a stale conversion.

**Ctrl+S** saves the current PDF. For a converted, unlocked or merged document,
or the result of a tool, it asks where to. Closing a document with changed pages
offers to save them. **File → Save As (Ctrl+Shift+S)** and the
**Export File** sidebar tool offer the same formats. The sidebar writes a
copy and shows image resolution, quality, and compression controls where
the selected format supports them. It also offers **PDF/X**, converted against
the shop's output intent and opened as a new tab.

- Images: PNG, JPEG, multipage TIFF, WebP, BMP, GIF, JPEG 2000, AVIF, QOI,
  PPM, PGM, PBM, TGA and PCX. The image encoders available in the installed
  Pillow build determine which appear. Resolution is selectable (72–600 DPI).
- Vector/print output: SVG, EPS and PostScript (`pdftocairo`, from poppler).
- Text/web output: UTF-8 text, self-contained HTML and positioned-text XML
  (`pdftotext` / `pdftohtml`, from poppler). These extract existing text;
  scanned pages need OCR first.
- Office output: ODT, DOCX, DOC, flowing-text RTF, FODT, OTT; ODP, PPTX, PPT, FODP,
  OTP; ODG, FODG and OTG (`soffice` / LibreOffice). PDF import reconstructs
  text and drawing objects; the result may differ from the original editable
  document. Writer, Impress and Draw use their respective PDF importers.
  Spreadsheet/table reconstruction is not supplied by these PDF importers.
- EPUB 3 with fixed page layout, using SVG pages from `pdftocairo`. This
  preserves each page visually rather than guessing a reflowable book structure
  ([EPUB specification](https://www.w3.org/TR/epub-33/)).
  RTF uses a flowing HTML intermediate because rotated PDF text boxes do not
  survive a direct conversion to RTF.

All conversions respect the page manager's order, rotations and inserted or
imported pages. While the manager is visible, a partial page selection exports
only those pages, just like PDF Save As. Other formats export a copy and leave
the PDF tab and its edits intact. Formats that hold one page (including SVG,
EPS and the images other than TIFF) produce numbered files for a multipage
selection. The app shows their names before starting and asks before replacing
them. Conversion runs in a cancellable background job; temporary outputs are
staged beside the destination before the batch is published.
