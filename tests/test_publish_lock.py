"""Publication attempt locking regression tests."""

import os
import sys
import tempfile
import subprocess
import unittest

from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"

sys.path.insert(0, str(SRC))

from publish_lock import attempt_lock, AttemptBusy


class PublicationLockTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.marker = self.root / "attempt.json"

        self.marker.write_text('{"ok": false}')

    def child(self, marker, code):

        script = (
            "import sys, os\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from publish_lock import attempt_lock, AttemptBusy\n"
            "marker = Path(sys.argv[2])\n"
            + code
        )

        return subprocess.run(
            [
                sys.executable,
                "-c",
                script,
                str(SRC),
                str(marker)
            ],
            capture_output=True,
            text=True,
            timeout=15
        )

    def test_lock_acquired(self):
        with attempt_lock(self.marker):
            self.assertTrue(
                self.marker.with_name(
                    "attempt.json.lock"
                ).exists()
            )

    def test_lock_released_after_exit(self):
        with attempt_lock(self.marker):
            pass

        with attempt_lock(self.marker):
            pass

    def test_lock_released_after_exception(self):
        with self.assertRaises(ValueError):
            with attempt_lock(self.marker):
                raise ValueError("Test failure")

        with attempt_lock(self.marker):
            pass

    def test_second_process_blocked(self):
        with attempt_lock(self.marker):

            result = self.child(
                self.marker,
                """
try:
    with attempt_lock(marker):
        sys.exit(1)
except AttemptBusy:
    sys.exit(0)
"""
            )

        self.assertEqual(
            result.returncode,
            0,
            result.stderr
        )

    def test_second_process_allowed_after_release(self):
        with attempt_lock(self.marker):
            pass

        result = self.child(
            self.marker,
            """
with attempt_lock(marker):
    print("LOCK ACQUIRED")
"""
        )

        self.assertEqual(
            result.returncode,
            0,
            result.stderr
        )

        self.assertIn(
            "LOCK ACQUIRED",
            result.stdout
        )

    def test_crashed_process_releases_lock(self):
        result = self.child(
            self.marker,
            """
with attempt_lock(marker):
    os._exit(17)
"""
        )

        self.assertEqual(result.returncode, 17)

        with attempt_lock(self.marker):
            pass

    def test_independent_attempts_not_blocked(self):
        other = self.root / "other.json"

        with attempt_lock(self.marker):
            with attempt_lock(other):
                pass

    def test_record_not_modified(self):
        before = self.marker.read_bytes()

        with attempt_lock(self.marker):
            pass

        self.assertEqual(
            self.marker.read_bytes(),
            before
        )

    def test_existing_lock_file_not_a_lockout(self):
        lock = self.marker.with_name(
            "attempt.json.lock"
        )

        lock.write_bytes(b"\0")

        with attempt_lock(self.marker):
            pass

    @unittest.skipUnless(
        os.name == "posix",
        "POSIX permission test"
    )
    def test_private_lock_permissions(self):
        with attempt_lock(self.marker):
            lock = self.marker.with_name(
                "attempt.json.lock"
            )

            self.assertEqual(
                lock.stat().st_mode & 0o777,
                0o600
            )


if __name__ == "__main__":
    unittest.main()
