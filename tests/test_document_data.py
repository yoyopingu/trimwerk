"""Saving keeps what a PDF knows about itself as a whole."""
import os
import shutil

from tests.support import _TMP, _app

import pikepdf
from pikepdf import Array, Dictionary, Name, String
from pypdf import PdfWriter

from tools.export import export_pdf_parts
from tools.jobs import null_progress
from tools.multi_open import merge_documents
from tools.pagebox import write_view_pages
from tools.panels.forms import _fill_form
from tools.panels.grayscale import _grey_vector
from tools.shell.window import MainWindow
from tools.viewer.model import PageModel


def _rich(path):
    pdf = pikepdf.new()
    for _ in range(3):
        pdf.add_blank_page(page_size=(595, 842))
    pages = [page.obj for page in pdf.pages]

    def link(y, **entries):
        return pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Link,
                                            Rect=[0, y, 9, y + 9], **entries))
    pages[0].Annots = Array([
        link(0, Dest=Array([pages[2], Name.Fit])),
        link(20, A=Dictionary(S=Name.GoTo, D=Array([pages[1], Name.Fit]))),
        link(40, Dest=String("ziel")),
        link(60, A=Dictionary(S=Name.URI, URI=String("https://example.org")))])
    pdf.Root.Names = Dictionary(Dests=Dictionary(
        Names=Array([String("ziel"), Array([pages[1], Name.Fit])])))
    pdf.docinfo["/Title"] = "Katalog"
    pdf.docinfo["/Author"] = "A"
    pdf.attachments["a.txt"] = b"x"
    pdf.Root.PageLabels = Dictionary(Nums=Array(
        [0, Dictionary(S=Name.r), 2, Dictionary(S=Name.D)]))
    with pdf.open_outline() as outline:
        chapter = pikepdf.OutlineItem("Kapitel", 1)
        chapter.children.append(pikepdf.OutlineItem("Abschnitt", 2))
        outline.root.extend([pikepdf.OutlineItem("Anfang", 0), chapter])
    pdf.Root.PageMode = Name.UseOutlines
    pdf.save(path)
    return path


def _read(path):
    """Everything as page numbers of the file, so two files compare."""
    with pikepdf.open(path) as pdf:
        pages = [page.obj.objgen for page in pdf.pages]

        def page_of(target):
            if isinstance(target, String):
                named = list(pdf.Root.Names.Dests.Names)
                target = named[named.index(target) + 1]
            return pages.index(target[0].objgen)

        def walk(items):
            return [(item.title, None if item.destination is None else page_of(item.destination),
                     walk(item.children)) for item in items]
        links = []
        for page in pdf.pages:
            for link in page.obj.get("/Annots", []):
                if "/Dest" in link:
                    links.append(page_of(link.Dest))
                elif "/A" in link and link.A.S == Name.URI:
                    links.append(str(link.A.URI))
                elif "/A" in link:
                    links.append(page_of(link.A.D))
                else:
                    links.append(None)
        labels = []
        if "/PageLabels" in pdf.Root:
            nums = list(pdf.Root.PageLabels.Nums)
            labels = [(int(nums[i]), str(nums[i + 1].get("/S", "")), int(nums[i + 1].get("/St", 1)))
                      for i in range(0, len(nums), 2)]
        with pdf.open_outline() as outline:
            bookmarks = walk(outline.root)
        names = {}
        if "/Names" in pdf.Root and "/Dests" in pdf.Root.Names:
            pairs = list(pdf.Root.Names.Dests.Names)
            names = {str(pairs[i]): page_of(pairs[i + 1]) for i in range(0, len(pairs), 2)}
        return dict(title=str(pdf.docinfo.get("/Title")), author=str(pdf.docinfo.get("/Author")),
                    attachments=list(pdf.attachments), labels=labels, links=links,
                    bookmarks=bookmarks, names=names, mode=str(pdf.Root.get("/PageMode")))


def _open(name):
    path = _rich(os.path.join(_TMP, name))
    window = MainWindow()
    window.viewer.open_file(path)
    _app.processEvents()
    return window, window.viewer.tabs.currentWidget(), path


def test_saving_an_unchanged_document_keeps_everything():
    window, tab, path = _open("same.pdf")
    before = _read(path)
    try:
        window.viewer._save_current()
        after = _read(path)
        # A link that went by a name leads straight to its page now.
        assert after == before, (before, after)
    finally:
        window.close()


