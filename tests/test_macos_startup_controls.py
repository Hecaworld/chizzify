"""Offline regression tests for macOS startup controls."""

import sys
import plistlib
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch, call

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import install_tick as t


class MacStartupControlTests(unittest.TestCase):

    def setUp(self):
        self.name = "com.chizzify.tick_test"
        self.domain = "gui/501"
        self.target = self.domain + "/" + self.name

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.path = Path(self.temp.name) / (
            self.name + ".plist"
        )

        self.data = {
            "suffix": "test",
            "os": "Darwin",
            "installed": None
        }

        patches = [
            patch.object(
                t.startup_state,
                "MARKER",
                Path(self.temp.name) / ".scheduler-paused"
            ),
            patch.object(t, "SYSTEM", "Darwin"),
            patch.object(
                t, "config", return_value=self.data
            ),
            patch.object(
                t, "target_paths",
                return_value=[str(self.path)]
            ),
            patch.object(
                t.os, "getuid",
                return_value=501,
                create=True
            )
        ]

        for item in patches:
            item.start()
            self.addCleanup(item.stop)

        self.definition = plistlib.loads(
            t.mac_plist(
                sys.executable, self.name
            ).encode()
        )

        self.write_plist()

    def write_plist(self, **changes):
        definition = dict(self.definition)
        definition.update(changes)

        with self.path.open("wb") as f:
            plistlib.dump(definition, f)

    def enabled_status(self):
        return {
            "owned": True,
            "active": True,
            "startup_enabled": True,
            "before_login": False,
            "startup_mode": "login"
        }

    def disabled_status(self):
        return {
            "owned": True,
            "active": True,
            "startup_enabled": False,
            "before_login": False,
            "startup_mode": "disabled"
        }

    def test_verify_valid_agent(self):
        self.assertEqual(
            t.verify_mac_agent(self.name),
            str(self.path)
        )

    def test_missing_agent(self):
        self.path.unlink()

        with self.assertRaises(ValueError):
            t.verify_mac_agent(self.name)

    def test_wrong_executable(self):
        self.write_plist(
            ProgramArguments=[
                "/foreign/python",
                "/foreign/scheduler.py",
                "tick"
            ]
        )

        with self.assertRaises(ValueError):
            t.verify_mac_agent(self.name)

    def test_wrong_working_directory(self):
        self.write_plist(
            WorkingDirectory="/another/install"
        )

        with self.assertRaises(ValueError):
            t.verify_mac_agent(self.name)

    def test_unexpected_agent_settings(self):
        self.write_plist(KeepAlive=True)

        with self.assertRaises(ValueError):
            t.verify_mac_agent(self.name)

    def test_disabled_property_allowed(self):
        self.write_plist(Disabled=True)

        self.assertEqual(
            t.verify_mac_agent(self.name),
            str(self.path)
        )

    def test_enable_loaded_agent(self):
        with patch.object(
            t, "query",
            return_value={"active": True}
        ), patch.object(
            t, "status",
            return_value=self.enabled_status()
        ), patch.object(t, "command") as cmd:

            result = t.configure_mac_startup(
                True, self.name
            )

        self.assertTrue(result["startup_enabled"])

        cmd.assert_called_once_with([
            "launchctl", "enable", self.target
        ])

    def test_enable_unloaded_agent(self):
        with patch.object(
            t, "query",
            return_value={"active": False}
        ), patch.object(
            t, "status",
            return_value=self.enabled_status()
        ), patch.object(t, "command") as cmd:

            result = t.configure_mac_startup(
                True, self.name
            )

        self.assertTrue(result["startup_enabled"])

        self.assertEqual(cmd.call_args_list, [
            call([
                "launchctl", "enable", self.target
            ]),
            call([
                "launchctl", "bootstrap",
                self.domain, str(self.path)
            ])
        ])

    def test_disable_preserves_loaded_agent(self):
        with patch.object(
            t, "status",
            return_value=self.disabled_status()
        ), patch.object(t, "command") as cmd:

            result = t.configure_mac_startup(
                False, self.name
            )

        self.assertFalse(result["startup_enabled"])
        self.assertTrue(self.path.exists())

        cmd.assert_called_once_with([
            "launchctl", "disable", self.target
        ])

    def test_permission_failure(self):
        with patch.object(
            t, "command",
            side_effect=RuntimeError("Permission denied")
        ) as cmd:

            with self.assertRaises(RuntimeError):
                t.configure_mac_startup(
                    True, self.name
                )

        self.assertEqual(cmd.call_count, 1)

    def test_enable_verification_failure(self):
        state = self.enabled_status()
        state["startup_enabled"] = False

        with patch.object(
            t, "query",
            return_value={"active": True}
        ), patch.object(
            t, "status", return_value=state
        ), patch.object(t, "command"):

            with self.assertRaises(RuntimeError):
                t.configure_mac_startup(
                    True, self.name
                )

    def test_disable_verification_failure(self):
        with patch.object(
            t, "status",
            return_value=self.enabled_status()
        ), patch.object(t, "command"):

            with self.assertRaises(RuntimeError):
                t.configure_mac_startup(
                    False, self.name
                )

    def test_disable_suspends_scheduling(self):
        with patch.object(
            t, "status",
            return_value=self.disabled_status()
        ), patch.object(t, "command"):

            result = t.configure_mac_startup(
                False, self.name
            )

        self.assertTrue(t.startup_state.is_paused())
        self.assertTrue(result["scheduling_paused"])

    def test_enable_resumes_scheduling(self):
        t.startup_state.pause()

        with patch.object(
            t, "query",
            return_value={"active": True}
        ), patch.object(
            t, "status",
            return_value=self.enabled_status()
        ), patch.object(t, "command"):

            result = t.configure_mac_startup(
                True, self.name
            )

        self.assertFalse(t.startup_state.is_paused())
        self.assertFalse(result["scheduling_paused"])

    def test_failed_disable_remains_suspended(self):
        with patch.object(
            t, "command",
            side_effect=RuntimeError("Permission denied")
        ):
            with self.assertRaises(RuntimeError):
                t.configure_mac_startup(
                    False, self.name
                )

        self.assertTrue(t.startup_state.is_paused())

    def test_failed_enable_remains_suspended(self):
        t.startup_state.pause()

        with patch.object(
            t, "command",
            side_effect=RuntimeError("Permission denied")
        ):
            with self.assertRaises(RuntimeError):
                t.configure_mac_startup(
                    True, self.name
                )

        self.assertTrue(t.startup_state.is_paused())

    def test_invalid_agent_does_not_change_suspension(self):
        self.write_plist(WorkingDirectory="/foreign")

        with patch.object(t, "command") as cmd:
            with self.assertRaises(ValueError):
                t.configure_mac_startup(
                    False, self.name
                )

        cmd.assert_not_called()
        self.assertFalse(t.startup_state.is_paused())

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
                    ), patch.object(
                        t, "command"
                    ) as cmd:

                        with self.assertRaises(ValueError):
                            t.configure_boot(enabled)

                        cmd.assert_not_called()

    def test_owned_platform_dispatch(self):
        with patch.object(
            t, "timer_ownership",
            return_value="owned"
        ), patch.object(
            t, "configure_mac_startup",
            return_value=self.enabled_status()
        ) as control:

            result = t.configure_boot(True)

        self.assertTrue(result["startup_enabled"])

        control.assert_called_once_with(
            True, self.name
        )


if __name__ == "__main__":
    unittest.main()
