"""Document export formats and workers, independent of viewer widgets.

Only real PDF conversion paths belong here. An Office input extension does not
imply a PDF exporter: Calc, for example, cannot reconstruct a PDF's tables.
LibreOffice's explicit Writer/Impress/Draw PDF importers choose the right model.
"""
import base64
import contextlib
import hashlib
import io
import os
import re
import shutil
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from html import escape
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageChops
from pypdf import PdfReader, PdfWriter

from tools.i18n import tr
from tools.jobs import RecoveryError
from tools.pagebox import _visible_box, visible_size_in_points, write_view_pages
from tools.publish import replace_file
from tools.system import WINDOWS


@dataclass(frozen=True)
class ExportFormat:
    key: str
    label: str
    extensions: tuple
    backend: str = ''
    per_page: bool = False
    input_filter: str = ''
    output_filter: str = ''
    image_mode: str = 'RGB'

    def dialog_filter(self):
        return f'{tr(self.label)} ({" ".join("*." + e for e in self.extensions)})'

    @property
    def has_quality(self):
        return self.key in ('jpeg', 'webp', 'avif')


FORMATS = (
    ExportFormat('pdf', 'PDF', ('pdf',)),
    ExportFormat('png', 'PNG', ('png',), 'image', True, output_filter='PNG'),
    ExportFormat('jpeg', 'JPEG', ('jpg', 'jpeg'), 'image', True, output_filter='JPEG'),
    ExportFormat('tiff', 'TIFF (mehrseitig)', ('tiff', 'tif'), 'image', output_filter='TIFF'),
    ExportFormat('webp', 'WebP', ('webp',), 'image', True, output_filter='WEBP'),
    ExportFormat('bmp', 'BMP', ('bmp',), 'image', True, output_filter='BMP'),
    ExportFormat('gif', 'GIF', ('gif',), 'image', True, output_filter='GIF'),
    ExportFormat('jp2', 'JPEG 2000', ('jp2', 'j2k'), 'image', True, output_filter='JPEG2000'),
    ExportFormat('avif', 'AVIF', ('avif',), 'image', True, output_filter='AVIF'),
    ExportFormat('qoi', 'QOI', ('qoi',), 'image', True, output_filter='QOI'),
    ExportFormat('ppm', 'PPM', ('ppm',), 'image', True, output_filter='PPM'),
    ExportFormat('pgm', 'PGM (Graustufen)', ('pgm',), 'image', True, output_filter='PPM', image_mode='L'),
    ExportFormat('pbm', 'PBM (Schwarzweiß)', ('pbm',), 'image', True, output_filter='PPM', image_mode='1'),
    ExportFormat('tga', 'TGA', ('tga',), 'image', True, output_filter='TGA'),
    ExportFormat('pcx', 'PCX', ('pcx',), 'image', True, output_filter='PCX'),
    ExportFormat('svg', 'SVG', ('svg',), 'cairo', True),
    ExportFormat('eps', 'EPS', ('eps',), 'cairo', True),
    ExportFormat('ps', 'PostScript', ('ps',), 'cairo'),
    ExportFormat('txt', 'Text (UTF-8)', ('txt',), 'text'),
    ExportFormat('html', 'HTML', ('html', 'htm'), 'html'),
    ExportFormat('xml', 'XML (Text und Positionen)', ('xml',), 'xml'),
    ExportFormat('odt', 'OpenDocument Text', ('odt',), 'office', input_filter='writer_pdf_import', output_filter='writer8'),
    ExportFormat('docx', 'Word DOCX', ('docx',), 'office', input_filter='writer_pdf_import', output_filter='Office Open XML Text'),
    ExportFormat('doc', 'Word DOC', ('doc',), 'office', input_filter='writer_pdf_import', output_filter='MS Word 97'),
    ExportFormat('rtf', 'Rich Text (Textfluss)', ('rtf',), 'office', input_filter='writer_pdf_import', output_filter='Rich Text Format'),
    ExportFormat('fodt', 'OpenDocument Text (XML)', ('fodt',), 'office', input_filter='writer_pdf_import', output_filter='OpenDocument Text Flat XML'),
    ExportFormat('ott', 'OpenDocument Textvorlage', ('ott',), 'office', input_filter='writer_pdf_import', output_filter='writer8_template'),
    ExportFormat('epub', 'EPUB (festes Layout)', ('epub',), 'epub'),
    ExportFormat('odp', 'OpenDocument Präsentation', ('odp',), 'office', input_filter='impress_pdf_import', output_filter='impress8'),
    ExportFormat('pptx', 'PowerPoint PPTX', ('pptx',), 'office', input_filter='impress_pdf_import', output_filter='Impress MS PowerPoint 2007 XML'),
    ExportFormat('ppt', 'PowerPoint PPT', ('ppt',), 'office', input_filter='impress_pdf_import', output_filter='MS PowerPoint 97'),
    ExportFormat('fodp', 'OpenDocument Präsentation (XML)', ('fodp',), 'office', input_filter='impress_pdf_import', output_filter='OpenDocument Presentation Flat XML'),
    ExportFormat('otp', 'OpenDocument Präsentationsvorlage', ('otp',), 'office', input_filter='impress_pdf_import', output_filter='impress8_template'),
    ExportFormat('odg', 'OpenDocument Zeichnung', ('odg',), 'office', input_filter='draw_pdf_import', output_filter='draw8'),
    ExportFormat('fodg', 'OpenDocument Zeichnung (XML)', ('fodg',), 'office', input_filter='draw_pdf_import', output_filter='OpenDocument Drawing Flat XML'),
    ExportFormat('otg', 'OpenDocument Zeichnungsvorlage', ('otg',), 'office', input_filter='draw_pdf_import', output_filter='draw8_template'),
)


