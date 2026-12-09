"""Offline regression tests for automatic startup."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import install_tick as t
import setup_controls as c


import tempfile
from pathlib import Path


class AutomaticStartupTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        marker_patch = patch.object(
            t.startup_state,
            "MARKER",
            Path(temp.name) / ".scheduler-paused"
        )

        marker_patch.start()
        self.addCleanup(marker_patch.stop)

        self.data = {
            "suffix": "startup-test",
            "os": "Linux",
            "installed": None
        }

        self.system = patch.object(t, "SYSTEM", "Linux")
        self.config = patch.object(
            t, "config", return_value=self.data
        )

        self.system.start()
        self.config.start()

        self.addCleanup(self.system.stop)
        self.addCleanup(self.config.stop)

        verification = patch.object(
            t, "verify_linux_timer", return_value=True
        )
        self.verify_linux = verification.start()
        self.addCleanup(verification.stop)

    def test_foreign_installation_protected(self):
        for enabled in (True, False):
            for ownership in (
                "other_installation",
                "unknown",
                "unverified",
                "unregistered"
            ):
                with self.subTest(
                    enabled=enabled,
                    ownership=ownership
                ):
                    with patch.object(
                        t, "timer_ownership",
                        return_value=ownership
                    ), patch.object(t, "command") as cmd:

                        with self.assertRaises(ValueError):
                            t.configure_boot(enabled)

                        cmd.assert_not_called()

    def test_installation_ownership_protection(self):
        for ownership in (
            "other_installation",
            "unknown",
            "unverified"
        ):
            with self.subTest(ownership=ownership):
                with patch.object(
                    t, "timer_ownership",
                    return_value=ownership
                ), patch.object(t, "command") as cmd, \
                     patch.object(t, "claim") as claim:

                    with self.assertRaises(ValueError):
                        t.install()

                    cmd.assert_not_called()
                    claim.assert_not_called()

    def test_removal_ownership_protection(self):
        self.data["installed"] = {
            "root": t.ROOT,
            "name": "chizzify-tick_startup-test",
            "suffix": "startup-test",
            "os": "Linux"
        }

        for ownership in (
            "other_installation",
            "unknown",
            "unverified",
            "unregistered"
        ):
            with self.subTest(ownership=ownership):
                with patch.object(
                    t, "timer_ownership",
                    return_value=ownership
                ), patch.object(t, "command") as cmd:

                    with self.assertRaises(ValueError):
                        t.remove()

                    cmd.assert_not_called()

    def test_enable_boot(self):
        with patch.object(
            t, "timer_ownership", return_value="owned"
        ), patch.object(
            t, "startup_status",
            return_value={"linger": True}
        ), patch.object(
            t, "status",
            return_value={
                "owned": True,
                "active": True,
                "startup_enabled": True,
                "before_login": True
            }
        ), patch.object(t, "command") as cmd:

            result = t.configure_boot(True)

            self.assertTrue(result["startup_enabled"])

            self.assertEqual(cmd.call_count, 2)

            self.assertEqual(
                cmd.call_args_list[0].args[0],
                ["systemctl", "--user", "daemon-reload"]
            )

            self.assertEqual(
                cmd.call_args_list[1].args[0],
                [
                    "systemctl", "--user", "enable", "--now",
                    "chizzify-tick_startup-test.timer"
                ]
            )

    def test_disable_preserves_lingering(self):
        with patch.object(
            t, "timer_ownership", return_value="owned"
        ), patch.object(
            t, "status",
            return_value={
                "owned": True,
                "active": False,
                "startup_enabled": False,
                "linger": True
            }
        ), patch.object(t, "command") as cmd:

            result = t.configure_boot(False)

            self.assertFalse(result["startup_enabled"])
            self.assertTrue(result["linger"])

            cmd.assert_called_once_with([
                "systemctl", "--user", "disable", "--now",
                "chizzify-tick_startup-test.timer"
            ])

    def test_permission_denied(self):
        with patch.object(
            t, "timer_ownership", return_value="owned"
        ), patch.object(
            t, "startup_status",
            return_value={"linger": False}
        ), patch.object(
            t, "command",
            side_effect=RuntimeError("Permission denied")
        ) as cmd:

            with self.assertRaises(RuntimeError):
                t.configure_boot(True)

            self.assertEqual(cmd.call_count, 1)
            self.assertEqual(
                cmd.call_args.args[0][:2],
                ["loginctl", "enable-linger"]
            )

    def test_lingering_not_confirmed(self):
        with patch.object(
            t, "timer_ownership", return_value="owned"
        ), patch.object(
            t, "startup_status",
            return_value={"linger": False}
        ), patch.object(t, "command") as cmd:

            with self.assertRaises(RuntimeError):
                t.configure_boot(True)

            self.assertEqual(cmd.call_count, 1)

    def test_native_verification_failure_blocks_enable(self):
        self.verify_linux.side_effect = ValueError(
            "Native configuration mismatch"
        )

        with patch.object(
            t, "timer_ownership", return_value="owned"
        ), patch.object(t, "command") as cmd:

            with self.assertRaisesRegex(
                ValueError, "Native configuration mismatch"
            ):
                t.configure_boot(True)

            cmd.assert_not_called()

        self.assertEqual(
            self.verify_linux.call_count, 2
        )

        self.assertEqual(
            self.verify_linux.call_args_list[0].args,
            ("chizzify-tick_startup-test",)
        )

        self.assertEqual(
            self.verify_linux.call_args_list[0].kwargs,
            {}
        )

        self.assertEqual(
            self.verify_linux.call_args_list[1].args,
            ("chizzify-tick_startup-test",)
        )

        self.assertEqual(
            self.verify_linux.call_args_list[1].kwargs,
            {"allow_legacy": True}
        )

    def test_native_verification_failure_blocks_disable(self):
        self.verify_linux.side_effect = ValueError(
            "Native configuration mismatch"
        )

        with patch.object(
            t, "timer_ownership", return_value="owned"
        ), patch.object(t, "command") as cmd:

            with self.assertRaisesRegex(
                ValueError, "Native configuration mismatch"
            ):
                t.configure_boot(False)

            cmd.assert_not_called()

        self.verify_linux.assert_called_once_with(
            "chizzify-tick_startup-test"
        )

    def test_foreign_timer_status(self):
        with patch.object(
            t, "timer_ownership",
            return_value="other_installation"
        ), patch.object(
            t, "query",
            return_value={
                "active": True,
                "detail": "active"
            }
        ), patch.object(
            t, "startup_status",
            return_value={
                "startup_enabled": True,
                "before_login": True,
                "linger": True,
                "startup_mode": "boot",
                "startup_detail": "Enabled"
            }
        ):
            result = t.status()

            self.assertFalse(result["active"])
            self.assertFalse(result["owned"])
            self.assertTrue(result["observed_active"])
            self.assertIsNone(result["startup_enabled"])
            self.assertEqual(
                result["startup_mode"],
                "other_installation"
            )

    def test_unsupported_operating_systems(self):
        for system in ("FreeBSD"):
            with self.subTest(system=system):
                with patch.object(
                    t, "SYSTEM", system
                ), patch.object(t, "command") as cmd:

                    with self.assertRaises(ValueError):
                        t.configure_boot(True)

                    cmd.assert_not_called()


class StartupDashboardTests(unittest.TestCase):

    def setUp(self):
        original = c.snapshot()

        def restore():
            with c.LOCK:
                c.STATE.clear()
                c.STATE.update(original)

        self.addCleanup(restore)

    def test_dashboard_enable(self):
        with patch.object(
            t, "configure_boot",
            return_value={"message": "Enabled"}
        ) as mock:

            c.worker("enable-boot")

            mock.assert_called_once_with(True)
            self.assertTrue(c.snapshot()["ok"])

    def test_dashboard_disable(self):
        with patch.object(
            t, "configure_boot",
            return_value={"message": "Disabled"}
        ) as mock:

            c.worker("disable-boot")

            mock.assert_called_once_with(False)
            self.assertTrue(c.snapshot()["ok"])

    def test_dashboard_permission_failure(self):
        with patch.object(
            t, "configure_boot",
            side_effect=RuntimeError("Permission denied")
        ):
            c.worker("enable-boot")

            result = c.snapshot()

            self.assertFalse(result["ok"])
            self.assertIn(
                "Permission denied", result["output"]
            )


if __name__ == "__main__":
    unittest.main()
