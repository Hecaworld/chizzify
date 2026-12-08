"""Safe Instagram upload-server diagnostic tests."""

import sys
import json
import unittest

from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "src")
)

from publish_errors import from_response, failure_record


class Response:
    def __init__(self, data, status=400):
        self.data = data
        self.status_code = status

    def json(self):
        return self.data


class UploadDiagnosticTests(unittest.TestCase):

    def parse(self, data, status=400,
              stage="Instagram upload"):

        error = from_response(
            Response(data, status),
            stage
        )

        return failure_record(error)

    def test_debug_info_recognized(self):
        result = self.parse({
            "debug_info": {}
        })

        self.assertEqual(
            result["category"],
            "upload_server_rejection"
        )

        self.assertEqual(
            result["diagnostic_source"],
            "upload_server"
        )

    def test_numeric_codes_preserved(self):
        result = self.parse({
            "debug_info": {
                "error_code": 123,
                "error_subcode": 456
            }
        })

        self.assertEqual(result["api_code"], 123)
        self.assertEqual(result["api_subcode"], 456)

    def test_standard_error_takes_precedence(self):
        result = self.parse({
            "error": {"code": 190},
            "debug_info": {"code": 123}
        })

        self.assertEqual(result["api_code"], 190)

        self.assertEqual(
            result["category"],
            "authentication"
        )

    def test_sensitive_messages_discarded(self):
        result = self.parse({
            "debug_info": {
                "message": "SECRET_ACCESS_TOKEN",
                "url": "https://example.invalid/secret",
                "token": "PRIVATE_CREDENTIAL"
            }
        })

        serialized = json.dumps(result)

        for secret in (
            "SECRET_ACCESS_TOKEN",
            "PRIVATE_CREDENTIAL",
            "example.invalid"
        ):
            self.assertNotIn(secret, serialized)

    def test_non_numeric_code_discarded(self):
        result = self.parse({
            "debug_info": {
                "code": "PRIVATE_CREDENTIAL"
            }
        })

        self.assertIsNone(result["api_code"])

    def test_string_debug_info_safe(self):
        result = self.parse({
            "debug_info": "SECRET_SERVER_RESPONSE"
        })

        self.assertEqual(
            result["diagnostic_source"],
            "upload_server"
        )

        self.assertNotIn(
            "SECRET_SERVER_RESPONSE",
            json.dumps(result)
        )

    def test_other_platforms_unaffected(self):
        result = self.parse(
            {"debug_info": {"code": 123}},
            stage="Facebook upload"
        )

        self.assertNotIn(
            "diagnostic_source",
            result
        )

        self.assertIsNone(result["api_code"])

    def test_automatic_retry_remains_disabled(self):
        result = self.parse({
            "debug_info": {}
        })

        self.assertFalse(result["retry_allowed"])
        self.assertTrue(result["requires_verification"])

    def test_rate_limit_classification_preserved(self):
        result = self.parse({
            "debug_info": {"code": 4}
        }, status=429)

        self.assertEqual(
            result["category"],
            "rate_limit"
        )

    def test_service_error_classification_preserved(self):
        result = self.parse({
            "debug_info": {}
        }, status=503)

        self.assertEqual(
            result["category"],
            "service_error"
        )


if __name__ == "__main__":
    unittest.main()
