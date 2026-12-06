#!/usr/bin/env python3
"""Check that every rule head uses the one written form of WRITE-3.

The form is a list item that opens with the bold rule ID and its period,
followed by a space and the rule's text:

    - **WRITE-3.** Give each semantic obligation ...

Any bold span that begins with a rule ID is a rule head, wherever it is
written. The check fails when the span is not exactly the ID and its period,
or when it does not open a `- **ID.** ` list item with text after it. So these
fail:

    - **WRITE-3. A title.** ...
    - **WRITE-3 — A title.** ...
    - **WRITE-3** ...
    - **WRITE-3.**
    - **WRITE-3.**No space ...
    **WRITE-3.** ...                     (not a list item)

Inline code spans and fenced code blocks are not rule heads and are ignored.
Paths are Markdown files or directories searched recursively; with no path,
the repository's `spec` directory is checked. Exit 0 when every head has the
form, 1 when one does not, 2 when a path cannot be read.
"""

import re
import sys
from pathlib import Path

RULE_ID = r"[A-Z]+-\d+"
BOLD = re.compile(r"\*\*(.*?)\*\*")
BOLD_ID = re.compile(rf"({RULE_ID})(?![A-Za-z0-9-])")
HEAD = re.compile(rf"- \*\*{RULE_ID}\.\*\* \S")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
SPEC = Path(__file__).resolve().parent.parent / "spec"


def mask_code_spans(line):
    """Blank the characters of each inline code span, keeping positions.

    A code span opens with a run of backticks and closes with the next run of
    exactly the same length.
    """
    chars = list(line)
    index = 0
    while index < len(line):
        if line[index] != "`":
            index += 1
            continue
        end = index
        while end < len(line) and line[end] == "`":
            end += 1
        length = end - index
        close = end
        while close < len(line):
            if line[close] != "`":
                close += 1
                continue
            stop = close
            while stop < len(line) and line[stop] == "`":
                stop += 1
            if stop - close == length:
                break
            close = stop
        else:
            # An unmatched backtick run is literal text.
            index = end
            continue
        for position in range(index, close + length):
            chars[position] = " "
        index = close + length
    return "".join(chars)


def is_fence_close(line, fence):
    """Whether `line` closes the open fence: same character, at least as long."""
    char, length = fence
    return re.fullmatch(rf"\s*{re.escape(char)}{{{length},}}\s*", line) is not None


def violations(text):
    """Yield (line number, message) for each rule head outside the one form."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        if fence is not None:
            if is_fence_close(line, fence):
                fence = None
            continue
        opener = FENCE.match(line)
        if opener:
            run = opener.group(1)
            info = opener.group(2)
            # A backtick fence's info string may not contain a backtick, so
            # the line is inline code, not a fence.
            if not (run[0] == "`" and "`" in info):
                fence = (run[0], len(run))
                continue
        for match in BOLD.finditer(mask_code_spans(line)):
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
            elif not HEAD.match(line) or match.start() != 2:
                yield number, (
                    f"rule {rule} does not begin a '- **{rule}.** text' "
                    f"list item"
                )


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
