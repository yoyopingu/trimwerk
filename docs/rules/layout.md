# Layout: crop/scale, N-Up, booklet

Part of the rules in `AGENTS.md`, which apply as well. Paths are from the repository root. The sheets also follow the guides,
scroll track and keys in `window-and-viewer.md`.

- Broschüre is the second side of Layout in the same way (`LayoutSwitch`,
  `BasePanel.use_side_switch()`) and not in the tool list either. Layout opens on
  the side that was used last. A sheet too small for the pages is still drawn;
  the reason stands above the button, which is off.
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
  so preview, N-Up preparation and the written box share one geometry. The
  preview paints the BleedBox outline by default; a TrimBox equal to it is
  not painted over it in green. It writes `/BleedBox`; the output page's
  MediaBox and CropBox stay at the chosen sheet size (never shrink CropBox to
  the BleedBox, or the resulting page looks wrong in viewers). The old
  separate BleedBox artwork/inset section is gone; TrimBox sits inside the
  new BleedBox. Write TrimBox even when it coincides with the BleedBox, since
  the PDF default for TrimBox is CropBox. The default is "Wie in der Datei"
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
- These three sections, their handlers, their drawing and their problems live once,
  in `_box_settings.py`, and both Layout tools mix them in. Never give the booklet a
  box control of its own: `test_the_boxes_are_the_ones_of_scale_and_crop`
  compares them. One default differs, as the user asked on 2026-12-29: Papierformat
  and Beschnitt start in Querformat (`SHEET_LANDSCAPE`). In the booklet they apply to the opened sheet
  (`_booklet.Spread`), which is cut after folding. Its export writes the
  opened sheets and hands them to `write_press_boxes(backs=True)`.
- The pages of a booklet meet at the fold with their TrimBox. There is no bleed at
  the fold; on every side the slug is equally wide, so that the fold stays in the
  middle. Creep draws the content in to the fold, never the boxes: stretched
  narrower (preset), shrunk, or moved and cut at the fold (`Binding.creep_fit`,
  `Spread.pulled()`). The mirrored bleed starts at the drawn-in edge of the content
  (`PressBoxes.pulled`), or it repeats bare paper. Cut marks go on the outside of the cover
  only (the first side), as the user asked on 2026-12-29: the folded stack is cut as
  one. Every sheet is still laid out with them, so all have the same size. Fold marks
  are on every side. Fold marks belong to the
  geometry (`PressBoxes.fold_marks`), so preview, export and refusals share them.
- The design template is ahead of the app here. It shows a proposal that waits for the
  user's approval: N-Up as a side of its own in Layout, and the page as Scale/Crop
  leaves it carried over to N-Up and to the booklet, which then have no Beschnitt and
  Endformat. Four ways to show what is taken over from where (`#inhall`); the user
  picks one. Creep is the paper thickness alone, 0 is off. Pages narrower than the
  others lie against the fold there; the app centres them in their half.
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
- N-Up is an optional second stage of Scale/Crop with its own paper format,
  margins, gutters and size in the grid. 100% is the default: the pieces then lie
  together in the middle, exactly the gutters apart (`_packed_margins()`); the
  largest page of the job decides, so the preview measures all of them. Other
  modes state their percentage in red. "So viele wie möglich" is resolved by
  `NUpSettings.filled()`, in the preview and again in the export. Its header toggles the stage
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
- Never put a `cm` in front of a page's content without moving its patterns too:
  gradients and tiles are placed on the page, not by the `cm`
  (`pagebox.apply_visible_transform()` does both). Links and empty fields stay on
  the page and follow it (`_move_annotations()`); only what would leave a mark on
  paper and has no appearance is refused (`_draws_something()`).
- The back of a double-sided sheet has its left and right margins swapped
  (`NUpLayout.back()`), or unequal margins put it beside its front.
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
