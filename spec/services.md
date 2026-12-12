# Services and outside events

Status: CSVC-1 to CSVC-9 are agreed. CSVC-10 to CSVC-18 are proposed
(hgl_core#566).
`hgl/` declares none of `response`, `request_id` and `channel_status` yet
(hgl_core#565). CSVC-9 gives the shape of a native adaptor for C++ alone
(hgl_core#564). No compiler implements the language's forms yet, so no
example here is compiled or run.

## Scope and API

The language's
[services chapter](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md)
says what a service, a channel, an adaptor and a `bind` are, and in which
cycle a value crosses each (SVC-1 to SVC-34). This contract says what the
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
| Instance | Of a channel: the channel at one path, with the adaptor bound to serve it | SVC-3, SVC-11 |
| Offer | Target code gives the run a value of a channel's output type | CSVC-2, CSVC-9 |
| Arrival | A value the run holds for a channel instance: an offer it accepted, or a tick an HGL adaptor assigns | CSVC-1, CSVC-12 |
| Pending | Of an arrival: held, and not yet taken or dropped | CSVC-2 |
| Take | Of a cycle: to deliver a pending arrival in the result of the channel call | CSVC-3 |
| Setting | Of a status: one call by which what serves a channel sets it | CSVC-4 |
| Fed-back value | A value published into a feedback (the language's TIME-2) | CSVC-5 |
| Client | One call of a service, in one graph | SVC-3 |

A time is scheduled, and something is due at it, as CRUN-4 uses the
words.

```mermaid
flowchart LR
    A[The calling adaptor] -->|a value sent, in its cycle| N[What serves the channel]
    N -->|offer| P[Pending arrivals, at most max_pending]
    P -->|as a cycle begins, the form takes| R[The channel call's result]
    N -->|setting| S[The status]
```

## Rules

### Arrivals

- **CSVC-1.** An arrival never joins a cycle that is under way: it is
  delivered in a cycle that begins after the run holds it (SVC-19). The
  arrivals of one channel instance are delivered in the order the run
  accepted them. In real time an arrival from a native adaptor makes a
  cycle due at once, and waits for no scheduled time. CSVC-12 times an
  arrival that an HGL adaptor makes.

  1. The evaluation time of that cycle is the host clock's as the cycle
     begins, or one smallest step after the previous cycle's where the
     clock has not passed that (CRUN-3). It is no earlier than the run's
     start (CRUN-2).
  2. Where a scheduled time is no later than that time, the cycle that
     runs is the scheduled one, at its own time (CRUN-5), and it takes
     the arrival.
  3. While an instance holds a pending arrival, a cycle is due.
  4. Two instances have no order between them: arrivals of both that one
     cycle takes are of one evaluation time.
  5. How many threads a target uses is not stated (the language's
     RUN-5). What is observed is only that a cycle's arrivals are fixed
     as it begins.
- **CSVC-2.** The run holds the pending arrivals of each channel
  instance, and no more of them than the instance's `max_pending`
  (SVC-20).

  1. The bound is the instance's own: the `max_pending` of the `bind`
     that binds what serves it, alike for a native adaptor and for an
     HGL one. CSVC-10 gives the bound where none is written.
  2. An arrival is pending from when the run accepts it until a cycle
     takes it or it is dropped (CSVC-3, CSVC-11). Nothing else counts
     against the bound.
  3. At the bound an offer is not accepted. What makes the offer chooses
     one of two: an offer that is refused, which returns at once and
     says so, or an offer that waits until there is room.
  4. A refused offer adds no arrival and changes nothing in the run: no
     status and no failure. What the native adaptor does next is its
     own: it may keep the value and offer it again, or drop it.
  5. A native adaptor that cannot deal with a full bound reports a
     failure of the link: it sets the status `failed`, with an error
     (CSVC-4, SVC-17).

### Receiving

- **CSVC-3.** As a cycle begins, each channel call takes from the
  pending arrivals of its instance as its form says (SVC-16), and its
  result ticks in that cycle with what it took. With none pending it
  does not tick. The table is for a channel `wire` whose output type
  is R.

  | Form | Takes | The result | Left pending |
  | --- | --- | --- | --- |
  | `wire(x)` | The earliest | That arrival, an R | The rest |
  | `burst(wire(x))` | All of them | One `atomic<list<R>>` that holds them in arrival order | None |
  | `burst{max_burst: n}(wire(x))` | The earliest n | One `atomic<list<R>>` that holds them in arrival order | The rest |
  | `conflate(wire(x))` | The most recent | That arrival, an R | None: the others are dropped, and are never delivered |

  1. Every cycle takes: one that an arrival made due, and one that is
     due for another reason, alike.
  2. What a cycle leaves pending still counts against `max_pending`
     (CSVC-2), and makes another cycle due (CSVC-1).
  3. A burst's list is never empty. An arrival equal to the one before
     it is a tick as any other is.
  4. The result is not valid before its first arrival, and afterwards
     holds what it last took, as any output does.
  5. What serves the channel does nothing for a form and is not told
     it: it offers in the same way under each.
  6. What is sent on a channel is given to what serves it in the cycle
     it is sent, once for each tick of the argument (SVC-25). What a
     cycle takes does not depend on what the cycle sends.

### Status

- **CSVC-4.** Each channel instance has a status, a `channel_status`,
  which the adaptor that calls the channel reads as a connection
  (SVC-17).

  | Member | Meaning |
  | --- | --- |
  | `not_connected` | Before the first connect, and after a clean close |
  | `connecting` | The first attempt, and every reconnect |
  | `connected` | Up |
  | `failed` | Down; an `error` set with it says why. The link may go back to `connecting` |

  1. What serves the instance sets the status. The run sets none: there
     is no member for a run that is starting or has stopped, and no
     cycle follows a stop to read one (CRUN-2).
  2. A setting of `failed` carries an `error`. A setting of another
     member carries none.
  3. The run acts on no status. Under any member, what the adaptor
     sends is still given to what serves the channel, and an accepted
     offer is still an arrival.
  4. The run answers no request on account of a status and fails none.
     The adaptor's graph reads the status and answers its outstanding
     requests. Only a time-out is the run's (CSVC-7).
  5. When a setting is delivered is CSVC-13's. The status of an instance
     that an HGL adaptor serves is the language's SVC-34.

### Fed-back values

- **CSVC-5.** A value published into a feedback in one cycle is
  delivered in the cycle one smallest step later, and publishing it
  schedules that time (CRUN-4).

  1. The time is scheduled in simulation and in real time alike (CRUN-4,
     CRUN-5). So a simulation with no `end` does not end while a
     fed-back value is not yet delivered.
  2. What is delivered is what was published: the value, and what of
     it changed in that cycle. Each publication is delivered, one equal
     to the one before it included, and what reads it sees it tick.
  3. A time at or after the run's `end` has no cycle (CRUN-2): a value
     due then is not delivered.
  4. The language says where a feedback stands (SVC-23, SVC-24). Core
     adds none.

### What an adaptor reads and assigns

- **CSVC-6.** `request_id` is core's native type for the id of one
  request. The run gives each request one when it is sent. A program
  compares two with `==` and `!=`, and uses one as a dictionary's key
  and as a set's element (the language's TYPE-1). No call constructs
  one, no literal writes one, and it has no arithmetic.

  1. `keys`, the `set<K>` an adaptor reads of a `subscribe` (SVC-9),
     holds a key while one client or more holds it. A key is added in
     the cycle its first client joins it and removed in the cycle its
     last client leaves it, or, where the keys reach the adaptor through
     a feedback (SVC-23), in the cycle after each.
  2. A client whose argument changes key leaves the one and joins the
     other in that cycle. A key that one client leaves and another joins
     in one cycle stays, and is neither removed nor added.
  3. `requests`, the `dict<request_id, Req>` an adaptor reads of a
     `request`, has an entry for each outstanding request: its id and
     the request's value. The entry is added in the cycle the request
     is sent, or, through a feedback, in the cycle after.
  4. An entry leaves `requests` once its request is answered (CSVC-15),
     in the cycle it times out (CSVC-7), and in the cycle its client is
     removed (SVC-9) or, through a feedback, the cycle after.
  5. The adaptor assigns a `dict<request_id, result<Resp, error>>`. The
     run takes a response where an entry of it ticks, in that cycle.
     The entry's `ok` or `err` is the response's outcome as it stands.
  6. A removal of an entry is no response. A tick of an entry whose id
     is not outstanding is dropped, and is no failure: a reply that
     comes after its request timed out answers no later request
     (CSVC-14).
- **CSVC-7.** `response<Req, Resp>` is core's struct of two fields:
  `request`, the request that was sent, and `outcome`, a
  `result<Resp, error>` (SVC-7). A response is one tick of the whole
  value: both fields tick, whatever the response before it held.

  1. The run makes each response from what it took (CSVC-6) and the
     request it kept. An adaptor assigns outcomes and never a
     `response`. Where a response crosses a feedback (SVC-24), what is
     fed back is the response taken: a cycle in which the adaptor's
     dictionary changes and no response is taken feeds nothing back.
  2. A request not yet answered when its time-out has passed is answered
     by the run: an `err` (CSVC-16), in the cycle at the request's
     evaluation time plus its time-out, which the run schedules. The
     request leaves `requests` in that cycle.
  3. A time-out runs on evaluation time, in simulation and in real time
     alike. In real time its cycle runs as CRUN-5 says.
  4. So a request has exactly one response, but for one whose client is
     removed first (SVC-9) and one that is outstanding when the run
     ends (CSVC-18).
  5. A call is delivered one response in a cycle, in the order they
     were taken (SVC-8). A response taken where its call already has
     one to deliver is delivered in the cycle one smallest step after
     that one's, which the run schedules. CSVC-17 orders those taken in
     one cycle.
  6. A response not yet delivered is taken all the same: its request is
     answered, and has no time-out.

### Simulation

- **CSVC-8.** But for the host clock's part in CSVC-1 and the native
  adaptor of CSVC-9, this contract is the same in a simulation as in
  real time: the bound, the forms, a status, fed-back values, what an
  adaptor reads, responses and time-outs.

  1. A run with no native adaptor reads the host clock nowhere on this
     contract's account.
  2. In simulation the same entry, arguments, configuration and
     bindings give the same cycles and the same publications, where no
     node reads the host clock (CRUN-4).
  3. A simulation starts no native adaptor: one bound in a run written
     `eval` fails admission (SVC-28).

### Native adaptors

- **CSVC-9.** A target implements a native adaptor (SVC-30) as code that
  the run makes once for each channel instance the adaptor is bound to.
  Whatever the target names them, there are six parts. The
  implementation provides three and the run gives it three.

  | Part | From | What it is |
  | --- | --- | --- |
  | Options | The run | Each option of the declaration, with the value its `bind` gave or its default, set before `start` is called and fixed for the run |
  | `start` | The implementation | Called once, in the run's start phase, before the first cycle |
  | The input entry, `when` | The implementation | Called with each value sent on the channel, in the cycle it is sent |
  | `stop` | The implementation | Called once as the run ends, where `start` was called and did not fail |
  | An offer | The run | Gives the run a value of the channel's output type: one that returns at once, accepted or refused, and one that waits for room (CSVC-2) |
  | A status setter | The run | Sets the instance's status, with an `error` where it is `failed` (CSVC-4) |

  1. The parts are typed from the channel's signature (SVC-30): the
     input entry takes the parameter's type, and an offer the output
     type. A channel with no parameter has an input entry that is never
     called, and one with no output type is given no offer.
  2. The run calls `start`, the input entry and `stop` of an instance
     one at a time, never two at once, and none of them may block: none
     waits on the outside or on the run. So none makes the offer that
     waits.
  3. An offer and a setting may be made from any thread, from when
     `start` is called. Once `stop` has been called each does nothing:
     an offer is refused.
  4. A `start` that fails fails the run's start phase (CRUN-6).
  5. A native adaptor is not told the form its channel is received with
     (CSVC-3), and meets the bound only as a refusal or a wait.
  6. The contract passes no handle to HGL. What the link holds, a
     socket or a session, stays in target code (the language's TIME-6,
     NATIVE-6), and only values of the channel's two types cross.

  Illustration, the C++ shape for `channel fix_channel(send: Msg) -> Msg`
  and `native adaptor fix_socket{host: str, port: i64} serves fix_channel`
  (SVC-30). The names are the target's, and no rule:

  ```cpp
  struct FixChannelConnector {             // given by the run
      bool try_send(Msg value);            // any thread; false: refused
      bool send_blocking(Msg value);       // not from start, stop or on_input;
                                           // waits for room; false: stopped
      void set_status(ChannelStatus status);   // any thread; not `failed`
      void set_failed(Error why);              // any thread; `failed`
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

- **CSVC-10.** Proposed: a channel instance whose `bind` writes no
  `max_pending` has no bound. Every offer is accepted, and no offer
  waits.
- **CSVC-11.** Proposed: an instance whose call is written `conflate`
  holds at most one pending arrival. An arrival that the run accepts
  replaces the one pending, which is dropped then, so no offer to it
  meets the bound.
- **CSVC-12.** Proposed: each tick of what an HGL adaptor assigns to the
  channel it serves (SVC-32) is one arrival, due one smallest step after
  the cycle it is assigned in, and scheduled as a fed-back value is
  (CSVC-5), in simulation and in real time alike. Such an instance never
  meets its bound: it gains at most one arrival in a cycle, and the next
  cycle takes it under every form.
- **CSVC-13.** Proposed: the status of an instance that a native
  adaptor serves is `not_connected` when the graph starts, and is
  published then as a constant is. Each setting is delivered as an
  arrival is (CSVC-1), in a cycle that it makes due: after that first
  cycle, in the order set, and one in a cycle.

  1. Each setting is a tick of the status, one equal to the status
     before it included. None is dropped or merged.
  2. A setting is no arrival: it does not count against `max_pending`,
     and no form applies to it.
  3. An arrival is taken no earlier than the cycle that delivers a
     setting made before the arrival was offered. A setting may be
     delivered before an arrival offered earlier.
  4. The error of a `failed` is delivered in the cycle its setting is,
     and read as the language's SVC-33 says.
- **CSVC-14.** Proposed: no two requests of one run have equal ids,
  whatever their interfaces, instances and clients. A `request_id` has
  no order, no conversion to or from another type, and no text.
- **CSVC-15.** Proposed: `keys` and `requests` are valid from when the
  adaptor's graph starts, and empty then. An answered request leaves
  `requests` in the cycle one smallest step after the one its response
  was taken in, which the run schedules.
- **CSVC-16.** Proposed: the `err` of a time-out is an `error` with the
  code `request.timeout`.

  1. A time-out is given unless the request's response was taken in an
     earlier cycle than the time-out's.
  2. A response whose entry ticks in the time-out's own cycle is
     dropped: its request is no longer outstanding (CSVC-6).
  3. Once a response is taken, its request's time-out schedules no time:
     that time has a cycle only where something else is due at it
     (CRUN-4).
- **CSVC-17.** Proposed: responses taken in one cycle for one call, a
  time-out's among them, are delivered in the order their requests were
  sent.
- **CSVC-18.** Proposed: a native adaptor is started after every node of
  the graph built at the run's start has started, and stopped before any
  node is stopped. Native adaptors start in the order of their `bind`
  statements and stop in the reverse.

  1. A failure of `start`, of the input entry or of `stop` fails the run
     in the phase start, evaluation or stop (CRUN-6). It names the
     adaptor, the channel and its path, where CRUN-6 names a node.
  2. When a run ends, by its `end`, its host's stop or a failure, what
     is not yet delivered is dropped: pending arrivals, settings and
     fed-back values. An outstanding request has no response.
  3. An offer that is waiting when the instance is stopped returns
     refused.

## Examples

The modules are the language's examples of its
[services chapter](https://github.com/hhenson/hgl_spec/blob/main/spec/language/services-and-adaptors.md):
`examples.services.desk`, `examples.services.wire` and `examples.market`.
S is a simulation's start, the earliest start. Conformance is planned
for each (hgl_core#565).

### An arrival in real time

Expected observation (CSVC-1). The previous cycle ran at
`12:00:00.000000` and the next scheduled time is `12:00:01.000000`. One
arrival is pending, and H is the host clock as the run comes to it.

| H | The cycle that takes the arrival |
| --- | --- |
| Before `12:00:00.000001` | `12:00:00.000001`: one smallest step after the previous cycle |
| `12:00:00.250000` | `12:00:00.250000`: the host clock's time |
| `12:00:01.000300` | `12:00:01.000000`: the scheduled cycle, which is due first |

### The bound and the forms

Expected observation (CSVC-2, CSVC-3). An instance is bound with
`max_pending: 2`, and nothing is pending. A native adaptor offers `a`,
`b`, `c` in that order before a cycle begins, and offers nothing more.
`a` and `b` are accepted.

| The offer of `c` | Before the cycle | After a cycle that takes `a` |
| --- | --- | --- |
| Refused | Returns at once, refused; `c` is no arrival | Nothing changes: `c` is the adaptor's to offer again |
| Waits | Waiting | Accepted: `b` and `c` are pending |

With `a`, `b` and `c` all pending under a bound of three or more, the
language's table of SVC-16 gives what each form delivers. In real time
the cycles after the first are due at once (CSVC-1, item 3).

Proposed illustration (CSVC-11): with the call written
`conflate(wire(x))` and the same bound of two, each of `a`, `b` and `c`
is accepted, `b` replaces `a` and `c` replaces `b`, and the cycle
delivers `c`.

### A status

Proposed illustration (CSVC-13). A native adaptor sets `connecting` in
`start`, then `connected`, then offers `m`, all before the run's first
cycle.

| Cycle | The status | The call's result |
| --- | --- | --- |
| The first | `not_connected` | No tick |
| The next | `connecting` | No tick |
| The one after | `connected` | `m` |

`m` is not taken before the cycle that delivers `connected`, which was
set before it was offered. Had `m` been offered before `connecting` was
set, the first cycle would take it.

### A channel an HGL adaptor serves

Proposed illustration (CSVC-12), the test `stubbed` of
`examples.services.wire`: `listener` sends 7 on `wire` when the graph
starts, and `echo` assigns what is sent.

| Time | `wire.send` in `echo` | Pending after the cycle | `heard` |
| --- | --- | --- | --- |
| S | `7` | `7` | No tick |
| S + 1us | No tick | None | `7` |

The arrival schedules S + 1us, so the run does not end at S. Nothing is
scheduled after it, and the trace is `[_, 7]`.

### Fed-back keys and requests

Expected observation (CSVC-5, CSVC-6, CSVC-7), with CSVC-15 proposed:
`asked(value: [1, _, 5])` of `examples.services.desk`, whose adaptor
answers in its graph, so the requests and the responses each cross a
feedback (SVC-24). `a` and `b` are the ids the run gives.

| Time | The client | `doubled.requests` in `desk` | `desk` assigns | The response delivered |
| --- | --- | --- | --- | --- |
| S | Sends `1` | `{:}` | `{:}` | None |
| S + 1us | | `{a: 1}` | `{a: ok(2)}` | None |
| S + 2us | Sends `5` | `{:}`: `a` is answered | `{:}` | `request: 1`, `outcome: ok(2)` |
| S + 3us | | `{b: 5}` | `{b: ok(10)}` | None |
| S + 4us | | `{:}`: `b` is answered | `{:}` | `request: 5`, `outcome: ok(10)` |

Each cycle after S is scheduled by a fed-back value or by an answered
request's leaving, and nothing is scheduled after S + 4us. The trace of
the outcomes is `[_, _, 2, _, 10]`. With `looked_up(key: [3])`, the key
is sent at S and reaches `scaled.keys` at S + 1us, where `desk` assigns
`{3: 30}` and the client reads it in that cycle: `[_, 30]`.

### A time-out and two responses in one cycle

Expected observation (CSVC-7), with the code proposed (CSVC-16):
`asked(value: [1])` with `doubled` bound to an adaptor that assigns no
entry. Its time-out is the declared `1s`.

| Time | `requests` in the adaptor | The response delivered |
| --- | --- | --- |
| S | Nothing yet: the request crosses a feedback | None |
| S + 1us | `{a: 1}` | None |
| S + 1s | `{:}` | `request: 1`, `outcome` an `err` with code `request.timeout` |

The time-out is counted from S, when the request was sent. Had the
adaptor assigned `{a: ok(2)}` in the cycle at S + 1s, that entry would
be dropped (CSVC-16).

Expected observation (CSVC-7, item 5), with CSVC-17 proposed. One call
of `place` of `examples.market` sends `o1` and, in a later cycle, `o2`.
The replies to both arrive in one burst, and `fix` assigns both entries
in the cycle at T.

| Time | The response delivered to the call |
| --- | --- |
| T | `request: o1`, with its outcome |
| T + 1us | `request: o2`, with its outcome |

Neither request times out after T, though `o2`'s response is delivered
later: both were taken at T.

### The end of a run

Proposed illustration (CSVC-18). The host stops a real-time run. An
arrival is pending and a request is outstanding when the cycle under way
completes.

| What | At the end |
| --- | --- |
| The pending arrival | Dropped: no cycle follows (CRUN-2) |
| The outstanding request | No response, and no time-out |
| An offer waiting for room | Returns refused |
| An offer or a setting made once `stop` has been called | Nothing: the offer is refused (CSVC-9) |
| The native adaptor's `stop` | Called once, before any node is stopped |
