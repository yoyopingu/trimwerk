"""Save As converters produce real files and preserve the displayed page view."""
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas
from PyQt6.QtWidgets import QMessageBox

from tests.support import (_app, _close_unsaved, ON_WINDOWS, _open_single_view, _TMP, _wait_for)
from tools.export import export_formats, resolve_export, output_paths, export_document, export_pdf_parts, _snapshot
from tools import export
from tools.jobs import Cancelled, null_progress


def _fixture(folder):
    path = os.path.join(folder, 'source.pdf')
    c = canvas.Canvas(path, pagesize=(90, 120))
    for i, colour in enumerate(((1, 0, 0), (0, 0, 1))):
        c.setFillColorRGB(*colour)
        c.rect(0, 0, 90, 120, fill=1, stroke=0)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(10, 60, f'PAGE {i + 1}')
        c.showPage()
    c.save()
    return path


def test_format_resolution_and_numbered_names():
    formats = {f.key: f for f in export_formats()}
    folder = os.path.abspath('/tmp') + os.sep
    assert {'pdf', 'odt', 'docx', 'pptx', 'odg', 'txt', 'html', 'svg', 'ps', 'png'} <= formats.keys()
    assert resolve_export(folder + 'out', formats['docx'].dialog_filter()) == (folder + 'out.docx', formats['docx'])
    assert resolve_export(folder + 'out.pdf', formats['png'].dialog_filter()) == (folder + 'out.png', formats['png'])
    assert resolve_export(folder + 'out.JPEG')[1].key == 'jpeg'
    assert resolve_export(folder + 'out.txt', formats['pdf'].dialog_filter())[1].key == 'txt'
    assert output_paths(folder + 'a.png', formats['png'], 2) == [folder + 'a_001.png', folder + 'a_002.png']
    assert output_paths(folder + 'a.tiff', formats['tiff'], 2) == [folder + 'a.tiff']
    try:
        resolve_export(folder + 'out.nonsense')
    except ValueError:
        pass
    else:
        raise AssertionError('unknown extension silently accepted')


def test_snapshot_keeps_order_foreign_pages_and_independent_duplicate_rotations():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        other = os.path.join(folder, 'foreign.pdf')
        c = canvas.Canvas(other, pagesize=(30, 40))
        c.drawString(1, 15, 'FOREIGN'); c.showPage(); c.save()
        out = os.path.join(folder, 'view.pdf')
        _snapshot(((source, 1, 90), (source, 1, 0), (other, 0, 0), (source, 0, 180)), out, null_progress())
        reader = PdfReader(out)
        assert [p.extract_text().strip() for p in reader.pages] == ['PAGE 2', 'PAGE 2', 'FOREIGN', 'PAGE 1']
        assert [p.rotation for p in reader.pages] == [90, 0, 0, 180]
        assert tuple(reader.pages[2].mediabox)[2:] == (30, 40)
        assert PdfReader(source).pages[1].rotation == 0


def test_export_rejects_stale_page_indices_without_replacing_output():
    fmt = next(f for f in export_formats() if f.key == 'pdf')
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        out = os.path.join(folder, 'existing.pdf')
        Path(out).write_bytes(b'existing output')
        try:
            export_document(((source, 0, 0), (source, 99, 0)), out, fmt, null_progress())
        except RuntimeError as exc:
            assert 'Seitenzahl' in str(exc)
        else:
            raise AssertionError('export silently omitted the missing page')
        assert Path(out).read_bytes() == b'existing output'


def test_split_parts_stage_all_pages_and_reject_stale_sources():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        targets = [os.path.join(folder, 'part1.pdf'), os.path.join(folder, 'part2.pdf')]
        for path in targets:
            Path(path).write_bytes(b'old output')
        parts = (((source, 1, 90),), ((source, 99, 0),))
        try:
            export_pdf_parts(parts, targets, [source], null_progress())
        except ValueError:
            pass
        else:
            raise AssertionError('missing page was silently omitted')
        assert all(Path(path).read_bytes() == b'old output' for path in targets)
        parts = (((source, 1, 90),), ((source, 0, 0),))
        export_pdf_parts(parts, targets, [source], null_progress())
        assert [PdfReader(path).pages[0].extract_text().strip() for path in targets] == ['PAGE 2', 'PAGE 1']
        assert PdfReader(targets[0]).pages[0].rotation == 90
        try:
            export_pdf_parts((parts[0],), [source], [source], null_progress())
        except ValueError:
            pass
        else:
            raise AssertionError('live source was replaced')


