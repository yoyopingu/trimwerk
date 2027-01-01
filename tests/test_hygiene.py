"""
Hygiene: things about the source that no runtime test would reach.

These exist because splitting the big modules moved imports around, and an
import that ended up in the wrong module only fails on the line that needs it —
which may be an error path, a printer fallback, or a paint routine that runs
once a session. Two such NameErrors sat in tools/printing for exactly that
reason: preview.py called QTimer.singleShot in showEvent without importing
QTimer, and dialog.py called pil_to_qpixmap while preview.py was the module
that imported it.
"""
import ast
import builtins
import pathlib
import re
import symtable
import string
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
TOOLS = REPO / "tools"
_BUILTINS = set(dir(builtins))


def _sources():
    return sorted(TOOLS.rglob("*.py"))


def test_every_global_name_has_a_module_level_binding():
    """A name a function reads out of module scope has to be bound there.

    symtable settles what the eye cannot: for every scope it reports whether a
    name is local, a parameter, imported, assigned or free. Anything left over
    is read from the module's own namespace, so the module must define it —
    otherwise the line raises NameError the first time it runs."""
    missing = []
    for f in _sources():
        st = symtable.symtable(f.read_text(), str(f), "exec")
        module_names = {s.get_name() for s in st.get_symbols()}

        def walk(tab, path):
            for sym in tab.get_symbols():
                name = sym.get_name()
                if not sym.is_referenced():
                    continue
                if (sym.is_local() or sym.is_parameter() or sym.is_imported()
                        or sym.is_free() or sym.is_assigned()):
                    continue
                if name in module_names or name in _BUILTINS or name.startswith("__"):
                    continue
                missing.append(f"{f.relative_to(REPO)}: {'.'.join(path)} reads {name}")
            for child in tab.get_children():
                walk(child, path + (child.get_name(),))

        walk(st, ())
    assert not missing, "names read from module scope but never bound there:\n  " + \
                        "\n  ".join(missing)


def test_no_import_is_left_unused():
    """An import nothing references is the other half of the same mistake: the
    name landed in a module that does not need it, and usually the module that
    does went without."""
    unused = []
    for f in _sources():
        if f.name == "__init__.py":
            continue          # re-export surface: bound on purpose, used elsewhere
        src = f.read_text()
        lines = src.splitlines()
        tree = ast.parse(src)
        bound = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    if a.name != "*":
                        bound.append((a.asname or a.name.split(".")[0], node.lineno))
        used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        for n in ast.walk(tree):
            if isinstance(n, ast.Attribute):
                root = n
                while isinstance(root, ast.Attribute):
                    root = root.value
                if isinstance(root, ast.Name):
                    used.add(root.id)
        for name, line in sorted(set(bound), key=lambda kv: kv[1]):
            if name in used or "noqa" in lines[line - 1]:
                continue
            unused.append(f"{f.relative_to(REPO)}:{line} imports {name}")
    assert not unused, "imports nothing uses:\n  " + "\n  ".join(unused)


def test_no_pillow_12_only_or_deprecated_pixel_api_in_production():
    """`get_flattened_data()` was only added in Pillow 12 (declared floor is
    11.3) and `getdata()` is deprecated in Pillow 12 and slated for removal in
    Pillow 14. Production code uses `.histogram()` on an `"L"` image or
    `.tobytes()` instead — both exist and warn-free on Pillow 11.3 through 14."""
    bad = []
    for f in _sources():
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("get_flattened_data", "getdata")):
                bad.append(f"{f.relative_to(REPO)}:{node.lineno} calls {node.func.attr}()")
    assert not bad, "unsupported Pillow pixel API in production code:\n  " + "\n  ".join(bad)


def test_no_local_import_repeats_the_module_s_own():
    """Re-importing at the top of a function what the module already imported
    unconditionally does nothing but hide where the name comes from."""
    dupes = []
    for f in _sources():
        tree = ast.parse(f.read_text())
        top = {}
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    top[a.asname or a.name.split(".")[0]] = (
                        getattr(node, "module", None), a.name)
        seen = set()
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)) or node in tree.body:
                continue
            if id(node) in seen:
                continue            # ast.walk reaches nested functions twice
            seen.add(id(node))
            mod = getattr(node, "module", None)
            for a in node.names:
                name = a.asname or a.name.split(".")[0]
                if top.get(name) == (mod, a.name):
                    dupes.append(f"{f.relative_to(REPO)}:{node.lineno} re-imports {name}")
    assert not dupes, "local imports the module already has:\n  " + "\n  ".join(dupes)


