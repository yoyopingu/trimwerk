"""
Trimwerk — Internationalization
Supported: de (Deutsch), en (English)

Usage:
    from tools.i18n import tr, get_language, load_language, set_language
    label = tr("Speichern")   # → "Save" in English mode
"""
import logging

try:
    from PyQt6.QtCore import QLocale, QSettings
except ImportError:
    QLocale = None
    QSettings = None

from tools.i18n_en import _EN

_LOG = logging.getLogger("tools.i18n")
_CURRENT_LANG: str = "de"
# Cap distinct missing strings remembered so accidental dynamic arguments
# (file names etc.) can never grow this set without bound.
_MISSING_WARNED: set[str] = set()


def load_language() -> None:
    """Read persisted language from QSettings. Call once at startup."""
    global _CURRENT_LANG
    if QSettings is None:
        return
    lang = QSettings("Trimwerk", "Trimwerk").value("locale/language", "de")
    _CURRENT_LANG = lang if lang in ("de", "en") else "de"
    if QLocale is not None:
        # Qt's default QLocale follows the OS unless told otherwise — without
        # this an English session on a German OS still formats/parses 1,5.
        QLocale.setDefault(QLocale("de_DE") if _CURRENT_LANG == "de" else QLocale("en_US"))


def get_language() -> str:
    return _CURRENT_LANG


def saved_language() -> str:
    """The language of the next launch, which may differ from this session's."""
    lang = QSettings("Trimwerk", "Trimwerk").value("locale/language", "de") if QSettings else "de"
    return lang if lang in ("de", "en") else "de"


def set_language(lang: str) -> None:
    """Save the next launch's language without mixing languages in this session.

    Intentionally leaves `QLocale.setDefault` alone too: changing number locale
    here while strings stay in the session's language would mix the two."""
    lang = lang if lang in ("de", "en") else "de"
    if QSettings is None:
        return
    s = QSettings("Trimwerk", "Trimwerk")
    s.setValue("locale/language", lang)
    s.sync()


_GERMAN_KEYS = (("Ctrl", "Strg"), ("Shift", "Umschalt"), ("Del", "Entf"), ("Enter", "Eingabe"),
                ("Space", "Leertaste"), ("PgUp", "Bild ↑"), ("PgDn", "Bild ↓"),
                ("Home", "Pos1"), ("End", "Ende"))


def key_text(keys: str) -> str:
    """"Ctrl+S" as it is written on the keyboard of the interface language. Qt
    would need its own translation files for that, which are not loaded."""
    if _CURRENT_LANG == "de":
        for english, german in _GERMAN_KEYS:
            keys = keys.replace(english, german)
    return keys


def N_(text: str) -> str:
    """Marks a German source string inside a dynamic table for _EN coverage checks; still pass the value through tr() where shown."""
    return text


def tr(text: str) -> str:
    """Return translated string; falls back to the original (German) text."""
    if _CURRENT_LANG == "de" or not text:
        return text
    if text in _EN:
        return _EN[text]
    if text not in _MISSING_WARNED and len(_MISSING_WARNED) < 500:
        _MISSING_WARNED.add(text)
        _LOG.warning("missing English translation for %r", text)
    return text


# ── English translations (key = German source string) ─────────────────────────
