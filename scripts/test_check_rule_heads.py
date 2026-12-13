#!/usr/bin/env python3
"""Tests for scripts/check_rule_heads.py (hgl_spec#325).

The check reads raw lines, as the compiler's rule table does. Each case gives
the text and the lines that must be reported. The cases cover the one form
and every reproducer from the five reviews. Markdown is not interpreted, so a
malformed head inside a fence or a code span is reported; an example of a
head writes the placeholder ID and passes.
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS.parent
SCRIPT = SCRIPTS / "check_rule_heads.py"
sys.path.insert(0, str(SCRIPTS))
import check_rule_heads


CASES = [
    # The one form and text that is no head.
    ("canonical", "- **GEN-1.** A rule.\n", []),
    ("prose citation", "GEN-5 says so (EXPR-3).\n- A plain item citing GEN-5.\n", []),
    ("placeholder example", "Write `- **ID.**` and not `- **ID — Title.**`.\n", []),
    ("u32 maximum", "- **GEN-4294967295.** A rule.\n", []),
    ("leading zeros", "- **GEN-0000000000001.** A rule.\n", []),
    ("heading without an ID", "## Rules\n", []),
    # C: the ID must be one the compiler's rule_parts takes.
    ("u32 overflow", "- **GEN-4294967296.** A rule.\n", [1]),
    ("fullwidth digit", "- **GEN-１.** A rule.\n", [1]),
    ("digit-bearing family", "- **V2-1.** A rule.\n", [1]),
    # A and B: a strong delimiter or a list item's first word is ID-shaped.
    ("dash title", "- **SPEC-1 — Scope.** Define.\n", [1]),
    ("dot title", "- **IDX-1. Read identities.** Scope.\n", [1]),
    ("underscore strong", "- __IDX-1. Read identities.__ Scope.\n", [1]),
    ("triple strong", "- ***IDX-1. Read identities.*** Scope.\n", [1]),
    ("wrapped title", "- **IDX-1. Read\n  identities.** Scope.\n", [1]),
    ("no space before text", "- **GEN-1.**Text.\n", [1]),
    ("no text", "- **GEN-1.**\n", [1]),
    ("indented head", "  - **GEN-1.** A rule.\n", [1]),
    ("bare list item", "- GEN-1. A rule.\n", [1]),
    ("emphasis only", "- *GEN-1.* A rule.\n", [1]),
    ("code-marked first word", "- `GEN-1.` A rule.\n", [1]),
    ("bold citation", "As **GEN-5** says.\n", [1]),
    ("html strong", "- <strong>IDX-1.</strong> Scope.\n", [1]),
    ("html bold", "- <b>IDX-1.</b> Scope.\n", [1]),
    ("title ends in code", "- **IDX-1. Read `id`** Scope.\n", [1]),
    ("two places on one line", "- **GEN-1.** A rule. **GEN-2.** Another.\n", [1]),
    ("two heads on one line", "- **GEN-1.** With `**kwargs`, **GEN-2 — Title.**\n", [1]),
    ("intraword underscores", "prefix__IDX-1__suffix\n", [1]),
    ("intraword asterisks", "prefix**IDX-1**suffix\n", [1]),
    # Markdown is not read. These are reported, as the compiler reads the raw
    # line; an example of a head writes the placeholder ID instead.
    ("example in a fence", "~~~md\n- **IDX-1. Read identities.** Scope.\n~~~\n", [2]),
    ("nested fence", "```hgl\n~~~hgl\n- **IDX-1. A title.** In code.\n~~~\n```\n", [3]),
    ("four-backtick fence", "````text\n```\n- **IDX-1. A title.** In code.\n````\n", [3]),
    ("four-space fence", "    ```\n\n- **IDX-1. Read identities.** Scope.\n", [3]),
    ("line-leading code span", "```- **IDX-1. A title.**```\n- **TWO-2. A title.** Rule.\n", [1, 2]),
    ("head in a code span", "Write `- **IDX-1.**` as code.\n", [1]),
    ("code span across lines", "Write `- **IDX-1. Read identities.**\nScope.` as code.\n", [1]),
    ("backticks across items", "- An unmatched ` here.\n- **IDX-1. Read identities.** A literal ` here.\n", [2]),
    ("unclosed fence in a list", "1.  Example\n\n    ~~~md\n    example\n\n- **IDX-1. Read identities.** Scope.\n", [6]),
    ("fence in a list", "1.  Example\n\n    ~~~md\n    - **IDX-1. Read identities.** Scope.\n    ~~~\n", [4]),
    ("tab in a fence", "- Example\n\n  ~~~md\n\tinside\n  ~~~\n\n- **IDX-1. Old title.** Scope.\n", [7]),
    ("numbered continuation", "Write `this example:\n2. **IDX-1. Old title.**` in prose.\n", [2]),
    ("indented numbered continuation", "- Write `this example:\n  2. **IDX-1. Old title.**` in prose.\n", [2]),
]


class CheckRuleHeadsTest(unittest.TestCase):
    def test_cases(self):
        for name, text, expected in CASES:
            with self.subTest(case=name):
                bad, _ = check_rule_heads.scan(text)
                self.assertEqual(bad, expected)

    def test_duplicate_heads_are_reported(self):
        findings, duplicates = check_rule_heads.collect([
            ("a.md", "- **DUP-1.** First.\n"),
            ("b.md", "- **DUP-1.** Second.\n"),
        ])
        self.assertEqual(findings, [])
        self.assertEqual([rule for rule, _ in duplicates], ["DUP-1"])

    def test_distinct_heads_are_not_duplicates(self):
        findings, duplicates = check_rule_heads.collect([
            ("a.md", "- **DUP-1.** First.\n"),
            ("b.md", "- **DUP-2.** Second.\n"),
        ])
        self.assertEqual((findings, duplicates), ([], []))

    def test_repository_documents_pass(self):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPT)],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_missing_path_is_an_error(self):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), str(REPO_ROOT / "no-such-path")],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 2)

    def test_nested_git_submodule_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            own = root / "own.md"
            own.write_text("- **OWN-1.** Rule.\n", encoding="utf-8")
            sub = root / "hgl_spec"
            (sub / "explanations").mkdir(parents=True)
            (sub / ".git").write_text("gitdir: ../.git/modules/hgl_spec\n", encoding="utf-8")
            (sub / "explanations" / "note.md").write_text(
                "- **BAD-1a.** Not a rule head.\n",
                encoding="utf-8",
            )
            self.assertEqual(list(check_rule_heads.markdown_files([root])), [own])
            self.assertEqual(check_rule_heads.main([str(root)]), 0)
            explicit = subprocess.run(
                [sys.executable, "-B", str(SCRIPT), str(sub / "explanations")],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(explicit.returncode, 1)


if __name__ == "__main__":
    unittest.main()
