"""Controlled publication reconciliation tests."""

import sys
import json
import copy
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "src")
)

import publish_reconcile as R


class ReconciliationTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.video = self.root / "test.mp4"
        self.video.write_bytes(b"test video")

        self.marker = self.root / "attempt.json"

        self.destination = "instagram:123456"

        self.record = {
            "ok": False,
            "detail": "Original upload failed.",
            "progress": {
                "stage": "container_created",
                "container_id": "111111"
            },
            "manual_recovery": {
                "stage": "published_pending_verification",
                "container_id": "222222",
                "media_id": "333333"
            }
        }

        self.marker.write_text(
            json.dumps(self.record)
        )

        self.context = {
            "marker": self.marker,
            "platform": "instagram",
            "video_hash": "test_hash"
        }

        self.verification = {
            "ok": True,
            "remote_verified": True,
            "media_id": "333333",
            "permalink": (
                "https://www.instagram.com/reel/Test123/"
            )
        }

        self.locate = patch.object(
            R.L,
            "locate",
            return_value=self.context
        )

        self.locate_mock = self.locate.start()
        self.addCleanup(self.locate.stop)

        self.verify = patch.object(
            R.V,
            "verify_instagram_media",
            return_value=self.verification
        )

        self.verify_mock = self.verify.start()
        self.addCleanup(self.verify.stop)

    def run_reconcile(self, approved=False):
        return R.reconcile(
            self.video,
            self.destination,
            approved=approved
        )

    def test_preview_does_not_modify_record(self):
        before = self.marker.read_bytes()

        result = self.run_reconcile()

        self.assertTrue(result["ok"])
        self.assertFalse(result["changed"])

        self.assertEqual(
            self.marker.read_bytes(),
            before
        )

    def test_explicit_approval_reconciles(self):
        result = self.run_reconcile(True)

        self.assertTrue(result["ok"])
        self.assertTrue(result["changed"])

        saved = json.loads(self.marker.read_text())

        self.assertTrue(saved["ok"])
        self.assertTrue(saved["reconciled"])

    def test_original_failure_preserved(self):
        self.run_reconcile(True)

        saved = json.loads(self.marker.read_text())

        self.assertEqual(
            saved["original_attempt"],
            self.record
        )

    def test_correct_media_checkpoint_used(self):
        self.run_reconcile()

        self.verify_mock.assert_called_once_with(
            self.destination,
            "333333"
        )

    def test_correct_container_saved(self):
        self.run_reconcile(True)

        saved = json.loads(self.marker.read_text())

        self.assertEqual(
            saved["progress"]["container_id"],
            "222222"
        )

    def test_remote_verification_failure(self):
        self.verify_mock.return_value = {
            "ok": False
        }

        before = self.marker.read_bytes()

        result = self.run_reconcile(True)

        self.assertFalse(result["ok"])
        self.assertFalse(result["changed"])

        self.assertEqual(
            self.marker.read_bytes(),
            before
        )

    def test_wrong_remote_media_rejected(self):
        self.verification["media_id"] = "999999"

        result = self.run_reconcile(True)

        self.assertFalse(result["ok"])

    def test_missing_permalink_rejected(self):
        self.verification.pop("permalink")

        result = self.run_reconcile(True)

        self.assertFalse(result["ok"])

    def test_missing_trusted_checkpoint_rejected(self):
        self.record.pop("manual_recovery")

        self.marker.write_text(
            json.dumps(self.record)
        )

        result = self.run_reconcile(True)

        self.assertFalse(result["ok"])
        self.verify_mock.assert_not_called()

    def test_ambiguous_publication_not_reconciled(self):
        self.record["manual_recovery"] = {
            "stage": "publish_requested",
            "container_id": "222222"
        }

        self.marker.write_text(
            json.dumps(self.record)
        )

        result = self.run_reconcile(True)

        self.assertFalse(result["ok"])
        self.verify_mock.assert_not_called()

    def test_completed_record_not_modified(self):
        self.record["ok"] = True

        self.marker.write_text(
            json.dumps(self.record)
        )

        before = self.marker.read_bytes()

        result = self.run_reconcile(True)

        self.assertTrue(result["ok"])
        self.assertFalse(result["changed"])
        self.verify_mock.assert_not_called()

        self.assertEqual(
            self.marker.read_bytes(),
            before
        )

    def test_repeated_reconciliation_is_safe(self):
        first = self.run_reconcile(True)
        second = self.run_reconcile(True)

        self.assertTrue(first["changed"])
        self.assertTrue(second["ok"])
        self.assertFalse(second["changed"])

        self.assertEqual(
            self.verify_mock.call_count,
            1
        )

    def test_other_platform_not_reconciled(self):
        self.context["platform"] = "facebook"

        result = self.run_reconcile(True)

        self.assertFalse(result["ok"])
        self.verify_mock.assert_not_called()

    def test_truthy_string_is_not_approval(self):
        result = self.run_reconcile("yes")

        self.assertTrue(result["ok"])
        self.assertFalse(result["changed"])

    def test_changed_record_blocks_reconciliation(self):

        def verify_and_change(*args):
            changed = copy.deepcopy(self.record)
            changed["detail"] = "Record changed."

            self.marker.write_text(
                json.dumps(changed)
            )

            return self.verification

        self.verify_mock.side_effect = verify_and_change

        result = self.run_reconcile(True)

        self.assertFalse(result["ok"])
        self.assertFalse(result["changed"])

    def test_changed_video_blocks_reconciliation(self):
        changed = dict(self.context)
        changed["video_hash"] = "different_hash"

        self.locate_mock.side_effect = [
            self.context,
            changed
        ]

        result = self.run_reconcile(True)

        self.assertFalse(result["ok"])
        self.assertFalse(result["changed"])

    def test_storage_failure_is_safe(self):
        with patch.object(
            R.A,
            "atomic",
            side_effect=OSError("PRIVATE_TEST_DATA")
        ):
            result = self.run_reconcile(True)

        self.assertFalse(result["ok"])

        self.assertNotIn(
            "PRIVATE_TEST_DATA",
            str(result)
        )

    def test_no_publication_requests(self):
        with patch(
            "requests.sessions.Session.request"
        ) as network:

            result = self.run_reconcile(True)

        self.assertTrue(result["ok"])
        self.assertFalse(result["automatic_retry"])
        self.assertFalse(result["publication_requested"])

        network.assert_not_called()


if __name__ == "__main__":
    unittest.main()
