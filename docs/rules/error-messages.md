# Error messages

Part of the rules in `AGENTS.md`. Read the rules for the affected area as well.
Paths are from the repository root.

## Where the error goes

Choose by what the operator can do next. Report a failure once, where the
operator will see it after progress closes.

| Situation | Use |
| --- | --- |
| A tool failed and its controls are still in view | `self.log.log(message, error=True)`. Use `self.log.show_problem(message, details)` for a short explanation with a separate diagnostic. |
| A page move or opening a result failed | Keep the message on the affected tab. Use `PdfTab.document_message.show_problem(...)` above the page or grid, or `MergeOrderWidget.log.show_problem(...)` for a file list. |
| A document cannot open, needs a password or is still converting | Use `WaitingTab` in the document's place. Offer the actions that apply, such as locating the file or trying again. |
| A file operation interrupted a dialog, such as an export or plugin installation | Use `tools.ask.file_problem(parent, heading, error)`. It gives a plain reason and keeps the original exception in Details. |
| The operator must choose how to recover | Use `tools.ask.ask(..., bad=True, details=...)`. See `PageViewerPanel._save_failed` for choosing another destination while keeping edits open. |
| A print job fails | Use `PrintDialog._on_print_failed`. Driver properties and unsafe PDF destinations use `_print_problem` directly. Follow [the print dialog rules](print-dialog.md). |
| An unexpected exception or crash needs a report | Use the existing reporter in `tools/shell/crash_report.py`. Handle expected failures at the operation that can explain them. |

Keep ordinary errors visible until dismissed or replaced by the next relevant
operation. A timed status, progress label, disabled button or log entry alone
can leave the operator guessing. Avoid a second popup for an error already
shown by the caller. Reuse the shared widgets for the warning sign, colours,
spacing and buttons. Follow the [GUI approval process](../../AGENTS.md) for a
new presentation.

- A tool speaks through `self.log`, the line above its button
  (`tools/message_line.py`): the last message only, the rest behind "Details".
  It is hidden while there is nothing to say. Stop sits in it. The run button
  keeps its name while running.
- A tool that has something to say about its result hands it to `open_result()` as
  `notes`: the tool's column is out of sight once the result is open. `ResultStrip`
  shows them above the pages of that tab. With a warning it stays until closed.

## What the operator sees

- Lead with the outcome. Give the affected file, page or printer when known,
  then a short reason and a safe next action. Claim that an original is intact
  or a job was never sent only when the code can establish that.
- For print warnings and the return to settings, follow the
  [print dialog rules](print-dialog.md). For incomplete file restoration, see
  [saving and recovery](saving-and-export.md). Keep the backup paths in Details.
- Follow the [translation rules](../../AGENTS.md#internationalization).
  Use plain text for filenames and external diagnostics.
  Keep raw exceptions, command output and tracebacks in the copyable
  **Details** view (`tools.message_line.show_details`). Keep the full text
  when the visible explanation is shortened.
- Give each answer an explicit action. In `ask()` the last button is the
  default for Enter. The empty key `""`, Escape and closing the window must
  leave the operation unchanged. Opening Details must preserve the choice
  and the current settings.
- Follow [background work](background-work.md) for callback delivery and
  stale results. A failed rollback still needs attention after cancellation.

## Check before committing

Exercise the failing action through its normal entry point. Use the
[UI review checklist](../../AGENTS.md#ui-review-checklist). Verify that Details
copies the complete text. Check the effect on existing files and settings.
In automated tests, answer or patch the shared question explicitly. An
unanswered question fails the test so it cannot hang.
Unpatched `QFileDialog`, `QInputDialog` and `QMessageBox` static modal helpers
and instance `exec()` calls raise `AssertionError`; mock the intended answer explicitly.
