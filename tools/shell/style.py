"""
How the application looks: the palette, the two stylesheets built from it,
the theme switch, and the window icon.
"""
import pathlib
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt, QPointF
from PyQt6.QtGui import (QPixmap, QPainter, QPainterPath, QColor, QPen, QIcon)
from tools.theme import SHELL_KEYS, set_viewer_theme, shell_colours, tokens

# The signs a stylesheet can only take from a file: which drawing of
# tools/icons.py, in which colour, how bold. packaging/draw_images.py draws them.
IMAGE_DIR = pathlib.Path(__file__).resolve().parent / "images"
IMAGES = {
    "tick": ("tick", "on_acc", 3.4), "tick-off": ("tick", "off", 3.4),
    "down": ("down", "mid", 2.4), "down-off": ("down", "off", 2.4),
    "up": ("up", "mid", 2.4), "up-off": ("up", "off", 2.4),
}


def _build_style(dark: bool) -> str:
    """The stylesheet for one theme, from the tokens in tools/theme.py."""
    theme = "dark" if dark else "light"
    c = tokens(theme)

    def image(name):
        return f'url("{(IMAGE_DIR / f"{name}-{theme}.png").as_posix()}")'

    return f"""
* {{
    font-family: 'Inter', 'Noto Sans', 'Segoe UI', 'DejaVu Sans', sans-serif;
    font-size: 13px;
}}
QMainWindow, QWidget {{
    background: {c["chrome"]};
    color: {c["ink"]};
}}
QLabel {{ color: {c["ink"]}; background: transparent; }}
QLabel#dimLabel {{ color: {c["mid"]}; font-size: 12px; }}
QLabel#sectionLabel {{ color: {c["ink"]}; font-weight: 600; }}
QLabel:disabled, QLabel#dimLabel:disabled {{ color: {c["off"]}; }}

/* ── Title bar ──────────────────────────────────────────── */
QWidget#titleBar {{
    background: {c["frame"]};
    border: none;
}}
QMenu {{
    background: {c["panel"]}; color: {c["ink"]};
    border: 1px solid {c["edge"]};
    border-radius: 6px;
    padding: 5px;
}}
QMenu::item {{ padding: 7px 28px 7px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background: {c["hover"]}; }}
QMenu::item:disabled {{ color: {c["off"]}; background: transparent; }}
QMenu::separator {{ height: 1px; background: {c["line"]}; margin: 5px 8px; }}
QToolButton#flatIcon, QToolButton#mainMenu, QToolButton#documentTabOpen,
QToolButton#documentTabClose {{
    background: transparent; border: 1px solid transparent; border-radius: 6px;
}}
QToolButton#flatIcon {{ color: {c["mid"]}; font-size: 12px; }}
QToolButton#flatIcon:hover {{ background: {c["hover"]}; }}
QWidget#optionsColumn {{
    background: {c["panel"]}; border-right: 1px solid {c["edge"]};
}}
QWidget#optionsColumn QScrollArea, QWidget#optionsBody, QWidget#manageInterval {{
    background: {c["panel"]};
}}
QPushButton#menuButton {{
    background: {c["raise"]}; color: {c["ink"]}; border: 1px solid {c["edge"]};
    border-radius: 6px; padding: 0 10px; min-height: 30px; text-align: left;
}}
QPushButton#menuButton:hover {{ background: {c["hover"]}; }}
QPushButton#menuButton:focus {{ border-color: {c["acc"]}; }}
QPushButton#menuButton:disabled {{ background: transparent; color: {c["off"]}; }}
QWidget#managePageActions {{
    background: {c["panel"]}; border: 1px solid {c["edge"]}; border-radius: 8px;
}}
QToolButton#framedIcon {{
    background: {c["raise"]}; border: 1px solid {c["edge"]}; border-radius: 6px;
}}
QToolButton#framedIcon:hover {{ background: {c["hover"]}; }}
QToolButton#framedIcon:checked {{ background: {c["soft"]}; border-color: {c["acc"]}; }}
QToolButton#framedIcon:focus {{ border-color: {c["acc"]}; }}
QToolButton#framedIcon:disabled {{ background: transparent; }}
QLabel#reportVerdict {{ font-size: 16px; font-weight: 600; }}
QPushButton#findingTitle {{
    background: transparent; border: none; padding: 0; min-height: 18px;
    text-align: left; color: {c["ink"]}; font-weight: 600;
}}
QPushButton#findingTitle:hover, QPushButton#findingTitle:focus {{ color: {c["acc"]}; }}
QPushButton#pageChip {{
    background: {c["raise"]}; color: {c["ink"]}; border: 1px solid {c["edge"]};
    border-radius: 6px; padding: 0; min-height: 24px; font-size: 12px;
}}
QPushButton#pageChip:hover {{ background: {c["hover"]}; }}
QPushButton#pageChip:focus {{ border-color: {c["acc"]}; }}
QPushButton#pageChip:checked {{
    background: {c["soft"]}; color: {c["soft_ink"]}; border-color: {c["acc"]};
}}
QPushButton#pageChip:disabled {{ background: transparent; color: {c["off"]}; }}
QLabel#scaleNote {{ color: {c["bad"]}; font-size: 12px; font-weight: 600; }}
QLabel#layoutProblem {{
    background: rgba(217,32,32,36); color: {c["ink"]};
    border: 1px solid rgb(217,32,32); border-radius: 6px; padding: 7px 9px;
}}
QWidget#subOption {{ background: transparent; }}
QWidget#greyGrid {{ background: {c["canvas"]}; }}
QToolButton#flatIcon:pressed {{ background: {c["press"]}; }}
QToolButton#flatIcon:checked {{ background: {c["soft"]}; }}
QToolButton#flatIcon:disabled {{ background: transparent; color: {c["off"]}; }}
QToolButton#mainMenu:hover, QToolButton#mainMenu:pressed,
QToolButton#documentTabOpen:hover {{ background: {c["frame_hover"]}; }}
QToolButton#documentTabClose:hover {{ background: rgba(136, 136, 136, 51); }}
QToolButton#flatIcon:focus, QToolButton#mainMenu:focus,
QToolButton#documentTabOpen:focus, QToolButton#documentTabClose:focus {{
    border-color: {c["acc"]};
}}
QToolButton#windowButton, QToolButton#windowClose {{
    background: transparent; border: none; border-radius: 0;
}}
QToolButton#windowButton:hover {{ background: {c["frame_hover"]}; }}
/* The red every window's close button turns. */
QToolButton#windowClose:hover {{ background: #c0392b; }}
QToolTip {{
    background: {c["ink"]}; color: {c["panel"]}; border: none; padding: 5px 9px;
}}

/* ── Sidebar ────────────────────────────────────────────── */
QWidget#sidebar {{
    background: {c["panel"]};
    border-right: 1px solid {c["edge"]};
}}
QWidget#appFooter {{
    background: transparent;
    border-top: 1px solid {c["edge"]};
}}
QLabel#appLogo {{ background: transparent; }}
QLabel#appName {{ font-size: 13px; font-weight: 600; background: transparent; }}
QLabel#appVersion {{
    color: {c["low"]}; font-size: 12px; background: transparent; border: none;
}}

/* ── List of tools ────────────────────────────────────────── */
QScrollArea#navScroll, QWidget#navList {{ background: {c["panel"]}; }}
QFrame#toolGroupLine {{ background: {c["line"]}; border: none; max-height: 1px; }}
QLabel#questionHeading {{ font-size: 15px; font-weight: 600; }}
QLabel#toolTitle {{ font-size: 15px; font-weight: 600; }}
QWidget#messageLine {{
    background: {c["panel"]};
    border-top: 1px solid {c["line"]}; border-right: 1px solid {c["line"]};
}}
QLabel#messageText {{ font-size: 12px; }}
QScrollArea#resultStrip {{
    background: {c["panel"]}; border: none; border-bottom: 1px solid {c["edge"]};
}}
QWidget#resultRows {{ background: {c["panel"]}; }}
QPushButton#quietBtn {{
    background: transparent; color: {c["mid"]}; border: 1px solid transparent;
    border-radius: 6px; padding: 0 8px; min-height: 22px;
}}
QPushButton#quietBtn:hover {{ background: {c["hover"]}; color: {c["ink"]}; }}
QPushButton#quietBtn:focus {{ border-color: {c["acc"]}; }}
QPushButton#quietBtn:disabled {{ color: {c["off"]}; }}
QLabel#noteText {{ font-size: 12px; }}
QPushButton#linkBtn {{
    font-size: 12px; font-weight: 400;
    background: transparent; color: {c["acc"]}; border: 1px solid transparent;
    border-radius: 6px; padding: 0 2px; min-height: 20px;
}}
QPushButton#linkBtn:hover {{ text-decoration: underline; }}
QPushButton#linkBtn:focus {{ border-color: {c["acc"]}; }}

/* ── Column at the right edge of a view ─────────────────── */
QWidget#documentNavigation {{
    background: {c["panel"]}; border-left: 1px solid {c["edge"]};
}}
QWidget#bookmarkColumn {{
    background: {c["panel"]}; border-left: 1px solid {c["edge"]};
}}
QFrame#navigationLine {{ background: {c["line"]}; border: none; }}
QWidget#documentNavigation QLineEdit {{ padding: 0; min-height: 26px; }}
QWidget#documentNavigation QLineEdit:focus {{ border-width: 1px; }}
QLabel#navigationTotal {{ color: {c["low"]}; font-size: 12px; }}
QLabel#navigationZoom {{ color: {c["mid"]}; font-size: 12px; }}
QLabel#navigationRange {{ font-weight: 600; min-height: 28px; }}

/* ── Start page ─────────────────────────────────────────── */
QWidget#startText {{ background: transparent; }}
QWidget#waitingTab {{ background: {c["canvas"]}; }}
QLabel#waitingNote {{ color: {c["bad"]}; }}
QLabel#startTitle {{ font-size: 23px; font-weight: 600; }}

/* ── Buttons ────────────────────────────────────────────── */
/* One main action per view is filled. 34 px high in all, like the others. */
QPushButton#actionBtn {{
    background: {c["acc"]}; color: {c["on_acc"]};
    border: 1px solid transparent; border-radius: 6px;
    padding: 0 18px; min-height: 32px; font-weight: 600;
}}
QPushButton#actionBtn:hover {{ background: {c["acc_hover"]}; }}
QPushButton#actionBtn:focus {{ border-color: {c["ink"]}; }}
QPushButton#actionBtn:disabled {{ background: {c["press"]}; color: {c["off"]}; }}
QPushButton {{
    background: {c["raise"]}; color: {c["ink"]};
    border: 1px solid {c["edge"]}; border-radius: 6px;
}}
/* Not for every button: a height given here beats setFixedHeight(), and the
   headers of the Layout sections were squeezed to it. */
QPushButton#secondaryBtn, QMessageBox QPushButton, QDialogButtonBox QPushButton {{
    padding: 0 14px; min-height: 32px;
}}
/* Small square icon buttons (the zoom −/+/⟳ above a preview). They are fixed to
   22×22, where a padding pushes the glyph clean out of the box — they rendered
   as three empty rectangles. */
QPushButton#iconBtn {{ padding: 0px; min-height: 0px; min-width: 0px; }}
QPushButton:hover, QPushButton#secondaryBtn:hover,
QPushButton#iconBtn:hover {{ background: {c["hover"]}; }}
QPushButton:pressed, QPushButton#secondaryBtn:pressed,
QPushButton#iconBtn:pressed {{ background: {c["press"]}; }}
QPushButton:focus, QPushButton#secondaryBtn:focus,
QPushButton#iconBtn:focus {{ border-color: {c["acc"]}; }}
QPushButton:checked, QPushButton#secondaryBtn:checked {{
    background: {c["soft"]}; color: {c["soft_ink"]};
}}
QPushButton:disabled, QPushButton#secondaryBtn:disabled,
QPushButton#iconBtn:disabled {{ color: {c["off"]}; background: transparent; }}

/* Selected text needs both colours: the native white foreground disappears
   against the light theme's pale selection background. */
/* ── Input fields ───────────────────────────────────────── */
QLineEdit {{
    background: {c["field"]}; color: {c["ink"]};
    border: 1px solid {c["edge"]}; border-radius: 6px;
    padding: 0px 10px; min-height: 30px;
    selection-background-color: {c["soft"]};
    selection-color: {c["ink"]};
}}
QLineEdit:focus {{ border: 2px solid {c["acc"]}; padding: 0px 9px; min-height: 28px; }}
/* A field that cannot be used keeps its place and loses its surface. */
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QTextEdit:disabled, QPlainTextEdit:disabled {{
    background: transparent; color: {c["off"]};
}}
/* Combo boxes get their height from min-height, NEVER from vertical padding:
   Qt sizes the drop-down list from the combo's content height, so padding here
   made every popup exactly one row too short — a two-option dropdown had to be
   scrolled to reach the second option. */
QComboBox {{
    background: {c["field"]}; color: {c["ink"]};
    border: 1px solid {c["edge"]}; border-radius: 6px;
    padding: 0px 10px; min-height: 30px;
    selection-background-color: {c["soft"]};
    selection-color: {c["ink"]};
}}
QComboBox:focus {{
    border: 2px solid {c["acc"]};
    padding: 0px 9px; min-height: 28px;
}}
/* The arrow comes with the rule. Without an image a restyled drop-down has
   none, and every combo box looks like a plain text field, with nothing to
   show that it can be opened. */
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right;
    width: 24px; border: none; background: transparent;
}}
QComboBox::down-arrow {{ image: {image("down")}; width: 12px; height: 12px; }}
QComboBox::down-arrow:disabled {{ image: {image("down-off")}; }}
QComboBox QAbstractItemView {{
    background: {c["panel"]}; color: {c["ink"]};
    selection-background-color: {c["soft"]};
    selection-color: {c["ink"]};
    border: 1px solid {c["edge"]};
    border-radius: 6px;
    padding: 4px;
    outline: none;
}}
/* The popup rows need an explicit height, otherwise they collapse to the bare
   text height and the list becomes a cramped sliver. */
QComboBox QAbstractItemView::item {{
    min-height: 26px;
    padding: 2px 8px;
    border-radius: 4px;
}}
QComboBox QAbstractItemView::item:selected {{ background: {c["soft"]}; color: {c["ink"]}; }}

/* A style sheet that touches the up/down buttons draws them itself, and
   without an image as two blank slivers you could barely hit. So the arrows
   are given here together with everything else about the buttons. */
QSpinBox, QDoubleSpinBox {{
    background: {c["field"]}; color: {c["ink"]};
    border: 1px solid {c["edge"]}; border-radius: 6px;
    padding-left: 8px; min-height: 30px;
    selection-background-color: {c["soft"]};
    selection-color: {c["ink"]};
}}
QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 2px solid {c["acc"]}; padding-left: 7px; min-height: 28px;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: padding; width: 20px;
    border: none; border-radius: 4px; background: transparent;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-position: top right; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-position: bottom right; }}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background: {c["hover"]}; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: {image("up")}; width: 10px; height: 10px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: {image("down")}; width: 10px; height: 10px;
}}
QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled,
QSpinBox::up-arrow:off, QDoubleSpinBox::up-arrow:off {{ image: {image("up-off")}; }}
QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled,
QSpinBox::down-arrow:off, QDoubleSpinBox::down-arrow:off {{ image: {image("down-off")}; }}

/* ── Lists & views ──────────────────────────────────────── */
QListWidget, QListView, QTreeView, QTableView {{
    background: {c["field"]}; color: {c["ink"]};
    border: 1px solid {c["edge"]}; border-radius: 6px;
    padding: 3px; outline: none;
    alternate-background-color: {c["field"]};
}}
QListWidget::item, QListView::item, QTreeView::item, QTableView::item {{
    padding: 4px 4px; border-radius: 4px;
    background: transparent; color: {c["ink"]};
}}
QListWidget::item:hover, QListView::item:hover,
QTreeView::item:hover, QTableView::item:hover {{
    background: {c["hover"]}; color: {c["ink"]};
}}
QListWidget::item:selected, QListView::item:selected,
QTreeView::item:selected, QTableView::item:selected {{
    background: {c["soft"]}; color: {c["ink"]};
}}
/* The bookmarks lie in their column, without a box of their own. */
QTreeView#bookmarkTree {{ background: transparent; border: none; border-radius: 0; padding: 0 8px; }}
QHeaderView::section {{
    background: {c["field"]}; color: {c["mid"]};
    border: none; border-bottom: 1px solid {c["line"]};
    padding: 5px 8px; font-size: 12px; font-weight: 600;
}}

/* ── Text areas ─────────────────────────────────────────── */
QTextEdit, QPlainTextEdit {{
    background: {c["field"]}; color: {c["ink"]};
    border: 1px solid {c["edge"]}; border-radius: 6px;
    font-size: 12px; padding: 6px;
    selection-background-color: {c["soft"]};
    selection-color: {c["ink"]};
}}

/* ── Checkboxes & radios ────────────────────────────────── */
/* background:transparent is not cosmetic — without it these inherit the window
   background from the QWidget rule above and paint it as an opaque bar right
   across the group box they sit in, which looked like a rendering fault.
   min-height is not cosmetic either. The indicator used to be drawn with a
   border *outside* its width/height, so the chosen circle was taller than the
   row Qt allocated and the top and bottom were sliced off the moment it was
   ticked. The mark now lives entirely inside a 16px box, and the row is tall
   enough to hold that box with a pixel of air around it. */
QCheckBox, QRadioButton {{
    color: {c["ink"]}; spacing: 8px; background: transparent; min-height: 22px;
}}
QCheckBox:disabled, QRadioButton:disabled {{ color: {c["off"]}; }}
QCheckBox::indicator {{
    width: 14px; height: 14px; border-radius: 4px;
    border: 1px solid {c["low"]}; background: {c["field"]};
}}
QCheckBox::indicator:hover {{ border-color: {c["acc"]}; }}
QCheckBox::indicator:checked {{
    background: {c["acc"]}; border-color: {c["acc"]}; image: {image("tick")};
}}
QCheckBox::indicator:disabled {{ background: transparent; border-color: {c["off"]}; }}
QCheckBox::indicator:checked:disabled {{ image: {image("tick-off")}; }}
QRadioButton::indicator {{
    width: 14px; height: 14px; border-radius: 8px;
    border: 1px solid {c["low"]}; background: {c["field"]};
}}
QRadioButton::indicator:hover {{ border-color: {c["acc"]}; }}
QRadioButton::indicator:checked {{
    border-color: {c["acc"]};
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
        stop:0 {c["acc"]}, stop:0.54 {c["acc"]}, stop:0.64 {c["field"]}, stop:1 {c["field"]});
}}
QRadioButton::indicator:disabled {{ background: transparent; border-color: {c["off"]}; }}
QRadioButton::indicator:checked:disabled {{
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
        stop:0 {c["off"]}, stop:0.54 {c["off"]}, stop:0.64 transparent, stop:1 transparent);
}}

/* ── Group boxes ────────────────────────────────────────── */
/* A section of a column: a line, a heading, the controls. No box around it —
   the frame and the tint said nothing the heading does not say. */
QGroupBox {{
    background: transparent; border: none;
    border-top: 1px solid {c["line"]};
    margin-top: 6px; padding: 38px 0px 2px 0px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: border;
    subcontrol-position: top left;
    left: 0px; top: 12px; padding: 0px;
    color: {c["ink"]};
}}
QGroupBox::title:disabled {{ color: {c["off"]}; }}

/* ── Scrollbars ─────────────────────────────────────────── */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle {{ background: {c["thumb"]}; border-radius: 3px; }}
QScrollBar::handle:hover {{ background: {c["low"]}; }}
QScrollBar::handle:vertical {{ min-height: 24px; }}
QScrollBar::handle:horizontal {{ min-width: 24px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}

/* ── Slider ─────────────────────────────────────────────── */
QSlider {{ background: transparent; }}
QSlider::groove:horizontal {{
    background: {c["press"]}; height: 4px; border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {c["acc"]}; width: 16px; height: 16px;
    border-radius: 8px; margin: -6px 0; border: none;
}}
QSlider::sub-page:horizontal {{ background: {c["acc"]}; border-radius: 2px; }}
QSlider::handle:horizontal:disabled, QSlider::sub-page:horizontal:disabled {{
    background: {c["off"]};
}}
QProgressBar {{
    background: {c["press"]}; color: {c["ink"]}; border: none; border-radius: 3px;
    text-align: center; min-height: 6px;
}}
QProgressBar::chunk {{ background: {c["acc"]}; border-radius: 3px; }}

/* ── Separator ──────────────────────────────────────────── */
/* border:none, or the frame's own bright bevel is drawn over the line. */
QFrame#separator {{
    background: {c["line"]}; border: none; max-height: 1px; min-height: 1px;
}}

/* ── Workspace toolbar and tabs ─────────────────────────── */
QWidget#workspaceToolbar {{
    background: {c["panel"]}; border-bottom: 1px solid {c["edge"]};
}}
QWidget#searchField[open="true"] {{
    background: {c["field"]}; border: 1px solid {c["edge"]}; border-radius: 6px;
}}
QWidget#searchField[open="true"][active="true"] {{ border: 2px solid {c["acc"]}; }}
QWidget#searchField QLineEdit {{
    background: transparent; border: none; padding: 0; min-height: 26px;
}}
QLabel#searchCount {{ color: {c["mid"]}; font-size: 12px; padding: 0 6px; }}
QLabel#searchCount[bad="true"] {{ color: {c["bad"]}; }}
QFrame#searchHint {{
    background: {c["panel"]}; border: 1px solid {c["edge"]}; border-radius: 8px;
}}
QPushButton#workspacePrint {{
    background: {c["acc"]}; color: {c["on_acc"]}; font-weight: 600;
    border: 1px solid transparent; border-radius: 6px; padding: 0 18px; min-height: 32px;
}}
QPushButton#workspacePrint:hover {{ background: {c["acc_hover"]}; }}
QPushButton#workspacePrint:focus {{ border-color: {c["ink"]}; }}
QPushButton#workspacePrint[quiet="true"] {{
    background: {c["soft"]}; color: {c["soft_ink"]};
}}
QPushButton#workspacePrint[quiet="true"]:hover {{ border-color: {c["acc"]}; }}
QPushButton#workspacePrint:disabled {{ background: {c["press"]}; color: {c["off"]}; }}

/* ── Switches ───────────────────────────────────────────── */
QWidget#segments {{ background: {c["recess"]}; border-radius: 6px; }}
QWidget#settingsList {{ background: {c["panel"]}; border-right: 1px solid {c["line"]}; }}
QWidget#settingsPage {{ background: {c["panel"]}; }}
QWidget#paperRow {{ background: transparent; }}
QWidget#settingsFoot {{ background: {c["chrome"]}; border-top: 1px solid {c["line"]}; }}
QFrame#thinLine {{ background: {c["line"]}; border: none; }}
QPushButton#settingsSection {{
    background: transparent; color: {c["ink"]}; border: 1px solid transparent;
    border-radius: 6px; padding: 0 10px; min-height: 34px; text-align: left;
}}
QPushButton#settingsSection:hover {{ background: {c["hover"]}; }}
QPushButton#settingsSection:checked {{
    background: {c["soft"]}; color: {c["soft_ink"]}; font-weight: 600;
}}
QPushButton#settingsSection:focus {{ border-color: {c["acc"]}; }}
QPushButton#segment {{
    background: transparent; color: {c["mid"]};
    border: 1px solid transparent; border-radius: 6px;
    padding: 0 12px; min-height: 28px;
}}
QPushButton#segment:hover {{ color: {c["ink"]}; }}
QPushButton#segment:focus {{ border-color: {c["acc"]}; }}
QPushButton#segment:checked {{ background: {c["raise"]}; color: {c["ink"]}; }}
QPushButton#segment:disabled {{ color: {c["off"]}; background: transparent; }}
QTabWidget::pane {{
    border: none;
    border-top: 1px solid {c["line"]};
    background: {c["panel"]};
}}
QWidget#documentTabStrip {{ background: {c["frame"]}; }}
QStackedWidget#documentPages {{ background: {c["canvas"]}; }}
/* Pages and files lie on the canvas. The cards paint themselves. */
PageGrid, FileGrid {{ background: {c["canvas"]}; }}
PageCard, FileCard {{ background: transparent; }}
QTabBar {{ background: {c["frame"]}; border: none; }}
QTabBar::tab {{
    background: transparent; color: {c["mid"]};
    padding: 8px 16px; border: none;
    min-width: 90px;
}}
QTabBar::tab:selected {{ background: {c["panel"]}; color: {c["ink"]}; }}
QTabBar::tab:hover:!selected {{ background: {c["frame_hover"]}; color: {c["ink"]}; }}
QTabBar::close-button {{ subcontrol-position: right; }}
QTabBar#documentTabBar::tab {{
    min-width: 0; padding: 0 6px 0 12px; border: none;
    border-top-left-radius: 10px; border-top-right-radius: 10px;
    color: {c["frame_mid"]};
}}
QTabBar#documentTabBar::tab:selected {{ background: {c["panel"]}; color: {c["ink"]}; }}
QTabBar#documentTabBar::tab:hover:!selected {{
    background: {c["frame_hover"]}; color: {c["ink"]};
}}
"""


