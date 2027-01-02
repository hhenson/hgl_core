# Services and outside events

Status: CSVC-1 to CSVC-27, CSVC-29 to CSVC-36, CSVC-38 to CSVC-40
and CSVC-42 to CSVC-47 are agreed.
CSVC-1 to CSVC-9 state decisions of the owner-reviewed
[design note](https://github.com/hhenson/hgl_spec/blob/main/explanations/services-and-adaptors.md)
and name its items, and the note's item SVC-n is the language's rule
SVC-n. The other agreed rules state the owner's decisions of
2026-12-13 and of 2026-12-20 (hgl_core#566), which the note lists.
CSVC-9, item 9, is not in the note: it was agreed on hgl_core#826 and
hgl_core#828, for hgl_std#88.
No rule has the ID CSVC-28, CSVC-37 or CSVC-41. CSVC-9 gives the shape
of a native adaptor for C++ alone (hgl_core#564).

## Scope and API

The language's
[services chapter](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md)
says what a service, a channel, an adaptor and a `bind` are, and in which
cycle a value crosses each (SVC-1 to SVC-55, excluding the unused
SVC-26, SVC-45 and SVC-46). This contract says what the
run does for them: the cycle an outside event runs in, how many a
native adaptor's queue holds, how a channel call receives them, what a link's status is, when a
fed-back value is delivered, what an adaptor reads of its clients, what a
response is, and what a target gives a native adaptor.

| Core API | Contract |
| --- | --- |
| `channel_status` | An enum, the state of a channel's link: `not_connected`, `connecting`, `connected`, `failed` (CSVC-4) |
| `response<Req, Resp>` | A struct, what a call of a `request` gives: `request: Req`, `outcome: result<Resp, error>` (CSVC-7) |
| `requestor_id` | A native type, the id of one client of a `request` or of a `publish` (CSVC-6, CSVC-43) |
| `request_id` | A native type, the id of one request (CSVC-6) |

```hgl
export enum channel_status {
    not_connected,
    connecting,
    connected,
    failed,
}

export struct response<Req, Resp> {
    request: Req
    outcome: result<Resp, error>
}

export native type requestor_id

export native type request_id
```

The four are prelude names (the language's UNIT-11). `burst` and
`conflate` are forms of the language (SVC-16) and no declarations of
core: CSVC-3 says what each delivers. `path`, `timeout`, `reset`,
`max_pending`, `max_burst` and `max_status_pending` are options the
language gives (SVC-3, SVC-7, SVC-47, SVC-20, SVC-16, SVC-44).

## Terms

| Term | Reading | Rule |
| --- | --- | --- |
| Instance | Of a channel: the channel, with its generic arguments, types and values alike (SVC-3b), at one path, with the adaptor bound to serve it. Each has its own pending arrivals, status and lifetime, and, where a native adaptor serves it, its own bound | SVC-3, SVC-11 |
| Connector | The part of a native adaptor that the compiler supplies: its offers, its status setter and the part by which the adaptor ends itself, the queues they fill toward the graph, and the logic of their bounds. It works outside any cycle | CSVC-2, CSVC-9 |
| Offer | Target code gives the connector a delta of a channel's output type, which for a scalar, and for an `atomic<V>` whose V is not nullable, is the value | CSVC-2, CSVC-9, CSVC-20 |
| Arrival | A delta of a channel's result type. It may stand for several offers or ticks under `conflate`, or for several offers that collapsed into one. An HGL adaptor makes one of each tick of what it assigns, and one where that stops being valid and held a part (CSVC-20, item 2). Tokens of its offers are held beside it and are no part of it: of each offer that collapsed into it, and under `conflate` only the last token supplied (CSVC-9, item 9) | CSVC-1, CSVC-11, CSVC-12, CSVC-20, SVC-9 |
| Pending composition | Under `conflate`, the internal record of the changes merged so far for one delivery. The take resolves it against the current result to give one arrival | CSVC-11 |
| Pending | Of an arrival: held, and not yet taken or dropped | CSVC-2 |
| Readable whole | Of a connection in a cycle: a read of it where a value of its type is required gives that value and does not fail (`value.unset_read`). A dictionary with an entry that lacks a required field is valid and not readable whole | The language's TIME-1, END-8 |
| Take | Of a channel call in a cycle: to remove pending arrivals and publish them to its result | CSVC-3 |
| Conflict | Of two deltas of one result type: the later names a part that the earlier names | CSVC-20 |
| Collapse | Of a delta that a connector accepts: it joins the last pending arrival of its instance, which it does not conflict with, and adds no arrival. The one arrival then stands for both, in order | CSVC-20 |
| Setting | Of a status: one call by which what serves a channel sets it | CSVC-4 |
| Terminal | Of a `failed`: one with which its adaptor ends. The contract has two: the final `failed` of a link that flaps, and the one with which a native adaptor ends itself | CSVC-34, CSVC-40 |
| Fed-back value | A value published into a feedback (the language's TIME-2) | CSVC-5 |
| Client | One call of a service, in one graph | SVC-3 |
| Key | Of a request: the tuple of its client's `requestor_id` and its own `request_id` | CSVC-6 |
| Outstanding | Of a request: sent and neither answered nor cancelled | CSVC-6, CSVC-26 |
| Taken | Of a response: the run accepted the adaptor's reply or gave the error of a time-out | CSVC-26 |

A time is scheduled, and something is due at it, as CRUN-4 uses the
words.

```mermaid
flowchart LR
    A[The calling adaptor] -->|a value sent, in its cycle| N[What serves the channel]
    N -->|offer| P[Pending arrivals: a native adaptor's queue holds at most max_pending]
    P -->|in a later cycle, the form takes| R[The channel call's result]
    N -->|setting| S[The status]
```

## Rules

### Arrivals

- **CSVC-1.** An arrival never joins a cycle that is under way: it is
  delivered in a cycle that begins after it is pending. The arrivals
  of one channel instance are delivered in the order they became
  pending. In real time an arrival from outside does not wait for the next
  scheduled time: while one is pending a cycle is due (the note's
  SVC-19).

  1. The time of the next cycle is then the later of the host clock's
     time and one smallest step after the previous cycle's (CRUN-3),
     and no earlier than the run's start (CRUN-2). Where the clock has
     not reached that time, the cycle runs when it does, as a scheduled
     one does (CRUN-5).
  2. Where a scheduled time is no later than that time, the next cycle
     is the scheduled one, at its own time (CRUN-5).
  3. This rule gives the cycle only. Which of the pending arrivals that
     cycle takes is CSVC-3's.
  4. In simulation the host clock drives nothing. There an HGL adaptor
     serves the channel (SVC-28), and the run schedules the later cycle
     (CSVC-12).
  5. How many threads a target uses is not stated (the language's
     RUN-5), and nor is an order between the arrivals of two instances.
- **CSVC-2.** The [connector](#terms) of a native adaptor holds the
  pending arrivals of the channel instance it serves, on a queue of that
  instance's own, and no more of them than the instance's `max_pending`
  (the note's SVC-20, as decided on 2026-12-13). The queue and the logic
  of its bound are the connector's, and work outside any cycle. An HGL
  adaptor has no such queue, and no bound applies to the arrivals it
  makes (CSVC-12).

  1. The bound is the `max_pending` of the `bind` that binds the native
     adaptor, or the default where it writes none (CSVC-10). It bounds the arrivals that the offers of the adaptor's
     own threads leave pending toward the graph, and nothing else.
  2. An arrival is pending from when the connector accepts it until a
     channel call takes it or it is dropped (CSVC-3). Nothing else
     counts against the bound.
  3. At the bound an offer is not accepted, that of a delta that
     would collapse into a pending arrival among them (CSVC-20, item
     5; decided on 2026-12-20). What makes the offer chooses one of
     two: an offer that is refused, which returns at once and says so,
     or an offer that waits until there is room.
  4. Room that is freed goes first to the offer that has waited longest.
  5. A full bound that a native adaptor cannot deal with is a failure
     of the link: the status becomes `failed`, with an error (the
     note's SVC-17).
  6. An exception for `conflate` is another rule's (CSVC-11), and so
     is the bound where none is written (CSVC-10). A delta that
     collapses into a pending arrival adds none, and nothing more
     counts against the bound for it (CSVC-20, item 5).

### Receiving

- **CSVC-3.** In a cycle a channel call takes from the arrivals of its
  instance that were pending as the cycle began, as its form says, and
  publishes what it took to its result in that cycle (the note's
  SVC-16). The table is for `channel wire(send: S) -> R`, called with
  `x`, a connection of S.

  | Form | Takes | The result | Left pending |
  | --- | --- | --- | --- |
  | `wire(x)` | The earliest | An R, to which what it took is published as that change (item 7) | The rest |
  | `burst(wire(x))` | All of them | One `atomic<list<delta<R>>>` that has a member for each, in arrival order (item 7) | None |
  | `burst{max_burst: n}(wire(x))` | The earliest n | One `atomic<list<delta<R>>>` that has a member for each, in arrival order (item 7) | The rest |
  | `conflate(wire(x))` | The one arrival resolved from the pending composition (CSVC-11) | An R, to which that arrival is published as that change (item 7) | None |

  1. A call takes in every cycle that begins while arrivals are pending,
     one that is due for another reason included (the note's SVC-19:
     "no later than the next scheduled time").
  2. What a cycle leaves pending on a native adaptor's queue still
     counts against `max_pending` (CSVC-2), and what it leaves pending
     makes another cycle due (CSVC-1).
  3. What a call takes is published to its result as a `return` of that
     value is, and is a tick only where that `return` is one (the
     language's TIME-7, END-5). A scalar and an atomic tick, one equal
     to the one before it included, and so does a burst's list. An
     arrival that leaves nothing to publish, a set's that adds the
     members the result holds or a delta that names nothing given to
     a result that is valid, is taken and is no tick: nothing is
     modified, and no delta is recorded.
  4. With none pending the result does not tick. It is not valid before
     the first arrival it publishes, and afterwards holds what it last
     published, as any output does.
  5. What serves the channel does nothing for a form and is not told
     it: it offers in the same way under each.
  6. What is sent on a channel reaches what serves it in the cycle it
     is sent, and what a cycle takes does not depend on what the cycle
     sends (the note's SVC-25).
  7. Each offer, and each tick or loss of what an HGL adaptor assigns
     (CSVC-20, item 2), supplies a delta of the result type
     (CSVC-20, item 4, decided on 2026-12-20). A native adaptor offers deltas, and its
     connector's queue collapses them as it fills, so one pending
     arrival may stand for several that were offered (CSVC-20, items
     5 and 6). An arrival that an HGL adaptor makes is the delta of
     its tick, or the removals of a loss that is no tick (the
     language's SVC-16e), with the sizes of lists that CSVC-20, item 2,
     gives, and collapses with none (CSVC-12). A take merges
     nothing. Under `conflate` the arrivals merge as they are made.
     The take resolves the pending composition (CSVC-11).
     The plain call takes one arrival in a
     cycle. It and `conflate` publish what they take as item 3 says,
     as that change (the language's TIME-7). An arrival changes what
     its delta names and leaves the rest: what serves a channel
     removes what is to go, by a delta that names it. Where the
     result type's delta is its value, that value is all the result
     then holds: a service that is to replace declares an atomic
     result type (CSVC-20, item 4). A delta has no required
     field (TYPE-16; decided on 2026-12-13): every delta is so
     published, whatever it leaves unset, and the result is read as
     any connection is (TIME-1). That holds where the result holds no
     value too, as that of a child started again holds none
     (CSVC-19): it then holds what the delta names, and no more.
     `burst` has one form. Its list has one member for each arrival
     that it takes, a `delta<R>`, as that arrival was held, whatever
     serves the channel. So the plain call and `burst` are given the
     same deltas of the same held arrivals: applied in order from the
     same start, the list's members leave what the plain call's
     result holds once it has taken those arrivals. Which arrivals
     are held is not the same under each form. A delta collapses only
     into an arrival that is still pending (CSVC-20, items 5 and 6),
     so one that joins an arrival which the plain call has left
     pending is an arrival of its own where `burst` has taken that
     one. The deltas that each is given of the same accepted offers
     then differ, and, applied in order from the same start, leave
     the same value. `burst` applies no member to anything: what the
     members change is for what reads the list to apply. Collapsing is required (CSVC-20,
     item 5), so the same arrivals give the same list in every
     implementation.

### Status

- **CSVC-4.** Each channel instance has a status, a `channel_status`,
  which the adaptor that calls the channel reads as a connection (the
  note's SVC-17).

  | Member | Meaning |
  | --- | --- |
  | `not_connected` | Before the first connect, and after a clean close |
  | `connecting` | The first attempt, and every reconnect |
  | `connected` | Up |
  | `failed` | Down; an `error` set with it says why. The link may go back to `connecting` |

  1. What serves the instance sets the status. There is no member for a
     run that has stopped: no cycle follows a stop to read one
     (CRUN-2).
  2. A setting of `failed` carries an `error`. A setting of another
     member carries none.
  3. The run answers no request on account of a status and fails none.
     The adaptor's graph reads the status and answers its outstanding
     requests. Only a time-out is the run's (CSVC-7).
  4. The status of an instance that an HGL adaptor serves is the
     language's to give: `connected`, unless the adaptor sets another
     (SVC-34). The language names no channel parameter `status`
     (SVC-48), and gives the assignment by which an HGL adaptor sets
     a status (SVC-49).
  5. When a setting is delivered, the status at the start, and whether
     the run itself sets one are other rules' (CSVC-13, CSVC-22,
     CSVC-21). So is a terminal `failed`, with which an adaptor ends
     (CSVC-40).

### Fed-back values

- **CSVC-5.** A value published into a feedback in one cycle is
  delivered in the next cycle, one smallest step later, and publishing
  it schedules that time (the note's SVC-24, CRUN-4).

  1. The time is scheduled in simulation and in real time alike (CRUN-4,
     CRUN-5). So a simulation with no `end` does not end while a
     fed-back value is not yet delivered.
  2. What is delivered is what was published: the value, and what of
     it changed in that cycle. Item 6 says how a window is delivered.
  3. A time at or after the run's `end` has no cycle (CRUN-2): a value
     due then is not delivered.
  4. The language says where a feedback stands (SVC-23, SVC-24). Core
     adds none.
  5. A response that crosses a feedback reaches its call in that next
     cycle unless the client is removed (CSVC-36). The call then
     delivers it as CSVC-7 says, at most one in a cycle.
  6. A `rolling_window`, alone or at any depth in what is published,
     crosses a feedback as a window of the same type, which stands at
     the far end in its place. The feedback reads the near window as
     an input of its own, and delivers what that input observes one
     smallest step later. Its first delivery of a window already held
     is a sample, even when a value arrives in the cycle observed. So
     is a later delivery where that input samples the window again
     (END-9). Each such delivery gives the far window what the near
     one held, each arrival time shifted forward by one smallest step.
     It includes a coincident arrival once, even the first. The far
     window ticks without a delta or a removal.
     Its parent, if any, ticks with no update for the window (END-3).
     The run schedules this delivery even when nothing arrived (item 1).
     An ordinary arrival reaches the far window as an arrival one
     smallest step later. This includes the first arrival in a window
     followed from the start of the run and the first in a field of
     a continuing entry where the argument receives an arrival
     (CSVC-44).
     Nothing is delivered where a value only leaves. Each value
     leaves the far window by a window's own rule (the language's
     TYPE-11, END-9), one smallest step after it left the near one,
     and the far window ticks for that exit of its own. So the
     far window holds in each cycle what the near one held one
     smallest step before, and is valid and all valid as the near
     one was then: it may become all valid at its first delivery,
     with no arrival (END-9).

### What an adaptor reads and assigns

- **CSVC-6.** `requestor_id` and `request_id` are core's native types
  for two ids: of one client of a `request`, and of one request. The
  run gives each client a `requestor_id`, and each request a
  `request_id` when it is sent. A request is known by its
  [key](#terms): the tuple of its client's `requestor_id` and its own
  `request_id` (the note's SVC-9, as decided on 2026-12-13). A program
  compares two ids of one type with `==` and `!=`, and uses an id as a
  dictionary's key and as a set's element (the language's TYPE-1). No
  call constructs one, no literal writes one, and neither has
  arithmetic.

  1. `keys`, which an adaptor reads of a `subscribe`, holds a key while
     one client or more holds it. A key is atomic (the language's
     SVC-42), so none is a part of a value: for a key type whose value
     type is V, `keys` is a `set<V>`, and the adaptor assigns a
     dictionary from V to the result type.
  2. A client whose argument changes key leaves the one and joins the
     other in that cycle (SVC-5). A key that one client leaves and
     another joins in one cycle stays: a set's delta does not both
     remove and add it.
  3. `requests`, which an adaptor reads of a `request`, is a
     `dict<tuple<requestor_id, request_id>, Req>`. Each entry holds the
     request's value under its key. Items 4 and 5 give the lifetime
     of the entry. The request is part of no key, so Req
     is any type the language admits for a request (SVC-42), an `f64`
     and a type that no key is written with among them. `map` over
     `requests` gives the adaptor each request.
  4. What a client sends, a key it joins or leaves and a request,
     reaches the adaptor in the cycle it is sent, or, where the
     language delivers it through a feedback, in the cycle after (the
     note's SVC-23). CSVC-25 gives one exception: a request whose
     time-out is due in the cycle a feedback would deliver it.
  5. A request is outstanding from when it is sent until answered or
     cancelled (CSVC-26). The cycle its entry leaves `requests` depends
     on when the adaptor can see the change (CSVC-15, CSVC-25,
     CSVC-36). The entry alone does not say whether the request is
     outstanding.
  6. The adaptor assigns a
     `dict<tuple<requestor_id, request_id>, result<Resp, error>>`. The
     run takes a reply for an outstanding request when the entry
     under its key ticks, subject to CSVC-26. The entry's `ok` or
     `err` is the response's outcome as it stands. Removing an entry
     gives no reply. A tick for a key that is no longer outstanding
     is dropped without failure.
- **CSVC-7.** `response<Req, Resp>` is core's struct of two fields:
  `request`, the request that was sent, and `outcome`, a
  `result<Resp, error>`. The run gives an `err` when a request times
  out (CSVC-26) and delivers at most one response per call in a
  cycle. The others wait (the note's SVC-7 and SVC-8).

  1. The run makes each response from the outcome it took (CSVC-6) and
     the request it kept. An adaptor assigns outcomes and never a
     `response`.
  2. A response is published field by field, each as a `return` of
     its value to an endpoint of the field's type is (the language's
     TIME-7): `request` of the request's value, and `outcome` of the
     outcome. `outcome` ticks in every response (ERR-2), and so does
     `request`, which is atomic (the language's SVC-42): every response
     is a tick. A `response<Req, Resp>` whose Req is an `atomic<V>` is
     no ordinary value type (TYPE-12), and is published so too.
  3. A call receives one response per request unless the client is
     removed (CSVC-36) or the run ends before delivery (CRUN-2,
     CSVC-31). A response already taken then goes undelivered.
  4. Subject to item 3, a response taken where its call has one to
     deliver already is delivered in a later cycle, which the run
     schedules, however many there are and however the adaptor
     assigned them.
  5. See CSVC-25 and CSVC-16 for the cycle and code of a time-out,
     CSVC-26 for the priority of removal, reply and time-out, and
     CSVC-17 for the order of delivery. CSVC-35 gives the cycle of the
     answer, CSVC-27 the cycles of delivery and CSVC-32 the publication
     of the request's entry.

### Simulation

- **CSVC-8.** An adaptor that calls no channel, and a channel that an
  HGL adaptor serves, run in simulation as they run in real time (the
  note's SVC-27, SVC-28). A fed-back value is scheduled alike (SVC-24),
  and an adaptor has the same cycle counts with its channel served in
  HGL as it has with it served natively (SVC-25), where the two make
  the same arrivals and no connector has stopped the native one
  (CSVC-40). An HGL adaptor's arrivals are as a native adaptor's:
  each tick of what it assigns is one, that tick's delta, whatever it
  leaves unset, and so is a loss that is no tick (CSVC-20, item 2). Its arrivals do not collapse, and
  need no rule to: each is made in a cycle, at most one in a cycle,
  and for collapsing is as a native adaptor's offer that is accepted
  while that cycle is under way, which joins no arrival that was
  pending as the cycle began (CSVC-20, item 6). No bound applies to
  the arrivals of a channel that an HGL adaptor serves (CSVC-2).

  1. In simulation the same entry, arguments, configuration and
     bindings give the same cycles and the same publications, under
     the conditions that CRUN-4 gives for the host clock, storage
     observations and open orders.
  2. A simulation starts no native adaptor: one bound in a run written
     `eval` fails admission (SVC-28).

### Native adaptors

- **CSVC-9.** A target implements a native adaptor as code that the run
  makes once for each channel instance that the adaptor serves (the
  note's SVC-30, SVC-31). Whatever the target names them, it has these
  parts, the input entry and the offer only where the channel has that
  direction (SVC-14). The implementation is written for the target, and
  the [connector](#terms) is supplied by the compiler.

  | Part | From | What it is |
  | --- | --- | --- |
  | Options | The run | Each option of the declaration, with the value its `bind` gave or its default, set before `start` is called and fixed for the run |
  | `start` | The implementation | Called in the run's start phase, at most once, and once more for each reset that starts an adaptor that its connector stopped (CSVC-13, CSVC-42) |
  | The input entry, `when` | The implementation | Where the channel has a parameter: called with what is sent on the channel, in the cycle it is sent. What is sent to an adaptor that its connector stopped is given to nothing (CSVC-40) |
  | `stop` | The implementation | Called when the run stops, or when the connector stops the adaptor (CSVC-13): at most once for each `start` |
  | An offer | The connector | Where the channel has a result type: gives the connector a delta of that type, which is the value where the type's delta is its value (CSVC-20). One kind returns at once, accepted or refused, and one waits for room (CSVC-2). Either kind may come with a token (item 9). |
  | A status setter | The connector | Sets the instance's status, with an `error` where it is `failed` (CSVC-4) |
  | A terminal `failed` | The connector | Ends the adaptor, with a `failed` and an `error` of the adaptor's own: its terminal `failed` (CSVC-40) |

  1. A channel with no parameter has no input entry, and its
     implementation lists no `when` (SVC-30). One with no result type is
     given no offer. The entry takes the parameter's type, and an offer
     a delta of the result type (CSVC-20, item 4).
  2. The run calls `start`, the input entry and `stop` of an instance
     one at a time, never two at once, and none of them may block.
     The same holds of the `stop` that a connector brings about
     (CSVC-13, CSVC-42).
  3. An offer that returns at once and a setting, a terminal `failed`
     among them, may be made from any thread. An offer that waits may
     be made from any thread but one on which the run is calling
     `start`, the input entry or `stop`. While
     the instance is closed each does nothing (CSVC-31): before a
     `start`, and from a `stop`, or from the terminal `failed` before
     it (CSVC-40), until a reset starts the adaptor again (CSVC-13).
  4. A `start` that fails in the run's start phase fails that phase
     (CRUN-6). Where that phase fails before it reaches an instance, by
     a node's start or by another instance's, that instance's `start`
     is not called. CSVC-30 gives the phase of a failure, and CSVC-42
     that of a `start` that follows a reset.
  5. A native adaptor is not told the form its channel is received with
     (CSVC-3).
  6. The contract passes no handle to HGL. What the link holds, a
     socket or a session, stays in target code (the language's TIME-6,
     NATIVE-6), and only values of the channel's parameter type and
     deltas of its result type (CSVC-20) cross.
  7. A bound native adaptor is made and started whether or not
     anything calls its channel (the language's SVC-11). A generic
     `bind` gives the adaptor one instance for each instantiation of
     its channel that the run calls, and none for another (SVC-3b).
     CSVC-19 says what the arrivals of an instance that nothing calls
     make due, and CSVC-39 what becomes of its offers.
  8. The order of `start` and `stop` among the run's nodes, what a
     failure names, and when an instance is open are other rules'
     (CSVC-18, CSVC-30, CSVC-31). So are when the input entry is called
     (CSVC-20) and what it is called with (CSVC-33).
  9. An offer may come with a token: an object of target code by which
     the implementation learns that the program has done with what it
     offered. The connector gives each token up once:
     - where a call takes the arrival, when the cycle that took it has
       ended, a cycle that fails among them;
     - where the offer is refused, does nothing (CSVC-31), or is made to
       an instance that no call names (CSVC-39), by the time the offer
       returns;
     - where the run ends first, with the arrival that is dropped
       (CSVC-31, item 3).

     An arrival that stands for several offers holds the token of each
     (CSVC-20, item 5). Under `conflate` the one pending holds one
     token, the last that came with an offer merged into it. The one
     before is given up as the next merges in, since nothing bounds how
     many do (CSVC-11). Where that is an offer held beside a cycle's
     candidate, the two merge as the cycle ends (CSVC-11, item 4), and
     the token before goes when it has ended. So under `conflate` a
     token given up does not say that the program has had the offer.

     The tokens that the end of one cycle gives up go one after
     another, in the order in which their offers were accepted,
     whichever instances of the run accepted them. An offer that waited
     is accepted when it is let in. The tokens that the end of the run
     gives up go in that order too, those of a cycle that failed among
     them.

     A token is no part of the delta. Where CSVC-20 says that an
     arrival or an offer is a delta and nothing else, it speaks of what
     crosses the channel, and a token does not cross it. It counts
     against no bound. Offers collapse as they would without one, no
     form gives it to HGL, and none is recorded. Giving one up runs code
     of the implementation's, on any thread, and also after its `stop`
     or after the `start` of a reset. That code may neither block nor
     fail. It may make a setting and an offer that returns at once (item
     3), and no offer that waits.

     The connector does not bound the tokens that one arrival holds: an
     offer that collapses adds nothing to what `max_pending` counts
     (CSVC-2, item 6). While no cycle takes the arrival, as where the
     call is not live (CSVC-19), each such offer with a token adds one.
     To bound them is the implementation's affair. It can count the
     tokens it has offered that are not yet given up and, at a limit of
     its own, make no further offer with a token until one is given up.
     An offer with no token adds none.

  Illustration, the note's C++ shape, here for
  `channel fix_channel(send: Msg) -> atomic<Msg>` and
  `native adaptor fix_socket{host: str, port: i64} serves fix_channel`
  of
  [`examples.market`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#model),
  which declares `Msg`.
  The names are the target's, and no rule:

  ```cpp
  struct FixChannelConnector {             // supplied by the compiler
      bool try_send(Msg value);            // any thread; false: refused
      void send_blocking(Msg value);       // waits for room; not from start(),
                                           // stop() or on_input()
      void set_status(ChannelStatus status);   // any status but failed
      void set_failed(Error error);            // failed, with its error
      void end_failed(Error error);            // a terminal failed: the
                                               // adaptor ends

  };

  struct FixSocket : FixChannelConnector { // written for the target
      std::string host;                    // options, set before start()
      int64_t port;

      void start();
      void stop();
      void on_input(const Msg& value);     // the hook `when`
  };
  ```

## Rules from CSVC-10

Each is agreed, by the owner's decisions of 2026-12-13 and of
2026-12-20 (hgl_core#566). That CSVC-20 keeps its test of what a call
sends is the architect's decision of 2026-12-20, following the
owner's.

| Subject | Rules |
| --- | --- |
| Arrivals and the bound | CSVC-10, CSVC-11, CSVC-12, CSVC-19, CSVC-20, CSVC-39, CSVC-33 |
| Status | CSVC-21, CSVC-22, CSVC-13, CSVC-38, CSVC-34, CSVC-40, CSVC-42 |
| Ids, keys and requests | CSVC-14, CSVC-23, CSVC-24, CSVC-29, CSVC-15, CSVC-32 |
| Time-outs and responses | CSVC-25, CSVC-26, CSVC-35, CSVC-16, CSVC-17, CSVC-27, CSVC-36 |
| Publication | CSVC-43, CSVC-44, CSVC-45, CSVC-46, CSVC-47 |
| The life of a native adaptor | CSVC-18, CSVC-30, CSVC-31 |

### Arrivals and the bound

- **CSVC-10.** A native adaptor whose `bind` writes no `max_pending`
  has a default bound of `10_000` (decided on 2026-12-13). Its queue
  holds no more pending arrivals than that, and an offer at it is
  refused or waits as at a bound that is written (CSVC-2). No
  `max_burst` is compared with the default (the language's SVC-16):
  one above it is accepted and is never reached, since a cycle takes
  no more than is pending (decided on 2026-12-20).
- **CSVC-11.** Under `conflate` an instance holds at most one
  [pending composition](#terms) as each cycle begins. It counts as
  one pending arrival for scheduling and bounds. A native adaptor's
  bound refuses nothing under this form. Each new arrival merges
  into the pending composition, except as item 1 says. The changes
  compose in arrival order, the later winning wherever both change
  one thing.

  The pending composition records how to change the result. The
  take resolves it against the result then held, starting empty for
  a restarted child (CSVC-19, item 4). This yields the one arrival
  delivered, a `delta<R>` with the net effect of the changes in
  order (TIME-7, END-5). No intermediate change is published.

  Where one arrival removes a dictionary entry and the next sets it
  again with fewer fields, the delivered delta names the key in
  `updated` alone and the fields the entry lost in `removed`.
  A dictionary, struct, set or list delta leaves what it does not
  name (decided on 2026-12-20). Where the delta is the value, as
  for a scalar or an `atomic<V>` whose V is not nullable, the last
  value alone is delivered (CSVC-3, item 7). So
  deltas merge until the call takes them, whether or not two of them
  conflict: this is not the collapsing of CSVC-20, item 5, which
  `conflate` has in no case. That holds for an offer of either kind to
  an open instance (CSVC-31) and for what an HGL adaptor assigns
  (CSVC-12), with the call live or not (CSVC-19). This excepts CSVC-2,
  item 3.

  1. The pending composition at the start of a cycle is its candidate.
     Until the call takes it or the cycle ends, new arrivals merge
     only with each other in a second composition.
  2. Both count as pending meanwhile and neither is refused. Even
     under `max_pending: 1` a native adaptor's queue then holds two.
     This excepts CSVC-2's bound for that part of the cycle alone.
  3. Where the call takes the candidate, the second composition,
     if any, stays pending and makes the next cycle due (CSVC-1).
     Further arrivals before that cycle merge into it.
  4. Where the call is not live, the candidate stays pending. At
     cycle end the second composition, if any, merges into it in
     order. An HGL adaptor's arrival joins at cycle end too (CSVC-12).
- **CSVC-12.** An arrival that an HGL adaptor makes (SVC-9) is pending
  from the end of the cycle it is made in. The run holds it, and no
  bound applies to it: `max_pending` is for a native adaptor's queue
  alone (CSVC-2). Where a cycle ends with the instance's call live
  (CSVC-19) and an arrival pending, one made in that cycle or one that
  an earlier cycle left, a take is due one smallest step later, and the
  run schedules that time as it does a fed-back value's (CSVC-5), in
  simulation and in real time alike.

  1. An HGL adaptor makes at most one arrival in a cycle. One made with
     the call live and no other pending is taken by the next cycle
     under every form, where the call is live in that cycle too
     (CSVC-19).
  2. While the call is not live its arrivals gather, each behind those
     before it. None is refused and none is dropped, but under
     `conflate`, where each merges into the one pending (CSVC-11).
  3. A call that is live again with arrivals pending (CSVC-19) takes
     as its form says (CSVC-3) in that cycle and then in consecutive
     cycles, each one smallest step after the one before, until none is
     pending: each cycle that leaves one pending schedules the next,
     with nothing newly assigned. An arrival made behind others is
     taken in its turn: under the plain call after every one before
     it, and so not by the next cycle.
  4. No arrival that an HGL adaptor makes collapses. Collapsing is a
     connector's queue's (CSVC-20, item 5), and an HGL adaptor has
     none. Its arrivals need no such rule: each is made in a cycle,
     at most one in a cycle (item 1), and for collapsing is as an
     offer accepted while that cycle is under way (CSVC-20, item 6;
     CSVC-8).
- **CSVC-19.** A channel call that is not live in a cycle, one in a
  branch not selected in it (the language's CTRL-2, SVC-40), takes
  nothing and sends nothing in it. This excepts CSVC-3, items 1 and 2,
  and the cycle that CSVC-1 has a pending arrival make due (item 2). The
  arrivals a cycle may take are fixed as it begins (CSVC-1, CSVC-3).
  Whether the call is live in it is known only where the cycle
  evaluates the branch's selector (the language's TIME-2), and the call
  takes there, from those arrivals. Until it takes them, or the cycle
  ends, they stay pending and, on a native adaptor's queue, count
  against the bound (CSVC-2), and an arrival accepted meanwhile joins
  behind them. Under `conflate`, CSVC-11 says how the one pending as the
  cycle began is kept.

  1. While its call is not live an instance still gains arrivals:
     offers to it while it is open (CSVC-31), up to the bound of its
     native adaptor, and what an HGL adaptor assigns (CSVC-12), with no
     bound. Under `conflate` it gains them as CSVC-11 says.
  2. Pending arrivals make a cycle due (CSVC-1, CSVC-3) and schedule a
     time (CSVC-12) only while the call is live, as the cycle last
     completed left it. While it is not, they make none due and
     schedule none, however many are pending and whenever each was
     made. A cycle that was due or scheduled for a take still runs
     where the call is no longer live in it: it takes nothing, and
     nothing is due after it on the arrivals' account.
  3. The call takes as CSVC-3 says in the first cycle it is live again,
     and what that cycle leaves pending makes the next one due: as
     CSVC-1 says where a native adaptor serves the instance, and at the
     time CSVC-12 schedules, one smallest step later, where an HGL
     adaptor does.
  4. Its result, as a branch's, is the language's (CTRL-2, CTRL-13):
     that of a child started again holds no value until the call
     takes, which excepts CSVC-3, item 4. The plain call and
     `conflate` then publish what they take to it as that change
     (CSVC-3, item 7): it holds what the arrival names and no more,
     and nothing keeps what it held before. That is so whatever
     serves the channel: an HGL adaptor's arrival is the delta of its
     tick, or the removals of a loss that is no tick (CSVC-20, items 2
     and 4; the language's SVC-16e), and brings no whole value again.
     The sizes of lists in it count from the arrivals made before it,
     and a child that starts again changes nothing in that.
     `burst`
     publishes its list there, an atomic, and keeps no value of the
     result type before the child starts again or after (CSVC-3, item
     7).
  5. What the call sends is CSVC-20's: nothing in a cycle in which it
     is not live, and its argument, where that is readable whole, in
     the cycle its branch starts.
  6. An instance that no call names, one bound and called by no
     adaptor (CSVC-9), has no call, so none that is ever live: item 2
     holds of it for the whole of the run. Its pending arrivals make no
     cycle due and schedule no time, and nothing takes them. Its status
     is published and its settings are delivered as any instance's are
     (CSVC-22, CSVC-13). CSVC-39 says what becomes of what is offered
     and assigned to it.
- **CSVC-20.** What crosses a channel toward the graph is a delta
  value (item 4). What a call sends crosses whole: a tick sends only
  where it leaves the argument [readable whole](#terms). That it is
  valid, or all valid one level deep (END-7), is not enough.

  1. A channel call sends in each cycle in which it is live (CSVC-19),
     its argument counts as modified for it, and the argument is
     readable whole. It sends the value so read, whatever part of it
     ticked. The argument counts as modified where it ticks, and, for
     a call in a branch, in the cycle the branch starts with the
     argument already valid, published in that cycle or not (the
     language's CTRL-2, SVC-40). CSVC-33 says what a value sent
     gives what serves the channel.
  2. What an HGL adaptor assigns to the channel it serves makes an
     arrival in each cycle in which it ticks: the delta of that tick,
     whatever it leaves unset (decided on 2026-12-20). The test of
     item 1 is not made of it: a tick that is `delta<Pair>(a: 1)`,
     for the [`Pair`](#examples) of the examples,
     makes an arrival, to a result that holds no `b` among them, as a
     native adaptor's offer of that delta is one.

     It makes one too in a cycle in which what it assigns goes from
     valid to not valid and held a part, though that loss is no tick
     (TIME-7, the language's SVC-16e). The delta names as removed each
     key, member, field or position that was held, and has the size of a
     list as said below. It is held, taken, given to
     `burst` and merged under `conflate` as any other arrival of an
     HGL adaptor (CSVC-3, CSVC-11, CSVC-12). What publishes whole, as
     a scalar or an `atomic<V>`, has no part to remove, and its loss
     makes none. Nor does a loss in an instance that no call names
     (CSVC-39).

     Each arrival that an HGL adaptor makes gives the size of a
     `list<V>` that it sets or changes where that differs from the size
     that the earlier arrivals leave, and nowhere else. That excepts
     END-5, by which a delta gives a size that changed in its cycle. A
     list that is not valid can change its size with no tick, so with
     no arrival (TIME-7), and the next one that sets the list then gives
     the size. So does one that sets a list which the other end has
     dropped, though the list's own size never moved. Where the sizes
     agree `size_modified` is null, also where the tick itself brought
     the size back.

     The earlier arrivals are all that the adaptor has made, taken or
     not. The size that they leave counts from zero where none gave the
     list, and again after one that names as removed a key, a field or a
     position that holds the list. One that removes the list's own
     positions and gives no size leaves the size as it was; one that
     gives a size leaves that size, also where it is the arrival of a
     loss. Let a list of two positions have a value at position 1 alone.
     Shortened to one position it stops being valid, and the arrival is
     `delta<list<i64>>(removed: {1,}, size_modified: 1)`, which leaves
     one position. Where the list is now shorter than the size left
     before, `removed` names the positions dropped from it, as for any
     shrink (END-3). All this holds for a list at any depth of what is
     assigned. Where these rules call an arrival the delta of its tick,
     it is that delta with these sizes. A native adaptor's arrival has no
     size added or taken away: it says what was offered.

     Nothing else has this gap. A fixed list keeps its size. A struct
     and a tuple have only their parts, and a set has nothing while it
     is not valid. A dictionary can gain or lose a key whose entry holds
     no value, and no delta names that key, the dictionary valid or not:
     the other end has the entry from when it holds a value. Whatever
     becomes valid in any of them is named in that cycle.
  3. A tick of the argument that item 1 does not send sends nothing,
     a tick while the call is not live among them. It is no failure, and nothing
     waits on its account: the next tick that leaves the argument
     readable whole is sent as item 1 says, and so is what the
     argument holds when the call's branch next starts.
  4. What crosses toward the graph is carried as a delta value (the
     language's TYPE-16), which for a scalar, and for an `atomic<V>`
     whose V is not nullable, is the value. Each offer, and each arrival an HGL
     adaptor makes (item 2), is one such delta (decided on 2026-12-20).
     Under `conflate` the take resolves the pending composition
     into a single delta of that same type (CSVC-11). The plain call and
     `conflate` publish the arrival they take to the result as that
     change, and `burst` gives each that it takes as a member of its
     list and applies it to nothing (CSVC-3, item 7).

     An offer gives a delta of the result type, and nothing else: a
     connector's queue is given deltas only (decided on 2026-12-20).
     One that is accepted (CSVC-2, CSVC-31) is held as offered: an
     arrival of its own, or collapsed into the one before it (item
     5), or merged into the pending composition under `conflate`
     (CSVC-11).
     A delta has no required field, and the test of item 1 is of what
     a call sends and is made of no offer (CSVC-3, item 7).

     An arrival that an HGL adaptor makes (item 2) is the delta of
     its tick, as the language's TIME-7 has that tick, or the removals
     of a loss that is no tick (the language's SVC-16e), with the sizes
     of lists that item 2 gives. So its
     removals cross, that of the last valid part included. A dictionary that gains `"a"` in one cycle and
     `"b"` in a later one makes two arrivals, each of which sets its
     key. One that is published whole as `{"a": 1}` and then as
     `{"b": 2}` drops `"a"` (TIME-7), and its second arrival sets
     `"b"` and removes `"a"`. An arrival that leaves nothing to
     publish is taken and is no tick (CSVC-3, item 3). An HGL
     adaptor's arrival collapses with none (CSVC-12), and merges
     under `conflate` (CSVC-11).

     Replacement is the channel's type (decided on 2026-12-20). A
     service whose arrivals are to replace what was there declares an
     atomic result type, as `atomic<dict<str, i64>>`, whose delta is
     its value. Each arrival is then the dictionary. None collapses
     with another (item 5), and each is delivered. Each take of the
     plain call leaves the result holding that dictionary alone.
     `burst` gives each as a member of its list, and its result
     holds no dictionary (CSVC-3, item 7). Under `conflate` the
     later replaces the one pending (CSVC-11), and the take leaves
     the result holding that one alone. For a dictionary, a
     struct, a set or a list, what serves a channel removes what is
     to go, by a delta that names it.

     The send direction keeps its test (the architect's decision of
     2026-12-20, hgl_core#566): a call sends only where its argument
     is readable whole (item 1). A native adaptor's input entry takes
     a value of the parameter's type (CSVC-9), and an HGL adaptor's
     read of what is sent is given the same (CSVC-33).
  5. A connector's queue holds deltas. Under `conflate` it keeps
     the pending composition for each delivery (item 4, CSVC-11).
     It keeps no result value for a delta to change (decided on
     2026-12-13). It
     collapses deltas as it fills (decided on 2026-12-20). A delta of
     a dictionary, a struct, a set or a list that the connector
     accepts [collapses](#terms) into the last pending arrival of its
     instance where two things hold: the two do not
     [conflict](#terms), and item 6 does not fix that arrival. It
     then adds no arrival, and nothing more counts against the bound
     (CSVC-2): the one arrival is the delta that names what the two
     name, and changes the result as the two would have, taken in
     order. Every other accepted offer is an arrival of its own,
     behind those pending: one accepted where none is pending, or
     while item 6 fixes the last pending; a delta that conflicts
     with the last pending; and a delta of any other type, a
     scalar's, an atomic's, a tuple's and a nullable's among them. A
     delta collapses when it is accepted, or never: none joins an
     arrival earlier than the last, and no two pending arrivals are
     joined later. Collapsing is required, and is the only behaviour:
     a connector collapses wherever this item has it and nowhere
     else, so the same offers, accepted at the same points between
     the same cycles, leave the same arrivals in every
     implementation. `conflate` alone differs: there a new arrival
     merges into the one pending, conflict or none (CSVC-11).

     Two deltas conflict where the later names a part that the
     earlier names, and an arrival that stands for several names what
     each of them names. The parts are the result type's own, and
     nothing within one is compared: two deltas of a
     `dict<i64, Pair>`, for the [`Pair`](#examples) of the examples,
     that name one key conflict, though they name
     two fields of its entry. Two keys, or two members, are one where
     the collection takes them as one (TYPE-16).

     | The result type | The parts that a delta names (the language's TYPE-16) |
     | --- | --- |
     | A dictionary | Each key of its `updated` and of its `removed` |
     | A struct | Each field whose property in it is not null and each field it removes (TYPE-16i) |
     | A set | Each member of its `added` and of its `removed` |
     | A list, sized or not | Each position of its `updated` and of its `removed`. One whose `size_modified` is not null names every position, so it conflicts with every delta that names one (decided on 2026-12-20) |

     A delta that names nothing, as `delta<dict<str, i64>>()`,
     conflicts with nothing. It joins the last pending arrival, where
     item 6 does not fix that one, and the arrival stands as it was.
     Otherwise it is an arrival, and TIME-7 says whether its take is
     a tick (CSVC-3, item 3). A list's delta that sets its size
     shortens or extends the result that takes it (TYPE-16): a list's
     size is a part that a delta may set.

     It follows from the bound that collapsing needs room on the
     queue: at the bound no offer is accepted (CSVC-2, item 3), so
     none collapses. Under `max_pending: 1` one pending arrival fills
     the queue, and each delta that is accepted is an arrival of its
     own: the reader is given them delta by delta, none collapsed.
     `conflate` is apart, as the bound refuses nothing under it
     (CSVC-11).

     No take merges (CSVC-3, item 7): the plain call takes the
     earliest arrival, and `burst` those that were pending as its
     cycle began, the earliest `max_burst` of them where it writes
     one, each as it is held.
  6. The arrivals that were pending as a cycle began are fixed while
     that cycle is under way (CSVC-1, CSVC-3, CSVC-19): a delta
     accepted meanwhile collapses into none of them, whatever parts
     it names. It is an arrival behind them, and a later delta
     collapses into it as item 5 says. Once the cycle has ended, a
     delta collapses into the last pending arrival as item 5 says,
     one that the cycle left pending included. What merges with an
     arrival under `conflate`, and whether a call takes it, are the
     rules of those (CSVC-11, CSVC-19).
  7. This rule is for every channel that the language admits (SVC-41):
     one whose types are written with no `rolling_window` and no
     `signal` at any depth, the argument of a `delta` aside (TYPE-12),
     and whose parameter is no `T?` of a T that is no ordinary value
     type (TYPE-14). A `delta<dict<i64, rolling_window<i64, 2>>>` is an
     ordinary value type (TYPE-16), and a value of it crosses as any
     other does.
  8. Which result types `burst` admits is the language's (SVC-16):
     those that have a delta (TYPE-16).
- **CSVC-39.** An instance that no call names (CSVC-19, item
  6) holds no arrival. An offer to it while it is open is accepted and
  its value is dropped: none is refused and none waits, whatever the
  bound. What an HGL adaptor assigns to it makes no arrival. This
  excepts, for such an instance, the sentences for which an accepted
  offer and an assigned value are arrivals (CSVC-2, item 2,
  CSVC-3, item 7, CSVC-8, CSVC-12, CSVC-19, item 1, CSVC-20, items
  2, 4, 5 and 6, and CSVC-21, item 3).
- **CSVC-33.** Each instance of a channel that has a
  parameter has one connection of the parameter's type, which holds
  what was last sent on it. A value that the call sends (CSVC-20) is
  published to that connection as a `return` of the value is (the
  language's TIME-7), and is given to what serves the channel only
  where that publication is a tick. A channel with no parameter has no
  such connection: nothing is sent on it, and what serves it is given
  nothing (SVC-14, CSVC-9).

  1. An HGL adaptor reads that connection as what is sent (SVC-9). A
     native adaptor's input entry is called with the value sent, once
     for each such tick (CSVC-9).
  2. A scalar and an atomic tick with every value sent, one equal to
     the one before it included. A value that leaves nothing to
     publish, an empty list sent after an empty list or a set with the
     members the connection holds, is given to neither kind of
     adaptor: nothing is modified, and the input entry is not called.
     This excepts CSVC-3, item 6, and CSVC-9's input entry for such a
     value. No status changes the test (CSVC-21).
  3. So a native adaptor and an HGL one that serve one channel are
     given the same values in the same cycles (CSVC-8), but for a
     native adaptor that its connector has stopped: such a one is
     given nothing while it is stopped (CSVC-40), and CSVC-42 says
     what it is given in the cycle of the reset that starts it again
     and by the first send after it.

### Status

- **CSVC-21.** The run sets no status and acts on none: the native
  adaptor is responsible for its own.

  1. A refused offer adds no arrival and changes nothing in the run: no
     status and no failure. What the native adaptor does next is its
     own: it may keep the value and offer it again, or drop it.
  2. For a full bound it cannot deal with (CSVC-2), it is the native
     adaptor that sets `failed`.
  3. A status changes neither what is given nor what is accepted: what
     the adaptor sends is given to what serves the channel, and an
     accepted offer is an arrival, collapses into one (CSVC-20) or,
     under `conflate`, merges into the one pending (CSVC-11), under
     one status as under another.
     CSVC-33 has a send that is given to nothing: that is so
     under every status, `connected` among them.
  4. The stop of a link that flaps is the connector's, and the end
     that a native adaptor makes of itself is its own: neither is the
     run's (CSVC-13, CSVC-40). From a terminal `failed` until a reset
     nothing is given and nothing is accepted (CSVC-40): that is the
     adaptor's end, and no status's doing.
- **CSVC-22.** The status of an instance that a native adaptor serves
  is `not_connected` when the graph starts, and is published then
  as a constant is. It is published whether or not anything reads it,
  and its publication schedules the run's start, as a node that
  publishes when the graph starts schedules itself (the language's
  TIME-7).
  A run with such an instance has a cycle at its start where it reaches
  evaluation and CRUN-2 allows a cycle at that time. One whose `end` is
  its start, a `length` of `0us`, has none: no cycle runs at or after
  `end`, and the status is then delivered to nothing.
- **CSVC-13.** Each setting of an instance is delivered in a cycle that
  begins after it is made. A native adaptor's setting makes that cycle
  due as its arrival does (CSVC-1). The settings of one instance are
  delivered in the order set, one in a cycle, and the first of them in
  a cycle after the one at the run's start, which publishes the status
  CSVC-22 gives where the run has that cycle.
  Settings of two instances have no order between them, and one cycle
  may deliver one of each.

  1. Each setting is a tick of the status, one equal to the status
     before it included. None is dropped or merged, but those that a
     terminal `failed` discards (CSVC-40).
  2. A setting is no arrival: it does not count against `max_pending`,
     and no form applies to it.
  3. A setting and an arrival have no order between them. CSVC-3 alone
     says what a cycle takes, so a cycle may take an arrival that was
     offered after a setting a later cycle delivers.
  4. The error of a `failed` is delivered in the cycle its setting is,
     and read as the language's SVC-33 says.
  5. The settings of a native adaptor wait for delivery on a queue of
     its [connector](#terms)'s, as its arrivals do, and the number that
     wait is the signal of a link that flaps. Each native adaptor has a
     limit on its status changes, set where it is bound, with a default
     (the language's SVC-20). The connector detects a link that passes
     the limit and stops the adaptor. The run does not decide it
     (CSVC-21).
  6. An adaptor so stopped stays stopped until it is reset, and so
     does one that ended itself with a terminal `failed` of its own:
     its connector stops it in the same way (CSVC-40). Only an
     adaptor that its connector stopped is started again, and only an
     explicit reset starts it: the start of a child that its call
     stands in (the language's SVC-40) starts none. The language says
     how a reset is written (SVC-47). CSVC-40 says what a reset
     starts the adaptor with, and CSVC-42 the cycle of its `start`.
  7. An HGL adaptor has no connector: no queue of settings and no
     limit. A setting that it makes of the channel it serves (the
     language's SVC-34) is made in a cycle of its graph and delivered
     in a later one, as every setting is. It is no outside event, and
     makes no cycle due as one does (CSVC-1): CSVC-38 gives the
     cycle that delivers it and what schedules that cycle.
- **CSVC-38.** A setting that an HGL adaptor makes (CSVC-13,
  item 7) is delivered in the cycle one smallest step after the one it
  is made in. The run schedules that time as it does a fed-back value's
  (CSVC-5), in simulation and in real time alike. An HGL adaptor makes
  at most one setting of an instance in a cycle, so none waits behind
  another.
- **CSVC-34.** The limit of CSVC-13 is a number of settings: the
  `max_status_pending` that the adaptor's `bind` writes, or 100 where
  it writes none (the language's SVC-44). The settings of an instance
  wait on a queue of their own, and a setting made while that many wait
  finds it full. That setting is the last: the adaptor ends with a
  final `failed`, whose `error` has the code `channel.flapping`, in
  place of what was set, and the connector stops the adaptor (CSVC-13).
  This excepts CSVC-13, item 1, for that one setting. That `failed` is
  terminal: CSVC-40 says what it leaves, and CSVC-42 when `stop` is
  called.
- **CSVC-40.** A [terminal](#terms) `failed` is one with which its
  adaptor ends. The contract has two. One is the final `failed` of
  CSVC-34, with which a connector stops an adaptor whose link flaps.
  The other is a native adaptor's own (decided on 2026-12-20): its
  connector has a part by which the adaptor ends itself, with a
  `failed` and an `error` of its choosing (CSVC-9), and the connector
  then stops the adaptor as it stops one that flaps (CSVC-13). A
  `failed` that an adaptor sets with its status setter is an ordinary
  setting, after which its link may go back to `connecting` (CSVC-4),
  and an HGL adaptor sets no other (the language's SVC-49). This rule
  says what a terminal `failed` leaves and what a reset starts with
  (decided on 2026-12-13), for the two alike.

  1. A setting waits from when it is made until the cycle that
     delivers it begins. An ordinary setting is delivered in its
     order, one in a cycle (CSVC-13).
  2. A terminal `failed` discards the settings of its instance that
     still wait, and is delivered next: in the first cycle that
     begins after it is made and that CSVC-13 lets deliver a setting,
     so in none before the one after the run's start. It makes that
     cycle due as any setting does (CSVC-13). The discarded settings
     are never delivered. This excepts CSVC-13, item 1, for them. A
     setting whose cycle had begun waits no longer and is delivered
     in that cycle.
  3. Only settings are discarded. An arrival that the connector
     accepted before the terminal `failed` stays pending as any
     arrival does. Whether and when a call takes it, and what merges
     with it under `conflate`, are the rules of those as they stand
     (CSVC-3, CSVC-11, CSVC-19, CSVC-39). A run that ends first drops
     it (CSVC-31, item 3).
  4. From the terminal `failed` until a reset, what is sent is
     dropped, in either direction. The instance is closed from that
     setting (CSVC-31): an offer adds no arrival, and a setting does
     nothing, so no setting follows a terminal `failed`. What the
     call sends is given to nothing: the input entry is not called
     with it. None of these is a failure, and nothing of them is
     kept for a reset. This excepts CSVC-3, item 6, and CSVC-21, item
     3, for those sends.
  5. A reset (CSVC-13, item 6) of an adaptor that a terminal `failed`
     ended starts it again with an empty status queue. None of the
     settings that the terminal `failed` discarded comes back. Where
     the terminal `failed` has been delivered, none waits: the
     settings that the adaptor makes from that `start` on are the
     first to wait, and the limit of CSVC-34 counts them alone. The
     instance is open again from that `start` (CSVC-31): offers and
     settings are accepted again. Where a reset comes while the
     terminal `failed` still waits, the reset gives way (CSVC-42,
     item 3).
  6. When the `stop` and the `start` of a reset are called, what a
     failure of each fails, and what the call sends in the cycle of
     the reset are CSVC-42's.
  7. A terminal `failed` that an adaptor makes of itself waits behind
     no setting, and the limit of CSVC-34 is not applied to it: it
     discards what waits (item 2), however many do. Its `error` is
     the adaptor's, and the calling adaptor reads it as it reads any
     `failed` (CSVC-13): nothing but the `error` tells a terminal
     `failed` from an ordinary one. One made where the instance is
     already closed, after another terminal `failed` among them, does
     nothing (item 4).
- **CSVC-42.** The calls that a terminal `failed` (CSVC-40) and the
  reset after it bring about, and what the call sends about the
  reset.

  1. A terminal `failed` may be made wherever the instance is open,
     the connector's in place of the setting that finds the queue
     full (CSVC-34) and an adaptor's own alike: in the run's start
     phase, in a cycle or between two (CSVC-9, CSVC-18). The instance
     is closed from it, whatever call of the instance is under way
     (CSVC-40, item 4), and the `stop` is called after it.
  2. That `stop` is called as CSVC-9, item 2, has an instance's calls
     made, though the connector brings it about: with no other call of
     the instance under way. It is not called inside the instance's
     `start` or input entry, nor while either runs: where the setting
     is made in such a call, or by another thread during one, `stop`
     is called once that call has returned. Where that call is a
     `start` that fails, no `stop` is called, as CSVC-18 has of the
     run's stop, and the failure is that `start`'s (CSVC-30). A
     failure of the `stop` fails the run in the phase in which it is
     called (CRUN-6): start where that phase is not over, evaluation
     while the run is under way, and stop once the run is stopping.
     This excepts CSVC-30's phase for it. A start phase that so fails
     reaches no later instance, as one that a `start` fails does
     (CSVC-9, item 4).
  3. A reset starts the adaptor only once its terminal `failed` is
     delivered. One in a cycle before the cycle that delivers it, the
     cycle at the run's start among them (CSVC-13), starts nothing,
     and is not kept: it leaves the terminal `failed` waiting, and no
     `start` is called for it (CSVC-9). So a terminal `failed`
     is always delivered where the run has a cycle for it, and a reset
     that starts the adaptor finds no setting waiting (CSVC-40, items
     2 and 5). A reset in the cycle that delivers it,
     or in a later one, has the adaptor's `start` called in the cycle
     of the reset, after that `stop` has returned, and the instance is
     open from then (CSVC-40, item 5). A `start` that fails there
     fails the run in evaluation, and not in its start phase: this
     excepts CSVC-30's phase for it.
  4. What the call sends in the cycle in which a reset starts the
     adaptor again is given to nothing, as on the closed instance
     (CSVC-40, item 4): the input entry is called with what the call
     sends from the next cycle on. A reset sends nothing of itself,
     and the adaptor is given the argument when the call next sends
     it (CSVC-20). This excepts CSVC-3, item 6, CSVC-9's input entry,
     CSVC-21, item 3, and CSVC-33 for the sends of that cycle.
  5. Where CSVC-33 gives the instance a connection, a send that is
     given to nothing is not published to it, and the terminal
     `failed` leaves it holding no value. So the first value sent
     after a reset is given to the adaptor, one equal to what was
     sent before the stop included: its publication is a tick.
  6. A reset of an adaptor that is not so stopped starts nothing
     (CSVC-13, item 6, the language's SVC-47), and item 4 drops no
     send for it: what the call sends in that cycle is given to the
     adaptor as in any other (CSVC-9, CSVC-33). A reset that item 3
     has start nothing is of a stopped adaptor, and what the call
     sends in its cycle is given to nothing (CSVC-40, item 4).

### Ids, keys and requests

- **CSVC-14.** No two clients of one run have equal `requestor_id`s,
  whatever their interfaces and instances, and no two requests of one
  client have equal `request_id`s. Neither id is given again: a
  `requestor_id` once its client is removed, and a `request_id` once
  its request is no longer outstanding. So no two requests of one run
  have equal keys, and a reply that comes after its request is no
  longer outstanding is dropped (CSVC-6) and answers no later request,
  one that the same client sends with an equal value among them.
- **CSVC-23.** A `requestor_id` and a `request_id` have no order and no
  arithmetic. Each converts to `str`, by `convert<str>`, so that a
  program prints one and writes one with `format` (FMT-5), and to or
  from no other type, the other id's among them. The text is the
  implementation's: equal ids of one type give equal text and unequal
  ids unequal text, and nothing more of it is stated. OPS-4's table of
  conversions has the row of each.
- **CSVC-24.** `keys` and `requests` are valid from when the adaptor's
  graph starts, and empty then: with no key and no request each is
  still valid.
- **CSVC-29.** A client holds a key only while its argument
  is valid, and the key is the argument's value. A key is atomic (the
  language's SVC-42), so a valid argument has a whole key, and no
  argument has a part of one.

  1. A client whose argument stops being valid, that of a temporal `if`
     with no `else` among them (the language's CTRL-13), leaves its key
     in that cycle and holds none.
  2. It joins the key its argument holds in the first cycle the
     argument is valid again.
  3. The key leaves and joins `keys` as for any client that leaves and
     joins (CSVC-6): in that cycle, or through a feedback in the cycle
     after.
  4. The feedback on `keys` adds no delay to a tick of the assigned
     stream. When the selection first designates an endpoint or
     changes to one, the client samples that endpoint if it is valid
     in that cycle (the language's SVC-37, TIME-10). A window at any
     depth in the sample follows END-9. The client already follows
     an invalid endpoint under a present key. While the selection
     stays the same, the client receives each tick in the cycle it
     occurs. An ordinary arrival that makes a window valid keeps
     its delta.
- **CSVC-15.** A request answered by a response the run takes from what
  its adaptor assigns (CSVC-6) leaves `requests` in the cycle one
  smallest step after the one that response was taken in, which the
  run schedules. The adaptor has already read `requests` in the cycle
  it answers. Where the time-out is due in that cycle, the entry
  has already left or was never added (CSVC-25). Its removal
  schedules no further cycle.
- **CSVC-32.** The value of a request's entry of `requests`
  is published once, where the entry is added, as a `return` of the
  request's value to an endpoint of Req is (the language's TIME-7), as
  the `request` of its response is (CSVC-7). The entry does not tick
  again: each request has an entry of its own (CSVC-6), which holds the
  request's value until it leaves.

### Time-outs and responses

- **CSVC-25.** A request's time-out is due at the request's evaluation
  time plus its `timeout`. The run schedules that time unless the
  request is answered or cancelled earlier (CSVC-35, CSVC-36).
  As the due cycle begins, the entry leaves `requests`, with or
  without a feedback. The adaptor does not read it in that cycle,
  even if the client is removed or the adaptor replies in it.
  The deadline is known when the cycle begins. What ends the
  request in that cycle is decided by CSVC-26.

  1. A time-out runs on evaluation time, in simulation and in real time
     alike. In real time its cycle runs as CRUN-5 says.
  2. Where that cycle is the one in which a feedback would add the
     entry, the entry is never added: `requests` has no entry for the
     request and does not tick on its account. This excepts CSVC-5,
     item 2, and CSVC-6, item 4, for that entry.
  3. A `timeout` is more than zero: the language rejects any other
     (SVC-7). So the time is always later than the request's own cycle
     (CRUN-3).
- **CSVC-26.** For each outstanding request the first condition
  that holds in a cycle decides its one outcome, whatever the ranks.

  1. The client is removed. The request is cancelled (CSVC-36).
     The run drops any reply for it and gives no time-out response.
  2. The entry for the request ticks in what the adaptor assigns.
     The run takes that reply, even if the time-out is due and the
     entry has already left `requests` (CSVC-25).
  3. The time-out is due. The run takes the time-out response
     (CSVC-16).

  If none holds, the request stays outstanding. A response taken in
  an earlier cycle already answered the request (CSVC-35).
- **CSVC-35.** A request is answered in the cycle its response is
  taken, whenever that response is delivered (decided on 2026-12-13).
  So a request
  whose response waits for delivery (CSVC-7) does not time out. Once a
  request is answered, its time-out schedules no time: that time has a
  cycle only where something else is due at it (CRUN-4).
- **CSVC-16.** The `err` of a time-out is an `error` with the code
  `request.timeout`.
- **CSVC-17.** Each response belongs to its request, and a call is
  delivered at most one response in a cycle: the others taken for it
  wait. Where more than one could be delivered to a call in a cycle,
  the run delivers one of them. It makes a light best effort to deliver
  in the order the requests were sent, by the time it received each
  for example, and guarantees no order: a program relies on none.
- **CSVC-27.** The cycles in which the responses taken for a
  call are delivered.

  1. A response, a time-out's among them, may be delivered from the
     cycle it is taken in, or, where responses reach the client through
     a feedback (SVC-24), from the cycle one smallest step later.
  2. Unless the client is removed (CSVC-36), a cycle in which a call
     has a response that may be delivered delivers one to it (CSVC-17).
     While another then waits, the run schedules the cycle one
     smallest step later.
  3. Only a response taken crosses the feedback: a cycle in which the
     adaptor's dictionary changes and no response is taken feeds nothing
     back and schedules nothing.
- **CSVC-36.** Removal of a client cancels every outstanding request
  of that client for the whole cycle (the language's SVC-9, CSVC-26).

  1. A reply is dropped even if its entry ticks before the rank at
     which the client is removed (the language's TIME-2). Later replies
     are dropped too. A cancelled request schedules no future time-out.
  2. The run drops every response taken for that client and still
     awaiting delivery. None schedules a further cycle.
  3. If the time-out is due in the cycle of removal, CSVC-25 already
     determines what the adaptor reads. Otherwise the entry leaves
     `requests` in the cycle of removal, or one smallest step later
     through a feedback. In the latter case the adaptor still reads
     the entry in the cycle of removal, even if the feedback first
     delivers it then. The client can leave after the cycle begins.
  4. A client built later in the same place, even for the same key
     of a `map`, has a fresh `requestor_id` (CSVC-14). Nothing of the
     removed client reaches it.

### Publication

- **CSVC-43.** The run gives each client of a `publish` (the
  language's SVC-50) a `requestor_id`, as it gives one to each client
  of a `request` (CSVC-6), and CSVC-14 and CSVC-23 hold of it. The run
  holds no queue for a `publish`: nothing that a client publishes
  waits on one, is counted against a bound, or is collapsed, merged
  or refused for want of room, and no option of a `bind` or of a call
  sets a bound for one. The queue of CSVC-2 and the bound of CSVC-10
  are for what a native adaptor offers on a channel, and for nothing
  that is published. A feedback is no queue, and the end of a run is
  as for any fed-back value. Where what is published crosses a
  feedback, what the feedback has not delivered when the run ends is
  not delivered, and no cycle runs for it (CSVC-5, item 3, CSVC-31,
  item 3).
- **CSVC-44.** What an adaptor reads of a `publish` whose parameter's
  type is T, the `publish`'s dictionary, is a `dict<requestor_id, T>`:
  the argument of each client, under that client's `requestor_id`.
  The language gives the member the name of the `publish`'s parameter
  (SVC-52), and this contract fixes no name for it.

  1. T is any type written with no `signal` at any depth, the
     argument of a `delta` aside (TYPE-12), and with no `?` on the
     whole of it: `list<i64?>` is one, and `i64?` and
     `rolling_window<f64, 3>?` are not (the language's TYPE-15). The
     language rejects a `publish` of another type where it is
     declared, and a generic one where an instantiation gives it
     another, one with a `?` on the whole among them (SVC-54). So
     `dict<requestor_id, T>` is a type, as it is not for a `signal`
     (TYPE-12) nor for a `rolling_window<f64, 3>?` (TYPE-14). T may
     be a `rolling_window`, or be written with one.
  2. After joining, an entry ticks as its client's argument ticks,
     with the argument's delta where it has one (TYPE-16). A tick of
     one field of a struct is that tick of the entry. Each join
     samples every valid window in the argument (CSVC-45, item 1).
     While the entry stays joined, a window at any depth is sampled
     exactly when the argument samples it. An arrival that makes a
     field valid or comes from a fresh producer in a new mapped child
     keeps its delta. At a sample or an exit without an arrival the
     window ticks without a delta. The dictionary counts as modified.
     For an entry that is itself the window, `updated` omits its key
     (END-3, END-9).
  3. The dictionary is valid from when the adaptor's graph starts,
     and empty then, as `keys` and `requests` are (CSVC-24).
- **CSVC-45.** A client of a `publish` has an entry of the `publish`'s
  dictionary (CSVC-44) while its argument is valid, and none while
  it is not (the language's SVC-55). Nothing else of a client reaches
  the adaptor.

  1. An entry joins in the first cycle its client's argument is valid,
     with what the argument then holds, whatever part of it ticks in
     that cycle. That of a client that is built with its argument
     already valid joins in the cycle the client is built, though the
     argument does not tick in it. Each valid window in the entry is
     sampled on each join, including a return under the same
     `requestor_id`.
  2. An entry leaves in the cycle its client's argument stops being
     valid, and in the cycle its client is removed (the language's
     SVC-9, item 4). The adaptor learns of each as the removal of the
     entry, and as nothing else. A client that has no entry when it
     is removed, its argument never valid or no longer valid, changes
     nothing in the dictionary, and the adaptor reads nothing of it
     (SVC-55, item 4): where an argument stops being valid in one
     cycle and its client is removed in a later one, the first cycle
     alone removes an entry.
  3. A client that leaves and joins again while it is built keeps its
     `requestor_id` (CSVC-14).
- **CSVC-46.** A join, a tick and a removal of an entry of a
  `publish`'s dictionary (CSVC-44) each reach the adaptor in the cycle
  they happen, or, where the language delivers the dictionary through
  a feedback (SVC-53), in the cycle after, which CSVC-5 schedules.

  1. The feedback delivers the dictionary's delta of each cycle, in
     order, one cycle later: what was published, and what of it
     changed in that cycle (CSVC-5, item 2). None is merged with
     another.
  2. A delta that is due at or after the run's `end`, or that is not
     yet delivered when the run stops, is not delivered, and no cycle
     runs for it (CSVC-5, item 3, CSVC-31, item 3). So what a client
     publishes one smallest step before the `end` does not reach an
     adaptor that reads the dictionary through a feedback.
  3. A `rolling_window` in the dictionary crosses the feedback as
     CSVC-5, item 6, says. So an entry that is a window, or holds
     one, reaches the adaptor in the cycle after it joins, as any
     entry does. Each valid window then holds the sample from the
     join, with no window delta or removal. Later deliveries preserve
     the distinction between samples and arrivals (CSVC-44, item 2,
     and the language's SVC-53, item 7). A tick for an exit alone is
     not delivered: the adaptor observes the exit of its own window.
- **CSVC-47.** An entry of a `publish`'s dictionary (CSVC-44) that
  leaves in a cycle does not tick in it. The adaptor reads the removal
  alone, whatever the argument publishes in that cycle: a dictionary's delta
  that both updates and removes one key is malformed (the language's
  TYPE-16, SVC-55, item 3).

### The life of a native adaptor

- **CSVC-18.** A native adaptor's `start` is called after every node of
  the graph built in the run's start phase has started. Its `stop` is
  called when the run ends, before any node is stopped in
  that final stop (CRUN-6), and only where its `start` was called and
  did not fail, and no `stop` has been called since (CSVC-9). The stop
  of an adaptor that a terminal `failed` ends, and the start that may
  follow it, are CSVC-13's and CSVC-42's.

  1. The removal of a child while the run is under way (the language's
     CTRL-2, MAP-7) stops that child's nodes and no native adaptor.
  2. Native adaptors start in the order of their `bind` statements and
     stop in the reverse. The instances that one `bind` binds, those of
     a generic adaptor (SVC-3), have no stated order among them.
- **CSVC-30.** A failure of `start`, of the input entry or of `stop`
  fails the run in the phase start, evaluation or stop (CRUN-6).
  CSVC-42 gives the phase of a `stop` that a connector brings about
  and of a `start` that follows a reset.
  It names the adaptor, the channel with its generic arguments, types
  and values alike (SVC-3b), and the path, where CRUN-6 names a node.
- **CSVC-31.** An instance that a native adaptor serves is open from
  when its `start` is called until its `stop` is called, or until that
  `start` fails or a terminal `failed` closes it first (CSVC-40). It is
  closed before and after, and for the whole run where its `start` is
  never called. Where a reset has the adaptor
  started again (CSVC-13), the instance is open again from that
  `start`, as from the first.

  1. An offer to a closed instance adds no arrival. The kind that
     returns at once says it is refused, and the kind that waits
     returns at once, having done nothing (CSVC-9). A setting to a
     closed instance does nothing.
  2. An offer that is waiting when the instance closes, by a `stop`,
     by a failed `start` or by a terminal `failed`, stops waiting and
     returns, and its value is no arrival. That kind of offer has no answer to give, where the
     kind that returns at once says accepted or refused (CSVC-9): what
     made it learns of the close from its own `stop` or failed `start`.
  3. When a run ends, by its `end`, its host's stop or a failure, what
     is not yet delivered is dropped: pending arrivals, settings,
     fed-back values and responses that wait. An outstanding request then
     has no response and no time-out.
  4. After a `start` of its adaptor that does not fail, and before the
     run stops, an instance is closed only where its connector stopped
     the adaptor (CSVC-13), which may be in the run's start phase. It
     is closed then from the terminal `failed` (CSVC-40).

## Examples

The modules are the language's examples of its
[services chapter](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md):
[`examples.services.desk`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#timing),
[`examples.services.wire`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#simulation-and-tests)
and
[`examples.market`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#model).
S is a simulation's start, the earliest start. Simulation cases cover
[requests](../tests/conformance/runtime/service_requests.hgl),
[subscription windows](../tests/conformance/runtime/service_windows.hgl),
[channels served in HGL](../tests/conformance/runtime/service_channels.hgl)
and [publication](../tests/conformance/runtime/service_publish.hgl).
Real-time cases with a scripted native adaptor are planned (hgl_core#565).

The observations that write `Pair` are of this struct:

```hgl
struct Pair {
    a: i64
    b: i64
}
```

### An arrival in real time

Expected observation (CSVC-1). The previous cycle ran at
`12:00:00.000000`, called P, and one arrival is pending. H is the host
clock as the run comes to it, and N the next scheduled time.

| H | N | The next cycle |
| --- | --- | --- |
| `12:00:00.250000` | `12:00:01.000000` | `12:00:00.250000`: the host clock's time |
| `12:00:01.000300` | `12:00:01.000000` | `12:00:01.000000`: the scheduled cycle, which is due first |
| P: the clock has not moved | `12:00:01.000000` | `12:00:00.000001`, one smallest step after P, when the clock reaches it |
| P: the clock has not moved | `12:00:00.000001` | `12:00:00.000001`, when the clock reaches it: the two are one cycle |

With two arrivals pending and the call written `wire(x)`, for
`channel wire(send: i64) -> i64` and a connection `x` of `i64`, that
cycle takes the earlier (CSVC-3), and the other makes the cycle after
it due.

### The bound and the forms

Expected observation (CSVC-2, CSVC-3), for
`channel wire(send: i64) -> atomic<Msg>`, with the `Msg` of
[`examples.market`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#model).
A native adaptor is bound with `max_pending: 2`, its instance's call
is written `wire(x)`, for a connection `x` of `i64`, and nothing is
pending. The channel's result type is one whose delta is its value,
so that no arrival collapses (CSVC-20, item 5). The adaptor offers
`a`, `b`, `c`, three values of `Msg`, in that
order before a cycle begins, and offers nothing more. `a` and `b` are
accepted.

| The offer of `c` | Before the cycle | Once the cycle has taken `a` |
| --- | --- | --- |
| Refused | Returns at once, refused; `c` is no arrival | Nothing changes |
| Waits | Waiting | There is room, and `c` is accepted then or later |

The cycle that takes `b` is due at once. Whether the waiting `c` is
accepted before that cycle begins is not stated: `c` is delivered in a
later cycle than `b`. Had two offers been waiting, the one that had
waited longer would be accepted first (CSVC-2, item 4). With `a`, `b`
and `c` all pending under a bound of three or more, the language's
table of SVC-16 gives what each form delivers, for a result type
whose delta is its value.

Expected observation (CSVC-11), for
`channel wire(send: i64) -> atomic<Msg>`, with the `Msg` of
[`examples.market`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#model):
the call is written `conflate(wire(x))`, for a connection `x` of
`i64`, a native adaptor is bound with `max_pending: 1`, and nothing is
pending. The adaptor offers `a`, `b` and `c`, three values of `Msg`,
in that order before a cycle begins. Each is accepted, by either kind
of offer. Each merges into the one pending, and for this result type,
whose delta is its value, the later is all of the one arrival: the
cycle delivers `c`, and `a` and `b` are never delivered.

Expected observation (CSVC-11), with deltas: for
`channel wire(send: i64) -> dict<str, i64>`, the call is written
`conflate(wire(x))`, for a connection `x` of `i64`, its result
holds `{:}`, and a native adaptor offers `delta<dict<str, i64>>(updated: {"a": 1})`, then
`delta<dict<str, i64>>(updated: {"b": 2})`, then
`delta<dict<str, i64>>(updated: {"a": 3})`, before a cycle begins. The
three merge into one pending composition, the later `"a"` winning, and
the cycle takes it: the result holds `{"a": 3, "b": 2}`, with both
entries modified. None replaces the dictionary: an adaptor that is to
drop `"b"` offers a delta that removes it.

Expected observation (CSVC-11, CSVC-19, TYPE-16e), for
`if open { conflate(book()) }` with `channel book() -> list<i64>`.
The result holds `[1, 2, 3]`. Before the next cycle a native adaptor
offers `delta<list<i64>>(size_modified: -1)` then
`delta<list<i64>>(updated: {0: 9})`. The pending composition is fixed
before the selector runs. With no further offers, its effect is as follows.

| Selection | Result at the take | One published delta |
| --- | --- | --- |
| Stays open | `[9, 2]` | `delta<list<i64>>(updated: {0: 9}, removed: {2,}, size_modified: 2)` |
| Closes, then reopens | `[9]` on reopening | `delta<list<i64>>(updated: {0: 9}, size_modified: 1)` |

On restart the shrink leaves zero positions. The update then grows
the list. Combining both in a single offer with `size_modified: -1`
would put the update outside the resulting size (TYPE-16f).

Expected observation (CSVC-11, CSVC-19), for
`channel wire(send: i64) -> atomic<Msg>`, with the `Msg` of
[`examples.market`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#model),
which a native adaptor serves: the call is written
`conflate(wire(x))` in a branch, for a connection `x` of `i64`, and
`a` and `b` are two values of `Msg`. `a` is pending as the
cycle at T begins, and `b` is offered while T is under way, before the
branch's selector is evaluated. `b` is accepted and held beside `a`:
the instance holds two until the take, or until T ends.

| The branch at T | Taken at T | Pending as T ends |
| --- | --- | --- |
| Selected | `a` | `b`, which makes the next cycle due, and is taken in it where the branch is still selected |
| Not selected | Nothing | One arrival, `b`: it merges into `a` as T ends, and for this result type is all of it. No cycle is due on its account |

Expected observation (CSVC-3, item 3): for
`channel wire(send: i64) -> set<i64>`,
`delta<set<i64>>(added: {1, 2})` is offered twice and
taken in two cycles by `wire(x)`, for a connection `x` of `i64`. The
first take ticks. The second is taken and is no tick:
the result is not modified, no delta is recorded, and nothing stays
pending. For `channel wire(send: i64) -> i64`, with `7` offered twice,
both takes tick.

Expected observation (CSVC-19), for
`channel wire(send: i64) -> atomic<Msg>`, with the `Msg` of
[`examples.market`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#model):
its call `wire(x)`, for a connection `x` of `i64`, stands in a branch
that is not selected for three cycles, and a native adaptor's offers
of `a` and `b`, two values of `Msg`, are accepted meanwhile under
`max_pending: 2`. No cycle is due on their account, and
a third offer is refused or waits. In the first cycle in which the
branch is selected again the call takes `a`, and `b` makes the next
cycle due. A tick of `x` while the branch is not selected sends
nothing. In the cycle the branch starts again what `x` then holds,
where it is readable whole, is sent once, published in that cycle or
not (CSVC-20).

Expected observation (CSVC-33), with the sends as CSVC-20 has them:
for `channel wire(send: list<i64>)`, the call's argument
publishes `[]` at S,
`delta<list<i64>>(updated: {1: 5})` at S + 1us, which leaves position 0
unset, and `[]` at S + 2us.

| Time | Sent | What serves the channel is given |
| --- | --- | --- |
| S | `[]` | `[]`: the first publication is a tick |
| S + 1us | Nothing: the argument is not readable whole | Nothing |
| S + 2us | `[]` | Nothing: the instance's connection holds `[]`, and the publication is no tick |

A native adaptor's input entry is called once, at S, and an HGL
adaptor's read of what is sent ticks once, at S. Declared
`channel wire(send: atomic<list<i64>>)`, its parameter
takes a whole list alone (the language's TIME-7,
TYPE-16), so its argument publishes no such update: there it
publishes `[]` at S, nothing at S + 1us, and `[]` at S + 2us. The
value sent at S + 2us is then a tick, the second send, and both are
given it. No status changes either case (CSVC-21): at S + 2us, under
`connected` and under a `failed` that the adaptor set alike, a native
adaptor is given nothing for `list<i64>` and is given `[]` for
`atomic<list<i64>>`.

Expected observation (CSVC-11, CSVC-12, CSVC-19), for
`channel wire(send: i64) -> atomic<Msg>`, with the `Msg` of
[`examples.market`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#model),
a result type whose delta is its value: an HGL adaptor serves the
instance and assigns `a` and then `b`, two values of `Msg`, in two
cycles that other things make due, while the call's branch is not
selected. The call is written with a connection `x` of `i64`. Neither
arrival schedules a cycle, no bound applies to either, and neither
collapses.

| The call | Pending after `b` is assigned | Taken once the branch is selected again |
| --- | --- | --- |
| `conflate(wire(x))` | One arrival, `b`: it merges into `a`, and for this result type is all of it | `b`, in the first such cycle |
| `wire(x)` | `a` and `b` | `a` in the first such cycle, and `b` in the next, one smallest step later |

Expected observation (CSVC-12, CSVC-19), in simulation, for
`channel wire(send: i64) -> atomic<Msg>`, with the `Msg` of
[`examples.market`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#model),
which an HGL adaptor serves: the call is written `wire(x)` in a
branch, for a connection `x` of `i64`. `a` and `b`, two values of
`Msg` that the adaptor assigned while the branch was not selected,
are both pending, and the branch is selected again in the cycle at T,
in which the adaptor assigns `c`, a third, and after which it assigns
nothing.

| Time | Taken | Pending as the cycle ends |
| --- | --- | --- |
| T | `a` | `b`, `c` |
| T + 1us | `b` | `c` |
| T + 2us | `c` | None |

Each of T and T + 1us ends with the call live and an arrival pending,
and schedules the next. `c` is not taken by the cycle after the one it
was made in. T + 3us is not scheduled.

Expected observation (CSVC-20, items 4 to 6): for
`channel wire(send: i64) -> dict<str, i64>`, the call is written
`wire(x)`, for a connection `x` of `i64`, its result holds
`{:}`, and a native adaptor offers `delta<dict<str, i64>>(updated: {"a": 1})`, then
`delta<dict<str, i64>>(updated: {"b": 2})`, then
`delta<dict<str, i64>>(updated: {"a": 3})`, before a cycle begins. The
second collapses into the first as it is accepted: one arrival,
`delta<dict<str, i64>>(updated: {"a": 1, "b": 2})`. The third names a
key that this arrival names, and is an arrival of its own: the queue
holds two. The cycle takes the first: the result holds
`{"a": 1, "b": 2}` with both entries modified. The next cycle takes
the second, where `"a"` alone is modified and the result holds
`{"a": 3, "b": 2}`. Had the second and the third been offered while
the first cycle was under way, the second would collapse into no
arrival that was pending as that cycle began (item 6), and the third
would collapse into the second: the next cycle takes that one
arrival, with `"b"` and `"a"` modified. Bound with `max_pending: 2`,
all three are accepted, and the two arrivals fill the queue. A fourth
offer is then refused or waits until a cycle takes one,
`delta<dict<str, i64>>(updated: {"c": 4})` among them, though it
would collapse into the second (CSVC-2, item 3). Bound with
`max_pending: 1`, the first fills the queue, and the second is
refused or waits, though it would collapse into the first. Each of
the three that is accepted is then an arrival of its own, taken in a
cycle of its own: a bound of one gives the reader each delta as it
was offered, and collapses none (decided on 2026-12-20).

Expected observation (CSVC-20, item 5), the other structures: for
`channel wire(send: i64) -> R`, with R the result type of each row,
and the [`Pair`](#examples) of these examples. Each row has nothing
offered before and two deltas offered and accepted before a cycle
begins, to a call written `wire(x)`, for a connection `x` of `i64`.

| The result type | The two deltas | The queue holds, and the call takes |
| --- | --- | --- |
| `set<str>` | `delta<set<str>>(added: {"a",})`, then `delta<set<str>>(added: {"b",})` | One arrival, taken in that cycle: both members are added |
| `set<str>` | `delta<set<str>>(added: {"a",})`, then `delta<set<str>>(removed: {"a",})` | Two arrivals, taken in two cycles: the second names a member that the first names |
| `Pair` | `delta<Pair>(a: 1)`, then `delta<Pair>(b: 2)` | One arrival: both fields are modified |
| `list<i64>` | `delta<list<i64>>(updated: {0: 1})`, then `delta<list<i64>>(updated: {1: 2})` | One arrival: both positions are modified |
| `list<i64>` | `delta<list<i64>>(updated: {0: 1})`, then `delta<list<i64>>(size_modified: 3)` | Two arrivals: a delta whose `size_modified` is not null names every position |
| `dict<i64, Pair>` | `delta<dict<i64, Pair>>(updated: {1: delta<Pair>(a: 1)})`, then `delta<dict<i64, Pair>>(updated: {1: delta<Pair>(b: 2)})` | Two arrivals: both name key 1, and the fields within it are not compared |

Expected observation (CSVC-3, item 7, CSVC-20, items 4 and 5): for
`channel wire(send: i64) -> Pair`, with the [`Pair`](#examples) of
these examples, under a bound of four or more, and calls written with
a connection `x` of `i64`.
Nothing has been offered, and a native adaptor offers
`delta<Pair>(a: 1)`, `delta<Pair>(a: 1, b: 2)`, `delta<Pair>(a: 3)`
and `delta<Pair>(b: 4)`, in that order, before a cycle begins. All
four are accepted, and the queue holds three arrivals. The first is
one. The second names `a` as the first does, and is an arrival of its
own. The third names a field that the second names, and the fourth
names none that the third names: the last two are one arrival,
`delta<Pair>(a: 3, b: 4)`. Under `conflate` the four merge into one
arrival, the later winning (CSVC-11).

| The call | Published |
| --- | --- |
| `wire(x)` | `delta<Pair>(a: 1)` in that cycle: `a` is modified, and the result is valid with no `b`, so not readable whole. `delta<Pair>(a: 1, b: 2)` in the next: both fields are modified, and the result holds `Pair(a: 1, b: 2)`. The third arrival in the third: both fields are modified, and the result holds `Pair(a: 3, b: 4)` |
| `burst(wire(x))` | One list in that cycle, `[delta<Pair>(a: 1), delta<Pair>(a: 1, b: 2), delta<Pair>(a: 3, b: 4)]`: a member for each arrival, as it was held. Nothing is applied: the call holds no `Pair`, and what reads the list applies its members |
| `burst{max_burst: 2}(wire(x))` | Two lists: the first two members in that cycle, and the third in the next |
| `conflate(wire(x))` | One arrival in that cycle, `delta<Pair>(a: 3, b: 4)`: both fields are modified, and the result holds `Pair(a: 3, b: 4)` |

Expected observation (CSVC-3, item 7), deltas that leave a field
unset: for `channel wire(send: i64) -> dict<i64, Pair>`, with the
[`Pair`](#examples) of these examples, the call is written `wire(x)`,
for a connection `x` of `i64`, and nothing has been offered. A native
adaptor
offers `delta<dict<i64, Pair>>(updated: {1: delta<Pair>(a: 1)})`, then
`delta<dict<i64, Pair>>(updated: {2: delta<Pair>(a: 5, b: 6)})`, then
`delta<dict<i64, Pair>>(updated: {1: delta<Pair>(b: 2)})`, before a
cycle begins.

| Cycle | The arrival taken | The call's result |
| --- | --- | --- |
| That one | The first two deltas, collapsed into one: they name different keys | Ticks, with both entries added. Entry 1 has `a` and no `b`: the result is valid, and not readable whole |
| The next | The third, which names key 1 again | Ticks, with `b` of entry 1 modified: `{1: Pair(a: 1, b: 2), 2: Pair(a: 5, b: 6)}` |

Nothing is held back and nothing fails: a delta has no required field.
A read of entry 1 whole in the first of those cycles is the
language's (TIME-1). An HGL adaptor whose connection ticks with the
same three deltas, in three cycles, makes three arrivals, one in each
cycle, and none collapses: the first leaves entry 1 with no `b`, as
the native adaptor's does (CSVC-20, item 2, CSVC-12).

Expected observation (CSVC-3, item 7, CSVC-19, item 4), for
`channel wire(send: i64) -> Pair`, with the [`Pair`](#examples) of
these examples, which a native adaptor serves. Its call stands in a
branch, `heard = if open { wire(x) }`, in an adaptor that serves
`feed heard() -> Pair`, for a connection `open` of `bool` and a
connection `x` of `i64`.
While `open` is true `delta<Pair>(a: 1, b: 2)` is offered and taken. `open`
turns false, and the adaptor offers `delta<Pair>(a: 3)`: its arrival
stays pending and makes no cycle due (CSVC-19). It then offers nothing
until `open` is true again, and `delta<Pair>(b: 4)` afterwards.

| Cycle | The result before the take | Published |
| --- | --- | --- |
| `open` is true again: the child starts | Holds no value (the language's CTRL-2, CTRL-13) | The delta: `a` is modified, and the result has `a: 3` and no `b` |
| The one that takes `delta<Pair>(b: 4)` | `a: 3`, and no `b` | The delta: `b` is modified, and the result holds `Pair(a: 3, b: 4)` |

Nothing holds the `b: 2` of before: the connector keeps no value
(CSVC-20, item 5), and the result of a child that starts again holds
none. With `conflate(wire(x))` the table is the same. For
`channel wire(send: i64) -> dict<str, i64>` and
`feed heard() -> dict<str, i64>`, with
`delta<dict<str, i64>>(updated: {"a": 1, "b": 2})` taken, then
`delta<dict<str, i64>>(updated: {"a": 3})` offered while `open` is
false, the first take of the child that starts again leaves the result
holding `{"a": 3}`. An HGL adaptor that serves the channel, and
whose connection ticks with those changes, gives the same: what it
assigns then holds `{"a": 3, "b": 2}`, its arrival is the delta of
the tick that sets `"a"`, and the child that starts again holds
`{"a": 3}`, and not all that the stub's connection holds (CSVC-19,
item 4).

Expected observation (CSVC-3, item 7), `burst`'s list: for
`channel wire(send: i64) -> dict<str, i64>`, the call is written
`burst(wire(x))`, for a connection `x` of `i64`, the bound is two or
more, nothing has been offered,
and a native adaptor offers
`delta<dict<str, i64>>(updated: {"a": 1})`, then
`delta<dict<str, i64>>(updated: {"b": 2})`, then
`delta<dict<str, i64>>(updated: {"a": 3})`, before a cycle begins. All
three are accepted, and the queue holds two arrivals (CSVC-20, item
5). The cycle publishes one list of two members, in every
implementation:
`[delta<dict<str, i64>>(updated: {"a": 1, "b": 2}), delta<dict<str, i64>>(updated: {"a": 3})]`.
The call keeps no dictionary. What reads the list applies the
members in order, and then holds `{"a": 3, "b": 2}`.

Expected observation (CSVC-3, item 7, CSVC-12, CSVC-20, item 4), an
HGL adaptor under `burst` and under the plain call:
`channel book() -> dict<str, i64>`, a stub serves it and has made no
arrival, and the call's branch is not selected while the connection
that the stub assigns ticks in two cycles.

| The stub's connection ticks | Pending | `burst(book())`, the branch selected again | `book()`, the branch selected again |
| --- | --- | --- | --- |
| `updated: {"a": 1}`, then `updated: {"b": 2}` | Two arrivals: none that an HGL adaptor makes collapses | One list of two members, `[delta<dict<str, i64>>(updated: {"a": 1}), delta<dict<str, i64>>(updated: {"b": 2})]`. Applied in order, they leave `{"a": 1, "b": 2}` | Two cycles: the result holds `{"a": 1}` and then `{"a": 1, "b": 2}` |
| `updated: {"a": 1}`, then `removed: {"a",}` with `updated: {"b": 2}`, as where the stub's connection is published whole as `{"a": 1}` and then as `{"b": 2}` | Two arrivals | One list of two members, the second with the removal. Applied in order, they leave `{"b": 2}` | Two cycles: the result holds `{"a": 1}` and then `{"b": 2}` |

Both readers are given the same deltas and end with the same value
(decided on 2026-12-20). A native adaptor that offers one of those
deltas while each of the two cycles is under way leaves the same two
arrivals (CSVC-20, item 6). One that offers the first row's two
before a cycle begins leaves one arrival, which sets both keys: a
stub that is to give one member for both sets both in one cycle.

Expected observation (CSVC-20, item 4), replacement by the channel's
type: `channel book() -> atomic<dict<str, i64>>`, with a native
adaptor's offers of `{"a": 1}` and then `{"b": 2}` accepted before a
cycle begins, and nothing pending before them. The delta of the
result type is its value, so each offer is a dictionary, and the two
are two arrivals: neither collapses.

| The call | Published |
| --- | --- |
| `book()` | `{"a": 1}` in that cycle and `{"b": 2}` in the next: each take leaves the result holding that dictionary alone |
| `burst(book())` | One list in that cycle, `[{"a": 1}, {"b": 2}]`, an `atomic<list<dict<str, i64>>>` |
| `conflate(book())` | `{"b": 2}` alone in that cycle: it replaced `{"a": 1}`, which is never delivered |

Expected observation (CSVC-19, item 6): `socket` of
[`examples.services.wire`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#simulation-and-tests)
is bound in a real-time run that never calls
`wire`. Its `start` is called (CSVC-9), the first cycle publishes
`not_connected` (CSVC-22), and each setting it makes is delivered in a
cycle of its own (CSVC-13), but those that a terminal `failed`
discards (CSVC-40): bound with `max_status_pending: 1`, with two
settings made in `start`, the first is discarded and the final `failed`
alone is delivered. What it offers makes no cycle due.
Each offer made before the second setting is accepted and its value
is dropped (CSVC-39). That setting finds the queue full, and the
final `failed` made in its place closes the instance (CSVC-34): an
offer made after it, before `start` returns included, is not
accepted (CSVC-31, item 1, CSVC-40, item 4).

Expected observation (CSVC-9, item 9), the tokens of offers: for
`channel wire(send: i64) -> dict<str, i64>`, a native adaptor is bound
with `max_pending: 2`, and the calls are written with a connection `x`
of `i64`. A is `delta<dict<str, i64>>(updated: {"a": 1})`, offered
with the token t1. B is `delta<dict<str, i64>>(updated: {"b": 2})`,
and C is `delta<dict<str, i64>>(updated: {"a": 3})`. In each row
nothing is pending before, and the offers are made in the order
written, before a cycle begins where the row does not say otherwise.

| The call | What happens | Given up |
| --- | --- | --- |
| `wire(x)` | A is offered, and a cycle takes it | t1, when that cycle has ended, and not at the take |
| `wire(x)` | A is offered, and the cycle that takes it fails | t1, when that cycle has ended |
| `wire(x)`, in a branch that is not selected | A is offered, and cycles run that do not take it | Nothing, until a cycle that takes A has ended or the run ends |
| `wire(x)` | A, then B with t2: B collapses into A's arrival (CSVC-20, item 5) | t1, then t2, when the cycle that takes the one arrival has ended |
| `wire(x)`, in a branch that is not selected | A, then `delta<dict<str, i64>>()` with t2, and the same with t3, between cycles: each collapses into A's arrival, and none is refused | Nothing, until a cycle that takes A has ended or the run ends: then t1, t2 and t3, in that order |
| `wire(x)`, in a branch that is not selected | The same, by an implementation that keeps to two tokens: A, then the empty delta with t2, and no offer with t3 while both are held | Nothing, until a cycle that takes A has ended or the run ends: then t1 and t2, in that order |
| `wire(x)` | A, then C with t2: two arrivals, as both name `"a"` | t1, when the cycle that takes A has ended, and t2, when the one that takes C has |
| `wire(x)` | A, then C with t2, then B with t3 by the kind that returns at once: the queue is full, and B is refused (CSVC-2, item 3) | t3, by the time the offer of B returns. t1 and t2 as in the row above |
| `wire(x)`, for each of two instances | A to the first, A with t2 to the second, then B with t3 to the first, where it collapses into A's arrival. One cycle takes both arrivals | t1, then t2, then t3, when that cycle has ended |
| `wire(x)`, for each of two instances | The same offers, and the run ends before a cycle takes either arrival | t1, then t2, then t3, with the arrivals, which are dropped |
| `conflate(wire(x))` | A, then B with t2: B merges into the one pending (CSVC-11) | t1, as B comes, while `"a"` is still pending. t2, when the cycle that takes the one arrival has ended |
| `conflate(wire(x))`, in a branch that is not selected | A, and then B with t2 in a cycle whose candidate is A: B is held beside it, and the two merge as the cycle ends (CSVC-11, item 4) | t1, when that cycle has ended, while `"a"` is still pending. t2, when a cycle that takes the one arrival has ended |
| `conflate(wire(x))` | A, then B with no token | t1, when the cycle that takes the one arrival has ended |
| None names the instance | A is offered: it is accepted, and its value is dropped (CSVC-39) | t1, by the time the offer returns |
| `wire(x)` | A is offered after `stop` is called: the offer does nothing (CSVC-31) | t1, by the time the offer returns |
| `wire(x)` | A is offered, and the run ends before a cycle takes it | t1, with the arrival, which is dropped (CSVC-31, item 3) |

What each cycle publishes is what it would publish had no offer come
with a token.

### A status

Expected observation (CSVC-13, CSVC-22), for
`channel wire(send: i64) -> i64`. The native adaptor that serves it
sets `connecting` in `start`, then `connected`, then offers `m`, an
`i64`, all before the run's first cycle.

| Cycle | The status | The call's result |
| --- | --- | --- |
| The first | `not_connected` | `m` |
| The next | `connecting` | No tick |
| The one after | `connected` | No tick |

`m` is taken in the first cycle, though both settings were made before
it was offered: a setting and an arrival have no order between them.
The first cycle is at the run's start, and runs whether or not the
adaptor reads the status (CSVC-22). Run with `length: 0us`, the same
program has no cycle (CRUN-2): nothing reads `not_connected`, and
neither setting nor `m` is delivered. A second instance's settings are
delivered beside these, in the same cycles or in others: the two have
no order between them.

Expected observation (CSVC-34, CSVC-40, CSVC-42). A native adaptor is
bound with
`max_status_pending: 3`, and while one cycle runs its link sets
`failed` with an error `e1`, `connecting`, `failed` with an error
`e2`, and `connecting` again.

| What | Observed |
| --- | --- |
| The first three settings | Wait, until the fourth is made. The two `failed` among them are ordinary settings |
| The fourth, `connecting` | Finds three waiting: the adaptor ends with a final `failed`, with an `error` of code `channel.flapping`, in its place. It is terminal: the three that wait are discarded and never delivered, and it is delivered in the next cycle |
| What the calling adaptor reads | One tick of the status, `failed`, with that error: none of `e1`, `connecting` and `e2` |
| The adaptor | Stopped by its connector (CSVC-13): its instance is closed from that setting, so that a later offer adds no arrival and a later setting does nothing, and its `stop` is called (CSVC-9, CSVC-31) |
| What its call sends after the terminal `failed` | Given to nothing, and the input entry is not called |
| Arrivals accepted before the terminal `failed` | Stay pending, and are taken as any are where the call is live |
| The rest of the run | The adaptor stays stopped until it is reset (CSVC-13, item 6). The start of a branch that its call stands in does not start it |
| A reset in the cycle that delivers the terminal `failed`, or a later one | The adaptor is started again with no setting waiting. Of the settings that it makes before the next cycle begins, three wait and a fourth finds the queue full. Its `start` is called in the cycle of the reset, and a failure of that `start` fails the run in evaluation |
| A reset in the cycle in which the fourth is made, before the terminal `failed` is delivered | Starts nothing, and is not kept. The adaptor stays stopped, and the terminal `failed` is delivered in the next cycle |
| The fourth, had it been made inside the input entry, or by another thread while the input entry runs | The instance is closed from that setting, and `stop` is called once the input entry has returned |
| The fourth, had it been made inside `start`, in the run's start phase, with three waiting | The instance is closed from that setting. `stop` is called in that phase once `start` has returned, and a failure of it is one of the start phase. Where that `start` itself fails, no `stop` is called, as CSVC-18 has of the run's stop |
| A parameter of `set<str>`: the call sends `{"AAPL",}` before the stop, `{"AAPL", "MSFT"}` while the adaptor is stopped, and `{"AAPL",}` in a cycle after that of the reset | The second is given to nothing and is published to no connection, and the third is given to the restarted adaptor: after the terminal `failed` the connection of CSVC-33 holds no value, so the publication is a tick |
| What the call sends in the cycle of that reset, which starts the stopped adaptor again | Given to nothing, as on the closed instance. A reset sends nothing of itself |
| A reset while the adaptor is not stopped, in a cycle in which the call sends a value of an `i64` parameter | The reset starts nothing. The value is given to the adaptor as in any other cycle: the input entry is called with it (CSVC-9, CSVC-33) |
| In place of the fourth, the adaptor ends itself with a terminal `failed` of its own, with an error `e9` | The three that wait are discarded, and the calling adaptor reads one tick of the status, `failed`, with `e9`. The rest of this table holds of it as of the connector's: the instance is closed, `stop` is called, and only a reset starts the adaptor again |
| The same terminal `failed` of its own, made with one setting waiting | The same: it waits behind no setting, and the limit is not applied to it (CSVC-40, item 7) |

A setting made before that cycle began, which the cycle delivers,
waits no longer when the fourth is made: it is delivered in that
cycle, and the terminal `failed` in the next.

### A channel an HGL adaptor serves

Expected observation (CSVC-12), the test `stubbed` of
[`examples.services.wire`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#simulation-and-tests):
`listener` sends 7 on `wire` when the graph
starts, and `echo` assigns what is sent.

| Time | What `echo` reads as sent | Pending after the cycle | `heard` |
| --- | --- | --- | --- |
| S | `7` | `7` | No tick |
| S + 1us | No tick | None | `7` |

The arrival schedules S + 1us, so the run does not end at S. Nothing is
scheduled after it, and the trace is `[_, 7]`.

Expected observation (CSVC-20), for
`channel wire(send: i64) -> dict<i64, Pair>`, with the
[`Pair`](#examples) of these examples. The HGL adaptor
that serves it assigns
`delta<dict<i64, Pair>>(updated: {1: delta<Pair>(a: 1)})` in one cycle
and `delta<dict<i64, Pair>>(updated: {1: delta<Pair>(b: 2)})` in the
next. Each tick makes an arrival, that tick's delta. The call takes
the first, and its result is then valid, and all valid one level
deep, and is not readable whole: entry 1 has `a` and no `b`. The
second arrival sets `b`, and the result holds `{1: Pair(a: 1, b: 2)}`.
A native adaptor that offers those two deltas, one while each cycle
is under way, gives the call the same (CSVC-8).

Expected observation (CSVC-20, item 2; CSVC-3), for
`channel wire() -> Pair`. The HGL adaptor that serves it sets `a` to 1
in one cycle, invalidates `a` in the next and sets `b` to 2 in the one
after. The second leaves its `Pair` not valid, and is no tick.

| The adaptor's cycle | The arrival | The result of `wire()` once it has taken it |
| --- | --- | --- |
| `a` set to 1 | `delta<Pair>(a: 1)` | `a` is 1 |
| `a` invalidated | `delta<Pair>(removed: {"a",})` | Not valid |
| `b` set to 2 | `delta<Pair>(b: 2)` | `b` is 2, and `a` is not valid |

Where the call becomes live with the three pending, `burst(wire())`
gives one list of those three deltas, in that order.

Expected observation (CSVC-20, item 2; CSVC-3), for
`channel wire() -> list<f64>`, which an HGL adaptor serves. Each row is
one cycle of the adaptor.

| The adaptor's list | The arrival | The result of `wire()` once it has taken it |
| --- | --- | --- |
| Published as `[1.0, 2.0]` | `delta<list<f64>>(updated: {0: 1.0, 1: 2.0}, size_modified: 2)` | `[1.0, 2.0]` |
| Loses both values | `delta<list<f64>>(removed: {0, 1})` | Not valid, with two positions |
| Shortened to one position | None: the list stays not valid | As it was |
| Position 0 set to 9.0 | `delta<list<f64>>(updated: {0: 9.0}, removed: {1,}, size_modified: 1)` | `[9.0]` |

The list's size did not change in the last cycle. The arrival gives it
since the earlier arrivals leave two positions. Were the third cycle left
out, the last arrival would be `delta<list<f64>>(updated: {0: 9.0})`,
and the result would keep a second position with no value.

For `channel wire() -> dict<str, list<i64>>`, served by an HGL adaptor,
`"b"` is valid throughout and the size of the list at `"a"` never
changes.

| The adaptor's `"a"` | What the arrival says of `"a"` | `"a"` in the result of `wire()` |
| --- | --- | --- |
| Published as `[10, 20]` | `updated: {"a": delta<list<i64>>(updated: {0: 10, 1: 20}, size_modified: 2)}` | `[10, 20]` |
| Loses both values | `removed: {"a",}` | No entry |
| Position 0 set to 7 | `updated: {"a": delta<list<i64>>(updated: {0: 7}, size_modified: 2)}` | Two positions, 7 and one with no value |

The second arrival drops the key, so the size counts from zero. A list in
a field of a struct that stays valid is given in the same way.

Conformance is planned for the `Pair` and for the list alone, each under
the plain call and under `burst` (hgl_core#1081), and for the list in a
dictionary and in a struct (hgl_core#1085): the compiler does not give
these arrivals yet.

### Fed-back keys and requests

Expected observation (CSVC-5, CSVC-6, CSVC-7, CSVC-15, CSVC-24):
`asked(value: [1, _, 5])` of
[`examples.services.desk`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#timing),
whose adaptor `desk` answers in its graph, so the requests and the
responses each cross a
feedback (SVC-24). `c` is the `requestor_id` the run gives the one
client, and `r1` and `r2` the `request_id`s of its two requests, so
their keys are `(c, r1)` and `(c, r2)`.

| Time | The client | `doubled.requests` in `desk` | `desk` assigns | The response delivered |
| --- | --- | --- | --- | --- |
| S | Sends `1` | `{:}` | `{:}` | None |
| S + 1us | | `{(c, r1): 1}` | `{(c, r1): ok(2)}`: taken, and the first is answered (CSVC-35) | None |
| S + 2us | Sends `5` | `{:}`: the first has left (CSVC-15) | `{:}` | `request: 1`, `outcome: ok(2)`, delivered |
| S + 3us | | `{(c, r2): 5}` | `{(c, r2): ok(10)}`: taken, and the second is answered (CSVC-35) | None |
| S + 4us | | `{:}`: the second has left (CSVC-15) | `{:}` | `request: 5`, `outcome: ok(10)`, delivered |

The reader in `asked` takes the whole outcome. It publishes the value
of each success. Its trace is `[_, _, 2, _, 10]`. Had the client sent
`1` again at S + 2us, that request would have a key of its own,
`(c, r2)`, and a response of its own. Neither time-out, due at
S + 1s and at S + 2us + 1s (CSVC-25), schedules its time once its
request is answered (CSVC-35). `desk`'s removal of an entry
feeds nothing back (CSVC-27), so no cycle runs after S + 4us. With
`looked_up(key: [3])`, the key is sent at S and reaches `scaled.keys`
at S + 1us, where `desk` assigns `{3: 30}` and the client reads it in
that cycle: `[_, 30]`.

Expected observation (CSVC-29), for a client `scaled(key)` of
[`examples.services.desk`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#timing)
whose `key` is the result of a temporal `if` with no `else`,
`if live { wanted }`, for a connection `live` of `bool` and a
connection `wanted` of `i64` that holds 3. While
`live` is false the argument is not valid, and the client holds no key.
In the cycle at T in which `live` becomes true the argument is valid
with 3: the client joins 3, which reaches `scaled.keys` at T + 1us
through the feedback. Were `live` false again at T + 5us, the argument
would stop being valid then (the language's CTRL-13), the client would
leave 3 at T + 5us, and `keys` would lose it at T + 6us.

Expected observations (CSVC-29, END-9). Two clients hold key 1
from 0us. In each case 4 and 5 arrive at 1us and 2us.

- The adaptor assigns `{1: w, 2: other}` with connections `w` and
  `other` of `rolling_window<i64, 3>`. At 0us `other` is valid and
  `w` has never published. Both keys are present (the language's
  EXPR-9). Both clients already follow `w` and get deltas 4 and 5.
- In a dictionary missing key 1 at 0us, the entry first appears
  with a `rolling_window<i64, 3>` holding 4 at 1us. Both clients
  sample the window then. They tick with no window delta at 1us
  and get delta 5 at 2us.

In either case a third client joining at 2us samples the window
holding 4 and 5 and has no window delta.

### A window through a feedback

Expected observation (CSVC-5, item 6, CSVC-44, CSVC-46), for this
bounded fragment, with the body of its graph left out. `count_of`
counts the entries.

```hgl
export publish recent(prices: rolling_window<f64, 3>)
export feed seen() -> i64

fn count_of(windows: dict<requestor_id, rolling_window<f64, 3>>) -> i64 { /* body left out */ }

export adaptor book serves recent, seen {
    seen = count_of(recent.prices)
}
```

`seen` depends on `recent.prices`, so `book` reads the dictionary
through a feedback (the language's SVC-53). The smallest step is 1us
(CRUN-3). A client is built at T, in a child that a temporal `if`
builds, with a window that already holds 1.0, 2.0 and 3.0. Then 4.0,
5.0 and 6.0 arrive at that window at T + 2us, T + 3us and T + 4us. An
empty cell is a cycle in which the entry does not tick.

| Cycle | The entry of an adaptor that serves `recent` alone | The entry of `book` |
| --- | --- | --- |
| T | Joins, and holds 1.0, 2.0 and 3.0. No delta | None |
| T + 1us | | Joins, and holds 1.0, 2.0 and 3.0. No delta |
| T + 2us | Holds 2.0, 3.0 and 4.0. Delta 4.0 | |
| T + 3us | Holds 3.0, 4.0 and 5.0. Delta 5.0 | Holds 2.0, 3.0 and 4.0. Delta 4.0 |
| T + 4us | Holds 4.0, 5.0 and 6.0. Delta 6.0 | Holds 3.0, 4.0 and 5.0. Delta 5.0 |
| T + 5us | | Holds 4.0, 5.0 and 6.0. Delta 6.0 |

In the cycle an entry joins, its adaptor's dictionary counts as
modified and the dictionary's delta names no entry for it (CSVC-44,
item 2). `count_of` counts the entry from that cycle, and a read of
the entry's value gives `[1.0, 2.0, 3.0]` there. From its join on,
`book` reads in each cycle what the other adaptor read one cycle
before.

If 4.0 arrives at T and 5.0 at T + 1us instead, each entry joins
holding `[2.0, 3.0, 4.0]`. At T for the direct reader and T + 1us for
`book`, the window ticks without a delta and the dictionary ticks
without an update for that key. At each join `removed_value` gives
an `err` coded `value.unset_read`. A reader already following the
client's window sees `ok(1.0)` at T. Delta 5.0 and `ok(2.0)` follow
at T + 1us for the direct reader and T + 2us for `book`.

Expected observation (CSVC-5, item 6), of the times of the values a
feedback's first delivery gives, for this bounded fragment, with the
body of its graph left out. `count_of` counts the entries.

```hgl
export publish quotes(prices: rolling_window<f64, 10us>)
export feed seen() -> i64

fn count_of(windows: dict<requestor_id, rolling_window<f64, 10us>>) -> i64 { /* body left out */ }

export adaptor ledger serves quotes, seen {
    seen = count_of(quotes.prices)
}
```

`seen` depends on `quotes.prices`, so `ledger` reads the dictionary
through a feedback. The smallest step is 1us (CRUN-3). 1.0 arrives at
a window at 0us, and 2.0 at 9us. A client that publishes that window
is built at 5us, in a child that a temporal `if` builds. An empty
cell is a cycle in which nothing happens to the window or the entry.

| Time | The client's window | `ledger`'s entry |
| --- | --- | --- |
| 0us | 1.0 arrives | None |
| 5us | The client is built. Holds 1.0 | None |
| 6us | | Joins. Holds 1.0, as having arrived at 1us. No delta |
| 9us | 2.0 arrives. The arrival times, 0us and 9us, span 9us: not all valid | |
| 10us | | 2.0 arrives. The arrival times, 1us and 10us, span 9us: not all valid |
| 11us | 1.0 leaves | |
| 12us | | 1.0 leaves |

Neither window is all valid in any cycle, and each exit at `ledger`
is one cycle after the client's. Had 1.0 kept its time of 0us,
`ledger`'s entry would span 10us at 10us and be all valid there, as
the client's window never is, and 1.0 would leave both windows at
11us.

If the client is built at 11us instead, 1.0 leaves as it joins.
Only 2.0 is held. A direct entry at 11us and `ledger`'s entry at
12us both give an `err` coded `value.unset_read` for `removed_value`.
They report `ok(2.0)` at 20us and 21us respectively.

### A time-out

Expected observation (CSVC-15, CSVC-16, CSVC-25, CSVC-26, CSVC-27),
in
[`examples.services.desk`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#timing),
which declares `doubled`, `asked` and `sent`.
`doubled` is bound to
`adaptor silent serves doubled { doubled = unanswered(doubled.requests) }`,
for a graph that is wired to the requests and whose result never has
an entry,
`fn unanswered(requests: dict<tuple<requestor_id, request_id>, i64>) -> dict<tuple<requestor_id, request_id>, result<i64, error>> { /* body left out */ }`.
The output of `silent` depends on `requests`, so the requests and the
responses each cross a feedback (SVC-23, SVC-24). The time-out is the
declared `1s`, and the request's key is `(c, r)`.

| Time | `doubled.requests` in `silent` | The response |
| --- | --- | --- |
| S | `{:}` | None: `1` is sent |
| S + 1us | `{(c, r): 1}` | None |
| S + 1s | `{:}` | The time-out's is taken: no entry ticks for `(c, r)` |
| S + 1s + 1us | `{:}` | Delivered: `request: 1`, `outcome` an `err` with code `request.timeout` |

The time-out is counted from S, when the request was sent. The output
of the run of `sent(value: [1])`, which reads the `request`, is
`[(S + 1s + 1us, 1)]`. The reader in `asked(value: [1])` takes
the delivered outcome and reads its `i64` in `when`. That read raises
`request.timeout` at S + 1s + 1us (the language's ERR-15). The run has no output
(CRUN-6). Had `silent` assigned `{(c, r): ok(2)}` in the cycle at
S + 1s, that entry would be taken and be the response: the response
beats the time-out (CSVC-26), and `ok(2)` is delivered at S + 1s + 1us.
No cycle runs after that one: a request whose time-out is due leaves
`requests` in that cycle and schedules none (CSVC-15). With
`timeout: 1us` the time-out's cycle is S + 1us: the entry is never
added, `silent` is not woken on its account, the time-out's response
is taken at S + 1us, and the run of `sent(value: [1])` has the output
`[(S + 2us, 1)]`. S + 3us is not scheduled.

### Responses that wait

Expected observation (CSVC-7, item 4, CSVC-17, CSVC-27). One call of
`place` of
[`examples.market`](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md#model),
whose responses cross no feedback, sends `o1` and, in a later cycle,
`o2`, two values of its `Order`. The replies to both arrive in one
burst, and its adaptor `fix` assigns both entries in the cycle at T.

| Time | The response delivered to the call |
| --- | --- |
| T | One of the two, with its outcome |
| T + 1us | The other, with its outcome |

The best effort delivers that of `o1` first, and a program relies on
neither order (CSVC-17). Neither request times out after T, though
one response is delivered later, since both were taken at T
(CSVC-35).

Expected observation (CSVC-27), with one order that CSVC-17 admits.
One call of a `request` whose responses cross a feedback has five
requests outstanding, sent in the order `r0` to `r4`. The adaptor
answers `r1`, `r2` and `r3` in the cycle at T and `r4` at T + 1us, and
`r0` times out at T + 2us.

| Response | Taken | May be delivered from | Delivered, by the order sent |
| --- | --- | --- | --- |
| `r1` | T | T + 1us | T + 1us |
| `r2` | T | T + 1us | T + 2us |
| `r0`, the time-out | T + 2us | T + 3us | T + 3us |
| `r3` | T | T + 1us | T + 4us |
| `r4` | T + 1us | T + 2us | T + 5us |

One response is delivered in each cycle from T + 1us to T + 5us,
whatever the order. At T + 2us `r2`, `r3` and `r4` may each be
delivered, and at T + 3us `r0`, `r3` and `r4`: the run delivers one,
and another choice than the one shown is admitted.

Expected observation (CSVC-36). A `map`'s child holds the client of a
`request`, with one request, `r1`, outstanding and the response to
another, `r2`, taken and due at T + 1us. The child is removed at T
before the time-out of `r1`. A child for the same key is built at
T + 2us.

| What | Observed |
| --- | --- |
| `r1` | Cancelled at T: no response, and its time-out schedules nothing |
| The response to `r2` | Dropped: nothing is delivered, and T + 1us is not scheduled on its account |
| `r1` in `requests` | Leaves at T, or at T + 1us where the requests cross a feedback |
| A reply for `r1` that the adaptor assigns at T or later | Dropped, at T whatever the adaptor's rank in that cycle |
| The new child | Another client, with a `requestor_id` of its own (CSVC-14): its requests have other keys, and it is delivered nothing of `r1` or `r2` |

Expected observation (CSVC-25, CSVC-26, CSVC-36). A client in a
`map` has one outstanding request. The adaptor has read its entry
and kept its key. At T the time-out is due, the adaptor assigns a
reply under that key and the client is removed. The entry leaves
`requests` as T begins, even through a feedback. The request is
cancelled. The run takes no reply, gives no time-out error and
schedules no further cycle for the request.

Expected observation (CSVC-25, CSVC-36). A client in a
`map` sends one request at T. A feedback would first deliver its
entry to the adaptor at T + 1us. The child is removed at T + 1us.

| Time-out | What the adaptor reads at T + 1us | Outcome |
| --- | --- | --- |
| `1us` | No entry. The deadline was known at cycle start. | Cancelled. No time-out error is made and the request schedules no cycle at T + 2us. |
| `2us` | The entry. The feedback delivers it before the removal is known. | Cancelled. The entry leaves at T + 2us and there is no time-out. |

### The end of a run

Expected observation (CSVC-18, CSVC-31). The host stops a real-time
run. An arrival is pending and a request is outstanding when the cycle
under way completes.

| What | At the end |
| --- | --- |
| The pending arrival | Dropped: no cycle follows (CRUN-2) |
| The outstanding request | No response, and no time-out |
| A response taken and not yet delivered | Not delivered (CSVC-7, item 3) |
| The native adaptor's `stop` | Called once, before any node is stopped |
| An offer waiting for room | Stops waiting and returns: its value is no arrival |
| An offer or a setting made after `stop` is called | Nothing: an offer adds no arrival, and the kind that returns at once says refused (CSVC-9) |

Expected observation (CSVC-31). A native adaptor's `start` fills the
bound from a thread of its own, which then waits on a further offer, and
`start` fails. The start phase fails (CSVC-9), `stop` is not called
(CSVC-18), the waiting offer stops waiting and returns with its value
no arrival, and a later offer adds none.
