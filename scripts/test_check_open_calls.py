#!/usr/bin/env python3
"""Tests of check_open_calls.py with a fake compiler."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("check_open_calls.py")


class OpenCallsTest(unittest.TestCase):
    def run_with(self, body: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            hgl = Path(tmp) / "hgl"
            hgl.write_text("#!/bin/sh\n" + body)
            hgl.chmod(0o755)
            return subprocess.run(
                [sys.executable, "-B", str(SCRIPT), str(hgl)],
                capture_output=True,
                text=True,
            )

    def test_clean_report_passes(self):
        result = self.run_with("""echo '{"version": 1, "calls": []}'\n""")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_open_call_fails_and_is_shown(self):
        result = self.run_with("""echo '{"version": 1, "calls": ["x"]}'\n""")
        self.assertEqual(result.returncode, 1)
        self.assertIn('"x"', result.stderr)

    def test_failed_check_shows_report_and_diagnostics(self):
        result = self.run_with(
            'case "$*" in *--quiet*) echo report; exit 3 ;; esac\necho diagnostic; exit 1\n'
        )
        self.assertEqual(result.returncode, 3)
        self.assertIn("report", result.stderr)
        self.assertIn("diagnostic", result.stderr)


if __name__ == "__main__":
    unittest.main()
