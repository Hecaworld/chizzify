"""Cross-process locking for publication attempt records."""

import os

from pathlib import Path
from contextlib import contextmanager


class AttemptBusy(RuntimeError):
    """Another process currently owns this publication attempt."""


@contextmanager
def attempt_lock(marker):
    """Acquire a non-blocking OS lock for one publication attempt.

    The operating system releases the lock when the process exits.
    Lock files are intentionally retained to avoid inode races.
    """

    marker = Path(marker)

    lock_path = marker.with_name(
        marker.name + ".lock"
    )

    fd = os.open(
        str(lock_path),
        os.O_CREAT | os.O_RDWR
        | getattr(os, "O_BINARY", 0),
        0o600
    )

    acquired = False

    try:
        if os.name == "nt":
            import msvcrt

            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\0")

            os.lseek(fd, 0, os.SEEK_SET)

            try:
                msvcrt.locking(
                    fd,
                    msvcrt.LK_NBLCK,
                    1
                )
            except OSError as exc:
                raise AttemptBusy(
                    "Publication attempt is currently busy."
                ) from exc

        elif os.name == "posix":
            import fcntl

            try:
                fcntl.flock(
                    fd,
                    fcntl.LOCK_EX | fcntl.LOCK_NB
                )
            except BlockingIOError as exc:
                raise AttemptBusy(
                    "Publication attempt is currently busy."
                ) from exc

        else:
            raise RuntimeError(
                "Publication locking unsupported on this system."
            )

        acquired = True

        yield

    finally:
        try:
            if acquired:
                if os.name == "nt":
                    os.lseek(fd, 0, os.SEEK_SET)

                    msvcrt.locking(
                        fd,
                        msvcrt.LK_UNLCK,
                        1
                    )

                elif os.name == "posix":
                    fcntl.flock(
                        fd,
                        fcntl.LOCK_UN
                    )
        finally:
            os.close(fd)
