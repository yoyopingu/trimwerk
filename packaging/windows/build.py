#!/usr/bin/env python3
"""
Builds the Windows installer: python3 packaging/windows/build.py

The result is dist/Trimwerk-Setup-<version>.exe. Works on Windows, and on Linux
with Wine in a graphical session. Needs an internet connection the first time,
7-Zip (`7z`) and pip.

`build.py install.exe` builds only the small install.exe at the top of the
repository, which downloads that installer from the GitHub releases.

What it installs is Trimwerk's source with a Python of its own beside it, not one
packed .exe. Trimwerk starts its helpers as `python -m tools.…`, which a packed
program cannot do, and virus scanners often take packed Python programs for
malware.

    Trimwerk/app        main.py, tools, plugins
    Trimwerk/python     Python with the packages of requirements.txt
    Trimwerk/programs   Ghostscript, Poppler, Tesseract, LibreOffice

tools/system.py finds the programs by this layout.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WORK = REPO / "build" / "windows"
DOWNLOADS = WORK / "downloads"
TRIMWERK = WORK / "Trimwerk"
WINDOWS = sys.platform == "win32"

_GITHUB = "https://github.com/"
# The standard files, which Linux distributions install too. The small "fast" ones
# read "4711" as "47/11" in tests/test_tools_misc.py.
_TESSDATA = _GITHUB + "tesseract-ocr/tessdata/raw/4.1.0/"

# Name, address and checksum. THIRD-PARTY.txt names the versions as well.
SOURCES = {
    "python.zip": (
        "https://www.nuget.org/api/v2/package/python/3.13.17",
        "dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5"),
    "ghostscript.exe": (
        _GITHUB + "ArtifexSoftware/ghostpdl-downloads/releases/download/gs10081/gs10081w64.exe",
        "e661bfbbbbbd3935a5b6f26dd5e5856e3b1434288178a1132be1cdd5fc28adb8"),
    "poppler.zip": (
        _GITHUB + "oschwartz10612/poppler-windows/releases/download/v26.09.0-0/"
        "Release-26.09.0-0.zip",
        "7a6f256a0ddf7536182246a5733331bf4677cbcc34f4663774947ad34556c8d0"),
    "tesseract.exe": (
        _GITHUB + "tesseract-ocr/tesseract/releases/download/5.5.6/"
        "tesseract-ocr-w64-setup-5.5.6.20261219.exe",
        "094084a2c183be3b2d834ae5e15a942ebb85695ea164b1364e50d650c931d7e8"),
    "deu.traineddata": (
        _TESSDATA + "deu.traineddata",
        "896b3b4956503ab9daa10285db330881b2d74b70d889b79262cc534b9ec699a4"),
    "eng.traineddata": (
        _TESSDATA + "eng.traineddata",
        "daa0c97d651c19fba3b25e81317cd697e9908c8208090c94c3905381c23fc047"),
    "osd.traineddata": (
        _TESSDATA + "osd.traineddata",
        "e19f2ae860792fdf372cf48d8ce70ae5da3c4052962fe22e9de1f680c374bb0e"),
    "libreoffice.msi": (
        "https://downloadarchive.documentfoundation.org/libreoffice/old/26.2.7.3/win/x86_64/"
        "LibreOffice_26.2.7.3_Win_x86-64.msi",
        "480fecf759fc6393bd614fbf43753eb95a8198fc1a065d41b727e3b664cd1e59"),
    "innosetup.exe": (
        _GITHUB + "jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe",
        "8a5a6711c3766a6e5fb74f280ba0e3551e719ce94538d901fdbd1f8f9920b3f0"),
}

# Qt is two thirds of the size, and most of it is for other kinds of programs.
QT_LIBRARIES = {"Core", "Gui", "Widgets", "Network", "PrintSupport", "Svg"}
QT_MODULES = {"QtCore", "QtGui", "QtWidgets", "QtNetwork", "QtPrintSupport", "QtSvg", "sip"}
QT_PLUGINS = {"platforms", "styles", "imageformats", "iconengines"}
# Of Python's own library: what only a developer uses.
PYTHON_WITHOUT = ("ensurepip", "idlelib", "test", "tkinter", "turtledemo", "venv", "pydoc_data")
RUNTIME = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll")


def fetch(name):
    """The downloaded file, checked every time and not only on arrival."""
    address, checksum = SOURCES[name]
    path = DOWNLOADS / name
    if not path.exists():
        print("  downloading", name, flush=True)
        DOWNLOADS.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        request = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request) as answer, part.open("wb") as out:
            shutil.copyfileobj(answer, out)
        part.replace(path)
    found = hashlib.sha256(path.read_bytes()).hexdigest()
    if found != checksum:
        sys.exit(f"{path} is not the file that was tested:\n  {found}\n  {checksum}")
    return path


def unpack(name, folder):
    """Every kind of archive here, without running any of the installers."""
    folder.mkdir(parents=True)
    subprocess.run(["7z", "x", "-y", "-bso0", "-bsp0", f"-o{folder}", str(fetch(name))],
                   check=True)
    return folder


def on_windows(command, **options):
    """Run a Windows program; on Linux with Wine, in a prefix of our own."""
    environment = dict(os.environ)
    if not WINDOWS:
        command = ["wine", *command]
        environment.update(WINEPREFIX=str(WORK / "wine"), WINEDEBUG="-all",
                           WINEDLLOVERRIDES="winemenubuilder.exe=d;mscoree=d;mshtml=d")
    return subprocess.run([str(part) for part in command], env=environment,
                          check=True, **options)


def windows_path(path):
    """How a Windows program running here is told about a file."""
    return str(path) if WINDOWS else "Z:" + str(path).replace("/", "\\")


def app():
    target = TRIMWERK / "app"
    unwanted = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(REPO / "tools", target / "tools", ignore=unwanted)
    # Empty, and not copied: git keeps no empty folder, and plugins somebody
    # tries out in this checkout are nobody else's business.
    (target / "plugins").mkdir()
    for name in ("main.py", "LICENSE", "README.md"):
        shutil.copy2(REPO / name, target)
    shutil.copy2(HERE / "THIRD-PARTY.txt", TRIMWERK)
    icon(TRIMWERK / "trimwerk.ico")


def icon(path):
    """The window icon as a file. The programme draws it, so it is drawn here."""
    code = ("import sys; from PyQt6.QtWidgets import QApplication; "
            "from tools.shell.style import app_icon; a = QApplication([]); "
            "[app_icon(n).pixmap(n, n).save(f'{sys.argv[1]}/{n}.png') "
            "for n in (16, 24, 32, 48, 64, 256)]")
    pictures = WORK / "icon"
    pictures.mkdir()
    subprocess.run([sys.executable, "-c", code, str(pictures)], cwd=REPO, check=True,
                   env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
    from PIL import Image
    sizes = [Image.open(pictures / f"{n}.png") for n in (256, 64, 48, 32, 24, 16)]
    sizes[0].save(path, sizes=[image.size for image in sizes], append_images=sizes[1:])


def python():
    target = TRIMWERK / "python"
    shutil.move(unpack("python.zip", WORK / "python") / "tools", target)
    for name in ("include", "libs", "Scripts", "Tools"):
        shutil.rmtree(target / name, ignore_errors=True)
    library = target / "Lib"
    for name in PYTHON_WITHOUT:
        shutil.rmtree(library / name, ignore_errors=True)
    packages = library / "site-packages"
    shutil.rmtree(packages)
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--no-deps",
                    "--disable-pip-version-check", "--no-compile",
                    "--cache-dir", str(DOWNLOADS / "pip"),
                    "--platform", "win_amd64", "--python-version", "3.13",
                    "--only-binary", ":all:", "--target", str(packages),
                    "-r", str(HERE / "requirements.txt")], check=True)
    shutil.rmtree(packages / "bin", ignore_errors=True)
    qt(packages / "PyQt6")
    # Compiled now, or the first start would take several seconds longer. By
    # content: the installer does not keep the time of a file exactly.
    on_windows([target / "python.exe", "-E", "-s", "-m", "compileall", "-q", "-j", "0",
                "--invalidation-mode", "unchecked-hash",
                windows_path(library), windows_path(TRIMWERK / "app" / "tools")])


def qt(folder):
    for path in folder.iterdir():
        if path.suffix in (".pyd", ".pyi") and path.name.split(".")[0] not in QT_MODULES:
            path.unlink()
        elif path.name in ("bindings", "lupdate", "uic"):
            shutil.rmtree(path)
    root = folder / "Qt6"
    for name in ("qml", "qsci", "translations"):
        shutil.rmtree(root / name, ignore_errors=True)
    for path in (root / "bin").iterdir():
        name = path.stem
        if name.startswith("Qt6") and name[3:] not in QT_LIBRARIES or \
                name.startswith(("av", "sw", "opengl32sw")):
            path.unlink()
    for path in (root / "plugins").iterdir():
        if path.name not in QT_PLUGINS:
            shutil.rmtree(path)


def programs():
    target = TRIMWERK / "programs"
    target.mkdir()

    poppler = next(unpack("poppler.zip", WORK / "poppler").iterdir())
    shutil.copytree(poppler / "Library" / "bin", target / "poppler" / "Library" / "bin")
    shutil.copytree(poppler / "share", target / "poppler" / "share")

    source = unpack("ghostscript.exe", WORK / "ghostscript")
    for name in ("bin", "lib", "Resource", "iccprofiles"):
        shutil.copytree(source / name, target / "ghostscript" / name)
    shutil.copy2(source / "doc" / "COPYING", target / "ghostscript")
    # Its installer would put the C++ runtime into the system, for which it
    # needs an administrator. Beside the program it needs nobody.
    for name in RUNTIME:
        shutil.copy2(poppler / "Library" / "bin" / name, target / "ghostscript" / "bin")

    source = unpack("tesseract.exe", WORK / "tesseract")
    tesseract = target / "tesseract"
    shutil.copytree(source / "tessdata", tesseract / "tessdata",
                    ignore=shutil.ignore_patterns("*.jar"))
    for path in source.iterdir():
        if path.suffix == ".dll" or path.name == "tesseract.exe":
            shutil.copy2(path, tesseract)
    shutil.copy2(source / "doc" / "LICENSE", tesseract)
    for name in ("deu", "eng", "osd"):
        shutil.copy2(fetch(name + ".traineddata"), tesseract / "tessdata")


def libreoffice():
    """Unpacked, not installed: its own setup needs an administrator."""
    source = WORK / "libreoffice"
    on_windows(["msiexec", "/a", windows_path(fetch("libreoffice.msi")), "/qn",
                "TARGETDIR=" + windows_path(source)])
    # Wine puts it into a folder "LibreOffice", Windows straight into `source`.
    office = next((path.parents[1] for path in source.rglob("soffice.exe")
                   if (path.parents[1] / "share" / "gallery").is_dir()), None)
    if office is None:
        sys.exit("LibreOffice was not unpacked as expected:\n" + "\n".join(
            sorted(str(path.relative_to(source)) for depth in ("*", "*/*", "*/*/*")
                   for path in source.glob(depth))[:200]))
    program, share = office / "program", office / "share"
    # Its setup puts these two into the system. LibreOffice also looks for both
    # beside itself. Among the fonts are Carlito and Caladea, as wide as Calibri
    # and Cambria: without them and without Microsoft Office lines break elsewhere.
    shutil.copytree(source / "Fonts", share / "fonts" / "truetype", dirs_exist_ok=True)
    for path in (source / "System64").glob("*.dll"):
        shutil.copy2(path, program)

    # Trimwerk only converts files with it, without a window. What goes is help,
    # languages of the menus, pictures and helpers nobody can start from there.
    # Its Python stays: without it not even a letter is converted.
    for folder in (share / "gallery", program / "shlxthdl",
                   *(path for path in share.glob("extensions/*")
                     if not path.name.startswith("dict-"))):
        shutil.rmtree(folder)
    for path in (program / "resource").iterdir():
        if path.name != "de":
            shutil.rmtree(path)
    # The style sheets of the help are read at every start.
    help_text, office_help = office / "help", WORK / "libreoffice-help"
    shutil.rmtree(office_help, ignore_errors=True)
    help_text.rename(office_help)
    help_text.mkdir()
    for path in office_help.glob("*.xsl"):
        shutil.copy2(path, help_text)
    unwanted = [path for path in (share / "config").glob("images_*.zip")
                if "colibre" not in path.name]
    unwanted += [path for path in program.glob("*.exe")
                 if path.name not in ("soffice.exe", "xpdfimport.exe")]
    unwanted += [path for path in (share / "registry" / "res").glob("*.xcd")
                 if not path.stem.endswith(("_de", "-de", "_en-US", "-en-US"))]
    # Spelling and synonyms change nothing on the page. Hyphenation does.
    unwanted += [path for path in (share / "extensions").rglob("*")
                 if path.suffix in (".aff", ".dat", ".idx")
                 or path.suffix == ".dic" and not path.name.startswith("hyph")]
    for path in unwanted:
        path.unlink()
    if office == source:
        # What the setup would have put into the system lies beside it here.
        for folder in ("Fonts", "System", "System64"):
            shutil.rmtree(source / folder, ignore_errors=True)
        for path in source.glob("*.msi"):
            path.unlink()
    shutil.move(office, TRIMWERK / "programs" / "libreoffice")


def inno_setup():
    compiler = WORK / "innosetup"
    if not (compiler / "ISCC.exe").exists():
        on_windows([fetch("innosetup.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                    "/PORTABLE=1", "/CURRENTUSER", "/DIR=" + windows_path(compiler)])
    return compiler / "ISCC.exe"


def install_exe():
    shutil.rmtree(WORK / "icon", ignore_errors=True)
    WORK.mkdir(parents=True, exist_ok=True)
    picture = WORK / "install.ico"
    icon(picture)
    on_windows([inno_setup(), "/Qp", "/DIcon=" + windows_path(picture),
                "/DOutput=" + windows_path(REPO), windows_path(HERE / "install.iss")])
    return REPO / "install.exe"


def formats():
    """What the finished app opens, for the installer to register with Windows.

    Asked there and not here: Pillow and LibreOffice decide, and this computer
    may have others."""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); "
            "from tools import system; system.prepare(); "
            "import shutil; assert shutil.which('soffice'), 'LibreOffice was not found'; "
            "from tools.input_formats import ALL_EXTS; print(*sorted(ALL_EXTS))")
    answer = on_windows([TRIMWERK / "python" / "python.exe", "-B", "-E", "-s", "-c", code,
                         windows_path(TRIMWERK / "app")], stdout=subprocess.PIPE, text=True)
    path = WORK / "formats.txt"
    path.write_text("\n".join(answer.stdout.split()) + "\n", encoding="ascii")
    return path


def installer(version):
    output = REPO / "dist"
    on_windows([inno_setup(), "/Qp", f"/DVersion={version}",
                "/DSource=" + windows_path(TRIMWERK), "/DOutput=" + windows_path(output),
                "/DFormats=" + windows_path(formats()),
                windows_path(HERE / "trimwerk.iss")])
    return output / f"Trimwerk-Setup-{version}.exe"


def main():
    if not shutil.which("7z") or not (WINDOWS or shutil.which("wine")):
        sys.exit("Needs 7-Zip (7z) in the PATH, and on Linux also Wine.")
    sys.path.insert(0, str(REPO))
    from tools.version import VERSION

    if sys.argv[1:] == ["install.exe"]:
        print(install_exe())
        return
    for name in ("Trimwerk", "icon", "python", "poppler", "ghostscript", "tesseract",
                 "libreoffice"):
        shutil.rmtree(WORK / name, ignore_errors=True)
    TRIMWERK.mkdir(parents=True)
    for step in (app, programs, libreoffice, python):
        print(step.__name__, flush=True)
        step()
    print("installer", flush=True)
    path = installer(VERSION)
    print(f"{path}  ({path.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