def test_snapshot_clips_crop_box_to_media_box():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        cropped = os.path.join(folder, 'oversized_crop.pdf')
        writer = PdfWriter(clone_from=source)
        writer.pages[0].cropbox.lower_left = (-30, -40)
        writer.pages[0].cropbox.upper_right = (200, 300)
        writer.write(cropped)
        writer.close()
        out = os.path.join(folder, 'view.pdf')
        _snapshot(((cropped, 0, 0),), out, null_progress())
        page = PdfReader(out).pages[0]
        assert tuple(page.mediabox) == (0, 0, 90, 120)


def test_every_installed_image_encoder_and_multipage_tiff():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        sources = ((source, 1, 90), (source, 0, 0))
        for fmt in export_formats():
            if fmt.backend != 'image':
                continue
            out = os.path.join(folder, 'image.' + fmt.extensions[0])
            paths = export_document(sources, out, fmt, null_progress(), dpi=72)
            assert paths == output_paths(out, fmt, 2)
            with Image.open(paths[0]) as first:
                assert first.size == (120, 90), (fmt.key, first.size)
                if fmt.key == 'tiff':
                    assert first.n_frames == 2
                    first.seek(1)
                    assert first.size == (90, 120)
            if fmt.per_page:
                with Image.open(paths[1]) as second:
                    assert second.size == (90, 120), fmt.key
        assert not list(Path(folder).glob('.trimwerk-export-*'))


def test_text_web_vector_and_postscript_converters():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        sources = ((source, 1, 90), (source, 0, 0))
        for fmt in export_formats():
            if fmt.backend not in ('text', 'html', 'xml', 'cairo'):
                continue
            out = os.path.join(folder, 'output.' + fmt.extensions[0])
            paths = export_document(sources, out, fmt, null_progress())
            assert all(os.path.getsize(p) > 0 for p in paths), fmt.key
            data = Path(paths[0]).read_text(errors='replace')
            if fmt.key in ('txt', 'html', 'xml'):
                assert data.index('PAGE 2') < data.index('PAGE 1'), fmt.key
            if fmt.key == 'svg':
                root = ElementTree.parse(paths[0]).getroot()
                assert root.tag.endswith('svg')
                assert root.attrib['width'] == '120pt' and root.attrib['height'] == '90pt'
            if fmt.key in ('ps', 'eps'):
                assert data.startswith('%!PS-Adobe')
            if fmt.key == 'html':
                assert not list(Path(folder).glob('*-*.png')), 'image sidecars escaped staging'


def test_failure_cancellation_and_missing_program_leave_existing_output_intact():
    fmt = next(f for f in export_formats() if f.key == 'png')
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        out = os.path.join(folder, 'out.png')
        Path(out).write_bytes(b'original')
        with patch('tools.export.shutil.which', return_value=None):
            try:
                export_document(((source, 0, 0),), out, fmt, null_progress())
            except RuntimeError as e:
                assert 'pdftoppm' in str(e)
            else:
                raise AssertionError('missing binary accepted')
        assert Path(out).read_bytes() == b'original'
        with patch('tools.export._convert', side_effect=Cancelled()):
            try:
                export_document(((source, 0, 0),), out, fmt, null_progress())
            except Cancelled:
                pass
            else:
                raise AssertionError('cancellation ignored')
        assert Path(out).read_bytes() == b'original'
        assert not list(Path(folder).glob('.trimwerk-export-*'))


def test_image_export_does_not_reuse_a_previous_page_render():
    from subprocess import CompletedProcess

    fmt = next(f for f in export_formats() if f.key == 'png')
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        out = os.path.join(folder, 'out.png')
        targets = output_paths(out, fmt, 2)
        for path in targets:
            Path(path).write_bytes(b'existing output')
        report = null_progress()
        calls = []

        def fake_converter(command, cwd=None, **_kwargs):
            calls.append(command)
            if len(calls) == 1:
                Image.new('RGB', (10, 10), 'red').save(os.path.join(cwd, command[-1] + '.png'))
            return CompletedProcess(command, 0, b'', b'')

        with patch('tools.export._program', return_value='pdftoppm'), \
             patch.object(report, 'run', side_effect=fake_converter):
            try:
                export_document(((source, 0, 0), (source, 1, 0)), out, fmt, report, dpi=72)
            except OSError:
                pass
            else:
                raise AssertionError('missing render reused the preceding page')
        assert len(calls) == 2
        assert all(Path(path).read_bytes() == b'existing output' for path in targets)


