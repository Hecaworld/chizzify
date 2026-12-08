import json
import sys
import unittest

from pathlib import Path
from unittest.mock import Mock

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

from publish_errors import (
    PublishingError,
    from_response,
    failure_record,
)


class PublishErrorTests(unittest.TestCase):

    def test_authentication_error(self):
        error = PublishingError(
            "Instagram publish", 400, 190, 463
        )

        self.assertEqual(error.category, "authentication")
        self.assertIn("190", str(error))
        self.assertFalse(error.as_record()["retry_allowed"])

    def test_permission_error(self):
        error = PublishingError(
            "Instagram container", 403, 10
        )

        self.assertEqual(error.category, "permission")

    def test_rate_limit(self):
        error = PublishingError(
            "Instagram publish", 429, 4
        )

        self.assertEqual(error.category, "rate_limit")

    def test_service_error(self):
        error = PublishingError(
            "Instagram upload", 503
        )

        self.assertEqual(error.category, "service_error")
        self.assertTrue(
            error.as_record()["requires_verification"]
        )

    def test_api_credentials_not_exposed(self):
        response = Mock()
        response.status_code = 400

        response.json.return_value = {
            "error": {
                "message": "Access token: SECRET_TOKEN_123",
                "code": 190,
                "error_subcode": 463,
                "fbtrace_id": "PRIVATE_TRACE",
            }
        }

        error = from_response(
            response, "Instagram publish"
        )

        result = json.dumps(error.as_record())

        self.assertNotIn("SECRET_TOKEN_123", result)
        self.assertNotIn("PRIVATE_TRACE", result)
        self.assertIn("190", result)
        self.assertIn("463", result)

    def test_unknown_exception_not_exposed(self):
        error = RuntimeError(
            "password=PRIVATE_PASSWORD"
        )

        result = json.dumps(failure_record(error))

        self.assertNotIn("PRIVATE_PASSWORD", result)
        self.assertIn("Unexpected publishing error", result)

    def test_untrusted_stage_not_exposed(self):
        error = PublishingError(
            "SECRET_ACCESS_TOKEN", 400
        )

        self.assertNotIn(
            "SECRET_ACCESS_TOKEN", str(error)
        )

    def test_invalid_api_codes_not_exposed(self):
        error = PublishingError(
            "Instagram publish",
            400,
            "SECRET_TOKEN",
            "PRIVATE_PASSWORD",
        )

        result = json.dumps(error.as_record())

        self.assertNotIn("SECRET_TOKEN", result)
        self.assertNotIn("PRIVATE_PASSWORD", result)

    def test_non_json_response(self):
        response = Mock()
        response.status_code = 502
        response.json.side_effect = ValueError(
            "Invalid response"
        )

        error = from_response(
            response, "Instagram upload"
        )

        self.assertEqual(error.category, "service_error")


if __name__ == "__main__":
    unittest.main()
