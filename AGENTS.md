# AGENTS.md — Trimwerk

A desktop PDF viewer, page manager and prepress toolkit for print shops, on
Linux and Windows. Python 3.9+ (PyQt6), shells out to Ghostscript, poppler,
tesseract, LibreOffice and CUPS. German is the source language; English is a translation
layer. License is GPL-3.0-only (PyQt6 requires it) — do not weaken it.

`README.md` has the full architecture and install notes,
`docs/how-trimwerk-works.md` a one-page introduction in plain words. This file is the
short version plus the rules that keep an edit from undoing a previous fix.
More rules for single areas are in `docs/rules/`, see "Read before you touch".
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
passes the tests is published as the latest release (`docs/rules/windows.md`). Only
the user decides what goes there.
The version is stated in `tools/version.py` only.
After verification, commit completed work before reporting it done. Keep any
unrelated changes out of that commit.

## Architecture

Imports only point downwards.

1. **`tools/render/`** — PDF → pixels. Depends on nothing above it.
   `document_cache` (pooled documents + the process-wide pdfium lock),
   `raster`, `region`, `search`, `links`, `white_edge`, `images`, `caches`, `queue` (one worker; a page turn
   preempts thumbnails).
2. **`tools/viewer/`** — `model`, `canvas`, `single_page`,
   `page_editing` (the pen mode of that page), `page_colour`, `page_grid`,
   `manage` (in-memory page-manager edits), `merge`, `tab`, `tab_base`,
   `search`, `search_marks`, `links`, `bookmarks`, `bookmark_presenter`, `cutting`, `cut_column`, `cut_frame`,
   `panel`, `rulers`, `shortcuts`, `navigation`, `options_column`, `document_tabs`,
   `start_page`, `waiting`, `result_strip`, `box_overlay`, `text_frame`, `text_group`,
   `text_editor`.
3. **`tools/printing/`** — `dialog` (what / on what / how), `panes` (its groups
   of controls; each knows only its own), `printers` (which queues exist and
   what they can do: every question to CUPS or Qt about a printer),
   `qt_output` (page images through `QPrinter`), `preview` (draws the sheet), `handling` (poster, n-up, booklet PDFs; no Qt), `content`
   (Comments & Forms), `job` (a `PrintRequest` captured from the dialog, and
   the worker that carries it out; no widgets), `spool` (Ghostscript + `lp`,
   or Qt; no widgets — this is what gets tested when the shop is billed for
   the output), `winspool` and `gdi_output` (the way out on Windows), `prefs`.
4. **`tools/panels/`** — one module per sidebar tool, over `_shared.py`,
   `_verify.py`, `_colour.py`, `_cropmarks.py`, `_sheet_settings.py` (Papierformat and the drawing of a sheet, for all three Layout tools), `_box_settings.py` (Beschnitt and Endformat, Scale/Crop only), `nup.py` (N-Up without widgets), `_booklet.py` (the opened sheet), `_icc.py`, `_prepress.py`,
   `_imposition.py`, `_grey_scan.py` (what the greyscale tool finds out about a page), `_grey_pages.py` (puts
   grey pages back into their document).

**`tools/shell/`** — `style`, `settings`, `settings_window`, `titlebar`, `tool_list`, `shortcut_list`,
`resize_grips`, `interrupt`, `window`, `instance`, `launches`, `inputs`, `crash_report`.

