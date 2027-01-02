#!/usr/bin/env python3
"""Compare what conformance cases write to the process streams.

Core's tests cannot read the process streams, so a case that writes through
`write` or `debug_print` asserts its publications and describes its lines in
prose. This harness captures those lines outside the program and compares
them byte for byte with `tests/core_conformance/run_output.json`, which maps a
case's full name to the lines it writes to stdout and to stderr, each line
ended by one newline. An empty list asserts that nothing is written.
A pair of lines in an inner list may appear in either order.
`{"holds": [TEXT, ...]}` stands for one line that holds each text, for a log
record whose form is the target's. A list in place of a TEXT is one
text joined from its items, where `{"line": N}` is the stream's Nth line, counted
from 1, which has to come before: a case prints an instant that no file can know
and the record has to name it there. The real-time tier has a file of its own,
`tests/conformance/runtime/realtime/run_output.json`, given by `--expectations`.

The harness builds the listed cases with `hgl test --target hgraph --keep DIR`
and then runs each case alone in its own process through the target's test
executable, `DIR/bin/test-<module, dots as dashes> RESULTS NAME`, whose
streams are the program's (hgl-compiler docs/architecture/hgraph.md). The
case must also pass there. The environment must name the hgraph SDK as for
`hgl test`.

Exit 0 when every case passes and writes its lines, 1 when one does not or
`hgl test` fails, and 2 when the expectations or the options are wrong.
"""

import argparse
import difflib
import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from check_conformance import blank_noncode, declarations, module_name

REPO_ROOT = Path(__file__).resolve().parent.parent
EXPECTATIONS = Path("tests/core_conformance/run_output.json")
TEST_ROOT = Path("tests/core_conformance")
RUNTIME_ROOT = Path("tests/conformance/runtime")
REALTIME_ROOT = RUNTIME_ROOT / "realtime"
REALTIME_EXPECTATIONS = REALTIME_ROOT / "run_output.json"
STREAMS = ("stdout", "stderr")
CASE_TIMEOUT = 120


class ExpectationError(Exception):
    pass


@dataclass
class Case:
    name: str
    module: str
    stdout: list
    stderr: list


@dataclass
class Holds:
    parts: list


def held_part(part, before):
    """The pieces of one text: bytes, or the number of one of the `before` earlier lines."""
    pieces = []
    for item in part if isinstance(part, list) and part else [part]:
        number = item.get("line") if isinstance(item, dict) and set(item) == {"line"} else None
        if isinstance(item, str) and item and "\n" not in item:
            pieces.append(item.encode("utf-8"))
        elif isinstance(part, list) and type(number) is int and 1 <= number <= before:
            pieces.append(number)
        else:
            raise ExpectationError('expected a text, or a list of texts and {"line": N}')
    return pieces


def stream_groups(lines):
    groups = []
    before = 0
    for item in lines:
        if isinstance(item, dict):
            parts = item.get("holds")
            if set(item) != {"holds"} or not isinstance(parts, list) or not parts:
                raise ExpectationError('expected {"holds": [text, ...]}')
            groups.append(Holds([held_part(part, before) for part in parts]))
            before += 1
            continue
        if isinstance(item, str):
            item = [item]
        elif not isinstance(item, list) or len(item) != 2:
            raise ExpectationError("expected a line or a pair of lines")
        if not all(
            isinstance(line, str) and "\n" not in line and "\r" not in line
            for line in item
        ):
            raise ExpectationError("expected single lines")
        groups.append([(line + "\n").encode("utf-8") for line in item])
        before += len(item)
    return groups


def compare(groups, actual):
    """Return whether `actual` conforms, and the bytes to show as expected in a diff."""
    # Match a pair in its observed order only at its own position.
    expected = bytearray()
    held = True
    for group in groups:
        if isinstance(group, Holds):
            line, end, _ = actual[len(expected):].partition(b"\n")
            earlier = expected.split(b"\n")
            pieces = [
                [earlier[p - 1] if isinstance(p, int) else p for p in part] for part in group.parts
            ]
            parts = [b"".join(part) for part in pieces]
            # An empty earlier line names nothing that a record could hold.
            if end and all(map(all, pieces)) and all(part in line for part in parts):
                expected.extend(line + end)
            else:
                held = False
                expected.extend(b"<a line that holds " + b", ".join(parts) + b">\n")
        elif len(group) == 2 and actual.startswith(group[1] + group[0], len(expected)):
            expected.extend(group[1] + group[0])
        else:
            expected.extend(b"".join(group))
    return held and expected == actual, bytes(expected)


def unique_keys(pairs):
    """A JSON object, refusing the repeated key that `json` would resolve to its last value."""
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"repeated key {key!r}")
        data[key] = value
    return data


