# Execution

Status: CRUN-1 through CRUN-8 are agreed. Outside events are the
[services contract](services.md)'s. A stop a node asks for, and observers
of a run have no rules yet.

## Scope and API

The [language specification](https://github.com/hhenson/hgl_spec/blob/main/spec/language/program-execution.md)
says what an entry is and how one is admitted (RUN-1, RUN-2). This contract
says what a run of one is: what it is given, when its cycles happen, how it
ends, and what it gives back.

| Core API | Contract |
| --- | --- |
| `smallest_step`, `never`, `earliest_start`, `forever`, `latest_end` | Constants: the least step between two cycles, a `duration`, and four instants, each a `datetime` (CRUN-3) |
| `RunConfig` | The type of the capability `run_config` (CAP-7): `start: datetime?`, `end: datetime?`, `length: duration?`, each null where the configuration leaves it out. No call constructs one |
| `replay<T>(const items: list<tuple<datetime, delta<T>>>) -> T` | A source of the publications `items` holds |
| `record<T>(input: T, const key: str)` | A sink that retains the timed deltas of `input` and puts them in the store under `key` at stop |

## Rules

- **CRUN-1.** A run takes one entry, its `const` arguments, and one
  configuration, a `RunConfig`, which the run is given and the program
  does not make (the language's RUN-6). For both `eval` and an application's
  `run`, the configuration and its bounds are checked first (CRUN-2,
  CRUN-3). Construction (CRUN-6) then evaluates the entry's `const`
  arguments, the defaults of omitted ones included, even when the run
  has zero length. It wires the entry's body and then makes its nodes
  (the language's RUN-4). The run starts the graph, evaluates zero or more
  cycles, and stops it, once each. To run an entry again is another run,
  with its own state, store and recording. A run is a simulation or in
  real time, as the word it is written with says (the language's RUN-3):
  an `eval` is a simulation and a `run` is in real time.
- **CRUN-2.** A run's configuration is fixed for the run. `start` is
  inclusive and `end` exclusive: no cycle runs before `start`, and none at
  or after `end`. A `start` left out is the earliest start in simulation
  and the host clock's present time in real time. `length` gives the end
  counted from the start the run has, given or not: a run with a `length`
  ends as one whose `end` is that start and `length` later. A
  configuration with both an `end` and a `length` is refused before the
  run's graph is built, an HGL error with code `run.end_and_length`. With
  neither, a simulation ends when nothing is scheduled, and a real-time
  run when its host stops it. A real-time run with an `end` or a `length`
  ends there, or when its host stops it if that is first. A host's stop of
  a real-time run is an ordinary end and is itself no failure. Any cycle
  under way is completed and no cycle follows, every node that started is
  stopped (CRUN-6), and the run's output is what CRUN-8 gives once the run
  has stopped: none for an entry with no result, and otherwise what was
  recorded by then, a cycle so completed included. A failure in completing
  that cycle or in stopping a node fails the run as at any other end, and
  the run then has no output (CRUN-6).
- **CRUN-3.** Evaluation time is constant within a cycle, and each cycle's is
  later than the one before by one microsecond or more: the smallest step,
  `smallest_step`. Core names four instants beside it. `never`,
  `1970-01-01T00:00:00Z`, is before every evaluation time, and `forever`,
  `2262-04-11T00:00:00Z`, after every one: no cycle runs at either. The
  earliest start, `earliest_start`, is one smallest step after `never`, and
  the latest end, `latest_end`, one smallest step before `forever`: a run's
  start is no earlier than the first and its end no later than the second.
  A run whose start or end lies outside them is an HGL error with code
  `run.bounds`.
- **CRUN-4.** In simulation a cycle runs at the next scheduled time without
  waiting, and the run ends when nothing is scheduled before its `end`. A
  time is scheduled while something is due at it. A withdrawn wake does
  not schedule its time: that time is scheduled only where something else
  is due at it (CAP-4). The same entry, arguments and configuration give
  the same cycles and the same publications, where neither construction
  (CRUN-1) nor a node reads the host clock, as `{wall_time}` does (FMT-9),
  or a storage observation that can vary between runs, and no node depends
  on an order that is left open, as that of two nodes of one rank
  (the language's TIME-2), of two members of one `map` (MAP-12) or of two
  steps of a `reduce` (RED-9).
  The storage observations are a pool's `used_bytes` and `kept_bytes`
  (CAP-9, TIME-13) and `is_contiguous` (TYPE-24). The latter is always
  true of empty bytes, of bytes a constant is or holds, of bytes made
  while evaluating a constant and of the result of `contiguous`. Wiring
  promises it of no other `bytes`. A graph that joins two nonempty `bytes`
  from the store and chooses a node by `is_contiguous` of the join can be
  wired differently in two runs. One that reads it of `contiguous` of the
  join is wired alike in each.
- **CRUN-5.** In real time a cycle runs when the host clock reaches its
  scheduled time, and at once when that time has passed. An arrival from
  outside makes a cycle due as well, at the time CSVC-1 gives.
- **CRUN-6.** However a run ends, every node that started is stopped. A
  graph stops its nodes in the reverse of the order they started in, and a
  node that holds child graphs stops those at its own place in that order.
  The order between two children of one node is not said: two members of a
  `map` (MAP-12), or two steps of a `reduce` that RED-9 leaves open. A
  failure in constructing, starting, evaluating or stopping a node names
  that node and the phase.
  An error that is raised again names the node and the phase it first
  failed in, not the node that raises it (the language's ERR-4, ERR-5).
  A failure in evaluating an entry argument or its default (CRUN-1) is
  reported as construction, at the resolved start of the run. One in
  wiring is reported as construction too (the language's RUN-4). Each of
  these reports names the place as well, the file and the line of the
  operation that failed (the language's ERR-17). A run
  that failed has no output.

  For example, suppose evaluating an entry argument would divide by
  zero. With both an `end` and a `length`, the run fails with
  `run.end_and_length` (CRUN-2). With a start at `latest_end` and a
  length of 1us it fails with `run.bounds` (CRUN-3). With valid bounds
  and a length of 0us the division is reported as a construction failure
  at the start time. The same order applies when an omitted argument's
  default would fail. Conformance planned.
- **CRUN-7.** A run has one store (CAP-6). Before its graph is built the
  store holds what the run's application put there before its run statement
  (the language's UNIT-14), and nothing else: the store of a test's eval is
  then empty. A graph that injects the store reads it and puts values
  there in wiring (the language's FN-9), before the run's first cycle,
  in every branch of a temporal `if` and every case of a temporal
  `switch`, whether or not it is ever selected. An `if` or `switch`
  on an ordinary value wires only the arm it chooses, and nothing of its
  other arms is evaluated (the language's FN-3). Nothing of a graph's body
  is evaluated again when a child starts. Nothing outside the program puts
  a value in the store.
- **CRUN-8.** The output of a run of an entry whose result type is T is a
  `list<tuple<datetime, delta<T>>>` (the language's TST-16): one tuple for
  each tick of the result that has a delta, in time order, holding the
  evaluation time and that delta (CEVAL-4 in
  [testing and eval](testing-and-eval.md)). An entry with no result has
  no output. The run wires `record` to the entry's result under the key
  `"run.output"`, and its output is the value under that key once the run
  has stopped. That key is the run's: a program that names it is rejected
  (CAP-6).

## Replay and record

`replay` and `record` are ordinary HGL. They are source in
`hgl/core/core.hgl`, and are not exported: a run wires them, and no module
names them. A program may so use either name for a declaration of its own.
`record` writes the store through `_store_put`, a private native function
with the contract of `put` on the store, so no program's `put` takes a
recording (CORE-11).

```hgl
fn replay<T>(const items: list<tuple<datetime, delta<T>>>) -> T {
    for item in items {
        yield item[0]: item[1]
    }
}

fn record<T>(input: T, const key: str) {
    state entries: list<tuple<datetime, delta<T>>> = []
    inject clock, global_state
    when valid(input) && modified(input) {
        let change: result<delta<T>, error> = delta_value(input)
        if is_ok(change) { append(entries, (clock.evaluation_time, change.value)) }
    }
    stop { _store_put(global_state, key, entries) }
}
```

`replay` is a source that yields each entry at its time. `record` starts
with an empty list on a fresh run. On a target that supports checkpoints,
restoring the run restores the list from node `state` (TIME-6).
On a tick, `record` reads the delta where a `result` is taken (END-3).
It [appends](list-operations.md) one tuple where that read succeeds.
So a window adds none when a value only leaves it, or when a reader
receives its held values without a delta.

Illustration, complete module:

```hgl
module examples.execution

fn positive(value: i64) -> i64 {
    when value > 0 { return value }
}

test silent_ticks {
    assert eval positive(value: [7, _, 0, 9, _]) == [7, _, _, 9]
}
```

The entry the eval generates is this graph, which the run writes and no
module does: `replay` is the run's to name.

```hgl
fn wired_positive(const value: list<tuple<datetime, delta<i64>>>) -> i64 {
    positive(replay<i64>(value))
}
```

```mermaid
flowchart LR
    I[Replay list] --> R[replay]
    R --> P[positive]
    P --> C[record]
    C -->|stop: put under the run's key| S[The run's store]
    S -->|once the run has stopped| O[The run's output]
```

The eval gives no configuration, so the run of `wired_positive` is a
simulation with every field of its configuration left out. S is its start,
the earliest start. The replay list is `[(S, 7), (S + 2us, 0), (S + 3us, 9)]`.

| Time | `replay` publishes | `positive` publishes | Tuple recorded |
| --- | --- | --- | --- |
| S | `7` | `7` | `(S, 7)` |
| S + 1us | Nothing: no cycle is scheduled | Nothing | None |
| S + 2us | `0` | Nothing: no return | None |
| S + 3us | `9` | `9` | `(S + 3us, 9)` |

Nothing is scheduled at S + 4us, so the run ends. `record` puts its two
tuples under the run's key at stop, and they are the run's output. Eval
writes it dense (TST-6): `[7, _, _, 9]`.

On a target that supports checkpoints, suppose the run resumes from a
checkpoint taken after the cycle at S + 2us. The recorder then holds
`[(S, 7)]`. The publication at S + 3us appends one tuple, so the output
at stop is `[(S, 7), (S + 3us, 9)]`, the same as the uninterrupted run.

| The run | Its output |
| --- | --- |
| Stops with a recording that has tuples | Those tuples |
| Stops with an empty recording | `[]` |
| Stops with nothing under the run's key | None: a failure (CEVAL-6) |
| Fails in construction, start, evaluation or stop | None: the failure (CRUN-6) |
