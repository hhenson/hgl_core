# HGL core

The mandatory API and runtime contract for HGL. Core owns its declarations,
portable implementations, required native support, and language and runtime
conformance.

- [Foundation charter](spec/foundation.md)
- [Contract index](spec/minimal-api.md)
- [Numeric operators and policies](spec/numeric-operators.md)
- [Scalar operators and conversion](spec/scalar-operators.md)
- [Temporal addition and subtraction](spec/temporal-arithmetic.md)
- [Value-function lifting observations](spec/value-function-lifting.md)
- [Scalar temporal endpoints](spec/temporal-endpoints.md)
- [Filters of errors and nulls](spec/value-filters.md)
- [Capabilities](spec/capabilities.md)
- [List operations](spec/list-operations.md)
- [Collection operations](spec/collection-operations.md)
- [Indexing and members](spec/indexing-and-members.md)
- [Compound assignment](spec/compound-assignment.md)
- [Mapping and reduction](spec/mapping.md)
- [Output](spec/output.md)
- [Formatting](spec/formatting.md)
- [Diagnostics](spec/diagnostics.md)
- [Tenors and calendars](spec/tenor-operations.md)
- [Execution](spec/execution.md)
- [Services and outside events](spec/services.md)
- [Testing and eval contract](spec/testing-and-eval.md)
- [Language specification](https://github.com/hhenson/hgl_spec)
- [Open decisions](https://github.com/hhenson/hgl_core/issues)

## Resources

| Path | Purpose |
| --- | --- |
| `spec/` | Rules, examples/APIs, and useful diagrams |
| `explanations/` | Justification added only when needed |
| `hgl/native/` | Runtime native declarations in HGL |
| `hgl/core/` | Core HGL bodies and required native implementation parts |
| `native/<target>/` | Target source only where a native implementation requires it |
| `tests/conformance/` | Shared language and runtime packs, fixtures, and expected results |
| `tests/core_conformance/` | Tests that core's own code conforms to core's contract; test code only |
| `scripts/` | Core validation checks, baselines, and self-tests; not part of core |

[The conformance package](tests/conformance/README.md) has a language pack for
compilers and a runtime pack for engines, with HGL programs and tick traces.
`hgl/core/core.hgl` is the mandatory module, `core`: the comparison outcome,
the option enums, the run's named times and the symbol operators, with HGL
wrappers for commutative
pairs in reverse operand order.
Generic temporal candidates handle same-type addition/subtraction with an
explicit `invalid` input policy (OPS-9).
`hgl/native/scalar_operators.hgl` holds the remaining native scalar candidates,
each declaring the options it uses. `hgl/native/capabilities.hgl` holds the
capability types, the run's configuration among them, logging,
scheduling, and the global store's candidates,
`hgl/native/endpoints.hgl` the endpoint operations,
`hgl/native/lists.hgl` the operations that give a list more entries, and
`hgl/native/tenors.hgl` a tenor's arithmetic, order, and text.
`hgl/core/collections.hgl` has `make_set_` and `make_dict_`, the calls a
set and a dictionary written with connections are, as HGL.
`hgl/core/slices.hgl` has `slice`, which `x[a:b:c]` calls, and
`hgl/native/slices.hgl` the natives it is written with.
`hgl/core/filters.hgl` has `ok_value`, `err_value` and `not_null`, as HGL.
`hgl/core/calendar.hgl` has the calendar and rolling-rule operators and, as
HGL, the candidates that move a date by a tenor.
Providers implement only those native declarations. `replay` and `record`,
which an eval's run is wired with, are HGL in `hgl/core/core.hgl`. [Core conformance tests](https://github.com/hhenson/hgl_core/blob/main/tests/core_conformance/README.md) cover
scalar wrappers, identity arithmetic, list operations and tenors.
[Running the packs](tests/conformance/README.md#running-the-packs) says how the
shared cases are run.

## Validation

Initialize the pinned language specification with
`git submodule update --init spec/hgl_spec`.

Run `python3 -B scripts/check_conformance.py` to validate every conformance
case and generate [the rule-to-case map](tests/conformance/rule-map.json). CI
runs `python3 -B scripts/check_conformance.py --check` and rejects unknown rule
IDs, invalid metadata, misplaced cases, and a stale map. Run its regression
suite with `python3 -B scripts/test_check_conformance.py`.

Run `python3 scripts/check_rule_heads.py` to require the specification's
(WRITE-3) `- **ID.**` rule-head form throughout `spec/`. The check and its tests
are kept byte for byte with `scripts/check_rule_heads.py` and
`scripts/test_check_rule_heads.py` in hgl_spec. These copies are from commit
`6a94caf90e89ebff173083505326878421f0db98`; their SHA-256 values are
`754f907e0b53e54ce3bea253dd714be8ffbedb1734bc1dc5e006da14e5358478` and
`7b54787cc0c3c4869bdefd58413bf2dfd24d8b609fa69f3e62d025e9634f594e`.
Run the tests with `python3 scripts/test_check_rule_heads.py`.

Run `python3 -B scripts/check_spec_accepted.py` (with `hgl` on `PATH` or
`--hgl`) to compile each `hgl` fence immediately labelled `Accepted` in
`spec/*.md`, and each fence whose first line is `module` under any other label,
separately and against this checkout's `hgl/`. A module fence with an
`# expect-error` line states a deliberate rejection and stays out. The checker wraps
fragments in modules and maps compiler diagnostics back to their specification
lines. `scripts/spec_accepted_fragments.json` supplies the scope stated by an
expression or statement example and individually records compiler prerequisites
as exact source-located diagnostics. Entries key fences by page and ordinal;
diagnostic and excluded lines are relative to the fence's first content line, so
edits outside a fence need no manifest update. A stale entry, changed location
or code, or unexpected additional diagnostic fails the check. An unsupported
fragment can also exclude its pending operation from a second compilation of
the supported remainder. Run its regression
suite with `python3 -B scripts/test_check_spec_accepted.py`.

Run `python3 scripts/check_core_bodies.py` (with `hgl` on `PATH` or `--hgl`) to
audit core HGL bodies in `hgl/`, and the `expect` conditions, defaults and
constant values of its declarations, for exported-operator calls that a concrete
program candidate can redirect under GEN-5 (`scripts/known_redirectable_calls.json`
tracks pre-existing sites under #203; pass `--no-baseline` for the full list and
`--check-switch-eq` for CTRL-6 `switch` checks). Run
`python3 scripts/test_check_core_bodies.py` for the checker's regression suite.

Run `python3 -B scripts/check_case_names.py HEAD...` (or `--pulls` for every
fetched `refs/pull/N/head`) before a batch opens and at Ready of a case pull
request. It needs only git. It fails when two heads, or a head and what has
landed on `origin/main` since its merge base, add one top-level name to one
module under `tests/`, which the compiler rejects as `name.duplicate` once both
land. Run `python3 -B scripts/test_check_case_names.py` for its tests.
