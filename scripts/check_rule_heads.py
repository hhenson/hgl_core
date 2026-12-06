#!/usr/bin/env python3
"""Check that every rule head uses the one written form of WRITE-3.

The form is a list item that opens with the bold rule ID and its period,
followed by a space and the rule's text:

    - **WRITE-3.** Give each semantic obligation ...

Any strong span that begins with a rule ID is a rule head, wherever it is
written. The check fails when the span is not exactly the ID and its period,
or when it does not open a `- **ID.** ` list item with text after it. So these
fail:

    - **WRITE-3. A title.** ...
    - **WRITE-3 — A title.** ...
    - **WRITE-3** ...
    - **WRITE-3.**
    - **WRITE-3.**No space ...
    **WRITE-3.** ...                     (not a list item)
    - __WRITE-3.__ ...                   (underscore strong)
    - **WRITE-3. A title that wraps ...** (a strong span across lines)

A rule ID is what the compiler's rule table parses: an uppercase-letter
family, ASCII digits, and a number that fits u32. A bold span beginning with
any other rule-ID candidate is reported, because the compiler would drop it.

Inline code spans, which may cross a paragraph's soft line breaks, and fenced
code blocks, which may be indented at most three spaces at the top level, are
not rule heads and are ignored. Paths are Markdown files or directories
searched recursively; with no path, the repository's `spec` directory is
checked. Exit 0 when every head has the form, 1 when one does not, 2 when a
path cannot be read.
"""

import re
import sys
from pathlib import Path

# The wider shape of an attempted rule ID that a bold head may carry; only an
# uppercase-letter family with ASCII digits within u32 is a rule ID.
CANDIDATE_ID = re.compile(r"([A-Z][A-Z0-9]*)-(\d+)(?![A-Za-z0-9-])")
FAMILY = re.compile(r"[A-Z]+")
ASCII_NUMBER = re.compile(r"[0-9]+")

# A strong span opens and closes with a run of exactly two of one character.
STRONG = re.compile(r"(?<!\*)\*\*(?!\*)|(?<!_)__(?!_)")
STAR = re.compile(r"(?<!\*)\*\*(?!\*)")
UNDERSCORE = re.compile(r"(?<!_)__(?!_)")
FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
SPEC = Path(__file__).resolve().parent.parent / "spec"


def mask_code_spans(text):
    """Blank the characters of each inline code span, keeping positions.

    A code span opens with a run of backticks and closes with the next run of
    exactly the same length. Newlines are kept: a code span may cross a soft
    line break within a paragraph.
    """
    chars = list(text)
    index = 0
    while index < len(text):
        if text[index] != "`":
            index += 1
            continue
        end = index
        while end < len(text) and text[end] == "`":
            end += 1
        length = end - index
        close = end
        while close < len(text):
            if text[close] != "`":
                close += 1
                continue
            stop = close
            while stop < len(text) and text[stop] == "`":
                stop += 1
            if stop - close == length:
                break
            close = stop
        else:
            # An unmatched backtick run is literal text.
            index = end
            continue
        for position in range(index, close + length):
            if chars[position] != "\n":
                chars[position] = " "
        index = close + length
    return "".join(chars)


def is_fence_close(line, fence):
    """Whether `line` closes the open fence: same character, at least as long.

    A fenced code block is indented at most three spaces.
    """
    char, length = fence
    return (
        re.fullmatch(rf" {{0,3}}{re.escape(char)}{{{length},}}[ \t]*", line)
        is not None
    )


def within_u32(number):
    """Whether an ASCII digit string parses as a u32, as rule_parts does."""
    digits = number.lstrip("0") or "0"
    return len(digits) < 10 or (len(digits) == 10 and digits <= "4294967295")


def scan_paragraph(paragraph):
    """Yield findings for one paragraph of (line number, line) pairs."""
    text = "\n".join(line for _, line in paragraph)
    masked = mask_code_spans(text)
    position = 0
    while True:
        opening = STRONG.search(masked, position)
        if opening is None:
            return
        delimiter = opening.group(0)
        candidate = CANDIDATE_ID.match(masked, opening.end())
        if candidate is None:
            position = opening.end()
            continue
        closer_pattern = STAR if delimiter == "**" else UNDERSCORE
        closer = closer_pattern.search(masked, candidate.end())
        if closer is None:
            position = opening.end()
            continue
        line_index = text.count("\n", 0, opening.start())
        line_number = paragraph[line_index][0]
        family, number = candidate.group(1), candidate.group(2)
        rule = f"{family}-{number}"
        span = text[opening.start():closer.end()].replace("\n", "\\n")
        if not FAMILY.fullmatch(family):
            yield line_number, (
                f"bold rule ID candidate {rule} has a family that is not "
                f"uppercase letters; the compiler will not table it"
            )
        elif not ASCII_NUMBER.fullmatch(number):
            yield line_number, (
                f"bold rule ID candidate {rule} has a number that is not "
                f"ASCII digits; the compiler will not table it"
            )
        elif not within_u32(number):
            yield line_number, (
                f"bold rule ID candidate {rule} has a number above u32; "
                f"the compiler will not table it"
            )
        elif delimiter != "**":
            yield line_number, (
                f"bold rule ID {rule} is written {span}; "
                f"the one form is '- **{rule}.** text'"
            )
        elif masked[opening.end():closer.start()] != f"{rule}.":
            yield line_number, (
                f"bold rule ID {rule} is written {span}; "
                f"the one form is '- **{rule}.** text'"
            )
        else:
            line_start = text.rfind("\n", 0, opening.start()) + 1
            after = closer.end()
            opens_list_item = text[line_start:opening.start()] == "- "
            text_follows = (
                after + 1 < len(text)
                and text[after] == " "
                and not text[after + 1].isspace()
            )
            if not (opens_list_item and text_follows):
                yield line_number, (
                    f"rule {rule} does not begin a '- **{rule}.** text' "
                    f"list item"
                )
        position = closer.end()


def violations(text):
    """Yield (line number, message) for each rule head outside the one form."""
    fence = None
    paragraph = []
    for number, line in enumerate(text.splitlines(), 1):
        if fence is not None:
            if is_fence_close(line, fence):
                fence = None
            continue
        opener = FENCE_OPEN.match(line)
        if opener and not (
            opener.group(1)[0] == "`" and "`" in opener.group(2)
        ):
            if paragraph:
                yield from scan_paragraph(paragraph)
                paragraph = []
            fence = (opener.group(1)[0], len(opener.group(1)))
            continue
        if not line.strip():
            if paragraph:
                yield from scan_paragraph(paragraph)
                paragraph = []
            continue
        paragraph.append((number, line))
    if paragraph:
        yield from scan_paragraph(paragraph)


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
