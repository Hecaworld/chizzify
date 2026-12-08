import sys
import unittest

from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

from publish_progress import checkpoint, tracking


class PublishingProgressTests(unittest.TestCase):

    def test_container_checkpoint(self):
        events = []

        with tracking(events.append):
            checkpoint(
                "container_created",
                container_id="123456789"
            )

        self.assertEqual(len(events), 1)
        self.assertEqual(
            events[0]["container_id"],
            "123456789"
        )

    def test_publish_checkpoint(self):
        events = []

        with tracking(events.append):
            checkpoint(
                "published",
                container_id="123456789",
                media_id="987654321"
            )

        self.assertEqual(
            events[0]["media_id"],
            "987654321"
        )

    def test_processing_status(self):
        event = checkpoint(
            "processing",
            status_code="IN_PROGRESS"
        )

        self.assertEqual(
            event["status_code"],
            "IN_PROGRESS"
        )

    def test_invalid_stage_rejected(self):
        with self.assertRaises(ValueError):
            checkpoint("INVALID_STAGE")

    def test_invalid_container_id_rejected(self):
        with self.assertRaises(ValueError):
            checkpoint(
                "container_created",
                container_id="SECRET_ACCESS_TOKEN"
            )

    def test_invalid_media_id_rejected(self):
        with self.assertRaises(ValueError):
            checkpoint(
                "published",
                media_id="PRIVATE_PASSWORD"
            )

    def test_callback_restored_after_failure(self):
        events = []

        with self.assertRaises(RuntimeError):
            with tracking(events.append):
                checkpoint("started")
                raise RuntimeError("Simulated failure")

        checkpoint("started")

        self.assertEqual(len(events), 1)

    def test_nested_tracking_isolation(self):
        first = []
        second = []

        with tracking(first.append):
            checkpoint("started")

            with tracking(second.append):
                checkpoint("processing")

            checkpoint("ready_to_publish")

        self.assertEqual(len(first), 2)
        self.assertEqual(len(second), 1)

    def test_unknown_status_not_exposed(self):
        event = checkpoint(
            "processing",
            status_code="SECRET_TOKEN"
        )

        self.assertNotIn("status_code", event)
        self.assertNotIn("SECRET_TOKEN", str(event))


if __name__ == "__main__":
    unittest.main()
