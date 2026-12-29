"""
Layout settings that cannot be carried out: the preview stays and marks why.
"""
import os
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from tools.i18n import tr
from tools.jobs import null_progress
from tools.panels._press_boxes import write_press_boxes
from tools.panels.crop_resize import CropResizePanel
from tools.panels.impose import ImposePanel
from tests.support import FX, MM, _TMP, _app, _dispose, _nup_panel, _open, _refused, _spin


def _panel():
    _open(FX["framed"])
    return CropResizePanel()


def _custom(selector, *size):
    selector.set_format(tr("Benutzerdefiniert (mm)"))
    selector.set_custom_size(*size)


def _reddish(image, x, y):
    colour = image.pixelColor(int(x), int(y))
    return colour.red() > colour.green() + 20 and colour.red() > colour.blue() + 20


def test_a_bleedbox_wider_than_the_sheet_is_shown_and_marked_beside_it():
    panel = _panel()
    try:
        panel._bleed_size[0].setValue(230)
        _refused(panel, "BleedBox", "Blattgröße")
        (problem,) = panel._problems
        # 10 mm on each side, and nothing on the sheet itself.
        assert [[round(v / MM) for v in area] for area in problem.areas] == [
            [-10, 0, 0, 297], [210, 0, 220, 297]]
        pixmap, _ = panel._render_preview(400, 500, 1)
        image = pixmap.toImage()
        left, _, right, _ = panel._pane._overhang
        assert left > 5 and right > 5
        middle = image.height() / 2
        assert _reddish(image, left / 2, middle)
        assert _reddish(image, image.width() - right / 2, middle)
        assert not _reddish(image, left + 6, middle)
        # Rulers and guides go on measuring the sheet.
        sheet_px = image.width() - left - right
        panel._pane.label.setPixmap(pixmap)
        x, _, scale = panel._pane._sheet_on_screen()
        assert abs(scale - sheet_px / (210 * MM)) < .01
        assert x == panel._pane._sheet_origin(*panel._pane._sheet_px)[0] + left
        # Back to a size that works, and everything is released.
        panel._bleed_size[0].setValue(200)
        panel._render_preview(400, 500, 1)
        assert panel.run_btn.isEnabled() and panel._problem_label.isHidden()
        assert panel._pane._overhang == (0, 0, 0, 0)
    finally:
        _dispose(panel)


def test_nested_boxes_that_are_both_too_large_leave_the_page_clear():
    for bleed, trim, mirror in (((230, 320), (250, 340), 0), ((230, 320), (250, 300), 0),
                                ((230, 297), (250, 297), 0), ((220, 307), (240, 330), 5)):
        panel = _panel()
        try:
            _custom(panel._crop_format, *bleed)
            _custom(panel._trim_format, *trim)
            panel._mirror_bleed.setValue(mirror)
            _refused(panel, "Blattgröße", "TrimBox")
            image = panel._render_preview(600, 700, 1)[0].toImage()
            left, top, right, bottom = panel._pane._overhang
            width, height = image.width() - left - right, image.height() - top - bottom
            scale = width / 210
            red = lambda x, y: _reddish(image, left + x * scale, top + y * scale)
            # On the sheet nothing is wrong, right up to its edges ...
            for x in (4, 60, 105, 150, 206):
                for y in (4, 80, 150, 220, 293):
                    assert not red(x, y), (bleed, trim, mirror, x, y)
            # ... and beside it both boxes are marked, on opposite sides alike.
            outer = [(w + 2 * mirror - s) / 2 for w, s in zip(bleed, (210, 297))]
            over = [(t - s) / 2 for t, s in zip(trim, (210, 297))]
            for reach in (outer, over):
                if reach[0] > 2:
                    assert red(-reach[0] + 1, 148) and red(210 + reach[0] - 1, 148)
                if reach[1] > 2:
                    assert red(105, -reach[1] + 1) and red(105, 297 + reach[1] - 1)
        finally:
            _dispose(panel)


