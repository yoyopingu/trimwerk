"""
What Linux and Windows do differently, outside printing.

Everything here answers the same question on both systems, so that the rest of
the code does not ask which one it runs on. Printing has its own places:
tools/printing/printers.py and the modules it names.

Imported before anything else, by the logging: standard library only.
"""
import importlib.util
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WINDOWS = sys.platform == "win32"


def data_dir(name="Trimwerk"):
    """Where Trimwerk keeps its own files: log, colour profiles."""
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
        return os.path.join(base, name)
    return os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), name.lower())


def adopt_old_profiles():
    """Copy the colour profiles installed while the program was called Folio.

    Without them the PDF/X export would fall back to generic CMYK after the
    update. Copied under another name first: a copy cut short must not pass
    for a complete folder at the next start.
    """
    old, new = (os.path.join(data_dir(name), "icc") for name in ("Folio", "Trimwerk"))
    if not os.path.isdir(old) or os.path.exists(new):
        return
    part = new + ".part"
    try:
        shutil.rmtree(part, ignore_errors=True)
        shutil.copytree(old, part)
        os.replace(part, new)
    except OSError as error:
        logging.warning("Could not take over the colour profiles: %s", error)


def plain_temp_dir():
    """Where to put temporary files for a program that takes plain letters only.

    Tesseract on Windows cannot open a file below C:\\Users\\Łukasz, and below
    C:\\Users\\Müller it writes the path into its result in a way that ocrmypdf
    cannot read. Every user may create folders in ProgramData, and Python makes
    them private. None: the usual place will do.
    """
    if WINDOWS and not tempfile.gettempdir().isascii():
        shared = os.environ.get("ProgramData", "")
        if shared.isascii() and os.path.isdir(shared):
            return shared
    return None


def memory_kb():
    """(all, available) memory in KB, or None when the system does not say."""
    if WINDOWS:
        return _windows_memory_kb()
    found = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                name, _, value = line.partition(":")
                if name in ("MemTotal", "MemAvailable"):
                    found[name] = int(value.split()[0])
        return found["MemTotal"], found["MemAvailable"]
    except (OSError, ValueError, IndexError, KeyError):
        return None          # no procfs, or lines that do not parse


def _windows_memory_kb():
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in (
                "total", "available", "total_page", "available_page",
                "total_virtual", "available_virtual", "extended")]

    status = Status(length=ctypes.sizeof(Status))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return status.total // 1024, status.available // 1024


def process_is_gone(pid):
    """True only when no process has this number any more."""
    if WINDOWS:
        if not 0 < pid < 1 << 32:
            return False         # not a process number at all, so nothing is known
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
        handle = kernel.OpenProcess(0x101000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 87     # ERROR_INVALID_PARAMETER: no such process
        try:
            # A process that has ended keeps its number while anyone holds a
            # handle to it. Its handle is signalled then.
            return kernel.WaitForSingleObject(handle, 0) == 0
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except (OSError, OverflowError):
        return False
    return False


def let_others_take_the_foreground():
    """Windows lets only the program in front hand the front to another one.

    A second launch is in front for a moment. Without this the window that is
    already open would only blink in the taskbar when it is given the file.
    """
    if WINDOWS:
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(ctypes.c_ulong(-1).value)


# ── Programs ─────────────────────────────────────────────────────────────────

def prepare():
    """Once, at the start and before the first search for a program."""
    if not WINDOWS:
        return
    _hide_consoles()
    _own_taskbar_button()
    # LibreOffice tries to compute on the graphics card, and with some drivers it
    # crashes or never ends. For converting one file there is nothing to gain.
    os.environ.setdefault("SAL_DISABLE_OPENCL", "1")
    if _installation() is not None:
        # The helpers Trimwerk starts run on the Python that came with it. They
        # must not pick up packages of another Python on the same computer.
        os.environ["PYTHONNOUSERSITE"] = "1"
        for name in ("PYTHONHOME", "PYTHONPATH"):
            os.environ.pop(name, None)
    os.environ["PATH"] = os.pathsep.join(
        [*_shipped_programs(), os.environ.get("PATH", ""), *_installed_programs()])


def _hide_consoles():
    """Keep a black console window from flashing up at every Ghostscript run.

    In one place, because a call that forgets it looks fine from a console and
    only shows on the operator's screen.
    """
    start = subprocess.Popen.__init__

    def without_console(self, *args, creationflags=0, **kwargs):
        start(self, *args, creationflags=creationflags | subprocess.CREATE_NO_WINDOW,
              **kwargs)

    subprocess.Popen.__init__ = without_console


def _own_taskbar_button():
    """A button of Trimwerk's own: without a name for it Windows files the window
    under Python. packaging/windows/trimwerk.iss gives the shortcut the same name."""
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Trimwerk.Trimwerk")


def _installation():
    """The folder the installer made, or None when Trimwerk runs from a checkout.

    It holds `app` (this code), `python` and `programs` side by side, see
    packaging/windows/build.py.
    """
    root = Path(__file__).resolve().parents[2]
    if (root / "programs").is_dir() and (root / "python" / "pythonw.exe").is_file():
        return root
    return None


def _shipped_programs():
    """Folders of the programs that come with the installer.

    First in the search: these versions are the tested ones. Named rather than
    searched for: LibreOffice alone is thousands of files. It comes last, since
    its folder holds libraries that other programs have under the same name.
    """
    root = _installation()
    if root is None:
        return []
    return [str(folder) for folder in (root / "programs" / name for name in (
        "ghostscript/bin", "poppler/Library/bin", "tesseract", "libreoffice/program"))
        if folder.is_dir()]


def shipped_package_command(name):
    """How to run a Python program that came with the installer, or None.

    pip makes an .exe for such a program, but with the path of one particular
    Python inside. The installer's Python is somewhere else on every computer.
    """
    if _installation() is None or importlib.util.find_spec(name) is None:
        return None
    return [sys.executable, "-E", "-s", "-m", name]


def stop_children(pid):
    """End a program with everything it has started, on Windows.

    There a program that is ended leaves its children running. LibreOffice does
    its work in one, so a stopped conversion went on and kept its files open.
    """
    if WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       capture_output=True, timeout=10)


