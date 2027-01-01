# AGENTS.md — Trimwerk

A desktop PDF viewer, page manager and prepress toolkit for print shops, on
Linux and Windows. Python 3.9+ (PyQt6), shells out to Ghostscript, poppler,
tesseract, LibreOffice and CUPS. German is the source language; English is a translation
layer. License is GPL-3.0-only (PyQt6 requires it) — do not weaken it.

`README.md` has the full architecture and install notes,
`docs/how-trimwerk-works.md` a one-page introduction in plain words. This file is the
short version plus the rules that keep an edit from undoing a previous fix.
Use the [required reading table](#read-before-you-touch) to find the guides for your change.
Read the comment above the function you are about to change: the reasons are
written there, and a lot of them exist because the obvious version was wrong.

For ongoing codebase review work, read and update `docs/code-review-progress.md`.
It records which paths were examined, their limits, and the next areas to sweep.

## Commands

```bash
python3 main.py                # run from a checkout
python3 main.py datei.pdf      # one file; several files → sort/merge preview

python3 tests/run.py           # full suite, one process per module
python3 tests/run.py printing  # only modules whose name matches
python3 tests/run.py tools_crop::test_crop_preview_reuses_both_screen_render_caches
python3 tests/run.py --timings # per-test and per-module timings
pytest tests/test_render.py    # one module, if pytest is installed
```

Run from the repository root. Tests are headless (`QT_QPA_PLATFORM=offscreen`),
build their own PDFs, and import the source tree in place. After a change, run
the module you touched — not the whole suite, unless the change is
cross-cutting. `tests/test_hygiene.py` is the one to run when you move imports.
GitHub runs the suite after every push (`.github/workflows/tests.yml`), on Linux and
Windows; both have to pass. A new system program or library that the tests need goes
into that file too.
Work goes on the branch `testing`. `main` is what everybody gets: a push to it that
passes the tests is published as the latest release ([Windows rules](docs/rules/windows.md)). Only
the user decides what goes there.
The version is stated in `tools/version.py` only.
After verification, commit completed work before reporting it done. Keep any
unrelated changes out of that commit.

## Architecture

Imports only point downwards. Known historical upward exceptions are pinned
shrink-only in `tests/test_hygiene.py` (`_KNOWN_UPWARD_IMPORTS` for cross-package
edges and `_KNOWN_TOPLEVEL_BRIDGES` for top-level modules importing subpackages):
remove entries as layering tasks clean them up; never add new ones.

`tests/test_hygiene.py` keeps every list below complete against the files on disk.

1. **`tools/render/`** — PDF → pixels. Depends on nothing above it.
   `document_cache` (pooled documents + process-wide pdfium lock), `raster` (one page, one progressive bitmap), `region` (viewport region and whole-pixel geometry), `search` (page text and search places)
   `links` (pdfium link annotations and bookmarks), `white_edge` (ink extent on clean pages and scans), `images` (whole-page renders and scale arithmetic), `caches` (thumbnail and full-page LRUs)
   `queue` (single render worker; page turn preempts thumbnails), `form_appearances` (recover a filled text widget whose saved appearance is blank), `placeholder` (page number shown until source pixels arrive)

2. **`tools/viewer/`** — Viewer, page manager, merge and previews.
   `model` (page order, home, source and rotations), `canvas` (page canvas widget), `single_page` (single-page view), `page_editing` (the pen mode of a page)
   `page_colour` (colour-space label under the page), `page_grid` (page manager grid of cards), `manage` (in-memory page-manager edits), `merge` (file sort and merge preview)
   `tab` (document tab), `tab_base` (marker base for tab widgets), `search` (viewer document search), `search_marks` (search hit highlights for page-drawing views)
   `links` (following links and the way back), `bookmarks` (bookmark column and shared open state), `bookmark_presenter` (fills the column of the view on screen), `cutting` (Rand abschneiden decisions)
   `cut_column` (cutting options column), `cut_frame` (cut frame on the canvas), `panel` (the viewer panel and view switching), `rulers` (rulers and shared guides)
   `shortcuts` (thumbnail-grid shortcuts), `navigation` (column at the right edge of each view), `options_column` (head/scroll/foot options column shared by manager and sort), `document_tabs` (document selector and document tab rows sharing one model)
   `start_page` (start page shown before a file is open), `waiting` (tab for missing, locked, damaged or converting files), `result_strip` (tool result notes above the pages), `box_overlay` (screen-only outlines shared by document and Crop/Scale previews)
   `dimensions` (guide distances as technical dimension lines), `scrollbar` (compatibility path for the shared slim scrollbar), `viewport` (shared zoom, scroll and document-track rules), `text_frame` (text box on a page)
   `text_group` (text group on a page), `text_editor` (page text editing panel)

3. **`tools/printing/`** — Print dialog, preview, imposition and spooling.
   `dialog` (what / on what / how), `panes` (its groups of controls; each knows only its own), `printers` (which queues exist and what they can do: every question to CUPS or Qt about a printer), `qt_output` (page images through QPrinter)
   `preview` (draws the sheet), `handling` (poster, n-up, booklet PDFs; no Qt), `content` (Comments & Forms: what of the interactive layer goes on paper), `job` (a PrintRequest captured from the dialog, and the worker that carries it out; no widgets)
   `spool` (Ghostscript + lp, or Qt; no widgets — this is what gets tested when the shop is billed for the output), `winspool` (Windows driver settings through winspool), `gdi_output` (the way out on Windows through GDI), `prefs` (what the print dialog remembers between runs)
   `progress` (measured print preparation progress, independent of the dialog)

4. **`tools/panels/`** — Sidebar/Layout tool panels over shared helpers.
   `compress` (Komprimieren), `grayscale` (Graustufen), `colour_profile` (Farbprofil / CMYK), `crop_resize` (Zuschneiden / Skalieren)
   `nup_sheet` (N-Up panel), `impose` (Broschüre / Ausschießen), `forms` (Formulare / Reduzieren), `ocr` (OCR)
   `preflight` (Druckvorstufenprüfung), `page_numbers` (Seitenzahlen), `export_file` (Datei exportieren — shares Save As converters), `pdfx` (PDF/X export options — a format of export, not a sidebar tool of its own)
   `_shared` (shared panel widgets and helpers, incl. PaperFormatSelector), `_verify` (page-intact verification of converted files), `_colour` (pixel histogram colour analysis), `_cropmarks` (cut mark geometry and streams)
   `_sheet_settings` (Papierformat and sheet drawing for all three Layout tools), `_box_settings` (Beschnitt and Endformat, Scale/Crop only), `_crop_controls` (option sections and measurement editors in Scale/Crop), `nup` (N-Up layout arithmetic without widgets)
   `_booklet` (the opened booklet sheet), `_icc` (CMYK ICC profile choices and lookup), `_prepress` (prepress measurements shared by preflight and PDF/X), `_press_boxes` (shared press-box geometry for prepared pages)
   `_imposition` (imposition flattening helpers without panel widgets), `_images` (pre-GS CMYK image separation), `_grey_scan` (what the greyscale tool finds out about a page), `_grey_grid` (the pages as the greyscale view shows them)
   `_grey_pages` (puts grey pages back into their document), `_report` (what the press check found and the column that shows it)

5. **`tools/shell/`** — Window, styles, settings, shortcuts and single-instance.
   `style` (stylesheet, theme application and icon helper), `settings` (persisted preferences), `settings_window` (the one settings window), `titlebar` (frameless window title row and document tabs)
   `tool_list` (the left tool list), `shortcut_list` (the F1 keyboard shortcut overview), `resize_grips` (frameless window resize grips), `interrupt` (Ctrl+C in the terminal closing the window)
   `window` (MainWindow), `instance` (single-instance handoff of files to a running window), `launches` (putting files of one Explorer launch together), `inputs` (select-all-on-click behaviour for number fields)
   `crash_report` (dialog for a failure and native-crash report of previous run)

Top-level `tools/` modules:

| Module | What it is |
| --- | --- |
| `tools/_base.py` | `BasePanel`, base of every sidebar tool. `ensure_view_snapshot()` / `displayed_pdf()` flatten the page manager into a temp PDF. |
| `tools/app.py` | Real entry point. Logging is installed before the panels import. Root `main.py` is only a dev launcher. |
| `tools/app_state.py` | Current document, page model, page, and the signals tools subscribe to. |
| `tools/ask.py` | Question / confirmation dialog (`ask()`). |
| `tools/brand.py` | `AppBrand`, the mark at the foot of options columns. |
| `tools/colorspace.py` | Colour spaces of a page and `spot_inks()` plate inventory, one open per document. ICCBased classified by stream `/N`. |
| `tools/controls.py` | Shared widgets (`SegmentButton`, `IconButton`, `_Branches`, `LayoutTree` etc.). |
| `tools/document_data.py` | Bookmarks, title, attachments, page numbering and named targets kept when pages are written anew. |
| `tools/export.py` | Save As and Export File format catalog and converters. |
| `tools/font_picker.py` | The searchable font list shared by the tools. |
| `tools/fonts.py` | The one font catalog every tool offers and writes from. No Qt. |
| `tools/ghostscript.py` | Finding and running Ghostscript, `gs_base_flags()` and minimum version check, one conversion on several cores. |
| `tools/gui_release.py` | `give_back()` returning Qt objects to the thread that owns them before last release. |
| `tools/i18n.py` | `tr()`, `N_()`, `key_text()`, language load/save. `_EN` table lives in `i18n_en.py`. |
| `tools/i18n_en.py` | Pure `_EN` translation table (re-exported by `i18n.py` as `_EN`). German source strings are keys. |
| `tools/icons.py` | Every icon, as SVG paths. `icon()` follows the theme and greys out by itself. |
| `tools/input_formats.py` | Accepted input extensions from real Pillow readers, PDF-exporting Office import filters and GS PS/EPS. |
| `tools/jobs.py` | Background jobs other than PDF raster work. Owned, cancellable, waited for at shutdown. Raster tasks use `tools/render/queue.py`. |
| `tools/leased_render.py` | Render queue tasks holding source leases and generation tokens. |
| `tools/logging_setup.py` | Log files, exception hooks, Qt message handler and faulthandler. Qt-free. |
| `tools/message_line.py` | Tool message line above the run button, with Details and log link. |
| `tools/multi_open.py` | Shared converter from images, Office and PostScript inputs to PDF for single and batch opens. |
| `tools/page_numbering.py` | Page-number text and placement, shared by preview and export. |
| `tools/pagebox.py` | Page boxes, rotations, `/UserUnit` helpers and the one place that writes the page manager's pages (Qt-free). |
| `tools/pageverify.py` | Worker process comparing a converted page with its original. Imports nothing from the app. |
| `tools/paper.py` | The one paper-size table. Hiding a size removes it from dropdowns but it still resolves. |
| `tools/pdf_access.py` | Opening PDFs that have a password; leasing unlocked copies to background jobs. |
| `tools/pdf_function.py` | Colour of a spot colourant for prepress black/plate handling. |
| `tools/pdf_layers.py` | Hidden layers stay hidden when pages move to another PDF or through Ghostscript. |
| `tools/pdf_objects.py` | The images and drawings of a page as movable elements (pen mode). |
| `tools/pdf_text.py` | MuPDF text/search work, always in a child process. |
| `tools/plugin_manager.py` | Discovers `BasePanel` subclasses in `plugins/`, and the panel for installing them. |
| `tools/preview_status.py` | `PreviewStatusBar`, the status strip under previews and columns. |
| `tools/publish.py` | `publish_staged()` and `replace_file()` — atomic, permission-preserving publication and Windows-safe replacement. |
| `tools/pure_black.py` | Black before and spot plates after a grey conversion by Ghostscript, and text on pages that stay in colour. |
| `tools/scrollbar.py` | Slim scrollbar used on document and tool views. |
| `tools/source_lifetime.py` | Leases and cleanup of temporary snapshot PDFs used by background readers. |
| `tools/system.py` | What Linux and Windows do differently outside printing: folders, finding programs, process checks. Standard library only. |
| `tools/temp_ownership.py` | Conservative ownership checks and exit-time cleanup for sensitive temp documents. |
| `tools/text_stamp.py` | Text stamping through MuPDF, in a child process. |
| `tools/theme.py` | Every colour, once, in `TOKENS`. Live palette `_TV`: mutated in place; do not rebind it. |
| `tools/thumbnail_size.py` | Default thumbnail geometry shared by page and tool grids. |
| `tools/tool_tile.py` | A tool's coloured tile in the tool list and beside the title of an open one. |
| `tools/version.py` | The one place that states VERSION (`0` until declared finished). |
The program was called Folio until December 2026. The old name stays where saved
work depends on it: the marks `/FolioStyle`, `/FolioField`, `/FolioObject` and
`/FolioLogicalText` in PDFs, `PDF_PRINTER`, the code that takes over old settings
and files (`adopt_old_settings()`, `adopt_old_profiles()`, both installers) and the
paper size of that name. Do not rename those.

## GUI changes: design first, approval, then the app

No visible change goes into the app before the software engineer has approved
it on the design template, `docs/redesign-template.html`. This covers layout,
controls, wording, colours, icons, dialogs and what a click or key does,
however small the change looks.

1. Change the template only. Nothing under `tools/` yet. If the template does
   not show that part, or shows it differently from the app, first make it
   match the app, so that the approval is about the change and nothing else.
2. Try it in a browser: click through it, in light and dark. The address picks
   the view (`#view`, `#layout`, `#print`, `#set=…`, `#tool=…`, `#dark`; the
   last lines of its script list them all).
3. Show it: say what changed and how to open it, with screenshots if you can
   make them. Then stop and ask. Silence, or approval of an earlier version,
   is not approval.
4. After a clear yes, build exactly what was approved. If the app cannot do it
   that way, go back to step 1.

A fix that only makes the app match what the template already shows needs no
new approval. The other `docs/*-concept.html` files are history; do not design
in them.

### UI review checklist

Use this when trying the template and again when verifying the approved app.
Check the states the change can reach. Include the relevant checks in the
report and say which you could only simulate.

- **Focus and keys.** Walk the screen with Tab and Shift+Tab. Check where focus
  starts and where it returns after closing a popup. Try Enter, keypad Enter
  and Escape in an editor, an open dropdown and the dialog. Verify the default
  button, including after a failure. One key press must trigger one action.
- **Availability.** Try no document, an unsuitable selection, invalid input,
  work in progress and a return from cancellation. Check that shortcuts respect
  the same enabled state as the controls and both recover after the action.
- **Fit and legibility.** Check both themes and languages, the smallest supported
  window and increased display scaling. Use a long filename and a long message.
  Check focus outlines, selected text, icons, scrolling and access to the
  primary action and Cancel.
- **Recovery.** Trigger a failure, open Details when available, dismiss it and
  retry. Check the original settings and selection and verify that the action
  runs only once. Follow the [error rules](docs/rules/error-messages.md) for
  the specific presentation and tests.

## If you change this, change that too

Start by finding how something similar is already done and search for every
place that names it (`grep -rn`). The table is the minimum, not a limit.

| You add or change | Also needed |
| --- | --- |
| Any text the user reads | Follow [Internationalization](#internationalization), including labels supplied through variables. |
| A tool | Module in `tools/panels/`; `TOOLS` in `tools/shell/window.py`; `ICON` (drawn in `tools/icons.py`), `INK`, `SUBTITLE`, `NEEDS_DOCUMENT`; name and subtitle in `_EN`; [`self.log`](docs/rules/error-messages.md) and [`run_async`](docs/rules/background-work.md); a test; README ("What it does", "Architecture"). |
| A setting | Follow [Settings](#settings), update the English labels and cover the change in `tests/test_shell_preferences.py`. |
| A keyboard shortcut | Follow the [view shortcut rules](docs/rules/window-and-viewer.md) and update the English labels. |
| A print option | `panes.py`, `dialog.py`, `PrintRequest` in `job.py`, `preview.py`, every way out (`spool.py`, `qt_output.py`, Print to PDF, `gdi_output.py` / `winspool.py`), `prefs.REMEMBERED` if it should be kept. |
| A file type that is opened or saved | Follow [Document input](#document-input) or the [export rules](docs/rules/saving-and-export.md) and update README. |
| A Python package | `requirements.txt`, `pyproject.toml`, `README.md`, `packaging/windows/requirements.txt` and `THIRD-PARTY.txt`, `.github/workflows/tests.yml` if it installs it separately. |
| A system program | `install.sh`, `README.md`, `.github/workflows/tests.yml`, `packaging/windows/build.py`, `system._shipped_programs()`, and a message that names it when it is missing. |
| A colour or icon | Update the shared theme or icon source under [UI](#ui) and its counterpart in the template. |
| A module | The architecture list here and in `README.md`. |
| Behaviour a rule describes | Update the owning rule in the same commit. Link to it from other affected areas. |

In your report, say which of these you changed, and which you could not test
(a real printer, Windows).

## Read before you touch

The detailed rules live in `docs/rules/`. They are as binding as this file.
Before changing anything in an area, read its file completely. A change that
crosses areas needs every file that applies. For example, a tool that reads an
edited PDF in a worker and offers a retry needs the guides for saving,
background work and errors, plus the rules for the tool itself.

| You are changing | Read first |
| --- | --- |
| PDF sources, page order, document writing, saving, export, overwrite, closing edited tabs or rollback | [Saving, exporting and recovery](docs/rules/saving-and-export.md) |
| Jobs, subprocesses, retries, Stop, shutdown, temporary input lifetimes, pdfium, render tasks or caches | [Background work, cancellation and retries](docs/rules/background-work.md) |
| Errors, warnings, message lines, Details or recovery dialogs in any area | [Error messages](docs/rules/error-messages.md) |
| The window, tabs, toolbar, views, page manager, grids, file merging, search, bookmarks, rulers and guides, zoom, keys, "Rand abschneiden" | [Window and viewer](docs/rules/window-and-viewer.md) |
| Crop/Scale, bleed and trim, cut marks, N-Up, the booklet tool | [Layout](docs/rules/layout.md) |
| The pen: editing text, images and drawings on a page | [Page editing](docs/rules/page-editing.md) |
| Printing: the dialog, preview, imposition, spooling | [Print dialog](docs/rules/print-dialog.md) |
| Anything that runs differently on Windows, including printing and the installer | [Windows](docs/rules/windows.md) |

Keep each rule in one place. Global policy belongs here. Put detailed behaviour
in the guide for the area that implements it. When another guide needs the same
rule, link to it and explain when to follow it. Register new guides in the table
above and check the links when moving a rule.

## Hard rules

### Internationalization

- Every user-facing string goes through `tr("Deutsch")`, and the English line
  goes in `_EN` (defined in `tools/i18n_en.py` and imported into `tools/i18n.py` — add
  new entries in `i18n_en.py`). A string missing from `_EN` is shown in German in
  both languages.
- Text passed to `tr()` through a variable needs a manual catalog check. Use
  `N_("Deutsch")` on literal values in string tables and `tr(table[key])` where
  shown. Hygiene checks `RUN_LABEL`/`TITLE`/`SUBTITLE`/`SHEET_NAME`, `busy_label=`
  and `N_()` literals against `_EN`; English `tr()` logs missing keys once.
- `QGroupBox` treats `&` as a mnemonic. A title that should show an ampersand
  is written with `&&` (`SEITENGRÖSSE & HANDHABUNG`).

### Document input

- `tools/input_formats.py` owns accepted extensions: real Pillow readers,
  installed LibreOffice import filters whose document service can export PDF,
  and Ghostscript PostScript/EPS/Illustrator input. Keep every picker, drop
  target and conversion path on these shared sets. Header-only image plugins,
  media/archive placeholders and export-only formats are not PDF inputs.
- `tools/multi_open.py` is the shared converter for single and batch opens.
  Each input needs a unique output directory and isolated LibreOffice profile.
  Check the exact expected output and subprocess status; never pick the first
  unrelated PDF or accept stale output after a failed conversion.
- Preserve JPEG's main-image-only handling (including JPEG aliases); TIFF/GIF
  frames remain pages. Keep native image embedding when supported; decode only
  for unsupported alpha/colour modes or numeric sample display mapping.

### Comments and tests

- Comments explain why, not what. When the behaviour changes, update the
  comment. Do not delete a rationale you have not replaced.
- Do not weaken a test to make it pass.
- `tests/test_hygiene.py` fails the tree for an import unused in its binding
  scope (shadowed local names don't count as use), a name read from module
  scope but never bound, a function/class-body import that repeats a module-global
  import (including inside module `try:`/`if:` blocks), a Pillow 12+ `get_flattened_data`
  or deprecated `getdata` call in `tools/`, and an import cycle — including
  function-level, `from pkg import submod` and relative imports. `__init__.py`
  re-exports are exempt. A name that exists only to force an import order carries
  `# noqa` and a comment (see `tests/support.py` importing `tools.app`: loading
  `QtNetwork` later, once render threads exist, segfaults). It also enforces the
  shrink-only upward-import layer ratchets (`_KNOWN_UPWARD_IMPORTS` and
  `_KNOWN_TOPLEVEL_BRIDGES`): new upward imports and stale allow-list entries fail.
- `PLAN.md` is immutable; changes to it fail `tests/test_plan_integrity.py` via SHA-256 check
  against `PLAN-STATUS.md` `plan_sha256`. Never update `plan_sha256` to make the test pass;
  track progress in `PLAN-STATUS.md`.

### External binaries

Missing `gs`, `pdftoppm`, `tesseract`, `soffice`, `lp` / `lpstat` (optional
`ocrmypdf`) must produce a message that names the missing program, not a
traceback. Dependency lists live in `requirements.txt` and `README.md` only.

### UI

- What cannot be used right now is greyed out with `setEnabled` and keeps its
  place. Do not hide a control because it has nothing to do.
- Paper sizes come from `tools/paper.py`. No local size table. See
  [print media](docs/rules/print-dialog.md) for unknown sizes.
- Use the [displayed document](docs/rules/saving-and-export.md) for panel
  operations and previews, and [error messages](docs/rules/error-messages.md)
  for tool messages, waiting documents and recovery dialogs.
- Switches and flat icon buttons come from `tools/controls.py`.
- New widgets use `_TV` / `apply_theme_globally`. Colours come from `TOKENS`,
  icons from `tools/icons.py`; a view defines neither. Greys stay neutral, so
  that they do not tint how a page is judged.
- The tick and the arrows in the stylesheet are files in `tools/shell/images/`
  (shipped in wheels per `pyproject.toml` `package-data`). After changing their
  colours run `python3 packaging/draw_images.py`.
- Tool list layout, form/split tool columns, `PaperFormatSelector` size fields,
  title row and tool switching: [tool column and form rules](docs/rules/window-and-viewer.md#tool-column-and-form-layout).
- How the redesign was built and why: `docs/archive/redesign-implementation.md`.

### Settings

Settings live in one window, are written only on Speichern (except ICC install),
and language choice applies on next launch — details in
[Settings window](docs/rules/window-and-viewer.md#settings-window). Session
language and its `QLocale` never change mid-session when choosing a language.

### Keyboard actions

Enter/Enter pad primary-action routing, spin-box commit before running, Ctrl via
`plain_control()`, popups and `key_text()`: [Keyboard actions](docs/rules/window-and-viewer.md#keyboard-actions).

### Stylesheets

These mistakes have already shipped as bugs:

- A `QCheckBox` / `QRadioButton` without `background: transparent` paints
  an opaque bar across the group box.
- Indicator `border` is drawn *outside* `width` / `height`, and the row
  does not grow to fit it. A ticked control is then clipped top and bottom.
  Draw the mark inside the box, and give the control a `min-height` that
  holds it.
- `QSpinBox` up/down buttons: any paint property (even a transparent
  background) replaces the native arrows with empty slivers. The app
  stylesheet therefore gives the arrows as image files. See the UI section above.
- `QComboBox` gets its height from `min-height`, never from vertical
  padding — padding makes the popup one row short. A restyled
  `::drop-down` needs its `::down-arrow` image, or the arrow disappears.
- An unscoped `QWidget { background }` paints every plain widget, including
  panes inside a group box. A transparent override has to name the object
  (`QWidget#printPaneHost { background: transparent }`). A stylesheet with
  no selector does not do that job.
- Set `selection-color` together with `selection-background-color` on input
  fields. The native white selected text is unreadable on the light theme's
  pale selection background, including inside numeric editors.
- A `min-height` in a stylesheet beats `setFixedHeight()`. The plain
  `QPushButton` rule has none, or it squeezes the headers in Layout.

## Tests, the heap fault

A full suite in one process dies of a heap fault about three times in eight,
late, after most tests have passed. `python3 tests/run.py` with no arguments
is one process per module for that reason. `--one-process` reproduces it on
purpose. The runner calls `os._exit` so Qt/pdfium teardown cannot turn a
green run into a non-zero status.

An isolated module has 180 seconds by default (`--module-timeout SECONDS` to
override). The runner prints its name before launch, captures its output in
temporary files, and reports timeouts and crashes separately. Partial PASS
lines are diagnostic only and do not count toward the totals.

Printing tests were split into behavior modules because piling `PrintDialog`s,
tab switches and pdfium renders into one process can fault. The isolated
`test_printing_dialog` module can still crash intermittently, including after
some PASS lines and before its summary. Rules:

- Close every dialog you open, in `finally`, and `deleteLater` the tab.
- Do not add a test that opens a dialog just to look at it. Assertion-only
  checks on `spool.py` / `handling.py` belong there or in
  `tests/test_print_handling.py`, not in another `PrintDialog`.
- Run `python3 tests/run.py printing` on its own. If a module crashes, report
  it separately from assertion failures and rerun that module to see whether
  it repeats. PASS lines before a crash do not make the run green. Investigate
  a repeatable crash or FAIL rather than attributing it to the old heap fault.
- `tests/support.py` sets `TRIMWERK_LOG_DIR` to a temp dir before importing
  the app. Do not point test logs at the user's real log.

## Project layout

```
main.py                  dev launcher (not installed)
tools/app.py             real entry point
tools/render/            pdfium, caches, render queue
tools/viewer/            canvas, tabs, page manager, merge, rulers
tools/printing/          print dialog, preview, spooling
tools/panels/            sidebar tools + shared helpers
tools/shell/             window, style, settings, single-instance
plugins/                 dropped-in BasePanel subclasses
tests/                   tests/run.py is the pytest-free runner
packaging/windows/       builds the Windows installer
docs/                    how-trimwerk-works, print-dialog concept, i18n notes
.github/workflows/       the automatic test run
```
