"""
Puts a selection of files back together that Windows has taken apart.

Several files marked in the Explorer and opened with Enter start Trimwerk once
per file, all at nearly the same time. The command in the registry cannot ask
for the whole selection. Each start then handed over its one file, and a
selection became a row of tabs instead of the merge preview.

The first start collects: the others leave their file with it and end before
they load anything large. It goes on loading meanwhile and asks for the list at
the last moment, so that waiting for the others costs next to nothing.

The meeting place is a small database, because it has to be right when twenty
processes write at once. Standard library only: this runs before Qt is loaded.
"""
import contextlib
import logging
import os
import re
import sqlite3
import time

from tools import system

# How long no further file may have arrived before the list counts as complete.
QUIET = 0.6
# A collector that takes longer than this has hung or crashed.
_STALE = 60


def _store():
    return os.path.join(system.data_dir(), "launches.db")


@contextlib.contextmanager
def _database():
    path = _store()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # isolation_level=None: the transactions are the ones written out below.
    base = sqlite3.connect(path, timeout=5, isolation_level=None)
    try:
        # Nothing in it outlives the start, so it need not survive a power cut.
        base.execute("PRAGMA synchronous=OFF")
        # Takes the lock at once. Reading first would let two become collector.
        base.execute("BEGIN IMMEDIATE")
        base.execute("CREATE TABLE IF NOT EXISTS launches (collector INTEGER, path TEXT, at REAL)")
        yield base
        base.execute("COMMIT")
    finally:
        base.close()        # rolls back what was not committed


def handed_over(arguments) -> bool:
    """True when another start opens this file and this process can end."""
    # The Explorer passes exactly one file. Anything else was typed.
    if not system.WINDOWS or len(arguments) != 1 or not os.path.isfile(arguments[0]):
        return False
    try:
        collector = _join(os.path.abspath(arguments[0]))
        if collector == os.getpid():
            return False
        # The collector brings the window to the front, and only a program that
        # was just started may allow that.
        system.let_others_take_the_foreground()
        return True
    except (OSError, sqlite3.Error):
        return False        # open it here, as if it were alone


def _join(path):
    """Add a file to the selection being collected. Returns who collects it."""
    with _database() as base:
        # Not before the lock is ours. On Windows the starts of a large selection
        # queue for it for over a second, and with the time they arrived at, the
        # collector saw silence and left while half of them were still waiting.
        now = time.time()
        base.execute("DELETE FROM launches WHERE collector = ? OR at NOT BETWEEN ? AND ?",
                     (os.getpid(), now - _STALE, now + 1))
        found = base.execute("SELECT collector FROM launches ORDER BY at DESC LIMIT 1").fetchone()
        collector = found[0] if found else os.getpid()
        if system.process_is_gone(collector):
            base.execute("DELETE FROM launches WHERE collector = ?", (collector,))
            collector = os.getpid()
        base.execute("INSERT INTO launches VALUES (?, ?, ?)", (collector, path, now))
    return collector


def collect(named):
    """The files of the whole selection, or `named` when there is no other."""
    if not system.WINDOWS or len(named) != 1:
        return named
    try:
        while True:
            with _database() as base:
                rows = base.execute("SELECT path, at FROM launches WHERE collector = ?",
                                    (os.getpid(),)).fetchall()
                left = max((at for _path, at in rows), default=0) + QUIET - time.time()
                if left <= 0 or left > QUIET + 1:      # the second: the clock was set back
                    # In the same transaction: a file that comes later finds no
                    # collector and is not left with one that has stopped looking.
                    base.execute("DELETE FROM launches WHERE collector = ?", (os.getpid(),))
                    break
            time.sleep(min(left, 0.1))
    except (OSError, sqlite3.Error):
        logging.warning("Could not collect the selected files", exc_info=True)
        return named
    # The processes overtake each other, so the order they arrive in is chance.
    # By name, and 2 before 10, is how the Explorer lists them.
    return sorted({path for path, _at in rows} | set(named), key=_by_name)


def _by_name(path):
    return [(int(part), "") if part.isdecimal() else (0, part)
            for part in re.split(r"(\d+)", path.casefold())]
