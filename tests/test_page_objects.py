"""Images and drawings as objects: found, moved, scaled, copied and deleted."""
import math
import os
from pathlib import Path

import pikepdf
import pymupdf
from PIL import Image, ImageChops
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QMouseEvent, QTransform
from PyQt6.QtTest import QTest
from reportlab.pdfgen.canvas import Canvas

from tests.support import _TMP, _app
from tests.test_text_fields import CTRL, LEFT, _Editor, _step

SHIFT = Qt.KeyboardModifier.ShiftModifier


def _source(name):
    """Bottom to top: background, clipped photo, turned logo, box with text, gradient."""
    photo = os.path.join(_TMP, "object_photo.png")
    Image.linear_gradient("L").convert("RGB").resize((90, 60)).save(photo)
    path = os.path.join(_TMP, name)
    canvas = Canvas(path, pagesize=(400, 500))
    canvas.setFillColorRGB(.9, .95, 1)
    canvas.rect(0, 0, 400, 500, fill=1, stroke=0)
    canvas.saveState()
    shape = canvas.beginPath()
    shape.roundRect(40, 380, 120, 80, 12)
    canvas.clipPath(shape, stroke=0, fill=0)
    canvas.drawImage(photo, 30, 370, 140, 100)
    canvas.restoreState()
    canvas.saveState()
    canvas.translate(300, 420)
    canvas.rotate(30)
    canvas.setFillColorRGB(.8, .1, .1)
    canvas.circle(0, 0, 40, fill=1)
    canvas.setLineWidth(4)
    canvas.line(-20, 0, 20, 0)
    canvas.restoreState()
    canvas.setFillColorRGB(1, .9, .4)
    canvas.rect(60, 150, 280, 90, fill=1, stroke=0)
    canvas.setFillColorRGB(0, 0, 0)
    canvas.setFont("Helvetica", 24)
    canvas.drawString(80, 185, "On the box")
    canvas.saveState()
    shape = canvas.beginPath()
    shape.rect(60, 40, 280, 40)
    canvas.clipPath(shape, stroke=0, fill=0)
    canvas.linearGradient(60, 40, 340, 40, ("#118811", "#ffff00"))
    canvas.restoreState()
    canvas.save()
    return path


BACKGROUND, PHOTO, LOGO, BOX, GRADIENT = range(5)


def _look(path, rotation=0):
    with pymupdf.open(path) as doc:
        doc[0].set_rotation((doc[0].rotation + rotation) % 360)
        pixels = doc[0].get_pixmap(dpi=72)
        return Image.frombytes("RGB", (pixels.width, pixels.height), pixels.samples)


def _differ(a, b):
    return sum(ImageChops.difference(a.convert("L"), b.convert("L")).histogram()[24:])


def _chosen(scan, *numbers):
    return [(number, scan["objects"][number]["key"]) for number in numbers]


def _points(scan, number, rotation=0):
    width, height = scan["page"]
    return [value * size for value, size in zip(scan["objects"][number]["box"], (width, height) * 2)]


def test_objects_are_found_as_they_look_and_come_back_unchanged():
    source = _source("objects.pdf")
    scan = _step(source)[0]
    assert len(scan["objects"]) == 5
    # The photo is only as large as its rounded frame lets it show.
    for number, expected in ((PHOTO, (40, 40, 160, 120)), (LOGO, (259.5, 39.5, 340.5, 120.5)),
                             (BOX, (60, 260, 340, 350)), (GRADIENT, (60, 420, 340, 460))):
        assert all(abs(a - b) < .6 for a, b in zip(_points(scan, number), expected)), number
    for rotation in (0, 90, 180, 270):
        scan = _step(source, rotation=rotation)[0]
        there, page = _step(source, objects=_chosen(scan, 1, 2, 3, 4), rotation=rotation,
                            place=_moved(9, 14, 4))
        assert _differ(_look(source, rotation), _look(page, rotation)) > 500
        for number in (1, 2, 3, 4):
            moved = [b - a for a, b in zip(_points(scan, number), _points(there["scan"], number))]
            assert all(abs(a - b) < .01 for a, b in zip(moved, (9, 14, 9, 14)))
        _, page = _step(page, objects=_chosen(there["scan"], 1, 2, 3, 4), rotation=rotation,
                        place=_moved(-9, -14, 4))
        assert _differ(_look(source, rotation), _look(page, rotation)) == 0


