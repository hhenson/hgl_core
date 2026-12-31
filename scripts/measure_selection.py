"""One-off farm comparison for the shared accepted module on the same tree as the full run."""

import argparse
import json
import os
import tempfile
from pathlib import Path

from conformance_plan import CPP, Plan
from run_conformance import run


plan = Plan(Path("."))
path = "tests/conformance/language/accepted/documentation_comments.hgl"
selected = plan.select([("M", path, None)])
if not selected < plan.steps[CPP]:
    raise ValueError("expected a focused portable C++ selection")
print(f"Focused change to {path} selects {len(selected)} files and {len(plan.rows(selected))} cases")
with tempfile.TemporaryDirectory(dir=os.environ["HGL_AI_BUILD_DIR"]) as scratch:
    selection = Path(scratch) / "selection.json"
    selection.write_text(json.dumps(sorted(map(str, selected))), encoding="utf-8")
    run(argparse.Namespace(step=CPP, selection=selection, hgl="toolchain/bin/hgl"))
