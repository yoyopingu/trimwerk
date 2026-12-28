"""Run the greyscale tool over folders of odd PDFs and list what goes wrong.

    python3 tests/corpus_grey.py FOLDER [FOLDER …] [--jobs 6] [--out results.jsonl]

Not part of tests/run.py: the files are other people's and not in the repository.
README.md names free collections. Every file gets a process of its own, so that a
crash or an endless loop is a finding and not the end of the run.

What is asked of each file:
- the scan ends, and what it calls grey needs no ink but black;
- turned grey, no page needs another ink than black, unless the tool says so;
- the page looks the same apart from its colours, unless the tool refused it;
- with "black text", a page looks as it did;
- pages, their boxes and their annotations are still there.
Ghostscript measures the inks, so the tool is not judged by its own code.
"""
import argparse
import collections
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOST_PAGES = 4          # looked at per file
LONG = 30               # a longer file is cut to MOST_PAGES first
SECONDS = 90
CHANGED = .001          # share of a page that may look clearly different


def inks(path, first, last):
    """{page: does it need C, M, Y or a spot plate}, or None if Ghostscript fails."""
    done = subprocess.run(
        ["gs", "-q", "-dSAFER", "-dPrinted", "-o", "-", "-sDEVICE=inkcov", f"-dFirstPage={first + 1}",
         f"-dLastPage={last + 1}", str(path)], capture_output=True, text=True, timeout=SECONDS)
    rows = [line.split() for line in done.stdout.splitlines() if line.rstrip().endswith("OK")]
    if len(rows) != last - first + 1:
        return None
    found = {first + i: any(float(v) > 0 for v in row[:3]) for i, row in enumerate(rows)}
    return {page: used and strongest(path, page) > 1 for page, used in found.items()}


def strongest(path, page):
    """The most cyan, magenta or yellow anywhere on a page, up to 255. Mixing
    transparent parts leaves 1 by rounding, which is no colour of the file."""
    done = subprocess.run(
        ["gs", "-q", "-dSAFER", "-dPrinted", "-r72", "-o", "-", "-sDEVICE=pamcmyk32",
         f"-dFirstPage={page + 1}", f"-dLastPage={page + 1}", str(path)],
        capture_output=True, timeout=SECONDS)
    pixels = done.stdout.partition(b"ENDHDR\n")[2]
    return max((max(pixels[ink::4], default=0) for ink in range(3)), default=0)


def look(path, pages):
    """The pages as pictures, or None for one that cannot be drawn."""
    from tools.render.document_cache import PDFIUM_LOCK, open_document
    with PDFIUM_LOCK:
        document = open_document(str(path))
        try:
            document.init_forms()
            found = {}
            for number in pages:
                page = document[number]
                scale = min(2, 700 / max(1, *page.get_size()))
                try:
                    found[number] = page.render(scale=scale).to_pil().convert("RGB")
                except ValueError:
                    found[number] = None        # a page without a size
                page.close()
            return found
        finally:
            document.close()


def by_ghostscript(path, page, size):
    """The page as Ghostscript draws it, in the size of the other picture."""
    from PIL import Image
    done = subprocess.run(
        ["gs", "-q", "-dSAFER", "-dUseCropBox", "-dTextAlphaBits=4", "-dGraphicsAlphaBits=4",
         "-r100", "-sDEVICE=png16m", f"-dFirstPage={page + 1}", f"-dLastPage={page + 1}",
         "-o", "-", str(path)], capture_output=True, timeout=SECONDS)
    try:
        return Image.open(io.BytesIO(done.stdout)).convert("RGB").resize(size)
    except OSError:
        return None


def only_the_viewers_differ(source, out, page, before, share):
    """Did the two programs draw the original differently already, by about as much?
    A font that is not in the file, for one. Then the result shows what
    Ghostscript, which also prints, made of the original all along."""
    one, other = (by_ghostscript(path, page, before.size) for path in (source, out))
    return bool(one and other and different(before, one, True) > share / 2
                and different(one, other, True) <= CHANGED)


def different(one, other, grey):
    """The share of the page that is clearly different, thin edges left out."""
    from PIL import ImageChops, ImageFilter
    if one is None or other is None:
        return 0.0 if one is other else 1.0
    if one.size != other.size:
        return 1.0
    if grey:
        one, other = one.convert("L"), other.convert("L")
    bands = ImageChops.difference(one, other).split()
    worst = bands[0]
    for band in bands[1:]:
        worst = ImageChops.lighter(worst, band)
    mask = worst.point(lambda v: 255 if v > 100 else 0).filter(ImageFilter.MinFilter(3))
    return mask.histogram()[255] / (mask.width * mask.height)


