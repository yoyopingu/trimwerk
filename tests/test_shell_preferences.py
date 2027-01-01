"""Input selection and language changes must preserve a readable, live session."""
import os
from unittest.mock import patch

from PyQt6.QtCore import QLocale, QSettings
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import (
    QComboBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit, QSpinBox,
    QTextEdit, QVBoxLayout, QWidget,
)

from tests.support import _TMP, _app
from tools import i18n
from tools.shell.settings_window import SettingsWindow
from tools.shell.style import apply_theme_globally
from tools.shell.window import MainWindow
from tools.theme import shell_colours


def test_theme_registry_handles_registration_during_update_and_invalid_theme():
    from tools import theme

    calls = []

    class Panel:
        def __init__(self, name):
            self.name = name

        def _apply_theme(self):
            calls.append(self.name)
            if self.name == 'first':
                theme._register_themed(self)
                theme._register_themed(second)

    first, second = Panel('first'), Panel('second')
    old_palette = dict(theme._TV)
    try:
        with patch.object(theme, '_theme_panels', []):
            theme._register_themed(first)
            theme._register_themed(first)
            theme.set_viewer_theme('invalid')
            assert calls == ['first']
            assert theme._TV == theme.viewer_colours('dark')
            assert len(theme._theme_panels) == 2
            theme.set_viewer_theme('light')
            assert calls == ['first', 'first', 'second']
            assert theme._TV == theme.viewer_colours('light')
    finally:
        theme._TV.clear()
        theme._TV.update(old_palette)


def test_selected_input_text_follows_theme_including_numeric_editors():
    host = QWidget()
    layout = QVBoxLayout(host)
    widgets = [QLineEdit('123'), QSpinBox(), QDoubleSpinBox(),
               QTextEdit('123'), QPlainTextEdit('123'), QComboBox()]
    widgets[1].setValue(42)
    widgets[2].setValue(42.5)
    widgets[-1].setEditable(True)
    widgets[-1].addItems(['123', '456'])
    for widget in widgets:
        layout.addWidget(widget)
    old_style = _app.styleSheet()
    try:
        host.show()
        for theme in ('light', 'dark', 'light'):
            apply_theme_globally(theme)
            colours = shell_colours(theme)
            for widget in widgets:
                widget.setFocus()
                if hasattr(widget, 'selectAll'):
                    widget.selectAll()
                _app.processEvents()
                editors = [widget] + widget.findChildren(QLineEdit)
                for editor in editors:
                    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
                        palette = editor.palette()
                        assert palette.color(group, QPalette.ColorRole.HighlightedText).name() == colours['TEXT'], (theme, type(editor).__name__)
                        assert palette.color(group, QPalette.ColorRole.Highlight).name() == colours['SELECTION']
    finally:
        host.close()
        host.deleteLater()
        apply_theme_globally('dark')
        _app.setStyleSheet(old_style)


def test_deferred_numeric_selection_tolerates_destroyed_widget():
    from PyQt6 import sip
    from tools.shell.inputs import _select_all

    spin = QSpinBox()
    sip.delete(spin)
    _select_all(spin)


def test_dragging_maximized_window_uses_its_monitor_offset():
    from types import SimpleNamespace
    from PyQt6.QtCore import QPoint, QPointF, QRect, Qt
    from tools.shell.titlebar import TitleBar

    for left in (-1920, 1920):
        win = SimpleNamespace(
            isMaximized=lambda: True,
            frameGeometry=lambda: QRect(left, 0, 1920, 1080),
            showNormal=lambda: None,
            width=lambda: 800,
            windowHandle=lambda: None,
        )
        moves = []
        win.move = moves.append
        bar = SimpleNamespace(_win=win, _drag_pos=QPoint(1, 1), _press=None, height=lambda: 42)
        event = SimpleNamespace(buttons=lambda: Qt.MouseButton.LeftButton,
                                globalPosition=lambda: QPointF(left + 960, 50),
                                accept=lambda: None)
        TitleBar.mouseMoveEvent(bar, event)
        assert moves == [QPoint(left + 560, 29)]

    moves = []
    win = SimpleNamespace(isMaximized=lambda: False, move=moves.append,
                          windowHandle=lambda: None)
    bar = SimpleNamespace(_win=win, _drag_pos=QPoint(0, 0), _press=None)
    event = SimpleNamespace(buttons=lambda: Qt.MouseButton.LeftButton,
                            globalPosition=lambda: QPointF(20, 30), accept=lambda: None)
    TitleBar.mouseMoveEvent(bar, event)
    assert moves == [QPoint(20, 30)]


def test_dragging_the_title_row_hands_the_move_to_the_window_system():
    from types import SimpleNamespace
    from PyQt6.QtCore import QPoint, QPointF, Qt
    from tools.shell.titlebar import TitleBar

    started = []
    handle = SimpleNamespace(startSystemMove=lambda: started.append(True) or True)
    win = SimpleNamespace(isMaximized=lambda: False, windowHandle=lambda: handle)
    bar = SimpleNamespace(_win=win, _drag_pos=QPoint(5, 5), _press=QPoint(100, 100))
    at = [QPointF(101, 100)]
    event = SimpleNamespace(buttons=lambda: Qt.MouseButton.LeftButton,
                            globalPosition=lambda: at[0], accept=lambda: None)
    TitleBar.mouseMoveEvent(bar, event)
    assert not started                  # the shake of a click
    at[0] = QPointF(160, 100)
    TitleBar.mouseMoveEvent(bar, event)
    assert started and bar._drag_pos is None


