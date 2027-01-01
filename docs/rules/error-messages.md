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
spacing and buttons. A new presentation needs design approval in
`docs/redesign-template.html` first.

## What the operator sees

- Lead with the outcome. Give the affected file, page or printer when known,
  then a short reason and a safe next action. Claim that an original is intact
  or a job was never sent only when the code can establish that.
- For an unconfirmed print handoff, tell the operator to check the queue
  before retrying. Never resend automatically. The error window replaces
  progress. Dismissing it restores the settings at their previous size with
  focus on Cancel.
- Translate German source text with `tr()` and add the English entry in
  `tools/i18n.py`. Use plain text for filenames and external diagnostics.
  Keep raw exceptions, command output and tracebacks in the copyable
  **Details** view (`tools.message_line.show_details`). Keep the full text
  when the visible explanation is shortened.
- Give each answer an explicit action. In `ask()` the last button is the
  default for Enter. The empty key `""`, Escape and closing the window must
  leave the operation unchanged. Opening Details must preserve the choice
  and the current settings.
- Deliver worker errors on the GUI thread through the existing job callbacks
  or signals. Ignore late results after cancellation, retry or owner deletion.
  Treat cancellation separately from failure.

## Check before committing

Exercise the failing action through its normal entry point. Check light and
dark themes, a small window and a long diagnostic. Verify that Details copies
the complete text, dismissal returns focus safely, and retry starts only one
operation. Test the failure path and its effect on existing files or settings.
In automated tests, answer or patch the shared question explicitly. An
unanswered question fails the test so it cannot hang.
