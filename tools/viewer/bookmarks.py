"""
"Lesezeichen": the bookmarks of the document, in the place of the tool list.
"""
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from tools.brand import AppBrand
from tools.controls import IconButton
from tools.i18n import tr
from tools.scrollbar import use_slim_scrollbars
from tools.tool_tile import ToolTile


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
    closed = pyqtSignal()
    chosen = pyqtSignal(object)         # the target of the entry

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("optionsColumn")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(296)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 1, 0)
        outer.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(9, 11, 18, 11)
        head.setSpacing(9)
        back = IconButton("back", tr("Zurück zu den Werkzeugen"), size=32)
        back.clicked.connect(self.closed)
        title = QLabel(tr("Lesezeichen"))
        title.setObjectName("toolTitle")
        head.addWidget(back)
        head.addWidget(ToolTile("bookmark", "m"))
        head.addWidget(title, 1)
        outer.addLayout(head)

        self.tree = _Tree()
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setIndentation(14)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        use_slim_scrollbars(self.tree)
        self.tree.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # Part of the column, not a box in it: see the stylesheet.
        self.tree.setObjectName("bookmarkTree")
        self.tree.setFrameShape(QFrame.Shape.NoFrame)
        self.tree.itemClicked.connect(self._choose)
        outer.addWidget(self.tree, 1)
        outer.addWidget(AppBrand())

    def _choose(self, item, _column=0):
        target = item.data(0, Qt.ItemDataRole.UserRole)
        if target is not None:
            self.chosen.emit(target)


class PageBookmarks(QObject):
    """The bookmarks of one SinglePageView. `links` reads them and follows them."""

    mode_changed = pyqtSignal()

    def __init__(self, page, button, links):
        super().__init__(page)
        self.page, self._button, self._links = page, button, links
        self.column = BookmarkColumn()
        self.column.hide()
        self._entries = []
        self._items = []                # (position, item), for the one in front
        button.setEnabled(False)
        button.toggled.connect(self.set_mode)
        self.column.closed.connect(self.leave)
        self.column.chosen.connect(links.follow)
        links.outline_read.connect(self._read)
        page.page_changed.connect(self._mark_current)

    def active(self):
        return not self.column.isHidden()

    def set_mode(self, on):
        if on and self.page.editing.finish(lambda: self._button.setChecked(True)):
            self._button.setChecked(False)
            return
        if on == self.active():
            return
        if on:
            self.page.editing.cancel()
            self.page.cutting.leave()
            self.fill()
        self.column.setVisible(on)
        self.mode_changed.emit()

    def leave(self):
        """Back to the tools. Returns False if it was not open."""
        if not self.active():
            return False
        self._button.setChecked(False)
        return True

    def _read(self, entries):
        self._entries = entries
        self._button.setEnabled(bool(entries))
        if not entries:
            self.leave()
        if self.active():
            self.fill()

    def fill(self):
        """Built from the pages as they are now: moved ones say their new number."""
        tree = self.column.tree
        tree.clear()
        self._items = []
        parents, opened = [], []
        for depth, title, target, open_ in self._entries:
            position = self._links.position_of(target)
            item = QTreeWidgetItem([title, "" if position is None else str(position + 1)])
            item.setToolTip(0, target[1] if target and target[0] == "web" else title)
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item.setData(0, Qt.ItemDataRole.UserRole, target)
            if target is None or target[0] == "page" and position is None:
                item.setData(0, Qt.ItemDataRole.UserRole, None)
                for column in (0, 1):
                    item.setForeground(column, tree.palette().placeholderText())
            del parents[depth:]
            if parents:
                parents[-1].addChild(item)
            else:
                tree.addTopLevelItem(item)
            parents.append(item)
            if open_:
                opened.append(item)
            if position is not None:
                self._items.append((position, item))
        for item in opened:
            item.setExpanded(True)
        self._mark_current()

    def _mark_current(self, *_):
        """Select the last entry that begins on the page in front or before it."""
        if not self.active() and not self._items:
            return
        current = self.page._current
        best = None
        for position, item in self._items:
            if position <= current and (best is None or position >= best[0]):
                best = position, item
        chosen = self.column.tree.currentItem()
        # Several entries on one page: the one that was clicked stays.
        if best is None or chosen is not None and any(
                item is chosen and position == best[0] for position, item in self._items):
            return
        self.column.tree.setCurrentItem(best[1])
