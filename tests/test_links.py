"""Clicking the links of a page, and the bookmarks beside it."""
import os
import sys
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
from tools.viewer.bookmarks import BookmarkColumn, Bookmarks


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
        linux_alt_gr = [(Qt.KeyboardModifier.NoModifier, 0x80)] if sys.platform != "win32" else []
        for modifiers, native in ((keypad | Qt.KeyboardModifier.AltModifier, 0), *linux_alt_gr):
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


def _column(view):
    """The bookmark column standing in this view."""
    return next(c for c in view.findChildren(BookmarkColumn) if c.isVisible())


def _listed(window, view):
    """Open the column if it is not, and wait for it to be filled."""
    assert _wait_for(lambda: Bookmarks.get().available)
    if not Bookmarks.get().open:
        QTest.keyClick(window.viewer.tabs.currentWidget(), Qt.Key.Key_F4)
    _spin(10)
    return _column(view).tree


def _rows(tree):
    found, waiting = [], [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    while waiting:
        item = waiting.pop(0)
        found.append(item)
        waiting[:0] = [item.child(i) for i in range(item.childCount())]
    return found


def _lit(tree):
    return [item.text(0) for item in _rows(tree) if item.isSelected()]


def _click(tree, title, modifiers=Qt.KeyboardModifier.NoModifier):
    item = next(i for i in _rows(tree) if i.text(0) == title)
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, modifiers,
                     tree.visualItemRect(item).center())
    _spin(10)


def test_bookmarks_show_the_places_as_the_pages_stand_now():
    window, single = _open(_file("marks.pdf"))
    try:
        single.model.order = [2, 0]             # page 2 is gone, 3 comes first
        single.refresh()
        tree = _listed(window, single)
        assert _wait_for(lambda: [(i.text(0), i.text(1)) for i in _rows(tree)] == [
            ("Anfang", "2"), ("Ende", "1"), ("Mitte", "")])
        single.go_to(2)
        assert _wait_for(lambda: _lit(tree) == ["Anfang"])
        _click(tree, "Ende")
        assert single._current == 0 and _lit(tree) == ["Ende"]
        _click(tree, "Mitte")                   # its page is gone
        assert single._current == 0
        # Beside the tools, not instead of them.
        assert window._tool_column.isVisible() or window.viewer.tool_in_front() is window.viewer
        QTest.keyClick(single._view, Qt.Key.Key_F4)
        assert not any(c.isVisible() for c in window.findChildren(BookmarkColumn))
        assert not single._navigation.bookmarks.isChecked()
    finally:
        window.viewer.tabs.currentWidget().model.order = [0, 1, 2]
        _shut(window)


def test_in_the_page_manager_a_bookmark_picks_its_chapter():
    window, single = _open(_file("chapters.pdf"))
    try:
        tab = window.viewer.tabs.currentWidget()
        assert _wait_for(lambda: Bookmarks.get().available)
        QTest.keyClick(tab, Qt.Key.Key_F6)
        assert tab.in_manage_mode()
        tree = _listed(window, tab._manage_view)
        # "Anfang" reaches to "Mitte", the next one on its level.
        assert _wait_for(lambda: [(i.text(0), i.text(1)) for i in _rows(tree)] == [
            ("Anfang", "1"), ("Ende", "3"), ("Mitte", "2-3")]), [
            (i.text(0), i.text(1)) for i in _rows(tree)]
        _click(tree, "Mitte")
        # Every entry whose pages are all picked is lit.
        assert tab.model.selected == {1, 2} and _lit(tree) == ["Ende", "Mitte"]
        _click(tree, "Anfang", Qt.KeyboardModifier.ControlModifier)
        assert tab.model.selected == {0, 1, 2}
        _click(tree, "Anfang")
        assert tab.model.selected == {0}
    finally:
        _shut(window)


