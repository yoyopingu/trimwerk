"""
What Linux and Windows do differently, outside printing.

Everything here answers the same question on both systems, so that the rest of
the code does not ask which one it runs on. Printing has its own places:
tools/printing/printers.py and the modules it names.

Imported before anything else, by the logging: standard library only.
"""
import os
import subprocess
import sys
from pathlib import Path

WINDOWS = sys.platform == "win32"


def data_dir():
    """Where Folio keeps its own files: log, colour profiles."""
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
        return os.path.join(base, "Folio")
    return os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "folio")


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
    if _installation() is not None:
        # The helpers Folio starts run on the Python that came with it. They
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
    """A button of Folio's own: without a name for it Windows files the window
    under Python. packaging/windows/folio.iss gives the shortcut the same name."""
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Folio.Folio")


def _installation():
    """The folder the installer made, or None when Folio runs from a checkout.

    It holds `app` (this code), `python` and `programs` side by side, see
    packaging/windows/build.py.
    """
    root = Path(__file__).resolve().parents[2]
    if (root / "programs").is_dir() and (root / "python" / "pythonw.exe").is_file():
        return root
    return None


def _shipped_programs():
    """Folders of the programs that come with the installer.

    First in the search: these versions are the tested ones.
    """
    root = _installation()
    if root is None:
        return []
    return sorted({str(exe.parent) for exe in (root / "programs").rglob("*.exe")})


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


def how_to_install(program, arch_package):
    """The line below "… not found"."""
    if WINDOWS:
        return {"Ghostscript": "https://ghostscript.com/releases/gsdnld.html",
                "Tesseract": "https://github.com/UB-Mannheim/tesseract/wiki",
                "LibreOffice": "https://www.libreoffice.org/download/"}.get(program, program)
    return f"sudo pacman -S {arch_package}"


def profile_dirs():
    """Where the system keeps colour profiles, most specific first."""
    own = os.path.join(data_dir(), "icc")
    if WINDOWS:
        root = os.environ.get("SystemRoot", r"C:\Windows")
        return [own, os.path.join(root, "System32", "spool", "drivers", "color")]
    return [own, "/usr/share/color/icc", "/usr/share/color/icc/colord"]