def test_every_refusal_of_the_export_is_marked_in_the_preview():
    cases = {
        "bleed over sheet": lambda p: _custom(p._crop_format, 250, 320),
        "bleed off fixed sheet": lambda p: (_custom(p._media_format, 210, 297),
                                            p._mirror_bleed.setValue(5)),
        "trim over bleed": lambda p: _custom(p._trim_format, 215, 297),
        "trim over mirrored bleed": lambda p: (p._mirror_bleed.setValue(3),
                                               _custom(p._trim_format, 230, 297)),
        "bleed too small for the default trim": lambda p: (
            p._trim_format.set_format(tr("Abstände zur BleedBox")), _custom(p._crop_format, 4, 4)),
        "no room for marks": lambda p: p._press_marks.setChecked(True),
        "nothing left": lambda p: p.ct.setValue(-400),
        "nothing left, mirrored": lambda p: (p.ct.setValue(-400), p._mirror_bleed.setValue(3)),
        "no room to mirror": lambda p: (_custom(p._media_format, 20, 20),
                                        p._crop_format.set_format(tr("Wie Blattgröße")),
                                        p._mirror_bleed.setValue(15)),
    }
    for name, change in cases.items():
        panel = _panel()
        try:
            change(panel)
            reason = _refused(panel)
            assert any(problem.areas for problem in panel._problems), name
            out = os.path.join(_TMP, "refused_layout.pdf")
            try:
                write_press_boxes(
                    FX["framed"], out, None, tuple(mm * MM for mm in panel._margins_mm()),
                    panel._media_target, panel._crop_target, panel._press_settings(),
                    null_progress())
            except ValueError as exc:
                assert str(exc) in reason, (name, str(exc), reason)
            else:
                raise AssertionError(f"{name}: the export accepts what the preview refuses")
            assert not os.path.exists(out)
        finally:
            _dispose(panel)


def test_nup_marks_the_page_or_the_sheet_that_does_not_fit():
    page = _panel()
    panel = _nup_panel(page)
    try:
        _custom(panel._media_format, 320, 450)
        _refused(panel, "420 × 594 mm")
        # The whole grid is at fault where it leaves the sheet: 50 and 72 mm.
        assert [round(v / MM) for v in panel._problems[0].areas[0]] == [-50, -72, 0, 522]
        panel.edge.setValue(5)
        _refused(panel, "430 × 604 mm")
        panel.fit.setChecked(True)
        panel._render_preview(400, 500, 1)
        assert not panel._problems and panel.run_btn.isEnabled()
        panel.edge.setValue(200)
        _refused(panel, tr("Mindestrand zu groß — kein Platz für Inhalt."))
        panel.edge.setValue(0)
        # A problem of the prepared page lands on its slot, scaled with it.
        _custom(page._crop_format, 230, 297)
        _refused(panel, tr("Zuschneiden / Skalieren"), "BleedBox")
        area = next(problem for problem in panel._problems if problem.areas).areas[0]
        assert -10 * MM < area[0] < 0 and area[2] < 10 * MM
        # Resetting the sheet leaves the page alone, and the other way round.
        panel._reset.click()
        _refused(panel, "BleedBox")
        panel.duplex.setChecked(True)
        page._reset.click()
        panel._render_preview(400, 500, 1)
        assert panel.run_btn.isEnabled() and panel.duplex.isChecked()
    finally:
        _dispose(panel, page)


def test_booklet_names_the_sheet_it_needs_and_the_tool_that_is_at_fault():
    page = _panel()
    panel = ImposePanel()
    panel.use_page_tool(page)
    try:
        panel._media_format.set_format("A4")
        _refused(panel, "420 × 297 mm")
        assert panel._problems[0].areas
        panel._reset.click()
        _custom(page._crop_format, 230, 297)
        _refused(panel, tr("Zuschneiden / Skalieren"), "BleedBox")
        page._reset.click()
        panel._render_preview(400, 500, 1)
        assert panel.run_btn.isEnabled()
        # Bleed that the paper cuts off is worth a word, but no reason to refuse.
        page._mirror_bleed.setValue(3)
        panel._media_format.set_format("A3")
        panel._render_preview(400, 500, 1)
        assert panel._warning.text() == tr("Der Beschnitt passt nicht ganz auf den Bogen.")
        assert panel.run_btn.isEnabled() and not panel._warning.isHidden()
    finally:
        _dispose(panel, page)


def test_a_mistyped_size_does_not_shrink_the_page_away():
    panel = _panel()
    try:
        panel._bleed_size[0].setValue(2000)
        pixmap, _ = panel._render_preview(400, 500, 1)
        left, _, right, _ = panel._pane._overhang
        assert pixmap.width() - left - right > 120
    finally:
        _dispose(panel)


def test_enter_and_a_finished_run_leave_an_impossible_layout_switched_off():
    panel = _panel()
    panel.resize(1000, 740)
    panel.show()
    ran = []
    try:
        panel._run_action = lambda: ran.append(True)
        _spin(5)
        panel._bleed_size[0].setValue(230)
        assert not panel.run_btn.isEnabled()
        QTest.keyClick(panel, Qt.Key.Key_Return)
        assert not ran
        panel._safe_run()       # a run that ends must not switch it on again
        assert not panel.run_btn.isEnabled()
        panel._reset.click()
        _app.processEvents()
        assert panel.run_btn.isEnabled() and panel._problem_label.isHidden()
    finally:
        _dispose(panel)
