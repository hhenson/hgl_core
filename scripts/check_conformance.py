#!/usr/bin/env python3
"""Validate conformance cases and generate their rule-to-case map.

A case's rules stand with the case, in its comment. The map is derived from
those comments and the specification on demand (`--map`) and is not committed,
so two changes that add cases meet in no shared file.
"""

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

SUITES = (
    "language_accepted",
    "language_rejected",
    "runtime",
    "runtime_realtime",
    "core_conformance",
)
MODULE_SUITES = {
    "conformance.language.accepted": "language_accepted",
    "conformance.language.rejected": "language_rejected",
    "conformance.runtime": "runtime",
    "conformance.runtime.realtime": "runtime_realtime",
    "core_conformance": "core_conformance",
    "core_conformance.business_days_always_less": "core_conformance",
    "core_conformance.business_days_never_greater": "core_conformance",
    "core_conformance.cmp_result_always_equal": "core_conformance",
    "core_conformance.cmp_result_constant_conversion": "core_conformance",
    "core_conformance.cmp_result_name_conversion": "core_conformance",
    "core_conformance.cmp_result_ordering": "core_conformance",
    "core_conformance.collection_arithmetic": "core_conformance",
    "core_conformance.tolerance_in_values": "core_conformance",
    "core_conformance.tuple_arithmetic": "core_conformance",
    "core_conformance.debug_print_format_candidate": "core_conformance",
    "core_conformance.dictionary_get_always_present": "core_conformance",
    "core_conformance.format_value_candidate_delta_text": "core_conformance",
    "core_conformance.format_value_candidate_text": "core_conformance",
    "core_conformance.keys_always_empty": "core_conformance",
    "core_conformance.logging_names": "core_conformance",
    "core_conformance.nullable_reduce_never_unequal": "core_conformance",
    "core_conformance.rolling_always_equal": "core_conformance",
    "core_conformance.remove_does_nothing": "core_conformance",
    "core_conformance.set_has_always_absent": "core_conformance",
    "core_conformance.store_put_does_nothing": "core_conformance",
}
SUITE_DIRECTORIES = {
    "language_accepted": Path("tests/conformance/language/accepted"),
    "language_rejected": Path("tests/conformance/language/rejected"),
    "runtime": Path("tests/conformance/runtime"),
    "runtime_realtime": Path("tests/conformance/runtime/realtime"),
    "core_conformance": Path("tests/core_conformance"),
}
PROGRAM_DIRECTORIES = {
    "accepted": Path("tests/conformance/language/accepted/programs"),
    "rejected": Path("tests/conformance/language/rejected/programs"),
}
FORMER_MAP_PATH = Path("tests/conformance/rule-map.json")
RULE_HEAD = re.compile(r"^- \*\*([A-Z]+)-([0-9]+)\.\*\* \S", re.MULTILINE)
PROPOSED_SENTENCE = r"Proposed(?:\s*,[^:\n]*)?:"
RULE_ID = re.compile(r"^[A-Z][A-Z0-9]*-[0-9]+$")
# Between two words of a header: spaces, a line break (LEX-5) or a `\`
# continuation (LEX-26).
GAP = r"(?:\s|\\(?=[ \t]*\n))+"
# An item starts a line, or follows the `{` of an unnamed context on its line.
DECLARATION = re.compile(
    rf"(?m)(?:^|(?<=\{{))(?P<indent>[ \t]*)(?:export{GAP})?"
    rf"(?:(?P<named>(?:native{GAP})?(?:impl{GAP})?(?:const{GAP})?fn"
    rf"|test|integration_test|(?:abstract{GAP})?struct|enum|operator"
    rf"|feed|subscribe|request|publish|channel|(?:native{GAP})?adaptor"
    rf"|native{GAP}type|const){GAP}(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<owner>instantiate|use)\b|(?P<errors>errors)(?=[ \t]*\{))"
)
UNNAMED_CONTEXT = re.compile(rf"(?m)^[ \t]*test(?:{GAP})?\{{")
LEADING_ATTRIBUTES = re.compile(
    r"(?m)(?:^[ \t]*@[A-Za-z_][A-Za-z0-9_]*(?:\([^\n]*\))?[ \t]*\n\s*)+\Z"
)
EXPECT_ERROR = re.compile(r"(?m)^[ \t]*# expect-error\(")
RUN_STATEMENT = re.compile(r"\b(?:eval|run)\b")
MODULE_IDENTIFIER = re.compile(r"(?!_(?![A-Za-z0-9_]))[A-Za-z_][A-Za-z0-9_]*")
LINE_CONTINUATION = re.compile(r"\\[ \t]*(?:\r\n|\r|\n)")


