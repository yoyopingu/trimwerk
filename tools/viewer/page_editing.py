"""
Editing what is on the page: text fields, images and drawings.

SinglePageView shows a page. This holds the state of the pen mode on top of it:
which fields and objects the page has, which of them are open or selected, and
the one child process that reads and writes them (tools/pdf_text.py). The two
widgets it steers are PageTextEditor, the column on the left, and FieldGroup,
the selection painted by the canvas.

It draws nothing itself. After a change it hands the view a new page file
(`put_changed_page`) and keeps the old picture up until that one is drawn.
"""
import math
import os

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QKeySequence, QPixmap, QPolygonF, QTransform
from PyQt6.QtWidgets import QFileDialog, QMenu

from tools.colorspace import document_revision
from tools.i18n import tr
from tools.jobs import submit
from tools.multi_open import image_dialog_filter
from tools.pdf_access import submit_with_unlocked_sources
from tools.pdf_text import keep_edited_page, run_text_edit
from tools.render.caches import _FullPageCache
from tools.render.document_cache import release
from tools.viewer.tab_base import owning_tab
from tools.viewer.text_editor import NEW, PageTextEditor, copied_field, copy_field
from tools.viewer.text_frame import ARROWS


def _distance(point, box, page):
    """From a point to a box in fractions of the page, in points."""
    x0, y0, x1, y1 = (value * size for value, size in zip(box, page * 2))
    return (max(x0 - point.x(), 0, point.x() - x1) ** 2 + max(y0 - point.y(), 0, point.y() - y1) ** 2)


