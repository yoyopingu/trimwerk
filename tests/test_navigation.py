"""Exercise the navigation rail through the same input events as the user."""
from tests.support import FX, _app, _open_single_view, _settle
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from tools.shell.style import apply_theme_globally
from tools.theme import _TV, viewer_colours


def test_page_entry_commits_on_enter_and_survives_background_render():
    vp, sv = _open_single_view(FX["normal"])
    try:
        nav = sv._navigation
        assert not nav.previous.isEnabled() and nav.next.isEnabled()
        QTest.mouseClick(nav.page, Qt.MouseButton.LeftButton)
        _app.processEvents()
        assert nav.page.selectedText() == "1"
        QTest.keyClicks(nav.page, "4")
        sv._render()
        assert nav.page.text() == "4", "a render overwrote the page being typed"
        assert sv._current == 0, "typing must not navigate before Enter"
        QTest.keyClick(nav.page, Qt.Key.Key_Return)
        assert sv._current == 3 and nav.page.text() == "4"
        assert sv._view.hasFocus(), "page shortcuts must work after Enter"

        QTest.mouseClick(nav.next, Qt.MouseButton.LeftButton)
        assert sv._current == 4 and not nav.next.isEnabled()
        QTest.mouseClick(nav.previous, Qt.MouseButton.LeftButton)
        assert sv._current == 3 and nav.next.isEnabled()

        for text, expected in (("999", 4), ("0", 0), ("", 0)):
            nav.page.setFocus()
            nav.page.setText(text)
            QTest.keyClick(nav.page, Qt.Key.Key_Return)
            assert sv._current == expected
            assert nav.page.text() == str(expected + 1)

        nav.page.setFocus()
        nav.page.setText("3")
        QTest.keyClick(nav.page, Qt.Key.Key_Escape)
        assert sv._current == 0 and nav.page.text() == "1"
        nav.page.setFocus()
        nav.page.setText("4")
        sv._view.setFocus()
        assert sv._current == 0 and nav.page.text() == "1"

        sv._vbar.setValue(sv._vbar.maximum())
        assert _settle(vp, lambda: sv._current == 4)
        assert nav.page.text() == "5" and not nav.next.isEnabled()
        # The count must follow unsaved page-manager edits too.
        sv.model.order.pop()
        sv.refresh()
        assert nav.page.text() == "4" and nav.total.text().endswith("4")
        assert not nav.next.isEnabled()
    finally:
        vp.close()
        vp.deleteLater()
        _app.processEvents()


