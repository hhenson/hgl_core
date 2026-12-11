# Core foundation

Date: 2026-11-01. Status: CORE-1 through CORE-10 are agreed. Core is defined
by this charter and the contracts the [contract index](minimal-api.md) lists.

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
