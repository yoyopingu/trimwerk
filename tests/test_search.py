"""The search in the toolbar: what it finds, where it leads, what it leaves alone."""
import os

import pikepdf
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from tests.support import FX, _TMP, _app, _spin, _wait_for
from tools.app_state import AppState
from tools.render.region import page_chars, page_size_pt
from tools.render.search import PageText, find_on_page, wanted_text
from tools.viewer.search_marks import SearchMarks


def _letters(text):
    """Letters in lines of ten, for PageText."""
    out, x, y = [], 0, 0
    for letter in text:
        if letter == "\n":
            out.append((letter, None))
            x, y = 0, y + 1
        else:
            box = None if letter == " " else (x / 20, y / 10, (x + .9) / 20, (y + .8) / 10)
            out.append((letter, box))
            x += 1
    return out


def _found(text, typed):
    return PageText(_letters(text), False).find(wanted_text(typed))


def test_what_counts_as_the_same_text():
    assert len(_found("Haus haus HAUS", "hAuS")) == 3
    assert len(_found("Straße", "STRASSE")) == 1
    assert len(_found("O\ufb03ce", "office")) == 1
    assert len(_found("der  große\nTag", " große   tag ")) == 1
    assert len(_found("Druck\x02\nvorstufe", "Druckvorstufe")) == 1
    assert len(_found("Ba\u0308r und B\u00e4r", "b\u00e4r")) == 2
    assert not _found("B\u00e4r", "Ba"), "a letter without its dots is another letter"
    assert not _found("abc", "") and not _found("", "a")


def test_a_place_over_a_line_break_has_a_box_for_each_line():
    (boxes,) = _found("mit gro\nßer Tag", "gro ßer")
    assert len(boxes) == 2 and boxes[0][1] < boxes[1][1], boxes


def _cropped(name, box, rotate=0):
    path = os.path.join(_TMP, name)
    with pikepdf.open(FX["normal"]) as doc:
        doc.pages[0].obj["/CropBox"] = pikepdf.Array(box)
        doc.pages[0].obj["/Rotate"] = rotate
        doc.save(path)
    return path


def test_letters_lie_where_a_cropped_or_turned_page_shows_them():
    """They were measured from the uncropped sheet, so text on a cropped page
    could be neither selected nor marked."""
    for rotate in (0, 90, 180, 270):
        path = _cropped(f"search_crop_{rotate}.pdf", [50, 300, 400, 800], rotate)
        width, height = page_size_pt(path, 0)
        for _letter, x0, y0, x1, y1 in page_chars(path, 0, 1.0):
            assert 0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height, rotate
        places, unreadable = find_on_page(path, 0, 0, "page 1")
        assert len(places) == 1 and not unreadable
    # What was cut away is not found any more.
    path = _cropped("search_cut.pdf", [50, 100, 400, 600])
    places, unreadable = find_on_page(path, 0, 0, "page")
    assert not places and unreadable


def _window():
    from tools.shell.window import MainWindow
    win = MainWindow()
    win.resize(1280, 800)
    win.show()
    return win


def _shut(win):
    win.close()
    win.deleteLater()
    _app.processEvents()


def _type(win, text):
    field = win.viewer._search_field
    field.edit.setFocus()
    field.edit.selectAll()
    QTest.keyClicks(field.edit, text)
    search = win.viewer.search
    assert _wait_for(lambda: not search._typing.isActive() and not search._running)
    _spin(5)
    return field


