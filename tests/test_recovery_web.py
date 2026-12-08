"""Offline regression tests for browser recovery APIs."""

import sys
import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "src")
)

import recovery_web as W
import setup_keys as S


class RecoveryWebTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.videos = self.root / "videos"
        self.videos.mkdir()

        self.video = self.videos / "test-video.mp4"
        self.video.write_bytes(b"test-video")

        self.outside = self.root / "outside.mp4"
        self.outside.write_bytes(b"outside-video")

        self.destination = "instagram:123456"

        self.accounts = [
            {"member": True,
                "id": self.destination,
                "platform": "instagram",
                "name": "Test Instagram",
                "enabled": True,
                "credentials": {
                    "IG_ACCESS_TOKEN": "private-test-token"
                }
            },
            {"member": True,
                "id": "youtube:987654",
                "platform": "youtube",
                "name": "Test YouTube",
                "enabled": False
            }
        ]

        self.body = {
            "video": self.video.name,
            "destination": self.destination
        }

        patches = {
            "video_root": patch.object(
                W.jobs, "VIDEOS_DIR", self.videos
            ),
            "active": patch.object(
                W.A, "active", return_value="test"
            ),
            "public": patch.object(
                W.A, "public",
                return_value=self.accounts
            ),
            "lookup": patch.object(
                W.L, "inspect",
                return_value={"ok": True}
            ),
            "resume": patch.object(
                W.R, "resume",
                return_value={"ok": True}
            ),
            "reconciliation": patch.object(
                W.C, "reconcile",
                return_value={"ok": True}
            ),
            "network": patch(
                "requests.sessions.Session.request",
                side_effect=AssertionError(
                    "Unexpected external network request"
                )
            )
        }

        for name, item in patches.items():
            setattr(self, name, item.start())
            self.addCleanup(item.stop)

    def assert_no_operation(self):
        self.lookup.assert_not_called()
        self.resume.assert_not_called()
        self.reconciliation.assert_not_called()

    def test_valid_video_accepted(self):
        self.assertEqual(
            W.safe_video(self.video.name),
            self.video.resolve()
        )

    def test_missing_video_rejected(self):
        self.assertIsNone(
            W.safe_video("missing.mp4")
        )

    def test_absolute_path_rejected(self):
        self.assertIsNone(
            W.safe_video(str(self.outside))
        )

    def test_parent_traversal_rejected(self):
        self.assertIsNone(
            W.safe_video("../outside.mp4")
        )

    def test_windows_path_rejected(self):
        self.assertIsNone(
            W.safe_video(r"..\outside.mp4")
        )

    def test_encoded_traversal_rejected(self):
        self.assertIsNone(
            W.safe_video("%2e%2e%2foutside.mp4")
        )

    def test_non_mp4_rejected(self):
        path = self.videos / "secret.txt"
        path.write_text("private")

        self.assertIsNone(
            W.safe_video(path.name)
        )

    def test_directory_rejected(self):
        path = self.videos / "directory.mp4"
        path.mkdir()

        self.assertIsNone(
            W.safe_video(path.name)
        )

    def test_symbolic_link_rejected(self):
        link = self.videos / "linked.mp4"

        try:
            link.symlink_to(self.outside)
        except OSError:
            self.skipTest(
                "Symbolic links unavailable"
            )

        self.assertIsNone(
            W.safe_video(link.name)
        )

    def test_invalid_filename_types_rejected(self):
        for value in (None, 123, [], {}):
            with self.subTest(value=value):
                self.assertIsNone(
                    W.safe_video(value)
                )

    def test_options_lists_local_videos(self):
        result = W.options({})

        self.assertTrue(result["ok"])
        self.assertEqual(
            len(result["videos"]), 1
        )
        self.assertEqual(
            result["videos"][0]["name"],
            self.video.name
        )

    def test_options_excludes_non_mp4(self):
        (self.videos / "secret.txt").write_text(
            "private"
        )

        result = W.options({})

        self.assertEqual(
            len(result["videos"]), 1
        )

    def test_options_includes_disabled_destinations(self):
        result = W.options({})

        self.assertEqual(
            len(result["destinations"]), 2
        )
        self.assertFalse(
            result["destinations"][1]["enabled"]
        )

    def test_options_does_not_expose_credentials(self):
        result = W.options({})
        encoded = json.dumps(result)

        self.assertNotIn(
            "private-test-token", encoded
        )
        self.assertNotIn(
            "IG_ACCESS_TOKEN", encoded
        )
        self.assertNotIn(
            str(self.root), encoded
        )

    def test_no_active_profile(self):
        self.active.return_value = ""

        result = W.options({})

        self.assertEqual(
            result["destinations"], []
        )

    def test_invalid_body_rejected(self):
        result = W.inspect([])

        self.assertFalse(result["ok"])
        self.assert_no_operation()

    def test_invalid_video_rejected(self):
        result = W.inspect({
            **self.body,
            "video": "../outside.mp4"
        })

        self.assertFalse(result["ok"])
        self.assert_no_operation()

    def test_unknown_destination_rejected(self):
        result = W.inspect({
            **self.body,
            "destination": "instagram:999999"
        })

        self.assertFalse(result["ok"])
        self.assert_no_operation()

    def test_inspect_defaults_to_local(self):
        result = W.inspect(self.body)

        self.assertTrue(result["ok"])

        self.lookup.assert_called_once_with(
            self.video.resolve(),
            self.destination,
            remote=False
        )

    def test_remote_inspection_explicit(self):
        W.inspect({
            **self.body,
            "remote": True
        })

        self.lookup.assert_called_once_with(
            self.video.resolve(),
            self.destination,
            remote=True
        )

    def test_truthy_string_not_remote_approval(self):
        W.inspect({
            **self.body,
            "remote": "true"
        })

        self.lookup.assert_called_once_with(
            self.video.resolve(),
            self.destination,
            remote=False
        )

    def test_preview_does_not_publish(self):
        W.preview(self.body)

        self.resume.assert_called_once_with(
            self.video.resolve(),
            self.destination
        )

    def test_publish_requires_confirmation(self):
        result = W.publish({
            **self.body,
            "approval_id": "a" * 64
        })

        self.assertFalse(result["ok"])
        self.assert_no_operation()

    def test_publish_requires_approval_id(self):
        result = W.publish({
            **self.body,
            "confirm": "PUBLISH"
        })

        self.assertFalse(result["ok"])
        self.assert_no_operation()

    def test_invalid_approval_id_rejected(self):
        for approval in (
            "invalid", "g" * 64, 123, None
        ):
            with self.subTest(approval=approval):
                result = W.publish({
                    **self.body,
                    "confirm": "PUBLISH",
                    "approval_id": approval
                })

                self.assertFalse(result["ok"])

        self.assert_no_operation()

    def test_incorrect_confirmation_rejected(self):
        result = W.publish({
            **self.body,
            "confirm": "yes",
            "approval_id": "a" * 64
        })

        self.assertFalse(result["ok"])
        self.assert_no_operation()

    def test_approved_publication_routed(self):
        result = W.publish({
            **self.body,
            "confirm": "PUBLISH",
            "approval_id": "a" * 64
        })

        self.assertTrue(result["ok"])

        self.resume.assert_called_once_with(
            self.video.resolve(),
            self.destination,
            approved=True,
            approval_id="a" * 64
        )

    def test_reconciliation_preview(self):
        W.reconcile_preview(self.body)

        self.reconciliation.assert_called_once_with(
            self.video.resolve(),
            self.destination,
            approved=False
        )

    def test_reconciliation_requires_confirmation(self):
        result = W.reconcile(self.body)

        self.assertFalse(result["ok"])
        self.assert_no_operation()

    def test_approved_reconciliation_routed(self):
        W.reconcile({
            **self.body,
            "confirm": "RECONCILE",
            "approval_id": "a" * 64
        })

        self.reconciliation.assert_called_once_with(
            self.video.resolve(),
            self.destination,
            approved=True,
            approval_id="a" * 64
        )

    def test_reconciliation_requires_approval_id(self):
        body = dict(self.body)
        body.pop("approval_id", None)
        body["confirm"] = "RECONCILE"

        result = W.reconcile(body)

        self.assertFalse(result["ok"])
        self.assert_no_operation()

    def test_reconciliation_rejects_invalid_approval_id(self):
        for approval in (
            None, "", "invalid", 123, "a" * 63,
            "g" * 64, "A" * 64
        ):
            with self.subTest(approval=approval):
                result = W.reconcile({
                    **self.body,
                    "confirm": "RECONCILE",
                    "approval_id": approval
                })

                self.assertFalse(result["ok"])
                self.assert_no_operation()

    def test_unexpected_response_fields_removed(self):
        self.lookup.return_value = {
            "ok": True,
            "credentials": "private-test-token",
            "filesystem_path": str(self.root)
        }

        result = W.inspect(self.body)

        self.assertEqual(
            result, {"ok": True}
        )

    def test_exception_is_redacted(self):
        self.lookup.side_effect = RuntimeError(
            "private-test-token"
        )

        result = W.inspect(self.body)

        self.assertFalse(result["ok"])
        self.assertNotIn(
            "private-test-token",
            json.dumps(result)
        )

    def test_invalid_service_response_rejected(self):
        self.lookup.return_value = None

        result = W.inspect(self.body)

        self.assertFalse(result["ok"])

    def test_unknown_operation_rejected(self):
        result = W.operation(
            self.body, "unknown"
        )

        self.assertFalse(result["ok"])
        self.assert_no_operation()

    def test_no_live_network_requests(self):
        W.options({})
        W.inspect(self.body)
        W.preview(self.body)

        self.network.assert_not_called()

    def test_all_recovery_routes_are_post_only(self):
        for action in (
            "options",
            "inspect",
            "preview",
            "publish",
            "reconcile-preview",
            "reconcile"
        ):
            route = "/api/recovery/" + action

            self.assertIn(
                ("POST", route), S.ROUTES
            )

            self.assertNotIn(
                ("GET", route), S.ROUTES
            )


    def test_profile_membership_filter(self):
        from unittest.mock import patch
        import recovery_web as W

        records = [
            {
                "id": "instagram:111",
                "platform": "instagram",
                "name": "Enabled member",
                "enabled": True,
                "member": True
            },
            {
                "id": "facebook:222",
                "platform": "facebook",
                "name": "Disabled member",
                "enabled": False,
                "member": True
            },
            {
                "id": "youtube:333",
                "platform": "youtube",
                "name": "Other profile",
                "enabled": False,
                "member": False
            },
            {
                "id": "instagram:444",
                "platform": "instagram",
                "name": "Missing membership",
                "enabled": True
            }
        ]

        with patch.object(
            W.A, "active", return_value="test-profile"
        ), patch.object(
            W.A, "public", return_value=records
        ):
            result = W.destinations()

        self.assertEqual(
            {item["id"] for item in result},
            {"instagram:111", "facebook:222"}
        )

        self.assertFalse(
            next(
                item["enabled"]
                for item in result
                if item["id"] == "facebook:222"
            )
        )

    def test_membership_requires_explicit_boolean(self):
        from unittest.mock import patch
        import recovery_web as W

        records = [
            {
                "id": "instagram:" + str(index),
                "platform": "instagram",
                "name": "Invalid membership",
                "enabled": True,
                "member": value
            }
            for index, value in enumerate(
                [False, None, 1, "true", "True"],
                start=100
            )
        ]

        with patch.object(
            W.A, "active", return_value="test-profile"
        ), patch.object(
            W.A, "public", return_value=records
        ):
            self.assertEqual(W.destinations(), [])

    def test_nonmember_operations_are_blocked(self):
        from unittest.mock import patch
        from pathlib import Path
        import recovery_web as W

        records = [{
            "id": "instagram:999",
            "platform": "instagram",
            "name": "Other profile",
            "enabled": True,
            "member": False
        }]

        body = {
            "video": "simulated.mp4",
            "destination": "instagram:999",
            "approval_id": "a" * 64
        }

        with patch.object(
            W.A, "active", return_value="test-profile"
        ), patch.object(
            W.A, "public", return_value=records
        ), patch.object(
            W, "safe_video",
            return_value=Path("simulated.mp4")
        ), patch.object(
            W.L, "inspect"
        ) as inspect_mock, patch.object(
            W.R, "resume"
        ) as resume_mock, patch.object(
            W.C, "reconcile"
        ) as reconcile_mock:

            for action in (
                "inspect",
                "preview",
                "publish",
                "reconcile-preview",
                "reconcile"
            ):
                with self.subTest(action=action):
                    request = dict(body)
                    request["confirm"] = (
                        "PUBLISH"
                        if action == "publish"
                        else "RECONCILE"
                    )

                    result = W.operation(request, action)

                    self.assertFalse(result["ok"])

                    self.assertIn(
                        "active profile",
                        result["detail"]
                    )

            inspect_mock.assert_not_called()
            resume_mock.assert_not_called()
            reconcile_mock.assert_not_called()



if __name__ == "__main__":
    unittest.main()
