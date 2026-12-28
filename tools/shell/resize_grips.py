"""
The edges and corners a frameless window is stretched by.

Trimwerk draws its own title row, so the desktop puts no frame around the window
and nothing was left to take hold of. Thin widgets along the border hand the
drag to the window system, the only one allowed to resize a window on Wayland.
"""
from PyQt6.QtCore import QEvent, QObject, QRect, Qt
from PyQt6.QtWidgets import QWidget

EDGE = 5
CORNER = 10

_L, _R = Qt.Edge.LeftEdge, Qt.Edge.RightEdge
_T, _B = Qt.Edge.TopEdge, Qt.Edge.BottomEdge


class _Grip(QWidget):
    def __init__(self, window, edges, cursor):
        super().__init__(window)
        self.edges = edges
        self.setCursor(cursor)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        handle = self.window().windowHandle()
        if handle is not None:
            handle.startSystemResize(self.edges)


class ResizeGrips(QObject):
    """Keeps the eight grips on the border of `window` and above its content."""

    def __init__(self, window):
        super().__init__(window)
        cursors = Qt.CursorShape
        self.grips = [_Grip(window, edges, cursor) for edges, cursor in (
            (_L, cursors.SizeHorCursor), (_R, cursors.SizeHorCursor),
            (_T, cursors.SizeVerCursor), (_B, cursors.SizeVerCursor),
            (_T | _L, cursors.SizeFDiagCursor), (_B | _R, cursors.SizeFDiagCursor),
            (_T | _R, cursors.SizeBDiagCursor), (_B | _L, cursors.SizeBDiagCursor))]
        window.installEventFilter(self)
        self._place()

    def eventFilter(self, window, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show,
                            QEvent.Type.WindowStateChange):
            self._place()
        return False

    def _place(self):
        window = self.parent()
        width, height = window.width(), window.height()
        # A window that fills the screen has no size of its own to drag.
        fixed = window.isMaximized() or window.isFullScreen()
        for grip in self.grips:
            edges = grip.edges
            corner = bool(edges & (_L | _R)) and bool(edges & (_T | _B))
            size = CORNER if corner else EDGE
            x = 0 if edges & _L else width - size if edges & _R else CORNER
            y = 0 if edges & _T else height - size if edges & _B else CORNER
            w = size if edges & (_L | _R) else width - 2 * CORNER
            h = size if edges & (_T | _B) else height - 2 * CORNER
            grip.setGeometry(QRect(x, y, w, h))
            grip.setVisible(not fixed)
            grip.raise_()