class PageEditing(QObject):
    """The pen mode of one SinglePageView, which is `page` here."""

    mode_changed = pyqtSignal()

    def __init__(self, page, view, pen):
        super().__init__(page)
        self.page, self.view, self._pen = page, view, pen
        self.panel = PageTextEditor(view, page)
        self.group = view.text_group
        self.key = None                 # (page uid, source, revision) the regions belong to
        self.regions = ()
        self.page_size = (1., 1.)
        self.job = None
        self._generation = 0
        self._kind = ""
        self._queue = None              # the next request, while one is running
        self.lift = None                # the open field, taken off the page
        self.lift_shown = False
        self.lingers = False            # a closed field waits for the page to show it
        self._then = None               # what to do once the change is on the page
        self._wishes = []               # copy, cut or paste, asked for before the lift is in
        self._caret = None
        self._written = ()              # indices of the fields written last
        self._linger_timer = QTimer(self, singleShot=True, timeout=self._end_linger)
        self._move_timer = QTimer(self, singleShot=True,
                                  timeout=lambda: self._apply(self._hold_written))

        panel, frame = self.panel, self.panel.input
        panel.applied.connect(self._apply)
        panel.command.connect(self.command)
        panel.cancelled.connect(self._discard_field)
        panel.adding.connect(self._start_adding)
        panel.closed.connect(lambda: pen.setChecked(False))
        frame.placed.connect(self._field_dragged)
        frame.released.connect(lambda: self.command("hold"))
        frame.menu.connect(self._open_menu)
        self.group.placed.connect(self._group_dragged)
        for held in (frame, self.group):
            held.dragging.connect(self._show_lift)
            held.refused.connect(self._turn_refused)
        view.repainted.connect(self._repainted)
        view.text_edit_clicked.connect(self._click)
        view.text_frame_pressed.connect(self._grab)
        view.text_menu_requested.connect(self._menu_requested)
        view.text_field_toggled.connect(self._toggle)
        view.text_area_selected.connect(self._select_area)
        view.text_place_chosen.connect(self._add_at)
        pen.toggled.connect(self.set_mode)
        page.page_changed.connect(self.sync)

    # ── the mode ─────────────────────────────────────────────────────────────
    #
    # An open field is lifted off the page: the view shows a copy of the page
    # without it and TextFrame draws the text on top. One child process works
    # at a time. A request made meanwhile waits in _queue.

    def set_mode(self, checked):
        if not checked and self.finish(lambda: self._pen.setChecked(False)):
            self._pen.blockSignals(True)
            self._pen.setChecked(True)
            self._pen.blockSignals(False)
            return
        self.view.set_text_edit_mode(checked)
        self.panel.setVisible(checked)
        if checked:
            self.page.cutting.leave()
            self.page.bookmarks.leave()
            self.view.setFocus()
            self.sync()
        else:
            self.clear()
        self.mode_changed.emit()

    def active(self):
        return not self.panel.isHidden()

    def clear(self):
        self._stop_adding()
        self.panel.close_field()
        self._clear_group()
        self.view.cancel_text_area()
        self._drop_lift()
        self._generation += 1
        self._queue = self._then = None
        self.lingers = False
        self._move_timer.stop()
        if self.job is not None:
            # Keep the slot occupied until the child has exited. A run of page
            # turns can arrive faster than cancellation stops the subprocess.
            self.job.cancel()
        self.key = None
        self.regions = ()
        self.view.set_text_regions()

    def cancel(self):
        checked = self._pen.isChecked()
        if checked:
            self.clear()
            self._pen.setChecked(False)
        return checked

    def escape(self):
        if self.view.cancel_text_area() | self._stop_adding():
            return True
        if self.group.active:
            if not self.panel.input.isReadOnly():
                self._close_group()
            return True
        if self.panel.region is not None:
            if not self.panel.input.isReadOnly():
                self._discard_field()
            return True
        return self.cancel()

    def has_draft(self):
        return self.panel.has_draft() or self.group.moved()

    def has_unapplied(self):
        if self.has_draft():
            self.panel.message(tr("Textänderung übernehmen oder abbrechen."))
            return True
        return False

    def finish(self, then=None):
        """Apply an open text change before something else happens.

        Returns True if there is one. `then` runs once it is on the page, and
        not at all if it could not be applied.
        """
        if not self.has_draft():
            return False
        self._then = then
        if not self.panel.input.isReadOnly():
            self._apply(then)
        return True

    def current_key(self):
        source = self.page._model_page_key()
        if source is not None:
            return self.page.model.order[self.page._current], source, document_revision(source[0])
        return None

    def sync(self, *_):
        if not self._pen.isChecked():
            return
        key = self.current_key()
        if key is None or self.key == key:
            return
        if self.key is not None:
            self.clear()
        self.panel.message(tr("Textbereiche werden gesucht …"))
        if self.job is None:
            self.key = key
            self._run_job("scan")

    def _show_regions(self, scan):
        width, height = scan["page"]
        # Objects follow the text fields and are numbered on from them.
        self.regions = scan["regions"] + [
            {**part, "object": True, "text": "", "lines": [part["box"]], "matrix": part["frame"],
             "frame": {"origin": (part["box"][0] * width, part["box"][1] * height)}}
            for part in scan["objects"]]
        self._families = scan["families"]
        self.page_size = scan["page"]
        self.view.set_text_regions(self.regions)
        self._hint()

    def _hint(self):
        hint = (tr("Text anklicken und schreiben. Bilder und Formen anklicken und ziehen. "
                   "Ein Rechteck daneben wählt mehrere aus.") if self.regions
                else tr("Nichts Bearbeitbares auf dieser Seite."))
        self.panel.message(hint)

    # ── picking a field ──────────────────────────────────────────────────────

    def _spot(self, point):
        sheet = self.view._sheet_rect()
        return ((point.x() - sheet.x()) / sheet.width(), (point.y() - sheet.y()) / sheet.height())

    def _point(self, spot):
        sheet = self.view._sheet_rect()
        return QPointF(sheet.x() + spot[0] * sheet.width(), sheet.y() + spot[1] * sheet.height())

    def _click(self, index, point):
        spot = self._spot(point)
        if self.panel.region is not None:
            if self.panel.input.isReadOnly():
                return
            # The regions are read again once the change is in.
            if self.finish(lambda: self._click_at(spot)):
                return
            if index != self.panel.region:
                self._close_field()
        elif self.group.active:
            if (self.panel.input.isReadOnly()
                    or (index,) == self.group.indices):
                return
            if self.finish(lambda: self._click_at(spot)):
                return
            self._close_group()
        self.pick(index, point)

    def _click_at(self, spot):
        point = self._point(spot)
        self.pick(self.view.element_at(point), point)

    def pick(self, index, point=None, hold=False):
        """Open a field for typing, or `hold` it as an object."""
        editor = self.panel
        if not 0 <= index < len(self.regions) or editor.input.isReadOnly():
            return
        if self.regions[index].get("object"):
            if not self.has_unapplied():
                self.select([index])
            return
        if index != editor.region:
            if self.has_unapplied():
                return
            self.lingers = False
            self._clear_group()
            self._drop_lift()
            self.view.select_text_region(index)
            editor.open_field(index, self.regions[index], self._families,
                              self.page_size, hold)
            self._wishes = []
            if hold:
                editor.input.picture, editor.input.picture_box = self._ghost(index)
            self._request("lift", index=index,
                               scale=editor.input.pixels_per_point() * self.page.devicePixelRatioF())
        elif not hold:
            self.command("edit")
        self._caret = None
        if not hold and point is None:
            editor.input.selectAll()
        elif not hold:
            editor.input.caret_at(point)
            # Placed again once the page's own font is there.
            self._caret = self._spot(point), editor.input.textCursor().position()

    def _ghost(self, index):
        """Something to drag until the field's own picture is there."""
        view = self.view
        rect = view.text_region_rect(index)
        x0, y0, x1, y1 = self._points(index)
        box = QRectF(x0, y0, x1 - x0, y1 - y0)
        if view._pixmap is None or rect is None:
            return None, box
        return view._pixmap.copy(
            rect.translated(-view._offset_x, -view._offset_y).toAlignedRect()), box

    def _points(self, index):
        width, height = self.page_size
        return tuple(value * size for value, size in
                     zip(self.regions[index]["box"], (width, height) * 2))

    def _outline(self, index):
        """The field along its own direction: its box is larger if it is turned."""
        frame = self.regions[index]["frame"]
        if abs(math.remainder(frame["angle"], 90)) < .01:
            x0, y0, x1, y1 = self._points(index)
            return QPolygonF(QRectF(x0, y0, x1 - x0, y1 - y0))
        along = QTransform().translate(*frame["origin"]).rotate(frame["angle"])
        return along.map(QPolygonF(QRectF(0, 0, frame["width"], frame["height"])))

    # ── several fields ───────────────────────────────────────────────────────

    def select(self, indices):
        """Hold these fields as objects, whether it is one or many."""
        indices = sorted({i for i in indices if 0 <= i < len(self.regions)})
        self._close_field()
        self._close_group()
        objects = [i for i in indices if self.regions[i].get("object")]
        if len(indices) == 1 and not objects:
            self.pick(indices[0], hold=True)
            return
        if not indices:
            return
        self.lingers = False
        self._clear_group()
        self.group.open(indices, [self._points(i) for i in indices], self.page_size,
                              resizable=True, texts={number: self._outline(i) for number, i in enumerate(indices)
                                     if i not in objects},
                              frame=self.regions[indices[0]]["matrix"] if len(indices) == 1 else None)
        self.group.pictures = [(*ghost, number) for number, i in enumerate(indices)
                                     if (ghost := self._ghost(i))[0]]
        self.panel.input.close_field()
        image = len(objects) == len(indices) == 1 and self.regions[indices[0]]["image"]
        self.panel.set_group(len(indices), len(objects), image)
        self.group.cropping = self.panel.crop.isChecked()
        self.view.setFocus()
        self._wishes = []
        self._request("lift", index=indices,
                           scale=self.group.pixels_per_point() * self.page.devicePixelRatioF())

    def _selected(self):
        if self.group.active:
            return self.group.indices
        return () if self.panel.region is None else (self.panel.region,)

    def _toggle(self, point):
        """Shift or Ctrl and a click: add a field to the selection or take it out."""
        if self.panel.input.isReadOnly():
            return
        spot = self._spot(point)

        def toggle(chosen):
            at = self._point(spot)
            self.select(set(chosen) ^ {self.view.element_at(at)})
        # Applying a draft numbers the fields anew.
        if not self.finish(lambda: toggle(self._written)):
            toggle(self._selected())

    def _select_area(self, area, add):
        def select(chosen):
            hits = self.view.text_regions_in(area)
            if hits or add:
                self.select((set(chosen) if add else set()) | set(hits))
        if self.panel.input.isReadOnly() or self.lingers:
            # Pressing the button had the last change applied. It is still on its way.
            self._then = lambda: select(self._written)
        elif not self.finish(lambda: select(self._written)):
            select(self._selected())

    def _clear_group(self):
        if self.view.text_drag is self.group:
            self.view.text_drag = None
        self.group.clear()
        if self.panel.group:
            self.panel.set_group(0)

    def _close_group(self):
        """Let go of the group, back where it is in the document."""
        if not self.group.active:
            return
        self._move_timer.stop()
        self.panel.crop.setChecked(False)
        shown = self.lift_shown
        self.group.reset()
        if shown:
            self.group.finish()
            self.panel.set_group(0)
        else:
            self._clear_group()
        self.panel.set_busy(False)
        self._drop_lift()
        self._hint()
        if shown:
            self.page._render()
            self._linger()

    def _turn_refused(self):
        self.panel.message(tr("So gedreht passt der Text nicht auf die Seite."))

    def _group_dragged(self, finished):
        if finished:
            self._apply(self._hold_written)
        else:
            self._move_timer.start(600)     # arrow keys: one change for a run of them

    def group_key(self, event):
        """Keys for the selected fields. Returns whether it was one of them."""
        copy, cut = (event.matches(key) for key in
                     (QKeySequence.StandardKey.Copy, QKeySequence.StandardKey.Cut))
        if self._pen.isChecked() and event.matches(QKeySequence.StandardKey.SelectAll):
            def action():
                if not self.panel.input.isReadOnly():
                    everything = lambda: self.select(range(len(self.regions)))
                    if not self.finish(everything):
                        everything()
        elif not self.group.active:
            return False
        elif event.key() in ARROWS:
            step = 10. if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.

            def action():
                if not self.panel.input.isReadOnly():
                    self.group.nudge(*(step * way for way in ARROWS[event.key()]))
        elif copy or cut or event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            def action():
                self.command("copy" if copy else "cut" if cut else "delete")
        else:
            return False
        if event.type() == QEvent.Type.KeyPress:
            action()
        event.accept()
        return True

    def _grab(self, index, point):
        """The pointer took hold of a field's edge, open or not, or of an object."""
        editor = self.panel
        if editor.input.isReadOnly():
            return
        if index != editor.region:
            spot = self._spot(point)

            def again():
                at = self._point(spot)
                self.pick(self.view.element_at(at), hold=True)
            if self.finish(again):
                return
            self.select([index])
        if self._selected() == (index,):
            held = self.group if self.group.active else editor.input
            held.begin_drag(point)
            self.view.text_drag = held

    def _menu_requested(self, index, point, where):
        if self.panel.input.isReadOnly():
            return
        if (index >= 0 and index not in self._selected()
                and not self.has_unapplied()):
            self.select([index])
        self._open_menu(where, self._spot(point))

    def _open_menu(self, where, spot=None):
        editor, menu = self.panel, QMenu(self.page)
        opened, names = bool(self._selected()) and editor.region != NEW, editor.names()
        if editor.region is not None and editor.input.editing:
            for label, name in ((tr("Ausschneiden"), "cut_text"), (tr("Kopieren"), "copy_text"),
                                (tr("Einfügen"), "paste_text")):
                action = menu.addAction(label)
                action.setEnabled(name == "paste_text" or editor.input.textCursor().hasSelection())
                action.triggered.connect(getattr(editor.input, name))
            menu.addAction(tr("Alles auswählen")).triggered.connect(editor.input.selectAll)
            menu.addSeparator()
        for name in ("cut", "copy", "delete"):
            action = menu.addAction(names[name])
            action.setEnabled(opened)
            action.triggered.connect(lambda _checked, name=name: self.command(name))
        if self.group.active:
            menu.addSeparator()
            if editor.objects == editor.group:
                for button in editor.object_buttons.values():
                    action = menu.addAction(button.toolTip())
                    action.setEnabled(button.isEnabled())
                    action.triggered.connect(lambda _checked, button=button: button.click())
            for title, name, buttons in (
                    (tr("Objekte ausrichten"), "align", editor.align_buttons),
                    (tr("Objekte anordnen"), "arrange", editor.arrange_buttons)):
                part = menu.addMenu(title)
                for what, label in editor.choices(name):
                    part.addAction(label).triggered.connect(buttons[what].click)
                part.setEnabled(any(button.isEnabled() for button in buttons.values()))
            menu.addSeparator()
        paste = menu.addAction(tr("Einfügen"))
        paste.setEnabled(copied_field() is not None)
        paste.triggered.connect(lambda: self._paste(spot))
        menu.exec(where)
        menu.deleteLater()

    def command(self, name):
        editor, chosen = self.panel, self._selected()
        if name in ("undo", "redo"):
            self.page.history(redo=name == "redo")
        elif editor.input.isReadOnly():
            return
        elif name in ("copy", "cut", "paste") and self.job is not None and chosen:
            self._wishes.append(name)      # the child is still taking the field off
        elif name == "paste":
            self._paste()
        elif not chosen:
            return
        elif editor.region == NEW and (name == "delete" or name == "hold" and not editor.has_draft()):
            self._discard_field()
        elif self.group.active and self._object_command(name):
            pass
        elif name == "edit":
            editor.set_editing(True)
            self._show_lift()
        elif name == "hold":
            if not self.finish(self._hold_written):
                editor.set_editing(False)
        elif name == "delete":
            self._move_timer.stop()
            editor.set_busy(True)
            self._request("edit", index=list(chosen), replacement="")
        elif self.lift is not None:
            art = self.lift["art"]
            if art is None:
                editor.message(tr("Diese Auswahl kann nicht kopiert werden."))
                return
            copy_field(os.path.join(self.lift["pending"].name, "field.pdf"), art,
                       "\n".join(self.regions[i]["text"] for i in chosen
                                 if self.regions[i]["text"]), self.key[0])
            if name == "cut":
                self.command("delete")

    def _object_command(self, name):
        """What the panel can do to images, drawings and several elements."""
        group, editor = self.group, self.panel
        what, _, how = name.partition("_")
        if what == "turn":
            group.turn(-90 if how == "left" else 90)
        elif what == "flip":
            group.flip(how == "across", how == "down")
        elif what == "align":
            if self.finish(lambda: (self._hold_written(), group.align(how))):
                return True
            group.align(how)
        elif name == "crop":
            if self.finish(self._hold_written):
                return True
            group.cropping = editor.crop.isChecked()
            self.view.update()
        elif what == "arrange" or name == "replace":
            if self.finish(lambda: (self._hold_written(), self._object_command(name))):
                return True
            change = {"arrange": how}
            if name == "replace":
                change = {"picture": self._choose_picture(tr("Bild ersetzen"))}
                if not change["picture"]:
                    return True
            editor.crop.setChecked(False)
            editor.set_busy(True)
            self._then = self._hold_written
            self._request("edit", index=list(group.indices), **change)
        else:
            return False
        return True

    # ── adding text and images ───────────────────────────────────────────────

    def _choose_picture(self, title):
        return QFileDialog.getOpenFileName(self.page, title, "", image_dialog_filter())[0]

    def _stop_adding(self):
        self._add_picture = None
        was, self.view.placing = self.view.placing, False
        for button in (self.panel.add_text, self.panel.add_image):
            button.setChecked(False)
        return was

    def _start_adding(self, kind):
        """The next click or drag on the page says where it goes."""
        editor = self.panel
        self._stop_adding()
        if (not kind or self.key is None or editor.input.isReadOnly()
                or self.finish(lambda: self._start_adding(kind))):
            return
        picture = self._choose_picture(tr("Bild hinzufügen")) if kind == "image" else None
        if kind == "image" and not picture:
            return
        self._close_field()
        self._close_group()
        self._add_picture = picture
        self.view.placing = True
        (editor.add_image if picture else editor.add_text).setChecked(True)
        editor.message(tr("Auf die Seite klicken oder einen Rahmen in der gewünschten Breite aufziehen."))

    def _add_at(self, area):
        picture = self._add_picture
        self._stop_adding()
        if self.key is None:
            return
        page_width, page_height = self.page_size
        area = QRectF(area.x() * page_width, area.y() * page_height,
                      area.width() * page_width, area.height() * page_height)
        drawn = area.width() * self.panel.input.canvas._sheet_rect().width() / page_width > 8
        if picture:
            self.panel.message(tr("Wird eingefügt …"))
            self.panel.input.setReadOnly(True)
            self._then = self._hold_written
            self._request("edit", picture=picture, add={
                "at": (area.x(), area.y()), "width": area.width() if drawn else None})
            return
        # As the text nearby looks, for it to belong to the page.
        near = min((region for region in self.regions if not region.get("object")),
                   default=None, key=lambda region: _distance(area.topLeft(), region["box"], self.page_size))
        if near is not None:
            _, family, bold, italic = near["runs"][0]
            size, ink = near["details"][0]
        else:
            family = next((name for name in ("Helvetica", "Arial", "Liberation Sans", "DejaVu Sans")
                           if name in self._families), self._families[0])
            size, ink, bold, italic = 12., 0, False, False
        top = area.y() if drawn else area.y() - size * .6
        top = max(0., min(top, page_height - size * 1.3))
        width = area.width() if drawn else page_width - area.x() - 4
        width = max(size, min(width, page_width - area.x()))
        self.lingers = False
        self.panel.open_field(NEW, {
            "text": "", "runs": [("", family, bold, italic)], "details": [(size, ink)],
            "style": {"align": "left", "leading": 1.15, "gap": 0., "indents": [], "fixed": drawn},
            "frame": {"origin": (area.x(), top), "angle": 0., "width": width if drawn else size * .5,
                      "height": max(size * 1.2, area.height() if drawn else 0),
                      "wrap": width, "baseline": size}},
            self._families, self.page_size)

    def _paste(self, spot=None):
        field = copied_field()
        if (field is None or not self._pen.isChecked() or self.key is None
                or self.job is not None and self._kind != "lift"):
            return
        if self.finish(lambda: self._paste(spot)):
            return
        boxes = [copied["box"] for copied in field.art["fields"]]
        x0, y0 = (min(box[i] for box in boxes) for i in (0, 1))
        x1, y1 = (max(box[i] for box in boxes) for i in (2, 3))
        width, height = self.page_size
        if spot is not None:
            x, y = spot[0] * width, spot[1] * height
        else:
            # Beside what it was copied from, and beside earlier copies.
            taken = [region["frame"]["origin"] for region in self.regions]
            first, step = boxes[0], 0
            while step < 20:
                x, y = x0 + 12 * step, y0 + 12 * step
                if not any(abs(a - first[0] - 12 * step) < 8 and abs(b - first[1] - 12 * step) < 8
                           for a, b in taken):
                    break
                step += 1
        x = max(0, min(x, width - (x1 - x0)))
        y = max(0, min(y, height - (y1 - y0)))
        self.panel.message(tr("Wird eingefügt …"))
        self._close_field()
        self._close_group()
        self.panel.input.setReadOnly(True)
        self._then = self._hold_written
        self._request("edit", paste={**field.art, "path": field.path, "at": (x, y)},
                           keep=field)

    # ── what the view shows meanwhile ────────────────────────────────────────

    def _show_lift(self):
        """Show the page without the open field, if that is ready."""
        if self.lift is not None and not self.lift_shown:
            self.page.keep_picture()
            self.lift_shown = True
            self.page._render()

    def _drop_lift(self):
        lift, self.lift = self.lift, None
        if lift is None:
            return
        path = self._lift_source(lift)[0]
        if self.lift_shown:
            self.page.keep_picture()
            self.lift_shown = False
        release(path)
        _FullPageCache.evict_tab(path)

    def lifted_page(self):
        """The page without what is open, as (file, index, rotation)."""
        return self._lift_source(self.lift)

    def _lift_source(self, lift):
        return os.path.join(lift["pending"].name, "page.pdf"), 0, self.key[1][2]

    def _repainted(self):
        if not self.page.picture_is_current():
            return
        if self.lingers:
            self._end_linger()
        elif self.lift_shown and self.group.active:
            if not self.group.text_shown:
                self.group.text_shown = True
                self.view.update()
        elif self.lift_shown and not self.panel.input.text_shown:
            self.panel.input.text_shown = True
            self.panel.input.place()

    def _linger(self):
        """Keep the text in view until the page itself shows it."""
        self.lingers = True
        self._linger_timer.start(1500)      # a page that cannot be drawn
        if self.page.picture_is_current():
            self._end_linger()

    def _end_linger(self):
        self._linger_timer.stop()
        if not self.lingers:
            return
        self.lingers = False
        if self.panel.region is None:
            self.panel.input.close_field()
        if self.group.lingers:
            self.group.clear()
        then, self._then = self._then, None
        if then is not None:
            QTimer.singleShot(0, lambda: None if sip.isdeleted(self) else then())

    def _close_field(self):
        if self.panel.region is None:
            return
        self._move_timer.stop()
        shown = self.lift_shown
        self.panel.close_field(linger=shown)
        self.view.select_text_region(-1)
        self.view.setFocus()
        self._drop_lift()
        self._hint()
        if shown:
            self.page._render()
            self._linger()

    def _discard_field(self):
        self._close_field()
        self.panel.input.close_field()

    def _hold_written(self):
        """Keep hold of the fields just written, to go on moving them."""
        self.select(self._written)

    # ── the child process ────────────────────────────────────────────────────

    def _field_dragged(self, finished):
        editor = self.panel
        if editor.input.editing:
            return                  # part of the draft
        if finished:
            self._apply(self._hold_written)
        elif self.view.text_drag is None and editor.input._press is None:
            self._move_timer.start(600)     # arrow keys: one change for a run of them

    def _apply(self, then=None):
        editor = self.panel
        self._move_timer.stop()
        if not self.has_draft() or editor.input.isReadOnly():
            return
        self._then = then
        if self.group.active:
            editor.set_busy(True)
            self._request("edit", index=list(self.group.indices),
                               place=self.group.place())
            return
        changes = editor.request()
        editor.set_busy(True)
        self._request("edit", index=None if editor.region == NEW else editor.region, **changes)

    def _commit(self, result):
        uid, source, _ = self.key
        try:
            path = keep_edited_page(result["pending"], source)
        except OSError:
            self._failed(tr("Textbearbeitung fehlgeschlagen."))
            return
        self.panel.close_field(linger=True)
        if self.group.active:
            if not self.group.moved():
                self.group.pictures = []      # deleted
            self.group.finish()
            self.panel.set_group(0)
        self.view.setFocus()
        self._drop_lift()
        self.page.keep_picture()
        # The child has read the new page already, so it is not scanned again.
        source = path, 0, source[2]
        self.key = uid, source, document_revision(path)
        self._written = result["fields"]
        # Undo and Redo report through the tab's state. The regions have to
        # belong to the new page by then.
        self.page.put_changed_page(uid, path)
        if self.key == self.current_key():
            self._show_regions(result["scan"])
            self._linger()

    def _failed(self, message, lifting=False):
        self._then = None
        editor = self.panel
        if self.group.active:
            self._close_group()
        elif lifting:
            self._discard_field()
        elif editor.region is not None:
            editor.set_busy(False)
        else:
            editor.input.setReadOnly(False)
        if editor.region is not None and not editor.input.editing:
            # The field goes back to where it is in the document.
            self._discard_field()
        editor.message(message)

    def _request(self, kind, **request):
        if self.job is None:
            self._run_job(kind, **request)
            return
        self._queue = kind, request
        if self._kind == "lift":
            self._generation += 1      # its result is no longer wanted
            self.job.cancel()

    def _run_job(self, kind, **request):
        source = self.key[1]
        model = self.page.model
        generation = self._generation
        key = self.key
        index = request.get("index")
        if isinstance(index, int):
            index = [index]
        fields, objects = None, []
        if index is not None:
            texts = sum(not region.get("object") for region in self.regions)
            fields = [i for i in index if i < texts]
            objects = [(i - texts, self.regions[i]["key"]) for i in index if i >= texts]
        expected = [self.regions[i]["text"] for i in fields or ()]

        def current():
            return (not sip.isdeleted(self) and self._generation == generation
                    and self.page.model is model
                    and self.current_key() == key)

        def finish():
            if sip.isdeleted(self):
                return
            self.job = None
            wishes, self._wishes = self._wishes, []
            for name in wishes:
                self.command(name)
            if self.job is not None:
                return
            queued, self._queue = self._queue, None
            if queued is not None and self.current_key() == key:
                self._run_job(queued[0], **queued[1])
            else:
                self.sync()

        def failed(_exc):
            if current():
                self._failed(tr("Textbearbeitung fehlgeschlagen."), kind == "lift")

        def done(result):
            if not current():
                return
            status = result["status"]
            if status == "ready":
                self._show_regions(result)
            elif status == "lifted":
                self._lifted(result)
            elif status == "edited":
                self._commit(result)
            else:
                self._failed({
                    "unsupported": tr("Dieser PDF-Text kann nicht sicher ersetzt werden.") if not objects
                                   else tr("Diese Auswahl kann nicht sicher geändert werden."),
                    "face": tr("Schriftschnitt nicht verfügbar oder nicht einbettbar. Andere Schriftart wählen."),
                    "characters": tr("Für einige Zeichen fehlt eine passende Schrift."),
                    "too-long": tr("Der Ersatztext passt nicht in den verfügbaren Platz."),
                    "missing": tr("Für die Textbearbeitung fehlt PyMuPDF."),
                }[status], kind == "lift")

        def work(task):
            return run_text_edit(
                task, source, fields, request.get("replacement"), expected,
                size=request.get("scale"), formats=request.get("formats"),
                place=request.get("place"), lift=kind == "lift", paste=request.get("paste"),
                objects=objects, style=request.get("style"), add=request.get("add"),
                arrange=request.get("arrange"), picture=request.get("picture"))

        self._kind = kind
        self.job = submit_with_unlocked_sources(
            submit, work, [source[0]], owner=owning_tab(self.page) or self.page, name="edit-pdf-text",
            on_done=done, on_error=failed, on_finished=finish)

    def _lifted(self, result):
        editor, group = self.panel, self.group
        if group.active:
            self.lift = result
            if result["art"] is not None:
                folder = result["pending"].name
                # The child draws objects first, for the text to lie on them.
                isolated = [bool(self.regions[i].get("object")) for i in group.indices]
                numbers = sorted(range(len(isolated)), key=lambda number: not isolated[number])
                group.pictures = [
                    (QPixmap(os.path.join(folder, field["picture"])),
                     QRectF(QPointF(*field["box"][:2]), QPointF(*field["box"][2:])), number)
                    for number, field in zip(numbers, result["art"]["fields"])]
            if group.moved() or self.view.text_drag is group:
                self._show_lift()
            return
        if editor.region is None:
            return
        self.lift = result
        editor.lifted(result["layout"], result["fonts"], result["art"], result["pending"].name)
        if self._caret is not None:
            spot, position = self._caret
            cursor = editor.input.textCursor()
            if (not cursor.hasSelection() and cursor.position() == position
                    and not editor.input.document().isUndoAvailable()):
                editor.input.caret_at(self._point(spot))
        if editor.input.editing or editor.moved() or self.view.text_drag:
            self._show_lift()

    # ── undo and redo ────────────────────────────────────────────────────────

    def step(self, redo):
        """Undo or redo in what is open. False if it is the page's turn."""
        panel, field = self.panel, self.panel.input
        if self.group.active:
            if field.isReadOnly():
                return True
            moved = self.group.moved()
            self._close_group()
            if moved:
                return True
        if panel.region is not None:
            if field.isReadOnly():
                return True
            document = field.document()
            if panel.region == NEW and not panel.has_draft():
                self._discard_field()
                return True
            if document.isRedoAvailable() if redo else document.isUndoAvailable():
                (field.redo if redo else field.undo)()
                return True
            if panel.has_draft():
                return True
            self._discard_field()
        return False

    def history_state(self):
        """(can undo, can redo) in what is open, or None if it is the page's turn."""
        field = self.panel.input
        if self.group.active and field.isReadOnly():
            return False, False
        if self.panel.region is not None:
            if field.isReadOnly():
                return False, False
            draft = field.document()
            if draft.isUndoAvailable() or draft.isRedoAvailable() or self.panel.has_draft():
                return draft.isUndoAvailable(), draft.isRedoAvailable()
        return None
