# Runtime conformance

Each named HGL test describes an observable runtime rule. The same source,
stimulus and expected result apply to every backend. Build fixtures from
ordinary HGL and the public operations of the mandatory core. Core operator
semantics have their own [core conformance tests](../core_conformance/README.md).

## Reading a case

Start with the documentation comment immediately above a test, then read
its assertion. In a dense trace each column is one simulation step:
`_` means silence, a repeated value means a new publication, and `null`
means a published null. An invalidation is an action on an endpoint.
A subscriber can wake for that action even though the endpoint has no
value to forward.

A separate probe input lets a test inspect an endpoint on an idle cycle.
To observe which cycles woke a subscriber, have the subscriber publish a
marker and leave the probe out of its subscriptions.

## Where to start

| Runtime behavior | Example |
| --- | --- |
| Validity, silence and invalidation | [Scalar endpoint observers](scalar_endpoints.hgl) |
| Notifications and admission | [Input activity](input_activity.hgl) and [handler order](handler_order.hgl) |
| Fan-in and logical time | [Graph cycles](graph_cycles.hgl) |
| Node lifetime and shared state | [Run lifecycle](run_lifecycle.hgl) and [run-wide store](run_store.hgl) |
| Lifted values, fields and collection updates | [Lifted inputs](lifted_inputs.hgl) and [collection ticks](collection_ticks.hgl) |
| Window readiness, a value leaving a window of a duration, what arrived and what left, and a window recorded and replayed | [Window ticks](window_ticks.hgl) |
| Branch selection and failure propagation | [Conditional graphs](conditional_graphs.hgl) and [captured failures](captured_failures.hgl) |
| Wakes and source suspension | [Scheduling](scheduled_wakes.hgl) and [source timing](source_timing.hgl) |
| What a reader of a reference observes, and what wakes a node holding one | [References](reference_ticks.hgl) |
| Type queries | [Cold node and graph metadata](type_queries.hgl) |
| A type pack among type arguments | [Pack expansion](pack_expansion.hgl) |
| Source rejections | [Collection children](rejections/collection_children.hgl), [references](rejections/references.hgl), [generic instances](rejections/generic_instances.hgl), [scheduled wakes](rejections/scheduled_wakes.hgl), [window reads](rejections/window_reads.hgl), [a test's value code](rejections/test_value_code.hgl), [delta constructors](rejections/delta_constructors.hgl) and [the run's configuration and the store's keys](rejections/run_configuration.hgl), [format strings](rejections/formatting.hgl), [collection conversion](rejections/structural_conversion.hgl), [enum conversion](rejections/enum_conversion.hgl), [type values](rejections/type_values.hgl), [numeric constants](rejections/numeric_constants.hgl), [duration remainder](rejections/duration_remainder.hgl), [comparison defaults](rejections/comparison_defaults.hgl) and [pack expansion](rejections/pack_expansion.hgl) |

## Writing a case

Use an HGL `/** ... */` documentation comment attached to each named test.
Its first sentence states the observable rule. Explain a fixture or a
deliberate gap in the input when that helps a reader predict the outcome.
End the comment with `Rules:` and `Status:` sections, each with its
contents on the next line indented four spaces (DOC-11).

- `Rules:` lists the applicable core or language rule IDs, separated by commas.
- `Status:` is `agreed` or `proposed`. If a case depends on a proposed
  profile, use `proposed` and name that dependency in the comment.

The module and test name identify the case. A documentation tool can use
the attached comment and the HGL assertion together. Keep the literal
expected trace in the test so a change to a tick is visible in review.
When existing backend tests describe the same observable behavior, choose
one small example that distinguishes it.

A source rejection is a declaration of the `conformance.rejections` module,
in `rejections/`. The language's `# expect-error(category, "code")`
annotation stands alone on the line before the rejected one (TST-12), and
the documentation comment is attached to the declaration. `hgl test`
matches the rejection; other commands read the annotation as a comment
(TST-14).

## Running the cases

From the core checkout, give the runner this checkout's core sources and
the conformance module. For example, with the hgraph target installed:

```sh
hgl check hgl tests/conformance
hgl test hgl tests/conformance --target hgraph
```

To run one case with its fixtures available, keep both source roots and add
`--test conformance::a_diamond_settles_before_its_join_runs`.

Report the core revision, compiler, backend and counts of cases passed,
failed and not run. A missing target capability leaves the expectation
in place. A backend failure can be narrowed down in its owning project;
compiler and transpiler regression tests belong with the affected code.
