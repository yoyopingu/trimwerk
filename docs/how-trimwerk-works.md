# How Trimwerk works

One page for anyone who wants to change Trimwerk, or to understand what happens
between opening a file and the sheet coming out of the printer. The full map is
in the [README](../README.md#architecture), the rules for changes are in
[AGENTS.md](../AGENTS.md).

## The parts

```
 tools/shell/     the window, menus, settings
 tools/panels/    the tools                     (Crop / Scale, Booklet, OCR …)
 tools/printing/  the print dialog, and sending the job
 tools/viewer/    tabs, the page on screen, the page manager, the editor
 tools/render/    turns PDF pages into pictures
```

A part uses the ones below it. That keeps the consequences of a change small: the
drawing of pages knows nothing of the print dialog, so work on the dialog leaves
it alone. There are a few deliberate shortcuts upwards. A tab opens the print
dialog, printing borrows the arithmetic for booklets and several pages per sheet
from the tools, and two tools and the viewer read the settings. A test makes sure that no
modules depend on each other in a circle.

## A file from opening to saving

1. **Opening.** Anything that is not a PDF is converted to one first.
2. **The page list.** Trimwerk does not change your file while you work. Each tab
   keeps a list: which page of which file, in which order, turned how far
   (`PageModel`). Moving or turning a page changes only this list.
3. **On screen.** One background worker turns pages into pictures. The page you
   look at goes first, the thumbnails wait. Finished pictures are kept, up to a
   memory limit.
4. **Editing a page.** The pen mode (`page_editing.py`) takes the text or object
   off the page, lets you change it, and has a separate process write a new
   version of that page. The page list then points to the new version. Undo
   points it back.
5. **Tools.** A tool gets the pages as the list describes them, works in the
   background, and opens its result in a new tab. The original stays as it was.
6. **Saving.** Only now is a file written: beside the old one first, which it
   then replaces in one step. If anything fails before that, the old file is
   still whole.

## A print job

| Step | Where |
| --- | --- |
| Show the settings | `panes.py` |
| Ask which printers there are and what they can do | `printers.py` |
| Decide what they mean, and check that the job can work | `dialog.py` |
| Show the sheet as it will come out | `preview.py` |
| Freeze the job, so that later clicks cannot change it | `job.py` |
| Lay out poster, several pages per sheet, booklet | `handling.py` |
| Send it through Ghostscript and the print system (CUPS) | `spool.py` |
| Send it as pictures, if that way fails | `qt_output.py` |

Linux and Windows part only at the last step. Linux takes a finished PDF, and
CUPS and the printer do the rest. Windows takes no PDF: a program *draws* on the
printer, and the printer's **driver** translates the drawing.

| Step on Windows | Where |
| --- | --- |
| Ask the driver for paper, trays, duplex; open its window ("Eigenschaften") | `winspool.py` |
| Draw the pages | `gdi_output.py` |

Everything before that is the same code, so a layout that is right on one system
is right on the other.

## Words that come up

- **Driver**: the printer maker's program inside Windows. Only the driver knows
  about stapling or paper types. Trimwerk keeps its settings as one closed parcel:
  it changes the labels it can read (paper, orientation, sides, colour, copies)
  and passes the rest on untouched. The tray is chosen in the driver's window.

- **Refactoring**: changing how the code is arranged without changing what it
  does. It is done before a larger addition, so that the addition has a clear
  place to go.
- **Test**: a small program that uses a piece of Trimwerk and checks the result.
  A test that fails after a change says that something which used to work no
  longer does.
- **Regression**: exactly that, something that worked and stopped working. Every
  fixed bug gets a test, so that it cannot come back unnoticed.
- **Commit**: one saved step in the history, with a sentence about why. Any step
  can be looked at or undone later.
- **Thread, job**: work that runs in the background, so that the window keeps
  reacting.

## Changing something safely

1. Read the comment above the code. It usually says why the obvious way was
   wrong.
2. Make one change at a time. A change you can see is drawn first in
   [the design template](redesign-template.html) and approved there.
3. Run the tests for that part: `python3 tests/run.py printing`.
4. Try it by hand, in light and dark, and for printing also on paper.
5. Commit it.

After a push, GitHub runs all tests on a clean computer (the **Actions** tab). A
green tick means that all of them passed. With a red cross, open the run, then
**Linux**, then **Run the tests**, and look for lines with `FAIL` or `!!`. The
Windows run may still fail, because Windows support is new.
