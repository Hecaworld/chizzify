"""Offline storage durability and credential concurrency tests."""

import json
import os
import stat
import sys
import tempfile
import threading
import unittest

from pathlib import Path
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import accounts
import multi_accounts as A


class PublishingDurabilityTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "record.json"

    def test_atomic_replacement(self):
        A.atomic(self.path, {"stage": "started"})

        expected = {
            "stage": "published",
            "media_id": "123456789"
        }

        A.atomic(self.path, expected)

        self.assertEqual(
            json.loads(self.path.read_text()),
            expected
        )

        self.assertEqual(
            list(self.path.parent.iterdir()),
            [self.path]
        )

    @unittest.skipUnless(
        os.name == "posix",
        "POSIX file permissions required"
    )
    def test_private_permissions(self):
        A.atomic(self.path, {"test": "value"})

        mode = stat.S_IMODE(
            self.path.stat().st_mode
        )

        self.assertEqual(mode, 0o600)

    def test_disk_synchronization(self):
        with patch.object(
            A.os, "fsync", wraps=os.fsync
        ) as sync:

            A.atomic(self.path, {"ok": True})

            expected = 2 if os.name == "posix" else 1

            self.assertEqual(
                sync.call_count, expected
            )

    def test_failed_serialization_preserves_record(self):
        original = {"stage": "ready_to_publish"}

        A.atomic(self.path, original)

        with self.assertRaises(TypeError):
            A.atomic(
                self.path,
                {"invalid": object()}
            )

        self.assertEqual(
            json.loads(self.path.read_text()),
            original
        )

        self.assertEqual(
            list(self.path.parent.iterdir()),
            [self.path]
        )

    def test_credentials_restored_after_failure(self):
        key = "FB_PAGE_ACCESS_TOKEN"

        self.assertIn(key, accounts.KEYS)

        with patch.dict(
            os.environ, {key: "original-token"}
        ):
            before = {
                k: os.environ.get(k)
                for k in accounts.KEYS
            }

            with self.assertRaises(RuntimeError):
                with A.credentials({
                    "credentials": {
                        key: "temporary-token"
                    }
                }):
                    self.assertEqual(
                        os.environ[key],
                        "temporary-token"
                    )

                    raise RuntimeError(
                        "Simulated publishing failure"
                    )

            after = {
                k: os.environ.get(k)
                for k in accounts.KEYS
            }

            self.assertEqual(before, after)

    def test_concurrent_credential_isolation(self):
        key = "FB_PAGE_ACCESS_TOKEN"

        first_entered = threading.Event()
        second_attempting = threading.Event()
        second_entered = threading.Event()
        release_first = threading.Event()

        def first():
            with A.credentials({
                "credentials": {key: "account-one"}
            }):
                first_entered.set()

                if not release_first.wait(5):
                    raise RuntimeError("Test timeout")

                return os.environ[key]

        def second():
            second_attempting.set()

            with A.credentials({
                "credentials": {key: "account-two"}
            }):
                second_entered.set()
                return os.environ[key]

        with patch.dict(
            os.environ, {key: "original-token"}
        ):
            with ThreadPoolExecutor(
                max_workers=2
            ) as pool:

                f1 = pool.submit(first)

                try:
                    self.assertTrue(
                        first_entered.wait(2)
                    )

                    f2 = pool.submit(second)

                    self.assertTrue(
                        second_attempting.wait(2)
                    )

                    self.assertFalse(
                        second_entered.wait(0.2),
                        "Concurrent credential overlap"
                    )

                    self.assertEqual(
                        os.environ[key],
                        "account-one"
                    )

                finally:
                    release_first.set()

                self.assertEqual(
                    f1.result(timeout=5),
                    "account-one"
                )

                self.assertEqual(
                    f2.result(timeout=5),
                    "account-two"
                )

            self.assertEqual(
                os.environ[key],
                "original-token"
            )


if __name__ == "__main__":
    unittest.main()