def test_office_uses_correct_pdf_importer_isolated_profile_and_checks_output():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        report = null_progress()
        seen = []
        real_run = report.run
        def run(command, **kwargs):
            seen.append(command)
            if '--outdir' not in command:
                return real_run(command, **kwargs)
            dest = command[command.index('--outdir') + 1]
            ext = command[command.index('--convert-to') + 1].split(':')[0]
            Path(dest, 'document.' + ext).write_bytes(b'converted')
            from subprocess import CompletedProcess
            return CompletedProcess(command, 0, b'', b'')
        with patch('tools.export.shutil.which', side_effect=lambda name, find=shutil.which: 'soffice' if name == 'soffice' else find(name)), patch.object(report, 'run', side_effect=run):
            for fmt in export_formats():
                if fmt.backend != 'office':
                    continue
                out = os.path.join(folder, 'output.' + fmt.extensions[0])
                export_document(((source, 0, 0),), out, fmt, report)
                assert Path(out).read_bytes() == b'converted'
                expected_filter = 'HTML (StarWriter)' if fmt.key == 'rtf' else fmt.input_filter
                assert '--infilter=' + expected_filter in seen[-1]
                assert any(a.startswith('-env:UserInstallation=file:///') for a in seen[-1])
                assert fmt.extensions[0] + ':' + fmt.output_filter in seen[-1]


def test_save_as_routes_formats_honours_selection_and_keeps_pdf_tab():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        viewer, single = _open_single_view(source)
        tab = viewer.tabs.currentWidget()
        original_order = list(tab.model.order)
        try:
            viewer._toggle_manage()
            assert _wait_for(tab.in_manage_mode)
            tab.model.order.reverse()
            tab.model.rotations[1] = 90
            tab.model.selected = {1}
            out = os.path.join(folder, 'selected.png')
            fmt = next(f for f in export_formats() if f.key == 'png')
            with patch('tools.viewer.panel.QFileDialog.getSaveFileName', return_value=(out, fmt.dialog_filter())) as picker, \
                 patch('tools.viewer.panel.QInputDialog.getInt', return_value=(72, True)), \
                 patch('tools.viewer.panel.file_problem') as warning:
                viewer._save_as_current()
                assert _wait_for(lambda: getattr(tab, '_export_job', None) and tab._export_job.is_finished)
                _app.processEvents()
                assert os.path.isfile(out)
                assert not warning.called
                assert '*.docx' in picker.call_args.args[3] and '*.svg' in picker.call_args.args[3]
                assert tab.pdf_path == source
                assert tab.model.order == list(reversed(original_order))
                assert tab.model.rotations[1] == 90
                with Image.open(out) as image:
                    assert image.size == (120, 90)
                    assert image.convert('RGB').getpixel((10, 10))[2] > 240
            # Cancel the generated-file confirmation before launching any work.
            with patch('tools.viewer.panel.QMessageBox.question', return_value=QMessageBox.StandardButton.Cancel):
                old_job = tab._export_job
                viewer._export_current(tab, os.path.join(folder, 'all.png'), fmt)
                assert tab._export_job is old_job
        finally:
            _close_unsaved(viewer)
            viewer.close()
            viewer.deleteLater()
            _app.processEvents()


def test_export_confirms_replacement_of_dangling_symlinks():
    from tools.i18n import tr
    fmt = next(f for f in export_formats() if f.key == 'png')
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        viewer, _single = _open_single_view(source)
        tab = viewer.tabs.currentWidget()
        try:
            path = os.path.join(folder, 'single.png')
            os.symlink(os.path.join(folder, 'missing.png'), path)
            with patch('tools.viewer.panel.QMessageBox.question',
                       return_value=QMessageBox.StandardButton.No) as question:
                viewer._export_current(tab, path, fmt, [tab.model.order[0]],
                                       overwrite_confirmed=True, dpi=72)
                assert question.called
            assert os.path.islink(path)
            assert getattr(tab, '_export_job', None) is None

            path = os.path.join(folder, 'pages.png')
            target = output_paths(path, fmt, 2)[0]
            os.symlink(os.path.join(folder, 'missing-page.png'), target)
            with patch('tools.viewer.panel.QMessageBox.question',
                       return_value=QMessageBox.StandardButton.Cancel) as question:
                viewer._export_current(tab, path, fmt, dpi=72)
                assert tr('Vorhandene Dateien überschreiben?') in question.call_args.args[2]
            assert os.path.islink(target)
        finally:
            _close_unsaved(viewer)
            viewer.close()
            viewer.deleteLater()
            _app.processEvents()


