#!/usr/bin/env python3
r"""Check that open heads add no top-level name twice to one module (#462).

Case pull requests written in parallel add helpers to the same shared modules,
such as `conformance.language.accepted`. Each passes its own gate; the second
of a pair to land fails with `name.duplicate`. This check finds such pairs
before a batch opens, from git alone, with no compiler.

For each head, the declarations it adds are those of its changed `.hgl` files
under the checked paths (default `tests/`) that its merge base with the base
(default `origin/main`) does not have. Declarations the base has gained since
that merge base are compared too, so a head that would clash with what has
already landed is reported against the base.

A declaration counts when it starts an item at the top of its file (column
0, no parenthesis or bracket open, the line before complete), or directly in
an unnamed test context (TST-1), whose helpers share the module's test scope,
one written on the context's own line included. A `\` continuation (LEX-26)
and a line of declaration keywords alone join the next line. Helpers inside a
named test are private to it and are not read. An operator candidate (`impl
fn`, `impl const fn`) binds no name of its own (UNIT-3).

Two declarations of one name in one module, added by two heads, are a
candidate unless exactly one is a test, whose name is no binding (UNIT-6). A
candidate is reported when git's merge of the two heads (`git merge-tree`,
which writes objects and no ref) holds more clashing pairs of the name, for
some two roles, than either head alone. So a declaration both heads carry
from one commit (a stack, or siblings on a shared commit) or insert at one
place is one declaration, and one inserted at two places is two. A pair one
head holds by itself, legal or not, hides no other declaration of the name.
A conflict in another file leaves this reading as it is. When one of the
name's own files conflicts, a candidate is reported unless both declarations
have one file and one text. Heads where one contains the other are not
compared.

A temporal `fn` and a value `const fn` may share a name (UNIT-5), so one head
may add both. Split across two heads the pair is reported: neither author
chose it, and role selection would silently pick between them.

Not read, and so left to the batch gate's compile: a declaration whose name
LEX-5 joins across a line break other than those above; a second declaration
on one line; a cherry-picked stack whose upper head edits the declaration
it carries, which conflicts and is reported.

Heads are revisions, `LABEL=REV` pairs, or `--pulls` for every local
`refs/pull/N/head` the base does not contain; fetch the open heads first. Exit
0 when no name is added twice, 1 when one is (a table names each), 2 when git
fails or a revision is unknown.
"""

import argparse
import itertools
import re
import subprocess
import sys
from collections import Counter, defaultdict, namedtuple

Decl = namedtuple("Decl", "module name role path line span")

MODULE = re.compile(r"module\s+([A-Za-z_][\w.]*)")
DECL = re.compile(
    r"(?:export\s+)?(?P<native>native\s+)?(?:abstract\s+)?(?P<impl>impl\s+)?"
    r"(?P<const>const\s+)?(?P<kind>fn|struct|enum|operator|type|test|integration_test)"
    r"\s+(?P<name>[A-Za-z_]\w*)"
)
CONSTANT = re.compile(r"(?:export\s+)?const\s+(?P<name>[A-Za-z_]\w*)\s*:")
TEST_CONTEXT = re.compile(r"test\s*\{")
KEYWORDS = {
    "export", "native", "abstract", "impl", "const", "fn", "struct", "enum",
    "operator", "type", "test", "integration_test",
}
NOT_A_START = "{})]>.-"
CONTINUES = (",", "(", "[", "<", "=", "+", "-", "*", "/", "%", "&", "|", ":", ".", "->", "=>")
PULL = re.compile(r"refs/pull/(\d+)/head")