def _installed_programs():
    """Folders of programs that Windows installs without adding them to PATH.

    Searching is a few directory listings. The newest version comes first.
    """
    found = []
    for root in dict.fromkeys(filter(None, map(os.environ.get, (
            "ProgramW6432", "ProgramFiles", "ProgramFiles(x86)")))):
        for pattern in ("gs/gs*/bin", "LibreOffice*/program", "Tesseract-OCR",
                        "poppler*/Library/bin", "poppler*/bin"):
            found += sorted(map(str, Path(root).glob(pattern)), key=_version, reverse=True)
    return found


def _version(path):
    return [int(part) for part in "".join(
        c if c.isdigit() else " " for c in path).split()]


# The package managers install.sh knows, with their names for the Arch packages.
_MANAGERS = (("pacman", "sudo pacman -S"), ("apt", "sudo apt install"),
             ("dnf", "sudo dnf install"), ("zypper", "sudo zypper install"))
_SUSE_LANGUAGES = {"deu": "german", "eng": "english", "fra": "french",
                   "ita": "italian", "spa": "spanish"}


def _package(manager, arch):
    language = arch.removeprefix("tesseract-data-")
    if language != arch:
        if manager == "apt":
            return "tesseract-ocr-" + language.replace("_", "-")
        if manager == "dnf":
            return "tesseract-langpack-" + language
        if manager == "zypper":
            return "tesseract-ocr-traineddata-" + _SUSE_LANGUAGES.get(language, language)
    elif arch == "tesseract" and manager in ("apt", "zypper"):
        return "tesseract-ocr"
    return arch


def how_to_install(program, arch_package):
    """The line below "… not found"."""
    if WINDOWS:
        return {"Ghostscript": "https://ghostscript.com/releases/gsdnld.html",
                "Tesseract": "https://github.com/UB-Mannheim/tesseract/wiki",
                "LibreOffice": "https://www.libreoffice.org/download/"}.get(program, program)
    for manager, command in _MANAGERS:
        if shutil.which(manager):
            packages = " ".join(_package(manager, name) for name in arch_package.split())
            return f"{command} {packages}"
    return arch_package


def profile_dirs():
    """Where the system keeps colour profiles, most specific first."""
    own = os.path.join(data_dir(), "icc")
    if WINDOWS:
        root = os.environ.get("SystemRoot", r"C:\Windows")
        return [own, os.path.join(root, "System32", "spool", "drivers", "color")]
    return [own, "/usr/share/color/icc", "/usr/share/color/icc/colord"]