def export_formats():
    # Pillow builds differ (notably AVIF). Do not advertise an encoder which
    # this installation cannot use. External dependencies get a named error.
    Image.init()
    return tuple(f for f in FORMATS if f.backend != 'image' or f.output_filter in Image.SAVE)


def resolve_export(path, selected_filter=''):
    """Use a typed extension first; repair a stale .pdf suffix after changing
    the format dropdown. Never write image/Office bytes into a .pdf filename."""
    formats = export_formats()
    selected = next((f for f in formats if f.dialog_filter() == selected_filter), None)
    suffix = Path(path).suffix.lower().lstrip('.')
    typed = next((f for f in formats if suffix in f.extensions), None)
    if selected is not None and typed is not None and typed.key == 'pdf' and selected.key != 'pdf':
        path = str(Path(path).with_suffix('.' + selected.extensions[0]))
        return path, selected
    if typed is not None:
        return path, typed
    if suffix:
        raise ValueError(tr('Nicht unterstütztes Ausgabeformat: {p0}').format(p0=suffix))
    selected = selected or formats[0]
    return path + '.' + selected.extensions[0], selected


def output_paths(path, fmt, count):
    if fmt.per_page and count > 1:
        base, ext = os.path.splitext(path)
        digits = max(3, len(str(count)))
        return [f'{base}_{i:0{digits}d}{ext}' for i in range(1, count + 1)]
    return [path]


def _program(name):
    path = shutil.which(name)
    if name == 'soffice':
        path = path or shutil.which('libreoffice')
    if not path:
        raise RuntimeError(tr('Benötigtes Programm nicht gefunden: {p0}').format(p0=name))
    return path


def _run(report, command, timeout=300, **options):
    result = report.run(command, timeout=timeout, **options)
    # Poppler can skip a drawing operation yet return success and a valid
    # file. Syntax warnings alone are common even on intact shop documents.
    detail = result.stderr or ''
    if isinstance(detail, bytes):
        detail = detail.decode('utf-8', errors='replace')
    errors = [line for line in detail.splitlines()
              if re.match(r'^(?:Syntax|Internal|I/O|Config|Command Line) Error\b|^(?:Error|Unimplemented Feature):', line)]
    if result.returncode or errors:
        raise RuntimeError(tr('Konvertierung fehlgeschlagen:\n{p0}').format(
            p0=(errors[0] if errors else detail)[-1000:]))
    report.check()


def _poppler(report, command, *files):
    """Run a Poppler program in the folder of `files`, told their names only.

    On Windows pdftocairo and pdftohtml cannot write to a path with an umlaut,
    such as C:\\Users\\Müller. The names are Trimwerk's own and have none.
    """
    folder, = {os.path.dirname(file) for file in files}
    _run(report, [*command, *map(os.path.basename, files)], cwd=folder)