| Module | What it is |
| --- | --- |
| `tools/app.py` | Real entry point. Logging is installed before the panels import. Root `main.py` is only a dev launcher. |
| `tools/app_state.py` | Current document, page model, page, and the signals tools subscribe to. |
| `tools/_base.py` | `BasePanel`. `ensure_view_snapshot()` / `displayed_pdf()` flatten the page manager into a temp PDF. |
| `tools/jobs.py` | Background jobs other than PDF raster work. Owned, cancellable, waited for at shutdown. Raster tasks use `tools/render/queue.py`. |
| `tools/system.py` | What Linux and Windows do differently outside printing: folders, finding programs, process checks. Standard library only. |
| `tools/theme.py` | Every colour, once, in `TOKENS` (the names of `docs/redesign-template.html`). Live palette `_TV`: mutated in place; do not rebind it. |
| `tools/icons.py` | Every icon, as SVG paths. `icon()` follows the theme and greys out by itself. |
| `tools/i18n.py` | `tr()`. German source strings are the keys; English is `_EN`. |
| `tools/paper.py` | The one paper-size table. Hiding a size removes it from dropdowns but it still resolves. |
| `tools/colorspace.py` | Colour spaces of a page, one open per document, not per page. |
| `tools/ghostscript.py` | Finding and running Ghostscript, one conversion on several cores. |
| `tools/pdf_access.py` | Opening PDFs that have a password. |
| `tools/source_lifetime.py`, `tools/leased_render.py` | Who owns temporary PDFs that background readers still use. |
| `tools/page_numbering.py` | Page-number text and placement, shared by preview and export. |
| `tools/pdf_text.py`, `tools/text_stamp.py` | MuPDF work, always in a child process. |
| `tools/pure_black.py` | Black before and spot plates after a grey conversion by Ghostscript, and the text of pages that stay in colour. `tools/pdf_function.py` works out the colour of a spot. |
| `tools/pdf_layers.py` | Hidden layers stay hidden when pages move to another PDF or through Ghostscript. |
| `tools/pageverify.py` | Worker process comparing a converted page with its original. Imports nothing from the app. |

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

## If you change this, change that too

Start by finding how something similar is already done and search for every
place that names it (`grep -rn`). The table is the minimum, not a limit.

| You add or change | Also needed |
| --- | --- |
| Any text the user reads | `tr("Deutsch")` and the line in `_EN` (`tools/i18n.py`). Text handed to `tr()` in a variable is not checked by the tests, apart from tool names and subtitles. |
| A tool | Module in `tools/panels/`; `TOOLS` in `tools/shell/window.py`; `ICON` (drawn in `tools/icons.py`), `INK`, `SUBTITLE`, `NEEDS_DOCUMENT`; name and subtitle in `_EN`; `self.log` and `run_async`; a test; README ("What it does", "Architecture"). |
| A setting | `tools/shell/settings.py`; the page, `_values()` and `_save()` in `settings_window.py`; `_EN`; `tests/test_shell_preferences.py`. |
| A keyboard shortcut | The views that act on it (`SinglePageView` and `PreviewPane`, see `docs/rules/window-and-viewer.md`); `tools/shell/shortcut_list.py`; `_EN`. |
| A print option | `panes.py`, `dialog.py`, `PrintRequest` in `job.py`, `preview.py`, every way out (`spool.py`, `qt_output.py`, Print to PDF, `gdi_output.py` / `winspool.py`), `prefs.REMEMBERED` if it should be kept. |
| A file type that is opened or saved | Open: `tools/input_formats.py`, `tools/multi_open.py`. Save: `tools/export.py`, which Save As and the export tool share. README. |
| A Python package | `requirements.txt`, `pyproject.toml`, `README.md`, `packaging/windows/requirements.txt` and `THIRD-PARTY.txt`, `.github/workflows/tests.yml` if it installs it separately. |
| A system program | `install.sh`, `README.md`, `.github/workflows/tests.yml`, `packaging/windows/build.py`, `system._shipped_programs()`, and a message that names it when it is missing. |
| A colour or icon | `tools/theme.py` `TOKENS` / `tools/icons.py`, and the same in the template. |
| A module | The architecture list here and in `README.md`. |
| Behaviour a rule describes | That rule, in the same commit. |

In your report, say which of these you changed, and which you could not test
(a real printer, Windows).

## Read before you touch

The detailed rules live in `docs/rules/`. They are as binding as this file.
Before changing anything in an area, read its file completely. A change that
crosses areas needs every file that applies.

| You are changing | Read first |
| --- | --- |
| Errors, warnings, message lines, Details or recovery dialogs in any area | `docs/rules/error-messages.md` |
| The window, tabs, toolbar, views, page manager, grids, file merging, search, bookmarks, rulers and guides, zoom, keys, "Rand abschneiden" | `docs/rules/window-and-viewer.md` |
| Crop/Scale, bleed and trim, cut marks, N-Up, the booklet tool | `docs/rules/layout.md` |
| The pen: editing text, images and drawings on a page | `docs/rules/page-editing.md` |
| Printing: the dialog, preview, imposition, spooling | `docs/rules/print-dialog.md` |
| Anything that runs differently on Windows, including printing and the installer | `docs/rules/windows.md` |

