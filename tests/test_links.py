"""Clicking the links of a page, and the bookmarks beside it."""
import os
from unittest.mock import patch

from tests.support import _TMP, _app, _spin, _wait_for

from PyQt6.QtCore import QEvent, QPoint, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtTest import QTest
import pikepdf
from pikepdf import Array, Dictionary, Name, String
from reportlab.pdfgen import canvas

from tools.render import document_cache
from tools.render.links import bookmarks, page_links
from tools.shell.window import MainWindow


def _file(name, *, cropbox=None):
    """Three pages. The first has a link to page 3, one by name to page 2, one
    to the web and one that would start a program."""
    plain = os.path.join(_TMP, "plain-" + name)
    sheet = canvas.Canvas(plain, pagesize=(400, 600))
    for number in (1, 2, 3):
        sheet.drawString(60, 500, f"Seite {number}")
        sheet.showPage()
    sheet.save()
    path = os.path.join(_TMP, name)
    with pikepdf.open(plain) as pdf:
        pages = [page.obj for page in pdf.pages]

        def link(y, **entries):
            return pdf.make_indirect(Dictionary(
                Type=Name.Annot, Subtype=Name.Link, Rect=[50, y, 250, y + 40], **entries))
        pages[0].Annots = Array([
            link(400, Dest=Array([pages[2], Name.XYZ, 0, 300, 0])),
            link(320, Dest=String("zwei")),
            link(240, A=Dictionary(S=Name.URI, URI=String("https://example.org/"))),
            link(160, A=Dictionary(S=Name.Launch, F=String("rm")))])
        if cropbox:
            pages[0].CropBox = Array(cropbox)
        pdf.Root.Names = Dictionary(Dests=Dictionary(
            Names=Array([String("zwei"), Array([pages[1], Name.Fit])])))
        with pdf.open_outline() as outline:
            first = pikepdf.OutlineItem("Anfang", 0)
            first.children.append(pikepdf.OutlineItem("Ende", 2))
            outline.root.extend([first, pikepdf.OutlineItem("Mitte", 1)])
        pdf.save(path)
    return path


def _open(path):
    window = MainWindow()
    window.show()
    window.viewer.open_file(path)
    single = window.viewer.tabs.currentWidget().single
    assert _wait_for(lambda: len(single.links._found) == 3 and single._view._pixmap is not None
                     and not single._showing_provisional), single.links._found
    return window, single


def _shut(window):
    window.close()
    window.deleteLater()


def _spot(single, x, y):
    """A place of the page, in its own points from the bottom left, on screen."""
    sheet = single._view._sheet_rect()
    return QPoint(round(sheet.x() + x / 400 * sheet.width()),
                  round(sheet.y() + (1 - y / 600) * sheet.height()))


