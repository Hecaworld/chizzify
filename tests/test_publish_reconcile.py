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

        self.profile = "test-profile"

        self.account = {
            "platform": "instagram",
            "name": "Test Instagram",
            "credentials": {"token": "simulated-token"}
        }

        patches = {
            "active_mock": patch.object(
                R.A, "active", return_value=self.profile
            ),
            "load_mock": patch.object(
                R.A, "load",
                return_value={
                    "destinations": {
                        self.destination: True
                    }
                }
            ),
            "registry_mock": patch.object(
                R.A, "registry",
                return_value={
                    self.destination: self.account
                }
            )
        }

        for name, item in patches.items():
            setattr(self, name, item.start())
            self.addCleanup(item.stop)

    def run_reconcile(self, approved=False):
        return R.reconcile(
            self.video,
            self.destination,
            approved=approved
        )

    def approve(self, approval_id):
        return R.reconcile(
            self.video,
            self.destination,
            approved=True,
            approval_id=approval_id
        )

    def preview_id(self):
        result = self.run_reconcile()

        self.assertTrue(result["ok"])
        self.assertFalse(result["changed"])
        self.assertRegex(
            result["approval_id"],
            r"^[0-9a-f]{64}$"
        )

        return result["approval_id"]

    def assert_stale_approval(self, approval_id):
        before = self.marker.read_bytes()

        result = self.approve(approval_id)

        self.assertFalse(result["ok"])
        self.assertFalse(result["changed"])

        self.assertEqual(
            result["action"],
            "approval_required"
        )

        self.assertEqual(
            self.marker.read_bytes(),
            before
        )

        self.assertFalse(
            result["publication_requested"]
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
        result = self.approve(self.preview_id())

        self.assertTrue(result["ok"])
        self.assertTrue(result["changed"])

        saved = json.loads(self.marker.read_text())

        self.assertTrue(saved["ok"])
        self.assertTrue(saved["reconciled"])

    def test_original_failure_preserved(self):
        self.approve(self.preview_id())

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
        self.approve(self.preview_id())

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
        approval = self.preview_id()

        first = self.approve(approval)
        second = self.approve(approval)

        self.assertTrue(first["changed"])
        self.assertTrue(second["ok"])
        self.assertFalse(second["changed"])

        self.assertEqual(
            self.verify_mock.call_count,
            2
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
        approval = self.preview_id()

        def verify_and_change(*args):
            changed = copy.deepcopy(self.record)
            changed["detail"] = "Record changed."

            self.marker.write_text(
                json.dumps(changed)
            )

            return self.verification

        self.verify_mock.side_effect = verify_and_change

        result = self.approve(approval)

        self.assertFalse(result["ok"])
        self.assertFalse(result["changed"])

    def test_changed_video_blocks_reconciliation(self):
        approval = self.preview_id()

        changed = dict(self.context)
        changed["video_hash"] = "different_hash"

        self.locate_mock.side_effect = [
            self.context,
            changed
        ]

        result = self.approve(approval)

        self.assertFalse(result["ok"])
        self.assertFalse(result["changed"])

    def test_storage_failure_is_safe(self):
        approval = self.preview_id()

        with patch.object(
            R.A,
            "atomic",
            side_effect=OSError("PRIVATE_TEST_DATA")
        ):
            result = self.approve(approval)

        self.assertFalse(result["ok"])

        self.assertNotIn(
            "PRIVATE_TEST_DATA",
            str(result)
        )

    def test_no_publication_requests(self):
        with patch(
            "requests.sessions.Session.request"
        ) as network:

            result = self.approve(self.preview_id())

        self.assertTrue(result["ok"])
        self.assertFalse(result["automatic_retry"])
        self.assertFalse(result["publication_requested"])

        network.assert_not_called()



    def test_missing_approval_rejected(self):
        before = self.marker.read_bytes()

        result = self.run_reconcile(True)

        self.assertFalse(result["ok"])
        self.assertFalse(result["changed"])

        self.assertEqual(
            result["action"],
            "approval_required"
        )

        self.assertEqual(
            self.marker.read_bytes(),
            before
        )

    def test_incorrect_approval_rejected(self):
        self.preview_id()
        self.assert_stale_approval("0" * 64)

    def test_malformed_approval_rejected(self):
        self.preview_id()

        for value in (
            None, "", 123, "invalid", "a" * 63
        ):
            with self.subTest(value=value):
                self.assert_stale_approval(value)

    def test_preview_fingerprint_is_deterministic(self):
        self.assertEqual(
            self.preview_id(),
            self.preview_id()
        )

    def test_changed_profile_invalidates_approval(self):
        approval = self.preview_id()

        self.active_mock.return_value = "other-profile"

        self.assert_stale_approval(approval)

    def test_changed_account_invalidates_approval(self):
        approval = self.preview_id()

        self.account["credentials"]["token"] = (
            "different-simulated-token"
        )

        self.assert_stale_approval(approval)

    def test_changed_enabled_state_invalidates_approval(self):
        approval = self.preview_id()

        self.load_mock.return_value = {
            "destinations": {
                self.destination: False
            }
        }

        self.assert_stale_approval(approval)

    def test_changed_record_invalidates_approval(self):
        approval = self.preview_id()

        self.record["detail"] = "Changed attempt record."

        self.marker.write_text(
            json.dumps(self.record)
        )

        self.assert_stale_approval(approval)

    def test_changed_video_hash_invalidates_approval(self):
        approval = self.preview_id()

        self.context["video_hash"] = "changed-video"

        self.assert_stale_approval(approval)

    def test_changed_permalink_invalidates_approval(self):
        approval = self.preview_id()

        self.verification["permalink"] = (
            "https://www.instagram.com/reel/Other123/"
        )

        self.assert_stale_approval(approval)

    def test_changed_media_invalidates_approval(self):
        approval = self.preview_id()

        self.record["manual_recovery"]["media_id"] = (
            "444444"
        )

        self.verification["media_id"] = "444444"

        self.marker.write_text(
            json.dumps(self.record)
        )

        self.assert_stale_approval(approval)

    def test_changed_container_invalidates_approval(self):
        approval = self.preview_id()

        self.record["manual_recovery"]["container_id"] = (
            "555555"
        )

        self.marker.write_text(
            json.dumps(self.record)
        )

        self.assert_stale_approval(approval)

    def test_removed_membership_blocks_approval(self):
        approval = self.preview_id()

        self.load_mock.return_value = {
            "destinations": {}
        }

        before = self.marker.read_bytes()
        result = self.approve(approval)

        self.assertFalse(result["ok"])
        self.assertFalse(result["changed"])

        self.assertEqual(
            self.marker.read_bytes(),
            before
        )

    def test_account_change_during_verification(self):
        approval = self.preview_id()

        def change_account(*args):
            self.account["credentials"]["token"] = (
                "changed-during-verification"
            )

            return self.verification

        self.verify_mock.side_effect = change_account

        before = self.marker.read_bytes()
        result = self.approve(approval)

        self.assertFalse(result["ok"])
        self.assertFalse(result["changed"])

        self.assertEqual(
            self.marker.read_bytes(),
            before
        )

    def test_disabled_member_can_reconcile(self):
        self.load_mock.return_value = {
            "destinations": {
                self.destination: False
            }
        }

        result = self.approve(self.preview_id())

        self.assertTrue(result["ok"])
        self.assertTrue(result["changed"])
        self.assertFalse(result["publication_requested"])

    def test_preview_does_not_expose_credentials(self):
        result = self.run_reconcile()

        self.assertTrue(result["ok"])

        self.assertNotIn(
            "simulated-token",
            json.dumps(result)
        )

        self.assertNotIn(
            "account_fingerprint",
            result
        )


if __name__ == "__main__":
    unittest.main()