A new rule goes into the file of its area, not into this one, unless it
applies everywhere.

## Hard rules

### Internationalization
- Every user-facing string goes through `tr("Deutsch")`, and the English line
  goes in `_EN`. A string missing from `_EN` is shown in German in both
  languages.
- `QGroupBox` treats `&` as a mnemonic. A title that should show an ampersand
  is written with `&&` (`SEITENGRÖSSE & HANDHABUNG`).

### Concurrency
- Every pdfium call takes `PDFIUM_LOCK` in `tools/render/document_cache.py`.
  libpdfium is not thread-safe across documents either. Never hold that lock
  and the registry lock at the same time.
- Tool background work goes through `tools.jobs` (`run_async` on panels).
  PDF raster work goes through the existing single-worker `tools/render/queue.py`.
  Do not start a separate `threading.Thread` or `QThread` from a panel.
- Cancel owned jobs on tab close and window close (`cancel_owner()`).
- Widgets are touched on the GUI thread. A worker delivers results with a
  signal or the jobs callbacks. `QTimer.singleShot` created on a worker never
  fires — that thread has no event loop.
- A worker never drops the last reference to a Qt object it reports through.
  `tools/jobs.py` and the render queue return theirs with
  `tools.gui_release.give_back()`. Destroyed on the worker, the object dies
  while the GUI thread is delivering its last signal, and the process with it.
- Before touching a dialog a worker might outlive, check `_is_gone`
  (`sip.isdeleted`). `deleteLater` leaves a Python wrapper whose C++ half is
  already dead; using it does not raise, it takes the process down.

### What a tool is allowed to read
- Operations use the page-manager view (`ensure_view_snapshot()` /
  `displayed_pdf()`), not the file on disk. Reorder, rotate and insert live
  in `PageModel` until save. A screen preview may resolve each displayed
  position through `PageModel.page_source()` and `get_rotation()` instead of
  flattening the PDF; Crop/Scale does this to reuse the viewer's render cache.
  Never read the original path alone and lose unsaved page-manager edits.
