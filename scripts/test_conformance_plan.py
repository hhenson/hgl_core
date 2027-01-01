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
from conformance_plan import (CORE, IMPLICIT, LANGUAGE, REJECT, RUNTIME, STEPS, Plan, Site, compare,
                              definitions, uses)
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
            self.assertLessEqual(set(names.split()), uses(code), code)
        known = {name for names in calls.values() for name in names.split()}
        self.assertLessEqual(set().union(*(names for _, names in IMPLICIT)), known)
        # A core operator named as these are is one of them. The setters and compound
        # identities have no core declaration yet, and the other names must have one.
        core = {name for group, text in self.plan.sources.values() if group == "core"
                for name, _ in definitions(text)}
        self.assertLessEqual({name for name in core if name.endswith("_")}, known)
        self.assertLessEqual({name for name in known if not name.endswith("_")}, core)
        self.assertFalse(uses('fn f() -> str => "a[0] + b"') & {"sub_", "gt_", "getitem_", "add_"})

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

    def test_literal_edit_and_code_references(self):
        for quote in ('"', '"""'):
            old = f'const fn label() -> str => {quote}a{quote}'
            self.assertNotEqual(definitions(old), definitions(old.replace("a"+quote, "b"+quote)))
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            core = root / "hgl/core/label.hgl"
            core.parent.mkdir(parents=True)
            old = 'module core part labels\nconst fn label() -> str => "a"\n'
            core.write_text(old.replace('"a"', '"b"'))
            self.add_stream_case(root)
            base = root / "tests/conformance/language/accepted/programs"
            for group, call in [("example", "label()"), ("prose", '"core label"')]:
                folder = base / group
                folder.mkdir(parents=True)
                (folder / "case.hgl").write_text(f"""module sample.{group}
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
            p = Plan(root)
            selected = p.select([("M", "hgl/core/label.hgl", old)])
            self.assertIn(streams.TEST_ROOT / "watch.hgl", selected)
            self.assertIn((base / "example/case.hgl").relative_to(root), selected)
            self.assertNotIn((base / "prose/case.hgl").relative_to(root), selected)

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
