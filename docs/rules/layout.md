# Layout: crop/scale, N-Up, booklet

Part of the rules in `AGENTS.md`, which apply as well. Paths are from the repository root. The sheets also follow the guides,
scroll track and keys in `window-and-viewer.md`.

- Layout has three tools and none is in the tool list: Zuschneiden / Skalieren for the
  single page, N-Up and Broschüre for the printed sheet. `LayoutTree`
  (`tools/controls.py`, set with `BasePanel.use_side_switch()`) stands at the top of all
  three in the same place. It opens the others and shows which takes over from which,
  as the user chose on 2026-12-30. Layout opens on the side that was used last. A sheet
  too small for the pages is still drawn; the reason stands above the button, which is off.
- What is set in Scale/Crop carries over to N-Up and Broschüre at once, without Ausführen
  (`page_preparation()`, `page_marks()`, handed on by `use_page_tool()`). They take nothing
  from each other. Never give a sheet tool Beschnitt, Endformat, marks or distances of its
  own: two places for one size confused the user, and space between the pages is paper added
  in Scale/Crop. The page they take has no extra room for marks, since those stand on the
  sheet. A problem of the page names Scale/Crop in its message (`prepared_page()`). Reset
  resets its own tool only.
- Those sheets zoom like the page view: the anchor, scroll, limits and screen
  DPI rules live once, in `tools/viewer/viewport.py`. A sheet renderer asks
  `PreviewPane.begin_sheet()` which part to allocate (past `MAX_RENDER_PX`
  only the visible window) and places source pages with `draw_page()`, which
  re-renders the visible part at the exact size when the cached image is too
  coarse. Do not allocate a whole zoomed sheet or cap its pages at the cache's
  resolution.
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
  so the preview, both sheet tools and the written box share one geometry. The
  preview paints the BleedBox outline by default; a TrimBox equal to it is
  not painted over it in green. It writes `/BleedBox`; the output page's
  MediaBox and CropBox stay at the chosen sheet size (never shrink CropBox to
  the BleedBox, or the resulting page looks wrong in viewers). The old
  separate BleedBox artwork/inset section is gone; TrimBox sits inside the
  new BleedBox. Write TrimBox even when it coincides with the BleedBox, since
  the PDF default for TrimBox is CropBox. The default is "Abstände zur
  BleedBox", 3 mm inside it on every edge, as the user asked on 2026-12-30; it does
  not count as adjusted (`PagePreparation.adjusted`). "Wie in der Datei"
  (`PressBoxes.trim_declared`): the file's TrimBox, moved with the artwork, or the
  whole BleedBox if it states none. "Abstände zur BleedBox" is 3 mm inside BleedBox
  on every edge; applying just that preserves the source coordinates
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
- Papierformat, the drawing of a sheet and its problems live once, in
  `_sheet_settings.py`, for all three tools; Beschnitt and Endformat in
  `_box_settings.py`, for Scale/Crop. In the booklet Papierformat starts in Querformat
  (`SHEET_LANDSCAPE`), as the user asked on 2026-12-29.
- The pages of a booklet meet at the fold with their TrimBox (`_booklet.Spread`), also a
  page that is narrower than the others. There is no bleed at the fold, mirrored or not;
  what lies around the TrimBox counts on the three outer sides, equally wide on all sheets,
  so that the fold stays in the middle. `BookletSheet.place()` lays the paper around it, for
  preview and export. Bleed that the paper cuts off is a warning, a cut TrimBox a refusal.
- Creep is the paper thickness alone, 0 is off. It draws the content in to the fold, never
  the boxes: stretched narrower (preset), shrunk, or moved and cut at the fold
  (`Binding.creep_fit`, `Spread.pulled()`). Mirrored bleed is reflected that much further
  out (`Spread.passes()`), or bare paper shows inside the cut. Cut marks go on
  the outside of the cover only (the first side), as the user asked on 2026-12-29: the
  folded stack is cut as one. Fold marks are on every side.
- "Gespiegelter Beschnitt" is its own always-visible field (default 0), not a
  BleedBox format: `PressBoxes.mirror`, with geometry in `mirrored()`. It adds
  that much outside whatever BleedBox the other controls describe. That box
  keeps its meaning, stays in the width/height fields and is the default
  finished size; the section header shows the total. Do not count a declared
  TrimBox as bleed already present: a file with trim 3 mm inside then got
  nothing. With the sheet on "Wie Vorlage" the sheet grows only where the added
  bleed needs it, plus 5 mm for cut marks. "Wie Blattgröße" on a fixed sheet
  keeps the total inside the sheet.
  Slug marks outside the declared BleedBox are never repeated. Every
  preview and export draws `artwork_passes()`; do not add a second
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
- N-Up (`nup_sheet.py` the panel, `nup.py` the geometry and the file) lays the prepared
  pages edge to edge at 100 %, the grid in the middle of the sheet. The largest page of the
  job decides the cells, so the preview measures all of them, in one owned job. "So viele wie
  möglich" and "Seiten ans Raster anpassen" need a chosen sheet; the first is resolved by
  `NUpSettings.filled()`, in the preview and again in the export, the second states its
  percentage in red. Mindestrand counts on a chosen sheet only.
- N-Up marks align with the placed trim of every piece and use the pattern of Endformat.
  There are none around the whole grid. The full visible page is the
  fallback if the source declares no boxes. Blank slots have no marks. Corner ticks shorten
  where the paper between two pieces is narrow. Marks stay clear of neighbouring artwork and
  inside the physical sheet; if there is no room for any, the tool says so and still runs.
- Never put a `cm` in front of a page's content without moving its patterns too:
  gradients and tiles are placed on the page, not by the `cm`
  (`pagebox.apply_visible_transform()` does both). Links and empty fields stay on
  the page and follow it (`_move_annotations()`); only what would leave a mark on
  paper and has no appearance is refused (`_draws_something()`).
- The back of a double-sided sheet has its left and right margins swapped
  (`NUpLayout.back()`, `BookletSheet.place()`), or unequal margins put it beside its front.
- Marks are pure black ink (`0 0 0 1 K`), never RGB black, which a printer may
  count as a colour page. N-Up and booklets keep the output intent (`carry_colour()`).
- N-Up's cut-and-stack source mode puts consecutive page runs
  into slot piles in reading order (left to right, then top to bottom).
  Double-sided is an option of every order (`DUPLEX`): it emits front/back sheet
  sides, pairs consecutive source pages on each physical piece, and mirrors back-side
  slots within each row. The sheet is turned over like the page of a book, which is
  the long edge of a portrait sheet and the short edge of a landscape one;
  `flip_edge()` says so and there is no setting for it. Pieces on their side are
  turned by 90 degrees on the front and 270 on the back. Preview and export share
  `_nup_sheet_pages`, including the grid column count; retain blank padding so
  uneven jobs stack in order. A one-page job places that page only once in
  sequential and cut-and-stack modes, leaving unused slots blank (with a blank
  back in double-sided mode); repeat mode intentionally fills every slot.
- The booklet preview walks `_booklet_sides` front/back faces, including
  padding, using `PreviewPane` for navigation and zoom. Resolve PageModel
  sources directly and reuse the shared screen caches; never flatten or
  rasterise an imposed PDF for this screen preview. Read page-tree dimensions
  in an owned job so complex page content cannot delay placeholder geometry.
