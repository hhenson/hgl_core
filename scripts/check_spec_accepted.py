#!/usr/bin/env python3
"""Compile the HGL fragments that core's specification calls accepted.

Also compiles every complete module (a fence whose first line is `module`)
that no label calls accepted, unless it holds an `# expect-error` line.

Fails, rather than skip it, on an `hgl` fence whose label starts with `Accepted`
in a form not read, and on an `hgl` fence not opened with ```` ```hgl ```` alone.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path


@dataclasses.dataclass(frozen=True)
class Fragment:
    path: str
    line: int
    source_line: int
    text: str
    ordinal: int = 1

    @property
    def location(self) -> str:
        return f"{self.path}:{self.line}"

    @property
    def key(self) -> str:
        return f"{self.path}#{self.ordinal}"


@dataclasses.dataclass(frozen=True)
class Scope:
    prefix: tuple[str, ...] = ()
    suffix: tuple[str, ...] = ()
    body: str = "declarations"


@dataclasses.dataclass(frozen=True)
class ExpectedDiagnostic:
    code: str
    line: int

    def __str__(self) -> str:
        return f"{self.code}@{self.line}"


@dataclasses.dataclass(frozen=True)
class Entry:
    scope: Scope | None = None
    unsupported: str | None = None
    diagnostics: tuple[ExpectedDiagnostic, ...] = ()
    supported_excludes: tuple[int, ...] = ()


def accepted_label(lines: list[str], opening: int) -> bool:
    previous = opening - 1
    while previous >= 0 and not lines[previous].strip():
        previous -= 1
    if previous < 0:
        return False
    start = previous
    while start > 0 and lines[start - 1].strip():
        start -= 1
    for index in range(previous, start - 1, -1):
        if re.match(r"^\s*#{1,6}\s+", lines[index]):
            return index == previous and bool(
                re.fullmatch(r"#{1,6}\s+Accepted illustration", lines[index].strip())
            )
    label = "\n".join(lines[start : previous + 1]).strip()
    return bool(
        re.match(
            r"^Accepted (?:"
            r"illustration(?:\s*[:,;]| of\b)"
            r"|fragments?\s*[:,;]"
            r"|expression fragments(?:\s*[:,;]| for [A-Z]+-[0-9]+,)"
            r"|value-function fragments?(?:\s*[:,;]| using\b)"
            r")",
            label,
        )
    )


def claims_accepted(lines: list[str], opening: int) -> bool:
    """The label before a fence starts with `Accepted`, in any words or markup."""
    previous = opening - 1
    while previous >= 0 and not lines[previous].strip():
        previous -= 1
    start = previous
    while start > 0 and lines[start - 1].strip():
        start -= 1
    # The label is the paragraph, or what follows the last heading in it.
    for index in range(previous, start - 1, -1):
        if re.match(r"^\s*#{1,6}\s+", lines[index]):
            start = min(index + 1, previous)
            break
    return previous >= 0 and bool(
        re.match(r"^[\s#>*_+-]*(?:[0-9]+[.)][\s*_]*)?Accepted\b", lines[start])
    )


def unread_hgl_fence(line: str) -> bool:
    """`line` opens an `hgl` fence in Markdown, though not as ```` ```hgl ````."""
    fence = re.match(r"^\s*(?:(?:>|[-*+]\s|[0-9]+[.)]\s)\s*)*(`{3,}|~{3,})\s*(.*)$", line)
    if fence is None or line.strip() == "```hgl":
        return False
    mark, info = fence.groups()
    # A backtick in the info string makes the line inline code, not a fence.
    if mark.startswith("`") and "`" in info:
        return False
    return bool(re.match(r"\{?\.?hgl(?![\w-])", info, re.IGNORECASE))


def complete_module(body: list[str]) -> bool:
    """A fence whose first line opens a module and states no deliberate rejection."""
    return bool(body) and bool(re.match(r"module\b", body[0])) and not any(
        re.match(r"\s*#\s*expect-error\b", line) for line in body
    )