def test_the_field_leads_through_the_places_and_never_runs_a_tool():
    win = _window()
    try:
        viewer = win.viewer
        field = viewer._search_field
        assert not field.isEnabled()
        viewer.open_file(FX["normal"])
        _spin(10)
        assert field.isEnabled() and field.width() == field.FOLDED
        edge = field.geometry().right()
        single = viewer.tabs.currentWidget().single
        single.go_to(3)
        # An open tool has Enter for itself, everywhere but in this field.
        ocr = next(i for i, p in enumerate(win._by_nav) if type(p).__name__ == "OcrPanel")
        win._switch(ocr)
        _spin(3)        # it gives the page the keyboard a moment later
        ran = []
        win._by_nav[ocr]._enter_pressed = lambda: ran.append(1)
        viewer.open_search()
        _spin(15)
        assert field.is_open and field.geometry().right() == edge
        _type(win, "page")
        assert field.count.text() == "3 von 5 Seiten", field.count.text()
        assert single._current == 2, "the search begins at the page in sight"
        QTest.keyClick(field.edit, Qt.Key.Key_Return)
        assert single._current == 3 and field.count.text().startswith("4 ")
        QTest.keyClick(field.edit, Qt.Key.Key_Enter)
        QTest.keyClick(field.edit, Qt.Key.Key_Return)
        assert single._current == 0, "after the last place comes the first"
        QTest.keyClick(field.edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        assert single._current == 4
        assert not ran and win._nav_index == ocr
        # The marks are about the page shown.
        assert [now for _boxes, now in single._view.search_marks()] == [True]
        # Without a place it goes back to where one was.
        _type(win, "pagex")
        assert field.count.property("bad") and not field.next.isEnabled()
        assert not SearchMarks.get().on(single.model, 4)
        QTest.keyClick(field.edit, Qt.Key.Key_Escape)
        _spin(15)
        assert not field.is_open and field.width() == field.FOLDED
        assert win._nav_index == ocr, "Escape closed more than the search"
        # What was typed is still there the next time.
        viewer.open_search()
        assert field.edit.text() == "pagex"
    finally:
        _shut(win)


def test_the_arrows_go_through_the_pages_with_a_match_only():
    path = os.path.join(_TMP, "search_pages.pdf")
    with pikepdf.open(FX["normal"]) as doc:
        font = doc.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica))
        for index, word in enumerate(("other", "folio", "other", "folio", "folio")):
            page = doc.pages[index]
            page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
            page.Contents = doc.make_stream("\n".join(
                f"BT /F1 20 Tf 60 {700 - 60 * line} Td ({word}) Tj ET"
                for line in range(3)).encode())
        doc.save(path)
    win = _window()
    try:
        viewer = win.viewer
        viewer.open_file(path)
        _spin(10)
        single = viewer.tabs.currentWidget().single
        viewer.open_search()
        field = _type(win, "folio")
        assert field.count.text() == "1 von 3 Seiten" and single._current == 1
        assert field.count.toolTip().endswith(" 2, 4-5"), field.count.toolTip()
        assert len(single._view.search_marks()) == 3, "all places of the page are marked"
        seen = []
        for key in (Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Up):
            QTest.keyClick(field.edit, key)
            seen.append(single._current)
        assert seen == [3, 4, 1, 4], seen
        field.previous.click()
        assert single._current == 3 and field.count.text() == "2 von 3 Seiten"
        field.next.click()
        viewer._search_step(-1)
        assert single._current == 3 and field.edit.hasFocus()
        # Sideways the arrows still belong to the text.
        QTest.keyClick(field.edit, Qt.Key.Key_Left)
        assert field.edit.cursorPosition() == 4 and single._current == 3
        # The page manager is led to the same pages, and nothing gets selected.
        viewer._manage_btn.click()
        field.edit.setFocus()
        _spin(5)
        QTest.keyClick(field.edit, Qt.Key.Key_Down)
        assert viewer.search.current[0] == 4
        assert not viewer.tabs.currentWidget().model.selected
        # All of it can be read where the toolbar has little room.
        field.setFixedWidth(field.NARROW)
        _spin(3)
        assert field.count.width() >= field.count.sizeHint().width()
        assert field.edit.width() >= 30
        field.grab().save(os.environ.get("TRIMWERK_SHOT", os.path.join(_TMP, "field.png")))
    finally:
        _shut(win)


def test_an_empty_field_folds_up_when_it_is_left():
    win = _window()
    try:
        win.viewer.open_file(FX["normal"])
        _spin(5)
        win.viewer.open_search()
        assert win.viewer._search_field.is_open
        win.viewer.tabs.currentWidget().single._view.setFocus()
        _spin(3)
        assert not win.viewer._search_field.is_open
    finally:
        _shut(win)


def test_the_search_is_about_the_pages_as_they_are_arranged():
    win = _window()
    try:
        viewer = win.viewer
        viewer.open_file(FX["normal"])
        _spin(5)
        tab = viewer.tabs.currentWidget()
        tab.model.order = tab.model.order[::-1]
        viewer.open_search()
        field = _type(win, "page 5")
        assert field.count.text() == "1 von 1 Seite" and viewer.search.current[0] == 0
        # Moved while the search is open: found again, where it is now.
        tab.model.order = tab.model.order[::-1]
        AppState.get().history_changed.emit()
        assert _wait_for(lambda: viewer.search.current is not None
                         and viewer.search.current[0] == 4)
        assert tab.single._current == 0, "a change of the pages turned the page"
        # Another document in front: its places, and none in a list of files.
        viewer.open_file(FX["single"])
        assert _wait_for(lambda: field.count.property("bad"))
        viewer.show_merge_tab([FX["normal"], FX["single"]])
        _spin(5)
        assert not field.is_open and not field.isEnabled()
    finally:
        _shut(win)