@dataclass
class Rule:
    source: str
    status: str


@dataclass
class Declaration:
    kind: str
    name: str
    start: int
    end: int
    line: int


@dataclass
class Doc:
    start: int
    end: int
    declaration: Declaration | None
    rules: tuple[str, ...]
    status: str | None
    error: str | None
    line_comment: bool


@dataclass
class Case:
    name: str
    suite: str
    declaration: Declaration
    rules: tuple[str, ...]
    status: str | None
    text: str
    path: Path | None = None


def blank_noncode(text, *, mark_string_ends=False, comments=None):
    """Blank comments and strings, optionally marking literal ends for span trimming.

    `comments` is a list that takes each comment of the source: its kind
    (`doc`, `block` or `line`), its start and its end. A comment that a string
    or another comment spells is none of them.
    """
    comments = [] if comments is None else comments
    result = []
    index = 0
    opened = 0
    state = "code"
    while index < len(text):
        char = text[index]
        pair = text[index : index + 2]
        if state == "code":
            if pair == "/*":
                result.extend("  ")
                opened = index
                index += 2
                state = "comment"
            elif char == "#":
                result.append(" ")
                opened = index
                index += 1
                state = "line_comment"
            elif text.startswith('"""', index):
                result.extend("   ")
                index += 3
                state = "text_block"
            elif char == '"':
                result.append(" ")
                index += 1
                state = "string"
            else:
                result.append(char)
                index += 1
        elif state == "comment":
            if pair == "*/":
                result.extend("  ")
                index += 2
                state = "code"
                # `/**/` is an empty block comment (LEX-21).
                doc = text.startswith("/**", opened) and index - opened > 4
                comments.append(("doc" if doc else "block", opened, index))
            else:
                result.append("\n" if char == "\n" else " ")
                index += 1
        elif state == "line_comment":
            result.append("\n" if char == "\n" else " ")
            if char == "\n":
                comments.append(("line", opened, index))
                state = "code"
            index += 1
        elif state == "text_block":
            if char == "\\" and index + 1 < len(text):
                result.append(" ")
                result.append("\n" if text[index + 1] == "\n" else " ")
                index += 2
            elif text.startswith('"""', index):
                result.extend("  0" if mark_string_ends else "   ")
                index += 3
                state = "code"
            else:
                result.append("\n" if char == "\n" else " ")
                index += 1
        else:
            # An ordinary string ends at its line break, even after a `\` (LEX-15).
            if char == "\\" and index + 1 < len(text) and text[index + 1] != "\n":
                result.extend("  ")
                index += 2
            elif char == "\n":
                result.append("\n")
                index += 1
                state = "code"
            else:
                result.append(" ")
                index += 1
                if char == '"':
                    if mark_string_ends:
                        result[-1] = "0"
                    state = "code"
    if state == "line_comment":
        comments.append(("line", opened, index))
    return "".join(result)


def doc_comments(text):
    """The start, end and content of each documentation comment."""
    comments = []
    blank_noncode(text, comments=comments)
    return [(start, end, text[start + 3 : end - 2])
            for kind, start, end in comments if kind == "doc"]


def line_comments(text):
    """The start, end and content of each run of lines that hold only a `#` comment.

    An `expect-error` annotation is in no run.
    """
    comments = []
    blank_noncode(text, comments=comments)
    runs = []
    for kind, start, end in comments:
        line = text.rfind("\n", 0, start) + 1
        if (kind != "line" or text[line:start].strip(" \t")
                or text.startswith("# expect-error(", start)):
            continue
        end = min(end + 1, len(text))
        content = re.sub(r"^# ?", "", text[start:end].rstrip("\r\n"))
        if runs and runs[-1][1] == line:
            runs[-1] = (runs[-1][0], end, f"{runs[-1][2]}\n{content}")
        else:
            runs.append((line, end, content))
    return runs


