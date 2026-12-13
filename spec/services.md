# Services and outside events

Status: CSVC-1 to CSVC-9 are agreed: each states decisions of the
owner-reviewed
[design note](https://github.com/hhenson/hgl_spec/blob/main/explanations/services-and-adaptors.md)
and names their items. The note's item SVC-n is the language's rule
SVC-n. CSVC-10 to CSVC-33 are proposed (hgl_core#566): the note does not
decide them. `hgl/` declares none of `response`, `request_id` and
`channel_status` yet (hgl_core#565). CSVC-9 gives the shape of a native
adaptor for C++ alone (hgl_core#564). No compiler implements the
language's forms yet, so no example here is compiled or run.

## Scope and API

The language's
[services chapter](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md)
says what a service, a channel, an adaptor and a `bind` are, and in which
cycle a value crosses each (SVC-1 to SVC-43). This contract says what the
run does for them: the cycle an outside event runs in, how many the run
holds, how a channel call receives them, what a link's status is, when a
fed-back value is delivered, what an adaptor reads of its clients, what a
response is, and what a target gives a native adaptor.

| Core API | Contract |
| --- | --- |
| `channel_status` | An enum, the state of a channel's link: `not_connected`, `connecting`, `connected`, `failed` (CSVC-4) |
| `response<Req, Resp>` | A struct, what a call of a `request` gives: `request: Req`, `outcome: result<Resp, error>` (CSVC-7) |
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

export native type request_id
```

The three are prelude names (the language's UNIT-11). `burst` and
`conflate` are forms of the language (SVC-16) and no declarations of
core: CSVC-3 says what each delivers. `path`, `timeout`, `max_pending`
and `max_burst` are options the language gives (SVC-3, SVC-7, SVC-20,
SVC-16).

## Terms

| Term | Reading | Rule |
| --- | --- | --- |
| Instance | Of a channel: the channel, with its generic arguments, types and values alike (SVC-3b), at one path, with the adaptor bound to serve it. Each has its own pending arrivals, bound, status and lifetime | SVC-3, SVC-11 |
| Offer | Target code gives the run a value of a channel's output type | CSVC-2, CSVC-9 |
| Arrival | A value the run holds for a channel instance: an offer it accepted, or what an HGL adaptor assigns | CSVC-1, SVC-9 |
| Pending | Of an arrival: held, and not yet taken or dropped | CSVC-2 |
| Readable whole | Of a connection in a cycle: a read of it where a value of its type is required gives that value and does not fail (`value.unset_read`). A dictionary with an entry that lacks a required field is valid and not readable whole | The language's TIME-1, END-8 |
| Take | Of a channel call in a cycle: to remove pending arrivals and publish them to its result | CSVC-3 |
| Setting | Of a status: one call by which what serves a channel sets it | CSVC-4 |
| Fed-back value | A value published into a feedback (the language's TIME-2) | CSVC-5 |
| Client | One call of a service, in one graph | SVC-3 |
| Outstanding | Of a request: sent, and not yet answered, timed out or cancelled | CSVC-6 |
| Taken | Of a response: its entry ticked in what the adaptor assigns, or the run gave it as a time-out | CSVC-6, CSVC-7 |

A time is scheduled, and something is due at it, as CRUN-4 uses the
words.

```mermaid
flowchart LR
    A[The calling adaptor] -->|a value sent, in its cycle| N[What serves the channel]
    N -->|offer| P[Pending arrivals, at most max_pending]
    P -->|in a later cycle, the form takes| R[The channel call's result]
    N -->|setting| S[The status]
```

## Rules

### Arrivals

- **CSVC-1.** An arrival never joins a cycle that is under way: it is
  delivered in a cycle that begins after the run holds it. The arrivals
  of one channel instance are delivered in the order the run accepted
  them. In real time an arrival from outside does not wait for the next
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
- **CSVC-2.** The run holds the pending arrivals of each channel
  instance, and no more of them than the instance's `max_pending` (the
  note's SVC-20).

  1. The bound is the instance's own: the `max_pending` of the `bind`
     that binds what serves it, alike for a native adaptor and for an
     HGL one.
  2. An arrival is pending from when the run accepts it until a channel
     call takes it or it is dropped (CSVC-3). Nothing else counts
     against the bound.
  3. At the bound an offer is not accepted. What makes the offer chooses
     one of two: an offer that is refused, which returns at once and
     says so, or an offer that waits until there is room.
  4. A full bound that a native adaptor cannot deal with is a failure
     of the link: the status becomes `failed`, with an error (the
     note's SVC-17).
  5. The bound where none is written, and an exception for `conflate`,
     are proposed (CSVC-10, CSVC-11).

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
  | `conflate(wire(x))` | The most recent | That arrival, an R | None: the others are dropped, and are never delivered |

  1. A call takes in every cycle that begins while arrivals are pending,
     one that is due for another reason included (the note's SVC-19:
     "no later than the next scheduled time").
  2. What a cycle leaves pending still counts against `max_pending`
     (CSVC-2), and makes another cycle due (CSVC-1).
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
     language's to give. SVC-34 proposes it, and is not agreed.
  5. When a setting is delivered, the status at the start, and whether
     the run itself sets one are proposed (CSVC-13, CSVC-22, CSVC-21).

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
     cycle. The call then delivers it as CSVC-7 says, one in a cycle.

### What an adaptor reads and assigns

- **CSVC-6.** `request_id` is core's native type for the id of one
  request. The run gives each request one when it is sent. A program
  compares two with `==` and `!=`, and uses one as a dictionary's key
  and as a set's element (the language's TYPE-1). No call constructs
  one, no literal writes one, and it has no arithmetic (the note's
  SVC-9).

  1. `keys`, the `set<K>` an adaptor reads of a `subscribe`, holds a
     key while one client or more holds it.
  2. A client whose argument changes key leaves the one and joins the
     other in that cycle (SVC-5). A key that one client leaves and
     another joins in one cycle stays: a set's delta does not both
     remove and add it.
  3. `requests`, the `dict<request_id, Req>` an adaptor reads of a
     `request`, has an entry for each outstanding request: its id and
     the request's value.
  4. What a client sends, a key it joins or leaves and a request,
     reaches the adaptor in the cycle it is sent, or, where the
     language delivers it through a feedback, in the cycle after (the
     note's SVC-23). CSVC-25 proposes one exception: a request whose
     time-out is due in the cycle a feedback would deliver it.
  5. A request is outstanding from when it is sent until it is
     answered, it times out, or its client is removed, and then its
     entry leaves `requests`. The adaptor learns of a time-out as that
     removal. The cycle of each is proposed (CSVC-15, CSVC-25,
     CSVC-28).
  6. The adaptor assigns a `dict<request_id, result<Resp, error>>`. The
     run takes a response where an entry of it ticks, and the entry's
     `ok` or `err` is the response's outcome as it stands. A removal of
     an entry is no response, and a tick of an entry whose id is not
     outstanding is dropped, and is no failure.
- **CSVC-7.** `response<Req, Resp>` is core's struct of two fields:
  `request`, the request that was sent, and `outcome`, a
  `result<Resp, error>`. The run answers a request that has no response
  when its time-out has passed, with an `err`, and delivers a call's
  responses one in a cycle, in the order they were taken (the note's
  SVC-7, SVC-8).

  1. The run makes each response from the outcome it took (CSVC-6) and
     the request it kept. An adaptor assigns outcomes and never a
     `response`.
  2. A response is published field by field, each as a `return` of
     its value to an endpoint of the field's type is (the language's
     TIME-7): `request` of the request's value, and `outcome` of the
     outcome. `outcome` ticks in every response (ERR-2), so every
     response is a tick, and `request` is a tick only where that
     `return` is one. A `response<Req, Resp>` whose Req holds an
     `atomic` is no ordinary value type (TYPE-12), and is published so
     too.
  3. A request has exactly one response, with two exceptions. One
     whose client is removed first has none (the note's SVC-6). One
     whose response is not delivered when the run ends has none
     either, an outstanding request and a response that waits its turn
     alike: no cycle follows the end to deliver one (CRUN-2).
  4. A response taken where its call has one to deliver already is
     delivered in a later cycle, which the run schedules, however many
     there are and however the adaptor assigned them.
  5. The cycle and the code of a time-out, when a request counts as
     answered, the order and the cycles of delivery, and the types Req
     may be are proposed (CSVC-25, CSVC-16, CSVC-26, CSVC-17, CSVC-27,
     CSVC-32).

### Simulation

- **CSVC-8.** An adaptor that calls no channel, and a channel that an
  HGL adaptor serves, run in simulation as they run in real time (the
  note's SVC-27, SVC-28). The bound applies alike (SVC-20), a fed-back
  value is scheduled alike (SVC-24), and an adaptor has the same cycle
  counts with its channel served in HGL as it has with it served
  natively (SVC-25).

  1. In simulation the same entry, arguments, configuration and
     bindings give the same cycles and the same publications, where no
     node reads the host clock (CRUN-4).
  2. A simulation starts no native adaptor: one bound in a run written
     `eval` fails admission (SVC-28).

### Native adaptors

- **CSVC-9.** A target implements a native adaptor as code that the run
  makes once for each channel instance that the adaptor serves and the
  run calls (the note's SVC-30, SVC-31). Whatever the target names them, it has
  these parts, the input entry and the offer only where the channel has
  that direction (SVC-14).

  | Part | From | What it is |
  | --- | --- | --- |
  | Options | The run | Each option of the declaration, with the value its `bind` gave or its default, set before `start` is called and fixed for the run |
  | `start` | The implementation | Called in the run's start phase, at most once |
  | The input entry, `when` | The implementation | Where the channel has a parameter: called with what is sent on the channel, in the cycle it is sent |
  | `stop` | The implementation | Called when the run stops, at most once |
  | An offer | The run | Where the channel has a result type: gives the run a value of that type. One kind returns at once, accepted or refused, and one waits for room (CSVC-2) |
  | A status setter | The run | Sets the instance's status, with an `error` where it is `failed` (CSVC-4) |

  1. A channel with no parameter has no input entry, and its
     implementation lists no `when` (SVC-30). One with no result type is
     given no offer. The entry takes the parameter's type and an offer
     the result type.
  2. The run calls `start`, the input entry and `stop` of an instance
     one at a time, never two at once, and none of them may block.
  3. An offer that returns at once and a setting may be made from any
     thread. An offer that waits may be made from any thread but one on
     which the run is calling `start`, the input entry or `stop`. After
     `stop` each does nothing.
  4. A `start` that fails fails the run's start phase (CRUN-6). Where
     that phase fails before it reaches an instance, by a node's start
     or by another instance's, that instance's `start` is not called.
  5. A native adaptor is not told the form its channel is received with
     (CSVC-3).
  6. The contract passes no handle to HGL. What the link holds, a
     socket or a session, stays in target code (the language's TIME-6,
     NATIVE-6), and only values of the channel's two types cross.
  7. A generic `bind` gives the adaptor one instance for each
     instantiation of its channel that the run calls, and none for
     another (SVC-3b). This rule does not say whether one is made for
     a bound instance that nothing calls.
  8. The order of `start` and `stop` among the run's nodes, what a
     failure names, and when an instance is open are proposed
     (CSVC-18, CSVC-30, CSVC-31). So is what the input entry is called
     with (CSVC-20, CSVC-33).

  Illustration, the note's C++ shape, here for
  `channel fix_channel(send: Msg) -> Msg` and
  `native adaptor fix_socket{host: str, port: i64} serves fix_channel`.
  The names are the target's, and no rule:

  ```cpp
  struct FixChannelConnector {             // given by the run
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

## Proposed rules

Each is decided on its own (hgl_core#566).

| Subject | Rules |
| --- | --- |
| Arrivals and the bound | CSVC-10, CSVC-11, CSVC-12, CSVC-19, CSVC-20, CSVC-33 |
| Status | CSVC-21, CSVC-22, CSVC-13 |
| Ids, keys and requests | CSVC-14, CSVC-23, CSVC-24, CSVC-29, CSVC-15, CSVC-32 |
| Time-outs and responses | CSVC-25, CSVC-26, CSVC-16, CSVC-17, CSVC-27, CSVC-28 |
| The life of a native adaptor | CSVC-18, CSVC-30, CSVC-31 |

### Arrivals and the bound

- **CSVC-10.** Proposed: a channel instance whose `bind` writes no
  `max_pending` has no bound: no offer to it is refused for want of
  room, and none waits.
- **CSVC-11.** Proposed: an instance whose call is written `conflate`
  holds at most one pending arrival as each cycle begins, and its bound
  refuses nothing. A new arrival replaces the one pending, which is
  dropped then, whatever the bound, but for a cycle's candidate
  (item 1). That holds for an offer of either kind to an open instance
  (CSVC-31) and for what an HGL adaptor assigns (CSVC-12), with the
  call live or not (CSVC-19). This excepts CSVC-2, item 3, and CSVC-12,
  item 2.

  1. The arrival pending as a cycle begins is that cycle's candidate:
     the one the call takes where it is live in the cycle (CSVC-3,
     CSVC-19). From then until the call takes it, or the cycle ends, an
     arrival that the run accepts does not replace the candidate. It is
     held beside the candidate, and replaces only another accepted in
     that cycle.
  2. Both are pending meanwhile and neither is refused: under
     `max_pending: 1` the instance then holds two. This excepts CSVC-2's
     bound for that part of the cycle, and for no arrival more.
  3. Where the call takes the candidate, the arrival held beside it
     stays pending and makes the next cycle due (CSVC-1). It is that
     cycle's candidate unless a later arrival replaces it before that
     cycle begins.
  4. Where the cycle ends with the candidate not taken, the call not
     live in it, the arrival held beside it replaces the candidate then,
     and alone stays pending. With none beside it the candidate stays
     pending. What an HGL adaptor assigns in that cycle is pending from
     the cycle's end (CSVC-12), and replaces the candidate then.
- **CSVC-12.** Proposed: an arrival that an HGL adaptor makes (SVC-9) is
  pending from the end of the cycle it is made in. Where a cycle ends
  with the instance's call live (CSVC-19) and an arrival pending, one
  made in that cycle or one that an earlier cycle left, a take is due
  one smallest step later, and the run schedules that time as it does a
  fed-back value's (CSVC-5), in simulation and in real time alike.

  1. An HGL adaptor makes at most one arrival in a cycle. One made with
     the call live and no other pending is taken by the next cycle
     under every form, where the call is live in that cycle too
     (CSVC-19). So an instance whose call is live in every cycle
     of the run never meets its bound.
  2. An arrival that finds the instance at its bound as that cycle ends
     is refused, and so dropped: an HGL adaptor has no offer that
     waits.
  3. A call that is live again with arrivals pending (CSVC-19) takes
     as its form says (CSVC-3) in that cycle and then in consecutive
     cycles, each one smallest step after the one before, until none is
     pending: each cycle that leaves one pending schedules the next,
     with nothing newly assigned. An arrival made behind others is
     taken in its turn: under the plain call after every one before
     it, and so not by the next cycle.
- **CSVC-19.** Proposed: a channel call that is not live in a cycle, one
  in a branch not selected in it (the language's CTRL-2, SVC-40), takes
  nothing and sends nothing in it. This excepts CSVC-3, items 1 and 2,
  and the cycle that CSVC-1 has a pending arrival make due (item 2). The
  arrivals a cycle may take are fixed as it begins (CSVC-1, CSVC-3).
  Whether the call is live in it is known only where the cycle
  evaluates the branch's selector (the language's TIME-2), and the call
  takes there, from those arrivals. Until it takes them, or the cycle
  ends, they stay pending and count against the bound (CSVC-2), and an
  arrival accepted meanwhile joins behind them. Under `conflate`,
  CSVC-11 says how the one pending as the cycle began is kept.

  1. While its call is not live an instance still gains arrivals, up
     to its bound, or under `conflate` as CSVC-11 says: offers to it
     while it is open (CSVC-31), and what an HGL adaptor assigns
     (CSVC-12).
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
  4. Its result, as a branch's, is the language's (CTRL-2).
  5. What the call sends is CSVC-20's: nothing in a cycle in which it
     is not live, and its argument in the cycle its branch starts.
- **CSVC-20.** Proposed: a value crosses a channel whole. A tick sends,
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
  4. An offer gives a whole value of the result type.
  5. This rule is for every channel that the language's proposal
     SVC-41 admits: one whose types are written with no
     `rolling_window` and no `signal` at any depth, the argument of a
     `delta` aside (TYPE-12), and whose parameter is no `T?` of a T
     that is no ordinary value type (TYPE-14). A
     `delta<dict<i64, rolling_window<i64, 2>>>` is an ordinary value
     type (TYPE-16), and a value of it crosses whole as any other
     does. A window takes one value at a time and is read as a list
     (TYPE-11), so what an offer of one gives and what a take publishes
     are not one value: core states nothing for a channel that SVC-41
     rejects.
  6. Which result types `burst` admits, so that its list is an ordinary
     value's, is the language's (SVC-16, TYPE-12).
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
     given the same values in the same cycles (CSVC-8).

### Status

- **CSVC-21.** Proposed: the run sets no status and acts on none.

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
- **CSVC-22.** Proposed: the status of an instance that a native adaptor
  serves is `not_connected` when the graph starts, and is published then
  as a constant is. It is published whether or not anything reads it,
  and its publication schedules the run's start, as a node that
  publishes when the graph starts schedules itself (the language's
  TIME-7).
  A run with such an instance has a cycle at its start where it reaches
  evaluation and CRUN-2 allows a cycle at that time. One whose `end` is
  its start, a `length` of `0us`, has none: no cycle runs at or after
  `end`, and the status is then delivered to nothing.
- **CSVC-13.** Proposed: each setting of an instance is delivered in a
  cycle that begins after it is made, which it makes due as an arrival
  does (CSVC-1). The settings of one instance are delivered in the
  order set, one in a cycle, and the first of them in a cycle after
  the one at the run's start, which publishes the status CSVC-22 gives
  where the run has that cycle.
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

### Ids, keys and requests

- **CSVC-14.** Proposed: no two requests of one run have equal ids,
  whatever their interfaces, instances and clients, and an id is not
  given again once its request is no longer outstanding. So a reply that
  comes after its request timed out answers no later request.
- **CSVC-23.** Proposed: a `request_id` has no order, no conversion to
  or from another type, and no text.
- **CSVC-24.** Proposed: `keys` and `requests` are valid from when the
  adaptor's graph starts, and empty then.
- **CSVC-29.** Proposed: a client holds a key only while its argument is
  [readable whole](#terms), and the key is the value so read (the
  language's SVC-37, proposed there).

  1. A client whose argument stops being readable whole leaves its key
     in that cycle and holds none. Such is an argument that becomes not
     valid, that of a temporal `if` with no `else` among them (the
     language's CTRL-13), and a struct key that loses the value of a
     required field.
  2. It joins the key its argument holds in the first cycle the
     argument is readable whole again. A cycle that makes the argument
     valid and leaves it no whole value, one field of a two-field key,
     joins nothing.
  3. The key leaves and joins `keys` as for any client that leaves and
     joins (CSVC-6): in that cycle, or through a feedback in the cycle
     after.
- **CSVC-15.** Proposed: a request answered by a response the run takes
  from what its adaptor assigns (CSVC-6) leaves `requests` in the cycle
  one smallest step after the one that response was taken in, which the
  run schedules. The adaptor has already read `requests` in the cycle
  it answers. A request that its time-out answers leaves as CSVC-25
  says, in the time-out's own cycle, and schedules no cycle after it.
- **CSVC-32.** Proposed: a request crosses whole, as a value on a
  channel does (CSVC-20). The entry of `requests` for a request is
  published as a `return` of the request's value to an endpoint of Req
  is (the language's TIME-7), as the `request` of its response is
  (CSVC-7).

  1. What an adaptor reads and what a call is given (CSVC-6, CSVC-7)
     are for every `request` that the language's proposal SVC-42
     admits: one whose parameter type is written with no
     `rolling_window` and no `signal` at any depth, the argument of a
     `delta` aside (TYPE-12), and is no `T?` of a T that is no ordinary
     value type (TYPE-14).
  2. Core states nothing for a `request` that SVC-42 rejects. A window
     takes one value at a time and is read as a list (TYPE-11), so
     neither an entry nor a response holds a request of one whole.
     `dict<request_id, Req>` is no type for a Req of `atomic<Quote>?`
     (TYPE-14).
  3. An `atomic` in Req is admitted: an `atomic<list<i64>>` is one
     value to an endpoint of its type.

### Time-outs and responses

- **CSVC-25.** Proposed: for a `timeout` of more than zero, a request's
  time-out is due at the request's evaluation time plus its `timeout`,
  and the run schedules that time.
  As that cycle begins the run takes the time-out's response (CSVC-26),
  and the request's entry leaves `requests` in it, whether or not
  requests reach the adaptor through a feedback.

  1. A time-out runs on evaluation time, in simulation and in real time
     alike. In real time its cycle runs as CRUN-5 says.
  2. Where that cycle is the one in which a feedback would add the
     entry, the entry is never added: `requests` has no entry for the
     request and does not tick on its account. This excepts CSVC-5,
     item 2, and CSVC-6, item 4, for that entry.
  3. Core states nothing for a `timeout` that is not more than zero:
     that time is no later than the request's own cycle (CRUN-3). The
     language does not say whether one is admitted (SVC-7).
- **CSVC-26.** Proposed: a request is answered in the cycle its response
  is taken, whenever that response is delivered.

  1. A time-out is taken unless, in an earlier cycle than the
     time-out's, the request's response was taken or the request was
     cancelled (CSVC-28).
  2. A response whose entry ticks in the time-out's own cycle is
     dropped: the time-out is the request's response.
  3. Once a request is answered, its time-out schedules no time: that
     time has a cycle only where something else is due at it (CRUN-4).
  4. No response is taken from what the adaptor assigns for a request
     whose client is removed in that cycle: the removal cancels it for
     the whole of the cycle. A time-out due in that cycle is taken
     first, and the request is then not cancelled (CSVC-28).
- **CSVC-16.** Proposed: the `err` of a time-out is an `error` with the
  code `request.timeout`.
- **CSVC-17.** Proposed: responses taken in one cycle for one call, a
  time-out's among them, join the call's queue (CSVC-27) in the order
  their requests were sent.
- **CSVC-27.** Proposed: each call has a queue of the responses taken
  for it and not yet delivered.

  1. A response joins the tail of the queue in the cycle it is taken.
  2. It is eligible from the cycle it is taken in, or, where responses
     reach the client through a feedback (SVC-24), from the cycle one
     smallest step later. A time-out's response is eligible from its own
     cycle.
  3. The response at the head is delivered in the earliest cycle that is
     no earlier than its eligible cycle and later than the cycle the
     response before it was delivered in. The run schedules that cycle.
     No response passes one ahead of it.
  4. Only a response taken crosses the feedback: a cycle in which the
     adaptor's dictionary changes and no response is taken feeds nothing
     back and schedules nothing.
- **CSVC-28.** Proposed: when a client is removed in a cycle (SVC-9),
  each of its requests that is outstanding is cancelled in that cycle,
  and is outstanding no longer.

  1. A cancelled request has no time-out: its time-out schedules no
     time. A response whose entry ticks in that cycle or a later one is
     dropped.
  2. The removed client's queue (CSVC-27) is dropped with it: a response
     taken and not yet delivered is not delivered, and schedules no
     cycle.
  3. The request's entry leaves `requests` in that cycle, or through a
     feedback in the cycle after. Until then the adaptor still reads it,
     and what the adaptor answers for it is dropped. An entry that a
     feedback delivers in the cycle of the removal, for a request sent
     the cycle before, is delivered, and leaves in the cycle after.
  4. A client built later in the same place, a `map`'s child for the
     same key among them, is another client. Its requests have ids of
     their own, and nothing of the removed client's reaches it.
  5. A request whose time-out is due in the cycle its client is removed
     has timed out, and is not cancelled: the time-out is taken as that
     cycle begins (CSVC-25, CSVC-26), before any child is removed in
     it. Its entry leaves `requests` in that cycle, feedback or not,
     and the adaptor does not read it there. The time-out's response
     is dropped with the client's queue (item 2), and the request
     schedules no later cycle.
  6. A cancellation is for the whole of the cycle of the removal,
     whatever the ranks at which the adaptor's entry ticks and the
     child is removed in it (the language's TIME-2). The request is not
     outstanding in that cycle, so an entry for it that ticks there,
     before the removal's rank included, is dropped (CSVC-6, item 6).
     The request is not answered (CSVC-26), CSVC-15 keeps its entry for
     no further cycle and schedules none, and it leaves `requests` as
     item 3 says.

### The life of a native adaptor

- **CSVC-18.** Proposed: a native adaptor's `start` is called after
  every node of the graph built in the run's start phase has started.
  Its `stop` is called when the run ends, before any node is stopped in
  that final stop (CRUN-6), and only where its `start` was called and
  did not fail.

  1. The removal of a child while the run is under way (the language's
     CTRL-2, MAP-7) stops that child's nodes and no native adaptor.
  2. Native adaptors start in the order of their `bind` statements and
     stop in the reverse. The instances that one `bind` binds, those of
     a generic adaptor (SVC-3), have no stated order among them.
- **CSVC-30.** Proposed: a failure of `start`, of the input entry or of
  `stop` fails the run in the phase start, evaluation or stop (CRUN-6).
  It names the adaptor, the channel with its generic arguments, types
  and values alike (SVC-3b), and the path, where CRUN-6 names a node.
- **CSVC-31.** Proposed: an instance that a native adaptor serves is
  open from when its `start` is called until its `stop` is called, or
  until its `start` fails. It is closed before and after, and for the
  whole run where its `start` is never called.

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
     fed-back values and queued responses. An outstanding request then
     has no response and no time-out.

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

Expected observation (CSVC-2, CSVC-3). An instance is bound with
`max_pending: 2`, its call is written `wire(x)`, and nothing is pending.
A native adaptor offers `a`, `b`, `c` in that order before a cycle
begins, and offers nothing more. `a` and `b` are accepted.

| The offer of `c` | Before the cycle | Once the cycle has taken `a` |
| --- | --- | --- |
| Refused | Returns at once, refused; `c` is no arrival | Nothing changes |
| Waits | Waiting | There is room, and `c` is accepted then or later |

The cycle that takes `b` is due at once. Whether the waiting `c` is
accepted before that cycle begins is not stated: `c` is delivered in a
later cycle than `b`. With `a`, `b` and `c` all pending under a bound of
three or more, the language's table of SVC-16 gives what each form
delivers.

Proposed illustration (CSVC-11): with the call written
`conflate(wire(x))` and `max_pending: 1`, each of `a`, `b` and `c` is
accepted, by either kind of offer: `b` replaces `a` and `c` replaces
`b`, and the cycle delivers `c`.

Proposed illustration (CSVC-11, CSVC-19): the same instance, with the
call in a branch. `a` is pending as the cycle at T begins, and `b` is
offered while T is under way, before the branch's selector is
evaluated. `b` is accepted and held beside `a`: the instance holds two
until the take, or until T ends.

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

Proposed illustration (CSVC-19): the call `wire(x)` stands in a branch
that is not selected for three cycles, and `a` and `b` are accepted
meanwhile under `max_pending: 2`. No cycle is due on their account, and
a third offer is refused or waits. In the first cycle in which the
branch is selected again the call takes `a`, and `b` makes the next
cycle due. A tick of `x` while the branch is not selected sends
nothing. In the cycle the branch starts again what `x` then holds,
where it is readable whole, is sent once, published in that cycle or
not (CSVC-20).

Proposed illustration (CSVC-20, CSVC-33): a channel's parameter type is
`list<i64>`, and the call's argument publishes `[]` at S,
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

Proposed illustration (CSVC-11, CSVC-12, CSVC-19): an HGL adaptor serves
the instance under `max_pending: 1`, and assigns `a` and then `b` in two
cycles that other things make due, while the call's branch is not
selected. Neither arrival schedules a cycle.

| The call | Pending after `b` is assigned | Taken in the first cycle the branch is selected again |
| --- | --- | --- |
| `conflate(wire(x))` | `b`: it replaces `a` | `b` |
| `wire(x)` | `a`: `b` finds the bound and is dropped | `a` |

Proposed illustration (CSVC-12, CSVC-19), the same in simulation under
`max_pending: 2` and `wire(x)`: `a` and `b` are both pending, and the
branch is selected again in the cycle at T, in which the adaptor
assigns `c` and after which it assigns nothing.

| Time | Taken | Pending as the cycle ends |
| --- | --- | --- |
| T | `a` | `b`, `c`: the take left room for `c` |
| T + 1us | `b` | `c` |
| T + 2us | `c` | None |

Each of T and T + 1us ends with the call live and an arrival pending,
and schedules the next. `c` is not taken by the cycle after the one it
was made in. T + 3us is not scheduled.

### A status

Proposed illustration (CSVC-13, CSVC-22). A native adaptor sets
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

### A channel an HGL adaptor serves

Proposed illustration (CSVC-12), the test `stubbed` of
`examples.services.wire`: `listener` sends 7 on `wire` when the graph
starts, and `echo` assigns what is sent.

| Time | What `echo` reads as sent | Pending after the cycle | `heard` |
| --- | --- | --- | --- |
| S | `7` | `7` | No tick |
| S + 1us | No tick | None | `7` |

The arrival schedules S + 1us, so the run does not end at S. Nothing is
scheduled after it, and the trace is `[_, 7]`.

Proposed illustration (CSVC-20), with `struct Pair { a: i64, b: i64 }`
and a channel whose result type is `dict<i64, Pair>`. The HGL adaptor
that serves it assigns
`delta<dict<i64, Pair>>(updated: [1: delta<Pair>(a: 1)])` in one cycle
and `delta<dict<i64, Pair>>(updated: [1: delta<Pair>(b: 2)])` in the
next. After the first the dictionary is valid, and all valid one level
deep, and is not readable whole: the tick makes no arrival, fails
nothing and schedules nothing. The second makes one arrival,
`{1: Pair(a: 1, b: 2)}`.

### Fed-back keys and requests

Expected observation (CSVC-5, CSVC-6, CSVC-7):
`asked(value: [1, _, 5])` of `examples.services.desk`, whose adaptor
answers in its graph, so the requests and the responses each cross a
feedback (SVC-24). `a` and `b` are the ids the run gives. The cells in
italics are proposed: `requests` at S (CSVC-24), and the cycle an
answered request leaves in (CSVC-15).

| Time | The client | `doubled.requests` in `desk` | `desk` assigns | The response delivered |
| --- | --- | --- | --- | --- |
| S | Sends `1` | *`{:}`* | *`{:}`* | None |
| S + 1us | | `{a: 1}` | `{a: ok(2)}` | None |
| S + 2us | Sends `5` | *`{:}`: `a` is answered* | *`{:}`* | `request: 1`, `outcome: ok(2)` |
| S + 3us | | `{b: 5}` | `{b: ok(10)}` | None |
| S + 4us | | *`{:}`: `b` is answered* | *`{:}`* | `request: 5`, `outcome: ok(10)` |

The trace of the outcomes is `[_, _, 2, _, 10]`. Proposed: no cycle
runs after S + 4us. Neither time-out, due at S + 1s and at S + 2us + 1s
(CSVC-25), schedules its time once its request is answered (CSVC-26),
and `desk`'s removal of an entry feeds nothing back (CSVC-27). With
`looked_up(key: [3])`, the key is sent at S and reaches `scaled.keys`
at S + 1us, where `desk` assigns `{3: 30}` and the client reads it in
that cycle: `[_, 30]`.

Proposed illustration (CSVC-29), for a `subscribe` whose key is a
`Pair` of two `i64` fields, `a` and `b`. A client's argument publishes
`delta<Pair>(a: 1)` at T and `delta<Pair>(b: 2)` at T + 1us. At T the
argument is valid and holds no whole key: the client joins nothing. At
T + 1us it joins `Pair(a: 1, b: 2)`, which reaches `keys` in that
cycle, or at T + 2us through a feedback. Were `b` then invalidated at
T + 5us, the client would leave that key at T + 5us, and `keys` would
lose it then, or at T + 6us through a feedback.

### A time-out

Proposed illustration (CSVC-15, CSVC-16, CSVC-25, CSVC-26). `doubled`
is bound to an adaptor `silent` that assigns
`doubled = unanswered(doubled.requests)`,
where `unanswered` is a graph wired to the requests whose result never
has an entry. Its output depends on `requests`, so they cross a feedback
(SVC-23). The time-out is the declared `1s`.

| Time | `doubled.requests` in `silent` | The response delivered |
| --- | --- | --- |
| S | `{:}` | None: `1` is sent |
| S + 1us | `{a: 1}` | None |
| S + 1s | `{:}` | `request: 1`, `outcome` an `err` with code `request.timeout` |

The time-out is counted from S, when the request was sent. The output
of the run of `sent(value: [1])`, which reads the `request`, is
`[(S + 1s, 1)]`. The node of `asked(value: [1])`, which reads the
outcome as its `i64`, fails at S + 1s with the code `request.timeout`
(the language's ERR-15), and that run has no output (CRUN-6). Had
`silent` assigned `{a: ok(2)}` in the cycle at S + 1s, that entry would
be dropped (CSVC-26). No cycle runs after S + 1s: a request that its
time-out answers leaves `requests` in that cycle and schedules none
(CSVC-15). With `timeout: 1us` the time-out's cycle is S + 1us: the
entry is never added, `silent` is not woken on its account, and the
run of `sent(value: [1])` ends with that cycle, its output
`[(S + 1us, 1)]`. S + 2us is not scheduled.

### Responses that wait their turn

Expected observation (CSVC-7, item 4), with the order and the cycles
proposed (CSVC-17, CSVC-27). One call of `place` of `examples.market`,
whose responses cross no feedback, sends `o1` and, in a later cycle,
`o2`. The replies to both arrive in one burst, and `fix` assigns both
entries in the cycle at T.

| Time | The response delivered to the call |
| --- | --- |
| T | `request: o1`, with its outcome |
| T + 1us | `request: o2`, with its outcome |

Neither request times out after T, though `o2`'s response is delivered
later: both were taken at T (CSVC-26).

Proposed illustration (CSVC-27). One call of a `request` whose responses
cross a feedback has five requests outstanding, sent in the order `r0`
to `r4`. The adaptor answers `r1`, `r2` and `r3` in the cycle at T and
`r4` at T + 1us, and `r0` times out at T + 2us.

| Response | Taken | Eligible from | Delivered |
| --- | --- | --- | --- |
| `r1` | T | T + 1us | T + 1us |
| `r2` | T | T + 1us | T + 2us |
| `r3` | T | T + 1us | T + 3us |
| `r4` | T + 1us | T + 2us | T + 4us |
| `r0`, the time-out | T + 2us | T + 2us | T + 5us |

Proposed illustration (CSVC-28). A `map`'s child holds the client, with
`r1` outstanding and the response to `r2` taken and due at T + 1us. The
child is removed at T, and a child for the same key is built at
T + 2us.

| What | Observed |
| --- | --- |
| `r1` | Cancelled at T: no response, and its time-out schedules nothing |
| The response to `r2` | Dropped: nothing is delivered, and T + 1us is not scheduled on its account |
| `r1` in `requests` | Leaves at T, or at T + 1us where the requests cross a feedback |
| A reply for `r1` that the adaptor assigns at T or later | Dropped, at T whatever the adaptor's rank in that cycle |
| The new child | Another client: its requests have new ids, and it is delivered nothing of `r1` or `r2` |

Had `r1`'s time-out been due at T, the cycle of the removal, `r1` would
have timed out and not been cancelled: its entry leaves `requests` at
T, where the requests cross a feedback too, the adaptor does not read
it at T, and the time-out's response is dropped with the child. T + 1us
is not scheduled on its account.

### The end of a run

Proposed illustration (CSVC-18, CSVC-31). The host stops a real-time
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

Proposed illustration (CSVC-31). A native adaptor's `start` fills the
bound from a thread of its own, which then waits on a further offer, and
`start` fails. The start phase fails (CSVC-9), `stop` is not called
(CSVC-18), the waiting offer stops waiting and returns with its value
no arrival, and a later offer adds none.
