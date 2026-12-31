"""Text fields as objects: edit in place, move, resize, copy, paste and delete."""
import os
from pathlib import Path
from unittest.mock import patch

import pikepdf
import pymupdf
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QMouseEvent, QTransform
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas

from tests.support import _TMP, _app, _open_single_view, _settle
from tools.jobs import Job
from tools.pdf_text import _keep_text, _spans, run_text_edit
from tools.viewer.text_editor import NEW

LEFT = Qt.MouseButton.LeftButton
CTRL = Qt.KeyboardModifier.ControlModifier
PARAGRAPH = "The first line of it is quite long\nand so is the second line here\nthe end."


def _source(name):
    path = os.path.join(_TMP, name)
    canvas = Canvas(path, pagesize=(400, 500))
    canvas.setFillColorRGB(.8, .9, 1)
    canvas.rect(0, 300, 400, 200, fill=1, stroke=0)
    canvas.setFillColorRGB(0, 0, 0)
    canvas.setFont("Times-Bold", 24)
    canvas.drawString(40, 440, "Headline")
    canvas.setFont("Helvetica", 12)
    for i, line in enumerate(PARAGRAPH.split("\n")):
        canvas.drawString(40, 390 - 15 * i, line)
    canvas.save()
    return path


def _step(path, *args, rotation=0, **kwargs):
    result = run_text_edit(Job(lambda _job: None), (path, 0, rotation), *args, **kwargs)
    page = Path(result["pending"].name) / "page.pdf" if "pending" in result else None
    return result, str(page)


def _moved(x, y):
    return {"matrices": [(1, 0, 0, 1, x, y)]}


def _region(scan, start, placed=None):
    return next(i for i, region in enumerate(scan["regions"]) if region["text"].startswith(start)
                and (placed is None or bool(region["id"]) == placed))


def test_a_moved_field_keeps_its_glyphs_and_leaves_the_rest_alone():
    source = _source("field_move.pdf")
    before = _step(source)[0]
    index = _region(before, "The first")
    result, page = _step(source, index, None, PARAGRAPH, place=_moved(30, 100))
    assert result["status"] == "edited"
    after = result["scan"]["regions"]
    moved, old = after[result["fields"][0]], before["regions"][index]
    assert moved["text"] == PARAGRAPH and moved["runs"] == old["runs"]
    for a, b, by in zip(moved["frame"]["origin"], old["frame"]["origin"], (30, 100)):
        assert abs(a - b - by) < .1
    headline = _region(result["scan"], "Headline")
    assert after[headline]["box"] == before["regions"][_region(before, "Headline")]["box"]
    # Deleted text must not remain in the file, out of sight.
    result, page = _step(page, result["fields"][0], "", PARAGRAPH)
    assert [region["text"] for region in result["scan"]["regions"]] == ["Headline"]
    with pikepdf.open(page) as pdf:
        assert not any(b"The first line" in obj.read_bytes()
                       for obj in pdf.objects if isinstance(obj, pikepdf.Stream))


def test_a_copy_on_top_of_its_original_stays_a_field_of_its_own():
    source = _source("field_overlap.pdf")
    index = _region(_step(source)[0], "The first")
    lift, page = _step(source, index, None, PARAGRAPH, lift=True)
    assert "first" not in PdfReader(page).pages[0].extract_text()
    box = lift["art"]["fields"][0]["box"]
    paste = {**lift["art"], "path": str(Path(lift["pending"].name) / "field.pdf"),
             "at": [box[0] + 5, box[1] + 5]}
    result, page = _step(source, paste=paste)
    assert [region["text"] for region in result["scan"]["regions"]].count(PARAGRAPH) == 2
    # Either can go without taking letters of the other along.
    for placed in (True, False):
        gone, _ = _step(page, _region(result["scan"], "The first", placed), "", PARAGRAPH)
        assert gone["status"] == "edited"
        assert sorted(region["text"] for region in gone["scan"]["regions"]) == ["Headline", PARAGRAPH]


