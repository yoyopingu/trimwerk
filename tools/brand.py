"""The application's own mark at the foot of every options column.

Each view brings a column of its own at the left, the list of tools or the
options of what is open. The mark used to belong to the list alone and went with
it. Every column ends with one of these now. It is as high as the status bar and
continues it, so the bottom row stays the same whatever is above.
"""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QWidget

from tools.i18n import tr
from tools.preview_status import PreviewStatusBar
from tools.shell.style import app_icon
from tools.version import VERSION


class AppBrand(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("appFooter")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(PreviewStatusBar.HEIGHT)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 1, 14, 0)
        row.setSpacing(8)
        logo = QLabel()
        logo.setObjectName("appLogo")
        logo.setPixmap(app_icon().pixmap(18, 18))
        row.addWidget(logo)
        name = QLabel(tr("Trimwerk"))
        name.setObjectName("appName")
        row.addWidget(name)
        # Tight against the name, so that it reads as belonging to it.
        version = QLabel(f"v{VERSION}")
        version.setObjectName("appVersion")
        row.addWidget(version)
        row.addStretch(1)
