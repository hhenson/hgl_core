"""Check plans against the checkout and the steps that consume them."""

import argparse
import json
import os
import tempfile
import tomllib
import unittest
from unittest.mock import patch
from pathlib import Path

import check_run_output as streams
import plan_changes
import run_conformance
from conformance_plan import (CORE, IMPLICIT_WORDS, LANGUAGE, REJECT, RUNTIME, STEPS, Plan, Site,
                              compare, definitions, references, sign_calls)
from run_conformance import check_gaps, check_report

ROOT = Path(__file__).resolve().parents[1]


class Selection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = Plan(ROOT)

    def test_recipe_union(self):
        steps = tomllib.loads((ROOT / "tests.toml").read_text())["step"]
        owners = []
        for step in steps:
            if "linux" in step["platforms"] and "scripts/conformance.sh " in step["run"]:
                name = step["run"].split("scripts/conformance.sh ")[1].strip()
                self.assertEqual(step["name"], name)
                owners.append(name)
        compare(STEPS, owners)
        self.assertFalse({"core-run-output", "core-conformance-rejections"} &
                         {step["name"] for step in steps})
        p = self.plan
        inventory = []
        for name in owners:
            command = p.command(name, p.steps[name], "scratch")
            files = {Path(part) for part in command if part.endswith(".hgl")}
            if "--test-path" in command:
                files = {Path(command[i+1]) for i, part in enumerate(command) if part == "--test-path"}
            elif "--rejections-only" not in command:
                files.update(p.expand({"core"}))
            inventory.extend(s for s in p.rows(files)
                             if "--rejections-only" not in command or s.kind == "rejection")
        compare(p.sites, inventory)
        compare([case.name for case in p.outputs], [s.name for s in inventory if s.kind == "output"])

    def test_hgraph_layout_module(self):
        p = self.plan
        path = Path("tests/hgraph/byte_index.hgl")
        selected = p.select([("M", path, None)])
        self.assertEqual(selected, {path})
        self.assertIn(path, p.steps[CORE])
        self.assertEqual([s.name for s in p.rows(selected)],
                         ["hgraph_byte_index::hgraph_reads_across_a_verified_block_boundary"])
        command = p.command(CORE, selected, "scratch")
        self.assertEqual(command[command.index("--test-path") + 1], str(path))
        self.assertEqual(p.command(CORE, p.steps[CORE], "scratch").count(str(path)), 1)

    def test_hgraph_omits_opt_in_integration_test(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            self.add_stream_case(root)
            path = Path("tests/hgraph/mixed.hgl")
            (root / path).parent.mkdir()
            (root / path).write_text("""module mixed
test ordinary { assert true }
integration_test opt_in { assert true }
""")
            p = Plan(root)
            selected = p.select([("A", path, None)])
            self.assertEqual(selected, {path})
            check_report(p.rows(p.steps[CORE] & selected), "passed executable mixed::ordinary\n")

    def test_program_companions_and_mixed(self):
        p = self.plan
        program = Path("tests/conformance/language/accepted/programs/type_identity")
        selected = p.select([("M", program / "relay.hgl", None)])
        self.assertEqual(selected, {f.relative_to(ROOT) for f in (ROOT / program).rglob("*.hgl")})
        mixed = next(s for s in p.sites if s.name.endswith("::reads_own_helper"))
        selected = p.select([("A", mixed.path, None)])
        self.assertEqual({"rejection", "executable"}, {s.kind for s in p.rows(selected)})
        self.assertTrue(selected <= p.steps[LANGUAGE])

    def test_shared_parts_and_manifest(self):
        p = self.plan
        expected = p.expand({"conformance.runtime"})
        self.assertEqual(p.select([("A", "tests/conformance/runtime/unused_nodes.hgl", None)]), expected)
        old = json.loads((ROOT / streams.EXPECTATIONS).read_text())
        del old["conformance.runtime::null_sink_keeps_the_charge"]
        self.assertEqual(p.select([("M", streams.EXPECTATIONS, json.dumps(old))]), expected)
        self.assertTrue(any(s.kind == "output" for s in p.rows(expected)))

    def test_refusals_and_core_references(self):
        p = self.plan
        selected = p.select([("M", "hgl/core/null_sink.hgl", "module core part null_sink\n")])
        self.assertTrue(all(s.path in selected for s in p.sites if s.kind == "rejection"))
        self.assertIn(Path("tests/conformance/runtime/unused_nodes.hgl"), selected)
        self.assertTrue(p.expand({"core"}) <= selected)
        self.assertFalse(p.expand({"conformance.language.accepted"}) & selected)

    def test_core_edits_select_implicit_users(self):
        imported = "tests/conformance/language/accepted/programs/imported_codes"
        cases = (
            ("hgl/core/collections.hgl", "impl const fn sub_",
             "tests/core_conformance/remove_does_nothing.hgl"),
            ("hgl/core/collections.hgl", "const fn without_member",
             "tests/core_conformance/remove_does_nothing.hgl"),
            ("hgl/core/tolerance.hgl", "impl const fn parts_within",
             "tests/core_conformance/tolerance_in_values.hgl"),
            ("hgl/core/core.hgl", "fn record",
             "tests/core_conformance/store_put_does_nothing.hgl"),
            ("hgl/core/core.hgl", "fn replay",
             "tests/conformance/runtime/eval_entry.hgl"),
            ("hgl/native/scalar_operators.hgl", "native impl const fn mod_",
             imported + "/orders.hgl"),
        )
        for filename, declaration, test in cases:
            with self.subTest(declaration=declaration):
                old = (ROOT / filename).read_text(encoding="utf-8")
                self.assertIn(declaration, old)
                changed = old.replace(declaration, declaration + " ", 1)
                selected = self.plan.select([("M", filename, changed)])
                self.assertIn(Path(test), selected)


    def select_edit(self, filename, old, new):
        """Select for a core file whose text on main had `old` where it now has `new`."""
        text = (ROOT / filename).read_text()
        self.assertEqual(text.count(new), 1)
        return self.plan.select([("M", filename, text.replace(new, old))])

    def test_eval_uses_replay(self):
        p = self.plan
        selected = self.select_edit("hgl/core/core.hgl", "yield item[0]: items[0][1]", "yield item[0]: item[1]")
        self.assertTrue(p.expand({"conformance.runtime"}) <= selected)
        self.assertTrue(any(s.kind == "output" and s.path.is_relative_to(streams.RUNTIME_ROOT)
                            for s in p.rows(selected)))
        self.assertFalse(p.expand({"conformance.language.accepted"}) & selected)

    def test_brackets_use_getitem(self):
        selected = self.select_edit("hgl/native/indexing.hgl", "getitem_(container: bytes, at: i64)",
                                    "getitem_(container: bytes, key: i64)")
        self.assertIn(Path("tests/hgraph/byte_index.hgl"), selected)

    def test_brackets_use_slice(self):
        selected = self.select_edit("hgl/core/slices.hgl", "entries[taken[0] - index * step]",
                                    "entries[taken[0] + index * step]")
        self.assertIn(Path("tests/conformance/runtime/connection_slices.hgl"), selected)

    def test_types_used_without_their_names(self):
        for name, old, new, path in (
            ("RunConfig", "start: datetime", "start: datetime?", "eval_entry.hgl"),
            ("Scheduler", "is_scheduled: i64", "is_scheduled: bool", "scheduled_wakes.hgl"),
        ):
            filename = "hgl/native/capabilities.hgl"
            text = (ROOT / filename).read_text()
            start = text.index(f"export native type {name} {{")
            before = text[:start] + text[start:].replace(f"    {new}\n", f"    {old}\n", 1)
            self.assertNotEqual(before, text)
            selected = self.plan.select([("M", filename, before)])
            self.assertIn(Path("tests/conformance/runtime") / path, selected)

    def test_private_helper_reaches_its_callers(self):
        selected = self.select_edit("hgl/core/collections.hgl", "var joined = rhs\n    extend(joined, rhs)",
                                    "var joined = lhs\n    extend(joined, rhs)")
        self.assertIn(Path("tests/core_conformance/collection_arithmetic.hgl"), selected)

    def test_implicit_calls_follow_the_language(self):
        # EXPR-18 to EXPR-21, EXPR-33, GEN-19 and GEN-20; CEVAL-1, CRUN-8 and RUN-6 for a
        # run; CAP-1 for the capabilities.
        calls = {
            "a + b": "add_", "a - b": "sub_", "a * b": "mul_", "a / b": "div_",
            "a // b": "floordiv_", "a % b": "mod_", "-a": "neg_",
            "a == b": "eq_", "a != b": "ne_", "a < b": "lt_", "a <= b": "le_",
            "a > b": "gt_", "a >= b": "ge_", "a <=> b": "compare_", "a in b": "in_",
            "a && b": "and_", "a || b": "or_", "!a": "not_",
            "a && b && c": "all_", "a || b || c": "any_",
            "{a, b}": "make_set_", "{a: b}": "make_dict_",
            "a += b": "iadd_", "a -= b": "isub_", "a *= b": "imul_", "a /= b": "idiv_",
            "a //= b": "ifloordiv_", "a %= b": "imod_",
            "a[b]": "getitem_", "a[b:c:d]": "slice", "a.b": "getattr_", "a[b] = c": "setitem_", "a.b = c": "setattr_",
            "eval a()": "replay record", "run a()": "record",
            "eval{start: a} b()": "RunConfig", "run{length: a} b()": "RunConfig",
            "inject logger": "Logger", "inject clock": "Clock", "inject scheduler": "Scheduler",
            "inject alarm": "Alarm", "inject global_state": "GlobalState",
            "inject run_config": "RunConfig", "inject buffer_pool": "BufferPool",
        }
        for code, names in calls.items():
            self.assertLessEqual(set(names.split()), references(code), code)
        known = {name for names in calls.values() for name in names.split()}
        self.assertLessEqual(set().union(*IMPLICIT_WORDS.values()), known)
        # A core operator named as these are is one of them. The setters and compound
        # identities have no core declaration yet, and the other names must have one.
        core = {name for group, text in self.plan.sources.values() if group == "core"
                for name, _ in definitions(text)}
        self.assertLessEqual({name for name in core if name.endswith("_")}, known)
        self.assertLessEqual({name for name in known if not name.endswith("_")}, core)
        self.assertFalse(references('fn f() -> str => "a[0] + b"') & {"sub_", "gt_", "getitem_", "add_"})

    def test_packs_have_separate_runs(self):
        p = self.plan
        reader = Path("tests/conformance/language/accepted/programs/type_identity/reader.hgl")
        trace = Path("tests/conformance/runtime/own_result.hgl")
        owner = {path: [step for step in STEPS if path in p.steps[step]] for path in (reader, trace)}
        self.assertEqual(owner, {reader: [LANGUAGE], trace: [RUNTIME]})
        for step in (REJECT, LANGUAGE, RUNTIME):
            packs = {path.parts[2] for path in p.steps[step]}
            self.assertEqual(packs, {"runtime" if step == RUNTIME else "language"})
            command = p.command(step, p.steps[step], "scratch")
            self.assertEqual({Path(part).parts[2] for part in command if part.startswith("tests/")}, packs)

    def test_real_time_sources_are_checked_and_not_run(self):
        p = self.plan
        path = Path("tests/conformance/runtime/realtime/buffer_pool.hgl")
        for selected in (p.select(None), p.select([("M", path, None)])):
            paths = p.steps[RUNTIME] & selected
            command = p.command(RUNTIME, paths, "scratch")
            self.assertIn(str(path), command[:command.index("--target")])
            self.assertNotIn("--integration-only", command)
            self.assertEqual(p.rows({path}), [])
            self.assertTrue(p.rows(paths))

    def test_a_string_spells_no_example(self):
        example = "/**\nExamples:\n    ~~~hgl\n    assert true\n    ~~~\n*/\n"
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            self.add_stream_case(root)
            path = Path("tests/conformance/language/accepted/programs/text/case.hgl")
            (root / path).parent.mkdir(parents=True)
            head = f"module sample.text\n{example}const value: i64 = 1\n"
            (root / path).write_text(head + f'const SAMPLE: str = """\n{example}"""\n')
            self.assertEqual([s.name for s in Plan(root).rows({path})], ["sample.text::value#example-1"])
            # Nor does a block comment, and an empty one opens no documentation (LEX-21).
            (root / path).write_text(f"module sample.text\n/* {example}/**/\n{example}const value: i64 = 1\n")
            self.assertEqual([(s.line, s.name) for s in Plan(root).rows({path})],
                             [(11, "sample.text::value#example-1")])
            (root / path).write_text(head + example)
            with self.assertRaisesRegex(ValueError, r"case\.hgl:11: example documents no declaration"):
                Plan(root)

    def test_signs_and_private_helpers(self):
        p = self.plan
        for source, old, new, test in [
            ("hgl/native/indexing.hgl", "container: bytes", "container: str", "tests/hgraph/byte_index.hgl"),
            ("hgl/core/collections.hgl", "members_without(members, dropped)", "members",
             "tests/core_conformance/collection_arithmetic.hgl"),
            ("hgl/core/formatting.hgl", "given = given + 1", "given = given + 2",
             "tests/core_conformance/format_value_candidate_text.hgl"),
        ]:
            text = (ROOT / source).read_text(encoding="utf-8")
            self.assertIn(old, text)
            with self.subTest(source):
                self.assertIn(Path(test), p.select([("M", source, text.replace(old, new, 1))]))

    SIGN_FORMS = {
        "a + b": {"add_"}, "a - b": {"sub_"}, "a * b": {"mul_"}, "a / b": {"div_"},
        "a // b": {"floordiv_"}, "a % b": {"mod_"}, "(-a)": {"neg_"},
        "a == b": {"eq_"}, "a != b": {"ne_"}, "a < b": {"lt_"}, "a <= b": {"le_"},
        "a > b": {"gt_"}, "a >= b": {"ge_"}, "a <=> b": {"compare_"}, "a in b": {"in_"},
        "a && b": {"and_", "all_"}, "a || b": {"or_", "any_"}, "!a": {"not_"},
        "a += b": {"iadd_", "add_"}, "a -= b": {"isub_", "sub_"}, "a *= b": {"imul_", "mul_"},
        "a /= b": {"idiv_", "div_"}, "a //= b": {"ifloordiv_", "floordiv_"}, "a %= b": {"imod_", "mod_"},
        "x[k]": {"getitem_"}, "x[a:b:c]": {"slice"}, "x.name": {"getattr_"},
        "x[k] = v": {"getitem_", "setitem_"}, "x.name = v": {"getattr_", "setattr_"},
        "x[k] += v": {"getitem_", "setitem_", "iadd_", "add_"},
        "x.name -= v": {"getattr_", "setattr_", "isub_", "sub_"},
        "f({a, b})": {"make_set_"}, "f({a,})": {"make_set_"}, "f({(a, 1), (b, 2)})": {"make_set_"},
        "f({a: b})": {"make_dict_"},
    }

    # What the sources around these fragments would declare.
    GENERICS = frozenset(("f", "g", "inner", "outer"))

    def test_sign_forms(self):
        for code, names in self.SIGN_FORMS.items():
            with self.subTest(code):
                self.assertEqual(sign_calls(code, self.GENERICS), names)
        for code, names in {
            "a /{zero: .nan} b": {"div_"}, "a +={mode: .fast} b": {"iadd_", "add_"},
            "a == {abs: b} c": {"eq_"}, "a == ({b: c})": {"eq_", "make_dict_"},
            "a<b": {"lt_"}, "1<2": {"lt_"}, '"ab"[i]': {"getitem_"},
            "xs[:n]": {"slice"}, "xs[::-1]": {"slice", "neg_"}, "xs[a::b]": {"slice", "getitem_"},
            "return -a": {"neg_"}, "return - a": {"neg_"}, "assert - a": {"neg_"}, "f(- a)": {"neg_"},
            "a -b": {"sub_"}, "a\n    - b": {"sub_"}, "a - -b": {"sub_", "neg_"}, "x.if - a": {"getattr_", "sub_"},
            "f<(N >= 2)>()": {"ge_"}, "f<N >= 2>()": {"ge_"}, "f<(N > 2)>()": {"gt_"}, "f<(N < 2)>()": {"lt_"},
            "f<N <= 2>()": {"le_"}, "f<(a <=> b)>()": {"compare_"}, "f<(a<b)>()": {"lt_"}, "f<N == 2>()": {"eq_"},
            "f<N != 2>()": {"ne_"}, "f<a && !b>()": {"and_", "all_", "not_"}, "f<g<(N > 2)>()>()": {"gt_"},
            "a<b && c > d": {"lt_", "and_", "all_", "gt_"}, "1<2 || 3>(0)": {"lt_", "or_", "any_", "gt_"},
            "a<2 || 3>(0)": {"lt_", "or_", "any_", "gt_"}, "g(a<b, c>(d))": {"lt_", "gt_"},
            "x.list<2 || 3>(0)": {"getattr_", "lt_", "or_", "any_", "gt_"},
            "let f = 1\nf<2 || 3>(0)": {"lt_", "or_", "any_", "gt_"},
            "for f, a in b { g(f<2, 3>(0)) }": {"lt_", "gt_"}, "f<a || b>()": {"or_", "any_"},
            "f<g<=2>()": {"le_"}, "(a<b) == (c>d)": {"lt_", "eq_", "gt_"},
            "f<N + 1>()": {"add_"}, "fn f<const N: i64 = M * 2>() -> list<list<i64, N - 1>, N>": {"mul_", "sub_"},
            "f<-1>()": {"neg_"}, "inner<outer<N // 2>>()": {"floordiv_"},
            "next.rows[0].qty = 1": {"getattr_", "getitem_", "setattr_", "setitem_"},
            "next.rows[0] = v": {"getattr_", "getitem_", "setattr_", "setitem_"},
            "next[i[0]].qty += v": {"getattr_", "getitem_", "setattr_", "setitem_", "iadd_", "add_"},
            "a[0][1] = v": {"getitem_", "setitem_"}, "a = b[0].c": {"getattr_", "getitem_"},
            "let x: a.T = b": {"getattr_"}, "a[0] == b": {"getitem_", "eq_"},
            "f({quote\n    .name: bid})": {"getattr_", "make_dict_"}, "f({\n    a: 1,\n    b: 2,\n})": {"make_dict_"},
            "f({a +\n    b: c})": {"add_", "make_dict_"},
            "a\n    .name": {"getattr_"}, "a \\\n  + b": {"add_"},
            "fn f<T>(x: T) -> T requires T in {i64, str} => x + x": {"add_"},
            "fn f<T>(x: T) -> T requires T in struct {\n    return x + x\n}": {"add_"},
            "fn f<T>(x: T) -> T\n    requires g(T) -> T &&\n        T != i64\n{\n    return x * x\n}": {"mul_"},
            "fn f<...A>(a: ...A) requires each k in arg_keys(A) { A[k] == i64 } { return a % 2 }": {"mod_"},
            "native fn f<T>(x: T) requires T == i64\nfn g(x: i64) -> i64 => x / 2": {"div_"},
        }.items():
            with self.subTest(code):
                self.assertEqual(sign_calls(code, self.GENERICS), names)

    def test_syntax_calls_nothing(self):
        for code in ("fn f<T, const N: i64>(x: list<list<T>, N>) -> set<T> {\n    return x\n}",
                     "struct Pair<T> {\n    left: T\n    right: T\n}", "enum Side { bid, ask }",
                     "module a.b", "use a.b::{c, d}", "for a, b in c { f(a, b) }", "g{zero: 1}(a)",
                     "fn f<\n    T,\n    N\n>(x: atomic<tuple<T, Side with key {.a}>>) -> list<T, N>",
                     "if k in arg_keys(As) { f(k) }", "for i in 0..<n { f(i) }", "[a, b]",
                     "f({:}, {,})", "f({0,}, {0: a})",
                     "fn f(a: i64) -> i64\n{\n    let b: i64 = a\n    return b\n}", "if a { let b: i64 = c }",
                     "fn f<T, ...Ts{1:*}>(x: T) -> T requires T == list<i64, 0> && g(T) -> T => x",
                     "fn f<T>(x: T) -> T requires T != i64 && !(T in {str, bool}) => x",
                     'label("a + b") # c - d'):
            with self.subTest(code):
                self.assertEqual(sign_calls(code, self.GENERICS), set())
        self.assertEqual(references('label("a + b") # c - d'), {"label"})

    def test_every_core_sign_is_known(self):
        known = set().union(*self.SIGN_FORMS.values())
        declared = {name for group, text in self.plan.sources.values() if group == "core"
                    for name, body in definitions(text)
                    if body.startswith("export operator") and name.endswith("_")}
        self.assertIn("getitem_", declared)
        self.assertEqual(declared - known, set())

    def test_constructors_reach_only_their_users(self):
        # Every core function has braces. Few write a collection of connections.
        users = self.plan.core_users({"make_set_"})
        self.assertNotIn("without_member", users)
        self.assertNotIn("add_", users)

    def test_private_helper_selects_only_its_users(self):
        text = """module core part labels
const fn inner() -> i64 => 2
const fn middle() -> i64 => inner()
export const fn outer() -> i64 => middle()
export const fn other() -> i64 => 3
"""
        selected, cases = self.select_label_programs(
            text, text.replace("=> 2", "=> 1"), {"outer": "outer()", "other": "other()"})
        self.assertIn(cases["outer"], selected)
        self.assertNotIn(cases["other"], selected)
    def test_historical_modules(self):
        source = 'MODULE_SUITES = {"retired": "core_conformance"}\nraise AssertionError'
        with patch.object(plan_changes, "git", return_value=source):
            self.assertEqual(plan_changes.historical_modules("old"), {"retired": "core_conformance"})

    @staticmethod
    def add_stream_case(root):
        output = root / streams.EXPECTATIONS
        output.parent.mkdir(parents=True)
        output.write_text('{"core_conformance::watch": {"stdout": [], "stderr": []}}')
        (output.parent / "watch.hgl").write_text("""module core_conformance
# Rules:
#     TST-1
# Status:
#     agreed
test watch { assert label() == "b" }
""")

    def select_label_programs(self, old, new, calls):
        """Select for an edit of a core part, among one program for each call in an example."""
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            core = root / "hgl/core/label.hgl"
            core.parent.mkdir(parents=True)
            core.write_text(new)
            self.add_stream_case(root)
            cases = {}
            for name, call in calls.items():
                cases[name] = Path("tests/conformance/language/accepted/programs", name, "case.hgl")
                (root / cases[name]).parent.mkdir(parents=True)
                (root / cases[name]).write_text(f"""module sample.{name}_case
/**
Mention core and label in prose.
Examples:
    ~~~hgl no-run
    assert label() == "b"
    ~~~
    ~~~hgl
    assert {call} == "core label"
    ~~~
*/
const value: i64 = 1
""")
            return Plan(root).select([("M", "hgl/core/label.hgl", old)]), cases

    def test_generic_names_follow_modules_and_imports(self):
        """Programs that compare with `<` use `lt_`. Those that apply a generic do not."""
        constant = "export const limit \\\n    : i64 = 1\n"
        generic = "export const fn limit<T>(x: T) -> bool => true\n"
        compares = "const fn probe() -> bool => {}limit<2 || 3>(0)\n"
        applies = "const fn probe() -> bool => {}limit<i64>(0)\n"
        programs = {  # The provider, what the consumer writes, and whether that compares.
            "constant": (constant, "use order.provider::{limit}\n" + compares.format(""), True),
            "constant_alias": (constant, "use order.provider as dep\n" + compares.format("dep::"), True),
            "continued": (constant, "use order.provider:: \\\n  {\n    limit\n}\n" + compares.format(""), True),
            "unknown": ("", "use order.elsewhere::{limit}\n" + compares.format(""), True),
            "hidden_prelude": ("export const ranked: i64 = 1\n", "use order.provider::{ranked}\n"
                               + compares.format("").replace("limit", "ranked"), True),
            "generic": (generic, "use order.provider::{limit}\n" + applies.format(""), False),
            "generic_alias": (generic, "use order.provider as dep\n" + applies.format("dep::"), False),
            "own": ("", generic + applies.format(""), False),
            "prelude": ("", applies.format("").replace("limit", "ranked"), False),
        }
        core = "module core part order\nexport operator lt_<T>(a: T, b: T) -> bool\nconst fn label() -> str => "
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "hgl/core").mkdir(parents=True)
            (root / "hgl/core/order.hgl").write_text(core + '"b"\n')
            (root / "hgl/core/ranked.hgl").write_text(
                "module core part ranked\nexport const fn ranked<T>(x: T) -> bool => true\n")
            self.add_stream_case(root)
            cases = {}
            for name, (provider, consumer, _) in programs.items():
                cases[name] = Path("tests/conformance/language/accepted/programs", name, "consumer.hgl")
                (root / cases[name]).parent.mkdir(parents=True)
                (root / cases[name]).write_text(
                    f"module {name}.consumer\n" + consumer.replace("order.", f"{name}."))
                (root / cases[name].with_name("provider.hgl")).write_text(
                    f"module {name}.provider\n" + provider)
            selected = Plan(root).select([("M", "hgl/core/order.hgl", core.replace("b: T", "other: T") + '"a"\n')])
        for name, (_, _, expected) in programs.items():
            with self.subTest(name):
                self.assertEqual(cases[name] in selected, expected)

    def test_literal_edit_and_code_references(self):
        for quote in ('"', '"""'):
            old = f'const fn label() -> str => {quote}a{quote}'
            self.assertNotEqual(definitions(old), definitions(old.replace("a"+quote, "b"+quote)))
        old = 'module core part labels\nconst fn label() -> str => "a"\n'
        selected, cases = self.select_label_programs(
            old, old.replace('"a"', '"b"'), {"example": "label()", "prose": '"core label"'})
        self.assertIn(streams.TEST_ROOT / "watch.hgl", selected)
        self.assertIn(cases["example"], selected)
        self.assertNotIn(cases["prose"], selected)

    def test_module_owner_absorbs_examples(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            path = Path("tests/conformance/language/rejected/programs/shared_part/second.hgl")
            (root / path).parent.mkdir(parents=True)
            (root / path).write_text((ROOT / path).read_text() + """
/**
Examples:
    ~~~hgl
    assert helper() == 1
    ~~~
*/
const fn helper() -> i64 => 1
""")
            self.add_stream_case(root)
            p = Plan(root)
            self.assertEqual([s.owner for s in p.rows({path})], ["module cold.shared_part part curves"])
            self.assertIn(path, p.steps[REJECT])

    def test_malformed_use_has_an_owner(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            path = Path("tests/conformance/language/rejected/malformed_use.hgl")
            (root / path).parent.mkdir(parents=True)
            (root / path).write_text("""module conformance.language.rejected
# expect-error(parse, "test.rejection")
# Rules:
#     TST-1
# Status:
#     agreed
use @invalid
""")
            self.add_stream_case(root)
            p = Plan(root)
            self.assertEqual([s.owner for s in p.rows({path})], ["use"])

    def test_examples_order_overloads_by_any_modules_part_name(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            program = Path("tests/conformance/language/accepted/programs/overloads")
            for filename, header in (("a.hgl", "module cold.shared part zebra"),
                                     ("z.hgl", "module cold /* header */ . shared part alpha")):
                path = root / program / filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f"""{header}
/**
Examples:
    ~~~hgl
    assert helper() == 1
    ~~~
*/
const fn helper() -> i64 => 1
""")
            self.add_stream_case(root)
            p = Plan(root)
            examples = [(s.path, s.name) for s in p.sites if s.kind == "example"]
            self.assertEqual(examples, [
                (program / "z.hgl", "cold.shared::helper#example-1"),
                (program / "a.hgl", "cold.shared::helper~2#example-1"),
            ])

    def test_shared_rejections_and_example(self):
        p = self.plan
        paths = p.expand({"conformance.language.rejected"})
        for step in (LANGUAGE, REJECT):
            command = p.command(step, paths & p.steps[step], "scratch")
            self.assertTrue(set(map(str, paths)) <= set(command))
        self.assertTrue(any(s.kind == "example" for s in p.rows(paths & p.steps[LANGUAGE])))
        self.assertTrue(all(s.kind == "rejection" for s in p.rows(paths & p.steps[REJECT])))

    def test_pack_scope(self):
        recipe = tomllib.loads((ROOT / "recipe.toml").read_text())
        steps = {step["name"]: step for step in recipe["step"]}
        selector = steps["pull-request-selection"]
        self.assertEqual(selector["on"], ["pull-request"])
        launcher = ROOT / "scripts/conformance.sh"
        self.assertTrue(os.access(launcher, os.X_OK))
        self.assertIn("artifacts/pull-request-selection/selection.json", launcher.read_text())
        path = "tests/conformance/language/accepted/programs/type_identity/reader.hgl"
        with (tempfile.TemporaryDirectory() as scratch,
              patch.object(plan_changes, "Plan", return_value=self.plan),
              patch.object(plan_changes, "report"),
              patch.object(plan_changes, "git") as git,
              patch.dict(os.environ, HGL_AI_CHANGED_ALL="0"),
              patch("builtins.print")):
            output = Path(scratch) / "selection.json"
            git.side_effect = ["a"*40 + "\n", f"A\0{path}\0"]
            plan_changes.pack(output)
            selected = set(map(Path, json.loads(output.read_text())))
            self.assertEqual(selected, self.plan.select([("A", path, None)]))
            self.assertEqual(git.call_args.args[-3:], ("a"*40, "HEAD", "--"))
            os.environ["HGL_AI_CHANGED_ALL"] = "1"
            plan_changes.pack(output)
            self.assertEqual(set(map(Path, json.loads(output.read_text()))), self.plan.sources.keys())

    def test_partial_program_fails(self):
        with tempfile.TemporaryDirectory() as scratch, patch.object(run_conformance, "Plan", return_value=self.plan):
            path = Path(scratch) / "selection.json"
            for paths in ([], ["tests/conformance/runtime/unused_nodes.hgl"]):
                path.write_text(json.dumps(paths))
                with self.assertRaises(ValueError):
                    run_conformance.run(argparse.Namespace(selection=path, step=RUNTIME))

    def test_run_output_reuses_keep(self):
        with tempfile.TemporaryDirectory() as scratch, patch.dict(os.environ, HGL_AI_BUILD_DIR=scratch), \
                patch.object(run_conformance, "Plan", return_value=self.plan), \
                patch.object(run_conformance, "check_report"), patch.object(run_conformance.sys, "platform", "linux"), \
                patch.object(run_conformance.subprocess, "run") as driver, patch.object(streams, "check") as check:
            driver.return_value.returncode = 0
            driver.return_value.stdout = ""
            check.return_value = 0
            for step in (CORE, RUNTIME):
                run_conformance.run(argparse.Namespace(selection=None, step=step, hgl="pin"))
                command = driver.call_args.args[0]
                keep, cases = check.call_args.args
                self.assertEqual(str(keep), command[command.index("--keep")+1])
                compare([s.name for s in self.plan.rows(self.plan.steps[step]) if s.kind == "output"],
                        [case.name for case in cases])
            self.assertEqual(driver.call_count, 2)
            self.assertEqual(check.call_count, 2)

    def test_macos_only_expands_the_rejection_partition(self):
        with tempfile.TemporaryDirectory() as scratch, patch.dict(os.environ, HGL_AI_BUILD_DIR=scratch), \
                patch.object(run_conformance, "Plan", return_value=self.plan), \
                patch.object(run_conformance, "check_report") as report, \
                patch.object(run_conformance.sys, "platform", "darwin"), \
                patch.object(run_conformance.subprocess, "run") as driver, \
                patch.object(streams, "check") as check:
            driver.return_value.returncode = 0
            driver.return_value.stdout = ""
            check.return_value = 0
            for step in STEPS:
                with self.subTest(step=step):
                    run_conformance.run(argparse.Namespace(selection=None, step=step, hgl="pin"))
                    command = driver.call_args.args[0]
                    sites = report.call_args.args[0]
                    if step == REJECT:
                        self.assertIn("--rejections-only", command)
                        self.assertNotIn("--target", command)
                        self.assertTrue(sites)
                        self.assertTrue(all(s.kind == "rejection" for s in sites))
                    else:
                        self.assertNotIn("--rejections-only", command)
                        self.assertIn("--target", command)
                        self.assertEqual(sites, self.plan.rows(self.plan.steps[step]))
                    driver.reset_mock()
                    report.reset_mock()

    def test_broad_and_empty(self):
        for status, name in [("M", "recipe.toml"), ("M", "scripts/new.py"), ("M", "unknown"),
                             ("D", "old.hgl"), ("R", "new.hgl"), ("M", "spec/hgl_spec")]:
            self.assertEqual(self.plan.select([(status, name, None)]), self.plan.sources.keys())
        with self.assertRaises(ValueError):
            self.plan.select([])


class Evidence(unittest.TestCase):
    def test_missing_doubled_wrong_site_or_kind(self):
        site = Site(Path("a.hgl"), 1, "executable", "a::b")
        for rows in [[], [site, site], [site._replace(line=2)], [site._replace(kind="rejection")]]:
            with self.assertRaises(ValueError):
                compare([site], rows)

    def test_report(self):
        sites = [Site(Path("a.hgl"), 3, "rejection", "a::fn", "fn fn"),
                 Site(Path("a.hgl"), 8, "executable", "a::works")]
        good = "passed rejection a.hgl:3 fn fn\npassed executable a::works\n"
        check_report(sites, good)
        for bad in ["", good * 2, good.replace(":3", ":5"), good.replace("passed", "FAILED"),
                    good.replace("works", "other"), good.replace("fn fn", "fn other"),
                    good.replace("fn fn", "const fn fn"), good.replace("a.hgl:3 fn fn", "a::fn")]:
            with self.assertRaises(ValueError):
                check_report(sites, bad)

    def test_report_with_diagnostics_and_unsupported_case(self):
        sites = [Site(Path("a.hgl"), 3, "rejection", "a::flag", "const fn flag"),
                 Site(Path("a.hgl"), 8, "executable", "a::works")]
        text = ("warning: name hides declaration\r\n"
                "passed   rejection   a.hgl:3 const fn flag\r\n"
                "not run  executable  a::works\r\n"
                "    a.hgl:8:2: the hgraph target does not write X yet\r\n")
        check_report(sites, text)
        with self.assertRaises(ValueError):
            check_report(sites, text.replace("not run", "FAILED"))

    def test_example_identity(self):
        sites = [Site(Path("a.hgl"), 3, "example", "a::fn#example-2")]
        good = "passed executable a::fn#example-2\n"
        check_report(sites, good)
        with self.assertRaises(ValueError):
            check_report(sites, good.replace("example-2", "example-1"))

    def test_gap_reason(self):
        text = ("not run executable a::works\n    a.hgl:3:2: the hgraph target does not write X yet\n"
                "executable cases: 0 passed, 0 failed, 1 not run\n")
        with tempfile.TemporaryDirectory() as scratch:
            gaps = Path(scratch) / "gaps.toml"
            gaps.write_text('X = ["a::works"]')
            check_gaps(text, gaps)
            with self.assertRaises(ValueError):
                check_gaps(text.replace("X", "Y"), gaps)


if __name__ == "__main__":
    unittest.main()
