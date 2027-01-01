# Window, views and viewer

Part of the rules in `AGENTS.md`, which apply as well. Paths are from the repository root.

- The document tabs lie in the title row (`TitleBar.set_documents`) and the toolbar
  below spans the window. Free space in the title row moves the window; a tab
  does not. The toolbar switches between Preview, Manage Pages and Layout. Crop/Scale and its
  output-sheet rulers live in Layout. A tool switch swaps
  the workspace below them without moving the document tabs or their pages.
  The tab strip shows a pointer preview and insertion marker for page and
  file card drops. Commit the new tab at the advertised slot, and only remove
  pages from the source once the destination PDF tab has opened.
  Holding Ctrl at drop time copies pages and leaves the source model intact.
- The page manager's options column lives inside its document tab. Keep the tabs
  attached when changing views. The grid materializes only viewport cards
  and shares one action strip among them. Rotate and drag edits use the
  manager's undo history. Inserted blank pages use a one-page source so
  adding a blank does not rebuild the document or invalidate existing rasters.
  Orientation selection reads displayed page geometry in an owned job.
- The window is frameless. It is moved with `startSystemMove()` from the title row
  and resized by the grips of `tools/shell/resize_grips.py`: on Wayland a program
  cannot place or size itself from the mouse.
- Ctrl+C in the terminal closes the window like Ctrl+Q
  (`tools/shell/interrupt.py`); a second one ends Trimwerk at once.
- `MainWindow` clamps its minimum size to the screen, restores its geometry, and
  names the document in front in its title. Closing while `running_work()` or a
  tool job is under way asks first.
- `PageViewerPanel._open()` returns `None` if the document is not ready.
  `open_file()` must handle that case. Use `WaitingTab` (`tools/viewer/waiting.py`)
  for a missing, locked, damaged or converting file. Follow [error messages](error-messages.md)
  for recovery actions. Replace the tab in place when ready. If the operator
  has switched tabs, keep the current tab in front.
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
- Files dropped from the file manager arrive at `PageViewerPanel._take_files`.
  A view that accepts drags of its own must ignore foreign ones, or they never
  get there.
- Graustufen is the second side of "Seiten verwalten" and not in the tool list.
  `PagesSwitch` stands at the same place on both sides, so both columns are 296
  wide. The panel stays one per window; the page manager is one per tab.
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
- The columns of "Seiten verwalten" and "Dateien öffnen" are one class,
  `OptionsColumn` (`tools/viewer/options_column.py`): head, scrolling options, foot.
  Both grids draw their cards with `paint_card()`; a file card has a second line
  with its kind and pages. Pages are counted in a job, never on a click.
- While files are converted, "Dateien öffnen" is locked and its message line has
  Stop. Follow the [retry rules](background-work.md) for separate conversion
  folders. A stopped merge may still be writing.
- When closing a tab, follow [background work](background-work.md) for pending
  redraws, resource leases and cancellation. Follow [saving and recovery](saving-and-export.md)
  for single and batch close decisions.
- Keep every picked file in batch order, even a missing or unsupported one.
  Mark problem cards and stop merging or opening separately on input errors.
  Select all affected entries and offer undoable list removal. Never delete
  source files or proceed with a partial batch automatically.
- A button that opens a list is `MenuButton`, not `setMenu()`: with a styled
  arrow Qt forgets the padding of the label.
- The press check returns a `Report` of `Finding`s (`tools/panels/_report.py`),
  each a problem, a note or passed, with its page numbers. Coloured pages, live
  transparency under X-4 and a missing bleed are notes: nothing is wrong. The
  column shows pages by their place in the page manager, not by number, and says
  so when the document was changed after the check.
- `GreyGrid` (`tools/panels/_grey_grid.py`) paints its cards itself. The frame
  says what a page becomes: neutral is grey, petrol is colour, thin was found by
  Trimwerk, thick was set by hand, dashed needs no ink but black in the file already
  (grey, or black ink alone: `prints_black_only()`). Shift takes
  the first and the last page of a range. A page moved with one of the two
  fields gets a mark by hand only where it differs from what Trimwerk found.