def line_at(text, offset):
    return text.count("\n", 0, offset) + 1


def matching_brace(text, opening):
    depth = 0
    for cursor in range(opening, len(text)):
        if text[cursor] == "{":
            depth += 1
        elif text[cursor] == "}":
            depth -= 1
            if depth == 0:
                return cursor + 1
    return len(text)


def trimmed_end(clean, start, end):
    while end > start and clean[end - 1].isspace():
        end -= 1
    return end


def starts_item(before):
    """Whether an item can start after `before`, the text of a file or of a
    context up to there.

    It cannot inside a nested block, nor in a parameter or generic list, where
    `const N: i64` is a parameter.
    """
    return before.count("{") == before.count("}") and not before.rstrip().endswith(
        ("(", "[", "<", ",", "\\")
    )


def declarations(text, clean):
    contexts = []
    for match in UNNAMED_CONTEXT.finditer(clean):
        close = matching_brace(clean, match.end() - 1)
        contexts.append((match.start(), close - 1, match.end()))
    entries = []
    for match in DECLARATION.finditer(clean):
        context = next(
            (
                item
                for item in contexts
                if item[0] < match.start() < item[1]
            ),
            None,
        )
        line_start = match.start() == 0 or clean[match.start() - 1] == "\n"
        if not line_start and (context is None or match.start() != context[2]):
            continue
        if context is None:
            if match.group("indent") and not starts_item(clean[: match.start()]):
                continue
        elif not starts_item(clean[context[2] : match.start()]):
            continue
        entries.append((match, context))

    positioned = []
    previous_bound = 0
    for match, context in entries:
        attributes = LEADING_ATTRIBUTES.search(clean, previous_bound, match.start())
        # A comment ending on the item's own line is blank, and so in `indent`.
        start = attributes.start() if attributes else match.end("indent")
        positioned.append((match, context, start))
        previous_bound = match.end()

    found = []
    for index, (match, context, start) in enumerate(positioned):
        if match.group("named"):
            kind = " ".join(match.group("named").replace("\\", " ").split())
            name = match.group("name")
        else:
            kind = match.group("owner") or "errors"
            name = f"{kind}@{line_at(text, start)}"
        line = line_at(text, start)
        next_start = positioned[index + 1][2] if index + 1 < len(positioned) else len(clean)
        region_end = next_start
        if context:
            region_end = min(region_end, context[1])
        else:
            for context_start, *_ in contexts:
                if match.start() < context_start < region_end:
                    region_end = context_start
                    break
        segment = clean[match.end() : region_end]
        blocks = []
        expression = kind in {
            "const", "instantiate", "use", "operator",
            "feed", "subscribe", "request", "publish", "channel", "native adaptor",
        } or ("native" in kind and kind.endswith("fn"))
        parentheses = 0
        brackets = 0
        cursor = 0
        while cursor < len(segment):
            char = segment[cursor]
            if char == "(":
                parentheses += 1
            elif char == ")":
                parentheses = max(0, parentheses - 1)
            elif char == "[":
                brackets += 1
            elif char == "]":
                brackets = max(0, brackets - 1)
            elif char == "{" and parentheses == 0 and brackets == 0:
                close = matching_brace(segment, cursor)
                blocks.append(close)
                cursor = close
                continue
            elif segment.startswith("=>", cursor) and parentheses == 0 and brackets == 0:
                expression = True
            cursor += 1
        if not expression and blocks:
            end = match.end() + blocks[-1]
        else:
            end = trimmed_end(clean, start, region_end)
        found.append(Declaration(kind, name, start, end, line))
    return found


def attachment(clean, start, end):
    return end == start or clean[start:end].isspace()


