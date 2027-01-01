#!/usr/bin/env python3
"""
Trimwerk regression suite — runs without pytest.

    python3 tests/run.py               everything, one process per module
    python3 tests/run.py zoom render   modules matching either name
    python3 tests/run.py pdfx::test_images_come_down_to_press_resolution
    python3 tests/run.py --timings      per-test and per-module timings
    python3 tests/run.py --module-timeout 300   per-module timeout (default 180s)
    python3 tests/run.py --one-process everything in a single process

pytest works too, and is the nicer way to run one test or read a failure:

    pytest tests/ -x -k thumbnail

Both are kept. The system interpreter this app runs on has PyQt6, pypdfium2,
pikepdf, reportlab and img2pdf but no pytest, so a suite that needed pytest
would be a suite the app's own machine could not run.

Why a process per module
------------------------
A full run in one process dies of a heap fault roughly three times in eight,
deep in, after most of the tests have already reported PASS. The printing
checks also faulted when many dialogs and pdfium renders shared one module;
they now run in smaller behavior modules. A full pass uses one child process
per module so native state does not carry across subjects.

That is a way around the fault, not a fix for it. --one-process is kept so the
next person to look at it has the reproduction to hand.
"""
import faulthandler
import importlib
import math
import os
import pathlib
import re
import shutil
import signal
import subprocess
import tempfile
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HERE = pathlib.Path(__file__).parent
DEFAULT_MODULE_TIMEOUT = 180
_SUMMARY_RE = re.compile(r"^([0-9]{1,12}) passed, ([0-9]{1,12}) failed$")


def _selection(patterns):
    """Resolve a module filter or an exact module::test selector before Qt loads."""
    stems = sorted(f.stem for f in HERE.glob("test_*.py"))
    if not patterns:
        return {stem: None for stem in stems}
    chosen = {}
    for pattern in patterns:
        if "::" in pattern:
            module, test = pattern.split("::", 1)
            stem = module if module.startswith("test_") else f"test_{module}"
            if stem not in stems or not test.startswith("test_"):
                raise ValueError(f"unknown test selector: {pattern}")
            if stem not in chosen:
                chosen[stem] = set()
            if chosen[stem] is not None:
                chosen[stem].add(test)
        else:
            matches = [pattern] if pattern in stems else [
                stem for stem in stems if pattern in stem]
            if not matches:
                raise ValueError(f"no test module matches: {pattern}")
            for stem in matches:
                chosen[stem] = None
    return chosen


def _validate_timeout(timeout_s):
    """A module timeout must be a finite, positive number of seconds."""
    try:
        value = float(timeout_s)
    except (TypeError, ValueError):
        raise ValueError(f"module timeout must be a finite positive number: {timeout_s!r}")
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"module timeout must be a finite positive number: {timeout_s!r}")
    return value


def _cleanup_root(root):
    # A program the child started, and that outlived it, may still have a
    # file here. That is no reason to skip all modules that come after.
    for _attempt in range(10):
        shutil.rmtree(root, ignore_errors=True)
        if not os.path.exists(root):
            break
        time.sleep(0.2)
    else:
        print(f"  (left behind: {root})", flush=True)


def _run_child(args, **options):
    # The child exits with live native workers. Only after it has exited can
    # we safely remove its private fixtures, preview files and settings.
    # Used by --one-process, which wants live terminal output and no timeout.
    root = tempfile.mkdtemp(prefix="trimwerk_")
    try:
        return subprocess.run(
            [sys.executable, "-u", __file__, "--worker", *args],
            env=dict(os.environ, TMPDIR=root, TEMP=root, TMP=root,
                     PYTHONFAULTHANDLER="1"), **options)
    finally:
        _cleanup_root(root)


