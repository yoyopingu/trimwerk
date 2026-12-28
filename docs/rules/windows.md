# Windows

Part of the rules in `AGENTS.md`, which apply as well. Paths are from the repository root.

- Ask `tools.system.WINDOWS`; in printing code `printers.WINDOWS`, which tests
  can switch. `tests/support.py` switches it off, so the CUPS tests also run on
  a Windows computer. `tests/test_printing_windows.py` switches it on, with a
  simulated driver, and runs on Linux.
- Windows takes no PDF. `gdi_output` draws each page on the printer with
  pdfium's `FPDF_RenderPage`; the placing is `spool._place_on_sheet`, shared
  with Linux. The interface knows RGB only: CMYK is converted on the way.
- It cannot draw transparency: half-transparent red came out solid and dark.
  Pages that use it go out as an image. A mere page `/Group` does not count
  (`transparent_pages(groups=False)`), or nearly every page would be one.
- The driver's settings are the DEVMODE, bytes with a private part Trimwerk cannot
  read (stapling, paper type). Change it with `winspool.changed()` only, which
  keeps that part. "Eigenschaften" opens the driver's window; its answer holds
  for the open dialog and that printer. Trimwerk's own controls are applied on top,
  and what is changed in the window is shown in them.
- Paper size and tray are set in the driver's window only, as in every Windows
  program. The dialog says which sheet that is (`SheetOptions.driver_sheet`) and
  offers neither. Print to PDF has no driver and keeps the paper list. Nothing a
  printer was last used with brings a paper or tray back there.
- A driver that does not know a paper size keeps its own without a word.
  `job_settings` compares and refuses.
- The sheet stays upright in the driver; landscape is turned in the page.
- `begin_handoff` comes before `StartDoc`: Windows prints while the job is still
  being drawn, so it cannot be cancelled safely after that.
- `packaging/windows/build.py` makes the installer. It installs the source with
  its own Python, not a packed .exe: helpers run as `sys.executable -m tools.…`.
  It brings every program Trimwerk calls, so that nothing has to be installed
  besides. A new one goes into `build.py` and `system._shipped_programs()`; a
  Python program such as ocrmypdf runs through `system.shipped_package_command()`.
  Of LibreOffice only what the interface needs is left out. Its fonts and
  hyphenation stay: they decide where lines break. ECI's colour profiles stay out,
  their licence forbids passing them on.
- `install.exe` at the top of the repository (`packaging/windows/install.iss`) downloads
  `Trimwerk-Setup.exe` from the latest GitHub release. Build `install.exe` again only
  when `install.iss` changes.
- `main` and the latest release are kept the same by `.github/workflows/tests.yml`: a
  push to `main` that changes the app and passes all tests builds the setup, installs
  and tries it (`packaging/windows/try_setup.py`) and publishes it as `v<version>-<n>`.
  **A push to `main` therefore goes out to everybody**; unproven work stays on
  `testing`, where the setup is built and tried but not published. If a release is made
  by hand, its file has exactly the name `Trimwerk-Setup.exe`, and no latest release
  is without it.
- The installer registers every format in `input_formats.ALL_EXTS` with Windows, so
  that Trimwerk can be chosen as its default program. `build.formats()` asks the
  finished app for the list; do not keep a second one in `trimwerk.iss`.
- Ending a program on Windows leaves its children running, and LibreOffice works
  in one. `jobs._stop_process` ends them first (`system.stop_children()`).
  A new package goes into `packaging/windows/requirements.txt` and
  `THIRD-PARTY.txt`, a new Qt module into `QT_MODULES`/`QT_LIBRARIES`.
- The Explorer starts Trimwerk once per selected file. `tools/shell/launches.py` makes
  one list of them again: the first start collects, the others end in `main.py`
  before Qt is loaded. So `main.py` imports nothing large before `handed_over()`,
  and `app.main()` calls `collect()` before it forwards or opens anything.