def metadata(doc_text):
    lines = doc_text.splitlines()
    headings = {
        line.strip(): index
        for index, line in enumerate(lines)
        if line.strip() in {"Rules:", "Status:"}
    }
    if not headings:
        return (), None, None
    if set(headings) != {"Rules:", "Status:"}:
        return (), None, "Rules: and Status: must both be present"
    rules_index = headings["Rules:"]
    status_index = headings["Status:"]
    if rules_index > status_index:
        return (), None, "Rules: must precede Status:"
    rule_lines = [line.strip() for line in lines[rules_index + 1 : status_index] if line.strip()]
    status_lines = [line.strip() for line in lines[status_index + 1 :] if line.strip()]
    if not rule_lines or len(status_lines) != 1:
        return (), None, "Rules: or Status: has no single value"
    rules = tuple(rule.strip() for line in rule_lines for rule in line.split(","))
    if any(not RULE_ID.fullmatch(rule) for rule in rules):
        return (), None, "Rules: contains a malformed rule ID"
    status = status_lines[0].split(";", 1)[0].strip()
    if status not in {"agreed", "proposed"}:
        return (), None, "Status: must be agreed or proposed"
    return rules, status, None


def docs(text, clean, all_declarations):
    result = []
    found = [(*comment, False) for comment in doc_comments(text)]
    found += [(*comment, True) for comment in line_comments(text)]
    for start, end, content, line_comment in sorted(found):
        rules, status, error = metadata(content)
        if line_comment and not rules and status is None and error is None:
            continue
        declaration = next(
            (
                item
                for item in all_declarations
                if item.start >= end
                and attachment(clean, end, item.start)
            ),
            None,
        )
        result.append(
            Doc(
                start,
                end,
                declaration,
                rules,
                status,
                error,
                line_comment,
            )
        )
    return result


def skip_module_trivia(text, index):
    """Skip whitespace, comments, and continuations; count significant line breaks (LEX-5/15/21/26)."""
    breaks = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char in (" ", "\t"):
            index += 1
        elif char == "\\":
            continuation = LINE_CONTINUATION.match(text, index)
            if not continuation:
                break
            index = continuation.end()
        elif text.startswith("\r\n", index):
            index += 2
            breaks += 1
        elif char in ("\n", "\r"):
            index += 1
            breaks += 1
        elif char == "#":
            while index < length and text[index] not in ("\n", "\r"):
                index += 1
        elif text.startswith("/*", index):
            close = text.find("*/", index + 2)
            if close == -1:
                raise ValueError("unclosed block comment")
            if "\n" in text[index + 2 : close] or "\r" in text[index + 2 : close]:
                breaks += 1
            index = close + 2
        else:
            break
    return index, breaks


def module_keyword(text):
    """The offset of the first token, which in a module file is `module`."""
    index, _ = skip_module_trivia(text, 1 if text.startswith("\ufeff") else 0)
    return index


def module_name(text, path):
    """Parse and canonicalize the file's module header per UNIT-1 and LEX-5/15/16/17/21/26."""
    try:
        index = module_keyword(text)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from None

    keyword = MODULE_IDENTIFIER.match(text, index)
    if not keyword or keyword.group(0) != "module":
        raise ValueError(f"{path}: no module declaration")
    index = keyword.end()

    try:
        next_index, breaks = skip_module_trivia(text, index)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from None
    if next_index == index or breaks > 1:
        raise ValueError(f"{path}: no module declaration")
    index = next_index

    first = MODULE_IDENTIFIER.match(text, index)
    if not first:
        raise ValueError(f"{path}: no module declaration")
    segments = [first.group(0)]
    index = first.end()

    while True:
        try:
            next_index, breaks = skip_module_trivia(text, index)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from None
        if breaks > 1 or next_index >= len(text) or text[next_index] != ".":
            break
        if text.startswith("..", next_index):
            raise ValueError(f"{path}: malformed module declaration")
        index = next_index + 1
        try:
            next_index, breaks = skip_module_trivia(text, index)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from None
        if breaks > 1:
            raise ValueError(f"{path}: malformed module declaration")
        segment = MODULE_IDENTIFIER.match(text, next_index)
        if not segment:
            raise ValueError(f"{path}: malformed module declaration")
        segments.append(segment.group(0))
        index = segment.end()

    try:
        next_index, breaks = skip_module_trivia(text, index)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from None

    part = MODULE_IDENTIFIER.match(text, next_index) if breaks <= 1 else None
    if part and part.group(0) == "part":
        if next_index == index:
            raise ValueError(f"{path}: malformed module declaration")
        index = part.end()
        try:
            next_index, breaks = skip_module_trivia(text, index)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from None
        if next_index == index or breaks > 1:
            raise ValueError(f"{path}: malformed module declaration")
        part_name = MODULE_IDENTIFIER.match(text, next_index)
        if not part_name:
            raise ValueError(f"{path}: malformed module declaration")
        index = part_name.end()
        try:
            next_index, breaks = skip_module_trivia(text, index)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from None

    if next_index < len(text) and breaks == 0:
        raise ValueError(f"{path}: malformed module declaration")

    return ".".join(segments)


