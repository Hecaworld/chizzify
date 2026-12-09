"""Offline macOS boot export integration tests."""

import plistlib
import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import install_tick as t


class MacBootExportTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.folder = Path(temp.name)

        patches = [
            patch.object(t, "SYSTEM", "Darwin"),
            patch.object(t, "ROOT", str(self.folder)),
            patch.object(
                t, "SCHEDULER",
                str(self.folder / "src" / "scheduler.py")
            ),
            patch.object(
                t.startup_state,
                "MARKER",
                self.folder / ".scheduler-paused"
            ),
            patch.object(
                t, "config",
                return_value={
                    "suffix": "test",
                    "os": "Darwin",
                    "installed": None
                }
            ),
            patch.object(
                t, "timer_ownership",
                return_value="owned"
            ),
            patch.object(
                t, "verify_mac_agent",
                return_value="/Users/test/agent.plist"
            ),
            patch.object(
                t, "mac_boot_identity",
                return_value=("test", 501, "/Users/test")
            )
        ]

        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def test_export_creates_plist(self):
        result = t.export_mac_boot_task()

        destination = Path(result["path"])

        self.assertTrue(destination.is_file())

        definition = plistlib.loads(
            destination.read_bytes()
        )

        self.assertEqual(
            definition["UserName"], "test"
        )

        self.assertEqual(
            definition["StartInterval"], 300
        )

        self.assertEqual(
            definition["Label"],
            "com.chizzify.tick_test.boot"
        )

    def test_authorization_required(self):
        result = t.export_mac_boot_task()

        self.assertEqual(
            result["startup_mode"],
            "authorization_required"
        )

    def test_no_privileged_commands(self):
        with patch.object(t, "command") as command:
            t.export_mac_boot_task()

        command.assert_not_called()

    def test_preserves_suspension(self):
        t.startup_state.pause()

        t.export_mac_boot_task()

        self.assertTrue(
            t.startup_state.is_paused()
        )

    def test_foreign_installation_rejected(self):
        with patch.object(
            t, "timer_ownership",
            return_value="other_installation"
        ):
            with self.assertRaises(ValueError):
                t.export_mac_boot_task()

        self.assertFalse(
            (self.folder / "runtime").exists()
        )

    def test_modified_agent_rejected(self):
        with patch.object(
            t, "verify_mac_agent",
            side_effect=ValueError("Agent mismatch")
        ):
            with self.assertRaises(ValueError):
                t.export_mac_boot_task()

    def test_root_identity_rejected(self):
        with patch.object(
            t, "mac_boot_identity",
            return_value=("root", 0, "/var/root")
        ):
            with self.assertRaises(ValueError):
                t.export_mac_boot_task()

    def test_non_macos_platform_rejected(self):
        with patch.object(t, "SYSTEM", "Linux"):
            with self.assertRaises(ValueError):
                t.export_mac_boot_task()

    def test_repeated_export(self):
        first = t.export_mac_boot_task()
        second = t.export_mac_boot_task()

        self.assertEqual(
            first["path"], second["path"]
        )

        files = list(
            Path(second["path"]).parent.iterdir()
        )

        self.assertEqual(len(files), 1)


if __name__ == "__main__":
    unittest.main()
