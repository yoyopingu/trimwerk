"""Regression checks for the isolated runner, using real stdlib-only workers."""
import contextlib
import inspect
import io
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from tests import run as runner


# Use the same OS lock in the helper and probe. The OS releases it even when
# a helper cannot run cleanup. A ready marker distinguishes death from a helper
# that has not started. No process IDs are needed in the test's cleanup path.
def _lock(fd):
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


_FAKE_WORKER = "import os, pathlib, signal, subprocess, sys, time\n" + inspect.getsource(_lock) + """
root = pathlib.Path(__file__).parent
stop = root / 'stop'

def hold(name):
    file = (root / (name + '.lock')).open('w+b')
    file.write(b'0')
    file.flush()
    file.seek(0)
    _lock(file.fileno())
    (root / (name + '.ready')).touch()
    return file

def bounded_wait():
    deadline = time.monotonic() + 24
    while root.exists() and not stop.exists() and time.monotonic() < deadline:
        time.sleep(0.025)

case = sys.argv[-1]
if case == 'helper':
    with hold('grandchild'):
        bounded_wait()
        if root.exists():
            (root / 'grandchild.ack').touch()
    sys.exit(0)

assert sys.argv[1] == '--worker'
if case in ('test_timeout', 'test_inherited'):
    subprocess.Popen([sys.executable, '-u', __file__, 'helper'])
    deadline = time.monotonic() + 4
    while not (root / 'grandchild.ready').exists():
        assert time.monotonic() < deadline, 'grandchild did not start'
        time.sleep(0.025)
    if case == 'test_timeout':
        with hold('worker'):
            print('  PASS  test_last_completed')
            print('timings:', '--timings' in sys.argv, 'faults:', os.environ.get('PYTHONFAULTHANDLER'))
            print('partial stderr', file=sys.stderr)
            bounded_wait()
elif case == 'test_crash':
    print('  PASS  test_partial_before_crash')
    print('90 passed, 0 failed')
    if os.name == 'posix':
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.kill(os.getpid(), signal.SIGSEGV)
    os._exit(7)
elif case == 'test_malformed':
    print('5 passed, a lot failed')
    os._exit(0)
elif case == 'test_oversized':
    print('9' * 5000 + ' passed, 0 failed')
    os._exit(0)
elif case == 'test_trailing':
    print('3 passed, 1 failed')
    print('not a final summary')
    os._exit(1)
elif case == 'test_failure':
    print('detail 3 passed, lots failed')
    print('2 passed, 1 failed')
    os._exit(1)

print('  PASS  test_clean_worker')
print('1 passed, 0 failed')
os._exit(0)
"""


def _released(root, name):
    if not (root / f"{name}.ready").exists():
        return False
    try:
        with (root / f"{name}.lock").open("r+b") as file:
            _lock(file.fileno())
        return True
    except OSError:
        return False


def _wait_for(predicate, seconds=5):
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.025)
    return True


@contextlib.contextmanager
def _fake_worker(*helpers, cooperative=False):
    root = pathlib.Path(tempfile.mkdtemp(prefix="trimwerk_runner_test_"))
    script = root / "worker.py"
    script.write_text(_FAKE_WORKER, encoding="utf-8")
    try:
        with patch.object(runner, "__file__", str(script)):
            yield root, script
    finally:
        (root / "stop").touch()
        # If a helper failed to start or honor stop, keep the marker rather
        # than removing it under a late helper. Their lifetimes are bounded.
        def all_stopped():
            if cooperative and not (root / "grandchild.ack").exists():
                return False
            return all(_released(root, name) for name in helpers)

        if _wait_for(all_stopped):
            shutil.rmtree(root)


