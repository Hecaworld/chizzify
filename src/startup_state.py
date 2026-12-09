"""Folder-specific, cross-platform scheduling suspension."""

import os
import tempfile
from pathlib import Path
from contextlib import contextmanager
from publish_lock import attempt_lock, AttemptBusy
import time

ROOT = Path(__file__).resolve().parents[1]
MARKER = ROOT / ".scheduler-paused"


@contextmanager
def admission_lock(timeout=10):
    """Serialize suspension changes and job admission."""
    deadline = time.monotonic() + timeout

    while True:
        lock = attempt_lock(MARKER)

        try:
            lock.__enter__()
        except AttemptBusy:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "Scheduler admission lock is busy. Try again."
                )
            time.sleep(0.05)
            continue

        break

    try:
        yield
    finally:
        lock.__exit__(None, None, None)


def is_paused():
    """Fail safely if the marker cannot be inspected."""
    try:
        MARKER.lstat()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _pause_unlocked():
    """Atomically suspend future scheduled jobs."""
    fd, temporary = tempfile.mkstemp(
        prefix=".scheduler-pause-",
        dir=str(MARKER.parent)
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("Automatic scheduling suspended.\n")
            f.flush()
            os.fsync(f.fileno())

        os.replace(temporary, MARKER)

    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass

    if not is_paused():
        raise RuntimeError(
            "Scheduling suspension could not be verified."
        )


def _resume_unlocked():
    """Resume scheduling without changing saved schedules."""
    try:
        MARKER.unlink()
    except FileNotFoundError:
        pass

    if is_paused():
        raise RuntimeError(
            "Scheduling resumption could not be verified."
        )


def pause():
    """Suspend new job admissions."""
    with admission_lock():
        _pause_unlocked()


def resume():
    """Allow new job admissions."""
    with admission_lock():
        _resume_unlocked()