- Do not guess a paper size. Unknown or "leave it to the printer" is `None` /
  empty, and the job sends no `media` option. Guessing A4 is how an SRA3 job
  printed an A4 area. Poster, N-Up and booklet are the exception that needs a
  real sheet: they refuse to print until the operator selects a resolvable
  stock from the paper dropdown (on Windows the sheet is the driver's). Queue-only sizes keep
  their measured dimensions as a `Custom.…` key; source-sized fallback is never
  allowed for imposed output.
- A page copied in the page manager is a second entry for the *same* source
  page. pypdf's `rotate()` adds to the `/Rotate` it finds, and a reader hands
  out the same page object for both entries, so the turn must go onto the
  writer's copy — `tools.pagebox.add_turned_page()`, which clones the page
  first. Turning the reader's page turned the second copy once more than the
  first, and the document's second page came out 90 degrees further round.

### Writing the page manager's view
- The pages of the view are written in one place: `tools.pagebox.write_view_pages(writer, sources, rotations)`.
  A module that resolves a turn (`get_rotation()`) must not put pages into a
  pypdf writer itself. `tests/test_pagebox_rules.py` enforces that.
- Write the view with `append`, not `add_page`. `add_page` copies the page
  but not the catalog's `/AcroForm`, so every field was gone from the
  flattened view and from the saved file as soon as the page manager had been
  edited: the Formulare tool reported no fields and Ctrl+S wrote a file that
  could no longer be filled in. `write_view_pages` appends the pages of one
  file in a single call — one call per page would copy the reader's
  resources once per page and double the file's size.
- Copies of a page share their content streams and resources in the written
  view. Never draw on a page with pypdf's `merge_page()` family: it overwrites
  the shared stream, and every copy got the page numbers of all copies. Use
  `tools.pagebox.draw_over_page()`, which gives the page its own content list.
- The print path is the one exception: `tools/printing/spool.py` writes its
  subset itself, because it rebuilds the form for the printer
  (`tools/printing/content.py`) instead of keeping the catalog's `/AcroForm`.
- A quarter turn is told apart from a half turn in one place:
  `tools.pagebox.is_quarter_turned()`. A turn of 90 or 270 degrees swaps the
  page's width and height, a turn of 180 degrees does not. The places that
  still spell `rotation % 180` out are listed in
  `tests/test_pagebox_rules.py`; that list may only get shorter.

- `write_view_pages(document=model.document_source(path))` keeps what belongs to
  the document as a whole (`tools/document_data.py`): bookmarks, title and
  author, attachments, page numbering, named targets. Leave it out and a save
  drops them. `PageModel.home` says which page of the file a uid is; `src` alone
  does not say which file its number counts in.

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

### Document export
- `tools/export.py` owns the Save As format catalog and converters. Keep Ctrl+S
  as PDF save; Ctrl+Shift+S offers other formats. Non-PDF output is a copy and
  must not retarget the PDF tab or clear its model edits. Capture source pages,
  order and rotations on the GUI thread, then convert in a cancellable job
  owned by the tab. Honour partial selection only in the visible page manager.
- The Export File tool uses the same catalog and tab-owned export job.
  Its PDF option writes a copy, preserving both MediaBox and CropBox.
- Office export must explicitly choose Writer/Impress/Draw's PDF input filter
  and use an isolated LibreOffice profile (RTF uses flowing HTML instead).
  EPUB uses Cairo SVG pages in an EPUB 3 fixed-layout package; Writer's EPUB
  exporter cannot handle PDF-imported drawing objects. Never infer PDF export
  support from the list of Office files the app can open. Missing binaries get
  a named error.
- Resolve a page through `PageModel.page_source()`, never `foreign_src` or `src`
  alone: a file another tab has saved over is read from a private copy.
- Register a document made for a tab with `temp_ownership.delete_at_exit()`.
  Ctrl+S then asks for a destination instead of saving into it.
- A file staged with `mkstemp` is published with `tools.publish.publish_staged`,
  never a bare `os.replace`: the staging mode is 0600, and a document saved
  that way locks colleagues out of the shared folder.
- Replace a finished file with `tools.publish.replace_file`, never a bare
  `os.replace`: Windows refuses while the viewer has the old one open. Before
  deleting a temporary PDF call `let_go()`, for the same reason.
- Stage all outputs before publishing, preserve existing files on failure, and
  confirm replacement of numbered page files. Multipage TIFF is a single file;
  SVG/EPS and other images use one numbered file per page.

### Memory
- Render caches are bounded by bytes, not by count, and entries carry a file
  revision (`_stat_key`). Keep both.
- The large full-page cache and small thumbnail cache are shared by screen
  previews. `cached_screen_page()` can use either. Keep the print preview's
  render path separate: its form and annotation visibility differs from the
  screen view, so shared screen pixels could misrepresent the printed sheet.
- A page at rest is shown at the scale it was rendered for, or shrunk to half
  and less (`_good_enough`, `PreviewPane.draw_page`). A cached render that is a
  little too large blurs text just as one that is too small does: it is a
  stand-in until the exact render arrives, never the final image.

### Comments and tests
- Comments explain why, not what. When the behaviour changes, update the
  comment. Do not delete a rationale you have not replaced.
- Do not weaken a test to make it pass.
- `tests/test_hygiene.py` fails the tree for an unused import, a name read
  from module scope but never bound, a function-level import that repeats the
  module's own import, and an import cycle — including imports inside
  functions. `__init__.py` re-exports are exempt. A name that exists only to
  force an import order carries `# noqa` and a comment (see `tests/support.py`
  importing `tools.app`: loading `QtNetwork` later, once render threads exist,
  segfaults).

### External binaries
Missing `gs`, `pdftoppm`, `tesseract`, `soffice`, `lp` / `lpstat` (optional
`ocrmypdf`) must produce a message that names the missing program, not a
traceback. Dependency lists live in `requirements.txt` and `README.md` only.

### UI

- The tool list (`TOOLS` in `tools/shell/window.py`) has no group headings; a
  line parts one kind of work from the next. A tool names its icon, the ink of
  its tile (`ICON`, `INK`) and one line of explanation (`SUBTITLE`). With
  `NEEDS_DOCUMENT` it stays in the list, grey, while no document is open. Tool columns do not repeat the file name;
  the status bar shows it. An open tool hides the list and takes its place; the back
  arrow in its fixed header returns. Layout comes from the toolbar and has no
  arrow. PDF/X is a format of the export tool, not a tool of its own
  (`PdfxOptions` in `tools/panels/pdfx.py`).
- A tool that is only a form is a slim options column beside the single-page
  viewer (`BasePanel._setup`). It does not get its own preview pane.
  Crop/Scale, N-Up and Broschüre show their output sheets, and
  Graustufen its grid. `BasePanel.setup_split_view` supplies the
  common options column and preview frame for those four. The
  document tabs lie in the title row (`TitleBar.set_documents`) and the toolbar
  below spans the window. Free space in the title row moves the window; a tab
  does not. The toolbar switches between Preview, Manage Pages and Layout. Crop/Scale and its
  output-sheet rulers live in Layout. A tool switch swaps
  the workspace below them without moving the document tabs or their pages.
  The tab strip shows a pointer preview and insertion marker for page and
  file card drops. Commit the new tab at the advertised slot, and only remove
  pages from the source once the destination PDF tab has opened.
  Holding Ctrl at drop time copies pages and leaves the source model intact.
- What cannot be used right now is greyed out with `setEnabled` and keeps its
  place. Do not hide a control because it has nothing to do.
- A tool speaks through `self.log`, the line above its button
  (`tools/message_line.py`): the last message only, the rest behind "Details".
  It is hidden while there is nothing to say. Stop sits in it. The run button
  keeps its name while running.
- `PaperFormatSelector` always shows its size fields. They are grey and say how
  large the sheet is (`show_size()`), until "Benutzerdefiniert" is chosen. That
  brings back the size typed in last, so write other values after it.
- Follow `docs/rules/error-messages.md` for errors and recovery actions. Tools and
  views normally use their message line. Decisions and failures that interrupt
  a dialog use the shared question window. A document that cannot be shown (being
  converted, locked, damaged, missing) is a `WaitingTab` (`tools/viewer/waiting.py`),
  replaced in its place by the document. So `PageViewerPanel._open()` returns None
  for everything that is not there at once. A conversion that ends while another
  tab is in front does not take the front.
- Switches and flat icon buttons come from `tools/controls.py`.
- New widgets use `_TV` / `apply_theme_globally`. Check light and dark.
  Colours come from `TOKENS`, icons from `tools/icons.py`; a view defines
  neither. Greys stay neutral, so that they do not tint how a page is judged.
- The tick and the arrows in the stylesheet are files in `tools/shell/images/`.
  After changing their colours run `python3 packaging/draw_images.py`.
- How the redesign was built and why: `docs/redesign-implementation.md`.
- All settings are in one window (`tools/shell/settings_window.py`), one page per
  section. Nothing is written before Speichern, own paper sizes included; only an
  ICC profile is installed at once. A new setting goes into `_values()` and
  `_save()`, or the button stays grey when it changes. Enter in the row of a new
  paper size adds it instead of saving.
- Language selection saves the next launch's preference; the status bar
  says so. Keep the current session and its translation language intact; never
  restart or close the app when a language is selected.
- Enter and keypad Enter run the visible tool's primary action, including
  when its shared page preview has focus. `BasePanel` owns these window
  shortcuts; hidden tools and modal dialogs must not trigger them. Respect
  the Run button's disabled state and disable shortcut auto-repeat. The
  ordinary viewer retains Enter page navigation when no tool is active.
  Enter commits an edited spin box value before running; otherwise a typed
  sheet size launched with the previous value still in the field.
- Test Ctrl with `plain_control()`: on Windows AltGr arrives as Ctrl+Alt. An open
  menu or dropdown keeps its keys (`activePopupWidget()`), as a dialog does. Write
  the names of keys with `key_text()`, or the German interface says "Ctrl".
- Paper sizes come from `tools/paper.py`. No local size table.
- Stylesheet traps that have already shipped as bugs:
  - A `QCheckBox` / `QRadioButton` without `background: transparent` paints
    an opaque bar across the group box.
  - Indicator `border` is drawn *outside* `width` / `height`, and the row
    does not grow to fit it. A ticked control is then clipped top and bottom.
    Draw the mark inside the box, and give the control a `min-height` that
    holds it.
  - `QSpinBox` up/down buttons: any paint property (even a transparent
    background) replaces the native arrows with empty slivers. The app
    stylesheet therefore gives the arrows as image files, see below.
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
