""""Rand abschneiden": a frame per page, and the cut along all of them."""
import os

import pikepdf
import pypdfium2 as pdfium
from pypdf import PdfReader
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest

from tests.support import FX, _TMP, _app, _open_single_view, _settle, _wait_for


def _point(sheet, fx, fy):
    return QPoint(round(sheet.left() + fx * sheet.width()),
                  round(sheet.top() + fy * sheet.height()))


def _close(viewer):
    viewer.close()
    viewer.deleteLater()
    _app.processEvents()


def test_quick_crop_sources_are_private_and_cleaned_at_process_exit():
    import subprocess
    import sys

    script = """
import os, sys
from tools.pagebox import crop_page_file
path = crop_page_file(sys.argv[1], 0, 0, (.2, .2, .8, .8))
assert os.path.isfile(path)
if os.name == 'posix':
    assert os.stat(path).st_mode & 0o777 == 0o600
    assert os.stat(os.path.dirname(path)).st_mode & 0o777 == 0o700
print(path)
"""
    result = subprocess.run([sys.executable, "-c", script, FX["normal"]],
                            capture_output=True, text=True, timeout=30, check=True)
    path = result.stdout.strip()
    assert path and not os.path.exists(path)
    assert not os.path.exists(os.path.dirname(path))


def test_invalid_quick_crop_closes_its_writer():
    from unittest.mock import patch
    from pypdf import PdfWriter
    from tools.pagebox import crop_page_file

    original_close = PdfWriter.close
    closed = []
    def close(writer):
        closed.append(writer)
        original_close(writer)

    with patch.object(PdfWriter, 'close', close):
        try:
            crop_page_file(FX['normal'], 0, 0, (.5, .5, .5, .5))
        except ValueError:
            pass
        else:
            raise AssertionError('zero-size crop was accepted')
    assert len(closed) == 1


def _open(path=None):
    vp, sv = _open_single_view(path or FX["normal"])
    sv._navigation.crop.click()
    assert sv.cutting.active() and not sv.cutting.column.isHidden()
    _settle(vp, lambda: sv.cutting._size() is not None and sv.cutting._shapes)
    return vp, sv, sv.cutting


def _draw(sv, x0, y0, x1, y1):
    sheet = sv._view._sheet_rect()
    left = Qt.MouseButton.LeftButton
    QTest.mousePress(sv._view, left, pos=_point(sheet, x0, y0))
    QTest.mouseMove(sv._view, _point(sheet, x1, y1))
    QTest.mouseRelease(sv._view, left, pos=_point(sheet, x1, y1))


def _done(cutting):
    assert _wait_for(lambda: cutting.job is None)


def _near(box, wanted, by=.02):
    return all(abs(a - b) < by for a, b in zip(box, wanted))


def _press(sv, key):
    sv._view.setFocus()
    _app.processEvents()
    QTest.keyClick(sv._view, key, Qt.KeyboardModifier.ControlModifier)


def test_every_page_is_cut_along_its_own_frame_in_one_step():
    vp, sv, cutting = _open()
    try:
        tab = vp.tabs.currentWidget()
        model, column = tab.model, cutting.column
        first, second, third = model.order[:3]
        assert not column.apply.isEnabled()
        _draw(sv, .2, .2, .8, .8)
        assert _near(cutting.box(first), (.2, .2, .8, .8))
        assert all(field.value() == int(field.value()) for field in column.sides.values())
        # The frame of a page waits there while others get theirs.
        sv.go_to(3)
        _settle(vp, lambda: cutting._size() is not None)
        assert column.whose.text() == "Seite 3" and not column.back_to_whole.isEnabled()
        column.sides["left"].setValue(10.5)
        column.sides["top"].setValue(500)       # 5 mm are left
        assert cutting._size()[1] - column.sides["top"].value() < 5.1
        column.sides["top"].setValue(30)
        assert [chip.text() for _place, chip in column.chips] == ["1", "3"]
        assert not model.is_modified() and "2 Seiten" in column.count.text()
        column.chips[0][1].click()
        assert sv._current == 0 and _near(sv._view.cut_frame.box, (.2, .2, .8, .8))

        column.apply.click()
        _done(cutting)
        assert not cutting.active() and not cutting.frames
        assert set(model.foreign_src) == {first, third}
        out = os.path.join(_TMP, "quick_crop_saved.pdf")
        tab.save_to(out)
        for doc, index, share in ((pdfium.PdfDocument(out), 0, .6), (pdfium.PdfDocument(out), 1, 1)):
            width = doc[index].get_width()
            doc.close()
            assert abs(width - PdfReader(FX["normal"]).pages[0].mediabox.width * share) < 6
        _press(sv, Qt.Key.Key_Z)
        assert not model.foreign_src and sv._quick_crop_undo.canRedo()
        _press(sv, Qt.Key.Key_Y)
        assert set(model.foreign_src) == {first, third} and second not in model.foreign_src
        _settle(vp, lambda: sv._render_task is None
                and not getattr(sv, "_showing_provisional", False))
    finally:
        _close(vp)


