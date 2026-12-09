"""Linux automatic startup suspension integration."""

import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import install_tick as t


class LinuxStartupSuspensionTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        patches = [
            patch.object(
                t, "verify_linux_timer",
                return_value=True
            ),
            patch.object(
                t.startup_state,
                "MARKER",
                Path(temp.name) / ".scheduler-paused"
            ),
            patch.object(t, "SYSTEM", "Linux"),
            patch.object(
                t, "config",
                return_value={
                    "suffix": "startup-test",
                    "os": "Linux",
                    "installed": None
                }
            ),
            patch.object(
                t, "timer_ownership",
                return_value="owned"
            ),
            patch.object(
                t, "startup_status",
                return_value={"linger": True}
            )
        ]

        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def enabled_status(self):
        return {
            "owned": True,
            "active": True,
            "startup_enabled": True,
            "before_login": True
        }

    def disabled_status(self):
        return {
            "owned": True,
            "active": False,
            "startup_enabled": False,
            "before_login": False
        }

    def test_enable_resumes_scheduling(self):
        t.startup_state.pause()

        with patch.object(
            t, "status",
            return_value=self.enabled_status()
        ), patch.object(t, "command"):

            result = t.configure_boot(True)

        self.assertFalse(t.startup_state.is_paused())
        self.assertFalse(result["scheduling_paused"])

    def test_disable_suspends_scheduling(self):
        with patch.object(
            t, "status",
            return_value=self.disabled_status()
        ), patch.object(t, "command"):

            result = t.configure_boot(False)

        self.assertTrue(t.startup_state.is_paused())
        self.assertTrue(result["scheduling_paused"])

    def test_failed_enable_remains_suspended(self):
        with patch.object(
            t, "command",
            side_effect=RuntimeError("Permission denied")
        ):
            with self.assertRaises(RuntimeError):
                t.configure_boot(True)

        self.assertTrue(t.startup_state.is_paused())

    def test_failed_disable_remains_suspended(self):
        with patch.object(
            t, "command",
            side_effect=RuntimeError("Permission denied")
        ):
            with self.assertRaises(RuntimeError):
                t.configure_boot(False)

        self.assertTrue(t.startup_state.is_paused())

    def test_unverified_enable_remains_suspended(self):
        with patch.object(
            t, "status",
            return_value=self.disabled_status()
        ), patch.object(t, "command"):

            with self.assertRaises(RuntimeError):
                t.configure_boot(True)

        self.assertTrue(t.startup_state.is_paused())

    def test_foreign_timer_preserves_local_state(self):
        with patch.object(
            t, "timer_ownership",
            return_value="other_installation"
        ), patch.object(t, "command") as command:

            with self.assertRaises(ValueError):
                t.configure_boot(False)

        command.assert_not_called()
        self.assertFalse(t.startup_state.is_paused())


if __name__ == "__main__":
    unittest.main()