def test_no_module_imports_itself_in_a_circle():
    """Four cycles used to run through tools.viewer.tab and tools.render, and
    each one was held together by function-level imports that existed only to
    postpone the loop past module load. They are broken structurally now — a
    marker base class in tools/viewer/tab_base.py, and a geometry helper filed
    where its caller lives — so the graph should stay acyclic on its own.

    Deferred imports count here. An import inside a function is still a
    dependency; hiding it from the module loader does not make the design
    acyclic, it makes the cycle harder to see."""
    graph = {}
    for f in _sources():
        mod = str(f.relative_to(REPO).with_suffix("")).replace("/", ".")
        mod = mod.removesuffix(".__init__")
        tree = ast.parse(f.read_text())
        targets, seen = set(), set()
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)) or id(node) in seen:
                continue
            seen.add(id(node))
            if isinstance(node, ast.ImportFrom):
                if node.module and node.module.startswith("tools"):
                    targets.add(node.module)
            else:
                targets.update(a.name for a in node.names if a.name.startswith("tools"))
        graph[mod] = targets

    cycles, stack, state = [], [], {}
    def visit(node):
        state[node] = "open"
        stack.append(node)
        for nxt in sorted(graph.get(node, ())):
            if nxt not in graph:
                continue
            if state.get(nxt) == "open":
                cycles.append(" -> ".join(stack[stack.index(nxt):] + [nxt]))
            elif nxt not in state:
                visit(nxt)
        stack.pop()
        state[node] = "done"
    for mod in sorted(graph):
        if mod not in state:
            visit(mod)
    assert not cycles, "import cycles:\n  " + "\n  ".join(sorted(set(cycles)))


def test_print_imposition_builds_without_pyqt():
    script = r'''
import sys
import tempfile
class BlockQt:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "PyQt6" or fullname.startswith("PyQt6."):
            raise ImportError("PyQt6 blocked for headless test")
        return None
sys.meta_path.insert(0, BlockQt())
import os
import pikepdf
from tools.printing.handling import (
    build_poster_pdf, build_nup_pdf, build_booklet_pdf)
with tempfile.TemporaryDirectory() as folder:
    src = os.path.join(folder, "src.pdf")
    doc = pikepdf.new()
    doc.add_blank_page(page_size=(200, 300))
    doc.save(src)
    doc.close()
    build_poster_pdf(src, None, (200, 300), 100, 0, False, False,
                     os.path.join(folder, "poster.pdf"))
    build_nup_pdf(src, None, (200, 300), 4, "h", False, False,
                  os.path.join(folder, "nup.pdf"))
    build_booklet_pdf(src, None, (400, 300), "left", "both", 1, 0,
                      False, os.path.join(folder, "booklet.pdf"))
'''
    result = subprocess.run([sys.executable, "-c", script], cwd=REPO,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


def _duplicate_dict_keys(path):
    """Literal keys listed more than once in `_EN` in file at `path` (AST, so
    Python's dict overwrite at runtime cannot hide duplicates)."""
    tree = ast.parse(pathlib.Path(path).read_text(encoding="utf-8"))
    catalog = next(
        node.value for node in tree.body
        if (isinstance(node, ast.AnnAssign) and node.target.id == "_EN"
            or isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "_EN" for t in node.targets)))
    seen, dupes = set(), set()
    for key in catalog.keys:
        if not isinstance(key, ast.Constant):
            continue
        kval = key.value
        if kval in seen:
            dupes.add(str(kval))
        seen.add(kval)
    return sorted(dupes)


def test_english_catalog_covers_literal_messages_and_preserves_fields():
    from tools.i18n import _EN

    # Python silently overwrites duplicate keys before runtime lookup.
    tree = ast.parse((TOOLS / "i18n_en.py").read_text(encoding="utf-8"))
    catalog = next(node.value for node in tree.body
                   if isinstance(node, ast.AnnAssign) and node.target.id == "_EN")
    assert len(catalog.keys) == len(_EN), "duplicate English translation key"
    assert _duplicate_dict_keys(TOOLS / "i18n_en.py") == []

    def fields(message):
        return sorted(field for _, field, _, _ in string.Formatter().parse(message)
                      if field is not None)

    for source, translation in _EN.items():
        assert fields(source) == fields(translation), source
    missing = []
    for path in _sources():
        for call in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                    and call.func.id == "tr" and call.args
                    and isinstance(call.args[0], ast.Constant)
                    and call.args[0].value not in _EN):
                missing.append((path.name, call.lineno, call.args[0].value))
    assert not missing, missing


