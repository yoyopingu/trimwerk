"""What Linux and Windows do differently, as far as it can be tried on either."""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from tests.support import _TMP
from tools import publish, system


def test_the_installers_programs_are_found_beside_the_app():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        module = Path(folder, "app", "tools", "system.py")
        with patch.object(system, "__file__", str(module)):
            assert system._installation() is None and system._shipped_programs() == []
            for name in ("python/pythonw.exe", "programs/ghostscript/bin/gswin64c.exe",
                         "programs/tesseract/tesseract.exe"):
                Path(folder, name).parent.mkdir(parents=True)
                Path(folder, name).touch()
            found = [Path(path).relative_to(Path(folder).resolve()).as_posix()
                     for path in system._shipped_programs()]
            assert found == ["programs/ghostscript/bin", "programs/tesseract"], found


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