def _capture(*names, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = runner.isolated(dict.fromkeys(names), **kwargs)
    return rc, out.getvalue()


def test_isolated_timeout_stops_the_tree_and_continues():
    with _fake_worker("worker", "grandchild") as (root, _):
        start = time.monotonic()
        rc, out = _capture("test_timeout", "test_ok", timings=True, timeout_s=5)
        assert time.monotonic() - start < 20, out
        assert rc == 1, out
        assert "!! test_timeout TIMED OUT after 5s\n  last test: test_last_completed" in out, out
        assert "PASS  test_last_completed" in out and "partial stderr" in out, out
        assert "timings: True faults: 1" in out, out
        assert out.index("TIMED OUT") < out.index("=== test_ok ===") < out.index("PASS  test_clean_worker")
        assert out.rstrip().endswith("1 passed, 0 failed, 1 module(s) timed out"), out
        assert _wait_for(lambda: all(_released(root, name) for name in ("worker", "grandchild"))), out
        assert not (root / "grandchild.ack").exists(), "helper stopped cooperatively rather than being killed"


def test_isolated_does_not_wait_for_inherited_output_handles():
    with _fake_worker("grandchild", cooperative=True) as (root, _):
        start = time.monotonic()
        rc, out = _capture("test_inherited", timeout_s=30)
        assert time.monotonic() - start < 12, out
        assert rc == 0 and out.rstrip().endswith("1 passed, 0 failed"), out
        assert (root / "grandchild.ready").exists(), out
        assert not _released(root, "grandchild"), "the inherited-handle helper must still be running"


def test_isolated_counts_only_final_consistent_summaries():
    with _fake_worker():
        rc, out = _capture("test_crash", "test_malformed", "test_oversized", "test_trailing",
                           "test_failure", "test_ok")
    assert rc == 1 and "PASS  test_partial_before_crash" in out, out[-1000:]
    for case in ("test_crash", "test_malformed", "test_oversized", "test_trailing"):
        assert f"!! {case} exited" in out, out[-1000:]
    assert out.rstrip().endswith("3 passed, 1 failed, 4 module(s) crashed"), out[-1000:]


def test_isolated_flushes_the_module_header_before_spawn():
    class Stream(io.StringIO):
        def flush(self):
            self.flushed = self.getvalue()

    stream, seen, popen = Stream(), [], subprocess.Popen

    def spawn(argv, **kwargs):
        seen.append((argv, stream.flushed))
        return popen(argv, **kwargs)

    with _fake_worker() as (_, script):
        with patch.object(runner.subprocess, "Popen", spawn), contextlib.redirect_stdout(stream):
            assert runner.isolated({"test_ok": None}) == 0
    assert seen == [([sys.executable, "-u", str(script), "--worker", "test_ok"], "=== test_ok ===\n")]


def _cli(*options):
    script = pathlib.Path(runner.__file__).resolve()
    return subprocess.run([sys.executable, str(script), *options],
                          cwd=script.parent.parent, capture_output=True, text=True, timeout=30)


def test_cli_accepts_module_timeout_and_preserves_one_process():
    selector = "plan_integrity::test_plan_md_matches_locked_sha256"
    for flags in (("--module-timeout", "20"), ("--module-timeout=20",)):
        result = _cli(*flags, selector)
        assert result.returncode == 0 and "=== test_plan_integrity ===" in result.stdout, result
    result = _cli("--module-timeout=0.001", selector)
    assert result.returncode == 1 and "test_plan_integrity TIMED OUT after 0.001s" in result.stdout, result
    # A tiny override should have no effect in the intentional single-process mode.
    result = _cli("--one-process", "--module-timeout", "0.001", selector)
    assert result.returncode == 0 and "1 passed, 0 failed" in result.stdout, result
    assert "=== test_plan_integrity ===" not in result.stdout, result


def test_cli_rejects_invalid_module_timeouts():
    for flags in (("--module-timeout",), ("--module-timeout", "bogus"), ("--module-timeout=nan",),
                  ("--module-timeout=inf",), ("--module-timeout=0",)):
        result = _cli(*flags)
        assert result.returncode == 2 and "--module-timeout" in result.stderr, result
