"""Booklet previews show the exported faces without rasterising an imposed PDF."""
import os
from unittest.mock import patch
import pikepdf
import pypdfium2 as pdfium
from PyQt6.QtGui import QColor, QImage
from tests.support import FX, _TMP, _app, _open, _sync_async, _wait_for
from tools.app_state import AppState
from tools.i18n import tr
from tools.jobs import null_progress
from tools.panels import _box_settings
from tools.panels._booklet import Binding, write_booklet
from tools.panels._imposition import _booklet_sides
from tools.panels._press_boxes import PagePreparation, PressBoxes, read_page_boxes
from tools.panels.crop_resize import CropResizePanel
from tools.panels.impose import ImposePanel
from tools.render.caches import _FullPageCache, _ThumbnailCache
from tools.render.document_cache import PDFIUM_LOCK
from tools.render.images import _render_image


def test_booklet_export_reads_geometry_in_owned_job():
    panel = ImposePanel()
    output = os.path.join(_TMP, 'booklet-background-geometry.pdf')
    captured = {}
    try:
        panel.require_pdf = lambda: FX['normal']
        panel.save_pdf = lambda *args: output
        panel.run_async = lambda work, **kwargs: captured.update(work=work, options=kwargs)
        with patch('tools.panels._booklet._write_spreads', side_effect=AssertionError('GUI read')):
            panel._run_action()
        assert captured['options']['source_paths'] == (FX['normal'],)
        result = captured['work'](null_progress())
        assert result[0] == output and os.path.exists(output)
    finally:
        panel.close()
        panel.deleteLater()


def test_booklet_preview_navigation_and_padding():
    state = _open(FX['normal'])  # Five source pages occupy four sheet faces.
    panel = ImposePanel()
    try:
        panel._page_image = lambda *args: None
        for side, expected in enumerate(([0], [1], [2], [3, 4])):
            panel._sheet_index = side
            shown = []
            with patch('tools.panels.impose.paint_page_number',
                       side_effect=lambda _p, _r, page: shown.append(page)):
                preview, _ = panel._render_preview(600, 500, 1.0)
            assert preview is not None
            assert shown == expected, (side, shown)
            assert panel._sheet_bar.maximum() == 3
            assert panel._pane.navigation.total.text() == tr('von {p0}').format(p0=4)
        panel._sheet_bar.setValue(0)
        panel._step_sheet(1)
        assert panel._sheet_index == 1
        assert panel._sheet_status.text() == tr('Blatt {p0} / {p1} · {p2}').format(
            p0=1, p1=2, p2=tr('Rückseite'))
        assert state.current_page == 0, 'sheet navigation turned the source page'
        panel._step_sheet(1)
        assert panel._sheet_index == 2
        panel._step_sheet(10)
        assert panel._sheet_index == 3
    finally:
        panel.close()
        panel.deleteLater()