def test_a_change_of_the_document_does_not_lose_what_was_typed():
    """A page that finished drawing just then restarted the search without the
    way to the place, and the page stayed where it was."""
    win = _window()
    try:
        viewer = win.viewer
        viewer.open_file(FX["normal"])
        _spin(5)
        viewer.open_search()
        QTest.keyClicks(viewer._search_field.edit, "page 4")
        viewer.search.document_changed()
        assert viewer.search._typing.isActive()
        viewer.search.search(go=True)
        viewer.tabs.currentWidget().model.rotations[0] = 90
        viewer.search.document_changed()
        assert _wait_for(lambda: viewer.tabs.currentWidget().single._current == 3)
    finally:
        _shut(win)


def test_every_view_goes_to_the_place():
    win = _window()
    try:
        viewer = win.viewer
        viewer.open_file(FX["normal"])
        _spin(5)
        tab = viewer.tabs.currentWidget()
        viewer.open_search()
        field = _type(win, "page")
        viewer._toggle_manage()
        _spin(10)
        selected = set(tab.model.selected)
        bar = tab._manage_widget.verticalScrollBar()
        viewer.show_found(4, None)
        assert bar.value() > 0 and tab.model.selected == selected
        assert tab._manage_panel.grid._materialize(4).search_marks()
        win._show_layout()
        _spin(10)
        crop = win._by_nav[win._layout_index]
        QTest.keyClick(field.edit, Qt.Key.Key_Return)
        assert crop.shown_position() == viewer.search.current[0]
        win._switch(win._nup_index)
        nup = win._by_nav[win._nup_index]
        _spin(10)
        viewer.show_found(4, None)
        assert _wait_for(lambda: nup._page_bar.maximum() == 1)
        viewer.show_found(0, None)
        viewer.show_found(4, None)
        assert nup._sheet_index == 1
        win._switch(win._booklet_index)
        booklet = win._by_nav[win._booklet_index]
        assert _wait_for(lambda: booklet._sides)
        viewer.show_found(3, None)
        assert 3 in booklet._sides[booklet._sheet_index]
    finally:
        _shut(win)


def test_pages_without_text_are_named_and_lead_to_text_recognition():
    path = os.path.join(_TMP, "search_scan.pdf")
    with pikepdf.open(FX["normal"]) as doc:
        # A drawing, and a page with nothing on it, which is not a scan.
        doc.pages[1].Contents = doc.make_stream(b"0 0 200 300 re f")
        doc.pages[2].Contents = doc.make_stream(b"")
        doc.save(path)
    win = _window()
    try:
        viewer = win.viewer
        viewer.open_file(path)
        _spin(5)
        viewer.open_search()
        _type(win, "page")
        assert viewer._scan_hint.isHidden(), "something was found"
        _type(win, "xylophon")
        hint = viewer._scan_hint
        assert not hint.isHidden() and "Seite 2 " in hint.text.text()
        field = viewer._search_field
        assert hint.geometry().right() == field.mapTo(viewer, field.rect().topRight()).x()
        hint.button.click()
        assert hint.isHidden() and not field.is_open
        assert type(win._by_nav[win._nav_index]).__name__ == "OcrPanel"
    finally:
        _shut(win)


def test_a_place_on_an_enlarged_page_is_scrolled_into_sight():
    win = _window()
    try:
        viewer = win.viewer
        viewer.open_file(FX["normal"])
        _spin(10)
        single = viewer.tabs.currentWidget().single
        single._apply_zoom(6)
        single._scroll_y = 1e6
        single._render()
        viewer.open_search()
        _type(win, "1")
        assert _wait_for(lambda: single._reveal is None and not single._showing_provisional)
        (boxes, _now), = single._view.search_marks()
        width, height = single._page_px(single._display_scale(single._zoom))
        x, y = single._page_origin(width, height)
        x0, y0, x1, y1 = boxes[0]
        assert 0 <= x + x0 * width and x + x1 * width <= single._view.width()
        assert 0 <= y + y0 * height and y + y1 * height <= single._view.height(), (
            y, height, boxes, single._scroll_y, single._view.height(), single._zoom, single._page_h_pt)
    finally:
        _shut(win)
