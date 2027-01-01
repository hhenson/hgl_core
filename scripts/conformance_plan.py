"""Partition ordinary conformance by whole programs and check the inventory."""

import json
import re
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import check_conformance as mapping
import check_run_output as streams

REJECT = "conformance-rejections"
CPP = "conformance-cpp"
CORE = "core-conformance-cpp"
STEPS = (REJECT, CPP, CORE)
HGRAPH = Path("tests/hgraph")
# EXPR-18 to EXPR-21 and EXPR-33: a sign calls its identity without naming it.
# Signs match as plain text, so `list<T>` counts as `<`: that only selects more.
SIGNS = {
    "+": ("add_", "iadd_"), "-": ("sub_", "isub_", "neg_"), "*": ("mul_", "imul_"),
    "/": ("div_", "idiv_"), "//": ("floordiv_", "ifloordiv_"), "%": ("mod_", "imod_"),
    "==": ("eq_",), "!=": ("ne_",), "<": ("lt_",), "<=": ("le_",), ">": ("gt_",), ">=": ("ge_",),
    "<=>": ("compare_",), "&&": ("and_", "all_"), "||": ("or_", "any_"), "!": ("not_",),
    "[": ("getitem_", "setitem_"), ".": ("getattr_", "setattr_"), "{": ("make_set_", "make_dict_"),
}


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


def references(text):
    """The names that code uses, with the identities its signs call."""
    code = mapping.blank_noncode(text)
    names = set(re.findall(r"\w+", code))
    if "in" in names:
        names.add("in_")
    for sign, identities in SIGNS.items():
        if sign in code:
            names.update(identities)
    return names


def examples(path, text, overloads):
    """SDOC-9. Yield each runnable fence and the code it contributes."""
    if "Examples:" not in text:
        return
    module = mapping.module_name(text, path)
    declarations = mapping.declarations(text, mapping.blank_noncode(text))
    for comment in re.finditer(r"/\*\*(.*?)\*/", text, re.S):
        indent = None
        number = 0
        qualified = None
        lines = iter(enumerate(comment[1].splitlines(), mapping.line_at(text, comment.start())))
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
                    following = text[comment.end():].lstrip()
                    member = re.match(r"(\w+)\s*[:,=]", following)
                    if member:
                        owner = next(d for d in reversed(declarations) if d.start < comment.start())
                        name = f"{owner.name}.{member[1]}"
                    else:
                        name = next(d.name for d in declarations if d.start >= comment.end())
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
        self.sources = {p: data for p, data in sources.items()
                        if not p.is_relative_to(mapping.SUITE_DIRECTORIES["runtime_realtime"])}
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
                self.example_names.setdefault(path, set()).update(references(body))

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
            elif self.unit(path) in runnable:
                step = CPP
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

    def core_users(self, names):
        """Add each core declaration that uses one of the names, directly or through others."""
        names = set(names)
        uses = [(name, references(body)) for group, text in self.sources.values() if group == "core"
                for name, body in definitions(text)]
        while found := {name for name, used in uses if name not in names and not names.isdisjoint(used)}:
            names |= found
        return names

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
                    # A reference anywhere in a companion selects its group, also
                    # one to a core declaration that uses a changed one.
                    before, after = definitions(old or ""), definitions(text)
                    names = self.core_users(name for name, _ in (before - after) + (after - before))
                    names.add("core")
                    for source, (candidate, body) in self.sources.items():
                        if candidate in groups:
                            continue
                        if (not names.isdisjoint(self.example_names.get(source, ()))
                                or not names.isdisjoint(references(body))):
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
