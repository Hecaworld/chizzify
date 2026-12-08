"""Offline integration tests for persistent publishing checkpoints."""

import hashlib
import json
import sys
import tempfile
import types
import unittest

from pathlib import Path
from unittest.mock import patch, Mock

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import accounts
import multi_accounts as A
import multi_publish as M

from publish_progress import checkpoint
from publish_errors import PublishingError


class PublishingRecoveryTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.root = Path(self.tmp.name)
        self.store = self.root / "accounts"
        self.store.mkdir(mode=0o700)

        store_patch = patch.object(
            accounts, "STORE", self.store
        )
        store_patch.start()
        self.addCleanup(store_patch.stop)

        A.atomic(
            accounts.profile_path("test"),
            {
                "credentials": {
                    "IG_USER_ID": "123456789",
                    "IG_ACCESS_TOKEN": "test-token",
                }
            }
        )

        accounts.select_active("test")

        self.video = self.root / "video.mp4"
        self.video.write_bytes(b"simulated video content")

        self.key = "instagram:123456789"

        digest = hashlib.sha256(
            self.video.read_bytes()
        ).hexdigest()

        marker_name = hashlib.sha256(
            (digest + self.key).encode()
        ).hexdigest() + ".json"

        self.marker = (
            self.store / "attempts" / marker_name
        )

        self.publisher = Mock()

        modules = {
            "pipeline": types.SimpleNamespace(),
            "publishers": types.SimpleNamespace(
                post_instagram=self.publisher
            ),
            "quota": types.SimpleNamespace(
                UNITS={"youtube_upload": 1},
                can_spend=lambda n: True
            ),
        }

        module_patch = patch.dict(sys.modules, modules)
        module_patch.start()
        self.addCleanup(module_patch.stop)

    def dispatch(self):
        return M.dispatch(
            self.video,
            "Test title",
            "Test description",
            [],
            [],
            "private",
            platforms=["instagram"],
            short=True,
        )[self.key]

    def record(self):
        return json.loads(self.marker.read_text())

    def successful_publisher(self, *args):
        checkpoint(
            "container_created",
            container_id="111111"
        )

        checkpoint(
            "video_uploaded",
            container_id="111111"
        )

        checkpoint(
            "ready_to_publish",
            container_id="111111",
            status_code="FINISHED"
        )

        checkpoint(
            "publish_requested",
            container_id="111111"
        )

        checkpoint(
            "published",
            container_id="111111",
            media_id="222222"
        )

        return "instagram_media_id:222222"

    def test_successful_publishing_record(self):
        self.publisher.side_effect = (
            self.successful_publisher
        )

        result = self.dispatch()

        self.assertTrue(result["ok"])
        self.assertEqual(
            result["progress"]["stage"], "published"
        )
        self.assertEqual(
            result["progress"]["container_id"], "111111"
        )
        self.assertEqual(
            result["progress"]["media_id"], "222222"
        )
        self.assertEqual(result, self.record())

    def test_upload_failure_preserves_container(self):
        def fail(*args):
            checkpoint(
                "container_created",
                container_id="111111"
            )

            raise PublishingError(
                "Instagram upload", 503
            )

        self.publisher.side_effect = fail

        result = self.dispatch()

        self.assertFalse(result["ok"])
        self.assertEqual(
            result["progress"]["container_id"], "111111"
        )
        self.assertEqual(
            result["progress"]["stage"], "container_created"
        )
        self.assertFalse(result["retry_allowed"])
        self.assertEqual(result, self.record())

    def test_processing_failure_preserves_status(self):
        def fail(*args):
            checkpoint(
                "processing",
                container_id="111111",
                status_code="ERROR"
            )

            raise PublishingError(
                "Instagram processing"
            )

        self.publisher.side_effect = fail

        result = self.dispatch()

        self.assertFalse(result["ok"])
        self.assertEqual(
            result["progress"]["status_code"], "ERROR"
        )
        self.assertEqual(result, self.record())

    def test_publish_timeout_preserves_request(self):
        def fail(*args):
            checkpoint(
                "publish_requested",
                container_id="111111"
            )

            raise TimeoutError("simulated timeout")

        self.publisher.side_effect = fail

        result = self.dispatch()

        self.assertFalse(result["ok"])
        self.assertTrue(
            result["requires_verification"]
        )
        self.assertFalse(result["retry_allowed"])
        self.assertEqual(
            result["progress"]["stage"],
            "publish_requested"
        )
        self.assertEqual(result, self.record())

    def interrupt(self, *args):
        checkpoint(
            "ready_to_publish",
            container_id="111111",
            status_code="FINISHED"
        )

        raise KeyboardInterrupt()

    def test_interruption_preserves_checkpoint(self):
        self.publisher.side_effect = self.interrupt

        with self.assertRaises(KeyboardInterrupt):
            self.dispatch()

        result = self.record()

        self.assertFalse(result["ok"])
        self.assertEqual(
            result["progress"]["stage"],
            "ready_to_publish"
        )
        self.assertEqual(
            result["progress"]["container_id"],
            "111111"
        )

    def test_interrupted_attempt_not_repeated(self):
        self.publisher.side_effect = self.interrupt

        with self.assertRaises(KeyboardInterrupt):
            self.dispatch()

        original = self.record()

        self.publisher.reset_mock()
        self.publisher.side_effect = AssertionError(
            "Duplicate upload attempted"
        )

        result = self.dispatch()

        self.publisher.assert_not_called()

        self.assertEqual(
            result["recovery"]["action"],
            "verify_ready_container"
        )

        self.assertFalse(
            result["recovery"]["automatic_retry"]
        )

        unchanged = {
            k: v for k, v in result.items()
            if k != "recovery"
        }

        self.assertEqual(unchanged, original)
        self.assertEqual(self.record(), original)

    def test_successful_attempt_not_repeated(self):
        self.publisher.side_effect = (
            self.successful_publisher
        )

        original = self.dispatch()

        self.publisher.reset_mock()
        self.publisher.side_effect = AssertionError(
            "Duplicate upload attempted"
        )

        result = self.dispatch()

        self.publisher.assert_not_called()
        self.assertEqual(result, original)


if __name__ == "__main__":
    unittest.main()
