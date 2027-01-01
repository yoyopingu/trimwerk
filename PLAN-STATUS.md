# Trimwerk — Plan Status Ledger (`PLAN-STATUS.md`)

plan_sha256: e2d44601879d4720d34dab76f8f898ca9d74d6c00a9fd70339db5286d48bfc81

> **Companion ledger to `PLAN.md`.**
> `PLAN.md` is **immutable** — never edit it and **never edit `plan_sha256` above** to make a
> test pass. Once task `P1-11` lands (`tests/test_plan_integrity.py`), a hash mismatch fails
> CI and instructs you to restore `PLAN.md` from git. Only the owner can intentionally change
> `PLAN.md` (see §0 and §10-D rule 7 of `PLAN.md`).
>
> **Location when copied into the repo:** both `PLAN.md` and this file live at the **repository
> root** (`PLAN.md` and `PLAN-STATUS.md` side by side). Update this file **in the same commit**
> as the code change it records.

---

## How to update this ledger (rules for every agent)

1. **Statuses allowed in `Completed tasks` / task tables:**
   - `DONE` — code/tests/docs committed on `testing` (or local branch merged to `testing`),
     required tests actually run with recorded results, commit hash listed.
   - `GATE-APPROVED` — **only for two-stage `P11-xx` template batch tasks**: Stage A design on
     `docs/redesign-template.html` committed and explicitly approved by owner in chat, with
     template commit SHA recorded in `## Decision log`. A task with `Depends on` entry
     `P11-xx[GATE]` can start once its gate is `GATE-APPROVED` or `DONE`.
   - `IN PROGRESS` — partial work, listed in `## In progress` with a concrete continuation
     checkpoint (files touched, exact next edit, tests run so far, blockers). Never write
     "almost done" without file/function detail.
   - `VERIFIED ALREADY FIXED` — code already contains fix (verify with a test!) and you did
     not write it. Record evidence (test command + result and commit that introduced fix).
   - `SUPERSEDED — OWNER APPROVAL NEEDED` — you believe a task in `PLAN.md` is obsolete or wrong:
     explain in 3 lines why and ask owner; do not silently skip it or edit `PLAN.md`.
2. **Never renumber or remove task IDs.** Pointer tasks `P1-07` (paired with `P3-01`) and
   `P9-02` (paired with `P1-03`) are marked `DONE` together with their host task in the same
   commit and listed in both rows of `Completed tasks`.
3. **Every `Completed tasks` row has:** Task ID | Commit SHA | Tests run & result | Date.
   Do not list an ID in `## Completed tasks` if it does not exist as a `### <ID> —` heading
   in `PLAN.md` (`P1-11` test checks this!). Follow-up tasks discovered later go in
   `## Discovered follow-up tasks` with IDs `F-001`, `F-002`, … and may be marked `DONE` inside
   that section once completed (with commit SHA + tests).
4. **Archiving old completed rows:** when `## Completed tasks` exceeds ~80 rows, move oldest
   rows verbatim into `docs/plan-archive/completed-YYYY-MM.md` (create dir as needed) and add
   one pointer line at the top of `## Completed tasks` naming the archive file and ID range.
   That is the only permitted pruning in this file.
5. **Decisions:** when owner answers a `D-xx` or approves `TB-x` or an `Owner sign-off` task,
   record exact answer + date + approver under `## Decision log` (and record `Owner sign-off`
   strings approved verbatim so later agents use the approved wording, not a paraphrase).
6. **Model tiers (`PLAN.md` §8A):** each task's `- Model tier:` header line routes which model
   and review level to use (`Green` = Flash model OK standalone; `Yellow` = Flash model in
   sub-milestone commits; `Red` = frontier model or Flash + mandatory frontier diff review).
   Tier never waives `GUI approval` or `Depends on`. If a task turns out harder than its tier
   (escalation trigger in its tier note), record the escalation in `## Decision log` — never
   edit `PLAN.md`. Claim owned files under `## In progress` so parallel agents don't collide.

---

## Snapshot of repository & CI baseline at plan creation (2027-01-01, commit `6e13349`)

- Branch: local `testing` at `6e13349` (6 commits ahead of `origin/main` at baseline). Working
  tree clean. Package directory currently `tools/` (rename to `trimwerk` is `P5-03`, after
  `P1-12`, `P5-01`, `P3-05` per dependency map).
- `origin/main` = `0a81e64`; its CI run `53041348241` (2026-12-31) failed:
  - `linux` failed `test_white_edges_become_frames_or_one_frame_for_all` (`test_crop_draw.py:335`);
  - `windows` hung silently ~58.5 min after `test_document_data` and hit 60-minute job timeout;
  - `setup` and `release` skipped; latest public GitHub release is **`v0-3`** (2026-12-29).
  - Windows CI also skipped Ghostscript tests (`skipped: no Ghostscript`).
- Local full suite run (`python3 tests/run.py --timings` on Python **3.14**): reported
  **`1029 passed, 0 failed, 1 module(s) crashed`**, exit code `1`. Crashed module was
  **`test_merge_preview` (exit `-11`, SIGSEGV)** after 36 PASS lines, inside Qt posted-event
  dispatch to PyQt slot (`QObject::event` ← `sendPostedEvents`) with `Trimwerk-Render` thread
  idle waiting in `queue.py:217`. Reran `python3 tests/run.py merge_preview` 3 times afterwards:
  all 3 passed (`41 passed, 0 failed` each). Root cause still open (`P0-06`).
