# Core contracts

Status: agreed index. The [foundation](foundation.md) and the 19 contracts
below define core. A sentence that begins with the word "Proposed" stays
proposed. Each contract's status names what `hgl/` does not declare yet;
those declarations are still owed.

| Contract | Rules | Subject |
| --- | --- | --- |
| [Numeric operators](numeric-operators.md) | NUM-1 to NUM-14 | Numeric domains, operator options, division and comparison of numbers, `abs` and `sqrt` |
| [Scalar operators](scalar-operators.md) | OPS-1 to OPS-16 | Operators of the other scalar types, of structs and tuples part by part, the comparison outcome, conversion |
| [Temporal arithmetic](temporal-arithmetic.md) | TADD-1 to TADD-3 | Addition and subtraction of temporal values with an `invalid` policy |
| [Value-function lifting](value-function-lifting.md) | LIFT-1 to LIFT-23 | What a value function lifted onto temporal inputs observes |
| [Temporal endpoints](temporal-endpoints.md) | END-1 to END-11 | Publication, validity, deltas, windows, references, `null_sink` |
| [Filters of errors and nulls](value-filters.md) | FILT-1 to FILT-6 | `ok_value`, `err_value`, `not_null` |
| [Capabilities](capabilities.md) | CAP-1 to CAP-9 | Clock, logger, scheduler, alarm, global store, run configuration, buffer pool |
| [List operations](list-operations.md) | LIST-1 to LIST-3 | `append` and `extend` |
| [Collection operations](collection-operations.md) | COLL-1 to COLL-11 | `len`, `has`, `remove`, `in_`, `make_set_`, `make_dict_`, `+` and `-` of collections |
| [Indexing and members](indexing-and-members.md) | IDX-1 to IDX-10 | `getitem_`, `getattr_`, `setitem_`, `setattr_`, `slice` |
| [Compound assignment](compound-assignment.md) | ASG-1 to ASG-7 | `+=` and the other compound identities |
| [Mapping and reduction](mapping.md) | MAP-1 to MAP-12, RED-1 to RED-9, SET-1 to SET-3 | `map`, `reduce`, `keys`, `difference` |
| [Output](output.md) | OUT-1, OUT-2 | `write` |
| [Formatting](formatting.md) | FMT-1 to FMT-9 | Format strings and `format` |
| [Diagnostics](diagnostics.md) | DBG-1 to DBG-9 | `debug_print` |
| [Tenors and calendars](tenor-operations.md) | TEN-1 to TEN-12 | A tenor's operators, calendars, rolling rules, month ends and weekdays |
| [Execution](execution.md) | CRUN-1 to CRUN-8 | A run: its configuration, cycles, end and output |
| [Services and outside events](services.md) | CSVC-1 to CSVC-47 | Arrivals on a channel, its status, fed-back values, requests and responses, what is published, native adaptors |
| [Testing and eval](testing-and-eval.md) | CONF-1 to CONF-4, CEVAL-1 to CEVAL-6 | The conformance packs, `eval`, `replay`, `record` |

## Without a contract

Core has no rules for these yet ([execution](execution.md)):

- a stop a node asks for;
- observers of a run.
