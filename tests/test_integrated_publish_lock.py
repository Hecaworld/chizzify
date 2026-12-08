"""Integrated dispatcher and reconciliation locking tests."""

import sys
import json
import hashlib
import tempfile
import unittest
import types

from pathlib import Path
from unittest.mock import patch, Mock
from contextlib import nullcontext

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "src")
)

import multi_accounts as A
import multi_publish as M
import publish_reconcile as R

from publish_lock import attempt_lock, AttemptBusy


class IntegratedPublishingLockTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.video = self.root / "test.mp4"
        self.video.write_bytes(b"test video content")

        self.store = self.root / "accounts"
        self.store.mkdir()

        self.attempts = self.store / "attempts"
        self.attempts.mkdir()

        self.destination = "instagram:123456"

        self.account = {
            "platform": "instagram",
            "name": "Test Instagram",
            "credentials": {}
        }

        self.digest = hashlib.sha256(
            self.video.read_bytes()
        ).hexdigest()

        self.marker = self.marker_for(
            self.destination
        )

        self.publisher = Mock(
            return_value="instagram_media_id:333333"
        )

        self.fake_modules = {
            "pipeline": types.SimpleNamespace(
                upload_to_youtube=Mock()
            ),
            "publishers": types.SimpleNamespace(
                post_instagram=self.publisher,
                post_facebook=Mock()
            ),
            "quota": types.SimpleNamespace()
        }

        patches = [
            patch.object(
                A, "active",
                return_value="test-profile"
            ),
            patch.object(
                A, "load",
                return_value={
                    "destinations": {
                        self.destination: True
                    }
                }
            ),
            patch.object(
                A, "registry",
                return_value={
                    self.destination: self.account
                }
            ),
            patch.object(
                A.accounts, "STORE", self.store
            ),
            patch.object(
                A, "selected",
                return_value=[
                    (self.destination, self.account)
                ]
            ),
            patch.object(
                A, "credentials",
                side_effect=lambda *a, **k: nullcontext()
            ),
            patch.dict(
                sys.modules,
                self.fake_modules
            ),
            patch.object(
                R.L, "locate",
                return_value={
                    "marker": self.marker,
                    "platform": "instagram",
                    "video_hash": self.digest
                }
            ),
            patch.object(
                R.V, "verify_instagram_media",
                return_value={
                    "ok": True,
                    "remote_verified": True,
                    "media_id": "333333",
                    "permalink": (
                        "https://www.instagram.com/reel/Test123/"
                    )
                }
            ),
        ]

        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def reconciliation_approval(self):
        result = R.reconcile(
            self.video,
            self.destination
        )

        self.assertTrue(result["ok"])
        self.assertFalse(result["changed"])

        return result["approval_id"]

    def marker_for(self, destination):
        marker_id = hashlib.sha256(
            (self.digest + destination).encode()
        ).hexdigest()

        return self.attempts / (marker_id + ".json")

    def dispatch(self):
        return M.dispatch(
            self.video,
            "Test title",
            "Test description",
            ["test"],
            ["#Test"],
            "private",
            platforms=["instagram"],
            short=True
        )

    def save_recoverable_record(self):
        record = {
            "ok": False,
            "detail": "Publication verification pending.",
            "progress": {
                "stage": "published",
                "container_id": "222222",
                "media_id": "333333"
            }
        }

        self.marker.write_text(json.dumps(record))

    def test_busy_dispatch_does_not_upload(self):
        with attempt_lock(self.marker):
            result = self.dispatch()

        self.assertFalse(
            result[self.destination]["ok"]
        )

        self.assertEqual(
            result[self.destination]["category"],
            "attempt_busy"
        )

        self.publisher.assert_not_called()

    def test_busy_dispatch_does_not_create_record(self):
        with attempt_lock(self.marker):
            self.dispatch()

        self.assertFalse(self.marker.exists())

    def test_busy_reconciliation_does_not_verify(self):
        self.save_recoverable_record()

        with attempt_lock(self.marker):
            result = R.reconcile(
                self.video,
                self.destination,
                approved=True
            )

        self.assertFalse(result["ok"])
        self.assertFalse(result["changed"])

        self.assertEqual(
            result["action"],
            "attempt_busy"
        )

        R.V.verify_instagram_media.assert_not_called()

    def test_busy_reconciliation_preserves_record(self):
        self.save_recoverable_record()

        before = self.marker.read_bytes()

        with attempt_lock(self.marker):
            R.reconcile(
                self.video,
                self.destination,
                approved=True
            )

        self.assertEqual(
            self.marker.read_bytes(),
            before
        )

    def test_dispatch_owns_lock_during_publication(self):

        def check_lock(*args, **kwargs):
            with self.assertRaises(AttemptBusy):
                with attempt_lock(self.marker):
                    pass

            return "instagram_media_id:333333"

        self.publisher.side_effect = check_lock

        result = self.dispatch()

        self.assertTrue(
            result[self.destination]["ok"]
        )

        self.publisher.assert_called_once()

    def test_reconciliation_owns_lock_during_verification(self):
        self.save_recoverable_record()

        verification = (
            R.V.verify_instagram_media.return_value
        )

        def check_lock(*args, **kwargs):
            with self.assertRaises(AttemptBusy):
                with attempt_lock(self.marker):
                    pass

            return verification

        R.V.verify_instagram_media.side_effect = check_lock

        approval = self.reconciliation_approval()

        result = R.reconcile(
            self.video,
            self.destination,
            approved=True,
            approval_id=approval
        )

        self.assertTrue(result["ok"])
        self.assertTrue(result["changed"])

    def test_other_destination_continues_when_one_busy(self):
        other = "instagram:987654"

        A.selected.return_value = [
            (self.destination, self.account),
            (other, {
                "platform": "instagram",
                "name": "Second test account",
                "credentials": {}
            })
        ]

        with attempt_lock(self.marker):
            result = self.dispatch()

        self.assertFalse(
            result[self.destination]["ok"]
        )

        self.assertTrue(result[other]["ok"])

        self.publisher.assert_called_once()

    def test_dispatch_can_continue_after_lock_release(self):
        with attempt_lock(self.marker):
            blocked = self.dispatch()

        self.assertFalse(
            blocked[self.destination]["ok"]
        )

        result = self.dispatch()

        self.assertTrue(
            result[self.destination]["ok"]
        )

        self.publisher.assert_called_once()

    def test_successful_dispatch_releases_lock(self):
        result = self.dispatch()

        self.assertTrue(
            result[self.destination]["ok"]
        )

        with attempt_lock(self.marker):
            pass

    def test_failed_dispatch_releases_lock(self):
        self.publisher.side_effect = RuntimeError(
            "Simulated publication failure"
        )

        result = self.dispatch()

        self.assertFalse(
            result[self.destination]["ok"]
        )

        with attempt_lock(self.marker):
            pass

    def test_reconciled_publication_not_uploaded_again(self):
        self.save_recoverable_record()

        approval = self.reconciliation_approval()

        recovered = R.reconcile(
            self.video,
            self.destination,
            approved=True,
            approval_id=approval
        )

        self.assertTrue(recovered["changed"])

        result = self.dispatch()

        self.assertTrue(
            result[self.destination]["ok"]
        )

        self.publisher.assert_not_called()

    def test_interrupted_dispatch_releases_lock(self):
        self.publisher.side_effect = KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.dispatch()

        with attempt_lock(self.marker):
            pass

        self.assertTrue(self.marker.exists())

        record = json.loads(
            self.marker.read_text()
        )

        self.assertFalse(record["ok"])

        self.publisher.reset_mock()

        result = self.dispatch()

        self.assertFalse(
            result[self.destination]["ok"]
        )

        self.publisher.assert_not_called()


if __name__ == "__main__":
    unittest.main()
