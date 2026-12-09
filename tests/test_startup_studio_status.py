"""Studio must distinguish suspension from startup failure."""

import sys
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import install_tick as t
import setup_controls as c


class StudioTimerStatusTests(unittest.TestCase):

    def setUp(self):
        original = c.snapshot()

        def restore():
            with c.LOCK:
                c.STATE.clear()
                c.STATE.update(original)

        self.addCleanup(restore)

    def check(self, **changes):
        state = {
            "name": "chizzify-tick_test",
            "owned": True,
            "installed": True,
            "active": False,
            "scheduling_paused": False,
            "detail": "inactive"
        }

        state.update(changes)

        with patch.object(t, "status", return_value=state):
            c.worker("check")

        return c.snapshot()

    def test_suspended_timer_is_not_a_failure(self):
        result = self.check(scheduling_paused=True)

        self.assertTrue(result["ok"])
        self.assertIn("suspended", result["output"])

    def test_unexpected_inactive_timer_is_failure(self):
        result = self.check()

        self.assertFalse(result["ok"])

    def test_active_timer_is_success(self):
        result = self.check(active=True)

        self.assertTrue(result["ok"])

    def test_foreign_timer_is_not_reported_as_suspended_success(self):
        result = self.check(
            owned=False,
            scheduling_paused=True
        )

        self.assertFalse(result["ok"])

    def test_uninstalled_timer_is_not_reported_as_success(self):
        result = self.check(
            installed=False,
            scheduling_paused=True
        )

        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()
