#!/usr/bin/env python3
"""Tests for scripts/check_case_names.py (#462).

The scanner cases read one file's module-scope declarations. The head cases
build a small repository: a base with `main`, and branches for the heads.
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS.parent
SCRIPT = SCRIPTS / "check_case_names.py"
sys.path.insert(0, str(SCRIPTS))
import check_case_names

ACCEPTED = "tests/conformance/language/accepted/"
RUNTIME = "tests/conformance/runtime/"
GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}


def names(text):
    return [
        (d.name, d.role, d.line)
        for d in check_case_names.declarations(text, "x.hgl")
    ]


class ScanTests(unittest.TestCase):
    def test_roles(self):
        text = (
            "module conformance.runtime part p\n"
            "fn a(x: i64) -> i64 {\n    return x\n}\n"
            "const fn b() -> i64 => 1\n"
            "export native const fn c() -> i64\n"
            "native fn d(x: i64) -> i64\n"
            "struct E {\n    v: i64\n}\n"
            "abstract struct F {}\n"
            "enum G { One }\n"
            "export operator h(x: i64) -> i64\n"
            "export native type I {}\n"
            "const J: i64 = 3\n"
            "test k {\n    assert true\n}\n"
            "@timeout(5s)\n"
            "integration_test l {\n}\n"
        )
        self.assertEqual(names(text), [
            ("a", "temporal function", 2),
            ("b", "value function", 5),
            ("c", "value function", 6),
            ("d", "temporal function", 7),
            ("E", "struct", 8),
            ("F", "struct", 11),
            ("G", "enum", 12),
            ("h", "operator", 13),
            ("I", "native type", 14),
            ("J", "constant", 15),
            ("k", "test", 16),
            ("l", "test", 20),
        ])

    def test_candidates_bind_no_name(self):
        text = (
            "module m\n"
            "impl const fn h(x: i64) -> i64 => x\n"
            "native impl fn h(x: f64) -> f64\n"
            "impl fn h(x: str) -> str {\n    return x\n}\n"
        )
        self.assertEqual(names(text), [])

    def test_comments_and_strings(self):
        text = (
            "module m\n"
            "/**\n"
            "fn in_doc() -> i64\n"
            "test in_doc_test {\n"
            "*/\n"
            "# fn in_line_comment() -> i64\n"
            'const fn s() -> str => "{ fn in_string"\n'
            'const fn t() -> str => """\n'
            "    }\n"
            "fn in_text_block() -> i64\n"
            "    \\\"\"\" still inside\n"
            '    """\n'
            "const fn after() -> i64 => 1\n"
        )
        self.assertEqual(names(text), [
            ("s", "value function", 7),
            ("t", "value function", 8),
            ("after", "value function", 13),
        ])

    def test_named_test_helpers_are_private(self):
        text = (
            "module m\n"
            "test one {\n"
            "    const fn helper() -> i64 => 1\n"
            "    assert helper() == 1\n"
            "}\n"
        )
        self.assertEqual(names(text), [("one", "test", 2)])

    def test_unnamed_context_helpers_share_the_module(self):
        text = (
            "module m\n"
            "test {\n"
            "    const fn helper() -> i64 => 1\n"
            "    struct Box {\n        v: i64\n    }\n"
            "    test inner {\n"
            "        const fn private() -> i64 => 2\n"
            "    }\n"
            "}\n"
            "const fn after() -> i64 => 1\n"
        )
        self.assertEqual(names(text), [
            ("helper", "value function", 3),
            ("Box", "struct", 4),
            ("inner", "test", 7),
            ("after", "value function", 11),
        ])

    def test_parameters_and_generic_lists_are_no_declarations(self):
        text = (
            "module m\n"
            "fn scale(\n"
            "    value: f64,\n"
            "    const factor: f64,\n"
            ") -> f64 => value * factor\n"
            "const fn sized<\n"
            "    const N: i64,\n"
            "    T\n"
            ">(items: list<T, N>) -> i64 => N\n"
            "struct Box {\n"
            "    const fn inner() -> i64 => 1\n"
            "}\n"
            "  const fn indented() -> i64 => 1\n"
        )
        self.assertEqual(names(text), [
            ("scale", "temporal function", 2),
            ("sized", "value function", 6),
            ("Box", "struct", 10),
        ])

    def test_continued_headers(self):
        text = (
            "module m\n"
            "const fn \\\n"
            "raised(x: i64) -> i64 => x\n"
            "export const fn\n"
            "lowered(x: i64) -> i64 => x\n"
            "test\n"
            "{\n"
            "    const fn helper() -> i64 => 1\n"
            "}\n"
        )
        self.assertEqual(names(text), [
            ("raised", "value function", 2),
            ("lowered", "value function", 4),
            ("helper", "value function", 8),
        ])

    def test_one_line_unnamed_context(self):
        text = "module m\ntest { const fn raised(x: i64) -> i64 => x + 1 }\nconst fn after() -> i64 => 1\n"
        self.assertEqual(names(text), [
            ("raised", "value function", 2),
            ("after", "value function", 3),
        ])

    def test_no_module_line(self):
        self.assertEqual(names("const fn a() -> i64 => 1\n"), [])

    def test_clash_rules(self):
        clash = check_case_names.clash
        self.assertTrue(clash("value function", "value function"))
        self.assertTrue(clash("temporal function", "temporal function"))
        self.assertTrue(clash("value function", "temporal function"))
        self.assertTrue(clash("operator", "value function"))
        self.assertTrue(clash("struct", "constant"))
        self.assertTrue(clash("test", "test"))
        self.assertFalse(clash("test", "value function"))


