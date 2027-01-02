"""Copy hgl/ and tests/ to a new DIR with the codes that the pinned compiler is known to give.

With a COMMAND, run it in the copy and count its passes, the known exceptions apart.

The cases state the agreed codes. compiler_exceptions.json lists the rejections for
which the pinned compiler gives another. In the copy an entry that no longer holds
fails its case.
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import check_conformance as mapping

ROOT = Path(__file__).resolve().parents[1]


def load():
    return json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))


def substitute(text, entry):
    """Replace the one agreed annotation in the body of the entry's function."""
    name = entry["function"]
    bodies = [d for d in mapping.declarations(text, mapping.blank_noncode(text))
              if d.kind.endswith("fn") and d.name == name]
    if len(bodies) != 1:
        raise ValueError(f"{entry['file']}: {len(bodies)} functions `{name}`, expected one")
    agreed = f"# expect-error({entry['agreed']})"
    start, end = bodies[0].start, bodies[0].end
    # TST-12: only a standalone line comment in code state is an annotation.
    pattern = re.compile(rf"(?m)^[ \t]*({re.escape(agreed)})[ \t]*\r?$")
    found = [m for m in pattern.finditer(text, start, end)
             if mapping.blank_noncode(text[start:m.start(1)] + "x").endswith("x")]
    if len(found) != 1:
        raise ValueError(f"{entry['file']}: `{name}` does not hold `{agreed}` once")
    return (text[:found[0].start(1)] + f"# expect-error({entry['pinned']})"
            + text[found[0].end(1):])


def overlay(root, tree):
    for name in ("hgl", "tests"):
        if tree.resolve().is_relative_to((root / name).resolve()):
            raise ValueError(f"{tree}: the copy would hold itself, choose a directory outside {name}/")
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


def summary(step, text):
    """Tell the passes that rest on the list from the others in the compiler's output."""
    passed = re.findall(r"(?m)^passed[ \t]+(?:rejection|executable)[ \t]+([^\r\n]+)", text)
    # A rejected function is reported as `path:line kind name`.
    owners = [re.fullmatch(r"(.+?):\d+ .*\bfn (\w+)\s*", name) for name in passed]
    listed = {(e["file"], e["function"]) for e in load()}
    known = sum(m is not None and m.groups() in listed for m in owners)
    return f"{step}: {len(passed)} passed, of them {known} known exceptions"


def main(tree, command):
    overlay(ROOT, tree)
    if not command:
        return 0
    lines = []
    with subprocess.Popen(command, cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace") as run:
        for line in run.stdout:
            print(line, end="", flush=True)
            lines.append(line)
    print(summary(tree.name, "".join(lines)), flush=True)
    return 128 - run.returncode if run.returncode < 0 else run.returncode


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: compiler_exceptions.py DIR [COMMAND...]")
    sys.exit(main(Path(sys.argv[1]), sys.argv[2:]))