def test_a_click_on_a_link_goes_there_and_alt_left_comes_back():
    window, single = _open(_file("links.pdf"))
    try:
        canvas_ = single._view
        for y, page in ((420, 2), (340, 1)):
            at = _spot(single, 100, y)
            QTest.mouseMove(canvas_, at)
            assert canvas_.cursor().shape() == Qt.CursorShape.PointingHandCursor
            assert canvas_.toolTip() == f"Seite {page + 1}"
            QTest.mouseClick(canvas_, Qt.MouseButton.LeftButton, pos=at)
            assert single._current == page
            QTest.keyClick(canvas_, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
            assert single._current == 0
            assert _wait_for(lambda: len(single.links._found) == 3
                             and not single._showing_provisional)
        QTest.keyClick(canvas_, Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
        assert single._current == 1
    finally:
        _shut(window)


def test_alt_gr_and_the_number_pad_go_back_like_alt():
    window, single = _open(_file("altgr.pdf"))
    try:
        keypad = Qt.KeyboardModifier.KeypadModifier
        # AltGr on Linux: no modifier Qt knows, only the keyboard's Mod5 bit.
        for modifiers, native in ((keypad | Qt.KeyboardModifier.AltModifier, 0),
                                  (Qt.KeyboardModifier.NoModifier, 0x80)):
            QTest.mouseClick(single._view, Qt.MouseButton.LeftButton,
                             pos=_spot(single, 100, 420))
            assert single._current == 2
            _app.sendEvent(single._view, QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_Left, modifiers, 0, 0, native))
            assert single._current == 0, (modifiers, native)
            assert _wait_for(lambda: len(single.links._found) == 3
                             and not single._showing_provisional)
    finally:
        _shut(window)


def test_web_links_open_and_programs_do_not():
    window, single = _open(_file("web.pdf"))
    try:
        with patch("tools.viewer.links.QDesktopServices.openUrl") as opened:
            QTest.mouseClick(single._view, Qt.MouseButton.LeftButton, pos=_spot(single, 100, 260))
            QTest.mouseClick(single._view, Qt.MouseButton.LeftButton, pos=_spot(single, 100, 180))
        assert [call.args[0].toString() for call in opened.call_args_list] == [
            "https://example.org/"]
        assert single._current == 0
    finally:
        _shut(window)


def test_a_drag_over_a_link_follows_nothing():
    window, single = _open(_file("drag.pdf"))
    try:
        QTest.mousePress(single._view, Qt.MouseButton.LeftButton, pos=_spot(single, 60, 420))
        QTest.mouseMove(single._view, _spot(single, 240, 420))
        QTest.mouseRelease(single._view, Qt.MouseButton.LeftButton, pos=_spot(single, 240, 420))
        assert single._current == 0
    finally:
        _shut(window)


def test_a_link_stays_in_place_on_a_cropped_and_turned_page():
    window, single = _open(_file("cropped.pdf", cropbox=[25, 100, 325, 550]))
    try:
        x0, y0, x1, y1 = single.links._found[0][0]
        assert abs(x0 - 25 / 300) < .01 and abs(y0 - (550 - 440) / 450) < .01
        single.model.selected = {single.model.order[0]}
        single.model.rotate_selected(90)
        single.refresh()
        assert _wait_for(lambda: single.links._found
                         and abs(single.links._found[0][0][2] - (1 - y0)) < .01)
    finally:
        _shut(window)


def test_bookmarks_show_the_places_as_the_pages_stand_now():
    window, single = _open(_file("marks.pdf"))
    try:
        button = single._navigation.bookmarks
        assert _wait_for(button.isEnabled)
        single.model.order = [2, 0]             # page 2 is gone, 3 comes first
        single.refresh()
        QTest.keyClick(single._view, Qt.Key.Key_F4)
        column = single.bookmarks.column
        assert column.isVisible() and not window._title_bar.isHidden()
        tree = column.tree
        items = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
        assert [(i.text(0), i.text(1)) for i in items] == [("Anfang", "2"), ("Mitte", "")]
        child = items[0].child(0)
        assert (child.text(0), child.text(1)) == ("Ende", "1")
        single.go_to(2)
        assert tree.currentItem() is items[0]
        tree.itemClicked.emit(child, 0)
        assert single._current == 0 and tree.currentItem() is child
        tree.itemClicked.emit(items[1], 0)      # its page is gone
        assert single._current == 0
        QTest.keyClick(single._view, Qt.Key.Key_Escape)
        assert not column.isVisible() and not button.isChecked()
    finally:
        window.viewer.tabs.currentWidget().model.order = [0, 1, 2]
        _shut(window)


def test_keys_in_the_bookmarks_stay_there():
    window, single = _open(_file("keys.pdf"))
    try:
        assert _wait_for(single._navigation.bookmarks.isEnabled)
        single._navigation.bookmarks.click()
        tree = single.bookmarks.column.tree
        tree.setFocus()
        QTest.keyClick(tree, Qt.Key.Key_Down)           # "Anfang" to "Ende", page 3
        QTest.keyClick(tree, Qt.Key.Key_Down)           # "Mitte", page 2
        assert tree.currentItem().text(0) == "Mitte" and single._current == 0
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            QTest.keyClick(tree, key)
            assert single._current == 1
        for key in (Qt.Key.Key_Right, Qt.Key.Key_Space):
            QTest.keyClick(tree, key)
            assert single._current == 1, key
        # A double click is one jump, so one step leads back.
        single.links._back.clear()
        single.go_to(1)
        item = tree.topLevelItem(1)
        at = tree.visualItemRect(item).center()
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=at)
        QTest.mouseDClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=at)
        assert single._current == 1 and len(single.links._back) == 1, single.links._back
    finally:
        _shut(window)


def test_a_document_without_bookmarks_greys_the_button():
    path = os.path.join(_TMP, "bare.pdf")
    sheet = canvas.Canvas(path)
    sheet.showPage()
    sheet.save()
    window = MainWindow()
    try:
        window.show()
        window.viewer.open_file(path)
        single = window.viewer.tabs.currentWidget().single
        _spin(20)
        assert not single._navigation.bookmarks.isEnabled()
    finally:
        _shut(window)


def test_a_job_nobody_waits_for_caches_no_document():
    path = _file("unwanted.pdf")
    document_cache.close_all()
    for read in (lambda: page_links(path, 0, wanted=lambda: False),
                 lambda: bookmarks(path, wanted=lambda: False)):
        try:
            read()
        except document_cache.Unwanted:
            pass
        else:
            raise AssertionError("the document was read")
    assert not document_cache.stats()["open"]