def test_catalog_table_module_split_identity_and_duplicate_helper():
    import tempfile
    from tools import i18n, i18n_en

    assert i18n._EN is i18n_en._EN and len(i18n._EN) >= 1370
    # Pure data module: must not import Qt or application modules.
    tree = ast.parse((TOOLS / "i18n_en.py").read_text(encoding="utf-8"))
    assert not any(isinstance(n, (ast.Import, ast.ImportFrom)) for n in ast.walk(tree))
    assert _duplicate_dict_keys(TOOLS / "i18n_en.py") == []

    with tempfile.TemporaryDirectory(prefix="dup_en_test_") as folder:
        p = pathlib.Path(folder) / "dup.py"
        p.write_text('_EN = {"a": "1", "b": "2", "a": "3"}\n', encoding="utf-8")
        assert _duplicate_dict_keys(p) == ["a"]
        p.write_text('_EN: dict = {"x": "1", "x": "2"}\n', encoding="utf-8")
        assert _duplicate_dict_keys(p) == ["x"]


_LABEL_ATTRS = ("RUN_LABEL", "TITLE", "SUBTITLE", "SHEET_NAME")


def _dynamic_i18n_problems(sources, en):
    """Return (file, line, kind, text) tuples for dynamic strings missing in `en`.

    Pure over `sources` ({name: python_source}) so negative tests can feed
    synthetic snippets without touching repository files. Abstract panel base
    defaults (BasePanel.TITLE = "Tool") are skipped; any concrete subclass using
    them still fails because "Tool" is not an _EN key.
    """
    problems = []
    for name, src in sources.items():
        tree = ast.parse(src)
        for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            if cls.name == "BasePanel":
                continue
            for stmt in cls.body:
                if isinstance(stmt, ast.Assign):
                    targets, value = stmt.targets, stmt.value
                elif isinstance(stmt, ast.AnnAssign):
                    targets, value = [stmt.target], stmt.value
                else:
                    continue
                for target in targets:
                    if (isinstance(target, ast.Name) and target.id in _LABEL_ATTRS
                            and isinstance(value, ast.Constant)
                            and isinstance(value.value, str) and value.value
                            and value.value not in en):
                        problems.append((name, value.lineno, target.id, value.value))
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
            if isinstance(call.func, ast.Name):
                if (call.func.id == "N_" and call.args
                        and isinstance(call.args[0], ast.Constant)
                        and isinstance(call.args[0].value, str)
                        and call.args[0].value not in en):
                    problems.append((name, call.args[0].lineno, "N_", call.args[0].value))
                if (call.func.id == "tr" and call.args
                        and isinstance(call.args[0], ast.IfExp)):
                    for sub in ast.walk(call.args[0]):
                        if (isinstance(sub, ast.Constant) and isinstance(sub.value, str)
                                and sub.value and sub.value not in en):
                            problems.append(
                                (name, sub.lineno, "tr(IfExp)", sub.value))
            for kw in call.keywords:
                if (kw.arg == "busy_label" and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)
                        and kw.value.value not in en):
                    problems.append(
                        (name, kw.value.lineno, "busy_label", kw.value.value))
    return problems


def test_dynamic_i18n_strings_have_english_catalog_entries():
    from tools.i18n import _EN
    sources = {
        str(p.relative_to(REPO)): p.read_text(encoding="utf-8")
        for p in _sources()
    }
    problems = _dynamic_i18n_problems(sources, _EN)
    assert not problems, "dynamic strings missing from _EN:\n  " + "\n  ".join(
        f"{f}:{line} {kind}={text!r}" for f, line, kind, text in problems)


def test_dynamic_i18n_checker_catches_missing_labels_busy_n_and_ternary():
    en = {"Bekannt": "Known", "ToolX": "Tool X"}
    bad_src = (
        "class P:\n"
        "    RUN_LABEL = 'Unbekanntes Label 123'\n"
        "class Q:\n"
        "    TITLE = 'Tool'\n"
        "f(busy_label='Busy fehlt 456')\n"
        "x = N_('Marker fehlt 789')\n"
        "t = tr('A fehlt abc' if flag else 'Bekannt')\n"
    )
    found = _dynamic_i18n_problems({"synthetic.py": bad_src}, en)
    kinds = {(kind, text) for _f, _l, kind, text in found}
    assert ("RUN_LABEL", "Unbekanntes Label 123") in kinds, found
    assert ("TITLE", "Tool") in kinds, found
    assert ("busy_label", "Busy fehlt 456") in kinds, found
    assert ("N_", "Marker fehlt 789") in kinds, found
    assert ("tr(IfExp)", "A fehlt abc") in kinds, found
    assert len(found) == 5, found

    clean_src = (
        "class P:\n"
        "    RUN_LABEL = 'Bekannt'\n"
        "f(busy_label='Bekannt')\n"
        "x = N_('Bekannt')\n"
        "t = tr('Bekannt')\n"
    )
    assert _dynamic_i18n_problems({"ok.py": clean_src}, en) == []


