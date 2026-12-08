"""Offline regression tests for the recovery CLI."""

import sys
import io
import json
import unittest

from pathlib import Path
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "src")
)

import recovery_cli as C
import publish_lookup as L
import publish_verify as V


class RecoveryCLITests(unittest.TestCase):

    def setUp(self):
        self.video = "videos/test.mp4"
        self.destination = "instagram:123456"

        self.arguments = [
            "--video", self.video,
            "--destination", self.destination
        ]

        patches = {
            "env": patch.object(C.envload, "init"),
            "inspect": patch.object(
                C.publish_lookup,
                "inspect",
                return_value={"ok": True}
            ),
            "resume": patch.object(
                C.publish_resume,
                "resume",
                return_value={"ok": True}
            ),
            "reconcile": patch.object(
                C.publish_reconcile,
                "reconcile",
                return_value={"ok": True}
            ),
            "network": patch(
                "requests.sessions.Session.request",
                side_effect=AssertionError(
                    "Unexpected network request"
                )
            )
        }

        for name, item in patches.items():
            setattr(self, name, item.start())
            self.addCleanup(item.stop)

    def run_command(self, command, extra=None):
        output = io.StringIO()

        with redirect_stdout(output):
            code = C.main(
                [command]
                + self.arguments
                + (extra or [])
            )

        return code, json.loads(output.getvalue())

    def assert_rejected(self, arguments):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                C.main(arguments)

        self.assertEqual(error.exception.code, 2)

        self.resume.assert_not_called()
        self.reconcile.assert_not_called()
        self.inspect.assert_not_called()

    def test_inspect_defaults_to_local(self):
        code, result = self.run_command("inspect")

        self.assertEqual(code, 0)
        self.inspect.assert_called_once_with(
            self.video,
            self.destination,
            remote=False
        )

        self.resume.assert_not_called()

    def test_remote_inspection_is_explicit(self):
        self.run_command("inspect", ["--remote"])

        self.inspect.assert_called_once_with(
            self.video,
            self.destination,
            remote=True
        )

    def test_preview_does_not_approve(self):
        self.run_command("preview")

        self.resume.assert_called_once_with(
            self.video,
            self.destination
        )

    def test_publish_requires_confirmation(self):
        self.assert_rejected(
            ["publish"] + self.arguments
            + ["--approval-id", "a" * 64]
        )

    def test_publish_requires_approval_id(self):
        self.assert_rejected(
            ["publish"] + self.arguments
            + ["--confirm", "PUBLISH"]
        )

    def test_invalid_confirmation_rejected(self):
        self.assert_rejected(
            ["publish"] + self.arguments
            + [
                "--approval-id", "a" * 64,
                "--confirm", "yes"
            ]
        )

    def test_approved_publication_routed_correctly(self):
        code, result = self.run_command(
            "publish",
            [
                "--approval-id", "a" * 64,
                "--confirm", "PUBLISH"
            ]
        )

        self.assertEqual(code, 0)

        self.resume.assert_called_once_with(
            self.video,
            self.destination,
            approved=True,
            approval_id="a" * 64
        )

    def test_reconcile_defaults_to_preview(self):
        self.run_command("reconcile")

        self.reconcile.assert_called_once_with(
            self.video,
            self.destination,
            approved=False
        )

    def test_explicit_reconciliation(self):
        self.run_command(
            "reconcile",
            [
                "--confirm", "RECONCILE",
                "--approval-id", "a" * 64
            ]
        )

        self.reconcile.assert_called_once_with(
            self.video,
            self.destination,
            approved=True,
            approval_id="a" * 64
        )

    def test_reconcile_requires_approval_id(self):
        self.assert_rejected(
            ["reconcile"] + self.arguments
            + ["--confirm", "RECONCILE"]
        )

    def test_reconcile_rejects_invalid_approval_id(self):
        self.assert_rejected(
            ["reconcile"] + self.arguments
            + [
                "--confirm", "RECONCILE",
                "--approval-id", "invalid"
            ]
        )

    def test_reconcile_approval_requires_confirmation(self):
        self.assert_rejected(
            ["reconcile"] + self.arguments
            + ["--approval-id", "a" * 64]
        )

    def test_failed_operation_returns_nonzero(self):
        self.resume.return_value = {"ok": False}

        code, result = self.run_command("preview")

        self.assertEqual(code, 1)
        self.assertFalse(result["ok"])

    def test_exception_does_not_expose_credentials(self):
        self.resume.side_effect = RuntimeError(
            "private-access-token"
        )

        code, result = self.run_command("preview")

        self.assertEqual(code, 1)
        self.assertNotIn(
            "private-access-token",
            str(result)
        )

    def test_missing_destination_rejected(self):
        self.assert_rejected([
            "inspect",
            "--video", self.video
        ])

    def test_missing_video_rejected(self):
        self.assert_rejected([
            "inspect",
            "--destination", self.destination
        ])

    def test_unknown_command_rejected(self):
        self.assert_rejected(["unknown"])

    def test_no_live_network_requests(self):
        self.run_command("preview")
        self.network.assert_not_called()


