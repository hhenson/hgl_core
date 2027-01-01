"""Partition ordinary conformance by whole programs and check the inventory."""

import json
import re
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import check_conformance as mapping
import check_run_output as streams

REJECT = "conformance-rejections"
# CONF-1: a run and a result for each pack.
LANGUAGE = "conformance-language-cpp"
RUNTIME = "conformance-runtime-cpp"
CORE = "core-conformance-cpp"
STEPS = (REJECT, LANGUAGE, RUNTIME, CORE)
RUNTIME_PACK = "conformance.runtime"
HGRAPH = Path("tests/hgraph")

# What code calls without its name: the symbols of EXPR-18 to EXPR-21, EXPR-33,
# GEN-19 and GEN-20, the nodes an eval or a run wires (CEVAL-1, CRUN-8) with the
# type of its configuration (RUN-6), and the types of capabilities (CAP-1). A
# pattern may match more than the call, such as the `<` of a type: that only
# selects more.
IMPLICIT = [(re.compile(pattern), frozenset(names.split())) for pattern, names in (
    (r"\+", "add_ iadd_"),
    (r"-(?!>)", "sub_ neg_ isub_"),
    (r"\*", "mul_ imul_"),
    (r"/", "div_ floordiv_ idiv_ ifloordiv_"),
    (r"%", "mod_ imod_"),
    (r"==", "eq_"),
    (r"!=", "ne_"),
    (r"!(?!=)", "not_"),
    (r"<", "lt_ le_ compare_"),
    (r"(?<![-=])>", "gt_ ge_"),
    (r"&&", "and_ all_"),
    (r"\|\|", "or_ any_"),
    (r"\bin\b", "in_"),
    (r"\{", "make_set_ make_dict_"),
    (r"\[", "getitem_ setitem_ slice"),
    (r"\.\s*[A-Za-z_]", "getattr_ setattr_"),
    (r"\b(?:eval|run)\b", "replay record RunConfig"),
    (r"\blogger\b", "Logger"),
    (r"\bclock\b", "Clock"),
    (r"\bscheduler\b", "Scheduler"),
    (r"\balarm\b", "Alarm"),
    (r"\bglobal_state\b", "GlobalState"),
    (r"\brun_config\b", "RunConfig"),
    (r"\bbuffer_pool\b", "BufferPool"),
)]


class Site(NamedTuple):
    path: Path
    line: int
    kind: str
    name: str
    owner: str | None = None

    def label(self):
        return f"{self.path}:{self.line} {self.kind} {self.name}"


def rejection_owner(case):
    """The pin labels declaration owners by source location and declaration header."""
    decl = case.declaration
    if case.suite != "language_rejected" or decl.kind == "test":
        return None
    if decl.kind in {"errors", "instantiate"}:
        return decl.kind
    if decl.kind in {"module", "use"}:
        code = mapping.LINE_CONTINUATION.sub(" ", mapping.blank_noncode(case.text))
        header = re.search(r"\b(module|use)\s+(\w+(?:\s*\.\s*\w+)*)(?:\s+part\s+(\w+))?", code)
        if not header:
            raise ValueError(f"{case.path}:{decl.line}: missing {decl.kind} header")
        path = "".join(header[2].split())
        return f"{decl.kind} {path}" + (f" part {header[3]}" if header[3] else "")
    # The driver reports the owner category, omitting export and abstract.
    kind = {"impl const fn": "impl fn", "native impl fn": "native fn",
            "native impl const fn": "native const fn", "abstract struct": "struct"}
    return f"{kind.get(decl.kind, decl.kind)} {decl.name}"


def definitions(body):
    # Preserve a terminal literal in the original slice even though the
    # declaration scanner must ignore braces and keywords inside strings.
    clean = mapping.blank_noncode(body, mark_string_ends=True)
    return Counter((d.name, body[d.start:d.end]) for d in mapping.declarations(body, clean))


def uses(text):
    """The names that code may call, written out or through a symbol."""
    clean = mapping.blank_noncode(text)
    names = set(re.findall(r"\w+", clean))
    return names.union(*(called for pattern, called in IMPLICIT if pattern.search(clean)))


