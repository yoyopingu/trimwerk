"""
Ctrl+C in the terminal Trimwerk was started from.

Python runs a signal handler between two of its own instructions. While Qt's
event loop waits there are none, so the key did nothing. The signal is now also
written to a socket the event loop watches, which wakes Python up.
"""
import signal
import socket
import sys

from PyQt6.QtCore import QSocketNotifier, QTimer
from PyQt6.QtWidgets import QApplication


def close_on_interrupt(window):
    """Ctrl+C closes `window` as Ctrl+Q does; a second one ends Trimwerk at once."""
    # Started so that it ignores Ctrl+C (a background job of a script): leave it.
    if signal.getsignal(signal.SIGINT) == signal.SIG_IGN:
        return
    read, write = socket.socketpair()
    read.setblocking(False)
    write.setblocking(False)
    signal.set_wakeup_fd(write.fileno())

    def drain():
        try:
            read.recv(64)
        except BlockingIOError:
            pass

    notifier = QSocketNotifier(read.fileno(), QSocketNotifier.Type.Read, window)
    notifier.activated.connect(drain)
    # The sockets live as long as the notifier that watches them.
    notifier.sockets = read, write

    def close():
        # A dialog may be in the middle of a print job: it is not closed from
        # here. The handler stays off, so the next Ctrl+C ends everything.
        if QApplication.activeModalWidget() is not None:
            print("Trimwerk: a dialog is open. Press Ctrl+C again to quit anyway.",
                  file=sys.stderr)
            return
        # Asks about unsaved changes. Ctrl+C during that question quits too.
        if not window.close():
            signal.signal(signal.SIGINT, interrupted)

    def interrupted(*_):
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        QTimer.singleShot(0, close)

    signal.signal(signal.SIGINT, interrupted)
