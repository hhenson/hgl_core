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
# EXPR-18 to EXPR-20: an operator token calls its identity without naming it.
# A default compound assignment is the plain operator. `-`, `in`, `[`, `.` and
# `{` need context, which `sign_calls` reads.
OPERATORS = {
    "+": ("add_",), "*": ("mul_",), "/": ("div_",), "//": ("floordiv_",), "%": ("mod_",),
    "+=": ("iadd_", "add_"), "-=": ("isub_", "sub_"), "*=": ("imul_", "mul_"),
    "/=": ("idiv_", "div_"), "//=": ("ifloordiv_", "floordiv_"), "%=": ("imod_", "mod_"),
    "==": ("eq_",), "!=": ("ne_",), "<": ("lt_",), "<=": ("le_",), ">": ("gt_",), ">=": ("ge_",),
    "<=>": ("compare_",), "&&": ("and_", "all_"), "||": ("or_", "any_"), "!": ("not_",),
}
# Longest first. `..<` is a range and no comparison.
OPERATOR = re.compile(r"\.\.<|" + "|".join(map(re.escape, sorted(OPERATORS, key=len, reverse=True))))
# The tokens that `open_generics` reads. `>=` is one token and closes nothing (GEN-14c).
BRACKET = re.compile(r"\.\.<|<=>|<=|>=|[][(){}<>]")
# The names that take generic arguments (GEN-14): types of the language, and declarations.
GENERIC_TYPES = frozenset(("atomic", "delta", "dict", "endpoint", "list", "properties", "result",
                           "rolling_window", "set", "tuple"))
GENERIC = re.compile(r"\b(?:fn|struct|operator|type|feed|subscribe|request|publish|channel|adaptor)"
                     r"\s+([A-Za-z_]\w*)<")
# A name that stands alone, as where it is bound or read as a value. An application,
# a call and a configuration touch their bracket.
BARE = re.compile(r"(?<![\w.])(?<!::)[A-Za-z_]\w*(?![\w<({]|\s*::)")
# A name that a `<` touches, with its import alias. What follows the dot of a member is
# none, and `...` is no such dot.
OWN_NAME = re.compile(r"(?:(?<![\w.])|(?<=\.\.\.))(?:[A-Za-z_]\w*\s*::\s*)?[A-Za-z_]\w*(?=<)")
# UNIT-2: a selective import, or one under an alias.
IMPORT = re.compile(r"(?m)^[ \t]*use\s+(\w+(?:\s*\.\s*\w+)*)\s*(?:::\s*\{([^}]*)\}|\bas\s+(\w+))")
# The `{1:*}` of `...Ts{1:*}`, whose `*` is no operator.
CARDINALITY = re.compile(r"(?<=[\w>])\{\s*(?:\d+|\d+\s*:\s*\w+|\w+\s*:\s*\*)\s*\}")
# What stands before a `:` in a block, and never in a dictionary's key: the word
# of a declaration, or a line break where one statement ends and another begins.
STATEMENT = re.compile(
    r"^(?:let|var|const|state|cache)\b"
    r"|(?:[)\]}?]|(?<!\w)(?!(?:in|is|as|if|else)\b)\w+)[ \t]*\n\s*(?!(?:in|is|as|else)\b)[\w(\[!{]")
# LEX-10: `in` and `case` may also be names, and the others are reserved.
BEFORE_EXPRESSION = re.compile(
    r"(?<![\w.])(?:(in|case)|return|if|else|switch|when|while|yield|assert|eval|run)\s*$")
ASSIGNMENT = re.compile(r"(?<![=!<>])(?://|[-+*/%])?=(?!=)")
MEMBER = re.compile(r"[\w)\]}?](?:\s*\n\s*)?\.\s*[A-Za-z_]")

