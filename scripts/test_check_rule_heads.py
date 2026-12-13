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

    def _run_checker(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *(str(arg) for arg in args)],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def _make_nested_tree(self, root, *, git_as_dir=False, spec_files=None, extra_files=None):
        spec_dir = root / "spec"
        sub_dir = spec_dir / "hgl_spec"
        (sub_dir / "spec").mkdir(parents=True)
        if git_as_dir:
            (sub_dir / ".git").mkdir()
        else:
            (sub_dir / ".git").write_text(
                "gitdir: ../../.git/modules/spec/hgl_spec\n", encoding="utf-8"
            )
        for rel, content in (spec_files or {}).items():
            target = spec_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        for rel, content in (extra_files or {}).items():
            target = sub_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return spec_dir

    def test_repository_documents_pass(self):
        result = self._run_checker()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_missing_path_is_an_error(self):
        result = self._run_checker(REPO_ROOT / "no-such-path")
        self.assertEqual(result.returncode, 2)

    def test_nested_repo_ignores_non_spec_directories(self):
        for git_as_dir in (False, True):
            with self.subTest(git_as_dir=git_as_dir):
                with tempfile.TemporaryDirectory() as tmp:
                    spec_dir = self._make_nested_tree(
                        Path(tmp),
                        git_as_dir=git_as_dir,
                        spec_files={
                            "core.md": "- **CORE-1.** A core rule.\n",
                            "hgl_spec/spec/lang.md": "- **LANG-1.** A language rule.\n",
                        },
                        extra_files={
                            "explanations/services.md": (
                                "- **SVC-1. Non-rule.** Ignored.\n"
                                "- CORE-1 stays.\n"
                                "- **CORE-1.** Ignored duplicate.\n"
                            ),
                            "README.md": "- **DOC-1. Non-rule.** Ignored.\n",
                        },
                    )
                    result = self._run_checker(spec_dir)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_nested_repo_rejects_malformed_head_in_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec_dir = self._make_nested_tree(
                Path(tmp),
                spec_files={
                    "core.md": "- **CORE-1.** A core rule.\n",
                    "hgl_spec/spec/lang.md": "- **LANG-1. Old title.** Bad.\n",
                },
            )
            result = self._run_checker(spec_dir)
            self.assertEqual(result.returncode, 1)
            self.assertIn("lang.md:1: not the one rule-head form", result.stdout)

    def test_nested_repo_rejects_duplicate_id_across_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec_dir = self._make_nested_tree(
                Path(tmp),
                spec_files={
                    "core.md": "- **DUP-1.** Core rule.\n",
                    "hgl_spec/spec/lang.md": "- **DUP-1.** Language rule.\n",
                },
            )
            result = self._run_checker(spec_dir)
            self.assertEqual(result.returncode, 1)
            self.assertIn("rule ID DUP-1 has 2 heads:", result.stdout)

    def test_nested_repo_without_spec_directory_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec_dir = Path(tmp) / "spec"
            other_dir = spec_dir / "other"
            (other_dir / ".git").mkdir(parents=True)
            (other_dir / "README.md").write_text(
                "- **BAD-1. Non-rule.** Ignored.\n", encoding="utf-8"
            )
            (spec_dir / "core.md").write_text("- **CORE-1.** A core rule.\n", encoding="utf-8")
            result = self._run_checker(spec_dir)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
