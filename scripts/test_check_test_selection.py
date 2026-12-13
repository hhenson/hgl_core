#!/usr/bin/env python3
"""Tests for scripts/check_test_selection.py (TST-15; hgl_core#569).

A fake `hgl` executable stands in for `hgl test`: it reads its scripted
responses from a JSON file beside it, verifying that conforming selection and
reporting output passes and that wrong outcomes, kinds, files, owner-start
lines, exit codes, extra cases, or missing empty-selection notices fail.
"""

import contextlib
import io
import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))
import check_test_selection

FAKE_HGL = f"""#!{sys.executable}
import json, sys
from pathlib import Path

cfg = json.loads((Path(__file__).parent / "responses.json").read_text(encoding="utf-8"))
args = sys.argv[1:]
idx = args.index("--test-path")
test_path = args[idx + 1]
if test_path.endswith("rejection_owners.hgl"):
    entry = cfg["passing"]
elif test_path.endswith("failing_control.hgl"):
    entry = cfg["failing"]
elif test_path.endswith("documentation_comments.hgl"):
    entry = cfg["empty"]
else:
    sys.stderr.write(f"unexpected test_path: {{test_path}}\\n")
    sys.exit(99)

stdout = entry["stdout"].replace("{{CONTROL_FILE}}", test_path)
sys.stdout.write(stdout)
sys.stderr.write(entry.get("stderr", ""))
sys.exit(entry["returncode"])
"""


class TestCheckTestSelection(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.fake_hgl = self.root / "hgl"
        self.fake_hgl.write_text(FAKE_HGL, encoding="utf-8")
        self.fake_hgl.chmod(self.fake_hgl.stat().st_mode | stat.S_IXUSR)
        self.owner_line = check_test_selection.find_declaration_line(
            REPO_ROOT / check_test_selection.REJECTION_OWNERS,
            check_test_selection.OWNER_DECLARATION,
        )
        self.control_line = (
            check_test_selection.FAILING_CONTROL_SOURCE.splitlines().index(
                "const fn flag_from_owner_count() -> bool => owner_count()"
            )
            + 1
        )

    def tearDown(self):
        self.directory.cleanup()

    def conforming_responses(self):
        rel = check_test_selection.REJECTION_OWNERS.as_posix()
        decl = check_test_selection.OWNER_DECLARATION
        return {
            "passing": {
                "returncode": 0,
                "stdout": (
                    f"passed   rejection   {rel}:{self.owner_line} {decl}\n"
                    "passed   rejection   conformance.language.rejected::calling_a_rejected_function\n"
                    "passed   rejection   conformance.language.rejected::two_strings_for_two_integers\n"
                    "rejection cases: 3 passed, 0 failed\n"
                    "executable cases: none selected\n"
                ),
            },
            "failing": {
                "returncode": 1,
                "stdout": (
                    f"FAILED   rejection   {{CONTROL_FILE}}:{self.control_line} {decl}\n"
                    "rejection cases: 0 passed, 1 failed\n"
                    "executable cases: none selected\n"
                ),
            },
            "empty": {
                "returncode": 0,
                "stdout": (
                    "no case was selected: this run shows nothing\n"
                    "rejection cases: 0 passed, 0 failed\n"
                    "executable cases: 0 passed, 0 failed, 0 not run\n"
                ),
            },
        }

    def run_script(self, responses):
        (self.root / "responses.json").write_text(
            json.dumps(responses), encoding="utf-8"
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            status = check_test_selection.main(
                ["--hgl", str(self.fake_hgl), "--repo-root", str(REPO_ROOT)]
            )
        return status, out.getvalue()

    def test_conforming_output_passes(self):
        status, out = self.run_script(self.conforming_responses())
        self.assertEqual(status, 0, out)
        self.assertIn("test selection checks: 3 passed, 0 failed", out)

    def test_wrong_owner_start_line_fails(self):
        responses = self.conforming_responses()
        responses["passing"]["stdout"] = responses["passing"]["stdout"].replace(
            f":{self.owner_line} ", f":{self.owner_line + 1} "
        )
        status, out = self.run_script(responses)
        self.assertEqual(status, 1, out)
        self.assertIn("FAILED   passing_rejection_only_selection", out)

    def test_wrong_kind_fails(self):
        responses = self.conforming_responses()
        responses["passing"]["stdout"] = responses["passing"]["stdout"].replace(
            "passed   rejection   tests/", "passed   executable  tests/"
        )
        status, out = self.run_script(responses)
        self.assertEqual(status, 1, out)
        self.assertIn("FAILED   passing_rejection_only_selection", out)

    def test_wrong_file_path_fails(self):
        responses = self.conforming_responses()
        responses["passing"]["stdout"] = responses["passing"]["stdout"].replace(
            "rejection_owners.hgl", "other_owners.hgl"
        )
        status, out = self.run_script(responses)
        self.assertEqual(status, 1, out)
        self.assertIn("FAILED   passing_rejection_only_selection", out)

    def test_failing_control_exiting_zero_fails(self):
        responses = self.conforming_responses()
        responses["failing"]["returncode"] = 0
        status, out = self.run_script(responses)
        self.assertEqual(status, 1, out)
        self.assertIn("FAILED   failing_rejection_only_control", out)

    def test_failing_control_reporting_passed_fails(self):
        responses = self.conforming_responses()
        responses["failing"]["stdout"] = responses["failing"]["stdout"].replace(
            "FAILED   rejection", "passed   rejection"
        )
        status, out = self.run_script(responses)
        self.assertEqual(status, 1, out)
        self.assertIn("FAILED   failing_rejection_only_control", out)

    def test_empty_selection_missing_notice_fails(self):
        responses = self.conforming_responses()
        responses["empty"]["stdout"] = (
            "rejection cases: 0 passed, 0 failed\n"
            "executable cases: 0 passed, 0 failed, 0 not run\n"
        )
        status, out = self.run_script(responses)
        self.assertEqual(status, 1, out)
        self.assertIn("FAILED   empty_rejection_only_selection", out)

    def test_empty_selection_with_selected_case_fails(self):
        responses = self.conforming_responses()
        responses["empty"]["stdout"] = (
            "passed   executable  conformance.language.accepted::extra\n"
            + responses["empty"]["stdout"]
        )
        status, out = self.run_script(responses)
        self.assertEqual(status, 1, out)
        self.assertIn("FAILED   empty_rejection_only_selection", out)

    def test_repository_fixture_exists_and_has_owner(self):
        self.assertGreater(self.owner_line, 1)


if __name__ == "__main__":
    unittest.main()
