"""Page order and source identity must survive independent page edits."""
from tools.viewer.model import PageModel, _parse_positions, _positions_to_str


def test_reorder_copy_rotate_and_delete_keep_page_sources_independent():
    model = PageModel(4)
    model.foreign_src[1] = ('other.pdf', 7)
    model.selected = {1, 3}
    model.move_selection(0)
    assert model.order == [1, 3, 0, 2]

    copies = model.copy_selected()
    model.order.extend(copies)
    assert [model.page_source(uid, 'base.pdf') for uid in copies] == [
        ('other.pdf', 7), ('base.pdf', 3)]
    model.selected = {copies[0]}
    model.rotate_selected(90)
    assert model.get_rotation(copies[0]) == 90
    assert model.get_rotation(1) == 0
    model.delete_selected()
    assert model.order == [1, 3, 0, 2, copies[1]]
    assert copies[0] not in model.src and copies[0] not in model.foreign_src
    assert model.page_source(1, 'base.pdf') == ('other.pdf', 7)


def test_page_ranges_clamp_and_round_trip_visible_positions():
    positions = [0, 1, 3, 6, 7, 8]
    assert _parse_positions(_positions_to_str([p + 1 for p in positions]), 9) == set(positions)
    assert _parse_positions('0-2, 8-999999999, nonsense', 9) == {0, 1, 7, 8}


def test_hidden_layers_stay_hidden_when_pages_are_written():
    """A hidden cutting line must not appear because pages were rearranged."""
    import os
    import pikepdf
    import pymupdf
    from pypdf import PdfWriter
    from tests.support import _TMP
    from tools.pagebox import write_view_pages

    def source(name, state):
        pdf = pikepdf.new()
        pdf.add_blank_page(page_size=(100, 100))
        layers = [pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.OCG, Name=text))
                  for text in ("Shown", "Cutting line")]
        pdf.Root.OCProperties = pikepdf.Dictionary(
            OCGs=layers, D=pikepdf.Dictionary(OFF=[layers[1]]) if state == "OFF" else
            pikepdf.Dictionary(BaseState=pikepdf.Name.OFF, ON=[layers[0]]))
        page = pdf.pages[0]
        page.Resources = pikepdf.Dictionary(
            Properties=pikepdf.Dictionary(A=layers[0], B=layers[1]))
        page.Contents = pdf.make_stream(
            b"/OC /A BDC 0 g 10 10 20 20 re f EMC /OC /B BDC 0 g 60 60 20 20 re f EMC")
        path = os.path.join(_TMP, name)
        pdf.save(path)
        return path

    first, second = source("layers_off.pdf", "OFF"), source("layers_base.pdf", "BaseState")
    output = os.path.join(_TMP, "layers_out.pdf")
    writer = PdfWriter()
    write_view_pages(writer, [(second, 0), (first, 0), (second, 0)], [0, 0, 0])
    writer.write(output)
    with pymupdf.open(output) as doc:
        for page in doc:
            pixels = page.get_pixmap()
            assert pixels.pixel(20, 80) == (0, 0, 0) and pixels.pixel(70, 30) == (255, 255, 255)
