"""The greyscale column: text on colour pages, the reasons and the warnings."""
import itertools
import os
from contextlib import contextmanager
from unittest.mock import patch

import pikepdf
from pikepdf import Array, Dictionary, Name, Stream

from tools.i18n import tr
from tools.panels.grayscale import GrayscalePanel, _scan_pages
from tools.jobs import null_progress
from tests.support import _TMP, _app, _dispose, _open, _spin, _sync_async

_TEXT = "BT /F 30 Tf 20 {y} Td (Some words) Tj ET "
_PAGES = (
    "0 .5 .9 rg 0 0 200 90 re f .1 .1 .1 rg " + _TEXT.format(y=120),    # colour, black text
    "1 0 0 rg " + _TEXT.format(y=120) + _TEXT.format(y=60),              # only text coloured
    "0 g " + _TEXT.format(y=120) + "1 0 0 rg 20 20 14 14 re f",          # a small red stamp
    "0 g " + _TEXT.format(y=120) + "1 1 .55 rg BT /F 9 Tf 20 60 Td (Pale) Tj ET",
    "0 g " + _TEXT.format(y=120),                                        # black already
    "q 200 0 0 100 0 0 cm /I Do Q 0 g " + _TEXT.format(y=120))           # grey photo in RGB


_NUMBERS = itertools.count()


def _document():
    # A name of its own each time: Windows does not replace a file that is still open.
    path = os.path.join(_TMP, f"grey_panel_{next(_NUMBERS)}.pdf")
    with pikepdf.new() as pdf:
        photo = Stream(pdf, bytes(v for x in range(64) for v in [x * 4] * 3) * 32)
        photo.Type, photo.Subtype, photo.ColorSpace = Name.XObject, Name.Image, Name.DeviceRGB
        photo.Width, photo.Height, photo.BitsPerComponent = 64, 32, 8
        photo = pdf.make_indirect(photo)
        for number, content in enumerate(_PAGES):
            pdf.add_blank_page(page_size=(200, 200))
            page = pdf.pages[-1].obj
            page.Resources = Dictionary(Font=Dictionary(F=Dictionary(
                Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica)))
            if number == 5:
                page.Resources.XObject = Dictionary(I=photo)
            page.Contents = Stream(pdf, content.encode())
        pdf.save(path)
    return path


@contextmanager
def _panel():
    path = _document()
    _open(path)
    panel = GrayscalePanel()
    _sync_async(panel)
    try:
        panel._scan()
        _spin(5)
        yield panel
    finally:
        _dispose(panel)


def _choose(panel, mode):
    panel.text_mode.setCurrentIndex(panel.text_mode.findData(mode))
    _spin(5)


def _captions(panel):
    return list(panel._grid._captions)


def test_every_page_says_what_becomes_of_it_and_why():
    with _panel() as panel:
        captions = _captions(panel)
        assert captions[0].startswith("bleibt farbig, ") and captions[0].endswith(" %"), captions
        assert captions[1] == "farbig, nur Text", captions
        assert captions[2].startswith("wird grau, ") and captions[2].endswith(" % Farbe"), captions
        assert captions[3] == "wird grau, Text blass", captions
        assert captions[4:] == ["schon grau", "wird grau"], captions
        # Hidden widgets of a panel that is not shown: ask what was set.
        assert not panel._lost_note.isHidden() and panel._lost_note._pages == [2]
        assert not panel._pale_note.isHidden() and panel._pale_note._pages == [3]
        # Made grey by hand it was meant to lose its colour.
        panel._toggle_manual(2)
        assert _captions(panel)[2] == "immer grau" and panel._lost_note.isHidden()


def test_show_leads_to_one_page_after_the_other():
    with _panel() as panel:
        shown, note = [], panel._lost_note
        note._show = shown.append
        note.say("some pages", {2, 5, 3})
        for _click in range(4):
            note.button.click()
        assert shown == [2, 3, 5, 2], shown
        # The real target scrolls to the page and does not raise.
        panel._pale_note.button.click()


def test_the_choice_of_text_changes_pages_and_numbers():
    with _panel() as panel:
        assert not panel.overprint.isEnabled()
        assert panel._count_label.text() == "3 Seiten werden grau."
        _choose(panel, "black")
        assert panel.overprint.isEnabled()
        assert _captions(panel)[0] == "farbig, Text schwarz"
        assert _captions(panel)[1] == "farbig, nur Text"
        assert panel._count_label.text() == \
            "3 Seiten werden grau.\nAuf 1 Farbseite ändert sich nur der Text."
        _choose(panel, "grey")
        assert _captions(panel)[0] == "farbig, Text grau"
        # Nothing but its text was coloured: now it needs no colour at all, and
        # that is no loss.
        assert _captions(panel)[1] == "wird grau" and 1 in panel._to_convert()
        assert panel._grid._text_pages == {0}
        assert panel._lost_note._pages == [2]
        _choose(panel, None)
        assert _captions(panel)[1] == "farbig, nur Text" and not panel._grid._text_pages


def test_text_alone_can_be_converted_and_the_settings_are_handed_on():
    with _panel() as panel:
        panel._set_by_hand(range(6), False)
        panel._update_pages()
        assert not panel.run_btn.isEnabled()
        _choose(panel, "black")
        assert panel.run_btn.isEnabled()
        panel.overprint.setChecked(True)
        panel.photos.setValue(5)
        panel.save_pdf = lambda *a, **k: os.path.join(_TMP, "grey_panel_out.pdf")
        opened, given = [], []
        panel.open_result = lambda path, *_: opened.append(path)
        with patch("tools.panels.grayscale._grey_vector",
                   side_effect=lambda *a, **k: (given.append((a[3], k)), ("x.pdf", "done"))[1]), \
                patch("tools.panels.grayscale.ghostscript_binary", return_value=None):
            panel._run_action()
        assert opened == ["x.pdf"]
        assert given == [(set(), dict(text="black", overprint=True, photos=1.0, notes=[]))], given