def test_a_field_is_pasted_upright_on_a_turned_page():
    source = _source("field_turned.pdf")
    lift, _ = _step(source, _region(_step(source)[0], "Head"), None, "Headline", lift=True)
    paste = {**lift["art"], "path": str(Path(lift["pending"].name) / "field.pdf"), "at": (20, 30)}
    for rotation in (0, 90, 180, 270):
        result, _ = _step(source, paste=paste, rotation=rotation)
        frame = result["scan"]["regions"][result["fields"][0]]["frame"]
        assert abs(frame["angle"]) < .01, (rotation, frame)
        assert 20 < frame["origin"][0] < 40 and 30 < frame["origin"][1] < 50, (rotation, frame)


class _Editor:
    def __init__(self, source):
        self.viewer, self.single = _open_single_view(source, w=900, h=800)
        self.panel = self.single.editing.panel
        self.field = self.panel.input
        self.single._navigation.pen.click()
        self.idle()

    def idle(self):
        single = self.single
        assert _settle(self.viewer, lambda: single.editing.job is None and not single.editing.lingers
                       and not single.editing._move_timer.isActive() and single.picture_is_current())
        _app.processEvents()

    def at(self, x, y):
        sheet = self.single._view._sheet_rect()
        return QPoint(round(sheet.x() + x / 400 * sheet.width()),
                      round(sheet.y() + y / 500 * sheet.height()))

    def drag(self, widget, start, end):
        QTest.mousePress(widget, LEFT, pos=start)
        for part in (.4, .9):
            QTest.mouseMove(widget, start + (end - start) * part)
        QTest.mouseRelease(widget, LEFT, pos=end)
        self.idle()

    def texts(self):
        return sorted(region["text"] for region in self.single.editing.regions
                      if not region.get("object"))

    def close(self):
        self.viewer.close()
        self.viewer.deleteLater()
        _app.processEvents()


def test_typing_happens_on_the_page_and_a_click_beside_it_applies():
    editor = _Editor(_source("field_typing.pdf"))
    try:
        single, field = editor.single, editor.field
        QTest.mouseClick(single._view, LEFT, pos=editor.at(42, 105))
        assert field.isVisible() and field.editing
        editor.idle()
        # The text stands where the page had it, on nothing but the page.
        region = single.editing.regions[_region({"regions": single.editing.regions}, "The first")]
        box = field._to_canvas().mapRect(field.box())
        printed = single._view._text_rect(region["box"], single._view._sheet_rect())
        assert abs(box.left() - printed.left()) < 1 and abs(box.top() - printed.top()) < 1
        assert abs(box.width() - printed.width()) < 6
        corner = editor.at(395, 5)
        blue = single._view.grab().toImage().pixelColor(corner)
        inside = box.center().toPoint()
        inside.setX(round(box.right()) - 14)      # clear of the corner handle
        assert single._view.grab().toImage().pixelColor(inside + QPoint(0, round(box.height() / 2) - 5)) == blue
        # A longer line runs on into the paragraph, and the short last line too.
        cursor = field.textCursor()
        cursor.setPosition(0)
        field.setTextCursor(cursor)
        QTest.keyClicks(field, "Well then ")
        assert "\n" not in field.toPlainText().split("the end")[0]
        assert field.document().begin().layout().lineCount() >= 3
        QTest.keyClick(field, Qt.Key.Key_Z, CTRL)
        assert field.toPlainText() != PARAGRAPH and field.document().isRedoAvailable()
        QTest.keyClick(field, Qt.Key.Key_Y, CTRL)
        QTest.mouseClick(single._view, LEFT, pos=editor.at(300, 400))
        editor.idle()
        assert not field.isVisible()
        text = next(text for text in editor.texts() if text != "Headline")
        assert " ".join(text.split()) == "Well then " + " ".join(PARAGRAPH.split())
        assert single._quick_crop_undo.count() == 1
        # Esc gives a change up.
        QTest.mouseClick(single._view, LEFT, pos=editor.at(60, 50))
        editor.idle()
        QTest.keyClicks(field, "x")
        QTest.keyClick(field, Qt.Key.Key_Escape)
        editor.idle()
        assert "Headline" in editor.texts() and single._quick_crop_undo.count() == 1
        assert single._navigation.pen.isChecked()
    finally:
        editor.close()


