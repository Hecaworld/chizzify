"""Cross-platform dashboard action routing tests."""

import sys
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import setup_controls as c


class CrossPlatformDashboardTests(unittest.TestCase):

    def setUp(self):
        previous = dict(c.STATE)

        def restore():
            with c.LOCK:
                c.STATE.clear()
                c.STATE.update(previous)

        self.addCleanup(restore)

        with c.LOCK:
            c.STATE.update(
                state="idle",
                action="",
                output="",
                ok=None
            )

    def test_all_platforms_accept_startup_controls(self):
        for system in ("Linux", "Darwin", "Windows"):
            for action in ("enable-boot", "disable-boot"):
                with self.subTest(
                    system=system,
                    action=action
                ):
                    with c.LOCK:
                        c.STATE["state"] = "idle"

                    with patch.object(
                        c.install_tick, "SYSTEM", system
                    ), patch.object(
                        c.threading, "Thread"
                    ) as thread:

                        result = c.start(action, system)

                    self.assertEqual(
                        result["state"], "running"
                    )

                    thread.return_value.start.assert_called_once()

    def test_windows_export_worker(self):
        with patch.object(
            c.install_tick,
            "export_windows_boot_task",
            return_value={
                "message": "Authorization required",
                "path": "boot.xml"
            }
        ) as exporter:

            c.worker("export-windows-boot")

        exporter.assert_called_once()
        self.assertTrue(c.STATE["ok"])
        self.assertIn("boot.xml", c.STATE["output"])

    def test_macos_export_worker(self):
        with patch.object(
            c.install_tick,
            "export_mac_boot_task",
            return_value={
                "message": "Authorization required",
                "path": "boot.plist"
            }
        ) as exporter:

            c.worker("export-macos-boot")

        exporter.assert_called_once()
        self.assertTrue(c.STATE["ok"])
        self.assertIn("boot.plist", c.STATE["output"])

    def test_export_failure_reported(self):
        with patch.object(
            c.install_tick,
            "export_mac_boot_task",
            side_effect=ValueError("Ownership mismatch")
        ):
            c.worker("export-macos-boot")

        self.assertFalse(c.STATE["ok"])
        self.assertIn(
            "Ownership mismatch",
            c.STATE["output"]
        )

    def test_wrong_platform_exports_rejected(self):
        for action in (
            "export-windows-boot",
            "export-macos-boot"
        ):
            with patch.object(
                c.install_tick, "SYSTEM", "Linux"
            ), patch.object(
                c.threading, "Thread"
            ) as thread:

                with self.assertRaises(ValueError):
                    c.start(action, "Linux")

                thread.assert_not_called()

    def test_unsupported_os_rejected(self):
        with patch.object(
            c.install_tick, "SYSTEM", "FreeBSD"
        ):
            with self.assertRaises(ValueError):
                c.start("enable-boot", "FreeBSD")

    def test_os_mismatch_rejected(self):
        with patch.object(
            c.install_tick, "SYSTEM", "Linux"
        ):
            with self.assertRaises(ValueError):
                c.start("enable-boot", "Windows")

    def test_unknown_action_rejected(self):
        with patch.object(
            c.install_tick, "SYSTEM", "Linux"
        ):
            with self.assertRaises(ValueError):
                c.start("unknown-command", "Linux")


if __name__ == "__main__":
    unittest.main()
