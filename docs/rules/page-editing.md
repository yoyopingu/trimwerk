# The pen: editing text, images and drawings

Part of the rules in `AGENTS.md`, which apply as well. Paths are from the repository root.

- The column of the pen (`PageTextEditor`) takes the place of the tool list, or
  of the open tool; `PageViewerPanel._editing_page()` says whether it is there.
  All its controls are always in sight, and `_sync_controls()` greys out what the
  selection has no use for. The hint on top has room for three lines, so that
  nothing below it moves.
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
- A field that Trimwerk wrote carries `/FolioStyle`: alignment, spacing, lists,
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