def find_fragments(root: Path) -> list[Fragment]:
    fragments = []
    ordinals = Counter()
    for path in sorted((root / "spec").glob("*.md")):
        lines = path.read_text(encoding="utf-8").splitlines()
        index = 0
        while index < len(lines):
            opening = lines[index]
            if opening.strip() != "```hgl":
                if unread_hgl_fence(opening):
                    raise ValueError(
                        f"{path.relative_to(root)}:{index + 1}: HGL fence is not read; "
                        "open it with ```hgl alone"
                    )
                index += 1
                continue
            indent = opening[: len(opening) - len(opening.lstrip())]
            close = index + 1
            while close < len(lines):
                candidate = lines[close]
                if candidate.startswith(indent) and candidate[len(indent) :].strip() == "```":
                    break
                close += 1
            if close == len(lines):
                raise ValueError(f"{path.relative_to(root)}:{index + 1}: unclosed HGL fence")
            body = [
                line[len(indent) :] if line.startswith(indent) else line
                for line in lines[index + 1 : close]
            ]
            accepted = accepted_label(lines, index)
            if not accepted and claims_accepted(lines, index):
                raise ValueError(
                    f"{path.relative_to(root)}:{index + 1}: HGL fence has an `Accepted` label "
                    "in a form that is not read"
                )
            if accepted or complete_module(body):
                relative_path = path.relative_to(root).as_posix()
                ordinals[relative_path] += 1
                fragments.append(
                    Fragment(
                        relative_path,
                        index + 1,
                        index + 2,
                        "\n".join(body) + "\n",
                        ordinals[relative_path],
                    )
                )
            index = close + 1
    return fragments


def string_list(value: object, field: str, location: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"{location}: {field} must be a list of strings")
    return tuple(value)


def unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """A JSON object, refusing the repeated key that `json` would resolve to its last value."""
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"repeated key {key!r}")
        data[key] = value
    return data


def load_manifest(path: Path) -> dict[str, Entry]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read {path}: {error}") from None
    if not isinstance(document, dict) or set(document) != {"fragments"}:
        raise ValueError(f"{path}: expected an object containing only 'fragments'")
    raw_entries = document["fragments"]
    if not isinstance(raw_entries, dict):
        raise ValueError(f"{path}: fragments must be an object")
    entries = {}
    for location, raw in raw_entries.items():
        if not isinstance(raw, dict) or not raw.keys() <= {
            "scope",
            "unsupported",
            "diagnostics",
            "supported_excludes",
        }:
            raise ValueError(f"{path}: {location}: unknown entry fields")
        if not isinstance(location, str) or not re.fullmatch(r"spec/[^#]+\.md#[1-9][0-9]*", location):
            raise ValueError(f"{path}: invalid fragment key {location!r}")
        scope = None
        if "scope" in raw:
            raw_scope = raw["scope"]
            if not isinstance(raw_scope, dict) or not raw_scope.keys() <= {"prefix", "suffix", "body"}:
                raise ValueError(f"{path}: {location}: invalid scope")
            body = raw_scope.get("body", "declarations")
            if body not in {"declarations", "statements", "expressions"}:
                raise ValueError(f"{path}: {location}: invalid scope body {body!r}")
            scope = Scope(
                string_list(raw_scope.get("prefix", []), "prefix", location),
                string_list(raw_scope.get("suffix", []), "suffix", location),
                body,
            )
        unsupported = raw.get("unsupported")
        if unsupported is not None and (not isinstance(unsupported, str) or not unsupported.strip()):
            raise ValueError(f"{path}: {location}: unsupported must be a nonempty reason")
        raw_diagnostics = raw.get("diagnostics", [])
        if not isinstance(raw_diagnostics, list):
            raise ValueError(f"{path}: {location}: diagnostics must be a list")
        diagnostics = []
        for raw_diagnostic in raw_diagnostics:
            if (
                not isinstance(raw_diagnostic, dict)
                or set(raw_diagnostic) != {"code", "line"}
                or not isinstance(raw_diagnostic["code"], str)
                or not re.fullmatch(r"[a-z][a-z0-9_.]*", raw_diagnostic["code"])
                or not isinstance(raw_diagnostic["line"], int)
                or isinstance(raw_diagnostic["line"], bool)
                or raw_diagnostic["line"] < 1
            ):
                raise ValueError(f"{path}: {location}: invalid source-located diagnostic")
            diagnostics.append(ExpectedDiagnostic(raw_diagnostic["code"], raw_diagnostic["line"]))
        if unsupported is not None and not diagnostics:
            raise ValueError(f"{path}: {location}: unsupported requires source-located diagnostics")
        if diagnostics and unsupported is None:
            raise ValueError(f"{path}: {location}: diagnostics require unsupported")
        raw_excludes = raw.get("supported_excludes", [])
        if not isinstance(raw_excludes, list) or any(
            not isinstance(line, int) or isinstance(line, bool) or line < 1
            for line in raw_excludes
        ):
            raise ValueError(f"{path}: {location}: supported_excludes must be source line numbers")
        excludes = tuple(raw_excludes)
        if len(set(excludes)) != len(excludes):
            raise ValueError(f"{path}: {location}: duplicate supported_excludes line")
        if excludes and unsupported is None:
            raise ValueError(f"{path}: {location}: supported_excludes require unsupported")
        entries[location] = Entry(scope, unsupported, tuple(diagnostics), excludes)
    return entries


