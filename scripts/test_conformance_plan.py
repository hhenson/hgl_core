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
from conformance_plan import CORE, CPP, REJECT, STEPS, Plan, Site, compare, definitions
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
        self.assertTrue(selected <= p.steps[CPP])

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

    def test_core_edits_select_syntax_and_eval_users(self):
        cases = (
            ("hgl/core/collections.hgl", "impl const fn sub_",
             "tests/core_conformance/remove_does_nothing.hgl"),
            ("hgl/core/collections.hgl", "const fn without_member",
             "tests/core_conformance/remove_does_nothing.hgl"),
            ("hgl/core/tolerance.hgl", "impl const fn parts_within",
             "tests/core_conformance/tolerance_in_values.hgl"),
            ("hgl/core/core.hgl", "fn record",
             "tests/core_conformance/store_put_does_nothing.hgl"),
        )
        for filename, declaration, test in cases:
            with self.subTest(declaration=declaration):
                old = (ROOT / filename).read_text(encoding="utf-8")
                self.assertIn(declaration, old)
                changed = old.replace(declaration, declaration + " ", 1)
                selected = self.plan.select([("M", filename, changed)])
                self.assertIn(Path(test), selected)
                core_tests = {p for p in self.plan.sources if p.is_relative_to(streams.TEST_ROOT)}
                self.assertTrue(core_tests <= selected)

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
        for step in (CPP, REJECT):
            command = p.command(step, paths & p.steps[step], "scratch")
            self.assertTrue(set(map(str, paths)) <= set(command))
        self.assertTrue(any(s.kind == "example" for s in p.rows(paths & p.steps[CPP])))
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
                    run_conformance.run(argparse.Namespace(selection=path, step=CPP))

    def test_run_output_reuses_keep(self):
        with tempfile.TemporaryDirectory() as scratch, patch.dict(os.environ, HGL_AI_BUILD_DIR=scratch), \
                patch.object(run_conformance, "Plan", return_value=self.plan), \
                patch.object(run_conformance, "check_report"), patch.object(run_conformance.sys, "platform", "linux"), \
                patch.object(run_conformance.subprocess, "run") as driver, patch.object(streams, "check") as check:
            driver.return_value.returncode = 0
            driver.return_value.stdout = ""
            check.return_value = 0
            for step in (CORE, CPP):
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
