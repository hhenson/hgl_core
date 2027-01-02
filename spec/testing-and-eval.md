# Core testing and eval

Status: CONF-1 through CONF-4 and CEVAL-1 through CEVAL-6 are agreed, but
for CEVAL-2's sentence that begins "Proposed:". The examples write traces
as the language's TST-5 to TST-9 say.

## Agreed

- **CONF-1.** Core owns the conformance expectations and their shared executable
  cases, as one test-only package of two packs. The language pack validates a
  compiler: source it must reject, each with its catalogued code, and accepted
  programs whose result is fixed before any run (a type, the candidate selected,
  an instance, a constant's value). The runtime pack validates an engine: the
  observable behaviour of a run, written as `eval` traces. Each pack is run and
  reported apart. The runtime pack has a real-time tier: integration tests (the
  language's TST-17) for what only a run by the host clock shows. The tier is
  run only when asked for and reported on a line of its own, and the result of
  the pack's `eval` cases does not depend on it.
- **CONF-2.** Conformance uses core and its declared native providers, with no
  optional library. Shared fixtures have one source definition.
- **CONF-3.** Each pack's cases form test-only modules assembled from parts:
  `conformance.language.accepted` and `conformance.language.rejected` for the
  language pack, `conformance.runtime` for the runtime pack, except where a
  language-pack test requires multiple modules or module parts; each such
  program keeps its own module roots, named parts, file-local imports, and
  source paths under `language/accepted/programs/<id>/` or
  `language/rejected/programs/<id>/`, with each fixture module and all its
  parts owned by one program. An accepted case
  of the language pack holds no `eval` and no `run`; a rejected case may hold
  one, since its source is rejected before any run. The runtime pack's
  real-time tier is the module `conformance.runtime.realtime`; each of its
  cases is an integration test that holds a `run`, and no other case of either
  pack is an integration test. Production artifacts ship none of these modules.
- **CONF-4.** Tests of core's own code remain distinct from portable
  conformance. Target adapters may supply host observations, never new expected
  results. Compiler internals are tested in their implementation project. A test
  of how one compiler reaches a result (its analyser, the text it emits, a
  selection the language does not fix) is in neither pack.
- **CEVAL-1.** Eval is a [run](execution.md) of an entry it generates
  (CRUN-1): core's `replay` wired to each temporal input of the target, and
  the target's result as the entry's. It binds const arguments once for the
  run as ordinary values. The run is a simulation under the eval's
  configuration (the language's TST-8). Where it leaves out every field,
  the run is from the earliest start until nothing is scheduled (CRUN-2).
  Imports and overloads cannot replace `replay` or `record`.
  FN-3 applies to `replay`. Calls of the same type share an endpoint
  when their entire lists of timed deltas are identical, including
  any recorded error context (ERR-4).
  The [replay cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/one_field.hgl)
  compare errors from separate captures in one run. The original
  nodes differ, and the failures can occur at the same time or at
  different times. Two errors of one capture keep their original times,
  whether or not they name the same node.
- **CEVAL-2.** Each temporal input of type T has a replay list, a
  `list<tuple<datetime, delta<T>>>` of its present publications. Each tuple
  holds the absolute evaluation time and the publication's delta. Times
  strictly increase within a list and are not before the run's start.
  An absolute input time before the start fails when `eval` executes,
  even for a literal key and start (TST-7).
  Proposed: the execution code is `trace.before_start`.
  Eval derives all times from the run's start, and reads a dense trace's
  positions and placeholders as the language's TST-6 does (its steps are
  CRUN-3's). A placeholder adds no replay entry, so no scheduled event and
  no run bound (CRUN-2). An empty replay schedules no work. A `signal` input has no delta for a tuple to hold (the
  language's TYPE-16). Its replay list is a `bool`'s, holding `true` at
  the time of each `true` of its trace (TST-5). The run's entry (CEVAL-1)
  connects the signal to that replay: it ticks at each of those times and
  reads nothing of what is published (TYPE-12). A trace with no `true`
  gives an empty list.
- **CEVAL-3.** Replay publishes each scalar entry at its timestamp, including
  repeated values. Silent slots publish nothing. Replay applies collection
  entries under their shape's publication rules. Each entry of a window's
  trace gives it one arrival at the recorded time. Its own count or age
  takes each value out (END-9). This reproduces the contents of a
  window that starts empty and changes only by those arrivals and
  its own exits. The trace omits invalidations (END-4) and samples
  (END-9). If the reader samples the window as a value arrives, the
  trace omits that arrival too.
- **CEVAL-4.** On a fresh run the recording starts empty. For each tick
  of its input that has a delta, `record` adds a tuple of the evaluation
  time and an independently retained delta. It reads the delta where a
  `result` is taken (END-3). A window that ticks without a delta adds
  no tuple. A parent that ticks with an empty delta adds one (ERR-14).
  Later writes leave earlier tuples intact. At stop it puts the
  recording in the store under its key, an empty one included.
- **CEVAL-5.** Each eval is a fresh run with independent node state, store
  and recording. Its value is the run's output (CRUN-8), written dense
  under TST-6.
- **CEVAL-6.** A failed run or a missing recording makes eval fail. The run
  still stops what started (CRUN-6), and eval reports the failure even if
  the recorder captured earlier ticks. A run that stops with an empty
  recording yields `[]`. A program cannot write the recording: its key is
  the run's (CRUN-8).

## Eval wiring

```mermaid
flowchart LR
    A[Typed input traces] --> B[Core replay]
    B --> C[Target function]
    C --> D[Core record]
    D --> E[The run's output and comparison]
```

The [language specification](https://github.com/hhenson/hgl_spec/blob/main/spec/language/tests-and-eval.md)
owns source checking, trace notation, and harness comparison.

## Eval examples

These illustrations follow CEVAL-1 to CEVAL-6.

### Scalar input and output

Replay feeds `copy_tick`. Record captures its own publications.

```hgl
module examples.eval_scalar

fn copy_tick(value: i64) -> i64 {
    when { return value }
}

test scalar_trace {
    assert eval copy_tick(value: [7, _, 7]) == [7, _, 7]
}
```

### Repeated scalar replay

Eval wires replay to `count_publications` and records the counter's output.

```hgl
module examples.replay_ticks

fn count_publications(value: i64) -> i64 {
    state count: i64 = 0
    when {
        count += 1
        return count
    }
}

test replay_preserves_equal_ticks {
    assert eval count_publications(value: [7, _, 7, 7]) ==
        [1, _, 2, 3]
}
```

| Cycle | Replay tick to `value` | `count_publications` output tick |
| --- | --- | --- |
| `t1` | `7` | `1` |
| `t2` | `_` | `_` |
| `t3` | `7` | `2` |
| `t4` | `7` | `3` |

Appending `_` gives the same replay. It schedules no work at `t5`.

The [core fixture](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/scalar_eval.hgl)
checks the recorded counter trace.

### Multiple inputs and const configuration

`left` and `right` each have replay. `factor` is one scalar for the run.

```hgl
module examples.eval_configured

fn scaled_sum(left: i64, right: i64, const factor: i64) -> i64 {
    when { return (left + right) * factor }
}

test shared_input_ticks {
    assert eval scaled_sum(
                left: [2, _, 5, 7],
                right: [_, 3, _, 4],
                factor: 2) == [_, 10, 16, 22]
}
```

| Cycle | `left` tick | `right` tick | Recorded output |
| --- | --- | --- | --- |
| `t1` | `2` | `_` | `_` while `right` is invalid |
| `t2` | `_` | `3` | `10` using retained `left = 2` |
| `t3` | `5` | `_` | `16` using retained `right = 3` |
| `t4` | `7` | `4` | `22` using both new values |

Both inputs publish at `t4`. Dependency order gives `scaled_sum` both new
values when it evaluates once that cycle (TIME-2).

Call an ordinary value helper directly for an all-scalar test.

```hgl
module examples.test_value_helper

const fn twice_value(value: i64) -> i64 => value * 2

test scalar_value {
    assert twice_value(7) == 14
}
```

### Scalar and collection replay

Eval wires separate replay sources to `enabled` and `members`, then records
the output of `relay_members`. This example uses a set's delta (the
language's TYPE-16).

```hgl
module examples.eval_mixed_replay

fn relay_members(enabled: bool, members: set<i64>) -> set<i64> {
    when {
        if enabled && modified(members) {
            return delta_value(members)
        }
    }
}

test mixed_replay {
    assert eval relay_members(
                enabled: [true, _, true],
                members: [
                    _,
                    delta<set<i64>>(added: {1, 2}),
                    _,
                    delta<set<i64>>(added: {3,}, removed: {1,})
                ]) == [
        _,
        delta<set<i64>>(added: {1, 2}),
        _,
        delta<set<i64>>(added: {3,}, removed: {1,})
    ]
}
```

`t1` is run start. Each following slot advances one engine step. The replay
entries carry the corresponding absolute times.

| Input | Replay entries |
| --- | --- |
| `enabled` | `(t1, true)`, `(t3, true)` |
| `members` | `(t2, add {1, 2})`, `(t4, add {3}, remove {1})` |

| Cycle | `enabled` tick | `members` tick | Retained `members` | Recorded output |
| --- | --- | --- | --- | --- |
| `t1` | `true` | `_` | Invalid | `_` |
| `t2` | `_` | Add `{1, 2}` | `{1, 2}` | Add `{1, 2}` |
| `t3` | `true` | `_` | `{1, 2}` | `_` |
| `t4` | `_` | Add `{3}`, remove `{1}` | `{2, 3}` | Add `{3}`, remove `{1}` |

At `t3` the repeated `true` wakes `relay_members`, which stays silent
because `members` has no delta. At `t4` it uses the retained `true`.
Both replay sources are exhausted after `t4`. The
[core fixture](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/mixed_eval.hgl)
checks the recorded output.

### Signal input

Eval connects `tick` to a `bool` replay (CEVAL-2).

```hgl
module examples.eval_signal

fn gated(tick: signal, x: i64) -> i64 {
    when modified(tick) {
        return x
    }
}

test signal_trace {
    assert eval gated(tick: [_, true, true], x: [1, 2, _]) == [_, 2, 2]
    assert eval gated(tick: [], x: [1, 2]) == []
}
```

| Input | Replay entries, first eval | Second eval |
| --- | --- | --- |
| `tick` | `(t2, true)`, `(t3, true)` | None |
| `x` | `(t1, 1)`, `(t2, 2)` | `(t1, 1)`, `(t2, 2)` |

At `t3` only the signal ticks, and `gated` publishes the retained `2`
again. In the second eval `tick` has an empty replay, which schedules no
work, and `gated` never publishes. Conformance is planned.

### Recording retention

Eval wires replay to `update_members` and attaches record to its output.
This example uses a set's delta (the language's TYPE-16).

```hgl
module examples.record_retention

fn update_members(command: i64) -> set<i64> {
    when {
        if command == 1 {
            return delta<set<i64>>(added: {1, 2})
        }
        if command == 2 {
            return delta<set<i64>>(added: {3,}, removed: {1,})
        }
    }
}

test record_retains_each_delta {
    assert eval update_members(command: [1, _, 2]) == [
        delta<set<i64>>(added: {1, 2}),
        _,
        delta<set<i64>>(added: {3,}, removed: {1,})
    ]
}

test record_can_be_empty {
    assert eval update_members(command: []) == []
    assert eval update_members(command: [0]) == []
}
```

`D1` is `delta<set<i64>>(added: {1, 2})` and `D2` is
`delta<set<i64>>(added: {3,}, removed: {1,})`.

| Slot | `command` tick | `update_members` output tick | Recording after the slot |
| --- | --- | --- | --- |
| Start | — | — | `[]` |
| `t1` | `1` | `D1` | `[(t1, D1)]` |
| `t2` | `_` | `_` | `[(t1, D1)]` |
| `t3` | `2` | `D2` | `[(t1, D1), (t3, D2)]` |

`t2` locates the next publication. It schedules no evaluation.
A recorder that borrows a reused delta buffer could return `[D2, _, D2]`.

| Empty case | What runs | Dense result |
| --- | --- | --- |
| `command: []` | Replay schedules no events. | `[]` |
| `command: [0]` | `update_members` evaluates once without publishing. | `[]` |

The [core fixtures](https://github.com/hhenson/hgl_core/blob/main/tests/core_conformance/record_eval.hgl)
check both cases.

### Run isolation

Each call wires its own replay, `count_publications`, and recorder.

```hgl
module examples.eval_isolation

fn count_publications(value: i64) -> i64 {
    state count: i64 = 0
    when {
        count += 1
        return count
    }
}

test runs_are_independent {
    assert eval count_publications(value: [7, _, 7]) == [1, _, 2]
    assert eval count_publications(value: []) == []
    assert eval count_publications(value: [7, _, 7]) == [1, _, 2]
}
```

| Eval call | Replay input | Dense result | Observation |
| --- | --- | --- | --- |
| First | `[7, _, 7]` | `[1, _, 2]` | The counter publishes twice. |
| Second | `[]` | `[]` | The recording starts empty. |
| Third | `[7, _, 7]` | `[1, _, 2]` | The counter starts at zero again. |

The [core fixture](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/scalar_eval.hgl)
checks all three calls.

### Recording a window

The [replay cases](../tests/conformance/runtime/recorded_replay.hgl)
distinguish an absent delta from an empty one (CEVAL-3, CEVAL-4).

| What happens | What the recorder keeps | What replay gives |
| --- | --- | --- |
| A count window of size two takes 1 and 2, is invalidated and takes 3 | `[1, 2, _, 3]` | 2 and 3 at the end. The original holds only 3. |
| A reader joins a full window of size three as 4 arrives, then receives 5 | Only 5 at its time | One value, below the minimum of three. The original is ready. |
| A node returns an empty dictionary delta twice, starting invalid | One tuple with the first empty delta | A valid empty dictionary. The second write caused no tick. |

In the [duration case](../tests/conformance/runtime/window_ticks.hgl)
the window starts empty and loses values only by age. Replaying the
arrivals reproduces those exits too.

### Failed runs and missing recordings

Eval wires replay to `checked_ratio` and records its output.

```hgl
module examples.eval_failure

fn checked_ratio(divisor: f64) -> f64 {
    when { return 6.0 /{zero: .error} divisor }
}

test eval_preserves_failure {
    assert eval checked_ratio(divisor: []) == []
    assert eval checked_ratio(divisor: [2.0]) == [3.0]
    assert raises("numeric.division_by_zero") {
        eval checked_ratio(divisor: [2.0, 0.0])
    }
}
```

| Input or condition | Recorder observation | Eval outcome |
| --- | --- | --- |
| `divisor: []` | Starts empty and receives no ticks | `[]` |
| `divisor: [2.0]` | Captures `3.0` at `t1` | `[3.0]` |
| `divisor: [2.0, 0.0]` | Captures `3.0` at `t1`. The node fails at `t2`. | `numeric.division_by_zero` escapes after cleanup |
| Required recording unavailable after successful execution | No recording to extract | Missing recording error |

The [core fixture](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/failure_eval.hgl)
checks the first three outcomes. The fourth requires the test host to make
the recording unavailable.

### Sink

```hgl
module examples.eval_sink

fn log_tick(value: i64) {
    inject logger
    when { log_info(logger, convert<str>(value)) }
}

test run_log_sink {
    eval log_tick(value: [7, _, 9])
}
```

Eval wires replay to `log_tick` and runs the sink. The effect to check here
is a log call with `"7"` at `t1` and with `"9"` at `t3`. The eval call runs
the graph. Checking effects uses an observation appropriate to each sink.

### Pull source

This proposed illustration assumes the finite source first evaluates at run
start and eval runs through source completion. The duration keys in the
expected trace are offsets from run start.

```hgl
module examples.eval_source

fn emit_two(const first: i64) -> i64 {
    yield 1s: first
    yield 1s: first + 1
}

test source_trace {
    assert eval emit_two(first: 7) == [1s: 7, 2s: 8]
}
```

Eval binds `first` and attaches record. The source schedules its own
publications and finishes after the second yield.

## Dense scalar observations

These follow CEVAL-2, CEVAL-3 and CEVAL-5. The
[scalar eval cases](../tests/conformance/runtime/scalar_eval.hgl) check
equal publications, an empty input, and zero, false and empty text.

| Observation | Input | Expected output |
| --- | --- | --- |
| Equal publications remain ticks | `[7, _, 7, 9]` | `[7, _, 7, 9]` |
| All-silent input supplies no replay entries | `[_, _, _]` | `[]` |
| Empty input remains empty | `[]` | `[]` |
| Leading silence locates the publication | `[_, 7, _, _]` | `[_, 7]` |
| Zero, false, and empty text are present | Typed present cells | Same present cells |

The [shared fixtures](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/README.md)
cover dense traces. Target adapters supply observations that require
test-host access.