def test_export_tool_shares_catalog_and_applies_format_settings():
    from tools.shell.window import MainWindow
    from tools.panels.export_file import ExportFilePanel

    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        window = MainWindow()
        try:
            window.viewer.open_file(source)
            tab = window.viewer.tabs.currentWidget()
            tab.model.order.reverse()
            tab.model.rotations[1] = 90
            panel = next(p for p in window._by_nav if isinstance(p, ExportFilePanel))
            window._switch(window._by_nav.index(panel))
            items = [panel.format.itemData(i) for i in range(panel.format.count())]
            modes = {f.key: i for i, f in enumerate(items) if f != 'pdfx'}
            assert tuple(f for f in items if f != 'pdfx') == export_formats()
            assert panel.dpi_controls.isHidden() and panel.quality_controls.isHidden()
            panel.format.setCurrentIndex(modes['tiff'])
            assert not panel.tiff_controls.isHidden() and panel.quality_controls.isHidden()
            panel.format.setCurrentIndex(modes['png'])
            assert not panel.png_controls.isHidden() and panel.tiff_controls.isHidden()
            panel.format.setCurrentIndex(modes['jpeg'])
            assert panel.png_controls.isHidden()
            assert not panel.dpi_controls.isHidden() and not panel.quality_controls.isHidden()
            panel.dpi.setValue(144)
            panel.quality.setValue(25)
            dest = os.path.join(folder, 'export')
            with patch('tools.viewer.panel.QFileDialog.getSaveFileName', return_value=(dest, '')), \
                 patch('tools.viewer.panel.QMessageBox.question', return_value=QMessageBox.StandardButton.Ok), \
                 patch('tools.viewer.panel.QInputDialog.getInt') as second_prompt:
                panel._run_action()
                assert _wait_for(lambda: tab._export_job.is_finished)
                assert not second_prompt.called
            with Image.open(dest + '_001.jpg') as image:
                assert image.size == (240, 180)
                assert image.quantization[0][0] == 32  # JPEG quality 25
            assert tab.pdf_path == source and tab.model.order == [1, 0]
            assert tab.model.rotations[1] == 90
        finally:
            while window.viewer.tabs.count():
                _close_unsaved(window.viewer)
            window.deleteLater()
            _app.processEvents()


def test_pdf_export_copy_preserves_page_boxes_and_source():
    fmt = next(f for f in export_formats() if f.key == 'pdf')
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        cropped = os.path.join(folder, 'cropped.pdf')
        writer = PdfWriter(clone_from=PdfReader(source))
        try:
            writer.pages[1].cropbox.upper_right = (50, 60)
            writer.write(cropped)
        finally:
            writer.close()
        original = Path(cropped).read_bytes()
        sources = ((cropped, 1, 90),)
        copy = os.path.join(folder, 'copy.pdf')
        export_document(sources, copy, fmt, null_progress())
        page = PdfReader(copy).pages[0]
        assert page.rotation == 90
        assert tuple(page.mediabox) == (0, 0, 90, 120)
        assert tuple(page.cropbox) == (0, 0, 50, 60)
        try:
            export_document(sources, cropped, fmt, null_progress())
        except ValueError:
            pass
        else:
            raise AssertionError('export replaced the open source')
        assert Path(cropped).read_bytes() == original


def test_multi_file_publish_failure_rolls_back_already_replaced_pages():
    fmt = next(f for f in export_formats() if f.key == 'png')
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        out = os.path.join(folder, 'out.png')
        targets = output_paths(out, fmt, 2)
        for i, path in enumerate(targets):
            Path(path).write_bytes(f'original-{i}'.encode())
        real_replace = os.replace
        def replace(src, dst):
            if dst == targets[1]:
                raise OSError('second page could not be replaced')
            return real_replace(src, dst)
        with patch('tools.export.os.replace', side_effect=replace):
            try:
                export_document(((source, 0, 0), (source, 1, 0)), out, fmt, null_progress(), dpi=72)
            except OSError:
                pass
            else:
                raise AssertionError('failed replacement was ignored')
        assert [Path(p).read_bytes() for p in targets] == [b'original-0', b'original-1']


def test_publisher_rejects_mismatched_or_duplicate_destinations_before_writing():
    from tools.export import _publish

    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        staged = [os.path.join(folder, 'staged1'), os.path.join(folder, 'staged2')]
        target = os.path.join(folder, 'output')
        for path in staged:
            Path(path).write_bytes(b'new')
        Path(target).write_bytes(b'original')
        for destinations in ([target], [target, os.path.join(folder, '.', 'output')]):
            try:
                _publish(staged, destinations, null_progress())
            except ValueError:
                pass
            else:
                raise AssertionError('invalid publication was accepted')
            assert Path(target).read_bytes() == b'original'
            assert all(Path(path).read_bytes() == b'new' for path in staged)