# CEVAL-1, CRUN-8, RUN-6: eval/run wire runtime helpers and RunConfig.
# CAP-1: capability keywords inject their core types without naming them.
IMPLICIT_WORDS = {
    "eval": ("replay", "record", "RunConfig"),
    "run": ("record", "RunConfig"),
    "logger": ("Logger",),
    "clock": ("Clock",),
    "scheduler": ("Scheduler",),
    "alarm": ("Alarm",),
    "global_state": ("GlobalState",),
    "run_config": ("RunConfig",),
    "buffer_pool": ("BufferPool",),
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


def joined_code(text, **options):
    """The code of a source, with its continued lines joined (LEX-26)."""
    return mapping.LINE_CONTINUATION.sub(" ", mapping.blank_noncode(text, **options))


def open_generics(code, generics):
    """Write the brackets of generics as parentheses. What is left of `<` and `>` compares.
    A generic's `<` touches its name (LEX-27). At its own level the next `>` closes it
    (GEN-14c), so a `>` inside parentheses compares. After what is not known to be a generic's
    name, or also stands alone here, both signs are left and count as comparisons."""
    generics = (GENERIC_TYPES | generics | set(GENERIC.findall(code))) - set(BARE.findall(code))
    opens = {name.end() for name in OWN_NAME.finditer(code) if "".join(name[0].split()) in generics}
    signs, stack = list(code), []
    for token in BRACKET.finditer(code):
        sign, at = token[0], token.start()
        if sign in ("(", "[", "{") or sign == "<" and at in opens:
            stack.append((sign, at))
        elif sign in (")", "]", "}"):
            while stack and stack.pop()[0] == "<":
                pass  # A `<` that nothing closed compares, as in `(a<b)`.
        elif sign == ">" and stack and stack[-1][0] == "<":
            apart = re.search(r"\S[ \t]+$", code[:at]) and code[at + 1:at + 2].isspace()
            if not apart and not re.match(r"\w", code[at + 1:]):
                signs[stack.pop()[1]], signs[at] = "(", ")"
    return "".join(signs)


def without_requirements(code):
    """Blank each `requires` clause: its signs are constraints and call nothing (GEN-3).
    `sign_calls` has written `=>` as `⇒` and the brackets of generics as parentheses."""
    result, kept = [], 0
    for clause in re.finditer(r"\brequires\b", code):
        if clause.start() < kept:
            continue
        depth, quantified, before, end = 0, False, "requires", len(code)
        for token in re.compile(r"\n|\w+|&&|\|\||\S").finditer(code, clause.end()):
            sign = token[0]
            if depth == 0:
                if sign == "\n":
                    if (before in ("requires", "&&", "||", "!")
                            or code[token.end():].lstrip().startswith(("&&", "||", "⇒", "{"))):
                        continue
                    end = token.start()
                    break
                # A brace is the clause's own after `in` or a quantifier, and else the body.
                if sign in ("⇒", ",", ")", "]", "}") or sign == "{" and before != "in" and not quantified:
                    end = token.start()
                    break
                if re.match(r"(?:each|any)\s+\w+\s+in\b", code[token.start():]):
                    quantified = True
                elif sign == "{":
                    quantified = False
            if sign in "([{":
                depth += 1
            elif sign in ")]}":
                depth -= 1
            if sign != "\n":
                before = sign
        result += [code[kept:clause.start()], " "]
        kept = end
    return "".join(result) + code[kept:]


def collection_calls(code):
    """EXPR-9, EXPR-33: the literals among the braces. Blocks and configuration are none."""
    for brace in re.finditer(r"\{", code):
        before = code[:brace.start()]
        sign = re.search(r"(?:[=⇒(\[,{+*/%<>&|!-]|(?<!:):|\b(?:return|in|eval))\s*$", before)
        if not sign and before.rpartition("\n")[2].strip():
            continue
        body = code[brace.end():mapping.matching_brace(code, brace.start()) - 1]
        # An operator's named entries are its configuration (EXPR-10).
        if re.search(r"(?:[-+*/%<>&|!]|[-+*/%=!<>]=)\s*$", before) and re.match(r"\s*\w+\s*:", body):
            continue
        inner = None
        while inner != body:
            inner, body = body, re.sub(r"\([^()]*\)|\[[^\[\]]*\]|\{[^{}]*\}",
                                       lambda part: "x" if re.search("[A-Za-z_]", part[0]) else "0", body)
        # Only an entry of a set or a key of a dictionary that is a connection
        # makes a call, and a connection has a name.
        keys = [entry.partition(":")[0].strip() for entry in body.split(",") if ":" in entry]
        if ":" not in body:
            if "," in body and re.search(r"[A-Za-z_]", body):
                yield "make_set_"
        elif any(re.search(r"[A-Za-z_]", key) and not STATEMENT.search(key) for key in keys):
            yield "make_dict_"


def place_writes(code):
    """GEN-20, GEN-21: an assignment writes back each level of its place."""
    for sign in ASSIGNMENT.finditer(code):
        place, names = code[:sign.start()].rstrip(), set()
        while True:
            if member := re.search(r"\.\s*[A-Za-z_]\w*$", place):
                place = place[:member.start()].rstrip()
                names.add("setattr_")
            elif place.endswith("]"):
                depth, start = 1, len(place) - 1
                while depth and start:
                    start -= 1
                    depth += {"]": 1, "[": -1}.get(place[start], 0)
                if not re.search(r"[\w)\]}?]$", place[:start]):
                    break  # A list, and no index (LEX-27).
                place = place[:start]
                names.add("setitem_")
            else:
                break
        # In `let x: a.T = v` the type is no place.
        if not re.search(r"(?<!:):\s*\w+$", place):
            yield from names


def index_calls(code):
    """GEN-19: `[` reads a member, or slices when its own level holds `:`."""
    for bracket in re.finditer(r"[\w)\]}?]\[", code):
        depth, pos, top = 1, bracket.end(), []
        while depth and pos < len(code):
            ch = code[pos]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif depth == 1:
                top.append(ch)
            pos += 1
        inside = "".join(top)
        if ":" not in inside:
            yield "getitem_"
        else:
            yield "slice"
            if re.search(r"\w::\w", inside) and not re.search(r"(?<!:):(?!:)", inside):
                yield "getitem_"


def sign_calls(text, generics=frozenset(), *, connections=True):
    """The identities that the signs of code may call. Where only a type would
    tell, as for `Side.buy` and `quote.bid`, the sign counts as a call. `generics`
    holds the generic names in scope that the code itself does not declare."""
    code = joined_code(text, mark_string_ends=True)
    code = re.sub(r"(?<!<)=>", "⇒", code).replace("->", "→")
    code = re.sub(r"(?m)^[ \t]*(?:export[ \t]+)?(?:module|use)\b[^\n{]*(?:\{[^}]*\}.*)?", "", code)
    # Generic arguments may be expressions, as in `f<N + 1>()` (GEN-13).
    code = without_requirements(open_generics(CARDINALITY.sub("", code), generics))
    names = {name for sign in OPERATOR.finditer(code) for name in OPERATORS.get(sign[0], ())}
    for minus in re.finditer(r"-(?!=)", code):
        before = code[:minus.start()]
        word = BEFORE_EXPRESSION.search(before)
        operand = re.search(r"[\w)\]}?]\s*$", before)
        if operand and (not word or word[1]):
            names.add("sub_")
        if not operand or word:
            names.add("neg_")
    # The `in` of a loop, and that before `arg_keys`, are no membership (EXPR-21).
    if re.search(r"\bin\b(?!\s+arg_keys\b)", re.sub(r"\bfor\s+[\w\s,()]+?\s+in\b", " ", code)):
        names.add("in_")
    names.update(index_calls(code))
    if MEMBER.search(code):
        names.add("getattr_")
    names.update(place_writes(code))
    if connections:
        names.update(collection_calls(code))
    return names


def references(text, generics=frozenset(), *, connections=True):
    """The names that code uses, with the identities its signs and keywords call."""
    words = set(re.findall(r"\w+", mapping.blank_noncode(text)))
    words.update(name for word in tuple(words) for name in IMPLICIT_WORDS.get(word, ()))
    return words | sign_calls(text, generics, connections=connections)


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

        self.modules = {}  # The generic names and the constants of each module.
        for path, (_, text) in self.sources.items():
            generics, constants = self.modules.setdefault(mapping.module_name(text, path), (set(), set()))
            generics.update(GENERIC.findall(joined_code(text)))
            constants.update(d.name for d in mapping.declarations(text, mapping.blank_noncode(text))
                             if d.kind == "const")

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
                self.example_names.setdefault(path, set()).update(
                    references(body, self.generics(path, body)))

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

    def generics(self, path, example=""):
        """The generic names in scope in a source (UNIT-10): those of its module, its imports
        and the prelude. A constant or an import hides one of the prelude."""
        text = self.sources[path][1]

        def declared(module):
            generics, constants = self.modules.get(module, (set(), set()))
            return generics - constants, constants

        names = set(declared("core")[0])
        for module, selected, alias in IMPORT.findall(joined_code(text) + "\n" + joined_code(example)):
            exported = declared("".join(module.split()))[0]
            if alias:
                names |= {f"{alias}::{name}" for name in exported}
            else:
                selected = set(re.findall(r"\w+", selected))
                names = names - selected | selected & exported
        own, constants = declared(mapping.module_name(text, path))
        return names - constants | own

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
        # Value code holds no connection, so its literals call no constructor (EXPR-33).
        uses = [(name, references(body, self.generics(path),
                                  connections=not re.match(r"(?:\w+\s+)*const\s+fn\b", body)))
                for path, (group, text) in self.sources.items() if group == "core"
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
                                or not names.isdisjoint(references(body, self.generics(source)))):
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