STYLE       = _build_style(dark=True)
LIGHT_STYLE = _build_style(dark=False)


class AppStyle:
    """Factory for the application style, with our own tab close button.

    Fusion draws SP_TabCloseButton as a red-boxed cross — it read as a Windows
    error icon sitting in the corner of every open tab. Overriding it here
    covers every tab the app opens without touching the several places that
    create them. The glyph is a neutral grey on purpose so it needs no repaint
    when the theme is switched.
    """
    @staticmethod
    def create():
        from PyQt6.QtWidgets import QProxyStyle, QStyle, QStyleFactory

        def _cross(size=16, colour=_ICON_CROSS, alpha=255):
            pm = QPixmap(size, size)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            c = QColor(colour); c.setAlpha(alpha)
            p.setPen(QPen(c, 1.6))
            m = size * 0.3
            p.drawLine(int(m), int(m), int(size - m), int(size - m))
            p.drawLine(int(size - m), int(m), int(m), int(size - m))
            p.end()
            return pm

        class _Style(QProxyStyle):
            def standardIcon(self, standardIcon, option=None, widget=None):
                if standardIcon == QStyle.StandardPixmap.SP_TabCloseButton:
                    icon = QIcon()
                    icon.addPixmap(_cross(alpha=190), QIcon.Mode.Normal)
                    icon.addPixmap(_cross(colour=_ICON_CROSS_ACTIVE),
                                   QIcon.Mode.Active)
                    return icon
                return super().standardIcon(standardIcon, option, widget)

        return _Style(QStyleFactory.create("Fusion"))


