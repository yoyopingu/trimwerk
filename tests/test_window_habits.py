"""What people expect of a desktop program's window."""
import os
from unittest.mock import patch

from tests.support import _TMP, _app

from PyQt6.QtCore import Qt
from pypdf import PdfWriter

from tools.shell.settings import AppSettings
from tools.shell.window import MainWindow


def _pdf(name):
    path = os.path.join(_TMP, name)
    writer = PdfWriter()
    writer.add_blank_page(595, 842)
    writer.write(path)
    return path


def _shut(window):
    window.close()
    window.deleteLater()


def test_the_title_names_the_document_in_front():
    window = MainWindow()
    try:
        assert window.windowTitle() == "Trimwerk"
        window.viewer.open_file(_pdf("eins.pdf"))
        window.viewer.open_file(_pdf("zwei.pdf"))
        assert window.windowTitle() == "zwei.pdf — Trimwerk"
        window.viewer.tabs.setCurrentIndex(0)
        assert window.windowTitle() == "eins.pdf — Trimwerk"
    finally:
        _shut(window)


def test_opened_files_are_offered_again():
    AppSettings.get().clear_recent_files()
    window = MainWindow()
    try:
        first, second = _pdf("alt & neu.pdf"), _pdf("neu.pdf")
        window.viewer.open_file(first)
        window.viewer.open_file(second)
        assert AppSettings.get().recent_files() == [second, first]
        menu = window._title_bar.recent_menu
        menu.aboutToShow.emit()
        assert [a.text() for a in menu.actions()][:2] == ["neu.pdf", "alt && neu.pdf"]
    finally:
        _shut(window)


def test_a_file_that_is_not_there_is_reported_in_a_tab():
    from tools.viewer.waiting import WaitingTab

    window = MainWindow()
    try:
        window.open_missing([os.path.join(_TMP, "gibt-es-nicht.pdf")])
        assert isinstance(window.viewer.tabs.currentWidget(), WaitingTab)
    finally:
        _shut(window)


def test_the_window_comes_back_as_it_was_left():
    window = MainWindow()
    window.show()
    window.resize(800, 700)
    _app.processEvents()
    _shut(window)
    again = MainWindow()
    try:
        assert (again.width(), again.height()) == (800, 700), again.size()
    finally:
        _shut(again)
        AppSettings.get().set_window_geometry(b"")


def test_full_screen_and_the_maximize_button():
    window = MainWindow()
    try:
        window.show()
        button = window._title_bar.max_button
        window.showMaximized()
        _app.processEvents()
        assert button._sign == "restore"
        window.toggle_full_screen()
        _app.processEvents()
        assert window.isFullScreen()
        window.toggle_full_screen()
        _app.processEvents()
        assert window.isMaximized() and not window.isFullScreen()
        window.showNormal()
        _app.processEvents()
        assert button._sign == "max"
        assert not window.windowState() & Qt.WindowState.WindowFullScreen
    finally:
        _shut(window)
        AppSettings.get().set_window_geometry(b"")


def test_closing_asks_while_an_export_is_running():
    class Running:
        is_finished = False

        def cancel(self):
            pass

    window = MainWindow()
    try:
        window.show()
        window.viewer.open_file(_pdf("export.pdf"))
        window.viewer.tabs.currentWidget()._export_job = Running()
        with patch("tools.viewer.panel.ask", return_value="") as asked:
            assert not window.close()
            window.viewer._close_tab(0)
        assert asked.call_count == 2 and window.viewer.tabs.count() == 1
        with patch("tools.viewer.panel.ask", return_value="stop"):
            assert window.close()
    finally:
        window.deleteLater()