def strip(text):
    """Return text with comments and string contents removed, lines kept.

    `#` starts a line comment and `/* ... */` a non-nesting block comment
    (LEX-3). A string is `"..."` or a `\"\"\"` text block (LEX-25); a `\\`
    escapes the next character in either.
    """
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "#":
            end = text.find("\n", i)
            i = n if end < 0 else end
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
            out.append("\n" * text.count("\n", i, end))
            i = end
        elif c == '"':
            block = text.startswith('"""', i)
            j = i + (3 if block else 1)
            while j < n:
                if text[j] == "\\":
                    j += 2
                elif block and text.startswith('"""', j):
                    j += 3
                    break
                elif not block and text[j] in '"\n':
                    j += text[j] == '"'
                    break
                else:
                    j += 1
            j = min(j, n)
            out.append('""' + "\n" * text.count("\n", i, j))
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def role_of(match):
    """Return the namespace role of a declaration match, or None for none."""
    if match.group("impl"):
        return None
    kind = match.group("kind")
    if kind == "fn":
        return "value function" if match.group("const") else "temporal function"
    if kind in ("test", "integration_test"):
        return "test"
    if kind == "type":
        return "native type"
    return kind


def logical_lines(lines):
    """Return [(first line number, text)], joining lines that continue.

    A `\\` before a line break continues the line (LEX-26). A line of
    declaration keywords alone, such as `export const fn`, is incomplete and
    continues onto the next (LEX-5), as does a header before its brace.
    """
    out = []
    i = 0
    while i < len(lines):
        number, text = i + 1, lines[i]
        i += 1
        while i < len(lines):
            tail = text.rstrip()
            words = tail.split()
            if tail.endswith("\\"):
                text = tail[:-1] + " " + lines[i].lstrip()
            elif words and all(w in KEYWORDS for w in words) and lines[i].strip():
                text = tail + " " + lines[i].lstrip()
            else:
                break
            i += 1
        out.append((number, text))
    return out


def declarations(text, path):
    """Return the module-scope declarations of one file as Decls.

    An item starts on a line where no parenthesis or bracket is open and the
    line before does not leave its item incomplete. At the top level it
    starts in column 0; in an unnamed test context, at any indentation, and
    on the context's own line after its brace.
    """
    lines = strip(text).split("\n")
    module = None
    found = []
    starts = []
    depth = 0
    nesting = 0
    in_context = False
    continues = False

    def read(item, number):
        m = DECL.match(item)
        role = role_of(m) if m else None
        if not m:
            m = CONSTANT.match(item)
            role = "constant" if m else None
        if role:
            found.append((number, m.group("name"), role))

    for number, line in logical_lines(lines):
        s = line.strip()
        if not s:
            continues = False
            continue
        top = depth == 0 and not line[0].isspace()
        at_scope = top or (in_context and depth == 1)
        if at_scope and nesting == 0 and not continues and s[0] not in NOT_A_START:
            starts.append(number)
            if top and module is None:
                m = MODULE.match(s)
                if m:
                    module = m.group(1)
            read(s, number)
            m = TEST_CONTEXT.match(s) if top else None
            if m:
                in_context = True
                read(s[m.end():].strip(), number)
        depth += s.count("{") - s.count("}")
        nesting = max(0, nesting + s.count("(") + s.count("[") - s.count(")") - s.count("]"))
        if depth <= 0:
            depth = 0
            in_context = False
        continues = s.endswith(CONTINUES)
    if module is None:
        return []
    starts.append(len(lines) + 1)
    decls = []
    for number, name, role in found:
        end = next(x for x in starts if x > number)
        span = "\n".join(
            line.rstrip() for line in lines[number - 1 : end - 1] if line.strip()
        )
        decls.append(Decl(module, name, role, path, number, span))
    return decls


def clash(role_a, role_b):
    """Whether two heads' declarations of one name in one module clash."""
    return (role_a == "test") == (role_b == "test")


class GitError(Exception):
    pass