def test_retyping_an_emptied_field_keeps_the_page_font_size():
    editor = _Editor(_source("field_retype.pdf"))
    try:
        field = editor.field
        QTest.mouseClick(editor.single._view, LEFT, pos=editor.at(42, 105))
        editor.idle()
        size = field.document().begin().begin().fragment().charFormat().font().pixelSize()
        field.selectAll()
        QTest.keyClick(field, Qt.Key.Key_Backspace)
        assert not field.toPlainText()
        QTest.keyClicks(field, "Hello")
        assert field.document().begin().begin().fragment().charFormat().font().pixelSize() == size
    finally:
        editor.close()


def test_a_line_that_ends_early_keeps_its_break():
    source = os.path.join(_TMP, "field_breaks.pdf")
    canvas = Canvas(source, pagesize=(400, 500))
    canvas.setFont("Helvetica", 12)
    for i, line in enumerate(("Folio Print", "Long Street Number 12", "Berlin")):
        canvas.drawString(40, 390 - 15 * i, line)
    canvas.save()
    editor = _Editor(source)
    try:
        QTest.mouseClick(editor.single._view, LEFT, pos=editor.at(42, 105))
        editor.idle()
        cursor = editor.field.textCursor()
        cursor.setPosition(len("Folio"))
        editor.field.setTextCursor(cursor)
        QTest.keyClicks(editor.field, "s Copy and")
        assert editor.field.toPlainText().startswith("Folios Copy and Print\nLong Street")
    finally:
        editor.close()


def test_fields_are_moved_copied_pasted_resized_and_deleted_like_objects():
    editor = _Editor(_source("field_objects.pdf"))
    try:
        single, field, view = editor.single, editor.field, editor.single._view
        editor.drag(view, editor.at(36, 100), editor.at(76, 350))
        assert field.isVisible() and not field.editing      # still held
        origin = single.editing.regions[editor.panel.region]["frame"]["origin"]
        assert abs(origin[0] - 80) < 2 and origin[1] > 340
        assert single._quick_crop_undo.count() == 1

        # Asked for before the field is off the page: nothing is lost.
        QTest.keyClick(field, Qt.Key.Key_C, CTRL)
        QTest.keyClick(field, Qt.Key.Key_V, CTRL)
        editor.idle()
        assert editor.texts().count(PARAGRAPH) == 2
        assert QApplication.clipboard().text() == PARAGRAPH

        handle = field._handles()["right"].toPoint() - field.pos()
        editor.drag(field.viewport(), handle, handle - QPoint(80, 0))
        narrow = single.editing.regions[editor.panel.region]
        assert len(narrow["lines"]) > 3 and narrow["frame"]["width"] < 150
        assert " ".join(narrow["text"].split()) == " ".join(PARAGRAPH.split())

        before, count = narrow["frame"]["origin"], single._quick_crop_undo.count()
        for _ in range(3):
            QTest.keyClick(field, Qt.Key.Key_Up)
        editor.idle()
        after = single.editing.regions[editor.panel.region]["frame"]["origin"]
        assert abs(before[1] - after[1] - 3) < .1
        assert single._quick_crop_undo.count() == count + 1      # one step for the run

        QTest.keyClick(field, Qt.Key.Key_Delete)
        editor.idle()
        assert editor.texts() == ["Headline", PARAGRAPH]
        QTest.keyClick(view, Qt.Key.Key_Z, CTRL)
        editor.idle()
        assert len(editor.texts()) == 3
        QTest.keyClick(view, Qt.Key.Key_Y, CTRL)
        editor.idle()

        # What is on the page is what gets saved.
        output = os.path.join(_TMP, "field_objects_saved.pdf")
        editor.viewer.tabs.currentWidget().save_to(output)
        assert [region["text"] for region in _step(output)[0]["regions"]].count(PARAGRAPH) == 1
    finally:
        editor.close()


