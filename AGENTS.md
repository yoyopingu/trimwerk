# AGENTS.md — Folio

A desktop PDF viewer, page manager and prepress toolkit for print shops, on
Linux and Windows. Python 3.9+ (PyQt6), shells out to Ghostscript, poppler,
tesseract, LibreOffice and CUPS. German is the source language; English is a translation
layer. License is GPL-3.0-only (PyQt6 requires it) — do not weaken it.

`README.md` has the full architecture and install notes,
`docs/how-folio-works.md` a one-page introduction in plain words. This file is the
short version plus the rules that keep an edit from undoing a previous fix.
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
GitHub runs the suite after every push (`.github/workflows/tests.yml`); Linux
has to pass, Windows may fail while its support is new. A new system program or
library that the tests need goes into that file too.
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
   `start_page`, `waiting`, `box_overlay`, `text_frame`, `text_group`,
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
   `_verify.py`, `_colour.py`, `_cropmarks.py`, `_icc.py`, `_prepress.py`,
   `_imposition.py`.

**`tools/shell/`** — `style`, `settings`, `settings_window`, `titlebar`, `tool_list`, `shortcut_list`,
`resize_grips`, `interrupt`, `window`, `instance`, `inputs`, `crash_report`.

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
- The page manager's options column lives inside its document tab. Keep the tabs
  attached when changing views. The grid materializes only viewport cards
  and shares one action strip among them. Rotate and drag edits use the
  manager's undo history. Inserted blank pages use a one-page source so
  adding a blank does not rebuild the document or invalidate existing rasters.
  Orientation selection reads displayed page geometry in an owned job.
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
  Crop/Scale (including N-Up) and Broschüre show their output sheets, and
  Graustufen its grid. `BasePanel.setup_split_view` supplies the
  common options column and preview frame for those three. The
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
- The window is frameless. It is moved with `startSystemMove()` from the title row
  and resized by the grips of `tools/shell/resize_grips.py`: on Wayland a program
  cannot place or size itself from the mouse.
- Ctrl+C in the terminal closes the window like Ctrl+Q
  (`tools/shell/interrupt.py`); a second one ends Folio at once.
- `MainWindow` clamps its minimum size to the screen, restores its geometry, and
  names the document in front in its title. Closing while `running_work()` or a
  tool job is under way asks first. A file named but not there reaches
  `open_file()`, which shows it in a `WaitingTab`.
- Links and bookmarks are read with pdfium in jobs (`tools/render/links.py`),
  followed by `tools/viewer/links.py`. Targets count in the file they were read
  from and are mapped to positions through `PageModel.home`. A cut or edited page
  takes its links from the document, not from its one-page file. Only web and
  mail addresses are opened: the address comes from somebody else's file.
- The bookmarks column (`tools/viewer/bookmarks.py`) stands left of the column at
  the right edge, in every view that shows a document, so that it covers no tool.
  Each view has a `BookmarkColumn` of its own; `Bookmarks` holds whether they are
  open and what they list, `tools/viewer/bookmark_presenter.py` fills it for the
  view on screen. A click goes to the page; in the page manager it picks the
  chapter (up to the next bookmark on the same level or above, counted in
  `PageModel.home`), with Ctrl as well as what is picked. A new view with a
  navigation column gets a `BookmarkColumn` beside it.
- The three-line button holds the main menu. A menu is hidden, so its actions
  are also added to the window, or their shortcuts do not fire. F10 opens it.
- Speichern in the toolbar is Ctrl+S. It and the dot in the tab both ask
  `PdfTab.has_unsaved_changes()`. A view has one filled button: with a tool
  open, Drucken is only tinted (`quiet`).
- A tool speaks through `self.log`, the line above its button
  (`tools/message_line.py`): the last message only, the rest behind "Details".
  It is hidden while there is nothing to say. Stop sits in it. The run button
  keeps its name while running.
- Files dropped from the file manager arrive at `PageViewerPanel._take_files`.
  A view that accepts drags of its own must ignore foreign ones, or they never
  get there.
- Graustufen is the second side of "Seiten verwalten" and not in the tool list.
  `PagesSwitch` stands at the same place on both sides, so both columns are 296
  wide. The panel stays one per window; the page manager is one per tab.