def test_an_object_keeps_its_place_between_the_others():
    source = _source("objects_order.pdf")
    scan = _step(source)[0]
    result, page = _step(source, objects=_chosen(scan, PHOTO), place=_moved(30, 200))
    look = _look(page)
    before = _look(source)
    assert look.getpixel((100, 252)) != before.getpixel((100, 252))     # the photo, above the box
    assert look.getpixel((100, 270)) == before.getpixel((100, 270))     # the box still covers it
    assert result["fields"] == [len(result["scan"]["regions"]) + PHOTO]


def test_scaling_takes_clip_and_gradient_along():
    source = _source("objects_scale.pdf")
    scan = _step(source)[0]
    place = {"matrices": [(.5, 0, 0, .5, 30, 230)]}
    result, page = _step(source, objects=_chosen(scan, GRADIENT), place=place)
    assert all(abs(a - b) < .1 for a, b in
               zip(_points(result["scan"], GRADIENT), (60, 440, 200, 460)))
    before, after = _look(source), _look(page)
    for x in (64, 130, 196):        # the same colours in half the space
        assert all(abs(a - b) < 6 for a, b in zip(
            before.getpixel((60 + (x - 60) * 2, 440)), after.getpixel((x, 450))))


def test_a_deleted_image_is_not_left_in_the_file():
    source = _source("objects_delete.pdf")
    scan = _step(source)[0]
    result, page = _step(source, None, "", objects=_chosen(scan, PHOTO))
    assert len(result["scan"]["objects"]) == 4
    with pikepdf.open(page) as pdf:
        assert not [obj for obj in pdf.objects
                    if isinstance(obj, pikepdf.Stream) and obj.get("/Subtype") == "/Image"]


def test_text_and_objects_are_copied_and_moved_together():
    source = _source("objects_mixed.pdf")
    scan = _step(source)[0]
    lift, page = _step(source, [0], None, ["On the box"], objects=_chosen(scan, BOX, PHOTO), lift=True)
    assert len(lift["art"]["fields"]) == 3 and not lift["art"]["fields"][2]["object"]
    assert not pymupdf.open(page)[0].get_text().strip()
    paste = {**lift["art"], "path": str(Path(lift["pending"].name) / "field.pdf"), "at": (50, 60)}
    result, _ = _step(source, paste=paste)
    assert len(result["scan"]["regions"]) == 2 and len(result["scan"]["objects"]) == 7
    assert len(result["fields"]) == 3
    result, _ = _step(source, [0], None, ["On the box"], objects=_chosen(scan, BOX),
                      place=_moved(10, 20, 2))
    (region,) = result["scan"]["regions"]
    assert region["size"] == scan["regions"][0]["size"]
    assert abs(region["frame"]["origin"][0] - scan["regions"][0]["frame"]["origin"][0] - 10) < .1


def test_a_page_wrapped_in_a_form_is_taken_apart():
    source, wrapped = _source("objects_plain.pdf"), os.path.join(_TMP, "objects_wrapped.pdf")
    with pymupdf.open(source) as art, pymupdf.open() as doc:
        doc.new_page(width=400, height=500).show_pdf_page(pymupdf.Rect(0, 0, 400, 500), art, 0)
        doc.save(wrapped)
    scan = _step(wrapped)[0]
    assert len(scan["objects"]) == 5
    _, page = _step(wrapped, objects=_chosen(scan, *range(5)), place=_moved(0, 0, 5))
    assert _differ(_look(wrapped), _look(page)) == 0


def _moved(x, y, count=1):
    return {"matrices": [(1, 0, 0, 1, x, y)] * count}


def _drag(widget, start, end, modifiers=Qt.KeyboardModifier.NoModifier):
    QTest.mousePress(widget, LEFT, modifiers, start)
    for part in (.4, 1):
        at = QPointF(start + (end - start) * part)
        # QTest cannot hold a key down while the pointer moves.
        _app.sendEvent(widget, QMouseEvent(
            QEvent.Type.MouseMove, at, widget.mapToGlobal(at), LEFT, LEFT, modifiers))
    QTest.mouseRelease(widget, LEFT, modifiers, end)


