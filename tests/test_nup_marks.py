"""N-Up trim marks follow placed page edges, not unused cell padding."""
import os
from dataclasses import replace
from unittest.mock import patch

import pikepdf
from reportlab.pdfgen import canvas

from tests.support import _TMP, _app, _dispose, _nup_panel, _open, _refused, _sync_async, _wait_for
from tools.jobs import null_progress, submit
from tools.panels._press_boxes import SheetPaper
from tools.panels.crop_resize import CropResizePanel
from tools.panels.nup import NUpLayout, _build_nup
from tools.panels._cropmarks import _crop_mark_segments, _trim_mark_segments
from tools.render.images import _render_image
from tools.render.region import page_size_pt
from tools.i18n import tr
from tools.panels._shared import MM_TO_PT


def _source(name):
    path = os.path.join(_TMP, name)
    c = canvas.Canvas(path)
    for size, colour in (((200, 100), (1, 0, 0)),
                         ((300, 300), (0, 1, 0)),
                         ((120, 120), (0, 0, 1))):
        c.setPageSize(size)
        c.setFillColorRGB(*colour)
        c.rect(0, 0, *size, fill=1, stroke=0)
        c.showPage()
    c.save()
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        # A nonzero CropBox plus /Rotate: visible page is 100 x 200 points.
        pdf.pages[1].CropBox = [50, 40, 250, 140]
        pdf.pages[1].Rotate = 90
        pdf.save(path)
    return path


def test_nup_trim_marks_match_real_page_edges_in_preview_and_pdf():
    source = _source("nup-mark-alignment.pdf")
    cases = ((None, 500, 190, [(40, 315, 280, 435),
                              (372.5, 280, 467.5, 470),
                              (65, 50, 255, 240)]),
             (1.0, 560, 220, [(60, 370, 260, 470),
                              (370, 320, 470, 520),
                              (100, 100, 220, 220)]))
    images = {i: _render_image(source, i, 400) for i in range(3)}
    for fixed, height, slot_height, expected in cases:
        # Asymmetric margins, two rows/columns, nonzero gutters, one blank slot.
        params = (600, height, 30, 50, 40, 60, 20, 40, 240, slot_height, 2, 2)
        out = os.path.join(_TMP, f'nup-marks-{height}.pdf')
        _build_nup(source, out, [0, 1, 2, None], params, 4, null_progress(),
                   crop_marks=True, fixed_scale=fixed)
        segments = []
        with pikepdf.open(out) as pdf:
            start = None
            for operands, operator in pikepdf.parse_content_stream(pdf.pages[0]):
                if str(operator) == 'm':
                    start = tuple(float(v) for v in operands)
                elif str(operator) == 'l':
                    segments.append(start + tuple(float(v) for v in operands))
        expected_segments = _crop_mark_segments(expected)
        assert len(segments) == len(expected_segments), 'blank cells must not get trim marks'
        for actual, wanted in zip(segments, expected_segments):
            assert all(abs(a - b) <= .006 for a, b in zip(actual, wanted)), (actual, wanted)

    # The tool puts the pages edge to edge, at their size or scaled to the sheet.
    paper = SheetPaper((-30, -50, -40, -60)), SheetPaper(target=("size", (500, 480)))
    for fit, expected in ((False, [(40, 300, 240, 400), (290, 250, 390, 450), (80, 90, 200, 210)]),
                          (True, [(40, 287.5, 250, 392.5), (305, 240, 405, 440), (45, 40, 245, 240)])):
        height, out = 480, os.path.join(_TMP, f'nup-marks-fit-{fit}.pdf')
        _open(source)
        panel = _nup_panel()
        try:
            settings = panel._settings()
            # Use integral point values to check exact alignment at both zooms.
            panel._settings = lambda: replace(settings, paper=paper[fit], fit=fit, edge=40 * fit,
                                              marks="guides")
            panel._grid_image = lambda source, *_: images[source[1]]
            shown = []
            def marks(trim, *args, **kwargs):
                shown.append(trim)
                return _trim_mark_segments(trim, *args, **kwargs)
            with patch('tools.panels.nup._trim_mark_segments', side_effect=marks):
                preview, _ = panel._render_preview(1000, height * 2, 1.0)
            assert len(shown) == len(expected)
            for actual, wanted in zip(shown, expected):
                assert all(abs(a - b) < .001 for a, b in zip(actual, wanted)), (actual, wanted)
            preview = preview.toImage()
            _sync_async(panel)
            panel.save_pdf = lambda *_: out
            panel.open_result = lambda *_: None
            panel._run_action()
            exported = _render_image(out, 0, 1000)
            for rect, colour in zip(expected, ('#ff0000', '#00ff00', '#0000ff')):
                x0, y0, x1, y1 = rect
                for image in (preview, exported):
                    assert image.pixelColor(round(x0 + x1), round((height - (y0 + y1)/2)*2)).name() == colour
                    # The horizontal bottom-left crop tick must line up with
                    # the actual page edge, even when the cell has padding.
                    x, y = round((x0 - 5.5) * 2), round((height - y0) * 2)
                    assert image.pixelColor(x, y).lightness() < 150
        finally:
            panel.close(); panel.deleteLater(); _app.processEvents()


