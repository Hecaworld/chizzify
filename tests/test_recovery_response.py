"""Regression tests for browser recovery response schemas."""

import sys
import json
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "src")
)

from recovery_response import sanitize, safe_permalink
import publish_lookup as L


class RecoveryResponseTests(unittest.TestCase):

    def test_valid_success(self):
        self.assertEqual(
            sanitize({"ok": True}),
            {"ok": True}
        )

    def test_invalid_response_types(self):
        for value in (None, [], "invalid", 123):
            with self.subTest(value=value):
                self.assertFalse(sanitize(value)["ok"])

    def test_missing_ok_field(self):
        self.assertFalse(
            sanitize({"detail": "test"})["ok"]
        )

    def test_invalid_ok_type(self):
        self.assertFalse(
            sanitize({"ok": "true"})["ok"]
        )

    def test_unknown_top_level_fields_removed(self):
        result = sanitize({
            "ok": True,
            "access_token": "private-token",
            "credentials": {"secret": "private-token"}
        })

        self.assertEqual(result, {"ok": True})

    def test_unknown_nested_fields_removed(self):
        result = sanitize({
            "ok": True,
            "remote": {
                "ok": True,
                "access_token": "private-token",
                "raw_response": "private-token"
            }
        })

        self.assertNotIn(
            "private-token", json.dumps(result)
        )

    def test_nested_recursion_restricted(self):
        result = sanitize({
            "ok": True,
            "remote": {
                "ok": True,
                "remote": {
                    "detail": "unexpected"
                }
            }
        })

        self.assertNotIn("remote", result["remote"])

    def test_automatic_retry_disabled(self):
        result = sanitize({
            "ok": True,
            "automatic_retry": True
        })

        self.assertIs(
            result["automatic_retry"], False
        )

    def test_nested_automatic_retry_disabled(self):
        result = sanitize({
            "ok": True,
            "recovery": {
                "automatic_retry": True
            },
            "remote": {
                "automatic_retry": True
            }
        })

        for key in ("recovery", "remote"):
            self.assertIs(
                result[key]["automatic_retry"],
                False
            )

    def test_valid_recovery_action(self):
        result = sanitize({
            "ok": True,
            "action": "verify_media"
        })

        self.assertEqual(
            result["action"], "verify_media"
        )

    def test_unknown_action_removed(self):
        result = sanitize({
            "ok": True,
            "action": "automatic_publish"
        })

        self.assertNotIn("action", result)

    def test_valid_container_status(self):
        for status in (
            "FINISHED", "IN_PROGRESS",
            "ERROR", "EXPIRED", "PUBLISHED"
        ):
            with self.subTest(status=status):
                result = sanitize({
                    "ok": True,
                    "status_code": status
                })

                self.assertEqual(
                    result["status_code"], status
                )

    def test_invalid_status_removed(self):
        result = sanitize({
            "ok": True,
            "status_code": "UNKNOWN"
        })

        self.assertNotIn("status_code", result)

    def test_valid_media_identifiers(self):
        result = sanitize({
            "ok": True,
            "container_id": "123456789",
            "media_id": "987654321"
        })

        self.assertEqual(
            result["container_id"], "123456789"
        )

        self.assertEqual(
            result["media_id"], "987654321"
        )

    def test_invalid_identifiers_removed(self):
        for value in (
            "abc", "-123", "1" * 33,
            [], {}, True, 123
        ):
            with self.subTest(value=value):
                result = sanitize({
                    "ok": True,
                    "media_id": value
                })

                self.assertNotIn("media_id", result)

    def test_valid_approval_identifier(self):
        result = sanitize({
            "ok": True,
            "approval_id": "a" * 64
        })

        self.assertEqual(
            result["approval_id"], "a" * 64
        )

    def test_invalid_approval_identifier(self):
        for value in (
            "invalid", "g" * 64,
            "a" * 63, 123, None
        ):
            with self.subTest(value=value):
                result = sanitize({
                    "ok": True,
                    "approval_id": value
                })

                self.assertNotIn(
                    "approval_id", result
                )

    def test_nested_approval_identifier_removed(self):
        result = sanitize({
            "ok": True,
            "remote": {
                "approval_id": "a" * 64
            }
        })

        self.assertNotIn(
            "approval_id", result["remote"]
        )

    def test_valid_instagram_permalink(self):
        self.assertTrue(safe_permalink(
            "https://www.instagram.com/reel/ABC_123/"
        ))

        self.assertTrue(safe_permalink(
            "https://instagram.com/reel/ABC-123"
        ))

    def test_unsafe_permalinks_rejected(self):
        urls = [
            "http://instagram.com/reel/ABC/",
            "https://example.com/reel/ABC/",
            "https://instagram.com.example.com/reel/ABC/",
            "https://instagram.com@example.com/reel/ABC/",
            "https://user@instagram.com/reel/ABC/",
            "javascript:alert(1)",
            "https://instagram.com/reel/ABC/?token=secret",
            "https://instagram.com/reel/ABC/#secret",
            "https://instagram.com/reel/../",
            "https://instagram.com/p/ABC/",
            "https://instagram.com:1234/reel/ABC/",
        ]

        for url in urls:
            with self.subTest(url=url):
                self.assertFalse(safe_permalink(url))

    def test_invalid_permalink_removed(self):
        result = sanitize({
            "ok": True,
            "permalink": "https://example.com/"
        })

        self.assertNotIn("permalink", result)

    def test_valid_destinations(self):
        for value in (
            "instagram:123456",
            "facebook:987654",
            "youtube:UC-example_123"
        ):
            with self.subTest(value=value):
                result = sanitize({
                    "ok": True,
                    "destination": value
                })

                self.assertEqual(
                    result["destination"], value
                )

    def test_invalid_destinations_removed(self):
        for value in (
            "unknown:123",
            "instagram:../secret",
            "instagram:",
            123
        ):
            with self.subTest(value=value):
                result = sanitize({
                    "ok": True,
                    "destination": value
                })

                self.assertNotIn(
                    "destination", result
                )

    def test_invalid_boolean_fields_removed(self):
        result = sanitize({
            "ok": True,
            "changed": "yes",
            "publication_requested": 1,
            "remote_verified": []
        })

        self.assertEqual(result, {"ok": True})

    def test_message_length_limited(self):
        result = sanitize({
            "ok": True,
            "detail": "x" * 1000
        })

        self.assertEqual(
            len(result["detail"]), 500
        )

    def test_unexpected_lookup_error_redacted(self):
        with patch.object(
            L, "locate",
            side_effect=ValueError("private-test-token")
        ):
            result = L.inspect(
                "example.mp4",
                "instagram:123456"
            )

        self.assertFalse(result["ok"])

        self.assertNotIn(
            "private-test-token",
            json.dumps(result)
        )

    def test_known_lookup_error_preserved(self):
        with patch.object(
            L, "locate",
            side_effect=ValueError(
                "No active account profile."
            )
        ):
            result = L.inspect(
                "example.mp4",
                "instagram:123456"
            )

        self.assertEqual(
            result["detail"],
            "No active account profile."
        )


if __name__ == "__main__":
    unittest.main()
