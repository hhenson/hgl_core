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
  - Stale baseline entries fail validation.
  - `--verify-probes` confirms with `hgl check` that concrete program
    candidates for pre-existing generic-backed sites are accepted alongside core.
  - Optional live C++ target execution (`HGL_RUN_CPP_TESTS=1`) confirms the
    redirections end to end on the C++ target.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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

    def test_landed_ops12_defaults_clean_in_both_modes(self) -> None:
        code, data = run_checker(
            self.hgl_bin, CORE_DIR, "--no-baseline", "--check-switch-eq"
        )
        self.assertEqual(code, 1)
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

            # CTRL-6 mode (`--check-switch-eq`): flags all 10 `switch compare_(lhs, rhs)` sites
            # (plus calendar.hgl's `switch rolling_rule`).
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

    def test_verify_probes_confirms_preexisting_concrete_findings(self) -> None:
        code, data = run_checker(
            self.hgl_bin, CORE_DIR, "--no-baseline", "--verify-probes"
        )
        self.assertEqual(code, 1)
        probes = data["probe_verifications"]
        self.assertGreaterEqual(len(probes), 8)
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
