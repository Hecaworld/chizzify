"""Offline macOS boot scheduler definition tests."""

import plistlib
import sys
import unittest

from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import macos_startup as m


class MacBootStartupTests(unittest.TestCase):

    def setUp(self):
        self.root = "/Users/test/Chizzify"
        self.args = (
            "com.chizzify.tick_test",
            self.root + "/venv/bin/python",
            self.root + "/src/scheduler.py",
            self.root,
            "test",
            501,
            "/Users/test"
        )

    def definition(self):
        return m.daemon_definition(*self.args)

    def verify(self, definition):
        return m.verify_daemon(
            plistlib.dumps(definition),
            *self.args
        )

    def test_valid_definition(self):
        result = self.verify(self.definition())
        self.assertTrue(result["definition_verified"])

    def test_regular_user_execution(self):
        self.assertEqual(
            self.definition()["UserName"], "test"
        )

    def test_root_account_rejected(self):
        args = list(self.args)
        args[4] = "root"

        with self.assertRaises(ValueError):
            m.daemon_definition(*args)

    def test_root_uid_rejected(self):
        args = list(self.args)
        args[5] = 0

        with self.assertRaises(ValueError):
            m.daemon_definition(*args)

    def test_system_account_rejected(self):
        args = list(self.args)
        args[5] = 99

        with self.assertRaises(ValueError):
            m.daemon_definition(*args)

    def test_relative_path_rejected(self):
        args = list(self.args)
        args[1] = "venv/bin/python"

        with self.assertRaises(ValueError):
            m.daemon_definition(*args)

    def test_distinct_daemon_label(self):
        self.assertEqual(
            self.definition()["Label"],
            "com.chizzify.tick_test.boot"
        )

    def test_invalid_label_rejected(self):
        with self.assertRaises(ValueError):
            m.daemon_label("../foreign")

    def test_five_minute_interval(self):
        self.assertEqual(
            self.definition()["StartInterval"], 300
        )

    def test_run_at_load(self):
        self.assertIs(
            self.definition()["RunAtLoad"], True
        )

    def test_modified_user_rejected(self):
        definition = self.definition()
        definition["UserName"] = "root"

        with self.assertRaises(ValueError):
            self.verify(definition)

    def test_modified_executable_rejected(self):
        definition = self.definition()
        definition["ProgramArguments"][0] = "/bin/sh"

        with self.assertRaises(ValueError):
            self.verify(definition)

    def test_unexpected_property_rejected(self):
        definition = self.definition()
        definition["KeepAlive"] = True

        with self.assertRaises(ValueError):
            self.verify(definition)

    def test_modified_environment_rejected(self):
        definition = self.definition()
        definition["EnvironmentVariables"]["HOME"] = "/"

        with self.assertRaises(ValueError):
            self.verify(definition)

    def test_plist_round_trip(self):
        content = m.daemon_plist(*self.args)

        self.assertEqual(
            plistlib.loads(content),
            self.definition()
        )

    def test_invalid_plist_rejected(self):
        with self.assertRaises(ValueError):
            m.verify_daemon(
                b"invalid plist",
                *self.args
            )


if __name__ == "__main__":
    unittest.main()
