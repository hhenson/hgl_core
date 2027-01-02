# Core conformance tests

These HGL cases check that core's own code conforms to core's contract: its
operators, its portable bodies and its eval harness. They are test code only.
They form a module of their own, `core_conformance`, so that they use core as a
program does; nothing of them ships, and no program imports them. A struct or
a candidate declared here is a fixture of a test, never part of core: core's
source is `hgl/`.

| Part | What it checks |
| --- | --- |
| `scalar_operator_wrappers` | Operand order, numeric precision, tolerance options, special values, text repeated a count and `bytes` joined |
| `bytes_in_blocks` | `contiguous`, `is_contiguous`, also read in wiring, `+=` of a `bytes` on `var` and `state`, and equality, ordering, dictionary keys and set members for multi-piece `bytes` |
| `tolerance_in_values` | Module of its own (`core_conformance.tolerance_in_values`), with structs of its own: `==` and `!=` with `abs` or `rel` of lists, tuples, sets, dictionaries, structs, `T?` and `result`, nested, with a part that has its own `compare_`, a tolerance that is refused, and lifted |
| `null_comparison_is_closed` | Core's presence checks with program-defined comparisons for a nullable and a nullable dictionary: nullable text and deltas, tuple arithmetic, value mapping, value and live reduction, `not_null` and a sum under `invalid: .identity` |
| `absolute_value` | `abs` of the three types, their least values, signed zero, NaN and infinity, beside the option `abs`, lifted, and for a program's type |
| `square_root` | `sqrt` of numbers, rounding, special values, repeated ticks and a program's candidate |
| `numeric_constants` | Folded numeric constants against required constants and node evaluation, including special values and failures. Mixed arithmetic above 2^53 rounds the result alone. |
| `read_identities` | Exported `getitem_` and `getattr_` identities with test-local value, temporal, lifted, failure, and growing-list cases |
| `duration_remainder` | Remainder of two durations, signs, identity, least duration and `zero` policies |
| `scalar_ordering` | Unsigned octet order, text code points, Boolean order, signed durations and OPS-12 comparison defaults |
| `parent_order` | Field order, different structs and generic arguments, nested parents, a program's comparison for the parent, OPS-12's defaults for abstract structs, and equality by fieldwise comparison for concrete structs |
| `collection_work` | Growing collections over 64 steps. `scripts/check_collection_work.py` counts visits and key writes in a temporary copy of core. |
| `struct_order` | Inherited fields, generic and empty structs, list and unordered fields, and program-defined comparisons in collections |
| `collection_order` | `<=>` and the comparisons OPS-12 derives from it for lists of any size, tuples, concrete structs, sets and dictionaries: written operands, NaN, parts with an order of their own, dictionary values that count by `==`, parts with no order, and lifted |
| `identity_arithmetic` | Addition and subtraction under the identity policy, overflow when negating the minimum `i64`, null operands, `atomic` operands, ordinary lifting and generic candidates. The compiler checks the graph that adds two structs with a list field. It neither checks nor runs its `no-run` trace (hgl_core#747). |
| `lists` | Append, extend, independence of an earlier list value, and an index outside a list |
| `slices` | `slice` of a `str`, a `bytes`, a list and a program's type: against Python's slices, ends and steps at the limits of an `i64`, a step of 0, each `closed`, joined `bytes`, and what the lifted call waits for and publishes |
| `collection_operations` | `len` of lists, fixed lists, sets, dictionaries, `str` and `bytes`, `has` of dictionaries and sets, `remove` on places and node `state`, and lifted `has` and `len` |
| `collection_membership` | `in_` of a list, a set, a dictionary by key and by entry: hits, misses, empty collections, signed zero and NaN, a tuple as an entry or a key, null values, a value that takes no null in a list whose entries do, and lifted |
| `collection_construction` | `make_set_` and `make_dict_` called by name with values and lifted over connections |
| `collection_arithmetic` | Collection arithmetic in its own module: `+` of lists, of a list and an entry, of sets, of a set and a member and of dictionaries, `-` of sets, of a set and a member and of dictionaries, their compound forms, lifted, under `.identity` (including when one operand loses its value), and in a reduction. Which value a sum of sets holds for a key by part is in `examples.keys_by_part` of [the specification](../../spec/collection-operations.md), not run yet (hgl-compiler#3966). |
| `tuple_arithmetic` | Module of its own (`core_conformance.tuple_arithmetic`), with test-scoped operators for its own structs: `+`, `-`, `*`, `/`, `//`, `%` and unary `-` of a tuple part by part, one value for every part, nested tuples, collection and null parts, a program's own candidates, compound forms, and lifted |
| `join` | Separator configuration in the list and positional-pack forms |
| `mapping` | Fixed-size and keyed mapping, callback arguments and lifetimes, fixed-size reduction and growing ordered folds |
| `member_effects` | The lines that the members of a `map` and the steps of an ordered `reduce` print, in `run_output.json` |
| `key_sets` | `keys` of ordinary dictionaries and connections, including membership ticks and switched references; `difference` of ordinary sets and connections, including constants beside a connection, first publication, invalid and withdrawn inputs, and simultaneous changes. The compiler checks the key-by-part retention fixtures and neither checks nor runs their `no-run` traces until core's compiler pin includes key-by-part hgraph support (hgl-compiler#4573) and SET-3 codegen (hgl-compiler#1338). |
| `value_mapping` | `map` in value code: each collection, whole arguments, the key or position, each join, given `keys`, null members, a function that fails, and the graph form beside it |
| `reduction_members` | Composite tree zeros with and without positions. The compiler checks the graph fixtures for partial members and growing-list gaps. It neither checks nor runs their `no-run` traces (hgl-compiler#1605 and #2587). |
| `value_reduction` | `reduce` in value code: each collection and form, no member with and without `zero`, the laws given, sets united, and a combiner that fails |
| `dense_traces` | Empty frames, leading and trailing silence, and recording through the last publication |
| `recorded_ticks` | Absolute recording times for published nullable deltas, replay at the start, and the failure of `eval` for a key before it. |
| `record_eval` | Empty recordings and retention of earlier recorded deltas |
| `conversions` | Rounding, scalar text and number conversions, enum names and numbers, and conversion failures |
| `number_bytes` | Conversions between `i64` and `bytes` for sizes 1 to 8, byte orders, signedness, multi-piece `bytes`, lifted calls, `ByteOrder` conversions and failure messages |
| `time_text` | Dates, datetimes, civil datetimes and durations to text and back, text that is none, a civil or zoned datetime to its date, a count of units to a `datetime`, and lifted calls |
| `type_values` | Canonical type text, identity, cold defaults and ordinary Type fields |
| `formatting` | Direct formatting and the formatting reference examples |
| `structural_conversion` | Collection text, component conversions and iteration order |
| `nullable_result_text` | The text of a nullable, an `error` and a result, alone and as parts, and the `convert(T) -> str` requirement over them |
| `output` | Output to each process stream and publications from a writing handler |
| `null_sink` | A passive nullable input |
| `diagnostics` | Value-code diagnostic bytes, explicit marks, wall time, handler publications, the graph and trigger forms' sampling, validity and marks, and lines written during wiring or at start |
| `tenors` | Tenor arithmetic, text, calendar extension and rolling rules |
| `month_ends` | `end_of_month` of a date and of both types with a time in it, both ends of the range, and lifted |
| `weekdays` | `day_of_week` of a date and of the three types with a time in it, the numbers of `DayOfWeek`, lifted, and for a program's type |
| `format_value_candidate_text` | Isolated module (`core_conformance.format_value_candidate_text`) checking collection text, delta text and value diagnostics with competing `format` candidates for a program-owned type: one for a `Marked` argument that contains it and one for its delta |
| `dictionary_get_always_present` | Isolated module (`core_conformance.dictionary_get_always_present`) checking a dictionary's read with a fallback with a test-scoped two-argument `get(dict<BookKey, i64>, BookKey)` giving 99 for every key |
| `keys_always_empty` | Isolated module (`core_conformance.keys_always_empty`) checking `make_set_`, by name and lifted, with a test-scoped `keys(dict<Quote, bool>)` giving the empty set |
| `set_has_always_absent` | Isolated module (`core_conformance.set_has_always_absent`) checking `in_` of a set, by name and lifted, with a test-scoped `has(set<TradingDay>, TradingDay)` returning false |
| `remove_does_nothing` | Isolated module (`core_conformance.remove_does_nothing`) checking `-` of sets and dictionaries, and lifted `-` of sets, with test-scoped `remove` candidates that take nothing out |
| `store_put_does_nothing` | Isolated module (`core_conformance.store_put_does_nothing`) checking an eval's recording with a module-level `put` of a recording of its own enum that writes nothing |
| `logging_names` | Isolated module (`core_conformance.logging_names`) checking that a module can declare its own `log` beside `log_message` |
| `window_conversion` | A window made of a stream by `convert`: each place it is given, ticks and durations, equal values and nulls, whole structs, tuples and collections, a list with a gap, an optional field, and a branch's and a child's start |
| `value_filters` | `ok_value`, `err_value` and `not_null`: what each drops, a value kept through a drop, a withdrawn input, a null inside a success, errors of another type and vacant list positions. The nullable list trace is a `no-run` example (hgl-compiler#2587). |
| `zoned_datetimes` | A duration added to a zoned datetime, equality and comparison by instant and zone or as UTC, both ends of the instant range, an elapsed hour across London's repeated hour, and a skipped local time |

Run `hgl test hgl tests/core_conformance --target hgraph --test-path tests/core_conformance`
from the core checkout with that target installed; omitting `--test-path` also
runs core documentation examples (TST-14, SDOC-9) and counts them with the
suite. Shared runtime observations live in
[the conformance suite](../conformance/README.md).

A test cannot read the process streams, so a trace assertion in the output
and diagnostic cases observes the publications. Their lines are compared
outside the program: [`run_output.json`](run_output.json) maps a case's full
name to the exact lines it writes to stdout and to stderr, in order, and an
empty list to no output. It also covers runtime cases. A pair of lines in
an inner list may appear in either order within that cycle, and
`{"holds": [...]}` is one line that holds each text, for a log record. There
a list is one text joined from its items, in which `{"line": N}` is the
stream's earlier line N, counted from 1. With the hgraph
SDK set as for `hgl test`, run

```sh
python3 -B scripts/check_run_output.py --hgl HGL
```

It builds the listed cases, runs each alone through the target's test
executable and compares its streams: an exact line byte for byte, a `holds`
line by its texts. Its own tests are
`python3 -B scripts/test_check_run_output.py`. A line that differs by run has
an entry only where `holds` can check it. The wall-clock year of
`debug_print_uses_explicit_marks_and_wall_time` has none.