def test_failed_export_rollback_preserves_backups_and_restores_other_pages():
    fmt = next(f for f in export_formats() if f.key == 'png')
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        out = os.path.join(folder, 'out.png')
        targets = output_paths(out, fmt, 3)
        for i, path in enumerate(targets):
            Path(path).write_bytes(f'original-{i}'.encode())
        real_replace = os.replace

        def replace(src, dst):
            if dst == targets[2]:
                raise OSError('third page could not be published')
            if dst == targets[1] and '.trimwerk-export-backup-' in str(src):
                raise OSError('second page could not be restored')
            return real_replace(src, dst)

        with patch('tools.export.os.replace', side_effect=replace):
            try:
                export_document(((source, 0, 0), (source, 1, 0), (source, 0, 0)),
                                out, fmt, null_progress(), dpi=72)
            except RuntimeError as exc:
                message = str(exc)
            else:
                raise AssertionError('failed rollback was ignored')
        assert Path(targets[0]).read_bytes() == b'original-0'
        assert Path(targets[2]).read_bytes() == b'original-2'
        backup_dirs = list(Path(folder).glob('.trimwerk-export-backup-*'))
        assert len(backup_dirs) == 1
        backup = backup_dirs[0] / ('00001-' + os.path.basename(targets[1]))
        assert backup.read_bytes() == b'original-1'
        assert str(backup) in message and targets[1] in message


def test_cancelling_during_multi_file_publish_restores_existing_pages():
    fmt = next(f for f in export_formats() if f.key == 'png')
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        out = os.path.join(folder, 'out.png')
        targets = output_paths(out, fmt, 2)
        for i, path in enumerate(targets):
            Path(path).write_bytes(f'original-{i}'.encode())
        report = null_progress()
        real_replace = os.replace

        def replace(src, dst):
            result = real_replace(src, dst)
            if dst == targets[0] and '.trimwerk-export-backup-' not in str(src):
                report._job.cancelled = True
            return result

        with patch('tools.export.os.replace', side_effect=replace):
            try:
                export_document(((source, 0, 0), (source, 1, 0)), out,
                                fmt, report, dpi=72)
            except Cancelled:
                pass
            else:
                raise AssertionError('cancelled publication completed')
        assert [Path(path).read_bytes() for path in targets] == [b'original-0', b'original-1']
        assert not list(Path(folder).glob('.trimwerk-export-backup-*'))


def test_snapshot_preserves_crop_box_and_form_values():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = os.path.join(folder, 'form.pdf')
        c = canvas.Canvas(source, pagesize=(200, 150))
        c.acroForm.textfield(name='name', value='Filled value', x=20, y=40, width=100, height=30)
        c.showPage(); c.save()
        reader = PdfReader(source)
        cropped = os.path.join(folder, 'cropped.pdf')
        writer = PdfWriter(clone_from=reader)
        writer.pages[0].cropbox.lower_left = (10, 20)
        writer.pages[0].cropbox.upper_right = (180, 140)
        writer.write(cropped)
        writer.close()
        out = os.path.join(folder, 'view.pdf')
        _snapshot(((cropped, 0, 90),), out, null_progress())
        result = PdfReader(out)
        assert result.get_fields()['name']['/V'] == 'Filled value'
        assert tuple(result.pages[0].mediabox) == (10, 20, 180, 140)
        assert result.pages[0].rotation == 90


def test_office_success_exit_without_output_is_still_a_failure():
    from subprocess import CompletedProcess
    fmt = next(f for f in export_formats() if f.key == 'docx')
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        out = os.path.join(folder, 'out.docx')
        Path(out).write_bytes(b'original')
        report = null_progress()
        with patch('tools.export._program', return_value='/usr/bin/soffice'), \
             patch.object(report, 'run', return_value=CompletedProcess([], 0, b'', b'')):
            try:
                export_document(((source, 0, 0),), out, fmt, report)
            except RuntimeError:
                pass
            else:
                raise AssertionError('LibreOffice zero exit without output was accepted')
        assert Path(out).read_bytes() == b'original'


def _mixed_pages(folder):
    """Text, text with a red frame, and a page that is meant to be blank."""
    path = os.path.join(folder, 'mixed.pdf')
    c = canvas.Canvas(path, pagesize=(420, 300))
    c.setFont('Helvetica', 12); c.drawString(50, 250, 'only text'); c.showPage()
    c.setFont('Helvetica', 12); c.drawString(50, 250, 'and a frame')
    c.setStrokeColorRGB(1, 0, 0); c.rect(60, 60, 150, 75); c.showPage()
    c.showPage()
    c.save()
    return path