def apply_theme_globally(theme: str):
    """Push `theme` into every place that holds colours: the app stylesheet, the
    viewer palette (_TV, which re-styles the registered panels) and
    app_state.THEME.

    Startup used to set only the first two, so on a light-mode launch every
    widget styled through theme_color() kept the palette it started with — the
    Greyscale preview area most visibly."""
    QApplication.instance().setStyleSheet(LIGHT_STYLE if theme == "light" else STYLE)
    import tools.app_state as _as
    colours = shell_colours("light" if theme == "light" else "dark")
    _as.THEME.update({k: colours[k] for k in SHELL_KEYS})
    set_viewer_theme(theme)          # last: it re-runs every panel's _apply_theme


# The icon's own colours. Fixed, not from the palette: this is a brand mark that
# ends up in a task bar and a launcher, where the application's light or dark
# setting means nothing. docs/logo.svg is the same drawing for the web.
_ICON_GROUND = "#e0357f"
_ICON_UPPER  = "#fcfcfb"
_ICON_LOWER  = "#1d1d1c"

# The tab's close cross, and the red it turns under the pointer. Fixed for a
# duller reason: AppStyle is installed once at startup and Qt caches what
# standardIcon() hands back, so a themed value here would only ever be the theme
# the application happened to start in. A mid grey reads on either background.
_ICON_CROSS        = "#8892a4"
_ICON_CROSS_ACTIVE = "#e05260"


def app_icon(size=64):
    """The window icon, drawn rather than shipped as a file.

    A drop of ink, cut by the blade; the lower part has slipped. The drawing
    has a field of 64 x 64, as docs/logo.svg does.
    """
    upper = QPainterPath(QPointF(31, 7))
    upper.cubicTo(24, 18, 14, 26, 14, 38)
    upper.lineTo(47.5, 25)
    upper.cubicTo(43, 19, 36, 13, 31, 7)
    lower = QPainterPath(QPointF(18, 43.5))
    lower.lineTo(51.5, 30.5)
    lower.cubicTo(57, 44, 48, 57, 35.5, 57)
    lower.cubicTo(27, 57, 20, 52, 18, 43.5)

    icon_pm = QPixmap(size, size)
    icon_pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(icon_pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 64, size / 64)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(_ICON_GROUND))
    p.drawRoundedRect(0, 0, 64, 64, 13, 13)
    p.fillPath(upper, QColor(_ICON_UPPER))
    p.fillPath(lower, QColor(_ICON_LOWER))
    p.end()
    return QIcon(icon_pm)