def test_rail_zoom_fit_actual_size_and_rulers():
    vp, sv = _open_single_view(FX["single"])
    try:
        nav = sv._navigation
        assert not nav.previous.isEnabled() and not nav.next.isEnabled()
        QTest.mouseClick(nav.zoom_in, Qt.MouseButton.LeftButton)
        assert sv._zoom > 1
        QTest.mouseClick(nav.zoom_out, Qt.MouseButton.LeftButton)
        assert abs(sv._zoom - 1) < 0.001
        QTest.mouseClick(nav.actual, Qt.MouseButton.LeftButton)
        assert _settle(vp, lambda: sv._render_task is None and nav.zoom.text() == "100%")
        QTest.keyClick(sv._view, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
        assert sv._zoom == 1 and sv._scroll_x == 0 and sv._scroll_y == 0
        QTest.mouseClick(nav.rulers, Qt.MouseButton.LeftButton)
        assert sv._rulers_on and sv._ruler_top.isVisible() and nav.rulers.isChecked()
        sv.toggle_rulers()
        assert not nav.rulers.isChecked() and not sv._ruler_top.isVisible()
    finally:
        vp.close()
        vp.deleteLater()
        _app.processEvents()


def test_rail_fits_small_view_and_theme_switch_preserves_navigation():
    vp, sv = _open_single_view(FX["normal"], 640, 500)
    old_theme = "dark" if _TV["viewer_bg"] == viewer_colours("dark")["viewer_bg"] else "light"
    try:
        sv.go_to(3)
        nav = sv._navigation
        for theme in ("light", "dark"):
            apply_theme_globally(theme)
            _app.processEvents()
            assert nav.page.text() == "3" and sv._current == 2
            for widget in (nav.pen, nav.rulers, nav.page, nav.previous, nav.next,
                           nav.zoom_in, nav.zoom_out, nav.actual):
                assert widget.isVisible() and nav.rect().contains(widget.geometry())
            assert nav.page.height() >= 26, "global input styles squeezed the page field"
        nav.set_document(12345, 99999)
        assert nav.page.width() >= nav.page.fontMetrics().horizontalAdvance("99999") + 10
        assert nav.width() >= nav.total.sizeHint().width() + 10
    finally:
        apply_theme_globally(old_theme)
        vp.close()
        vp.deleteLater()
        _app.processEvents()


def test_horizontal_scrollbar_resize_finishes_at_the_current_zoom():
    vp, sv = _open_single_view(FX["normal"])
    try:
        sv._zoom = 3
        sv._render()
        assert _settle(vp, lambda: sv._render_task is None and not sv._showing_provisional)
        assert sv._hbar.isVisible()
        # A portrait sheet is fitted by height here. Introducing the scrollbar
        # takes height away, even though the outer viewer widget never resizes.
        assert sv._last_pm.height() == (sv._view.height() - 16) * 3
        sv._zoom_fit()
        assert _settle(vp, lambda: sv._render_task is None and not sv._showing_provisional)
        assert not sv._hbar.isVisible()
        assert sv._last_pm.height() == sv._view.height() - 16
        sv._zoom = 12
        sv._render()
        assert _settle(vp, lambda: sv._region_task is None and not sv._showing_provisional)
        assert sv._region_img is not None
        vp.resize(vp.width() - 40, vp.height())
        assert _settle(vp, lambda: sv._region_task is None and not sv._showing_provisional)
    finally:
        vp.close()
        vp.deleteLater()
        _app.processEvents()


def test_ctrl_1_keeps_pdf_points_at_physical_size_across_monitors_and_windows():
    vp, sv = _open_single_view(FX["mixed"], 1000, 700)
    try:
        # QScreen's physical DPI is already expressed in the logical pixels
        # used by widget geometry. Model two monitors with different density.
        dpi = [90.0]
        sv._physical_dpi = lambda: dpi[0]
        QTest.keyClick(sv._view, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)

        def settled_at_true_size():
            if sv._render_task is not None or sv._region_task is not None:
                return False
            if sv._showing_provisional or sv._last_pm is None:
                return False
            expected = sv._page_w_pt * dpi[0] / 72.0
            return abs(sv._last_pm.width() - expected) <= 1

        assert _settle(vp, settled_at_true_size)
        assert sv._physical_size_mode and sv._zoom_lbl.text() == "100%"
        first_zoom = sv._zoom

        vp.resize(760, 540)
        assert _settle(vp, settled_at_true_size)
        assert sv._zoom != first_zoom, "fit-relative zoom did not follow the viewport"

        dpi[0] = 180.0
        sv._screen_changed()
        assert _settle(vp, settled_at_true_size)
        assert sv._zoom_lbl.text() == "100%"

        sv.next_page()
        assert _settle(vp, lambda: sv._current == 1 and settled_at_true_size())
        assert abs(sv._page_w_pt - 500) < 1
        QTest.keyClick(sv._view, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
        assert not sv._physical_size_mode and sv._zoom == 1
    finally:
        vp.close()
        vp.deleteLater()
        _app.processEvents()


def test_cards_of_another_size_show_the_same_pages():
    """Back from "show all" the grid stood near the first page, wherever one had
    been, and zooming drifted away whenever a row got more or fewer cards."""
    from tests.test_manage import _manage
    from tools.viewer.navigation import GridNavigation

    tab, panel = _manage(60, "grid_place.pdf")
    try:
        tab.resize(1000, 700)
        tab.show()
        tab._enter_manage()
        QTest.qWait(250)
        nav = tab._manage_view.findChild(GridNavigation)
        grid, bar = panel.grid, tab._manage_widget.verticalScrollBar()
        for width in (160, 300, 700):               # the last one: a single column
            grid.set_card_width(width)
            QTest.qWait(200)
            for share in (0, .4, .77, 1):
                bar.setValue(round(bar.maximum() * share))
                value, seen = bar.value(), nav.seen()
                for _ in range(2):
                    nav.fit.click()
                    QTest.qWait(150)
                    assert grid.card_width() < width
                    nav.fit.click()
                    QTest.qWait(150)
                    assert (bar.value(), nav.seen()) == (value, seen), (width, share)

        grid.set_card_width(300)
        QTest.qWait(200)
        bar.setValue(round(bar.maximum() * .6))
        value, first = bar.value(), nav.seen()[0]
        for _ in range(4):
            grid.zoom_in()
            seen = nav.seen()
            assert seen[0] - 1 <= first <= seen[1] + 1, (first, seen)
        for _ in range(4):
            grid.zoom_out()
        assert grid.card_width() in (300, 320, 280) and nav.seen()[0] <= first <= nav.seen()[1]
    finally:
        tab.close()
        tab.deleteLater()
        _app.processEvents()


def test_grid_column_names_the_pages_in_sight_and_can_show_them_all():
    """A grid shows many pages: no page number, no percentage. The column says
    which pages are in sight, moves on by whole rows, and shows all at once."""
    from tests.test_manage import _manage
    from tools.viewer.navigation import GridNavigation

    def pause():
        QTest.qWait(250)        # the grid lets a new size settle for 120 ms

    tab, panel = _manage(23, "grid_column.pdf")
    try:
        tab.resize(1000, 700)
        tab.show()
        tab._enter_manage()
        pause()
        nav = tab._manage_view.findChild(GridNavigation)
        grid, bar = panel.grid, tab._manage_widget.verticalScrollBar()
        grid.set_card_width(160)
        pause()
        columns, count, pitch, height = grid.row_geometry()
        assert count == 23 and columns > 1 and bar.maximum() > 0

        first, last = nav.seen()
        assert first == 0 and nav.range.text() == f"1–{last + 1}"
        assert nav.total.text().endswith("23") and not nav.previous.isEnabled()

        # Down to the end without skipping a page, and back up again.
        reached = last
        while nav.next.isEnabled():
            before = bar.value()
            nav.next.click()
            first, last = nav.seen()
            assert bar.value() > before and first <= reached + 1, (first, reached)
            reached = last
        assert reached == 22
        while nav.previous.isEnabled():
            before, top = bar.value(), nav.seen()[0]
            nav.previous.click()
            assert bar.value() < before and nav.seen()[1] >= top - 1
        assert nav.seen()[0] == 0

        nav.fit.click()
        pause()
        assert bar.maximum() == 0 and nav.seen() == (0, 22) and nav.fit.isChecked()
        nav.fit.click()
        pause()
        assert grid.card_width() == 160 and not nav.fit.isChecked()

        # Zooming by hand ends "show all" instead of being undone by it.
        nav.fit.click()
        grid.zoom_in()
        chosen = grid.card_width()
        assert not nav.fit.isChecked()
        tab.resize(900, 600)
        pause()
        assert grid.card_width() == chosen
    finally:
        tab.close()
        tab.deleteLater()
        _app.processEvents()