- Broschüre is the second side of Layout in the same way (`LayoutSwitch`,
  `BasePanel.use_side_switch()`) and not in the tool list either. Layout opens on
  the side that was used last. A sheet too small for the pages is still drawn;
  the reason stands above the button, which is off.
- The bottom row is the same in every view: `AppBrand` (`tools/brand.py`) under the
  column at the left, the `PreviewStatusBar` beside it, both 30 px high. A new
  options column ends with an `AppBrand`, and no status bar runs below a column.
- The search (`tools/viewer/search.py`) is about the document in front, as the page
  manager shows it. `tools/render/search.py` reads the text of a page once and keeps
  it with its places; the job is owned by the viewer panel. A view that shows pages
  marks what is found with `SearchMarks` / `paint_marks` and is led to it by
  `show_place(position, box)` and asked by `shown_position()`. Marks are for the
  screen: never in the print preview. Stepping goes from page to page, not from
  match to match. The field takes Enter, Escape, Up and Down for itself
  (`ShortcutOverride`), or Enter would run the open tool.
- Places of letters come from `region.shown_matrix()`, never from the height of the
  page: a page with a CropBox or a `/Rotate` had them beside the text.
- `PaperFormatSelector` always shows its size fields. They are grey and say how
  large the sheet is (`show_size()`), until "Benutzerdefiniert" is chosen. That
  brings back the size typed in last, so write other values after it.
- The columns of "Seiten verwalten" and "Dateien öffnen" are one class,
  `OptionsColumn` (`tools/viewer/options_column.py`): head, scrolling options, foot.
  Both grids draw their cards with `paint_card()`; a file card has a second line
  with its kind and pages. Pages are counted in a job, never on a click.
- While files are converted, "Dateien öffnen" is locked and its message line has
  Stop. Each merge writes into a folder of its own, because the one that was
  stopped may still be writing.
- Waiting and errors have three forms. What a tool or view has to say goes into its
  message line. Only a decision gets a window: `tools.ask.ask()`, whose last answer
  is the filled button and whose key `""` changes nothing. In tests an `ask()`
  nobody answers fails instead of hanging. A document that cannot be shown (being
  converted, locked, damaged, missing) is a `WaitingTab` (`tools/viewer/waiting.py`),
  replaced in its place by the document. So `PageViewerPanel._open()` returns None
  for everything that is not there at once. A conversion that ends while another
  tab is in front does not take the front.
- Closing the window asks once for all changed documents (`can_close_all()`).
- A file that cannot be converted is asked about before the others are merged.
- A button that opens a list is `MenuButton`, not `setMenu()`: with a styled
  arrow Qt forgets the padding of the label.
- The column of the pen (`PageTextEditor`) takes the place of the tool list, or
  of the open tool; `PageViewerPanel._editing_page()` says whether it is there.
  All its controls are always in sight, and `_sync_controls()` greys out what the
  selection has no use for. The hint on top has room for three lines, so that
  nothing below it moves.
- The press check returns a `Report` of `Finding`s (`tools/panels/_report.py`),
  each a problem, a note or passed, with its page numbers. Coloured pages, live
  transparency under X-4 and a missing bleed are notes: nothing is wrong. The
  column shows pages by their place in the page manager, not by number, and says
  so when the document was changed after the check.
- `GreyGrid` (`tools/panels/_grey_grid.py`) paints its cards itself. The frame
  says what a page becomes: neutral is grey, petrol is colour, thin was found by
  Folio, thick was set by hand, dashed is grey in the file already. Shift takes
  the first and the last page of a range. A page moved with one of the two
  fields gets a mark by hand only where it differs from what Folio found.
- Every view has a column at its right edge (`tools/viewer/navigation.py`): its
  own tools on top (`add_tool`), page and zoom below. `GridNavigation` serves
  the grids and needs only what `CardGrid` offers. A grid has no percentage and
  no 1:1; it says which pages are in sight and can show all of them.
  Its cards change size only through `CardGrid.set_card_width()`, which keeps the
  pages in sight: the scroll bar counts pixels, not pages.
- Switches and flat icon buttons come from `tools/controls.py`.
- There is one icon, `app_icon()`: window, sidebar, `install.sh` and the Windows
  setup all draw it with that. `setDesktopFileName` has to name the shortcut
  `install.sh` writes, or a Linux task bar shows a generic icon.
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
- Thumbnail-grid shortcuts live in `tools/viewer/shortcuts.py`. All other view
  keys go through `_ViewerKeyFilter` in `tools/viewer/panel.py`, which only picks
  the view on screen; what they do is `command_key()` and `page_key()` of
  `SinglePageView` and `PreviewPane`. A new key goes into both, and into the list
  behind F1 (`tools/shell/shortcut_list.py`).
