"""The one font catalog every tool offers and writes from. No Qt in here.

Three sources: the PDF standard families MuPDF carries, the Liberation families
shipped in bundled_fonts (the same on every computer), and what is installed:
Fontconfig knows on Linux, on Windows the font files are read. Only faces that
can actually be embedded into a PDF are listed.
"""
import os
import struct
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from tools.system import WINDOWS

BUNDLED = Path(__file__).resolve().parent / "bundled_fonts"
STANDARD = (("Helvetica", "helv"), ("Times", "tiro"), ("Courier", "cour"))
DEFAULT_FAMILY = "Helvetica"


class Face(NamedTuple):
    path: Path
    index: int      # position inside a .ttc/.otc collection, otherwise 0
    base: str       # family and style as Qt knows them, for on-screen drawing
    style: str      # empty for the plain regular/bold/italic faces


def font_key(name):
    return "".join(c for c in name.split("+", 1)[-1].lower() if c.isalnum())


def _usable_file(path, index):
    """Whether the face has outlines and its licence flags allow embedding a
    subset. Reads only the headers: there can be over a thousand faces."""
    try:
        with open(path, "rb") as stream:
            start = 0
            head = stream.read(12)
            if head[:4] == b"ttcf":
                if index >= struct.unpack_from(">I", head, 8)[0]:
                    return False
                stream.seek(12 + 4 * index)
                start = struct.unpack(">I", stream.read(4))[0]
                stream.seek(start)
                head = stream.read(12)
            if head[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
                return False
            records = stream.read(16 * struct.unpack_from(">H", head, 4)[0])
            tables = {tag: (offset, length) for tag, _, offset, length
                      in struct.iter_unpack(">4sIII", records)}
            if not (b"glyf" in tables or b"CFF " in tables):
                return False    # bitmap-only colour fonts, CFF2
            if b"OS/2" in tables:
                offset, length = tables[b"OS/2"]
                stream.seek(offset)
                table = stream.read(10)
                if length < 10 or len(table) < 10:
                    return False
                return not struct.unpack_from(">H", table, 8)[0] & 0x0302
            return True
    except (OSError, struct.error):
        return False


def _single_face(data, index):
    """One face of a font collection as a standalone font file."""
    if data[:4] != b"ttcf":
        return data
    start = struct.unpack_from(">I", data, 12 + 4 * index)[0]
    count = struct.unpack_from(">H", data, start + 4)[0]
    records, tables = [], []
    position = 12 + 16 * count
    for i in range(count):
        tag, checksum, offset, length = struct.unpack_from(">4sIII", data, start + 12 + 16 * i)
        table = data[offset:offset + length]
        records.append(struct.pack(">4sIII", tag, checksum, position, length))
        tables.append(table + b"\0" * (-length % 4))
        position += len(tables[-1])
    return data[start:start + 12] + b"".join(records) + b"".join(tables)


def read_face(face):
    """(font file bytes, extension), or (b"", "") if it cannot be read."""
    try:
        data = _single_face(face.path.read_bytes(), face.index)
    except (OSError, struct.error):
        return b"", ""
    return data, "otf" if data[:4] == b"OTTO" else "ttf"


def _bundled_faces():
    for short, family in (("Sans", "Liberation Sans"), ("Serif", "Liberation Serif"),
                          ("Mono", "Liberation Mono")):
        for suffix, bold, italic in (("Regular", False, False), ("Bold", True, False),
                                     ("Italic", False, True), ("BoldItalic", True, True)):
            path = BUNDLED / f"Liberation{short}-{suffix}.ttf"
            if path.is_file():
                yield (family, bold, italic), Face(path, 0, family, "")


def _variant(style, weight):
    """The part of a style name that is not expressed by the B and I buttons."""
    drop = {"regular", "italic", "oblique", "book", "roman"}
    if weight == "200":
        drop.add("bold")
    return " ".join(word for word in style.split() if word.lower() not in drop)


def _fontconfig_rows():
    try:
        result = subprocess.run(
            ["fc-list", "-f", "%{family[0]}|%{style[0]}|%{postscriptname}|%{weight}|"
                              "%{slant}|%{width}|%{index}|%{file}\n"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            errors="replace", timeout=4, check=True)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    rows = []
    for line in result.stdout.splitlines():
        fields = line.split("|", 7)
        if len(fields) != 8:
            continue
        family, style, name, weight, slant, width, index, path = fields
        if not family or not path.lower().endswith((".ttf", ".otf", ".ttc", ".otc")):
            continue
        try:
            index = int(index)
        except ValueError:
            continue
        # A variable font's file, embedded whole, draws its default instance:
        # offer it once as the regular face and skip the other named ones.
        if index >> 16:
            if (weight, width, slant) != ("80", "100", "0"):
                continue
            index &= 0xFFFF
        rows.append((family, style, name, weight, slant, width, index, path))
    return rows


# How Fontconfig counts what a font file states as 100 to 900 and 1 to 9.
_WEIGHTS = {100: "0", 200: "40", 300: "50", 350: "55", 400: "80", 500: "100",
            600: "180", 700: "200", 800: "205", 900: "210"}
_WIDTHS = {1: "50", 2: "63", 3: "75", 4: "87", 5: "100", 6: "113", 7: "125",
           8: "150", 9: "200"}


def _windows_rows():
    """What _fontconfig_rows answers, from the files in the two font folders."""
    folders = [os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Fonts"),
               os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
    rows = []
    for folder in filter(os.path.isdir, folders):
        for path in sorted(Path(folder).iterdir()):
            if path.suffix.lower() in (".ttf", ".otf", ".ttc", ".otc"):
                try:
                    rows += _file_rows(path)
                except (OSError, struct.error, IndexError):
                    continue            # damaged, or not a font at all
    return rows


def _file_rows(path):
    with open(path, "rb") as stream:
        head = stream.read(12)
        starts = [0]
        if head[:4] == b"ttcf":
            count = struct.unpack_from(">I", head, 8)[0]
            starts = struct.unpack(f">{count}I", stream.read(4 * count))
        for index, start in enumerate(starts):
            stream.seek(start + 4)
            count = struct.unpack(">H", stream.read(2))[0]
            stream.seek(start + 12)
            tables = {tag: (offset, length) for tag, _, offset, length
                      in struct.iter_unpack(">4sIII", stream.read(16 * count))}
            if b"name" not in tables or b"OS/2" not in tables:
                continue
            stream.seek(tables[b"OS/2"][0])
            metrics = stream.read(64)
            weight, width = struct.unpack_from(">HH", metrics, 4)
            flags = struct.unpack_from(">H", metrics, 62)[0]
            stream.seek(tables[b"name"][0])
            names = _names(stream.read(tables[b"name"][1]))
            # 16 and 17 are the names a designer gave, 1 and 2 the same
            # squeezed into families of four.
            family = names.get(16) or names.get(1)
            if family:
                nearest = min(_WEIGHTS, key=lambda known: abs(known - weight))
                yield (family, names.get(17) or names.get(2) or "", names.get(6, ""),
                       _WEIGHTS[nearest], "100" if flags & 0x201 else "0",
                       _WIDTHS.get(width, "100"), index, str(path))


def _names(table):
    """{number: text}, English where the font has it."""
    count, strings = struct.unpack_from(">HH", table, 2)
    found = {}
    for i in range(count):
        platform, _, language, number, length, offset = struct.unpack_from(
            ">6H", table, 6 + 12 * i)
        if platform == 3 and (number not in found or language == 0x409):
            text = table[strings + offset:strings + offset + length]
            found[number] = text.decode("utf-16-be", "replace")
    return found


def _installed_faces():
    rows = _windows_rows() if WINDOWS else _fontconfig_rows()
    # Regular before Book, so the usual weight gets the unsuffixed family name.
    rows.sort(key=lambda row: (row[0].casefold(), row[3] != "80", row[1], row[7]))
    for family, style, name, weight, slant, width, index, path in rows:
        variant = _variant(style, weight)
        plain = width == "100" and weight in ("75", "80", "200")
        label = family
        if not plain and variant and not family.lower().endswith(variant.lower()):
            label = f"{family} {variant}"
        face = Face(Path(path), index, family, "" if plain else variant)
        yield (label, weight == "200", slant != "0"), name, face, style


@lru_cache(maxsize=1)
def catalog():
    """(faces, names): {(family, bold, italic): builtin name or Face} and
    {PostScript name key: (family, Face)}."""
    faces, names = {}, {}
    for family, regular in STANDARD:
        prefix = regular[:2]
        faces[family, False, False] = regular
        faces[family, True, False] = prefix + "bo"
        faces[family, False, True] = prefix + "it"
        faces[family, True, True] = prefix + "bi"
    faces.update(_bundled_faces())
    for key, name, face, style in _installed_faces():
        if not _usable_file(face.path, face.index):
            continue
        if name:
            names[font_key(name)] = key[0], face
        if key in faces and faces[key] != face:
            if key[0].startswith("Liberation ") or isinstance(faces[key], str):
                continue    # the shipped copy wins: identical on every machine
            # Two different weights ended up with one name; keep both.
            plain_style = style.lower() in ("", "regular", "bold", "italic", "bold italic")
            if not plain_style and not key[0].endswith(style):
                key = (f"{key[0]} {style}", key[1], key[2])
        faces.setdefault(key, face)
    return faces, names


def families():
    return sorted({key[0] for key in catalog()[0]}, key=str.casefold)


def font_data(family, bold=False, italic=False):
    """The embeddable bytes of a listed face, or b"" if the family lacks it."""
    face = catalog()[0].get((family, bold, italic))
    if isinstance(face, str):
        import pymupdf      # only ever in the worker processes
        return pymupdf.Font(face).buffer
    return read_face(face)[0] if face else b""
