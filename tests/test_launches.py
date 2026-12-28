"""Files opened together in the Windows Explorer arrive as one selection."""
import os
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from tools import system
from tools.shell import launches
from tests.support import MAIN

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# One start, as main.py and app.main() do it, without the window.
_START = '''
import sys, time
sys.path.insert(0, sys.argv[1])
from tools import system
if not system.WINDOWS:      # its check for a live process asks kernel32
    system.process_is_gone = lambda pid: False
system.WINDOWS = True
system.let_others_take_the_foreground = lambda: None
system.data_dir = lambda: sys.argv[2]
from tools.shell import launches
if launches.handed_over(sys.argv[3:]):
    print("HANDED OVER")
else:
    print("\\n".join(launches.collect(sys.argv[3:])))
'''


@contextmanager
def _on_windows():
    with tempfile.TemporaryDirectory() as folder, \
         patch.object(system, "WINDOWS", True), \
         patch.object(system, "process_is_gone", return_value=False), \
         patch.object(system, "let_others_take_the_foreground"), \
         patch.object(system, "data_dir", return_value=folder):
        paths = [os.path.join(folder, name) for name in ("Seite 2.pdf", "Seite 10.pdf")]
        for path in paths:
            open(path, "w").close()
        yield paths


def test_one_process_per_file_becomes_one_selection():
    with tempfile.TemporaryDirectory() as folder:
        paths = [os.path.join(folder, f"Blatt {n}.pdf") for n in range(1, 13)]
        for path in paths:
            open(path, "w").close()
        starts = [subprocess.Popen([sys.executable, "-c", _START, _REPO, folder, path],
                                   stdout=subprocess.PIPE, text=True, encoding="utf-8")
                  for path in reversed(paths)]
        answers = [start.communicate(timeout=60)[0].splitlines() for start in starts]
        opened = [answer for answer in answers if answer != ["HANDED OVER"]]
        assert opened == [paths], opened


def test_the_selection_is_sorted_as_the_explorer_lists_it():
    with _on_windows() as (two, ten):
        assert not launches.handed_over([ten])
        with patch.object(launches.os, "getpid", return_value=os.getpid() + 1):
            assert launches.handed_over([two])
        assert launches.collect([ten]) == [two, ten]


def test_the_wait_for_the_store_does_not_count_as_silence():
    with _on_windows() as (two, _ten):
        clock = [1000.0]
        real = launches._database

        @contextmanager
        def busy():
            clock[0] += 5       # the others were first
            with real() as base:
                yield base

        with patch.object(launches.time, "time", side_effect=lambda: clock[0]), \
             patch.object(launches, "_database", busy):
            launches._join(two)
        with real() as base:
            assert base.execute("SELECT at FROM launches").fetchall() == [(1005.0,)]


def test_a_file_opened_later_is_a_start_of_its_own():
    with _on_windows() as (two, ten):
        assert not launches.handed_over([two])
        assert launches.collect([two]) == [two]
        with patch.object(launches.os, "getpid", return_value=os.getpid() + 1):
            assert not launches.handed_over([ten])
            assert launches.collect([ten]) == [ten]


def test_a_collector_that_died_or_hangs_gets_no_more_files():
    for gone, age in ((True, 0), (False, launches._STALE + 1)):
        with _on_windows() as (two, ten):
            now = time.time()
            with patch.object(launches.time, "time", return_value=now - age):
                assert not launches.handed_over([two])
            with patch.object(launches.os, "getpid", return_value=os.getpid() + 1), \
                 patch.object(system, "process_is_gone", return_value=gone):
                assert not launches.handed_over([ten])


def test_an_unusable_store_still_opens_the_file():
    with _on_windows() as (two, _ten):
        with patch.object(launches, "_store", return_value=os.path.dirname(two)):
            assert not launches.handed_over([two])
            assert launches.collect([two]) == [two]


def test_linux_is_left_alone():
    with _on_windows() as (two, ten), patch.object(system, "WINDOWS", False), \
         patch.object(launches, "_database", side_effect=AssertionError):
        assert not launches.handed_over([two])
        assert launches.collect([two]) == [two]


def test_the_app_forwards_the_whole_selection():
    app = MagicMock()
    app.arguments.return_value = ["trimwerk", "one.pdf"]
    with patch.object(MAIN, "QApplication", return_value=app), \
         patch.object(MAIN, "install_qt_message_handler"), \
         patch.object(MAIN.AppStyle, "create"), \
         patch.object(MAIN, "install_number_field_behaviour"), \
         patch.object(MAIN.sys, "argv", ["trimwerk", "one.pdf"]), \
         patch.object(MAIN, "collect", return_value=["one.pdf", "two.pdf"]), \
         patch.object(MAIN, "_forward_to_running_instance", return_value=True) as forward:
        MAIN.main()
    forward.assert_called_once_with(["one.pdf", "two.pdf"])