def load_expectations(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    except (OSError, ValueError) as error:
        raise ExpectationError(f"cannot read {path}: {error}") from error
    if not isinstance(data, dict) or not data:
        raise ExpectationError(f"{path}: expected an object of cases")
    cases = []
    for name, streams in data.items():
        module, sep, test = name.partition("::")
        if not sep or not module or not test or "::" in test:
            raise ExpectationError(f"{path}: {name!r} is not module::test")
        if not isinstance(streams, dict) or set(streams) != set(STREAMS):
            raise ExpectationError(f"{path}: {name} must give exactly stdout and stderr")
        for stream in STREAMS:
            lines = streams[stream]
            if not isinstance(lines, list):
                raise ExpectationError(f"{name}: {stream} must be a list of lines")
        cases.append(
            Case(name, module, stream_groups(streams["stdout"]), stream_groups(streams["stderr"]))
        )
    return cases


def executable(keep, module):
    return Path(keep) / "bin" / ("test-" + module.replace(".", "-"))


def test_sources(cases):
    """Only link modules that own a listed test, including named parts."""
    wanted = {case.name for case in cases}
    sources = []
    for root in (TEST_ROOT, RUNTIME_ROOT, REALTIME_ROOT):
        for path in sorted((REPO_ROOT / root).glob("*.hgl")):
            text = path.read_text(encoding="utf-8")
            module = module_name(text, path)
            if any(
                item.kind in {"test", "integration_test"} and f"{module}::{item.name}" in wanted
                for item in declarations(text, blank_noncode(text))
            ):
                sources.append(path.relative_to(REPO_ROOT))
    return sources


def build(hgl, keep, cases):
    command = [
        str(hgl), "test", "hgl", *map(str, test_sources(cases)),
        "--target", "hgraph",
        "--keep", str(keep),
    ]
    for case in cases:
        command += ["--test", case.name]
    print("$ " + " ".join(command), flush=True)
    return subprocess.run(command, cwd=REPO_ROOT).returncode


def diff(stream, expected, actual):
    lines = difflib.unified_diff(
        expected.decode("utf-8", "replace").splitlines(keepends=True),
        actual.decode("utf-8", "replace").splitlines(keepends=True),
        f"expected {stream}",
        f"actual {stream}",
    )
    text = "".join(lines)
    if expected != actual and not text:
        text = f"{stream} differs in bytes: expected {expected!r}, got {actual!r}\n"
    return text


def run_case(keep, case, scratch):
    """Return a list of problems with one case; empty when it conforms."""
    binary = executable(keep, case.module)
    if not binary.is_file():
        return [f"no test executable {binary}"]
    results = Path(scratch) / "results.txt"
    results.unlink(missing_ok=True)
    try:
        done = subprocess.run(
            [str(binary), str(results), case.name],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=CASE_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return [f"did not end within {CASE_TIMEOUT}s"]
    problems = []
    if done.returncode != 0:
        problems.append(f"exit status {done.returncode}")
    try:
        recorded = results.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        recorded = [f"<no results: {error}>"]
    if recorded != ["start 0", "passed 0"]:
        problems.append("did not pass: " + " | ".join(recorded))
    for stream, groups, actual in (
        ("stdout", case.stdout, done.stdout),
        ("stderr", case.stderr, done.stderr),
    ):
        conforms, expected = compare(groups, actual)
        if not conforms:
            problems.append(
                diff(stream, expected, actual).rstrip("\n")
                or f"{stream} has a line without a text that it has to hold"
            )
    return problems


def check(keep, cases):
    failed = 0
    with tempfile.TemporaryDirectory(prefix="run-output-") as scratch:
        for case in cases:
            problems = run_case(keep, case, scratch)
            if problems:
                failed += 1
                print(f"FAILED   {case.name}")
                for problem in problems:
                    for line in problem.splitlines():
                        print(f"    {line}")
            else:
                print(f"passed   {case.name}")
    print(f"run output cases: {len(cases) - failed} passed, {failed} failed")
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--hgl", help="the hgl compiler to build with")
    parser.add_argument(
        "--keep",
        help="build directory to keep and reuse (default: a temporary directory)",
    )
    parser.add_argument(
        "--expectations",
        default=str(REPO_ROOT / EXPECTATIONS),
        help="case-to-lines file (default: %(default)s)",
    )
    parser.add_argument(
        "--no-build",
        action="store_true",
        help="run the executables already in --keep without building",
    )
    args = parser.parse_args(argv)
    try:
        cases = load_expectations(args.expectations)
    except ExpectationError as error:
        print(f"check_run_output: {error}", file=sys.stderr)
        return 2
    if args.no_build and not args.keep:
        print("check_run_output: --no-build needs --keep", file=sys.stderr)
        return 2
    if not args.no_build and not args.hgl:
        print("check_run_output: --hgl is required to build", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="run-output-build-") as default_keep:
        keep = Path(args.keep or default_keep).resolve()
        status = 0 if args.no_build else build(args.hgl, keep, cases)
        result = check(keep, cases)
        if status != 0:
            # A case that fails or does not build is also reported above.
            print(f"check_run_output: hgl test exited {status}", file=sys.stderr)
            return 1
        return result


if __name__ == "__main__":
    sys.exit(main())