def _html(src, target, report, *options):
    """One HTML file with its pictures inside."""
    command = [_program('pdftohtml'), '-s', '-noframes', '-enc', 'UTF-8', *options]
    if WINDOWS:
        _poppler(report, command, src, target)
    else:
        _poppler(report, [*command, '-dataurls'], src, target)
    text = Path(target).read_text(encoding='utf-8', errors='replace')
    if WINDOWS:
        # The Poppler for Windows is built without -dataurls. It puts the pictures
        # beside the page, and they are moved into it here.
        for picture in list(Path(target).parent.iterdir()):
            kind = {'.png': 'png', '.jpg': 'jpeg'}.get(picture.suffix.lower())
            if kind:
                data = base64.b64encode(picture.read_bytes()).decode('ascii')
                text = text.replace(f'"{picture.name}"', f'"data:image/{kind};base64,{data}"')
                picture.unlink()
    # A font is described on the first page that uses it, as .ft10, and page 2
    # calls the same one ft20, which nobody describes: from there on the text lost
    # its font and size. One name for the whole document instead.
    pages = re.split(r'(?=<!-- Page \d+ -->)', text)
    for number in range(1, len(pages)):
        shown = re.match(r'<!-- Page (\d+)', pages[number])[1]
        pages[number] = re.sub(rf'( class="|\t\.)ft{shown}(\d+)(?="|{{font-size:)',
                               r'\1font\2', pages[number])
    Path(target).write_text(''.join(pages), encoding='utf-8')


def _for_writer(path):
    """Turn pdftohtml's page, made for a browser, into one Writer can use.

    pdftohtml puts everything but the text into a picture as large as the page
    and lays the text over it. Writer cannot do that: each picture took a page
    of its own, a blank one wherever a page is only text. So the picture is cut
    to what is on it, or left out. Writer also has to be told the size of the
    paper, which it only takes from the first style sheet, and where a page ends.
    """
    head, *pages = re.split(r'(?=<!-- Page \d+ -->)', path.read_text(encoding='utf-8'))
    size = re.search(r'<div id="page\d+-div" style="[^"]*width:(\d+)px;height:(\d+)px', pages[0])
    width, height = map(int, size.groups())
    margin = 48                 # px, half an inch
    room = width - 2 * margin, height - 2 * margin
    styles = [f'@page {{ size: {width * .75:g}pt {height * .75:g}pt; margin: {margin * .75:g}pt }}']

    def take_style(match):
        styles.append(match[1])
        return ''

    def cut_picture(match):
        with Image.open(io.BytesIO(base64.b64decode(match[1]))) as raw:
            picture = raw.convert('RGB')
        box = ImageChops.invert(picture).getbbox()
        if box is None:
            return ''
        picture = picture.crop(box)
        scale = min(1, room[0] / picture.width, room[1] / picture.height)
        data = io.BytesIO()
        picture.save(data, 'PNG')
        return (f'<p style=""><img width="{picture.width * scale:.0f}" '
                f'height="{picture.height * scale:.0f}" src="data:image/png;base64,'
                f'{base64.b64encode(data.getvalue()).decode("ascii")}"/></p>')

    for number, page in enumerate(pages):
        page = re.sub(r'<style[^>]*>\s*<!--(.*?)-->\s*</style>', take_style, page, flags=re.S)
        page = re.sub(r'<img [^>]*src="data:image/png;base64,([^"]+)"[^>]*>', cut_picture, page)
        if '<p style="' not in page:
            page = page.replace('</div>', '<p style=""><br/></p>', 1)
        # With a box around the page Writer ignores the size of the paper.
        page = re.sub(r'</?div[^>]*>', '', page)
        if number:
            page = page.replace('<p style="', '<p style="page-break-before:always;', 1)
        pages[number] = page
    head = re.sub(r'<style.*?</style>', '', head, flags=re.S)     # only turns pictures over
    head = re.sub(r'<body[^>]*>', '<body>', head)       # the browser's grey desk
    style = '<style type="text/css">\n' + '\n'.join(styles) + '\n</style>\n</head>'
    path.write_text(head.replace('</head>', style, 1) + ''.join(pages), encoding='utf-8')