def manifest_errors(fragments: list[Fragment], entries: dict[str, Entry]) -> list[str]:
    by_key = {fragment.key: fragment for fragment in fragments}
    if len(by_key) != len(fragments):
        raise ValueError("duplicate accepted fragment key")
    errors = [
        f"{key}: manifest entry has no accepted HGL fragment"
        for key in sorted(entries.keys() - by_key.keys())
    ]
    for key, entry in entries.items():
        fragment = by_key.get(key)
        if fragment is None:
            continue
        last_line = len(fragment.text.splitlines())
        for diagnostic in entry.diagnostics:
            if not 1 <= diagnostic.line <= last_line:
                source_line = fragment.source_line + diagnostic.line - 1
                errors.append(f"{fragment.location}: diagnostic line {source_line} is outside the fragment")
        for excluded in entry.supported_excludes:
            if not 1 <= excluded <= last_line:
                source_line = fragment.source_line + excluded - 1
                errors.append(
                    f"{fragment.location}: supported_excludes line {source_line} is outside the fragment"
                )
    return errors


def render_fragment(
    fragment: Fragment,
    entry: Entry,
    excludes: frozenset[int] = frozenset(),
) -> tuple[str, dict[int, int]]:
    complete_module = bool(re.match(r"\s*module\b", fragment.text))
    if complete_module and not excludes:
        return fragment.text, {
            index: fragment.source_line + index - 1
            for index in range(1, len(fragment.text.splitlines()) + 1)
        }

    stem = re.sub(r"[^A-Za-z0-9_]", "_", Path(fragment.path).stem)
    lines = [] if complete_module else [f"module accepted_spec.{stem}_{fragment.line}", ""]
    line_map: dict[int, int] = {}
    scope = entry.scope or Scope()
    lines.extend(scope.prefix)
    for offset, source in enumerate(fragment.text.splitlines()):
        source_line = fragment.source_line + offset
        if source_line in excludes:
            continue
        generated_line = len(lines) + 1
        line_map[generated_line] = source_line
        if scope.body == "expressions" and source.strip():
            if source.lstrip().startswith("#"):
                lines.append(f"    {source}")
            else:
                lines.append(f"    let accepted_expression_{offset + 1} = {source}")
        elif scope.body == "statements":
            lines.append(f"    {source}" if source else "")
        else:
            lines.append(source)
    lines.extend(scope.suffix)
    return "\n".join(lines) + "\n", line_map


