"""
Printing the Windows way, with a stand-in for the printer's driver.

The stand-in answers what winspool.py would ask Windows, so all of this runs on
Linux as well. What it cannot show is a real driver's own ideas; those are found
on a real printer only.
"""
import ctypes
import os
from contextlib import nullcontext
from dataclasses import replace
from unittest.mock import patch

from pypdf import PdfWriter
from reportlab.lib.colors import Color
from reportlab.pdfgen import canvas

from tests.printing_support import _print_dialog, _settle_queries
from tests.support import _TMP, _app
from tools.panels._prepress import transparent_pages
from tools.printing import gdi_output, printers, winspool
from tools.printing.job import PrintRequest

PRIVATE = b"stapling, paper type"           # what only the driver understands

PAPERS = [winspool.Paper(9, "A4", 210, 297), winspool.Paper(120, "A4 randlos", 210, 297),
          winspool.Paper(8, "A3", 297, 420), winspool.Paper(300, "SRA3", 320, 450)]


def _settings(**fields):
    """A driver's block, with its private part behind the public one."""
    mode = winspool._Devmode(dmSize=ctypes.sizeof(winspool._Devmode), dmDriverExtra=len(PRIVATE))
    return winspool.changed(bytes(mode) + PRIVATE,
                            **{"paper": 9, "landscape": False, "duplex": "", "mono": False,
                               "tray": 1, "copies": 1, **fields})


class Driver:
    """A printer with two trays. `choose` is what is done in its window."""

    def __init__(self, choose=None, duplex=True, copies=99, papers=PAPERS):
        self.settings = _settings()
        self.choose = choose
        self.opened_with = None
        self.can = winspool.Abilities(papers, [(1, "Fach 1"), (2, "Fach 2")], duplex, copies, True)

    def ask_operator(self, name, settings, window):
        self.opened_with = settings
        return None if self.choose is None else winspool.changed(settings, **self.choose)

    def sheet_for(self, name, settings):
        said = winspool.describe(settings)
        # Like a real one: a size it does not have is quietly not taken over.
        width, height = next(((p.width, p.height) for p in self.can.papers
                              if p.id == said["paper"]), (210, 297))
        if said["landscape"]:
            width, height = height, width
        dots = 600 / 25.4
        edge = round(5 * dots)
        return gdi_output.Sheet(600, 600, round(width * dots), round(height * dots),
                                edge, edge, edge, edge)

    def __enter__(self):
        self.patches = [
            patch.object(printers, "WINDOWS", True), patch.dict(printers.QUEUE_INFO, clear=True),
            patch.multiple(
                winspool, com=nullcontext, printers=lambda: (["Presse"], "Presse"),
                default_settings=lambda name: self.settings, accepted=lambda name, given: given,
                abilities=lambda name: self.can, ask_operator=self.ask_operator),
            patch.object(gdi_output, "sheet_for", self.sheet_for)]
        for each in self.patches:
            each.start()
        return self

    def __exit__(self, *_):
        for each in reversed(self.patches):
            each.stop()


def _request(**fields):
    return replace(PrintRequest(
        pdf_path="", model=None, pages=[0], printer_name="Presse", copies=1, collate=True,
        duplex=False, duplex_edge="long", color_mode="auto", paper_source=None, paper_key="",
        orient_idx=0, scale_idx=0, scale_pct=100, comments_forms="document", handling="size",
        handling_opts={}, as_bitmap=False, raster_dpi=600, hw_margin_mm=0), **fields)


# ── The settings block ───────────────────────────────────────────────────────

def test_a_change_leaves_the_drivers_private_part_alone():
    """Stapling and paper type live there. Losing them is losing the point of
    the button that opens the driver's window."""
    before = _settings()
    after = winspool.changed(before, paper=8, duplex="short", mono=True, tray=2,
                             landscape=True, copies=7)
    assert after.endswith(PRIVATE) and len(after) == len(before)
    assert winspool.describe(after) == {
        "landscape": True, "paper": 8, "size": None, "duplex": "short", "mono": True,
        "tray": 2, "copies": 7}
    assert winspool.changed(before) == before, "nothing asked for, something changed"