def test_the_border_of_the_window_resizes_it():
    from tools.shell.resize_grips import _Grip

    window = MainWindow()
    try:
        window.show()
        window.resize(1100, 700)
        _app.processEvents()
        grips = window.findChildren(_Grip)
        assert len(grips) == 8 and all(grip.isVisible() for grip in grips)
        right, bottom = window.width() - 1, window.height() - 1
        for x, y in ((0, 0), (right, 0), (0, bottom), (right, bottom),
                     (0, 300), (right, 300), (500, 0), (500, bottom)):
            assert isinstance(window.childAt(x, y), _Grip), (x, y)
        window.showMaximized()
        _app.processEvents()
        assert not any(grip.isVisible() for grip in grips)
    finally:
        window.close()
        window.deleteLater()


def test_ctrl_c_closes_the_window_as_quitting_does():
    import signal
    import time
    from tools.shell.interrupt import close_on_interrupt

    before = signal.getsignal(signal.SIGINT)
    window = MainWindow()
    try:
        window.show()
        close_on_interrupt(window)
        signal.raise_signal(signal.SIGINT)
        deadline = time.monotonic() + 2
        while window.isVisible() and time.monotonic() < deadline:
            _app.processEvents()
        assert not window.isVisible()
    finally:
        signal.set_wakeup_fd(-1)
        signal.signal(signal.SIGINT, before)
        window.deleteLater()


def test_language_is_saved_for_next_launch_and_keeps_session_open():
    settings = QSettings(os.path.join(_TMP, 'language-preference.ini'), QSettings.Format.IniFormat)
    window = MainWindow()

    def choose(language):
        dialog = SettingsWindow(window, "general")
        dialog._language.setCurrentIndex(dialog._language.findData(language))
        dialog._save()
        dialog.deleteLater()

    try:
        window.show()
        with patch.object(i18n, 'QSettings', return_value=settings), \
             patch.object(i18n, '_CURRENT_LANG', 'de'), \
             patch('os.execv', side_effect=AssertionError('must not restart')):
            choose('en')
            assert settings.value('locale/language') == 'en'
            assert i18n.get_language() == 'de' and i18n.tr('Sprache') == 'Sprache'
            assert window.isVisible()
            assert 'nächsten Start' in window.viewer._viewer_info.text()
            # Startup applies the saved preference; choosing the other option can undo it.
            i18n.load_language()
            assert i18n.get_language() == 'en' and i18n.tr('Sprache') == 'Language'
            choose('de')
            assert settings.value('locale/language') == 'de'
            assert i18n.get_language() == 'en' and window.isVisible()
    finally:
        window.close()
        window.deleteLater()
        _app.processEvents()


def test_settings_and_profiles_from_the_old_name_are_taken_over_once():
    """The program was called Folio. An update must not look like a new program."""
    import os
    import tempfile
    from unittest.mock import patch
    from PyQt6.QtCore import QSettings
    from tools import system
    from tools.shell.settings import adopt_old_settings

    old, new = QSettings("Folio", "Folio"), QSettings("Trimwerk", "Trimwerk")
    before = {key: new.value(key) for key in new.allKeys()}
    try:
        new.clear()
        old.setValue("performance/ram_percent", 40)
        old.setValue("paper/sizes", ["a", "b"])
        old.sync()
        new.sync()
        adopt_old_settings()
        new.sync()
        assert int(new.value("performance/ram_percent")) == 40
        assert new.value("paper/sizes") == ["a", "b"]
        new.setValue("performance/ram_percent", 10)
        new.sync()
        adopt_old_settings()
        assert int(new.value("performance/ram_percent")) == 10, "own settings were overwritten"
        assert int(old.value("performance/ram_percent")) == 40
    finally:
        old.clear()
        new.clear()
        for key, value in before.items():
            new.setValue(key, value)
        old.sync()
        new.sync()

    with tempfile.TemporaryDirectory() as home, \
            patch.dict(os.environ, {"XDG_DATA_HOME": home, "LOCALAPPDATA": home}):
        profiles = os.path.join(system.data_dir("Folio"), "icc")
        os.makedirs(profiles)
        with open(os.path.join(profiles, "press.icc"), "w") as file:
            file.write("profile")
        os.makedirs(system.data_dir())
        system.adopt_old_profiles()
        system.adopt_old_profiles()
        assert os.listdir(os.path.join(system.data_dir(), "icc")) == ["press.icc"]