class RecoveryRoutingTests(unittest.TestCase):

    def setUp(self):
        self.video = "videos/test.mp4"
        self.destination = "instagram:123456"

        self.record = {
            "ok": False,
            "detail": "Publication requires verification.",
            "progress": {
                "stage": "published",
                "container_id": "222222",
                "media_id": "333333"
            }
        }

        patches = {
            "locate": patch.object(
                L,
                "locate",
                return_value={
                    "platform": "instagram",
                    "marker": Path("test.json")
                }
            ),
            "read": patch.object(
                L,
                "read_record",
                return_value=self.record
            ),
            "container": patch.object(
                V,
                "verify_instagram",
                return_value={"ok": True}
            ),
            "media": patch.object(
                V,
                "verify_instagram_media",
                return_value={"ok": True}
            ),
            "network": patch(
                "requests.sessions.Session.request",
                side_effect=AssertionError(
                    "Unexpected network request"
                )
            )
        }

        for name, item in patches.items():
            setattr(self, name, item.start())
            self.addCleanup(item.stop)

    def inspect(self, remote=True):
        return L.inspect(
            self.video,
            self.destination,
            remote=remote
        )

    def test_published_checkpoint_routes_to_media(self):
        self.inspect()

        self.media.assert_called_once_with(
            self.destination,
            "333333"
        )

        self.container.assert_not_called()

    def test_manual_media_checkpoint_takes_precedence(self):
        self.record["manual_recovery"] = {
            "stage": "published_pending_verification",
            "container_id": "444444",
            "media_id": "555555"
        }

        self.inspect()

        self.media.assert_called_once_with(
            self.destination,
            "555555"
        )

        self.container.assert_not_called()

    def test_processing_routes_to_container(self):
        self.record["progress"] = {
            "stage": "processing",
            "container_id": "222222"
        }

        self.inspect()

        self.container.assert_called_once_with(
            self.destination,
            "222222"
        )

        self.media.assert_not_called()

    def test_local_inspection_skips_remote_requests(self):
        self.inspect(remote=False)

        self.container.assert_not_called()
        self.media.assert_not_called()

    def test_completed_attempt_skips_verification(self):
        self.record["ok"] = True

        self.inspect()

        self.container.assert_not_called()
        self.media.assert_not_called()

    def test_verification_exception_is_redacted(self):
        self.media.side_effect = RuntimeError(
            "private-access-token"
        )

        result = self.inspect()

        self.assertFalse(result["remote"]["ok"])
        self.assertNotIn(
            "private-access-token",
            str(result)
        )

    def test_no_live_network_requests(self):
        self.inspect()
        self.network.assert_not_called()


if __name__ == "__main__":
    unittest.main()
