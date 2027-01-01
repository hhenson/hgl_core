"""Tests of the list of compiler exceptions. They need no compiler."""

import argparse
import contextlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import compiler_exceptions
import run_conformance
from conformance_plan import REJECT, Plan

ROOT = Path(__file__).resolve().parents[1]
ENTRY = {
    "file": "a.hgl",
    "function": "bad",
    "agreed": 'name, "binding.immutable"',
    "pinned": 'phase, "endpoint.argument"',
    "issue": "hgl_core#1",
}
CASE = 'fn {name}(x: i64) {{\n    # expect-error(name, "binding.immutable")\n    f(x)\n}}\n'


class CompilerExceptions(unittest.TestCase):
    def test_only_the_named_function_changes(self):
        other = CASE.format(name="bad_too")
        text = compiler_exceptions.substitute(CASE.format(name="bad") + other, ENTRY)
        changed = CASE.format(name="bad").replace(ENTRY["agreed"], ENTRY["pinned"])
        self.assertEqual(text, changed + other)

    def test_an_entry_without_its_case_is_an_error(self):
        for text in ("", CASE.format(name="bad").replace("name,", "phase,")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                compiler_exceptions.substitute(text, ENTRY)

    def test_every_entry_names_an_issue(self):
        for entry in compiler_exceptions.load():
            self.assertRegex(entry["issue"], r"^[a-z_-]+#\d+$")
            self.assertNotEqual(entry["agreed"], entry["pinned"])

    def test_a_copy_needs_a_new_directory(self):
        with tempfile.TemporaryDirectory() as scratch:
            stale = Path(scratch) / "tests/gone.hgl"
            stale.parent.mkdir()
            stale.touch()
            with self.assertRaises(FileExistsError):
                compiler_exceptions.overlay(ROOT, Path(scratch))

    def test_the_compiler_is_found_by_name_and_by_path(self):
        script = '#!/bin/sh\n[ -f tests/conformance/README.md ] && echo "ran in $PWD"\n'
        with tempfile.TemporaryDirectory() as scratch:
            program = Path(scratch) / "bin/hgl"
            program.parent.mkdir()
            program.write_text(script)
            program.chmod(0o755)
            path = f"{program.parent}{os.pathsep}{os.environ['PATH']}"
            # `hgl` is also the source directory of the checkout.
            for cwd, name in ((ROOT, "hgl"), (Path(scratch), "bin/hgl")):
                with (self.subTest(name=name), contextlib.chdir(cwd),
                      patch.dict(os.environ, HGL_AI_BUILD_DIR=scratch, PATH=path),
                      patch.object(run_conformance, "Plan", return_value=Plan(ROOT)),
                      patch.object(run_conformance, "check_report") as report):
                    run_conformance.run(argparse.Namespace(selection=None, step=REJECT, hgl=name))
                    self.assertRegex(report.call_args.args[1], r"^ran in .*/tree\n$")

    def test_the_compiler_reads_the_listed_codes_at_the_same_lines(self):
        entries = compiler_exceptions.load()
        before = {e["file"]: (ROOT / e["file"]).read_bytes() for e in entries}
        plan = Plan(ROOT)

        def driver(command, *, cwd, **_):
            for file, source in before.items():
                self.assertIn(file, command)
                changed = (cwd / file).read_bytes()
                self.assertEqual(len(changed.splitlines()), len(source.splitlines()))
                pinned = sum(a != b for a, b in zip(source.splitlines(), changed.splitlines()))
                self.assertEqual(pinned, sum(e["file"] == file for e in entries))
            return argparse.Namespace(returncode=0, stdout="")

        with (tempfile.TemporaryDirectory() as scratch,
              patch.dict(os.environ, HGL_AI_BUILD_DIR=scratch),
              patch.object(run_conformance, "Plan", return_value=plan),
              patch.object(run_conformance, "check_report"),
              patch.object(run_conformance.subprocess, "run", side_effect=driver) as run):
            run_conformance.run(argparse.Namespace(selection=None, step=REJECT, hgl="hgl"))
        run.assert_called_once()
        self.assertEqual(before, {file: (ROOT / file).read_bytes() for file in before})


if __name__ == "__main__":
    unittest.main()
