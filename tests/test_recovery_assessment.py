import sys
import unittest

from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

from publish_recovery import assess


class RecoveryAssessmentTests(unittest.TestCase):

    def record(self, stage, **fields):
        return {
            "ok": False,
            "detail": "Interrupted attempt",
            "progress": {
                "stage": stage,
                **fields
            }
        }

    def check(self, record, expected):
        result = assess(record)

        self.assertEqual(result["action"], expected)
        self.assertFalse(result["automatic_retry"])

        return result

    def test_completed(self):
        self.check(
            {"ok": True, "detail": "Published"},
            "completed"
        )

    def test_started(self):
        self.check(
            self.record("started"),
            "review_restart"
        )

    def test_container_created(self):
        self.check(
            self.record(
                "container_created",
                container_id="123456"
            ),
            "inspect_container"
        )

    def test_video_uploaded(self):
        self.check(
            self.record(
                "video_uploaded",
                container_id="123456"
            ),
            "inspect_container"
        )

    def test_processing(self):
        self.check(
            self.record(
                "processing",
                container_id="123456"
            ),
            "inspect_container"
        )

    def test_ready_to_publish(self):
        self.check(
            self.record(
                "ready_to_publish",
                container_id="123456"
            ),
            "verify_ready_container"
        )

    def test_publish_requested(self):
        self.check(
            self.record(
                "publish_requested",
                container_id="123456"
            ),
            "verify_publication"
        )

    def test_published_media(self):
        result = self.check(
            self.record(
                "published",
                container_id="123456",
                media_id="987654"
            ),
            "verify_media"
        )

        self.assertEqual(
            result["media_id"],
            "987654"
        )

    def test_damaged_records(self):
        for record in (None, [], {}, "invalid"):
            with self.subTest(record=record):
                self.check(record, "manual_review")

    def test_missing_container(self):
        self.check(
            self.record("ready_to_publish"),
            "manual_review"
        )

    def test_invalid_identifier(self):
        result = self.check(
            self.record(
                "processing",
                container_id="SECRET_TOKEN"
            ),
            "manual_review"
        )

        self.assertNotIn("SECRET_TOKEN", str(result))

    def test_legacy_failed_record(self):
        self.check(
            {
                "ok": False,
                "detail": "Previous publishing failure"
            },
            "manual_review"
        )


if __name__ == "__main__":
    unittest.main()
