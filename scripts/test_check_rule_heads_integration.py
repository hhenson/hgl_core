#!/usr/bin/env python3
"""Integration tests for scripts/check_rule_heads.py (hgl_spec#582, #613).

Runs the real checker as a subprocess to verify CLI exit codes, diagnostics,
nested repository handling, and the live repository specification. In-process
unit tests live in scripts/test_check_rule_heads.py.
"""

import hashlib
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS.parent
SCRIPT = SCRIPTS / "check_rule_heads.py"


class CheckRuleHeadsIntegrationTest(unittest.TestCase):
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
        match = re.search(
            r"check_rule_heads: checked (\d+) files?, (\d+) rule heads?",
            result.stdout,
        )
        self.assertIsNotNone(match, result.stdout)
        self.assertGreater(int(match.group(1)), 0)
        self.assertGreater(int(match.group(2)), 0)

    def test_missing_path_is_an_error(self):
        result = self._run_checker(REPO_ROOT / "no-such-path")
        self.assertEqual(result.returncode, 2)
        self.assertIn("check_rule_heads:", result.stderr)

    def test_empty_directory_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run_checker(Path(tmp))
            self.assertEqual(result.returncode, 2)
            self.assertIn("empty directory", result.stderr)

    def test_directory_without_markdown_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "notes.txt").write_text("plain text\n", encoding="utf-8")
            result = self._run_checker(root)
            self.assertEqual(result.returncode, 2)
            self.assertIn("no Markdown files found", result.stderr)

    def test_uninitialized_nested_repo_is_an_error(self):
        for with_gitmodules in (False, True):
            with self.subTest(with_gitmodules=with_gitmodules):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    spec_dir = root / "spec"
                    (spec_dir / "hgl_spec").mkdir(parents=True)
                    (spec_dir / "core.md").write_text(
                        "- **CORE-1.** A core rule.\n", encoding="utf-8"
                    )
                    if with_gitmodules:
                        (root / ".gitmodules").write_text(
                            '[submodule "spec/hgl_spec"]\n'
                            "\tpath = spec/hgl_spec\n"
                            "\turl = https://example.invalid/hgl_spec.git\n",
                            encoding="utf-8",
                        )
                    result = self._run_checker(spec_dir)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("check_rule_heads:", result.stderr)

    def test_bold_link_and_code_span_rejected_by_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "doc.md"
            doc.write_text(
                "- **LEX-1.** Good rule.\n"
                "See **[LEX-8](x.md)** here.\n"
                "**`LEX-7`** bold.\n",
                encoding="utf-8",
            )
            result = self._run_checker(doc)
            self.assertEqual(result.returncode, 1)
            self.assertIn("doc.md:2: not the one rule-head form", result.stdout)
            self.assertIn("doc.md:3: not the one rule-head form", result.stdout)

    def test_summary_prints_file_and_head_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.md").write_text(
                "- **ONE-1.** First.\n- **ONE-2.** Second.\n", encoding="utf-8"
            )
            (root / "b.md").write_text("- **TWO-1.** Third.\n", encoding="utf-8")
            result = self._run_checker(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("check_rule_heads: checked 2 files, 3 rule heads", result.stdout)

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

    def test_readme_records_the_current_rule_head_copies(self):
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        for name in ("check_rule_heads.py", "test_check_rule_heads.py"):
            with self.subTest(script=name):
                copied = (SCRIPTS / name).read_bytes()
                source = REPO_ROOT / "spec/hgl_spec/scripts" / name
                self.assertEqual(copied, source.read_bytes())
                self.assertIn(hashlib.sha256(copied).hexdigest(), readme)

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
