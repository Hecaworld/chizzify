"""Safe adoption of existing folder-owned timers."""

import sys
import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import install_tick as t


class LegacyMigrationTests(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)

        self.root = Path(folder.name)
        self.registry = self.root / "registry.json"
        self.registry.write_text(
            json.dumps({"root": str(self.root)})
        )
        self.registry.chmod(0o600)

        self.data = {
            "suffix": "1.5",
            "os": "Linux",
            "installed": None
        }

        patches = {
            "SYSTEM": "Linux",
            "ROOT": str(self.root)
        }

        for name, value in patches.items():
            p = patch.object(t, name, value)
            p.start()
            self.addCleanup(p.stop)

        p = patch.object(
            t.startup_state,
            "MARKER",
            self.root / ".scheduler-paused"
        )
        p.start()
        self.addCleanup(p.stop)

        mocks = {
            "config": {"return_value": self.data},
            "registry_path": {
                "return_value": str(self.registry)
            },
            "verify_native_timer": {
                "return_value": True
            },
            "write_config": {},
            "status": {
                "return_value": {"owned": True}
            },
            "command": {}
        }

        for name, kwargs in mocks.items():
            p = patch.object(t, name, **kwargs)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)

    def test_verified_legacy_adoption(self):
        result = t.adopt_legacy()

        self.assertTrue(result["owned"])
        self.verify_native_timer.assert_called_once_with(
            "Linux", "chizzify-tick_1.5"
        )
        self.write_config.assert_called_once()
        self.command.assert_not_called()

        self.assertEqual(
            self.data["installed"]["root"],
            str(self.root)
        )

    def test_other_folder_refused(self):
        self.registry.write_text(
            json.dumps({"root": "another-folder"})
        )

        with self.assertRaises(ValueError):
            t.adopt_legacy()

        self.write_config.assert_not_called()
        self.command.assert_not_called()

    def test_missing_registry_refused(self):
        self.registry.unlink()

        with self.assertRaises(ValueError):
            t.adopt_legacy()

        self.write_config.assert_not_called()

    def test_modified_native_timer_refused(self):
        self.verify_native_timer.side_effect = ValueError(
            "Native configuration mismatch"
        )

        with self.assertRaises(ValueError):
            t.adopt_legacy()

        self.write_config.assert_not_called()

    def test_conflicting_metadata_refused(self):
        self.data["installed"] = {
            "root": "another-folder"
        }

        with self.assertRaises(ValueError):
            t.adopt_legacy()

        self.write_config.assert_not_called()

    def test_preserves_suspension(self):
        t.startup_state.pause()

        t.adopt_legacy()

        self.assertTrue(t.startup_state.is_paused())

    def test_preserves_unpaused_state(self):
        self.assertFalse(t.startup_state.is_paused())

        t.adopt_legacy()

        self.assertFalse(t.startup_state.is_paused())

    @unittest.skipUnless(
        sys.platform != "win32",
        "POSIX permission check"
    )
    def test_unsafe_registry_permissions_refused(self):
        self.registry.chmod(0o666)

        with self.assertRaisesRegex(
            ValueError, "Unsafe ownership registry permissions"
        ):
            t.adopt_legacy()

        self.write_config.assert_not_called()
        self.command.assert_not_called()

    def test_repeated_adoption(self):
        t.adopt_legacy()
        t.adopt_legacy()

        self.write_config.assert_called_once()
        self.command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