def test_bookmarks_links_and_numbering_follow_moved_and_removed_pages():
    window, tab, path = _open("moved.pdf")
    try:
        tab.model.order = [2, 0]          # the middle page goes, the last comes first
        window.viewer._save_current()
        saved = _read(path)
        assert saved["bookmarks"] == [("Anfang", 1, []),
                                      ("Kapitel", None, [("Abschnitt", 0, [])])], saved
        # To the last page and to the web; the two to the removed page are gone.
        assert saved["links"] == [0, "https://example.org"], saved
        assert saved["names"] == {}, saved
        assert saved["labels"] == [(0, "/D", 1), (1, "/r", 1)], saved
        assert saved["title"] == "Katalog" and saved["attachments"] == ["a.txt"]
    finally:
        window.close()


def test_a_page_from_elsewhere_keeps_no_bookmarks_and_takes_none():
    model = PageModel(2)
    model.insert_pages(1, [("other.pdf", 0, 0)], "own.pdf")
    assert model.document_source("own.pdf") == ("own.pdf", [0, None, 1])
    model.rebase()
    assert model.document_source("own.pdf")[1] == [0, 1, 2]


def _plain(path):
    """The rich file without its links: some tools refuse annotated pages."""
    _rich(path)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        del pdf.pages[0].obj.Annots
        pdf.save(path)
    return path


def _expect_kept(path, source, bookmarks=True):
    got, want = _read(path), _read(source)
    keys = ["title", "author", "attachments", "labels"] + (["bookmarks"] if bookmarks else [])
    assert [got[k] for k in keys] == [want[k] for k in keys], (want, got)


def test_split_files_keep_the_bookmarks_of_their_own_pages():
    source = _rich(os.path.join(_TMP, "split-source.pdf"))
    parts = (((source, 0, 0),), ((source, 1, 0), (source, 2, 0)))
    targets = tuple(os.path.join(_TMP, f"part{i}.pdf") for i in (1, 2))
    export_pdf_parts(parts, targets, {source}, null_progress(), (source, [0, 1, 2]))
    first, second = map(_read, targets)
    assert first["bookmarks"] == [("Anfang", 0, [])], first
    assert second["bookmarks"] == [("Kapitel", 0, [("Abschnitt", 1, [])])], second
    assert first["title"] == second["title"] == "Katalog"


def test_merging_joins_the_bookmarks_and_attachments():
    source = _rich(os.path.join(_TMP, "merge-source.pdf"))
    out = os.path.join(_TMP, "merged.pdf")
    merge_documents([source, source], out)
    merged = _read(out)
    assert [(title, page) for title, page, _ in merged["bookmarks"]] == [
        ("Anfang", 0), ("Kapitel", 1), ("Anfang", 3), ("Kapitel", 4)], merged
    assert merged["attachments"], merged


def test_greyscale_keeps_the_document_data():
    if not shutil.which("gs"):
        return "skipped: no Ghostscript"
    source = _plain(os.path.join(_TMP, "grey-source.pdf"))
    out = os.path.join(_TMP, "grey.pdf")
    _grey_vector("gs", source, out, {1}, 3, null_progress())
    _expect_kept(out, source)


def test_filling_a_form_keeps_the_document_data():
    from reportlab.pdfgen import canvas

    plain = os.path.join(_TMP, "form-plain.pdf")
    sheet = canvas.Canvas(plain)
    sheet.acroForm.textfield(name="name", x=50, y=700)
    sheet.showPage()
    sheet.save()
    source = os.path.join(_TMP, "form.pdf")
    with pikepdf.open(plain) as pdf:
        pdf.docinfo["/Title"] = "Antrag"
        pdf.attachments["a.txt"] = b"x"
        with pdf.open_outline() as outline:
            outline.root.append(pikepdf.OutlineItem("Feld", 0))
        pdf.save(source)
    out = os.path.join(_TMP, "filled.pdf")
    _fill_form(source, out, {"name": "B"}, False, null_progress())
    _expect_kept(out, source)


def test_a_page_from_elsewhere_ends_what_the_file_vouched_for():
    source = os.path.join(_TMP, "claims.pdf")
    _rich(source)
    with pikepdf.open(source, allow_overwriting_input=True) as pdf:
        pdf.Root.OutputIntents = Array([Dictionary(Type=Name.OutputIntent, S=Name.GTS_PDFX)])
        pdf.save(source)
    other = _rich(os.path.join(_TMP, "claims-other.pdf"))
    for foreign, kept in ((None, True), (other, False)):
        writer, out = PdfWriter(), os.path.join(_TMP, "claims-out.pdf")
        pages = [(source, 0), (foreign or source, 1)]
        write_view_pages(writer, pages, document=(source, [0, None if foreign else 1]))
        writer.write(out)
        with pikepdf.open(out) as pdf:
            assert ("/OutputIntents" in pdf.Root) is kept