- Ghostscript alone does not make a page grey: it turns K 100 % into 87.5 % grey and
  keeps spot plates. Every conversion to grey runs `blacken()` before it and
  `flatten_spots()` after it (`tools/pure_black.py`), Print to PDF as well. Only text
  is pulled up to full black, from 85 %; a box or an image keeps its shade. Black
  that faded and colour that stayed do not show when pictures are compared, so
  `flatten_spots()` reads them from the file and the tool names the pages. An image
  that mixes black with other inks still goes through the profiles.
- The greyscale tool keeps the document and replaces only the drawing of a page
  (`tools/panels/_grey_pages.py`). Do not put the output together from single pages:
  that loses form fields and the print profile. Ghostscript gets the bare sheet
  (`lay_bare()`), because it loses parts of a page that is turned and cropped. Links,
  comments and fields stay on the page and are turned grey by `grey_marks()`. PDF/X and
  PDF/A are no longer claimed afterwards, and the tool says so, but the profile stays.
- A transparent group in a grey page has no colour space of its own, or it is mixed in
  all four inks; only a soft mask keeps it (`mix_in_ink()`). Before Ghostscript each
  mask gets greys of its own (`_tell_masks_apart()`), or it leaves some out and parts of
  the page vanish. They cannot be put in afterwards. Tone curves (`/TR`) are applied by Ghostscript and do not stay in the file.
- Follow [the document writing rules](saving-and-export.md) when copying PDF
  layers, including through Ghostscript.
- With a font that is not in the file Ghostscript can write other letters than it reads.
  Pages with such a font are compared as Ghostscript draws them (`garbled()`), and one
  that changed stays in colour. If Ghostscript leaves an unreadable file, every page gets
  a run of its own.
- After changing the conversion run `tests/corpus_grey.py` over the collections named in
  README.md, and give every fault it finds a small test in `tests/test_grey_pages.py`.
- `recolour_text()` in `tools/pure_black.py` changes only the text (or thin lines) of pages
  that stay in colour, without Ghostscript. Black is written as K there, but as grey
  inside a transparency group that mixes in RGB, where K would be split into four
  colours. Text that needs only black ink already is not a change. Light text stays
  light. A pattern or an unreadable colour is left alone and reported.
- For notes on a tool's result, follow [error messages](error-messages.md).
- The caption of a page says why: how much is coloured, that only its text is, that a
  grey page loses colour or that its text gets pale (`GrayscalePanel._caption`). Colour
  is lost where at least 0.02 % of the page is clearly coloured (`_LOST_COLOUR`), which
  the tint of a scan is not; a page made grey by hand is not warned about. Only what is
  inside the trim box is measured. With "Jeden Text in Graustufen" a page of which only
  the text is coloured counts as a grey page.
- The grid shows grey text from a copy of the document (`with_grey_text()`), and
  lighter images by where they are on the page. The copy is made when "Jeden Text in
  Graustufen" is chosen, registered with `tools/source_lifetime.py`, and goes with its
  tab. The scan itself must not write pages anew, except those with hardly any colour
  beside their text (`only_text_may_be_coloured()`): doing it for all took 42 s more
  for a map of 4 pages.
- Every view has a column at its right edge (`tools/viewer/navigation.py`): its
  own tools on top (`add_tool`), page and zoom below. `GridNavigation` serves
  the grids and needs only what `CardGrid` offers. A grid has no percentage and
  no 1:1; it says which pages are in sight and can show all of them.
  Its cards change size only through `CardGrid.set_card_width()`, which keeps the
  pages in sight: the scroll bar counts pixels, not pages.
- There is one icon, `app_icon()` (`docs/logo.svg` is its copy for the web): window, sidebar, `install.sh` and the Windows
  setup all draw it with that. `setDesktopFileName` has to name the shortcut
  `install.sh` writes, or a Linux task bar shows a generic icon.
