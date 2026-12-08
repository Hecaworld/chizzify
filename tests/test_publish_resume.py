"""Controlled Instagram container recovery regression tests."""

import sys
import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch, Mock

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "src")
)

import publish_resume as R

from publish_lock import attempt_lock


class ControlledRecoveryTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.video = self.root / "test.mp4"
        self.video.write_bytes(b"test video")

        self.marker = self.root / "attempt.json"

        self.destination = "instagram:123456"

        self.original = {
            "ok": False,
            "detail": "Original upload failed.",
            "progress": {
                "stage": "container_created",
                "container_id": "222222"
            }
        }

        self.marker.write_text(
            json.dumps(self.original)
        )

        self.context = {
            "marker": self.marker,
            "platform": "instagram",
            "video_hash": "test-hash"
        }

        self.account = {
            "platform": "instagram",
            "credentials": {
                "IG_USER_ID": "123456",
                "IG_ACCESS_TOKEN": "test-token"
            }
        }

        self.remote = {
            "ok": True,
            "container_id": "222222",
            "status_code": "FINISHED",
            "action": "review_publish"
        }

        self.response = Mock()
        self.response.status_code = 200

        patches = {
            "locate": patch.object(
                R.L, "locate",
                return_value=self.context
            ),
            "active": patch.object(
                R.A, "active",
                return_value="test-profile"
            ),
            "load": patch.object(
                R.A, "load",
                return_value={
                    "destinations": {
                        self.destination: True
                    }
                }
            ),
            "registry": patch.object(
                R.A, "registry",
                return_value={
                    self.destination: self.account
                }
            ),
            "verify": patch.object(
                R.V, "verify_instagram",
                return_value=self.remote
            ),
            "post": patch.object(
                R.requests, "post",
                return_value=self.response
            ),
            "check": patch.object(
                R.publishers, "_check",
                return_value={"id": "333333"}
            ),
            "network": patch(
                "requests.sessions.Session.request",
                side_effect=AssertionError(
                    "Unexpected network request"
                )
            )
        }

        for name, item in patches.items():
            setattr(self, name, item.start())
            self.addCleanup(item.stop)

    def resume(self, approved=False):
        approval_id = None

        if approved is True:
            preview = R.resume(
                self.video,
                self.destination
            )
            approval_id = preview.get("approval_id")

        return R.resume(
            self.video,
            self.destination,
            approved=approved,
            approval_id=approval_id
        )

    def record(self):
        return json.loads(
            self.marker.read_text()
        )

    def save(self, record):
        self.marker.write_text(
            json.dumps(record)
        )

    def test_preview_does_not_publish(self):
        result = self.resume()

        self.assertTrue(result["ok"])
        self.assertEqual(
            result["action"],
            "review_publish"
        )

        self.post.assert_not_called()

    def test_preview_preserves_record(self):
        self.resume()

        self.assertEqual(
            self.record(),
            self.original
        )

    def test_explicit_approval_publishes(self):
        result = self.resume(True)

        self.assertTrue(result["ok"])
        self.assertTrue(
            result["publication_requested"]
        )

        self.post.assert_called_once()

    def test_truthy_string_not_approval(self):
        self.resume("yes")
        self.post.assert_not_called()

    def test_correct_container_used(self):
        self.resume(True)

        kwargs = self.post.call_args.kwargs

        self.assertEqual(
            kwargs["data"]["creation_id"],
            "222222"
        )

    def test_correct_destination_used(self):
        self.resume(True)

        url = self.post.call_args.args[0]

        self.assertTrue(
            url.endswith("/123456/media_publish")
        )

    def test_publication_intent_saved_first(self):

        def inspect_checkpoint(*args, **kwargs):
            record = self.record()

            self.assertEqual(
                record["manual_recovery"]["stage"],
                "publish_requested"
            )

            return self.response

        self.post.side_effect = inspect_checkpoint

        result = self.resume(True)

        self.assertTrue(result["ok"])

    def test_media_checkpoint_saved(self):
        self.resume(True)

        record = self.record()

        self.assertEqual(
            record["manual_recovery"]["stage"],
            "published_pending_verification"
        )

        self.assertEqual(
            record["manual_recovery"]["media_id"],
            "333333"
        )

        self.assertFalse(record["ok"])

    def test_original_failure_preserved(self):
        self.resume(True)

        record = self.record()

        self.assertEqual(
            record["detail"],
            self.original["detail"]
        )

        self.assertEqual(
            record["progress"],
            self.original["progress"]
        )

    def test_processing_container_not_published(self):
        self.remote.update({
            "status_code": "IN_PROGRESS",
            "action": "wait_processing"
        })

        result = self.resume(True)

        self.assertFalse(result["ok"])
        self.post.assert_not_called()

    def test_expired_container_not_published(self):
        self.remote.update({
            "status_code": "EXPIRED",
            "action": "review_restart"
        })

        self.resume(True)
        self.post.assert_not_called()

    def test_failed_container_not_published(self):
        self.remote.update({
            "status_code": "ERROR",
            "action": "review_restart"
        })

        self.resume(True)
        self.post.assert_not_called()

    def test_published_container_not_repeated(self):
        self.remote.update({
            "status_code": "PUBLISHED",
            "action": "reconcile_publication"
        })

        self.resume(True)
        self.post.assert_not_called()

    def test_unknown_status_not_published(self):
        self.remote["status_code"] = "UNKNOWN"

        self.resume(True)
        self.post.assert_not_called()

    def test_remote_verification_failure(self):
        self.remote["ok"] = False

        self.resume(True)
        self.post.assert_not_called()

    def test_wrong_remote_container_rejected(self):
        self.remote["container_id"] = "999999"

        self.resume(True)
        self.post.assert_not_called()

    def test_disabled_destination_rejected(self):
        self.load.return_value = {
            "destinations": {
                self.destination: False
            }
        }

        result = self.resume(True)

        self.assertEqual(
            result["action"],
            "destination_disabled"
        )

        self.post.assert_not_called()

    def test_wrong_account_rejected(self):
        self.account["credentials"][
            "IG_USER_ID"
        ] = "999999"

        self.resume(True)
        self.post.assert_not_called()

    def test_missing_token_rejected(self):
        self.account["credentials"][
            "IG_ACCESS_TOKEN"
        ] = ""

        self.resume(True)
        self.post.assert_not_called()

    def test_previous_publication_request_blocks_retry(self):
        record = self.original.copy()

        record["progress"] = {
            "stage": "publish_requested",
            "container_id": "222222"
        }

        self.save(record)

        self.resume(True)
        self.post.assert_not_called()

    def test_timeout_preserves_publication_intent(self):
        self.post.side_effect = TimeoutError(
            "Simulated timeout"
        )

        result = self.resume(True)

        self.assertFalse(result["ok"])

        self.assertEqual(
            self.record()["manual_recovery"]["stage"],
            "publish_requested"
        )

    def test_timeout_cannot_trigger_second_publication(self):
        self.post.side_effect = TimeoutError()

        self.resume(True)
        self.resume(True)

        self.post.assert_called_once()

    def test_missing_media_id_blocks_retry(self):
        self.check.return_value = {}

        self.resume(True)
        self.resume(True)

        self.post.assert_called_once()

    def test_successful_request_not_repeated(self):
        self.resume(True)
        self.resume(True)

        self.post.assert_called_once()

    def test_busy_attempt_not_published(self):
        with attempt_lock(self.marker):
            result = self.resume(True)

        self.assertEqual(
            result["action"],
            "attempt_busy"
        )

        self.post.assert_not_called()

    def test_storage_failure_prevents_publication(self):
        with patch.object(
            R.A, "atomic",
            side_effect=OSError("Disk error")
        ):
            self.resume(True)

        self.post.assert_not_called()

    def test_changed_video_prevents_publication(self):
        changed = {
            **self.context,
            "video_hash": "different-hash"
        }

        self.locate.side_effect = [
            self.context,
            self.context,
            changed
        ]

        self.resume(True)
        self.post.assert_not_called()

    def test_completed_record_not_published(self):
        self.save({
            "ok": True,
            "detail": "Already published."
        })

        result = self.resume(True)

        self.assertTrue(result["ok"])
        self.assertEqual(
            result["action"],
            "completed"
        )

        self.post.assert_not_called()

    def test_other_platform_not_published(self):
        self.context["platform"] = "facebook"

        self.resume(True)
        self.post.assert_not_called()

    def preview_approval(self):
        preview = R.resume(
            self.video,
            self.destination
        )
        self.assertTrue(preview["ok"])
        return preview["approval_id"]

    def approve(self, approval_id):
        return R.resume(
            self.video,
            self.destination,
            approved=True,
            approval_id=approval_id
        )

    def test_approval_identifier_available(self):
        approval_id = self.preview_approval()
        self.assertEqual(len(approval_id), 64)
        self.post.assert_not_called()

    def test_missing_approval_identifier_rejected(self):
        result = self.approve(None)
        self.assertFalse(result["ok"])
        self.assertEqual(
            result["action"],
            "approval_required"
        )
        self.post.assert_not_called()

    def test_invalid_approval_identifier_rejected(self):
        result = self.approve("0" * 64)
        self.assertFalse(result["ok"])
        self.post.assert_not_called()

    def test_valid_preview_approval_accepted(self):
        approval_id = self.preview_approval()
        result = self.approve(approval_id)
        self.assertTrue(result["ok"])
        self.post.assert_called_once()

    def test_changed_record_invalidates_approval(self):
        approval_id = self.preview_approval()
        record = self.record()
        record["detail"] = "Changed failure record."
        self.save(record)

        result = self.approve(approval_id)
        self.assertFalse(result["ok"])
        self.post.assert_not_called()

    def test_changed_container_invalidates_approval(self):
        approval_id = self.preview_approval()

        record = self.record()
        record["progress"]["container_id"] = "999999"
        self.save(record)
        self.remote["container_id"] = "999999"

        result = self.approve(approval_id)
        self.assertFalse(result["ok"])
        self.post.assert_not_called()

    def test_changed_profile_invalidates_approval(self):
        approval_id = self.preview_approval()
        self.active.return_value = "different-profile"

        result = self.approve(approval_id)
        self.assertFalse(result["ok"])
        self.post.assert_not_called()

    def test_changed_account_invalidates_approval(self):
        approval_id = self.preview_approval()

        self.account["credentials"][
            "IG_ACCESS_TOKEN"
        ] = "different-token"

        result = self.approve(approval_id)
        self.assertFalse(result["ok"])
        self.post.assert_not_called()

    def test_changed_video_invalidates_approval(self):
        approval_id = self.preview_approval()
        self.context["video_hash"] = "different-video"

        result = self.approve(approval_id)
        self.assertFalse(result["ok"])
        self.post.assert_not_called()

    def test_approval_cannot_be_replayed(self):
        approval_id = self.preview_approval()

        first = self.approve(approval_id)
        second = self.approve(approval_id)

        self.assertTrue(first["ok"])
        self.assertFalse(second["ok"])
        self.post.assert_called_once()

    def test_no_unmocked_network_requests(self):
        self.resume(True)
        self.network.assert_not_called()


if __name__ == "__main__":
    unittest.main()
