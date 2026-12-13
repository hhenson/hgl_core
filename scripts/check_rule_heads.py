#!/usr/bin/env python3
"""Check that every rule head is the one form the compiler reads.

The compiler's rule table (`rules_defined` in hgl-compiler's
crates/hgl_cli/tests/rule_table.rs) reads raw lines: a rule head is a line
that starts `- **` and whose text before `.**` is the ID. It knows no
Markdown structure. This check is measured against that reader, so the two
cannot disagree about which lines define a rule.

Four line-by-line checks on the raw text:

A. A strong delimiter (two or more of `*` or `_`, or `<b>`, `<strong>`)
   directly before a token shaped like a rule ID: the line must be exactly
   `- **ID.** text` from column 0, and that head must be the line's only such
   place.
B. A list item, at any indent and with any marker, whose first word is shaped
   like a rule ID: the line must be exactly that head form.
C. The ID must be one the compiler's rule_parts takes: a family of ASCII
   capitals, ASCII digits, and a number that fits u32.
D. No rule ID may have two heads across the files checked.

Markdown is not interpreted, so a malformed head inside a fence, a code span
or any other unusual construct is reported: the compiler reads it too. An
example of a head writes the placeholder `ID`, which is shaped like no rule ID.

Paths are Markdown files or directories searched recursively; with no path,
the repository's `spec` directory is checked. A nested repository (a directory
with `.git`) descends only into its `spec` subdirectory, if it has one. Exit 0
when every head is the form, 1 when one is not or an ID has two heads, 2 when
a path cannot be read.
"""

import re
import sys
from pathlib import Path

ID_SHAPE = r"[A-Z][A-Z0-9]*-\d+"
STRONG_BEFORE_ID = re.compile(rf"(?:[*_]{{2,}}|<(?:b|strong)>)\s*{ID_SHAPE}")
ITEM_FIRST_WORD_ID = re.compile(
    rf"\s*(?:[-+*]|[0-9]+[.)])\s+[*_`]*{ID_SHAPE}(?![A-Za-z0-9-])"
)
HEAD = re.compile(r"- \*\*([A-Z]+)-([0-9]+)\.\*\* \S")
U32_MAX = "4294967295"
SPEC = Path(__file__).resolve().parent.parent / "spec"


def fits_u32(digits):
    """Whether an ASCII digit string parses as a u32, as rule_parts requires."""
    significant = digits.lstrip("0") or "0"
    return len(significant) < 10 or (
        len(significant) == 10 and significant <= U32_MAX
    )


def scan(text):
    """Return (bad line numbers, [(rule ID, line number), ...]) for one text."""
    bad = []
    heads = []
    for number, line in enumerate(text.split("\n"), 1):
        strong = STRONG_BEFORE_ID.findall(line)
        if not strong and not ITEM_FIRST_WORD_ID.match(line):
            continue
        head = HEAD.match(line)
        if head and len(strong) == 1 and fits_u32(head.group(2)):
            heads.append((f"{head.group(1)}-{head.group(2)}", number))
        else:
            bad.append(number)
    return bad, heads


def collect(documents):
    """Return ([(name, line, text)], [(rule ID, [(name, line), ...])])."""
    findings = []
    heads = {}
    for name, text in documents:
        lines = text.split("\n")
        bad, ids = scan(text)
        for number in bad:
            findings.append((name, number, lines[number - 1]))
        for rule, number in ids:
            heads.setdefault(rule, []).append((name, number))
    duplicates = [
        (rule, places) for rule, places in heads.items() if len(places) > 1
    ]
    return findings, duplicates


def _walk_markdown(directory):
    """Yield Markdown files in `directory`, restricting repositories to `spec/`."""
    if (directory / ".git").exists():
        directory = directory / "spec"
        if not directory.is_dir():
            return
    for entry in sorted(directory.iterdir()):
        if entry.is_dir() and not entry.is_symlink():
            yield from _walk_markdown(entry)
        elif entry.is_file() and entry.name.endswith(".md"):
            yield entry


def markdown_files(paths):
    """Yield the Markdown files named by files and directories in `paths`."""
    for path in paths:
        path = Path(path)
        if path.is_dir():
            yield from _walk_markdown(path)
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
    findings, duplicates = collect(documents)
    for name, number, line in findings:
        print(f"{name}:{number}: not the one rule-head form: {line.strip()[:120]}")
    for rule, places in duplicates:
        where = ", ".join(f"{name}:{number}" for name, number in places)
        print(f"rule ID {rule} has {len(places)} heads: {where}")
    return 1 if findings or duplicates else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
