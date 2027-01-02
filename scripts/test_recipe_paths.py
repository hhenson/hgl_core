"""A change to a file selects each build or test step that reads it."""

import unittest
from fnmatch import fnmatchcase
from pathlib import Path

try:
    import tomllib
except ImportError as error:
    raise unittest.SkipTest("tomllib needs Python 3.11") from error

ROOT = Path(__file__).resolve().parents[1]


def steps(path):
    data = tomllib.loads((ROOT / path).read_text(encoding="utf-8"))
    return {step["name"]: step for step in data["step"]}


def covers(step, path):
    """A step without `paths` runs on every change."""
    return "paths" not in step or any(fnmatchcase(path, pattern) for pattern in step["paths"])


class RecipePathsTest(unittest.TestCase):
    def test_what_selects_a_test_step_selects_the_archives_it_unpacks(self):
        producer = steps("recipe.toml")["compiler"]
        readers = {
            name: step for name, step in steps("tests.toml").items()
            if "artifacts/compiler/" in step["run"]
        }
        self.assertTrue(readers)
        for name, step in readers.items():
            self.assertTrue("paths" in step or "paths" not in producer, name)
            for path in step.get("paths", []):
                with self.subTest(step=name, path=path):
                    self.assertTrue(covers(producer, path))

    def test_collection_work_step_covers_its_script(self):
        script = "scripts/check_collection_work.py"
        runners = [step for step in steps("tests.toml").values() if script in step["run"]]
        self.assertEqual(len(runners), 1)
        self.assertTrue(covers(runners[0], script))

    def test_open_call_gate_names_the_built_compiler(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("scripts/check_open_calls.py toolchain/bin/hgl", readme)

    def test_script_tests_run_on_what_they_read(self):
        step = steps("recipe.toml")["script-tests"]
        for path in ("hgl/core/core.hgl", "spec/mapping.md", "recipe.toml", "tests.toml", "README.md"):
            with self.subTest(path=path):
                self.assertTrue(covers(step, path))


if __name__ == "__main__":
    unittest.main()
