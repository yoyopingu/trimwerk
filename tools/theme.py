"""
Every colour the application paints with, and the widgets that follow them.

The one source. There used to be four palettes: module constants in
tools/shell/style.py, a second set of literals inside _build_style, a third in
_THEME_COLOURS, and a fourth here — and the first two disagreed about what dark
blue means. Every colour is a token in TOKENS now; nothing restates it.

PALETTE gives the tokens the names two older vocabularies use:

  "shell"   what theme_color() answers with: the eight names the tool panels
            use (BG, SIDE, PANEL, ACC, TEXT, DIM, HOVER, LINE).
  "viewer"  what widgets paint with at run time — the page canvas, the
            thumbnail grids, the print preview. Exposed as _TV, which holds
            the tokens under their own names too. New code uses those.

_TV is the live viewer palette. It is mutated in place rather than rebound, so a
widget holding a reference sees the change; set_viewer_theme swaps its contents
and then re-styles every panel that registered itself with _register_themed. The
registry is weak, so a closed tab does not keep its panels alive.
"""
import logging
from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import QColor, QPainter
import weakref as _weakref


# The design's colours, named after what they are for. docs/redesign-template.html
# has the same names. To try another accent, change the four `acc…`/`soft…`
# lines here and nothing else.
#
# The greys are neutral on purpose: a tinted interface shifts how the colour of
# the page beside it is judged. In the dark theme the canvas is lighter than
# the panels, like the middle grey of a light table, for the same reason.
TOKENS = {
    "light": {
        # Surfaces: window border, panels, dialogs, behind the page, fields,
        # raised buttons; then what a surface turns under the pointer / finger.
        "frame": "#e6e6e3", "panel": "#fcfcfb", "chrome": "#f4f4f3",
        "canvas": "#dcdcda", "field": "#ffffff", "raise": "#ffffff",
        "hover": "#ebebe9", "press": "#e0e0dd", "frame_hover": "#d8d8d4",
        # Text: main, labels, hints, disabled; and on the window border.
        "ink": "#1d1d1c", "mid": "#5d5d5a", "low": "#70706c", "off": "#a7a7a5",
        "frame_mid": "#5d5d5a",
        # Lines: inside a panel, around panels and fields.
        "line": "#dededb", "edge": "#c9c9c5",
        # The accent: main action, active state, selection.
        "acc": "#0b6fa8", "acc_hover": "#095d8d", "on_acc": "#ffffff",
        "soft": "#deeef7", "soft_ink": "#074a71",
        # What went well, what to know, what to look at, what failed.
        "ok": "#2c7a43", "info": "#2176ae", "warn": "#9a5b00", "bad": "#b8322a",
        # The boxes on a sheet.
        "bleed": "#cc2f45", "trim": "#0a7d5a",
        # Greyscale view: found by Trimwerk, set by hand.
        "grey_found": "#7d7d79", "grey_hand": "#262625",
        "colour_found": "#6db0aa", "colour_hand": "#00726a",
        # Tool tiles in the four inks: tile and icon.
        "tile_c": "#d3ecf6", "ink_c": "#08628a", "tile_m": "#f8dbe8", "ink_m": "#a01d5b",
        "tile_y": "#f9ebb4", "ink_y": "#735700", "tile_k": "#dcdcd9", "ink_k": "#2b2b2a",
        # A selected page on the canvas.
        "pick": "#b9dbec", "pick_ink": "#074a71",
        # The thumb of a scrollbar, and what lies in a recess (switches).
        "thumb": "#a9a9a5", "recess": "#ebebe9",
    },
    "dark": {
        "frame": "#393937", "panel": "#454543", "chrome": "#454543",
        "canvas": "#7a7a7a", "field": "#373735", "raise": "#5d5d5a",
        "hover": "#545451", "press": "#63635f", "frame_hover": "#4c4c49",
        "ink": "#f6f6f4", "mid": "#cfcfcb", "low": "#b9b9b4", "off": "#888886",
        "frame_mid": "#c8c8c3",
        "line": "#575754", "edge": "#2f2f2d",
        "acc": "#5cbcec", "acc_hover": "#7accf3", "on_acc": "#0b2331",
        "soft": "#21404f", "soft_ink": "#bfe5f8",
        "ok": "#6cc487", "info": "#6db4e4", "warn": "#e6ad55", "bad": "#f08a80",
        "bleed": "#f0647a", "trim": "#45c79b",
        "grey_found": "#b5b5b1", "grey_hand": "#ffffff",
        "colour_found": "#5fa8a1", "colour_hand": "#45e0cf",
        "tile_c": "#373735", "ink_c": "#62c6ee", "tile_m": "#373735", "ink_m": "#f285b3",
        "tile_y": "#373735", "ink_y": "#ecc94e", "tile_k": "#373735", "ink_k": "#d5d5d1",
        "pick": "#2f5a70", "pick_ink": "#ffffff",
        "thumb": "#a5a5a1", "recess": "#373735",
    },
}

