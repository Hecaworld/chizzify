"""Safe migration of defective Linux timer configurations."""

import os
import sys
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import install_tick as t


@unittest.skipUnless(
    sys.platform.startswith("linux"),
    "Linux systemd migration tests"
)
class LinuxTimerRepairTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory(
            prefix="chizzify 100% repair "
        )
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)
        self.name = "chizzify-tick_repair-test"

        self.service = self.root / (self.name + ".service")
        self.timer = self.root / (self.name + ".timer")

        patches = [
            patch.object(t, "SYSTEM", "Linux"),
            patch.object(t, "ROOT", str(self.root)),
            patch.object(
                t, "SCHEDULER",
                str(self.root / "scheduler.py")
            ),
            patch.object(
                t, "target_paths",
                return_value=[
                    str(self.service),
                    str(self.timer)
                ]
            ),
            patch.object(
                t, "config",
                return_value={
                    "suffix": "repair-test",
                    "os": "Linux"
                }
            ),
            patch.object(
                t.startup_state,
                "MARKER",
                self.root / ".scheduler-paused"
            )
        ]

        for item in patches:
            item.start()
            self.addCleanup(item.stop)

        self.expected, timer_content = t.linux_units(
            sys.executable, self.name
        )

        self.legacy = self.expected.replace(
            "WorkingDirectory=" +
            t.unit_working_directory(t.ROOT),
            "WorkingDirectory=" +
            t.unit_quote(t.ROOT),
            1
        )

        self.service.write_text(
            self.legacy, encoding="utf-8"
        )
        self.timer.write_text(
            timer_content, encoding="utf-8"
        )

        self.service.chmod(0o600)
        self.timer.chmod(0o600)

        self.commands = []
        self.overrides = ""

        def native_command(args, **kwargs):
            self.commands.append(args)

            if "--property=FragmentPath" in args:
                path = (
                    self.service
                    if self.service.name in args
                    else self.timer
                )
                return SimpleNamespace(
                    stdout=str(path) + "\n",
                    returncode=0
                )

            if "--property=DropInPaths" in args:
                return SimpleNamespace(
                    stdout=self.overrides,
                    returncode=0
                )

            return SimpleNamespace(
                stdout="", returncode=0
            )

        command_patch = patch.object(
            t, "command",
            side_effect=native_command
        )
        command_patch.start()
        self.addCleanup(command_patch.stop)

        ownership = patch.object(
            t, "timer_ownership",
            return_value="owned"
        )
        self.ownership = ownership.start()
        self.addCleanup(ownership.stop)

    def test_exact_legacy_configuration_is_repaired(self):
        self.assertTrue(
            t.repair_linux_timer(self.name)
        )

        self.assertEqual(
            self.service.read_text(),
            self.expected
        )

        self.assertTrue(
            t.verify_linux_timer(self.name)
        )

        self.assertTrue(
            t.startup_state.is_paused()
        )

        self.assertIn(
            ["systemctl", "--user", "daemon-reload"],
            self.commands
        )

    def test_correct_configuration_is_not_rewritten(self):
        self.service.write_text(self.expected)

        self.assertFalse(
            t.repair_linux_timer(self.name)
        )

        self.assertNotIn(
            ["systemctl", "--user", "daemon-reload"],
            self.commands
        )

    def test_foreign_timer_is_not_modified(self):
        self.ownership.return_value = "other_installation"

        with self.assertRaises(ValueError):
            t.repair_linux_timer(self.name)

        self.assertEqual(
            self.service.read_text(), self.legacy
        )

        self.assertEqual(self.commands, [])

    def test_modified_service_is_rejected(self):
        changed = self.legacy + "\nRestart=always\n"
        self.service.write_text(changed)

        with self.assertRaises(ValueError):
            t.repair_linux_timer(self.name)

        self.assertEqual(
            self.service.read_text(), changed
        )

    def test_modified_timer_is_rejected(self):
        self.timer.write_text(
            self.timer.read_text().replace(
                "OnUnitActiveSec=5min",
                "OnUnitActiveSec=1min"
            )
        )

        with self.assertRaises(ValueError):
            t.repair_linux_timer(self.name)

        self.assertEqual(
            self.service.read_text(), self.legacy
        )

    def test_systemd_override_is_rejected(self):
        self.overrides = "/tmp/unexpected.conf"

        with self.assertRaises(ValueError):
            t.repair_linux_timer(self.name)

        self.assertEqual(
            self.service.read_text(), self.legacy
        )

    def test_symbolic_link_is_rejected(self):
        destination = self.root / "other.service"

        self.service.rename(destination)
        self.service.symlink_to(destination)

        with self.assertRaises(ValueError):
            t.repair_linux_timer(self.name)

        self.assertTrue(self.service.is_symlink())

    def test_insecure_permissions_are_rejected(self):
        self.service.chmod(0o666)

        with self.assertRaises(ValueError):
            t.repair_linux_timer(self.name)

        self.assertEqual(
            self.service.read_text(), self.legacy
        )

    def test_repair_does_not_resume_publishing(self):
        t.repair_linux_timer(self.name)

        self.assertTrue(
            t.startup_state.is_paused()
        )


if __name__ == "__main__":
    unittest.main()