def test_the_preview_shows_the_result_and_the_original():
    with _panel() as panel:
        _choose(panel, "grey")
        grid, copy = panel._grid, panel._found.text_copy
        assert grid._source(0) == copy and grid._source(2) == panel._scan_source
        panel._original.setChecked(True)
        assert grid._source(0) == panel._scan_source
        assert "Original" in panel._status.text()
        panel._original.setChecked(False)
        assert grid._source(0) == copy

        # Lighter images: the photo in the lower half changes, the text does not.
        from PyQt6.QtCore import QSizeF
        from tools.render.document_cache import PDFIUM_LOCK, open_document
        from PyQt6.QtGui import QImage
        with PDFIUM_LOCK:
            document = open_document(panel._scan_source)
            page = document[5]
            picture = page.render(scale=1).to_pil().convert("RGB")
            page.close()
            document.close()
        grid._images[5] = QImage(picture.tobytes(), 200, 200, 600,
                                 QImage.Format.Format_RGB888).copy()

        def shown(value):
            panel.photos.setValue(value)
            image = grid._picture(5, QSizeF(200, 200), True).toImage()
            return image.pixelColor(100, 150).lightness(), image.pixelColor(100, 20).lightness()
        plain, lighter, darker = shown(0), shown(5), shown(-5)
        assert lighter[0] > plain[0] + 20 > plain[0] > darker[0] + 20, (plain, lighter, darker)
        assert plain[1] == lighter[1] == darker[1] == 255


def test_what_the_conversion_said_outlives_the_look_at_its_result():
    from tools.app_state import AppState
    with _panel() as panel:
        panel.open_result = lambda path, title="": None
        said = []
        panel.log.log = lambda text, error=False: said.append(text)
        panel._grey_done((AppState.get().current_pdf, "done, but look at page 2"))
        said.clear()
        panel._scan()
        assert said[-1] == "done, but look at page 2", said
        said.clear()
        _choose(panel, "black")         # looks for the text in a job of its own
        assert said[-1] == "done, but look at page 2", said


def _strip_of(notes):
    from tools.viewer.tab import PdfTab
    tab = PdfTab(_document())
    tab.resize(1000, 800)
    tab.show()
    tab.say_about_result(notes)
    _spin(3)
    return tab, tab._result_strip


def test_the_result_says_in_its_tab_what_to_look_at():
    from PyQt6.QtWidgets import QPushButton
    from tools.controls import IconButton
    tab, strip = _strip_of([("done", ()), ("look at these", [1, 3])])
    try:
        assert strip.isVisible() and not strip._timer.isActive()
        for width in (1000, 500, 1200):     # nothing is cut off, however it wraps
            tab.resize(width, 800)
            _spin(3)
            assert strip.viewport().height() >= strip.widget().height() >= 60, width
            assert strip.widget().width() == strip.width()
        show = strip.findChild(QPushButton, "linkBtn")
        show.click()
        assert tab.single._current == 1
        tab.model.order.remove(3)           # deleted since: the button passes over it
        show.click()
        assert tab.single._current == 1
        tab._enter_manage()
        _spin(3)
        assert strip.isVisible() and tab._manage_view.isAncestorOf(strip)
        show.click()
        tab._leave_manage_view()
        assert strip.isVisible() and tab.single.isAncestorOf(strip)
        strip.findChild(IconButton).click()
        assert not strip.isVisible()
        tab._enter_manage()
        assert not strip.isVisible(), "closed, and back in the other view"
    finally:
        _dispose(tab)


def test_a_result_without_warnings_stops_talking_by_itself():
    tab, strip = _strip_of([("done", ())])
    try:
        assert strip.isVisible() and strip._timer.isActive()
        strip._timer.timeout.emit()
        assert not strip.isVisible()
    finally:
        _dispose(tab)


def test_many_warnings_leave_room_for_the_page():
    tab, strip = _strip_of([("done", ())] + [("a long warning " * 30, [2])] * 9)
    try:
        assert strip.height() <= tab.height() * .4
    finally:
        _dispose(tab)


def test_the_copy_with_grey_text_goes_with_its_document():
    from tools._base import discard_snapshots_for
    with _panel() as panel:
        # Writing it takes long for a map, so not before it is asked for.
        assert panel._found.text_copy is None
        _choose(panel, "grey")
        copy = panel._found.text_copy
        assert os.path.exists(copy)
        discard_snapshots_for(panel._scanned_document)
        assert not os.path.exists(copy)


def test_colour_beside_the_trim_box_does_not_count():
    path = _document()
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.pages[2].obj.TrimBox = Array([40, 40, 200, 200])
        pdf.save(path)
    assert not any(_scan_pages(path, 20, null_progress()).hists[2][21:])


def test_every_choice_is_translated():
    from tools.i18n import _EN
    from tools.panels.grayscale import _TEXT_CHOICES
    for _mode, name, what in _TEXT_CHOICES:
        assert name in _EN and what in _EN, name
        assert tr(name) == name         # the tests run in German
    assert _app is not None
