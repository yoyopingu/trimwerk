"""Does the installed Trimwerk work? Run by its own Python, after the setup:

    %LOCALAPPDATA%\\Programs\\Trimwerk\\python\\python.exe -E -s packaging\\windows\\try_setup.py

GitHub does this before it publishes a release (.github/workflows/tests.yml).
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
APP = Path(sys.executable).parents[1] / "app"
sys.path.insert(0, str(APP))


def main():
    folder = Path(tempfile.mkdtemp())
    os.environ["TRIMWERK_LOG_DIR"] = str(folder)
    from tools import system
    system.prepare()
    import tools.app  # noqa: F401  # everything the window needs can be loaded
    assert Path(system.__file__).is_relative_to(APP), system.__file__
    for name in ("soffice", "tesseract", "pdftoppm"):
        found = shutil.which(name)
        assert found and Path(found).is_relative_to(APP.parent), f"{name}: {found}"

    # One conversion goes through Python, Ghostscript, pikepdf and pdfium.
    import pikepdf
    from tools.ghostscript import ghostscript_binary
    from tools.jobs import null_progress
    from tools.panels.grayscale import _grey_vector
    from tools.pure_black import prints_black_only
    source, target = str(folder / "red.pdf"), str(folder / "grey.pdf")
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(200, 200))
        pdf.pages[0].obj.Contents = pikepdf.Stream(pdf, b"1 0 0 rg 20 20 90 90 re f")
        pdf.save(source)
    program = ghostscript_binary()
    assert program and Path(program).is_relative_to(APP.parent), program
    _grey_vector(program, source, target, {0}, 1, null_progress())
    with pikepdf.open(target) as pdf:
        assert prints_black_only(pdf.pages[0])
    print("The installed Trimwerk works.")
    sys.stdout.flush()
    os._exit(0)             # like tests/run.py: Qt may fall over while it is taken down


if __name__ == "__main__":
    main()
