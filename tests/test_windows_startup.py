"""Offline Windows task definition and ownership tests."""

import sys
import unittest

from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import windows_startup as w


class WindowsStartupTests(unittest.TestCase):

    def setUp(self):
        self.root = r"C:\Users\Test User\Chizzify"
        self.exe = self.root + r"\venv\Scripts\pythonw.exe"
        self.scheduler = self.root + r"\src\scheduler.py"
        self.sid = "S-1-5-21-100-200-300-1001"

    def definition(self, boot=False):
        return w.task_xml(
            self.exe,
            self.scheduler,
            self.root,
            self.sid,
            before_login=boot
        )

    def verify(self, xml):
        return w.verify_task(
            xml,
            self.exe,
            self.scheduler,
            self.root,
            self.sid
        )

    def test_login_startup(self):
        result = self.verify(self.definition())
        self.assertTrue(result["startup_enabled"])
        self.assertFalse(result["before_login"])
        self.assertEqual(result["startup_mode"], "login")

    def test_boot_startup(self):
        result = self.verify(self.definition(True))
        self.assertTrue(result["startup_enabled"])
        self.assertTrue(result["before_login"])
        self.assertEqual(result["startup_mode"], "boot")

    def test_disabled_task(self):
        xml = self.definition().replace(
            "<Enabled>true</Enabled>",
            "<Enabled>false</Enabled>"
        )
        result = self.verify(xml)
        self.assertFalse(result["startup_enabled"])
        self.assertEqual(result["startup_mode"], "disabled")

    def test_wrong_executable(self):
        xml = self.definition().replace(
            "pythonw.exe", "foreign.exe"
        )
        with self.assertRaises(ValueError):
            self.verify(xml)

    def test_wrong_arguments(self):
        xml = self.definition().replace(
            " tick</Arguments>",
            " run</Arguments>"
        )
        with self.assertRaises(ValueError):
            self.verify(xml)

    def test_wrong_working_directory(self):
        xml = self.definition().replace(
            "<WorkingDirectory>" + self.root,
            r"<WorkingDirectory>C:\Foreign"
        )
        with self.assertRaises(ValueError):
            self.verify(xml)

    def test_wrong_user(self):
        xml = self.definition().replace(
            self.sid,
            "S-1-5-21-100-200-300-1002"
        )
        with self.assertRaises(ValueError):
            self.verify(xml)

    def test_elevated_privileges_rejected(self):
        xml = self.definition().replace(
            "LeastPrivilege", "HighestAvailable"
        )
        with self.assertRaises(ValueError):
            self.verify(xml)

    def test_wrong_interval(self):
        xml = self.definition().replace("PT5M", "PT1M")
        with self.assertRaises(ValueError):
            self.verify(xml)

    def test_extra_action_rejected(self):
        xml = self.definition().replace(
            "</Actions>",
            "<Exec><Command>foreign.exe</Command>"
            "</Exec></Actions>"
        )
        with self.assertRaises(ValueError):
            self.verify(xml)

    def test_wrong_authentication(self):
        xml = self.definition(True).replace(
            ">Password<", ">S4U<"
        )
        with self.assertRaises(ValueError):
            self.verify(xml)

    def test_system_account_rejected(self):
        with self.assertRaises(ValueError):
            w.task_xml(
                self.exe,
                self.scheduler,
                self.root,
                "S-1-5-18"
            )

    def test_invalid_sid(self):
        with self.assertRaises(ValueError):
            w.task_xml(
                self.exe,
                self.scheduler,
                self.root,
                "invalid-user"
            )

    def test_invalid_xml(self):
        with self.assertRaises(ValueError):
            self.verify("<invalid")

    def test_case_insensitive_windows_paths(self):
        xml = self.definition().replace(
            self.exe, self.exe.upper()
        )
        self.assertTrue(
            self.verify(xml)["startup_enabled"]
        )

    def test_overlap_policy(self):
        xml = self.definition().replace(
            "IgnoreNew", "Parallel"
        )
        with self.assertRaises(ValueError):
            self.verify(xml)


if __name__ == "__main__":
    unittest.main()
