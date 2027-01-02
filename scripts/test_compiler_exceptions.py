"""Tests of the list of compiler exceptions. They need no compiler."""

import argparse
import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

import compiler_exceptions
import run_conformance
from conformance_plan import CPP, REJECT, Plan

ROOT = Path(__file__).resolve().parents[1]
ENTRY = {
    "file": "a.hgl",
    "function": "bad",
    "agreed": 'name, "binding.immutable"',
    "pinned": 'phase, "endpoint.argument"',
    "issue": "hgl_core#1",
}
CASE = 'fn {name}(x: i64) {{\n    # expect-error(name, "binding.immutable")\n    f(x)\n}}\n'
DOC = "# Rules:\n#     AAA-1\n# Status:\n#     agreed\n"
PROGRAM = "tests/conformance/language/rejected/programs/mixed/main.hgl"


class CompilerExceptions(unittest.TestCase):
    def test_only_the_named_function_changes(self):
        other = CASE.format(name="bad_too")
        text = compiler_exceptions.substitute(CASE.format(name="bad") + other, ENTRY)
        changed = CASE.format(name="bad").replace(ENTRY["agreed"], ENTRY["pinned"])
        self.assertEqual(text, changed + other)

    def test_the_next_function_stays_when_the_named_one_is_on_one_line(self):
        other = CASE.format(name="bad_too")
        with self.assertRaises(ValueError):
            compiler_exceptions.substitute("fn bad(x: i64) { f(x) }\n" + other, ENTRY)
        brace = 'fn bad(x: i64) { f("}")\n    # expect-error({})\n    f(x) }\n'
        text = brace.replace("({})", f"({ENTRY['agreed']})") + other
        self.assertEqual(compiler_exceptions.substitute(text, ENTRY),
                         brace.replace("({})", f"({ENTRY['pinned']})") + other)

    def test_an_entry_without_its_case_is_an_error(self):
        for text in ("", CASE.format(name="bad").replace("name,", "phase,")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                compiler_exceptions.substitute(text, ENTRY)

    def test_only_a_standalone_line_comment_is_an_annotation(self):
        agreed = f"# expect-error({ENTRY['agreed']})"
        pinned = f"# expect-error({ENTRY['pinned']})"
        for other in (f'    let t = """\n    {agreed}\n    """\n',
                      f"    /*\n    {agreed}\n    */\n",
                      f"    # as in {agreed}\n",
                      f"    f() {agreed}\n",
                      f"    /* c */ {agreed}\n",
                      f"    {agreed} # note\n"):
            with self.subTest(other=other):
                start = "fn bad() {\n" + other
                with self.assertRaises(ValueError):
                    compiler_exceptions.substitute(start + "}\n", ENTRY)
                text = start + f"    {agreed}\n    f()\n}}\n"
                self.assertEqual(compiler_exceptions.substitute(text, ENTRY),
                                 start + f"    {pinned}\n    f()\n}}\n")

    def synthetic_repo(self, root, entries):
        """A small checkout with its own compiler_exceptions.json for subprocess tests."""
        scripts = root / "scripts"
        scripts.mkdir(parents=True)
        for name in ("compiler_exceptions.py", "check_conformance.py"):
            shutil.copy2(ROOT / "scripts" / name, scripts / name)
        (scripts / "compiler_exceptions.json").write_text(
            json.dumps(entries), encoding="utf-8")
        (root / "hgl").mkdir()
        source = root / "tests/a.hgl"
        source.parent.mkdir(parents=True)
        source.write_text(CASE.format(name="bad") + CASE.format(name="bad_too"), encoding="utf-8")
        return root

    def test_the_recipe_steps_count_the_known_exceptions_that_passed(self):
        recipe = tomllib.loads((ROOT / "recipes/hgl_core.toml").read_text(encoding="utf-8"))
        runs = {step["name"]: step["run"] for step in recipe["step"]}
        entries = [
            {**ENTRY, "file": "tests/a.hgl", "function": "bad"},
            {**ENTRY, "file": "tests/a.hgl", "function": "bad_too"},
        ]
        rows = [f"passed   rejection   {e['file']}:{n} fn {e['function']}"
                for n, e in enumerate(entries, 1)]
        others = ["passed   rejection   tests/other.hgl:1 fn ok", "passed   executable   m::works"]
        scenarios = [
            (entries, rows, 0, 2),
            # A listed case that fails is no pass.
            (entries, [rows[0].replace("passed", "FAILED", 1), *rows[1:]], 1, 1),
            ([], [], 0, 0),
        ]
        for step in (REJECT, CPP):
            for listed_entries, listed_rows, code, known in scenarios:
                with (self.subTest(step=step, entries=len(listed_entries), code=code),
                      tempfile.TemporaryDirectory() as scratch):
                    root = Path(scratch)
                    repo = self.synthetic_repo(root / "repo", listed_entries)
                    build = root / "build"
                    build.mkdir()
                    (build / "hgl-sdk.txt").touch()
                    (build / "rows").write_text("\n".join(others + listed_rows) + "\n")
                    hgl = build / "hgl"
                    hgl.write_text('#!/bin/sh\necho "ran in $PWD: $*"\n'
                                   f'cat "$HGL_AI_BUILD_DIR/rows"\nexit {code}\n')
                    hgl.chmod(0o755)
                    (build / "hgl-core-compiler.env").write_text(
                        f"HGL_BIN={hgl}\nHGL_HGRAPH_SDK={build}\n")
                    done = subprocess.run(
                        ["/bin/sh", "-c", runs[step]], cwd=repo, text=True,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        env={**os.environ, "HGL_AI_BUILD_DIR": str(build),
                             "HGL_SDK_HGRAPH_DEPS": str(build)})
                    self.assertEqual(done.returncode, code, done.stdout)
                    self.assertRegex(done.stdout,
                                     rf"(?m)^ran in .*/{step}: test hgl tests/conformance ")
                    self.assertEqual(
                        done.stdout.splitlines()[-1],
                        f"{step}: {known + 2} passed, of them {known} known exceptions")

    def test_a_signalled_compiler_reports_the_shell_signal_status(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            repo = self.synthetic_repo(root / "repo", [])
            done = subprocess.run(
                [sys.executable, "-B", "scripts/compiler_exceptions.py", str(root / "tree"),
                 sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"],
                cwd=repo, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(done.returncode, 128 + signal.SIGTERM, done.stdout)

    def test_every_entry_names_an_issue(self):
        for entry in compiler_exceptions.load():
            self.assertRegex(entry["issue"], r"^[a-z_-]+#\d+$")
            self.assertNotEqual(entry["agreed"], entry["pinned"])
            text = (ROOT / entry["file"]).read_text(encoding="utf-8")
            self.assertNotEqual(compiler_exceptions.substitute(text, entry), text)

    def test_a_copy_needs_a_new_directory(self):
        with tempfile.TemporaryDirectory() as scratch:
            stale = Path(scratch) / "tests/gone.hgl"
            stale.parent.mkdir()
            stale.touch()
            with self.assertRaises(FileExistsError):
                compiler_exceptions.overlay(ROOT, Path(scratch))

    def test_a_copy_cannot_hold_itself(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            for name in ("hgl", "tests"):
                (root / name / "deep").mkdir(parents=True)
                (root / f"link-{name}").symlink_to(root / name, target_is_directory=True)
                for target in (f"{name}/new", f"{name}/deep/a/b", f"link-{name}/new",
                               f"out/../{name}/new"):
                    with self.subTest(target=target), self.assertRaisesRegex(ValueError, "itself"):
                        compiler_exceptions.overlay(root, root / target)
                self.assertEqual([p.name for p in (root / name).iterdir()], ["deep"])
            with patch.object(compiler_exceptions, "load", return_value=[]):
                compiler_exceptions.overlay(root, root / "tests-copy")
            self.assertTrue((root / "tests-copy/hgl/deep").is_dir())

    def test_the_compiler_is_found_by_name_and_by_path(self):
        script = f'#!/bin/sh\n[ -f {PROGRAM} ] && echo "ran in $PWD"\n'
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            repo = root / "repo"
            self.checkout(repo)
            rejected = repo / "tests/conformance/language/rejected/only.hgl"
            rejected.parent.mkdir(parents=True, exist_ok=True)
            rejected.write_text("module conformance.language.rejected\n" + DOC
                                + CASE.format(name="bad"), encoding="utf-8")
            program = root / "bin/hgl"
            program.parent.mkdir()
            program.write_text(script)
            program.chmod(0o755)
            path = f"{program.parent}{os.pathsep}{os.environ['PATH']}"
            entry = {**ENTRY, "file": "tests/conformance/language/rejected/only.hgl"}
            # `hgl` is also the source directory of the checkout.
            for cwd, name in ((repo, "hgl"), (root, "bin/hgl")):
                with (self.subTest(name=name), contextlib.chdir(cwd),
                      patch.dict(os.environ, HGL_AI_BUILD_DIR=scratch, PATH=path),
                      patch.object(compiler_exceptions, "load", return_value=[entry]),
                      patch.object(run_conformance, "Plan", return_value=Plan(repo)),
                      patch.object(run_conformance, "check_report") as report):
                    run_conformance.run(argparse.Namespace(selection=None, step=REJECT, hgl=name))
                    self.assertRegex(report.call_args.args[1], r"^ran in .*/tree\n$")

    def checkout(self, root):
        """A checkout of two rejected functions in a program that also runs a test."""
        streams = root / "tests/core_conformance"
        streams.mkdir(parents=True)
        (root / "hgl").mkdir()
        (streams / "run_output.json").write_text(
            '{"core_conformance::watch": {"stdout": [], "stderr": []}}')
        (streams / "watch.hgl").write_text("module core_conformance\n" + DOC + "test watch { f() }\n")
        source = root / PROGRAM
        source.parent.mkdir(parents=True)
        source.write_text("module mixed\n" + DOC + CASE.format(name="bad") + "\n"
                          + DOC + CASE.format(name="bad_too") + "\n" + DOC + "test works { f() }\n")
        return source

    def conformance(self, root, entries, build):
        """Run the step over `checkout` with a compiler that passes each case."""
        plan = Plan(root)
        rows = [f"passed rejection {s.path}:{s.line} {s.owner}" if s.owner else
                f"passed executable {s.name}" for s in plan.rows(plan.steps[CPP])]
        seen = []

        def driver(command, *, cwd, **_):
            seen.append((command, cwd, ((cwd or root) / PROGRAM).read_text()))
            return argparse.Namespace(returncode=0, stdout="\n".join(rows) + "\n")

        with (patch.dict(os.environ, HGL_AI_BUILD_DIR=build),
              patch.object(run_conformance, "Plan", return_value=plan),
              patch.object(run_conformance.sys, "platform", "linux"),
              patch.object(compiler_exceptions, "load", return_value=entries),
              patch.object(run_conformance.subprocess, "run", side_effect=driver),
              contextlib.redirect_stdout(io.StringIO()) as out):
            run_conformance.run(argparse.Namespace(selection=None, step=CPP, hgl="hgl"))
        self.assertEqual(len(seen), 1)
        return *seen[0], out.getvalue()

    def test_the_compiler_reads_the_listed_code_and_its_pass_is_told_apart(self):
        with tempfile.TemporaryDirectory() as scratch:
            source = self.checkout(Path(scratch))
            before = source.read_text()
            entry = {**ENTRY, "file": PROGRAM}
            command, cwd, text, out = self.conformance(Path(scratch), [entry], scratch)
            self.assertIn(PROGRAM, command)
            self.assertIsNotNone(cwd)
            self.assertEqual(text, before.replace(ENTRY["agreed"], ENTRY["pinned"], 1))
            self.assertEqual(source.read_text(), before)
            self.assertIn(f"{CPP}: 3 passed, of them 1 known exceptions\n", out)

    def test_an_empty_list_runs_the_checkout_itself(self):
        with tempfile.TemporaryDirectory() as scratch:
            source = self.checkout(Path(scratch))
            _, cwd, text, out = self.conformance(Path(scratch), [], scratch)
            self.assertIsNone(cwd)
            self.assertEqual(text, source.read_text())
            self.assertIn(f"{CPP}: 3 passed, of them 0 known exceptions\n", out)

    def test_a_relative_build_directory_is_one_folder_for_all(self):
        with tempfile.TemporaryDirectory() as scratch:
            self.checkout(Path(scratch))
            (Path(scratch) / "build").mkdir()
            temporary = tempfile.TemporaryDirectory
            with (contextlib.chdir(scratch),
                  patch.object(run_conformance.tempfile, "TemporaryDirectory",
                               side_effect=temporary) as made):
                command, cwd, _, _ = self.conformance(
                    Path(scratch), [{**ENTRY, "file": PROGRAM}], "build")
            # Python before 3.12 gives a relative directory back as it was asked for.
            self.assertTrue(made.call_args.kwargs["dir"].is_absolute())
            keep = Path(command[command.index("--keep") + 1])
            self.assertTrue(keep.is_absolute())
            self.assertEqual(keep.parent, cwd.parent)


if __name__ == "__main__":
    unittest.main()