def program_for(relative):
    for kind, base in PROGRAM_DIRECTORIES.items():
        if relative.is_relative_to(base):
            rest = relative.relative_to(base).parts
            if len(rest) < 2:
                return kind, None
            return kind, base / rest[0]
    return None, None


def preceding_annotations(text, offset):
    match = re.search(
        r"(?m)(?:^[ \t]*# expect-error\([^\n]*\n)+[ \t]*\Z", text[:offset]
    )
    return (match.start(), match.end()) if match else None


def module_line_owner(text):
    """The case a file is when an annotation applies to its module line (TST-18)."""
    keyword = module_keyword(text)
    if not preceding_annotations(text, text.rfind("\n", 0, keyword) + 1):
        return None
    line = line_at(text, keyword)
    return Declaration("module", f"module@{line}", keyword, len(text), line)


def read_cases(root, *, sources=None, module_suites=MODULE_SUITES):
    cases = []
    errors = []
    program_modules = {}
    rejected_programs = {}
    files = sorted((root / "tests/conformance").rglob("*.hgl"))
    files += sorted((root / "tests/core_conformance").rglob("*.hgl"))
    for path in files:
        relative = path.relative_to(root)
        program_kind, program_root = program_for(relative)
        if program_kind is not None and program_root is None:
            errors.append(
                f"{relative}: program file must live under {PROGRAM_DIRECTORIES[program_kind]}/<id>/"
            )
            continue
        text = path.read_text(encoding="utf-8")
        clean = blank_noncode(text)
        module = module_name(text, relative)
        if sources is not None:
            sources[relative] = (program_root or module, text)
        if program_root is not None:
            if module in module_suites:
                errors.append(
                    f"{relative}: program module {module} collides with fixed conformance module"
                )
                continue
            owner = program_modules.get(module)
            if owner is not None and owner != program_root:
                errors.append(
                    f"{relative}: fixture module {module} already belongs to {owner}"
                )
            else:
                program_modules[module] = program_root
            if program_kind == "rejected":
                rejected_programs.setdefault(program_root, 0)
            suite = None
        else:
            if module not in module_suites:
                errors.append(f"{relative}: unknown conformance module {module}")
                continue
            suite = module_suites[module]
            expected_directory = SUITE_DIRECTORIES[suite]
            if relative.parent != expected_directory:
                errors.append(
                    f"{relative}: module {module} requires directory {expected_directory}"
                )
        allow_rejected = suite == "language_rejected" or program_kind == "rejected"
        all_declarations = declarations(text, clean)
        file_owner = module_line_owner(text) if allow_rejected else None
        if file_owner:
            all_declarations.insert(0, file_owner)
        all_docs = docs(text, clean, all_declarations)
        by_declaration = {
            doc.declaration.start: doc
            for doc in all_docs
            if doc.declaration is not None
        }
        file_cases = []
        prefix_spans = {}
        # No item of a file that its module line owns is a case of its own.
        for declaration in [file_owner] if file_owner else all_declarations:
            doc = by_declaration.get(declaration.start)
            is_test = declaration.kind in {"test", "integration_test"}
            declaration_text = text[declaration.start : declaration.end]
            prefix = preceding_annotations(text, doc.start) if doc else None
            prefix_spans[declaration.start] = prefix
            rejected = (
                declaration is file_owner
                or bool(EXPECT_ERROR.search(declaration_text))
                or bool(prefix)
            )
            if doc and EXPECT_ERROR.search(text[doc.end : declaration.start]):
                if not doc.line_comment:
                    for match in EXPECT_ERROR.finditer(
                        text, doc.end, declaration.start
                    ):
                        errors.append(
                            f"{relative}:{line_at(text, match.start())}: "
                            "expect-error between documentation and declaration"
                        )
                else:
                    rejected = True
            if not is_test and not (allow_rejected and rejected):
                continue
            if program_root is None:
                case_suite = suite
            elif program_kind == "accepted":
                case_suite = "language_accepted"
            else:
                case_suite = "language_rejected" if rejected else "language_accepted"
            name = f"{module}::{declaration.name}"
            if doc is None:
                errors.append(f"{relative}:{declaration.line}: case {name} has no documentation")
                rules, status = (), None
            else:
                rules, status = doc.rules, doc.status
                if doc.error:
                    errors.append(f"{relative}:{declaration.line}: {doc.error}")
                elif not rules or status is None:
                    errors.append(
                        f"{relative}:{declaration.line}: case {name} has no Rules: or Status:"
                    )
            if suite == "language_rejected" and not rejected:
                errors.append(
                    f"{relative}:{declaration.line}: rejected case {name} has no expect-error"
                )
            if program_kind == "rejected" and case_suite == "language_rejected":
                rejected_programs[program_root] += 1
            cases.append(Case(name, case_suite, declaration, rules, status, declaration_text, relative))
            file_cases.append(cases[-1])

        for doc in all_docs:
            if not doc.rules and doc.status is None and doc.error is None:
                continue
            if doc.declaration is None:
                errors.append(
                    f"{relative}:{line_at(text, doc.start)}: Rules:/Status: is not attached to a declaration"
                )
            elif not any(
                case.declaration.start == doc.declaration.start for case in file_cases
            ):
                errors.append(
                    f"{relative}:{doc.declaration.line}: Rules:/Status: is attached to a non-case"
                )

        def owns_annotation(case, offset):
            # Every annotation of a file that its module line owns is that case's.
            if case.declaration is file_owner:
                return True
            if case.declaration.start <= offset < case.declaration.end:
                return True
            doc = by_declaration.get(case.declaration.start)
            prefix = prefix_spans.get(case.declaration.start)
            if prefix and prefix[0] <= offset < prefix[1]:
                return True
            return bool(
                doc
                and doc.line_comment
                and doc.end <= offset < case.declaration.start
            )

        if allow_rejected:
            for match in EXPECT_ERROR.finditer(text):
                if not any(
                    case.suite == "language_rejected" and owns_annotation(case, match.start())
                    for case in file_cases
                ):
                    errors.append(
                        f"{relative}:{line_at(text, match.start())}: expect-error has no documented case"
                    )
        if suite == "language_accepted" or program_kind == "accepted":
            for match in RUN_STATEMENT.finditer(clean):
                errors.append(
                    f"{relative}:{line_at(text, match.start())}: eval/run in language/accepted"
                )
            for match in EXPECT_ERROR.finditer(text):
                errors.append(
                    f"{relative}:{line_at(text, match.start())}: expect-error in language/accepted"
                )
        if allow_rejected:
            for match in RUN_STATEMENT.finditer(clean):
                if not any(
                    case.suite == "language_rejected"
                    and case.declaration.start <= match.start() < case.declaration.end
                    for case in file_cases
                ):
                    errors.append(
                        f"{relative}:{line_at(text, match.start())}: eval/run outside a rejected declaration"
                    )
        if suite in {"runtime", "runtime_realtime"}:
            for match in EXPECT_ERROR.finditer(text):
                errors.append(
                    f"{relative}:{line_at(text, match.start())}: expect-error under runtime/"
                )
        if suite == "runtime":
            for match in re.finditer(r"\brun\b", clean):
                errors.append(
                    f"{relative}:{line_at(text, match.start())}: run in the ordinary runtime pack"
                )
        for case in file_cases:
            if case.suite == "runtime_realtime" and case.declaration.kind != "integration_test":
                errors.append(
                    f"{relative}:{case.declaration.line}: ordinary test in the real-time tier"
                )
            if case.suite != "runtime_realtime" and case.declaration.kind == "integration_test":
                errors.append(
                    f"{relative}:{case.declaration.line}: integration_test outside runtime/realtime"
                )
            if case.suite == "runtime_realtime" and not re.search(
                r"\brun\b", blank_noncode(case.text)
            ):
                errors.append(
                    f"{relative}:{case.declaration.line}: real-time case has no run"
                )
    for program_root, count in sorted(rejected_programs.items()):
        if count == 0:
            errors.append(
                f"{program_root}: rejected program has no annotated rejection owner"
            )
    return cases, errors