def test_a_paper_number_replaces_an_earlier_own_size():
    own = winspool.changed(_settings(), size=(450, 320.5))
    assert winspool.describe(own)["size"] == (320.5, 450.0), "own sizes are upright"
    assert winspool.describe(winspool.changed(own, paper=9))["size"] is None, \
        "the old width would override the paper that was picked"


def test_the_paper_picked_in_the_driver_stays_among_papers_of_its_size():
    assert winspool.paper_for((210, 297), PAPERS) == 9
    assert winspool.paper_for((210, 297), PAPERS, current=120) == 120, "borderless was undone"
    assert winspool.paper_for((210, 297), PAPERS, current=8) == 9
    assert winspool.paper_for((450.4, 319.8), PAPERS) == 300, "rounded, and the other way round"
    assert winspool.paper_for((148, 210), PAPERS) is None


# ── What a job tells the driver ──────────────────────────────────────────────

def test_the_dialogs_controls_reach_the_driver():
    with Driver() as driver:
        settings, sheet = gdi_output.job_settings(_request(
            paper_key="A3", duplex=True, duplex_edge="short", color_mode="mono", copies=3,
            driver_settings=_settings(tray=2), orient_idx=2), driver.can)
    said = winspool.describe(settings)
    assert (said["paper"], said["duplex"], said["mono"], said["tray"], said["copies"]) == \
        (8, "short", True, 2, 3)
    assert not said["landscape"], "the page is turned, not the sheet"
    assert [round(side) for side in sheet.millimetres] == [297, 420]
    assert settings.endswith(PRIVATE)


def test_what_was_chosen_in_the_window_is_where_the_job_starts():
    with Driver() as driver:
        chosen = _settings(paper=300, tray=2, mono=True)[:-len(PRIVATE)] + b"staple top left     "
        settings, sheet = gdi_output.job_settings(_request(driver_settings=chosen), driver.can)
    said = winspool.describe(settings)
    assert (said["paper"], said["tray"], said["mono"]) == (300, 2, True)
    assert settings.endswith(b"staple top left     ")
    assert [round(side) for side in sheet.millimetres] == [320, 450]


def test_a_size_the_driver_does_not_take_is_refused_before_printing():
    """It would keep its own sheet without a word, and the job would be cut."""
    with Driver(papers=PAPERS[:1]) as driver:
        try:
            gdi_output.job_settings(_request(paper_key="A3"), driver.can)
        except RuntimeError as error:
            assert "297 × 420" in str(error) and "210 × 297" in str(error), error
        else:
            raise AssertionError("an A3 job was accepted for an A4 sheet")


def test_copies_the_driver_cannot_make_are_drawn():
    with Driver(copies=1) as driver:
        settings, _ = gdi_output.job_settings(_request(copies=5), driver.can)
    assert winspool.describe(settings)["copies"] == 1, "five times five copies"
    sequence = gdi_output.page_sequence
    assert sequence(3, 1, True, True) == [0, 1, 2]
    assert sequence(2, 2, True, False) == [0, 1, 0, 1]
    assert sequence(2, 2, False, False) == [0, 0, 1, 1]
    # On both sides: a set never starts on the back of the one before it.
    assert sequence(3, 2, True, True) == [0, 1, 2, None, 0, 1, 2]
    assert sequence(3, 2, False, True) == [0, 1, 0, 1, 2, None, 2]


def test_only_real_transparency_turns_a_page_into_an_image():
    """Many programs put every page into a transparency group without using it.
    Those pages have to stay letters and lines."""
    path = os.path.join(_TMP, "windows_transparency.pdf")
    page = canvas.Canvas(path)
    page.drawString(50, 500, "plain"); page.showPage()
    page.setFillColor(Color(1, 0, 0, alpha=.5)); page.rect(50, 50, 99, 99, fill=1); page.showPage()
    page.save()
    from pypdf.generic import DictionaryObject, NameObject
    writer = PdfWriter(clone_from=path)
    for each in writer.pages:
        each[NameObject("/Group")] = DictionaryObject(
            {NameObject("/S"): NameObject("/Transparency")})
    writer.write(path)
    assert transparent_pages(path, max_pages=None, groups=False) == [2]
    assert transparent_pages(path, max_pages=None) == [1, 2], "preflight reports the groups"


