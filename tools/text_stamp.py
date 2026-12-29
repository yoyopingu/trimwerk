"""Draw one line of text per page with an embedded, subsetted font.

Runs in a child process, like tools.pdf_text: MuPDF does not support threads.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from tools.fonts import font_data
from tools.i18n import tr
from tools.page_numbering import number_position


def stamp_labels(report, items, *, family, bold, italic, size, margin, position, dest):
    """Write `dest` with one transparent page per (width, height, label)."""
    request = {"items": items, "family": family, "bold": bold, "italic": italic,
               "size": size, "margin": margin, "position": position,
               "dest": str(dest)}
    with tempfile.TemporaryDirectory(prefix="trimwerk_stamp_") as directory:
        path = Path(directory) / "request.json"
        path.write_text(json.dumps(request), encoding="utf-8")
        run = getattr(report, "run", subprocess.run)
        result = run([sys.executable, "-m", "tools.text_stamp", str(path)],
                     cwd=Path(__file__).resolve().parents[1], timeout=300,
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace").strip())
    status = json.loads(result.stdout)["status"]
    if status == "missing":
        raise RuntimeError(tr(
            "Für Seitenzahlen fehlt das Python-Paket PyMuPDF. "
            "Bitte install.sh aus dem Programmordner ausführen."))
    if status == "face":
        raise ValueError(tr("Diese Schriftart hat den gewählten Schriftschnitt nicht."))
    if status == "characters":
        raise ValueError(tr("Der Schriftart fehlen Zeichen aus dem Text."))


def _write(request):
    try:
        import pymupdf
    except ImportError:         # a checkout that was updated without install.sh
        return "missing"

    data = font_data(request["family"], request["bold"], request["italic"])
    if not data:
        return "face"
    font = pymupdf.Font(fontbuffer=data)
    size = request["size"]
    with pymupdf.open() as doc:
        for width, height, label in request["items"]:
            if any(not font.has_glyph(ord(c)) for c in label if not c.isspace()):
                return "characters"
            page = doc.new_page(width=width, height=height)
            x, y, alignment = number_position(
                width, height, size, request["margin"], request["position"])
            advance = font.text_length(label, fontsize=size)
            x -= {"left": 0, "center": advance / 2, "right": advance}[alignment]
            page.insert_font(fontname="TrimwerkStamp", fontbuffer=data)
            page.insert_text((x, height - y), label, fontname="TrimwerkStamp", fontsize=size)
        doc.subset_fonts()
        doc.save(request["dest"], garbage=3, deflate=True)
    return "ok"


if __name__ == "__main__":
    print(json.dumps({"status": _write(json.loads(
        Path(sys.argv[1]).read_text(encoding="utf-8")))}))
