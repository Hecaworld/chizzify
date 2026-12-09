"""Offline Windows boot configuration export tests."""

import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import install_tick as t
import windows_startup as w


class WindowsBootStartupTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.folder = Path(temp.name)
        self.sid = "S-1-5-21-100-200-300-1001"

        self.exe = (
            r"C:\Chizzify\venv\Scripts\pythonw.exe"
        )

        self.scheduler = (
            r"C:\Chizzify\src\scheduler.py"
        )

        self.definition = w.task_xml(
            self.exe,
            self.scheduler,
            r"C:\Chizzify",
            self.sid,
            before_login=True
        )

        patches = [
            patch.object(t, "SYSTEM", "Windows"),
            patch.object(t, "ROOT", str(self.folder)),
            patch.object(
                t.startup_state,
                "MARKER",
                self.folder / ".scheduler-paused"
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
            ),
            patch.object(
                t, "verify_windows_task",
                return_value={
                    "startup_enabled": True,
                    "startup_mode": "login"
                }
            ),
            patch.object(
                t, "windows_user_sid",
                return_value=self.sid
            ),
            patch.object(
                t, "windows_python",
                return_value=self.exe
            ),
            patch.object(
                w, "task_xml",
                return_value=self.definition
            )
        ]

        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def test_export_creates_definition(self):
        result = t.export_windows_boot_task()

        destination = Path(result["path"])

        self.assertTrue(destination.is_file())

        xml = destination.read_text(
            encoding="utf-16"
        )

        self.assertIn("<BootTrigger>", xml)
        self.assertIn(
            "<LogonType>Password</LogonType>", xml
        )
        self.assertIn(
            "<RunLevel>LeastPrivilege</RunLevel>", xml
        )

    def test_export_requires_authorization(self):
        result = t.export_windows_boot_task()

        self.assertEqual(
            result["startup_mode"],
            "authorization_required"
        )

    def test_export_does_not_change_native_task(self):
        with patch.object(t, "command") as command:
            t.export_windows_boot_task()

        command.assert_not_called()

    def test_export_preserves_scheduling(self):
        t.startup_state.pause()

        t.export_windows_boot_task()

        self.assertTrue(t.startup_state.is_paused())

    def test_foreign_installation_rejected(self):
        with patch.object(
            t, "timer_ownership",
            return_value="other_installation"
        ):
            with self.assertRaises(ValueError):
                t.export_windows_boot_task()

        self.assertFalse(
            (self.folder / "runtime").exists()
        )

    def test_modified_task_rejected(self):
        with patch.object(
            t, "verify_windows_task",
            side_effect=ValueError("Task mismatch")
        ):
            with self.assertRaises(ValueError):
                t.export_windows_boot_task()

    def test_non_windows_platform_rejected(self):
        with patch.object(t, "SYSTEM", "Linux"):
            with self.assertRaises(ValueError):
                t.export_windows_boot_task()

    def test_repeated_export(self):
        first = t.export_windows_boot_task()
        second = t.export_windows_boot_task()

        self.assertEqual(
            first["path"], second["path"]
        )

        files = list(
            Path(second["path"]).parent.iterdir()
        )

        self.assertEqual(len(files), 1)


if __name__ == "__main__":
    unittest.main()
