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



    def test_all_requests_disable_redirects(self):
        self.post.side_effect = [
            self.container(),
            self.uploaded(),
            self.response({"id": "222222"}),
        ]
        self.get.return_value = self.finished()

        self.publish()

        for call in self.post.call_args_list:
            self.assertIs(
                call.kwargs["allow_redirects"], False
            )

        for call in self.get.call_args_list:
            self.assertIs(
                call.kwargs["allow_redirects"], False
            )

    def test_container_redirect_rejected(self):
        response = self.response({}, 302)
        response.ok = True
        self.post.return_value = response

        with self.assertRaises(PublishingError):
            self.publish()

        self.post.assert_called_once()
        self.get.assert_not_called()
        self.assertEqual(self.events, [])

    def test_upload_redirect_rejected(self):
        response = self.response({}, 307)
        response.ok = True

        self.post.side_effect = [
            self.container(), response
        ]

        with self.assertRaises(PublishingError):
            self.publish()

        self.assertEqual(self.post.call_count, 2)
        self.get.assert_not_called()
        self.assertEqual(
            self.stages(), ["container_created"]
        )

    def test_status_redirect_rejected(self):
        response = self.response({}, 302)
        response.ok = True

        self.post.side_effect = [
            self.container(), self.uploaded()
        ]

        self.get.return_value = response

        with self.assertRaises(PublishingError):
            self.publish()

        self.assertEqual(self.post.call_count, 2)
        self.get.assert_called_once()
        self.assertNotIn(
            "publish_requested", self.stages()
        )

    def test_publication_redirect_rejected(self):
        response = self.response({}, 307)
        response.ok = True

        self.post.side_effect = [
            self.container(),
            self.uploaded(),
            response,
        ]

        self.get.return_value = self.finished()

        with self.assertRaises(PublishingError):
            self.publish()

        self.assertEqual(self.post.call_count, 3)
        self.assertEqual(
            self.stages()[-1], "publish_requested"
        )

    def assert_upload_uri_rejected(self, uri):
        self.post.return_value = self.response({
            "id": "111111",
            "uri": uri,
        })

        with self.assertRaises(PublishingError):
            self.publish()

        self.post.assert_called_once()
        self.get.assert_not_called()
        self.assertEqual(
            self.stages(), ["container_created"]
        )

    def test_untrusted_upload_host_rejected(self):
        self.assert_upload_uri_rejected(
            "https://example.invalid/upload"
        )

    def test_insecure_upload_scheme_rejected(self):
        self.assert_upload_uri_rejected(
            "http://rupload.facebook.com/upload"
        )

    def test_deceptive_upload_hostname_rejected(self):
        self.assert_upload_uri_rejected(
            "https://rupload.facebook.com.example.invalid/upload"
        )

    def test_upload_userinfo_rejected(self):
        self.assert_upload_uri_rejected(
            "https://user@rupload.facebook.com/upload"
        )

    def test_upload_port_rejected(self):
        self.assert_upload_uri_rejected(
            "https://rupload.facebook.com:8443/upload"
        )

    def test_upload_fragment_rejected(self):
        self.assert_upload_uri_rejected(
            "https://rupload.facebook.com/upload#fragment"
        )

    def test_missing_upload_uri_rejected(self):
        self.assert_upload_uri_rejected(None)

    def test_invalid_container_id_rejected(self):
        self.post.return_value = self.response({
            "id": "invalid-id",
            "uri": "https://rupload.facebook.com/upload",
        })

        with self.assertRaises(PublishingError):
            self.publish()

        self.post.assert_called_once()
        self.get.assert_not_called()
        self.assertEqual(self.events, [])

    def test_missing_upload_acknowledgement(self):
        self.post.side_effect = [
            self.container(),
            self.response({}),
        ]

        with self.assertRaises(PublishingError):
            self.publish()

        self.get.assert_not_called()
        self.assertEqual(
            self.stages(), ["container_created"]
        )

    def test_false_upload_acknowledgement(self):
        self.post.side_effect = [
            self.container(),
            self.response({"success": False}),
        ]

        with self.assertRaises(PublishingError):
            self.publish()

        self.get.assert_not_called()

    def test_string_upload_acknowledgement_rejected(self):
        self.post.side_effect = [
            self.container(),
            self.response({"success": "true"}),
        ]

        with self.assertRaises(PublishingError):
            self.publish()

        self.get.assert_not_called()

    def test_unexpected_processing_state_rejected(self):
        self.post.side_effect = [
            self.container(),
            self.uploaded(),
        ]

        self.get.return_value = self.response({
            "status_code": "UNEXPECTED"
        })

        with self.assertRaises(PublishingError):
            self.publish()

        self.get.assert_called_once()
        self.assertEqual(self.post.call_count, 2)
        self.assertNotIn(
            "publish_requested", self.stages()
        )

    def test_already_published_container_not_republished(self):
        self.post.side_effect = [
            self.container(),
            self.uploaded(),
        ]

        self.get.return_value = self.response({
            "status_code": "PUBLISHED"
        })

        with self.assertRaises(PublishingError):
            self.publish()

        self.assertEqual(self.post.call_count, 2)
        self.assertNotIn(
            "publish_requested", self.stages()
        )

    def test_invalid_publication_media_id_rejected(self):
        self.post.side_effect = [
            self.container(),
            self.uploaded(),
            self.response({"id": "invalid-media"}),
        ]

        self.get.return_value = self.finished()

        with self.assertRaises(PublishingError):
            self.publish()

        self.assertEqual(
            self.stages()[-1], "publish_requested"
        )

        self.assertNotIn("published", self.stages())

    def test_empty_video_rejected_before_network(self):
        self.video.write_bytes(b"")

        with self.assertRaises(PublishingError):
            self.publish()

        self.post.assert_not_called()
        self.get.assert_not_called()
        self.assertEqual(self.events, [])


if __name__ == "__main__":
    unittest.main()
