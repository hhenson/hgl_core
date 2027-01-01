"""A change to a file selects each step that reads it, in both recipes."""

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

    def test_both_recipes_measure_collection_work(self):
        script = "scripts/check_collection_work.py"
        for path in ("tests.toml", "recipes/hgl_core.toml"):
            with self.subTest(recipe=path):
                runners = [step for step in steps(path).values() if script in step["run"]]
                self.assertEqual(len(runners), 1)
                self.assertTrue(covers(runners[0], script))

    def test_both_recipes_run_the_script_tests_on_what_they_read(self):
        for recipe in ("recipe.toml", "recipes/hgl_core.toml"):
            step = steps(recipe)["script-tests"]
            for path in (
                "hgl/core/core.hgl", "spec/mapping.md", "recipe.toml", "tests.toml",
                "recipes/hgl_core.toml",
            ):
                with self.subTest(recipe=recipe, path=path):
                    self.assertTrue(covers(step, path))


if __name__ == "__main__":
    unittest.main()
