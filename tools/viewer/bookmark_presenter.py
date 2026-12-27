"""
What the bookmark columns list, and what a click there does in the view on screen.

In a page view a bookmark is a place to go to. In the page manager it stands for
its chapter: the pages of the document from there to the next bookmark on the
same level or above, wherever they are now.
"""
from PyQt6.QtCore import QObject, QTimer

from tools.app_state import AppState
from tools.viewer.bookmarks import Bookmarks, Row
from tools.viewer.manage import _positions_to_str


class BookmarkPresenter(QObject):
    def __init__(self, panel):
        super().__init__(panel)
        self._panel = panel
        self._clicked = None        # (tab, entry, what the view showed then)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.refresh)
        state = Bookmarks.get()
        state.reset()
        state.stale.connect(self._later)
        state.chosen.connect(self._choose)
        AppState.get().history_changed.connect(self._later)

    def _later(self):
        self._timer.start(0)

    def _front(self):
        """The document in front, or None."""
        tab = self._panel._current()
        return tab if tab is not None and tab.model is not None else None

    def _chapter(self, tab, entries, number):
        """The uids of the pages the entry stands for."""
        depth, _title, target, _open = entries[number]
        if target is None or target[0] != "page":
            return []
        start = target[1]
        end = min((t[1] for d, _n, t, _o in entries
                   if d <= depth and t is not None and t[0] == "page" and t[1] > start),
                  default=float("inf"))
        home = tab.model.home
        return [uid for uid in tab.model.order
                if home.get(uid) is not None and start <= home[uid] < end]

    def refresh(self):
        # A window that is gone or not yet there must not speak for another.
        if not self._panel.window().isVisible():
            return
        state, tab = Bookmarks.get(), self._front()
        if tab is None:
            state.show(None, ())
            return
        links = tab.single.links
        links.refresh_outline()
        entries = links.entries
        if not entries:
            state.show(None, ())
            return
        picking = self._panel._search_view() is None and tab.in_manage_mode()
        rows = []
        here = None if picking else self._entry_in_front(tab, entries)
        order = {uid: position for position, uid in enumerate(tab.model.order)} if picking else {}
        for number, (depth, title, target, _open) in enumerate(entries):
            web = target is not None and target[0] == "web"
            tip = target[1] if web else title
            if picking and not web:
                uids = self._chapter(tab, entries, number)
                pages = _positions_to_str([order[uid] + 1 for uid in uids])
                rows.append(Row(depth, title, pages, bool(uids),
                                bool(uids) and set(uids) <= tab.model.selected, tip))
                continue
            position = links.position_of(target)
            rows.append(Row(depth, title, "" if position is None else str(position + 1),
                            web or position is not None, number == here, tip))
        state.show(tuple(entries), rows, picking)

    def _entry_in_front(self, tab, entries):
        """The last entry that begins on the page in front or before it. One that
        was clicked stays for as long as the view does: several can share a page,
        and a sheet shows more than one."""
        current = self._panel.search_position()
        if self._clicked is not None:
            clicked_tab, number, shown = self._clicked
            if clicked_tab is tab and shown == current:
                return number
            self._clicked = None
        best = None
        for number, (_depth, _title, target, _open) in enumerate(entries):
            position = tab.single.links.position_of(target)
            if position is not None and position <= current and (
                    best is None or position >= best[0]):
                best = position, number
        return None if best is None else best[1]

    def _choose(self, column, number, add):
        tab = self._front()
        if column.window() is not self._panel.window() or tab is None:
            return
        links = tab.single.links
        entries = links.entries
        if number >= len(entries):
            return
        target = entries[number][2]
        tool = self._panel._search_view()
        if target is None:
            return
        if target[0] == "web":
            links.follow(target)
        elif tool is None and tab.in_manage_mode():
            uids = set(self._chapter(tab, entries, number))
            if uids:
                manager = tab._manage_panel
                manager._set_selection(uids | tab.model.selected if add else uids)
                manager.grid.scroll_to(min(tab.model.order.index(uid) for uid in uids))
        elif tool is None:
            links.follow(target)
        else:
            position = links.position_of(target)
            if position is not None:
                links.remember(self._panel.search_position())
                self._panel.show_found(position, [])
        if not tab.in_manage_mode() and target[0] == "page":
            self._clicked = tab, number, self._panel.search_position()
        self.refresh()

    def step_back(self, forward=False):
        """To where the last link or bookmark was followed from, or on again."""
        tab = self._front()
        if tab is None:
            return
        position = tab.single.links.step(self._panel.search_position(), forward)
        if position is not None:
            self._panel.show_found(position, [])