def test_the_column_stays_in_the_layout_view():
    window, single = _open(_file("layout.pdf"))
    try:
        _listed(window, single)
        QTest.keyClick(window.viewer.tabs.currentWidget(), Qt.Key.Key_F7)
        pane = window.viewer.active_tool_preview
        assert pane is not None
        _spin(30)
        tree = _column(pane).tree
        assert _wait_for(lambda: window.viewer.search_position() == 0)
        _click(tree, "Mitte")
        assert _wait_for(lambda: window.viewer.search_position() == 1)
        QTest.keyClick(pane, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
        assert _wait_for(lambda: window.viewer.search_position() == 0)
    finally:
        _shut(window)


def test_keys_in_the_bookmarks_stay_there():
    window, single = _open(_file("keys.pdf"))
    try:
        tree = _listed(window, single)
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
        _spin(10)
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


def test_the_column_leads_the_greys_and_the_booklet():
    window, single = _open(_file("sides.pdf"))
    try:
        _listed(window, single)
        viewer = window.viewer
        for key, side in ((Qt.Key.Key_F7, window._booklet_index), (None, window._grey_index)):
            if key:
                QTest.keyClick(viewer.tabs.currentWidget(), key)
            window._switch(side)
            _spin(50)
            panel = window._by_nav[side]
            tree = _column(panel).tree
            assert _wait_for(lambda: [i.text(1) for i in _rows(tree)] == ["1", "3", "2"])
            _click(tree, "Mitte")
            _spin(50)
    finally:
        _shut(window)


def _uri_pdf(name, uris):
    sheet_path = os.path.join(_TMP, "base-" + name)
    sheet = canvas.Canvas(sheet_path, pagesize=(400, 600))
    for number in (1, 2, 3):
        sheet.drawString(60, 500, f"Seite {number}")
        sheet.showPage()
    sheet.save()
    path = os.path.join(_TMP, name)
    with pikepdf.open(sheet_path) as pdf:
        pages = [p.obj for p in pdf.pages]
        annots = Array([])
        for i, uri in enumerate(uris):
            y = 500 - 60 * i
            annots.append(pdf.make_indirect(Dictionary(
                Type=Name.Annot, Subtype=Name.Link, Rect=Array([50, y, 250, y + 40]),
                A=Dictionary(S=Name.URI, URI=String(uri)))))
        # A non-URI internal destination link on the same page must survive too.
        annots.append(pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Link, Rect=Array([50, 20, 250, 60]),
            Dest=Array([pages[2], Name.Fit]))))
        pages[0].Annots = annots
        with pdf.open_outline() as outline:
            root = outline.root
            bad = pikepdf.OutlineItem(
                "Bad URI", action=Dictionary(S=Name.URI, URI=String("http://[::1")))
            child2 = pikepdf.OutlineItem("Second child", 1)
            parent = pikepdf.OutlineItem("Parent", 0)
            parent.children.extend([
                pikepdf.OutlineItem("Good child", 1),
                bad,
                child2,
            ])
            root.extend([parent, pikepdf.OutlineItem("Sibling", 2)])
        pdf.save(path)
    return path


def test_malformed_uri_links_drop_only_the_broken_entries():
    urls = ["https://example.com/page", "mailto:a@b.c", "http://[::1",
            "http://exam／ple.com", "http:foo"]
    path = _uri_pdf("bad-uri-links.pdf", urls)
    found = page_links(path, 0)
    targets = [t for _, t in found]
    assert ("web", "https://example.com/page") in targets
    assert ("web", "mailto:a@b.c") in targets
    assert sum(1 for t in targets if t[0] == "web") == 2, targets
    assert ("page", 2, None) in targets or any(
        t[0] == "page" and t[1] == 2 for t in targets), targets


def test_malformed_uri_bookmark_keeps_siblings_and_parent_structure():
    path = _uri_pdf("bad-uri-marks.pdf", [])
    entries = bookmarks(path)
    rows = [(depth, title, target) for depth, title, target, _open in entries]
    assert [(d, t) for d, t, _ in rows] == [
        (0, "Parent"), (1, "Good child"), (1, "Bad URI"),
        (1, "Second child"), (0, "Sibling")]
    by_title = {t: target for _d, t, target in rows}
    assert by_title["Bad URI"] is None
    assert by_title["Good child"][0] == "page" and by_title["Good child"][1] == 1
    assert by_title["Sibling"][1] == 2

    # Per-entry exception guard: even a non-ValueError failure on one bookmark
    # must not drop its later siblings or parent's sibling.
    import tools.render.links as rl
    real_target = rl._target
    def flaky_target(raw, document, dest, action):
        if action and raw.FPDFAction_GetType(action) == raw.PDFACTION_URI:
            raise RuntimeError("simulated corrupt action dictionary")
        return real_target(raw, document, dest, action)
    with patch.object(rl, "_target", flaky_target):
        guarded = [(d, t) for d, t, _target, _open in rl.bookmarks(path)]
    assert guarded == [(d, t) for d, t, _ in rows if t != "Bad URI"], guarded


def test_link_worker_error_resets_loading_key_and_allows_retry():
    from tools.viewer import links as viewer_links
    path = _file("retry-links.pdf")
    window, single = _open(path)
    try:
        page_links_controller = single.links
        assert _wait_for(lambda: page_links_controller._outline_key is not None)
        outline_calls = {"n": 0}
        real_bookmarks = viewer_links.bookmarks

        def failing_bookmarks(*a, **kw):
            outline_calls["n"] += 1
            raise RuntimeError("simulated bookmark reader failure")

        with patch.object(viewer_links, "bookmarks", failing_bookmarks):
            page_links_controller._outline_key = None
            page_links_controller.refresh_outline()
            # Job fails on worker; on_error must run on GUI thread and clear key.
            assert _wait_for(
                lambda: outline_calls["n"] == 1
                and page_links_controller._outline_key is None)

        with patch.object(viewer_links, "bookmarks", real_bookmarks):
            page_links_controller.refresh_outline()
            assert _wait_for(
                lambda: page_links_controller._outline_key is not None
                and len(page_links_controller.entries) >= 3)

        link_calls = {"n": 0}
        real_page_links = viewer_links.page_links
        def failing_page_links(*a, **kw):
            link_calls["n"] += 1
            raise RuntimeError("simulated link reader failure")

        with patch.object(viewer_links, "page_links", failing_page_links):
            page_links_controller._key = None
            page_links_controller.refresh()
            assert _wait_for(
                lambda: link_calls["n"] == 1 and page_links_controller._key is None)

        with patch.object(viewer_links, "page_links", real_page_links):
            page_links_controller.refresh()
            assert _wait_for(
                lambda: len(page_links_controller._found) == 3
                and page_links_controller._key is not None)
    finally:
        _shut(window)
