"""Cross-platform startup operation serialization."""

import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import install_tick as t
from publish_lock import attempt_lock


class StartupSerializationTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.marker = (
            Path(temp.name) / ".scheduler-paused"
        )

        self.control = (
            Path(temp.name) / ".startup-control"
        )

        item = patch.object(
            t.startup_state,
            "MARKER",
            self.marker
        )

        item.start()
        self.addCleanup(item.stop)

    def test_successful_action(self):
        @t.serialized_startup_action
        def action():
            return "success"

        self.assertEqual(action(), "success")

    def test_concurrent_action_rejected(self):
        @t.serialized_startup_action
        def action():
            self.fail("Concurrent action was admitted")

        with attempt_lock(self.control):
            with self.assertRaises(RuntimeError):
                action()

    def test_exception_releases_lock(self):
        @t.serialized_startup_action
        def action():
            raise ValueError("Simulated failure")

        with self.assertRaises(ValueError):
            action()

        with attempt_lock(self.control):
            pass

    def test_arguments_and_return_value(self):
        @t.serialized_startup_action
        def action(value, multiplier=1):
            return value * multiplier

        self.assertEqual(
            action(5, multiplier=3),
            15
        )

    def test_install_blocked_during_control(self):
        with attempt_lock(self.control):
            with patch.object(t, "config") as config:
                with self.assertRaises(RuntimeError):
                    t.install()

                config.assert_not_called()

    def test_remove_blocked_during_control(self):
        with attempt_lock(self.control):
            with patch.object(t, "config") as config:
                with self.assertRaises(RuntimeError):
                    t.remove()

                config.assert_not_called()

    def test_enable_blocked_during_control(self):
        with attempt_lock(self.control):
            with patch.object(t, "config") as config:
                with self.assertRaises(RuntimeError):
                    t.configure_boot(True)

                config.assert_not_called()

    def test_disable_blocked_during_control(self):
        with attempt_lock(self.control):
            with patch.object(t, "config") as config:
                with self.assertRaises(RuntimeError):
                    t.configure_boot(False)

                config.assert_not_called()


if __name__ == "__main__":
    unittest.main()
