"""
Paper sizes.

One list, edited by the operator, used by every dropdown that offers a size.
There used to be three that disagreed.
"""
import os
from unittest.mock import patch

import tools.paper as paper
from tests.support import FX, _TMP, _app


def _clean():
    for name in list(paper.custom_sizes()):
        paper.remove_custom(name)
    for name in list(paper.hidden_names()):
        paper.set_hidden(name, False)


def test_invalid_saved_custom_sizes_cannot_change_sheet_geometry():
    entries = ["A4:100:100", "bad:nan:100", "zero:0:100",
               "huge:999999:100", ":100:100", "broken", "Shop:300:400"]
    with patch.object(paper, '_read_list', side_effect=lambda key: entries if key == paper._CUSTOM_KEY else []):
        assert paper.custom_sizes() == {'Shop': (300, 400)}
        assert paper.sizes()['A4'] == paper.size_pt('A4')
        assert paper.all_sizes()['A4'] == paper.size_pt('A4')
        assert paper.size_pt('bad') is None


def test_invalid_scalar_settings_are_ignored():
    class Settings:
        def value(self, key, default):
            return 42

    with patch.object(paper, '_settings', return_value=Settings()):
        assert paper.custom_sizes() == {}
        assert paper.hidden_names() == set()


def test_a_size_added_once_is_offered_everywhere():
    """The point of the exercise. A shop that runs a sheet nobody thought of
    adds it in Einstellungen; before this there were three separate lists and
    adding one meant finding all three — which is why they had drifted apart,
    the tools reaching A0 while never having heard of SRA3."""
    from tools.panels._shared import _paper_sizes_pt
    from tools.printing.spool import paper_size_pt
    _clean()
    try:
        paper.add_custom("Hausformat", 330, 480)

        tools_labels = list(_paper_sizes_pt())
        assert any("Hausformat" in l for l in tools_labels), \
            "the tools' dropdown never saw it"
        size = paper_size_pt("Hausformat")
        assert size is not None, "the spooler cannot resolve it"
        assert abs(size[0] / paper.MM_TO_PT - 330) < 0.5
        assert abs(size[1] / paper.MM_TO_PT - 480) < 0.5
    finally:
        _clean()
    assert paper_size_pt("Hausformat") is None, "removing it left it behind"
    return "added once, offered in the tools and understood by the spooler"


def test_hiding_a_size_takes_it_off_the_lists_without_breaking_it():
    """Unticking is about what gets offered. A job saved with that size, or a
    queue reporting it, has to keep working — otherwise tidying the dropdown
    quietly breaks documents that already exist."""
    from tools.panels._shared import _paper_sizes_pt
    from tools.printing.spool import paper_size_pt
    _clean()
    try:
        assert any("Legal" in l for l in _paper_sizes_pt())
        paper.set_hidden("Legal", True)

        assert not any("Legal" in l for l in _paper_sizes_pt()), \
            "a hidden size is still being offered"
        assert "Legal" not in paper.sizes()
        assert paper_size_pt("Legal") is not None, \
            "hiding a size stopped it resolving — that breaks existing jobs"
        assert "Legal" in paper.all_sizes()
    finally:
        _clean()
    assert any("Legal" in l for l in _paper_sizes_pt()), "unhiding did nothing"
    return "off the dropdowns, still understood"


def test_hidden_custom_size_is_not_offered_but_still_resolves():
    from tools.panels._shared import _paper_sizes_pt
    _clean()
    try:
        paper.add_custom("Hausformat", 330, 480)
        original = paper.size_pt("Hausformat")
        paper.set_hidden("Hausformat", True)
        assert "Hausformat" not in paper.sizes()
        assert not any("Hausformat" in label for label in _paper_sizes_pt())
        assert paper.all_sizes()["Hausformat"] == original
        assert paper.size_pt("Hausformat") == original
        paper.set_hidden("Hausformat", False)
        assert paper.sizes()["Hausformat"] == original
    finally:
        _clean()


def test_paper_settings_wait_for_speichern():
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from tools.shell.settings_window import SettingsWindow
    _clean()
    window = SettingsWindow(section="paper")
    try:
        window.show(); _app.processEvents()
        window._offered["A4"].setChecked(False)
        window._paper_name.setText("Hausformat")
        # Enter adds the size; it must not press Speichern with it in the field.
        QTest.keyClick(window._paper_name, Qt.Key.Key_Return)
        assert window.isVisible() and "Hausformat" in window._offered
        assert not window._offered["A4"].isChecked(), "the list was rebuilt, the tick is not"
        assert not paper.custom_sizes() and not paper.hidden_names(), "nothing is written yet"
        window.reject()
        assert not paper.custom_sizes() and not paper.hidden_names(), "discarded"
    finally:
        window.close(); window.deleteLater(); _app.processEvents()
        _clean()