def test_n_marker_and_missing_key_warning_logs_once_per_distinct_key():
    from unittest.mock import patch
    from tools import i18n

    assert i18n.N_("Hallo") == "Hallo"
    with patch.object(i18n, "_CURRENT_LANG", "en"), \
         patch.object(i18n, "_MISSING_WARNED", set()), \
         patch.object(i18n._LOG, "warning") as warned:
        key = "definitely-not-in-catalog-xyz"
        assert i18n.tr(key) == key and i18n.tr(key) == key
        assert warned.call_count == 1, warned.call_count
        assert i18n.tr("another-missing-key-xyz") == "another-missing-key-xyz"
        assert warned.call_count == 2

        i18n._MISSING_WARNED.clear()
        warned.reset_mock()
        for i in range(520):
            i18n.tr(f"dynamic-missing-key-{i}")
        assert warned.call_count == 500, warned.call_count

    # German mode never warns.
    with patch.object(i18n, "_CURRENT_LANG", "de"), \
         patch.object(i18n, "_MISSING_WARNED", set()), \
         patch.object(i18n._LOG, "warning") as warned:
        assert i18n.tr("Unbekannter deutscher Text") == "Unbekannter deutscher Text"
        assert not warned.called


def test_nup_run_label_and_colour_space_names_render_in_english():
    from unittest.mock import patch
    from tools import i18n
    import tests.support  # noqa: F401  (import order, before any Qt module)
    from tools.panels.nup_sheet import NUpPanel

    with patch.object(i18n, "_CURRENT_LANG", "en"):
        panel = NUpPanel()
        try:
            assert panel.run_btn.text() == "Create print sheet …"
        finally:
            panel.deleteLater()
        # CS_MAP values are tr()'d on lookup now (see colour_profile _inspect).
        from tools.panels.colour_profile import CS_MAP
        assert i18n.tr(CS_MAP["/CalGray"]) == "Cal. Gray"
        assert i18n.tr(CS_MAP["/CalRGB"]) == "Cal. RGB"
        assert i18n.tr(CS_MAP["/DeviceGray"]) == "Grayscale"
        assert i18n.tr(CS_MAP["/Separation"]) == "Spot color"


def test_every_tool_has_an_english_name_and_line():
    """The tool list hands these to tr() in a variable, which the check of
    literal messages cannot see: a new tool stayed German in English."""
    import tests.support  # noqa: F401  (import order, before any Qt module)
    from tools.i18n import _EN
    from tools.shell.window import TOOLS as listed

    texts = [label for label, _ in listed]
    texts += [panel.SUBTITLE for _, panel in listed if panel.SUBTITLE]
    missing = [text for text in texts if text not in _EN]
    assert not missing, missing


def test_the_version_is_stated_in_one_place():
    """The window said v0 while the package said 3.0.0 and the installer v3."""
    from tools.version import VERSION
    project = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert 'dynamic = ["version"]' in project and "tools.version.VERSION" in project
    for name in ("install.sh", "uninstall.sh", "tools/brand.py"):
        text = (REPO / name).read_text(encoding="utf-8")
        assert not re.search(r"\bv\d", text), f"{name} states a version of its own"
        assert "VERSION" in text, f"{name} does not show the version"
    assert VERSION


def test_the_desktop_recognises_the_window_and_shows_its_icon():
    """The task bar showed a gear: the window called itself "python3", and no
    shortcut has that name. The shortcut had a drawing of its own as well."""
    app = (REPO / "tools/app.py").read_text(encoding="utf-8")
    script = (REPO / "install.sh").read_text(encoding="utf-8")
    name = re.search(r'setDesktopFileName\("(.+?)"\)', app).group(1)
    window_class = re.search(r'setApplicationName\("(.+?)"\)', app).group(1)
    assert f'DESKTOP_FILE="$DESKTOP_DIR/{name}.desktop"' in script      # Wayland
    assert f"StartupWMClass={window_class}\n" in script                 # X11
    assert "from tools.shell.style import app_icon" in script
