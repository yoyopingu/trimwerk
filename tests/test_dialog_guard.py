"""Headless tests must answer Qt's blocking dialogs explicitly."""
from unittest.mock import patch

from tests.support import _app  # noqa: F401 — set up the offscreen app and guard
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QDialog, QFileDialog, QInputDialog, QMessageBox


def _assert_guard(method, name, *args, **kwargs):
    try:
        method(*args, **kwargs)
    except AssertionError as exc:
        assert f"{name} called without explicit patch in test:" in str(exc)
        return str(exc)
    raise AssertionError(f"{name} did not fail fast")


def test_unpatched_static_dialogs_report_the_method_and_arguments():
    error = _assert_guard(QFileDialog.getSaveFileName, "QFileDialog.getSaveFileName",
                          None, caption="Save proof")
    assert "args=(None,)" in error and "kwargs={'caption': 'Save proof'}" in error
    _assert_guard(QInputDialog.getInt, "QInputDialog.getInt", None, "Export", "DPI")
    _assert_guard(QMessageBox.question, "QMessageBox.question", None, "Export", "Replace?")


def test_instance_exec_guard_is_limited_to_native_dialog_classes():
    for dialog in (QFileDialog, QInputDialog, QMessageBox):
        instance = dialog()
        assert type(instance).exec is not QDialog.exec
        _assert_guard(instance.exec, f"{dialog.__name__}.exec")
    custom = QDialog()
    QTimer.singleShot(0, custom.accept)
    assert custom.exec() == QDialog.DialogCode.Accepted


def test_explicit_dialog_mocks_override_then_restore_guard():
    original = QFileDialog.getSaveFileName
    with patch.object(QFileDialog, "getSaveFileName", return_value=("proof.pdf", "PDF")) as picker:
        assert QFileDialog.getSaveFileName(None, "Save proof") == ("proof.pdf", "PDF")
        picker.assert_called_once_with(None, "Save proof")
    assert QFileDialog.getSaveFileName is original
