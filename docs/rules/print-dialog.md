# Print dialog

Part of the rules in `AGENTS.md`, which apply as well. Paths are from the repository root.

- While a job is sent, only the progress popup is on screen. The print window is
  hidden (`_stepped_aside`) and comes back with its settings if the job is stopped
  or fails; then Abbrechen has the focus, so that Enter does not send it twice.
  `PrintDialog.exec()` runs a loop of its own, because Qt's returns when a dialog
  is hidden and the caller would delete it under the running job.
- A failure replaces progress with a separate error window before the
  settings return. Use the shared [error controls](error-messages.md) for
  the explanation and copyable Details. Distinguish preparation failure,
  PDF output failure and unconfirmed printer handoff. For an unconfirmed
  handoff, tell the operator to check the queue before retrying. Keep the
  original dialog size and settings. Use the same error window for
  failed driver properties and PDF destinations that would overwrite a source.
- The print progress popup tracks preparation and handoff. Page events carry
  document page numbers (or output sheet numbers for imposed layouts).
  Ghostscript and pdfium do not supply a within-page percentage; the text says
  which page they are at while the bar stands still. Queue acceptance completes
  the popup; it cannot report physical printer progress. Cancellation and
  handoff are atomic: cancel before handoff prevents `lp` and destination
  publication; after handoff the UI refuses to claim cancellation. An
  unconfirmed handoff must never be retried automatically, including via Qt.
  Follow [background work](background-work.md) for worker ownership and
  [Windows](windows.md) for the point at which the driver can start printing.

## Paper size and orientation

- Do not guess a paper size. Unknown or "leave it to the printer" is `None` /
  empty, and the job sends no `media` option. Guessing A4 is how an SRA3 job
  printed an A4 area. Poster, N-Up and booklet are the exception that needs a
  real sheet: they refuse to print until the operator selects a resolvable
  stock from the paper dropdown (on Windows the sheet is the driver's).
  Queue-only sizes keep their measured dimensions as a `Custom.…` key.
  Never fall back to the source size for imposed output.

## Controls and output paths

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
  exception: gray is baked into the file, because the file is the output, with
  `blacken()` and `flatten_spots()` around Ghostscript (`tools/pure_black.py`).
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
  For unknown stock keep displayed page axes and omit CUPS orientation.
  Fit and Shrink still apply there: CUPS does them, or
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
- Follow [the render rules](background-work.md) for cache separation.
  The preview is a composite pixmap. Do not rasterize the imposed poster /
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
- Preserve hidden layers at every step that creates a PDF. Follow the
  [layer rules](saving-and-export.md) for both PDF libraries.
  `test_hidden_layers_are_not_printed` checks the whole print path.
- Form fields: `prepare_print_pdf` in `content.py`. Ghostscript ignores
  `/NeedAppearances`, and a naive page subset drops `/AcroForm`. Both used
  to print empty boxes.

**N-Up** and **Broschüre** are sides of Layout, beside **Zuschneiden / Skalieren**.
The dialog's imposition is print-time only and takes nothing from them.