def test_booklet_preview_matches_exported_front_and_back():
    path = FX['booklet32']
    _open(path)
    panel = ImposePanel()
    output = os.path.join(_TMP, 'booklet-preview-output.pdf')
    try:
        panel.save_pdf = lambda *a: output
        panel.open_result = lambda *a: None
        _sync_async(panel)
        panel._run_action()
        # Real source pixels in the shared cache, not a render of the imposed
        # file: this is also the path used when the viewer has drawn them first.
        for page in (31, 0, 1, 30, 17, 14, 15, 16):
            image = _render_image(path, page, 800)
            _ThumbnailCache.put((path, page, 0, 800), image)
        with PDFIUM_LOCK:
            doc = pdfium.PdfDocument(output)
            try:
                for side in (0, 1, 14, 15):
                    panel._sheet_index = side
                    preview, info = panel._render_preview(600, 500, 1.0)
                    assert 'rendert' not in info
                    rendered_page = doc[side]
                    try:
                        actual = rendered_page.render(scale=.5).to_pil().convert('RGB')
                    finally:
                        rendered_page.close()
                    shown = preview.toImage()
                    for fx in (.25, .75):
                        actual_rgb = actual.getpixel((int(actual.width * fx), actual.height // 2))
                        preview_rgb = shown.pixelColor(int(shown.width() * fx), shown.height() // 2)
                        assert max(abs(a - b) for a, b in zip(
                            actual_rgb, preview_rgb.getRgb()[:3])) <= 3, side
            finally:
                doc.close()
    finally:
        panel.close()
        panel.deleteLater()


def test_booklet_preview_reuses_both_screen_caches():
    path = FX['normal']
    _open(path)
    panel = ImposePanel()
    image = QImage(800, 1000, QImage.Format.Format_RGB32)
    image.fill(QColor('red'))
    try:
        for cache in ('full', 'thumbnail'):
            _FullPageCache.invalidate(path)
            _ThumbnailCache.invalidate(path)
            if cache == 'full':
                _FullPageCache.put(path, 0, 0, 800, 1000, (image, 595, 842, 1.0, []))
            else:
                _ThumbnailCache.put((path, 0, 0, 800), image)
            with patch('tools.panels.impose._render_queue.submit',
                       side_effect=AssertionError('cached page was rendered again')):
                result = panel._page_image((path, 0, 0), (595, 842), 400)
            assert result is not None and result.pixelColor(0, 0) == QColor('red')
    finally:
        _FullPageCache.invalidate(path)
        _ThumbnailCache.invalidate(path)
        panel.close()
        panel.deleteLater()


def test_booklet_preview_follows_model_without_snapshot():
    state = _open(FX['normal'])
    model = state.page_model
    model.order.reverse()
    model.rotations[model.order[0]] = 90
    panel = ImposePanel()
    try:
        with patch('tools._base.ensure_view_snapshot',
                   side_effect=AssertionError('preview flattened the document')):
            sources = panel._preview_sources()
            assert sources[0] == (FX['normal'], 4, 90)
            boxes = read_page_boxes(sources)
            assert boxes[0][0][0] > boxes[0][0][1]
            panel._page_image = lambda *a: None
            preview, _ = panel._render_preview(600, 500, 1.0)
            assert preview is not None
            assert panel._all_boxes == boxes
        panel._crop_format.set_format(tr('Benutzerdefiniert (mm)'))
        panel._crop_format.set_custom_size(900, 100)
        preview, _ = panel._render_preview(600, 500, 1.0)
        assert preview is not None, 'an impossible sheet must stay in sight'
        assert not panel._problem_label.isHidden() and 'BleedBox' in panel._problem_label.text()
        assert not panel.run_btn.isEnabled()
        panel._reset.click()
        preview, _ = panel._render_preview(600, 500, 1.0)
        assert preview is not None
        assert panel._problem_label.isHidden() and panel.run_btn.isEnabled()
    finally:
        panel.close()
        panel.deleteLater()


def test_booklet_column_says_what_comes_out():
    """Five pages need two folded sheets and leave three sides blank."""
    _open(FX['normal'])
    panel = ImposePanel()
    try:
        panel._page_image = lambda *a: None
        _, info = panel._render_preview(600, 500, 1.0)
        summary = panel._summary.text()
        for part in (tr('{p0} Seiten auf {p1} Bögen, beidseitig.').format(p0=5, p1=2),
                     tr('{p0} Seiten bleiben leer.').format(p0=3),
                     tr('Fertiges Heft: {p0}.').format(p0='210 × 297 mm'),
                     tr('Beim Drucken über die kurze Kante wenden.')):
            assert part in summary, (part, summary)
        assert '420' in info and '297' in info
        fields = panel._media_format.width_mm, panel._media_format.height_mm
        size = lambda: tuple(round(field.value()) for field in fields)
        assert size() == (420, 297) and not any(field.isEnabled() for field in fields)
        panel._sections_of.setCurrentIndex(panel._sections_of.findData(1))
        panel._render_preview(600, 500, 1.0)
        assert tr('{p0} Lagen.').format(p0=2) in panel._summary.text()
        panel._media_pct.setValue(50)
        panel._reset.click()
        assert panel._per_section() is None and panel._media_target is None
    finally:
        panel.close()
        panel.deleteLater()


def test_the_boxes_are_the_ones_of_scale_and_crop():
    """Same controls, same choices, same defaults but for the orientation, and the
    same settings give the same geometry on a page as large as the opened sheet."""
    _open(FX['normal'])
    crop, book = CropResizePanel(), ImposePanel()
    try:
        controls = ('_media_format', '_crop_format', '_trim_format', '_crop_scale', '_mark_pattern')
        for name in controls:
            boxes = [getattr(getattr(panel, name), 'combo', getattr(panel, name))
                     for panel in (crop, book)]
            texts = [[box.itemText(i) for i in range(box.count())] for box in boxes]
            assert texts[0] == texts[1] and boxes[0].currentText() == boxes[1].currentText(), name
        for one, other in zip(crop.sections, book.sections):
            assert (one.caption.text(), one.tag.text()) == (other.caption.text(), other.tag.text())
        results = []
        for panel in (crop, book):
            panel._media_format.set_format('SRA3')
            panel._media_format.landscape.setChecked(True)
            panel._crop_format.set_format('A3')
            panel._crop_format.landscape.setChecked(True)
            panel._mirror_bleed.setValue(3)
            panel._press_marks.setChecked(True)
            preparation = PagePreparation((0, 0, 0, 0), panel._media_target, panel._crop_target,
                                          panel._press_settings())
            page = (0, 0, 1190, 842)
            results.append(preparation.geometry(1190, 842, (page, page)))
        assert results[0] == results[1]
    finally:
        for panel in (crop, book):
            panel.close()
            panel.deleteLater()


def _book(name, *, pages=8, width=100, height=150, bleed=10, trim=True):
    """Pages of `width` x `height` with `bleed` around them. Each is one grey, its
    bleed is darker, and a red bar stands at the inner edge of the finished page."""
    path = os.path.join(_TMP, name)
    with pikepdf.new() as pdf:
        for number in range(pages):
            page = pdf.add_blank_page(page_size=(width + 2 * bleed, height + 2 * bleed))
            if trim:
                page.obj['/TrimBox'] = pikepdf.Array([bleed, bleed, bleed + width, bleed + height])
                page.obj['/BleedBox'] = page.obj['/MediaBox']
            x = bleed if number % 2 == 0 else bleed + width - 4
            page.Contents = pdf.make_stream((
                f'.3 g 0 0 {width + 2 * bleed} {height + 2 * bleed} re f '
                f'{.5 + number / 20} g {bleed} {bleed} {width} {height} re f '
                f'1 0 0 rg {x} {bleed} 4 {height} re f').encode())
        pdf.save(path)
    return path


def _picture(path, page, scale=4):
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(path)
        try:
            sheet = doc[page]
            try:
                return sheet.render(scale=scale).to_pil().convert('RGB')
            finally:
                sheet.close()
        finally:
            doc.close()


def test_finished_pages_meet_at_the_fold_and_bleed_stays_outside():
    source, out = _book('fold_source.pdf'), os.path.join(_TMP, 'fold_out.pdf')
    boxes = PressBoxes((0,) * 4, (0,) * 4, 'actual', (0, 0), None, trim_declared=True)
    write_booklet(source, out, PagePreparation((0,) * 4, None, None, boxes), Binding(),
                  null_progress())
    with pikepdf.open(out) as pdf:
        assert len(pdf.pages) == 4
        for page in pdf.pages:
            assert [round(float(v)) for v in page.MediaBox] == [0, 0, 220, 170]
            assert [round(float(v)) for v in page.TrimBox] == [10, 10, 210, 160]
            assert [round(float(v)) for v in page.BleedBox] == [0, 0, 220, 170]
    picture = _picture(out, 0)
    middle = picture.height // 2
    # Page 8 and page 1: their bars, 4 pt each, touch at the fold.
    assert all(picture.getpixel((x, middle)) == (255, 0, 0) for x in range(4 * 106 + 2, 4 * 114 - 2))
    assert max(picture.getpixel((20, middle))) < 90, 'the bleed is missing outside'


def test_creep_moves_inner_pages_to_the_fold_and_sections_start_again():
    for per_section, moves in ((None, (0, 2, 4)), (2, (0, 2, 0))):
        binding = Binding(sheets_per_section=per_section, thickness=2, creep_fit='cut')
        source, out = _book('creep.pdf', pages=12, trim=True), os.path.join(_TMP, 'creep_out.pdf')
        boxes = PressBoxes((0,) * 4, (0,) * 4, 'actual', (0, 0), None, trim_declared=True)
        write_booklet(source, out, PagePreparation((0,) * 4, None, None, boxes), binding,
                      null_progress())
        for sheet, move in enumerate(moves):
            picture = _picture(out, 2 * sheet)
            middle = picture.height // 2
            red = [x for x in range(picture.width) if picture.getpixel((x, middle)) == (255, 0, 0)]
            assert abs(len(red) / 4 - (8 - 2 * move)) < .8, (per_section, sheet, len(red) / 4)


def test_mirrored_bleed_starts_where_creep_has_moved_the_page():
    """It mirrored the bare strip that creep leaves, white on both sides of the cut."""
    source = _book('creep_mirror.pdf', pages=8, bleed=0, trim=False)
    out = os.path.join(_TMP, 'creep_mirror_out.pdf')
    boxes = PressBoxes((0,) * 4, (0,) * 4, 'actual', (0, 0), None, trim_declared=True, mirror=6)
    scaled = PressBoxes((0,) * 4, (0,) * 4, 'actual', (0, 0), None, trim_declared=True, mirror=6,
                        crop_scale='fit')
    preparations = (PagePreparation((0,) * 4, None, None, boxes),
                    PagePreparation((0,) * 4, ('size', (412, 312)), ('media', None), scaled))
    for preparation, how in [(p, how) for p in preparations for how in ('stretch', 'fit', 'cut')]:
        write_booklet(source, out, preparation, Binding(thickness=2, creep_fit=how),
                      null_progress())
        with pikepdf.open(out) as pdf:
            assert len(pdf.pages) == 4
            trims = {tuple(round(float(v), 2) for v in page.TrimBox) for page in pdf.pages}
            assert len(trims) == 1, 'creep moves the content, never the boxes'
        for side in range(4):
            picture = _picture(out, side)
            for y in (4, picture.height // 2, picture.height - 5):
                light = [x for x in range(2, picture.width - 2)
                         if min(picture.getpixel((x, y))) > 240]
                assert not light, (how, side, y, light[0] / 4, light[-1] / 4)
            for x in (4, picture.width // 4, picture.width - 5):
                light = [y for y in range(2, picture.height - 2)
                         if min(picture.getpixel((x, y))) > 240]
                assert not light, (how, side, x, light[0] / 4, light[-1] / 4)


def test_creep_keeps_the_whole_page_unless_cutting_is_chosen():
    """The bar at the inner edge of each page must stay at the fold, whole."""
    source = _book('creep_whole.pdf', pages=8, bleed=0, trim=False)
    out = os.path.join(_TMP, 'creep_whole_out.pdf')
    boxes = PressBoxes((0,) * 4, (0,) * 4, 'actual', (0, 0), None, trim_declared=True)
    for how, bar, top in (('stretch', 7.84, 0), ('fit', 7.84, 1.5), ('cut', 4, 0)):
        write_booklet(source, out, PagePreparation((0,) * 4, None, None, boxes),
                      Binding(thickness=2, creep_fit=how), null_progress())
        picture = _picture(out, 2, 8)       # the inner sheet, moved in by 2 pt
        red = [x for x in range(picture.width)
               if picture.getpixel((x, picture.height // 2)) == (255, 0, 0)]
        assert abs(len(red) / 8 - bar) < .4, (how, len(red) / 8)
        x = picture.width // 4
        first = next(y for y in range(picture.height) if min(picture.getpixel((x, y))) < 240)
        assert abs(first / 8 - top) < .3, (how, first / 8)


def test_creep_scaling_starts_stretched_and_follows_the_tick():
    _open(FX['normal'])
    panel = ImposePanel()
    try:
        box = panel._creep_fit
        assert [box.itemData(i) for i in range(box.count())] == [
            panel._crop_scale.itemData(i) for i in range(panel._crop_scale.count())]
        assert box.currentData() == 'stretch' and not box.isEnabled()
        panel._creep.setChecked(True)
        assert box.isEnabled()
        box.setCurrentIndex(box.findData('cut'))
        assert panel._binding().creep_fit == 'cut'
        panel._reset_values()
        assert box.currentData() == 'stretch' and not box.isEnabled()
    finally:
        panel.close()
        panel.deleteLater()


def test_sheet_and_bleed_start_in_landscape():
    _open(FX['normal'])
    panel = ImposePanel()
    try:
        def check():
            for selector, target in ((panel._media_format, '_media_target'),
                                     (panel._crop_format, '_crop_target')):
                selector.set_format('A4')
                width, height = getattr(panel, target)[1]
                assert selector.landscape.isChecked() and width > height
            assert not panel._trim_format.landscape.isChecked()

        check()
        panel._media_format.landscape.setChecked(False)
        panel._crop_format.landscape.setChecked(False)
        assert panel._media_target[1][0] < panel._media_target[1][1]
        panel._reset_values()
        check()
        # What is typed in is meant as it is typed, whichever way round.
        media = panel._media_format
        media.set_format(tr('Benutzerdefiniert (mm)'))
        for size in ((420, 297), (297, 420)):
            for field, value in zip((media.width_mm, media.height_mm), size):
                field.setValue(value)
            assert [round(v / 72 * 25.4) for v in panel._media_target[1]] == list(size)
        media.landscape.setChecked(False)
        assert [round(v / 72 * 25.4) for v in panel._media_target[1]] == [420, 297]
        panel._reset_values()
        panel._media_pct.setValue(50)
        check()
    finally:
        panel.close()
        panel.deleteLater()


def test_cut_marks_are_on_the_outside_of_the_cover_only():
    source = _book('cover_marks.pdf', pages=12, width=200, height=280)
    out = os.path.join(_TMP, 'cover_marks_out.pdf')
    for right, sections in ((False, None), (True, 1)):
        for mirror in (0, 9):
            boxes = PressBoxes((0,) * 4, (0,) * 4, 'actual', (0, 0), 'registration',
                               trim_declared=True, mirror=mirror, fold_marks=mirror > 0)
            preparation = PagePreparation((-30,) * 4, None, None, boxes)
            write_booklet(source, out, preparation,
                          Binding(right, sections, thickness=1), null_progress())
            with pikepdf.open(out) as pdf:
                sizes = {tuple(round(float(v), 2) for v in page.MediaBox) for page in pdf.pages}
                lines = []
                for page in pdf.pages:
                    page.contents_coalesce()
                    ops = pikepdf.parse_content_stream(page)
                    lines.append(sum(str(op.operator) == 'l' for op in ops))
            assert len(sizes) == 1, sizes
            assert lines[0] > lines[1] and len(set(lines[1:])) == 1, lines
            # What is left on the other sides is the fold marks.
            assert lines[1] == (6 if mirror else 0), lines


def test_sections_and_right_binding_keep_every_page_once():
    for pages in (1, 4, 13, 40):
        for per_section in (None, 1, 3):
            for right in (False, True):
                sides = _booklet_sides(pages, per_section, right)
                shown = sorted(page for side in sides for page in side if page is not None)
                assert shown == list(range(pages)) and len(sides) % 2 == 0
    assert _booklet_sides(16, 2) == [[7, 0], [1, 6], [5, 2], [3, 4],
                                     [15, 8], [9, 14], [13, 10], [11, 12]]
    assert _booklet_sides(4, right=True) == [[0, 3], [2, 1]]


def test_booklet_preview_shows_the_exported_sheet_with_every_setting():
    source = _book('preview_book.pdf', pages=8, width=200, height=280, bleed=9)
    _open(source)
    panel = ImposePanel()
    out = os.path.join(_TMP, 'preview_book_out.pdf')
    try:
        panel.save_pdf = lambda *a: out
        panel.open_result = lambda *a: None
        _sync_async(panel)

        def mirrored():
            panel._mirror_bleed.setValue(4)
            panel._press_marks.setChecked(True)
            panel._fold_marks.setChecked(True)
            panel._creep.setChecked(True)
            panel._thickness.setValue(1)

        def shrunk():
            mirrored()
            panel._creep_fit.setCurrentIndex(panel._creep_fit.findData('fit'))
            panel._thickness.setValue(2)

        def uneven_paper():
            panel._crop_edges.fields[0].setValue(20)
            panel._crop_edges.fields[2].setValue(8)

        def on_a4():
            panel._media_format.set_format('A4')
            panel._media_format.landscape.setChecked(True)
            panel._crop_format.set_format(tr('Wie Blattgröße'))
            panel._creep.setChecked(True)
            panel._thickness.setValue(1)

        def bound_right():
            panel._side.setCurrentIndex(1)
            panel._sections_of.setCurrentIndex(panel._sections_of.findData(1))

        with patch.object(_box_settings, 'paint_boxes'):    # guides are not printed
            for setup in (lambda: None, mirrored, shrunk, uneven_paper, on_a4, bound_right):
                panel._reset_values()
                setup()
                panel._render_preview(500, 400, 1.0)
                assert not panel._problems, panel._problems
                panel._run_action()
                for side in range(4):
                    panel._sheet_index = side
                    assert _wait_for(lambda: 'rendert' not in panel._render_preview(500, 400, 1.0)[1])
                    shown = panel._render_preview(500, 400, 1.0)[0].toImage()
                    wanted = _picture(out, side, 1).resize((shown.width(), shown.height()))
                    fold = shown.width() // 2
                    wrong = checked = 0
                    for x in range(3, shown.width() - 3, 5):
                        if abs(x - fold) < 25:
                            continue        # the dashed line is on the screen only
                        for y in range(3, shown.height() - 3, 7):
                            colour = shown.pixelColor(x, y).getRgb()[:3]
                            checked += 1
                            # One pixel of play for the blurred edges.
                            wrong += all(max(abs(a - b) for a, b in zip(
                                colour, wanted.getpixel((x + dx, y + dy)))) > 40
                                for dx in (-1, 0, 1) for dy in (-1, 0, 1))
                    assert wrong / checked < .01, (setup, side, wrong / checked)
        with pikepdf.open(out) as pdf:
            assert len(pdf.pages) == 4
    finally:
        panel.close()
        panel.deleteLater()


def test_back_of_uneven_paper_lies_behind_its_front():
    source, out = _book('uneven.pdf', pages=4), os.path.join(_TMP, 'uneven_out.pdf')
    boxes = PressBoxes((0,) * 4, (0,) * 4, 'actual', (0, 0), None, trim_declared=True)
    write_booklet(source, out, PagePreparation((0, 0, -30, -5), None, None, boxes), Binding(),
                  null_progress())
    with pikepdf.open(out) as pdf:
        width = float(pdf.pages[0].MediaBox[2])
        front, back = ([float(v) for v in page.TrimBox] for page in pdf.pages)
        assert abs(front[0] - (width - back[2])) < .01 and abs(front[0] - back[0]) > 20


def test_fold_marks_need_room_or_say_so():
    page = (0, 0, 400, 300)
    boxes = PressBoxes((0,) * 4, (0,) * 4, 'actual', (0, 0), None, fold_marks=True)
    try:
        PagePreparation((0,) * 4, None, None, boxes).geometry(400, 300, (page, page))
    except ValueError as error:
        assert str(error) == tr('Für Falzmarken über und unter dem Endformat mindestens 2 mm '
                                'Platz lassen.')
    else:
        raise AssertionError('marks on the finished booklet')
    size, _, press = PagePreparation((-20,) * 4, None, None, boxes).geometry(400, 300, (page, page))
    assert len(press.marks) == 6 and all(x0 == x1 == 220 for x0, _, x1, _ in press.marks)
    assert all(0 < y < 20 or 320 < y < size[1] for _, a, _, b in press.marks for y in (a, b))


def test_booklet_preview_loads_geometry_asynchronously_and_cancels_hidden_renders():
    _open(FX['normal'])
    panel = ImposePanel()
    try:
        panel.resize(1000, 700)
        panel.show()
        assert _wait_for(lambda: bool(panel._all_boxes) and panel._preview.pixmap() is not None)
        assert panel._all_boxes_key is not None
        assert _wait_for(lambda: 'rendert' not in panel._preview_info.text())
        panel.hide()
        _app.processEvents()
        assert not panel._tasks
        AppState.get().current_pdf = FX['single']
        assert panel._sheet_index == 0 and not panel._all_boxes
    finally:
        panel.close()
        panel.deleteLater()
