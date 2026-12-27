"""What Linux and Windows do differently, as far as it can be tried on either."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from tests.support import _TMP
from tools import jobs, publish, system


def test_the_installers_programs_are_found_beside_the_app():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        module = Path(folder, "app", "tools", "system.py")
        with patch.object(system, "__file__", str(module)):
            assert system._installation() is None and system._shipped_programs() == []
            for name in ("python/pythonw.exe", "programs/ghostscript/bin/gswin64c.exe",
                         "programs/libreoffice/program/soffice.com",
                         "programs/tesseract/tesseract.exe"):
                Path(folder, name).parent.mkdir(parents=True)
                Path(folder, name).touch()
            found = [Path(path).relative_to(Path(folder).resolve()).as_posix()
                     for path in system._shipped_programs()]
            assert found == ["programs/ghostscript/bin", "programs/tesseract",
                             "programs/libreoffice/program"], found


def test_a_python_program_from_the_installer_runs_on_its_own_python():
    """Its pip-made .exe would name a Python that only the build had."""
    with patch.object(system, "_installation", return_value=None):
        assert system.shipped_package_command("pypdf") is None     # a checkout
    with patch.object(system, "_installation", return_value=Path(_TMP)):
        assert system.shipped_package_command("no_such_package") is None
        command = system.shipped_package_command("pypdf")
    assert command[0] == sys.executable and command[-2:] == ["-m", "pypdf"], command


def test_stopping_a_program_also_stops_what_it_started():
    """LibreOffice works in a child of a child. Only Windows leaves it behind."""
    if not system.WINDOWS:
        return "skipped — only Windows leaves it behind"
    code = ("import subprocess, sys, time; "
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']); "
            "print(p.pid, flush=True); time.sleep(120)")
    parent = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    child = int(parent.stdout.readline())
    assert not system.process_is_gone(child)
    jobs._stop_process(parent)
    parent.stdout.close()
    deadline = time.monotonic() + 10
    while not system.process_is_gone(child) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert system.process_is_gone(child), "the child is still running"


def test_ocr_gets_a_folder_that_tesseract_can_read():
    """OCR failed for everyone whose Windows account has an umlaut in its name."""
    with tempfile.TemporaryDirectory(dir=_TMP) as shared, \
         patch.object(system, "WINDOWS", True), \
         patch.dict(os.environ, {"ProgramData": shared}):
        for name, expected in (("C:\\Users\\Jörg\\Temp", shared),
                               ("C:\\Users\\shop\\Temp", None)):
            with patch.object(system.tempfile, "gettempdir", return_value=name):
                assert system.plain_temp_dir() == expected, name
    assert system.plain_temp_dir() is None or system.WINDOWS


def test_the_newest_installed_version_is_searched_first():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        for version in ("gs9.56.1", "gs10.08.1", "gs10.4.0"):
            Path(folder, "gs", version, "bin").mkdir(parents=True)
        with patch.dict(os.environ, {"ProgramFiles": folder}, clear=True):
            found = [Path(path).parent.name for path in system._installed_programs()]
        assert found == ["gs10.08.1", "gs10.4.0", "gs9.56.1"], found


def test_a_file_that_is_open_for_a_moment_is_still_replaced():
    """On Windows a virus scanner or the page being drawn holds it that long."""
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        staged, target = os.path.join(folder, "staged"), os.path.join(folder, "target")
        Path(staged).write_text("new"); Path(target).write_text("old")
        real, refused = os.replace, []

        def busy(source, destination):
            if len(refused) < 3:
                refused.append(1)
                raise PermissionError(13, "in use")
            real(source, destination)

        with patch.object(publish, "WINDOWS", True), patch.object(publish.os, "replace", busy):
            publish.replace_file(staged, target)
        assert Path(target).read_text() == "new"

        Path(staged).write_text("newer")
        with patch.object(publish, "WINDOWS", True), \
             patch.object(publish.os, "replace", side_effect=PermissionError(13, "in use")), \
             patch.object(publish.time, "sleep"):
            try:
                publish.replace_file(staged, target)
            except PermissionError as error:
                assert target in str(error), error
            else:
                raise AssertionError("a locked file was reported as saved")
        assert Path(target).read_text() == "new" and Path(staged).read_text() == "newer"


def test_fonts_are_read_from_their_files_without_fontconfig():
    from tools.fonts import BUNDLED, _file_rows
    found = {}
    for name in ("Regular", "Bold", "BoldItalic"):
        (row,) = _file_rows(BUNDLED / f"LiberationMono-{name}.ttf")
        family, style, _, weight, slant, width, index, path = row
        assert (family, width, int(index)) == ("Liberation Mono", "100", 0), row
        assert os.path.samefile(path, BUNDLED / f"LiberationMono-{name}.ttf")
        found[style] = (weight == "200", slant != "0")
    assert found == {"Regular": (False, False), "Bold": (True, False),
                     "Bold Italic": (True, True)}, found


def test_a_missing_program_is_installed_the_way_this_linux_does_it():
    lines = {"pacman": "sudo pacman -S tesseract tesseract-data-deu",
             "apt": "sudo apt install tesseract-ocr tesseract-ocr-deu",
             "dnf": "sudo dnf install tesseract tesseract-langpack-deu",
             "zypper": "sudo zypper install tesseract-ocr tesseract-ocr-traineddata-german",
             "": "tesseract tesseract-data-deu"}
    with patch.object(system, "WINDOWS", False):
        for present, line in lines.items():
            with patch.object(system.shutil, "which",
                              lambda name, present=present: name if name == present else None):
                assert system.how_to_install("Tesseract",
                                             "tesseract tesseract-data-deu") == line
