> ARCHIVED RECORD — redesign stages completed (see PLAN.md P8-16, 2027-01-01). Kept for
> historical reference only; see AGENTS.md for current rules.

# Building the redesign into the app

`docs/redesign-template.html` is the reference for how it looks and behaves,
`docs/archive/redesign-plan.md` lists what was agreed. This file says in which order it
is built, and by which rules. Tick a stage when it is finished and committed.

## How each stage is done

- One stage at a time. After each one the app is complete and usable; nothing
  waits for a later stage to work again.
- What a button *does* stays where it is today. A stage changes where a control
  sits and how it looks, and calls the existing function. New behaviour is
  only what the plan lists as new.
- One source for everything shared: colours in `tools/theme.py`, icons in
  `tools/icons.py`, common controls in the app stylesheet. A view does not get
  a colour, icon or button style of its own.
- "Greyed out instead of hidden" is done with `setEnabled`, never with
  `setVisible`, and every view does it the same way.
- A test that checks something the design changes on purpose is rewritten to
  check the new behaviour as strictly. No other test is loosened.
- Before the commit: the tests of the touched modules, `test_hygiene`, pictures
  in light and dark next to the template, German and English. The complete test
  run after the stages that touch everything (1, 2, 11).
- AGENTS.md is corrected in the same commit when a rule in it changes.

## Stages

1. [x] **Colours, icons, basic controls.** The template's colours in the one
       palette; the icons as a module; buttons, fields, lists, group boxes, tick
       boxes, tabs and scrollbars in the app stylesheet.
2. [x] **Window border and toolbar.** Three-line button instead of the menu bar,
       document tabs in the title row, one toolbar with the switch Vorschau |
       Seiten verwalten | Layout, undo and redo, Speichern beside Drucken.
3. [x] **Tool list and tool column.** Rows with a coloured tile and one line of
       explanation. Column with header, sections and button. The message line
       replaces the Protokoll box. Greyed-out list when no document is open.
4. [x] **Right column.** Own scrollbar and own tools for each view.
5. [x] **Seiten verwalten** with the switch Seiten | Graustufen.
6. [x] **Layout** with the switch Zuschneiden / Skalieren | Broschüre.
7. [x] **Editing column and check report.**
8. [x] **Dateien öffnen**, for sorting and merging.
9. [x] **Waiting, errors, closing, printing.** Holds most of the new behaviour,
       so it comes after the places it appears in.
10. [x] **Settings** in one window.
11. [x] **Clean-up.** Remove styles and names nobody uses any more, bring
        AGENTS.md, README.md and `how-trimwerk-works.md` up to date, run every test.

Added to the template afterwards:

12. [x] **Logo and status bar** in the same place in every view.
13. [x] **Search** from a field in the toolbar.
14. [x] **Rand abschneiden**, a column of its own instead of "Grob zuschneiden".

## Where it can go wrong

- **Tabs in the title row.** The strip is also where page and file cards are
  dropped, and the row moves the window. Tabs stay one object
  (`DocumentTabs`); only its strip is placed elsewhere. Dragging the window
  starts on free space only.
- **Graustufen and Broschüre move into other views.** They keep their panel
  classes and their jobs. Only their place and the way to them change.
- **The Protokoll box is read by tests and written by every tool.** `self.log`
  keeps its interface, and what it shows becomes the message line.
- **Print window.** A job must never be sent twice and never be reported as
  cancelled after it was handed over. That logic is not touched, only what is
  visible while it runs.
- **Stylesheet traps** listed in AGENTS.md: each has been a bug before.
