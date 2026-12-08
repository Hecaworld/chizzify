"""Offline tests for publishing attempt safeguards."""

import hashlib
import json
import os
import unittest

from unittest.mock import patch

import test_publish_recovery as recovery
import multi_accounts as A
import multi_publish as M


class PublishingSafeguardTests(unittest.TestCase):

    setUp = recovery.PublishingRecoveryTests.setUp
    dispatch = recovery.PublishingRecoveryTests.dispatch
    record = recovery.PublishingRecoveryTests.record
    successful_publisher = (
        recovery.PublishingRecoveryTests.successful_publisher
    )

    def write_record(self, content):
        self.marker.parent.mkdir(
            mode=0o700,
            exist_ok=True
        )
        self.marker.write_text(content)

    def assert_blocked(self, original):
        result = self.dispatch()

        self.assertFalse(result["ok"])
        self.assertFalse(result["retry_allowed"])
        self.assertTrue(result["requires_verification"])
        self.assertEqual(
            result["category"],
            "record_unreadable"
        )

        self.publisher.assert_not_called()

        self.assertEqual(
            self.marker.read_text(),
            original
        )

    def test_damaged_json_record(self):
        original = '{"ok":'

        self.write_record(original)
        self.assert_blocked(original)

    def test_invalid_record_structure(self):
        for original in (
            "[]",
            "{}",
            '{"ok": "yes", "detail": "test"}',
            '{"ok": true, "detail": 123}',
        ):
            with self.subTest(record=original):
                self.write_record(original)
                self.assert_blocked(original)

    def test_empty_attempt_record(self):
        self.write_record("")
        self.assert_blocked("")

    def test_existing_successful_record(self):
        original = {
            "ok": True,
            "detail": "instagram_media_id:222222",
            "remote_verified": True,
            "reconciled": True,
        }

        self.write_record(json.dumps(original))

        result = self.dispatch()

        self.assertEqual(result, original)
        self.assertEqual(self.record(), original)

        self.publisher.assert_not_called()

    def test_damaged_record_does_not_block_other_accounts(self):
        self.write_record("{damaged")

        A.add(
            {
                "IG_USER_ID": "987654321",
                "IG_ACCESS_TOKEN": "second-test-token",
            },
            {"instagram": "Second test account"}
        )

        self.publisher.side_effect = (
            self.successful_publisher
        )

        results = M.dispatch(
            self.video,
            "Test title",
            "Test description",
            [],
            [],
            "private",
            platforms=["instagram"],
            short=True,
        )

        self.assertFalse(results[self.key]["ok"])

        self.assertTrue(
            results["instagram:987654321"]["ok"]
        )

        self.publisher.assert_called_once()

        self.assertEqual(
            self.marker.read_text(),
            "{damaged"
        )

    def test_initial_sync_before_publishing(self):
        with patch.object(
            os, "fsync", wraps=os.fsync
        ) as sync:

            def publish(*args):
                expected = (
                    2 if os.name == "posix" else 1
                )

                self.assertGreaterEqual(
                    sync.call_count,
                    expected
                )

                initial = self.record()

                self.assertFalse(initial["ok"])

                return self.successful_publisher(*args)

            self.publisher.side_effect = publish

            result = self.dispatch()

            self.assertTrue(result["ok"])
            self.publisher.assert_called_once()


if __name__ == "__main__":
    unittest.main()
