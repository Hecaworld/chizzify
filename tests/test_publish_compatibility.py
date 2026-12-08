"""Regression tests for publishing compatibility safeguards."""

import os
import sys
import unittest

from pathlib import Path
from unittest.mock import patch, Mock

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import publishers as P

from publish_errors import PublishingError
from publish_recovery import assess


class PublishingCompatibilityTests(unittest.TestCase):

    def response(self, data, status=200):
        response = Mock()
        response.ok = 200 <= status < 300
        response.status_code = status
        response.content = b"response"
        response.json.return_value = data
        return response

    def test_tiktok_success_envelope(self):
        data = {
            "error": {"code": "ok"},
            "data": {"publish_id": "123456"}
        }

        self.assertEqual(
            P._check(self.response(data), "TikTok init"),
            data
        )

    def test_tiktok_error_envelope(self):
        data = {
            "error": {
                "code": "access_token_invalid",
                "message": "secret-token"
            }
        }

        with self.assertRaises(PublishingError) as ctx:
            P._check(self.response(data), "TikTok init")

        self.assertNotIn(
            "secret-token", str(ctx.exception)
        )

    def test_meta_error_not_treated_as_success(self):
        data = {"error": {"code": "ok"}}

        with self.assertRaises(PublishingError):
            P._check(
                self.response(data),
                "Instagram container"
            )

    def test_empty_platform_selection(self):
        with patch.object(P, "_is_set", return_value=True):
            self.assertEqual(
                P.enabled_platforms([]), []
            )

    def test_empty_long_video_selection(self):
        with patch.object(
            P, "_is_set", return_value=True
        ), patch.object(
            P, "post_facebook_video"
        ) as publish:

            result = P.cross_post_long(
                "video.mp4",
                "Title",
                "Description",
                only=[]
            )

            self.assertEqual(result, {})
            publish.assert_not_called()

    def test_instagram_independent_token(self):
        configured = {
            "IG_USER_ID",
            "IG_ACCESS_TOKEN"
        }

        with patch.object(
            P, "_is_set",
            side_effect=lambda name: name in configured
        ):
            self.assertEqual(
                P.enabled_platforms(["instagram"]),
                ["instagram"]
            )

    def test_instagram_legacy_token(self):
        configured = {
            "IG_USER_ID",
            "FB_PAGE_ACCESS_TOKEN"
        }

        with patch.object(
            P, "_is_set",
            side_effect=lambda name: name in configured
        ):
            self.assertEqual(
                P.enabled_platforms(["instagram"]),
                ["instagram"]
            )

    def test_instagram_missing_token(self):
        with patch.object(
            P, "_is_set",
            side_effect=lambda name: name == "IG_USER_ID"
        ):
            self.assertEqual(
                P.enabled_platforms(["instagram"]),
                []
            )

    def test_platform_specific_recovery(self):
        record = {
            "ok": False,
            "detail": "Interrupted attempt",
            "progress": {"stage": "started"}
        }

        for platform in ("youtube", "facebook", "tiktok", "x"):
            with self.subTest(platform=platform):
                result = assess(record, platform)

                self.assertEqual(
                    result["action"], "manual_review"
                )

                self.assertFalse(
                    result["automatic_retry"]
                )

        self.assertEqual(
            assess(record, "instagram")["action"],
            "review_restart"
        )

    def test_legacy_error_redaction(self):
        with patch.object(
            P, "enabled_platforms",
            return_value=["facebook"]
        ), patch.object(
            P, "PLATFORMS",
            {
                "facebook": (
                    (),
                    Mock(side_effect=RuntimeError(
                        "private-access-token"
                    ))
                )
            }
        ), patch.object(P, "log_social") as log:

            result = P.cross_post(
                "video.mp4",
                "Title",
                "Description",
                [],
                None,
                only=["facebook"]
            )

            self.assertFalse(result["facebook"]["ok"])

            self.assertNotIn(
                "private-access-token", str(result)
            )

            self.assertNotIn(
                "private-access-token", str(log.call_args)
            )


if __name__ == "__main__":
    unittest.main()
