"""The shared font catalog, the picker and embedded page numbers."""
import os
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import pikepdf
import pypdfium2 as pdfium
from reportlab.pdfgen import canvas

import tests.support  # noqa: F401  -- creates the QApplication
from tools.jobs import null_progress
from tools import fonts, text_stamp
from tools.font_picker import FontPicker
from tools.panels.page_numbers import PageNumbersPanel, _number_pages

_TMP = tempfile.mkdtemp(prefix="trimwerk_test_fonts_")


def test_shipped_families_are_listed_with_all_four_styles():
    faces = fonts.catalog()[0]
    for family in ("Liberation Sans", "Liberation Serif", "Liberation Mono"):
        for bold in (False, True):
            for italic in (False, True):
                face = faces[family, bold, italic]
                assert face.path.parent == fonts.BUNDLED, face


def test_a_collection_face_is_extracted_as_a_font_of_its_own():
    import pymupdf

    collected = [face for face in fonts.catalog()[0].values()
                 if isinstance(face, fonts.Face)
                 and face.path.suffix.lower() in (".ttc", ".otc")]
    if not collected:
        return "no font collections installed"
    face = max(collected, key=lambda face: face.index)
    data, _ext = fonts.read_face(face)
    assert data[:4] != b"ttcf"
    assert pymupdf.Font(fontbuffer=data).glyph_count > 0


def _source(pages):
    path = os.path.join(_TMP, "source.pdf")
    c = canvas.Canvas(path, pagesize=(300, 400))
    for _ in range(pages):
        c.showPage()
    c.save()
    return path


def test_page_numbers_embed_one_copy_of_the_chosen_font():
    src = _source(3)
    for family, bold in (("Helvetica", False), ("Liberation Serif", True)):
        out = os.path.join(_TMP, "numbered.pdf")
        _number_pages(src, out, (0, 1, 12, 20, 0, "Seite ", "", (family, bold, False)),
                      null_progress())
        with pikepdf.open(out) as pdf:
            # The source's own unused Helvetica stays; look at what was added.
            added = {font.objgen: font for page in pdf.pages
                     for font in page.obj.Resources.Font.values()
                     if "+" in str(font.BaseFont)}
            assert len(added) == 1, added
            descendant = next(iter(added.values())).DescendantFonts[0]
            descriptor = descendant.FontDescriptor
            assert any(key in descriptor for key in ("/FontFile2", "/FontFile3"))
        doc = pdfium.PdfDocument(out)
        try:
            texts = [page.get_textpage().get_text_range().strip() for page in doc]
        finally:
            doc.close()
        assert texts == ["Seite 1", "Seite 2", "Seite 3"], texts


def test_page_numbers_refuse_characters_the_font_lacks():
    out = os.path.join(_TMP, "missing.pdf")
    try:
        _number_pages(_source(1), out, (0, 1, 12, 20, 0, "\U000e0000", "",
                                        ("Liberation Sans", False, False)), null_progress())
    except ValueError:
        pass
    else:
        raise AssertionError("a missing glyph was stamped")
    assert not os.path.exists(out)


def test_page_number_panel_offers_the_shared_list():
    panel = PageNumbersPanel()
    listed = [panel.family.itemText(i) for i in range(panel.family.count())]
    assert listed == fonts.families()
    assert panel.family.currentText() == "Helvetica"
    panel.family.setCurrentText("Liberation Sans")
    assert panel._preview_settings()["family"] == "Liberation Sans"
    picker = FontPicker()
    picker.addItems(listed)
    picker.showPopup()
    assert picker.results.count() == len(listed)
    picker.results.grab()
    picker.grab()
    picker.hidePopup()


def test_page_numbers_say_when_pymupdf_is_missing():
    """A checkout updated without install.sh showed the child's traceback."""
    with patch.dict(sys.modules, {'pymupdf': None}):
        assert text_stamp._write({}) == 'missing'
    report = SimpleNamespace(run=lambda *a, **k: SimpleNamespace(
        returncode=0, stdout=b'{"status": "missing"}', stderr=b''))
    try:
        text_stamp.stamp_labels(report, [], family='Helvetica', bold=False, italic=False,
                                size=10, margin=10, position='', dest='unused.pdf')
    except RuntimeError as error:
        assert 'PyMuPDF' in str(error) and 'install.sh' in str(error)
    else:
        raise AssertionError('a missing package passed for success')
