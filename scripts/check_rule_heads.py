#!/usr/bin/env python3
"""Check that every rule head uses the one written form of WRITE-3.

The form is a list item that opens with the bold rule ID and its period:

    - **WRITE-3.** Give each semantic obligation ...

Any bold span that begins with a rule ID is a rule head, wherever it is
written. The check fails when the span is not exactly the ID and its period,
or when the span does not open a `- **ID.**` list item. So these fail:

    - **WRITE-3. A title.** ...
    - **WRITE-3 — A title.** ...
    - **WRITE-3** ...
    **WRITE-3.** ...                     (not a list item)

Fenced code blocks are skipped. Paths are Markdown files or directories
searched recursively; with no path, the repository's `spec` directory is
checked. Exit 0 when every head has the form, 1 when one does not, 2 when a
path cannot be read.
"""

import re
import sys
from pathlib import Path

RULE_ID = r"[A-Z][A-Z0-9]*-\d+"
BOLD = re.compile(r"\*\*(.*?)\*\*")
BOLD_ID = re.compile(rf"({RULE_ID})(?![A-Za-z0-9-])")
FENCE = re.compile(r"^\s*(```|~~~)")
SPEC = Path(__file__).resolve().parent.parent / "spec"


def markdown_files(paths):
    """Yield the Markdown files named by files and directories in `paths`."""
    for path in paths:
        path = Path(path)
        if path.is_dir():
            yield from sorted(path.rglob("*.md"))
        elif path.is_file():
            yield path
        else:
            raise FileNotFoundError(f"no such file or directory: {path}")


def violations(text):
    """Yield (line number, message) for each rule head outside the one form."""
    in_fence = False
    for number, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for match in BOLD.finditer(line):
            span = match.group(1)
            id_match = BOLD_ID.match(span)
            if id_match is None:
                continue
            rule = id_match.group(1)
            if span != f"{rule}.":
                yield number, (
                    f"bold rule ID {rule} is written **{span}**; "
                    f"the one form is '- **{rule}.** text'"
                )
            elif match.start() != 2 or not line.startswith(f"- **{rule}.**"):
                yield number, (
                    f"rule {rule} does not open a '- **{rule}.**' list item"
                )


def main(argv):
    paths = [Path(path) for path in argv] if argv else [SPEC]
    try:
        documents = [
            (file, file.read_text(encoding="utf-8"))
            for file in markdown_files(paths)
        ]
    except (OSError, UnicodeError) as error:
        print(f"check_rule_heads: {error}", file=sys.stderr)
        return 2
    found = 0
    for file, text in documents:
        for number, message in violations(text):
            print(f"{file}:{number}: {message}")
            found += 1
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
