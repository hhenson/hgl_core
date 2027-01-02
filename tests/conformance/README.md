# Conformance

Core's shared executable cases form one test-only package of two packs, run and
reported apart. Build fixtures from ordinary HGL and the public operations of
the mandatory core. Core operator semantics have their own
[core conformance tests](../core_conformance/README.md).

| Pack | Validates | Modules | Directories |
| --- | --- | --- | --- |
| `conformance.language` | A compiler | `conformance.language.accepted`, `conformance.language.rejected`, and per-program fixture modules | `language/accepted/`, `language/rejected/`, and `language/{accepted,rejected}/programs/<id>/` |
| `conformance.runtime` | An engine | `conformance.runtime` | `runtime/` |
| `conformance.runtime`, real-time tier | Host-clock behaviour | `conformance.runtime.realtime` | `runtime/realtime/` |

The language pack holds source a compiler must reject, with its catalogued
code, and accepted programs whose result is fixed before any run. The runtime
pack holds the observable behaviour of a run, written as `eval` traces. Its
real-time tier holds integration tests for what only a run by the host clock
shows. Production artifacts ship none of these modules.

## Sorting a case

| The case | Pack and module |
| --- | --- |
| A declaration under `# expect-error(category, "code")` | Language, `conformance.language.rejected` |
| A `test` with no `eval` and no `run`, whose result is fixed before any run | Language, `conformance.language.accepted` |
| A `test` that holds an `eval` | `conformance.runtime` |
| An `integration_test` (TST-17); only it may hold a `run` | Runtime, `conformance.runtime.realtime` |

Read this table from the top: a rejected declaration stays in
`language/rejected/` even when its rejected source holds an `eval` or `run`.
The compiler rejects that source before any run. A call that no candidate of a
core operator takes is such a rejection too: it stays in `language/rejected/`,
and `tests/core_conformance/` holds no `# expect-error`. The coverage gates
enforce the full rule:

- `language/accepted/` holds neither `eval` nor `run`.
- Under `language/rejected/`, an `eval` or `run` may stand only in a
  declaration that holds `# expect-error`.
- `runtime/` holds no `# expect-error`.

A type, the candidate selected, an instance and a constant's value are results
fixed before any run. A case's full name identifies its pack, for example
`conformance.runtime::a_diamond_settles_before_its_join_runs`.

One allowance keeps shared fixtures in one source definition (CONF-2): tests
without `eval` stay in the runtime pack beside traces whose declarations they
share. These are the five in `runtime/fallible_reads.hgl`, the one in
`runtime/nested_scalar_guards.hgl`, `field_types_and_order`,
`abstract_parent_fields`, `a_struct_with_no_field_runs_no_pass`,
`whole_struct_is_held_once` and `explicit_struct_read_sees_assigned_place` in
`runtime/struct_iteration.hgl`, and
`generic_specializations_use_one_list_type` in `runtime/unbounded_lists.hgl`,
`same_place_copyout`, `same_root_nested_places` and
`list_bool_element_mutation` in `runtime/var_places.hgl`, and `typed_value`,
`listed_value` and `named_value` in `runtime/member_reads.hgl`.
A coverage report lists these allowances rather than hiding them in the
language count.

### Multi-module language programs

When a language-pack case tests imports, visibility, or named module parts
across files, place one complete program per directory under:

- `language/accepted/programs/<id>/` when the whole program must pass
  `hgl check` (no `# expect-error`);
- `language/rejected/programs/<id>/` when the program has at least one
  `# expect-error` owner, including mixed programs that keep a surviving
  ordinary `test` alongside an annotated rejection.

Each program keeps its own module roots, named parts, file-local imports, and
source paths, and must work from its own root with core. Every fixture module
and all its parts belong to one program (single source per shared provider,
CONF-2) and cannot reuse a fixed pack module name. Documented ordinary `test`
declarations map to `language_accepted` and documented `# expect-error` owners
map to `language_rejected` using their actual `module::declaration` name;
providers contribute zero cases. The placement gates still hold: no
`# expect-error` in `accepted/programs/`, at least one `# expect-error` owner
per `rejected/programs/<id>/`, no `eval` or `run` in `accepted/programs/` or
outside a rejected declaration in `rejected/programs/` (including surviving
tests in a mixed program), and no `integration_test` outside
`runtime/realtime/`. Two-pack reporting and the opt-in real-time tier are
unchanged.