def check(path):
    """{"kind": what this file is, "faults": [...]} for one file."""
    sys.path.insert(0, str(ROOT))
    import tests.support  # noqa: F401  # keeps logs and settings away from the user's
    import pikepdf
    from tools.jobs import null_progress
    from tools.panels.grayscale import _grey_vector, _scan_pages
    faults, said = [], []
    result = {"faults": faults, "said": said}
    with tempfile.TemporaryDirectory() as folder:
        source = path
        try:
            with pikepdf.open(path) as pdf:
                count = len(pdf.pages)
                if count > LONG:
                    while len(pdf.pages) > MOST_PAGES:
                        del pdf.pages[-1]
                    source, count = os.path.join(folder, "short.pdf"), MOST_PAGES
                    pdf.save(source)
            look(source, [0])
        except Exception as error:      # locked or not a PDF: the app does not open it either
            return {**result, "kind": "unreadable", "why": f"{type(error).__name__}: {error}"[:150]}
        if not count:
            return {**result, "kind": "unreadable", "why": "no pages"}
        try:
            already = _scan_pages(source, 20, null_progress()).already
        except Exception as error:
            faults.append(f"scan: {type(error).__name__}: {error}"[:200])
            already = set()
        shown = list(range(min(count, MOST_PAGES)))
        before = look(source, shown)
        measured = inks(source, 0, shown[-1])
        result["kind"] = "checked"
        for page in shown:
            if measured and page in already and measured[page]:
                faults.append(f"called grey but needs colour: page {page + 1}")
        chosen = [page for page in shown if page not in already]
        for name, selected, text in (("grey", set(chosen), None), ("black text", set(), "black"),
                                     ("grey text", set(), "grey")):
            if not chosen:
                break
            out, notes = os.path.join(folder, "out.pdf"), []
            start = time.time()
            try:
                _grey_vector("gs", source, out, selected, count, null_progress(), text=text,
                             notes=notes)
            except Exception as error:
                if "XFA" in str(error):         # refused on purpose
                    said.append(f"{name}: refused, XFA form")
                    continue
                faults.append(f"{name}: {type(error).__name__}: {error}"[:250])
                continue
            result[name + " s"] = round(time.time() - start, 1)
            warned = {page for _text, pages in notes[1:] for page in pages}
            said += [f"{name}: {note}" for note, _pages in notes[1:]]
            try:
                compare_structure(name, source, out, faults)
                after = look(out, shown)
                for page in shown:
                    share = different(before[page], after[page], page in selected)
                    if share <= CHANGED or text == "grey" or page in warned:
                        continue
                    if page in selected and only_the_viewers_differ(
                            source, out, page, before[page], share):
                        said.append(f"{name}: page {page + 1}: the viewers disagree")
                    else:
                        faults.append(f"{name}: page {page + 1} looks different ({share:.2%})")
                if selected:
                    left = inks(out, 0, shown[-1])
                    if left is None and measured is not None:
                        faults.append(f"{name}: Ghostscript cannot read the result")
                    for page in selected:
                        if left and left[page] and page not in warned:
                            faults.append(f"{name}: page {page + 1} still needs colour")
            except Exception as error:
                faults.append(f"{name}: result: {type(error).__name__}: {error}"[:250])
    return result


def compare_structure(name, source, out, faults):
    import pikepdf
    with pikepdf.open(source) as one, pikepdf.open(out) as other:
        if len(one.pages) != len(other.pages):
            faults.append(f"{name}: {len(one.pages)} pages became {len(other.pages)}")
            return
        for number, (a, b) in enumerate(zip(one.pages, other.pages), 1):
            try:
                boxes = [[round(float(v), 1) for v in page.mediabox] + [
                    round(float(v), 1) for v in page.cropbox] for page in (a, b)]
                marks = [len(page.obj.get("/Annots") or ()) for page in (a, b)]
            except (TypeError, ValueError, AttributeError):
                continue                # was damaged before
            if boxes[0] != boxes[1]:
                faults.append(f"{name}: page {number} has other boxes: {boxes}")
            if marks[0] != marks[1]:
                faults.append(f"{name}: page {number} had {marks[0]} annotations, has {marks[1]}")


def in_own_process(path):
    start = time.time()
    try:
        done = subprocess.run([sys.executable, __file__, "--one", str(path)], cwd=ROOT,
                              capture_output=True, text=True, errors="replace", timeout=SECONDS,
                              env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
        line = next((row[7:] for row in done.stdout.splitlines() if row.startswith("RESULT ")), None)
        found = json.loads(line) if line else {
            "kind": "crashed", "faults": [f"process ended with {done.returncode}: "
                                          + done.stderr.strip()[-250:]]}
    except subprocess.TimeoutExpired:
        found = {"kind": "slow", "faults": [f"not done after {SECONDS} s"]}
    return {"file": str(path), "s": round(time.time() - start, 1), **found}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folders", nargs="*", type=Path)
    parser.add_argument("--one", help=argparse.SUPPRESS)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--out", type=Path, default=Path(tempfile.gettempdir()) / "corpus_grey.jsonl")
    given = parser.parse_args()
    if given.one:
        print("RESULT " + json.dumps(check(given.one)), flush=True)
        os._exit(0)                     # as tests/run.py does: no teardown of pdfium
    files = sorted({path.resolve() for folder in given.folders for path in
                    ([folder] if folder.is_file() else folder.rglob("*"))
                    if path.suffix.lower() == ".pdf" and not path.name.startswith("._")})
    kinds, faulty = collections.Counter(), 0
    with ThreadPoolExecutor(given.jobs) as pool, given.out.open("w") as out:
        for found in pool.map(in_own_process, files):
            out.write(json.dumps(found) + "\n")
            out.flush()
            kinds[found["kind"]] += 1
            if found["faults"]:
                faulty += 1
                print(found["file"], *found["faults"], sep="\n    ", flush=True)
    print(f"{len(files)} files, {faulty} with faults, {dict(kinds)}. All results: {given.out}")


if __name__ == "__main__":
    main()