# The names the tool panels ask theme_color() for, and what each one is.
_SHELL_NAMES = {
    "BG": "chrome", "SIDE": "panel", "PANEL": "panel", "ACC": "acc",
    "TEXT": "ink", "DIM": "mid", "HOVER": "hover", "LINE": "line",
    "SELECTION": "soft",
}
# The names the viewer's widgets paint with, beside the tokens themselves.
_VIEWER_NAMES = {
    "viewer_bg": "canvas", "sidebar_bg": "panel", "panel_bg": "panel",
    "card_bg": "canvas", "input_bg": "field", "border": "edge",
    "input_brd": "edge", "text": "ink", "dim": "mid", "vdim": "low",
    "btn_bg": "raise", "btn_brd": "edge", "sel_bg": "soft",
    "splitter": "edge", "placeholder": "press", "divider": "line",
}

PALETTE = {
    theme: {
        "shell": {name: tokens[token] for name, token in _SHELL_NAMES.items()},
        "viewer": {**tokens, **{name: tokens[token]
                                for name, token in _VIEWER_NAMES.items()}},
    }
    for theme, tokens in TOKENS.items()
}

# Two things that do not follow the theme, because they do not describe the
# application. They describe what comes out of the printer: the preview panes
# paint a sheet of paper and the marks a blade will cut along, and paper is
# white and ink is black whether or not you like your screen dark.
#
# The two previews disagreed about white — the N-Up sheet was #f5f5f5 and the
# Crop/Scale sheet #ffffff, side by side in the same application.
PAPER = "#ffffff"
INK   = "#000000"

# What a colour means rather than where it sits, so these hold across both
# themes: each is a mid-tone chosen to stay legible on a near-black panel and
# on a white one. The greyscale report paints its legend and its rows from
# these, and a drag carrying a copy marks itself with `copy`.
STATUS = {
    "converted": "#3a8a3a",   # the page was turned grey
    "forced":    "#2176ae",   # …because you told it to, not because it looked grey
    "skipped":   "#e67e22",   # left alone
    "colour":    "#c0392b",   # still colour, and will be billed as colour
    "copy":      "#3a8a3a",   # the "+" on a drag that copies instead of moves
}

# What the search has found, drawn on the paper: the same in both themes too. The
# halo keeps the frame of the current one apart from a dark picture.
SEARCH = {"fill": "#ffd21f", "line": "#b98a00", "current": "#d13b00", "halo": "#ffffff"}

# The eight names that leave this module: theme_color() answers for these, and
# tool panels ask for them by name.
SHELL_KEYS = ("BG", "SIDE", "PANEL", "ACC", "TEXT", "DIM", "HOVER", "LINE")


def tokens(theme):
    """The design's colours for one theme; the stylesheet is built from these."""
    return TOKENS.get(theme, TOKENS["dark"])


def shell_colours(theme):
    """What theme_color() answers with, for one theme."""
    return PALETTE.get(theme, PALETTE["dark"])["shell"]


def viewer_colours(theme):
    """What the viewer's own widgets paint with, for one theme."""
    return PALETTE.get(theme, PALETTE["dark"])["viewer"]


# Kept as names because the viewer and several panels import them directly.
_DARK_TV  = viewer_colours("dark")
_LIGHT_TV = viewer_colours("light")
_TV: dict = dict(_LIGHT_TV)   # current live theme — mutated by set_viewer_theme()

_TOP_BTN_W = 132
_PREV_BTN  = (34, 26)

_DROP_THICKNESS = 7      # px across the slim axis
_DROP_HALO      = 4      # px of glow around the body


def _paint_drop_marker(p, x, y, length, horizontal=False):
    """Paint the drop slot. (x, y) is its top-left; `length` runs along the
    card edge it marks — the card height for a column of cards, the card width
    for a row."""
    w, h = (length, _DROP_THICKNESS) if horizontal else (_DROP_THICKNESS, length)
    body = QRectF(x, y, w, h)
    acc  = QColor(_TV['acc'])
    halo = QColor(acc); halo.setAlpha(70)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(halo)
    glow = body.adjusted(-_DROP_HALO, -_DROP_HALO, _DROP_HALO, _DROP_HALO)
    r_glow = min(glow.width(), glow.height()) / 2.0
    p.drawRoundedRect(glow, r_glow, r_glow)
    p.setBrush(acc)
    r_body = min(body.width(), body.height()) / 2.0
    p.drawRoundedRect(body, r_body, r_body)
    p.restore()


_theme_panels: list = []      # weakrefs to panels that have _apply_theme()


def _register_themed(panel) -> None:
    _theme_panels[:] = [r for r in _theme_panels if r() is not None]
    if not any(r() is panel for r in _theme_panels):
        _theme_panels.append(_weakref.ref(panel))


def set_viewer_theme(theme: str) -> None:
    """Update live theme colours and re-style all registered panels."""
    _TV.clear()
    # Match the shell's fallback for invalid or stale saved theme settings.
    _TV.update(_LIGHT_TV if theme == "light" else _DARK_TV)
    # A callback can create and register another themed widget. It must not
    # extend this iteration indefinitely or be discarded during cleanup.
    for ref in tuple(_theme_panels):
        obj = ref()
        if obj is not None:
            try:
                obj._apply_theme()
            except Exception:
                logging.exception(f"_apply_theme failed on {obj!r}")
    _theme_panels[:] = [ref for ref in _theme_panels if ref() is not None]
