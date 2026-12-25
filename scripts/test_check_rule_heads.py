#!/usr/bin/env python3
"""In-process unit tests for scripts/check_rule_heads.py (hgl_spec#325, #582, #613).

Each case gives raw text and the lines that must be reported. The check scans
raw lines without a Markdown parser, so it catches bold links and bold code
spans (matching the compiler's Markdown-based reader) and also reports
malformed heads inside fences or code spans; an example of a head writes the
placeholder ID and passes.

CLI subprocess tests live in scripts/test_check_rule_heads_integration.py.
"""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import check_rule_heads


CASES = [
    # The one form and text that is no head.
    ("canonical", "- **GEN-1.** A rule.\n", []),
    ("canonical followed by link citation", "- **GEN-1.** [LEX-8](x.md) defines this.\n", []),
    ("canonical followed by code citation", "- **GEN-1.** `LEX-8` defines this.\n", []),
    ("canonical followed by plain citation", "- **GEN-1.** LEX-8 defines this.\n", []),
    ("bold prose followed by link citation", "**Note:** [LEX-8](x.md) defines this.\n", []),
    ("bold prose followed by code citation", "**Note:** `LEX-8` defines this.\n", []),
    ("bold prose followed by plain citation", "**Note:** LEX-8 says.\n", []),
    ("list item bold prose followed by plain citation", "- **Note:** LEX-8 says.\n", []),
    ("adjacent link after closing bold", "**Note**[LEX-8](x.md)\n", []),
    ("adjacent code span after closing bold", "**Note**`LEX-8`\n", []),
    ("adjacent link after closing punctuated bold", "**Note:**[LEX-8](x.md)\n", []),
    ("adjacent code span after closing punctuated bold", "**Note:**`LEX-8`\n", []),
    ("adjacent link after closing underscore bold", "__Note__[LEX-8](x.md)\n", []),
    ("adjacent code span after closing underscore bold", "__Note__`LEX-8`\n", []),
    ("adjacent link after closing bold code", "**`code`**[LEX-8](x.md)\n", []),
    ("adjacent link after bold with inner emphasis", "**a *b***[LEX-8](x.md)\n", []),
    ("adjacent link after closing triple strong", "***a***[LEX-8](x.md)\n", []),
    ("canonical head with adjacent link after bold prose", "- **GEN-1.** **Note**[LEX-8](x.md)\n", []),
    ("canonical head with adjacent code after bold prose", "- **GEN-1.** **Note:**`LEX-8`\n", []),
    ("plain link citation", "See [LEX-8](x.md) here.\n", []),
    ("plain code citation", "See `LEX-7` here.\n", []),
    ("list item starting with link citation", "- [LEX-8](x.md) defines this.\n", []),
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
    ("space-padded head", "- ** GEN-1.** A rule.\n", [1]),
    ("tab-padded head", "- **\tGEN-1.** A rule.\n", [1]),
    ("indented head", "  - **GEN-1.** A rule.\n", [1]),
    ("bare list item", "- GEN-1. A rule.\n", [1]),
    ("emphasis only", "- *GEN-1.* A rule.\n", [1]),
    ("code-marked first word", "- `GEN-1.` A rule.\n", [1]),
    ("bold citation", "As **GEN-5** says.\n", [1]),
    ("bold link", "See **[LEX-8](x.md)** here.\n", [1]),
    ("parenthesized bold link", "(**[LEX-8](x.md)**)\n", [1]),
    ("bold link after closing bold", "**Note:**(**[LEX-8](x.md)**)\n", [1]),
    ("bold link inside asterisk emphasis", "*See (**[LEX-8](x.md)**).*\n", [1]),
    ("bold code span inside asterisk emphasis", "*Rationale (**`LEX-8`**): text.*\n", [1]),
    ("bold code span inside underscore emphasis", "_See (__`LEX-8`__)._\n", [1]),
    ("bold link after intraword asterisk", "a*b (**[LEX-8](x.md)**)\n", [1]),
    ("bold link after leading asterisk", "*args and (**[LEX-8](x.md)**)\n", [1]),
    ("canonical head with bold link inside emphasis", "- **GEN-1.** *See (**[LEX-8](x.md)**).*\n", [1]),
    ("bold inside link after closing bold", "**Note**[**LEX-8**](x.md)\n", [1]),
    ("bold code span", "**`LEX-7`** bold\n", [1]),
    ("bold link with code span", "See **[`LEX-8`](x.md)** here.\n", [1]),
    ("bold double-backtick code span", "**``LEX-7``** bold\n", [1]),
    ("bold padded code span", "**` LEX-7 `** bold\n", [1]),
    ("bold italic link", "See **[*LEX-8*](x.md)** here.\n", [1]),
    ("underscore bold link", "See __[LEX-8](x.md)__ here.\n", [1]),
    ("underscore bold code span", "__`LEX-7`__ bold\n", [1]),
    ("triple strong link", "***[LEX-8](x.md)***\n", [1]),
    ("bold inside link", "See [**LEX-8**](x.md) here.\n", [1]),
    ("list item bold link", "- **[GEN-1.](x.md)** A rule.\n", [1]),
    ("list item bold code span", "- **`GEN-1.`** A rule.\n", [1]),
    ("html strong", "- <strong>IDX-1.</strong> Scope.\n", [1]),
    ("html strong link", "<strong>[LEX-8](x.md)</strong>\n", [1]),
    ("html bold", "- <b>IDX-1.</b> Scope.\n", [1]),
    ("html bold code span", "<b>`LEX-7`</b>\n", [1]),
    ("title ends in code", "- **IDX-1. Read `id`** Scope.\n", [1]),
    ("two places on one line", "- **GEN-1.** A rule. **GEN-2.** Another.\n", [1]),
    ("two heads on one line", "- **GEN-1.** With `**kwargs`, **GEN-2 — Title.**\n", [1]),
    ("intraword underscores", "prefix__IDX-1__suffix\n", [1]),
    ("intraword asterisks", "prefix**IDX-1**suffix\n", [1]),
    # Markdown is not read. These are reported; an example of a head writes
    # the placeholder ID instead.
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
    def _run_main(self, *args):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = check_rule_heads.main([str(arg) for arg in args])
        return code, stdout.getvalue(), stderr.getvalue()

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

    def test_main_empty_directory_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, stdout, stderr = self._run_main(Path(tmp))
            self.assertEqual(code, 2)
            self.assertEqual(stdout, "")
            self.assertIn("empty directory", stderr)

    def test_main_directory_without_markdown_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "notes.txt").write_text("not markdown\n", encoding="utf-8")
            code, stdout, stderr = self._run_main(root)
            self.assertEqual(code, 2)
            self.assertEqual(stdout, "")
            self.assertIn("no Markdown files found", stderr)

    def test_main_uninitialized_nested_repo_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec_dir = root / "spec"
            (spec_dir / "hgl_spec").mkdir(parents=True)
            (spec_dir / "core.md").write_text("- **CORE-1.** A rule.\n", encoding="utf-8")
            code, stdout, stderr = self._run_main(spec_dir)
            self.assertEqual(code, 2)
            self.assertEqual(stdout, "")
            self.assertIn("empty directory", stderr)

    def test_main_gitmodules_uninitialized_submodule_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec_dir = root / "spec"
            spec_dir.mkdir()
            (spec_dir / "core.md").write_text("- **CORE-1.** A rule.\n", encoding="utf-8")
            (root / ".gitmodules").write_text(
                '[submodule "spec/hgl_spec"]\n\tpath = spec/hgl_spec\n\turl = https://example.invalid/hgl_spec.git\n',
                encoding="utf-8",
            )
            code, stdout, stderr = self._run_main(spec_dir)
            self.assertEqual(code, 2)
            self.assertEqual(stdout, "")
            self.assertIn("uninitialized submodule", stderr)

    def test_main_gitmodules_inline_comment_on_path_passes_when_initialized(self):
        for comment in ("# language", "; language"):
            with self.subTest(comment=comment):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    spec_dir = root / "spec"
                    sub_dir = spec_dir / "hgl_spec"
                    (sub_dir / "spec").mkdir(parents=True)
                    (sub_dir / ".git").write_text("gitdir: ../../.git/modules/spec/hgl_spec\n", encoding="utf-8")
                    (spec_dir / "core.md").write_text("- **CORE-1.** A rule.\n", encoding="utf-8")
                    (sub_dir / "spec" / "lang.md").write_text("- **LANG-1.** A rule.\n", encoding="utf-8")
                    (root / ".gitmodules").write_text(
                        f'[submodule "spec/hgl_spec"]\n'
                        f"\tpath = spec/hgl_spec {comment}\n"
                        f"\turl = https://example.invalid/hgl_spec.git\n",
                        encoding="utf-8",
                    )
                    code, stdout, stderr = self._run_main(spec_dir)
                    self.assertEqual(code, 0, stdout + stderr)
                    self.assertEqual(stderr, "")
                    self.assertIn("check_rule_heads: checked 2 files, 2 rule heads", stdout)

    def test_main_gitmodules_inline_comment_on_section_header_catches_missing_submodule(self):
        for comment in ("# note", "; note"):
            with self.subTest(comment=comment):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    spec_dir = root / "spec"
                    spec_dir.mkdir()
                    (spec_dir / "core.md").write_text("- **CORE-1.** A rule.\n", encoding="utf-8")
                    (root / ".gitmodules").write_text(
                        f'[submodule "spec/hgl_spec"] {comment}\n'
                        f"\tpath = spec/hgl_spec\n"
                        f"\turl = https://example.invalid/hgl_spec.git\n",
                        encoding="utf-8",
                    )
                    code, stdout, stderr = self._run_main(spec_dir)
                    self.assertEqual(code, 2)
                    self.assertEqual(stdout, "")
                    self.assertIn("uninitialized submodule", stderr)

    def test_main_gitmodules_preserves_hash_inside_quoted_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec_dir = root / "spec"
            sub_dir = spec_dir / "hgl#spec"
            (sub_dir / "spec").mkdir(parents=True)
            (sub_dir / ".git").mkdir()
            (spec_dir / "core.md").write_text("- **CORE-1.** A rule.\n", encoding="utf-8")
            (sub_dir / "spec" / "lang.md").write_text("- **LANG-1.** A rule.\n", encoding="utf-8")
            (root / ".gitmodules").write_text(
                '[submodule "spec/hgl#spec"] # note\n'
                '\tpath = "spec/hgl#spec" # comment\n'
                "\turl = https://example.invalid/hgl_spec.git\n",
                encoding="utf-8",
            )
            code, stdout, stderr = self._run_main(spec_dir)
            self.assertEqual(code, 0, stdout + stderr)
            self.assertIn("check_rule_heads: checked 2 files, 2 rule heads", stdout)

    def test_main_ignores_uninitialized_submodule_outside_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            (root / "spec").mkdir()
            (root / "vendor" / "other").mkdir(parents=True)
            (root / "spec" / "core.md").write_text("- **CORE-1.** A rule.\n", encoding="utf-8")
            (root / ".gitmodules").write_text(
                '[submodule "vendor/other"]\n\tpath = vendor/other\n\turl = https://example.invalid/other.git\n',
                encoding="utf-8",
            )
            code, stdout, stderr = self._run_main(root)
            self.assertEqual(code, 0, stdout + stderr)
            self.assertIn("check_rule_heads: checked 1 file, 1 rule head", stdout)

    def test_main_prints_file_and_head_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.md").write_text(
                "- **ONE-1.** First.\n- **ONE-2.** Second.\n", encoding="utf-8"
            )
            (root / "b.md").write_text("- **TWO-1.** Third.\n", encoding="utf-8")
            code, stdout, stderr = self._run_main(root)
            self.assertEqual(code, 0, stdout + stderr)
            self.assertEqual(stderr, "")
            self.assertIn("check_rule_heads: checked 2 files, 3 rule heads", stdout)


if __name__ == "__main__":
    unittest.main()