def test_objects_are_dragged_scaled_and_stretched_on_the_page():
    editor = _Editor(_source("objects_drag.pdf"))
    try:
        single, view = editor.single, editor.single._view
        group = view.text_group

        def box(i=0):
            return [value * size for value, size in
                    zip(single.editing.regions[group.indices[i]]["box"], (400, 500, 400, 500))]

        _drag(view, editor.at(100, 80), editor.at(130, 200))
        editor.idle()
        start = box()
        assert abs(start[0] - 70) < 2 and abs(start[1] - 160) < 2
        assert single._quick_crop_undo.count() == 1

        corner = group._handles()[1, 1].toPoint()
        _drag(view, corner, corner + editor.at(160, 100) - editor.at(100, 60))
        editor.idle()
        larger = box()
        assert abs(larger[0] - start[0]) < .1 and abs(larger[1] - start[1]) < .1
        width, height = larger[2] - larger[0], larger[3] - larger[1]
        assert abs(width - 180) < 3 and abs(width / height - 1.5) < .01

        side = group._handles()[1, 0].toPoint()
        _drag(view, side, side + editor.at(100, 60) - editor.at(160, 60))
        editor.idle()
        stretched = box()
        assert abs(stretched[2] - stretched[0] - 120) < 3
        assert abs(stretched[3] - stretched[1] - height) < .5

        # A drag on the background draws a rectangle, a click selects it.
        _drag(view, editor.at(385, 290), editor.at(150, 360))
        editor.idle()
        assert [single.editing.regions[i]["text"] for i in group.indices] == ["On the box", ""]
        QTest.mouseClick(view, LEFT, pos=editor.at(390, 490))
        editor.idle()
        assert box() == [0, 0, 400, 500]
        QTest.keyClick(view, Qt.Key.Key_Delete)
        editor.idle()
        assert sum(bool(region.get("object")) for region in single.editing.regions) == 4
        for _ in range(4):
            QTest.keyClick(view, Qt.Key.Key_Z, CTRL)
        editor.idle()
        assert not single.model.foreign_src
    finally:
        editor.close()


def test_objects_are_turned_mirrored_cropped_and_put_behind():
    source = _source("objects_arrange.pdf")
    scan = _step(source)[0]
    before = _look(source)
    x0, y0, x1, y1 = _points(scan, PHOTO)
    # Mirrored about its own middle, twice: as it was.
    mirror = {"matrices": [(1, 0, 0, -1, 0, y0 + y1)]}
    result, page = _step(source, objects=_chosen(scan, PHOTO), place=mirror)
    assert _differ(before, _look(page)) > 100
    _, page = _step(page, objects=[(result["fields"][0] - 1, result["scan"]["objects"][
        result["fields"][0] - 1]["key"])], place=mirror)
    assert _differ(before, _look(page)) == 0
    # Cropped, what is left stays where it was, and the rest shows the page.
    crop = {"matrices": [(1, 0, 0, 1, 0, 0)], "crop": ((x1 - x0) / 2, 0, 0, y1 - y0, x0, y0)}
    result, page = _step(source, objects=_chosen(scan, PHOTO), place=crop)
    box = _points(result["scan"], result["fields"][0] - 1)
    assert abs(box[2] - (x0 + x1) / 2) < .1 and abs(box[0] - x0) < .1
    middle = (int(x0 + (x1 - x0) / 4), int((y0 + y1) / 2))
    assert _look(page).getpixel(middle) == before.getpixel(middle)
    # Behind the page's background it is out of sight, and in front it is back.
    result, page = _step(source, objects=_chosen(scan, PHOTO), arrange="back")
    assert result["fields"] == [1] and _look(page).getpixel(middle) != before.getpixel(middle)
    result, page = _step(page, objects=_chosen(result["scan"], 0), arrange="front")
    assert _look(page).getpixel(middle) == before.getpixel(middle)


