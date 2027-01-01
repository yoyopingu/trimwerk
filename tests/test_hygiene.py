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


def _all_module_names():
    """Dotted names of every module and package inside `tools/` (on disk)."""
    names = set()
    for f in _sources():
        rel = f.relative_to(REPO).with_suffix("")
        parts = list(rel.parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        names.add(".".join(parts))
    return names


def _module_name_of(path):
    rel = pathlib.Path(path).resolve().relative_to(REPO.resolve()).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _import_sites(src):
    """Return [(node, at_module_scope, is_module_global)] for all import statements.

    `at_module_scope` is False only inside a def/lambda body (imports in module
    `try:`/`if:`/`with:` and class bodies execute at import time, so they are not
    deferred). `is_module_global` is False inside a class body too, since those
    bind attributes on the class rather than module globals.
    """
    sites = []

    class V(ast.NodeVisitor):
        def __init__(self):
            self.func_depth = 0
            self.class_depth = 0

        def visit_FunctionDef(self, node):
            for d in node.decorator_list:
                self.visit(d)
            for d in list(node.args.defaults) + list(node.args.kw_defaults):
                if d is not None:
                    self.visit(d)
            self.func_depth += 1
            for stmt in node.body:
                self.visit(stmt)
            self.func_depth -= 1

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Lambda(self, node):
            for d in list(node.args.defaults) + list(node.args.kw_defaults):
                if d is not None:
                    self.visit(d)
            self.func_depth += 1
            self.visit(node.body)
            self.func_depth -= 1

        def visit_ClassDef(self, node):
            for d in node.decorator_list:
                self.visit(d)
            for b in node.bases:
                self.visit(b)
            self.class_depth += 1
            for stmt in node.body:
                self.visit(stmt)
            self.class_depth -= 1

        def visit_Import(self, node):
            sites.append((node, self.func_depth == 0, self.func_depth == 0 and self.class_depth == 0))

        def visit_ImportFrom(self, node):
            sites.append((node, self.func_depth == 0, self.func_depth == 0 and self.class_depth == 0))

    V().visit(ast.parse(src))
    return sites


def _imports_of(path, valid_modules=None):
    """Set of (target_module, at_module_scope_bool) edges from file `path`.

    Resolves `from pkg import submod` to `pkg.submod` (when that submodule file
    or package exists, never for mere attributes like `pagebox.MM_TO_PT`) and
    relative imports (`from . import x`, `from ..m import y`) relative to the
    importing module's package.
    """
    path = pathlib.Path(path)
    rel = path.resolve().relative_to(REPO.resolve())
    if valid_modules is None:
        valid_modules = _all_module_names()
    mod = _module_name_of(path)
    src = path.read_text(encoding="utf-8")
    return _resolve_source_imports(src, mod, path.name == "__init__.py", valid_modules)


def _resolve_source_imports(src, current_module, is_init, valid_modules):
    pkg_name = current_module if is_init else current_module.rpartition(".")[0]
    pkg_parts = pkg_name.split(".") if pkg_name else []
    found = set()
    for node, at_mod, _ in _import_sites(src):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name in valid_modules:
                    found.add((a.name, at_mod))
                elif a.name.startswith("tools"):
                    parts = a.name.split(".")
                    for cut in range(len(parts) - 1, 1, -1):
                        cand = ".".join(parts[:cut])
                        if cand in valid_modules:
                            found.add((cand, at_mod))
                            break
            continue

        if node.level:
            cut = node.level - 1
            keep = pkg_parts[:len(pkg_parts) - cut] if cut else list(pkg_parts)
            base = ".".join(keep + (node.module.split(".") if node.module else []))
        else:
            base = node.module or ""
        if not base or not (base == "tools" or base.startswith("tools.")):
            continue
        if base in valid_modules:
            found.add((base, at_mod))
        for a in node.names:
            if a.name == "*":
                continue
            cand = f"{base}.{a.name}" if base else a.name
            if cand in valid_modules:
                found.add((cand, at_mod))
    return found


class _Scope:
    __slots__ = ("kind", "parent", "bound", "globals", "nonlocals", "imports", "used")

    def __init__(self, kind, parent):
        self.kind = kind
        self.parent = parent
        self.bound = set()
        self.globals = set()
        self.nonlocals = set()
        self.imports = []
        self.used = set()


def _direct_info(body):
    """Bindings, global/nonlocal declarations and imports directly in one scope body."""
    bound, globals_, nonlocals_, imports = set(), set(), set(), []

    class V(ast.NodeVisitor):
        def visit_FunctionDef(self, n):
            bound.add(n.name)
            for d in n.decorator_list:
                self.visit(d)
            for d in list(n.args.defaults) + list(n.args.kw_defaults):
                if d is not None:
                    self.visit(d)

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_ClassDef(self, n):
            bound.add(n.name)
            for d in n.decorator_list:
                self.visit(d)
            for b in n.bases:
                self.visit(b)

        def visit_Lambda(self, n):
            for d in list(n.args.defaults) + list(n.args.kw_defaults):
                if d is not None:
                    self.visit(d)

        def visit_ListComp(self, n): self._comp(n)
        def visit_SetComp(self, n): self._comp(n)
        def visit_GeneratorExp(self, n): self._comp(n)
        def visit_DictComp(self, n): self._comp(n)

        def _comp(self, n):
            if hasattr(n, "elt"):
                self.visit(n.elt)
            if hasattr(n, "key"):
                self.visit(n.key)
                self.visit(n.value)
            for g in n.generators:
                self.visit(g.iter)
                for cond in g.ifs:
                    self.visit(cond)

        def visit_NamedExpr(self, n):
            if isinstance(n.target, ast.Name):
                bound.add(n.target.id)

        def visit_Global(self, n):
            globals_.update(n.names)

        def visit_Nonlocal(self, n):
            nonlocals_.update(n.names)

        def visit_Import(self, n):
            for a in n.names:
                name = a.asname or a.name.split(".")[0]
                bound.add(name)
                imports.append((name, n.lineno))

        def visit_ImportFrom(self, n):
            for a in n.names:
                if a.name != "*":
                    name = a.asname or a.name
                    bound.add(name)
                    imports.append((name, n.lineno))

        def visit_ExceptHandler(self, n):
            if n.name:
                bound.add(n.name)
            self.generic_visit(n)

        def visit_Name(self, n):
            if isinstance(n.ctx, (ast.Store, ast.Del)):
                bound.add(n.id)

    v = V()
    for s in body:
        v.visit(s)
    return bound, globals_, nonlocals_, imports


class _ScopeImportAnalyzer:
    """Scope-exact unused-import finder (LEGB binding resolution, pure AST).

    A flat set of all `ast.Name` ids in a file let an unused module-level
    `import foo` pass whenever any function had a local `foo` variable. Here a
    reference marks an import used only when it resolves to the scope that
    bound the import: method bodies skip class bodies (Python LEGB rule), local
    parameters/assignments shadow outer imports, comprehensions own their loop
    targets, `global`/`nonlocal` honored, and `__all__` strings count as used.
    """

    def __init__(self):
        self.module = _Scope("module", None)
        self.scopes = [self.module]

    def _fill_scope(self, body, sc, params=()):
        b, g, nl, imp = _direct_info(body)
        sc.bound |= b
        sc.globals |= g
        sc.nonlocals |= nl
        sc.imports.extend(imp)
        sc.bound.update(params)
        sc.bound -= sc.globals | sc.nonlocals

    def _new_scope(self, kind, parent):
        sc = _Scope(kind, parent)
        self.scopes.append(sc)
        return sc

    def analyze(self, tree, src):
        lines = src.splitlines()
        self._fill_scope(tree.body, self.module)
        self._visit_body(tree.body, self.module)
        for stmt in tree.body:
            targets = (stmt.targets if isinstance(stmt, ast.Assign)
                       else [stmt.target] if isinstance(stmt, ast.AnnAssign) else [])
            for t in targets:
                if isinstance(t, ast.Name) and t.id == "__all__":
                    val = stmt.value
                    if isinstance(val, (ast.List, ast.Tuple, ast.Set)):
                        for e in val.elts:
                            if isinstance(e, ast.Constant) and isinstance(e.value, str):
                                self.module.used.add(e.value)
        unused = []
        for sc in self.scopes:
            for name, lineno in sc.imports:
                if name not in sc.used and "noqa" not in lines[lineno - 1]:
                    unused.append((lineno, name))
        return sorted(unused)

    def _params(self, args):
        out = [a.arg for a in list(getattr(args, "posonlyargs", ()))
               + list(args.args) + list(args.kwonlyargs)]
        if args.vararg:
            out.append(args.vararg.arg)
        if args.kwarg:
            out.append(args.kwarg.arg)
        return out

    def _resolve_and_mark(self, name, sc):
        if name in sc.nonlocals:
            cur = sc.parent
            while cur is not None:
                if cur.kind in ("function", "lambda") and name in cur.bound:
                    cur.used.add(name)
                    return
                cur = cur.parent
            return
        if name in sc.globals:
            self.module.used.add(name)
            return
        cur = sc
        while cur is not None:
            # Class bodies never close over outer class scopes for methods, and
            # direct class-body loads (x = staticmethod(x)) fall through to
            # module globals until the assignment completes — skip class scopes.
            if cur.kind == "class":
                cur = cur.parent
                continue
            if name in cur.bound:
                cur.used.add(name)
                return
            cur = cur.parent

    def _visit_body(self, body, sc):
        analyzer = self

        class V(ast.NodeVisitor):
            def visit_Name(self, n):
                if isinstance(n.ctx, ast.Load):
                    analyzer._resolve_and_mark(n.id, sc)

            def visit_FunctionDef(self, n):
                for d in n.decorator_list:
                    self.visit(d)
                for d in self._defaults(n.args):
                    self.visit(d)
                for a in list(getattr(n.args, "posonlyargs", ())) + list(n.args.args) + list(n.args.kwonlyargs):
                    if a.annotation:
                        self.visit(a.annotation)
                if n.args.vararg and n.args.vararg.annotation:
                    self.visit(n.args.vararg.annotation)
                if n.args.kwarg and n.args.kwarg.annotation:
                    self.visit(n.args.kwarg.annotation)
                if n.returns:
                    self.visit(n.returns)
                fsc = analyzer._new_scope("function", sc)
                analyzer._fill_scope(n.body, fsc, analyzer._params(n.args))
                analyzer._visit_body(n.body, fsc)

            visit_AsyncFunctionDef = visit_FunctionDef

            def _defaults(self, args):
                return [d for d in list(args.defaults) + list(args.kw_defaults) if d is not None]

            def visit_Lambda(self, n):
                for d in self._defaults(n.args):
                    self.visit(d)
                lsc = analyzer._new_scope("lambda", sc)
                analyzer._fill_scope([], lsc, analyzer._params(n.args))
                analyzer._visit_body([n.body], lsc)

            def visit_ClassDef(self, n):
                for d in n.decorator_list:
                    self.visit(d)
                for b in n.bases:
                    self.visit(b)
                for kw in n.keywords:
                    self.visit(kw.value)
                csc = analyzer._new_scope("class", sc)
                analyzer._fill_scope(n.body, csc)
                analyzer._visit_body(n.body, csc)

            def visit_ListComp(self, n): self._comp(n, [n.elt])
            def visit_SetComp(self, n): self._comp(n, [n.elt])
            def visit_GeneratorExp(self, n): self._comp(n, [n.elt])
            def visit_DictComp(self, n): self._comp(n, [n.key, n.value])

            def _comp(self, n, elts):
                csc = analyzer._new_scope("comprehension", sc)
                for g in n.generators:
                    for sub in ast.walk(g.target):
                        if isinstance(sub, ast.Name):
                            csc.bound.add(sub.id)
                for i, g in enumerate(n.generators):
                    analyzer._visit_body([g.iter] + list(g.ifs), sc if i == 0 else csc)
                analyzer._visit_body(elts, csc)

            def visit_Global(self, n): pass
            def visit_Nonlocal(self, n): pass

        v = V()
        for stmt in body:
            v.visit(stmt)


def _unused_imports(src, is_init=False):
    if is_init:
        return []           # __init__.py is a re-export surface on purpose
    return _ScopeImportAnalyzer().analyze(ast.parse(src), src)


def test_no_import_is_left_unused():
    """An import nothing references in its binding scope is left over from a
    move or split. Scope-exact resolution catches imports shadowed by an
    unrelated local variable of the same name elsewhere."""
    unused = []
    for f in _sources():
        src = f.read_text(encoding="utf-8")
        for line, name in _unused_imports(src, f.name == "__init__.py"):
            unused.append(f"{f.relative_to(REPO)}:{line} imports {name}")
    assert not unused, "imports nothing uses:\n  " + "\n  ".join(unused)


def test_unused_import_analyzer_handles_shadowing_and_scopes():
    cases = [
        ("import foo\nx = 1\ndef f(foo):\n    return foo\n", 1),
        ("import foo\ndef f():\n    foo = 2\n    return foo\n", 1),
        ("import foo\ndef f():\n    return foo\n", 0),
        ("import foo\nclass C:\n    def m(self):\n        foo = 2\n        return foo\n", 1),
        ("import foo\nclass C:\n    foo = staticmethod(foo)\n", 0),
        ("import foo\n[x for x in foo]\n", 0),
        ("import foo\n[x for x in range(3)]\n", 1),
        ("from a.b import c as d\nprint(d)\n", 0),
        ("import a.b\n", 1),
        ("import foo  # noqa: F401\n", 0),
        ("import foo\n__all__ = ['foo']\n", 0),
        ("try:\n    import foo\nexcept ImportError:\n    foo = None\n", 1),
        ("try:\n    import foo\nexcept ImportError:\n    foo = None\nprint(foo)\n", 0),
    ]
    for src, expected in cases:
        got = len(_unused_imports(src))
        assert got == expected, (src, expected, got)


def test_no_local_import_repeats_the_module_s_own():
    """Re-importing inside a function what the module already imports at module
    level (including in module-level `try:`/`if:` blocks) hides where the name
    comes from and goes stale when one of the two is changed."""
    dupes = []
    for f in _sources():
        src = f.read_text(encoding="utf-8")
        sites = _import_sites(src)
        top = {}
        for node, _at_mod, is_global in sites:
            if not is_global:
                continue
            for a in node.names:
                if a.name != "*":
                    mod = node.module if isinstance(node, ast.ImportFrom) else None
                    top[a.asname or a.name.split(".")[0]] = (mod, a.name)
        for node, _at_mod, is_global in sites:
            if is_global:
                continue
            mod = node.module if isinstance(node, ast.ImportFrom) else None
            for a in node.names:
                if a.name == "*":
                    continue
                name = a.asname or a.name.split(".")[0]
                if top.get(name) == (mod, a.name):
                    dupes.append(f"{f.relative_to(REPO)}:{node.lineno} re-imports {name}")
    assert not dupes, "local imports the module already has:\n  " + "\n  ".join(dupes)


def test_local_reimport_checker_sees_try_and_if_module_imports():
    src = (
        "try:\n    import os\nexcept ImportError:\n    os = None\n"
        "if True:\n    from tools import pagebox\n"
        "def f():\n    import os\n    from tools import pagebox\n"
    )
    sites = _import_sites(src)
    top = {}
    for node, _at_mod, is_global in sites:
        if is_global:
            for a in node.names:
                mod = node.module if isinstance(node, ast.ImportFrom) else None
                top[a.asname or a.name.split(".")[0]] = (mod, a.name)
    local = []
    for node, _at_mod, is_global in sites:
        if not is_global:
            mod = node.module if isinstance(node, ast.ImportFrom) else None
            for a in node.names:
                name = a.asname or a.name.split(".")[0]
                if top.get(name) == (mod, a.name):
                    local.append(name)
    assert sorted(local) == ["os", "pagebox"], local


def _find_cycles(graph):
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
    return sorted(set(cycles))


def test_no_module_imports_itself_in_a_circle():
    """Four cycles used to run through tools.viewer.tab and tools.render, and
    each one was held together by function-level imports that existed only to
    postpone the loop past module load. They are broken structurally now — a
    marker base class in tools/viewer/tab_base.py, and a geometry helper filed
    where its caller lives — so the graph should stay acyclic on its own.

    Deferred imports count here, and `from pkg import submod` resolves to
    `pkg.submod` (not just package `__init__`) as do relative imports."""
    valid = _all_module_names()
    graph = {}
    for f in _sources():
        mod = _module_name_of(f)
        graph[mod] = {t for t, _ in _imports_of(f, valid) if t != mod}
    cycles = _find_cycles(graph)
    assert not cycles, "import cycles:\n  " + "\n  ".join(cycles)


# Cross-package rank table (§6 item 11): render < viewer < printing < panels < shell.
# Top-level tools/*.py helpers and tools.app are covered by the bridge test below.
_LAYER_RANK = {"render": 1, "viewer": 3, "printing": 4, "panels": 5, "shell": 6}

# Known historical upward cross-package imports, as
# (importer_module, imported_module, at_module_scope_bool). ONLY REMOVE entries
# (never add new ones) as layering tasks P8-01..P8-07 burn them down.
# 11 entries at P1-02 baseline; missing one here fails the stale-entry check.
_KNOWN_UPWARD_IMPORTS = frozenset({
    ("tools.panels.pdfx", "tools.shell.settings", False),
    ("tools.panels.pdfx", "tools.shell.settings_window", False),
    ("tools.panels.preflight", "tools.shell.settings", False),
    ("tools.printing.dialog", "tools.panels._prepress", False),
    ("tools.printing.gdi_output", "tools.panels._prepress", False),
    ("tools.printing.handling", "tools.panels._imposition", False),
    ("tools.printing.handling", "tools.panels._imposition", True),
    ("tools.printing.handling", "tools.panels.nup", False),
    ("tools.viewer.panel", "tools.shell.settings", True),
    ("tools.viewer.single_page", "tools.shell.settings", True),
    ("tools.viewer.tab", "tools.printing.dialog", True),
})

# Top-level tools/*.py modules (excluding tools.app, the composition root allowed
# to import anything) importing subpackage modules.
_KNOWN_TOPLEVEL_BRIDGES = frozenset({
    ("tools.brand", "tools.shell.style", True),
    ("tools.colorspace", "tools.render.document_cache", True),
    ("tools.leased_render", "tools.render.queue", True),
    ("tools.message_line", "tools.shell.crash_report", True),
    ("tools.pageverify", "tools.render.document_cache", True),
    ("tools.publish", "tools.render.document_cache", True),
})


def _cross_package_layer_edges():
    edges = set()
    for f in _sources():
        mod = _module_name_of(f)
        for target, at_mod in _imports_of(f):
            if target != mod:
                edges.add((mod, target, at_mod))
    return edges


def _ratchet_errors(edges, known, kind_label, const_name="_KNOWN_UPWARD_IMPORTS"):
    errors = []
    for imp, target, at_mod in sorted(edges - known):
        scope = "module-scope" if at_mod else "function-level"
        errors.append(f"new upward {kind_label} import ({scope}): {imp} -> {target}")
    for imp, target, at_mod in sorted(known - edges):
        errors.append(
            f"{kind_label} {imp} -> {target} (module-scope={at_mod}): "
            f"Remove resolved upward import from {const_name} (known upward import allow-list)")
    return errors


def test_import_layers_point_downwards_ratchet():
    def group(mod):
        parts = mod.split(".")
        return parts[1] if len(parts) >= 2 and parts[0] == "tools" and parts[1] in _LAYER_RANK else None

    upward = {
        (imp, target, at_mod)
        for imp, target, at_mod in _cross_package_layer_edges()
        if group(imp) and group(target) and _LAYER_RANK[group(target)] > _LAYER_RANK[group(imp)]
    }
    errors = _ratchet_errors(upward, _KNOWN_UPWARD_IMPORTS, "cross-package layer")
    assert not errors, "layer ratchet:\n  " + "\n  ".join(errors)


def test_toplevel_module_bridges_ratchet():
    upward = {
        (imp, target, at_mod)
        for imp, target, at_mod in _cross_package_layer_edges()
        if imp.startswith("tools.") and imp.count(".") == 1 and imp != "tools.app"
        and target.count(".") >= 2 and target.split(".")[1] in _LAYER_RANK
    }
    errors = _ratchet_errors(upward, _KNOWN_TOPLEVEL_BRIDGES, "top-level bridge",
                             const_name="_KNOWN_TOPLEVEL_BRIDGES")
    assert not errors, "top-level bridge ratchet:\n  " + "\n  ".join(errors)


def test_layer_ratchet_cycle_and_import_resolution_helpers_unit():
    # Ratchet: exact baseline passes, new edge rejected, stale entry rejected.
    base = {("tools.viewer.tab", "tools.printing.dialog", True)}
    assert _ratchet_errors(set(base), frozenset(base), "test") == []
    new_err = _ratchet_errors(base | {("tools.panels.crop_resize", "tools.shell.window", False)},
                             frozenset(base), "test")
    assert len(new_err) == 1 and "tools.panels.crop_resize" in new_err[0], new_err
    stale_err = _ratchet_errors(set(), frozenset(base), "test")
    assert len(stale_err) == 1 and "Remove resolved upward import" in stale_err[0], stale_err

    # Cycle helper: acyclic graph -> [], 3-cycle found, self-loop ignored by caller.
    assert _find_cycles({"a": {"b"}, "b": {"c"}, "c": set()}) == []
    found = _find_cycles({"a": {"b"}, "b": {"c"}, "c": {"a"}})
    assert len(found) == 1 and "a" in found[0] and "c" in found[0], found

    # Resolver: `from pkg import submod` vs attribute import, relative imports,
    # module-scope vs function-scope flag inside try/if/def.
    valid = {
        "tools", "tools.render", "tools.render.document_cache", "tools.viewer",
        "tools.viewer.model", "tools.pagebox",
    }
    src = (
        "import tools.pagebox\n"
        "from tools.render import document_cache\n"
        "from tools.pagebox import MM_TO_PT\n"
        "try:\n    from . import model\nexcept Exception:\n    pass\n"
        "def f():\n    from ..render.document_cache import open_document\n"
    )
    edges = _resolve_source_imports(src, "tools.viewer.model", False, valid)
    assert ("tools.pagebox", True) in edges
    assert ("tools.render", True) in edges and ("tools.render.document_cache", True) in edges
    assert ("tools.pagebox.MM_TO_PT", True) not in edges  # constant, not module
    assert ("tools.viewer.model", True) in edges          # `from . import model` self module
    assert ("tools.render.document_cache", False) in edges


def _on_disk_arch_modules():
    out = {}
    for group in ("render", "viewer", "printing", "panels", "shell"):
        out[group] = {p.stem for p in (TOOLS / group).glob("*.py") if p.name != "__init__.py"}
    out["top"] = {p.name for p in TOOLS.glob("*.py") if p.name != "__init__.py"}
    return out


def _architecture_parity_errors(ag_text, readme_text, on_disk):
    """Pure parity check of AGENTS.md and README.md Architecture module lists.

    Checks both directions for AGENTS.md (no named module missing from disk, no
    module on disk missing from its group's list, exact top-level tools/*.py
    set equality in first table column, no duplicate top-level entries) and
    completeness + no stale bare .py names for README.md. Parameterized by text
    and on_disk mapping so negative tests need no file changes.
    """
    errors = []

    def section(text, heading):
        body = text.split(heading, 1)[1].split("\n## ", 1)[0]
        return body

    try:
        a_arch = section(ag_text, "## Architecture")
        r_arch = section(readme_text, "## Architecture")
    except IndexError as exc:
        return [f"Missing Architecture heading: {exc}"]

    groups = ("render", "viewer", "printing", "panels", "shell")
    markers = []
    for g in groups:
        m = f"**`tools/{g}/`**"
        pos = a_arch.find(m)
        if pos == -1:
            errors.append(f"AGENTS.md Architecture is missing `{g}` group header")
        else:
            markers.append((g, pos))
    if len(markers) == len(groups):
        table_pos = a_arch.find("| Module |")
        for idx, (g, pos) in enumerate(markers):
            end = markers[idx + 1][1] if idx + 1 < len(markers) else table_pos
            chunk = a_arch[pos:end if end != -1 else None]
            named = set()
            for tok in re.findall(r"`([^`]+)`", chunk):
                stem = None
                if tok.endswith(".py") and "/" not in tok:
                    stem = tok[:-3]
                elif "/" not in tok and re.fullmatch(r"[a-z_][a-z0-9_]*", tok):
                    stem = tok
                if stem is not None:
                    named.add(stem)
                    if stem not in on_disk[g]:
                        errors.append(
                            f"AGENTS.md {g} list names non-existent module `{tok}`")
            missing = sorted(on_disk[g] - named)
            if missing:
                errors.append(
                    f"AGENTS.md {g} list is missing module(s): " + ", ".join(missing))

    top_list = []
    for line in a_arch.splitlines():
        if not line.startswith("| "):
            continue
        cells = line.split("|")
        if len(cells) < 3 or cells[1].strip() in ("Module", "---") or set(cells[1].strip()) <= {"-", " "}:
            continue
        for tok in re.findall(r"`([^`]+\.py)`", cells[1]):
            if "/" not in tok or (tok.startswith("tools/") and tok.count("/") == 1):
                top_list.append(tok.rsplit("/", 1)[-1])
    if len(top_list) != len(set(top_list)):
        dupes = sorted({t for t in top_list if top_list.count(t) > 1})
        errors.append("AGENTS.md top-level table repeats module(s): " + ", ".join(dupes))
    top_set = set(top_list)
    if top_set != on_disk["top"]:
        miss = sorted(on_disk["top"] - top_set)
        extra = sorted(top_set - on_disk["top"])
        if miss:
            errors.append("AGENTS.md top-level table missing files: " + ", ".join(miss))
        if extra:
            errors.append("AGENTS.md top-level table names non-existent files: " + ", ".join(extra))

    # README completeness: every module stem mentioned in Architecture, and
    # no stale bare `name.py` first-column names pointing at no top-level file.
    mentioned = set()
    for tok in re.findall(r"`([^`]+)`", r_arch):
        mentioned.add(tok)
        if tok.endswith(".py"):
            mentioned.add(tok.rsplit("/", 1)[-1][:-3])
    for g in groups:
        miss = sorted(on_disk[g] - mentioned)
        if miss:
            errors.append(f"README.md Architecture missing {g} module(s): " + ", ".join(miss))
    top_part = r_arch.split("And the rest of `tools/`:", 1)[-1]
    for line in top_part.splitlines():
        if not line.startswith("| "):
            continue
        cells = line.split("|")
        if len(cells) < 3 or cells[1].strip() in ("Module", "---") or set(cells[1].strip()) <= {"-", " "}:
            continue
        for tok in re.findall(r"`([^`]+\.py)`", cells[1]):
            if "/" not in tok and tok not in on_disk["top"] and tok != "main.py":
                errors.append(f"README.md top table names non-existent file `{tok}`")
    return errors


def test_architecture_lists_match_module_tree():
    ag_text = (REPO / "AGENTS.md").read_text(encoding="utf-8")
    readme_text = (REPO / "README.md").read_text(encoding="utf-8")
    on_disk = _on_disk_arch_modules()
    errors = _architecture_parity_errors(ag_text, readme_text, on_disk)
    assert not errors, "architecture doc/tree drift:\n  " + "\n  ".join(errors)

    # Negative tests on synthetic string variants (files untouched):
    # 1. Removing a module from an AGENTS group bullet is flagged.
    broken1 = ag_text.replace("`placeholder`", "placeholder", 1)
    assert broken1 != ag_text
    errs = _architecture_parity_errors(broken1, readme_text, on_disk)
    assert any("render" in e and "placeholder" in e and "missing" in e for e in errs), errs

    # 2. Adding a stale module name to AGENTS render list is flagged.
    broken2 = ag_text.replace("`document_cache`", "`ghost_module_xyz`", 1)
    errs = _architecture_parity_errors(broken2, readme_text, on_disk)
    assert any("ghost_module_xyz" in e for e in errs), errs

    # 3. Top-level table missing or extra row fails set equality.
    broken3 = ag_text.replace("| `tools/version.py` |", "| `tools/fake_top_xyz.py` |", 1)
    errs = _architecture_parity_errors(broken3, readme_text, on_disk)
    assert any("fake_top_xyz.py" in e for e in errs) and any(
        "missing files" in e and "version.py" in e for e in errs), errs

    # 4. README missing module mention is flagged.
    broken4 = readme_text.replace("`form_appearances.py`", "`x_appearances`", 1)
    assert broken4 != readme_text
    errs = _architecture_parity_errors(ag_text, broken4, on_disk)
    assert any("README.md" in e and "form_appearances" in e for e in errs), errs


def _gs_argv_missing_base(src):
    """Line numbers of `[gs_bin, ...]` argv literals lacking `gs_base_flags()`
    (or all three SAFER/BATCH/NOPAUSE literals)."""
    bad = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.List) or not node.elts:
            continue
        first = node.elts[0]
        if not (isinstance(first, ast.Name) and first.id in ("gs_bin", "gs", "gs_binary")):
            continue
        has_starred_base = any(
            isinstance(e, ast.Starred) and isinstance(e.value, ast.Call)
            and isinstance(e.value.func, ast.Name) and e.value.func.id == "gs_base_flags"
            for e in node.elts)
        if has_starred_base:
            continue
        literals = {
            e.value for e in node.elts
            if isinstance(e, ast.Constant) and isinstance(e.value, str)}
        if not {"-dSAFER", "-dBATCH", "-dNOPAUSE"} <= literals:
            bad.append(node.lineno)
    return bad


