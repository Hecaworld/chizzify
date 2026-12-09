"""Validate generated Linux units with the real systemd parser."""

import shutil
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "src")
)

import install_tick as t


@unittest.skipUnless(
    sys.platform.startswith("linux")
    and shutil.which("systemd-analyze"),
    "Native systemd validator unavailable"
)
class NativeSystemdTests(unittest.TestCase):

    def validate_units(self, root, legacy=False):
        scheduler = root / "scheduler.py"
        scheduler.write_text("pass\n", encoding="utf-8")

        name = "chizzify-native-validation"

        with patch.object(t, "ROOT", str(root)), \
             patch.object(t, "SCHEDULER", str(scheduler)):

            service, timer = t.linux_units(
                sys.executable, name
            )

            if legacy:
                service = service.replace(
                    "WorkingDirectory=" +
                    t.unit_working_directory(t.ROOT),
                    "WorkingDirectory=" +
                    t.unit_quote(t.ROOT),
                    1
                )

        service_path = root / (name + ".service")
        timer_path = root / (name + ".timer")

        service_path.write_text(
            service, encoding="utf-8"
        )
        timer_path.write_text(
            timer, encoding="utf-8"
        )

        return subprocess.run(
            [
                "systemd-analyze",
                "verify",
                str(service_path),
                str(timer_path)
            ],
            capture_output=True,
            text=True,
            timeout=60
        )

    def test_normal_installation_path(self):
        with tempfile.TemporaryDirectory(
            prefix="chizzify-native-"
        ) as directory:

            result = self.validate_units(
                Path(directory)
            )

            self.assertEqual(
                result.returncode, 0,
                result.stdout + result.stderr
            )

    def test_spaces_and_percentage_signs(self):
        with tempfile.TemporaryDirectory(
            prefix="Chizzify 100% validation "
        ) as directory:

            result = self.validate_units(
                Path(directory)
            )

            self.assertEqual(
                result.returncode, 0,
                result.stdout + result.stderr
            )

    def test_original_defect_is_detected(self):
        with tempfile.TemporaryDirectory(
            prefix="chizzify-legacy-"
        ) as directory:

            result = self.validate_units(
                Path(directory),
                legacy=True
            )

            self.assertNotEqual(
                result.returncode, 0,
                "Defective legacy configuration was accepted."
            )

            self.assertIn(
                "WorkingDirectory",
                result.stdout + result.stderr
            )


if __name__ == "__main__":
    unittest.main()