def test_a_rectangle_selects_fields_to_move_copy_and_delete_together():
    editor = _Editor(_source("field_group.pdf"))
    try:
        single, field, view = editor.single, editor.field, editor.single._view
        group = view.text_group

        def origins():
            return {region["text"]: region["frame"]["origin"] for region in single.editing.regions
                    if not region.get("object")}
        start = origins()
        editor.drag(view, editor.at(380, 20), editor.at(60, 135))
        assert len(group.indices) == 2 and not field.isVisible()
        assert single._quick_crop_undo.count() == 0

        # Shift and a click takes one out, and adds it again.
        QTest.mouseClick(view, LEFT, Qt.KeyboardModifier.ShiftModifier, editor.at(60, 50))
        editor.idle()
        assert not group.active and field.isVisible() and not field.editing
        QTest.mouseClick(view, LEFT, Qt.KeyboardModifier.ShiftModifier, editor.at(60, 50))
        editor.idle()
        assert len(group.indices) == 2

        editor.drag(view, editor.at(60, 50), editor.at(90, 250))
        assert single._quick_crop_undo.count() == 1 and len(group.indices) == 2
        for text, (x, y) in origins().items():
            assert abs(x - start[text][0] - 30) < 2 and abs(y - start[text][1] - 200) < 2

        before = origins()
        for _ in range(3):
            QTest.keyClick(view, Qt.Key.Key_Left)
        assert single.editing.has_unapplied()
        editor.idle()
        assert all(abs(before[text][0] - x - 3) < .1 for text, (x, _) in origins().items())
        assert single._quick_crop_undo.count() == 2

        QTest.keyClick(view, Qt.Key.Key_C, CTRL)
        QTest.keyClick(view, Qt.Key.Key_V, CTRL)
        editor.idle()
        assert editor.texts() == ["Headline"] * 2 + [PARAGRAPH] * 2 and len(group.indices) == 2
        QTest.keyClick(view, Qt.Key.Key_Delete)
        editor.idle()
        assert editor.texts() == ["Headline", PARAGRAPH] and not group.active
        QTest.keyClick(view, Qt.Key.Key_Z, CTRL)
        editor.idle()
        assert len(editor.texts()) == 4

        QTest.keyClick(view, Qt.Key.Key_A, CTRL)
        editor.idle()
        assert len(group.indices) == 5      # and the blue area behind them
        QTest.keyClick(view, Qt.Key.Key_Escape)
        assert not group.active and single._navigation.pen.isChecked()
    finally:
        editor.close()


def test_a_click_into_a_group_opens_the_field_under_it():
    editor = _Editor(_source("field_group_click.pdf"))
    try:
        view = editor.single._view
        QTest.keyClick(view, Qt.Key.Key_A, CTRL)
        editor.idle()
        QTest.mouseClick(view, LEFT, pos=editor.at(60, 50))
        editor.idle()
        assert not view.text_group.active
        assert editor.field.editing and editor.field.toPlainText() == "Headline"
    finally:
        editor.close()


def test_a_full_page_is_taken_apart_line_by_line_not_letter_by_letter():
    # One area per letter had MuPDF compare every letter with every other:
    # moving a field took twenty seconds on a page like this one.
    source = os.path.join(_TMP, "field_dense.pdf")
    canvas = Canvas(source, pagesize=(595, 842))
    for i in range(65):
        canvas.setFont("Helvetica", 9)
        canvas.drawString(30, 810 - 12 * i, "Illicit filling, I. " * 7)
    canvas.save()
    regions = _step(source)[0]["regions"]
    with pymupdf.open(source) as doc:
        page = doc[0]
        with patch.object(pymupdf.Page, "add_redact_annot", autospec=True,
                          side_effect=pymupdf.Page.add_redact_annot) as added:
            _keep_text(pymupdf, page, _spans(pymupdf, page), [], inverse=False)
        assert added.call_count < 70
        assert not doc.reload_page(page).get_text().strip()
    result, _ = _step(source, 0, None, regions[0]["text"], place=_moved(3, 0))
    assert result["status"] == "edited"


def _pull(field, name, across, down, modifiers=Qt.KeyboardModifier.NoModifier):
    """Drag a handle by points on the page."""
    start = (field._handles()[name] - field.pos().toPointF()).toPoint()
    by = QPointF(across, down) * field.pixels_per_point()
    viewport = field.viewport()
    QTest.mousePress(viewport, LEFT, modifiers, start)
    origin = field.pos()
    for part in (.4, 1):
        # The frame moves along, so the place in it changes as well.
        at = QPointF(origin + start) + by * part - QPointF(field.pos())
        _app.sendEvent(viewport, QMouseEvent(QEvent.Type.MouseMove, at, viewport.mapToGlobal(at),
                                             LEFT, LEFT, modifiers))
    QTest.mouseRelease(viewport, LEFT, modifiers, at.toPoint())


