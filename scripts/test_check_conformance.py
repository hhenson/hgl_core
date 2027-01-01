#!/usr/bin/env python3
"""Regression tests for the conformance rule map and its gates."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS.parent
SCRIPT = SCRIPTS / "check_conformance.py"
sys.path.insert(0, str(SCRIPTS))
import check_conformance

LANGUAGE_SPEC = """# Language

AAA-3 through AAA-4 are proposed. AAA-5 is reviewed.

- **AAA-1.** An agreed rule.
- **AAA-2.** A mixed rule. Proposed: an extension.
- **AAA-3.** A proposed rule.
- **AAA-4.** Another proposed rule.
- **AAA-5.** A reviewed rule.
- **AAA-6.** Proposed: a rule proposed from its head, in an agreed chapter.
- **AAA-7.** Proposed, with the language's TIME-8: a rule proposed from its
  head by a qualified marker.
- **AAA-8.** Proposed: a rule proposed from its head. Agreed: a later sentence.
"""
CORE_SPEC = """# Core

- **BBB-1.** A core rule.
- **BBB-2.** A mixed rule. Proposed, with the language's TIME-8: an extension.
"""


def case(module, kind, name, rules, body, status="agreed"):
    return f"""/**
A case.

Rules:
    {rules}

Status:
    {status}
*/
{kind} {name} {{
{body}}}
"""


def documented(declaration, rules="AAA-1"):
    return f"""/**
A case.

Rules:
    {rules}

Status:
    agreed
*/
{declaration}
"""


def rejected(module, name, rules="AAA-1", body=""):
    return case(
        module,
        "const fn",
        name,
        rules,
        f'    # expect-error(type, "test.rejection")\n{body}',
    )


class ConformanceCheckTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        (self.root / "spec/hgl_spec/spec/language").mkdir(parents=True)
        (self.root / "spec/hgl_spec/spec/language/chapter.md").write_text(
            LANGUAGE_SPEC, encoding="utf-8"
        )
        specification = self.root / "spec/hgl_spec"
        subprocess.run(["git", "init", "--quiet", str(specification)], check=True)
        subprocess.run(["git", "-C", str(specification), "add", "."], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(specification),
                "-c",
                "user.name=Conformance Test",
                "-c",
                "user.email=conformance@example.invalid",
                "commit",
                "--quiet",
                "-m",
                "Pinned specification",
            ],
            check=True,
        )
        (self.root / "spec/core.md").write_text(CORE_SPEC, encoding="utf-8")
        self.write(
            "runtime/basic.hgl",
            "conformance.runtime",
            case(
                "conformance.runtime",
                "test",
                "an_eval_case",
                "AAA-1, BBB-1",
                "    assert eval entry() == [1]\n",
            ),
        )

    def tearDown(self):
        self.temporary.cleanup()

    def write(self, relative, module, contents):
        path = self.root / "tests/conformance" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"module {module}\n\n{contents}", encoding="utf-8")
        return path

    def invoke(self, check=False, root=None, map_to=None):
        command = [sys.executable, "-B", str(SCRIPT), "--repo-root", str(root or self.root)]
        if check:
            command.append("--check")
        if map_to is not None:
            command += ["--map", str(map_to)]
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8")

    def generated_map(self):
        result = self.invoke(map_to="-")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def files(self):
        return {
            path.relative_to(self.root).as_posix(): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file() and ".git" not in path.relative_to(self.root).parts
        }

    def assert_rejected(self, result, message):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(message, result.stderr)

    def test_repository_passes(self):
        result = self.invoke(check=True, root=REPO_ROOT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("language pack, rejected:", result.stdout)
        self.assertIn("runtime pack, eval cases:", result.stdout)
        self.assertIn("core_conformance:", result.stdout)

    def test_accepted_spec_fragments_compile_with_available_compiler(self):
        hgl = os.environ.get("HGL_BIN") or shutil.which("hgl")
        if hgl is None:
            self.skipTest("`hgl` compiler binary not found; set HGL_BIN or add `hgl` to PATH")
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPTS / "check_spec_accepted.py"),
                "--repo-root",
                str(REPO_ROOT),
                "--hgl",
                hgl,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("accepted spec fragments:", result.stdout)

    def test_five_counts_and_value_only_allowance_are_separate(self):
        self.write(
            "runtime/value.hgl",
            "conformance.runtime",
            case("conformance.runtime", "test", "a_value_case", "AAA-1", "    assert true\n"),
        )
        self.write(
            "runtime/realtime/clock.hgl",
            "conformance.runtime.realtime",
            case(
                "conformance.runtime.realtime",
                "integration_test",
                "a_real_time_case",
                "AAA-1",
                "    let seen = run entry()\n",
                "proposed",
            ),
        )
        self.write(
            "language/accepted/value.hgl",
            "conformance.language.accepted",
            case(
                "conformance.language.accepted",
                "test",
                "an_accepted_case",
                "AAA-1",
                "    assert true\n",
            ),
        )
        self.write(
            "language/rejected/value.hgl",
            "conformance.language.rejected",
            rejected("conformance.language.rejected", "a_rejected_case"),
        )
        core = self.root / "tests/core_conformance/value.hgl"
        core.parent.mkdir(parents=True)
        core.write_text(
            "module core_conformance\n\n"
            + case(
                "core_conformance",
                "test",
                "a_core_case",
                "AAA-1, AAA-2, AAA-3, BBB-1",
                "    assert true\n",
                "proposed",
            ),
            encoding="utf-8",
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = self.generated_map()
        self.assertEqual(
            document["suite_counts"],
            {
                "language_accepted": 1,
                "language_rejected": 1,
                "runtime": 2,
                "runtime_realtime": 1,
                "core_conformance": 1,
            },
        )
        self.assertEqual(
            document["runtime_tests_without_eval_or_run"],
            ["conformance.runtime::a_value_case"],
        )
        self.assertEqual(document["cases_with_more_than_three_rules"], 1)
        self.assertIn("runtime pack, eval cases: 1 cases", result.stdout)
        self.assertIn("runtime pack, real-time tier: 1 cases", result.stdout)

    def test_module_and_directory_must_match(self):
        self.write(
            "language/accepted/valid.hgl",
            "conformance.language.accepted",
            case(
                "conformance.language.accepted",
                "test",
                "an_accepted_case",
                "AAA-1",
                "    assert true\n",
            ),
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = self.generated_map()
        self.assertEqual(document["suite_counts"]["language_accepted"], 1)
        self.assertEqual(document["suite_counts"]["runtime"], 1)

        mismatches = [
            (
                "runtime/realtime/wrong.hgl",
                "conformance.runtime",
                case(
                    "conformance.runtime",
                    "integration_test",
                    "wrong",
                    "AAA-1",
                    "    let seen = run entry()\n",
                ),
            ),
            (
                "runtime/wrong.hgl",
                "conformance.runtime.realtime",
                case(
                    "conformance.runtime.realtime",
                    "test",
                    "wrong",
                    "AAA-1",
                    "    assert true\n",
                ),
            ),
            (
                "runtime/wrong.hgl",
                "conformance.language.accepted",
                case(
                    "conformance.language.accepted",
                    "test",
                    "wrong",
                    "AAA-1",
                    "    assert eval entry() == [1]\n",
                ),
            ),
        ]
        for relative, module, contents in mismatches:
            with self.subTest(relative=relative, module=module):
                path = self.write(relative, module, contents)
                self.assert_rejected(self.invoke(), "requires directory")
                path.unlink()

    def test_unknown_rule_id_fails(self):
        path = self.root / "tests/conformance/runtime/basic.hgl"
        path.write_text(path.read_text(encoding="utf-8").replace("AAA-1", "UNKNOWN-1"))
        self.assert_rejected(self.invoke(), "unknown rule ID UNKNOWN-1")

    def test_missing_rules_fails(self):
        path = self.root / "tests/conformance/runtime/basic.hgl"
        path.write_text(path.read_text(encoding="utf-8").replace("Rules:\n    AAA-1, BBB-1\n\n", ""))
        self.assert_rejected(self.invoke(), "Rules: and Status: must both be present")

    def test_agreed_case_cannot_name_a_wholly_proposed_rule(self):
        path = self.root / "tests/conformance/runtime/basic.hgl"
        path.write_text(path.read_text(encoding="utf-8").replace("AAA-1, BBB-1", "AAA-3"))
        self.assert_rejected(self.invoke(), "agreed case names a proposed rule")

    def test_mixed_rule_can_have_an_agreed_case(self):
        path = self.root / "tests/conformance/runtime/basic.hgl"
        path.write_text(path.read_text(encoding="utf-8").replace("AAA-1, BBB-1", "AAA-2"))
        self.assertEqual(self.invoke().returncode, 0)

    def test_explicit_and_leading_statuses_are_preserved(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        rules = self.generated_map()["rules"]
        statuses = {rule: rules[rule]["status"] for rule in rules}
        self.assertEqual(
            statuses,
            {
                "AAA-1": "agreed",
                "AAA-2": "mixed",
                "AAA-3": "proposed",
                "AAA-4": "proposed",
                "AAA-5": "reviewed",
                "AAA-6": "proposed",
                "AAA-7": "proposed",
                "AAA-8": "mixed",
                "BBB-1": "agreed",
                "BBB-2": "mixed",
            },
        )

    def test_agreed_case_cannot_name_a_rule_proposed_from_its_head(self):
        for rule in ("AAA-6", "AAA-7"):
            with self.subTest(rule=rule):
                path = self.root / "tests/conformance/runtime/basic.hgl"
                original = path.read_text(encoding="utf-8")
                path.write_text(original.replace("AAA-1, BBB-1", rule))
                self.assert_rejected(self.invoke(), "agreed case names a proposed rule")
                path.write_text(original)

    def test_comma_qualified_proposed_sentence_is_mixed(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = self.generated_map()
        self.assertEqual(document["rules"]["BBB-2"]["status"], "mixed")
        revision = subprocess.check_output(
            ["git", "-C", str(self.root / "spec/hgl_spec"), "rev-parse", "HEAD"],
            text=True,
        ).strip()
        self.assertEqual(document["language_spec_revision"], revision)

    def test_uninitialized_specification_fails_clearly(self):
        shutil.rmtree(self.root / "spec/hgl_spec/.git")
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True)
        result = self.invoke()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("spec/hgl_spec is uninitialized", result.stderr)
        self.assertIn("git submodule update --init spec/hgl_spec", result.stderr)

    def test_validation_writes_nothing_into_the_checkout(self):
        before = self.files()
        for check in (False, True):
            with self.subTest(check=check):
                result = self.invoke(check=check)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.files(), before)

    def test_an_added_case_reaches_the_map_without_a_shared_file(self):
        before = self.files()
        self.write(
            "runtime/added.hgl",
            "conformance.runtime",
            case("conformance.runtime", "test", "an_added_case", "BBB-1", "    assert true\n"),
        )
        self.assertEqual(
            self.generated_map()["rules"]["BBB-1"]["cases"]["runtime"],
            ["conformance.runtime::an_added_case", "conformance.runtime::an_eval_case"],
        )
        self.assertEqual(
            set(self.files()) - set(before), {"tests/conformance/runtime/added.hgl"}
        )
        self.assertEqual({path: self.files()[path] for path in before}, before)

    def test_map_goes_where_asked(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "map.json"
            result = self.invoke(map_to=destination)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("runtime pack, eval cases:", result.stdout)
            self.assertEqual(
                json.loads(destination.read_text(encoding="utf-8")), self.generated_map()
            )
            unwritable = self.invoke(map_to=Path(directory) / "absent/map.json")
            self.assertEqual(unwritable.returncode, 2, unwritable.stdout + unwritable.stderr)
            self.assertIn("cannot write", unwritable.stderr)

    def test_a_failing_case_writes_no_map(self):
        path = self.root / "tests/conformance/runtime/basic.hgl"
        path.write_text(path.read_text(encoding="utf-8").replace("AAA-1", "UNKNOWN-1"))
        result = self.invoke(map_to="-")
        self.assert_rejected(result, "unknown rule ID UNKNOWN-1")
        self.assertEqual(result.stdout, "")

    def test_committed_map_is_refused_and_left_alone(self):
        path = self.root / "tests/conformance/rule-map.json"
        self.assert_rejected(self.invoke(map_to=path), "the map is not committed")
        self.assertFalse(path.exists())
        committed = json.dumps(self.generated_map(), indent=2, sort_keys=True) + "\n"
        path.write_text(committed, encoding="utf-8")
        for check in (False, True):
            with self.subTest(check=check):
                self.assert_rejected(self.invoke(check=check), "the map is not committed")
                self.assertEqual(path.read_text(encoding="utf-8"), committed)

    def test_real_time_tier_placement_gates(self):
        with self.subTest("ordinary test in real time"):
            path = self.write(
                "runtime/realtime/wrong.hgl",
                "conformance.runtime.realtime",
                case("conformance.runtime.realtime", "test", "wrong", "AAA-1", "    assert true\n"),
            )
            self.assert_rejected(self.invoke(), "ordinary test in the real-time tier")
            path.unlink()
        with self.subTest("integration test outside real time"):
            path = self.write(
                "runtime/wrong.hgl",
                "conformance.runtime",
                case("conformance.runtime", "integration_test", "wrong", "AAA-1", "    assert true\n"),
            )
            self.assert_rejected(self.invoke(), "integration_test outside runtime/realtime")
            path.unlink()
        with self.subTest("run in an ordinary runtime test"):
            path = self.write(
                "runtime/wrong.hgl",
                "conformance.runtime",
                case(
                    "conformance.runtime",
                    "test",
                    "wrong",
                    "AAA-1",
                    "    let seen = run entry()\n",
                ),
            )
            self.assert_rejected(self.invoke(), "run in the ordinary runtime pack")
            path.unlink()
        with self.subTest("run in a runtime helper"):
            path = self.root / "tests/conformance/runtime/basic.hgl"
            original = path.read_text(encoding="utf-8")
            path.write_text(
                original
                + "\nfn helper() -> i64 =>\n    run entry()\n",
                encoding="utf-8",
            )
            self.assert_rejected(self.invoke(), "run in the ordinary runtime pack")
            path.write_text(original, encoding="utf-8")
        with self.subTest("real-time case without run"):
            path = self.write(
                "runtime/realtime/wrong.hgl",
                "conformance.runtime.realtime",
                case(
                    "conformance.runtime.realtime",
                    "integration_test",
                    "wrong",
                    "AAA-1",
                    "    assert true\n",
                ),
            )
            self.assert_rejected(self.invoke(), "real-time case has no run")
            path.unlink()

    def test_pack_placement_gates(self):
        with self.subTest("accepted eval"):
            path = self.write(
                "language/accepted/wrong.hgl",
                "conformance.language.accepted",
                case(
                    "conformance.language.accepted",
                    "test",
                    "wrong",
                    "AAA-1",
                    "    assert eval entry() == [1]\n",
                ),
            )
            self.assert_rejected(self.invoke(), "eval/run in language/accepted")
            path.unlink()
        with self.subTest("runtime rejection"):
            path = self.root / "tests/conformance/runtime/basic.hgl"
            original = path.read_text(encoding="utf-8")
            path.write_text(
                original.replace(
                    "    assert eval", '    # expect-error(type, "test.rejection")\n    assert eval'
                )
            )
            self.assert_rejected(self.invoke(), "expect-error under runtime/")
            path.write_text(original, encoding="utf-8")
        with self.subTest("rejected helper eval"):
            path = self.root / "tests/conformance/language/rejected/helper.hgl"
            path.parent.mkdir(parents=True)
            path.write_text(
                "module conformance.language.rejected\n\nfn helper() { assert eval entry() == [1] }\n",
                encoding="utf-8",
            )
            self.assert_rejected(self.invoke(), "eval/run outside a rejected declaration")
            path.unlink()

    def test_rejected_declaration_may_contain_eval(self):
        self.write(
            "language/rejected/eval.hgl",
            "conformance.language.rejected",
            rejected(
                "conformance.language.rejected",
                "a_rejected_eval",
                body="    let seen = eval entry()\n",
            ),
        )
        self.assertEqual(self.invoke().returncode, 0)

    def test_expect_error_before_documentation_is_valid(self):
        self.write(
            "language/rejected/before_doc.hgl",
            "conformance.language.rejected",
            '# expect-error(type, "test.rejection")\n'
            + documented("const fn before_doc() -> i64 { return 1 }"),
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = self.generated_map()
        self.assertEqual(document["suite_counts"]["language_rejected"], 1)

    def test_expect_error_between_documentation_and_declaration_fails(self):
        contents = documented("const fn wrong() -> i64 { return 1 }").replace(
            "*/\n", '*/\n# expect-error(type, "test.rejection")\n'
        )
        self.write(
            "language/rejected/wrong.hgl",
            "conformance.language.rejected",
            contents,
        )
        self.assert_rejected(
            self.invoke(), "expect-error between documentation and declaration"
        )

    def test_all_documented_declaration_owners_are_cases(self):
        declarations = [
            "impl const fn converted(value: i64) -> i64 => value",
            "struct BrokenStruct { id: i64 }",
            "enum BrokenEnum { one }",
            "operator combine(lhs: i64, rhs: i64) -> i64",
            "native type BrokenNative { value: i64 }",
            "native const fn native_value(value: i64) -> i64",
            "native impl fn native_temporal(value: i64) -> i64",
            "native impl const fn native_candidate(value: i64) -> i64",
            'errors { "test.rejection" }',
            "instantiate kept<i64>",
            "use other::{broken}",
        ]
        for index, declaration in enumerate(declarations):
            self.write(
                f"language/rejected/owner_{index}.hgl",
                "conformance.language.rejected",
                '# expect-error(type, "test.rejection")\n' + documented(declaration),
            )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = self.generated_map()
        self.assertEqual(
            document["suite_counts"]["language_rejected"], len(declarations)
        )

    def test_keyword_boundaries_do_not_invent_declarations(self):
        path = self.root / "tests/conformance/runtime/basic.hgl"
        path.write_text(
            path.read_text(encoding="utf-8")
            + "\ntest_offset\nconstant_x\nuse_x\nfn_x\nerrors_x\n",
            encoding="utf-8",
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_unnamed_test_context_owns_no_case_but_its_items_do(self):
        declarations = [
            "fn helper(value: i64) -> i64 { return value }",
            "struct ContextStruct { id: i64 }",
            "enum ContextEnum { one }",
            "test nested { assert true }",
        ]
        contents = "test {\n"
        for declaration in declarations:
            item = '# expect-error(type, "test.rejection")\n' + documented(declaration)
            contents += item.replace("\n", "\n    ") + "\n"
        contents += "}\n"
        self.write(
            "language/rejected/context.hgl",
            "conformance.language.rejected",
            contents,
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = self.generated_map()
        self.assertEqual(document["suite_counts"]["language_rejected"], 4)
        self.assertNotIn(
            "conformance.language.rejected::test@1",
            document["rules"]["AAA-1"]["cases"]["language_rejected"],
        )

    def test_mixed_top_level_and_unnamed_context_declarations(self):
        contents = (
            '# expect-error(type, "test.rejection")\n'
            + documented("const fn before_context() -> i64 { return 1 }", "AAA-1")
            + "test {\n"
            + (
                '    # expect-error(type, "test.rejection")\n'
                + documented(
                    "fn inside_context(value: i64) -> i64 { return value }", "AAA-2"
                )
            ).replace("\n", "\n    ")
            + "\n}\n"
            + '# expect-error(type, "test.rejection")\n'
            + documented("const fn after_context() -> i64 { return 2 }", "BBB-1")
        )
        self.write(
            "language/rejected/mixed_context.hgl",
            "conformance.language.rejected",
            contents,
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = self.generated_map()
        self.assertEqual(document["suite_counts"]["language_rejected"], 3)
        expected = {
            "AAA-1": "conformance.language.rejected::before_context",
            "AAA-2": "conformance.language.rejected::inside_context",
            "BBB-1": "conformance.language.rejected::after_context",
        }
        for rule, name in expected.items():
            self.assertEqual(
                document["rules"][rule]["cases"]["language_rejected"], [name]
            )
        memberships = [
            name
            for entry in document["rules"].values()
            for name in entry["cases"]["language_rejected"]
        ]
        self.assertEqual(sorted(memberships), sorted(expected.values()))
        self.assertFalse(any("::test@" in name for name in memberships))

    def test_layout_of_a_context_item_does_not_hide_it(self):
        # #703: each form is a case that `hgl test` lists.
        forms = {
            "two spaces": "test {\n  test zz_a { assert true }\n}\n",
            "eight spaces": "test {\n        test zz_a { assert true }\n}\n",
            "name on the next line": "test {\n    test\n    zz_a { assert true }\n}\n",
            "continued line": "test {\n    test \\\n    zz_a { assert true }\n}\n",
            "top-level name on the next line": "test\nzz_a { assert true }\n",
        }
        for form, contents in forms.items():
            with self.subTest(form=form):
                path = self.write(
                    "language/accepted/layout.hgl",
                    "conformance.language.accepted",
                    contents,
                )
                self.assert_rejected(
                    self.invoke(),
                    "case conformance.language.accepted::zz_a has no documentation",
                )
                lines = contents.splitlines(keepends=True)
                index = next(i for i, line in enumerate(lines) if "test {" not in line)
                if form.startswith("top-level"):
                    index = 0
                lines.insert(index, documented("").rstrip("\n") + "\n")
                path.write_text(
                    "module conformance.language.accepted\n\n" + "".join(lines),
                    encoding="utf-8",
                )
                result = self.invoke()
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                document = self.generated_map()
                self.assertIn(
                    "conformance.language.accepted::zz_a",
                    document["rules"]["AAA-1"]["cases"]["language_accepted"],
                )
                path.unlink()

    def assert_layout_case(self, contents, documented_contents):
        """`hgl test` lists `zz_a` in `contents`, so the check must see it."""
        path = self.write(
            "language/accepted/layout.hgl", "conformance.language.accepted", contents
        )
        self.assert_rejected(
            self.invoke(),
            "case conformance.language.accepted::zz_a has no documentation",
        )
        path.write_text(
            "module conformance.language.accepted\n\n" + documented_contents,
            encoding="utf-8",
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("language pack, accepted: 1 cases", result.stdout)

    def test_a_context_whose_brace_is_on_the_next_line_does_not_hide_an_item(self):
        # #711.
        item = documented("test zz_a { assert true }")
        for header in ("test\n{\n", "test # comment\n{\n", "test \\\n{\n"):
            with self.subTest(header=header):
                self.assert_layout_case(
                    header + "    test zz_a { assert true }\n}\n",
                    header + item + "}\n",
                )

    def test_an_item_on_the_context_line_is_seen(self):
        # #711.
        item = documented("test zz_a { assert true }").replace("*/\n", "*/ ").rstrip()
        for opening in ("test {", "test { ", "test { /* comment */ "):
            with self.subTest(opening=opening):
                self.assert_layout_case(
                    opening + "test zz_a { assert true } }\n",
                    opening + item + " }\n",
                )

    def test_an_indented_top_level_item_is_seen(self):
        # #711; the last two forms also indent an unnamed context's header.
        for before, after in (
            ("  ", ""),
            ("/* comment */ ", ""),
            ("const A: i64 = 1\n  ", ""),
            ("  test {\n    ", "\n  }"),
            ("/* comment */ test {\n    ", "\n}"),
        ):
            with self.subTest(before=before):
                lead, indent = before.rsplit("\n", 1) if "\n" in before else ("", before)
                lead = lead + "\n" if lead else ""
                self.assert_layout_case(
                    before + "test zz_a { assert true }" + after + "\n",
                    lead
                    + documented(indent + "test zz_a { assert true }")
                    + after.lstrip("\n")
                    + "\n",
                )

    def test_an_indented_word_inside_a_declaration_is_not_an_item(self):
        text = (
            "fn scale<\n"
            "  const N: i64,\n"
            "  const M: i64\n"
            ">(\n"
            "  value: i64,\n"
            "  const factor: i64\n"
            ") -> i64 {\n"
            "  const local = 1\n"
            "  return value\n"
            "}\n"
        )
        found = check_conformance.declarations(
            text, check_conformance.blank_noncode(text)
        )
        self.assertEqual([item.name for item in found], ["scale"])

    def found_docs(self, text):
        comments = []
        clean = check_conformance.blank_noncode(text, comments=comments)
        found = check_conformance.declarations(text, clean)
        return check_conformance.docs(text, clean, found, comments)

    def test_only_a_comment_documents(self):
        block = "/**\nRules:\n    AAA-1\n\nStatus:\n    agreed\n*/\n"
        lines = "# Rules:\n#     AAA-1\n# Status:\n#     agreed\n"
        named = "test named { assert true }\n"
        for text in (
            f'const SAMPLE: str = """\n{block}"""\n{block}{named}',
            f'const SAMPLE: str = """\n{lines}"""\n{lines}{named}',
            f'const SAMPLE: str = """\n{lines}# """\n{lines}{named}',
            f"/* {block}{block}{named}",
            f"/**/\n{block}{named}",
        ):
            found = self.found_docs(text)
            self.assertEqual([(doc.declaration.name, doc.rules) for doc in found if doc.rules],
                             [("named", ("AAA-1",))], text)
        text = f'const SAMPLE: str = """\n{lines}"""\n\n{named}'
        self.assertEqual(self.found_docs(text), [])

    def module_line_rejection(self, rules="AAA-1", annotation_gap=""):
        return (
            f"# The file is the case.\n#\n# Rules:\n#     {rules}\n#\n"
            "# Status:\n#     agreed\n"
            '# expect-error(module, "module.duplicate_part")\n' + annotation_gap
        )

    def test_an_annotated_module_line_owns_its_file(self):
        # #451: TST-18.
        directory = self.root / "tests/conformance/language/rejected/programs/shared"
        directory.mkdir(parents=True)
        (directory / "first.hgl").write_text(
            "module shared part curves\n\n" + documented("test survives { assert true }"),
            encoding="utf-8",
        )
        (directory / "second.hgl").write_text(
            self.module_line_rejection()
            + "module shared part curves\n\n"
            # No item of the file is a case, and each annotation is the file's.
            + "test ignored { assert eval entry() == [1] }\n"
            + '# expect-error(type, "test.rejection")\n'
            + "const fn also_ignored() -> i64 { return 1 }\n",
            encoding="utf-8",
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = self.generated_map()
        cases = document["rules"]["AAA-1"]["cases"]
        self.assertEqual(cases["language_rejected"], ["shared::module@9"])
        self.assertEqual(cases["language_accepted"], ["shared::survives"])
        self.assertEqual(document["suite_counts"]["language_rejected"], 1)

    def test_module_line_owner_gates(self):
        relative = "language/rejected/owned.hgl"
        module = "conformance.language.rejected"
        path = self.root / "tests/conformance" / relative
        path.parent.mkdir(parents=True)

        def rejects(contents, message):
            path.write_text(contents, encoding="utf-8")
            self.assert_rejected(self.invoke(), message)

        header = f"module {module}\n"
        rejects(
            '# expect-error(module, "module.duplicate_part")\n' + header,
            f"case {module}::module@2 has no documentation",
        )
        # A blank or comment line between them takes the annotation (TST-12).
        for gap in ("\n", "# comment\n"):
            rejects(
                self.module_line_rejection(annotation_gap=gap) + header,
                "expect-error has no documented case",
            )
        rejects(
            self.module_line_rejection()
            + header
            + "\n"
            + documented("test inside { assert true }"),
            "Rules:/Status: is attached to a non-case",
        )
        path.unlink()
        accepted = self.write(
            "language/accepted/owned.hgl", "conformance.language.accepted", ""
        )
        accepted.write_text(
            self.module_line_rejection() + "module conformance.language.accepted\n",
            encoding="utf-8",
        )
        self.assert_rejected(self.invoke(), "expect-error in language/accepted")

    def test_documentation_ending_on_the_line_of_a_context_item(self):
        self.write(
            "language/accepted/layout.hgl",
            "conformance.language.accepted",
            "test {\n"
            + documented("test zz_a { assert true }").replace("*/\n", "*/ ")
            + "}\n",
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("language pack, accepted: 1 cases", result.stdout)

    def test_only_items_of_a_context_are_declarations(self):
        text = (
            "test {\n"
            "  const fn sized<\n"
            "    const N: i64,\n"
            "    const M: i64\n"
            "  >() -> i64 => N\n"
            "  fn scale(\n"
            "    value: i64,\n"
            "    const factor: i64\n"
            "  ) -> i64 { return value }\n"
            "  test outer {\n"
            "    const fn private() -> i64 => 1\n"
            "    assert true\n"
            "  }\n"
            "}\n"
        )
        found = check_conformance.declarations(
            text, check_conformance.blank_noncode(text)
        )
        self.assertEqual([item.name for item in found], ["sized", "scale", "outer"])

    def test_midline_attribute_is_not_a_declaration_prefix(self):
        path = self.write(
            "language/rejected/midline_attribute.hgl",
            "conformance.language.rejected",
            "use @invalid\n"
            + '# expect-error(type, "test.rejection")\n'
            + documented("fn next_fn() -> i64 { return 1 }"),
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = path.read_text(encoding="utf-8")
        declarations = check_conformance.declarations(
            text, check_conformance.blank_noncode(text)
        )
        use = next(item for item in declarations if item.kind == "use")
        function = next(item for item in declarations if item.name == "next_fn")
        self.assertEqual(text[use.start : use.end], "use @invalid")
        self.assertEqual(text.count("\n", use.start, use.end), 0)
        self.assertEqual(function.start, text.index("fn next_fn"))
        self.assertEqual(text[function.start - 1], "\n")
        self.assertEqual(
            text[function.start : function.end],
            "fn next_fn() -> i64 { return 1 }",
        )

    def test_expression_span_stops_before_next_declarations_attributes(self):
        previous_declarations = [
            "use other::{helper}",
            "const fn helper() -> i64 =>\n    1",
        ]
        for index, previous in enumerate(previous_declarations):
            with self.subTest(previous=previous):
                path = self.write(
                    f"language/rejected/attributes_{index}.hgl",
                    "conformance.language.rejected",
                    previous
                    + "\n"
                    + '# expect-error(type, "test.rejection")\n'
                    + documented("const fn attributed() -> i64 => 1").replace(
                        "*/\n", "*/\n@allow(dead_code)\n"
                    ),
                )
                result = self.invoke()
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                path.unlink()

    def test_distant_expect_error_does_not_attach_to_later_documentation(self):
        self.write(
            "language/rejected/distant.hgl",
            "conformance.language.rejected",
            '# expect-error(type, "test.rejection")\n\n'
            + documented("const fn no_rejection() -> i64 { return 1 }"),
        )
        self.assert_rejected(
            self.invoke(), "expect-error has no documented case"
        )

    def test_attribute_inclusive_declaration_owns_annotations_and_docs(self):
        attributed = documented(
            '@suppress_warning("node.no_activation")\n'
            '# expect-error(type, "test.rejection")\n'
            '@suppress_warning("node.no_activation")\n'
            "fn attributed(value: i64) -> i64 { return value }"
        )
        self.write(
            "language/rejected/attributed.hgl",
            "conformance.language.rejected",
            "use other::{helper}\n" + attributed,
        )
        context_item = attributed.replace("fn attributed(", "fn attributed_context(").replace("\n", "\n    ")
        self.write(
            "language/rejected/attributed_context.hgl",
            "conformance.language.rejected",
            "test {\n    " + context_item + "\n}\n",
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = self.generated_map()
        self.assertEqual(document["suite_counts"]["language_rejected"], 2)

    def test_documentation_after_leading_attribute_is_unattached(self):
        self.write(
            "language/rejected/unattached.hgl",
            "conformance.language.rejected",
            '@suppress_warning("node.no_activation")\n'
            '# expect-error(type, "test.rejection")\n'
            + documented("fn unattached(value: i64) -> i64 { return value }"),
        )
        self.assert_rejected(
            self.invoke(), "Rules:/Status: is not attached to a declaration"
        )

    def test_configured_and_multiline_declarations_have_full_spans(self):
        self.write(
            "language/rejected/configured.hgl",
            "conformance.language.rejected",
            '# expect-error(type, "test.rejection")\n'
            + documented(
                "fn configured<...Ts{1:*}>{const k: i64 = 0}(value: i64) -> i64\n"
                "    requires T in {i64, f64} {\n"
                "    let seen = eval entry()\n"
                "}"
            ),
        )
        self.write(
            "language/rejected/multiline.hgl",
            "conformance.language.rejected",
            documented(
                "const fn multiline(value: i64) -> i64 =>\n"
                '    # expect-error(type, "test.rejection")\n'
                "    eval entry()"
            ),
        )
        self.write(
            "language/rejected/constant_multiline.hgl",
            "conformance.language.rejected",
            '# expect-error(type, "test.rejection")\n'
            + documented("const BROKEN: i64 =\n    1 + 2"),
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = self.generated_map()
        self.assertEqual(document["suite_counts"]["language_rejected"], 3)

    def test_service_declarations_own_their_rejections(self):
        self.write(
            "language/rejected/services.hgl",
            "conformance.language.rejected",
            "feed limit() -> i64\n"
            '# expect-error(type, "key.unstable")\n'
            + documented("subscribe prices(key: f64) -> i64")
            + documented(
                "adaptor desk{amount: i64} serves limit {\n"
                '    # expect-error(phase, "node.in_composition")\n'
                "    state last: i64 = 0\n"
                "    limit = amount\n"
                "}"
            )
            + documented(
                "native adaptor socket{host: str} serves\n"
                '    # expect-error(name, "name.unknown")\n'
                "    missing_wire<i64>"
            ),
        )
        cases, errors = check_conformance.read_cases(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(
            [c.declaration.name for c in cases if c.suite == "language_rejected"],
            ["prices", "desk", "socket"],
        )

    def test_constant_rejection_comment_metadata(self):
        self.write(
            "language/rejected/constant.hgl",
            "conformance.language.rejected",
            """# A constant rejection.
#
# Rules:
#     AAA-1
#
# Status:
#     agreed; annotation placement is blocked by the compiler
# expect-error(type, "test.rejection")
const BROKEN: i64 = 1
""",
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = self.generated_map()
        self.assertEqual(document["suite_counts"]["language_rejected"], 1)
        self.assertEqual(
            document["rules"]["AAA-1"]["cases"]["language_rejected"],
            ["conformance.language.rejected::BROKEN"],
        )

    def test_comments_and_strings_are_not_run_statements(self):
        self.write(
            "language/accepted/text.hgl",
            "conformance.language.accepted",
            case(
                "conformance.language.accepted",
                "test",
                "text",
                "AAA-1",
                '    let text = "eval run"\n    # eval run in a comment\n    assert true\n',
            ),
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_multi_module_programs_accepted_sibling_part_and_mixed(self):
        # 1. Accepted two-module program (provider contributes zero cases).
        self.write(
            "language/accepted/programs/bindery/bindery.hgl",
            "cold.bindery",
            "export operator stamp(page: i64) -> i64\n"
            "impl const fn stamp(n: i64) -> i64 => 3 * n\n",
        )
        self.write(
            "language/accepted/programs/bindery/sub/register.hgl",
            "cold.register",
            "use cold.bindery as library\n\n"
            + case(
                "cold.register",
                "test",
                "proof",
                "AAA-1",
                "    assert library::stamp(4) == 12\n",
            ),
        )

        # 2. Rejected sibling-part program (provider and root part contribute zero cases).
        self.write(
            "language/rejected/programs/booth/tables.hgl",
            "cold.tables",
            "export operator fee<T>(item: T) -> i64\n"
            "impl const fn fee(n: i64) -> i64 => n\n",
        )
        self.write(
            "language/rejected/programs/booth/booth.hgl",
            "cold.booth",
            "use cold.tables::{fee}\n"
            "const fn posted() -> i64 => fee(9)\n",
        )
        self.write(
            "language/rejected/programs/booth/east.hgl",
            "cold.booth part east",
            "use cold.tables as rates\n\n"
            "# An alias import binds no operator name in a sibling part.\n"
            "#\n"
            "# Rules:\n"
            "#     AAA-2\n"
            "#\n"
            "# Status:\n"
            "#     agreed\n"
            '# expect-error(operator, "impl.unknown_operator")\n'
            "impl const fn fee(s: str) -> i64 => 3\n",
        )

        # 3. Mixed program (two providers contribute zero cases; one file holds
        #    both a surviving accepted test and an annotated rejection).
        self.write(
            "language/rejected/programs/bell/calendar.hgl",
            "cold.calendar",
            "export operator chime_for<T>(event: T) -> i64\n"
            "impl const fn chime_for(event: i64) -> i64 => event\n",
        )
        self.write(
            "language/rejected/programs/bell/whistle.hgl",
            "cold.whistle",
            "export const fn chime_for(event: bool) -> i64 => if event { 1 } else { 0 }\n",
        )
        self.write(
            "language/rejected/programs/bell/bell.hgl",
            "cold.bell",
            "use cold.calendar::{chime_for}\n"
            "use cold.whistle as manual\n\n"
            + case(
                "cold.bell",
                "test",
                "handbell",
                "AAA-1",
                "    assert manual::chime_for(true) == 1\n",
            )
            + "\n"
            + documented(
                "const fn ring() -> i64 =>\n"
                '    # expect-error(operator, "operator.no_candidate")\n'
                "    chime_for(true)",
                "BBB-1",
            ),
        )

        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = self.generated_map()
        self.assertEqual(
            document["suite_counts"],
            {
                "language_accepted": 2,
                "language_rejected": 2,
                "runtime": 1,
                "runtime_realtime": 0,
                "core_conformance": 0,
            },
        )
        self.assertEqual(
            document["rules"]["AAA-1"]["cases"]["language_accepted"],
            ["cold.bell::handbell", "cold.register::proof"],
        )
        self.assertEqual(
            document["rules"]["AAA-2"]["cases"]["language_rejected"],
            ["cold.booth::fee"],
        )
        self.assertEqual(
            document["rules"]["BBB-1"]["cases"]["language_rejected"],
            ["cold.bell::ring"],
        )
        all_mapped = [
            name
            for entry in document["rules"].values()
            for bucket in entry["cases"].values()
            for name in bucket
        ]
        for provider_module in (
            "cold.bindery::",
            "cold.tables::",
            "cold.calendar::",
            "cold.whistle::",
            "cold.booth::posted",
        ):
            self.assertFalse(
                any(name.startswith(provider_module) for name in all_mapped),
                f"provider leaked into map: {provider_module}",
            )
        self.assertEqual(self.invoke(check=True).returncode, 0)

    def test_program_placement_and_ownership_gates(self):
        with self.subTest("file directly inside accepted/programs without id"):
            path = self.write(
                "language/accepted/programs/orphan.hgl",
                "cold.orphan",
                case("cold.orphan", "test", "orphan", "AAA-1", "    assert true\n"),
            )
            self.assert_rejected(self.invoke(), "program file must live under")
            path.unlink()

        with self.subTest("file directly inside rejected/programs without id"):
            path = self.write(
                "language/rejected/programs/orphan.hgl",
                "cold.orphan",
                rejected("cold.orphan", "orphan"),
            )
            self.assert_rejected(self.invoke(), "program file must live under")
            path.unlink()

        with self.subTest("custom module in invalid nested directory under language/accepted"):
            path = self.write(
                "language/accepted/other/custom.hgl",
                "cold.custom",
                case("cold.custom", "test", "custom", "AAA-1", "    assert true\n"),
            )
            self.assert_rejected(self.invoke(), "unknown conformance module cold.custom")
            path.unlink()

        with self.subTest("fixed module in invalid nested directory under language/accepted"):
            path = self.write(
                "language/accepted/other/fixed.hgl",
                "conformance.language.accepted",
                case(
                    "conformance.language.accepted",
                    "test",
                    "fixed",
                    "AAA-1",
                    "    assert true\n",
                ),
            )
            self.assert_rejected(self.invoke(), "requires directory")
            path.unlink()

        with self.subTest("programs directory is rejected under runtime"):
            path = self.write(
                "runtime/programs/p1/a.hgl",
                "cold.runtime_prog",
                case("cold.runtime_prog", "test", "a", "AAA-1", "    assert eval entry() == [1]\n"),
            )
            self.assert_rejected(self.invoke(), "unknown conformance module cold.runtime_prog")
            path.unlink()

        with self.subTest("programs directory is rejected under core_conformance"):
            path = self.root / "tests/core_conformance/programs/p1/a.hgl"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                "module cold.core_prog\n\n"
                + case("cold.core_prog", "test", "a", "AAA-1", "    assert true\n"),
                encoding="utf-8",
            )
            self.assert_rejected(self.invoke(), "unknown conformance module cold.core_prog")
            path.unlink()

        with self.subTest("program module colliding with fixed pack module"):
            path = self.write(
                "language/accepted/programs/collision/a.hgl",
                "conformance.language.accepted",
                case(
                    "conformance.language.accepted",
                    "test",
                    "a",
                    "AAA-1",
                    "    assert true\n",
                ),
            )
            self.assert_rejected(self.invoke(), "collides with fixed conformance module")
            path.unlink()

        with self.subTest("expect-error inside accepted program"):
            path = self.write(
                "language/accepted/programs/bad_accepted/a.hgl",
                "cold.bad_accepted",
                rejected("cold.bad_accepted", "bad_case"),
            )
            self.assert_rejected(self.invoke(), "expect-error in language/accepted")
            path.unlink()

        with self.subTest("rejected program with no annotated owner (provider only)"):
            path = self.write(
                "language/rejected/programs/no_owner/lib.hgl",
                "cold.no_owner",
                "export const fn helper() -> i64 => 1\n",
            )
            self.assert_rejected(
                self.invoke(), "rejected program has no annotated rejection owner"
            )
            path.unlink()

        with self.subTest("rejected program with surviving test only and no annotated owner"):
            path = self.write(
                "language/rejected/programs/surviving_only/main.hgl",
                "cold.surviving_only",
                case("cold.surviving_only", "test", "ok", "AAA-1", "    assert true\n"),
            )
            self.assert_rejected(
                self.invoke(), "rejected program has no annotated rejection owner"
            )
            path.unlink()

        with self.subTest("fixture module assigned to two programs"):
            first = self.write(
                "language/accepted/programs/p1/shared.hgl",
                "cold.shared",
                case("cold.shared", "test", "a", "AAA-1", "    assert true\n"),
            )
            second = self.write(
                "language/accepted/programs/p2/shared.hgl",
                "cold.shared",
                case("cold.shared", "test", "b", "AAA-1", "    assert true\n"),
            )
            self.assert_rejected(self.invoke(), "fixture module cold.shared already belongs to")
            first.unlink()
            second.unlink()

        with self.subTest("named part of a fixture module assigned to a second program"):
            first = self.write(
                "language/accepted/programs/same_id/root.hgl",
                "cold.split",
                case("cold.split", "test", "a", "AAA-1", "    assert true\n"),
            )
            second = self.write(
                "language/rejected/programs/same_id/part.hgl",
                "cold.split part extra",
                rejected("cold.split", "broken"),
            )
            self.assert_rejected(self.invoke(), "fixture module cold.split already belongs to")
            first.unlink()
            second.unlink()

    def test_program_preserves_eval_integration_and_doc_gates(self):
        with self.subTest("eval in accepted program"):
            path = self.write(
                "language/accepted/programs/eval_acc/a.hgl",
                "cold.eval_acc",
                case("cold.eval_acc", "test", "a", "AAA-1", "    assert eval entry() == [1]\n"),
            )
            self.assert_rejected(self.invoke(), "eval/run in language/accepted")
            path.unlink()

        with self.subTest("eval in surviving test of mixed program"):
            path = self.write(
                "language/rejected/programs/eval_mixed/a.hgl",
                "cold.eval_mixed",
                case("cold.eval_mixed", "test", "surviving", "AAA-1", "    assert eval entry() == [1]\n")
                + "\n"
                + rejected("cold.eval_mixed", "broken"),
            )
            self.assert_rejected(self.invoke(), "eval/run outside a rejected declaration")
            path.unlink()

        with self.subTest("eval inside rejected declaration of rejected program is allowed"):
            path = self.write(
                "language/rejected/programs/eval_rej/a.hgl",
                "cold.eval_rej",
                rejected("cold.eval_rej", "broken", body="    let seen = eval entry()\n"),
            )
            self.assertEqual(self.invoke().returncode, 0)
            path.unlink()

        with self.subTest("integration_test inside accepted program"):
            path = self.write(
                "language/accepted/programs/rt_acc/a.hgl",
                "cold.rt_acc",
                case("cold.rt_acc", "integration_test", "a", "AAA-1", "    assert true\n"),
            )
            self.assert_rejected(self.invoke(), "integration_test outside runtime/realtime")
            path.unlink()

        with self.subTest("integration_test inside rejected program"):
            path = self.write(
                "language/rejected/programs/rt_rej/a.hgl",
                "cold.rt_rej",
                case(
                    "cold.rt_rej",
                    "integration_test",
                    "a",
                    "AAA-1",
                    '    # expect-error(type, "test.rejection")\n    assert true\n',
                ),
            )
            self.assert_rejected(self.invoke(), "integration_test outside runtime/realtime")
            path.unlink()

        with self.subTest("Rules/Status attached to a provider declaration"):
            path = self.write(
                "language/accepted/programs/doc_provider/lib.hgl",
                "cold.doc_provider",
                documented("export const fn helper() -> i64 => 1"),
            )
            self.assert_rejected(self.invoke(), "Rules:/Status: is attached to a non-case")
            path.unlink()

        with self.subTest("undocumented surviving test in mixed program"):
            path = self.write(
                "language/rejected/programs/undoc_mixed/a.hgl",
                "cold.undoc_mixed",
                "test missing_doc { assert true }\n\n"
                + rejected("cold.undoc_mixed", "broken"),
            )
            self.assert_rejected(self.invoke(), "has no documentation")
            path.unlink()

        with self.subTest("duplicate case across parts of same module"):
            first = self.write(
                "language/accepted/programs/dup_parts/a.hgl",
                "cold.dup",
                case("cold.dup", "test", "same", "AAA-1", "    assert true\n"),
            )
            second = self.write(
                "language/accepted/programs/dup_parts/b.hgl",
                "cold.dup part extra",
                case("cold.dup", "test", "same", "AAA-1", "    assert true\n"),
            )
            self.assert_rejected(self.invoke(), "duplicate case name cold.dup::same")
            first.unlink()
            second.unlink()

        with self.subTest("rejected test repeats an accepted test's name"):
            path = self.write(
                "language/rejected/programs/twin/a.hgl",
                "cold.twin",
                case("cold.twin", "test", "same", "AAA-1", "    assert true\n")
                + '\n# expect-error(name, "test.duplicate_name")\n'
                + case("cold.twin", "test", "same", "AAA-1", "    assert true\n"),
            )
            result = self.invoke()
            self.assertEqual(result.returncode, 0, result.stderr)
            document = self.generated_map()
            self.assertEqual(
                document["rules"]["AAA-1"]["cases"]["language_accepted"].count("cold.twin::same"), 1
            )
            self.assertEqual(
                document["rules"]["AAA-1"]["cases"]["language_rejected"].count("cold.twin::same"), 1
            )
            path.write_text(
                "module cold.twin\n\n"
                + '# expect-error(name, "test.duplicate_name")\n'
                + case("cold.twin", "test", "same", "AAA-1", "    assert true\n")
                + '\n# expect-error(name, "test.duplicate_name")\n'
                + case("cold.twin", "test", "same", "AAA-1", "    assert true\n")
            )
            self.assert_rejected(self.invoke(), "duplicate case name cold.twin::same")
            path.unlink()

    def test_canonical_module_path_checks_ownership_collision_and_case_identity(self):
        with self.subTest("spaced dotted split-part collides across programs"):
            first = self.write(
                "language/accepted/programs/p_a/root.hgl",
                "cold.shared",
                case("cold.shared", "test", "first", "AAA-1", "    assert true\n"),
            )
            second = self.write(
                "language/accepted/programs/p_b/east.hgl",
                "cold . shared part east",
                case("cold.shared", "test", "second", "AAA-1", "    assert true\n"),
            )
            self.assert_rejected(
                self.invoke(), "fixture module cold.shared already belongs to"
            )
            first.unlink()
            second.unlink()

        with self.subTest("spaced dotted fixed pack module collides in programs"):
            path = self.write(
                "language/accepted/programs/spaced_fixed/a.hgl",
                "conformance . language . accepted",
                case(
                    "conformance.language.accepted",
                    "test",
                    "a",
                    "AAA-1",
                    "    assert true\n",
                ),
            )
            self.assert_rejected(
                self.invoke(),
                "program module conformance.language.accepted collides with fixed conformance module",
            )
            path.unlink()

        with self.subTest("spaced dotted module path maps surviving mixed test under canonical name"):
            provider = self.write(
                "language/rejected/programs/spaced_mixed/root.hgl",
                "cold . spaced",
                "export const fn helper() -> i64 => 1\n",
            )
            part = self.write(
                "language/rejected/programs/spaced_mixed/east.hgl",
                "cold . spaced part east",
                case("cold.spaced", "test", "second", "AAA-1", "    assert helper() == 1\n")
                + "\n"
                + rejected("cold.spaced", "broken", rules="AAA-2"),
            )
            result = self.invoke()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            document = self.generated_map()
            self.assertEqual(document["suite_counts"]["language_accepted"], 1)
            self.assertEqual(document["suite_counts"]["language_rejected"], 1)
            self.assertEqual(
                document["rules"]["AAA-1"]["cases"]["language_accepted"],
                ["cold.spaced::second"],
            )
            self.assertEqual(
                document["rules"]["AAA-2"]["cases"]["language_rejected"],
                ["cold.spaced::broken"],
            )
            self.assertEqual(self.invoke(check=True).returncode, 0)
            provider.unlink()
            part.unlink()

        with self.subTest("multiline block comment split-part collides across programs"):
            first = self.write(
                "language/accepted/programs/p_mc_a/root.hgl",
                "cold.shared",
                case("cold.shared", "test", "first", "AAA-1", "    assert true\n"),
            )
            second = self.write(
                "language/accepted/programs/p_mc_b/east.hgl",
                "cold /* one\n two\n three */ . shared part east",
                case("cold.shared", "test", "second", "AAA-1", "    assert true\n"),
            )
            self.assert_rejected(
                self.invoke(), "fixture module cold.shared already belongs to"
            )
            first.unlink()
            second.unlink()

        with self.subTest("multiline block comment fixed pack module collides in programs"):
            path = self.write(
                "language/accepted/programs/mc_fixed/a.hgl",
                "conformance /* one\n two\n three */ . language.accepted",
                case(
                    "conformance.language.accepted",
                    "test",
                    "third",
                    "AAA-1",
                    "    assert true\n",
                ),
            )
            self.assert_rejected(
                self.invoke(),
                "program module conformance.language.accepted collides with fixed conformance module",
            )
            path.unlink()

        with self.subTest("multiline block comment in mixed program maps canonical case names"):
            provider = self.write(
                "language/rejected/programs/mc_mixed/root.hgl",
                "cold.multi",
                "export const fn helper() -> i64 => 1\n",
            )
            part = self.write(
                "language/rejected/programs/mc_mixed/east.hgl",
                "cold /* one\n two\n three */ . multi part east",
                case("cold.multi", "test", "second", "AAA-1", "    assert helper() == 1\n")
                + "\n"
                + rejected("cold.multi", "broken", rules="AAA-2"),
            )
            result = self.invoke()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            document = self.generated_map()
            self.assertEqual(document["suite_counts"]["language_accepted"], 1)
            self.assertEqual(document["suite_counts"]["language_rejected"], 1)
            self.assertEqual(
                document["rules"]["AAA-1"]["cases"]["language_accepted"],
                ["cold.multi::second"],
            )
            self.assertEqual(
                document["rules"]["AAA-2"]["cases"]["language_rejected"],
                ["cold.multi::broken"],
            )
            self.assertEqual(self.invoke(check=True).returncode, 0)
            provider.unlink()
            part.unlink()

        with self.subTest("comment and line-continued dotted module path canonicalizes"):
            for text in (
                "/* header */ module cold/* c */.\n    shared \\\n    part east\n",
                "module cold /* one\n two\n three */ . /* four\n five\n six */ shared /* seven\n eight\n nine */ part east\n",
                "module cold /* one\n two */ \\\n . shared\n",
            ):
                self.assertEqual(
                    check_conformance.module_name(text, Path("example.hgl")),
                    "cold.shared",
                )

    def test_unclosed_string_ends_at_its_line_break_and_text_blocks_span_lines(self):
        unclosed = 'const a: str = "x\\\nconst b: i64 = 1\n'
        blanked = check_conformance.blank_noncode(unclosed)
        self.assertEqual(len(blanked), len(unclosed))
        self.assertTrue(blanked.endswith("\nconst b: i64 = 1\n"))
        block = 'let t = """\n  a "quote"\n  """\nconst c: i64 = 2\n'
        blanked = check_conformance.blank_noncode(block)
        self.assertEqual(len(blanked), len(block))
        self.assertEqual(blanked.count("\n"), block.count("\n"))
        self.assertNotIn("quote", blanked)
        self.assertTrue(blanked.endswith("\nconst c: i64 = 2\n"))


if __name__ == "__main__":
    unittest.main()
