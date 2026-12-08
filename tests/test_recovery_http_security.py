"""Local HTTP security tests for browser recovery."""

import sys
import json
import threading
import unittest
import http.client

from pathlib import Path
from unittest.mock import Mock, patch
from http.server import ThreadingHTTPServer

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "src")
)

import setup_keys as S


class RecoveryHTTPSecurityTests(unittest.TestCase):

    ROUTE = "/api/recovery/security-test"
    TOKEN = "offline-security-test-token"

    def setUp(self):
        self.action = Mock(
            return_value={"ok": True}
        )

        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            S.Handler
        )

        self.port = self.server.server_address[1]
        self.host = f"127.0.0.1:{self.port}"
        self.origin = "http://" + self.host

        patches = [
            patch.object(
                S, "SETUP_TOKEN", self.TOKEN
            ),
            patch.dict(
                S.STATE,
                {"port": self.port}
            ),
            patch.dict(
                S.ROUTES,
                {("POST", self.ROUTE): self.action}
            ),
            patch.object(
                S.Handler, "log_message"
            ),
            patch(
                "requests.sessions.Session.request",
                side_effect=AssertionError(
                    "Unexpected external network request"
                )
            )
        ]

        for item in patches:
            item.start()
            self.addCleanup(item.stop)

        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True
        )

        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, body="{}", headers=None):
        request_headers = {
            "Host": self.host,
            "Origin": self.origin,
            "Content-Type": "application/json",
            "X-Setup-Token": self.TOKEN,
            "Sec-Fetch-Site": "same-origin"
        }

        for key, value in (headers or {}).items():
            if value is None:
                request_headers.pop(key, None)
            else:
                request_headers[key] = value

        connection = http.client.HTTPConnection(
            "127.0.0.1",
            self.port,
            timeout=5
        )

        try:
            connection.request(
                "POST",
                self.ROUTE,
                body=body,
                headers=request_headers
            )

            response = connection.getresponse()

            return (
                response.status,
                response.read().decode(
                    "utf-8", errors="replace"
                )
            )

        finally:
            connection.close()

    def rejected(
        self,
        expected,
        body="{}",
        headers=None
    ):
        status, response = self.request(
            body=body,
            headers=headers
        )

        self.assertEqual(
            status, expected, response
        )

        self.action.assert_not_called()

    def test_valid_authenticated_request(self):
        status, response = self.request()

        self.assertEqual(status, 200)
        self.assertTrue(json.loads(response)["ok"])
        self.action.assert_called_once_with({})

    def test_missing_token_rejected(self):
        self.rejected(
            403,
            headers={"X-Setup-Token": None}
        )

    def test_invalid_token_rejected(self):
        self.rejected(
            403,
            headers={"X-Setup-Token": "incorrect"}
        )

    def test_foreign_host_rejected(self):
        status, response = self.request(
            headers={"Host": "example.invalid"}
        )

        self.assertIn(status, (400, 403))
        self.action.assert_not_called()

    def test_foreign_origin_rejected(self):
        self.rejected(
            403,
            headers={
                "Origin": "https://example.invalid"
            }
        )

    def test_null_origin_rejected(self):
        self.rejected(
            403,
            headers={"Origin": "null"}
        )

    def test_cross_site_request_rejected(self):
        self.rejected(
            403,
            headers={
                "Sec-Fetch-Site": "cross-site"
            }
        )

    def test_plain_text_rejected(self):
        self.rejected(
            415,
            headers={
                "Content-Type": "text/plain"
            }
        )

    def test_missing_content_type_rejected(self):
        self.rejected(
            415,
            headers={"Content-Type": None}
        )

    def test_form_submission_rejected(self):
        self.rejected(
            415,
            headers={
                "Content-Type":
                    "application/x-www-form-urlencoded"
            }
        )

    def test_json_charset_accepted(self):
        status, response = self.request(
            headers={
                "Content-Type":
                    "application/json; charset=utf-8"
            }
        )

        self.assertEqual(status, 200)
        self.action.assert_called_once()

    def test_negative_content_length_rejected(self):
        self.rejected(
            400,
            headers={"Content-Length": "-1"}
        )

    def test_invalid_content_length_rejected(self):
        self.rejected(
            400,
            headers={"Content-Length": "invalid"}
        )

    def test_oversized_content_length_rejected(self):
        self.rejected(
            400,
            headers={"Content-Length": "99999999"}
        )

    def test_malformed_json_rejected(self):
        self.rejected(400, body="{invalid")

    def test_json_array_rejected(self):
        self.rejected(400, body="[]")

    def test_json_string_rejected(self):
        self.rejected(400, body='"hello"')

    def test_json_null_rejected(self):
        self.rejected(400, body="null")

    def test_json_number_rejected(self):
        self.rejected(400, body="123")

    def test_json_boolean_rejected(self):
        self.rejected(400, body="true")

    def test_valid_object_delivered_correctly(self):
        body = {
            "video": "example.mp4",
            "destination": "instagram:123456"
        }

        status, response = self.request(
            body=json.dumps(body)
        )

        self.assertEqual(status, 200)
        self.action.assert_called_once_with(body)

    def test_unexpected_exception_redacted(self):
        self.action.side_effect = RuntimeError(
            "private-access-token"
        )

        status, response = self.request()

        self.assertEqual(status, 500)

        self.assertNotIn(
            "private-access-token",
            response
        )

        self.assertIn(
            "Recovery operation failed",
            response
        )


if __name__ == "__main__":
    unittest.main()
