# Services and outside events

Status: CSVC-1 to CSVC-9, CSVC-11 to CSVC-26, CSVC-28 to CSVC-31 and
CSVC-34 are agreed.
CSVC-1 to CSVC-9 state decisions of the owner-reviewed
[design note](https://github.com/hhenson/hgl_spec/blob/main/explanations/services-and-adaptors.md)
and name its items, and the note's item SVC-n is the language's rule
SVC-n. The others state the owner's decisions of 2026-12-13
(hgl_core#566), which the note lists. CSVC-10, CSVC-27, CSVC-32,
CSVC-33 and CSVC-35 to CSVC-41 are proposed (hgl_core#566): nothing
decides them yet. `hgl/` declares none of `response`, `requestor_id`, `request_id`
and `channel_status` yet (hgl_core#565). CSVC-9 gives the shape of a
native adaptor for C++ alone (hgl_core#564). No compiler implements the
language's forms yet, so no example here is compiled or run.

## Scope and API

The language's
[services chapter](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md)
says what a service, a channel, an adaptor and a `bind` are, and in which
cycle a value crosses each (SVC-1 to SVC-47). This contract says what the
run does for them: the cycle an outside event runs in, how many a
native adaptor's queue holds, how a channel call receives them, what a link's status is, when a
fed-back value is delivered, what an adaptor reads of its clients, what a
response is, and what a target gives a native adaptor.

| Core API | Contract |
| --- | --- |
| `channel_status` | An enum, the state of a channel's link: `not_connected`, `connecting`, `connected`, `failed` (CSVC-4) |
| `response<Req, Resp>` | A struct, what a call of a `request` gives: `request: Req`, `outcome: result<Resp, error>` (CSVC-7) |
| `requestor_id` | A native type, the id of one client of a `request` (CSVC-6) |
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
core: CSVC-3 says what each delivers. `path`, `timeout`, `max_pending`,
`max_burst` and `max_status_pending` are options the language gives
(SVC-3, SVC-7, SVC-20, SVC-16, SVC-44), and it proposes two more: an
option of `burst` and one that resets a stopped adaptor (SVC-46,
SVC-47).

## Terms

| Term | Reading | Rule |
| --- | --- | --- |
| Instance | Of a channel: the channel, with its generic arguments, types and values alike (SVC-3b), at one path, with the adaptor bound to serve it. Each has its own pending arrivals, status and lifetime, and, where a native adaptor serves it, its own bound | SVC-3, SVC-11 |
| Connector | The part of a native adaptor that the compiler supplies: its offers and its status setter, the queues they fill toward the graph, and the logic of their bounds. It works outside any cycle | CSVC-2, CSVC-9 |
| Offer | Target code gives the connector a value of a channel's output type | CSVC-2, CSVC-9 |
| Arrival | A value held for a channel instance: an offer its connector accepted, or what an HGL adaptor assigns | CSVC-1, SVC-9 |
| Pending | Of an arrival: held, and not yet taken or dropped | CSVC-2 |
| Readable whole | Of a connection in a cycle: a read of it where a value of its type is required gives that value and does not fail (`value.unset_read`). A dictionary with an entry that lacks a required field is valid and not readable whole | The language's TIME-1, END-8 |
| Take | Of a channel call in a cycle: to remove pending arrivals and publish them to its result | CSVC-3 |
| Setting | Of a status: one call by which what serves a channel sets it | CSVC-4 |
| Fed-back value | A value published into a feedback (the language's TIME-2) | CSVC-5 |
| Client | One call of a service, in one graph | SVC-3 |
| Key | Of a request: the tuple of its client's `requestor_id` and its own `request_id` | CSVC-6 |
| Outstanding | Of a request: sent, and not yet answered or timed out, with its client not removed | CSVC-6 |
| Taken | Of a response: its entry ticked in what the adaptor assigns, or the run gave it as a time-out | CSVC-6, CSVC-7 |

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
     adaptor. It bounds what the adaptor's own threads offer toward the
     graph, and nothing else.
  2. An arrival is pending from when the connector accepts it until a
     channel call takes it or it is dropped (CSVC-3). Nothing else
     counts against the bound.
  3. At the bound an offer is not accepted. What makes the offer chooses
     one of two: an offer that is refused, which returns at once and
     says so, or an offer that waits until there is room.
  4. Room that is freed goes first to the offer that has waited longest.
  5. A full bound that a native adaptor cannot deal with is a failure
     of the link: the status becomes `failed`, with an error (the
     note's SVC-17).
  6. An exception for `conflate` is another rule's (CSVC-11). CSVC-10
     proposes the bound where none is written, and CSVC-41 an exception
     for an offer of a delta that would add no arrival.

### Receiving

- **CSVC-3.** In a cycle a channel call takes from the arrivals of its
  instance that were pending as the cycle began, as its form says, and
  publishes what it took to its result in that cycle (the note's
  SVC-16). The table is for a channel `wire` whose output type is R.

  | Form | Takes | The result | Left pending |
  | --- | --- | --- | --- |
  | `wire(x)` | The earliest | That arrival, an R | The rest |
  | `burst(wire(x))` | All of them | One `atomic<list<R>>` that holds them in arrival order | None |
  | `burst{max_burst: n}(wire(x))` | The earliest n | One `atomic<list<R>>` that holds them in arrival order | The rest |
  | `conflate(wire(x))` | The one pending: the most recent, with what merged into it (CSVC-11) | That arrival, an R | None: a whole value has replaced those before it, which are never delivered |

  1. A call takes in every cycle that begins while arrivals are pending,
     one that is due for another reason included (the note's SVC-19:
     "no later than the next scheduled time").
  2. What a cycle leaves pending on a native adaptor's queue still
     counts against `max_pending` (CSVC-2), and what it leaves pending
     makes another cycle due (CSVC-1).
  3. What a call takes is published to its result as a `return` of that
     value is, and is a tick only where that `return` is one (the
     language's TIME-7, END-5). A scalar and an atomic tick, one equal
     to the one before it included, and so does a burst's list. A value
     that leaves nothing to publish, a set given the members the result
     holds or an empty list given to a valid empty one, is taken and is
     no tick: nothing is modified, and no delta is recorded.
  4. With none pending the result does not tick. It is not valid before
     the first arrival it publishes, and afterwards holds what it last
     published, as any output does.
  5. What serves the channel does nothing for a form and is not told
     it: it offers in the same way under each.
  6. What is sent on a channel reaches what serves it in the cycle it
     is sent, and what a cycle takes does not depend on what the cycle
     sends (the note's SVC-25).
  7. A native adaptor may offer a delta (CSVC-20). Under `conflate`
     deltas merge (CSVC-11). Where its result holds a value, the plain
     call publishes a delta as item 3 says, and so does `conflate`:
     item 3 says nothing of a delta taken to a result that holds none.
     `burst` gives every delta, or every arrival that queueing forms of
     them (CSVC-20): two forms, which the language proposes how to
     write (SVC-46). CSVC-37 proposes the value that a delta changes,
     which offers of one are accepted, what a take publishes for one
     where the result holds no value, as that of a child started again
     holds none (CSVC-19), and what `burst`'s list holds for one.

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
     (SVC-34).
  5. When a setting is delivered, the status at the start, and whether
     the run itself sets one are other rules' (CSVC-13, CSVC-22,
     CSVC-21).

### Fed-back values

- **CSVC-5.** A value published into a feedback in one cycle is
  delivered in the next cycle, one smallest step later, and publishing
  it schedules that time (the note's SVC-24, CRUN-4).

  1. The time is scheduled in simulation and in real time alike (CRUN-4,
     CRUN-5). So a simulation with no `end` does not end while a
     fed-back value is not yet delivered.
  2. What is delivered is what was published: the value, and what of
     it changed in that cycle.
  3. A time at or after the run's `end` has no cycle (CRUN-2): a value
     due then is not delivered.
  4. The language says where a feedback stands (SVC-23, SVC-24). Core
     adds none.
  5. A response that crosses a feedback reaches its call in that next
     cycle. The call then delivers it as CSVC-7 says, at most one in a
     cycle.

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
     `dict<tuple<requestor_id, request_id>, Req>`. It has an entry for
     each outstanding request: under the request's key, the request's
     value. The request is the entry's value and part of no key, so Req
     is any type the language admits for a request (SVC-42), an `f64`
     and a type that no key is written with among them. `map` over
     `requests` gives the adaptor each request.
  4. What a client sends, a key it joins or leaves and a request,
     reaches the adaptor in the cycle it is sent, or, where the
     language delivers it through a feedback, in the cycle after (the
     note's SVC-23). CSVC-25 gives one exception: a request whose
     time-out is due in the cycle a feedback would deliver it.
  5. A request is outstanding from when it is sent until it is
     answered, it times out, or its client is removed, and then its
     entry leaves `requests`. The adaptor learns of a time-out as that
     removal. The cycle of the first two is another rule's (CSVC-15,
     CSVC-25), and that of a removed client's requests is proposed
     (CSVC-36).
  6. The adaptor assigns a
     `dict<tuple<requestor_id, request_id>, result<Resp, error>>`. The
     run takes a response where an entry of it ticks, for the request
     whose key the entry has, and the entry's `ok` or `err`
     is the response's outcome as it stands. A removal of an entry is
     no response, and a tick of an entry whose key is not outstanding
     is dropped, and is no failure.
- **CSVC-7.** `response<Req, Resp>` is core's struct of two fields:
  `request`, the request that was sent, and `outcome`, a
  `result<Resp, error>`. The run answers a request that has no response
  when its time-out has passed, with an `err`, and delivers a call at
  most one response in a cycle: the others wait (the note's SVC-7, and
  SVC-8 as decided on 2026-12-13).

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
  3. A request has exactly one response, with two exceptions. One
     whose client is removed first has none (the note's SVC-6). One
     whose response is not delivered when the run ends has none
     either, an outstanding request and a response that waits alike:
     no cycle follows the end to deliver one (CRUN-2).
  4. A response taken where its call has one to deliver already is
     delivered in a later cycle, which the run schedules, however many
     there are and however the adaptor assigned them.
  5. The cycle and the code of a time-out, its tie with a response,
     and the order of delivery are other rules' (CSVC-25, CSVC-16,
     CSVC-26, CSVC-17). When a request counts as answered, the cycles
     of delivery, and how a request's entry is published, are proposed
     (CSVC-35, CSVC-27, CSVC-32).

### Simulation

- **CSVC-8.** An adaptor that calls no channel, and a channel that an
  HGL adaptor serves, run in simulation as they run in real time (the
  note's SVC-27, SVC-28). A fed-back value is scheduled alike (SVC-24),
  and an adaptor has the same cycle counts with its channel served in
  HGL as it has with it served natively (SVC-25). No bound applies to
  the arrivals of a channel that an HGL adaptor serves (CSVC-2).

  1. In simulation the same entry, arguments, configuration and
     bindings give the same cycles and the same publications, where no
     node reads the host clock (CRUN-4).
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
  | `start` | The implementation | Called in the run's start phase, at most once, and once more for each reset of an adaptor that its connector stopped (CSVC-13) |
  | The input entry, `when` | The implementation | Where the channel has a parameter: called with what is sent on the channel, in the cycle it is sent. CSVC-40 proposes what is sent to an adaptor that its connector stopped |
  | `stop` | The implementation | Called when the run stops, or when the connector stops the adaptor (CSVC-13): at most once for each `start` |
  | An offer | The connector | Where the channel has a result type: gives the connector a value of that type, or a delta of it (CSVC-20). One kind returns at once, accepted or refused, and one waits for room (CSVC-2) |
  | A status setter | The connector | Sets the instance's status, with an `error` where it is `failed` (CSVC-4) |

  1. A channel with no parameter has no input entry, and its
     implementation lists no `when` (SVC-30). One with no result type is
     given no offer. The entry takes the parameter's type and an offer
     the result type.
  2. The run calls `start`, the input entry and `stop` of an instance
     one at a time, never two at once, and none of them may block.
     CSVC-40 proposes the same of the `stop` that a connector brings
     about (CSVC-13).
  3. An offer that returns at once and a setting may be made from any
     thread. An offer that waits may be made from any thread but one on
     which the run is calling `start`, the input entry or `stop`. While
     the instance is closed each does nothing (CSVC-31): before a
     `start`, and after a `stop` until a reset starts the adaptor again
     (CSVC-13).
  4. A `start` that fails in the run's start phase fails that phase
     (CRUN-6). Where that phase fails before it reaches an instance, by
     a node's start or by another instance's, that instance's `start`
     is not called. CSVC-30 gives the phase of a failure, and CSVC-40
     proposes that of a `start` that follows a reset.
  5. A native adaptor is not told the form its channel is received with
     (CSVC-3).
  6. The contract passes no handle to HGL. What the link holds, a
     socket or a session, stays in target code (the language's TIME-6,
     NATIVE-6), and only values of the channel's two types, or deltas
     of them (CSVC-20), cross.
  7. A bound native adaptor is made and started whether or not
     anything calls its channel (the language's SVC-11). A generic
     `bind` gives the adaptor one instance for each instantiation of
     its channel that the run calls, and none for another (SVC-3b).
     CSVC-19 says what the arrivals of an instance that nothing calls
     make due, and CSVC-39 proposes what becomes of its offers.
  8. The order of `start` and `stop` among the run's nodes, what a
     failure names, and when an instance is open are other rules'
     (CSVC-18, CSVC-30, CSVC-31). So is when the input entry is called
     (CSVC-20), and CSVC-33 proposes what it is called with.

  Illustration, the note's C++ shape, here for
  `channel fix_channel(send: Msg) -> Msg` and
  `native adaptor fix_socket{host: str, port: i64} serves fix_channel`.
  The names are the target's, and no rule:

  ```cpp
  struct FixChannelConnector {             // supplied by the compiler
      bool try_send(Msg value);            // any thread; false: refused
      void send_blocking(Msg value);       // waits for room; not from start(),
                                           // stop() or on_input()
      void set_status(ChannelStatus status);   // any status but failed
      void set_failed(Error error);            // failed, with its error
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

CSVC-10, CSVC-27, CSVC-32, CSVC-33 and CSVC-35 to CSVC-41 are proposed,
and each is decided on its own (hgl_core#566). The others are agreed.

| Subject | Rules |
| --- | --- |
| Arrivals and the bound | CSVC-10, CSVC-11, CSVC-12, CSVC-19, CSVC-20, CSVC-37, CSVC-41, CSVC-39, CSVC-33 |
| Status | CSVC-21, CSVC-22, CSVC-13, CSVC-38, CSVC-34, CSVC-40 |
| Ids, keys and requests | CSVC-14, CSVC-23, CSVC-24, CSVC-29, CSVC-15, CSVC-32 |
| Time-outs and responses | CSVC-25, CSVC-26, CSVC-35, CSVC-16, CSVC-17, CSVC-27, CSVC-28, CSVC-36 |
| The life of a native adaptor | CSVC-18, CSVC-30, CSVC-31 |

### Arrivals and the bound

- **CSVC-10.** Proposed: a native adaptor whose `bind` writes no
  `max_pending` has no bound on its queue: no offer to it is refused
  for want of room, and none waits.
- **CSVC-11.** An instance whose call is written `conflate` holds at
  most one pending arrival as each cycle begins, and a native adaptor's
  bound refuses nothing under it. A new arrival merges into the one
  pending, whatever the bound, but for a cycle's candidate (item 1). A
  whole value replaces the one pending, which is dropped then. A delta
  changes it: the one arrival then changes the result as both would in
  order, the later winning where both name one part. So deltas merge
  until the call takes them. That holds for an offer of either kind to
  an open instance (CSVC-31) and for what an HGL adaptor assigns
  (CSVC-12), with the call live or not (CSVC-19). This excepts CSVC-2,
  item 3.

  1. The arrival pending as a cycle begins is that cycle's candidate:
     the one the call takes where it is live in the cycle (CSVC-3,
     CSVC-19). From then until the call takes it, or the cycle ends, an
     arrival that is accepted does not merge into the candidate. It is
     held beside the candidate, and merges only with another accepted
     in that cycle.
  2. Both are pending meanwhile and neither is refused: under
     `max_pending: 1` a native adaptor's queue then holds two. This
     excepts CSVC-2's bound for that part of the cycle, and for no
     arrival more.
  3. Where the call takes the candidate, the arrival held beside it
     stays pending and makes the next cycle due (CSVC-1). It is that
     cycle's candidate, with any later arrival that merges into it
     before that cycle begins.
  4. Where the cycle ends with the candidate not taken, the call not
     live in it, the arrival held beside it merges into the candidate
     then, and one arrival stays pending. With none beside it the
     candidate stays pending. What an HGL adaptor assigns in that cycle
     is pending from the cycle's end (CSVC-12), and merges into the
     candidate then: it is a whole value, and replaces it.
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
     takes, which excepts CSVC-3, item 4. An arrival that is a whole
     value is published whole to it (CSVC-20, item 4), and CSVC-37
     proposes what the take of a delta publishes to it.
  5. What the call sends is CSVC-20's: nothing in a cycle in which it
     is not live, and its argument in the cycle its branch starts.
  6. An instance that no call names, one bound and called by no
     adaptor (CSVC-9), has no call, so none that is ever live: item 2
     holds of it for the whole of the run. Its pending arrivals make no
     cycle due and schedule no time, and nothing takes them. Its status
     is published and its settings are delivered as any instance's are
     (CSVC-22, CSVC-13). CSVC-39 proposes what becomes of what is
     offered and assigned to it.
- **CSVC-20.** A value crosses a channel whole. A tick sends,
  and a tick makes an arrival, only where it leaves the connection
  [readable whole](#terms). That it is valid, or all valid one level
  deep (END-7), is not enough.

  1. A channel call sends in each cycle in which it is live (CSVC-19),
     its argument counts as modified for it, and the argument is
     readable whole. It sends the value so read, whatever part of it
     ticked. The argument counts as modified where it ticks, and, for
     a call in a branch, in the cycle the branch starts with the
     argument already valid, published in that cycle or not (the
     language's CTRL-2, SVC-40). CSVC-33 proposes what a value sent
     gives what serves the channel.
  2. What an HGL adaptor assigns to the channel it serves makes an
     arrival in each cycle in which it ticks and is readable whole: the
     value so read, whatever part of it ticked.
  3. Any other tick of either sends nothing and makes no arrival, a
     tick of the argument while the call is not live among them. It is
     no failure, and nothing is held back for it: the next tick that
     leaves the connection readable whole crosses as items 1 and 2
     say, and so does what the argument holds when the call's branch
     next starts.
  4. The value read fixes what crosses (items 1 and 2), and it is
     carried as a delta value: what a publication of it records as
     changed (the language's TIME-7), which for an atomic and for a
     scalar is the value, and for a collection its change from what
     last crossed that way. A call's take publishes so to its result
     (CSVC-3). An offer gives what such a `return` takes: a whole value
     of the result type, or a delta of it (TYPE-16). Of a delta that is
     offered this item speaks only where the result holds a value
     (CSVC-3, item 7): CSVC-37 proposes the value that such a delta
     changes, and what the take of one publishes to a result that
     holds none. An arrival that is a whole value, as each that an HGL
     adaptor makes is (item 2), is held as that value, and its delta is
     what the take's publication records, against what the result then
     holds. So one that replaces another under `conflate` (CSVC-11)
     loses no change.
  5. A connector merges the deltas that are offered to it as it queues
     them, so that one arrival stands for several, but for an instance
     whose call is the `burst` that gives every delta (CSVC-3, item 7):
     each delta that it accepts for that one is an arrival. Deltas of a
     dictionary merge into one arrival until the next would name a key
     that the merged delta already names: that one begins the next
     arrival. The one arrival is taken as one, and changes the result
     as those it stands for would have, taken in order. This rule has
     the deltas of no other structure merged, and no whole value: one
     that is offered, or that an HGL adaptor assigns (item 2), is an
     arrival of its own. Under `conflate` CSVC-11 merges further. Only
     a delta that is accepted merges (CSVC-2): CSVC-41 proposes that
     one which would join a pending arrival is accepted at the bound,
     and that while an offer waits for room a later one is refused or
     waits behind it, whatever it would join.
  6. Merging changes nothing that a cycle under way may take. The
     arrivals pending as a cycle began are fixed for that cycle
     (CSVC-1, CSVC-3, CSVC-19): until it ends, a delta that is accepted
     joins none of them. It begins an arrival of its own, which the
     deltas after it join as item 5 says.
  7. This rule is for every channel that the language admits (SVC-41):
     one whose types are written with no `rolling_window` and no
     `signal` at any depth, the argument of a `delta` aside (TYPE-12),
     and whose parameter is no `T?` of a T that is no ordinary value
     type (TYPE-14). A `delta<dict<i64, rolling_window<i64, 2>>>` is an
     ordinary value type (TYPE-16), and a value of it crosses whole as
     any other does.
  8. Which result types `burst` admits, so that its list is an ordinary
     value's, is the language's (SVC-16, TYPE-12).
- **CSVC-37.** Proposed: the value that a delta which a native adaptor
  offers changes (CSVC-20), which offers of one are accepted, what a
  take publishes for one, and what `burst`'s list holds for one.

  1. Each instance that a native adaptor serves has a base, which its
     connector holds: the value of the result type that its accepted
     offers give so far, each applied in order as a `return` of it to
     an output is (the language's TIME-7). An offer of a whole value
     sets the base, and an offer of a delta changes it.
  2. An offer is accepted only where it would leave the base a whole
     value, one that a read where a value is required gives. One that
     would not, a first offer of `delta<Pair>(a: 1)` for a `Pair` whose
     `b` is required, is refused, under every form and whatever room
     the queue has. It changes no base and is no arrival (CSVC-21,
     item 1), and offered again it is refused again until another
     offer has changed the base. The kind of offer that returns at
     once says it is refused. The kind that waits returns, having done
     nothing and with no answer (CSVC-31): the test is of the base as
     it is when the offer would be accepted, so that one which has
     waited for room is tested when room comes. This adds a refusal to
     the bound's and the closed instance's (CSVC-2, CSVC-31), and
     excepts, for such an offer, the agreed sentences for which an
     open instance gains what is offered up to its bound and an offer
     waits for room alone (CSVC-2, item 3, CSVC-9 and CSVC-19, item
     1).
  3. So each offer that item 2 accepts leaves the base whole, and is an
     arrival or merges into one (CSVC-11, CSVC-20, item 5). This rule
     excepts none of the agreed sentences for which an accepted offer
     is an arrival (CSVC-2, item 2, and CSVC-21, item 3). Under the
     `burst` that gives every delta (CSVC-3, item 7), each delta
     accepted is an arrival of its own: none is held back, and none
     stands for another. What an HGL adaptor assigns is not so tested:
     a tick that leaves its connection not whole makes no arrival and
     stays in that connection, and the next that leaves it whole
     crosses (CSVC-20, items 2 and 3).
  4. The plain call and `conflate` publish an arrival's delta to the
     result (CSVC-3) only where the result holds a value. It then
     holds the base as the arrival taken before left it, and the delta
     takes it to the base as this arrival left it: as the last offer
     that the arrival stands for did. Where the result holds no value
     as the call takes, at the call's first take and at the first of a
     child that started again (the language's CTRL-2, CTRL-13, SVC-40),
     the take publishes that base whole, as it publishes an arrival
     that is a whole value (CSVC-20, item 4). So after each take the result
     holds the base as the arrival taken left it, a whole value: what
     the result of a call that an HGL adaptor serves holds, where that
     adaptor assigns the same values (CSVC-8). CSVC-3, item 7, and
     CSVC-20, item 4, leave that take to this rule, and so does the
     language (SVC-16).
  5. `burst`'s list holds one member for each arrival it takes, in
     either form (CSVC-3): under the one that gives every delta, a
     member for each delta accepted that it takes. A member is the base
     as the last offer that its arrival stands for left it: a whole
     value of the result type, so that the list's type is the one
     CSVC-3 gives.
  6. An instance that no call names (CSVC-19, item 6) has a base as
     any other has, unless CSVC-39 has what is offered to it dropped:
     it then keeps none, and this rule refuses nothing there.
- **CSVC-41.** Proposed: an offer of a delta that would join an arrival
  already pending (CSVC-20, items 5 and 6) adds no arrival, and is
  accepted though the queue is at its bound, where no offer waits for
  room. This excepts CSVC-2, item 3, for that offer and for no other: at
  the bound a whole value, and a delta that would begin an arrival of
  its own, are not accepted.

  1. The offer leaves the number of pending arrivals as it was, so the
     queue still holds no more than `max_pending` (CSVC-2). CSVC-37's
     refusal stands for it, whatever room there is.
  2. While an offer waits for room, a later offer of a delta is not
     accepted ahead of it, whatever arrival it would join: with the
     queue at its bound, and with room freed that the one which waits
     has not yet been given (CSVC-2, item 4). It needs room, as a
     whole value does, and room goes first to the one that waits: it
     is refused or waits behind that one, as its kind says (CSVC-2,
     items 3 and 4). So no offer is accepted ahead of an earlier one
     that still waits, and what two deltas give one key is delivered
     in the order they were offered (CSVC-1). This item says when such
     a delta is accepted, and not what it merges into once it is: that
     is CSVC-20's, which it excepts in nothing (item 3).
  3. Whether an offer would join is tested once, when it is made, and
     the test decides one thing: whether an offer made with the queue
     at its bound, and none waiting, is accepted at once. It is of the
     arrivals pending then, as CSVC-20 would merge the delta were it
     accepted then (items 5 and 6): the offer would join no arrival
     that is fixed for a cycle under way, and none where the call is
     the `burst` that gives every delta. An offer made there that is
     not accepted at once, as one made while another waits is not
     (item 2), is refused or begins to wait (CSVC-2, item 3). One that
     has begun to wait waits for room alone, and this rule's test is
     not made again. The test does not decide merging. When room comes
     the offer is accepted, unless CSVC-37 refuses it then, and
     CSVC-20 merges it as it does any delta accepted where there is
     room (items 5 and 6), by the arrivals pending then: it joins the
     last of them or begins an arrival, and an arrival that an offer
     which waited ahead of it began is among those it may join. One
     that joins adds no arrival, and the room is left for the next
     that waits (CSVC-2, item 4).
  4. Under `conflate` this rule adds nothing: every arrival merges
     there, whatever the bound (CSVC-11).
- **CSVC-39.** Proposed: an instance that no call names (CSVC-19, item
  6) holds no arrival. An offer to it while it is open is accepted and
  its value is dropped: none is refused and none waits, whatever the
  bound. What an HGL adaptor assigns to it makes no arrival. This
  excepts, for such an instance, the agreed sentences for which an
  accepted offer and an assigned value are arrivals (CSVC-2, item 2,
  CSVC-19, item 1, CSVC-20, item 2, and CSVC-21, item 3).
- **CSVC-33.** Proposed: each instance of a channel that has a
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
     native adaptor that its connector has stopped: CSVC-40 proposes
     what such a one is given while it is stopped, in the cycle of
     the reset that starts it again and by the first send after it.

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
     accepted offer is an arrival, under one status as under another.
     CSVC-33 proposes a send that is given to nothing: that is so
     under every status, `connected` among them.
  4. The stop of a link that flaps is the connector's, and not the
     run's (CSVC-13).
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
     before it included. None is dropped or merged.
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
  6. An adaptor so stopped stays stopped until it is reset. Only an
     adaptor that its connector stopped is started again, and only an
     explicit reset starts it: the start of a child that its call
     stands in (the language's SVC-40) starts none. The language
     proposes how a reset is written (SVC-47), and CSVC-40 what it
     does.
  7. An HGL adaptor has no connector: no queue of settings and no
     limit. A setting that it makes of the channel it serves (the
     language's SVC-34) is made in a cycle of its graph and delivered
     in a later one, as every setting is. It is no outside event, and
     makes no cycle due as one does (CSVC-1): CSVC-38 proposes the
     cycle that delivers it and what schedules that cycle.
- **CSVC-38.** Proposed: a setting that an HGL adaptor makes (CSVC-13,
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
  This excepts CSVC-13, item 1, for that one setting. CSVC-40 proposes
  from when the instance is then closed, and when `stop` is called.
- **CSVC-40.** Proposed: what the stop of CSVC-34 leaves, and what a
  reset does.

  1. The setting that finds the queue full closes the instance at
     once, whatever call of the instance is under way: from that
     setting on an offer adds no arrival, an offer that waits returns,
     and a setting does nothing (CSVC-31, items 1 and 2). The `stop` is
     called after it. This excepts CSVC-31, and CSVC-9, item 3, for
     which the instance is open until that call. The setting may be
     made wherever the instance is open: in the run's start phase, in
     a cycle or between two (CSVC-9, CSVC-18).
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
  3. The stop drops nothing already accepted: the settings that wait,
     the final `failed` behind them, are delivered as CSVC-13 says, and
     the arrivals pending are taken as CSVC-3 says. A run that ends
     first drops them (CSVC-31, item 3).
  4. What the call sends on a closed instance, and what it sends in
     the cycle in which a reset starts the adaptor again (item 5), is
     given to nothing: the input entry is not called with it. The send
     is no failure, and nothing of it is kept. Where CSVC-33 gives the
     instance a connection, such a send is not published to it, and
     the close leaves it holding no value. This excepts CSVC-3, item
     6, CSVC-9's input entry, CSVC-21, item 3, and CSVC-33 for those
     sends.
  5. A reset (CSVC-13, item 6) of an adaptor that its connector stopped
     has its `start` called in the cycle of the reset, after that
     `stop` has returned, and the instance is open from then
     (CSVC-31): its offers and its settings are accepted again, and
     its input entry is called with what the call sends from the next
     cycle on. The first value so sent is given to the adaptor, one
     equal to what was sent before the stop included: CSVC-33's
     connection holds no value then (item 4), so its publication is a
     tick. A reset sends nothing of itself, and the adaptor is given
     the argument when the call next sends it (CSVC-20). A `start`
     that fails there fails the run in evaluation, and not in its start
     phase: this excepts CSVC-30's phase for it. A reset of an adaptor
     that is not stopped so does nothing (the language's SVC-47), and
     item 4 drops no send for it: what the call sends in that cycle is
     given to the adaptor as in any other (CSVC-9, CSVC-33).
  6. A reset empties no queue and begins no count. A setting waits,
     and counts toward `max_status_pending` (CSVC-34, the language's
     SVC-44), until the cycle that delivers it begins: one made before
     the stop and one made after the reset alike. So the settings that
     still wait from before the stop, the final `failed` among them,
     are delivered as item 3 says and count until then. A setting made
     after the reset, one made in that `start` among them, waits
     behind them. One made while as many as the limit wait, or more,
     finds the queue full: the adaptor ends again with a final
     `failed`, behind those that wait, and its connector stops it
     again, as CSVC-34 says. So a reset finds none waiting only from
     the cycle that delivers the last of them.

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
- **CSVC-15.** A request answered by a response the run takes from what
  its adaptor assigns (CSVC-6) leaves `requests` in the cycle one
  smallest step after the one that response was taken in, which the
  run schedules. The adaptor has already read `requests` in the cycle
  it answers. A request whose time-out is due leaves as CSVC-25 says,
  in the time-out's own cycle, whichever answers it there, and
  schedules no cycle after it.
- **CSVC-32.** Proposed: the value of a request's entry of `requests`
  is published once, where the entry is added, as a `return` of the
  request's value to an endpoint of Req is (the language's TIME-7), as
  the `request` of its response is (CSVC-7). The entry does not tick
  again: each request has an entry of its own (CSVC-6), which holds the
  request's value until it leaves.

### Time-outs and responses

- **CSVC-25.** A request's time-out is due at the request's evaluation
  time plus its `timeout`, and the run schedules that time. In that
  cycle the request's entry leaves `requests`, as the cycle begins,
  whether or not requests reach the adaptor through a feedback, and the
  request is answered: by a response taken in that cycle from what the
  adaptor assigns, where there is one, and otherwise by the time-out
  (CSVC-26).

  1. A time-out runs on evaluation time, in simulation and in real time
     alike. In real time its cycle runs as CRUN-5 says.
  2. Where that cycle is the one in which a feedback would add the
     entry, the entry is never added: `requests` has no entry for the
     request and does not tick on its account. This excepts CSVC-5,
     item 2, and CSVC-6, item 4, for that entry.
  3. A `timeout` is more than zero: the language rejects any other
     (SVC-7). So the time is always later than the request's own cycle
     (CRUN-3).
- **CSVC-26.** In the cycle a request's time-out is due, a response
  beats the time-out.

  1. A response whose entry ticks in the time-out's own cycle, in what
     the adaptor assigns, is taken, and is the request's response. The
     time-out then gives none. The request counts as outstanding for
     that take, though its entry has left `requests` (CSVC-25).
  2. Where no such entry ticks in that cycle, the time-out's response
     is taken in it. A time-out answers only a request that "has none
     when its time-out has passed" (the language's SVC-7): CSVC-35
     proposes that a response taken and not yet delivered is one.
  3. A time-out due in the cycle its client is removed is CSVC-28's.
     CSVC-35 proposes the cycle from which a request counts as
     answered, and CSVC-36 a reply whose entry ticks in the cycle its
     client is removed.
- **CSVC-35.** Proposed: a request is answered in the cycle its
  response is taken, whenever that response is delivered. So a request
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
- **CSVC-27.** Proposed: the cycles in which the responses taken for a
  call are delivered.

  1. A response, a time-out's among them, may be delivered from the
     cycle it is taken in, or, where responses reach the client through
     a feedback (SVC-24), from the cycle one smallest step later.
  2. A cycle in which a call has a response that may be delivered
     delivers one to it (CSVC-17). While another then waits, the run
     schedules the cycle one smallest step later.
  3. Only a response taken crosses the feedback: a cycle in which the
     adaptor's dictionary changes and no response is taken feeds nothing
     back and schedules nothing.
- **CSVC-28.** A request whose time-out is due in the cycle its client
  is removed (SVC-9) has timed out: the time-out wins over the removal.

  1. Its entry leaves `requests` in that cycle as the cycle begins,
     feedback or not, and the adaptor does not read it there (CSVC-25).
  2. No response is delivered to a removed client (the language's
     SVC-9): the time-out's response is delivered to nothing.
  3. Where a reply's entry for that request ticks in that cycle too,
     nothing a program observes depends on the order of the three: the
     request's entry has left `requests` as the cycle began, and
     nothing is delivered.
  4. A client built later in the same place, a `map`'s child for the
     same key among them, is another client. It has a `requestor_id`
     of its own (CSVC-14), and nothing of the removed client's reaches
     it.
  5. What the removal does to the client's other requests, and to the
     responses that wait for it, is proposed (CSVC-36).
- **CSVC-36.** Proposed: when a client is removed in a cycle (SVC-9),
  each of its requests that is outstanding, and whose time-out is not
  due in that cycle (CSVC-28), is cancelled in that cycle, and is
  outstanding no longer.

  1. A cancelled request has no time-out: its time-out schedules no
     time. A response whose entry ticks in that cycle or a later one is
     dropped.
  2. The responses taken for the removed client and not yet delivered
     are dropped with it, that of a time-out due in that cycle among
     them (CSVC-28): none schedules a cycle.
  3. The request's entry leaves `requests` in that cycle, or through a
     feedback in the cycle after. Until then the adaptor still reads it,
     and what the adaptor answers for it is dropped. An entry that a
     feedback delivers in the cycle of the removal, for a request sent
     the cycle before, is delivered, and leaves in the cycle after.
  4. A cancellation is for the whole of the cycle of the removal,
     whatever the ranks at which the adaptor's entry ticks and the
     child is removed in it (the language's TIME-2). The request is not
     outstanding in that cycle, so an entry for it that ticks there,
     before the removal's rank included, is dropped (CSVC-6, item 6).
     The request is not answered, CSVC-15 keeps its entry for no
     further cycle and schedules none, and it leaves `requests` as
     item 3 says.

### The life of a native adaptor

- **CSVC-18.** A native adaptor's `start` is called after every node of
  the graph built in the run's start phase has started. Its `stop` is
  called when the run ends, before any node is stopped in
  that final stop (CRUN-6), and only where its `start` was called and
  did not fail, and no `stop` has been called since (CSVC-9). The stop
  of a link that flaps, and the start that may follow it, are CSVC-13's.

  1. The removal of a child while the run is under way (the language's
     CTRL-2, MAP-7) stops that child's nodes and no native adaptor.
  2. Native adaptors start in the order of their `bind` statements and
     stop in the reverse. The instances that one `bind` binds, those of
     a generic adaptor (SVC-3), have no stated order among them.
- **CSVC-30.** A failure of `start`, of the input entry or of `stop`
  fails the run in the phase start, evaluation or stop (CRUN-6).
  CSVC-40 proposes the phase of a `stop` that a connector brings about
  and of a `start` that follows a reset.
  It names the adaptor, the channel with its generic arguments, types
  and values alike (SVC-3b), and the path, where CRUN-6 names a node.
- **CSVC-31.** An instance that a native adaptor serves is open from
  when its `start` is called until its `stop` is called, or until that
  `start` fails. It is closed before and after, and for the whole run
  where its `start` is never called. Where a reset has the adaptor
  started again (CSVC-13), the instance is open again from that
  `start`, as from the first.

  1. An offer to a closed instance adds no arrival. The kind that
     returns at once says it is refused, and the kind that waits
     returns at once, having done nothing (CSVC-9). A setting to a
     closed instance does nothing.
  2. An offer that is waiting when the instance closes, by a `stop` or
     by a failed `start`, stops waiting and returns, and its value is
     no arrival. That kind of offer has no answer to give, where the
     kind that returns at once says accepted or refused (CSVC-9): what
     made it learns of the close from its own `stop` or failed `start`.
  3. When a run ends, by its `end`, its host's stop or a failure, what
     is not yet delivered is dropped: pending arrivals, settings,
     fed-back values and responses that wait. An outstanding request then
     has no response and no time-out.
  4. After a `start` of its adaptor that does not fail, and before the
     run stops, an instance is closed only where its connector stopped
     the adaptor (CSVC-13), which may be in the run's start phase.
     CSVC-40 proposes from when it is closed then, and what is sent to
     it.

## Examples

The modules are the language's examples of its
[services chapter](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md):
`examples.services.desk`, `examples.services.wire` and `examples.market`.
S is a simulation's start, the earliest start. Conformance is planned
for each (hgl_core#565).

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

With two arrivals pending and the call written `wire(x)`, that cycle
takes the earlier (CSVC-3), and the other makes the cycle after it due.

### The bound and the forms

Expected observation (CSVC-2, CSVC-3). A native adaptor is bound with
`max_pending: 2`, its instance's call is written `wire(x)`, and nothing
is pending. The adaptor offers `a`, `b`, `c` in that order before a
cycle begins, and offers nothing more. `a` and `b` are accepted.

| The offer of `c` | Before the cycle | Once the cycle has taken `a` |
| --- | --- | --- |
| Refused | Returns at once, refused; `c` is no arrival | Nothing changes |
| Waits | Waiting | There is room, and `c` is accepted then or later |

The cycle that takes `b` is due at once. Whether the waiting `c` is
accepted before that cycle begins is not stated: `c` is delivered in a
later cycle than `b`. Had two offers been waiting, the one that had
waited longer would be accepted first (CSVC-2, item 4). With `a`, `b`
and `c` all pending under a bound of three or more, the language's
table of SVC-16 gives what each form delivers.

Expected observation (CSVC-11): with the call written
`conflate(wire(x))` and `max_pending: 1`, each of `a`, `b` and `c`, three
whole values, is accepted, by either kind of offer: `b` replaces `a`
and `c` replaces `b`, and the cycle delivers `c`.

Expected observation (CSVC-11), with deltas: a channel's result type is
`dict<str, i64>`, its call is written `conflate(wire(x))`, and a native
adaptor offers `delta<dict<str, i64>>(updated: ["a": 1])`, then
`delta<dict<str, i64>>(updated: ["b": 2])`, then
`delta<dict<str, i64>>(updated: ["a": 3])`, before a cycle begins. The
three merge into the one pending arrival, the later `"a"` winning, and
the cycle takes it: the result holds `{"a": 3, "b": 2}`, with both
entries modified.

Expected observation (CSVC-11, CSVC-19): the instance of `a`, `b` and
`c`, whole values, with the call in a branch. `a` is pending as the
cycle at T begins, and `b` is offered while T is under way, before the
branch's selector is evaluated. `b` is accepted and held beside `a`:
the instance holds two until the take, or until T ends.

| The branch at T | Taken at T | Pending as T ends |
| --- | --- | --- |
| Selected | `a` | `b`, which makes the next cycle due, and is taken in it where the branch is still selected |
| Not selected | Nothing | `b` alone: `a` is dropped as T ends, and no cycle is due on `b`'s account |

Expected observation (CSVC-3, item 3): a channel's output type is
`set<i64>`, and `{1, 2}` is offered twice and taken in two cycles by
`wire(x)`. The first take ticks. The second is taken and is no tick:
the result is not modified, no delta is recorded, and nothing stays
pending. With an output type of `i64` and `7` offered twice, both takes
tick.

Expected observation (CSVC-19): the call `wire(x)` stands in a branch
that is not selected for three cycles, and a native adaptor's offers of
`a` and `b` are accepted meanwhile under `max_pending: 2`. No cycle is due on their account, and
a third offer is refused or waits. In the first cycle in which the
branch is selected again the call takes `a`, and `b` makes the next
cycle due. A tick of `x` while the branch is not selected sends
nothing. In the cycle the branch starts again what `x` then holds,
where it is readable whole, is sent once, published in that cycle or
not (CSVC-20).

Proposed illustration (CSVC-33), with the sends as CSVC-20 has them: a
channel's parameter type is `list<i64>`, and the call's argument
publishes `[]` at S,
`delta<list<i64>>(updated: [1: 5])` at S + 1us, which leaves position 0
unset, and `[]` at S + 2us.

| Time | Sent | What serves the channel is given |
| --- | --- | --- |
| S | `[]` | `[]`: the first publication is a tick |
| S + 1us | Nothing: the argument is not readable whole | Nothing |
| S + 2us | `[]` | Nothing: the instance's connection holds `[]`, and the publication is no tick |

A native adaptor's input entry is called once, at S, and an HGL
adaptor's read of what is sent ticks once, at S. With a parameter type
of `atomic<list<i64>>` the value sent at S + 2us is a tick, and both
are given it. No status changes either case (CSVC-21): at S + 2us,
the second send, under `connected` and under `failed` alike, a native
adaptor is given nothing for `list<i64>` and is given `[]` for
`atomic<list<i64>>`.

Expected observation (CSVC-11, CSVC-12, CSVC-19): an HGL adaptor serves
the instance, and assigns `a` and then `b` in two cycles that other
things make due, while the call's branch is not selected. Neither
arrival schedules a cycle, and no bound applies to either.

| The call | Pending after `b` is assigned | Taken once the branch is selected again |
| --- | --- | --- |
| `conflate(wire(x))` | `b`: it replaces `a` | `b`, in the first such cycle |
| `wire(x)` | `a` and `b` | `a` in the first such cycle, and `b` in the next, one smallest step later |

Expected observation (CSVC-12, CSVC-19), the same in simulation under
`wire(x)`: `a` and `b` are both pending, and the branch is selected
again in the cycle at T, in which the adaptor assigns `c` and after
which it assigns nothing.

| Time | Taken | Pending as the cycle ends |
| --- | --- | --- |
| T | `a` | `b`, `c` |
| T + 1us | `b` | `c` |
| T + 2us | `c` | None |

Each of T and T + 1us ends with the call live and an arrival pending,
and schedules the next. `c` is not taken by the cycle after the one it
was made in. T + 3us is not scheduled.

Expected observation (CSVC-20, items 4 and 5): a channel's result type
is `dict<str, i64>`, its call is written `wire(x)`, and a native
adaptor offers `delta<dict<str, i64>>(updated: ["a": 1])`, then
`delta<dict<str, i64>>(updated: ["b": 2])`, then
`delta<dict<str, i64>>(updated: ["a": 3])`, before a cycle begins. The
connector holds two arrivals: the first two offers as one, and the
third, which names a key the first already names. The call takes the
one in that cycle, and its result holds `{"a": 1, "b": 2}` with both
entries modified, and the other in the next, where `"a"` alone is
modified and the result holds `{"a": 3, "b": 2}`. Had the second and
the third been offered while the first cycle was under way, neither
would have joined the first, which that cycle may take (item 6). The
two name different keys and are one arrival: the cycle takes `"a": 1`
alone, and the next takes the other, with `"b"` and `"a"` modified.

Proposed illustration (CSVC-37), with `struct Pair { a: i64, b: i64 }`
and a channel whose result type is `Pair`, under a bound of three or
more. Nothing has been offered, and a native adaptor offers
`delta<Pair>(a: 1)`, `Pair(a: 1, b: 2)`, `delta<Pair>(a: 3)` and
`delta<Pair>(b: 4)`, in that order, before a cycle begins. The first
would leave the base with no `b`: it is refused, changes nothing and is
no arrival. The other three are accepted. Under the plain call and
under `burst` each is an arrival: the deltas of a struct do not merge
as they queue (CSVC-20, item 5). Under `conflate` the two deltas merge
into the whole value that is pending (CSVC-11).

| The call | Published |
| --- | --- |
| `wire(x)` | `Pair(a: 1, b: 2)` in that cycle, `delta<Pair>(a: 3)` in the next and `delta<Pair>(b: 4)` in the one after |
| `burst(wire(x))`, in either form | `[Pair(a: 1, b: 2), Pair(a: 3, b: 2), Pair(a: 3, b: 4)]` in that cycle: a member for each arrival, the base as that arrival left it |
| `conflate(wire(x))` | One arrival in that cycle, the whole value with both deltas merged into it: the result holds `Pair(a: 3, b: 4)` |

Proposed illustration (CSVC-37, item 4), the same `Pair` channel with
its call in a branch, `heard = if open { wire(x) }`. While `open` is
true `Pair(a: 1, b: 2)` is offered and taken. `open` turns false, and
the adaptor offers `delta<Pair>(a: 3)`: the base is then
`Pair(a: 3, b: 2)`, the offer is accepted, and its arrival stays pending
and makes no cycle due (CSVC-19). It then offers nothing until `open`
is true again, and `delta<Pair>(b: 4)` afterwards.

| Cycle | The result before the take | Published |
| --- | --- | --- |
| `open` is true again: the child starts | Holds no value (the language's CTRL-2, CTRL-13) | `Pair(a: 3, b: 2)`, the base as the arrival left it, whole: both fields are modified |
| The one that takes `delta<Pair>(b: 4)` | `Pair(a: 3, b: 2)` | The delta: `b` alone is modified, and the result holds `Pair(a: 3, b: 4)` |

Published as a delta, the first would leave the result with no `b`.
With `conflate(wire(x))` the table is the same. For a result type of
`dict<str, i64>`, with `{"a": 1, "b": 2}` taken, then
`delta<dict<str, i64>>(updated: ["a": 3])` offered while `open` is
false, the first take of the child that starts again publishes
`{"a": 3, "b": 2}`, both entries modified: what an HGL adaptor that
assigned `{"a": 3, "b": 2}` in its place would give that result
(CSVC-20, item 4).

Proposed illustration (CSVC-41): a channel's result type is
`dict<str, i64>`, its call is written `wire(x)`, a native adaptor is
bound with `max_pending: 1`, and nothing is pending. Each offer is a
`delta<dict<str, i64>>`, and all are made before a cycle begins.

| Offer, in order | What it does |
| --- | --- |
| `updated: ["a": 1]`, either kind | Accepted: one arrival, and the queue is at its bound |
| `updated: ["b": 2]`, either kind | Would join that arrival and add none: accepted at the bound. The one arrival holds `"a": 1` and `"b": 2` |
| `updated: ["a": 5, "c": 10]`, the kind that waits | Names a key that the arrival names, so it would begin an arrival (CSVC-20, item 5): there is no room, and it waits |
| `updated: ["c": 99]`, the kind that returns at once | Names no key of the pending arrival, and would join it, but an offer waits: refused |

The cycle takes the one arrival, and the result holds
`{"a": 1, "b": 2}`. The offer that waits then has room, and the next
cycle takes it: the result holds `{"a": 5, "b": 2, "c": 10}`.
`"c": 99` is no arrival. Had the last offer joined the pending arrival
ahead of the one that waits, `"c"` would be 99 after the first cycle
and end as 10, the value of the earlier offer. That holds below the
bound too: under `max_pending: 2`, with two arrivals pending and an
offer waiting, a cycle that takes one frees room, and until the offer
that waits is given it no later delta is accepted ahead of it. Without
this rule the second offer of the table is at the bound too, and is
refused or waits (CSVC-2, item 3).

Two offers that wait, under `max_pending: 2` and `burst(wire(x))`:
`updated: ["a": 1]` and `updated: ["a": 2]` are pending, two arrivals,
and the kind of offer that waits is made of `updated: ["a": 3]` and
then of `updated: ["b": 4]`. The first names the key of the last
arrival and waits for room. The second is made while it waits, and
waits behind it (CSVC-41, item 2). A cycle takes both arrivals, which
frees room for both. The first is accepted and begins an arrival. The
second is accepted after it and is merged then (item 3): it names no
key of that arrival and joins it, where no cycle began between the two
(CSVC-20, item 6). The next cycle's list has one member,
`{"a": 3, "b": 4}`, and not a member for each: the test made when the
second was offered decided that it waited, and not what it joined.

Proposed illustration (CSVC-37), the two forms of `burst`: a channel's
result type is `dict<str, i64>`, the bound is three or more, nothing
has been offered, and a native adaptor offers
`delta<dict<str, i64>>(updated: ["a": 1])`, then
`delta<dict<str, i64>>(updated: ["b": 2])`, then
`delta<dict<str, i64>>(updated: ["a": 3])`, before a cycle begins. Each
leaves a whole dictionary, and all three are accepted.

| The call | Published in that cycle |
| --- | --- |
| `burst(wire(x))`, which gives every arrival that queueing forms | `[{"a": 1, "b": 2}, {"a": 3, "b": 2}]`: two arrivals, the first two deltas as one (CSVC-20, item 5) |
| The `burst` that gives every delta, which the language proposes to write `burst{merge: false}(wire(x))` (SVC-46) | `[{"a": 1}, {"a": 1, "b": 2}, {"a": 3, "b": 2}]`: an arrival, and a member, for each delta accepted |

Expected observation (CSVC-19, item 6): `socket` of
`examples.services.wire` is bound in a real-time run that never calls
`wire`. Its `start` is called (CSVC-9), the first cycle publishes
`not_connected` (CSVC-22), and each setting it makes is delivered in a
cycle of its own (CSVC-13). What it offers makes no cycle due.
Proposed: each offer is accepted and its value is dropped (CSVC-39).

### A status

Expected observation (CSVC-13, CSVC-22). A native adaptor sets
`connecting` in `start`, then `connected`, then offers `m`, all before
the run's first cycle.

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

Expected observation (CSVC-34), with what the stop leaves proposed
(CSVC-40). A native adaptor is bound with
`max_status_pending: 3`, and while one cycle runs its link sets
`failed` with `e1`, `connecting`, `failed` with `e2`, and
`connecting` again.

| What | Observed |
| --- | --- |
| The first three settings | Wait. Proposed: the stop drops none, and they are delivered in the next three cycles, one in each |
| The fourth, `connecting` | Finds three waiting: the adaptor ends with a final `failed`, with an `error` of code `channel.flapping`, in its place. Proposed: delivered in the cycle after those |
| The adaptor | Stopped by its connector (CSVC-13): its `stop` is called, and its instance is closed (CSVC-9, CSVC-31), so that a later offer adds no arrival and a later setting does nothing |
| What its call sends after the stop | Proposed: given to nothing, and the input entry is not called |
| Arrivals accepted before the stop | Proposed: taken as any are |
| The rest of the run | The adaptor stays stopped until it is reset (CSVC-13, item 6). The start of a branch that its call stands in does not start it. Proposed: a reset has its `start` called in the cycle of the reset, the instance is open from then, and a failure of that `start` fails the run in evaluation |
| The fourth, had it been made inside the input entry, or by another thread while the input entry runs | Proposed: the instance is closed from that setting, and `stop` is called once the input entry has returned |
| The fourth, had it been made inside `start`, in the run's start phase, with three waiting | Proposed: the instance is closed from that setting, `stop` is called in that phase once `start` has returned, and a failure of it is one of the start phase. Where that `start` itself fails, no `stop` is called, as CSVC-18 has of the run's stop |
| A parameter of `set<str>`: the call sends `{"AAPL"}` before the stop, `{"AAPL", "MSFT"}` while the adaptor is stopped, and `{"AAPL"}` in a cycle after that of the reset | Proposed: the second is given to nothing and published to no connection. The third is given to the restarted adaptor: after the close the connection of CSVC-33 holds no value, so the publication is a tick |
| What the call sends in the cycle of that reset, which starts the stopped adaptor again | Proposed: given to nothing, as on the closed instance. A reset sends nothing of itself |
| A reset while the adaptor is not stopped, in a cycle in which the call sends a value of an `i64` parameter | Proposed: the reset does nothing, and the value is given to the adaptor as in any other cycle: the input entry is called with it (CSVC-9, CSVC-33) |
| A reset in the cycle that delivers the first setting | Proposed: three still wait, the final `failed` among them, and count. A setting that the restarted adaptor makes before the next cycle begins finds the queue full: the adaptor ends again, with a second final `failed` behind the first |
| A reset in the cycle that delivers the final `failed`, or later | Proposed: none waits. Of the settings that the restarted adaptor makes before the next cycle begins, three wait and a fourth finds the queue full |

### A channel an HGL adaptor serves

Expected observation (CSVC-12), the test `stubbed` of
`examples.services.wire`: `listener` sends 7 on `wire` when the graph
starts, and `echo` assigns what is sent.

| Time | What `echo` reads as sent | Pending after the cycle | `heard` |
| --- | --- | --- | --- |
| S | `7` | `7` | No tick |
| S + 1us | No tick | None | `7` |

The arrival schedules S + 1us, so the run does not end at S. Nothing is
scheduled after it, and the trace is `[_, 7]`.

Expected observation (CSVC-20), with `struct Pair { a: i64, b: i64 }`
and a channel whose result type is `dict<i64, Pair>`. The HGL adaptor
that serves it assigns
`delta<dict<i64, Pair>>(updated: [1: delta<Pair>(a: 1)])` in one cycle
and `delta<dict<i64, Pair>>(updated: [1: delta<Pair>(b: 2)])` in the
next. After the first the dictionary is valid, and all valid one level
deep, and is not readable whole: the tick makes no arrival, fails
nothing and schedules nothing. The second makes one arrival,
`{1: Pair(a: 1, b: 2)}`.

### Fed-back keys and requests

Expected observation (CSVC-5, CSVC-6, CSVC-7, CSVC-15, CSVC-24):
`asked(value: [1, _, 5])` of `examples.services.desk`, whose adaptor
answers in its graph, so the requests and the responses each cross a
feedback (SVC-24). `c` is the `requestor_id` the run gives the one
client, and `r1` and `r2` the `request_id`s of its two requests, so
their keys are `(c, r1)` and `(c, r2)`.

| Time | The client | `doubled.requests` in `desk` | `desk` assigns | The response delivered |
| --- | --- | --- | --- | --- |
| S | Sends `1` | `{:}` | `{:}` | None |
| S + 1us | | `{(c, r1): 1}` | `{(c, r1): ok(2)}` | None |
| S + 2us | Sends `5` | `{:}`: the first is answered | `{:}` | `request: 1`, `outcome: ok(2)` |
| S + 3us | | `{(c, r2): 5}` | `{(c, r2): ok(10)}` | None |
| S + 4us | | `{:}`: the second is answered | `{:}` | `request: 5`, `outcome: ok(10)` |

The trace of the outcomes is `[_, _, 2, _, 10]`. Had the client sent
`1` again at S + 2us, that request would have a key of its own,
`(c, r2)`, and a response of its own. Proposed: neither time-out, due
at S + 1s and at S + 2us + 1s (CSVC-25), schedules its time once its
request is answered (CSVC-35), and `desk`'s removal of an entry
feeds nothing back (CSVC-27), so no cycle runs after S + 4us. With
`looked_up(key: [3])`, the key is sent at S and reaches `scaled.keys`
at S + 1us, where `desk` assigns `{3: 30}` and the client reads it in
that cycle: `[_, 30]`.

Expected observation (CSVC-29), for a client `scaled(key)` of
`examples.services.desk` whose `key` is the result of a temporal `if`
with no `else`, `if live { wanted }`, for a `wanted` that holds 3. While
`live` is false the argument is not valid, and the client holds no key.
In the cycle at T in which `live` becomes true the argument is valid
with 3: the client joins 3, which reaches `scaled.keys` at T + 1us
through the feedback. Were `live` false again at T + 5us, the argument
would stop being valid then (the language's CTRL-13), the client would
leave 3 at T + 5us, and `keys` would lose it at T + 6us.

### A time-out

Expected observation (CSVC-15, CSVC-16, CSVC-25, CSVC-26), with the
cycle of delivery proposed (CSVC-27). `doubled` is bound to an adaptor
`silent` that assigns `doubled = unanswered(doubled.requests)`, where
`unanswered` is a graph wired to the requests whose result never has an
entry. Its output depends on `requests`, so the requests and the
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
`[(S + 1s + 1us, 1)]`. The node of `asked(value: [1])`, which reads the
outcome as its `i64`, fails at S + 1s + 1us with the code
`request.timeout` (the language's ERR-15), and that run has no output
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

Expected observation (CSVC-7, item 4, CSVC-17), with the cycles
proposed (CSVC-27). One call of `place` of `examples.market`, whose
responses cross no feedback, sends `o1` and, in a later cycle, `o2`.
The replies to both arrive in one burst, and `fix` assigns both entries
in the cycle at T.

| Time | The response delivered to the call |
| --- | --- |
| T | One of the two, with its outcome |
| T + 1us | The other, with its outcome |

The best effort delivers that of `o1` first, and a program relies on
neither order (CSVC-17). Proposed: neither request times out after T,
though one response is delivered later, since both were taken at T
(CSVC-35).

Proposed illustration (CSVC-27), with one order that CSVC-17 admits.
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

Proposed illustration (CSVC-36). A `map`'s child holds the client, with
`r1` outstanding and the response to `r2` taken and due at T + 1us. The
child is removed at T, and a child for the same key is built at
T + 2us.

| What | Observed |
| --- | --- |
| `r1` | Cancelled at T: no response, and its time-out schedules nothing |
| The response to `r2` | Dropped: nothing is delivered, and T + 1us is not scheduled on its account |
| `r1` in `requests` | Leaves at T, or at T + 1us where the requests cross a feedback |
| A reply for `r1` that the adaptor assigns at T or later | Dropped, at T whatever the adaptor's rank in that cycle |
| The new child | Another client, with a `requestor_id` of its own (CSVC-28): its requests have other keys, and it is delivered nothing of `r1` or `r2` |

Expected observation (CSVC-28): had `r1`'s time-out been due at T, the
cycle of the removal, `r1` would have timed out: its entry leaves
`requests` at T, where the requests cross a feedback too, the adaptor
does not read it at T, and the time-out's response is delivered to
nothing. Proposed: T + 1us is not scheduled on its account (CSVC-36).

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
