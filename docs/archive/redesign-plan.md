> ARCHIVED PLAN — all stages completed (see PLAN.md P8-16, 2027-01-01). Kept for
> historical reference only; active design work goes through docs/redesign-template.html.

# Redesign plan

The design is worked out in `docs/redesign-template.html` first. The app itself
is changed only once the template is agreed on. Tick a step when it is agreed.

## Settled in the template

- Look: light "Papier" and graphite dark theme, blue accent, tabs in the window
  border, three-line button for Datei / Einstellungen / Hilfe.
- Rule for every view: options stay visible and keep their place. What cannot
  be used right now is greyed out, not hidden.
- Every view has its own scrollbar and, right of it, the thin column: the
  view's own tools on top, page and zoom below.
- Seiten verwalten: switch Seiten | Graustufen on top. Greyscale pages are
  marked with frames, petrol for colour and neutral for grey.
- Speichern beside Drucken.

## Steps

1. [x] Move Broschüre from Vorschau into Layout, with a switch
       Zuschneiden / Skalieren | Broschüre on top of the column.
2. [x] Druckvorstufenprüfung: results on top once the check has run, a click on
       a result goes to its page. Drawn as a switch Prüfungen | Bericht, so that
       the checks keep their place.
3. [x] Remove the empty Protokoll area from the tools; show a message only when
       there is something to say. Drawn as a line above the button, for progress,
       result and errors.
4. [x] Design "Text und Objekte bearbeiten": fonts, sizes, images, objects.
5. [x] Design the view for sorting and merging several opened files, close to
       the page manager.
6. [x] Design waiting and errors: converting, printing, cancelling, failures.
       Three forms: a line above the
       button for the tool in use, a small window only for decisions, and the
       page area for a document that cannot be shown.
7. [x] Design the settings: one window for Darstellung, Leistung,
       Druckvorstufe, Papierformate and Allgemein (with the language).

## Not drawn, but must stay when building

- Dragging page and file cards onto the tab strip to open them in a new tab,
  with Ctrl to copy pages.
- Files that a second start of Trimwerk sends are added to the list in front.

## New behaviour, to build along with the design

- When a file cannot be converted, Trimwerk asks before it merges the others. Today
  it merges them and says afterwards what is missing.
- Closing Trimwerk with several changed documents asks once for all of them.
- A document that is loading, locked, damaged or missing gets a tab of its own.
- While a job is sent, only a small progress window is shown. The print window
  steps aside and returns with its settings if the job is stopped or fails.
- All settings are saved together by one Speichern, own paper sizes included.
  Today those are added and removed at once. Only an ICC profile is still
  installed at once.
- Switching tabs must not stop a running conversion. The template does stop it.

## Afterwards

Build it into the app in stages, see `docs/archive/redesign-implementation.md`. No
function of the current app may get lost.