def test_every_ghostscript_command_uses_base_safety_flags():
    """Explicit `-dSAFER` in every Ghostscript argv: GS 9.27 on older enterprise
    distros defaults to NOSAFER, so omitting `-dSAFER` is an arbitrary code
    execution surface on untrusted PDFs/PostScript."""
    bad = []
    for f in _sources():
        for line in _gs_argv_missing_base(f.read_text(encoding="utf-8")):
            bad.append(f"{f.relative_to(REPO)}:{line}")
    assert not bad, "GS argv lists missing gs_base_flags() or SAFER/BATCH/NOPAUSE:\n  " + \
        "\n  ".join(bad)

    # Pure helper negative checks: raw gs_bin literal without flags fails, with
    # gs_base_flags() star or all three explicit flags passes.
    assert _gs_argv_missing_base('cmd = [gs_bin, "-sDEVICE=pdfwrite", src]\n') == [1]
    assert _gs_argv_missing_base('cmd = [gs_bin, "-dSAFER", "-sDEVICE=pdfwrite"]\n') == [1]
    assert _gs_argv_missing_base('cmd = [gs_bin, *gs_base_flags(), "-sDEVICE=pdfwrite"]\n') == []
    assert _gs_argv_missing_base('cmd = [gs_bin, "-dSAFER", "-dBATCH", "-dNOPAUSE"]\n') == []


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
