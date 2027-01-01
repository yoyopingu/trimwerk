# Saving, exporting and recovery

Part of the rules in [AGENTS.md](../../AGENTS.md). Paths are from the repository root.

## Choose the operation

| Action | Output | State of the open document |
| --- | --- | --- |
| Save (Ctrl+S) | Whole PDF, including edits. Ask for a destination for a temporary document. | Rebase on the saved file. |
| Save As, whole PDF | A PDF at the chosen path | Retarget the tab only after publication succeeds. |
| Save As, selected pages | A separate file in display order | Keep the full document, its path and its unsaved changes. Protect every source from replacement. |
| Non-PDF export or the Export File tool, including its PDF option | A copy | Keep the tab and its edits. |

Finish a pending page edit before saving. If editing defers the action, return
and let its continuation resume it once. See [page editing](page-editing.md).
Capture the selection only when the page manager is visible. A selection left
behind in a hidden grid must never shorten the saved document.

## Read the displayed document

- Use `BasePanel.current_pdf()` or `ensure_view_snapshot()` in `tools/_base.py`
  for a snapshot of the displayed document. Reordering, rotation and insertion
  live in `PageModel` until save. The original path alone loses those edits.
  For a screen preview, resolve each displayed page and its rotation directly
  through the model to reuse the screen caches, as Crop/Scale does.
- Resolve a page through `PageModel.page_source()`, never `foreign_src` or `src`
  alone: a file another tab has saved over is read from a private copy.
- Register a document made for a tab with `temp_ownership.delete_at_exit()`.
  Ctrl+S then asks for a destination instead of saving into it.

## Write the displayed pages

- A page copied in the page manager is a second entry for the *same* source
  page. pypdf's `rotate()` adds to the `/Rotate` it finds, and a reader hands
  out the same page object for both entries, so the turn must go onto the
  writer's copy — `tools.pagebox.add_turned_page()`, which clones the page
  first. Turning the reader's page turned the second copy once more than the
  first, and the document's second page came out 90 degrees further round.
- Write the displayed pages through
  `tools.pagebox.write_view_pages(writer, sources, rotations)`.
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
- Preserve the catalogue's layer visibility when copying pages into a new
  PDF. Use `carry_layers()` (pikepdf) or `pagebox.keep_layers()` (pypdf).
  Otherwise hidden layers print. Ghostscript creates new layers, so
  `tools/pdf_layers.py` numbers them before conversion and reunites them afterward.

## Save and close

- Follow `PdfTab.save_to()` in `tools/viewer/tab.py`. Require every requested page.
  Before replacing a source, run the viewer's existing replacement hook. A
  second tab, the clipboard or an undo step can still refer to the old version.
  Preserve those references in a private copy before replacing their source.
- Invalidate the saved path's render revision after publication. Only a
  successful whole-document save may call `PageViewerPanel._retarget_tab()`.
  Update its model, undo history and title together. Update the global active
  path only when the saved tab is in front.
- If the picker is cancelled or writing fails, keep the edits and the current
  path. Use `_save_failed` for the alternative destination and carry the same
  selection into the retry. See [error messages](error-messages.md).
- Resolve pending drafts individually. For several changed documents,
  `can_close_all()` asks once for the batch. If a picker is cancelled or a
  save fails, stop closing. Earlier successful saves remain in effect.
  Single and batch closes share the remembered save or discard answer. Cancel
  never sets it. An unapplied draft or unsuccessful save still blocks closing.

## Export a copy

- `tools/export.py` owns the Save As format catalog and converters.
  Ctrl+Shift+S offers other formats. Capture pages in display order, their
  source paths and rotations on the GUI thread. Convert in a cancellable
  tab-owned job.
- The Export File tool uses the same catalog and tab-owned export job.
  Its PDF option writes a copy, preserving both MediaBox and CropBox.
- Office export must explicitly choose Writer/Impress/Draw's PDF input filter
  and use an isolated LibreOffice profile (RTF uses flowing HTML instead).
  EPUB uses Cairo SVG pages in an EPUB 3 fixed-layout package; Writer's EPUB
  exporter cannot handle PDF-imported drawing objects. Never infer PDF export
  support from the list of Office files the app can open. Missing binaries get
  a named error.
- Resolve the final suffix and expand `tools.export.output_paths()` before
  checking for collisions. A picker confirmation covers only the path it
  actually showed. Check corrected suffixes, dangling symlinks, numbered
  outputs and aliases of protected inputs. Reject stale page indices and
  duplicate destinations before publishing anything.
- Keep the captured inputs alive until the worker has finished with them.
  Follow [background work and cancellation](background-work.md) for leases,
  cleanup and callbacks.

## Publish and recover

- A file staged with `mkstemp` is published with `tools.publish.publish_staged`,
  never a bare `os.replace`: the staging mode is 0600, and a document saved
  that way locks colleagues out of the shared folder.
- Replace a finished file with `tools.publish.replace_file`, never a bare
  `os.replace`: Windows refuses while the viewer has the old one open. Before
  deleting a temporary PDF call `let_go()`, for the same reason.
- Confirm replacement of numbered page files. Multipage TIFF is a single file;
  SVG/EPS and other images use one numbered file per page.
- Stage beside the destination, close writers and validate the expected
  outputs before replacing anything. A failed in-place save must leave the
  previous file usable. Remove only the staging files this operation owns.
- Follow `tools.export._publish()` for a set of outputs. Back up existing
  targets outside the staging directory before the first replacement.
  Check cancellation during backup, between replacements and after the last
  one. On interruption, undo published changes in reverse order. Restore
  old files and remove only outputs created by this attempt.
- If restoration fails, continue restoring the other files. Keep the
  surviving backups and raise `tools.jobs.RecoveryError` with the affected
  destinations and recovery paths. Show those paths even after Stop. The
  operator needs them to recover the originals. Never report a clean rollback
  if one of the files is still missing. Follow the [error rules](error-messages.md)
  for presenting the recovery paths.

## Check the change

Exercise the relevant cases with existing destination files containing known
bytes. Reopen successful PDFs and check the pages, fields and document data.
For a failed save, check the old bytes, tab path and pending edits. For a
multi-file export, interrupt after the first replacement and simulate a failed
restore. Verify the remaining backups can actually be read.

Run the affected modules, for example
`python3 tests/run.py viewer_saving export pagebox_rules temp_ownership`.
