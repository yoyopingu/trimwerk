"""The frame of "Rand abschneiden", and what it means on a rotated page."""
import os

import pypdfium2 as pdfium
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtTest import QTest

from tests.support import FX, _TMP, _app
from tools.pagebox import crop_page_file
from tools.viewer.canvas import PdfPageCanvas


def test_the_frame_is_drawn_moved_and_pulled_in_whole_millimetres():
    canvas = PdfPageCanvas()
    canvas.resize(400, 400)
    canvas.show()
    frame = canvas.cut_frame
    try:
        pm = QPixmap(200, 200)
        pm.fill(Qt.GlobalColor.white)
        canvas.set_page(pm, [], 50, 50)
        kept = []
        frame.released.connect(kept.append)
        frame.show(True)
        frame.set("page", (0., 0., 1., 1.), (100., 100.))      # two pixels are a millimetre

        def drag(start, end):
            QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(*start))
            QTest.mouseMove(canvas, QPoint(*end))
            QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(*end))
            box = kept[-1]
            if box is not None:
                frame.set("page", box, (100., 100.))
            return box and tuple(round(100 * value, 6) for value in box)

        assert drag((71, 71), (230, 231)) == (10, 10, 90, 90)
        assert drag((150, 150), (170, 145)) == (20, 8, 100, 88), "moved, and stopped at the edge"
        assert drag((90, 100), (130, 100)) == (40, 8, 100, 88), "pulled by the edge"
        assert drag((250, 226), (240, 206)) == (40, 8, 95, 78), "pulled by a corner"
        assert drag((130, 90), (400, 90)) == (90, 8, 95, 78), "5 mm are left at least"
        assert drag((60, 240), (400, 400)) == (5, 95, 100, 100), "beside it a new one begins"
        assert drag((60, 100), (64, 104)) is None, "too small to be meant"
        count = len(kept)
        QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(100, 100))
        assert len(kept) == count, "a click is no frame"

        # Bringing the page up to date must not take a drag out of the hand.
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(60, 60))
        QTest.mouseMove(canvas, QPoint(160, 160))
        frame.set("page", (0., 0., 1., 1.), (100., 100.))
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(160, 160))
        assert len(kept) == count + 1
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(60, 60))
        QTest.mouseMove(canvas, QPoint(160, 160))
        frame.set("another page", (0., 0., 1., 1.), (100., 100.))
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(160, 160))
        assert len(kept) == count + 1
    finally:
        canvas.close()
        canvas.deleteLater()
        _app.processEvents()


def test_crop_page_file_maps_fractions_of_a_rotated_page():
    dest = crop_page_file(FX["framed_rot90"], 0, 0, (.1, .1, .9, .9))
    try:
        src = pdfium.PdfDocument(FX["framed_rot90"])
        sw, sh = src[0].get_width(), src[0].get_height()
        src.close()
        out = pdfium.PdfDocument(dest)
        w, h = out[0].get_width(), out[0].get_height()
        out.close()
        assert abs(w - sw * .8) < max(5, sw * .03)
        assert abs(h - sh * .8) < max(5, sh * .03)
    finally:
        os.unlink(dest)


def test_crop_page_file_keeps_the_selected_pages_form_editable():
    import pikepdf
    from reportlab.pdfgen import canvas

    source = os.path.join(_TMP, "quick_crop_form.pdf")
    doc = canvas.Canvas(source, pagesize=(200, 300))
    for name in ("first", "second"):
        doc.acroForm.textfield(name=name, value=name, x=30, y=40)
        doc.showPage()
    doc.save()
    dest = crop_page_file(source, 1, 0, (.05, .05, .95, .95))
    try:
        with pikepdf.open(dest) as pdf:
            assert len(pdf.pages) == 1
            fields = pdf.Root.AcroForm.Fields
            assert [str(field.T) for field in fields] == ["second"]
            assert str(fields[0].V) == "second"
            assert fields[0].objgen == pdf.pages[0].obj.Annots[0].objgen
    finally:
        os.unlink(dest)