- Local tool availability at baseline: `gs` 10.08.1, `pdftoppm`, `tesseract`, `gh` CLI
  (authenticated, read access to runs/logs/releases confirmed); Python 3.14. Pillow 13.0.0,
  pypdf 6.14.2, pikepdf 10.10.0, PyMuPDF 1.28.2, reportlab 5.0.0, img2pdf 0.6.3 (well above
  declared floors — floor drift handled by `P6-08` and `P6-09`). `soffice` (LibreOffice) not
  installed locally. Real physical printer and real Windows desktop not tested.
- Files were saved outside repo initially because Plan mode restricted writes to
  `/home/yoyo/.opencode/plan/`. Once copied into repo root, commit both files on `testing`
  and land `P1-11` immediately.

---

## Completed tasks

<!-- Format: | Task ID | Commit SHA | Tests run and result | Date | -->

| Task ID | Commit SHA | Tests run and result | Date |
|---|---|---|---|
| `P0-02` | Commit adding this row (`P0-02: Fail fast on unmocked Qt modal dialogs`) | Linux full isolated `python3 tests/run.py`: 96 modules, 1120 passed, 0 failures, crashes, or timeouts. Includes three guard regressions; focused `dialog_guard export manage merge_preview` passed 120/120. Scoped a previously leaking Save As picker mock; no further mocks needed on Linux. Independent review APPROVED; native Windows CI pending. | 2027-01-01 |
| `P0-01` | Commit adding this row (`P0-01: Bound isolated test runs and report crashes accurately`) | Linux: `python3 tests/run.py hygiene runner` passed 28/28 in each of three independent runs (22 hygiene + 6 runner regressions). `python3 tests/run.py --timings manage` 45/45; `plan_integrity hygiene` 27/27. Broader run: all 62 existing non-`test_printing*` modules 961/961; `python3 tests/run.py printing` separately 150/150. No assertion failures, crashes, or unexpected timeouts. Regressions exercised real worker/grandchild shutdown, inherited handles, CLI validation and malformed/crashed summary accounting. Independent review APPROVED. Native Windows verification pending authorized CI. | 2027-01-01 |
| `P1-04` | `0917221` | GS caller suites (`gs_pool` 24, `pdfx` 44, `tools_misc` 39, `tools_nup` 38, `input_formats` 14, `tools_colour` 56 after custom-ICC test added — all PASS; `hygiene` 21 PASS; printing/orientation/spool/handling/grey suites 78/78 PASS). Real GS 10.08.1 before/after pixel diff 0 on spool and CMYK; fixed custom-directory ICC failure under SAFER via `gs_permit_file_read()` and locked with regression test. | 2027-01-01 |
| `P2-01` | `5b18962` | `python3 tests/run.py tools_colour pure_black grey prepress pdfx hygiene` → 181 passed, 0 failed (`tools_colour` 61 incl. 5 new P2-01 tests: `/N` 4/3/1/missing/5 matrix + image CS, report benign/uncertainty rules, real-GS `_to_cmyk` ICCBased-CMYK self-verification, `spot_inks` nested Forms & DeviceN & cancel hook, bilingual `page_colour` label via `tr(describe(...))`; `pure_black` 26; `grey_pages` 13 + `grey_panel` 12; `prepress_images` 4; `pdfx` 44; `hygiene` 21). Status bar prefix `"Farbprofil:"` unchanged (deferred to `TB-5` per spec). | 2027-01-01 |
| `P7-01` | `51259f1` | `python3 tests/run.py pagebox_rules visible_page prepress pdfx hygiene` → 89 passed, 0 failed (5 `pagebox_rules` incl. 3 new UserUnit tests; 15 `visible_page`; 4 `prepress_images`; 44 `pdfx`; 21 `hygiene` — our scope-exact unused-import check caught leftover `math` import in `preflight.py`, removed). Also ran `grey_pages` → 13 passed, 0 failed. Single validator `pagebox.page_user_unit` now used by `_prepress.py`, `pdfx.py` and `preflight.py` (`_prepress._page_user_unit` deleted). | 2027-01-01 |
| `P1-12` | a1cc2444c4 | `python3 tests/run.py hygiene plan_integrity` → 27 passed, 0 failed (22 `test_hygiene` incl. new `test_architecture_lists_match_module_tree` with 4 negative string-variant checks + 5 `test_plan_integrity`). Markdown link + `#anchor` checker (GitHub slug rule) over `AGENTS.md`, `README.md` and all `docs/**/*.md` → 0 broken relative links, 0 broken anchors. AGENTS module lists now complete: render 11/11, viewer 33/33, printing 13/13, panels 30/30, shell 13/13, top-level tools/*.py 44/44 exact set equality; README lists updated to match. Rule mapping table in `Decision log`. | 2027-01-01 |
| `P7-09` | `596e909` | `python3 tests/run.py export` → 31 passed, 0 failed (incl. new `test_epub_user_unit_viewport_and_svg_match_physical_points` testing `UserUnit=2.5` + CropBox and `UserUnit=0.5` + `/Rotate=90`; all pre-existing EPUB tests pass unchanged). | 2027-01-01 |
| `P1-11` | `5a1de7b` | `python3 tests/run.py plan_integrity hygiene` → 14 passed, 0 failed (5 `test_plan_integrity` + 9 `test_hygiene`) | 2027-01-01 |
| `P5-01` | `b3ff513` | `python3 tests/run.py packaging hygiene` → 12 passed, 0 failed (3 `test_packaging` + 9 `test_hygiene`); local clean venv wheel install smoke outside checkout passed offscreen (`MainWindow` constructed, `tools` verified from venv); YAML parsed OK. GitHub CI run still requires owner push to `testing` (§10-D.1). | 2027-01-01 |
| `P6-08` | `60b8017` | Local Pillow 13: `python3 tests/run.py hygiene tools_misc tools_colour tools_nup pdfx render` (after test typo fix: `tools_misc` 39/39 PASS, others 191 PASS, hygiene 10 PASS) + `python3 tests/run.py printing_forms print_handling printing_imposition_output printing_bitmap_output printing_bitmap_colour` (42/42) + `python3 tests/run.py printing_dialog` (8/8). Real floor venv (`python3 -m venv --system-site-packages /tmp/opencode/pillow113` + `Pillow==11.3.0`, `PIL.__version__ == 11.3.0`): `python tests/run.py tools_misc printing_forms pdfx printing_bitmap_colour tools_colour` → **151 passed, 0 failed**. | 2027-01-01 |
| `P4-14` | `54c1fcd` | `python3 tests/run.py links hygiene` → 25 passed, 0 failed (15 `test_links` incl. 3 new regression tests + 10 `test_hygiene`); re-run `python3 tests/run.py links` after cleanup → 15 passed, 0 failed. | 2027-01-01 |
| `P9-06` | `fa946b4` | `python3 tests/run.py shell_preferences tools_misc grey hygiene layout_preview tools_nup` → 129 passed, 1 failed only because parallel edit of `QLocale` import raced test run; after import fix `python3 tests/run.py shell_preferences tools_nup tools_crop` → 95 passed, 0 failed (`shell_preferences` 13/13 incl. new locale test). Earlier run: `grey` 13/13, `grey_panel` 12/12, `hygiene` 10/10, `layout_preview` 5/5, `tools_misc` 39/39 PASS. | 2027-01-01 |
| `P9-04` | `e2ee06d` | `python3 tests/run.py layout_preview tools_nup` (inside `layout_preview tools_nup tools_crop` run) → `layout_preview` 5/5, `tools_nup` 38/38 (incl. new trunk pixel-footprint test on all 3 sides), `tools_crop` 44/44 PASS. Template trunk always `.on`/`acc` confirmed at `docs/redesign-template.html:242,858-860`. | 2027-01-01 |
| `P1-03` | `e7ce209` | `python3 tests/run.py hygiene shell_preferences tools_misc pdfx` → 110 passed, 0 failed (14 `test_hygiene` incl. 4 new tests: dynamic i18n checker + negative unit + warning-once/cap + English NUpPanel/CS_MAP rendering; 13 `shell_preferences`; 39 `tools_misc`; 44 `pdfx`). Landed together with `P9-02` in same commit per spec. | 2027-01-01 |
| `P9-02` | `e7ce209` | Folded into `P1-03` commit (see `P1-03` row above; `P1-03`/`P9-02` joint commit). Added 11 `_EN` entries (4 missing strings + 5 identity technical acronyms for CS_MAP so `tr()` stays warning-free), wired `tr(CS_MAP[c])` via `N_()` values, split `export_file.py` ternary `tr()`. Verified `NUpPanel.run_btn.text() == 'Create print sheet …'` under English. | 2027-01-01 |
| `P8-16` | `3b7d728` | `python3 tests/run.py hygiene shell_preferences tools_misc pdfx plan_integrity` → 116 passed, 0 failed (15 `test_hygiene`, 13 `shell_preferences`, 39 `tools_misc`, 44 `pdfx`, 5 `plan_integrity`). `_EN` len 1370 unchanged, `json.dumps(sorted(_EN.items()))` sha256 before == after = `e861399dc095e6670e7d07d7a7e210f62a2a24d5d10606452ae94e9174ec1d97`. Markdown relative link check over AGENTS.md, README.md, docs/**/*.md → 0 broken links. | 2027-01-01 |
| `P1-02` | `8b7a4f5` | `python3 tests/run.py hygiene` → 20 passed, 0 failed (5.5s wall; includes new scope-shadow analyzer unit tests, try/if reimport unit test, cycle/submodule/relative resolution unit test, layer ratchet + top-level bridge ratchet + shrink-only unit test). `python3 tests/run.py hygiene plan_integrity` → 25 passed, 0 failed. Ratchet baseline recorded in `Decision log` (11 cross-package upward + 6 top-level bridge tuples). | 2027-01-01 |