def test_page_display_dropdowns_leave_room_for_labels_and_save_together():
    from PyQt6.QtWidgets import QLabel
    from tools.shell.settings import AppSettings

    store = QSettings(os.path.join(_TMP, 'page-display.ini'), QSettings.Format.IniFormat)
    store.clear()
    with patch.object(AppSettings.get(), '_qs', store):
        for language in ('de', 'en'):
            with patch.object(i18n, '_CURRENT_LANG', language):
                dialog = SettingsWindow(section="display")
                try:
                    dialog.show()
                    _app.processEvents()
                    body = dialog._pages.currentWidget().widget()
                    labels = [label for label in body.findChildren(QLabel)
                              if isinstance(label.buddy(), QComboBox)]
                    assert len(labels) >= 5
                    assert len({label.buddy().x() for label in labels}) == 1
                    for label in labels:
                        assert label.geometry().right() < label.buddy().x()
                        assert label.heightForWidth(label.width()) <= label.height()
                    dialog._display["grid"].click()
                    assert AppSettings.get().display_options()["grid"] == (language == "en")
                    assert dialog.save_btn.isEnabled()
                    dialog._save()
                    assert AppSettings.get().display_options()["grid"] == (language == "de")
                finally:
                    dialog.close()
                    dialog.deleteLater()


def test_restore_defaults_only_changes_current_section_until_save():
    from tools.shell.settings import AppSettings, DISPLAY_DEFAULTS

    store = QSettings(os.path.join(_TMP, "restore.ini"), QSettings.Format.IniFormat)
    store.clear()
    settings = AppSettings.get()
    with patch.object(settings, "_qs", store):
        settings.set_display_options(dict(DISPLAY_DEFAULTS, custom=True, dpi=144, grid=True))
        dialog = SettingsWindow(section="display")
        try:
            dialog._ram_spin.setValue(45)
            dialog.reset_btn.click()
            assert dialog._values()["display"] == {
                key: DISPLAY_DEFAULTS[key] for key in dialog._display}
            assert dialog._ram_spin.value() == 45
            assert settings.display_options()["grid"]
            dialog.show_section("performance")
            dialog.reset_btn.click()
            assert dialog._ram_spin.value() == 25
            dialog.show_section("paper")
            own = dialog._own.copy()
            dialog.reset_btn.click()
            assert dialog._own == own
            assert not dialog._values()["hidden"]
            dialog.cancel_btn.click()
            assert settings.display_options()["grid"]
        finally:
            dialog.close()
            dialog.deleteLater()


def test_general_close_choice_is_staged_until_saved():
    from tools.shell.settings import AppSettings

    settings = AppSettings.get()
    store = QSettings(os.path.join(_TMP, "close_choice.ini"), QSettings.Format.IniFormat)
    store.clear()
    with patch.object(settings, "_qs", store):
        settings.set_close_action("discard")
        dialog = SettingsWindow(section="general")
        try:
            assert dialog._close_actions["discard"].isChecked()
            dialog.reset_btn.click()
            assert dialog._close_actions["ask"].isChecked()
            assert settings.close_action() == "discard"
            dialog._close_actions["save"].click()
            assert dialog.save_btn.isEnabled()
            dialog._save()
            assert settings.close_action() == "save"
        finally:
            dialog.close()
            dialog.deleteLater()


def test_ui_language_sets_matching_qt_decimal_locale():
    """German UI formats/parses 1,5 and English UI 1.5; set_language only saves
    the next launch's choice and never changes QLocale mid-session."""
    from tools.panels._shared import compact_number

    saved_locale = QLocale(QLocale())
    saved_lang = i18n.get_language()
    settings = QSettings(os.path.join(_TMP, 'qlocale-locale.ini'), QSettings.Format.IniFormat)
    settings.clear()
    try:
        with patch.object(i18n, 'QSettings', return_value=settings):
            settings.setValue('locale/language', 'en')
            i18n.load_language()
            assert i18n.get_language() == 'en'
            assert QLocale().decimalPoint() == '.'
            assert compact_number(1.5, 1) == '1.5'
            spin = QDoubleSpinBox()
            spin.setDecimals(1)
            assert spin.locale().toString(1.5, 'f', 1) == '1.5'
            assert spin.textFromValue(1.5) == '1.5' and spin.valueFromText('1.5') == 1.5
            spin.deleteLater()

            settings.setValue('locale/language', 'de')
            i18n.load_language()
            assert i18n.get_language() == 'de'
            assert QLocale().decimalPoint() == ','
            assert compact_number(1.5, 1) == '1,5'
            spin = QDoubleSpinBox()
            spin.setDecimals(1)
            assert spin.textFromValue(1.5) == '1,5' and spin.valueFromText('1,5') == 1.5
            # A dot is not accepted as decimal point in a German locale spinbox.
            assert spin.valueFromText('1.5') != 1.5
            spin.deleteLater()

            # Choosing next launch's language leaves session strings and
            # number locale both German (never mixed).
            i18n.set_language('en')
            assert settings.value('locale/language') == 'en'
            assert i18n.get_language() == 'de'
            assert i18n.tr('Sprache') == 'Sprache'
            assert QLocale().decimalPoint() == ','
    finally:
        QLocale.setDefault(saved_locale)
        i18n._CURRENT_LANG = saved_lang
        settings.deleteLater()