# ── The dialog ───────────────────────────────────────────────────────────────

def _with_dialog(driver, check):
    with driver:
        tab, dialog = _print_dialog(2, "windows_dialog.pdf")
        try:
            dialog.show()
            _settle_queries(dialog)
            dialog.printer_combo.setCurrentIndex(dialog.printer_combo.findData("Presse"))
            _settle_queries(dialog)
            check(dialog)
        finally:
            dialog.close()
            dialog.deleteLater()
            tab.deleteLater()
            _app.processEvents()


def test_the_dialog_shows_what_the_driver_offers():
    def check(dialog):
        assert dialog.properties_btn.isVisible() and dialog.properties_btn.isEnabled()
        # Paper and tray belong to the driver's window, as in other programs.
        sheet = dialog._sheet.driver_sheet
        assert sheet.isVisible() and "A4" in sheet.text(), sheet.text()
        assert dialog.selected_paper() == "A4", "the driver says which sheet is set"
        assert dialog.paper_combo.isHidden() and dialog.source_combo.isHidden()
        assert dialog.paper_combo.count() == 1, "a remembered size could be selected unseen"
        assert not dialog.duplex_check.isEnabled(), "this printer has no duplex unit"
        dialog.printer_combo.setCurrentIndex(
            dialog.printer_combo.findData(printers.PDF_PRINTER))
        assert not dialog.properties_btn.isEnabled(), "a PDF has no driver"
        assert dialog.paper_combo.isVisible() and dialog.paper_combo.findData("SRA3") > 0, \
            "nothing else can say how large the pages of the PDF are"
        assert sheet.isHidden() and dialog.source_combo.isHidden()
        dialog.printer_combo.setCurrentIndex(dialog.printer_combo.findData("Presse"))
        _settle_queries(dialog)
        assert dialog.paper_combo.isHidden() and dialog.selected_paper() == "A4"
    _with_dialog(Driver(duplex=False), check)


def test_changes_in_the_drivers_window_are_shown_and_printed():
    """Two answers to one question is how the wrong paper gets printed."""
    driver = Driver(choose={"paper": 8, "duplex": "short", "mono": True, "tray": 2,
                            "copies": 4, "landscape": True})

    def check(dialog):
        dialog.properties_btn.click()
        assert dialog.selected_paper() == "A3"
        assert "A3" in dialog._sheet.driver_sheet.text()
        assert dialog.duplex_check.isChecked()
        assert dialog.duplex_edge_combo.currentData() == "short"
        assert dialog.color_combo.currentData() == "mono"
        assert dialog.copies_spin.value() == 4 and dialog.orient_idx == 2
        said = winspool.describe(gdi_output.job_settings(
            dialog._print_request([0], None), driver.can)[0])
        assert (said["paper"], said["duplex"], said["mono"], said["tray"], said["copies"]) == \
            (8, "short", True, 2, 4)
        # The window opens on what the dialog shows, the second time as well.
        dialog.copies_spin.setValue(6)
        dialog.properties_btn.click()
        assert winspool.describe(driver.opened_with)["copies"] == 6
    _with_dialog(driver, check)


def test_cancel_in_the_drivers_window_changes_nothing():
    def check(dialog):
        before = dialog._current_settings()
        dialog.properties_btn.click()
        assert dialog._driver_settings is None
        assert dialog._current_settings() == before
    _with_dialog(Driver(choose=None), check)


def test_on_linux_there_is_no_button_for_a_driver():
    with patch.object(printers, "WINDOWS", False):
        tab, dialog = _print_dialog(1, "no_driver.pdf")
        try:
            dialog.show()
            assert not dialog.properties_btn.isVisible()
        finally:
            dialog.close()
            dialog.deleteLater()
            tab.deleteLater()
            _app.processEvents()