def _undescribed_fonts(html):
    described = set(re.findall(r'\.(\w+)\{font-size', html))
    used = set(re.findall(r' class="(\w+)"', html))
    assert used
    return used - described


def test_every_page_of_an_html_export_keeps_its_font():
    """pdftohtml describes a font once, and names it differently on each page."""
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source, out = _mixed_pages(folder), os.path.join(folder, 'out.html')
        fmt = next(f for f in export_formats() if f.key == 'html')
        export_document(((source, 0, 0), (source, 1, 0)), out, fmt, null_progress())
        html = Path(out).read_text(encoding='utf-8')
        assert 'only text' in html and 'and a frame' in html
        assert not _undescribed_fonts(html), _undescribed_fonts(html)


def test_rtf_has_no_blank_page_for_every_page_of_text():
    """Each page came with a picture of everything but its text. Writer put it
    on a page of its own, so a letter began with an empty one."""
    from subprocess import CompletedProcess
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _mixed_pages(folder)
        report = null_progress()
        real_run, given = report.run, []

        def run(command, **kwargs):
            if '--outdir' not in command:
                return real_run(command, **kwargs)
            given.append(Path(command[-1]).read_text(encoding='utf-8'))
            Path(command[command.index('--outdir') + 1], 'document.rtf').write_bytes(b'rtf')
            return CompletedProcess(command, 0, b'', b'')

        real_program = export._program
        with patch.object(report, 'run', side_effect=run), \
             patch('tools.export._program', side_effect=lambda name:
                   name if name == 'soffice' else real_program(name)):
            fmt = next(f for f in export_formats() if f.key == 'rtf')
            export_document([(source, i, 0) for i in range(3)],
                            os.path.join(folder, 'out.rtf'), fmt, report)
        html, = given
        pages = html.split('page-break-before:always')
        assert len(pages) == 3, len(pages)
        assert 'only text' in pages[0] and 'and a frame' in pages[1]
        # The frame alone, not a picture as large as the page.
        (width, height), = re.findall(r'<img width="(\d+)" height="(\d+)"', html)
        assert '<img' in pages[1] and abs(int(width) - 201) < 4 and abs(int(height) - 101) < 4
        size = re.search(r'@page \{ size: ([\d.]+)pt ([\d.]+)pt', html).groups()
        assert abs(float(size[0]) - 420) < 1 and abs(float(size[1]) - 300) < 1, size
        assert re.search(r'\{font-size:16px', html), '12 points are 16 pixels'
        assert html.count('<style') == 1 and '<div' not in html and 'bgcolor' not in html
        assert not _undescribed_fonts(html)


def test_poppler_is_told_file_names_without_a_path():
    """On Windows it cannot write below a folder with an umlaut in its name."""
    with tempfile.TemporaryDirectory(dir=_TMP, prefix='Jörg Müller ') as folder:
        source = _fixture(folder)
        report = null_progress()
        real_run, seen = report.run, []

        def run(command, **kwargs):
            seen.append([Path(command[0]).stem, *command[1:]])
            return real_run(command, **kwargs)

        with patch.object(report, 'run', side_effect=run):
            for key in ('png', 'svg', 'eps', 'ps', 'txt', 'html', 'xml', 'epub'):
                fmt = next(f for f in export_formats() if f.key == key)
                out = os.path.join(folder, 'Größe.' + fmt.extensions[0])
                export_document(((source, 0, 0),), out, fmt, report, dpi=72)
                assert os.path.getsize(out)
        assert {command[0] for command in seen} >= {
            'pdftoppm', 'pdftocairo', 'pdftotext', 'pdftohtml'}, seen
        told = [argument for command in seen for argument in command[1:]]
        assert not any(os.path.dirname(argument) for argument in told), told


def test_replacing_an_export_on_filesystems_without_hardlinks():
    fmt = next(f for f in export_formats() if f.key == 'txt')
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        out = os.path.join(folder, 'out.txt')
        Path(out).write_text('old output')
        with patch('tools.export.os.link', side_effect=OSError('hardlinks unavailable')):
            export_document(((source, 1, 0),), out, fmt, null_progress())
        assert 'PAGE 2' in Path(out).read_text()


