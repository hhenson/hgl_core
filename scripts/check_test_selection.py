#!/usr/bin/env python3
"""Check TST-15 test selection and reporting with `hgl test`.

HGL tests cannot inspect the test runner's own selection and reporting lines.
This harness runs `hgl test` with `--test-path` and `--rejections-only` on
three cases:

1. A passing rejection-only selection of `rejection_owners.hgl` (#557),
   asserting each selected case's outcome, kind, and identity, including the
   original file path and owner-start line of the declaration-owned case.
2. A failing rejection-only control with a mismatched `# expect-error` on a
   declaration-owned `const fn`, asserting non-zero exit, `FAILED` outcome,
   `rejection` kind, file path, and owner-start line.
3. A successful empty selection of a file with no rejection cases, asserting
   exit 0, zero cases, and the no-evidence notice.

Exit 0 when all three checks pass, 1 when one fails, and 2 on invalid options
or missing fixtures.
"""

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
REJECTION_OWNERS = Path("tests/conformance/language/rejected/rejection_owners.hgl")
EMPTY_SELECTION_FIXTURE = Path(
    "tests/conformance/language/accepted/documentation_comments.hgl"
)
OWNER_DECLARATION = "const fn flag_from_owner_count"

CASE_LINE = re.compile(r"^(passed|FAILED|not run)\s+(rejection|executable)\s+(.+)$")

FAILING_CONTROL_SOURCE = """\
module tst15.failing_control

const fn owner_count() -> i64 => 3

# expect-error(name, "name.unknown")
/** Mismatched expected error for the TST-15 failing control. */
const fn flag_from_owner_count() -> bool => owner_count()
"""


class FixtureError(Exception):
    pass


def find_declaration_line(path, prefix):
    """Return the 1-based line number of the declaration starting with `prefix`."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise FixtureError(f"cannot read {path}: {error}") from error
    for index, line in enumerate(lines, start=1):
        if line.startswith(prefix):
            return index
    raise FixtureError(f"{path}: declaration starting with {prefix!r} not found")


def parse_case_lines(output):
    """Return a list of (outcome, kind, identity) tuples from `hgl test` output."""
    rows = []
    for line in output.replace("\r\n", "\n").splitlines():
        match = CASE_LINE.match(line)
        if match:
            rows.append((match.group(1), match.group(2), match.group(3).strip()))
    return rows


def run_hgl_test(hgl, args, cwd):
    done = subprocess.run(
        [str(hgl), "test", *args],
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    combined = (done.stdout + "\n" + done.stderr).replace("\r\n", "\n")
    return done.returncode, done.stdout.replace("\r\n", "\n"), combined


def check_passing_rejection_only(hgl, repo_root):
    fixture = repo_root / REJECTION_OWNERS
    owner_line = find_declaration_line(fixture, OWNER_DECLARATION)
    rel = REJECTION_OWNERS.as_posix()
    rc, stdout, combined = run_hgl_test(
        hgl,
        ["hgl", "tests/conformance", "--test-path", rel, "--rejections-only"],
        repo_root,
    )
    problems = []
    if rc != 0:
        problems.append(f"expected exit 0, got {rc}")
    expected_rows = [
        ("passed", "rejection", f"{rel}:{owner_line} {OWNER_DECLARATION}"),
        ("passed", "rejection", "conformance.language.rejected::calling_a_rejected_function"),
        ("passed", "rejection", "conformance.language.rejected::two_strings_for_two_integers"),
    ]
    actual_rows = parse_case_lines(stdout)
    if actual_rows != expected_rows:
        problems.append(
            f"case rows mismatch:\n  expected: {expected_rows!r}\n  actual:   {actual_rows!r}"
        )
    lines = set(stdout.splitlines())
    if "rejection cases: 3 passed, 0 failed" not in lines:
        problems.append("missing summary: 'rejection cases: 3 passed, 0 failed'")
    if "executable cases: none selected" not in lines:
        problems.append("missing summary: 'executable cases: none selected'")
    if problems:
        problems.append("output:\n" + combined.strip())
    return problems


def check_failing_control(hgl, repo_root):
    with tempfile.TemporaryDirectory(prefix="tst15-selection-") as scratch:
        control_dir = Path(scratch).resolve()
        control_file = control_dir / "failing_control.hgl"
        control_file.write_text(FAILING_CONTROL_SOURCE, encoding="utf-8")
        owner_line = find_declaration_line(control_file, OWNER_DECLARATION)
        rc, stdout, combined = run_hgl_test(
            hgl,
            [
                "hgl",
                str(control_dir),
                "--test-path",
                str(control_file),
                "--rejections-only",
            ],
            repo_root,
        )
    problems = []
    if rc == 0:
        problems.append("expected non-zero exit for failing control, got 0")
    expected_rows = [
        ("FAILED", "rejection", f"{control_file}:{owner_line} {OWNER_DECLARATION}"),
    ]
    actual_rows = parse_case_lines(stdout)
    if actual_rows != expected_rows:
        problems.append(
            f"case rows mismatch:\n  expected: {expected_rows!r}\n  actual:   {actual_rows!r}"
        )
    lines = set(stdout.splitlines())
    if "rejection cases: 0 passed, 1 failed" not in lines:
        problems.append("missing summary: 'rejection cases: 0 passed, 1 failed'")
    if "executable cases: none selected" not in lines:
        problems.append("missing summary: 'executable cases: none selected'")
    if problems:
        problems.append("output:\n" + combined.strip())
    return problems


def check_empty_selection(hgl, repo_root):
    fixture = repo_root / EMPTY_SELECTION_FIXTURE
    if not fixture.is_file():
        raise FixtureError(f"missing fixture {fixture}")
    rel = EMPTY_SELECTION_FIXTURE.as_posix()
    rc, stdout, combined = run_hgl_test(
        hgl,
        ["hgl", "tests/conformance", "--test-path", rel, "--rejections-only"],
        repo_root,
    )
    problems = []
    if rc != 0:
        problems.append(f"expected exit 0 for empty selection, got {rc}")
    actual_rows = parse_case_lines(stdout)
    if actual_rows:
        problems.append(f"expected zero selected cases, got {actual_rows!r}")
    lines = set(stdout.splitlines())
    if "no case was selected: this run shows nothing" not in lines:
        problems.append("missing notice: 'no case was selected: this run shows nothing'")
    if "rejection cases: 0 passed, 0 failed" not in lines:
        problems.append("missing summary: 'rejection cases: 0 passed, 0 failed'")
    if "executable cases: 0 passed, 0 failed, 0 not run" not in lines:
        problems.append(
            "missing summary: 'executable cases: 0 passed, 0 failed, 0 not run'"
        )
    if problems:
        problems.append("output:\n" + combined.strip())
    return problems


def run_checks(hgl, repo_root):
    checks = (
        ("passing_rejection_only_selection", check_passing_rejection_only),
        ("failing_rejection_only_control", check_failing_control),
        ("empty_rejection_only_selection", check_empty_selection),
    )
    failed = 0
    for name, fn in checks:
        problems = fn(hgl, repo_root)
        if problems:
            failed += 1
            print(f"FAILED   {name}")
            for problem in problems:
                for line in problem.splitlines():
                    print(f"    {line}")
        else:
            print(f"passed   {name}")
    print(f"test selection checks: {len(checks) - failed} passed, {failed} failed")
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--hgl", required=True, help="the hgl compiler to run")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="core repository root (default: %(default)s)",
    )
    args = parser.parse_args(argv)
    try:
        return run_checks(args.hgl, args.repo_root.resolve())
    except FixtureError as error:
        print(f"check_test_selection: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
