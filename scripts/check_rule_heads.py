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
    - ***WRITE-3.*** ...                 (strong in triple emphasis)
    - **WRITE-3. A title that wraps ...** (a strong span across lines)

A rule ID is what the compiler's rule table parses: an uppercase-letter
family, ASCII digits, and a number that fits u32. A bold span beginning with
any other rule-ID candidate is reported, because the compiler would drop it.

Markdown structure is respected: strong spans and inline code spans pair only
within one block (a list item is its own block), a code span may cross a soft
line break, and fenced code blocks may be indented at most three spaces
relative to the containing list item. Code is not a rule head and is ignored.

Paths are Markdown files or directories searched recursively; with no path,
the repository's `spec` directory is checked. Exit 0 when every head has the
form, 1 when one does not, 2 when a path cannot be read.
"""

import re
import sys
import unicodedata
from pathlib import Path

# The wider shape of an attempted rule ID that a bold head may carry; only an
# uppercase-letter family with ASCII digits within u32 is a rule ID.
CANDIDATE_ID = re.compile(r"([A-Z][A-Z0-9]*)-(\d+)(?![A-Za-z0-9-])")
FAMILY = re.compile(r"[A-Z]+")
ASCII_NUMBER = re.compile(r"[0-9]+")

DELIMITER_RUN = re.compile(r"\*+|_+")
LIST_ITEM = re.compile(
    r"^(?P<indent>[ \t]*)(?P<marker>[-+*]|[0-9]{1,9}[.)])"
    r"(?P<space>[ \t]+|$)(?P<content>.*)$"
)
ATX_HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
FENCE_RUN = re.compile(r"^(`{3,}|~{3,})(.*)$")
SPEC = Path(__file__).resolve().parent.parent / "spec"


def mask_code_spans(text):
    """Blank the characters of each inline code span, keeping positions.

    A code span opens with a run of backticks and closes with the next run of
    exactly the same length. Newlines are kept: a code span may cross a soft
    line break within a block.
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


def is_punctuation(character):
    """Whether a character is Unicode punctuation or a symbol, as CommonMark."""
    return unicodedata.category(character)[0] in "PS"


def flanking(text, run):
    """The CommonMark left/right-flanking flags of a delimiter run."""
    before = text[run.start() - 1] if run.start() > 0 else " "
    after = text[run.end()] if run.end() < len(text) else " "
    left = not after.isspace() and (
        not is_punctuation(after) or before.isspace() or is_punctuation(before)
    )
    right = not before.isspace() and (
        not is_punctuation(before) or after.isspace() or is_punctuation(after)
    )
    return left, right, before, after


def can_open(text, run):
    """Whether a delimiter run opens emphasis, per CommonMark's flanking rules."""
    left, right, before, _ = flanking(text, run)
    if run.group(0)[0] == "_":
        return left and (not right or is_punctuation(before))
    return left


def can_close(text, run):
    """Whether a delimiter run closes emphasis, per CommonMark's flanking rules."""
    left, right, _, after = flanking(text, run)
    if run.group(0)[0] == "_":
        return right and (not left or is_punctuation(after))
    return right


def find_closer(masked, text, character, start):
    """The first run of `character` after `start` that can close strong emphasis.

    Delimiters are found in the masked text, so delimiters inside code are
    excluded, but flanking looks at the original characters: a delimiter next
    to a code span is next to a backtick in the source, not to a space.
    """
    pattern = re.compile(re.escape(character) + "+")
    for run in pattern.finditer(masked, start):
        if run.end() - run.start() >= 2 and can_close(text, run):
            return run
    return None


def within_u32(number):
    """Whether an ASCII digit string parses as a u32, as rule_parts does."""
    digits = number.lstrip("0") or "0"
    return len(digits) < 10 or (len(digits) == 10 and digits <= "4294967295")


def scan_paragraph(paragraph):
    """Yield findings for one block of (line number, line) pairs."""
    text = "\n".join(line for _, line in paragraph)
    masked = mask_code_spans(text)
    position = 0
    while True:
        opener = DELIMITER_RUN.search(masked, position)
        if opener is None:
            return
        if opener.end() - opener.start() < 2 or not can_open(text, opener):
            position = opener.end()
            continue
        candidate = CANDIDATE_ID.match(masked, opener.end())
        if candidate is None:
            position = opener.end()
            continue
        line_number = paragraph[text.count("\n", 0, opener.start())][0]
        family, number = candidate.group(1), candidate.group(2)
        rule = f"{family}-{number}"
        closer = find_closer(masked, text, opener.group(0)[0], candidate.end())
        if closer is None:
            # The compiler's rule table reads the text, not rendered
            # emphasis, so a head written `- **ID.**` with no space and no
            # closing run CommonMark accepts is still a bad head.
            line_start = text.rfind("\n", 0, opener.start()) + 1
            if (
                opener.group(0) == "**"
                and text[line_start:opener.start()] == "- "
                and masked.startswith(".**", candidate.end())
            ):
                yield line_number, (
                    f"rule {rule} does not begin a '- **{rule}.** text' "
                    f"list item"
                )
                position = candidate.end() + 3
                continue
            position = opener.end()
            continue
        span = text[opener.start():closer.end()].replace("\n", "\\n")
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
        elif opener.group(0) != "**" or closer.group(0) != "**":
            yield line_number, (
                f"bold rule ID {rule} is written {span}; "
                f"the one form is '- **{rule}.** text'"
            )
        elif masked[opener.end():closer.start()] != f"{rule}.":
            yield line_number, (
                f"bold rule ID {rule} is written {span}; "
                f"the one form is '- **{rule}.** text'"
            )
        else:
            line_start = text.rfind("\n", 0, opener.start()) + 1
            after = closer.end()
            opens_list_item = text[line_start:opener.start()] == "- "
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