## Reading a runtime case

Start with the documentation comment immediately above a test, then read its
assertion. In a dense trace each column is one simulation step: `_` means
silence, a repeated value means a new publication, and `null` means a published
null. An invalidation is an action on an endpoint. A subscriber can wake for
that action even though the endpoint has no value to forward.

A separate probe input lets a test inspect an endpoint on an idle cycle. To
observe which cycles woke a subscriber, have the subscriber publish a marker
and leave the probe out of its subscriptions.

## Where to start

| Pack or behavior | Example |
| --- | --- |
| Accepted generic resolution | [Generic resolution](language/accepted/generic_resolution.hgl) |
| Generic requirements | [Categories and null stripping](language/accepted/imprints.hgl), [bindings](language/accepted/spindles.hgl), [candidate selection](language/accepted/foliation.hgl) and [declaration rejections](language/rejected/casting.hgl), and [options a requirement names, and a `requires` that does not match its body](language/rejected/programs/requirement_options/options.hgl) |
| Candidate specificity and declared-order binding | [List components](language/accepted/parcels.hgl), [named arguments](language/accepted/stations.hgl), [candidate admission](language/accepted/crossings.hgl), [crossed specificity](language/rejected/routes.hgl), [ref marks](language/rejected/lamps.hgl), [argument mismatch](language/rejected/shelves.hgl) and [no surviving candidate](language/rejected/badges.hgl) |
| Operator identity and signatures | [Public names and defaults](language/accepted/labels.hgl), [generic value defaults](language/accepted/tiles.hgl), [prelude and pack candidates](language/accepted/gauge.hgl), [public requirements](language/accepted/dispatch.hgl) and [call rejections](language/rejected/dispatch.hgl) |
| Multi-module operator identity and visibility | [Test-local identity](language/accepted/programs/bindery/register.hgl), [cross-module candidates](language/accepted/programs/slips/counter.hgl), [part-local imports](language/rejected/programs/booth/east.hgl), [a part name used twice](language/rejected/programs/shared_part/second.hgl), [a second unnamed file](language/rejected/programs/second_unnamed/second.hgl), [private operators](language/rejected/programs/press/press.hgl) and [plain function vs operator](language/rejected/programs/bell/bell.hgl) |
| Names, modules and defaults | [Declaration scope](language/accepted/declaration_scope.hgl), [inherited defaults](language/accepted/inherited_defaults.hgl), [default scope](language/accepted/default_scope.hgl), [prelude names](language/accepted/prelude_names.hgl), [type identity](language/accepted/programs/type_identity/reader.hgl), [imported defaults](language/accepted/programs/default_closure/reader.hgl), [duplicate names](language/rejected/duplicate_names.hgl), [test scope](language/rejected/test_scope.hgl), [default rejections](language/rejected/default_scope.hgl), [nominal types](language/rejected/programs/nominal_types/reader.hgl) and [non-prelude names](language/rejected/programs/prelude_only/reader.hgl) |
| A module's error-code registry (ERR-16) | [A declared code at run time](runtime/error_codes.hgl), [accepted codes](language/accepted/error_codes.hgl), [imported codes](language/accepted/programs/imported_codes/desk.hgl), [rejections](language/rejected/error_codes.hgl), [a second block](language/rejected/programs/second_block/yard.hgl) and [an imported code declared again](language/rejected/programs/redeclared_code/desk.hgl) |
| Recorded operator laws | [Multi-domain and law predicates](language/accepted/ballot.hgl), [explicit grouping](language/accepted/ledger.hgl), [missing-domain negation](language/accepted/bundles.hgl), [law defaults and forwarding](language/accepted/law_defaults.hgl), [unmet law calls](language/rejected/counts.hgl) and [law admission and declaration-site rejections](language/rejected/law_defaults.hgl) |
| Generic references and projections | [Single-arrival ref trace](runtime/generic_references.hgl), [ref binding rejections](language/rejected/generic_references.hgl) and [projection rejections](language/rejected/projections.hgl) |
| What a generic body is judged for where declared and in each instance (GEN-7's entries) | [Accepted instances](language/accepted/generic_instances.hgl), [rejections](language/rejected/generic_instances.hgl) and [instance traces](runtime/generic_instances.hgl) |
| Requested and written generic results | [Place-first named arguments](language/accepted/balance.hgl), [written nullable and error projection](language/accepted/envelope.hgl), [requires-bound nullable places](language/accepted/tokens.hgl), [declared-order mismatch](language/rejected/balance.hgl), [unresolved membership](language/rejected/quota.hgl) and [written vs operator output rejections](language/rejected/gauges.hgl) |
| Source rejections | [Collection children](language/rejected/collection_children.hgl), [references](language/rejected/references.hgl), [generic instances](language/rejected/generic_instances.hgl), [scheduled wakes](language/rejected/scheduled_wakes.hgl), [window reads](language/rejected/window_reads.hgl), [a test's value code](language/rejected/test_value_code.hgl), [delta constructors](language/rejected/delta_constructors.hgl), [run configuration and store keys](language/rejected/run_configuration.hgl), [run placement](language/rejected/run_placement.hgl), [format strings](language/rejected/formatting.hgl), [collection conversion](language/rejected/structural_conversion.hgl), [enum conversion](language/rejected/enum_conversion.hgl), [integer and bytes conversion](language/rejected/number_bytes_conversion.hgl), [conversion to a datetime](language/rejected/time_conversion.hgl), [type values](language/rejected/type_values.hgl), [numeric constants](language/rejected/numeric_constants.hgl), [duration remainder](language/rejected/duration_remainder.hgl), [`+` and `-` of collections](language/rejected/collection_arithmetic.hgl), [`has`, `in_` and `remove` of collections](language/rejected/collection_operations.hgl), [operators of tuples](language/rejected/tuple_arithmetic.hgl), [`abs` of a tenor](language/rejected/absolute_value.hgl), [`sqrt` of a duration](language/rejected/square_root.hgl), [the weekday of a time](language/rejected/weekdays.hgl), [the month end of a time and of a zoned datetime](language/rejected/month_ends.hgl), [members of a date](language/rejected/date_properties.hgl), [comparison defaults](language/rejected/comparison_defaults.hgl), [literal forms](language/rejected/literal_forms.hgl), [lexical literals](language/rejected/lexical_literals.hgl), [text blocks](language/rejected/text_blocks.hgl), [an unclosed string](language/rejected/unclosed_string.hgl), [an unclosed text block](language/rejected/unclosed_text_block.hgl), [an unclosed comment](language/rejected/unclosed_comment.hgl), [declaration names](language/rejected/declaration_names.hgl), [field type names](language/rejected/field_type_names.hgl), [function parameters](language/rejected/function_parameters.hgl), [configuration parameters](language/rejected/configuration_parameters.hgl), [property clauses](language/rejected/property_clauses.hgl), [requirement operands](language/rejected/requirement_operands.hgl), [endpoint escapes](language/rejected/endpoint_escapes.hgl), [source layout](language/rejected/source_layout.hgl), [line-break forms](language/rejected/line_breaks_mixed.hgl) and [characters that begin no token](language/rejected/stray_characters.hgl) |
| Validity, silence and invalidation | [Scalar endpoint observers](runtime/scalar_endpoints.hgl) |
| Services | [Declarations](language/accepted/services.hgl), [qualified names](language/accepted/programs/service_alias/), [rejections](language/rejected/services.hgl), [requests](runtime/service_requests.hgl), [subscriptions](runtime/service_windows.hgl), [channels](runtime/service_channels.hgl) and [publication](runtime/service_publish.hgl) |
| Notifications and admission | [Input activity](runtime/input_activity.hgl), [handler order](runtime/handler_order.hgl), [header selectors and guards](runtime/header_selectors.hgl) and [unguarded reads](language/rejected/payload_guards.hgl) |
| What a node writes to and reads of its own result (TIME-7, TIME-9) | [Traces](runtime/own_result.hgl) and [rejections](language/rejected/own_result.hgl) |
| What of its own result a node may invalidate (END-4, END-11) | [Traces of one field](runtime/partial_invalidation.hgl) and [rejections](language/rejected/invalidation.hgl) |
| A connection given as an abstract struct (TIME-9a) | [Traces](runtime/abstract_connections.hgl) and [rejections](language/rejected/abstract_connections.hgl) |
| The nullable of a struct and its children | [Traces](runtime/nullable_children.hgl) |
| The first child of a selection, and a store set before a run | [Starting reads](runtime/starting_reads.hgl) |
| Where a capability stands | [Rejections](language/rejected/capabilities.hgl) |
| Fan-in and logical time | [Graph cycles](runtime/graph_cycles.hgl) |
| Node lifetime and shared state | [Run lifecycle](runtime/run_lifecycle.hgl), [run-wide store](runtime/run_store.hgl) and [store access in wiring and at child start](runtime/selected_child_store.hgl) |
| Lifted values, fields and collection updates | [Lifted inputs](runtime/lifted_inputs.hgl) and [collection ticks](runtime/collection_ticks.hgl) |
| Window readiness, a value leaving a window of a duration, what arrived and what left, and a window recorded and replayed | [Window ticks](runtime/window_ticks.hgl) |
| Branch selection and failure propagation | [Conditional graphs](runtime/conditional_graphs.hgl) and [captured failures](runtime/captured_failures.hgl) |
| Unused results and sinks | [Graph membership](runtime/unused_nodes.hgl) and [process stream checks](../core_conformance/README.md) |
| Wakes and source suspension | [Scheduling](runtime/scheduled_wakes.hgl), [the warning of a dropped wake](runtime/dropped_wakes.hgl) and [source timing](runtime/source_timing.hgl) |
| What a reader of a reference observes, and what wakes a node holding one | [References](runtime/reference_ticks.hgl) |
| Text and octet reads | [Positions and bounds](language/accepted/element_reads.hgl), [ticks and joins](runtime/element_reads.hgl) |
| Date and clock properties | [Values](language/accepted/date_properties.hgl), [ticks](runtime/date_properties.hgl) and [rejections](language/rejected/date_properties.hgl) |
| Type queries | [Cold node and graph metadata](runtime/type_queries.hgl) |

## Byte-exact sources

A few language-pack files hold line-break forms, a byte order mark or a form
feed, the bytes LEX-15 and LEX-16 speak of: `line_breaks_*.hgl`, `bom_start.hgl`
and `stray_characters.hgl`. `.gitattributes` marks them `-text` so git keeps
their bytes. Edit them with a tool that does not rewrite line breaks. The
harness reads files as UTF-8 text, so a source that is not well-formed UTF-8
has no case here.

## Writing a case

Use an HGL `/** ... */` documentation comment attached to each named test or
rejected declaration. Its first sentence states the rule. Explain a fixture or
a deliberate gap in the input when that helps a reader predict the outcome. End
the comment with `Rules:` and `Status:` sections, each with its contents on the
next line indented four spaces (DOC-11).

- `Rules:` lists the applicable core or language rule IDs, separated by commas.
- `Status:` is `agreed` or `proposed`. A case that names a wholly proposed rule
  is `proposed`. For an agreed or mixed rule, use `proposed` when the asserted
  sentence, profile, or diagnostic code is proposed and name that dependency in
  the comment.

The `Rules:` and `Status:` sections are the whole record of what a case covers.
From them the check generates the rule-to-case map, which is not committed:

```sh
python3 -B scripts/check_conformance.py --map -
```

The map lists every rule's cases in the language accepted/rejected, runtime,
real-time, and core suites separately, with rules named nowhere and runtime
tests without `eval` or `run`. `--map PATH` writes it to a file. CI runs the
check with `--check`. The check reads the pinned language specification from
`spec/hgl_spec`.

The module and case name identify the case. A documentation tool can use the
attached comment and the HGL declaration together. Keep the literal expected
trace in a runtime test so a change to a tick is visible in review. When
existing backend tests describe the same observable behavior, choose one small
example that distinguishes it.

A source rejection is a declaration of `conformance.language.rejected` (or an
annotated declaration in `language/rejected/programs/<id>/`). The
language's `# expect-error(category, "code")` annotation stands alone on the
line before the rejected one (TST-12); when the rejected line is the first line
of a documented declaration, the annotation stands before the documentation
comment. The documentation comment is attached to the declaration. `hgl test` matches the rejection; other commands
read the annotation as a comment (TST-14).

A `use` line takes no documentation comment (SDOC-1). A rejected `use` keeps
its first sentence and its `Rules:` and `Status:` sections (DOC-11) in ordinary
`#` comments, written before its annotation (TST-12).

An annotation on a file's `module` line makes the whole file one rejection case
(TST-18), such as a second file with a part name (UNIT-1). It is named
`module::module@LINE`, and its sentence, `Rules:` and `Status:` stand in `#`
comments as for a `use`. No item of that file is a case of its own, so put the
surviving source in another file of the program.

## Running the packs

From the core checkout, use a compiler that supplies the matching core
revision. Pass only the pack's test root: adding `hgl` would also select core
documentation examples (TST-14, SDOC-9). Replace `NAME` with the target's name:

```sh
# A compiler: the language pack.
hgl check tests/conformance/language/accepted
hgl test  tests/conformance/language --target NAME

# An engine: the runtime pack.
hgl check tests/conformance/runtime
hgl test  tests/conformance/runtime --target NAME
```

The runtime pack's check includes the real-time tier's files. Its normal test
command runs every `eval` case and none of the tier's integration tests
(TST-17), so the normal check never waits on the host clock.

The release tests keep the packs apart too: the steps
`conformance-rejections` and `conformance-language-cpp` run the language pack
and `conformance-runtime-cpp` the runtime pack, whose compiler input includes
the real-time tier's files.

To run one runtime case, pass only the runtime pack's root and add
`--test conformance.runtime::a_diamond_settles_before_its_join_runs`.

To run a pack against this checkout's own `hgl/` for a change that no compiler
holds yet, pass `hgl` as a root as well and select the pack's cases with
`--test-path` so core documentation examples (TST-14, SDOC-9) stay out of the
totals:

```sh
hgl test hgl tests/conformance/language --target NAME --test-path tests/conformance/language
hgl test hgl tests/conformance/runtime  --target NAME --test-path tests/conformance/runtime
```

A case states the agreed code, also where the pinned compiler gives another.
`scripts/compiler_exceptions.json` lists each such rejection with the code the
pinned compiler gives and the issue that ends it. The release steps put the
listed codes into a copy of `hgl/` and `tests/` and run the packs there, as
`python3 -B scripts/compiler_exceptions.py DIR` writes it to a new directory. A
command after `DIR` runs in the copy. Each step's last count says how many of
its passes are known exceptions. An entry that no longer holds fails its case:
take it off the list. A plain `hgl test` in the checkout reads no list and
reports these cases as failed.

## Real-time tier

`runtime/realtime/` holds the module `conformance.runtime.realtime`. Each case
is an `integration_test` with an `@timeout` and one `run` or more. No other
case of either pack is an integration test, and no ordinary `test` belongs to
this tier. What a simulation can show stays in the runtime pack; the tier is
only for a rule that speaks of the host clock, outside events or an adaptor.

Run the tier only when asked for, through its path-gated integration step
(`conformance-realtime` in `tests.toml`) or directly:

```sh
hgl test tests/conformance/runtime/realtime --target NAME --integration-only
```

The step also compares what each case writes with
[`run_output.json`](runtime/realtime/run_output.json), such as the warning of a
dropped wake, which a case cannot read. Every case of the tier is listed there.
To do the same by hand, run `scripts/check_run_output.py` with
`--expectations tests/conformance/runtime/realtime/run_output.json`.

A case asserts only what holds on a slow host:

- Allowed: values and their order; a count where the program ends itself;
  "not sooner than" against the trace's own instants; a count between two
  bounds where the configuration's end cuts the run.
- Not allowed: "not later than", an exact instant, or a count that depends on
  how late a cycle ran. A case that fails on a loaded host is a defect of the
  case; fix its assertion rather than lengthening its timeout.

A run is 2s or shorter and the whole tier stays under a minute.

Report the pack, core revision, compiler and, for the runtime pack, engine,
with that pack's counts of cases passed, failed and not run. Never add the two
packs' counts together. Report the tier on its own line, with the host:

```text
real-time tier: N passed, F failed, K not run
```

If it was not run, report `real-time tier: not run`. Never add its counts to
the runtime pack's `eval` counts. A conformance claim for an engine says which.
A missing target capability leaves the expectation in place. An engine failure
can be narrowed down in its owning project; compiler and transpiler regression
tests belong with the affected code.
