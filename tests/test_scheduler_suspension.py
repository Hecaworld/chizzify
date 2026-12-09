"""Cross-platform scheduler suspension regression tests."""

import sys
import tempfile
import datetime
import unittest

from pathlib import Path
from unittest.mock import patch, Mock

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import startup_state as s
import scheduler as scheduler


class StartupStateTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.marker = (
            Path(self.temp.name) / ".scheduler-paused"
        )

        marker_patch = patch.object(
            s, "MARKER", self.marker
        )

        marker_patch.start()
        self.addCleanup(marker_patch.stop)

    def test_enabled_by_default(self):
        self.assertFalse(s.is_paused())

    def test_pause(self):
        s.pause()
        self.assertTrue(s.is_paused())

    def test_resume(self):
        s.pause()
        s.resume()
        self.assertFalse(s.is_paused())

    def test_repeated_pause(self):
        s.pause()
        s.pause()
        self.assertTrue(s.is_paused())

    def test_repeated_resume(self):
        s.resume()
        s.resume()
        self.assertFalse(s.is_paused())

    def test_persistent_suspension(self):
        s.pause()
        self.assertTrue(self.marker.is_file())
        self.assertTrue(s.is_paused())

    def test_no_temporary_files(self):
        s.pause()
        s.resume()

        self.assertEqual(
            sorted(
                p.name
                for p in Path(self.temp.name).iterdir()
            ),
            [".scheduler-paused.lock"]
        )

    def test_unreadable_marker_fails_safely(self):
        with patch.object(
            Path, "lstat",
            side_effect=PermissionError("Access denied")
        ):
            self.assertTrue(s.is_paused())

    def test_admission_lock_contention(self):
        from publish_lock import attempt_lock

        with attempt_lock(self.marker):
            with self.assertRaises(RuntimeError):
                with s.admission_lock(timeout=0.1):
                    self.fail("Unexpected lock acquisition")

        with s.admission_lock(timeout=1):
            self.assertFalse(s.is_paused())

    def test_lock_released_after_exception(self):
        with self.assertRaises(ValueError):
            with s.admission_lock():
                raise ValueError("Simulated failure")

        s.pause()
        self.assertTrue(s.is_paused())

        s.resume()
        self.assertFalse(s.is_paused())

    def test_pause_write_failure(self):
        with patch.object(
            s.os, "replace",
            side_effect=PermissionError("Access denied")
        ):
            with self.assertRaises(PermissionError):
                s.pause()

        self.assertFalse(s.is_paused())

        self.assertEqual(
            sorted(
                p.name
                for p in Path(self.temp.name).iterdir()
            ),
            [".scheduler-paused.lock"]
        )


class SchedulerSuspensionTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.marker = (
            Path(self.temp.name) / ".scheduler-paused"
        )

        self.now = datetime.datetime(
            2026, 12, 9, 12, 5
        )

        self.schedule = {}

        self.state = {
            "ran": {},
            "last_tick": None
        }

        self.due = [
            (self.now, "discover", "12:00"),
            (self.now, "trends", "12:01"),
            (self.now, "series", "12:02")
        ]

        patches = {
            "marker": patch.object(
                s, "MARKER", self.marker
            ),
            "load_schedule": patch.object(
                scheduler.store,
                "load_schedule",
                return_value=self.schedule
            ),
            "load_state": patch.object(
                scheduler.store,
                "load_scheduler_state",
                return_value=self.state
            ),
            "save_state": patch.object(
                scheduler.store,
                "save_scheduler_state"
            ),
            "acquire": patch.object(
                scheduler.store,
                "acquire_run_lock",
                return_value=True
            ),
            "release": patch.object(
                scheduler.store,
                "release_run_lock"
            ),
            "due_slots": patch.object(
                scheduler,
                "due_slots",
                return_value=(self.due, [])
            )
        }

        for name, item in patches.items():
            setattr(self, name, item.start())
            self.addCleanup(item.stop)

    def test_paused_scheduler_starts_no_jobs(self):
        s.pause()
        runner = Mock()

        notes = scheduler.tick(
            now=self.now, runner=runner
        )

        runner.assert_not_called()
        self.load_schedule.assert_not_called()
        self.save_state.assert_not_called()
        self.acquire.assert_not_called()

        self.assertIn(
            "suspended", " ".join(notes).lower()
        )

    def test_enabled_scheduler_runs_all_jobs(self):
        runner = Mock(return_value=("ok", ""))

        scheduler.tick(
            now=self.now, runner=runner
        )

        self.assertEqual(runner.call_count, 3)
        self.release.assert_called_once()

        for _, job, hhmm in self.due:
            self.assertEqual(
                self.state["ran"][job][hhmm]["status"],
                "ok"
            )

    def test_pause_during_running_job(self):
        def runner(job, schedule):
            s.pause()
            return "ok", ""

        mock_runner = Mock(side_effect=runner)

        notes = scheduler.tick(
            now=self.now, runner=mock_runner
        )

        mock_runner.assert_called_once_with(
            "discover", self.schedule
        )

        self.assertEqual(
            self.state["ran"]["discover"]["12:00"]["status"],
            "ok"
        )

        self.assertNotIn("trends", self.state["ran"])
        self.assertNotIn("series", self.state["ran"])

        self.release.assert_called_once()

        self.assertIn(
            "suspended", " ".join(notes).lower()
        )

    def test_pause_after_lock_acquired(self):
        def acquire(owner):
            s.pause()
            return True

        self.acquire.side_effect = acquire
        runner = Mock()

        scheduler.tick(
            now=self.now, runner=runner
        )

        runner.assert_not_called()
        self.release.assert_called_once()
        self.assertEqual(self.state["ran"], {})

    def test_resume_allows_scheduled_jobs(self):
        s.pause()
        s.resume()

        runner = Mock(return_value=("ok", ""))

        scheduler.tick(
            now=self.now, runner=runner
        )

        self.assertEqual(runner.call_count, 3)

    def test_existing_run_lock_respected(self):
        self.acquire.return_value = False
        runner = Mock()

        scheduler.tick(
            now=self.now, runner=runner
        )

        runner.assert_not_called()
        self.release.assert_not_called()


if __name__ == "__main__":
    unittest.main()