def examples(path, text, overloads):
    """SDOC-9. Yield each runnable fence and the code it contributes."""
    if "Examples:" not in text:
        return
    module = mapping.module_name(text, path)
    comments = []
    declarations = mapping.declarations(text, mapping.blank_noncode(text, comments=comments))
    for start, end, comment in mapping.doc_comments(text, comments):
        indent = None
        number = 0
        qualified = None
        lines = iter(enumerate(comment.splitlines(), mapping.line_at(text, start)))
        for offset, line in lines:
            if not line.strip():
                continue
            depth = len(line) - len(line.lstrip())
            if indent is not None and depth <= indent:
                indent = None
            if line.strip() == "Examples:":
                indent = depth
            elif indent is not None and line.strip().removesuffix(" no-run") in ("~~~hgl", "```hgl"):
                number += 1
                fence = line.strip()[:3]
                body = []
                for _, content in lines:
                    if content.strip() == fence:
                        break
                    body.append(content)
                if line.strip().endswith(" no-run"):
                    continue
                if qualified is None:
                    # Members use the enclosing type and their own name.
                    following = text[end:].lstrip()
                    member = re.match(r"(\w+)\s*[:,=]", following)
                    if member:
                        owner = next((d for d in reversed(declarations) if d.start < start), None)
                    else:
                        owner = next((d for d in declarations if d.start >= end), None)
                    if owner is None:
                        raise ValueError(f"{path}:{offset}: example documents no declaration")
                    name = f"{owner.name}.{member[1]}" if member else owner.name
                    qualified = f"{module}::{name}"
                    overloads[qualified] += 1
                    if overloads[qualified] > 1:
                        qualified += f"~{overloads[qualified]}"
                site = Site(path, offset, "example", f"{qualified}#example-{number}")
                yield site, "\n".join(body)


def compare(expected, actual):
    before, after = Counter(expected), Counter(actual)
    if not before or not after:
        raise ValueError("empty conformance selection")
    if before != after or max(after.values()) != 1:
        raise ValueError(f"inventory mismatch: missing {before-after}, extra {after-before}, "
                         f"duplicates {[k for k, n in after.items() if n > 1]}")