def test_one_frame_for_all_pages_and_its_steps():
    vp, sv, cutting = _open()
    try:
        model, column = vp.tabs.currentWidget().model, cutting.column
        _draw(sv, .1, .1, .9, .9)
        column.same.click()
        assert cutting.same and len(cutting.frames) == len(model.order)
        assert not column.find_here.isEnabled() and not column.copies.isEnabled()
        _draw(sv, .02, .02, .02, .05)           # no width: not a frame
        column.sides["bottom"].setValue(50)
        assert len(set(cutting.frames.values())) == 1
        # Ctrl+Z is about the frames as long as they are being made.
        _press(sv, Qt.Key.Key_Z)
        assert column.sides["bottom"].value() != 50 and cutting.same
        _press(sv, Qt.Key.Key_Z)
        assert not cutting.same and len(cutting.frames) == 1 and column.each.isChecked()
        _press(sv, Qt.Key.Key_Z)
        assert not cutting.frames and not vp._history_view().history_state()[0]
        for _ in range(3):
            _press(sv, Qt.Key.Key_Y)
        assert cutting.same and column.sides["bottom"].value() == 50
        column.each.click()
        assert len(cutting.frames) == len(model.order), "they stay, to be adjusted"
        column.back_to_whole.click()
        assert len(cutting.frames) == len(model.order) - 1
        column.cancel.click()
        assert not cutting.active() and not cutting.frames and not model.foreign_src
    finally:
        _close(vp)


def test_frames_are_remembered_and_given_to_other_pages():
    vp, sv, cutting = _open()
    try:
        model, column = vp.tabs.currentWidget().model, cutting.column
        _draw(sv, .1, .1, .9, .9)
        column.copies.setText("2-3, 99")
        column.copies.setFocus()
        _app.processEvents()
        QTest.keyClick(column.copies, Qt.Key.Key_Return)
        assert cutting.pages() == model.order[:3] and cutting.active(), "Enter there copies"
        assert not column.copies.text()
        # Leaving keeps them, the pen takes the column's place, and both go on.
        sv._view.setFocus()
        QTest.keyClick(sv._view, Qt.Key.Key_Escape)
        assert not cutting.active() and len(cutting.frames) == 3 and not model.foreign_src
        sv._navigation.crop.click()
        assert _near(sv._view.cut_frame.box, (.1, .1, .9, .9))
        sv._navigation.pen.click()
        assert sv.editing.active() and not cutting.active()
        sv._navigation.crop.click()
        assert cutting.active() and not sv.editing.active()
        # A page turned meanwhile takes its frame along, one that was deleted does not.
        model.selected = {model.order[0]}
        model.rotate_selected(90)
        assert _near(cutting.box(model.order[0]), (.1, .1, .9, .9))
        cutting._lay(model.order[0], (.1, .2, 1., 1.))
        model.rotate_selected(90)
        assert _near(cutting.box(model.order[0]), (0, .1, .8, 1))
        model.delete_selected()
        assert len(cutting.pages()) == 2
        # Enter cuts.
        sv._view.setFocus()
        _app.processEvents()
        QTest.keyClick(sv._view, Qt.Key.Key_Return)
        # Frames lie on the page as its file shows it: a turn does not matter now.
        model.rotations[model.order[0]] = 180
        _done(cutting)
        assert len(model.foreign_src) == 2
    finally:
        _close(vp)


def test_a_cut_edge_comes_back_even_after_saving():
    path = os.path.join(_TMP, "cut_before.pdf")
    with pikepdf.open(FX["normal"]) as pdf:
        pdf.pages[1].obj["/CropBox"] = pikepdf.Array([100, 200, 400, 700])
        pdf.pages[1].obj["/Rotate"] = 90
        pdf.save(path)
    vp, sv, cutting = _open(path)
    try:
        model, column = vp.tabs.currentWidget().model, cutting.column
        assert not column.uncrop_here.isEnabled() and column.uncrop_all.isEnabled()
        sv.go_to(2)
        _settle(vp, lambda: cutting._size() is not None)
        assert column.uncrop_here.isEnabled()
        _draw(sv, .1, .1, .5, .5)
        column.uncrop_all.click()
        _done(cutting)
        assert list(model.foreign_src) == [model.order[1]]
        assert "wieder da" in column.message.toPlainText()
        w, h = (float(value) for value in PdfReader(path).pages[1].mediabox[2:])
        # Turned by 90 degrees: what was at the left is on top.
        old = 200 / h, 100 / w, 700 / h, 400 / w
        assert _near(cutting.box(model.order[1]),
                     [old[at % 2] + share * (old[at % 2 + 2] - old[at % 2])
                      for at, share in enumerate((.1, .1, .5, .5))]), cutting.frames
        _settle(vp, lambda: cutting._shapes and not column.uncrop_all.isEnabled())
        cutting.clear()
        _press(sv, Qt.Key.Key_Z)
        assert not model.foreign_src
    finally:
        _close(vp)


