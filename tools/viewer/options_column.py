"""The options beside a grid of cards: pages of a document, or files to open."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QVBoxLayout, QWidget,
)

from tools.brand import AppBrand
from tools.controls import IconButton, MenuButton
from tools.i18n import tr
from tools.scrollbar import use_slim_scrollbars


class OptionsColumn(QWidget):
    """A head that stays, options that scroll, and room for a foot.

    `top`, `options` and `foot` are layouts; what lies in the last one keeps
    its place however low the window is.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("optionsColumn")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(296)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 1, 0)      # the line at the right
        outer.setSpacing(0)
        self.top = QHBoxLayout()
        self.top.setContentsMargins(18, 12, 18, 4)
        outer.addLayout(self.top)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        use_slim_scrollbars(scroll)
        # Unlike a grid, this column mostly fits, and then needs no bar.
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.body = QWidget()
        self.body.setObjectName("optionsBody")
        self.options = QVBoxLayout(self.body)
        self.options.setContentsMargins(18, 4, 18, 14)
        self.options.setSpacing(6)
        scroll.setWidget(self.body)
        outer.addWidget(scroll, 1)
        self.foot = QVBoxLayout()
        self.foot.setSpacing(0)
        outer.addLayout(self.foot)
        outer.addWidget(AppBrand())

    @staticmethod
    def _section(layout, text, note=False):
        """A heading. With `note`, returns the label of the remark beside it."""
        layout.addSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(8)
        label = QLabel(text)
        label.setObjectName("sectionLabel")
        row.addWidget(label)
        remark = QLabel()
        remark.setObjectName("dimLabel")
        row.addWidget(remark, 1)
        layout.addLayout(row)
        return remark if note else None

    @staticmethod
    def _command_rows(layout, *rows):
        # They reach a little beyond the headings, so that the icons line up
        # with the text above them and the hovered row does not.
        block = QVBoxLayout()
        block.setContentsMargins(-8, 0, -8, 0)
        block.setSpacing(0)
        for row in rows:
            block.addWidget(row)
        layout.addLayout(block)

    def _menu(self, label):
        return MenuButton(label, self)

    def _selection_field(self, layout, apply, clear):
        """The numbers of what is picked, to read and to type, and a cross."""
        field = QLineEdit()
        field.setPlaceholderText(tr("z. B. 1, 3, 5-8"))
        field.returnPressed.connect(apply)
        field.setTextMargins(0, 0, 26, 0)
        layout.addWidget(field)
        cross = IconButton("x", tr("Auswahl aufheben  (Strg+D)"), size=26, sign_size=14)
        cross.clicked.connect(clear)
        inside = QHBoxLayout(field)
        inside.setContentsMargins(0, 0, 3, 0)
        inside.addWidget(cross, 0, Qt.AlignmentFlag.AlignRight)
        return field, cross
