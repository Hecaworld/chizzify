"""Offline tests for read-only remote verification."""

import sys
import unittest

from pathlib import Path
from unittest.mock import patch, Mock

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import publish_verify as V


class RemoteVerificationTests(unittest.TestCase):

    def setUp(self):
        self.key = "instagram:123456"
        self.container = "987654"

        patches = [
            patch.object(
                V.A, "active",
                return_value="test"
            ),
            patch.object(
                V.A, "load",
                return_value={
                    "destinations": {self.key: True}
                }
            ),
            patch.object(
                V.A, "registry",
                return_value={
                    self.key: {
                        "platform": "instagram",
                        "credentials": {
                            "IG_USER_ID": "123456",
                            "IG_ACCESS_TOKEN": "test-secret"
                        }
                    }
                }
            ),
        ]

        for item in patches:
            item.start()
            self.addCleanup(item.stop)

        get_patch = patch.object(V.requests, "get")
        self.get = get_patch.start()
        self.addCleanup(get_patch.stop)

        post_patch = patch.object(V.requests, "post")
        self.post = post_patch.start()
        self.addCleanup(post_patch.stop)

        self.addCleanup(self.post.assert_not_called)

    def response(self, status):
        response = Mock()
        response.ok = True
        response.status_code = 200
        response.content = b"response"
        response.json.return_value = {
            "id": self.container,
            "status_code": status
        }
        self.get.return_value = response

    def verify(self):
        return V.verify_instagram(
            self.key, self.container
        )

    def test_remote_statuses(self):
        for status, action in V.STATUS_ACTIONS.items():
            with self.subTest(status=status):
                self.response(status)

                result = self.verify()

                self.assertTrue(result["ok"])
                self.assertEqual(result["action"], action)
                self.assertFalse(result["automatic_retry"])

    def test_invalid_container(self):
        result = V.verify_instagram(
            self.key, "invalid-id"
        )

        self.assertFalse(result["ok"])
        self.get.assert_not_called()

    def test_unknown_destination(self):
        result = V.verify_instagram(
            "instagram:999999",
            self.container
        )

        self.assertFalse(result["ok"])
        self.get.assert_not_called()

    def test_missing_profile(self):
        with patch.object(
            V.A, "active", return_value=""
        ):
            result = self.verify()

        self.assertFalse(result["ok"])
        self.get.assert_not_called()

    def test_missing_token(self):
        with patch.object(
            V.A, "registry",
            return_value={
                self.key: {
                    "platform": "instagram",
                    "credentials": {}
                }
            }
        ):
            result = self.verify()

        self.assertFalse(result["ok"])
        self.get.assert_not_called()

    def test_network_failure(self):
        self.get.side_effect = TimeoutError(
            "test-secret"
        )

        result = self.verify()

        self.assertFalse(result["ok"])
        self.assertFalse(result["automatic_retry"])
        self.assertNotIn("test-secret", str(result))

    def test_unknown_status(self):
        self.response("UNRECOGNIZED")

        result = self.verify()

        self.assertFalse(result["ok"])
        self.assertEqual(
            result["action"], "manual_review"
        )

    def test_read_only_request(self):
        self.response("FINISHED")

        result = self.verify()

        self.assertTrue(result["ok"])
        self.get.assert_called_once()
        self.post.assert_not_called()

        kwargs = self.get.call_args.kwargs

        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["timeout"], 30)
        self.assertEqual(
            kwargs["params"]["fields"],
            "id,status_code"
        )

    def test_redirect_response_rejected(self):
        self.response("FINISHED")
        self.get.return_value.status_code = 302
        result = self.verify()
        self.assertFalse(result["ok"])

    def test_non_200_success_response_rejected(self):
        self.response("FINISHED")
        self.get.return_value.status_code = 201
        result = self.verify()
        self.assertFalse(result["ok"])

    def test_wrong_container_identity_rejected(self):
        self.response("FINISHED")
        self.get.return_value.json.return_value["id"] = "111111"
        result = self.verify()
        self.assertFalse(result["ok"])

    def test_missing_container_identity_rejected(self):
        self.response("FINISHED")
        del self.get.return_value.json.return_value["id"]
        result = self.verify()
        self.assertFalse(result["ok"])

    def test_wrong_account_identity_rejected(self):
        with patch.object(
            V.A, "registry",
            return_value={
                self.key: {
                    "platform": "instagram",
                    "credentials": {
                        "IG_USER_ID": "999999",
                        "IG_ACCESS_TOKEN": "test-secret"
                    }
                }
            }
        ):
            result = self.verify()

        self.assertFalse(result["ok"])
        self.get.assert_not_called()

    def test_credentials_not_exposed(self):
        self.response("PUBLISHED")

        result = self.verify()

        self.assertNotIn("test-secret", str(result))


if __name__ == "__main__":
    unittest.main()
