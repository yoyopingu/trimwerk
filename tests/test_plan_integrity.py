"""Mechanical immutability lock for PLAN.md and structure check for PLAN-STATUS.md.

Agents under context compression are tempted to tick checkboxes or reword tasks in
PLAN.md. The SHA-256 in PLAN-STATUS.md (`plan_sha256:`) pins the plan's exact bytes.
Never update `plan_sha256` to silence a failure here — restore PLAN.md from git.
"""
import hashlib
import pathlib
import re
import tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
PLAN_PATH = REPO / "PLAN.md"
STATUS_PATH = REPO / "PLAN-STATUS.md"

_HASH_RE = re.compile(r"^plan_sha256:\s*([0-9a-f]{64})\s*$", re.MULTILINE)
_HEADING_RE = re.compile(r"^### (P\d+-\d+)\s+—", re.MULTILINE)
_TASK_ID_RE = re.compile(r"\bP\d+-\d+\b")
_REQUIRED_SECTIONS = (
    "## Completed tasks",
    "## In progress",
    "## Decision log",
    "## Discovered follow-up tasks",
)
_HASH_MESSAGE = (
    "PLAN.md is IMMUTABLE (hash mismatch). Do NOT update plan_sha256 to make this pass. "
    "Restore PLAN.md via `git restore --source=HEAD -- PLAN.md` (or git checkout) and "
    "record progress/tasks in PLAN-STATUS.md. Only the owner may intentionally change PLAN.md."
)


def _section_text(status_text, heading):
    """Body of a `## <heading>` section up to the next level-2 heading or EOF."""
    lines = status_text.splitlines(keepends=True)
    out, inside = [], False
    for line in lines:
        if line.startswith("## "):
            if inside:
                break
            inside = line.strip() == heading
            continue
        if inside:
            out.append(line)
    return "".join(out)


def _check_hash(plan_bytes, status_text):
    m = _HASH_RE.search(status_text)
    if not m:
        return ["PLAN-STATUS.md has no non-empty `plan_sha256: <64 hex>` header line"]
    expected = m.group(1)
    actual = hashlib.sha256(plan_bytes).hexdigest()
    if actual != expected:
        return [f"{_HASH_MESSAGE} (expected {expected}, actual {actual})"]
    return []


def _check_sections(status_text):
    errors = []
    for heading in _REQUIRED_SECTIONS:
        if not re.search(rf"^{re.escape(heading)}\s*$", status_text, re.MULTILINE):
            errors.append(f"PLAN-STATUS.md is missing required section `{heading}`")
    return errors


def _check_task_ids(plan_text, status_text):
    errors = []
    headings = _HEADING_RE.findall(plan_text)
    seen, duplicates = set(), set()
    for tid in headings:
        if tid in seen:
            duplicates.add(tid)
        seen.add(tid)
    if duplicates:
        errors.append(
            "Duplicate task IDs in PLAN.md headings: " + ", ".join(sorted(duplicates)))

    valid = set(headings)
    for section in ("## Completed tasks", "## In progress"):
        body = _section_text(status_text, section)
        bogus = sorted({tid for tid in _TASK_ID_RE.findall(body) if tid not in valid})
        if bogus:
            errors.append(
                f"Bogus task ID(s) in PLAN-STATUS.md `{section}` not in PLAN.md: "
                + ", ".join(bogus))
    return errors


def check_plan_integrity(plan_path, status_path):
    """Return a list of integrity error strings for a (plan, status) file pair.

    Parameterized by path so negative tests run on temp files without touching the
    repository's real PLAN.md or PLAN-STATUS.md. Forks without PLAN.md skip cleanly.
    """
    plan_path = pathlib.Path(plan_path)
    status_path = pathlib.Path(status_path)
    if not plan_path.exists():
        return []
    if not status_path.exists():
        return [f"PLAN-STATUS.md is missing next to {plan_path.name}"]
    plan_bytes = plan_path.read_bytes()
    status_text = status_path.read_text(encoding="utf-8")
    return (
        _check_hash(plan_bytes, status_text)
        + _check_sections(status_text)
        + _check_task_ids(plan_bytes.decode("utf-8"), status_text)
    )