def resolve_hgl(cli_value: str | None) -> str:
    candidate = cli_value or os.environ.get("HGL_BIN") or "hgl"
    if os.path.sep in candidate:
        if not os.path.isfile(candidate) or not os.access(candidate, os.X_OK):
            raise ValueError(f"hgl binary is not executable: {candidate}")
        return candidate
    found = shutil.which(candidate)
    if found is None:
        raise ValueError("hgl compiler not found; pass --hgl, set HGL_BIN, or add hgl to PATH")
    return found


def diagnostic_source_line(
    diagnostic: dict,
    generated_path: Path,
    line_map: dict[int, int],
) -> int | None:
    location = diagnostic.get("primary") or diagnostic.get("location") or {}
    file_name = location.get("file") or location.get("path")
    start = location.get("start") or {}
    line = start.get("line") if start else location.get("line")
    if not file_name or not isinstance(line, int):
        return None
    try:
        same_file = Path(file_name).resolve() == generated_path.resolve()
    except OSError:
        same_file = False
    return line_map.get(line + 1) if same_file else None


def diagnostic_signatures(
    document: dict,
    generated_path: Path,
    line_map: dict[int, int],
) -> Counter[ExpectedDiagnostic]:
    signatures = Counter()
    for diagnostic in document.get("diagnostics", []):
        if not isinstance(diagnostic, dict):
            continue
        if str(diagnostic.get("severity", "error")).lower() != "error":
            continue
        signatures[
            ExpectedDiagnostic(
                diagnostic.get("code", "compiler.error"),
                diagnostic_source_line(diagnostic, generated_path, line_map) or -1,
            )
        ] += 1
    return signatures


def print_diagnostics(
    fragment: Fragment,
    generated_path: Path,
    line_map: dict[int, int],
    document: dict,
) -> None:
    diagnostics = document.get("diagnostics", [])
    if not diagnostics:
        return
    for diagnostic in diagnostics:
        if not isinstance(diagnostic, dict):
            continue
        code = diagnostic.get("code", "compiler.error")
        message = diagnostic.get("message", "compiler rejected the fragment")
        location = diagnostic.get("primary") or diagnostic.get("location") or {}
        source = fragment.location
        file_name = location.get("file") or location.get("path")
        start = location.get("start") or {}
        line = start.get("line") if start else location.get("line")
        if file_name and isinstance(line, int):
            try:
                same_file = Path(file_name).resolve() == generated_path.resolve()
            except OSError:
                same_file = False
            if same_file and line + 1 in line_map:
                source = f"{fragment.path}:{line_map[line + 1]}"
            else:
                source = f"{file_name}:{line + 1}"
        elif file_name:
            source = str(file_name)
        print(f"{source}: {code}: {message}", file=sys.stderr)


