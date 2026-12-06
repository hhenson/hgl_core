#!/usr/bin/env python3
"""Tests for scripts/check_rule_heads.py (hgl_spec#325).

The check passes on the repository's own documents and fails on each rule-head
form WRITE-3 rejects: a title inside the bold span, with a period or an em
dash; a bold ID with no period; and a canonical span that does not open a list
item. Non-rule bold text and fenced code blocks do not fail.
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "check_rule_heads.py"


def check(*paths):
    """Run the checker on `paths`; return (exit code, output)."""
    result = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *map(str, paths)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.returncode, result.stdout + result.stderr


class CheckRuleHeadsTest(unittest.TestCase):
    def check_text(self, text):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "doc.md"
            path.write_text(text, encoding="utf-8")
            return check(path)

    def test_the_one_form_passes(self):
        code, output = self.check_text("- **ONE-1.** A rule in the one form.\n")
        self.assertEqual(code, 0, output)

    def test_title_form_fails(self):
        code, output = self.check_text("- **ONE-1. A title.** A rule.\n")
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_dash_form_fails(self):
        code, output = self.check_text("- **ONE-1 — A title.** A rule.\n")
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_bare_bold_id_fails(self):
        code, output = self.check_text("- **ONE-1** A rule.\n")
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_span_outside_a_list_item_fails(self):
        code, output = self.check_text("**ONE-1.** A rule in a paragraph.\n")
        self.assertEqual(code, 1, output)
        self.assertIn("list item", output)

    def test_another_bullet_fails(self):
        code, output = self.check_text("* **ONE-1.** A rule.\n")
        self.assertEqual(code, 1, output)

    def test_non_rule_bold_text_passes(self):
        code, output = self.check_text("- **Proposed:** the `**kwargs` pack.\n")
        self.assertEqual(code, 0, output)

    def test_fenced_code_is_skipped(self):
        code, output = self.check_text(
            "```\n- **ONE-1. A title.** A rule in a fence.\n```\n"
        )
        self.assertEqual(code, 0, output)

    def test_missing_path_is_an_error(self):
        code, _ = check(REPO_ROOT / "no-such-path")
        self.assertEqual(code, 2)

    def test_repository_documents_pass(self):
        code, output = check(REPO_ROOT / "spec")
        self.assertEqual(code, 0, output)


if __name__ == "__main__":
    unittest.main()
