# Capabilities

Status: CAP-1 to CAP-9 are agreed, but for CAP-6's sentence that begins
"Proposed, with the language's TIME-12:": where a reserved store key is
rejected.

## Scope and API

The [language temporal model](https://github.com/hhenson/hgl_spec/blob/main/spec/language/temporal-model.md)
says what a capability is: a node has one by `inject`, uses it in its hooks,
may give it to a parameter of its type, and does not retain it (TIME-8);
`run_config` is an application's and an integration test's, and no node's
(the language's RUN-6). This contract says what each one is: its type, its
read-only properties, and the operations on it.

| Capability | Type | Properties | Operations |
| --- | --- | --- | --- |
| `logger` | `Logger` | `level: LogLevel` | `log_message`, `log_debug`, `log_info`, `log_warning`, `log_error` |
| `clock` | `Clock` | `evaluation_time: datetime`, `now: datetime`, `cycle_time: duration`, `next_cycle_evaluation_time: datetime` | None |
| `scheduler` | `Scheduler` | `next_scheduled_time: datetime?`, `is_scheduled: bool`, `is_scheduled_now: bool` | `schedule`, `un_schedule`, `reset` |
| `alarm` | `Alarm` | None | `schedule` |
| `global_state` | `GlobalState` | None | `get`, `has`, `put` |
| `run_config` | `RunConfig` | `start: datetime?`, `end: datetime?`, `length: duration?` | None |
| `buffer_pool` | `BufferPool` | `used_bytes: i64`, `kept_bytes: i64` | None |

The types, the native operations, and `make_buffer_pool` (CAP-9) are
declared in `hgl/native/capabilities.hgl`; `LogLevel`, the `log_*`
functions, and the operators `schedule`, `get`, `has`, and `put` in
`hgl/core/core.hgl`. Each
of the four is an operator: its name has a meaning beyond one capability.
`schedule` states its domain, a scheduler or an alarm and a duration or a
datetime, `requires C in {Scheduler, Alarm} && W in {duration, datetime}`
(the language's GEN-3, TIME-8), and takes no other candidate. Other
candidates join `get`, `has`, and `put` as they are declared. Core's
dictionary `get` has a two-argument read and a three-argument fallback
form, `get(dictionary, key, fallback)`
([indexing and members](indexing-and-members.md), IDX-4).

A node calls `schedule` from a hook with its injected `scheduler` or
`alarm`. The hook can also pass that capability to a `const fn` helper
with a parameter of its type (TIME-8, FN-9). A source can inject only
`clock`, `logger`, and `global_state`. It uses timed `yield` to publish
and set its next evaluation
([SOURCE-1](https://github.com/hhenson/hgl_spec/blob/main/spec/language/control-flow-and-sources.md#generators), agreed).

## Agreed rules

- **CAP-1.** Each capability but `out` has a native type of core's module,
  named as the capability with a capital: `Logger`, `Clock`, `Scheduler`,
  `Alarm`, `GlobalState`, `RunConfig`, `BufferPool`. Core constructs none in
  HGL but a `BufferPool` (CAP-9). A property is read as an ordinary value and
  is not assigned.
- **CAP-2.** `log_message(logger, level, message)` writes one record of
  `message` at `level`, a `LogLevel`: `debug`, `info`, `warning`, or `error`. The
  levels are ordered as declared: `debug` is below `info`, `info` below
  `warning`, and `warning` below `error`.
  `log_debug`, `log_info`, `log_warning`, and `log_error` each call
  `log_message` at their level. `logger.level` is the logger's current level.
- **CAP-3.** A clock has four properties: `evaluation_time`, `now`, and
  `next_cycle_evaluation_time`, each a `datetime`, and `cycle_time`, a
  `duration`. It has no operation.
- **CAP-4.** A scheduler has three properties: `next_scheduled_time`, a
  `datetime?`, and `is_scheduled` and `is_scheduled_now`, each a `bool`.
  `is_scheduled_now` is whether a wake asked of the scheduler is due in the
  current evaluation, whether or not an input has ticked in it, and it
  stays true for the rest of that evaluation after `un_schedule` or `reset`
  in it; the language's `scheduled()` is this property in a node that
  injects a scheduler (TIME-9). `schedule(scheduler, at)` asks
  for a wake: `at` is a `duration` or a `datetime`. It takes a `tag`, a
  `str?` that is null when omitted, and `on_wall_clock`, a `bool` that is
  false when omitted. Any number of wakes may be pending. One
  asked for under a tag replaces the pending wake of that tag.
  Requests without a tag for the same time on one scheduler give one
  pending wake. Requests under different tags for that time give one
  wake per tag. Cancelling one by its tag leaves the others pending.
  The node evaluates at most once in that cycle (TIME-2). Wakes
  delivered in that cycle are no longer pending when the node runs.
  Cancellation and replacement in a handler affect only pending wakes.
  The current delivery stays due for the rest of the evaluation.
  `un_schedule(scheduler)` cancels the earliest pending wake without a
  tag, if any. Giving null as the tag does the same. A string, even
  the empty string, names a tag. `un_schedule(scheduler, tag: name)`
  with a string cancels the pending wake of that tag, if any.
  `reset(scheduler)` cancels every pending wake. A wake replaced or
  cancelled before the cycle it is due in is withdrawn: the node is not
  evaluated at its time on its account. Something else may still wake the
  node then, an active input or another pending wake, and
  `is_scheduled_now` is true there only where another wake is due.
  A withdrawn wake wakes nothing outside its node either. Where the node is
  in a branch or a mapping child (the language's CTRL-2, CTRL-7), nothing
  that holds the child is evaluated at that time on its account, and the
  run has no cycle then unless something else is due (CRUN-4). A wake
  asked for with a `duration` takes one more than zero, but in `start`,
  where `schedule(scheduler, 0s)` asks for a wake at the start, the node's
  first evaluation. A duration that is
  not admitted, a negative one in `start` included, fails the call (the
  language's TIME-8, which rejects one the compiler sees). One asked for at a
  `datetime` before the current evaluation time is dropped: there is no
  wake and no failure, and the run's log has a warning of it. One at the
  current evaluation time is asked for in `start` alone, where it asks
  for a wake at the start, the node's first evaluation, as `0s` does;
  outside `start` it is dropped with that warning, as an earlier one is.
  A node is warned of once each time it starts, at its first dropped
  wake, and the warning names the node and the time the wake was asked
  for; where it had more, their count is logged when the node stops. `on_wall_clock: true` times a wake on the wall
  clock, `clock.now`, in a run in real time. The time the request is
  measured from is then the later of the evaluation time and `clock.now`: a
  `duration` asks for a wake that long after it, and a `datetime` is a time
  on the wall clock. A wake of the option that is already due where it is
  asked for, at or before that time, is not dropped: it comes in the next
  cycle, at the later of that time and the evaluation time plus the
  engine's smallest step, and in `start` at that time. So a node that asks
  again and again for a wall-clock time just ahead keeps its wake where
  the clock passes the target first. In simulation the option changes
  nothing: the wake is timed on evaluation time, as one asked for without
  it, so that a graph runs the same in either. The failure's code is
  `schedule.non_positive_duration`; the language rejects a duration the
  compiler sees with `schedule.duration_bounds`. The examples of
  `schedule` in
  [`hgl/core/core.hgl`](https://github.com/hhenson/hgl_core/blob/main/hgl/core/core.hgl)
  check the failure, the
  [scheduling cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/scheduled_wakes.hgl)
  the wall-clock option in simulation, and the
  [rejection cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/language/rejected/scheduled_wakes.hgl)
  the rejection.
- **CAP-5.** An alarm is a cheaper scheduler: best effort, with nothing
  tracked, moved, or cancelled. `schedule(alarm, at)` asks for a wake, with
  `at` a `duration` or a `datetime`; asking again keeps the earliest. It has
  no property, no tag, no wall clock, and no cancellation. A node injects it
  in place of `scheduler`, with temporal inputs or none. It keeps no record
  of a wake: the language tells one from the inputs that wake the node
  (TIME-9, TIME-11). An active input wakes it by a tick or by turning
  invalid, and that evaluation is the input's, the alarm due or not; a
  passive input wakes nothing, and its tick is not counted (TIME-3). What
  may be asked of it is what CAP-4 says may be asked of the scheduler,
  alike: a `duration` more than zero, or zero in `start`, which asks for a
  wake at the start, the node's first evaluation; a `datetime` before the
  current evaluation time is dropped, and one at it is as CAP-4 has it.
- **CAP-6.** The global store is a run-wide store of ordinary values under
  string keys, each fixed when the graph is built (the language's FN-1).
  `get<V>(global_state, key)` returns `result<V, error>`. The call may specify
  V or infer it from its place. An absent key gives a failure, with code
  `value.missing_key`, as a dictionary's does (IDX-4). The place
  takes the result, raises the failure when it needs the value, or takes
  null in the nullable form (ERR-15). When V itself is nullable, a stored
  null is a success. `has(global_state, key)` is true when the key holds
  a value, including null. Reading an absent key leaves it absent.
  `put(global_state, key, value)` stores the value. A node may call it in
  `start`, `when` and `stop`. Every `get` and `put` of one key binds the
  same exact ordinary type, even before the first write (TIME-12).
  For example, `get<i64>` taken in an `i64?` place binds `i64`, while
  `get<i64?>` binds `i64?`. A later use of another type rejects in the
  same program and fails otherwise, both with `store.key_type`.
  Reading or writing the store wakes no node and is no temporal input.
  It orders no two nodes. A `put` is seen by what is evaluated after it.
  What a node sees of a `put` by another node of the same rank in the
  same cycle is undefined (TIME-2). For the nodes outside a child graph, a
  `put` in it counts at the rank of its host. The members of one `map` have
  no order in a cycle, and may run at the same time (MAP-12). Of the store
  they are promised this, and no more:

  1. One `get`, `has` or `put` is whole. A `get` gives a value that some
     `put` stored, and never a mix of two.
  2. A `put` made in an earlier cycle, or by a node that runs before the
     `map`, is seen by every member, until another `put` of that key.
  3. Whether a member sees what another member puts in that cycle is
     undefined.
  4. Where two members put one key, one of the two values is held
     afterwards. Which one is not said.
  5. A `get` and then a `put` of one key are two steps. Where two members
     each add 1 so, the count may grow by 1.
  6. A node that runs after the `map` sees what the members have put.

  That is for a `map` with child graphs. Over lists of a fixed size it has
  none (MAP-7): the nodes of its calls are nodes of the graph around it, and
  their ranks say what one sees of another's `put`, as for any two nodes.

  Within one member its own ranks order its nodes. To total over members,
  each gives its amount and a `reduce` adds them.

  Accepted illustration, bounded fragment. For two prices and then three
  the trace of `total` is `[2, 3]`:

  ```hgl
  fn counted(price: f64) -> i64 { when { return 1 } }

  fn total(prices: list<f64>) -> i64 =>
      reduce{associative: false}(add_, map(counted, prices), 0)
  ```

  The key `"run.output"` is the run's (CRUN-8): a
  program that names it is rejected, with code `store.reserved_key`.
  Proposed, with the language's TIME-12: in source where the program's
  text fixes the key, when its graph is built where a computation does,
  and as the call that uses it is evaluated where a cycle of calls
  leaves the key to the run.
- **CAP-7.** `run_config` is the configuration of the run (CRUN-2), as it
  is supplied to the run (the language's RUN-6). It has three properties:
  `start` and `end`, each a `datetime?`, and `length`, a `duration?`. A
  field the configuration leaves out is null: `run_config.start` of a run
  given no start is null, and not the start the run resolves (CRUN-2). It
  has no operation. Who injects it, who supplies it, and where it is read
  are the language's RUN-6.

## What each member observes

- **CAP-8.** Each property and operation observes what this table gives.

| Member | Meaning |
| --- | --- |
| `clock.evaluation_time` | The logical time of the current cycle, constant throughout it and the same for every node. In `start` it is the engine time of the cycle in which the graph starts. The root starts with the run. In `stop` it retains the last cycle's time |
| `clock.now` | The engine's estimate of wall-clock time: the computer's clock in UTC in real time, and evaluation time plus the cycle time in simulation. It may change between reads |
| `clock.cycle_time` | Real elapsed time since the current cycle began |
| `clock.next_cycle_evaluation_time` | The earliest time a following cycle could have: evaluation time plus the engine's smallest step. It asks for no cycle |
| `scheduler.is_scheduled` | True while a wake is pending |
| `scheduler.next_scheduled_time` | The time of the earliest pending wake, tagged or untagged, or null with none |
| `schedule(scheduler, at)` | With a `duration`, a wake that long after the current evaluation time; with a `datetime`, a wake then |
| `un_schedule(scheduler)` or `un_schedule(scheduler, tag: null)` | Cancels the earliest untagged pending wake, if any |
| `un_schedule(scheduler, tag: name)` with a string | Cancels the pending wake of that tag, if any |
| `reset(scheduler)` | Cancels every pending wake |
| Repeated requests without a tag for one time | One pending wake at that time |
| A wake asked for under a tag | Replaces the pending wake of that tag. A wake with another tag at the same time stays pending |
| `logger.level` | Records of a level below it (CAP-2) are dropped |

A child that starts 2us into the run reads the run's start time plus
2us in `start` (CTRL-2, MAP-7). A relative wake of 1us requested there
is due 3us into the run (CAP-4, CAP-5).

## Buffer pool

- **CAP-9.** A buffer pool gives native adaptors, and `bytes` written with
  `+=`, the memory of their blocks (the language's TIME-13). It hands memory
  out in buffers of `buffer_size` octets, and a larger value is a chain of
  them. A value written with `+=` may be kept in memory of its own while it is
  shorter than a buffer. No program may rely on where one ends (TYPE-24).

  ```hgl
  export native const fn make_buffer_pool{
      buffer_size: i64 = 8_192,
      low_water_mark: i64 = 2_097_152,
      high_water_mark: i64 = 4_194_304
  }() -> BufferPool
  ```

  `make_buffer_pool` constructs a new `BufferPool` for each run, whatever
  options it is given, and is the only function that gives a `BufferPool`
  (TIME-13). `buffer_size`, `low_water_mark`, and `high_water_mark` are
  configuration parameters (the language's FN-18): they are given by name in
  braces only, never positionally (`argument.unexpected`) or by name in
  parentheses (`argument.unknown`), with defaults `8_192`, `2_097_152`, and
  `4_194_304`. Any option may be omitted, and braces may be omitted when all
  three take their defaults.
  1. A buffer goes back to its pool by itself, when the last value that uses
     it is gone. It may then be used again.
  2. `low_water_mark` is the memory that a pool takes when it is first used,
     and keeps. `high_water_mark` is the most that it keeps. Above that, a
     buffer comes from the operating system and goes straight back when it is
     no longer used. A pool never refuses memory, and nothing waits for it.
  3. `inject buffer_pool` gives the run's own pool, which has the defaults
     that `make_buffer_pool` declares (`buffer_size: 8_192`,
     `low_water_mark: 2_097_152`, `high_water_mark: 4_194_304`). What names
     no pool uses it.
  4. `used_bytes` is the size of all the buffers that are in use, those above
     the high mark among them. `kept_bytes` is the size of the buffers that
     the pool keeps, in use or not. Either may change between two reads in one
     evaluation, as `clock.now` may.
  5. A `buffer_size` below 1, a mark below zero, and a low mark above the high
     one (whether given explicitly or against a default mark) each fail the
     call, with `numeric.out_of_range`. In a constant declaration (UNIT-13) or
     an adaptor option's default (UNIT-8, SVC-10), this fails as a
     required-constant failure (`constant.failure`, ERR-9).
  6. In simulation no native adaptor is started (CSVC-8), so a pool that a
     program makes takes no memory there.
  7. A pool lives until its last buffer is back, also where the run has ended.

## Accepted illustration

```hgl
module examples.capability_types

const fn stamped(clock: Clock, value: f64) -> tuple<datetime, f64> =>
    (clock.evaluation_time, value)

fn stamp(value: f64) -> tuple<datetime, f64> {
    inject clock, logger
    when {
        log_info(logger, "stamped")
        return stamped(clock, value)
    }
}

fn quiet(value: f64) -> f64 {
    inject scheduler
    when {
        if scheduler.is_scheduled { un_schedule(scheduler) }
        return value
    }
}

fn counted(const every: duration = 1s) -> i64 {
    inject scheduler, global_state
    start {
        if !has(global_state, "count") { put(global_state, "count", 0) }
        schedule(scheduler, every, tag: "count")
    }
    when scheduled() {
        schedule(scheduler, every, tag: "count")
        put(global_state, "count", get<i64>(global_state, "count") + 1)
        return get<i64>(global_state, "count")
    }
}

fn woken(value: f64, const every: duration = 1s) -> f64 {
    inject alarm
    start { schedule(alarm, every) }
    when {
        schedule(alarm, every)
        return value
    }
}
```

`stamp` gives its clock to `stamped`, whose parameter is of the clock's type,
and logs through its logger. `quiet` checks for pending wakes and cancels
the earliest untagged one, if any. `counted` wakes itself each second under
a tag and counts in the global store under a key written out, which `start` gives a
value where it has none. `woken` is woken by its
input and by its alarm. Deliberate rejections: `clock.now = value`, a
property assigned; `Clock()`, a capability constructed;
`log_message(logger, "info", "text")`, a `str` where a `LogLevel` is taken;
`schedule(alarm, every, tag: "poll")`, a tag on an alarm; and
`put(global_state, 7, 1)`, a key that is no string. Conformance is planned.