def compile_fragment(
    hgl: str,
    core_dir: Path,
    workspace: Path,
    fragment: Fragment,
    entry: Entry,
) -> tuple[int, str]:
    def invoke(suffix: str, excludes: frozenset[int] = frozenset()):
        case_dir = workspace / f"{Path(fragment.path).stem}_{fragment.line}{suffix}"
        case_dir.mkdir()
        generated_path = case_dir / Path(fragment.path).with_suffix(".hgl").name
        source, line_map = render_fragment(fragment, entry, excludes)
        generated_path.write_text(source, encoding="utf-8")
        try:
            process = subprocess.run(
                [hgl, "check", "--json", str(core_dir), str(case_dir)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
        except OSError as error:
            print(f"{fragment.location}: cannot invoke compiler: {error}", file=sys.stderr)
            return 2, {}, generated_path, line_map
        if process.returncode not in {0, 1}:
            print(f"{fragment.location}: compiler exited {process.returncode}", file=sys.stderr)
            print((process.stderr or process.stdout)[:12000], file=sys.stderr)
            return 2, {}, generated_path, line_map
        try:
            document = json.loads(process.stdout)
        except json.JSONDecodeError:
            print(f"{fragment.location}: compiler produced no JSON diagnostics", file=sys.stderr)
            print((process.stderr or process.stdout)[:12000], file=sys.stderr)
            return 2, {}, generated_path, line_map
        return process.returncode, document, generated_path, line_map

    returncode, document, generated_path, line_map = invoke("")
    if returncode == 2:
        return 2, "error"
    actual = diagnostic_signatures(document, generated_path, line_map)
    if entry.unsupported is not None:
        if returncode == 0:
            print(
                f"{fragment.location}: stale unsupported entry: compiler now accepts the fragment",
                file=sys.stderr,
            )
            return 1, "failed"
        expected = Counter(
            ExpectedDiagnostic(diagnostic.code, fragment.source_line + diagnostic.line - 1)
            for diagnostic in entry.diagnostics
        )
        missing = expected - actual
        unexpected = actual - expected
        if missing or unexpected:
            details = []
            if missing:
                details.append("missing: " + ", ".join(sorted(map(str, missing.elements()))))
            if unexpected:
                details.append("unexpected: " + ", ".join(sorted(map(str, unexpected.elements()))))
            print(
                f"{fragment.location}: unsupported fragment diagnostics differ; "
                + "; ".join(details),
                file=sys.stderr,
            )
            print_diagnostics(fragment, generated_path, line_map, document)
            return 1, "failed"
        if entry.supported_excludes:
            returncode, document, generated_path, line_map = invoke(
                "_supported",
                frozenset(fragment.source_line + line - 1 for line in entry.supported_excludes),
            )
            if returncode == 2:
                return 2, "error"
            if returncode != 0:
                print(f"{fragment.location}: supported portion was rejected", file=sys.stderr)
                print_diagnostics(fragment, generated_path, line_map, document)
                return 1, "failed"
        return 0, "unsupported"
    if returncode != 0:
        print(f"{fragment.location}: accepted fragment was rejected", file=sys.stderr)
        print_diagnostics(fragment, generated_path, line_map, document)
        return 1, "failed"
    return 0, "scoped" if entry.scope is not None else "passed"


def run(root: Path, hgl: str, manifest: Path, core_dir: Path) -> int:
    try:
        fragments = find_fragments(root)
        entries = load_manifest(manifest)
        errors = manifest_errors(fragments, entries)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"check_spec_accepted: {error}", file=sys.stderr)
        return 2
    if errors:
        for error in errors:
            print(f"check_spec_accepted: {error}", file=sys.stderr)
        return 1
    if not fragments:
        print("check_spec_accepted: no accepted HGL fragments found", file=sys.stderr)
        return 1

    counts = {"passed": 0, "scoped": 0, "unsupported": 0, "failed": 0, "error": 0}
    with tempfile.TemporaryDirectory(prefix="check-spec-accepted-") as temporary:
        for fragment in fragments:
            result, kind = compile_fragment(
                hgl,
                core_dir,
                Path(temporary),
                fragment,
                entries.get(fragment.key, Entry()),
            )
            counts[kind] += 1
            if result == 2:
                return 2
    print(
        "accepted spec fragments: "
        f"{counts['passed']} passed, {counts['scoped']} passed with scope, "
        f"{counts['unsupported']} known unsupported, {counts['failed']} failed"
    )
    return 1 if counts["failed"] else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--hgl", help="compiler path (default: $HGL_BIN or hgl on PATH)")
    parser.add_argument("--manifest", type=Path, help="scope and unsupported-fragment manifest")
    parser.add_argument("--core-dir", type=Path, help="core HGL source directory")
    arguments = parser.parse_args(argv)
    root = arguments.repo_root.resolve()
    manifest = arguments.manifest or root / "scripts/spec_accepted_fragments.json"
    core_dir = arguments.core_dir or root / "hgl"
    try:
        hgl = resolve_hgl(arguments.hgl)
    except ValueError as error:
        print(f"check_spec_accepted: {error}", file=sys.stderr)
        return 2
    return run(root, hgl, manifest, core_dir.resolve())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
