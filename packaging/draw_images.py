#!/usr/bin/env python3
"""Draw the small signs a stylesheet needs as files: tick, arrows.

    python3 packaging/draw_images.py

A Qt stylesheet can put an image into a tick box or a drop-down arrow, but not
a drawing from tools/icons.py. Run this after changing a colour in TOKENS that
IMAGES names; tests/test_icons.py fails until it has been done.
"""
import os
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QGuiApplication, QPainter, QPixmap
from tools.icons import paint_icon
from tools.shell.style import IMAGE_DIR, IMAGES
from tools.theme import TOKENS


def main():
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    for theme, colours in TOKENS.items():
        for name, (sign, colour, stroke) in IMAGES.items():
            for scale, suffix in ((1, ""), (2, "@2x")):
                pixmap = QPixmap(14 * scale, 14 * scale)
                pixmap.fill(Qt.GlobalColor.transparent)
                painter = QPainter(pixmap)
                paint_icon(painter, sign, QRectF(0, 0, 14 * scale, 14 * scale),
                           colours[colour], stroke)
                painter.end()
                pixmap.save(str(IMAGE_DIR / f"{name}-{theme}{suffix}.png"))
    return app


if __name__ == "__main__":
    main()
