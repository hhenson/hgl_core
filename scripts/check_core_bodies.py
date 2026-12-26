#!/usr/bin/env python3
"""Check HGL bodies in core for operator calls that a program can redirect.

Under GEN-4 and GEN-5 (program-wide candidate selection; hhenson/hgl_spec#296),
a program can declare a candidate for any exported operator on core-owned types.
This tool never ranks candidates. It excludes a candidate only when it can prove:
  - its phase is excluded for the call context;
  - a concrete operand type neither equals nor widens to its parameter;
  - its `requires` condition evaluates false;
  - a known requested result differs from its return type.
Spreads, pack cardinalities, type packs, caller type parameters, unknown operands,
and unevaluated conditions prove nothing and never exclude a candidate. A nested
call has a known type only when every candidate that may answer gives that type;
otherwise it is unresolved. A call is protected only by a concrete core candidate
of the required phase whose operands and result match and whose condition is true.

This tool parses core's `.hgl` files via `hgl tree`, indexes every exported
operator, core-owned type, and concrete vs generic core candidate, and audits
every non-native HGL body in core for calls to exported operators that are not
authorized by the body's positive `requires` constraints or protected by such a
candidate. Unresolved calls cannot be absorbed by the baseline.
It audits in the same way the expressions a declaration holds outside a body:
`expect` conditions, the defaults of parameters, configuration, `const` generic
parameters and fields, and the values of constants, enum members and operator
properties. An expression in any other kind of item is unresolved. `requires`
conditions and constants inside types are not audited.
An exported operator given as a function (FN-17) is judged as a call with the
parameter types and the result of the function type that takes it.
Brackets with a connection entry are judged only under a known list, set or
dict type.

Optionally (`--check-switch-eq`), it also checks `switch` statements whose
selector type is a core-owned type lacking a concrete `eq_` candidate (CTRL-6).
Brackets on a list, a dictionary or a tuple and dots on a struct are not
judged: a read or an assignment through one binds core's candidate whatever a
program declares, but for a read of a hook's child, which calls none (GEN-19c;
GEN-19d; GEN-19, condition 6; GEN-20, condition 4; CORE-11).
A bracket or a dot read whose operand is a `T?` or a `result` of one of those
is closed in the same way (GEN-19e, conditions 1 and 4-6; CORE-11). An
assignment by brackets or a dot through a place that holds a `T?` is closed as
the `T`'s is, and is not judged for that reason (GEN-20g, condition 1; CORE-11);
one through a `result` rejects (GEN-20g, condition 5).

Exit codes:
  0  No unexpected findings, stale baseline entries, or unresolved calls.
  1  One or more unexpected findings, stale baseline entries, or unresolved calls.
  2  Tool invocation, parser, or internal error.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path


TRIVIA_KINDS = frozenset(
    {
        "Whitespace",
        "Newline",
        "LineContinuation",
        "LineComment",
        "BlockComment",
        "DocComment",
    }
)

BUILTIN_SCALAR_TYPES = frozenset(
    {
        "i64",
        "f64",
        "bool",
        "str",
        "bytes",
        "date",
        "time",
        "datetime",
        "civil_datetime",
        "timezone",
        "zoned_datetime",
        "zoned_time",
        "duration",
        "tenor",
        "Type",
        "error",
        "signal",
        "any",
    }
)

BUILTIN_TYPE_CONSTRUCTORS = frozenset(
    {
        "list",
        "set",
        "dict",
        "tuple",
        "result",
        "delta",
        "endpoint",
        "rolling_window",
        "ref",
        "atomic",
    }
)

BINARY_SYMBOL_TO_OPERATOR = {
    "+": "add_",
    "-": "sub_",
    "*": "mul_",
    "/": "div_",
    "//": "floordiv_",
    "%": "mod_",
    "==": "eq_",
    "!=": "ne_",
    "<": "lt_",
    "<=": "le_",
    ">": "gt_",
    ">=": "ge_",
    "<=>": "compare_",
    "&&": "and_",
    "||": "or_",
}

COMPOUND_ASSIGN_TO_OPERATOR = {
    "+=": "add_",
    "-=": "sub_",
    "*=": "mul_",
    "/=": "div_",
    "//=": "floordiv_",
    "%=": "mod_",
}

UNARY_SYMBOL_TO_OPERATOR = {
    "-": "neg_",
    "!": "not_",
}

INJECTED_CAPABILITY_TYPES = {
    "clock": "Clock",
    "global_state": "GlobalState",
    "logger": "Logger",
    "scheduler": "Scheduler",
    "alarm": "Alarm",
}

TREE_LINE_RE = re.compile(r"^( *)([A-Za-z0-9_]+)@(\d+)\.\.(\d+)(?: .*)?$")
TYPE_NODE_KINDS = frozenset(
    {
        "ScalarType",
        "NamedType",
        "ListType",
        "SetType",
        "DictType",
        "TupleType",
        "ResultType",
        "DeltaType",
        "EndpointType",
        "RollingWindowType",
        "NullableType",
        "ErrorType",
        "SignalType",
        "FunctionType",
        "AtomicType",
        "PackType",
        "PackMemberType",
    }
)

# The items whose expressions `BodyAuditor` audits.
AUDITED_ITEM_KINDS = frozenset(
    {
        "FnDecl",
        "NativeFnDecl",
        "OperatorDecl",
        "ConstantDecl",
        "StructDecl",
        "EnumDecl",
    }
)

# Expressions that can call an operator, themselves or through a part. A
# literal or a name calls none.
CALLING_EXPRESSION_KINDS = frozenset(
    {
        "ParenExpr",
        "TupleExpr",
        "SequenceExpr",
        "SetExpr",
        "KeyedExpr",
        "ListComprehension",
        "PackComprehension",
        "PackKeyMembership",
        "RangeExpr",
        "TypedConstructor",
        "UndecidedConstructor",
        "FunctionReference",
        "DeltaConstructor",
        "TypeCall",
        "TypeOfExpr",
        "FnExpr",
        "IfExpr",
        "EvalExpr",
        "RunExpr",
        "Block",
        "CallExpr",
        "IndexExpr",
        "MemberExpr",
        "UnaryExpr",
        "BinaryExpr",
    }
)


@dataclasses.dataclass
class Node:
    kind: str
    start: int
    end: int
    children: list["Node"] = dataclasses.field(default_factory=list)

    def text(self, source_bytes: bytes) -> str:
        return source_bytes[self.start : self.end].decode("utf-8")

    def significant_children(self) -> list["Node"]:
        return [c for c in self.children if c.kind not in TRIVIA_KINDS]

    def first_child(self, kind: str) -> "Node | None":
        for c in self.children:
            if c.kind == kind:
                return c
        return None

    def children_of(self, kind: str) -> list["Node"]:
        return [c for c in self.children if c.kind == kind]


@dataclasses.dataclass(frozen=True)
class SourceFileInfo:
    rel_path: str
    abs_path: Path
    source_bytes: bytes
    line_starts: tuple[int, ...]
    root: Node

    def line_col(self, offset: int) -> tuple[int, int]:
        lo, hi = 0, len(self.line_starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.line_starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        line_start = self.line_starts[lo]
        col = len(self.source_bytes[line_start:offset].decode("utf-8", errors="replace")) + 1
        return lo + 1, col


@dataclasses.dataclass(frozen=True)
class OptionParamSpec:
    name: str
    type_str: str
    has_default: bool
    default_value: str | None


@dataclasses.dataclass(frozen=True)
class ParamSpec:
    name: str
    type_str: str
    is_pack: bool
    is_named_pack: bool
    is_const: bool
    has_default: bool
    default_value: str | None = None
    pack_element_type: str | None = None


@dataclasses.dataclass(frozen=True)
class ReqExpr:
    pass


@dataclasses.dataclass(frozen=True)
class ReqBinary(ReqExpr):
    op: str  # "&&" | "||"
    left: ReqExpr
    right: ReqExpr


@dataclasses.dataclass(frozen=True)
class ReqNot(ReqExpr):
    inner: ReqExpr


@dataclasses.dataclass(frozen=True)
class ReqCompare(ReqExpr):
    op: str  # "==" | "!="
    lhs: str
    rhs: str
    lhs_is_literal: bool = False
    rhs_is_literal: bool = False


@dataclasses.dataclass(frozen=True)
class ReqIn(ReqExpr):
    lhs: str
    members: tuple[str, ...]
    lhs_is_literal: bool = False
    members_is_literal: tuple[bool, ...] = ()


@dataclasses.dataclass(frozen=True)
class ReqUnknown(ReqExpr):
    raw: str


@dataclasses.dataclass(frozen=True)
class CandidateSpec:
    op: str
    phase: str  # "const" | "temporal"
    rel_path: str
    line: int
    signature: str
    generic_type_params: frozenset[str]
    const_generic_params: tuple[OptionParamSpec, ...]
    config_params: tuple[OptionParamSpec, ...]
    value_params: tuple[ParamSpec, ...]
    return_type: str | None
    requires_expr: ReqExpr | None
    is_native: bool

    @property
    def inferred_const_params(self) -> frozenset[str]:
        if not self.const_generic_params:
            return frozenset()
        param_idents: set[str] = set()
        for p in self.value_params:
            param_idents |= type_identifiers(p.type_str)
        return frozenset(o.name for o in self.const_generic_params if o.name in param_idents)

    @property
    def all_generic_params(self) -> frozenset[str]:
        return self.generic_type_params | self.inferred_const_params

    @property
    def is_concrete(self) -> bool:
        return len(self.all_generic_params) == 0


@dataclasses.dataclass(frozen=True)
class PlainFnSpec:
    name: str
    phase: str  # "const" | "temporal"
    generic_type_params: frozenset[str]
    value_params: tuple[ParamSpec, ...]
    return_type: str | None


@dataclasses.dataclass(frozen=True)
class RequiredOp:
    op: str
    arg_types: tuple[str, ...]
    return_type: str | None


@dataclasses.dataclass(frozen=True)
class ExprInfo:
    ty: str | None
    is_temporal: bool = False
    entries: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class Finding:
    kind: str  # "operator_call" | "switch_eq"
    file: str
    line: int
    col: int
    body: str
    operator: str
    call: str
    operand_types: tuple[str, ...]
    target_type: str | None
    generic_candidates: tuple[str, ...]
    reason: str
    call_phase: str = "const"

    def baseline_tuple(self) -> tuple[object, ...]:
        return (
            self.kind,
            self.file,
            self.body,
            self.operator,
            self.call,
            self.operand_types,
            self.target_type,
        )

    def to_json(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "file": self.file,
            "line": self.line,
            "col": self.col,
            "body": self.body,
            "operator": self.operator,
            "call": self.call,
            "operand_types": list(self.operand_types),
            "target_type": self.target_type,
            "generic_candidates": list(self.generic_candidates),
            "reason": self.reason,
        }


def compute_line_starts(source_bytes: bytes) -> tuple[int, ...]:
    starts = [0]
    i = 0
    n = len(source_bytes)
    while i < n:
        b = source_bytes[i]
        if b == 10:
            starts.append(i + 1)
            i += 1
        elif b == 13:
            if i + 1 < n and source_bytes[i + 1] == 10:
                starts.append(i + 2)
                i += 2
            else:
                starts.append(i + 1)
                i += 1
        else:
            i += 1
    return tuple(starts)


def parse_hgl_tree(hgl_bin: str, abs_path: Path, rel_path: str) -> SourceFileInfo:
    source_bytes = abs_path.read_bytes()
    proc = subprocess.run(
        [hgl_bin, "tree", str(abs_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"`{hgl_bin} tree {abs_path}` failed (exit {proc.returncode}): {proc.stderr.strip()}"
        )

    stack: list[tuple[int, Node]] = []
    root: Node | None = None
    for raw_line in proc.stdout.splitlines():
        m = TREE_LINE_RE.match(raw_line)
        if not m:
            continue
        indent = len(m.group(1))
        node = Node(m.group(2), int(m.group(3)), int(m.group(4)))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if stack:
            stack[-1][1].children.append(node)
        else:
            root = node
        stack.append((indent, node))

    if root is None:
        raise RuntimeError(f"`{hgl_bin} tree {abs_path}` produced no root node")
    return SourceFileInfo(
        rel_path=rel_path,
        abs_path=abs_path,
        source_bytes=source_bytes,
        line_starts=compute_line_starts(source_bytes),
        root=root,
    )


def normalize_call_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def normalize_signature_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text.strip())
    text = re.sub(r"\s*<\s*", "<", text)
    text = re.sub(r"\s*>\s*", ">", text)
    text = re.sub(r"\s*,\s*", ", ", text)
    text = re.sub(r"\s*\?\s*", "?", text)
    text = re.sub(r"\s*::\s*", "::", text)
    text = re.sub(r"(?<!:)\s*:\s*(?!:)", ": ", text)
    text = re.sub(r"\s*\(\s*", "(", text)
    text = re.sub(r"\s*\)\s*", ")", text)
    text = re.sub(r"\s*->\s*", " -> ", text)
    return text


def _find_matching_bracket(text: str, open_idx: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if ch == ">" and idx > 0 and text[idx - 1] == "-":
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return idx
    return -1


def parse_int_literal(raw: str) -> int | None:
    """Parse an HGL integer literal (hex, binary, or decimal with leading zeros/underscores; LEX-18/LEX-22)."""
    s = raw.strip()
    m = re.fullmatch(
        r"([+-]?)(0[xX][0-9A-Fa-f](?:_?[0-9A-Fa-f])*|0[bB][01](?:_?[01])*|\d(?:_?\d)*)",
        s,
    )
    if not m:
        return None
    sign, body = m.group(1), m.group(2).replace("_", "")
    try:
        if body.startswith(("0x", "0X")):
            n = int(body[2:], 16)
        elif body.startswith(("0b", "0B")):
            n = int(body[2:], 2)
        else:
            n = int(body, 10)
        return -n if sign == "-" else n
    except ValueError:
        return None


_DURATION_UNIT_US: dict[str, tuple[int, int]] = {
    "d": (0, 86_400_000_000),
    "h": (1, 3_600_000_000),
    "m": (2, 60_000_000),
    "s": (3, 1_000_000),
    "ms": (4, 1_000),
    "us": (5, 1),
}
_DURATION_PART_RE = re.compile(r"(\d(?:_?\d)*)(?:\.(\d(?:_?\d)*))?(ms|us|d|h|m|s)")


def parse_duration_micros(raw: str) -> int | None:
    """Parse an HGL duration literal to exact microseconds under LEX-13 / LEX-22."""
    s = raw.strip()
    if not s:
        return None
    pos = 0
    last_rank = -1
    total_us = 0
    saw_part = False
    while pos < len(s):
        m = _DURATION_PART_RE.match(s, pos)
        if not m:
            return None
        saw_part = True
        whole_str, frac_str, unit = m.group(1), m.group(2), m.group(3)
        rank, scale = _DURATION_UNIT_US[unit]
        if rank <= last_rank:
            return None
        last_rank = rank
        pos = m.end()
        if frac_str is not None and pos < len(s):
            return None
        total_us += int(whole_str.replace("_", ""), 10) * scale
        if frac_str is not None:
            frac_digits = frac_str.replace("_", "")
            denom = 10 ** len(frac_digits)
            numer = int(frac_digits, 10) * scale
            if numer % denom != 0:
                return None
            total_us += numer // denom
    return total_us if saw_part else None


def _eval_type_const_expr(raw: str) -> tuple[str, int] | None:
    """Evaluate a pure HGL integer or duration constant expression (+, -, *, //, %, parentheses)."""
    tok_re = re.compile(
        r"\s*(?:"
        r"((?:\d(?:_?\d)*(?:\.\d(?:_?\d)*)?(?:ms|us|d|h|m|s))+)(?![A-Za-z0-9_])"
        r"|(0[xX][0-9A-Fa-f](?:_?[0-9A-Fa-f])*|0[bB][01](?:_?[01])*|\d(?:_?\d)*)(?![A-Za-z0-9_.])"
        r"|(//|[+\-*%()])"
        r")"
    )
    tokens: list[tuple[str, str]] = []
    pos = 0
    while pos < len(raw):
        if raw[pos].isspace():
            pos += 1
            continue
        m = tok_re.match(raw, pos)
        if not m:
            return None
        if m.group(1) is not None:
            tokens.append(("DUR", m.group(1)))
        elif m.group(2) is not None:
            tokens.append(("INT", m.group(2)))
        else:
            tokens.append(("OP", m.group(3)))
        pos = m.end()
    if not tokens:
        return None
    idx = 0

    def parse_expr() -> tuple[str, int] | None:
        nonlocal idx
        val = parse_term()
        if val is None:
            return None
        while idx < len(tokens) and tokens[idx] in (("OP", "+"), ("OP", "-")):
            op = tokens[idx][1]
            idx += 1
            rhs = parse_term()
            if rhs is None or val[0] != rhs[0]:
                return None
            val = (val[0], val[1] + rhs[1] if op == "+" else val[1] - rhs[1])
        return val

    def parse_term() -> tuple[str, int] | None:
        nonlocal idx
        val = parse_unary()
        if val is None:
            return None
        while idx < len(tokens) and tokens[idx] in (("OP", "*"), ("OP", "//"), ("OP", "%")):
            op = tokens[idx][1]
            idx += 1
            rhs = parse_unary()
            if rhs is None:
                return None
            ltag, lval = val
            rtag, rval = rhs
            if op == "*":
                if ltag == "int" and rtag == "int":
                    val = ("int", lval * rval)
                elif ltag == "duration" and rtag == "int":
                    val = ("duration", lval * rval)
                elif ltag == "int" and rtag == "duration":
                    val = ("duration", lval * rval)
                else:
                    return None
            elif op == "//":
                if rval == 0:
                    return None
                if ltag == "int" and rtag == "int":
                    val = ("int", lval // rval)
                elif ltag == "duration" and rtag == "duration":
                    val = ("int", lval // rval)
                else:
                    return None
            else:
                if rval == 0 or ltag != rtag:
                    return None
                val = (ltag, lval % rval)
        return val

    def parse_unary() -> tuple[str, int] | None:
        nonlocal idx
        if idx < len(tokens) and tokens[idx] in (("OP", "+"), ("OP", "-")):
            op = tokens[idx][1]
            idx += 1
            sub = parse_unary()
            if sub is None:
                return None
            return (sub[0], -sub[1] if op == "-" else sub[1])
        if idx < len(tokens) and tokens[idx] == ("OP", "("):
            idx += 1
            sub = parse_expr()
            if sub is None or idx >= len(tokens) or tokens[idx] != ("OP", ")"):
                return None
            idx += 1
            return sub
        if idx < len(tokens) and tokens[idx][0] == "INT":
            n = parse_int_literal(tokens[idx][1])
            idx += 1
            return None if n is None else ("int", n)
        if idx < len(tokens) and tokens[idx][0] == "DUR":
            d = parse_duration_micros(tokens[idx][1])
            idx += 1
            return None if d is None else ("duration", d)
        return None

    res = parse_expr()
    if res is None or idx != len(tokens):
        return None
    return res


def _substitute_const_expr(expr: str, subst: dict[str, str]) -> str:
    if not subst:
        return expr
    return re.sub(
        r"(?<![A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]*)(?![A-Za-z0-9_])",
        lambda m: subst.get(m.group(1), m.group(1)),
        expr,
    )


def _is_canonical_type_const_literal(arg: str) -> bool:
    """True if `arg` is a fully evaluated type constant (int, duration, or 'unbounded')."""
    s = arg.strip()
    if s == "unbounded":
        return True
    if parse_int_literal(s) is not None:
        return True
    if s and s[0] in "+-":
        return parse_duration_micros(s[1:]) is not None
    return parse_duration_micros(s) is not None


def const_type_args_may_equal(a: str, b: str) -> bool:
    """True if two type-level const args are equal or equality is unknown (unevaluated expr)."""
    an = normalize_type_const_arg(a)
    bn = normalize_type_const_arg(b)
    if an == bn:
        return True
    if _is_canonical_type_const_literal(an) and _is_canonical_type_const_literal(bn):
        return False
    return True


def _const_arg_indices(head: str, arity: int) -> frozenset[int]:
    if head == "list" and arity == 2:
        return frozenset({1})
    if head == "rolling_window" and arity in (2, 3):
        return frozenset({1, 2})
    return frozenset()


def normalize_type_const_arg(raw: str) -> str:
    """Canonicalize a compile-time constant argument in a type (list size, rolling_window bounds)."""
    s = raw.strip()
    while s.startswith("(") and s.endswith(")") and _find_matching_bracket(s, 0, "(", ")") == len(s) - 1:
        s = s[1:-1].strip()
    if s == "unbounded":
        return "unbounded"
    iv = parse_int_literal(s)
    if iv is not None:
        return str(iv)
    du = parse_duration_micros(s)
    if du is not None:
        return f"{du}us"
    ev = _eval_type_const_expr(s)
    if ev is not None:
        tag, val = ev
        return f"{val}us" if tag == "duration" else str(val)
    return s


def split_top_level(text: str, sep: str = ",") -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    for idx, ch in enumerate(text):
        if ch == ">" and idx > 0 and text[idx - 1] == "-":
            continue
        if ch in "<({[":
            depth += 1
        elif ch in ">)}]":
            depth = max(0, depth - 1)
        elif ch == sep and depth == 0:
            parts.append(text[start:idx].strip())
            start = idx + 1
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


class _NullableConnection(str):
    """ERR-15: this argument cannot use an ordinary nullable read."""


class _LiteralType(str):
    """Keep literal context on call arguments without changing their type spelling."""

    members: list[str] | None = None
    elements: tuple[str, ...] = ()


def _argument_type(node: Node, info: ExprInfo) -> str:
    ty = info.ty or "unknown"
    if info.is_temporal and ty.endswith("?"):
        return _NullableConnection(ty)
    while node.kind == "ParenExpr":
        inner = next(
            (c for c in node.significant_children() if c.kind not in ("LParen", "RParen")), None
        )
        if inner is None:
            return ty
        node = inner
    if node.kind == "Literal" and ty == "i64":
        return _LiteralType(ty)
    if node.kind == "TupleExpr" or (node.kind == "SequenceExpr" and info.entries):
        literal = _LiteralType(ty)
        if node.kind == "TupleExpr":
            literal.members = list(info.entries)
        else:
            literal.elements = info.entries
        return literal
    return ty


def _argument_after_substitution(argument: str, resolved: str) -> str:
    if argument == resolved:
        return argument
    if isinstance(argument, _NullableConnection) and resolved.endswith("?"):
        return _NullableConnection(resolved)
    if not isinstance(argument, _LiteralType):
        return resolved
    literal = _LiteralType(resolved)
    literal.elements = argument.elements
    members = unwrap_generic(resolved, "tuple")
    if members and argument.members and len(members) == len(argument.members):
        literal.members = [
            _argument_after_substitution(entry, ty) for entry, ty in zip(argument.members, members)
        ]
    return literal


def _reads_nullable_connection(given: str, expected: str) -> bool:
    # ERR-12/15: a connection cannot use a nullable read. Boxing and
    # making a success of the whole nullable value do not read it.
    return (
        isinstance(given, _NullableConnection) and not expected.endswith("?")
        and expected not in ("any", "unknown", f"result<{given}, error>")
    )


def split_generic_type(ty: str) -> tuple[str, list[str]] | None:
    if isinstance(ty, _LiteralType) and ty.members is not None:
        return "tuple", ty.members
    lt_idx = ty.find("<")
    if lt_idx <= 0 or not ty.endswith(">"):
        return None
    head = ty[:lt_idx]
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_:]*", head):
        return None
    if _find_matching_bracket(ty, lt_idx, "<", ">") != len(ty) - 1:
        return None
    return head, split_top_level(ty[lt_idx + 1 : -1])


# TYPE-16b: the generic types whose delta is always a type of its own.
# A tuple's delta is a type of its own only when it has a guaranteed position.
OWN_DELTA_HEADS = ("list", "set", "dict")


def _format_pack_cardinality(minimum: int, maximum: int | None) -> str:
    if maximum == minimum:
        return f"{{{minimum}}}"
    if maximum is None:
        return f"{{{minimum}:*}}"
    return f"{{{minimum}:{maximum}}}"


def _tuple_has_guaranteed_position(
    members: list[str],
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> bool:
    """True when `tuple<members>` has at least one position in every instantiation."""
    for member in members:
        m = member.strip()
        if not m:
            continue
        if not m.startswith("..."):
            return True
        raw = m[3:].strip()
        card = _pack_cardinality(raw)
        if card is not None:
            if card[1] >= 1:
                return True
        elif pack_bounds:
            if raw in pack_bounds and pack_bounds[raw][0] >= 1:
                return True
            if any(
                ident in pack_bounds and pack_bounds[ident][0] >= 1
                for ident in type_identifiers(raw)
            ):
                return True
    return False


def _is_own_delta_inner(
    inner: str,
    struct_types: frozenset[str] | set[str] = frozenset(),
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> bool:
    """True when `delta<inner>` is a type of its own under TYPE-16b."""
    t = inner.strip()
    if t.endswith("?") or t in struct_types:
        return True
    igen = split_generic_type(t)
    if igen is None:
        return False
    ihead, iargs = igen
    if ihead in OWN_DELTA_HEADS or ihead in struct_types:
        return True
    if ihead == "tuple":
        return _tuple_has_guaranteed_position(iargs, pack_bounds=pack_bounds)
    return False


def tuple_delta_updated_type(
    members: list[str],
    non_composite_named: frozenset[str] | set[str] = frozenset(),
    struct_types: frozenset[str] | set[str] = frozenset(),
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> str:
    """The type of `updated` in `delta<tuple<members>>` (TYPE-16c): each member's delta, or null."""
    deltas = []
    for member in members:
        m = member.strip()
        spread = ""
        suffix = ""
        elem = m
        if m.startswith("..."):
            spread = "..."
            raw = m[3:].strip()
            card = _pack_cardinality(raw)
            if card is not None:
                elem, minimum, maximum = card
                suffix = _format_pack_cardinality(minimum, maximum)
            else:
                elem = raw
        delta = normalize_type(
            f"delta<{elem}>", non_composite_named, struct_types, pack_bounds=pack_bounds
        )
        delta_opt = delta if delta.endswith("?") else f"{delta}?"
        deltas.append(f"{spread}{delta_opt}{suffix}")
    return f"tuple<{', '.join(deltas)}>"


def _is_non_composite_type(
    ty: str,
    non_composite_named: frozenset[str] | set[str] = frozenset(),
    struct_types: frozenset[str] | set[str] = frozenset(),
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> bool:
    """True if `ty` is a non-composite (whole) type under TYPE-9, so `atomic<ty>` normalizes to `ty`."""
    t = ty.strip()
    if not t:
        return False
    if t in BUILTIN_SCALAR_TYPES or t in non_composite_named:
        return True
    if t.endswith("?"):
        return _is_non_composite_type(
            t[:-1], non_composite_named, struct_types, pack_bounds=pack_bounds
        )
    gen = split_generic_type(t)
    if gen is not None:
        head, args = gen
        if head in non_composite_named or head in ("result", "atomic"):
            return True
        # TYPE-16b: only a delta that is a type of its own (nullable, list, set, dict, struct,
        # tuple with a guaranteed position) is atomic; `delta<T>` on a generic parameter or a
        # possibly-empty tuple stays unresolved until its inner type is known.
        if head == "delta" and len(args) == 1:
            return _is_own_delta_inner(args[0], struct_types, pack_bounds=pack_bounds)
    return False


def _pack_cardinality(raw: str) -> tuple[str, int, int | None] | None:
    match = re.fullmatch(r"(.+)\{\s*([^\s:*{}]+)\s*(?::\s*([^\s:*{}]+|\*))?\s*\}", raw.strip())
    if match is None:
        return None
    minimum = parse_int_literal(match.group(2))
    if minimum is None:
        return None
    upper = match.group(3)
    maximum = minimum
    if upper == "*":
        maximum = None
    elif upper is not None:
        maximum = parse_int_literal(upper)
        if maximum is None:
            return None
    return match.group(1).strip(), minimum, maximum


def _spread_count_may_match(given: str, minimum: int, maximum: int | None) -> bool:
    card = _pack_cardinality(given[3:] if given.startswith("...") else given)
    if card is None:
        return True
    _, given_min, given_max = card
    return given_max >= minimum and (maximum is None or given_min <= maximum)


def _spread_count_proves(given: str, minimum: int, maximum: int | None) -> bool:
    card = _pack_cardinality(given[3:] if given.startswith("...") else given)
    if card is None:
        return minimum == 0 and maximum is None
    _, given_min, given_max = card
    return given_min >= minimum and (maximum is None or given_max <= maximum)


def normalize_type(
    text: str,
    non_composite_named: frozenset[str] | set[str] = frozenset(),
    struct_types: frozenset[str] | set[str] = frozenset(),
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> str:
    """Normalize type spelling and canonicalize TYPE-9/TYPE-10/TYPE-11/TYPE-16 forms recursively."""
    ty = normalize_signature_text(text)
    if not ty:
        return ty
    if ty.startswith("..."):
        card = _pack_cardinality(ty[3:])
        if card is not None:
            elem, minimum, maximum = card
            suffix = _format_pack_cardinality(minimum, maximum)
            return f"...{normalize_type(elem, non_composite_named, struct_types, pack_bounds=pack_bounds)}{suffix}"
        return f"...{normalize_type(ty[3:], non_composite_named, struct_types, pack_bounds=pack_bounds)}"
    if ty.startswith("const fn("):
        return f"const {normalize_type(ty[len('const '):], non_composite_named, struct_types, pack_bounds=pack_bounds)}"
    if ty.startswith("fn("):
        close_idx = _find_matching_bracket(ty, 2, "(", ")")
        if close_idx != -1:
            raw_params = split_top_level(ty[3:close_idx])
            norm_params: list[str] = []
            for p in raw_params:
                m_named = re.match(
                    r"^((?:(?:const|var|ref)\s+)*[A-Za-z_][A-Za-z0-9_]*)\s*:(?!:)\s*(.+)$",
                    p,
                )
                if m_named:
                    norm_params.append(
                        f"{m_named.group(1)}: {normalize_type(m_named.group(2), non_composite_named, struct_types, pack_bounds=pack_bounds)}"
                    )
                else:
                    norm_params.append(
                        normalize_type(p, non_composite_named, struct_types, pack_bounds=pack_bounds)
                    )
            rest = ty[close_idx + 1 :].strip()
            if not rest:
                return f"fn({', '.join(norm_params)})"
            if rest.startswith("->"):
                ret_part = rest[2:].strip()
                return f"fn({', '.join(norm_params)}) -> {normalize_type(ret_part, non_composite_named, struct_types, pack_bounds=pack_bounds)}"
            if rest == "?":
                return f"fn({', '.join(norm_params)})?"
    if ty.endswith("?"):
        inner = normalize_type(ty[:-1], non_composite_named, struct_types, pack_bounds=pack_bounds)
        return inner if inner == "any" or inner.endswith("?") else f"{inner}?"
    if ty.startswith("(") and ty.endswith(")") and _find_matching_bracket(ty, 0, "(", ")") == len(ty) - 1:
        return f"({normalize_type(ty[1:-1], non_composite_named, struct_types, pack_bounds=pack_bounds)})"
    gen = split_generic_type(ty)
    if gen is not None:
        head, args = gen
        # TYPE-16: normalize `delta<T>` before TYPE-9 `atomic<...>`, which a delta that is a
        # type of its own drops.
        if head == "delta" and len(args) == 1:
            inner = normalize_type(args[0], non_composite_named, struct_types, pack_bounds=pack_bounds)
            if inner.endswith("?"):
                non_nullable = normalize_type(
                    inner[:-1], non_composite_named, struct_types, pack_bounds=pack_bounds
                )
                non_nullable_gen = split_generic_type(non_nullable)
                if non_nullable == "signal" or (
                    non_nullable_gen is not None
                    and non_nullable_gen[0] in ("atomic", "rolling_window")
                ):
                    inner = non_nullable
            if inner in BUILTIN_SCALAR_TYPES or inner in non_composite_named:
                return inner
            inner_gen = split_generic_type(inner)
            if inner_gen is not None:
                ihead, iargs = inner_gen
                if ihead in non_composite_named:
                    return inner
                if ihead == "result":
                    return inner
                if ihead == "atomic" and len(iargs) == 1:
                    return iargs[0]
                if ihead == "delta" and len(iargs) == 1:
                    d_inner = iargs[0].strip()
                    d_gen = split_generic_type(d_inner)
                    if _is_own_delta_inner(d_inner, struct_types, pack_bounds=pack_bounds) or (
                        d_gen is not None and d_gen[0] == "tuple"
                    ):
                        return inner
                if ihead == "rolling_window" and len(iargs) >= 2:
                    v_ty = iargs[0]
                    if v_ty.endswith("?"):
                        return f"delta<{v_ty}>"
                    return v_ty
                # TYPE-16a: `tuple<>` has no position that could change.
                if ihead == "tuple" and not any(a.strip() for a in iargs):
                    return inner
            return f"delta<{inner}>"
        # TYPE-9: for non-composite S, `atomic<S>` normalizes to `S` recursively.
        if head == "atomic" and len(args) == 1:
            inner = normalize_type(args[0], non_composite_named, struct_types, pack_bounds=pack_bounds)
            if _is_non_composite_type(inner, non_composite_named, struct_types, pack_bounds=pack_bounds):
                return inner
            return f"atomic<{inner}>"
        # TYPE-10: `list<T>` and `list<T, unbounded>` are one type.
        if head == "list":
            if len(args) == 1:
                return f"list<{normalize_type(args[0], non_composite_named, struct_types, pack_bounds=pack_bounds)}>"
            if len(args) == 2:
                elem = normalize_type(args[0], non_composite_named, struct_types, pack_bounds=pack_bounds)
                size = normalize_type_const_arg(args[1])
                if size == "unbounded":
                    return f"list<{elem}>"
                return f"list<{elem}, {size}>"
        # TYPE-11: `rolling_window<V, Max>` and `rolling_window<V, Max, Max>` are one type.
        if head == "rolling_window":
            if len(args) == 2:
                val = normalize_type(args[0], non_composite_named, struct_types, pack_bounds=pack_bounds)
                max_s = normalize_type_const_arg(args[1])
                return f"rolling_window<{val}, {max_s}>"
            if len(args) == 3:
                val = normalize_type(args[0], non_composite_named, struct_types, pack_bounds=pack_bounds)
                max_s = normalize_type_const_arg(args[1])
                min_s = normalize_type_const_arg(args[2])
                if min_s == max_s:
                    return f"rolling_window<{val}, {max_s}>"
                return f"rolling_window<{val}, {max_s}, {min_s}>"
        norm_args = [
            normalize_type_const_arg(a)
            if _eval_type_const_expr(a) is not None
            else normalize_type(a, non_composite_named, struct_types, pack_bounds=pack_bounds)
            for a in args
        ]
        return f"{head}<{', '.join(norm_args)}>"
    return ty


@dataclasses.dataclass(frozen=True)
class FunctionTypeSpec:
    is_const: bool
    param_types: tuple[str, ...]
    return_type: str | None


def split_function_type(ty: str | None) -> FunctionTypeSpec | None:
    """Split a normalized `fn(...)` or `const fn(...)` type (FN-17); None for any other type."""
    if ty is None:
        return None
    is_const = ty.startswith("const fn(")
    rest = ty[len("const ") :] if is_const else ty
    if not rest.startswith("fn("):
        return None
    close_idx = _find_matching_bracket(rest, 2, "(", ")")
    if close_idx == -1:
        return None
    param_types = tuple(
        re.sub(r"^(?:(?:const|var|ref)\s+)*[A-Za-z_][A-Za-z0-9_]*\s*:(?!:)\s*", "", p)
        for p in split_top_level(rest[3:close_idx])
    )
    tail = rest[close_idx + 1 :].strip()
    if not tail:
        return FunctionTypeSpec(is_const, param_types, None)
    if not tail.startswith("->"):
        return None
    return FunctionTypeSpec(is_const, param_types, tail[2:].strip())


def temporal_literal_type(text: str) -> str:
    """The type of an `@` literal, taken from the parts it writes (LEX-11)."""
    moment, bracket, _zone = text.removeprefix("@").partition("[")
    zoned = bool(bracket)
    if not moment:
        return "timezone"
    _date, separator, clock = moment.partition("T")
    if separator:
        if zoned:
            return "zoned_datetime"
        return "datetime" if any(sign in clock for sign in "Z+-") else "civil_datetime"
    if ":" in moment:
        return "zoned_time" if zoned else "time"
    return "date"


def strip_nullable(ty: str) -> str:
    return ty[:-1] if ty.endswith("?") else ty


def unwrap_generic(ty: str, head: str) -> list[str] | None:
    gen = split_generic_type(ty)
    if gen is not None and gen[0] == head:
        return gen[1]
    return None


def type_identifiers(ty: str) -> set[str]:
    return set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", ty))


def extract_const_token(node: Node | None, source_bytes: bytes) -> str | None:
    """Return a canonical constant representation for simple compile-time values."""
    if node is None:
        return None
    k = node.kind
    if k in ("Literal", "ImpliedMember", "ConstraintValue"):
        return node.text(source_bytes).strip()
    if k in ("NamedType", "NameExpr"):
        return node.text(source_bytes).strip()
    if k in TYPE_NODE_KINDS:
        return normalize_type(node.text(source_bytes))
    if k == "MemberExpr":
        return node.text(source_bytes).strip()
    if k == "BinaryExpr":
        ev = _eval_type_const_expr(node.text(source_bytes))
        if ev is not None:
            tag, val = ev
            return f"{val}us" if tag == "duration" else str(val)
        return None
    if k == "ParenExpr":
        inner = [c for c in node.significant_children() if c.kind not in ("LParen", "RParen")]
        return extract_const_token(inner[0], source_bytes) if len(inner) == 1 else None
    if k == "UnaryExpr":
        sig = node.significant_children()
        if len(sig) == 2:
            op = sig[0].text(source_bytes).strip()
            inner = extract_const_token(sig[1], source_bytes)
            if inner is not None:
                if op == "!" and inner == "true":
                    return "false"
                if op == "!" and inner == "false":
                    return "true"
                if op == "-":
                    return f"-{inner}"
    return None


def _is_non_type_requires_node(node: Node) -> bool:
    """True when an AST node inside `ConstraintRelation` is a value/literal token, never a type."""
    k = node.kind
    if k in ("Literal", "ImpliedMember", "ConstraintValue", "MemberExpr", "UnaryExpr", "BinaryExpr"):
        return True
    if k == "ParenExpr":
        inner = [c for c in node.significant_children() if c.kind not in ("LParen", "RParen")]
        return len(inner) == 1 and _is_non_type_requires_node(inner[0])
    return False


def _extract_requires_atom(node: Node | None, source_bytes: bytes) -> tuple[str, bool] | None:
    if node is None:
        return None
    is_lit = _is_non_type_requires_node(node)
    tok = extract_const_token(node, source_bytes)
    if tok is not None:
        return tok, is_lit
    if node.kind == "BinaryExpr":
        return normalize_signature_text(node.text(source_bytes)), True
    return None


def parse_requires_expr(decl: Node, source_bytes: bytes) -> ReqExpr | None:
    req = decl.first_child("RequiresClause")
    if req is None:
        return None
    sig = [c for c in req.significant_children() if c.kind != "KwRequires"]
    if not sig:
        return None

    def build(node: Node) -> ReqExpr:
        k = node.kind
        if k == "ConstraintParen":
            inner = [c for c in node.significant_children() if c.kind not in ("LParen", "RParen")]
            return build(inner[0]) if len(inner) == 1 else ReqUnknown(node.text(source_bytes))
        if k == "ConstraintNot":
            inner = [c for c in node.significant_children() if c.kind != "Bang"]
            return ReqNot(build(inner[0])) if len(inner) == 1 else ReqUnknown(node.text(source_bytes))
        if k == "ConstraintBinary":
            parts = node.significant_children()
            if len(parts) == 3:
                op = parts[1].text(source_bytes).strip()
                if op in ("&&", "||"):
                    return ReqBinary(op, build(parts[0]), build(parts[2]))
            return ReqUnknown(node.text(source_bytes))
        if k == "ConstraintRelation":
            parts = node.significant_children()
            if len(parts) == 3:
                lhs_atom = _extract_requires_atom(parts[0], source_bytes)
                op = parts[1].text(source_bytes).strip()
                if lhs_atom is not None and op in ("==", "!="):
                    rhs_atom = _extract_requires_atom(parts[2], source_bytes)
                    if rhs_atom is not None:
                        return ReqCompare(op, lhs_atom[0], rhs_atom[0], lhs_atom[1], rhs_atom[1])
                if lhs_atom is not None and op == "in" and parts[2].kind == "ConstraintSet":
                    members: list[str] = []
                    members_lit: list[bool] = []
                    for item in parts[2].significant_children():
                        if item.kind in ("LBrace", "RBrace", "Comma"):
                            continue
                        val_atom = _extract_requires_atom(item, source_bytes)
                        if val_atom is None:
                            return ReqUnknown(node.text(source_bytes))
                        members.append(val_atom[0])
                        members_lit.append(val_atom[1])
                    return ReqIn(lhs_atom[0], tuple(members), lhs_atom[1], tuple(members_lit))
            return ReqUnknown(node.text(source_bytes))
        return ReqUnknown(node.text(source_bytes))

    return build(sig[0])


def decode_hgl_string_literal(raw: str) -> str | None:
    """Decode a single-line HGL string literal left-to-right under LEX-2 and LEX-24.

    Recognizes only the HGL escapes `\\"`, `\\\\`, `\\n`, `\\r`, `\\t`, and `\\u{HEX}`
    (1..6 hex digits naming a Unicode scalar value). Fails closed (returns None) on
    multiline/raw literals, unescaped newlines, or any invalid escape.
    """
    if len(raw) < 2 or raw[0] != '"' or raw[-1] != '"' or raw.startswith('"""'):
        return None
    out: list[str] = []
    i = 1
    end = len(raw) - 1
    while i < end:
        ch = raw[i]
        if ch in ('"', "\n", "\r"):
            return None
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        i += 1
        if i >= end:
            return None
        esc = raw[i]
        if esc == '"':
            out.append('"')
            i += 1
        elif esc == "\\":
            out.append("\\")
            i += 1
        elif esc == "n":
            out.append("\n")
            i += 1
        elif esc == "r":
            out.append("\r")
            i += 1
        elif esc == "t":
            out.append("\t")
            i += 1
        elif esc == "u":
            if i + 1 >= end or raw[i + 1] != "{":
                return None
            close = raw.find("}", i + 2, end)
            if close == -1:
                return None
            hex_digits = raw[i + 2 : close]
            if not (1 <= len(hex_digits) <= 6) or not all(
                c in "0123456789abcdefABCDEF" for c in hex_digits
            ):
                return None
            cp = int(hex_digits, 16)
            if cp > 0x10FFFF or (0xD800 <= cp <= 0xDFFF):
                return None
            out.append(chr(cp))
            i = close + 1
        else:
            return None
    return "".join(out)


def parse_const_value(
    val: str, enum_types: set[str]
) -> tuple[str, object] | None:
    """Parse an HGL constant literal into a typed canonical value for guard evaluation.

    Returns None when the constant cannot be parsed unambiguously (fail closed).
    """
    raw = val.strip()
    if raw == "true":
        return ("bool", True)
    if raw == "false":
        return ("bool", False)
    if raw == "null":
        return ("null", None)
    if raw.startswith("."):
        return ("enum", raw)
    if "." in raw:
        head, tail = raw.split(".", 1)
        if head in enum_types and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tail):
            return ("enum", f".{tail}")
    # Signed integer literals: 0x hex, 0b binary, or base-10 decimal (including leading zeros, LEX-18).
    iv = parse_int_literal(raw)
    if iv is not None:
        return ("int", iv)
    # Signed duration literals (LEX-13): exact microseconds.
    if raw and raw[0] in "+-":
        du = parse_duration_micros(raw[1:])
        if du is not None:
            return ("duration", -du if raw[0] == "-" else du)
    else:
        du = parse_duration_micros(raw)
        if du is not None:
            return ("duration", du)
    # Signed float literals (decimal point and/or exponent, optional `_` separators).
    m_flt = re.fullmatch(
        r"[+-]?(?:\d[\d_]*\.\d[\d_]*(?:[eE][+-]?\d[\d_]*)?|\d[\d_]*[eE][+-]?\d[\d_]*)",
        raw,
    )
    if m_flt:
        try:
            return ("float", float(raw.replace("_", "")))
        except ValueError:
            return None
    # String literal (single-line HGL string decoded left-to-right under LEX-2 / LEX-24).
    decoded = decode_hgl_string_literal(raw)
    if decoded is not None:
        return ("str", decoded)
    return None


def const_values_equal(
    left: tuple[str, object], right: tuple[str, object]
) -> bool | None:
    ltag, lval = left
    rtag, rval = right
    if ltag in ("int", "float") and rtag in ("int", "float"):
        lf = float(lval) if ltag == "float" else lval
        rf = float(rval) if rtag == "float" else rval
        if (isinstance(lf, float) and math.isnan(lf)) or (
            isinstance(rf, float) and math.isnan(rf)
        ):
            return False
        return lf == rf
    if ltag != rtag:
        return None
    return lval == rval


def is_const_literal(val: str, enum_types: set[str]) -> bool:
    return parse_const_value(val, enum_types) is not None


def extract_caller_constraints(
    req_expr: ReqExpr | None,
    generic_type_params: frozenset[str],
    const_generic_names: frozenset[str],
    enum_types: set[str],
    non_composite_named: frozenset[str] | set[str],
    struct_types: frozenset[str] | set[str] = frozenset(),
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> tuple[dict[str, str], dict[str, set[str]], dict[str, list[set[str]]], dict[str, str]]:
    """Extract top-level positive `&&`-conjunct constraints on a caller's generic parameters.

    Returns `(type_eqs, type_neqs, type_in, const_eqs)`:
      - `type_eqs`: `X == ConcreteType` (canonicalized under TYPE-9/10/11/16)
      - `type_neqs`: `X != ConcreteType`
      - `type_in`: separate `X in {T1, T2, ...}` clauses
      - `const_eqs`: `M == ConstLiteral`
    """
    type_eqs: dict[str, str] = {}
    type_param_eqs: list[tuple[str, str]] = []
    type_neqs: dict[str, set[str]] = {}
    type_in: dict[str, list[set[str]]] = {}
    const_eqs: dict[str, str] = {}
    if req_expr is None:
        return type_eqs, type_neqs, type_in, const_eqs

    def collect(expr: ReqExpr) -> None:
        if isinstance(expr, ReqBinary) and expr.op == "&&":
            collect(expr.left)
            collect(expr.right)
            return
        if isinstance(expr, ReqCompare):
            lhs, rhs = expr.lhs.strip(), expr.rhs.strip()
            if expr.op == "==":
                if (
                    not expr.lhs_is_literal
                    and not expr.rhs_is_literal
                    and lhs in generic_type_params
                    and rhs in generic_type_params
                    and lhs != rhs
                ):
                    type_param_eqs.append((lhs, rhs))
                elif (
                    not expr.lhs_is_literal
                    and not expr.rhs_is_literal
                    and lhs in generic_type_params
                    and rhs not in generic_type_params
                    and parse_const_value(rhs, enum_types) is None
                ):
                    type_eqs[lhs] = normalize_type(
                        rhs, non_composite_named, struct_types, pack_bounds=pack_bounds
                    )
                elif (
                    not expr.lhs_is_literal
                    and not expr.rhs_is_literal
                    and rhs in generic_type_params
                    and lhs not in generic_type_params
                    and parse_const_value(lhs, enum_types) is None
                ):
                    type_eqs[rhs] = normalize_type(
                        lhs, non_composite_named, struct_types, pack_bounds=pack_bounds
                    )
                elif lhs in const_generic_names and parse_const_value(rhs, enum_types) is not None:
                    const_eqs[lhs] = rhs
                elif rhs in const_generic_names and parse_const_value(lhs, enum_types) is not None:
                    const_eqs[rhs] = lhs
            elif expr.op == "!=":
                if (
                    not expr.lhs_is_literal
                    and not expr.rhs_is_literal
                    and lhs in generic_type_params
                    and rhs not in generic_type_params
                    and parse_const_value(rhs, enum_types) is None
                ):
                    type_neqs.setdefault(lhs, set()).add(
                        normalize_type(rhs, non_composite_named, struct_types, pack_bounds=pack_bounds)
                    )
                elif (
                    not expr.lhs_is_literal
                    and not expr.rhs_is_literal
                    and rhs in generic_type_params
                    and lhs not in generic_type_params
                    and parse_const_value(lhs, enum_types) is None
                ):
                    type_neqs.setdefault(rhs, set()).add(
                        normalize_type(lhs, non_composite_named, struct_types, pack_bounds=pack_bounds)
                    )
        elif isinstance(expr, ReqIn):
            lhs = expr.lhs.strip()
            if not expr.lhs_is_literal and lhs in generic_type_params:
                mems: set[str] = set()
                for idx, m in enumerate(expr.members):
                    is_lit = idx < len(expr.members_is_literal) and expr.members_is_literal[idx]
                    if is_lit or parse_const_value(m, enum_types) is not None:
                        return
                    mems.add(
                        normalize_type(m, non_composite_named, struct_types, pack_bounds=pack_bounds)
                    )
                type_in.setdefault(lhs, []).append(mems)

    collect(req_expr)
    # Propagate transitive caller type equalities (e.g., `O == R && R == CmpResult`).
    for _ in range(len(type_param_eqs) + len(type_eqs) + 1):
        changed = False
        for a, b in type_param_eqs:
            if a in type_eqs and b not in type_eqs:
                type_eqs[b] = type_eqs[a]
                changed = True
            elif b in type_eqs and a not in type_eqs:
                type_eqs[a] = type_eqs[b]
                changed = True
        for name, ty in list(type_eqs.items()):
            resolved = substitute_type(
                ty,
                {k: v for k, v in type_eqs.items() if k != name},
                non_composite_named=non_composite_named,
                struct_types=struct_types,
                pack_bounds=pack_bounds,
            )
            if resolved != ty:
                type_eqs[name] = resolved
                changed = True
        if not changed:
            break
    if type_eqs:
        def resolve_caller(ty: str) -> str:
            return substitute_type(
                ty,
                type_eqs,
                non_composite_named=non_composite_named,
                struct_types=struct_types,
                pack_bounds=pack_bounds,
            )

        type_neqs = {k: {resolve_caller(v) for v in vs} for k, vs in type_neqs.items()}
        type_in = {
            k: [{resolve_caller(v) for v in clause} for clause in clauses]
            for k, clauses in type_in.items()
        }
    return type_eqs, type_neqs, type_in, const_eqs


def _resolve_requires_type(
    atom: str,
    type_bindings: dict[str, str | None],
    const_bindings: dict[str, str | None],
    *,
    caller_type_eqs: dict[str, str] | None = None,
    caller_const_eqs: dict[str, str] | None = None,
    non_composite_named: frozenset[str] | set[str] = frozenset(),
    struct_types: frozenset[str] | set[str] = frozenset(),
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> str | None:
    s = atom.strip()
    c_teqs = caller_type_eqs or {}
    c_ceqs = caller_const_eqs or {}

    def apply_caller(ty: str) -> str:
        norm = normalize_type(ty, non_composite_named, struct_types, pack_bounds=pack_bounds)
        if c_teqs or c_ceqs:
            merged = {**c_ceqs, **c_teqs}
            norm = substitute_type(
                norm,
                merged,
                non_composite_named=non_composite_named,
                struct_types=struct_types,
                pack_bounds=pack_bounds,
            )
        return norm

    if s in type_bindings:
        bound = type_bindings[s]
        if bound is None or bound in ("unknown", "...unknown"):
            return None
        return apply_caller(bound)
    idents = type_identifiers(s)
    for ident in idents:
        if ident in type_bindings:
            b = type_bindings[ident]
            if b is None or b in ("unknown", "...unknown"):
                return None
        if ident in const_bindings and const_bindings[ident] is None:
            return None
    combined = {k: v for k, v in {**const_bindings, **type_bindings}.items() if v is not None}
    return apply_caller(
        substitute_type(
            s,
            combined,
            non_composite_named=non_composite_named,
            struct_types=struct_types,
            pack_bounds=pack_bounds,
        )
    )


def _requires_types_equal(
    lt: str,
    rt: str,
    *,
    symbolic_type_params: frozenset[str] = frozenset(),
    caller_type_neqs: dict[str, set[str]] | None = None,
    caller_type_in: dict[str, list[set[str]]] | None = None,
    non_composite_named: frozenset[str] | set[str] = frozenset(),
    struct_types: frozenset[str] | set[str] = frozenset(),
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
    _seen: frozenset[str] = frozenset(),
) -> bool | None:
    lt_n = normalize_type(lt, non_composite_named, struct_types, pack_bounds=pack_bounds)
    rt_n = normalize_type(rt, non_composite_named, struct_types, pack_bounds=pack_bounds)
    if lt_n == rt_n:
        return True
    if symbolic_type_params:
        l_sym = type_identifiers(lt_n) & symbolic_type_params
        r_sym = type_identifiers(rt_n) & symbolic_type_params
        if l_sym or r_sym:
            neqs = caller_type_neqs or {}
            ins = caller_type_in or {}
            sym_name: str | None = None
            other: str | None = None
            if lt_n in symbolic_type_params and not r_sym:
                sym_name, other = lt_n, rt_n
            elif rt_n in symbolic_type_params and not l_sym:
                sym_name, other = rt_n, lt_n
            if sym_name is not None and other is not None:
                if other in neqs.get(sym_name, ()):
                    return False
                if sym_name in ins and sym_name not in _seen:
                    next_seen = _seen | {sym_name}
                    for clause in ins[sym_name]:
                        if all(
                            _requires_types_equal(
                                cand_t,
                                other,
                                symbolic_type_params=symbolic_type_params,
                                caller_type_neqs=caller_type_neqs,
                                caller_type_in=caller_type_in,
                                non_composite_named=non_composite_named,
                                struct_types=struct_types,
                                pack_bounds=pack_bounds,
                                _seen=next_seen,
                            )
                            is False
                            for cand_t in clause
                        ):
                            return False
            return None
    if exact_param_may_match(lt_n, rt_n) or exact_param_may_match(rt_n, lt_n):
        return None
    return False


def eval_requires(
    expr: ReqExpr,
    bindings: dict[str, str | None],
    enum_types: set[str],
    type_bindings: dict[str, str | None] | None = None,
    *,
    symbolic_type_params: frozenset[str] = frozenset(),
    caller_type_eqs: dict[str, str] | None = None,
    caller_type_neqs: dict[str, set[str]] | None = None,
    caller_type_in: dict[str, list[set[str]]] | None = None,
    caller_const_eqs: dict[str, str] | None = None,
    non_composite_named: frozenset[str] | set[str] = frozenset(),
    struct_types: frozenset[str] | set[str] = frozenset(),
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> bool | None:
    """Three-valued evaluator (True / False / None=unknown) for candidate `requires` guards."""
    if isinstance(expr, ReqUnknown):
        return None
    if isinstance(expr, ReqNot):
        inner = eval_requires(
            expr.inner,
            bindings,
            enum_types,
            type_bindings=type_bindings,
            symbolic_type_params=symbolic_type_params,
            caller_type_eqs=caller_type_eqs,
            caller_type_neqs=caller_type_neqs,
            caller_type_in=caller_type_in,
            caller_const_eqs=caller_const_eqs,
            non_composite_named=non_composite_named,
            struct_types=struct_types,
            pack_bounds=pack_bounds,
        )
        return None if inner is None else (not inner)
    if isinstance(expr, ReqBinary):
        left = eval_requires(
            expr.left,
            bindings,
            enum_types,
            type_bindings=type_bindings,
            symbolic_type_params=symbolic_type_params,
            caller_type_eqs=caller_type_eqs,
            caller_type_neqs=caller_type_neqs,
            caller_type_in=caller_type_in,
            caller_const_eqs=caller_const_eqs,
            non_composite_named=non_composite_named,
            struct_types=struct_types,
            pack_bounds=pack_bounds,
        )
        right = eval_requires(
            expr.right,
            bindings,
            enum_types,
            type_bindings=type_bindings,
            symbolic_type_params=symbolic_type_params,
            caller_type_eqs=caller_type_eqs,
            caller_type_neqs=caller_type_neqs,
            caller_type_in=caller_type_in,
            caller_const_eqs=caller_const_eqs,
            non_composite_named=non_composite_named,
            struct_types=struct_types,
            pack_bounds=pack_bounds,
        )
        if expr.op == "&&":
            if left is False or right is False:
                return False
            if left is True and right is True:
                return True
            return None
        if expr.op == "||":
            if left is True or right is True:
                return True
            if left is False and right is False:
                return False
            return None
        return None

    tb = type_bindings or {}
    c_ceqs = caller_const_eqs or {}

    def atom_refers_to_type_param(atom: str, is_literal: bool) -> bool:
        if is_literal or not tb:
            return False
        if parse_const_value(atom, enum_types) is not None:
            return False
        return bool(type_identifiers(atom) & tb.keys())

    def resolve_const(atom: str) -> tuple[str, object] | None:
        if atom in bindings:
            bound = bindings[atom]
            if bound is None:
                return None
            if bound in c_ceqs:
                bound = c_ceqs[bound]
            return parse_const_value(bound, enum_types)
        parsed = parse_const_value(atom, enum_types)
        if parsed is not None:
            return parsed
        idents = type_identifiers(atom)
        if any(ident in bindings and bindings[ident] is None for ident in idents):
            return None
        known_consts = {
            k: c_ceqs.get(v, v) for k, v in bindings.items() if v is not None
        }
        if c_ceqs:
            for ck, cv in c_ceqs.items():
                known_consts.setdefault(ck, cv)
        sub = _substitute_const_expr(atom, known_consts) if known_consts else atom
        ev = _eval_type_const_expr(sub)
        if ev is not None:
            return ev
        return None

    if isinstance(expr, ReqCompare):
        if atom_refers_to_type_param(expr.lhs, expr.lhs_is_literal) or atom_refers_to_type_param(
            expr.rhs, expr.rhs_is_literal
        ):
            lt = _resolve_requires_type(
                expr.lhs,
                tb,
                bindings,
                caller_type_eqs=caller_type_eqs,
                caller_const_eqs=caller_const_eqs,
                non_composite_named=non_composite_named,
                struct_types=struct_types,
                pack_bounds=pack_bounds,
            )
            rt = _resolve_requires_type(
                expr.rhs,
                tb,
                bindings,
                caller_type_eqs=caller_type_eqs,
                caller_const_eqs=caller_const_eqs,
                non_composite_named=non_composite_named,
                struct_types=struct_types,
                pack_bounds=pack_bounds,
            )
            if lt is None or rt is None:
                return None
            eq = _requires_types_equal(
                lt,
                rt,
                symbolic_type_params=symbolic_type_params,
                caller_type_neqs=caller_type_neqs,
                caller_type_in=caller_type_in,
                non_composite_named=non_composite_named,
                struct_types=struct_types,
                pack_bounds=pack_bounds,
            )
            if eq is None:
                return None
            return eq if expr.op == "==" else (not eq)
        lv = resolve_const(expr.lhs)
        rv = resolve_const(expr.rhs)
        if lv is None or rv is None:
            return None
        eq = const_values_equal(lv, rv)
        if eq is None:
            return None
        return eq if expr.op == "==" else (not eq)
    if isinstance(expr, ReqIn):
        if atom_refers_to_type_param(expr.lhs, expr.lhs_is_literal) or any(
            atom_refers_to_type_param(
                m, idx < len(expr.members_is_literal) and expr.members_is_literal[idx]
            )
            for idx, m in enumerate(expr.members)
        ):
            lt = _resolve_requires_type(
                expr.lhs,
                tb,
                bindings,
                caller_type_eqs=caller_type_eqs,
                caller_const_eqs=caller_const_eqs,
                non_composite_named=non_composite_named,
                struct_types=struct_types,
                pack_bounds=pack_bounds,
            )
            if lt is None:
                return None
            saw_unknown = False
            for m in expr.members:
                mt = _resolve_requires_type(
                    m,
                    tb,
                    bindings,
                    caller_type_eqs=caller_type_eqs,
                    caller_const_eqs=caller_const_eqs,
                    non_composite_named=non_composite_named,
                    struct_types=struct_types,
                    pack_bounds=pack_bounds,
                )
                if mt is None:
                    saw_unknown = True
                    continue
                eq = _requires_types_equal(
                    lt,
                    mt,
                    symbolic_type_params=symbolic_type_params,
                    caller_type_neqs=caller_type_neqs,
                    caller_type_in=caller_type_in,
                    non_composite_named=non_composite_named,
                    struct_types=struct_types,
                    pack_bounds=pack_bounds,
                )
                if eq is True:
                    return True
                if eq is None:
                    saw_unknown = True
            return None if saw_unknown else False
        lv = resolve_const(expr.lhs)
        if lv is None:
            return None
        saw_unknown = False
        for m in expr.members:
            mv = resolve_const(m)
            if mv is None:
                return None
            eq = const_values_equal(lv, mv)
            if eq is True:
                return True
            if eq is None:
                saw_unknown = True
        return None if saw_unknown else False
    return None


def parse_generic_param_order(decl: Node, source_bytes: bytes) -> tuple[str, ...]:
    """Return all generic parameter names (type and const) in declaration order."""
    gp = decl.first_child("GenericParams")
    if gp is None:
        return ()
    order: list[str] = []
    for p in gp.children_of("GenericParam"):
        sig = p.significant_children()
        if not sig:
            continue
        if sig[0].kind == "Ident" and sig[0].text(source_bytes) == "const":
            for c in sig[1:]:
                if c.kind == "Ident":
                    order.append(c.text(source_bytes))
                    break
        else:
            for c in sig:
                if c.kind == "Ident":
                    order.append(c.text(source_bytes))
                    break
    return tuple(order)


def parse_generic_params(
    decl: Node, source_bytes: bytes
) -> tuple[frozenset[str], tuple[OptionParamSpec, ...]]:
    gp = decl.first_child("GenericParams")
    if gp is None:
        return frozenset(), ()
    type_params: set[str] = set()
    const_params: list[OptionParamSpec] = []
    for p in gp.children_of("GenericParam"):
        sig = p.significant_children()
        if not sig:
            continue
        first_txt = sig[0].text(source_bytes)
        if sig[0].kind == "Ident" and first_txt == "const":
            name = ""
            ty = "unknown"
            has_default = False
            default_val: str | None = None
            after_eq = False
            for c in sig[1:]:
                if c.kind == "Ident" and not name:
                    name = c.text(source_bytes)
                elif c.kind in TYPE_NODE_KINDS and not after_eq:
                    ty = normalize_type(c.text(source_bytes))
                elif c.kind == "Eq":
                    has_default = True
                    after_eq = True
                elif after_eq and default_val is None:
                    default_val = extract_const_token(c, source_bytes)
            const_params.append(OptionParamSpec(name, ty, has_default, default_val))
        else:
            for c in sig:
                if c.kind == "Ident":
                    type_params.add(c.text(source_bytes))
                    break
    return frozenset(type_params), tuple(const_params)


def parse_generic_pack_bounds(
    decl: Node, source_bytes: bytes
) -> dict[str, tuple[int, int | None]]:
    """Return declared pack cardinality bounds `{pack_name: (min, max)}` from `<...Ts{1:*}>`."""
    gp = decl.first_child("GenericParams")
    if gp is None:
        return {}
    bounds: dict[str, tuple[int, int | None]] = {}
    for p in gp.children_of("GenericParam"):
        sig = p.significant_children()
        if sig and sig[0].kind == "Ident" and sig[0].text(source_bytes) == "const":
            continue
        raw = (
            source_bytes[sig[0].start : sig[-1].end].decode("utf-8").strip()
            if sig
            else p.text(source_bytes).strip()
        )
        if not raw.startswith("..."):
            continue
        card = _pack_cardinality(raw[3:].strip())
        if card is not None:
            name, minimum, maximum = card
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                bounds[name] = (minimum, maximum)
    return bounds


def parse_param_node(
    param: Node,
    source_bytes: bytes,
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> ParamSpec:
    sig = param.significant_children()
    is_const = False
    name = ""
    is_pack = False
    is_named_pack = False
    has_default = False
    default_val: str | None = None
    type_str = "unknown"
    pack_elem: str | None = None

    i = 0
    while i < len(sig):
        c = sig[i]
        txt = c.text(source_bytes)
        if c.kind == "Ident" and txt in ("const", "var", "ref") and not name:
            if txt == "const":
                is_const = True
            i += 1
            continue
        if c.kind == "KwVar" and not name:
            i += 1
            continue
        if c.kind == "Ident" and not name:
            name = txt
            i += 1
            continue
        if c.kind == "Colon":
            i += 1
            break
        i += 1

    type_parts: list[Node] = []
    while i < len(sig):
        if sig[i].kind == "Eq":
            has_default = True
            if i + 1 < len(sig):
                default_val = extract_const_token(sig[i + 1], source_bytes)
            break
        type_parts.append(sig[i])
        i += 1

    if type_parts:
        raw_type = normalize_type(
            source_bytes[type_parts[0].start : type_parts[-1].end].decode("utf-8"),
            pack_bounds=pack_bounds,
        )
        type_str = raw_type
        if type_parts[0].kind == "Ellipsis":
            is_pack = True
            if len(type_parts) >= 2 and type_parts[1].kind == "PackType":
                is_named_pack = True
            elif len(type_parts) >= 2:
                pack_elem = normalize_type(
                    source_bytes[type_parts[1].start : type_parts[-1].end].decode("utf-8"),
                    pack_bounds=pack_bounds,
                )
    return ParamSpec(
        name=name,
        type_str=type_str,
        is_pack=is_pack,
        is_named_pack=is_named_pack,
        is_const=is_const,
        has_default=has_default,
        default_value=default_val,
        pack_element_type=pack_elem,
    )


def parse_config_params(decl: Node, source_bytes: bytes) -> tuple[OptionParamSpec, ...]:
    cfg = decl.first_child("ConfigParamList")
    if cfg is None:
        return ()
    out: list[OptionParamSpec] = []
    for p in cfg.children_of("Param"):
        spec = parse_param_node(p, source_bytes)
        out.append(OptionParamSpec(spec.name, spec.type_str, spec.has_default, spec.default_value))
    return tuple(out)


def parse_value_params(
    decl: Node,
    source_bytes: bytes,
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> tuple[ParamSpec, ...]:
    plist = decl.first_child("ParamList")
    if plist is None:
        return ()
    bounds = parse_generic_pack_bounds(decl, source_bytes) if pack_bounds is None else pack_bounds
    return tuple(
        parse_param_node(p, source_bytes, pack_bounds=bounds) for p in plist.children_of("Param")
    )


def parse_return_type(
    decl: Node,
    source_bytes: bytes,
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> str | None:
    ret = decl.first_child("ReturnType")
    if ret is None:
        return None
    bounds = parse_generic_pack_bounds(decl, source_bytes) if pack_bounds is None else pack_bounds
    for c in ret.significant_children():
        if c.kind != "Arrow":
            return normalize_type(c.text(source_bytes), pack_bounds=bounds)
    return None


def decl_name_and_flags(decl: Node, source_bytes: bytes) -> tuple[str, bool, bool, str]:
    sig = decl.significant_children()
    is_export = False
    is_impl = False
    is_const = False
    name = ""
    seen_fn_kw = False
    for c in sig:
        txt = c.text(source_bytes)
        if c.kind == "KwExport":
            is_export = True
        elif c.kind == "KwImpl":
            is_impl = True
        elif c.kind == "Ident" and txt == "const" and not seen_fn_kw:
            is_const = True
        elif c.kind == "KwFn":
            seen_fn_kw = True
        elif seen_fn_kw and c.kind == "Ident":
            name = txt
            break
    phase = "const" if is_const else "temporal"
    return name, is_export, is_impl, phase


def decl_signature_header(decl: Node, source_bytes: bytes) -> str:
    sig = decl.significant_children()
    end = decl.end
    for c in sig:
        if c.kind in (
            "Block",
            "ArrowBody",
            "RequiresClause",
            "ExpectClause",
            "OperatorProperties",
            "LBrace",
            "Eq",
        ):
            end = c.start
            break
    start = sig[0].start if sig else decl.start
    return normalize_signature_text(source_bytes[start:end].decode("utf-8"))


def expression_after_eq(node: Node) -> Node | None:
    """The expression after the `=` that `node` itself writes: a default or a value."""
    sig = node.significant_children()
    for idx, c in enumerate(sig[:-1]):
        if c.kind == "Eq":
            return sig[idx + 1]
    return None


def parse_positive_required_ops(decl: Node, source_bytes: bytes) -> list[RequiredOp]:
    req = decl.first_child("RequiresClause")
    if req is None:
        return []

    def guaranteed(node: Node) -> list[RequiredOp]:
        if node.kind == "ConstraintNot":
            return []
        if node.kind == "ConstraintBinary":
            sig = node.significant_children()
            if len(sig) == 3:
                op = sig[1].text(source_bytes).strip()
                left = guaranteed(sig[0])
                right = guaranteed(sig[2])
                if op == "&&":
                    return left + right
                if op == "||":
                    return [item for item in left if item in right]
            return []
        if node.kind == "ConstraintCall":
            sig = node.significant_children()
            op_name = ""
            arg_types: list[str] = []
            ret_ty: str | None = None
            for c in sig:
                if c.kind == "Ident" and not op_name:
                    op_name = c.text(source_bytes)
                elif c.kind == "ReturnType":
                    ret_ty = parse_return_type(node, source_bytes)
                elif c.kind in TYPE_NODE_KINDS:
                    arg_types.append(normalize_type(c.text(source_bytes)))
            if op_name:
                return [RequiredOp(op=op_name, arg_types=tuple(arg_types), return_type=ret_ty)]
            return []
        children = [
            c
            for c in node.significant_children()
            if c.kind not in ("KwRequires", "LParen", "RParen")
        ]
        if len(children) == 1:
            return guaranteed(children[0])
        return []

    return guaranteed(req)


@dataclasses.dataclass
class CoreIndex:
    files: list[SourceFileInfo]
    exported_operators: set[str]
    private_operators: set[str]
    core_types: set[str]
    enum_types: set[str]
    native_types: set[str]
    struct_types: set[str]
    struct_bases: dict[str, str]
    struct_fields: dict[str, dict[str, str]]
    struct_generic_params: dict[str, tuple[str, ...]]
    plain_fns: dict[str, PlainFnSpec]
    operator_params: dict[str, tuple[ParamSpec, ...]]
    operator_returns: dict[str, str]
    operator_generic_params: dict[str, frozenset[str]]
    operator_generic_param_order: dict[str, tuple[str, ...]]
    candidates: dict[str, list[CandidateSpec]]
    constant_types: dict[str, str]
    constant_values: dict[str, str]  # Those a simple compile-time value gives.


def build_core_index(core_dir: Path, hgl_bin: str) -> CoreIndex:
    hgl_files = sorted(core_dir.rglob("*.hgl"))
    if not hgl_files:
        raise RuntimeError(f"no `.hgl` files found under {core_dir}")

    parsed: list[SourceFileInfo] = []
    for abs_path in hgl_files:
        rel_in_core = abs_path.relative_to(core_dir).as_posix()
        rel_path = f"{core_dir.name}/{rel_in_core}"
        parsed.append(parse_hgl_tree(hgl_bin, abs_path, rel_path))

    exported_ops: set[str] = set()
    private_ops: set[str] = set()
    core_types: set[str] = set(BUILTIN_SCALAR_TYPES)
    enum_types: set[str] = set()
    native_types: set[str] = set()
    struct_types: set[str] = set()
    struct_bases: dict[str, str] = {}
    struct_fields: dict[str, dict[str, str]] = {}
    struct_generic_params: dict[str, tuple[str, ...]] = {}
    plain_fns: dict[str, PlainFnSpec] = {}
    operator_params: dict[str, tuple[ParamSpec, ...]] = {}
    operator_pack_bounds: dict[str, dict[str, tuple[int, int | None]]] = {}
    plain_fn_pack_bounds: dict[str, dict[str, tuple[int, int | None]]] = {}
    cand_pack_bounds: dict[int, dict[str, tuple[int, int | None]]] = {}
    operator_returns: dict[str, str] = {}
    operator_generic_params: dict[str, frozenset[str]] = {}
    operator_generic_param_order: dict[str, tuple[str, ...]] = {}
    candidates: dict[str, list[CandidateSpec]] = {}
    constant_types: dict[str, str] = {}
    constant_tokens: dict[str, str | None] = {}

    for sf in parsed:
        src = sf.source_bytes
        for child in sf.root.significant_children():
            if child.kind == "OperatorDecl":
                sig = child.significant_children()
                is_exp = any(c.kind == "KwExport" for c in sig)
                seen_op = False
                op_name = ""
                for c in sig:
                    if c.kind == "KwOperator":
                        seen_op = True
                    elif seen_op and c.kind == "Ident":
                        op_name = c.text(src)
                        break
                if op_name:
                    if is_exp:
                        exported_ops.add(op_name)
                    else:
                        private_ops.add(op_name)
                    op_gens, _ = parse_generic_params(child, src)
                    op_bounds = parse_generic_pack_bounds(child, src)
                    operator_generic_params[op_name] = op_gens
                    operator_generic_param_order[op_name] = parse_generic_param_order(child, src)
                    operator_params[op_name] = parse_value_params(child, src, pack_bounds=op_bounds)
                    operator_pack_bounds[op_name] = op_bounds
                    ret = parse_return_type(child, src, pack_bounds=op_bounds)
                    if ret is not None:
                        operator_returns[op_name] = ret
            elif child.kind == "ConstantDecl":
                spec = parse_param_node(child, src)
                constant_types[spec.name] = spec.type_str
                constant_tokens[spec.name] = spec.default_value
            elif child.kind == "EnumDecl":
                seen = False
                for c in child.significant_children():
                    if c.kind == "KwEnum":
                        seen = True
                    elif seen and c.kind == "Ident":
                        name = c.text(src)
                        core_types.add(name)
                        enum_types.add(name)
                        break
            elif child.kind == "StructDecl":
                seen = False
                sname = ""
                for c in child.significant_children():
                    if c.kind == "KwStruct":
                        seen = True
                    elif seen and c.kind == "Ident":
                        sname = c.text(src)
                        core_types.add(sname)
                        struct_types.add(sname)
                        break
                if sname:
                    struct_generic_params[sname] = parse_generic_param_order(child, src)
                    bases_node = child.first_child("StructBases")
                    if bases_node is not None:
                        for bc in bases_node.significant_children():
                            if bc.kind in TYPE_NODE_KINDS:
                                struct_bases[sname] = normalize_type(bc.text(src))
                                break
                    fields: dict[str, str] = {}
                    for mem in child.children_of("StructMember"):
                        msig = mem.significant_children()
                        if len(msig) >= 3 and msig[0].kind == "Ident" and msig[1].kind == "Colon":
                            fields[msig[0].text(src)] = normalize_type(msig[2].text(src))
                    struct_fields[sname] = fields
            elif child.kind == "NativeTypeDecl":
                sig = child.significant_children()
                tname = ""
                for idx, c in enumerate(sig):
                    if c.kind == "Ident" and c.text(src) == "type" and idx + 1 < len(sig):
                        if sig[idx + 1].kind == "Ident":
                            tname = sig[idx + 1].text(src)
                            core_types.add(tname)
                            native_types.add(tname)
                            break
                if tname:
                    struct_generic_params[tname] = parse_generic_param_order(child, src)
                    fields = {}
                    for prop in child.children_of("NativeProperty"):
                        psig = prop.significant_children()
                        if len(psig) >= 3 and psig[0].kind == "Ident" and psig[1].kind == "Colon":
                            fields[psig[0].text(src)] = normalize_type(psig[2].text(src))
                    struct_fields[tname] = fields
            elif child.kind in ("FnDecl", "NativeFnDecl"):
                name, _is_export, is_impl, phase = decl_name_and_flags(child, src)
                decl_bounds = parse_generic_pack_bounds(child, src)
                ret = parse_return_type(child, src, pack_bounds=decl_bounds)
                gen_types, const_gens = parse_generic_params(child, src)
                val_params = parse_value_params(child, src, pack_bounds=decl_bounds)
                if not is_impl:
                    if name:
                        plain_fns[name] = PlainFnSpec(
                            name=name,
                            phase=phase,
                            generic_type_params=gen_types,
                            value_params=val_params,
                            return_type=ret,
                        )
                        plain_fn_pack_bounds[name] = decl_bounds
                else:
                    cfg_params = parse_config_params(child, src)
                    req_expr = parse_requires_expr(child, src)
                    first_tok = child.significant_children()[0] if child.significant_children() else child
                    line, _ = sf.line_col(first_tok.start)
                    cand = CandidateSpec(
                        op=name,
                        phase=phase,
                        rel_path=sf.rel_path,
                        line=line,
                        signature=decl_signature_header(child, src),
                        generic_type_params=gen_types,
                        const_generic_params=const_gens,
                        config_params=cfg_params,
                        value_params=val_params,
                        return_type=ret,
                        requires_expr=req_expr,
                        is_native=(child.kind == "NativeFnDecl"),
                    )
                    cand_pack_bounds[id(cand)] = decl_bounds
                    candidates.setdefault(name, []).append(cand)

    # Second pass: canonicalize TYPE-9/16 named types once all declarations are indexed.
    non_comp = frozenset(enum_types | native_types)
    if non_comp or struct_types:
        def norm_param(
            p: ParamSpec,
            bounds: dict[str, tuple[int, int | None]] | None = None,
        ) -> ParamSpec:
            return dataclasses.replace(
                p,
                type_str=normalize_type(p.type_str, non_comp, struct_types, pack_bounds=bounds),
                pack_element_type=(
                    normalize_type(
                        f"...{p.pack_element_type}", non_comp, struct_types, pack_bounds=bounds
                    )[3:]
                    if p.pack_element_type is not None
                    else None
                ),
            )

        operator_params = {
            k: tuple(norm_param(p, operator_pack_bounds.get(k)) for p in ps)
            for k, ps in operator_params.items()
        }
        operator_returns = {
            k: normalize_type(v, non_comp, struct_types, pack_bounds=operator_pack_bounds.get(k))
            for k, v in operator_returns.items()
        }
        plain_fns = {
            k: dataclasses.replace(
                spec,
                value_params=tuple(norm_param(p, plain_fn_pack_bounds.get(k)) for p in spec.value_params),
                return_type=(
                    normalize_type(
                        spec.return_type, non_comp, struct_types, pack_bounds=plain_fn_pack_bounds.get(k)
                    )
                    if spec.return_type is not None
                    else None
                ),
            )
            for k, spec in plain_fns.items()
        }
        candidates = {
            k: [
                dataclasses.replace(
                    c,
                    value_params=tuple(norm_param(p, cand_pack_bounds.get(id(c))) for p in c.value_params),
                    return_type=(
                        normalize_type(
                            c.return_type, non_comp, struct_types, pack_bounds=cand_pack_bounds.get(id(c))
                        )
                        if c.return_type is not None
                        else None
                    ),
                )
                for c in cs
            ]
            for k, cs in candidates.items()
        }
        struct_bases = {
            name: normalize_type(base, non_comp, struct_types)
            for name, base in struct_bases.items()
        }
        struct_fields = {
            name: {
                field: normalize_type(ty, non_comp, struct_types)
                for field, ty in fields.items()
            }
            for name, fields in struct_fields.items()
        }
        constant_types = {
            name: normalize_type(ty, non_comp, struct_types)
            for name, ty in constant_types.items()
        }

    constant_values: dict[str, str] = {}
    for name in constant_tokens:
        value = constant_tokens[name]
        followed = {name}
        while value in constant_tokens and value not in followed:
            followed.add(value)
            value = constant_tokens[value]
        if value is not None and is_const_literal(value, enum_types):
            constant_values[name] = value

    return CoreIndex(
        files=parsed,
        exported_operators=exported_ops,
        private_operators=private_ops,
        core_types=core_types,
        enum_types=enum_types,
        native_types=native_types,
        struct_types=struct_types,
        struct_bases=struct_bases,
        struct_fields=struct_fields,
        struct_generic_params=struct_generic_params,
        plain_fns=plain_fns,
        operator_params=operator_params,
        operator_returns=operator_returns,
        operator_generic_params=operator_generic_params,
        operator_generic_param_order=operator_generic_param_order,
        candidates=candidates,
        constant_types=constant_types,
        constant_values=constant_values,
    )


def _sequence_literal_parts(ty: str) -> tuple[str, int] | None:
    gen = split_generic_type(ty)
    if gen is None or gen[0] != "sequence" or len(gen[1]) != 2:
        return None
    try:
        return gen[1][0], int(gen[1][1])
    except ValueError:
        return None


def _decay_unsized_sequences(ty: str) -> str:
    gen = split_generic_type(ty)
    if gen is not None:
        head, args = gen
        if head == "sequence" and len(args) == 2:
            return f"list<{_decay_unsized_sequences(args[0])}>"
        return f"{head}<{', '.join(_decay_unsized_sequences(arg) for arg in args)}>"
    if ty.endswith("?"):
        return f"{_decay_unsized_sequences(ty[:-1])}?"
    if ty.startswith("..."):
        return f"...{_decay_unsized_sequences(ty[3:])}"
    return ty


def _decay_sized_sequences(ty: str) -> str:
    gen = split_generic_type(ty)
    if gen is not None:
        head, args = gen
        if head == "sequence" and len(args) == 2:
            return f"list<{_decay_sized_sequences(args[0])}, {args[1]}>"
        return f"{head}<{', '.join(_decay_sized_sequences(arg) for arg in args)}>"
    if ty.endswith("?"):
        return f"{_decay_sized_sequences(ty[:-1])}?"
    if ty.startswith("..."):
        return f"...{_decay_sized_sequences(ty[3:])}"
    return ty


def _type_needs_float_widening(given: str, expected: str) -> bool:
    given = strip_nullable(given)
    expected = strip_nullable(expected)
    sequence = _sequence_literal_parts(given)
    if sequence is not None:
        expected_gen = split_generic_type(expected)
        if expected_gen is not None and expected_gen[0] in ("list", "set"):
            return _type_needs_float_widening(sequence[0], expected_gen[1][0])
        return False
    if given == "i64" and expected == "f64":
        return True
    given_gen = split_generic_type(given)
    expected_gen = split_generic_type(expected)
    if given_gen is None or expected_gen is None or given_gen[0] != expected_gen[0]:
        return False
    const_indices = _const_arg_indices(expected_gen[0], len(expected_gen[1]))
    return any(
        idx not in const_indices and _type_needs_float_widening(given_arg, expected_arg)
        for idx, (given_arg, expected_arg) in enumerate(zip(given_gen[1], expected_gen[1]))
    )


def exact_param_match(given: str, expected: str) -> bool:
    """Exact GEN-5 parameter match without widening (no T->T?, Child->Parent, T->any, i64->f64)."""
    sequence = _sequence_literal_parts(given)
    if sequence is not None:
        given = f"list<{sequence[0]}, {sequence[1]}>"
    given = _decay_sized_sequences(given)
    expected = _decay_sized_sequences(expected)
    if given in ("unknown", "...unknown"):
        return False
    if given == expected:
        return True
    # TYPE-14: bare `null` literal takes the nullable type `T?` from its place (not widening).
    if given == "null" and expected.endswith("?"):
        return True
    return False


def operator_declares_result(index: CoreIndex, op: str) -> bool:
    op_ret = index.operator_returns.get(op)
    return op_ret is not None and unwrap_generic(op_ret, "result") is not None


def return_type_matches(
    cand_return: str | None,
    requested: str | None,
    op_declares_result: bool = False,
    *,
    connection: bool = False,
) -> bool:
    if requested is None or requested == "unknown":
        return True
    if cand_return is None:
        return False
    if cand_return == requested:
        return True
    # GEN-5c.2–3 / ERR-15: a connection cannot be read as a bare T.
    if cand_return == f"result<{requested}, error>":
        return not connection or requested.endswith("?")
    if requested.endswith("?") and cand_return == f"result<{requested[:-1]}, error>":
        return True
    # GEN-5 / ERR-12: a candidate giving `T?` meets a requested `T` equally (result read there).
    if not requested.endswith("?") and cand_return == f"{requested}?":
        return not connection
    # GEN-5 / TYPE-14: a candidate giving `T` meets a requested `T?` equally.
    if requested.endswith("?") and cand_return == requested[:-1]:
        return True
    # GEN-5c.3–4: a connection becomes a success directly. For an
    # ordinary value the operator must declare the result wrapper.
    if (connection or op_declares_result) and requested == f"result<{cand_return}, error>":
        return True
    return False


def _instantiated_struct_parent(
    ty: str,
    struct_bases: dict[str, str],
    non_composite_named: frozenset[str] | set[str],
    struct_types: frozenset[str] | set[str],
    struct_generic_params: dict[str, tuple[str, ...]] | None,
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> str | None:
    gen = split_generic_type(ty)
    head = gen[0] if gen is not None else ty
    base = struct_bases.get(head)
    if base is None:
        return None
    params = (struct_generic_params or {}).get(head, ())
    if params and (gen is None or len(gen[1]) != len(params)):
        return None
    subst = dict(zip(params, gen[1])) if gen is not None else {}
    return substitute_type(
        base, subst, non_composite_named, struct_types, pack_bounds=pack_bounds
    )


def join_branch_types(
    types: list[str | None],
    struct_bases: dict[str, str],
    non_composite_named: frozenset[str] | set[str] = frozenset(),
    struct_types: frozenset[str] | set[str] = frozenset(),
    struct_generic_params: dict[str, tuple[str, ...]] | None = None,
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> str | None:
    """Join branch types of an `if` expression (CTRL-10, TYPE-14); fail closed on mismatch."""
    if not types:
        return None
    if any(t is None or t == "unknown" for t in types):
        return None
    if len({t for t in types if t != "null"}) > 1:
        types = [_decay_unsized_sequences(t) for t in types]

    def ancestors(name: str) -> list[str]:
        chain = [name]
        cur = name
        seen = {cur}
        while True:
            parent = _instantiated_struct_parent(
                cur,
                struct_bases,
                non_composite_named,
                struct_types,
                struct_generic_params,
                pack_bounds=pack_bounds,
            )
            if parent is None or parent in seen:
                return chain
            cur = parent
            seen.add(cur)
            chain.append(cur)

    acc = types[0]
    assert acc is not None
    for nxt in types[1:]:
        assert nxt is not None
        if acc == nxt:
            continue
        if nxt == "null":
            acc = acc if acc.endswith("?") else f"{acc}?"
            continue
        if acc == "null":
            acc = nxt if nxt.endswith("?") else f"{nxt}?"
            continue
        if nxt == f"{acc}?":
            acc = nxt
            continue
        if acc == f"{nxt}?":
            continue
        # Handle nullable + parent struct inheritance if both are struct types.
        nullable = acc.endswith("?") or nxt.endswith("?")
        a_base = strip_nullable(acc)
        b_base = strip_nullable(nxt)
        if a_base == b_base:
            acc = f"{a_base}?" if nullable else a_base
            continue
        if {a_base, b_base} == {"i64", "f64"}:
            acc = "f64?" if nullable else "f64"
            continue
        a_chain = ancestors(a_base)
        b_set = set(ancestors(b_base))
        common = next((c for c in a_chain if c in b_set), None)
        if common is not None:
            acc = f"{common}?" if nullable else common
            continue
        return None
    return acc


def substitute_type(
    ty: str,
    subst: dict[str, str],
    non_composite_named: frozenset[str] | set[str] = frozenset(),
    struct_types: frozenset[str] | set[str] = frozenset(),
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> str:
    if not subst:
        return (
            normalize_type(ty, non_composite_named, struct_types, pack_bounds=pack_bounds)
            if non_composite_named or struct_types or pack_bounds
            else ty
        )
    return normalize_type(
        re.sub(
            r"\b([A-Za-z_][A-Za-z0-9_]*)\b",
            lambda m: subst.get(m.group(1), m.group(1)),
            ty,
        ),
        non_composite_named,
        struct_types,
        pack_bounds=pack_bounds,
    )


def exact_param_may_match(given: str, exp: str) -> bool:
    """Fail-closed candidate applicability check, including TYPE-10 fixed-to-unsized lists.

    This is not the concrete-protection test: `exact_param_match` remains exact under GEN-5.
    """
    given = given.strip()
    exp = exp.strip()
    sequence = _sequence_literal_parts(given)
    if sequence is not None:
        expected_gen = split_generic_type(exp)
        if expected_gen is None:
            return False
        if expected_gen[0] == "list":
            given = f"list<{sequence[0]}, {sequence[1]}>"
        else:
            return False
    given = _decay_sized_sequences(given)
    exp = _decay_sized_sequences(exp)
    if given in ("unknown", "...unknown"):
        return True
    if exact_param_match(given, exp):
        return True
    if given.endswith("?") and exp.endswith("?"):
        return exact_param_may_match(given[:-1], exp[:-1])
    g_gen = split_generic_type(given)
    e_gen = split_generic_type(exp)
    if g_gen is not None and e_gen is not None:
        g_head, g_args = g_gen
        e_head, e_args = e_gen
        if g_head == e_head:
            if g_head == "list" and len(g_args) == 2 and len(e_args) == 1:
                g_args = g_args[:1]
            if g_head == "rolling_window":
                if len(g_args) == 2:
                    g_args = [g_args[0], g_args[1], g_args[1]]
                if len(e_args) == 2:
                    e_args = [e_args[0], e_args[1], e_args[1]]
            if len(g_args) == len(e_args):
                const_idxs = _const_arg_indices(g_head, len(g_args))
                for idx, (ga, ea) in enumerate(zip(g_args, e_args)):
                    if idx in const_idxs:
                        if not const_type_args_may_equal(ga, ea):
                            return False
                    else:
                        if not exact_param_may_match(ga, ea):
                            return False
                return True
    return False


def _invariant_type_may_equal(
    given: str,
    exp: str,
    *,
    allow_unknown_const: bool = True,
) -> bool:
    """True if `given` and `exp` may denote the exact same type (no widening, no TYPE-10 decay)."""
    given = given.strip()
    exp = exp.strip()
    if given in ("unknown", "...unknown"):
        return allow_unknown_const
    if given == exp:
        return True
    if given.endswith("?") and exp.endswith("?"):
        return _invariant_type_may_equal(
            given[:-1], exp[:-1], allow_unknown_const=allow_unknown_const
        )
    g_gen = split_generic_type(given)
    e_gen = split_generic_type(exp)
    if g_gen is not None and e_gen is not None:
        g_head, g_args = g_gen
        e_head, e_args = e_gen
        if g_head == e_head:
            if g_head == "rolling_window":
                if len(g_args) == 2:
                    g_args = [g_args[0], g_args[1], g_args[1]]
                if len(e_args) == 2:
                    e_args = [e_args[0], e_args[1], e_args[1]]
            if len(g_args) == len(e_args):
                const_idxs = _const_arg_indices(g_head, len(g_args))
                for idx, (ga, ea) in enumerate(zip(g_args, e_args)):
                    if idx in const_idxs:
                        ok = (
                            const_type_args_may_equal(ga, ea)
                            if allow_unknown_const
                            else normalize_type_const_arg(ga) == normalize_type_const_arg(ea)
                        )
                        if not ok:
                            return False
                    else:
                        if not _invariant_type_may_equal(
                            ga, ea, allow_unknown_const=allow_unknown_const
                        ):
                            return False
                return True
    return False


def _inherits_struct(
    given: str,
    exp: str,
    struct_bases: dict[str, str],
    non_composite_named: frozenset[str] | set[str],
    struct_types: frozenset[str] | set[str],
    struct_generic_params: dict[str, tuple[str, ...]] | None,
    pack_bounds: dict[str, tuple[int, int | None]] | None,
) -> bool:
    # Struct inheritance (`Sub -> Base`).
    cur = given
    seen = {cur}
    while True:
        parent = _instantiated_struct_parent(
            cur,
            struct_bases,
            non_composite_named,
            struct_types,
            struct_generic_params,
            pack_bounds=pack_bounds,
        )
        if parent is None or parent in seen:
            break
        cur = parent
        seen.add(cur)
        if cur == exp:
            return True
    return False


def _atomic_struct_inherits(
    given: str,
    exp: str,
    struct_bases: dict[str, str],
    non_composite_named: frozenset[str] | set[str],
    struct_types: frozenset[str] | set[str],
    struct_generic_params: dict[str, tuple[str, ...]] | None,
    pack_bounds: dict[str, tuple[int, int | None]] | None,
) -> bool:
    child = unwrap_generic(given, "atomic")
    parent = unwrap_generic(exp, "atomic")
    if not child or not parent:
        return False
    return _inherits_struct(
        child[0], parent[0], struct_bases, non_composite_named, struct_types,
        struct_generic_params, pack_bounds,
    )


def _typed_integer_mismatch(given: str, expected: str) -> bool:
    """EXPR-5: only an integer literal can take f64 from its place."""
    return (
        strip_nullable(given) == "i64" and not isinstance(given, _LiteralType)
        and strip_nullable(expected) in ("f64", "delta<f64?>")
    )


def _decided_type_mismatch(given: str, expected: str, *, allow_unknown_const: bool) -> bool:
    """Check held values without losing the context of written tuple entries."""
    if given == "null":
        return not expected.endswith("?")  # TYPE-14: no ordinary read of a literal null.
    if _reads_nullable_connection(given, expected) or _typed_integer_mismatch(given, expected):
        return True
    given, expected = strip_nullable(given), strip_nullable(expected)
    entries = unwrap_generic(expected, "tuple")
    values = unwrap_generic(given, "tuple")
    if entries and values:
        if not isinstance(given, _LiteralType):
            return not _invariant_type_may_equal(
                given, expected, allow_unknown_const=allow_unknown_const
            )
        return len(entries) != len(values) or any(
            _decided_type_mismatch(value, entry, allow_unknown_const=allow_unknown_const)
            for value, entry in zip(values, entries)
        )
    actual = unwrap_generic(given, "list")
    target = unwrap_generic(expected, "list")
    if isinstance(given, _LiteralType) and given.elements:
        # EXPR-5/9: check each written entry. The joined element type
        # can hide a literal null or a held value's original type.
        elements = target or unwrap_generic(expected, "set")
        if elements:
            return any(
                _decided_type_mismatch(entry, elements[0], allow_unknown_const=allow_unknown_const)
                for entry in given.elements
            )
    if not actual or not target:
        return False
    return not _invariant_type_may_equal(
        actual[0], target[0], allow_unknown_const=allow_unknown_const
    )


def concrete_type_may_widen_to(
    given: str,
    exp: str,
    struct_bases: dict[str, str],
    non_composite_named: frozenset[str] | set[str] = frozenset(),
    struct_types: frozenset[str] | set[str] = frozenset(),
    struct_generic_params: dict[str, tuple[str, ...]] | None = None,
    *,
    allow_unknown_const: bool = True,
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
) -> bool:
    """True if `given` may widen or match `exp` under GEN-5, TYPE-8/10/14/16, and ERR-12.

    Fail-closed on unknown types and unevaluated type const arguments; composes nullable,
    numeric, `any`, and struct-inheritance widenings.
    """
    exp = exp.strip()
    if _reads_nullable_connection(given, exp):
        return False
    if not isinstance(given, _LiteralType):
        given = given.strip()
    sequence = _sequence_literal_parts(given)
    if sequence is not None and exp == "any":
        return True
    if sequence is not None and exp.endswith("?"):
        return concrete_type_may_widen_to(
            given,
            exp[:-1],
            struct_bases,
            non_composite_named,
            struct_types,
            struct_generic_params,
            allow_unknown_const=allow_unknown_const,
            pack_bounds=pack_bounds,
        )
    if sequence is not None:
        elem_ty, count = sequence
        expected_gen = split_generic_type(exp)
        if expected_gen is None or expected_gen[0] not in ("list", "set"):
            return False
        if _decided_type_mismatch(given, exp, allow_unknown_const=allow_unknown_const):
            return False
        if not concrete_type_may_widen_to(
            elem_ty,
            expected_gen[1][0],
            struct_bases,
            non_composite_named,
            struct_types,
            struct_generic_params,
            allow_unknown_const=allow_unknown_const,
            pack_bounds=pack_bounds,
        ):
            return False
        if expected_gen[0] == "list" and len(expected_gen[1]) == 2:
            if allow_unknown_const:
                return const_type_args_may_equal(str(count), expected_gen[1][1])
            return normalize_type_const_arg(str(count)) == normalize_type_const_arg(
                expected_gen[1][1]
            )
        return True
    if given in ("unknown", "...unknown"):
        return allow_unknown_const
    if exact_param_match(given, exp):
        return True
    if exp == "any":
        return True
    # Composed widening into a nullable parameter (`null -> T?`, `T -> T?`, `i64 -> f64?`, `Sub -> Base?`).
    if exp.endswith("?"):
        if given == "null":
            return True
        return concrete_type_may_widen_to(
            strip_nullable(given),
            exp[:-1],
            struct_bases,
            non_composite_named,
            struct_types,
            struct_generic_params,
            allow_unknown_const=allow_unknown_const,
            pack_bounds=pack_bounds,
        )
    # ERR-12: nullable value passed where non-nullable parameter is expected (result read at call).
    if given.endswith("?"):
        return concrete_type_may_widen_to(
            given[:-1],
            exp,
            struct_bases,
            non_composite_named,
            struct_types,
            struct_generic_params,
            allow_unknown_const=allow_unknown_const,
            pack_bounds=pack_bounds,
        )
    # TYPE-8: integer widens to float.
    if given == "i64" and exp == "f64":
        return True
    # TYPE-16: `delta<V>` widens to `delta<V?>` after reducing the non-nullable form.
    e_gen = split_generic_type(exp)
    if e_gen is not None and e_gen[0] == "delta" and len(e_gen[1]) == 1:
        value_type = e_gen[1][0]
        if value_type.endswith("?"):
            non_nullable_delta = normalize_type(
                f"delta<{value_type[:-1]}>",
                non_composite_named,
                struct_types,
                pack_bounds=pack_bounds,
            )
            if concrete_type_may_widen_to(
                given if isinstance(given, _LiteralType) else normalize_type(
                    given, non_composite_named, struct_types, pack_bounds=pack_bounds
                ),
                non_nullable_delta,
                struct_bases,
                non_composite_named,
                struct_types,
                struct_generic_params,
                allow_unknown_const=allow_unknown_const,
                pack_bounds=pack_bounds,
            ):
                return True
        # TYPE-16c: a tuple of the type of `updated` is taken where the tuple's delta is expected.
        expected_members = unwrap_generic(value_type, "tuple")
        if expected_members and unwrap_generic(given, "tuple") is not None:
            updated = tuple_delta_updated_type(
                expected_members, non_composite_named, struct_types, pack_bounds=pack_bounds
            )
            # TYPE-16d.6: only a written tuple takes its entries' types from
            # updated. A held tuple must have that exact type already.
            if not isinstance(given, _LiteralType) or given.members is None:
                return _invariant_type_may_equal(
                    given, updated, allow_unknown_const=allow_unknown_const
                )
            entries = unwrap_generic(updated, "tuple")
            values = given.members
            return len(values) == len(entries) and all(
                not _decided_type_mismatch(value, entry, allow_unknown_const=allow_unknown_const)
                and concrete_type_may_widen_to(
                    value, entry, struct_bases, non_composite_named, struct_types,
                    struct_generic_params, allow_unknown_const=allow_unknown_const,
                    pack_bounds=pack_bounds,
                )
                for value, entry in zip(values, entries)
            )
        # TYPE-16b: an own-delta type is invariant in `T`; do not fall through to
        # elementwise generic argument widening.
        g_gen = split_generic_type(given)
        if g_gen is not None and g_gen[0] == "delta" and len(g_gen[1]) == 1:
            return _invariant_type_may_equal(
                g_gen[1][0], value_type, allow_unknown_const=allow_unknown_const
            )
        return False
    if _inherits_struct(
        given, exp, struct_bases, non_composite_named, struct_types, struct_generic_params, pack_bounds
    ):
        return True
    # Parameterized types: allow elementwise widening when head and arity match.
    g_gen = split_generic_type(given)
    e_gen = split_generic_type(exp)
    if g_gen is not None and e_gen is not None:
        g_head, g_args = g_gen
        e_head, e_args = e_gen
        if g_head == e_head:
            # TYPE-3 / ERR-15 require the same type arguments for a
            # generic struct application or a whole result connection.
            if g_head in struct_types or g_head == "result":
                return _invariant_type_may_equal(given, exp, allow_unknown_const=allow_unknown_const)
            if g_head == "list" and len(g_args) == 2 and len(e_args) == 1:
                g_args = g_args[:1]
            if g_head == "rolling_window":
                if len(g_args) == 2:
                    g_args = [g_args[0], g_args[1], g_args[1]]
                if len(e_args) == 2:
                    e_args = [e_args[0], e_args[1], e_args[1]]
            if len(g_args) == len(e_args):
                const_idxs = _const_arg_indices(g_head, len(g_args))
                for idx, (ga, ea) in enumerate(zip(g_args, e_args)):
                    if idx in const_idxs:
                        ok = (
                            const_type_args_may_equal(ga, ea)
                            if allow_unknown_const
                            else normalize_type_const_arg(ga) == normalize_type_const_arg(ea)
                        )
                        if not ok:
                            return False
                    else:
                        if not concrete_type_may_widen_to(
                            ga,
                            ea,
                            struct_bases,
                            non_composite_named,
                            struct_types,
                            struct_generic_params,
                            allow_unknown_const=allow_unknown_const,
                            pack_bounds=pack_bounds,
                        ):
                            return False
                return True
    return False


def _unify_const_type_arg(
    pattern: str,
    concrete: str,
    generic_params: frozenset[str],
    subst: dict[str, str],
    *,
    allow_unknown_const: bool = False,
    deferred: list[tuple[str, str]] | None = None,
) -> bool:
    pa = pattern.strip()
    ca = normalize_type_const_arg(concrete)
    if pa in generic_params:
        prev = subst.get(pa)
        if prev is not None:
            prev_n = normalize_type_const_arg(prev)
            if prev_n == ca:
                return True
            if allow_unknown_const:
                return const_type_args_may_equal(ca, prev_n)
            return False
        subst[pa] = ca
        return True
    subbed = _substitute_const_expr(pa, subst)
    pa_n = normalize_type_const_arg(subbed)
    if type_identifiers(pa_n) & generic_params:
        if deferred is not None:
            deferred.append((pa, ca))
            return True
        return allow_unknown_const
    if pa_n == ca:
        return True
    if allow_unknown_const:
        return const_type_args_may_equal(ca, pa_n)
    return False


def _tuple_delta_params(pattern: str, generic_params: frozenset[str]) -> set[str]:
    """Parameters inside a delta, including optional deltas in tuple positions."""
    if "delta<" not in pattern:
        return set()
    pattern = strip_nullable(pattern)
    delta = unwrap_generic(pattern, "delta")
    if delta and len(delta) == 1:
        return type_identifiers(delta[0]) & generic_params
    members = unwrap_generic(pattern, "tuple") or ()
    return set().union(*(_tuple_delta_params(m, generic_params) for m in members))


@dataclasses.dataclass
class _DeltaOperands:
    ordered: list[tuple[str, str]]
    sources: set[str]
    strict: set[tuple[str, str]]
    held_tuples: list[tuple[str, str]]


def _defer_normalized_deltas(
    pairs: list[tuple[str, str]], generic_params: frozenset[str], *, allow_nullable: bool = True,
) -> _DeltaOperands:
    """Consider deciding operands, then explicit deltas, then normalized changes."""
    def ambiguous_sources(
        pattern: str, given: str, deciding: list[tuple[str, str]],
    ) -> set[str]:
        pattern = strip_nullable(pattern)
        given = strip_nullable(given)
        delta = unwrap_generic(pattern, "delta")
        if delta and len(delta) == 1:
            source = strip_nullable(delta[0])
            if source in generic_params:
                # Even an explicit D = delta<V> can come from V, V? or D.
                return {source}
            if unwrap_generic(given, "delta") is not None:
                return set()
            members = unwrap_generic(source, "tuple")
            if not members:
                return set()
            # TYPE-16c/d: each updated position is itself an optional delta.
            pattern = tuple_delta_updated_type(members)
        patterns = unwrap_generic(pattern, "tuple")
        values = unwrap_generic(given, "tuple")
        if not patterns or not values or len(patterns) != len(values):
            return set()
        ambiguous = set()
        for child, value in zip(patterns, values):
            if not type_identifiers(child) & generic_params:
                continue
            nested: list[tuple[str, str]] = []
            child_sources = ambiguous_sources(child, value, nested)
            if child_sources:
                # An explicit child can decide the source of an earlier
                # normalized sibling. Still validate the complete update.
                if unwrap_generic(strip_nullable(value), "delta"):
                    explicit.append((child, value))
                ambiguous.update(child_sources)
                deciding.extend(nested)
            else:
                deciding.append((child, value))
        return ambiguous

    direct = []
    explicit = []
    deferred = []
    sources = set()
    strict = set()
    held_tuples = []

    def collect(pattern: str, given: str, *, sibling: bool = False) -> None:
        has_delta = bool(_tuple_delta_params(pattern, generic_params))
        if not has_delta and not sibling:
            direct.append((pattern, given))
            return
        # Strip the outer nullable conversion separately so only delta
        # positions get delta conversions, including on replay.
        members = unwrap_generic(strip_nullable(pattern), "tuple")
        values = unwrap_generic(strip_nullable(given), "tuple")
        if (
            members and values and len(members) == len(values)
            and not _reads_nullable_connection(given, pattern)
            and (allow_nullable or pattern.endswith("?") == given.endswith("?"))
        ):
            # Infer through the positions, but only a written tuple can
            # contextualize its entries. Recheck held types as a whole.
            if not isinstance(given, _LiteralType):
                held_tuples.append((strip_nullable(pattern), strip_nullable(given)))
            for child, value in zip(members, values):
                collect(child, value, sibling=True)
            return
        if not has_delta:
            # A written entry can acquire its outer optional. A held
            # tuple is also checked as a whole after substitution.
            if allow_nullable and pattern.endswith("?") and not given.endswith("?"):
                if given == "null":
                    return  # A written null fits but cannot decide a parameter.
                pattern = strip_nullable(pattern)
            if _typed_integer_mismatch(given, pattern):
                strict.add((pattern, given))
            direct.append((pattern, given))
            return
        deciding: list[tuple[str, str]] = []
        ambiguous = ambiguous_sources(pattern, given, deciding)
        if ambiguous:
            # A sibling such as delta<list<T>>? can already decide T.
            # Check the entire tuple after binding those children.
            direct.extend(deciding)
            sources.update(ambiguous)
            if unwrap_generic(strip_nullable(given), "delta"):
                explicit.append((pattern, given))
            else:
                deferred.append((pattern, given))
        else:
            direct.append((pattern, given))

    for pattern, given in pairs:
        collect(pattern, given)
    return _DeltaOperands(direct + explicit + deferred, sources, strict, held_tuples)


def unify_type_pattern(
    pattern: str,
    concrete: str,
    generic_params: frozenset[str],
    subst: dict[str, str],
    *,
    allow_widening: bool = False,
    allow_unknown_const: bool | None = None,
    allow_list_decay: bool = True,
    invariant: bool = False,
    struct_bases: dict[str, str] | None = None,
    deferred_const_checks: list[tuple[str, str]] | None = None,
    non_composite_named: frozenset[str] | set[str] = frozenset(),
    struct_types: frozenset[str] | set[str] = frozenset(),
    struct_generic_params: dict[str, tuple[str, ...]] | None = None,
    pack_bounds: dict[str, tuple[int, int | None]] | None = None,
    widened: set[str] | None = None,
) -> bool:
    if widened is None and allow_widening:
        outer_before = dict(subst)
        const_count = len(deferred_const_checks) if deferred_const_checks is not None else 0
        local_widened: set[str] = set()
        if not unify_type_pattern(
            pattern,
            concrete,
            generic_params,
            subst,
            allow_widening=allow_widening,
            allow_unknown_const=allow_unknown_const,
            allow_list_decay=allow_list_decay,
            invariant=invariant,
            struct_bases=struct_bases,
            deferred_const_checks=deferred_const_checks,
            non_composite_named=non_composite_named,
            struct_types=struct_types,
            struct_generic_params=struct_generic_params,
            pack_bounds=pack_bounds,
            widened=local_widened,
        ):
            subst.clear()
            subst.update(outer_before)
            if deferred_const_checks is not None:
                del deferred_const_checks[const_count:]
            return False
        if local_widened:
            resolved = substitute_type(
                pattern,
                subst,
                non_composite_named=non_composite_named,
                struct_types=struct_types,
                pack_bounds=pack_bounds,
            )
            unbound = generic_params - set(subst.keys())
            if not unify_type_pattern(
                resolved,
                concrete,
                unbound,
                {},
                allow_widening=True,
                allow_unknown_const=allow_unknown_const,
                allow_list_decay=allow_list_decay,
                invariant=invariant,
                struct_bases=struct_bases,
                deferred_const_checks=[] if deferred_const_checks is not None else None,
                non_composite_named=non_composite_named,
                struct_types=struct_types,
                struct_generic_params=struct_generic_params,
                pack_bounds=pack_bounds,
                widened=set(),
            ):
                subst.clear()
                subst.update(outer_before)
                if deferred_const_checks is not None:
                    del deferred_const_checks[const_count:]
                return False
        return True
    pattern = pattern.strip()
    if isinstance(concrete, _NullableConnection) and (
        pattern not in generic_params or pattern in subst
    ):
        # Resolve delta<T> before stripping the argument's connection marker.
        # An unbound bare T can still bind to the nullable type itself.
        place = substitute_type(
            pattern, subst, non_composite_named, struct_types, pack_bounds=pack_bounds
        )
        if _reads_nullable_connection(concrete, place):
            return False
    if not isinstance(concrete, _LiteralType):
        concrete = concrete.strip()
    sb = struct_bases or {}
    unk_const = allow_widening if allow_unknown_const is None else allow_unknown_const
    eff_widen = allow_widening and not invariant
    if eff_widen and concrete in ("unknown", "...unknown"):
        return True
    sequence = _sequence_literal_parts(concrete)
    if pattern in generic_params:
        prev = subst.get(pattern)
        # Check written entries against a decided place before decay
        # loses the count of a sequence or its literal context.
        written = isinstance(concrete, _LiteralType)
        if prev is not None and written and _decided_type_mismatch(
            concrete, prev, allow_unknown_const=unk_const
        ):
            return False
        argument = concrete
        concrete = _decay_unsized_sequences(concrete)
        if prev is not None:
            if prev == concrete:
                return True
            if allow_widening:
                if not invariant and concrete_type_may_widen_to(
                    argument if written else concrete,
                    prev,
                    sb,
                    non_composite_named,
                    struct_types,
                    struct_generic_params,
                    allow_unknown_const=unk_const,
                    pack_bounds=pack_bounds,
                ):
                    return True
                if invariant:
                    if _invariant_type_may_equal(concrete, prev, allow_unknown_const=unk_const):
                        return True
                    # GEN-2b.6 permits only inheritance to change a decided
                    # binding here, including when T itself is atomic<S>.
                    left, right = unwrap_generic(prev, "atomic"), unwrap_generic(concrete, "atomic")
                    child, parent = (left[0], right[0]) if left and right else (prev, concrete)
                    can_change = _inherits_struct(
                        child, parent, sb, non_composite_named, struct_types,
                        struct_generic_params, pack_bounds,
                    )
                else:
                    can_change = concrete_type_may_widen_to(
                        prev,
                        concrete,
                        sb,
                        non_composite_named,
                        struct_types,
                        struct_generic_params,
                        allow_unknown_const=unk_const,
                        pack_bounds=pack_bounds,
                    )
                if can_change:
                    subst[pattern] = concrete
                    if widened is not None:
                        widened.add(pattern)
                    return True
                if not invariant:
                    common = join_branch_types(
                        [prev, concrete],
                        sb,
                        non_composite_named,
                        struct_types,
                        struct_generic_params,
                        pack_bounds=pack_bounds,
                    )
                    if common is not None:
                        subst[pattern] = common
                        if widened is not None and common != prev:
                            widened.add(pattern)
                        return True
            return False
        subst[pattern] = concrete
        return True
    if eff_widen and pattern == "any":
        return True
    if sequence is not None and pattern.endswith("?"):
        return unify_type_pattern(
            pattern[:-1],
            concrete,
            generic_params,
            subst,
            allow_widening=allow_widening,
            allow_unknown_const=unk_const,
            allow_list_decay=allow_list_decay,
            invariant=invariant,
            struct_bases=sb,
            deferred_const_checks=deferred_const_checks,
            non_composite_named=non_composite_named,
            struct_types=struct_types,
            struct_generic_params=struct_generic_params,
            pack_bounds=pack_bounds,
            widened=widened,
        )
    if pattern.endswith("?") and concrete.endswith("?"):
        return unify_type_pattern(
            pattern[:-1],
            concrete[:-1],
            generic_params,
            subst,
            allow_widening=allow_widening,
            allow_unknown_const=unk_const,
            allow_list_decay=allow_list_decay,
            invariant=invariant,
            struct_bases=sb,
            deferred_const_checks=deferred_const_checks,
            non_composite_named=non_composite_named,
            struct_types=struct_types,
            struct_generic_params=struct_generic_params,
            pack_bounds=pack_bounds,
            widened=widened,
        )
    if eff_widen and pattern.endswith("?"):
        if concrete == "null":
            return True
        return unify_type_pattern(
            pattern[:-1],
            concrete,
            generic_params,
            subst,
            allow_widening=True,
            allow_unknown_const=unk_const,
            allow_list_decay=allow_list_decay,
            invariant=invariant,
            struct_bases=sb,
            deferred_const_checks=deferred_const_checks,
            non_composite_named=non_composite_named,
            struct_types=struct_types,
            struct_generic_params=struct_generic_params,
            pack_bounds=pack_bounds,
            widened=widened,
        )
    if eff_widen and concrete.endswith("?"):
        return unify_type_pattern(
            pattern,
            concrete[:-1],
            generic_params,
            subst,
            allow_widening=True,
            allow_unknown_const=unk_const,
            allow_list_decay=allow_list_decay,
            invariant=invariant,
            struct_bases=sb,
            deferred_const_checks=deferred_const_checks,
            non_composite_named=non_composite_named,
            struct_types=struct_types,
            struct_generic_params=struct_generic_params,
            pack_bounds=pack_bounds,
            widened=widened,
        )
    p_gen = split_generic_type(pattern)
    c_gen = split_generic_type(concrete)
    tuple_delta = None
    if (
        eff_widen
        and p_gen is not None
        and p_gen[0] == "delta"
        and len(p_gen[1]) == 1
        and type_identifiers(pattern) & generic_params
    ):
        # TYPE-16g.3 admits the non-nullable delta in a nullable delta's place.
        inner = strip_nullable(p_gen[1][0])
        if inner in subst:
            # An explicit delta may also be its own source (TYPE-16b.3).
            # Check the resolved delta before extracting its argument.
            resolved = substitute_type(
                pattern, subst, non_composite_named, struct_types, pack_bounds=pack_bounds
            )
            if _decided_type_mismatch(
                concrete, resolved, allow_unknown_const=unk_const
            ):
                return False
            if concrete_type_may_widen_to(
                concrete, resolved, sb, non_composite_named, struct_types,
                struct_generic_params, allow_unknown_const=unk_const, pack_bounds=pack_bounds,
            ):
                return True
        members = unwrap_generic(inner, "tuple")
        if members and c_gen and c_gen[0] == "tuple":
            # Infer through the updated positions, then check the complete
            # tuple against the resolved delta below (TYPE-16d.6).
            tuple_delta = pattern
            pattern = tuple_delta_updated_type(
                members, non_composite_named, struct_types, pack_bounds=pack_bounds
            )
            p_gen = split_generic_type(pattern)
        elif inner in generic_params and (c_gen is None or c_gen[0] != "delta"):
            # TYPE-16a. A scalar is its own delta. A whole collection or
            # struct is the delta of its atomic form, not of the collection.
            value = str(concrete)
            if _is_own_delta_inner(concrete, struct_types, pack_bounds=pack_bounds):
                value = f"atomic<{concrete}>"
            if normalize_type(
                f"delta<{value}>", non_composite_named, struct_types, pack_bounds=pack_bounds
            ) != concrete:
                return False
            if inner in subst:
                # GEN-2b.6: compare the atomic sources, then replay earlier
                # operands with the ancestor, including invariant deltas.
                if not _atomic_struct_inherits(
                    subst[inner], value, sb, non_composite_named, struct_types,
                    struct_generic_params, pack_bounds,
                ):
                    return False
                if widened is not None:
                    widened.add(inner)
            subst[inner] = value
            return True
    if sequence is not None and p_gen is not None:
        p_head, p_args = p_gen
        elem_ty, count = sequence
        if not type_identifiers(pattern) & (generic_params - subst.keys()):
            target = substitute_type(
                pattern, subst, non_composite_named, struct_types, pack_bounds=pack_bounds
            )
            if _decided_type_mismatch(concrete, target, allow_unknown_const=unk_const):
                return False
        if p_head == "set" and len(p_args) == 1 and eff_widen:
            return unify_type_pattern(
                p_args[0],
                elem_ty,
                generic_params,
                subst,
                allow_widening=allow_widening,
                allow_unknown_const=unk_const,
                allow_list_decay=allow_list_decay,
                invariant=invariant,
                struct_bases=sb,
                deferred_const_checks=deferred_const_checks,
                non_composite_named=non_composite_named,
                struct_types=struct_types,
                struct_generic_params=struct_generic_params,
                pack_bounds=pack_bounds,
                widened=widened,
            )
        if p_head == "list" and eff_widen:
            if not unify_type_pattern(
                p_args[0],
                elem_ty,
                generic_params,
                subst,
                allow_widening=True,
                allow_unknown_const=unk_const,
                allow_list_decay=allow_list_decay,
                invariant=invariant,
                struct_bases=sb,
                deferred_const_checks=deferred_const_checks,
                non_composite_named=non_composite_named,
                struct_types=struct_types,
                struct_generic_params=struct_generic_params,
                pack_bounds=pack_bounds,
                widened=widened,
            ):
                return False
            return len(p_args) == 1 or _unify_const_type_arg(
                p_args[1],
                str(count),
                generic_params,
                subst,
                allow_unknown_const=unk_const,
                deferred=deferred_const_checks,
            )
        if p_head == "list":
            concrete = f"list<{elem_ty}, {count}>"
            c_gen = split_generic_type(concrete)
    if p_gen is not None and c_gen is not None:
        p_head, p_args = p_gen
        c_head, c_args = c_gen
        if p_head != c_head:
            if eff_widen and not (type_identifiers(pattern) & generic_params):
                return concrete_type_may_widen_to(
                    concrete,
                    pattern,
                    sb,
                    non_composite_named,
                    struct_types,
                    struct_generic_params,
                    allow_unknown_const=unk_const,
                    pack_bounds=pack_bounds,
                )
            return False
        # TYPE-16b: an own-delta type is invariant in `T`, except `delta<V>` widens to `delta<V?>`.
        # Keep `allow_widening` active for GEN-2b type-variable widening (e.g., `Round -> Shape`
        # into `delta<tuple<Shape, str>>`), while marking the inner comparison `invariant=True`.
        if p_head == "delta" and len(p_args) == 1 and len(c_args) == 1:
            if eff_widen and not (type_identifiers(pattern) & generic_params):
                return concrete_type_may_widen_to(
                    concrete,
                    pattern,
                    sb,
                    non_composite_named,
                    struct_types,
                    struct_generic_params,
                    allow_unknown_const=unk_const,
                    pack_bounds=pack_bounds,
                )
            pa, ca = p_args[0], c_args[0]
            if eff_widen and pa.endswith("?") and not ca.endswith("?"):
                pa = pa[:-1]
            return unify_type_pattern(
                pa,
                ca,
                generic_params,
                subst,
                allow_widening=allow_widening,
                allow_unknown_const=unk_const,
                allow_list_decay=False,
                invariant=True,
                struct_bases=sb,
                deferred_const_checks=deferred_const_checks,
                non_composite_named=non_composite_named,
                struct_types=struct_types,
                struct_generic_params=struct_generic_params,
                pack_bounds=pack_bounds,
                widened=widened,
            )
        # TYPE-10: a fixed-size list is admitted at an unsized list parameter.
        if allow_list_decay and p_head == "list" and len(p_args) == 1 and len(c_args) == 2:
            c_args = c_args[:1]
        # TYPE-11: omitted minimum equals maximum (allows generic rolling_window<V, Max, Min>
        # to unify with rolling_window<V, Max>, and vice versa when Min == Max).
        if p_head == "rolling_window":
            if len(p_args) == 2:
                p_args = [p_args[0], p_args[1], p_args[1]]
            if len(c_args) == 2:
                c_args = [c_args[0], c_args[1], c_args[1]]
        if len(p_args) != len(c_args):
            return False
        const_idxs = _const_arg_indices(p_head, len(p_args))
        for idx, (pa, ca) in enumerate(zip(p_args, c_args)):
            if idx in const_idxs:
                if not _unify_const_type_arg(
                    pa,
                    ca,
                    generic_params,
                    subst,
                    allow_unknown_const=unk_const,
                    deferred=deferred_const_checks,
                ):
                    return False
            else:
                if not unify_type_pattern(
                    pa,
                    ca,
                    generic_params,
                    subst,
                    allow_widening=allow_widening,
                    allow_unknown_const=unk_const,
                    # Each written tuple entry has its own outer place.
                    # TYPE-10 does not erase sizes inside a held list.
                    allow_list_decay=p_head == "tuple" and isinstance(concrete, _LiteralType),
                    invariant=invariant or p_head in ("list", "result") or p_head in struct_types,
                    struct_bases=sb,
                    deferred_const_checks=deferred_const_checks,
                    non_composite_named=non_composite_named,
                    struct_types=struct_types,
                    struct_generic_params=struct_generic_params,
                    pack_bounds=pack_bounds,
                    widened=widened,
                ):
                    return False
        if tuple_delta:
            resolved = substitute_type(
                tuple_delta, subst, non_composite_named, struct_types, pack_bounds=pack_bounds
            )
            return concrete_type_may_widen_to(
                concrete, resolved, sb, non_composite_named, struct_types,
                struct_generic_params, allow_unknown_const=unk_const, pack_bounds=pack_bounds,
            )
        return True
    if eff_widen:
        return concrete_type_may_widen_to(
            concrete,
            pattern,
            sb,
            non_composite_named,
            struct_types,
            struct_generic_params,
            allow_unknown_const=unk_const,
            pack_bounds=pack_bounds,
        )
    if unk_const:
        return (
            exact_param_may_match(concrete, pattern)
            if allow_list_decay
            else _invariant_type_may_equal(concrete, pattern, allow_unknown_const=True)
        )
    if not allow_list_decay:
        return _invariant_type_may_equal(concrete, pattern, allow_unknown_const=False)
    return exact_param_match(concrete, pattern)


def candidate_matches_concrete(
    index: CoreIndex,
    cand: CandidateSpec,
    required_phase: str,  # "const" | "temporal"
    arg_types: tuple[str, ...],
    named_arg_types: dict[str, str],
    config_names: set[str],
    option_values: dict[str, str | None],
    target_type: str | None,
    expected_type: str | None,
) -> bool:
    if not cand.is_concrete:
        return False

    # GEN-5 phase check:
    # - In value code / runtime hooks / value-only composition: need a concrete `const` candidate.
    # - In composition with a temporal argument: a program's temporal candidate outranks a value
    #   candidate of the same parameter types, so only a concrete `temporal` candidate protects it.
    if cand.phase != required_phase:
        return False

    # GEN-5 requested result check for EVERY exported operator.
    requested_ret = target_type if cand.op == "convert" else expected_type
    if cand.op == "convert" and requested_ret is None:
        return False
    if not return_type_matches(
        cand.return_type,
        requested_ret,
        op_declares_result=operator_declares_result(index, cand.op),
        connection=cand.phase == "temporal",
    ):
        return False

    # Check options / config arguments.
    param_types_by_name: dict[str, str] = {}
    for opt in cand.config_params:
        param_types_by_name[opt.name] = opt.type_str
    for opt in cand.const_generic_params:
        param_types_by_name[opt.name] = opt.type_str
    for p in cand.value_params:
        param_types_by_name[p.name] = p.type_str

    allowed_opts = set(param_types_by_name.keys())
    named_args = set(named_arg_types.keys())
    if not config_names.issubset(allowed_opts):
        return False
    if not named_args.issubset(allowed_opts):
        return False

    # Verify every named argument's type exactly (no widening).
    for nname, nty in named_arg_types.items():
        expected_ty = param_types_by_name[nname]
        if not exact_param_match(nty, expected_ty):
            return False

    # Bind effective option / const-generic values and check required options.
    bound_const_values: dict[str, str | None] = {}
    supplied_opts = config_names | named_args
    for opt in (*cand.config_params, *cand.const_generic_params):
        if opt.name in supplied_opts:
            bound_const_values[opt.name] = option_values.get(opt.name)
        elif opt.has_default:
            bound_const_values[opt.name] = opt.default_value
        else:
            return False

    # Evaluate candidate `requires` guard; fail closed on False or unknown (None).
    if cand.requires_expr is not None:
        guard = eval_requires(cand.requires_expr, bound_const_values, index.enum_types)
        if guard is not True:
            return False

    # Check positional value arguments against value params not supplied by name (exact types only).
    positional_params = [p for p in cand.value_params if p.name not in named_args]
    if any(p.is_pack for p in positional_params):
        pack_idx = next(i for i, p in enumerate(positional_params) if p.is_pack)
        if len(arg_types) < pack_idx:
            return False
        for i in range(pack_idx):
            if not exact_param_match(arg_types[i], positional_params[i].type_str):
                return False
        pack_param = positional_params[pack_idx]
        if pack_param.is_named_pack or pack_param.pack_element_type is None:
            return False
        elem_ty = pack_param.pack_element_type
        card = _pack_cardinality(elem_ty)
        pack_args = arg_types[pack_idx:]
        if card is not None:
            elem_ty, minimum, maximum = card
            if any(a.startswith("...") for a in pack_args):
                return False
            if len(pack_args) < minimum or (
                maximum is not None and len(pack_args) > maximum
            ):
                return False
        for a in pack_args:
            if a == f"...{elem_ty}":
                continue
            if not exact_param_match(a, elem_ty):
                return False
        return True

    required_count = sum(1 for p in positional_params if not p.has_default)
    if len(arg_types) < required_count or len(arg_types) > len(positional_params):
        return False
    for given, expected in zip(arg_types, positional_params):
        if not exact_param_match(given, expected.type_str):
            return False
    return True


def is_authorized_by_requires(
    index: CoreIndex,
    op: str,
    arg_types: tuple[str, ...],
    target_type: str | None,
    expected_type: str | None,
    required_ops: list[RequiredOp],
    body_generic_params: frozenset[str],
) -> bool:
    requested_ret = target_type if op == "convert" else expected_type
    op_decl_res = operator_declares_result(index, op)
    for req in required_ops:
        if req.op != op:
            continue
        req_text = " ".join(req.arg_types) + " " + (req.return_type or "")
        if not (type_identifiers(req_text) & body_generic_params):
            continue
        if len(req.arg_types) != len(arg_types):
            continue
        if all(a == r for a, r in zip(arg_types, req.arg_types)):
            if req.return_type is not None and requested_ret is not None:
                if not return_type_matches(req.return_type, requested_ret, op_declares_result=op_decl_res):
                    continue
            return True
    return False


def format_generic_candidates(
    index: CoreIndex,
    op: str,
    required_phase: str,
    arg_types: tuple[str, ...],
    target_type: str | None,
) -> tuple[str, ...]:
    cands = index.candidates.get(op, [])
    generic_cands = [
        c
        for c in cands
        if not c.is_concrete and (required_phase != "const" or c.phase == "const")
    ]
    if op == "convert" and target_type is not None:
        narrowed = [
            c
            for c in generic_cands
            if c.return_type is None
            or c.return_type == target_type
            or c.return_type == f"result<{target_type}, error>"
            or bool(type_identifiers(c.return_type) & c.generic_type_params)
        ]
        if narrowed:
            generic_cands = narrowed
    arity_matched = [
        c
        for c in generic_cands
        if any(p.is_pack for p in c.value_params)
        or (
            sum(1 for p in c.value_params if not p.has_default)
            <= len(arg_types)
            <= len(c.value_params)
        )
    ]
    if arity_matched:
        generic_cands = arity_matched
    return tuple(f"{c.rel_path}:{c.line}: {c.signature}" for c in generic_cands)


class BodyAuditor:
    pack_bounds: dict[str, tuple[int, int | None]] | None = None

    def __init__(
        self,
        index: CoreIndex,
        sf: SourceFileInfo,
        fn_decl: Node,  # Any of AUDITED_ITEM_KINDS.
        check_switch_eq: bool,
    ) -> None:
        self.index = index
        self.sf = sf
        self.src = sf.source_bytes
        self.fn_decl = fn_decl
        self.check_switch_eq = check_switch_eq

        name, _exp, _impl, phase = decl_name_and_flags(fn_decl, self.src)
        self.fn_name = name
        self.phase = phase  # "const" | "temporal"
        self.in_runtime_hook = False
        self.body_sig = decl_signature_header(fn_decl, self.src)
        self.non_composite_named = frozenset(index.enum_types | index.native_types)
        self.generic_params, const_gens = parse_generic_params(fn_decl, self.src)
        self.pack_bounds = parse_generic_pack_bounds(fn_decl, self.src)
        self.const_generic_names = frozenset(o.name for o in const_gens)
        self.required_ops = parse_positive_required_ops(fn_decl, self.src)
        self.caller_requires = parse_requires_expr(fn_decl, self.src)
        (
            self.caller_type_eqs,
            self.caller_type_neqs,
            self.caller_type_in,
            self.caller_const_eqs,
        ) = extract_caller_constraints(
            self.caller_requires,
            self.generic_params,
            self.const_generic_names,
            index.enum_types,
            self.non_composite_named,
            index.struct_types,
            pack_bounds=self.pack_bounds,
        )
        self.required_ops = [
            RequiredOp(
                op=req.op,
                arg_types=tuple(self._resolve_caller_type(ty) for ty in req.arg_types),
                return_type=(
                    self._resolve_caller_type(req.return_type)
                    if req.return_type is not None
                    else None
                ),
            )
            for req in self.required_ops
        ]
        raw_ret = parse_return_type(fn_decl, self.src)
        self.return_type = self._resolve_caller_type(raw_ret) if raw_ret is not None else None

        # Every local name in scope, with None for one of unknown type: a local
        # hides the module constant and the operator of its name.
        self.env: dict[str, str | None] = {}
        self.const_values: dict[str, str] = {}
        self.temporal_vars: set[str] = set()
        self.uncertain_vars: set[str] = set()
        self.taint_events = 0
        self.tainted_vars: set[str] = set()
        self.taint_marks: list[int] = [0]
        self.pack_key_vars: set[str] = set()
        self.fn_param_names: set[str] = set()

        for opt in const_gens:
            self.env[opt.name] = self._resolve_caller_type(opt.type_str)
        for opt in parse_config_params(fn_decl, self.src):
            self.env[opt.name] = self._resolve_caller_type(opt.type_str)
        for p in parse_value_params(fn_decl, self.src):
            pt = self._resolve_caller_type(p.type_str)
            self.env[p.name] = pt
            if split_function_type(pt) is not None:
                self.fn_param_names.add(p.name)
            elif self.phase == "temporal" and not p.is_const:
                self.temporal_vars.add(p.name)

        self.findings: list[Finding] = []
        self.checked_calls: int = 0
        self.unresolved_calls: list[str] = []

    def _canon_type(self, ty: str) -> str:
        return normalize_type(
            ty, self.non_composite_named, self.index.struct_types, pack_bounds=self.pack_bounds
        )

    def _resolve_caller_type(self, ty: str) -> str:
        norm = self._canon_type(ty)
        if self.caller_type_eqs or self.caller_const_eqs:
            merged = {**self.caller_const_eqs, **self.caller_type_eqs}
            norm = substitute_type(
                norm,
                merged,
                non_composite_named=self.non_composite_named,
                struct_types=self.index.struct_types,
                pack_bounds=self.pack_bounds,
            )
        return norm

    def _resolve_explicit_operator_return(self, op: str, gen_args: list[str]) -> str | None:
        """Bind written `<...>` generic arguments against `OperatorDecl` to obtain an explicit return type.

        Resolve written arguments in the caller's scope (including caller type equalities) BEFORE
        substituting into `OperatorDecl`'s return type, and check only for unbound callee generic
        parameters so a caller parameter sharing a callee's parameter name is not discarded.
        """
        if not gen_args:
            return None
        op_ret = self.index.operator_returns.get(op)
        param_order = self.index.operator_generic_param_order.get(op, ())
        op_gens = self.index.operator_generic_params.get(op, frozenset())
        if op_ret is None or not param_order:
            return None
        gen_subst = {
            pname: self._resolve_caller_type(arg) for pname, arg in zip(param_order, gen_args)
        }
        unbound_callee_gens = op_gens - set(gen_subst.keys())
        if type_identifiers(op_ret) & unbound_callee_gens:
            return None
        return substitute_type(
            op_ret,
            gen_subst,
            non_composite_named=self.non_composite_named,
            struct_types=self.index.struct_types,
            pack_bounds=self.pack_bounds,
        )

    def audit(self) -> None:
        self.audit_declaration()
        body = self.fn_decl.first_child("Block") or self.fn_decl.first_child("ArrowBody")
        if body is None:
            return
        if body.kind == "ArrowBody":
            for c in body.significant_children():
                if c.kind != "FatArrow":
                    self.visit_expr(c, expected_type=self.return_type)
        else:
            self.visit_block(body, expected_type=self.return_type)

    def audit_declaration(self) -> None:
        """Audit the expressions the declaration holds outside its body.

        Each is value code whatever the declaration's phase: a default and a constant are
        compile-time values (UNIT-8, UNIT-13), and an `expect` condition reads each parameter
        as its value (FN-20).
        """
        decl = self.fn_decl
        self.in_runtime_hook = True
        try:
            for list_kind, param_kind in (
                ("GenericParams", "GenericParam"),
                ("ConfigParamList", "Param"),
                ("ParamList", "Param"),
            ):
                params = decl.first_child(list_kind)
                for param in params.children_of(param_kind) if params is not None else ():
                    self._visit_declared_value(param)
            for clause in decl.children_of("ExpectClause"):
                for c in clause.significant_children():
                    if c.kind not in ("Ident", "KwRaises", "Str"):
                        self.visit_expr(c, expected_type="bool")
            if decl.kind == "ConstantDecl":
                self._visit_declared_value(decl)
            for member in decl.children_of("EnumMember"):
                self._visit_declared_value(member)
            for member in decl.children_of("StructMember"):
                self._visit_declared_value(member, self._inherited_field_type(member))
            for properties in decl.children_of("OperatorProperties"):
                # One value serves every type the block names, so each asks for it.
                types = [
                    self._canon_type(c.text(self.src))
                    for c in properties.significant_children()
                    if c.kind in TYPE_NODE_KINDS
                ]
                for prop in properties.children_of("OperatorProperty"):
                    for ty in types:
                        self._visit_declared_value(prop, ty)
            self.findings = list(dict.fromkeys(self.findings))
            self.unresolved_calls = list(dict.fromkeys(self.unresolved_calls))
        finally:
            self.in_runtime_hook = False

    def _visit_declared_value(self, node: Node, expected_type: str | None = None) -> None:
        """Visit the value `node` gives after `=`, as the type it declares or `expected_type`."""
        value = expression_after_eq(node)
        if value is None:
            return
        for c in node.significant_children():
            if c.kind == "Eq":
                break
            if c.kind in TYPE_NODE_KINDS:
                expected_type = self._resolve_caller_type(c.text(self.src))
        self.visit_expr(value, expected_type=expected_type)

    def _inherited_field_type(self, member: Node) -> str | None:
        """The type of the inherited field that `name = value` gives a default."""
        struct_name = next(
            c.text(self.src) for c in self.fn_decl.significant_children() if c.kind == "Ident"
        )
        fields = self._struct_constructor_fields(
            struct_name, {}, pack_bounds=self.pack_bounds
        ) or {}
        return fields.get(member.significant_children()[0].text(self.src))

    def visit_block(self, block: Node, expected_type: str | None = None) -> ExprInfo:
        saved_env = dict(self.env)
        saved_consts = dict(self.const_values)
        saved_temporal = set(self.temporal_vars)
        saved_uncertain = set(self.uncertain_vars)
        saved_tainted = set(self.tainted_vars)
        saved_pack_keys = set(self.pack_key_vars)
        last_expr = ExprInfo(None, False)
        try:
            stmts = [s for s in block.significant_children() if s.kind not in ("LBrace", "RBrace")]
            for idx, stmt in enumerate(stmts):
                is_last = idx == len(stmts) - 1
                if is_last and stmt.kind == "ExprStmt":
                    for c in stmt.significant_children():
                        last_expr = self.visit_expr(c, expected_type=expected_type)
                else:
                    self.visit_stmt(stmt)
            return last_expr
        finally:
            self.env = saved_env
            self.const_values = saved_consts
            self.temporal_vars = saved_temporal
            self.uncertain_vars = saved_uncertain
            self.tainted_vars = saved_tainted
            self.pack_key_vars = saved_pack_keys

    def visit_stmt(self, stmt: Node) -> None:
        k = stmt.kind
        if k in ("LocalDecl", "StateDecl", "CacheDecl"):
            self.visit_local_decl(stmt)
        elif k == "InjectDecl":
            for c in stmt.significant_children():
                if c.kind == "Ident":
                    name = c.text(self.src)
                    if name == "out" and self.return_type:
                        self.env["out"] = f"endpoint<{self.return_type}>"
                    else:
                        self.env[name] = INJECTED_CAPABILITY_TYPES.get(name)
        elif k == "ExprStmt":
            for c in stmt.significant_children():
                self.visit_expr(c)
        elif k == "ReturnStmt":
            for c in stmt.significant_children():
                if c.kind != "KwReturn":
                    self.visit_expr(c, expected_type=self.return_type)
        elif k == "YieldStmt":
            for c in stmt.significant_children():
                if c.kind not in ("KwYield", "Colon"):
                    self.visit_expr(c)
        elif k == "AssignStmt":
            self.visit_assign_stmt(stmt)
        elif k == "WhileStmt":
            for c in stmt.significant_children():
                if c.kind == "Block":
                    self.visit_block(c)
                elif c.kind != "KwWhile":
                    self.visit_expr(c, expected_type="bool")
        elif k == "ForStmt":
            self.visit_for_stmt(stmt)
        elif k == "SwitchStmt":
            self.visit_switch_stmt(stmt)
        elif k == "WhenStmt":
            prev_hook = self.in_runtime_hook
            self.in_runtime_hook = True
            try:
                for c in stmt.significant_children():
                    if c.kind == "Block":
                        self.visit_block(c)
                    elif c.kind != "KwWhen":
                        self.visit_expr(c, expected_type="bool")
            finally:
                self.in_runtime_hook = prev_hook
        elif k == "LifecycleBlock":
            prev_hook = self.in_runtime_hook
            self.in_runtime_hook = True
            try:
                for c in stmt.significant_children():
                    if c.kind == "Block":
                        self.visit_block(c)
            finally:
                self.in_runtime_hook = prev_hook
        elif k == "Block":
            self.visit_block(stmt)
        else:
            self.visit_expr(stmt)

    def visit_local_decl(self, stmt: Node) -> None:
        sig = stmt.significant_children()
        name = ""
        explicit_ty: str | None = None
        init_node: Node | None = None
        after_eq = False
        for c in sig:
            if c.kind in ("KwLet", "KwVar", "KwState", "KwCache"):
                continue
            if c.kind == "Ident" and not name:
                name = c.text(self.src)
                continue
            if c.kind == "Colon":
                continue
            if c.kind in TYPE_NODE_KINDS and not after_eq and explicit_ty is None:
                explicit_ty = self._canon_type(c.text(self.src))
                continue
            if c.kind == "Eq":
                after_eq = True
                continue
            if after_eq and init_node is None:
                init_node = c
                break
        taint_before = self.taint_events
        inferred = (
            self.visit_expr(init_node, expected_type=explicit_ty)
            if init_node is not None
            else ExprInfo(None, False)
        )
        decl_tainted = self.taint_events != taint_before
        if name:
            ty = explicit_ty or inferred.ty
            if explicit_ty is None and ty is not None:
                ty = _decay_unsized_sequences(ty)
            self.env[name] = ty
            if decl_tainted:
                self.tainted_vars.add(name)
            else:
                self.tainted_vars.discard(name)
            if inferred.ty is None:
                self.uncertain_vars.add(name)
            else:
                self.uncertain_vars.discard(name)
            if self.phase == "temporal" and not self.in_runtime_hook and inferred.is_temporal:
                self.temporal_vars.add(name)
            else:
                self.temporal_vars.discard(name)
            if init_node is not None and not inferred.is_temporal:
                cval = extract_const_token(init_node, self.src)
                if cval is not None and is_const_literal(cval, self.index.enum_types):
                    self.const_values[name] = cval
                else:
                    self.const_values.pop(name, None)

    def visit_assign_stmt(self, stmt: Node) -> None:
        sig = stmt.significant_children()
        if len(sig) < 3:
            for c in sig:
                self.visit_expr(c)
            return
        lhs, op_tok, rhs = sig[0], sig[1], sig[2]
        lhs_info = self.visit_expr(lhs)
        taint_before = self.taint_events
        rhs_info = self.visit_expr(rhs, expected_type=lhs_info.ty)
        assign_tainted = self.taint_events != taint_before
        op_txt = op_tok.text(self.src)
        if op_txt == "=" and lhs.kind == "NameExpr":
            lname = lhs.text(self.src).strip()
            if assign_tainted:
                self.tainted_vars.add(lname)
            elif not (type_identifiers(rhs_info.ty or "") & self.generic_params):
                self.tainted_vars.discard(lname)
            if rhs_info.ty is None:
                self.uncertain_vars.add(lname)
            elif not (type_identifiers(rhs_info.ty or "") & self.generic_params):
                self.uncertain_vars.discard(lname)
            if self.phase == "temporal" and not self.in_runtime_hook and rhs_info.is_temporal:
                self.temporal_vars.add(lname)
            elif not (type_identifiers(rhs_info.ty or "") & self.generic_params):
                self.temporal_vars.discard(lname)
        if op_txt in COMPOUND_ASSIGN_TO_OPERATOR:
            op_name = COMPOUND_ASSIGN_TO_OPERATOR[op_txt]
            self.check_operator_call(
                node=stmt,
                op=op_name,
                arg_types=(lhs_info.ty or "unknown", rhs_info.ty or "unknown"),
                named_arg_types={},
                config_names=set(),
                option_values={},
                target_type=None,
                expected_type=lhs_info.ty,
                has_temporal_arg=(lhs_info.is_temporal or rhs_info.is_temporal),
            )

    def visit_for_stmt(self, stmt: Node) -> None:
        sig = stmt.significant_children()
        loop_vars: list[str] = []
        iterable: Node | None = None
        block: Node | None = None
        seen_in = False
        for c in sig:
            if c.kind == "KwFor":
                continue
            if c.kind == "Ident" and c.text(self.src) == "in" and not seen_in:
                seen_in = True
                continue
            if not seen_in:
                if c.kind == "Ident":
                    loop_vars.append(c.text(self.src))
                continue
            if c.kind == "Block":
                block = c
                break
            if iterable is None:
                iterable = c

        taint_before = self.taint_events
        iter_info = self.visit_expr(iterable) if iterable is not None else ExprInfo(None, False)
        iter_tainted = self.taint_events != taint_before
        saved_env = dict(self.env)
        saved_temporal = set(self.temporal_vars)
        saved_uncertain = set(self.uncertain_vars)
        saved_tainted = set(self.tainted_vars)
        saved_pack_keys = set(self.pack_key_vars)
        try:
            self._bind_loop_vars(loop_vars, iterable, iter_info)
            if iter_tainted:
                self.tainted_vars.update(loop_vars)
            else:
                self.tainted_vars.difference_update(loop_vars)
            if block is not None:
                self.visit_block(block)
        finally:
            self.env = saved_env
            self.temporal_vars = saved_temporal
            self.uncertain_vars = saved_uncertain
            self.tainted_vars = saved_tainted
            self.pack_key_vars = saved_pack_keys

    def _bind_loop_vars(
        self, loop_vars: list[str], iterable: Node | None, iter_info: ExprInfo
    ) -> None:
        if not loop_vars:
            return
        self.env.update(dict.fromkeys(loop_vars))
        if iterable is not None and iterable.kind == "RangeExpr":
            self.env[loop_vars[0]] = "i64"
            self.temporal_vars.discard(loop_vars[0])
            return
        if iterable is not None and iterable.kind == "CallExpr":
            callee = iterable.first_child("NameExpr")
            if callee is not None and callee.text(self.src) == "arg_keys":
                self.env[loop_vars[0]] = "str"
                self.pack_key_vars.add(loop_vars[0])
                self.temporal_vars.discard(loop_vars[0])
                return
        if iter_info.is_temporal and not self.in_runtime_hook:
            for v in loop_vars:
                self.temporal_vars.add(v)
        iter_ty = iter_info.ty
        if iter_ty is None:
            return
        if iter_ty.startswith("..."):
            elem = iter_ty[3:].strip()
            card = _pack_cardinality(elem)
            self.env[loop_vars[0]] = card[0] if card is not None else elem
            return
        sequence_args = unwrap_generic(iter_ty, "sequence")
        if sequence_args:
            self.env[loop_vars[0]] = sequence_args[0]
            return
        list_args = unwrap_generic(iter_ty, "list")
        if list_args:
            self.env[loop_vars[0]] = list_args[0]
            return
        set_args = unwrap_generic(iter_ty, "set")
        if set_args:
            self.env[loop_vars[0]] = set_args[0]
            return
        dict_args = unwrap_generic(iter_ty, "dict")
        if dict_args and len(dict_args) == 2:
            if len(loop_vars) == 2:
                self.env[loop_vars[0]] = dict_args[0]
                self.env[loop_vars[1]] = dict_args[1]
            else:
                self.env[loop_vars[0]] = dict_args[0]

    def visit_switch_stmt(self, stmt: Node) -> None:
        sig = stmt.significant_children()
        selector: Node | None = None
        for c in sig:
            if c.kind == "KwSwitch":
                continue
            if c.kind not in ("LBrace", "RBrace", "SwitchCase", "SwitchDefault"):
                selector = c
                break
        sel_info = self.visit_expr(selector) if selector is not None else ExprInfo(None, False)
        sel_ty = sel_info.ty

        if self.check_switch_eq:
            if sel_ty is None or sel_ty == "unknown":
                line, col = self.sf.line_col(stmt.start)
                sel_text = selector.text(self.src) if selector is not None else "<selector>"
                self.unresolved_calls.append(
                    f"{self.sf.rel_path}:{line}:{col}: unresolved selector type for "
                    f"`switch {sel_text}` in `{self.body_sig}`"
                )
            elif not (type_identifiers(sel_ty) & self.generic_params):
                required_phase = (
                    "temporal"
                    if self.phase == "temporal" and not self.in_runtime_hook and sel_info.is_temporal
                    else "const"
                )
                has_concrete_eq = any(
                    candidate_matches_concrete(
                        self.index,
                        c,
                        required_phase,
                        (sel_ty, sel_ty),
                        {},
                        set(),
                        {},
                        None,
                        "bool",
                    )
                    for c in self.index.candidates.get("eq_", [])
                )
                if not has_concrete_eq:
                    line, col = self.sf.line_col(stmt.start)
                    sel_text = selector.text(self.src) if selector is not None else "<selector>"
                    self.findings.append(
                        Finding(
                            kind="switch_eq",
                            file=self.sf.rel_path,
                            line=line,
                            col=col,
                            body=self.body_sig,
                            operator="eq_",
                            call=f"switch {sel_text}",
                            operand_types=(sel_ty, sel_ty),
                            target_type=None,
                            generic_candidates=format_generic_candidates(
                                self.index, "eq_", required_phase, (sel_ty, sel_ty), None
                            ),
                            reason=(
                                f"under CTRL-6, `switch` on `{sel_ty}` relies on `eq_({sel_ty}, {sel_ty})`, "
                                "which has no concrete core candidate and can be redirected by a program candidate"
                            ),
                            call_phase=required_phase,
                        )
                    )

        for c in sig:
            if c.kind == "SwitchCase":
                case_sig = c.significant_children()
                colon_seen = False
                for part in case_sig:
                    if part.kind == "Colon":
                        colon_seen = True
                        continue
                    if not colon_seen:
                        if not (part.kind == "Ident" and part.text(self.src) == "case"):
                            self.visit_expr(part, expected_type=sel_ty)
                    else:
                        self.visit_stmt(part)
            elif c.kind == "SwitchDefault":
                for part in c.significant_children():
                    if part.kind not in ("Ident", "Colon"):
                        self.visit_stmt(part)

    def visit_expr(self, node: Node | None, expected_type: str | None = None) -> ExprInfo:
        self.taint_marks.append(self.taint_events)
        try:
            return self._visit_expr_impl(node, expected_type)
        finally:
            self.taint_marks.pop()

    def _visit_expr_impl(self, node: Node | None, expected_type: str | None = None) -> ExprInfo:
        if node is None:
            return ExprInfo(None, False)
        k = node.kind
        if k == "Literal":
            return ExprInfo(self._literal_type(node), False)
        if k == "NameExpr":
            name = node.text(self.src).strip()
            is_temp = (
                self.phase == "temporal"
                and not self.in_runtime_hook
                and name in self.temporal_vars
            )
            if name in self.uncertain_vars or name in self.tainted_vars:
                self.taint_events += 1
            if name in self.uncertain_vars:
                return ExprInfo("unknown", is_temp)
            if name in self.env:
                return ExprInfo(self.env[name], is_temp)
            if name in self.index.exported_operators:
                return self._visit_operator_value(node, name, [], expected_type)
            return ExprInfo(self.index.constant_types.get(name), is_temp)
        if k == "FunctionReference":
            name_node = node.first_child("Ident")
            name = name_node.text(self.src) if name_node is not None else ""
            if name in self.index.exported_operators and name not in self.env:
                return self._visit_operator_value(
                    node, name, self._written_generic_args(node), expected_type
                )
            return ExprInfo(None, False)
        if k == "FnExpr":
            return self._visit_lambda(node)
        if k == "ImpliedMember":
            return ExprInfo(expected_type, False)
        if k == "ParenExpr":
            for c in node.significant_children():
                if c.kind not in ("LParen", "RParen"):
                    return self.visit_expr(c, expected_type=expected_type)
            return ExprInfo(None, False)
        if k == "TypeOfExpr":
            for c in node.significant_children():
                if c.kind not in ("Ident", "LParen", "RParen"):
                    self.visit_expr(c)
            return ExprInfo("Type", False)
        if k == "UnaryExpr":
            return self._visit_unary(node, expected_type)
        if k == "BinaryExpr":
            return self._visit_binary(node, expected_type)
        if k == "CallExpr":
            return self._visit_call(node, expected_type)
        if k in ("TypedConstructor", "UndecidedConstructor"):
            return self._visit_typed_constructor(node, expected_type)
        if k == "MemberExpr":
            return self._visit_member(node)
        if k == "IndexExpr":
            return self._visit_index(node)
        if k == "TupleExpr":
            elem_types: list[str] = []
            any_temp = False
            for c in node.significant_children():
                if c.kind not in ("LParen", "RParen", "Comma"):
                    info = self.visit_expr(c)
                    elem_types.append(_argument_type(c, info))
                    any_temp = any_temp or info.is_temporal
            return ExprInfo(f"tuple<{', '.join(elem_types)}>", any_temp, tuple(elem_types))
        if k in ("SequenceExpr", "SetExpr", "KeyedExpr"):
            any_temp = False
            temporal_key = False
            has_pairs = k == "KeyedExpr"
            element_types: list[str | None] = []
            entries: list[str] = []
            key_types: list[str | None] = []
            value_types: list[str | None] = []
            expected_shape = strip_nullable(expected_type) if expected_type is not None else ""
            expected_gen = split_generic_type(expected_shape)
            expected_name = expected_gen[0] if expected_gen is not None else expected_shape
            struct_literal = k == "KeyedExpr" and expected_name in self.index.struct_types
            struct_fields: dict[str, str] = {}
            if struct_literal:
                parameters = self.index.struct_generic_params.get(expected_name, ())
                arguments = expected_gen[1] if expected_gen is not None else []
                if len(parameters) == len(arguments):
                    struct_fields = self._struct_constructor_fields(
                        expected_name,
                        dict(zip(parameters, arguments)),
                        pack_bounds=self.pack_bounds if arguments else None,
                    ) or {}
            expected_element = (
                expected_gen[1][0]
                if expected_gen is not None and expected_gen[0] in ("list", "set")
                else None
            )
            pair_types = None
            if expected_gen is not None and expected_name == "dict":
                pair_types = expected_gen[1]
            elif expected_name == "list" and expected_element is not None:
                pair_types = unwrap_generic(expected_element, "tuple")
            expected_key, expected_value = pair_types if pair_types and len(pair_types) == 2 else (None, None)
            for c in node.significant_children():
                if c.kind not in ("LBracket", "RBracket", "LBrace", "RBrace", "Comma", "Colon"):
                    if c.kind == "SequencePair":
                        has_pairs = True
                        parts = [part for part in c.significant_children() if part.kind != "Colon"]
                        if len(parts) >= 2:
                            if struct_literal:
                                field_type = struct_fields.get(parts[0].text(self.src), "unknown")
                                field_info = self.visit_expr(parts[-1], expected_type=field_type)
                                any_temp = any_temp or field_info.is_temporal
                                continue
                            key_info = self.visit_expr(parts[0], expected_type=expected_key)
                            value_info = self.visit_expr(parts[-1], expected_type=expected_value)
                            key_types.append(key_info.ty)
                            value_types.append(value_info.ty)
                            temporal_key = temporal_key or key_info.is_temporal
                            any_temp = any_temp or key_info.is_temporal or value_info.is_temporal
                        continue
                    info = self.visit_expr(c, expected_type=expected_element)
                    element_types.append(info.ty)
                    if k == "SequenceExpr":
                        entries.append(_argument_type(c, info))
                    any_temp = any_temp or info.is_temporal
            if struct_literal:
                return ExprInfo(expected_type, any_temp)

            if k == "SequenceExpr" and any_temp and expected_name not in ("list", "set", "dict"):
                line, col = self.sf.line_col(node.start)
                self.unresolved_calls.append(
                    f"{self.sf.rel_path}:{line}:{col}: unresolved temporal sequence context in `{self.body_sig}`"
                )
                return ExprInfo("unknown", any_temp)

            # EXPR-33 passes each set member or dictionary pair to the implicit
            # operator. A dictionary with ordinary keys remains structural.
            implicit_op = None
            if not has_pairs and any_temp and (k == "SetExpr" or expected_name == "set"):
                implicit_op = "make_set_"
                operands = tuple(ty or "unknown" for ty in element_types)
            elif has_pairs and temporal_key and (k == "KeyedExpr" or expected_name == "dict"):
                implicit_op = "make_dict_"
                operands = tuple(
                    f"tuple<{key}, {value}>"
                    if key not in (None, "unknown") and value not in (None, "unknown")
                    else "unknown"
                    for key, value in zip(key_types, value_types)
                )
            if implicit_op is not None:
                self.check_operator_call(
                    node=node,
                    op=implicit_op,
                    arg_types=operands,
                    named_arg_types={},
                    config_names=set(),
                    option_values={},
                    target_type=None,
                    expected_type=expected_type,
                    has_temporal_arg=True,
                )

            if expected_gen is not None and expected_gen[0] in ("list", "set") and not has_pairs:
                if any(
                    ty is None
                    or not concrete_type_may_widen_to(
                        ty,
                        expected_gen[1][0],
                        self.index.struct_bases,
                        self.non_composite_named,
                        self.index.struct_types,
                        self.index.struct_generic_params,
                        pack_bounds=self.pack_bounds,
                    )
                    for ty in element_types
                ):
                    return ExprInfo("unknown", any_temp)
            if has_pairs:
                if expected_name in ("dict", "list"):
                    return ExprInfo(expected_type, any_temp)
                if key_types and value_types:
                    key_join = join_branch_types(
                        key_types,
                        self.index.struct_bases,
                        self.non_composite_named,
                        self.index.struct_types,
                        self.index.struct_generic_params,
                        pack_bounds=self.pack_bounds,
                    )
                    value_join = join_branch_types(
                        value_types,
                        self.index.struct_bases,
                        self.non_composite_named,
                        self.index.struct_types,
                        self.index.struct_generic_params,
                        pack_bounds=self.pack_bounds,
                    )
                    if key_join is not None and value_join is not None:
                        return ExprInfo(f"dict<{key_join}, {value_join}>", any_temp)
                return ExprInfo(None, any_temp)
            if expected_type is None and element_types:
                joined = join_branch_types(
                    element_types,
                    self.index.struct_bases,
                    self.non_composite_named,
                    self.index.struct_types,
                    self.index.struct_generic_params,
                    pack_bounds=self.pack_bounds,
                )
                if joined is not None:
                    if k == "SetExpr":
                        return ExprInfo(f"set<{joined}>", any_temp)
                    return ExprInfo(f"sequence<{joined}, {len(element_types)}>", any_temp, tuple(entries))
            return ExprInfo(expected_type, any_temp)
        if k == "RangeExpr":
            for c in node.significant_children():
                if c.kind != "RangeUntil":
                    self.visit_expr(c, expected_type="i64")
            return ExprInfo("range<i64>", False)
        if k == "IfExpr":
            return self._visit_if_expr(node, expected_type)
        if k == "Block":
            info = self.visit_block(node, expected_type=expected_type)
            return ExprInfo(info.ty or expected_type, info.is_temporal)
        if k in ("ListComprehension", "PackComprehension"):
            return self._visit_comprehension(node, expected_type)
        if k == "PackKeyMembership":
            for c in node.significant_children():
                if c.kind not in ("Ident",):
                    self.visit_expr(c)
            return ExprInfo("bool", False)
        any_temp = False
        for c in node.significant_children():
            any_temp = self.visit_expr(c).is_temporal or any_temp
        return ExprInfo(None, any_temp)

    def _written_generic_args(self, node: Node) -> list[str]:
        gen_args = node.first_child("GenericArgs")
        if gen_args is None:
            return []
        return [
            self._canon_type(c.text(self.src))
            for c in gen_args.significant_children()
            if c.kind not in ("Lt", "Gt", "Comma")
        ]

    def _visit_operator_value(
        self, node: Node, op: str, gen_args: list[str], expected_type: str | None
    ) -> ExprInfo:
        """Judge an exported operator given as a function (FN-17, condition 2; GEN-5c).

        The function type's parameter types and result select the candidate, so it is judged
        as the call they make: of a value candidate for `const fn(...)`, and of a temporal
        one for `fn(...)`, wherever the operator is given (FN-17a).
        """
        fn_type = split_function_type(expected_type)
        if fn_type is None or any(t.startswith("...") for t in fn_type.param_types):
            line, col = self.sf.line_col(node.start)
            self.unresolved_calls.append(
                f"{self.sf.rel_path}:{line}:{col}: operator `{op}` given as a function of no "
                f"known type in `{self.body_sig}`"
            )
            return ExprInfo(None, False)
        target_type = gen_args[0] if gen_args else None
        if op == "convert" and target_type is None:
            target_type = fn_type.return_type
        self.check_operator_call(
            node=node,
            op=op,
            arg_types=fn_type.param_types,
            named_arg_types={},
            config_names=set(),
            option_values={},
            target_type=target_type,
            expected_type=(
                self._resolve_explicit_operator_return(op, gen_args) or fn_type.return_type
            ),
            has_temporal_arg=not fn_type.is_const,
            required_phase="const" if fn_type.is_const else "temporal",
        )
        return ExprInfo(expected_type, False)

    def _visit_lambda(self, node: Node) -> ExprInfo:
        """Visit an anonymous function's body; its parameters' types are not inferred."""
        saved_env = dict(self.env)
        try:
            params = node.first_child("ParamList")
            for param in params.children_of("LambdaParam") if params is not None else ():
                name = param.first_child("Ident")
                if name is not None:
                    self.env[name.text(self.src)] = None
            any_temp = False
            for c in node.significant_children():
                if c.kind not in ("KwFn", "ParamList", "ReturnType"):
                    any_temp = self.visit_expr(c).is_temporal or any_temp
            return ExprInfo(None, any_temp)
        finally:
            self.env = saved_env

    def _literal_type(self, node: Node) -> str | None:
        sig = node.significant_children()
        if not sig:
            return None
        tok = sig[0]
        if tok.kind == "Int":
            return "i64"
        if tok.kind == "Float":
            return "f64"
        if tok.kind == "Str":
            return "str"
        if tok.kind in ("KwTrue", "KwFalse"):
            return "bool"
        if tok.kind == "KwNull":
            return "null"
        if tok.kind == "Duration":
            return "duration"
        if tok.kind == "Tenor":
            return "tenor"
        if tok.kind == "Temporal":
            return temporal_literal_type(tok.text(self.src))
        return None

    def _visit_unary(self, node: Node, expected_type: str | None) -> ExprInfo:
        sig = node.significant_children()
        if len(sig) < 2:
            return ExprInfo(None, False)
        op_tok, operand = sig[0], sig[1]
        op_txt = op_tok.text(self.src)
        operand_expected = "bool" if op_txt == "!" else expected_type
        operand_info = self.visit_expr(operand, expected_type=operand_expected)
        op_name = UNARY_SYMBOL_TO_OPERATOR.get(op_txt)
        ret_expected = "bool" if op_txt == "!" else expected_type
        if op_name is not None:
            self.check_operator_call(
                node=node,
                op=op_name,
                arg_types=(operand_info.ty or "unknown",),
                named_arg_types={},
                config_names=set(),
                option_values={},
                target_type=None,
                expected_type=ret_expected,
                has_temporal_arg=operand_info.is_temporal,
            )
        if op_txt == "!":
            return ExprInfo("bool", operand_info.is_temporal)
        ret_ty = self._infer_operator_return(
            op_name,
            (operand_info.ty or "unknown",),
            {},
            set(),
            {},
            ret_expected,
            operand_info.is_temporal,
        )
        return ExprInfo(ret_ty or operand_info.ty, operand_info.is_temporal)

    def _is_written_null(self, node: Node) -> bool:
        if node.kind == "Literal":
            sig = node.significant_children()
            return bool(sig) and sig[0].kind == "KwNull"
        if node.kind == "ParenExpr":
            inner = [c for c in node.significant_children() if c.kind not in ("LParen", "RParen")]
            return len(inner) == 1 and self._is_written_null(inner[0])
        return False

    def _is_pack_key_expr(self, node: Node) -> bool:
        if node.kind == "NameExpr":
            return node.text(self.src).strip() in self.pack_key_vars
        return False

    def _collect_bool_chain(self, node: Node, target_sym: str) -> list[Node] | None:
        """If `node` is an unconfigured chain of 3+ `&&` or `||` operands, return the operands."""
        operands: list[Node] = []

        def gather(n: Node) -> bool:
            if n.kind == "BinaryExpr":
                sig = n.significant_children()
                if len(sig) == 3 and sig[1].text(self.src) == target_sym:
                    return gather(sig[0]) and gather(sig[2])
            operands.append(n)
            return True

        gather(node)
        return operands if len(operands) >= 3 else None

    def _visit_binary(self, node: Node, expected_type: str | None) -> ExprInfo:
        sig = node.significant_children()
        if len(sig) < 3:
            any_temp = False
            for c in sig:
                any_temp = self.visit_expr(c).is_temporal or any_temp
            return ExprInfo(None, any_temp)
        lhs = sig[0]
        op_tok = sig[1]
        cfg_node: Node | None = None
        if len(sig) >= 4 and sig[2].kind == "OperatorConfig":
            cfg_node = sig[2]
            rhs = sig[3]
        else:
            rhs = sig[2]

        op_txt = op_tok.text(self.src)

        # OPS-5: a chain of 3+ `&&` binds `all_`, and 3+ `||` binds `any_`.
        if cfg_node is None and op_txt in ("&&", "||"):
            chain = self._collect_bool_chain(node, op_txt)
            if chain is not None:
                chain_infos = [self.visit_expr(part, expected_type="bool") for part in chain]
                op_name = "all_" if op_txt == "&&" else "any_"
                has_temp = any(ci.is_temporal for ci in chain_infos)
                self.check_operator_call(
                    node=node,
                    op=op_name,
                    arg_types=tuple(ci.ty or "unknown" for ci in chain_infos),
                    named_arg_types={},
                    config_names=set(),
                    option_values={},
                    target_type=None,
                    expected_type="bool",
                    has_temporal_arg=has_temp,
                )
                return ExprInfo("bool", has_temp)

        lhs_expected = "bool" if op_txt in ("&&", "||") else None
        lhs_info = self.visit_expr(lhs, expected_type=lhs_expected)
        rhs_expected = "bool" if op_txt in ("&&", "||") else lhs_info.ty
        rhs_info = self.visit_expr(rhs, expected_type=rhs_expected)
        config_names, config_values, cfg_temp = self._visit_operator_config(cfg_node)
        has_temp = lhs_info.is_temporal or rhs_info.is_temporal or cfg_temp

        # Intrinsic null presence check (values/symbols.rs:303) — not an operator call.
        if op_txt in ("==", "!=") and not config_names and (
            self._is_written_null(lhs) or self._is_written_null(rhs)
        ):
            return ExprInfo("bool", has_temp)

        # Intrinsic compile-time pack-key comparison (values/symbols.rs:297).
        if op_txt in ("==", "!=") and not config_names and (
            self._is_pack_key_expr(lhs) or self._is_pack_key_expr(rhs)
        ):
            return ExprInfo("bool", has_temp)

        op_name = BINARY_SYMBOL_TO_OPERATOR.get(op_txt)
        ret_expected = (
            "bool"
            if op_txt in ("==", "!=", "<", "<=", ">", ">=", "&&", "||")
            else ("CmpResult" if op_txt == "<=>" else expected_type)
        )
        if op_name is not None:
            self.check_operator_call(
                node=node,
                op=op_name,
                arg_types=(lhs_info.ty or "unknown", rhs_info.ty or "unknown"),
                named_arg_types={},
                config_names=config_names,
                option_values=config_values,
                target_type=None,
                expected_type=ret_expected,
                has_temporal_arg=has_temp,
            )

        if op_txt in ("==", "!=", "<", "<=", ">", ">=", "&&", "||"):
            return ExprInfo("bool", has_temp)
        if op_txt == "<=>":
            return ExprInfo("CmpResult", has_temp)
        ret_ty = self._infer_operator_return(
            op_name,
            (lhs_info.ty or "unknown", rhs_info.ty or "unknown"),
            {},
            config_names,
            config_values,
            ret_expected,
            has_temp,
        )
        return ExprInfo(ret_ty, has_temp)

    def _visit_operator_config(
        self, cfg_node: Node | None
    ) -> tuple[set[str], dict[str, str | None], bool]:
        names: set[str] = set()
        values: dict[str, str | None] = {}
        any_temp = False
        if cfg_node is None:
            return names, values, any_temp
        for arg in cfg_node.children_of("ConfigArg"):
            asig = arg.significant_children()
            if asig and asig[0].kind == "Ident":
                aname = asig[0].text(self.src)
                names.add(aname)
                val_node = asig[2] if len(asig) >= 3 else None
                values[aname] = self._resolve_arg_const_value(val_node)
            for part in asig[2:]:
                any_temp = self.visit_expr(part).is_temporal or any_temp
        return names, values, any_temp

    def _resolve_arg_const_value(self, node: Node | None) -> str | None:
        tok = extract_const_token(node, self.src)
        if tok is None:
            return None
        if tok in self.const_values:
            return self.const_values[tok]
        if is_const_literal(tok, self.index.enum_types):
            return tok
        return None

    def _visit_arg_list(
        self,
        arg_list: Node | None,
        expected_pos: list[str | None] | None = None,
        expected_named: dict[str, str] | None = None,
    ) -> tuple[list[str], dict[str, str], dict[str, str | None], bool]:
        pos_types: list[str] = []
        named_arg_types: dict[str, str] = {}
        named_arg_values: dict[str, str | None] = {}
        any_temp = False
        if arg_list is None:
            return pos_types, named_arg_types, named_arg_values, any_temp
        pos_idx = 0
        for child in arg_list.significant_children():
            if child.kind == "Arg":
                asig = child.significant_children()
                if len(asig) >= 3 and asig[0].kind == "Ident" and asig[1].kind == "Colon":
                    nname = asig[0].text(self.src)
                    exp_ty = expected_named.get(nname) if expected_named else None
                    info = self.visit_expr(asig[2], expected_type=exp_ty)
                    named_arg_types[nname] = _argument_type(asig[2], info)
                    named_arg_values[nname] = self._resolve_arg_const_value(asig[2])
                    any_temp = any_temp or info.is_temporal
                elif asig:
                    exp_ty = (
                        expected_pos[pos_idx]
                        if expected_pos is not None and pos_idx < len(expected_pos)
                        else None
                    )
                    info = self.visit_expr(asig[0], expected_type=exp_ty)
                    pos_types.append(_argument_type(asig[0], info))
                    any_temp = any_temp or info.is_temporal
                    pos_idx += 1
            elif child.kind == "PackSpreadArg":
                asig = child.significant_children()
                expr = next((c for c in asig if c.kind != "Ellipsis"), None)
                info = self.visit_expr(expr)
                any_temp = any_temp or info.is_temporal
                t = info.ty
                if t is None:
                    pos_types.append("...unknown")
                elif t.startswith("..."):
                    pos_types.append(t)
                else:
                    pos_types.append(f"...{t}")
        return pos_types, named_arg_types, named_arg_values, any_temp

    def _expected_named_param_types(self, callee_name: str) -> dict[str, str]:
        mapping: dict[str, str] = {}
        ambiguous: set[str] = set()

        def add(name: str, ty: str, generic_params: frozenset[str] | set[str]) -> None:
            if type_identifiers(ty) & generic_params:
                return
            if name in mapping and mapping[name] != ty:
                ambiguous.add(name)
            else:
                mapping[name] = ty

        for cand in self.index.candidates.get(callee_name, []):
            for opt in cand.config_params:
                add(opt.name, opt.type_str, cand.all_generic_params)
            for opt in cand.const_generic_params:
                add(opt.name, opt.type_str, cand.all_generic_params)
        for param in self.index.operator_params.get(callee_name, ()):
            if not param.is_pack and not param.is_named_pack:
                add(param.name, param.type_str, self.index.operator_generic_params[callee_name])
        plain = self.index.plain_fns.get(callee_name)
        if plain is not None:
            for p in plain.value_params:
                add(p.name, p.type_str, plain.generic_type_params)
        if callee_name in self.index.struct_types:
            fields = self._struct_constructor_fields(callee_name, {})
            struct_generic_names = {
                param
                for params in self.index.struct_generic_params.values()
                for param in params
            }
            if fields is not None:
                for fname, fty in fields.items():
                    add(fname, fty, struct_generic_names)
        for name in ambiguous:
            mapping.pop(name, None)
        return mapping

    def _expected_positional_param_types(self, callee_name: str) -> list[str | None] | None:
        plain = self.index.plain_fns.get(callee_name)
        if plain is not None:
            return [
                None if (type_identifiers(p.type_str) & plain.generic_type_params) else p.type_str
                for p in plain.value_params
            ]
        params = self.index.operator_params.get(callee_name)
        if params is None:
            return None
        types: list[str | None] = []
        generics = self.index.operator_generic_params[callee_name]
        for param in params:
            if param.is_pack or param.is_named_pack:
                break
            types.append(None if type_identifiers(param.type_str) & generics else param.type_str)
        return types

    def _infer_plain_fn_return(self, spec: PlainFnSpec, pos_types: list[str]) -> str | None:
        if spec.return_type is None:
            return None
        if not spec.generic_type_params:
            return spec.return_type
        subst: dict[str, str] = {}
        for given, param in zip(pos_types, spec.value_params):
            if given in ("unknown", "...unknown"):
                continue
            unify_type_pattern(
                param.type_str,
                given,
                spec.generic_type_params,
                subst,
                struct_bases=self.index.struct_bases,
                non_composite_named=self.non_composite_named,
                struct_types=self.index.struct_types,
                struct_generic_params=self.index.struct_generic_params,
                pack_bounds=self.pack_bounds,
            )
        result = substitute_type(
            spec.return_type,
            subst,
            self.non_composite_named,
            self.index.struct_types,
            pack_bounds=self.pack_bounds,
        )
        if type_identifiers(result) & spec.generic_type_params:
            return None
        return result

    def _bind_candidate_result(
        self,
        cand: CandidateSpec,
        expected_type: str | None,
        subst: dict[str, str],
        *,
        lifted: bool = False,
    ) -> bool:
        """Bind only what the requested output decides, before checking the resolved return."""
        pattern = cand.return_type
        if not pattern or expected_type in (None, "unknown"):
            return True
        if not type_identifiers(pattern) & cand.generic_type_params:
            return True
        # ERR-15: a fallible candidate can connect through its payload.
        # Keep the wrapper when checking the resolved return.
        payload = unwrap_generic(pattern, "result")
        if (
            payload and len(payload) == 2 and payload[1] == "error"
            and unwrap_generic(strip_nullable(expected_type), "result") is None
        ):
            pattern = payload[0]
        # GEN-2c.1 applies to the place itself. A bare parameter stays
        # undecided, but list<T> can match the inner type of list<i64>?.
        # A complete result still decides even a nullable payload.
        if expected_type.endswith("?"):
            if pattern in cand.generic_type_params:
                return True
            if not pattern.endswith("?"):
                expected_type = strip_nullable(expected_type)
        # A connection can already have the complete requested result.
        if subst.get(pattern) == expected_type:
            return True
        # GEN-5c.3–4: connections and ordinary guarantees supply the payload.
        result = unwrap_generic(expected_type, "result")
        if (
            result and len(result) == 2 and result[1] == "error"
            and (cand.phase == "temporal" or lifted or operator_declares_result(self.index, cand.op))
            and unwrap_generic(pattern, "result") is None
        ):
            expected_type = result[0]
        return unify_type_pattern(
            pattern, expected_type, cand.all_generic_params, subst,
            struct_bases=self.index.struct_bases,
            non_composite_named=self.non_composite_named,
            struct_types=self.index.struct_types,
            struct_generic_params=self.index.struct_generic_params,
            pack_bounds=self.pack_bounds,
        )

    def _held_tuples_fit(
        self, operands: _DeltaOperands, subst: dict[str, str], *, allow_unknown_const: bool,
    ) -> bool:
        for pattern, given in operands.held_tuples:
            resolved = substitute_type(
                pattern, subst, self.non_composite_named, self.index.struct_types,
                pack_bounds=self.pack_bounds,
            )
            if not _invariant_type_may_equal(given, resolved, allow_unknown_const=allow_unknown_const):
                return False
        return True

    def _unify_candidate_params(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        *,
        option_values: dict[str, str | None] | None = None,
        allow_widening: bool = False,
        allow_trailing_pack: bool = False,
        allow_delta_widening: bool = False,
        allow_unknown_const: bool | None = None,
        expected_type: str | None = None,
        lifted: bool = False,
    ) -> dict[str, str] | None:
        """Unify positional and named value arguments against `cand.value_params`."""
        params_by_name = {p.name: p for p in cand.value_params}
        opt_names = {o.name for o in (*cand.config_params, *cand.const_generic_params)}
        all_gen_params = cand.all_generic_params
        inferred_consts = cand.inferred_const_params
        sb = self.index.struct_bases
        unk_const = allow_widening if allow_unknown_const is None else allow_unknown_const
        initial: dict[str, str] = {}
        if option_values:
            for cname in inferred_consts:
                val = option_values.get(cname)
                if val is not None:
                    initial[cname] = normalize_type_const_arg(val)
        unified_pairs: list[tuple[str, str]] = []
        shared_delta_params = set().union(*(
            _tuple_delta_params(p.type_str, all_gen_params) for p in cand.value_params
        ))

        def may_widen(pattern: str, concrete: str) -> bool:
            # GEN-5: return inference also considers TYPE-16 conversions
            # for a generic delta, without relaxing unrelated operands.
            if (pattern, concrete) in operands.strict:
                return False
            delta_params = _tuple_delta_params(pattern, all_gen_params)
            # GEN-5d: outer list conversions apply independently of which
            # parameters a delta mentions. Elements remain invariant.
            if (
                shared_delta_params
                and unwrap_generic(strip_nullable(pattern), "list")
                and unwrap_generic(strip_nullable(concrete), "list")
            ):
                return allow_widening or allow_delta_widening
            if (
                (operands.sources or delta_params)
                and (strip_nullable(concrete) == "i64" or concrete.startswith(("list<", "tuple<")))
                and not type_identifiers(pattern) & (all_gen_params - subst.keys())
            ):
                resolved = substitute_type(
                    pattern, subst, self.non_composite_named, self.index.struct_types,
                    pack_bounds=self.pack_bounds,
                )
                if _decided_type_mismatch(
                    concrete, resolved, allow_unknown_const=unk_const
                ):
                    return False
                if isinstance(concrete, _LiteralType) and (
                    strip_nullable(resolved) == "f64" or resolved.startswith("tuple<")
                ):
                    return allow_widening or allow_delta_widening
            if allow_widening or not allow_delta_widening:
                return allow_widening
            if delta_params:
                return True
            if pattern in fixed and fixed[pattern] == f"{concrete}?":
                return True  # TYPE-14: T was decided as nullable by the result.
            # A bare T shared with a delta can supply the struct ancestor
            # or be checked against that ancestor on replay (GEN-2b.6).
            bound = subst.get(pattern)
            if bound is None or pattern not in shared_delta_params:
                return False
            return any(
                inherits(
                    child, parent, sb, self.non_composite_named,
                    self.index.struct_types, self.index.struct_generic_params, self.pack_bounds,
                )
                for child, parent in ((concrete, bound), (bound, concrete))
                for inherits in (_inherits_struct, _atomic_struct_inherits)
            )

        def unify(pattern: str, concrete: str) -> bool:
            nonlocal subst_widened
            before = dict(subst)
            const_count = len(deferred)
            call_widened: set[str] = set()
            if unify_type_pattern(
                pattern,
                concrete,
                all_gen_params,
                subst,
                allow_widening=may_widen(pattern, concrete),
                allow_unknown_const=unk_const,
                struct_bases=sb,
                deferred_const_checks=deferred,
                non_composite_named=self.non_composite_named,
                struct_types=self.index.struct_types,
                struct_generic_params=self.index.struct_generic_params,
                pack_bounds=self.pack_bounds,
                widened=call_widened,
            ):
                if call_widened or any(subst.get(k) != v for k, v in before.items()):
                    subst_widened = True
                return True
            subst.clear()
            subst.update(before)
            del deferred[const_count:]
            if type_identifiers(pattern) & all_gen_params:
                deferred_types.append((pattern, concrete))
                return True
            return False

        def resolve_deferred() -> bool:
            nonlocal subst_widened
            pending = deferred_types
            while pending:
                remaining: list[tuple[str, str]] = []
                progressed = False
                for d_pat, d_con in pending:
                    resolved = substitute_type(
                        d_pat,
                        subst,
                        non_composite_named=self.non_composite_named,
                        struct_types=self.index.struct_types,
                        pack_bounds=self.pack_bounds,
                    )
                    if type_identifiers(d_con) & self.generic_params:
                        may_match = _requires_types_equal(
                            d_con,
                            resolved,
                            symbolic_type_params=self.generic_params,
                            caller_type_neqs=self.caller_type_neqs,
                            caller_type_in=self.caller_type_in,
                            non_composite_named=self.non_composite_named,
                            struct_types=self.index.struct_types,
                            pack_bounds=self.pack_bounds,
                        )
                        if may_match is False:
                            remaining.append((d_pat, d_con))
                        else:
                            progressed = True
                        continue
                    before = dict(subst)
                    const_count = len(deferred)
                    call_widened: set[str] = set()
                    if unify_type_pattern(
                        resolved,
                        d_con,
                        all_gen_params,
                        subst,
                        allow_widening=may_widen(d_pat, d_con),
                        allow_unknown_const=unk_const,
                        struct_bases=sb,
                        deferred_const_checks=deferred,
                        non_composite_named=self.non_composite_named,
                        struct_types=self.index.struct_types,
                        struct_generic_params=self.index.struct_generic_params,
                        pack_bounds=self.pack_bounds,
                        widened=call_widened,
                    ):
                        if call_widened or any(subst.get(k) != v for k, v in before.items()):
                            subst_widened = True
                        progressed = True
                    else:
                        subst.clear()
                        subst.update(before)
                        del deferred[const_count:]
                        remaining.append((d_pat, d_con))
                if not remaining:
                    break
                if not progressed:
                    return False
                pending = remaining
            for d_pat, d_con in deferred:
                if not _unify_const_type_arg(
                    d_pat,
                    d_con,
                    all_gen_params,
                    subst,
                    allow_unknown_const=unk_const,
                    deferred=None,
                ):
                    return False
            if subst_widened:
                unbound_gen_params = all_gen_params - set(subst.keys())
                for u_pat, u_con in operands.ordered:
                    resolved = substitute_type(
                        u_pat,
                        subst,
                        non_composite_named=self.non_composite_named,
                        struct_types=self.index.struct_types,
                        pack_bounds=self.pack_bounds,
                    )
                    recheck_subst: dict[str, str] = {}
                    if unify_type_pattern(
                        resolved,
                        u_con,
                        unbound_gen_params,
                        recheck_subst,
                        allow_widening=may_widen(u_pat, u_con),
                        allow_unknown_const=unk_const,
                        struct_bases=sb,
                        deferred_const_checks=None,
                        non_composite_named=self.non_composite_named,
                        struct_types=self.index.struct_types,
                        struct_generic_params=self.index.struct_generic_params,
                        pack_bounds=self.pack_bounds,
                        widened=set(),
                    ):
                        continue
                    if type_identifiers(u_con) & self.generic_params:
                        may_match = _requires_types_equal(
                            u_con,
                            resolved,
                            symbolic_type_params=self.generic_params,
                            caller_type_neqs=self.caller_type_neqs,
                            caller_type_in=self.caller_type_in,
                            non_composite_named=self.non_composite_named,
                            struct_types=self.index.struct_types,
                            pack_bounds=self.pack_bounds,
                        )
                        if may_match is not False:
                            continue
                    return False
            return True

        # GEN-2b.1: bind named and positional operands in declaration order.
        if named_arg_types.keys() - opt_names - params_by_name.keys():
            return None
        positional_params = [p for p in cand.value_params if p.name not in named_arg_types]
        pack_param = None
        fixed_params = positional_params
        if any(p.is_pack for p in positional_params):
            if not allow_trailing_pack:
                return None
            pack_indices = [i for i, p in enumerate(positional_params) if p.is_pack]
            if len(pack_indices) != 1 or pack_indices[0] != len(positional_params) - 1:
                return None
            pack_param = positional_params[-1]
            if pack_param.is_named_pack or pack_param.pack_element_type is None:
                return None
            fixed_params = positional_params[:-1]
        elif len(arg_types) > len(fixed_params):
            return None
        if len(arg_types) < sum(1 for p in fixed_params if not p.has_default):
            return None
        supplied = {p.name: ty for p, ty in zip(fixed_params, arg_types)}
        supplied.update((name, ty) for name, ty in named_arg_types.items() if name not in opt_names)
        for param in cand.value_params:
            if param.name not in supplied:
                continue
            given = supplied[param.name]
            if given in ("unknown", "...unknown"):
                if allow_widening:
                    continue
                return None
            unified_pairs.append((param.type_str, given))
        if pack_param is not None:
            elem_ty = pack_param.pack_element_type
            card = _pack_cardinality(elem_ty)
            pack_args = arg_types[len(fixed_params) :]
            has_spread = any(given.startswith("...") for given in pack_args)
            if card is not None and not has_spread:
                elem_ty, minimum, maximum = card
                if len(pack_args) < minimum or (
                    maximum is not None and len(pack_args) > maximum
                ):
                    return None
            for given in pack_args:
                if given in ("unknown", "...unknown"):
                    if allow_widening:
                        continue
                    return None
                if given.startswith("..."):
                    continue
                g_elem = given
                given_card = _pack_cardinality(g_elem)
                if given_card is not None:
                    g_elem = given_card[0]
                unified_pairs.append((elem_ty, g_elem))

        # GEN-2b.1/7: the expected result decides a delta's source before
        # operands, and a later operand cannot widen that decision.
        operands = _defer_normalized_deltas(
            unified_pairs, cand.generic_type_params,
            allow_nullable=allow_widening or allow_delta_widening,
        )
        choices = []
        if (
            cand.return_type in operands.sources and (cand.phase == "temporal" or lifted)
            and expected_type and unwrap_generic(expected_type, "result")
        ):
            # Try an exact result connection before its success payload.
            # TYPE-16a makes the whole result a possible delta source.
            choices.append({cand.return_type: expected_type})
        result_bindings: dict[str, str] = {}
        if cand.return_type and operands.sources & type_identifiers(cand.return_type):
            if not self._bind_candidate_result(cand, expected_type, result_bindings, lifted=lifted):
                result_bindings.clear()
        choices.append({k: v for k, v in result_bindings.items() if k in operands.sources})
        for fixed in choices:
            subst = {**initial, **fixed}
            deferred: list[tuple[str, str]] = []
            deferred_types: list[tuple[str, str]] = []
            subst_widened = False
            if not all(unify(pattern, given) for pattern, given in operands.ordered):
                continue
            if not resolve_deferred() or any(subst.get(k) != v for k, v in fixed.items()):
                continue
            if self._held_tuples_fit(operands, subst, allow_unknown_const=unk_const):
                return subst
        return None

    def _passed_param_idents(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
    ) -> set[str]:
        """Identifiers appearing in value-parameter types that received an argument at the call."""
        idents: set[str] = set()
        params_by_name = {p.name: p for p in cand.value_params}
        for nname in named_arg_types:
            p = params_by_name.get(nname)
            if p is not None:
                idents |= type_identifiers(p.type_str)
        positional_params = [p for p in cand.value_params if p.name not in named_arg_types]
        if any(p.is_pack for p in positional_params):
            for p in positional_params:
                idents |= type_identifiers(p.type_str)
        else:
            for p in positional_params[: len(arg_types)]:
                idents |= type_identifiers(p.type_str)
        return idents

    def _candidate_option_guard(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        config_names: set[str],
        option_values: dict[str, str | None],
        inferred_subst: dict[str, str] | None = None,
    ) -> bool | None:
        """Evaluate option admissibility and `requires` guard: True, False, or None (unknown).

        GEN-2 precedence for const generic parameters:
          1. Explicitly supplied option / config value.
          2. Value inferred from operand unification (`inferred_subst`), BEFORE any default.
          3. Unknown (`None`) if the parameter appears in a passed operand whose type did not
             determine it (e.g., `unknown` operand or ununified pack).
          4. Declared default value (`opt.default_value`).
        Generic type parameters are likewise carried from `inferred_subst` into `eval_requires`.
        """
        allowed_opts = (
            {o.name for o in cand.config_params}
            | {o.name for o in cand.const_generic_params}
            | {p.name for p in cand.value_params}
        )
        named_args = set(named_arg_types.keys())
        if not config_names.issubset(allowed_opts) or not named_args.issubset(allowed_opts):
            return False

        bound_const_values: dict[str, str | None] = {}
        supplied_opts = config_names | named_args
        inferred_consts = cand.inferred_const_params
        passed_idents = (
            self._passed_param_idents(cand, arg_types, named_arg_types)
            if inferred_consts
            else set()
        )
        for opt in cand.config_params:
            if opt.name in supplied_opts:
                bound_const_values[opt.name] = option_values.get(opt.name)
            elif opt.has_default:
                bound_const_values[opt.name] = opt.default_value
            else:
                return False
        for opt in cand.const_generic_params:
            if opt.name in supplied_opts:
                bound_const_values[opt.name] = option_values.get(opt.name)
            elif inferred_subst is not None and opt.name in inferred_subst:
                bound_const_values[opt.name] = inferred_subst[opt.name]
            elif opt.name in inferred_consts and (
                inferred_subst is None or opt.name in passed_idents
            ):
                bound_const_values[opt.name] = None
            elif opt.has_default:
                bound_const_values[opt.name] = opt.default_value
            else:
                return False

        bound_type_values: dict[str, str | None] = {}
        for tp in cand.generic_type_params:
            if inferred_subst is not None and tp in inferred_subst:
                bound_type_values[tp] = inferred_subst[tp]
            else:
                bound_type_values[tp] = None

        if cand.requires_expr is None:
            return True
        return eval_requires(
            cand.requires_expr,
            bound_const_values,
            self.index.enum_types,
            type_bindings=bound_type_values,
            symbolic_type_params=self.generic_params,
            caller_type_eqs=self.caller_type_eqs,
            caller_type_neqs=self.caller_type_neqs,
            caller_type_in=self.caller_type_in,
            caller_const_eqs=self.caller_const_eqs,
            non_composite_named=self.non_composite_named,
            struct_types=self.index.struct_types,
            pack_bounds=self.pack_bounds,
        )

    def _concrete_candidate_may_match(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        config_names: set[str],
        option_values: dict[str, str | None],
        expected_type: str | None,
        *,
        allow_widening: bool,
        lifted: bool = False,
        allow_delta_widening: bool = False,
    ) -> bool:
        """Fail-closed applicability check for a concrete candidate.

        Checks option/requires guard (excluding only `False`), result compatibility, and operand
        compatibility (exact + unknown const-arg equality when `allow_widening=False`, or also
        GEN-5 widening when `allow_widening=True`).
        """
        guard = self._candidate_option_guard(
            cand, arg_types, named_arg_types, config_names, option_values, inferred_subst={}
        )
        if guard is False:
            return False
        op_decl_res = operator_declares_result(self.index, cand.op)
        if not return_type_matches(
            cand.return_type, expected_type, op_declares_result=op_decl_res,
            connection=cand.phase == "temporal" or lifted,
        ):
            return False

        def param_ok(given: str, exp: str) -> bool:
            g = _argument_after_substitution(given, self._resolve_caller_type(given))
            if self.generic_params and (type_identifiers(g) & self.generic_params):
                if (
                    _requires_types_equal(
                        g,
                        exp,
                        symbolic_type_params=self.generic_params,
                        caller_type_neqs=self.caller_type_neqs,
                        caller_type_in=self.caller_type_in,
                        non_composite_named=self.non_composite_named,
                        struct_types=self.index.struct_types,
                        pack_bounds=self.pack_bounds,
                    )
                    is False
                ):
                    return False
                return True
            if allow_widening or (
                allow_delta_widening and unwrap_generic(strip_nullable(exp), "delta")
                and unwrap_generic(strip_nullable(g), "tuple")
            ):
                return concrete_type_may_widen_to(
                    g,
                    exp,
                    self.index.struct_bases,
                    self.non_composite_named,
                    self.index.struct_types,
                    self.index.struct_generic_params,
                    pack_bounds=self.pack_bounds,
                )
            return exact_param_may_match(g, exp)

        params_by_name = {p.name: p.type_str for p in cand.value_params}
        opt_names = {o.name for o in (*cand.config_params, *cand.const_generic_params)}
        for nname, nty in named_arg_types.items():
            if nname in opt_names:
                continue
            if nname not in params_by_name:
                return False
            if not param_ok(nty, params_by_name[nname]):
                return False

        positional_params = [p for p in cand.value_params if p.name not in named_arg_types]
        if any(p.is_pack for p in positional_params):
            pack_indices = [i for i, p in enumerate(positional_params) if p.is_pack]
            if len(pack_indices) != 1 or pack_indices[0] != len(positional_params) - 1:
                return True
            pack_param = positional_params[-1]
            if pack_param.is_named_pack or pack_param.pack_element_type is None:
                return True
            fixed_params = positional_params[:-1]
            req_fixed = sum(1 for p in fixed_params if not p.has_default)
            if len(arg_types) < req_fixed:
                return False
            for given, param in zip(arg_types[: len(fixed_params)], fixed_params):
                if not param_ok(given, param.type_str):
                    return False
            elem_ty = pack_param.pack_element_type
            card = _pack_cardinality(elem_ty)
            pack_args = arg_types[len(fixed_params) :]
            has_spread = any(given.startswith("...") for given in pack_args)
            if card is not None and not has_spread:
                elem_ty, minimum, maximum = card
                if len(pack_args) < minimum or (
                    maximum is not None and len(pack_args) > maximum
                ):
                    return False
            for given in pack_args:
                if given.startswith("..."):
                    continue
                g_elem = given
                if not param_ok(g_elem, elem_ty):
                    return False
            return True

        req_count = sum(1 for p in positional_params if not p.has_default)
        if len(arg_types) < req_count or len(arg_types) > len(positional_params):
            return False
        for given, param in zip(arg_types, positional_params):
            if not param_ok(given, param.type_str):
                return False
        return True

    def _candidate_bound_types(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        option_values: dict[str, str | None] | None,
        *,
        expected_result: str | None = None,
        lifted: bool = False,
    ) -> dict[str, tuple[str, str]] | None:
        subst: dict[str, str] = {}
        if not cand.is_concrete:
            inferred = self._unify_candidate_params(
                cand,
                arg_types,
                named_arg_types,
                option_values=option_values,
                expected_type=expected_result,
                lifted=lifted,
                allow_widening=True,
                allow_trailing_pack=True,
                allow_unknown_const=True,
            )
            if inferred is None:
                return None
            subst = inferred
        positional_params = [p for p in cand.value_params if p.name not in named_arg_types]
        bound = []
        for idx, given in enumerate(arg_types):
            if idx < len(positional_params):
                param = positional_params[idx]
            elif positional_params and positional_params[-1].is_pack:
                param = positional_params[-1]
            else:
                continue
            bound.append((str(idx), given, param))
        params_by_name = {p.name: p for p in cand.value_params}
        bound.extend(
            (name, given, params_by_name[name])
            for name, given in named_arg_types.items()
            if name in params_by_name
        )
        def expected_type(param: ParamSpec) -> str:
            raw = param.pack_element_type if param.is_pack and param.pack_element_type else param.type_str
            card = _pack_cardinality(raw)
            return substitute_type(
                card[0] if card is not None else raw,
                subst,
                self.non_composite_named,
                self.index.struct_types,
                pack_bounds=self.pack_bounds,
            )

        def given_type(given: str) -> str:
            raw = given[3:] if given.startswith("...") else given
            card = _pack_cardinality(raw)
            return card[0] if card is not None else raw

        return {
            site: (
                given_type(given),
                expected_type(param),
            )
            for site, given, param in bound
        }

    def _candidate_operands_certain(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        option_values: dict[str, str | None] | None,
        *,
        expected_result: str | None = None,
        lifted: bool = False,
    ) -> bool:
        positional_params = [p for p in cand.value_params if p.name not in named_arg_types]
        if any(given.startswith("...") for given in arg_types) and any(
            p.is_pack for p in positional_params
        ):
            return False
        if positional_params and positional_params[-1].is_pack:
            pack = positional_params[-1]
            card = _pack_cardinality(pack.pack_element_type or "")
            if card is not None:
                _, minimum, maximum = card
                pack_args = arg_types[len(positional_params) - 1 :]
                has_spread = any(given.startswith("...") for given in pack_args)
                if has_spread and not all(
                    _spread_count_proves(given, minimum, maximum)
                    for given in pack_args
                    if given.startswith("...")
                ):
                    return False
                if not has_spread and (
                    len(pack_args) < minimum
                    or (maximum is not None and len(pack_args) > maximum)
                ):
                    return False
        bound = self._candidate_bound_types(
            cand, arg_types, named_arg_types, option_values,
            expected_result=expected_result, lifted=lifted,
        )
        if bound is None:
            return False
        caller_subst = {**self.caller_const_eqs, **self.caller_type_eqs}
        symbolic_params = self.generic_params | self.const_generic_names
        for argument, expected in bound.values():
            given = substitute_type(
                argument,
                caller_subst,
                self.non_composite_named,
                self.index.struct_types,
                pack_bounds=self.pack_bounds,
            )
            given = _argument_after_substitution(argument, given)
            expected = substitute_type(
                expected,
                caller_subst,
                self.non_composite_named,
                self.index.struct_types,
                pack_bounds=self.pack_bounds,
            )
            if expected == "any":
                continue
            if type_identifiers(f"{given} {expected}") & {"unknown"}:
                return False
            symbolic = type_identifiers(f"{given} {expected}") & symbolic_params
            if symbolic:
                if _requires_types_equal(
                    given,
                    expected,
                    symbolic_type_params=symbolic_params,
                    caller_type_neqs=self.caller_type_neqs,
                    caller_type_in=self.caller_type_in,
                    non_composite_named=self.non_composite_named,
                    struct_types=self.index.struct_types,
                    pack_bounds=self.pack_bounds,
                ) is not True:
                    return False
                continue
            if concrete_type_may_widen_to(
                given,
                expected,
                self.index.struct_bases,
                self.non_composite_named,
                self.index.struct_types,
                self.index.struct_generic_params,
                allow_unknown_const=False,
                pack_bounds=self.pack_bounds,
            ):
                continue
            return False
        return True

    def _candidate_needs_float_widening(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        option_values: dict[str, str | None] | None,
    ) -> bool | None:
        bound = self._candidate_bound_types(cand, arg_types, named_arg_types, option_values)
        if bound is None:
            return None
        return any(
            _type_needs_float_widening(given, expected)
            for given, expected in bound.values()
        )

    def _candidate_collection_sites(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        option_values: dict[str, str | None] | None = None,
    ) -> dict[str, str]:
        bound = self._candidate_bound_types(cand, arg_types, named_arg_types, option_values)
        if bound is None:
            return {}
        sites: dict[str, str] = {}
        for site, (given, expected) in bound.items():
            if _sequence_literal_parts(given) is None:
                continue
            gen = split_generic_type(strip_nullable(expected))
            if gen is not None and gen[0] in ("list", "set"):
                sites[site] = gen[0]
        return sites

    def _candidate_sequence_exact_sites(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        option_values: dict[str, str | None] | None = None,
    ) -> dict[str, bool]:
        bound = self._candidate_bound_types(cand, arg_types, named_arg_types, option_values)
        if bound is None:
            return {}
        return {
            site: self._sequence_param_may_be_exact(given, expected)
            for site, (given, expected) in bound.items()
            if _sequence_literal_parts(given) is not None
        }

    def _candidate_scalar_exact_sites(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        option_values: dict[str, str | None] | None,
    ) -> dict[str, tuple[bool, str]]:
        bound = self._candidate_bound_types(cand, arg_types, named_arg_types, option_values)
        if bound is None:
            return {}
        return {
            site: (exact_param_match(given, expected), expected)
            for site, (given, expected) in bound.items()
            if _sequence_literal_parts(given) is None
        }

    def _canonical_param_shape(
        self, cand: CandidateSpec
    ) -> tuple[tuple[str, bool, bool], ...]:
        """Alpha-normalized parameter type/pack/default shape for comparing candidate parameter lists."""
        rename: dict[str, str] = {}
        counter = 0
        all_gen_params = cand.all_generic_params

        def canon_ty(ty: str) -> str:
            nonlocal counter

            def repl(m: re.Match[str]) -> str:
                nonlocal counter
                tok = m.group(1)
                if tok in all_gen_params:
                    if tok not in rename:
                        rename[tok] = f"${counter}"
                        counter += 1
                    return rename[tok]
                return tok

            return re.sub(r"\b([A-Za-z_][A-Za-z0-9_]*)\b", repl, ty)

        return tuple(
            (canon_ty(p.type_str), p.is_pack, p.has_default) for p in cand.value_params
        )

    def _candidate_declared_slot_types(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        option_values: dict[str, str | None] | None,
    ) -> tuple[str, ...] | None:
        op_params = self.index.operator_params.get(cand.op, ())
        if len(cand.value_params) < len(op_params):
            return None
        bound = self._candidate_bound_types(cand, arg_types, named_arg_types, option_values)
        if bound is None:
            return None
        subst: dict[str, str] = {}
        if not cand.is_concrete:
            inferred = self._unify_candidate_params(
                cand,
                arg_types,
                named_arg_types,
                option_values=option_values,
                allow_widening=True,
                allow_trailing_pack=True,
                allow_unknown_const=True,
            )
            if inferred is None:
                return None
            subst = inferred
        positional_params = [p for p in cand.value_params if p.name not in named_arg_types]
        slots: list[str] = []
        for idx, op_param in enumerate(op_params):
            param = next(
                (p for p in cand.value_params if p.name == op_param.name),
                cand.value_params[idx],
            )
            if op_param.is_pack:
                if op_param.name in named_arg_types:
                    sites = [op_param.name]
                else:
                    start = positional_params.index(param)
                    sites = [str(site) for site in range(start, len(arg_types))]
                if sites and all(site in bound for site in sites):
                    slots.extend(bound[site][1] for site in sites)
                else:
                    raw = param.pack_element_type or param.type_str
                    card = _pack_cardinality(raw)
                    slots.append(
                        substitute_type(
                            card[0] if card is not None else raw,
                            subst,
                            self.non_composite_named,
                            self.index.struct_types,
                            pack_bounds=self.pack_bounds,
                        )
                    )
                continue
            site = op_param.name if op_param.name in named_arg_types else str(positional_params.index(param))
            if site not in bound:
                if not param.has_default:
                    return None
                slots.append(
                    substitute_type(
                        param.type_str,
                        subst,
                        self.non_composite_named,
                        self.index.struct_types,
                        pack_bounds=self.pack_bounds,
                    )
                )
                continue
            slots.append(bound[site][1])
        if any(type_identifiers(ty) & cand.all_generic_params for ty in slots):
            return None
        return tuple(slots)

    def _candidate_specializes(self, cand: CandidateSpec, other: CandidateSpec) -> bool:
        op_params = [
            p for p in self.index.operator_params.get(cand.op, ()) if not p.is_named_pack
        ]
        pairs: list[tuple[ParamSpec, ParamSpec]] = []
        if op_params:
            if len(cand.value_params) < len(op_params) or len(other.value_params) < len(op_params):
                return False
            for idx, op_param in enumerate(op_params):
                cand_param = next(
                    (p for p in cand.value_params if p.name == op_param.name),
                    cand.value_params[idx],
                )
                other_param = next(
                    (p for p in other.value_params if p.name == op_param.name),
                    other.value_params[idx],
                )
                pairs.append((cand_param, other_param))
        else:
            pairs = list(zip(cand.value_params, other.value_params))
        if not pairs:
            return False

        def declared_type(param: ParamSpec) -> str:
            raw = param.pack_element_type if param.is_pack and param.pack_element_type else param.type_str
            card = _pack_cardinality(raw)
            return strip_nullable(card[0] if card is not None else raw)

        subst: dict[str, str] = {}
        return all(
            unify_type_pattern(
                declared_type(other_param),
                declared_type(cand_param),
                other.all_generic_params,
                subst,
                allow_widening=False,
                struct_bases=self.index.struct_bases,
                non_composite_named=self.non_composite_named,
                struct_types=self.index.struct_types,
                struct_generic_params=self.index.struct_generic_params,
            )
            for cand_param, other_param in pairs
        )

    def _temporal_candidate_may_match(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        config_names: set[str],
        option_values: dict[str, str | None],
        expected_type: str | None,
    ) -> bool:
        """Fail-closed check: True unless temporal candidate `cand` is provably excluded."""
        if cand.is_concrete:
            return self._concrete_candidate_may_match(
                cand,
                arg_types,
                named_arg_types,
                config_names,
                option_values,
                expected_type,
                allow_widening=True,
            )

        # Bind inferred parameters before option defaults and guard evaluation.
        if any(p.is_pack for p in cand.value_params if p.name not in named_arg_types):
            guard = self._candidate_option_guard(
                cand, arg_types, named_arg_types, config_names, option_values, inferred_subst=None
            )
            return guard is not False
        subst = self._unify_candidate_params(
            cand,
            arg_types,
            named_arg_types,
            option_values=option_values,
            expected_type=expected_type,
            allow_widening=True,
        )
        if subst is None:
            return False
        guard = self._candidate_option_guard(
            cand, arg_types, named_arg_types, config_names, option_values, inferred_subst=subst
        )
        if guard is False:
            return False
        op_decl_res = operator_declares_result(self.index, cand.op)
        if cand.return_type is not None:
            ret = substitute_type(
                cand.return_type,
                subst,
                self.non_composite_named,
                self.index.struct_types,
                pack_bounds=self.pack_bounds,
            )
            if not (type_identifiers(ret) & cand.all_generic_params):
                if not return_type_matches(
                    ret, expected_type, op_declares_result=op_decl_res, connection=True
                ):
                    return False
        return True

    def _sequence_param_may_be_exact(self, given: str, expected: str) -> bool:
        sequence = _sequence_literal_parts(given)
        if sequence is None:
            return exact_param_match(given, expected)
        if expected == "any":
            return True
        if expected.endswith("?"):
            return self._sequence_param_may_be_exact(given, expected[:-1])
        expected_gen = split_generic_type(expected)
        if expected_gen is None or expected_gen[0] != "list":
            return False
        if len(expected_gen[1]) == 2 and not const_type_args_may_equal(
            str(sequence[1]), expected_gen[1][1]
        ):
            return False
        if sequence[0] == "i64" and expected_gen[1][0] == "f64":
            return False
        return concrete_type_may_widen_to(
            sequence[0],
            expected_gen[1][0],
            self.index.struct_bases,
            self.non_composite_named,
            self.index.struct_types,
            self.index.struct_generic_params,
            pack_bounds=self.pack_bounds,
        )

    def _candidate_sequence_sized_sites(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        option_values: dict[str, str | None] | None = None,
    ) -> dict[str, bool]:
        bound = self._candidate_bound_types(cand, arg_types, named_arg_types, option_values)
        if bound is None:
            return {}
        sites: dict[str, bool] = {}
        for site, (given, expected) in bound.items():
            sequence = _sequence_literal_parts(given)
            if sequence is None:
                continue
            gen = split_generic_type(strip_nullable(expected))
            if gen is not None and gen[0] == "list":
                sites[site] = len(gen[1]) == 2 and const_type_args_may_equal(
                    str(sequence[1]), gen[1][1]
                )
        return sites

    def _candidate_has_sized_list(
        self,
        cand: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        option_values: dict[str, str | None] | None,
    ) -> bool:
        return any(
            self._candidate_sequence_sized_sites(
                cand, arg_types, named_arg_types, option_values
            ).values()
        )

    def _temporal_prefers_widened(
        self,
        t: CandidateSpec,
        v: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        option_values: dict[str, str | None] | None,
    ) -> bool:
        if t.phase != "temporal" or v.phase != "const":
            return False
        if self._candidate_has_sized_list(t, arg_types, named_arg_types, option_values):
            return False
        if self._candidate_has_sized_list(v, arg_types, named_arg_types, option_values):
            return False
        t_bound = self._candidate_bound_types(t, arg_types, named_arg_types, option_values)
        v_bound = self._candidate_bound_types(v, arg_types, named_arg_types, option_values)
        if t_bound is None or v_bound is None:
            return False
        return any(
            given == "i64"
            and strip_nullable(t_bound[site][1]) == "f64"
            and strip_nullable(v_bound[site][1]) == "i64"
            for site, (given, _) in t_bound.items()
            if site in v_bound
        )

    def _value_candidate_outranks_temporal(
        self,
        v: CandidateSpec,
        t: CandidateSpec,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        option_values: dict[str, str | None] | None = None,
        preferred_phase: str = "const",
    ) -> bool:
        """True if `v` strictly outranks `t` within the applicable candidate pass."""
        if any(_sequence_literal_parts(ty) is not None for ty in (*arg_types, *named_arg_types.values())):
            v_sites = self._candidate_collection_sites(v, arg_types, named_arg_types, option_values)
            t_sites = self._candidate_collection_sites(t, arg_types, named_arg_types, option_values)
            advantages: set[bool] = set()
            for site, v_head in v_sites.items():
                t_head = t_sites.get(site)
                if v_head == "list" and t_head == "set":
                    advantages.add(True)
                elif v_head == "set" and t_head == "list":
                    advantages.add(False)
            if advantages == {True}:
                return True
            if advantages:
                return False
        v_widening = self._candidate_needs_float_widening(
            v, arg_types, named_arg_types, option_values
        )
        t_widening = self._candidate_needs_float_widening(
            t, arg_types, named_arg_types, option_values
        )
        if v_widening is None or t_widening is None:
            return False
        v_pass1 = not v_widening
        t_pass1 = not t_widening
        if v_pass1 != t_pass1:
            return v_pass1
        if any(
            _sequence_literal_parts(ty) is not None
            for ty in (*arg_types, *named_arg_types.values())
        ):
            v_exact_sites = self._candidate_sequence_exact_sites(
                v, arg_types, named_arg_types, option_values
            )
            t_exact_sites = self._candidate_sequence_exact_sites(
                t, arg_types, named_arg_types, option_values
            )
            exact_advantages: set[bool] = set()
            for site, v_exact in v_exact_sites.items():
                t_exact = t_exact_sites.get(site)
                if t_exact is not None and v_exact != t_exact:
                    exact_advantages.add(v_exact)
            if exact_advantages == {True}:
                return True
            if exact_advantages:
                return False
        v_scalar_sites = self._candidate_scalar_exact_sites(
            v, arg_types, named_arg_types, option_values
        )
        t_scalar_sites = self._candidate_scalar_exact_sites(
            t, arg_types, named_arg_types, option_values
        )
        scalar_advantages: set[bool] = set()
        for site, (v_exact, v_expected) in v_scalar_sites.items():
            t_exact_and_type = t_scalar_sites.get(site)
            if t_exact_and_type is None:
                continue
            t_exact, t_expected = t_exact_and_type
            given = arg_types[int(site)] if site.isdigit() else named_arg_types[site]
            if given == "i64" and {v_expected, t_expected} == {"i64", "f64"}:
                continue
            if v_exact != t_exact:
                scalar_advantages.add(v_exact)
        if scalar_advantages == {True}:
            return True
        if scalar_advantages:
            return False
        v_shape = self._canonical_param_shape(v)
        t_shape = self._canonical_param_shape(t)
        if not any(p.is_named_pack for p in (*t.value_params, *v.value_params)):
            v_sized_sites = self._candidate_sequence_sized_sites(
                v, arg_types, named_arg_types, option_values
            )
            t_sized_sites = self._candidate_sequence_sized_sites(
                t, arg_types, named_arg_types, option_values
            )
            sized_advantages: set[bool] = set()
            for site, v_sized in v_sized_sites.items():
                t_sized = t_sized_sites.get(site)
                if t_sized is not None and v_sized != t_sized:
                    sized_advantages.add(v_sized)
            if sized_advantages == {True}:
                return True
            if sized_advantages:
                return False
        if not (v.is_concrete and t.is_concrete):
            v_specializes = self._candidate_specializes(v, t)
            t_specializes = self._candidate_specializes(t, v)
            if v_specializes != t_specializes:
                return v_specializes
        if self._temporal_prefers_widened(t, v, arg_types, named_arg_types, option_values):
            return False
        preferred = v.phase == preferred_phase and t.phase != v.phase
        v_key = [(ty, is_pk) for ty, is_pk, _ in v_shape]
        t_key = [(ty, is_pk) for ty, is_pk, _ in t_shape]
        op_params = self.index.operator_params.get(v.op, ())
        op_arity = len(op_params)
        v_declared = self._candidate_declared_slot_types(
            v, arg_types, named_arg_types, option_values
        )
        t_declared = self._candidate_declared_slot_types(
            t, arg_types, named_arg_types, option_values
        )
        if (
            v_declared is not None
            and t_declared is None
            and len(t.value_params) < op_arity
        ):
            return True
        declared_slots_match = (
            v_declared is not None
            and t_declared is not None
            and v_declared == t_declared
        )
        if declared_slots_match and len(v_key) == len(t_key):
            return preferred and (v.is_concrete or not t.is_concrete)
        if not op_params and t_key == v_key:
            return preferred and (v.is_concrete or not t.is_concrete)
        if (
            len(t_key) < len(v_key)
            and declared_slots_match
            and all(
                (not p.is_pack) and (p.has_default or p.name in named_arg_types)
                for p in v.value_params[op_arity:]
            )
        ):
            return preferred and (v.is_concrete or not t.is_concrete)
        if (
            len(v.value_params) >= op_arity
            and len(v_key) < len(t_key)
            and declared_slots_match
            and all(
                (not p.is_pack) and (p.has_default or p.name in named_arg_types)
                for p in t.value_params[op_arity:]
            )
        ):
            return preferred and (v.is_concrete or not t.is_concrete)
        return False

    def _operator_call_is_temporal(
        self,
        op: str,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        config_names: set[str],
        option_values: dict[str, str | None],
        expected_type: str | None,
        has_temp: bool,
    ) -> bool:
        """Determine whether a call is temporal without choosing between candidates.

        A scalar-only call in composition with only value arguments is unresolved
        whenever value and temporal candidates may both answer it.
        """
        if has_temp:
            return True
        if self.phase != "temporal" or self.in_runtime_hook:
            return False
        cands = self.index.candidates.get(op, [])
        if (
            self.generic_params
            and any(
                type_identifiers(a) & self.generic_params
                for a in (*arg_types, *named_arg_types.values())
            )
            and (
                op in self.index.exported_operators
                or any(c.phase == "temporal" for c in cands)
            )
        ):
            # In composition inside a generic graph body, an operator call whose operand
            # depends on a caller generic type parameter is deferred (`ValueCategory::Unsettled`
            # in hgl) whenever the operator has any temporal candidate (or is exported so a
            # program can supply one), allowing enclosing operators to select a program's
            # temporal candidate. A private operator with only `const` candidates stays scalar.
            self.taint_events += 1
            return True
        matching_temporals = [
            c
            for c in cands
            if c.phase == "temporal"
            and self._temporal_candidate_may_match(
                c, arg_types, named_arg_types, config_names, option_values, expected_type
            )
        ]
        if not matching_temporals:
            return False
        if any(c.phase == "const" for c in cands):
            self.taint_events += 1

        # 1. Check concrete value candidates only for possible matches; no candidate is ranked.
        for v in cands:
            if v.phase != "const" or not v.is_concrete:
                continue
            has_sequence_args = any(
                _sequence_literal_parts(ty) is not None
                for ty in (*arg_types, *named_arg_types.values())
            )
            if has_sequence_args and op not in self.index.exported_operators:
                admitted = self._concrete_candidate_may_match(
                    v,
                    arg_types,
                    named_arg_types,
                    config_names,
                    option_values,
                    expected_type,
                    allow_widening=True,
                ) and self._candidate_option_guard(
                    v,
                    arg_types,
                    named_arg_types,
                    config_names,
                    option_values,
                    inferred_subst={},
                ) is True
            else:
                admitted = candidate_matches_concrete(
                    self.index,
                    v,
                    "const",
                    arg_types,
                    named_arg_types,
                    config_names,
                    option_values,
                    None,
                    expected_type,
                )
            admitted = admitted and self._candidate_operands_certain(
                v, arg_types, named_arg_types, option_values
            )
            if admitted:
                pass

        # 2. Check generic value candidates for possible matches; uncertainty stays unresolved.
        op_decl_res = operator_declares_result(self.index, op)
        for v in cands:
            if v.phase != "const" or v.is_concrete:
                continue
            subst = self._unify_candidate_params(
                v, arg_types, named_arg_types, option_values=option_values
            )
            if subst is None:
                continue
            if (
                self._candidate_option_guard(
                    v,
                    arg_types,
                    named_arg_types,
                    config_names,
                    option_values,
                    inferred_subst=subst,
                )
                is not True
            ):
                continue
            if v.return_type is not None:
                if not self._bind_candidate_result(v, expected_type, subst):
                    continue
                ret = substitute_type(
                    v.return_type,
                    subst,
                    self.non_composite_named,
                    self.index.struct_types,
                    pack_bounds=self.pack_bounds,
                )
                if type_identifiers(ret) & v.all_generic_params:
                    continue
                if not return_type_matches(ret, expected_type, op_declares_result=op_decl_res):
                    continue
            pass

        return True

    def _struct_constructor_fields(
        self,
        name: str,
        subst: dict[str, str],
        seen: frozenset[str] = frozenset(),
        *,
        pack_bounds: dict[str, tuple[int, int | None]] | None = None,
    ) -> dict[str, str] | None:
        if name in seen:
            return None
        fields: dict[str, str] = {}
        parent_ty = self.index.struct_bases.get(name)
        if parent_ty is not None:
            parent_ty = substitute_type(
                parent_ty,
                subst,
                self.non_composite_named,
                self.index.struct_types,
                pack_bounds=pack_bounds,
            )
            parent_gen = split_generic_type(parent_ty)
            parent_name = parent_gen[0] if parent_gen is not None else parent_ty
            parent_params = self.index.struct_generic_params.get(parent_name, ())
            if parent_params and (parent_gen is None or len(parent_gen[1]) != len(parent_params)):
                return None
            parent_subst = dict(zip(parent_params, parent_gen[1])) if parent_gen is not None else {}
            inherited = self._struct_constructor_fields(
                parent_name, parent_subst, seen | {name}, pack_bounds=pack_bounds
            )
            if inherited is None:
                return None
            fields.update(inherited)
        for field_name, field_ty in self.index.struct_fields.get(name, {}).items():
            fields[field_name] = substitute_type(
                field_ty,
                subst,
                self.non_composite_named,
                self.index.struct_types,
                pack_bounds=pack_bounds,
            )
        return fields

    def _infer_struct_constructor(
        self,
        name: str,
        pos_types: list[str],
        named_arg_types: dict[str, str],
        expected_type: str | None = None,
    ) -> str | None:
        generic_params = self.index.struct_generic_params.get(name, ())
        if not generic_params:
            return name
        fields = self._struct_constructor_fields(name, {})
        if fields is None or any(field_name not in fields for field_name in named_arg_types):
            return None
        # GEN-2e.1: a matching instance decides its arguments before
        # any field, including an ambiguous tuple update.
        expected = unwrap_generic(strip_nullable(expected_type or ""), name)
        if expected is not None and len(expected) != len(generic_params):
            return None
        fixed = dict(zip(generic_params, expected or ()))
        subst = dict(fixed)
        widened: set[str] = set()
        pairs: list[tuple[str, str]] = []

        def match(field_ty: str, given: str, *, recheck: bool = False) -> bool:
            pattern = field_ty
            if recheck or fixed:
                resolved = substitute_type(
                    field_ty, subst, self.non_composite_named, self.index.struct_types,
                    pack_bounds=self.pack_bounds,
                )
                if _decided_type_mismatch(given, resolved, allow_unknown_const=False):
                    return False
                if recheck:
                    pattern = resolved
            return unify_type_pattern(
                pattern,
                given,
                frozenset() if recheck else frozenset(generic_params),
                {} if recheck else subst,
                allow_widening=(field_ty, given) not in operands.strict,
                allow_unknown_const=False,
                struct_bases=self.index.struct_bases,
                non_composite_named=self.non_composite_named,
                struct_types=self.index.struct_types,
                struct_generic_params=self.index.struct_generic_params,
                pack_bounds=self.pack_bounds,
                widened=widened,
            )

        pos_idx = 0
        for field_name, field_ty in fields.items():
            if field_name in named_arg_types:
                given = named_arg_types[field_name]
            elif pos_idx < len(pos_types):
                given = pos_types[pos_idx]
                pos_idx += 1
            else:
                continue
            if given in ("unknown", "...unknown"):
                return None
            pairs.append((field_ty, given))
        operands = _defer_normalized_deltas(pairs, frozenset(generic_params))
        for field_ty, given in operands.ordered:
            if not match(field_ty, given):
                return None
        if pos_idx < len(pos_types) or any(param not in subst for param in generic_params):
            return None
        if fixed and fixed != subst:
            return None
        if not self._held_tuples_fit(operands, subst, allow_unknown_const=False):
            return None
        # GEN-2e.3/4: a later field can widen T, but an earlier invariant
        # field must still fit the final substitution.
        if widened:
            for field_ty, given in operands.ordered:
                if not match(field_ty, given, recheck=True):
                    return None
        args = ", ".join(subst[param] for param in generic_params)
        return normalize_type(
            f"{name}<{args}>",
            self.non_composite_named,
            self.index.struct_types,
            pack_bounds=self.pack_bounds,
        )

    def _visit_call(self, node: Node, expected_type: str | None) -> ExprInfo:
        sig = node.significant_children()
        if not sig:
            return ExprInfo(None, False)
        callee = sig[0]
        cfg_node = node.first_child("OperatorConfig")
        arg_list = node.first_child("ArgList")

        callee_name = callee.text(self.src).strip() if callee.kind == "NameExpr" else ""
        config_names, config_values, cfg_temp = self._visit_operator_config(cfg_node)
        expected_pos = self._expected_positional_param_types(callee_name) if callee_name else None
        expected_named = self._expected_named_param_types(callee_name) if callee_name else None
        pos_types, named_arg_types, named_arg_values, arg_temp = self._visit_arg_list(
            arg_list, expected_pos, expected_named
        )
        option_values = {**named_arg_values, **config_values}
        has_temp = cfg_temp or arg_temp

        if callee_name in self.index.struct_types:
            return ExprInfo(
                self._infer_struct_constructor(callee_name, pos_types, named_arg_types, expected_type),
                has_temp,
            )
        if callee_name in self.fn_param_names:
            fn_type = split_function_type(self.env.get(callee_name))
            is_temp = has_temp or (
                self.phase == "temporal"
                and not self.in_runtime_hook
                and not (fn_type is not None and fn_type.is_const)
            )
            return ExprInfo(fn_type.return_type if fn_type is not None else None, is_temp)
        if callee_name in self.index.exported_operators:
            self.check_operator_call(
                node=node,
                op=callee_name,
                arg_types=tuple(pos_types),
                named_arg_types=named_arg_types,
                config_names=config_names,
                option_values=option_values,
                target_type=None,
                expected_type=expected_type,
                has_temporal_arg=has_temp,
            )
            ret_ty = self._infer_operator_return(
                callee_name,
                tuple(pos_types),
                named_arg_types,
                config_names,
                option_values,
                expected_type,
                has_temp,
            )
            res_temp = self._operator_call_is_temporal(
                callee_name,
                tuple(pos_types),
                named_arg_types,
                config_names,
                option_values,
                expected_type,
                has_temp,
            )
            return ExprInfo(ret_ty, res_temp)
        if callee_name in self.index.private_operators:
            ret_ty = self._infer_operator_return(
                callee_name,
                tuple(pos_types),
                named_arg_types,
                config_names,
                option_values,
                expected_type,
                has_temp,
            )
            res_temp = self._operator_call_is_temporal(
                callee_name,
                tuple(pos_types),
                named_arg_types,
                config_names,
                option_values,
                expected_type,
                has_temp,
            )
            return ExprInfo(ret_ty, res_temp)
        if callee_name == "is_ok":
            return ExprInfo("bool", has_temp)
        if callee_name == "delta_value" and pos_types:
            return ExprInfo(f"delta<{strip_nullable(pos_types[0])}>", has_temp)
        if callee_name in self.index.plain_fns:
            spec = self.index.plain_fns[callee_name]
            ret_ty = self._infer_plain_fn_return(spec, pos_types)
            is_temp = has_temp or (
                self.phase == "temporal" and not self.in_runtime_hook and spec.phase == "temporal"
            )
            return ExprInfo(ret_ty, is_temp)
        return ExprInfo(None, has_temp)

    def _visit_typed_constructor(self, node: Node, expected_type: str | None) -> ExprInfo:
        sig = node.significant_children()
        if not sig:
            return ExprInfo(None, False)
        name = sig[0].text(self.src).strip() if sig[0].kind == "Ident" else ""
        cfg_node = node.first_child("OperatorConfig")
        arg_list = node.first_child("ArgList")

        gen_args = self._written_generic_args(node)

        config_names, config_values, cfg_temp = self._visit_operator_config(cfg_node)
        expected_pos = self._expected_positional_param_types(name) if name else None
        expected_named = self._expected_named_param_types(name) if name else None
        if name in self.index.struct_types and gen_args:
            generic_params = self.index.struct_generic_params.get(name, ())
            generic_subst = dict(zip(generic_params, gen_args))
            fields = self._struct_constructor_fields(name, {})
            if fields is not None:
                expected_named = {
                    fname: substitute_type(
                        fty,
                        generic_subst,
                        self.non_composite_named,
                        self.index.struct_types,
                        pack_bounds=self.pack_bounds,
                    )
                    for fname, fty in fields.items()
                }
        pos_types, named_arg_types, named_arg_values, arg_temp = self._visit_arg_list(
            arg_list, expected_pos, expected_named
        )
        option_values = {**named_arg_values, **config_values}
        has_temp = cfg_temp or arg_temp

        if name in self.index.struct_types:
            ty = self._canon_type(f"{name}<{', '.join(gen_args)}>") if gen_args else name
            return ExprInfo(ty, has_temp)
        if name in self.index.exported_operators:
            target_ty = gen_args[0] if gen_args else None
            explicit_ret = self._resolve_explicit_operator_return(name, gen_args)
            eff_expected = explicit_ret or expected_type
            self.check_operator_call(
                node=node,
                op=name,
                arg_types=tuple(pos_types),
                named_arg_types=named_arg_types,
                config_names=config_names,
                option_values=option_values,
                target_type=target_ty,
                expected_type=eff_expected,
                has_temporal_arg=has_temp,
            )
            res_temp = self._operator_call_is_temporal(
                name,
                tuple(pos_types),
                named_arg_types,
                config_names,
                option_values,
                eff_expected,
                has_temp,
            )
            if name == "convert" and target_ty is not None:
                return ExprInfo(target_ty, res_temp)
            if name == "get" and target_ty is not None:
                return ExprInfo(f"result<{target_ty}, error>", res_temp)
            ret_ty = self._infer_operator_return(
                name,
                tuple(pos_types),
                named_arg_types,
                config_names,
                option_values,
                eff_expected,
                has_temp,
            )
            return ExprInfo(ret_ty, res_temp)
        if name in self.index.private_operators:
            explicit_ret = self._resolve_explicit_operator_return(name, gen_args)
            eff_expected = explicit_ret or expected_type
            res_temp = self._operator_call_is_temporal(
                name,
                tuple(pos_types),
                named_arg_types,
                config_names,
                option_values,
                eff_expected,
                has_temp,
            )
            if name == "at_position" and gen_args:
                return ExprInfo(gen_args[0], res_temp)
            ret_ty = self._infer_operator_return(
                name,
                tuple(pos_types),
                named_arg_types,
                config_names,
                option_values,
                eff_expected,
                has_temp,
            )
            return ExprInfo(ret_ty, res_temp)
        if name in self.index.plain_fns:
            spec = self.index.plain_fns[name]
            ret_ty = self._infer_plain_fn_return(spec, pos_types)
            is_temp = has_temp or (
                self.phase == "temporal" and not self.in_runtime_hook and spec.phase == "temporal"
            )
            return ExprInfo(ret_ty, is_temp)
        return ExprInfo(None, has_temp)

    def _visit_member(self, node: Node) -> ExprInfo:
        sig = node.significant_children()
        if len(sig) < 3:
            return ExprInfo(None, False)
        base, _, field_tok = sig[0], sig[1], sig[2]
        field_name = field_tok.text(self.src)
        if base.kind == "NameExpr":
            bname = base.text(self.src).strip()
            if bname in self.index.enum_types:
                return ExprInfo(bname, False)
        base_info = self.visit_expr(base)
        base_ty = base_info.ty
        if base_ty is None:
            return ExprInfo(None, base_info.is_temporal)
        base_ty = strip_nullable(base_ty)
        delta_inner = unwrap_generic(base_ty, "delta")
        if delta_inner:
            inner = delta_inner[0]
            list_args = unwrap_generic(inner, "list")
            if list_args:
                elem = list_args[0]
                if field_name == "updated":
                    return ExprInfo(f"dict<i64, delta<{elem}>>", base_info.is_temporal)
                if field_name == "removed":
                    return ExprInfo("set<i64>", base_info.is_temporal)
                if field_name == "size_modified":
                    return ExprInfo("i64?", base_info.is_temporal)
            dict_args = unwrap_generic(inner, "dict")
            if dict_args and len(dict_args) == 2:
                k, v = dict_args
                if field_name == "updated":
                    return ExprInfo(f"dict<{k}, delta<{v}>>", base_info.is_temporal)
                if field_name == "removed":
                    return ExprInfo(f"set<{k}>", base_info.is_temporal)
            set_args = unwrap_generic(inner, "set")
            if set_args:
                elem = set_args[0]
                if field_name in ("added", "removed"):
                    return ExprInfo(f"set<{elem}>", base_info.is_temporal)
            members = unwrap_generic(inner, "tuple")
            if members:
                if field_name == "updated":
                    return ExprInfo(
                        tuple_delta_updated_type(
                            members,
                            self.non_composite_named,
                            self.index.struct_types,
                            pack_bounds=self.pack_bounds,
                        ),
                        base_info.is_temporal,
                    )
                if field_name == "removed":
                    return ExprInfo("set<i64>", base_info.is_temporal)
        res_args = unwrap_generic(base_ty, "result")
        if res_args and field_name == "value":
            return ExprInfo(res_args[0], base_info.is_temporal)
        if res_args and len(res_args) == 2 and field_name == "error":
            return ExprInfo(res_args[1], base_info.is_temporal)
        if base_ty == "error":
            if field_name == "message":
                return ExprInfo("str", base_info.is_temporal)
            if field_name == "code":
                return ExprInfo("str?", base_info.is_temporal)
        atomic_args = unwrap_generic(base_ty, "atomic")
        if atomic_args and len(atomic_args) == 1:
            base_ty = atomic_args[0]
        seen_structs: set[str] = set()
        current_ty = base_ty
        while current_ty not in seen_structs:
            seen_structs.add(current_ty)
            base_gen = split_generic_type(current_ty)
            base_head = base_gen[0] if base_gen is not None else current_ty
            generic_params = self.index.struct_generic_params.get(base_head, ())
            if generic_params and (base_gen is None or len(base_gen[1]) != len(generic_params)):
                return ExprInfo(None, base_info.is_temporal)
            subst = dict(zip(generic_params, base_gen[1])) if base_gen is not None else {}
            field_ty = self.index.struct_fields.get(base_head, {}).get(field_name)
            if field_ty is not None:
                if type_identifiers(field_ty) & (set(generic_params) - subst.keys()):
                    return ExprInfo(None, base_info.is_temporal)
                return ExprInfo(
                    substitute_type(
                        field_ty,
                        subst,
                        self.non_composite_named,
                        self.index.struct_types,
                        pack_bounds=self.pack_bounds,
                    ),
                    base_info.is_temporal,
                )
            parent_ty = self.index.struct_bases.get(base_head)
            if parent_ty is None:
                break
            current_ty = substitute_type(
                parent_ty,
                subst,
                self.non_composite_named,
                self.index.struct_types,
                pack_bounds=self.pack_bounds,
            )
        return ExprInfo(None, base_info.is_temporal)

    def _constant_index(self, node: Node) -> int | None:
        """The value of a constant integer index; None where it is not known here."""
        token = extract_const_token(node, self.src)
        if token is not None and token not in self.env:
            token = self.index.constant_values.get(token, token)
        return parse_int_literal(token) if token is not None else None

    def _visit_index(self, node: Node) -> ExprInfo:
        sig = node.significant_children()
        if not sig:
            return ExprInfo(None, False)
        base_info = self.visit_expr(sig[0])
        idx_expr = next(
            (c for c in sig[1:] if c.kind not in ("LBracket", "RBracket")), None
        )
        idx_val: int | None = None
        idx_temp = False
        if idx_expr is not None:
            idx_temp = self.visit_expr(idx_expr).is_temporal
            idx_val = self._constant_index(idx_expr)
        is_temp = base_info.is_temporal or idx_temp
        base_ty = base_info.ty
        if base_ty is None:
            return ExprInfo(None, is_temp)
        base_ty = strip_nullable(base_ty)
        if base_ty.startswith("..."):
            inner = base_ty[3:].strip()
            card = _pack_cardinality(inner)
            return ExprInfo(card[0] if card is not None else inner, is_temp)
        sequence_args = unwrap_generic(base_ty, "sequence")
        if sequence_args:
            return ExprInfo(sequence_args[0], is_temp)
        dict_args = unwrap_generic(base_ty, "dict")
        if dict_args and len(dict_args) == 2:
            return ExprInfo(dict_args[1], is_temp)
        list_args = unwrap_generic(base_ty, "list")
        if list_args:
            return ExprInfo(list_args[0], is_temp)
        tuple_args = unwrap_generic(base_ty, "tuple")
        if tuple_args:
            # A pack stands for any number of members, so no position from it on is known.
            pack_at = next((i for i, a in enumerate(tuple_args) if a.startswith("...")), None)
            if idx_val is not None and 0 <= idx_val < (
                len(tuple_args) if pack_at is None else pack_at
            ):
                return ExprInfo(tuple_args[idx_val], is_temp)
            # An index that is not known selects no member's type, unless all are one type.
            one_type = pack_at is None and len(set(tuple_args)) == 1
            return ExprInfo(tuple_args[0] if one_type else None, is_temp)
        return ExprInfo(None, is_temp)

    def _non_null_narrowings(self, cond: Node | None) -> list[str]:
        if cond is None:
            return []
        if cond.kind == "ParenExpr":
            inner = [c for c in cond.significant_children() if c.kind not in ("LParen", "RParen")]
            return self._non_null_narrowings(inner[0]) if len(inner) == 1 else []
        if cond.kind == "BinaryExpr":
            sig = cond.significant_children()
            if len(sig) >= 3:
                op_txt = sig[1].text(self.src)
                if op_txt == "&&":
                    return self._non_null_narrowings(sig[0]) + self._non_null_narrowings(sig[2])
                if op_txt == "!=":
                    if sig[0].kind == "NameExpr" and self._is_written_null(sig[2]):
                        return [sig[0].text(self.src).strip()]
                    if sig[2].kind == "NameExpr" and self._is_written_null(sig[0]):
                        return [sig[2].text(self.src).strip()]
        return []

    def _block_ends_with_return(self, block: Node) -> bool:
        stmts = [s for s in block.significant_children() if s.kind not in ("LBrace", "RBrace")]
        return bool(stmts) and stmts[-1].kind == "ReturnStmt"

    def _visit_if_expr(self, node: Node, expected_type: str | None) -> ExprInfo:
        sig = node.significant_children()
        branch_types: list[str | None] = []
        has_else = False
        any_temp = False
        narrow_vars: list[str] = []
        i = 0
        while i < len(sig):
            c = sig[i]
            if c.kind == "KwIf":
                narrow_vars = []
                if i + 1 < len(sig):
                    cond_node = sig[i + 1]
                    any_temp = self.visit_expr(cond_node, expected_type="bool").is_temporal or any_temp
                    narrow_vars = self._non_null_narrowings(cond_node)
                i += 2
                continue
            if c.kind == "KwElse":
                has_else = True
                narrow_vars = []
                i += 1
                continue
            saved_env = dict(self.env)
            try:
                for var in narrow_vars:
                    var_ty = self.env.get(var)
                    if var_ty is not None:
                        self.env[var] = strip_nullable(var_ty)
                if c.kind == "Block":
                    info = self.visit_block(c, expected_type=expected_type)
                    any_temp = any_temp or info.is_temporal
                    if not self._block_ends_with_return(c):
                        branch_types.append(info.ty)
                elif c.kind == "IfExpr":
                    info = self._visit_if_expr(c, expected_type)
                    any_temp = any_temp or info.is_temporal
                    branch_types.append(info.ty)
                else:
                    info = self.visit_expr(c, expected_type=expected_type)
                    any_temp = any_temp or info.is_temporal
                    branch_types.append(info.ty)
            finally:
                self.env = saved_env
            i += 1
        if not has_else:
            joined = join_branch_types(
                branch_types,
                self.index.struct_bases,
                self.non_composite_named,
                self.index.struct_types,
                self.index.struct_generic_params,
                pack_bounds=self.pack_bounds,
            )
            if joined is None:
                return ExprInfo(None, any_temp)
            # CTRL-13: a temporal `if` without `else` omits ticks rather than producing `null`.
            if any_temp:
                return ExprInfo(joined, True)
            # CTRL-10: a value/scalar `if` without `else` yields `null` on the absent branch (`T?`).
            return ExprInfo(
                join_branch_types(
                    [joined, "null"],
                    self.index.struct_bases,
                    self.non_composite_named,
                    self.index.struct_types,
                    self.index.struct_generic_params,
                    pack_bounds=self.pack_bounds,
                ),
                False,
            )
        joined = join_branch_types(
            branch_types,
            self.index.struct_bases,
            self.non_composite_named,
            self.index.struct_types,
            self.index.struct_generic_params,
            pack_bounds=self.pack_bounds,
        )
        return ExprInfo(joined, any_temp)

    def _visit_comprehension(self, node: Node, expected_type: str | None) -> ExprInfo:
        sig = node.significant_children()
        saved_env = dict(self.env)
        saved_temporal = set(self.temporal_vars)
        saved_uncertain = set(self.uncertain_vars)
        saved_tainted = set(self.tainted_vars)
        saved_pack_keys = set(self.pack_key_vars)
        try:
            loop_vars: list[str] = []
            iterable: Node | None = None
            seen_for = False
            seen_in = False
            seen_colon = False
            body_info = ExprInfo(None, False)
            iter_temp = False
            for c in sig:
                if c.kind in ("LBracket", "RBracket", "LBrace", "RBrace"):
                    continue
                if c.kind == "KwFor":
                    seen_for = True
                    continue
                if seen_for and not seen_in:
                    if c.kind == "Ident" and c.text(self.src) == "in":
                        seen_in = True
                    elif c.kind == "Ident":
                        loop_vars.append(c.text(self.src))
                    continue
                if seen_in and not seen_colon:
                    if c.kind == "Colon":
                        seen_colon = True
                        taint_before = self.taint_events
                        iter_info = self.visit_expr(iterable) if iterable else ExprInfo(None, False)
                        iter_temp = iter_info.is_temporal
                        self._bind_loop_vars(loop_vars, iterable, iter_info)
                        if self.taint_events != taint_before:
                            self.tainted_vars.update(loop_vars)
                        else:
                            self.tainted_vars.difference_update(loop_vars)
                    elif iterable is None:
                        iterable = c
                    continue
                if seen_colon:
                    body_info = self.visit_expr(c)
            is_temp = iter_temp or body_info.is_temporal
            if node.kind == "PackComprehension" and body_info.ty:
                return ExprInfo(f"...{body_info.ty}", is_temp)
            return ExprInfo(
                expected_type or (f"list<{body_info.ty}>" if body_info.ty else None),
                is_temp,
            )
        finally:
            self.env = saved_env
            self.temporal_vars = saved_temporal
            self.uncertain_vars = saved_uncertain
            self.tainted_vars = saved_tainted
            self.pack_key_vars = saved_pack_keys

    def _infer_operator_return(
        self,
        op: str | None,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        config_names: set[str],
        option_values: dict[str, str | None],
        expected_type: str | None,
        has_temporal_arg: bool,
    ) -> str | None:
        if op is None:
            return None

        # 1. Only use a `requires` constraint's return type when BOTH operator and operand types match.
        effective_args = self._effective_arg_types(op, arg_types, named_arg_types)
        for req in self.required_ops:
            if (
                req.op == op
                and req.return_type is not None
                and len(req.arg_types) == len(effective_args)
                and all(a == r for a, r in zip(effective_args, req.arg_types))
            ):
                return req.return_type

        # 2. Match candidates without choosing between them. Every possible return must agree.
        in_composition = self.phase == "temporal" and not self.in_runtime_hook

        # 3. Try matching generic candidates by unifying both positional and named value parameters.
        #    Unify operands BEFORE evaluating `requires` so inferred type/const bindings are carried
        #    into the guard. Only retain concrete or generic candidates as uncertain competitors when
        #    their operands and result are compatible with the call (including unknown const-arg
        #    equality for TYPE-10 / TYPE-11).
        op_decl_res = operator_declares_result(self.index, op)
        lifted = in_composition and has_temporal_arg

        def result_fits(cand: CandidateSpec, ret: str) -> bool:
            return return_type_matches(
                ret, expected_type, op_declares_result=op_decl_res,
                connection=cand.phase == "temporal" or lifted,
            )

        generic_returns: set[str] = set()
        uncertain_guard_returns: set[str] = set()
        has_sequence_args = any(
            _sequence_literal_parts(ty) is not None
            for ty in (*arg_types, *named_arg_types.values())
        )

        def bindings(
            cand: CandidateSpec, *, allow_unknown_const: bool | None = None,
            allow_widening: bool = has_sequence_args,
        ) -> dict[str, str] | None:
            return self._unify_candidate_params(
                cand, arg_types, named_arg_types, option_values=option_values,
                expected_type=expected_type, lifted=lifted, allow_widening=allow_widening,
                allow_delta_widening=True, allow_trailing_pack=True,
                allow_unknown_const=allow_unknown_const,
            )

        eligible_candidates = []
        certain_candidates: set[int] = set()
        for c in self.index.candidates.get(op, []):
            if c.return_type is None or (not in_composition and c.phase != "const"):
                continue
            ret = c.return_type
            if c.is_concrete:
                if not self._concrete_candidate_may_match(
                    c,
                    arg_types,
                    named_arg_types,
                    config_names,
                    option_values,
                    expected_type,
                    allow_widening=has_sequence_args,
                    lifted=lifted,
                    allow_delta_widening=True,
                ):
                    continue
            else:
                subst = bindings(c)
                if subst is None:
                    continue
                if not self._bind_candidate_result(c, expected_type, subst, lifted=lifted):
                    continue
                ret = substitute_type(
                    c.return_type,
                    subst,
                    self.non_composite_named,
                    self.index.struct_types,
                    pack_bounds=self.pack_bounds,
                )
                if not (type_identifiers(ret) & c.all_generic_params) and not result_fits(c, ret):
                    continue
            guard = self._candidate_option_guard(
                c,
                arg_types,
                named_arg_types,
                config_names,
                option_values,
                inferred_subst=subst if not c.is_concrete else {},
            )
            if guard is False:
                continue
            eligible_candidates.append(c)
            if guard is True and self._candidate_operands_certain(
                c, arg_types, named_arg_types, option_values,
                expected_result=expected_type, lifted=lifted,
            ):
                if c.is_concrete:
                    certain_candidates.add(id(c))
                else:
                    certain_subst = bindings(c, allow_unknown_const=False)
                    if certain_subst is not None and self._candidate_option_guard(
                        c,
                        arg_types,
                        named_arg_types,
                        config_names,
                        option_values,
                        inferred_subst=certain_subst,
                    ) is True:
                        certain_candidates.add(id(c))
        if in_composition and not has_temporal_arg and any(
            c.phase == "const" for c in eligible_candidates
        ) and any(c.phase == "temporal" for c in eligible_candidates):
            return None

        for c in eligible_candidates:
            if c.is_concrete:
                # The eligibility pass already checked the result, operands
                # and guard, including whether this is a lifted call.
                if id(c) in certain_candidates:
                    generic_returns.add(c.return_type)
                else:
                    uncertain_guard_returns.add(c.return_type)
                continue
            subst = bindings(c, allow_unknown_const=False)
            if subst is not None:
                if not self._bind_candidate_result(c, expected_type, subst, lifted=lifted):
                    continue
                guard = self._candidate_option_guard(
                    c,
                    arg_types,
                    named_arg_types,
                    config_names,
                    option_values,
                    inferred_subst=subst,
                )
                if guard is False:
                    continue
                ret = substitute_type(
                    c.return_type,
                    subst,
                    non_composite_named=self.non_composite_named,
                    struct_types=self.index.struct_types,
                    pack_bounds=self.pack_bounds,
                )
                if type_identifiers(ret) & c.all_generic_params:
                    uncertain_guard_returns.add("unknown")
                    continue
                if not result_fits(c, ret):
                    continue
                if guard is True and id(c) in certain_candidates:
                    generic_returns.add(ret)
                else:
                    uncertain_guard_returns.add(ret)
                continue
            subst_unk = bindings(c, allow_unknown_const=True, allow_widening=False)
            if subst_unk is not None:
                guard = self._candidate_option_guard(
                    c,
                    arg_types,
                    named_arg_types,
                    config_names,
                    option_values,
                    inferred_subst=subst_unk,
                )
                if guard is False:
                    continue
                ret = substitute_type(
                    c.return_type,
                    subst_unk,
                    self.non_composite_named,
                    self.index.struct_types,
                    pack_bounds=self.pack_bounds,
                )
                if type_identifiers(ret) & c.all_generic_params:
                    uncertain_guard_returns.add("unknown")
                elif result_fits(c, ret):
                    uncertain_guard_returns.add(ret)
        if len(generic_returns) == 1:
            inferred = next(iter(generic_returns))
            if not (uncertain_guard_returns - {inferred}):
                return inferred

        # 4. Fixed concrete return type on the OperatorDecl itself (no generic params of OperatorDecl).
        op_ret = self.index.operator_returns.get(op)
        op_gens = self.index.operator_generic_params.get(op, frozenset())
        if op_ret is not None and not (type_identifiers(op_ret) & op_gens):
            # A fixed declaration cannot rescue an incompatible success
            # conversion, e.g. half(count) into result<i64, error>.
            if unwrap_generic(expected_type or "", "result") and not return_type_matches(
                op_ret, expected_type, op_declares_result=op_decl_res,
                connection=lifted or any(c.phase == "temporal" for c in eligible_candidates),
            ):
                return None
            return op_ret

        # 5. Otherwise fail closed (None -> "unknown") rather than guessing.
        return None

    def _effective_arg_types(
        self,
        op: str,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
    ) -> tuple[str, ...]:
        """Bind positional and named value arguments in the operator's declared parameter order."""
        if not named_arg_types:
            return tuple(_decay_sized_sequences(ty) for ty in arg_types)
        op_params = self.index.operator_params.get(op)
        op_param_names = {p.name for p in op_params} if op_params else set()
        known_opt_names = {
            o.name
            for cand in self.index.candidates.get(op, [])
            for o in (*cand.config_params, *cand.const_generic_params)
        } | {
            p.name
            for cand in self.index.candidates.get(op, [])
            for p in cand.value_params
            if (p.has_default or p.is_const) and p.name not in op_param_names
        }
        if op_params:
            pack_idx = next((i for i, p in enumerate(op_params) if p.is_pack), len(op_params))
            fixed_prefix = op_params[:pack_idx]
            rest_params = op_params[pack_idx:]
            bound: list[str] = []
            consumed_named: set[str] = set()
            pos_idx = 0
            for idx, p in enumerate(fixed_prefix):
                if p.name in named_arg_types:
                    bound.append(named_arg_types[p.name])
                    consumed_named.add(p.name)
                elif pos_idx < len(arg_types):
                    bound.append(arg_types[pos_idx])
                    pos_idx += 1
                else:
                    later_bound = any(
                        lp.name in named_arg_types for lp in fixed_prefix[idx + 1 :]
                    ) or any(
                        lp.name in named_arg_types for lp in rest_params if not lp.is_pack
                    )
                    if p.has_default and not later_bound:
                        continue
                    bound.append("unknown")
            if pos_idx < len(arg_types):
                bound.extend(arg_types[pos_idx:])
            for p in rest_params:
                if p.name in named_arg_types and p.name not in consumed_named:
                    bound.append(named_arg_types[p.name])
                    consumed_named.add(p.name)
            has_named_pack = any(p.is_named_pack for p in rest_params)
            for nname in named_arg_types:
                if nname in consumed_named:
                    continue
                if nname not in op_param_names and nname in known_opt_names:
                    continue
                if has_named_pack:
                    bound.append(named_arg_types[nname])
                else:
                    # Unknown named operand: fail closed.
                    bound.append("unknown")
            return tuple(_decay_sized_sequences(ty) for ty in bound)

        # No operator declaration available: fail closed for non-option named args rather than
        # assuming call-site order matches declaration order.
        extra_unknowns = tuple(
            "unknown"
            for nname in named_arg_types
            if nname not in known_opt_names
        )
        effective = arg_types + extra_unknowns if extra_unknowns else arg_types
        return tuple(_decay_sized_sequences(ty) for ty in effective)

    def _operator_has_ambiguous_untyped_return(
        self,
        op: str,
        cand: CandidateSpec,
        required_phase: str,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        config_names: set[str],
        option_values: dict[str, str | None],
        expected_type: str | None,
    ) -> bool:
        """True if `expected_type` is unknown and another candidate matching the inputs returns a different type."""
        if op == "convert" or (expected_type is not None and expected_type != "unknown"):
            return False
        op_ret = self.index.operator_returns.get(op)
        op_gens = self.index.operator_generic_params.get(op, frozenset())
        if op_ret is not None and not (type_identifiers(op_ret) & op_gens):
            return False
        for other in self.index.candidates.get(op, []):
            if other is cand or other.return_type is None:
                continue
            if required_phase == "const" and other.phase != "const":
                continue
            if other.is_concrete:
                if other.return_type == cand.return_type:
                    continue
                if self._concrete_candidate_may_match(
                    other,
                    arg_types,
                    named_arg_types,
                    config_names,
                    option_values,
                    None,
                    allow_widening=False,
                ):
                    return True
            else:
                if any(p.is_pack for p in other.value_params if p.name not in named_arg_types):
                    return True
                subst = self._unify_candidate_params(
                    other,
                    arg_types,
                    named_arg_types,
                    option_values=option_values,
                    allow_unknown_const=True,
                )
                if subst is not None:
                    guard = self._candidate_option_guard(
                        other,
                        arg_types,
                        named_arg_types,
                        config_names,
                        option_values,
                        inferred_subst=subst,
                    )
                    if guard is False:
                        continue
                    ret = substitute_type(
                        other.return_type,
                        subst,
                        self.non_composite_named,
                        self.index.struct_types,
                        pack_bounds=self.pack_bounds,
                    )
                    if ret != cand.return_type:
                        return True
        return False

    def check_operator_call(
        self,
        node: Node,
        op: str,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        config_names: set[str],
        option_values: dict[str, str | None],
        target_type: str | None,
        expected_type: str | None,
        has_temporal_arg: bool,
        required_phase: str | None = None,
    ) -> None:
        """Judge one call; `required_phase` states the phase where the place does not decide it."""
        if op not in self.index.exported_operators:
            return
        self.checked_calls += 1

        effective_arg_types = self._effective_arg_types(op, arg_types, named_arg_types)

        # 1. Intentional polymorphic dispatch authorized by the body's positive `requires` clause.
        if is_authorized_by_requires(
            self.index,
            op,
            effective_arg_types,
            target_type,
            expected_type,
            self.required_ops,
            self.generic_params,
        ):
            return

        if any(a in ("unknown", "...unknown") for a in effective_arg_types):
            line, col = self.sf.line_col(node.start)
            self.unresolved_calls.append(
                f"{self.sf.rel_path}:{line}:{col}: unresolved operand type(s) {effective_arg_types} for `{op}` in `{self.body_sig}`"
            )
            return

        # 2. Determine required concrete candidate phase under GEN-5.
        if required_phase is None:
            required_phase = (
                "temporal"
                if self.phase == "temporal" and not self.in_runtime_hook and has_temporal_arg
                else "const"
            )
        is_temporal_composition = required_phase == "temporal"

        # 3. Check if a concrete core candidate protects this call (exact match, matching result,
        #    matching phase, and verified `requires` guard).
        for cand in self.index.candidates.get(op, []):
            if candidate_matches_concrete(
                self.index,
                cand,
                required_phase,
                arg_types,
                named_arg_types,
                config_names,
                option_values,
                target_type,
                expected_type,
            ):
                if not self._operator_has_ambiguous_untyped_return(
                    op,
                    cand,
                    required_phase,
                    arg_types,
                    named_arg_types,
                    config_names,
                    option_values,
                    expected_type,
                ):
                    if self.taint_events != self.taint_marks[-1]:
                        line, col = self.sf.line_col(node.start)
                        self.unresolved_calls.append(
                            f"{self.sf.rel_path}:{line}:{col}: unresolved operand phase for `{op}` in `{self.body_sig}`"
                        )
                    return

        # 4. Not protected -> report redirectable call with precise reason.
        line, col = self.sf.line_col(node.start)
        call_text = normalize_call_text(node.text(self.src))
        gen_cands = format_generic_candidates(
            self.index, op, required_phase, effective_arg_types, target_type
        )
        ret_label = target_type if op == "convert" else expected_type
        ret_suffix = f" -> {ret_label}" if ret_label and ret_label != "unknown" else ""

        if is_temporal_composition and any(
            candidate_matches_concrete(
                self.index,
                cand,
                "const",
                arg_types,
                named_arg_types,
                config_names,
                option_values,
                target_type,
                expected_type,
            )
            for cand in self.index.candidates.get(op, [])
        ):
            reason = (
                f"in composition with a temporal argument, no concrete temporal core candidate answers `{op}` for "
                f"({', '.join(effective_arg_types)}){ret_suffix}; a program's temporal candidate outranks "
                "core's concrete value candidate under GEN-5"
            )
        else:
            reason = (
                f"no concrete core candidate answers `{op}` for "
                f"({', '.join(effective_arg_types)}){ret_suffix}; a program candidate can outrank "
                "core's candidate under GEN-5"
            )

        self.findings.append(
            Finding(
                kind="operator_call",
                file=self.sf.rel_path,
                line=line,
                col=col,
                body=self.body_sig,
                operator=op,
                call=call_text,
                operand_types=effective_arg_types,
                target_type=target_type,
                generic_candidates=gen_cands,
                reason=reason,
                call_phase=required_phase,
            )
        )


def unaudited_expressions(sf: SourceFileInfo, item: Node) -> list[str]:
    """Describe each expression that can call an operator in an item of a kind not audited."""
    found: list[str] = []

    def walk(node: Node) -> None:
        if node.kind in CALLING_EXPRESSION_KINDS:
            line, col = sf.line_col(node.start)
            text = normalize_call_text(node.text(sf.source_bytes))
            found.append(
                f"{sf.rel_path}:{line}:{col}: expression `{text}` in a `{item.kind}`, "
                "which this script does not audit"
            )
            return
        for c in node.children:
            walk(c)

    walk(item)
    return found


def audit_core(
    core_dir: Path,
    hgl_bin: str,
    check_switch_eq: bool = False,
) -> tuple[CoreIndex, list[Finding], int, int, list[str]]:
    index = build_core_index(core_dir, hgl_bin)
    all_findings: list[Finding] = []
    bodies_checked = 0
    calls_checked = 0
    unresolved: list[str] = []

    for sf in index.files:
        for child in sf.root.significant_children():
            if child.kind not in AUDITED_ITEM_KINDS:
                unresolved.extend(unaudited_expressions(sf, child))
                continue
            if child.kind == "FnDecl":
                bodies_checked += 1
            auditor = BodyAuditor(index, sf, child, check_switch_eq=check_switch_eq)
            auditor.audit()
            all_findings.extend(auditor.findings)
            calls_checked += auditor.checked_calls
            unresolved.extend(auditor.unresolved_calls)

    all_findings.sort(key=lambda f: (f.file, f.line, f.col, f.operator, f.call))
    return index, all_findings, bodies_checked, calls_checked, unresolved


def _named_call_arg_keys(call: str) -> list[str]:
    open_idx = call.find("(")
    if open_idx < 0:
        return []
    close_idx = _find_matching_bracket(call, open_idx, "(", ")")
    if close_idx < 0:
        return []
    keys: list[str] = []
    for arg in split_top_level(call[open_idx + 1 : close_idx]):
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:(?!:)", arg)
        if match:
            keys.append(match.group(1))
    return keys


def synthesize_probe_for_finding(index: CoreIndex, finding: Finding) -> str | None:
    """Build a minimal program declaring a concrete candidate that outranks core's candidate."""
    if finding.kind != "operator_call":
        return None
    op = finding.operator
    if any(
        a.startswith("...") or not (type_identifiers(a) <= (index.core_types | BUILTIN_TYPE_CONSTRUCTORS))
        for a in finding.operand_types
    ):
        return None

    impl_kw = "impl fn" if finding.call_phase == "temporal" else "impl const fn"

    if op == "convert" and finding.target_type is not None and len(finding.operand_types) == 1:
        src_ty = finding.operand_types[0]
        ret_ty = finding.target_type
        ret_expr = dummy_value_for_type(ret_ty)
        if ret_expr is None:
            return None
        if finding.call_phase == "temporal":
            return (
                "module probe_redirect_check\n"
                f"{impl_kw} convert(value: {src_ty}) -> {ret_ty} {{ when {{ return {ret_expr} }} }}\n"
            )
        return (
            "module probe_redirect_check\n"
            f"{impl_kw} convert(value: {src_ty}) -> {ret_ty} => {ret_expr}\n"
        )

    if op in ("eq_", "ne_", "lt_", "le_", "gt_", "ge_") and len(finding.operand_types) == 2:
        lhs_ty, rhs_ty = finding.operand_types
        if finding.call_phase == "temporal":
            return (
                "module probe_redirect_check\n"
                f"{impl_kw} {op}(lhs: {lhs_ty}, rhs: {rhs_ty}) -> bool {{ when valid(lhs, rhs) {{ return false }} }}\n"
            )
        return (
            "module probe_redirect_check\n"
            f"{impl_kw} {op}(lhs: {lhs_ty}, rhs: {rhs_ty}) -> bool => false\n"
        )

    if op in ("add_", "sub_", "mul_") and len(finding.operand_types) == 2 and finding.call_phase == "temporal":
        lhs_ty, rhs_ty = finding.operand_types
        ret_expr = dummy_value_for_type(lhs_ty)
        if ret_expr is not None:
            return (
                "module probe_redirect_check\n"
                f"{impl_kw} {op}(lhs: {lhs_ty}, rhs: {rhs_ty}) -> {lhs_ty} {{ when valid(lhs, rhs) {{ return {ret_expr} }} }}\n"
            )

    if op == "compare_" and len(finding.operand_types) == 2:
        lhs_ty, rhs_ty = finding.operand_types
        return (
            "module probe_redirect_check\n"
            f"{impl_kw} compare_(lhs: {lhs_ty}, rhs: {rhs_ty}) -> CmpResult => CmpResult.equivalent\n"
        )

    if op == "put" and len(finding.operand_types) == 3 and finding.operand_types[0] == "GlobalState":
        val_ty = finding.operand_types[2]
        return (
            "module probe_redirect_check\n"
            f"{impl_kw} put(store: GlobalState, const key: str, value: {val_ty}) {{}}\n"
        )

    if op == "format" and len(finding.operand_types) >= 2:
        arg_ty = finding.operand_types[1]
        named_keys = _named_call_arg_keys(finding.call)
        positional_count = max(0, len(finding.operand_types) - 1 - len(named_keys))
        positional_types = finding.operand_types[1 : positional_count + 1]
        if any(ty != positional_types[0] for ty in positional_types[1:]):
            return None
        key_guard = " && ".join(
            f"{json.dumps(key)} in arg_keys(Ks)" for key in named_keys
        )
        requires = f"\n    requires {key_guard}" if key_guard else ""
        if finding.call_phase == "temporal":
            return (
                "module probe_redirect_check\n"
                "impl fn format<...Ks>{\n"
                "    const require_valid: bool = true,\n"
                '    const not_valid: str = "<not valid>",\n'
                '    const ticked: str = "*",\n'
                f'}}(const fmt_str: str, args: ...{arg_ty}{{{positional_count}}}, kwargs: ...{{Ks}}) -> str'
                f'{requires} {{ when {{ return "" }} }}\n'
            )
        return (
            "module probe_redirect_check\n"
            "impl const fn format<...Ks>{\n"
            '    const not_valid: str = "<not valid>",\n'
            '    const ticked: str = "*",\n'
            f'}}(const fmt_str: str, args: ...{arg_ty}{{{positional_count}}}, kwargs: ...{{Ks}}) -> str'
            f'{requires} => ""\n'
        )

    return None


def dummy_value_for_type(ty: str) -> str | None:
    table = {
        "i64": "0",
        "f64": "0.0",
        "bool": "false",
        "str": '""',
        "CmpResult": "CmpResult.equivalent",
    }
    return table.get(ty)


def verify_probe_with_compiler(hgl_bin: str, core_dir: Path, probe_source: str) -> tuple[bool, list[dict]]:
    """Run `hgl check --json` on core_dir + probe_source.

    Note: per hhenson/hgl-compiler#1074, missing `operator.candidates_tie` warnings
    never establish safety; we only inspect whether `hgl check` accepts the concrete
    program candidate without `operator.ambiguous` or other errors.
    """
    with tempfile.TemporaryDirectory(prefix="core_body_probe_") as td:
        probe_path = Path(td) / "probe.hgl"
        probe_path.write_text(probe_source, encoding="utf-8")
        proc = subprocess.run(
            [hgl_bin, "check", "--json", str(core_dir), str(probe_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            payload = json.loads(proc.stdout)
            diags = payload.get("diagnostics", [])
        except json.JSONDecodeError:
            return False, [{"severity": "error", "message": proc.stderr or proc.stdout}]
        errors = [d for d in diags if d.get("severity") == "error"]
        return len(errors) == 0, diags


def load_baseline(path: Path) -> Counter[tuple[object, ...]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    counts: Counter[tuple[object, ...]] = Counter()
    for entry in data.get("entries", []):
        key = (
            entry["kind"],
            entry["file"],
            entry["body"],
            entry["operator"],
            entry["call"],
            tuple(entry["operand_types"]),
            entry.get("target_type"),
        )
        counts[key] += int(entry.get("count", 1))
    return counts


def compare_against_baseline(
    findings: list[Finding],
    baseline_counts: Counter[tuple[object, ...]] | None,
) -> tuple[list[Finding], list[Finding], list[tuple[tuple[object, ...], int]]]:
    if baseline_counts is None:
        return [], list(findings), []

    remaining = Counter(baseline_counts)
    baselined: list[Finding] = []
    unexpected: list[Finding] = []
    for f in findings:
        key = f.baseline_tuple()
        if remaining[key] > 0:
            remaining[key] -= 1
            baselined.append(f)
        else:
            unexpected.append(f)

    stale = [(key, count) for key, count in sorted(remaining.items()) if count > 0]
    return baselined, unexpected, stale


def resolve_hgl_bin(cli_value: str | None) -> str:
    candidate = cli_value or os.environ.get("HGL_BIN") or "hgl"
    if os.path.sep in candidate:
        if not os.access(candidate, os.X_OK):
            raise RuntimeError(f"hgl binary is not executable: {candidate}")
        return candidate
    found = shutil.which(candidate)
    if found is None:
        raise RuntimeError(
            f"cannot find `{candidate}` in PATH; pass `--hgl /path/to/hgl` or set HGL_BIN"
        )
    return found


def format_finding(f: Finding) -> str:
    target = f" -> {f.target_type}" if f.target_type else ""
    lines = [
        f"{f.file}:{f.line}:{f.col}: redirectable {f.kind.replace('_', ' ')} `{f.operator}` in `{f.body}`",
        f"  call: {f.call}",
        f"  operand types: ({', '.join(f.operand_types)}){target}",
    ]
    if f.generic_candidates:
        lines.append("  generic core candidate(s):")
        for gc in f.generic_candidates:
            lines.append(f"    - {gc}")
    lines.append(f"  reason: {f.reason}")
    return "\n".join(lines)


def _main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parent.parent
    default_core_dir = repo_root / "hgl"
    default_baseline = repo_root / "scripts" / "known_redirectable_calls.json"

    parser = argparse.ArgumentParser(
        description="Audit core HGL bodies for operator calls that a program can redirect (GEN-5)."
    )
    parser.add_argument(
        "--core-dir",
        type=Path,
        default=default_core_dir,
        help="Path to core's HGL source directory (default: <repo>/hgl).",
    )
    parser.add_argument(
        "--hgl",
        default=None,
        help="Path to the `hgl` compiler binary (default: $HGL_BIN or `hgl` on PATH).",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help="Path to known redirectable calls baseline JSON.",
    )
    parser.add_argument(
        "--no-baseline",
        action="store_true",
        help="Report all findings without applying any baseline.",
    )
    parser.add_argument(
        "--check-switch-eq",
        action="store_true",
        help="Also flag `switch` statements on core types lacking a concrete `eq_` candidate (CTRL-6).",
    )
    parser.add_argument(
        "--verify-probes",
        action="store_true",
        help="For concrete-typed findings, verify with `hgl check` that a concrete program candidate is accepted.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    args = parser.parse_args(argv)

    try:
        hgl_bin = resolve_hgl_bin(args.hgl)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    core_dir = args.core_dir.resolve()
    baseline_path: Path | None = None
    if not args.no_baseline:
        if args.baseline is not None:
            baseline_path = args.baseline.resolve()
        elif core_dir == default_core_dir.resolve() and default_baseline.is_file():
            baseline_path = default_baseline

    try:
        index, findings, bodies_checked, calls_checked, unresolved = audit_core(
            core_dir=core_dir,
            hgl_bin=hgl_bin,
            check_switch_eq=args.check_switch_eq,
        )
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    baseline_counts = load_baseline(baseline_path) if baseline_path is not None else None
    baselined, unexpected, stale = compare_against_baseline(findings, baseline_counts)

    probe_results: list[dict[str, object]] = []
    if args.verify_probes:
        seen_probes: set[str] = set()
        for f in findings:
            src = synthesize_probe_for_finding(index, f)
            if src is None or src in seen_probes:
                continue
            seen_probes.add(src)
            accepted, diags = verify_probe_with_compiler(hgl_bin, core_dir, src)
            probe_results.append(
                {
                    "operator": f.operator,
                    "operand_types": list(f.operand_types),
                    "target_type": f.target_type,
                    "probe_accepted_without_errors": accepted,
                    "diagnostic_count": len(diags),
                }
            )

    ok = not unexpected and not stale and not unresolved

    if args.json:
        payload = {
            "ok": ok,
            "core_dir": str(core_dir),
            "bodies_checked": bodies_checked,
            "operator_calls_checked": calls_checked,
            "findings": [f.to_json() for f in findings],
            "baselined_count": len(baselined),
            "unexpected": [f.to_json() for f in unexpected],
            "stale_baseline": [
                {
                    "kind": k[0],
                    "file": k[1],
                    "body": k[2],
                    "operator": k[3],
                    "call": k[4],
                    "operand_types": list(k[5]),
                    "target_type": k[6],
                    "extra_count": c,
                }
                for k, c in stale
            ],
            "unresolved_calls": unresolved,
            "probe_verifications": probe_results,
        }
        print(json.dumps(payload, indent=2))
        return 0 if ok else 1

    print(
        f"checked {bodies_checked} core HGL bodies ({calls_checked} exported-operator calls): "
        f"{len(unexpected)} unexpected, {len(baselined)} baselined, "
        f"{len(stale)} stale baseline, {len(unresolved)} unresolved"
    )
    for f in unexpected:
        print()
        print(format_finding(f))
    for key, count in stale:
        print(
            f"\nstale baseline entry (count={count}): {key[1]} in `{key[2]}`: "
            f"{key[3]} `{key[4]}` ({', '.join(key[5])})"
        )
    for msg in unresolved:
        print(f"\nunresolved: {msg}")
    if probe_results:
        print("\ncompiler probe verifications:")
        for pr in probe_results:
            status = "accepted (redirectable)" if pr["probe_accepted_without_errors"] else "rejected"
            print(
                f"  - {pr['operator']}({', '.join(pr['operand_types'])})"
                + (f" -> {pr['target_type']}" if pr["target_type"] else "")
                + f": {status}"
            )
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except Exception as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
