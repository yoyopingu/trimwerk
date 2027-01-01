"""Built sdist/wheel content checks (style PNGs and bundled font licence).

Built from a throwaway copy of pyproject.toml, README.md, LICENSE and tools/ so
setuptools' egg_info/build_py never write build/ or *.egg-info into the checkout.
"""
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

REPO = pathlib.Path(__file__).resolve().parent.parent
_BUILT = {}


def _artifacts():
    """Build sdist and wheel once per process into a temp dir and return (dir, src_copy)."""
    if "dir" in _BUILT:
        return _BUILT["dir"], _BUILT["src"]
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="trimwerk_pkg_test_"))
    src = tmp / "src"
    src.mkdir()
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy2(REPO / name, src / name)
    shutil.copytree(
        REPO / "tools", src / "tools",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    out = tmp / "out"
    out.mkdir()
    # Call PEP 517 hooks directly so --no-isolation is implicit and no network
    # fetch for build dependencies is needed. Separate processes because
    # build_sdist changes os.getcwd() in-process without restoring it.
    for hook in ("build_sdist", "build_wheel"):
        script = f"import sys, setuptools.build_meta as b; print(b.{hook}(sys.argv[1]))"
        result = subprocess.run(
            [sys.executable, "-c", script, str(out.resolve())],
            cwd=str(src.resolve()), capture_output=True, text=True, timeout=180)
        assert result.returncode == 0, result.stdout + "\n" + result.stderr
    _BUILT.update({"dir": out, "src": src})
    return out, src


def _png_basenames(directory):
    return {p.name for p in directory.glob("*.png")}


def test_wheel_ships_all_style_images_fonts_and_license():
    out, _ = _artifacts()
    wheels = list(out.glob("*.whl"))
    assert len(wheels) == 1, wheels
    expected_pngs = _png_basenames(REPO / "tools" / "shell" / "images")
    expected_ttf = {p.name for p in (REPO / "tools" / "bundled_fonts").glob("*.ttf")}
    assert len(expected_pngs) > 10, expected_pngs

    with zipfile.ZipFile(wheels[0]) as zf:
        names = zf.namelist()
        # Derive package prefix from where shell/images lands so the test also
        # works after the tools -> trimwerk package rename.
        prefixes = {
            n[: n.index("/shell/images/") + 1]
            for n in names
            if "/shell/images/" in n and n.endswith(".png")
        }
        assert len(prefixes) == 1, sorted(prefixes)
        prefix = prefixes.pop()
        assert prefix in ("tools/", "trimwerk/"), prefix

        wheel_pngs = {
            n.rsplit("/", 1)[-1] for n in names
            if n.startswith(prefix + "shell/images/") and n.endswith(".png")}
        assert wheel_pngs == expected_pngs, {
            "missing": sorted(expected_pngs - wheel_pngs),
            "extra": sorted(wheel_pngs - expected_pngs),
        }
        wheel_ttf = {
            n.rsplit("/", 1)[-1] for n in names
            if n.startswith(prefix + "bundled_fonts/") and n.endswith(".ttf")}
        assert wheel_ttf == expected_ttf, {
            "missing_ttf": sorted(expected_ttf - wheel_ttf)}
        assert prefix + "bundled_fonts/LICENSE" in names, (
            "bundled_fonts/LICENSE missing from wheel namelist")


def test_sdist_ships_style_images_and_font_license_for_downstream_wheels():
    out, _ = _artifacts()
    sdists = list(out.glob("*.tar.gz"))
    assert len(sdists) == 1, sdists
    expected_pngs = _png_basenames(REPO / "tools" / "shell" / "images")
    expected_ttf = {p.name for p in (REPO / "tools" / "bundled_fonts").glob("*.ttf")}
    with tarfile.open(sdists[0], "r:gz") as tf:
        members = [m.name for m in tf.getmembers() if m.isfile()]
    # sdist paths start with <name>-<version>/tools/... (or trimwerk/... later)
    roots = {m.split("/")[1] for m in members if len(m.split("/")) > 2}
    pkg_dir = "trimwerk" if "trimwerk" in roots else "tools"
    sdist_pngs = {
        m.rsplit("/", 1)[-1] for m in members
        if f"/{pkg_dir}/shell/images/" in m and m.endswith(".png")}
    assert sdist_pngs == expected_pngs, sorted(expected_pngs - sdist_pngs)
    sdist_ttf = {
        m.rsplit("/", 1)[-1] for m in members
        if f"/{pkg_dir}/bundled_fonts/" in m and m.endswith(".ttf")}
    assert sdist_ttf == expected_ttf, sorted(expected_ttf - sdist_ttf)
    assert any(
        m.endswith(f"/{pkg_dir}/bundled_fonts/LICENSE") for m in members
    ), "bundled_fonts/LICENSE missing from sdist"


def test_pyproject_package_discovery_and_data_config():
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    find_block = text.split("[tool.setuptools.packages.find]", 1)[1].split("\n[", 1)[0]
    assert re.search(r"^namespaces\s*=\s*false\s*$", find_block, re.M), find_block
    data_block = text.split("[tool.setuptools.package-data]", 1)[1].split("\n[", 1)[0]
    assert "shell/images/*.png" in data_block, data_block
