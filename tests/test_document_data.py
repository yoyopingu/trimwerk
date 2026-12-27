"""Saving keeps what a PDF knows about itself as a whole."""
import os

from tests.support import _TMP, _app

import pikepdf
from pikepdf import Array, Dictionary, Name, String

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