def test_nup_reads_visible_sheet_geometry_in_one_background_job():
    source = _source("nup-mark-metadata.pdf")
    _open(source)
    panel = _nup_panel()
    try:
        panel.cols.setValue(2); panel.rows.setValue(2)
        # Warm only the representative page, as on initial preview entry.
        page_size_pt(source, 0)
        panel._grid_image = lambda *a: None
        with patch('tools.panels._sheet_settings.submit', wraps=submit) as submitted:
            panel._render_preview(600, 500, 1.0, async_load=True)
            assert _wait_for(lambda: bool(panel._all_boxes))
            assert panel._all_boxes[1][0] == (100, 200)
            panel._render_preview(600, 500, 1.0, async_load=True)
            assert submitted.call_count == 1
    finally:
        panel.close(); panel.deleteLater(); _app.processEvents()


def test_nup_combines_the_page_of_scale_and_crop_with_a_sheet_of_its_own():
    source = _source("nup-mark-combined.pdf")
    state = _open(source)
    state.page_model.order.reverse()
    state.page_model.selected = {0, 2}
    crop = CropResizePanel()
    panel = _nup_panel(crop)
    try:
        panel.rows.setValue(1)
        custom = tr("Benutzerdefiniert (mm)")
        for selector, size in ((crop._media_format, (80, 60)), (crop._crop_format, (72, 54)),
                               (panel._media_format, (200, 150))):
            selector.set_format(custom)
            selector.set_custom_size(*size)
        for field, value in zip(crop._trim_size, (66, 48)):
            field.setValue(value)
        assert crop._trim_format.is_custom()
        crop._press_marks.setChecked(True)
        crop._crop_scale.setCurrentIndex(crop._crop_scale.findData("cut"))
        panel._grid_image = lambda *_: None
        shown = []
        with patch("tools.panels.nup_sheet.paint_page_number",
                   side_effect=lambda _p, _r, page: shown.append(page)):
            preview, _ = panel._render_preview(800, 600, 1)
        assert shown == [2, 0]
        assert abs(preview.width() - 800) <= 1 and abs(preview.height() - 600) <= 1
        assert panel._page_bar.property("page_total") == 1
        assert "66 × 48 mm" in panel._summary.text() and panel._warning.isHidden()

        out = os.path.join(_TMP, "combined-nup-and-trim.pdf")
        _sync_async(panel)
        panel.save_pdf = lambda *_: out
        panel.open_result = lambda *_: None
        panel._run_action()
        with pikepdf.open(out) as pdf:
            assert len(pdf.pages) == 1
            page = pdf.pages[0]
            assert all(abs(float(a) / MM_TO_PT - b) < .001
                       for a, b in zip(page.CropBox, (0, 0, 200, 150)))
            ops = pikepdf.parse_content_stream(page)
            assert sum(str(op) == "Do" for _, op in ops) == 2
            segments = [(tuple(float(v) / MM_TO_PT for v in start),
                         tuple(float(v) / MM_TO_PT for v in end))
                        for (start, move), (end, line) in zip(ops, ops[1:])
                        if str(move) == "m" and str(line) == "l"]
            assert len(segments) == 32, "expected the marks of two pieces, with cutting guides"
            # The first page is centred at (60, 75). Its bottom-left trim
            # corner is (27, 51) and its bleed starts at x=24.
            assert any(abs(y - 51) < .005 and abs(y2 - 51) < .005
                       and abs(x - (24 - 2 / MM_TO_PT)) < .005 and x2 < x
                       for (x, y), (x2, y2) in segments)
            assert sum(str(op) == "W" for _, op in ops) == 2, "pieces must clip to their cells"
        image = _render_image(out, 0, 800)
        assert image.pixelColor(240, 300).name() == "#0000ff"
        assert image.pixelColor(560, 300).name() == "#ff0000"
        assert image.pixelColor(400, 300).name() == "#ffffff", "artwork crossed the paper between"
        # Without a paper of its own the sheet is two pages wide.
        panel._media_format.set_format(tr("Wie Vorlage"))
        auto_preview, _ = panel._render_preview(800, 300, 1)
        assert abs(auto_preview.width() - 800) <= 1 and abs(auto_preview.height() - 300) <= 1
        # What is wrong with the page says where it was set.
        crop._media_format.set_custom_size(70, 50)
        _refused(panel, tr("Zuschneiden / Skalieren"), "BleedBox")
    finally:
        _dispose(panel, crop)