def test_plan_md_matches_locked_sha256():
    if not PLAN_PATH.exists():
        return "skipped: PLAN.md not present"
    errors = _check_hash(PLAN_PATH.read_bytes(), STATUS_PATH.read_text(encoding="utf-8"))
    assert not errors, "\n".join(errors)


def test_plan_status_references_only_real_task_ids_and_no_duplicate_tasks():
    if not PLAN_PATH.exists():
        return "skipped: PLAN.md not present"
    errors = _check_task_ids(
        PLAN_PATH.read_text(encoding="utf-8"), STATUS_PATH.read_text(encoding="utf-8"))
    assert not errors, "\n".join(errors)


def test_plan_status_has_required_sections():
    if not PLAN_PATH.exists():
        return "skipped: PLAN.md not present"
    status_text = STATUS_PATH.read_text(encoding="utf-8")
    errors = _check_sections(status_text)
    if not _HASH_RE.search(status_text):
        errors.append("PLAN-STATUS.md has no non-empty `plan_sha256:` header line")
    assert not errors, "\n".join(errors)


def test_integrity_helper_flags_edited_plan_bogus_ids_and_wiped_sections():
    plan_text = "# Plan\n\n### P1-01 — One\n\n### P1-02 — Two\n"
    with tempfile.TemporaryDirectory(prefix="plan_lock_test_") as folder:
        plan_p = pathlib.Path(folder) / "PLAN.md"
        status_p = pathlib.Path(folder) / "PLAN-STATUS.md"
        status_text = (
            f"plan_sha256: {hashlib.sha256(plan_text.encode()).hexdigest()}\n\n"
            "## Completed tasks\n\n| P1-01 | abc | 5 passed | 2027-01-01 |\n\n"
            "## In progress\n\nNone\n\n"
            "## Decision log\n\nNone\n\n"
            "## Discovered follow-up tasks\n\nNone\n"
        )
        plan_p.write_text(plan_text, encoding="utf-8")
        status_p.write_text(status_text, encoding="utf-8")
        assert check_plan_integrity(plan_p, status_p) == []

        # 1. Any byte edit to PLAN.md fails the hash lock even if everything else matches.
        plan_p.write_text(plan_text + "\nEdited line.\n", encoding="utf-8")
        errs = check_plan_integrity(plan_p, status_p)
        assert errs and any("IMMUTABLE" in e for e in errs), errs
        plan_p.write_text(plan_text, encoding="utf-8")

        # 2. Invented task IDs in Completed / In progress sections and duplicate
        #    PLAN.md headings fail.
        bad_status = status_text.replace(
            "| P1-01 |", "| P99-99 |\n\nP1-77 referenced in prose\n\n| P1-01 |")
        status_p.write_text(bad_status, encoding="utf-8")
        plan_p.write_text(plan_text + "\n### P1-01 — Duplicate\n", encoding="utf-8")
        errs = check_plan_integrity(plan_p, status_p)
        assert any("P99-99" in e and "P1-77" in e for e in errs), errs
        assert any("Duplicate task IDs" in e and "P1-01" in e for e in errs), errs

        # 3. Wiping a required section or plan_sha256 fails.
        status_p.write_text(
            status_text.replace("## Decision log\n", ""), encoding="utf-8")
        errs = check_plan_integrity(plan_p, status_p)
        assert any("## Decision log" in e for e in errs), errs

        status_p.write_text(
            re.sub(r"^plan_sha256:.*$", "plan_sha256: ", status_text, flags=re.M),
            encoding="utf-8")
        errs = check_plan_integrity(plan_p, status_p)
        assert any("plan_sha256" in e for e in errs), errs


def test_integrity_helper_skips_cleanly_when_plan_absent():
    with tempfile.TemporaryDirectory(prefix="plan_lock_skip_") as folder:
        plan_p = pathlib.Path(folder) / "PLAN.md"
        status_p = pathlib.Path(folder) / "PLAN-STATUS.md"
        status_p.write_text("anything", encoding="utf-8")
        assert check_plan_integrity(plan_p, status_p) == []