def stated_ranges(text, status):
    """Rule IDs a chapter's prose states to have `status` (proposed or reviewed)."""
    stated = set()
    patterns = (
        rf"\b([A-Z]+)-([0-9]+)\s+(?:to|through)\s+([A-Z]+)-([0-9]+)([^.]{{0,180}}?)\bare\s+{status}\b",
        rf"\b([A-Z]+)-([0-9]+)\s+is\s+{status}\b",
    )
    for match in re.finditer(patterns[0], text, re.DOTALL):
        first_family, first, last_family, last = match.groups()[:4]
        if first_family == last_family:
            stated.update(
                f"{first_family}-{number}"
                for number in range(int(first), int(last) + 1)
            )
    for match in re.finditer(patterns[1], text):
        stated.add(f"{match.group(1)}-{match.group(2)}")
    return stated


def read_rules(root):
    documents = []
    language = root / "spec/hgl_spec/spec/language"
    chapters = sorted(language.glob("*.md")) if language.is_dir() else []
    if not chapters:
        raise ValueError(
            "spec/hgl_spec is uninitialized; run git submodule update --init spec/hgl_spec"
        )
    for path in chapters + sorted((root / "spec").glob("*.md")):
        documents.append((path, path.read_text(encoding="utf-8")))
    rules = {}
    errors = []
    for path, text in documents:
        relative = path.relative_to(root)
        proposed = stated_ranges(text, "proposed")
        reviewed = stated_ranges(text, "reviewed")
        heads = list(RULE_HEAD.finditer(text))
        for index, match in enumerate(heads):
            rule = f"{match.group(1)}-{match.group(2)}"
            if rule in rules:
                errors.append(f"{relative}: duplicate rule ID {rule}")
                continue
            next_rule = heads[index + 1].start() if index + 1 < len(heads) else len(text)
            next_section = text.find("\n## ", match.end())
            end = min(next_rule, next_section if next_section != -1 else len(text))
            body = text[match.start() : end]
            headings = [
                heading
                for heading in text[: match.start()].splitlines()
                if heading.startswith("## ")
            ]
            section_proposed = bool(headings and "proposed" in headings[-1].lower())
            leading_proposed = bool(
                re.match(PROPOSED_SENTENCE, text[match.end() - 1 : end])
            )
            wholly_proposed = section_proposed or leading_proposed or rule in proposed
            has_proposed_sentence = bool(re.search(r"\b" + PROPOSED_SENTENCE, body))
            has_agreed_sentence = bool(re.search(r"\bAgreed:", body))
            if wholly_proposed and not has_agreed_sentence:
                status = "proposed"
            elif has_proposed_sentence or wholly_proposed:
                status = "mixed"
            elif rule in reviewed:
                status = "reviewed"
            else:
                status = "agreed"
            rules[rule] = Rule(str(relative), status)
    return rules, errors


