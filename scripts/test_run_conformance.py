"""Tests of run_conformance.py. They need no compiler."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_conformance

ENTRY = {
    "file": "a.hgl",
    "function": "bad",
    "agreed": 'name, "binding.immutable"',
    "pinned": 'phase, "endpoint.argument"',
    "issue": "hgl_core#1",
}
CASE = 'fn {name}(x: i64) {{\n    # expect-error(name, "binding.immutable")\n    f(x)\n}}\n'


class RunConformance(unittest.TestCase):
    def test_only_the_named_function_changes(self):
        other = CASE.format(name="bad_too")
        text = run_conformance.substitute(CASE.format(name="bad") + other, ENTRY)
        changed = CASE.format(name="bad").replace(ENTRY["agreed"], ENTRY["pinned"])
        self.assertEqual(text, changed + other)

    def test_an_entry_without_its_case_is_an_error(self):
        for text in ("", CASE.format(name="bad").replace("name,", "phase,")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                run_conformance.substitute(text, ENTRY)

    def test_every_listed_exception_names_a_case_and_an_issue(self):
        entries = json.loads(run_conformance.EXCEPTIONS.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as scratch:
            packs = Path(scratch) / "conformance"
            shutil.copytree(run_conformance.ROOT / "tests/conformance", packs)
            run_conformance.apply(packs, entries)
        for entry in entries:
            self.assertRegex(entry["issue"], r"^[a-z_-]+#\d+$")
            self.assertNotEqual(entry["agreed"], entry["pinned"])

    def test_the_result_of_the_compiler_is_passed_on(self):
        with mock.patch.object(run_conformance.subprocess, "run") as run:
            run.return_value.returncode = 2
            self.assertEqual(run_conformance.main(["hgl", "--rejections-only"]), 2)
        command = run.call_args.args[0]
        self.assertEqual(command[:3], ["hgl", "test", "hgl"])
        self.assertEqual(command[4:], ["--rejections-only"])
        self.assertNotEqual(Path(command[3]), run_conformance.ROOT / "tests/conformance")


if __name__ == "__main__":
    unittest.main()