def _kill_process_tree(proc):
    """End a hung worker and its descendants before their logs are read."""
    if os.name == "nt":
        # Windows leaves children running when the parent ends, and once the
        # parent is gone taskkill cannot walk from it to them: taskkill first.
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=15, check=False)
        except Exception:
            pass
    else:
        # Workers start their own session, so pgid == proc.pid covers every
        # descendant that stayed in the group. A survivor outside the group
        # cannot block us: its output went to a regular file, not a pipe.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _run_isolated_module(args, timeout_s):
    """Run one worker into regular files with a timeout.

    Returns (returncode, timed_out, stdout_text, stderr_text). Regular files
    never block waiting for a grandchild-held pipe EOF after os._exit, and the
    parent waits only on the child's own PID.
    """
    root = pathlib.Path(tempfile.mkdtemp(prefix="trimwerk_"))
    out_path = root / "stdout.log"
    err_path = root / "stderr.log"
    try:
        env = dict(os.environ, TMPDIR=str(root), TEMP=str(root), TMP=str(root),
                   PYTHONFAULTHANDLER="1", PYTHONIOENCODING="utf-8")
        popen_kwargs = {}
        if os.name == "posix":
            popen_kwargs["start_new_session"] = True
        with open(out_path, "wb") as f_out, open(err_path, "wb") as f_err:
            proc = subprocess.Popen(
                [sys.executable, "-u", __file__, "--worker", *args],
                stdin=subprocess.DEVNULL, stdout=f_out, stderr=f_err,
                env=env, **popen_kwargs)
            timed_out = False
            try:
                returncode = proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                _kill_process_tree(proc)
                timed_out = True
            except BaseException:
                _kill_process_tree(proc)
                raise
        if timed_out:
            returncode = proc.returncode
        # Child redirected by PYTHONIOENCODING writes UTF-8; native crashes can
        # still cut a UTF-8 sequence in half, so decoding must never raise.
        try:
            out = out_path.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            out = ""
        try:
            err = err_path.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            err = ""
        return returncode, timed_out, out, err
    finally:
        # Logs are read above, before rmtree removes their directory.
        _cleanup_root(root)


def _summary_of(stdout_text):
    """Return (passed, failed) from the authoritative final summary line, or None.

    Only the last non-empty stdout line counts: tests themselves can print
    summary-shaped lines, so an earlier match is not the module's verdict.
    """
    for line in reversed(stdout_text.splitlines()):
        if line.strip():
            match = _SUMMARY_RE.match(line.strip())
            if match:
                return int(match.group(1)), int(match.group(2))
            return None
    return None


def _last_test_hint(stdout_text):
    """Best clue to the test a timed-out worker last reported on."""
    lines = [line.strip() for line in stdout_text.splitlines() if line.strip()]
    for line in reversed(lines):
        done = re.match(r"^(?:PASS|FAIL)\s+(\S+)", line)
        if done:
            return done.group(1)
        header = re.search(r"test_\w+", line)
        if header:
            return header.group(0)
    return lines[-1][:200] if lines else ""


def _write_stderr_tail(err):
    if not err:
        return
    tail = err[-12000:]
    sys.stdout.write(tail)
    if not tail.endswith("\n"):
        sys.stdout.write("\n")


def isolated(selection, timings=False, timeout_s=DEFAULT_MODULE_TIMEOUT):
    """One child process per module under timeout_s. Returns the exit code.

    Only an authoritative final summary line consistent with exit status 0 or 1
    (rc 0 means failed == 0, rc 1 means failed > 0) enters passed/failed. Crashed
    and timed-out modules still have their partial output echoed, but count as
    crashed/timed out modules instead of partial passes, and make exit non-zero.
    """
    timeout_s = _validate_timeout(timeout_s)
    passed = failed = crashed = timed_out = 0
    for stem, names in selection.items():
        args = [stem] if names is None else [f"{stem}::{name}" for name in sorted(names)]
        if timings:
            args.insert(0, "--timings")
        # Flushed before spawn so a hung module is already named in CI output.
        print(f"=== {stem} ===", flush=True)
        start = time.perf_counter()
        returncode, did_timeout, out, err = _run_isolated_module(args, timeout_s)
        elapsed = time.perf_counter() - start
        sys.stdout.write(out)
        if out and not out.endswith("\n"):
            sys.stdout.write("\n")
        if did_timeout:
            timed_out += 1
            sys.stdout.write(f"  !! {stem} TIMED OUT after {timeout_s:g}s\n")
            hint = _last_test_hint(out)
            if hint:
                sys.stdout.write(f"  last test: {hint}\n")
            _write_stderr_tail(err)
        else:
            summary = _summary_of(out) if returncode in (0, 1) else None
            consistent = (
                summary is not None
                and ((returncode == 0 and summary[1] == 0)
                     or (returncode == 1 and summary[1] > 0))
            )
            if consistent:
                passed += summary[0]
                failed += summary[1]
            else:
                # An ordinary assertion failure exits 1 with failed > 0 after
                # its summary. A signal, timeout or missing/inconsistent summary
                # is a module crash, not a set of passing tests.
                crashed += 1
                sys.stdout.write(f"  !! {stem} exited {returncode}\n")
                _write_stderr_tail(err)
        if timings:
            print(f"  MODULE {stem}: {elapsed:.3f}s wall")
        sys.stdout.flush()
    summary_line = f"{passed} passed, {failed} failed"
    if crashed:
        summary_line += f", {crashed} module(s) crashed"
    if timed_out:
        summary_line += f", {timed_out} module(s) timed out"
    print(f"\n{summary_line}", flush=True)
    return 0 if not (failed or crashed or timed_out) else 1