class Plan:
    def __init__(self, root, *, module_suites=mapping.MODULE_SUITES):
        self.root = root
        sources = {}
        cases, errors = mapping.read_cases(root, sources=sources, module_suites=module_suites)
        if errors:
            raise ValueError("\n".join(errors))
        # The compiler checks the real-time tier's files with the runtime pack.
        # Their integration tests stay opt-in (TST-17), so they are no sites.
        realtime = mapping.SUITE_DIRECTORIES["runtime_realtime"]
        self.sources = {p: (RUNTIME_PACK if p.is_relative_to(realtime) else group, text)
                        for p, (group, text) in sources.items()}
        for path in sorted((root / "hgl").rglob("*.hgl")):
            self.sources[path.relative_to(root)] = ("core", path.read_text(encoding="utf-8"))

        self.sites = [
            Site(c.path, c.declaration.line,
                 "rejection" if c.suite == "language_rejected" else "executable", c.name, rejection_owner(c))
            for c in cases if c.suite != "runtime_realtime"
        ]
        # Target layout tests are outside the portable conformance map.
        for path in sorted((root / HGRAPH).rglob("*.hgl")):
            relative = path.relative_to(root)
            text = path.read_text(encoding="utf-8")
            module = mapping.module_name(text, relative)
            self.sources[relative] = (module, text)
            for decl in mapping.declarations(text, mapping.blank_noncode(text)):
                if decl.kind == "test":  # TST-17 leaves integration tests opt-in.
                    self.sites.append(Site(relative, decl.line, "executable", f"{module}::{decl.name}"))

        file_owners = {c.path for c in cases if c.declaration.kind == "module"}
        self.example_names = {}
        overloads = Counter()

        def part(item):
            header = re.search(r"(?m)^module core part (\w+)", item[1][1])
            return header[1] if header else ""

        for path, (_, text) in sorted(self.sources.items(), key=part):
            if path in file_owners:  # TST-18: the whole file is one rejection.
                continue
            for site, body in examples(path, text, overloads):
                self.sites.append(site)
                self.example_names.setdefault(path, set()).update(uses(body))

        self.outputs = streams.load_expectations(root / streams.EXPECTATIONS)
        wanted = {case.name for case in self.outputs}
        owners = [s for s in self.sites if s.kind == "executable" and s.name in wanted]
        compare(wanted, [s.name for s in owners])
        self.sites.extend(s._replace(kind="output") for s in owners)

        # Keep mixed programs together: declaration-owned refusals always run.
        # The fixed rejection module also has a runnable SDOC example. Supply
        # every part to both commands, selecting disjoint owner files there.
        runnable = {self.unit(s.path) for s in self.sites if s.kind != "rejection"}
        self.steps = {step: set() for step in STEPS}
        for path, (group, _) in self.sources.items():
            if group == "core" or path.is_relative_to(streams.TEST_ROOT) or path.is_relative_to(HGRAPH):
                step = CORE
            elif group == RUNTIME_PACK:
                step = RUNTIME
            elif self.unit(path) in runnable:
                step = LANGUAGE
            else:
                step = REJECT
            self.steps[step].add(path)
        compare(self.sites, [s for paths in self.steps.values() for s in self.rows(paths)])

    def unit(self, path):
        group = self.sources[path][0]
        return path if group == "conformance.language.rejected" else group

    def rows(self, paths):
        return [s for s in self.sites if s.path in paths]

    def expand(self, groups):
        return {p for p, (group, _) in self.sources.items() if group in groups}

    def reached(self, names):
        """The core definitions changed, and those that call one through others."""
        calls = [(name, uses(body)) for group, text in self.sources.values() if group == "core"
                 for name, body in definitions(text)]
        reached = set(names)
        while True:
            more = {name for name, called in calls if not reached.isdisjoint(called)} - reached
            if not more:
                return reached
            reached |= more

    def select(self, changes):
        """A/M paths with old text for modified core and stream inputs. None means full."""
        if changes is None:
            return set(self.sources)
        groups = set()
        for status, filename, old in changes:
            path = Path(filename)
            if status not in ("A", "M"):
                return set(self.sources)
            if path == streams.EXPECTATIONS:
                before = json.loads(old) if old else {}
                after = json.loads((self.root / path).read_text(encoding="utf-8"))
                if before.keys() - after.keys():
                    return set(self.sources)
                names = {key for key in after if before.get(key) != after[key]}
                if not names:
                    return set(self.sources)
                groups.update(self.sources[s.path][0] for s in self.sites
                              if s.kind == "output" and s.name in names)
            elif path in self.sources:
                group, text = self.sources[path]
                groups.add(group)
                if group == "core":
                    if status == "M" and not old:
                        return set(self.sources)
                    groups.update(self.sources[s.path][0] for s in self.sites
                                  if s.kind == "rejection")
                    # Compare overloads as a multiset, including removed names.
                    # A reference anywhere in a companion selects its group.
                    before, after = definitions(old or ""), definitions(text)
                    names = self.reached(name for name, _ in (before - after) + (after - before))
                    names.add("core")
                    for source, (candidate, body) in self.sources.items():
                        if candidate in groups:
                            continue
                        if (not names.isdisjoint(self.example_names.get(source, ()))
                                or not names.isdisjoint(uses(body))):
                            groups.add(candidate)
            else:
                return set(self.sources)
        selected = self.expand(groups)
        if not self.rows(selected):
            raise ValueError("empty conformance selection")
        return selected

    def command(self, step, paths, keep):
        inputs = self.expand({self.sources[p][0] for p in paths})
        command = ["toolchain/bin/hgl", "test", "hgl",
                   *sorted(str(p) for p in inputs if self.sources[p][0] != "core")]
        if step == REJECT:
            command += ["--rejections-only"]
        else:
            command += ["--target", "hgraph", "--keep", str(keep)]
        if paths != inputs or (step != REJECT and not any(self.sources[p][0] == "core" for p in paths)):
            for path in sorted(paths):
                command += ["--test-path", str(path)]
        return command
