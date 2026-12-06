#!/usr/bin/env python3
"""Tests for scripts/check_rule_heads.py (hgl_spec#325).

The check passes on the repository's own documents and fails on each rule-head
form WRITE-3 rejects: a title inside the bold span, with a period or an em
dash; a bold ID with no period; a head with no text or no space before it; an
underscore strong span; strong text in triple emphasis; a strong span across a
soft wrap; a candidate rule ID the compiler's rule table would drop; and a
canonical span that does not open a list item. Non-rule strong text, intraword
underscores, inline code spans (within a block and across a soft wrap) and
fenced code blocks (at the top level or in a list item) do not fail.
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

    def test_head_with_no_text_fails(self):
        code, output = self.check_text("- **ONE-1.**\n")
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_head_with_no_space_before_text_fails(self):
        code, output = self.check_text("- **ONE-1.**Text.\n")
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_head_with_no_space_before_a_title_fails(self):
        code, output = self.check_text("- **ONE-1.**: A rule.\n")
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_underscore_bold_head_fails(self):
        code, output = self.check_text(
            "- __ONE-1. Read identities.__ Scope.\n"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_triple_emphasis_head_fails(self):
        code, output = self.check_text(
            "- ***ONE-1. Read identities.*** Scope.\n"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_intraword_underscores_are_not_bold(self):
        code, output = self.check_text("snake_case__ONE-1.__end\n")
        self.assertEqual(code, 0, output)

    def test_wrapped_bold_title_fails(self):
        code, output = self.check_text(
            "- **ONE-1. Read\n  identities.** Scope.\n"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_digit_bearing_family_candidate_fails(self):
        code, output = self.check_text("- **V2-1. A title.** A rule.\n")
        self.assertEqual(code, 1, output)
        self.assertIn("V2-1", output)

    def test_non_ascii_digit_candidate_fails(self):
        code, output = self.check_text("- **ONE-１.** A rule.\n")
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-１", output)

    def test_number_above_u32_candidate_fails(self):
        code, output = self.check_text("- **ONE-4294967296.** A rule.\n")
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-4294967296", output)

    def test_number_at_u32_max_passes(self):
        code, output = self.check_text("- **ONE-4294967295.** A rule.\n")
        self.assertEqual(code, 0, output)

    def test_leading_zero_number_passes(self):
        code, output = self.check_text("- **ONE-0000000000001.** A rule.\n")
        self.assertEqual(code, 0, output)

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

    def test_inline_code_quoting_a_head_passes(self):
        code, output = self.check_text("Write `- **ONE-1.**` as code.\n")
        self.assertEqual(code, 0, output)

    def test_inline_code_across_a_soft_wrap_passes(self):
        code, output = self.check_text(
            "Write `- **ONE-1. Read identities.**\nScope.` as code.\n"
        )
        self.assertEqual(code, 0, output)

    def test_code_span_does_not_cross_list_items(self):
        code, output = self.check_text(
            "- `opened code\n"
            "- **ONE-1. Read identities.** `closed\n"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_numbered_continuation_does_not_split_code(self):
        code, output = self.check_text(
            "Write `this example:\n"
            "2. **ONE-1. Old title.**` in prose.\n"
        )
        self.assertEqual(code, 0, output)

    def test_ordered_item_starting_at_one_interrupts_a_paragraph(self):
        code, output = self.check_text(
            "Paragraph.\n"
            "1. **ONE-1. Old title.** A rule.\n"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_indented_numbered_item_does_not_split_code(self):
        code, output = self.check_text(
            "- Write `this example:\n"
            "  2. **ONE-1. Old title.**` in prose.\n"
        )
        self.assertEqual(code, 0, output)

    def test_legacy_title_ending_in_inline_code_fails(self):
        code, output = self.check_text("- **ONE-1. Read `id`** Scope.\n")
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_inline_code_does_not_hide_a_bold_head(self):
        code, output = self.check_text(
            "With `**kwargs` in prose, **FN-2 — Title.** passes.\n"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("FN-2", output)

    def test_fenced_code_is_skipped(self):
        code, output = self.check_text(
            "```\n- **ONE-1. A title.** A rule in a fence.\n```\n"
        )
        self.assertEqual(code, 0, output)

    def test_four_space_indented_line_is_not_a_fence(self):
        code, output = self.check_text(
            "    ```\n"
            "\n"
            "- **ONE-1. Read identities.** Scope.\n"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_fence_inside_a_list_item_is_skipped(self):
        code, output = self.check_text(
            "1.  item\n"
            "    ~~~hgl\n"
            "    - **ONE-1. A title.** A rule in a fence.\n"
            "    ~~~\n"
        )
        self.assertEqual(code, 0, output)

    def test_fence_ends_with_its_list_item(self):
        code, output = self.check_text(
            "1.  Example\n"
            "\n"
            "    ~~~md\n"
            "    example\n"
            "\n"
            "- **ONE-1. Read identities.** Scope.\n"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_tab_indented_fence_content_stays_in_the_fence(self):
        code, output = self.check_text(
            "- Example\n"
            "\n"
            "  ~~~md\n"
            "\tinside\n"
            "  ~~~\n"
            "\n"
            "- **ONE-1. Old title.** Scope.\n"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("ONE-1", output)

    def test_inner_tilde_fence_does_not_close_a_backtick_fence(self):
        code, output = self.check_text(
            "```hgl\n"
            "~~~hgl\n"
            "- **ONE-1. A title.** A rule in a fence.\n"
            "~~~\n"
            "```\n"
        )
        self.assertEqual(code, 0, output)

    def test_shorter_fence_does_not_close_a_longer_one(self):
        code, output = self.check_text(
            "````text\n"
            "```\n"
            "- **ONE-1. A title.** A rule in a fence.\n"
            "````\n"
        )
        self.assertEqual(code, 0, output)

    def test_line_leading_inline_code_is_not_a_fence(self):
        code, output = self.check_text(
            "```- **ONE-1. A title.**```\n"
            "- **TWO-2. A title.** A rule after the code span.\n"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("TWO-2", output)
        self.assertNotIn("ONE-1", output)

    def test_missing_path_is_an_error(self):
        code, _ = check(REPO_ROOT / "no-such-path")
        self.assertEqual(code, 2)

    def test_repository_documents_pass(self):
        code, output = check(REPO_ROOT / "spec")
        self.assertEqual(code, 0, output)


if __name__ == "__main__":
    unittest.main()