class Git:
    """Read commits and blobs of one repository."""

    def __init__(self, repo):
        self.repo = repo
        self.blobs = None

    def run(self, *args, codes=(0,)):
        done = subprocess.run(
            ["git", "-C", self.repo, *args], capture_output=True
        )
        if done.returncode not in codes:
            message = done.stderr.decode(errors="replace").strip()
            raise GitError(f"git {' '.join(args)}: {message}")
        return done

    def commit(self, rev):
        try:
            out = self.run("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
        except GitError:
            raise GitError(f"unknown revision {rev!r}") from None
        return out.stdout.decode().strip()

    def merge_base(self, a, b):
        out = self.run("merge-base", a, b, codes=(0, 1))
        if out.returncode:
            raise GitError(f"no merge base of {a} and {b}")
        return out.stdout.decode().strip()

    def merge(self, a, b):
        """Return (tree, conflicted paths) of merging a and b, writing no ref."""
        out = self.run(
            "merge-tree", "--write-tree", "--no-messages", "--name-only", "-z", a, b,
            codes=(0, 1),
        ).stdout.decode()
        tree, *conflicted = [field for field in out.split("\0") if field]
        return tree, set(conflicted)

    def contains(self, ancestor, descendant):
        out = self.run("merge-base", "--is-ancestor", ancestor, descendant, codes=(0, 1))
        return out.returncode == 0

    def changed(self, old, new, paths):
        """Return [(status, path)] of the .hgl files changed from old to new."""
        out = self.run(
            "diff", "--name-status", "-z", "--no-renames", old, new, "--", *paths
        ).stdout.decode()
        fields = out.split("\0")
        pairs = zip(fields[0::2], fields[1::2])
        return [(s, p) for s, p in pairs if p.endswith(".hgl")]

    def show(self, rev, path):
        if self.blobs is None:
            self.blobs = subprocess.Popen(
                ["git", "-C", self.repo, "cat-file", "--batch"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            )
        self.blobs.stdin.write(f"{rev}:{path}\n".encode())
        self.blobs.stdin.flush()
        header = self.blobs.stdout.readline().decode().split()
        if len(header) == 2 and header[1] == "missing":
            return ""
        if len(header) != 3:
            raise GitError(f"cannot read {rev}:{path}")
        data = self.blobs.stdout.read(int(header[2]) + 1)
        return data[:-1].decode(errors="replace")

    def close(self):
        if self.blobs is not None:
            self.blobs.stdin.close()
            self.blobs.stdout.close()
            self.blobs.wait()

    def pulls(self):
        out = self.run("for-each-ref", "--format=%(refname)", "refs/pull/")
        refs = [r for r in out.stdout.decode().split() if PULL.fullmatch(r)]
        return sorted(refs, key=lambda r: int(PULL.fullmatch(r).group(1)))


def added(git, old, new, paths):
    """Return the Decls that new has and old does not, over changed files."""
    before, after = [], []
    for status, path in git.changed(old, new, paths):
        if status != "A":
            before += declarations(git.show(old, path), path)
        if status != "D":
            after += declarations(git.show(new, path), path)
    by_key = defaultdict(list)
    for d in before:
        by_key[(d.module, d.name, d.role)].append(d)
    grouped = defaultdict(list)
    for d in after:
        grouped[(d.module, d.name, d.role)].append(d)
    result = []
    for key, news in grouped.items():
        olds = by_key.get(key, [])
        if len(news) <= len(olds):
            continue
        kept = Counter((d.path, d.span) for d in olds)
        for d in news:
            if kept[(d.path, d.span)]:
                kept[(d.path, d.span)] -= 1
            else:
                result.append(d)
    return result


def label_of(arg):
    """Return (label, revision) for a head argument."""
    label, sep, rev = arg.partition("=")
    if not sep:
        label, rev = arg, arg
    pull = PULL.fullmatch(rev) if not sep else None
    if pull:
        label = pull.group(1)
    return (f"#{label}" if label.isdigit() else label), rev


def compare(adds_a, adds_b):
    """Return [(a, b)] of added Decls of one name and module whose roles clash."""
    by_name = defaultdict(list)
    for d in adds_b:
        by_name[(d.module, d.name)].append(d)
    return [
        (a, b)
        for a in adds_a
        for b in by_name.get((a.module, a.name), [])
        if clash(a.role, b.role)
    ]


def confirm(git, one, two, pairs):
    """Return the pairs whose name the merge of commits one and two makes clash.

    A name the merge holds once was one declaration: carried by both heads
    from a shared commit or a stack, or inserted by both at one place. A name
    either commit already holds twice is that head's own matter, a legal `fn`
    and `const fn` (UNIT-5) or its own error. So the clashing pairs of the
    name are counted by their two roles, and the merge must hold more of some
    kind than either commit does.
    A conflict elsewhere, in the rule map say, leaves the name's own files
    merged and read. Where one of those files conflicts, a pair counts unless
    both declarations have one file and one text.
    """
    tree, conflicted = git.merge(one, two)
    by_key = defaultdict(list)
    for a, b in pairs:
        by_key[(a.module, a.name)].append((a, b))
    kept = []
    for key, group in by_key.items():
        files = sorted({d.path for pair in group for d in pair})
        if conflicted.intersection(files):
            kept += [(a, b) for a, b in group if (a.path, a.span) != (b.path, b.span)]
            continue

        def clashing(rev):
            decls = [
                d
                for path in files
                for d in declarations(git.show(rev, path), path)
                if (d.module, d.name) == key
            ]
            return Counter(
                tuple(sorted((x.role, y.role)))
                for x, y in itertools.combinations(decls, 2)
                if clash(x.role, y.role)
            )

        if clashing(tree) - (clashing(one) | clashing(two)):
            kept += group
    return kept


def find(git, heads, base, paths):
    """Return {(module, name): {(order, label, path, line)}} of the clashes."""
    tip = git.commit(base)
    entries = []
    for order, (label, rev) in enumerate(heads):
        commit = git.commit(rev)
        if git.contains(commit, tip):
            continue
        mb = git.merge_base(tip, commit)
        entries.append((order, label, commit, mb, added(git, mb, commit, paths)))
    landed = {}
    clashes = defaultdict(set)

    def record(one, two, adds_a, adds_b, a_tag, b_tag):
        pairs = compare(adds_a, adds_b)
        for a, b in confirm(git, one, two, pairs) if pairs else []:
            clashes[(a.module, a.name)].add(a_tag + (a.path, a.line))
            clashes[(a.module, a.name)].add(b_tag + (b.path, b.line))

    for order, label, commit, mb, adds in entries:
        if mb not in landed:
            landed[mb] = added(git, mb, tip, paths) if mb != tip else []
        record(commit, tip, adds, landed[mb], (order, label), (len(heads), base))
    for one, two in itertools.combinations(entries, 2):
        if git.contains(one[2], two[2]) or git.contains(two[2], one[2]):
            continue
        record(one[2], two[2], one[4], two[4], one[:2], two[:2])
    return clashes


def table(clashes):
    rows = ["| Name | Module | Heads |", "| --- | --- | --- |"]
    for module, name in sorted(clashes, key=lambda k: (k[0], k[1])):
        cells = []
        for _, label, path, line in sorted(clashes[(module, name)]):
            cells.append(f"{label} `{path.rsplit('/', 1)[-1]}:{line}`")
        rows.append(f"| `{name}` | `{module}` | {', '.join(cells)} |")
    return "\n".join(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("heads", nargs="*", help="REV or LABEL=REV")
    parser.add_argument("--pulls", action="store_true",
                        help="also check every local refs/pull/N/head")
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--path", action="append", dest="paths",
                        help="path to check (default tests/); repeatable")
    parser.add_argument("-C", dest="repo", default=".", help="repository")
    args = parser.parse_args(argv)
    paths = args.paths or ["tests/"]
    git = Git(args.repo)
    try:
        heads = [label_of(h) for h in args.heads]
        if args.pulls:
            heads += [label_of(r) for r in git.pulls()]
        clashes = find(git, heads, args.base, paths)
    except GitError as error:
        print(f"check_case_names: {error}", file=sys.stderr)
        return 2
    finally:
        git.close()
    if clashes:
        print(table(clashes))
        print(f"\n{len(clashes)} top-level name(s) added twice to one module.")
        return 1
    print(f"No top-level name added twice across {len(heads)} head(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