def test_an_image_is_added_and_replaced():
    source, picture = _source("objects_picture.pdf"), os.path.join(_TMP, "objects_red.png")
    Image.new("RGB", (40, 20), (255, 0, 0)).save(picture)
    scan = _step(source)[0]
    for rotation in (0, 90):
        result, _ = _step(source, picture=picture, add={"at": (200, 100), "width": 80}, rotation=rotation)
        assert result["status"] == "edited"
        box = _points(result["scan"], result["fields"][0] - 1)
        assert all(abs(a - b) < .1 for a, b in zip(box, (200, 100, 280, 140))), box
    result, page = _step(source, objects=_chosen(scan, PHOTO), picture=picture)
    x0, y0, x1, y1 = _points(scan, PHOTO)
    red, _, blue = _look(page).getpixel((int(x0 + x1) // 2, int(y0 + y1) // 2))[:3]
    assert red > 240 and blue < 20
    # As large as fits where the photo was, and still in its clip.
    box = _points(result["scan"], result["fields"][0] - 1)
    assert all(abs(a - b) < .1 for a, b in zip(box, (x0, 45, x1, 115))), box


def test_the_panel_turns_aligns_and_arranges():
    editor = _Editor(_source("objects_panel.pdf"))
    try:
        single, view, panel = editor.single, editor.single._view, editor.panel
        group = view.text_group
        QTest.mouseClick(view, LEFT, pos=editor.at(100, 80))
        editor.idle()

        def box(i=0):
            return _shown_box(single, group.indices[i])
        before = box()
        panel.object_buttons["turn_right"].click()
        editor.idle()
        after = box()
        assert abs(after[2] - after[0] - before[3] + before[1]) < .1
        assert abs(after[0] + after[2] - before[0] - before[2]) < .1
        # The round handle, with Shift in steps of 15 degrees.
        handle, middle = group._handles()["turn"], group._around().center()
        centre = (group.full * group._to_canvas()).map(middle)
        away = handle - centre
        _drag(view, handle.toPoint(), (centre + QPointF(away.y(), -away.x())).toPoint(), SHIFT)
        editor.idle()
        assert all(abs(a - b) < .1 for a, b in zip(box(), before))
        panel.crop.click()
        side = group._handles()[1, 0].toPoint()
        _drag(view, side, side - QPoint(30, 0))
        editor.idle()
        assert group.cropping and box()[2] < before[2] - 5
        panel.crop.click()
        assert not group.cropping
        # Two of them, with their left edges in one line.
        QTest.mouseClick(view, LEFT, SHIFT, editor.at(70, 480))
        editor.idle()
        count = len(group.indices)
        if count > 1:
            left = min(box(i)[0] for i in range(count))
            single.editing.command("align_left")
            editor.idle()
            assert all(abs(box(i)[0] - left) < .1 for i in range(count))
        assert single._quick_crop_undo.count() >= 3
    finally:
        editor.close()


def _shown_box(single, index):
    return [value * size for value, size in
            zip(single.editing.regions[index]["box"], single.editing.page_size * 2)]


def _corners(group):
    return [group.full.map(QPointF(x, y)) for x in (group.boxes[0].left(), group.boxes[0].right())
            for y in (group.boxes[0].top(), group.boxes[0].bottom())]


def _swing(group, view, angle, modifiers=Qt.KeyboardModifier.NoModifier):
    """Drag the round handle by an angle."""
    handle = group._handles()["turn"]
    centre = (group.full * group._to_canvas()).map(group._around().center())
    _drag(view, handle.toPoint(),
          (centre + QTransform().rotate(angle).map(handle - centre)).toPoint(), modifiers)


def test_the_frame_turns_with_the_object_and_finds_its_way_back():
    source = _source("objects_frame.pdf")
    editor = _Editor(source)
    try:
        single, view = editor.single, editor.single._view
        group = view.text_group
        for at in (100, 80), (300, 60), (200, 440):         # photo, logo, gradient
            QTest.mouseClick(view, LEFT, pos=editor.at(*at))
            editor.idle()
            before = _corners(group)
            size = group.boxes[0].size()
            _swing(group, view, 27)
            held = _corners(group)
            editor.idle()
            # Applied, the frame is where it was when the button was let go.
            assert all((a - b).manhattanLength() < .1 for a, b in zip(held, _corners(group)))
            assert abs(group.boxes[0].width() - size.width()) < .1
            # Close to upright it snaps, onto exactly where it was.
            _swing(group, view, -25)
            editor.idle()
            assert all((a - b).manhattanLength() < .15 for a, b in zip(before, _corners(group))), at
        with pymupdf.open(source) as doc:
            old = doc[0].get_pixmap().samples
        with pymupdf.open(single.model.foreign_src[single.editing.key[0]][0]) as doc:
            new = doc[0].get_pixmap().samples
        # Only the edge of the gradient is smoothed now: up to a row of pixels.
        assert sum(abs(a - b) > 60 for a, b in zip(old, new)) < 280 * 3
    finally:
        editor.close()


def test_a_turned_object_keeps_its_frame_through_every_change():
    source = _source("objects_turned_frame.pdf")
    turn = QTransform().rotate(30)
    matrix = [turn.m11(), turn.m12(), turn.m21(), turn.m22(), 120, -60]

    def angle(result):
        a, b = result["scan"]["objects"][result["fields"][0] - len(result["scan"]["regions"])]["frame"][:2]
        return math.degrees(math.atan2(b, a))

    picture = os.path.join(_TMP, "objects_frame.png")
    Image.new("RGB", (40, 20), (255, 0, 0)).save(picture)
    for rotation in (0, 90, 180, 270):
        scan = _step(source, rotation=rotation)[0]
        for part, box in zip(scan["objects"], (_points(scan, i) for i in range(5))):
            assert all(abs(a - b) < .01 for a, b in zip(
                part["frame"], (box[2] - box[0], 0, 0, box[3] - box[1], box[0], box[1])))
        result, page = _step(source, objects=_chosen(scan, PHOTO), rotation=rotation,
                             place={"matrices": [matrix]})
        assert abs(angle(result) - 30) < .01, rotation
        chosen = _chosen(result["scan"], result["fields"][0] - len(result["scan"]["regions"]))
        for change, wanted in (({"arrange": "front"}, 30), ({"picture": picture}, 30),
                               ({"place": _moved(3, 4)}, 30),
                               ({"place": {"matrices": [(-1, 0, 0, 1, 400, 0)]}}, -30),
                               ({"place": {"matrices": [(1, 0, 0, -1, 0, 400)]}}, -30)):
            assert abs(angle(_step(page, objects=chosen, rotation=rotation, **change)[0]) - wanted) < .01, change
        lift, _ = _step(page, objects=chosen, rotation=rotation, lift=True)
        paste = {**lift["art"], "path": str(Path(lift["pending"].name) / "field.pdf"), "at": (50, 60)}
        for other in (rotation, (rotation + 90) % 360):
            assert abs(angle(_step(source, paste=paste, rotation=other)[0]) - 30) < .01


def test_an_object_at_the_edge_of_the_page_can_be_turned():
    editor = _Editor(_source("objects_edge.pdf"))
    try:
        single, view = editor.single, editor.single._view
        group = view.text_group
        room = QRectF(view.rect())

        def reachable():
            knob = group._handles()["turn"]
            shown = view.grab().toImage().pixelColor(knob.toPoint())
            return room.contains(knob) and shown.name() == "#ffffff"

        # Up to the top edge: the handle goes below it.
        _drag(view, editor.at(100, 80), editor.at(100, 5))
        editor.idle()
        box = single.editing.regions[group.indices[0]]["box"]
        assert abs(box[1]) < .001 and reachable()
        assert group._handles()["turn"].y() > group._handles()[0, 1].y()
        _swing(group, view, 30)
        editor.idle()
        frame = single.editing.regions[group.indices[0]]["matrix"]
        assert abs(math.degrees(math.atan2(frame[1], frame[0])) - 30) < 3
        # The background fills the page, and there may be no room around it.
        QTest.mouseClick(view, LEFT, pos=editor.at(390, 490))
        editor.idle()
        assert reachable()
    finally:
        editor.close()


def test_text_grows_with_what_is_selected_with_it():
    editor = _Editor(_source("objects_grow.pdf"))
    try:
        single, view = editor.single, editor.single._view
        group = view.text_group
        for size in (24, 30):           # as found, and as written by this editor
            _drag(view, editor.at(385, 290), editor.at(150, 360))
            editor.idle()
            assert len(group.indices) == 2 and set(group._handles()) == {
                (-1, -1), (1, -1), (-1, 1), (1, 1), "turn"}
            before = group._around()
            corner = group._handles()[1, 1].toPoint()
            wanted = QPointF(before.width() * .1, before.height() * .1) * group.pixels_per_point()
            _drag(view, corner, corner + wanted.toPoint())
            editor.idle()
            after = group._around()
            by = after.width() / before.width()
            assert abs(by - 1.1) < .02 and abs(after.height() / before.height() - by) < .01
            text = next(region for region in single.editing.regions if region["text"])
            assert text["text"] == "On the box" and abs(text["size"] - size * by) < .5, text["size"]
            if size == 30:
                assert abs(text["marks"][0][2] - 2 * by) < .02, text["marks"]
            for _ in range(2 if size == 30 else 1):
                QTest.keyClick(view, Qt.Key.Key_Z, CTRL)
            editor.idle()
            if size == 24:
                editor.idle()
                QTest.mouseClick(view, LEFT, pos=editor.at(120, 308))
                editor.idle()
                editor.panel.input.selectAll()
                editor.panel.size.setValue(30)
                editor.panel.letter_spacing.setValue(2)
                QTest.keyClick(editor.panel.input, Qt.Key.Key_Return, CTRL)
                editor.idle()
                text = next(region for region in single.editing.regions if region["text"])
                assert abs(text["size"] - 30) < .1 and text["marks"][0][2] == 2
        # Text stops at the edge of the page. Beyond it, letters would be lost.
        _drag(view, editor.at(385, 290), editor.at(150, 360))
        editor.idle()
        corner = group._handles()[1, 1].toPoint()
        _drag(view, corner, corner + QPoint(900, 300))
        editor.idle()
        text = next(region for region in single.editing.regions if region["text"])
        assert text["text"] == "On the box" and .98 < text["box"][2] < 1.001, text["box"]
    finally:
        editor.close()


def test_turning_does_not_push_text_off_the_page():
    source = os.path.join(_TMP, "objects_turn_room.pdf")
    canvas = Canvas(source, pagesize=(400, 500))
    canvas.setFillColorRGB(1, .9, .4)
    canvas.rect(20, 400, 340, 60, fill=1, stroke=0)
    canvas.setFillColorRGB(0, 0, 0)
    canvas.setFont("Helvetica", 24)
    canvas.drawString(30, 420, "A line across the page")
    canvas.setFont("Helvetica", 12)
    for i in range(30):                 # taller than the page is wide
        canvas.drawString(60, 380 - 13 * i, f"Line {i}")
    canvas.save()
    editor = _Editor(source)
    try:
        single, view = editor.single, editor.single._view
        group, refused = view.text_group, []
        group.refused.connect(lambda: refused.append(1))

        def texts():
            return [region["text"] for region in single.editing.regions if region["text"]]
        everything = texts()
        _drag(view, editor.at(5, 20), editor.at(395, 110))
        editor.idle()
        assert len(group.indices) == 2
        group.turn(90)
        editor.idle()
        assert sorted(texts()) == sorted(everything) and not refused
        boxes = [region["box"] for region in single.editing.regions if region["text"]]
        assert all(min(box) > -.001 and max(box) < 1.001 for box in boxes), boxes
        QTest.keyClick(view, Qt.Key.Key_Z, CTRL)
        editor.idle()
        # All of it is too tall to lie on its side: it stays as it was.
        QTest.keyClick(view, Qt.Key.Key_A, CTRL)
        editor.idle()
        count, before = single._quick_crop_undo.count(), group.full
        _swing(group, view, 90)
        editor.idle()
        assert refused and group.full == before and group.active
        assert "Seite" in editor.panel.status.text() and single._quick_crop_undo.count() == count
        group.turn(-90)
        editor.idle()
        assert len(refused) == 2 and group.full == before and texts() == everything
    finally:
        editor.close()


def test_a_replacement_image_stands_upright_on_a_turned_page():
    picture = os.path.join(_TMP, "objects_two.png")
    image = Image.new("RGB", (60, 40), (255, 0, 0))
    image.paste((0, 0, 255), (0, 20, 60, 40))       # red above blue
    image.save(picture)
    source = os.path.join(_TMP, "objects_replace_turned.pdf")
    canvas = Canvas(source, pagesize=(400, 500))
    canvas.drawImage(picture, 100, 200, 90, 90)
    canvas.save()
    for rotation in (0, 90, 180, 270):
        scan, _ = _step(source, rotation=rotation)
        result, page = _step(source, objects=_chosen(scan, 0), picture=picture, rotation=rotation)
        box = _points(result["scan"], result["fields"][0] - len(result["scan"]["regions"]))
        with pymupdf.open(page) as doc:
            doc[0].set_rotation(rotation)
            pixels = doc[0].get_pixmap()
            x = (box[0] + box[2]) / 2
            above, below = (pixels.pixel(round(x), round(box[1] + (box[3] - box[1]) * part))
                            for part in (.25, .75))
        assert above == (255, 0, 0) and below == (0, 0, 255), (rotation, box, above, below)
        assert abs((box[2] - box[0]) / (box[3] - box[1]) - 1.5) < .02, (rotation, box)
