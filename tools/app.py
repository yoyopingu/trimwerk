"""
Trimwerk — the entry point.

Starten:  trimwerk                 (installed)
          python3 main.py           (from the repository)
          python3 -m tools.app
          … any of them, with a file:  … datei.pdf

Dependencies are listed in requirements.txt and README.md, and nowhere else.
They used to be spelled out here as pacman and apt command lines, which drifted:
the list named python-pytesseract, which nothing has imported since the OCR
panel started driving the tesseract binary itself — and requirements.txt said so
in as many words, two files apart.

Inside the package rather than a top-level main.py: an installed top-level
module called "main" sits in site-packages under a name anything might want, and
the console script pointed at it. main.py at the repository root is a launcher
for the documented dev command, and is not installed.
"""

import sys, os

# Before the imports below, not after them: importing the thirteen tool panels
# is itself a place things go wrong, and a traceback raised there is exactly
# the kind that would otherwise leave no trace at all — the window never
# appears, so there is nothing to read the error from.
from tools                import system
from tools.logging_setup  import install as _install_logging
from tools.logging_setup  import install_qt_message_handler
_install_logging()
# Before the first search for Ghostscript, LibreOffice and the others.
system.prepare()

from PyQt6.QtCore import QEvent, QTimer
from PyQt6.QtWidgets import QApplication

from tools.i18n           import load_language, tr
from tools.version        import VERSION
from tools.render.document_cache import close_all, PDFIUM_LOCK
from tools.render.queue   import shutdown_render_queue, apply_performance_settings
from tools.shell.inputs   import install as install_number_field_behaviour
from tools.shell.interrupt import close_on_interrupt
from tools.shell.instance import (_forward_to_running_instance,
                                  _listen_for_open_requests)
from tools.shell.launches import collect
from tools.shell.settings import (AppSettings, _full_page_cache_bytes,
                                  _thumb_cache_bytes, adopt_old_settings)
from tools.shell.style    import AppStyle, apply_theme_globally, app_icon
from tools.shell.window   import MainWindow

# Re-exported because the suite drives the app through this module.
from tools.shell.style    import STYLE, LIGHT_STYLE              # noqa: F401


def close_idle_documents():
    """Close the cached documents, unless a worker is stuck inside pdfium."""
    if PDFIUM_LOCK.acquire(timeout=2):
        try:
            close_all()
        finally:
            PDFIUM_LOCK.release()


def _answer_and_leave(arguments) -> bool:
    """--help and --version answer in the terminal and open nothing."""
    if "--version" in arguments:
        print(f"Trimwerk {VERSION}")
        return True
    if "--help" in arguments or "-h" in arguments:
        load_language()
        print(tr("Aufruf: trimwerk [--help] [--version] [DATEI …]") + "\n" +
              tr("Mehrere Dateien öffnen die Vorschau zum Sortieren und Zusammenführen."))
        return True
    return False


def main():
    if _answer_and_leave(sys.argv[1:]):
        return
    app = QApplication(sys.argv)

    # Needs the QApplication to exist before Qt will route messages to it.
    install_qt_message_handler()

    app.setApplicationName("Trimwerk")
    # The name of the shortcut, trimwerk.desktop. By it a Linux desktop finds the
    # icon for the task bar. Without it the window called itself "python3", and
    # GNOME showed its gear for unknown programs.
    app.setDesktopFileName("trimwerk")
    app.setStyle(AppStyle.create())

    # Click a number field and its value is selected, ready to be typed over.
    install_number_field_behaviour(app)

    # Forward before sweeping shared temporary directories: their files may
    # belong to the live instance that is about to receive this request.
    # Qt has taken its own options out of arguments().
    named = [os.path.abspath(a) for a in app.arguments()[1:]
             if os.path.isfile(a) or not a.startswith("-")]
    # On Windows the rest of the selection, see main.py.
    named = collect(named)
    missing = named if len(named) == 1 and not os.path.isfile(named[0]) else []
    files = [] if missing else named
    try:
        if _forward_to_running_instance(named):
            return
    except Exception:
        pass   # no running instance reachable — carry on and open normally

    # Ask render and pool workers to stop before teardown. The shutdown wait is
    # bounded, so an unresponsive worker may still outlive the window.
    app.aboutToQuit.connect(shutdown_render_queue)
    if system.WINDOWS:
        # An open file cannot be deleted there, and the next two delete some.
        app.aboutToQuit.connect(close_idle_documents)

    # The flattened copies the tools read from are whole documents in the temp
    # directory. Take ours with us on the way out, and clear tagged copies
    # from processes that are gone. Older untagged files have unknown owners.
    from tools._base import discard_all_snapshots, sweep_orphan_snapshots
    sweep_orphan_snapshots()
    app.aboutToQuit.connect(discard_all_snapshots)

    # Decrypted copies are the same housekeeping with more at stake: each is a
    # document with the protection its owner put on it taken off, and they
    # were being left in a directory every account on the machine can read.
    from tools.pdf_access import (discard_all_unlocked_copies,
                                  sweep_orphan_unlocked_copies)
    sweep_orphan_unlocked_copies()
    app.aboutToQuit.connect(discard_all_unlocked_copies)

    # Before anything reads a setting.
    adopt_old_settings()
    system.adopt_old_profiles()

    load_language()   # must be after QApplication — QSettings needs it

    # Apply persisted settings before building the window
    s = AppSettings.get()
    apply_theme_globally(s.theme())

    apply_performance_settings(
        prerender        = s.prerender(),
        thumb_bytes      = _thumb_cache_bytes(s.ram_percent()),
        full_page_bytes  = _full_page_cache_bytes(s.ram_percent()),
    )

    app.setWindowIcon(app_icon())


    # Reopen last file if the setting is enabled and no file was passed on CLI
    if not named and s.reopen_last():
        last = s.last_file()
        if last and os.path.isfile(last):
            files.append(last)
    if len(files) > 1:
        win = MainWindow(open_files=files)
    elif files:
        win = MainWindow(open_file=files[0])
    else:
        win = MainWindow()

    win.show()
    for path in missing:
        print(tr("Datei nicht gefunden: {p0}").format(p0=path), file=sys.stderr)
    if missing:
        QTimer.singleShot(0, lambda: win.open_missing(missing))

    # After the window exists, so a dialog has something to sit on — and so a
    # crash the last run died of is reported against a built UI rather than an
    # empty screen.
    from tools.shell.crash_report import install as _install_crash_reporter
    _install_crash_reporter(win)

    try:
        _listen_for_open_requests(win)
    except Exception:
        pass   # QtNetwork unavailable — the app still works, just not shared
    close_on_interrupt(win)
    rc = app.exec()

    # Tear the widget tree down here, while the event loop and the interpreter
    # are both still healthy. Left alive, it was PyQt's own cleanup_on_exit
    # atexit hook that destroyed it during interpreter finalisation, and that
    # walk hit a wrapper whose C++ object was already gone — every single quit
    # ended in a segfault inside sip_api_get_address. deleteLater and
    # explicit DeferredDelete delivery disposes of it after exec() returns.
    win.deleteLater()
    app.sendPostedEvents(win, QEvent.Type.DeferredDelete)
    del win
    sys.exit(rc)


if __name__ == "__main__":
    main()