class Repo:
    """A scratch repository with a `main` branch."""

    def __init__(self, root):
        self.root = root
        self.git("init", "-q", "-b", "main")
        self.write(ACCEPTED + "base.hgl", accepted("base", "const fn base_helper() -> i64 => 1\n"))
        self.write(RUNTIME + "base.hgl", runtime("base", ""))
        self.commit("base")

    def git(self, *args):
        done = subprocess.run(
            ["git", "-C", self.root, *args],
            capture_output=True, text=True, env=GIT_ENV, check=True,
        )
        return done.stdout.strip()

    def write(self, path, text):
        target = Path(self.root) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def head(self, branch, files, start="main"):
        """Commit files on a new branch from start; return the commit."""
        self.git("checkout", "-q", "-b", branch, start)
        for path, text in files.items():
            self.write(path, text)
        commit = self.commit(branch)
        self.git("checkout", "-q", "main")
        return commit

    def check(self, *args):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check_case_names.main(["-C", self.root, "--base", "main", *args])
        return code, out.getvalue() + err.getvalue()


def accepted(part, body):
    return f"module conformance.language.accepted part {part}\n\n{body}"


def runtime(part, body):
    return f"module conformance.runtime part {part}\n\n{body}"


RAISED = "const fn raised(x: i64) -> i64 => x + 1\n"
TEMPORAL_RAISED = "fn raised(x: i64) -> i64 {\n    return x\n}\n"


class HeadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Repo(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_two_heads_add_one_name(self):
        r = self.repo
        r.head("a", {ACCEPTED + "assignment_places.hgl": accepted("places", "\n" + RAISED)})
        r.head("b", {ACCEPTED + "compound_assignment.hgl": accepted("compound", RAISED)})
        code, out = r.check("450=a", "454=b")
        self.assertEqual(code, 1)
        self.assertIn(
            "| `raised` | `conformance.language.accepted` | "
            "#450 `assignment_places.hgl:4`, #454 `compound_assignment.hgl:3` |",
            out,
        )

    def test_heads_sharing_no_name_pass(self):
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", RAISED)})
        r.head("b", {ACCEPTED + "two.hgl": accepted("two", "const fn lowered() -> i64 => 0\n")})
        code, out = r.check("a", "b")
        self.assertEqual(code, 0, out)

    def test_one_name_in_two_modules_passes(self):
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", RAISED)})
        r.head("b", {RUNTIME + "two.hgl": runtime("two", RAISED)})
        self.assertEqual(r.check("a", "b")[0], 0)

    def test_stack_carrying_a_head_passes(self):
        r = self.repo
        r.head("low", {ACCEPTED + "one.hgl": accepted("one", RAISED)})
        r.head("high", {ACCEPTED + "two.hgl": accepted("two", "const fn more() -> i64 => 2\n")}, start="low")
        self.assertEqual(r.check("low", "high")[0], 0)

    def test_same_file_same_blob_is_one_declaration(self):
        r = self.repo
        files = {ACCEPTED + "one.hgl": accepted("one", RAISED)}
        r.head("a", files)
        r.head("b", {**files, RUNTIME + "two.hgl": runtime("two", "fn other(x: i64) -> i64\n")})
        self.assertEqual(r.check("a", "b")[0], 0)

    def test_same_declaration_with_other_edits_in_its_file_passes(self):
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", RAISED)})
        r.head("b", {ACCEPTED + "one.hgl": accepted("one", RAISED + "\nconst fn more() -> i64 => 2\n")})
        self.assertEqual(r.check("a", "b")[0], 0)

    def test_temporal_and_value_function_in_one_head_pass(self):
        r = self.repo
        both = RAISED + "fn raised(x: i64) -> i64 {\n    return x\n}\n"
        r.head("a", {RUNTIME + "one.hgl": runtime("one", both)})
        self.assertEqual(r.check("a")[0], 0)

    def test_temporal_and_value_function_across_heads_are_reported(self):
        r = self.repo
        r.head("a", {RUNTIME + "one.hgl": runtime("one", RAISED)})
        r.head("b", {RUNTIME + "two.hgl": runtime("two", "fn raised(x: i64) -> i64 {\n    return x\n}\n")})
        code, out = r.check("a", "b")
        self.assertEqual(code, 1)
        self.assertIn("| `raised` | `conformance.runtime` | a `one.hgl:3`, b `two.hgl:3` |", out)

    def test_a_pair_in_one_head_hides_no_duplicate(self):
        # #703: `const fn` and `fn` of one name are legal in one head (UNIT-5).
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", RAISED + TEMPORAL_RAISED)})
        r.head("b", {ACCEPTED + "two.hgl": accepted("two", RAISED)})
        self.assertEqual(r.check("a")[0], 0)
        code, out = r.check("a", "b")
        self.assertEqual(code, 1, out)
        self.assertIn("a `one.hgl:3`, a `one.hgl:4`, b `two.hgl:3`", out)

    def test_a_pair_in_one_head_against_what_has_landed(self):
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", RAISED + TEMPORAL_RAISED)})
        r.head("b", {ACCEPTED + "two.hgl": accepted("two", RAISED)})
        code, out = r.check("--base", "b", "a")
        self.assertEqual(code, 1, out)
        self.assertIn("b `two.hgl:3`", out)

    def test_a_pair_completed_in_the_base_file_hides_no_duplicate(self):
        r = self.repo
        r.write(ACCEPTED + "one.hgl", accepted("one", TEMPORAL_RAISED))
        r.commit("temporal")
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", TEMPORAL_RAISED + RAISED)})
        r.head("b", {ACCEPTED + "two.hgl": accepted("two", RAISED)})
        self.assertEqual(r.check("a")[0], 0)
        code, out = r.check("a", "b")
        self.assertEqual(code, 1, out)
        self.assertIn("a `one.hgl:6`, b `two.hgl:3`", out)

    def test_a_pair_whose_temporal_half_the_other_head_removes(self):
        # The merge holds one clashing pair, as `a` does, but two `const fn`.
        r = self.repo
        filler = "".join(f"const fn filler_{i}() -> i64 => {i}\n" for i in range(9))
        r.write(ACCEPTED + "one.hgl", accepted("one", TEMPORAL_RAISED + filler))
        r.commit("temporal")
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", TEMPORAL_RAISED + filler + RAISED)})
        r.head("b", {
            ACCEPTED + "one.hgl": accepted("one", filler),
            ACCEPTED + "two.hgl": accepted("two", RAISED),
        })
        code, out = r.check("a", "b")
        self.assertEqual(code, 1, out)

    def test_siblings_carrying_a_pair_pass(self):
        r = self.repo
        r.head("topic", {ACCEPTED + "one.hgl": accepted("one", RAISED + TEMPORAL_RAISED)})
        r.head("a", {RUNTIME + "a.hgl": runtime("a", "")}, start="topic")
        r.head("b", {RUNTIME + "b.hgl": runtime("b", "")}, start="topic")
        code, out = r.check("a", "b")
        self.assertEqual(code, 0, out)

    def test_two_heads_add_one_test_name(self):
        r = self.repo
        case = "test raises {\n    assert true\n}\n"
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", case)})
        r.head("b", {ACCEPTED + "two.hgl": accepted("two", case + "const fn x() -> i64 => 1\n")})
        self.assertEqual(r.check("a", "b")[0], 1)

    def test_a_test_and_a_function_of_one_name_pass(self):
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", "test raised {\n    assert true\n}\n")})
        r.head("b", {ACCEPTED + "two.hgl": accepted("two", RAISED)})
        self.assertEqual(r.check("a", "b")[0], 0)

    def test_helpers_of_named_tests_pass(self):
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", "test a {\n    " + RAISED + "}\n")})
        r.head("b", {ACCEPTED + "two.hgl": accepted("two", "test b {\n    " + RAISED + "}\n")})
        self.assertEqual(r.check("a", "b")[0], 0)

    def test_editing_an_existing_declaration_adds_nothing(self):
        r = self.repo
        edited = accepted("base", "const fn base_helper() -> i64 => 2\n")
        r.head("a", {ACCEPTED + "base.hgl": edited})
        r.head("b", {ACCEPTED + "base.hgl": edited + "\n"})
        self.assertEqual(r.check("a", "b")[0], 0)

    def test_moving_a_declaration_adds_nothing(self):
        r = self.repo
        r.head("a", {
            ACCEPTED + "base.hgl": accepted("base", ""),
            ACCEPTED + "moved.hgl": accepted("moved", "const fn base_helper() -> i64 => 1\n"),
        })
        r.head("b", {ACCEPTED + "two.hgl": accepted("two", "const fn base_helper() -> i64 => 1\n")})
        code, out = r.check("a", "b")
        self.assertEqual(code, 0, out)

    def test_a_head_against_what_has_landed(self):
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", RAISED)})
        r.write(ACCEPTED + "landed.hgl", accepted("landed", RAISED))
        r.commit("landed")
        code, out = r.check("a")
        self.assertEqual(code, 1)
        self.assertIn("a `one.hgl:3`, main `landed.hgl:3`", out)

    def shared(self):
        """Commit a shared file of two declarations on main."""
        r = self.repo
        r.write(ACCEPTED + "shared.hgl", accepted("shared", (
            "const fn first() -> i64 => 1\n"
            "\n"
            "const fn second() -> i64 => 2\n"
            "\n"
            "const fn third() -> i64 => 3\n"
        )))
        r.commit("shared")

    def test_one_insertion_at_two_places_in_one_file(self):
        # r22: the merge keeps both insertions, so the module has two.
        r = self.repo
        self.shared()
        r.head("a", {ACCEPTED + "shared.hgl": accepted("shared", (
            "const fn first() -> i64 => 1\n\n" + RAISED + "\n"
            "const fn second() -> i64 => 2\n\nconst fn third() -> i64 => 3\n"
        ))})
        r.head("b", {ACCEPTED + "shared.hgl": accepted("shared", (
            "const fn first() -> i64 => 1\n\nconst fn second() -> i64 => 2\n\n"
            "const fn third() -> i64 => 3\n\n" + RAISED
        ))})
        code, out = r.check("a", "b")
        self.assertEqual(code, 1, out)
        self.assertIn("a `shared.hgl:5`, b `shared.hgl:9`", out)

    def test_one_insertion_at_two_places_against_what_has_landed(self):
        r = self.repo
        self.shared()
        r.head("a", {ACCEPTED + "shared.hgl": accepted("shared", (
            "const fn first() -> i64 => 1\n\n" + RAISED + "\n"
            "const fn second() -> i64 => 2\n\nconst fn third() -> i64 => 3\n"
        ))})
        r.write(ACCEPTED + "shared.hgl", accepted("shared", (
            "const fn first() -> i64 => 1\n\nconst fn second() -> i64 => 2\n\n"
            "const fn third() -> i64 => 3\n\n" + RAISED
        )))
        r.commit("landed")
        code, out = r.check("a")
        self.assertEqual(code, 1, out)
        self.assertIn("a `shared.hgl:5`, main `shared.hgl:9`", out)

    def test_one_insertion_at_one_place_merges_to_one(self):
        r = self.repo
        self.shared()
        text = accepted("shared", (
            "const fn first() -> i64 => 1\n\n" + RAISED + "\n"
            "const fn second() -> i64 => 2\n\nconst fn third() -> i64 => 3\n"
        ))
        r.head("a", {ACCEPTED + "shared.hgl": text})
        r.head("b", {ACCEPTED + "shared.hgl": text, RUNTIME + "other.hgl": runtime("other", "")})
        self.assertEqual(r.check("a", "b")[0], 0)

    def test_siblings_on_a_shared_commit(self):
        # r22: both inherit `raised` from an unlanded commit; one edits it.
        r = self.repo
        r.head("topic", {ACCEPTED + "one.hgl": accepted("one", RAISED)})
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", "const fn raised(x: i64) -> i64 => x + 2\n")}, start="topic")
        r.head("b", {RUNTIME + "other.hgl": runtime("other", "")}, start="topic")
        code, out = r.check("a", "b")
        self.assertEqual(code, 0, out)

    def test_siblings_with_a_conflict_elsewhere(self):
        # r18: only the rule map conflicts; the HGL file merges to one `raised`.
        r = self.repo
        r.write("tests/conformance/rule-map.json", "{}\n")
        r.commit("map")
        r.head("topic", {ACCEPTED + "one.hgl": accepted("one", RAISED)})
        r.head("a", {
            ACCEPTED + "one.hgl": accepted("one", "const fn raised(x: i64) -> i64 => x + 2\n"),
            "tests/conformance/rule-map.json": '{"a": 1}\n',
        }, start="topic")
        r.head("b", {
            ACCEPTED + "two.hgl": accepted("two", "const fn helper() -> i64 => 1\n"),
            "tests/conformance/rule-map.json": '{"b": 1}\n',
        }, start="topic")
        code, out = r.check("a", "b")
        self.assertEqual(code, 0, out)

    def test_a_conflict_in_the_name_file_falls_back_to_text(self):
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", RAISED)})
        r.head("b", {ACCEPTED + "one.hgl": accepted("one", "const fn raised(x: i64) -> i64 => x + 2\n")})
        code, out = r.check("a", "b")
        self.assertEqual(code, 1, out)
        self.assertIn("a `one.hgl:3`, b `one.hgl:3`", out)

    def test_one_line_unnamed_context_clashes(self):
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", "test { " + RAISED.strip() + " }\n")})
        r.head("b", {ACCEPTED + "two.hgl": accepted("two", RAISED)})
        code, out = r.check("a", "b")
        self.assertEqual(code, 1, out)
        self.assertIn("a `one.hgl:3`, b `two.hgl:3`", out)

    def test_continued_header_clashes(self):
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", "const fn \\\nraised(x: i64) -> i64 => x\n")})
        r.head("b", {ACCEPTED + "two.hgl": accepted("two", RAISED)})
        code, out = r.check("a", "b")
        self.assertEqual(code, 1, out)
        self.assertIn("a `one.hgl:3`, b `two.hgl:3`", out)

    def test_const_parameters_are_no_constants(self):
        # Architect: `const factor` in two signatures binds no module name.
        r = self.repo
        r.head("a", {ACCEPTED + "a.hgl": accepted("a", (
            "fn scale_a(\n    value: f64,\n    const factor: f64,\n) -> f64 => value * factor\n"
        ))})
        r.head("b", {ACCEPTED + "b.hgl": accepted("b", (
            "fn scale_b(\n    value: f64,\n    const factor: f64,\n) -> f64 => value + factor\n"
            "const fn sized<\n    const N: i64,\n>() -> i64 => N\n"
        ))})
        r.head("c", {ACCEPTED + "c.hgl": accepted("c", "const fn other_sized<\n    const N: i64,\n>() -> i64 => N\n")})
        code, out = r.check("a", "b", "c")
        self.assertEqual(code, 0, out)

    def test_a_merged_head_is_skipped(self):
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", RAISED)})
        r.git("merge", "-q", "--ff-only", "a")
        r.head("b", {ACCEPTED + "two.hgl": accepted("two", "const fn lowered() -> i64 => 0\n")})
        self.assertEqual(r.check("a", "b")[0], 0)

    def test_pulls(self):
        r = self.repo
        a = r.head("a", {ACCEPTED + "one.hgl": accepted("one", RAISED)})
        b = r.head("b", {ACCEPTED + "two.hgl": accepted("two", RAISED)})
        r.git("update-ref", "refs/pull/450/head", a)
        r.git("update-ref", "refs/pull/454/head", b)
        code, out = r.check("--pulls")
        self.assertEqual(code, 1)
        self.assertIn("#450 `one.hgl:3`, #454 `two.hgl:3`", out)

    def test_unknown_revision(self):
        code, out = self.repo.check("no-such-branch")
        self.assertEqual(code, 2)
        self.assertIn("unknown revision 'no-such-branch'", out)

    def test_script_runs(self):
        r = self.repo
        r.head("a", {ACCEPTED + "one.hgl": accepted("one", RAISED)})
        r.head("b", {ACCEPTED + "two.hgl": accepted("two", RAISED)})
        done = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "-C", r.root, "--base", "main", "a", "b"],
            capture_output=True, text=True,
        )
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("`raised`", done.stdout)


def has_commits(*commits):
    for commit in commits:
        done = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "cat-file", "-e", f"{commit}^{{commit}}"],
            capture_output=True,
        )
        if done.returncode:
            return False
    return True


class RecordedHeads(unittest.TestCase):
    """#450 and #454 at the heads the issue names, when this clone has them."""

    @unittest.skipUnless(has_commits("71cf3f77", "92c9c408"), "heads not fetched")
    def test_issue_pair(self):
        base = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "merge-base", "71cf3f77", "92c9c408"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_case_names.main(
                ["-C", str(REPO_ROOT), "--base", base, "450=71cf3f77", "454=92c9c408"]
            )
        self.assertEqual(code, 1)
        self.assertIn(
            "| `raised` | `conformance.language.accepted` | "
            "#450 `assignment_places.hgl:222`, #454 `compound_assignment.hgl:112` |",
            out.getvalue(),
        )


if __name__ == "__main__":
    unittest.main()
