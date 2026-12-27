"""The keys of the main window, pressed where the focus really is."""
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QMenu

from tests.support import FX, _app, _spin, _wait_for
from tools import i18n
from tools.shell.shortcut_list import ShortcutList
from tools.shell.window import MainWindow
from tools.viewer.merge import MergeOrderWidget

K = Qt.Key
CTRL, SHIFT, ALT = (Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier,
                    Qt.KeyboardModifier.AltModifier)
NONE = Qt.KeyboardModifier.NoModifier


def _window():
    win = MainWindow()
    win.resize(1200, 800)
    win.show()
    win.activateWindow()
    win.viewer.open_file(FX["normal"])
    assert _wait_for(lambda: win.viewer._current() is not None
                     and win.viewer._current().single._last_pm is not None)
    _spin(20)
    return win, win.viewer._current().single


def _close(win):
    win.close()
    win.deleteLater()
    _app.processEvents()


def _press(key, mods=NONE, widget=None):
    QTest.keyClick(widget or QApplication.focusWidget(), key, mods)
    _spin(5)


def _at_zoom(sv, zoom):
    sv._zoom = zoom
    sv._render()
    assert _wait_for(lambda: sv._render_task is None and not sv._showing_provisional)


def test_escape_closes_an_open_menu_and_not_the_tool_behind_it():
    win, _sv = _window()
    menu = QMenu(win)
    try:
        win._switch(win._layout_index)
        menu.addAction("x")
        menu.popup(win.mapToGlobal(win.rect().center()))
        _spin(5)
        _press(K.Key_Escape, widget=menu)
        assert not menu.isVisible() and win._nav_index == win._layout_index
        _press(K.Key_Escape)
        assert win._nav_index == 0
    finally:
        _close(win)


def test_altgr_types_a_character_and_does_nothing_else():
    win, sv = _window()
    try:
        for key in (K.Key_Plus, K.Key_0, K.Key_W, K.Key_R, K.Key_2):
            _press(key, CTRL | ALT)
        assert sv._zoom == 1.0 and not sv._rulers_on and win.viewer.tabs.count() == 1
    finally:
        _close(win)


def test_page_keys_show_all_of_a_zoomed_page_before_the_next_one():
    win, sv = _window()
    try:
        for down, up, mods in ((K.Key_PageDown, K.Key_PageUp, NONE), (K.Key_Down, K.Key_Up, NONE),
                               (K.Key_Space, K.Key_Space, SHIFT)):
            sv.go_to(1)
            _at_zoom(sv, 2.0)
            bottom = sv._capped_display_size(2.0)[1] - sv._view.height()
            seen = 0
            while sv._current == 0:
                assert sv._scroll_y >= seen
                seen = sv._scroll_y
                _press(down)
            assert seen >= bottom - 1, (seen, bottom)
            _press(up, mods)
            assert sv._current == 0 and _wait_for(lambda: sv._scroll_y >= bottom - 1)
        # Wider than the view: sideways. Otherwise the next page.
        _at_zoom(sv, 4.0)
        left = sv._scroll_x
        _press(K.Key_Right)
        assert sv._current == 0 and sv._scroll_x > left
        _press(K.Key_0, CTRL)
        _press(K.Key_Right)
        assert sv._current == 1
    finally:
        _close(win)


def test_page_commands_work_wherever_the_focus_is():
    win, sv = _window()
    try:
        button = win._btns[0][1]
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setFocus()
        assert QApplication.focusWidget() is button
        _press(K.Key_R, CTRL)
        assert sv._rulers_on
        _press(K.Key_End, CTRL)
        assert sv._current == sv._page_count() - 1
        _press(K.Key_Home, CTRL)
        assert sv._current == 0
        _press(K.Key_PageDown)
        assert sv._current == 1
        sv._drop_guide("h", sv._sheet_on_screen()[1] + 50)
        button.setFocus()
        assert sv._view._guides_h
        _press(K.Key_Z, CTRL)
        assert not sv._view._guides_h
        _press(K.Key_2, CTRL)
        assert _wait_for(lambda: abs(sv._capped_display_size(sv._zoom)[0]
                                     - (sv._view.width() - 16)) <= 2)

        # A field keeps the keys it types with, and gives up the others.
        win.viewer.open_search()
        edit = win.viewer._search_field.edit
        edit.setFocus()
        QTest.keyClicks(edit, "ab")
        _press(K.Key_Z, CTRL, edit)
        assert edit.text() != "ab"
        zoom = sv._zoom
        _press(K.Key_Plus, CTRL, edit)
        assert sv._zoom > zoom
        _press(K.Key_W, CTRL, edit)
        assert win.viewer.tabs.count() == 0
    finally:
        _close(win)


def test_the_keys_of_the_views_go_there_and_stay():
    win, _sv = _window()
    try:
        viewer = win.viewer

        def view():
            assert [viewer._preview_btn.isChecked(), viewer._manage_btn.isChecked(),
                    viewer._layout_btn.isChecked()].count(True) == 1
            if viewer._current().in_manage_mode():
                assert win._nav_index == 0 and viewer._manage_btn.isChecked()
                return "manage"
            if win._nav_index == win._layout_index:
                assert viewer._layout_btn.isChecked()
                return "layout"
            assert win._nav_index == 0 and viewer._preview_btn.isChecked()
            return "preview"

        keys = {"preview": [(K.Key_F5, NONE)], "layout": [(K.Key_F7, NONE)],
                "manage": [(K.Key_F6, NONE), (K.Key_O, CTRL | SHIFT)]}
        for start in keys:
            for target, presses in keys.items():
                for key, mods in presses:
                    _press(*keys[start][0])
                    assert view() == start
                    for _again in range(3):
                        _press(key, mods)
                        assert view() == target, (start, target, view())
        # The button of the toolbar went back to Layout as well.
        _press(K.Key_F7)
        for _again in range(3):
            viewer._manage_btn.click()
            assert view() == "manage"
        _press(K.Key_Escape)
        assert view() == "preview"
        _press(K.Key_W, CTRL)
        for key in (K.Key_F6, K.Key_F7, K.Key_F5):
            _press(key, widget=win)
            assert win._nav_index == 0      # nothing is open
    finally:
        _close(win)


