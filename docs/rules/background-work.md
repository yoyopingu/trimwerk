# Background work, cancellation and retries

Part of the rules in [AGENTS.md](../../AGENTS.md). Paths are from the repository root.

## Choose the owner and execution path

| Work | Entry point | Owner |
| --- | --- | --- |
| A tool action | `BasePanel.run_async(..., source_paths=...)` | The panel that owns Run and Stop |
| Export, conversion or a dialog query | `tools.jobs.submit(..., owner=...)` | The tab, panel or dialog that can cancel this work |
| Screen raster, region or thumbnail | Existing render queue and leased tasks in `tools/leased_render.py` | The requesting view tracks its tasks and generation |
| Printing | `PrintJob` and its reporter in `tools/printing/job.py` | The print dialog until cancellation or completion |

- Tool background work goes through `tools.jobs` (`run_async` on panels).
  Use the single worker in `tools/render/queue.py` for viewer raster tasks.
  Do not start a separate `threading.Thread` or `QThread` from a panel.
- Capture paths, page order, rotations, selection and options on the GUI
  thread. The worker must be able to finish after the operator switches tabs.
  See [saving and exporting](saving-and-export.md) for document snapshots.
- Pass callbacks to `submit()` at submission. A short job can finish before
  the caller could connect any signals afterward. Keep the job handle for
  cancellation. The registry owns the running job.

## Stop, retry and close

- Cancel owned jobs on tab close and window close (`cancel_owner()`).
  Stop requests cancellation. A worker can still be reading its input or
  restoring files when the user starts another attempt.
- Widgets are touched on the GUI thread. A worker delivers results with a
  signal or the jobs callbacks. `QTimer.singleShot` created on a worker never
  fires — that thread has no event loop.
- Check cancellation between expensive steps and before publishing output.
  Use `Progress.check()` and `Progress.run()` for a panel's loops and child
  processes. A job submitted directly receives a `Job`. Wrap it in `Progress`
  for the same helpers. Follow [Windows](windows.md) for child-process cleanup.
- Give each attempt a token and separate temporary output. Check the live
  receiver and the current token before applying progress, data, success,
  errors or final UI cleanup. A queued signal from a stopped job must never
  change a retry's controls, reopen a tab or publish a stale preview.
- A cancelled job suppresses normal results and errors. A failed
  rollback still delivers `RecoveryError` to a live owner. See
  [saving and recovery](saving-and-export.md) for recovery paths and
  [the print rules](print-dialog.md) for printer handoff.
- Restore controls once on the GUI thread even if there is no success or
  error callback. Use `on_finished` for GUI cleanup. See the token and restore
  guard in `BasePanel.run_async()`.
  A finished callback from the previous attempt must leave the new one busy.
- Use `tools.jobs.cancel_all()` for bounded shutdown. A worker can outlive
  that wait. The render queue has its own `shutdown_render_queue()`. Keep
  the same lifetime checks during shutdown as during tab close.

## Keep sources and Qt objects alive

- Acquire leases before submitting work. Pass all input paths to the panel
  helper, including snapshots and unlocked copies. For jobs reading unlocked
  PDFs directly, use `tools.pdf_access.submit_with_unlocked_sources()` or
  follow the paired acquisition and release in the viewer's export job.
- Release non-Qt resources in `on_cleanup`. It runs on a worker even for a
  job cancelled while queued. Release them yourself if submission raises
  before the job enters the pool. Cleanup must work without GUI events.
  Leased render tasks also release sources on queue discard.
- A worker never drops the last reference to a Qt object it reports through.
  `tools/jobs.py` and the render queue return theirs with
  `tools.gui_release.give_back()`. Destroyed on the worker, the object dies
  while the GUI thread is delivering its last signal, and the process with it.
- Before touching a dialog a worker might outlive, check `_is_gone`
  (`sip.isdeleted`). `deleteLater` leaves a Python wrapper whose C++ half is
  already dead; using it does not raise, it takes the process down.

## Render and cache safely

- Every pdfium call takes `PDFIUM_LOCK` in `tools/render/document_cache.py`.
  libpdfium is not thread-safe across documents either. Never hold that lock
  and the registry lock at the same time.
- Use the cache's `page_document()` and `open_page()` contexts. Keep pages
  inside the context. Close the child objects you create before leaving it.
  The cache owns the page and document. Pass the task's `wanted`
  predicate so a cancelled parse cannot reopen a closed document on Windows.
  Recheck the request generation before displaying the result. A file revision
  identifies the input, but two zoom requests can share that revision.
- On tab close stop queued redraws as well as running tasks. Cancelling pool
  jobs alone leaves the separate render queue able to reopen the file.
- Render caches are bounded by bytes, not by count, and entries carry a file
  revision (`_stat_key`). Keep both.
- The large full-page cache and small thumbnail cache are shared by screen
  previews. `cached_screen_page()` can use either. Keep the print preview's
  render path separate: its form and annotation visibility differs from the
  screen view, so shared screen pixels could misrepresent the printed sheet.
- A page at rest is shown at the scale it was rendered for, or shrunk to half
  and less (`_good_enough`, `PreviewPane.draw_page`). A cached render that is a
  little too large blurs text just as one that is too small does: it is a
  stand-in until the exact render arrives, never the final image.

## Check the change

Test cancellation while queued, during work and just before publication.
Force an old callback to arrive after retry and after tab close. Check both
the visible state and cleanup of temporary sources. Include submission failure
and a missing external program when relevant. Use a gate or a controlled
callback to order events instead of relying on a delay.

Start with `python3 tests/run.py manage temp_ownership render` and the affected
tool's tests. For print work follow the isolated printing instructions in
`AGENTS.md`.
