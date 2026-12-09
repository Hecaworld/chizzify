"""Offline regression tests for macOS startup detection."""

import sys
import plistlib
import tempfile
import subprocess
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import install_tick as t


class MacStartupTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.name = "com.chizzify.tick_test"
        self.path = Path(self.temp.name) / (
            self.name + ".plist"
        )

        self.definition = {
            "Label": self.name,
            "ProgramArguments": [
                "/test/venv/bin/python",
                "/test/src/scheduler.py",
                "tick"
            ],
            "WorkingDirectory": "/test",
            "RunAtLoad": True,
            "StartInterval": 300
        }

        self.paths = patch.object(
            t, "target_paths",
            return_value=[str(self.path)]
        )

        self.uid = patch.object(
            t.os, "getuid",
            return_value=501,
            create=True
        )

        self.paths.start()
        self.uid.start()

        self.addCleanup(self.paths.stop)
        self.addCleanup(self.uid.stop)

    def write_plist(self, **changes):
        data = dict(self.definition)
        data.update(changes)

        with self.path.open("wb") as f:
            plistlib.dump(data, f)

    def response(self, output="", code=0):
        return subprocess.CompletedProcess(
            args=["launchctl"],
            returncode=code,
            stdout=output,
            stderr=""
        )

    def inspect(self, output="", code=0):
        with patch.object(
            t, "command",
            return_value=self.response(output, code)
        ):
            return t.mac_startup_status(self.name)

    def test_missing_launch_agent(self):
        with patch.object(t, "command") as cmd:
            result = t.mac_startup_status(self.name)

        self.assertFalse(result["startup_enabled"])
        self.assertEqual(
            result["startup_mode"], "not_installed"
        )
        cmd.assert_not_called()

    def test_login_startup_enabled(self):
        self.write_plist()
        result = self.inspect()

        self.assertTrue(result["startup_enabled"])
        self.assertFalse(result["before_login"])
        self.assertEqual(result["startup_mode"], "login")

    def test_explicitly_enabled(self):
        self.write_plist()

        result = self.inspect(
            f'"{self.name}" => false'
        )

        self.assertTrue(result["startup_enabled"])

    def test_disabled_by_launchctl(self):
        self.write_plist()

        for value in ("true", "disabled"):
            with self.subTest(value=value):
                result = self.inspect(
                    f'"{self.name}" => {value}'
                )

                self.assertFalse(
                    result["startup_enabled"]
                )
                self.assertEqual(
                    result["startup_mode"], "disabled"
                )

    def test_disabled_in_plist(self):
        self.write_plist(Disabled=True)
        result = self.inspect()

        self.assertFalse(result["startup_enabled"])

    def test_enabled_override(self):
        self.write_plist(Disabled=True)

        result = self.inspect(
            f'"{self.name}" => enabled'
        )

        self.assertTrue(result["startup_enabled"])

    def test_wrong_label(self):
        self.write_plist(Label="another.application")
        result = self.inspect()

        self.assertIsNone(result["startup_enabled"])

    def test_invalid_plist(self):
        self.path.write_text("Invalid plist")
        result = self.inspect()

        self.assertIsNone(result["startup_enabled"])

    def test_missing_run_at_load(self):
        self.write_plist(RunAtLoad=False)
        result = self.inspect()

        self.assertIsNone(result["startup_enabled"])

    def test_wrong_interval(self):
        self.write_plist(StartInterval=60)
        result = self.inspect()

        self.assertIsNone(result["startup_enabled"])

    def test_permission_failure(self):
        self.write_plist()
        result = self.inspect(code=1)

        self.assertIsNone(result["startup_enabled"])

    def test_unrelated_disabled_agent(self):
        self.write_plist()

        result = self.inspect(
            '"another.application" => true'
        )

        self.assertTrue(result["startup_enabled"])

    def test_command_timeout(self):
        self.write_plist()

        with patch.object(
            t, "command",
            side_effect=subprocess.TimeoutExpired(
                "launchctl", 30
            )
        ):
            result = t.mac_startup_status(self.name)

        self.assertIsNone(result["startup_enabled"])

    def test_platform_dispatch(self):
        self.write_plist()

        with patch.object(
            t, "command",
            return_value=self.response()
        ):
            result = t.startup_status(
                "Darwin", self.name
            )

        self.assertTrue(result["startup_enabled"])
        self.assertEqual(result["startup_mode"], "login")


if __name__ == "__main__":
    unittest.main()