def test_a_corner_resizes_the_frame_and_not_the_letters():
    editor = _Editor(_source("field_corner.pdf"))
    try:
        single, field, panel = editor.single, editor.field, editor.panel
        edge = single._view.text_region_rect(1).topLeft().toPoint() - QPoint(5, 0)
        QTest.mouseClick(single._view, LEFT, pos=edge)
        editor.idle()
        assert field.isVisible() and not field.editing
        size, box = panel.size.value(), field.box()
        _pull(field, "bottomRight", -box.width() / 2, 60)
        editor.idle()
        region = single.editing.regions[panel.region]
        assert panel.size.value() == size and all(abs(d[0] - size) < .01 for d in region["details"])
        assert region["text"] == PARAGRAPH.replace("\n", " ") and len(region["lines"]) > 3
        frame = region["frame"]
        assert abs(frame["width"] - box.width() / 2) < 2, (frame, box)
        assert abs(frame["origin"][0] - 40) < 1.5
        # Back to its width: the lines run on again. The top edge takes the text along.
        _pull(field, "right", box.width() / 2 + 6, 0)
        editor.idle()
        region = single.editing.regions[panel.region]
        assert len(region["lines"]) == 3
        top = region["frame"]["origin"][1]
        _pull(field, "top", 0, -25)
        editor.idle()
        region = single.editing.regions[panel.region]
        assert abs(region["frame"]["origin"][1] - top + 25) < 2 and panel.size.value() == size
    finally:
        editor.close()


def test_a_turned_field_can_still_be_edited():
    editor = _Editor(_source("field_angle.pdf"))
    try:
        single, field, panel = editor.single, editor.field, editor.panel
        edge = single._view.text_region_rect(0).topLeft().toPoint() - QPoint(5, 0)
        QTest.mouseClick(single._view, LEFT, pos=edge)
        editor.idle()
        turn, centre = field._handles()["turn"], field._to_canvas().map(field.box().center())
        away = (turn - centre) / field.pixels_per_point()
        cos, sin = .8660254, .5
        goal = QPointF(away.x() * cos - away.y() * sin, away.x() * sin + away.y() * cos)
        _pull(field, "turn", goal.x() - away.x(), goal.y() - away.y(), Qt.KeyboardModifier.ShiftModifier)
        editor.idle()
        region = single.editing.regions[panel.region]
        assert region["text"] == "Headline" and abs(region["frame"]["angle"] - 30) < .1, region
        assert abs(region["frame"]["width"] - 100) < 15, region["frame"]
        panel.command.emit("edit")
        QTest.keyClick(field, Qt.Key.Key_End)
        QTest.keyClicks(field, "s")
        QTest.keyClick(field, Qt.Key.Key_Return, CTRL)
        editor.idle()
        (region,) = [region for region in single.editing.regions if region["text"] == "Headlines"]
        assert abs(region["frame"]["angle"] - 30) < .1
    finally:
        editor.close()