def test_epub_contains_all_pages_with_fixed_geometry_and_valid_references():
    fmt = next(f for f in export_formats() if f.key == 'epub')
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        out = os.path.join(folder, 'book.epub')
        export_document(((source, 1, 90), (source, 0, 0)), out, fmt, null_progress())
        with zipfile.ZipFile(out) as book:
            first = book.infolist()[0]
            assert first.filename == 'mimetype' and first.compress_type == zipfile.ZIP_STORED
            assert book.read('mimetype') == b'application/epub+zip'
            root = ElementTree.fromstring(book.read('OEBPS/content.opf'))
            ns = {'opf': 'http://www.idpf.org/2007/opf', 'x': 'http://www.w3.org/1999/xhtml'}
            items = {item.attrib['id']: item for item in root.findall('opf:manifest/opf:item', ns)}
            for item in items.values():
                assert 'OEBPS/' + item.attrib['href'] in book.namelist()
            spine = root.findall('opf:spine/opf:itemref', ns)
            assert [item.attrib['idref'] for item in spine] == ['p1', 'p2']
            assert items['p1'].attrib['properties'] == 'svg'
            for i, dimensions in ((1, (120, 90)), (2, (90, 120))):
                page = ElementTree.fromstring(book.read(f'OEBPS/page-{i}.xhtml'))
                viewport = page.find('x:head/x:meta', ns).attrib['content']
                assert viewport == f'width={dimensions[0]}, height={dimensions[1]}'
                svg = ElementTree.fromstring(book.read(f'OEBPS/page-{i}.svg'))
                assert svg.attrib['width'] == f'{dimensions[0]}pt'
                assert svg.attrib['height'] == f'{dimensions[1]}pt'


def test_epub_closes_source_reader_on_conversion_failure():
    from tools.export import _epub

    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        reader = PdfReader(source)
        with patch('tools.export.PdfReader', return_value=reader), \
             patch('tools.export._program', return_value='pdftocairo'), \
             patch('tools.export._run', side_effect=RuntimeError('conversion failed')):
            try:
                _epub(source, os.path.join(folder, 'book.epub'), folder, null_progress())
            except RuntimeError:
                pass
            else:
                raise AssertionError('conversion failure was swallowed')
        assert reader.stream.closed


def test_failed_pdf_save_as_does_not_delete_existing_destination():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        viewer, single = _open_single_view(source)
        tab = viewer.tabs.currentWidget()
        destination = os.path.join(folder, 'existing.pdf')
        Path(destination).write_bytes(b'existing document')
        try:
            with patch('tools.viewer.panel.QFileDialog.getSaveFileName', return_value=(destination, '')), \
                 patch.object(tab, 'save_to', side_effect=OSError('disk full')):
                with patch('tools.viewer.panel.ask', return_value='') as warning:
                    viewer._save_as_current()
                warning.assert_called_once()
            assert Path(destination).read_bytes() == b'existing document'
            assert tab.pdf_path == source
        finally:
            _close_unsaved(viewer)
            viewer.close()
            viewer.deleteLater()
            _app.processEvents()


def test_the_epub_viewport_describes_the_svg_next_to_it():
    """The viewport meta and the SVG beside it have to agree.

    The SVG is written by pdftocairo from the page as it is displayed, and
    the viewport is the size of the window the SVG is shown in. A viewport
    measured any other way — the raw CropBox, a turn that sits on a /Pages
    node — describes a picture that is not the one in the file."""
    fmt = next(f for f in export_formats() if f.key == 'epub')
    ns = {'x': 'http://www.w3.org/1999/xhtml'}
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        # A sheet with a trim box inside it, turned a quarter.
        source = os.path.join(folder, 'trimmed.pdf')
        c = canvas.Canvas(source, pagesize=(200, 300))
        c.setFont("Helvetica", 20); c.drawString(30, 40, "TRIM"); c.showPage(); c.save()
        writer = PdfWriter(clone_from=PdfReader(source))
        writer.pages[0].cropbox.lower_left = (20, 30)
        writer.pages[0].cropbox.upper_right = (180, 270)
        trimmed = os.path.join(folder, 'trimmed_cropped.pdf')
        writer.write(trimmed); writer.close()

        out = os.path.join(folder, 'book.epub')
        export_document(((trimmed, 0, 90),), out, fmt, null_progress())
        with zipfile.ZipFile(out) as book:
            page = ElementTree.fromstring(book.read('OEBPS/page-1.xhtml'))
            viewport = page.find('x:head/x:meta', ns).attrib['content']
            svg = ElementTree.fromstring(book.read('OEBPS/page-1.svg'))

        def _number(text):
            return float(text.replace('pt', ''))

        shown = dict(part.split('=') for part in viewport.split(', '))
        # The trimmed page is 160x240, turned a quarter it is 240x160.
        assert _number(shown['width']) == 240, viewport
        assert _number(shown['height']) == 160, viewport
        assert _number(svg.attrib['width']) == _number(shown['width']), \
            "the viewport does not describe the SVG beside it"
        assert _number(svg.attrib['height']) == _number(shown['height']), \
            "the viewport does not describe the SVG beside it"