def test_nup_takes_the_marks_from_scale_and_crop():
    source = _source("nup-shared-pattern.pdf")
    _open(source)
    crop = CropResizePanel()
    panel = _nup_panel(crop)
    try:
        for field in crop._crop_edges.fields:
            field.setValue(3)
        panel.rows.setValue(1)
        panel.src_combo.setCurrentIndex(1)
        out = os.path.join(_TMP, "nup-shared-pattern-output.pdf")
        _sync_async(panel)
        panel.save_pdf = lambda *_: out
        panel.open_result = lambda *_: None
        for pattern, count in ((None, 0), ("outline", 8), ("registration", 32)):
            crop._press_marks.setChecked(pattern is not None)
            if pattern:
                crop._mark_pattern.setCurrentIndex(crop._mark_pattern.findData(pattern))
            with patch("tools.panels.nup._trim_mark_segments",
                       wraps=_trim_mark_segments) as preview_marks:
                preview, _ = panel._render_preview(600, 500, 1)
            assert preview is not None and panel._warning.isHidden()
            assert [call.args[3] for call in preview_marks.call_args_list] == [pattern] * (
                2 if pattern else 0)
            panel._run_action()
            with pikepdf.open(out) as pdf:
                ops = pikepdf.parse_content_stream(pdf.pages[0])
                assert sum(str(op) == "l" for _, op in ops) == count
        # Marks without any paper to stand on are said to be missing.
        for field in crop._crop_edges.fields:
            field.setValue(0)
        panel._render_preview(600, 500, 1)
        assert not panel._warning.isHidden() and panel.run_btn.isEnabled()
        panel._reset.click()
        assert crop._press_marks.isChecked(), "the sheet reset the page"
    finally:
        _dispose(panel, crop)


def test_nup_shortens_corner_marks_before_the_next_piece():
    source = os.path.join(_TMP, "nup-narrow-mark-gutter.pdf")
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(200, 100))
        pdf.save(source)
    _open(source)
    crop = CropResizePanel()
    panel = _nup_panel(crop)
    try:
        panel.rows.setValue(1)
        panel.src_combo.setCurrentIndex(1)
        # 2.5 mm between the pages, more around them.
        for field, value in zip((crop.cl2, crop.cr, crop.ct, crop.cb2), (1.25, 1.25, 3, 3)):
            field.setValue(value)
        for field in panel._crop_edges.fields:
            field.setValue(3)
        crop._press_marks.setChecked(True)
        preview_marks = []
        original_marks = NUpLayout.marks

        def capture(layout, pieces):
            marks = original_marks(layout, pieces)
            preview_marks.extend(marks)
            return marks

        with patch.object(NUpLayout, "marks", capture):
            preview, _ = panel._render_preview(600, 500, 1)
        assert preview is not None
        out = os.path.join(_TMP, "nup-narrow-mark-gutter-output.pdf")
        _sync_async(panel)
        panel.save_pdf = lambda *_: out
        panel.open_result = lambda *_: None
        panel._run_action()
        with pikepdf.open(out) as pdf:
            ops = pikepdf.parse_content_stream(pdf.pages[0])
            marks = [tuple(float(v) for v in (*move, *line))
                     for (move, m), (line, l) in zip(ops, ops[1:])
                     if str(m) == "m" and str(l) == "l"]
        left, right = 4.25 * MM_TO_PT + 200, 6.75 * MM_TO_PT + 200
        gutter_ticks = [(x0, x1) for x0, y0, x1, y1 in marks
                        if left < x0 < right and y0 == y1 and x0 != x1]
        assert len(marks) == 32
        assert len(preview_marks) == len(marks)
        assert all(abs(a - b) <= .006 for actual, expected in zip(marks, preview_marks)
                   for a, b in zip(actual, expected))
        assert len(gutter_ticks) == 4
        assert all(left + .25 < min(tick) < max(tick) < right - .25
                   for tick in gutter_ticks)
    finally:
        _dispose(panel, crop)


def test_registration_cross_is_omitted_as_a_whole_when_one_arm_is_obstructed():
    piece = (10, 10, 110, 110)
    stock = (0, 0, 200, 200)
    # This neighbour intersects the vertical arm of the left cross but not
    # its horizontal arm. A lone arm would no longer be a registration cross.
    neighbour = (7, 61, 8, 62)
    marks = _trim_mark_segments(piece, piece, stock, 'registration',
                                strict=False, obstacles=(neighbour,))
    assert len(marks) == 14
    assert not any(min(x0, x1) < 7.5 < max(x0, x1) and y0 == y1 == 60
                   for x0, y0, x1, y1 in marks)
