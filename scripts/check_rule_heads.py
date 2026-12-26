#!/usr/bin/env python3
"""Check that every rule head is the one form the compiler reads.

The compiler's rule table (`rules_defined` / `rules_in_chapter` in
hgl-compiler's `crates/hgl_cli/tests/common/rules.rs`) parses Markdown and
rejects any strong span whose visible text starts with a rule-ID candidate,
including bold links (`**[LEX-8](x.md)**`) and bold code spans
(``**`LEX-7`**``). This script scans raw lines without a Markdown parser: it
catches bold links and bold code spans, and is stricter on fences and inline
code, while bold images, other inline HTML, and character references inside a
bold span are left to the compiler's reader.

Four line-by-line checks on the raw text:

A. A strong delimiter (two or more of `*` or `_`, or `<b>`, `<strong>`),
   directly or through link (`[`) or code-span (`` ` ``) opening syntax, before
   a token shaped like a rule ID: the line must be exactly `- **ID.** text`
   from column 0, and that head must be the line's only such place.
B. A list item, at any indent and with any marker, whose first word is shaped
   like a rule ID: the line must be exactly that head form.
C. The ID must be one the compiler's rule_parts takes: a family of ASCII
   capitals, ASCII digits, and a number that fits u32.
D. No rule ID may have two heads across the files checked.

Markdown is not interpreted, so a malformed head inside a fence, a code span
or any other unusual construct is also reported. An example of a head writes
the placeholder `ID`, which is shaped like no rule ID.

Paths are Markdown files or directories searched recursively; with no path,
the repository's `spec` directory is checked. A nested repository (a directory
with `.git`) descends only into its `spec` subdirectory, if it has one. Normal
completion prints the number of files and rule heads checked. Exit 0 when every
head is the form and at least one Markdown file was read from every path, 1
when one is not or an ID has two heads, 2 when a path cannot be read, yields no
Markdown file, or contains an empty directory or uninitialized submodule.
"""

import re
import sys
import unicodedata
from pathlib import Path

ID_SHAPE = r"[A-Z][A-Z0-9]*-\d+"
STRONG_BEFORE_ID = re.compile(
    rf"(?P<delim>\*{{2,}}|_{{2,}})(?P<inline>(?:[*_]+|[*_]*[\[`][*_\[`\s]*))?{ID_SHAPE}"
    rf"|<(?:b|strong)>[\s\[`*_]*{ID_SHAPE}"
)
ITEM_FIRST_WORD_ID = re.compile(
    rf"\s*(?:[-+*]|[0-9]+[.)])\s+[*_`\s]*{ID_SHAPE}(?![A-Za-z0-9-])"
)
HEAD = re.compile(r"- \*\*([A-Z]+)-([0-9]+)\.\*\* \S")
U32_MAX = "4294967295"
SPEC = Path(__file__).resolve().parent.parent / "spec"


def _is_punct(ch):
    """Whether `ch` is a Unicode punctuation or symbol character (CommonMark)."""
    return bool(ch) and unicodedata.category(ch)[0] in ("P", "S")


def _flanking(line, start, end):
    """Return (left_flanking, right_flanking) for `line[start:end]`."""
    before = line[start - 1] if start > 0 else ""
    after = line[end] if end < len(line) else ""
    before_ws = not before or before.isspace()
    after_ws = not after or after.isspace()
    before_punct = _is_punct(before)
    after_punct = _is_punct(after)
    left = not after_ws and (not after_punct or before_ws or before_punct)
    right = not before_ws and (not before_punct or after_ws or after_punct)
    return left, right


def _is_opening_delim(line, start, end):
    """Whether `line[start:end]` opens a strong span rather than closing one."""
    ch = line[start]
    left, right = _flanking(line, start, end)
    before_punct = _is_punct(line[start - 1]) if start > 0 else False
    after_punct = _is_punct(line[end]) if end < len(line) else False
    can_open = left if ch == "*" else left and (not right or before_punct)
    if not can_open:
        return False
    can_close = right if ch == "*" else right and (not left or after_punct)
    if not can_close:
        return True
    open_count = 0
    i = 0
    while i < start:
        if line[i] == "\\" and i + 1 < start:
            i += 2
            continue
        if line[i] == "`":
            ticks = 1
            while i + ticks < start and line[i + ticks] == "`":
                ticks += 1
            close = i + ticks
            found_close = None
            while close < start:
                if line[close] == "`":
                    c_len = 1
                    while close + c_len < start and line[close + c_len] == "`":
                        c_len += 1
                    if c_len == ticks:
                        found_close = close + c_len
                        break
                    close += c_len
                else:
                    close += 1
            i = found_close if found_close is not None else i + ticks
            continue
        if line[i] == ch:
            j = i + 1
            while j < start and line[j] == ch:
                j += 1
            run = j - i
            if run < 2:
                i = j
                continue
            r_left, r_right = _flanking(line, i, j)
            r_bp = _is_punct(line[i - 1]) if i > 0 else False
            r_ap = _is_punct(line[j]) if j < len(line) else False
            r_open = r_left if ch == "*" else r_left and (not r_right or r_bp)
            r_close = r_right if ch == "*" else r_right and (not r_left or r_ap)
            if r_close and open_count > 0:
                used = min(open_count, run)
                open_count -= used
                run -= used
            if r_open and run > 0:
                open_count += run
            i = j
            continue
        i += 1
    remaining = (end - start) - min(open_count, end - start)
    return remaining >= 2


