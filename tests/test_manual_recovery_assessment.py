"""Regression tests for manual publishing recovery checkpoints."""

import sys
import unittest

from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "src")
)

from publish_recovery import assess


class ManualRecoveryAssessmentTests(unittest.TestCase):

    def record(self, manual):
        return {
            "ok": False,
            "detail": "Original upload failed.",
            "progress": {
                "stage": "container_created",
                "container_id": "111111"
            },
            "manual_recovery": manual
        }

    def test_publication_intent_takes_priority(self):
        result = assess(self.record({
            "stage": "publish_requested",
            "container_id": "222222"
        }))

        self.assertEqual(
            result["action"], "verify_publication"
        )
        self.assertEqual(
            result["container_id"], "222222"
        )
        self.assertFalse(result["automatic_retry"])

    def test_recovered_media_requires_verification(self):
        result = assess(self.record({
            "stage": "published_pending_verification",
            "container_id": "222222",
            "media_id": "333333"
        }))

        self.assertEqual(result["action"], "verify_media")
        self.assertEqual(result["media_id"], "333333")
        self.assertEqual(
            result["container_id"], "222222"
        )
        self.assertFalse(result["automatic_retry"])

    def test_ready_recovery_container(self):
        result = assess(self.record({
            "stage": "ready_to_publish",
            "container_id": "222222"
        }))

        self.assertEqual(
            result["action"], "verify_ready_container"
        )
        self.assertEqual(
            result["container_id"], "222222"
        )

    def test_invalid_checkpoint_fails_closed(self):
        result = assess(self.record("invalid"))

        self.assertEqual(
            result["action"], "manual_review"
        )
        self.assertFalse(result["automatic_retry"])

    def test_missing_media_id_fails_closed(self):
        result = assess(self.record({
            "stage": "published_pending_verification",
            "container_id": "222222"
        }))

        self.assertEqual(
            result["action"], "manual_review"
        )

    def test_missing_container_id_fails_closed(self):
        result = assess(self.record({
            "stage": "publish_requested"
        }))

        self.assertEqual(
            result["action"], "manual_review"
        )

    def test_unknown_stage_fails_closed(self):
        result = assess(self.record({
            "stage": "unknown",
            "container_id": "222222"
        }))

        self.assertEqual(
            result["action"], "manual_review"
        )

    def test_successful_record_remains_completed(self):
        record = self.record({
            "stage": "publish_requested",
            "container_id": "222222"
        })

        record["ok"] = True

        self.assertEqual(
            assess(record)["action"], "completed"
        )

    def test_other_platforms_remain_conservative(self):
        result = assess(
            self.record({
                "stage": "ready_to_publish",
                "container_id": "222222"
            }),
            platform="facebook"
        )

        self.assertEqual(
            result["action"], "manual_review"
        )
        self.assertFalse(result["automatic_retry"])

    def test_original_record_remains_unchanged(self):
        import copy

        record = self.record({
            "stage": "publish_requested",
            "container_id": "222222"
        })

        original = copy.deepcopy(record)

        assess(record)

        self.assertEqual(record, original)


if __name__ == "__main__":
    unittest.main()