def test_text_is_added_and_its_paragraphs_formatted():
    editor = _Editor(_source("field_new.pdf"))
    try:
        single, field, panel, view = editor.single, editor.field, editor.panel, editor.single._view
        panel.add_text.click()
        QTest.mouseClick(view, LEFT, pos=editor.at(60, 250))
        assert field.isVisible() and field.editing and panel.region == NEW
        QTest.keyClicks(field, "one")
        QTest.keyClick(field, Qt.Key.Key_Return)
        QTest.keyClicks(field, "two")
        field.selectAll()
        panel.lists["number"].click()
        cursor = field.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        field.setTextCursor(cursor)
        QTest.keyClick(field, Qt.Key.Key_Return)
        QTest.keyClicks(field, "three")
        assert field.toPlainText() == "1.  one\n2.  two\n3.  three"
        panel.paragraph_gap.setValue(8)
        panel.line_spacing.setValue(1.5)
        field.selectAll()
        panel.underline.click()
        panel.aligns["center"].click()
        QTest.keyClick(field, Qt.Key.Key_Return, CTRL)
        editor.idle()
        (index,) = [i for i, region in enumerate(single.editing.regions) if "three" in region["text"]]
        region = single.editing.regions[index]
        assert region["text"] == "1.  one\n2.  two\n3.  three"
        style = region["style"]
        assert (style["align"], style["leading"], style["gap"]) == ("center", 1.5, 8)
        assert len(style["indents"]) == 3 and all(style["indents"])
        underlined = "".join(run[0] for run, mark in zip(region["runs"], region["marks"]) if mark[0])
        assert "".join(underlined.split()) == "onetwothree"
        assert not any(region.get("object") and region["box"][1] > .45 for region in single.editing.regions)
        # A frame drawn first is the width of the field.
        panel.add_text.click()
        QTest.mousePress(view, LEFT, pos=editor.at(60, 420))
        QTest.mouseMove(view, editor.at(200, 450))
        QTest.mouseRelease(view, LEFT, pos=editor.at(200, 450))
        QTest.keyClicks(field, "Some words that need more than one line here")
        QTest.mouseClick(view, LEFT, pos=editor.at(390, 490))
        editor.idle()
        (region,) = [region for region in single.editing.regions if region["text"].startswith("Some")]
        assert len(region["lines"]) > 1 and abs(region["frame"]["width"] - 140) < 3
        # An empty one leaves nothing behind.
        count = single._quick_crop_undo.count()
        panel.add_text.click()
        QTest.mouseClick(view, LEFT, pos=editor.at(60, 350))
        QTest.mouseClick(view, LEFT, pos=editor.at(390, 490))
        editor.idle()
        assert not field.isVisible() and single._quick_crop_undo.count() == count
    finally:
        editor.close()


def test_letters_are_spaced_and_stretched_as_measured():
    source = _source("field_letters.pdf")
    words = "AV wide words that wrap in here"

    def written(align="left", *looks, width=150):
        style = {"align": align, "leading": 1.2, "gap": 4, "indents": [], "fixed": True, "height": None}
        formats = [(text, 0, "Helvetica", False, False, 12, 0, *look) for text, look in looks]
        result, page = _step(source, None, "".join(part[0] for part in formats), formats=formats, style=style,
                             add={"at": (60, 250), "width": width, "baseline": 12, "turn": 0})
        assert result["status"] == "edited", result["status"]
        with pymupdf.open(page) as doc:
            glyphs = [char for run in doc[0].get_texttrace() for char in run["chars"] if char[2][1] > 255]
            lines = [box for kind, box in doc[0].get_bboxlog() if kind == "stroke-path" and box[1] > 240]
        rows = {}
        for char in glyphs:
            rows.setdefault(round(char[2][1]), []).append(char)
        return result["scan"]["regions"][result["fields"][0]], list(rows.values()), lines

    plain = written("left", (words, (False, 0, 0, 100)), width=300)[1][0]
    for spacing, stretch in ((3, 100), (0, 60), (-1, 150)):
        region, rows, _ = written("left", (words, (False, 0, spacing, stretch)), width=600)
        for number, (before, after) in enumerate(zip(plain, rows[0])):
            wanted = 60 + (before[2][0] - 60 + number * spacing) * stretch / 100
            assert abs(after[2][0] - wanted) < .05, (spacing, stretch, number)
        assert region["text"] == words and region["marks"] == [[False, 0, spacing, stretch]]
        assert abs(region["details"][0][0] - 12) < .01
    # Only a part of it, underlined, wrapped in every alignment.
    looks = ("AV wide ", (False, 0, 0, 100)), ("words that wrap", (True, 0, 2, 120)), (" in here", (False, 0, 0, 100))
    edges = {}
    for align in ("left", "center", "right", "justify"):
        region, rows, lines = written(align, *looks)
        assert region["text"] == words and len(rows) > 1
        inked = [[char for char in row if char[0] not in (32, 160)] for row in rows]
        edges[align] = [(row[0][2][0], row[-1][3][2]) for row in inked]
        assert all(left > 59.5 and right < 212.5 for left, right in edges[align]), edges
        (line,) = lines         # around all of the underlined words, half its width beyond
        assert line[0] > 59 and line[2] < 213
        if align == "right":
            assert abs(line[2] - 210) < 3
    assert all(abs(left - 60) < .5 for left, _ in edges["left"] + edges["justify"])
    assert all(abs(right - 210) < 3 for _, right in edges["right"] + edges["justify"][:-1])
    assert all(abs(left + right - 270) < 3 for left, right in edges["center"])


