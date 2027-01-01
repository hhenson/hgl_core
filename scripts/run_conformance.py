#!/usr/bin/env python3
"""Run tests/conformance with the codes that the pinned compiler is known to give.

The cases state the agreed codes. compiler_exceptions.json lists the rejections for
which the pinned compiler gives another. This runs `hgl test` on a temporary copy of
the packs with those codes in place, so an entry that no longer holds fails its case.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCEPTIONS = Path(__file__).resolve().parent / "compiler_exceptions.json"


def substitute(text, entry):
    """Replace the one agreed annotation in the body of the entry's function."""
    name = entry["function"]
    bodies = list(re.finditer(rf"(?ms)^fn {re.escape(name)}\(.*?^\}}", text))
    if len(bodies) != 1:
        raise ValueError(f"{entry['file']}: {len(bodies)} functions `{name}`, expected one")
    agreed = f"# expect-error({entry['agreed']})"
    body = bodies[0]
    if body[0].count(agreed) != 1:
        raise ValueError(f"{entry['file']}: `{name}` does not hold `{agreed}` once")
    changed = body[0].replace(agreed, f"# expect-error({entry['pinned']})")
    return text[: body.start()] + changed + text[body.end() :]


def apply(packs, entries):
    for entry in entries:
        path = packs / entry["file"]
        text = path.read_bytes().decode("utf-8")
        path.write_bytes(substitute(text, entry).encode("utf-8"))


def main(argv):
    if not argv:
        print("usage: run_conformance.py HGL [OPTIONS]", file=sys.stderr)
        return 2
    hgl, *options = argv
    entries = json.loads(EXCEPTIONS.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as scratch:
        packs = Path(scratch) / "conformance"
        shutil.copytree(ROOT / "tests/conformance", packs)
        try:
            apply(packs, entries)
        except (OSError, ValueError) as error:
            print(f"run_conformance: {error}", file=sys.stderr)
            return 1
        for entry in entries:
            print(
                f"known exception: {entry['function']} gives ({entry['pinned']}), "
                f"agreed ({entry['agreed']}): {entry['issue']}",
                flush=True,
            )
        return subprocess.run([hgl, "test", "hgl", str(packs), *options]).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
