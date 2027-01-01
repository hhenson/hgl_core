"""Copy hgl/ and tests/ to a new DIR with the codes that the pinned compiler is known to give.

The cases state the agreed codes. compiler_exceptions.json lists the rejections for
which the pinned compiler gives another. In the copy an entry that no longer holds
fails its case.
"""

import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load():
    return json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))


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


def overlay(root, tree):
    # Files left from an earlier copy would be compiled too.
    tree.mkdir(parents=True)
    for name in ("hgl", "tests"):
        shutil.copytree(root / name, tree / name)
    for entry in load():
        path = tree / entry["file"]
        text = path.read_bytes().decode("utf-8")
        path.write_bytes(substitute(text, entry).encode("utf-8"))
        print(f"known exception: {entry['function']} gives ({entry['pinned']}), "
              f"agreed ({entry['agreed']}): {entry['issue']}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: compiler_exceptions.py DIR")
    overlay(ROOT, Path(sys.argv[1]))
