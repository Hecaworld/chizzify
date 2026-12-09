"""Mocked Windows native startup integration tests."""

import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import install_tick as t


class WindowsStartupControlTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.name = "Chizzify tick_test"

        patches = [
            patch.object(t, "SYSTEM", "Windows"),
            patch.object(
                t.startup_state,
                "MARKER",
                Path(temp.name) / ".scheduler-paused"
            ),
            patch.object(
                t, "config",
                return_value={
                    "suffix": "test",
                    "os": "Windows",
                    "installed": None
                }
            ),
            patch.object(
                t, "timer_ownership",
                return_value="owned"
            )
        ]

        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def state(self, enabled=True, boot=False):
        return {
            "owned": True,
            "active": enabled,
            "startup_enabled": enabled,
            "before_login": enabled and boot,
            "startup_mode": (
                ("boot" if boot else "login")
                if enabled else "disabled"
            )
        }

    def test_enable_login_startup(self):
        t.startup_state.pause()

        with patch.object(
            t, "verify_windows_task",
            return_value=self.state(False)
        ), patch.object(
            t, "status",
            return_value=self.state()
        ), patch.object(t, "command") as command:

            result = t.configure_boot(True)

        command.assert_called_once_with([
            "schtasks.exe", "/Change",
            "/TN", self.name, "/ENABLE"
        ])

        self.assertFalse(result["scheduling_paused"])
        self.assertFalse(t.startup_state.is_paused())

    def test_enable_existing_boot_task(self):
        with patch.object(
            t, "verify_windows_task",
            return_value=self.state(boot=True)
        ), patch.object(
            t, "status",
            return_value=self.state(boot=True)
        ), patch.object(t, "command"):

            result = t.configure_boot(True)

        self.assertTrue(result["before_login"])
        self.assertFalse(t.startup_state.is_paused())

    def test_disable_startup(self):
        with patch.object(
            t, "verify_windows_task",
            return_value=self.state()
        ), patch.object(
            t, "status",
            return_value=self.state(False)
        ), patch.object(t, "command") as command:

            result = t.configure_boot(False)

        command.assert_called_once_with([
            "schtasks.exe", "/Change",
            "/TN", self.name, "/DISABLE"
        ])

        self.assertTrue(result["scheduling_paused"])
        self.assertTrue(t.startup_state.is_paused())

    def test_permission_failure(self):
        with patch.object(
            t, "verify_windows_task",
            return_value=self.state()
        ), patch.object(
            t, "command",
            side_effect=RuntimeError("Access denied")
        ):
            with self.assertRaises(RuntimeError):
                t.configure_boot(True)

        self.assertTrue(t.startup_state.is_paused())

    def test_verification_failure(self):
        with patch.object(
            t, "verify_windows_task",
            return_value=self.state()
        ), patch.object(
            t, "status",
            return_value=self.state(False)
        ), patch.object(t, "command"):

            with self.assertRaises(RuntimeError):
                t.configure_boot(True)

        self.assertTrue(t.startup_state.is_paused())

    def test_modified_task_protected(self):
        with patch.object(
            t, "verify_windows_task",
            side_effect=ValueError("Task mismatch")
        ), patch.object(t, "command") as command:

            with self.assertRaises(ValueError):
                t.configure_boot(False)

        command.assert_not_called()
        self.assertFalse(t.startup_state.is_paused())

    def test_foreign_installation_protected(self):
        with patch.object(
            t, "timer_ownership",
            return_value="other_installation"
        ), patch.object(t, "command") as command:

            with self.assertRaises(ValueError):
                t.configure_boot(True)

        command.assert_not_called()

    def test_unverified_status(self):
        with patch.object(
            t, "verify_windows_task",
            side_effect=ValueError("Task mismatch")
        ):
            result = t.startup_status(
                "Windows", self.name
            )

        self.assertIsNone(result["startup_enabled"])
        self.assertEqual(
            result["startup_mode"], "unverified"
        )

    def test_status_dispatch(self):
        with patch.object(
            t, "verify_windows_task",
            return_value=self.state()
        ):
            result = t.startup_status(
                "Windows", self.name
            )

        self.assertEqual(result["startup_mode"], "login")


if __name__ == "__main__":
    unittest.main()