def test_layout_turns_its_pages_with_the_same_keys():
    win, _sv = _window()
    try:
        _press(K.Key_F7)
        assert win._nav_index == win._layout_index
        panel = win._by_nav[win._layout_index]
        pane, bar = panel._pane, panel._page_bar
        panel.apply_all.setChecked(True)
        assert _wait_for(lambda: pane._sheet_px is not None and bar.maximum() > 1)
        pane.setFocus()
        for key, mods, page in ((K.Key_Down, NONE, 1), (K.Key_Up, NONE, 0), (K.Key_End, NONE, bar.maximum()),
                                (K.Key_Home, CTRL, 0), (K.Key_PageDown, NONE, 1), (K.Key_Left, NONE, 0)):
            _press(key, mods)
            assert bar.value() == page, (key, bar.value(), page)
        _press(K.Key_2, CTRL)
        assert _wait_for(lambda: abs(pane._sheet_px[0] - (pane.label.width() - 16)) <= 3)
        _press(K.Key_PageDown)
        assert bar.value() == 0 and pane._scroll_y > 0
        _press(K.Key_G, CTRL)
        assert pane.navigation.page.hasFocus()
    finally:
        _close(win)


def test_pages_are_selected_and_turned_with_the_keyboard():
    win, _sv = _window()
    try:
        _press(K.Key_F6)
        panel = win.viewer._current()._manage_panel
        model, grid = panel.model, panel.grid
        _spin(20)

        def chosen():
            return [i for i, uid in enumerate(model.order) if uid in model.selected]

        _press(K.Key_Right)
        assert chosen() == [0]
        _press(K.Key_Right)
        assert chosen() == [1]
        _press(K.Key_Right, SHIFT)
        assert chosen() == [1, 2]
        _press(K.Key_Left, SHIFT)
        assert chosen() == [1]
        _press(K.Key_End)
        assert chosen() == [len(model.order) - 1]
        _press(K.Key_Home)
        uid = model.order[0]
        _press(K.Key_R, CTRL)
        assert model.get_rotation(uid) == 90
        _press(K.Key_R, CTRL | SHIFT)
        assert model.get_rotation(uid) == 0
        width = grid.card_width()
        _press(K.Key_Plus, CTRL)
        assert grid.card_width() > width

        # The numbers were typed; Del now means the pages. The number pad's as well.
        panel.sel_edit.setFocus()
        panel.sel_edit.setText("2")
        _press(K.Key_Return)
        before = list(model.order)
        _press(K.Key_Delete, Qt.KeyboardModifier.KeypadModifier)
        assert model.order == before[:1] + before[2:]
    finally:
        _close(win)


def test_files_are_selected_and_zoomed_with_the_keyboard():
    win, _sv = _window()
    try:
        files = MergeOrderWidget([FX["normal"], FX["single"], FX["color"]])
        win.viewer.tabs.setCurrentIndex(win.viewer.tabs.addTab(files, "merge"))
        _spin(20)
        grid = files._grid
        _press(K.Key_Right)
        _press(K.Key_Right, SHIFT)
        assert grid._selected == {0, 1}
        width = grid.card_width()
        _press(K.Key_Minus, CTRL)
        assert grid.card_width() < width
        _press(K.Key_PageUp, CTRL)
        assert win.viewer.tabs.currentIndex() == 0
    finally:
        _close(win)


def test_holding_ctrl_w_closes_one_document():
    win, sv = _window()
    try:
        win.viewer.open_file(FX["color"])
        assert _wait_for(lambda: win.viewer.tabs.count() == 2)
        _app.sendEvent(sv, QKeyEvent(QEvent.Type.KeyPress, K.Key_W, CTRL, "", True))
        assert win.viewer.tabs.count() == 2
        _press(K.Key_W, CTRL, sv)
        assert win.viewer.tabs.count() == 1
    finally:
        _close(win)


def test_keys_are_named_as_on_the_keyboard():
    language = i18n._CURRENT_LANG
    win = MainWindow()
    try:
        i18n._CURRENT_LANG = "en"
        assert i18n.key_text("Ctrl+Shift+S") == "Ctrl+Shift+S"
        i18n._CURRENT_LANG = "de"
        assert i18n.key_text("Ctrl+Shift+S") == "Strg+Umschalt+S"
        dialog = ShortcutList(win)
        texts = [label.text() for label in dialog.findChildren(QLabel)]
        assert "Strg+O" in texts and not any("Ctrl" in text for text in texts)
        dialog.deleteLater()
        used = [a.shortcut().toString() for a in win.actions() if not a.shortcut().isEmpty()]
        assert "F1" in used and len(used) == len(set(used)), used
    finally:
        i18n._CURRENT_LANG = language
        _close(win)