def test_saving_turns_the_frames_with_their_pages():
    vp, sv, cutting = _open()
    try:
        tab = vp.tabs.currentWidget()
        uid = tab.model.order[0]
        tab.model.rotations[uid] = 90
        cutting._lay(uid, (.1, .2, 1., 1.))
        path = os.path.join(_TMP, "cut_turned.pdf")
        tab.save_to(path)
        vp._retarget_tab(tab, path)
        assert not tab.model.get_rotation(uid) and _near(cutting.box(uid), (.1, .2, 1, 1))
    finally:
        _close(vp)


def _scan(name, *, shadow=True):
    """A page as a scanner makes it: grey, grainy, dusty, dark along two edges."""
    import img2pdf
    from PIL import Image, ImageChops, ImageDraw
    mm = 6
    image = Image.new("RGB", (210 * mm, 297 * mm), (238, 234, 225))
    draw = ImageDraw.Draw(image)
    for line in range(12):
        for word in range(8):
            x, y = (40 + word * 15) * mm, (50 + line * 10) * mm
            draw.rectangle((x, y, x + 12 * mm, y + 3 * mm), fill=(60, 58, 62))
    for spot in range(30):
        x, y = (spot * 71 % 200 + 6) * mm, (spot * 113 % 285 + 5) * mm
        draw.ellipse((x, y, x + 4, y + 4), fill=(90, 90, 90))
    if shadow:
        for x in range(4 * mm):
            draw.line((x, 0, x, 297 * mm), fill=(60 + 7 * x,) * 3)
        draw.rectangle((0, 295 * mm, 210 * mm, 297 * mm), fill=(20, 20, 20))
    grain = Image.effect_noise(image.size, 14)
    image = ImageChops.add(image, Image.merge("RGB", (grain,) * 3), 1, -128)
    picture, path = os.path.join(_TMP, name + ".jpg"), os.path.join(_TMP, name + ".pdf")
    image.save(picture, quality=70, dpi=(25.4 * mm,) * 2)
    with open(path, "wb") as file:
        file.write(img2pdf.convert(picture))
    return path


def test_the_white_edge_of_a_scan_is_found_past_dust_and_shadows():
    from tools.render.white_edge import content_frame
    for shadow in (False, True):
        x0, y0, x1, y1 = content_frame(_scan(f"scan_{shadow}", shadow=shadow), 0)
        found = x0 * 210, y0 * 297, 210 - x1 * 210, 297 - y1 * 297
        for value, wanted in zip(found, (38, 48, 51, 132)):
            assert wanted - 2.5 <= value <= wanted + 1, (shadow, found)


def test_on_a_clean_page_everything_that_is_not_white_counts():
    from reportlab.pdfgen import canvas
    from tools.render.white_edge import content_frame
    path = os.path.join(_TMP, "clean_edges.pdf")
    pt = 72 / 25.4
    doc = canvas.Canvas(path, pagesize=(100 * pt, 100 * pt))
    doc.setLineWidth(.25)
    doc.line(20 * pt, 50 * pt, 60 * pt, 50 * pt)            # a hairline
    doc.showPage()
    doc.showPage()                                          # nothing at all
    doc.setFillColorRGB(1, 1, .9)                           # the palest yellow
    doc.rect(0, 0, 100 * pt, 100 * pt, stroke=0, fill=1)
    doc.showPage()
    doc.save()
    frame = [round(100 * value) for value in content_frame(path, 0)]
    assert frame == [18, 47, 62, 53] or frame == [17, 47, 63, 53], frame
    assert content_frame(path, 1) is None
    assert content_frame(path, 2) == (0, 0, 1, 1)


def test_white_edges_become_frames_or_one_frame_for_all():
    vp, sv, cutting = _open()
    try:
        model, column = vp.tabs.currentWidget().model, cutting.column
        model.rotations[model.order[1]] = 180
        column.find_here.click()
        assert not column.apply.isEnabled() and not column.stop.isHidden()
        _done(cutting)
        assert cutting.pages() == model.order[:1] and column.stop.isHidden()
        column.find_all.click()
        _done(cutting)
        assert len(cutting.frames) == len(model.order)
        assert "5 von 5" in column.message.toPlainText()
        first = cutting.box(model.order[0])
        assert _near(cutting.box(model.order[1]), [1 - value for value in (*first[2:], *first[:2])])
        # In common they have only what is white on the page that is upside down, too.
        column.same.click()
        column.find_all.click()
        _done(cutting)
        x0, y0, x1, y1 = cutting.box(model.order[0])
        assert _near((x0, y0), first[:2]) and _near((x1, y1), (1 - first[0], 1 - first[1]))
        # Stopped before anything is found: nothing changes.
        before = cutting.frames
        column.find_all.click()
        cutting.stop()
        _done(cutting)
        assert cutting.frames is before and column.find_all.isEnabled()
    finally:
        _close(vp)
