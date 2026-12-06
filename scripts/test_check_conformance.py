#!/usr/bin/env python3
"""Regression tests for the conformance rule map and its gates."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS.parent
SCRIPT = SCRIPTS / "check_conformance.py"

LANGUAGE_SPEC = """# Language

AAA-3 through AAA-4 are proposed.

- **AAA-1.** An agreed rule.
- **AAA-2.** A mixed rule. Proposed: an extension.
- **AAA-3.** A proposed rule.
- **AAA-4.** Another proposed rule.
"""
CORE_SPEC = """# Core

- **BBB-1.** A core rule.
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

    def invoke(self, check=False, root=None):
        command = [sys.executable, "-B", str(SCRIPT), "--repo-root", str(root or self.root)]
        if check:
            command.append("--check")
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8")

    def assert_rejected(self, result, message):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(message, result.stderr)

    def test_repository_map_is_current(self):
        result = self.invoke(check=True, root=REPO_ROOT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("language pack, rejected:", result.stdout)
        self.assertIn("runtime pack, eval cases:", result.stdout)
        self.assertIn("core_conformance:", result.stdout)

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
        document = json.loads(
            (self.root / "tests/conformance/rule-map.json").read_text(encoding="utf-8")
        )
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

    def test_module_line_owns_the_suite(self):
        self.write(
            "runtime/module_owned.hgl",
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
        document = json.loads(
            (self.root / "tests/conformance/rule-map.json").read_text(encoding="utf-8")
        )
        self.assertEqual(document["suite_counts"]["language_accepted"], 1)
        self.assertEqual(document["suite_counts"]["runtime"], 1)
        self.assertEqual(
            document["rules"]["AAA-1"]["cases"]["language_accepted"],
            ["conformance.language.accepted::an_accepted_case"],
        )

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

    def test_stale_map_fails_without_rewriting_it(self):
        self.assertEqual(self.invoke().returncode, 0)
        path = self.root / "tests/conformance/rule-map.json"
        stale = path.read_text(encoding="utf-8").replace('"language_rejected": 0', '"language_rejected": 9')
        path.write_text(stale, encoding="utf-8")
        self.assert_rejected(self.invoke(check=True), "rule-map.json is stale")
        self.assertEqual(path.read_text(encoding="utf-8"), stale)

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
            self.assert_rejected(self.invoke(), "run in an ordinary runtime test")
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
        document = json.loads(
            (self.root / "tests/conformance/rule-map.json").read_text(encoding="utf-8")
        )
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


if __name__ == "__main__":
    unittest.main()