def test_epub_user_unit_viewport_and_svg_match_physical_points():
    if not shutil.which('pdftocairo'):
        return 'skipped: pdftocairo not installed'
    import pikepdf

    fmt = next(f for f in export_formats() if f.key == 'epub')
    ns = {'x': 'http://www.w3.org/1999/xhtml'}
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        raw = os.path.join(folder, 'uu_raw.pdf')
        source = os.path.join(folder, 'uu_source.pdf')
        c = canvas.Canvas(raw, pagesize=(200, 300))
        for i in range(2):
            c.drawString(30, 150, f'UU page {i + 1}'); c.showPage()
        c.save()
        with pikepdf.open(raw) as pdf:
            p0, p1 = pdf.pages[0], pdf.pages[1]
            p0.obj['/UserUnit'] = 2.5
            p0.obj['/CropBox'] = [20, 30, 180, 280]     # raw visible 160 x 250
            p1.obj['/UserUnit'] = 0.5
            p1.obj['/Rotate'] = 90                      # raw visible 300 x 200
        pdf.save(source)

        out = os.path.join(folder, 'book_uu.epub')
        export_document(((source, 0, 0), (source, 1, 0)), out, fmt, null_progress())
        with zipfile.ZipFile(out) as book:
            for i, (exp_w, exp_h) in ((1, (400.0, 625.0)), (2, (150.0, 100.0))):
                xhtml = ElementTree.fromstring(book.read(f'OEBPS/page-{i}.xhtml'))
                content = xhtml.find('x:head/x:meta', ns).attrib['content']
                shown = dict(part.split('=') for part in content.split(', '))
                vw, vh = float(shown['width']), float(shown['height'])

                svg = ElementTree.fromstring(book.read(f'OEBPS/page-{i}.svg'))
                sw = float(svg.attrib['width'].replace('pt', ''))
                sh = float(svg.attrib['height'].replace('pt', ''))

                assert vw == sw and vh == sh, (vw, vh, sw, sh)
                assert abs(vw - exp_w) < 1e-6 and abs(vh - exp_h) < 1e-6, (i, vw, vh)


def test_vector_export_rejects_skipped_drawing_even_when_converter_succeeds():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = os.path.join(folder, 'drawing.pdf')
        c = canvas.Canvas(source, pagesize=(4000, 100))
        c.setFillColorRGB(1, 0, 0)
        c.rect(3900, 10, 80, 80, fill=1, stroke=0)
        c.showPage()
        c.save()
        fmt = next(f for f in export_formats() if f.key == 'tiff')
        for codec in ('raw', 'tiff_deflate', 'tiff_lzw'):
            out = os.path.join(folder, codec + '.tiff')
            export_document(((source, 0, 0),), out, fmt, null_progress(), dpi=72,
                            compression=codec)
            with Image.open(out) as page:
                assert page.getpixel((3940, 50)) == (255, 0, 0)

        c = canvas.Canvas(source, pagesize=(4000, 100))
        c.addLiteral('/MissingArtwork Do')
        c.save()
        for key in ('tiff', 'png', 'svg', 'epub'):
            fmt = next(f for f in export_formats() if f.key == key)
            out = os.path.join(folder, 'drawing.' + key)
            target = Path(output_paths(out, fmt, 1)[0])
            target.write_bytes(b'old')
            try:
                export_document(((source, 0, 0),), out, fmt, null_progress(), dpi=72)
            except RuntimeError as error:
                assert 'MissingArtwork' in str(error), error
            else:
                raise AssertionError(key)
            assert target.read_bytes() == b'old'


def test_tiff_rejects_a_valid_file_with_missing_artwork():
    with tempfile.TemporaryDirectory(dir=_TMP) as folder:
        source = _fixture(folder)
        out = Path(folder, 'print.tiff')
        out.write_bytes(b'old')
        fmt = next(f for f in export_formats() if f.key == 'tiff')
        save = Image.Image.save

        def omit_artwork(image, path, *args, **kwargs):
            if args == ('TIFF',):
                image.paste('white', (0, 0, 40, 40))
            return save(image, path, *args, **kwargs)

        with patch.object(Image.Image, 'save', omit_artwork):
            try:
                export_document(((source, 0, 0),), str(out), fmt, null_progress(), dpi=72)
            except RuntimeError:
                pass
            else:
                raise AssertionError('published changed pixels')
        assert out.read_bytes() == b'old'