def test_letter_spacing_is_set_for_the_selected_words():
    editor = _Editor(_source("field_letter_panel.pdf"))
    try:
        single, field, panel = editor.single, editor.field, editor.panel
        QTest.mouseClick(single._view, LEFT, pos=single._view.text_region_rect(0).center().toPoint())
        editor.idle()
        field.selectAll()
        panel.letter_spacing.setValue(4)
        panel.letter_width.setValue(80)
        assert panel.size.value() == 24
        shown = field.box().width()
        QTest.keyClick(field, Qt.Key.Key_Return, CTRL)
        editor.idle()
        (index,) = [i for i, region in enumerate(single.editing.regions) if region["text"] == "Headline"]
        region = single.editing.regions[index]
        assert region["marks"] == [[False, 0, 4, 80]] and abs(region["frame"]["width"] - shown) < 5
        single.editing.select([index])
        editor.idle()
        assert (panel.letter_spacing.value(), panel.letter_width.value(), panel.size.value()) == (4, 80, 24)
        cursor = field.textCursor()
        panel.command.emit("edit")
        cursor.setPosition(0)
        cursor.setPosition(4, cursor.MoveMode.KeepAnchor)
        field.setTextCursor(cursor)
        panel.letter_spacing.setValue(0)
        field.selectAll()
        assert panel.letter_spacing.text() == "—" and panel.letter_width.value() == 80
    finally:
        editor.close()


def test_a_field_at_the_top_of_the_page_can_be_turned():
    editor = _Editor(_source("field_edge.pdf"))
    try:
        single, field = editor.single, editor.field
        edge = single._view.text_region_rect(0).topLeft().toPoint() - QPoint(5, 0)
        QTest.mouseClick(single._view, LEFT, pos=edge)
        editor.idle()
        _pull(field, "top", 0, 0)
        field.begin_drag(QPointF(100, 100))
        field.drag_to(QPointF(100, -900))
        field.end_drag()
        editor.idle()
        knob = field._handles()["turn"]
        assert QRectF(single._view.rect()).contains(knob)
        assert field._part_at(knob) == "turn"
        assert QRectF(field.geometry()).contains(knob)
    finally:
        editor.close()


def test_a_field_turned_at_the_edge_stays_on_the_page():
    editor = _Editor(_source("field_turn_room.pdf"))
    try:
        single, field = editor.single, editor.field
        edge = single._view.text_region_rect(0).topLeft().toPoint() - QPoint(5, 0)
        QTest.mouseClick(single._view, LEFT, pos=edge)
        editor.idle()
        field.begin_drag(QPointF(100, 100))
        field.drag_to(QPointF(-900, -900))
        field.end_drag()
        editor.idle()
        turn, centre = field._handles()["turn"], field._to_canvas().map(field.box().center())
        away = turn - centre
        field.begin_drag(turn, "turn")
        field.drag_to(centre + QTransform().rotate(90).map(away))
        field.end_drag()
        editor.idle()
        region = single.editing.regions[editor.panel.region]
        assert region["text"] == "Headline" and abs(region["frame"]["angle"] - 90) < .1
        assert min(region["box"]) > -.001, region["box"]
        # Turned on, it lies flat again, and this page is too narrow for that.
        refused = []
        field.refused.connect(lambda: refused.append(1))
        field.page = field.box().width() / 2, 500.
        before = field.angle, QPointF(field.shift)
        turn, centre = field._handles()["turn"], field._to_canvas().map(field.box().center())
        field.begin_drag(turn, "turn")
        field.drag_to(centre + QTransform().rotate(90).map(turn - centre))
        field.end_drag()
        assert refused and (field.angle, field.shift) == before
    finally:
        editor.close()