- F5, F6 and F7 press the toolbar buttons Preview, Manage Pages and Layout. Such a
  key or button goes to its view and stays there when used again; it never toggles.
- Test Ctrl with `plain_control()`: on Windows AltGr arrives as Ctrl+Alt. An open
  menu or dropdown keeps its keys (`activePopupWidget()`), as a dialog does. Write
  the names of keys with `key_text()`, or the German interface says "Ctrl".
- `MainWindow._switch()` sets the active
  tool preview, so Ctrl+0 / Ctrl+1 act on the visible Crop/Scale sheet
  instead of the hidden viewer. `PreviewPane` in `tools/panels/_shared.py`
  owns fit and physical-size zoom for those sheets. Do not add a conflict.
- Those sheets zoom like the page view: the anchor, scroll, limits and screen
  DPI rules live once, in `tools/viewer/viewport.py`. A sheet renderer asks
  `PreviewPane.begin_sheet()` which part to allocate (past `MAX_RENDER_PX`
  only the visible window) and places source pages with `draw_page()`, which
  re-renders the visible part at the exact size when the cached image is too
  coarse. Do not allocate a whole zoomed sheet or cap its pages at the cache's
  resolution.
- Both views have one vertical track for the whole document
  (`viewport.sync_document_track`); do not add a second bar for panning. The
  panels' `PreviewPageBar` only holds the page index and stays hidden.
- Guides are shared too (`GuideHost` / `GuideSurface` in `rulers.py`). In both
  views a cyan guide belongs to its page (or N-Up sheet) and an orange one,
  pulled out with Shift held, to the document. Only orange ones are measured
  (`tools/viewer/dimensions.py`). Distances are neutral, with arrows and white
  number labels: only what somebody placed is in colour, or a distance looks
  like one more guide. Guide changes are undo steps (the page view
  shares its page-edit stack, Layout has one per document). The toolbar arrows
  call `PageViewerPanel.history()`, which must match what Ctrl+Z does in the
  view on screen. They are grey until usable, so anything that changes a
  history or swaps the view emits `AppState.history_changed`.