def generate(cases, rules, revision):
    entries = {}
    for rule, definition in rules.items():
        entries[rule] = {
            "source": definition.source,
            "status": definition.status,
            "cases": {suite: [] for suite in SUITES},
        }
    for case in sorted(cases, key=lambda item: (item.name, item.suite)):
        for rule in dict.fromkeys(case.rules):
            entries[rule]["cases"][case.suite].append(case.name)
    counts = Counter(case.suite for case in cases)
    allowances = sorted(
        case.name
        for case in cases
        if case.suite == "runtime" and not RUN_STATEMENT.search(blank_noncode(case.text))
    )
    return {
        "generated_by": "python3 -B scripts/check_conformance.py",
        "language_spec_revision": revision,
        "suite_counts": {suite: counts[suite] for suite in SUITES},
        "cases_with_more_than_three_rules": sum(
            len(case.rules) > 3 for case in cases
        ),
        "rules_named_nowhere": [
            rule
            for rule, entry in entries.items()
            if not any(entry["cases"].values())
        ],
        "runtime_tests_without_eval_or_run": allowances,
        "rules": entries,
    }


def language_revision(root):
    checkout = root / "spec/hgl_spec"
    if not (checkout / ".git").exists():
        raise ValueError(
            "spec/hgl_spec is uninitialized; run git submodule update --init spec/hgl_spec"
        )

    def git(*arguments):
        return subprocess.run(
            ["git", "-C", str(checkout), *arguments],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        ).stdout.strip()

    try:
        top = git("rev-parse", "--show-toplevel")
        revision = git("rev-parse", "HEAD")
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(f"cannot verify spec/hgl_spec revision: {error}") from None
    if Path(top).resolve() != checkout.resolve():
        raise ValueError("spec/hgl_spec is not its own git checkout")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("spec/hgl_spec has no valid HEAD revision")
    return revision


