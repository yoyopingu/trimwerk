"""The icons: every drawing can be read, and the stylesheet's image files match it."""
from tests.support import *
from tests.support import _app
import re
from PyQt6.QtGui import QColor, QIcon, QImage
from tools.icons import ICONS, icon, icon_path
from tools.shell.style import IMAGE_DIR, IMAGES, _build_style
from tools.theme import TOKENS, _TV, set_viewer_theme


def test_every_icon_is_a_drawing_inside_its_field():
    for name in ICONS:
        box = icon_path(name).boundingRect()
        assert max(box.width(), box.height()) > 8, (name, box)
        assert box.left() >= 1.5 and box.top() >= 1.5, (name, box)
        assert box.right() <= 22.5 and box.bottom() <= 22.5, (name, box)


def test_arcs_follow_the_circle_they_are_part_of():
    # A closed ring of two half circles: 16 wide, centred on the field.
    box = icon_path("note").controlPointRect()
    ring = icon_path("note").boundingRect()
    assert abs(ring.width() - 16) < .05 and abs(ring.height() - 16) < .05, (ring, box)


def _strongest(image):
    pixels = [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())]
    return max(pixels, key=lambda c: c.alpha())


def test_an_icon_follows_the_theme_and_greys_out():
    sign = icon("plus", "ink")
    try:
        for theme in ("light", "dark"):
            set_viewer_theme(theme)
            for mode, token in ((QIcon.Mode.Normal, "ink"), (QIcon.Mode.Disabled, "off")):
                got = _strongest(sign.pixmap(48, 48, mode).toImage())
                want = QColor(TOKENS[theme][token])
                assert all(abs(a - b) <= 3 for a, b in zip(got.getRgb()[:3], want.getRgb()[:3])), \
                    (theme, token, got.name(), want.name())
    finally:
        set_viewer_theme("dark")


def test_the_stylesheets_image_files_are_there_and_in_todays_colours():
    for theme in TOKENS:
        sheet = _build_style(theme == "dark")
        files = re.findall(r'url\("([^"]+)"\)', sheet)
        assert files and all(os.path.isfile(f) for f in files), files
        for name, (_sign, colour, _stroke) in IMAGES.items():
            for suffix, size in (("", 14), ("@2x", 28)):
                image = QImage(str(IMAGE_DIR / f"{name}-{theme}{suffix}.png"))
                assert image.width() == size, (name, theme, suffix)
            got, want = _strongest(image), QColor(TOKENS[theme][colour])
            assert all(abs(a - b) <= 6 for a, b in zip(got.getRgb()[:3], want.getRgb()[:3])), \
                f"{name}-{theme}: run packaging/draw_images.py"


def test_both_themes_name_the_same_colours():
    assert set(TOKENS["light"]) == set(TOKENS["dark"])
    assert set(_TV) >= set(TOKENS["light"])
