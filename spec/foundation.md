# Core foundation

Date: 2026-11-01. Status: CORE-1 through CORE-10 are agreed. CORE-11 is
proposed. Core is defined by this charter and the contracts the
[contract index](minimal-api.md) lists.

## Agreed

- **CORE-1.** Purpose. Specify the minimum API and runtime behavior required
  to support HGL. A target implements this contract independently of its layout.
- **CORE-2.** Interfaces. Distinguish operations available to HGL code from the
  facilities required of a compiler/runtime adapter. Native declarations state
  that boundary explicitly.
- **CORE-3.** Ownership. Core owns its API specification, HGL declarations and
  bodies, required native implementation, and all runtime conformance
  expectations. The language specification owns syntax and runtime concepts.
- **CORE-4.** Tests. Share runtime conformance cases and expected observations.
  Target adapters supply missing host access without rewriting expectations.
  Ordinary tests accompany implementation code.
- **CORE-5.** Resources. Specifications contain rules, example code/APIs, and
  diagrams. Add explanations only as needed. Code comprises HGL native
  declarations, core bodies, required native implementation, and tests.
- **CORE-6.** Closure. Core and its conformance runs require no optional library.
  A selected native provider is part of core's declared implementation closure.
- **CORE-7.** Independence. Core stands alone with the
  [language specification](https://github.com/hhenson/hgl_spec). Rules require
  no historical implementation or experiment record. Keep writing terse.
- **CORE-8.** Decisions. Track open questions and pending decisions in issues,
  outside specification and explanation documents.
- **CORE-9.** Scope. Core holds four kinds of operation: the identity a
  syntax form binds; an operation on the language's own types or on the run
  that cannot be written in HGL over the rest of core; what `eval` wires;
  and the basic operations, basic mathematics among them, whether or not
  one needs a native. Which operations are basic, the owner agrees case by
  case. By default core holds every native declaration, in `hgl/native/`.
  An operation beyond those kinds belongs to the standard library, which by
  default requires no native: it is HGL over core only. A native of the
  standard library is an exception, for behaviour that is truly not core's,
  advanced mathematics for example: proposed with its reason and agreed
  with the owner case by case. What core exported when this rule was
  agreed, 2026-12-11, stays in core, those exports written in HGL over core
  included.
- **CORE-10.** Value functions first. A `const fn` (FN-1) that temporal code
  reaches by lifting (core's LIFT rules) is the preferred implementation,
  chosen where possible. An operation that controls no activation, keeps no
  state between invocations and needs no `start` or `stop` is a candidate
  for one. A `const fn`
  nests inside other value functions and any code can call it; it has no
  knowledge of the graph. The preference does not apply to graph-style
  temporal operations. Owner, 2026-12-11.

  ```hgl
  const fn midpoint(a: f64, b: f64) -> f64 => (a + b) / 2.0
  ```

  `midpoint(1.0, 3.0)` is `2.0` in any value function. In composition,
  `midpoint(bid, ask)` over two temporal inputs is lifted: once both are
  valid, it publishes when either input does (LIFT-2, LIFT-4). A running total keeps state between invocations, so it
  cannot be a `const fn`.

## Proposed

- **CORE-11.** Closed calls. No declaration outside core changes what a
  call in a core body selects, but for the candidate the body's `requires`
  asks for (way 4). A call is closed in one of four ways:
  1. It calls a function. A function has one body and no candidates.
  2. It calls a private operator of core. No other module names it.
  3. It calls an exported operator whose candidate is fixed by its
     operand types and setting. A concrete core candidate taking the
     operands as written admits no more specific candidate (GEN-5).
     The ownership rule (hgl_spec#708) also closes a core operator
     call whose signature contains only core-owned types. A library
     can implement an operator it declares or for a type it declares.
     Applications and other modules count with their project. Tests
     follow the same rule.
  4. It calls an exported operator that the body's `requires` states. The
     body asks for the candidate the instance selects, a program's
     included.

  Brackets on a list, a dictionary, a tuple, a `str`, a `bytes` or a
  window, and a dot on a struct, are the language's and need none of the
  four ways. A read or an admitted assignment binds core's candidate
  whatever a program declares, but for a read of a hook's child, which
  calls none (GEN-19c). A program's candidate of `getitem_` or `setitem_`
  for one of those six types, or of `getattr_` or `setattr_` for a struct,
  rejects where declared (GEN-19d; GEN-19, condition 6; GEN-20, condition 4).
  A read through a `T?` or a `result` of one of those is closed in the same way,
  by brackets or `getitem_` called by name (`maybe[0]` and
  `getitem_(maybe, 0)` for a `list<i64>?`), and by a dot or `getattr_`
  written with a constant name: it reads the `T`, a candidate whose first
  parameter's type is a type parameter alone
  (`impl const fn getitem_<C>(container: C, key: i64)`) is none for it,
  and a candidate declared outside core of `getitem_` for the `T?` or
  `result` of one of the six, or of `getattr_` for that
  of a struct, an `error` or a native type, rejects where declared
  (GEN-19e, conditions 1 and 4-6). An assignment through a place that
  holds the `T?` of a list, dictionary, tuple or struct is closed in the
  same way: it is the assignment into the `T`, by brackets, by a dot, or
  by `setitem_` or `setattr_` called by name, and no program's candidate is asked
  (GEN-20g, condition 1). A `result` is not assigned through: the
  assignment rejects (GEN-20g, condition 5).

  A generic body that needs core's own result of an exported operator,
  over types that can include a program-owned type, can admit a program's
  candidate. It calls a private function that holds the implementation. Core's
  candidate of the operator stays for programs and gives what the function
  gives: a candidate written in HGL is the call of the function, and a
  native candidate has beside it a private native function of its
  signature and contract.

  ```hgl
  native impl const fn get<K, T>(store: dict<K, T>, key: K) -> result<T, error>
  native const fn _dict_get<K, T>(store: dict<K, T>, key: K) -> result<T, error>

  impl const fn get<K, T>(store: dict<K, T>, key: K, fallback: T) -> T {
      let found: result<T, error> = _dict_get(store, key)
      if is_ok(found) { return found.value }
      return fallback
  }
  ```

  `hgl check --open-calls hgl` reports calls the compiler classifies as
  open or undecided. The gate fails on either finding.