- Thumbnail-grid shortcuts live in `tools/viewer/shortcuts.py`. All other view
  keys go through `_ViewerKeyFilter` in `tools/viewer/panel.py`, which only picks
  the view on screen; what they do is `command_key()` and `page_key()` of
  `SinglePageView` and `PreviewPane`. A new key goes into both, and into the list
  behind F1 (`tools/shell/shortcut_list.py`). See [keyboard actions](#keyboard-actions) for modifiers, popups and tool focus.
- F5, F6 and F7 press the toolbar buttons Preview, Manage Pages and Layout. Such a
  key or button goes to its view and stays there when used again; it never toggles.
- `MainWindow._switch()` sets the active
  tool preview, so Ctrl+0 / Ctrl+1 act on the visible Crop/Scale sheet
  instead of the hidden viewer. `PreviewPane` in `tools/panels/_shared.py`
  owns fit and physical-size zoom for those sheets. Do not add a conflict.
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
## Tool column and form layout

- The tool list (`TOOLS` in `tools/shell/window.py`) has no group headings; a
  line separates one kind of work from the next. Tools with `NEEDS_DOCUMENT`
  stay visible and disabled while no document is open.
  The status bar shows the filename once. Keep it out of tool columns.
  An open tool replaces the list. The back arrow in its fixed header returns.
  Layout comes from the toolbar and has no back arrow. PDF/X is a format of
  the export tool, not a tool of its own
  (`PdfxOptions` in `tools/panels/pdfx.py`).
- A tool that is only a form is a slim options column beside the single-page
  viewer (`BasePanel._setup`). It does not get its own preview pane.
  Crop/Scale, N-Up and Broschüre show their output sheets, and
  Graustufen its grid. `BasePanel.setup_split_view` supplies the
  common options column and preview frame for those four.
- Title row, switching tools and dropping tabs are in the top bullets of this
  guide. `QGroupBox` treats `&` as a mnemonic (write `&&` to show `&`).
- `PaperFormatSelector` (`tools/panels/_shared.py`) always shows its size
  fields. They are grey and say how large the sheet is (`show_size()`), until
  "Benutzerdefiniert (mm)" is chosen. That brings back the size typed in last,
  so write other values after choosing it. All size lists come from
  `tools/paper.py` (no local size table; unknown print media sizes follow
  [print media](print-dialog.md)).

## Settings window

- All settings are in one window (`tools/shell/settings_window.py`), one page per
  section. Nothing is written before Speichern, own paper sizes included; only an
  ICC profile is installed at once. A new setting goes into `_values()` and
  `_save()`, or the button stays grey when it changes (dirty state compares
  `_values() != _was`).
- Enter (keypad Enter too) in one of the new-paper-size fields (`_paper_name`,
  `_paper_w`, `_paper_h`) commits the spin text with `interpretText()` and clicks
  Add (`_add_paper()` if enabled), consuming the key (`eventFilter` returns True)
  — it must not press Speichern and close the window with the size still in the
  fields. This does not conflict with tool Enter routing ([Keyboard actions](#keyboard-actions)):
  settings is a modal dialog (so tool window shortcuts are inactive there) and
  the row's event filter consumes Enter before any default button sees it.
- Language selection saves the next launch's preference via `set_language`; on
  save the status bar says `Gespeichert. Die Sprache wechselt beim nächsten Start.`.
  Keep the current session and its translation language (`_CURRENT_LANG`) and
  numeric `QLocale` intact; never restart or close the app when a language is
  selected (`QLocale.setDefault` runs only in `load_language()` at startup).

## Keyboard actions

- View key routing goes through `tools/viewer/shortcuts.py` for thumbnail grids
  and `_ViewerKeyFilter` in `tools/viewer/panel.py` for the views on screen (see
  the search-field `ShortcutOverride` note above, which keeps Enter for search
  instead of running the open tool).
- Enter and keypad Enter run the visible tool's primary action, including
  when its shared page preview has focus. `BasePanel` owns these window
  shortcuts (`WindowShortcut` on the panel itself); hidden tools and modal
  dialogs must not trigger them. Respect
  the Run button's disabled state and disable shortcut auto-repeat. The
  ordinary viewer retains Enter page navigation when no tool is active.
- Enter commits an edited spin box value (`interpretText()`) before running;
  otherwise a typed sheet size launched with the previous value still in the
  field. Settings' new-paper row has its own separate Enter rule above
  (adds the row, never saves-and-closes).
- Test Ctrl with `plain_control()`: on Windows AltGr arrives as Ctrl+Alt. An open
  menu or dropdown keeps its keys (`activePopupWidget()`), as a dialog does. Write
  the names of keys with `key_text()`, or the German interface says "Ctrl".
