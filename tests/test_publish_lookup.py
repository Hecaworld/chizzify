"""Publication lookup and recovery inspection tests."""

import sys
import json
import hashlib
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "src")
)

import multi_accounts as A
import publish_lookup as L


class PublicationLookupTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.video = self.root / "test.mp4"
        self.video.write_bytes(b"test video content")

        self.destination = "instagram:123456"

        self.store = self.root / "accounts"
        self.store.mkdir()

        attempts = self.store / "attempts"
        attempts.mkdir()

        digest = hashlib.sha256(
            self.video.read_bytes()
        ).hexdigest()

        marker_id = hashlib.sha256(
            (digest + self.destination).encode()
        ).hexdigest()

        self.marker = attempts / (marker_id + ".json")

        self.record = {
            "ok": False,
            "detail": "Upload failed.",
            "progress": {
                "stage": "container_created",
                "container_id": "654321"
            }
        }

        self.marker.write_text(json.dumps(self.record))

        patches = [
            patch.object(A.accounts, "STORE", self.store),
            patch.object(A, "active", return_value="test"),
            patch.object(A, "load", return_value={
                "destinations": {
                    self.destination: True
                }
            }),
            patch.object(A, "registry", return_value={
                self.destination: {
                    "platform": "instagram",
                    "name": "Test account"
                }
            }),
        ]

        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def test_correct_marker_located(self):
        context = L.locate(
            self.video,
            self.destination
        )

        self.assertEqual(
            context["marker"],
            self.marker
        )

    def test_failed_attempt_inspected(self):
        result = L.inspect(
            self.video,
            self.destination
        )

        self.assertTrue(result["ok"])
        self.assertFalse(result["publication_successful"])

        self.assertEqual(
            result["recovery"]["action"],
            "inspect_container"
        )

    def test_unknown_destination_rejected(self):
        result = L.inspect(
            self.video,
            "instagram:999999"
        )

        self.assertFalse(result["ok"])

    def test_missing_video_rejected(self):
        result = L.inspect(
            self.root / "missing.mp4",
            self.destination
        )

        self.assertFalse(result["ok"])

    def test_missing_record_rejected(self):
        self.marker.unlink()

        result = L.inspect(
            self.video,
            self.destination
        )

        self.assertFalse(result["ok"])
        self.assertFalse(self.marker.exists())

    def test_corrupt_record_rejected(self):
        self.marker.write_text("invalid json")

        result = L.inspect(
            self.video,
            self.destination
        )

        self.assertFalse(result["ok"])
        self.assertFalse(result["automatic_retry"])

    def test_invalid_record_structure_rejected(self):
        self.marker.write_text('{"ok": "yes"}')

        result = L.inspect(
            self.video,
            self.destination
        )

        self.assertFalse(result["ok"])

    def test_successful_record_skips_remote_check(self):
        self.record["ok"] = True
        self.marker.write_text(json.dumps(self.record))

        with patch(
            "publish_verify.verify_instagram"
        ) as verify:

            result = L.inspect(
                self.video,
                self.destination,
                remote=True
            )

        self.assertTrue(result["publication_successful"])
        verify.assert_not_called()

    def test_remote_verification_is_opt_in(self):
        with patch(
            "publish_verify.verify_instagram"
        ) as verify:

            L.inspect(
                self.video,
                self.destination
            )

        verify.assert_not_called()

    def test_remote_verification_uses_saved_container(self):
        with patch(
            "publish_verify.verify_instagram",
            return_value={
                "ok": True,
                "status_code": "FINISHED"
            }
        ) as verify:

            result = L.inspect(
                self.video,
                self.destination,
                remote=True
            )

        verify.assert_called_once_with(
            self.destination,
            "654321"
        )

        self.assertEqual(
            result["remote"]["status_code"],
            "FINISHED"
        )

    def test_manual_recovery_container_takes_precedence(self):
        self.record["manual_recovery"] = {
            "stage": "publish_requested",
            "container_id": "777777"
        }

        self.marker.write_text(json.dumps(self.record))

        with patch(
            "publish_verify.verify_instagram",
            return_value={"ok": True}
        ) as verify:

            L.inspect(
                self.video,
                self.destination,
                remote=True
            )

        verify.assert_called_once_with(
            self.destination,
            "777777"
        )

    def test_record_remains_unchanged(self):
        before = self.marker.read_bytes()

        L.inspect(
            self.video,
            self.destination
        )

        self.assertEqual(
            self.marker.read_bytes(),
            before
        )

    def test_no_automatic_publication(self):
        result = L.inspect(
            self.video,
            self.destination
        )

        self.assertFalse(result["automatic_retry"])
        self.assertFalse(result["publication_requested"])

    def test_disabled_destination_can_be_inspected(self):
        with patch.object(
            A, "load",
            return_value={
                "destinations": {
                    self.destination: False
                }
            }
        ):
            result = L.inspect(
                self.video,
                self.destination
            )

        self.assertTrue(result["ok"])


if __name__ == "__main__":
    unittest.main()
