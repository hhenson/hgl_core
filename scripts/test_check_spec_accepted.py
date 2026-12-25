#!/usr/bin/env python3
"""Regression tests for scripts/check_spec_accepted.py."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS.parent
SCRIPT = SCRIPTS / "check_spec_accepted.py"
sys.path.insert(0, str(SCRIPTS))
import check_spec_accepted


class AcceptedSpecCheckTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        (self.root / "spec").mkdir()
        (self.root / "hgl").mkdir()
        self.log = self.root / "compiler-sources.jsonl"
        self.compiler = self.root / "hgl-fake"
        self.compiler.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            "from pathlib import Path\n"
            "source_path = next(Path(sys.argv[-1]).glob('*.hgl'))\n"
            "source = source_path.read_text()\n"
            f"with Path({str(self.log)!r}).open('a') as log:\n"
            "    log.write(json.dumps(source) + '\\n')\n"
            "diagnostics = []\n"
            "for line_number, line in enumerate(source.splitlines()):\n"
            "    if 'REJECT' in line:\n"
            "        code = 'format.argument' if 'FORMAT' in line else 'operator.no_candidate'\n"
            "        diagnostics.append({'code': code, 'message': 'rejected', "
            "'primary': {'file': str(source_path), 'start': {'line': line_number, 'character': 0}}})\n"
            "    if 'UNEXPECTED' in line:\n"
            "        diagnostics.append({'code': 'name.unknown', 'message': 'unexpected', "
            "'primary': {'file': str(source_path), 'start': {'line': line_number, 'character': 0}}})\n"
            "    if 'FOREIGN' in line:\n"
            "        diagnostics.append({'code': 'type.mismatch', 'message': 'foreign', "
            "'primary': {'file': 'hgl/native.hgl', 'start': {'line': 8, 'character': 0}}})\n"
            "print(json.dumps({'diagnostics': diagnostics}))\n"
            "if diagnostics:\n"
            "    raise SystemExit(1)\n",
            encoding="utf-8",
        )
        self.compiler.chmod(0o755)

    def tearDown(self):
        self.temporary.cleanup()

    def write_spec(self, text, name="example.md"):
        path = self.root / "spec" / name
        path.write_text(text, encoding="utf-8")

    def write_manifest(self, entries):
        path = self.root / "manifest.json"
        path.write_text(json.dumps({"fragments": entries}), encoding="utf-8")
        return path

    def invoke(self, entries=None):
        manifest = self.write_manifest(entries or {})
        return subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPT),
                "--repo-root",
                str(self.root),
                "--manifest",
                str(manifest),
                "--hgl",
                str(self.compiler),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def compiler_sources(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_repository_discovers_every_accepted_fragment_and_manifest_is_current(self):
        fragments = check_spec_accepted.find_fragments(REPO_ROOT)
        entries = check_spec_accepted.load_manifest(SCRIPTS / "spec_accepted_fragments.json")
        self.assertEqual(len(fragments), 52)
        self.assertEqual(
            {fragment.key for fragment in fragments} & entries.keys(),
            set(entries),
        )
        self.assertEqual(check_spec_accepted.manifest_errors(fragments, entries), [])
        self.assertEqual(sum(entry.unsupported is not None for entry in entries.values()), 10)
        self.assertEqual(sum(entry.scope is not None for entry in entries.values()), 7)
        self.assertIn("hgl_core#185", entries["spec/indexing-and-members.md#3"].unsupported)
        self.assertEqual(
            entries["spec/indexing-and-members.md#3"].diagnostics,
            (check_spec_accepted.ExpectedDiagnostic("name.unknown", 28),),
        )
        self.assertIn("hgl_core#198", entries["spec/scalar-operators.md#5"].unsupported)
        self.assertEqual(
            entries["spec/scalar-operators.md#5"].diagnostics,
            (check_spec_accepted.ExpectedDiagnostic("operator.no_candidate", 14),),
        )
        self.assertEqual(entries["spec/indexing-and-members.md#3"].supported_excludes, (28,))
        self.assertEqual(entries["spec/scalar-operators.md#5"].supported_excludes, (14, 25))
        self.assertNotIn("spec/value-function-lifting.md#3", entries)
        self.assertIn("spec/temporal-endpoints.md#1", entries)
        for location, links in {
            "spec/collection-operations.md#1": ("hgl_core#281", "#282", "hgl-compiler#1339"),
            "spec/compound-assignment.md#1": ("hgl_core#187", "hgl-compiler#1051"),
            "spec/diagnostics.md#1": ("hgl_core#423",),
        }.items():
            for link in links:
                self.assertIn(link, entries[location].unsupported)
        self.assertEqual(len(entries["spec/collection-operations.md#1"].diagnostics), 29)
        self.assertEqual(len(entries["spec/compound-assignment.md#1"].diagnostics), 11)
        self.assertEqual(len(entries["spec/diagnostics.md#1"].diagnostics), 1)
        self.assertEqual(len(entries["spec/scalar-operators.md#4"].diagnostics), 16)
        self.assertIn(
            check_spec_accepted.ExpectedDiagnostic("syntax.expected_token", 68),
            entries["spec/collection-operations.md#1"].diagnostics,
        )
        self.assertEqual(
            entries["spec/scalar-operators.md#4"].diagnostics.count(
                check_spec_accepted.ExpectedDiagnostic("operator.no_candidate", 18)
            ),
            2,
        )

    def test_discovery_skips_blank_lines_and_rejects_non_label_prose(self):
        self.write_spec(
            "# Accepted illustration\n\n"
            "```hgl\nconst fn heading() -> i64 => 1\n```\n\n"
            "```sh\nnot HGL\n```\n\n"
            "```hgl\nconst fn not_labelled() -> i64 => 1\n```\n\n"
            "Accepted expression fragments:\n\n\n"
            "  ```hgl\n  1 + 2\n  ```\n\n"
            "Accepted illustration, complete module:\n\n"
            "```hgl\nconst fn illustration() -> i64 => 3\n```\n\n"
            "Accepted illustration of equality between values:\n\n"
            "```hgl\nconst fn equality() -> bool => true\n```\n\n"
            "Accepted value-function fragment using the language's `T?` annotation:\n\n"
            "```hgl\nconst fn nullable() -> i64? => null\n```\n\n"
            "Accepted expression fragments for OPS-8, with `price` an `f64` in scope:\n\n"
            "```hgl\nconvert<i64>(price)\n```\n\n"
            "## Examples\n"
            "### Accepted illustration\n\n"
            "```hgl\nconst fn adjacent_heading() -> i64 => 4\n```\n\n"
            "Previously Accepted; deliberate rejection:\n\n"
            "```hgl\nREJECT\n```\n\n"
            "Accepted illustration:\n\n"
            "## Rejected examples\n\n"
            "```hgl\nREJECT\n```\n\n"
            "Accepted illustration:\n"
            "## Rejected examples\n"
            "This example is deliberately rejected:\n"
            "```hgl\nREJECT\n```\n"
        )
        fragments = check_spec_accepted.find_fragments(self.root)
        self.assertEqual(
            [fragment.text for fragment in fragments],
            [
                "const fn heading() -> i64 => 1\n",
                "1 + 2\n",
                "const fn illustration() -> i64 => 3\n",
                "const fn equality() -> bool => true\n",
                "const fn nullable() -> i64? => null\n",
                "convert<i64>(price)\n",
                "const fn adjacent_heading() -> i64 => 4\n",
            ],
        )
        self.assertEqual(fragments[1].source_line, 19)

    def assert_not_read(self, fence, message):
        """A page holding `fence` fails the run, beside a page whose fragment is good."""
        self.write_spec("Accepted fragment:\n\n```hgl\nconst fn good() -> i64 => 1\n```\n", "good.md")
        self.write_spec(fence)
        result = self.invoke()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn(f"spec/example.md:{message}", result.stderr)

    def test_an_accepted_label_in_other_words_fails(self):
        for label in (
            "Accepted example:",
            "Accepted declarations:",
            "Accepted, complete function:",
            "**Accepted fragment:**",
            "- Accepted:",
            "## Accepted behaviour",
            "Accepted calls are shown above. This example is deliberately rejected:",
            "Accepted illustrations are shown above. This example is deliberately rejected:",
            "Accepted illustration is deliberately rejected:",
            "Accepted expression fragments for OPS-8 are shown above. The next is rejected:",
            "Accepted fragments. The next fragment is deliberately rejected:",
        ):
            with self.subTest(label):
                self.assert_not_read(
                    f"{label}\n\n```hgl\nREJECT\n```\n",
                    "3: HGL fence has an `Accepted` label in a form that is not read",
                )
        self.assert_not_read(
            "## Examples\nAccepted fragment:\n\n```hgl\nREJECT\n```\n",
            "4: HGL fence has an `Accepted` label",
        )

    def test_an_hgl_fence_opened_in_another_form_fails(self):
        for opening, closing in (
            ("```hgl title=x", "```"),
            ("````hgl", "````"),
            ("~~~hgl", "~~~"),
            ("``` hgl", "```"),
            ("```HGL", "```"),
            ("```{.hgl}", "```"),
            ("> ```hgl", "> ```"),
            ("- ```hgl", "  ```"),
        ):
            with self.subTest(opening):
                self.assert_not_read(
                    f"Accepted fragment:\n\n{opening}\nREJECT\n{closing}\n",
                    "3: HGL fence is not read",
                )

    def test_other_fences_and_inline_code_are_not_hgl_fences(self):
        self.write_spec(
            "```hgl``` names the language of a fence.\n\n"
            "```hgl-ir\nREJECT\n```\n\n"
            "~~~text\nREJECT\n~~~\n"
        )
        self.assertEqual(check_spec_accepted.find_fragments(self.root), [])

    def test_a_manifest_key_given_twice_is_rejected(self):
        self.write_spec("Accepted fragment:\n\n```hgl\nREJECT\n```\n")
        entry = json.dumps(
            {"unsupported": "Gone.", "diagnostics": [{"code": "operator.no_candidate", "line": 1}]}
        )
        path = self.root / "manifest.json"
        path.write_text(f'{{"fragments": {{"spec/example.md#1": {entry}, "spec/example.md#1": {{}}}}}}')
        with self.assertRaisesRegex(ValueError, "repeated key 'spec/example.md#1'"):
            check_spec_accepted.load_manifest(path)

    def test_unlabelled_complete_modules_are_selected_in_page_order(self):
        self.write_spec(
            "Illustration, complete module:\n\n"
            "```hgl\nmodule examples.first\n\nconst fn one() -> i64 => 1\n```\n\n"
            "Accepted illustration:\n\n"
            "```hgl\nconst fn labelled() -> i64 => 2\n```\n\n"
            "```hgl\nmodule examples.second\n```\n\n"
            "```hgl\nconst fn bare() -> i64 => 3\n```\n\n"
            "```hgl\n# module examples.comment\n```\n\n"
            "```hgl\nmodule examples.rejected\n\n"
            "# expect-error(type, \"type.mismatch\")\nREJECT\n```\n"
        )
        fragments = check_spec_accepted.find_fragments(self.root)
        self.assertEqual(
            [(fragment.key, fragment.source_line) for fragment in fragments],
            [("spec/example.md#1", 4), ("spec/example.md#2", 12), ("spec/example.md#3", 16)],
        )
        self.assertEqual(self.invoke().returncode, 0)
        self.assertEqual(len(self.compiler_sources()), 3)

    def test_unlabelled_module_is_rejected_at_its_spec_line(self):
        self.write_spec("```hgl\nmodule examples.broken\n\nREJECT\n```\n")
        result = self.invoke()
        self.assertEqual(result.returncode, 1)
        self.assertIn("spec/example.md:4: operator.no_candidate", result.stderr)
        self.assertIn("1 failed", result.stdout)

    def test_expression_scope_preserves_source_lines(self):
        fragment = check_spec_accepted.Fragment("spec/example.md", 3, 4, "1 + 2\nconvert<f64>(count)\n")
        entry = check_spec_accepted.Entry(
            scope=check_spec_accepted.Scope(
                prefix=("const fn accepted(count: i64) {",),
                suffix=("}",),
                body="expressions",
            )
        )
        source, line_map = check_spec_accepted.render_fragment(fragment, entry)
        self.assertIn("    let accepted_expression_1 = 1 + 2\n", source)
        self.assertIn("    let accepted_expression_2 = convert<f64>(count)\n", source)
        self.assertEqual(line_map[4], 4)
        self.assertEqual(line_map[5], 5)

    def test_complete_module_is_not_rewritten(self):
        text = "module examples.accepted\n\nconst fn one() -> i64 => 1\n"
        fragment = check_spec_accepted.Fragment("spec/example.md", 3, 4, text)
        source, line_map = check_spec_accepted.render_fragment(fragment, check_spec_accepted.Entry())
        self.assertEqual(source, text)
        self.assertEqual(line_map[1], 4)

    def test_rejection_has_the_original_source_location(self):
        self.write_spec("Accepted fragment:\n\n```hgl\nREJECT\n```\n")
        result = self.invoke()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("spec/example.md:3: accepted fragment was rejected", result.stderr)
        self.assertIn("spec/example.md:4: operator.no_candidate: rejected", result.stderr)

    def test_scope_is_compiled_and_reported(self):
        self.write_spec("Accepted expression fragments:\n\n```hgl\n1 + 2\n```\n")
        result = self.invoke(
            {
                "spec/example.md#1": {
                    "scope": {
                        "body": "expressions",
                        "prefix": ["const fn accepted() {"],
                        "suffix": ["}"],
                    }
                }
            }
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 passed, 1 passed with scope, 0 known unsupported, 0 failed", result.stdout)
        source = self.compiler_sources()[0]
        self.assertIn("module accepted_spec.example_3", source)
        self.assertIn("let accepted_expression_1 = 1 + 2", source)

    def test_unsupported_entry_requires_rejection_and_expected_diagnostic(self):
        entry = {
            "spec/example.md#1": {
                "unsupported": "Compiler prerequisite.",
                "diagnostics": [{"code": "operator.no_candidate", "line": 1}],
            }
        }
        self.write_spec("Accepted fragment:\n\n```hgl\nREJECT\n```\n")
        result = self.invoke(entry)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("1 known unsupported", result.stdout)

        self.write_spec("Accepted fragment:\n\n```hgl\nconst fn accepted() -> i64 => 1\n```\n")
        result = self.invoke(entry)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("stale unsupported entry", result.stderr)

        self.write_spec("Accepted fragment:\n\n```hgl\nREJECT FORMAT\n```\n")
        result = self.invoke(entry)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("unexpected: format.argument@4", result.stderr)
        self.assertIn("spec/example.md:4: format.argument: rejected", result.stderr)

    def test_known_failure_with_an_unexpected_error_is_rejected(self):
        entry = {
            "spec/example.md#1": {
                "unsupported": "One known failure.",
                "diagnostics": [{"code": "operator.no_candidate", "line": 1}],
            }
        }
        self.write_spec("Accepted fragment:\n\n```hgl\nREJECT\nUNEXPECTED\n```\n")
        result = self.invoke(entry)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("unexpected: name.unknown@5", result.stderr)
        self.assertIn("spec/example.md:5: name.unknown: unexpected", result.stderr)

    def test_unmapped_diagnostic_keeps_the_compilers_actual_location(self):
        entry = {
            "spec/example.md#1": {
                "unsupported": "One known failure.",
                "diagnostics": [{"code": "operator.no_candidate", "line": 1}],
            }
        }
        self.write_spec("Accepted fragment:\n\n```hgl\nREJECT\nFOREIGN\n```\n")
        result = self.invoke(entry)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("spec/example.md:3: unsupported fragment diagnostics differ", result.stderr)
        self.assertIn("hgl/native.hgl:9: type.mismatch: foreign", result.stderr)
        self.assertNotIn("spec/example.md:3: type.mismatch: foreign", result.stderr)

    def test_unsupported_operation_is_excluded_only_from_the_supported_compilation(self):
        entry = {
            "spec/example.md#1": {
                "unsupported": "Pending operation.",
                "diagnostics": [{"code": "operator.no_candidate", "line": 2}],
                "supported_excludes": [2],
            }
        }
        self.write_spec(
            "Accepted fragment:\n\n```hgl\n"
            "const fn supported() -> i64 => 1\nREJECT\n```\n"
        )
        result = self.invoke(entry)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("1 known unsupported", result.stdout)
        sources = self.compiler_sources()
        self.assertEqual(len(sources), 2)
        self.assertIn("REJECT", sources[0])
        self.assertNotIn("REJECT", sources[1])
        self.assertIn("const fn supported() -> i64 => 1", sources[1])

        entry["spec/example.md#1"]["diagnostics"] = [
            {"code": "operator.no_candidate", "line": 1},
            {"code": "operator.no_candidate", "line": 2},
        ]
        self.write_spec("Accepted fragment:\n\n```hgl\nREJECT\nREJECT\n```\n")
        result = self.invoke(entry)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("supported portion was rejected", result.stderr)

    def test_manifest_survives_external_move_but_not_internal_diagnostic_move(self):
        entry = {
            "spec/example.md#1": {
                "unsupported": "Pending operation.",
                "diagnostics": [{"code": "operator.no_candidate", "line": 2}],
            }
        }
        original = "Accepted fragment:\n\n```hgl\nconst fn accepted() -> i64 => 1\nREJECT\n```\n"
        self.write_spec(original)
        result = self.invoke(entry)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        self.write_spec("\n" + original)
        result = self.invoke(entry)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        self.write_spec(original.replace("REJECT", "const fn inserted() -> i64 => 2\nREJECT"))
        result = self.invoke(entry)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("unsupported fragment diagnostics differ", result.stderr)
        self.assertIn("unexpected: operator.no_candidate@6", result.stderr)

    def test_stale_manifest_entry_is_rejected(self):
        self.write_spec("Accepted fragment:\n\n```hgl\nconst fn accepted() -> i64 => 1\n```\n")
        result = self.invoke(
            {
                "spec/example.md#2": {
                    "unsupported": "Gone.",
                    "diagnostics": [{"code": "operator.no_candidate", "line": 1}],
                }
            }
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("manifest entry has no accepted HGL fragment", result.stderr)


if __name__ == "__main__":
    unittest.main()