- Scale/Crop has no mouse drawing and no crop undo stack. Its first section
  is the outer base sheet and is labelled **Blattgröße / Sheet size** (the PDF
  MediaBox): it holds the standard/custom size, synced percentage/readout and
  signed Ränder (+ extends the paper, − cuts; `_margins_mm()` turns them
  into the geometry's cut-off margins); editing Ränder drops the
  format preset. The second section is labelled **BleedBox** and carries the
  former CropBox controls: "Unverändert" (default, no scaling), "Wie
  Blattgröße" (use the sheet as the BleedBox area) and the fixed/custom size
  selector, plus content scaling modes (proportional fit, scale-and-crop,
  scale-and-stretch) applied when a target is active. It is centred inside
  the sheet and can never exceed it. Width/height fields show the chosen
  BleedBox dimensions, stay in sync with the fixed/custom format selector, and
  scale content into the resulting box. Editing either field selects the custom
  format; an edit started from Unverändert keeps the source BleedBox as its
  resize reference. The absolute override rides on `PressBoxes.bleed_size`,
  so preview, N-Up preparation and the written box share one geometry. The
  preview paints the BleedBox outline by default; a TrimBox equal to it is
  not painted over it in green. It writes `/BleedBox`; the output page's
  MediaBox and CropBox stay at the chosen sheet size (never shrink CropBox to
  the BleedBox, or the resulting page looks wrong in viewers). The old
  separate BleedBox artwork/inset section is gone; TrimBox sits inside the
  new BleedBox. Write TrimBox even when it coincides with the BleedBox, since
  the PDF default for TrimBox is CropBox. Default trim is 3 mm inside BleedBox
  on every edge; applying just that default preserves the source coordinates
  and editable forms. Actual layout edits, including sheet-only changes, bake
  printable appearances on the processed pages before moving the artwork.
  Preview and export share box, placement and cut-mark geometry. Corner ticks
  align with TrimBox and begin outside BleedBox;
  `PressBoxes.layout(..., outer_sheet=...)` lets them use the slug between
  BleedBox and the outer MediaBox sheet. Preflight measures declared bleed
  from BleedBox, excluding the slug used for marks. Mark activation is separate
  from the pattern dropdown in TrimBox. The paired cutting guides and the
  continuous hand-cut outline sit in the waste strip, which may include bleed.
  With BleedBox set to Unchanged, use the source's declared bleed or visible
  page fallback. Added stock stays outside the bleed so it makes room for marks.
  Document box overlays are screen-only. TrimBox has always-visible width/height
  fields synchronized with its format selector. The default mode derives those
  fields from the 3 mm inset geometry; editing either field selects Custom and
  centres the absolute size inside BleedBox. There are no per-edge TrimBox
  editors and no add-bleed-to-finished-size option.
- "Gespiegelter Beschnitt" is its own always-visible field (default 0), not a
  BleedBox format: `PressBoxes.mirror`, with geometry in `mirrored()`. It adds
  that much outside whatever BleedBox the other controls describe. That box
  keeps its meaning, stays in the width/height fields and is the default
  finished size; the section header shows the total. Do not count a declared
  TrimBox as bleed already present: a file with trim 3 mm inside then got
  nothing. With the sheet on "Wie Vorlage" the sheet grows only where the added
  bleed needs it, plus 5 mm for cut marks. "Wie Blattgröße" on a fixed sheet
  keeps the total inside the sheet.
  Slug marks outside the declared BleedBox are never repeated. Page preview,
  N-Up preview and both exports draw `artwork_passes()`; do not add a second
  list. Reflections stay vector. qpdf reads a page form's content lazily: copy
  it before the page draws that form, or the form contains itself and PDFium
  hangs.
- Impossible Layout settings never blank the preview. The geometry calls
  `refuse(problems, message, box, limit)` instead of raising by hand: export
  passes no list and gets the `ValueError`; the preview passes one, goes on
  drawing and marks the parts of `box` outside `limit` in red. A new rule goes
  through `refuse()` so both apply it. The reason stands above the run button,
  which `_can_run()` keeps off; `PreviewPane.begin_sheet(overhang=…)` makes
  room beside the sheet without moving the rulers' zero.
- Size fields show whole millimetres. A box that exceeds the one around it by
  no more than that rounding (`ROUNDING_PT`) is clamped to it, not refused: a
  595 x 842 pt page reads 210 x 297 mm and has to accept a 210 x 297 trim.
  A TrimBox within that rounding of the BleedBox or mirrored edge is that edge.
- `SinglePageView` shows a page: rendering, zoom, scrolling and the undo stack.
  `PageEditing` (`single.editing`) owns the state of the pen mode and its child
  process, and hands a changed page back through `put_changed_page()`. Keep
  editing state out of the view and drawing out of the editor.
- Page text is edited in place (`tools/viewer/text_frame.py`), never in a box
  over the page. Opening a field asks the child process for a "lift": the page
  without that text, the fonts, and the field alone as a PDF and a picture.
  The view shows the lifted page and `TextFrame` draws the text in the same
  place. Line breaks, baseline and wrap width come from the lift, so what is
  typed is laid out as `_replacement_art` will write it.
- The editor follows Acrobat's Edit PDF mode. Resizing a text field, by a
  corner too, changes the frame and lets the text wrap: never the font size.
  It was scaled once, and the size in the panel was no longer true. Several
  elements are scaled together, text among them only by the corners
  (`FieldGroup.texts`) and not past the edge of the page, and `_scaled_style` keeps the stored font size true.
  Shift keeps a drag straight.
- Letters beyond the edge of the page are not found again, and the next change
  loses them. Turning moves text back onto the page and is refused if it does
  not fit (`_bring_text_back`, `TextFrame._has_room`).
- A replacement image goes into the place of the old one, but which side is up
  comes from the frame: a scan often lies sideways on a page that is turned.
- A field that Folio wrote carries `/FolioStyle`: alignment, spacing, lists,
  column width and the text as it was typed, none of which a PDF records. It is
  trusted only while the letters on the page are still the same
  (`_restore_style`). For other text the alignment is guessed from its lines.
- The id of a changed object ends in its frame: the matrix that puts the unit
  square there (`_with_frame`). It keeps a turned object's box on the object
  and lets it snap back to upright. Every step that writes an object has to
  pass it on.
- MuPDF's Story knows no letter spacing or letter width. A text that has them is
  set without wrapping, then `_wrapped` breaks its lines and `_spread` places
  every glyph anew, with its underlines. Text without them must not take that
  path: it relies on glyphs and characters being one to one.
- What is moved, turned, flipped or resized goes to the child as one matrix
  per element in points of the displayed page (`place["matrices"]`). Text that
  is typeset anew takes `shift`, `turn` and `width` instead.
- Moving, cutting and pasting a field takes its glyphs along unchanged
  (`_isolate`). Only a change of text, style or width is typeset again. Every
  field written gets a form XObject of its own, marked `/FolioField`: that is
  what keeps a copy lying on other text a separate field. Find fields with
  `_scan`, not with `_regions` alone.
- Images and drawings are found and moved in the page's own instruction list
  (`tools/pdf_objects.py`, pikepdf only). They stay where they are in that list,
  so their stacking order holds: the graphics state is rebuilt around them. Do
  not move them by drawing a copy on top. What was moved is marked
  `/FolioObject` and stays one element. A pattern lies on the page, not on what
  it fills, so its matrix has to be changed as well.
- In the viewer, objects follow the text fields in `PageEditing.regions` and are
  told apart by `region.get("object")`.
- Several fields, or any object, are a `FieldGroup` (`tools/viewer/text_group.py`), painted by the
  canvas. One child process handles all of them (`region` is a list): one undo
  step, one page file. The field numbers are new after every change, so go on
  with `PageEditing._written`, never with the old ones.
- Text is taken off a page in areas as large as possible (`_keep_text`). MuPDF
  compares every glyph with every area: with one area per letter, moving a field
  on a full page took 20 seconds.
- A text change waits for nobody to press a button: a click elsewhere, a page
  turn, Ctrl+S or leaving the mode applies it first. Such a path calls
  `single.editing.finish(then)` and returns if it is True. Escape discards.
  `keep_picture()` and `PageEditing._linger()` hold the old picture until the new page is
  drawn. Without them the text blinks at every step.
- "Rand abschneiden" is the crop icon of the viewer (hidden in shared
  `PreviewPane`s). Its column (`cut_column.py`) takes the place of the tool list, as
  the pen's does; `cutting.py` decides, `cut_frame.py` draws the frame on the canvas
  and takes the mouse. Frames belong to a page (uid) and are kept in fractions of it
  before the page manager's turn, so moving or turning the page does not matter.
  They survive page turns, Escape and tab changes; only "Abschneiden", "Abbrechen"
  and loading drop them. They have undo steps of their own, used first while the
  tool is open.
- Cutting and "Zuschnitt aufheben" write one-page temp PDFs with another CropBox
  (`pagebox.crop_page_file`, `uncrop_page_file`) and point `model.foreign_src` at
  them, so rendering, saving and printing all see the cut page: one `QUndoCommand`
  on the viewer's stack for all pages. Such a command is `reframed`: it drops the
  frames of its pages, which lay on another part of the sheet.
- The white edge is found in `tools/render/white_edge.py`. A clean page and a scan are
  judged differently: on a clean one a hairline counts, on a scan dust and the shadow
  along the edge do not. The limits there are guesses tested on made-up scans.
- Paper sizes come from `tools/paper.py`. No local size table.
- N-Up is an optional second stage of Scale/Crop with its own paper format,
  margins, gutters, placement and 100% option. Its header toggles the stage
  directly and stays independent of the three page preparation headers.
  The three page preparation
  sections always describe a single input piece, and N-Up can bypass them.
  Compose preparation and placement geometry for vector export and the
  Sheet preview. Page and Sheet share the navigation controls. Read metadata
  in an owned job and reuse the visible PageModel sources and screen caches.
- N-Up piece marks align with placed trim. Both N-Up mark options use
  the TrimBox pattern, independently of its activation checkbox.
  The full visible page is the fallback if the source declares no boxes.
  The whole-sheet option marks the grid's perimeter in the stock margins.
  Blank slots have no piece marks. Corner ticks shorten in narrow gutters.
  Marks stay clear of neighbouring artwork and remain inside the physical sheet.
- N-Up's single-sided cut-and-stack source mode puts consecutive page runs
  into slot piles in reading order (left to right, then top to bottom).
  Double-sided mode emits front/back sheet sides, pairs consecutive source
  pages on each physical piece, and mirrors back-side slots within each row
  for long-edge duplex on portrait stock. Preview and export share
  `_nup_sheet_pages`, including the grid column count; retain blank padding so
  uneven jobs stack in order. A one-page job places that page only once in
  sequential and cut-and-stack modes, leaving unused slots blank (with a blank
  back in double-sided mode); repeat mode intentionally fills every slot.
- The booklet sidebar preview walks `_booklet_sides` front/back faces, including
  padding, using `PreviewPane` for navigation and zoom. Resolve PageModel
  sources directly and reuse the shared screen caches; never flatten or
  rasterise an imposed PDF for this screen preview. Read page-tree dimensions
  in an owned job so complex page content cannot delay placeholder geometry.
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

### Windows
- Ask `tools.system.WINDOWS`; in printing code `printers.WINDOWS`, which tests
  can switch. `tests/support.py` switches it off, so the CUPS tests also run on
  a Windows computer. `tests/test_printing_windows.py` switches it on, with a
  simulated driver, and runs on Linux.
- Windows takes no PDF. `gdi_output` draws each page on the printer with
  pdfium's `FPDF_RenderPage`; the placing is `spool._place_on_sheet`, shared
  with Linux. The interface knows RGB only: CMYK is converted on the way.
- It cannot draw transparency: half-transparent red came out solid and dark.
  Pages that use it go out as an image. A mere page `/Group` does not count
  (`transparent_pages(groups=False)`), or nearly every page would be one.
- The driver's settings are the DEVMODE, bytes with a private part Folio cannot
  read (stapling, paper type). Change it with `winspool.changed()` only, which
  keeps that part. "Eigenschaften" opens the driver's window; its answer holds
  for the open dialog and that printer. Folio's own controls are applied on top,
  and what is changed in the window is shown in them.
- Paper size and tray are set in the driver's window only, as in every Windows
  program. The dialog says which sheet that is (`SheetOptions.driver_sheet`) and
  offers neither. Print to PDF has no driver and keeps the paper list. Nothing a
  printer was last used with brings a paper or tray back there.
- A driver that does not know a paper size keeps its own without a word.
  `job_settings` compares and refuses.
- The sheet stays upright in the driver; landscape is turned in the page.
- `begin_handoff` comes before `StartDoc`: Windows prints while the job is still
  being drawn, so it cannot be cancelled safely after that.
- `packaging/windows/build.py` makes the installer. It installs the source with
  its own Python, not a packed .exe: helpers run as `sys.executable -m tools.…`.
  It brings every program Folio calls, so that nothing has to be installed
  besides. A new one goes into `build.py` and `system._shipped_programs()`; a
  Python program such as ocrmypdf runs through `system.shipped_package_command()`.
  Of LibreOffice only what the interface needs is left out. Its fonts and
  hyphenation stay: they decide where lines break. ECI's colour profiles stay out,
  their licence forbids passing them on.
- Ending a program on Windows leaves its children running, and LibreOffice works
  in one. `jobs._stop_process` ends them first (`system.stop_children()`).
  A new package goes into `packaging/windows/requirements.txt` and
  `THIRD-PARTY.txt`, a new Qt module into `QT_MODULES`/`QT_LIBRARIES`.

## Print dialog

- While a job is sent, only the progress popup is on screen. The print window is
  hidden (`_stepped_aside`) and comes back with its settings if the job is stopped
  or fails; then Abbrechen has the focus, so that Enter does not send it twice.
  `PrintDialog.exec()` runs a loop of its own, because Qt's returns when a dialog
  is hidden and the caller would delete it under the running job.
- The print progress popup tracks preparation and handoff. Page events carry
  document page numbers (or output sheet numbers for imposed layouts).
  Ghostscript and pdfium do not supply a within-page percentage; the text says
  which page they are at while the bar stands still. Queue acceptance completes
  the popup; it cannot report physical printer progress. Cancellation and
  handoff are atomic: cancel before handoff prevents `lp` and destination
  publication; after handoff the UI refuses to claim cancellation. An
  unconfirmed `lp` handoff never retries automatically through Qt.

`docs/print-dialog-concept.html` is the original arrangement (preview left,
settings right, text tabs for Größe / Poster / Mehrere / Broschüre, no Page
Setup, no odd/even subset, copy order as `1,2,3,1,2,3` vs `1,1,2,2,3,3`).
The live dialog has moved on purpose. Do not revert these to match the HTML:

- No hover tips. Nothing in `dialog.py` or `panes.py` calls `setToolTip`.
- Als Bitmap stands beside Farbe on both systems. The one difference in layout on
  Windows is Eigenschaften… and the line for the sheet.
- No Farbraum dropdown. Kommentare & Formulare sits in the sheet-options
  footer. Graustufen on a real printer is a CUPS option; the spooled file
  keeps its colour so the job can be re-routed. Print to PDF is the
  exception: gray is baked into the file, because the file is the output.
- **Feste Größe** percent is not in `prefs.REMEMBERED`. `PrintDialog.done`
  sets it back to 100. Do not restore it from saved settings.
- **In PDF drucken** (`PDF_PRINTER` in `printers.py`) is not a queue. It is
  always in the printer list. Drucken asks for a path; `build_print_pdf`
  writes the vector job and `write_raster_pdf` writes it when Als Bitmap is
  on. Copies, duplex and the tray are disabled for that target. Fit, Shrink
  and the percentage are applied in the file. Automatic chooses sheet axes
  for each displayed page. Imposed Poster compares both stock orientations
  per source page and keeps the one needing fewer tiles (portrait on a tie),
  in PDF and physical jobs alike; imposed N-Up uses one canonical portrait
  geometry for the whole job. Page reversal never chooses the stock geometry.
- `handling.size_orientation` shares Size-mode geometry across preview,
  vector output and Qt raster output. Preserve CropBox and model rotation.
  Physical Automatic turns content to fit portrait stock axes. Automatic
  Fit/Shrink on the vector path can still use the driver's imageable area.
  For explicit orientation on known stock, lay out the entire sheet in the
  app and rotate the landscape layout into portrait feed coordinates.
  Some filters turn mismatched page shapes during Fit even with auto-rotation
  disabled. Send these prepared sheets at 100%, with no further rotation.
  Prepared pages and named media share feed axes. Leave CUPS
  `orientation-requested` unset because a queue can apply it as another
  rotation (observed on the C70). Keep `pdfAutoRotate=false` and
  `landscape=false`.
  Apply all fixed percentages before Ghostscript so it cannot clip first.
  Unknown paper keeps displayed page axes and sends no guessed media or
  orientation to CUPS. Fit and Shrink still apply there: CUPS does them, or
  the Qt path once the device's own sheet is known. The Qt fallback leaves the device's paper size alone
  and sets the first page orientation before `QPainter.begin`.
- Custom stock dimensions may be entered landscape-first. Normalize their
  axes before applying Automatic/Portrait/Landscape in vector and Qt paths.
  Bitmap Print to PDF uses the selected sheet dimensions and centres the
  existing raster on that PDF page; the raster's own size is not the paper.
- The window must fit the screen **including the title bar**. A frame inset
  of 0 means the window manager has not answered yet, not that there is no
  title bar. `_fit_on_screen` reserves one and runs a second pass.
- The action bar is outside the scroll area and tall enough for the button's
  `sizeHint` plus its margins. A shorter bar lets Drucken paint past the
  window.
- `QScrollArea` with `widgetResizable` shrinks its child to the viewport
  whenever the viewport is taller than the child's *minimum*. The last row
  is then clipped and no scrollbar appears. `_content_height` raises the
  settings pane's minimum to its size hint so a short screen scrolls instead.
- Preview width steps down on a narrow window (316 / 260 / 210). Combos use
  `AdjustToMinimumContentsLengthWithIcon` so the longest printer name does
  not force the dialog off the screen. The page-range field may shrink; it
  is not fixed at 148 px.
- The preview is a composite pixmap. Do not rasterize the imposed poster /
  n-up / booklet PDF inside the preview worker. That double render, in the
  same process as the printing tests, trips the heap fault. The spooler
  prints the real PDF from `handling.py`.
- `handling.preview_sheets` shares output geometry and page order with the
  preview. Render each visible source separately, preserving aspect ratio;
  never repeat the first page in every slot. Print-preview rasters are kept
  only for the visible sheet (at most 16 sources). Booklet navigation walks
  front and back faces, including padding and the selected sheet range.
- Apply Comments & Forms before imposition, then pass `DOCUMENT` downstream.
  Applying "form fields only" again to an imposed sheet erases its content.
- Bake selected stamp and markup appearances into the temporary job before
  any layout transform. Annotations left in /Annots keep their old coordinates
  and can be dropped by the queue. Report a preparation error if a selected
  mark cannot be baked, before any file is published or job is spooled.
- Booklet always fits pages into their half-sheet. Its automatic-rotation
  checkbox controls a quarter turn, not whether fitting is enabled.
- Booklet reuses `tools/panels/impose.py` (`_booklet_sides`, `_build_impose`).
  Do not reimplement saddle-stitch. Do not silently tick duplex.
- N-up reuses `_build_nup`. `border` defaults to false so the sidebar tool
  does not grow hairlines the operator did not ask for; the dialog passes
  its own checkbox.
- Multiple's Auto-rotate compares the standard and transposed grids on
  the chosen stock and uses one grid for the job. Turn each source page
  when this improves its fit in the chosen slot. Preview and output share
  the grid and the preview reports the result for the visible sheet.
- Poster preview navigation follows source pages. Draw each full page with
  its sheet grid and overlap, and report the current page's sheet count.
  Center artwork in the assembled sheets in both the preview and output,
  measuring the full extent with overlap before calculating the inset.
- Poster tile counts must cover the full scaled source image. The first tile
  covers a full sheet; later tiles add sheet minus overlap, so overlap can
  add rows/columns (200% A4 on A4 is 2×2 without overlap, 3×3 with a small
  overlap). Preview and output share `poster_grid` / `poster_steps`. Apply
  `FIT_EPS_PT` in points, not to a dimensionless ratio that could hide real
  edge content. Cut marks point inward; the shared crop-mark helper draws
  outward and falls off the sheet.
- Imposed jobs are spooled at scale index fixed and 100 %, because the page
  is already the sheet. Physical Poster is the exception: each tile is fitted
  once to the printer's printable area so edge content is not clipped. Print
  to PDF has no hardware margin and stays fixed. Booklet forces the
  orientation the sheet actually has.
- The spool's Ghostscript rewrite emits PDF 1.7 (`_GS_COMPAT` in `spool.py`).
  The Xerox queues pass the file through RAW and the printer's own reader draws
  it; that reader blanks the 1.5 rewrite of a document while 1.7 and the source
  print in full. Do not lower it without testing on the press.
- Collate is the `collate` property (bool), not a checkbox. `orient_idx` is
  0 auto, 1 portrait, 2 landscape.
- An explicit printer switch reloads CUPS defaults for the selected queue.
  Leave paper, tray and colour on printer-default entries. Duplex resets
  with them: the job in flight belongs to the printer being left, so the
  target starts from the queue's duplex setting — one-sided when the queue
  reports none. IPP `sides-default` outranks the starred driver option from
  `lpoptions -l`; conflicting IPP defaults resolve to one-sided. Show a
  loading message in place of the duplex controls while
  the switch waits for CUPS, so a provisional one-sided value cannot look like
  the effective setting. The remembered job is restored by an *open*, not by a
  switch. There, and for the job being spooled, what the operator last used
  on that printer (remembered, or stored the moment the box is touched)
  outranks the reported duplex setting. The initial dialog open still
  restores the last successful job and otherwise starts one-sided.
- Enter prints (`_make_enter_print`). The preview's page arrows are
  `QPushButton`s and would otherwise become the dialog's default button.
  A focused Abbrechen still cancels.
- The controls belong to `panes.py`; `PrintDialog._build_settings` gives them
  their names on the dialog.
- Tests reach into the dialog by attribute name (`scale_fit`, `printer_combo`,
  `paper_combo`, `handling`, …). Grep `tests/` before renaming one.
- Form fields: `prepare_print_pdf` in `content.py`. Ghostscript ignores
  `/NeedAppearances`, and a naive page subset drops `/AcroForm`. Both used
  to print empty boxes.

**N-Up Layout** lives in **Zuschneiden / Skalieren**, and **Broschüre** is the
other side of Layout. The dialog's imposition is print-time
only.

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
- `tests/support.py` sets `FOLIO_LOG_DIR` to a temp dir before importing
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
docs/                    how-folio-works, print-dialog concept, i18n notes
.github/workflows/       the automatic test run
```