def test_the_shop_cannot_break_the_list_by_accident():
    """The two mistakes worth catching at the point of entry: a size with no
    name, and one that shadows a size that ships."""
    _clean()
    try:
        for bad_name in ("", "   "):
            try:
                paper.add_custom(bad_name, 100, 100)
                raise AssertionError(f"{bad_name!r} was accepted as a name")
            except ValueError:
                pass
        for bad_name in ("Custom.stock", "Custom.320x450mm"):
            try:
                paper.add_custom(bad_name, 100, 100)
                raise AssertionError(f"reserved name {bad_name!r} was accepted")
            except ValueError:
                pass
        try:
            paper.add_custom("A4", 100, 100)
            raise AssertionError("a built-in name was allowed to be shadowed")
        except ValueError as e:
            assert "A4" in str(e)
        for w, h in ((0, 100), (100, 0), (9000, 100)):
            try:
                paper.add_custom("Zu gross", w, h)
                raise AssertionError(f"{w}x{h} mm was accepted")
            except ValueError:
                pass
        # Adding the same name twice replaces rather than duplicates.
        paper.add_custom("Wiederholt", 100, 200)
        paper.add_custom("Wiederholt", 150, 250)
        assert len([n for n in paper.custom_sizes() if n == "Wiederholt"]) == 1
        assert abs(paper.size_pt("Wiederholt")[0] / paper.MM_TO_PT - 150) < 0.5
    finally:
        _clean()
    return "no nameless, no shadowing, no impossible sheets, no duplicates"


def test_legacy_reserved_paper_names_remain_visible_and_removable():
    entries = ["Custom.stock:300:400"]
    with patch.object(paper, '_read_list', return_value=entries), \
            patch.object(paper, '_write_list') as write:
        assert paper.custom_sizes() == {"Custom.stock": (300, 400)}
        paper.remove_custom("Custom.stock")
        write.assert_called_once_with(paper._CUSTOM_KEY, [])


def test_the_built_in_list_covers_what_a_print_shop_runs():
    """It reached A3 on the printing side and A0 in the tools, with no SRA or
    RA anywhere — the oversized stock a job is imposed on and trimmed back."""
    names = paper.builtin_names()
    for expected in ("A3", "A4", "SRA3", "SRA4", "RA3", "Letter", "Tabloid"):
        assert expected in names, f"{expected} is not offered"
    w, h = paper.size_pt("SRA3")
    assert abs(w / paper.MM_TO_PT - 320) < 1 and abs(h / paper.MM_TO_PT - 450) < 1
    return f"{len(names)} sizes, SRA and RA included"


def test_the_settings_window_edits_the_same_list_everything_reads():
    """The window is the only way in for an operator, so it is the path worth
    testing rather than the module underneath it."""
    from tools.shell.settings_window import SettingsWindow
    _clean()

    def edit(change):
        window = SettingsWindow(section="paper")
        try:
            change(window)
            window._save()
        finally:
            window.close(); window.deleteLater(); _app.processEvents()

    def add(window):
        for taken in ("A4", "Custom.1x1"):
            window._paper_name.setText(taken)
            window._add_paper()
            assert window._paper_msg.text(), "it refused silently"
        window._paper_name.setText("Sonderformat")
        window._paper_w.setValue(210); window._paper_h.setValue(600)
        window._add_paper()
        assert not window._paper_msg.text()
        window._offered["A0"].setChecked(False)

    try:
        paper.set_hidden("Sonderformat", True)      # left over from a deleted size
        assert sorted(n for _t, names in paper.GROUPS for n in names) == \
            sorted(paper.builtin_names()), "every size that ships can be switched off"
        edit(add)
        w, h = paper.custom_sizes()["Sonderformat"]
        assert (round(w / paper.MM_TO_PT), round(h / paper.MM_TO_PT)) == (210, 600)
        assert "Sonderformat" in paper.sizes() and "A0" not in paper.sizes()
        # A size of the shop's own can be switched off, and deleted for good.
        edit(lambda window: window._offered["Sonderformat"].setChecked(False))
        assert "Sonderformat" not in paper.sizes()
        edit(lambda window: window._remove_paper("Sonderformat"))
        assert "Sonderformat" not in paper.custom_sizes()
        assert "Sonderformat" not in paper.hidden_names()
        assert "A0" in paper.hidden_names(), "what was not touched stays"
    finally:
        _clean()
