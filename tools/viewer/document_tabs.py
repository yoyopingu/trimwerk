"""The document selector and document pages share a model but occupy different rows."""

from PyQt6.QtCore import (QEasingCurve, QEvent, QPointF, QRectF, QSignalBlocker, QSize,
                          Qt, QVariantAnimation, pyqtSignal)
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (QHBoxLayout, QSizePolicy, QStackedWidget,
                             QStyle, QTabBar, QToolButton, QVBoxLayout, QWidget)
from tools.controls import IconButton
from tools.i18n import key_text, tr
from tools.icons import icon
from tools.theme import _TV, _register_themed

TAB_HEIGHT = 36
TAB_WIDTH = 268
# Below this a name cannot be read any more; the strip scrolls instead.
TAB_MIN, TAB_MIN_CURRENT = 84, 150
# From here on only the tab in front keeps its cross: the others need the room
# for their names. A middle click still closes them.
MANY_TABS = 7


class _DocumentTabBar(QTabBar):
    """The tabs share the room there is, the one in front keeping more of it."""

    def __init__(self):
        super().__init__()
        self._room = TAB_WIDTH
        self.setIconSize(QSize(26, 20))
        self.currentChanged.connect(self.share_room)

    def set_room(self, width):
        if width != self._room:
            self._room = width
            self.share_room()

    def share_room(self, *_):
        for index in range(self.count()):
            close = self.tabButton(index, QTabBar.ButtonPosition.RightSide)
            if close is not None:
                close.setVisible(self.count() < MANY_TABS or index == self.currentIndex())
        # The setter lays the tabs out again; Qt has no other public way to it.
        self.setElideMode(self.elideMode())
        self.updateGeometry()

    def tabSizeHint(self, index):
        count = max(1, self.count())
        width = min(TAB_WIDTH, self._room // count)
        if count > 1 and width < TAB_WIDTH:
            front = max(TAB_MIN_CURRENT, width)
            width = front if index == self.currentIndex() else (self._room - front) // (count - 1)
        return QSize(max(TAB_MIN, width), TAB_HEIGHT)

    def minimumTabSizeHint(self, index):
        return self.tabSizeHint(index)

    def initStyleOption(self, option, index):
        """Names start beside the small page. The style only knows how to centre
        them, so a short one is filled up with blanks to the width it has."""
        super().initStyleOption(option, index)
        metrics = option.fontMetrics
        close = self.tabButton(index, QTabBar.ButtonPosition.RightSide)
        room = (self.tabRect(index).width() - 42 - option.iconSize.width()
                - (close.width() if close is not None and not close.isHidden() else 0))
        name = metrics.elidedText(self.tabText(index), self.elideMode(), max(0, room))
        spare = room - metrics.horizontalAdvance(name)
        blank = metrics.horizontalAdvance("\u00a0") or 1
        option.text = "\u2002" + name + "\u00a0" * max(0, int(spare / blank)) + "\u200b"

    def _dragged(self):
        """While a tab is dragged Qt shows a picture of it in a child of its own."""
        return any(child.metaObject().className() == "QMovableTabWidget" and child.isVisible()
                   for child in self.children() if isinstance(child, QWidget))

    def paintEvent(self, event):
        super().paintEvent(event)
        index = self.currentIndex()
        if index < 0 or self._dragged():
            return
        # The tab in front runs out into the toolbar below it.
        rect, bend = QRectF(self.tabRect(index)), 10
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_TV["panel"]))
        for corner, outward in ((rect.left(), -1), (rect.right(), 1)):
            foot = QPainterPath(QPointF(corner, rect.bottom()))
            foot.lineTo(corner + outward * bend, rect.bottom())
            foot.quadTo(corner, rect.bottom(), corner, rect.bottom() - bend)
            foot.closeSubpath()
            painter.drawPath(foot)
        painter.end()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            index = self.tabAt(event.position().toPoint())
            if index >= 0:
                self.tabCloseRequested.emit(index)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _TabDropPreview(QWidget):
    """Paint the prospective tab above the strip without changing its layout."""

    def __init__(self, strip):
        super().__init__(strip)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self._motion = QVariantAnimation(self)
        self._motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._motion.valueChanged.connect(self._redraw)
        self._motion.finished.connect(self._finish)
        self._opacity = 0.0
        self._dock = None
        self.hide()

    def follow(self, x, marker, label):
        if self._dock is not None:
            self.reset()
        self.setGeometry(self.parentWidget().rect())
        self._x, self._marker, self._label = x, marker, label
        self.raise_()
        self.show()
        if self._motion.endValue() != 1.0:
            self._animate(1.0, 150)
        self.update()

    def dismiss(self, dock=None):
        if self.isHidden() or (dock is None and self._motion.endValue() == 0.0):
            return
        self._dock = dock
        self._animate(0.0, 220 if dock is not None else 110)

    def reset(self):
        self._motion.stop()
        self._dock = None
        self._opacity = 0.0
        self._motion.setEndValue(0.0)
        self.hide()

    def _animate(self, target, duration):
        self._motion.stop()
        hint = self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration)
        self._motion.setDuration(min(duration, max(0, hint)))
        self._motion.setStartValue(self._opacity)
        self._motion.setEndValue(target)
        self._motion.start()

    def _redraw(self, opacity):
        self._opacity = opacity
        self.update()

    def _finish(self):
        if self._motion.endValue() == 0.0:
            self.reset()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self._opacity)
        accent = QColor(_TV["acc"])
        if self._dock is None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawRoundedRect(QRectF(self._marker - 1, 3, 3, self.height() - 6), 1.5, 1.5)

        font = painter.font()
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        width = min(self.width() - 8,
                    max(114, painter.fontMetrics().horizontalAdvance(self._label) + 32))
        left = max(4.0, min(self._x - width / 2, self.width() - width - 4))
        rect = QRectF(left, 4 + 5 * (1 - self._opacity), width, self.height() - 9)
        if self._dock is not None:
            progress = 1 - self._opacity
            center = rect.center() + (QPointF(self._dock.center()) - rect.center()) * progress
            rect.setWidth(width + (self._dock.width() - width) * progress)
            rect.setHeight(rect.height() + (self._dock.height() - 5 - rect.height()) * progress)
            rect.moveCenter(center)
        painter.setPen(QPen(accent, 1.3))
        painter.setBrush(QColor(_TV["panel_bg"]))
        painter.drawRoundedRect(rect, 7, 7)
        painter.setPen(accent)
        centre = rect.left() + 15
        y = rect.center().y()
        painter.drawLine(QPointF(centre - 3, y), QPointF(centre + 3, y))
        painter.drawLine(QPointF(centre, y - 3), QPointF(centre, y + 3))
        painter.setPen(QColor(_TV["text"]))
        text = painter.fontMetrics().elidedText(
            self._label, Qt.TextElideMode.ElideRight, max(0, int(rect.width() - 32)))
        painter.drawText(rect.adjusted(24, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter, text)


class DocumentTabs(QWidget):
    currentChanged = pyqtSignal(int)
    tabCloseRequested = pyqtSignal(int)
    openRequested = pyqtSignal()

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # The main window puts this strip into its title row; without one it
        # stays above the pages.
        self.strip = strip = QWidget()
        strip.setObjectName("documentTabStrip")
        strip.installEventFilter(self)
        strip.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        # Reserve a row even before opening the first file. A layout measured
        # with an empty bar otherwise has a zero-height size hint until Qt
        # happens to invalidate the strip again.
        strip.setMinimumHeight(TAB_HEIGHT)
        self._row = row = QHBoxLayout(strip)
        # Room for the foot of the first tab.
        row.setContentsMargins(10, 0, 0, 0)
        row.setSpacing(6)
        self._bar = _DocumentTabBar()
        self._bar.setObjectName("documentTabBar")
        self._bar.setMovable(True)
        self._bar.setExpanding(False)
        self._bar.setElideMode(Qt.TextElideMode.ElideMiddle)
        self._bar.setUsesScrollButtons(True)
        self._bar.setDocumentMode(True)
        self._bar.setDrawBase(False)
        row.addWidget(self._bar, 0, Qt.AlignmentFlag.AlignBottom)
        # Give the plus its own space after the tab bar, including when
        # overflow arrows take up the bar's trailing edge.
        self._open_button = IconButton("plus", tr("Datei öffnen"), size=28, sign_size=14)
        self._open_button.setObjectName("documentTabOpen")
        self._open_button.setToolTip(tr("Datei öffnen") + f"  ({key_text('Ctrl+O')})")
        self._open_button.clicked.connect(self.openRequested)
        row.addWidget(self._open_button, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch()
        layout.addWidget(strip)
        self._sync_open_button()
        self._drop_preview = _TabDropPreview(strip)
        self.pages = QStackedWidget()
        self.pages.setObjectName("documentPages")
        layout.addWidget(self.pages, 1)

        self._bar.currentChanged.connect(self._select_page)
        self._bar.tabCloseRequested.connect(self.tabCloseRequested)
        _register_themed(self)

    def eventFilter(self, obj, event):
        if obj is self.strip and event.type() == QEvent.Type.Resize:
            self._share_room()
        return super().eventFilter(obj, event)

    def _share_room(self):
        margins = self._row.contentsMargins()
        self._bar.set_room(self.strip.width() - margins.left() - margins.right()
                           - self._row.spacing() - self._open_button.width())

    def _apply_theme(self):
        # The crosses are drawn in the colours of the theme.
        self._bar.update()
        self._open_button.update()

    def set_workspace(self, workspace):
        """A main window can put the pages in its preview stack below the strip."""
        self.layout().addWidget(workspace, 1)

    def tabBar(self):
        return self._bar

    def _sync_open_button(self):
        # An empty QTabBar can still reserve space for its scroll buttons.
        self._bar.setVisible(self.count() > 0)

    def drop_position(self, x):
        """Resolve a strip coordinate against the visible native tab slots."""
        bar = self._bar
        left = bar.x()
        right = left + bar.width()
        # Overflow arrows can cover parts of the first/last visible tab.
        for button in bar.findChildren(QToolButton):
            if button.isVisible():
                if button.x() < bar.width() / 2:
                    left = max(left, bar.x() + button.geometry().right() + 1)
                else:
                    right = min(right, bar.x() + button.x())
        left = min(left, right)

        index, marker = self.count(), left
        for i in range(self.count()):
            rect = bar.tabRect(i).translated(bar.x(), 0)
            if rect.right() < left:
                continue
            if rect.left() >= right:
                return i, marker
            visible_left = max(left, rect.left())
            visible_right = min(right, rect.right() + 1)
            if x < (visible_left + visible_right) / 2:
                return i, visible_left
            marker = visible_right
        return index, marker

    def show_drop_preview(self, x, label):
        _, marker = self.drop_position(x)
        self._drop_preview.follow(x, marker, label)

    def dismiss_drop_preview(self, page=None):
        index = self.indexOf(page) if page is not None else -1
        dock = (self._bar.tabRect(index).translated(self._bar.pos())
                if index >= 0 else None)
        self._drop_preview.dismiss(dock)

    def addTab(self, page, title, *, index=None):
        self.pages.addWidget(page)
        # QTabBar selects the first tab during insertion. Finish associating
        # it with its page before publishing the new selection.
        with QSignalBlocker(self._bar):
            index = self._bar.insertTab(self.count() if index is None else index, title)
            self._bar.setTabData(index, page)
            close = IconButton("x", tr("Tab schließen"), size=22, sign_size=14)
            close.setObjectName("documentTabClose")
            close.clicked.connect(lambda: self._close_clicked(page))
            self._bar.setTabButton(index, QTabBar.ButtonPosition.RightSide, close)
            self._bar.share_room()
        if self._bar.count() == 1:
            self._sync_open_button()
            self._select_page(index)
        return index

    def removeTab(self, index):
        page = self.widget(index)
        if page is not None:
            self.pages.removeWidget(page)
            self._bar.removeTab(index)
            self._bar.share_room()
            if not self.count():
                self._sync_open_button()

    def _close_clicked(self, page):
        index = self.indexOf(page)
        if index >= 0:
            self._bar.tabCloseRequested.emit(index)

    def set_tab_picture(self, page, image, unsaved):
        """The small page in front of the name, and a dot for unsaved changes."""
        index = self.indexOf(page)
        if index < 0:
            return
        ratio = self.devicePixelRatioF()
        width = 26 if unsaved else 14
        picture = QPixmap(round(width * ratio), round(20 * ratio))
        picture.setDevicePixelRatio(ratio)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing
                               | QPainter.RenderHint.SmoothPixmapTransform)
        sheet = QRectF(0.5, 0.5, 13, 19)
        if image is not None and not image.isNull():
            size = image.size().toSizeF().scaled(sheet.size(), Qt.AspectRatioMode.KeepAspectRatio)
            sheet = QRectF(sheet.center() - QPointF(size.width(), size.height()) / 2, size)
            painter.drawImage(sheet, image)
        else:
            painter.fillRect(sheet, QColor("white"))
        painter.setPen(QPen(QColor(0, 0, 0, 60), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(sheet)
        if unsaved:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(_TV["acc"]))
            painter.drawEllipse(QRectF(19, 6.5, 7, 7))
        painter.end()
        self._bar.setTabIcon(index, QIcon(picture))

    def set_tab_sign(self, page, sign):
        """An icon instead, for a tab that holds no document."""
        index = self.indexOf(page)
        if index >= 0:
            self._bar.setTabIcon(index, icon(sign))

    def count(self):
        return self._bar.count()

    def widget(self, index):
        # QTabBar moves the data along with the label when a tab is dragged.
        # Keep the document mounted in the preview stack throughout the drag.
        return self._bar.tabData(index)

    def indexOf(self, page):
        return next((i for i in range(self.count()) if self.widget(i) is page), -1)

    def currentIndex(self):
        return self._bar.currentIndex()

    def currentWidget(self):
        return self.widget(self.currentIndex())

    def setCurrentIndex(self, index):
        self._bar.setCurrentIndex(index)

    def setCurrentWidget(self, page):
        self.setCurrentIndex(self.indexOf(page))

    def tabText(self, index):
        return self._bar.tabText(index)

    def setTabText(self, index, text):
        self._bar.setTabText(index, text)

    def setTabToolTip(self, index, text):
        self._bar.setTabToolTip(index, text)

    def _select_page(self, index):
        current = self.widget(index)
        if current is not None:
            self.pages.setCurrentWidget(current)
        self.currentChanged.emit(index)