---

## In progress

### P0-03 — Windows Ghostscript discovery (blocked)
- CI prerequisite: `27e60f6` restored the `windows:` job key in `.github/workflows/tests.yml`,
  accidentally dropped by `b3ff513` (`P5-01`). A strict YAML check rejected the prior
  duplicate `name` under `jobs.linux`; the fixed workflow has no duplicate keys and
  preserves both test jobs, the Linux wheel smoke, setup dependencies, and the main-only
  release gate.
- Diagnostic preparation (commit `P0-03: Prepare Windows Ghostscript diagnostics`): a
  temporary, non-blocking `testing`-only step reports PATH matches, Chocolatey packages,
  candidate executable paths and the executable/version before and after `system.prepare()`.
  Strict YAML validation confirmed no other workflow change; the embedded Python ran on
  Linux (Ghostscript 10.08.1), and `plan_integrity` passed 5/5. Running the PowerShell step
  on native Windows still needs explicit authorization to push `testing`. Ghostscript
  discovery has not changed.

<!-- Checkpoint template for each task in progress:

### P-x-xx — <short title> (checkpoint YYYY-MM-DD)
- Status: IN PROGRESS
- Commit so far / branch: (uncommitted in working tree / <hash>) on `testing`
- Sub-milestone reached:
- Files modified (uncommitted vs committed): ...
- Files this task/agent exclusively owns right now (other agents must not edit): ...
- Exact next edit to make: <file, function/class, what lines/logic next>
- Tests already run and their exact result:
- Blockers / decisions needed (with `D-xx` or question for owner):