def main(selection, timings=False):
    # Importing support starts QApplication and builds fixtures. A single-test
    # run should only pay that cost in the child that actually runs the test.
    from tests import support
    from PyQt6.QtCore import QEvent

    # App startup redirects faults to a temporary file. Point faulthandler at
    # stderr so the parent captures native stacks in its per-module stderr log.
    faulthandler.enable(file=sys.stderr, all_threads=True)
    passed = failed = 0
    for stem, selected_names in selection.items():
        import_start = time.perf_counter()
        mod = importlib.import_module(f"tests.{stem}")
        tests = [v for k, v in sorted(vars(mod).items())
                 if k.startswith("test_") and callable(v)
                 and getattr(v, "__module__", None) == mod.__name__
                 and (selected_names is None or k in selected_names)]
        if selected_names is not None:
            missing = selected_names - {t.__name__ for t in tests}
            if missing:
                print(f"unknown test in {stem}: {', '.join(sorted(missing))}")
                failed += len(missing)
        if not tests:
            continue
        print(f"\n{stem}")
        for t in tests:
            start = time.perf_counter()
            try:
                # processEvents() alone leaves deleteLater() queued indefinitely.
                # Deliver deletions between tests while the GUI thread owns Qt.
                try:
                    note = t()
                finally:
                    support._app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                extra = f"  ({note})" if isinstance(note, str) else ""
                duration = f" [{time.perf_counter() - start:.3f}s]" if timings else ""
                print(f"  PASS  {t.__name__}{duration}{extra}")
                passed += 1
            except Exception as e:
                duration = f" [{time.perf_counter() - start:.3f}s]" if timings else ""
                print(f"  FAIL  {t.__name__}{duration}: {e}\n{traceback.format_exc()}")
                failed += 1
        if timings:
            print(f"  TESTS {stem}: {time.perf_counter() - import_start:.3f}s including import")
    # Stop what is still running in the background, as the app does when it is
    # closed. Ghostscript would go on writing into a folder the parent deletes.
    from tools.jobs import cancel_all
    cancel_all()
    # Print the summary after shutdown cleanup so a cancel_all() failure cannot
    # leave a summary behind that disagrees with how the worker actually ended.
    print(f"\n{passed} passed, {failed} failed")
    sys.stdout.flush()
    # Skip Qt / daemon-thread teardown, which segfaults harmlessly on the way
    # out and would turn a green run into a non-zero exit.
    os._exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    raw_args = sys.argv[1:]
    patterns = []
    flags = []
    timeout_s = DEFAULT_MODULE_TIMEOUT
    i = 0
    while i < len(raw_args):
        arg = raw_args[i]
        value_text = None
        if arg == "--module-timeout":
            if i + 1 >= len(raw_args):
                print("--module-timeout needs SECONDS", file=sys.stderr)
                raise SystemExit(2)
            value_text = raw_args[i + 1]
            i += 1
        elif arg.startswith("--module-timeout="):
            value_text = arg.split("=", 1)[1]
        if value_text is not None:
            try:
                timeout_s = _validate_timeout(float(value_text))
            except ValueError:
                print(f"invalid --module-timeout: {value_text}", file=sys.stderr)
                raise SystemExit(2)
        elif arg.startswith("--"):
            flags.append(arg)
        else:
            patterns.append(arg)
        i += 1
    try:
        unknown = [a for a in flags if a not in
                   ("--one-process", "--timings", "--worker")]
        if unknown:
            raise ValueError(f"unknown option: {', '.join(unknown)}")
        selection = _selection(patterns)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(2)
    if "--worker" in flags:
        main(selection, "--timings" in flags)
    elif "--one-process" in flags:
        # Intentional heap-fault reproduction: keep live output and no timeout.
        raise SystemExit(_run_child(raw_args).returncode)
    else:
        raise SystemExit(isolated(selection, "--timings" in flags, timeout_s=timeout_s))
