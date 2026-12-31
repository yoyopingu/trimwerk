"""
Persisted preferences. The window over them is tools/shell/settings_window.py.
"""
import os

from PyQt6.QtCore import QSettings
from tools.system import memory_kb

RECENT_FILES = 10

DISPLAY_CHOICES = {
    "text": ("Aus", "Bildschirm", "LCD-Monitor"),
    "layout": ("Automatisch", "Einzelseite", "Fortlaufend", "Zwei Seiten", "Zwei Seiten fortlaufend"),
    "zoom": ("Automatisch", "Ganze Seite", "Seitenbreite", "Sichtbarer Bereich",
             "50 %", "75 %", "100 %", "125 %", "150 %", "200 %", "400 %"),
    "overprint": ("Nie", "Nur PDF/X", "Automatisch", "Immer"),
    "blend": ("Arbeitsfarbraum RGB", "Arbeitsfarbraum CMYK"),
}
DISPLAY_DEFAULTS = {
    "weights": True, "thin": True, "paths": True, "images": True,
    "text": "Bildschirm", "fonts": True, "layout": "Einzelseite", "zoom": "Ganze Seite",
    "custom": False, "dpi": 96, "large": True, "grid": False, "logical": True,
    "size": True, "overprint": "Nur PDF/X", "blend": "Arbeitsfarbraum RGB",
    "smooth": True, "accelerate": True,
}


def _total_ram_kb() -> int:
    """Total physical RAM in KB, or 4 GB when the system does not say."""
    memory = memory_kb()
    return memory[0] if memory else 4 * 1024 * 1024


def _ram_cache_bytes(percent: int) -> int:
    """The memory this app may keep rendered pages in, from a share of RAM."""
    return max(64 * 1024 * 1024, _total_ram_kb() * 1024 * percent // 100)


def _thumb_cache_bytes(percent: int) -> int:
    """Of that, the thumbnails' share.

    Capped: a thumbnail is a couple of hundred kilobytes and there are only
    ever a few hundred worth keeping, so past a point more of them buys
    nothing and the rest belongs to whole pages — which is what "how many
    pages stay rendered" means.
    """
    return min(256 * 1024 * 1024, _ram_cache_bytes(percent) // 4)


def _full_page_cache_bytes(percent: int) -> int:
    """And the rest, for whole rendered pages."""
    return _ram_cache_bytes(percent) - _thumb_cache_bytes(percent)


def _ram_percent_to_gb(percent: int) -> float:
    """Convert a RAM-% to the equivalent GB."""
    return _total_ram_kb() * percent / 100 / (1024 * 1024)


def _bounded_setting(settings, key, default, minimum, maximum):
    """Keep edited or damaged preferences within the range the UI accepts."""
    raw = settings.value(key, default)
    if isinstance(raw, bool) or not isinstance(raw, (str, int)):
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if minimum <= value <= maximum else default


def adopt_old_settings():
    """Take over what was saved while the program was called Folio.

    Once, and only into an empty store. The old one stays as it is, so that an
    older version still finds its settings.
    """
    old, new = QSettings("Folio", "Folio"), QSettings("Trimwerk", "Trimwerk")
    for store in (old, new):
        store.setFallbacksEnabled(False)
    if new.allKeys():
        return
    for key in old.allKeys():
        new.setValue(key, old.value(key))
    new.sync()


class AppSettings:
    """Singleton wrapper around QSettings — persists across restarts."""
    _inst = None

    @classmethod
    def get(cls):
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self):
        self._qs = QSettings("Trimwerk", "Trimwerk")

    # Appearance
    def theme(self) -> str:
        return self._qs.value("appearance/theme", "light")

    def set_theme(self, val: str):
        self._qs.setValue("appearance/theme", val)

    def display_options(self):
        options = {}
        for key, default in DISPLAY_DEFAULTS.items():
            value = self._qs.value("display/" + key, default, type=type(default))
            options[key] = value if value in DISPLAY_CHOICES.get(key, (value,)) else default
        options["dpi"] = _bounded_setting(self._qs, "display/dpi", 96, 36, 600)
        return options

    def set_display_options(self, options):
        for key, value in options.items():
            self._qs.setValue("display/" + key, value)

    # Performance
    # Rendering speed preset: "balanced" | "fast" | "max"
    def prerender(self) -> bool:
        return self._qs.value("performance/prerender", True, type=bool)

    def set_prerender(self, val: bool):
        self._qs.setValue("performance/prerender", bool(val))

    def ram_percent(self) -> int:
        return _bounded_setting(self._qs, "performance/ram_percent", 25, 5, 80)

    def set_ram_percent(self, val: int):
        self._qs.setValue("performance/ram_percent", int(val))

    # Prepress — the shop's press, set once rather than per job
    def pdfx_condition(self) -> str:
        """The output condition the PDF/X export separates against.

        Stored as the profile's label. An empty value means "whatever the
        table lists first", which is the generic entry.
        """
        return self._qs.value("prepress/pdfx_condition", "")

    def set_pdfx_condition(self, val: str):
        self._qs.setValue("prepress/pdfx_condition", val)

    def pdfx_standard(self) -> str:
        """Which PDF/X profile to write: "x4" or "x3".

        X-4 by default. X-3 has to flatten transparency, which rasterises the
        affected pages — slower, larger, and vector artwork stops being vector.
        X-3 is here for a RIP too old to accept X-4, not as a preference.
        """
        return self._qs.value("prepress/pdfx_standard", "x4")

    def set_pdfx_standard(self, val: str):
        self._qs.setValue("prepress/pdfx_standard", val)

    def pdfx_image_dpi(self) -> int:
        """Images above this are downsampled on export, and any page that has
        to be flattened is rendered at it.

        600 rather than the 300 a press images at, because this number does
        double duty: it is also the resolution transparency is flattened to,
        and flattening is the one step that turns vector artwork into pixels.
        300 is enough for a photograph and visibly soft for a flattened logo
        or a hairline. The cost of the extra detail is size and time, both of
        which the operator can trade back here.
        """
        return _bounded_setting(self._qs, "prepress/pdfx_image_dpi", 600, 72, 2400)

    def set_pdfx_image_dpi(self, val: int):
        self._qs.setValue("prepress/pdfx_image_dpi", int(val))

    # General
    def close_action(self) -> str:
        action = self._qs.value("general/close_action", "ask")
        return action if action in ("save", "discard") else "ask"

    def set_close_action(self, action: str):
        self._qs.setValue("general/close_action", action)

    def reopen_last(self) -> bool:
        return self._qs.value("general/reopen_last", False, type=bool)

    def set_reopen_last(self, val: bool):
        self._qs.setValue("general/reopen_last", bool(val))

    def window_geometry(self):
        return self._qs.value("window/geometry")

    def set_window_geometry(self, val):
        self._qs.setValue("window/geometry", val)

    def recent_files(self) -> list:
        """The files opened last, the newest first."""
        value = self._qs.value("general/recent_files", [])
        if isinstance(value, str):      # QSettings stores one entry as a string
            value = [value]
        return [path for path in value or [] if isinstance(path, str) and path][:RECENT_FILES]

    def add_recent_file(self, path):
        path = os.path.abspath(path)
        self._qs.setValue("general/recent_files",
                          [path] + [p for p in self.recent_files() if p != path][:RECENT_FILES - 1])

    def clear_recent_files(self):
        self._qs.remove("general/recent_files")

    def last_file(self) -> str:
        return self._qs.value("general/last_file", "")