-->

---

## Decision log

- **2027-01-01 — `P7-09` environment fact vs spec premise (poppler 26.12.0):**
  Spec assumed poppler `pdftocairo -svg -origpagesizes` honours `/UserUnit` (`500pt` for raw 200
  at 2.5). Measured locally on poppler 26.12.0 (and `pdfinfo`): poppler ignores `/UserUnit` and
  emits raw `width="200pt" viewBox="0 0 200 400"`. Implemented so SVG root `width`/`height` is set
  to exact physical `raw*unit` points via `_svg_points(svg, physical)` (untouched `viewBox` scales
  internal raw coordinates by `unit` in physical points), and viewport meta uses that exact
  `(svg_w, svg_h)`. Result: viewport == SVG root size == `raw*unit` by construction regardless of
  poppler's `/UserUnit` behaviour, and byte-identical for `/UserUnit=1` (existing tests unchanged).
  Follow-up note: on poppler 26.12, earlier poppler versions may differ — keep SVG-derived check.
- **2027-01-01 — `P1-12` rule relocation mapping (nothing deleted without a home):**
  - AGENTS `UI` tool-list `TOOLS` / `NEEDS_DOCUMENT` / status-bar filename / open-tool back arrow /
    Layout toolbar / PDF/X format bullet → `docs/rules/window-and-viewer.md` `## Tool column and form layout` (anchor `#tool-column-and-form-layout`).
  - AGENTS `UI` slim form tool / `setup_split_view` preview tools bullet → same section `#tool-column-and-form-layout`.
  - AGENTS `UI` `PaperFormatSelector` size-fields bullet → same section `#tool-column-and-form-layout` (label corrected to code's `"Benutzerdefiniert (mm)"`).
  - AGENTS `Settings` `_values()`/`_save()` / ICC install / Enter new-paper row bullet → `docs/rules/window-and-viewer.md` `## Settings window` (`#settings-window`), merged explicitly with tool Enter rule so they are documented non-conflicting (code verified in `settings_window.py:eventFilter` and `BasePanel._enter_pressed`).
  - AGENTS `Settings` language next-launch / session intact bullet → `#settings-window` (plus `QLocale` `load_language`-only rule from `P9-06`).
  - AGENTS `Keyboard actions` Enter routing / spinbox commit / `plain_control` / popups / `key_text` bullets → `docs/rules/window-and-viewer.md` `## Keyboard actions` (`#keyboard-actions`); cross-linked to existing search-field `ShortcutOverride` and settings Enter rules; `window-and-viewer.md` self-link updated from `../../AGENTS.md#keyboard-actions` to `#keyboard-actions`.
  - Kept in `AGENTS.md` as global policy: UI `setEnabled` greying, paper from `tools/paper.py`, `_TV`/`TOKENS`/icons/neutral greys, `tools/controls.py`, tick-arrow images, `Stylesheets` QSS traps, concise Settings/Keyboard summaries + links. Headings `### UI`, `### Settings`, `### Keyboard actions` retained so all `#ui`/`#settings`/`#keyboard-actions` links stay valid.

- **2027-01-01 — `D-01` — recommended default applied: Ghostscript minimum version 9.55.0 (`MIN_GHOSTSCRIPT_VERSION = (9, 55, 0)`)** (pending owner review, 2027-01-01, by agent).
  - Distro evidence: Debian 12 bookworm ships GS **10.0.0**, Ubuntu 24.04 ships **10.02.0** (CI builds 10.08.1 only for PDF/X-4's 10.07.1 floor). `-dSAFER` default and `--permit-file-read` both date to GS 9.50; 9.55.0 blocks pre-SAFER RHEL/Rocky/Alma 8 GS 9.27 while keeping Debian 12 and Ubuntu 24.04 GS-backed tools working. PDF/X-4 keeps its own 10.07.1 gate (`pdfx.py`).
  - Spec text noted floor change inside `P1-04` itself from draft 10.03.1 to **9.55.0**; 9.55.0 used and documented in `README.md` Requirements row.
- **2027-01-01 — Bonus real bug found & fixed during `P1-04` verification:** custom CMYK ICC profiles outside Ghostscript's own lib dirs (e.g. shop ICC in user folder, or `/usr/share/color/icc/colord`) failed on GS 10 with `exit code 1` even *before* explicit `-dSAFER`, because GS 10 defaults to SAFER and `-sOutputICCProfile` opens the ICC via PostScript `file`. Added `gs_permit_file_read(path)` (`tools/ghostscript.py`, with NUL guard) used by both `pdfx.py` and `colour_profile.py`. Proven pixel-identical (`diff=0`) to `-dNOSAFER` reference and locked in by regression test with spaces in ICC path.

- **2027-01-01 — `P1-02` ratchet baseline (burn-down ledger for `P8-01`–`P8-07` and future tasks):**
  - `_KNOWN_UPWARD_IMPORTS`: **11** `(importer, target, at_module_scope)` entries
    (only remove; `test_import_layers_point_downwards_ratchet` fails on any new or stale entry):
    `('tools.panels.pdfx', 'tools.shell.settings', False)` (lines 132, 161),
    `('tools.panels.pdfx', 'tools.shell.settings_window', False)` (line 145),
    `('tools.panels.preflight', 'tools.shell.settings', False)` (line 153),
    `('tools.printing.dialog', 'tools.panels._prepress', False)` (line 715),
    `('tools.printing.gdi_output', 'tools.panels._prepress', False)` (line 276),
    `('tools.printing.handling', 'tools.panels._imposition', False)` (lines 636, 666),
    `('tools.printing.handling', 'tools.panels._imposition', True)` (line 19),
    `('tools.printing.handling', 'tools.panels.nup', False)` (line 597),
    `('tools.viewer.panel', 'tools.shell.settings', True)` (line 21),
    `('tools.viewer.single_page', 'tools.shell.settings', True)` (line 34),
    `('tools.viewer.tab', 'tools.printing.dialog', True)` (line 19).
  - `_KNOWN_TOPLEVEL_BRIDGES`: **6** entries (`tools.app` excluded as composition root):
    `('tools.brand', 'tools.shell.style', True)`,
    `('tools.colorspace', 'tools.render.document_cache', True)`,
    `('tools.leased_render', 'tools.render.queue', True)`,
    `('tools.message_line', 'tools.shell.crash_report', True)`,
    `('tools.pageverify', 'tools.render.document_cache', True)`,
    `('tools.publish', 'tools.render.document_cache', True)`.
  - Implementation note: spec suggested `symtable` for per-scope unused imports, but CPython's
    `symtable` reports `is_referenced() == False` on import-binding symbols themselves. Used an
    exact AST LEGB binding resolver (`_ScopeImportAnalyzer` in `tests/test_hygiene.py`) instead:
    handles parameter/assignment shadowing, class-body method non-closure, comprehensions,
    `global`/`nonlocal`, `__all__` and `# noqa`. Found **0** remaining real unused imports and
    **0** remaining local reimports (and **0** cycles with full submodule+relative resolution) on
    current tree, so no `tools/` cleanups were needed.

- **2027-01-01 — `D-12` — recommended default applied: retire stale gettext migration plan**
  (no gettext / `os.execv` language switch; stay on `tr()` + `_EN`, table now in
  `tools/i18n_en.py`; archived `docs/i18n-gettext-migration.md` as
  `docs/archive/i18n-gettext-migration-plan-2026-12.md` with superseded banner) (pending owner review, 2027-01-01, by agent).
- **2027-01-01 — Relocated docs (read if following immutable `PLAN.md` old paths):**
  `docs/i18n-gettext-migration.md` → `docs/archive/i18n-gettext-migration-plan-2026-12.md`;
  `docs/redesign-plan.md` → `docs/archive/redesign-plan.md`;
  `docs/redesign-implementation.md` → `docs/archive/redesign-implementation.md` (`P8-16`).

- **2027-01-01 (`P5-01` CI overlap note):** `P5-01` added the wheel build + clean venv install +
  outside-checkout offscreen `MainWindow()` smoke step to the `linux` CI job (`P0-07` item 4).
  When `P0-07` runs, verify/extend that step instead of adding a duplicate job.
- **2027-01-01 (`P6-08` note):** removed Pillow shim also required replacing `.get_flattened_data()`
  and `.getdata()` across 11 test files with new `tests/support.py:image_pixels(im)` (via
  `.tobytes()`), since otherwise removing the shim would have broken those tests on Pillow 11.3.
  AST guard added to `tests/test_hygiene.py` banning `get_flattened_data`/`getdata` calls in `tools/`.

Format for owner decisions: `D-xx — <chosen option or custom answer> (owner, YYYY-MM-DD)`.
Format for internal defaults applied while owner hasn't answered:
`D-xx — recommended default applied: <value> (pending owner review, YYYY-MM-DD, by <agent>)`.
Format for template approvals: `TB-x — approved by owner on YYYY-MM-DD, template commit <SHA>,
screenshots location/notes: ...`.
Format for task `Owner sign-off` strings: `P-x-xx — approved strings/behaviour: <exact German
strings verbatim> (owner, YYYY-MM-DD)`.

- **2027-01-01 (plan creation) — Open decisions register:** None of `D-01` through `D-13`
  have owner answers recorded yet. Agents follow §5 rules in `PLAN.md`:
  `[visible]` items never go into `tools/` before explicit owner/template yes; `[internal]`
  items may use the §5 **Recommended default** (with `D-01` GS floor **9.55.0** and `D-08`
  flat `<repo>/trimwerk/` layout as written in §5 table of `PLAN.md`) and log it above as
  `pending owner review`.
- **`D-02` (CI Windows gate):** owner must confirm before `P0-09` doc policy edit (recommended:
  both Linux and Windows required for release).
- **`D-08` (`tools` → `trimwerk` package rename):** confirm with owner explicitly before
  running `P5-03` because it touches every import (`PLAN.md` `P5-03` requires owner confirmation
  recorded here).
- **`D-13` (N-Up back mirror / flip edge):** open — until owner explicitly approves overriding
  `docs/rules/layout.md:126-136`, `P10-06` ships only gripper margins and gutter (not flip UI).

---

## Discovered follow-up tasks

Use IDs `F-001`, `F-002`, … sequentially (never reuse). New follow-ups append below the seed
list. Format matches `PLAN.md` tasks (`Size`, `GUI approval`, `Depends on`, `Read first`,
`Problem`, `Spec`, `Tests`, `Done when`) or compact equivalent.

### Seed follow-up tasks already referenced from `PLAN.md` (not separately numbered there)

- **F-001 — Windows Authenticode code signing of `install.exe` and `Trimwerk-Setup.exe`**
  - Size: M | GUI approval: `Owner sign-off` (release pipeline & README SmartScreen wording)
  - Depends on: `P5-11`, `P0-07` (CI release builds `install.exe` from source — required so
    CI signs fresh binaries rather than a committed binary).
  - What: owner purchases OV/EV Authenticode code-signing certificate (or cloud signing service
    with HSM/EV token compatible with GitHub Actions `windows-latest`), secrets stored in
    GitHub repo secrets (never in repo), `tests.yml` `setup` job signs `Trimwerk-Setup.exe` and
    `install.exe` via `signtool sign` and verifies via `signtool verify /pa`. Once signing works
    on CI, update `README.md` SmartScreen instructions (remove primary *"click Weitere
    Informationen → Trotzdem ausführen"* onboarding path — replace with publisher verification
    note, SmartScreen reputation note for OV only, or first-run warning only if EV not yet
    established) and update `packaging/windows/release-notes.md`. Requires owner purchase and
    secret setup — agent implements signing steps after secrets exist.
- **F-002 — Windows Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) for child subprocesses**
  - Size: M | GUI approval: No | Depends on: `P1-09` (process-group and `run_cmd` sharing in
    `jobs.py`/`system.py` landed).
  - What: `taskkill /F /T` in `system.stop_children` enumerates existing children only — a
    child spawning a new process between enumeration and kill can escape. Add Windows Job
    Object created with `CreateJobObjectW`, `JOBOBJECT_EXTENDED_LIMIT_INFORMATION` with
    `LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, assigned to each child `Popen` handle
    via `AssignProcessToJobObject` (note: parent process already inside a Windows Job Object
    on GitHub Actions/enterprise Windows may require `CREATE_BREAKAWAY_FROM_JOB` or nested
    jobs on Windows 10 — probe carefully and fall back cleanly to `taskkill /F /T` with
    logging if assignment denied, never crash child spawn). Close handle on parent cleanup
    to kill any remaining descendants. Test on real Windows CI (`test_system.py` simulated
    stubborn child tree) and record in ledger; local Linux run verifies non-Windows branch
    untouched.
- **F-003 — Legal counsel review of bundled third-party licensing and source availability**
  - Size: S (owner action — human lawyer review, not agent code) | GUI approval: No |
  - Depends on: `P5-16` (license files mapped & `THIRD-PARTY.txt` generated) and `P5-17`
    (README/GPL-AGPL wording corrected) and `P5-16` source lock manifest.
  - What: hand lawyer `packaging/windows/THIRD-PARTY.txt`, component JSON inventory, licence
    files in `packaging/windows/licenses/` and `Corresponding-Sources` policy. Confirm
    §6 Corresponding Source obligations (whether all source archives must be hosted on the
    same GitHub release vs exact direct upstream URLs plus written source offer — MuPDF/AGPL,
    Ghostscript/AGPL, Qt6/LGPL-3, Poppler GPL & bundled glib/cairo/libtiff LGPL/GPL, Python
    PSF), review `GPL-3.0-only` source vs combined binary distribution notice and AGPL §13
    network clause wording. Agent applies text/source-attachment adjustments counsel asks
    for under this task ID once owner delivers counsel's conclusions.
- **F-004 — Tagged PDF structure tree (`/StructTreeRoot` / `/ParentTree`) carry-forward policy**
  - Size: L | GUI approval: `Owner sign-off` (behaviour on accessibility tags during save) |
  - Depends on: `P2-09` (which fixes dangling `/MarkInfo` vs missing `/StructTreeRoot`
    consistency and tests clean untagged output when tags cannot be carried).
  - What: `code-review-progress.md:48` records tag tree of tagged PDFs is not carried through
    page-manager save/writers, and greyscale intentionally drops `/StructTreeRoot` + `/MarkInfo`.
    Proper preservation needs remapping structure elements' `/P` page references and `/ParentTree`
    MCID number-tree entries for moved/copied/deleted pages — substantial PDF spec work where
    partial remapping makes tag trees worse than cleanly untagged PDFs. First `P2-09` ensures
    outputs never keep a dangling `/StructTreeRoot` or false `/MarkInfo` claim; then present
    owner options: (A) document clearly that Trimwerk outputs are untagged (current realistic
    scope for a print prepress tool — tags matter mostly for PDF/UA, not press RIPs), or
    (B) fund dedicated tag `/ParentTree` remapper project with PDF/UA test corpus. Owner
    decides whether to build (B); only then create implementation sub-tasks.
- **F-005 — English spelling consistency in `_EN` (`Color` vs `Colour`, `Grayscale` vs `Greyscale`)**
  - Size: M | GUI approval: `Owner sign-off` (changes English UI labels — owner approves one
    convention, e.g. US English `"Color"`, `"Gray"` or UK `"Colour"`, `"Grey"`) |
  - Depends on: None (after `P1-03`/`P8-16` so catalog location settled).
  - What: `_EN` currently mixes US and UK spellings in different places (live UI screenshots
    showed both `"Colour pages"`/`"Color pages"` and `"Color Profile"`/`"Colour Profile"`-style
    variations; `"Grayscale"` vs grey tile labels). Inventory current English values containing
    `Colour`/`Color`/`colour`/`color` and `Grayscale`/`Greyscale`/`gray`/`grey`, present a
    mapping table to owner to pick one English variant (recommend US English `"Color"`/`"Gray"`
    or consistent UK — owner decides, don't churn strings without yes), change **values only**
    in `_EN` (never change German keys!), run `test_hygiene` placeholder parity checks and
    update tests asserting English strings. Low priority vs correctness bugs.

---

## Owner action items (things only the human owner can do)

Check items off by recording date/result in Decision log — never have an agent do them
without explicit owner instruction:

1. **Copy plan files into repo root and commit** (or ask agent in build mode to do it):
   copy `/home/yoyo/.opencode/plan/PLAN.md` and `PLAN-STATUS.md` to
   `/home/yoyo/Workplace/copyshop/PLAN.md` and `/home/yoyo/Workplace/copyshop/PLAN-STATUS.md`,
   commit on `testing` together with `P1-11` lock test (or commit files first then `P1-11` —
   `P1-11` verifies `plan_sha256` matches unmodified `PLAN.md`).
2. **Push `testing` to GitHub** when asked for CI-dependent verification (never push `main`;
   pushing `main` auto-publishes Windows release to users). Needed for: Wave 1 CI green proof,
   Windows `install.exe`/setup tests (`P5-11`, `P5-12`, `P5-14`), package rename `P5-03` CI run,
   floor-deps CI job (`P6-09`).
3. **GitHub Settings → Branches:** add branch protection rule on `main` requiring status
   checks `Linux` and `Windows` and blocking direct pushes (`P0-09` recommends this). Optional:
   set GitHub Actions token default read-only (workflow already sets `permissions: contents: read`
   globally with write only on release job).
4. **Answer §5 decisions `D-01` … `D-13`:** quickest way — reply in chat `"D-01 yes, D-02 yes, ...
   use recommended defaults for internal ones"` and explicitly answer `[visible]` ones you
   approve (`D-03`, `D-04`, `D-05`, `D-06`, `D-07` — and `D-13` left default unless you want flip
   options).
5. **Review and approve `TB-1` … `TB-7` template batches** when agent presents template mock
   and screenshots — clear yes is required before `tools/` UI changes for them. Also small
   self-contained template mocks inside Phase 12 features.
6. **Physical / real-hardware validation (no agent can do this from this Linux machine):**
   - Print real test pages on CUPS printer(s) and on a real Windows machine with a real driver:
     simplex & duplex long/short edge, trays/paper sizes, SRA3 driverless custom stock, Poster
     margins, booklet creep/fold marks, cut marks on stock, Colour vs Greyscale, `Als Bitmap`,
     `In PDF drucken`, Windows `Eigenschaften` driver dialog and stapling/finishing once `P10-10d`
     landed. Use `F-xxx` or task `Done when` notes to record machine/printer/date/result.
   - Test on real Windows desktop: installer on non-CI PC, SmartScreen/update over older install,
     window drag/snap/maximize frameless borders, file association double-click and Explorer
     multi-select launch (`launches.py`).
   - Test on real 150% / 200% scaled monitor (and Wayland compositor): DPR sharpness (`P8-11`–`P8-15`),
     Ctrl+1 physical size across two monitors with different scaling, cross-tab drags and
     focus-stealing prevention (`XDG_ACTIVATION_TOKEN`).
   - Optional: install LibreOffice (`soffice`) on dev machine if you want local Office tests in
     addition to Windows CI `try_setup` tests.

---

## Capability probes (record exact measured results here for later tasks to consume)

Tasks below explicitly require empirical probes before coding or before template design.
Record probe command/script summary, measured numbers and date right here so later tasks
(including after context compaction) can rely on them without re-probing:

### Probe P1 — `pdfium_lifetime` bitmap → PIL buffer sharing (`P1-10`)
- Status: **PENDING**
- Questions: after `bmp.close()`, is `pil = bmp.to_pil()` pixel data still valid or must
  `.copy()` happen before `bmp.close()`? Does `.copy()` fully decouple pixels after doc close
  and GC? Does explicit `page.close()` then `doc.close()` work cleanly without error on
  installed pypdfium2?
- Measured result: *(fill in)*

### Probe P2 — `QPixmap` / `QImage` with `devicePixelRatio` sizes on PyQt6 (`P8-11`)
- Status: **PENDING**
- Questions: after `pm.setDevicePixelRatio(2.0)`, what do `pm.width()`, `pm.height()`,
  `pm.size()`, `label.sizeHint()` return vs `pm.toImage().width()`? What footprint does
  `p.drawPixmap(x, y, pm)` draw in logical vs device pixels?
- Measured result: *(fill in)*

### Probe P3 — `/UserUnit` pdfium render scale, char boxes and crop args (`P7-06`)
- Status: **PENDING**
- Questions: on `/UserUnit=2.5` page, do pdfium `page.get_charbox`/textpage char rects come
  back in raw user units? What units does pypdfium2 `page.render(crop=(...))` expect
  (`left, bottom, right, top` — raw user units or pixels, from bottom or top)? Verify
  formula `render(scale = logical_scale * unit)` makes rendered glyph pixels match char
  boxes scaled by render scale, and pixel-test deep-zoom crop mapping.
- Measured result: *(fill in)*

### Probe P4 — PyMuPDF `Widget` API and same-name fields (`P10-08`)
- Status: **PENDING**
- Questions: does `PdfReader.get_fields()` collapse two independent same-`/T` widgets?
  Does `page.widgets()` return both with distinct `w.xref`? Exact attribute names on installed
  PyMuPDF (`field_label`? `on_state()`? `button_states()`?) and does setting checkbox/radio
  `field_value` + `widget.update()` regenerate correct `/AP` appearances? Does qpdf
  `flatten_annotations("all")` flatten stamp/FreeText markups or only form widgets?
- Measured result: *(fill in)*

### Probe P5 — Ghostscript PDF/X-1a, PDF/A, `inkcov`, overprint & `tiffsep` (`P12-09`, `P12-14`, `P12-01`, `P12-11`)
- Status: **PENDING**
- Questions:
  - GS `PDFX_def.ps` `/usr/share/ghostscript/lib/PDFX_def.ps` X-1a branch version string and
    whether `-dPDFX=1 -dCompatibilityLevel=1.3` writes matching `/GTS_PDFXVersion` and PDF 1.3
    header without conflict with custom `pdfmark` — spot `/Separation` names preserved?
  - `/usr/share/ghostscript/lib/PDFA_def.ps` expected colour strategy, `PDFACompatibilityPolicy`
    values, XMP `pdfaid` output written by GS automatically or needs pikepdf XMP update;
    sRGB ICC profile via `ImageCms.createProfile("sRGB").tobytes()` works?
  - `inkcov` exact stdout lines on 1- and 2-page CMYK test PDF.
  - GS `-h` device presence (`tiffsep`, `tiffsep1`, `tiff32nc`, `psdcmyk`), exact separation
    filenames produced (Cyan vs C naming and `#20` spot filename escapes), grayscale pixel
    polarity of ink (0 vs 255 on 100% patch), and verified overprint render flag/device.
- Measured result: *(fill in)*

---

## Environment & verification log (append-only, newest at top — keep concise)

- **2027-01-01 — `PLAN.md` and `PLAN-STATUS.md` copied into repo root and committed on `testing`**
  (`db43ca2`); `P1-11` landed immediately after to activate the SHA-256 immutability lock.

<!-- APPEND NEW VERIFICATION ENTRIES ABOVE THIS COMMENT (newest at top), keeping old ones concise -->

- **2027-01-01 — Owner-requested pre-handoff amendment (difficulty/model tiers added):**
  - Owner asked to group all tasks by difficulty tiers as discussed in chat. Added `§8A`
    (tier definitions, guardrails, rules, Phase×Tier matrix, copy-paste routing/review
    prompts, machine-readable ID indexes and per-task reason tables) and a uniform
    `- Model tier: Green|Yellow|Red — <reason>` line to all 150 task headers (inserted after
    `Depends on` lines, before `Read first`/`Spec`/`Stage A`), documented in §9 legend and §0.
  - Calibrated split after reading all 150 specs: **39 Green (26.0%), 76 Yellow (50.7%),
    35 Red (23.3%)** — more Yellow than the rough chat estimate because many S/M tasks touch
    shared contracts, file-publication safety or CI-only Windows loops.
  - Two small consistency fixes made in the same owner-authorized pre-handoff pass:
    `P10-06` Size label no longer says `flip-edge` model (flip edge stays deferred to `D-13`);
    `P9-07` gained its missing `- Read first:` line naming its 3 files and rule docs.
  - Re-verified from disk: 150 unique `### Px-yy —` headings, all `Done when`/`Size`/`GUI approval`
    present, 300-node Stage A/B dependency DAG topological sort 300/300 (0 cycles), zero dangling
    P/D references, §8A index ID lists identical to per-task `Model tier` headers, repo working
    tree untouched (`git status --short` empty). Re-locked `plan_sha256` to `e2d44601879d4720d34dab76f8f898ca9d74d6c00a9fd70339db5286d48bfc81`.
- **2027-01-01 — Plan authored & verified (Plan mode, read-only on repo):**
  - Repo untouched (`git status --short` clean after all audits/tests; test temp files under
    `/tmp/opencode/` and `/tmp` only; live GUI captures saved to `/tmp/opencode/shots_en/`).
  - Verified live `MainWindow` behaviours offscreen on `6e13349` (not just reading code):
    Manage Pages → Preflight = broken 3-column view (`P9-01`), English N-Up button shows
    `"Druckbogen erstellen …"` (`P9-02`), English UI with comma decimals (`P9-06`), pen editor
    `"Arrange"` label clipped to dot (`TB-5`), Colour Profile Run label generic + dropdown
    truncated (`P10-02`), Layout `_Branches` double-drawn trunk (`P9-04`).
  - Verified Settings Save dirty-tracking across all 6 sections against isolated QSettings —
    working correctly (`§3` non-issue documented).
  - Empirically disproved two false leads (`§4` non-issues 1 and greyscale `*notes` shape):
    `-o` implies batch/nopause so CMYK doesn't hang on stdin; greyscale `*notes` works for real
    `(out, msg, notes_list)` and legacy 2-tuple shapes.
  - Verified Pillow floor bug `forms.py:42` `get_flattened_data()` (`P6-08`): only test shim
    in `tests/support.py` kept Pillow 11.3 tests from crashing; fixed design uses `.histogram()[:128]`.
  - `PLAN.md` locked with 150 permanent tasks (`P0-01` … `P12-14` across 13 phases), 13 decisions
    (`D-01` … `D-13`), 7 template batches (`TB-1` … `TB-7`); all task dependency graphs
    (300 DAG nodes with two-stage gates) verified acyclic by topological sort and zero dangling
    task/decision references.

