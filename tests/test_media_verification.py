"""Tests for safe Instagram published-media verification."""

import sys
import unittest

from pathlib import Path
from unittest.mock import patch, Mock

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "src")
)

import publish_verify as V


class MediaVerificationTests(unittest.TestCase):

    def setUp(self):
        self.destination = "instagram:123456"
        self.media_id = "654321"

        self.identity = {
            "id": "123456",
            "username": "testaccount"
        }

        self.media = {
            "id": self.media_id,
            "username": "testaccount",
            "media_type": "VIDEO",
            "media_product_type": "REELS",
            "permalink": (
                "https://www.instagram.com/reel/Test123/"
            )
        }

        self.account = {
            "platform": "instagram",
            "credentials": {
                "IG_USER_ID": "123456",
                "IG_ACCESS_TOKEN": "PRIVATE_TEST_TOKEN"
            }
        }

        patches = [
            patch.object(
                V.A, "active",
                return_value="test"
            ),
            patch.object(
                V.A, "load",
                return_value={
                    "destinations": {
                        self.destination: True
                    }
                }
            ),
            patch.object(
                V.A, "registry",
                return_value={
                    self.destination: self.account
                }
            ),
        ]

        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def response(self, data, status=200):
        response = Mock()
        response.status_code = status
        response.ok = 200 <= status < 300
        response.content = b"json"
        response.json.return_value = data
        return response

    def verify(self, identity=None, media=None):
        with patch.object(
            V.requests, "get",
            side_effect=[
                self.response(
                    self.identity if identity is None
                    else identity
                ),
                self.response(
                    self.media if media is None
                    else media
                )
            ]
        ):
            return V.verify_instagram_media(
                self.destination,
                self.media_id
            )

    def test_valid_media_verified(self):
        result = self.verify()

        self.assertTrue(result["ok"])
        self.assertTrue(result["remote_verified"])

        self.assertEqual(
            result["action"],
            "review_reconciliation"
        )

    def test_wrong_owner_rejected(self):
        self.media["username"] = "anotheraccount"

        self.assertFalse(self.verify()["ok"])

    def test_wrong_media_id_rejected(self):
        self.media["id"] = "999999"

        self.assertFalse(self.verify()["ok"])

    def test_wrong_account_identity_rejected(self):
        self.identity["id"] = "999999"

        self.assertFalse(self.verify()["ok"])

    def test_non_reel_rejected(self):
        self.media["media_product_type"] = "FEED"

        self.assertFalse(self.verify()["ok"])

    def test_non_video_rejected(self):
        self.media["media_type"] = "IMAGE"

        self.assertFalse(self.verify()["ok"])

    def test_external_permalink_rejected(self):
        self.media["permalink"] = (
            "https://example.invalid/reel/Test123/"
        )

        self.assertFalse(self.verify()["ok"])

    def test_insecure_permalink_rejected(self):
        self.media["permalink"] = (
            "http://www.instagram.com/reel/Test123/"
        )

        self.assertFalse(self.verify()["ok"])

    def test_permalink_credentials_rejected(self):
        self.media["permalink"] = (
            "https://secret@www.instagram.com/reel/Test123/"
        )

        self.assertFalse(self.verify()["ok"])

    def test_missing_token_rejected(self):
        self.account["credentials"]["IG_ACCESS_TOKEN"] = ""

        with patch.object(V.requests, "get") as get:
            result = V.verify_instagram_media(
                self.destination,
                self.media_id
            )

        self.assertFalse(result["ok"])
        get.assert_not_called()

    def test_invalid_media_id_rejected(self):
        with patch.object(V.requests, "get") as get:
            result = V.verify_instagram_media(
                self.destination,
                "invalid"
            )

        self.assertFalse(result["ok"])
        get.assert_not_called()

    def test_network_failure_is_safe(self):
        with patch.object(
            V.requests, "get",
            side_effect=RuntimeError("PRIVATE_TEST_TOKEN")
        ):
            result = V.verify_instagram_media(
                self.destination,
                self.media_id
            )

        self.assertFalse(result["ok"])

        self.assertNotIn(
            "PRIVATE_TEST_TOKEN",
            str(result)
        )

    def test_no_publication_requested(self):
        with patch.object(V.requests, "post") as post:
            result = self.verify()

        self.assertTrue(result["ok"])
        self.assertFalse(result["automatic_retry"])
        post.assert_not_called()

    def test_redirect_rejected(self):
        with patch.object(
            V.requests, "get",
            return_value=self.response({}, 302)
        ):
            result = V.verify_instagram_media(
                self.destination,
                self.media_id
            )

        self.assertFalse(result["ok"])

    def test_account_destination_mismatch(self):
        self.account["credentials"]["IG_USER_ID"] = "999999"

        with patch.object(V.requests, "get") as get:
            result = V.verify_instagram_media(
                self.destination,
                self.media_id
            )

        self.assertFalse(result["ok"])
        get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