def _snapshot(sources, path, report, *, crop_to_visible=True, document=None):
    """Write independent view pages and retain the document's form."""
    writer = PdfWriter()
    try:
        pages = write_view_pages(
            writer,
            [(source, index) for source, index, _ in sources],
            [rotation for _, _, rotation in sources],
            check=report.check, require_all=False, document=document)
        # The shared page writer can skip stale indices. An export must not
        # silently publish a shorter document when a source changed meanwhile.
        if len(pages) != len(sources):
            raise RuntimeError(tr(
                'Seitenzahl stimmt nicht: {p0} statt {p1} — die Datei wurde '
                'nicht gespeichert.').format(p0=len(pages), p1=len(sources)))
        if crop_to_visible:
            from pypdf.generic import RectangleObject
            for page in pages:
                # CropBox can extend beyond MediaBox; only their intersection
                # was visible in the viewer and should reach the converter.
                page.mediabox = RectangleObject(_visible_box(page))
        writer.write(path)
    finally:
        writer.close()


def _pixel_digest(image, report):
    # A poster can fill memory on its own. Compare strips without allocating
    # another page-sized byte string or retaining all frames.
    digest = hashlib.sha256()
    rows = max(1, 1024 * 1024 // image.width)
    for top in range(0, image.height, rows):
        report.check()
        with image.crop((0, top, image.width, min(top + rows, image.height))) as strip:
            digest.update(strip.tobytes())
    return image.size, image.mode, digest.digest()


def _images(src, targets, fmt, dpi, stage, report, count, quality, compression):
    program = _program('pdftoppm')
    expected = []

    def frames():
        for i in range(count):
            report.check()
            report(tr('Seite {i} / {total}…').format(i=i + 1, total=count))
            # A converter can exit successfully without creating a file. A
            # unique prefix prevents a previous page's PNG being reused.
            prefix = os.path.join(stage, f'render-{i}')
            _poppler(report, [program, '-f', str(i + 1), '-l', str(i + 1),
                              '-singlefile', '-cropbox', '-r', str(dpi), '-png'], src, prefix)
            try:
                with Image.open(prefix + '.png') as raw:
                    if fmt.key == 'tiff' and raw.mode == fmt.image_mode:
                        expected.append(_pixel_digest(raw, report))
                        yield raw
                        continue
                    with raw.convert(fmt.image_mode) as image:
                        if fmt.key == 'tiff':
                            expected.append(_pixel_digest(image, report))
                        yield image
            finally:
                with contextlib.suppress(OSError):
                    os.unlink(prefix + '.png')

    images = frames()
    try:
        if fmt.key == 'tiff':
            first = next(images)
            first.save(targets[0], 'TIFF', save_all=True, append_images=images,
                       compression=compression or 'tiff_deflate', dpi=(dpi, dpi))
            first.close()
            with Image.open(targets[0]) as saved:
                if len(expected) != count or saved.n_frames != count:
                    raise RuntimeError(tr('Konvertierung fehlgeschlagen:\n{p0}').format(p0=fmt.label))
                for index, original in enumerate(expected):
                    report.check()
                    saved.seek(index)
                    if _pixel_digest(saved, report) != original:
                        raise RuntimeError(tr('Konvertierung fehlgeschlagen:\n{p0}').format(p0=fmt.label))
        else:
            for image, target in zip(images, targets):
                kwargs = {'dpi': (dpi, dpi)}
                if fmt.has_quality:
                    kwargs['quality'] = quality
                if fmt.key == 'png' and compression is not None:
                    kwargs['compress_level'] = compression
                image.save(target, fmt.output_filter, **kwargs)
    finally:
        images.close()


def _svg_points(path, target_physical=None):
    """Set root width/height to `<n>pt` and return (width, height) as floats.

    `target_physical` overrides the root size with physical points while the
    SVG's `viewBox` stays untouched, scaling the drawing to that physical box
    (needed for `/UserUnit` pages because poppler's pdftocairo `-svg` ignores
    `/UserUnit` and labels raw user units `pt`).
    """
    tree = ElementTree.parse(path)
    root = tree.getroot()
    parsed = {}
    for attribute in ("width", "height"):
        value = root.get(attribute)
        try:
            text = str(value).strip()
            if text.endswith("pt"):
                text = text[:-2].strip()
            parsed[attribute] = float(text)
        except (TypeError, ValueError):
            return None
    w, h = target_physical if target_physical is not None else (
        parsed["width"], parsed["height"])
    root.set("width", f"{w:g}pt")
    root.set("height", f"{h:g}pt")
    ElementTree.register_namespace("", "http://www.w3.org/2000/svg")
    ElementTree.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    tree.write(path, encoding="utf-8", xml_declaration=True)
    return w, h


def _convert(src, targets, fmt, dpi, stage, report, count, quality, compression):
    if fmt.backend == 'image':
        _images(src, targets, fmt, dpi, stage, report, count, quality, compression)
    elif fmt.backend == 'cairo':
        program = _program('pdftocairo')
        for i, target in enumerate(targets):
            command = [program, '-' + fmt.key]
            if fmt.key in ('ps', 'svg'):
                command += ['-origpagesizes']
            if fmt.per_page:
                command += ['-f', str(i + 1), '-l', str(i + 1)]
            _poppler(report, command, src, target)
            if fmt.key == 'svg':
                _svg_points(target)
    elif fmt.backend == 'text':
        _poppler(report, [_program('pdftotext'), '-layout', '-enc', 'UTF-8'], src, targets[0])
    elif fmt.backend in ('html', 'xml'):
        if fmt.backend == 'html':
            _html(src, targets[0], report)
        else:
            # Positioned text XML is a single file, not a half-export with
            # untracked image sidecars in the user's directory.
            _poppler(report, [_program('pdftohtml'), '-enc', 'UTF-8', '-xml', '-i'],
                     src, targets[0])
    elif fmt.backend == 'epub':
        _epub(src, targets[0], stage, report)
    elif fmt.backend == 'office':
        profile = Path(stage, 'lo-profile').as_uri()
        input_filter = fmt.input_filter
        office_source = src
        if fmt.key == 'rtf':
            # RTF cannot represent the transformed text boxes produced by the
            # PDF importer: a rotated page loses/clips its text on reopening.
            # Writer's HTML importer instead produces ordinary flowing text.
            office_source = os.path.join(stage, 'document.html')
            # One point is 4/3 of a pixel. At the usual zoom all text grew by an eighth.
            _html(src, office_source, report, '-zoom', '1.3333')
            _for_writer(Path(office_source))
            input_filter = 'HTML (StarWriter)'
        _run(report, [_program('soffice'), '-env:UserInstallation=' + profile,
                      '--headless', '--infilter=' + input_filter,
                      '--convert-to', fmt.extensions[0] + ':' + fmt.output_filter,
                      '--outdir', stage, office_source], timeout=600)
        generated = os.path.join(stage, 'document.' + fmt.extensions[0])
        if not os.path.isfile(generated):
            raise RuntimeError(tr('Konvertierung fehlgeschlagen:\n{p0}').format(p0=fmt.label))
        os.replace(generated, targets[0])
    else:
        raise ValueError(fmt.key)


def _epub(src, target, stage, report):
    # PDF-imported drawing objects are not supported by Writer's EPUB exporter.
    # EPUB 3 fixed layout is the faithful alternative: standalone Cairo SVGs
    # retain page geometry, vectors and embedded images without rasterising a
    # second time or pretending the PDF has a recoverable paragraph structure.
    program = _program('pdftocairo')
    manifest = []
    spine = []
    navigation = []
    # Close the reader on conversion errors and cancellation as well as on
    # success; repeated failed exports must not retain open PDF handles.
    with contextlib.closing(PdfReader(src)) as reader, zipfile.ZipFile(target, 'w') as book:
        book.writestr('mimetype', 'application/epub+zip', compress_type=zipfile.ZIP_STORED)
        book.writestr('META-INF/container.xml',
                      '<?xml version="1.0"?><container version="1.0" '
                      'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                      '<rootfiles><rootfile full-path="OEBPS/content.opf" '
                      'media-type="application/oebps-package+xml"/></rootfiles></container>')
        for i, page in enumerate(reader.pages, 1):
            report.check()
            report(tr('Seite {i} / {total}…').format(i=i, total=len(reader.pages)))
            svg = os.path.join(stage, f'page-{i}.svg')
            _poppler(report, [program, '-svg', '-origpagesizes', '-f', str(i), '-l', str(i)], src, svg)
            # Physical page size: visible box (CropBox clipped to MediaBox) with
            # the file's own /Rotate applied, times /UserUnit. Poppler SVG ignores
            # /UserUnit, so setting the SVG root to physical pt scales viewBox by
            # exactly /UserUnit; taking viewport from those exact SVG dimensions
            # keeps viewport and SVG identical by construction.
            physical = visible_size_in_points(page)
            sized = _svg_points(svg, physical)
            width, height = sized if sized is not None else physical
            label = escape(tr('Seite {p0}').format(p0=i))
            book.write(svg, f'OEBPS/page-{i}.svg', compress_type=zipfile.ZIP_DEFLATED)
            book.writestr(f'OEBPS/page-{i}.xhtml',
                          '<html xmlns="http://www.w3.org/1999/xhtml"><head>'
                          f'<title>{label}</title><meta name="viewport" content="width={width:g}, height={height:g}"/>'
                          '<style>html,body{margin:0;padding:0;}img{display:block;width:100%;height:100%;}</style>'
                          f'</head><body><img src="page-{i}.svg" alt="{label}"/></body></html>',
                          compress_type=zipfile.ZIP_DEFLATED)
            manifest += [f'<item id="p{i}" href="page-{i}.xhtml" media-type="application/xhtml+xml" properties="svg"/>',
                         f'<item id="s{i}" href="page-{i}.svg" media-type="image/svg+xml"/>']
            spine.append(f'<itemref idref="p{i}"/>')
            navigation.append(f'<li><a href="page-{i}.xhtml">{label}</a></li>')
        book.writestr('OEBPS/nav.xhtml',
                      '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
                      '<head><title>Trimwerk</title></head><body><nav epub:type="toc"><ol>'
                      + ''.join(navigation) + '</ol></nav></body></html>')
        modified = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        book.writestr('OEBPS/content.opf',
                      '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book-id">'
                      '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                      f'<dc:identifier id="book-id">urn:uuid:{uuid.uuid4()}</dc:identifier>'
                      '<dc:title>Trimwerk</dc:title><dc:language>und</dc:language>'
                      f'<meta property="dcterms:modified">{modified}</meta>'
                      '<meta property="rendition:layout">pre-paginated</meta>'
                      '<meta property="rendition:spread">none</meta></metadata><manifest>'
                      '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
                      + ''.join(manifest) + '</manifest><spine>' + ''.join(spine) + '</spine></package>')


def _publish(staged, destinations, report):
    # zip() silently truncates mismatched lists, and repeated destinations
    # would overwrite an earlier page while the export reported success.
    keys = [os.path.normcase(os.path.abspath(path)) for path in destinations]
    if len(staged) != len(destinations) or len(set(keys)) != len(keys):
        raise ValueError(tr('Die Exportziele sind unvollständig oder mehrfach angegeben.'))
    # Backups live outside the conversion staging directory: if rollback
    # itself fails, TemporaryDirectory must not delete the only old copy.
    backups = {}
    published = []
    backup_dir = None
    keep_backups = False
    try:
        for i, destination in enumerate(destinations):
            report.check()
            if os.path.lexists(destination):
                if backup_dir is None:
                    backup_dir = tempfile.mkdtemp(
                        prefix='.trimwerk-export-backup-',
                        dir=os.path.dirname(os.path.abspath(destination)))
                backup = os.path.join(backup_dir, f'{i:05d}-{os.path.basename(destination)}')
                try:
                    os.link(destination, backup, follow_symlinks=False)
                except OSError:
                    # USB sticks commonly use FAT/exFAT, which cannot link.
                    shutil.copy2(destination, backup, follow_symlinks=False)
                backups[destination] = backup
        for file, destination in zip(staged, destinations):
            report.check()
            replace_file(file, destination)
            published.append(destination)
        report.check()
    except Exception as failure:
        failures = []
        for destination in reversed(published):
            try:
                if destination in backups:
                    replace_file(backups[destination], destination)
                else:
                    os.unlink(destination)
            except OSError as exc:
                backup = backups.get(destination)
                keep_backups |= backup is not None
                failures.append(f'{destination}: {exc}' +
                                (f' ← {backup}' if backup else ''))
        if failures:
            message = tr(
                'Export fehlgeschlagen: {p0}\n'
                'Einige Dateien konnten nicht wiederhergestellt werden:\n{p1}'
            ).format(p0=failure, p1='\n'.join(failures))
            raise RecoveryError(message) from failure
        raise
    finally:
        if backup_dir is not None and not keep_backups:
            shutil.rmtree(backup_dir, ignore_errors=True)


def export_pdf_parts(parts, destinations, protected_sources, report, document=None):
    """Write page groups as one recoverable publication of numbered PDFs.

    `document` is PageModel.document_source() for the pages of all the parts in
    a row; each part keeps what concerns its own pages.
    """
    if not parts or len(parts) != len(destinations) or any(not part for part in parts):
        raise ValueError(tr('Keine PDF geladen.'))
    protected = {os.path.realpath(path) for path in protected_sources}
    if any(os.path.realpath(path) in protected for path in destinations):
        raise ValueError(tr('Wählen Sie für den Export einen anderen Dateinamen.'))
    with tempfile.TemporaryDirectory(prefix='.trimwerk-export-',
                                     dir=os.path.dirname(os.path.abspath(destinations[0]))) as stage:
        staged = []
        done = 0
        for index, part in enumerate(parts):
            report.check()
            writer = PdfWriter()
            try:
                write_view_pages(writer, [(path, page) for path, page, _ in part],
                                 [rotation for _, _, rotation in part], check=report.check,
                                 require_all=False, document=None if document is None else
                                 (document[0], document[1][done:done + len(part)]))
                done += len(part)
                if len(writer.pages) != len(part):
                    raise ValueError(tr('Eine oder mehrere Seiten konnten nicht gelesen werden.'))
                path = os.path.join(stage, f'{index:05d}.pdf')
                with open(path, 'wb') as stream:
                    writer.write(stream)
            finally:
                writer.close()
            staged.append(path)
        report.check()
        _publish(staged, destinations, report)
    return destinations


def export_document(sources, path, fmt, report, dpi=300, *, quality=95, compression=None,
                    document=None):
    """Stage everything before replacing any destination; failure/cancellation
    must leave existing files intact. Render one page at a time to bound memory.
    `sources` is captured on the GUI thread, so later page-manager edits cannot
    change a job already in flight. No viewer widgets are read from this worker.
    """
    if not sources:
        raise ValueError(tr('Keine PDF geladen.'))
    required = {'image': 'pdftoppm', 'cairo': 'pdftocairo', 'text': 'pdftotext',
                'html': 'pdftohtml', 'xml': 'pdftohtml', 'office': 'soffice', 'epub': 'pdftocairo'}
    if fmt.key != 'pdf':
        _program(required[fmt.backend])
    destinations = output_paths(path, fmt, len(sources))
    # Exporting a copy must not overwrite one of the files the live page model
    # still indexes. realpath also catches saving through a directory symlink.
    inputs = {os.path.realpath(source) for source, _, _ in sources}
    if any(os.path.realpath(destination) in inputs for destination in destinations):
        raise ValueError(tr('Wählen Sie für den Export einen anderen Dateinamen.'))
    with tempfile.TemporaryDirectory(prefix='.trimwerk-export-', dir=os.path.dirname(os.path.abspath(path))) as stage:
        src = os.path.join(stage, 'document.pdf')
        report.check()
        _snapshot(sources, src, report, crop_to_visible=fmt.key != 'pdf',
                  document=document)
        staged = [src]
        if fmt.key != 'pdf':
            staged = [os.path.join(stage, f'output-{i}.{fmt.extensions[0]}')
                      for i in range(len(destinations))]
            _convert(src, staged, fmt, dpi, stage, report, len(sources), quality, compression)
        for file in staged:
            if not os.path.isfile(file) or not os.path.getsize(file):
                raise RuntimeError(tr('Konvertierung fehlgeschlagen:\n{p0}').format(p0=fmt.label))
        report.check()
        _publish(staged, destinations, report)
    return destinations