def leading_indent(line):
    """The leading spaces and tabs of a line: (character count, columns).

    A tab advances to the next multiple of four, as CommonMark measures it.
    """
    characters = 0
    column = 0
    for character in line:
        if character == " ":
            column += 1
        elif character == "\t":
            column += 4 - column % 4
        else:
            break
        characters += 1
    return characters, column


def column_width(text, start):
    """The width in columns of whitespace `text` that begins at column `start`."""
    column = start
    for character in text:
        column += 4 - column % 4 if character == "\t" else 1
    return column - start


def fence_at(line, characters, indent, list_content):
    """The fence opening on `line`, or None.

    A fence may be indented at most three columns relative to its container:
    the top level, or the content column of the list item it is in.
    """
    match = FENCE_RUN.match(line[characters:])
    if match is None:
        return None
    run, info = match.group(1), match.group(2)
    # A backtick fence's info string may not contain a backtick, so the line
    # is inline code, not a fence.
    if run[0] == "`" and "`" in info:
        return None
    if list_content is not None and list_content <= indent <= list_content + 3:
        low, high = list_content, list_content + 3
    elif indent <= 3:
        low, high = 0, 3
    else:
        return None
    return (run[0], len(run), low, high)


def is_fence_close(line, fence):
    """Whether `line` closes the open fence in its container."""
    character, length, low, high = fence
    characters, indent = leading_indent(line)
    if not low <= indent <= high:
        return False
    return (
        re.fullmatch(
            rf"{re.escape(character)}{{{length},}}[ \t]*",
            line[characters:],
        )
        is not None
    )


def list_item_can_interrupt(item):
    """Whether a list item line may interrupt a paragraph, per CommonMark.

    The item must not be empty, and an ordered item must start at 1.
    """
    if not item.group("content").strip():
        return False
    marker = item.group("marker")
    return not marker[0].isdigit() or int(marker[:-1]) == 1


def violations(text):
    """Yield (line number, message) for each rule head outside the one form."""
    lines = list(enumerate(text.splitlines(), 1))
    fence = None
    paragraph = []
    list_content = None
    blank_seen = False
    index = 0
    while index < len(lines):
        number, line = lines[index]
        if fence is not None:
            if is_fence_close(line, fence):
                fence = None
                index += 1
                continue
            characters, indent = leading_indent(line)
            if line.strip() and indent < fence[2]:
                # The containing block ended, so the fence ends with it.
                # Process the dedented line again at the outer level.
                fence = None
                list_content = None
                continue
            index += 1
            continue
        if not line.strip():
            if paragraph:
                yield from scan_paragraph(paragraph)
                paragraph = []
            blank_seen = True
            index += 1
            continue
        characters, indent = leading_indent(line)
        item = LIST_ITEM.match(line)
        if item and not (
            paragraph
            and (list_content is None or indent >= list_content)
            and not list_item_can_interrupt(item)
        ):
            if paragraph:
                yield from scan_paragraph(paragraph)
                paragraph = []
            marker_start = column_width(item.group("indent"), 0)
            marker_end = marker_start + len(item.group("marker"))
            space_width = column_width(item.group("space"), marker_end)
            content_column = marker_end + (
                space_width if 1 <= space_width <= 4 else 1
            )
            list_content = content_column
            blank_seen = False
            paragraph.append((number, line))
            index += 1
            continue
        if blank_seen and list_content is not None and indent < list_content:
            list_content = None
        blank_seen = False
        if ATX_HEADING.match(line):
            if paragraph:
                yield from scan_paragraph(paragraph)
                paragraph = []
            yield from scan_paragraph([(number, line)])
            index += 1
            continue
        opening_fence = fence_at(line, characters, indent, list_content)
        if opening_fence is not None:
            if paragraph:
                yield from scan_paragraph(paragraph)
                paragraph = []
            fence = opening_fence
            index += 1
            continue
        paragraph.append((number, line))
        index += 1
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
