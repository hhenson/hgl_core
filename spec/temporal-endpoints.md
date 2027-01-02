# Scalar temporal endpoint observations

Status: END-1 through END-11 are agreed. `hgl/` still declares
`invalidate` with a plain endpoint (hgl_core#1007).

## Scope and API

This slice covers owned scalar outputs and fixed, directly bound scalar
inputs during evaluation. Nullable scalar values are included. END-7 gives
the validity of a type with children (the language's TIME-9), END-8 the
read of its child, END-9 a window's contents, readiness and samples, END-10
when a reference ticks, and END-11 which operation writes its endpoint.
Other observations of a type with children or a collection, the rest
of a reference's contract and source scheduling have separate contracts. The [language temporal model](https://github.com/hhenson/hgl_spec/blob/main/spec/language/temporal-model.md)
owns endpoint interpretation, handler selection, and phase admission.

| HGL observation | Runtime result / admission |
| --- | --- |
| `valid(value)` | bool; may inspect an invalid endpoint; for a type with children, see END-7 |
| `all_valid(value)` | bool; a list, tuple, struct or dictionary, the nullable of one, or a window only; see END-7 and END-9 |
| `modified(value)` | bool; whether the endpoint ticked this cycle, including a branch input at start (END-2), a sample or a duration window's exit (END-9); a guard that admits a payload read as `valid` does |
| Runtime parameter payload | T; requires readable valid input, subject to declared nullable/default argument binding |
| A child of a type with children, `parts[1]`, `quote.bid` | An endpoint, valid or not; its payload requires its own admission; see END-8 |
| A `ref` parameter, `ref low: i64`, and its children | Endpoints, not values: no payload or `delta_value` read (the language's FN-16); see END-10 |
| `delta_value(value)` | The current cycle's `delta<T>` (TYPE-16), with the read form chosen by its place. A duration window takes the result and nullable forms. See END-3 and END-9. |
| `removed_value(window)` | `result<V, error>`: `err` at a sample or where no value left, otherwise `ok` of the value that left; see END-9 |
| `is_active(input)` | bool; current activity of this direct input, including while invalid |
| `last_modified(value)` | Agreed `datetime?`; see END-6 |

`valid`, `all_valid`, `modified`, `delta_value`, `removed_value`, `last_modified`,
`invalidate`, `is_active`, `activate`, and `passivate` are declared in `hgl/native/endpoints.hgl` as
native value functions that take the endpoint and not its payload, an
`endpoint<T>` (the language's TIME-9). END-11 requires `invalidate` to
take it as a `var`. Runtime metadata reads create no graph
nodes. Composition forms and empty/multi-argument handler
selectors follow the language contract rather than this one-endpoint table.

## Keeping a producer in the graph

| Core API | Agreed contract |
| --- | --- |
| `null_sink<T>(value: T)` | Keeps the producer of `value` in the graph even if nothing else uses its result (FN-3). |

The sink takes any connection. Its input is passive, it needs no valid
input and it never wakes or publishes (TIME-3). In `hgl/core/null_sink.hgl`
the invoice example keeps the charge, so a zero price fails the run.
Without the sink, an unused charge is wired out.

## Agreed rules

- **END-1.** A scalar publication makes the endpoint valid and retains its
  payload, including false, zero, empty text, null, NaN, or infinity.
  Silence preserves validity and the retained payload.
- **END-2.** A scalar publication marks its endpoint modified for the current
  cycle, including when the payload repeats. An idle cycle leaves the endpoint
  unmodified and preserves its retained payload. A fixed, directly bound input
  observes its output's state. When a branch starts while the program
  runs (the language's CTRL-2), an input bound to an already valid
  endpoint counts as modified and wakes its node in that cycle, whether
  the endpoint publishes or not. The nodes run once with the values held.
  Other inputs bound to that endpoint see it as it is. A window is
  also modified for a reader that samples it, and one of a duration
  ticks at an exit even without an arrival (END-9). An input is not
  modified without being valid: `modified(x)`, as a guard, admits a read
  of `x` as `valid(x)` does (the language's TIME-4). The
  [conditional cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/conditional_graphs.hgl)
  check a branch's start, and the
  [endpoint cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/scalar_endpoints.hgl)
  a read under `modified`.
- **END-3.** `delta_value(x)` returns what `x` published this cycle, a
  `delta<T>` for an endpoint of T (the language's TYPE-16). For a scalar it
  is the value published. For a nullable scalar it is the optional that
  type gives it, which holds the value published or the null: a published
  null is `delta<i64?>()` for an `i64?` endpoint, and is no absent delta.
  For a window it is an arrival, absent at a sample or an exit
  without an arrival (END-9).

  A struct's delta gives each field's delta by name. A nonempty tuple's
  delta gives each position's delta in `updated`. In a delta written,
  null leaves the child alone unless `removed` names it (TYPE-16i).
  In a delta read, null means there is no update for the child
  (TYPE-16c). The child can still have ticked, as when its delta names
  no change or a window in it has none (END-9).
  A struct's `removed` is a `set<str>` of field names and a tuple's a
  `set<i64>` of positions. Each names exactly the children that were
  valid before the cycle and are invalid after it, whether cleared by
  `invalidate` (END-11), by a delta, by the loss of a connected
  child's value or by the reader's move to another endpoint that holds
  no value there (the language's CTRL-13). Losing a child while another remains valid gives a
  tick. Losing the last valid child invalidates the parent, with no
  tick or delta (END-4, END-7). Removing an invalid child does nothing.
  A field named `removed` keeps its name in the delta. The set of
  removals then cannot be written or read by name.
  In `removed`, an unknown field name rejects with `member.unknown`
  where constant and otherwise fails the publishing write with
  `value.no_field`. For a tuple position outside its bounds the
  corresponding codes are `delta.index_bounds` and
  `value.index_out_of_range`. Conformance planned.

  A list's delta gives the new size where it moves, never a negative
  one, and on a shrink names the dropped tail positions in `removed`,
  even where the delta written gave only a smaller `size_modified`
  or a negative one. A negative one reduces the list by that count
  and leaves it empty where the count is more than it holds. An
  `updated` entry written at the position after a `list<V>`'s last, with
  no `size_modified`, extends the list. An entry past a `list<V, N>`'s
  bounds in a delta made as the program runs fails the write that
  publishes it (the language's TYPE-16). An entry written further past a
  `list<V>`'s last position extends the list as well, and the positions
  between are not valid. An `updated` entry at or past the size that a
  `size_modified` in the same delta gives contradicts it, and the write
  that publishes it fails. A `removed` that names a key a dictionary does
  not hold, a member a set does not hold, or a position of a list that
  holds no value, never set or already removed, is ignored, and is no
  failure. Which deltas name no change, and where one ticks, is the
  language's TIME-7; TIME-9 gives the validity of a type with no child. For a
  never-published or wholly invalidated `list<V>`, dictionary or set
  (END-4), such a delta makes the endpoint valid, empty and modified, and
  `delta_value` returns the delta with nothing in it, `delta<set<i64>>()`
  for a set, also where the delta written held only ignored removals.
  Where it leaves a growing list
  invalid, the endpoint has no delta to read and wakes no subscriber;
  writing `size_modified: 0` or publishing `[]` whole then publishes a
  valid empty list with the dropped positions in `removed`. Where the
  endpoint is already valid a delta that names no change is no publication
  (END-5). `delta<tuple<>>` is `tuple<>` (TYPE-16): `()` is the value and
  its delta alike. The
  [collection cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/collection_ticks.hgl)
  check a list and a set, and the
  [dictionary cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/dictionary_ticks.hgl)
  a dictionary.
  At the start of a branch while the program runs, a held non-window input
  other than a `signal`, bound to an endpoint that is already valid, has an
  initial delta, whether or not that endpoint publishes in the cycle (END-2;
  the language's CTRL-2). It is the delta from holding nothing to the value
  held: the whole value where that can be read, otherwise the valid children,
  with nothing removed. A reader that samples a window of either kind
  sees it modified, with no delta. This applies even when a value arrives
  in that cycle (END-9). A parent is modified and has a delta with no
  update for the sampled window, possibly an empty delta. The same
  holds at an exit without an arrival. A struct or tuple gives null
  for the window. A list or dictionary omits it from `updated`. Neither
  a sample nor the loss of a value by age invalidates the window.
  A reader that a branch, a reference, a key or an index moves to a
  valid endpoint has the delta from what it held before the cycle to
  what it holds now (the language's CTRL-13, TIME-10). At a first
  selection or designation, or after an empty designation or an invalid
  result, the reader held nothing. It gets the initial delta above,
  with nothing removed.

  A child that publishes whole gives its value, an equal one too.
  Otherwise a valid child with a delta has an update where that delta
  names a change or the child becomes valid (TYPE-16c). A sampled
  window has no update.
  A set names only the members gained and lost, so an already valid
  child set with the same members has no update. A list names its size
  only where that differs. Each child that the reader held and holds
  no more is in `removed`, for a list, a tuple and a struct as for a
  dictionary. This holds at every depth. A field lost in an entry that
  stays is in that entry's `removed`. A child the reader never held
  cannot be removed, but can have an update.
  An endpoint that does not tick has no delta.
  An admitted `delta_value(x)` takes its form from its place (ERR-14,
  ERR-15).
  A `delta<T>` place gives the delta or fails with `value.unset_read`.
  A `result<delta<T>, error>` place gives `ok` of the delta or an
  `err` with that code. A `delta<T>?` place gives the delta or null.
  A window of a duration takes the result and nullable forms (TYPE-11, END-9).
  Of the endpoints that admit this read, only a window can tick
  without a delta. It does so at a sample and at an exit without an
  arrival (END-9). Every other modified endpoint that admits the read
  gives `ok` in the result form. Delta reads follow the admission rules
  for the endpoint (TIME-1, TIME-4).

  A node cannot read its own result's tick. In a handler's condition
  or body and in `stop`, `modified` and `delta_value` of `out` or any
  place in it, and `removed_value` of a window there, reject with
  `out.tick_read` alone, whatever the guard or the place of the read
  (TIME-9). For a `ref` result only `modified` has that code. The other
  two reject with `ref.read` (FN-16). In `start` any use of `out` rejects
  with `out.lifecycle`. Admitted reads of `out`, its parts, `valid(out)`
  and `all_valid(out)` see what the writes so far have made.
  The evaluation's writes do not move `last_modified(out)` (END-6).
  The
  [rejection cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/language/rejected/own_result.hgl)
  check the three tick reads in a handler's body, and a write and a read of
  `out` in `start`. The
  [runtime cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/own_result.hgl)
  check `out`, `valid(out)` and `last_modified(out)` after a write, and
  [a dictionary's case](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/keyed_cancellation.hgl)
  `all_valid(out)`. Conformance planned for a tick read in a handler's
  condition, in `stop` and of a `ref` result.
- **END-4.** Invalidation clears validity, modification, payload, and delta.
  The transition to invalid notifies active subscribers. A node awakened by
  it can observe the invalid input in `when valid([])`. An explicit
  `modified(input)` guard is false on that transition, even on an active
  input. Repeated invalidation while invalid is silent. A write followed
  by `invalidate` in one evaluation leaves the endpoint invalid.
  This wakes active subscribers only if it was valid before the
  evaluation. Losing a valid input when its saved target expires
  gives the same notification in the cycle of expiry (END-10).

  After `invalidate(p)` a write in the same evaluation that gives a
  value to `p` or any part of it is an error (TIME-7). This includes
  a write to an enclosing whole where it supplies that value. After
  `invalidate(out.bid)`, a write to `out.ask` is allowed, as is a
  delta that omits `bid` or only removes it. A delta that makes an
  invalid collection valid and empty still gives it a value (END-3).
  For a `ref` result, giving `out` any designation after
  `invalidate(out)` in the same evaluation is the error, even an empty
  or expired designation (END-10).

  The compiler rejects an assignment (including a compound assignment)
  or a `return` with a value under `out.write_after_invalidate` when
  every path to it in the same handler passes the invalidation and
  the compiler can tell from the write that it gives the invalidated
  place or a part of it a value (TIME-7). Any other violation fails
  at the write with `value.write_after_invalidate` when the program
  runs. This includes a write in a later handler, a write whose
  overlap depends on a run-time key, index or delta (including an
  index from the end of a growing list), and a write by a call taking
  a `var` endpoint. Rejection cases check
  [a `return` of a value](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/language/rejected/invalidation.hgl)
  after the invalidation, and
  [an assignment, a write of the field or the whole, a set's delta and a `ref` result's `return`](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/language/rejected/own_result.hgl).
  The
  [runtime cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/own_result.hgl)
  check a sibling's write, a write after an invalidation on some paths,
  and a write in a later handler. Conformance planned for a write whose
  overlap a run-time key, index or delta decides, and a write by a call
  taking a `var` endpoint.
- **END-5.** All writes of one evaluation accumulate into one final
  state. The cycle has at most one publication and one delta per
  endpoint. The delta is the net change from what the endpoint held
  before the evaluation, valid or not, to what it holds at the end
  (TIME-7). For a scalar or other endpoint that publishes whole,
  a write that leaves it valid gives the TYPE-16 delta of the last
  value written, even on a repeat (END-2). A set reports only changes
  in membership. A list reports its final size where it changed (END-3).
  Where a set or a dictionary goes by a part of a struct (the language's
  TYPE-25), a key that it held before the evaluation keeps the value held:
  another value of that key is no change of the keys, also where it
  restores one removed in the same evaluation. A key that it did not hold
  before has the value that last brought it. Where an empty set gains
  `low`, loses it and gains `high`, of the same key, in one evaluation, the
  delta adds `high`. An `atomic` of such a set or dictionary publishes
  whole, and holds the values of the one written last.

  At each level the parent's delta reports a child that lost its
  value as removed. For a child that ends valid, the parent reports
  its delta if it names a change or the child became valid. A new
  key given an empty set thus carries an empty set delta (END-3).
  Removing a key, member, position or field by a delta
  and setting it again in the same evaluation is allowed. A dictionary
  key so restored appears in `updated` alone when its entry publishes.
  The entry's delta includes what it lost. For example, let key 1
  hold `Pair(a: 9, b: 9)`, a struct with two `i64` fields. Removing
  key 1 and then setting it with `delta<Pair>(a: 1)` gives the update
  `1: delta<Pair>(a: 1, removed: {"b",})`. Conformance planned.

  Where the writes leave nothing to publish and change no validity,
  the endpoint stays unmodified, keeps its `last_modified` (END-6)
  and wakes no reader. This includes removing and restoring a member
  of a valid set and writing then invalidating an initially invalid
  endpoint. An initially invalid set that gains and loses a member
  becomes valid and empty and ticks once. TIME-7 also gives which
  collections written whole leave nothing to publish.
  A publication notifies active subscribers once, even on a repeat.
  A downstream node runs at most once per cycle and reads the
  completed value and delta.
  Activity belongs to each input binding and controls whether it schedules
  its node. When the node runs, a publication on a passive input still
  satisfies `modified(input)` in that cycle. `is_active(input)` returns
  the current activity of the receiving node's direct input. A handler
  that requires both writes `when modified(input) && is_active(input)`.
  Active and passive inputs read the same validity, payload and delta.
- **END-6.** `last_modified(value)` returns `datetime?`. For the node's own
  `out` it observes the state before the evaluation (END-3). It returns
  null while the endpoint is invalid, including before its first
  publication and after invalidation. While valid, it returns the
  retained publication's UTC evaluation time. Silence preserves that
  time and an equal publication supplies its own time. At the start
  of a branch while the program runs, a
  held non-signal input, including either window kind, bound to an endpoint
  that is already valid, instead returns that activation cycle's UTC
  evaluation time, even when the producer is silent (END-2; the language's
  CTRL-2). A reader outside a temporal `if` that selects a valid result
  gets the selection cycle's time too, because the selection samples the
  result (the language's CTRL-13). If `w` last published at 2us
  and `if open { w }` selects it at 3us, the time is 3us.
  A publication with a null payload has a timestamp.
- **END-7.** `valid(x)` of a type with children returns true where any element,
  field or entry is valid. One that has no child is valid once published,
  including an empty list or dictionary, `tuple<>`, a struct with no field
  and `list<V, 0>`. For one that has no child, publication while invalid
  makes it valid and modified, whether before its first publication or after
  invalidation; a repeat while valid is no tick (END-3, END-4; the
  language's TIME-7). `all_valid(x)` returns true where every child is valid
  by its own `valid`, one level deep, but for an optional child, whose type
  is `T?` or a field the language's TYPE-4 makes optional, which it does not
  ask: for a list of lists, each contained list is present and has a valid
  element or is a published empty list. It returns true for a valid one that
  has no child. `all_valid(x)` of a type with children that is not valid
  returns false. It takes only a type with children and a window (END-9; the
  language's TIME-9).
  The nullable of a type with children, `Quote?`, has its V's children (the
  language's TYPE-9). While it holds a published null, `valid(x)` and
  `all_valid(x)` return true and `valid` of each child returns false. While
  it holds a V, each returns what it does for the V. Publishing null
  invalidates each previously valid child. An active input bound to
  that child wakes its subscriber, with `modified` false for that input
  (END-4, TIME-9). A later value or delta starts from an invalid V
  (TYPE-9).
  The [collection validity cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/collection_ticks.hgl)
  check a fixed list, a tuple and a struct, and a struct with an optional
  field.
- **END-8.** A child of a type with children (the language's TIME-9) is
  an endpoint whether or not it is valid. An untyped binding, `let entry = parts[i]`, holds the endpoint
  and reads no value. `valid(entry)` and other endpoint operations can
  inspect it. A use that requires a value reads it at that use, under
  the admission rules of TIME-1. For a child whose read is checked at
  runtime, a `T` place gives its value or fails with `value.unset_read`.
  A `result<T, error>` place gives `ok` of the value or an `err` with
  that code. A `T?` place gives the value or null (ERR-14, ERR-15).
  A struct, tuple or fixed list read whole needs its own `all_valid`,
  including when it is a child such as `rows[i]`. A checked whole read
  of one that is not all valid takes the same three forms. An unset optional
  part of an otherwise readable whole is null, and its own `valid`
  tells that case from a published null.
  A value required of a child of a nullable that holds a published null
  fails with `value.null`, whatever its place takes: the nullable is read
  where its V is expected, and no child is reached (the language's
  TIME-9, ERR-12).
  A dictionary or unsized list is admitted for a whole read where it
  is valid. The dictionary omits wholly unset entries. An entry that
  is valid but not all valid makes the whole dictionary read take the
  same failure forms as an incomplete child. In a whole unsized list
  read, a gap gives NaN for an `f64` and null for a `V?`. For a gap
  whose element type has no value for it, the whole list read takes the
  same failure forms (TIME-1).
  The [endpoint read cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/endpoint_reads.hgl)
  check the read forms and the endpoint binding. The
  [collection cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/collection_ticks.hgl)
  check both reads, a whole read and a struct passed on, and the
  [rejection cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/language/rejected/collection_children.hgl)
  an unadmitted read at a constant index, of a field, and of a struct
  whole.
- **END-9.** A window (the language's TYPE-11) holds the values that arrived
  at it, oldest first. `valid(x)` of one returns true once it holds a
  value, and `all_valid(x)` where it holds at least its minimum: of a tick
  count, that many values; of a duration, values whose arrival times span
  at least the minimum, from the oldest held to the newest. A minimum of
  zero is held by the first value, and an empty window is not all valid.
  A window of a tick count drops its oldest value only at an arrival. In
  one of a duration, a value is still held when its age is the maximum,
  and leaves one smallest step later (CRUN-3), whether or not a value
  arrives then. The window ticks for that exit: it is modified, and
  notifies its active subscribers as a publication does (END-5). Each
  value leaves in a cycle of its own, and an exit and an arrival in one
  cycle are one tick. When the last value leaves, the window is empty.
  A reader can see `all_valid(x)` become true at an arrival or at a
  sample that holds the minimum. It may become false at an exit. A read
  of a window's value gives a `list<V>` of the values
  held, oldest first. Below `all_valid`, a `list<V>` place fails with
  `value.unset_read`, a `result<list<V>, error>` place gives an `err`
  with that code and a `list<V>?` place gives null (ERR-14). A lifted value function is given the window only
  where it is all valid: one that is valid and not all valid does not
  invoke it, though its parameter has a default (the language's FN-11).
  The read forms below apply only where END-3 and END-10 permit the
  read.
  A reader following arrivals gets the value that arrived in the
  cycle as `delta_value(x)`, even before the window is all valid
  (the language's TYPE-16). Where a reader samples a valid window
  (the language's TYPE-11, CTRL-13), the sample counts as modified
  and wakes active dependants. It includes a value arriving in that
  cycle once, even the first, and has no delta. This holds at any depth.
  A mapped child returning a valid outer window as it starts gives the
  dictionary a sample even in the run's first cycle. The dictionary
  ticks without an update for that key. A child already following that
  window when its first value arrives gives an update, as does a fresh
  producer in the child.
  When a selection or a `ref` result first designates an endpoint
  or changes to it (the language's TIME-10), the reader samples
  every valid window in it. This holds at any depth, whether the
  reader observes the whole or projects a child. A key can select
  a new entry on reinsertion. An index can select a new position
  on regrowth. Clearing a position that stays in bounds leaves
  it selected. While the designation stays the same, an ordinary
  arrival that makes a window valid gives its delta, even in a
  previously invalid field of the selected endpoint.
  A window of a duration also ticks without a delta when a value only
  leaves it. At a sample or such an exit the result form of
  `delta_value(x)` gives an `err` coded `value.unset_read` and the
  nullable form gives null (END-3). A place for `delta<T>` alone rejects a duration window's
  delta with `payload.unguarded` (TYPE-11). A window of a tick count
  ticks only at an arrival or a sample. Its plain delta read is
  admitted and fails with `value.unset_read` at a sample.
  `removed_value(x)` is read only where its place expects a
  `result<V, error>`. A reader following the window gets `ok` of the
  oldest value pushed out by an arrival or the value that left by
  age, even if a new one arrived then. At a sample, or where no
  value left, the read gives an `err` coded `value.unset_read`
  (the language's ERR-14). A displacement or expiry in the sampled
  cycle is visible only to readers already following the window.
  A `V` or `V?` place rejects the read with
  `payload.unguarded` for every window (TYPE-11). A node publishes a V to
  a window, which arrives, and nothing else.
  For a nullable V the arrival delta is `delta<atomic<V>>` (TYPE-11,
  TYPE-16a). It distinguishes a null arrival from no change. For
  `rolling_window<f64?, 3>`, `delta_value(x)` gives
  `delta<f64?>(value: 1.0)` for 1.0 and `delta<f64?>()` for null.
  For `rolling_window<list<i64>?, 3>` it gives
  `delta<atomic<list<i64>?>>(value: [1, 2])` for the whole list and
  `delta<atomic<list<i64>?>>()` for null. Such a window also takes its
  delta as an arrival when `replay` publishes a recorded one (TIME-7).
  A successful `removed_value(x)` gives the V itself, null included.
  A window emptied by exits stays valid. Where a value leaves and none
  arrives, `last_modified(x)` is the exit's time.
  The
  [window cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/window_ticks.hgl)
  check a window of ticks, its read where a `result` is taken, a lifted
  parameter with a default, and its delta and `removed_value` once it is
  full; in a window of a duration, an exit with nothing arriving,
  `all_valid` falling back, a minimum of zero, the result and nullable
  delta forms at an exit alone and at an exit with an arrival,
  `removed_value` at those ticks, and the
  validity of a window emptied by exits; and a recording of a window of a
  duration, which holds its arrivals, and its replay. The
  [sampling cases](../tests/conformance/runtime/window_samples.hgl)
  check branch and map results, returning to a key, clearing a
  position and shrinking a list, two indices for one position and
  a window field at a change of designation, a first arrival and
  an expiry. The
  [window rejection cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/language/rejected/window_reads.hgl)
  cover a plain read of the delta of a window of a duration and of
  `removed_value`.
- **END-10.** A reference, a `ref` parameter or result (the language's
  FN-16), is a temporal value of a designation (the language's TIME-10).
  A runtime is held to what the use of a reference produces, the ticks
  that reach a reader and what wakes a node, and not to how it carries a
  reference between them. A reader of a `ref` result is an ordinary input
  given that result, one that is no `ref` parameter. It observes the
  endpoint designated as if wired to it: valid where that endpoint is,
  ticking where it publishes.
  At a first designation or a change to another endpoint, the reader
  ticks in that cycle with the value the endpoint holds, whether or not
  it publishes then, and with the delta END-3 gives a reader that moves.
  At the first designation or a move from an empty designation or an
  invalid result, the reader starts from nothing and gets the initial
  delta with no removals. Where the endpoint holds no value, the reader
  is invalid and silent until it publishes. The endpoint left behind
  no longer reaches the reader. A result given the designation it
  holds gives its reader no tick: the reader goes on
  observing the endpoint, a publication of it in that cycle included. In
  a node, a `ref` parameter is passive to what it designates: a
  publication of that endpoint does not wake the node, and `valid` of
  the parameter is whether a reference is present, whatever the endpoint
  it designates holds. The empty designation is a reference that
  designates nothing, so a `ref` parameter given it is valid even
  though an ordinary reader is invalid and gets no tick. A result
  never written or left invalid by `invalidate(out)` (END-11) holds
  no reference, so the parameter is invalid.
  Where a `ref` parameter is active, the node is
  woken once where the parameter is first given a designation and where
  it is given another; a repeat of the live designation it holds does
  not wake it. Expiry of the designated endpoint alone does not wake it,
  and the first write after expiry does, once, while later repeats do
  not (the language's TIME-10). A `ref`
  parameter of T given a connection of T designates
  that connection's endpoint. Returning a whole `ref` parameter samples
  its current designation. Its reader continues to receive publications
  from that target across later changes to the parameter's designation,
  until the node writes the result again or the target expires.

  A saved dictionary entry or growing-list position expires in a cycle
  if it was present before the evaluation that writes the collection
  and that evaluation ends without its key or with a size that leaves
  the position out of bounds. A removal or a shrink that a later write
  of the same evaluation undoes ends no target (END-5). For a saved
  position 1, a shrink to size 1 and then an update at 1 leave the
  reader following that position, with one publication.

  An ordinary reader still following an expired target is invalid in
  the cycle of expiry. Its `last_modified` is null (END-6). If it was
  valid, an active reader wakes once without a tick (END-4). Expiry
  alone leaves a reference follower quiet. An entry added at the same
  key in a later cycle, or a position restored by growth in one, is a
  new target. The saved designation cannot reach it. Clearing a position
  that stays in bounds leaves the target in place, so the reader can
  receive its next publication.

  Returning an ordinary input or a child path such as `items[idx]`
  designates that logical endpoint, valid or not. Readers follow its
  binding (FN-16). A `ref` result designates one endpoint whole: an assignment to a part of its `out`, `out.bid = x` or
  `out[0] = x`, is rejected. So is `ref` on a `signal` parameter, which
  has no payload to designate (the language's FN-16, TYPE-12), and so is
  `ref` on a parameter or a result whose type is a window. The code of
  that rejection is `ref.position`, and `removed_value` is not read of a
  window that is a child of a `ref` parameter or of `out` of a
  `ref` result, as `delta_value` is not (the language's FN-16). The
  [reference cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/reference_ticks.hgl)
  check what a reader observes of a designation given again, of a change
  to a target that holds a value and to one that holds none, and of a
  list element; a relay that samples its `ref` parameter; `valid` of a
  `ref` parameter whose target holds no value; a reader's validity
  while its target holds no value; a node
  woken by its `ref` parameter and not by its target; a relay that
  follows its `ref` parameter; a follower's wake on the first write
  after expiry, the absence of price ticks after expiry and a
  follower's silence on a repeat. The
  [selector cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/equal_calls.hgl)
  switch between quiet results to check which calls share an endpoint
  (FN-3). They also compare calls in
  [branches](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/branch_alias.hgl),
  [maps](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/mapped_calls.hgl)
  and [captures](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/capture_calls.hgl),
  [function arguments](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/bound_calls.hgl),
  [pack entries and signals](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/pack_order.hgl)
  and [lifted date operations](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/payment_dates.hgl).
  The
  [rejection cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/language/rejected/references.hgl)
  cover a read of a `ref` parameter's value and of its `delta_value`, an
  assignment to a part of a `ref` result's `out`, a `signal` parameter
  marked `ref`, and a window parameter marked `ref`.
- **END-11.** `invalidate` writes the endpoint it is given, so it takes
  it as a `var` (the language's FN-15): `out`, or a place in `out` that
  is an endpoint of its own (END-8) and that the node may write.
  `invalidate(out)` is whole-output
  invalidation (the language's TIME-7). A child of an output that is a
  type with children, `invalidate(out.bid)` for a struct result, is invalidated
  alone. END-4 forbids giving that child a value again in the same
  evaluation. END-7 gives the validity of the output from its children.
  A place that is no endpoint rejects: a
  field of an `atomic<S>` output, where `out` alone is one. A part of
  `out` of a `ref` result rejects too, an endpoint the node does not
  write (END-10; the language's FN-16), as its assignment does
  (`binding.immutable`). A temporal
  input rejects in any hook, being read-only (`binding.immutable`), and
  a call that passes `out` or a place in it outside a `when` rejects as
  any write of `out` does (`out.lifecycle`). Every
  other operation here takes a plain `endpoint<T>`. `activate` and
  `passivate` act on the node's subscription to an input and leave the
  input as it is.

  Accepted fragment, in a node `fn gate(price: f64, open: bool) -> f64`
  that injects `out`:

  ```hgl
  when valid(price, open) {
      if open { return price }
      invalidate(out)               # the output, whole
      passivate(price)              # an action on the subscription
  }
  ```

  Accepted too, for a struct `Quote` with a field `bid` and a
  node whose result is `Quote`: `invalidate(out.bid)` in a `when`.

  Deliberate source rejections: `invalidate(price)`
  (`binding.immutable`); `invalidate(out)` in `stop` (`out.lifecycle`);
  `invalidate(out.bid)` for a result of `atomic<Quote>`;
  `invalidate(out.bid)` for a result of `ref Quote`
  (`binding.immutable`).

  Conformance: the
  [runtime cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/partial_invalidation.hgl)
  invalidate a field, and the
  [rejection cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/language/rejected/invalidation.hgl)
  and the
  [hook cases](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/language/rejected/endpoint_hooks.hgl)
  check the four rejections. The pinned compiler does not take the `var`
  mark yet (hgl_core#1007) and gives `endpoint.argument` for an input.
  `scripts/compiler_exceptions.json` records that, apart from the cases.

## Publication and silence

`P` is the output of `publish_nullable` and `V` is the output of
`read_validity`. A probe tick lets `read_validity` inspect `P` at every cycle.

```hgl
module examples.scalar_validity

fn publish_nullable(command: i64) -> i64? {
    when {
        if command == 0 { return null }
        return command
    }
}

fn read_validity(probe: bool, watched: i64?) -> bool {
    when modified(probe) && valid([]) { return valid(watched) }
}

fn observe_validity(command: i64, probe: bool) -> bool =>
    read_validity(probe, publish_nullable(command))

test publication_establishes_validity {
    assert eval observe_validity(
                command: [_, 0, _, 7],
                probe: [true, true, true, true]) == [false, true, true, true]
}
```

| Cycle | Command tick | Probe tick | `P` tick | `P` retained payload | `V` tick |
| --- | --- | --- | --- | --- | --- |
| `t1` | `_` | `true` | `_` | Unavailable | `false` |
| `t2` | `0` | `true` | `null` | `null` | `true` |
| `t3` | `_` | `true` | `_` | `null` | `true` |
| `t4` | `7` | `true` | `7` | `7` | `true` |

## Equal publications and idle cycles

`P` is the output of `publish_value` and `M` is the output of
`read_modified`. The probe ticks every cycle.

```hgl
module examples.scalar_modified

fn publish_value(value: i64) -> i64 {
    when { return value }
}

fn read_modified(watched: i64, probe: bool) -> bool {
    when modified(probe) && valid([]) { return modified(watched) }
}

fn observe_modified(value: i64, probe: bool) -> bool =>
    read_modified(publish_value(value), probe)

test equal_publications_are_modified {
    assert eval observe_modified(
                value: [_, 7, _, 7],
                probe: [true, true, true, true]) == [false, true, false, true]
}
```

| Cycle | Value input tick | Probe tick | `P` tick | `P` retained value | `M` tick |
| --- | --- | --- | --- | --- | --- |
| `t1` | `_` | `true` | `_` | Unavailable | `false` |
| `t2` | `7` | `true` | `7` | `7` | `true` |
| `t3` | `_` | `true` | `_` | `7` | `false` |
| `t4` | `7` | `true` | `7` | `7` | `true` |

## Invalidation and recovery

`C` is the command input, `P` is the output of `produce`, and `W` is the
output of `watch`. The selector `valid([])` allows `watch` to report an
invalid input.

```hgl
module examples.scalar_invalidation

fn produce(command: i64) -> i64 {
    inject out
    when {
        if command != 0 { return command }
        invalidate(out)
    }
}

fn watch(input: i64) -> bool {
    when valid([]) { return valid(input) }
}

fn observe(command: i64) -> bool => watch(produce(command))
```

| Cycle | `C` tick | Action on `P` | `valid(P)` | `modified(P)` | `delta_value(P)` | `last_modified(P)` | `W` tick |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `t1` | `7` | Publish `7` | true | true | `7` | `t1` | `true` |
| `t2` | `0` | Invalidate | false | false | Unavailable | `null` | `false` |
| `t3` | `0` | Invalidate again | false | false | Unavailable | `null` | `_` |
| `t4` | `7` | Publish `7` | true | true | `7` | `t4` | `true` |

The `false` tick shows that invalidation wakes `watch`. The `_` shows
silence on repeated invalidation. The
[core eval case](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/scalar_endpoints.hgl)
checks the `W` trace.

### Losing a saved price

An ordinary reader follows a saved dictionary entry (END-10).
One observer reads the price every cycle. Another subscribes only to
the price and checks its validity on each wake (END-4). Both report
`-1` for an invalid price. A dash means the subscriber did not run.

| Time | Event | Clocked read | Subscriber reports |
| --- | --- | --- | --- |
| 0us | Save the entry at key 1 holding 7 | 7 | 7 |
| 1us | Remove key 1 | -1 | -1 |
| 2us | No change | -1 | — |
| 3us | A new entry at key 1 publishes 8 | -1 | — |
| 4us | Save the new entry | 8 | 8 |

At 1us the subscriber reports the loss. The price itself has no tick.
Conformance for the two observers is planned.

## Multiple writes in one cycle

This illustration of END-5 uses a set's delta (the language's TYPE-16).
`C` is the command input, `S` is the output of `change_members`, and `R` is
the output of `read_delta`.

```hgl
module examples.set_updates

fn change_members(command: i64) -> set<i64> {
    inject out
    when {
        if command == 1 { return delta<set<i64>>(added: {1,}) }
        out = delta<set<i64>>(added: {2, 3})
        out = delta<set<i64>>(removed: {1, 2})
    }
}

fn read_delta(input: set<i64>) -> set<i64> {
    when { return delta_value(input) }
}

fn observe_set_updates(command: i64) -> set<i64> =>
    read_delta(change_members(command))

test set_writes_coalesce {
    assert eval observe_set_updates(command: [1, 2]) == [
        delta<set<i64>>(added: {1,}),
        delta<set<i64>>(added: {3,}, removed: {1,})
    ]
}
```

| Cycle | `C` tick | Writes to `S` by `change_members` | `S` at cycle end | `read_delta` evaluations | `R` tick |
| --- | --- | --- | --- | --- | --- |
| `t1` | `1` | Add `1` | `{1}` | 1 | Add `1` |
| `t2` | `2` | Add `2, 3`, then remove `1, 2` | `{3}` | 1 | Add `3`, remove `1` |

At `t2`, the delta is the change from `{1}` to `{3}`. The
[core eval fixture](https://github.com/hhenson/hgl_core/blob/main/tests/conformance/runtime/set_endpoints.hgl)
checks the published `R` trace.

## Scalar observations

These follow END-1 to END-6. Bounded scalar-output trace at increasing
evaluation times:

| Event | valid | modified | Retained payload | last_modified |
| --- | --- | --- | --- | --- |
| Initial invalid state | false | false | Unreadable | null |
| Publish 7 at t1 | true | true | 7 | t1 |
| Idle cycle t2 | true | false | 7 | t1 |
| Publish 7 again at t3 | true | true | 7 | t3 |
| Invalidate at t4 | false | false | Unreadable | null; active subscribers notified |
| Publish null on an i64? endpoint at t5 | true | true | Present null | t5 |

The last row demonstrates the nullable scalar case, not a type change to an
existing i64 endpoint. A payload guard and a metadata-presence guard observe
different facts. False, zero, and empty text need the same presence controls.

Either input can wake this function. It forwards publications from `a`.

```hgl
module examples.scalar_delta

fn forward_a(a: i64, b: i64) -> i64 {
    when {
        if valid(a) && modified(a) {
            return delta_value(a)
        }
    }
}
```

With both inputs valid, a tick from `b` alone leaves the output silent.
Removing the guard makes the delta read a source error.
