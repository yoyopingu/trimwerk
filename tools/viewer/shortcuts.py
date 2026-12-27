"""
The clipboard/undo keys a thumbnail grid answers to.

Both "Seiten verwalten" (ManagePanel) and the merge preview (MergeOrderWidget)
show a grid of cards and take the same keyboard: Ctrl+A/C/V/X/Z/Y/D, Delete and
Backspace, and the arrows, Home and End to select. Pages also turn with Ctrl+R
and Ctrl+Shift+R. Each used to carry its own QApplication-wide event filter for this —
same key set, same ShortcutOverride-then-KeyPress dance, same modal-dialog and
text-field guards, differing only in which methods the keys called. One class
now, parameterized by the six actions and the grid it selects on.
"""
from PyQt6.QtCore import QObject, Qt, QEvent
from PyQt6.QtWidgets import (QAbstractButton, QAbstractSlider, QAbstractSpinBox, QApplication,
                             QComboBox, QLineEdit, QPlainTextEdit, QTextEdit)

_MOVES = (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
          Qt.Key.Key_Home, Qt.Key.Key_End)


def _action_for_key(event):
    """Use exactly the same key combinations for override and execution."""
    # The number pad's Del is the same key.
    key, mods = event.key(), event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
    ctrl = Qt.KeyboardModifier.ControlModifier
    shift = Qt.KeyboardModifier.ShiftModifier
    if key in _MOVES and mods in (Qt.KeyboardModifier.NoModifier, shift):
        return 'move'
    if key == Qt.Key.Key_R and mods in (ctrl, ctrl | shift):
        return 'rotate'
    if mods == Qt.KeyboardModifier.NoModifier:
        return 'delete' if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) else None
    if mods == ctrl | shift and key == Qt.Key.Key_Z:
        return 'redo'
    if mods != ctrl:
        return None
    return {Qt.Key.Key_A: 'select_all', Qt.Key.Key_D: 'deselect_all',
            Qt.Key.Key_C: 'copy', Qt.Key.Key_X: 'cut', Qt.Key.Key_V: 'paste',
            Qt.Key.Key_Z: 'undo', Qt.Key.Key_Y: 'redo'}.get(key)


class ThumbGridShortcutFilter(QObject):
    """App-level Ctrl+A/C/V/X/Z/Y/D and Delete/Backspace for one grid view.

    `is_live` is called with no arguments and decides whether this filter's
    owner is the thing that should answer right now — visible, and for the
    merge view, not mid-operation. `grid` needs select_all()/deselect_all() and
    move_selection(); one that can turn its cards has rotate_selected().
    `delete`/`copy`/`cut`/`paste`/`undo`/`redo` are the plain callables an
    accepted key runs.
    """

    def __init__(self, is_live, grid, delete, copy, cut, paste, undo, redo,
                 parent=None):
        super().__init__(parent)
        self._is_live = is_live
        self._grid    = grid
        self._delete, self._copy, self._cut = delete, copy, cut
        self._paste, self._undo, self._redo = paste, undo, redo

    def eventFilter(self, obj, event):
        # Never intercept while a dialog or a menu is open — it owns the keys.
        if (QApplication.activeModalWidget() is not None
                or QApplication.activePopupWidget() is not None):
            return False
        t = event.type()
        if t not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) or not self._is_live():
            return False
        focused = QApplication.focusWidget()
        if isinstance(focused, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox)):
            return False
        action = _action_for_key(event)
        if (action is None or action == 'rotate' and not hasattr(self._grid, 'rotate_selected')
                or action == 'move' and isinstance(
                    focused, (QAbstractButton, QComboBox, QAbstractSlider))):
            return False

        # Claim ShortcutOverride so widgets don't eat our Ctrl combos.
        # MUST use accept()+return False (not return True) so Qt still dispatches
        # the subsequent KeyPress — return True eats the event entirely.
        if t == QEvent.Type.ShortcutOverride:
            if action not in ('delete', 'move'):
                event.accept()
            # Delete/Backspace need no override — Qt only routes a key through
            # ShortcutOverride when something has registered it as a shortcut,
            # and neither is one anywhere in this app. Ctrl+P is deliberately
            # not handled here either: it is a global QShortcut at
            # PdfViewerWidget level, and claiming it here would stop that
            # shortcut from firing while a grid is visible.
            return False

        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if action == 'move':
            self._grid.move_selection(event.key(), shift)
        elif action == 'rotate':
            self._grid.rotate_selected(270 if shift else 90)
        elif action in ('select_all', 'deselect_all'):
            getattr(self._grid, action)()
        else:
            getattr(self, '_' + action)()
        return True
