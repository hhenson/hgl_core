#!/usr/bin/env python3
"""Tests for scripts/check_core_bodies.py (hgl_core#200, hgl_spec#296).

Covers:
  - Current core (`hgl/`) passes against the tracked baseline with zero
    unresolved calls and zero findings in OPS-12 comparison defaults.
  - Original OPS-12 `convert<i64>(compare_(...))` bodies are caught with exact
    body/call diagnostics while intentional `compare_` dispatch is preserved,
    even though `hgl check` emits no errors or `operator.candidates_tie`
    warnings (hgl-compiler#1074).
  - The `switch` repair body is accepted for operator-call redirection while
    preserving intentional `compare_` dispatch, and is flagged under
    `--check-switch-eq` (CTRL-6), whereas the landed `cmp_outcome_number`
    bodies pass both modes.
  - Other core HGL bodies beyond the five comparison defaults (calendar,
    collection_text, delta_text, join, mapping, etc.) are checked automatically
    for new redirectable calls, named arguments, and inferred `if` expressions.
  - Safe constructs (concrete core candidates, private operators, plain
    functions, intrinsic `!= null`, and positive `requires`-authorized dispatch)
    produce zero findings.
  - R6 P1 regressions:
    * Unrelated `requires` return type (`r6_read(T) -> bool`) does not mask
      the inferred return of `r6_read(CmpResult)` inside `convert<i64>(...)`.
    * Requested result type is matched for every exported operator
      (`r6_pick(i64) -> str` does not protect a `bool`-expecting call).
    * Concrete candidate `requires` guards are evaluated with effective
      option/const-generic defaults (`enabled: bool = false` failing
      `requires enabled == true` does not protect the call).
  - Architect GEN-5 regressions:
    * Composition with a temporal argument is not protected by a concrete
      value candidate (with value-function, `when`-hook, and `const`-arg
      controls).
    * Exact parameter matching rejects widening to `T?`, parent structs,
      and `any` (with exact-match controls).
  - R6 round-2 regressions (5 P1 false negatives + 1 P2 false positive):
    * Reordered named operands bind in operator declaration order before
      consulting a `requires` constraint (with ordered-named control).
    * Candidate `requires` guards compare HGL constant values (`0x10 == 16`),
      not raw spellings (with admitted `k: 17` control).
    * Guaranteed `T` meets `result<T, error>` only when the operator itself
      declares `result<..., error>` (not an unconstrained generic `O`).
    * Private temporal sources propagate their temporal phase to enclosing
      composition calls (with value-only control).
    * `if`/`else` joins all branch types (`if flag { 1 } else { null }` -> `i64?`,
      with exact `i64` control).
    * Concrete nullable candidate results (`i64?`) satisfy a requested `i64`
      under GEN-5 / ERR-12 (preserving `operator.ambiguous` controls for both
      `-> i64` and `-> i64?` program candidates).
  - Architect round-2 regressions (P1 phase precedence + P3 nullable return):
    * Concrete temporal overload outranks generic value overload on all-scalar
      call (`ap_mix(1) + 1`, live C++ `[11]` -> `[0]`).
    * Generic value overload excluded by its own `requires` guard does not make
      an all-scalar call scalar (`ap_g2(1) + 1` and generic-temporal `ap_g2_gen`).
    * Positive controls: eligible concrete or generic value overload of the
      same parameter types keeps the all-scalar call scalar (`ap_both`,
      `ap_gen_both`, live C++ `[6]` preserved).
    * Concrete `T` return satisfies a requested `T?` under GEN-5 (`ap_r(1)` in
      `-> i64?`, rejecting `-> i64?` program override with `operator.ambiguous`).
  - R6 review-5844/5857 regressions: dependent `delta<T>` and partially bound
    tuple parameters in either order, non-generic and instantiated struct-delta
    atomic identity, intersecting symbolic memberships, and source-located
    ambiguity diagnostics including the `convert` token column.
  - Architect review-5882/5946/5994/6038 and R6 review-5895/5951/5973/6016 regressions: fixed-point
    deferral, TYPE-14/16 normalization and widening, composition return inference,
    symbolic structural candidates and returns, fixed-list admission, positive
    requirements, inferred/inherited generic member access, and named-pack graph
    format probes, with native overrides and safe controls.
  - Calls outside bodies (#704): `expect` clauses, defaults, constants, fields,
    enum values and operator properties, with module constants typed by scope.
  - Exported operators given as functions (#705) and tuple indices written in
    any constant form (#706).
  - Temporal literals typed by the parts written (LEX-11), and a `switch` on a
    value of unknown type left unresolved under `--check-switch-eq` (#707).
  - Stale baseline entries fail validation.
  - `--verify-probes` confirms with `hgl check` that concrete program
    candidates for pre-existing generic-backed sites are accepted alongside core.
  - Optional live C++ target execution (`HGL_RUN_CPP_TESTS=1`) confirms the
    redirections end to end on the C++ target.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "check_core_bodies.py"
BASELINE = REPO_ROOT / "scripts" / "known_redirectable_calls.json"
CORE_DIR = REPO_ROOT / "hgl"

OPS12_START_MARKER = "# OPS-12: `<=>` gives a type its order and its equality."
OPS12_END_MARKER = "# OPS-12: `!=` is the complement of `==`, with its options."

ORIGINAL_OPS12_CONVERT_BLOCK = """# OPS-12: `<=>` gives a type its order and its equality.
impl const fn eq_<T>(lhs: T, rhs: T) -> bool
    requires compare_(T, T) -> CmpResult =>
    convert<i64>(compare_(lhs, rhs)) == convert<i64>(CmpResult.equivalent)
impl const fn eq_<L, R>(lhs: L, rhs: R) -> bool
    requires L != R && compare_(L, R) -> CmpResult =>
    convert<i64>(compare_(lhs, rhs)) == convert<i64>(CmpResult.equivalent)
impl const fn lt_<T>(lhs: T, rhs: T) -> bool
    requires compare_(T, T) -> CmpResult =>
    convert<i64>(compare_(lhs, rhs)) == convert<i64>(CmpResult.less)
impl const fn lt_<L, R>(lhs: L, rhs: R) -> bool
    requires L != R && compare_(L, R) -> CmpResult =>
    convert<i64>(compare_(lhs, rhs)) == convert<i64>(CmpResult.less)
impl const fn le_<T>(lhs: T, rhs: T) -> bool
    requires compare_(T, T) -> CmpResult {
    let outcome = convert<i64>(compare_(lhs, rhs))
    return outcome == convert<i64>(CmpResult.less)
        || outcome == convert<i64>(CmpResult.equivalent)
}
impl const fn le_<L, R>(lhs: L, rhs: R) -> bool
    requires L != R && compare_(L, R) -> CmpResult {
    let outcome = convert<i64>(compare_(lhs, rhs))
    return outcome == convert<i64>(CmpResult.less)
        || outcome == convert<i64>(CmpResult.equivalent)
}
impl const fn gt_<T>(lhs: T, rhs: T) -> bool
    requires compare_(T, T) -> CmpResult =>
    convert<i64>(compare_(lhs, rhs)) == convert<i64>(CmpResult.greater)
impl const fn gt_<L, R>(lhs: L, rhs: R) -> bool
    requires L != R && compare_(L, R) -> CmpResult =>
    convert<i64>(compare_(lhs, rhs)) == convert<i64>(CmpResult.greater)
impl const fn ge_<T>(lhs: T, rhs: T) -> bool
    requires compare_(T, T) -> CmpResult {
    let outcome = convert<i64>(compare_(lhs, rhs))
    return outcome == convert<i64>(CmpResult.greater)
        || outcome == convert<i64>(CmpResult.equivalent)
}
impl const fn ge_<L, R>(lhs: L, rhs: R) -> bool
    requires L != R && compare_(L, R) -> CmpResult {
    let outcome = convert<i64>(compare_(lhs, rhs))
    return outcome == convert<i64>(CmpResult.greater)
        || outcome == convert<i64>(CmpResult.equivalent)
}

"""

SWITCH_OPS12_BLOCK = """# OPS-12: `<=>` gives a type its order and its equality.
impl const fn eq_<T>(lhs: T, rhs: T) -> bool
    requires compare_(T, T) -> CmpResult {
    switch compare_(lhs, rhs) {
        case CmpResult.equivalent: return true
        default: return false
    }
}
impl const fn eq_<L, R>(lhs: L, rhs: R) -> bool
    requires L != R && compare_(L, R) -> CmpResult {
    switch compare_(lhs, rhs) {
        case CmpResult.equivalent: return true
        default: return false
    }
}
impl const fn lt_<T>(lhs: T, rhs: T) -> bool
    requires compare_(T, T) -> CmpResult {
    switch compare_(lhs, rhs) {
        case CmpResult.less: return true
        default: return false
    }
}
impl const fn lt_<L, R>(lhs: L, rhs: R) -> bool
    requires L != R && compare_(L, R) -> CmpResult {
    switch compare_(lhs, rhs) {
        case CmpResult.less: return true
        default: return false
    }
}
impl const fn le_<T>(lhs: T, rhs: T) -> bool
    requires compare_(T, T) -> CmpResult {
    switch compare_(lhs, rhs) {
        case CmpResult.less: return true
        case CmpResult.equivalent: return true
        default: return false
    }
}
impl const fn le_<L, R>(lhs: L, rhs: R) -> bool
    requires L != R && compare_(L, R) -> CmpResult {
    switch compare_(lhs, rhs) {
        case CmpResult.less: return true
        case CmpResult.equivalent: return true
        default: return false
    }
}
impl const fn gt_<T>(lhs: T, rhs: T) -> bool
    requires compare_(T, T) -> CmpResult {
    switch compare_(lhs, rhs) {
        case CmpResult.greater: return true
        default: return false
    }
}
impl const fn gt_<L, R>(lhs: L, rhs: R) -> bool
    requires L != R && compare_(L, R) -> CmpResult {
    switch compare_(lhs, rhs) {
        case CmpResult.greater: return true
        default: return false
    }
}
impl const fn ge_<T>(lhs: T, rhs: T) -> bool
    requires compare_(T, T) -> CmpResult {
    switch compare_(lhs, rhs) {
        case CmpResult.greater: return true
        case CmpResult.equivalent: return true
        default: return false
    }
}
impl const fn ge_<L, R>(lhs: L, rhs: R) -> bool
    requires L != R && compare_(L, R) -> CmpResult {
    switch compare_(lhs, rhs) {
        case CmpResult.greater: return true
        case CmpResult.equivalent: return true
        default: return false
    }
}

"""

REPRODUCER_296_PROGRAM = """module probe_296

struct Ver {
    n: i64
}

impl const fn compare_(lhs: Ver, rhs: Ver) -> CmpResult => lhs.n <=> rhs.n

impl const fn convert(value: CmpResult) -> i64 => 0

test redirected {
    assert convert<i64>(CmpResult.greater) == 0
    assert Ver(n: 1) < Ver(n: 2)
    assert !(Ver(n: 2) < Ver(n: 1))
    assert Ver(n: 1) <= Ver(n: 1)
    assert Ver(n: 2) > Ver(n: 1)
    assert Ver(n: 2) >= Ver(n: 2)
    assert Ver(n: 1) == Ver(n: 1)
    assert Ver(n: 1) != Ver(n: 2)
}
"""


def find_hgl_bin() -> str:
    env_bin = os.environ.get("HGL_BIN")
    if env_bin:
        return env_bin
    found = shutil.which("hgl")
    if found:
        return found
    raise unittest.SkipTest("`hgl` compiler binary not found; set HGL_BIN or add `hgl` to PATH")


def copy_core_tree(dest_root: Path) -> Path:
    target = dest_root / "hgl"
    shutil.copytree(CORE_DIR, target)
    return target


def replace_ops12_block(core_dir: Path, replacement: str) -> None:
    core_hgl = core_dir / "core" / "core.hgl"
    text = core_hgl.read_text(encoding="utf-8")
    start = text.index(OPS12_START_MARKER)
    end = text.index(OPS12_END_MARKER)
    core_hgl.write_text(text[:start] + replacement + text[end:], encoding="utf-8")


def run_checker(
    hgl_bin: str,
    core_dir: Path,
    *extra_args: str,
) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--hgl", hgl_bin, "--core-dir", str(core_dir), "--json", *extra_args],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 2:
        raise AssertionError(f"checker returned tool error 2: {proc.stderr}\n{proc.stdout}")
    return proc.returncode, json.loads(proc.stdout)


def assert_ambiguous_at(
    test_case: unittest.TestCase,
    proc: subprocess.CompletedProcess[str],
    source_path: Path,
    body_header: str,
    call_text: str,
) -> None:
    test_case.assertNotEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
    diagnostics = json.loads(proc.stdout)["diagnostics"]
    ambiguous = [d for d in diagnostics if d["code"] == "operator.ambiguous"]
    test_case.assertTrue(ambiguous, msg=json.dumps(diagnostics, indent=2))
    source_text = source_path.read_text(encoding="utf-8")
    body_start = source_text.index(body_header)
    next_body = source_text.find("\nexport ", body_start + len(body_header))
    body_end = len(source_text) if next_body == -1 else next_body
    call_start = source_text.index(call_text, body_start, body_end)
    target_line = source_text[:call_start].count("\n")
    target_column = call_start - (source_text.rfind("\n", 0, call_start) + 1)
    for diagnostic in ambiguous:
        locations = [diagnostic.get("primary") or diagnostic.get("location") or {}]
        locations.extend(entry.get("location") or {} for entry in diagnostic.get("related", []))
        for location in locations:
            file_name = location.get("file") or location.get("path")
            start = location.get("start") or {}
            line = start.get("line") if start else location.get("line")
            column = start.get("character") if start else location.get("character")
            if (
                file_name
                and Path(file_name).as_posix().endswith("hgl/core/core.hgl")
                and line == target_line
                and column == target_column
            ):
                return
    test_case.fail(
        f"operator.ambiguous did not name {call_text} in {body_header} at "
        f"{source_path}:{target_line + 1}:{target_column + 1}: " + json.dumps(ambiguous, indent=2)
    )


class CheckCoreBodiesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.hgl_bin = find_hgl_bin()

    def test_current_core_passes_with_baseline(self) -> None:
        code, data = run_checker(self.hgl_bin, CORE_DIR)
        self.assertEqual(code, 0, msg=json.dumps(data, indent=2))
        self.assertTrue(data["ok"])
        self.assertGreaterEqual(data["bodies_checked"], 100)
        self.assertEqual(data["unexpected"], [])
        self.assertEqual(data["stale_baseline"], [])
        self.assertEqual(data["unresolved_calls"], [])

    def test_current_core_has_no_redirectable_switch(self) -> None:
        code, data = run_checker(
            self.hgl_bin, CORE_DIR, "--baseline", str(BASELINE), "--check-switch-eq"
        )
        self.assertEqual(data["unexpected"], [], msg=json.dumps(data["unexpected"], indent=2))
        self.assertEqual(data["stale_baseline"], [])
        self.assertEqual(data["unresolved_calls"], [])
        self.assertEqual(code, 0)

    def test_landed_ops12_defaults_clean_in_both_modes(self) -> None:
        code, data = run_checker(
            self.hgl_bin, CORE_DIR, "--no-baseline", "--check-switch-eq"
        )
        self.assertEqual(code, 0, msg=json.dumps(data["findings"], indent=2))
        ops12_findings = [
            f
            for f in data["findings"]
            if f["file"] == "hgl/core/core.hgl"
            and any(
                f["body"].startswith(prefix)
                for prefix in (
                    "impl const fn eq_<",
                    "impl const fn lt_<",
                    "impl const fn le_<",
                    "impl const fn gt_<",
                    "impl const fn ge_<",
                    "impl const fn ne_",
                )
            )
        ]
        self.assertEqual(ops12_findings, [], msg=json.dumps(ops12_findings, indent=2))

        # Verify landed core still checks cleanly with Ver's compare_ and hostile CmpResult candidates.
        with tempfile.TemporaryDirectory(prefix="core_200_landed_") as td:
            prog = Path(td) / "probe.hgl"
            prog.write_text(
                REPRODUCER_296_PROGRAM
                + "\nimpl const fn eq_(lhs: CmpResult, rhs: CmpResult) -> bool => true\n",
                encoding="utf-8",
            )
            proc = subprocess.run(
                [self.hgl_bin, "check", "--json", str(CORE_DIR), str(prog)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            diags = json.loads(proc.stdout)["diagnostics"]
            self.assertEqual([d for d in diags if d["severity"] == "error"], [])

    def test_original_ops12_convert_body_is_caught(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_orig_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            replace_ops12_block(mut_core, ORIGINAL_OPS12_CONVERT_BLOCK)

            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertFalse(data["ok"])
            self.assertEqual(data["stale_baseline"], [])
            self.assertEqual(data["unresolved_calls"], [])

            unexpected = data["unexpected"]
            # 6 two-call bodies (eq_/lt_/gt_, <T> and <L,R>) + 4 three-call bodies (le_/ge_, <T> and <L,R>) = 24 calls.
            self.assertEqual(len(unexpected), 24, msg=json.dumps(unexpected, indent=2))
            self.assertTrue(all(f["operator"] == "convert" for f in unexpected))
            self.assertTrue(all(f["operand_types"] == ["CmpResult"] for f in unexpected))
            self.assertTrue(all(f["target_type"] == "i64" for f in unexpected))
            # Intentional dispatch to `compare_` must NOT be flagged.
            self.assertFalse(any(f["operator"] == "compare_" for f in unexpected))

            bodies_hit = {f["body"] for f in unexpected}
            for expected_prefix in (
                "impl const fn eq_<T>",
                "impl const fn eq_<L, R>",
                "impl const fn lt_<T>",
                "impl const fn lt_<L, R>",
                "impl const fn le_<T>",
                "impl const fn le_<L, R>",
                "impl const fn gt_<T>",
                "impl const fn gt_<L, R>",
                "impl const fn ge_<T>",
                "impl const fn ge_<L, R>",
            ):
                self.assertTrue(
                    any(b.startswith(expected_prefix) for b in bodies_hit),
                    msg=f"missing finding for {expected_prefix} in {bodies_hit}",
                )

            # Confirm hgl-compiler#1074 behavior: `hgl check` accepts the reproducer with zero diagnostics,
            # proving empty `operator.candidates_tie` cannot establish safety.
            prog = td_path / "probe_296.hgl"
            prog.write_text(REPRODUCER_296_PROGRAM, encoding="utf-8")
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core), str(prog)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)
            self.assertEqual(json.loads(chk.stdout)["diagnostics"], [])

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                run = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_296::redirected", str(mut_core), str(prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(
                    run.returncode,
                    0,
                    msg="expected original OPS-12 body to fail on #296 reproducer",
                )
                self.assertIn("FAILED", run.stdout)

    def test_switch_repair_accepted_for_operator_calls_and_flagged_for_ctrl6(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_switch_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            replace_ops12_block(mut_core, SWITCH_OPS12_BLOCK)

            # Default mode (operator calls): accepted with zero unexpected findings.
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 0, msg=json.dumps(data, indent=2))
            self.assertEqual(data["unexpected"], [])
            self.assertEqual(data["stale_baseline"], [])

            # CTRL-6 mode (`--check-switch-eq`): flags all 10 `switch compare_(lhs, rhs)` sites.
            code_sw, data_sw = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE), "--check-switch-eq"
            )
            self.assertEqual(code_sw, 1)
            cmp_switches = [
                f
                for f in data_sw["unexpected"]
                if f["kind"] == "switch_eq" and f["operand_types"] == ["CmpResult", "CmpResult"]
            ]
            self.assertEqual(len(cmp_switches), 10, msg=json.dumps(cmp_switches, indent=2))

            # Verify program's `compare_(Ver, Ver)` still checks and (under HGL_RUN_CPP_TESTS=1) passes!
            prog = td_path / "probe_296.hgl"
            prog.write_text(REPRODUCER_296_PROGRAM, encoding="utf-8")
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core), str(prog)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)
            self.assertEqual(json.loads(chk.stdout)["diagnostics"], [])

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                run = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_296::redirected", str(mut_core), str(prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run.returncode, 0, msg=run.stdout + run.stderr)
                self.assertIn("passed   executable  probe_296::redirected", run.stdout)

    def test_catches_new_redirectable_calls_beyond_comparison_defaults(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_other_") as td:
            mut_core = copy_core_tree(Path(td))

            # 1. calendar.hgl: redirectable `convert<i64>(Rolling)` via named argument and `if` expression.
            cal = mut_core / "core" / "calendar.hgl"
            cal.write_text(
                cal.read_text(encoding="utf-8")
                + "\nconst fn _probe_rolling_code(flag: bool, r: Rolling) -> i64 {\n"
                + "    let chosen = if flag { r } else { Rolling.following }\n"
                + "    return convert<i64>(value: chosen)\n"
                + "}\n",
                encoding="utf-8",
            )

            # 2. delta_text.hgl: redirectable `convert<str>(CmpResult)`.
            dt = mut_core / "core" / "delta_text.hgl"
            dt.write_text(
                dt.read_text(encoding="utf-8")
                + "\nconst fn _probe_cmp_text(outcome: CmpResult) -> str => convert<str>(outcome)\n",
                encoding="utf-8",
            )

            # 3. core.hgl: redirectable `<` on `str` inside a new helper body.
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + "\nconst fn _probe_str_lt(a: str, b: str) -> bool => a < b\n",
                encoding="utf-8",
            )

            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 3, msg=json.dumps(unexpected, indent=2))

            summary = {
                (f["file"], f["operator"], tuple(f["operand_types"]), f["target_type"])
                for f in unexpected
            }
            self.assertEqual(
                summary,
                {
                    ("hgl/core/calendar.hgl", "convert", ("Rolling",), "i64"),
                    ("hgl/core/delta_text.hgl", "convert", ("CmpResult",), "str"),
                    ("hgl/core/core.hgl", "lt_", ("str", "str"), None),
                },
            )

    def test_audits_implicit_temporal_collection_operators(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_implicit_collections_") as td:
            mut_core = copy_core_tree(Path(td))
            (mut_core / "core" / "implicit_collections_probe.hgl").write_text(
                """module core part implicit_collections_probe

export operator watch_set(value: set<i64>) -> i64
impl fn watch_set(value: set<i64>) -> i64 { when { return 0 } }
export operator watch_dict(value: dict<str, i64>) -> i64
impl fn watch_dict(value: dict<str, i64>) -> i64 { when { return 0 } }
export operator watch_pairs(value: list<tuple<str, i64>>) -> i64
impl fn watch_pairs(value: list<tuple<str, i64>>) -> i64 { when { return 0 } }
export operator watch_unknown<T>(value: T) -> i64
impl fn watch_unknown(value: dict<str, i64>) -> i64 { when { return 0 } }
export operator watch_nested(value: dict<str, tuple<list<i64>, i64>>) -> i64
impl fn watch_nested(value: dict<str, tuple<list<i64>, i64>>) -> i64 { when { return 0 } }

fn keep_members<T>(items: set<T>) -> i64 { when { return 0 } }
fn keep_list<T>(items: list<T>) -> i64 { when { return 0 } }

fn lifted_set(a: i64, b: i64) -> i64 => watch_set({a, b})
fn lifted_dict(key: str, value: i64) -> i64 => watch_dict({key: value})
fn bracketed_set(a: i64) -> set<i64> => [a]
fn bracketed_dict(key: str) -> dict<str, i64> => [key: 1]
fn dict_argument(key: str, value: i64) -> i64 => watch_dict([key: value])
fn named_dict_argument(key: str, value: i64) -> i64 => watch_dict(value: [key: value])
fn unknown_dict_argument(key: str, value: i64) -> i64 => watch_unknown([key: value])
fn nested_dict_argument(x: i64) -> i64 => watch_nested(["k": ([x], 1)])
fn generic_set_argument(x: i64) -> i64 => keep_members([x])
fn generic_list_argument(x: i64) -> i64 => keep_list([x])
fn untyped_list_local(x: i64) -> list<i64> {
    let xs = [x, 1]
    return xs
}
fn typed_list_local(x: i64) -> list<i64> {
    let xs: list<i64> = [x, 1]
    return xs
}

const fn ordinary_set(a: i64) -> set<i64> => {a,}
const fn ordinary_dict(key: str) -> dict<str, i64> => {key: 1}
fn structural_dict(value: i64) -> i64 => watch_dict({"fixed": value})
fn structural_pairs(key: str, value: i64) -> i64 => watch_pairs([key: value])
struct BracedFields { value: i64 }
fn structural_struct(value: i64) -> BracedFields => {value: value}
struct Group { members: set<i64> }
fn group(x: i64) -> Group => {members: [x]}
struct GenericGroup<T> { members: T }
fn generic_group(x: i64) -> GenericGroup<set<i64>> => {members: [x, 1]}
""",
                encoding="utf-8",
            )
            code, data = run_checker(self.hgl_bin, mut_core, "--baseline", str(BASELINE))
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            unresolved = data["unresolved_calls"]
            self.assertEqual(len(unresolved), 6, msg=json.dumps(unresolved, indent=2))
            for body in (
                "unknown_dict_argument",
                "nested_dict_argument",
                "generic_set_argument",
                "generic_list_argument",
                "untyped_list_local",
            ):
                self.assertTrue(
                    any(
                        f"unresolved temporal sequence context in `fn {body}(" in finding
                        for finding in unresolved
                    ),
                    msg=json.dumps(unresolved, indent=2),
                )
            self.assertTrue(
                any(
                    "unresolved operand type(s)" in finding and "unknown_dict_argument" in finding
                    for finding in unresolved
                ),
                msg=json.dumps(unresolved, indent=2),
            )
            self.assertFalse(any("`fn typed_list_local(" in finding for finding in unresolved))
            findings = [
                (finding["operator"], finding["call"], tuple(finding["operand_types"]))
                for finding in data["unexpected"]
            ]
            self.assertCountEqual(
                findings,
                [
                    ("make_set_", "{a, b}", ("i64", "i64")),
                    ("make_dict_", "{key: value}", ("tuple<str, i64>",)),
                    ("make_set_", "[a]", ("i64",)),
                    ("make_dict_", "[key: 1]", ("tuple<str, i64>",)),
                    ("make_dict_", "[key: value]", ("tuple<str, i64>",)),
                    ("make_dict_", "[key: value]", ("tuple<str, i64>",)),
                    ("make_set_", "[x]", ("i64",)),
                    ("make_set_", "[x, 1]", ("i64", "i64")),
                ],
            )

    def test_safe_concrete_private_intrinsic_and_requires_calls_are_accepted(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_safe_") as td:
            mut_core = copy_core_tree(Path(td))
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
const fn _probe_safe_body<T>(a: T, b: T, flag: bool, maybe: i64?) -> bool
    requires compare_(T, T) -> CmpResult {
    let n = cmp_outcome_number(compare_(a, b))
    let text = convert<str>(n) + "!"
    let joined = join{separator: ","}(text, "ok")
    if maybe != null && !flag {
        return n == 1 || maybe == 0
    }
    let _t: str = convert<str>(type(joined))
    return n == 0 && !flag
}
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 0, msg=json.dumps(data, indent=2))
            self.assertEqual(data["unexpected"], [])

    def test_stale_baseline_entry_fails_validation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_stale_") as td:
            stale_path = Path(td) / "stale.json"
            baseline_data = json.loads(BASELINE.read_text(encoding="utf-8"))
            baseline_data["entries"].append(
                {
                    "kind": "operator_call",
                    "file": "hgl/core/core.hgl",
                    "body": "impl const fn lt_<T>(lhs: T, rhs: T) -> bool",
                    "operator": "convert",
                    "call": "convert<i64>(CmpResult.less)",
                    "operand_types": ["CmpResult"],
                    "target_type": "i64",
                    "count": 1,
                }
            )
            stale_path.write_text(json.dumps(baseline_data), encoding="utf-8")
            code, data = run_checker(
                self.hgl_bin, CORE_DIR, "--baseline", str(stale_path)
            )
            self.assertEqual(code, 1)
            self.assertEqual(len(data["stale_baseline"]), 1)

    def test_verify_probes_confirms_concrete_findings(self) -> None:
        # Core has no redirectable call left, so put back the one the string
        # part of a collection had before it called `_format_value`.
        with tempfile.TemporaryDirectory(prefix="core_499_probe_") as td:
            mut_core = copy_core_tree(Path(td))
            text_hgl = mut_core / "core" / "collection_text.hgl"
            text = text_hgl.read_text(encoding="utf-8")
            closed = '_format_value("{:?}", value)'
            self.assertIn(closed, text)
            text_hgl.write_text(
                text.replace(closed, 'format("{:?}", value)'), encoding="utf-8"
            )
            code, data = run_checker(
                self.hgl_bin, mut_core, "--no-baseline", "--verify-probes"
            )
        self.assertEqual(code, 1)
        probes = data["probe_verifications"]
        # The concrete string formatter needs an accepted override probe.
        self.assertIn(
            ("format", ["str", "str"]),
            [(p["operator"], p["operand_types"]) for p in probes],
        )
        self.assertTrue(
            all(p["probe_accepted_without_errors"] for p in probes),
            msg=json.dumps(probes, indent=2),
        )

    def test_r6_requires_return_type_must_match_operands(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_req_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator r6_read<T, O>(value: T) -> O
impl const fn r6_read(value: CmpResult) -> CmpResult => value
export const fn r6_read_helper<T>(x: T) -> i64
    requires r6_read(T) -> bool => convert<i64>(r6_read(CmpResult.greater))
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 1, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(unexpected[0]["operator"], "convert")
            self.assertEqual(unexpected[0]["operand_types"], ["CmpResult"])
            self.assertEqual(unexpected[0]["target_type"], "i64")
            self.assertIn("r6_read_helper", unexpected[0]["body"])

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_req_base\n"
                    "impl const fn r6_read(value: i64) -> bool => true\n"
                    "test t { assert r6_read_helper(1) == 2 }\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_req_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_req_redir\n"
                    "impl const fn r6_read(value: i64) -> bool => true\n"
                    "impl const fn convert(value: CmpResult) -> i64 => 81\n"
                    "test t { assert r6_read_helper(1) == 81 }\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_req_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_concrete_candidate_must_match_requested_result(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_ret_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator r6_pick<T, O>(value: T) -> O
impl const fn r6_pick<T>(value: T) -> bool => false
impl const fn r6_pick(value: i64) -> str => "fixed"
export const fn r6_mismatch() -> bool => r6_pick(1)
export const fn r6_match_str() -> str => r6_pick(1)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 1, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(unexpected[0]["operator"], "r6_pick")
            self.assertEqual(unexpected[0]["operand_types"], ["i64"])
            self.assertIn("r6_mismatch", unexpected[0]["body"])
            self.assertNotIn("r6_match_str", unexpected[0]["body"])

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_ret_base\n"
                    "test t { assert !r6_mismatch() }\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_ret_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_ret_redir\n"
                    "impl const fn r6_pick(value: i64) -> bool => true\n"
                    "test t { assert r6_mismatch() }\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_ret_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_concrete_candidate_must_satisfy_requires_guard(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_guard_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
impl const fn convert<const enabled: bool = false>(value: CmpResult) -> i64
    requires enabled == true => 31
export const fn r6_guarded_default() -> i64 => convert<i64>(CmpResult.greater)
export const fn r6_guarded_enabled() -> i64 => convert<i64>(CmpResult.greater, enabled: true)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 1, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(unexpected[0]["operator"], "convert")
            self.assertEqual(unexpected[0]["operand_types"], ["CmpResult"])
            self.assertEqual(unexpected[0]["target_type"], "i64")
            self.assertIn("r6_guarded_default", unexpected[0]["body"])
            self.assertNotIn("r6_guarded_enabled", unexpected[0]["body"])

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_guard_base\n"
                    "test t { assert r6_guarded_default() == 2 && r6_guarded_enabled() == 31 }\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_guard_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_guard_redir\n"
                    "impl const fn convert(value: CmpResult) -> i64 => 81\n"
                    "test t { assert r6_guarded_default() == 81 }\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_guard_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_architect_temporal_candidate_outranks_value_candidate_in_composition(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_temporal_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export fn probe_lifted_sum(lhs: i64, rhs: i64) -> i64 => lhs + rhs
export const fn probe_value_sum(lhs: i64, rhs: i64) -> i64 => lhs + rhs
export fn probe_hook_sum(lhs: i64, rhs: i64) -> i64 { when { return lhs + rhs } }
export fn probe_const_comp_sum(const lhs: i64, const rhs: i64) -> i64 => lhs + rhs
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 1, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(unexpected[0]["operator"], "add_")
            self.assertEqual(unexpected[0]["operand_types"], ["i64", "i64"])
            self.assertIn("probe_lifted_sum", unexpected[0]["body"])
            self.assertIn("temporal", unexpected[0]["reason"])

            # Verify a program's temporal `impl fn add_(i64, i64)` checks cleanly alongside core.
            redir_prog = td_path / "redir.hgl"
            redir_prog.write_text(
                "module probe_temporal_redir\n"
                "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                "test t {\n"
                "    assert probe_value_sum(1, 10) == 11\n"
                "    assert eval probe_lifted_sum(lhs: [1, 2], rhs: [10, 20]) == [11, 22]\n"
                "}\n",
                encoding="utf-8",
            )
            chk_redir = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core), str(redir_prog)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk_redir.returncode, 0, msg=chk_redir.stdout + chk_redir.stderr)
            self.assertEqual(
                [d for d in json.loads(chk_redir.stdout)["diagnostics"] if d["severity"] == "error"],
                [],
            )

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_temporal_base\n"
                    "test t {\n"
                    "    assert probe_value_sum(1, 10) == 11\n"
                    "    assert eval probe_lifted_sum(lhs: [1, 2], rhs: [10, 20]) == [11, 22]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_temporal_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_temporal_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(run_redir.returncode, 0, msg="expected temporal add_ override to change 11 to 0")
                self.assertIn("FAILED", run_redir.stdout)

    def test_architect_widening_optional_parent_struct_and_any(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_widen_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export abstract struct WBase { x: i64 }
export struct WSub : WBase { y: i64 }

export operator w_opt<T>(value: T) -> i64
impl const fn w_opt(value: i64?) -> i64 => 1
export const fn call_w_opt_widened(x: i64) -> i64 => w_opt(x)
export const fn call_w_opt_exact(x: i64?) -> i64 => w_opt(x)
export const fn call_w_opt_null() -> i64 => w_opt(null)

export operator w_parent<T>(value: T) -> i64
impl const fn w_parent(value: WBase) -> i64 => 1
export const fn call_w_parent_widened(s: WSub) -> i64 => w_parent(s)
export const fn call_w_parent_exact(b: WBase) -> i64 => w_parent(b)

export operator w_any<T>(value: T) -> i64
impl const fn w_any(value: any) -> i64 => 1
export const fn call_w_any_widened(x: i64) -> i64 => w_any(x)
export const fn call_w_any_exact(x: any) -> i64 => w_any(x)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 3, msg=json.dumps(unexpected, indent=2))
            summary = {
                (f["operator"], tuple(f["operand_types"]), f["call"])
                for f in unexpected
            }
            self.assertEqual(
                summary,
                {
                    ("w_opt", ("i64",), "w_opt(x)"),
                    ("w_parent", ("WSub",), "w_parent(s)"),
                    ("w_any", ("i64",), "w_any(x)"),
                },
            )

            # Confirm exact program candidates pass `hgl check` without ambiguity alongside widened core ones.
            redir_prog = td_path / "widen_redir.hgl"
            redir_prog.write_text(
                "module probe_widen_redir\n"
                "impl const fn w_opt(value: i64) -> i64 => 99\n"
                "impl const fn w_parent(value: WSub) -> i64 => 99\n"
                "impl const fn w_any(value: i64) -> i64 => 99\n"
                "test t {\n"
                "    let s = WSub(x: 1, y: 2)\n"
                "    assert call_w_opt_widened(1) == 99\n"
                "    assert call_w_parent_widened(s) == 99\n"
                "    assert call_w_any_widened(1) == 99\n"
                "}\n",
                encoding="utf-8",
            )
            chk_redir = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core), str(redir_prog)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk_redir.returncode, 0, msg=chk_redir.stdout + chk_redir.stderr)
            self.assertEqual(
                [d for d in json.loads(chk_redir.stdout)["diagnostics"] if d["severity"] == "error"],
                [],
            )

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_widen_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_reordered_named_operands_bind_in_declaration_order(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_named_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator r6_map<L, R, O>(lhs: L, rhs: R) -> O
impl const fn r6_map<X>(lhs: i64, rhs: X) -> CmpResult => CmpResult.greater
export const fn r6_reordered_named<T>(x: T) -> i64
    requires r6_map(T, i64) -> bool => convert<i64>(r6_map(rhs: x, lhs: 1))
export const fn r6_ordered_named<T>(x: T) -> i64
    requires r6_map(T, i64) -> bool => convert<i64>(r6_map(lhs: x, rhs: 1))
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            # Must flag `convert<i64>(...)` on `CmpResult` in `r6_reordered_named` and accept `r6_ordered_named`.
            self.assertTrue(
                any(
                    f["operator"] == "convert"
                    and f["operand_types"] == ["CmpResult"]
                    and f["target_type"] == "i64"
                    and "r6_reordered_named" in f["body"]
                    for f in unexpected
                ),
                msg=json.dumps(unexpected, indent=2),
            )
            self.assertFalse(
                any("r6_ordered_named" in f["body"] for f in unexpected),
                msg=json.dumps(unexpected, indent=2),
            )

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_named_base\n"
                    "struct Tag { v: i64 }\n"
                    "impl const fn r6_map(lhs: Tag, rhs: i64) -> bool => true\n"
                    "test t {\n"
                    "    let tag = Tag(v: 1)\n"
                    "    assert r6_reordered_named(tag) == 2\n"
                    "    assert r6_ordered_named(tag) == 1\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_named_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_named_redir\n"
                    "struct Tag { v: i64 }\n"
                    "impl const fn r6_map(lhs: Tag, rhs: i64) -> bool => true\n"
                    "impl const fn convert(value: CmpResult) -> i64 => 81\n"
                    "test t {\n"
                    "    let tag = Tag(v: 1)\n"
                    "    assert r6_reordered_named(tag) == 81\n"
                    "    assert r6_ordered_named(tag) == 1\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_named_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_guard_compares_constant_values_across_spellings(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_hex_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator r6_guard_hex<const k: i64 = 0x10>(x: i64) -> i64
impl const fn r6_guard_hex<T, const k: i64 = 0x10>(x: T) -> i64 => 2
impl const fn r6_guard_hex<const k: i64 = 0x10>(x: i64) -> i64
    requires !(k == 16) => 31
export const fn r6_hex_excluded() -> i64 => r6_guard_hex(1)
export const fn r6_hex_admitted() -> i64 => r6_guard_hex(1, k: 17)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 1, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(unexpected[0]["operator"], "r6_guard_hex")
            self.assertIn("r6_hex_excluded", unexpected[0]["body"])
            self.assertNotIn("r6_hex_admitted", unexpected[0]["body"])

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_hex_base\n"
                    "test t { assert r6_hex_excluded() == 2 && r6_hex_admitted() == 31 }\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_hex_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_hex_redir\n"
                    "impl const fn r6_guard_hex<const k: i64 = 0x10>(x: i64) -> i64\n"
                    "    requires k == 16 => 99\n"
                    "test t { assert r6_hex_excluded() == 99 && r6_hex_admitted() == 31 }\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_hex_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_guaranteed_value_requires_operator_declared_result(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_res_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path / "mismatch")
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator r6_res_pick<T, O>(x: T) -> O
impl const fn r6_res_pick<T>(x: T) -> result<i64, error> => ok(2)
impl const fn r6_res_pick(x: i64) -> i64 => 17
export const fn r6_res_mismatch() -> result<i64, error> => r6_res_pick(1)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 1, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(unexpected[0]["operator"], "r6_res_pick")
            self.assertIn("r6_res_mismatch", unexpected[0]["body"])

            # Control: requesting `i64` is protected by concrete `r6_res_pick(i64) -> i64`
            # (and rejects `-> result<i64, error>` with `operator.ambiguous` under GEN-5).
            ctrl_core = copy_core_tree(td_path / "control")
            ctrl_hgl = ctrl_core / "core" / "core.hgl"
            ctrl_hgl.write_text(
                ctrl_hgl.read_text(encoding="utf-8")
                + """
export operator r6_res_pick<T, O>(x: T) -> O
impl const fn r6_res_pick<T>(x: T) -> result<i64, error> => ok(2)
impl const fn r6_res_pick(x: i64) -> i64 => 17
export const fn r6_res_match() -> i64 => r6_res_pick(1)
""",
                encoding="utf-8",
            )
            code_ctrl, data_ctrl = run_checker(
                self.hgl_bin, ctrl_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code_ctrl, 0, msg=json.dumps(data_ctrl, indent=2))
            self.assertEqual(data_ctrl["unexpected"], [])

            amb_prog = td_path / "amb_ctrl.hgl"
            amb_prog.write_text(
                "module probe_r6_res_amb\n"
                "impl const fn r6_res_pick(x: i64) -> result<i64, error> => ok(81)\n"
                "test t { assert r6_res_match() == 17 }\n",
                encoding="utf-8",
            )
            chk_amb = subprocess.run(
                [self.hgl_bin, "check", "--json", str(ctrl_core), str(amb_prog)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(chk_amb.returncode, 0)
            self.assertIn(
                "operator.ambiguous",
                {d["code"] for d in json.loads(chk_amb.stdout)["diagnostics"]},
            )

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_res_base\n"
                    "test t {\n"
                    "    let r: result<i64, error> = r6_res_mismatch()\n"
                    "    assert is_ok(r) && r.value == 2\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_res_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_res_redir\n"
                    "impl const fn r6_res_pick(x: i64) -> result<i64, error> => ok(81)\n"
                    "test t {\n"
                    "    let r: result<i64, error> = r6_res_mismatch()\n"
                    "    assert is_ok(r) && r.value == 81\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_res_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_private_temporal_source_propagates_temporal_phase(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_src_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
operator r6_priv_source() -> i64
impl fn r6_priv_source() -> i64 { yield 0us: 10 }
export fn r6_total_from_source() -> i64 => r6_priv_source() + 1
export fn r6_total_from_scalar() -> i64 => 10 + 1
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 1, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(unexpected[0]["operator"], "add_")
            self.assertIn("r6_total_from_source", unexpected[0]["body"])
            self.assertNotIn("r6_total_from_scalar", unexpected[0]["body"])

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_src_base\n"
                    "test t { assert eval r6_total_from_source() == [11] }\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_src_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_src_redir\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "test t {\n"
                    "    assert eval r6_total_from_source() == [0]\n"
                    "    assert 10 + 1 == 11\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_src_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_if_expression_joins_all_branch_types(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_if_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator r6_if_pick<T>(x: T) -> i64
impl const fn r6_if_pick<T>(x: T) -> i64 => 2
impl const fn r6_if_pick(x: i64) -> i64 => 17
export const fn r6_if_nullable(flag: bool) -> i64 {
    let n = if flag { 1 } else { null }
    return r6_if_pick(n)
}
export const fn r6_if_exact() -> i64 => r6_if_pick(1)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 1, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(unexpected[0]["operator"], "r6_if_pick")
            self.assertEqual(unexpected[0]["operand_types"], ["i64?"])
            self.assertIn("r6_if_nullable", unexpected[0]["body"])
            self.assertNotIn("r6_if_exact", unexpected[0]["body"])

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_if_base\n"
                    "test t {\n"
                    "    assert r6_if_nullable(true) == 2 && r6_if_nullable(false) == 2\n"
                    "    assert r6_if_exact() == 17\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_if_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_if_redir\n"
                    "impl const fn r6_if_pick(x: i64?) -> i64 => 81\n"
                    "test t {\n"
                    "    assert r6_if_nullable(true) == 81 && r6_if_nullable(false) == 81\n"
                    "    assert r6_if_exact() == 17\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_if_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_concrete_nullable_result_satisfies_value_request(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_optret_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator r6_opt_ret<T, O>(x: T) -> O
impl const fn r6_opt_ret(x: i64) -> i64? => 17
export const fn r6_opt_read() -> i64 => r6_opt_ret(1)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 0, msg=json.dumps(data, indent=2))
            self.assertEqual(data["unexpected"], [])

            # Preserve ambiguous controls: program candidates returning `i64` or `i64?` both produce operator.ambiguous.
            for label, ret_ty in (("plain", "i64"), ("nullable", "i64?")):
                amb_prog = td_path / f"amb_{label}.hgl"
                amb_prog.write_text(
                    f"module probe_r6_optret_amb_{label}\n"
                    f"impl const fn r6_opt_ret(x: i64) -> {ret_ty} => 99\n"
                    "test t { assert r6_opt_read() == 17 }\n",
                    encoding="utf-8",
                )
                chk_amb = subprocess.run(
                    [self.hgl_bin, "check", "--json", str(mut_core), str(amb_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(chk_amb.returncode, 0, msg=f"expected ambiguity for {ret_ty}")
                codes = {d["code"] for d in json.loads(chk_amb.stdout)["diagnostics"]}
                self.assertIn("operator.ambiguous", codes)

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_optret_base\n"
                    "test t { assert r6_opt_read() == 17 }\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_optret_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

    def test_architect_temporal_precedence_over_generic_and_guarded_value_candidates(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_ap_phase_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
# Concrete temporal outranks generic value on all-scalar call
operator ap_mix<T>(const x: T) -> i64
impl const fn ap_mix<T>(const x: T) -> i64 => 5
impl fn ap_mix(const x: i64) -> i64 { yield 0us: 10 }
export fn ap_p_mix() -> i64 => ap_mix(1) + 1

# Generic value excluded by guard beside concrete temporal
operator ap_g2<T>(const x: T) -> i64
impl const fn ap_g2<T, const on: bool = false>(const x: T) -> i64
    requires on == true => 5
impl fn ap_g2(const x: i64) -> i64 { yield 0us: 10 }
export fn ap_p_g2() -> i64 => ap_g2(1) + 1

# Generic value excluded by guard beside generic temporal of same parameter shape
operator ap_g2_gen<T>(const x: T) -> i64
impl const fn ap_g2_gen<T, const on: bool = false>(const x: T) -> i64
    requires on == true => 5
impl fn ap_g2_gen<T>(const x: T) -> i64 { yield 0us: 10 }
export fn ap_p_g2_gen() -> i64 => ap_g2_gen(1) + 1

# Negative control: concrete value excluded by guard beside concrete temporal
operator ap_g1(const x: i64) -> i64
impl const fn ap_g1<const on: bool = false>(const x: i64) -> i64
    requires on == true => 5
impl fn ap_g1(const x: i64) -> i64 { yield 0us: 10 }
export fn ap_p_g1() -> i64 => ap_g1(1) + 1

# Positive controls: eligible value overload of the same parameter types wins on all-scalar call
operator ap_both(const x: i64) -> i64
impl const fn ap_both(const x: i64) -> i64 => 5
impl fn ap_both(const x: i64) -> i64 { yield 0us: 10 }
export fn ap_p_both() -> i64 => ap_both(1) + 1

operator ap_gen_both<T>(const x: T) -> i64
impl const fn ap_gen_both<T>(const x: T) -> i64 => 5
impl fn ap_gen_both<T>(const x: T) -> i64 { yield 0us: 10 }
export fn ap_p_gen_both() -> i64 => ap_gen_both(1) + 1
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(len(data["unresolved_calls"]), 3, msg=json.dumps(data["unresolved_calls"], indent=2))
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 3, msg=json.dumps(unexpected, indent=2))
            hit_bodies = {f["body"] for f in unexpected}
            for expected_body in (
                "export fn ap_p_g2() -> i64",
                "export fn ap_p_g2_gen() -> i64",
                "export fn ap_p_g1() -> i64",
            ):
                self.assertIn(expected_body, hit_bodies)
            for control_body in (
                "export fn ap_p_both() -> i64",
                "export fn ap_p_gen_both() -> i64",
            ):
                self.assertNotIn(control_body, hit_bodies)

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_ap_phase_base\n"
                    "test t {\n"
                    "    assert eval ap_p_mix() == [11]\n"
                    "    assert eval ap_p_g2() == [11]\n"
                    "    assert eval ap_p_g2_gen() == [11]\n"
                    "    assert eval ap_p_g1() == [11]\n"
                    "    assert eval ap_p_both() == [6]\n"
                    "    assert eval ap_p_gen_both() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_ap_phase_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_ap_phase_redir\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "test t {\n"
                    "    assert eval ap_p_mix() == [0]\n"
                    "    assert eval ap_p_g2() == [0]\n"
                    "    assert eval ap_p_g2_gen() == [0]\n"
                    "    assert eval ap_p_g1() == [0]\n"
                    "    assert eval ap_p_both() == [6]\n"
                    "    assert eval ap_p_gen_both() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_ap_phase_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_architect_concrete_value_return_satisfies_nullable_request(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_ap_ret_opt_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator ap_r<T, O>(x: T) -> O
impl const fn ap_r<T>(x: T) -> i64? => 2
impl const fn ap_r(x: i64) -> i64 => 17
export const fn ap_r_opt() -> i64? => ap_r(1)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 0, msg=json.dumps(data, indent=2))
            self.assertEqual(data["unexpected"], [])

            # Program `-> i64?` candidate ties with core's concrete `-> i64` candidate (GEN-5).
            amb_prog = td_path / "amb.hgl"
            amb_prog.write_text(
                "module probe_ap_ret_opt_amb\n"
                "impl const fn ap_r(x: i64) -> i64? => 81\n"
                "test t { assert ap_r_opt() == 17 }\n",
                encoding="utf-8",
            )
            chk_amb = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core), str(amb_prog)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(chk_amb.returncode, 0)
            codes = {d["code"] for d in json.loads(chk_amb.stdout)["diagnostics"]}
            self.assertIn("operator.ambiguous", codes)

    def test_r6_trailing_pack_binds_fixed_prefix_in_declaration_order(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_pack_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator r6_map_pack<L, R, O>(lhs: L, rhs: R, rest: ...i64) -> O
impl const fn r6_map_pack<X>(lhs: i64, rhs: X, rest: ...i64) -> CmpResult => CmpResult.greater
export const fn r6_pack_reordered<T>(x: T) -> i64
    requires r6_map_pack(T, i64) -> bool => convert<i64>(r6_map_pack(rhs: x, lhs: 1))
export const fn r6_pack_ordered<T>(x: T) -> i64
    requires r6_map_pack(T, i64) -> bool => convert<i64>(r6_map_pack(lhs: x, rhs: 1))
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertTrue(
                any(
                    f["operator"] == "convert"
                    and f["operand_types"] == ["CmpResult"]
                    and f["target_type"] == "i64"
                    and "r6_pack_reordered" in f["body"]
                    for f in unexpected
                ),
                msg=json.dumps(unexpected, indent=2),
            )
            self.assertFalse(
                any("r6_pack_ordered" in f["body"] for f in unexpected),
                msg=json.dumps(unexpected, indent=2),
            )

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_pack_base\n"
                    "struct Tag { v: i64 }\n"
                    "impl const fn r6_map_pack(lhs: Tag, rhs: i64, rest: ...i64) -> bool => true\n"
                    "test t {\n"
                    "    let tag = Tag(v: 1)\n"
                    "    assert r6_pack_reordered(tag) == 2\n"
                    "    assert r6_pack_ordered(tag) == 1\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_pack_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_pack_redir\n"
                    "struct Tag { v: i64 }\n"
                    "impl const fn r6_map_pack(lhs: Tag, rhs: i64, rest: ...i64) -> bool => true\n"
                    "impl const fn convert(value: CmpResult) -> i64 => 81\n"
                    "test t {\n"
                    "    let tag = Tag(v: 1)\n"
                    "    assert r6_pack_reordered(tag) == 81\n"
                    "    assert r6_pack_ordered(tag) == 1\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_pack_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_escaped_backslash_does_not_corrupt_unicode_escape(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_esc_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + r"""
export operator r6_guard_str<const k: str = "\\u{41}">(x: i64) -> i64
impl const fn r6_guard_str<T, const k: str = "\\u{41}">(x: T) -> i64 => 2
impl const fn r6_guard_str<const k: str = "\\u{41}">(x: i64) -> i64
    requires !(k == "\u{5c}u{41}") => 31
export const fn r6_str_excluded() -> i64 => r6_guard_str(1)
export const fn r6_str_admitted() -> i64 => r6_guard_str(1, k: "A")
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 1, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(unexpected[0]["operator"], "r6_guard_str")
            self.assertIn("r6_str_excluded", unexpected[0]["body"])

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_esc_base\n"
                    "test t {\n"
                    "    assert r6_str_excluded() == 2\n"
                    "    assert r6_str_admitted() == 31\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_esc_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_esc_redir\n"
                    r'impl const fn r6_guard_str<const k: str = "\\u{41}">(x: i64) -> i64' + "\n"
                    r'    requires k == "\u{5c}u{41}" => 99' + "\n"
                    "test t {\n"
                    "    assert r6_str_excluded() == 99\n"
                    "    assert r6_str_admitted() == 31\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_esc_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_private_temporal_source_with_widened_input(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_widen_src_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
operator r6_widen_src(x: i64?) -> i64
impl fn r6_widen_src(const x: i64?) -> i64 { yield 0us: 10 }
export fn r6_widen_total() -> i64 => r6_widen_src(1) + 1

operator r6_widen_gen_src<T>(x: T?) -> i64
impl fn r6_widen_gen_src<T>(const x: T?) -> i64 { yield 0us: 10 }
export fn r6_widen_gen_total() -> i64 => r6_widen_gen_src(1) + 1

export fn r6_widen_scalar_total() -> i64 => 10 + 1
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 2, msg=json.dumps(unexpected, indent=2))
            hit_bodies = {f["body"] for f in unexpected}
            self.assertIn("export fn r6_widen_total() -> i64", hit_bodies)
            self.assertIn("export fn r6_widen_gen_total() -> i64", hit_bodies)
            self.assertNotIn("export fn r6_widen_scalar_total() -> i64", hit_bodies)

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_widen_base\n"
                    "test t {\n"
                    "    assert eval r6_widen_total() == [11]\n"
                    "    assert eval r6_widen_gen_total() == [11]\n"
                    "    assert eval r6_widen_scalar_total() == [11]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_widen_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_widen_redir\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "test t {\n"
                    "    assert eval r6_widen_total() == [0]\n"
                    "    assert eval r6_widen_gen_total() == [0]\n"
                    "    assert eval r6_widen_scalar_total() == [11]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_widen_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_if_without_else_infers_nullable_in_value_and_temporal_in_graph(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_noelse_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator r6_pick<T>(x: T) -> i64
impl const fn r6_pick<T>(x: T) -> i64 => 2
impl const fn r6_pick(x: i64?) -> i64 => 17
impl fn r6_pick(x: i64) -> i64 { when valid(x) { return 19 } }

export const fn r6_pick_no_else_val(flag: bool) -> i64 {
    let n = if flag { 1 }
    return r6_pick(n)
}
export fn r6_pick_no_else_graph_scalar(const flag: bool) -> i64 {
    let n = if flag { 1 }
    return r6_pick(n)
}
export fn r6_pick_no_else_graph_temp(flag: bool) -> i64 {
    let n = if flag { 1 }
    return r6_pick(n)
}
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 0, msg=json.dumps(data, indent=2))
            self.assertEqual(data["unexpected"], [])
            self.assertEqual(data["unresolved_calls"], [])

            # Competing concrete candidate on `i64?` produces operator.ambiguous at the core call.
            amb_prog = td_path / "amb.hgl"
            amb_prog.write_text(
                "module probe_r6_noelse_amb\n"
                "impl const fn r6_pick(x: i64?) -> i64 => 99\n"
                "test t { assert r6_pick_no_else_val(true) == 17 }\n",
                encoding="utf-8",
            )
            chk_amb = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core), str(amb_prog)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(chk_amb.returncode, 0)
            codes = {d["code"] for d in json.loads(chk_amb.stdout)["diagnostics"]}
            self.assertIn("operator.ambiguous", codes)

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_noelse_base\n"
                    "test t {\n"
                    "    assert r6_pick_no_else_val(true) == 17\n"
                    "    assert r6_pick_no_else_val(false) == 17\n"
                    "    assert eval r6_pick_no_else_graph_scalar(true) == [17]\n"
                    "    assert eval r6_pick_no_else_graph_scalar(false) == [17]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_noelse_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

    def test_r6_leading_zero_decimal_guard_admits_concrete_candidate(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_leadzero_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator r6_lead_zero<const k: i64 = 016>(x: i64) -> i64
impl const fn r6_lead_zero<T, const k: i64 = 016>(x: T) -> i64 => 2
impl const fn r6_lead_zero<const k: i64 = 016>(x: i64) -> i64
    requires k == 16 => 31
export const fn r6_lead_zero_call() -> i64 => r6_lead_zero(1)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 0, msg=json.dumps(data, indent=2))
            self.assertEqual(data["unexpected"], [])
            self.assertEqual(data["unresolved_calls"], [])

            # Competing concrete candidate with the same guard produces operator.ambiguous.
            amb_prog = td_path / "amb.hgl"
            amb_prog.write_text(
                "module probe_r6_leadzero_amb\n"
                "impl const fn r6_lead_zero<const k: i64 = 016>(x: i64) -> i64\n"
                "    requires k == 16 => 99\n"
                "test t { assert r6_lead_zero_call() == 31 }\n",
                encoding="utf-8",
            )
            chk_amb = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core), str(amb_prog)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(chk_amb.returncode, 0)
            codes = {d["code"] for d in json.loads(chk_amb.stdout)["diagnostics"]}
            self.assertIn("operator.ambiguous", codes)

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_leadzero_base\n"
                    "test t { assert r6_lead_zero_call() == 31 }\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_leadzero_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

    def test_architect_composed_and_generic_temporal_widening(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_ap_widen_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path / "runnable")
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
abstract struct ApNBase { a: i64 }
struct ApNSub : ApNBase { b: i64 }

# 1. Composed concrete widening: i64 -> f64?
operator ap_n1(const x: f64?) -> i64
impl fn ap_n1(const x: f64?) -> i64 { yield 0us: 10 }
export fn ap_p_n1() -> i64 => ap_n1(1) + 1

# 2. Generic widening to T?
operator ap_n2<T>(const x: T?) -> i64
impl fn ap_n2<T>(const x: T?) -> i64 { yield 0us: 10 }
export fn ap_p_n2() -> i64 => ap_n2(1) + 1

# 3. Generic widening to (T, T?)
operator ap_n15<T>(const x: T, const y: T?) -> i64
impl fn ap_n15<T>(const x: T, const y: T?) -> i64 { yield 0us: 10 }
export fn ap_p_n15() -> i64 => ap_n15(1, 2) + 1

# 4. Generic widening to parent struct and optional parent struct (Sub -> Base / Base?)
operator ap_n17<T>(const x: T, const y: ApNBase) -> i64
impl fn ap_n17<T>(const x: T, const y: ApNBase) -> i64 { yield 0us: 10 }
export fn ap_p_n17() -> i64 => ap_n17(1, ApNSub(a: 1, b: 2)) + 1

operator ap_n20<T>(const x: T, const y: ApNBase?) -> i64
impl fn ap_n20<T>(const x: T, const y: ApNBase?) -> i64 { yield 0us: 10 }
export fn ap_p_n20() -> i64 => ap_n20(1, ApNSub(a: 1, b: 2)) + 1

# Accepting control: temporal candidate provably excluded by mismatched concrete type
operator ap_n_ctrl<T>(const x: T) -> i64
impl const fn ap_n_ctrl(const x: i64) -> i64 => 5
impl fn ap_n_ctrl(const x: str) -> i64 { yield 0us: 10 }
export fn ap_p_n_ctrl() -> i64 => ap_n_ctrl(1) + 1
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 5, msg=json.dumps(unexpected, indent=2))
            hit_bodies = {f["body"] for f in unexpected}
            for expected_body in (
                "export fn ap_p_n1() -> i64",
                "export fn ap_p_n2() -> i64",
                "export fn ap_p_n15() -> i64",
                "export fn ap_p_n17() -> i64",
                "export fn ap_p_n20() -> i64",
            ):
                self.assertIn(expected_body, hit_bodies)
            self.assertNotIn("export fn ap_p_n_ctrl() -> i64", hit_bodies)

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_ap_widen_base\n"
                    "test t {\n"
                    "    assert eval ap_p_n1() == [11]\n"
                    "    assert eval ap_p_n2() == [11]\n"
                    "    assert eval ap_p_n15() == [11]\n"
                    "    assert eval ap_p_n17() == [11]\n"
                    "    assert eval ap_p_n20() == [11]\n"
                    "    assert eval ap_p_n_ctrl() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_ap_widen_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_ap_widen_redir\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "test t {\n"
                    "    assert eval ap_p_n1() == [0]\n"
                    "    assert eval ap_p_n2() == [0]\n"
                    "    assert eval ap_p_n15() == [0]\n"
                    "    assert eval ap_p_n17() == [0]\n"
                    "    assert eval ap_p_n20() == [0]\n"
                    "    assert eval ap_p_n_ctrl() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_ap_widen_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

            # Audit-only check for generic widening to `any` (C++ target cannot emit `any` yet).
            any_core = copy_core_tree(td_path / "any_only")
            any_core_hgl = any_core / "core" / "core.hgl"
            any_core_hgl.write_text(
                any_core_hgl.read_text(encoding="utf-8")
                + """
operator ap_n17_any<T>(const x: T, const y: any) -> i64
impl fn ap_n17_any<T>(const x: T, const y: any) -> i64 { yield 0us: 10 }
export fn ap_p_n17_any() -> i64 => ap_n17_any(1, 2) + 1
""",
                encoding="utf-8",
            )
            chk_any = subprocess.run(
                [self.hgl_bin, "check", "--json", str(any_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk_any.returncode, 0, msg=chk_any.stdout + chk_any.stderr)

            code_any, data_any = run_checker(
                self.hgl_bin, any_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code_any, 1)
            self.assertEqual(data_any["unresolved_calls"], [])
            self.assertEqual(len(data_any["unexpected"]), 1, msg=json.dumps(data_any["unexpected"], indent=2))
            self.assertEqual(data_any["unexpected"][0]["body"], "export fn ap_p_n17_any() -> i64")

    def test_architect_temporal_extra_defaulted_param_not_masked_by_concrete_value(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_ap_defparam_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
# Temporal candidate with extra defaulted parameter beats concrete value candidate with shorter list
operator ap_n4b(const x: i64, const y: i64 = 0) -> i64
impl const fn ap_n4b(const x: i64) -> i64 => 5
impl fn ap_n4b(const x: i64, const y: i64 = 0) -> i64 { yield 0us: 10 }
export fn ap_p_n4b() -> i64 => ap_n4b(1) + 1

# Accepting control 1: defaulted parameter on the value candidate only -> value wins
operator ap_n4c(const x: i64, const y: i64 = 0) -> i64
impl const fn ap_n4c(const x: i64, const y: i64 = 0) -> i64 => 5
impl fn ap_n4c(const x: i64) -> i64 { yield 0us: 10 }
export fn ap_p_n4c() -> i64 => ap_n4c(1) + 1

# Accepting control 2: same parameter list (both declare the defaulted parameter) -> value wins
operator ap_n4_same(const x: i64, const y: i64 = 0) -> i64
impl const fn ap_n4_same(const x: i64, const y: i64 = 0) -> i64 => 5
impl fn ap_n4_same(const x: i64, const y: i64 = 0) -> i64 { yield 0us: 10 }
export fn ap_p_n4_same() -> i64 => ap_n4_same(1) + 1
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(len(data["unresolved_calls"]), 3, msg=json.dumps(data["unresolved_calls"], indent=2))
            unexpected = data["unexpected"]
            self.assertEqual(unexpected, [], msg=json.dumps(unexpected, indent=2))

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_ap_defparam_base\n"
                    "test t {\n"
                    "    assert eval ap_p_n4b() == [11]\n"
                    "    assert eval ap_p_n4c() == [6]\n"
                    "    assert eval ap_p_n4_same() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_ap_defparam_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_ap_defparam_redir\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "test t {\n"
                    "    assert eval ap_p_n4b() == [0]\n"
                    "    assert eval ap_p_n4c() == [6]\n"
                    "    assert eval ap_p_n4_same() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_ap_defparam_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_generic_widened_temporal_and_exact_generic_value_precedence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_rr_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
# P1: generic temporal candidate binds one param exactly and widens another
operator rr_gwide<T>(const y: T, const x: i64?) -> i64
impl fn rr_gwide<T>(const y: T, const x: i64?) -> i64 { yield 0us: 10 }
export fn rr_generic_widened() -> i64 => rr_gwide(true, 1) + 1

# P2: exact generic value candidate beats widened concrete temporal candidate (GEN-5)
operator rr_rank<T>(const x: T) -> i64
impl const fn rr_rank<T>(const x: T) -> i64 => 5
impl fn rr_rank(const x: i64?) -> i64 { yield 0us: 10 }
export fn rr_exact_generic() -> i64 => rr_rank(1) + 1

# Control: exact generic value candidate beats widened generic temporal candidate
operator rr_rank_gen<T>(const x: T) -> i64
impl const fn rr_rank_gen<T>(const x: T) -> i64 => 5
impl fn rr_rank_gen<T>(const x: T?) -> i64 { yield 0us: 10 }
export fn rr_exact_generic_vs_gen_wide() -> i64 => rr_rank_gen(1) + 1
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 3, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(
                {f["body"] for f in unexpected},
                {
                    "export fn rr_generic_widened() -> i64",
                    "export fn rr_exact_generic() -> i64",
                    "export fn rr_exact_generic_vs_gen_wide() -> i64",
                },
            )

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_rr_base\n"
                    "test t {\n"
                    "    assert eval rr_generic_widened() == [11]\n"
                    "    assert eval rr_exact_generic() == [6]\n"
                    "    assert eval rr_exact_generic_vs_gen_wide() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_rr_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_rr_redir\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "test t {\n"
                    "    assert eval rr_generic_widened() == [0]\n"
                    "    assert eval rr_exact_generic() == [6]\n"
                    "    assert eval rr_exact_generic_vs_gen_wide() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_rr_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_excluded_generic_pack_guard_does_not_supply_return_type(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_rvpack_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path / "excluded")
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
operator rv_pack<T, O>(x: T, rest: ...i64) -> O
impl const fn rv_pack<T, const on: bool = false>(x: T, rest: ...i64) -> bool
    requires on == true => false
impl const fn rv_pack(x: i64?, rest: ...i64) -> CmpResult => CmpResult.greater
export const fn rv_p_pack() -> i64 => convert<i64>(rv_pack(1, 2))
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            # Must NOT accept rv_p_pack as `convert<i64>(bool)` from the excluded generic guard.
            self.assertTrue(
                any("rv_p_pack" in f["body"] for f in data["unexpected"])
                or any("rv_p_pack" in u for u in data["unresolved_calls"]),
                msg=json.dumps(data, indent=2),
            )

            # Positive control: when `on: true` satisfies the guard, `bool` return is admitted.
            ctrl_core = copy_core_tree(td_path / "admitted")
            ctrl_hgl = ctrl_core / "core" / "core.hgl"
            ctrl_hgl.write_text(
                ctrl_hgl.read_text(encoding="utf-8")
                + """
operator rv_pack<T, O>(x: T, rest: ...i64) -> O
impl const fn rv_pack<T, const on: bool = false>(x: T, rest: ...i64) -> bool
    requires on == true => false
impl const fn rv_pack(x: i64?, rest: ...i64) -> CmpResult => CmpResult.greater
export const fn rv_p_pack_on() -> i64 => convert<i64>(rv_pack(1, 2, on: true))
""",
                encoding="utf-8",
            )
            chk_ctrl = subprocess.run(
                [self.hgl_bin, "check", "--json", str(ctrl_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk_ctrl.returncode, 0, msg=chk_ctrl.stdout + chk_ctrl.stderr)
            code_ctrl, data_ctrl = run_checker(
                self.hgl_bin, ctrl_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code_ctrl, 0, msg=json.dumps(data_ctrl, indent=2))

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_rvpack_base\n"
                    "test t { assert rv_p_pack() == 2 }\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_rvpack_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_rvpack_redir\n"
                    "impl const fn convert(value: CmpResult) -> i64 => 81\n"
                    "test t { assert rv_p_pack() == 81 }\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_rvpack_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

                ctrl_prog = td_path / "ctrl.hgl"
                ctrl_prog.write_text(
                    "module probe_r6_rvpack_ctrl\n"
                    "impl const fn convert(value: CmpResult) -> i64 => 81\n"
                    "test t { assert rv_p_pack_on() == 0 }\n",
                    encoding="utf-8",
                )
                run_ctrl = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_rvpack_ctrl::t", str(ctrl_core), str(ctrl_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_ctrl.returncode, 0, msg=run_ctrl.stdout + run_ctrl.stderr)

    def test_r6_unknown_list_literal_does_not_drop_generic_temporal_candidate(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_rvlit_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
operator rv_lit<T>(const x: T, const y: list<i64>) -> i64
impl fn rv_lit<T>(const x: T, const y: list<i64>) -> i64 { yield 0us: 10 }
export fn rv_p_lit() -> i64 => rv_lit(true, [8, 13]) + 1
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 1, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(unexpected[0]["body"], "export fn rv_p_lit() -> i64")

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_rvlit_base\n"
                    "test t { assert eval rv_p_lit() == [11] }\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_rvlit_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_rvlit_redir\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "test t { assert eval rv_p_lit() == [0] }\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_rvlit_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_architect_type10_list_unbounded_equivalence(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import check_core_bodies as ccb

        # Direct unit checks on TYPE-10 / TYPE-11 type canonicalization.
        self.assertEqual(ccb.normalize_type("list<i64, unbounded>"), "list<i64>")
        self.assertEqual(ccb.normalize_type("list<list<i64, unbounded>, unbounded>"), "list<list<i64>>")
        self.assertEqual(ccb.normalize_type("list<i64, unbounded>?"), "list<i64>?")
        self.assertEqual(ccb.normalize_type("fn(a: list<i64, unbounded>) -> list<i64, unbounded>?"), "fn(a: list<i64>) -> list<i64>?")
        self.assertEqual(ccb.normalize_type("fn(a: pc::Quote) -> list<i64, unbounded>"), "fn(a: pc::Quote) -> list<i64>")
        self.assertEqual(ccb.normalize_type("list<i64, 02>"), "list<i64, 2>")
        self.assertEqual(ccb.normalize_type("list<i64, 2 * 3>"), "list<i64, 6>")
        self.assertEqual(ccb.normalize_type("rolling_window<i64, 5, 5>"), "rolling_window<i64, 5>")
        self.assertEqual(ccb.normalize_type("rolling_window<i64, 05, 0x5>"), "rolling_window<i64, 5>")
        self.assertEqual(ccb.normalize_type("rolling_window<i64, 5, 2>"), "rolling_window<i64, 5, 2>")
        self.assertEqual(ccb.normalize_type("rolling_window<f64, 1m, 60s>"), "rolling_window<f64, 60000000us>")
        self.assertEqual(ccb.normalize_type("rolling_window<f64, 1h30m, 90m>"), "rolling_window<f64, 5400000000us>")
        self.assertEqual(ccb.normalize_type("rolling_window<f64, 5m, 0s>"), "rolling_window<f64, 300000000us, 0us>")
        self.assertEqual(ccb.normalize_type("rolling_window<V, Max, Max>"), "rolling_window<V, Max>")
        self.assertEqual(
            ccb.normalize_type("rolling_window<list<i64, unbounded>, 5, 5>"),
            "rolling_window<list<i64>, 5>",
        )

        with tempfile.TemporaryDirectory(prefix="core_200_ap_t10_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
# TYPE-10 direction 1: arg list<i64>, temporal candidate list<i64, unbounded>
operator t10_d1(const xs: list<i64>) -> i64
impl fn t10_d1(const xs: list<i64, unbounded>) -> i64 { yield 0us: 10 }
export fn t10_p_d1() -> i64 {
    let xs: list<i64> = [1, 2]
    return t10_d1(xs) + 1
}

# TYPE-10 direction 2: arg list<i64, unbounded>, temporal candidate list<i64>
operator t10_d2(const xs: list<i64, unbounded>) -> i64
impl fn t10_d2(const xs: list<i64>) -> i64 { yield 0us: 10 }
export fn t10_p_d2() -> i64 {
    let xs: list<i64, unbounded> = [1, 2]
    return t10_d2(xs) + 1
}

# TYPE-10 generic value control (direction 1): generic value <T> beside concrete temporal list<i64, unbounded>
operator t10_gv1<T>(const xs: T) -> i64
impl const fn t10_gv1<T>(const xs: T) -> i64 => 5
impl fn t10_gv1(const xs: list<i64, unbounded>) -> i64 { yield 0us: 10 }
export fn t10_p_gv1() -> i64 {
    let xs: list<i64> = [1, 2]
    return t10_gv1(xs) + 1
}

# TYPE-10 generic value control (direction 2): generic value <T> beside concrete temporal list<i64>
operator t10_gv2<T>(const xs: T) -> i64
impl const fn t10_gv2<T>(const xs: T) -> i64 => 5
impl fn t10_gv2(const xs: list<i64>) -> i64 { yield 0us: 10 }
export fn t10_p_gv2() -> i64 {
    let xs: list<i64, unbounded> = [1, 2]
    return t10_gv2(xs) + 1
}

# TYPE-10 generic list<T> value beside concrete temporal list<i64, unbounded>
operator t10_gv_list<T>(const xs: list<T>) -> i64
impl const fn t10_gv_list<T>(const xs: list<T>) -> i64 => 5
impl fn t10_gv_list(const xs: list<i64, unbounded>) -> i64 { yield 0us: 10 }
export fn t10_p_gv_list() -> i64 {
    let xs: list<i64> = [1, 2]
    return t10_gv_list(xs) + 1
}

# TYPE-10 nested: list<list<i64, unbounded>, unbounded> vs list<list<i64>>
operator t10_nested(const xs: list<list<i64>>) -> i64
impl fn t10_nested(const xs: list<list<i64, unbounded>, unbounded>) -> i64 { yield 0us: 10 }
export fn t10_p_nested() -> i64 {
    let xs: list<list<i64>> = [[1]]
    return t10_nested(xs) + 1
}

# TYPE-10 accepting controls: concrete value and concrete temporal of same normalized type -> value wins
operator t10_both1(const xs: list<i64>) -> i64
impl const fn t10_both1(const xs: list<i64>) -> i64 => 5
impl fn t10_both1(const xs: list<i64, unbounded>) -> i64 { yield 0us: 10 }
export fn t10_p_both1() -> i64 {
    let xs: list<i64> = [1, 2]
    return t10_both1(xs) + 1
}

operator t10_both2(const xs: list<i64, unbounded>) -> i64
impl const fn t10_both2(const xs: list<i64, unbounded>) -> i64 => 5
impl fn t10_both2(const xs: list<i64>) -> i64 { yield 0us: 10 }
export fn t10_p_both2() -> i64 {
    let xs: list<i64, unbounded> = [1, 2]
    return t10_both2(xs) + 1
}

# TYPE-10 protected exported operator across equivalent spellings (competing program candidate is ambiguous)
export operator t10_prot(xs: list<i64>) -> i64
impl const fn t10_prot(xs: list<i64, unbounded>) -> i64 => 17
export const fn t10_p_prot() -> i64 {
    let xs: list<i64> = [1, 2]
    return t10_prot(xs)
}
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(len(data["unresolved_calls"]), 5, msg=json.dumps(data["unresolved_calls"], indent=2))
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 3, msg=json.dumps(unexpected, indent=2))
            hit_bodies = {f["body"] for f in unexpected}
            for expected_body in (
                "export fn t10_p_d1() -> i64",
                "export fn t10_p_d2() -> i64",
                "export fn t10_p_nested() -> i64",
            ):
                self.assertIn(expected_body, hit_bodies)
            for control_body in (
                "export fn t10_p_both1() -> i64",
                "export fn t10_p_both2() -> i64",
                "export const fn t10_p_prot() -> i64",
            ):
                self.assertNotIn(control_body, hit_bodies)

            # Competing concrete program candidate on `t10_prot(list<i64>)` ties with core's `list<i64, unbounded>`.
            amb_prog = td_path / "amb.hgl"
            amb_prog.write_text(
                "module probe_t10_amb\n"
                "impl const fn t10_prot(xs: list<i64>) -> i64 => 99\n"
                "test t { assert t10_p_prot() == 17 }\n",
                encoding="utf-8",
            )
            chk_amb = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core), str(amb_prog)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(chk_amb.returncode, 0)
            codes = {d["code"] for d in json.loads(chk_amb.stdout)["diagnostics"]}
            self.assertIn("operator.ambiguous", codes)

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_t10_base\n"
                    "test t {\n"
                    "    assert eval t10_p_d1() == [11]\n"
                    "    assert eval t10_p_d2() == [11]\n"
                    "    assert eval t10_p_gv1() == [11]\n"
                    "    assert eval t10_p_gv2() == [11]\n"
                    "    assert eval t10_p_gv_list() == [11]\n"
                    "    assert eval t10_p_nested() == [11]\n"
                    "    assert eval t10_p_both1() == [6]\n"
                    "    assert eval t10_p_both2() == [6]\n"
                    "    assert t10_p_prot() == 17\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_t10_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_t10_redir\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "test t {\n"
                    "    assert eval t10_p_d1() == [0]\n"
                    "    assert eval t10_p_d2() == [0]\n"
                    "    assert eval t10_p_gv1() == [0]\n"
                    "    assert eval t10_p_gv2() == [0]\n"
                    "    assert eval t10_p_gv_list() == [0]\n"
                    "    assert eval t10_p_nested() == [0]\n"
                    "    assert eval t10_p_both1() == [6]\n"
                    "    assert eval t10_p_both2() == [6]\n"
                    "    assert t10_p_prot() == 17\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_t10_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_architect_type11_rolling_window_default_minimum_equivalence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_ap_t11_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator t11_conv<T>(x: T) -> i64
impl fn t11_conv<T>(x: T) -> i64 { when valid(x) { return 2 } }
impl fn t11_conv(x: bool) -> i64 { when valid(x) { return 1 } }

# TYPE-11 return inference direction 1: arg rolling_window<i64, 2>, concrete candidate rolling_window<i64, 2, 2>
operator t11_probe1<T, O>(w: T) -> O
impl fn t11_probe1<T>(w: T) -> bool { when valid(w) { return true } }
impl fn t11_probe1(w: rolling_window<i64, 2, 2>) -> CmpResult { when valid(w) { return CmpResult.greater } }
export fn t11_p_infer1(w: rolling_window<i64, 2>) -> i64 => t11_conv(t11_probe1(w))

# TYPE-11 return inference direction 2: arg rolling_window<i64, 2, 2>, concrete candidate rolling_window<i64, 2>
operator t11_probe2<T, O>(w: T) -> O
impl fn t11_probe2<T>(w: T) -> bool { when valid(w) { return true } }
impl fn t11_probe2(w: rolling_window<i64, 2>) -> CmpResult { when valid(w) { return CmpResult.greater } }
export fn t11_p_infer2(w: rolling_window<i64, 2, 2>) -> i64 => t11_conv(t11_probe2(w))

# TYPE-11 generic rolling_window<V, Max, Min> matching rolling_window<i64, 2> (omitted min == max)
operator t11_probe_gen<T, O>(w: T) -> O
impl fn t11_probe_gen<V, Max, Min>(w: rolling_window<V, Max, Min>) -> CmpResult { when valid(w) { return CmpResult.greater } }
export fn t11_p_infer_gen(w: rolling_window<i64, 2>) -> i64 => t11_conv(t11_probe_gen(w))

# TYPE-11 duration equivalence: rolling_window<i64, 1m> == rolling_window<i64, 60s, 1m>
operator t11_probe_dur<T, O>(w: T) -> O
impl fn t11_probe_dur<T>(w: T) -> bool { when valid(w) { return true } }
impl fn t11_probe_dur(w: rolling_window<i64, 60s, 1m>) -> CmpResult { when valid(w) { return CmpResult.greater } }
export fn t11_p_infer_dur(w: rolling_window<i64, 1m>) -> i64 => t11_conv(t11_probe_dur(w))

# TYPE-11 distinct-min control: rolling_window<i64, 2, 1> != rolling_window<i64, 2> -> selects generic <T> -> bool
operator t11_probe_dist<T, O>(w: T) -> O
impl fn t11_probe_dist<T>(w: T) -> bool { when valid(w) { return true } }
impl fn t11_probe_dist(w: rolling_window<i64, 2>) -> CmpResult { when valid(w) { return CmpResult.greater } }
export fn t11_p_distinct(w: rolling_window<i64, 2, 1>) -> i64 => t11_conv(t11_probe_dist(w))

# TYPE-11 protected controls across both spelling directions and duration spellings
export operator t11_prot1(w: rolling_window<i64, 2>) -> i64
impl fn t11_prot1(w: rolling_window<i64, 2, 2>) -> i64 { when valid(w) { return 17 } }
export fn t11_p_prot1(w: rolling_window<i64, 2>) -> i64 => t11_prot1(w)

export operator t11_prot2(w: rolling_window<i64, 2, 2>) -> i64
impl fn t11_prot2(w: rolling_window<i64, 2>) -> i64 { when valid(w) { return 17 } }
export fn t11_p_prot2(w: rolling_window<i64, 2, 2>) -> i64 => t11_prot2(w)

export operator t11_prot_dur(w: rolling_window<i64, 1m>) -> i64
impl fn t11_prot_dur(w: rolling_window<i64, 60s, 1m>) -> i64 { when valid(w) { return 17 } }
export fn t11_p_prot_dur(w: rolling_window<i64, 1m>) -> i64 => t11_prot_dur(w)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(len(data["unresolved_calls"]), 3, msg=json.dumps(data["unresolved_calls"], indent=2))
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 1, msg=json.dumps(unexpected, indent=2))
            hit_bodies = {f["body"] for f in unexpected}
            for expected_body in (
                "export fn t11_p_infer_gen(w: rolling_window<i64, 2>) -> i64",
            ):
                self.assertIn(expected_body, hit_bodies)
            for control_body in (
                "export fn t11_p_distinct(w: rolling_window<i64, 2, 1>) -> i64",
                "export fn t11_p_prot1(w: rolling_window<i64, 2>) -> i64",
                "export fn t11_p_prot2(w: rolling_window<i64, 2, 2>) -> i64",
                "export fn t11_p_prot_dur(w: rolling_window<i64, 1m>) -> i64",
            ):
                self.assertNotIn(control_body, hit_bodies)

            # Competing concrete program candidates on each protected TYPE-11 operator tie with `operator.ambiguous`.
            for tag, override_decl in (
                ("prot1", "impl fn t11_prot1(w: rolling_window<i64, 2>) -> i64 { when valid(w) { return 99 } }"),
                ("prot2", "impl fn t11_prot2(w: rolling_window<i64, 2, 2>) -> i64 { when valid(w) { return 99 } }"),
                ("dur", "impl fn t11_prot_dur(w: rolling_window<i64, 60s>) -> i64 { when valid(w) { return 99 } }"),
            ):
                amb_prog = td_path / f"amb_{tag}.hgl"
                amb_prog.write_text(
                    f"module probe_t11_amb_{tag}\n"
                    f"{override_decl}\n"
                    "fn mk2(x: i64) -> rolling_window<i64, 2> { when { return x } }\n"
                    "fn mk1m(x: i64) -> rolling_window<i64, 1m> { when { return x } }\n"
                    "fn call_it(x: i64) -> i64 => "
                    + ("t11_p_prot_dur(mk1m(x))\n" if tag == "dur" else f"t11_p_{tag}(mk2(x))\n"),
                    encoding="utf-8",
                )
                chk_amb = subprocess.run(
                    [self.hgl_bin, "check", "--json", str(mut_core), str(amb_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(chk_amb.returncode, 0, msg=f"{tag}: expected operator.ambiguous")
                codes = {d["code"] for d in json.loads(chk_amb.stdout)["diagnostics"]}
                self.assertIn("operator.ambiguous", codes, msg=f"{tag}: {codes}")

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                helpers = (
                    "fn mk2(x: i64) -> rolling_window<i64, 2> { when { return x } }\n"
                    "fn mk2_1(x: i64) -> rolling_window<i64, 2, 1> { when { return x } }\n"
                    "fn mk1m(x: i64) -> rolling_window<i64, 1m> { when { return x } }\n"
                    "fn run_infer1(x: i64) -> i64 => t11_p_infer1(mk2(x))\n"
                    "fn run_infer2(x: i64) -> i64 => t11_p_infer2(mk2(x))\n"
                    "fn run_infer_gen(x: i64) -> i64 => t11_p_infer_gen(mk2(x))\n"
                    "fn run_infer_dur(x: i64) -> i64 => t11_p_infer_dur(mk1m(x))\n"
                    "fn run_distinct(x: i64) -> i64 => t11_p_distinct(mk2_1(x))\n"
                    "fn run_prot1(x: i64) -> i64 => t11_p_prot1(mk2(x))\n"
                    "fn run_prot2(x: i64) -> i64 => t11_p_prot2(mk2(x))\n"
                    "fn run_prot_dur(x: i64) -> i64 => t11_p_prot_dur(mk1m(x))\n"
                )
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_t11_base\n"
                    + helpers
                    + "test t {\n"
                    "    assert eval run_infer1(x: [1]) == [2]\n"
                    "    assert eval run_infer2(x: [1]) == [2]\n"
                    "    assert eval run_infer_gen(x: [1]) == [2]\n"
                    "    assert eval run_infer_dur(x: [0us: 1]) == [0us: 2, 60000001us: 2]\n"
                    "    assert eval run_distinct(x: [1]) == [1]\n"
                    "    assert eval run_prot1(x: [1]) == [17]\n"
                    "    assert eval run_prot2(x: [1]) == [17]\n"
                    "    assert eval run_prot_dur(x: [0us: 1]) == [0us: 17, 60000001us: 17]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_t11_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_t11_redir\n"
                    "impl fn t11_conv(x: CmpResult) -> i64 { when valid(x) { return 81 } }\n"
                    + helpers
                    + "test t {\n"
                    "    assert eval run_infer1(x: [1]) == [81]\n"
                    "    assert eval run_infer2(x: [1]) == [81]\n"
                    "    assert eval run_infer_gen(x: [1]) == [81]\n"
                    "    assert eval run_infer_dur(x: [0us: 1]) == [0us: 81, 60000001us: 81]\n"
                    "    assert eval run_distinct(x: [1]) == [1]\n"
                    "    assert eval run_prot1(x: [1]) == [17]\n"
                    "    assert eval run_prot2(x: [1]) == [17]\n"
                    "    assert eval run_prot_dur(x: [0us: 1]) == [0us: 17, 60000001us: 17]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_t11_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_inferred_list_size_guard_and_dependent_extent(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_size_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
# R6 P1 #1: inferred list size N binds before const default `const N: i64 = 3` and `requires N == 2`
operator r6_size<T>(const xs: T) -> i64
impl const fn r6_size<T>(const xs: T) -> i64 => 5
impl fn r6_size<const N: i64 = 3>(const xs: list<i64, N>) -> i64 requires N == 2 { yield 0us: 10 }

export fn r6_p_size2() -> i64 {
    let xs: list<i64, 2> = [1, 2]
    return r6_size(xs) + 1
}

export fn r6_p_size3() -> i64 {
    let xs: list<i64, 3> = [1, 2, 3]
    return r6_size(xs) + 1
}

# R6 P1 #2: dependent list extent `(list<i64, N>, list<i64, N + 1>)`
operator r6_pair<T, U>(const xs: T, const ys: U) -> i64
impl const fn r6_pair<T, U>(const xs: T, const ys: U) -> i64 => 5
impl fn r6_pair<const N: i64>(const xs: list<i64, N>, const ys: list<i64, N + 1>) -> i64 { yield 0us: 10 }

export fn r6_p_pair23() -> i64 {
    let xs: list<i64, 2> = [1, 2]
    let ys: list<i64, 3> = [1, 2, 3]
    return r6_pair(xs, ys) + 1
}

export fn r6_p_pair24() -> i64 {
    let xs: list<i64, 2> = [1, 2]
    let ys: list<i64, 4> = [1, 2, 3, 4]
    return r6_pair(xs, ys) + 1
}

# Reverse dependent order: `(list<i64, N + 1>, list<i64, N>)`
operator r6_pair_rev<T, U>(const xs: T, const ys: U) -> i64
impl const fn r6_pair_rev<T, U>(const xs: T, const ys: U) -> i64 => 5
impl fn r6_pair_rev<const N: i64>(const xs: list<i64, N + 1>, const ys: list<i64, N>) -> i64 { yield 0us: 10 }

export fn r6_p_pair_rev32() -> i64 {
    let xs: list<i64, 3> = [1, 2, 3]
    let ys: list<i64, 2> = [1, 2]
    return r6_pair_rev(xs, ys) + 1
}

export fn r6_p_pair_rev42() -> i64 {
    let xs: list<i64, 4> = [1, 2, 3, 4]
    let ys: list<i64, 2> = [1, 2]
    return r6_pair_rev(xs, ys) + 1
}
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(len(data["unresolved_calls"]), 3, msg=json.dumps(data["unresolved_calls"], indent=2))
            unexpected = data["unexpected"]
            self.assertEqual(unexpected, [], msg=json.dumps(unexpected, indent=2))
            hit_bodies = {f["body"] for f in unexpected}
            for control_body in (
                "export fn r6_p_size3() -> i64",
                "export fn r6_p_pair24() -> i64",
                "export fn r6_p_pair_rev42() -> i64",
            ):
                self.assertNotIn(control_body, hit_bodies)

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_size_base\n"
                    "test t {\n"
                    "    assert eval r6_p_size2() == [11]\n"
                    "    assert eval r6_p_size3() == [6]\n"
                    "    assert eval r6_p_pair23() == [11]\n"
                    "    assert eval r6_p_pair24() == [6]\n"
                    "    assert eval r6_p_pair_rev32() == [11]\n"
                    "    assert eval r6_p_pair_rev42() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_size_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_size_redir\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "test t {\n"
                    "    assert eval r6_p_size2() == [0]\n"
                    "    assert eval r6_p_size3() == [6]\n"
                    "    assert eval r6_p_pair23() == [0]\n"
                    "    assert eval r6_p_pair24() == [6]\n"
                    "    assert eval r6_p_pair_rev32() == [0]\n"
                    "    assert eval r6_p_pair_rev42() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_size_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_type11_computed_and_unknown_duration_minimum(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import check_core_bodies as ccb

        self.assertEqual(ccb.normalize_type("rolling_window<i64, 3us, 1us + 2us>"), "rolling_window<i64, 3us>")
        self.assertEqual(ccb.normalize_type("rolling_window<i64, 1us + 2us, 3us>"), "rolling_window<i64, 3us>")
        self.assertEqual(ccb.normalize_type("rolling_window<i64, 1m, 30s * 2>"), "rolling_window<i64, 60000000us>")
        self.assertEqual(ccb.normalize_type("rolling_window<i64, 1m, 90s - 30s>"), "rolling_window<i64, 60000000us>")
        self.assertEqual(ccb.normalize_type("rolling_window<i64, 3us, 1us + 1us>"), "rolling_window<i64, 3us, 2us>")
        self.assertIsNone(ccb._eval_type_const_expr("6us // 2"))
        self.assertTrue(ccb.const_type_args_may_equal("3us", "1us + 2us"))
        self.assertFalse(ccb.const_type_args_may_equal("3us", "1us + 1us"))
        self.assertFalse(ccb.const_type_args_may_equal("3us", "0us"))
        self.assertTrue(ccb.const_type_args_may_equal("3us", "R6_MIN_DUR"))

        with tempfile.TemporaryDirectory(prefix="core_200_r6_dur_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
const R6_MIN_DUR: duration = 3us

export operator r6_dur_conv<T>(x: T) -> i64
impl fn r6_dur_conv<T>(x: T) -> i64 { when valid(x) { return 2 } }
impl fn r6_dur_conv(x: bool) -> i64 { when valid(x) { return 1 } }

# Computed TYPE-11 duration minimum equal to max: 1us + 2us == 3us -> concrete CmpResult
operator r6_dur_expr<T, O>(w: T) -> O
impl fn r6_dur_expr<T>(w: T) -> bool { when valid(w) { return true } }
impl fn r6_dur_expr(w: rolling_window<i64, 3us, 1us + 2us>) -> CmpResult { when valid(w) { return CmpResult.greater } }
export fn r6_p_dur_expr(w: rolling_window<i64, 3us>) -> i64 => r6_dur_conv(r6_dur_expr(w))

# Unknown-equality duration minimum (module const R6_MIN_DUR): retain candidate as possible (fail closed)
operator r6_dur_unk<T, O>(w: T) -> O
impl fn r6_dur_unk<T>(w: T) -> bool { when valid(w) { return true } }
impl fn r6_dur_unk(w: rolling_window<i64, 3us, R6_MIN_DUR>) -> CmpResult { when valid(w) { return CmpResult.greater } }
export fn r6_p_dur_unk(w: rolling_window<i64, 3us>) -> i64 => r6_dur_conv(r6_dur_unk(w))

# Computed TYPE-11 duration minimum distinct from max: 1us + 1us == 2us != 3us -> generic bool (protected)
operator r6_dur_diff<T, O>(w: T) -> O
impl fn r6_dur_diff<T>(w: T) -> bool { when valid(w) { return true } }
impl fn r6_dur_diff(w: rolling_window<i64, 3us, 1us + 1us>) -> CmpResult { when valid(w) { return CmpResult.greater } }
export fn r6_p_dur_diff(w: rolling_window<i64, 3us>) -> i64 => r6_dur_conv(r6_dur_diff(w))

# Protected control across computed duration minimum
export operator r6_dur_prot(w: rolling_window<i64, 3us>) -> i64
impl fn r6_dur_prot(w: rolling_window<i64, 3us, 1us + 2us>) -> i64 { when valid(w) { return 17 } }
export fn r6_p_dur_prot(w: rolling_window<i64, 3us>) -> i64 => r6_dur_prot(w)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            unexpected = data["unexpected"]
            self.assertEqual(unexpected, [], msg=json.dumps(unexpected, indent=2))
            by_body = {f["body"]: f for f in unexpected}
            unresolved = data["unresolved_calls"]
            self.assertEqual(len(unresolved), 2, msg=json.dumps(unresolved, indent=2))
            self.assertIn("export fn r6_p_dur_expr(w: rolling_window<i64, 3us>) -> i64", unresolved[0])
            self.assertIn("export fn r6_p_dur_unk(w: rolling_window<i64, 3us>) -> i64", unresolved[1])
            for safe_body in (
                "export fn r6_p_dur_diff(w: rolling_window<i64, 3us>) -> i64",
                "export fn r6_p_dur_prot(w: rolling_window<i64, 3us>) -> i64",
            ):
                self.assertNotIn(safe_body, by_body)
                self.assertFalse(any(safe_body in u for u in unresolved), msg=unresolved)

            amb_prog = td_path / "amb_dur_prot.hgl"
            amb_prog.write_text(
                "module probe_r6_dur_amb\n"
                "impl fn r6_dur_prot(w: rolling_window<i64, 3us>) -> i64 { when valid(w) { return 99 } }\n"
                "fn mk3us(x: i64) -> rolling_window<i64, 3us> { when { return x } }\n"
                "fn call_it(x: i64) -> i64 => r6_p_dur_prot(mk3us(x))\n",
                encoding="utf-8",
            )
            chk_amb = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core), str(amb_prog)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(chk_amb.returncode, 0)
            codes = {d["code"] for d in json.loads(chk_amb.stdout)["diagnostics"]}
            self.assertIn("operator.ambiguous", codes)

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                helpers = (
                    "fn mk3us(x: i64) -> rolling_window<i64, 3us> { when { return x } }\n"
                    "fn run_expr(x: i64) -> i64 => r6_p_dur_expr(mk3us(x))\n"
                    "fn run_unk(x: i64) -> i64 => r6_p_dur_unk(mk3us(x))\n"
                    "fn run_diff(x: i64) -> i64 => r6_p_dur_diff(mk3us(x))\n"
                    "fn run_prot(x: i64) -> i64 => r6_p_dur_prot(mk3us(x))\n"
                )
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_dur_base\n"
                    + helpers
                    + "test t {\n"
                    "    assert eval run_expr(x: [0us: 1]) == [0us: 2, 4us: 2]\n"
                    "    assert eval run_unk(x: [0us: 1]) == [0us: 2, 4us: 2]\n"
                    "    assert eval run_diff(x: [0us: 1]) == [0us: 1, 4us: 1]\n"
                    "    assert eval run_prot(x: [0us: 1]) == [0us: 17, 4us: 17]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_dur_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_dur_redir\n"
                    "impl fn r6_dur_conv(x: CmpResult) -> i64 { when valid(x) { return 81 } }\n"
                    + helpers
                    + "test t {\n"
                    "    assert eval run_expr(x: [0us: 1]) == [0us: 81, 4us: 81]\n"
                    "    assert eval run_unk(x: [0us: 1]) == [0us: 81, 4us: 81]\n"
                    "    assert eval run_diff(x: [0us: 1]) == [0us: 1, 4us: 1]\n"
                    "    assert eval run_prot(x: [0us: 1]) == [0us: 17, 4us: 17]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_dur_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_inferred_type_guard_and_inapplicable_overload_inference(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_p2_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
const R6_P2_KEY: i64 = 2

# R6 P2 #1: private generic candidate returning bool under `requires T == i64`
operator r6_tguard<T, O>(x: T) -> O
impl const fn r6_tguard<T>(x: T) -> bool requires T == i64 => true
impl const fn r6_tguard<T>(x: T) -> CmpResult requires T == str => CmpResult.greater

export const fn r6_p_tguard_ok() -> i64 => convert<i64>(r6_tguard(1))
export const fn r6_p_tguard_bad() -> i64 => convert<i64>(r6_tguard("hi"))

# R6 P2 #2: unrelated str overload with `const key: i64 = 1 + 1` and `requires key == 2`
operator r6_inapp<T, O>(x: T) -> O
impl const fn r6_inapp<T>(x: T) -> bool => true
impl const fn r6_inapp<const key: i64 = 1 + 1>(x: str) -> CmpResult requires key == 2 => CmpResult.greater

export const fn r6_p_inapp_ok() -> i64 => convert<i64>(r6_inapp(1))
export const fn r6_p_inapp_bad() -> i64 => convert<i64>(r6_inapp("hi"))

# Genuinely unknown-guard (`guard is None`) unrelated str overload still excluded for i64,
# while still failing closed when called with str.
operator r6_inapp_unk<T, O>(x: T) -> O
impl const fn r6_inapp_unk<T>(x: T) -> bool => true
impl const fn r6_inapp_unk<const key: i64 = R6_P2_KEY>(x: str) -> CmpResult requires key == R6_P2_KEY => CmpResult.greater

export const fn r6_p_inapp_unk_ok() -> i64 => convert<i64>(r6_inapp_unk(1))
export const fn r6_p_inapp_unk_bad() -> i64 => convert<i64>(r6_inapp_unk("hi"))
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 1, msg=json.dumps(unexpected, indent=2))
            by_body = {f["body"]: f for f in unexpected}
            self.assertIn("export const fn r6_p_tguard_bad() -> i64", by_body)
            self.assertEqual(by_body["export const fn r6_p_tguard_bad() -> i64"]["operand_types"], ["CmpResult"])
            unresolved = data["unresolved_calls"]
            self.assertEqual(len(unresolved), 2, msg=json.dumps(unresolved, indent=2))
            self.assertIn("export const fn r6_p_inapp_bad() -> i64", unresolved[0])
            self.assertIn("export const fn r6_p_inapp_unk_bad() -> i64", unresolved[1])
            for protected_body in (
                "export const fn r6_p_tguard_ok() -> i64",
                "export const fn r6_p_inapp_ok() -> i64",
                "export const fn r6_p_inapp_unk_ok() -> i64",
            ):
                self.assertNotIn(protected_body, by_body)
                self.assertFalse(any(protected_body in u for u in unresolved), msg=unresolved)

            # Competing program `convert(bool) -> i64` gives `operator.ambiguous` at all three protected sites.
            for tag, call_expr in (
                ("tguard", "r6_p_tguard_ok()"),
                ("inapp", "r6_p_inapp_ok()"),
                ("inapp_unk", "r6_p_inapp_unk_ok()"),
            ):
                amb_prog = td_path / f"amb_{tag}.hgl"
                amb_prog.write_text(
                    f"module probe_r6_p2_amb_{tag}\n"
                    "impl const fn convert(x: bool) -> i64 => 99\n"
                    f"test t {{ assert {call_expr} == 1 }}\n",
                    encoding="utf-8",
                )
                chk_amb = subprocess.run(
                    [self.hgl_bin, "check", "--json", str(mut_core), str(amb_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(chk_amb.returncode, 0, msg=f"{tag}: expected operator.ambiguous")
                codes = {d["code"] for d in json.loads(chk_amb.stdout)["diagnostics"]}
                self.assertIn("operator.ambiguous", codes, msg=f"{tag}: {codes}")

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_p2_base\n"
                    "test t {\n"
                    "    assert r6_p_tguard_ok() == 1\n"
                    "    assert r6_p_inapp_ok() == 1\n"
                    "    assert r6_p_inapp_unk_ok() == 1\n"
                    "    assert r6_p_tguard_bad() == 2\n"
                    "    assert r6_p_inapp_bad() == 2\n"
                    "    assert r6_p_inapp_unk_bad() == 2\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_p2_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_r6_p2_redir\n"
                    "impl const fn convert(x: CmpResult) -> i64 => 81\n"
                    "test t {\n"
                    "    assert r6_p_tguard_ok() == 1\n"
                    "    assert r6_p_inapp_ok() == 1\n"
                    "    assert r6_p_inapp_unk_ok() == 1\n"
                    "    assert r6_p_tguard_bad() == 81\n"
                    "    assert r6_p_inapp_bad() == 81\n"
                    "    assert r6_p_inapp_unk_bad() == 81\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_p2_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_5781_explicit_result_caller_constraint_type9_and_quoted_guard(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import check_core_bodies as ccb

        # Direct unit checks on TYPE-9 scalar/enum atomic canonicalization.
        self.assertEqual(ccb.normalize_type("atomic<i64>"), "i64")
        self.assertEqual(ccb.normalize_type("atomic<atomic<i64>>"), "i64")
        self.assertEqual(ccb.normalize_type("atomic<i64?>"), "i64?")
        self.assertEqual(ccb.normalize_type("list<atomic<i64>, unbounded>"), "list<i64>")
        self.assertEqual(ccb.normalize_type("atomic<list<i64>>"), "atomic<list<i64>>")
        self.assertEqual(ccb.normalize_type("atomic<CmpResult>", {"CmpResult"}), "CmpResult")

        with tempfile.TemporaryDirectory(prefix="core_200_r6_5781_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
# R6 5781 P1 #1: explicit result generic argument on a private operator
operator ra_out<O, T>(x: T) -> O
impl const fn ra_out(x: i64) -> bool => false
impl const fn ra_out<T>(x: T) -> CmpResult => CmpResult.greater

export const fn ra_p_out_cmp() -> i64 => convert<i64>(ra_out<CmpResult>(1))
export const fn ra_p_out_bool() -> i64 => convert<i64>(ra_out<bool>(1))

# R6 5781 P1 #2: caller's constrained or symbolic type parameter
operator ra_plain<T>(const x: T) -> i64
impl const fn ra_plain<T>(const x: T) -> i64 requires T != i64 => 5
impl fn ra_plain<T>(const x: T) -> i64 requires T == i64 { yield 0us: 10 }

export fn ra_p_forward<X>(const x: X) -> i64 requires X == i64 => ra_plain(x) + 1
export fn ra_p_direct() -> i64 => ra_plain(1) + 1
export fn ra_p_forward_in<X>(const x: X) -> i64 requires X in {i64, str} => ra_plain(x) + 1
export fn ra_p_direct_str() -> i64 => ra_plain("a") + 1

# Value-phase caller constraint propagation controls (`X == str` / `X in {str, bool}`).
# The `X == i64` body is in test_r6_5781_caller_equality_selects_enum_result.
operator ra_cguard<T, O>(x: T) -> O
impl const fn ra_cguard<T>(x: T) -> CmpResult requires T == i64 => CmpResult.greater
impl const fn ra_cguard<T>(x: T) -> bool requires T != i64 => true

export const fn ra_p_cguard_str<X>(x: X) -> i64 requires X == str => convert<i64>(ra_cguard(x))
export const fn ra_p_cguard_disj<X>(x: X) -> i64 requires X in {str, bool} => convert<i64>(ra_cguard(x))

# R6 5781 P1 #3: TYPE-9 scalar atomic type identity in guard
operator ra_atom<T>(const x: T) -> i64
impl const fn ra_atom<T>(const x: T) -> i64 requires T != atomic<i64> => 5
impl fn ra_atom<T>(const x: T) -> i64 requires T == atomic<i64> { yield 0us: 10 }

export fn ra_p_atom() -> i64 => ra_atom(1) + 1
export fn ra_p_atom_str() -> i64 => ra_atom("hi") + 1

# Composite atomic control: atomic<list<i64>> != list<i64> under TYPE-9
operator ra_atom_list<T>(const x: T) -> i64
impl const fn ra_atom_list<T>(const x: T) -> i64 requires T != atomic<list<i64>> => 5
impl fn ra_atom_list<T>(const x: T) -> i64 requires T == atomic<list<i64>> { yield 0us: 10 }

export fn ra_p_atom_list() -> i64 {
    let xs: list<i64> = [1, 2]
    return ra_atom_list(xs) + 1
}

# R6 5781 P1 #4: quoted string literal colliding with generic type parameter name
operator ra_quote<T>(const x: T) -> i64
impl fn ra_quote<T, const k: str = "T">(const x: T) -> i64 requires k == "T" { yield 0us: 10 }

export fn ra_p_quote() -> i64 => ra_quote(1) + 1

operator ra_quote_miss<T>(const x: T) -> i64
impl const fn ra_quote_miss<T>(const x: T) -> i64 => 5
impl fn ra_quote_miss<T, const k: str = "U">(const x: T) -> i64 requires k == "T" { yield 0us: 10 }

export fn ra_p_quote_miss() -> i64 => ra_quote_miss(1) + 1
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            self.assertEqual(len(data["unresolved_calls"]), 1, msg=json.dumps(data["unresolved_calls"], indent=2))
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 5, msg=json.dumps(unexpected, indent=2))
            by_body = {f["body"]: f for f in unexpected}
            self.assertIn("export const fn ra_p_out_cmp() -> i64", by_body)
            self.assertEqual(
                by_body["export const fn ra_p_out_cmp() -> i64"]["operand_types"],
                ["CmpResult"],
            )
            for expected_body in (
                "export fn ra_p_forward<X>(const x: X) -> i64",
                "export fn ra_p_direct() -> i64",
                "export fn ra_p_atom() -> i64",
                "export fn ra_p_quote() -> i64",
            ):
                self.assertIn(expected_body, by_body, msg=f"missing {expected_body} in {list(by_body)}")
            for control_body in (
                "export const fn ra_p_out_bool() -> i64",
                "export fn ra_p_direct_str() -> i64",
                "export const fn ra_p_cguard_str<X>(x: X) -> i64",
                "export const fn ra_p_cguard_disj<X>(x: X) -> i64",
                "export fn ra_p_atom_str() -> i64",
                "export fn ra_p_atom_list() -> i64",
                "export fn ra_p_quote_miss() -> i64",
            ):
                self.assertNotIn(control_body, by_body)

            # Competing program `convert(bool) -> i64` gives `operator.ambiguous` on the protected bool controls.
            for tag, call_expr in (
                ("out_bool", "ra_p_out_bool() == 0"),
                ("cguard_str", "ra_p_cguard_str(\"a\") == 1"),
                ("cguard_disj", "ra_p_cguard_disj(true) == 1"),
            ):
                amb_prog = td_path / f"amb_{tag}.hgl"
                amb_prog.write_text(
                    f"module probe_ra_amb_{tag}\n"
                    "impl const fn convert(x: bool) -> i64 => 99\n"
                    f"test t {{ assert {call_expr} }}\n",
                    encoding="utf-8",
                )
                chk_amb = subprocess.run(
                    [self.hgl_bin, "check", "--json", str(mut_core), str(amb_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(chk_amb.returncode, 0, msg=f"{tag}: expected operator.ambiguous")
                codes = {d["code"] for d in json.loads(chk_amb.stdout)["diagnostics"]}
                self.assertIn("operator.ambiguous", codes, msg=f"{tag}: {codes}")

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_ra_5781_base\n"
                    "fn run_fwd() -> i64 => ra_p_forward(1)\n"
                    "fn run_fwd_in() -> i64 => ra_p_forward_in(1)\n"
                    "test t {\n"
                    "    assert ra_p_out_cmp() == 2\n"
                    "    assert ra_p_out_bool() == 0\n"
                    "    assert ra_p_cguard_str(\"a\") == 1\n"
                    "    assert ra_p_cguard_disj(true) == 1\n"
                    "    assert eval run_fwd() == [11]\n"
                    "    assert eval ra_p_direct() == [11]\n"
                    "    assert eval run_fwd_in() == [11]\n"
                    "    assert eval ra_p_direct_str() == [6]\n"
                    "    assert eval ra_p_atom() == [11]\n"
                    "    assert eval ra_p_atom_str() == [6]\n"
                    "    assert eval ra_p_atom_list() == [6]\n"
                    "    assert eval ra_p_quote() == [11]\n"
                    "    assert eval ra_p_quote_miss() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_ra_5781_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_ra_5781_redir\n"
                    "impl const fn convert(x: CmpResult) -> i64 => 81\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "fn run_fwd() -> i64 => ra_p_forward(1)\n"
                    "fn run_fwd_in() -> i64 => ra_p_forward_in(1)\n"
                    "test t {\n"
                    "    assert ra_p_out_cmp() == 81\n"
                    "    assert ra_p_out_bool() == 0\n"
                    "    assert ra_p_cguard_str(\"a\") == 1\n"
                    "    assert ra_p_cguard_disj(true) == 1\n"
                    "    assert eval run_fwd() == [0]\n"
                    "    assert eval ra_p_direct() == [0]\n"
                    "    assert eval run_fwd_in() == [0]\n"
                    "    assert eval ra_p_direct_str() == [6]\n"
                    "    assert eval ra_p_atom() == [0]\n"
                    "    assert eval ra_p_atom_str() == [6]\n"
                    "    assert eval ra_p_atom_list() == [6]\n"
                    "    assert eval ra_p_quote() == [0]\n"
                    "    assert eval ra_p_quote_miss() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_ra_5781_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

    def test_r6_5781_caller_equality_selects_enum_result(self) -> None:
        # GEN-7: `X == i64` binds X, so `ra_cguard(x)` gives `CmpResult` and core's
        # enum `convert<E>(value: E) -> i64` takes it. The pinned compiler refuses the
        # call (hgl-compiler#1495); this case runs once the compiler accepts it.
        body = "export const fn ra_p_cguard_i64<X>(x: X) -> i64"
        with tempfile.TemporaryDirectory(prefix="core_200_r6_5781_eq_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
operator ra_cguard<T, O>(x: T) -> O
impl const fn ra_cguard<T>(x: T) -> CmpResult requires T == i64 => CmpResult.greater
impl const fn ra_cguard<T>(x: T) -> bool requires T != i64 => true

"""
                + body
                + " requires X == i64 => convert<i64>(ra_cguard(x))\n",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            if chk.returncode != 0:
                errors = [
                    d
                    for d in json.loads(chk.stdout)["diagnostics"]
                    if d["severity"] == "error"
                ]
                if [(d["code"], d["rule"]) for d in errors] == [
                    ("operator.no_candidate", "GEN-5")
                ] and "`convert` takes `ra_cguard(x)`" in errors[0]["message"]:
                    self.skipTest("hgl-compiler#1495: GEN-7 generic-result call refused")
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(self.hgl_bin, mut_core, "--baseline", str(BASELINE))
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            self.assertEqual(data["unresolved_calls"], [], msg=json.dumps(data, indent=2))
            self.assertEqual(
                [(f["body"], f["operand_types"]) for f in data["unexpected"]],
                [(body, ["CmpResult"])],
            )

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                for tag, prefix, expected in (
                    ("base", "", 2),
                    ("redir", "impl const fn convert(x: CmpResult) -> i64 => 81\n", 81),
                ):
                    prog = td_path / f"{tag}.hgl"
                    prog.write_text(
                        f"module probe_ra_5781_eq_{tag}\n"
                        + prefix
                        + f"test t {{ assert ra_p_cguard_i64(1) == {expected} }}\n",
                        encoding="utf-8",
                    )
                    run = subprocess.run(
                        [self.hgl_bin, "test", "--target", "hgraph", "--test",
                         f"probe_ra_5781_eq_{tag}::t", str(mut_core), str(prog)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(run.returncode, 0, msg=run.stdout + run.stderr)

    def test_r6_5828_caller_explicit_result_symbolic_in_tuple_delta_and_const_only(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import check_core_bodies as ccb

        # Direct unit checks on TYPE-9 / TYPE-16 delta and atomic normalization.
        self.assertEqual(ccb.normalize_type("delta<tuple<i64, i64>>"), "delta<tuple<i64, i64>>")
        self.assertEqual(
            ccb.normalize_type("atomic<delta<tuple<i64, i64>>>"), "delta<tuple<i64, i64>>"
        )
        self.assertEqual(ccb.normalize_type("delta<delta<tuple<i64>>>"), "delta<tuple<i64>>")
        self.assertEqual(ccb.normalize_type("delta<tuple<>>"), "tuple<>")
        self.assertEqual(ccb.normalize_type("atomic<tuple<i64, i64>>"), "atomic<tuple<i64, i64>>")
        self.assertEqual(
            ccb.tuple_delta_updated_type(["i64", "list<str>", "...Ts"]),
            "tuple<i64?, delta<list<str>>?, ...delta<Ts>?>",
        )
        # TYPE-16c: only a tuple of the type of `updated` widens to the tuple's delta.
        for given, taken in (
            ("tuple<i64?, str?>", True),
            ("tuple<str, str>", False),
            ("tuple<i64>", False),
            ("delta<tuple<str, str>>", False),
        ):
            self.assertEqual(
                ccb.concrete_type_may_widen_to(given, "delta<tuple<i64, str>>", {}), taken, msg=given
            )
        self.assertEqual(ccb.normalize_type("atomic<delta<i64>>"), "i64")
        self.assertEqual(ccb.normalize_type("atomic<delta<list<i64>>>"), "delta<list<i64>>")
        self.assertEqual(ccb.normalize_type("atomic<delta<f64?>>"), "delta<f64?>")
        self.assertEqual(ccb.normalize_type("atomic<delta<T>>"), "atomic<delta<T>>")

        with tempfile.TemporaryDirectory(prefix="core_200_r6_5828_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
# R6 5828 P1 #1 & P2 #4: explicit caller result type (same name O and renamed R)
operator rb_out<O, T>(x: T) -> O
impl const fn rb_out(x: i64) -> bool => false
impl const fn rb_out<T>(x: T) -> CmpResult => CmpResult.greater

export const fn rb_p_same_cmp<O>() -> i64 requires O == CmpResult => convert<i64>(rb_out<O>(1))
export const fn rb_p_same_bool<O>() -> i64 requires O == bool => convert<i64>(rb_out<O>(1))
export const fn rb_p_rename_bool<R>() -> i64 requires R == bool => convert<i64>(rb_out<R>(1))
export const fn rb_p_rename_cmp<R>() -> i64 requires R == CmpResult => convert<i64>(rb_out<R>(1))

# R6 5828 P1 #2: symbolic member in caller membership constraint (`X in {Y, str}`)
operator rb_members<T, O>(x: T) -> O
impl const fn rb_members(x: i64) -> CmpResult => CmpResult.greater
impl const fn rb_members<T>(x: T) -> bool => true

export const fn rb_p_sym<X, Y>(x: X, witness: Y) -> i64 requires X in {Y, str} => convert<i64>(rb_members(x))
export const fn rb_p_sym_disj<X, Y>(x: X, witness: Y) -> i64 requires X in {Y, str} && Y == bool => convert<i64>(rb_members(x))

# R6 5828 P1 #3: TYPE-9 a composite tuple preserves `atomic<...>`
operator rb_tup<T>(const x: T) -> i64
impl fn rb_tup<T>(const x: T) -> i64 requires T != atomic<tuple<i64, i64>> { yield 0us: 10 }

export fn rb_p_tup() -> i64 {
    let d: tuple<i64, i64> = (1, 2)
    return rb_tup(d) + 1
}

# TYPE-16b: a tuple's delta is a type of its own, so `atomic<...>` of it is that delta.
# That excludes the temporal candidate, and the call of constants stays a value.
operator rb_dtup<T>(const x: T) -> i64
impl const fn rb_dtup<T>(const x: T) -> i64 => 5
impl fn rb_dtup<T>(const x: T) -> i64 requires T != atomic<delta<tuple<i64, i64>>> { yield 0us: 10 }

export fn rb_p_dtup() -> i64 {
    let d: delta<tuple<i64, i64>> = (1, 2)
    return rb_dtup(d) + 1
}

# Control: `delta<list<i64>>` is atomic (own delta type), so `atomic<delta<list<i64>>> == delta<list<i64>>`
operator rb_dlist<T>(const x: T) -> i64
impl const fn rb_dlist<T>(const x: T) -> i64 => 5
impl fn rb_dlist<T>(const x: T) -> i64 requires T != atomic<delta<list<i64>>> { yield 0us: 10 }

export fn rb_p_dlist() -> i64 {
    let d: delta<list<i64>> = delta<list<i64>>()
    return rb_dlist(d) + 1
}

# R6 5828 P2 #5: const-only vs mixed const/temporal private operator with symbolic graph operand
operator fr_value<T>(const x: T) -> i64
impl const fn fr_value<T>(const x: T) -> i64 => 5

export fn fr_p_only<X>(const x: X) -> i64 => fr_value(x) + 1

operator fr_mixed<T>(const x: T) -> i64
impl const fn fr_mixed<T>(const x: T) -> i64 => 5
impl fn fr_mixed(const x: i64) -> i64 { yield 0us: 10 }

export fn fr_p_mix<X>(const x: X) -> i64 => fr_mixed(x) + 1
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE)
            )
            self.assertEqual(code, 1)
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 4, msg=json.dumps(unexpected, indent=2))
            by_body = {f["body"]: f for f in unexpected}
            self.assertIn("export const fn rb_p_same_cmp<O>() -> i64", by_body)
            self.assertEqual(
                by_body["export const fn rb_p_same_cmp<O>() -> i64"]["operand_types"],
                ["CmpResult"],
            )
            self.assertIn("export const fn rb_p_rename_cmp<R>() -> i64", by_body)
            self.assertEqual(
                by_body["export const fn rb_p_rename_cmp<R>() -> i64"]["operand_types"],
                ["CmpResult"],
            )
            self.assertIn("export fn rb_p_tup() -> i64", by_body)
            self.assertIn("export fn rb_p_dlist() -> i64", by_body)

            unresolved = data["unresolved_calls"]
            self.assertEqual(len(unresolved), 2, msg=json.dumps(unresolved, indent=2))
            self.assertIn("export const fn rb_p_sym<X, Y>(x: X, witness: Y) -> i64", unresolved[0])
            self.assertIn("export fn fr_p_mix<X>(const x: X) -> i64", unresolved[1])

            for safe_body in (
                "export const fn rb_p_same_bool<O>() -> i64",
                "export const fn rb_p_rename_bool<R>() -> i64",
                "export const fn rb_p_sym_disj<X, Y>(x: X, witness: Y) -> i64",
                "export fn fr_p_only<X>(const x: X) -> i64",
                "export fn rb_p_dtup() -> i64",
            ):
                self.assertNotIn(safe_body, by_body)
                self.assertFalse(any(safe_body in u for u in unresolved), msg=unresolved)

            # Competing program `convert(bool) -> i64` gives `operator.ambiguous` at each protected bool site.
            ambiguity_cases = (
                (
                    "same_bool",
                    "rb_p_same_bool<bool>() == 0",
                    "export const fn rb_p_same_bool<O>() -> i64",
                    "convert<i64>(rb_out<O>(1))",
                ),
                (
                    "rename_bool",
                    "rb_p_rename_bool<bool>() == 0",
                    "export const fn rb_p_rename_bool<R>() -> i64",
                    "convert<i64>(rb_out<R>(1))",
                ),
                (
                    "sym_disj",
                    "rb_p_sym_disj(true, false) == 1",
                    "export const fn rb_p_sym_disj<X, Y>(x: X, witness: Y) -> i64",
                    "convert<i64>(rb_members(x))",
                ),
            )
            for tag, call_expr, body_header, protected_call in ambiguity_cases:
                amb_prog = td_path / f"amb_{tag}.hgl"
                amb_prog.write_text(
                    f"module probe_rb_amb_{tag}\n"
                    "impl const fn convert(x: bool) -> i64 => 99\n"
                    f"test t {{ assert {call_expr} }}\n",
                    encoding="utf-8",
                )
                chk_amb = subprocess.run(
                    [self.hgl_bin, "check", "--json", str(mut_core), str(amb_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                assert_ambiguous_at(self, chk_amb, core_hgl, body_header, protected_call)

            inner_core = td_path / "inner_ambiguity" / "hgl"
            shutil.copytree(mut_core, inner_core)
            inner_core_hgl = inner_core / "core" / "core.hgl"
            inner_core_hgl.write_text(
                inner_core_hgl.read_text(encoding="utf-8")
                + "\nimpl const fn rb_out(x: i64) -> bool => true\n"
                + "impl const fn rb_members<T>(x: T) -> bool => false\n",
                encoding="utf-8",
            )
            for tag, call_expr, body_header, protected_call in ambiguity_cases:
                inner_prog = td_path / f"inner_amb_{tag}.hgl"
                inner_prog.write_text(
                    f"module probe_rb_inner_amb_{tag}\n"
                    f"test t {{ assert {call_expr} }}\n",
                    encoding="utf-8",
                )
                chk_inner = subprocess.run(
                    [self.hgl_bin, "check", "--json", str(inner_core), str(inner_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(chk_inner.returncode, 0, msg=chk_inner.stdout + chk_inner.stderr)
                self.assertIn(
                    "operator.ambiguous",
                    {d["code"] for d in json.loads(chk_inner.stdout)["diagnostics"]},
                )
                with self.assertRaises(AssertionError, msg=f"{tag}: accepted an inner-operator ambiguity"):
                    assert_ambiguous_at(self, chk_inner, inner_core_hgl, body_header, protected_call)

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                helpers = (
                    "fn run_only_i() -> i64 => fr_p_only(1)\n"
                    "fn run_only_s() -> i64 => fr_p_only(\"a\")\n"
                    "fn run_mix_i() -> i64 => fr_p_mix(1)\n"
                    "fn run_mix_s() -> i64 => fr_p_mix(\"a\")\n"
                )
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_rb_5828_base\n"
                    + helpers
                    + "test t {\n"
                    "    assert rb_p_same_cmp<CmpResult>() == 2\n"
                    "    assert rb_p_same_bool<bool>() == 0\n"
                    "    assert rb_p_rename_bool<bool>() == 0\n"
                    "    assert rb_p_rename_cmp<CmpResult>() == 2\n"
                    "    assert rb_p_sym(1, 2) == 2\n"
                    "    assert rb_p_sym(\"a\", \"b\") == 1\n"
                    "    assert rb_p_sym_disj(true, false) == 1\n"
                    "    assert eval rb_p_tup() == [11]\n"
                    "    assert eval rb_p_dtup() == [6]\n"
                    "    assert eval rb_p_dlist() == [6]\n"
                    "    assert eval run_only_i() == [6]\n"
                    "    assert eval run_only_s() == [6]\n"
                    "    assert eval run_mix_i() == [11]\n"
                    "    assert eval run_mix_s() == [6]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "hgraph", "--test", "probe_rb_5828_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_rb_5828_redir\n"
                    "impl const fn convert(x: CmpResult) -> i64 => 81\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    + helpers
                    + "test t {\n"
                    "    assert rb_p_same_cmp<CmpResult>() == 81\n"
                    "    assert rb_p_same_bool<bool>() == 0\n"
                    "    assert rb_p_rename_bool<bool>() == 0\n"
                    "    assert rb_p_rename_cmp<CmpResult>() == 81\n"
                    "    assert rb_p_sym(1, 2) == 81\n"
                    "    assert rb_p_sym(\"a\", \"b\") == 1\n"
                    "    assert rb_p_sym_disj(true, false) == 1\n"
                    "    assert eval rb_p_tup() == [0]\n"
                    "    assert eval rb_p_dtup() == [6]\n"
                    "    assert eval rb_p_dlist() == [6]\n"
                    "    assert eval run_only_i() == [6]\n"
                    "    assert eval run_only_s() == [6]\n"
                    "    assert eval run_mix_i() == [0]\n"
                    "    assert eval run_mix_s() == [0]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "hgraph", "--test", "probe_rb_5828_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)


    def test_r6_5844_dependent_delta_struct_atomic_and_membership_intersection(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import check_core_bodies as ccb

        self.assertEqual(
            ccb.normalize_type("atomic<delta<QzQuote>>", struct_types={"QzQuote"}),
            "delta<QzQuote>",
        )

        with tempfile.TemporaryDirectory(prefix="core_200_r6_5844_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
# Dependent delta parameters must be normalized after T is bound, in either order.
operator rc_dep<T>(const a: T, const b: delta<T>) -> i64
impl fn rc_dep<T>(const a: T, const b: delta<T>) -> i64 { yield 0us: 10 }

operator rc_rev<T>(const b: delta<T>, const a: T) -> i64
impl fn rc_rev<T>(const b: delta<T>, const a: T) -> i64 { yield 0us: 10 }

export fn rc_p_dep() -> i64 {
    let d: delta<i64> = 2
    return rc_dep(1, d) + 1
}
export fn rc_p_rev() -> i64 {
    let d: delta<i64> = 2
    return rc_rev(d, 1) + 1
}

# TYPE-16 struct deltas retain their own atomic identity in candidate guards.
struct QzQuote { price: i64 }
operator rc_struct<T>(const x: T) -> i64
impl fn rc_struct<T>(const x: T) -> i64
    requires T == atomic<delta<QzQuote>> { yield 0us: 10 }

export fn rc_p_struct() -> i64 {
    let x: delta<QzQuote> = delta<QzQuote>(price: 1)
    return rc_struct(x) + 1
}

# Every membership clause must admit a candidate; symbolic alternatives are not string-intersected.
operator rc_members<T, O>(x: T) -> O
impl const fn rc_members(x: i64) -> CmpResult => CmpResult.greater
impl const fn rc_members<T>(x: T) -> bool => true

export const fn rc_p_inter<X, Y>(x: X, witness: Y) -> i64
    requires X in {Y, str} && X in {i64, str} => convert<i64>(rc_members(x))

# With Y=bool, the second clause excludes i64 and leaves str as the only useful instantiation.
export const fn rc_p_inter_bool<X, Y>(x: X, witness: Y) -> i64
    requires X in {Y, str} && X in {i64, str} && Y == bool => convert<i64>(rc_members(x))
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(self.hgl_bin, mut_core, "--baseline", str(BASELINE))
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            self.assertEqual(data["stale_baseline"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 3, msg=json.dumps(unexpected, indent=2))
            hit_bodies = {finding["body"] for finding in unexpected}
            self.assertEqual(
                hit_bodies,
                {
                    "export fn rc_p_dep() -> i64",
                    "export fn rc_p_rev() -> i64",
                    "export fn rc_p_struct() -> i64",
                },
            )
            unresolved = data["unresolved_calls"]
            self.assertEqual(len(unresolved), 1, msg=json.dumps(unresolved, indent=2))
            self.assertIn("export const fn rc_p_inter<X, Y>(x: X, witness: Y) -> i64", unresolved[0])
            safe_body = "export const fn rc_p_inter_bool<X, Y>(x: X, witness: Y) -> i64"
            self.assertNotIn(safe_body, hit_bodies)
            self.assertFalse(any(safe_body in item for item in unresolved))

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_rc_5844_base\n"
                    "test t {\n"
                    "    assert eval rc_p_dep() == [11]\n"
                    "    assert eval rc_p_rev() == [11]\n"
                    "    assert eval rc_p_struct() == [11]\n"
                    "    assert rc_p_inter(1, 2) == 2\n"
                    "    assert rc_p_inter(\"a\", 1) == 1\n"
                    "    assert rc_p_inter_bool(\"a\", false) == 1\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_rc_5844_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_rc_5844_redir\n"
                    "impl const fn convert(x: CmpResult) -> i64 => 81\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "test t {\n"
                    "    assert eval rc_p_dep() == [0]\n"
                    "    assert eval rc_p_rev() == [0]\n"
                    "    assert eval rc_p_struct() == [0]\n"
                    "    assert rc_p_inter(1, 2) == 81\n"
                    "    assert rc_p_inter(\"a\", 1) == 1\n"
                    "    assert rc_p_inter_bool(\"a\", false) == 1\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_rc_5844_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)


    def test_r6_5857_partially_bound_tuple_and_instantiated_struct_delta(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import check_core_bodies as ccb

        struct_types = {"SyQuote"}
        self.assertEqual(
            ccb.normalize_type("atomic<delta<SyQuote<i64>>>", struct_types=struct_types),
            "delta<SyQuote<i64>>",
        )
        self.assertEqual(
            ccb.normalize_type("delta<delta<SyQuote<i64>>>", struct_types=struct_types),
            "delta<SyQuote<i64>>",
        )
        self.assertIs(
            ccb._requires_types_equal(
                "delta<SyQuote<str>>",
                "delta<SyQuote<i64>>",
                struct_types=struct_types,
            ),
            False,
        )

        with tempfile.TemporaryDirectory(prefix="core_200_r6_5857_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
# A partially resolved tuple must bind its remaining independent type parameters.
operator sx_dep<T, U>(const a: T, const b: tuple<delta<T>, U>) -> i64
impl fn sx_dep<T, U>(const a: T, const b: tuple<delta<T>, U>) -> i64 { yield 0us: 10 }

operator sx_rev<T, U>(const b: tuple<delta<T>, U>, const a: T) -> i64
impl fn sx_rev<T, U>(const b: tuple<delta<T>, U>, const a: T) -> i64 { yield 0us: 10 }

operator sx_flip<T, U>(const a: T, const b: tuple<U, delta<T>>) -> i64
impl fn sx_flip<T, U>(const a: T, const b: tuple<U, delta<T>>) -> i64 { yield 0us: 10 }

export fn sx_p_dep() -> i64 {
    let p: tuple<i64, str> = (2, "s")
    return sx_dep(1, p) + 1
}
export fn sx_p_rev() -> i64 {
    let p: tuple<i64, str> = (2, "s")
    return sx_rev(p, 1) + 1
}
export fn sx_p_flip() -> i64 {
    let p: tuple<str, i64> = ("s", 2)
    return sx_flip(1, p) + 1
}

# An instantiated generic struct is recognized by declaration name without losing its arguments.
struct SyQuote<T> { price: T }
operator sy_source<T>(const x: T) -> i64
impl fn sy_source<T>(const x: T) -> i64
    requires T == atomic<delta<SyQuote<i64>>> { yield 0us: 10 }

export fn sy_p_struct() -> i64 {
    let x: delta<SyQuote<i64>> = delta<SyQuote<i64>>(price: 1)
    return sy_source(x) + 1
}
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(self.hgl_bin, mut_core, "--baseline", str(BASELINE))
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            self.assertEqual(data["stale_baseline"], [])
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 4, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(
                {finding["body"] for finding in unexpected},
                {
                    "export fn sx_p_dep() -> i64",
                    "export fn sx_p_rev() -> i64",
                    "export fn sx_p_flip() -> i64",
                    "export fn sy_p_struct() -> i64",
                },
            )

            bad_tuple_core = td_path / "bad_tuple" / "hgl"
            shutil.copytree(mut_core, bad_tuple_core)
            bad_tuple_hgl = bad_tuple_core / "core" / "core.hgl"
            bad_tuple_hgl.write_text(
                bad_tuple_hgl.read_text(encoding="utf-8")
                + """
export fn sx_p_bad_tuple() -> i64 {
    let p: tuple<str, str> = ("s", "s")
    return sx_dep(1, p) + 1
}
""",
                encoding="utf-8",
            )
            chk_bad_tuple = subprocess.run(
                [self.hgl_bin, "check", "--json", str(bad_tuple_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(chk_bad_tuple.returncode, 0)
            self.assertIn(
                "operator.no_candidate",
                {d["code"] for d in json.loads(chk_bad_tuple.stdout)["diagnostics"]},
            )

            bad_struct_core = td_path / "bad_struct" / "hgl"
            shutil.copytree(mut_core, bad_struct_core)
            bad_struct_hgl = bad_struct_core / "core" / "core.hgl"
            bad_struct_hgl.write_text(
                bad_struct_hgl.read_text(encoding="utf-8")
                + """
export fn sy_p_bad_struct() -> i64 {
    let x: delta<SyQuote<str>> = delta<SyQuote<str>>(price: "s")
    return sy_source(x) + 1
}
""",
                encoding="utf-8",
            )
            chk_bad_struct = subprocess.run(
                [self.hgl_bin, "check", "--json", str(bad_struct_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(chk_bad_struct.returncode, 0)
            self.assertIn(
                "operator.no_candidate",
                {d["code"] for d in json.loads(chk_bad_struct.stdout)["diagnostics"]},
            )

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_sx_5857_base\n"
                    "test t {\n"
                    "    assert eval sx_p_dep() == [11]\n"
                    "    assert eval sx_p_rev() == [11]\n"
                    "    assert eval sx_p_flip() == [11]\n"
                    "    assert eval sy_p_struct() == [11]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_sx_5857_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_sx_5857_redir\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "test t {\n"
                    "    assert eval sx_p_dep() == [0]\n"
                    "    assert eval sx_p_rev() == [0]\n"
                    "    assert eval sx_p_flip() == [0]\n"
                    "    assert eval sy_p_struct() == [0]\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_sx_5857_redir::t", str(mut_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)


    def test_arch_5882_r6_5895_remaining_groups(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import check_core_bodies as ccb

        self.assertEqual(ccb.substitute_type("T?", {"T": "i64?"}), "i64?")
        self.assertEqual(ccb.normalize_type("any?"), "any")
        self.assertEqual(ccb.normalize_type("delta<rolling_window<i64, 5>?>"), "i64")
        self.assertEqual(ccb.normalize_type("delta<atomic<list<i64>>?>"), "list<i64>")
        self.assertEqual(ccb.normalize_type("delta<signal?>"), "signal")
        self.assertEqual(
            ccb.normalize_type("delta<NativeBox<i64>>", non_composite_named={"NativeBox"}),
            "NativeBox<i64>",
        )
        self.assertTrue(ccb.concrete_type_may_widen_to("i64", "delta<i64?>", {}))
        self.assertTrue(
            ccb.concrete_type_may_widen_to(
                "CmpResult",
                "delta<CmpResult?>",
                {},
                non_composite_named={"CmpResult"},
            )
        )
        self.assertTrue(ccb.exact_param_may_match("list<i64, 2>", "list<i64>"))
        self.assertFalse(ccb.exact_param_match("list<i64, 2>", "list<i64>"))

        with tempfile.TemporaryDirectory(prefix="core_200_arch_5882_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
# 1: chained deferrals, dependent const extents, and nullable idempotence.
operator ar_chain<A, B, C>(const d: A, const p: B, const a: C) -> i64
impl fn ar_chain<T, U>(const d: delta<U>, const p: tuple<delta<T>, U>, const a: T) -> i64 { yield 0us: 10 }
export fn ar_chain_sum() -> i64 {
    let p: tuple<i64, str> = (2, "v")
    return ar_chain("v", p, 1) + 1
}

operator au_chain<A, B, C>(const a: A, const p: B, const d: C) -> i64
impl fn au_chain<T, U>(const a: T, const p: tuple<delta<T>, U>, const d: delta<U>) -> i64 { yield 0us: 10 }
export fn au_cs() -> i64 {
    let p: tuple<i64, str> = (2, "v")
    return au_chain(1, p, "v") + 1
}
operator au_ln<A, B>(const a: A, const p: B) -> i64
impl fn au_ln<T, const N: i64>(const a: T, const p: list<delta<T>, N>) -> i64 requires N == 2 { yield 0us: 10 }
export fn au_ls() -> i64 {
    let p: list<i64, 2> = [2, 3]
    return au_ln(1, p) + 1
}

operator ar_opt<T>(const x: T) -> i64
impl fn ar_opt<T>(const x: T) -> i64 requires T == T? { yield 0us: 10 }
export fn ar_opt_sum() -> i64 {
    let b: i64? = 2
    return ar_opt(b) + 1
}

# 2: delta<V> -> delta<V?> widening and struct-aware caller exclusions.
operator ar_wid<T>(const x: T) -> i64
impl fn ar_wid(const x: delta<i64?>) -> i64 { yield 0us: 10 }
export fn ar_wid_sum() -> i64 => ar_wid(1) + 1

operator r6_enum_wid<T>(const x: T) -> i64
impl fn r6_enum_wid(const x: delta<CmpResult?>) -> i64 { yield 0us: 10 }
export fn r6_enum_wid_sum() -> i64 => r6_enum_wid(CmpResult.greater) + 1

struct ArCell { value: i64 }
operator ar_ne<I, O>(x: I) -> O
impl const fn ar_ne(x: delta<ArCell>) -> CmpResult => CmpResult.greater
impl const fn ar_ne<T>(x: T) -> bool => true
export const fn ar_ne_result<X>(x: X) -> i64
    requires X != atomic<delta<ArCell>> => convert<i64>(ar_ne(x))

# 3: temporal returns in scalar composition and output matching before input ranking.
operator ar_phase<I, O>(const x: I) -> O
impl const fn ar_phase<T>(const x: T) -> bool => true
impl fn ar_phase(const x: i64) -> CmpResult { yield 0us: CmpResult.greater }
export operator ar_conv<T>(x: T) -> i64
impl fn ar_conv<T>(x: T) -> i64 { when valid(x) { return 2 } }
impl fn ar_conv(x: bool) -> i64 { when valid(x) { return 1 } }
export fn ar_phase_result() -> i64 => ar_conv(ar_phase(1))

operator am_choice<I, O>(const x: I) -> O
impl const fn am_choice<T, R>(const x: T) -> list<R> => []
impl fn am_choice<T>(const x: T) -> i64 { yield 0us: 10 }
export fn am_sum() -> i64 {
    let v: i64 = am_choice(1)
    return v + 1
}

# 4: symbolic and transitively constrained callers retain structural candidates.
operator ar_pat<I, O>(x: I) -> O
impl const fn ar_pat<E>(x: list<E>) -> CmpResult => CmpResult.greater
impl const fn ar_pat<T>(x: T) -> bool => true
export const fn ar_unbound<X>(x: X) -> i64 => convert<i64>(ar_pat(x))
export const fn ar_bound<X>(x: X) -> i64 requires X == list<i64> => convert<i64>(ar_pat(x))
export const fn ar_pat_result() -> i64 {
    let x: list<i64> = [1, 2]
    return ar_unbound(x)
}
export const fn ar_pat_result2() -> i64 {
    let x: list<i64> = [1, 2]
    return ar_bound(x)
}
export const fn am_c<X, Y>(x: X, y: Y) -> i64
    requires X == list<Y> && Y == i64 => convert<i64>(ar_pat(x))
export const fn am_t() -> i64 {
    let x: list<i64> = [1, 2]
    return am_c(x, 1)
}

# 5: a fixed-size list at an unsized value parameter.
operator ar_fixed<I, O>(x: I) -> O
impl const fn ar_fixed(x: list<i64>) -> CmpResult => CmpResult.greater
impl const fn ar_fixed<T>(x: T) -> bool => true
export const fn ar_fx(x: list<i64, 2>) -> i64 => convert<i64>(ar_fixed(x))

# 6: disjunctions and negated conjunctions do not guarantee one branch's requirement.
operator ar_choice<I, O>(x: I) -> O
impl const fn ar_choice(x: i64) -> CmpResult => CmpResult.greater
impl const fn ar_choice<T>(x: T) -> bool => true
export const fn ar_disj<T>(x: T) -> i64
    requires T == i64 || (ar_choice(T) -> bool) => convert<i64>(ar_choice(x))
operator am_neg<I, O>(x: I) -> O
impl const fn am_neg(x: i64) -> CmpResult => CmpResult.greater
impl const fn am_neg<T>(x: T) -> bool => true
export const fn am_out<T>(x: T) -> i64
    requires !(T != i64 && !(am_neg(T) -> bool)) => convert<i64>(am_neg(x))

# 7: receiver generic arguments determine member types, not caller type parameters.
export operator ar_field<V>(x: V) -> i64
impl const fn ar_field<V>(x: V) -> i64 => 2
export const fn ar_mark<T>(w: T) -> i64 requires ar_field(T?) -> i64 {
    let m = Marked<CmpResult>(value: CmpResult.greater, ticked: false)
    return ar_field(m.value)
}
export const fn ar_exact<T>(w: T) -> i64 requires convert(T?) -> i64 {
    let m = Marked<CmpResult>(value: CmpResult.greater, ticked: false)
    return convert<i64>(m.value)
}
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(self.hgl_bin, mut_core, "--baseline", str(BASELINE))
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            self.assertEqual(data["stale_baseline"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 9, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(
                {finding["body"] for finding in unexpected},
                {
                    "export fn ar_chain_sum() -> i64",
                    "export fn au_cs() -> i64",
                    "export fn au_ls() -> i64",
                    "export fn ar_opt_sum() -> i64",
                    "export fn ar_wid_sum() -> i64",
                    "export fn r6_enum_wid_sum() -> i64",
                    "export fn am_sum() -> i64",
                    "export const fn ar_mark<T>(w: T) -> i64",
                    "export const fn ar_exact<T>(w: T) -> i64",
                },
            )
            unresolved = data["unresolved_calls"]
            self.assertEqual(len(unresolved), 7, msg=json.dumps(unresolved, indent=2))
            for body in (
                "export const fn ar_unbound<X>(x: X) -> i64",
                "export const fn ar_bound<X>(x: X) -> i64",
                "export const fn am_c<X, Y>(x: X, y: Y) -> i64",
                "export const fn ar_fx(x: list<i64, 2>) -> i64",
                "export const fn ar_disj<T>(x: T) -> i64",
                "export const fn am_out<T>(x: T) -> i64",
            ):
                self.assertTrue(any(body in item for item in unresolved), msg=body)
            safe_body = "export const fn ar_ne_result<X>(x: X) -> i64"
            self.assertFalse(any(safe_body in item for item in unresolved))
            self.assertNotIn(safe_body, {finding["body"] for finding in unexpected})

            amb_prog = td_path / "structneq_amb.hgl"
            amb_prog.write_text(
                "module probe_ar_ne_amb\n"
                "impl const fn convert(x: bool) -> i64 => 99\n"
                "test t { assert ar_ne_result(\"x\") == 1 }\n",
                encoding="utf-8",
            )
            chk_amb = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core), str(amb_prog)],
                capture_output=True,
                text=True,
                check=False,
            )
            assert_ambiguous_at(self, chk_amb, core_hgl, safe_body, "convert<i64>(ar_ne(x))")

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                assertions = (
                    "    assert eval ar_chain_sum() == [ADD]\n"
                    "    assert eval au_cs() == [ADD]\n"
                    "    assert eval au_ls() == [ADD]\n"
                    "    assert eval ar_opt_sum() == [ADD]\n"
                    "    assert eval ar_wid_sum() == [ADD]\n"
                    "    assert eval r6_enum_wid_sum() == [ADD]\n"
                    "    assert eval am_sum() == [ADD]\n"
                    "    assert eval ar_phase_result() == [PHASE]\n"
                    "    assert ar_pat_result() == CONV\n"
                    "    assert ar_pat_result2() == CONV\n"
                    "    assert ar_unbound(1) == 1\n"
                    "    assert am_t() == CONV\n"
                    "    assert ar_fx([1, 2]) == CONV\n"
                    "    assert ar_disj(1) == CONV\n"
                    "    assert ar_disj(\"x\") == 1\n"
                    "    assert am_out(1) == CONV\n"
                    "    assert am_out(\"x\") == 1\n"
                    "    assert ar_mark(1) == CONV\n"
                    "    assert ar_exact(true) == CONV\n"
                    "    assert ar_ne_result(\"x\") == 1\n"
                )
                overrides = (
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "impl const fn convert(x: CmpResult) -> i64 => 81\n"
                    "impl const fn convert(x: CmpResult?) -> i64 => 81\n"
                    "impl fn ar_conv(x: CmpResult) -> i64 { when valid(x) { return 81 } }\n"
                    "impl const fn ar_field(x: CmpResult?) -> i64 => 81\n"
                )
                for label, add, phase, conv, extra in (
                    ("base", "11", "2", "2", ""),
                    ("redir", "0", "81", "81", overrides),
                ):
                    prog = td_path / f"{label}.hgl"
                    prog.write_text(
                        f"module probe_arch_5882_{label}\n"
                        + extra
                        + "test t {\n"
                        + assertions.replace("ADD", add).replace("PHASE", phase).replace("CONV", conv)
                        + "}\n",
                        encoding="utf-8",
                    )
                    run = subprocess.run(
                        [self.hgl_bin, "test", "--target", "cpp", "--test", f"probe_arch_5882_{label}::t", str(mut_core), str(prog)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(run.returncode, 0, msg=run.stdout + run.stderr)

    def test_arch_5882_temporal_fixed_list_with_compiler_1086(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_arch_5882_tfix_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
operator am_list<I>(const x: I) -> i64
impl fn am_list(const x: list<i64>) -> i64 { yield 0us: 10 }
export fn am_ls() -> i64 {
    let a: list<i64, 2> = [1, 2]
    return am_list(a) + 1
}
""",
                encoding="utf-8",
            )
            code, data = run_checker(self.hgl_bin, mut_core, "--baseline", str(BASELINE))
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            self.assertEqual(data["unresolved_calls"], [])
            self.assertEqual(len(data["unexpected"]), 1, msg=json.dumps(data["unexpected"], indent=2))
            self.assertEqual(data["unexpected"][0]["body"], "export fn am_ls() -> i64")

            r7_bin = os.environ.get("HGL_BIN_R7")
            if r7_bin is None:
                return
            chk = subprocess.run(
                [r7_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)
            if os.environ.get("HGL_RUN_CPP_TESTS") != "1":
                return
            for label, expected, override in (
                ("base", "11", ""),
                ("redir", "0", "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"),
            ):
                prog = td_path / f"{label}.hgl"
                prog.write_text(
                    f"module probe_arch_5882_tfix_{label}\n"
                    + override
                    + f"test t {{ assert eval am_ls() == [{expected}] }}\n",
                    encoding="utf-8",
                )
                run = subprocess.run(
                    [r7_bin, "test", "--target", "cpp", "--test", f"probe_arch_5882_tfix_{label}::t", str(mut_core), str(prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run.returncode, 0, msg=run.stdout + run.stderr)


    def test_arch_5946_structural_return_members_and_named_format(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_arch_5946_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
# A pattern-bound return type stays an unknown competitor for symbolic callers.
operator sneak_ret2<I, O>(x: I) -> O
impl const fn sneak_ret2<E>(x: list<E>) -> E => x[0]
impl const fn sneak_ret2<T>(x: T) -> bool => true
export const fn bad_sneak2<X>(x: X) -> i64 => convert<i64>(sneak_ret2(x))

# Inferred constructor arguments must determine Marked's field type.
export const fn bad_inferred_marked<T>(w: T) -> i64 requires convert(T?) -> i64 {
    let m = Marked(value: CmpResult.greater, ticked: false)
    return convert<i64>(m.value)
}

# Inherited fields resolve through the instantiated base declaration.
abstract struct BaseInt<T> { value: T }
struct SubInt : BaseInt<i64> { ticked: bool }
export const fn good_inherited() -> bool {
    let m = SubInt(value: 2, ticked: false)
    return convert<bool>(m.value)
}
abstract struct R6Parent<T> { value: T }
struct R6Child<T> : R6Parent<T> { extra: bool }
export const fn good_inferred_child() -> bool {
    let m = R6Child(value: 2, extra: false)
    return convert<bool>(m.value)
}
export const fn good_explicit_child() -> bool {
    let m = R6Child<i64>(value: 2, extra: false)
    return convert<bool>(m.value)
}

# #201: named-pack operands remain resolved and require a temporal probe.
export fn fmt_named_body(bid: i64, ask: i64) -> str =>
    format("{*} / {*ask}", bid, ask: ask)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE), "--verify-probes"
            )
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            self.assertEqual(data["stale_baseline"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 2, msg=json.dumps(unexpected, indent=2))
            by_body = {finding["body"]: finding for finding in unexpected}
            self.assertIn("export const fn bad_inferred_marked<T>(w: T) -> i64", by_body)
            fmt_body = "export fn fmt_named_body(bid: i64, ask: i64) -> str"
            self.assertIn(fmt_body, by_body)
            self.assertEqual(by_body[fmt_body]["operator"], "format")
            self.assertEqual(by_body[fmt_body]["operand_types"], ["str", "i64", "i64"])
            self.assertNotIn("export const fn good_inherited() -> bool", by_body)
            self.assertNotIn("export const fn good_inferred_child() -> bool", by_body)
            self.assertNotIn("export const fn good_explicit_child() -> bool", by_body)

            unresolved = data["unresolved_calls"]
            self.assertEqual(len(unresolved), 1, msg=json.dumps(unresolved, indent=2))
            self.assertIn("export const fn bad_sneak2<X>(x: X) -> i64", unresolved[0])
            self.assertFalse(any("good_inherited" in item for item in unresolved))
            self.assertFalse(any("good_inferred_child" in item for item in unresolved))
            self.assertFalse(any("good_explicit_child" in item for item in unresolved))

            probes = data["probe_verifications"]
            self.assertTrue(probes, msg=json.dumps(data, indent=2))
            self.assertTrue(
                all(probe["probe_accepted_without_errors"] for probe in probes),
                msg=json.dumps(probes, indent=2),
            )

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                for label, expected, overrides in (
                    ("base", "2", ""),
                    (
                        "redir",
                        "81",
                        "impl const fn convert(x: CmpResult) -> i64 => 81\n"
                        "impl const fn convert(x: CmpResult?) -> i64 => 81\n",
                    ),
                ):
                    prog = td_path / f"{label}.hgl"
                    prog.write_text(
                        f"module probe_arch_5946_{label}\n"
                        + overrides
                        + "test t {\n"
                        + f"    assert bad_sneak2([CmpResult.greater]) == {expected}\n"
                        + f"    assert bad_inferred_marked(true) == {expected}\n"
                        + "    assert bad_sneak2(1) == 1\n"
                        + "    assert good_inherited()\n"
                        + "    assert good_inferred_child()\n"
                        + "    assert good_explicit_child()\n"
                        + "}\n",
                        encoding="utf-8",
                    )
                    run = subprocess.run(
                        [self.hgl_bin, "test", "--target", "cpp", "--test", f"probe_arch_5946_{label}::t", str(mut_core), str(prog)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(run.returncode, 0, msg=run.stdout + run.stderr)


    def test_r6_5951_nullable_tuple_delta_widening(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import check_core_bodies as ccb

        self.assertTrue(
            ccb.unify_type_pattern(
                "delta<tuple<CmpResult, i64>?>",
                "tuple<CmpResult?, i64?>",
                frozenset({"U"}),
                {},
                allow_widening=True,
                non_composite_named={"CmpResult"},
            )
        )
        self.assertFalse(
            ccb.unify_type_pattern(
                "delta<tuple<CmpResult, i64>?>",
                "tuple<str, str>",
                frozenset({"U"}),
                {},
                allow_widening=True,
                non_composite_named={"CmpResult"},
            )
        )

        with tempfile.TemporaryDirectory(prefix="core_200_r6_5951_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            fixture = """
operator r6_tuple_wid<I, U>(const x: I, const y: U) -> i64
impl fn r6_tuple_wid<U>(const x: delta<tuple<CmpResult, i64>?>, const y: U) -> i64 { yield 0us: 10 }
"""
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + fixture
                + """
export fn r6_tuple_sum() -> i64 {
    let x: delta<tuple<CmpResult, i64>> = (CmpResult.greater, 1)
    return r6_tuple_wid(x, true) + 1
}
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(self.hgl_bin, mut_core, "--baseline", str(BASELINE))
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            self.assertEqual(data["unresolved_calls"], [])
            self.assertEqual(len(data["unexpected"]), 1, msg=json.dumps(data["unexpected"], indent=2))
            self.assertEqual(data["unexpected"][0]["body"], "export fn r6_tuple_sum() -> i64")
            self.assertEqual(data["unexpected"][0]["operator"], "add_")

            bad_core = td_path / "bad" / "hgl"
            shutil.copytree(mut_core, bad_core)
            bad_hgl = bad_core / "core" / "core.hgl"
            bad_hgl.write_text(
                bad_hgl.read_text(encoding="utf-8")
                + """
export fn r6_tuple_bad() -> i64 {
    let x: tuple<str, str> = ("s", "s")
    return r6_tuple_wid(x, true) + 1
}
""",
                encoding="utf-8",
            )
            chk_bad = subprocess.run(
                [self.hgl_bin, "check", "--json", str(bad_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(chk_bad.returncode, 0)
            self.assertIn(
                "operator.no_candidate",
                {d["code"] for d in json.loads(chk_bad.stdout)["diagnostics"]},
            )

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                for label, expected, override in (
                    ("base", "11", ""),
                    ("redir", "0", "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"),
                ):
                    prog = td_path / f"{label}.hgl"
                    prog.write_text(
                        f"module probe_r6_5951_{label}\n"
                        + override
                        + f"test t {{ assert eval r6_tuple_sum() == [{expected}] }}\n",
                        encoding="utf-8",
                    )
                    run = subprocess.run(
                        [self.hgl_bin, "test", "--target", "cpp", "--test", f"probe_r6_5951_{label}::t", str(mut_core), str(prog)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(run.returncode, 0, msg=run.stdout + run.stderr)


    def test_r6_5973_mixed_positional_format_probe(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import check_core_bodies as ccb

        with tempfile.TemporaryDirectory(prefix="core_200_r6_5973_mixed_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export fn fmt_mixed_body(x: i64, y: str, k: bool) -> str =>
    format("{} {} {r6key}", x, y, r6key: k)
export fn fmt_two_i64_body(x: i64, y: i64, k: bool) -> str =>
    format("{} {} {r6key}", x, y, r6key: k)
export const fn fmt_const_mixed_body(x: i64, y: str, k: bool) -> str =>
    format("{} {} {r6key}", x, y, r6key: k)
export const fn fmt_const_two_i64_body(x: i64, y: i64, k: bool) -> str =>
    format("{} {} {r6key}", x, y, r6key: k)
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(
                self.hgl_bin, mut_core, "--baseline", str(BASELINE), "--verify-probes"
            )
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            self.assertEqual(data["unresolved_calls"], [])
            self.assertEqual(len(data["unexpected"]), 4, msg=json.dumps(data["unexpected"], indent=2))
            by_body = {finding["body"]: finding for finding in data["unexpected"]}
            finding_json = by_body["export fn fmt_mixed_body(x: i64, y: str, k: bool) -> str"]
            self.assertEqual(finding_json["operator"], "format")
            self.assertEqual(finding_json["operand_types"], ["str", "i64", "str", "bool"])
            self.assertTrue(
                all(p["probe_accepted_without_errors"] for p in data["probe_verifications"]),
                msg=json.dumps(data["probe_verifications"], indent=2),
            )

            index, findings, _bodies, _calls, _unresolved = ccb.audit_core(mut_core, self.hgl_bin)
            finding = next(f for f in findings if f.body == "export fn fmt_mixed_body(x: i64, y: str, k: bool) -> str")
            self.assertIsNone(ccb.synthesize_probe_for_finding(index, finding))
            control = next(f for f in findings if f.body == "export fn fmt_two_i64_body(x: i64, y: i64, k: bool) -> str")
            probe_source = ccb.synthesize_probe_for_finding(index, control)
            self.assertIsNotNone(probe_source)
            self.assertIn("args: ...i64{2}", probe_source)
            const_mixed = next(f for f in findings if f.body == "export const fn fmt_const_mixed_body(x: i64, y: str, k: bool) -> str")
            self.assertIsNone(ccb.synthesize_probe_for_finding(index, const_mixed))
            const_control = next(f for f in findings if f.body == "export const fn fmt_const_two_i64_body(x: i64, y: i64, k: bool) -> str")
            const_probe = ccb.synthesize_probe_for_finding(index, const_control)
            self.assertIsNotNone(const_probe)
            self.assertIn("args: ...i64{2}", const_probe)
            self.assertIn('"r6key" in arg_keys(Ks)', const_probe)

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_r6_5973_base\n"
                    + "test t {\n"
                    + "    assert eval fmt_mixed_body(x: [7], y: [\"hi\"], k: [true]) == [\"7 hi true\"]\n"
                    + "    assert eval fmt_two_i64_body(x: [7], y: [8], k: [true]) == [\"7 8 true\"]\n"
                    + "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_r6_5973_base::t", str(mut_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                probe_prog = td_path / "probe.hgl"
                probe_prog.write_text(
                    probe_source
                    + "test t {\n"
                    + "    assert eval fmt_mixed_body(x: [7], y: [\"hi\"], k: [true]) == [\"7 hi true\"]\n"
                    + "    assert eval fmt_two_i64_body(x: [7], y: [8], k: [true]) == [\"\"]\n"
                    + "}\n",
                    encoding="utf-8",
                )
                run_probe = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_redirect_check::t", str(mut_core), str(probe_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_probe.returncode, 0, msg=run_probe.stdout + run_probe.stderr)


    def test_arch_5994_instantiated_bases_and_wrap_seq(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_arch_5994_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export abstract struct BaseG<T> { value: T }
export struct SubParam<U> : BaseG<U> { extra: i64 }
operator inh_conc_src<X>(const x: X) -> i64
impl fn inh_conc_src(const x: BaseG<CmpResult>) -> i64 { yield 0us: 10 }
operator inh_dep_src<A, X>(const a: A, const x: X) -> i64
impl fn inh_dep_src<T>(const a: T, const x: BaseG<T>) -> i64 { yield 0us: 10 }

export fn sum_sub_param_conc() -> i64 {
    let s = SubParam<CmpResult>(value: CmpResult.greater, extra: 1)
    return inh_conc_src(s) + 1
}
export fn sum_sub_param_dep() -> i64 {
    let s = SubParam<CmpResult>(value: CmpResult.greater, extra: 1)
    return inh_dep_src(CmpResult.greater, s) + 1
}
export const fn good_sub_join(flag: bool, b0: BaseG<i64>) -> bool {
    let v = if flag { SubParam<i64>(value: 2, extra: 1) } else { b0 }
    return convert<bool>(v.value)
}

export struct WrapSeq<T> { items: list<T> }
export const fn bad_wrap_seq<T>(w: T) -> i64 requires convert(T) -> i64 {
    let m = WrapSeq(items: [CmpResult.greater])
    return convert<i64>(m.items[0])
}
export const fn bad_wrap_seq_explicit<T>(w: T) -> i64 requires convert(T) -> i64 {
    let m = WrapSeq<CmpResult>(items: [CmpResult.greater])
    return convert<i64>(m.items[0])
}
export const fn good_wrap_seq() -> bool {
    let m = WrapSeq(items: [2])
    return convert<bool>(m.items[0])
}
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(self.hgl_bin, mut_core, "--baseline", str(BASELINE))
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            self.assertEqual(data["unresolved_calls"], [])
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 4, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(
                {finding["body"] for finding in unexpected},
                {
                    "export fn sum_sub_param_conc() -> i64",
                    "export fn sum_sub_param_dep() -> i64",
                    "export const fn bad_wrap_seq<T>(w: T) -> i64",
                    "export const fn bad_wrap_seq_explicit<T>(w: T) -> i64",
                },
            )

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                for label, expected, overrides in (
                    ("base", "2", ""),
                    (
                        "redir",
                        "81",
                        "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                        "impl const fn convert(x: CmpResult) -> i64 => 81\n",
                    ),
                ):
                    add_result = "0" if label == "redir" else "11"
                    prog = td_path / f"{label}.hgl"
                    prog.write_text(
                        f"module probe_arch_5994_{label}\n"
                        + overrides
                        + "test t {\n"
                        + f"    assert eval sum_sub_param_conc() == [{add_result}]\n"
                        + f"    assert eval sum_sub_param_dep() == [{add_result}]\n"
                        + f"    assert bad_wrap_seq(true) == {expected}\n"
                        + f"    assert bad_wrap_seq_explicit(true) == {expected}\n"
                        + "    assert good_sub_join(true, SubParam<i64>(value: 2, extra: 1))\n"
                        + "    assert good_sub_join(false, SubParam<i64>(value: 2, extra: 1))\n"
                        + "    assert good_wrap_seq()\n"
                        + "}\n",
                        encoding="utf-8",
                    )
                    run = subprocess.run(
                        [self.hgl_bin, "test", "--target", "cpp", "--test", f"probe_arch_5994_{label}::t", str(mut_core), str(prog)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(run.returncode, 0, msg=run.stdout + run.stderr)


    def test_r6_6016_dict_entries_and_contextual_set(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_r6_6016_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export const fn r6_dict_entry() -> dict<str, i64> =>
    ["ok": 1, "result": convert<i64>(CmpResult.greater)]

operator r6_set_src<X>(const x: X) -> i64
impl fn r6_set_src(const x: set<CmpResult>) -> i64 { yield 0us: 10 }
impl const fn r6_set_src(const x: str) -> i64 => 40
export fn r6_contextual_set() -> i64 => r6_set_src([CmpResult.greater]) + 1

operator r6_list_set_src<X>(const x: X) -> i64
impl fn r6_list_set_src<T>(const x: list<T>) -> i64 { yield 0us: 10 }
impl const fn r6_list_set_src(const x: set<str>) -> i64 => 40
export fn r6_list_set_context() -> i64 => r6_list_set_src([CmpResult.greater]) + 1

export struct WrapSeq<T> { items: list<T> }
export const fn good_wrap_seq() -> bool {
    let m = WrapSeq(items: [2])
    return convert<bool>(m.items[0])
}
export const fn good_wrap_numeric_inferred() -> bool {
    let m = WrapSeq(items: [1, 2.5])
    return convert<bool>(m.items[0])
}
export const fn good_wrap_numeric_explicit() -> bool {
    let m = WrapSeq<f64>(items: [1, 2.5])
    return convert<bool>(m.items[0])
}
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(self.hgl_bin, mut_core, "--baseline", str(BASELINE))
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 3, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(
                {finding["body"] for finding in unexpected},
                {
                    "export const fn r6_dict_entry() -> dict<str, i64>",
                    "export fn r6_contextual_set() -> i64",
                    "export fn r6_list_set_context() -> i64",
                },
            )
            self.assertEqual(data["unresolved_calls"], [])

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                for label, expected, overrides in (
                    ("base", "2", ""),
                    (
                        "redir",
                        "81",
                        "impl const fn convert(x: CmpResult) -> i64 => 81\n"
                        "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n",
                    ),
                ):
                    add_result = "0" if label == "redir" else "11"
                    prog = td_path / f"{label}.hgl"
                    prog.write_text(
                        f"module probe_r6_6016_{label}\n"
                        + overrides
                        + "test t {\n"
                        + f"    assert r6_dict_entry()[\"result\"] == {expected}\n"
                        + f"    assert eval r6_contextual_set() == [{add_result}]\n"
                        + f"    assert eval r6_list_set_context() == [{add_result}]\n"
                        + "    assert good_wrap_seq()\n"
                        + "    assert good_wrap_numeric_inferred()\n"
                        + "    assert good_wrap_numeric_explicit()\n"
                        + "}\n",
                        encoding="utf-8",
                    )
                    run = subprocess.run(
                        [self.hgl_bin, "test", "--target", "cpp", "--test", f"probe_r6_6016_{label}::t", str(mut_core), str(prog)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(run.returncode, 0, msg=run.stdout + run.stderr)


    def test_arch_6038_crossed_candidates_are_ambiguous(self) -> None:
        # GEN-5 R6, GEN-12a: each candidate is more specific in a different part.
        cases = (
            (
                "export fn bad_gen_sized() -> i64",
                "src_gen_sized([1])",
                """
operator src_gen_sized<X>(const x: X) -> i64
impl fn src_gen_sized<T>(const x: list<T, 1>) -> i64 { yield 0us: 10 }
impl const fn src_gen_sized(const x: list<i64>) -> i64 => 20
export fn bad_gen_sized() -> i64 => src_gen_sized([1]) + 1
""",
            ),
            (
                "export fn bad_exact_gen_fixed() -> i64",
                "exact_gen_fixed([1])",
                """
operator exact_gen_fixed<X>(const x: X) -> i64
impl const fn exact_gen_fixed<T>(const x: list<T, 1>) -> i64 => 20
impl fn exact_gen_fixed(const x: list<i64>) -> i64 { yield 0us: 10 }
export fn bad_exact_gen_fixed() -> i64 => exact_gen_fixed([1]) + 1
""",
            ),
            (
                "export fn bad_second_fixed() -> i64",
                "src_second_fixed([1], [2], 3)",
                """
operator src_second_fixed<X, Y, Z>(const x: X, const y: Y, const z: Z) -> i64
impl fn src_second_fixed<T>(const x: list<i64>, const y: list<i64, 1>, const z: T) -> i64 { yield 0us: 10 }
impl const fn src_second_fixed(const x: list<i64>, const y: list<i64>, const z: i64, const extra: i64 = 0) -> i64 => 20
export fn bad_second_fixed() -> i64 => src_second_fixed([1], [2], 3) + 1
""",
            ),
        )
        for body_header, call_text, source in cases:
            with self.subTest(call=call_text), tempfile.TemporaryDirectory(
                prefix="core_677_crossed_"
            ) as td:
                mut_core = copy_core_tree(Path(td))
                core_hgl = mut_core / "core" / "core.hgl"
                core_hgl.write_text(
                    core_hgl.read_text(encoding="utf-8") + source, encoding="utf-8"
                )
                chk = subprocess.run(
                    [self.hgl_bin, "check", "--json", str(mut_core)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                assert_ambiguous_at(self, chk, core_hgl, body_header, call_text)

    def test_arch_6038_sequence_literals_and_wrap_dict(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import check_core_bodies as ccb

        auditor = object.__new__(ccb.BodyAuditor)
        auditor.index = SimpleNamespace(
            struct_bases={}, struct_types=set(), struct_generic_params={}
        )
        auditor.non_composite_named = frozenset()
        auditor.generic_params = frozenset()
        auditor.const_generic_names = frozenset()
        auditor.caller_type_eqs = {}
        auditor.caller_type_neqs = {}
        auditor.caller_type_in = {}
        auditor.caller_const_eqs = {}
        pack = ccb.ParamSpec(
            "rest", "...f64", True, False, False, False, pack_element_type="f64{2}"
        )
        candidate = ccb.CandidateSpec(
            op="pack",
            phase="const",
            rel_path="test.hgl",
            line=1,
            signature="pack",
            generic_type_params=frozenset(),
            const_generic_params=(),
            config_params=(),
            value_params=(pack,),
            return_type="i64",
            requires_expr=None,
            is_native=False,
        )
        bound = auditor._candidate_bound_types(
            candidate, ("...i64", "...f64"), {}, None
        )
        self.assertEqual(
            bound,
            {"0": ("i64", "f64"), "1": ("f64", "f64")},
        )
        self.assertTrue(
            auditor._candidate_needs_float_widening(
                candidate, ("...i64",), {}, None
            )
        )
        self.assertFalse(
            auditor._candidate_operands_certain(candidate, ("...f64",), {}, None)
        )
        uncarded = dataclasses.replace(candidate, value_params=(
            dataclasses.replace(pack, pack_element_type="f64"),
        ))
        self.assertFalse(
            auditor._candidate_operands_certain(uncarded, ("...f64",), {}, None)
        )
        auditor.index.operator_params = {"pack": (pack,)}
        self.assertEqual(
            auditor._candidate_declared_slot_types(candidate, (), {}, None),
            ("f64",),
        )
        self.assertEqual(
            auditor._candidate_declared_slot_types(
                candidate, ("...i64", "...f64"), {}, None
            ),
            ("f64", "f64"),
        )
        unbound_pack = dataclasses.replace(pack, type_str="...T", pack_element_type="T")
        unbound_candidate = dataclasses.replace(
            candidate,
            generic_type_params=frozenset({"T"}),
            value_params=(unbound_pack,),
        )
        auditor.index.operator_params["pack"] = (unbound_pack,)
        self.assertIsNone(
            auditor._candidate_declared_slot_types(unbound_candidate, (), {}, None)
        )
        bounded_pack = dataclasses.replace(
            pack, type_str="...i64{2}", pack_element_type="i64{2}"
        )
        generic_pack = dataclasses.replace(
            pack, type_str="...T", pack_element_type="T"
        )
        bounded = dataclasses.replace(
            candidate,
            op="stream_bound",
            phase="temporal",
            generic_type_params=frozenset(),
            value_params=(bounded_pack,),
            return_type="CmpResult",
        )
        fallback = dataclasses.replace(
            candidate,
            op="stream_bound",
            phase="const",
            generic_type_params=frozenset({"T"}),
            value_params=(generic_pack,),
        )
        auditor.index.operator_params = {"stream_bound": (bounded_pack,)}
        self.assertTrue(
            auditor._candidate_specializes(bounded, fallback)
        )
        self.assertFalse(
            auditor._candidate_specializes(fallback, bounded)
        )
        self.assertTrue(
            auditor._value_candidate_outranks_temporal(
                bounded, fallback, ("...i64{2}",), {}, None, "temporal"
            )
        )
        self.assertTrue(ccb._spread_count_proves("...i64{2}", 2, 2))
        self.assertEqual(
            auditor._candidate_bound_types(bounded, ("...i64{2}",), {}, None),
            {"0": ("i64", "i64")},
        )
        self.assertFalse(
            auditor._candidate_operands_certain(bounded, ("...i64{2}",), {}, None)
        )
        self.assertFalse(
            auditor._candidate_operands_certain(fallback, ("...i64{2}",), {}, None)
        )

        with tempfile.TemporaryDirectory(prefix="core_200_arch_6038_") as td:
            td_path = Path(td)
            mut_core = copy_core_tree(td_path)
            core_hgl = mut_core / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
export operator my_seq_op<X>(const x: X) -> i64
impl const fn my_seq_op(const x: set<i64>) -> i64 => 1
export const fn bad_set_seq_lit() -> i64 => my_seq_op([1, 2])
export const fn bad_set_seq_named() -> i64 => my_seq_op(x: [1, 2])

export operator my_list_op<X>(x: X) -> i64
impl const fn my_list_op(x: list<i64>) -> i64 => 1
export const fn bad_unsized_list_seq_lit() -> i64 => my_list_op([1, 2])
export const fn good_let_list() -> i64 {
    let m = [1, 2]
    return my_list_op(m)
}

export operator my_f64_list_op<X>(x: X) -> i64
impl const fn my_f64_list_op(x: list<f64, 2>) -> i64 => 1
export const fn bad_f64_seq_lit() -> i64 => my_f64_list_op([1, 2])

operator gen_fixed_src<X>(const x: X) -> i64
impl fn gen_fixed_src<T, const N: i64>(const x: list<T, N>) -> i64 { yield 0us: 10 }
export fn sum_gen_fixed() -> i64 => gen_fixed_src([CmpResult.greater]) + 1

export operator my_fixed_op<X>(x: X) -> i64
impl const fn my_fixed_op(x: list<i64, 2>) -> i64 => 1
impl const fn my_fixed_op(x: str) -> i64 => 40
export const fn good_fixed_seq() -> i64 => my_fixed_op([1, 2])

operator src_i64<X>(const x: X) -> i64
impl fn src_i64<T>(const x: list<T>) -> i64 { yield 0us: 10 }
impl const fn src_i64(const x: set<i64>) -> i64 => 40
export fn probe_set_i64() -> i64 => src_i64([1]) + 1

operator src_dict<X>(const x: X) -> i64
impl fn src_dict<T>(const x: list<T>) -> i64 { yield 0us: 10 }
impl const fn src_dict(const x: dict<str, str>) -> i64 => 40
export fn probe_dict() -> i64 => src_dict([CmpResult.greater]) + 1

operator nullable_src<X>(const x: X) -> i64
impl fn nullable_src(const x: list<i64>?) -> i64 { yield 0us: 10 }
export fn sum_nullable() -> i64 => nullable_src([1]) + 1

operator pref_src<X>(const x: X) -> i64
impl const fn pref_src(const x: list<i64, 1>) -> i64 => 20
impl fn pref_src<T>(const x: set<T>) -> i64 { yield 0us: 10 }
export fn good_pref() -> i64 => pref_src([1]) + 1

operator pref_plain<X>(const x: X) -> i64
impl const fn pref_plain(const x: list<i64>) -> i64 => 20
impl fn pref_plain<T>(const x: set<T>) -> i64 { yield 0us: 10 }
export fn good_pref_plain() -> i64 => pref_plain([1]) + 1

operator pref_first_dict<X>(const ctx: dict<str, i64>, const x: X) -> i64
impl const fn pref_first_dict(const ctx: dict<str, i64>, const x: list<i64>) -> i64 => 20
impl fn pref_first_dict<T>(const ctx: dict<str, i64>, const x: set<T>) -> i64 { yield 0us: 10 }
export fn good_pref_first_dict() -> i64 => pref_first_dict(["k": 1], [1]) + 1

operator src_list_t_vs_parent<X>(const x: X) -> i64
impl fn src_list_t_vs_parent(const x: list<SeqParent>) -> i64 { yield 0us: 10 }
impl const fn src_list_t_vs_parent<T>(const x: list<T>) -> i64 => 40
export fn bad_list_t_vs_parent() -> i64 => src_list_t_vs_parent([SeqChild(value: 1, extra: 2)]) + 1

operator src_nullable_vs_bare<X>(const x: X) -> i64
impl fn src_nullable_vs_bare(const x: list<i64>?) -> i64 { yield 0us: 10 }
impl const fn src_nullable_vs_bare<T>(const x: T) -> i64 => 40
export fn bad_nullable_vs_bare() -> i64 => src_nullable_vs_bare([1]) + 1

export const fn bad_tuple_id() -> i64 => my_unsized_op(id_plain(([1, 2], 3))[0])
export const fn bad_dict_box() -> i64 {
    let b = BoxAny<dict<str, list<i64>>>(val: ["a": [1, 2]])
    return my_unsized_op(b.val["a"])
}
export const fn good_nullable_sequence() -> bool {
    let xs: list<f64>? = [1, 2.5]
    return convert<bool>(xs[0])
}
export const fn good_null_join(flag: bool) -> bool {
    let xs = if flag { [1, 2] } else { null }
    return if flag { convert<bool>(xs[0]) } else { true }
}

export const fn good_sequence_index() -> bool => convert<bool>([1][0])

operator src_f64_vs_set<X>(const x: X) -> i64
impl fn src_f64_vs_set(const x: list<f64>) -> i64 { yield 0us: 10 }
impl const fn src_f64_vs_set<T>(const x: set<T>) -> i64 => 40
export fn bad_list_f64_beats_set() -> i64 => src_f64_vs_set([1]) + 1

operator flip<X>(const x: X) -> i64
impl fn flip(const x: list<f64>) -> i64 { yield 0us: 10 }
impl const fn flip<T>(const x: set<T>) -> i64 => 40
export fn bad_flip() -> i64 => flip([1]) + 1

operator src_unsized_vs_set<X>(const x: X) -> i64
impl fn src_unsized_vs_set(const x: list<i64>) -> i64 { yield 0us: 10 }
impl const fn src_unsized_vs_set<T>(const x: set<T>) -> i64 => 40
export fn bad_unsized_list_beats_set() -> i64 => src_unsized_vs_set([1]) + 1

operator pref_shared<X>(const x: X, const ctx: dict<str, i64>) -> i64
impl const fn pref_shared(const x: list<i64, 1>, const ctx: dict<str, i64>) -> i64 => 20
impl fn pref_shared<T>(const x: set<T>, const ctx: dict<str, i64>) -> i64 { yield 0us: 10 }
export fn good_pref_shared() -> i64 => pref_shared([1], ["k": 1]) + 1

operator pref_unsized<X>(const x: X, const ctx: dict<str, i64>) -> i64
impl const fn pref_unsized(const x: list<i64>, const ctx: dict<str, i64>) -> i64 => 20
impl fn pref_unsized<T>(const x: set<T>, const ctx: dict<str, i64>) -> i64 { yield 0us: 10 }
export fn good_pref_unsized() -> i64 => pref_unsized([1], ["k": 1]) + 1

operator pref_gen<X>(const x: X, const ctx: dict<str, i64>) -> i64
impl const fn pref_gen<T>(const x: list<T>, const ctx: dict<str, i64>) -> i64 => 20
impl fn pref_gen<T>(const x: set<T>, const ctx: dict<str, i64>) -> i64 { yield 0us: 10 }
export fn good_pref_gen() -> i64 => pref_gen([1], ["k": 1]) + 1

operator ret_set<R, X>(x: X) -> R
impl const fn ret_set(const x: set<CmpResult>) -> CmpResult => CmpResult.greater
export const fn bad_ret_set() -> i64 => convert<i64>(ret_set([CmpResult.greater]))
operator ret_list<R, X>(x: X) -> R
impl const fn ret_list(const x: list<CmpResult>) -> CmpResult => CmpResult.greater
export const fn bad_ret_list() -> i64 => convert<i64>(ret_list([CmpResult.greater]))

abstract struct SeqParent { value: i64 }
struct SeqChild : SeqParent { extra: i64 }
operator src_parent_vs_set<X>(const x: X) -> i64
impl fn src_parent_vs_set(const x: list<SeqParent>) -> i64 { yield 0us: 10 }
impl const fn src_parent_vs_set<T>(const x: set<T>) -> i64 => 40
export fn bad_list_parent_beats_set() -> i64 => src_parent_vs_set([SeqChild(value: 1, extra: 2)]) + 1

operator src_gen_parent<X, Y>(x: X, const y: Y) -> i64
impl fn src_gen_parent<U>(x: list<SeqParent>, const y: U) -> i64 { when valid(x) { return 10 } }
impl const fn src_gen_parent<T, U>(const x: list<T>, const y: U) -> i64 => 40
export fn bad_gen_parent() -> i64 => src_gen_parent([SeqChild(value: 1, extra: 2)], 7) + 1

operator scalar_pref<X>(const x: X) -> i64
impl const fn scalar_pref(const x: i64) -> i64 => 20
impl fn scalar_pref(const x: f64) -> i64 { yield 0us: 10 }
export fn good_scalar_pref() -> i64 => scalar_pref(2) + 1

operator scalar_list_pref<X, Y>(const x: X, const y: Y) -> i64
impl const fn scalar_list_pref(const x: list<i64>, const y: i64) -> i64 => 20
impl fn scalar_list_pref(const x: list<i64>, const y: f64) -> i64 { yield 0us: 10 }
export fn good_scalar_list_pref() -> i64 => scalar_list_pref([1], 2) + 1

operator src_gen_sized<X>(const x: X) -> i64
impl fn src_gen_sized<T>(const x: list<T, 1>) -> i64 { yield 0us: 10 }
impl const fn src_gen_sized<T>(const x: list<T>) -> i64 => 20
export fn bad_gen_sized() -> i64 => src_gen_sized([1]) + 1

operator src_generic_specific<X, Y>(const x: X, const y: Y) -> i64
impl fn src_generic_specific<U>(const x: list<i64>, const y: U) -> i64 { yield 0us: 10 }
impl const fn src_generic_specific<T, U>(const x: list<T>, const y: U) -> i64 => 20
export fn bad_generic_specific() -> i64 => src_generic_specific([1], 2) + 1

operator exact_gen_fixed<X>(const x: X) -> i64
impl const fn exact_gen_fixed<T>(const x: list<T, 1>) -> i64 => 20
impl fn exact_gen_fixed<T>(const x: list<T>) -> i64 { yield 0us: 10 }
export fn good_exact_gen_fixed() -> i64 => exact_gen_fixed([1]) + 1

operator src_second_const_fixed<X, Y>(const x: X, const y: Y) -> i64
impl const fn src_second_const_fixed(const x: list<i64>, const y: list<i64, 1>) -> i64 => 20
impl fn src_second_const_fixed(const x: list<i64>, const y: list<i64>) -> i64 { yield 0us: 10 }
export fn good_second_const_fixed() -> i64 => src_second_const_fixed([1], [2]) + 1

operator src_default_extents<X>(const x: X) -> i64
impl const fn src_default_extents(const x: list<i64, 1>, const y: i64 = 0) -> i64 => 20
impl fn src_default_extents(const x: list<i64>) -> i64 { yield 0us: 10 }
export fn good_default_extents() -> i64 => src_default_extents([1]) + 1

operator src_fixed_const_extra<X>(const x: X) -> i64
impl const fn src_fixed_const_extra(const x: list<i64, 1>, const extra: i64 = 0) -> i64 => 20
impl fn src_fixed_const_extra(const x: list<i64>) -> i64 { yield 0us: 10 }
export fn good_fixed_const_extra() -> i64 => src_fixed_const_extra([1]) + 1

operator phase_one<X>(const x: X) -> i64
impl const fn phase_one(const x: list<i64>) -> i64 => 20
impl fn phase_one(const x: list<i64>, const extra: i64 = 0) -> i64 { yield 0us: 10 }
export fn good_phase_one() -> i64 => phase_one([1]) + 1

operator tie_both<X>(const x: X) -> i64
impl const fn tie_both(const x: list<i64>, const k: bool = true) -> i64 => 20
impl fn tie_both(const x: list<i64>, const extra: i64 = 0) -> i64 { yield 0us: 10 }
export fn good_tie_both() -> i64 => tie_both([1]) + 1

operator tie_const_extra<X>(const x: X) -> i64
impl const fn tie_const_extra(const x: list<i64>, const k: bool = true) -> i64 => 20
impl fn tie_const_extra(const x: list<i64>) -> i64 { yield 0us: 10 }
export fn good_tie_const_extra() -> i64 => tie_const_extra([1]) + 1

operator tie_temporal_extra<X>(const x: X) -> i64
impl const fn tie_temporal_extra(const x: list<i64>) -> i64 => 20
impl fn tie_temporal_extra(const x: list<i64>, const extra: i64 = 0) -> i64 { yield 0us: 10 }
export fn good_tie_temporal_extra() -> i64 => tie_temporal_extra([1]) + 1

operator tie_both_const_third<X>(const x: X) -> i64
impl const fn tie_both_const_third(const x: list<i64>, const k: bool = true, const z: i64 = 1) -> i64 => 20
impl fn tie_both_const_third(const x: list<i64>, const extra: i64 = 0) -> i64 { yield 0us: 10 }
export fn good_tie_both_const_third() -> i64 => tie_both_const_third([1]) + 1

operator tie_both_temporal_third<X>(const x: X) -> i64
impl const fn tie_both_temporal_third(const x: list<i64>, const k: bool = true) -> i64 => 20
impl fn tie_both_temporal_third(const x: list<i64>, const extra: i64 = 0, const z: i64 = 1) -> i64 { yield 0us: 10 }
export fn good_tie_both_temporal_third() -> i64 => tie_both_temporal_third([1]) + 1

operator src_second_fixed<X, Y, Z>(const x: X, const y: Y, const z: Z) -> i64
impl fn src_second_fixed<T>(const x: list<i64>, const y: list<i64, 1>, const z: T) -> i64 { yield 0us: 10 }
impl const fn src_second_fixed<T>(const x: list<i64>, const y: list<i64>, const z: T, const extra: i64 = 0) -> i64 => 20
export fn bad_second_fixed() -> i64 => src_second_fixed([1], [2], 3) + 1

operator src_scalar_pass2<X, Y>(const x: X, const y: Y) -> i64
impl fn src_scalar_pass2(const x: list<i64>, const y: i64?) -> i64 { yield 0us: 10 }
impl const fn src_scalar_pass2(const x: list<i64, 1>, const y: f64) -> i64 => 20
export fn bad_scalar_pass2() -> i64 => src_scalar_pass2([1], 2) + 1

operator ret_phase<R, X>(const x: X) -> R
impl const fn ret_phase(const x: list<i64>) -> i64 => 1
impl fn ret_phase(const x: list<i64>) -> CmpResult { yield 0us: CmpResult.greater }
export fn good_ret_phase() -> i64 => ret_phase([1]) + 1

operator ret_phase_temporal<R, X, Y>(const x: X, y: Y) -> R
impl const fn ret_phase_temporal(const x: list<i64>, y: i64, const extra: i64 = 0) -> i64 => 1
impl fn ret_phase_temporal(const x: list<i64>, y: i64) -> CmpResult { when valid(y) { return CmpResult.greater } }
export fn bad_ret_phase_temporal(trigger: i64) -> i64 => convert<i64>(ret_phase_temporal([1], trigger))

operator ret_supplied_default<R, X, Y>(const x: X, y: Y) -> R
impl const fn ret_supplied_default(const x: list<i64>, const y: i64 = 0) -> i64 => 1
impl fn ret_supplied_default(const x: list<i64>, y: i64) -> CmpResult { when valid(y) { return CmpResult.greater } }
export fn bad_ret_supplied_default(tick: i64) -> i64 => convert<i64>(ret_supplied_default([1], tick))

operator sym_choice<R, X, Y>(const x: X, const y: Y) -> R
impl const fn sym_choice(const x: list<i64>, const y: i64) -> i64 => 1
impl const fn sym_choice<U>(const x: set<i64>, const y: U) -> CmpResult => CmpResult.greater
export operator sym_sink<I, O>(const x: I) -> O
impl const fn sym_sink(const x: i64) -> i64 => 20
impl const fn sym_sink<T>(const x: T) -> i64 => 2
# FN-1: a pack parameter is never `const`, so what a forwarded pack makes goes to this one.
export operator sym_value_sink<I, O>(x: I) -> O
impl const fn sym_value_sink(x: i64) -> i64 => 20
impl const fn sym_value_sink<T>(x: T) -> i64 => 2
export fn sym_generic<T>(const value: T) -> i64 => sym_sink(sym_choice([1], value))
export fn bad_sym_str() -> i64 => sym_generic<str>("x")
export fn good_sym_i64() -> i64 => sym_generic<i64>(1)

operator sym_reverse_choice<R, X, Y>(const x: X, const y: Y) -> R
impl const fn sym_reverse_choice(const x: list<i64>, const y: i64) -> CmpResult => CmpResult.greater
impl const fn sym_reverse_choice<U>(const x: set<i64>, const y: U) -> i64 => 1
export fn sym_reverse_generic<T>(const value: T) -> i64 => sym_sink(sym_reverse_choice([1], value))
export fn bad_sym_reverse_i64() -> i64 => sym_reverse_generic<i64>(1)
export fn good_sym_reverse_str() -> i64 => sym_reverse_generic<str>("x")

operator sym_extent_choice<R, X, Y>(const x: X, const y: Y) -> R
impl const fn sym_extent_choice(const x: list<i64>, const y: list<i64, 1>) -> i64 => 1
impl const fn sym_extent_choice<U>(const x: set<i64>, const y: U) -> CmpResult => CmpResult.greater
export fn sym_extent_generic<const N: i64>(const v: list<i64, N>) -> i64 => sym_sink(sym_extent_choice([1], v))
export fn bad_sym_extent_two() -> i64 => sym_extent_generic<2>([1, 2])
export fn good_sym_extent_one() -> i64 => sym_extent_generic<1>([1])

operator sym_extent_src<X, Y>(const x: X, const y: Y) -> i64
impl const fn sym_extent_src(const x: list<i64>, const y: list<i64, 1>) -> i64 => 20
impl fn sym_extent_src<U>(const x: set<i64>, const y: U) -> i64 { yield 0us: 10 }
export fn sym_extent_src_generic<const N: i64>(const v: list<i64, N>) -> i64 => sym_extent_src([1], v) + 1
export fn bad_sym_extent_src_two() -> i64 => sym_extent_src_generic<2>([1, 2])

operator pack_pass<X, Y>(const x: X, y: Y, rest: ...f64) -> i64
impl const fn pack_pass(const x: list<i64>, const y: i64, rest: ...f64) -> i64 => 20
impl fn pack_pass(const x: list<i64>, y: i64?, rest: ...i64?) -> i64 { when valid(y) { return 10 } }
export fn bad_pack_pass() -> i64 => pack_pass([1], 2, 3) + 1

operator card_src<R, X>(const x: X, rest: ...i64) -> R
impl const fn card_src(const x: list<i64>, rest: ...i64{1}) -> i64 => 1
impl const fn card_src(const x: set<i64>, rest: ...i64) -> CmpResult => CmpResult.greater
export fn bad_card_direct() -> i64 => sym_sink(card_src([1], 3, 4))
export fn bad_card_forwarded(rest: ...i64) -> i64 => sym_value_sink(card_src([1], ...rest))

operator card_reverse<R, X>(const x: X, rest: ...i64) -> R
impl const fn card_reverse(const x: list<i64>, rest: ...i64{2}) -> CmpResult => CmpResult.greater
impl const fn card_reverse(const x: set<i64>, rest: ...i64) -> i64 => 1
export fn bad_card_reverse_two() -> i64 => sym_sink(card_reverse([1], 3, 4))
export fn good_card_reverse_one() -> i64 => sym_sink(card_reverse([1], 3))
export fn r5_forward(rest: ...i64) -> i64 => sym_value_sink(card_reverse([1], ...rest))

operator range_src<R, X>(const x: X, rest: ...i64) -> R
impl const fn range_src(const x: list<i64>, rest: ...i64{0x1:0b10}) -> CmpResult => CmpResult.greater
impl const fn range_src(const x: set<i64>, rest: ...i64) -> i64 => 1
export fn bad_range_bounded() -> i64 => sym_sink(range_src([1], 3, 4))
export fn good_range_bounded_three() -> i64 => sym_sink(range_src([1], 2, 3, 4))

operator range_open<R, X>(const x: X, rest: ...i64) -> R
impl const fn range_open(const x: list<i64>, rest: ...i64{0_2:*}) -> CmpResult => CmpResult.greater
impl const fn range_open(const x: set<i64>, rest: ...i64) -> i64 => 1
export fn bad_range_open() -> i64 => sym_sink(range_open([1], 3, 4))
export fn good_range_open_one() -> i64 => sym_sink(range_open([1], 3))

operator r5_default<X, Y, Z>(const x: X, const y: Y, const z: Z) -> i64
impl const fn r5_default<T>(const x: list<T>, const y: i64, const z: T = 0) -> i64 => 20
impl fn r5_default<U>(const x: list<i64>, const y: U, const z: U = 0) -> i64 { yield 0us: 10 }
export fn good_r5_default_omitted() -> i64 => r5_default([1], 2) + 1
export fn good_r5_default_explicit() -> i64 => r5_default([1], 2, 0) + 1

operator card_stream<R>(rest: ...i64) -> R
impl fn card_stream(rest: ...i64{2}) -> CmpResult { when { return CmpResult.greater } }
impl const fn card_stream(rest: ...i64) -> i64 => 1
export fn forward_stream(rest: ...i64) -> i64 => convert<i64>(card_stream(...rest))
export fn bad_stream_two() -> i64 => sym_sink(card_stream(3, 4))
export fn good_stream_one() -> i64 => sym_sink(card_stream(3))

operator stream_bound<R>(rest: ...i64) -> R
impl fn stream_bound(rest: ...i64{2}) -> CmpResult { when { return CmpResult.greater } }
impl const fn stream_bound<T>(rest: ...T) -> i64 => 1
export fn forward_bound_two(rest: ...i64{2}) -> i64 => sym_value_sink(stream_bound(...rest))
export const fn forward_bound_one(rest: ...i64{1}) -> i64 => sym_value_sink(stream_bound(...rest))

operator pack_ext_gen<R, X, Y>(const x: X, rest: ...Y) -> R
impl const fn pack_ext_gen<T>(const x: list<i64>, rest: ...T) -> i64 => 1
impl fn pack_ext_gen<U>(const x: list<i64>, rest: ...list<U>) -> CmpResult { when { return CmpResult.greater } }
export fn bad_pack_ext_gen() -> i64 => convert<i64>(pack_ext_gen([1], [2]))

operator pack_ext_gen_scalar<R, X, Y>(const x: X, rest: ...Y) -> R
impl const fn pack_ext_gen_scalar<T>(const x: list<T>, rest: ...T) -> i64 => 1
impl fn pack_ext_gen_scalar<U>(const x: list<i64>, rest: ...i64) -> CmpResult { when { return CmpResult.greater } }
export fn bad_pack_ext_gen_scalar() -> i64 => sym_sink(pack_ext_gen_scalar([1], 2))

operator pack_only_gen<R, X>(xs: ...X) -> R
impl const fn pack_only_gen<T>(xs: ...T) -> i64 => 1
impl fn pack_only_gen<U>(xs: ...list<U>) -> CmpResult { when { return CmpResult.greater } }
export fn bad_pack_only_gen() -> i64 => convert<i64>(pack_only_gen([1]))

operator pack_only<X>(xs: ...X) -> i64
impl const fn pack_only(xs: ...list<i64>) -> i64 => 20
impl fn pack_only(xs: ...list<i64, 1>) -> i64 { when valid(xs) { return 10 } }
export fn bad_pack_only() -> i64 => pack_only([1]) + 1

operator pack_ext<X, Y>(x: X, rest: ...Y) -> i64
impl const fn pack_ext(const x: list<i64>, rest: ...list<i64>) -> i64 => 20
impl fn pack_ext(x: list<i64>, rest: ...list<i64, 1>) -> i64 { when valid(x) { return 10 } }
export fn bad_pack_ext() -> i64 => pack_ext([1], [2]) + 1

operator pack_ret<R, X>(xs: ...X) -> R
impl const fn pack_ret(xs: ...list<i64>) -> i64 => 1
impl const fn pack_ret(xs: ...list<i64, 1>) -> CmpResult => CmpResult.greater
export const fn bad_pack_ret() -> i64 => convert<i64>(pack_ret([1]))

operator src_two_seq_f64<X, Y>(x: X, y: Y) -> i64
impl fn src_two_seq_f64(x: list<i64>, y: list<f64>) -> i64 { when valid(x, y) { return 10 } }
impl const fn src_two_seq_f64(x: list<i64, 1>, y: set<i64>) -> i64 => 40
export fn bad_two_seq_f64() -> i64 => src_two_seq_f64([1], [2]) + 1

export operator my_unsized_op<X>(x: X) -> i64
impl const fn my_unsized_op(x: list<i64, 2>) -> i64 => 1
impl const fn my_unsized_op<T>(x: list<T>) -> i64 => 2
const fn id_plain<T>(x: T) -> T => x
export const fn bad_id_seq() -> i64 => my_unsized_op(id_plain([1, 2]))
export const fn bad_nested_id_seq() -> i64 => my_unsized_op(id_plain([[1, 2]])[0])
export struct BoxAny<T> { val: T }
export const fn bad_box_any() -> i64 {
    let b = BoxAny(val: [1, 2])
    return my_unsized_op(b.val)
}

export const fn good_branch_join(flag: bool) -> bool {
    let xs = if flag { [1, 2] } else { [3] }
    return convert<bool>(xs[0])
}
export const fn good_loop() -> bool {
    var outcome = false
    for x in [1] { outcome = convert<bool>(x) }
    return outcome
}
export const fn good_nested_sequence() -> bool {
    let xs = [[1, 2]]
    return convert<bool>(xs[0][0])
}

operator read<R, X, Y>(const first: X, const second: Y) -> R
impl const fn read(const first: list<i64>, const second: i64) -> i64 => 1
impl const fn read(const first: set<i64>, const second: list<CmpResult>) -> CmpResult => CmpResult.greater
export const fn bad_read() -> i64 {
    let r = read([1], [CmpResult.greater])
    return convert<i64>(r)
}
export const fn bad_inferred_read() -> i64 => convert<i64>(read([1], [CmpResult.greater]))

operator fixed<X, Y>(x: X, const y: Y) -> i64
impl fn fixed(x: list<f64, 1>, const y: i64) -> i64 { when valid(x) { return 10 } }
impl const fn fixed(x: list<f64>, const y: i64) -> i64 => 40
export fn bad_fixed() -> i64 => fixed([1], 2) + 1

operator exact<X>(const x: X) -> i64
impl const fn exact(const x: list<i64, 1>) -> i64 => 20
impl fn exact(const x: list<f64>) -> i64 { yield 0us: 10 }
export fn good_exact() -> i64 => exact([1]) + 1

export struct WrapDict<K, V> { items: dict<K, V> }
export const fn bad_wrap_dict() -> i64 {
    let m = WrapDict(items: ["a": CmpResult.greater])
    return convert<i64>(m.items["a"])
}
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(mut_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(self.hgl_bin, mut_core, "--baseline", str(BASELINE))
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            unresolved = data["unresolved_calls"]
            self.assertEqual(len(unresolved), 57, msg=json.dumps(unresolved, indent=2))
            for body in (
                "bad_gen_sized",
                "good_exact_gen_fixed",
                "bad_second_fixed",
                "bad_fixed()",
                "good_ret_phase",
                "bad_ret_phase_temporal",
                "bad_ret_supplied_default",
                "sym_generic",
                "sym_reverse_generic",
                "sym_extent_generic",
                "bad_card_forwarded",
                "bad_card_reverse_two",
                "r5_forward",
                "bad_range_bounded",
                "bad_range_open",
                "forward_stream",
                "bad_stream_two",
                "forward_bound_two",
                "forward_bound_one",
                "bad_pack_ext_gen",
                "bad_pack_ext_gen_scalar",
                "bad_pack_only_gen",
                "bad_pack_ret",
            ):
                self.assertTrue(any(body in item for item in unresolved), msg=json.dumps(unresolved, indent=2))
            unexpected = data["unexpected"]
            self.assertEqual(len(unexpected), 19, msg=json.dumps(unexpected, indent=2))
            self.assertEqual(
                {finding["body"] for finding in unexpected},
                {
                    "export const fn bad_inferred_read() -> i64",
                    "export fn bad_card_direct() -> i64",
                    "export const fn bad_read() -> i64",
                    "export const fn bad_tuple_id() -> i64",
                    "export const fn bad_dict_box() -> i64",
                    "export const fn bad_nested_id_seq() -> i64",
                    "export const fn bad_ret_set() -> i64",
                    "export const fn bad_ret_list() -> i64",
                    "export const fn bad_id_seq() -> i64",
                    "export const fn bad_box_any() -> i64",
                    "export fn sum_nullable() -> i64",
                    "export fn good_scalar_pref() -> i64",
                    "export fn probe_dict() -> i64",
                    "export const fn bad_set_seq_lit() -> i64",
                    "export const fn bad_set_seq_named() -> i64",
                    "export const fn bad_unsized_list_seq_lit() -> i64",
                    "export const fn bad_f64_seq_lit() -> i64",
                    "export fn sum_gen_fixed() -> i64",
                    "export const fn bad_wrap_dict() -> i64",
                },
            )
            self.assertFalse(
                any(
                    ty.startswith("sequence<")
                    for finding in unexpected
                    for ty in finding["operand_types"]
                ),
                msg=json.dumps(unexpected, indent=2),
            )

            f64_core = td_path / "f64" / "hgl"
            shutil.copytree(mut_core, f64_core)
            f64_hgl = f64_core / "core" / "core.hgl"
            f64_hgl.write_text(
                f64_hgl.read_text(encoding="utf-8")
                + """
operator src_fixed_f64_vs_unsized_f64<X>(x: X) -> i64
impl fn src_fixed_f64_vs_unsized_f64(x: list<f64, 1>) -> i64 { when valid(x) { return 10 } }
impl const fn src_fixed_f64_vs_unsized_f64(x: list<f64>) -> i64 => 40
export fn bad_fixed_f64_temp() -> i64 => src_fixed_f64_vs_unsized_f64([1]) + 1

operator src_wide2<X, Y>(x: X, const y: Y) -> i64
impl fn src_wide2(x: list<f64>, const y: i64) -> i64 { when valid(x) { return 10 } }
impl const fn src_wide2(x: list<f64>, const y: f64) -> i64 => 40
export fn bad_widened_const_second_arg() -> i64 => src_wide2([1], 2) + 1

operator mode_src<X, R>(x: X) -> R
impl fn mode_src(const x: list<i64>) -> i64 { yield 0us: 1 }
impl const fn mode_src(x: set<i64>?) -> CmpResult => CmpResult.greater
export const fn bad_const_set_return() -> i64 => convert<i64>(mode_src([1]))

operator two<R, X, Y>(const first: X, const second: Y) -> R
impl const fn two(const first: list<i64>?, const second: list<i64>?) -> CmpResult => CmpResult.greater
impl const fn two(const first: list<i64>, const second: set<i64>) -> i64 => 1
export const fn bad_two() -> i64 => convert<i64>(two([1], [2]))

operator ret_fixed_nullable<R, X>(const x: X) -> R
impl const fn ret_fixed_nullable(const x: list<i64>) -> i64 => 1
impl const fn ret_fixed_nullable(const x: list<i64, 1>?) -> CmpResult => CmpResult.greater
export const fn bad_fixed_nullable() -> i64 => convert<i64>(ret_fixed_nullable([1]))

operator ret_f64_vs_nullable<R, X>(const x: X) -> R
impl const fn ret_f64_vs_nullable(const x: list<f64>) -> i64 => 1
impl const fn ret_f64_vs_nullable(const x: list<i64>?) -> CmpResult => CmpResult.greater
export const fn bad_f64_vs_nullable() -> i64 => convert<i64>(ret_f64_vs_nullable([1]))

operator ret_gen_vs_nullable<R, X>(const x: X) -> R
impl const fn ret_gen_vs_nullable<T>(const x: list<T>) -> i64 => 1
impl const fn ret_gen_vs_nullable(const x: list<CmpResult>?) -> CmpResult => CmpResult.greater
export const fn bad_gen_vs_nullable() -> i64 => convert<i64>(ret_gen_vs_nullable([CmpResult.greater]))

operator ret_inapplicable<R, X>(const x: X) -> R
impl const fn ret_inapplicable(const x: list<str>) -> i64 => 1
impl const fn ret_inapplicable(const x: set<i64>) -> CmpResult => CmpResult.greater
export const fn bad_ret_inapplicable() -> i64 => convert<i64>(ret_inapplicable([1]))

operator ret_wrong_extent<R, X>(const x: X) -> R
impl const fn ret_wrong_extent(const x: list<i64, 2>) -> i64 => 1
impl const fn ret_wrong_extent(const x: set<i64>) -> CmpResult => CmpResult.greater
export const fn bad_ret_wrong_extent() -> i64 => convert<i64>(ret_wrong_extent([1]))

operator ret_arity<R, X>(const x: X) -> R
impl const fn ret_arity(const x: list<i64>) -> i64 => 1
impl const fn ret_arity(const x: list<i64, 1>?) -> CmpResult => CmpResult.greater
impl const fn ret_arity(const x: i64, const y: i64) -> str => "x"
export const fn bad_ret_arity() -> i64 => convert<i64>(ret_arity([1]))

operator ret_pass1_vs_sized_f64<R, X, Y>(const x: X, const y: Y) -> R
impl const fn ret_pass1_vs_sized_f64(const x: list<i64>, const y: i64?) -> CmpResult => CmpResult.greater
impl const fn ret_pass1_vs_sized_f64(const x: list<f64, 1>, const y: i64?) -> i64 => 1
export const fn bad_ret_pass1_vs_sized_f64() -> i64 => convert<i64>(ret_pass1_vs_sized_f64([1], 2))

operator ret_two_seq_f64<R, X, Y>(const x: X, const y: Y) -> R
impl const fn ret_two_seq_f64(const x: list<i64>, const y: list<f64>) -> CmpResult => CmpResult.greater
impl const fn ret_two_seq_f64(const x: list<i64, 1>, const y: set<i64>) -> i64 => 1
export const fn bad_ret_two_seq_f64() -> i64 => convert<i64>(ret_two_seq_f64([1], [2]))

operator ret_crossed<R, X, Y>(const x: X, const y: Y) -> R
impl const fn ret_crossed(const x: list<i64>, const y: set<i64>) -> CmpResult => CmpResult.greater
impl const fn ret_crossed(const x: set<i64>, const y: list<i64>) -> i64 => 1
export const fn bad_ret_crossed() -> i64 => convert<i64>(ret_crossed([1], [2]))

operator ret_gen_sized<R, X>(const x: X) -> R
impl const fn ret_gen_sized(const x: list<i64>) -> i64 => 1
impl const fn ret_gen_sized<T>(const x: list<T, 1>) -> CmpResult => CmpResult.greater
export const fn bad_ret_gen_sized() -> i64 => convert<i64>(ret_gen_sized([1]))

operator ret_bare_t_vs_set<R, X, Y>(const x: X, const y: Y) -> R
impl const fn ret_bare_t_vs_set<T>(const x: T, const y: i64?) -> CmpResult => CmpResult.greater
impl const fn ret_bare_t_vs_set(const x: set<i64>, const y: i64?) -> i64 => 1
export const fn bad_ret_bare_t_vs_set() -> i64 => convert<i64>(ret_bare_t_vs_set([1], 2))

operator ret_guarded_set<R, X>(const x: X) -> R
impl const fn ret_guarded_set(const x: list<i64>) -> CmpResult => CmpResult.greater
impl const fn ret_guarded_set<T>(const x: set<T>) -> i64 requires T == i64 => 1
export const fn bad_ret_guarded_set() -> i64 => convert<i64>(ret_guarded_set([1]))

operator ret_guarded_set_false<R, X>(const x: X) -> R
impl const fn ret_guarded_set_false(const x: list<i64>) -> CmpResult => CmpResult.greater
impl const fn ret_guarded_set_false<T>(const x: set<T>) -> i64 requires T == str => 1
export const fn bad_ret_guarded_set_false() -> i64 => convert<i64>(ret_guarded_set_false([1]))

operator ret_expected_filter<R, X>(const x: X) -> R
impl const fn ret_expected_filter<T>(const x: list<T>) -> T => x[0]
impl const fn ret_expected_filter(const x: set<i64>) -> CmpResult => CmpResult.greater
export const fn bad_ret_expected_filter() -> i64 {
    let r: CmpResult = ret_expected_filter([1])
    return convert<i64>(r)
}

operator ret_scalar_pass2<R, X, Y>(const x: X, const y: Y) -> R
impl const fn ret_scalar_pass2(const x: list<i64>, const y: i64?) -> CmpResult => CmpResult.greater
impl const fn ret_scalar_pass2(const x: list<i64, 1>, const y: f64) -> i64 => 1
export const fn bad_ret_scalar_pass2() -> i64 => convert<i64>(ret_scalar_pass2([1], 2))

operator ret_nested_pass2<R, X>(const x: X) -> R
impl const fn ret_nested_pass2(const x: list<list<i64>>) -> CmpResult => CmpResult.greater
impl const fn ret_nested_pass2(const x: list<list<f64>, 1>) -> i64 => 1
export const fn bad_ret_nested_pass2() -> i64 => convert<i64>(ret_nested_pass2([[1]]))

operator ret_cross_arity_specific<R, X>(const x: X) -> R
impl const fn ret_cross_arity_specific(const x: list<i64>, const extra: i64 = 0) -> CmpResult => CmpResult.greater
impl const fn ret_cross_arity_specific<T>(const x: list<T>) -> i64 => 1
export const fn bad_ret_cross_arity_specific() -> i64 => convert<i64>(ret_cross_arity_specific([1]))

operator ret_generic_specific<R, X, Y>(const x: X, const y: Y) -> R
impl const fn ret_generic_specific<U>(const x: list<i64>, const y: U) -> CmpResult => CmpResult.greater
impl const fn ret_generic_specific<T, U>(const x: list<T>, const y: U) -> i64 => 1
export const fn bad_ret_generic_specific() -> i64 => convert<i64>(ret_generic_specific([1], 2))

operator ret_default_extents<R, X>(const x: X) -> R
impl const fn ret_default_extents(const x: list<i64>) -> i64 => 1
impl const fn ret_default_extents(const x: list<i64, 1>, const y: i64 = 0) -> CmpResult => CmpResult.greater
export const fn bad_ret_default_extents() -> i64 => convert<i64>(ret_default_extents([1]))

operator src_pass1_vs_pass2<X, Y>(x: X, const y: Y) -> i64
impl fn src_pass1_vs_pass2(x: list<i64>, const y: i64?) -> i64 { when valid(x) { return 10 } }
impl const fn src_pass1_vs_pass2(x: list<f64, 1>, const y: f64) -> i64 => 40
export fn bad_pass1_vs_pass2() -> i64 => src_pass1_vs_pass2([1], 2) + 1

operator src_pass1_shared_nullable<X, Y>(x: X, const y: Y) -> i64
impl fn src_pass1_shared_nullable(x: list<i64>, const y: i64?) -> i64 { when valid(x) { return 10 } }
impl const fn src_pass1_shared_nullable(x: list<f64, 1>, const y: i64?) -> i64 => 40
export fn bad_pass1_shared_nullable() -> i64 => src_pass1_shared_nullable([1], 2) + 1

operator src_nested_pass1<X>(x: X) -> i64
impl fn src_nested_pass1(x: list<list<i64>>) -> i64 { when valid(x) { return 10 } }
impl const fn src_nested_pass1(x: list<list<f64>, 1>) -> i64 => 40
export fn bad_nested_pass1() -> i64 => src_nested_pass1([[1]]) + 1

operator src_nested_scalar_pass2<X, Y>(const x: X, const y: Y) -> i64
impl fn src_nested_scalar_pass2(const x: list<list<i64>>, const y: i64?) -> i64 { yield 0us: 10 }
impl const fn src_nested_scalar_pass2(const x: list<list<f64>, 1>, const y: i64?) -> i64 => 40
export fn bad_nested_scalar_pass2() -> i64 => src_nested_scalar_pass2([[1]], 2) + 1

operator src_gen_nullable_temp<X>(x: X) -> i64
impl fn src_gen_nullable_temp<T>(x: list<T>?) -> i64 { when valid(x) { return 10 } }
impl const fn src_gen_nullable_temp(x: list<f64>) -> i64 => 40
export fn bad_gen_nullable_temp() -> i64 => src_gen_nullable_temp([1]) + 1

operator src_pref_wide<X, Y>(x: X, const y: Y) -> i64
impl fn src_pref_wide(x: list<f64>, const y: f64) -> i64 { when valid(x) { return 10 } }
impl const fn src_pref_wide(x: list<f64>, const y: i64) -> i64 => 40
export fn bad_pref_wide() -> i64 => src_pref_wide([1], 2) + 1

operator exact_fixed<X>(const x: X) -> i64
impl const fn exact_fixed(const x: list<i64, 1>) -> i64 => 20
impl const fn exact_fixed<T>(const x: list<T, 1>) -> i64 => 20
impl fn exact_fixed(const x: list<i64>) -> i64 { yield 0us: 10 }
export fn good_exact_fixed() -> i64 => exact_fixed([1]) + 1

operator second_arg_src<X>(trigger: i64, y: X) -> i64
impl const fn second_arg_src(trigger: i64, y: set<i64>) -> i64 => 40
impl fn second_arg_src(trigger: i64, y: list<f64>) -> i64 { when valid(trigger, y) { return 10 } }
export fn bad_second_arg_seq(trigger: i64) -> i64 => second_arg_src(trigger, [1]) + 1
""",
                encoding="utf-8",
            )
            f64_code, f64_data = run_checker(self.hgl_bin, f64_core, "--baseline", str(BASELINE))
            self.assertEqual(f64_code, 1, msg=json.dumps(f64_data, indent=2))
            f64_bodies = {f["body"] for f in f64_data["unexpected"]} | {
                item.split(" in `", 1)[1].rstrip("`")
                for item in f64_data["unresolved_calls"]
            }
            self.assertIn("export fn bad_fixed_f64_temp() -> i64", f64_bodies)
            self.assertIn("export fn bad_widened_const_second_arg() -> i64", f64_bodies)
            self.assertIn("export fn bad_second_arg_seq(trigger: i64) -> i64", f64_bodies)
            self.assertIn("export const fn bad_const_set_return() -> i64", f64_bodies)
            for body in (
                "export const fn bad_two() -> i64",
                "export const fn bad_fixed_nullable() -> i64",
                "export const fn bad_f64_vs_nullable() -> i64",
                "export const fn bad_gen_vs_nullable() -> i64",
                "export fn bad_pass1_vs_pass2() -> i64",
                "export fn bad_pass1_shared_nullable() -> i64",
                "export fn bad_nested_pass1() -> i64",
                "export fn bad_nested_scalar_pass2() -> i64",
                "export const fn bad_ret_gen_sized() -> i64",
                "export const fn bad_ret_bare_t_vs_set() -> i64",
                "export const fn bad_ret_guarded_set() -> i64",
                "export const fn bad_ret_guarded_set_false() -> i64",
                "export const fn bad_ret_expected_filter() -> i64",
                "export const fn bad_ret_scalar_pass2() -> i64",
                "export const fn bad_ret_nested_pass2() -> i64",
                "export const fn bad_ret_default_extents() -> i64",
                "export const fn bad_ret_cross_arity_specific() -> i64",
                "export const fn bad_ret_generic_specific() -> i64",
                "export const fn bad_ret_inapplicable() -> i64",
                "export const fn bad_ret_wrong_extent() -> i64",
                "export const fn bad_ret_arity() -> i64",
                "export const fn bad_ret_pass1_vs_sized_f64() -> i64",
                "export const fn bad_ret_two_seq_f64() -> i64",
                "export fn bad_gen_nullable_temp() -> i64",
                "export fn bad_pref_wide() -> i64",
            ):
                self.assertIn(body, f64_bodies)
            self.assertIn("export fn good_exact_fixed() -> i64", f64_bodies)
            self.assertTrue(
                any("bad_ret_crossed" in item for item in f64_data["unresolved_calls"]),
                msg=json.dumps(f64_data, indent=2),
            )

            empty_core = td_path / "empty" / "hgl"
            shutil.copytree(mut_core, empty_core)
            empty_hgl = empty_core / "core" / "core.hgl"
            empty_hgl.write_text(
                empty_hgl.read_text(encoding="utf-8")
                + "\nexport fn probe_empty() -> i64 => src_i64([]) + 1\n",
                encoding="utf-8",
            )
            empty_code, empty_data = run_checker(self.hgl_bin, empty_core, "--baseline", str(BASELINE))
            self.assertEqual(empty_code, 1, msg=json.dumps(empty_data, indent=2))
            self.assertTrue(
                any("probe_empty" in f["body"] for f in empty_data["unexpected"])
                or any("probe_empty" in item for item in empty_data["unresolved_calls"]),
                msg=json.dumps(empty_data, indent=2),
            )

            any_core = td_path / "any" / "hgl"
            shutil.copytree(mut_core, any_core)
            any_hgl = any_core / "core" / "core.hgl"
            any_hgl.write_text(
                any_hgl.read_text(encoding="utf-8")
                + """
operator any_src<X>(const x: X) -> i64
impl fn any_src(const x: any) -> i64 { yield 0us: 10 }
export fn sum_any() -> i64 => any_src([1]) + 1
""",
                encoding="utf-8",
            )
            chk_any = subprocess.run(
                [self.hgl_bin, "check", "--json", str(any_core)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk_any.returncode, 0, msg=chk_any.stdout + chk_any.stderr)
            any_code, any_data = run_checker(self.hgl_bin, any_core, "--baseline", str(BASELINE))
            self.assertEqual(any_code, 1, msg=json.dumps(any_data, indent=2))
            self.assertTrue(any(f["body"] == "export fn sum_any() -> i64" for f in any_data["unexpected"]))

            if os.environ.get("HGL_RUN_CPP_TESTS") == "1":
                native_core = td_path / "native" / "hgl"
                shutil.copytree(mut_core, native_core)
                native_hgl = native_core / "core" / "core.hgl"
                native_source = native_hgl.read_text(encoding="utf-8")
                native_source = native_source.replace(
                    "WrapDict(items:", "WrapDict<str, CmpResult>(items:"
                )
                native_source = (
                    native_source[: native_source.index("operator src_gen_parent")]
                    + native_source[native_source.index("operator scalar_pref") :]
                )
                native_source = (
                    native_source[: native_source.index("operator pack_only<")]
                    + native_source[native_source.index("operator src_two_seq_f64") :]
                )
                native_source = native_source.replace(
                    "impl fn pack_ext_gen_scalar", "impl const fn pack_ext_gen_scalar"
                ).replace("impl fn pack_ext_gen", "impl const fn pack_ext_gen").replace(
                    "impl fn pack_only_gen", "impl const fn pack_only_gen"
                ).replace("impl fn card_stream", "impl const fn card_stream").replace(
                    "impl fn stream_bound", "impl const fn stream_bound"
                )
                native_source = native_source.replace(
                    "impl const fn pack_ext_gen<U>(const x: list<i64>, rest: ...list<U>) -> CmpResult { when { return CmpResult.greater } }",
                    "impl const fn pack_ext_gen<U>(const x: list<i64>, rest: ...list<U>) -> CmpResult => CmpResult.greater",
                ).replace(
                    "impl const fn pack_only_gen<U>(xs: ...list<U>) -> CmpResult { when { return CmpResult.greater } }",
                    "impl const fn pack_only_gen<U>(xs: ...list<U>) -> CmpResult => CmpResult.greater",
                ).replace(
                    "impl const fn pack_ext_gen_scalar<U>(const x: list<i64>, rest: ...i64) -> CmpResult { when { return CmpResult.greater } }",
                    "impl const fn pack_ext_gen_scalar<U>(const x: list<i64>, rest: ...i64) -> CmpResult => CmpResult.greater",
                ).replace(
                    "impl const fn card_stream(rest: ...i64{2}) -> CmpResult { when { return CmpResult.greater } }",
                    "impl const fn card_stream(rest: ...i64{2}) -> CmpResult => CmpResult.greater",
                ).replace(
                    "impl const fn stream_bound(rest: ...i64{2}) -> CmpResult { when { return CmpResult.greater } }",
                    "impl const fn stream_bound(rest: ...i64{2}) -> CmpResult => CmpResult.greater",
                )
                native_source = native_source.replace(
                    "export fn bad_stream_two() -> i64 => sym_sink(card_stream(3, 4))\n",
                    "",
                ).replace(
                    "export fn good_stream_one() -> i64 => sym_sink(card_stream(3))\n",
                    "",
                ).replace(
                    "export fn forward_bound_two(rest: ...i64{2}) -> i64 => sym_value_sink(stream_bound(...rest))\n",
                    "",
                ).replace(
                    "export const fn forward_bound_one(rest: ...i64{1}) -> i64 => sym_value_sink(stream_bound(...rest))\n",
                    "",
                )
                native_source = native_source.replace(
                    "operator pack_ext_gen_scalar<R, X, Y>(const x: X, rest: ...Y) -> R\n"
                    "impl const fn pack_ext_gen_scalar<T>(const x: list<T>, rest: ...T) -> i64 => 1\n"
                    "impl const fn pack_ext_gen_scalar<U>(const x: list<i64>, rest: ...i64) -> CmpResult => CmpResult.greater\n"
                    "export fn bad_pack_ext_gen_scalar() -> i64 => sym_sink(pack_ext_gen_scalar([1], 2))\n",
                    "",
                )
                native_hgl.write_text(
                    native_source[: native_source.index("operator src_two_seq_f64")]
                    + native_source[native_source.index("export operator my_unsized_op") :],
                    encoding="utf-8",
                )
                base_prog = td_path / "base.hgl"
                base_prog.write_text(
                    "module probe_arch_6038_base\n"
                    "test t {\n"
                    "    assert bad_set_seq_lit() == 1\n"
                    "    assert bad_set_seq_named() == 1\n"
                    "    assert bad_unsized_list_seq_lit() == 1\n"
                    "    assert bad_f64_seq_lit() == 1\n"
                    "    assert eval sum_gen_fixed() == [11]\n"
                    "    assert eval probe_set_i64() == [11]\n"
                    "    assert eval probe_dict() == [11]\n"
                    "    assert eval sum_nullable() == [11]\n"
                    "    assert eval good_pref() == [21]\n"
                    "    assert good_sequence_index()\n"
                    "    assert good_fixed_seq() == 1\n"
                    "    assert good_let_list() == 1\n"
                    "    assert bad_wrap_dict() == 2\n"
                    "    assert eval bad_list_f64_beats_set() == [11]\n"
                    "    assert eval bad_list_parent_beats_set() == [11]\n"
                    "    assert eval bad_flip() == [11]\n"
                    "    assert eval bad_unsized_list_beats_set() == [11]\n"
                    "    assert bad_ret_set() == 2\n"
                    "    assert bad_ret_list() == 2\n"
                    "    assert bad_read() == 2\n"
                    "    assert bad_inferred_read() == 2\n"
                    "    assert eval good_scalar_pref() == [21]\n"
                    "    assert eval good_scalar_list_pref() == [21]\n"
                    "    assert eval bad_gen_sized() == [11]\n"
                    "    assert eval bad_generic_specific() == [11]\n"
                    "    assert eval good_exact_gen_fixed() == [21]\n"
                    "    assert eval good_second_const_fixed() == [21]\n"
                    "    assert eval good_default_extents() == [21]\n"
                    "    assert eval good_fixed_const_extra() == [21]\n"
                    "    assert eval good_phase_one() == [21]\n"
                    "    assert eval bad_second_fixed() == [11]\n"
                    "    assert eval bad_scalar_pass2() == [11]\n"
                    "    assert eval good_ret_phase() == [2]\n"
                    "    assert eval bad_sym_str() == [2]\n"
                    "    assert eval good_sym_i64() == [20]\n"
                    "    assert eval bad_sym_reverse_i64() == [2]\n"
                    "    assert eval good_sym_reverse_str() == [20]\n"
                    "    assert eval bad_sym_extent_two() == [2]\n"
                    "    assert eval good_sym_extent_one() == [20]\n"
                    "    assert eval bad_sym_extent_src_two() == [11]\n"
                    "    assert eval good_tie_both() == [21]\n"
                    "    assert eval good_tie_const_extra() == [21]\n"
                    "    assert eval good_tie_temporal_extra() == [21]\n"
                    "    assert eval bad_card_direct() == [2]\n"
                    "    assert eval bad_card_reverse_two() == [2]\n"
                    "    assert eval good_card_reverse_one() == [20]\n"
                    "    assert eval bad_range_bounded() == [2]\n"
                    "    assert eval good_range_bounded_three() == [20]\n"
                    "    assert eval bad_range_open() == [2]\n"
                    "    assert eval good_range_open_one() == [20]\n"
                    "    assert eval good_r5_default_omitted() == [21]\n"
                    "    assert eval good_r5_default_explicit() == [21]\n"
                    "    assert eval bad_pack_ext_gen() == [2]\n"
                    "    assert eval bad_pack_only_gen() == [2]\n"
                    "    assert eval good_tie_both_const_third() == [21]\n"
                    "    assert eval good_tie_both_temporal_third() == [21]\n"
                    "    assert eval bad_fixed() == [11]\n"
                    "    assert eval good_exact() == [21]\n"
                    "    assert eval good_pref_shared() == [21]\n"
                    "    assert eval good_pref_unsized() == [21]\n"
                    "    assert eval good_pref_gen() == [21]\n"
                    "    assert eval good_pref_plain() == [21]\n"
                    "    assert bad_id_seq() == 2\n"
                    "    assert bad_nested_id_seq() == 2\n"
                    "    assert bad_box_any() == 2\n"


                    "    assert eval bad_list_t_vs_parent() == [11]\n"
                    "    assert eval bad_nullable_vs_bare() == [11]\n"

                    "    assert bad_tuple_id() == 2\n"
                    "    assert bad_dict_box() == 2\n"
                    "    assert eval good_pref_first_dict() == [21]\n"
                    "    assert good_nullable_sequence()\n"
                    "    assert good_null_join(true)\n"
                    "    assert good_null_join(false)\n"
                    "    assert good_branch_join(true)\n"
                    "    assert good_branch_join(false)\n"
                    "    assert good_loop()\n"
                    "    assert good_nested_sequence()\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_base = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_arch_6038_base::t", str(native_core), str(base_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_base.returncode, 0, msg=run_base.stdout + run_base.stderr)

                redir_prog = td_path / "redir.hgl"
                redir_prog.write_text(
                    "module probe_arch_6038_redir\n"
                    "impl const fn my_seq_op(const x: list<i64>) -> i64 => 99\n"
                    "impl const fn my_list_op(x: list<i64, 2>) -> i64 => 99\n"
                    "impl const fn my_f64_list_op(x: list<i64, 2>) -> i64 => 99\n"
                    "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n"
                    "impl const fn convert(x: CmpResult) -> i64 => 81\n"
                    "impl const fn sym_sink(const x: CmpResult) -> i64 => 99\n"
                    "impl const fn my_unsized_op(x: list<i64>) -> i64 => 99\n"
                    "test t {\n"
                    "    assert bad_set_seq_lit() == 99\n"
                    "    assert bad_set_seq_named() == 99\n"
                    "    assert bad_unsized_list_seq_lit() == 99\n"
                    "    assert bad_f64_seq_lit() == 99\n"
                    "    assert eval sum_gen_fixed() == [0]\n"
                    "    assert eval probe_set_i64() == [0]\n"
                    "    assert eval probe_dict() == [0]\n"
                    "    assert eval sum_nullable() == [0]\n"
                    "    assert eval good_pref() == [21]\n"
                    "    assert good_sequence_index()\n"
                    "    assert good_fixed_seq() == 1\n"
                    "    assert good_let_list() == 1\n"
                    "    assert bad_wrap_dict() == 81\n"
                    "    assert eval bad_list_f64_beats_set() == [0]\n"
                    "    assert eval bad_list_parent_beats_set() == [0]\n"
                    "    assert eval bad_flip() == [0]\n"
                    "    assert eval bad_unsized_list_beats_set() == [0]\n"
                    "    assert bad_ret_set() == 81\n"
                    "    assert bad_ret_list() == 81\n"
                    "    assert eval bad_fixed() == [0]\n"
                    "    assert bad_inferred_read() == 81\n"
                    "    assert eval good_scalar_pref() == [21]\n"
                    "    assert eval good_scalar_list_pref() == [21]\n"
                    "    assert eval bad_gen_sized() == [0]\n"
                    "    assert eval bad_generic_specific() == [0]\n"
                    "    assert eval good_exact_gen_fixed() == [21]\n"
                    "    assert eval good_second_const_fixed() == [21]\n"
                    "    assert eval good_default_extents() == [21]\n"
                    "    assert eval good_fixed_const_extra() == [21]\n"
                    "    assert eval good_phase_one() == [21]\n"
                    "    assert eval bad_second_fixed() == [0]\n"
                    "    assert eval bad_scalar_pass2() == [0]\n"
                    "    assert eval good_ret_phase() == [2]\n"
                    "    assert eval bad_sym_str() == [99]\n"
                    "    assert eval good_sym_i64() == [20]\n"
                    "    assert eval bad_sym_reverse_i64() == [99]\n"
                    "    assert eval good_sym_reverse_str() == [20]\n"
                    "    assert eval bad_sym_extent_two() == [99]\n"
                    "    assert eval good_sym_extent_one() == [20]\n"
                    "    assert eval bad_sym_extent_src_two() == [0]\n"
                    "    assert eval good_tie_both() == [21]\n"
                    "    assert eval good_tie_const_extra() == [21]\n"
                    "    assert eval good_tie_temporal_extra() == [21]\n"
                    "    assert eval bad_card_direct() == [99]\n"
                    "    assert eval bad_card_reverse_two() == [99]\n"
                    "    assert eval good_card_reverse_one() == [20]\n"
                    "    assert eval bad_range_bounded() == [99]\n"
                    "    assert eval good_range_bounded_three() == [20]\n"
                    "    assert eval bad_range_open() == [99]\n"
                    "    assert eval good_range_open_one() == [20]\n"
                    "    assert eval good_r5_default_omitted() == [21]\n"
                    "    assert eval good_r5_default_explicit() == [21]\n"
                    "    assert eval bad_pack_ext_gen() == [81]\n"
                    "    assert eval bad_pack_only_gen() == [81]\n"
                    "    assert eval good_tie_both_const_third() == [21]\n"
                    "    assert eval good_tie_both_temporal_third() == [21]\n"
                    "    assert eval good_exact() == [21]\n"
                    "    assert eval good_pref_shared() == [21]\n"
                    "    assert eval good_pref_unsized() == [21]\n"
                    "    assert eval good_pref_gen() == [21]\n"
                    "    assert eval good_pref_plain() == [21]\n"
                    "    assert bad_id_seq() == 99\n"
                    "    assert bad_nested_id_seq() == 99\n"
                    "    assert bad_box_any() == 99\n"


                    "    assert eval bad_list_t_vs_parent() == [0]\n"
                    "    assert eval bad_nullable_vs_bare() == [0]\n"

                    "    assert bad_tuple_id() == 99\n"
                    "    assert bad_dict_box() == 99\n"
                    "    assert eval good_pref_first_dict() == [21]\n"
                    "    assert good_nullable_sequence()\n"
                    "    assert good_null_join(true)\n"
                    "    assert good_null_join(false)\n"
                    "    assert good_branch_join(true)\n"
                    "    assert good_branch_join(false)\n"
                    "    assert good_loop()\n"
                    "    assert good_nested_sequence()\n"
                    "}\n",
                    encoding="utf-8",
                )
                run_redir = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_arch_6038_redir::t", str(native_core), str(redir_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_redir.returncode, 0, msg=run_redir.stdout + run_redir.stderr)

                read_core = td_path / "read" / "hgl"
                shutil.copytree(native_core, read_core)
                read_prog = td_path / "read.hgl"
                read_prog.write_text(
                    "module probe_read_result\n"
                    "impl const fn convert(x: CmpResult) -> i64 => 99\n"
                    "test t { assert bad_read() == 99 }\n",
                    encoding="utf-8",
                )
                run_read = subprocess.run(
                    [self.hgl_bin, "test", "--target", "cpp", "--test", "probe_read_result::t", str(read_core), str(read_prog)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run_read.returncode, 0, msg=run_read.stdout + run_read.stderr)

                ret_core = td_path / "ret" / "hgl"
                shutil.copytree(native_core, ret_core)
                ret_hgl = ret_core / "core" / "core.hgl"
                ret_source = f64_hgl.read_text(encoding="utf-8")
                ret_hgl.write_text(
                    ret_hgl.read_text(encoding="utf-8")
                    + ret_source[
                        ret_source.index("operator two") : ret_source.index("operator src_pass1_vs_pass2")
                    ],
                    encoding="utf-8",
                )
                for label, expected, overrides in (
                    ("base", "2", ""),
                    (
                        "redir",
                        "99",
                        "impl const fn convert(x: CmpResult) -> i64 => 99\n"
                        "impl fn add_(lhs: i64, rhs: i64) -> i64 { when valid(lhs, rhs) { return 0 } }\n",
                    ),
                ):
                    add_result = "0" if label == "redir" else "11"
                    prog = td_path / f"ret_{label}.hgl"
                    prog.write_text(
                        f"module probe_ret_{label}\n"
                        + overrides
                        + "test t {\n"
                        + f"    assert bad_two() == {expected}\n"
                        + f"    assert bad_fixed_nullable() == {expected}\n"
                        + f"    assert bad_f64_vs_nullable() == {expected}\n"
                        + f"    assert bad_gen_vs_nullable() == {expected}\n"
                        + f"    assert bad_ret_inapplicable() == {expected}\n"
                        + f"    assert bad_ret_wrong_extent() == {expected}\n"
                        + f"    assert bad_ret_arity() == {expected}\n"
                        + f"    assert bad_ret_pass1_vs_sized_f64() == {expected}\n"
                        + f"    assert bad_ret_two_seq_f64() == {expected}\n"
                        + f"    assert bad_ret_gen_sized() == {expected}\n"
                        + f"    assert bad_ret_bare_t_vs_set() == {expected}\n"
                        + f"    assert bad_ret_guarded_set() == {expected}\n"
                        + f"    assert bad_ret_guarded_set_false() == {expected}\n"
                        + f"    assert bad_ret_expected_filter() == {expected}\n"
                        + f"    assert bad_ret_scalar_pass2() == {expected}\n"
                        + f"    assert bad_ret_nested_pass2() == {expected}\n"
                        + f"    assert bad_ret_default_extents() == {expected}\n"
                        + f"    assert bad_ret_cross_arity_specific() == {expected}\n"
                        + f"    assert bad_ret_generic_specific() == {expected}\n"
                        + "}\n",
                        encoding="utf-8",
                    )
                    run_ret = subprocess.run(
                        [self.hgl_bin, "test", "--target", "cpp", "--test", f"probe_ret_{label}::t", str(ret_core), str(prog)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(run_ret.returncode, 0, msg=run_ret.stdout + run_ret.stderr)
    def test_architect_decision_uncertainty_first(self) -> None:
        with tempfile.TemporaryDirectory(prefix="core_200_decision_") as td:
            td_path = Path(td)
            core_dir = copy_core_tree(td_path / "hgl")
            core_hgl = core_dir / "core" / "core.hgl"
            core_hgl.write_text(
                core_hgl.read_text(encoding="utf-8")
                + """
operator decision_choice<R, X, Y>(const x: X, const y: Y) -> R
impl const fn decision_choice(const x: list<i64>, const y: i64) -> i64 => 1
impl const fn decision_choice<U>(const x: set<i64>, const y: U) -> CmpResult => CmpResult.greater
export operator decision_sink<I, O>(const x: I) -> O
impl const fn decision_sink(const x: i64) -> i64 => 20
impl const fn decision_sink<T>(const x: T) -> i64 => 2
# FN-1: a pack parameter is never `const`, so what a forwarded pack makes goes to this one.
export operator decision_value_sink<I, O>(x: I) -> O
impl const fn decision_value_sink(x: i64) -> i64 => 20
impl const fn decision_value_sink<T>(x: T) -> i64 => 2
export fn bad_sym_same_head<T>(const value: T) -> i64 => decision_sink(decision_choice([1], value))

operator tq_src<T>(const x: T) -> i64
impl const fn tq_src(const x: i64) -> i64 => 1
impl fn tq_src<T>(const x: T) -> i64 { yield 0us: 1 }
export operator tq_snk<I>(x: I) -> i64
impl fn tq_snk(x: i64) -> i64 { when valid(x) { return 20 } }
export fn bad_tq() -> i64 => tq_snk(tq_src(1))
export fn bad_tq_binding() -> i64 {
    let inner: i64 = tq_src(1)
    return tq_snk(inner)
}
export fn bad_tq_alias() -> i64 {
    let inner: i64 = tq_src(1)
    let alias: i64 = inner
    return tq_snk(alias)
}
export fn bad_tq_block() -> i64 {
    let alias: i64 = { tq_src(1) }
    return tq_snk(alias)
}
export fn bad_tq_block_let() -> i64 {
    let alias: i64 = {
        let z: i64 = tq_src(1)
        z
    }
    return tq_snk(alias)
}
export fn bad_tq_assign() -> i64 {
    let inner: i64 = tq_src(1)
    var alias: i64 = 0
    alias = inner
    return tq_snk(alias)
}
export fn bad_tq_assign_block() -> i64 {
    var alias: i64 = 0
    alias = { tq_src(1) }
    return tq_snk(alias)
}
export fn bad_tq_list() -> i64 {
    let xs: list<i64> = [tq_src(1)]
    return tq_snk(xs[0])
}
export fn bad_tq_tuple() -> i64 {
    let t: tuple<i64, i64> = (tq_src(1), 2)
    return tq_snk(t[0])
}
export const fn tq_cid(const x: i64) -> i64 => x
export fn bad_tq_cid() -> i64 => tq_snk(tq_cid(tq_src(1)))
export fn bad_tq_for(s: i64) -> i64 {
    let xs: list<i64> = [tq_src(1)]
    for x in xs {
        let y: i64 = tq_snk(x)
    }
    return s
}
export fn good_tq_direct() -> i64 => tq_snk(1)
export fn good_tq_one() -> i64 {
    let one: i64 = 1
    return tq_snk(one)
}
export fn good_tq_cid() -> i64 => tq_snk(tq_cid(1))
export fn good_tq_reassigned() -> i64 {
    var alias: i64 = tq_src(1)
    alias = 1
    return tq_snk(alias)
}
operator mix<T>(const x: T) -> T
impl const fn mix(const x: i64) -> i64 => x
impl fn mix<T>(const x: T) -> T { yield 0us: x }
const fn read_scalar<X>(const x: X) -> i64 => 1
export fn raw_reset<X>(const x: X) -> i64 {
    var alias: X = x
    alias = mix(x)
    alias = x
    return tq_snk(read_scalar(alias))
}
export fn bad_tq_gen_reassign<X>(const x: X) -> i64 {
    var alias: i64 = 0
    alias = { tq_src(x) }
    return tq_snk(alias)
}
export operator ext_src<T>(const x: T) -> i64
export fn bad_req_gen_reassign<X>(const x: X) -> i64 requires ext_src(X) -> i64 {
    var alias: i64 = 0
    alias = ext_src(x)
    return tq_snk(alias)
}
export fn req_marked<X>(const x: X) -> i64 requires tq_snk(X) -> i64 {
    var alias: X = x
    alias = mix(x)
    alias = x
    return tq_snk(alias)
}

operator open_spread<R>(rest: ...i64) -> R
impl fn open_spread(rest: ...i64{1:*}) -> CmpResult { when { return CmpResult.greater } }
impl const fn open_spread<T>(rest: ...T) -> i64 => 1
export fn open_spread_forward(rest: ...i64{1:*}) -> i64 => decision_value_sink(open_spread(...rest))

operator exact_spread<R>(rest: ...i64) -> R
impl fn exact_spread(rest: ...i64{2}) -> CmpResult { when { return CmpResult.greater } }
impl const fn exact_spread<T>(rest: ...T) -> i64 => 1
export fn exact_spread_two(rest: ...i64{2}) -> i64 => decision_value_sink(exact_spread(...rest))
export const fn exact_spread_one(rest: ...i64{1}) -> i64 => decision_value_sink(exact_spread(...rest))

operator decision_mismatch<R, X>(const x: X) -> R
impl const fn decision_mismatch(const x: list<str>) -> i64 => 1
impl const fn decision_mismatch(const x: set<i64>) -> CmpResult => CmpResult.greater
export fn bad_mismatch() -> i64 => decision_sink(decision_mismatch([1]))

operator decision_guard<R, X>(const x: X) -> R
impl const fn decision_guard(const x: list<i64>) -> CmpResult => CmpResult.greater
impl const fn decision_guard<T>(const x: set<T>) -> i64 requires T == str => 1
export fn bad_guard() -> i64 => decision_sink(decision_guard([1]))
operator decision_unknown_guard<R, X>(const x: X) -> R
impl const fn decision_unknown_guard(const x: list<i64>) -> CmpResult => CmpResult.greater
impl const fn decision_unknown_guard<T, const enabled: bool>(const x: set<T>) -> i64 requires enabled => 1
export fn bad_unknown_guard() -> i64 => decision_sink(decision_unknown_guard([1]))

operator decision_expected<R, X>(const x: X) -> R
impl const fn decision_expected<T>(const x: list<T>) -> T => x[0]
impl const fn decision_expected(const x: set<i64>) -> CmpResult => CmpResult.greater
export fn bad_expected() -> i64 {
    let r: CmpResult = decision_expected([1])
    return decision_sink(r)
}
export fn bad_expected_unknown() -> i64 => decision_sink(decision_expected([1]))

operator decision_phase<R, X>(const x: X) -> R
impl const fn decision_phase(const x: list<i64>) -> i64 => 1
impl fn decision_phase(const x: set<i64>) -> CmpResult { yield 0us: CmpResult.greater }
export const fn good_phase() -> i64 {
    let r: i64 = decision_phase([1])
    return r
}
export fn bad_phase_graph() -> i64 => decision_sink(decision_phase([1]))
""",
                encoding="utf-8",
            )
            chk = subprocess.run(
                [self.hgl_bin, "check", "--json", str(core_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)

            code, data = run_checker(self.hgl_bin, core_dir, "--baseline", str(BASELINE))
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            self.assertEqual(
                {f["body"] for f in data["unexpected"]},
                {
                    "export fn bad_mismatch() -> i64",
                    "export fn bad_guard() -> i64",
                    "export fn bad_expected() -> i64",
                    "export fn bad_unknown_guard() -> i64",
                    "export fn good_tq_direct() -> i64",
                    "export fn good_tq_one() -> i64",
                    "export fn good_tq_cid() -> i64",
                    "export fn good_tq_reassigned() -> i64",
                },
            )
            expected_unresolved = {
                f"unresolved operand {reason} for `{operator}` in `{body}`"
                for body, operator, reason in (
                    ("export fn bad_tq() -> i64", "tq_snk", "type(s) ('unknown',)"),
                    ("export fn bad_tq_binding() -> i64", "tq_snk", "type(s) ('unknown',)"),
                    ("export fn bad_tq_alias() -> i64", "tq_snk", "phase"),
                    ("export fn bad_tq_block() -> i64", "tq_snk", "phase"),
                    ("export fn bad_tq_block_let() -> i64", "tq_snk", "phase"),
                    ("export fn bad_tq_assign() -> i64", "tq_snk", "phase"),
                    ("export fn bad_tq_assign_block() -> i64", "tq_snk", "phase"),
                    ("export fn bad_tq_list() -> i64", "tq_snk", "phase"),
                    ("export fn bad_tq_tuple() -> i64", "tq_snk", "phase"),
                    ("export fn bad_tq_cid() -> i64", "tq_snk", "phase"),
                    ("export fn bad_tq_for(s: i64) -> i64", "tq_snk", "phase"),
                    ("export fn raw_reset<X>(const x: X) -> i64", "tq_snk", "phase"),
                    ("export fn bad_tq_gen_reassign<X>(const x: X) -> i64", "tq_snk", "phase"),
                    ("export fn bad_req_gen_reassign<X>(const x: X) -> i64", "tq_snk", "phase"),
                    ("export fn bad_expected_unknown() -> i64", "decision_sink", "type(s) ('unknown',)"),
                    ("export fn bad_phase_graph() -> i64", "decision_sink", "type(s) ('unknown',)"),
                    (
                        "export fn bad_sym_same_head<T>(const value: T) -> i64",
                        "decision_sink",
                        "type(s) ('unknown',)",
                    ),
                    (
                        "export fn open_spread_forward(rest: ...i64{1: *}) -> i64",
                        "decision_value_sink",
                        "type(s) ('unknown',)",
                    ),
                    (
                        "export fn exact_spread_two(rest: ...i64{2}) -> i64",
                        "decision_value_sink",
                        "type(s) ('unknown',)",
                    ),
                    (
                        "export const fn exact_spread_one(rest: ...i64{1}) -> i64",
                        "decision_value_sink",
                        "type(s) ('unknown',)",
                    ),
                )
            }
            actual_unresolved = {
                item.split(": ", 1)[1] for item in data["unresolved_calls"]
            }
            self.assertEqual(
                actual_unresolved,
                expected_unresolved,
                msg=json.dumps(data, indent=2),
            )

            baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
            baseline["entries"].append(
                {
                    "kind": "operator_call",
                    "file": "hgl/core/core.hgl",
                    "body": "export fn bad_sym_same_head<T>(const value: T) -> i64",
                    "operator": "decision_sink",
                    "call": "decision_sink(decision_choice([1], value))",
                    "operand_types": ["unknown"],
                    "target_type": None,
                    "count": 1,
                }
            )
            baseline["entries"].append(
                {
                    "kind": "operator_call",
                    "file": "hgl/core/core.hgl",
                    "body": "export fn bad_tq() -> i64",
                    "operator": "tq_snk",
                    "call": "tq_snk(tq_src(1))",
                    "operand_types": ["unknown"],
                    "target_type": None,
                    "count": 1,
                }
            )
            custom_baseline = td_path / "baseline.json"
            custom_baseline.write_text(json.dumps(baseline), encoding="utf-8")
            code, data = run_checker(self.hgl_bin, core_dir, "--baseline", str(custom_baseline))
            self.assertEqual(code, 1, msg=json.dumps(data, indent=2))
            self.assertTrue(any("bad_sym_same_head" in item for item in data["unresolved_calls"]))
            self.assertTrue(
                any("export fn bad_tq() -> i64" in item for item in data["unresolved_calls"])
            )
            self.assertTrue(any("bad_tq" in str(entry) for entry in data["stale_baseline"]))

            malformed = td_path / "malformed.json"
            malformed.write_text("{not json", encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--hgl",
                    self.hgl_bin,
                    "--core-dir",
                    str(core_dir),
                    "--json",
                    "--baseline",
                    str(malformed),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 2, msg=proc.stdout + proc.stderr)
            self.assertIn("error:", proc.stderr)

    def check_probe(self, source: str, *extra_args: str) -> dict:
        """Check core with `source` added as the part `zz_probe`, which `hgl check` must accept."""
        with tempfile.TemporaryDirectory() as td:
            core_dir = copy_core_tree(Path(td))
            probe = core_dir / "core" / "zz_probe.hgl"
            probe.write_text(f"module core part zz_probe\n\n{source}", encoding="utf-8")
            proc = subprocess.run(
                [self.hgl_bin, "check", str(core_dir)], capture_output=True, text=True, check=False
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            code, data = run_checker(
                self.hgl_bin, core_dir, "--baseline", str(BASELINE), *extra_args
            )
        self.assertEqual(data["stale_baseline"], [])
        self.assertEqual(code, 1 if data["unexpected"] or data["unresolved_calls"] else 0)
        return data

    def assert_probe_reports(self, source: str, *expected: tuple[str, str, tuple[str, ...]]) -> None:
        """The calls reported in `source` are exactly `expected`: body, call, operand types."""
        data = self.check_probe(source)
        self.assertEqual(data["unresolved_calls"], [])
        self.assertEqual(
            sorted((f["body"], f["call"], tuple(f["operand_types"])) for f in data["unexpected"]),
            sorted(expected),
        )

    def assert_probe_unresolved(self, source: str, *expected: str) -> None:
        """`source` has one unresolved message for each of `expected`, which it contains."""
        data = self.check_probe(source)
        self.assertEqual(data["unexpected"], [])
        messages = data["unresolved_calls"]
        self.assertEqual(len(messages), len(expected), msg=json.dumps(messages, indent=2))
        for message, text in zip(messages, expected):
            self.assertIn(text, message)

    def test_704_current_core_counts(self) -> None:
        code, data = run_checker(self.hgl_bin, CORE_DIR)
        self.assertEqual(code, 0)
        known = sum(e["count"] for e in json.loads(BASELINE.read_text(encoding="utf-8"))["entries"])
        self.assertEqual(
            (len(data["unexpected"]), data["baselined_count"], len(data["unresolved_calls"])),
            (0, known, 0),
        )
        # The values of `earliest_start` and `latest_end` are among the calls checked.
        with tempfile.TemporaryDirectory() as td:
            core_dir = copy_core_tree(Path(td))
            core_hgl = core_dir / "core" / "core.hgl"
            text = core_hgl.read_text(encoding="utf-8")
            self.assertIn("= never + smallest_step\n", text)
            core_hgl.write_text(
                text.replace("= never + smallest_step\n", "= never\n"), encoding="utf-8"
            )
            _, fewer = run_checker(self.hgl_bin, core_dir, "--baseline", str(BASELINE))
        self.assertEqual(data["operator_calls_checked"] - 1, fewer["operator_calls_checked"])

    def test_704_calls_outside_bodies_are_reported(self) -> None:
        call = "convert<i64>(CmpResult.greater)"
        greater = ("CmpResult",)
        plain = "export const fn zz_plain(o: CmpResult) -> i64"
        cases = {
            "control": (f"{plain} => convert<i64>(o)\n", plain, "convert<i64>(o)"),
            "body comparison": (
                "export const fn zz_compared(o: CmpResult) -> bool => convert<i64>(o) >= 0\n",
                "export const fn zz_compared(o: CmpResult) -> bool",
                "convert<i64>(o)",
            ),
            "expect": (
                "export const fn zz_expect(o: CmpResult) -> i64\n"
                '    expect convert<i64>(o) >= 0 raises "numeric.out_of_range"\n    => 1\n',
                "export const fn zz_expect(o: CmpResult) -> i64",
                "convert<i64>(o)",
            ),
            "temporal expect": (
                "fn zz_node(const o: CmpResult, n: i64) -> i64\n"
                '    expect convert<i64>(o) >= 0 raises "numeric.out_of_range"\n'
                "{\n    when { return n }\n}\n",
                "fn zz_node(const o: CmpResult, n: i64) -> i64",
                "convert<i64>(o)",
            ),
            "parameter": (
                f"export const fn zz_default(n: i64 = {call}) -> i64 => n\n",
                f"export const fn zz_default(n: i64 = {call}) -> i64",
                call,
            ),
            "constant": (f"export const zz_constant: i64 = {call}\n", "export const zz_constant: i64", call),
            "configuration": (
                f"export const fn zz_cfg{{const k: i64 = {call}}}(n: i64) -> i64 => n + k\n",
                f"export const fn zz_cfg{{const k: i64 = {call}}}(n: i64) -> i64",
                call,
            ),
            "generic": (
                f"export const fn zz_gen<const k: i64 = {call}>(n: i64) -> i64 => n + k\n",
                f"export const fn zz_gen<const k: i64 = {call}>(n: i64) -> i64",
                call,
            ),
            "field": (f"export struct ZzS {{\n    x: i64 = {call}\n}}\n", "export struct ZzS", call),
            "struct generic": (
                f"struct ZzG<T, const k: i64 = {call}> {{\n    x: T\n}}\n",
                f"struct ZzG<T, const k: i64 = {call}>",
                call,
            ),
            "enum value": (f"enum ZzE {{ a = {call} }}\n", "enum ZzE", call),
            "operator default": (
                f"export operator zz_op(x: i64, y: i64 = {call}) -> i64\n",
                f"export operator zz_op(x: i64, y: i64 = {call}) -> i64",
                call,
            ),
            "operator property": (
                "export operator zz_law<T>(x: T, y: T) -> T\n"
                f"    properties<i64> {{ associative, identity = {call} }}\n"
                "    properties<f64, str> { associative }\n",
                "export operator zz_law<T>(x: T, y: T) -> T",
                call,
            ),
        }
        for name, (source, body, text) in cases.items():
            with self.subTest(name):
                expected = [(body, text, greater)]
                if ">= 0" in source:
                    # Core's `ge_` for `i64` is generic, in a condition as in a body.
                    expected.append((body, "convert<i64>(o) >= 0", ("i64", "i64")))
                self.assert_probe_reports(source, *expected)

    def test_704_declared_type_is_the_expected_type(self) -> None:
        # `zz_get` has a concrete candidate for `str` alone, so the place decides.
        operator = (
            "export operator zz_get<O>(o: CmpResult) -> O\n"
            'impl const fn zz_get(o: CmpResult) -> str => "text"\n'
            "impl const fn zz_get<O>(o: CmpResult) -> O requires O == i64 => 1\n"
        )
        call = "zz_get(CmpResult.greater)"
        greater = ("CmpResult",)
        self.assert_probe_reports(
            operator
            + f"const zz_text: str = {call}\nconst zz_number: i64 = {call}\n"
            + f"struct ZzF {{\n    a: str = {call}\n    b: i64 = {call}\n}}\n"
            + "abstract struct ZzP {\n    c: i64\n    d: str\n}\n"
            + f"struct ZzC : ZzP {{\n    c = {call}\n    d = {call}\n}}\n",
            ("const zz_number: i64", call, greater),
            ("struct ZzF", call, greater),
            ("struct ZzC: ZzP", call, greater),
        )

    def test_704_module_constants_have_their_types_where_not_shadowed(self) -> None:
        self.assert_probe_reports(
            "export const fn zz_step() -> datetime => never + smallest_step\n"
            "const zz_later: datetime = zz_first + smallest_step\n"
            "const zz_first: datetime = never\n"
            "const zz_side: CmpResult = CmpResult.greater\n"
            "const fn zz_const() -> str => convert<str>(zz_side)\n"
            "const fn zz_param(zz_side: i64) -> str => convert<str>(zz_side)\n"
            "const fn zz_let(n: i64) -> str {\n"
            "    let zz_side = n\n    return convert<str>(zz_side)\n}\n"
            "const fn zz_loop(all: list<i64>) -> str {\n"
            "    for zz_side in all { return convert<str>(zz_side) }\n"
            '    return ""\n}\n',
            ("const fn zz_const() -> str", "convert<str>(zz_side)", ("CmpResult",)),
        )
        # A lambda's parameter hides the constant, and its type is not inferred.
        self.assert_probe_unresolved(
            "const zz_side: i64 = 1\n"
            "const fn zz_apply(f: const fn(CmpResult) -> str, o: CmpResult) -> str => f(o)\n"
            "const fn zz_lambda(o: CmpResult) -> str =>\n"
            "    zz_apply(fn(zz_side) => convert<str>(zz_side), o)\n",
            "for `convert` in `const fn zz_lambda",
        )

    def test_704_unknown_item_with_an_expression_is_unresolved(self) -> None:
        import check_core_bodies as ccb

        def tree(*nodes: ccb.Node) -> ccb.SourceFileInfo:
            source = b"instantiate f<1 + 2>\n"
            root = ccb.Node("SourceFile", 0, len(source), list(nodes))
            return ccb.SourceFileInfo("hgl/x.hgl", Path("x.hgl"), source, (0,), root)

        literal = ccb.Node("Literal", 14, 15)
        total = ccb.Node("BinaryExpr", 14, 19, [literal])
        for kind in ("InstantiateDecl", "SomeNewDecl"):
            with self.subTest(kind):
                sf = tree(ccb.Node(kind, 0, 20, [ccb.Node("GenericArgs", 13, 20, [total])]))
                self.assertEqual(
                    ccb.unaudited_expressions(sf, sf.root.children[0]),
                    [f"hgl/x.hgl:1:15: expression `1 + 2` in a `{kind}`, which this script does not audit"],
                )
                quiet = tree(ccb.Node(kind, 0, 20, [ccb.Node("GenericArgs", 13, 20, [literal])]))
                self.assertEqual(ccb.unaudited_expressions(quiet, quiet.root.children[0]), [])

        # End to end: core declares no `instantiate`, and one with a computed argument fails.
        self.assert_probe_unresolved(
            "const fn zz_sized<const k: i64>() -> i64 => k\ninstantiate zz_sized<1 + 2>\n",
            "in a `InstantiateDecl`",
        )

    def test_705_exported_operator_given_as_a_function(self) -> None:
        apply = "const fn zz_apply(f: const fn(CmpResult) -> i64, o: CmpResult) -> i64 => f(o)\n"
        header = "export const fn zz_given(o: CmpResult) -> i64"
        for argument, call in (
            ("zz_apply(convert, o)", "convert"),
            ("zz_apply(convert<i64>, o)", "convert<i64>"),
            ("zz_apply((convert), o)", "convert"),
            ("zz_apply(o: o, f: convert)", "convert"),
        ):
            with self.subTest(argument):
                self.assert_probe_reports(
                    f"{apply}{header} => {argument}\n", (header, call, ("CmpResult",))
                )

    def test_705_closed_operators_and_functions_are_quiet(self) -> None:
        self.assert_probe_reports(
            "const fn zz_apply(f: const fn(i64, i64) -> i64, o: i64) -> i64 => f(o, o)\n"
            "const fn zz_sum(a: i64, b: i64) -> i64 => a + b\n"
            "const fn zz_operator(o: i64) -> i64 => zz_apply(add_, o)\n"
            "const fn zz_declared(o: i64) -> i64 => zz_apply(zz_sum, o)\n"
            "const fn zz_passed(f: const fn(i64, i64) -> i64, o: i64) -> i64 => zz_apply(f, o)\n"
            # A parameter hides the operator of its name.
            "const fn zz_hidden(add_: const fn(i64, i64) -> i64, o: i64) -> i64 => zz_apply(add_, o)\n"
            "const fn zz_value(convert: i64) -> i64 => convert\n"
            # The result of a `const fn(...)` parameter has its declared type.
            "const fn zz_result(f: const fn(i64, i64) -> i64) -> str => convert<str>(f(1, 2))\n"
        )

    def test_705_kind_of_the_function_type_decides_the_phase(self) -> None:
        operator = (
            "export operator zz_op(x: i64) -> i64\n"
            "impl const fn zz_op(x: i64) -> i64 => x\n"
        )
        temporal = "fn zz_graph(f: fn(i64) -> i64, x: i64) -> i64 => f(x)\n"
        value = "fn zz_lifted(const f: i64, g: const fn(i64) -> i64, x: i64) -> i64 => x\n"
        self.assert_probe_reports(
            operator
            + temporal
            + value
            + "fn zz_composed(x: i64) -> i64 => zz_graph(zz_op, x)\n"
            + "fn zz_computed(x: i64) -> i64 => zz_lifted(1, zz_op, x)\n",
            ("fn zz_composed(x: i64) -> i64", "zz_op", ("i64",)),
        )

    def test_705_temporal_function_type_in_value_code(self) -> None:
        # The concrete value candidate closes no `fn(...)`: the temporal one is generic.
        prelude = (
            "export operator zz_op<T>(x: T) -> T\n"
            "impl const fn zz_op(x: i64) -> i64 => x\n"
            "impl fn zz_op<T>(x: T) -> T { when { return x } }\n"
            "const fn zz_graph(f: fn(i64) -> i64, x: i64) -> i64 => x\n"
            "const fn zz_value(f: const fn(i64) -> i64, x: i64) -> i64 => f(x)\n"
        )
        cases = {
            "body": ("const fn zz(x: i64) -> i64", " => {}(zz_op, x)"),
            "hook": ("fn zz(x: i64) -> i64", " {{ when {{ return {}(zz_op, x) }} }}"),
            "constant": ("const zz: i64", " = {}(zz_op, 1)"),
            "field": ("struct Zz", " {{\n    x: i64 = {}(zz_op, 1)\n}}"),
            "configuration": ("const fn zz{{const k: i64 = {}(zz_op, 1)}}(x: i64) -> i64", " => x"),
            "expect": (
                "const fn zz(x: i64) -> i64",
                '\n    expect {}(zz_op, x) != 1 || true raises "numeric.out_of_range"\n    => x',
            ),
        }
        for name, (header, rest) in cases.items():
            with self.subTest(name):
                data = self.check_probe(prelude + (header + rest).format("zz_graph") + "\n")
                self.assertEqual(data["unresolved_calls"], [])
                self.assertIn(
                    (header.format("zz_graph"), "zz_op", ["i64"]),
                    [(f["body"], f["call"], f["operand_types"]) for f in data["unexpected"]],
                )
                quiet = self.check_probe(prelude + (header + rest).format("zz_value") + "\n")
                self.assertEqual([f for f in quiet["unexpected"] if f["operator"] == "zz_op"], [])

    def test_705_generic_function_type_is_unresolved(self) -> None:
        self.assert_probe_unresolved(
            "const fn zz_apply<V>(f: const fn(V, V) -> V, x: V) -> V => f(x, x)\n"
            "const fn zz_generic(o: f64) -> f64 => zz_apply(add_, o)\n",
            "operator `add_` given as a function",
        )

    def test_706_tuple_index_forms(self) -> None:
        head = "const zz_at: i64 = 1\nconst zz_alias: i64 = zz_at\nconst zz_first: i64 = 0x0\n"
        signature = "const fn zz_o(p: tuple<i64, CmpResult>) -> str"
        for index in ("1", "0x1", "0b1", "0_1", "(1)", "((0x1))", "zz_at", "(zz_alias)", "0 + 1"):
            with self.subTest(index):
                call = f"convert<str>(p[{index}])"
                self.assert_probe_reports(
                    f"{head}{signature} => {call}\n", (signature, call, ("CmpResult",))
                )
        self.assert_probe_reports(
            head
            + "".join(
                f"const fn zz_{n}(p: tuple<i64, CmpResult>) -> str => convert<str>(p[{index}])\n"
                for n, index in enumerate(("0", "0x0", "0_0", "(0)", "zz_first"))
            )
        )

    def test_706_unknown_tuple_index(self) -> None:
        self.assert_probe_unresolved(
            "const fn zz_o<const at: i64>(p: tuple<i64, CmpResult>) -> str => convert<str>(p[at])\n",
            "for `convert` in `const fn zz_o",
        )
        # The generic parameter hides the constant of its name.
        self.assert_probe_unresolved(
            "const zz_at: i64 = 0\n"
            "const fn zz_o<const zz_at: i64>(p: tuple<i64, CmpResult>) -> str =>\n"
            "    convert<str>(p[zz_at])\n",
            "for `convert` in `const fn zz_o",
        )
        # A pack before the position leaves its member unknown; the one ahead of it is known.
        self.assert_probe_unresolved(
            "export operator zz_text<T>(value: T) -> str\n"
            'impl const fn zz_text(value: i64) -> str => ""\n'
            'impl const fn zz_text<T>(value: T) -> str => ""\n'
            "const fn zz_ahead<...Ts{2:*}>(p: tuple<i64, ...Ts>) -> str => zz_text(p[0])\n"
            "const fn zz_after<...Ts{2:*}>(p: tuple<...Ts, i64>) -> str => zz_text(p[1])\n",
            "for `zz_text` in `const fn zz_after",
        )
        self.assert_probe_reports(
            "const fn zz_same<const at: i64>(p: tuple<i64, i64>) -> str => convert<str>(p[at])\n"
        )

    def test_707_temporal_literal_types_follow_the_parts_written(self) -> None:
        import check_core_bodies as ccb

        cases = {
            "@2026-01-02": "date",
            "@10:00": "time",
            "@10:00:00.5": "time",
            "@2026-01-02T10:00:00": "civil_datetime",
            "@2026-01-02T10:00Z": "datetime",
            "@2026-01-02T10:00:00+01:00": "datetime",
            "@2026-01-02T10:00:00-05": "datetime",
            "@2026-09-03T08:30+00:00[UTC]": "zoned_datetime",
            "@2026-09-03T08:30[Europe/London]": "zoned_datetime",
            "@10:00:00[UTC]": "zoned_time",
            "@10:00:00[Europe/London]": "zoned_time",
            "@[UTC]": "timezone",
            "@[Europe/London]": "timezone",
            "@[Etc/GMT+1]": "timezone",
        }
        for literal, expected in cases.items():
            with self.subTest(literal):
                self.assertEqual(ccb.temporal_literal_type(literal), expected)

    def test_707_temporal_literals_are_judged_by_their_type(self) -> None:
        # Two zoned literals compare as two `zoned_datetime` values do, with no report.
        zoned = "@2026-09-03T08:30+00:00[UTC]"
        self.assert_probe_reports(
            f"export const fn zz_same() -> bool => {zoned} == {zoned}\n"
        )
        # A literal with no offset is civil, so a `datetime` candidate does not protect it.
        operator = (
            "export operator zz_lit<T>(value: T) -> str\n"
            'impl const fn zz_lit(value: datetime) -> str => "instant"\n'
            'impl const fn zz_lit<T>(value: T) -> str => "generic"\n'
        )
        call = "zz_lit(@2026-01-02T10:00:00)"
        self.assert_probe_reports(
            operator + f"export const fn zz_civil() -> str => {call}\n",
            ("export const fn zz_civil() -> str", call, ("civil_datetime",)),
        )

    def test_707_switch_on_a_value_of_unknown_type_is_unresolved(self) -> None:
        source = (
            "export const fn zz_switch(at: const fn() -> str) -> i64 {\n"
            "    let same = fn(x) => x\n"
            '    switch same(at()) { case "a": return 1\n'
            "        default: return 0 }\n"
            "}\n"
        )
        data = self.check_probe(source, "--check-switch-eq")
        self.assertEqual(data["unexpected"], [])
        self.assertEqual(len(data["unresolved_calls"]), 1, msg=data["unresolved_calls"])
        self.assertIn("`switch same(at())` in `export const fn zz_switch", data["unresolved_calls"][0])
        # The option alone asks for the selector's type.
        self.assertEqual(self.check_probe(source)["unresolved_calls"], [])

    def test_707_switch_on_a_value_function_result_is_reported(self) -> None:
        data = self.check_probe(
            "export const fn zz_switch(f: const fn(i64) -> Rolling, n: i64) -> i64 {\n"
            "    switch f(n) { case Rolling.following: return 1\n"
            "        default: return 0 }\n"
            "}\n",
            "--check-switch-eq",
        )
        self.assertEqual(data["unresolved_calls"], [])
        self.assertEqual(
            [(f["call"], f["operand_types"]) for f in data["unexpected"]],
            [("switch f(n)", ["Rolling", "Rolling"])],
        )


class Type16TupleDeltaUnitTests(unittest.TestCase):
    """Pure-Python unit tests for TYPE-16 tuple-delta normalization, spread cardinality, and widening (#855)."""

    @classmethod
    def setUpClass(cls) -> None:
        if str(REPO_ROOT / "scripts") not in sys.path:
            sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import check_core_bodies as ccb

        cls.ccb = ccb

    def test_855_empty_and_variadic_tuple_delta_atomic_stripping(self) -> None:
        ccb = self.ccb

        # Empty tuple: `delta<tuple<>>` is `tuple<>`, which is composite under TYPE-9.
        self.assertFalse(ccb._is_non_composite_type("delta<tuple<>>"))
        self.assertEqual(ccb.normalize_type("delta<tuple<>>"), "tuple<>")
        self.assertEqual(ccb.normalize_type("atomic<delta<tuple<>>>"), "atomic<tuple<>>")
        self.assertEqual(ccb.normalize_type("atomic<tuple<>>"), "atomic<tuple<>>")

        # Unconstrained or possibly-empty variadic tuple packs cannot strip `atomic<...>`.
        for raw in (
            "delta<tuple<...Ts>>",
            "delta<tuple<...Ts>>?",
            "delta<tuple<...Ts{0:*}>>",
            "delta<tuple<...Ts{0}>>",
            "delta<tuple<...Ts{0:2}>>",
            "delta<tuple<...Ts, ...Us>>",
        ):
            with self.subTest(possibly_empty=raw):
                self.assertFalse(ccb._is_non_composite_type(raw))
                self.assertEqual(ccb.normalize_type(f"atomic<{raw}>"), f"atomic<{raw}>")

        # Tuples with at least one fixed member or a pack with minimum >= 1 have an own delta type.
        for raw in (
            "delta<tuple<i64>>",
            "delta<tuple<T>>",
            "delta<tuple<i64, ...Ts>>",
            "delta<tuple<...Ts, i64>>",
            "delta<tuple<...Ts{1:*}>>",
            "delta<tuple<...Ts{2}>>",
            "delta<tuple<...Ts{1:3}>>",
            "delta<tuple<...Ts{0:*}, ...Us{1:*}>>",
            "delta<tuple<>?>",
        ):
            with self.subTest(nonempty=raw):
                self.assertTrue(ccb._is_non_composite_type(raw))
                self.assertEqual(ccb.normalize_type(f"atomic<{raw}>"), raw)

        # Nested `delta<delta<tuple<...>>>` still preserves `atomic<...>` when possibly empty.
        self.assertEqual(ccb.normalize_type("delta<delta<tuple<>>>"), "tuple<>")
        self.assertEqual(ccb.normalize_type("delta<delta<tuple<...Ts>>>"), "delta<tuple<...Ts>>")
        self.assertEqual(
            ccb.normalize_type("atomic<delta<delta<tuple<...Ts>>>>"),
            "atomic<delta<tuple<...Ts>>>",
        )
        self.assertEqual(
            ccb.normalize_type("atomic<delta<delta<tuple<i64>>>>"),
            "delta<tuple<i64>>",
        )

    def test_855_requires_guard_atomic_identity_for_empty_and_variadic_tuple_deltas(self) -> None:
        ccb = self.ccb
        req_eq = ccb.ReqCompare("==", "U", "atomic<U>")
        req_ne = ccb.ReqCompare("!=", "U", "atomic<U>")

        # Unconstrained `<...Ts>` and `{0:*}`: `U == atomic<U>` and `U != atomic<U>` are both unknown (None).
        for bound_u in ("delta<tuple<...Ts>>", "delta<tuple<...Ts{0:*}>>"):
            with self.subTest(unknown=bound_u):
                self.assertIsNone(
                    ccb.eval_requires(
                        req_eq,
                        {},
                        set(),
                        {"U": bound_u},
                        symbolic_type_params=frozenset({"Ts"}),
                    )
                )
                self.assertIsNone(
                    ccb.eval_requires(
                        req_ne,
                        {},
                        set(),
                        {"U": bound_u},
                        symbolic_type_params=frozenset({"Ts"}),
                    )
                )

        # Concrete empty tuple: `delta<tuple<>>` normalizes to `tuple<> != atomic<tuple<>>`.
        self.assertIs(
            ccb.eval_requires(req_eq, {}, set(), {"U": "delta<tuple<>>"}),
            False,
        )
        self.assertIs(
            ccb.eval_requires(req_ne, {}, set(), {"U": "delta<tuple<>>"}),
            True,
        )

        # Guaranteed-nonempty tuples: `delta<tuple<...>>` is atomic (`U == atomic<U>` is True).
        for bound_u, syms in (
            ("delta<tuple<...Ts{1:*}>>", frozenset({"Ts"})),
            ("delta<tuple<i64, ...Ts>>", frozenset({"Ts"})),
            ("delta<tuple<i64, str>>", frozenset()),
        ):
            with self.subTest(atomic=bound_u):
                self.assertIs(
                    ccb.eval_requires(
                        req_eq, {}, set(), {"U": bound_u}, symbolic_type_params=syms
                    ),
                    True,
                )
                self.assertIs(
                    ccb.eval_requires(
                        req_ne, {}, set(), {"U": bound_u}, symbolic_type_params=syms
                    ),
                    False,
                )

    def test_855_tuple_delta_updated_type_preserves_spread_cardinality(self) -> None:
        ccb = self.ccb
        cases = (
            (["...Ts{1:*}"], "tuple<...delta<Ts>?{1:*}>"),
            (["...Ts{ 1 : * }"], "tuple<...delta<Ts>?{1:*}>"),
            (["...Ts{0:*}"], "tuple<...delta<Ts>?{0:*}>"),
            (["...Ts{2}"], "tuple<...delta<Ts>?{2}>"),
            (["...Ts{1:3}"], "tuple<...delta<Ts>?{1:3}>"),
            (["...i64{1:*}"], "tuple<...i64?{1:*}>"),
            (["...list<str>{2:*}"], "tuple<...delta<list<str>>?{2:*}>"),
            (["...f64?{1:*}"], "tuple<...delta<f64?>?{1:*}>"),
            (
                ["i64", "list<str>", "...Ts{1:*}"],
                "tuple<i64?, delta<list<str>>?, ...delta<Ts>?{1:*}>",
            ),
            (
                ["i64", "list<str>", "...Ts"],
                "tuple<i64?, delta<list<str>>?, ...delta<Ts>?>",
            ),
        )
        for members, expected in cases:
            with self.subTest(members=members):
                actual = ccb.tuple_delta_updated_type(members)
                self.assertEqual(actual, expected)
                self.assertEqual(ccb.normalize_type(actual), expected)

    def test_855_delta_types_do_not_widen_elementwise(self) -> None:
        ccb = self.ccb

        # TYPE-16b: own-delta types are invariant in T (no elementwise widening across delta<...>).
        for given, exp, expected in (
            ("delta<tuple<i64, str>>", "delta<tuple<f64, str>>", False),
            ("delta<tuple<i64, str>>", "delta<tuple<i64?, str>>", False),
            ("delta<tuple<i64, str>>", "delta<tuple<i64, str>>", True),
            ("delta<tuple<i64, str>>", "delta<tuple<i64, str>?>", True),
            ("delta<tuple<i64, str>>", "delta<tuple<f64, str>?>", False),
            ("tuple<i64?, str?>", "delta<tuple<i64, str>>", True),
            ("tuple<f64?, str?>", "delta<tuple<f64, str>>", True),
            ("tuple<i64?, str?>", "delta<tuple<i64, str>?>", True),
            ("tuple<str, str>", "delta<tuple<i64, str>>", False),
            ("tuple<i64>", "delta<tuple<i64, str>>", False),
            ("delta<list<i64>>", "delta<list<f64>>", False),
            ("delta<list<i64, 2>>", "delta<list<i64>>", False),
            ("delta<list<i64, 2>>", "delta<list<i64, 3>>", False),
            ("delta<list<i64, N>>", "delta<list<i64, 2>>", True),
            ("delta<list<i64>>", "delta<list<i64>?>", True),
            ("delta<list<i64>>", "delta<list<f64>?>", False),
            ("delta<set<i64>>", "delta<set<f64>>", False),
            ("delta<dict<i64, i64>>", "delta<dict<i64, f64>>", False),
            ("delta<i64?>", "delta<f64?>", False),
            ("i64", "delta<f64?>", True),
        ):
            with self.subTest(given=given, exp=exp):
                self.assertEqual(ccb.concrete_type_may_widen_to(given, exp, {}), expected)

        self.assertFalse(
            ccb.concrete_type_may_widen_to(
                "delta<Sub>", "delta<Base>", {"Sub": "Base"}, struct_types={"Sub", "Base"}
            )
        )
        self.assertTrue(
            ccb.concrete_type_may_widen_to(
                "delta<Sub>", "delta<Sub?>", {"Sub": "Base"}, struct_types={"Sub", "Base"}
            )
        )

        # `unify_type_pattern` preserves the same delta invariance when widening is enabled.
        self.assertFalse(
            ccb.unify_type_pattern(
                "delta<tuple<f64, str>>",
                "delta<tuple<i64, str>>",
                frozenset(),
                {},
                allow_widening=True,
            )
        )
        self.assertFalse(
            ccb.unify_type_pattern(
                "delta<tuple<T, f64>>",
                "delta<tuple<str, i64>>",
                frozenset({"T"}),
                {},
                allow_widening=True,
            )
        )
        self.assertFalse(
            ccb.unify_type_pattern(
                "delta<list<f64>>",
                "delta<list<i64>>",
                frozenset(),
                {},
                allow_widening=True,
            )
        )
        self.assertTrue(
            ccb.unify_type_pattern(
                "delta<tuple<i64, str>?>",
                "delta<tuple<i64, str>>",
                frozenset(),
                {},
                allow_widening=True,
            )
        )
        subst: dict[str, str] = {}
        self.assertTrue(
            ccb.unify_type_pattern(
                "delta<T?>",
                "delta<list<i64>>",
                frozenset({"T"}),
                subst,
                allow_widening=True,
            )
        )
        self.assertEqual(subst, {"T": "list<i64>"})
        self.assertTrue(
            ccb.unify_type_pattern(
                "delta<tuple<i64, str>>",
                "tuple<i64?, str?>",
                frozenset(),
                {},
                allow_widening=True,
            )
        )
        self.assertFalse(
            ccb.unify_type_pattern(
                "delta<list<T>>",
                "delta<list<i64, 2>>",
                frozenset({"T"}),
                {},
                allow_widening=True,
            )
        )
        list_subst: dict[str, str] = {}
        self.assertTrue(
            ccb.unify_type_pattern(
                "delta<list<T, N>>",
                "delta<list<i64, 2>>",
                frozenset({"T", "N"}),
                list_subst,
                allow_widening=True,
            )
        )
        self.assertEqual(list_subst, {"T": "i64", "N": "2"})

    def test_855_delta_unknown_const_strict_mode(self) -> None:
        ccb = self.ccb

        # Possible equality (`allow_unknown_const=True`) admits unevaluated `N` against `2`.
        self.assertTrue(
            ccb.concrete_type_may_widen_to(
                "delta<list<i64, N>>", "delta<list<i64, 2>>", {}, allow_unknown_const=True
            )
        )
        self.assertTrue(
            ccb.unify_type_pattern(
                "delta<list<i64, 2>>",
                "delta<list<i64, N>>",
                frozenset(),
                {},
                allow_widening=True,
                allow_unknown_const=True,
            )
        )

        # Certainty pass (`allow_unknown_const=False`) requires proof: `N` != `2`, `1 + 1` == `2`.
        self.assertFalse(
            ccb.concrete_type_may_widen_to(
                "delta<list<i64, N>>", "delta<list<i64, 2>>", {}, allow_unknown_const=False
            )
        )
        self.assertFalse(
            ccb.concrete_type_may_widen_to(
                "delta<list<i64, N>>", "delta<list<i64, 2>?>", {}, allow_unknown_const=False
            )
        )
        self.assertTrue(
            ccb.concrete_type_may_widen_to(
                "delta<list<i64, 1 + 1>>", "delta<list<i64, 2>>", {}, allow_unknown_const=False
            )
        )
        self.assertFalse(
            ccb.unify_type_pattern(
                "delta<list<i64, 2>>",
                "delta<list<i64, N>>",
                frozenset(),
                {},
                allow_widening=True,
                allow_unknown_const=False,
            )
        )
        self.assertTrue(
            ccb.unify_type_pattern(
                "delta<list<i64, 2>>",
                "delta<list<i64, 1 + 1>>",
                frozenset(),
                {},
                allow_widening=True,
                allow_unknown_const=False,
            )
        )

    def test_855_declared_pack_bounds_carried_into_normalization_and_guards(self) -> None:
        ccb = self.ccb

        def make_fn_decl(header: str) -> tuple[bytes, object]:
            src = header.encode("utf-8")
            lt = header.find("<")
            gt = header.find(">", lt + 1) if lt != -1 else -1
            children = []
            if lt != -1 and gt != -1:
                gp_children = []
                cursor = lt + 1
                for part in header[lt + 1 : gt].split(","):
                    raw_start = header.index(part, cursor)
                    trimmed = part.strip()
                    p_start = raw_start + part.index(trimmed)
                    p_end = p_start + len(trimmed)
                    p_children = []
                    if trimmed.startswith("..."):
                        p_children.append(ccb.Node(kind="Ellipsis", start=p_start, end=p_start + 3, children=[]))
                        rest = trimmed[3:]
                        brace = rest.find("{")
                        ident = rest[:brace].strip() if brace != -1 else rest.strip()
                        i_start = p_start + 3 + rest.index(ident)
                        p_children.append(ccb.Node(kind="Ident", start=i_start, end=i_start + len(ident), children=[]))
                        if brace != -1:
                            p_children.append(
                                ccb.Node(kind="PackCardinality", start=p_start + 3 + brace, end=p_end, children=[])
                            )
                    else:
                        p_children.append(ccb.Node(kind="Ident", start=p_start, end=p_end, children=[]))
                    gp_children.append(ccb.Node(kind="GenericParam", start=p_start, end=p_end, children=p_children))
                    cursor = raw_start + len(part) + 1
                children.append(ccb.Node(kind="GenericParams", start=lt, end=gt + 1, children=gp_children))
            return src, ccb.Node(kind="FnDecl", start=0, end=len(src), children=children)

        # Direct unit checks on `parse_generic_pack_bounds` and `normalize_type(..., pack_bounds=...)`.
        for decl_src, expected_bounds, expect_atomic_stripped in (
            ("impl const fn convert<...Ts{1:*}>(value: delta<tuple<...Ts>>) -> str", {"Ts": (1, None)}, True),
            ("export const fn f<...Ts{ 2 : 4 }>(value: delta<tuple<...Ts>>) -> str", {"Ts": (2, 4)}, True),
            ("export const fn f<...Ts{2}>(value: delta<tuple<...Ts>>) -> str", {"Ts": (2, 2)}, True),
            ("export const fn f<...Ts{0:*}>(value: delta<tuple<...Ts>>) -> str", {"Ts": (0, None)}, False),
            ("export const fn f<...Ts>(value: delta<tuple<...Ts>>) -> str", {}, False),
        ):
            with self.subTest(decl=decl_src):
                src_bytes, fn_node = make_fn_decl(decl_src)
                bounds = ccb.parse_generic_pack_bounds(fn_node, src_bytes)
                self.assertEqual(bounds, expected_bounds)
                expected_norm = (
                    "delta<tuple<...Ts>>" if expect_atomic_stripped else "atomic<delta<tuple<...Ts>>>"
                )
                self.assertEqual(
                    ccb.normalize_type("atomic<delta<tuple<...Ts>>>", pack_bounds=bounds),
                    expected_norm,
                )

        # End-to-end BodyAuditor guard evaluation using the real declaration form
        # `<...Ts{1:*}>(value: delta<tuple<...Ts>>)` (bare `...Ts` at use site).
        param_w = ccb.ParamSpec(
            name="w", type_str="U?", is_pack=False, is_named_pack=False, is_const=False, has_default=False
        )
        cand_atomic = ccb.CandidateSpec(
            op="zz_dtup_val",
            phase="const",
            rel_path="zz_probe.hgl",
            line=1,
            signature="impl const fn zz_dtup_val<U>(w: U?) -> i64 requires U == atomic<U>",
            generic_type_params=frozenset({"U"}),
            const_generic_params=(),
            config_params=(),
            value_params=(param_w,),
            return_type="i64",
            requires_expr=ccb.ReqCompare("==", "U", "atomic<U>"),
            is_native=False,
        )
        cand_non_atomic = ccb.CandidateSpec(
            op="zz_dtup_val",
            phase="const",
            rel_path="zz_probe.hgl",
            line=2,
            signature="impl const fn zz_dtup_val<U>(w: U?) -> CmpResult requires U != atomic<U>",
            generic_type_params=frozenset({"U"}),
            const_generic_params=(),
            config_params=(),
            value_params=(param_w,),
            return_type="CmpResult",
            requires_expr=ccb.ReqCompare("!=", "U", "atomic<U>"),
            is_native=False,
        )
        index = ccb.CoreIndex(
            files=[],
            exported_operators=set(),
            private_operators={"zz_dtup_val"},
            core_types=set(ccb.BUILTIN_SCALAR_TYPES) | {"CmpResult"},
            enum_types={"CmpResult"},
            native_types=set(),
            struct_types=set(),
            struct_bases={},
            struct_fields={},
            struct_generic_params={},
            plain_fns={},
            operator_params={"zz_dtup_val": (param_w,)},
            operator_returns={"zz_dtup_val": "any"},
            operator_generic_params={"zz_dtup_val": frozenset({"U"})},
            operator_generic_param_order={"zz_dtup_val": ("U",)},
            candidates={"zz_dtup_val": [cand_atomic, cand_non_atomic]},
            constant_types={},
            constant_values={},
        )

        for decl_src, expected_ret in (
            ("impl const fn convert<...Ts{1:*}>(value: delta<tuple<...Ts>>) -> str", "i64"),
            ("export const fn zz_dtup_caller<...Ts>(value: delta<tuple<...Ts>>) -> str", "any"),
            ("export const fn zz_dtup_zero<...Ts{0:*}>(value: delta<tuple<...Ts>>) -> str", "any"),
        ):
            with self.subTest(body_decl=decl_src):
                src_bytes, fn_node = make_fn_decl(decl_src)
                sf = ccb.SourceFileInfo(
                    rel_path="zz_probe.hgl",
                    abs_path=Path("zz_probe.hgl"),
                    source_bytes=src_bytes,
                    line_starts=(0,),
                    root=fn_node,
                )
                auditor = ccb.BodyAuditor(index, sf, fn_node, check_switch_eq=False)
                inferred = auditor._infer_operator_return(
                    "zz_dtup_val",
                    ("delta<tuple<...Ts>>?",),
                    {},
                    set(),
                    {},
                    expected_type=None,
                    has_temporal_arg=False,
                )
                self.assertEqual(inferred, expected_ret)

    def _candidate_auditor(self, cand: object) -> object:
        ccb = self.ccb
        index = ccb.CoreIndex(
            files=[],
            exported_operators=set(),
            private_operators={cand.op},
            core_types=set(ccb.BUILTIN_SCALAR_TYPES) | {"Shape", "Round", "Square"},
            enum_types=set(),
            native_types=set(),
            struct_types={"Shape", "Round", "Square"},
            struct_bases={"Round": "Shape", "Square": "Shape"},
            struct_fields={"Shape": {}, "Round": {}, "Square": {}},
            struct_generic_params={},
            plain_fns={},
            operator_params={cand.op: cand.value_params},
            operator_returns={cand.op: "i64"},
            operator_generic_params={cand.op: cand.generic_type_params},
            operator_generic_param_order={cand.op: tuple(sorted(cand.generic_type_params))},
            candidates={cand.op: [cand]},
            constant_types={},
            constant_values={},
        )
        dummy_src = b"fn zz_caller() -> i64 => 1"
        dummy_node = ccb.Node(kind="FnDecl", start=0, end=len(dummy_src), children=[])
        sf = ccb.SourceFileInfo(
            rel_path="zz_probe.hgl",
            abs_path=Path("zz_probe.hgl"),
            source_bytes=dummy_src,
            line_starts=(0,),
            root=dummy_node,
        )
        return ccb.BodyAuditor(index, sf, dummy_node, check_switch_eq=False)

    def _delta_candidate(self, *params: object, result: str = "i64") -> object:
        ccb = self.ccb
        return ccb.CandidateSpec(
            op="zz_td",
            phase="temporal",
            rel_path="zz_probe.hgl",
            line=1,
            signature="impl fn zz_td<T>",
            generic_type_params=frozenset({"T"}),
            const_generic_params=(),
            config_params=(),
            value_params=params,
            return_type=result,
            requires_expr=None,
            is_native=False,
        )

    def test_855_temporal_candidate_widens_T_into_invariant_delta_and_rechecks(self) -> None:
        ccb = self.ccb

        param_a = ccb.ParamSpec("a", "T", False, False, False, False)
        param_d = ccb.ParamSpec("d", "delta<tuple<T, str>>", False, False, False, False)
        cand_a_then_d = self._delta_candidate(param_a, param_d)
        aud = self._candidate_auditor(cand_a_then_d)

        # GEN-2b item 6: `T` widens from `Round` to `Shape`, first arg widens `Round -> Shape`,
        # and the delta `delta<tuple<Shape, str>>` matches exactly.
        self.assertEqual(
            aud._unify_candidate_params(
                cand_a_then_d, ("Round", "delta<tuple<Shape, str>>"), {}, allow_widening=True
            ),
            {"T": "Shape"},
        )
        self.assertTrue(
            aud._temporal_candidate_may_match(
                cand_a_then_d, ("Round", "delta<tuple<Shape, str>>"), {}, set(), {}, None
            )
        )
        # An i64 operand has decided T. GEN-2b.6 gives no numeric exception.
        self.assertIsNone(
            aud._unify_candidate_params(
                cand_a_then_d, ("i64", "delta<tuple<f64, str>>"), {}, allow_widening=True
            )
        )
        # Delta stays invariant: `Shape` + `delta<tuple<Round, str>>` cannot widen the delta.
        self.assertIsNone(
            aud._unify_candidate_params(
                cand_a_then_d, ("Shape", "delta<tuple<Round, str>>"), {}, allow_widening=True
            )
        )
        self.assertFalse(
            aud._temporal_candidate_may_match(
                cand_a_then_d, ("Shape", "delta<tuple<Round, str>>"), {}, set(), {}, None
            )
        )

        # Reversed parameter order: `d` first, `a` second.
        cand_d_then_a = dataclasses.replace(cand_a_then_d, value_params=(param_d, param_a))
        aud_rev = self._candidate_auditor(cand_d_then_a)
        self.assertEqual(
            aud_rev._unify_candidate_params(
                cand_d_then_a, ("delta<tuple<Shape, str>>", "Round"), {}, allow_widening=True
            ),
            {"T": "Shape"},
        )
        # Recheck catches widening `T` from `Round` to `Shape` when the earlier arg is invariant delta.
        self.assertIsNone(
            aud_rev._unify_candidate_params(
                cand_d_then_a, ("delta<tuple<Round, str>>", "Shape"), {}, allow_widening=True
            )
        )
        self.assertFalse(
            aud_rev._temporal_candidate_may_match(
                cand_d_then_a, ("delta<tuple<Round, str>>", "Shape"), {}, set(), {}, None
            )
        )

        # Two invariant delta args cannot widen one delta to the other.
        cand_two_deltas = dataclasses.replace(
            cand_a_then_d,
            value_params=(
                ccb.ParamSpec("d1", "delta<tuple<T, str>>", False, False, False, False),
                ccb.ParamSpec("d2", "delta<tuple<T, str>>", False, False, False, False),
            ),
        )
        aud_two = self._candidate_auditor(cand_two_deltas)
        self.assertIsNone(
            aud_two._unify_candidate_params(
                cand_two_deltas,
                ("delta<tuple<Round, str>>", "delta<tuple<Shape, str>>"),
                {},
                allow_widening=True,
            )
        )

        # Certainty pass (`allow_unknown_const=False`) on concrete `delta<list<i64, 2>>` vs `delta<list<i64, N>>`.
        cand_fixed = ccb.CandidateSpec(
            op="zz_fixed",
            phase="const",
            rel_path="zz_probe.hgl",
            line=1,
            signature="impl const fn zz_fixed<U>(x: delta<list<i64, 2>>, y: U) -> i64",
            generic_type_params=frozenset({"U"}),
            const_generic_params=(),
            config_params=(),
            value_params=(
                ccb.ParamSpec("x", "delta<list<i64, 2>>", False, False, False, False),
                ccb.ParamSpec("y", "U", False, False, False, False),
            ),
            return_type="i64",
            requires_expr=None,
            is_native=False,
        )
        aud_fixed = self._candidate_auditor(cand_fixed)
        self.assertEqual(
            aud_fixed._unify_candidate_params(
                cand_fixed,
                ("delta<list<i64, N>>", "i64"),
                {},
                allow_widening=True,
                allow_unknown_const=True,
            ),
            {"U": "i64"},
        )
        self.assertIsNone(
            aud_fixed._unify_candidate_params(
                cand_fixed,
                ("delta<list<i64, N>>", "i64"),
                {},
                allow_widening=True,
                allow_unknown_const=False,
            )
        )

    def test_869_decided_parameter_in_invariant_delta(self) -> None:
        ccb = self.ccb
        a = ccb.ParamSpec("a", "T", False, False, False, False)
        d = dataclasses.replace(a, name="d", type_str="delta<list<T>>")
        cand = self._delta_candidate(a, d)
        aud = self._candidate_auditor(cand)
        # GEN-2b.2/3/6. Neither a conversion of the first operand nor a
        # conversion of a delta element can change its decided type.
        for first, inner in (
            ("i64", "i64?"),
            ("i64?", "i64"),
            ("i64", "any"),
            ("i64", "f64"),
            ("list<i64, 2>", "list<i64>"),
            ("list<Round>", "list<Shape>"),
            ("Round", "Shape?"),
        ):
            delta = f"delta<list<{inner}>>"
            with self.subTest(first=first, inner=inner):
                subst = {"T": first}
                self.assertFalse(ccb.unify_type_pattern(
                    d.type_str, delta, cand.generic_type_params, subst,
                    allow_widening=True, struct_bases=aud.index.struct_bases,
                ))
                self.assertEqual(subst, {"T": first})
                for args, named in (
                    ((first, delta), {}),
                    ((first,), {"d": delta}),
                    ((), {"d": delta, "a": first}),
                ):
                    self.assertIsNone(aud._unify_candidate_params(
                        cand, args, named, allow_widening=True
                    ), msg=(args, named))
        for first, inner in (
            ("i64?", "i64?"),
            ("Round", "Shape"),
            ("atomic<Round>", "atomic<Shape>"),
        ):
            self.assertEqual(aud._unify_candidate_params(
                cand, (first, f"delta<list<{inner}>>"), {}, allow_widening=True
            ), {"T": inner})
        # An undecided const equality need not change the earlier binding.
        for uncertain in (True, False):
            subst = {"T": "list<i64, N>"}
            self.assertEqual(ccb.unify_type_pattern(
                d.type_str, "delta<list<list<i64, 2>>>", cand.generic_type_params, subst,
                allow_widening=True, allow_unknown_const=uncertain,
            ), uncertain)
            self.assertEqual(subst, {"T": "list<i64, N>"})

    def test_869_constructor_rechecks_invariant_fields(self) -> None:
        aud = self._candidate_auditor(self._delta_candidate())
        aud.index.struct_generic_params["Pair"] = ("T",)
        aud.index.struct_fields["Pair"] = {"d": "delta<list<T>>", "x": "T"}
        infer = aud._infer_struct_constructor
        self.assertIsNone(infer("Pair", ["delta<list<Round>>", "Shape"], {}))
        self.assertIsNone(infer("Pair", [], {"x": "Shape", "d": "delta<list<Round>>"}))
        self.assertEqual(infer("Pair", ["delta<list<Shape>>"], {"x": "Round"}), "Pair<Shape>")
        aud.index.struct_fields["Pair"] = {"x": "T", "d": "delta<list<T>>"}
        self.assertEqual(infer("Pair", ["Round", "delta<list<Shape>>"], {}), "Pair<Shape>")
        self.assertIsNone(infer("Pair", ["i64", "delta<list<i64?>>"], {}))

    def test_869_generic_delta_widening_and_competitors(self) -> None:
        ccb = self.ccb
        for pattern, given, binding in (
            ("delta<tuple<T, str>>", "tuple<i64?, str?>", "i64"),
            ("delta<tuple<T, str>?>", "tuple<delta<list<i64>>?, str?>", "list<i64>"),
            ("delta<T?>", "i64", "i64"),
            ("delta<T?>", "list<i64>", "atomic<list<i64>>"),
        ):
            with self.subTest(pattern=pattern, given=given):
                param = ccb.ParamSpec("d", pattern, False, False, False, False)
                cand = self._delta_candidate(param)
                aud = self._candidate_auditor(cand)
                subst = {}
                self.assertTrue(ccb.unify_type_pattern(
                    pattern, given, cand.generic_type_params, subst, allow_widening=True
                ))
                self.assertEqual(subst, {"T": binding})
                self.assertFalse(ccb.unify_type_pattern(pattern, given, cand.generic_type_params, {}))
                self.assertTrue(aud._temporal_candidate_may_match(cand, (given,), {}, set(), {}, None))
                aud.index.operator_returns.clear()
                self.assertEqual(aud._infer_operator_return(
                    cand.op, (given,), {}, set(), {}, None, False
                ), "i64")
                # GEN-5. A value candidate cannot determine the result alone
                # while a temporal competitor with a different result remains.
                aud.index.candidates[cand.op].append(dataclasses.replace(
                    cand, phase="const", generic_type_params=frozenset(),
                    value_params=(dataclasses.replace(param, type_str=given),), return_type="str",
                ))
                self.assertIsNone(aud._infer_operator_return(
                    cand.op, (given,), {}, set(), {}, None, False
                ))
        for pattern, given in (
            ("delta<tuple<T, str>>", "tuple<i64?>"),
            ("delta<tuple<T, str>>", "tuple<i64?, bool?>"),
            ("delta<list<T>?>", "list<i64>"),
            ("delta<list<T>>", "list<i64>"),
            ("delta<tuple<T, str>>", "delta<tuple<i64, bool>>"),
        ):
            with self.subTest(pattern=pattern, given=given):
                subst = {}
                self.assertFalse(ccb.unify_type_pattern(
                    pattern, given, frozenset({"T"}), subst, allow_widening=True
                ))
                self.assertEqual(subst, {})

    def test_869_normalized_delta_respects_existing_binding(self) -> None:
        ccb = self.ccb
        d = ccb.ParamSpec("d", "delta<T?>", False, False, False, False)
        x = dataclasses.replace(d, name="x", type_str="f64")
        cand = self._delta_candidate(d, x)
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns.clear()
        # A delta conversion does not give an unrelated i64 operand the
        # contextual typing of an integer literal.
        self.assertIsNone(aud._infer_operator_return(
            cand.op, ("str", "i64"), {}, set(), {}, None, False
        ))
        self.assertEqual(aud._infer_operator_return(
            cand.op, ("str", "f64"), {}, set(), {}, None, False
        ), "i64")
        for binding, given, matches in (
            ("i64", "i64", True),
            ("i64", "str", False),
            ("list<i64>", "list<i64>", False),
            ("atomic<list<i64>>", "list<i64>", True),
            ("tuple<i64, str>", "tuple<i64?, str?>", True),
        ):
            with self.subTest(binding=binding, given=given):
                subst = {"T": binding}
                self.assertEqual(ccb.unify_type_pattern(
                    "delta<T?>", given, frozenset({"T"}), subst, allow_widening=True
                ), matches)
                self.assertEqual(subst, {"T": binding})

    def _call_argument(self, aud, expr):
        node = self.ccb.Node
        args = node("ArgList", 0, expr.end, [node("Arg", 0, expr.end, [expr])])
        pos, _, _, _ = aud._visit_arg_list(args)
        return pos[0]

    def _written_pair(self, ty, *, temporal=False):
        node = self.ccb.Node
        aud = self._candidate_auditor(self._delta_candidate())
        aud.src = b"(a, b)"
        aud.env["a"], aud.env["b"] = self.ccb.unwrap_generic(ty, "tuple")
        if temporal:
            aud.temporal_vars.add("a")
        return self._call_argument(aud, node("TupleExpr", 0, 6, [
            node("NameExpr", 1, 2), node("NameExpr", 4, 5)
        ]))

    def test_869_normalized_delta_widens_atomic_struct_in_either_order(self) -> None:
        ccb = self.ccb
        for patterns, args in (
            (("delta<tuple<T, T>>",), ("tuple<Round?, Shape?>",)),
            (("delta<tuple<T, T>>",), ("tuple<Shape?, Round?>",)),
            (("delta<T?>", "delta<T?>"), ("Round", "Shape")),
            (("delta<T?>", "delta<T?>"), ("Shape", "Round")),
            (("T", "delta<T?>"), ("atomic<Round>", "Shape")),
            (("delta<T?>", "T"), ("Shape", "atomic<Round>")),
            (("T", "delta<T?>"), ("atomic<Shape>", "Round")),
            (("delta<T?>", "T"), ("Round", "atomic<Shape>")),
        ):
            with self.subTest(patterns=patterns, args=args):
                fields = dict(zip(("first", "second"), patterns))
                cand = self._delta_candidate(*(
                    ccb.ParamSpec(name, ty, False, False, False, False)
                    for name, ty in fields.items()
                ), result="T")
                aud = self._candidate_auditor(cand)
                aud.index.struct_generic_params["Pair"] = ("T",)
                aud.index.struct_fields["Pair"] = fields
                aud.index.operator_returns.clear()
                if len(args) == 1:
                    # A held mixed tuple cannot change its element types.
                    self.assertIsNone(aud._infer_struct_constructor("Pair", list(args), {}))
                    self.assertIsNone(aud._infer_operator_return(
                        cand.op, args, {}, set(), {}, None, False
                    ))
                    args = (self._written_pair(args[0]),)
                self.assertEqual(
                    aud._unify_candidate_params(cand, args, {}, allow_widening=True),
                    {"T": "atomic<Shape>"},
                )
                self.assertEqual(
                    aud._infer_struct_constructor("Pair", list(args), {}), "Pair<atomic<Shape>>"
                )
                self.assertTrue(aud._temporal_candidate_may_match(
                    cand, args, {}, set(), {}, "atomic<Shape>"
                ))
                self.assertEqual(
                    aud._infer_operator_return(cand.op, args, {}, set(), {}, None, False),
                    "atomic<Shape>",
                )

    def test_869_normalized_delta_widening_rechecks_invariant_operands(self) -> None:
        ccb = self.ccb
        first = ccb.ParamSpec("a", "delta<list<T>>", False, False, False, False)
        second = dataclasses.replace(first, name="d", type_str="delta<T?>")
        cand = self._delta_candidate(first, second)
        aud = self._candidate_auditor(cand)
        aud.index.struct_generic_params["Pair"] = ("T",)
        aud.index.struct_fields["Pair"] = {"a": first.type_str, "d": second.type_str}
        args = ("delta<list<atomic<Round>>>", "Shape")
        self.assertIsNone(aud._unify_candidate_params(cand, args, {}, allow_widening=True))
        self.assertIsNone(aud._infer_struct_constructor("Pair", list(args), {}))
        subst = {}
        self.assertFalse(ccb.unify_type_pattern(
            "tuple<delta<list<T>>, delta<T?>>", f"tuple<{', '.join(args)}>",
            cand.generic_type_params, subst, allow_widening=True,
            struct_types=aud.index.struct_types, struct_bases=aud.index.struct_bases,
        ))
        self.assertEqual(subst, {})
        for prev, given in (("i64", "f64"), ("Round", "Shape"), ("atomic<Round>", "Square")):
            with self.subTest(prev=prev, given=given):
                subst = {"T": prev}
                self.assertFalse(ccb.unify_type_pattern(
                    second.type_str, given, cand.generic_type_params, subst,
                    allow_widening=True, struct_types=aud.index.struct_types,
                    struct_bases=aud.index.struct_bases,
                ))
                self.assertEqual(subst, {"T": prev})

    def test_869_updated_tuple_uses_deciding_result_or_operand(self) -> None:
        ccb = self.ccb
        source = "tuple<i64, str>"
        updated = "tuple<i64?, str?>"
        x = ccb.ParamSpec("x", "T", False, False, False, False)
        for pattern in ("delta<T>", "delta<T?>", "delta<T>?", "delta<T?>?"):
            d = dataclasses.replace(x, name="d", type_str=pattern)
            for params, args in (
                ((d, x), (updated, source)),
                ((x, d), (source, updated)),
                ((d,), (updated,)),
            ):
                with self.subTest(pattern=pattern, args=args):
                    cand = self._delta_candidate(*params, result="T")
                    aud = self._candidate_auditor(cand)
                    aud.index.operator_returns.clear()
                    self.assertTrue(aud._operator_call_is_temporal(
                        cand.op, args, {}, set(), {}, source, False
                    ))
                    self.assertEqual(
                        aud._infer_operator_return(cand.op, args, {}, set(), {}, source, False),
                        source,
                    )
                    # With no result context, the other argument can decide
                    # T. Only the standalone tuple needs an atomic source.
                    inferred = source if len(params) == 2 else f"atomic<{updated}>"
                    self.assertEqual(
                        aud._unify_candidate_params(cand, args, {}, allow_widening=True),
                        {"T": inferred},
                    )
                    self.assertEqual(
                        aud._infer_operator_return(cand.op, args, {}, set(), {}, None, False),
                        inferred,
                    )
                    aud.index.struct_generic_params["Pair"] = ("T",)
                    aud.index.struct_fields["Pair"] = {p.name: p.type_str for p in params}
                    self.assertEqual(
                        aud._infer_struct_constructor("Pair", list(args), {}), f"Pair<{inferred}>"
                    )
                    self.assertFalse(aud._temporal_candidate_may_match(
                        cand, args, {}, set(), {}, "tuple<bool, str>"
                    ))

            # A deciding result cannot be widened by a later argument.
            cand = self._delta_candidate(d, x, result="T")
            aud = self._candidate_auditor(cand)
            self.assertIsNone(aud._unify_candidate_params(
                cand, ("Round", "atomic<Shape>"), {}, allow_widening=True,
                expected_type="atomic<Round>",
            ))

    def _assert_delta_result(self, aud, cand, args, requested, source, incompatible) -> None:
        self.assertTrue(aud._operator_call_is_temporal(
            cand.op, args, {}, set(), {}, requested, False
        ))
        self.assertEqual(
            aud._infer_operator_return(cand.op, args, {}, set(), {}, requested, False),
            source,
        )
        self.assertFalse(aud._temporal_candidate_may_match(
            cand, args, {}, set(), {}, incompatible
        ))
        self.assertIsNone(aud._infer_operator_return(
            cand.op, args, {}, set(), {}, incompatible, False
        ))

    def test_869_nullable_result_leaves_delta_source_to_operands(self) -> None:
        ccb = self.ccb
        d = ccb.ParamSpec("d", "delta<T>", False, False, False, False)
        numeric = ccb.ReqIn("T", ("i64", "f64"))
        for pattern, value, change, source, guard in (
            ("delta<list<T>>", "delta<list<i64>>", "i64", "i64", None),
            ("T", "i64", "i64", "i64", numeric),
            ("T", "tuple<i64, str>", "tuple<i64?, str?>", "tuple<i64, str>", None),
        ):
            x = dataclasses.replace(d, name="x", type_str=pattern)
            for params, args in (((d, x), (change, value)), ((x, d), (value, change))):
                with self.subTest(pattern=pattern, args=args):
                    cand = dataclasses.replace(
                        self._delta_candidate(*params, result="T"), requires_expr=guard
                    )
                    aud = self._candidate_auditor(cand)
                    aud.index.operator_returns.clear()
                    requested = f"{source}?"
                    self._assert_delta_result(aud, cand, args, requested, source, "bool?")

    def test_869_guaranteed_delta_source_uses_result_payload(self) -> None:
        ccb = self.ccb
        x = ccb.ParamSpec("x", "T", False, False, False, False)
        d = dataclasses.replace(x, name="d", type_str="delta<T>")
        for source, arg, change in (
            ("i64", "i64", "i64"),
            ("tuple<i64, str>", "tuple<i64, str>", "tuple<i64?, str?>"),
            ("i64?", "i64", "i64"),
            ("tuple<i64, str>?", "tuple<i64, str>", "tuple<i64?, str?>"),
            ("list<i64>?", "list<i64>", "delta<list<i64>>"),
        ):
            incompatible = "result<bool?, error>" if source.endswith("?") else "result<bool, error>"
            requested = f"result<{source}, error>"
            for params, args in (
                ((d, x), (change, arg)), ((x, d), (arg, change)), ((d,), (change,)),
            ):
                with self.subTest(first=params[0].name, args=args, source=source):
                    cand = self._delta_candidate(*params, result="T")
                    aud = self._candidate_auditor(cand)
                    aud.index.operator_returns[cand.op] = "T"
                    self._assert_delta_result(aud, cand, args, requested, source, incompatible)
                    aud.index.operator_returns[cand.op] = "result<T, error>"
                    self._assert_delta_result(aud, cand, args, requested, source, incompatible)
                    # A candidate that itself returns a result keeps the wrapper.
                    aud.index.candidates[cand.op] = [dataclasses.replace(
                        cand, return_type="result<T, error>"
                    )]
                    self.assertEqual(
                        aud._infer_operator_return(cand.op, args, {}, set(), {}, requested, False),
                        requested,
                    )

        # Even with no T in the operands, a complete result decides T.
        cand = self._delta_candidate(dataclasses.replace(x, type_str="str"), result="T")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns[cand.op] = "result<T, error>"
        self.assertEqual(aud._infer_operator_return(
            cand.op, ("str",), {}, set(), {}, "result<i64?, error>", False
        ), "i64?")

    def test_869_connection_to_success_depends_on_phase(self) -> None:
        d = self.ccb.ParamSpec("d", "delta<T>", False, False, False, False)
        cand = self._delta_candidate(d, result="T?")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns[cand.op] = "T?"
        success = "result<i64?, error>"
        incompatible = "result<i64, error>"
        self._assert_delta_result(aud, cand, ("i64",), success, "i64?", incompatible)
        # The same candidate as an ordinary value needs the operator's
        # guarantee. With a connection argument it is lifted (GEN-5c.3–4).
        aud.index.candidates[cand.op] = [dataclasses.replace(cand, phase="const")]
        for declared, lifted, expected in (
            ("T?", False, None), ("result<T?, error>", False, "i64?"), ("T?", True, "i64?"),
        ):
            aud.index.operator_returns[cand.op] = declared
            with self.subTest(declared=declared, lifted=lifted):
                self.assertEqual(aud._infer_operator_return(
                    cand.op, ("i64",), {}, set(), {}, success, lifted
                ), expected)
                self.assertIsNone(aud._infer_operator_return(
                    cand.op, ("i64",), {}, set(), {}, incompatible, lifted
                ))

        # GEN-5c's half(count) example has a concrete nullable declaration.
        half = dataclasses.replace(
            cand, phase="const", op="half", return_type="i64?", generic_type_params=frozenset(),
            value_params=(dataclasses.replace(d, type_str="i64"),),
        )
        aud = self._candidate_auditor(half)
        aud.index.operator_returns[half.op] = "i64?"
        for request, valid in ((success, True), (incompatible, False)):
            with self.subTest(half=request):
                self.assertEqual(aud._concrete_candidate_may_match(
                    half, ("i64",), {}, set(), {}, request, allow_widening=False, lifted=True
                ), valid)
                self.assertEqual(aud._infer_operator_return(
                    half.op, ("i64",), {}, set(), {}, request, True
                ), "i64?" if valid else None)

    def test_869_explicit_delta_source_can_itself_be_a_delta(self) -> None:
        ccb = self.ccb
        delta = "delta<list<i64>>"
        d = ccb.ParamSpec("d", "delta<T>", False, False, False, False)
        x = dataclasses.replace(d, name="x", type_str="T")
        for params in ((d,), (d, x), (x, d)):
            cand = self._delta_candidate(*params, result="T")
            aud = self._candidate_auditor(cand)
            aud.index.operator_returns[cand.op] = "result<T, error>"
            args = (delta,) * len(params)
            with self.subTest(params=tuple(p.name for p in params)):
                self._assert_delta_result(
                    aud, cand, args, delta, delta, "result<list<str>?, error>"
                )
                # Without a deciding place, only a bare T decides the delta itself.
                expected = delta if len(params) == 2 else "list<i64>"
                self.assertEqual(aud._infer_operator_return(
                    cand.op, args, {}, set(), {}, None, False
                ), expected)
                aud.index.struct_generic_params["Pair"] = ("T",)
                aud.index.struct_fields["Pair"] = {p.name: p.type_str for p in params}
                self.assertEqual(
                    aud._infer_struct_constructor("Pair", list(args), {}), f"Pair<{expected}>"
                )
        cand = self._delta_candidate(d, result="T")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns[cand.op] = "result<T, error>"
        self._assert_delta_result(
            aud, cand, (delta,), "list<i64>?", "list<i64>", "result<list<str>?, error>"
        )

    def test_869_fallible_delta_return_in_nullable_place(self) -> None:
        d = self.ccb.ParamSpec("d", "delta<T>", False, False, False, False)
        for pattern, payload, incompatible in (
            ("T", "i64", "bool?"),
            ("list<T>", "list<i64>", "list<str>?"),
        ):
            cand = self._delta_candidate(d, result=f"result<{pattern}, error>")
            aud = self._candidate_auditor(cand)
            aud.index.operator_returns[cand.op] = cand.return_type
            result = f"result<{payload}, error>"
            for requested in (f"{payload}?", result):
                with self.subTest(requested=requested):
                    self._assert_delta_result(aud, cand, ("i64",), requested, result, incompatible)
            with self.subTest(temporal=payload):
                self.assertFalse(aud._temporal_candidate_may_match(
                    cand, ("i64",), {}, set(), {}, payload
                ))
                self.assertIsNone(aud._infer_operator_return(
                    cand.op, ("i64",), {}, set(), {}, payload, False
                ))
            aud.index.candidates[cand.op] = [dataclasses.replace(cand, phase="const")]
            for lifted in (True, False):
                with self.subTest(payload=payload, lifted=lifted):
                    self.assertEqual(aud._infer_operator_return(
                        cand.op, ("i64",), {}, set(), {}, payload, lifted
                    ), None if lifted else result)
                    self.assertEqual(aud._infer_operator_return(
                        cand.op, ("i64",), {}, set(), {}, f"{payload}?", lifted
                    ), result)

    def _assert_pair_delta_source(self, aud, cand, args, source, valid) -> None:
        with self.subTest(args=args):
            self._assert_delta_paths(aud, cand, args, None, source if valid else None)
            self.assertEqual(aud._infer_struct_constructor(
                "Pair", list(args), {}
            ), f"Pair<{source}>" if valid else None)

    def test_869_explicit_delta_disambiguates_updated_tuple(self) -> None:
        d = self.ccb.ParamSpec("a", "delta<T>", False, False, False, False)
        cand = self._delta_candidate(d, dataclasses.replace(d, name="b"), result="T")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns.clear()
        aud.index.struct_generic_params["Pair"] = ("T",)
        aud.index.struct_fields["Pair"] = {"a": "delta<T>", "b": "delta<T>"}
        source = "tuple<i64, str>"
        explicit = f"delta<{source}>"
        for change, valid in (("tuple<i64?, str?>", True), ("tuple<i64?, bool?>", False)):
            for args in ((change, explicit), (explicit, change)):
                self._assert_pair_delta_source(aud, cand, args, source, valid)

    def test_869_explicit_child_decides_written_update(self) -> None:
        d = self.ccb.ParamSpec("d", "delta<tuple<T, T>>", False, False, False, False)
        cand = self._delta_candidate(d, result="T")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns.clear()
        aud.index.struct_generic_params["Pair"] = ("T",)
        aud.index.struct_fields["Pair"] = {"d": d.type_str}
        source = "tuple<i64, str>"
        explicit = f"delta<{source}>"
        for change, valid in (("tuple<i64?, str?>", True), ("tuple<i64?, bool?>", False)):
            for first, second in ((change, explicit), (explicit, change)):
                pair = f"tuple<{first}, {second}>"
                self._assert_pair_delta_source(aud, cand, (pair,), source, False)
                self._assert_pair_delta_source(aud, cand, (self._written_pair(pair),), source, valid)

    def test_869_constructor_takes_delta_source_from_place(self) -> None:
        ccb = self.ccb
        aud = self._candidate_auditor(self._delta_candidate())
        aud.index.struct_types.add("Box")
        aud.index.struct_generic_params["Box"] = ("T",)
        aud.index.struct_fields["Box"] = {"d": "delta<T>"}
        aud.src = b"Box(d: u)"
        aud.env["u"] = "tuple<i64?, str?>"
        arg = ccb.Node("Arg", 4, 8, [
            ccb.Node("Ident", 4, 5), ccb.Node("Colon", 5, 6), ccb.Node("NameExpr", 7, 8)
        ])
        call = ccb.Node("CallExpr", 0, 9, [
            ccb.Node("NameExpr", 0, 3), ccb.Node("ArgList", 3, 9, [arg])
        ])
        box = "Box<tuple<i64, str>>"
        for place, inferred in (
            (box, box), (f"{box}?", box), ("Box<tuple<i64, bool>>", None),
            (None, "Box<atomic<tuple<i64?, str?>>>"),
        ):
            with self.subTest(place=place):
                self.assertEqual(aud.visit_expr(call, expected_type=place).ty, inferred)

        aud.index.struct_fields["Box"] = {"d": "T"}
        for given, place, valid in (
            ("i64", "Box<f64>", False), ("Round", "Box<Shape>", True),
            ("Shape", "Box<Round>", False), ("list<Round>", "Box<list<Shape>>", False),
        ):
            with self.subTest(given=given, place=place):
                aud.env["u"] = given
                self.assertEqual(aud.visit_expr(call, expected_type=place).ty, place if valid else None)

    def test_869_fixed_tuple_source_preserves_argument_context(self) -> None:
        ccb = self.ccb
        x = ccb.ParamSpec("x", "T", False, False, False, False)
        d = dataclasses.replace(x, name="d", type_str="delta<T>")
        source = "tuple<f64, str>"
        box = f"Box<{source}>"
        for params in ((x, d), (d, x)):
            cand = self._delta_candidate(*params, result="T")
            aud = self._candidate_auditor(cand)
            aud.index.operator_returns.clear()
            aud.index.struct_generic_params["Box"] = ("T",)
            aud.index.struct_fields["Box"] = {p.name: p.type_str for p in params}
            aud.src = b"(1, s)"
            aud.env["s"] = "str"
            literal_pair = self._call_argument(aud, ccb.Node("TupleExpr", 0, 6, [
                ccb.Node("Literal", 1, 2, [ccb.Node("Int", 1, 2)]),
                ccb.Node("NameExpr", 4, 5),
            ]))
            for value, valid in (
                (source, True), ("tuple<i64, str>", False),
                (self._written_pair("tuple<i64, str>"), False), (literal_pair, True),
            ):
                given = {"x": value, "d": f"delta<{source}>"}
                args = tuple(given[p.name] for p in params)
                with self.subTest(
                    first=params[0].name, value=value, form=type(value).__name__, valid=valid
                ):
                    self.assertEqual(aud._infer_struct_constructor(
                        "Box", list(args), {}, box
                    ), box if valid else None)
                    self.assertEqual(aud._temporal_candidate_may_match(
                        cand, args, {}, set(), {}, source
                    ), valid)
                    self.assertEqual(aud._infer_operator_return(
                        cand.op, args, {}, set(), {}, source, False
                    ), source if valid else None)

                with self.subTest(atomic=value, form=type(value).__name__, valid=valid):
                    atomic = self._delta_candidate(d, result="T")
                    atomic_aud = self._candidate_auditor(atomic)
                    atomic_aud.index.operator_returns.clear()
                    requested = f"atomic<{source}>"
                    self.assertEqual(atomic_aud._temporal_candidate_may_match(
                        atomic, (value,), {}, set(), {}, requested
                    ), valid)
                    self.assertEqual(atomic_aud._infer_operator_return(
                        atomic.op, (value,), {}, set(), {}, requested, False
                    ), requested if valid else None)

    def test_869_optional_list_decides_delta_source(self) -> None:
        xs = self.ccb.ParamSpec("xs", "list<T>?", False, False, False, False)
        d = dataclasses.replace(xs, name="d", type_str="delta<T>")
        source = "tuple<i64, str>"
        for params in ((xs, d), (d, xs)):
            cand = self._delta_candidate(*params, result="T")
            aud = self._candidate_auditor(cand)
            aud.index.operator_returns.clear()
            aud.index.struct_generic_params["Pair"] = ("T",)
            aud.index.struct_fields["Pair"] = {p.name: p.type_str for p in params}
            for values in (f"list<{source}>", f"list<{source}, 2>", f"list<{source}>?"):
                for change, valid in (("tuple<i64?, str?>", True), ("tuple<i64?, bool?>", False)):
                    args = (values, change) if params[0] is xs else (change, values)
                    self._assert_pair_delta_source(aud, cand, args, source, valid)

    def test_869_written_update_preserves_held_list_elements(self) -> None:
        for reverse in (False, True):
            def pair(first, second):
                members = (second, first) if reverse else (first, second)
                return f"tuple<{', '.join(members)}>"

            source = pair("atomic<list<Shape>>", "str")
            d = self.ccb.ParamSpec("d", f"delta<{source}>", False, False, False, False)
            cand = dataclasses.replace(self._delta_candidate(d), generic_type_params=frozenset())
            aud = self._candidate_auditor(cand)
            aud.index.operator_returns.clear()
            for elem, valid in (("Round", False), ("Shape", True)):
                args = (self._written_pair(pair(f"list<{elem}>", "str")),)
                with self.subTest(source=source, elem=elem):
                    self.assertEqual(aud._operator_call_is_temporal(
                        cand.op, args, {}, set(), {}, None, False
                    ), valid)
                    self.assertEqual(aud._infer_operator_return(
                        cand.op, args, {}, set(), {}, None, False
                    ), "i64" if valid else None)

    def _assert_delta_paths(self, aud, cand, args, requested, inferred, *, temporal=False) -> None:
        with self.subTest(path="temporal"):
            self.assertEqual(aud._temporal_candidate_may_match(
                cand, args, {}, set(), {}, requested
            ), inferred is not None)
        with self.subTest(path="return"):
            self.assertEqual(aud._infer_operator_return(
                cand.op, args, {}, set(), {}, requested, temporal
            ), inferred)

    def test_869_connection_keeps_exact_result_and_success(self) -> None:
        result = "result<i64, error>"
        for pattern in ("T", "delta<T>"):
            param = self.ccb.ParamSpec("x", pattern, False, False, False, False)
            cand = self._delta_candidate(param, result="T")
            aud = self._candidate_auditor(cand)
            aud.index.operator_returns[cand.op] = "T"
            for given, request, inferred in (
                (result, result, result), ("i64", result, "i64"),
                ("result<str, error>", result, None), (result, "result<f64, error>", None),
            ):
                with self.subTest(pattern=pattern, given=given, request=request):
                    aud.index.candidates[cand.op] = [cand]
                    self._assert_delta_paths(aud, cand, (given,), request, inferred, temporal=True)
                    aud.index.candidates[cand.op] = [dataclasses.replace(cand, phase="const")]
                    self.assertEqual(aud._infer_operator_return(
                        cand.op, (given,), {}, set(), {}, request, True
                    ), inferred)

    def test_869_nullable_connection_cannot_supply_exact_result_delta(self) -> None:
        result = "result<i64, error>"
        d = self.ccb.ParamSpec("d", "delta<T>", False, False, False, False)
        cand = self._delta_candidate(d, result="T")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns[cand.op] = "T"
        aud.src = b"d"
        for given, connection, valid in (
            (result, True, True), (result + "?", True, False), (result + "?", False, True),
        ):
            aud.env["d"] = given
            aud.temporal_vars = {"d"} if connection else set()
            args = (self._call_argument(aud, self.ccb.Node("NameExpr", 0, 1)),)
            with self.subTest(given=given, connection=connection):
                expected = result if valid else None
                aud.index.candidates[cand.op] = [cand]
                self._assert_delta_paths(aud, cand, args, result, expected, temporal=connection)
                with self.subTest(path="certainty"):
                    self.assertEqual(aud._candidate_operands_certain(
                        cand, args, {}, {}, expected_result=result
                    ), valid)
                if connection:
                    lifted = dataclasses.replace(cand, phase="const")
                    aud.index.candidates[cand.op] = [lifted]
                    with self.subTest(path="lifted return"):
                        self.assertEqual(aud._infer_operator_return(
                            cand.op, args, {}, set(), {}, result, True
                        ), expected)
                    with self.subTest(path="lifted certainty"):
                        self.assertEqual(aud._candidate_operands_certain(
                            lifted, args, {}, {}, expected_result=result, lifted=True
                        ), valid)

    def test_869_optional_delta_keeps_nullable_connection(self) -> None:
        result = "result<i64, error>"
        for pattern, given, request in (
            ("delta<T>", result, result),
            ("tuple<delta<T>?, str>", "tuple<i64?, str>", "i64"),
        ):
            for suffix in ("", "?"):
                d = self.ccb.ParamSpec("d", pattern + suffix, False, False, False, False)
                cand = self._delta_candidate(d, result="T")
                aud = self._candidate_auditor(cand)
                aud.index.operator_returns[cand.op] = "T"
                aud.src = b"d"
                aud.env["d"] = given + "?"
                aud.temporal_vars.add("d")
                value = self._call_argument(aud, self.ccb.Node("NameExpr", 0, 1))
                with self.subTest(pattern=d.type_str):
                    self._assert_delta_paths(
                        aud, cand, (value,), request, request if suffix else None, temporal=True
                    )

    def test_869_list_can_decide_ancestor_without_changing_its_elements(self) -> None:
        x = self.ccb.ParamSpec("x", "T", False, False, False, False)
        xs = dataclasses.replace(x, name="xs", type_str="list<T>?")
        d = dataclasses.replace(x, name="d", type_str="delta<T>")
        for params in ((x, xs, d), (xs, x, d), (d, xs, x)):
            cand = self._delta_candidate(*params, result="T")
            aud = self._candidate_auditor(cand)
            aud.index.operator_returns[cand.op] = "T"
            aud.index.struct_generic_params["Box"] = ("T",)
            aud.index.struct_fields["Box"] = {p.name: p.type_str for p in params}
            for value, elem, valid in (
                ("Round", "Shape", True), ("Round", "Round", False), ("Shape", "Round", False),
            ):
                given = {"x": value, "xs": f"list<{elem}>", "d": "delta<Shape>"}
                args = tuple(given[p.name] for p in params)
                with self.subTest(args=args):
                    infer = aud._infer_struct_constructor
                    self.assertEqual(infer("Box", list(args), {}), "Box<Shape>" if valid else None)
                    self.assertIsNone(infer("Box", list(args), {}, "Box<Round>"))
                    self._assert_delta_paths(aud, cand, args, None, "Shape" if valid else None)

    def test_869_optional_list_with_explicit_list_delta(self) -> None:
        xs = self.ccb.ParamSpec("xs", "list<T>?", False, False, False, False)
        d = dataclasses.replace(xs, name="d", type_str="delta<list<T>>")
        cand = self._delta_candidate(xs, d, result="T")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns[cand.op] = "T"
        for elem, valid in (("Shape", True), ("Round", False)):
            with self.subTest(elem=elem):
                args = (f"list<{elem}>", "delta<list<Shape>>")
                self._assert_delta_paths(aud, cand, args, None, "Shape" if valid else None)

    def test_869_independent_list_keeps_outer_conversions(self) -> None:
        d = self.ccb.ParamSpec("d", "delta<T>", False, False, False, False)
        for pattern, given, valid in (
            ("list<i64>?", "list<i64>", True),
            ("list<i64>?", "list<i64, 2>", True),
            ("list<i64>?", "list<i64, 2>?", True),
            ("list<i64>?", "list<str>", False),
            ("list<f64>?", "list<i64>", False),
            ("list<Shape>?", "list<Round>", False),
            ("list<i64>", "list<i64>?", False),
        ):
            xs = dataclasses.replace(d, name="xs", type_str=pattern)
            for params in ((xs, d), (d, xs)):
                cand = self._delta_candidate(*params, result="T")
                aud = self._candidate_auditor(cand)
                aud.index.operator_returns[cand.op] = "T"
                aud.src = b"xs 1"
                aud.env["xs"] = given
                aud.temporal_vars.add("xs")
                node = self.ccb.Node
                values = {
                    "xs": self._call_argument(aud, node("NameExpr", 0, 2)),
                    "d": self._call_argument(aud, node("Literal", 3, 4, [node("Int", 3, 4)])),
                }
                args = tuple(values[p.name] for p in params)
                with self.subTest(pattern=pattern, given=given, first=params[0].name):
                    self._assert_delta_paths(
                        aud, cand, args, None, "i64" if valid else None, temporal=True
                    )

    def test_869_atomic_generic_struct_requires_same_application(self) -> None:
        for pair in (False, True):
            shape = "atomic<Wrap<Shape>>"
            source = f"tuple<{shape}, str>" if pair else "T"
            d = self.ccb.ParamSpec("d", f"delta<{source}>", False, False, False, False)
            cand = self._delta_candidate(d, result="i64" if pair else "T")
            if pair:
                cand = dataclasses.replace(cand, generic_type_params=frozenset())
            aud = self._candidate_auditor(cand)
            aud.index.operator_returns.clear()
            aud.index.struct_types.update(("Wrap", "Child"))
            aud.index.struct_generic_params["Wrap"] = ("U",)
            aud.index.struct_bases["Child"] = "Wrap<Shape>"
            for given in ("Wrap<Round>", "Wrap<Shape>", "Child"):
                with self.subTest(pair=pair, given=given):
                    change = self._written_pair(f"tuple<{given}, str>") if pair else given
                    requested = "i64" if pair else shape
                    self._assert_delta_paths(
                        aud, cand, (change,), requested,
                        None if given == "Wrap<Round>" else requested,
                    )

    def test_869_written_update_has_its_own_outer_list_position(self) -> None:
        for element, given, valid in (
            ("T", "list<i64, 2>", True), ("T", "list<i64>", True),
            ("list<T>", "list<list<i64>, 2>", True),
            ("list<T>", "list<list<i64, 2>>", False),
        ):
            pattern = f"delta<tuple<atomic<list<{element}>>, str>>"
            d = self.ccb.ParamSpec("d", pattern, False, False, False, False)
            cand = self._delta_candidate(d, result="T")
            aud = self._candidate_auditor(cand)
            aud.index.operator_returns[cand.op] = "T"
            aud.index.struct_generic_params["Pair"] = ("T",)
            aud.index.struct_fields["Pair"] = {"d": pattern}
            change = self._written_pair(f"tuple<{given}, str>", temporal=True)
            with self.subTest(element=element, given=given):
                self._assert_pair_delta_source(aud, cand, (change,), "i64", valid)
                self._assert_pair_delta_source(aud, cand, (str(change),), "i64", False)

    def _sequence_candidate(self):
        x = self.ccb.ParamSpec("x", "T", False, False, False, False)
        d = dataclasses.replace(x, name="d", type_str="delta<T>")
        cand = self._delta_candidate(x, d, result="T")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns[cand.op] = "T"
        aud.index.struct_generic_params["Box"] = ("T",)
        aud.index.struct_fields["Box"] = {"x": "T", "d": "delta<T>"}
        return aud, cand

    def _assert_sequence_context(self, aud, cand, value, source, valid) -> None:
        args = (value, f"delta<{source}>")
        self._assert_delta_paths(aud, cand, args, source, source if valid else None)
        box = f"Box<{source}>"
        self.assertEqual(aud._infer_struct_constructor(
            "Box", list(args), {}, box
        ), box if valid else None)

    def test_869_written_sequence_keeps_literal_context_and_size(self) -> None:
        node = self.ccb.Node
        aud, cand = self._sequence_candidate()
        aud.env.update(i="i64", s="str", n="i64?")
        aud.src = b"i s n"
        nullable = node("NameExpr", 4, 5)
        typed = node("NameExpr", 0, 1)
        literal = node("Literal", 0, 0, [node("Int", 0, 0)])
        floating = node("Literal", 0, 0, [node("Float", 0, 0)])
        null = node("Literal", 0, 0, [node("KwNull", 0, 0)])
        for values, target, valid in (
            ([literal, nullable], "list<i64, 2>", True),
            ([literal, null], "list<i64, 2>", False), ([null, literal], "list<i64>", False),
            ([literal, null], "list<i64?, 2>", True), ([null, literal], "list<i64?>", True),
            ([literal, null], "set<i64>", False),
            ([typed], "list<f64>", False), ([literal], "list<f64>", True),
            ([floating, typed], "list<f64>", False), ([floating, literal], "list<f64>", True),
            ([literal, typed], "list<f64>", False),
            ([literal, literal], "list<i64, 2>", True),
            ([literal], "list<i64, 2>", False), ([typed], "list<i64, 1>", True),
        ):
            source = f"tuple<{target}, str>"
            change = self._call_argument(aud, node("TupleExpr", 0, 3, [
                node("SequenceExpr", 0, 1, values), node("NameExpr", 2, 3)
            ]))
            with self.subTest(target=target, entries=values):
                self._assert_sequence_context(aud, cand, change, source, valid)

    def test_869_written_set_preserves_held_list_elements(self) -> None:
        node = self.ccb.Node
        aud, cand = self._sequence_candidate()
        aud.src = b"[xs]"
        for given, valid in (
            ("list<Shape>", True), ("list<Shape, 2>", True), ("list<Round>", False),
        ):
            aud.env["xs"] = given
            value = self._call_argument(aud, node("SequenceExpr", 0, 4, [node("NameExpr", 1, 3)]))
            with self.subTest(given=given):
                self._assert_sequence_context(aud, cand, value, "set<list<Shape>>", valid)

    def test_869_nullable_list_read_depends_on_which_operand_is_temporal(self) -> None:
        for pattern in ("list<T>", "list<T>?"):
            xs = self.ccb.ParamSpec("xs", pattern, False, False, False, False)
            d = dataclasses.replace(xs, name="d", type_str="delta<T>")
            for params in ((xs, d), (d, xs)):
                cand = self._delta_candidate(*params, result="T")
                aud = self._candidate_auditor(cand)
                aud.index.operator_returns[cand.op] = "T"
                aud.src = b"xs d"
                aud.env.update(xs="list<i64>?", d="i64")
                for temporal in ("xs", "d", None):
                    aud.temporal_vars = {temporal} if temporal else set()
                    values = {
                        name: self._call_argument(aud, self.ccb.Node("NameExpr", start, end))
                        for name, start, end in (("xs", 0, 2), ("d", 3, 4))
                    }
                    args = tuple(values[p.name] for p in params)
                    valid = temporal != "xs" or pattern.endswith("?")
                    with self.subTest(pattern=pattern, temporal=temporal, first=params[0].name):
                        self._assert_delta_paths(
                            aud, cand, args, None, "i64" if valid else None, temporal=bool(temporal)
                        )
                        self.assertEqual(aud._candidate_operands_certain(cand, (), values, {}), valid)

    def test_869_atomic_delta_preserves_held_list_elements(self) -> None:
        d = self.ccb.ParamSpec("d", "delta<T>", False, False, False, False)
        cand = self._delta_candidate(d, result="T")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns.clear()
        self._assert_delta_result(
            aud, cand, ("list<Round>",), "atomic<list<Round>>", "atomic<list<Round>>",
            "atomic<list<Shape>>",
        )
        self._assert_delta_result(
            aud, cand, ("list<Shape>",), "atomic<list<Shape>>", "atomic<list<Shape>>",
            "atomic<list<Round>>",
        )

    def test_869_concrete_temporal_tuple_delta_context(self) -> None:
        d = self.ccb.ParamSpec("d", "delta<tuple<i64, str>>", False, False, False, False)
        cand = dataclasses.replace(self._delta_candidate(d), generic_type_params=frozenset())
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns.clear()
        aud.src = b"u"
        aud.env["u"] = "tuple<i64, str>"
        grouped = self.ccb.Node("ParenExpr", 0, 1, [self.ccb.Node("NameExpr", 0, 1)])
        for change, valid in (
            (self._written_pair("tuple<i64, str>"), True),
            (self._call_argument(aud, grouped), False), ("tuple<i64?, str?>", True),
        ):
            with self.subTest(written=type(change).__name__, change=change):
                self.assertEqual(aud._operator_call_is_temporal(
                    cand.op, (change,), {}, set(), {}, None, False
                ), valid)
                self.assertEqual(aud._infer_operator_return(
                    cand.op, (change,), {}, set(), {}, None, False
                ), "i64" if valid else None)

    def test_869_held_delta_changes_require_exact_types(self) -> None:
        d = self.ccb.ParamSpec("d", "delta<T>", False, False, False, False)
        cand = self._delta_candidate(d, result="T")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns[cand.op] = "result<T, error>"
        for change, source, incompatible in (
            ("tuple<i64?, str?>", "tuple<i64, str>?", "tuple<f64, str>?"),
            ("i64", "i64", "f64"),
            ("i64", "i64?", "f64?"),
            ("delta<list<i64>>", "list<i64>?", "list<str>?"),
        ):
            with self.subTest(change=change, source=source):
                self._assert_delta_result(
                    aud, cand, (change,), f"result<{source}, error>", source,
                    f"result<{incompatible}, error>",
                )

        d = self.ccb.ParamSpec("d", "delta<tuple<T, f64>>", False, False, False, False)
        cand = self._delta_candidate(d, result="T")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns.clear()
        for change, valid in (
            ("tuple<i64?, f64?>", True),
            ("tuple<i64?, i64?>", False),
            ("tuple<i64, f64>", False),
        ):
            with self.subTest(change=change):
                self.assertEqual(aud._temporal_candidate_may_match(
                    cand, (change,), {}, set(), {}, None
                ), valid)
                self.assertEqual(aud._infer_operator_return(
                    cand.op, (change,), {}, set(), {}, None, False
                ), "i64" if valid else None)

    def test_869_written_delta_arguments_take_literal_context(self) -> None:
        ccb = self.ccb
        d = ccb.ParamSpec("d", "delta<tuple<T, f64>>", False, False, False, False)
        cand = self._delta_candidate(d, result="T")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns.clear()
        aud.src = b"x"
        aud.env["x"] = "i64"
        name = ccb.Node("NameExpr", 0, 1)
        literal = ccb.Node("Literal", 0, 0, [ccb.Node("Int", 0, 0)])

        for pattern in ("delta<tuple<T, f64>>", "tuple<delta<T>?, f64>?"):
            aud.index.candidates[cand.op] = [self._delta_candidate(
                dataclasses.replace(d, type_str=pattern), result="T"
            )]
            for second, expected in ((literal, "i64"), (name, None)):
                with self.subTest(pattern=pattern, second=second.kind):
                    args = (self._call_argument(aud, ccb.Node("TupleExpr", 0, 1, [name, second])),)
                    self.assertEqual(aud._infer_operator_return(
                        cand.op, args, {}, set(), {}, None, False
                    ), expected)
        scalar = self._delta_candidate(dataclasses.replace(d, type_str="delta<T>"), result="T")
        aud.index.candidates[cand.op] = [scalar]
        self._assert_delta_result(
            aud, scalar, (self._call_argument(aud, literal),), "f64", "f64", "str"
        )

    def test_869_grouped_arguments_and_fixed_delta_source(self) -> None:
        ccb = self.ccb
        d = ccb.ParamSpec("d", "delta<T>", False, False, False, False)
        x = dataclasses.replace(d, name="x", type_str="T")
        aud = self._candidate_auditor(self._delta_candidate(d))
        aud.index.operator_returns.clear()
        aud.src = b"x"
        aud.env["x"] = "i64"
        name = ccb.Node("NameExpr", 0, 1)
        literal = ccb.Node("Literal", 0, 0, [ccb.Node("Int", 0, 0)])

        def group(expr):
            return ccb.Node("ParenExpr", 0, 1, [expr])

        for expr, valid in ((literal, True), (name, False)):
            pair = ccb.Node("TupleExpr", 0, 1, [name, group(expr)])
            for params, nodes in (
                ((d,), (group(expr),)),
                ((d, x), ("f64", expr)), ((x, d), (expr, "f64")),
                ((d, x), ("f64", group(expr))), ((x, d), (group(expr), "f64")),
                ((dataclasses.replace(d, type_str="delta<tuple<i64, T>>"),), (group(pair),)),
            ):
                cand = self._delta_candidate(*params, result="T")
                aud.index.candidates[cand.op] = [cand]
                args = tuple(n if isinstance(n, str) else self._call_argument(aud, n) for n in nodes)
                with self.subTest(params=tuple(p.name for p in params), nodes=nodes):
                    self.assertEqual(aud._temporal_candidate_may_match(
                        cand, args, {}, set(), {}, "f64"
                    ), valid)
                    self.assertEqual(aud._infer_operator_return(
                        cand.op, args, {}, set(), {}, "f64", False
                    ), "f64" if valid else None)

    def test_869_tuple_siblings_stay_strict_during_conversion_and_replay(self) -> None:
        def check(pattern, given, expected):
            d = self.ccb.ParamSpec("d", pattern, False, False, False, False)
            cand = self._delta_candidate(d, result="T")
            aud = self._candidate_auditor(cand)
            aud.index.operator_returns.clear()
            aud.index.struct_generic_params["Box"] = ("T",)
            aud.index.struct_fields["Box"] = {"d": pattern}
            with self.subTest(pattern=pattern, given=given):
                self.assertEqual(aud._infer_operator_return(
                    cand.op, (given,), {}, set(), {}, None, False
                ), expected)
                self.assertEqual(aud._temporal_candidate_may_match(
                    cand, (given,), {}, set(), {}, None
                ), expected is not None)
                self.assertEqual(aud._infer_struct_constructor(
                    "Box", [given], {}
                ), f"Box<{expected}>" if expected else None)

        for suffix in ("", "?"):
            pattern = f"tuple<delta<T>?, str>{suffix}"
            check(pattern, "tuple<i64, str>", None)
            check(pattern, "tuple<i64?, str>", "i64")
            check(pattern, self._written_pair("tuple<i64, str>"), "i64")
            for reverse in (False, True):
                def pair(a, b):
                    return f"tuple<{b}, {a}>" if reverse else f"tuple<{a}, {b}>"

                pattern = pair("delta<T>?", "str?") + suffix
                plain = pair("i64", "str")
                check(pattern, self._written_pair(plain), "i64")
                check(pattern, self._written_pair(pair("i64", "null")), "i64")
                check(pattern, plain, None)
                check(pattern, pair("i64?", "str?"), "i64")
                pattern = pair("delta<T>?", "list<list<T>>?") + suffix
                for values, result in (
                    ("list<list<i64>>", "i64"), ("list<list<i64>, 3>", "i64"),
                    ("list<list<i64, 2>>", None), ("list<list<i64, 2>, 3>", None),
                ):
                    check(pattern, self._written_pair(pair("i64", values)), result)
                pattern = pair("delta<T>?", "list<T>?") + suffix
                for ty, result in (("Round", None), ("Shape", "Shape")):
                    held = pair("delta<Shape>?", f"list<{ty}>?")
                    check(pattern, held, result)
                    check(pattern, self._written_pair(held), result)
                    plain = pair("delta<Shape>", f"list<{ty}>")
                    check(pattern, self._written_pair(plain), result)
                    check(pattern, plain, None)
        check("delta<tuple<tuple<T, str>, bool>>", "tuple<tuple<i64?, str?>?, bool?>", None)
        for ty, result in (("i64", None), ("f64", "i64")):
            for pattern, given in (
                ("tuple<delta<T>?, f64>?", f"tuple<i64?, {ty}>"),
                ("tuple<f64, delta<T>?>?", f"tuple<{ty}, i64?>"),
                ("tuple<tuple<delta<T>?, f64>?, str>?", f"tuple<tuple<i64?, {ty}>, str>"),
                ("tuple<delta<T>?, tuple<f64, str>?>?", f"tuple<i64?, tuple<{ty}, str>>"),
            ):
                if "tuple<tuple" in pattern or ", tuple<" in pattern:
                    check(pattern, given, None)
                    given = self._written_pair(given)
                check(pattern, given, result)
        for ty, result in (("Round", None), ("Shape", "Shape")):
            for suffix in ("", "?"):
                check(f"tuple<list<T>, delta<T>?>{suffix}",
                      f"tuple<list<{ty}>, delta<Shape>?>", result)
                check(f"tuple<delta<T>?, list<T>>{suffix}",
                      f"tuple<delta<Shape>?, list<{ty}>>", result)

    def test_869_invariant_updated_child_decides_before_normalized_deltas(self) -> None:
        ccb = self.ccb
        window = "rolling_window<i64, 3>"
        d = ccb.ParamSpec("d", "delta<T>", False, False, False, False)
        for pattern, updated in (
            ("delta<tuple<list<T>, T>>", f"tuple<delta<list<{window}>>?, i64?>"),
            ("delta<tuple<T, list<T>>>", f"tuple<i64?, delta<list<{window}>>?>"),
            ("tuple<delta<T>?, delta<list<T>>?>", f"tuple<i64?, delta<list<{window}>>?>"),
        ):
            p = dataclasses.replace(d, name="p", type_str=pattern)
            for params in ((d, p), (p, d)):
                cand = self._delta_candidate(*params, result="T")
                aud = self._candidate_auditor(cand)
                aud.index.operator_returns.clear()
                aud.index.struct_generic_params["Pair"] = ("T",)
                aud.index.struct_fields["Pair"] = {v.name: v.type_str for v in params}
                for change, child, valid in (
                    ("i64", updated, True),
                    ("str", updated, False),
                    ("i64", updated.replace("i64?", "str?"), False),
                ):
                    args = (change, child) if params[0] is d else (child, change)
                    with self.subTest(pattern=pattern, args=args):
                        self.assertEqual(
                            aud._infer_struct_constructor("Pair", list(args), {}),
                            f"Pair<{window}>" if valid else None,
                        )
                        self.assertEqual(
                            aud._temporal_candidate_may_match(cand, args, {}, set(), {}, None), valid
                        )
                        self.assertEqual(
                            aud._infer_operator_return(cand.op, args, {}, set(), {}, None, False),
                            window if valid else None,
                        )

    def test_869_optional_delta_children_defer_to_window_source(self) -> None:
        ccb = self.ccb
        window = "rolling_window<i64, 3>"
        x = ccb.ParamSpec("x", "T", False, False, False, False)
        for pattern, change in (
            ("delta<T>?", "i64?"),
            ("tuple<delta<T>?, str?>", "tuple<i64?, str?>"),
            ("tuple<delta<tuple<T, str>>?, bool?>", self._written_pair("tuple<tuple<i64?, str?>?, bool?>")),
            ("delta<T?>?", "i64?"),
            ("delta<tuple<T, str>>", "tuple<i64?, str?>"),
            ("delta<tuple<T?, str>>?", "tuple<i64?, str?>?"),
            ("delta<tuple<T?, str>>?", self._written_pair("tuple<i64?, str?>")),
            ("delta<tuple<tuple<T, str>, bool>>", self._written_pair("tuple<tuple<i64?, str?>?, bool?>")),
        ):
            d = dataclasses.replace(x, name="d", type_str=pattern)
            for params, args in (
                ((d, x), (change, window)), ((x, d), (window, change)), ((d,), (change,)),
            ):
                cand = self._delta_candidate(*params, result="T")
                aud = self._candidate_auditor(cand)
                aud.index.operator_returns.clear()
                for expected in (None, window):
                    with self.subTest(pattern=pattern, args=args, expected=expected):
                        if change == "tuple<tuple<i64?, str?>?, bool?>":
                            held = tuple(map(str, args))
                            self.assertFalse(aud._temporal_candidate_may_match(
                                cand, held, {}, set(), {}, expected
                            ))
                            self.assertIsNone(aud._infer_operator_return(
                                cand.op, held, {}, set(), {}, expected, False
                            ))
                        inferred = window if expected or len(args) == 2 else "i64"
                        # For T = i64 the first held position would have
                        # to be delta<i64?>?, whereas a window supplies i64?.
                        if change == "tuple<i64?, str?>?" and inferred == "i64":
                            inferred = None
                        self.assertEqual(aud._temporal_candidate_may_match(
                            cand, args, {}, set(), {}, expected
                        ), inferred is not None)
                        self.assertEqual(
                            aud._infer_operator_return(cand.op, args, {}, set(), {}, expected, False),
                            inferred,
                        )

    def test_869_tuple_wrapped_delta_competitors(self) -> None:
        ccb = self.ccb
        x = ccb.ParamSpec("x", "T", False, False, False, False)
        for pattern, change, source in (
            ("tuple<delta<T>?, str?>", "tuple<tuple<i64?, str?>?, str?>", "tuple<i64, str>"),
            ("tuple<delta<tuple<T, str>>?, bool?>", "tuple<tuple<i64?, str?>?, bool?>",
             "rolling_window<i64, 3>"),
        ):
            d = dataclasses.replace(x, name="d", type_str=pattern)
            written = self._written_pair(change)
            for params, args in (((d, x), (written, source)), ((x, d), (source, written))):
                with self.subTest(pattern=pattern, first=params[0].name):
                    cand = self._delta_candidate(*params, result="T")
                    aud = self._candidate_auditor(cand)
                    aud.index.operator_returns.clear()
                    infer = aud._infer_operator_return
                    held = tuple(map(str, args))
                    self.assertIsNone(infer(cand.op, held, {}, set(), {}, None, False))
                    self.assertEqual(infer(cand.op, args, {}, set(), {}, None, False), source)
                    concrete = tuple(
                        dataclasses.replace(p, type_str=ty) for p, ty in zip(params, args)
                    )
                    aud.index.candidates[cand.op].append(dataclasses.replace(
                        cand, phase="const", generic_type_params=frozenset(),
                        value_params=concrete, return_type="str",
                    ))
                    self.assertIsNone(infer(cand.op, args, {}, set(), {}, None, False))

        # The delta conversion alone cannot widen an unrelated sibling.
        cand = self._delta_candidate(dataclasses.replace(x, type_str="tuple<delta<T>?, f64>"))
        aud = self._candidate_auditor(cand)
        self.assertIsNone(aud._unify_candidate_params(
            cand, ("tuple<i64?, i64>",), {}, allow_delta_widening=True
        ))

        # A concrete delta next to T does not license widening T.
        d = dataclasses.replace(x, name="d", type_str="tuple<delta<i64>?, T>")
        cand = self._delta_candidate(x, d)
        aud = self._candidate_auditor(cand)
        self.assertIsNone(aud._unify_candidate_params(
            cand, ("Round", "tuple<delta<i64>?, Shape>"), {}, allow_delta_widening=True
        ))

    def test_869_updated_tuple_retains_struct_ancestor_competitor(self) -> None:
        ccb = self.ccb
        a = ccb.ParamSpec("a", "T", False, False, False, False)
        for pattern in ("delta<tuple<T, str>>", "tuple<delta<T>?, str?>"):
            d = dataclasses.replace(a, name="d", type_str=pattern)
            for params in ((a, d), (d, a)):
                for value, child, matches in (("Round", "Shape", True), ("Shape", "Round", False)):
                    with self.subTest(first=params[0].name, value=value, child=child):
                        given = {"a": value, "d": f"tuple<delta<{child}>?, str?>"}
                        args = tuple(given[p.name] for p in params)
                        cand = self._delta_candidate(*params)
                        aud = self._candidate_auditor(cand)
                        aud.index.operator_returns.clear()
                        aud.index.candidates[cand.op].append(dataclasses.replace(
                            cand, phase="const", generic_type_params=frozenset(), return_type="str",
                            value_params=tuple(dataclasses.replace(p, type_str=given[p.name]) for p in params),
                        ))
                        self.assertEqual(
                            aud._infer_operator_return(cand.op, args, {}, set(), {}, None, False),
                            None if matches else "str",
                        )
                        self.assertEqual(
                            aud._unify_candidate_params(cand, args, {}, allow_delta_widening=True),
                            {"T": "Shape"} if matches else None,
                        )

    def test_869_candidate_substitution_uses_caller_pack_bounds(self) -> None:
        ccb = self.ccb
        x = ccb.ParamSpec("x", "T", False, False, False, False)
        y = dataclasses.replace(x, name="y", type_str="atomic<T>", has_default=True)
        cand = self._delta_candidate(x, y, result="atomic<T>")
        aud = self._candidate_auditor(cand)
        aud.index.operator_returns.clear()
        delta = "delta<tuple<...Ts>>"
        for bounds, expected in (
            ({"Ts": (1, None)}, delta),
            ({"Ts": (0, None)}, f"atomic<{delta}>"),
            ({}, f"atomic<{delta}>"),
        ):
            with self.subTest(bounds=bounds):
                aud.pack_bounds = bounds
                self.assertEqual(aud._candidate_bound_types(
                    cand, (delta, "unknown"), {}, None
                )["1"], ("unknown", expected))
                self.assertEqual(aud._candidate_declared_slot_types(
                    cand, (delta,), {}, None
                ), (delta, expected))
                self.assertTrue(aud._temporal_candidate_may_match(
                    cand, (delta,), {}, set(), {}, expected
                ))
                self.assertEqual(aud._operator_call_is_temporal(
                    cand.op, (delta,), {}, set(), {}, delta, False
                ), expected == delta)
                self.assertEqual(aud._operator_has_ambiguous_untyped_return(
                    cand.op, dataclasses.replace(cand, return_type=delta),
                    "temporal", (delta,), {}, set(), {}, None
                ), expected != delta)

    def test_855_operator_return_inference_on_empty_and_variadic_tuple_deltas(self) -> None:
        """Simulate the #855 `zz_dtup_val` probe end-to-end through `BodyAuditor._infer_operator_return`."""
        ccb = self.ccb

        param_w = ccb.ParamSpec(
            name="w", type_str="U?", is_pack=False, is_named_pack=False, is_const=False, has_default=False
        )
        cand_atomic = ccb.CandidateSpec(
            op="zz_dtup_val",
            phase="const",
            rel_path="zz_probe.hgl",
            line=1,
            signature="impl const fn zz_dtup_val<U>(w: U?) -> i64 requires U == atomic<U>",
            generic_type_params=frozenset({"U"}),
            const_generic_params=(),
            config_params=(),
            value_params=(param_w,),
            return_type="i64",
            requires_expr=ccb.ReqCompare("==", "U", "atomic<U>"),
            is_native=False,
        )
        cand_non_atomic = ccb.CandidateSpec(
            op="zz_dtup_val",
            phase="const",
            rel_path="zz_probe.hgl",
            line=2,
            signature="impl const fn zz_dtup_val<U>(w: U?) -> CmpResult requires U != atomic<U>",
            generic_type_params=frozenset({"U"}),
            const_generic_params=(),
            config_params=(),
            value_params=(param_w,),
            return_type="CmpResult",
            requires_expr=ccb.ReqCompare("!=", "U", "atomic<U>"),
            is_native=False,
        )
        index = ccb.CoreIndex(
            files=[],
            exported_operators=set(),
            private_operators={"zz_dtup_val"},
            core_types=set(ccb.BUILTIN_SCALAR_TYPES) | {"CmpResult"},
            enum_types={"CmpResult"},
            native_types=set(),
            struct_types=set(),
            struct_bases={},
            struct_fields={},
            struct_generic_params={},
            plain_fns={},
            operator_params={"zz_dtup_val": (param_w,)},
            operator_returns={"zz_dtup_val": "any"},
            operator_generic_params={"zz_dtup_val": frozenset({"U"})},
            operator_generic_param_order={"zz_dtup_val": ("U",)},
            candidates={"zz_dtup_val": [cand_atomic, cand_non_atomic]},
            constant_types={},
            constant_values={},
        )
        dummy_src = b"const fn zz_dtup_caller() -> str => \"\""
        dummy_node = ccb.Node(kind="FnDecl", start=0, end=len(dummy_src), children=[])
        sf = ccb.SourceFileInfo(
            rel_path="zz_probe.hgl",
            abs_path=Path("zz_probe.hgl"),
            source_bytes=dummy_src,
            line_starts=(0,),
            root=dummy_node,
        )
        auditor = ccb.BodyAuditor(index, sf, dummy_node, check_switch_eq=False)

        for arg_ty, syms, expected_ret in (
            ("delta<tuple<...Ts>>?", frozenset({"Ts"}), "any"),
            ("delta<tuple<...Ts{0:*}>>?", frozenset({"Ts"}), "any"),
            ("delta<tuple<>>?", frozenset(), "CmpResult"),
            ("delta<tuple<...Ts{1:*}>>?", frozenset({"Ts"}), "i64"),
            ("delta<tuple<i64, ...Ts>>?", frozenset({"Ts"}), "i64"),
        ):
            with self.subTest(arg_ty=arg_ty):
                auditor.generic_params = syms
                inferred = auditor._infer_operator_return(
                    "zz_dtup_val",
                    (arg_ty,),
                    {},
                    set(),
                    {},
                    expected_type=None,
                    has_temporal_arg=False,
                )
                self.assertEqual(inferred, expected_ret)

    def test_865_repeated_type_param_inside_single_delta_rechecked(self) -> None:
        """TYPE-16b / GEN-2b (#865 item 1): reject mixed-type pairs in `delta<tuple<T, T>>` in both orders."""
        ccb = self.ccb

        def make_auditor(cand: object, caller_generics: frozenset[str] = frozenset()) -> object:
            index = ccb.CoreIndex(
                files=[],
                exported_operators=set(),
                private_operators={cand.op},
                core_types=set(ccb.BUILTIN_SCALAR_TYPES) | {"Shape", "Round", "Tiny"},
                enum_types=set(),
                native_types=set(),
                struct_types={"Shape", "Round", "Tiny"},
                struct_bases={"Tiny": "Round", "Round": "Shape"},
                struct_fields={"Shape": {}, "Round": {}, "Tiny": {}},
                struct_generic_params={},
                plain_fns={},
                operator_params={cand.op: cand.value_params},
                operator_returns={cand.op: "i64"},
                operator_generic_params={cand.op: cand.generic_type_params},
                operator_generic_param_order={cand.op: tuple(sorted(cand.generic_type_params))},
                candidates={cand.op: [cand]},
                constant_types={},
                constant_values={},
            )
            dummy_src = b"fn zz_caller() -> i64 => 1"
            dummy_node = ccb.Node(kind="FnDecl", start=0, end=len(dummy_src), children=[])
            sf = ccb.SourceFileInfo(
                rel_path="zz_probe.hgl",
                abs_path=Path("zz_probe.hgl"),
                source_bytes=dummy_src,
                line_starts=(0,),
                root=dummy_node,
            )
            aud = ccb.BodyAuditor(index, sf, dummy_node, check_switch_eq=False)
            aud.generic_params = caller_generics
            return aud

        cand_same_delta = ccb.CandidateSpec(
            op="zz_pair_delta",
            phase="temporal",
            rel_path="zz_probe.hgl",
            line=1,
            signature="impl fn zz_pair_delta<T>(d: delta<tuple<T, T>>) -> i64",
            generic_type_params=frozenset({"T"}),
            const_generic_params=(),
            config_params=(),
            value_params=(ccb.ParamSpec("d", "delta<tuple<T, T>>", False, False, False, False),),
            return_type="i64",
            requires_expr=None,
            is_native=False,
        )
        aud = make_auditor(cand_same_delta)

        # Mixed pairs in either order must be rejected despite `T` first binding inside this arg.
        for mixed in (
            "delta<tuple<Round, Shape>>",
            "delta<tuple<Shape, Round>>",
            "delta<tuple<i64, f64>>",
            "delta<tuple<f64, i64>>",
        ):
            with self.subTest(mixed=mixed):
                self.assertIsNone(
                    aud._unify_candidate_params(cand_same_delta, (mixed,), {}, allow_widening=True)
                )
                self.assertFalse(
                    aud._temporal_candidate_may_match(cand_same_delta, (mixed,), {}, set(), {}, None)
                )
                direct_subst: dict[str, str] = {}
                self.assertFalse(
                    ccb.unify_type_pattern(
                        "delta<tuple<T, T>>",
                        mixed,
                        frozenset({"T"}),
                        direct_subst,
                        allow_widening=True,
                        struct_bases={"Tiny": "Round", "Round": "Shape"},
                        struct_types={"Shape", "Round", "Tiny"},
                    )
                )
                self.assertEqual(direct_subst, {})

        # Homogeneous pairs match and bind `T` cleanly.
        for homog, expected_t in (
            ("delta<tuple<Round, Round>>", "Round"),
            ("delta<tuple<Shape, Shape>>", "Shape"),
            ("delta<tuple<i64, i64>>", "i64"),
        ):
            with self.subTest(homog=homog):
                self.assertEqual(
                    aud._unify_candidate_params(cand_same_delta, (homog,), {}, allow_widening=True),
                    {"T": expected_t},
                )
                self.assertTrue(
                    aud._temporal_candidate_may_match(cand_same_delta, (homog,), {}, set(), {}, None)
                )

        # Combining a non-invariant arg with a repeated-`T` delta arg:
        # `(Round, delta<tuple<Shape, Shape>>)` widens `a: T` cleanly, while mixed deltas fail.
        cand_a_and_pair = dataclasses.replace(
            cand_same_delta,
            value_params=(
                ccb.ParamSpec("a", "T", False, False, False, False),
                ccb.ParamSpec("d", "delta<tuple<T, T>>", False, False, False, False),
            ),
        )
        aud_both = make_auditor(cand_a_and_pair)
        self.assertEqual(
            aud_both._unify_candidate_params(
                cand_a_and_pair, ("Round", "delta<tuple<Shape, Shape>>"), {}, allow_widening=True
            ),
            {"T": "Shape"},
        )
        for bad_args in (
            ("Tiny", "delta<tuple<Round, Shape>>"),
            ("Round", "delta<tuple<Round, Shape>>"),
            ("Shape", "delta<tuple<Round, Round>>"),
        ):
            with self.subTest(bad_args=bad_args):
                self.assertIsNone(
                    aud_both._unify_candidate_params(cand_a_and_pair, bad_args, {}, allow_widening=True)
                )

        # A written pair can widen the bare Round entry to Shape in either
        # order. A held pair cannot change its type, nor can the delta widen.
        cand_delta_then_t = dataclasses.replace(
            cand_same_delta,
            value_params=(ccb.ParamSpec("x", "tuple<delta<T>, T>", False, False, False, False),),
        )
        aud_dt = make_auditor(cand_delta_then_t)
        self.assertIsNone(
            aud_dt._unify_candidate_params(
                cand_delta_then_t, ("tuple<delta<Round>, Shape>",), {}, allow_widening=True
            )
        )
        self.assertIsNone(aud_dt._unify_candidate_params(
            cand_delta_then_t, ("tuple<delta<Shape>, Round>",), {}, allow_widening=True
        ))
        self.assertEqual(
            aud_dt._unify_candidate_params(
                cand_delta_then_t, (self._written_pair("tuple<delta<Shape>, Round>"),), {}, allow_widening=True
            ),
            {"T": "Shape"},
        )
        cand_t_then_delta = dataclasses.replace(
            cand_same_delta,
            value_params=(ccb.ParamSpec("x", "tuple<T, delta<T>>", False, False, False, False),),
        )
        aud_td = make_auditor(cand_t_then_delta)
        self.assertIsNone(aud_td._unify_candidate_params(
            cand_t_then_delta, ("tuple<Round, delta<Shape>>",), {}, allow_widening=True
        ))
        self.assertEqual(
            aud_td._unify_candidate_params(
                cand_t_then_delta, (self._written_pair("tuple<Round, delta<Shape>>"),), {}, allow_widening=True
            ),
            {"T": "Shape"},
        )
        self.assertIsNone(
            aud_td._unify_candidate_params(
                cand_t_then_delta, ("tuple<Shape, delta<Round>>",), {}, allow_widening=True
            )
        )

        # Nullable own-delta widening (`delta<tuple<T, T>?>`) still rejects mixed pairs.
        cand_nullable_delta = dataclasses.replace(
            cand_same_delta,
            value_params=(ccb.ParamSpec("d", "delta<tuple<T, T>?>", False, False, False, False),),
        )
        aud_nd = make_auditor(cand_nullable_delta)
        self.assertEqual(
            aud_nd._unify_candidate_params(
                cand_nullable_delta, ("delta<tuple<Round, Round>>",), {}, allow_widening=True
            ),
            {"T": "Round"},
        )
        self.assertIsNone(
            aud_nd._unify_candidate_params(
                cand_nullable_delta, ("delta<tuple<Round, Shape>>",), {}, allow_widening=True
            )
        )

        # Caller parameter sharing a callee parameter name (`T`) does not collide in recheck,
        # tested directly without relying on the `_requires_types_equal` fallback.
        direct_shadow_subst: dict[str, str] = {}
        self.assertTrue(
            ccb.unify_type_pattern(
                "tuple<T, delta<tuple<T, U>>>",
                "tuple<Round, delta<tuple<Shape, T>>>",
                frozenset({"T", "U"}),
                direct_shadow_subst,
                allow_widening=True,
                struct_bases={"Tiny": "Round", "Round": "Shape"},
                struct_types={"Shape", "Round", "Tiny"},
            )
        )
        self.assertEqual(direct_shadow_subst, {"T": "Shape", "U": "T"})

        cand_tu = ccb.CandidateSpec(
            op="zz_tu",
            phase="temporal",
            rel_path="zz_probe.hgl",
            line=1,
            signature="impl fn zz_tu<T, U>(a: T, d: delta<tuple<T, U>>) -> i64",
            generic_type_params=frozenset({"T", "U"}),
            const_generic_params=(),
            config_params=(),
            value_params=(
                ccb.ParamSpec("a", "T", False, False, False, False),
                ccb.ParamSpec("d", "delta<tuple<T, U>>", False, False, False, False),
            ),
            return_type="i64",
            requires_expr=None,
            is_native=False,
        )
        # Empty `caller_generics` ensures `_requires_types_equal` fallback is not invoked.
        aud_shadow = make_auditor(cand_tu, caller_generics=frozenset())
        self.assertEqual(
            aud_shadow._unify_candidate_params(
                cand_tu, ("Round", "delta<tuple<Shape, T>>"), {}, allow_widening=True
            ),
            {"T": "Shape", "U": "T"},
        )
        # Caller `const T: i64` in a fixed-list extent must not be re-substituted as `Shape`
        # during the strict final recheck (P2 regression at #870).
        aud_shadow.const_generic_names = frozenset({"T"})
        self.assertEqual(
            aud_shadow._unify_candidate_params(
                cand_tu,
                ("Round", "delta<tuple<Shape, list<i64, T>>>"),
                {},
                allow_widening=True,
                allow_unknown_const=False,
            ),
            {"T": "Shape", "U": "list<i64, T>"},
        )

        # GEN-2e.4 constructor inference regression (P2 at #870):
        # `struct Pair<T, U> { first: T, second: tuple<T, U> }` in a caller with `const T: i64`.
        pair_index = ccb.CoreIndex(
            files=[],
            exported_operators=set(),
            private_operators=set(),
            core_types=set(ccb.BUILTIN_SCALAR_TYPES) | {"Shape", "Round", "Pair"},
            enum_types=set(),
            native_types=set(),
            struct_types={"Shape", "Round", "Pair"},
            struct_bases={"Round": "Shape"},
            struct_fields={
                "Shape": {},
                "Round": {},
                "Pair": {"first": "T", "second": "tuple<T, U>"},
            },
            struct_generic_params={"Pair": ("T", "U")},
            plain_fns={},
            operator_params={},
            operator_returns={},
            operator_generic_params={},
            operator_generic_param_order={},
            candidates={},
            constant_types={},
            constant_values={},
        )
        pair_src = b"const fn zz_pair_caller<const T: i64>() -> i64 => 1"
        pair_node = ccb.Node(kind="FnDecl", start=0, end=len(pair_src), children=[])
        pair_sf = ccb.SourceFileInfo(
            rel_path="zz_probe.hgl",
            abs_path=Path("zz_probe.hgl"),
            source_bytes=pair_src,
            line_starts=(0,),
            root=pair_node,
        )
        aud_pair = ccb.BodyAuditor(pair_index, pair_sf, pair_node, check_switch_eq=False)
        aud_pair.const_generic_names = frozenset({"T"})
        self.assertEqual(
            aud_pair._infer_struct_constructor("Pair", ["Round", "tuple<Shape, list<i64, T>>"], {}),
            "Pair<Shape, list<i64, T>>",
        )

        # Direct strict unification with widening and a deferred const expression (P3 at #870):
        # replay must allow deferral into a scratch list without erasing the pending check.
        deferred_subst = {"T": "Round"}
        deferred_checks: list[tuple[str, str]] = []
        self.assertTrue(
            ccb.unify_type_pattern(
                "tuple<T, list<i64, N + 1>>",
                "tuple<Shape, list<i64, 3>>",
                frozenset({"T", "N"}),
                deferred_subst,
                allow_widening=True,
                allow_unknown_const=False,
                struct_bases={"Round": "Shape"},
                struct_types={"Shape", "Round"},
                deferred_const_checks=deferred_checks,
            )
        )
        self.assertEqual(deferred_subst, {"T": "Shape"})
        self.assertEqual(deferred_checks, [("N + 1", "3")])
        deferred_subst["N"] = "2"
        self.assertTrue(
            all(
                ccb._unify_const_type_arg(
                    d_pat,
                    d_con,
                    frozenset({"T", "N"}),
                    deferred_subst,
                    allow_unknown_const=False,
                    deferred=None,
                )
                for d_pat, d_con in deferred_checks
            )
        )

    def test_865_pack_bounds_preserved_in_explicit_operator_return_and_member_access(self) -> None:
        """GEN-10c / TYPE-9 / TYPE-16b / CORE-11 (#865 item 2): carry caller pack bounds into
        `_resolve_explicit_operator_return` and `_visit_member` (including inherited structs)."""
        ccb = self.ccb

        def make_fn_decl(header: str) -> tuple[bytes, object]:
            src = header.encode("utf-8")
            lt = header.find("<")
            gt = header.find(">", lt + 1) if lt != -1 else -1
            children = []
            if lt != -1 and gt != -1:
                gp_children = []
                cursor = lt + 1
                for part in header[lt + 1 : gt].split(","):
                    raw_start = header.index(part, cursor)
                    trimmed = part.strip()
                    p_start = raw_start + part.index(trimmed)
                    p_end = p_start + len(trimmed)
                    p_children = []
                    if trimmed.startswith("..."):
                        p_children.append(ccb.Node(kind="Ellipsis", start=p_start, end=p_start + 3, children=[]))
                        rest = trimmed[3:]
                        brace = rest.find("{")
                        ident = rest[:brace].strip() if brace != -1 else rest.strip()
                        i_start = p_start + 3 + rest.index(ident)
                        p_children.append(ccb.Node(kind="Ident", start=i_start, end=i_start + len(ident), children=[]))
                        if brace != -1:
                            p_children.append(
                                ccb.Node(kind="PackCardinality", start=p_start + 3 + brace, end=p_end, children=[])
                            )
                    else:
                        p_children.append(ccb.Node(kind="Ident", start=p_start, end=p_end, children=[]))
                    gp_children.append(ccb.Node(kind="GenericParam", start=p_start, end=p_end, children=p_children))
                    cursor = raw_start + len(part) + 1
                children.append(ccb.Node(kind="GenericParams", start=lt, end=gt + 1, children=gp_children))
            return src, ccb.Node(kind="FnDecl", start=0, end=len(src), children=children)

        def make_member_node(base_name: str, field_name: str) -> tuple[bytes, object]:
            text = f"{base_name}.{field_name}".encode("utf-8")
            dot = len(base_name)
            base_node = ccb.Node(kind="NameExpr", start=0, end=dot, children=[])
            dot_node = ccb.Node(kind="Dot", start=dot, end=dot + 1, children=[])
            field_node = ccb.Node(kind="Ident", start=dot + 1, end=len(text), children=[])
            return text, ccb.Node(kind="MemberExpr", start=0, end=len(text), children=[base_node, dot_node, field_node])

        param_x = ccb.ParamSpec("x", "U", False, False, False, False)
        index = ccb.CoreIndex(
            files=[],
            exported_operators={"wrap", "sink"},
            private_operators=set(),
            core_types=set(ccb.BUILTIN_SCALAR_TYPES) | {"Box", "SubBox", "WrapBox"},
            enum_types=set(),
            native_types=set(),
            struct_types={"Box", "SubBox", "WrapBox"},
            struct_bases={"SubBox": "Box<U>", "WrapBox": "Box<atomic<U>>"},
            struct_fields={
                "Box": {"value": "atomic<U>"},
                "SubBox": {},
                "WrapBox": {},
            },
            struct_generic_params={"Box": ("U",), "SubBox": ("U",), "WrapBox": ("U",)},
            plain_fns={},
            operator_params={"wrap": (param_x,), "sink": (param_x,)},
            operator_returns={"wrap": "atomic<U>", "sink": "i64"},
            operator_generic_params={"wrap": frozenset({"U"}), "sink": frozenset({"U"})},
            operator_generic_param_order={"wrap": ("U",), "sink": ("U",)},
            candidates={"wrap": [], "sink": []},
            constant_types={},
            constant_values={},
        )

        delta_ty = "delta<tuple<...Ts>>"
        atomic_delta_ty = f"atomic<{delta_ty}>"

        for decl_src, expect_collapsed in (
            ("export const fn f<...Ts{1:*}>() -> i64", True),
            ("export const fn f<...Ts{2}>() -> i64", True),
            ("export const fn f<...Ts{0:*}>() -> i64", False),
            ("export const fn f<...Ts>() -> i64", False),
        ):
            expected_ty = delta_ty if expect_collapsed else atomic_delta_ty
            with self.subTest(decl=decl_src):
                src_bytes, fn_node = make_fn_decl(decl_src)
                sf = ccb.SourceFileInfo(
                    rel_path="zz_probe.hgl",
                    abs_path=Path("zz_probe.hgl"),
                    source_bytes=src_bytes,
                    line_starts=(0,),
                    root=fn_node,
                )
                aud = ccb.BodyAuditor(index, sf, fn_node, check_switch_eq=False)

                # 1. `_resolve_explicit_operator_return`: `wrap<delta<tuple<...Ts>>>(d)`
                resolved_ret = aud._resolve_explicit_operator_return("wrap", [delta_ty])
                self.assertEqual(resolved_ret, expected_ty)

                # Direct requires-authorization comparison against `wrap(D) -> D` vs `wrap(D) -> atomic<D>`.
                req_collapsed = [ccb.RequiredOp("wrap", (delta_ty,), delta_ty)]
                req_atomic = [ccb.RequiredOp("wrap", (delta_ty,), atomic_delta_ty)]
                self.assertEqual(
                    ccb.is_authorized_by_requires(
                        index, "wrap", (delta_ty,), delta_ty, resolved_ret, req_collapsed, aud.generic_params
                    ),
                    expect_collapsed,
                )
                self.assertEqual(
                    ccb.is_authorized_by_requires(
                        index, "wrap", (delta_ty,), delta_ty, resolved_ret, req_atomic, aud.generic_params
                    ),
                    not expect_collapsed,
                )

                # 2. `_visit_member`: direct field `Box<D>.value` and inherited `SubBox<D>.value` / `WrapBox<D>.value`.
                for var_name, struct_ty in (
                    ("box", f"Box<{delta_ty}>"),
                    ("sub", f"SubBox<{delta_ty}>"),
                    ("wbox", f"WrapBox<{delta_ty}>"),
                ):
                    with self.subTest(struct_ty=struct_ty):
                        mem_src, mem_node = make_member_node(var_name, "value")
                        aud.src = mem_src
                        aud.env[var_name] = struct_ty
                        mem_info = aud._visit_member(mem_node)
                        self.assertEqual(mem_info.ty, expected_ty)

                        # Passing `box.value` to required `sink(D) -> i64` vs `sink(atomic<D>) -> i64`.
                        req_sink_collapsed = [ccb.RequiredOp("sink", (delta_ty,), "i64")]
                        req_sink_atomic = [ccb.RequiredOp("sink", (atomic_delta_ty,), "i64")]
                        self.assertEqual(
                            ccb.is_authorized_by_requires(
                                index, "sink", (mem_info.ty,), None, "i64", req_sink_collapsed, aud.generic_params
                            ),
                            expect_collapsed,
                        )
                        self.assertEqual(
                            ccb.is_authorized_by_requires(
                                index, "sink", (mem_info.ty,), None, "i64", req_sink_atomic, aud.generic_params
                            ),
                            not expect_collapsed,
                        )

                # 3. `WrapBox<D>` inherits `Box<atomic<U>>`, so it widens to `Box<D>` iff `Ts` has min >= 1.
                self.assertEqual(
                    ccb.concrete_type_may_widen_to(
                        f"WrapBox<{delta_ty}>",
                        f"Box<{delta_ty}>",
                        index.struct_bases,
                        aud.non_composite_named,
                        index.struct_types,
                        index.struct_generic_params,
                        pack_bounds=aud.pack_bounds,
                    ),
                    expect_collapsed,
                )

                # 4. End-to-end `BodyAuditor.check_operator_call` with `requires` containing `D`:
                # positive pack minimum authorizes both `wrap<D>(d)` and `sink(box.value)` cleanly;
                # zero minimum / unbounded leaves `atomic<D>` and flags both against `D`-only requires.
                aud.required_ops = [
                    ccb.RequiredOp("wrap", (delta_ty,), delta_ty),
                    ccb.RequiredOp("sink", (delta_ty,), "i64"),
                ]
                aud.findings.clear()
                aud.unresolved_calls.clear()
                aud.check_operator_call(
                    fn_node,
                    "wrap",
                    (delta_ty,),
                    {},
                    set(),
                    {},
                    target_type=delta_ty,
                    expected_type=resolved_ret,
                    has_temporal_arg=False,
                )
                mem_src, mem_node = make_member_node("box", "value")
                aud.src = mem_src
                aud.env["box"] = f"Box<{delta_ty}>"
                box_val_ty = aud._visit_member(mem_node).ty
                aud.check_operator_call(
                    fn_node,
                    "sink",
                    (box_val_ty,),
                    {},
                    set(),
                    {},
                    target_type=None,
                    expected_type="i64",
                    has_temporal_arg=False,
                )
                if expect_collapsed:
                    self.assertEqual(aud.findings, [])
                    self.assertEqual(aud.unresolved_calls, [])
                else:
                    self.assertEqual(len(aud.findings), 2)
                    self.assertEqual(aud.unresolved_calls, [])

        # 5. Uninstantiated struct declarations keep their own pack scope until substituted (P3 at #870):
        # caller `<...Ts{1:*}, ...Us{0:*}>` must not strip `atomic<...>` on `Row<...Ts>` or
        # inherited `SubRow<...Ts> : BaseBox<tuple<...Ts>>` before the struct's pack is instantiated.
        row_index = ccb.CoreIndex(
            files=[],
            exported_operators=set(),
            private_operators=set(),
            core_types=set(ccb.BUILTIN_SCALAR_TYPES) | {"Row", "BaseBox", "SubRow"},
            enum_types=set(),
            native_types=set(),
            struct_types={"Row", "BaseBox", "SubRow"},
            struct_bases={"SubRow": "BaseBox<tuple<...Ts>>"},
            struct_fields={
                "Row": {"value": "atomic<delta<tuple<...Ts>>>"},
                "BaseBox": {"value": "atomic<delta<U>>"},
                "SubRow": {},
            },
            struct_generic_params={"Row": ("Ts",), "BaseBox": ("U",), "SubRow": ("Ts",)},
            plain_fns={},
            operator_params={},
            operator_returns={},
            operator_generic_params={},
            operator_generic_param_order={},
            candidates={},
            constant_types={},
            constant_values={},
        )
        row_src, row_node = make_fn_decl("export const fn f<...Ts{1:*}, ...Us{0:*}>() -> i64")
        row_sf = ccb.SourceFileInfo(
            rel_path="zz_probe.hgl",
            abs_path=Path("zz_probe.hgl"),
            source_bytes=row_src,
            line_starts=(0,),
            root=row_node,
        )
        aud_row = ccb.BodyAuditor(row_index, row_sf, row_node, check_switch_eq=False)
        for struct_name in ("Row", "SubRow"):
            with self.subTest(uninstantiated_struct=struct_name):
                fields = aud_row._struct_constructor_fields(struct_name, {})
                self.assertEqual(fields, {"value": "atomic<delta<tuple<...Ts>>>"})
                # Instantiating with possibly-empty caller pack `Us` preserves `atomic<...>`.
                self.assertEqual(
                    ccb.substitute_type(
                        fields["value"],
                        {"Ts": "Us"},
                        aud_row.non_composite_named,
                        row_index.struct_types,
                        pack_bounds=aud_row.pack_bounds,
                    ),
                    "atomic<delta<tuple<...Us>>>",
                )
                # Instantiating with guaranteed-nonempty caller pack `Ts` collapses `atomic<...>`.
                self.assertEqual(
                    ccb.substitute_type(
                        fields["value"],
                        {"Ts": "Ts"},
                        aud_row.non_composite_named,
                        row_index.struct_types,
                        pack_bounds=aud_row.pack_bounds,
                    ),
                    "delta<tuple<...Ts>>",
                )

    def test_865_bare_body_auditor_via_new_defaults_pack_bounds(self) -> None:
        """Gate-build regression (#870): `BodyAuditor` created via `__new__` without setting
        `pack_bounds` must not raise `AttributeError` in candidate/member/return helpers."""
        ccb = self.ccb

        auditor = object.__new__(ccb.BodyAuditor)
        auditor.index = SimpleNamespace(
            struct_bases={},
            struct_types={"Box"},
            struct_fields={"Box": {"value": "atomic<U>"}},
            struct_generic_params={"Box": ("U",)},
            enum_types=set(),
            operator_params={},
            operator_returns={"wrap": "atomic<U>"},
            operator_generic_params={"wrap": frozenset({"U"})},
            operator_generic_param_order={"wrap": ("U",)},
            candidates={},
        )
        auditor.non_composite_named = frozenset()
        auditor.generic_params = frozenset()
        auditor.const_generic_names = frozenset()
        auditor.caller_type_eqs = {}
        auditor.caller_type_neqs = {}
        auditor.caller_type_in = {}
        auditor.caller_const_eqs = {}
        auditor.env = {"box": "Box<delta<tuple<...Ts>>>"}
        auditor.temporal_vars = set()
        auditor.tainted_vars = set()
        auditor.uncertain_vars = set()
        auditor.fn_param_names = set()
        auditor.phase = "const"
        auditor.in_runtime_hook = False
        auditor.taint_events = 0
        auditor.taint_marks = [0]

        pack = ccb.ParamSpec(
            "rest", "...f64", True, False, False, False, pack_element_type="f64{2}"
        )
        candidate = ccb.CandidateSpec(
            op="pack",
            phase="const",
            rel_path="test.hgl",
            line=1,
            signature="pack",
            generic_type_params=frozenset(),
            const_generic_params=(),
            config_params=(),
            value_params=(pack,),
            return_type="i64",
            requires_expr=None,
            is_native=False,
        )
        self.assertEqual(
            auditor._candidate_bound_types(candidate, ("...i64", "...f64"), {}, None),
            {"0": ("i64", "f64"), "1": ("f64", "f64")},
        )
        self.assertIsNone(auditor.pack_bounds)
        self.assertTrue(
            auditor._candidate_needs_float_widening(candidate, ("...i64",), {}, None)
        )
        self.assertFalse(
            auditor._candidate_operands_certain(candidate, ("...f64",), {}, None)
        )
        auditor.index.operator_params = {"pack": (pack,)}
        self.assertEqual(
            auditor._candidate_declared_slot_types(candidate, (), {}, None),
            ("f64",),
        )
        self.assertEqual(
            auditor._candidate_declared_slot_types(candidate, ("...i64", "...f64"), {}, None),
            ("f64", "f64"),
        )

        # Also exercise `_resolve_explicit_operator_return`, `_visit_member`,
        # `_unify_candidate_params`, `_temporal_candidate_may_match`, and `_sequence_param_may_be_exact`.
        self.assertEqual(
            auditor._resolve_explicit_operator_return("wrap", ["delta<tuple<...Ts>>"]),
            "atomic<delta<tuple<...Ts>>>",
        )
        mem_src = b"box.value"
        auditor.src = mem_src
        mem_node = ccb.Node(
            kind="MemberExpr",
            start=0,
            end=len(mem_src),
            children=[
                ccb.Node(kind="NameExpr", start=0, end=3, children=[]),
                ccb.Node(kind="Dot", start=3, end=4, children=[]),
                ccb.Node(kind="Ident", start=4, end=len(mem_src), children=[]),
            ],
        )
        self.assertEqual(auditor._visit_member(mem_node).ty, "atomic<delta<tuple<...Ts>>>")

        gen_cand = ccb.CandidateSpec(
            op="wrap",
            phase="temporal",
            rel_path="test.hgl",
            line=1,
            signature="impl fn wrap<U>(x: U) -> atomic<U>",
            generic_type_params=frozenset({"U"}),
            const_generic_params=(),
            config_params=(),
            value_params=(ccb.ParamSpec("x", "U", False, False, False, False),),
            return_type="atomic<U>",
            requires_expr=None,
            is_native=False,
        )
        self.assertEqual(
            auditor._unify_candidate_params(gen_cand, ("i64",), {}, allow_widening=True),
            {"U": "i64"},
        )
        self.assertTrue(
            auditor._temporal_candidate_may_match(gen_cand, ("i64",), {}, set(), {}, "i64")
        )
        self.assertTrue(auditor._sequence_param_may_be_exact("sequence<i64, 2>", "list<i64, 2>"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
