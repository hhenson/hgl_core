#!/usr/bin/env python3
"""Check HGL bodies in core for operator calls that a program can redirect.

Under GEN-4 and GEN-5 (program-wide candidate selection; owner ruling on
hhenson/hgl_spec#296), a program can declare a concrete candidate for any
exported operator on core-owned types. When core's own candidate for that call
is generic, the program's concrete candidate is more specific and is selected
even inside core's HGL bodies.

This tool parses core's `.hgl` files via `hgl tree`, indexes every exported
operator, core-owned type, and concrete vs generic core candidate, and audits
every non-native HGL body in core for calls to exported operators that:
  1. are not authorized as intentional polymorphic dispatch by the body's
     positive `requires` constraints, and
  2. have no matching concrete core candidate.

Optionally (`--check-switch-eq`), it also checks `switch` statements whose
selector type is a core-owned type lacking a concrete `eq_` candidate (CTRL-6).

Exit codes:
  0  No unexpected redirectable calls and no stale baseline entries.
  1  One or more unexpected findings or stale baseline entries.
  2  Tool invocation or parser error.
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
from typing import Iterable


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
        "zoned_datetime",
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
        "PackType",
        "PackMemberType",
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

    def walk(self) -> Iterable["Node"]:
        yield self
        for c in self.children:
            yield from c.walk()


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
class ParamSpec:
    name: str
    type_str: str
    is_pack: bool
    is_named_pack: bool
    is_const: bool
    has_default: bool
    pack_element_type: str | None = None


@dataclasses.dataclass(frozen=True)
class CandidateSpec:
    op: str
    phase: str  # "const" | "temporal"
    rel_path: str
    line: int
    signature: str
    generic_type_params: frozenset[str]
    const_generic_params: tuple[tuple[str, str, bool], ...]  # (name, type, has_default)
    config_params: tuple[tuple[str, str, bool], ...]  # (name, type, has_default)
    value_params: tuple[ParamSpec, ...]
    return_type: str | None
    is_native: bool

    @property
    def is_concrete(self) -> bool:
        return len(self.generic_type_params) == 0


@dataclasses.dataclass(frozen=True)
class RequiredOp:
    op: str
    arg_types: tuple[str, ...]
    return_type: str | None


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

    def baseline_key(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "file": self.file,
            "body": self.body,
            "operator": self.operator,
            "call": self.call,
            "operand_types": list(self.operand_types),
            "target_type": self.target_type,
        }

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
        if b == 10:  # \n
            starts.append(i + 1)
            i += 1
        elif b == 13:  # \r or \r\n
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


def normalize_type(text: str) -> str:
    text = re.sub(r"\s+", " ", text.strip())
    text = re.sub(r"\s*<\s*", "<", text)
    text = re.sub(r"\s*>\s*", ">", text)
    text = re.sub(r"\s*,\s*", ", ", text)
    text = re.sub(r"\s*\?\s*", "?", text)
    text = re.sub(r"\s*:\s*", ": ", text)
    text = re.sub(r"\s*\(\s*", "(", text)
    text = re.sub(r"\s*\)\s*", ")", text)
    text = re.sub(r"\s*->\s*", " -> ", text)
    return text


def strip_nullable(ty: str) -> str:
    return ty[:-1] if ty.endswith("?") else ty


def split_top_level(text: str, sep: str = ",") -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    for idx, ch in enumerate(text):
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


def unwrap_generic(ty: str, head: str) -> list[str] | None:
    prefix = f"{head}<"
    if ty.startswith(prefix) and ty.endswith(">"):
        return split_top_level(ty[len(prefix) : -1])
    return None


def type_identifiers(ty: str) -> set[str]:
    return set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", ty))


def parse_generic_params(
    decl: Node, source_bytes: bytes
) -> tuple[frozenset[str], tuple[tuple[str, str, bool], ...]]:
    gp = decl.first_child("GenericParams")
    if gp is None:
        return frozenset(), ()
    type_params: set[str] = set()
    const_params: list[tuple[str, str, bool]] = []
    for p in gp.children_of("GenericParam"):
        sig = p.significant_children()
        if not sig:
            continue
        first_txt = sig[0].text(source_bytes)
        if sig[0].kind == "Ident" and first_txt == "const":
            # const <name>: <type> [= <default>]
            name = ""
            ty = "unknown"
            has_default = any(c.kind == "Eq" for c in sig)
            for idx, c in enumerate(sig[1:], start=1):
                if c.kind == "Ident" and not name:
                    name = c.text(source_bytes)
                elif c.kind in TYPE_NODE_KINDS:
                    ty = normalize_type(c.text(source_bytes))
                    break
            const_params.append((name, ty, has_default))
        else:
            # Type param or pack param (`...As` or `...Ts{2:*}` or `T`)
            for c in sig:
                if c.kind == "Ident":
                    type_params.add(c.text(source_bytes))
                    break
    return frozenset(type_params), tuple(const_params)


def parse_param_node(param: Node, source_bytes: bytes) -> ParamSpec:
    sig = param.significant_children()
    is_const = False
    name = ""
    is_pack = False
    is_named_pack = False
    has_default = False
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

    # Everything after `:` up to `=` (if any) is the parameter type.
    type_parts: list[Node] = []
    while i < len(sig):
        if sig[i].kind == "Eq":
            has_default = True
            break
        type_parts.append(sig[i])
        i += 1

    if type_parts:
        raw_type = normalize_type(
            source_bytes[type_parts[0].start : type_parts[-1].end].decode("utf-8")
        )
        type_str = raw_type
        if type_parts[0].kind == "Ellipsis":
            is_pack = True
            if len(type_parts) >= 2 and type_parts[1].kind == "PackType":
                is_named_pack = True
            elif len(type_parts) >= 2:
                elem = normalize_type(type_parts[1].text(source_bytes))
                pack_elem = elem
    return ParamSpec(
        name=name,
        type_str=type_str,
        is_pack=is_pack,
        is_named_pack=is_named_pack,
        is_const=is_const,
        has_default=has_default,
        pack_element_type=pack_elem,
    )


def parse_config_params(decl: Node, source_bytes: bytes) -> tuple[tuple[str, str, bool], ...]:
    cfg = decl.first_child("ConfigParamList")
    if cfg is None:
        return ()
    out: list[tuple[str, str, bool]] = []
    for p in cfg.children_of("Param"):
        spec = parse_param_node(p, source_bytes)
        out.append((spec.name, spec.type_str, spec.has_default))
    return tuple(out)


def parse_value_params(decl: Node, source_bytes: bytes) -> tuple[ParamSpec, ...]:
    plist = decl.first_child("ParamList")
    if plist is None:
        return ()
    return tuple(parse_param_node(p, source_bytes) for p in plist.children_of("Param"))


def parse_return_type(decl: Node, source_bytes: bytes) -> str | None:
    ret = decl.first_child("ReturnType")
    if ret is None:
        return None
    for c in ret.significant_children():
        if c.kind != "Arrow":
            return normalize_type(c.text(source_bytes))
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
        if c.kind in ("Block", "ArrowBody", "RequiresClause"):
            end = c.start
            break
    start = sig[0].start if sig else decl.start
    return normalize_type(source_bytes[start:end].decode("utf-8"))


def parse_positive_required_ops(decl: Node, source_bytes: bytes) -> list[RequiredOp]:
    req = decl.first_child("RequiresClause")
    if req is None:
        return []
    found: list[RequiredOp] = []

    def visit(node: Node, negated: bool) -> None:
        if node.kind == "ConstraintNot":
            for c in node.significant_children():
                visit(c, not negated)
            return
        if node.kind == "ConstraintCall":
            if negated:
                return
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
                found.append(RequiredOp(op=op_name, arg_types=tuple(arg_types), return_type=ret_ty))
            return
        for c in node.significant_children():
            visit(c, negated)

    visit(req, False)
    return found


@dataclasses.dataclass
class CoreIndex:
    files: list[SourceFileInfo]
    exported_operators: set[str]
    private_operators: set[str]
    core_types: set[str]
    enum_types: set[str]
    struct_types: set[str]
    struct_fields: dict[str, dict[str, str]]
    plain_fn_returns: dict[str, str]
    operator_returns: dict[str, str]
    candidates: dict[str, list[CandidateSpec]]


def build_core_index(core_dir: Path, hgl_bin: str, repo_root: Path | None) -> CoreIndex:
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
    struct_types: set[str] = set()
    struct_fields: dict[str, dict[str, str]] = {}
    plain_fn_returns: dict[str, str] = {}
    operator_returns: dict[str, str] = {}
    candidates: dict[str, list[CandidateSpec]] = {}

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
                    ret = parse_return_type(child, src)
                    if ret is not None:
                        operator_returns[op_name] = ret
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
                            break
                if tname:
                    fields = {}
                    for prop in child.children_of("NativeProperty"):
                        psig = prop.significant_children()
                        if len(psig) >= 3 and psig[0].kind == "Ident" and psig[1].kind == "Colon":
                            fields[psig[0].text(src)] = normalize_type(psig[2].text(src))
                    struct_fields[tname] = fields
            elif child.kind in ("FnDecl", "NativeFnDecl"):
                name, _is_export, is_impl, phase = decl_name_and_flags(child, src)
                ret = parse_return_type(child, src)
                if not is_impl:
                    if name and ret is not None:
                        plain_fn_returns[name] = ret
                else:
                    gen_types, const_gens = parse_generic_params(child, src)
                    cfg_params = parse_config_params(child, src)
                    val_params = parse_value_params(child, src)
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
                        is_native=(child.kind == "NativeFnDecl"),
                    )
                    candidates.setdefault(name, []).append(cand)

    return CoreIndex(
        files=parsed,
        exported_operators=exported_ops,
        private_operators=private_ops,
        core_types=core_types,
        enum_types=enum_types,
        struct_types=struct_types,
        struct_fields=struct_fields,
        plain_fn_returns=plain_fn_returns,
        operator_returns=operator_returns,
        candidates=candidates,
    )


def candidate_matches_concrete(
    cand: CandidateSpec,
    call_phase: str,
    arg_types: tuple[str, ...],
    named_arg_types: dict[str, str],
    config_names: set[str],
    target_type: str | None,
) -> bool:
    if not cand.is_concrete:
        return False
    if call_phase == "const" and cand.phase != "const":
        return False

    # Target type check for `convert<Target>(...)`.
    if cand.op == "convert":
        if target_type is None or cand.return_type is None:
            return False
        if cand.return_type != target_type and cand.return_type != f"result<{target_type}, error>":
            return False

    # Check options / config arguments.
    param_types_by_name: dict[str, str] = {}
    for name, ty, _ in cand.config_params:
        param_types_by_name[name] = ty
    for name, ty, _ in cand.const_generic_params:
        param_types_by_name[name] = ty
    for p in cand.value_params:
        param_types_by_name[p.name] = p.type_str

    allowed_opts = set(param_types_by_name.keys())
    named_args = set(named_arg_types.keys())
    if not config_names.issubset(allowed_opts):
        return False
    if not named_args.issubset(allowed_opts):
        return False

    # Verify every named argument's type against its declared parameter type.
    for nname, nty in named_arg_types.items():
        expected_ty = param_types_by_name[nname]
        if nty in ("unknown", "...unknown"):
            return False
        if strip_nullable(nty) != strip_nullable(expected_ty):
            # Allow implied enum member (resolved to expected_ty) or null for nullable param.
            if not (nty == "null" and expected_ty.endswith("?")):
                return False

    supplied_opts = config_names | named_args
    for name, _, has_default in cand.config_params:
        if not has_default and name not in supplied_opts:
            return False
    for name, _, has_default in cand.const_generic_params:
        if not has_default and name not in supplied_opts:
            return False

    # Check positional value arguments against value params not supplied by name.
    positional_params = [p for p in cand.value_params if p.name not in named_args]
    if any(p.is_pack for p in positional_params):
        # Concrete pack parameter (e.g. `join(pieces: ...str)` or `all_(values: ...bool)`).
        pack_idx = next(i for i, p in enumerate(positional_params) if p.is_pack)
        if len(arg_types) < pack_idx:
            return False
        for i in range(pack_idx):
            if strip_nullable(arg_types[i]) != strip_nullable(positional_params[i].type_str):
                return False
        pack_param = positional_params[pack_idx]
        if pack_param.is_named_pack or pack_param.pack_element_type is None:
            return False
        elem_ty = strip_nullable(pack_param.pack_element_type)
        # Check for fixed-cardinality pack like `...list<str>{1}`.
        card_match = re.match(r"^(.+)\{(\d+)\}$", elem_ty)
        if card_match:
            elem_ty = card_match.group(1).strip()
            req_count = int(card_match.group(2))
            if len(arg_types) - pack_idx != req_count:
                return False
        for a in arg_types[pack_idx:]:
            if a == f"...{elem_ty}":
                continue
            if strip_nullable(a) != elem_ty:
                return False
        return True

    required_count = sum(1 for p in positional_params if not p.has_default)
    if len(arg_types) < required_count or len(arg_types) > len(positional_params):
        return False
    for given, expected in zip(arg_types, positional_params):
        if strip_nullable(given) != strip_nullable(expected.type_str):
            return False
    return True


def is_authorized_by_requires(
    op: str,
    arg_types: tuple[str, ...],
    target_type: str | None,
    required_ops: list[RequiredOp],
    body_generic_params: frozenset[str],
) -> bool:
    for req in required_ops:
        if req.op != op:
            continue
        req_text = " ".join(req.arg_types) + " " + (req.return_type or "")
        if not (type_identifiers(req_text) & body_generic_params):
            continue
        if len(req.arg_types) != len(arg_types):
            continue
        if all(strip_nullable(a) == strip_nullable(r) for a, r in zip(arg_types, req.arg_types)):
            if op == "convert" and target_type is not None and req.return_type is not None:
                if target_type != req.return_type:
                    continue
            return True
    return False


def format_generic_candidates(
    index: CoreIndex,
    op: str,
    call_phase: str,
    arg_types: tuple[str, ...],
    target_type: str | None,
) -> tuple[str, ...]:
    cands = index.candidates.get(op, [])
    generic_cands = [
        c
        for c in cands
        if not c.is_concrete and (call_phase != "const" or c.phase == "const")
    ]
    # Filter by target return type when checking `convert<Target>` if possible.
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
    # Filter by arity for non-pack candidates when possible.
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
    def __init__(
        self,
        index: CoreIndex,
        sf: SourceFileInfo,
        fn_decl: Node,
        check_switch_eq: bool,
    ) -> None:
        self.index = index
        self.sf = sf
        self.src = sf.source_bytes
        self.fn_decl = fn_decl
        self.check_switch_eq = check_switch_eq

        name, _exp, _impl, phase = decl_name_and_flags(fn_decl, self.src)
        self.fn_name = name
        self.phase = phase
        self.body_sig = decl_signature_header(fn_decl, self.src)
        self.generic_params, const_gens = parse_generic_params(fn_decl, self.src)
        self.required_ops = parse_positive_required_ops(fn_decl, self.src)
        self.return_type = parse_return_type(fn_decl, self.src)

        self.env: dict[str, str] = {}
        self.pack_key_vars: set[str] = set()
        self.fn_param_names: set[str] = set()

        for cname, cty, _ in const_gens:
            self.env[cname] = cty
        for cname, cty, _ in parse_config_params(fn_decl, self.src):
            self.env[cname] = cty
        for p in parse_value_params(fn_decl, self.src):
            self.env[p.name] = p.type_str
            if p.type_str.startswith("fn("):
                self.fn_param_names.add(p.name)

        self.findings: list[Finding] = []
        self.checked_calls: int = 0
        self.unresolved_calls: list[str] = []

    def audit(self) -> None:
        body = self.fn_decl.first_child("Block") or self.fn_decl.first_child("ArrowBody")
        if body is None:
            return
        if body.kind == "ArrowBody":
            for c in body.significant_children():
                if c.kind != "FatArrow":
                    self.visit_expr(c, expected_type=self.return_type)
        else:
            self.visit_block(body)

    def visit_block(self, block: Node, expected_type: str | None = None) -> str | None:
        saved_env = dict(self.env)
        saved_pack_keys = set(self.pack_key_vars)
        last_expr_ty: str | None = None
        try:
            stmts = [s for s in block.significant_children() if s.kind not in ("LBrace", "RBrace")]
            for idx, stmt in enumerate(stmts):
                is_last = idx == len(stmts) - 1
                if is_last and stmt.kind == "ExprStmt":
                    for c in stmt.significant_children():
                        last_expr_ty = self.visit_expr(c, expected_type=expected_type)
                else:
                    self.visit_stmt(stmt)
            return last_expr_ty
        finally:
            self.env = saved_env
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
                    elif name in INJECTED_CAPABILITY_TYPES:
                        self.env[name] = INJECTED_CAPABILITY_TYPES[name]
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
            for c in stmt.significant_children():
                if c.kind == "Block":
                    self.visit_block(c)
                elif c.kind != "KwWhen":
                    self.visit_expr(c, expected_type="bool")
        elif k == "LifecycleBlock":
            for c in stmt.significant_children():
                if c.kind == "Block":
                    self.visit_block(c)
        elif k == "Block":
            self.visit_block(stmt)
        else:
            # Expressions used directly as statements (e.g. IfExpr).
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
                explicit_ty = normalize_type(c.text(self.src))
                continue
            if c.kind == "Eq":
                after_eq = True
                continue
            if after_eq and init_node is None:
                init_node = c
                break
        inferred = self.visit_expr(init_node, expected_type=explicit_ty) if init_node else None
        if name:
            ty = explicit_ty or inferred
            if ty:
                self.env[name] = ty

    def visit_assign_stmt(self, stmt: Node) -> None:
        sig = stmt.significant_children()
        if len(sig) < 3:
            for c in sig:
                self.visit_expr(c)
            return
        lhs, op_tok, rhs = sig[0], sig[1], sig[2]
        lhs_ty = self.visit_expr(lhs)
        rhs_ty = self.visit_expr(rhs, expected_type=lhs_ty)
        op_txt = op_tok.text(self.src)
        if op_txt in COMPOUND_ASSIGN_TO_OPERATOR:
            op_name = COMPOUND_ASSIGN_TO_OPERATOR[op_txt]
            self.check_operator_call(
                node=stmt,
                op=op_name,
                arg_types=(lhs_ty or "unknown", rhs_ty or "unknown"),
                named_arg_types={},
                config_names=set(),
                target_type=None,
            )

    def visit_for_stmt(self, stmt: Node) -> None:
        sig = stmt.significant_children()
        # `for a in iterable { ... }` or `for k, v in iterable { ... }`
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

        iter_ty = self.visit_expr(iterable) if iterable is not None else None
        saved_env = dict(self.env)
        saved_pack_keys = set(self.pack_key_vars)
        try:
            self._bind_loop_vars(loop_vars, iterable, iter_ty)
            if block is not None:
                self.visit_block(block)
        finally:
            self.env = saved_env
            self.pack_key_vars = saved_pack_keys

    def _bind_loop_vars(self, loop_vars: list[str], iterable: Node | None, iter_ty: str | None) -> None:
        if not loop_vars:
            return
        if iterable is not None and iterable.kind == "RangeExpr":
            self.env[loop_vars[0]] = "i64"
            return
        if iterable is not None and iterable.kind == "CallExpr":
            callee = iterable.first_child("NameExpr")
            if callee is not None and callee.text(self.src) == "arg_keys":
                self.env[loop_vars[0]] = "str"
                self.pack_key_vars.add(loop_vars[0])
                return
        if iter_ty is None:
            return
        if iter_ty.startswith("..."):
            elem = iter_ty[3:].strip()
            elem = re.sub(r"\{\d+\}$", "", elem).strip()
            self.env[loop_vars[0]] = elem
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
        sel_ty = self.visit_expr(selector) if selector is not None else None

        if self.check_switch_eq and sel_ty is not None:
            base_sel = strip_nullable(sel_ty)
            if not (type_identifiers(base_sel) & self.generic_params):
                # CTRL-6: switch compares labels using `==` (`eq_`) of the selector's type.
                has_concrete_eq = any(
                    candidate_matches_concrete(
                        c,
                        self.phase,
                        (base_sel, base_sel),
                        {},
                        set(),
                        None,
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
                            operand_types=(base_sel, base_sel),
                            target_type=None,
                            generic_candidates=format_generic_candidates(
                                self.index, "eq_", self.phase, (base_sel, base_sel), None
                            ),
                            reason=(
                                f"under CTRL-6, `switch` on `{base_sel}` relies on `eq_({base_sel}, {base_sel})`, "
                                "which has no concrete core candidate and can be redirected by a program candidate"
                            ),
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

    def visit_expr(self, node: Node | None, expected_type: str | None = None) -> str | None:
        if node is None:
            return None
        k = node.kind
        if k == "Literal":
            return self._literal_type(node)
        if k == "NameExpr":
            name = node.text(self.src).strip()
            return self.env.get(name)
        if k == "ImpliedMember":
            return expected_type
        if k == "ParenExpr":
            for c in node.significant_children():
                if c.kind not in ("LParen", "RParen"):
                    return self.visit_expr(c, expected_type=expected_type)
            return None
        if k == "TypeOfExpr":
            for c in node.significant_children():
                if c.kind not in ("Ident", "LParen", "RParen"):
                    self.visit_expr(c)
            return "Type"
        if k == "UnaryExpr":
            return self._visit_unary(node, expected_type)
        if k == "BinaryExpr":
            return self._visit_binary(node)
        if k == "CallExpr":
            return self._visit_call(node)
        if k in ("TypedConstructor", "UndecidedConstructor"):
            return self._visit_typed_constructor(node)
        if k == "MemberExpr":
            return self._visit_member(node)
        if k == "IndexExpr":
            return self._visit_index(node)
        if k == "TupleExpr":
            elem_types: list[str] = []
            for c in node.significant_children():
                if c.kind not in ("LParen", "RParen", "Comma"):
                    t = self.visit_expr(c)
                    elem_types.append(t or "unknown")
            return f"tuple<{', '.join(elem_types)}>"
        if k == "SequenceExpr":
            for c in node.significant_children():
                if c.kind not in ("LBracket", "RBracket", "Comma"):
                    self.visit_expr(c)
            return expected_type
        if k == "RangeExpr":
            for c in node.significant_children():
                if c.kind != "RangeUntil":
                    self.visit_expr(c, expected_type="i64")
            return "range<i64>"
        if k == "IfExpr":
            return self._visit_if_expr(node, expected_type)
        if k == "Block":
            return self.visit_block(node, expected_type=expected_type) or expected_type
        if k == "ListComprehension":
            return self._visit_comprehension(node, expected_type)
        if k == "PackComprehension":
            return self._visit_comprehension(node, expected_type)
        if k == "PackKeyMembership":
            for c in node.significant_children():
                if c.kind not in ("Ident",):
                    self.visit_expr(c)
            return "bool"
        # Recurse conservatively over any other expression wrapper.
        for c in node.significant_children():
            self.visit_expr(c)
        return None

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
            txt = tok.text(self.src)
            if "T" in txt or " " in txt:
                return "datetime"
            if ":" in txt:
                return "time"
            return "date"
        return None

    def _visit_unary(self, node: Node, expected_type: str | None) -> str | None:
        sig = node.significant_children()
        if len(sig) < 2:
            return None
        op_tok, operand = sig[0], sig[1]
        op_txt = op_tok.text(self.src)
        # Numeric/tenor/duration literal with leading minus is parsed as UnaryExpr(Minus, Literal)
        # or neg_ on a value; check operator call in all cases except bare literal?
        # In HGL, `-1D` / `-count` / `-by` calls `neg_` on non-literal or literal. Wait:
        # for `-1`, HGL treats negative integer literals or `neg_(i64)` which is concrete anyway.
        operand_ty = self.visit_expr(operand, expected_type=expected_type)
        op_name = UNARY_SYMBOL_TO_OPERATOR.get(op_txt)
        if op_name is not None:
            self.check_operator_call(
                node=node,
                op=op_name,
                arg_types=(operand_ty or "unknown",),
                named_arg_types={},
                config_names=set(),
                target_type=None,
            )
        if op_txt == "!":
            return "bool"
        return operand_ty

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

    def _visit_binary(self, node: Node) -> str | None:
        sig = node.significant_children()
        if len(sig) < 3:
            for c in sig:
                self.visit_expr(c)
            return None
        lhs = sig[0]
        op_tok = sig[1]
        cfg_node: Node | None = None
        if len(sig) >= 4 and sig[2].kind == "OperatorConfig":
            cfg_node = sig[2]
            rhs = sig[3]
        else:
            rhs = sig[2]

        lhs_ty = self.visit_expr(lhs)
        rhs_ty = self.visit_expr(rhs, expected_type=lhs_ty)
        config_names = self._visit_operator_config(cfg_node)
        op_txt = op_tok.text(self.src)

        # Intrinsic null presence check (values/symbols.rs:303) — not an operator call.
        if op_txt in ("==", "!=") and not config_names and (
            self._is_written_null(lhs) or self._is_written_null(rhs)
        ):
            return "bool"

        # Intrinsic compile-time pack-key comparison (values/symbols.rs:297).
        if op_txt in ("==", "!=") and not config_names and (
            self._is_pack_key_expr(lhs) or self._is_pack_key_expr(rhs)
        ):
            return "bool"

        op_name = BINARY_SYMBOL_TO_OPERATOR.get(op_txt)
        if op_name is not None:
            self.check_operator_call(
                node=node,
                op=op_name,
                arg_types=(lhs_ty or "unknown", rhs_ty or "unknown"),
                named_arg_types={},
                config_names=config_names,
                target_type=None,
            )

        if op_txt in ("==", "!=", "<", "<=", ">", ">=", "&&", "||"):
            return "bool"
        if op_txt == "<=>":
            return "CmpResult"
        return self._infer_operator_return(op_name, (lhs_ty, rhs_ty))

    def _visit_operator_config(self, cfg_node: Node | None) -> set[str]:
        names: set[str] = set()
        if cfg_node is None:
            return names
        for arg in cfg_node.children_of("ConfigArg"):
            asig = arg.significant_children()
            if asig and asig[0].kind == "Ident":
                names.add(asig[0].text(self.src))
            for part in asig[2:]:
                self.visit_expr(part)
        return names

    def _visit_arg_list(
        self, arg_list: Node | None, expected_named: dict[str, str] | None = None
    ) -> tuple[list[str], dict[str, str]]:
        pos_types: list[str] = []
        named_arg_types: dict[str, str] = {}
        if arg_list is None:
            return pos_types, named_arg_types
        for child in arg_list.significant_children():
            if child.kind == "Arg":
                asig = child.significant_children()
                if len(asig) >= 3 and asig[0].kind == "Ident" and asig[1].kind == "Colon":
                    nname = asig[0].text(self.src)
                    exp_ty = expected_named.get(nname) if expected_named else None
                    nty = self.visit_expr(asig[2], expected_type=exp_ty)
                    named_arg_types[nname] = nty or "unknown"
                elif asig:
                    t = self.visit_expr(asig[0])
                    pos_types.append(t or "unknown")
            elif child.kind == "PackSpreadArg":
                asig = child.significant_children()
                expr = next((c for c in asig if c.kind != "Ellipsis"), None)
                t = self.visit_expr(expr)
                if t is None:
                    pos_types.append("...unknown")
                elif t.startswith("..."):
                    pos_types.append(t)
                else:
                    pos_types.append(f"...{t}")
        return pos_types, named_arg_types

    def _expected_named_param_types(self, op_name: str) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for cand in self.index.candidates.get(op_name, []):
            for name, ty, _ in cand.config_params:
                mapping.setdefault(name, ty)
            for name, ty, _ in cand.const_generic_params:
                mapping.setdefault(name, ty)
            for p in cand.value_params:
                mapping.setdefault(p.name, p.type_str)
        return mapping

    def _visit_call(self, node: Node) -> str | None:
        sig = node.significant_children()
        if not sig:
            return None
        callee = sig[0]
        cfg_node = node.first_child("OperatorConfig")
        arg_list = node.first_child("ArgList")

        callee_name = callee.text(self.src).strip() if callee.kind == "NameExpr" else ""
        config_names = self._visit_operator_config(cfg_node)
        expected_named = self._expected_named_param_types(callee_name) if callee_name else None
        pos_types, named_arg_types = self._visit_arg_list(arg_list, expected_named)

        if callee_name in self.index.struct_types:
            return callee_name
        if callee_name in self.fn_param_names:
            return self._fn_param_return_type(callee_name)
        if callee_name in self.index.exported_operators:
            self.check_operator_call(
                node=node,
                op=callee_name,
                arg_types=tuple(pos_types),
                named_arg_types=named_arg_types,
                config_names=config_names,
                target_type=None,
            )
            return self._infer_operator_return(callee_name, tuple(pos_types))
        if callee_name in self.index.private_operators:
            return self.index.operator_returns.get(callee_name)
        if callee_name == "is_ok":
            return "bool"
        if callee_name == "delta_value" and pos_types:
            return f"delta<{strip_nullable(pos_types[0])}>"
        if callee_name in self.index.plain_fn_returns:
            return self.index.plain_fn_returns[callee_name]
        return None

    def _visit_typed_constructor(self, node: Node) -> str | None:
        sig = node.significant_children()
        if not sig:
            return None
        name = sig[0].text(self.src).strip() if sig[0].kind == "Ident" else ""
        gen_args_node = node.first_child("GenericArgs")
        cfg_node = node.first_child("OperatorConfig")
        arg_list = node.first_child("ArgList")

        gen_args: list[str] = []
        if gen_args_node is not None:
            for c in gen_args_node.significant_children():
                if c.kind not in ("Lt", "Gt", "Comma"):
                    gen_args.append(normalize_type(c.text(self.src)))

        config_names = self._visit_operator_config(cfg_node)
        expected_named = self._expected_named_param_types(name) if name else None
        pos_types, named_arg_types = self._visit_arg_list(arg_list, expected_named)

        if name in self.index.struct_types:
            return f"{name}<{', '.join(gen_args)}>" if gen_args else name
        if name in self.index.exported_operators:
            target_ty = gen_args[0] if gen_args else None
            self.check_operator_call(
                node=node,
                op=name,
                arg_types=tuple(pos_types),
                named_arg_types=named_arg_types,
                config_names=config_names,
                target_type=target_ty,
            )
            if name == "convert" and target_ty is not None:
                return target_ty
            if name == "get" and target_ty is not None:
                return f"result<{target_ty}, error>"
            return self._infer_operator_return(name, tuple(pos_types))
        if name in self.index.private_operators:
            if name == "at_position" and gen_args:
                return gen_args[0]
            return self.index.operator_returns.get(name)
        if name in self.index.plain_fn_returns:
            return self.index.plain_fn_returns[name]
        return None

    def _visit_member(self, node: Node) -> str | None:
        sig = node.significant_children()
        if len(sig) < 3:
            return None
        base, _, field_tok = sig[0], sig[1], sig[2]
        field_name = field_tok.text(self.src)
        if base.kind == "NameExpr":
            bname = base.text(self.src).strip()
            if bname in self.index.enum_types:
                return bname
        base_ty = self.visit_expr(base)
        if base_ty is None:
            return None
        base_ty = strip_nullable(base_ty)
        # Delta properties (TYPE-16)
        delta_inner = unwrap_generic(base_ty, "delta")
        if delta_inner:
            inner = delta_inner[0]
            list_args = unwrap_generic(inner, "list")
            if list_args:
                elem = list_args[0]
                if field_name == "updated":
                    return f"dict<i64, delta<{elem}>>"
                if field_name == "removed":
                    return "set<i64>"
                if field_name == "size_modified":
                    return "i64?"
            dict_args = unwrap_generic(inner, "dict")
            if dict_args and len(dict_args) == 2:
                k, v = dict_args
                if field_name == "updated":
                    return f"dict<{k}, delta<{v}>>"
                if field_name == "removed":
                    return f"set<{k}>"
            set_args = unwrap_generic(inner, "set")
            if set_args:
                elem = set_args[0]
                if field_name in ("added", "removed"):
                    return f"set<{elem}>"
        res_args = unwrap_generic(base_ty, "result")
        if res_args and field_name == "value":
            return res_args[0]
        base_head = base_ty.split("<", 1)[0]
        if base_head in self.index.struct_fields:
            return self.index.struct_fields[base_head].get(field_name)
        return None

    def _visit_index(self, node: Node) -> str | None:
        sig = node.significant_children()
        if not sig:
            return None
        base_ty = self.visit_expr(sig[0])
        idx_expr = next(
            (c for c in sig[1:] if c.kind not in ("LBracket", "RBracket")), None
        )
        idx_val: int | None = None
        if idx_expr is not None:
            self.visit_expr(idx_expr)
            if idx_expr.kind == "Literal":
                txt = idx_expr.text(self.src).strip()
                if txt.isdigit():
                    idx_val = int(txt)
        if base_ty is None:
            return None
        if base_ty.startswith("..."):
            inner = base_ty[3:].strip()
            inner = re.sub(r"\{\d+\}$", "", inner).strip()
            return inner
        list_args = unwrap_generic(base_ty, "list")
        if list_args:
            return list_args[0]
        tuple_args = unwrap_generic(base_ty, "tuple")
        if tuple_args:
            if idx_val is not None and idx_val < len(tuple_args):
                return tuple_args[idx_val]
            return tuple_args[0]
        return None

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

    def _visit_if_expr(self, node: Node, expected_type: str | None) -> str | None:
        sig = node.significant_children()
        branch_ty: str | None = None
        narrow_vars: list[str] = []
        i = 0
        while i < len(sig):
            c = sig[i]
            if c.kind == "KwIf":
                narrow_vars = []
                if i + 1 < len(sig):
                    cond_node = sig[i + 1]
                    self.visit_expr(cond_node, expected_type="bool")
                    narrow_vars = self._non_null_narrowings(cond_node)
                i += 2
                continue
            if c.kind == "KwElse":
                narrow_vars = []
                i += 1
                continue
            saved_env = dict(self.env)
            try:
                for var in narrow_vars:
                    if var in self.env:
                        self.env[var] = strip_nullable(self.env[var])
                if c.kind == "Block":
                    t = self.visit_block(c, expected_type=expected_type)
                    if branch_ty is None:
                        branch_ty = t or expected_type
                elif c.kind == "IfExpr":
                    t = self._visit_if_expr(c, expected_type)
                    if branch_ty is None:
                        branch_ty = t
                else:
                    t = self.visit_expr(c, expected_type=expected_type)
                    if branch_ty is None:
                        branch_ty = t
            finally:
                self.env = saved_env
            i += 1
        return branch_ty

    def _visit_comprehension(self, node: Node, expected_type: str | None) -> str | None:
        # `[for i in 0..<N: expr]` or `{for arg in arg_keys(Ps): expr}`
        sig = node.significant_children()
        saved_env = dict(self.env)
        saved_pack_keys = set(self.pack_key_vars)
        try:
            loop_vars: list[str] = []
            iterable: Node | None = None
            seen_for = False
            seen_in = False
            seen_colon = False
            body_ty: str | None = None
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
                        iter_ty = self.visit_expr(iterable) if iterable else None
                        self._bind_loop_vars(loop_vars, iterable, iter_ty)
                    elif iterable is None:
                        iterable = c
                    continue
                if seen_colon:
                    body_ty = self.visit_expr(c)
            if node.kind == "PackComprehension" and body_ty:
                return f"...{body_ty}"
            return expected_type or (f"list<{body_ty}>" if body_ty else None)
        finally:
            self.env = saved_env
            self.pack_key_vars = saved_pack_keys

    def _fn_param_return_type(self, name: str) -> str | None:
        ty = self.env.get(name, "")
        if "->" in ty:
            return ty.split("->", 1)[1].strip()
        return None

    def _infer_operator_return(
        self, op: str | None, arg_types: tuple[str | None, ...]
    ) -> str | None:
        if op is None:
            return None
        for req in self.required_ops:
            if req.op == op and req.return_type is not None:
                return req.return_type
        ret = self.index.operator_returns.get(op)
        if ret and ret in self.index.core_types:
            return ret
        if op in ("add_", "sub_", "mul_", "div_", "floordiv_", "mod_"):
            non_none = [a for a in arg_types if a is not None]
            if len(non_none) == 2:
                for c in self.index.candidates.get(op, []):
                    if (
                        c.is_concrete
                        and len(c.value_params) == 2
                        and strip_nullable(c.value_params[0].type_str) == strip_nullable(non_none[0])
                        and strip_nullable(c.value_params[1].type_str) == strip_nullable(non_none[1])
                        and c.return_type is not None
                    ):
                        return c.return_type
            if non_none:
                return non_none[0]
        return ret

    def check_operator_call(
        self,
        node: Node,
        op: str,
        arg_types: tuple[str, ...],
        named_arg_types: dict[str, str],
        config_names: set[str],
        target_type: str | None,
    ) -> None:
        if op not in self.index.exported_operators:
            return
        self.checked_calls += 1

        # Combine positional and named value arguments for requires/reporting.
        effective_arg_types = arg_types
        if named_arg_types:
            value_param_names = {
                p.name
                for cand in self.index.candidates.get(op, [])
                for p in cand.value_params
                if not p.has_default
            }
            extra = tuple(
                nty for nname, nty in named_arg_types.items() if nname in value_param_names
            )
            if extra:
                effective_arg_types = arg_types + extra

        # 1. Intentional polymorphic dispatch authorized by the body's `requires` clause.
        if is_authorized_by_requires(
            op, effective_arg_types, target_type, self.required_ops, self.generic_params
        ):
            return

        if any(a in ("unknown", "...unknown") for a in effective_arg_types):
            line, col = self.sf.line_col(node.start)
            self.unresolved_calls.append(
                f"{self.sf.rel_path}:{line}:{col}: unresolved operand type(s) {effective_arg_types} for `{op}` in `{self.body_sig}`"
            )
            return

        # 2. Concrete core candidate present -> a program cannot outrank it (GEN-5 ambiguity).
        for cand in self.index.candidates.get(op, []):
            if candidate_matches_concrete(
                cand, self.phase, arg_types, named_arg_types, config_names, target_type
            ):
                return

        # 3. Otherwise, only generic core candidate(s) answer this call -> redirectable!
        line, col = self.sf.line_col(node.start)
        call_text = normalize_call_text(node.text(self.src))
        gen_cands = format_generic_candidates(
            self.index, op, self.phase, effective_arg_types, target_type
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
                reason=(
                    f"no concrete core candidate answers `{op}` for "
                    f"({', '.join(effective_arg_types)})"
                    + (f" -> {target_type}" if target_type else "")
                    + "; a concrete program candidate can outrank core's generic candidate under GEN-5"
                ),
            )
        )


def audit_core(
    core_dir: Path,
    hgl_bin: str,
    repo_root: Path | None = None,
    check_switch_eq: bool = False,
) -> tuple[CoreIndex, list[Finding], int, int, list[str]]:
    index = build_core_index(core_dir, hgl_bin, repo_root)
    all_findings: list[Finding] = []
    bodies_checked = 0
    calls_checked = 0
    unresolved: list[str] = []

    for sf in index.files:
        for child in sf.root.significant_children():
            if child.kind != "FnDecl":
                continue
            bodies_checked += 1
            auditor = BodyAuditor(index, sf, child, check_switch_eq=check_switch_eq)
            auditor.audit()
            all_findings.extend(auditor.findings)
            calls_checked += auditor.checked_calls
            unresolved.extend(auditor.unresolved_calls)

    all_findings.sort(key=lambda f: (f.file, f.line, f.col, f.operator, f.call))
    return index, all_findings, bodies_checked, calls_checked, unresolved


def synthesize_probe_for_finding(index: CoreIndex, finding: Finding) -> str | None:
    """Build a minimal program declaring a concrete candidate that outranks core's generic one."""
    if finding.kind != "operator_call":
        return None
    op = finding.operator
    if any(
        a.startswith("...") or not (type_identifiers(a) <= (index.core_types | BUILTIN_TYPE_CONSTRUCTORS))
        for a in finding.operand_types
    ):
        return None

    # Find matching operator declaration parameters / return type.
    if op == "convert" and finding.target_type is not None and len(finding.operand_types) == 1:
        src_ty = strip_nullable(finding.operand_types[0])
        ret_ty = finding.target_type
        ret_expr = dummy_value_for_type(ret_ty)
        if ret_expr is None:
            return None
        return (
            "module probe_redirect_check\n"
            f"impl const fn convert(value: {src_ty}) -> {ret_ty} => {ret_expr}\n"
        )

    if op in ("eq_", "ne_", "lt_", "le_", "gt_", "ge_") and len(finding.operand_types) == 2:
        lhs_ty = strip_nullable(finding.operand_types[0])
        rhs_ty = strip_nullable(finding.operand_types[1])
        return (
            "module probe_redirect_check\n"
            f"impl const fn {op}(lhs: {lhs_ty}, rhs: {rhs_ty}) -> bool => false\n"
        )

    if op == "compare_" and len(finding.operand_types) == 2:
        lhs_ty = strip_nullable(finding.operand_types[0])
        rhs_ty = strip_nullable(finding.operand_types[1])
        return (
            "module probe_redirect_check\n"
            f"impl const fn compare_(lhs: {lhs_ty}, rhs: {rhs_ty}) -> CmpResult => CmpResult.equivalent\n"
        )

    if op == "put" and len(finding.operand_types) == 3 and finding.operand_types[0] == "GlobalState":
        val_ty = strip_nullable(finding.operand_types[2])
        return (
            "module probe_redirect_check\n"
            f"impl const fn put(store: GlobalState, const key: str, value: {val_ty}) {{}}\n"
        )

    if op == "format" and len(finding.operand_types) == 2:
        arg_ty = strip_nullable(finding.operand_types[1])
        return (
            "module probe_redirect_check\n"
            "impl const fn format<...Ks>{\n"
            '    const not_valid: str = "<not valid>",\n'
            '    const ticked: str = "*",\n'
            f"}}(const fmt_str: str, args: ...{arg_ty}{{1}}, kwargs: ...{{Ks}}) -> str => \"\"\n"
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

    Returns (accepted_without_errors, diagnostics).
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


def main(argv: list[str] | None = None) -> int:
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
            repo_root=repo_root,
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


if __name__ == "__main__":
    sys.exit(main())
