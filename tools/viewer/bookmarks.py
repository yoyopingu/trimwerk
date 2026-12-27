"""
"Lesezeichen": the column at the right that lists the bookmarks of a document.

Every view has a column of its own beside its navigation, so that no tool is
covered. They all show the same: `Bookmarks` holds whether they are open and
what they list, and `tools/viewer/bookmark_presenter.py` fills it for the view
on screen.
"""
from typing import NamedTuple

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from tools.controls import IconButton
from tools.i18n import key_text, tr
from tools.scrollbar import use_slim_scrollbars


class Row(NamedTuple):
    depth: int
    title: str
    pages: str              # what stands at the right
    enabled: bool
    lit: bool
    tip: str


class Bookmarks(QObject):
    changed = pyqtSignal()                  # what the columns show
    stale = pyqtSignal()                    # something they depend on has moved
    chosen = pyqtSignal(object, int, bool)  # column, entry, "as well as the others"

    _instance = None

    def __init__(self):
        super().__init__()
        self.open = False
        self.available = False      # the document in front has bookmarks
        self.picking = False        # a click picks a chapter of the page manager
        self.rows = ()
        self.collapsed = set()      # entries closed up, by number
        self._source = None

    @classmethod
    def get(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def reset(self):
        """A new window starts with the column closed."""
        self.open = self.available = self.picking = False
        self.rows, self._source = (), None

    def toggle(self):
        if self.available:
            self.open = not self.open
            self.changed.emit()

    def poke(self):
        self.stale.emit()

    def show(self, source, rows, picking=False):
        """`source` is the outline the rows were made from, or None."""
        if source != self._source:
            self._source = source
            self.collapsed = {number for number, entry in enumerate(source or ())
                              if not entry[3]}
        state = bool(rows), picking, tuple(rows)
        if state != (self.available, self.picking, self.rows):
            self.available, self.picking, self.rows = state
            self.changed.emit()


class _ButtonState(QObject):
    """Keeps the bookmark button of one navigation column right. A child of the
    button, so that it goes when the button does."""

    def __init__(self, button):
        super().__init__(button)
        self._button = button
        button.clicked.connect(self._clicked)
        Bookmarks.get().changed.connect(self.sync)
        self.sync()

    def _clicked(self):
        Bookmarks.get().toggle()
        self.sync()

    def sync(self):
        state = Bookmarks.get()
        self._button.setEnabled(state.available)
        self._button.setChecked(state.available and state.open)


def bind_button(button):
    _ButtonState(button)


class _Tree(QTreeWidget):
    """Keys pressed here stay here.

    A tree passes on what it has no use for, Enter among it even after it has
    acted on it. The page view behind turned a page on that: the jump to a
    bookmark ended one page beyond it."""

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            item = self.currentItem()
            if item is not None:
                self.itemClicked.emit(item, 0)
        else:
            super().keyPressEvent(event)
        event.accept()


class BookmarkColumn(QWidget):
    WIDTH = 240

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("bookmarkColumn")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(self.WIDTH)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 0, 0, 0)      # the line at the left
        outer.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(16, 8, 8, 0)
        title = QLabel(tr("Lesezeichen"))
        title.setObjectName("sectionLabel")
        close = IconButton("x", tr("Lesezeichen schließen"))
        close.setFixedSize(30, 30)
        close.clicked.connect(Bookmarks.get().toggle)
        head.addWidget(title, 1)
        head.addWidget(close)
        outer.addLayout(head)

        self.tree = _Tree()
        self.tree.setObjectName("bookmarkTree")     # no box of its own: stylesheet
        self.tree.setFrameShape(QFrame.Shape.NoFrame)
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setIndentation(14)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        # Several entries are lit where a picked chapter has parts.
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        use_slim_scrollbars(self.tree)
        self.tree.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.tree.itemClicked.connect(self._choose)
        self.tree.itemExpanded.connect(lambda item: self._folded(item, False))
        self.tree.itemCollapsed.connect(lambda item: self._folded(item, True))
        outer.addWidget(self.tree, 1)

        self.hint = QLabel(tr("Ein Klick wählt das ganze Kapitel aus, "
                              "{p0}+Klick nimmt ein weiteres dazu.").format(p0=key_text("Ctrl")))
        self.hint.setObjectName("dimLabel")
        self.hint.setWordWrap(True)
        self.hint.setContentsMargins(16, 6, 12, 12)
        outer.addWidget(self.hint)

        self._items, self._shape, self._lit = [], None, None
        self.hide()
        Bookmarks.get().changed.connect(self.sync)
        self.sync()

    def sync(self):
        state = Bookmarks.get()
        self.setVisible(state.open and state.available)
        if not (state.open and state.available):
            return
        self.hint.setVisible(state.picking)
        shape = tuple((row.depth, row.title) for row in state.rows)
        if shape != self._shape:
            self._build(state)
            self._shape, self._lit = shape, None
        grey = self.tree.palette().placeholderText()
        for item, row in zip(self._items, state.rows):
            item.setText(1, row.pages)
            item.setToolTip(0, row.tip)
            item.setData(1, Qt.ItemDataRole.UserRole, row.enabled)
            for column in (0, 1):
                item.setData(column, Qt.ItemDataRole.ForegroundRole,
                             None if row.enabled else grey)
        # Only when it changes: the arrow keys move the highlight on their own.
        lit = tuple(number for number, row in enumerate(state.rows) if row.lit)
        if lit != self._lit:
            self._light(lit)

    def _light(self, lit):
        self._lit = lit
        self.tree.clearSelection()
        if lit:
            self.tree.setCurrentItem(self._items[lit[0]])
            for number in lit:
                self._items[number].setSelected(True)

    def _build(self, state):
        self.tree.blockSignals(True)
        self.tree.clear()
        self._items, parents = [], []
        for number, row in enumerate(state.rows):
            item = QTreeWidgetItem([row.title, ""])
            item.setData(0, Qt.ItemDataRole.UserRole, number)
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            del parents[row.depth:]
            if parents:
                parents[-1].addChild(item)
            else:
                self.tree.addTopLevelItem(item)
            parents.append(item)
            self._items.append(item)
        for number, item in enumerate(self._items):
            item.setExpanded(number not in state.collapsed)
        self.tree.blockSignals(False)

    def _folded(self, item, closed):
        number = item.data(0, Qt.ItemDataRole.UserRole)
        collapsed = Bookmarks.get().collapsed
        (collapsed.add if closed else collapsed.discard)(number)

    def _choose(self, item, _column=0):
        if item.data(1, Qt.ItemDataRole.UserRole):
            add = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
            Bookmarks.get().chosen.emit(self, item.data(0, Qt.ItemDataRole.UserRole), add)
        # Qt has moved the highlight to what was clicked; put the true one back.
        self._lit = None
        self.sync()

    def showEvent(self, event):
        super().showEvent(event)
        self._lit = None            # turned away from, then back: as it is now