def _strong_before_id_count(line):
    """Count strong delimiters before a rule-ID-shaped token on `line`."""
    count = 0
    pos = 0
    while True:
        match = STRONG_BEFORE_ID.search(line, pos)
        if not match:
            return count
        if match.group("inline") and not _is_opening_delim(
            line, match.start("delim"), match.end("delim")
        ):
            pos = match.end("delim")
            continue
        count += 1
        pos = match.end()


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
        strong = _strong_before_id_count(line)
        if not strong and not ITEM_FIRST_WORD_ID.match(line):
            continue
        head = HEAD.match(line)
        if head and strong == 1 and fits_u32(head.group(2)):
            heads.append((f"{head.group(1)}-{head.group(2)}", number))
        else:
            bad.append(number)
    return bad, heads


def check_documents(documents):
    """Return (findings, duplicates, head_count) for `documents`."""
    findings = []
    heads = {}
    head_count = 0
    for name, text in documents:
        lines = text.split("\n")
        bad, ids = scan(text)
        for number in bad:
            findings.append((name, number, lines[number - 1]))
        for rule, number in ids:
            heads.setdefault(rule, []).append((name, number))
            head_count += 1
    duplicates = [
        (rule, places) for rule, places in heads.items() if len(places) > 1
    ]
    return findings, duplicates, head_count


def collect(documents):
    """Return ([(name, line, text)], [(rule ID, [(name, line), ...])])."""
    findings, duplicates, _ = check_documents(documents)
    return findings, duplicates


def _strip_git_comment(line):
    """Strip a Git config `#` or `;` comment outside double quotes."""
    out = []
    in_quotes = False
    escaped = False
    for ch in line:
        if escaped:
            out.append(ch)
            escaped = False
        elif ch == "\\" and in_quotes:
            out.append(ch)
            escaped = True
        elif ch == '"':
            in_quotes = not in_quotes
            out.append(ch)
        elif ch in ("#", ";") and not in_quotes:
            break
        else:
            out.append(ch)
    return "".join(out).strip()


def _parse_git_value(raw):
    """Parse a Git config value, unquoting double-quoted segments."""
    out = []
    in_quotes = False
    escaped = False
    for ch in raw.strip():
        if escaped:
            out.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == '"':
            in_quotes = not in_quotes
        else:
            out.append(ch)
    return "".join(out)


def _gitmodules_paths(repo_root):
    """Return resolved submodule paths declared in `repo_root/.gitmodules`."""
    gitmodules = repo_root / ".gitmodules"
    if not gitmodules.is_file():
        return []
    paths = []
    in_submodule = False
    for raw in gitmodules.read_text(encoding="utf-8").splitlines():
        line = _strip_git_comment(raw)
        if not line:
            continue
        if line.startswith("["):
            in_quotes = False
            escaped = False
            close = -1
            for idx, ch in enumerate(line):
                if escaped:
                    escaped = False
                elif ch == "\\" and in_quotes:
                    escaped = True
                elif ch == '"':
                    in_quotes = not in_quotes
                elif ch == "]" and not in_quotes:
                    close = idx
                    break
            if close == -1:
                continue
            header = line[1:close].strip()
            in_submodule = bool(re.match(r"submodule(?:\s|$)", header, re.IGNORECASE))
            line = line[close + 1 :].strip()
            if not line:
                continue
        if in_submodule:
            match = re.match(r"path\s*=\s*(.+)$", line, re.IGNORECASE)
            if match:
                sub_path = _parse_git_value(match.group(1))
                if sub_path:
                    paths.append((repo_root / sub_path).resolve())
    return paths


def _check_submodules(directory):
    """Reject uninitialized submodules declared under the checked tree."""
    effective = directory
    if (directory / ".git").exists():
        effective = directory / "spec"
        if not effective.is_dir():
            return
    resolved = effective.resolve()
    seen = set()
    for root in (directory.resolve(), resolved, resolved.parent):
        if root in seen:
            continue
        seen.add(root)
        for sub in _gitmodules_paths(root):
            if sub == resolved or resolved in sub.parents:
                if not (sub / ".git").exists():
                    raise OSError(
                        f"uninitialized submodule: {sub} "
                        "(run git submodule update --init)"
                    )


def _walk_markdown(directory):
    """Yield Markdown files in `directory`, restricting repositories to `spec/`."""
    if (directory / ".git").exists():
        directory = directory / "spec"
        if not directory.is_dir():
            return
    entries = sorted(directory.iterdir())
    if not entries:
        raise OSError(
            f"empty directory (uninitialized nested repository?): {directory}"
        )
    for entry in entries:
        if entry.is_dir() and not entry.is_symlink():
            yield from _walk_markdown(entry)
        elif entry.is_file() and entry.name.endswith(".md"):
            yield entry


def markdown_files(paths):
    """Yield the Markdown files named by files and directories in `paths`."""
    for path in paths:
        path = Path(path)
        if path.is_dir():
            _check_submodules(path)
            found = list(_walk_markdown(path))
            if not found:
                raise OSError(f"no Markdown files found in: {path}")
            yield from found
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
    if not documents:
        print("check_rule_heads: no Markdown files read", file=sys.stderr)
        return 2
    findings, duplicates, head_count = check_documents(documents)
    for name, number, line in findings:
        print(f"{name}:{number}: not the one rule-head form: {line.strip()[:120]}")
    for rule, places in duplicates:
        where = ", ".join(f"{name}:{number}" for name, number in places)
        print(f"rule ID {rule} has {len(places)} heads: {where}")
    file_word = "file" if len(documents) == 1 else "files"
    head_word = "head" if head_count == 1 else "heads"
    print(
        f"check_rule_heads: checked {len(documents)} {file_word}, "
        f"{head_count} rule {head_word}"
    )
    return 1 if findings or duplicates else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
