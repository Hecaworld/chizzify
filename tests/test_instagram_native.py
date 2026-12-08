"""Offline HTTP integration tests for the Instagram publisher."""

import os
import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch, Mock

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import publishers as P

from publish_progress import tracking
from publish_errors import PublishingError


class InstagramNativeTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.video = Path(self.tmp.name) / "video.mp4"
        self.video.write_bytes(b"simulated video")

        env = patch.dict(os.environ, {
            "IG_USER_ID": "123456",
            "IG_ACCESS_TOKEN": "dummy-token",
            "FB_PAGE_ACCESS_TOKEN": "12345",
        })

        env.start()
        self.addCleanup(env.stop)

        for name in ("get", "post"):
            item = patch.object(P.requests, name)
            setattr(self, name, item.start())
            self.addCleanup(item.stop)

        sleep = patch.object(P.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

        self.events = []

    def response(self, data, status=200):
        response = Mock()
        response.ok = 200 <= status < 300
        response.status_code = status
        response.content = b"response"
        response.json.return_value = data
        return response

    def container(self):
        return self.response({
            "id": "111111",
            "uri": "https://rupload.facebook.com/test"
        })

    def uploaded(self):
        return self.response({"success": True})

    def finished(self):
        return self.response({
            "status_code": "FINISHED"
        })

    def publish(self):
        with tracking(self.events.append):
            return P.post_instagram(
                str(self.video),
                "Test caption"
            )

    def stages(self):
        return [
            event["stage"]
            for event in self.events
        ]

    def test_complete_publishing_sequence(self):
        self.post.side_effect = [
            self.container(),
            self.uploaded(),
            self.response({"id": "222222"}),
        ]

        self.get.return_value = self.finished()

        result = self.publish()

        self.assertEqual(
            result, "instagram_media_id:222222"
        )

        self.assertEqual(self.stages(), [
            "container_created",
            "video_uploaded",
            "processing",
            "ready_to_publish",
            "publish_requested",
            "published",
        ])

        self.assertEqual(
            self.events[-1]["media_id"],
            "222222"
        )

        self.assertEqual(self.post.call_count, 3)

    def test_container_creation_failure(self):
        self.post.return_value = self.response(
            {"error": {"code": 190}},
            401
        )

        with self.assertRaises(PublishingError):
            self.publish()

        self.assertEqual(self.events, [])
        self.post.assert_called_once()
        self.get.assert_not_called()

    def test_upload_failure(self):
        self.post.side_effect = [
            self.container(),
            self.response(
                {"error": {"code": 2}},
                503
            ),
        ]

        with self.assertRaises(PublishingError):
            self.publish()

        self.assertEqual(
            self.stages(),
            ["container_created"]
        )

        self.assertEqual(
            self.events[-1]["container_id"],
            "111111"
        )

        self.get.assert_not_called()

    def test_processing_failure(self):
        self.post.side_effect = [
            self.container(),
            self.uploaded(),
        ]

        self.get.return_value = self.response({
            "status_code": "ERROR"
        })

        with self.assertRaises(PublishingError):
            self.publish()

        self.assertEqual(
            self.events[-1]["status_code"],
            "ERROR"
        )

        self.assertNotIn(
            "publish_requested", self.stages()
        )

        self.assertEqual(self.post.call_count, 2)

    def test_publication_timeout(self):
        self.post.side_effect = [
            self.container(),
            self.uploaded(),
            TimeoutError("Simulated timeout"),
        ]

        self.get.return_value = self.finished()

        with self.assertRaises(TimeoutError):
            self.publish()

        self.assertEqual(
            self.events[-1]["stage"],
            "publish_requested"
        )

        self.assertNotIn(
            "published", self.stages()
        )

    def test_checkpoint_failure_prevents_publication(self):
        self.post.side_effect = [
            self.container(),
            self.uploaded(),
            self.response({"id": "222222"}),
        ]

        self.get.return_value = self.finished()

        def save(event):
            if event["stage"] == "publish_requested":
                raise OSError("Simulated storage failure")

            self.events.append(event)

        with self.assertRaises(OSError):
            with tracking(save):
                P.post_instagram(
                    str(self.video),
                    "Test caption"
                )

        self.assertEqual(self.post.call_count, 2)

        self.assertEqual(
            self.events[-1]["stage"],
            "ready_to_publish"
        )

    def test_processing_wait_then_success(self):
        self.post.side_effect = [
            self.container(),
            self.uploaded(),
            self.response({"id": "222222"}),
        ]

        self.get.side_effect = [
            self.response({
                "status_code": "IN_PROGRESS"
            }),
            self.finished(),
        ]

        self.assertEqual(
            self.publish(),
            "instagram_media_id:222222"
        )

        self.assertEqual(self.get.call_count, 2)

        statuses = [
            event.get("status_code")
            for event in self.events
        ]

        self.assertIn("IN_PROGRESS", statuses)
        self.assertIn("FINISHED", statuses)


if __name__ == "__main__":
    unittest.main()
