#!/usr/bin/env python3
"""Tests for scripts/check_run_output.py (hgl_core#553).

Fake test executables stand in for the hgraph target's: each writes the
bytes a behaviour file gives for the case it is asked to run and records a
result as the target's do. The checks show that a changed expected line, a
dropped, reordered or redirected write, a line where silence is expected and
a failing case are each reported.
"""

import contextlib
import io
import json
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))
import check_run_output

FAKE_EXECUTABLE = f"""#!{sys.executable}
import json, sys
from pathlib import Path
results, name = sys.argv[1], sys.argv[2]
behaviour = json.loads((Path(__file__).parent / "behaviour.json").read_text())
case = behaviour.get(name)
with open(results, "w") as out:
    out.write("start 0\\n")
    if case is None:
        out.write("unloaded 0 the program has no test\\n")
        sys.exit(0)
    sys.stdout.write(case.get("stdout", ""))
    sys.stdout.flush()
    sys.stderr.write(case.get("stderr", ""))
    sys.stderr.flush()
    out.write("passed 0\\n" if case.get("passed", True) else "failed 0 7 assertion\\n")
"""

MODULE = "core_conformance"
NAME = "core_conformance::lines"
QUIET = "core_conformance::quiet"
EXPECTED = {
    NAME: {"stdout": ["first 4", "second 8"], "stderr": ["note"]},
    QUIET: {"stdout": [], "stderr": []},
}
CONFORMING = {
    NAME: {"stdout": "first 4\nsecond 8\n", "stderr": "note\n"},
    QUIET: {},
}


class RunOutputTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.keep = self.root / "keep"
        (self.keep / "bin").mkdir(parents=True)
        binary = self.keep / "bin" / f"test-{MODULE}"
        binary.write_text(FAKE_EXECUTABLE)
        binary.chmod(binary.stat().st_mode | stat.S_IXUSR)

    def tearDown(self):
        self.directory.cleanup()

    def run_check(self, behaviour, expected=EXPECTED, extra=()):
        (self.keep / "bin" / "behaviour.json").write_text(json.dumps(behaviour))
        path = self.root / "expected.json"
        path.write_text(json.dumps(expected))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            status = check_run_output.main(
                ["--no-build", "--keep", str(self.keep), "--expectations", str(path), *extra]
            )
        return status, out.getvalue()

    def changed(self, **streams):
        return {**CONFORMING, NAME: {**CONFORMING[NAME], **streams}}

    def test_conforming_lines_pass(self):
        status, out = self.run_check(CONFORMING)
        self.assertEqual(status, 0, out)
        self.assertIn("run output cases: 2 passed, 0 failed", out)

    def test_pair_allows_only_the_order_within_one_cycle(self):
        expected = {NAME: {"stdout": ["open", ["paid", "charge"], "close"], "stderr": []}}
        for lines, status in (
            ("open\npaid\ncharge\nclose\n", 0),
            ("open\ncharge\npaid\nclose\n", 0),
            ("paid\nopen\ncharge\nclose\n", 1),
            ("open\ncharge\ncharge\nclose\n", 1),
        ):
            with self.subTest(lines=lines):
                result, out = self.run_check({NAME: {"stdout": lines}}, expected)
                self.assertEqual(result, status, out)

    def test_a_line_that_holds_each_text_passes(self):
        for parts, line, status in (
            (["node", "12:00"], "warning: node at 12:00", 0),
            (["node", "12:00"], "warning: node", 1),
            (["node"], "", 1),
        ):
            with self.subTest(parts=parts, line=line):
                expected = {NAME: {"stdout": [], "stderr": [{"holds": parts}]}}
                written = {NAME: {"stderr": line and line + "\n"}}
                result, out = self.run_check(written, expected)
                self.assertEqual(result, status, out)

    def test_changed_expected_line_fails(self):
        expected = {**EXPECTED, NAME: {"stdout": ["first 4", "second 9"], "stderr": ["note"]}}
        status, out = self.run_check(CONFORMING, expected)
        self.assertEqual(status, 1, out)
        self.assertIn("FAILED   core_conformance::lines", out)
        self.assertIn("-second 9", out)
        self.assertIn("+second 8", out)

    def test_dropped_write_fails(self):
        status, out = self.run_check(self.changed(stdout="first 4\n"))
        self.assertEqual(status, 1, out)
        self.assertIn("-second 8", out)

    def test_reordered_lines_fail(self):
        status, out = self.run_check(self.changed(stdout="second 8\nfirst 4\n"))
        self.assertEqual(status, 1, out)

    def test_write_to_the_other_stream_fails(self):
        status, out = self.run_check(
            self.changed(stdout="first 4\n", stderr="note\nsecond 8\n")
        )
        self.assertEqual(status, 1, out)
        self.assertIn("expected stdout", out)
        self.assertIn("expected stderr", out)

    def test_missing_line_end_fails(self):
        status, out = self.run_check(self.changed(stdout="first 4\nsecond 8"))
        self.assertEqual(status, 1, out)

    def test_line_where_silence_is_expected_fails(self):
        status, out = self.run_check({**CONFORMING, QUIET: {"stdout": "value 1\n"}})
        self.assertEqual(status, 1, out)
        self.assertIn("FAILED   core_conformance::quiet", out)
        self.assertIn("+value 1", out)

    def test_failing_case_fails_with_its_lines(self):
        status, out = self.run_check({**CONFORMING, QUIET: {"passed": False}})
        self.assertEqual(status, 1, out)
        self.assertIn("did not pass: start 0 | failed 0 7 assertion", out)

    def test_unknown_case_fails(self):
        status, out = self.run_check({QUIET: {}})
        self.assertEqual(status, 1, out)
        self.assertIn("did not pass: start 0 | unloaded 0", out)

    def test_missing_executable_fails(self):
        expected = {"core_conformance.other::case": {"stdout": [], "stderr": []}}
        status, out = self.run_check(CONFORMING, expected)
        self.assertEqual(status, 1, out)
        self.assertIn("test-core_conformance-other", out)

    def test_malformed_expectations_are_rejected(self):
        for expected in (
            {},
            {"lines": {"stdout": [], "stderr": []}},
            {NAME: {"stdout": []}},
            {NAME: {"stdout": ["two\nlines"], "stderr": []}},
            {NAME: {"stdout": "first 4", "stderr": []}},
        ):
            with self.subTest(expected=expected):
                status, out = self.run_check(CONFORMING, expected)
                self.assertEqual(status, 2, out)

    def test_a_case_listed_twice_is_rejected(self):
        path = self.root / "expected.json"
        first = json.dumps({"stdout": ["first"], "stderr": []})
        second = json.dumps({"stdout": [], "stderr": []})
        for text, key in (
            (f'{{"m::a": {first}, "m::a": {second}}}', "m::a"),
            ('{"m::a": {"stdout": ["first"], "stdout": [], "stderr": []}}', "stdout"),
        ):
            with self.subTest(key=key):
                path.write_text(text)
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    status = check_run_output.main(
                        ["--no-build", "--keep", str(self.keep), "--expectations", str(path)]
                    )
                self.assertEqual(status, 2, out.getvalue())
                self.assertIn(f"repeated key '{key}'", out.getvalue())

    def test_build_selects_only_files_with_requested_cases(self):
        cases = [
            check_run_output.Case("core_conformance::writes_to_process_streams", MODULE, [], []),
            check_run_output.Case(
                "conformance.runtime::unused_charge_is_wired_out", "conformance.runtime", [], []
            ),
        ]
        with patch("check_run_output.subprocess.run") as run:
            with contextlib.redirect_stdout(io.StringIO()):
                check_run_output.build("hgl", self.keep, cases)
        command = run.call_args.args[0]
        self.assertEqual(
            command[2:command.index("--target")],
            [
                "hgl",
                "tests/core_conformance/output.hgl",
                "tests/conformance/runtime/unused_nodes.hgl",
            ],
        )
        self.assertNotIn("--test-path", command)
        selected = [command[i + 1] for i, arg in enumerate(command) if arg == "--test"]
        self.assertEqual(selected, [case.name for case in cases])

    def test_failing_build_fails(self):
        hgl = self.root / "hgl"
        hgl.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(1)\n")
        hgl.chmod(hgl.stat().st_mode | stat.S_IXUSR)
        (self.keep / "bin" / "behaviour.json").write_text(json.dumps(CONFORMING))
        path = self.root / "expected.json"
        path.write_text(json.dumps(EXPECTED))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            status = check_run_output.main(
                ["--hgl", str(hgl), "--keep", str(self.keep), "--expectations", str(path)]
            )
        self.assertEqual(status, 1, out.getvalue())
        self.assertIn("hgl test exited 1", out.getvalue())

    def test_repository_expectations_load(self):
        cases = check_run_output.load_expectations(REPO_ROOT / check_run_output.EXPECTATIONS)
        self.assertTrue(cases)
        sources = "".join(
            path.read_text(encoding="utf-8")
            for root in (check_run_output.TEST_ROOT, check_run_output.RUNTIME_ROOT)
            for path in (REPO_ROOT / root).glob("*.hgl")
        )
        for case in cases:
            with self.subTest(case=case.name):
                test = case.name.split("::", 1)[1]
                self.assertRegex(sources, rf"(?m)^test {test} \{{")

    def test_dropped_wake_line_allows_a_specialized_node_name(self):
        # A build with more modules can add a suffix such as [test_candidates_25_] to the name.
        name = "conformance.runtime::a_wall_clock_wake_at_evaluation_time_is_warned_of"
        cases = check_run_output.load_expectations(REPO_ROOT / check_run_output.EXPECTATIONS)
        groups = next(case.stdout for case in cases if case.name == name)
        node = "conformance.runtime::wall_clock_wake_now"
        time = "1970-01-01T00:00:00.000001Z"
        dropped = "[warning] Dropped wake requested by {} for {} at or before the evaluation time"
        for text, holds in (
            (dropped.format(node, time), True),
            (dropped.format(node + "[test_candidates_25_]", time), True),
            (dropped.format("conformance.runtime::other", time), False),
            (dropped.format(node, "1970-01-01T00:00:00.000002Z"), False),
            (f"[warning] Late wake requested by {node} for {time}", False),
        ):
            with self.subTest(text=text):
                line = f"[2027-01-02 01:38:30.329] [hgraph] {text}\n".encode()
                self.assertEqual(check_run_output.compare(groups, line)[0], holds)

    def test_real_time_dropped_wake_names_the_time_asked_for(self):
        name = "conformance.runtime.realtime::a_wall_clock_wake_at_evaluation_time_is_dropped"
        cases = check_run_output.load_expectations(
            REPO_ROOT / check_run_output.REALTIME_EXPECTATIONS
        )
        groups = next(case.stdout for case in cases if case.name == name)
        asked = "2027-01-02T01:38:30.329123Z"
        for logged, holds in (
            (asked, True),
            ("2027-01-02T01:38:30.329124Z", False),
            ("Z", False),
            (f"2027-01-02T01:38:30.329124Z (now {asked})", False),
            (f"2027-01-02T01:38:30.329124Z, asked at {asked},", False),
        ):
            with self.subTest(logged=logged):
                written = (
                    f"{asked}\n[2027-01-02 01:38:30.329] [hgraph] [warning] Dropped wake "
                    f"requested by conformance.runtime.realtime::again for {logged} "
                    "at or before the evaluation time\n"
                ).encode()
                self.assertEqual(check_run_output.compare(groups, written)[0], holds)

    def test_a_held_line_has_to_come_before(self):
        for number in (0, 2, True, "1"):
            with self.subTest(number=number):
                with self.assertRaises(check_run_output.ExpectationError):
                    check_run_output.stream_groups(["first", {"holds": [[{"line": number}]]}])

    def test_output_equal_to_the_placeholder_still_fails(self):
        for lines, written in (
            (["", {"holds": [[{"line": 1}]]}], "\n<a line that holds >\n"),
            ([{"holds": ["a", "b"]}], "<a line that holds a, b"),
        ):
            with self.subTest(written=written):
                result, out = self.run_check(
                    {NAME: {"stdout": written}}, {NAME: {"stdout": lines, "stderr": []}}
                )
                self.assertEqual(result, 1, out)
        self.assertFalse(check_run_output.compare(
            check_run_output.stream_groups(["", {"holds": [[{"line": 1}]]}]),
            b"\n<a line that holds >\n",
        )[0])

    def test_real_time_expectations_name_every_case_of_the_tier(self):
        cases = check_run_output.load_expectations(
            REPO_ROOT / check_run_output.REALTIME_EXPECTATIONS
        )
        sources = check_run_output.test_sources(cases)
        self.assertTrue(sources)
        tier = sorted((REPO_ROOT / check_run_output.REALTIME_ROOT).glob("*.hgl"))
        self.assertEqual(sources, [path.relative_to(REPO_ROOT) for path in tier])
        declared = re.findall(
            r"(?m)^integration_test (\w+)", "".join(p.read_text(encoding="utf-8") for p in tier)
        )
        self.assertCountEqual([case.name.split("::", 1)[1] for case in cases], declared)


if __name__ == "__main__":
    unittest.main()