def validate(cases, rules):
    errors = []
    # A name is unique within its suite. A rejected duplicate, such as the
    # later of two tests of one name (TST-2), shares its name with the
    # accepted case it repeats.
    names = set()
    for case in cases:
        if (case.suite, case.name) in names:
            errors.append(f"duplicate case name {case.name}")
        names.add((case.suite, case.name))
        for rule in case.rules:
            if rule not in rules:
                errors.append(f"{case.name}: unknown rule ID {rule}")
        if case.status == "agreed" and any(
            rule in rules and rules[rule].status == "proposed" for rule in case.rules
        ):
            errors.append(f"{case.name}: agreed case names a proposed rule")
    return errors


def report(document):
    counts = document["suite_counts"]
    print(f"language pack, rejected: {counts['language_rejected']} cases")
    print(f"language pack, accepted: {counts['language_accepted']} cases")
    print(f"runtime pack, eval cases: {counts['runtime'] - len(document['runtime_tests_without_eval_or_run'])} cases")
    print(f"runtime pack, value-only allowances: {len(document['runtime_tests_without_eval_or_run'])}")
    print(f"runtime pack, real-time tier: {counts['runtime_realtime']} cases")
    print(f"core_conformance: {counts['core_conformance']} cases")
    print(f"rules: {len(document['rules'])}; named nowhere: {len(document['rules_named_nowhere'])}")
    print(f"cases naming more than three rules: {document['cases_with_more_than_three_rules']}")


def committed_map_errors(root, map_to):
    former_path = root / FORMER_MAP_PATH
    if former_path.exists() or (map_to and Path(map_to).resolve() == former_path):
        return [
            f"{FORMER_MAP_PATH} must be absent because the map is not committed. "
            "Choose another output path."
        ]
    return []


def run(root, map_to=None):
    try:
        cases, case_errors = read_cases(root)
        rules, rule_errors = read_rules(root)
        revision = language_revision(root)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"check_conformance: {error}", file=sys.stderr)
        return 2
    errors = case_errors + rule_errors + committed_map_errors(root, map_to)
    if not case_errors:
        errors += validate(cases, rules)
    if errors:
        for error in errors:
            print(f"check_conformance: {error}", file=sys.stderr)
        return 1
    document = generate(cases, rules, revision)
    if map_to is not None:
        rendered = json.dumps(document, indent=2, sort_keys=True) + "\n"
        if map_to == "-":
            sys.stdout.write(rendered)
            return 0
        try:
            Path(map_to).write_text(rendered, encoding="utf-8")
        except OSError as error:
            print(f"check_conformance: cannot write {map_to}: {error}", file=sys.stderr)
            return 2
    report(document)
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate only, which is also the default; CI and the recipes pass it",
    )
    parser.add_argument(
        "--map",
        metavar="PATH",
        help="also write the rule-to-case map to PATH, or to stdout alone for `-`",
    )
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parent.parent)
    arguments = parser.parse_args(argv)
    return run(arguments.repo_root.resolve(), arguments.map)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
